"""Sample-clock voice allocation and render reuse for Session."""
from collections import OrderedDict
from hashlib import blake2b
from pathlib import Path
import numpy as np

from music import SR, playback, playback_cache, stereo
from multisample import Bank


class DryCache:
    """Cache only deterministic dry lanes. Never assume that user code or inserts are pure."""
    def __init__(self, capacity=96*1024**2):
        self.capacity = capacity
        self.entries = OrderedDict()
        self.size = 0
        self.hits = 0
        self.sample_hits = 0

    def _key(self, lane, events, bpm):
        if lane is None:
            return None
        src = lane.source
        if isinstance(src,Bank):
            key = (tuple((k,src.at(k)) for k in src.roots),tuple(sorted(src._env.items())))
        elif isinstance(src,np.ndarray):
            key = (src.shape,src.dtype.str,blake2b(src.tobytes(),digest_size=16).digest())
        elif isinstance(src,Path) and getattr(lane,'_sound_id',None):
            key = src
        else:
            return None
        return (bpm,lane.name,key,lane.mode,lane.glide_ms,
                tuple((e.beat,e.key,e.duration,e.gain,e.pan,e.rate,e.offset) for e in events))

    def get(self, song, name, strip, end):
        events = [e for e in song.events if e.part==name]
        key = self._key(strip,events,song.bpm)
        frames = song.frames(end)
        if key in self.entries:
            old = self.entries.pop(key)
            if len(old)>=frames:
                self.entries[key] = old
                self.hits += 1
                return old[:frames].copy()
            self.size -= old.nbytes
        # A hosted instrument needs one clock and one FX state across all notes.
        if strip and callable(getattr(strip.source, 'render_lane', None)):
            return strip.source.render_lane(song,events,frames,strip.mode)
        if strip and strip.mode!='poly':
            raw = mono(song,events,strip,frames)
        else:
            raw = song.render(end,part=name)
        if key is not None and raw.nbytes<=self.capacity:
            while self.entries and self.size+raw.nbytes>self.capacity:
                self.size -= self.entries.popitem(last=False)[1].nbytes
            self.entries[key] = raw.copy()
            self.size += raw.nbytes
        return raw


def _glide(group, song, glide_ms):
    """A connected phrase sustains one attack. Integrate pitch ratios on a shared clock."""
    first = group[0]
    start = song.frames(first.beat)
    end = song.frames(group[-1].beat+group[-1].duration)
    n = max(1,end-start)
    keys = np.full(n,float(first.key))
    level = np.full(n,first.gain,dtype=float)
    pan = np.full(n,first.pan,dtype=float)
    for e in group[1:]:
        i = song.frames(e.beat)-start
        if not 0<i<n:
            raise ValueError('Legato needs distinct onsets and positive note lengths')
        for buf,value,ms in ((keys,e.key,glide_ms),(level,e.gain,2),(pan,e.pan,2)):
            length = min(n-i,round(ms*SR/1000))
            buf[i:i+length] = np.linspace(buf[i-1],value,length+1)[1:]
            buf[i+length:] = value
    ratios = 2**((keys-first.key)/12)
    pos = np.cumsum(ratios)-ratios
    last = ratios[-1]
    phase_end = pos[-1]+last
    x = stereo(first.source(440*2**((first.key-69)/12),phase_end/SR,SR))
    # Preserve the player's natural release at the final pitch.
    tail = np.arange(phase_end,len(x),last)
    pos = np.r_[pos,tail]
    pos = pos[pos<len(x)]
    if not len(pos):
        return np.zeros((0,2),np.float32)
    # Filter before a rising slide crosses Nyquist, then interpolate on an oversampled grid.
    ceiling = max(1.,float(ratios.max()))
    if ceiling>1:
        x = playback(x,ceiling)
    x = playback(x,.25)
    y = np.column_stack([np.interp(pos*(4/ceiling),np.arange(len(x)),ch) for ch in x.T])
    level = np.pad(level,(0,len(tail)),mode='edge')[:len(y)]
    pan = np.clip(np.pad(pan,(0,len(tail)),mode='edge')[:len(y)],-1,1)
    return y*level[:,None]*np.sqrt(np.column_stack([1-pan,1+pan]))


def groups_for(song, events, mode):
    groups = []
    for e in sorted(events,key=lambda e:e.beat):
        if groups:
            last = groups[-1][-1]
            if song.frames(e.beat)==song.frames(last.beat):
                raise ValueError(f'{e.part}: simultaneous notes on a mono strip')
            if mode=='legato' and song.frames(e.beat)<=song.frames(last.beat+last.duration):
                groups[-1].append(e)
                continue
        groups.append([e])
    return groups


def mono(song, events, strip, frames):
    groups = groups_for(song,events,strip.mode)
    out = np.zeros((frames,2),np.float32)
    for j,group in enumerate(groups):
        e = group[0]
        start = song.frames(e.beat)
        if start>=frames:
            break
        if len(group)>1:
            x = _glide(group,song,strip.glide_ms)
        else:
            x = stereo(e.source(440*2**((e.key-69)/12),e.duration*60/song.bpm,SR))
            pan = np.clip(e.pan,-1,1)
            x = x*(e.gain*np.sqrt([1-pan,1+pan]))
        if j+1<len(groups):
            count = song.frames(groups[j+1][0].beat)-start
            if count<len(x):
                # A release may outlast its gate. Cut the actual waveform before the next attack.
                x = x[:count].copy()
                edge = min(64,count)
                x[-edge:] *= np.linspace(1,0,edge)[:,None] if edge>1 else 0.
        a,b = max(0,-start),min(len(x),frames-start)
        if b>a:
            out[start+a:start+b] = x[a:b]
    return out


def render(session, end, start, solo, mute, *, stems=None, master=True, final=False):
    # Cache conversions, never performances. Re-run user voices and effects
    # in score order from beat zero so previews retain their full history.
    with playback_cache() as converted:
        result = _mix(session, end, start, solo, mute, stems, master, final)
        session._dry.sample_hits += converted.cache_info().hits
        return result


def _mix(session, end, start, solo, mute, stems, master, final):
    if not 0<=start<end:
        raise ValueError('Expected a positive beat range')
    song = session.score()
    skip = set(mute) | {k for k,v in session.strips.items() if v.mute}
    i = song.frames(start)
    mix = np.zeros((song.frames(end),2),np.float32)
    for name in dict.fromkeys(e.part for e in song.events):
        if name in skip or (solo and name not in solo):
            continue
        strip = session.strips.get(name)
        raw = session._dry.get(song,name,strip,end)
        wet = stereo(strip.process(raw)) if strip else raw
        if wet.shape!=raw.shape:
            raise ValueError(f'{name}: effect must preserve length')
        mix += wet
        if callable(stems):
            # A Scope sink consumes each lane before the next one is rendered.
            stems(name, wet[i:])
        elif stems is not None and name in stems:
            stems[name] = wet[i:].copy()
    if master:
        mix = session.master.process(mix,final=final)
    return mix[i:]
