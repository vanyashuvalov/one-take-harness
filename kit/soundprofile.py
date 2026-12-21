"""Streaming measurements and acoustic neighbors for Scope rows."""
from math import ceil, log10, log2, sqrt

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import sosfilt


_EDGES = (80, 250, 500, 1000, 2000, 4000, 8000)
_BANDS = ('0-80', '80-250', '250-500', '500-1000', '1000-2000', '2000-4000',
          '4000-8000', '8000+')
_ABSOLUTE = 10**((-70+.691)/10)


def _db(amplitude):
    return round(20*log10(amplitude), 2) if amplitude > 0 else None


def _blocks(f):
    """One second at a time, preserving K-filter and 400 ms gate history."""
    f.seek(0)
    sr = f.samplerate
    # A sub-400 ms sound has no complete loudness gate. Never pad it to get a score.
    loudness = len(f) >= ceil(.4*sr) and sr > 3000
    history = np.empty(0)
    if loudness:
        stages = (pyln.IIRfilter(4., 1/sqrt(2), 1500., sr, 'high_shelf'),
                  pyln.IIRfilter(0., .5, 38., sr, 'high_pass'))
        sos = np.array([np.r_[s.b, s.a] for s in stages])
        state = np.zeros((2, 2, f.channels))
    for pos in range(0, len(f), sr):
        x = f.read(sr, always_2d=True)
        if len(x) != min(sr, len(f)-pos) or not np.isfinite(x).all():
            raise ValueError('Invalid or truncated audio')
        gates = np.empty(0)
        if loudness:
            weighted, state = sosfilt(sos, x, axis=0, zi=state)
            ticks = np.arange(11)*sr//10
            ends = ticks[ticks <= len(x)]
            power = np.einsum('ij,ij->i', weighted, weighted)
            energy = np.diff(np.r_[0., power.cumsum()][ends])
            combined = np.r_[history, energy]
            if len(combined) >= 4:
                gates = np.convolve(combined, np.ones(4), 'valid')/(.4*sr)
            history = combined[-3:]
        # Opposite polarities still contain energy. Do not downmix before analysis.
        power = np.einsum('ij,ij->i', x, x)/f.channels
        starts = np.arange(min(sr, 1000))*sr//min(sr, 1000)
        starts = starts[starts < len(x)]
        envelope = np.add.reduceat(power, starts)/np.diff(np.r_[starts, len(x)])
        yield pos, x, power, starts, envelope, gates


def _spectrum(x, window):
    # Half-overlapped sine windows retain edge impulses, including one-frame files.
    n = len(window)
    padded = np.pad(x, ((n//2, n//2), (0, 0)))
    frames = np.lib.stride_tricks.sliding_window_view(padded, n, axis=0)[::n//2]
    power = (abs(np.fft.rfft(frames*window))**2).sum(axis=(0, 1))
    power[[0, -1]] *= .5
    return power


def _stereo(gram, sums, frames):
    if len(gram) != 2:
        return None
    left, right = gram.diagonal()
    result = dict(right_minus_left_db=None, zero_corr=None, relative_residual=None,
                  same_up_to_gain=None)
    if min(left, right) > 0:
        # Compare unit-norm waveforms without fitting a delay or flipping polarity.
        cosine = np.clip(gram[0, 1]/sqrt(left*right), -1., 1.)
        residual = sqrt(2-2*cosine)
        result.update(right_minus_left_db=_db(sqrt(right/left)),
                      relative_residual=round(residual, 8), same_up_to_gain=residual < 1e-4)
        cov = gram - np.outer(sums, sums)/frames
        if np.all(cov.diagonal() > gram.diagonal()*1e-12):
            corr = cov[0, 1]/sqrt(cov[0, 0]*cov[1, 1])
            result['zero_corr'] = round(float(np.clip(corr, -1., 1.)), 6)
    return result


def _profile(f):
    sr, frames = f.samplerate, len(f)
    if not frames or f.channels not in (1, 2) or not 0 < sr <= 384000:
        raise ValueError('Need nonempty mono or stereo audio at a supported rate')
    n = max(32, 2*round(.02*sr))
    window = np.sin(np.pi*(np.arange(n)+.5)/n)
    spectrum = np.zeros(n//2+1)
    gram = np.zeros((f.channels, f.channels))
    sums = np.zeros(f.channels)
    # Keep a compact map of actual measurements, even for multi-hour recordings.
    parts = min(8, ceil(frames/(4*sr)))
    ends = {round(i*frames/(parts*sr))*sr for i in range(1, parts)} | {frames}
    intervals = []
    part_peak = part_energy = start = 0
    peak = total = strongest = absolute_sum = absolute_count = 0
    silent_prefix = True
    for pos, x, power, starts, env, gates in _blocks(f):
        block_peak = float(abs(x).max())
        peak = max(peak, block_peak)
        part_peak = max(part_peak, block_peak)
        energy = power.sum()
        part_energy += energy
        total += energy
        end = pos+len(x)
        if end in ends:
            intervals.append(dict(start_s=start/sr, end_s=end/sr, peak_dbfs=_db(part_peak),
                                  rms_dbfs=_db(sqrt(part_energy/(end-start)))))
            part_peak = part_energy = 0
            start = end
        if block_peak:
            if pos < 4*sr:
                silent_prefix = False
            strongest = max(strongest, env.max())
            spectrum += _spectrum(x, window)
            gram += x.T @ x
            sums += x.sum(axis=0)
        above = gates[gates >= _ABSOLUTE]
        absolute_sum += above.sum()
        absolute_count += len(above)

    onset = high = last = q05 = q95 = lufs = centroid = None
    if peak:
        # A second streaming pass applies global thresholds without storing the
        # sequence of blocks. Timing is in ms, relative to the untrimmed source.
        gate = max(_ABSOLUTE, .1*absolute_sum/max(1, absolute_count))
        elapsed = gated_sum = gated_count = 0
        for pos, x, power, starts, env, gates in _blocks(f):
            above = gates[gates > gate]
            gated_sum += above.sum()
            gated_count += len(above)
            # Use Scope's −30 dB onset. Attack stops at the first −3 dB crossing
            # so repeated peaks do not move it later. Tail extends to the last
            # −40 dB block and can include gaps or later events in a loop.
            if onset is None and env.max() >= strongest*.001:
                onset = pos+int(starts[np.argmax(env >= strongest*.001)])
            if high is None and env.max() >= strongest*10**(-.3):
                high = pos+int(starts[np.argmax(env >= strongest*10**(-.3))])
            active = np.flatnonzero(env >= strongest*.0001)
            if len(active):
                last = pos+int(np.r_[starts, len(x)][active[-1]+1])
            if q95 is None:
                energy = elapsed+power.cumsum()
                if q05 is None and energy[-1] >= .05*total:
                    q05 = pos+int(energy.searchsorted(.05*total))
                if energy[-1] >= .95*total:
                    q95 = pos+int(energy.searchsorted(.95*total))
                elapsed = energy[-1]
        if gated_count:
            lufs = round(-.691+10*log10(gated_sum/gated_count), 2)
        spectrum /= spectrum.sum()
        centroid = round(float(spectrum @ np.fft.rfftfreq(n, 1/sr)), 2)
    bins = np.searchsorted(_EDGES, np.fft.rfftfreq(n, 1/sr), side='right')
    fractions = np.bincount(bins, weights=spectrum, minlength=len(_BANDS))
    def ms(frame):
        return round(1000*frame/sr, 3) if frame is not None else None
    return dict(silent=not peak, silent_prefix=silent_prefix, onset_ms=ms(onset),
                attack_ms=ms(high-onset) if peak else None, tail_ms=ms(last-high) if peak else None,
                energy_05_ms=ms(q05), energy_95_ms=ms(q95), peak_dbfs=_db(peak),
                rms_dbfs=_db(sqrt(total/frames)), lufs=lufs, centroid_hz=centroid,
                band_energy=dict(zip(_BANDS, fractions.round(8).tolist())),
                stereo=_stereo(gram, sums, frames), intervals=intervals)


def enrich(path, row):
    """Preserve Scope's prefix measurements and add a separate full-file profile."""
    with sf.SoundFile(path) as f:
        return {**row, 'profile': _profile(f)}


def _features(p):
    # Cumulative energy keeps adjacent bands closer than distant bands. Amplitude
    # and leading silence are excluded so a louder copy gets no advantage.
    bands = np.cumsum([p['band_energy'][name] for name in _BANDS])[:-1]
    residual = (p['stereo'] or {}).get('relative_residual') or 0
    return np.r_[bands, log2(1+p['centroid_hz'])/3, residual/2,
                 log2(1+p['energy_95_ms']-p['energy_05_ms'])/5,
                 log2(1+p['attack_ms'])/6, log2(1+p['tail_ms'])/7]


def neighbors(anchor, candidates, limit=6, diverse=False):
    """Return IDs by acoustic proximity, or spread a selection by farthest-first search."""
    ids = sorted(k for k, row in candidates.items() if not row['profile']['silent'])
    if not ids or limit <= 0:
        return []
    values = np.stack([_features(candidates[k]['profile']) for k in ids])
    anchored = anchor is not None and not anchor['profile']['silent']
    center = _features(anchor['profile']) if anchored else values.mean(axis=0)
    distances = np.linalg.norm(values-center, axis=1)
    if not diverse:
        return [ids[i] for i in np.argsort(distances, kind='stable')[:limit]]
    # An explicit anchor is already heard. Otherwise start with the most central ID.
    selected = []
    i = distances.argmax() if anchored else distances.argmin()
    if not anchored:
        distances.fill(np.inf)
    for _ in range(min(limit, len(ids))):
        selected.append(ids[i])
        distances = np.minimum(distances, np.linalg.norm(values-values[i], axis=1))
        distances[i] = -1
        i = distances.argmax()
    return selected
