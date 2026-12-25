"""A recorded loop as an instrument. A note says where in the loop to start instead of a pitch.

(0, 0, 16) plays it from its beginning for 16 beats, (2, 4.5, .5) plays half a beat from its beat 4.5."""
from collections import OrderedDict
from hashlib import blake2b
from pathlib import Path
import re

import numpy as np

from music import SR, load, playback, stereo

FITS = ('stretch', 'hits', 'speed', 'free')
_LEAD = round(.002*SR)   # Heard before a hit, so its first edge survives.
_NEAR = .045             # A cut this close to a hit moves onto it, in seconds.
_SEAM = round(.06*SR)    # A free texture crossfades into itself.
_CLOSE = .003            # Below 5 cents plain playback beats a stretcher.


def onsets(x, sr=SR):
    """Frames where a new hit begins and its share of energy below 150, 150-2500 and above 2500 Hz."""
    mono = x.mean(1)
    hop, size = 128, 1024
    if len(mono) < 2*size:
        return []
    ahead = 8  # Silent frames before the start, so a hit on the first sample counts.
    padded = np.pad(mono, (size//2+ahead*hop, size))
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop]
    spectra = np.abs(np.fft.rfft(frames*np.hanning(size).astype('float32'), axis=1))
    level = np.log1p(1000*spectra/max(spectra.max(), 1e-9))
    rise = np.maximum(level[3:]-level[:-3], 0).sum(1)
    rise = np.pad(rise, (3, 0))
    if rise.max() <= 0:
        return []
    wide = round(.1*sr/hop)
    around = np.lib.stride_tricks.sliding_window_view(np.pad(rise, wide, mode='edge'), 2*wide+1)
    floor = np.median(around, axis=1)+.12*np.percentile(rise, 99)
    near = round(.035*sr/hop)
    top = np.lib.stride_tricks.sliding_window_view(np.pad(rise, near), 2*near+1).max(1)
    env = np.abs(x).max(1)
    out = []
    for i in np.flatnonzero((rise == top) & (rise > floor))-ahead:
        # The frame is 23 ms wide. Find the steepest rise of the waveform itself inside it.
        a, b = max(0, i*hop-round(.02*sr)), min(len(env), max(0, i*hop)+round(.02*sr))
        step = 44
        block = env[a:a+(b-a)//step*step].reshape(-1, step).max(1)
        if len(block) < 3:
            continue
        at = a+int(np.argmax(np.diff(block, prepend=0 if a == 0 else block[0])))*step
        if out and at-out[-1][0] < .03*sr:
            continue
        part = np.abs(np.fft.rfft(mono[at:at+round(.06*sr)], 4096))**2
        hz = np.fft.rfftfreq(4096, 1/sr)
        share = [part[(hz >= lo) & (hz < hi)].sum()/max(part.sum(), 1e-20) for lo, hi in ((0, 150), (150, 2500), (2500, sr))]
        out.append((at, share))
    return out


def _named_bpm(source):
    """A tempo written in the file name, such as 'Break 165 BPM.wav'. Nothing is estimated."""
    if not isinstance(source, (str, Path)):
        return None
    path = Path(source).resolve()
    names = [path.name]
    if path.parts[-3:-1] == ('.soundbox', 'audio'):  # Stored under its digest, the title has the original name.
        from soundbox import SoundBox
        names.append(SoundBox(path.parents[2]).title(path.stem))
    for name in names:
        found = re.search(r'(?<!\d)(\d{2,3}(?:\.\d+)?)[ _-]*bpm', name, re.I) or re.search(r'bpm[ _-]*(\d{2,3}(?:\.\d+)?)(?!\d)', name, re.I)
        if found and 40 <= float(found[1]) <= 260:
            return float(found[1])
    return None


class Loop:
    modes = ('poly',)

    def __init__(self, source, beats, bpm, start, fit, semitones):
        self.sample_path = source if isinstance(source, (str, Path)) else None
        self.samples = None if self.sample_path is not None else stereo(source)
        self.beats, self.bpm, self.start, self.fit, self.semitones = beats, bpm, start, fit, semitones
        self.recipe = dict(beats=beats, bpm=bpm, start=start, fit=fit, semitones=semitones)
        self._ready = OrderedDict()
        self._cuts = None

    def with_sample(self, path):
        return Loop(path, **self.recipe)

    def transposed(self, semitones):
        if self.fit in ('speed', 'hits'):
            raise ValueError("fit='speed' and 'hits' play the recording's own pitch. Use fit='stretch' to choose it")
        source = self.samples if self.sample_path is None else self.sample_path
        return Loop(source, **{**self.recipe, 'semitones': self.semitones+semitones})

    def _audio(self):
        x = load(self.sample_path) if self.samples is None else self.samples
        return x[round(self.start*SR):]

    def cuts(self):
        """Hits of the recording: (beat in the loop, shares of low, middle and high energy)."""
        if self._cuts is None:
            if self.fit == 'free':
                self._cuts = []
            else:
                beat = 60*SR/self.bpm
                body = self._audio()[:round(self.beats*beat)]
                self._cuts = [(at/beat, share) for at, share in onsets(np.ascontiguousarray(body))]
        return self._cuts

    def notes(self):
        """Pitch classes that carry the loop, the strongest first. Empty for drums and noise."""
        size = round(self.beats*60*SR/self.bpm)
        mono = self._audio()[:size].mean(1)
        if len(mono) < 32768:
            return []
        frames = np.lib.stride_tricks.sliding_window_view(mono, 8192)[::2048]
        power = np.abs(np.fft.rfft(frames*np.hanning(8192).astype('float32'), axis=1))
        hz = np.fft.rfftfreq(8192, 1/SR)
        use = (hz >= 130) & (hz <= 1500)
        power = power[:, use]
        hz = hz[use]
        # A note is steady in time and narrow in pitch, a drum hit is brief and wide.
        held = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(power, ((3, 3), (0, 0)), mode='edge'), 7, axis=0), axis=2)
        wide = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(power, ((0, 0), (10, 10)), mode='edge'), 21, axis=1), axis=2)
        clear = np.where(held > 3*wide, held, 0).sum(0)
        if clear.sum() < .12*power.sum():
            return []
        keys = np.round(69+12*np.log2(np.maximum(hz, 1)/440)).astype(int) % 12
        share = np.bincount(keys, weights=clear, minlength=12)/clear.sum()
        shift = self.semitones if float(self.semitones).is_integer() else 0
        names = 'C C# D Eb E F F# G Ab A Bb B'.split()
        return [names[(i+int(shift)) % 12] for i in np.argsort(-share)[:5] if share[i] >= .07]

    def describe(self, bpm=None):
        if self.fit == 'free':
            return f'{len(self._audio())/SR:.1f} s at its own pace, repeats without a seam. (0, 0, 32) plays it for 32 beats'
        change = bpm/self.bpm-1 if bpm else 0
        text = f'{self.beats:g} beats at {self.bpm:.4g} BPM'
        if abs(change) >= _CLOSE:
            text += ', '+dict(speed='sped up like a turntable', hits='hits moved', stretch='stretched')[self.fit]+f' {change:+.0%}'
        if abs(change) > .3:
            text += (f'. That is a lot. Are {self.beats:g} beats right? Twice as many would make it {2*self.bpm:.4g} BPM, '
                     f'half {self.bpm/2:.4g}. Double or half time on purpose is fine')
        rest = len(self._audio())/(60*SR/self.bpm)-self.beats
        if rest >= 4:
            text += f'. The recording goes on for {rest:.0f} more beats, start= takes another passage'
        found = self.cuts()
        if found:
            names = ('low', 'mid', 'high')
            shown = ', '.join(f'{b:.2f}'.rstrip('0').rstrip('.')+' '+names[int(np.argmax(s))] for b, s in found[:32])
            text += f'. Hits at beat: {shown}'+(f' and {len(found)-32} more' if len(found) > 32 else '')
        if notes := self.notes():
            text += f". Strongest notes: {' '.join(notes)}. Fit bass and chords to them, or move the loop with semitones="
        return text+f'. (0, 0, {self.beats:g}) plays it once, (2, {min(1, self.beats/2):g}, .5) a piece from beat {min(1, self.beats/2):g}'

    def __repr__(self):
        return 'Loop: '+self.describe()

    def __call__(self, hz, seconds, sr):
        raise ValueError('A loop follows the song clock. Put it on a part: s.add("break", loop(path, bars=4)), '
                         'then s.bar(0).phrase("break", [(0, 0, 16)])')

    def check_note(self, part, beat, key, gain):
        end = np.inf if self.fit == 'free' else self.beats
        if not 0 <= key < end:
            raise ValueError(f'{part} at beat {beat:g}: it plays a loop, so the second value is the beat inside the loop to start '
                             f'from, 0 to {end:g}, not a pitch. Got {key:g}')

    def cache_key(self):
        data = self._audio() if self.sample_path is None else None
        name = blake2b(data.tobytes(), digest_size=16).hexdigest() if data is not None else str(self.sample_path)
        return ('loop-1', name, *self.recipe.values())

    def _fitted(self, bpm):
        """The loop at the song's tempo and what rings after its last beat."""
        if bpm in self._ready:
            self._ready.move_to_end(bpm)
            return self._ready[bpm]
        x = self._audio()
        if self.fit == 'free':
            if self.semitones:
                from pedalboard import time_stretch
                x = time_stretch(np.ascontiguousarray(x.T), SR, pitch_shift_in_semitones=self.semitones).T
            seam = min(_SEAM, len(x)//4)
            up = np.sin(np.linspace(0, np.pi/2, seam, dtype='float32'))[:, None]
            body = x[:len(x)-seam].copy()
            body[:seam] = body[:seam]*up+x[len(x)-seam:]*up[::-1]
            out = body, x[:0]
        else:
            rate = bpm/self.bpm
            size, want = round(self.beats*60*SR/self.bpm), round(self.beats*60*SR/bpm)
            if self.fit == 'hits':
                y = self._replayed(x, bpm, size, want)
            elif self.fit == 'speed' or abs(rate-1) < _CLOSE and not self.semitones:
                y = x if rate == 1 else playback(np.ascontiguousarray(x), rate)
            else:
                from pedalboard import time_stretch
                y = time_stretch(np.ascontiguousarray(x.T), SR, stretch_factor=rate, pitch_shift_in_semitones=self.semitones).T
            if len(x) < size:  # An encoder may trim the last milliseconds.
                y = np.pad(y, ((0, max(0, want-len(y))), (0, 0)))
            tail = y[want:want+2*SR].copy()
            if len(tail):
                tail *= np.linspace(1, 0, len(tail), dtype='float32')[:, None]
            out = y[:want], tail
        self._ready[bpm] = out
        while len(self._ready) > 3:
            self._ready.popitem(last=False)
        return out

    def _replayed(self, x, bpm, size, want):
        """Every hit exactly as recorded, moved to its place at the new tempo. Nothing is stretched."""
        old, new = 60*SR/self.bpm, 60*SR/bpm
        marks = [0., *(b for b, _ in self.cuts() if b*min(old, new) > 2*_LEAD), self.beats]
        def frame(beat, unit):
            return round(beat*unit)-(_LEAD if 0 < beat < self.beats else 0)
        y = np.zeros((want, 2), 'float32')
        fade = _LEAD//2
        for a, b in zip(marks, marks[1:]):
            at, room = frame(a, new), frame(b, new)-frame(a, new)
            i, n = frame(a, old), frame(b, old)-frame(a, old)
            n = min(n, room)+fade
            piece = x[i:i+n].copy()
            if not len(piece):
                continue
            if a:
                piece[:fade] *= np.linspace(0, 1, len(piece[:fade]), dtype='float32')[:, None]
            # In a slower song the recording runs out before the next hit, so let it die away softly.
            end = min(len(piece), fade if n > room else round(.02*SR))
            piece[-end:] *= np.linspace(1, 0, end, dtype='float32')[:, None]
            _add(y, at, piece)
        return np.concatenate([y, x[size:]])

    def _edge(self, at, bpm):
        """Move a cut onto a hit played slightly early or late, so neither its attack nor its groove is lost."""
        at = at % self.beats
        if at < 1e-6:
            return 0.
        beats = np.array([b for b, _ in self.cuts()] or [np.inf])
        shift = beats[np.argmin(np.abs(beats-at))]-at-_LEAD*bpm/(60*SR)
        return float(shift) if abs(shift)*60/bpm <= _NEAR and at+shift > 0 else 0.

    def render_lane(self, song, notes, length, mode):
        if mode != 'poly':
            raise ValueError('A loop plays as written. Keep poly on the strip')
        out = np.zeros((length, 2), np.float32)
        body, tail = self._fitted(song.bpm)
        free = self.fit == 'free'
        size = len(body)
        cycle = size*song.bpm/(60*SR) if free else self.beats  # Beats until it starts over
        for n in notes:
            if n.gain == 0:
                continue
            self.check_note(n.part, n.beat, n.key, n.gain)
            pan = np.clip(n.pan, -1, 1)
            level = (n.gain*np.sqrt([1-pan, 1+pan])).astype('float32')
            early = 0. if free else self._edge(n.key, song.bpm)
            late = 0. if free else self._edge(n.key+n.duration, song.bpm)
            position, clock, stop = n.key % cycle+early, n.beat+early, n.beat+n.duration+late
            first = True
            while stop-clock > 1e-9:
                left = cycle-position
                last = clock+left >= stop-1e-9
                end = stop if last else clock+left
                a, b = song.frames(clock), song.frames(end)
                i = max(0, a-song.frames(clock-position))  # Pieces that follow each other join to the sample.
                fade = _SEAM if free else _LEAD//2
                extra = 0 if clock+left <= end+1e-9 else fade  # Fade out past the cut, where a next piece fades in.
                piece = body[i:i+b-a+extra]
                whole = last and abs(clock+left-stop) <= 1e-9  # Stopped exactly at its own end
                if first or last and not whole:
                    piece = piece.copy()
                if first and len(piece):
                    k = min(len(piece), fade)
                    if i or free:
                        piece[:k] *= np.linspace(0, 1, k, dtype='float32')[:, None]
                if last and not whole and len(piece):
                    k = min(len(piece), fade)
                    piece[-k:] *= np.linspace(1, 0, k, dtype='float32')[:, None]
                _add(out, a, piece*level)
                if len(tail) and (whole or not last):
                    _add(out, a+len(piece), tail*level)
                clock, position, first = end, 0., False
        return out


def _add(out, at, x):
    a, b = max(0, -at), min(len(x), len(out)-at)
    if b > a:
        out[at+a:at+b] += x[a:b]


def loop(source, bars=None, *, beats=None, bpm=None, start=0., fit='stretch', semitones=0):
    """Play a recorded loop in the song's tempo: s.add('break', loop(path, bars=4)).

    Then rows are (beat, beat inside the loop, length): (0, 0, 16) is four whole bars, longer notes repeat it.
    bars counts 4 beats each, use beats for other meters. bpm is the recording's own tempo, for a file that rings
    past its last bar or a passage from start seconds. fit='stretch' keeps the pitch, 'hits' moves every
    drum hit untouched, 'speed' changes pitch with tempo like a turntable, 'free' keeps its own pace for rain, vinyl noise and other sound without a pulse."""
    if fit not in FITS:
        raise ValueError("fit is 'stretch' (keeps pitch), 'hits' (drums, moves every hit untouched), 'speed' (like a turntable) or 'free' (no tempo)")
    if bars is not None and beats is not None:
        raise ValueError('Give bars or beats, not both')
    if not np.isfinite([start, semitones]).all() or start < 0 or abs(semitones) > 24:
        raise ValueError('start is in seconds from 0, semitones from -24 to 24')
    if fit in ('speed', 'hits') and semitones:
        raise ValueError("Only fit='stretch' and 'free' change pitch with semitones")
    x = load(source) if isinstance(source, (str, Path)) else stereo(source)
    seconds = len(x)/SR-start
    if seconds < .05 or not np.any(x[round(start*SR):]):
        raise ValueError('The recording is empty or silent from this start')
    if fit == 'free':
        if (bars, beats, bpm) != (None, None, None):
            raise ValueError("fit='free' ignores tempo, so leave out bars, beats and bpm")
        return Loop(source, None, None, float(start), fit, semitones)
    beats = bars*4 if bars is not None else beats
    for value in (beats, bpm):
        if value is not None and (isinstance(value, bool) or not np.isfinite(value) or value <= 0):
            raise ValueError('bars, beats and bpm are positive numbers')
    said = bpm
    if bpm is None:
        bpm = _named_bpm(source)
        # A name can be wrong, or count in half time. Then the given length decides.
        if bpm and beats and seconds*bpm/60 < beats-.1:
            bpm = None
    if bpm is None and beats is None:
        guesses = [f'bars={n} is {240*n/seconds:.4g} BPM' for n in (1, 2, 4, 8, 16) if 60 <= 240*n/seconds <= 200]
        raise ValueError(f'How long is this loop? It lasts {seconds:.2f} s: {", ".join(guesses) or "give beats=n"}. '
                         "Pass bars, or bpm if you know its tempo. For sound without a pulse use fit='free'")
    if bpm is None:
        bpm = 60*beats/seconds
    elif beats is None:
        count = seconds*bpm/60
        beats = 4*int((count+.15)//4) or round(count)
        if not beats:
            raise ValueError(f'At {bpm:g} BPM this recording lasts {count:.2f} beats. Give beats=')
    if seconds*bpm/60 < beats-.15:
        raise ValueError(f'{beats:g} beats at {bpm:g} BPM need {beats*60/bpm:.2f} s, the recording has {seconds:.2f} s'
                         + (f' from {start:g} s' if start else '')+('' if said else '. Pass its real bpm'))
    if not 30 <= bpm <= 300:
        raise ValueError(f'{beats:g} beats in {seconds:.2f} s would be {bpm:.4g} BPM. '
                         'Check the number of bars. For a passage of a longer recording also give its bpm and start in seconds')
    return Loop(source, float(beats), float(bpm), float(start), fit, semitones)
