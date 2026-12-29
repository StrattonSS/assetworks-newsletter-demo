"""Local demo server: serves docs/, revises drafts, and sends preview emails.

Run: python server.py      (then open http://127.0.0.1:8780)
The GitHub Pages site has no server. There, the page shows the manual workflow steps instead.
"""
import http.server, importlib.util, json, os, pathlib, subprocess, sys, threading
from urllib.parse import parse_qs, urlparse

import desk_store, progress, scheduler
from compile import compile_draft
from revise import load_env_file, revise_draft
from send import EMAIL_RE, email_hash, find_draft, load_suppressed, send_email

ROOT = pathlib.Path(__file__).parent
DOCS = ROOT / 'docs'
HOST, PORT = '127.0.0.1', 8780
MAX_BODY = 80000
ROOT_DIR = pathlib.Path(__file__).parent
RUN_LOCK = threading.Lock()
CLICK_SPEC = importlib.util.spec_from_file_location('click_api', ROOT / 'api' / 'click.py')
click_api = importlib.util.module_from_spec(CLICK_SPEC)
CLICK_SPEC.loader.exec_module(click_api)
OPEN_SPEC = importlib.util.spec_from_file_location('open_api', ROOT / 'api' / 'open.py')
open_api = importlib.util.module_from_spec(OPEN_SPEC)
OPEN_SPEC.loader.exec_module(open_api)
UNSUB_SPEC = importlib.util.spec_from_file_location('unsubscribe_api', ROOT / 'api' / 'unsubscribe.py')
unsubscribe_api = importlib.util.module_from_spec(UNSUB_SPEC)
UNSUB_SPEC.loader.exec_module(unsubscribe_api)


def run_agent_now(steering=''):
    """Run the live agent, then publish its draft. Returns the publish message."""
    if not RUN_LOCK.acquire(blocking=False):
        raise RuntimeError('An agent run is already in progress. Wait for it to finish.')
    progress.start('Starting the agent')
    try:
        env = dict(os.environ)
        note = ' '.join(str(steering or '').split())[:500]
        if note:
            env['STEERING_NOTE'] = note
        proc = subprocess.run([sys.executable, 'agent.py', '--live'], cwd=str(ROOT_DIR),
                              capture_output=True, text=True, timeout=300, env=env)
        if proc.returncode != 0:
            lines = (proc.stderr or proc.stdout or '').strip().splitlines()
            raise RuntimeError(lines[-1][:300] if lines else 'The agent run failed.')
        progress.step('Publishing the draft to the desk', 'running')
        pub = subprocess.run([sys.executable, 'publish.py'], cwd=str(ROOT_DIR),
                             capture_output=True, text=True, timeout=60, env=env)
        if pub.returncode != 0:
            lines = (pub.stderr or pub.stdout or '').strip().splitlines()
            raise RuntimeError(lines[-1][:300] if lines else 'Publishing the draft failed.')
        lines = (pub.stdout or '').strip().splitlines()
        message = lines[-1][:300] if lines else 'Agent run complete.'
        progress.finish('Run complete', message)
        return message
    except subprocess.TimeoutExpired:
        error = 'The agent run took too long and was stopped.'
        progress.fail(error)
        raise RuntimeError(error)
    except Exception as exc:
        progress.fail(str(exc))
        raise
    finally:
        RUN_LOCK.release()


def email_ready():
    return bool(os.getenv('BREVO_API_KEY') and os.getenv('EMAIL_FROM'))


def start_scheduler():
    """Send due scheduled drafts locally every 20 seconds when Brevo is configured."""
    if not os.getenv('BREVO_API_KEY', '').strip():
        return
    def loop():
        import time
        while True:
            try:
                for item in scheduler.run_local():
                    if item.get('status') == 'sent':
                        print('Sent scheduled draft', item.get('draft_id'))
                    else:
                        print('Scheduled send failed for', item.get('draft_id'), ':', item.get('error', ''))
            except Exception as exc:
                print('Scheduled sender error:', str(exc)[:200])
            time.sleep(20)
    threading.Thread(target=loop, daemon=True).start()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DOCS), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/click':
            query = parse_qs(urlparse(self.path).query)
            draft_id, target = click_api.clicked_url(query)
            person = (query.get('p') or [''])[0]
            variant = (query.get('v') or [''])[0]
            if variant not in ('a', 'b'):
                variant = ''
            try:
                dest = click_api.handle_local_click(draft_id, target, DOCS / 'data', person=person, variant=variant)
            except ValueError:
                self.send_json(400, {'ok': False, 'error': 'Link is not allowed'})
                return
            except Exception:
                try:
                    drafts_doc = click_api.read_local_json(DOCS / 'data' / 'drafts.json', {'drafts': []})
                    click_api.resolve_target(drafts_doc, draft_id, target)
                except Exception:
                    self.send_json(400, {'ok': False, 'error': 'Link is not allowed'})
                    return
                dest = target
            self.send_response(302)
            self.send_header('Location', dest)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if path == '/api/open':
            query = parse_qs(urlparse(self.path).query)
            draft_id = (query.get('d') or [''])[0]
            person = (query.get('p') or [''])[0]
            variant = (query.get('v') or [''])[0]
            if variant not in ('a', 'b'):
                variant = ''
            try:
                open_api.handle_local_open(draft_id, DOCS / 'data', person=person, variant=variant)
            except Exception:
                pass
            gif = open_api.GIF
            self.send_response(200)
            self.send_header('Content-Type', 'image/gif')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(gif)))
            self.end_headers()
            self.wfile.write(gif)
            return
        if path == '/api/unsubscribe':
            query = parse_qs(urlparse(self.path).query)
            token = (query.get('t') or [''])[0]
            try:
                unsubscribe_api.handle_local_unsubscribe(token, ROOT / 'state')
            except Exception:
                body = b'<!doctype html><html><body><h1>Invalid unsubscribe link</h1></body></html>'
                self.send_response(400)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<title>You are unsubscribed</title></head>'
                    '<body style="font-family:Arial,sans-serif;padding:32px;color:#323e48">'
                    '<h1>You are unsubscribed</h1>'
                    '<p>You will not get future newsletter demo emails from AssetWorks Facilities at this address. '
                    'If you unsubscribed by mistake, select Resubscribe.</p>'
                    '<form method="post" action="/api/unsubscribe?t=%s" style="margin-top:20px">'
                    '<button type="submit" style="background:#8e1537;color:#ffffff;border:0;border-radius:6px;'
                    'padding:10px 18px;font-size:14px;font-weight:bold;cursor:pointer">Resubscribe</button>'
                    '<input type="hidden" name="action" value="resubscribe"></form>'
                    '</body></html>' % token).encode('utf8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/health':
            has_keys = bool(os.getenv('GROQ_API_KEY') or os.getenv('OPENROUTER_API_KEY') or os.getenv('GEMINI_API_KEY') or (os.getenv('CLOUDFLARE_ACCOUNT_ID') and os.getenv('CLOUDFLARE_API_TOKEN')))
            self.send_json(200, {'ok': True, 'mode': 'local', 'ai_ready': has_keys, 'email_ready': email_ready(),
                                 'state_ready': True, 'schedule_ready': True,
                                 'required_approvals': desk_store.required_approvals()})
            return
        if path == '/api/run-progress':
            self.send_json(200, {'ok': True, 'progress': progress.read()})
            return
        if path == '/api/state':
            try:
                desk_store.purge_local_discarded()
            except Exception:
                pass
            state = desk_store.load_state()
            self.send_json(200, {'ok': True, 'updated_at': state['updated_at'], 'decisions': state['decisions']})
            return
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ('/api/revise', '/api/send', '/api/run', '/api/compile', '/api/state', '/api/decision', '/api/delete', '/api/subscribers', '/api/unsubscribe'):
            self.send_json(404, {'ok': False, 'error': 'Unknown path'})
            return
        try:
            length = int(self.headers.get('Content-Length') or 0)
            if length > MAX_BODY:
                raise ValueError('Invalid request size')
            payload = {}
            if length > 0:
                payload = json.loads(self.rfile.read(length).decode('utf8'))
                if not isinstance(payload, dict):
                    raise ValueError('Invalid request')
            if path == '/api/run':
                message = run_agent_now(str(payload.get('steering') or ''))
                self.send_json(200, {'ok': True, 'message': message})
                return
            if length <= 0:
                raise ValueError('Invalid request size')
            if path == '/api/unsubscribe':
                query = parse_qs(urlparse(self.path).query)
                token = (query.get('t') or [''])[0]
                try:
                    unsubscribe_api.handle_local_resubscribe(token, ROOT / 'state')
                except Exception:
                    body = b'<!doctype html><html><body><h1>Invalid unsubscribe link</h1></body></html>'
                    self.send_response(400)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = b'<!doctype html><html><body><h1>You are subscribed again</h1></body></html>'
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == '/api/state':
                try:
                    desk_store.purge_local_discarded()
                except Exception:
                    pass
                state = desk_store.load_state()
                self.send_json(200, {'ok': True, 'updated_at': state['updated_at'], 'decisions': state['decisions']})
                return
            if path == '/api/delete':
                saved, deleted = desk_store.delete_local_discarded(payload.get('draft_id'))
                self.send_json(200, {'ok': True, 'deleted': deleted,
                                     'updated_at': saved['updated_at'], 'decisions': saved['decisions']})
                return
            if path == '/api/decision':
                draft_id = str(payload.get('draft_id') or '')
                draft = find_draft(draft_id)
                try:
                    desk_store.purge_local_discarded()
                except Exception:
                    pass
                state = desk_store.load_state()
                merged = desk_store.merge_decision(state['decisions'].get(draft_id), payload.get('patch'),
                                                   approver=str(payload.get('by') or 'local reviewer')[:120],
                                                   required=desk_store.required_approvals())
                state['decisions'][draft_id] = merged
                saved = desk_store.save_state(state)
                self.send_json(200, {'ok': True, 'updated_at': saved['updated_at'], 'decisions': saved['decisions']})
                return
            if path == '/api/subscribers':
                sub_path = ROOT / 'state' / 'subscribers.json'
                try:
                    doc = json.loads(sub_path.read_text(encoding='utf8'))
                except (OSError, ValueError):
                    doc = {}
                raw_items = [str(x).strip() for x in doc.get('subscribers', []) if isinstance(x, str) and EMAIL_RE.match(str(x).strip())]
                blocked = load_suppressed()
                items = [x for x in raw_items if email_hash(x) not in blocked]
                op = str(payload.get('op') or 'list').strip().lower()
                extra = {}
                if op == 'add':
                    email = str(payload.get('email') or '').strip()
                    if not EMAIL_RE.match(email):
                        raise ValueError('Invalid email address.')
                    token = email_hash(email)
                    readded = token in blocked
                    if readded:
                        if not payload.get('confirm_readd'):
                            self.send_json(200, {'ok': True, 'needs_confirm': True, 'unsubscribed': [email],
                                                 'email': email, 'subscribers': items, 'private_store': True})
                            return
                        new_blocked = set(blocked) - {token}
                        items = [x for x in raw_items if email_hash(x) not in new_blocked]
                        if email.lower() not in {x.lower() for x in items} and len(items) >= desk_store.MAX_RECIPIENTS:
                            raise ValueError('The subscriber list is full (%d addresses).' % desk_store.MAX_RECIPIENTS)
                        unsubscribe_api.handle_local_resubscribe(token, ROOT / 'state')
                        blocked = new_blocked
                        extra['readded'] = True
                    elif len(items) >= desk_store.MAX_RECIPIENTS:
                        raise ValueError('The subscriber list is full (%d addresses).' % desk_store.MAX_RECIPIENTS)
                    if email.lower() not in {x.lower() for x in items}:
                        items.append(email)
                elif op == 'remove':
                    email = str(payload.get('email') or '').strip().lower()
                    if not email:
                        raise ValueError('Email address is missing.')
                    kept = [x for x in items if x.lower() != email]
                    extra['removed'] = len(kept) != len(items)
                    items = kept
                if op == 'import':
                    emails, invalid = desk_store.parse_subscriber_csv(payload.get('csv'))
                    if not emails:
                        raise ValueError('No email addresses found in the CSV file.')
                    blocked_emails = []
                    for address in emails:
                        if email_hash(address) in blocked and address.lower() not in {x.lower() for x in blocked_emails}:
                            blocked_emails.append(address)
                    if blocked_emails:
                        if not payload.get('confirm_readd'):
                            self.send_json(200, {'ok': True, 'needs_confirm': True, 'unsubscribed': blocked_emails,
                                                 'subscribers': items, 'private_store': True})
                            return
                        new_blocked = set(blocked) - {email_hash(x) for x in blocked_emails}
                        items = [x for x in raw_items if email_hash(x) not in new_blocked]
                    else:
                        new_blocked = blocked
                    have = {x.lower() for x in items}
                    blocked_lower = {x.lower() for x in blocked_emails}
                    new = [x for x in emails if x.lower() not in have]
                    added = len([x for x in new if x.lower() not in blocked_lower])
                    duplicates = len([x for x in emails if x.lower() in have and x.lower() not in blocked_lower])
                    if len(items) + len(new) > desk_store.MAX_RECIPIENTS:
                        raise ValueError('The CSV adds %d new addresses. The list limit is %d and it has %d now.' % (len(new), desk_store.MAX_RECIPIENTS, len(items)))
                    if blocked_emails:
                        for address in blocked_emails:
                            unsubscribe_api.handle_local_resubscribe(email_hash(address), ROOT / 'state')
                        blocked = new_blocked
                    items = items + new
                    extra = {'added': added, 'duplicates': duplicates, 'invalid': invalid,
                             'readded': len(blocked_emails)}
                if op in ('add', 'remove', 'import'):
                    sub_path.parent.mkdir(parents=True, exist_ok=True)
                    sub_path.write_text(json.dumps({'subscribers': items}, indent=2) + '\n', encoding='utf8')
                result = {'ok': True, 'subscribers': items, 'private_store': True}
                result.update(extra)
                self.send_json(200, result)
                return
            if path == '/api/send':
                draft_id = str(payload.get('draft_id') or '')
                draft = find_draft(draft_id)
                state = desk_store.load_state()
                effective = desk_store.apply_decision(draft, state['decisions'].get(draft_id))
                to = payload.get('to')
                if isinstance(to, str) and to.strip().lower() == 'subscribers':
                    try:
                        sub_doc = json.loads((ROOT / 'state' / 'subscribers.json').read_text(encoding='utf8'))
                    except (OSError, ValueError):
                        sub_doc = {}
                    to = [str(x).strip() for x in sub_doc.get('subscribers', []) if isinstance(x, str) and EMAIL_RE.match(str(x).strip())]
                    if not to:
                        raise RuntimeError('No subscribers yet. Add addresses in the Subscribers panel.')
                result = send_email(effective, to)
                reply = {
                    'ok': True,
                    'count': result['count'],
                    'sent_to': result['sent_to'],
                    'subject': result['subject'],
                }
                try:
                    decisions = dict(state['decisions'])
                    decisions[draft_id] = desk_store.manual_send_decision(decisions.get(draft_id), result, user='reviewer')
                    saved = desk_store.save_state({'decisions': decisions})
                    reply['decisions'] = saved['decisions']
                except Exception:
                    pass
                self.send_json(200, reply)
                return
            if path == '/api/compile':
                result = compile_draft(payload.get('selections'), str(payload.get('notes') or ''))
                self.send_json(200, {
                    'ok': True,
                    'draft': result['draft'],
                    'model': result['model'],
                    'change_summary': result['change_summary'],
                })
                return
            result = revise_draft(str(payload.get('draft_id') or ''), str(payload.get('notes') or ''))
            self.send_json(200, {
                'ok': True,
                'draft': result['draft'],
                'model': result['model'],
                'change_summary': result['change_summary'],
            })
        except Exception as exc:
            self.send_json(400, {'ok': False, 'error': str(exc)[:400]})

    def end_headers(self):
        if not urlparse(self.path).path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-store')
        super().end_headers()


def main():
    load_env_file()
    port = int(os.getenv('PORT', PORT))
    server = http.server.ThreadingHTTPServer((HOST, port), Handler)
    print('Local editorial desk: http://%s:%d' % (HOST, port))
    print('AI keys found:', bool(os.getenv('GROQ_API_KEY') or os.getenv('OPENROUTER_API_KEY') or os.getenv('GEMINI_API_KEY') or (os.getenv('CLOUDFLARE_ACCOUNT_ID') and os.getenv('CLOUDFLARE_API_TOKEN'))))
    print('Email keys found:', email_ready())
    try:
        removed = desk_store.purge_local_discarded()
        if removed:
            print('Permanently removed %d discarded draft(s) older than 30 days.' % len(removed))
    except Exception:
        pass
    start_scheduler()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('Stopped.')


if __name__ == '__main__':
    main()
