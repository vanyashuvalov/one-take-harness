"""Summarize recorded production steps without changing a take's delivery status."""
from collections import Counter
import json
import math
import re


OPERATIONS = dict(find='discovery.find', pick='discovery.pick', pack_search='pack.search',
                  pack_open='pack.open', pack_pick='pack.pick', compare='session.compare',
                  arrangement='session.arrangement', scope='session.scope')


def _ranges(intervals):
    # The same source can be studied repeatedly or in overlapping windows.
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _studies(root, since):
    """Receipts describe prepared passages. Only the host can verify media delivery."""
    folder = root/'.study'
    sources, skipped = {}, 0
    if folder.is_symlink():
        return [], 1
    for path in folder.glob('*/receipt.json'):
        try:
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                continue
            if path.stat().st_mtime < since:
                continue
            receipt = json.loads(path.read_bytes())
            source = receipt['source']
            if not re.fullmatch(r'(?:local|youtube|tiktok):[a-zA-Z0-9_-]{1,128}', source):
                raise ValueError
            start, length = receipt['start'], receipt['seconds']
            if not 0 <= start < 86400 or not 0 < length <= 60.001:
                raise ValueError
            end = round(start+length, 6)
            frames = {f['at'] for f in receipt['frames']}
            if any(not math.isfinite(t) or not start <= t < end for t in frames):
                raise ValueError
            # Older receipts lacked a type field. A missing frame alone cannot rule out a lesson.
            tutorial = receipt.get('tutorial', True if frames else None)
            kind = 'lesson' if tutorial is True else 'recording' if tutorial is False else 'untyped'
            files = set((receipt.get('overview') or {}).get('files', []))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            skipped += 1
            continue
        row = sources.setdefault((source, kind), dict(source=source, kind=kind, ranges=[],
                                                      frames=set(), map=False, stems=False))
        row['ranges'].append([round(start, 6), end])
        row['frames'].update(frames)
        row['map'] |= 'map.png' in files
        row['stems'] |= {'bass.wav', 'drums.wav', 'other.wav', 'vocals.wav'} <= files
    for row in sources.values():
        row['ranges'] = _ranges(row['ranges'])
        row['seconds'] = round(sum(b-a for a, b in row['ranges']), 6)
        row['frames'] = sorted(row['frames'])
    return [sources[key] for key in sorted(sources)], skipped


def record(box, session, take_id, report):
    # Session IDs change on reopen. A managed run spans processes and starts at managed.begin.
    from reference.evidence import window, production_overview
    seq, since, begin = window(box)
    with box._db() as db:
        counts = Counter(dict(db.execute("""SELECT op,COUNT(*) FROM log
                                             WHERE seq>? AND status='ok' GROUP BY op""", (seq,))))
        imported = db.execute("""SELECT COUNT(DISTINCT json_extract(details,'$.id')) FROM log
                                 WHERE seq>? AND status='ok' AND op='pack.pick'""", (seq,)).fetchone()[0]
    sources, skipped = _studies(box.root, since)
    summary = dict(window={'managed.begin':'managed_run','refs.begin':'brief'}.get(begin,'project'),
                   research=production_overview(box), skipped_receipts=skipped,
                   counters='prepared receipts only; use research for verified media')
    for kind in ('recording', 'lesson'):
        group = [row for row in sources if row['kind'] == kind]
        summary[kind+'s'] = len(group)
        summary[kind+'_seconds'] = round(sum(row['seconds'] for row in group), 6)
    summary.update(lesson_frames=sum(len(r['frames']) for r in sources if r['kind'] == 'lesson'),
                   maps=sum(r['map'] for r in sources), stems=sum(r['stems'] for r in sources),
                   pack_imports=imported, exported=True,
                   scope_current=not any(m['fix'].startswith('s.scope(') for m in report['missing']))
    summary.update({name: counts[op] for name, op in OPERATIONS.items()})
    box.event('pipeline.summary', session=session, id=take_id, revision=report['revision'],
              take=report['status'], sources=sources, **summary)
    return summary
