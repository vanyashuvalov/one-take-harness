"""The song on disk. song.json holds the whole arrangement, so any later session or agent can continue it."""
import atexit
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import numpy as np

from automation import Duck
import hints
from music import Event
from multisample import Bank
from pattern import PlacedEvent

FILE = 'song.json'
# What a listener can keep, and the saved fields behind each word.
GROUPS = dict(sound=('sound', 'align', 'mode', 'glide_ms', 'ranges'), notes=('notes', 'swing'),
              mix=('gain_db', 'pan', 'mute', 'effects', 'automation', 'ducks'))
_GROUP = {field: group for group, fields in GROUPS.items() for field in fields}
_REST = (None, None, 1., 0., 1., 0., None, 0., '', [])  # Defaults after the beat of a note row
_open = []


def say(text):
    print('[Song]', text, file=sys.stderr)


class Missing:
    """Stands in for a player that cannot be loaded. Playing it explains what to do."""
    def __init__(self, state, why):
        self.state, self.why = state, why
        self.__name__ = 'missing '+str(state.get('name') or state.get('custom'))

    def __call__(self, hz, seconds, sr):
        raise ValueError(f'{self.__name__}: {self.why}')


class MissingEffect:
    def __init__(self, state):
        self.state = state

    def __call__(self, audio):
        return audio


def _num(x):
    if x is None or isinstance(x, (str, bool)):
        return x
    if isinstance(x, (list, tuple)):
        return [_num(v) for v in x]
    x = float(x)
    return int(x) if x == int(x) else x


# Sounds and effects <-> plain data

def source_state(box, source, part):
    if isinstance(source, Missing):
        return source.state
    if isinstance(source, np.ndarray):
        source = box.add(source, name=part+'.wav', action='generated')
    if isinstance(source, (str, Path)):
        return _recording(box, box.path(source))
    if isinstance(source, Bank):
        from instruments import remember
        return dict(bank=remember(box, source), name=source.title, provider=getattr(source, 'provider_id', None),
                    follow=getattr(source, 'follow_score', False))
    row = getattr(source, 'row', None)
    if row and hasattr(source, 'render_lane'):
        return dict(surge=row['id'], name=row['name'], sha256=row['sha256'], voices=source.voices,
                    macros=[_num(v) for v in source.values], tune=source.tune)
    recipe = getattr(source, 'recipe', None)
    if isinstance(recipe, dict):
        from loops import Loop
        path = getattr(source, 'sample_path', None)
        if path is None:
            path = box.add(source.samples, name=part+'.wav', action='generated')
            from incoming import introduce
            introduce(box, path.stem, part)  # A voice made from an array gets its file, and card, only here.
        else:
            path = box.path(path)
        return dict(_recording(box, path), **{'loop' if isinstance(source, Loop) else 'voice': recipe})
    return dict(custom=getattr(source, '__name__', type(source).__name__))


def _recording(box, path):
    return dict(sound=path.stem, name=box.title(path.stem))


def load_source(box, state):
    if 'custom' in state:
        return Missing(state, 'this player is custom code. Set it again with s[part].set(source=player)')
    try:
        if 'bank' in state:
            bank = box.instrument(state['bank'])
            bank.follow_score = state['follow']
            return bank
        if 'surge' in state:
            import surge
            patch = surge.Patch(state['surge'], voices=state['voices'], tune=state['tune'])
            if patch.row['sha256'] != state['sha256']:
                return Missing(state, 'the installed Surge preset has changed. Pick another sound')
            patch.values = [float(v) for v in state['macros']]
            return patch
    except FileNotFoundError:
        return Missing(state, 'Surge XT is not installed. Run sh install.sh or pick another sound')
    try:
        path = box.path(state['sound'])
    except (KeyError, OSError):
        raise ValueError(f"{state['name']} is not in this project's .soundbox. Restore that folder with song.json") from None
    if 'loop' in state:
        from loops import Loop
        return Loop(path, **state['loop'])
    if 'voice' in state:
        from studio import voice
        return voice(path, **state['voice'])
    return path


def effect_state(effect):
    if isinstance(effect, MissingEffect):
        return effect.state
    recipe = getattr(effect, 'recipe', None)
    if isinstance(recipe, tuple):
        return {recipe[0]: {k: _num(v) for k, v in recipe[1].items()}}
    if getattr(effect, 'board', None) is not None:
        rows = [_plugin(p) for p in effect.board]
        if all(rows):
            return dict(chain=rows)
    return dict(custom=getattr(effect, '__name__', type(effect).__name__))


def _plugin(plugin):
    """Pedalboard's own processors are fully described by their numeric properties."""
    import pedalboard
    cls = type(plugin)
    if getattr(pedalboard, cls.__name__, None) is not cls:
        return None
    values = {k: getattr(plugin, k) for k in dir(cls) if isinstance(getattr(cls, k, None), property)
              and k not in ('is_effect', 'is_instrument')}
    if any(not isinstance(v, (int, float)) for v in values.values()):
        return None
    try:
        copy = cls(**values)
    except (TypeError, ValueError):
        return None
    return [cls.__name__, values] if all(getattr(copy, k) == v for k, v in values.items()) else None


def load_effect(state):
    (kind, value), = state.items()
    if kind == 'chain':
        import pedalboard
        from desk import chain
        return chain(*(getattr(pedalboard, name)(**values) for name, values in value))
    import effects
    if kind in effects.READY:
        return effects.load(kind, value)
    return MissingEffect(state)


# Notes <-> compact rows

def rows(events):
    out = []
    for e in events:
        row = [e.beat, e.key, e.duration, e.gain, e.pan, e.rate, e.offset, getattr(e, 'anchor', None),
               getattr(e, 'span', 0.), getattr(e, 'family', '')[:8], list(getattr(e, 'moves', ()))]
        row = [_num(v) if i < 9 else v for i, v in enumerate(row)]
        while len(row) > 1 and row[-1] == _REST[len(row)-2]:
            row.pop()
        out.append(row)
    return out


def events(part, source, saved):
    for row in saved:
        beat, key, length, gain, pan, rate, offset, anchor, span, family, moves = [*row, *_REST[len(row)-1:]]
        plain = part, beat, source, gain, pan, length, offset, rate, key
        yield Event(*plain) if anchor is None else PlacedEvent(*plain, anchor=anchor, span=span, family=family,
                                                               moves=tuple(moves))


# The rack <-> state

def _range_state(box, part, r):
    return r and dict(start=_num(r.start), end=None if r.end == np.inf else _num(r.end),
                      sound=r.strip and source_state(box, r.strip.source, part), align=bool(r.strip and r.strip.align),
                      before=rows(r.before), previous=_range_state(box, part, r.previous))


def _load_range(s, strip, data):
    from rack import Range, Strip
    if data is None:
        return None
    player = None
    if data['sound']:
        source = load_source(s.box, data['sound'])
        player = Strip(strip.name, source, align=data['align'], mode=strip.mode, glide_ms=strip.glide_ms)
        player._box = s._box
        player.set(source=source)
    return Range(data['start'], np.inf if data['end'] is None else data['end'], player,
                 tuple(events(strip.name, strip.source, data['before'])), _load_range(s, strip, data['previous']))


def part_state(s, name):
    strip, box = s.strips[name], s.box
    return dict(sound=source_state(box, strip.source, name), align=strip.align, mode=strip.mode,
                glide_ms=_num(strip.glide_ms), ranges=[_range_state(box, name, r) for r in strip.ranges],
                gain_db=_num(strip.gain_db), pan=_num(strip.pan), mute=strip.mute,
                effects=_effects(strip),
                automation={k: [[[_num(b), _num(v)] for b, v in move] for move in moves]
                            for k, moves in strip.automation.items()},
                ducks={k: [_num(v) for v in (d.depth_db, d.attack_ms, d.hold_ms, d.release_ms)]
                       for k, d in strip.ducks.items()},
                swing=[_num(v) for v in strip.swing],
                notes=rows(e for e in s.song.events if e.part == name))


def _effects(owner):
    return [[name, effect_state(fn), name not in owner.bypass] for name, fn in owner.effects.items()]


def state(s):
    """Everything that decides how the song sounds, as plain JSON."""
    loose = {}
    for e in s.song.events:
        if e.part not in s.strips and e.part not in s.removed:
            loose.setdefault(e.part, []).append(e)
    lanes = {}
    for name, group in loose.items():
        found, index = [], []
        seen = {}
        for e in group:
            if id(e.source) not in seen:
                seen[id(e.source)] = len(found)
                found.append(source_state(s.box, e.source, name))
            index.append(seen[id(e.source)])
        lanes[name] = dict(sounds=found, index=index, notes=rows(group))
    data = dict(bpm=_num(s.song.bpm), key=s.song.key, beats_per_bar=_num(s.song.beats_per_bar),
                order=[n for n in dict.fromkeys(e.part for e in s.song.events) if n not in s.removed],
                master=dict(effects=_effects(s.master), fade_seconds=_num(s.master.fade_seconds),
                            **({'gain_db': _num(s.master.gain_db)} if s.master.gain_db else {}),
                            **({'clip': True} if s.master.clip else {})),
                parts={name: part_state(s, name) for name in s.strips}, loose=lanes)
    return json.loads(json.dumps(data, allow_nan=False))


def _set_effects(owner, saved):
    owner.effects = {name: load_effect(fx) for name, fx, _ in saved}
    owner.bypass = {name for name, _, on in saved if not on}


def put(s, name, field, value):
    """Load one saved field into a live strip."""
    strip = s.strips[name]
    held, strip._kept = strip._kept, frozenset()
    try:
        if field == 'sound':
            source = load_source(s.box, value)
            strip.__dict__['source'] = source
            strip.set(source=source)
            s._swaps.pop(name, None)
        elif field == 'ranges':
            strip.ranges = tuple(_load_range(s, strip, r) for r in value)
        elif field == 'effects':
            _set_effects(strip, value)
        elif field == 'automation':
            strip.automation = {k: tuple(tuple(map(tuple, m)) for m in moves) for k, moves in value.items()}
        elif field == 'ducks':
            strip.ducks = {k: Duck(*map(float, v)) for k, v in value.items()}
        elif field == 'notes':
            old = s.song.events
            at = next((i for i, e in enumerate(old) if e.part == name), len(old))
            new = list(events(name, strip.source, value))
            s.song.events = [e for e in old[:at] if e.part != name]+new+[e for e in old[at:] if e.part != name]
        elif field == 'swing':
            strip.swing = tuple(map(float, value))
        else:
            strip.__dict__[field] = value  # Saved together, so check nothing halfway through.
    finally:
        strip._kept = held


def create(s, name, data):
    from rack import Strip
    strip = Strip(name, load_source(s.box, data['sound']))
    strip._box = s._box
    s.strips[name] = strip
    s.removed.discard(name)
    s.song.events = [e for e in s.song.events if e.part != name]
    for field in ('sound', 'align', 'mode', 'glide_ms', 'gain_db', 'pan', 'mute', 'effects', 'automation',
                  'ducks', 'swing', 'notes', 'ranges'):
        put(s, name, field, data[field])


def _put_shared(s, field, value):
    if field == 'master':
        _set_effects(s.master, value['effects'])
        s.master.fade_seconds = value['fade_seconds']
        s.master.gain_db = value.get('gain_db', 0)
        s.master.clip = value.get('clip', False)  # Songs from 1.2 and earlier keep their sound.
    elif field == 'loose':
        s.song.events = [e for e in s.song.events if e.part in s.strips or e.part in s.removed]
        for name, lane in value.items():
            found = [load_source(s.box, x) for x in lane['sounds']]
            for i, row in zip(lane['index'], lane['notes']):
                s.song.events.extend(events(name, found[i], [row]))
    elif field != 'order':
        setattr(s.song, field, value)


def load(s, data):
    s.strips, s.removed, s._swaps = {}, set(), {}
    s.song.events = []
    for name, part in data['parts'].items():
        create(s, name, part)
    for field in ('bpm', 'key', 'beats_per_bar', 'master', 'loose'):
        _put_shared(s, field, data[field])
    # The mix adds parts in the order of their first notes. Keep that order to the last bit.
    place = {name: i for i, name in enumerate(data['order'])}
    s.song.events.sort(key=lambda e: place.get(e.part, len(place)))


# Files

class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.file = self.root/FILE
        self.history = self.root/'.takes'/'song'

    def stamp(self):
        try:
            st = self.file.stat()
            return st.st_ino, st.st_mtime_ns, st.st_size
        except FileNotFoundError:
            return None

    def read(self, revision=None):
        path = self.file if revision is None else self.history/f'{revision:06}.json'
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            raise FileNotFoundError(f'No revision {revision}. print(s) lists recent ones.' if revision is not None else
                                    f'No {FILE} in {self.root}. Start with s = Session(bpm, key=...) and s.save()') from None
        if data.get('format') != 1:
            raise ValueError(f'{path.name} was saved by a newer One Take Harness. Update it first.')
        for part in data['parts'].values():
            part.setdefault('swing', [.5, .5])  # Songs from before s.swing()
        data.setdefault('previous', data['log'][-2][0] if len(data['log']) > 1 else None)
        return data

    def fork(self, data, head):
        """The revision holding this state, usually the current one."""
        for doc in (head, *(self.read(n) for n, _, _ in reversed(head['log'][:-1]) if (self.history/f'{n:06}.json').exists())):
            if {k: doc[k] for k in data} == data:
                return doc['revision']
        doc = dict(head, revision=self.next(), change='start of a variant', **data)
        self.write(doc, head=False)
        return doc['revision']

    @contextmanager
    def lock(self):
        self.history.mkdir(parents=True, exist_ok=True)
        with (self.history/'lock').open('w') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def next(self):
        return max([int(p.stem) for p in self.history.glob('[0-9]*.json')], default=0)+1

    def write(self, doc, *, head=True):
        text = _text(doc)
        for path in [self.history/f"{doc['revision']:06}.json", *([self.file] if head else [])]:
            draft = path.with_name(f'.{path.name}.{os.getpid()}')
            draft.write_text(text)
            os.replace(draft, path)


def _text(doc):
    """One note per line reads well in a diff and in an editor."""
    marks = {}
    def fold(x):
        if isinstance(x, list) and (not x or not any(isinstance(v, (list, dict)) and v for v in x)):
            marks[key := f'@{len(marks)}@'] = json.dumps(x)
            return key
        if isinstance(x, list):
            return [fold(v) for v in x]
        return {k: fold(v) for k, v in x.items()} if isinstance(x, dict) else x
    text = json.dumps(fold(doc), indent=1, ensure_ascii=False)
    import re
    return re.sub('"(@\\d+@)"', lambda m: marks.get(m[1], m[0]), text)+'\n'


def _same(field, a, b):
    if field == 'sound' and a and b and a.get('provider') and a.get('follow'):
        # New notes can extend the same public instrument with more recordings.
        return a['provider'] == b.get('provider')
    return a == b


def _heard(ranges):
    """Ranges with their own sound. An isolated range only protects its neighbors."""
    return [r for r in ranges if r['sound']]


def changes(old, new):
    """Names of the parts and groups that differ: {'snare': {'sound'}, 'song': {'bpm'}}."""
    out = {}
    for name in [*new['parts'], *(n for n in old['parts'] if n not in new['parts'])]:
        a, b = old['parts'].get(name), new['parts'].get(name)
        if a is None or b is None:
            out[name] = {'added' if a is None else 'removed'}
        else:
            found = {_GROUP[f] for f in b if a.get(f) != b[f] and not (f == 'ranges' and _heard(a[f]) == _heard(b[f]))}
            if not found and a['ranges'] != b['ranges']:
                found = {'isolated bars'}
            if found:
                out[name] = found
    shared = {f for f in ('bpm', 'key', 'beats_per_bar', 'master', 'loose') if old[f] != new[f]}
    if shared:
        out['song'] = shared
    return out


def _words(diff):
    return '; '.join(f"{name}: {', '.join(sorted(what))}" for name, what in diff.items())


class Project:
    """Session methods that link a live rack to song.json."""
    _linked = _branched = False
    _by = 'agent'
    _base = _revision = _stamp = None
    _settling = False
    _variant = _parent = _fork = _take = _viewed = None

    def _only_grown(self):
        """Rendering may fetch more recordings of the same instrument. That alone is not an edit to save."""
        if not self._grown or self._base is None or self._pending or self._changes:
            return False
        now = state(self)
        for name in self._grown & now['parts'].keys() & self._base['parts'].keys():
            for field in ('sound', 'ranges'):
                now['parts'][name][field] = self._base['parts'][name][field]
        return now == self._base

    def _start_project(self):
        self._grown = set()  # Parts whose bank fetched more recordings while rendering
        self._keeps, self._kept_values = {}, {}
        self._pending = []  # keep, release and choose wait here until the script succeeds
        self._reshaped = {}  # Kept notes that moved with their bars: {part: (before, after)}
        self._changes = {}  # Other fields for the next song.json

    @property
    def _store(self):
        return Store(self._box.root if self._box is not None else Path.cwd())

    @classmethod
    def open(cls, folder='.', *, revision=None):
        """Continue the song in this folder. It saves itself when the script ends without an error.

        An earlier revision opens for reading. Change it or call s.save() to make it the current song."""
        return cls._open(folder, revision, 'agent')

    @classmethod
    def _open(cls, folder='.', revision=None, by='agent'):
        # Only the listener's own controls open the song as 'listener'.
        from soundbox import SoundBox, active
        box = active() if folder == '.' else None
        box = box or SoundBox(folder)
        box.quiet = True
        head = Store(box.root).read()
        data = head if revision is None else Store(box.root).read(revision)
        s = cls(data['bpm'], key=data['key'], beats_per_bar=data['beats_per_bar'], box=box, _opening=True)
        s._by = by
        import incoming
        with incoming.silent():  # The sounds were measured when they first came in.
            load(s, data)
        s._link(head)
        if data['revision'] != head['revision']:
            s._viewed = data['revision'], state(s)
        lost = [f'{n}: {x.source.why}' for n, x in s.strips.items() if isinstance(x.source, Missing)]
        lost += [f'{n}: effect {k!r} was custom code. Add it again with s[{n!r}].fx({k!r}, effect)'
                 for n, x in s.strips.items() for k, fx in x.effects.items() if isinstance(fx, MissingEffect)]
        lost += [f'master: effect {k!r} was custom code. Add it again with s.master.fx({k!r}, effect)'
                 for k, fx in s.master.effects.items() if isinstance(fx, MissingEffect)]
        for line in lost:
            say(line)
        return s

    def _link(self, doc):
        self._base = {k: doc[k] for k in ('bpm', 'key', 'beats_per_bar', 'order', 'master', 'parts', 'loose')}
        self._revision, self._stamp = doc['revision'], self._store.stamp()
        self._linked, self._branched = True, False
        self._hold_parts(doc)
        if self not in _open:
            _open.append(self)

    def _hold_parts(self, doc):
        self._keeps = {k: dict(v) for k, v in doc['kept'].items()}
        for change in self._pending:
            self._mark(*change)
        self._kept_values = {n: doc['parts'][n] for n in self._keeps if n in doc['parts']}
        for name, (before, after) in self._reshaped.items():
            if self._kept_values.get(name) == before:  # Otherwise the listener has changed it since.
                self._kept_values[name] = after
        self._arm()

    def _arm(self):
        for name, strip in self.strips.items():
            groups = self._keeps.get(name, {}).get('what', ())
            strip._kept = frozenset(groups if not self._branched and self._by != 'listener' else ())

    def _hold(self, part, group):
        strip = self.strips.get(part)
        if strip is not None:
            strip._hold(group)

    def _rekeep(self, parts):
        """Copying or cutting bars moves kept notes along. What the listener chose is still the same."""
        for name in parts:
            old = self._kept_values.get(name)
            if old is not None and name in self.strips:
                new = part_state(self, name)
                fields = {f for g in self._keeps[name]['what'] for f in GROUPS[g]}
                self._kept_values[name] = {**old, **{f: new[f] for f in fields}}
                self._reshaped[name] = self._reshaped.get(name, (old,))[0], self._kept_values[name]

    def _settle(self):
        """Take in newer saves and put back whatever the listener kept."""
        if self._branched or self._settling:
            return
        self._settling = True
        try:
            stamp = self._store.stamp()
            if stamp is not None and stamp != self._stamp:
                doc = self._store.read()
                if self._linked and doc['revision'] != self._revision:
                    self._merge(doc)
                elif not self._linked:
                    self._hold_parts(doc)
                    self._stamp = stamp
            if self._by != 'listener':
                self._put_back()
        finally:
            self._settling = False

    def _put_back(self):
        for name, kept in self._keeps.items():
            value = self._kept_values.get(name)
            if value is None:
                continue
            if name not in self.strips:
                if set(kept['what']) == set(GROUPS):
                    create(self, name, value)
                    say(f'{name} is back. The listener kept this part.')
                continue
            now = part_state(self, name)
            for group in kept['what']:
                fields = [f for f in GROUPS[group] if not _same(f, value[f], now[f])]
                if fields and group == 'sound' and ('custom' in value['sound'] or
                        ('notes' not in value['sound'] and _pitched(value) != callable(self[name].source))):
                    continue
                for field in fields:
                    put(self, name, field, value[field])
                if fields:
                    say(f"{name} keeps the listener's {group}. "
                        f"Only if they ask for a change: s.release({name!r}, {group!r}, said='their words')")

    def _take_over(self, base, doc):
        """Bring the changes between two saved states into this song. Returns what both sides changed."""
        mine = state(self)
        lost = {}
        for name in dict.fromkeys([*doc['parts'], *base['parts'], *mine['parts']]):
            theirs, old, own = (x['parts'].get(name) for x in (doc, base, mine))
            if theirs == old:
                continue
            if theirs is None:
                if own == old and own is not None:
                    self.strips[name]._kept = frozenset()
                    self.strips.pop(name)
                    self.song.events = [e for e in self.song.events if e.part != name]
                continue
            if own is None:
                if old is not None:
                    lost[name] = {'removed'}
                create(self, name, theirs)
                continue
            for field, value in theirs.items():
                before = old and old[field]
                if value == before or value == own[field]:
                    continue
                if own[field] != before:
                    lost.setdefault(name, set()).add(_GROUP[field])
                put(self, name, field, value)
        for field in ('bpm', 'key', 'beats_per_bar', 'master', 'loose'):
            if doc[field] not in (base[field], mine[field]):
                if mine[field] != base[field]:
                    lost.setdefault('song', set()).add(field)
                _put_shared(self, field, doc[field])
        return lost

    def _merge(self, doc):
        """Another session saved first. Take its changes, keep ours elsewhere, lose neither."""
        mine = state(self)
        lost = self._take_over(self._base, doc)
        text = f"Revision {doc['revision']} by {doc['by']} is newer ({doc['change']}). Merged."
        if lost:
            with self._store.lock():
                side = self._document(mine, 'set aside: '+_words(lost), doc, self._store.next())
                self._store.write(side, head=False)
            text += (f" Both changed {_words(lost)}. The saved one stays and yours is revision {side['revision']}: "
                     f"Session.open(revision={side['revision']})")
        say(text)
        self._link(doc)

    def _document(self, data, change, head, revision, take=None):
        log = [*(head['log'] if head else []), [revision, self._by, change]][-12:]
        carried = {k: head[k] for k in ('variants', 'chosen', 'allowed') if head and k in head}
        return dict(format=1, revision=revision, by=self._by, saved=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    change=change, previous=head['revision'] if head else None, log=log, kept=head['kept'] if head else {},
                    **{**carried, **self._changes}, take=take or (head['take'] if head else None), **data)

    def save(self, note=None):
        """Write song.json now. On a branch this makes the branch the song. Earlier revisions stay available."""
        return self._save(note)

    def _save(self, note=None, take=None):
        self.box
        if self._branched:
            self._branched = False
            if self._variant is not None:
                self._changes['chosen'] = self._variant
            if self._store.file.exists():
                self._link(self._store.read())
                self._base = None  # Every difference is intended.
        self._settle()
        store = self._store
        data = state(self)
        with store.lock():
            head = store.read() if store.file.exists() else None
            stale = bool(self._linked and head and head['revision'] != self._revision)
            if not stale:
                diff = changes(head, data) if head else {'song': {'created'}}
                if head and data == {k: head[k] for k in data} and not (note or take or self._pending or self._changes):
                    self._reshaped, self._viewed = {}, None
                    self._link(head)
                    return dict(revision=head['revision'], changed='')
                notes = [self._changes.pop('note', None)]+[f"{part}: {'keep' if on else 'release'} {', '.join(g for g in GROUPS if g in what)} ({said!r})"
                         for part, what, on, said in self._pending]
                doc = self._document(data, ' | '.join(filter(None, (note, *notes, _words(diff),
                                                                    take and 'export '+take['file']))), head, store.next(), take)
                self._keeps = {k: dict(v) for k, v in doc['kept'].items()}
                for change in self._pending:
                    self._mark(*change)
                if self._by == 'listener' and not {'chosen', 'undone'} & self._changes.keys():
                    # A direct edit is a choice. Agents leave it alone from now on.
                    for name, what in diff.items():
                        what = set(GROUPS) if 'added' in what else what & set(GROUPS)
                        if name in data['parts'] and what:
                            self._mark(name, what, True, 'changed by hand')
                doc['kept'] = {k: v for k, v in self._keeps.items() if k in data['parts']}
                if take:
                    take['revision'] = doc['revision']
                store.write(doc)
        if stale:  # Someone saved between the merge and the lock.
            return self._save(note, take)
        if head and not self._linked:
            say(f"Replaced revision {head['revision']}. Session.open(revision={head['revision']}) has it.")
        self._pending, self._changes, self._reshaped, self._viewed = [], {}, {}, None
        self._link(doc)
        self._box.event('song.save', session=self._session, revision=doc['revision'], by=self._by, head=True)
        return dict(revision=doc['revision'], changed=doc['change'])

    # Variants: one idea beside the song

    def _start_variant(self, parent):
        if parent._branched:
            raise ValueError('Fork the song itself, not another variant. Each variant is compared with the song')
        if not isinstance(self._variant, str) or not self._variant.strip():
            raise ValueError("Name the variant for the listener, for example s.branch('softer bass')")
        self._fork = state(parent)
        self._pending, self._changes, self._reshaped = [], {}, {}
        _open.append(self)

    def _save_variant(self, take=None):
        """Store the variant as its own revision and list it in song.json."""
        store = self._store
        data = state(self)
        if self._variant is not None and (not store.file.exists() or state(self._parent) != self._parent._base):
            self._parent._save()  # A variant needs the song it differs from.
        with store.lock():
            head = store.read() if store.file.exists() else None
            known = (head or {}).get('variants', {}).get(self._variant or '', {})
            words = _words(changes(self._fork, data)) if self._fork else 'branch'
            doc = self._document(data, ' | '.join(filter(None, (f'variant {self._variant!r}' if self._variant else '',
                                                               words, take and 'export '+take['file']))), head, store.next(), take)
            if take:
                take['revision'] = doc['revision']
            store.write(doc, head=False)
            if self._variant is not None:
                fork = store.fork(self._fork, head)
                head.setdefault('variants', {}).pop(self._variant, None)
                head['variants'][self._variant] = dict(revision=doc['revision'], fork=fork, change=words,
                                                       take=take['file'] if take else known.get('take'))
                if head.get('chosen') == self._variant:
                    head['chosen'] = None
                store.write(head)
        self._saved = data
        self._box.event('song.save', session=self._session, revision=doc['revision'], by=self._by, head=False)
        return dict(revision=doc['revision'], changed=doc['change'])

    def choose(self, name):
        """Make a named variant the song. Choosing another one later swaps them, None returns to the original.

        Edits made to the song since then stay."""
        if self._branched:
            raise ValueError(f's.choose({name!r}) belongs to the song, not to a variant')
        if not self._store.file.exists():
            raise ValueError("No variants yet. Start one with a = s.branch('softer bass')")
        self._flush_variants()
        self._settle()
        head = self._store.read()
        found = head.get('variants', {})
        if name is not None and name not in found:
            near = hints.closest(name, found)
            raise ValueError(f'No variant {name!r}. '+(f'Did you mean {near!r}? ' if near else '') +
                             f"Variants: {', '.join(map(repr, found)) or 'none yet, start one with s.branch(name)'}")
        current = self._changes.get('chosen', head.get('chosen'))
        if current == name:
            return self
        if current in found:  # Take the other choice back first.
            self._take_over(self._store.read(found[current]['revision']), self._store.read(found[current]['fork']))
        lost = name is not None and self._take_over(self._store.read(found[name]['fork']),
                                                    self._store.read(found[name]['revision']))
        if lost:
            say(f'{name!r} replaced later changes to {_words(lost)}. s.undo() takes the choice back')
        self._changes['chosen'] = name
        self._changes['note'] = f'choose {name!r}' if name else f'back to the original without {current!r}'
        return self

    def _flush_variants(self):
        for s in _open:
            if s._branched and s._parent is self and s._variant is not None and state(s) != getattr(s, '_saved', None):
                s._save_variant()

    def undo(self, *parts):
        """Take back the last change: unsaved edits first, then one saved step per call.

        With names only those parts go back to how they were before their latest change."""
        if self._branched:
            raise ValueError('Undo belongs to the song. Drop a variant by not choosing it')
        for name in parts:
            if name not in self._base['parts'] if self._base else True:
                self[name]
        if not self._linked:
            raise ValueError('Nothing is saved yet. Edit the script instead')
        self._settle()
        now, store = state(self), self._store
        head = store.read()
        def pick(doc, name):
            return doc['parts'].get(name) if name else {k: v for k, v in doc.items() if k in now}
        targets = {}
        for name in parts or (None,):
            mine = now['parts'].get(name) if name else now
            doc = head
            while pick(doc, name) == mine:
                back = doc.get('undone', {})
                number = back.get(name or '*', back.get('*', doc.get('previous')))
                if number is None:
                    raise ValueError(f"No earlier version of {name or 'the song'} is saved")
                doc = store.read(number)
            targets[name] = doc
        for name, doc in targets.items():
            if name is None:
                load(self, doc)
                self._hold_parts(head)
            elif doc['parts'].get(name) is None:
                self.remove(name)
            elif name not in self.strips:
                create(self, name, doc['parts'][name])
            else:
                for group in {_GROUP[f] for f, v in doc['parts'][name].items() if v != now['parts'][name][f]}:
                    self._hold(name, group)
                for field, value in doc['parts'][name].items():
                    if value != now['parts'][name][field]:
                        put(self, name, field, value)
            self._changes.setdefault('undone', {})[name or '*'] = doc['revision']
        self._changes['note'] = 'undo '+(', '.join(parts) or 'the last change')
        if not parts and head.get('chosen') and targets[None].get('chosen') != head['chosen']:
            self._changes['chosen'] = targets[None].get('chosen')
        return self

    # What the listener decided

    def keep(self, part, *what, said=None):
        """The listener likes a part: protect its 'sound', 'notes', 'mix' or all three from every later edit.

        said quotes the listener. Your own taste needs no protection."""
        return self._keep(part, what, True, said)

    def release(self, part, *what, said=None):
        """The listener asks to change something they kept. said quotes that request."""
        return self._keep(part, what, False, said)

    def allow(self, service, yes=True, *, said=None):
        """Note the listener's answer about a sound plugin such as Splice or Suno. yes=False records a refusal."""
        if not isinstance(service, str) or not service.strip():
            raise ValueError("Name the plugin: s.allow('Splice', said='their words')")
        if not isinstance(yes, bool) or not isinstance(said, str) or not said.strip():
            raise ValueError(f"Ask the listener, then quote the answer: s.allow({service!r}, said='their words'), "
                             f"or s.allow({service!r}, False, said='their words')")
        if self._branched:
            raise ValueError('Choose the variant first, then note the answer in the song')
        self._changes['allowed'] = {**self._allowed(), service.strip(): dict(yes=yes, said=' '.join(said.split())[:160])}
        if self not in _open:
            _open.append(self)
        return self

    def _allowed(self):
        saved = self._store.read() if self._linked else {}
        return self._changes.get('allowed', saved.get('allowed', {}))

    def _keep(self, part, what, on, said):
        self[part]
        word = 'keep' if on else 'release'
        for x in what:
            if x not in GROUPS:
                near = hints.closest(x, GROUPS)
                raise ValueError(f"No {x!r} to {word}. "+(f'Did you mean {near!r}? ' if near else '')+"Use 'sound', 'notes' or 'mix'")
        if not isinstance(said, str) or not said.strip():
            args = ', '.join(map(repr, (part, *what)))
            raise ValueError(f"Quote the listener: s.{word}({args}, said='their words'). " +
                             ('It protects their choice, not yours.' if on else
                              'If they did not ask for this, leave the part and offer the idea as s.branch(name).'))
        if self._branched:
            raise ValueError(f'Choose the variant first, then {word} parts of the song')
        change = part, set(what or GROUPS), on, ' '.join(said.split())[:160]
        self._pending.append(change)
        self._mark(*change)
        if on:
            now = part_state(self, part)
            self._kept_values[part] = {**now, **{f: v for f, v in self._kept_values.get(part, {}).items()
                                                 if _GROUP[f] not in change[1]}}
        self._arm()
        if self not in _open:
            _open.append(self)
        return self

    def _mark(self, part, what, on, said):
        old = self._keeps.pop(part, {})
        now = set(old.get('what', ()))
        now = now | what if on else now-what
        if now:
            self._keeps[part] = dict(what=[g for g in GROUPS if g in now], said=said if on else old.get('said', ''))

    def status(self):
        """What a finished take still lacks, each with the call that supplies it."""
        self.box
        self._settle()
        data = state(self)
        mark = fingerprint(data)
        assigned = {}
        for name, part in data['parts'].items():
            for label, sound in [(name, part['sound']), *((f"{name} from beat {r['start']:g}", r['sound'])
                                                          for r in part['ranges'])]:
                assigned[label] = (sound or {}).get('sound')
        parts = set(self._assigned(self.strips))
        seen, scoped, spans, run = set(), False, [], None
        with self._box._db() as db:
            for op, text in db.execute("""SELECT op,details FROM log WHERE op='summary.stderr' OR status='ok' AND op IN
                    ('scope.page','song.scope','managed.begin','managed.research') ORDER BY seq"""):
                row = json.loads(text)
                if op == 'scope.page':
                    seen.update(row['ids'])
                elif op == 'summary.stderr':
                    seen.add(row['id'])  # The card was printed when the sound arrived.
                elif op == 'song.scope':
                    scoped = True
                    if row['state'] == mark and parts <= set(row['parts']) and 'end' in row:
                        spans.append((row['start'], row['end']))
                elif op == 'managed.begin':
                    run = row['token']
                elif row['token'] == run:
                    run = None
        missing = []
        def need(what, fix):
            missing.append(dict(what=what, fix=fix))
        if run:
            need('Research is not recorded for this managed run', f'runcheck.research({run!r}, works, lessons)')
        else:
            root = self._box.root
            ready_file = root / '.study' / 'reference_ready.json'
            has_study = False
            if ready_file.is_file():
                try:
                    meta = json.loads(ready_file.read_text())
                    report_rel = meta.get('report') or ''
                    report_path = (root / report_rel) if not Path(report_rel).is_absolute() else Path(report_rel)
                    total = int(meta.get('recordings_analyzed', 0)) + int(meta.get('lessons_analyzed', 0))
                    has_study = total > 0 and report_path.is_file()
                except (OSError, ValueError, TypeError):
                    has_study = False
            if not has_study:
                need('Reference study is missing for this project',
                     '.venv/bin/python kit/prep.py scan "<brief>" && .venv/bin/python kit/prep.py study --recordings R01,R02 --lessons L01')
        for name, uid in assigned.items():
            if uid and uid not in seen:
                need(f'{name}: source card not inspected', f's.box.listen({uid[:12]!r})')
        unit, at = self.song.beats_per_bar, 0.
        for start, end in sorted(spans):  # Several passes can cover a long song piece by piece.
            at = max(at, end) if start <= at+1e-6 else at
        if at < self.bars*unit-1e-6:
            first = int(at//unit)
            need(f'Scope has not checked bars {first}..{self.bars-1}'+(' of the current song' if scoped and not spans else ''),
                 's.scope()' if not first else f's.scope(bar={first}, bars={self.bars-first})')
        notes = []
        for name, part in [*data['parts'].items(), ('master', data['master'])]:
            live = self.master if name == 'master' else self[name]
            if 'custom' in part.get('sound', ()):
                notes.append(f"{name}: custom player {part['sound']['custom']!r} lives in your script, not in {FILE}")
            for slot, fx, _ in part['effects']:
                if isinstance(live.effects[slot], MissingEffect):
                    need(f'{name}: effect {slot!r} is not loaded', f'fx({slot!r}, effect) or fx({slot!r}, None)')
                elif 'custom' in fx:
                    notes.append(f'{name}: custom effect {slot!r} lives in your script, not in {FILE}')
        return dict(status='draft' if missing else 'complete', missing=missing, notes=notes)

    def __str__(self):
        self._settle()
        bars = self.bars
        doc = self._store.read() if self._linked else None
        number = f'song.json revision {self._revision}' if doc else 'not saved yet, use s.save()'
        if self._viewed:
            number = f'revision {self._viewed[0]}, the current song is revision {self._revision}'
        lines = [f"{number} | "
                 f'{self.song.bpm:g} BPM | {self.song.key or "no key"} | {bars} bars (0..{bars-1}, the first is bar 0), {self.song.beats_per_bar:g} beats each',
                 self.arrangement(bar=0, bars=bars)]
        master = [f'{self.master.gain_db:+g} dB'] if self.master.gain_db else []
        master += [k+(' (off)' if k in self.master.bypass else '') for k in self.master.effects]
        master += ['soft clipper'] if self.master.clip else []
        if master:
            lines.append(f"mix | master: {', '.join(master)}")
        for name, strip in self.strips.items():
            more = [f'{strip.gain_db:+g} dB'] if strip.gain_db else []
            more += [f'pan {strip.pan:+g}'] if strip.pan else []
            more += [k+(' (off)' if k in strip.bypass else '') for k in strip.effects]+strip._moves()
            if more:
                lines.append(f"mix | {name}: {', '.join(more)}")
        lines += [f"kept by the listener | {name}: {', '.join(v['what'])}"+(f" ({v['said']!r})" if v.get('said') else '')
                  for name, v in self._keeps.items()]
        lines += [f"plugin | {name}: {'allowed' if v['yes'] else 'not allowed'} ({v['said']!r})" for name, v in self._allowed().items()]
        chosen = self._changes.get('chosen', (doc or {}).get('chosen'))
        for name, v in list((doc or {}).get('variants', {}).items())[-6:]:
            lines.append(f"variant | {name!r}: {v['change']}"+(f" | {v['take']}" if v['take'] else '') +
                         (' | chosen' if name == chosen else f' | s.choose({name!r}) makes it the song'))
        if doc and self._branched is False and not self._keeps:
            name = next(iter(self.strips), 'part')
            lines.append(f'kept | nothing. If the listener likes a part or says not to touch it, first call '
                         f"s.keep({name!r}, said='their words'), or only its 'sound', 'notes' or 'mix'")
        if doc:
            lines += [f'revision {n} by {by} | {change[:200]}' for n, by, change in doc['log'][-5:]]
            if doc['take']:
                take = doc['take']
                lines.append(f"last take | {take['file']} from revision {take['revision']} | {take['status']}"
                             + ''.join(f"\n  missing: {m['what']} > {m['fix']}" for m in take['missing']))
        return '\n'.join(lines)

    def _own(self, path):
        """The ID of a file that this version of the song exported, unchanged since."""
        uid = _digest(path)
        with self._box._db() as db:
            rows = [json.loads(d) for d, in db.execute("SELECT details FROM log WHERE op='song.take' ORDER BY seq")]
        if not any(r['id'] == uid for r in rows):
            return None
        # The take of another version stays where the listener knows it.
        doc = self._store.read() if self._store.file.exists() else {}
        others = [v['take'] for name, v in doc.get('variants', {}).items() if name != self._variant]
        if self._branched and doc.get('take'):
            others.append(doc['take']['file'])
        return None if any(o and Path(o).resolve() == Path(path).resolve() for o in others) else uid

    def _taken(self, path):
        from session import _free
        if not (Path(path).is_file() and self._own(path)):
            _free(path)

    def _retire(self, path):
        """Free the name of our own earlier export. Nothing is deleted, other files stay untouched."""
        path = Path(path)
        if not path.is_file():
            return
        uid = self._own(path)
        if not uid:
            return
        old = self._store.root/'.takes'/'earlier'/f'{path.stem}-{uid[:8]}{path.suffix}'
        old.parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, old)
        say(f'The earlier {path.name} is now {old}')

    def _clipping(self, start=0):
        """Where and how hard the soft clipper worked in the last render, which began at beat 0."""
        loss = self.master.loss.copy()
        beats = np.arange(len(loss))*.1*self.bpm/60
        loss[beats < start-.05] = 0
        top = loss.max(initial=0)
        if top < .5:
            return ''
        bars = (beats/self.beats_per_bar).astype(int)  # Counted from 0, like everywhere.
        worst = sorted({int(b) for b in bars[loss > top*.8]})
        text = f"master: the soft clipper takes up to {top:.1f} dB off the peaks, {np.mean(loss[loss.nonzero()[0][0]:] > .5):.0%} of the time, most in bar "
        text += ', '.join(map(str, worst[:6]))+(' and more' if len(worst) > 6 else '')
        text += ' (from 0)'
        if top >= 3:
            text += (f'. That adds crunch. If it is not wanted: s.master.set(gain_db={self.master.gain_db-np.ceil(top-1):g}) '
                     'or lower the loudest part')
        return text

    def _delivered(self, report, bars):
        """Every export keeps the exact arrangement that made it."""
        result = self.status()
        if report['over_full_scale']:
            result['missing'].append(dict(what=f"The file clips at {report['peak_dbfs']:+g} dBFS",
                                          fix=f"s.master.set(gain_db={self.master.gain_db-np.ceil(report['peak_dbfs']+1):g}) or lower the loud parts, then export again"))
            result['status'] = 'draft'
        if self.master.loss.max(initial=0) >= 3:
            result['notes'].append(self._clipping())
        if bars < self.bars:
            result['missing'].append(dict(what=f'The file holds {bars:g} of {self.bars} bars',
                                          fix=f's.export(new_name) without bars= for the whole song'))
            result['status'] = 'draft'
        take = dict(file=str(report['path']), **result)
        take_id = _digest(report['path'])
        self._box.event('song.take', id=take_id, take=result['status'])
        saved = self._save_variant(take) if self._branched else self._save(take=take)
        report.update(revision=saved['revision'], **result)
        # The take and song are committed. Optional evidence must never invalidate either.
        try:
            from pipeline_audit import record
            report['pipeline'] = record(self._box, self._session, take_id, report)
            # A completed render says nothing about research, including in an unmanaged chat.
            report['research'] = report['pipeline']['research']
            from reference.evidence import describe
            say('Export '+report['status']+'. Reference Box: '+describe(report['research']))
        except Exception as exc:
            report['pipeline'] = dict(unavailable=type(exc).__name__)
        if result['status'] == 'complete' and self._variant is None:
            report['next'] = ('Offer the listener the sequencer to change notes and sounds by hand: .venv/bin/python kit/ui.py '
                              'prints its link. When they like something, call s.keep(part, said=their words)')
        return report


def _pitched(value):
    return bool({'bank', 'surge', 'voice', 'custom'} & set(value['sound']))


def _digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@atexit.register
def _finish():
    failed = getattr(sys, 'last_exc', None) is not None
    for s in [*_open]:
        try:
            if s._viewed and not (s._pending or s._changes) and state(s) == s._viewed[1]:
                continue  # Only looked at an earlier revision.
            if s._branched:
                if s._parent._branched or state(s) in (getattr(s, '_saved', None), s._fork):
                    continue
            elif not (s._pending or s._changes) and (not s._store.file.exists() or state(s) == s._base):
                continue
            elif s._only_grown():
                continue
            if failed:
                say('Nothing saved because the script failed. Fix it and run the whole script again.')
                break
            row = s._save_variant() if s._branched else s._save()
            if row['changed']:
                say(f"Saved revision {row['revision']}: {row['changed']}")
        except Exception as exc:
            say(f'Not saved. {type(exc).__name__}: {exc}')
