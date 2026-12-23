"""Publish the latest agent draft as static data for the GitHub Pages demo."""
import datetime, hashlib, json, pathlib, sys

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
        names = {'groq': 'Groq', 'openrouter': 'OpenRouter'}
        return names.get(route['provider'], route['provider']) + ': ' + route['model']
    model = report.get('model') if isinstance(report, dict) else None
    return str(model) if model else ''


def record_failure():
    status = read_json(DATA / 'status.json', {})
    if not isinstance(status, dict):
        status = {}
    run_at = now_iso()
    status.update({'last_run': run_at, 'status': 'failed', 'subject': '', 'stories': 0, 'mode': '', 'model': '', 'draft_id': ''})
    add_history(status, {'run_at': run_at, 'status': 'failed', 'subject': '', 'stories': 0, 'mode': '', 'model': ''})
    write_json(DATA / 'status.json', status)
    print('Recorded failed agent run.')


def main():
    if '--failed' in sys.argv:
        record_failure()
        return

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
    checked = as_int(last_run.get('candidates_checked'))
    skipped = as_int(last_run.get('skipped_seen'))
    unseen = as_int(last_run.get('unseen'))

    if last_run.get('status') == 'no_new_posts':
        status.update({
            'last_run': run_at,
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
            'run_at': run_at, 'status': 'no_new_posts', 'subject': '', 'stories': 0,
            'mode': '', 'model': '', 'checked': checked, 'skipped': skipped,
        })
        write_json(DATA / 'status.json', status)
        print('No new posts. No draft added.')
        return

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

    spot_url = spotlight['url'] if spotlight else ''
    existing = any(
        sorted(str(x.get('url', '')) for x in d.get('stories', [])) == urls
        and str((d.get('spotlight') or {}).get('url', '')) == spot_url
        for d in drafts if isinstance(d, dict)
    )
    draft_id = ''
    if existing:
        print('Same stories and product spotlight are already on the demo site. No new draft added.')
    else:
        draft_id = 'agent-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S') + '-' + fingerprint
        entry = {
            'id': draft_id,
            'created_at': run_at,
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
        'status': 'success',
        'subject': subject,
        'stories': len(stories),
        'mode': mode,
        'model': label,
        'draft_id': draft_id,
        'work': work,
    })
    add_history(status, {
        'run_at': run_at, 'status': 'success', 'subject': subject, 'stories': len(stories),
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
