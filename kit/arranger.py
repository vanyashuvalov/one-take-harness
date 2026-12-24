"""Arrange phrases and direct performances on the same clock."""
from collections.abc import Mapping
from math import isfinite

from score import ownership, shifted


class Arranger:
    def sequence(self, *blocks, repeats=1, replace=False):
        """Place dictionaries consecutively. Each block spans its longest part."""
        from pattern import Pattern
        if not blocks or type(repeats) is not int or repeats < 1:
            raise ValueError("Give one or more scenes and a positive repeat count")
        s = self.session
        for name in {name for parts in blocks if isinstance(parts, Mapping) for name in parts}:
            s._hold(name, 'notes')
        plan = []
        for parts in blocks:
            if not isinstance(parts, Mapping) or not parts or not all(isinstance(p, Pattern) for p in parts.values()):
                raise ValueError("Use a mapping of instruments to Patterns in each block")
            plan.append((parts, max(p.beats for p in parts.values()) / s.song.beats_per_bar))
        # A later invalid chord or lane must not leave the first blocks in the song.
        # Compile against a branch without publishing intermediate placements.
        draft = s.branch()
        draft._box = None
        at = self.index
        for _ in range(repeats):
            for parts, bars in plan:
                draft.scene(parts, bar=at, bars=bars, key=self.key, replace=replace)
                at += bars
        s.song.events = draft.song.events
        if s._box is not None:
            s._box.event('bar.sequence', session=s._session, bar=self.index, blocks=len(plan),
                         repeats=repeats, bars=at-self.index, replace=replace)
        return self

    def place(self, part, pattern, *, repeats=1, replace=False):
        """Place independent repetitions, starting at this bar."""
        self.session.place(part, pattern, bar=self.index, repeats=repeats, replace=replace, key=self.key)
        return self

    def scene(self, patterns, *, bars=1, replace=False):
        self.session.scene(patterns, bar=self.index, bars=bars, replace=replace, key=self.key)
        return self

    def move(self, part, *, to, bars=1):
        return self._arrange('move', part, bars, to)

    def copy(self, part, *, to, bars=1):
        return self._arrange('copy', part, bars, to)

    def remove(self, part, *, bars=1):
        return self._arrange('remove', part, bars, None)

    def _arrange(self, action, part, bars, to):
        s = self.session
        parts = [part] if isinstance(part, str) else list(part)
        if not parts or not isfinite(bars) or bars <= 0:
            raise ValueError('Use named instruments and a positive span')
        for name in parts:
            s[name]
            s._hold(name, 'notes')
        lo, hi = s._span(self.index, bars)
        # Group by the original pattern start. A pickup or a late release travels
        # with its owner even when its sounding beat falls in another bar.
        source = [e for e in s.song.events if e.part in parts and lo <= ownership(e) < hi]
        if not source:
            unit = s.song.beats_per_bar
            for e in s.song.events:
                at = getattr(e, 'anchor', None)
                if e.part in parts and at is not None and at < lo < at+e.span:
                    raise ValueError(f'These bars belong to a pattern of {e.span/unit:g} bars that starts at bar {at/unit:g}. To change '
                                     f'only some of its notes: with s.edit({e.part!r}, bar={at/unit:g}, bars={e.span/unit:g}) as p: '
                                     f'p.remove(*[n for n in p if {lo-at:g} <= n.beat < {hi-at:g}])')
            raise ValueError(f'{", ".join(parts)}: nothing is written in the selected bars')
        additions = []
        if action != 'remove':
            if not isfinite(to) or to < 0:
                raise ValueError('Use a nonnegative destination bar')
            delta = s.song.bar(to) - lo
            additions = [shifted(e, delta) for e in source]
        # Stage before commit. A move can overlap its source without losing a copy.
        removed = set(source) if action != 'copy' else set()
        s.song.events = [e for e in s.song.events if e not in removed] + additions
        if s._box is not None:
            s._box.event('bar.' + action, session=s._session, parts=parts, bar=self.index, bars=bars, to=to)
        return self
