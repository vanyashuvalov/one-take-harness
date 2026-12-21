"""Phrase-level sample choices and falsifiable audio checks. No genre score."""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from music import SR, load, stereo
from studio import voice


@dataclass(frozen=True)
class Zone:
    path: str | Path
    root: int
    stroke: str
    low: int = 1
    high: int = 127

    def __post_init__(self):
        if not self.stroke or not 1<=self.low<=self.high<=127 or not 0<=self.root<=127:
            raise ValueError('Need a stroke, MIDI root and velocity interval')


def choose(zones, key, stroke, velocity, take=0, *, reach=None):
    """Bind a take to the event, never to the number of times the renderer ran."""
    if not np.isfinite(key) or not isinstance(take,int) or take<0:
        raise ValueError('Check pitch and take index')
    eligible=[z for z in zones if z.stroke==stroke and z.low<=velocity<=z.high]
    if not eligible:
        raise ValueError(f'No recorded {stroke!r} at velocity {velocity}')
    root=min((z.root for z in eligible),key=lambda n:(abs(n-key),n))
    if reach is not None and abs(root-key)>reach:
        raise ValueError(f'Nearest root is {root} for {key}')
    # Aliases of one file do not supply additional performances.
    group=list(dict.fromkeys(Path(z.path) for z in eligible if z.root==root))
    return group[take%len(group)],root,len(group)


def player(zones, stroke, velocity, take=0, *, reach=None, **env):
    """Song.note callback. Velocity selects a recording, gain is a separate choice."""
    zones=tuple(zones)
    def play(hz, seconds, sr):
        key=round(69+12*np.log2(hz/440),8)
        path,root,_=choose(zones,key,stroke,velocity,take,reach=reach)
        return voice(path,root,**env)(hz,seconds,sr)
    return play


def _samples(x):
    # Read a render afresh even when an earlier revision used the same filename.
    a=load.__wrapped__(x) if isinstance(x,(str,Path)) else stereo(x)
    if not len(a) or not np.isfinite(a).all():
        raise ValueError('Need finite nonempty audio')
    return a.astype(float)


def contrast(a,b):
    """Compare aligned clips after removing a single positive scale factor."""
    x,y=map(_samples,(a,b))
    if x.shape!=y.shape:
        raise ValueError('Use the same time span and align any processing delay')
    nx,ny=np.linalg.norm(x),np.linalg.norm(y)
    if not min(nx,ny):
        raise ValueError('Silent comparison')
    # Only a null is diagnostic. A delay, noise or polarity flip can give a large residual.
    residual=float(np.linalg.norm(x/nx-y/ny))
    return dict(level_change_db=round(float(20*np.log10(ny/nx)),3),
                relative_residual=residual, same_up_to_gain=residual<1e-6)


def attacks(clips, ms=50):
    """Compare dry, onset-aligned isolated notes. Peak alignment is deliberately absent."""
    n=round(ms*SR/1000)
    sounds=[_samples(x)[:n] for x in clips]
    if len(sounds)<2 or n<1 or any(len(x)<n for x in sounds):
        raise ValueError('Supply two or more complete attacks')
    return [contrast(x,y) for x,y in zip(sounds,sounds[1:])]
