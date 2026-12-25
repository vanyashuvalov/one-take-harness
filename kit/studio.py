"""Optional comparisons for independent music exploration. No composite score or rules."""
from copy import copy
from pathlib import Path
import numpy as np
import pyloudnorm as pyln
from scipy.signal import butter, sosfilt
from music import SR, load, stereo, playback


def fork(song):
    # Events are immutable. Sample arrays and mutable synth state are still shared.
    branch = copy(song)
    branch.events = list(song.events)
    return branch


def _array(x):
    # Authors often overwrite one preview filename. The instrument sample cache can be stale.
    a = load.__wrapped__(x) if isinstance(x,(str,Path)) else stereo(x)
    if not len(a) or not np.isfinite(a).all():
        raise ValueError('Expected nonempty finite audio')
    return a


def audition(*renders, span=None, match=True):
    """Preview complete renders or a shared time span in seconds. No writes or scoring."""
    if len(renders)<2:
        raise ValueError('Supply at least two versions')
    clips = [_array(x) for x in renders]
    if span is not None:
        start, end = span
        if not np.isfinite([start,end]).all() or start<0 or end<=start:
            raise ValueError('Use a finite interval in seconds')
        i,j = round(start*SR),round(end*SR)
        if j<=i or j>min(map(len,clips)):
            raise ValueError('The entire interval must exist in every version')
        # Slice *after* processing, so delay and detector history cross the edit boundary.
        clips = [x[i:j] for x in clips]
    durations = [len(x)/SR for x in clips]
    if not match:
        # Silence, very short gestures and intended dynamics cannot be judged by matching each part.
        return [x.copy() for x in clips], dict(seconds=durations,gain_db=[0.]*len(clips))
    meter = pyln.Meter(SR)
    if min(durations)<.4:
        raise ValueError('Supply at least 400 ms of context for LUFS')
    levels = [float(meter.integrated_loudness(x)) for x in clips]
    if not np.isfinite(levels).all():
        raise ValueError('Cannot loudness-match silence')
    target = min(-18.,*(l-20*np.log10(float(abs(x).max()))-2 for l,x in zip(levels,clips)))
    gains = [float(target-l) for l in levels]
    return [x*10**(g/20) for x,g in zip(clips,gains)],dict(
        source_lufs=levels,target_lufs=float(target),seconds=durations,gain_db=gains)


def compare(a,b):
    """Two-version compatibility interface."""
    (u,v),meta = audition(a,b)
    meta.pop('gain_db')
    return u,v,meta


def probe(x,seconds=2):
    """RMS dBFS and high-frequency energy fraction in dB. No genre target."""
    x = _array(x)
    step = round(seconds*SR)
    if step < 1:
        raise ValueError('Window must span at least one frame')
    high = sosfilt(butter(4,4000,fs=SR,btype='high',output='sos'),x,axis=0)
    rows=[]
    for i in range(0,len(x),step):
        energy = np.mean(x[i:i+step]**2)
        top = np.mean(high[i:i+step]**2)
        rows.append((round(i/SR,4),round(float(10*np.log10(max(energy,1e-12))),2),
                     None if energy<1e-12 else round(float(10*np.log10(max(top/energy,1e-12))),2)))
    return rows


def landmarks(onsets,anchors):
    """Signed distances, positive when later. Use any shared time unit."""
    a = np.sort(np.asarray(anchors,dtype=float))
    t = np.asarray(onsets,dtype=float)
    if not len(a):
        raise ValueError('Need an anchor')
    j = np.searchsorted(a,t)
    left,right = a[np.maximum(j-1,0)],a[np.minimum(j,len(a)-1)]
    return t-np.where(t-left<=right-t,left,right)


def voice(path,root,attack=.003,release=.12,*,align=False):
    """Pitched one-shot with release after note-off. File duration limits sustain."""
    if isinstance(root, str):
        from score import pitch
        root = pitch(root)
    if isinstance(path, (str, Path)) and Path(path).is_file():
        from incoming import announce
        row = announce(path)
        if row and 'sound_id' in row:
            # A later overwrite of the download must not silently retune this player.
            from soundbox import active
            path = active().path(row['sound_id'])
    # Banks retain decoded recordings across notes, including after loader cache eviction.
    samples = None if isinstance(path, (str, Path)) else stereo(path)
    # Trim only on request, before transposition can stretch encoder padding.
    # Keep natural attacks and legacy takes unchanged by default.
    if align:
        from score import onset_ms
        skip = round(onset_ms(path)*SR/1000)
    def synth(hz,seconds,sr):
        x = load(path) if samples is None else samples
        if align:
            x = x[skip:]
        rate = hz/(440*2**((root-69)/12))*SR/sr
        if rate<=0 or seconds<=0:
            raise ValueError('Positive frequency and duration required')
        n = min(round((seconds+release)*sr),int(len(x)/rate))
        y = playback(x, rate, n)
        edge = np.arange(n)
        # Zero means bypass. A forced zero first sample erases a sharp transient.
        gain = np.ones(n)
        if attack:
            gain = np.minimum(gain,edge/(attack*sr))
        if release:
            gain = np.minimum(gain,(n-1-edge)/(release*sr))
        return (y*gain[:,None]).astype('float32')
    synth.root = root
    synth.release = release
    synth.samples = samples
    synth.recipe = dict(root=root, attack=attack, release=release, align=align)
    if samples is None:
        synth.sample_path = path
        synth.with_sample = lambda pinned: voice(pinned, root, attack, release, align=align)
    return synth


def instrument(prefix,folder='sounds',**env):
    bank = {int(p.stem.rsplit('_',1)[1]):p for p in sorted(Path(folder).glob(prefix+'_*.wav'))
            if p.stem.rsplit('_',1)[1].isdigit()}
    if not bank:
        raise ValueError('No numerically labelled samples')
    def synth(hz,seconds,sr):
        key = 69+12*np.log2(hz/440)
        root = min(bank,key=lambda k:abs(k-key))
        return voice(bank[root],root,**env)(hz,seconds,sr)
    return synth
