"""Prepare an unnormalized WAV excerpt for listening, without running a player."""
import argparse
import base64
import json
import math
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

import numpy as np
import soundfile as sf


MODES = ('stereo', 'mono', 'left', 'right', 'mid', 'side')
ARRAY_RATE = 44100


def _window(length, native, start, seconds, target, notes):
    if not math.isfinite(start) or start < 0:
        raise ValueError('Start must be finite and nonnegative')
    if seconds is not None and (not math.isfinite(seconds) or seconds <= 0):
        raise ValueError('Duration must be finite and positive')
    # Round both absolute boundaries so adjacent requests share exactly one cut.
    first = round(start * native)
    last = length if seconds is None else round((start + seconds) * native)
    if last > length:
        notes.append('End shortened to the available audio.')
        last = length
    if first >= last:
        raise ValueError('The requested interval contains no audio frames')
    if target is None:
        target = native
    if isinstance(target, bool) or not isinstance(target, (int, np.integer)) or target <= 0:
        raise ValueError('Rate must be a positive integer in Hz')
    target = int(target)
    if native == target:
        return first, last, first, last, target

    # Include the FIR's neighborhood and start on the global polyphase grid.
    # Resampling a bare slice would reset phase and insert silence at its edges.
    stride = native // math.gcd(native, target)
    margin = math.ceil(16 * max(1, native / target))
    begin = max(0, (first - margin) // stride * stride)
    return first, last, begin, min(length, last + margin), target


def _array_frames(samples):
    if samples.ndim == 1:
        samples = samples[:, None]
    if not samples.shape[1]:
        raise ValueError('Expected (frames,) or (frames, channels)')
    if samples.dtype.kind == 'f' and samples.itemsize <= 8:
        return samples.astype('float64', copy=False), 'FLOAT' if samples.itemsize <= 4 else 'DOUBLE'
    # Integer arrays carry PCM codes. Use their full-scale unit, never their peak.
    if samples.dtype == np.uint8:
        return (samples.astype('float64') - 128) / 128, 'PCM_U8'
    if samples.dtype.kind == 'i' and samples.itemsize <= 4:
        bits = samples.itemsize * 8
        return samples.astype('float64') / 2**(bits - 1), f'PCM_{max(bits, 16)}'
    raise ValueError('Use floating-point audio or uint8, int8, int16 or int32 PCM')


def _channels(x, mode):
    if mode == 'stereo':
        return x
    if mode == 'mono':
        return x.mean(axis=1, keepdims=True)
    if x.shape[1] != 2:
        raise ValueError(f'{mode} requires a stereo source')
    if mode == 'left':
        return x[:, :1]
    if mode == 'right':
        return x[:, 1:]
    return (x[:, :1] + (x[:, 1:] if mode == 'mid' else -x[:, 1:])) / 2


def prepare(source, *, folder, start=0, seconds=None, mode='stereo', rate=None):
    """Copy a file or 44.1 kHz array. Default mode retains every source channel.

    Times are seconds. Mid and side are half the sum and difference of L and R.
    An explicit rate requests resampling. The original is never changed.
    """
    if mode not in MODES:
        raise ValueError(f'Unknown channel mode: {mode}')
    notes = []
    if isinstance(source, np.ndarray):
        if source.ndim not in (1, 2):
            raise ValueError('Expected (frames,) or (frames, channels)')
        native = ARRAY_RATE
        first, last, begin, end, rate = _window(len(source), native, start, seconds, rate, notes)
        x, subtype = _array_frames(source[begin:end])
    else:
        # Reopen each time because renders are often replaced at the same path.
        with sf.SoundFile(source) as f:
            native, subtype = f.samplerate, f.subtype
            first, last, begin, end, rate = _window(len(f), native, start, seconds, rate, notes)
            f.seek(begin)
            x = f.read(end - begin, always_2d=True, dtype='float64')
            if len(x) != end - begin:
                raise ValueError('Source ended before the requested frames could be read')
    if not np.isfinite(x).all():
        raise ValueError('Audio must contain only finite samples')
    if subtype not in ('PCM_U8', 'PCM_16', 'PCM_24', 'PCM_32', 'FLOAT', 'DOUBLE'):
        notes.append(f'WAV preserves decoded {subtype} audio. Seeking compressed sources may affect decoder precision.')
        # Many decoders return 32-bit floats. Keep wider data only when needed.
        subtype = 'FLOAT' if np.array_equal(x, x.astype('float32')) else 'DOUBLE'
    channels = x.shape[1]
    x = _channels(x, mode)
    if channels > 1 and mode in ('mono', 'mid', 'side'):
        # The half-sum of adjacent PCM codes may need one more bit.
        subtype = 'DOUBLE'
    if native != rate:
        from scipy.signal import resample_poly
        offset = begin * rate // native
        left = round(first * rate / native) - offset
        right = round(last * rate / native) - offset
        if right <= left:
            raise ValueError('The requested interval is shorter than one output frame')
        x = resample_poly(x, rate, native, axis=0)[left:right]
        notes.append(f'Resampled from {native} to {rate} Hz.')
        subtype = 'DOUBLE'
    peak = float(np.max(np.abs(x)))
    if not math.isfinite(peak):
        raise ValueError('Channel processing produced non-finite samples')
    if peak > 1:
        notes.append('Above 0 dBFS. Float WAV preserves the peak, but playback may clip.')

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, prefix='listen-', suffix='.wav', delete=False) as out:
        try:
            sf.write(out, x, rate, format='WAV', subtype=subtype)
        except Exception:
            Path(out.name).unlink(missing_ok=True)
            raise
    return dict(file=out.name, seconds=len(x)/rate, start=round(first*rate/native)/rate,
                rate=rate, channels=x.shape[1], mode=mode, frames=len(x), subtype=subtype,
                peak=peak, over_full_scale=peak > 1, notes=notes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--folder', type=Path, help='Output directory (default ./listen or temporary for --base64)')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--mode', choices=MODES, default='stereo')
    parser.add_argument('--rate', type=int)
    parser.add_argument('--base64', action='store_true', help='Print only the WAV as base64 instead of JSON')
    args = parser.parse_args()
    opts = dict(start=args.start, seconds=args.seconds, mode=args.mode, rate=args.rate)
    try:
        if args.base64:
            with TemporaryDirectory() as tmp:
                result = prepare(args.source, folder=args.folder or tmp, **opts)
                sys.stdout.buffer.write(base64.b64encode(Path(result['file']).read_bytes()))
        else:
            print(json.dumps(prepare(args.source, folder=args.folder or 'listen', **opts), allow_nan=False))
    except (ValueError, OSError, sf.SoundFileError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
