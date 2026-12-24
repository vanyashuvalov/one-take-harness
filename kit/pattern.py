"""Editable performances. Grid, rows and placed notes all expose the same events."""
from copy import deepcopy
from dataclasses import dataclass, replace
from math import isclose, isfinite
from numbers import Real
from uuid import uuid4

import hints
from music import Event, accepts
from phrase_tools import Variations
from phrase_edits import edit as edit_performance
from score import Clip, ownership, pitch, key as absolute


@dataclass
class Point:
    beat: float
    pitch: object = None
    duration: float | None = None
    gain: float = 1.
    pan: float = 0.
    rate: float = 1.
    offset: float = 0.
    ms: float = 0.


@dataclass(frozen=True, eq=False)
class PlacedEvent(Event):
    """Extra metadata belongs to arranged phrases only, keeping raw Song events compatible."""
    anchor: float = 0.
    span: float = 0.
    family: str = ''
    moves: tuple = ()
    from_pattern = True


class Pattern(Variations):
    """Index by performed event, not by grid cell. Chord tones stay individually editable."""
    def __init__(self, grid=None, *, beats=None, step=.25):
        # Copies and variations retain the family, while independent sketches do not.
        self.family = uuid4().hex
        self.events = []
        if grid is not None:
            tokens = ''.join(grid.split())
            pitched = bool(set(tokens) - {'.','x'})
            length, rows = Clip('', pitch if pitched else None, grid, step=step).rows()
            if beats is not None and not isclose(length, beats):
                raise ValueError('Grid length differs from beats. Use rests or change step.')
            beats = length
            for row in rows:
                if pitched:
                    self.note(*row)
                else:
                    self.hit(row)
        if beats is None or not isfinite(beats) or beats <= 0:
            raise ValueError('Give an empty or free-time pattern a positive length in beats')
        self.beats = beats

    @classmethod
    def notes(cls, rows, *, beats):
        p = cls(beats=beats)
        for row in rows:
            p.note(*row)
        return p

    @classmethod
    def hits(cls, rows, *, beats):
        p = cls(beats=beats)
        for row in rows:
            p.hit(*([row] if isinstance(row, Real) else row))
        return p

    def note(self, beat, pitch, duration, gain=1., pan=0., *, ms=0.):
        for key in pitch if isinstance(pitch, (list, tuple)) else [pitch]:
            self.events.append(Point(beat, key, duration, gain, pan, ms=ms))
        return self

    def hit(self, beat, gain=1., rate=1., pan=0., *, duration=None, offset=0., ms=0.):
        self.events.append(Point(beat, None, duration, gain, pan, rate, offset, ms))
        return self

    def __getitem__(self, index):
        return self.events[index]

    def __len__(self):
        return len(self.events)

    def remove(self, *points):
        """Take out points of this pattern: p.remove(p[2]) or p.remove(*[n for n in p if n.beat >= 4])."""
        gone = {id(self[p] if isinstance(p, int) else p) for p in points}
        if gone - {id(e) for e in self.events}:
            raise ValueError('Pass points of this pattern, such as p[2], or their index')
        self.events = [e for e in self.events if id(e) not in gone]
        return self

    def copy(self):
        return deepcopy(self)

    def __str__(self):
        return '\n'.join(f'{i} @{e.beat:g} {e.pitch if e.pitch is not None else "x"} '
                         f'len={e.duration} gain={e.gain:g} pan={e.pan:g} '
                         f'rate={e.rate:g} {e.ms:+g}ms' for i,e in enumerate(self))

    def between(self, start, end):
        """Live events in [start,end). No rounding or automatic quantization."""
        return [e for e in self if start<=e.beat<end]

    def at(self, beat, pitch=None, *, tolerance=1e-8):
        """Never silently pick the first note of a chord or a nearby flam."""
        def comparable(value):
            if isinstance(value,str) and value[:1].upper() in 'ABCDEFG':
                return absolute(value)
            return value
        matches = [e for e in self if abs(e.beat-beat) <= tolerance
                   and (pitch is None or comparable(e.pitch)==comparable(pitch))]
        if len(matches) != 1:
            raise ValueError(f'Found {len(matches)} events. Select by index or specify pitch.')
        return matches[0]

    def velocity(self, levels):
        levels = list(levels)
        if not levels:
            raise ValueError('Supply a gain cycle')
        for i,e in enumerate(self):
            e.gain = levels[i % len(levels)]
        return self

    def shift(self, indices, *, ms):
        for e in [self[i] for i in indices]:
            e.ms += ms
        return self

    def roll(self, beat, count, *, span=.5, **hit):
        """Subdivide a hit or insert a new roll. Preserve accents unless overridden."""
        if type(count) is not int or count < 1 or not isfinite(span) or span <= 0:
            raise ValueError('Use a positive span and integer count')
        here = [i for i,e in enumerate(self) if abs(e.beat-beat)<1e-8]
        if len(here)>1 or any(e.pitch is not None for e in self):
            raise ValueError('Use roll on a percussion lane with at most one hit at this beat')
        first = self[here[0]] if here else Point(beat)
        seq = [replace(first, beat=beat+i*span/count, **hit) for i in range(count)]
        index = here[0] if here else next((i for i,e in enumerate(self) if e.beat>beat), len(self))
        self.events[index:index+len(here)] = seq
        return self

    def compile(self, part, source, start, bpm, key):
        # Compile before touching the score so one invalid chord tone cannot half-apply an edit.
        for e in self:
            if isinstance(e.gain,(list,tuple)):
                raise ValueError(f'{part} at beat {e.beat:g}: one gain per note. p.velocity([1, .7]) cycles accents')
            if (not all(map(isfinite,(e.beat,e.gain,e.pan,e.rate,e.offset,e.ms))) or
                    e.rate<=0 or not -1<=e.pan<=1 or e.offset<0 or
                    (e.duration is not None and (not isfinite(e.duration) or e.duration<=0))):
                raise ValueError(f'Invalid event on {part} at {e.beat}')
            hints.gain(e.gain, f'{part} at beat {e.beat:g} of the pattern')
            if (e.pitch is not None) != callable(source):
                raise ValueError(f'Use only notes on a pitched strip or only hits on a sample: {part}')
            k = None if e.pitch is None else pitch(e.pitch,key)
            if k is not None and (not isfinite(k) or e.duration is None or e.rate!=1 or e.offset):
                raise ValueError('Notes need a pitch and length. Rate and offset belong to hits.')
            if k is not None:
                accepts(source, part, start+e.beat, k, e.gain)
            yield PlacedEvent(part, start+e.beat+e.ms*bpm/60000, source, e.gain, e.pan,
                              e.duration, e.offset, e.rate, k, anchor=start, span=self.beats,
                              family=self.family, moves=self._moves)


class PatternEditor:
    def pattern(self, part, *, bar=0, bars=1):
        start, end = self._span(bar,bars)
        self[part]  # Only live strips have a single, replaceable source.
        p = Pattern(beats=end-start)
        selected = (e for e in self.song.events if e.part == part and start <= ownership(e) < end)
        for e in sorted(selected, key=lambda x:x.beat):
            p.events.append(Point(e.beat-start,e.key,e.duration,e.gain,e.pan,e.rate,e.offset))
        return p

    def place(self, part, pattern, *, bar=0, repeats=1, replace=False, key=None):
        if type(repeats) is not int or repeats<1 or not isinstance(pattern,Pattern):
            raise ValueError('Supply a Pattern and a positive integer repeat count')
        return self.scene({part:pattern}, bar=bar, bars=pattern.beats*repeats/self.song.beats_per_bar,
                          replace=replace, key=key)

    edit = edit_performance


hints.guard(Point, settable=set(Point.__dataclass_fields__))
hints.guard(Pattern, settable={'events', 'beats', 'family'})
