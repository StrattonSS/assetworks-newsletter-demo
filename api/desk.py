"""Serverless desk API for the public Editorial Desk (Vercel Python function).

Routes:
    GET  /api/desk?action=health   Public status, or signed-in capabilities with a Bearer token.
    GET  /api/desk?action=state    Read the shared reviewer decisions and edits (signed in).
    GET  /api/desk?action=public_state  Read-only shared desk status for the signed-out page (no email addresses).
    GET  /api/desk?action=tick      External cron tick; sends due drafts, starts the backup scheduler, and starts the daily agent when the scheduled run is late or missing. No key needed.
    POST /api/desk                 JSON body with "action": "login", "state", "decision", "delete", "run", "send", or "compile".

All actions except health and login need a signed login token in the
Authorization: Bearer <token> header. Tokens come from action=login and
last SESSION_TTL_HOURS (default 12).

Shared reviewer edits, story order, approvals, and schedules live in
state/desk.json in the GitHub repo. They are read and written through the
GitHub Contents API, so every connected reviewer sees the same desk state.
Vercel sends due scheduled drafts itself when the desk page reads state or an
external tick calls the API. The scheduled sender workflow is the backup.
Both senders write a short send_claim lock in the decision, so a draft is not
sent twice. Secrets come from environment variables and never reach the browser.

Environment variables:
    DESK_USERNAME     Account username (or use DESK_USERS JSON map)
    DESK_PASSWORD     Account password, or DESK_PASSWORD_HASH (PBKDF2; recommended)
    DESK_USERS        Optional JSON map of username to password or PBKDF2 hash
    SESSION_SECRET    Random secret that signs login tokens (required)
    SESSION_TTL_HOURS Token lifetime in hours (default 12)
    GITHUB_TOKEN      Fine-grained token with Actions + Contents read/write
    GITHUB_REPO       Default: StrattonSS/assetworks-newsletter-demo
    GITHUB_REF        Default: main
    GITHUB_WORKFLOW   Default: newsletter.yml
    GITHUB_COMPILE_WORKFLOW  Default: compile.yml
    GITHUB_REVISE_WORKFLOW   Default: revise.yml
    REQUIRED_APPROVALS       Distinct reviewers needed to approve a draft (1 to 3, default 1)
    TICK_KEY          Optional key for GET /api/desk?action=tick; when set, a wrong key is rejected but an empty key still works
    BREVO_API_KEY     Brevo API key (for "send")
    EMAIL_FROM        Verified Brevo sender email (optional; found in the account if missing)
    EMAIL_FROM_NAME   Optional sender name (default: AssetWorks Facilities)
    VERCEL_SEND_MAX_RECIPIENTS  Scheduled recipients sent from Vercel per draft (default 25; larger lists wait for the Actions backup)
    AGENT_BACKUP_HOUR_UTC  Hour in UTC after which the tick starts the daily agent when today has no automatic draft (default 14; 0 to 23, or off)
    AGENT_CRON_HOUR_UTC  Hour in UTC when the daily newsletter cron runs; automatic drafts from this hour on count for today (default 12; 0 to 23)

This file is self-contained on purpose, so the Vercel function has no local
imports. The email rendering mirrors send.py.
"""
import base64, copy, csv, datetime, hashlib, hmac, html, io, json, os, re, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

# ===== Configuration and constants =====

BASE = 'https://www.goassetworks.com'
EVENTS_URL = BASE + '/events'
CONTACT_URL = BASE + '/contact-us'
CONTACT = {
    'heading': 'Let\u2019s talk about your campus',
    'summary': 'Interested in learning more about how AssetWorks can help your higher education institution? Schedule discovery with one of our experts.',
    'button': 'Let\u2019s talk',
    'url': CONTACT_URL,
    'phone': '(800) 659-9001',
    'sales_email': 'facilitysales@assetworks.com',
    'support_email': 'facilitysupport@assetworks.com',
    'address': '1000 Central Pkwy N #269, San Antonio, TX 78232',
}

BREVO_URL = 'https://api.brevo.com/v3/smtp/email'
BREVO_SENDERS_URL = 'https://api.brevo.com/v3/senders'
GITHUB_API = 'https://api.github.com'
MAX_RECIPIENTS = 200
MAX_BODY = 90000
EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')
OFFICIAL_STORY = re.compile(
    r'^https://www\.goassetworks\.com/(?:blog(?:/[^\s?#]*)?|hubfs/[^\s?#]+\.pdf)'
    r'|^https://fac\.goassetworks\.com/(?:assetworld|ace)[^\s]*'
    r'|^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{6,}(?:&[^\s]+)?'
)
OFFICIAL_SITE = 'https://www.goassetworks.com/'
DEFAULT_ORIGINS = ('https://strattonss.github.io', 'https://assetworks-newsletter-demo.vercel.app')
DEFAULT_ORIGIN_PATTERNS = (r'^https://assetworks-newsletter-demo(?:-[a-z0-9-]+)?\.vercel\.app$',)
STATE_PATH = 'state/desk.json'
DRAFTS_PATH = 'docs/data/drafts.json'
TRACK_BASE_URL = 'https://assetworks-newsletter-demo.vercel.app'
ALLOWED_STATUSES = ('pending', 'approved', 'rejected', 'scheduled', 'discarded')
DISCARD_RETENTION_DAYS = 30
SEND_FIELDS = ('sent_at', 'sent_count', 'sent_to', 'sent_via', 'send_error', 'failed_at')
STATUS_PATH = 'docs/data/status.json'
SEND_HISTORY_LIMIT = 12
SEND_CLAIM_TTL_SECONDS = 900
VERCEL_SEND_BUDGET_SECONDS = 20


# ===== Draft validation and email rendering =====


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
    for story in raw_stories:
        if not isinstance(story, dict):
            continue
        heading = clean_text(story.get('heading'), 180)
        summary = clean_text(story.get('summary'), 1200)
        url = safe_url(story.get('url'), OFFICIAL_STORY)
        if not heading or not summary:
            continue
        if not url:
            raise ValueError('Unapproved story URL')
        stories.append({
            'heading': heading,
            'summary': summary,
            'cta': clean_text(story.get('cta'), 80) or 'Read the full article',
            'url': url,
        })

    events = []
    raw_events = raw.get('events') if isinstance(raw.get('events'), list) else []
    for event in raw_events[:3]:
        if not isinstance(event, dict):
            continue
        title = clean_text(event.get('title'), 160)
        if not title:
            continue
        events.append({
            'title': title,
            'date': clean_text(event.get('date'), 80),
            'location': clean_text(event.get('location'), 100),
            'description': clean_text(event.get('description'), 500),
            'url': safe_url(event.get('url')) or EVENTS_URL,
        })

    spotlight = None
    raw_spotlight = raw.get('spotlight') if isinstance(raw.get('spotlight'), dict) else None
    if raw_spotlight:
        spotlight_url = safe_url(raw_spotlight.get('url'))
        if spotlight_url.startswith(OFFICIAL_SITE):
            spotlight = {
                'heading': clean_text(raw_spotlight.get('heading'), 180),
                'summary': clean_text(raw_spotlight.get('summary'), 1000),
                'cta': clean_text(raw_spotlight.get('cta'), 80) or 'Explore the product',
                'product': clean_text(raw_spotlight.get('product'), 120),
                'url': spotlight_url,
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
    }


def _esc(value):
    return html.escape(str(value or ''), quote=True)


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


def tracked_url(draft_id, url):
    """Return a click-counter link for a draft, or the URL when there is no draft ID."""
    clean_draft_id = clean_text(draft_id, 120)
    target = str(url or '').strip()
    if not clean_draft_id or not target.startswith(('https://', 'http://')):
        return target
    return track_base() + '/api/click?d=' + urllib.parse.quote(clean_draft_id, safe='') + '&u=' + urllib.parse.quote(target, safe='')


def open_pixel_url(draft_id):
    clean_draft_id = clean_text(draft_id, 120)
    if not clean_draft_id or not track_opens():
        return ''
    return track_base() + '/api/open?d=' + urllib.parse.quote(clean_draft_id, safe='')


def load_suppressed(getter=None):
    """Read the suppression hashes through the GitHub API so a resubscribe shows at once."""
    try:
        doc, _ = github_read_json('state/suppressions.json', getter=getter)
    except Exception as exc:
        raise RuntimeError('Cannot load the suppression list (state/suppressions.json). Sending is blocked until the list is available.') from exc
    if not isinstance(doc, dict):
        raise RuntimeError('Cannot load the suppression list (state/suppressions.json). Sending is blocked until the list is available.')
    hashes = doc.get('hashes', [])
    if not isinstance(hashes, list) or any(not isinstance(h, str) for h in hashes):
        raise RuntimeError('The suppression list format is invalid. Sending is blocked until the list is fixed.')
    return set(hashes)


def render_email(draft, recipient_email=''):
    """Return (subject, preheader, html, text) for a clean draft."""
    subject = draft['subject']
    preheader = draft.get('preheader', '')
    did = draft.get('id', '')
    t = lambda url: tracked_url(did, url)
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
    pixel = open_pixel_url(did)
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


# ===== GitHub and email transport =====


def _request(method, url, headers, data=None):
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode('utf8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf8', 'replace')


def _post(url, headers, data):
    return _request('POST', url, headers, data)


def _put(url, headers, data):
    return _request('PUT', url, headers, data)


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
        raise RuntimeError('EMAIL_FROM is missing, and the Brevo sender list could not be read (HTTP %s). Check BREVO_API_KEY, or set EMAIL_FROM in the backend settings.' % status)
    try:
        data = json.loads(body)
    except ValueError:
        raise RuntimeError('EMAIL_FROM is missing, and the Brevo sender list reply was not JSON. Set EMAIL_FROM in the backend settings.')
    senders = data.get('senders') if isinstance(data, dict) else None
    choices = [s for s in (senders or []) if isinstance(s, dict) and EMAIL_RE.match(str(s.get('email', ''))) and s.get('active', True)]
    if not choices:
        raise RuntimeError('No verified sender was found in Brevo. Verify a sender under Senders & IPs, then set EMAIL_FROM in the backend settings.')
    chosen = choices[0]
    return chosen['email'].strip(), name or (str(chosen.get('name') or '').strip() or 'AssetWorks Facilities')


def send_email(draft, recipients, transport=None, api_key=None, sender=None, sender_name=None, getter=None, suppressed=None):
    """Send one separate email per recipient. Returns send details."""
    # Calls: api/desk.py:render_email (line 275), api/desk.py:resolve_sender (line 407)
    api_key = (api_key if api_key is not None else os.getenv('BREVO_API_KEY', '')).strip()
    if not api_key:
        raise RuntimeError('The backend has no Brevo key. Add BREVO_API_KEY in Vercel and redeploy.')
    sender_email, sender_name = resolve_sender(api_key, sender=sender, sender_name=sender_name, getter=getter)
    clean = normalize_draft(draft)
    addresses = parse_recipients(recipients, limit=200)
    blocked = load_suppressed(getter) if suppressed is None else {str(h) for h in suppressed}
    skipped = [a for a in addresses if email_hash(a) in blocked]
    addresses = [a for a in addresses if email_hash(a) not in blocked]
    if not addresses:
        raise RuntimeError('All recipients have unsubscribed.' if skipped else 'Add at least one email address.')
    post = transport or _post
    url = os.getenv('BREVO_API_URL', BREVO_URL).strip() or BREVO_URL
    headers = {'api-key': api_key, 'content-type': 'application/json', 'accept': 'application/json'}
    sent = []
    for address in addresses:
        subject, preheader, html_doc, text_doc = render_email(clean, address)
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
        sent.append({'email': address})
    return {'ok': True, 'sent_to': [s['email'] for s in sent], 'count': len(sent), 'skipped': skipped,
            'subject': clean['subject']}


def _now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def _now_iso():
    return _now_utc().isoformat(timespec='seconds')


def parse_iso(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Choose a send date and time.')
    try:
        parsed = datetime.datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('The send date and time is not valid.')
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def _parse_dt(value):
    try:
        return datetime.datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None


def clean_edits(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid edits')
    result = {
        'subject': clean_text(raw.get('subject'), 180),
        'preheader': clean_text(raw.get('preheader'), 300),
        'intro': clean_text(raw.get('intro'), 1600),
        'stories': [],
    }
    if not result['subject']:
        raise ValueError('Edits need a subject.')
    if not result['intro']:
        raise ValueError('Edits need an intro.')
    stories = raw.get('stories')
    if stories is None:
        stories = []
    if not isinstance(stories, list) or len(stories) > 5:
        raise ValueError('Invalid edits for stories')
    for story in stories:
        if not isinstance(story, dict):
            raise ValueError('Invalid edited story')
        heading = clean_text(story.get('heading'), 180)
        summary = clean_text(story.get('summary'), 1200)
        if not heading or not summary:
            raise ValueError('Each edited story needs a heading and a summary.')
        result['stories'].append({'heading': heading, 'summary': summary})
    return result


def clean_order(raw):
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > 5:
        raise ValueError('Invalid story order')
    order = []
    for url in raw:
        if not isinstance(url, str) or not url.strip().startswith(('https://', 'http://')):
            raise ValueError('Invalid story URL in order')
        url = url.strip()[:500]
        if url not in order:
            order.append(url)
    return order or None


def clean_feedback(raw):
    """Validate reviewer feedback: a rating (up or down) and an optional note."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid feedback')
    rating = str(raw.get('rating') or '').strip().lower()
    if rating not in ('up', 'down'):
        raise ValueError('Feedback rating must be up or down.')
    feedback = {'rating': rating, 'note': clean_text(raw.get('note'), 500)}
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        feedback['by'] = clean_text(raw.get('by'), 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            feedback['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
    return feedback


def _clean_count(value, label):
    if value is None or value == '':
        return 0
    if isinstance(value, bool):
        raise ValueError('Invalid ' + label)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(label + ' must be a whole number.')
    if number < 0 or number > 1000000:
        raise ValueError(label + ' must be between 0 and 1000000.')
    return number


def clean_engagement(raw):
    """Validate a sent-issue engagement snapshot: opens, clicks, best story, note."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Invalid engagement')
    engagement = {
        'opens': _clean_count(raw.get('opens'), 'Opens'),
        'clicks': _clean_count(raw.get('clicks'), 'Clicks'),
        'top_story': clean_text(raw.get('top_story'), 300),
        'note': clean_text(raw.get('note'), 500),
    }
    if isinstance(raw.get('by'), str) and raw['by'].strip():
        engagement['by'] = clean_text(raw['by'], 120)
    if isinstance(raw.get('at'), str) and raw['at'].strip():
        try:
            engagement['at'] = parse_iso(raw['at'])
        except ValueError:
            pass
    return engagement


def required_approvals():
    """How many distinct reviewers must approve a draft before it can send."""
    raw = os.getenv('REQUIRED_APPROVALS', '1')
    try:
        value = int(str(raw).strip() or '1')
    except (TypeError, ValueError):
        value = 1
    return max(1, min(value, 3))


# ===== Reviewer decisions =====


def clean_patch(patch):
    if not isinstance(patch, dict):
        raise ValueError('Invalid decision')
    clean = {}
    if 'status' in patch:
        status = str(patch.get('status') or '')
        if status not in ALLOWED_STATUSES:
            raise ValueError('Invalid review status')
        clean['status'] = status
    if 'notes' in patch:
        notes = patch.get('notes')
        if notes is None:
            notes = ''
        if not isinstance(notes, str):
            raise ValueError('Notes must be text')
        clean['notes'] = clean_text(notes, 2000)
    if 'edits' in patch:
        clean['edits'] = None if patch.get('edits') is None else clean_edits(patch.get('edits'))
    if 'edits_at' in patch:
        clean['edits_at'] = parse_iso(patch.get('edits_at')) if patch.get('edits_at') else None
    if 'order' in patch:
        clean['order'] = clean_order(patch.get('order'))
    if 'scheduled' in patch:
        clean['scheduled'] = parse_iso(patch.get('scheduled')) if patch.get('scheduled') else None
    if 'recipients' in patch:
        raw = patch.get('recipients')
        clean['recipients'] = parse_recipients(raw) if raw not in (None, '', []) else None
    if 'feedback' in patch:
        clean['feedback'] = clean_feedback(patch.get('feedback'))
    if 'engagement' in patch:
        clean['engagement'] = clean_engagement(patch.get('engagement'))
    if not clean:
        raise ValueError('Nothing to save')
    return clean


def merge_decision(existing, patch, now=None, approver=None, required=None):
    """Apply a clean patch to one decision. Raises ValueError on bad state.

    Two-person approval: when required is 2 or more, status becomes approved only
    after that many distinct reviewers approve. Every change appends to history.
    """
    existing = dict(existing) if isinstance(existing, dict) else {}
    clean = clean_patch(patch)
    required = 1 if required is None else max(1, min(int(required), 3))
    approver_name = clean_text(approver, 120) or 'reviewer'
    merged = dict(existing)
    previous_status = existing.get('status') or 'pending'
    at = now or _now_iso()
    approvals = [a for a in (existing.get('approvals') if isinstance(existing.get('approvals'), list) else [])
                 if isinstance(a, dict) and a.get('by')]
    for key, value in clean.items():
        if key == 'edits' and value is None:
            merged.pop('edits', None)
            merged.pop('edits_at', None)
        elif key == 'edits_at' and value is None:
            merged.pop('edits_at', None)
        elif value is None and key in ('order', 'scheduled', 'recipients', 'feedback', 'engagement'):
            merged.pop(key, None)
        elif key == 'feedback' and isinstance(value, dict):
            feedback = dict(value)
            feedback.setdefault('by', approver_name)
            feedback.setdefault('at', at)
            merged['feedback'] = feedback
        elif key == 'engagement' and isinstance(value, dict):
            engagement = dict(value)
            engagement.setdefault('by', approver_name)
            engagement.setdefault('at', at)
            merged['engagement'] = engagement
        else:
            merged[key] = value
    if any(k in clean for k in ('status', 'scheduled', 'recipients')):
        merged.pop('send_claim', None)
    action = ''
    detail = ''
    if 'status' in clean:
        target = clean['status']
        if target in ('pending', 'approved', 'rejected', 'discarded'):
            if 'scheduled' not in clean:
                merged.pop('scheduled', None)
            if 'recipients' not in clean:
                merged.pop('recipients', None)
        for key in SEND_FIELDS:
            merged.pop(key, None)
        if target == 'approved':
            if not any(str(a.get('by')) == approver_name for a in approvals):
                approvals.append({'by': approver_name, 'at': at})
                if len(approvals) >= required:
                    merged['status'] = 'approved'
                    action = 'Approved'
                    detail = ('%d of %d approvals' % (len(approvals), required)) if required > 1 else ''
                else:
                    merged['status'] =     previous_status if     previous_status in ('pending', 'rejected') else 'pending'
                    action = 'Approval recorded'
                    detail = '%d of %d approvals' % (len(approvals), required)
            else:
                if len(approvals) >= required:
                    merged['status'] = 'approved'
                else:
                    merged['status'] =     previous_status if     previous_status in ('pending', 'rejected') else 'pending'
            merged['approvals'] = approvals
        elif target in ('rejected', 'pending'):
            merged.pop('approvals', None)
            approvals = []
            action = 'Rejected' if target == 'rejected' else 'Moved to review'
        elif target == 'discarded':
            merged.pop('approvals', None)
            approvals = []
            action = 'Discarded draft'
        elif target == 'scheduled':
            if required > 1 and len(approvals) < required:
                raise ValueError('This draft needs %d approvals before it can be scheduled.' % required)
            merged['approvals'] = approvals
            if     previous_status == 'send_failed':
                action = 'Retry scheduled send'
            else:
                action = 'Scheduled'
                detail = str(clean.get('scheduled') or merged.get('scheduled') or '')
    if merged.get('status') == 'scheduled' or 'scheduled' in clean or 'recipients' in clean:
        if merged.get('status') == 'scheduled':
            if not merged.get('scheduled'):
                raise ValueError('Choose a send date and time.')
            if not merged.get('recipients'):
                raise ValueError('Add at least one email address for the scheduled send.')
    if not action:
        if 'feedback' in clean:
            if clean['feedback'] is None:
                action = 'Reviewer feedback removed'
            else:
                action = 'Reviewer feedback added'
                detail = 'Good pick' if clean['feedback'].get('rating') == 'up' else 'Not useful'
        elif 'engagement' in clean:
            if clean['engagement'] is None:
                action = 'Engagement removed'
            else:
                action = 'Engagement logged'
                detail = '%d opens, %d clicks' % (clean['engagement'].get('opens', 0), clean['engagement'].get('clicks', 0))
        elif 'edits' in clean:
            action = 'Edited draft' if clean['edits'] is not None else 'Edits cleared'
        elif 'order' in clean:
            action = 'Reordered stories' if clean['order'] else 'Reset story order'
        elif any(k in clean for k in ('scheduled', 'recipients')):
            action = 'Schedule updated'
            detail = str(clean.get('scheduled') or merged.get('scheduled') or '')
        elif 'status' in clean:
            action = ''
        else:
            action = 'Updated'
    merged['at'] = at
    if action:
        history = [h for h in (existing.get('history') if isinstance(existing.get('history'), list) else [])
                   if isinstance(h, dict)]
        history.append({'at': at, 'by': approver_name, 'action': action, 'detail': detail})
        merged['history'] = history[-20:]
    return merged


def apply_decision(draft, decision):
    """Apply shared reviewer edits and story order to a draft before sending."""
    result = copy.deepcopy(draft) if isinstance(draft, dict) else {}
    decision = decision if isinstance(decision, dict) else {}
    stories = result.get('stories') if isinstance(result.get('stories'), list) else []
    stories = [dict(story) for story in stories if isinstance(story, dict)]
    result['stories'] = stories
    revised_at = _parse_dt(result.get('revised_at') or '')
    edits_at = _parse_dt(decision.get('edits_at') or '')
    stale = bool(revised_at and edits_at and edits_at < revised_at)
    edits = decision.get('edits') if isinstance(decision.get('edits'), dict) and not stale else None
    if edits:
        if isinstance(edits.get('subject'), str) and edits['subject'].strip():
            result['subject'] = edits['subject'][:180]
        if isinstance(edits.get('preheader'), str):
            result['preheader'] = edits['preheader'][:300]
        if isinstance(edits.get('intro'), str) and edits['intro'].strip():
            result['intro'] = edits['intro'][:1600]
        if isinstance(edits.get('stories'), list):
            for index, edited_story in enumerate(edits['stories']):
                if index >= len(stories) or not isinstance(edited_story, dict):
                    continue
                if isinstance(edited_story.get('heading'), str) and edited_story['heading'].strip():
                    stories[index]['heading'] = edited_story['heading'][:180]
                if isinstance(edited_story.get('summary'), str) and edited_story['summary'].strip():
                    stories[index]['summary'] = edited_story['summary'][:1200]
    order = decision.get('order')
    if isinstance(order, list) and order and len(stories) > 1:
        stories_by_url = {}
        for story in stories:
            stories_by_url.setdefault(str(story.get('url', '')), story)
        ordered_stories = []
        used_urls = set()
        for url in order:
            if isinstance(url, str) and url in stories_by_url and url not in used_urls:
                ordered_stories.append(stories_by_url[url])
                used_urls.add(url)
        for story in stories:
            url = str(story.get('url', ''))
            if url not in used_urls:
                ordered_stories.append(story)
                used_urls.add(url)
        if len(ordered_stories) == len(stories):
            result['stories'] = ordered_stories
    return result


# ===== GitHub storage =====


def github_settings():
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('The backend has no GitHub token. Add GITHUB_TOKEN in Vercel and redeploy.')
    repo = os.getenv('GITHUB_REPO', 'StrattonSS/assetworks-newsletter-demo').strip() or 'StrattonSS/assetworks-newsletter-demo'
    ref = os.getenv('GITHUB_REF', 'main').strip() or 'main'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    return token, repo, ref, api


def github_headers(token):
    return {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'content-type': 'application/json',
        'User-Agent': 'assetworks-editorial-desk',
    }


def github_read_json(path, getter=None):
    """Return (obj, sha). obj is None when the file does not exist yet."""
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/contents/%s?ref=%s' % (api, repo, urllib.parse.quote(path, safe='/'), urllib.parse.quote(ref, safe=''))
    status, body = (getter or _get)(url, github_headers(token))
    if status == 404:
        return None, None
    if status == 401:
        raise RuntimeError('GitHub rejected the token (HTTP 401). Check GITHUB_TOKEN in Vercel.')
    if status != 200:
        raise RuntimeError('GitHub could not read the shared desk state (HTTP %s). Check GITHUB_TOKEN Contents read permission.' % status)
    try:
        doc = json.loads(body)
        raw = base64.b64decode(doc.get('content') or '')
        return json.loads(raw.decode('utf8') or '{}'), doc.get('sha')
    except (ValueError, TypeError):
        raise RuntimeError('GitHub returned invalid JSON for the shared desk state.')


def github_write_json(path, obj, sha, message, poster=None):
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
    status, body = (poster or _put)(url, github_headers(token), json.dumps(payload).encode('utf8'))
    if status in (200, 201):
        return status, body, True
    if status in (409, 422):
        return status, body, False
    if status in (401, 403):
        raise RuntimeError('GitHub rejected the shared desk save (HTTP %s). Give GITHUB_TOKEN Contents read and write permission.' % status)
    if status == 404:
        raise RuntimeError('GitHub could not save the shared desk state (HTTP 404). The GITHUB_TOKEN in Vercel likely has no Contents write permission. Give it Contents read and write, then redeploy.')
    raise RuntimeError('GitHub could not save the shared desk state (HTTP %s). %s' % (status, body[:160]))


def private_settings():
    repo = os.getenv('PRIVATE_REPO', '').strip()
    if not repo:
        return None
    token = os.getenv('PRIVATE_GITHUB_TOKEN', '').strip() or os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('PRIVATE_GITHUB_TOKEN or GITHUB_TOKEN must be set to use the private store.')
    ref = os.getenv('PRIVATE_REF', 'main').strip() or 'main'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    return token, repo, ref, api


def private_read_json(path, getter=None):
    token, repo, ref, api = private_settings()
    url = '%s/repos/%s/contents/%s?ref=%s' % (api, repo, urllib.parse.quote(path, safe='/'), urllib.parse.quote(ref, safe=''))
    status, body = (getter or _get)(url, github_headers(token))
    if status == 404:
        return None, None
    if status != 200:
        raise RuntimeError('Private store could not read %s (HTTP %s).' % (path, status))
    try:
        doc = json.loads(body)
        raw = base64.b64decode(doc.get('content') or '')
        return json.loads(raw.decode('utf8') or '{}'), doc.get('sha')
    except (ValueError, TypeError):
        raise RuntimeError('Private store returned invalid JSON for %s.' % path)


def private_write_json(path, obj, sha, message, poster=None):
    token, repo, ref, api = private_settings()
    url = '%s/repos/%s/contents/%s' % (api, repo, urllib.parse.quote(path, safe='/'))
    content = json.dumps(obj, indent=2, ensure_ascii=False) + '\n'
    payload = {'message': message, 'content': base64.b64encode(content.encode('utf8')).decode('ascii'), 'branch': ref}
    if sha:
        payload['sha'] = sha
    status, body = (poster or _put)(url, github_headers(token), json.dumps(payload).encode('utf8'))
    if status in (200, 201):
        return True
    if status in (409, 422):
        return False
    raise RuntimeError('Private store could not save %s (HTTP %s): %s' % (path, status, body[:160]))


def state_read(getter=None):
    if private_settings():
        return private_read_json('desk.json', getter=getter)
    return github_read_json(STATE_PATH, getter=getter)


def state_write(obj, sha, message, poster=None):
    if private_settings():
        return 200, '', private_write_json('desk.json', obj, sha, message, poster=poster)
    return github_write_json(STATE_PATH, obj, sha, message, poster=poster)


def read_state(getter=None):
    state, _ = state_read(getter=getter)
    if not isinstance(state, dict):
        state = {}
    decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
    return {'ok': True, 'updated_at': str(state.get('updated_at') or ''), 'decisions': decisions}


PUBLIC_HIDDEN_FIELDS = ('recipients', 'sent_to', 'send_claim')


def public_state_response():
    """Shared decisions without email addresses, for the signed-out read-only desk page."""
    state = read_state()
    decisions = {}
    for draft_id, decision in (state.get('decisions') or {}).items():
        if not isinstance(draft_id, str) or not isinstance(decision, dict):
            continue
        decisions[draft_id] = {k: v for k, v in decision.items() if k not in PUBLIC_HIDDEN_FIELDS}
    return {'ok': True, 'updated_at': state.get('updated_at', ''), 'decisions': decisions}


def save_decision(draft_id, patch, getter=None, poster=None, now=None, approver=None, required=None):
    draft_id = clean_text(draft_id, 120)
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    clean_patch(patch)
    if required is None:
        required = required_approvals()
    drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    if not any(isinstance(d, dict) and d.get('id') == draft_id for d in drafts):
        raise ValueError('Draft not found. Reload the page and try again.')
    # Calls: api/desk.py:merge_decision (line 648), api/desk.py:state_write (line 930)
    for _ in range(5):
        state, sha = state_read(getter=getter)
        if not isinstance(state, dict):
            state = {}
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        merged = merge_decision(decisions.get(draft_id), patch, now=now, approver=approver, required=required)
        decisions[draft_id] = merged
        payload = {'updated_at': now or _now_iso(), 'decisions': decisions}
        status, body, ok = state_write(payload, sha, 'Save reviewer decision', poster=poster)
        if ok:
            return {'ok': True, 'updated_at': payload['updated_at'], 'decisions': decisions}
    raise RuntimeError('Another reviewer saved at the same time. Try again.')


def _utc_dt(value):
    if value is None:
        return None
    dt = value if isinstance(value, datetime.datetime) else _parse_dt(value)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _iso_time(value=None):
    if isinstance(value, str) and value.strip():
        return value.strip()
    return (_utc_dt(value) or _now_utc()).isoformat(timespec='seconds').replace('+00:00', 'Z')


def discarded_at(decision):
    """When this decision last moved to discarded, or None when it is not discarded."""
    if not isinstance(decision, dict) or decision.get('status') != 'discarded':
        return None
    history = decision.get('history') if isinstance(decision.get('history'), list) else []
    for item in reversed(history):
        if isinstance(item, dict) and item.get('action') == 'Discarded draft':
            at = _utc_dt(item.get('at'))
            if at is not None:
                return at
    return _utc_dt(decision.get('at'))


def expired_discarded_ids(decisions, now=None, days=DISCARD_RETENTION_DAYS):
    """Draft IDs that stayed in discarded for at least days."""
    when = _utc_dt(now) or _now_utc()
    cutoff = when - datetime.timedelta(days=max(1, int(days)))
    out = []
    for draft_id, decision in (decisions or {}).items():
        if not isinstance(draft_id, str):
            continue
        at = discarded_at(decision)
        if at is not None and at <= cutoff:
            out.append(draft_id)
    return out


def purge_discarded_docs(drafts_doc, state, now=None, days=DISCARD_RETENTION_DAYS):
    """Remove expired discarded drafts and their decisions. Returns (drafts_doc, state, removed_ids)."""
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    expired = set(expired_discarded_ids(decisions, now=now, days=days))
    if not expired:
        return drafts_doc, state, []
    source = drafts_doc if isinstance(drafts_doc, dict) else {'drafts': []}
    drafts = source.get('drafts') if isinstance(source.get('drafts'), list) else []
    new_drafts = dict(source)
    new_drafts['drafts'] = [d for d in drafts if not (isinstance(d, dict) and d.get('id') in expired)]
    new_state = {'updated_at': _iso_time(now), 'decisions': {k: v for k, v in decisions.items() if k not in expired}}
    return new_drafts, new_state, sorted(expired)


def _remove_drafts_remote(draft_ids, message, getter=None, poster=None):
    draft_ids = set(draft_ids)
    for _ in range(4):
        doc, sha = github_read_json(DRAFTS_PATH, getter=getter)
        source = doc if isinstance(doc, dict) else {'drafts': []}
        drafts = source.get('drafts') if isinstance(source.get('drafts'), list) else []
        kept_drafts = [d for d in drafts if not (isinstance(d, dict) and d.get('id') in draft_ids)]
        if len(kept_drafts) == len(drafts):
            return True
        payload = dict(source)
        payload['drafts'] = kept_drafts
        _, _, ok = github_write_json(DRAFTS_PATH, payload, sha, message, poster=poster)
        if ok:
            return True
    raise RuntimeError('Another change saved at the same time. Try again.')


def _remove_state_decisions(draft_ids, message, now=None, getter=None, poster=None):
    draft_ids = set(draft_ids)
    at = _iso_time(now)
    for _ in range(4):
        state, sha = state_read(getter=getter)
        if not isinstance(state, dict):
            state = {}
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        payload = {'updated_at': at, 'decisions': {k: v for k, v in decisions.items() if k not in draft_ids}}
        if len(payload['decisions']) == len(decisions):
            return payload
        _, _, ok = state_write(payload, sha, message, poster=poster)
        if ok:
            return payload
    raise RuntimeError('Another reviewer saved at the same time. Try again.')


def delete_discarded_draft(draft_id, now=None, getter=None, poster=None):
    """Permanently delete one discarded draft and its decision."""
    draft_id = clean_text(draft_id, 120)
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    state, _ = state_read(getter=getter)
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    decision = decisions.get(draft_id)
    if not isinstance(decision, dict) or decision.get('status') != 'discarded':
        raise ValueError('Only discarded drafts can be permanently removed.')
    drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
    drafts = drafts_doc.get('drafts') if isinstance(drafts_doc, dict) and isinstance(drafts_doc.get('drafts'), list) else []
    if not any(isinstance(d, dict) and d.get('id') == draft_id for d in drafts):
        raise ValueError('Draft not found. Reload the page and try again.')
    _remove_drafts_remote([draft_id], 'Permanently delete discarded draft', getter=getter, poster=poster)
    saved = _remove_state_decisions([draft_id], 'Permanently delete discarded draft',
                                    now=now, getter=getter, poster=poster)
    return {'ok': True, 'deleted': draft_id, 'updated_at': saved['updated_at'],
            'decisions': saved['decisions']}


def purge_expired_discarded(now=None, getter=None, poster=None, days=DISCARD_RETENTION_DAYS):
    """Permanently delete discarded drafts that stayed in discarded for at least days."""
    drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
    state, _ = state_read(getter=getter)
    _, _, removed = purge_discarded_docs(drafts_doc, state, now=now, days=days)
    if not removed:
        return []
    _remove_drafts_remote(removed, 'Remove old discarded drafts', getter=getter, poster=poster)
    _remove_state_decisions(removed, 'Remove old discarded drafts', now=now, getter=getter, poster=poster)
    return removed


def fetch_effective_draft(draft_id, getter=None):
    draft_id = clean_text(draft_id, 120)
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    draft = next((d for d in drafts if isinstance(d, dict) and d.get('id') == draft_id), None)
    if draft is None:
        raise ValueError('Draft not found. Reload the page and try again.')
    state, _ = state_read(getter=getter)
    decisions = state.get('decisions') if isinstance(state, dict) and isinstance(state.get('decisions'), dict) else {}
    # Calls: api/desk.py:apply_decision (line 769)
    return apply_decision(draft, decisions.get(draft_id))


# ===== Subscribers =====

MAX_SUBSCRIBERS = 200


def load_subscribers():
    items_doc, _ = private_read_json('subscribers.json')
    items = items_doc.get('subscribers') if isinstance(items_doc, dict) else []
    out = []
    seen = set()
    for item in items or []:
        email = str(item or '').strip()
        if EMAIL_RE.match(email) and email.lower() not in seen:
            seen.add(email.lower())
            out.append(email)
    return out


def parse_subscriber_csv(text):
    """Read email addresses from CSV text. Returns (emails, invalid_count)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('The CSV file is empty.')
    if len(text) > 500000:
        raise ValueError('The CSV file is too large. The limit is 500 KB.')
    emails = []
    seen_lower = set()
    invalid = 0
    for row in csv.reader(io.StringIO(text)):
        for cell in row:
            value = str(cell or '').strip().strip('<>').strip()
            if not value:
                continue
            if EMAIL_RE.match(value):
                key = value.lower()
                if key not in seen_lower:
                    seen_lower.add(key)
                    emails.append(value)
            elif '@' in value:
                invalid += 1
    if not emails:
        raise ValueError('No email addresses found in the CSV file.')
    return emails, invalid


def save_subscribers(items):
    for _ in range(5):
        doc, sha = private_read_json('subscribers.json')
        payload = {'updated_at': _now_iso(), 'subscribers': items}
        if private_write_json('subscribers.json', payload, sha, 'Update subscriber list'):
            return items
    raise RuntimeError('Another change saved at the same time. Try again.')


def remove_suppression_hashes(tokens, getter=None, poster=None, attempts=5):
    """Remove email hashes from state/suppressions.json after a confirmed re-add."""
    targets = {str(t) for t in tokens if isinstance(t, str) and t}
    if not targets:
        return targets
    for _ in range(attempts):
        doc, sha = github_read_json('state/suppressions.json', getter=getter)
        if not isinstance(doc, dict):
            doc = {}
        hashes = [str(h) for h in doc.get('hashes', []) if isinstance(h, str)]
        kept = [h for h in hashes if h not in targets]
        if kept == hashes:
            return targets
        status, body, ok = github_write_json('state/suppressions.json', {'hashes': kept}, sha,
                                             'Re-add confirmed newsletter subscriber', poster=poster)
        if ok:
            return targets
    raise RuntimeError('Another change saved at the same time. Try again.')


def filter_active_subscribers(items, blocked=None):
    """Hide addresses that unsubscribed from the subscriber count and list."""
    blocked = load_suppressed() if blocked is None else {str(h) for h in blocked}
    if not blocked:
        return list(items)
    return [email for email in items if email_hash(email) not in blocked]


def handle_subscribers(payload):
    op = str(payload.get('op') or 'list').strip().lower()
    if not private_settings():
        if op == 'list':
            return {'ok': True, 'subscribers': [], 'private_store': False,
                    'message': 'Set PRIVATE_REPO and PRIVATE_GITHUB_TOKEN in Vercel to use the private subscriber list.'}
        raise RuntimeError('Set PRIVATE_REPO and PRIVATE_GITHUB_TOKEN in Vercel to use the private subscriber list.')
    raw_items = load_subscribers()
    blocked = load_suppressed()
    items = filter_active_subscribers(raw_items, blocked)
    if op == 'list':
        return {'ok': True, 'subscribers': items, 'private_store': True}
    email = str(payload.get('email') or '').strip()
    if op == 'add':
        if not EMAIL_RE.match(email):
            raise ValueError('Invalid email address.')
        token = email_hash(email)
        readded = token in blocked
        if readded:
            if not payload.get('confirm_readd'):
                return {'ok': True, 'needs_confirm': True, 'unsubscribed': [email], 'email': email,
                        'subscribers': items, 'private_store': True,
                        'message': 'This address unsubscribed from the newsletter. Confirm they asked to be readded before you add them back.'}
            new_blocked = blocked - {token}
            items = filter_active_subscribers(raw_items, new_blocked)
            if email.lower() not in {x.lower() for x in items} and len(items) >= MAX_SUBSCRIBERS:
                raise ValueError('The subscriber list is full (%d addresses).' % MAX_SUBSCRIBERS)
            remove_suppression_hashes([token])
            blocked = new_blocked
        elif len(items) >= MAX_SUBSCRIBERS:
            raise ValueError('The subscriber list is full (%d addresses).' % MAX_SUBSCRIBERS)
        if email.lower() not in {x.lower() for x in items}:
            items.append(email)
            save_subscribers(items)
        return {'ok': True, 'subscribers': items, 'private_store': True, 'readded': readded}
    if op == 'remove':
        if not email:
            raise ValueError('Email address is missing.')
        kept = [x for x in raw_items if x.lower() != email.lower()]
        removed = len(kept) != len(raw_items)
        if removed:
            items = filter_active_subscribers(kept, blocked)
            save_subscribers(items)
        return {'ok': True, 'subscribers': items, 'private_store': True, 'removed': removed}
    if op == 'import':
        # Calls: api/desk.py:parse_subscriber_csv (line 1142)
        emails, invalid = parse_subscriber_csv(payload.get('csv'))
        if not emails:
            raise ValueError('No email addresses found in the CSV file.')
        blocked_emails = []
        for address in emails:
            if email_hash(address) in blocked and address.lower() not in {x.lower() for x in blocked_emails}:
                blocked_emails.append(address)
        if blocked_emails:
            if not payload.get('confirm_readd'):
                return {'ok': True, 'needs_confirm': True, 'unsubscribed': blocked_emails,
                        'subscribers': items, 'private_store': True,
                        'message': '%d address(es) in this file unsubscribed from the newsletter. Confirm they asked to be readded before you add them back.' % len(blocked_emails)}
            new_blocked = blocked - {email_hash(x) for x in blocked_emails}
            items = filter_active_subscribers(raw_items, new_blocked)
        else:
            new_blocked = blocked
        have = {x.lower() for x in items}
        blocked_lower = {x.lower() for x in blocked_emails}
        new = [x for x in emails if x.lower() not in have]
        added = len([x for x in new if x.lower() not in blocked_lower])
        duplicates = len([x for x in emails if x.lower() in have and x.lower() not in blocked_lower])
        if len(items) + len(new) > MAX_SUBSCRIBERS:
            raise ValueError('The CSV adds %d new addresses. The list limit is %d and it has %d now.' % (len(new), MAX_SUBSCRIBERS, len(items)))
        if blocked_emails:
            remove_suppression_hashes({email_hash(x) for x in blocked_emails})
        if new:
            items = items + new
            save_subscribers(items)
        return {'ok': True, 'subscribers': items, 'private_store': True,
                'added': added, 'duplicates': duplicates, 'invalid': invalid,
                'readded': len(blocked_emails)}
    raise ValueError('Unknown subscriber action.')


# ===== Workflow dispatch and scheduled sends =====


def dispatch_workflow(workflow, inputs=None, poster=None):
    """Start a workflow on GitHub. Returns None on success, or raises."""
    token, repo, ref, api = github_settings()
    url = '%s/repos/%s/actions/workflows/%s/dispatches' % (api, repo, urllib.parse.quote(workflow, safe=''))
    headers = {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'content-type': 'application/json',
        'User-Agent': 'assetworks-editorial-desk',
    }
    payload = {'ref': ref}
    if inputs:
        payload['inputs'] = inputs
    post = poster or _post
    status, body = post(url, headers, json.dumps(payload).encode('utf8'))
    if status == 204:
        return
    if status == 401:
        raise RuntimeError('GitHub rejected the token (HTTP 401). Check GITHUB_TOKEN in Vercel.')
    if status == 403:
        raise RuntimeError('The GitHub token cannot start workflows (HTTP 403). Give it Actions read and write permission.')
    if status == 404:
        raise RuntimeError('GitHub could not start the workflow (HTTP 404). The GITHUB_TOKEN in Vercel likely has no Actions write permission. Give it Actions read and write, then redeploy.')
    if status == 422:
        raise RuntimeError('GitHub could not start the workflow (HTTP 422). Check GITHUB_REPO, GITHUB_REF, and GITHUB_WORKFLOW. %s' % body[:160])
    raise RuntimeError('GitHub returned HTTP %s: %s' % (status, body[:200]))


_last_scheduler_dispatch = 0.0


def due_scheduled(decisions, now=None):
    """Return True when any scheduled decision has reached its send time."""
    now_dt = _utc_dt(now) or _now_utc()
    if not isinstance(decisions, dict):
        return False
    for decision in decisions.values():
        if not isinstance(decision, dict) or decision.get('status') != 'scheduled':
            continue
        if claim_is_active(decision, now_dt):
            continue
        due = _utc_dt(decision.get('scheduled'))
        if due is not None and due <= now_dt:
            return True
    return False


def kick_due_scheduler(state):
    """Start the scheduler workflow when a scheduled draft is due. Best effort, at most once a minute."""
    global _last_scheduler_dispatch
    try:
        decisions = state.get('decisions') if isinstance(state, dict) else {}
        if not due_scheduled(decisions):
            return False
        now = time.monotonic()
        if _last_scheduler_dispatch and now - _last_scheduler_dispatch < 60:
            return False
        _last_scheduler_dispatch = now
        workflow = os.getenv('GITHUB_SCHEDULER_WORKFLOW', 'scheduler.yml').strip() or 'scheduler.yml'
        dispatch_workflow(workflow)
        return True
    except Exception:
        return False


def claim_is_active(decision, now=None):
    """True when a sender holds a fresh claim on this scheduled send."""
    if not isinstance(decision, dict):
        return False
    claim = decision.get('send_claim')
    if not isinstance(claim, dict):
        return False
    claimed_at = _utc_dt(claim.get('at'))
    if claimed_at is None:
        return False
    when = _utc_dt(now) if now is not None else _now_utc()
    if when is None:
        return False
    age = (when - claimed_at).total_seconds()
    return -60 <= age < SEND_CLAIM_TTL_SECONDS


def due_send_items(drafts_doc, decisions, now=None):
    """Return (draft, decision) pairs whose send time is due and not claimed by another sender."""
    now_dt = (_utc_dt(now) if now is not None else None) or _now_utc()
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    if not isinstance(decisions, dict):
        return []
    due_items = []
    for draft in drafts:
        if not isinstance(draft, dict) or not draft.get('id'):
            continue
        decision = decisions.get(draft.get('id'))
        if not isinstance(decision, dict) or decision.get('status') != 'scheduled':
            continue
        if claim_is_active(decision, now_dt):
            continue
        due = _utc_dt(decision.get('scheduled'))
        if due is not None and due <= now_dt:
            due_items.append((draft, decision))
    due_items.sort(key=lambda pair: str(pair[1].get('scheduled') or ''))
    return due_items


def _claim_due_decision(draft_id, now_text):
    """Add a Vercel send claim to a due, unclaimed decision with a compare-and-swap write."""
    now_dt = _utc_dt(now_text)
    if now_dt is None:
        return None
    for _ in range(5):
        state, sha = state_read()
        if not isinstance(state, dict):
            return None
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        dec = decisions.get(draft_id)
        if not isinstance(dec, dict) or dec.get('status') != 'scheduled':
            return None
        if claim_is_active(dec, now_dt):
            return None
        due = _utc_dt(dec.get('scheduled'))
        if due is None or due > now_dt:
            return None
        claimed = dict(dec)
        claimed['send_claim'] = {'by': 'vercel', 'at': now_text}
        decisions[draft_id] = claimed
        next_state = dict(state)
        next_state['decisions'] = decisions
        next_state['updated_at'] = now_text
        _, _, ok = state_write(next_state, sha, 'Claim scheduled send for Vercel sender')
        if ok:
            return claimed
    return None


def _scheduled_history_entry(draft, decision, result, status_value, at):
    entry = {
        'run_at': at,
        'status': status_value,
        'subject': str(draft.get('subject', ''))[:180],
        'stories': len(draft.get('stories', [])) if isinstance(draft.get('stories'), list) else 0,
        'draft_id': str(draft.get('id', '')),
        'mode': 'SCHEDULED EMAIL',
    }
    if result is not None:
        entry['recipients'] = result.get('count', 0)
    else:
        entry['error'] = str((decision or {}).get('send_error', ''))[:300]
    return entry


def _record_scheduled_status(draft, decision, result, sent, at):
    """Update docs/data/status.json in the public repo after a Vercel scheduled send."""
    def mutate(latest):
        history = latest.get('history') if isinstance(latest.get('history'), list) else []
        history.insert(0, _scheduled_history_entry(draft, decision, result, 'sent' if sent else 'send_failed', at))
        latest['history'] = history[:SEND_HISTORY_LIMIT]
        if sent:
            latest['last_send'] = {
                'draft_id': str(draft.get('id', '')),
                'at': at,
                'recipients': result.get('count', 0),
                'subject': result.get('subject', draft.get('subject', '')),
                'mode': 'SCHEDULED EMAIL',
            }
        return latest
    for _ in range(5):
        doc, sha = github_read_json(STATUS_PATH)
        if not isinstance(doc, dict):
            doc = {}
        _, _, ok = github_write_json(STATUS_PATH, mutate(copy.deepcopy(doc)), sha,
                                     'Record scheduled send' if sent else 'Record failed scheduled send')
        if ok:
            return True
    return False


def _finish_scheduled_send(draft_id, claimed, draft, result, error, at):
    """Save the sent or failed result for a claimed decision, then record public status."""
    dec = dict(claimed)
    dec.pop('send_claim', None)
    if error is None:
        dec.pop('send_error', None)
        dec.pop('failed_at', None)
        dec.update({
            'status': 'sent',
            'sent_at': at,
            'sent_count': result.get('count', 0),
            'sent_to': result.get('sent_to', []),
            'sent_via': 'scheduled',
        })
    else:
        for key in ('sent_at', 'sent_count', 'sent_to', 'sent_via'):
            dec.pop(key, None)
        dec.update({'status': 'send_failed', 'send_error': str(error)[:300], 'failed_at': at})
    wrote = False
    for _ in range(5):
        state, sha = state_read()
        if not isinstance(state, dict):
            state = {}
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        decisions[draft_id] = dec
        next_state = dict(state)
        next_state['decisions'] = decisions
        next_state['updated_at'] = at
        _, _, ok = state_write(next_state, sha,
                               'Mark scheduled newsletter sent' if error is None else 'Record failed scheduled send')
        if ok:
            wrote = True
            break
    try:
        _record_scheduled_status(draft, dec, result, error is None, at)
    except Exception:
        pass
    return wrote


def record_manual_send(draft_id, result, user='', now=None):
    """Mark a decision as sent after a signed-in manual send. Returns the decisions map."""
    draft_id = clean_text(draft_id, 120)
    if not draft_id:
        raise ValueError('Draft ID is missing.')
    at = now or _now_iso()
    count = result.get('count', 0) if isinstance(result, dict) else 0
    sent_to = list(result.get('sent_to', [])) if isinstance(result, dict) else []
    for _ in range(5):
        state, sha = state_read()
        if not isinstance(state, dict):
            state = {}
        decisions = state.get('decisions') if isinstance(state.get('decisions'), dict) else {}
        dec = decisions.get(draft_id) if isinstance(decisions.get(draft_id), dict) else {}
        dec = dict(dec)
        for key in ('send_claim', 'send_error', 'failed_at'):
            dec.pop(key, None)
        dec.update({
            'status': 'sent',
            'sent_at': at,
            'sent_count': count,
            'sent_to': sent_to,
            'sent_via': 'manual',
            'at': at,
        })
        history = dec.get('history') if isinstance(dec.get('history'), list) else []
        history = list(history)
        history.append({
            'at': at,
            'by': user or 'reviewer',
            'action': 'Sent manually',
            'detail': ('%d address' % count) + ('' if count == 1 else 'es'),
        })
        dec['history'] = history[-20:]
        decisions[draft_id] = dec
        next_state = dict(state)
        next_state['decisions'] = decisions
        next_state['updated_at'] = at
        _, _, ok = state_write(next_state, sha, 'Mark manual newsletter send')
        if ok:
            return decisions
    return None


def send_due_from_vercel(state=None, now=None, transport=None):
    """Send due scheduled drafts from Vercel with the Vercel Brevo key and GitHub tokens."""
    if not os.getenv('BREVO_API_KEY', '').strip():
        return []
    if not os.getenv('GITHUB_TOKEN', '').strip():
        return []
    drafts_doc, _ = github_read_json(DRAFTS_PATH)
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    decisions = state.get('decisions') if isinstance(state, dict) else {}
    now_dt = (_utc_dt(now) if now is not None else None) or _now_utc()
    try:
        max_recipients = int(os.getenv('VERCEL_SEND_MAX_RECIPIENTS', '25').strip() or '25')
    except ValueError:
        max_recipients = 25
    # Calls: api/desk.py:due_send_items (line 1371), api/desk.py:send_email (line 431),
    # api/desk.py:_finish_scheduled_send (line 1465)
    results = []
    started = time.monotonic()
    for draft, decision in due_send_items(drafts_doc, decisions, now_dt):
        if len(results) >= 3 or time.monotonic() - started > VERCEL_SEND_BUDGET_SECONDS:
            break
        try:
            count = len(parse_recipients(decision.get('recipients')))
        except ValueError:
            count = None
        if count is not None and count > max_recipients:
            continue
        draft_id = str(draft.get('id') or '')
        claimed = _claim_due_decision(draft_id, _now_iso())
        if claimed is None:
            continue
        try:
            recipients = parse_recipients(claimed.get('recipients'))
            effective = apply_decision(draft, claimed)
            result = send_email(effective, recipients, transport=transport)
        except Exception as exc:
            failed_text = str(exc)
            _finish_scheduled_send(draft_id, claimed, draft, None, failed_text, _now_iso())
            results.append({'draft_id': draft_id, 'status': 'send_failed', 'error': failed_text[:300]})
            continue
        _finish_scheduled_send(draft_id, claimed, draft, result, None, _now_iso())
        results.append({'draft_id': draft_id, 'status': 'sent', 'count': result.get('count', 0)})
    return results


def handle_due_drafts(state=None):
    """Send due drafts from Vercel; start the Actions scheduler as a backup when work stays due.

    Returns (sent_results, backup_started, latest_state).
    """
    sent = []
    try:
        sent = send_due_from_vercel(state)
    except Exception:
        sent = []
    latest = read_state()
    started = False
    if due_scheduled(latest.get('decisions')):
        started = kick_due_scheduler(latest)
    return sent, started, latest


def state_response():
    """Read shared state, send due drafts from Vercel, and start the backup scheduler if still due."""
    state = read_state()
    if due_scheduled(state.get('decisions')):
        _, _, state = handle_due_drafts(state)
    return state


def tick_key_status(key):
    """Return True when the tick may run. An empty key is always accepted; a wrong key is rejected."""
    expected = os.getenv('TICK_KEY', '').strip()
    supplied = str(key or '').strip()
    if not supplied or not expected:
        return True
    return hmac.compare_digest(supplied, expected)


# ===== Daily agent backup and tick =====

AGENT_BACKUP_HOUR_UTC = 14
AGENT_CRON_HOUR_UTC = 12


def _hour_setting(name, default):
    """Read a UTC hour setting (0 to 23). Return None for off and the default for bad values."""
    raw = os.getenv(name, '').strip().lower()
    if raw in ('off', 'none', 'no', 'false'):
        return None
    try:
        hour = int(raw) if raw else default
    except ValueError:
        return default
    return hour if 0 <= hour <= 23 else default


def agent_backup_hour():
    """Hour in UTC after which the tick may start the daily agent. None when off."""
    return _hour_setting('AGENT_BACKUP_HOUR_UTC', AGENT_BACKUP_HOUR_UTC)


def agent_cron_hour():
    """Hour in UTC when the daily newsletter cron runs. Automatic drafts from this hour on count for today."""
    hour = _hour_setting('AGENT_CRON_HOUR_UTC', AGENT_CRON_HOUR_UTC)
    return AGENT_CRON_HOUR_UTC if hour is None else hour


def agent_runs(workflow, getter=None):
    """Return recent runs of the agent workflow as [{'created': datetime, 'status': str}]."""
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('The backend has no GitHub token. Add GITHUB_TOKEN in Vercel and redeploy.')
    repo = os.getenv('GITHUB_REPO', 'StrattonSS/assetworks-newsletter-demo').strip() or 'StrattonSS/assetworks-newsletter-demo'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    url = '%s/repos/%s/actions/workflows/%s/runs?per_page=20' % (
        api, repo, urllib.parse.quote(workflow, safe=''))
    status, body = (getter or _get)(url, github_headers(token))
    if status != 200:
        raise RuntimeError('GitHub could not list workflow runs (HTTP %s).' % status)
    try:
        runs = json.loads(body).get('workflow_runs') or []
    except (ValueError, AttributeError):
        runs = []
    out = []
    for item in runs:
        if not isinstance(item, dict):
            continue
        created = _utc_dt(item.get('created_at'))
        if created is None:
            continue
        out.append({'created': created, 'status': str(item.get('status') or '')})
    return out


def has_automatic_draft_since(drafts_doc, since):
    """True when a draft from a scheduled run (run_source scheduled) was published at or after since."""
    since_dt = _utc_dt(since)
    if since_dt is None:
        return False
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    for draft in drafts:
        if not isinstance(draft, dict) or draft.get('run_source') != 'scheduled':
            continue
        created = _utc_dt(draft.get('created_at'))
        if created is not None and created >= since_dt:
            return True
    return False


def ensure_daily_agent(now=None, getter=None, poster=None):
    """Start the daily agent when today has no automatic draft yet and the schedule looks late or skipped.

    Called from the tick only, after AGENT_BACKUP_HOUR_UTC (default 14:00 UTC, two hours
    after the 12:00 UTC cron). It skips when the daily cycle already has a draft with
    run_source 'scheduled' (a draft created at or after AGENT_CRON_HOUR_UTC today, so a
    draft from an earlier cron slot before 12:00 UTC does not count), when a run of the
    agent workflow is active, or when any run of that workflow started at or after the
    backup hour today. The backup run gets run_source 'scheduled', so the desk shows it
    as Automatic run. Fails safe: it never raises.
    """
    hour = agent_backup_hour()
    if hour is None:
        return {'checked': False, 'started': False, 'reason': 'The agent backup trigger is off.'}
    if not os.getenv('GITHUB_TOKEN', '').strip():
        return {'checked': False, 'started': False, 'reason': 'No GitHub token.'}
    now_dt = (_utc_dt(now) if now is not None else None) or _now_utc()
    if now_dt.hour < hour:
        return {'checked': True, 'started': False, 'reason': 'Before the backup hour.'}
    workflow = os.getenv('GITHUB_WORKFLOW', 'newsletter.yml').strip() or 'newsletter.yml'
    since = now_dt.replace(hour=hour, minute=0, second=0, microsecond=0)
    cycle_start = now_dt.replace(hour=agent_cron_hour(), minute=0, second=0, microsecond=0)
    if cycle_start > now_dt:
        cycle_start -= datetime.timedelta(days=1)
    try:
        drafts_doc, _ = github_read_json(DRAFTS_PATH, getter=getter)
        if has_automatic_draft_since(drafts_doc, cycle_start):
            return {'checked': True, 'started': False, 'reason': 'An automatic draft is already on the desk for this daily cycle.'}
        runs = agent_runs(workflow, getter=getter)
        if any(run['status'] in ('queued', 'in_progress', 'waiting', 'pending') for run in runs):
            return {'checked': True, 'started': False, 'reason': 'An agent run is active now.'}
        if any(run['created'] >= since for run in runs):
            return {'checked': True, 'started': False, 'reason': 'An agent run already started since the backup hour.'}
        dispatch_workflow(workflow, {'run_source': 'scheduled'}, poster=poster)
        return {'checked': True, 'started': True, 'reason': 'Started the backup run.'}
    except Exception as exc:
        return {'checked': True, 'started': False, 'reason': str(exc)[:200]}


def handle_tick(key):
    """Handle one external cron tick. Sends due drafts, starts the backup scheduler, and backs up the daily agent run."""
    if not tick_key_status(key):
        return 403, {'ok': False, 'error': 'The tick key is not correct.'}
    # Calls: api/desk.py:handle_due_drafts (line 1594), api/desk.py:ensure_daily_agent (line 1699)
    purged = []
    purge_error = ''
    try:
        purged = purge_expired_discarded()
    except Exception as exc:
        purge_error = str(exc)[:200]
    state = read_state()
    due = due_scheduled(state.get('decisions'))
    sent = []
    started = False
    if due:
        sent, started, _ = handle_due_drafts(state)
    agent = ensure_daily_agent()
    reply = {'ok': True, 'due': due, 'sent': sent, 'started': started, 'purged': purged, 'agent_backup': agent}
    if purge_error:
        reply['purge_error'] = purge_error
    return 200, reply


def dispatch_run(poster=None, steering=''):
    """Start the newsletter agent workflow on GitHub, with an optional steering note."""
    workflow = os.getenv('GITHUB_WORKFLOW', 'newsletter.yml').strip() or 'newsletter.yml'
    note = clean_text(steering, 500)
    inputs = {'run_source': 'manual'}
    if note:
        inputs['steering'] = note
    dispatch_workflow(workflow, inputs, poster=poster)
    return {'ok': True, 'message': 'Agent run started on GitHub. It takes about 1 to 2 minutes. The new draft shows here when it is done.'}


# ===== Run status and progress =====


def run_status():
    """Return the latest agent workflow run and its job steps from GitHub."""
    token = os.getenv('GITHUB_TOKEN', '').strip()
    if not token:
        return {'ok': True, 'run': None, 'steps': [],
                'message': 'The backend has no GitHub token. Add GITHUB_TOKEN in Vercel and redeploy.'}
    repo = os.getenv('GITHUB_REPO', 'StrattonSS/assetworks-newsletter-demo').strip() or 'StrattonSS/assetworks-newsletter-demo'
    workflow = os.getenv('GITHUB_WORKFLOW', 'newsletter.yml').strip() or 'newsletter.yml'
    api = os.getenv('GITHUB_API_URL', GITHUB_API).strip().rstrip('/') or GITHUB_API
    headers = {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'assetworks-editorial-desk',
    }
    runs_url = '%s/repos/%s/actions/workflows/%s/runs?per_page=1' % (
        api, repo, urllib.parse.quote(workflow, safe=''))
    try:
        status, body = _get(runs_url, headers)
    except Exception as exc:
        return {'ok': True, 'run': None, 'steps': [],
                'message': 'Could not read the GitHub run: ' + str(exc)[:160]}
    if status != 200:
        return {'ok': True, 'run': None, 'steps': [],
                'message': 'GitHub returned HTTP %s while reading the run.' % status}
    try:
        runs = json.loads(body).get('workflow_runs') or []
    except (ValueError, AttributeError):
        runs = []
    if not runs or not isinstance(runs[0], dict):
        return {'ok': True, 'run': None, 'steps': [], 'message': 'No agent run found on GitHub yet.'}
    latest = runs[0]
    steps = []
    run_id = latest.get('id')
    if run_id:
        jobs_url = '%s/repos/%s/actions/runs/%s/jobs?per_page=5' % (api, repo, run_id)
        try:
            status, body = _get(jobs_url, headers)
        except Exception:
            status, body = 0, ''
        if status == 200:
            try:
                jobs = json.loads(body).get('jobs') or []
            except (ValueError, AttributeError):
                jobs = []
            if jobs and isinstance(jobs[0], dict):
                for item in jobs[0].get('steps') or []:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get('name') or 'Step')[:120]
                    if name.startswith('Post '):
                        continue
                    state = 'queued'
                    if item.get('status') == 'in_progress':
                        state = 'running'
                    elif item.get('status') == 'completed':
                        conclusion = item.get('conclusion')
                        if conclusion == 'skipped':
                            continue
                        state = 'done' if conclusion in ('success', None) else 'failed'
                    steps.append({'label': WORKFLOW_STEP_LABELS.get(name, name), 'status': state})
    run = {
        'status': str(latest.get('status') or ''),
        'conclusion': str(latest.get('conclusion') or ''),
        'url': str(latest.get('html_url') or ''),
        'created_at': str(latest.get('created_at') or ''),
    }
    # Calls: api/desk.py:read_agent_progress (line 1863)
    live = read_agent_progress(repo, run)
    if live:
        run['stage'] = live['stage']
        run['detail'] = live['detail']
        steps = live['steps']
    return {'ok': True, 'run': run, 'steps': steps}


WORKFLOW_STEP_LABELS = {
    'Set up job': 'Starting the agent',
    'Check out repository': 'Loading the source list',
    'Set up Python': 'Loading the tools',
    'Run newsletter agent': 'Checking official sources',
    'Publish draft to demo site': 'Publishing the new draft to the desk',
    'Record failed run': 'Recording the failed run',
    'Commit demo data': 'Saving the new draft',
}


def read_agent_progress(repo, run):
    """Read live agent steps from the agent-progress branch when they belong to this run."""
    created = str(run.get('created_at') or '')
    url = 'https://raw.githubusercontent.com/%s/agent-progress/progress.json' % repo
    try:
        status, body = _get(url, {'User-Agent': 'assetworks-editorial-desk'})
    except Exception:
        return None
    if status != 200:
        return None
    try:
        doc = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get('steps'), list):
        return None
    started = str(doc.get('started_at') or '')
    if started and created and started[:19] < created[:19]:
        return None
    steps = []
    for item in doc['steps']:
        if not isinstance(item, dict) or not item.get('label'):
            continue
        state = str(item.get('status') or '')
        if state not in ('done', 'failed', 'running', 'queued'):
            state = 'queued'
        steps.append({'label': str(item['label'])[:120], 'status': state,
                      'detail': str(item.get('detail') or '')[:160]})
    if not steps:
        return None
    return {'stage': str(doc.get('stage') or ''),
            'detail': str(doc.get('detail') or '')[:160],
            'steps': steps}


def dispatch_revise(draft_id, notes, poster=None):
    """Start the revise workflow on GitHub with reviewer notes. Returns a status message."""
    draft_id = clean_text(draft_id, 120)
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,120}', draft_id or ''):
        raise ValueError('Invalid draft ID')
    note_text = clean_text(notes, 2000)
    if not note_text:
        raise ValueError('Add notes so the agent knows what to change.')
    workflow = os.getenv('GITHUB_REVISE_WORKFLOW', 'revise.yml').strip() or 'revise.yml'
    dispatch_workflow(workflow, {'draft_id': draft_id, 'notes': note_text}, poster=poster)
    return {'ok': True, 'message': 'The agent is revising the draft on GitHub. It takes about 1 to 2 minutes. The updated draft shows here when it is done.'}


def dispatch_compile(selections, notes='', poster=None):
    """Start the compile workflow on GitHub with the reviewer picks. Returns a status message."""
    if not isinstance(selections, list) or not selections:
        raise ValueError('Choose at least one highlight.')
    clean = []
    for group in selections:
        if not isinstance(group, dict):
            raise ValueError('Invalid selection')
        draft_id = clean_text(group.get('draft_id'), 120)
        if not draft_id:
            raise ValueError('Invalid selection')
        urls = group.get('stories') if isinstance(group.get('stories'), list) else []
        clean.append({
            'draft_id': draft_id,
            'stories': [str(u)[:500] for u in urls[:5]],
            'spotlight': bool(group.get('spotlight')),
            'events': bool(group.get('events')),
        })
    raw = json.dumps(clean, separators=(',', ':'), ensure_ascii=False)
    if len(raw) > 24000:
        raise ValueError('The selection is too large. Pick fewer items.')
    workflow = os.getenv('GITHUB_COMPILE_WORKFLOW', 'compile.yml').strip() or 'compile.yml'
    dispatch_workflow(workflow, {'selections': raw, 'notes': clean_text(notes, 2000)}, poster=poster)
    return {'ok': True, 'message': 'Combining the picks on GitHub. It takes about 1 to 2 minutes. The new draft shows here when it is done.'}


# ===== Authentication =====

HASH_PREFIX = 'pbkdf2_sha256'
DEFAULT_ITERATIONS = 210000

# Demo account is disabled by default. ALLOW_DEMO_LOGIN=1 enables it for local testing only.
DEMO_USERNAME = 'facilitysupport@assetworks.com'
DEMO_PASSWORD = 'admin'


class AuthError(Exception):
    pass


def _b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _unb64u(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def hash_password(password, iterations=DEFAULT_ITERATIONS, salt=None):
    password = str(password or '')
    salt = salt if salt is not None else os.urandom(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf8'), salt, int(iterations))
    return '%s$%d$%s$%s' % (HASH_PREFIX, int(iterations), _b64u(salt), _b64u(digest))


def verify_password(secret, password):
    secret = str(secret or '')
    password = str(password or '')
    if secret.startswith(HASH_PREFIX + '$'):
        try:
            _, iterations, salt_text, digest_text = secret.split('$', 3)
            expected = _unb64u(digest_text)
            actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf8'), _unb64u(salt_text), int(iterations))
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(actual, expected)
    return hmac.compare_digest(password.encode('utf8'), secret.encode('utf8'))


def load_env_users():
    """Return accounts from environment variables only."""
    users = {}
    raw = os.getenv('DESK_USERS', '').strip()
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            for name, secret in parsed.items():
                name = str(name).strip()
                if name and isinstance(secret, str) and secret.strip():
                    users[name] = secret.strip()
    single_user = os.getenv('DESK_USERNAME', '').strip()
    single_secret = os.getenv('DESK_PASSWORD_HASH', '').strip() or os.getenv('DESK_PASSWORD', '').strip()
    if single_user and single_secret:
        users.setdefault(single_user, single_secret)
    return users


def demo_login_active(env_users=None):
    """The demo account needs ALLOW_DEMO_LOGIN=1 and no real account configured."""
    has_env_users = bool(load_env_users() if env_users is None else env_users)
    return os.getenv('ALLOW_DEMO_LOGIN', '').strip() == '1' and not has_env_users


def load_users():
    """Return {username: secret}. Includes the demo account when no env account is set."""
    users = load_env_users()
    if not users and demo_login_active(users):
        users[DEMO_USERNAME] = DEMO_PASSWORD
    return users


def auth_configured():
    return bool(load_users())


def verify_login(username, password):
    users = load_users()
    username = str(username or '').strip()
    password = str(password or '')
    if not users or not username or not password:
        return False
    secret = users.get(username)
    if secret is None:
        verify_password(hash_password('not-a-real-password', salt=b'0123456789abcdef'), password)
        return False
    return verify_password(secret, password)


def signing_key():
    secret = os.getenv('SESSION_SECRET', '').strip()
    if not secret:
        raise AuthError('SESSION_SECRET must be configured to sign sessions.')
    return hashlib.sha256(secret.encode('utf8')).digest()


def ttl_seconds():
    try:
        hours = float(os.getenv('SESSION_TTL_HOURS', '12') or '12')
    except ValueError:
        hours = 12
    hours = max(0.1, min(hours, 168))
    return int(hours * 3600)


def make_token(username, now=None):
    now = int(time.time() if now is None else now)
    payload = {'sub': str(username), 'iat': now, 'exp': now + ttl_seconds()}
    body = _b64u(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf8'))
    sig = _b64u(hmac.new(signing_key(), body.encode('ascii'), hashlib.sha256).digest())
    return body + '.' + sig


def verify_token(token, now=None):
    token = str(token or '').strip()
    if not token or '.' not in token:
        raise AuthError('Sign in to use the desk.')
    body, sig = token.split('.', 1)
    expected = _b64u(hmac.new(signing_key(), body.encode('ascii'), hashlib.sha256).digest())
    if not hmac.compare_digest(sig.encode('ascii'), expected.encode('ascii')):
        raise AuthError('Your session is not valid. Sign in again.')
    try:
        payload = json.loads(_unb64u(body).decode('utf8'))
    except (ValueError, TypeError):
        raise AuthError('Your session is not valid. Sign in again.')
    if not isinstance(payload, dict) or not payload.get('sub'):
        raise AuthError('Your session is not valid. Sign in again.')
    now = int(time.time() if now is None else now)
    try:
        exp = int(payload.get('exp') or 0)
    except (TypeError, ValueError):
        exp = 0
    if exp <= now:
        raise AuthError('Your session expired. Sign in again.')
    if str(payload['sub']) not in load_users():
        raise AuthError('This account is no longer active. Sign in again.')
    return str(payload['sub'])


def authenticate(header):
    value = str(header or '').strip()
    if not value:
        raise AuthError('Sign in to use the desk.')
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != 'bearer':
        raise AuthError('Sign in to use the desk.')
    return verify_token(parts[1])


def origin_allowed(origin):
    """Allow the GitHub Pages site, the Vercel site, and local test pages only."""
    origin = str(origin or '').strip()
    if not origin:
        return False
    if origin in DEFAULT_ORIGINS:
        return True
    if any(re.match(pattern, origin) for pattern in DEFAULT_ORIGIN_PATTERNS):
        return True
    extra = os.getenv('DESK_ORIGIN', '').strip()
    if extra and origin == extra:
        return True
    return bool(re.match(r'^http://(127\.0\.0\.1|localhost)(:\d+)?$', origin))


def public_health():
    return {
        'ok': True,
        'mode': 'remote',
        'login_required': True,
        'login_ready': auth_configured(),
    }


def capabilities(username=None):
    has_cloudflare_keys = os.getenv('CLOUDFLARE_ACCOUNT_ID') and os.getenv('CLOUDFLARE_API_TOKEN')
    has_model = bool(os.getenv('GROQ_API_KEY') or os.getenv('OPENROUTER_API_KEY')
                     or os.getenv('GEMINI_API_KEY') or has_cloudflare_keys)
    email_ready = bool(os.getenv('BREVO_API_KEY', '').strip())
    token_ready = bool(os.getenv('GITHUB_TOKEN', '').strip())
    out = {
        'ok': True,
        'mode': 'remote',
        'authenticated': bool(username),
        'username': str(username or ''),
        'run_ready': token_ready,
        'compile_ready': token_ready,
        'revise_ready': token_ready,
        'state_ready': token_ready,
        'schedule_ready': token_ready,
        'required_approvals': required_approvals(),
        'email_ready': email_ready,
        'ai_ready': has_model,
        'private_store_ready': bool(os.getenv('PRIVATE_REPO', '').strip()),
    }
    return out


def handle_login(username, password):
    if not auth_configured():
        raise AuthError('The desk login is not set up on the backend. Add DESK_USERNAME and DESK_PASSWORD (or DESK_PASSWORD_HASH) in Vercel and redeploy.')
    if not verify_login(username, password):
        time.sleep(0.25)
        raise AuthError('The username or password is not correct.')
    username = str(username).strip()
    token = make_token(username)
    return {
        'ok': True,
        'token': token,
        'username': username,
        'expires_in': ttl_seconds(),
        'capabilities': capabilities(username),
    }


# ===== HTTP handler =====


class handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _cors_headers(self):
        origin = self.headers.get('Origin', '')
        if origin_allowed(origin):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf8')
        self.send_response(code)
        self._cors_headers()
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.send_header('Access-Control-Max-Age', '600')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        # Calls: api/desk.py:handle_tick (line 1738), api/desk.py:public_state_response (line 947),
        # api/desk.py:state_response (line 1611), api/desk.py:capabilities (line 2116)
        query = parse_qs(urlparse(self.path).query)
        action = (query.get('action') or ['health'])[0] or 'health'
        if action == 'tick':
            try:
                code, body = handle_tick((query.get('key') or [''])[0])
            except Exception as exc:
                code, body = 500, {'ok': False, 'error': str(exc)[:200]}
            self._json(code, body)
            return
        if action == 'public_state':
            try:
                self._json(200, public_state_response())
            except Exception as exc:
                self._json(400, {'ok': False, 'error': str(exc)[:400]})
            return
        if action not in ('health', 'state'):
            self._json(404, {'ok': False, 'error': 'Unknown action'})
            return
        header = self.headers.get('Authorization', '')
        if action == 'health' and not header:
            self._json(200, public_health())
            return
        try:
            username = authenticate(header)
        except AuthError as exc:
            self._json(401, {'ok': False, 'error': str(exc), 'login_required': True})
            return
        if action == 'state':
            try:
                self._json(200, state_response())
            except Exception as exc:
                self._json(400, {'ok': False, 'error': str(exc)[:400]})
            return
        self._json(200, capabilities(username))

    def do_POST(self):
        # Calls: api/desk.py:handle_login (line 2140), api/desk.py:save_decision (line 958),
        # api/desk.py:send_email (line 431), api/desk.py:record_manual_send (line 1505)
        try:
            length = int(self.headers.get('Content-Length') or 0)
            if length <= 0 or length > MAX_BODY:
                raise ValueError('Invalid request size')
            payload = json.loads(self.rfile.read(length).decode('utf8'))
            if not isinstance(payload, dict):
                raise ValueError('Invalid request')
            action = str(payload.get('action') or '').strip()
            if action == 'login':
                try:
                    self._json(200, handle_login(payload.get('username'), payload.get('password')))
                except AuthError as exc:
                    self._json(401, {'ok': False, 'error': str(exc), 'login_required': True})
                return
            try:
                username = authenticate(self.headers.get('Authorization', ''))
            except AuthError as exc:
                self._json(401, {'ok': False, 'error': str(exc), 'login_required': True})
                return
            if action == 'run':
                self._json(200, dispatch_run(steering=payload.get('steering')))
                return
            if action == 'run_status':
                self._json(200, run_status())
                return
            if action == 'revise':
                self._json(200, dispatch_revise(payload.get('draft_id'), payload.get('notes')))
                return
            if action == 'compile':
                self._json(200, dispatch_compile(payload.get('selections'), payload.get('notes')))
                return
            if action == 'state':
                self._json(200, state_response())
                return
            if action == 'decision':
                saved = save_decision(payload.get('draft_id'), payload.get('patch'), approver=username)
                if due_scheduled(saved.get('decisions')):
                    _, _, saved = handle_due_drafts(saved)
                self._json(200, saved)
                return
            if action == 'delete':
                self._json(200, delete_discarded_draft(payload.get('draft_id')))
                return
            if action == 'subscribers':
                self._json(200, handle_subscribers(payload))
                return
            if action == 'send':
                draft = fetch_effective_draft(payload.get('draft_id'))
                to = payload.get('to')
                if isinstance(to, str) and to.strip().lower() == 'subscribers':
                    if not private_settings():
                        raise RuntimeError('Set PRIVATE_REPO and PRIVATE_GITHUB_TOKEN in Vercel to use the private subscriber list.')
                    to = load_subscribers()
                    if not to:
                        raise RuntimeError('No subscribers yet. Add addresses in the Subscribers panel.')
                result = send_email(draft, to)
                decisions = None
                try:
                    decisions = record_manual_send(payload.get('draft_id'), result, username)
                except Exception:
                    pass
                reply = {
                    'ok': True,
                    'count': result['count'],
                    'sent_to': result['sent_to'],
                    'skipped': result.get('skipped', []),
                    'subject': result['subject'],
                }
                if decisions is not None:
                    reply['decisions'] = decisions
                self._json(200, reply)
                return
            self._json(400, {'ok': False, 'error': 'Unknown action'})
        except Exception as exc:
            self._json(400, {'ok': False, 'error': str(exc)[:400]})
