"""Local receipts for a managed original. The host repeats the checks after exit."""
from pathlib import Path
from hashlib import sha256, file_digest
import json
import re

from soundbox import SoundBox
from versions import Versions


def _folder(root, token):
    if not re.fullmatch('[a-f0-9]{32}', token):
        raise ValueError('Invalid run ID')
    path = Path(root)/'.takes'/'runs'/token
    if path.resolve() != path.absolute():
        raise ValueError('Run storage must be local')
    return path


def begin(root):
    from uuid import uuid4
    token = uuid4().hex
    path = _folder(root, token)
    path.mkdir(mode=0o700, parents=True)
    SoundBox(root).event('managed.begin', token=token)
    return token


def _sources(works, lessons):
    # These are reported observations. A URL cannot prove that anyone listened.
    for group, count in ((works, 3), (lessons, 2)):
        if not isinstance(group, dict) or len(group) < count or any(
                not isinstance(x, str) or not x.strip() for pair in group.items() for x in pair):
            raise ValueError('Provide three works and two lessons with intervals and observations')
    keys = [k.strip().casefold() for group in (works, lessons) for k in group]
    if len(set(keys)) != len(keys):
        raise ValueError('Use distinct source IDs')


def research(token, works, lessons):
    _sources(works, lessons)
    raw = json.dumps(dict(works=works, lessons=lessons)).encode()
    with (_folder('.', token)/'research.json').open('xb') as out:
        out.write(raw)
    SoundBox().event('managed.research', token=token, digest=sha256(raw).hexdigest())


def check(root, token, version):
    folder = _folder(root, token)
    raw = (folder/'research.json').read_bytes()
    _sources(**json.loads(raw))
    history = Versions(root)
    record = history.info(version)
    take = record['take']
    digest = record['files'][take]
    if not any(name.endswith('.py') or name=='song.json' for name in record['files']):
        raise ValueError('Save song.json or the Python score with the take')
    # Check both the stored snapshot and the file the listener will open.
    for name, expected in record['files'].items():
        if not re.fullmatch('[a-f0-9]{64}', expected):
            raise ValueError('Invalid file digest')
        with (history.store/'objects'/expected).open('rb') as src:
            if file_digest(src, 'sha256').hexdigest() != expected:
                raise ValueError('Damaged version object')
    path = Path(root)/take
    if not path.resolve().is_relative_to(Path(root).resolve()) or path.is_symlink():
        raise ValueError('Expected a local take')
    with path.open('rb') as src:
        if file_digest(src, 'sha256').hexdigest() != digest:
            raise ValueError('Export changed since version save')

    box = SoundBox(root)
    with box._db() as db:
        start = db.execute("SELECT MAX(seq) FROM log WHERE op='managed.begin' AND json_extract(details,'$.token')=?", (token,)).fetchone()[0]
        if start is None:
            raise ValueError('Unknown run')
        events = [(op, json.loads(data)) for op,data in db.execute(
            "SELECT op,details FROM log WHERE seq>? AND status='ok' ORDER BY seq", (start,))]
    ready = False
    opened, cards, scopes = set(), set(), {}
    candidate = None
    reason = 'Missing Session export for this version'
    for index,(op, data) in enumerate(events):
        sid = data.get('session')
        if op == 'managed.research' and data.get('token') == token:
            ready = data['digest'] == sha256(raw).hexdigest()
        if not ready:
            continue
        if op == 'scope.page':
            cards.update(data['ids'])
        if op == 'session.open':
            opened.add(sid)
        if sid not in opened:
            continue
        if op == 'session.scope' and data.get('pages'):
            scopes[sid] = data.get('inspected')
        if op == 'take.saved' and data.get('id') == digest:
            assigned = data.get('assigned')
            if not assigned or scopes.get(sid) != assigned:
                reason = 'Run s.scope(*s.strips) on this rack before s.export'
                continue
            if not cards or any(uid and uid not in cards for uid in assigned.values()):
                reason = 'Inspect Sound Box cards for the selected sources before export'
                continue
            candidate = sid, len(assigned), index
        # A lower-level deliver() also logs take.saved. Require the Session boundary.
        if (op == 'session.export' and candidate and sid == candidate[0]
                and data.get('output') == path.name):
            # Report independent technical evidence even when all written observations are present.
            # Use the event tied to this file rather than studies added after export.
            coverage = next((v.get('research') for name,v in events[candidate[2]+1:index]
                             if name=='pipeline.summary' and v.get('id')==digest and v.get('session')==sid), None)
            return dict(take=take, version=version, sha256=digest, scope_parts=candidate[1],
                        research=coverage, observations='self_reported')
    raise ValueError(reason if ready else 'Missing or changed research record')


def submit(token, version):
    result = check('.', token, version)
    with (_folder('.', token)/'submission.json').open('x') as out:
        json.dump(result, out)
    return result
