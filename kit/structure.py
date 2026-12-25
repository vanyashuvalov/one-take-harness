"""Bars as material: copy, insert and cut them, transpose, swing and change the tempo.

Notes, sounds limited to some bars and automation always travel together."""
from copy import copy
from dataclasses import replace
from math import ceil, floor, inf

import numpy as np

import automation
import hints
from music import accepts
from score import MODES, key as absolute, ownership, shifted

_KEYS = 'C C# D Eb E F F# G Ab A Bb B'.split()


def warp(beat, amount, grid, bar):
    """Delay every second grid step inside its pair. Bar lines never move."""
    index = floor(beat/bar+1e-9)
    at = beat-index*bar
    pair = 2*grid
    n = floor(at/pair+1e-9)
    if (n+1)*pair > bar+1e-9:
        return beat  # An odd step at the end of the bar has no partner.
    x = (at-n*pair)/pair
    if abs(x) < 1e-9:
        return beat
    y = 2*amount*x if x <= .5 else amount+(x-.5)*2*(1-amount)
    return index*bar+(n+y)*pair


def swung(events, strip, bar):
    """Play the notes with the part's swing. The written notes stay straight."""
    amount, grid = strip.swing
    if amount == .5:
        return events
    def play(e):
        beat = warp(e.beat, amount, grid, bar)
        length = e.duration if e.key is None or e.duration is None else warp(e.beat+e.duration, amount, grid, bar)-beat
        return replace(e, beat=beat, duration=length)
    return [play(e) for e in events]


def _moves(moves, segments, rest, log):
    """Rebuild one control from (start, end, new start) pieces of its old timeline."""
    out, held = [], rest
    fold, unfold = (np.log, np.exp) if log else (float, float)
    def value(move, beat):
        return float(unfold(np.interp(beat, [p[0] for p in move], [fold(p[1]) for p in move])))
    for a, b, to in segments:
        delta = 0 if to == a else to-a
        active = next((m for m in reversed(moves) if m[0][0] <= a), None)
        chosen = [m for m in moves if a < m[0][0] < b]
        need = value(active, a) if active else rest
        if active and a < active[-1][0]:
            chosen.insert(0, ((a, need), *(p for p in active if p[0] > a)))
        elif need != held and not (chosen and chosen[0][0][0] == a):
            chosen.insert(0, ((a, need),))
        for m in chosen:
            if m[-1][0] > b:
                m = (*(p for p in m if p[0] < b), (b, value(m, b)))
            # A piece ending on its own first point holds that value.
            out.append(tuple((p[0]+delta, p[1]) for p in m))
            held = m[-1][1]
    # Two moves cannot share a start: the later piece takes over there.
    starts = {}
    for m in out:
        starts[m[0][0]] = m
    return tuple(starts[k] for k in sorted(starts))


def _ranges(ranges, segments):
    out = []
    def piece(r, a, b, delta):
        if r is None:
            return None
        start, end = max(r.start, a), min(r.end, b)
        if start >= end:
            return None
        if not delta and (start, end) == (r.start, r.end):
            return r
        return replace(r, start=start+delta, end=end+delta, strip=copy(r.strip) if r.strip else None,
                       before=tuple(shifted(e, delta) for e in r.before if start <= ownership(e) < end),
                       previous=piece(r.previous, a, b, delta))
    for a, b, to in segments:
        delta = 0 if to == a else to-a
        out += [x for r in ranges if (x := piece(r, a, b, delta))]
    return tuple(out)


class Structure:
    @property
    def bpm(self):
        return self.song.bpm

    @bpm.setter
    def bpm(self, value):
        if not np.isfinite(value) or not 10 <= value <= 400:
            raise ValueError('Use a tempo from 10 to 400 BPM')
        if value != self.song.bpm:
            timed = [f'{n}: {k}' for n, x in [*self.strips.items(), ('master', self.master)]
                     for k, fx in x.effects.items() if getattr(fx, 'recipe', ('',))[0] == 'delay']
            self.song.bpm = value
            if timed:
                from project import say
                say(f"The notes follow {value:g} BPM. These echoes keep their old time, set them again: {', '.join(timed)}")

    @property
    def key(self):
        return self.song.key

    @key.setter
    def key(self, value):
        if value != self.song.key and any(e.key is not None for e in self.song.events):
            raise ValueError('The written notes would not follow. s.transpose(semitones) moves notes and key together. '
                             'Only to read new degrees differently: s.song.modulate(key)')
        self.song.modulate(value)

    @property
    def beats_per_bar(self):
        return self.song.beats_per_bar

    @property
    def bars(self):
        """Length of the written song in whole bars."""
        last = max((max(e.beat+1e-6, e.beat+(e.duration or 0) if e.key is not None else 0)
                    for e in self.song.events if e.part not in self.removed), default=0)
        return max(1, ceil(last/self.song.beats_per_bar-1e-6))

    def _rebuild(self, segments, parts):
        self._settle()
        events = []
        for e in self.song.events:
            if e.part not in parts:
                events.append(e)
                continue
            for a, b, to in segments:
                if a <= ownership(e) < b:
                    events.append(shifted(e, to-a) if to != a else e)
        # Stage everything first, so an error leaves the song as it was.
        plan = {}
        for name in parts:
            strip = self.strips.get(name)
            if strip:
                lines = {k: _moves(m, segments, strip.pan if k == 'pan' else automation.CONTROLS[k][2],
                                   k in ('lowpass', 'highpass')) for k, m in strip.automation.items()}
                plan[name] = _ranges(strip.ranges, segments), {k: m for k, m in lines.items() if m}
        self.song.events = events
        for name, (ranges, lines) in plan.items():
            self.strips[name].ranges, self.strips[name].automation = ranges, lines
        self._rekeep(parts)

    def _names(self, parts):
        if parts is None:
            return [n for n in dict.fromkeys([*self.strips, *(e.part for e in self.song.events)]) if n not in self.removed]
        parts = [parts] if isinstance(parts, str) else list(parts)
        for name in parts:
            self[name]
        return parts

    def _whole(self, bar, bars):
        if not np.isfinite([bar, bars]).all() or bar < 0 or bars <= 0:
            raise ValueError('Use a nonnegative start bar (the first is 0) and a positive number of bars')
        return self._span(bar, bars)

    def copy(self, bar, *, bars=1, to=None, repeats=1, parts=None, replace=False):
        """Repeat bars with their notes, bar-limited sounds and automation. By default right after themselves."""
        a, b = self._whole(bar, bars)
        if type(repeats) is not int or repeats < 1:
            raise ValueError('repeats must be a positive whole number')
        names = self._names(parts)
        to = bar+bars if to is None else to
        c, d = self._whole(to, bars*repeats)
        if a < d and c < b:
            raise ValueError(f'Bars {to:g}..{to+bars*repeats-1:g} overlap the source {bar:g}..{bar+bars-1:g}')
        if not any(e.part in names and a <= ownership(e) < b for e in self.song.events):
            raise ValueError(f'No notes start in bars {bar:g}..{bar+bars-1:g}. The song has bars 0..{self.bars-1}')
        busy = {}
        for e in self.song.events:
            if e.part in names and c <= ownership(e) < d:
                busy[e.part] = busy.get(e.part, 0)+1
        if busy and not replace:
            raise ValueError(f"Bars {to:g}..{to+bars*repeats-1:g} already have notes ({', '.join(busy)}). "
                             f's.copy(..., replace=True) overwrites them, s.insert({to:g}, bars={bars*repeats:g}) makes room first')
        for name in names:
            strip = self.strips.get(name)
            if name in busy:
                self._hold(name, 'notes')
            if strip and any(c <= m[0][0] < d for moves in strip.automation.values() for m in moves):
                self._hold(name, 'mix')
            if strip and any(r.start < d and c < r.end for r in strip.ranges):
                self._hold(name, 'sound')
        self._rebuild([(-inf, c, -inf), *((a, b, c+i*(b-a)) for i in range(repeats)), (d, inf, d)], names)
        return self

    def insert(self, bar, *, bars=1):
        """Open empty bars before this one. Everything later moves back."""
        a, b = self._whole(bar, bars)
        self._rebuild([(-inf, a, -inf), (a, inf, b)], self._names(None))
        return self

    def cut(self, bar, *, bars=1):
        """Delete whole bars from every part and close the gap."""
        a, b = self._whole(bar, bars)
        for e in self.song.events:
            if a <= ownership(e) < b:
                self._hold(e.part, 'notes')
        self._rebuild([(-inf, a, -inf), (b, inf, a)], self._names(None))
        return self

    def transpose(self, semitones, *parts, bar=None, bars=None):
        """Move pitched parts by semitones. Without names the whole song moves with its key."""
        if type(semitones) is not int:
            raise ValueError('Use whole semitones, 12 is an octave')
        from loops import Loop
        names = [n for n in self._names(parts or None) if n in self.strips and callable(self.strips[n].source)]
        loops = [n for n in names if isinstance(self.strips[n].source, Loop)]
        names = [n for n in names if n not in loops]
        if loops and parts:
            for name in loops:  # A loop changes pitch itself. Its notes are places in the recording.
                self.swap(name, self.strips[name].source.transposed(semitones), bar=bar, bars=bars if bar is None else bars or 1)
            if not names:
                return self
        elif loops:
            from project import say
            say(f"Loops keep their pitch: {', '.join(loops)}. If one carries the harmony: s.transpose({semitones}, {loops[0]!r})")
        if not names:
            raise ValueError('No pitched parts to transpose')
        a, b = (-inf, inf) if bar is None and bars is None else self._whole(bar or 0, bars or 1)
        for name in names:
            self._hold(name, 'notes')
        chosen = {}
        for e in self.song.events:
            if e.part in names and a <= ownership(e) < b:
                accepts(self.strips[e.part].player(e).source, e.part, e.beat, e.key+semitones, e.gain)
                chosen[e] = replace(e, key=e.key+semitones)
        self.song.events = [chosen.get(e, e) for e in self.song.events]
        if a == -inf:
            def moved(r):
                return r and replace(r, before=tuple(replace(e, key=e.key+semitones) for e in r.before), previous=moved(r.previous))
            for name in names:
                self.strips[name].ranges = tuple(moved(r) for r in self.strips[name].ranges)
            if not parts and self.song.key:
                root, _, mode = self.song.key.partition(' ')
                self.song.modulate(f'{_KEYS[int(absolute(root+"4")+semitones)%12]} {mode}'.strip())
        return self

    def swing(self, amount, *parts, grid=.5):
        """Delay every second eighth (grid=.25 for sixteenths). .5 is straight, .58 light, .67 triplets.

        A setting, not an edit: call it again to change it. Later notes swing too."""
        if not .5 <= amount <= .75:
            guess = f' Did you mean {amount/100:g}?' if 50 <= amount <= 75 else ''
            raise ValueError(f'Use .5 (straight) to .75. .58 is light, .67 is a triplet feel.{guess}')
        if grid not in (.25, .5, 1):
            raise ValueError('Use grid=.5 for eighths or .25 for sixteenths')
        names = self._names(parts or None)
        for name in names:
            if name in self.strips and self.strips[name].swing != (amount, grid):
                self._hold(name, 'notes')
        for name in names:
            if name in self.strips:
                self.strips[name].swing = (float(amount), float(grid))
        return self
