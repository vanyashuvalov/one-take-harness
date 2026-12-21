"""Local Basic Pitch note evidence on a shared clock. No stem or melody labels."""
import argparse
import hashlib
import importlib.util
import math
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly


def model():
    import onnxruntime as ort

    # Read only Spotify's model asset. The Python package imports other runtimes.
    spec = importlib.util.find_spec("basic_pitch")
    if not spec or not spec.origin:
        raise RuntimeError("Install basic-pitch==0.4.0 with --no-deps for its model file")
    path = Path(spec.origin).parent / "saved_models/icassp_2022/nmp.onnx"
    if hashlib.sha256(path.read_bytes()).hexdigest() != "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec":
        raise ValueError("Unexpected Basic Pitch model. Check the version and tensor mapping.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def evidence(engine, path, start, end, channel="mid"):
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        a, b = round(start*sr), round(end*sr)
        if not 0 <= a < b <= len(f) or f.channels not in (1, 2):
            raise ValueError("Use a valid mono or stereo time range in seconds")
        if channel == "side" and f.channels != 2:
            raise ValueError("Side needs a stereo recording")
        # Context on both edges preserves attacks at the requested boundaries.
        left = max(0, a-sr)
        f.seek(left)
        x = f.read(b+sr-left, dtype="float32", always_2d=True)
    y = (x[:,0]-x[:,1])*.5 if channel == "side" else x.mean(1)
    if not np.isfinite(y).all():
        raise ValueError("Non-finite audio")
    divisor = math.gcd(sr, 22050)
    y = resample_poly(y, 22050//divisor, sr//divisor)
    # ICASSP 2022 uses 43844 samples and 172 frames. Trim 15 frames per
    # edge and anchor every window independently to avoid cumulative drift.
    pad, hop, size = 15*256, 43844-30*256, 43844
    data = np.pad(y, (pad, size))
    rows, times = [], []
    for i in range(0, len(y), hop):
        batch = data[None, i:i+size, None]
        notes, attacks = engine.run(["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
                                    {engine.get_inputs()[0].name: batch})
        rows.append(np.stack([notes[0,15:-15], attacks[0,15:-15]], axis=1))
        times.append(left/sr + (i+np.arange(142)*256)/22050)
    t = np.concatenate(times)
    keep = (t >= start) & (t < end)
    return t[keep], np.concatenate(rows)[keep]


def label(n):
    return "C C# D D# E F F# G G# A A# B".split()[n%12] + str(n//12-1)


def grid(t, scores, start, end, step, low=21, high=108, threshold=.2):
    if step <= 0 or not 21 <= low <= high <= 108 or not 0 <= threshold <= 1:
        raise ValueError("Expected positive step, MIDI 21..108 and threshold 0..1")
    for edge in np.arange(start, end, step):
        ix = scores[(t >= edge) & (t < edge+step)]
        if not len(ix):
            continue
        # Preserve concurrent pitches. A loud chord tone need not be the lead.
        level = ix[:,0].mean(axis=0)
        attack = ix[:,1].max(axis=0)
        yield float(edge), [(int(j+21),float(level[j]),float(attack[j]))
                            for j in np.argsort(-level)
                            if low <= j+21 <= high and level[j] >= threshold]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("files", nargs="+")
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--end", type=float, required=True)
    p.add_argument("--step", type=float, default=.1, help="seconds")
    p.add_argument("--low", type=int, default=21)
    p.add_argument("--high", type=int, default=108)
    p.add_argument("--threshold", type=float, default=.2)
    p.add_argument("--channel", choices=["mid","side"], default="mid")
    args = p.parse_args()
    engine = model()
    print("seconds | " + " | ".join(args.files) + "   note:mean activation/peak onset")
    columns = []
    for path in args.files:
        t, scores = evidence(engine, path, args.start, args.end, args.channel)
        columns.append(dict(grid(t,scores,args.start,args.end,args.step,args.low,args.high,args.threshold)))
    for edge in columns[0]:
        print(f"{edge:.3f}", *(" ".join(f"{label(n)}:{v:.2f}/{a:.2f}" for n,v,a in c.get(edge,[])[:6]) or "-"
                               for c in columns), sep=" | ")
