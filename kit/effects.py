"""Optional processors for strips and the master. No automatic gain or signal chain."""
from copy import copy
from numbers import Real
import numpy as np
from scipy.signal import butter, sosfilt
from music import SR, stereo


def _named(effect, kind, **params):
    """Let song.json rebuild the effect from its settings."""
    effect.recipe = kind,params
    return effect


def _filter(hz, mode, order):
    sos = butter(order,hz,btype=mode,fs=SR,output='sos')
    return _named(lambda x: sosfilt(sos,x,axis=0).astype('float32'),mode,hz=hz,order=order)


def lowpass(hz, order=2):
    return _filter(hz,'lowpass',order)


def highpass(hz, order=2):
    return _filter(hz,'highpass',order)


def saturate(drive, *, mix=1.):
    if not np.isfinite(drive) or drive<=0 or not 0<=mix<=1:
        raise ValueError('Use positive drive and mix in [0,1]')
    return _named(lambda x: (1-mix)*x+mix*np.tanh(x*drive),'saturate',drive=drive,mix=mix)


def reverb(*, size, mix, damping=.5, width=1.):
    from pedalboard import Reverb
    from desk import chain
    if not all(0 <= x <= 1 for x in (size,mix,damping,width)):
        raise ValueError('Use reverb controls in [0,1]')
    return _named(chain(Reverb(room_size=size,damping=damping,width=width,wet_level=mix,dry_level=1-mix)),
                  'reverb',size=size,mix=mix,damping=damping,width=width)


def delay(*, seconds=None, beats=None, bpm=None, feedback=0., mix):
    from pedalboard import Delay
    from desk import chain
    if (seconds is None)==(beats is None) or (beats is not None and not (bpm and bpm>0)):
        raise ValueError('Supply seconds or beats with bpm')
    length = seconds if seconds is not None else beats*60/bpm
    if not np.isfinite(length) or length<=0 or not 0<=feedback<1 or not 0<=mix<=1:
        raise ValueError('Use positive delay, mix in [0,1] and feedback in [0,1)')
    return _named(chain(Delay(delay_seconds=length,feedback=feedback,mix=mix)),
                  'delay',seconds=length,feedback=feedback,mix=mix)


class Master:
    def __init__(self):
        self.effects = {}
        self.bypass = set()
        self.fade_seconds = 0.
        self._gain_db = 0.

    @property
    def gain_db(self):
        return self._gain_db

    @gain_db.setter
    def gain_db(self, value):
        if isinstance(value, bool) or not isinstance(value, Real) or not -120 <= value <= 24:
            raise ValueError(f's.master gain_db is decibels from -120 to 24, 0 is unchanged. Got {value!r}')
        self._gain_db = float(value)

    def set(self, *, gain_db):
        """Trim the whole mix after its effects. 0 dB is unchanged."""
        self.gain_db = gain_db
        return self

    def branch(self):
        out = copy(self)
        out.effects = self.effects.copy()
        out.bypass = self.bypass.copy()
        return out

    def fx(self, name, effect=None, *, bypass=False, **options):
        if options or (effect is None and not callable(name) and name not in self.effects):
            import hints
            raise hints.effect(name, options, 's.master', self.effects)
        if callable(name) and effect is None:
            effect, name = name, f'insert-{len(self.effects)+1}'
            while name in self.effects:
                name += '+'
        if effect is None:
            self.effects.pop(name)
        elif callable(effect):
            self.effects[name] = effect
        else:
            raise TypeError('Use a stereo processor')
        self.bypass.discard(name)
        if bypass and effect is not None:
            self.bypass.add(name)
        return self

    def fade_out(self, seconds):
        if not np.isfinite(seconds) or seconds<0:
            raise ValueError('Use a nonnegative fade length in seconds')
        self.fade_seconds = seconds
        return self

    def process(self, raw, *, final=False):
        y = raw
        for name,fn in self.effects.items():
            if name not in self.bypass:
                y = stereo(fn(y))
                if y.shape != raw.shape:
                    raise ValueError(f'Master effect {name} changed the length')
        if self._gain_db:
            y = y*10**(self._gain_db/20)
        # A listening window is not the ending. Only a final print gets the requested fade.
        n = min(len(y),round(self.fade_seconds*SR)) if final else 0
        if n:
            y = y.copy()
            y[-n:] *= np.linspace(1.,0.,n)[:,None] if n>1 else 0.
        return y


import hints
hints.guard(Master, settable={'effects', 'bypass', 'fade_seconds', 'gain_db'})
