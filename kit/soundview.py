"""Attach measured sound cards to immutable audio and recall them at audition time."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def card(data):
    """One description across intake, the shortlist and playback. Keep missing values explicit."""
    if not data:
        return {}
    p = data['profile']
    extra = {}
    if data.get('timbre'):
        from timbre import summary
        extra['motion'] = summary(data['timbre'])
    fields = ('silent', 'onset_ms', 'attack_ms', 'tail_ms', 'energy_05_ms', 'energy_95_ms',
              'peak_dbfs', 'rms_dbfs', 'lufs', 'centroid_hz')
    return dict(seconds=data['file_seconds'], rate=data['rate'], channels=data['channels'],
                **{k: p[k] for k in fields},
                band_pct={k: round(100*v, 2) for k,v in p['band_energy'].items()} if not p['silent'] else None,
                stereo=p['stereo'], peaks_hz=data['spectral_peaks_hz'], steady_note=data.get('steady_note'),
                envelope_peak_ms=data['envelope_peak_ms'],
                peaks_first_s=4 if data['prefix_only'] else None, **extra)


def sidecar(box, uid, version, data):
    # Keep the byte identity of licensed files. A rename can share this analysis,
    # while separate origin and licence histories remain in the project database.
    path = box.files/(uid+'.scope.json')
    with NamedTemporaryFile('w', dir=box.files, delete=False) as f:
        draft = Path(f.name)
        try:
            json.dump(dict(id=uid, version=version, card=card(data), analysis=data),
                      f, ensure_ascii=False, allow_nan=False, indent=2)
            f.flush()
            os.replace(draft, path)
        finally:
            draft.unlink(missing_ok=True)


def bind(box, path, items):
    """Bind the exact audition to its inputs without trusting a filename on a later run."""
    from soundbox import _stamp
    if not items:
        return
    with box.operation('scope.bind', ids=[x['id'] for x in items]):
        with box._db() as db:
            db.execute('INSERT OR REPLACE INTO auditions VALUES(?,?)',
                       (_stamp(Path(path)), json.dumps(items, allow_nan=False)))


def linked(box, path):
    from soundbox import _stamp
    with box._db() as db:
        row = db.execute('SELECT items FROM auditions WHERE stamp=?', (_stamp(path),)).fetchone()
    return json.loads(row[0]) if row else []


def show(box, items):
    """Send every candidate in playback order. Three per page is a display size, never a cutoff."""
    from scope import analyze, draw
    from soundbox import VERSION
    pages = []
    for index in range(0, len(items), 3):
        group = items[index:index+3]
        ids = [x['id'] for x in group]
        with box.operation('scope.page', ids=ids) as log:
            cards, rows = [], []
            for item in group:
                uid = item['id']
                record = box.info(uid)
                data = record['analysis']
                if not data:
                    raise ValueError('No profile for '+uid[:12])
                # Truncate only the time plot for long files. The strip and card always
                # describe the complete recording. IDs distinguish even identical names.
                start = item.get('start', 0)
                origin = record['origins'][-1]
                name = origin['credit'].get('title') or Path(origin['name']).name
                name = ' '.join(name.split())[:80]
                end = min(data['profile']['intervals'][-1]['end_s'], start+min(12, item.get('seconds',12)))
                cards.append({**item, 'id':uid[:12], 'name':name, **card(data),
                              'plot_s':[start, end]})
            # A cached page depends on order, view range, labels and analysis version.
            key = sha256(json.dumps([VERSION,group,cards], sort_keys=True).encode()).hexdigest()
            dest = box.clips/('scope-'+key+'.png')
            if not dest.is_file() or dest.is_symlink():
                for uid,entry in zip(ids, cards):
                    start,end = entry['plot_s']
                    row = analyze(box.path(uid), start=start, end=end)
                    label = ' '.join(str(entry.get('label','')).split())
                    if label in ('current', uid[:12], uid, ''):
                        label = entry['name']
                    row[0].update(file=uid[:12]+'  '+label[:23],
                                  profile=box.info(uid)['analysis']['profile'])
                    rows.append(row)
                with NamedTemporaryFile(dir=box.clips, delete=False) as f:
                    draft = Path(f.name)
                    try:
                        draw(rows).save(f, format='PNG')
                        f.flush()
                        os.replace(draft, dest)
                    finally:
                        draft.unlink(missing_ok=True)
            log['page'] = dest.name
            log['motion'] = [entry['id'] for entry in cards if 'motion' in entry]
            pages.append(dict(file=str(dest), page=dest.name, cards=cards))
    return pages


def phrase(box, path):
    """Card and plot of a prepared clip that has no source recordings, such as a synth solo."""
    from incoming import measure
    from scope import analyze, draw
    from soundprofile import enrich
    path = Path(path)
    data = enrich(path, measure(path))
    row = analyze(path, end=min(12, data['file_seconds']))
    row[0].update(file='rendered phrase', profile=data['profile'])
    draft = path.with_suffix('.png')
    draw([row]).save(draft, format='PNG')
    # Content names let the JS helper transfer it like any other page.
    dest = box.clips/('scope-'+sha256(draft.read_bytes()).hexdigest()+'.png')
    os.replace(draft, dest)
    return dict(file=str(dest), page=dest.name, cards=[dict(kind='render', name='rendered phrase', **card(data))])
