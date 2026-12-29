"""Public unsubscribe endpoint for newsletter emails.

GET /api/unsubscribe?t=<hash> adds the email hash to state/suppressions.json
and shows a short confirmation page with a Resubscribe button. POST to the same
URL removes the hash so a reader can fix an accidental unsubscribe. The token
is the SHA-256 hash of the lowercase email, so the email address never appears
in the URL. Only the hash is stored, never the email address itself. The file
is in the public repo on purpose so the GitHub Actions sender can read it too.

This file is self-contained on purpose, so the Vercel function has no local
imports. It uses the same GITHUB_TOKEN / GITHUB_REPO / GITHUB_REF settings as
the desk API (Contents read and write).
"""
import base64, html, json, os, pathlib, re, sys, traceback, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler

GITHUB_API = 'https://api.github.com'
SUPPRESSIONS_PATH = 'state/suppressions.json'
TOKEN_RE = re.compile(r'^[0-9a-f]{64}$')
PAGE = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>%s</title></head><body style="font-family:Arial,sans-serif;padding:32px;color:#323e48">'
        '<h1>%s</h1><p>%s</p>%s</body></html>')
RESUBSCRIBE_FORM = ('<form method="post" action="/api/unsubscribe?t=%s" style="margin-top:20px">'
                    '<button type="submit" style="background:#8e1537;color:#ffffff;border:0;border-radius:6px;'
                    'padding:10px 18px;font-size:14px;font-weight:bold;cursor:pointer">Resubscribe</button></form>')
INVALID_LINK_MESSAGE = ('This link is not valid. Contact facilitysupport@assetworks.com '
                        'and we will remove you from the list.')


# --- Token validation ---

def decode_token(token):
    token = str(token or '').strip().lower()
    if not TOKEN_RE.match(token):
        raise ValueError('Bad token')
    return token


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


def _github_read_json(path, getter=None):
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/contents/%s?ref=%s' % (api, repo, urllib.parse.quote(path, safe='/'), urllib.parse.quote(ref, safe=''))
    status, body = getter('GET', url, _headers(token)) if getter else _request('GET', url, _headers(token))
    if status == 404:
        return None, None
    if status != 200:
        raise RuntimeError('GitHub could not read %s (HTTP %s).' % (path, status))
    try:
        doc = json.loads(body)
        raw = json.loads(base64.b64decode(doc.get('content') or '').decode('utf8') or '{}')
        return raw, doc.get('sha')
    except (ValueError, TypeError):
        raise RuntimeError('GitHub returned invalid JSON for %s.' % path)


def _github_write_json(path, obj, sha, message, poster=None):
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


# --- Suppression data ---

def update_suppression_doc(doc, token, remove=False):
    if not isinstance(doc, dict):
        doc = {}
    hashes = [str(h) for h in doc.get('hashes', []) if isinstance(h, str)]
    if remove:
        hashes = [h for h in hashes if h != token]
    elif token not in hashes:
        hashes.append(token)
    return {'hashes': hashes}


def _update_suppressions(token, remove, message, conflict, getter=None, poster=None, attempts=5):
    for _ in range(attempts):
        doc, sha = _github_read_json(SUPPRESSIONS_PATH, getter=getter)
        new_doc = update_suppression_doc(doc, token, remove=remove)
        if new_doc == doc or _github_write_json(SUPPRESSIONS_PATH, new_doc, sha, message, poster=poster):
            return new_doc
    raise RuntimeError(conflict)


def record_unsubscribe(token, getter=None, poster=None, attempts=5):
    return _update_suppressions(token, False, 'Record newsletter unsubscribe',
                                 'Unsubscribe write conflict.', getter=getter, poster=poster, attempts=attempts)


def record_resubscribe(token, getter=None, poster=None, attempts=5):
    return _update_suppressions(token, True, 'Record newsletter resubscribe',
                                 'Resubscribe write conflict.', getter=getter, poster=poster, attempts=attempts)


# --- Local storage ---

def _handle_local_update(token, state_dir, remove):
    token = decode_token(token)
    path = pathlib.Path(state_dir) / 'suppressions.json'
    try:
        doc = json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        doc = {}
    new_doc = update_suppression_doc(doc, token, remove=remove)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new_doc, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
    return token


def handle_local_unsubscribe(token, state_dir):
    return _handle_local_update(token, state_dir, remove=False)


def handle_local_resubscribe(token, state_dir):
    return _handle_local_update(token, state_dir, remove=True)


# --- HTTP handler ---

def _token_from_path(path):
    query = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
    return (query.get('t') or [''])[0]


def _log_save_error(action, exc):
    print('%s save failed: %s: %s' % (action, type(exc).__name__, exc), file=sys.stderr)
    traceback.print_exc(file=sys.stderr)


class handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _html(self, code, title, message, extra=''):
        body = (PAGE % (html.escape(title), html.escape(title), html.escape(message), extra)).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        token = _token_from_path(self.path)
        try:
            token = decode_token(token)
        except ValueError:
            self._html(400, 'Invalid unsubscribe link', INVALID_LINK_MESSAGE)
            return
        try:
            # Calls: api/unsubscribe.py:record_unsubscribe (line 124)
            record_unsubscribe(token)
        except Exception as exc:
            _log_save_error('Unsubscribe', exc)
            self._html(500, 'Unsubscribe not saved', 'We could not save your unsubscribe right now. Try the link again later, or contact facilitysupport@assetworks.com and we will remove you from the list.')
            return
        self._html(200, 'You are unsubscribed', 'You will not get future newsletter demo emails from AssetWorks Facilities at this address. If you unsubscribed by mistake, select Resubscribe.', RESUBSCRIBE_FORM % html.escape(token, quote=True))

    def do_POST(self):
        token = _token_from_path(self.path)
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            length = 0
        if length > 0:
            self.rfile.read(min(length, 4096))
        try:
            token = decode_token(token)
        except ValueError:
            self._html(400, 'Invalid unsubscribe link', INVALID_LINK_MESSAGE)
            return
        try:
            # Calls: api/unsubscribe.py:record_resubscribe (line 129)
            record_resubscribe(token)
        except Exception as exc:
            _log_save_error('Resubscribe', exc)
            self._html(500, 'Resubscribe not saved', 'We could not save your resubscribe right now. Try again later, or contact facilitysupport@assetworks.com and we will add you back to the list.')
            return
        self._html(200, 'You are subscribed again', 'You will get future newsletter demo emails from AssetWorks Facilities at this address again.')
