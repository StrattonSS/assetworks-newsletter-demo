"""Free self-hosted click counter and redirect for newsletter links.

GET /api/click?d=<draft id>&u=<encoded target URL>

1. Check that the target is a link in that draft, or an official AssetWorks link.
2. Add one click to docs/data/clicks.json in the GitHub repo.
3. Redirect (302) to the target page.

If the target is not allowed, return 400. If saving the count fails, still
redirect to the allowed target so a reader never sees a broken link.

This file is self-contained on purpose, so the Vercel function has no local
imports. It uses the same GITHUB_TOKEN / GITHUB_REPO / GITHUB_REF settings as
the desk API (Contents read and write).
"""
import base64, datetime, json, os, pathlib, re, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler

GITHUB_API = 'https://api.github.com'
DRAFTS_PATH = 'docs/data/drafts.json'
CLICKS_PATH = 'docs/data/clicks.json'
CONTACT_URL = 'https://www.goassetworks.com/contact-us'
EVENTS_URL = 'https://www.goassetworks.com/events'
DRAFT_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,120}$')
OFFICIAL_TARGET = re.compile(
    r'^https://www\.goassetworks\.com/[^\s]*$'
    r'|^https://fac\.goassetworks\.com/[^\s]*$'
    r'|^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{6,}(?:&[^\s]+)?$'
)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def links_for_draft(draft):
    """Return {url: {'label': ..., 'kind': ...}} for the links in one draft."""
    out = {}

    def add(url, label, kind):
        url = str(url or '').strip()
        if not url.startswith(('https://', 'http://')):
            return
        if url not in out:
            out[url] = {'label': str(label or url)[:200], 'kind': kind}

    if not isinstance(draft, dict):
        return out
    stories = draft.get('stories') if isinstance(draft.get('stories'), list) else []
    for s in stories:
        if isinstance(s, dict):
            add(s.get('url'), s.get('source_title') or s.get('heading'), 'story')
    events = draft.get('events') if isinstance(draft.get('events'), list) else []
    for e in events:
        if isinstance(e, dict):
            add(e.get('url'), e.get('title'), 'event')
    add(draft.get('events_url') or EVENTS_URL, 'Events calendar', 'events')
    spot = draft.get('spotlight')
    if isinstance(spot, dict):
        add(spot.get('url'), spot.get('product') or spot.get('heading'), 'spotlight')
    add(CONTACT_URL, 'Contact us', 'contact')
    return out


def resolve_target(drafts_doc, draft_id, target):
    """Return (label, kind) for an allowed target, or raise ValueError."""
    draft_id = str(draft_id or '').strip()
    target = str(target or '').strip()
    if not DRAFT_ID_RE.match(draft_id):
        raise ValueError('Invalid draft ID')
    if not target.startswith('https://') or len(target) > 1000:
        raise ValueError('Invalid target URL')
    drafts = drafts_doc.get('drafts') if isinstance(drafts_doc, dict) and isinstance(drafts_doc.get('drafts'), list) else []
    draft = next((d for d in drafts if isinstance(d, dict) and str(d.get('id')) == draft_id), None)
    if draft is not None:
        links = links_for_draft(draft)
        if target in links:
            return links[target]['label'], links[target]['kind']
    if OFFICIAL_TARGET.match(target):
        return 'AssetWorks link', 'link'
    raise ValueError('Link is not allowed')


def update_clicks_doc(doc, draft_id, target, label, kind, now, person='', variant=''):
    """Add one click to a clicks document and return it."""
    if not isinstance(doc, dict):
        doc = {}
    drafts = doc.get('drafts') if isinstance(doc.get('drafts'), dict) else {}
    entry = drafts.get(draft_id) if isinstance(drafts.get(draft_id), dict) else {}
    links = entry.get('links') if isinstance(entry.get('links'), dict) else {}
    link = links.get(target) if isinstance(links.get(target), dict) else {}
    entry['clicks'] = int(entry.get('clicks') or 0) + 1
    link['clicks'] = int(link.get('clicks') or 0) + 1
    link['label'] = str(label or link.get('label') or target)[:200]
    link['kind'] = str(kind or link.get('kind') or 'link')[:40]
    link.setdefault('first_at', now)
    link['last_at'] = now
    links[target] = link
    entry['links'] = links
    entry.setdefault('first_click_at', now)
    entry['last_click_at'] = now
    if variant in ('a', 'b'):
        variants = entry.get('variants') if isinstance(entry.get('variants'), dict) else {}
        v = variants.get(variant) if isinstance(variants.get(variant), dict) else {}
        v['clicks'] = int(v.get('clicks') or 0) + 1
        variants[variant] = v
        entry['variants'] = variants
    if person:
        people = entry.get('people') if isinstance(entry.get('people'), dict) else {}
        p = people.get(person) if isinstance(people.get(person), dict) else {}
        p['clicks'] = int(p.get('clicks') or 0) + 1
        p['last_at'] = now
        people[person] = p
        entry['people'] = people
        everyone = doc.get('people') if isinstance(doc.get('people'), dict) else {}
        g = everyone.get(person) if isinstance(everyone.get(person), dict) else {}
        g['clicks'] = int(g.get('clicks') or 0) + 1
        g['last_at'] = now
        gdrafts = g.get('drafts') if isinstance(g.get('drafts'), dict) else {}
        gd = gdrafts.get(draft_id) if isinstance(gdrafts.get(draft_id), dict) else {}
        gd['clicks'] = int(gd.get('clicks') or 0) + 1
        gdrafts[draft_id] = gd
        g['drafts'] = gdrafts
        everyone[person] = g
        doc['people'] = everyone
    drafts[draft_id] = entry
    if len(drafts) > 100:
        ordered = sorted(drafts.items(), key=lambda item: str((item[1] or {}).get('last_click_at') or ''))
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
    """Return (obj, sha) for a repo JSON file. obj is None when it is missing."""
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
    """Write a repo JSON file. Return True on success, False on a conflict."""
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/contents/%s' % (api, repo, urllib.parse.quote(path, safe='/'))
    content = json.dumps(obj, indent=2, ensure_ascii=False) + '\n'
    payload = {
        'message': message,
        'content': base64.b64encode(content.encode('utf8')).decode('ascii'),
        'branch': ref,
    }
    if sha:
        payload['sha'] = sha
    status, body = (poster or _request)('PUT', url, _headers(token), json.dumps(payload).encode('utf8'))
    if status in (200, 201):
        return True
    if status in (409, 422):
        return False
    raise RuntimeError('GitHub could not save %s (HTTP %s): %s' % (path, status, body[:160]))


def record_click(draft_id, target, label, kind, getter=None, poster=None, now=None, attempts=5, person='', variant=''):
    """Add one click to docs/data/clicks.json, retrying on a write conflict."""
    for _ in range(attempts):
        doc, sha = github_read_json(CLICKS_PATH, getter=getter)
        doc = update_clicks_doc(doc, draft_id, target, label, kind, now or now_iso(), person=person, variant=variant)
        if github_write_json(CLICKS_PATH, doc, sha, 'Count newsletter link click', poster=poster):
            return doc
    raise RuntimeError('Click count write conflict.')


def count_click(draft_id, target, getter=None, poster=None, now=None, person='', variant=''):
    """Validate a click, save it, and return the target URL. Raises ValueError if not allowed."""
    drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
    label, kind = resolve_target(drafts_doc, draft_id, target)
    try:
        record_click(draft_id, target, label, kind, getter=getter, poster=poster, now=now, person=person, variant=variant)
    except Exception:
        pass
    return target


def read_local_json(path, default):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf8'))
    except (OSError, ValueError):
        return default


def write_local_json(path, value):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


def handle_local_click(draft_id, target, data_dir, now=None, person='', variant=''):
    """Count one click with local files (local demo server). Return the target URL."""
    data_dir = pathlib.Path(data_dir)
    drafts_doc = read_local_json(data_dir / 'drafts.json', {'drafts': []})
    label, kind = resolve_target(drafts_doc, draft_id, target)
    path = data_dir / 'clicks.json'
    doc = read_local_json(path, {})
    doc = update_clicks_doc(doc, draft_id, target, label, kind, now or now_iso(), person=person, variant=variant)
    write_local_json(path, doc)
    return target


def clicked_url(query):
    """Return (draft_id, target) from a parsed query string."""
    draft_id = (query.get('d') or [''])[0]
    target = (query.get('u') or [''])[0]
    return draft_id, target


class handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, headers=None, body=b''):
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        draft_id, target = clicked_url(query)
        person = (query.get('p') or [''])[0]
        variant = (query.get('v') or [''])[0]
        if not re.match(r'^[A-Za-z0-9_-]{4,32}$', person or ''):
            person = ''
        if variant not in ('a', 'b'):
            variant = ''
        try:
            target = count_click(draft_id, target, person=person, variant=variant)
        except ValueError:
            body = json.dumps({'ok': False, 'error': 'Link is not allowed'}).encode('utf8')
            self._send(400, {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'}, body)
            return
        self._send(302, {
            'Location': target,
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
        })

    def do_HEAD(self):
        self._send(405, {'Allow': 'GET'})
