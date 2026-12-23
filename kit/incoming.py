"""Compact, local Scope measurements for newly received audio."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import sys
from threading import Lock

_seen = {}
_lock = Lock()
_silent = ContextVar('silent', default=False)


@contextmanager
def silent():
    """Reopening known sounds must not repeat their measurements to the agent."""
    token = _silent.set(True)
    try:
        yield
    finally:
        _silent.reset(token)


def measure(path):
    import soundfile as sf
    from scope import analyze

    info = sf.info(path)
    # A short prefix keeps long loops and recordings bounded. Mark all truncated measurements.
    if not 0 < info.samplerate <= 384000:
        raise ValueError("Unsupported sample rate")
    row, *_ = analyze(path, end=4)
    row.update(file_seconds=round(info.duration, 4), prefix_only=info.duration > 4)
    return row


def summary(row):
    def fmt(value):
        return "-" if value is None else str(value)

    duration = ("first 4s of " if row["prefix_only"] else "") + str(row["file_seconds"]) + "s"
    profile = row.get("profile")
    if profile:
        from soundview import card
        return json.dumps(card(row), separators=(',', ':'), allow_nan=False)
    if row["rms_dbfs"] is None:
        return duration + " silent"
    stereo = row["stereo"]["full"] or {}
    channels = "mono" if row["channels"] == 1 else (
        f'R-L={fmt(stereo.get("right_minus_left_db"))}dB corr={fmt(row["lr_correlation"])}')
    peaks = ",".join(map(str, row["spectral_peaks_hz"])) or "-"
    return (f'{duration} onset/peak/E95={row["onset_ms"]}/{row["envelope_peak_ms"]}/{row["energy_95_ms"]}ms '
            f'peak/rms={row["peak_dbfs"]}/{row["rms_dbfs"]}dBFS '
            f'peaks={peaks}Hz >4k={fmt(row["above_4k_pct"])}% {channels}')


def _emit(*parts):
    if _silent.get():
        return
    try:
        print("[Scope]", *parts, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # A closed diagnostic stream must not interrupt a download.


def announce(path, label=None, *, credit=None):
    """Return full measurements while keeping path-based APIs and stdout unchanged."""
    path = Path(path)
    name = json.dumps(str(label or path), ensure_ascii=False)
    try:
        resolved = path.resolve()
        stat = resolved.stat()
        stamp = stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns
        with _lock:
            if not credit and _seen.get(resolved, (None,))[0] == stamp:
                return _seen[resolved][1]
        from soundbox import active
        box = active()
        if box is None:
            row = measure(resolved)
        else:
            pinned = box.add(resolved, credit=credit)
            record = box.info(pinned)
            row = record['analysis']
            if row is None:
                _emit(name, 'unavailable', record['error'])
                return None
            row.update(file=path.name, sound_id=record['id'], version=record['version'])
            name = record['id'][:12] + ' ' + name
        text = summary(row)
        with _lock:
            if _seen.get(resolved, (None,))[0] != stamp:
                _seen[resolved] = (stamp, row)
                _emit(name, text)
                if box:
                    box.event('summary.stderr', 'attempted', id=record['id'])
        return row
    except Exception as exc:
        # Analysis must never turn a licensed download into a failed one or trigger substitution.
        _emit(name, "unavailable", type(exc).__name__)
        return None
