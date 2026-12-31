"""Play a Desk score through Rack, compare one lane in context and verify an export."""
from bisect import bisect_right
from collections import Counter
from copy import copy
from dataclasses import replace
from functools import wraps
from pathlib import Path
import os
import subprocess
import time
from tempfile import TemporaryDirectory, mkdtemp

import numpy as np
from pyloudnorm import Meter
import soundfile as sf

from music import accepts, load, stereo
from desk import Song, Clip, SR, voice, chain, fork, sounds
from rack import Rack, Range, Strip, _label
from automation import Duck
from playing import hosted
from multisample import Bank
from instruments import phrase_keys, sample_items
from studio import audition
from pattern import Pattern, PatternEditor
from arranger import Arranger
from phrase_tools import usage
import hints
from loops import Loop, loop
from score import chord, ownership
from structure import Structure
from soundbox import SoundBox, active
from incoming import silent
from project import Project, fingerprint, say, state


def _track(method):
    """Capture tool boundaries without serializing notes, DSP callbacks or private text."""
    @wraps(method)
    def call(self, *args, **kwargs):
        box = self._box
        if box is None:
            return method(self, *args, **kwargs)
        details = {k: kwargs[k] for k in ('bar', 'bars', 'match') if k in kwargs}
        with box.operation('session.'+method.__name__, session=self._session, **details) as log:
            result = method(self, *args, **kwargs)
            if isinstance(result, dict):
                for key in ('file', 'path', 'mix'):
                    if key in result:
                        log['output'] = Path(result[key]).name
                if 'plots' in result and 'stems' in result:
                    # A subset or a different rack cannot attest to the exported take.
                    log.update(stems=len(result['stems']), pages=len(result['plots']),
                               inspected=self._assigned(result['stems']))
            return result
    return call


def _audio(x):
    if not len(x) or not np.isfinite(x).all() or not np.any(x):
        raise ValueError('Empty, silent or non-finite render. Check the range, sources and mutes.')
    return x


def deliver(path, audio, *, box=None, session=None, assigned=None):
    """Write once. Verify the actual encoded file before publishing a new name."""
    # Authors can master a Session render in free Python. Record the actual published file
    # on that path too, without implying that an external effect chain was observed.
    box = active() if box is None else box
    if box is None:
        return _write_take(path, audio)
    with box.operation('deliver', session=session, format=Path(path).suffix.lower()):
        report = _write_take(path, audio)
        try:
            take = box.add(path, action='export')
            box.event('take.saved', session=session, id=take.stem, assigned=assigned)
        except Exception as exc:
            # Delivery is already committed. Never tell a producer to overwrite a good take.
            report['index_warning'] = type(exc).__name__
            box.event('take.saved', 'index_error', session=session, error=type(exc).__name__)
        return report


# Credit the production tool without claiming authorship or changing artist/title.
_SOFTWARE = 'One Take Harness'


class Report(dict):
    """All facts of an export. Printed, it shows only what the producer acts on."""
    def __str__(self):
        g = self.get
        lines = [f"{g('path')} | {g('status')} | {int(g('seconds', 0))//60}:{int(g('seconds', 0))%60:02d} | {g('lufs')} LUFS | peak {g('peak_dbfs')} dBFS | "
                 f"revision {g('revision')}"]
        lines += [f"missing: {m['what']} -> {m['fix']}" for m in g('missing') or ()]
        lines += [f'note: {n}' for n in g('notes') or ()]
        lines += [f'issue: {i}' for i in g('first_issues') or ()]
        lines += [str(self[k]) for k in ('scope', 'next') if g(k)]
        return '\n'.join(lines)


def _free(path):
    path = Path(path)
    if path.exists():
        n = 2
        while (other := path.with_name(f'{path.stem}-{n}{path.suffix}')).exists():
            n += 1
        raise FileExistsError(f'{path} already exists and takes are never overwritten. Use {str(other)!r}')


def _write_take(path, audio):
    path = Path(path)
    fmt = path.suffix.lower()
    if fmt not in ('.wav','.mp3'):
        raise ValueError('Use a .wav or .mp3 destination')
    _free(path)
    x = _audio(np.asarray(audio,dtype=np.float32))
    if x.ndim!=2 or x.shape[1]!=2:
        raise ValueError('Expected a stereo array at 44100 Hz')
    path.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        draft = Path(tmp)/('take'+fmt)
        if fmt=='.wav':
            with sf.SoundFile(draft,'w',SR,2,subtype='FLOAT') as out:
                out.software = _SOFTWARE
                out.write(x)
        else:
            subprocess.run(['ffmpeg','-v','error','-f','f32le','-ar',str(SR),'-ac','2','-i','pipe:0',
                            '-map_metadata','-1','-metadata',f'encoded_by={_SOFTWARE}',
                            '-codec:a','libmp3lame','-b:a','320k',str(draft)],
                           input=x.astype('<f4',copy=False).tobytes(),check=True)
        decoded,rate = sf.read(draft,dtype='float32',always_2d=True)
        if rate!=SR or decoded.shape[1]!=2 or abs(len(decoded)-len(x))>SR*.05:
            raise ValueError('Decoded length, rate or channel count changed unexpectedly')
        _audio(decoded)
        # Same filesystem, atomic no-clobber link. Neither previews nor delivery change gain.
        os.link(draft,path)
    peak = float(np.max(abs(decoded)))
    loud = float(Meter(SR).integrated_loudness(decoded)) if len(decoded) > .4*SR else -np.inf
    return Report(path=str(path), seconds=round(len(decoded)/SR,3), peak_dbfs=round(20*np.log10(peak),2),
                lufs=round(loud,1) if np.isfinite(loud) else None,
                over_full_scale=peak>1, rms_lr=np.sqrt(np.mean(decoded**2,axis=0)).round(5).tolist(),
                last_50ms_peak=float(np.max(abs(decoded[-SR//20:]))))


class Bar(Arranger):
    """Bar-local beats, with live rack sources and optional local harmony."""
    def __init__(self, session, index, key):
        self.session = session
        self.index = index
        self.at = session.song.bar(index)
        self.key = key

    def __repr__(self):
        return f'Bar({self.index:g}), from beat {self.at:g} of the song'

    def note(self, part, beat, value, duration, gain=1., pan=0., *, octave=4, transpose=0):
        return self.phrase(part, [(beat, value, duration)], gain=gain, pan=pan,
                           octave=octave, transpose=transpose)

    def phrase(self, part, notes, **options):
        source = self.session[part].source
        if not callable(source):
            raise ValueError(f'{part} is a sample. Use hit or hits.')
        if 'bars' in options:
            raise ValueError('phrase writes its rows once. Then repeat them: '
                             f's.copy({self.index:g}, bars=1, to={self.index+1:g}, repeats=3, parts=[{part!r}])')
        self.session._hold(part, 'notes')
        song = self.session.song
        count = len(song.events)
        song.phrase(part, source, notes, at=self.at, key=self.key, **options)
        try:
            self.session._fits(song.events[count:])
            self.session._fresh(song.events[count:], song.events[:count])
        except ValueError:
            del song.events[count:]
            raise
        return self

    def automate(self, part, control, points):
        """Strip.automate with beats counted from this bar."""
        self.session[part].automate(control, None if points is None else [(self.at+b,v) for b,v in points])
        return self

    def hit(self, part, beat, gain=1., rate=1., pan=0., **options):
        return self.hits(part, [beat], gain=gain, rate=rate, pan=pan, **options)

    def hits(self, part, beats, **options):
        source = self.session[part].source
        if isinstance(source, Loop):
            raise ValueError(f'{part} is a loop, its rows also say where in it to start: '
                             f's.bar({self.index:g}).phrase({part!r}, [(beat, beat inside the loop, length)])')
        if callable(source):
            raise ValueError(f'{part} is pitched. Use note or phrase.')
        self.session._hold(part, 'notes')
        beats = [beats] if isinstance(beats, (int, float)) else list(beats)
        if isinstance(options.get('gain'), (list, tuple)):
            raise hints.rows(beats, options['gain'])
        song = self.session.song
        count = len(song.events)
        try:
            # A plain beat, or a row of (beat, gain[, rate[, pan]]) for accents.
            for beat in beats:
                beat, *own = beat if isinstance(beat, (list, tuple)) else [beat]
                song.hits(part, source, [beat], at=self.at, **{**options, **dict(zip(('gain', 'rate', 'pan'), own))})
            self.session._fresh(song.events[count:], song.events[:count])
        except Exception:
            del song.events[count:]
            raise
        return self


_VALID_STUDY_MODES = frozenset({'agent', 'fallback_skip', 'prepare', 'auto'})


def has_valid_study(root):
    """Return True when .study/reference_ready.json reflects a real study report."""
    import json
    ready_file = Path(root) / '.study' / 'reference_ready.json'
    if not ready_file.is_file():
        return False
    try:
        meta = json.loads(ready_file.read_text())
        mode = meta.get('selection_mode')
        if mode is not None and mode not in _VALID_STUDY_MODES:
            return False
        selected = meta.get('selected_ids') or []
        if any('.soundbox/audio' in str(item).replace('\\', '/') for item in selected):
            return False
        report_rel = meta.get('report') or ''
        if not report_rel:
            return False
        report_path = (Path(root) / report_rel) if not Path(report_rel).is_absolute() else Path(report_rel)
        total = int(meta.get('recordings_analyzed', 0)) + int(meta.get('lessons_analyzed', 0))
        return total > 0 and report_path.is_file()
    except (OSError, ValueError, TypeError):
        return False


def _require_reference_ready(box):
    """Block creating a brand-new Session until prep.py scan/study has completed."""
    root = box.root if box is not None else Path.cwd()
    if (root / 'song.json').is_file():
        return
    if has_valid_study(root):
        return
    raise RuntimeError(
        'Reference study is required before creating a new Session. Name the style with the tool references '
        'or run in the song folder: <harness>/.venv/bin/python <harness>/kit/prep.py references "<style>"')


class Session(Project, Structure, PatternEditor, Rack):
    def __init__(self,bpm,*,key=None,beats_per_bar=4,box=None,_opening=False):
        from uuid import uuid4
        super().__init__(Song(bpm,key=key,beats_per_bar=beats_per_bar))
        self._session = uuid4().hex
        self._swaps = {}
        self._start_project()
        self._box = active() if box is None else box
        if not _opening:
            _require_reference_ready(self._box)
        if self._box is not None:
            self._box.event('session.open', session=self._session)
            self._box.start()

    @property
    def box(self):
        if self._box is None:
            self._box = SoundBox()
            self._box.event("session.open", session=self._session)
            for strip in self.strips.values():
                strip._box = self._box
                patch = getattr(strip, '_patch', None)
                strip.set(source=strip.source)
                if patch is not None:
                    strip._patch = patch
        return self._box

    def _ids(self, names):
        return {name: getattr(self[name], '_sound_id', None) for name in names if name in self.strips}

    def _assigned(self, names):
        """Every sound a part uses, including those limited to some bars."""
        out = self._ids(names)
        for name in list(out):
            for r in self[name].ranges:
                if r.strip:
                    out[f'{name} @{r.start:g}'] = getattr(r.strip, '_sound_id', None)
        return out

    def _fits(self, events):
        """Check new notes against a sound limited to their bars. The strip's own sound is checked elsewhere."""
        for e in events:
            strip = self.strips.get(e.part)
            if strip and strip.ranges and e.key is not None:
                accepts(strip.player(e).source, e.part, e.beat, e.key, e.gain)

    def _fresh(self, new, old):
        """The same note twice only gets louder. It is nearly always a line that ran twice."""
        seen = {(e.part, round(e.beat, 6), e.key) for e in old}
        for e in new:
            mark = e.part, round(e.beat, 6), e.key
            if mark in seen:
                bar, beat = divmod(mark[1], self.song.beats_per_bar)
                raise ValueError(f'{e.part} already plays {"this hit" if e.key is None else f"note {e.key:g}"} at beat {beat:g} '
                                 f'of bar {bar:g}. Writing it twice only makes it louder. To rewrite the bar call '
                                 f's.bar({bar:g}).remove({e.part!r}) first, or place a pattern with replace=True')
            seen.add(mark)

    def __repr__(self):
        return (f"Session({self.bpm:g} BPM, {self.key or 'no key'}, {self.bars} bars, parts: "
                f"{', '.join(self.strips) or 'none'}). print(s) shows the song")

    @_track
    def add(self, name, source, **settings):
        if not self.strips and self._box is not None:
            self._box.reference_checkpoint()
        strip = super().add(name, source, **settings)
        self._tell(strip)
        return strip

    def _tell(self, strip):
        """What to know before writing for this sound: how a loop is cut, what one key plays."""
        if isinstance(strip.source, Loop):
            say(f'{strip.name}: {strip.source.describe(self.bpm)}')
        elif getattr(strip.source, 'row', {}).get('category') == 'Chords':
            say(f'{strip.name}: one key of this preset already plays a whole chord. Write single notes, chord() would stack chords')

    @_track
    def layer(self, part, name, source, *, gain=1., pan=0., bar=0, bars=None,
              transpose=0, align=None):
        """Copy attacks to a new strip. Later edits to either lane stay independent."""
        original = self[part]
        if name in self.strips or any(e.part == name for e in self.song.events):
            raise ValueError(f'{name} already has a strip or score events')
        if not np.isfinite([gain, transpose, bar]).all() or gain <= 0 or bar < 0:
            raise ValueError('Use positive gain, finite transpose and a nonnegative bar')
        if bars is not None and (not np.isfinite(bars) or bars <= 0):
            raise ValueError('Use a positive bar count')
        # Include pickups before beat zero when copying the whole performance.
        start = -np.inf if bar == 0 and bars is None else self.song.bar(bar)
        end = np.inf if bars is None else self.song.bar(bar+bars)
        events = [e for e in self.song.events if e.part == part and start <= ownership(e) < end]
        if not events:
            raise ValueError(f'No attacks from {part} in this range')
        pitched = callable(source)
        if pitched != callable(original.source) or any((e.key is not None) != pitched for e in events):
            raise ValueError('Layer notes with a player and hits with a sample')
        if transpose and not pitched:
            raise ValueError('Transpose applies to pitched parts only')
        # Recompute alignment on the new sample. Keep mix controls and inserts separate.
        strip = self.add(name, source, gain_db=20*np.log10(gain), pan=pan,
                         align=original.align if align is None else align)
        self.song.events.extend(replace(e, part=name, source=strip.source,
                                        key=e.key+transpose if pitched else None) for e in events)
        return strip

    @_track
    def arrangement(self, bar=0, bars=8):
        """Per-bar attacks, held events, common sources and doubled lines without rendering."""
        start, end = self._span(bar, bars)
        edges = [self.song.bar(i) for i in range(bar, bar+bars+1)]
        lanes = {name: {} for name in self.strips}
        # Use actual bar boundaries for pickups and non-integer meters. A gate
        # ending exactly on a boundary does not occupy the following bar.
        for e in self.song.events:
            if e.part in self.removed or e.beat >= end:
                continue
            lane = lanes.setdefault(e.part, {})
            i = bisect_right(edges, e.beat)-1
            if i >= 0:
                lane.setdefault(i, []).append(e)
            if e.duration is not None and e.beat+e.duration > start:
                for j in range(i+1, bars):
                    if edges[j] >= e.beat+e.duration:
                        break
                    lane.setdefault(j, [])

        lines = [f'bars {bar}..{bar+bars-1} | starts (- held) | source']
        sources, patterns = {}, {}
        for name, lane in lanes.items():
            strip = self.strips.get(name)
            label = 'score only'
            if strip:
                source = strip.source
                uid = getattr(strip, '_sound_id', None)
                path = getattr(source, 'sample_path', source)
                if uid:
                    key, label = uid, _label(strip)
                elif isinstance(source, Bank):
                    key = tuple(source.ids)
                    label = f'{source.title} ({len(source.roots)} roots)'
                elif isinstance(path, (str, Path)):
                    key, label = Path(path).absolute(), Path(path).name
                else:
                    key, label = id(source), _label(strip)
                sources.setdefault(key, []).append(name)
                for r in strip.ranges:
                    unit = self.song.beats_per_bar
                    label += f' | {r.bars(unit)}: {_label(r.strip or strip)}'
                if strip.mute:
                    label += ' (mute)'
            cells = ['.']*bars
            for i, events in lane.items():
                cells[i] = str(len(events)) if events else '-'
                if not events or (strip and strip.mute):
                    continue
                # Match score attacks and interval shape up to a constant transposition.
                # Gain, gate and patch may differ even on an intentional double.
                base = min((e.key for e in events if e.key is not None), default=0)
                shape = tuple(sorted((e.beat, e.key is not None, (e.key or 0)-base) for e in events))
                patterns.setdefault((i, shape), []).append((name, base))
            lines.append(f"{name} | {' '.join(cells)} | {label}")
        for names in sources.values():
            if len(names) > 1:
                lines.append('shared source | '+', '.join(names))
        matches = {}
        for (i, _), group in patterns.items():
            if len(group) > 1:
                names = tuple(n if p == group[0][1] else f'{n} ({p-group[0][1]:+g})' for n,p in group)
                matches.setdefault(names, []).append(bar+i)
        for names, indices in matches.items():
            lines.append('same attacks '+','.join(map(str, sorted(indices)))+' | '+', '.join(names))
        return '\n'.join(lines)

    @_track
    def remove(self, name):
        for group in self[name]._kept:
            self._hold(name, group)
        strip = super().remove(name)
        self._swaps.pop(name, None)
        return strip

    def _cover(self, names, *, retry=False):
        from instruments import cover
        for name in sorted(names):
            strip = self[name]
            # More recordings of the same instrument are not a new sound.
            held, strip._kept = strip._kept, frozenset()
            try:
                self._cover_strip(name, strip, cover, retry)
            finally:
                strip._kept = held

    def _cover_strip(self, name, strip, cover, retry):
        for r in strip.ranges:
            if r.strip and strip.follow and isinstance(r.strip.source,Bank):
                keys = [e.key for e in self.song.events if e.part==name and strip.range(e) is r]
                source = cover(self._box or r.strip.source._box,r.strip.source,keys,retry=retry)
                if source is not r.strip.source:
                    self._grown = {*self._grown, name}
                    r.strip.set(source=source)
        if not strip.follow or not isinstance(strip.source,Bank):
            return
        current = strip.source
        keys = phrase_keys(self,name,-np.inf,np.inf)
        if not getattr(current,'follow_score',False):
            return
        source = cover(self._box or current._box,current,keys,retry=retry)
        if source is not current:
            patch = getattr(strip,'_patch',None)
            self._grown = {*self._grown, name}
            strip.set(source=source)
            if patch is not None:
                strip._patch = patch
            history = self._swaps.get(name)
            if history and history[-1][1] is current:
                history[-1] = history[-1][0],source

    @_track
    def coverage(self, part, *, retry=False):
        from instruments import coverage
        self._cover([part],retry=retry)
        return coverage(self,part)

    def render(self, end=None, start=0, *, solo=(), mute=(), master=True, final=False, _stems=None):
        """The mix as an array. Positions are beats, the whole song by default."""
        end = self.bars*self.song.beats_per_bar if end is None else end
        flags = dict(master=master, final=final, _stems=_stems)
        self._settle()
        if not 0<=start<end:
            raise ValueError('Expected a positive beat range')
        solo = (solo,) if isinstance(solo, str) else tuple(solo)
        mute = (mute,) if isinstance(mute, str) else tuple(mute)
        names = {e.part for e in self.song.events if e.beat < end and e.part in self.strips}
        names.difference_update(mute)
        if solo:
            names.intersection_update(solo)
        self._cover(n for n in names if not self[n].mute)
        if self._box is None:
            return super().render(end, start, solo=solo, mute=mute, **flags)
        ids = self._ids(sorted(n for n in names if not self[n].mute))
        # Effects can carry notes from earlier bars. Record the routed performance up to
        # the endpoint separately from individual samples visibly attached to an audition.
        banks = {}
        for name in ids:
            source = self[name].source
            if isinstance(source, Bank):
                keys = phrase_keys(self,name,-np.inf,end)
                banks[name] = dict(ref=source.ref, ids=list(dict.fromkeys(source.at(k).stem for k in keys)),
                                   events=len(keys), provider=getattr(source,'provider_id',None))
            elif callable(getattr(source,'render_lane',None)) and hasattr(source,'identity'):
                banks[name]=source.identity()
        with self._box.operation('render', session=self._session, start=start, end=end,
                                 routed=ids, banks=banks, master=master, final=final) as log:
            hits = self._dry.hits
            sample_hits = self._dry.sample_hits
            result = super().render(end, start, solo=solo, mute=mute, **flags)
            # Measure surviving events through the render endpoint, including insert history.
            origins = Counter((e.part, getattr(e, 'from_pattern', False)) for e in self.song.events
                              if e.part in ids and e.beat < end)
            log.update(phrases=usage(self.song.events, ids, end),
                       event_paths={n: dict(pattern=origins[n, True], other=origins[n, False]) for n in ids})
            log.update(cache_hits=self._dry.hits-hits,
                       sample_hits=self._dry.sample_hits-sample_hits,
                       inserts=len(self.master.effects) if master else 0,
                       fade_s=self.master.fade_seconds if master and final else 0.,
                       modes={n:self[n].mode for n in ids if self[n].mode!='poly'})
            return result

    @_track
    def swap(self, part, sound, *, bar=None, bars=None):
        """Change the source only. Pitched parts take a player such as voice(path, root).

        With bar and bars only the notes starting there change sound. bars=None continues to the end."""
        strip = self[part]
        if bar is not None or bars is not None:
            return self._range(part, sound, bar or 0, bars)
        # Check the written notes first. A rejected swap keeps the current sound.
        for e in self.song.events:
            if e.part == part and e.key is not None:
                accepts(sound, part, e.beat, e.key, e.gain)
        before = strip.source, getattr(strip, '_patch', None), getattr(strip, '_sound_id', None)
        strip.set(source=sound)
        history = self._swaps.setdefault(part, [])
        if history and history[-1][1] is not before[0]:
            history.clear()  # A manual reassignment starts a new undo chain.
        history.append((before, strip.source))
        if self._box:
            self._box.event('source.swap', session=self._session, part=part,
                            previous=before[2], current=strip._sound_id)
        self._tell(strip)
        return strip

    @_track
    def shorten(self, part, ms, *, bar=None, bars=None):
        """Make a hit end sooner: s.shorten('kick', 300). It fades out over the second half of that time.

        Undo with undo_swap. Notes end by their own length instead."""
        strip = self[part]
        if callable(strip.source):
            raise ValueError(f'{part} plays notes, so shorten the notes: with s.edit({part!r}, bar=0, bars=1) as p: '
                             'p[0].duration = .5. For a sampled voice also pass a smaller release')
        if isinstance(ms, bool) or not np.isfinite(ms) or not 5 <= ms <= 60000:
            raise ValueError('Give the new length in milliseconds, such as 300')
        from desk import onset_ms
        x = stereo(strip.source) if isinstance(strip.source, np.ndarray) else load(strip.source)
        start = round(onset_ms(strip.source)*SR/1000)  # The length counts from the attack, not from leading silence.
        length = round(ms*SR/1000)
        if start+length >= len(x):
            raise ValueError(f'{part} already ends within {ms:g} ms: its sound lasts {(len(x)-start)*1000/SR:.0f} ms')
        y = x[:start+length].copy()
        fade = length-length//2
        y[-fade:] *= np.cos(np.linspace(0, np.pi/2, fade, dtype=np.float32))[:, None]**2
        name = f'{Path(_label(strip).rsplit(" (", 1)[0]).stem} {ms:g} ms.wav'
        parent = getattr(strip, '_sound_id', None)
        short = self.box.add(y, name=name, action='trim', **({'parent': self.box.path(parent)} if parent else {}))
        return self.swap(part, short, bar=bar, bars=bars)

    @_track
    def isolate(self, part, *, bar, bars=1):
        """Let later note edits in these bars leave the rest of a live synth part identical.

        Call it before editing. Samples need no protection because their notes are independent."""
        return self._range(part, None, bar, bars) if hosted(self[part].source) else self[part]

    def _range(self, part, sound, bar, bars):
        strip = self[part]
        if sound is not None:
            strip._hold('sound')
        if not np.isfinite(bar) or bar < 0 or (bars is not None and (not np.isfinite(bars) or bars <= 0)):
            raise ValueError('Use a nonnegative start bar and positive bar count')
        start, end = self.song.bar(bar), np.inf if bars is None else self.song.bar(bar+bars)
        old = next((r for r in strip.ranges if (r.start, r.end) == (start, end)), None)
        clash = next((r for r in strip.ranges if r is not old and r.start < end and start < r.end), None)
        if clash:
            unit = self.song.beats_per_bar
            raise ValueError(f'{part}: {clash.bars(unit)} already have their own sound. '
                             f'Use the same bars, or undo_swap({part!r}, bar={clash.start/unit:g}) first')
        if old and sound is None:
            return strip
        notes = tuple(e for e in self.song.events if e.part == part and start <= ownership(e) < end)
        if not notes:
            raise ValueError(f'No attacks from {part} in this range')
        player = None
        if sound is not None:
            for e in notes:
                if e.key is not None:
                    accepts(sound, part, e.beat, e.key, e.gain)
            player = Strip(part, strip.source, align=strip.align)
            player._box = self._box
            player.set(source=sound, mode=strip.mode, glide_ms=strip.glide_ms)
        new = Range(start, end, player, old.before if old else notes, old)
        strip.ranges = (*(r for r in strip.ranges if r is not old), new)
        if self._box:
            self._box.event('source.range', session=self._session, part=part, start=start,
                            end=None if bars is None else end, current=getattr(player, '_sound_id', None))
        return strip

    @_track
    def duck(self, part, by, *, depth_db=6., attack_ms=3., hold_ms=0., release_ms=150.):
        """Dip one part after each written hit of another. depth_db=0 removes the link."""
        strip = self[part]
        self[by]
        if part == by:
            raise ValueError('Name two different parts')
        values = depth_db, attack_ms, hold_ms, release_ms
        if not np.isfinite(values).all() or min(values) < 0 or depth_db > 120:
            raise ValueError('Use a depth from 0 to 120 dB and nonnegative times')
        strip._hold('mix')
        links = {k: v for k, v in strip.ducks.items() if k != by}
        if depth_db:
            links[by] = Duck(*map(float, values))
        strip.ducks = links
        return strip

    @_track
    def undo_swap(self, part, *, bar=None):
        """Take back the latest swap. With bar, take back the swap or isolation covering that bar."""
        strip = self[part]
        strip._hold('sound')
        if bar is not None:
            at = self.song.bar(bar)
            found = next((r for r in strip.ranges if r.start <= at < r.end), None)
            if found is None:
                raise ValueError(f'{part} has no separate sound in bar {bar:g}')
            rest = tuple(r for r in strip.ranges if r is not found)
            strip.ranges = (*rest, found.previous) if found.previous else rest
            if self._box:
                self._box.event('source.restore', session=self._session, part=part, start=found.start)
            return strip
        history = self._swaps.get(part)
        if not history or strip.source is not history[-1][1]:
            raise ValueError('No current swap to undo on this part')
        (source, patch, uid), _ = history[-1]
        strip.set(source=source)
        if patch is not None:
            strip._patch = patch
        history.pop()
        # Re-resolving an immutable path can produce a different Path object.
        if history:
            history[-1] = history[-1][0], strip.source
        if self._box:
            self._box.event('source.restore', session=self._session, part=part, current=uid)
        return strip

    @_track
    def listen(self, part=None, *, sound=..., bar=0, bars=1, solo=None, mode='stereo', rate=None, final=False):
        """Prepare the mix, a solo part or group, or a temporary sound over the backing."""
        from listen import prepare
        # A missing candidate must not turn a requested replacement into a solo.
        replace_source = sound is not ...
        if sound is None:
            raise ValueError('Pass a replacement source or omit sound=')
        if replace_source and part is None:
            raise ValueError('Name the part to replace with listen(part, sound=source)')
        if part is not None and not replace_source:
            if solo is not None:
                raise ValueError('Choose either listen(part) or listen(solo=parts)')
            solo = (part,)
        # Freeze iterators once so the audio and its source cards use the same selection.
        if solo is not None:
            solo = (solo,) if isinstance(solo, str) else tuple(solo)
            if not solo:
                raise ValueError('Name at least one solo part or call listen() for the mix')
            for name in solo:
                if not isinstance(name, str):
                    raise TypeError('Use a part name or solo=[name, ...] for a group')
                if name not in self.strips:
                    raise KeyError(name)
            if len(set(solo)) != len(solo):
                raise ValueError('Name each solo part once')
            if replace_source and part not in solo:
                raise ValueError('Include the replacement part in solo or omit solo for the mix')
        start, end = self._span(bar, bars)
        box = self.box
        # Only a replacement needs a branch. Its backing stays in the mix by default.
        variant = self.branch() if replace_source else self
        if replace_source:
            variant[part].ranges = ()  # Hear the candidate itself in every bar.
            with silent():
                variant[part].set(source=sound)
        audio = variant.render(end, start, solo=solo or (), final=final)
        clip = prepare(audio, folder=box.clips, mode=mode, rate=rate)
        from soundview import bind
        # Keep the rack available at the palette audition, including sounds
        # outside the search adapters. Muted and unrelated solo lanes stay out.
        names = solo or ([part] if replace_source else variant.strips)
        items = [dict(id=uid, label=name, kind='source')
                 for name,uid in variant._ids(names).items() if uid and not variant[name].mute]
        for name in names:
            for r in variant[name].ranges:
                uid = getattr(r.strip,'_sound_id',None)
                if uid and not variant[name].mute and r.start<end and start<r.end:
                    items.append(dict(id=uid, label=f'{name} from beat {r.start:g}', kind='source'))
            if name in variant.strips and not variant[name].mute and isinstance(variant[name].source,Bank):
                items.extend(sample_items(variant[name].source,phrase_keys(variant,name,start,end),name))
        bind(box, clip['file'], items)
        box.event('clip.prepare', session=self._session, clip=Path(clip['file']).name,
                  mode=mode, channels=clip['channels'], rate=clip['rate'], frames=clip['frames'])
        return clip

    def audition(self, part, query=None, *, blind=False, reel=False, **options):
        """Compare alternative instruments on the current performance and backing."""
        if blind:
            from blind import audition
            return audition(self, part, query, reel, options)
        if reel:
            raise ValueError('The ordinary audition already includes a reel')
        from instruments import audition
        return audition(self, part, query, **options)

    def blind_trial(self, folder):
        """Reopen an unchanged blind trial and allow applying a choice to this rack."""
        from blind import reopen
        trial = reopen(folder, box=self.box)
        trial._session = self
        return trial

    def bar(self, index, *, key=None):
        # Only the origin is fixed. Pickups and tails may cross the bar line.
        return Bar(self, index, key)

    @_track
    def scope(self, *parts, bar=0, bars=None, folder='.takes', final=False):
        """Inspect the mix and stems: every part and the whole song unless you name parts or bars."""
        self.box  # Record what was inspected, for s.status().
        from scope import inspect_audio, brief
        if len(parts) == 1 and isinstance(parts[0], (list, tuple)):
            parts = tuple(parts[0])
        parts = parts or tuple(self.strips)
        start,end = self._span(bar,max(1,self.bars-bar) if bars is None else bars)
        if len(set(parts))!=len(parts):
            raise ValueError('Name each instrument once')
        for name in parts:
            self[name]
        root = Path(folder)
        root.mkdir(parents=True,exist_ok=True)
        dest = Path(mkdtemp(prefix='scope-',dir=root))
        _tidy(root)
        # Use numbered files so arbitrary instrument names never become paths.
        stems = {name:dest/f'{i}.wav' for i,name in enumerate(parts,1)}
        # Stream the exact post-insert takes into files while summing. A second
        # pass can change stateful sounds and keeping every wet lane costs RAM.
        pending = stems.copy()
        def capture(name,audio):
            if name in pending:
                sf.write(pending.pop(name),audio,SR,subtype='FLOAT')
        mix = self.render(end,start,_stems=capture,final=final)
        mix_path = dest/'0.wav'
        sf.write(mix_path,mix,SR,subtype='FLOAT')
        # Muted and empty lanes remain visible in their requested positions.
        if pending:
            silence = np.zeros_like(mix)
            for path in pending.values():
                sf.write(path,silence,SR,subtype='FLOAT')
        rows = inspect_audio([mix_path,*stems.values()],out=dest/'scope',labels=['[mix]',*parts])
        plots = list(dict.fromkeys(str(dest/row['plot']) for row in rows))
        # Only flag a physically short file. A staccato sample or a pitch sweep
        # can be intentional, and the engine must not loop it to satisfy a number.
        spans = {}
        for name in parts:
            if isinstance(self[name].source,Bank) and not self[name].mute:
                from instruments import coverage
                data = coverage(self,name)
                spans[name] = {k:data[k] for k in ('roots','short_gates','first_short','ref')}
        summary = brief(rows,self.song.bpm)
        for name,d in spans.items():
            if d['short_gates']:
                summary += f"\n{name}: {d['short_gates']} gates exceed available audio across the score. First: {d['first_short'][0]}"
        for text in self._remarks(rows,parts):
            summary += '\n'+text
        if self._box is not None:
            with self._box._db() as db:
                used_lib = db.execute(
                    "SELECT COUNT(*) FROM log WHERE status='ok' AND op IN ('discovery.pick','pack.pick')"
                ).fetchone()[0]
            if not used_lib and self.strips:
                summary += '\nnote: no sample-search or pack sounds were used yet. Try box.find("808", "kick", "clap", "hat") or box.packs("...") if you want real hits/presets.'
        clipping = self._clipping(start)
        if clipping:
            summary += '\n'+clipping
        self._box.event('song.scope', session=self._session, state=fingerprint(state(self)),
                        parts=list(self._assigned(parts)), start=float(start), end=float(end))
        return dict(folder=str(dest), summary=summary, coverage=spans,
                    stems={name:str(path) for name,path in stems.items()},
                    mix=str(mix_path), plot=plots[0], plots=plots, data=str(dest/'scope.json'))

    def _remarks(self, rows, parts):
        """Facts that the table shows but a reader misses."""
        def low(row):
            return row['bands_pct'] and int(row['bands_pct'].split('/')[0])
        if (low(rows[0]) or 0) >= 85:
            yield (f'mix: {low(rows[0])}% of the energy is below 80 Hz. Phones and laptops play almost none of it. '
                   'Give the bass overtones or raise the other parts')
        beats = {n: sorted(e.beat for e in self.song.events if e.part == n) for n in parts}
        def doubled(name):
            return any(beats[n] == beats[name] and (low(r) or 0) < 80 for n, r in zip(parts, rows[1:]) if n != name)
        loudest = max(((row['lufs'],name) for name,row in zip(parts,rows[1:]) if row['lufs'] is not None), default=None)
        for name,row in zip(parts,rows[1:]):
            strip = self[name]
            if (low(row) or 0) >= 60 and row['lufs'] is not None and loudest[0]-row['lufs'] >= 10:
                yield (f"{name}: carries the low end but is {loudest[0]-row['lufs']:.0f} dB quieter than {loudest[1]}, so it is hardly "
                       f'heard. Try s[{name!r}].set(gain_db={min(24, strip.gain_db+loudest[0]-row["lufs"]-4):.0f})')
            elif callable(strip.source) and row['lufs'] is not None and loudest[0]-row['lufs'] >= 16:
                yield (f"{name}: {loudest[0]-row['lufs']:.0f} dB quieter than {loudest[1]}, so it may get lost. "
                       f'If it should be heard: s[{name!r}].set(gain_db={min(24, strip.gain_db+loudest[0]-row["lufs"]-8):.0f})')
            if callable(strip.source) and (low(row) or 0) >= 95 and not doubled(name):
                yield (f'{name}: {low(row)}% is below 80 Hz, so small speakers lose this part. Swap it for a bass with '
                       f'overtones or double it: s.layer({name!r}, {name+" top"!r}, brighter_sound, transpose=12). '
                       'Saturation adds little to a pure sub')
            for kind in strip.automation.keys() & {'lowpass','highpass'}:
                taken = getattr(strip,'_swept',{}).get(kind)
                if taken is not None and taken < 1:
                    way = 'dark, go to a lower' if kind == 'lowpass' else 'thin, go to a higher'
                    yield (f'{name}: the {kind} move is hardly audible, it takes {taken:.1f} dB at most. '
                           f'This sound is already {way} cutoff')

    def branch(self, name=None):
        """Try an idea beside the song: a = s.branch('softer bass'), then change and export a.

        A named variant is saved with the song and s.choose(name) makes it the song, also in a later script.
        Kept parts can be changed here. Without a name nothing is stored until save() makes it the song."""
        self._settle()
        other = copy(self)
        other._variant, other._parent = name, self
        if name is not None:
            other._start_variant(self)
        other.master = self.master.branch()
        other._linked, other._branched = False, True
        other._swaps = {name: history.copy() for name, history in self._swaps.items()}
        other.song = fork(self.song)
        other.removed = self.removed.copy()
        other.strips = {}
        for name,strip in self.strips.items():
            new = copy(strip)
            new.effects = strip.effects.copy()
            new.bypass = strip.bypass.copy()
            new._kept = frozenset()
            other.strips[name] = new
        return other

    @_track
    def scene(self,patterns,*,bar=0,bars=1,key=None,replace=False):
        """Replace only named lanes by Pattern start or direct event onset."""
        if not patterns:
            raise ValueError('Supply one or more lanes')
        for name in patterns:
            self._hold(name, 'notes')
        start,end = self._span(bar,bars)
        clips = []
        events = []
        for name,pattern in patterns.items():
            strip = self[name]
            if isinstance(pattern,Pattern):
                count = round((end-start)/pattern.beats)
                if count <= 0 or abs(count*pattern.beats-(end-start))>1e-8:
                    raise ValueError(f'{name}: a pattern of {pattern.beats:g} beats does not fill {end-start:g} beats. '
                                     'Fix its length (16 cells of .25 make 4 beats) or use place()')
                for j in range(count):
                    events.extend(pattern.compile(name,strip.source,start+j*pattern.beats,
                                                  self.song.bpm,key or self.song.key))
                continue
            clip = pattern if isinstance(pattern,Clip) else strip.clip(pattern)
            if clip.part!=name or clip.source is not strip.source:
                raise ValueError(f'Use {name!r} and its current strip source for this clip')
            clips.append(clip)
        staged = fork(self.song)
        if replace:
            staged.events = [e for e in staged.events if e.part not in patterns or not start<=ownership(e)<end]
        if clips:
            staged.scene(*clips,at=start,bars=bars,key=key)
        staged.events.extend(events)
        old = set(self.song.events)
        new = [e for e in staged.events if e not in old]
        self._fits(new)
        self._fresh(new,[e for e in staged.events if e in old])
        self.song.events = staged.events
        return self

    def _span(self,bar,bars):
        if bar<0 or bars<=0:
            raise ValueError('Use a nonnegative start bar and positive bar count')
        return self.song.bar(bar),self.song.bar(bar+bars)

    @_track
    def preview(self,*,bar=0,bars=1,solo=(),folder='.takes'):
        start,end = self._span(bar,bars)
        return _reel({'mix':self.render(end,start,solo=solo)},folder,False)

    @_track
    def compare(self,part,*,sources=None,patterns=None,patches=None,bar=0,bars=1,key=None,
                match=False,folder='.takes',_errors=None):
        """Compare one lane, keeping all other parts identical across takes."""
        choices = [x for x in (sources, patterns, patches) if x is not None]
        if len(choices)!=1:
            raise ValueError('Supply exactly one of sources, patterns or patches')
        options = choices[0]
        if not isinstance(options,dict) or len(options)<2:
            what = 'sources' if sources is not None else 'patterns' if patterns is not None else 'patches'
            now = {'sources': f', such as {{"now": s[{part!r}].source, "new": sound}}',
                   'patches': ', such as {"now": {}, "new": {...}}'}.get(what, '')
            raise ValueError(f'Pass at least two labelled {what}{now}. What plays now is not added by itself')
        if self[part].mute:
            raise ValueError(f'{part} is muted')
        start,end = self._span(bar,bars)
        # Cache post-insert lanes but preserve the mixer's summation order. Adding
        # a pre-summed bed can change float32 rounding even when every part matches.
        cache = {}
        renders = {}
        lanes = {}
        originals = {}
        played = {}
        gains = {}
        # A processor on the master needs the real history of the summed signal.
        begin = 0 if self.master.effects else start
        at = self.song.frames(start)-self.song.frames(begin)
        def play(label,value):
            variant = self.branch()
            if patterns is not None:
                variant.scene({part:value},bar=bar,bars=bars,key=key,replace=True)
            elif patches is not None:
                # A patch receives a private strip, preserving notes and the other instruments.
                value(variant[part])
            else:
                variant[part].ranges = ()
                with silent():  # A trial. Its card comes with the listening file.
                    variant[part].set(source=value)
            if sources is not None and self._box is not None:
                originals[label] = variant._ids([part])[part]
            lane = variant.render(end,begin,solo=part,master=False)
            if not np.any(lane[at:]):
                raise ValueError(f'{label}: no sound from {part} in this range')
            return variant,lane
        for label,value in options.items():
            try:
                variant,lane = play(label,value)
            except (OSError,KeyError,ValueError) as exc:
                if _errors is None or label=='current':
                    raise
                _errors[label] = str(exc)  # One unsuitable candidate leaves the others playable.
                originals.pop(label,None)
                continue
            played[label] = variant[part].source
            lanes[label] = lane[at:]
            factor = 1.
            if match:
                # Compare the selected instrument against an unchanged accompaniment.
                # Whole-mix matching alone leaves a louder candidate at an advantage.
                from blind import _gains
                factor = float(_gains([next(iter(lanes.values())),lanes[label]],SR,lane=True)[1])
            gains[label] = round(20*np.log10(factor),4)
            audio = np.zeros_like(lane)
            for name in dict.fromkeys(e.part for e in variant.song.events):
                if name == part:
                    audio += lane*factor
                elif name in variant.strips and part in variant[name].ducks:
                    # The compared notes also shape this part.
                    audio += variant.render(end,begin,solo=name,master=False)
                else:
                    if name not in cache:
                        cache[name] = self.render(end,begin,solo=name,master=False)
                    audio += cache[name]
            renders[label] = self.master.process(audio)[at:]
        if _errors is not None and len(lanes)<2:
            raise ValueError(f'None of the alternatives can play {part}. {_errors}')
        reel = _reel(renders,folder,match)
        reel['lane_gain_db'] = gains
        # Measure just the changed part before any audition gain. The reel keeps full context.
        from incoming import announce
        reel['stems'] = {}
        items = []
        for i,(label,lane) in enumerate(lanes.items()):
            path = Path(reel['file']).with_name(f'lane-{i}.wav')
            sf.write(path,lane,SR,subtype='FLOAT')
            reel['stems'][label] = str(path)
            announce(path,f'{part} / {label}')
            if self._box is not None:
                if sources is not None and isinstance(played[label], Bank):
                    # Preserve each played recording, including roots used by held notes.
                    group = sample_items(played[label],phrase_keys(self,part,start,end),label,
                                         cue_s=reel['starts_s'][label])
                    if group:
                        items.extend(group)
                        continue
                uid = originals.get(label)
                kind = 'source' if uid else 'rendered lane'
                if not uid:
                    uid = self._box.add(path, action='render').stem
                items.append(dict(id=uid, label=str(label), kind=kind, cue_s=reel['starts_s'][label]))
        if items:
            from soundview import bind
            bind(self._box, reel['file'], items)
            reel['scope'] = items
        return reel

    @_track
    def export(self,path,*,bars=None,tail_beats=0,mono=()):
        """Render the whole song, or its first bars, plus tail_beats for releases to ring out.

        The report says draft or complete, lists missing checks and names the saved revision."""
        self.box
        if tail_beats<0:
            raise ValueError('Tail must be nonnegative')
        self._taken(path)  # Say so before a long render
        bars = self.bars if bars is None else bars
        _,end = self._span(0,bars)
        # One call finishes the song: measure what has not been measured and hand the numbers over.
        checked = bars >= self.bars and any(m['fix'].startswith('s.scope(') for m in self.status()['missing'])
        if checked:
            full = self.scope()
            checked = full['summary']
            # The report of an export names no stems, and they take up to a gigabyte.
            for wav in Path(full['folder']).glob('*.wav'):
                wav.unlink(missing_ok=True)
        score = self.score()
        issues = score.check(mono=mono)
        audio = _audio(self.render(end+tail_beats,final=True))
        self._retire(path)
        report = deliver(path,audio, box=self._box, session=self._session,
                         assigned=self._assigned(self.strips))
        report.update(issues=len(issues),first_issues=issues[:5],
                      starts_after_end=sum(e.beat>=end+tail_beats for e in score.events))
        if checked:
            report['scope'] = checked
        return self._delivered(report, bars)


def _tidy(root, keep=1):  # The report being written
    """Scope stems take hundreds of megabytes. Older reports keep their numbers and plots only."""
    old = sorted(root.glob('scope-*'), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]
    for folder in old:
        if not folder.is_symlink() and time.time()-folder.stat().st_mtime > 120:  # Another script may still read it.
            for wav in folder.glob('*.wav'):
                wav.unlink(missing_ok=True)


def _reel(renders,folder,match):
    # A fresh folder keeps short experiments rerunnable without overwriting previous takes.
    root = Path(folder)
    root.mkdir(parents=True,exist_ok=True)
    tracks = [_audio(x) for x in renders.values()]
    if match:
        tracks,_ = audition(*tracks)
    out = Path(mkdtemp(prefix='play-',dir=root))/'listen.wav'
    cues = {}
    with sf.SoundFile(out,'w',SR,2,subtype='FLOAT') as f:
        for i,(name,track) in enumerate(zip(renders,tracks)):
            if i:
                f.write(np.zeros((SR//4,2),dtype='float32'))
            cues[name] = round(f.tell()/SR,4)
            f.write(track)
    return dict(file=str(out),starts_s=cues,seconds=round(sf.info(out).duration,4))


hints.guard(Bar, settable={'session', 'index', 'at', 'key'})
hints.guard(Session, settable={'song', 'strips', 'removed', 'master'})
