"""Local demo server: serves docs/, revises drafts, and sends preview emails.

Run: python server.py      (then open http://127.0.0.1:8780)
The GitHub Pages site has no server. There, the page shows the manual workflow steps instead.
"""
import http.server, json, os, pathlib, subprocess, sys, threading
from urllib.parse import urlparse

from compile import compile_draft
from revise import load_env_file, revise_draft
from send import find_draft, send_email

ROOT = pathlib.Path(__file__).parent
DOCS = ROOT / 'docs'
HOST, PORT = '127.0.0.1', 8780
MAX_BODY = 80000
ROOT_DIR = pathlib.Path(__file__).parent
RUN_LOCK = threading.Lock()


def run_agent_now():
    """Run the live agent, then publish its draft. Returns the publish message."""
    if not RUN_LOCK.acquire(blocking=False):
        raise RuntimeError('An agent run is already in progress. Wait for it to finish.')
    try:
        env = dict(os.environ)
        proc = subprocess.run([sys.executable, 'agent.py', '--live'], cwd=str(ROOT_DIR),
                              capture_output=True, text=True, timeout=300, env=env)
        if proc.returncode != 0:
            lines = (proc.stderr or proc.stdout or '').strip().splitlines()
            raise RuntimeError(lines[-1][:300] if lines else 'The agent run failed.')
        pub = subprocess.run([sys.executable, 'publish.py'], cwd=str(ROOT_DIR),
                             capture_output=True, text=True, timeout=60, env=env)
        if pub.returncode != 0:
            lines = (pub.stderr or pub.stdout or '').strip().splitlines()
            raise RuntimeError(lines[-1][:300] if lines else 'Publishing the draft failed.')
        lines = (pub.stdout or '').strip().splitlines()
        return lines[-1][:300] if lines else 'Agent run complete.'
    except subprocess.TimeoutExpired:
        raise RuntimeError('The agent run took too long and was stopped.')
    finally:
        RUN_LOCK.release()


def email_ready():
    return bool(os.getenv('BREVO_API_KEY') and os.getenv('EMAIL_FROM'))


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
        if urlparse(self.path).path == '/api/health':
            has_keys = bool(os.getenv('GROQ_API_KEY') or os.getenv('OPENROUTER_API_KEY'))
            self.send_json(200, {'ok': True, 'mode': 'local', 'ai_ready': has_keys, 'email_ready': email_ready()})
            return
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ('/api/revise', '/api/send', '/api/run', '/api/compile'):
            self.send_json(404, {'ok': False, 'error': 'Unknown path'})
            return
        if path == '/api/run':
            try:
                message = run_agent_now()
                self.send_json(200, {'ok': True, 'message': message})
            except Exception as exc:
                self.send_json(400, {'ok': False, 'error': str(exc)[:400]})
            return
        try:
            length = int(self.headers.get('Content-Length') or 0)
            if length <= 0 or length > MAX_BODY:
                raise ValueError('Invalid request size')
            payload = json.loads(self.rfile.read(length).decode('utf8'))
            if not isinstance(payload, dict):
                raise ValueError('Invalid request')
            if path == '/api/send':
                draft_id = str(payload.get('draft_id') or '')
                override = payload.get('draft') if isinstance(payload.get('draft'), dict) else None
                draft = override if override is not None else find_draft(draft_id)
                result = send_email(draft, payload.get('to'))
                self.send_json(200, {
                    'ok': True,
                    'count': result['count'],
                    'sent_to': result['sent_to'],
                    'subject': result['subject'],
                })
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
    print('AI keys found:', bool(os.getenv('GROQ_API_KEY') or os.getenv('OPENROUTER_API_KEY')))
    print('Email keys found:', email_ready())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('Stopped.')


if __name__ == '__main__':
    main()
