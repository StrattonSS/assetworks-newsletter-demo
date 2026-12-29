"""Live progress for one newsletter agent run. Standard library only.

The agent writes output/progress.json as it works. The local server serves it
and the desk page polls it to show the agent's steps.
"""
import datetime, json, pathlib, threading

# ===== Shared progress file =====

ROOT = pathlib.Path(__file__).parent
PATH = ROOT / 'output' / 'progress.json'
LOCK = threading.Lock()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def read():
    try:
        doc = json.loads(PATH.read_text(encoding='utf8'))
        if isinstance(doc, dict):
            return doc
    except (OSError, ValueError):
        pass
    return {}


def _write(doc):
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix('.tmp')
        tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
        tmp.replace(PATH)
    except OSError:
        pass


def is_running():
    return bool(read().get('running'))


def start(stage='Starting the agent'):
    """Start a new progress record. Returns the record."""
    now = _now()
    doc = {
        'running': True,
        'started_at': now,
        'updated_at': now,
        'stage': stage,
        'detail': '',
        'steps': [{'label': stage, 'status': 'running', 'detail': '', 'at': now}],
        'error': '',
    }
    _write(doc)
    return doc


# ===== Run lifecycle =====


def step(label, status='running', detail=''):
    """Add or update a step. A new running step closes the previous running step."""
    with LOCK:
        doc = read()
        if not doc:
            doc = {'running': True, 'started_at': _now(), 'steps': []}
        steps = doc.get('steps') if isinstance(doc.get('steps'), list) else []
        if status == 'running':
            for item in steps:
                if isinstance(item, dict) and item.get('status') == 'running' and item.get('label') != label:
                    item['status'] = 'done'
        existing = None
        for item in steps:
            if isinstance(item, dict) and item.get('label') == label:
                existing = item
                break
        if existing is None:
            existing = {'label': label}
            steps.append(existing)
        now = _now()
        existing['status'] = status
        existing['detail'] = str(detail or '')[:240]
        existing['at'] = now
        doc['steps'] = steps
        doc['stage'] = label
        doc['detail'] = str(detail or '')[:240]
        doc['updated_at'] = now
        if status == 'running':
            doc['running'] = True
        if status == 'failed':
            doc['running'] = False
            doc['error'] = str(detail or '')[:400]
        _write(doc)


def finish(stage='Run complete', detail=''):
    """Close the run. Open steps become done."""
    with LOCK:
        doc = read()
        if not doc:
            doc = {'started_at': _now(), 'steps': []}
        steps = doc.get('steps') if isinstance(doc.get('steps'), list) else []
        for item in steps:
            if isinstance(item, dict) and item.get('status') in ('running', 'queued'):
                item['status'] = 'done'
        now = _now()
        doc['steps'] = steps
        doc['running'] = False
        doc['stage'] = stage
        doc['detail'] = str(detail or '')[:240]
        doc['updated_at'] = now
        doc['error'] = ''
        _write(doc)


def fail(error):
    """Close the run with an error. Open steps become failed."""
    with LOCK:
        doc = read()
        if not doc:
            doc = {'started_at': _now(), 'steps': []}
        steps = doc.get('steps') if isinstance(doc.get('steps'), list) else []
        for item in steps:
            if isinstance(item, dict) and item.get('status') in ('running', 'queued'):
                item['status'] = 'failed'
        doc['steps'] = steps
        doc['running'] = False
        doc['stage'] = 'Agent run failed'
        doc['detail'] = ''
        doc['error'] = str(error or 'The agent run failed.')[:400]
        doc['updated_at'] = _now()
        _write(doc)
