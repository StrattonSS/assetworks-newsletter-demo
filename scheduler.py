"""Send scheduled newsletter drafts when their send time is due.

Runs every 5 minutes on GitHub Actions (scheduler.yml), and in a background
thread of the local server when a Brevo key is present. Each scheduled draft
is sent with the shared reviewer edits and story order applied.

The remote run stores state through the GitHub Contents API, so it never
races with reviewers saving decisions in the desk API.
"""
import argparse, base64, copy, datetime, json, os, pathlib, sys, urllib.error, urllib.parse, urllib.request

import desk_store
from publish import add_history, now_iso, read_json, write_json
from send import load_env_file, send_email

# ===== Constants and scheduling rules =====

ROOT = pathlib.Path(__file__).parent
GITHUB_API = 'https://api.github.com'
STATE_PATH = 'state/desk.json'
DRAFTS_PATH = 'docs/data/drafts.json'
STATUS_PATH = 'docs/data/status.json'


class GitHubConflict(Exception):
    pass


def parse_dt(value):
    return desk_store.parse_datetime(value)


def due_items(drafts_doc, state, now):
    """Return (draft, decision) pairs with status scheduled and a due time."""
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    decisions = state.get('decisions', {}) if isinstance(state, dict) else {}
    when = parse_dt(now) if isinstance(now, str) else now
    out = []
    for d in drafts:
        if not isinstance(d, dict) or not d.get('id'):
            continue
        dec = decisions.get(d.get('id'))
        if not isinstance(dec, dict) or dec.get('status') != 'scheduled':
            continue
        if desk_store.claim_is_active(dec, when):
            continue
        due = parse_dt(dec.get('scheduled'))
        if due is None or due > when:
            continue
        out.append((d, dec))
    out.sort(key=lambda pair: str(pair[1].get('scheduled') or ''))
    return out


def apply_sent(decision, result, at):
    dec = dict(decision)
    for key in ('send_error', 'failed_at', 'send_claim'):
        dec.pop(key, None)
    dec.update({
        'status': 'sent',
        'sent_at': at,
        'sent_count': result.get('count', 0),
        'sent_to': result.get('sent_to', []),
        'sent_via': 'scheduled',
    })
    return dec


def apply_failed(decision, error, at):
    dec = dict(decision)
    for key in ('sent_at', 'sent_count', 'sent_to', 'sent_via', 'send_claim'):
        dec.pop(key, None)
    dec.update({
        'status': 'send_failed',
        'send_error': str(error)[:300],
        'failed_at': at,
    })
    return dec


def _history_entry(draft, decision, result, status, at):
    entry = {
        'run_at': at,
        'status': status,
        'subject': str(draft.get('subject', ''))[:180],
        'stories': len(draft.get('stories', [])) if isinstance(draft.get('stories'), list) else 0,
        'draft_id': str(draft.get('id', '')),
        'mode': 'SCHEDULED EMAIL',
    }
    if result is not None:
        entry['recipients'] = result.get('count', 0)
    else:
        entry['error'] = str(decision.get('send_error', ''))[:300]
    return entry


def send_one(draft, decision, transport=None):
    recipients = desk_store.parse_recipients(decision.get('recipients'))
    effective = desk_store.apply_decision(draft, decision)
    return send_email(effective, recipients, transport=transport)


def run_due(drafts_doc, state, status_doc, transport=None, now=None, save_state=None, save_status=None):
    """Send all due drafts. Callbacks persist state and status after each send.

    Returns a list of {'draft_id', 'status', 'error'} results.
    """
    at = now or now_iso()
    state = copy.deepcopy(state) if isinstance(state, dict) else {'decisions': {}}
    state.setdefault('decisions', {})
    status_doc = copy.deepcopy(status_doc) if isinstance(status_doc, dict) else {}
    results = []

    def save_all():
        if save_state:
            save_state(state)
        if save_status:
            save_status(status_doc)

    for draft, decision in due_items(drafts_doc, state, at):
        draft_id = str(draft.get('id'))
        try:
            result = send_one(draft, decision, transport=transport)
        except Exception as exc:
            failed = apply_failed(decision, str(exc), at)
            state['decisions'][draft_id] = failed
            state['updated_at'] = at
            add_history(status_doc, _history_entry(draft, failed, None, 'send_failed', at))
            save_all()
            results.append({'draft_id': draft_id, 'status': 'send_failed', 'error': str(exc)[:300]})
            continue
        sent = apply_sent(decision, result, at)
        state['decisions'][draft_id] = sent
        state['updated_at'] = at
        status_doc['last_send'] = {
            'draft_id': draft_id,
            'at': at,
            'recipients': result.get('count', 0),
            'subject': result.get('subject', draft.get('subject', '')),
            'mode': 'SCHEDULED EMAIL',
        }
        add_history(status_doc, _history_entry(draft, sent, result, 'sent', at))
        save_all()
        results.append({'draft_id': draft_id, 'status': 'sent', 'count': result.get('count', 0)})
    return results


def run_local(base=ROOT, transport=None, now=None):
    """Process due drafts using local files (docs/data and state/desk.json)."""
    base = pathlib.Path(base)
    data = base / 'docs' / 'data'
    state_path = base / 'state' / 'desk.json'
    drafts_doc = read_json(data / 'drafts.json', {'drafts': []})
    state = desk_store.load_state(state_path)
    status_doc = read_json(data / 'status.json', {})
    if not isinstance(status_doc, dict):
        status_doc = {}

    def save_state(new_state):
        desk_store.save_state(new_state, path=state_path, now=now)

    def save_status(new_status):
        write_json(data / 'status.json', new_status)

    return run_due(drafts_doc, state, status_doc, transport=transport, now=now,
                   save_state=save_state, save_status=save_status)


# ===== GitHub transport =====


def github_config():
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('GITHUB_TOKEN is missing.')
    repo = (os.getenv('GITHUB_REPOSITORY', '').strip()
            or os.getenv('GITHUB_REPO', 'StrattonSS/assetworks-newsletter-demo').strip())
    ref = os.getenv('GITHUB_REF_NAME', '').strip() or os.getenv('GITHUB_REF', 'main').strip() or 'main'
    if ref.startswith('refs/heads/'):
        ref = ref[len('refs/heads/'):]
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    return token, repo, ref, api


def _headers(token):
    return {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'assetworks-editorial-desk',
        'content-type': 'application/json',
    }


def _request(method, url, headers, data=None):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status, resp.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf8', 'replace')


def github_read(path, token=None, repo=None, ref=None, api=None):
    """Return (json_obj, sha) for a repo file, or (None, None) when missing."""
    if token is None or repo is None or ref is None or api is None:
        token, repo, ref, api = github_config()
    url = '%s/repos/%s/contents/%s?ref=%s' % (api, repo, urllib.parse.quote(path, safe='/'), urllib.parse.quote(ref, safe=''))
    status, body = _request('GET', url, _headers(token))
    if status == 404:
        return None, None
    if status != 200:
        raise RuntimeError('GitHub could not read %s (HTTP %s).' % (path, status))
    doc = json.loads(body)
    try:
        raw = base64.b64decode(doc.get('content') or '')
        obj = json.loads(raw.decode('utf8') or '{}')
    except (ValueError, TypeError):
        raise RuntimeError('GitHub returned invalid JSON for %s.' % path)
    return obj, doc.get('sha')


def github_write(path, obj, sha, message, token=None, repo=None, ref=None, api=None):
    if token is None or repo is None or ref is None or api is None:
        token, repo, ref, api = github_config()
    url = '%s/repos/%s/contents/%s' % (api, repo, urllib.parse.quote(path, safe='/'))
    content = json.dumps(obj, indent=2, ensure_ascii=False) + '\n'
    payload = {
        'message': message,
        'content': base64.b64encode(content.encode('utf8')).decode('ascii'),
        'branch': ref,
    }
    if sha:
        payload['sha'] = sha
    status, body = _request('PUT', url, _headers(token), json.dumps(payload).encode('utf8'))
    if status in (200, 201):
        return json.loads(body).get('content', {}).get('sha')
    if status in (409, 422):
        raise GitHubConflict('GitHub conflict on %s (HTTP %s).' % (path, status))
    if status == 404:
        raise RuntimeError('GitHub could not find %s (HTTP 404). Check GITHUB_TOKEN Contents permission.' % path)
    raise RuntimeError('GitHub could not write %s (HTTP %s): %s' % (path, status, body[:160]))


# ===== Shared state =====


def private_settings():
    repo = os.getenv('PRIVATE_REPO', '').strip()
    if not repo:
        return None
    token = os.getenv('PRIVATE_GITHUB_TOKEN', '').strip() or os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('PRIVATE_GITHUB_TOKEN or GITHUB_TOKEN must be set to use the private store.')
    ref = os.getenv('PRIVATE_REF', 'main').strip() or 'main'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    return token, repo, ref, api


def read_shared_state(token, repo, ref, api):
    settings = private_settings()
    if settings:
        return github_read('desk.json', *settings)
    return github_read(STATE_PATH, token, repo, ref, api)


def mutate_shared_state(mutator, message, fallback=None, attempts=6):
    settings = private_settings()
    token, repo, ref, api = settings or github_config()
    path = 'desk.json' if settings else STATE_PATH
    last = ''
    for _ in range(attempts):
        obj, sha = github_read(path, token, repo, ref, api)
        if obj is None:
            obj = copy.deepcopy(fallback) if fallback is not None else {}
        new_obj = mutator(copy.deepcopy(obj))
        if new_obj is None:
            new_obj = obj
        try:
            github_write(path, new_obj, sha, message, token, repo, ref, api)
            return new_obj
        except GitHubConflict as exc:
            last = str(exc)
            continue
    raise RuntimeError(last or 'GitHub write conflict.')


def mutate_remote_json(path, mutator, message, fallback=None, attempts=6):
    """Read, change, and write a repo JSON file. Retries on a concurrent write."""
    token, repo, ref, api = github_config()
    last = ''
    for _ in range(attempts):
        obj, sha = github_read(path, token, repo, ref, api)
        if obj is None:
            obj = copy.deepcopy(fallback) if fallback is not None else {}
        new_obj = mutator(copy.deepcopy(obj))
        if new_obj is None:
            new_obj = obj
        try:
            github_write(path, new_obj, sha, message, token, repo, ref, api)
            return new_obj
        except GitHubConflict as exc:
            last = str(exc)
            continue
    raise RuntimeError(last or 'GitHub write conflict.')


def claim_remote_send(draft_id, at):
    """Claim a due scheduled decision for this Actions run with a compare-and-swap write.

    Returns the claimed decision, or None when it is not due or another sender holds it.
    """
    token, repo, ref, api = github_config()
    now_dt = parse_dt(at)
    path = 'desk.json' if private_settings() else STATE_PATH
    for _ in range(5):
        state, sha = read_shared_state(token, repo, ref, api)
        if not isinstance(state, dict):
            return None
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        dec = decisions.get(draft_id)
        if not isinstance(dec, dict) or dec.get('status') != 'scheduled':
            return None
        if desk_store.claim_is_active(dec, now_dt):
            return None
        due = parse_dt(dec.get('scheduled') or '')
        if due is None or now_dt is None or due > now_dt:
            return None
        claimed = dict(dec)
        claimed['send_claim'] = {'by': 'actions', 'at': at}
        decisions[draft_id] = claimed
        next_state = dict(state)
        next_state['decisions'] = decisions
        next_state['updated_at'] = at
        try:
            github_write(path, next_state, sha, 'Claim scheduled send for GitHub Actions sender',
                         token, repo, ref, api)
            return claimed
        except GitHubConflict:
            continue
    return None


def run_remote(now=None, transport=None):
    """Process due drafts using the GitHub API for shared state."""
    if transport is None and os.getenv('ENABLE_REAL_EMAIL_SEND', '').strip() != '1':
        raise RuntimeError('Real email sending disabled. Set ENABLE_REAL_EMAIL_SEND=1 only for an approved test.')
    if transport is None and not os.getenv('PRIVATE_REPO', '').strip():
        raise RuntimeError('Real email sending requires PRIVATE_REPO to keep recipient state private.')
    token, repo, ref, api = github_config()
    drafts_doc, _ = github_read(DRAFTS_PATH, token, repo, ref, api)
    if not isinstance(drafts_doc, dict):
        drafts_doc = {'drafts': []}
    state, _ = read_shared_state(token, repo, ref, api)
    if not isinstance(state, dict):
        state = {'decisions': {}}
    due = due_items(drafts_doc, state, now or now_iso())
    results = []
    for draft, decision in due:
        draft_id = str(draft.get('id'))
        at = now or now_iso()
        decision = claim_remote_send(draft_id, at)
        if decision is None:
            continue
        try:
            result = send_one(draft, decision, transport=transport)
        except Exception as exc:
            failed = apply_failed(decision, str(exc), at)

            def fail_state(latest, draft_id=draft_id, failed=failed):
                decisions = latest.get('decisions') if isinstance(latest.get('decisions'), dict) else {}
                decisions[draft_id] = failed
                latest['decisions'] = decisions
                latest['updated_at'] = at
                return latest

            def fail_status(latest, draft=draft, failed=failed):
                if not isinstance(latest, dict):
                    latest = {}
                add_history(latest, _history_entry(draft, failed, None, 'send_failed', at))
                return latest

            mutate_shared_state(fail_state, 'Record failed scheduled send')
            mutate_remote_json(STATUS_PATH, fail_status, 'Record failed scheduled send')
            results.append({'draft_id': draft_id, 'status': 'send_failed', 'error': str(exc)[:300]})
            continue
        sent = apply_sent(decision, result, at)

        def ok_state(latest, draft_id=draft_id, sent=sent):
            decisions = latest.get('decisions') if isinstance(latest.get('decisions'), dict) else {}
            decisions[draft_id] = sent
            latest['decisions'] = decisions
            latest['updated_at'] = at
            return latest

        def ok_status(latest, draft=draft, result=result):
            if not isinstance(latest, dict):
                latest = {}
            latest['last_send'] = {
                'draft_id': draft_id,
                'at': at,
                'recipients': result.get('count', 0),
                'subject': result.get('subject', draft.get('subject', '')),
                'mode': 'SCHEDULED EMAIL',
            }
            add_history(latest, _history_entry(draft, sent, result, 'sent', at))
            return latest

        mutate_shared_state(ok_state, 'Mark scheduled newsletter sent')
        mutate_remote_json(STATUS_PATH, ok_status, 'Record scheduled send')
        results.append({'draft_id': draft_id, 'status': 'sent', 'count': result.get('count', 0)})
    return results


def main():
    # Calls: scheduler.py:run_local (line 148) or scheduler.py:run_remote (line 344).
    parser = argparse.ArgumentParser(description='Send scheduled newsletter drafts that are due.')
    parser.add_argument('--local', action='store_true', help='Use local files instead of the GitHub API')
    args = parser.parse_args()
    load_env_file()
    if args.local:
        results = run_local()
    else:
        results = run_remote()
    if not results:
        print('No scheduled drafts are due.')
        return
    for item in results:
        if item['status'] == 'sent':
            print('Sent scheduled draft', item['draft_id'], 'to', item.get('count', 0), 'address(es).')
        else:
            print('Scheduled send failed for', item['draft_id'] + ':', item.get('error', ''), file=sys.stderr)
    if any(item['status'] == 'send_failed' for item in results):
        sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('SCHEDULER FAILED:', exc, file=sys.stderr)
        sys.exit(1)
