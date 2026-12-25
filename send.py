"""Send a newsletter draft as a test email through Brevo.

Demo use only: a reviewer types one or more email addresses on the editorial desk,
and each address gets a copy of the rendered draft. Nothing is sent to a customer list.

Brevo free plan: 300 emails a day. The sender address must be verified in Brevo.
Environment variables (or .env):
    BREVO_API_KEY   API key from https://app.brevo.com/settings/keys/api
    EMAIL_FROM      Verified sender email address (optional; found in the Brevo account if missing)
    EMAIL_FROM_NAME Optional sender name (default: AssetWorks Facilities)
"""
import argparse, hashlib, hmac, html, json, os, pathlib, re, sys, urllib.error, urllib.parse, urllib.request

from agent import CONTACT, CONTACT_URL, EVENTS_URL, is_story_url
from publish import add_history, now_iso, read_json, write_json

ROOT = pathlib.Path(__file__).parent
DATA = ROOT / 'docs' / 'data'
ENV_FILE = ROOT / '.env'
BREVO_URL = 'https://api.brevo.com/v3/smtp/email'
BREVO_SENDERS_URL = 'https://api.brevo.com/v3/senders'
MAX_RECIPIENTS = 20
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')
OFFICIAL_SITE = 'https://www.goassetworks.com/'
TRACK_BASE_URL = 'https://assetworks-newsletter-demo.vercel.app'


def track_base():
    return (os.getenv('TRACK_BASE_URL', '').strip() or TRACK_BASE_URL).rstrip('/')


def track_opens():
    return os.getenv('TRACK_OPENS', '1').strip() != '0'


def person_secret():
    return (os.getenv('PERSON_HASH_SECRET') or os.getenv('SESSION_SECRET') or '').strip()


def person_token(email):
    email = str(email or '').strip().lower()
    secret = person_secret()
    if not email or not secret:
        return ''
    return hmac.new(secret.encode('utf8'), email.encode('utf8'), hashlib.sha256).hexdigest()[:16]


def email_hash(email):
    return hashlib.sha256(str(email or '').strip().lower().encode('utf8')).hexdigest()


def unsubscribe_token(email):
    email = str(email or '').strip().lower()
    if not email:
        return ''
    return email_hash(email)


def unsubscribe_url(email):
    if not str(email or '').strip():
        return CONTACT_URL
    return track_base() + '/api/unsubscribe?t=' + urllib.parse.quote(unsubscribe_token(email), safe='')


def tracked_url(draft_id, url, person='', variant=''):
    """Return a click-counter link for a draft, or the URL when there is no draft ID."""
    did = clean_text(draft_id, 120)
    target = str(url or '').strip()
    if not did or not target.startswith(('https://', 'http://')):
        return target
    out = track_base() + '/api/click?d=' + urllib.parse.quote(did, safe='') + '&u=' + urllib.parse.quote(target, safe='')
    if person:
        out += '&p=' + urllib.parse.quote(person, safe='')
    if variant in ('a', 'b'):
        out += '&v=' + variant
    return out


def open_pixel_url(draft_id, person='', variant=''):
    did = clean_text(draft_id, 120)
    if not did or not track_opens():
        return ''
    out = track_base() + '/api/open?d=' + urllib.parse.quote(did, safe='')
    if person:
        out += '&p=' + urllib.parse.quote(person, safe='')
    if variant in ('a', 'b'):
        out += '&v=' + variant
    return out


def load_suppressed():
    """Return the set of SHA-256 email hashes that unsubscribed."""
    try:
        doc = json.loads((ROOT / 'state' / 'suppressions.json').read_text(encoding='utf8'))
        if isinstance(doc, dict):
            return {str(h) for h in doc.get('hashes', []) if isinstance(h, str)}
    except (OSError, ValueError):
        pass
    return set()


def load_env_file(path=ENV_FILE):
    try:
        lines = path.read_text(encoding='utf8').splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def clean_text(value, limit=2000):
    return ' '.join(str(value or '').split())[:limit]


def parse_recipients(raw, limit=MAX_RECIPIENTS):
    """Accept a string or a list of addresses. Return unique valid addresses."""
    if isinstance(raw, str):
        tokens = re.split(r'[\s,;]+', raw.strip())
    elif isinstance(raw, (list, tuple)):
        tokens = [str(x) for x in raw]
    else:
        tokens = []
    out = []
    seen = set()
    for token in tokens:
        email = token.strip().strip('<>').strip()
        if not email:
            continue
        if not EMAIL_RE.match(email):
            raise ValueError('Invalid email address: ' + email[:80])
        key = email.lower()
        if key not in seen:
            seen.add(key)
            out.append(email)
    if not out:
        raise ValueError('Add at least one email address.')
    if len(out) > limit:
        raise ValueError('Too many recipients. The limit is %d addresses.' % limit)
    return out


def safe_url(value, pattern=None):
    url = str(value or '').strip()
    if not url.startswith(('https://', 'http://')):
        return ''
    if pattern and not pattern.match(url):
        return ''
    return url


def normalize_draft(raw):
    """Keep only the fields a sent email needs, with official links checked."""
    if not isinstance(raw, dict):
        raise ValueError('Invalid draft')
    subject = clean_text(raw.get('subject'), 180)
    intro = clean_text(raw.get('intro'), 1600)
    if not subject:
        raise ValueError('Draft has no subject')
    if not intro:
        raise ValueError('Draft has no intro')

    stories = []
    raw_stories = raw.get('stories') if isinstance(raw.get('stories'), list) else []
    for s in raw_stories:
        if not isinstance(s, dict):
            continue
        heading = clean_text(s.get('heading'), 180)
        summary = clean_text(s.get('summary'), 1200)
        url = safe_url(s.get('url'))
        if not heading or not summary:
            continue
        if not url or not is_story_url(url):
            raise ValueError('Unapproved story URL')
        stories.append({
            'heading': heading,
            'summary': summary,
            'cta': clean_text(s.get('cta'), 80) or 'Read the full article',
            'url': url,
        })

    events = []
    raw_events = raw.get('events') if isinstance(raw.get('events'), list) else []
    for e in raw_events[:3]:
        if not isinstance(e, dict):
            continue
        title = clean_text(e.get('title'), 160)
        if not title:
            continue
        events.append({
            'title': title,
            'date': clean_text(e.get('date'), 80),
            'location': clean_text(e.get('location'), 100),
            'description': clean_text(e.get('description'), 500),
            'url': safe_url(e.get('url')) or EVENTS_URL,
        })

    spotlight = None
    raw_spot = raw.get('spotlight') if isinstance(raw.get('spotlight'), dict) else None
    if raw_spot:
        spot_url = safe_url(raw_spot.get('url'))
        if spot_url.startswith(OFFICIAL_SITE):
            spotlight = {
                'heading': clean_text(raw_spot.get('heading'), 180),
                'summary': clean_text(raw_spot.get('summary'), 1000),
                'cta': clean_text(raw_spot.get('cta'), 80) or 'Explore the product',
                'product': clean_text(raw_spot.get('product'), 120),
                'url': spot_url,
            }

    return {
        'id': clean_text(raw.get('id'), 120),
        'subject': subject,
        'preheader': clean_text(raw.get('preheader'), 300),
        'intro': intro,
        'stories': stories,
        'events': events,
        'events_url': EVENTS_URL,
        'spotlight': spotlight,
        'contact': dict(CONTACT),
        'consent_tracking': bool(raw.get('consent_tracking')),
        'ab_subject': clean_text(raw.get('ab_subject'), 180),
    }


def _esc(value):
    return html.escape(str(value or ''), quote=True)


def render_email(draft, recipient_email='', person='', variant=''):
    """Return (subject, preheader, html, text) for a clean draft."""
    subject = draft['subject']
    preheader = draft.get('preheader', '')
    did = draft.get('id', '')
    t = lambda url: tracked_url(did, url, person, variant)
    esc = _esc
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>', esc(subject), '</title></head>',
        '<body style="margin:0;padding:0;background:#f2f5f7;font-family:Arial,Helvetica,sans-serif;color:#323e48">',
    ]
    if preheader:
        parts.append('<div style="display:none;max-height:0;overflow:hidden;opacity:0">' + esc(preheader) + '</div>')
    parts.append('<div style="max-width:640px;margin:0 auto;padding:20px 12px">')
    parts.append('<div style="background:#ffffff;border:1px solid #dce3e8;border-radius:8px;overflow:hidden">')
    parts.append('<div style="background:#323e48;border-bottom:4px solid #f6b436;padding:18px 28px;font-size:20px;font-weight:bold">'
                 '<span style="color:#ffffff">AssetWorks</span> <span style="color:#f6b436;font-weight:normal">Facilities</span></div>')
    parts.append('<div style="padding:26px 28px 8px">')
    parts.append('<p style="margin:0 0 6px;font-size:11px;font-weight:bold;color:#8e1537">Campus insights for higher education facilities</p>')
    parts.append('<h1 style="margin:0 0 12px;font-size:24px;line-height:1.25;color:#323e48">' + esc(subject) + '</h1>')
    parts.append('<p style="margin:0 0 8px;font-size:15px;line-height:1.6;color:#323e48">' + esc(draft['intro']) + '</p>')
    parts.append('</div>')

    for s in draft['stories']:
        parts.append('<div style="padding:18px 28px 4px;border-top:1px solid #e9eef2;margin:0 0 0">')
        parts.append('<h2 style="margin:0 0 8px;font-size:18px;line-height:1.35;color:#323e48">' + esc(s['heading']) + '</h2>')
        parts.append('<p style="margin:0 0 14px;font-size:14px;line-height:1.65;color:#4c5a66">' + esc(s['summary']) + '</p>')
        parts.append('<p style="margin:0 0 14px"><a href="' + esc(t(s['url'])) + '" style="display:inline-block;background:#8e1537;color:#ffffff;'
                     'padding:10px 18px;border-radius:6px;font-size:13px;font-weight:bold;text-decoration:none">' + esc(s['cta']) + ' &rarr;</a></p>')
        parts.append('</div>')

    if draft['events']:
        parts.append('<div style="padding:18px 28px 6px;border-top:1px solid #e9eef2">')
        parts.append('<h2 style="margin:0 0 12px;font-size:18px;color:#323e48">Upcoming events</h2>')
        for e in draft['events']:
            parts.append('<div style="padding:12px 0 4px;border-top:1px solid #e9eef2">')
            parts.append('<p style="margin:0 0 2px;font-size:15px;font-weight:bold;color:#323e48">' + esc(e['title']) + '</p>')
            meta = ' &middot; '.join(x for x in [e.get('date', ''), e.get('location', '')] if x)
            if meta:
                parts.append('<p style="margin:0 0 5px;font-size:12.5px;font-weight:bold;color:#5f6c77">' + esc(meta).replace('&amp;middot;', '&middot;') + '</p>')
            if e.get('description'):
                parts.append('<p style="margin:0 0 6px;font-size:13.5px;line-height:1.55;color:#4c5a66">' + esc(e['description']) + '</p>')
            parts.append('<p style="margin:0 0 8px"><a href="' + esc(t(e['url'])) + '" style="color:#8e1537;font-size:13px;font-weight:bold;text-decoration:none">Event details &rarr;</a></p>')
            parts.append('</div>')
        parts.append('<p style="margin:8px 0 12px"><a href="' + esc(t(draft['events_url'])) + '" style="color:#8e1537;font-size:13px;font-weight:bold;text-decoration:none">View the events calendar &rarr;</a></p>')
        parts.append('</div>')

    spot = draft.get('spotlight')
    if spot:
        parts.append('<div style="padding:18px 28px 6px;border-top:1px solid #e9eef2">')
        parts.append('<p style="margin:0 0 4px;font-size:11px;font-weight:bold;color:#8e1537">Product spotlight</p>')
        parts.append('<h2 style="margin:0 0 8px;font-size:18px;line-height:1.35;color:#323e48">' + esc(spot['heading']) + '</h2>')
        parts.append('<p style="margin:0 0 14px;font-size:14px;line-height:1.65;color:#4c5a66">' + esc(spot['summary']) + '</p>')
        parts.append('<p style="margin:0 0 14px"><a href="' + esc(t(spot['url'])) + '" style="display:inline-block;background:#8e1537;color:#ffffff;'
                     'padding:10px 18px;border-radius:6px;font-size:13px;font-weight:bold;text-decoration:none">' + esc(spot['cta']) + ' &rarr;</a></p>')
        parts.append('</div>')

    c = draft['contact']
    parts.append('<div style="margin:18px 28px 22px;padding:18px 20px 20px;background:#fbf1f4;border:1px solid #e6c5cf;border-radius:8px">')
    parts.append('<p style="margin:0 0 4px;font-size:11px;font-weight:bold;color:#8e1537">Get in touch</p>')
    parts.append('<h2 style="margin:0 0 8px;font-size:18px;line-height:1.3;color:#323e48">' + esc(c['heading']) + '</h2>')
    parts.append('<p style="margin:0 0 14px;font-size:14px;line-height:1.6;color:#4c5a66">' + esc(c['summary']) + '</p>')
    parts.append('<p style="margin:0 0 16px"><a href="' + esc(t(CONTACT_URL)) + '" style="display:inline-block;background:#8e1537;color:#ffffff;'
                 'padding:11px 22px;border-radius:6px;font-size:14px;font-weight:bold;text-decoration:none">' + esc(c['button']) + ' &rarr;</a></p>')
    parts.append('<div style="padding-top:12px;border-top:1px solid #e6c5cf;font-size:12.5px;line-height:1.6;color:#4c5a66">')
    parts.append('<p style="margin:0 0 3px"><strong style="color:#323e48">Office:</strong> ' + esc(c['address']) + '</p>')
    parts.append('<p style="margin:0 0 3px"><strong style="color:#323e48">Phone:</strong> <a href="tel:' + esc(re.sub(r'[^0-9+]', '', c['phone'])) + '" style="color:#8e1537;text-decoration:none">' + esc(c['phone']) + '</a></p>')
    parts.append('<p style="margin:0 0 3px"><strong style="color:#323e48">Sales:</strong> <a href="mailto:' + esc(c['sales_email']) + '" style="color:#8e1537;text-decoration:none">' + esc(c['sales_email']) + '</a></p>')
    parts.append('<p style="margin:0"><strong style="color:#323e48">Support:</strong> <a href="mailto:' + esc(c['support_email']) + '" style="color:#8e1537;text-decoration:none">' + esc(c['support_email']) + '</a></p>')
    parts.append('</div></div>')

    unsub = unsubscribe_url(recipient_email)
    parts.append('<div style="padding:16px 28px 20px;background:#f2f5f7;border-top:1px solid #dce3e8;font-size:11px;line-height:1.55;color:#5f6c77">')
    parts.append('<p style="margin:0 0 3px">Demo preview sent from the AssetWorks Facilities editorial desk.</p>')
    parts.append('<p style="margin:0 0 3px">AssetWorks Facilities &middot; ' + esc(c['address']) + '</p>')
    parts.append('<p style="margin:0"><a href="' + esc(unsub) + '" style="color:#8e1537">Unsubscribe</a> &middot; <a href="' + esc(t(CONTACT_URL)) + '" style="color:#8e1537">Contact us</a></p>')
    parts.append('</div>')
    pixel = open_pixel_url(did, person, variant)
    if pixel:
        parts.append('<img src="' + esc(pixel) + '" width="1" height="1" alt="" style="display:block;width:1px;height:1px;border:0">')
    parts.append('</div></div></body></html>')
    html_doc = ''.join(parts)

    lines = [subject, '', draft['intro'], '']
    for s in draft['stories']:
        lines += [s['heading'], s['summary'], s['cta'] + ': ' + t(s['url']), '']
    if draft['events']:
        lines.append('Upcoming events')
        for e in draft['events']:
            lines.append('- ' + e['title'] + ((' | ' + e['date']) if e.get('date') else '') + ((' | ' + e['location']) if e.get('location') else ''))
            if e.get('description'):
                lines.append('  ' + e['description'])
            lines.append('  ' + t(e['url']))
        lines += ['View the events calendar: ' + t(draft['events_url']), '']
    if spot:
        lines += ['Product spotlight: ' + spot['product'], spot['heading'], spot['summary'], spot['cta'] + ': ' + t(spot['url']), '']
    lines += [
        'Get in touch: ' + c['heading'], c['summary'], c['button'] + ': ' + t(CONTACT_URL),
        'Office: ' + c['address'], 'Phone: ' + c['phone'],
        'Sales: ' + c['sales_email'], 'Support: ' + c['support_email'], '',
        'Unsubscribe: ' + unsub,
        'Demo preview sent from the AssetWorks Facilities editorial desk.',
    ]
    return subject, preheader, html_doc, '\n'.join(lines)


def check_email(draft):
    """Return inbox and accessibility checks for the rendered email."""
    checks = []

    def add(cid, label, ok, level, detail):
        checks.append({'id': cid, 'label': label, 'ok': bool(ok), 'level': level, 'detail': detail})

    clean = normalize_draft(draft)
    subject, preheader, html_doc, text_doc = render_email(clean, recipient_email='preview@example.com')
    subj_len = len(subject)
    add('subject_length', 'Subject length', 25 <= subj_len <= 70, 'warn', '%d characters (aim for 25-70).' % subj_len)
    add('subject_case', 'Subject is not all caps', not (subject.isupper() and any(c.isalpha() for c in subject)), 'warn', subject[:80])
    pre_len = len(preheader)
    add('preheader', 'Preview text', 30 <= pre_len <= 140, 'warn', ('%d characters (aim for 30-140).' % pre_len) if pre_len else 'No preview text.')
    intro_len = len(clean['intro'])
    add('intro_length', 'Intro length', 40 <= intro_len <= 700, 'warn', '%d characters (aim for 40-700).' % intro_len)
    story_count = len(clean['stories'])
    add('story_count', 'Story count', 2 <= story_count <= 5, 'warn', '%d stories (aim for 2-5).' % story_count)
    bad_story = any(not s.get('heading') or not s.get('summary') or not is_story_url(s.get('url', '')) for s in clean['stories'])
    add('story_links', 'Every story has text and an official link', not bad_story and story_count > 0, 'error',
        'All story links are official.' if not bad_story else 'A story is missing text or an official link.')
    spot = clean.get('spotlight')
    if spot:
        spot_ok = bool(spot.get('heading') and spot.get('summary') and str(spot.get('url', '')).startswith(OFFICIAL_SITE) and str(spot.get('url', '')).startswith('https://'))
        add('spotlight', 'Spotlight has text and an official link', spot_ok, 'error', spot.get('url', '') or 'Missing spotlight link.')
    add('lang', 'HTML language is set', '<html lang=' in html_doc, 'error', 'lang="en" is set.' if '<html lang=' in html_doc else 'Missing html lang.')
    add('viewport', 'Mobile viewport is set', 'name="viewport"' in html_doc, 'warn', 'Viewport meta tag present.' if 'name="viewport"' in html_doc else 'Missing viewport meta tag.')
    add('title', 'HTML has a title', '<title>' in html_doc, 'warn', 'Title tag present.' if '<title>' in html_doc else 'Missing title tag.')
    h1_count = len(re.findall(r'<h1[\s>]', html_doc, re.I))
    add('single_h1', 'One main heading', h1_count == 1, 'warn', '%d h1 headings.' % h1_count)
    img_tags = re.findall(r'<img\b[^>]*>', html_doc, re.I)
    bad_img = [t for t in img_tags if not re.search(r'\balt\s*=', t, re.I)]
    add('image_alt', 'Images have alt text', not bad_img, 'error', 'No images without alt text.' if not bad_img else '%d image(s) lack alt text.' % len(bad_img))
    links = re.findall(r'<a\b([^>]*)>(.*?)</a>', html_doc, re.I | re.S)
    bad_links = []
    for attrs, inner in links:
        href_m = re.search(r'href="([^"]*)"', attrs)
        href = html.unescape(href_m.group(1)) if href_m else ''
        label_text = re.sub(r'<[^>]*>', ' ', inner)
        label_text = ' '.join(html.unescape(label_text).split())
        if not href.startswith(('https://', 'http://', 'mailto:', 'tel:')):
            bad_links.append('unsafe link')
        elif not label_text:
            bad_links.append('link without text')
    add('link_text', 'Links have text and safe targets', not bad_links, 'error',
        ('All %d links are safe and have text.' % len(links)) if not bad_links else ('%d problem link(s).' % len(bad_links)))
    legal_ok = '/api/unsubscribe?t=' in html_doc and bool(str((clean.get('contact') or {}).get('address') or '').strip())
    add('legal_footer', 'Email has an unsubscribe link and mailing address', legal_ok, 'error',
        'Unsubscribe link and address are present.' if legal_ok else 'Add an unsubscribe link and a mailing address.')
    spam_words = ('act now', 'limited time', 'free money', 'risk-free', 'click here', 'winner', 'urgent', 'guaranteed')
    blob = (subject + ' ' + clean['intro']).lower()
    found = [w for w in spam_words if w in blob]
    add('spam_words', 'No common spam trigger words', not found, 'warn',
        'No common trigger words.' if not found else 'Found: ' + ', '.join(found))
    text_ok = '<' not in text_doc and 'http' in text_doc
    add('plain_text', 'Plain-text version is clean', text_ok, 'error', 'Plain-text version has text and links.' if text_ok else 'Plain-text version is missing links or contains HTML.')
    words = len(' '.join([subject, clean['intro']] + [s['heading'] + ' ' + s['summary'] for s in clean['stories']] + ([spot['heading'] + ' ' + spot['summary']] if spot else [])).split())
    add('word_count', 'Total word count', 150 <= words <= 1000, 'warn', '%d words (aim for 150-1000).' % words)
    ok = not any((not c['ok']) and c['level'] == 'error' for c in checks)
    return {'ok': ok, 'checks': checks}


def _request(method, url, headers, data=None):
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf8', 'replace')


def _post(url, headers, data):
    return _request('POST', url, headers, data)


def _get(url, headers):
    return _request('GET', url, headers)


def resolve_sender(api_key, sender=None, sender_name=None, getter=None):
    """Return (email, name). Use EMAIL_FROM, or the first active Brevo sender."""
    email = (sender if sender is not None else os.getenv('EMAIL_FROM', '')).strip()
    name = (sender_name if sender_name is not None else os.getenv('EMAIL_FROM_NAME', '')).strip()
    if email:
        if not EMAIL_RE.match(email):
            raise RuntimeError('EMAIL_FROM is not a valid email address. Set it to a verified Brevo sender.')
        return email, name or 'AssetWorks Facilities'
    fetch = getter or _get
    status, body = fetch(BREVO_SENDERS_URL, {'api-key': api_key, 'accept': 'application/json'})
    if status != 200:
        raise RuntimeError('EMAIL_FROM is missing, and the Brevo sender list could not be read (HTTP %s). Check BREVO_API_KEY, or set EMAIL_FROM to a verified sender.' % status)
    try:
        data = json.loads(body)
    except ValueError:
        raise RuntimeError('EMAIL_FROM is missing, and the Brevo sender list reply was not JSON. Set EMAIL_FROM to a verified sender.')
    senders = data.get('senders') if isinstance(data, dict) else None
    choices = [s for s in (senders or []) if isinstance(s, dict) and EMAIL_RE.match(str(s.get('email', ''))) and s.get('active', True)]
    if not choices:
        raise RuntimeError('No verified sender was found in Brevo. Verify a sender under Senders & IPs, then set EMAIL_FROM.')
    chosen = choices[0]
    return chosen['email'].strip(), name or (str(chosen.get('name') or '').strip() or 'AssetWorks Facilities')


def send_email(draft, recipients, transport=None, api_key=None, sender=None, sender_name=None, getter=None, suppressed=None):
    """Send one separate email per recipient. Returns send details."""
    api_key = (api_key if api_key is not None else os.getenv('BREVO_API_KEY', '')).strip()
    if not api_key:
        raise RuntimeError('BREVO_API_KEY is missing. Add it to .env or the repository secrets.')
    sender_email, sender_name = resolve_sender(api_key, sender=sender, sender_name=sender_name, getter=getter)
    clean = normalize_draft(draft)
    addresses = parse_recipients(recipients, limit=200)
    blocked = load_suppressed() if suppressed is None else {str(h) for h in suppressed}
    skipped = [a for a in addresses if email_hash(a) in blocked]
    addresses = [a for a in addresses if email_hash(a) not in blocked]
    if not addresses:
        raise RuntimeError('All recipients have unsubscribed.' if skipped else 'Add at least one email address.')
    post = transport or _post
    url = os.getenv('BREVO_API_URL', BREVO_URL).strip() or BREVO_URL
    headers = {'api-key': api_key, 'content-type': 'application/json', 'accept': 'application/json'}
    sent = []
    for index, address in enumerate(addresses):
        person = person_token(address) if clean.get('consent_tracking') else ''
        ab_subject = clean.get('ab_subject') or ''
        variant = ('a' if index % 2 == 0 else 'b') if ab_subject else ''
        mail_draft = dict(clean)
        if variant == 'b':
            mail_draft['subject'] = ab_subject
        subject, preheader, html_doc, text_doc = render_email(mail_draft, address, person, variant)
        payload = {
            'sender': {'name': sender_name, 'email': sender_email},
            'to': [{'email': address}],
            'subject': subject,
            'htmlContent': html_doc,
            'textContent': text_doc,
        }
        status, body = post(url, headers, json.dumps(payload).encode('utf8'))
        if status not in (200, 201):
            detail = body[:300]
            if sent:
                raise RuntimeError('Sent to %d of %d addresses, then failed for %s (HTTP %s): %s'
                                   % (len(sent), len(addresses), address, status, detail))
            raise RuntimeError('Email service error (HTTP %s): %s' % (status, detail))
        message_id = ''
        try:
            message_id = str(json.loads(body).get('messageId', ''))
        except (ValueError, AttributeError):
            message_id = ''
        sent.append({'email': address, 'message_id': message_id, 'variant': variant})
    return {'ok': True, 'sent_to': [s['email'] for s in sent], 'count': len(sent), 'skipped': skipped,
            'details': sent, 'subject': clean['subject']}


def find_draft(draft_id):
    draft_id = str(draft_id or '').strip()
    doc = read_json(DATA / 'drafts.json', {'drafts': []})
    drafts = doc.get('drafts', []) if isinstance(doc, dict) else []
    for d in drafts:
        if isinstance(d, dict) and d.get('id') == draft_id:
            return d
    raise ValueError('Draft not found: ' + draft_id)


def send_from_files(draft_id, recipients, record=True, transport=None):
    draft = find_draft(draft_id)
    result = send_email(draft, recipients, transport=transport)
    if record:
        status = read_json(DATA / 'status.json', {})
        if not isinstance(status, dict):
            status = {}
        at = now_iso()
        entry = {
            'run_at': at, 'status': 'sent', 'subject': result['subject'],
            'stories': len(draft.get('stories', []) if isinstance(draft.get('stories'), list) else []),
            'recipients': result['count'], 'draft_id': draft_id, 'mode': 'PREVIEW EMAIL',
        }
        status['last_send'] = {'draft_id': draft_id, 'at': at, 'recipients': result['count'], 'subject': result['subject']}
        add_history(status, entry)
        write_json(DATA / 'status.json', status)
    return result


def main():
    parser = argparse.ArgumentParser(description='Send a newsletter draft as a test email.')
    parser.add_argument('--draft', required=True, help='Draft ID from docs/data/drafts.json')
    parser.add_argument('--to', required=True, help='One or more email addresses, separated by commas')
    args = parser.parse_args()
    load_env_file()
    result = send_from_files(args.draft, args.to)
    print('Sent', result['subject'], 'to', result['count'], 'address(es):', ', '.join(result['sent_to']))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('SEND FAILED:', exc, file=sys.stderr)
        sys.exit(1)
