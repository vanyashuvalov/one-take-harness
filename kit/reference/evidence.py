"""Project-local reference evidence. Media claims are separate from render status."""
from collections import Counter, defaultdict
import hashlib
import json
import wave
from pathlib import Path
import re
import secrets
import sqlite3
import sys

KINDS = ('recording', 'lesson')


def _assets(folder, receipt, field):
    assets = []
    start = receipt['start']
    stop = start + receipt['seconds']
    pos = start
    for item in receipt[field]:
        name = item['file']
        file = folder / name
        if (not re.fullmatch(r'a[0-9]+[.]wav' if field=='audio' else r'v[0-9]+[.]jpg', name)
                or file.is_symlink() or not file.is_file()):
            raise ValueError('Missing media')
        with file.open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        if digest != item['sha256']:
            raise ValueError('Changed media')
        # A hash matches bytes, not duration. Verify the actual PCM for every contiguous interval.
        if field=='audio':
            with wave.open(str(file)) as w:
                frames=w.getnframes()
                if (w.getframerate(),w.getnchannels(),w.getsampwidth())!=(24000,1,2) or not 0<frames<=288000:
                    raise ValueError('Unsupported audio segment')
                if len(w.readframes(frames))!=2*frames:
                    raise ValueError('Truncated segment')
            seconds=frames/24000
            if not (abs(pos-item['start'])<.0001 and abs(item['seconds']-seconds)<.0001):
                raise ValueError('Non-contiguous media')
            pos+=seconds
        elif not start<=item['at']<stop:
            raise ValueError('Invalid frame time')
        assets.append(digest)
    if field=='audio' and not abs(stop-pos)<.0001:
        raise ValueError('Partial coverage')
    return assets


def passages(root, since=0):
    """Index verified study outputs only. Metadata, missing files and loose notes never qualify."""
    folder = Path(root)/'.study'
    if folder.is_symlink():
        return
    for path in folder.glob('*/receipt.json'):
        try:
            if path.is_symlink() or path.parent.is_symlink() or path.stat().st_mtime < since:
                continue
            r = json.loads(path.read_bytes())
            if not re.fullmatch(r'(local|youtube|tiktok):[A-Za-z0-9_-]{1,128}', r['source']):
                continue
            analysis = path.with_name('analysis.json')
            if analysis.is_symlink() or not analysis.is_file():
                continue
            raw=analysis.read_bytes()
            pinned=r.get('integrity',{}).get('analysis.json')
            if pinned is not None and pinned!=hashlib.sha256(raw).hexdigest():
                continue
            windows=json.loads(raw)['windows']
            start, seconds = r['start'], r['seconds']
            if not (0 <= start < 86400 and 0 < seconds <= 60.001):
                continue
            end=0
            for row in windows:
                if not (abs(row['start']-end)<.0002 and row['end']>row['start']):
                    raise ValueError('Discontinuous analysis')
                end=row['end']
            if not abs(end-seconds)<.0002:
                continue
            audio = _assets(path.parent, r, 'audio')
            frames = _assets(path.parent, r, 'frames')
            if not audio or type(r.get('tutorial')) is not bool:
                continue
            kind = 'lesson' if r['tutorial'] else 'recording'
            yield dict(folder=path.parent, source=r['source'], kind=kind, start=start, end=round(start+seconds, 6),
                       audio=audio, frames=frames, captions=r.get('integrity',{}).get('captions.json'))
        except (OSError, ValueError, TypeError, KeyError, OverflowError, AttributeError, wave.Error, EOFError):
            continue


def window(box):
    with box._db() as db:
        return db.execute("""SELECT seq,created,op FROM log WHERE op IN ('managed.begin','refs.begin')
                             AND status='ok' ORDER BY seq DESC LIMIT 1""").fetchone() or (0,0,None)


def study_attempt(box, kind):
    # The worker may be interrupted before operation() logs its exit. Record entry separately.
    attempt=secrets.token_hex(8)
    box.event('refs.request',kind=kind,attempt=attempt)
    return box.operation('refs.study',kind=kind,attempt=attempt)


def overview(box, *, received=None):
    """Only an observing host can pass received (input_audio/input_image, sha256) pairs."""
    from pipeline_audit import _ranges
    seq, since, _ = window(box)
    with box._db() as db:
        events = list(db.execute("""SELECT op,status,details FROM log
                              WHERE seq>? AND op LIKE 'refs.%' ORDER BY seq""",(seq,)))
    counts = defaultdict(Counter)
    pending = defaultdict(set)
    for op,status,raw in events:
        data = json.loads(raw)
        c = counts[data.get('kind')]
        if op=='refs.search':
            c['searches'] += 1
            # Local lookups performed while opening candidates are not public research.
            if data.get('local_only') is False and status=='ok':
                c['web_attempts'] += 1
                c['web_candidates'] += data.get('public_matches',0)
            c['matches'] += data.get('matches',0)
            c['search_errors'] += int(status=='error' or data.get('provider_error',False))
            c['empty_searches'] += int(status=='ok' and not data.get('provider_error') and not data.get('matches'))
        elif op=='refs.plots_reviewed' and status=='ok':
            # Graphics cannot count as recordings, audio duration or playback.
            counts['recording']['public_plots_reviewed']=data['plots']
            counts['lesson']['written_reviewed']=data['written']
        elif op=='refs.reviewed' and status=='ok':
            # Only observed author delivery can clear a written lesson. Never add
            # text to video seconds or sum multiple attempts at the same review.
            counts['lesson']['written_reviewed']=data.get('written',0)
        elif op=='refs.text':
            c['texts'] += 1
        elif op=='refs.check':
            c['checks'] += 1
            c['check_errors'] += status == 'error'
            c['automatic_checks'] += int(data.get('automatic',False))
            c['chapters'] += data.get('chapters',0)
        elif op=='refs.request':
            c['study_starts'] += 1
            pending[data.get('kind')].add(data.get('attempt'))
        elif op=='refs.study':
            pending[data.get('kind')].discard(data.get('attempt'))
            if status=='error':
                c['failed_studies'] += 1
    groups = defaultdict(lambda: defaultdict(list))
    seen = set(received or ())
    for p in passages(box.root,since):
        groups[p['kind']][p['source']].append(p)
    result = {}
    for kind in KINDS:
        c = counts[kind]
        sources = groups[kind]
        seconds = 0
        illustrated = 0
        delivered = 0
        lengths=[]
        for clips in sources.values():
            intervals = _ranges([(p['start'],p['end']) for p in clips])
            lengths.append(round(sum(b-a for a,b in intervals),6))
            seconds += lengths[-1]
            illustrated += any(p['frames'] for p in clips)
            # A file read, requested playback or a model assertion is not a host receipt.
            if all((kind!='lesson' or p['frames']) and
                   all(('input_audio',h) in seen for h in p['audio']) and
                   all(('input_image',h) in seen for h in p['frames']) for p in clips):
                delivered += 1
        if pending[kind]:
            c['unconfirmed_studies']=len(pending[kind])
        if sources:
            state = 'delivered' if delivered == len(sources) else 'analyzed'
        elif c['unconfirmed_studies']:
            state = 'started_unconfirmed'
        elif c['failed_studies']:
            state = 'unavailable'
        elif c['public_plots_reviewed']:
            state = 'public_plots_reviewed'
        elif c['written_reviewed']:
            state = 'written_reviewed'
        elif c['texts']:
            state = 'text_only'
        elif c['checks'] or c['matches']:
            state = 'metadata_only'
        elif c['searches']:
            state = 'search_only'
        else:
            state = 'not_attempted'
        result[kind] = dict(status=state, sources=len(sources), seconds=round(seconds,6),
                            with_frames=illustrated, seconds_by_source=lengths, delivered=delivered if received is not None else None,
                            **dict(c))
    return result


def production_overview(box):
    """Display the external review in the author room. Discovery always checks local raw events."""
    seq, _, _ = window(box)
    with box._db() as db:
        row=db.execute("SELECT details FROM log WHERE seq>? AND op='refs.handoff' AND status='ok' "
                       "ORDER BY seq DESC LIMIT 1",(seq,)).fetchone()
    if row:
        receipt=json.loads(row[0])
        report=receipt['coverage']
        for kind in KINDS:
            status='charts_reviewed'
            if kind=='lesson' and report[kind].get('written_reviewed'):
                status='mixed_reviewed' if report[kind]['with_frames'] else 'written_reviewed'
            report[kind].update(status=status,review=receipt['document'],delivered=None)
        return report
    return overview(box)


def describe(report):
    rows=[]
    for kind, r in report.items():
        detail = f"{r['sources']} files, {r['seconds']:g}s"
        if kind=='recording' and r.get('public_plots_reviewed'):
            detail+=f", {r['public_plots_reviewed']} published charts reviewed separately"
        if kind=='lesson':
            detail+=f", {r['with_frames']} with frames"
            if r.get('written_reviewed'):
                detail+=f", {r['written_reviewed']} written tutorials reviewed"
        rows.append(f"{kind}s {r['status']} ({detail})")
    return ' | '.join(rows)


def remind(box):
    """Show one early checkpoint across Python processes. Nothing here starts a network request."""
    if box is None:
        return
    try:
        seq, _, _ = window(box)
        with box._db() as db:
            # Reserve once per project or explicit new run, even for simultaneous discovery calls.
            inserted = db.execute("""INSERT INTO log
                SELECT NULL, (julianday('now')-2440587.5)*86400,'refs','1','refs.checkpoint','ok',NULL,'{}'
                WHERE NOT EXISTS(SELECT 1 FROM log WHERE seq>? AND op='refs.checkpoint')""",(seq,))
            if not inserted.rowcount:
                return
        report = production_overview(box)
        hint = ''
        with box._db() as db:
            start=db.execute("SELECT details FROM log WHERE seq=? AND op='refs.begin'",(seq,)).fetchone()
        short = start and json.loads(start[0]).get('short')
        recordings=report['recording']['seconds_by_source']
        lessons=report['lesson']['seconds_by_source']
        # Allow a compressed video's partial audio frame in the reminder only. Preserve measured seconds.
        videos=min(sum(t>=59.95 for t in lessons),report['lesson']['with_frames'])
        gap = (not any(t>=29.95 for t in recordings) if short else
               sum(t>=59.95 for t in recordings)<3 or videos+report['lesson'].get('written_reviewed',0)<2)
        if gap:
            hint = (' Direct coverage may be partial. Check another permitted source or a full shorter work '
                    'before settling on the music. Report any gaps.')
        box.event('refs.coverage', coverage=report)
        print('[Reference Box] '+describe(report)+hint, file=sys.stderr)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        # Corrupt or absent evidence must not break an edit or sound search.
        print('[Reference Box] Evidence unavailable:',type(exc).__name__,file=sys.stderr)
