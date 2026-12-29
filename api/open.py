"""Free self-hosted open pixel for newsletter emails.

GET /api/open?d=<draft id>[&p=<person token>][&v=a|b]

Adds one open to docs/data/clicks.json and returns a 1x1 transparent GIF.
The endpoint always returns the image, even if saving fails. Set TRACK_OPENS=0
in the sender environment to leave the pixel out of emails.

This file is self-contained on purpose, so the Vercel function has no local
imports. It uses the same GITHUB_TOKEN / GITHUB_REPO / GITHUB_REF settings as
the desk API (Contents read and write).
"""
import base64, datetime, json, os, pathlib, re, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler

GITHUB_API = 'https://api.github.com'
CLICKS_PATH = 'docs/data/clicks.json'
DRAFT_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,120}$')
GIF = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')


# --- Shared helpers ---

def _as_dict(value):
    return value if isinstance(value, dict) else {}


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


# --- Open data ---

def update_opens_doc(doc, draft_id, now, person='', variant=''):
    """Add one open to a clicks document and return it."""
    doc = _as_dict(doc)
    drafts = _as_dict(doc.get('drafts'))
    draft_entry = _as_dict(drafts.get(draft_id))
    draft_entry['opens'] = int(draft_entry.get('opens') or 0) + 1
    draft_entry.setdefault('first_open_at', now)
    draft_entry['last_open_at'] = now

    if variant in ('a', 'b'):
        variants = _as_dict(draft_entry.get('variants'))
        variant_entry = _as_dict(variants.get(variant))
        variant_entry['opens'] = int(variant_entry.get('opens') or 0) + 1
        variants[variant] = variant_entry
        draft_entry['variants'] = variants

    if person:
        people = _as_dict(draft_entry.get('people'))
        person_entry = _as_dict(people.get(person))
        person_entry['opens'] = int(person_entry.get('opens') or 0) + 1
        person_entry['last_at'] = now
        people[person] = person_entry
        draft_entry['people'] = people

        all_people = _as_dict(doc.get('people'))
        person_total = _as_dict(all_people.get(person))
        person_total['opens'] = int(person_total.get('opens') or 0) + 1
        person_total['last_at'] = now
        person_drafts = _as_dict(person_total.get('drafts'))
        person_draft = _as_dict(person_drafts.get(draft_id))
        person_draft['opens'] = int(person_draft.get('opens') or 0) + 1
        person_drafts[draft_id] = person_draft
        person_total['drafts'] = person_drafts
        all_people[person] = person_total
        doc['people'] = all_people

    drafts[draft_id] = draft_entry
    if len(drafts) > 100:
        ordered = sorted(drafts.items(), key=lambda item: str(_as_dict(item[1]).get('last_open_at') or _as_dict(item[1]).get('last_click_at') or ''))
        drafts = dict(ordered[-100:])
    doc['drafts'] = drafts
    doc['updated_at'] = now
    return doc


# --- GitHub storage ---

def github_settings():
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('GITHUB_TOKEN is missing.')
    repo = os.getenv('GITHUB_REPO', 'StrattonSS/assetworks-newsletter-demo').strip() or 'StrattonSS/assetworks-newsletter-demo'
    ref = os.getenv('GITHUB_REF', 'main').strip() or 'main'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    return token, repo, ref, api


def _request(method, url, headers, data=None):
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf8', 'replace')


def _headers(token):
    return {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'assetworks-editorial-desk',
        'content-type': 'application/json',
    }


def github_read_json(path, getter=None):
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/contents/%s?ref=%s' % (api, repo, urllib.parse.quote(path, safe='/'), urllib.parse.quote(ref, safe=''))
    status, body = (getter or _request)('GET', url, _headers(token))
    if status == 404:
        return None, None
    if status != 200:
        raise RuntimeError('GitHub could not read %s (HTTP %s).' % (path, status))
    try:
        doc = json.loads(body)
        raw = base64.b64decode(doc.get('content') or '')
        return json.loads(raw.decode('utf8') or '{}'), doc.get('sha')
    except (ValueError, TypeError):
        raise RuntimeError('GitHub returned invalid JSON for %s.' % path)


def github_write_json(path, obj, sha, message, poster=None):
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/contents/%s' % (api, repo, urllib.parse.quote(path, safe='/'))
    content = json.dumps(obj, indent=2, ensure_ascii=False) + '\n'
    payload = {'message': message, 'content': base64.b64encode(content.encode('utf8')).decode('ascii'), 'branch': ref}
    if sha:
        payload['sha'] = sha
    status, body = (poster or _request)('PUT', url, _headers(token), json.dumps(payload).encode('utf8'))
    if status in (200, 201):
        return True
    if status in (409, 422):
        return False
    raise RuntimeError('GitHub could not save %s (HTTP %s): %s' % (path, status, body[:160]))


def record_open(draft_id, getter=None, poster=None, now=None, person='', variant='', attempts=5):
    """Add one open to docs/data/clicks.json, retrying on a write conflict."""
    for _ in range(attempts):
        doc, sha = github_read_json(CLICKS_PATH, getter=getter)
        doc = update_opens_doc(doc, draft_id, now or now_iso(), person=person, variant=variant)
        if github_write_json(CLICKS_PATH, doc, sha, 'Count newsletter open', poster=poster):
            return doc
    raise RuntimeError('Open count write conflict.')


# --- Local open storage ---

def read_local_json(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf8'))
    except (OSError, ValueError):
        return default


def write_local_json(path, value):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


def handle_local_open(draft_id, data_dir, now=None, person='', variant=''):
    """Count one open with local files (local demo server). Return True on success."""
    if not DRAFT_ID_RE.match(str(draft_id or '')):
        raise ValueError('Invalid draft ID')
    path = pathlib.Path(data_dir) / 'clicks.json'
    doc = read_local_json(path, {})
    doc = update_opens_doc(doc, draft_id, now or now_iso(), person=person, variant=variant)
    write_local_json(path, doc)
    return True


# --- HTTP handler ---

class handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _gif(self):
        self.send_response(200)
        self.send_header('Content-Type', 'image/gif')
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate')
        self.send_header('Content-Length', str(len(GIF)))
        self.end_headers()
        self.wfile.write(GIF)

    def do_GET(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        draft_id = (query.get('d') or [''])[0]
        person = (query.get('p') or [''])[0]
        variant = (query.get('v') or [''])[0]
        if not re.match(r'^[A-Za-z0-9_-]{4,32}$', person or ''):
            person = ''
        if variant not in ('a', 'b'):
            variant = ''
        if DRAFT_ID_RE.match(draft_id or ''):
            try:
                # Calls: api/open.py:record_open (line 141)
                record_open(draft_id, person=person, variant=variant)
            except Exception:
                pass
        self._gif()

    def do_HEAD(self):
        self._gif()
