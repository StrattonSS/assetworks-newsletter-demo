"""Shared editorial desk state: reviewer edits, story order, approvals, and schedules.

The state lives in one JSON file so every connected reviewer sees the same edits,
approved drafts, and schedules. The local server uses state/desk.json on disk.
The remote API stores the same file in the GitHub repo through the Contents API.
"""
import copy, csv, datetime, io, json, os, pathlib, re

ROOT = pathlib.Path(__file__).parent
STATE_PATH = ROOT / 'state' / 'desk.json'
DATA = ROOT / 'docs' / 'data'
MAX_RECIPIENTS = 200
SEND_CLAIM_TTL_SECONDS = 900
MAX_TEXT = 2000
DISCARD_RETENTION_DAYS = 30
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')
ALLOWED_STATUSES = ('pending', 'approved', 'rejected', 'scheduled', 'discarded')
PATCH_KEYS = ('status', 'notes', 'scheduled', 'recipients', 'edits', 'edits_at', 'order', 'feedback', 'engagement')
SEND_FIELDS = ('sent_at', 'sent_count', 'sent_to', 'sent_via', 'send_error', 'failed_at')
HISTORY_LIMIT = 20


def required_approvals():
    """How many distinct reviewers must approve a draft before it can send."""
    raw = os.getenv('REQUIRED_APPROVALS', '1')
    try:
        value = int(str(raw).strip() or '1')
    except (TypeError, ValueError):
        value = 1
    return max(1, min(value, 3))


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


def claim_is_active(decision, now=None):
    """True when a sender holds a fresh claim on this scheduled send."""
    if not isinstance(decision, dict):
        return False
    claim = decision.get('send_claim')
    if not isinstance(claim, dict):
        return False
    at = parse_datetime(claim.get('at'))
    if at is None:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=datetime.timezone.utc)
    when = now if now is not None else datetime.datetime.now(datetime.timezone.utc)
    if isinstance(when, str):
        when = parse_datetime(when)
        if when is None:
            return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    age = (when - at).total_seconds()
    return -60 <= age < SEND_CLAIM_TTL_SECONDS


def parse_subscriber_csv(text):
    """Read email addresses from CSV text. Returns (emails, invalid_count)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('The CSV file is empty.')
    if len(text) > 500000:
        raise ValueError('The CSV file is too large. The limit is 500 KB.')
    out = []
    seen = set()
    invalid = 0
    for row in csv.reader(io.StringIO(text)):
        for cell in row:
            value = str(cell or '').strip().strip('<>').strip()
            if not value:
                continue
            if EMAIL_RE.match(value):
                key = value.lower()
                if key not in seen:
                    seen.add(key)
                    out.append(value)
            elif '@' in value:
                invalid += 1
    if not out:
        raise ValueError('No email addresses found in the CSV file.')
    return out, invalid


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


def clean_feedback(raw):
    """Validate reviewer feedback: a rating (up or down) and an optional note."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid feedback')
    rating = str(raw.get('rating') or '').strip().lower()
    if rating not in ('up', 'down'):
        raise ValueError('Feedback rating must be up or down.')
    out = {'rating': rating, 'note': clean_text(raw.get('note'), 500)}
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        out['by'] = clean_text(raw.get('by'), 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            out['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
    return out


def _clean_count(value, label):
    if value is None or value == '':
        return 0
    if isinstance(value, bool):
        raise ValueError('Invalid ' + label)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(label + ' must be a whole number.')
    if number < 0 or number > 1000000:
        raise ValueError(label + ' must be between 0 and 1000000.')
    return number


def clean_engagement(raw):
    """Validate a sent-issue engagement snapshot: opens, clicks, best story, note."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid engagement')
    out = {
        'opens': _clean_count(raw.get('opens'), 'Opens'),
        'clicks': _clean_count(raw.get('clicks'), 'Clicks'),
        'top_story': clean_text(raw.get('top_story'), 300),
        'note': clean_text(raw.get('note'), 500),
    }
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        out['by'] = clean_text(raw['by'], 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            out['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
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
    if 'feedback' in patch:
        clean['feedback'] = clean_feedback(patch.get('feedback'))
    if 'engagement' in patch:
        clean['engagement'] = clean_engagement(patch.get('engagement'))
    if not clean:
        raise ValueError('Nothing to save')
    return clean


def merge_decision(existing, patch, now=None, approver=None, required=None):
    """Apply a clean patch to one draft decision. Raises ValueError on bad state.

    Two-person approval: when required is 2 or more, status becomes approved only
    after that many distinct reviewers approve. Every change appends to history.
    """
    existing = dict(existing) if isinstance(existing, dict) else {}
    clean = clean_patch(patch)
    required = 1 if required is None else max(1, min(int(required), 3))
    approver_name = clean_text(approver, 120) or 'reviewer'
    merged = dict(existing)
    prev_status = existing.get('status') or 'pending'
    at = now or now_iso()
    approvals = [a for a in (existing.get('approvals') if isinstance(existing.get('approvals'), list) else [])
                 if isinstance(a, dict) and a.get('by')]
    for key, value in clean.items():
        if key == 'edits' and value is None:
            merged.pop('edits', None)
            merged.pop('edits_at', None)
        elif key == 'edits_at' and value is None:
            merged.pop('edits_at', None)
        elif value is None and key in ('order', 'scheduled', 'recipients', 'feedback', 'engagement'):
            merged.pop(key, None)
        elif key == 'feedback' and isinstance(value, dict):
            fb = dict(value)
            fb.setdefault('by', approver_name)
            fb.setdefault('at', at)
            merged['feedback'] = fb
        elif key == 'engagement' and isinstance(value, dict):
            eg = dict(value)
            eg.setdefault('by', approver_name)
            eg.setdefault('at', at)
            merged['engagement'] = eg
        else:
            merged[key] = value
    if any(k in clean for k in ('status', 'scheduled', 'recipients')):
        merged.pop('send_claim', None)
    action = ''
    detail = ''
    if 'status' in clean:
        target = clean['status']
        if target in ('pending', 'approved', 'rejected', 'discarded'):
            if 'scheduled' not in clean:
                merged.pop('scheduled', None)
            if 'recipients' not in clean:
                merged.pop('recipients', None)
        for key in SEND_FIELDS:
            merged.pop(key, None)
        if target == 'approved':
            if not any(str(a.get('by')) == approver_name for a in approvals):
                approvals.append({'by': approver_name, 'at': at})
                if len(approvals) >= required:
                    merged['status'] = 'approved'
                    action = 'Approved'
                    detail = ('%d of %d approvals' % (len(approvals), required)) if required > 1 else ''
                else:
                    merged['status'] = prev_status if prev_status in ('pending', 'rejected') else 'pending'
                    action = 'Approval recorded'
                    detail = '%d of %d approvals' % (len(approvals), required)
            else:
                if len(approvals) >= required:
                    merged['status'] = 'approved'
                else:
                    merged['status'] = prev_status if prev_status in ('pending', 'rejected') else 'pending'
            merged['approvals'] = approvals
        elif target in ('rejected', 'pending'):
            merged.pop('approvals', None)
            approvals = []
            action = 'Rejected' if target == 'rejected' else 'Moved to review'
        elif target == 'discarded':
            merged.pop('approvals', None)
            approvals = []
            action = 'Discarded draft'
        elif target == 'scheduled':
            if required > 1 and len(approvals) < required:
                raise ValueError('This draft needs %d approvals before it can be scheduled.' % required)
            merged['approvals'] = approvals
            if prev_status == 'send_failed':
                action = 'Retry scheduled send'
            else:
                action = 'Scheduled'
                detail = str(clean.get('scheduled') or merged.get('scheduled') or '')
    if merged.get('status') == 'scheduled' or 'scheduled' in clean or 'recipients' in clean:
        if merged.get('status') == 'scheduled':
            if not merged.get('scheduled'):
                raise ValueError('Choose a send date and time.')
            if not merged.get('recipients'):
                raise ValueError('Add at least one email address for the scheduled send.')
    if not action:
        if 'feedback' in clean:
            if clean['feedback'] is None:
                action = 'Reviewer feedback removed'
            else:
                action = 'Reviewer feedback added'
                detail = 'Good pick' if clean['feedback'].get('rating') == 'up' else 'Not useful'
        elif 'engagement' in clean:
            if clean['engagement'] is None:
                action = 'Engagement removed'
            else:
                action = 'Engagement logged'
                detail = '%d opens, %d clicks' % (clean['engagement'].get('opens', 0), clean['engagement'].get('clicks', 0))
        elif 'edits' in clean:
            action = 'Edited draft' if clean['edits'] is not None else 'Edits cleared'
        elif 'order' in clean:
            action = 'Reordered stories' if clean['order'] else 'Reset story order'
        elif any(k in clean for k in ('scheduled', 'recipients')):
            action = 'Schedule updated'
            detail = str(clean.get('scheduled') or merged.get('scheduled') or '')
        elif 'status' in clean:
            action = ''
        else:
            action = 'Updated'
    merged['at'] = at
    if action:
        history = [h for h in (existing.get('history') if isinstance(existing.get('history'), list) else [])
                   if isinstance(h, dict)]
        history.append({'at': at, 'by': approver_name, 'action': action, 'detail': detail})
        merged['history'] = history[-HISTORY_LIMIT:]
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


def manual_send_decision(decision, result, at=None, user='reviewer'):
    """Return a decision marked sent by a manual send."""
    at = at or now_iso()
    dec = dict(decision) if isinstance(decision, dict) else {}
    for key in ('send_claim', 'send_error', 'failed_at'):
        dec.pop(key, None)
    count = result.get('count', 0) if isinstance(result, dict) else 0
    dec.update({
        'status': 'sent',
        'sent_at': at,
        'sent_count': count,
        'sent_to': list(result.get('sent_to', [])) if isinstance(result, dict) else [],
        'sent_via': 'manual',
        'at': at,
    })
    history = dec.get('history') if isinstance(dec.get('history'), list) else []
    history = list(history)
    history.append({
        'at': at,
        'by': user or 'reviewer',
        'action': 'Sent manually',
        'detail': ('%d address' % count) + ('' if count == 1 else 'es'),
    })
    dec['history'] = history[-HISTORY_LIMIT:]
    return dec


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


def _utc_datetime(value):
    if value is None:
        return None
    dt = parse_datetime(value) if not isinstance(value, datetime.datetime) else value
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def discarded_at(decision):
    """When this decision last moved to discarded, or None when it is not discarded."""
    if not isinstance(decision, dict) or decision.get('status') != 'discarded':
        return None
    history = decision.get('history') if isinstance(decision.get('history'), list) else []
    for item in reversed(history):
        if isinstance(item, dict) and item.get('action') == 'Discarded draft':
            at = _utc_datetime(item.get('at'))
            if at is not None:
                return at
    return _utc_datetime(decision.get('at'))


def expired_discarded_ids(decisions, now=None, days=DISCARD_RETENTION_DAYS):
    """Draft IDs that stayed in discarded for at least days."""
    when = _utc_datetime(now) or datetime.datetime.now(datetime.timezone.utc)
    cutoff = when - datetime.timedelta(days=max(1, int(days)))
    out = []
    for draft_id, decision in (decisions or {}).items():
        if not isinstance(draft_id, str):
            continue
        at = discarded_at(decision)
        if at is not None and at <= cutoff:
            out.append(draft_id)
    return out


def purge_discarded(drafts_doc, state, now=None, days=DISCARD_RETENTION_DAYS):
    """Remove expired discarded drafts and their decisions. Returns (drafts_doc, state, removed_ids)."""
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    expired = set(expired_discarded_ids(decisions, now=now, days=days))
    if not expired:
        return drafts_doc, state, []
    source = drafts_doc if isinstance(drafts_doc, dict) else {'drafts': []}
    drafts = source.get('drafts') if isinstance(source.get('drafts'), list) else []
    kept = [d for d in drafts if not (isinstance(d, dict) and d.get('id') in expired)]
    at = now if isinstance(now, str) else (now.isoformat(timespec='seconds').replace('+00:00', 'Z') if isinstance(now, datetime.datetime) else now_iso())
    new_drafts = dict(source)
    new_drafts['drafts'] = kept
    new_state = {'updated_at': at, 'decisions': {k: v for k, v in decisions.items() if k not in expired}}
    return new_drafts, new_state, sorted(expired)


def permanently_delete_discarded(draft_id, drafts_doc, state, now=None):
    """Remove one discarded draft and its decision. Returns (drafts_doc, state, draft_id)."""
    draft_id = str(draft_id or '').strip()
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    decision = decisions.get(draft_id)
    if not isinstance(decision, dict) or decision.get('status') != 'discarded':
        raise ValueError('Only discarded drafts can be permanently removed.')
    source = drafts_doc if isinstance(drafts_doc, dict) else {'drafts': []}
    drafts = source.get('drafts') if isinstance(source.get('drafts'), list) else []
    if not any(isinstance(d, dict) and d.get('id') == draft_id for d in drafts):
        raise ValueError('Draft not found. Reload the page and try again.')
    at = now if isinstance(now, str) else (now.isoformat(timespec='seconds').replace('+00:00', 'Z') if isinstance(now, datetime.datetime) else now_iso())
    new_drafts = dict(source)
    new_drafts['drafts'] = [d for d in drafts if not (isinstance(d, dict) and d.get('id') == draft_id)]
    new_state = {'updated_at': at, 'decisions': {k: v for k, v in decisions.items() if k != draft_id}}
    return new_drafts, new_state, draft_id


def purge_local_discarded(now=None, drafts_path=None, state_path=STATE_PATH, days=DISCARD_RETENTION_DAYS):
    """Remove expired discarded drafts from the local files. Returns the removed draft IDs."""
    drafts_path = pathlib.Path(drafts_path) if drafts_path else DATA / 'drafts.json'
    drafts_doc = read_json(drafts_path, {'drafts': []})
    state = load_state(state_path)
    new_drafts, new_state, removed = purge_discarded(drafts_doc, state, now=now, days=days)
    if removed:
        write_json(drafts_path, new_drafts)
        save_state(new_state, path=state_path, now=new_state.get('updated_at'))
    return removed


def delete_local_discarded(draft_id, now=None, drafts_path=None, state_path=STATE_PATH):
    """Permanently delete one discarded draft from the local files. Returns the saved state."""
    drafts_path = pathlib.Path(drafts_path) if drafts_path else DATA / 'drafts.json'
    drafts_doc = read_json(drafts_path, {'drafts': []})
    state = load_state(state_path)
    new_drafts, new_state, deleted = permanently_delete_discarded(draft_id, drafts_doc, state, now=now)
    write_json(drafts_path, new_drafts)
    return save_state(new_state, path=state_path, now=new_state.get('updated_at')), deleted


def save_local_decision(draft_id, patch, path=STATE_PATH, now=None, approver=None, required=None):
    """Save one reviewer decision to the shared local state file."""
    draft_id = str(draft_id or '').strip()
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    if draft_by_id(draft_id) is None:
        raise ValueError('Draft not found. Reload the page and try again.')
    state = load_state(path)
    if required is None:
        required = required_approvals()
    merged = merge_decision(state['decisions'].get(draft_id), patch, now=now,
                            approver=approver, required=required)
    state['decisions'][draft_id] = merged
    return save_state(state, path=path, now=now)
