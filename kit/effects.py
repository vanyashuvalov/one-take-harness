"""Ready effects for strips and the master. song.json rebuilds every one of them from its settings.

A new song has one default: the soft clipper at the end of the master, s.master.set(clip=False) removes it."""
from copy import copy
from numbers import Real
import numpy as np
from scipy.signal import butter, sosfilt
import dsp
import hints
from music import SR, stereo


def _named(effect, kind, **params):
    """Let song.json rebuild the effect from its settings."""
    effect.recipe = kind,params
    return effect


def _inside(where, **limits):
    """Name the setting that is out of range, with the range."""
    for name, (value, low, high) in limits.items():
        if isinstance(value, bool) or not isinstance(value, Real) or not low <= value <= high:
            raise ValueError(f'{where}: {name} is {low:g} to {high:g}. Got {value!r}')


def _filter(hz, mode, order):
    sos = butter(order,hz,btype=mode,fs=SR,output='sos')
    return _named(lambda x: sosfilt(sos,x,axis=0).astype('float32'),mode,hz=hz,order=order)


def lowpass(hz, order=2):
    return _filter(hz,'lowpass',order)


def highpass(hz, order=2):
    return _filter(hz,'highpass',order)


def _bands(where, bands):
    if len(bands) and isinstance(bands[0], Real):
        bands = [bands]  # One band without the outer list.
    out = []
    for band in bands:
        if len(band) not in (2, 3):
            raise ValueError(f'{where} is (hz, db) or (hz, db, q). Got {band!r}')
        hz, db, q = *band, *(1.,)[:3-len(band)]
        _inside(where, hz=(hz, 10, 20000), db=(db, -48, 24), q=(q, .1, 40))
        out.append([hz, db, q])
    return out


@hints.explained
def eq(*, low_cut=None, high_cut=None, bells=(), low_shelf=(), high_shelf=()):
    """eq(low_cut=35, bells=[(300, -3), (2500, 2, .8)], high_shelf=(8000, 1.5)). Bands are (hz, db[, q])."""
    from pedalboard import HighShelfFilter, LowShelfFilter, PeakFilter
    from desk import chain
    rows = [(cls, _bands(f'eq {name}', value or ())) for name, cls, value in (
        ('low_shelf', LowShelfFilter, low_shelf), ('bells', PeakFilter, bells), ('high_shelf', HighShelfFilter, high_shelf))]
    steps = [cut(hz) for cut, hz in ((highpass, low_cut), (lowpass, high_cut)) if hz is not None]
    plugins = [cls(cutoff_frequency_hz=hz, gain_db=db, q=q) for cls, bands in rows for hz, db, q in bands]
    steps += [chain(*plugins)] if plugins else []

    def run(x):
        for step in steps:
            x = step(x)
        return x
    shelf = {name: tuple(bands[0]) if len(bands) == 1 else bands for name, (_, bands) in zip(('low_shelf', '', 'high_shelf'), rows)}
    return _named(run, 'eq', low_cut=low_cut, high_cut=high_cut, bells=rows[1][1],
                  low_shelf=shelf['low_shelf'], high_shelf=shelf['high_shelf'])


@hints.explained
def compress(*, threshold_db=-18, ratio=4, attack_ms=10, release_ms=120, gain_db=0, mix=1.):
    """Even out a part. gain_db restores the level afterwards, mix below 1 blends in the dry sound."""
    from pedalboard import Compressor
    from desk import chain
    _inside('compress', threshold_db=(threshold_db, -80, 0), ratio=(ratio, 1, 100), attack_ms=(attack_ms, .01, 1000),
            release_ms=(release_ms, 1, 5000), gain_db=(gain_db, -24, 24), mix=(mix, 0, 1))
    run = chain(Compressor(threshold_db, ratio, attack_ms, release_ms))
    return _named(lambda x: (1-mix)*x+mix*10**(gain_db/20)*run(x), 'compress', threshold_db=threshold_db, ratio=ratio,
                  attack_ms=attack_ms, release_ms=release_ms, gain_db=gain_db, mix=mix)


@hints.explained
def limit(*, ceiling_db=-1, gain_db=0, release_ms=100):
    """Hold peaks under ceiling_db with a short look-ahead. gain_db pushes into it."""
    from pedalboard import BrickwallLimiter
    from desk import chain
    _inside('limit', ceiling_db=(ceiling_db, -40, 0), gain_db=(gain_db, -24, 24), release_ms=(release_ms, 1, 5000))
    run = chain(BrickwallLimiter(ceiling_db=ceiling_db, release_ms=release_ms))
    return _named(lambda x: run(x*10**(gain_db/20)), 'limit', ceiling_db=ceiling_db, gain_db=gain_db, release_ms=release_ms)


@hints.explained
def chorus(*, rate_hz=.8, depth=.25, mix=.4):
    from pedalboard import Chorus
    from desk import chain
    _inside('chorus', rate_hz=(rate_hz, .01, 20), depth=(depth, 0, 1), mix=(mix, 0, 1))
    return _named(chain(Chorus(rate_hz=rate_hz, depth=depth, mix=mix)), 'chorus', rate_hz=rate_hz, depth=depth, mix=mix)


@hints.explained
def phaser(*, rate_hz=.4, depth=.5, feedback=.2, mix=.5):
    from pedalboard import Phaser
    from desk import chain
    _inside('phaser', rate_hz=(rate_hz, .01, 20), depth=(depth, 0, 1), feedback=(feedback, 0, .95), mix=(mix, 0, 1))
    return _named(chain(Phaser(rate_hz=rate_hz, depth=depth, feedback=feedback, mix=mix)),
                  'phaser', rate_hz=rate_hz, depth=depth, feedback=feedback, mix=mix)


@hints.explained
def crush(*, bits=8, rate_hz=SR, mix=1.):
    """Lo-fi: fewer levels (bits) and a lower sample rate (rate_hz)."""
    _inside('crush', bits=(bits, 1, 24), rate_hz=(rate_hz, 100, SR), mix=(mix, 0, 1))
    steps = 2**(bits-1)

    def run(x):
        held = np.ceil(np.floor(np.arange(len(x))*rate_hz/SR)*SR/rate_hz).astype(int)
        return ((1-mix)*x+mix*np.round(x[np.minimum(held, len(x)-1)]*steps)/steps).astype('float32')
    return _named(run, 'crush', bits=bits, rate_hz=rate_hz, mix=mix)


@hints.explained
def width(amount):
    """0 is mono, 1 is unchanged, 2 doubles the sides. A mono sound has no sides to widen."""
    _inside('width', amount=(amount, 0, 3))

    def run(x):
        middle = x.mean(axis=1, keepdims=True)
        return (middle+(x-middle)*amount).astype('float32')
    return _named(run, 'width', amount=amount)


@hints.explained
def tape(amount=.4, *, tone=.5):
    """Warm tape colour. amount 0 to 1, tone below .5 is darker and above is brighter."""
    _inside('tape', amount=(amount, 0, 1), tone=(tone, 0, 1))
    return _named(lambda x: dsp.tape(x, amount, tone), 'tape', amount=amount, tone=tone)


@hints.explained
def saturate(drive, *, mix=1., clean=True):
    """Add harmonics. 1 is soft, 4 is heavy. The level stays close, so compare the tone and not the loudness.

    clean=False is the plain curve of songs saved with 1.2 or earlier: louder and with fold-back noise."""
    _inside('saturate', drive=(drive, .01, 100), mix=(mix, 0, 1))
    if clean:
        return _named(lambda x: (1-mix)*x+mix*dsp.saturate(x, drive), 'saturate', drive=drive, mix=mix, clean=True)
    return _named(lambda x: (1-mix)*x+mix*np.tanh(x*drive),'saturate',drive=drive,mix=mix)


@hints.explained
def reverb(*, size, mix, damping=.5, width=1.):
    from pedalboard import Reverb
    from desk import chain
    if not all(0 <= x <= 1 for x in (size,mix,damping,width)):
        raise ValueError('Use reverb controls in [0,1]')
    return _named(chain(Reverb(room_size=size,damping=damping,width=width,wet_level=mix,dry_level=1-mix)),
                  'reverb',size=size,mix=mix,damping=damping,width=width)


@hints.explained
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


# Everything song.json can rebuild by name.
READY = dict(eq=eq, compress=compress, limit=limit, saturate=saturate, tape=tape, reverb=reverb, delay=delay,
             lowpass=lowpass, highpass=highpass, chorus=chorus, phaser=phaser, crush=crush, width=width)


def load(kind, values):
    if kind == 'saturate':
        values = {'clean': False, **values}  # Songs from 1.2 and earlier keep their sound.
    return READY[kind](**values)


class Master:
    """The whole mix: effects in order, gain_db, the ending fade, then the soft clipper."""
    def __init__(self):
        self.clip = True
        self.loss = np.zeros(0)  # What the clipper took in the last render, dB per tenth of a second.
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

    @property
    def clip(self):
        return self._clip

    @clip.setter
    def clip(self, value):
        if not isinstance(value, (bool, np.bool_)):
            raise ValueError(f's.master clip is True or False. Got {value!r}. Drive it harder or softer with gain_db')
        self._clip = bool(value)

    def set(self, *, gain_db=None, clip=None):
        """Trim the whole mix after its effects, 0 dB is unchanged. clip=False removes the soft clipper."""
        if gain_db is not None:
            self.gain_db = gain_db
        if clip is not None:
            self.clip = clip
        return self

    def branch(self):
        out = copy(self)
        out.effects = self.effects.copy()
        out.bypass = self.bypass.copy()
        return out

    def fx(self, name, effect=None, *, bypass=False, **options):
        if options or (effect is None and not callable(name) and name not in self.effects):
            raise hints.effect(name, options, 's.master', self.effects)
        if callable(name) and effect is None:
            effect, name = name, f'insert-{len(self.effects)+1}'
            while name in self.effects:
                name += '+'
        if effect is None:
            self.effects.pop(name)
        elif callable(effect):
            self.effects[name] = effect
            hints.own_code(name, effect, 's.master')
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
        self.loss = np.zeros(0)
        if self._clip:
            y, before = dsp.softclip(y), y
            self.loss = dsp.loss(before, y)
        return y


hints.guard(Master, settable={'effects', 'bypass', 'fade_seconds', 'gain_db', 'clip', 'loss'})
