"""Local audio landmarks for listening. No model, genre labels or quality score."""
import argparse
import json
import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d
from scipy.signal import correlate, find_peaks, butter, sosfilt


def periodicity(x, sr, offset):
    # Keep the inter-channel energy. A mono downmix could cancel an entire part.
    hop = max(1, round(.005 * sr))
    energy = np.mean(x[:len(x)//hop*hop].reshape(-1, hop, 2)**2, axis=(1, 2))
    # A single hop can be shorter than one bass cycle. Reject envelope ripple
    # before finding rises, or a sustained low note can look like percussion.
    kernel = np.hanning(11)
    rms = np.sqrt(np.convolve(np.pad(energy, 5, mode='edge'), kernel/kernel.sum(), mode='valid'))
    attacks = np.maximum(0, np.diff(rms, prepend=rms[0]))
    if attacks.max() < max(1e-10, .035*rms.max()):
        return [], []
    peaks, _ = find_peaks(attacks, distance=10, height=.08*attacks.max())
    strongest = sorted(peaks, key=lambda i: -attacks[i])[:10]
    times = [round(float(offset+i*hop/sr), 3) for i in sorted(strongest)]
    if len(peaks) < 4 or len(x) < 4*sr:
        return [], times
    # Recurring attacks may be subdivisions. Keep rivals and do not infer a meter.
    # Bright transients can expose a repeating pulse hidden by sustained low end.
    delta = np.diff(x, axis=0)
    high = np.mean(delta[:len(delta)//hop*hop].reshape(-1, hop, 2)**2, axis=(1, 2))
    env = gaussian_filter1d(np.maximum(0, np.diff(high**.25)), .015*sr/hop)
    env -= env.mean()
    ac = correlate(env, env)[len(env)-1:]
    if not ac[0]:
        return [], times
    peaks, _ = find_peaks(ac, distance=3, height=.1*ac[0])
    lags = [i for i in peaks if .25 <= i*hop/sr <= 1.5]
    def bpm(i):
        # Interpolate the local peak between hops, without choosing a metrical level.
        d = .5*(ac[i-1]-ac[i+1]) / (ac[i-1]-2*ac[i]+ac[i+1])
        return round(float(60*sr/(hop*(i+d))), 1)
    return [bpm(i) for i in sorted(lags, key=lambda i: -ac[i])[:4]], times


def spectrum(x, sr):
    # Short overlapping windows retain pitch evidence within a changing passage.
    n = min(len(x), round(.2*sr))
    frames = np.lib.stride_tricks.sliding_window_view(x, n, axis=0)[::max(1,n//2)]
    p = (abs(np.fft.rfft(frames*np.hanning(n), axis=-1))**2).sum(axis=(0,1))
    freq = np.fft.rfftfreq(n, 1/sr)
    bands = np.histogram(freq, [0, 120, 500, 2000, 6000, np.inf], weights=p)[0]
    share = bands / max(p.sum(), 1e-30)
    # A peak can be a partial, drum or noise. Keep raw evidence below chord level.
    peaks, _ = find_peaks(p)
    bins = peaks[(freq[peaks] >= 65) & (freq[peaks] <= 1200)]
    notes = np.rint(69+12*np.log2(freq[bins]/440)).astype(int)
    chroma = np.bincount(notes % 12, weights=p[bins], minlength=12)
    names = 'C C# D D# E F F# G G# A A# B'.split()
    hints = [names[i] for i in np.argsort(-chroma)[:3] if chroma[i] > .05*p.sum()]
    return np.round(100*share, 1).tolist(), hints


def analyze(path, start=0, end=None, window=4):
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if f.channels not in (1,2) or sr < 12000:
            raise ValueError('Expected mono or stereo at 12 kHz or higher')
        a = round(start*sr)
        b = f.frames if end is None else round(end*sr)
        if not 0 <= a < b <= f.frames or window < .2 or b-a < .05*sr:
            raise ValueError('Check range (>=50 ms inside file) and window (>=0.2 s)')
        f.seek(a)
        x = f.read(b-a, always_2d=True)
    if not np.isfinite(x).all():
        raise ValueError('Non-finite audio')
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    tempos, times = periodicity(x, sr, a/sr)
    rows = []
    step = round(sr*window)
    for i in range(0, len(x), step):
        part = x[i:i+step]
        power = float(np.mean(part**2))
        row = dict(start=round((a+i)/sr, 4), end=round((a+i+len(part))/sr, 4),
                   rms_dbfs=round(10*np.log10(power), 2) if power else None)
        # Very short tail fragments and silence cannot support a spectral reading.
        if power and len(part) >= sr*.05:
            side = .5*(part[:,0]-part[:,1])
            row['side_pct'] = round(float(100*np.mean(side**2)/power), 1)
            row['bands_pct'], row['pitch_peaks'] = spectrum(part, sr)
        rows.append(row)
    return dict(sample_rate=sr, pulse_candidates_bpm=tempos, strong_rises_s=times,
                band_edges_hz=[120,500,2000,6000], windows=rows)


def grid(path, start, bpm, bars=4, beats=4, division=4):
    """Measure band envelopes without assigning instruments to a mixed signal."""
    if not (0 < bpm <= 600 and start >= 0 and min(bars, beats, division) > 0):
        raise ValueError('Invalid pulse, range or meter')
    count = bars * beats * division
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if sr < 12000 or f.channels > 2:
            raise ValueError('Expected mono or stereo at 12 kHz or higher')
        # Round absolute boundaries once to avoid cumulative drift.
        edges = np.rint((start + np.arange(count + 1) * 60 / (bpm * division)) * sr).astype(int)
        first = max(0, edges[0] - sr // 4)
        f.seek(first)
        x = f.read(edges[-1] - first, always_2d=True)
        edges -= first
        if len(x) != edges[-1] or np.min(np.diff(edges)) < 1 or not np.isfinite(x).all():
            raise ValueError('Check excerpt length, subdivision and audio')
    result = {}
    for name, cutoff, mode in [('low',120,'lowpass'), ('mid',[120,3000],'bandpass'), ('high',3000,'highpass')]:
        # Pre-roll settles the filter. Sum channel powers so opposite phases survive.
        y = sosfilt(butter(4, cutoff, mode, fs=sr, output='sos'), x, axis=0)
        power = np.mean(y*y, axis=1)
        cells = np.add.reduceat(power, edges[:-1]) / np.diff(edges)
        peak = float(cells.max())
        db = 10*np.log10(np.maximum(cells, 1e-16) / max(peak, 1e-16))
        digits = np.clip(np.rint(9 + db/4), 0, 9).astype(int) if peak > 1e-14 else np.zeros(count, int)
        lines = [' '.join(''.join(map(str, group)) for group in bar)
                 for bar in digits.reshape(bars, beats, division)]
        hop = round(.005*sr)
        energy = power[edges[0]:]
        env = np.sqrt(energy[:len(energy)//hop*hop].reshape(-1,hop).mean(axis=1))
        rises = np.diff(gaussian_filter1d(env, 1)) if len(env)>1 else np.array([])
        idx = find_peaks(rises, height=.15*rises.max(), distance=6)[0] if rises.size and rises.max()>0 else []
        result[name] = dict(bars=lines, rises_s=[round(float(start+(i+1)*hop/sr),3) for i in idx])
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('path')
    ap.add_argument('--start', type=float, default=0)
    ap.add_argument('--end', type=float)
    ap.add_argument('--window', type=float, default=4)
    ap.add_argument('--bpm', type=float)
    ap.add_argument('--bars', type=int, default=4)
    ap.add_argument('--beats', type=int, default=4)
    ap.add_argument('--division', type=int, default=4)
    a = ap.parse_args()
    data = (grid(a.path, a.start, a.bpm, a.bars, a.beats, a.division) if a.bpm is not None
            else analyze(a.path, a.start, a.end, a.window))
    print(json.dumps(data, allow_nan=False, indent=2))
