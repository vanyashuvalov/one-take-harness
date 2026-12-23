"""Optional audio-only trials. Share the preview directory, never the project index."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from hashlib import file_digest
import json
import os
from pathlib import Path
from secrets import SystemRandom
import shutil
from string import ascii_uppercase
from tempfile import mkdtemp

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from music import SR
from multisample import Bank
from soundbox import SoundBox, active


def _gains(clips, rate, *, lane=False):
    # Match post-insert lanes at the draft's level so a louder patch cannot bury the
    # accompaniment. Full mixes get separate gain-only listening copies with headroom.
    meter = pyln.Meter(rate)
    levels = np.array([meter.integrated_loudness(x) for x in clips])
    if not np.isfinite(levels).all():
        raise ValueError('Choose a longer window with audible material in every option')
    target = levels[0] if lane else min(-18., *(v - 20*np.log10(np.max(abs(x))) - 2
                                               for v, x in zip(levels, clips)))
    return 10 ** ((target - levels) / 20)


def _digest(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def _write(folder, mixes, rate, reel):
    names = list(mixes)
    SystemRandom().shuffle(names)
    names = dict(zip(ascii_uppercase, names))
    clips = [np.asarray(mixes[name], dtype=np.float64) for name in names.values()]
    if any(x.ndim != 2 or x.shape[1] != 2 or len(x) != len(clips[0])
           or len(x) < rate*.4 or not np.isfinite(x).all() for x in clips):
        raise ValueError('Use equal-length finite stereo mixes of at least 400 ms')
    manifest = dict(files={k: k+'.wav' for k in names}, seconds=len(clips[0])/rate,
                    rate=rate, channels=2, audio_only=True)
    with ExitStack() as stack:
        if reel:
            manifest.update(reel='reel.wav', starts_s={})
            stream = stack.enter_context(sf.SoundFile(folder/'reel.wav', 'w', rate, 2, subtype='PCM_24'))
        # Write in public order. Do not copy any tags, source names, gain reports or timestamps.
        for label, audio, gain in zip(names, clips, _gains(clips, rate)):
            sample = audio * gain
            sf.write(folder/manifest['files'][label], sample, rate, subtype='PCM_24')
            if reel:
                if stream.tell():
                    stream.write(np.zeros((rate//4, 2)))
                manifest['starts_s'][label] = stream.tell()/rate
                stream.write(sample)
    (folder/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    return names


def _publish(mixes, box, rate, reel, **private):
    if (not 2 <= len(mixes) <= 26 or not all(isinstance(k, str) and k for k in mixes)
            or not isinstance(rate, int) or not 8000 <= rate <= 384000):
        raise ValueError('Use 2..26 named takes and a sample rate in Hz')
    root = box.root/'.takes'
    root.mkdir(exist_ok=True)
    if root.is_symlink():
        raise ValueError('Use a project-local preview directory')
    folder = Path(mkdtemp(prefix='blind-', dir=root))
    try:
        names = _write(folder, mixes, rate, reel)
        hashes = {p.name: _digest(p) for p in folder.iterdir()}
        with box._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS blind_trials(folder TEXT PRIMARY KEY, data TEXT, choice TEXT)')
            db.execute('INSERT INTO blind_trials VALUES(?,?,NULL)',
                       (folder.name, json.dumps(dict(names=names, hashes=hashes, **private))))
    except Exception:
        shutil.rmtree(folder)
        raise
    box.event('blind.preview', folder=folder.name, count=len(names))
    return Trial(box, folder)


def preview(mixes, *, box=None, rate=SR, reel=False):
    """Shuffle and match stereo arrays of the same phrase at their native rate."""
    return _publish(mixes, box or active() or SoundBox(), rate, reel)


def reopen(folder, *, box=None):
    """Recover a trial in its original project without redrawing the order."""
    box = box or active() or SoundBox()
    path = (box.root / folder).resolve()
    if path.parent != box.root/'.takes' or not path.name.startswith('blind-'):
        raise ValueError('Use the original project trial folder')
    with box._db() as db:
        if (not db.execute("SELECT 1 FROM sqlite_master WHERE name='blind_trials'").fetchone()
                or not db.execute('SELECT 1 FROM blind_trials WHERE folder=?', (path.name,)).fetchone()):
            raise ValueError('No trial in this project')
    return Trial(box, path)


class Trial(dict):
    """JSON exposes only neutral relative paths. The first choice survives process exits."""
    def __init__(self, box, folder):
        self._box, self.folder = box, folder
        base = folder.relative_to(box.root)
        manifest = json.loads((folder/'manifest.json').read_text())
        super().__init__(folder=str(base), manifest=str(base/'manifest.json'),
                         files={k: str(base/v) for k,v in manifest['files'].items()})
        if 'reel' in manifest:
            self['reel'] = str(base/manifest['reel'])

    def choose(self, label):
        if label not in self['files']:
            raise ValueError('Choose one of the displayed labels')
        with self._box._db() as db:
            data, = db.execute('SELECT data FROM blind_trials WHERE folder=?', (self.folder.name,)).fetchone()
            key = json.loads(data)
            if label not in key['names']:
                raise ValueError('Use a label from the original trial')
            if any(_digest(self.folder/f) != digest for f,digest in key['hashes'].items()):
                raise ValueError('The trial audio or manifest changed')
            # Only the first listener choice can unlock this key, even across processes.
            changed = db.execute('UPDATE blind_trials SET choice=? WHERE folder=? AND choice IS NULL',
                                 (label, self.folder.name)).rowcount
            if not changed and db.execute('SELECT choice FROM blind_trials WHERE folder=?',
                                          (self.folder.name,)).fetchone()[0] != label:
                raise ValueError('A different choice was already recorded')
        if changed:
            self._box.event('blind.choice', folder=self.folder.name, label=label)
        return self.reveal()

    def reveal(self):
        with self._box._db() as db:
            data, choice = db.execute('SELECT data,choice FROM blind_trials WHERE folder=?',
                                      (self.folder.name,)).fetchone()
        if choice is None:
            raise ValueError('Choose a label before revealing or keeping a source')
        data = json.loads(data)
        names = data['names']
        return dict(choice=choice, name=names[choice], names=names, part=data.get('part'),
                    recall=data.get('recall', {}), credits=data.get('credits', {}),
                    errors=data.get('errors', {}))

    def keep(self):
        result = self.reveal()
        session = getattr(self, '_session', None)
        if session is None or result['part'] is None:
            raise ValueError('Keep requires the original Session or s.blind_trial(folder)')
        part, name = result['part'], result['name']
        current = session[part].source
        if hasattr(self, '_players'):
            if current is not self._players['current']:
                raise ValueError('The instrument changed since this trial')
            player = self._players[name]
        else:
            refs = result['recall']
            if not refs['current'] or refs['current'] != _ref(session.box, current):
                raise ValueError('Restore the original source or keep in the original process')
            ref = refs[name]
            if not ref:
                raise ValueError('Keep custom players in the original process')
            player = session.box.instrument(ref) if ref.startswith('bank-') else session.box.path(ref)
        return session[part] if name == 'current' else session.swap(part, player)


def _ref(box, source):
    from instruments import remember
    if isinstance(source, Bank):
        return remember(box, source)
    if not callable(source):
        return box.path(source).stem


def session_trial(session, part, options, start, end, errors, reel):
    box = session.box
    begin = 0 if session.master.effects else start
    at = session.song.frames(start)-session.song.frames(begin)
    backing = session.render(end, begin, mute=part, master=False)
    lanes, refs, credits = {}, {}, {}
    for name, source in options.items():
        branch = session.branch()
        branch[part].ranges = ()
        branch[part].set(source=source)
        lanes[name] = branch.render(end, begin, solo=part, master=False)
        refs[name] = _ref(box, source)
        ids = source.ids if isinstance(source, Bank) else [branch[part]._sound_id]
        credits[name] = {uid: box.info(uid)['origins'] for uid in ids if uid}
    gains = _gains([v[at:] for v in lanes.values()], SR, lane=True)
    mixes = {k: session.master.process(backing + lanes[k]*g)[at:] for k,g in zip(lanes, gains)}
    trial = _publish(mixes, box, SR, reel, part=part, recall=refs, credits=credits, errors=errors)
    trial._session, trial._players = session, options
    return trial


def audition(session, part, query, reel, options):
    from instruments import audition as run
    # Intake diagnostics can include source names, provider errors or raw IDs.
    # Keep them off the listening surface. Normal audition behavior is unchanged.
    with open(os.devnull, 'w') as sink, redirect_stderr(sink), redirect_stdout(sink):
        try:
            return run(session, part, query, _blind=True, _reel=reel, **options)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ValueError(f'Blind preview failed ({type(exc).__name__}). Check the phrase, '
                             'sources and availability in a separate author session.') from None
