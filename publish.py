"""Publish the latest agent draft as static data for the GitHub Pages demo."""
import datetime, hashlib, json, os, pathlib, re, sys, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).parent
OUT = ROOT / 'output'
DATA = ROOT / 'docs' / 'data'
STATE = ROOT / 'state'
HISTORY_LIMIT = 12
EVENTS_URL = 'https://www.goassetworks.com/events'
CONTACT_URL = 'https://www.goassetworks.com/contact-us'
SPOTLIGHT_LIMIT = 12


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def run_source():
    """Return 'manual' or 'scheduled' for the run that made this draft."""
    value = os.getenv('RUN_SOURCE', '').strip().lower()
    if value in ('manual', 'scheduled'):
        return value
    event = os.getenv('GITHUB_EVENT_NAME', '').strip().lower()
    if event == 'schedule':
        return 'scheduled'
    if event == 'workflow_dispatch':
        return 'manual'
    return ''


CRON_HOUR_UTC = 12


def parse_iso(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        return None


def has_automatic_draft_in_cycle(drafts, when):
    """True when a scheduled draft exists at or after the cron hour of when's cycle."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    when = when.astimezone(datetime.timezone.utc)
    start = when.replace(hour=CRON_HOUR_UTC, minute=0, second=0, microsecond=0)
    if start > when:
        start -= datetime.timedelta(days=1)
    for draft in drafts:
        if not isinstance(draft, dict) or draft.get('run_source') != 'scheduled':
            continue
        created = parse_iso(draft.get('created_at'))
        if created is None:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=datetime.timezone.utc)
        if created.astimezone(datetime.timezone.utc) >= start:
            return True
    return False


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf8')


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def add_history(status, entry):
    history = status.get('history')
    if not isinstance(history, list):
        history = []
    history.insert(0, entry)
    status['history'] = history[:HISTORY_LIMIT]


def route_summary(report):
    """Summarize provider events: which route answered and how many tokens were used."""
    trace = report.get('provider_trace') if isinstance(report, dict) else None
    events = [e for e in trace if isinstance(e, dict)] if isinstance(trace, list) else []
    ok = [e for e in events if e.get('status') == 'success']
    route = ok[-1] if ok else {}
    tokens = 0
    for e in ok:
        usage = e.get('usage') if isinstance(e.get('usage'), dict) else {}
        tokens += as_int(usage.get('total_tokens')) or 0
    provider = route.get('provider')
    model = route.get('model_returned') or route.get('model_requested')
    if not provider or not model:
        return None
    return {
        'provider': str(provider),
        'model': str(model),
        'fallback': not any(e.get('provider') == 'groq' for e in ok),
        'calls': len(events) or None,
        'tokens': tokens or None,
    }


def model_label(route, report):
    if route:
        names = {'groq': 'Groq', 'openrouter': 'OpenRouter', 'gemini': 'Gemini', 'cloudflare': 'Cloudflare'}
        return names.get(route['provider'], route['provider']) + ': ' + route['model']
    model = report.get('model') if isinstance(report, dict) else None
    return str(model) if model else ''


def _run_url():
    server = os.getenv('GITHUB_SERVER_URL', '').strip()
    repo = os.getenv('GITHUB_REPOSITORY', '').strip()
    run_id = os.getenv('GITHUB_RUN_ID', '').strip()
    if server and repo and run_id:
        return '%s/%s/actions/runs/%s' % (server, repo, run_id)
    return ''


def _default_link_fetch(url):
    headers = {'User-Agent': 'Mozilla/5.0'}
    try:
        req = urllib.request.Request(url, headers=headers, method='HEAD')
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return resp.status, ''
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 405):
                return exc.code, ''
        req = urllib.request.Request(url, headers=headers, method='GET')
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.status, ''
    except urllib.error.HTTPError as exc:
        return exc.code, ''
    except Exception as exc:
        return None, str(exc)[:200]


def check_links(urls, fetcher=None):
    """Check that each official link responds. A fetcher returns (status, error)."""
    fetch = fetcher or _default_link_fetch
    out = []
    seen = set()
    for url in urls or []:
        url = str(url or '').strip()
        if not url or url in seen:
            continue
        seen.add(url)
        try:
            status, error = fetch(url)
        except Exception as exc:
            status, error = None, str(exc)[:200]
        ok = isinstance(status, int) and 200 <= status < 400
        out.append({
            'url': url,
            'ok': ok,
            'status': status if isinstance(status, int) else None,
            'error': str(error or '')[:200],
        })
    return out


def _numeric_claims(text):
    claims = []
    pattern = r'\$\s?\d[\d,]*(?:\.\d+)?|\b\d+(?:\.\d+)?\s?%|\b\d[\d,]*(?:\.\d+)?\b'
    for m in re.finditer(pattern, str(text or '')):
        raw = m.group(0)
        value = re.sub(r'[^\d.]', '', raw)
        if not value:
            continue
        is_money = '$' in raw
        is_pct = '%' in raw
        if not is_money and not is_pct and re.fullmatch(r'(?:19|20)\d{2}', value):
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        if not (is_money or is_pct) and number < 100:
            continue
        if value not in claims:
            claims.append(value)
    return claims


def check_claims(draft, candidates):
    """Flag numbers in the draft copy that do not appear in its source excerpt."""
    if not isinstance(draft, dict):
        return []
    by_url = {}
    corpus_all = []
    for item in candidates or []:
        if not isinstance(item, dict):
            continue
        excerpt = str(item.get('excerpt') or '')
        if excerpt:
            corpus_all.append(excerpt)
        if item.get('url'):
            by_url[str(item['url'])] = excerpt

    def has(value, corpus):
        norm = re.sub(r'(?<=\d),(?=\d)', '', str(corpus or ''))
        return bool(re.search(r'(?<![\d.])' + re.escape(value) + r'(?![\d.])', norm))

    warnings = []

    def add(field, text, corpus):
        if not corpus:
            return
        for claim in _numeric_claims(text):
            if not has(claim, corpus):
                item = {'field': field, 'claim': claim}
                if item not in warnings:
                    warnings.append(item)

    add('subject', draft.get('subject', ''), ' '.join(corpus_all))
    add('intro', draft.get('intro', ''), ' '.join(corpus_all))
    for i, s in enumerate(draft.get('stories', []) if isinstance(draft.get('stories'), list) else []):
        if not isinstance(s, dict):
            continue
        corpus = by_url.get(str(s.get('url') or ''), '')
        add('story %d heading' % (i + 1), s.get('heading', ''), corpus)
        add('story %d summary' % (i + 1), s.get('summary', ''), corpus)
    spot = draft.get('spotlight') if isinstance(draft.get('spotlight'), dict) else None
    if spot:
        corpus = by_url.get(str(spot.get('url') or ''), '')
        add('spotlight summary', spot.get('summary', ''), corpus)
    return warnings


def record_failure(error=''):
    status = read_json(DATA / 'status.json', {})
    if not isinstance(status, dict):
        status = {}
    run_at = now_iso()
    source = run_source()
    error = str(error or '').strip()[:300]
    alert = {
        'at': run_at,
        'kind': 'agent_failed',
        'message': error or 'Agent run failed. No draft was created.',
        'run_url': _run_url(),
    }
    alerts = status.get('alerts') if isinstance(status.get('alerts'), list) else []
    alerts.insert(0, alert)
    status['alerts'] = alerts[:10]
    status['last_error'] = error
    status.update({'last_run': run_at, 'run_source': source, 'status': 'failed', 'subject': '', 'stories': 0, 'mode': '', 'model': '', 'draft_id': ''})
    add_history(status, {'run_at': run_at, 'run_source': source, 'status': 'failed', 'subject': '', 'stories': 0, 'mode': '', 'model': '', 'error': error})
    write_json(DATA / 'status.json', status)
    print('Recorded failed agent run.')


def _arg_value(flag):
    if flag in sys.argv:
        at = sys.argv.index(flag)
        if at + 1 < len(sys.argv):
            return sys.argv[at + 1]
    return ''


def main():
    if '--failed' in sys.argv:
        error = _arg_value('--error')
        path = _arg_value('--error-file')
        if path and not error:
            try:
                lines = [ln.strip() for ln in pathlib.Path(path).read_text(encoding='utf8').splitlines() if ln.strip()]
                if lines:
                    error = lines[-1]
            except OSError:
                pass
        record_failure(error)
        return

    report = read_json(OUT / 'editorial_report.json', None)
    drafts_list = report.get('drafts') if isinstance(report, dict) else None
    if isinstance(drafts_list, list) and len(drafts_list) > 1:
        for one in drafts_list:
            publish_one(dict(report, draft=one))
        return
    publish_one(report)


def publish_one(report=None):
    drafts_doc = read_json(DATA / 'drafts.json', {'drafts': []})
    drafts = drafts_doc.get('drafts', []) if isinstance(drafts_doc, dict) else []
    if not isinstance(drafts, list):
        drafts = []
    status = read_json(DATA / 'status.json', {})
    if not isinstance(status, dict):
        status = {}

    last_run = read_json(OUT / 'last_run.json', {'status': 'ok'})
    if not isinstance(last_run, dict):
        last_run = {}

    run_at = now_iso()
    source = run_source()
    checked = as_int(last_run.get('candidates_checked'))
    skipped = as_int(last_run.get('skipped_seen'))
    unseen = as_int(last_run.get('unseen'))

    run_dt = parse_iso(run_at)
    if source == 'scheduled' and run_dt and has_automatic_draft_in_cycle(drafts, run_dt):
        status.update({
            'last_run': run_at,
            'run_source': source,
            'status': 'skipped',
            'subject': '',
            'stories': 0,
            'mode': '',
            'model': '',
            'draft_id': '',
            'work': {
                'checked': checked,
                'skipped': skipped,
                'unseen': unseen,
                'stories': 0,
                'chosen': [],
            },
        })
        add_history(status, {
            'run_at': run_at, 'run_source': source, 'status': 'skipped', 'subject': '', 'stories': 0,
            'mode': '', 'model': '', 'checked': checked, 'skipped': skipped,
        })
        write_json(DATA / 'status.json', status)
        print('Skipped: an automatic draft is already on the desk today.')
        return

    if last_run.get('status') == 'no_new_posts':
        status.update({
            'last_run': run_at,
            'run_source': source,
            'status': 'no_new_posts',
            'subject': '',
            'stories': 0,
            'mode': '',
            'model': '',
            'draft_id': '',
            'work': {
                'checked': checked,
                'skipped': skipped,
                'unseen': unseen,
                'stories': 0,
                'chosen': [],
            },
        })
        add_history(status, {
            'run_at': run_at, 'run_source': source, 'status': 'no_new_posts', 'subject': '', 'stories': 0,
            'mode': '', 'model': '', 'checked': checked, 'skipped': skipped,
        })
        write_json(DATA / 'status.json', status)
        print('No new posts. No draft added.')
        return

    if not isinstance(report, dict):
        report = read_json(OUT / 'editorial_report.json', None)
    draft = report.get('draft') if isinstance(report, dict) else None
    if not isinstance(draft, dict):
        raise SystemExit('No draft found in output/editorial_report.json')

    stories = []
    for s in draft.get('stories', []) if isinstance(draft.get('stories'), list) else []:
        if not isinstance(s, dict):
            continue
        stories.append({
            'heading': str(s.get('heading', ''))[:180],
            'summary': str(s.get('summary', ''))[:1200],
            'reason': str(s.get('reason', ''))[:400],
            'cta': str(s.get('cta', ''))[:80],
            'url': str(s.get('url', '')),
            'source': str(s.get('source', ''))[:40],
            'source_title': str(s.get('source_title', ''))[:180],
            'published': str(s.get('published') or '')[:10],
        })
        if s.get('from_archive'):
            stories[-1]['from_archive'] = True

    events = []
    for e in draft.get('events', []) if isinstance(draft.get('events'), list) else []:
        if not isinstance(e, dict) or not e.get('title'):
            continue
        url = str(e.get('url', ''))
        if not url.startswith(('https://', 'http://')):
            url = EVENTS_URL
        events.append({
            'title': str(e.get('title', ''))[:160],
            'date': str(e.get('date', ''))[:80],
            'location': str(e.get('location', ''))[:100],
            'description': str(e.get('description', ''))[:500],
            'url': url,
        })
    events = events[:3]

    spot = draft.get('spotlight') if isinstance(draft.get('spotlight'), dict) else {}
    spotlight = None
    if spot.get('heading') and spot.get('summary') and str(spot.get('url', '')).startswith('https://www.goassetworks.com/'):
        spotlight = {
            'heading': str(spot.get('heading', ''))[:180],
            'summary': str(spot.get('summary', ''))[:1000],
            'reason': str(spot.get('reason', ''))[:400],
            'cta': str(spot.get('cta', ''))[:80],
            'product': str(spot.get('product', ''))[:120],
            'url': str(spot.get('url', '')),
        }

    contact = draft.get('contact') if isinstance(draft.get('contact'), dict) else {}
    contact_block = None
    if str(contact.get('url', '')) == CONTACT_URL and contact.get('button'):
        contact_block = {
            'heading': str(contact.get('heading', ''))[:180],
            'summary': str(contact.get('summary', ''))[:600],
            'button': str(contact.get('button', ''))[:60],
            'url': CONTACT_URL,
            'phone': str(contact.get('phone', ''))[:40],
            'sales_email': str(contact.get('sales_email', ''))[:120],
            'support_email': str(contact.get('support_email', ''))[:120],
            'address': str(contact.get('address', ''))[:180],
        }

    if not stories and not events and not spotlight:
        raise SystemExit('Draft has no stories, events, or spotlight')

    urls = sorted(s['url'] for s in stories)
    fingerprint = hashlib.sha1(('\n'.join(urls) + '\n' + (spotlight['url'] if spotlight else '')).encode()).hexdigest()[:10]
    subject = str(draft.get('subject', ''))[:180]
    mode = str(report.get('mode', 'LIVE CLOUD WITH FREE FALLBACK'))[:80]

    if checked is None:
        checked = as_int(report.get('candidates_checked'))
    if skipped is None:
        skipped = as_int(report.get('skipped_seen'))
    if unseen is None:
        unseen = as_int(report.get('unseen'))

    trace = report.get('tool_trace')
    tool_calls = len(trace) if isinstance(trace, list) else None
    route = route_summary(report)
    label = model_label(route, report)

    archive_fallback = bool(report.get('archive_fallback')) or (bool(stories) and all(s.get('from_archive') for s in stories))
    work = {
        'checked': checked,
        'skipped': skipped,
        'unseen': unseen,
        'stories': len(stories),
        'events': len(events),
        'spotlight': spotlight['product'] if spotlight else '',
        'archive_fallback': archive_fallback,
        'tool_calls': tool_calls,
        'model_calls': route['calls'] if route else None,
        'tokens': route['tokens'] if route else None,
        'fallback_used': route['fallback'] if route else None,
        'chosen': [{'title': s['source_title'] or s['heading'], 'url': s['url']} for s in stories],
    }

    existing = any(
        sorted(str(x.get('url', '')) for x in d.get('stories', [])) == urls
        for d in drafts if isinstance(d, dict) and isinstance(d.get('stories'), list)
    )
    draft_id = ''
    link_results = []
    claims = []
    email_checks = None
    checked_at = ''
    link_ok = True
    if existing:
        print('The same set of stories is already on the demo site. No new draft added.')
    else:
        draft_id = 'agent-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S') + '-' + fingerprint
        entry = {
            'id': draft_id,
            'created_at': run_at,
            'run_source': run_source(),
            'mode': mode,
            'subject': subject,
            'preheader': str(draft.get('preheader', ''))[:300],
            'intro': str(draft.get('intro', ''))[:1600],
            'stories': stories,
            'events': events,
            'events_url': EVENTS_URL,
            'spotlight': spotlight,
            'contact': contact_block,
        }
        link_targets = [s['url'] for s in stories] + ([spotlight['url']] if spotlight else [])
        if os.getenv('LINK_CHECK', '').strip().lower() != 'off':
            link_results = check_links(link_targets)
        else:
            link_results = [{'url': u, 'ok': True, 'status': None, 'error': 'skipped'} for u in link_targets]
        link_ok = all(x['ok'] for x in link_results) if link_results else True
        candidates = report.get('candidates') if isinstance(report, dict) else []
        claims = check_claims(entry, candidates if isinstance(candidates, list) else [])
        checked_at = now_iso()
        entry['checks'] = {
            'links': link_results,
            'claims': claims,
            'link_check_ok': link_ok,
            'checked_at': checked_at,
        }
        if os.getenv('EMAIL_CHECK', '').strip().lower() != 'off':
            try:
                from send import check_email
                email_checks = check_email(entry)
            except Exception as exc:
                email_checks = {'ok': False, 'checks': [{
                    'id': 'email_check', 'label': 'Email check', 'ok': False,
                    'level': 'warn', 'detail': 'Could not run the email check: ' + str(exc)[:160],
                }]}
        if email_checks is not None:
            entry['email_checks'] = email_checks

        def fail_checks(kind, message):
            at = now_iso()
            alerts = status.get('alerts') if isinstance(status.get('alerts'), list) else []
            alerts.insert(0, {'at': at, 'kind': kind, 'message': message[:300], 'run_url': _run_url()})
            status['alerts'] = alerts[:10]
            status['last_error'] = message[:300]
            status['last_run'] = at
            status['run_source'] = source
            status['status'] = 'failed'
            add_history(status, {
                'run_at': at, 'run_source': source, 'status': 'failed', 'subject': subject, 'stories': len(stories),
                'mode': mode, 'model': label, 'error': message[:300],
            })
            write_json(DATA / 'status.json', status)
            raise SystemExit(message)

        if not link_ok:
            bad = [x['url'] for x in link_results if not x['ok']]
            fail_checks('link_check_failed', 'Link check failed: ' + ', '.join(bad))
        if email_checks is not None and not email_checks.get('ok'):
            bad = [c.get('label', '') for c in email_checks.get('checks', [])
                   if not c.get('ok') and c.get('level') == 'error']
            if not bad:
                bad = [c.get('label', '') for c in email_checks.get('checks', []) if not c.get('ok')][:3]
            if bad:
                fail_checks('email_check_failed', 'Email check failed: ' + ', '.join(bad))

        drafts.insert(0, entry)
        write_json(DATA / 'drafts.json', {'drafts': drafts[:50]})

    if spotlight:
        spots = read_json(STATE / 'spotlights.json', {'urls': []})
        spot_urls = spots.get('urls', []) if isinstance(spots, dict) else []
        if not isinstance(spot_urls, list):
            spot_urls = []
        spot_urls = [u for u in spot_urls if u != spotlight['url']]
        spot_urls.append(spotlight['url'])
        write_json(STATE / 'spotlights.json', {'updated': run_at, 'urls': spot_urls[-SPOTLIGHT_LIMIT:]})

    seen = read_json(STATE / 'seen.json', {'urls': []})
    seen_urls = seen.get('urls', []) if isinstance(seen, dict) else []
    if not isinstance(seen_urls, list):
        seen_urls = []
    for u in urls:
        if u and u not in seen_urls:
            seen_urls.append(u)
    write_json(STATE / 'seen.json', {'updated': run_at, 'urls': seen_urls[-500:]})

    status.update({
        'last_run': run_at,
        'run_source': source,
        'status': 'success',
        'subject': subject,
        'stories': len(stories),
        'mode': mode,
        'model': label,
        'draft_id': draft_id,
        'work': work,
        'last_error': '',
        'alerts': [],
    })
    if isinstance(report.get('source_health'), list):
        status['source_health'] = [dict(x, updated=run_at) if isinstance(x, dict) else x for x in report['source_health']]
    if not existing:
        status['last_checks'] = {
            'link_check_ok': link_ok,
            'claims': len(claims),
            'email_ok': None if email_checks is None else bool(email_checks.get('ok')),
            'checked_at': checked_at,
        }
    add_history(status, {
        'run_at': run_at, 'run_source': source, 'status': 'success', 'subject': subject, 'stories': len(stories),
        'events': len(events), 'spotlight': work['spotlight'], 'archive_fallback': archive_fallback,
        'mode': mode, 'model': label, 'draft_id': draft_id,
        'checked': checked, 'skipped': skipped, 'tokens': work['tokens'],
    })
    write_json(DATA / 'status.json', status)
    if existing:
        print('Run status updated.')
    else:
        print('Published draft with', len(stories), 'stories,', len(events), 'events, and spotlight:', work['spotlight'] or 'none.')


if __name__ == '__main__':
    main()
