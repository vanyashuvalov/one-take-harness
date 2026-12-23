"""Commit a detached performance edit without merging adjacent placements."""
from contextlib import contextmanager
from dataclasses import replace
from math import isclose, nextafter

from music import Event


def _selection(song, part, start, end):
    selected = []
    for event in song.events:
        if event.part != part:
            continue
        at = getattr(event, 'anchor', None)
        if at is None:
            if start <= event.beat < end:
                selected.append(event)
            continue
        # Never silently drop the hidden half of a longer phrase on commit.
        stop = at + event.span
        if at >= end or (at < start and stop <= start + 1e-8):
            continue
        if at < start or stop > end + 1e-8:
            unit = song.beats_per_bar
            raise ValueError(f'Edit the full pattern on {part}: include bar={at/unit:g}, '
                             f'bars={event.span/unit:g}')
        selected.append(event)
    return selected


def _record(event, owner):
    if getattr(owner, 'anchor', None) is None:
        # Editing a direct performance does not turn the entire selection into a clip.
        return Event(event.part, event.beat, event.source, event.gain, event.pan,
                     event.duration, event.offset, event.rate, event.key)
    return replace(event, anchor=owner.anchor, span=owner.span, family=owner.family, moves=owner.moves)


@contextmanager
def edit(session, part, *, bar=0, bars=1, key=None):
    """Edit full placements and direct attacks. Commit only on successful exit."""
    start, end = session._span(bar, bars)
    session._hold(part, 'notes')
    song = session.song
    old = _selection(song, part, start, end)
    pattern = session.pattern(part, bar=bar, bars=bars)
    # Keep references even if the editor deletes a point. Python may reuse its id.
    points = tuple(pattern)
    owners = {id(p): e for p, e in zip(points, sorted(old, key=lambda e: e.beat), strict=True)}
    yield pattern

    if old != _selection(song, part, start, end) or not isclose(pattern.beats, end-start):
        raise ValueError('The target placements changed while editing')
    anchors = {e.anchor: e for e in old if getattr(e, 'anchor', None) is not None}
    placements = sorted(anchors.values(), key=lambda e: e.anchor, reverse=True)
    compiled = pattern.compile(part, session[part].source, start, song.bpm, key or song.key)
    updates, additions = {}, []
    # Stage all changes before touching the score. In-place updates preserve
    # summation order, and unrelated concurrent edits remain in the live song.
    for point, event in zip(pattern, compiled, strict=True):
        owner = owners.get(id(point))
        if owner is None:
            # Use the notated beat before microtiming. A pickup outside the selection
            # can follow its edge placement. Additions in gaps stay independent.
            t = min(max(start+point.beat, start), nextafter(end, start))
            owner = next((e for e in placements if e.anchor <= t < e.anchor + e.span), None)
            additions.append(_record(event, owner))
        elif owner in updates:
            additions.append(_record(event, owner))
        else:
            updates[owner] = _record(event, owner)
    session._fits([*updates.values(), *additions])
    deleted = set(old) - updates.keys()
    song.events = [updates.get(e, e) for e in song.events if e not in deleted] + additions
    if session._box is not None:
        session._box.event('session.edit', session=session._session, part=part, bar=bar, bars=bars)
