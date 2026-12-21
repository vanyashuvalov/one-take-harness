"""Small editable audio timeline. Positions and durations in beats. Samples are stereo float arrays."""
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from math import gcd, ceil
from fractions import Fraction

SR = 44100


def stereo(x):
    a = np.asarray(x, dtype=np.float32)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2 or a.shape[1] not in (1, 2):
        raise ValueError('Use (frames,) or (frames, 1 or 2)')
    return np.broadcast_to(a, (len(a), 2))


@lru_cache(maxsize=96)
def load(path):
    x, sr = sf.read(path, dtype='float32')
    if sr != SR:
        d = gcd(sr, SR)
        x = resample_poly(x, SR//d, sr//d, axis=0)
    return stereo(x)


def playback(x, rate, frames=None):
    """Band-limited tape speed for both pitched samples and plain hits."""
    if not np.isfinite(rate) or not 1/4096 <= rate <= 4096:
        raise ValueError('Playback rate must be finite and between 1/4096 and 4096')
    n = ceil(len(x)/rate) if frames is None else frames
    if n<=0 or not len(x):
        return x[:0]
    if rate == 1:
        return x[:n]
    # A bounded polyphase filter rejects frequencies that would fold back into
    # the audible range. Preserve the original clock and leave FIR lookahead.
    ratio = Fraction(1/float(rate)).limit_denominator(2048)
    if not ratio.numerator:
        ratio = Fraction(1, round(rate))
    count = min(len(x),ceil((n+16)*max(1,rate)))
    y = resample_poly(x[:count],ratio.numerator,ratio.denominator,
                      axis=0,window=('kaiser',9.0))
    if len(y)<n:
        y = np.pad(y,((0,n-len(y)),(0,0)))
    return y[:n]


@dataclass(frozen=True, eq=False)
class Event:
    part: str
    beat: float
    source: object
    gain: float
    pan: float
    duration: float | None
    offset: float
    rate: float
    key: float | None = None


class Song:
    def __init__(self, bpm):
        self.bpm = bpm
        self.events = []

    def frames(self, beats):
        return round(beats*60*SR/self.bpm)

    def sample(self, part, beat, source, gain=1., pan=0., duration=None, offset=0., rate=1.):
        e = Event(part, beat, source, gain, pan, duration, offset, rate)
        self.events.append(e)
        return e

    def note(self, part, beat, key, duration, synth, gain=1., pan=0.):
        e = Event(part, beat, synth, gain, pan, duration, 0., 1., key)
        self.events.append(e)
        return e

    def region(self, start, end, part=None):
        # Select by onset. A boundary belongs only to the next region.
        return [e for e in self.events if start <= e.beat < end and (part is None or e.part == part)]

    def inspect(self, start, end, part=None, limit=12):
        seq = sorted(self.region(start, end, part), key=lambda e: e.beat)
        return len(seq), [(e.part, e.beat, e.key, e.duration, e.gain) for e in seq[:limit]]

    def edit(self, selection, fn):
        # Selection refers to this snapshot. A callback returning None removes the event.
        selected = set(selection)
        self.events = [v for e in self.events if (v := fn(e) if e in selected else e) is not None]

    def copy(self, start, end, to, part=None):
        self.events.extend([replace(e, beat=e.beat+to-start) for e in self.region(start,end,part)])

    def render(self, end, start=0, part=None):
        out = np.zeros((self.frames(end)-self.frames(start), 2), np.float32)
        for e in self.events:
            if e.beat >= end or (part is not None and e.part != part):
                continue
            i = self.frames(e.beat)-self.frames(start)
            if e.key is not None:
                x = stereo(e.source(440*2**((e.key-69)/12), e.duration*60/self.bpm, SR))
            else:
                x = load(e.source) if isinstance(e.source, (str,Path)) else stereo(e.source)
                x = x[round(e.offset*SR):]
                if e.rate <= 0:
                    raise ValueError('rate must be positive')
                if e.duration is not None:
                    x = x[:round(self.frames(e.duration)*e.rate)]
                if e.rate != 1 and len(x):
                    x = playback(x,e.rate)
                if e.duration is not None:
                    x = x[:self.frames(e.duration)].copy()
                    n = min(len(x), 64)
                    if n:
                        x[-n:] *= np.linspace(1,0,n)[:,None]
            # Include tails that originated before the preview. Never wrap negative onsets.
            a, b = max(0,-i), min(len(x),len(out)-i)
            if b > a:
                pan = np.clip(e.pan,-1,1)
                out[i+a:i+b] += x[a:b] * (e.gain*np.sqrt([1-pan,1+pan]))
        return out
