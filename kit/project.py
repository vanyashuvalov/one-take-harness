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
from music import Event
from multisample import Bank
from pattern import PlacedEvent

FILE = 'song.json'
# What a listener can keep, and the saved fields behind each word.
GROUPS = dict(sound=('sound', 'align', 'mode', 'glide_ms', 'ranges'), notes=('notes',),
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
        path = getattr(source, 'sample_path', None)
        path = box.add(source.samples, name=part+'.wav', action='generated') if path is None else box.path(path)
        return dict(_recording(box, path), voice=recipe)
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
    if kind in ('lowpass', 'highpass', 'saturate', 'reverb', 'delay'):
        import effects
        return getattr(effects, kind)(**value)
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
                master=dict(effects=_effects(s.master), fade_seconds=_num(s.master.fade_seconds)),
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
            strip.source = source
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
        else:
            setattr(strip, field, value)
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
                  'ducks', 'notes', 'ranges'):
        put(s, name, field, data[field])


def _put_shared(s, field, value):
    if field == 'master':
        _set_effects(s.master, value['effects'])
        s.master.fade_seconds = value['fade_seconds']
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
    for field in ('master', 'loose'):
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
        return data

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


def changes(old, new):
    """Names of the parts and groups that differ: {'snare': {'sound'}, 'song': {'bpm'}}."""
    out = {}
    for name in [*new['parts'], *(n for n in old['parts'] if n not in new['parts'])]:
        a, b = old['parts'].get(name), new['parts'].get(name)
        if a is None or b is None:
            out[name] = {'added' if a is None else 'removed'}
        else:
            found = {_GROUP[f] for f in b if a.get(f) != b[f]}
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

    def _start_project(self):
        self._keeps = {}

    @property
    def _store(self):
        return Store(self._box.root if self._box is not None else Path.cwd())

    @classmethod
    def open(cls, folder='.', *, revision=None, by='agent'):
        """Continue the song in this folder. It saves itself when the script ends without an error."""
        from soundbox import SoundBox, active
        box = active() if folder == '.' else None
        box = box or SoundBox(folder)
        box.quiet = True
        head = Store(box.root).read()
        data = head if revision is None else Store(box.root).read(revision)
        s = cls(data['bpm'], key=data['key'], beats_per_bar=data['beats_per_bar'], box=box)
        s._by = by
        import incoming
        with incoming.silent():  # The sounds were measured when they first came in.
            load(s, data)
        s._link(head)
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
        self._keeps = doc['kept']
        self._kept_values = {n: doc['parts'][n] for n in doc['kept'] if n in doc['parts']}
        for name, strip in self.strips.items():
            groups = self._keeps.get(name, {}).get('what', ())
            strip._kept = frozenset(groups if self._linked and self._by != 'listener' else ())

    def _hold(self, part, group):
        strip = self.strips.get(part)
        if strip is not None:
            strip._hold(group)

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
                        f"Only if they ask for a change: s.release({name!r}, {group!r})")

    def _merge(self, doc):
        """Another session saved first. Take its changes, keep ours elsewhere, lose neither."""
        mine, base = state(self), self._base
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
        return dict(format=1, revision=revision, by=self._by, saved=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    change=change, log=log, kept=head['kept'] if head else {},
                    take=take or (head['take'] if head else None), **data)

    def save(self, note=None, *, _take=None, _keep=None, _head=True):
        """Write song.json now. On a branch this makes the branch the song. Earlier revisions stay available."""
        self.box
        if _head and self._branched:
            self._branched = False
            if self._store.file.exists():
                self._link(self._store.read())
                self._base = None  # Every difference is intended.
        self._settle()
        store = self._store
        data = state(self)
        with store.lock():
            head = store.read() if store.file.exists() else None
            if _head and self._linked and head and head['revision'] != self._revision:
                stale = True
            else:
                stale = False
                diff = changes(head, data) if head else {'song': {'created'}}
                if _head and head and data == {k: head[k] for k in data} and not (note or _take or _keep is not None):
                    self._link(head)
                    return dict(revision=head['revision'], changed='')
                words = _words(diff)
                doc = self._document(data, ' | '.join(filter(None, (note, words, _take and 'export '+_take['file']))), head, store.next(), _take)
                if _keep is not None:
                    doc['kept'] = _keep
                if self._by == 'listener':
                    # A direct edit is a choice. Agents leave it alone from now on.
                    doc['kept'] = {k: dict(v) for k, v in doc['kept'].items()}
                    for name, what in diff.items():
                        what = set(GROUPS) if 'added' in what else what & set(GROUPS)
                        if name in data['parts'] and what:
                            what |= set(doc['kept'].get(name, {}).get('what', ()))
                            doc['kept'][name] = dict(what=[g for g in GROUPS if g in what])
                doc['kept'] = {k: v for k, v in doc['kept'].items() if k in data['parts']}
                if _take:
                    _take['revision'] = doc['revision']
                store.write(doc, head=_head)
        if stale:  # Someone saved between the merge and the lock.
            return self.save(note, _take=_take, _keep=_keep)
        if _head:
            if head and not self._linked:
                say(f"Replaced revision {head['revision']}. Session.open(revision={head['revision']}) has it.")
            self._link(doc)
        self._box.event('song.save', session=self._session, revision=doc['revision'], by=self._by, head=_head)
        return dict(revision=doc['revision'], changed=doc['change'])

    def keep(self, part, *what):
        """Protect what the listener likes: 'sound', 'notes', 'mix', or all three. Later agents cannot change it."""
        return self._keep(part, what, True)

    def release(self, part, *what):
        """Allow changes again, once the listener asks for them."""
        return self._keep(part, what, False)

    def _keep(self, part, what, on):
        self[part]
        what = set(what or GROUPS)
        if what-set(GROUPS):
            raise ValueError("Use 'sound', 'notes' or 'mix'")
        if self._branched:
            raise ValueError('Choose the branch first with its save(), then keep or release parts')
        self.save()
        kept = {k: dict(v) for k, v in self._keeps.items()}
        now = set(kept.get(part, {}).get('what', ()))
        now = now | what if on else now-what
        kept.pop(part, None)
        if now:
            kept[part] = dict(what=[g for g in GROUPS if g in now])
        return self.save(f"{part}: {'keep' if on else 'release'} {', '.join(sorted(what))}", _keep=kept)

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
        seen, scoped, run = set(), None, None
        with self._box._db() as db:
            for op, text in db.execute("""SELECT op,details FROM log WHERE status='ok' AND op IN
                    ('scope.page','song.scope','managed.begin','managed.research') ORDER BY seq"""):
                row = json.loads(text)
                if op == 'scope.page':
                    seen.update(row['ids'])
                elif op == 'song.scope':
                    scoped = 'current' if row['state'] == mark and parts <= set(row['parts']) else scoped and 'old'
                    scoped = scoped or 'old'
                elif op == 'managed.begin':
                    run = row['token']
                elif row['token'] == run:
                    run = None
        missing = []
        def need(what, fix):
            missing.append(dict(what=what, fix=fix))
        if run:
            need('Research is not recorded for this managed run', f'runcheck.research({run!r}, works, lessons)')
        for name, uid in assigned.items():
            if uid and uid not in seen:
                need(f'{name}: source card not inspected', f's.box.listen({uid[:12]!r})')
        if scoped != 'current':
            need('Scope has not covered the whole rack' if scoped is None else 'The song or rack changed after Scope',
                 's.scope(*s.strips, bar=i)')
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
        end = max((e.beat+(e.duration or 0) for e in self.song.events), default=0)
        bars = max(1, int(np.ceil(end/self.song.beats_per_bar-1e-9)))
        doc = self._store.read() if self._linked else None
        lines = [f"{'song.json revision '+str(self._revision) if doc else 'not saved yet, use s.save()'} | "
                 f'{self.song.bpm:g} BPM | {self.song.key or "no key"} | {bars} bars, {self.song.beats_per_bar:g} beats each',
                 self.arrangement(bar=0, bars=bars)]
        for name, strip in self.strips.items():
            more = [f'{strip.gain_db:+g} dB'] if strip.gain_db else []
            more += [f'pan {strip.pan:+g}'] if strip.pan else []
            more += [k+(' (off)' if k in strip.bypass else '') for k in strip.effects]+strip._moves()
            if more:
                lines.append(f"mix | {name}: {', '.join(more)}")
        lines += [f"kept by the listener | {name}: {', '.join(v['what'])}" for name, v in self._keeps.items()]
        if doc and self._branched is False and not self._keeps:
            name = next(iter(self.strips), 'part')
            lines.append(f'kept | nothing. If the listener likes a part or says not to touch it, first call s.keep({name!r}) '
                         "or only its 'sound', 'notes' or 'mix'")
        if doc:
            lines += [f'revision {n} by {by} | {change[:200]}' for n, by, change in doc['log'][-5:]]
            if doc['take']:
                take = doc['take']
                lines.append(f"last take | {take['file']} from revision {take['revision']} | {take['status']}"
                             + ''.join(f"\n  missing: {m['what']} > {m['fix']}" for m in take['missing']))
        return '\n'.join(lines)

    def _delivered(self, report):
        """Every export keeps the exact arrangement that made it."""
        result = self.status()
        if report['over_full_scale']:
            result['missing'].append(dict(what=f"The file clips at {report['peak_dbfs']:+g} dBFS",
                                          fix='lower the loud parts with s[part].set(gain_db=...), then export again'))
            result['status'] = 'draft'
        take = dict(file=str(report['path']), **result)
        saved = self.save(_take=take, _head=not self._branched)
        report.update(revision=saved['revision'], **result)
        return report


def _pitched(value):
    return bool({'bank', 'surge', 'voice', 'custom'} & set(value['sound']))


def fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@atexit.register
def _finish():
    failed = getattr(sys, 'last_exc', None) is not None
    for s in _open:
        try:
            if not s._store.file.exists() or state(s) == s._base:
                continue
            if failed:
                say('Nothing saved because the script failed. Fix it and run the whole script again.')
            else:
                row = s.save()
                say(f"Saved revision {row['revision']}: {row['changed']}")
        except Exception as exc:
            say(f'Not saved. {type(exc).__name__}: {exc}')
