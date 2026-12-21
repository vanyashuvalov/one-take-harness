"""Short-time evidence for comparing hits. Nothing here ranks or alters sounds."""
import numpy as np
import soundfile as sf

EDGES = (0, 25, 100, 300)


def _recurrence(x,sr):
    # A buzz can fill neighboring FFT bins but its waveform repeats. Compare
    # nontrivial lags only, normalize both overlapping portions independently.
    n = len(x)
    lags = np.arange(round(.008*sr),min(n//2,round(.035*sr))+1)
    spectrum = np.fft.rfft(x,n=2*n,axis=0)
    corr = np.fft.irfft((abs(spectrum)**2).sum(axis=1),n=2*n)[lags]
    energy = np.r_[0,np.cumsum((x*x).sum(axis=1))]
    norm = np.sqrt(energy[n-lags]*(energy[n]-energy[lags]))
    return float(np.max(corr/np.maximum(norm,1e-30)).clip(0,1))


def _texture(x, sr, reference):
    """Short-time texture hypotheses, independent of the source name and level."""
    # Disjoint frames prevent shared samples from making noise look periodic.
    # Use shorter frames for the first hit. A click has a flat spectrum too,
    # so one frame, or a single loud spike above silence, cannot establish hiss.
    ms = 5 if len(x)<.05*sr else 10 if len(x)<.1*sr else 20
    n = round(ms*sr/1000)
    count = len(x)//n
    if count<4:
        return None
    x = x-x.mean(axis=0)
    frames = x[:count*n].reshape(count,n,-1)
    level = np.mean(frames*frames,axis=(1,2))
    active = level>max(reference*1e-4,level.max()*.01)
    pairs = active[:-1] & active[1:]
    if pairs.sum()<3:
        return None
    # Track each bin across adjacent frames. A stable sinusoid advances by a
    # consistent angle even off the FFT grid. Summing channel powers and cross
    # spectra keeps a stereo inversion from cancelling a real component.
    z = np.fft.rfft(frames*np.hanning(n)[None,:,None],axis=1)
    power = np.sum(abs(z)**2,axis=2)
    power[:,0] *= .5
    a,b = power[1:][pairs],power[:-1][pairs]
    cross = (z[1:][pairs]*z[:-1][pairs].conj()).sum(axis=(0,2))
    cross[0] *= .5
    denom = np.sqrt(a.sum(axis=0)*b.sum(axis=0))
    coherence = abs(cross)/np.maximum(denom,1e-30)
    weight = power[active].sum(axis=0)
    if not weight.sum():
        return None
    # Ignore bins supported by a single strong frame and weak random peaks.
    tracked = ((coherence>=.94) & (weight>=.01*weight.sum()) &
               (weight>=2.5*power[active].max(axis=0)) & (np.arange(len(weight))>0))
    stable = weight[tracked].sum()/weight.sum()

    # Local flatness detects filtered noise that global flatness misses.
    # Weight tiles by power so a silent or inaudible band has no vote.
    bins = np.arange(len(weight))
    tile = np.arange(0,len(weight),12)
    sizes = np.diff(np.r_[tile,len(weight)])
    p = power[active]
    avg = np.add.reduceat(p,tile,axis=1)/sizes
    geo = np.exp(np.add.reduceat(np.log(np.maximum(p,1e-30)),tile,axis=1)/sizes)
    flat = geo/np.maximum(avg,1e-30)
    # A fast sweep may fill an entire tile once. Require energy in the same
    # region in adjacent frames, then check that finer resolution doesn't
    # resolve the apparent floor into stationary, closely spaced partials.
    common = np.sqrt(a*b)
    overlap = common.sum(axis=1)/np.maximum(np.sqrt(a.sum(axis=1)*b.sum(axis=1)),1e-30)
    shared = np.add.reduceat(common.sum(axis=0),tile)
    tile_overlap = shared/np.maximum(np.add.reduceat(denom,tile),1e-30)
    whole = frames.reshape(count*n,-1)
    fine = (abs(np.fft.rfft(whole*np.hanning(len(whole))[:,None],axis=0))**2).sum(axis=1)
    edges = tile*count
    widths = np.diff(np.r_[edges,len(fine)])
    mean = np.add.reduceat(fine,edges)/widths
    smooth = np.exp(np.add.reduceat(np.log(np.maximum(fine,1e-30)),edges)/widths)
    spread = ((flat>=.32) & (sizes>=6) & (tile_overlap>=.48) & (smooth>=mean*.075))
    diffuse = np.repeat(spread,sizes,axis=1) & ~tracked
    scattered = (p*diffuse).sum(axis=0)
    share = scattered.sum()/weight.sum()
    high = scattered[bins*sr/n>=4000].sum()/max(scattered.sum(),1e-30)
    # These are evidence gates, not estimates of how much noise was mixed in.
    # A changing pitch or several close partials can leave both tests unsure.
    repeat = _recurrence(whole,sr)
    hint = '?'
    if ms==5:
        # The attack alone is too short to distinguish dense partials from
        # genuine hiss. Describe the spread without naming the source.
        hint = 'broad' if share>=.40 else '?'
    elif overlap.mean()<.40:
        hint = 'shifting'
    elif repeat>=.93 or (stable>=.40 and share<.10):
        hint = 'tonal'
    elif stable>=.16 and share>=.10:
        hint = 'tone+high hiss' if high>=.75 else 'tone+noise'
    elif share>=.40 and stable<.10:
        hint = 'high hiss' if high>=.75 else 'noise-like'
    elif share>=.12 and stable<.10:
        hint = 'some hiss' if high>=.75 else 'some noise'
    return dict(hint=hint,frame_ms=ms,overlap=round(float(overlap.mean()),3),
                coherent_bins_pct=round(float(stable)*100,1),
                diffuse_bins_pct=round(float(share)*100,1),recurrence=round(repeat,3))


def _lines(spectra, hz):
    # Three adjacent bins cover a Hann peak. Disjoint neighborhoods prevent
    # counting one strong partial several times. This is not a noise fraction.
    peaks = np.zeros_like(spectra)
    hits = ((spectra[:,1:-1] > spectra[:,:-2]) & (spectra[:,1:-1] >= spectra[:,2:]))
    peaks[:,1:-1] = hits*(spectra[:,:-2]+spectra[:,1:-1]+spectra[:,2:])
    total = spectra.sum(axis=1)
    rows = np.arange(len(total))
    concentrated = np.zeros_like(total)
    # Report a sustained, prominent spectral line only when the SAME small
    # frequency region remains active in successive frames. It need not be F0.
    prominent = ((peaks >= total[:,None]*.10) & (peaks > total.max()*.001)
                 & (hz >= 150))
    runs = np.zeros(len(hz), dtype=int)
    best = 0
    line = None
    for row, mask in enumerate(prominent):
        bins = np.flatnonzero(mask)
        # Anchor each streak to an observed bin to avoid a drifting maximum.
        nearby = np.convolve(mask.astype(int), [1,1,1], 'same') > 0
        runs = (runs+1)*nearby
        if len(bins) and runs[bins].max()>best:
            candidates = bins[runs[bins]==runs[bins].max()]
            j = candidates[np.argmax(peaks[row,candidates])]
            best, line = int(runs[j]), int(round(hz[j]))
    for _ in range(3):
        j = np.argmax(peaks,axis=1)
        concentrated += peaks[rows,j]
        for offset in range(-2,3):
            peaks[rows,(j+offset).clip(0,len(hz)-1)] = 0
    return concentrated, (dict(hz=line, span_ms=20+5*(best-1)) if best>=9 else None)


def measure(path, p):
    """Measure the onset and follow texture through short clips, never an entire mix."""
    if p['silent'] or p['attack_ms']+p['tail_ms']>12000:
        return None
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if sr<12000:
            return None
        f.seek(round(p['onset_ms']*sr/1000))
        span = max(300,round(p['attack_ms']+p['tail_ms']))
        x = f.read(round(span*sr/1000), always_2d=True)
    n = round(.020*sr)
    if len(x)<n:
        return None
    # Fit a 20 ms window inside each interval. Never smear a transient across
    # the boundary or downmix before measuring anti-phase material.
    hz = np.fft.rfftfreq(n,1/sr)
    # The line tracker uses every 5 ms step, including those crossing a boundary.
    # Each reported spectral share only uses windows fully inside its interval.
    positions = np.rint(np.arange(0,281,5)*sr/1000).astype(int)
    positions = positions[positions+n <= len(x)]
    frames = np.lib.stride_tricks.sliding_window_view(x,n,axis=0)[positions]
    power = np.mean(abs(np.fft.rfft(frames*np.hanning(n),axis=-1))**2,axis=1)
    power[:,[0,-1]] *= .5
    total = power.sum(axis=1)
    power[total < total.max()*1e-5] = 0
    focused, line = _lines(power,hz)
    blocks = []
    for a,b in zip(EDGES,EDGES[1:]):
        start, end = round(a*sr/1000), min(len(x),round(b*sr/1000))
        ix = (positions >= start) & (positions+n <= end)
        if not ix.any():
            continue
        y = x[start:end]
        full = float(power[ix].sum())
        block = dict(start_ms=a,end_ms=round(end*1000/sr),
                     rms_dbfs=round(10*np.log10(float(np.mean(y*y))),1) if y.any() else None)
        block.update(high_pct=round(float(power[ix][:,hz>=4000].sum())*100/full) if full else None,
                     peak3_pct=round(float(focused[ix].sum())*100/full) if full else None)
        blocks.append(block)
    if not blocks:
        return None
    # Preserve the three existing onset intervals. Keep the rest off the card
    # except when the evidence actually changes after 300 ms.
    reference = float(np.max(np.abs(x)))**2
    later = [dict(start_ms=i,end_ms=min(i+200,span)) for i in range(300,span,200)
             if span-i>=50]
    for b in blocks+later:
        y = x[round(b['start_ms']*sr/1000):round(b['end_ms']*sr/1000)]
        b['texture'] = _texture(y,sr,reference)
        if (b['texture'] and b['texture']['hint']=='?' and
                (b.get('peak3_pct') or 0)>=80):
            b['texture']['hint'] = 'peaked'
    return dict(windows=blocks,line=line,later=later)


def summary(data):
    windows = data['windows']
    def values(key):
        return '/'.join(str(round(v[key])) if v[key] is not None else '-' for v in windows)
    end = '/'.join(f"{v['start_ms']}-{v['end_ms']}" for v in windows)
    text = (f"onset {end}ms: RMS dBFS {values('rms_dbfs')}, "
            f">4k% {values('high_pct')}, top3 peaks% {values('peak3_pct')}")
    line = data['line']
    if line:
        text += f", persistent peak region ~{line['hz']}Hz/{line['span_ms']}ms"
    if 'texture' in windows[0]:
        def hint(w):
            return w['texture']['hint'] if w['texture'] else '-'
        labels = [hint(w) for w in windows]
        text += ', texture~ '+'/'.join(labels)
        last = labels[-1]
        changes = []
        for w in data['later']:
            label = hint(w)
            if label!=last and label not in ('-','?'):
                changes.append(f"{w['start_ms']}ms {label}")
            last = label
        if changes:
            text += ', later '+', '.join(changes[:2])+(' ...' if len(changes)>2 else '')
    return text
