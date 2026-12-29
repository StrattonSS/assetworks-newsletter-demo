"""Free deliverability checks for the newsletter sender domain.

Checks SPF, DMARC, and an optional DKIM selector through DNS over HTTPS
(Cloudflare or Google public resolver, no account needed).

Run:
    python deliverability.py --domain your-domain.com
    python deliverability.py --domain your-domain.com --dkim-selector brevo

In the desk API and GitHub Actions, the email checks also look for an
unsubscribe link, a mailing address, and common spam words.
"""
import argparse, json, sys, urllib.error, urllib.parse, urllib.request

# ===== DNS lookup =====


def dns_txt(name, resolver='https://cloudflare-dns.com/dns-query', fetcher=None):
    """Return a list of TXT strings for a DNS name, or raise RuntimeError."""
    url = resolver + '?name=' + urllib.parse.quote(name) + '&type=TXT'
    request = urllib.request.Request(url, headers={'accept': 'application/dns-json'})
    try:
        if fetcher:
            status, body = fetcher(url)
        else:
            with urllib.request.urlopen(request, timeout=15) as response:
                status, body = response.status, response.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as exc:
        raise RuntimeError('DNS lookup failed (HTTP %s)' % exc.code)
    except Exception as exc:
        raise RuntimeError('DNS lookup failed: %s' % exc)
    if status != 200:
        raise RuntimeError('DNS lookup failed (HTTP %s)' % status)
    try:
        doc = json.loads(body)
    except ValueError:
        raise RuntimeError('DNS reply was not JSON')
    records = []
    for answer in doc.get('Answer', []) if isinstance(doc, dict) else []:
        if isinstance(answer, dict) and isinstance(answer.get('data'), str):
            text = answer['data'].strip()
            if text.startswith('"') and text.endswith('"'):
                text = text[1:-1]
            records.append(text.replace('" "', ''))
    return records


# ===== Domain checks =====


def check_domain(domain, dkim_selector='', fetcher=None, resolver='https://cloudflare-dns.com/dns-query'):
    """Return a report dict with SPF, DMARC, and optional DKIM results."""
    domain = str(domain or '').strip().lower().strip('.')
    if not domain or '.' not in domain:
        raise ValueError('Enter a domain, for example example.com.')
    report = {'domain': domain, 'checks': []}

    def add(cid, label, ok, detail):
        report['checks'].append({'id': cid, 'label': label, 'ok': bool(ok), 'detail': detail})

    try:
        txts = dns_txt(domain, resolver=resolver, fetcher=fetcher)
        spf = next((t for t in txts if t.lower().startswith('v=spf1')), '')
        add('spf', 'SPF record', bool(spf), spf or 'No SPF record found on the root domain.')
    except RuntimeError as exc:
        add('spf', 'SPF record', False, str(exc))
    try:
        txts = dns_txt('_dmarc.' + domain, resolver=resolver, fetcher=fetcher)
        dmarc = next((t for t in txts if t.lower().startswith('v=dmarc1')), '')
        add('dmarc', 'DMARC record', bool(dmarc), dmarc or 'No DMARC record found at _dmarc.' + domain)
    except RuntimeError as exc:
        add('dmarc', 'DMARC record', False, str(exc))
    if dkim_selector:
        name = str(dkim_selector).strip().lower() + '._domainkey.' + domain
        try:
            txts = dns_txt(name, resolver=resolver, fetcher=fetcher)
            dkim = next((t for t in txts if 'v=dkim1' in t.lower() or 'p=' in t.lower()), '')
            add('dkim', 'DKIM record', bool(dkim), dkim[:120] or 'No DKIM record found at ' + name)
        except RuntimeError as exc:
            add('dkim', 'DKIM record', False, str(exc))
    report['ok'] = all(c['ok'] for c in report['checks'])
    return report


# ===== CLI =====


def main():
    # Calls: deliverability.py:check_domain (line 51).
    parser = argparse.ArgumentParser(description='Check SPF, DMARC, and DKIM for a sender domain.')
    parser.add_argument('--domain', required=True, help='Sender domain, for example example.com')
    parser.add_argument('--dkim-selector', default='', help='DKIM selector from your email provider (Brevo shows it in Domains)')
    args = parser.parse_args()
    try:
        report = check_domain(args.domain, dkim_selector=args.dkim_selector)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    for check in report['checks']:
        print(('OK   ' if check['ok'] else 'MISS ') + check['label'] + ': ' + check['detail'])
    print('Result:', 'All checks passed.' if report['ok'] else 'Fix the missing records before a real send.')
    sys.exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    main()
