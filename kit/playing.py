"""Sample-clock voice allocation and render reuse for Session."""
from collections import OrderedDict
from copy import copy
from dataclasses import replace
from hashlib import blake2b
import os
from pathlib import Path
import numpy as np

from music import SR, playback, playback_cache, stereo
from multisample import Bank
from score import ownership
from structure import swung

_SPLICE = round(.005*SR)
_TAIL = 10*SR


def _signature(events):
    # 48 and 48.0 are one note, also after a song was saved and reopened.
    return tuple(tuple(None if v is None else float(v) for v in
                       (e.beat,e.key,e.duration,e.gain,e.pan,e.rate,e.offset)) for e in events)


def hosted(source):
    """A live instrument needs one clock and one FX state across all notes."""
    return callable(getattr(source,'render_lane',None))


class DryCache:
    """Cache only deterministic dry lanes. Never assume that user code or inserts are pure."""
    def __init__(self, capacity=96*1024**2):
        self.capacity = capacity
        self.entries = OrderedDict()
        self.size = 0
        self.folder = None  # Set by a Session with a project
        self.disk = 2*1024**3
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
                _signature(events))

    def get(self, song, name, strip, end):
        events = [e for e in song.events if e.part==name]
        frames = song.frames(end)
        if strip and strip.ranges and strip.swing[0]!=.5:
            # The remembered notes swing like the live ones.
            strip = copy(strip)
            strip.ranges = tuple(replace(r,before=tuple(swung(r.before,strip,song.beats_per_bar))) for r in strip.ranges)
        if strip and strip.ranges:
            return self._ranged(song,events,strip,frames)
        if strip and hosted(strip.source):
            return self._hosted(song,strip.source,events,frames,strip.mode)
        def play():
            if strip and strip.mode!='poly':
                return mono(song,events,strip,frames)
            return song.render(end,part=name)
        return self._reuse(self._key(strip,events,song.bpm),frames,play)

    def _hosted(self, song, source, events, frames, mode):
        """Play a live synth once per performance.

        Surge seeds its random phases from the clock, so a second run can sound different. Print the
        whole part with its tail and reuse it for every preview, edit, export and later process."""
        identity = getattr(source,'cache_key',None)
        if identity is None:
            return source.render_lane(song,events,frames,mode)
        key = (identity(),song.bpm,mode,_signature(events))
        whole = max([frames,*(song.frames(e.beat+e.duration)+_TAIL for e in events)])
        return self._reuse(key,frames,lambda: self._printed(
            key,frames,lambda: source.render_lane(song,events,whole,mode)))

    def _printed(self, key, frames, play):
        if self.folder is None:
            return play()
        path = self.folder/(blake2b(repr(key).encode(),digest_size=20).hexdigest()+'.npy')
        try:
            audio = np.load(path,allow_pickle=False)
            if audio.dtype==np.float32 and audio.ndim==2 and audio.shape[1]==2 and len(audio)>=frames:
                os.utime(path)
                return audio
        except (OSError,ValueError,EOFError):
            pass  # Missing or damaged. Print it again.
        audio = play()
        try:
            self.folder.mkdir(parents=True,exist_ok=True)
            draft = path.with_name(f'{path.stem}.{os.getpid()}.tmp')
            with draft.open('wb') as f:
                np.save(f,audio)
            os.replace(draft,path)
            files = sorted(self.folder.glob('*.npy'),key=lambda p:p.stat().st_mtime,reverse=True)
            total = 0
            for p in files:
                total += p.stat().st_size
                if total>self.disk and p!=path:
                    p.unlink()
        except OSError:
            pass  # A full disk or a parallel process must not stop the music.
        return audio

    def _ranged(self, song, events, strip, frames):
        """Play the sounds of one part side by side. Outside its ranges a live synth keeps its original audio."""
        base = strip.source
        def changed(r):
            # An isolated range without edits needs no splice.
            return r.strip or _signature(e for e in events if strip.range(e) is r)!=_signature(r.before)
        ranges = sorted((r for r in strip.ranges if changed(r)),key=lambda r:r.start)
        inside = {id(r):[] for r in ranges}
        outside = []
        for e in events:
            inside.get(id(strip.range(e)),outside).append(e)
        # Samples sound the same alone or together. Each event already names its source.
        separate = [] if hosted(base) else list(outside)
        out = np.zeros((frames,2),np.float32)
        if hosted(base):
            out += self._splice(song,base,outside,ranges,inside,frames,strip.mode)
        for r in ranges:
            source = r.strip.source if r.strip else base
            if hosted(source):
                if inside[id(r)]:
                    out += self._hosted(song,source,inside[id(r)],frames,strip.mode)
            else:
                separate += inside[id(r)]
        if separate:
            if strip.mode!='poly':
                out += mono(song,separate,strip,frames)
            else:
                from studio import fork
                lane = fork(song)
                chosen = set(separate)  # Keep the summation order of the score.
                lane.events = [e for e in events if e in chosen]
                out += lane.render(frames*song.bpm/(60*SR))
        return out

    def _splice(self, song, base, outside, ranges, inside, frames, mode):
        groups = []  # Touching ranges share one gap, or old notes would return between them.
        for r in ranges:
            if groups and groups[-1][-1].end==r.start:
                groups[-1].append(r)
            else:
                groups.append([r])
        cuts, kept = [], [(ownership(e),e) for e in outside]
        for g in groups:
            start,end = g[0].start,g[-1].end
            own = [e for r in g for e in (*r.before,*inside[id(r)])]
            # A pickup sounds before its own bar line, on either side of the gap.
            later = [e.beat for e in outside if ownership(e)>=end]+[
                e.beat for r in ranges if r.start>=end for e in r.before]
            a = song.frames(max(0,min([start,*(e.beat for e in own)])))
            b = min([end,*later])
            b = max(a,song.frames(b)) if b<np.inf else None
            cuts.append((start,a,b))
            kept += [(ownership(e),e) for r in g for e in r.before if b is None or song.frames(e.beat)<b]
        def lane(notes, length):
            notes = sorted((e for _,e in notes),key=lambda e:e.beat)
            if not notes or not length:
                return np.zeros((length,2),np.float32)
            return self._hosted(song,base,notes,length,mode)
        out = lane(kept,frames).copy()
        for start,a,b in cuts:
            if a==b or a-_SPLICE>=frames:
                continue
            # Earlier notes ring into the gap, without the ones that were replaced.
            stop = frames if b is None else min(b,frames)
            gap = lane([(at,e) for at,e in kept if at<start],stop)
            # Place both fades on the song clock, so an excerpt ending inside one matches the full render.
            share = np.zeros(stop,np.float32)
            n = _SPLICE if b is None else min(_SPLICE,(b-a)//2)
            ramp = np.linspace(0,1,n+2,dtype=np.float32)[1:-1]
            share[a:] = 1
            i,j = max(0,a-n),min(a,stop)
            share[i:j] = ramp[i-a+n:j-a+n]
            if b is not None and b-n<stop:
                share[b-n:] = ramp[::-1][:stop-b+n]
            here = np.flatnonzero(share)
            if len(here):
                part = slice(here[0],stop)
                mix = share[part,None]
                out[part] = np.where(mix==1,gap[part],out[part]+(gap[part]-out[part])*mix)
        return out

    def _reuse(self, key, frames, play):
        if key in self.entries:
            old = self.entries.pop(key)
            if len(old)>=frames:
                self.entries[key] = old
                self.hits += 1
                return old[:frames].copy()
            self.size -= old.nbytes
        raw = play()
        if key is not None and raw.nbytes<=self.capacity:
            while self.entries and self.size+raw.nbytes>self.capacity:
                self.size -= self.entries.popitem(last=False)[1].nbytes
            self.entries[key] = raw.copy()
            self.size += raw.nbytes
        return raw[:frames]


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
            if mode=='legato' and e.source is last.source and song.frames(e.beat)<=song.frames(last.beat+last.duration):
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
    box = getattr(session,'_box',None)
    session._dry.folder = box.root/'.takes'/'lanes' if box is not None else None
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
        try:
            wet = stereo(strip.process(raw,song)) if strip else raw
        except ValueError as error:
            raise ValueError(f'{name}: {error}') from error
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
