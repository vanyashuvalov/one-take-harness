"""Optional score interchange and linear stem checks. No voice model or network."""
import math
from numbers import Integral
import numpy as np


def score(events, *, bpm, singer, phonemizer, name='lead'):
    """One monophonic OpenUtau-Chiaki score. Events: (beat, length, MIDI, lyric)."""
    if not math.isfinite(bpm) or bpm <= 0 or not singer or not phonemizer:
        raise ValueError('Specify tempo, singer path or id, and verified phonemizer id')
    notes = []
    previous_end = 0
    for beat, length, key, text in events:
        # Round absolute boundaries once. Accumulated length rounding drifts on tuplets.
        pos, end = round(480*beat), round(480*(beat+length))
        if beat < 0 or pos < previous_end or end <= pos:
            raise ValueError('Keep one time-ordered voice per track, at least one tick per note')
        if isinstance(key, bool) or not isinstance(key, Integral) or not 0 <= key <= 127:
            raise ValueError('Expected an integer MIDI pitch')
        text = text.strip()
        if not text or (text == '+' and (not notes or pos != previous_end)):
            raise ValueError('A continuation needs a preceding connected syllable')
        notes.append(dict(lyric=text, tone=int(key), position=pos, duration=end-pos))
        previous_end = end
    if not notes:
        raise ValueError('Empty part')
    # Explicit start avoids an implicit bar offset relative to the instrumental.
    return dict(name=name, bpm=bpm, start=notes[0]['position'], singer=str(singer),
                phonemizer=phonemizer, notes=notes)


def sum_stems(*stems):
    """Mix arrays already sharing sample rate, start, length, gain and channel layout."""
    if not stems:
        raise ValueError('No stems')
    out = np.zeros_like(stems[0], dtype=np.float64)
    if out.ndim != 2 or out.shape[1] != 2 or not len(out):
        raise ValueError('Use nonempty stereo arrays (frames, 2)')
    for stem in stems:
        # A length mismatch may indicate a lost pickup or tail. Never hide it by trimming.
        if stem.shape != out.shape or not np.isfinite(stem).all():
            raise ValueError('Check stem alignment, channel layout and finite samples')
        out += stem
    return out
