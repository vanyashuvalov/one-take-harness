"""Nondestructive performance changes and phrase provenance."""
from math import isfinite

from score import pitch


class Variations:
    _moves = ()

    def vary(self, start=None, end=None, *, transpose=0, key=None, gain=1, shift=0, ms=0, rate=1):
        """Copy a phrase, changing only the chosen onsets. Unbounded ends include pickups."""
        if (start is not None and end is not None and end <= start) or rate <= 0:
            raise ValueError("Use an increasing range and positive playback rate")
        if not all(isfinite(v) for v in (start, end, transpose, gain, shift, ms, rate) if v is not None):
            raise ValueError("Use finite changes")
        other = self.copy()
        other._moves += ('vary',)
        for e in other.events:
            if (start is not None and e.beat < start) or (end is not None and e.beat >= end):
                continue
            if transpose:
                if e.pitch is None:
                    raise ValueError("Use rate for a sample hit")
                e.pitch = pitch(e.pitch, key) + transpose
            if rate != 1 and e.pitch is not None:
                raise ValueError("Use transpose for a note")
            e.gain *= gain
            e.rate *= rate
            e.beat += shift
            e.ms += ms
        return other

    def rewrite(self, start, end=None, *, notes=None, hits=None):
        """Replace onsets in a local window. Supplied rows start at zero in that window."""
        end = self.beats if end is None else end
        if not isfinite(start) or not isfinite(end) or end <= start or end > self.beats:
            raise ValueError("Give an increasing window ending within the phrase")
        if notes is not None and hits is not None:
            raise ValueError("Choose notes or hits for one part")
        other = self.copy()
        other._moves += ('rewrite',)
        other.events = [e for e in other if not start <= e.beat < end]
        rows = other.notes(notes, beats=end-start) if notes is not None else other.hits(
            () if hits is None else hits, beats=end-start)
        # Preserve held notes and allow tiny offsets across the edit boundary.
        for point in rows:
            if not 0 <= point.beat < end-start:
                raise ValueError("Replacement beats start at zero inside the window")
            point.beat += start
            other.events.append(point)
        other.events.sort(key=lambda e: e.beat)
        return other


def usage(events, parts, end):
    """Count surviving (lane, phrase family, start) placements, never tool invocations."""
    from collections import Counter
    groups = {}
    for e in events:
        if e.part in parts and e.beat < end and getattr(e, 'family', None) is not None:
            groups.setdefault((e.part, e.family, e.anchor), set()).update(e.moves)
    families = Counter((name, family) for name, family, _ in groups)
    return dict(placements=len(groups), families=len(families),
                recurring=sum(n > 1 for n in families.values()),
                variants=dict(Counter(op for moves in groups.values() for op in moves)))
