"""Moves over time for a strip: level, balance, filters and ducking. Untouched frames stay bit-identical."""
from dataclasses import dataclass
import numpy as np
from scipy.signal import lfilter

from music import SR

# Lowest value, highest value and the value that leaves the sound alone (None: the strip's own setting).
CONTROLS = dict(gain_db=(-120., 24., 0.), pan=(-1., 1., None),
                lowpass=(20., 20000., 20000.), highpass=(20., 20000., 20.))
_EDGE = round(.005*SR)  # A jump between two values takes 5 ms, so it cannot click.
_BLOCK = 64


def line(control, points):
    """Check one move, a list of (beat, value) with rising beats."""
    if control not in CONTROLS:
        import hints
        raise hints.control(control, CONTROLS)
    low, high, _ = CONTROLS[control]
    points = tuple((float(beat), float(value)) for beat,value in points)
    if not points or not np.isfinite(points).all() or points[0][0]<0:
        raise ValueError('Supply finite (beat, value) points from beat 0')
    if any(b[0]<=a[0] for a,b in zip(points,points[1:])):
        raise ValueError('Beats must rise. For a sudden jump write the new value as a separate move')
    for beat,value in points:
        if not low<=value<=high:
            raise ValueError(f'{control} at beat {beat:g}: {value:g} is outside {low:g} to {high:g}')
    return points


def add(moves, points):
    """A new move replaces those starting inside it and takes over from an earlier one."""
    first, last = points[0][0], points[-1][0]
    return tuple(sorted([m for m in moves if not first<=m[0][0]<=last]+[points]))


def curve(moves, song, frames, rest, *, log=False):
    """Hold rest before the first point, then interpolate and hold each last value until the next move."""
    warp = np.log if log else np.asarray
    out = np.full(frames, warp(rest), np.float32)
    starts = [song.frames(m[0][0]) for m in moves]
    for move,a,stop in zip(moves,starts,[*starts[1:],np.inf]):
        b = min(stop,frames)
        if a>=b:
            continue
        before = out[a-1] if a else None
        out[a:b] = np.interp(np.arange(a,b),[song.frames(p[0]) for p in move],warp([p[1] for p in move]))
        if before is not None and before!=out[a]:
            n = min(_EDGE,stop-a)
            ramp = np.linspace(0,1,n+1,dtype=np.float32)[1:][:b-a]
            out[a:a+len(ramp)] = before+(out[a:a+len(ramp)]-before)*ramp
        out[b:] = out[b-1]
    return out


def _biquad(hz, kind):
    w = 2*np.pi*hz/SR
    cos, alpha = np.cos(w), np.sin(w)/np.sqrt(2)
    c = 1-cos if kind=='lowpass' else 1+cos
    b = np.array([c/2, c if kind=='lowpass' else -c, c/2])
    return b/(1+alpha), np.array([1., -2*cos/(1+alpha), (1-alpha)/(1+alpha)])


def sweep(x, log_hz, kind):
    """12 dB per octave. Each block continues from past input and output, so moving the cutoff cannot jump."""
    hz = np.exp(log_hz[::_BLOCK].astype(float))
    off = hz>=19999 if kind=='lowpass' else hz<=20.001
    hz[off] = 0
    edges = np.r_[0,np.flatnonzero(np.diff(hz))+1,len(hz)]
    y = x.copy()
    for i,j in zip(edges,edges[1:]):
        if not hz[i]:
            continue
        a,b = i*_BLOCK,min(j*_BLOCK,len(x))
        num,den = _biquad(hz[i],kind)
        past = [(x[a-k].astype(float),y[a-k].astype(float)) if a>=k else (np.zeros(2),np.zeros(2)) for k in (1,2)]
        (x1,y1),(x2,y2) = past
        zi = np.array([num[1]*x1+num[2]*x2-den[1]*y1-den[2]*y2, num[2]*x1-den[2]*y1])
        y[a:b] = lfilter(num,den,x[a:b],axis=0,zi=zi)[0]
    return y


def swept(before, after, kind):
    """The most a filter move takes away in dB. A lowpass is judged on brightness, where the ear notices it."""
    if kind=='lowpass':
        before,after = np.diff(before,axis=0),np.diff(after,axis=0)
    step = SR//5
    n = len(before)//step*step
    if not n:
        return None
    a,b = (np.sum(x[:n].astype(float)**2,axis=1).reshape(-1,step).sum(1) for x in (before,after))
    heard = a>a.max()*1e-4
    return float(np.max(10*np.log10(a[heard]/np.maximum(b[heard],1e-30)))) if heard.any() else None


@dataclass(frozen=True)
class Duck:
    """A level dip after each written hit of another part. It follows the score, so mutes and solos do not change it."""
    depth_db: float
    attack_ms: float
    hold_ms: float
    release_ms: float

    def gain(self, song, by, frames):
        n = [max(1,round(ms*SR/1000)) for ms in (self.attack_ms,self.release_ms)]
        shape = np.r_[np.linspace(0,1,n[0]+1)[1:],np.ones(round(self.hold_ms*SR/1000)),
                      .5+.5*np.cos(np.linspace(0,np.pi,n[1]+1)[1:])].astype(np.float32)
        dip = np.zeros(frames,np.float32)
        for e in song.events:
            at = song.frames(e.beat) if e.part==by and e.gain else frames
            a,b = max(at,0),min(at+len(shape),frames)
            if a<b:
                dip[a:b] = np.maximum(dip[a:b],shape[a-at:b-at])
        return 10**(-self.depth_db*dip/20)
