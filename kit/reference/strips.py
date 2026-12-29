"""One source clock for a passage spectrogram and three text energy traces."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.fft import rfft
import soundfile as sf


_BANDS = ('Low', 'Mid', 'High')
_RAMP = '·▁▂▃▄▅▆▇█'
_COLORS = [(14, 21, 36), (41, 50, 94), (96, 71, 146), (188, 82, 123),
           (241, 133, 87), (255, 225, 143)]


def _measure(x, rate, cells):
    # Ten evenly spaced spectra per character. Average channel powers so a
    # wide signal remains visible even when summing the channels would cancel it.
    size = 2 ** round(np.log2(rate * .08))
    win = np.hanning(size).astype('f')
    centers = ((np.arange(cells * 10) + .5) * len(x) / (cells * 10)).astype(int)
    windows = np.lib.stride_tricks.sliding_window_view(
        np.pad(x, ((size // 2, size // 2), (0, 0))), size, axis=0)
    power = np.empty((len(centers), size // 2 + 1), dtype='f')
    for i in range(0, len(centers), 64):
        block = windows[centers[i:i + 64]]
        power[i:i + 64] = np.mean(abs(rfft(block * win)) ** 2, axis=1)
    frequencies = np.fft.rfftfreq(size, 1 / rate)
    cuts = np.searchsorted(frequencies, [150, 3500])
    bands = np.add.reduceat(power, [0, *cuts], axis=1)
    # Log-frequency rows retain narrow peaks. Neighbouring rows at the bottom
    # can share the same frequency bin at this time resolution.
    edges = np.geomspace(30, rate / 2, 241)
    bins = np.searchsorted(frequencies, edges)
    heat = np.maximum.reduceat(power, bins[:-1], axis=1).T[::-1]

    def level(p):
        peak = max(float(p.max()), 1e-20)
        return np.clip(1 + 10 / 54 * np.log10(np.maximum(p / peak, 1e-8)), 0, 1)

    # Averaging clipped dB exposes brief dropouts even across a cell boundary.
    strips = level(bands).reshape(cells, 10, 3).mean(axis=1).T
    return level(heat), strips, bands.reshape(cells, 10, 3).mean(axis=1)


def _intervals(flags, start, seconds):
    cells = len(flags)
    edges = np.flatnonzero(np.diff(np.r_[False, flags, False])).reshape(-1, 2)
    return [(start + a * seconds / cells, start + b * seconds / cells)
            for a, b in edges if (b - a) * seconds / cells >= .5]


def _drops(power, strips, start, seconds):
    # A fade lowers every band. Compare each band's share of the remaining signal
    # before display clipping, so a deeper loss within a quiet section stays visible.
    total = power.sum(axis=1)
    active = total > max(1e-18, total.max() * 1e-5)
    if not active.any():
        return []
    shares = 10 * np.log10(np.maximum(power / np.maximum(total[:, None], 1e-18), 1e-12))
    result = []
    for name, values, share in zip(_BANDS, strips, shares.T):
        base = np.quantile(values, .9)
        usual = np.quantile(share[active], .8)
        if usual >= -32:
            spans = _intervals(active & (share <= usual - 45), start, seconds)
            if spans:
                result.append((name + ' share drop', spans))
        if base >= .4:
            spans = _intervals(values <= max(.02, base - .5), start, seconds)
            if spans:
                result.append((name + ' quiet', spans))
    if not result:
        return []
    lines = ['Intervals ≥0.5 s. Share drop = ≥45 dB below the band’s 80th percentile share '
             'while the mix is active. Quiet = roughly 27 dB below its 90th percentile level, '
             'including fades. Times describe energy only.']
    for label, spans in result:
        lines.append(label + ' (s) ' + ', '.join(f'{a:.2f}–{b:.2f}' for a, b in spans[:10])
                     + (' (first 10)' if len(spans) > 10 else ''))
    return lines


def _color(values):
    stops = np.linspace(0, 1, len(_COLORS))
    rgb = np.stack([np.interp(values, stops, c) for c in zip(*_COLORS)], axis=-1)
    return Image.fromarray(rgb.astype('uint8'))


def render(wav, png, *, start=0):
    """Write a spectral PNG and return Markdown. Pass start in source seconds."""
    x, rate = sf.read(wav, dtype='float32', always_2d=True)
    if rate < 12000 or not len(x) or x.shape[1] > 2 or not np.isfinite(x).all():
        raise ValueError('Expected a finite mono or stereo passage at 12 kHz or higher')
    seconds = len(x) / rate
    divisions = next((d for d in (6, 5, 4) if seconds % d == 0), 6)
    cells = divisions * max(10, round(min(120, seconds * 10) / divisions))
    heat, strips, power = _measure(x, rate, cells)
    times = [f'{start + seconds * i / divisions:.3f}'.rstrip('0').rstrip('.') for i in range(divisions + 1)]
    image = Image.new('RGB', (1376, 484), '#080f1b')
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=17)
    small = ImageFont.load_default(size=15)

    def label(x, y, text, anchor='lm', face=font):
        draw.text((x, y), text, fill='#dae4f1', font=face, anchor=anchor)

    label(24, 25, 'Spectrum  /  Hz')
    image.paste(_color(np.linspace(0, 1, 170)[None]).resize((170, 12)), (1090, 19))
    label(1078, 25, '-54 dB', 'rm', small)
    label(1272, 25, 'Peak', face=small)
    left, width = 104, 1200
    image.paste(_color(heat).resize((width, 240), Image.Resampling.NEAREST), (left, 52))
    for freq in (40, 100, 250, 500, 1000, 2000, 4000, 8000, 16000):
        if freq <= rate / 2:
            y = 52 + 240 * np.log(rate / 2 / freq) / np.log(rate / 60)
            label(left - 12, y, str(freq), 'rm', small)
    for row, (name, values) in enumerate(zip(_BANDS, strips)):
        y = 310 + row * 30
        label(left - 12, y + 11, name, 'rm')
        image.paste(_color(values[None]).resize((width, 22), Image.Resampling.NEAREST), (left, y))
    label(16, 417, 'sec', face=small)
    grid = ImageDraw.Draw(image, 'RGBA')
    for i, t in enumerate(times):
        x = left + i * width // divisions
        if 0 < i < divisions:
            grid.line((x, 52, x, 392), fill=(245, 248, 255, 39))
        draw.line((x, 396, x, 402), '#8796a8')
        label(x, 417, t, 'mm', small)
    label(24, 457, 'Low < 150 Hz     Mid 150-3500 Hz     High 3500 Hz and up', face=small)
    label(1304, 457, 'Relative dB. One peak for the spectrum, one shared across all three bands.', 'rm', small)
    # Indexed heatmap preserves the time grid while reducing transport size.
    image.quantize(128, dither=Image.Dither.NONE).save(png, format='PNG')
    ticks = ''.join(t.ljust(cells // divisions) for t in times[:-1]) + times[-1]
    rows = [f'{name:<6}' + ''.join(_RAMP[i] for i in np.rint(values * 8).astype(int))
            for name, values in zip(_BANDS, strips)]
    return '\n'.join([f'Band levels · 150 and 3500 Hz splits · {seconds / cells:.3g} s per cell. '
                       f'{_RAMP} from −54 dB or lower to peak.', '',
                       '```text', 'Sec   ' + ticks, *rows, '```'] +
                     _drops(power, strips, start, seconds))


def aligned_changes(first, second, *, start=0):
    """Describe edits shared-clock exports can establish. Never align unrelated songs by tempo."""
    # Require bit-identical, non-silent PCM in at least half of the active blocks.
    # Common digital silence, similar grooves or matching lengths are insufficient.
    with sf.SoundFile(first) as a, sf.SoundFile(second) as b:
        if ((a.samplerate, a.channels, len(a)) != (b.samplerate, b.channels, len(b))
                or a.samplerate != 44100 or a.channels != 2 or len(a) > a.samplerate * 61):
            return []
        block = a.samplerate // 10
        changed, active = [], []
        for x, y in zip(a.blocks(block, dtype='int16'), b.blocks(block, dtype='int16')):
            changed.append(not np.array_equal(x, y))
            active.append(bool(x.any() or y.any()))
        equal = sum(active) - sum(changed)
        if not any(changed) or equal < max(10, sum(active) / 2):
            return []
        spans = np.flatnonzero(np.diff(np.r_[False, changed, False])).reshape(-1, 2)
        rows = []
        # A 100 ms cell is the timing resolution, not a claim about note boundaries.
        window = np.hanning(block).astype('f')[None, :, None]
        def levels(f, lo, hi):
            f.seek(lo * block)
            x = f.read((hi - lo) * block, dtype='float32', fill_value=0)
            spectrum = abs(rfft(x.reshape(-1, block, 2) * window, axis=1)) ** 2
            power = np.add.reduceat(spectrum.mean(axis=(0, 2)), [0, 15, 350])
            return 10 * np.log10(np.maximum(power, 1e-12))
        for lo, hi in spans[:10]:
            delta = levels(a, lo, hi) - levels(b, lo, hi)
            # Bound very large values caused by the numerical floor of a silent band.
            delta[abs(delta) < .05] = 0
            values = [f'{v:+.1f}' if abs(v) < 90 else ('≥+90' if v > 0 else '≤-90') for v in delta]
            end = min(hi / 10, len(a) / a.samplerate)
            rows.append(f'{start + lo / 10:g}–{start + end:g} s · ' + ' / '.join(values))
        if len(spans) > 10:
            rows.append(f'{len(spans) - 10} more changed intervals omitted.')
        return rows
