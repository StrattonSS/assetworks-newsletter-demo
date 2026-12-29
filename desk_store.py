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


# --- Shared helpers ---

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
    claim_time = parse_datetime(claim.get('at'))
    if claim_time is None:
        return False
    if claim_time.tzinfo is None:
        claim_time = claim_time.replace(tzinfo=datetime.timezone.utc)
    current_time = now if now is not None else datetime.datetime.now(datetime.timezone.utc)
    if isinstance(current_time, str):
        current_time = parse_datetime(current_time)
        if current_time is None:
            return False
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=datetime.timezone.utc)
    age_seconds = (current_time - claim_time).total_seconds()
    return -60 <= age_seconds < SEND_CLAIM_TTL_SECONDS


# --- Recipient validation ---

def parse_subscriber_csv(text):
    """Read email addresses from CSV text. Returns (emails, invalid_count)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('The CSV file is empty.')
    if len(text) > 500000:
        raise ValueError('The CSV file is too large. The limit is 500 KB.')
    emails = []
    seen = set()
    invalid_count = 0
    for row in csv.reader(io.StringIO(text)):
        for cell in row:
            value = str(cell or '').strip().strip('<>').strip()
            if not value:
                continue
            if EMAIL_RE.match(value):
                key = value.lower()
                if key not in seen:
                    seen.add(key)
                    emails.append(value)
            elif '@' in value:
                invalid_count += 1
    if not emails:
        raise ValueError('No email addresses found in the CSV file.')
    return emails, invalid_count


def parse_recipients(raw):
    """Accept a string or list of addresses. Return unique valid addresses."""
    if isinstance(raw, str):
        tokens = re.split(r'[\s,;]+', raw.strip())
    elif isinstance(raw, (list, tuple)):
        tokens = [str(item) for item in raw]
    else:
        tokens = []
    emails = []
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
            emails.append(email)
    if not emails:
        raise ValueError('Add at least one email address for the scheduled send.')
    if len(emails) > MAX_RECIPIENTS:
        raise ValueError('Too many recipients. The limit is %d addresses.' % MAX_RECIPIENTS)
    return emails


# --- Decision validation ---

def clean_edits(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid edits')
    cleaned_edits = {
        'subject': clean_text(raw.get('subject'), 180),
        'preheader': clean_text(raw.get('preheader'), 300),
        'intro': clean_text(raw.get('intro'), 1600),
        'stories': [],
    }
    if not cleaned_edits['subject']:
        raise ValueError('Edits need a subject.')
    if not cleaned_edits['intro']:
        raise ValueError('Edits need an intro.')
    stories = raw.get('stories')
    if stories is None:
        stories = []
    if not isinstance(stories, list) or len(stories) > 5:
        raise ValueError('Invalid edits for stories')
    for story in stories:
        if not isinstance(story, dict):
            raise ValueError('Invalid edited story')
        heading = clean_text(story.get('heading'), 180)
        summary = clean_text(story.get('summary'), 1200)
        if not heading or not summary:
            raise ValueError('Each edited story needs a heading and a summary.')
        cleaned_edits['stories'].append({'heading': heading, 'summary': summary})
    return cleaned_edits


def clean_order(raw):
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > 5:
        raise ValueError('Invalid story order')
    urls = []
    for url in raw:
        if not isinstance(url, str) or not url.strip().startswith(('https://', 'http://')):
            raise ValueError('Invalid story URL in order')
        url = url.strip()[:500]
        if url not in urls:
            urls.append(url)
    if not urls:
        return None
    return urls


def clean_feedback(raw):
    """Validate reviewer feedback: a rating (up or down) and an optional note."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid feedback')
    rating = str(raw.get('rating') or '').strip().lower()
    if rating not in ('up', 'down'):
        raise ValueError('Feedback rating must be up or down.')
    cleaned_feedback = {'rating': rating, 'note': clean_text(raw.get('note'), 500)}
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        cleaned_feedback['by'] = clean_text(raw.get('by'), 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            cleaned_feedback['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
    return cleaned_feedback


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
    cleaned_engagement = {
        'opens': _clean_count(raw.get('opens'), 'Opens'),
        'clicks': _clean_count(raw.get('clicks'), 'Clicks'),
        'top_story': clean_text(raw.get('top_story'), 300),
        'note': clean_text(raw.get('note'), 500),
    }
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        cleaned_engagement['by'] = clean_text(raw['by'], 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            cleaned_engagement['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
    return cleaned_engagement


def clean_patch(patch):
    """Validate a reviewer decision patch. Returns only the allowed keys."""
    if not isinstance(patch, dict):
        raise ValueError('Invalid decision')
    cleaned_patch = {}
    if 'status' in patch:
        status = str(patch.get('status') or '')
        if status not in ALLOWED_STATUSES:
            raise ValueError('Invalid review status')
        cleaned_patch['status'] = status
    if 'notes' in patch:
        notes = patch.get('notes')
        if notes is None:
            notes = ''
        if not isinstance(notes, str):
            raise ValueError('Notes must be text')
        cleaned_patch['notes'] = clean_text(notes, 2000)
    if 'edits' in patch:
        cleaned_patch['edits'] = None if patch.get('edits') is None else clean_edits(patch.get('edits'))
    if 'edits_at' in patch:
        cleaned_patch['edits_at'] = parse_iso(patch.get('edits_at')) if patch.get('edits_at') else None
    if 'order' in patch:
        cleaned_patch['order'] = clean_order(patch.get('order'))
    if 'scheduled' in patch:
        cleaned_patch['scheduled'] = parse_iso(patch.get('scheduled')) if patch.get('scheduled') else None
    if 'recipients' in patch:
        raw_recipients = patch.get('recipients')
        cleaned_patch['recipients'] = parse_recipients(raw_recipients) if raw_recipients not in (None, '', []) else None
    if 'feedback' in patch:
        cleaned_patch['feedback'] = clean_feedback(patch.get('feedback'))
    if 'engagement' in patch:
        cleaned_patch['engagement'] = clean_engagement(patch.get('engagement'))
    if not cleaned_patch:
        raise ValueError('Nothing to save')
    return cleaned_patch


# --- Decision merging ---

def _with_author_fields(value, approver_name, timestamp):
    record = dict(value)
    record.setdefault('by', approver_name)
    record.setdefault('at', timestamp)
    return record


def merge_decision(existing, patch, now=None, approver=None, required=None):
    """Apply a clean patch to one draft decision. Raises ValueError on bad state.

    Two-person approval: when required is 2 or more, status becomes approved only
    after that many distinct reviewers approve. Every change appends to history.
    """
    existing_decision = dict(existing) if isinstance(existing, dict) else {}
    # Calls: desk_store.py:clean_patch (line 261)
    cleaned_patch = clean_patch(patch)
    required = 1 if required is None else max(1, min(int(required), 3))
    approver_name = clean_text(approver, 120) or 'reviewer'
    merged = dict(existing_decision)
    previous_status = existing_decision.get('status') or 'pending'
    timestamp = now or now_iso()
    approvals = [item for item in (existing_decision.get('approvals') if isinstance(existing_decision.get('approvals'), list) else [])
                 if isinstance(item, dict) and item.get('by')]

    for key, value in cleaned_patch.items():
        if key == 'edits' and value is None:
            merged.pop('edits', None)
            merged.pop('edits_at', None)
        elif key == 'edits_at' and value is None:
            merged.pop('edits_at', None)
        elif value is None and key in ('order', 'scheduled', 'recipients', 'feedback', 'engagement'):
            merged.pop(key, None)
        elif key in ('feedback', 'engagement') and isinstance(value, dict):
            merged[key] = _with_author_fields(value, approver_name, timestamp)
        else:
            merged[key] = value

    if any(key in cleaned_patch for key in ('status', 'scheduled', 'recipients')):
        merged.pop('send_claim', None)

    action = ''
    detail = ''
    if 'status' in cleaned_patch:
        target_status = cleaned_patch['status']
        if target_status in ('pending', 'approved', 'rejected', 'discarded'):
            if 'scheduled' not in cleaned_patch:
                merged.pop('scheduled', None)
            if 'recipients' not in cleaned_patch:
                merged.pop('recipients', None)
        for field in SEND_FIELDS:
            merged.pop(field, None)
        if target_status == 'approved':
            already_approved = any(str(item.get('by')) == approver_name for item in approvals)
            if not already_approved:
                approvals.append({'by': approver_name, 'at': timestamp})
                if len(approvals) >= required:
                    merged['status'] = 'approved'
                    action = 'Approved'
                    detail = ('%d of %d approvals' % (len(approvals), required)) if required > 1 else ''
                else:
                    merged['status'] = previous_status if previous_status in ('pending', 'rejected') else 'pending'
                    action = 'Approval recorded'
                    detail = '%d of %d approvals' % (len(approvals), required)
            else:
                merged['status'] = 'approved' if len(approvals) >= required else (
                    previous_status if previous_status in ('pending', 'rejected') else 'pending')
            merged['approvals'] = approvals
        elif target_status in ('rejected', 'pending'):
            merged.pop('approvals', None)
            action = 'Rejected' if target_status == 'rejected' else 'Moved to review'
        elif target_status == 'discarded':
            merged.pop('approvals', None)
            action = 'Discarded draft'
        elif target_status == 'scheduled':
            if required > 1 and len(approvals) < required:
                raise ValueError('This draft needs %d approvals before it can be scheduled.' % required)
            merged['approvals'] = approvals
            if previous_status == 'send_failed':
                action = 'Retry scheduled send'
            else:
                action = 'Scheduled'
                detail = str(cleaned_patch.get('scheduled') or merged.get('scheduled') or '')

    if merged.get('status') == 'scheduled' or 'scheduled' in cleaned_patch or 'recipients' in cleaned_patch:
        if merged.get('status') == 'scheduled':
            if not merged.get('scheduled'):
                raise ValueError('Choose a send date and time.')
            if not merged.get('recipients'):
                raise ValueError('Add at least one email address for the scheduled send.')

    if not action:
        if 'feedback' in cleaned_patch:
            if cleaned_patch['feedback'] is None:
                action = 'Reviewer feedback removed'
            else:
                action = 'Reviewer feedback added'
                detail = 'Good pick' if cleaned_patch['feedback'].get('rating') == 'up' else 'Not useful'
        elif 'engagement' in cleaned_patch:
            if cleaned_patch['engagement'] is None:
                action = 'Engagement removed'
            else:
                action = 'Engagement logged'
                detail = '%d opens, %d clicks' % (cleaned_patch['engagement'].get('opens', 0), cleaned_patch['engagement'].get('clicks', 0))
        elif 'edits' in cleaned_patch:
            action = 'Edited draft' if cleaned_patch['edits'] is not None else 'Edits cleared'
        elif 'order' in cleaned_patch:
            action = 'Reordered stories' if cleaned_patch['order'] else 'Reset story order'
        elif any(key in cleaned_patch for key in ('scheduled', 'recipients')):
            action = 'Schedule updated'
            detail = str(cleaned_patch.get('scheduled') or merged.get('scheduled') or '')
        elif 'status' in cleaned_patch:
            action = ''
        else:
            action = 'Updated'

    merged['at'] = timestamp
    if action:
        history = [item for item in (existing_decision.get('history') if isinstance(existing_decision.get('history'), list) else [])
                   if isinstance(item, dict)]
        history.append({'at': timestamp, 'by': approver_name, 'action': action, 'detail': detail})
        merged['history'] = history[-HISTORY_LIMIT:]
    return merged


# --- Draft projection ---

def apply_decision(draft, decision):
    """Return a copy of the draft with shared reviewer edits and story order applied."""
    updated = copy.deepcopy(draft) if isinstance(draft, dict) else {}
    decision = decision if isinstance(decision, dict) else {}
    stories = updated.get('stories') if isinstance(updated.get('stories'), list) else []
    stories = [dict(story) for story in stories if isinstance(story, dict)]
    updated['stories'] = stories

    revised_at = parse_datetime(updated.get('revised_at') or '')
    edits_at = parse_datetime(decision.get('edits_at') or '')
    edits_are_stale = bool(revised_at and edits_at and edits_at < revised_at)
    edits = decision.get('edits') if isinstance(decision.get('edits'), dict) and not edits_are_stale else None
    if edits:
        if isinstance(edits.get('subject'), str) and edits['subject'].strip():
            updated['subject'] = edits['subject'][:180]
        if isinstance(edits.get('preheader'), str):
            updated['preheader'] = edits['preheader'][:300]
        if isinstance(edits.get('intro'), str) and edits['intro'].strip():
            updated['intro'] = edits['intro'][:1600]
        if isinstance(edits.get('stories'), list):
            for index, edited_story in enumerate(edits['stories']):
                if index >= len(stories) or not isinstance(edited_story, dict):
                    continue
                if isinstance(edited_story.get('heading'), str) and edited_story['heading'].strip():
                    stories[index]['heading'] = edited_story['heading'][:180]
                if isinstance(edited_story.get('summary'), str) and edited_story['summary'].strip():
                    stories[index]['summary'] = edited_story['summary'][:1200]

    order = decision.get('order')
    if isinstance(order, list) and order and len(stories) > 1:
        stories_by_url = {}
        for story in stories:
            stories_by_url.setdefault(str(story.get('url', '')), story)
        ordered_stories = []
        used_urls = set()
        for url in order:
            if isinstance(url, str) and url in stories_by_url and url not in used_urls:
                ordered_stories.append(stories_by_url[url])
                used_urls.add(url)
        for story in stories:
            url = str(story.get('url', ''))
            if url not in used_urls:
                ordered_stories.append(story)
                used_urls.add(url)
        if len(ordered_stories) == len(stories):
            updated['stories'] = ordered_stories
    return updated


# --- Send records and local state ---

def manual_send_decision(decision, result, at=None, user='reviewer'):
    """Return a decision marked sent by a manual send."""
    sent_at = at or now_iso()
    updated = dict(decision) if isinstance(decision, dict) else {}
    for key in ('send_claim', 'send_error', 'failed_at'):
        updated.pop(key, None)
    sent_count = result.get('count', 0) if isinstance(result, dict) else 0
    updated.update({
        'status': 'sent',
        'sent_at': sent_at,
        'sent_count': sent_count,
        'sent_to': list(result.get('sent_to', [])) if isinstance(result, dict) else [],
        'sent_via': 'manual',
        'at': sent_at,
    })
    history = list(updated.get('history')) if isinstance(updated.get('history'), list) else []
    history.append({
        'at': sent_at,
        'by': user or 'reviewer',
        'action': 'Sent manually',
        'detail': ('%d address' % sent_count) + ('' if sent_count == 1 else 'es'),
    })
    updated['history'] = history[-HISTORY_LIMIT:]
    return updated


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
    for draft in drafts:
        if isinstance(draft, dict) and draft.get('id') == draft_id:
            return draft
    return None


# --- Discard cleanup ---

def _utc_datetime(value):
    if value is None:
        return None
    parsed = parse_datetime(value) if not isinstance(value, datetime.datetime) else value
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def _timestamp_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.datetime):
        return value.isoformat(timespec='seconds').replace('+00:00', 'Z')
    return now_iso()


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
    expired_ids = []
    for draft_id, decision in (decisions or {}).items():
        if not isinstance(draft_id, str):
            continue
        at = discarded_at(decision)
        if at is not None and at <= cutoff:
            expired_ids.append(draft_id)
    return expired_ids


def purge_discarded(drafts_doc, state, now=None, days=DISCARD_RETENTION_DAYS):
    """Remove expired discarded drafts and their decisions. Returns (drafts_doc, state, removed_ids)."""
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    expired = set(expired_discarded_ids(decisions, now=now, days=days))
    if not expired:
        return drafts_doc, state, []
    source = drafts_doc if isinstance(drafts_doc, dict) else {'drafts': []}
    drafts = source.get('drafts') if isinstance(source.get('drafts'), list) else []
    kept_drafts = [draft for draft in drafts if not (isinstance(draft, dict) and draft.get('id') in expired)]
    new_drafts = dict(source)
    new_drafts['drafts'] = kept_drafts
    new_state = {
        'updated_at': _timestamp_text(now),
        'decisions': {key: value for key, value in decisions.items() if key not in expired},
    }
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
    if not any(isinstance(draft, dict) and draft.get('id') == draft_id for draft in drafts):
        raise ValueError('Draft not found. Reload the page and try again.')
    new_drafts = dict(source)
    new_drafts['drafts'] = [draft for draft in drafts if not (isinstance(draft, dict) and draft.get('id') == draft_id)]
    new_state = {
        'updated_at': _timestamp_text(now),
        'decisions': {key: value for key, value in decisions.items() if key != draft_id},
    }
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
    # Calls: desk_store.py:merge_decision (line 307)
    merged = merge_decision(state['decisions'].get(draft_id), patch, now=now,
                            approver=approver, required=required)
    state['decisions'][draft_id] = merged
    return save_state(state, path=path, now=now)
