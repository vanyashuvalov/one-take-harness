"""Nearest-root pitched instruments backed by immutable Sound Box recordings."""
from collections.abc import Mapping
from copy import copy
from math import isfinite, log2
from numbers import Real
from pathlib import Path
import re

from music import load
from score import key as midi
from soundbox import AUDIO
from studio import voice


def _pitch(value):
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (Real, str)):
        raise ValueError('Expected a MIDI number or an absolute note such as Eb4')
    note = midi(value)
    if not isfinite(note):
        raise ValueError('Expected a finite pitch')
    return int(note) if note == int(note) else note


def _folder(folder):
    """Accept keys_C4.wav, keys_60.wav or C4.wav. Never infer pitch from audio."""
    groups = {}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in AUDIO:
            continue
        match = re.search(r'(?:^|[ _-])([A-Ga-g][#b♯♭]?-?\d+|\d+)$', path.stem)
        if match:
            groups.setdefault(_pitch(match[1]), []).append(path)
    return groups


def _index(take):
    if isinstance(take, bool) or not isinstance(take, int) or take < 0:
        raise ValueError('Use a nonnegative integer take index')
    return take


class Bank:
    """Pass to Session.add like a voice. Each root takes a path, ID or ordered takes.

    Bank(box, {'C4': [soft, bright], 67: high}).take(1) selects the second take
    where available. A folder groups trailing MIDI or note names in filename order.
    """
    def __init__(self, box, roots, *, title=None, attack=.003, release=.12, cents=None):
        with box.operation('bank.create') as log:
            if isinstance(roots, (str, Path)):
                folder = Path(roots)
                roots = _folder(folder)
                title = title or folder.name
            if not isinstance(roots, Mapping) or not roots:
                raise ValueError('Supply recorded MIDI roots or a folder with names like keys_C4.wav')
            if not all(isfinite(t) and t >= 0 for t in (attack, release)):
                raise ValueError('Use finite nonnegative attack and release times in seconds')
            self._box = box
            self.title = str(title or 'Bank')
            self._env = dict(attack=attack, release=release)
            self._players = {}
            self._take = 0
            self._paths = {}
            for note, source in roots.items():
                root = _pitch(note)
                if not isinstance(root, int) or not 0 <= root <= 127 or root in self._paths:
                    raise ValueError(f'Expected a distinct integer MIDI root 0-127, got {note!r}')
                files = source if isinstance(source, (list, tuple)) else [source]
                if not files:
                    raise ValueError(f'No recordings for MIDI root {root}')
                # Pin before playback. Two aliases of one recording are a single take.
                self._paths[root] = tuple(dict.fromkeys(box.path(f) for f in files))
            self.roots = {root: self._paths[root][0] for root in sorted(self._paths)}
            self.cents = {int(k):float(v) for k,v in (cents or {}).items()}
            if any(k not in self.roots or not isfinite(v) or abs(v)>100 for k,v in self.cents.items()):
                raise ValueError('Expected cents per recorded root')
            self.ids = list(dict.fromkeys(p.stem for r in self.roots for p in self._paths[r]))
            log.update(roots=list(self.roots), ids=self.ids)

    def _nearest(self, key):
        # A midpoint always plays the lower recording, regardless of input order.
        return min(self.roots, key=lambda root: (abs(key-root), root))

    def _path(self, root, take):
        group = self._paths[root]
        return group[(self._take if take is None else _index(take)) % len(group)]

    def at(self, key, *, take=None):
        """Pinned recording for a MIDI key or absolute note before transposition."""
        return self._path(self._nearest(_pitch(key)), take)

    def take(self, index):
        """Return a player with a fixed alternate, independent of render order."""
        other = copy(self)
        other._take = _index(index)
        if other._take != self._take:
            other.__dict__.pop('ref',None)
        return other

    def recipe(self):
        """Local content IDs reproduce this performance without fetching anything."""
        return dict(title=self.title, provider=getattr(self,'provider_id',None),
                    take=self._take, env={**self._env, **({'cents':self.cents} if self.cents else {})},
                    files={str(k):[p.stem for p in group] for k,group in self._paths.items()})

    def describe(self, keys=None):
        """Recorded roots and signed playback shifts in semitones, without rendering."""
        report = dict(title=self.title, roots=list(self.roots), recordings=len(self.ids),
                      range=[min(self.roots), max(self.roots)], take=self._take)
        if keys is not None:
            keys = [keys] if isinstance(keys, (Real, str)) else keys
            report['notes'] = []
            for note in dict.fromkeys(_pitch(k) for k in keys):
                root = self._nearest(note)
                report['notes'].append(dict(key=note, root=root, transpose=note-root-self.cents.get(root,0)/100))
        return report

    def __call__(self, hz, seconds, sr, *, take=None):
        if not all(isfinite(x) and x > 0 for x in (hz, seconds, sr)):
            raise ValueError('Use positive finite frequency, duration and sample rate')
        # Hz conversion noise must not change the chosen sample at a midpoint.
        root = self._nearest(round(69+12*log2(hz/440), 9))
        path = self._path(root, take)
        # Keep only played voices alive, including across take variants. Passing
        # the decoded audio avoids another import and cache eviction on long banks.
        if (root, path) not in self._players:
            self._players[root, path] = voice(load(path), root+self.cents.get(root,0)/100, **self._env)
        return self._players[root, path](hz, seconds, sr)
