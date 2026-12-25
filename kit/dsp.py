"""Waveshaping for effects.py: One Take Composer's soft clipper and tape curve. Call effects.py, not this file."""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy.signal import firwin, lfilter, resample_poly
from music import SR

# Shape at four times the rate, so new harmonics above 22 kHz are filtered instead of folding back.
_FIR = firwin(193, .25, window=('kaiser', 8.)).astype(np.float32)
_CHUNK, _PAD = 1 << 15, 64


def shape(x, curve, above=0.):
    """x plus only what the curve changes. Audio that stays under `above` comes back bit for bit."""
    x = np.asarray(x, np.float32)
    out = x.copy()

    def run(at):
        left, end = max(0, at-_PAD), min(len(x), at+_CHUNK)
        part = x[left:end+_PAD]
        if np.max(np.abs(part)) > above:
            up = resample_poly(part, 4, 1, axis=0, window=_FIR)
            change = resample_poly(curve(up)-up, 1, 4, axis=0, window=_FIR)
            out[at:end] += change[at-left:end-left]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(run, range(0, len(x), _CHUNK)))
    return out


def _shoulder(x):
    y = x.copy()
    loud = np.abs(x) > .5
    v = x[loud]
    over = np.abs(v)-.5
    driven = over*(1+3*over**2/(over**2+.09))
    y[loud] = np.copysign(.5+.4*np.tanh(driven/.4), v)
    return y


def softclip(x):
    """Quiet below -6 dBFS is untouched, louder peaks bend and settle near -0.9 dBFS."""
    y = shape(x, _shoulder, above=.45)
    size = np.abs(y)  # The filter can ring a little above the curve.
    return np.where(size > .95, np.sign(y)*(.95+.049*np.tanh((size-.95)/.049)), y).astype(np.float32)


def loss(before, after, block=SR//10):
    """Peak level taken away in every tenth of a second, in dB."""
    starts = np.arange(0, len(before), block)
    if not len(starts):
        return np.zeros(0)
    a, b = (np.maximum.reduceat(np.abs(x).max(axis=1), starts) for x in (before, after))
    return np.maximum(20*np.log10(np.maximum(a, 1e-9)/np.maximum(b, 1e-9)), 0)


def saturate(x, drive):
    """tanh with the level held for material that peaks near -12 dBFS."""
    level = float(.25/np.tanh(.25*drive))
    return shape(x, lambda v: np.tanh(v*drive)*level)


def tape(x, amount, tone):
    drive, bias = 1+7*amount, .12*amount
    rest = float(np.tanh(bias))
    change = shape(x, lambda v: (np.tanh(drive*v+bias)-rest)/(drive*(1-rest**2)))-x if amount else np.zeros_like(x)
    pole = 1-np.exp(-2*np.pi*15/SR)  # The bias leaves an offset behind.
    y = x+amount*(change-lfilter([pole], [1, pole-1], change, axis=0))
    pole = 1-np.exp(-2*np.pi*1800/SR)
    low, tilt = lfilter([pole], [1, pole-1], y, axis=0), (tone-.5)*12
    return (low*10**(-tilt/20)+(y-low)*10**(tilt/20)).astype(np.float32)
