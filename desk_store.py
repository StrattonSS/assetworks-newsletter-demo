"""Shared editorial desk state: reviewer edits, story order, approvals, and schedules.

The state lives in one JSON file so every connected reviewer sees the same edits,
approved drafts, and schedules. The local server uses state/desk.json on disk.
The remote API stores the same file in the GitHub repo through the Contents API.
"""
import copy, datetime, json, pathlib, re

ROOT = pathlib.Path(__file__).parent
STATE_PATH = ROOT / 'state' / 'desk.json'
DATA = ROOT / 'docs' / 'data'
MAX_RECIPIENTS = 20
MAX_TEXT = 2000
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')
ALLOWED_STATUSES = ('pending', 'approved', 'rejected', 'scheduled')
PATCH_KEYS = ('status', 'notes', 'scheduled', 'recipients', 'edits', 'edits_at', 'order')
SEND_FIELDS = ('sent_at', 'sent_count', 'sent_to', 'send_error', 'failed_at')


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def read_json(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf8'))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


def clean_text(value, limit=MAX_TEXT):
    return ' '.join(str(value or '').split())[:limit]


def parse_iso(value):
    """Return an ISO UTC string for a valid date-time, or raise ValueError."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Choose a send date and time.')
    raw = value.strip()
    try:
        parsed = datetime.datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('The send date and time is not valid.')
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def parse_datetime(value):
    try:
        return datetime.datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None


def parse_recipients(raw):
    """Accept a string or list of addresses. Return unique valid addresses."""
    if isinstance(raw, str):
        tokens = re.split(r'[\s,;]+', raw.strip())
    elif isinstance(raw, (list, tuple)):
        tokens = [str(x) for x in raw]
    else:
        tokens = []
    out = []
    seen = set()
    for token in tokens:
        email = token.strip().strip('<>').strip()
        if not email:
            continue
        if not EMAIL_RE.match(email):
            raise ValueError('Invalid email address: ' + email[:80])
        key = email.lower()
        if key not in seen:
            seen.add(key)
            out.append(email)
    if not out:
        raise ValueError('Add at least one email address for the scheduled send.')
    if len(out) > MAX_RECIPIENTS:
        raise ValueError('Too many recipients. The limit is %d addresses.' % MAX_RECIPIENTS)
    return out


def clean_edits(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid edits')
    out = {
        'subject': clean_text(raw.get('subject'), 180),
        'preheader': clean_text(raw.get('preheader'), 300),
        'intro': clean_text(raw.get('intro'), 1600),
        'stories': [],
    }
    if not out['subject']:
        raise ValueError('Edits need a subject.')
    if not out['intro']:
        raise ValueError('Edits need an intro.')
    stories = raw.get('stories')
    if stories is None:
        stories = []
    if not isinstance(stories, list) or len(stories) > 5:
        raise ValueError('Invalid edits for stories')
    for s in stories:
        if not isinstance(s, dict):
            raise ValueError('Invalid edited story')
        heading = clean_text(s.get('heading'), 180)
        summary = clean_text(s.get('summary'), 1200)
        if not heading or not summary:
            raise ValueError('Each edited story needs a heading and a summary.')
        out['stories'].append({'heading': heading, 'summary': summary})
    return out


def clean_order(raw):
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > 5:
        raise ValueError('Invalid story order')
    out = []
    for url in raw:
        if not isinstance(url, str) or not url.strip().startswith(('https://', 'http://')):
            raise ValueError('Invalid story URL in order')
        url = url.strip()[:500]
        if url not in out:
            out.append(url)
    if not out:
        return None
    return out


def clean_patch(patch):
    """Validate a reviewer decision patch. Returns only the allowed keys."""
    if not isinstance(patch, dict):
        raise ValueError('Invalid decision')
    clean = {}
    if 'status' in patch:
        status = str(patch.get('status') or '')
        if status not in ALLOWED_STATUSES:
            raise ValueError('Invalid review status')
        clean['status'] = status
    if 'notes' in patch:
        notes = patch.get('notes')
        if notes is None:
            notes = ''
        if not isinstance(notes, str):
            raise ValueError('Notes must be text')
        clean['notes'] = clean_text(notes, 2000)
    if 'edits' in patch:
        if patch.get('edits') is None:
            clean['edits'] = None
        else:
            clean['edits'] = clean_edits(patch.get('edits'))
    if 'edits_at' in patch:
        clean['edits_at'] = parse_iso(patch.get('edits_at')) if patch.get('edits_at') else None
    if 'order' in patch:
        clean['order'] = clean_order(patch.get('order'))
    if 'scheduled' in patch:
        clean['scheduled'] = parse_iso(patch.get('scheduled')) if patch.get('scheduled') else None
    if 'recipients' in patch:
        raw = patch.get('recipients')
        clean['recipients'] = parse_recipients(raw) if raw not in (None, '', []) else None
    if not clean:
        raise ValueError('Nothing to save')
    return clean


def merge_decision(existing, patch, now=None):
    """Apply a clean patch to one draft decision. Raises ValueError on bad state."""
    existing = dict(existing) if isinstance(existing, dict) else {}
    clean = clean_patch(patch)
    merged = dict(existing)
    for key, value in clean.items():
        if key == 'edits' and value is None:
            merged.pop('edits', None)
            merged.pop('edits_at', None)
        elif key == 'edits_at' and value is None:
            merged.pop('edits_at', None)
        elif value is None and key in ('order', 'scheduled', 'recipients'):
            merged.pop(key, None)
        else:
            merged[key] = value
    status = merged.get('status') or 'pending'
    if 'status' in clean:
        if status in ('pending', 'approved', 'rejected'):
            if 'scheduled' not in clean:
                merged.pop('scheduled', None)
            if 'recipients' not in clean:
                merged.pop('recipients', None)
        for key in SEND_FIELDS:
            merged.pop(key, None)
    if merged.get('status') == 'scheduled' or 'scheduled' in clean or 'recipients' in clean:
        if merged.get('status') == 'scheduled':
            if not merged.get('scheduled'):
                raise ValueError('Choose a send date and time.')
            if not merged.get('recipients'):
                raise ValueError('Add at least one email address for the scheduled send.')
    merged['at'] = now or now_iso()
    return merged


def apply_decision(draft, decision):
    """Return a copy of the draft with shared reviewer edits and story order applied."""
    out = copy.deepcopy(draft) if isinstance(draft, dict) else {}
    decision = decision if isinstance(decision, dict) else {}
    stories = out.get('stories') if isinstance(out.get('stories'), list) else []
    stories = [dict(s) for s in stories if isinstance(s, dict)]
    out['stories'] = stories

    revised_at = parse_datetime(out.get('revised_at') or '')
    edits_at = parse_datetime(decision.get('edits_at') or '')
    stale = bool(revised_at and edits_at and edits_at < revised_at)
    edits = decision.get('edits') if isinstance(decision.get('edits'), dict) and not stale else None
    if edits:
        if isinstance(edits.get('subject'), str) and edits['subject'].strip():
            out['subject'] = edits['subject'][:180]
        if isinstance(edits.get('preheader'), str):
            out['preheader'] = edits['preheader'][:300]
        if isinstance(edits.get('intro'), str) and edits['intro'].strip():
            out['intro'] = edits['intro'][:1600]
        if isinstance(edits.get('stories'), list):
            for i, es in enumerate(edits['stories']):
                if i >= len(stories) or not isinstance(es, dict):
                    continue
                if isinstance(es.get('heading'), str) and es['heading'].strip():
                    stories[i]['heading'] = es['heading'][:180]
                if isinstance(es.get('summary'), str) and es['summary'].strip():
                    stories[i]['summary'] = es['summary'][:1200]

    order = decision.get('order')
    if isinstance(order, list) and order and len(stories) > 1:
        by_url = {}
        for s in stories:
            by_url.setdefault(str(s.get('url', '')), s)
        ordered = []
        used = set()
        for url in order:
            if isinstance(url, str) and url in by_url and url not in used:
                ordered.append(by_url[url])
                used.add(url)
        for s in stories:
            url = str(s.get('url', ''))
            if url not in used:
                ordered.append(s)
                used.add(url)
        if len(ordered) == len(stories):
            out['stories'] = ordered
    return out


def load_state(path=STATE_PATH):
    state = read_json(path, {})
    if not isinstance(state, dict):
        state = {}
    decisions = state.get('decisions')
    if not isinstance(decisions, dict):
        decisions = {}
    return {'updated_at': str(state.get('updated_at') or ''), 'decisions': decisions}


def save_state(state, path=STATE_PATH, now=None):
    payload = {
        'updated_at': now or now_iso(),
        'decisions': state.get('decisions') if isinstance(state.get('decisions'), dict) else {},
    }
    write_json(path, payload)
    return payload


def draft_by_id(draft_id):
    """Find a draft in docs/data/drafts.json."""
    doc = read_json(DATA / 'drafts.json', {'drafts': []})
    drafts = doc.get('drafts', []) if isinstance(doc, dict) else []
    for d in drafts:
        if isinstance(d, dict) and d.get('id') == draft_id:
            return d
    return None


def save_local_decision(draft_id, patch, path=STATE_PATH, now=None):
    """Save one reviewer decision to the shared local state file."""
    draft_id = str(draft_id or '').strip()
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    if draft_by_id(draft_id) is None:
        raise ValueError('Draft not found. Reload the page and try again.')
    state = load_state(path)
    merged = merge_decision(state['decisions'].get(draft_id), patch, now=now)
    state['decisions'][draft_id] = merged
    return save_state(state, path=path, now=now)
