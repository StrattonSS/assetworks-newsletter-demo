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


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def update_opens_doc(doc, draft_id, now, person='', variant=''):
    """Add one open to a clicks document and return it."""
    if not isinstance(doc, dict):
        doc = {}
    drafts = doc.get('drafts') if isinstance(doc.get('drafts'), dict) else {}
    entry = drafts.get(draft_id) if isinstance(drafts.get(draft_id), dict) else {}
    entry['opens'] = int(entry.get('opens') or 0) + 1
    entry.setdefault('first_open_at', now)
    entry['last_open_at'] = now
    if variant in ('a', 'b'):
        variants = entry.get('variants') if isinstance(entry.get('variants'), dict) else {}
        v = variants.get(variant) if isinstance(variants.get(variant), dict) else {}
        v['opens'] = int(v.get('opens') or 0) + 1
        variants[variant] = v
        entry['variants'] = variants
    if person:
        people = entry.get('people') if isinstance(entry.get('people'), dict) else {}
        p = people.get(person) if isinstance(people.get(person), dict) else {}
        p['opens'] = int(p.get('opens') or 0) + 1
        p['last_at'] = now
        people[person] = p
        entry['people'] = people
        everyone = doc.get('people') if isinstance(doc.get('people'), dict) else {}
        g = everyone.get(person) if isinstance(everyone.get(person), dict) else {}
        g['opens'] = int(g.get('opens') or 0) + 1
        g['last_at'] = now
        gdrafts = g.get('drafts') if isinstance(g.get('drafts'), dict) else {}
        gd = gdrafts.get(draft_id) if isinstance(gdrafts.get(draft_id), dict) else {}
        gd['opens'] = int(gd.get('opens') or 0) + 1
        gdrafts[draft_id] = gd
        g['drafts'] = gdrafts
        everyone[person] = g
        doc['people'] = everyone
    drafts[draft_id] = entry
    if len(drafts) > 100:
        ordered = sorted(drafts.items(), key=lambda item: str((item[1] or {}).get('last_open_at') or (item[1] or {}).get('last_click_at') or ''))
        drafts = dict(ordered[-100:])
    doc['drafts'] = drafts
    doc['updated_at'] = now
    return doc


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
                record_open(draft_id, person=person, variant=variant)
            except Exception:
                pass
        self._gif()

    def do_HEAD(self):
        self._gif()
