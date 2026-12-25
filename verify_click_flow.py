"""Live check of the deployed click counter.

Run after a Vercel deploy:
    python verify_click_flow.py
    python verify_click_flow.py --base https://your-project.vercel.app

It sends one test click with draft ID test-verify. The desk click report hides
draft IDs that start with test- by default. The test click is still saved in
docs/data/clicks.json.
"""
import argparse, sys, urllib.error, urllib.parse, urllib.request

TARGET = 'https://www.goassetworks.com/blog'
BAD = 'https://example.com/not-allowed'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get(url):
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=20) as response:
            return response.status, response.headers.get('Location', ''), response.read().decode('utf8', 'replace')[:200]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get('Location', ''), exc.read().decode('utf8', 'replace')[:200]


def main():
    parser = argparse.ArgumentParser(description='Check that the live click redirect works.')
    parser.add_argument('--base', default='https://assetworks-newsletter-demo.vercel.app')
    args = parser.parse_args()
    base = args.base.strip().rstrip('/')
    good = base + '/api/click?d=test-verify&u=' + urllib.parse.quote(TARGET, safe='')
    bad = base + '/api/click?d=test-verify&u=' + urllib.parse.quote(BAD, safe='')
    open_url = base + '/api/open?d=test-verify'
    ok = True
    code, location, body = get(good)
    if code == 302 and location == TARGET:
        print('OK   Allowed link redirects to the target.')
    else:
        ok = False
        print('FAIL Allowed link returned HTTP %s, Location %r, body %r' % (code, location, body))
    code, location, body = get(bad)
    if code == 400:
        print('OK   Other sites are rejected with HTTP 400.')
    else:
        ok = False
        print('FAIL Bad link returned HTTP %s, body %r' % (code, body))
    code, location, body = get(open_url)
    if code == 200:
        print('OK   Open pixel returns HTTP 200.')
    else:
        ok = False
        print('FAIL Open pixel returned HTTP %s' % code)
    print('Result:', 'Click flow is live.' if ok else 'Click flow check failed.')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
