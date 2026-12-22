"""Publish the latest agent draft as static data for the GitHub Pages demo."""
import datetime, hashlib, json, pathlib, sys

ROOT = pathlib.Path(__file__).parent
OUT = ROOT / 'output'
DATA = ROOT / 'docs' / 'data'
STATE = ROOT / 'state'
HISTORY_LIMIT = 12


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
    for s in draft.get('stories', []):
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
    if not stories:
        raise SystemExit('Draft has no stories')

    urls = sorted(s['url'] for s in stories)
    fingerprint = hashlib.sha1('\n'.join(urls).encode()).hexdigest()[:10]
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

    work = {
        'checked': checked,
        'skipped': skipped,
        'unseen': unseen,
        'stories': len(stories),
        'tool_calls': tool_calls,
        'model_calls': route['calls'] if route else None,
        'tokens': route['tokens'] if route else None,
        'fallback_used': route['fallback'] if route else None,
        'chosen': [{'title': s['source_title'] or s['heading'], 'url': s['url']} for s in stories],
    }

    existing = any(
        sorted(str(x.get('url', '')) for x in d.get('stories', [])) == urls
        for d in drafts if isinstance(d, dict)
    )
    draft_id = ''
    if existing:
        print('Same stories are already on the demo site. No new draft added.')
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
        }
        drafts.insert(0, entry)
        write_json(DATA / 'drafts.json', {'drafts': drafts[:50]})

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
        'mode': mode, 'model': label, 'draft_id': draft_id,
        'checked': checked, 'skipped': skipped, 'tokens': work['tokens'],
    })
    write_json(DATA / 'status.json', status)
    if existing:
        print('Run status updated.')
    else:
        print('Published draft with', len(stories), 'stories.')


if __name__ == '__main__':
    main()
