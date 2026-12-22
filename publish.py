"""Publish the latest agent draft as static data for the GitHub Pages demo."""
import datetime, hashlib, json, pathlib, sys

ROOT = pathlib.Path(__file__).parent
OUT = ROOT / 'output'
DATA = ROOT / 'docs' / 'data'
STATE = ROOT / 'state'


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


def record_failure():
    status = read_json(DATA / 'status.json', {})
    if not isinstance(status, dict):
        status = {}
    status.update({'last_run': now_iso(), 'status': 'failed'})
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
    if isinstance(last_run, dict) and last_run.get('status') == 'no_new_posts':
        status.update({'last_run': now_iso(), 'status': 'no_new_posts'})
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
            'url': str(s.get('url', '')),
            'source_title': str(s.get('source_title', ''))[:180],
        })
    if not stories:
        raise SystemExit('Draft has no stories')

    urls = sorted(s['url'] for s in stories)
    fingerprint = hashlib.sha1('\n'.join(urls).encode()).hexdigest()[:10]
    subject = str(draft.get('subject', ''))[:180]

    existing = any(
        sorted(str(x.get('url', '')) for x in d.get('stories', [])) == urls
        for d in drafts if isinstance(d, dict)
    )
    if existing:
        print('Same stories are already on the demo site. No new draft added.')
    else:
        entry = {
            'id': 'agent-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S') + '-' + fingerprint,
            'created_at': now_iso(),
            'mode': str(report.get('mode', 'LIVE CLOUD WITH FREE FALLBACK')),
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
    write_json(STATE / 'seen.json', {'updated': now_iso(), 'urls': seen_urls[-500:]})

    status.update({'last_run': now_iso(), 'status': 'success', 'subject': subject, 'stories': len(stories)})
    write_json(DATA / 'status.json', status)
    if existing:
        print('Run status updated.')
    else:
        print('Published draft with', len(stories), 'stories.')


if __name__ == '__main__':
    main()
