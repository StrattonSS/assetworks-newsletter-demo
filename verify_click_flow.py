"""Live check of the deployed click counter.

Run after a Vercel deploy:
    python verify_click_flow.py
    python verify_click_flow.py --base https://your-project.vercel.app

It sends one test click with draft ID test-verify. The desk click report hides
draft IDs that start with test- by default. The test click is still saved in
docs/data/clicks.json.
"""
import argparse, sys, urllib.error, urllib.parse, urllib.request

# --- Configuration ---

ALLOWED_TARGET = 'https://www.goassetworks.com/blog'
BLOCKED_TARGET = 'https://example.com/not-allowed'


# --- HTTP checks ---

class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url):
    opener = urllib.request.build_opener(NoRedirectHandler)
    try:
        with opener.open(url, timeout=20) as response:
            return response.status, response.headers.get('Location', ''), response.read().decode('utf8', 'replace')[:200]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get('Location', ''), exc.read().decode('utf8', 'replace')[:200]


def check_redirect(base):
    good_url = base + '/api/click?d=test-verify&u=' + urllib.parse.quote(ALLOWED_TARGET, safe='')
    bad_url = base + '/api/click?d=test-verify&u=' + urllib.parse.quote(BLOCKED_TARGET, safe='')
    open_url = base + '/api/open?d=test-verify'
    all_ok = True

    code, location, body = fetch(good_url)
    if code == 302 and location == ALLOWED_TARGET:
        print('OK   Allowed link redirects to the target.')
    else:
        all_ok = False
        print('FAIL Allowed link returned HTTP %s, Location %r, body %r' % (code, location, body))

    code, location, body = fetch(bad_url)
    if code == 400:
        print('OK   Other sites are rejected with HTTP 400.')
    else:
        all_ok = False
        print('FAIL Bad link returned HTTP %s, body %r' % (code, body))

    code, location, body = fetch(open_url)
    if code == 200:
        print('OK   Open pixel returns HTTP 200.')
    else:
        all_ok = False
        print('FAIL Open pixel returned HTTP %s' % code)

    return all_ok


# --- Entrypoint ---

def main():
    parser = argparse.ArgumentParser(description='Check that the live click redirect works.')
    parser.add_argument('--base', default='https://assetworks-newsletter-demo.vercel.app')
    args = parser.parse_args()
    base = args.base.strip().rstrip('/')
    all_ok = check_redirect(base)
    print('Result:', 'Click flow is live.' if all_ok else 'Click flow check failed.')
    sys.exit(0 if all_ok else 1)


if __name__ == '__main__':
    main()
