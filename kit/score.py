"""Musical coordinates for Desk. Events use quarter-note beats, audio uses frames."""
from pathlib import Path
from dataclasses import dataclass, replace
import re

import numpy as np
from scipy.signal import resample
import hints
from music import Song as Timeline, SR, accepts, load, stereo


MODES = {
    'major': (0, 2, 4, 5, 7, 9, 11),
    'minor': (0, 2, 3, 5, 7, 8, 10),
    'harmonic minor': (0, 2, 3, 5, 7, 8, 11),
    'melodic minor': (0, 2, 3, 5, 7, 9, 11),
    'dorian': (0, 2, 3, 5, 7, 9, 10),
    'phrygian': (0, 1, 3, 5, 7, 8, 10),
    'lydian': (0, 2, 4, 6, 7, 9, 11),
    'mixolydian': (0, 2, 4, 5, 7, 9, 10),
    'locrian': (0, 1, 3, 5, 6, 8, 10),
}


def _spelling(text):
    return text.strip().replace('♭', 'b').replace('♯', '#')


_CHORDS = {'': '0 4 7', 'maj': '0 4 7', 'm': '0 3 7', 'min': '0 3 7', '5': '0 7', '6': '0 4 7 9', 'm6': '0 3 7 9',
           '7': '0 4 7 10', 'maj7': '0 4 7 11', 'm7': '0 3 7 10', 'min7': '0 3 7 10', 'mmaj7': '0 3 7 11',
           'dim': '0 3 6', 'dim7': '0 3 6 9', 'm7b5': '0 3 6 10', 'aug': '0 4 8', 'sus2': '0 2 7', 'sus4': '0 5 7',
           '7sus4': '0 5 7 10', 'add9': '0 4 7 14', 'madd9': '0 3 7 14', '9': '0 4 7 10 14', 'maj9': '0 4 7 11 14',
           'm9': '0 3 7 10 14', '11': '0 4 7 10 14 17', 'm11': '0 3 7 10 14 17', '13': '0 4 7 10 14 21'}
_CHORD = r'([A-Ga-g][#b]?)('+'|'.join(sorted(_CHORDS, key=len, reverse=True))+r')(?:/([A-Ga-g][#b]?))?'


def chord(name, octave=3, *, inversion=0):
    """Notes of a named chord as MIDI numbers: chord('Am7'), chord('C/E'). Voice them further by hand."""
    match = re.fullmatch(_CHORD, _spelling(name))
    if not match:
        raise ValueError(f'Unknown chord {name!r}. Qualities: '+', '.join(filter(None, _CHORDS))+'. Or list the notes yourself')
    root, quality, bass = match.groups()
    tones = [int(key(f'{root}{octave}'))+int(n) for n in _CHORDS[quality].split()]
    for _ in range(inversion):
        tones = [*tones[1:], tones[0]+12]
    if bass:
        low = int(key(f'{bass}{octave}'))
        tones.insert(0, low-12 if low >= tones[0] else low)
    return tones


def key(value):
    """Absolute scientific pitch or numeric MIDI, including fractional MIDI."""
    if not isinstance(value, str):
        return float(value)
    match = re.fullmatch(r'([A-Ga-g])([#b]?)(-?\d+)', _spelling(value))
    if not match:
        if re.fullmatch('[A-Ga-g][#b]?', _spelling(value)):
            raise ValueError(f'{value!r} needs an octave, for example {value}3. For the triad write chord({value!r})')
        if re.fullmatch(_CHORD, _spelling(value)):
            raise ValueError(f'{value!r} is a chord. Write chord({value!r}), it returns its notes: '
                             f'from session import chord')
        raise ValueError(f"Expected a note like 'Eb4', a MIDI number or a scale degree like '5', got {value!r}")
    name, accidental, octave = match.groups()
    return 12*(int(octave)+1) + 'C D EF G A B'.index(name.upper()) + {'#':1, 'b':-1, '':0}[accidental]


def _scale(name, octave):
    root, _, mode = _spelling(name).partition(' ')
    mode = mode.lower().strip()
    if mode not in MODES or not re.fullmatch('[A-Ga-g][b#]?', root):
        raise ValueError(f'Expected root and mode, e.g. D minor. Modes: {list(MODES)}')
    return key(root+str(octave)), MODES[mode]


def pitch(value, key_name=None, octave=4):
    """Only numeric strings are degrees. Accidentals alter the active scale."""
    degree = re.fullmatch(r'([#b]?)(-?\d+)', _spelling(value)) if isinstance(value, str) else None
    if not degree:
        return key(value)
    if not key_name:
        raise ValueError('Scale degrees need a key, e.g. Song(120, key="D minor")')
    if int(degree[2]) > 28:
        note = int(degree[2])
        name = 'C C# D D# E F F# G G# A A# B'.split()[note%12]+str(note//12-1)
        raise ValueError(f'{value!r} as text means scale degree {note}, not MIDI. Write {name}, '
                         f'or pass the number {note} in rows')
    tonic, intervals = _scale(key_name, octave)
    shift, index = divmod(int(degree[2])-1, len(intervals))
    return tonic + shift*12 + intervals[index] + {'#':1, 'b':-1, '':0}[degree[1]]


def _audio(source):
    return load(source) if isinstance(source, (Path, str)) else stereo(source)


def onset_ms(source, threshold_db=-30):
    """First threshold crossing relative to peak, across both channels."""
    level = np.max(np.abs(_audio(source)), axis=1)
    if not level.size or not np.isfinite(level).all() or level.max()==0 or threshold_db>0:
        raise ValueError('Expected audible finite audio and a nonpositive threshold')
    return int(np.argmax(level >= level.max()*10**(threshold_db/20)))*1000/SR


def _fit(x, frames, preserve_pitch):
    if len(x) == frames:
        return x
    if not preserve_pitch:
        return resample(x, frames, axis=0).astype('float32')
    from pedalboard import time_stretch
    # Pedalboard takes playback speed. The target duration is its reciprocal.
    y = time_stretch(np.ascontiguousarray(x.T), SR, stretch_factor=len(x)/frames).T
    if abs(len(y)-frames) > max(16, .01*frames):
        raise ValueError('Stretch returned an unexpected length')
    return np.pad(y[:frames], ((0,max(0,frames-len(y))), (0,0)))


def phrase(song, part, synth, notes, *, at=0, transpose=0, key=None, octave=4, **mix):
    """Rows of (beat, pitch or chord, length[, gain]). A local key lasts one call."""
    scale = key if key is not None else getattr(song, 'key', None)
    pending = []
    if key is not None:
        _scale(key, octave)
    for row in notes:
        if isinstance(row, dict):
            get = lambda *names: next((row[n] for n in names if n in row), '?')
            raise ValueError('Rows are (beat, pitch, length[, gain]), not dictionaries. This one is '
                             f"({get('beat','time','start')!r}, {get('pitch','note','key','value')!r}, {get('duration','length')!r})")
        if not isinstance(row, (tuple, list)) or len(row) < 3:
            raise ValueError(f'Rows are (beat, pitch, length[, gain]), got {row!r}')
        beat, pitches, length, *level = row
        if not np.isfinite([beat, length, at]).all() or length<=0 or len(level)>1:
            raise ValueError('Expected positive beat length and at most one gain')
        for value in pitches if isinstance(pitches, (tuple, list)) else [pitches]:
            params = mix if not level else dict(mix, gain=level[0])
            midi = pitch(value, scale, octave)+transpose
            accepts(synth, part, at+beat, midi, params.get('gain', 1.))
            pending.append((at+beat, midi, length, params))
    # Validate all pitches before inserting, so retrying a bad phrase cannot double its start.
    for beat, midi, length, params in pending:
        song.note(part, beat, midi, length, synth, **params)
    return song


def hits(song, part, source, beats, *, at=0, align=False, **mix):
    # Alignment is explicit because a soft attack or pickup can be intentional.
    if align:
        if 'offset' in mix:
            raise ValueError('Use align or an explicit offset, not both')
        mix['offset'] = onset_ms(source)/1000
    for beat in beats:
        song.sample(part, at+beat, source, **mix)
    return song


@dataclass(frozen=True)
class Clip:
    """A reusable pattern. Sources are synth callbacks or samples, as in Desk."""
    part: str
    source: object
    pattern: str
    step: float = .25
    gain: float = 1.
    pan: float = 0.
    octave: int = 4
    shift: float = 0.
    align: bool = False

    def change(self, **fields):
        return replace(self, **fields)

    def rows(self):
        notes = callable(self.source)
        # Single characters for percussion, whitespace tokens for unambiguous pitches.
        cells = self.pattern.split() if notes else list(''.join(self.pattern.split()))
        if not cells or not np.isfinite(self.step) or self.step<=0:
            raise ValueError(f'{self.part}: expected a pattern and positive step')
        rows = []
        for index, cell in enumerate(cells):
            if cell == '.':
                continue
            if notes and cell == '-':
                if not rows or rows[-1][0]+rows[-1][2] != index:
                    raise ValueError(f'{self.part} cell {index}: a tie needs a preceding note')
                rows[-1][2] += 1
            elif notes:
                rows.append([index,cell.split('+'),1])
            elif cell == 'x':
                rows.append(index)
            else:
                raise ValueError(f'{self.part} cell {index}: use x for a hit or . for a rest')
        if notes:
            rows = [(i*self.step, pitches, n*self.step) for i,pitches,n in rows]
        else:
            rows = [i*self.step for i in rows]
        return len(cells)*self.step, rows


def ownership(event):
    """Raw events belong to their onsets. A pickup travels with its placement."""
    anchor = getattr(event, 'anchor', None)
    return event.beat if anchor is None else anchor


def shifted(event, delta):
    # A translated pickup must not stay attached to the original placement.
    if getattr(event, 'anchor', None) is not None:
        return replace(event, beat=event.beat+delta, anchor=event.anchor+delta)
    return replace(event, beat=event.beat+delta)


class Song(Timeline):
    phrase = phrase
    hits = hits

    def __init__(self, bpm, *, key=None, beats_per_bar=4):
        if not np.isfinite([bpm,beats_per_bar]).all() or min(bpm,beats_per_bar)<=0:
            raise ValueError('Expected positive tempo and bar length')
        super().__init__(bpm)
        self.beats_per_bar = beats_per_bar
        self.modulate(key)

    def copy(self, start, end, to, part=None):
        """Low-level copies still select actual attacks, unlike Bar.copy."""
        self.events.extend(shifted(e, to-start) for e in self.region(start, end, part))

    def modulate(self, key):
        # Resolve degrees at insertion. Existing takes retain their sounding pitches.
        if key is not None:
            _scale(key, 4)
        self.key = key
        return self

    def bar(self, index, beat=0):
        return index*self.beats_per_bar + beat

    def pitch(self, value, octave=4):
        return pitch(value, self.key, octave)

    def scene(self, *clips, at=0, bars=1, key=None):
        """Layer complete cycles, then commit all parts together."""
        span = bars*self.beats_per_bar
        if not clips or not np.isfinite(span) or span<=0:
            raise ValueError('A scene needs clips and a positive length')
        # Invalid edits leave the original event list intact.
        staged = Song(self.bpm, key=self.key if key is None else key, beats_per_bar=self.beats_per_bar)
        for clip in clips:
            length, rows = clip.rows()
            count = round(span/length)
            if not count or abs(count*length-span)>1e-8:
                raise ValueError(f'{clip.part}: {length:g}-beat pattern does not tile {span:g} beats. '
                                 'Check rests, step or bars. Use phrase/hits for partial cycles.')
            for i in range(count):
                params = dict(at=at+i*length+clip.shift, gain=clip.gain, pan=clip.pan)
                if callable(clip.source):
                    staged.phrase(clip.part,clip.source,rows,octave=clip.octave,**params)
                else:
                    staged.hits(clip.part,clip.source,rows,align=clip.align,**params)
        self.events.extend(staged.events)
        return self

    def view(self, bar=0, *, step=.25, part=None):
        """One bar of starts. Keep exact offsets visible even on a coarse display."""
        if not np.isfinite(step) or step<=0:
            raise ValueError('Expected a positive step')
        start = self.bar(bar)
        lanes = {}
        for e in sorted(self.region(start,start+self.beats_per_bar,part),key=lambda e:e.beat):
            pos = (e.beat-start)/step
            cell = round(pos)
            delta = (pos-cell)*step*60000/self.bpm
            token = 'x' if e.key is None else f'{e.key:g}'
            if abs(delta)>.05:
                token += f'({delta:+.1f}ms)'
            lane = lanes.setdefault(e.part,{})
            lane.setdefault(cell,[]).append(token)
        cells = int(np.ceil(self.beats_per_bar/step))
        lines = [f'bar {bar} | {self.bpm:g} BPM | step {step:g} | starts in MIDI']
        for name,lane in lanes.items():
            row = ['+'.join(lane.get(i,['.'])) for i in range(max(cells,max(lane)+1))]
            lines.append(name+' | '+' '.join(row))
        return '\n'.join(lines)

    def loop(self, part, source, *, beats=None, source_bpm=None, at=0, repeats=1,
             preserve_pitch=True, gain=1., pan=0.):
        """Fit a trimmed loop. Explicit length wins only if tempo evidence agrees."""
        x = _audio(source)
        if not len(x) or not isinstance(repeats,int) or repeats<1:
            raise ValueError('Expected nonempty source and positive integer repeats')
        if source_bpm is not None:
            if not np.isfinite(source_bpm) or source_bpm<=0:
                raise ValueError('Expected positive source BPM')
            measured = len(x)*source_bpm/(60*SR)
            if beats is None:
                beats = round(measured)
            if abs(beats-measured) > .04:
                raise ValueError(f'Source spans {measured:.3f} beats. Check trim, BPM or beat count')
        if beats is None or not np.isfinite(beats) or self.frames(beats)<2:
            raise ValueError('Specify beats or source_bpm for a trimmed loop')
        # Absolute boundaries prevent drift at fractional samples per beat.
        versions = {}
        for i in range(repeats):
            start = at+i*beats
            frames = self.frames(at+(i+1)*beats)-self.frames(start)
            if frames not in versions:
                versions[frames] = _fit(x, frames, preserve_pitch)
            self.sample(part, start, versions[frames], gain=gain, pan=pan)
        return self

    def check(self, *, mono=(), grid=None, tolerance_ms=2):
        """Report beat positions without editing. Mono checks note gates and sample lengths."""
        mono = {mono} if isinstance(mono,str) else set(mono)
        if grid is not None and (not np.isfinite(grid) or grid<=0):
            raise ValueError('Grid must be a positive beat interval')
        issues, ends = [], {}
        for e in sorted(self.events, key=lambda e:e.beat):
            if grid is not None:
                error = (e.beat-round(e.beat/grid)*grid)*60000/self.bpm
                if abs(error)>tolerance_ms:
                    issues.append((e.part,e.beat,'grid_ms',round(error,3)))
            if e.part in mono:
                start = self.frames(e.beat)
                end = ends.get(e.part,start)
                if end > start+1:
                    issues.append((e.part,e.beat,'overlap_ms',round(1000*(end-start)/SR,3)))
                stop = self.frames(e.beat+e.duration) if e.duration is not None else None
                if e.key is None:
                    size = len(_audio(e.source))-round(e.offset*SR)
                    natural = start+round(max(0,size)/e.rate)
                    stop = natural if stop is None else min(stop,natural)
                ends[e.part] = max(end,stop)
        return issues

    def trim_mono(self, part):
        """Explicitly end gates at the next attack. Release tails belong to the instrument."""
        events = sorted((e for e in self.events if e.part==part),key=lambda e:e.beat)
        edits = {}
        for a,b in zip(events,events[1:]):
            if self.frames(a.beat)>=self.frames(b.beat):
                raise ValueError('Simultaneous events cannot be trimmed to monophony')
            gap = b.beat-a.beat
            if a.duration is None or a.duration>gap:
                edits[a] = replace(a,duration=gap)
        self.edit(edits, edits.get)
        return self
