"""A micro sequencer for the listener: parts on a bar grid with level, pan and a replaceable sound.

.venv/bin/python kit/ui.py starts it for the song in this folder, prints a link and returns.
The page follows every new save. The song stays on this computer. Only a typed sound search goes online."""
import argparse
from dataclasses import replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import RLock, Thread
import time
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

import numpy as np

from loops import Loop
from music import Event, accepts

HERE = Path(__file__).resolve().parent
PAGE = HERE/'ui'
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.woff2': 'font/woff2'}
CHUNK = 2*44100  # Frames per request
IDLE = 2*3600  # An open page keeps asking, so this counts from the moment it was closed.


class Stale(Exception):
    """The page shows an older song."""


def _hash(*parts):
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


class Player:
    """Serves each part as its own recording before level and pan, so the page can mix live."""
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.cache = self.root/'.takes'/'player'
        self.cache.mkdir(parents=True, exist_ok=True)
        self.work = RLock()
        self.recipes = {}  # key → how to render that recording
        self._last = None

    def _session(self, revision=None, part=None, sound=None):
        import project
        from session import Session
        s = Session._open(self.root, revision, 'listener')
        project._open.remove(s)  # Only an explicit choice in the page may save.
        if sound is not None:
            s.swap(part, self._source(s, part, sound))
        return s

    def _source(self, s, part, sound):
        source = _surge().Patch(sound) if sound.startswith('surge-') else \
            s.box.pick(sound) if sound.startswith('pick-') else s.box.path(sound)
        if callable(source) != callable(s[part].source):
            raise ValueError(f'{part} plays notes, choose an instrument' if callable(s[part].source) else
                             f'{part} plays recordings, choose a sample')
        return source

    # The song as the page draws it

    def song(self):
        from project import Store
        head = Store(self.root).read()
        if self._last and self._last['revision'] == head['revision']:
            return self._last
        with self.work:
            s = self._session()
            head = Store(self.root).read()
            import project
            data = project.state(s)
            unit, events = s.beats_per_bar, self._events(s)
            names = [*data['parts'], *data['loose']]
            tracks = [self._track(s, data, name, events.get(name, []), head) for name in names]
            out = dict(title=self.root.name, revision=head['revision'], bpm=head['bpm'], key=head['key'], beats=unit,
                       bars=s.bars, seconds=self._frames(s)/44100, tracks=tracks, master_db=s.master.gain_db, clip=s.master.clip, rest=None,
                       undo=head.get('previous') is not None)
            if s.master.effects:
                # What the effects on the whole mix add beyond the separate parts.
                out['rest'] = self._remember(('rest', data), dict(revision=head['revision'], rest=[
                    (t['name'], t['stem']) for t in tracks if not t['mute']]))
            self._last = out
            return out

    def _frames(self, s):
        return s.song.frames((s.bars+1)*s.beats_per_bar)  # One more bar lets the ending ring out.

    def _remember(self, identity, recipe):
        key = _hash(*identity)
        self.recipes[key] = recipe
        return key

    def _track(self, s, data, name, events, head):
        part, strip = data['parts'].get(name), s.strips.get(name)
        sound = part['sound'] if part else {}
        fixed = strip is None
        return dict(
            name=name, fixed=fixed, loop=isinstance(getattr(strip, 'source', None), Loop), sound=sound.get('name') or sound.get('custom') or 'loop', pitched=bool(strip and callable(strip.source)),
            gain_db=0 if fixed else strip.gain_db, pan=0 if fixed else strip.pan, mute=False if fixed else strip.mute,
            moving=[] if fixed else sorted({'gain_db', 'pan'} & strip.automation.keys()),
            kept=bool(head['kept'].get(name)), notes=self._notes(s, events),
            stem=self._stem_key(s, data, name, dict(revision=head['revision'], part=name)))

    def _stem_key(self, s, data, name, recipe):
        """The same recording keeps its key when only levels, or other parts, change."""
        part = dict(data['parts'].get(name) or data['loose'][name])
        moving = part.get('automation', {})
        for field in ('gain_db', 'mute', *(() if 'pan' in moving else ('pan',))):
            part.pop(field, None)
        lead = {by: [data['parts'][by][f] for f in ('notes', 'swing')] for by in part.get('ducks', ()) if by in data['parts']}
        return self._remember((name, part, lead, data['bpm'], data['beats_per_bar'], self._frames(s), data['master']['effects'],
                               data['master']['fade_seconds']), recipe)

    def _events(self, s):
        """Every part's events as they sound, each with its written beat."""
        out = {}
        written = [e.beat for e in s.song.events if e.part not in s.removed]
        for e, beat in zip(s.score().events, written, strict=True):
            out.setdefault(e.part, []).append((e, beat))
        return out

    def _notes(self, s, events):
        """Rows of heard beat, length in beats, pitch, level and the beat as written, before swing."""
        out, sizes = [], {}
        for e, written in sorted(events, key=lambda pair: pair[0].beat):
            if e.key is not None:
                length = e.duration
            else:
                if id(e.source) not in sizes:
                    sizes[id(e.source)] = _seconds(e.source)
                length = min((sizes[id(e.source)]-e.offset)/e.rate, e.duration or np.inf)*s.bpm/60
            out.append([round(float(e.beat), 4), round(float(max(length, .01)), 4), None if e.key is None else round(float(e.key), 2),
                        round(float(e.gain), 3), round(float(written), 4)])
        return out

    # Recordings

    def audio(self, key, chunk):
        """Two seconds of one recording as 32-bit floats, or None for silence."""
        if key not in self.recipes:
            self.song()
        if key not in self.recipes:
            raise Stale('The song has changed')
        x = self._stem(key)[chunk*CHUNK:(chunk+1)*CHUNK]
        return x.astype('<f4').tobytes() if np.any(x) else None

    def _stem(self, key):
        file = self.cache/f'{key}.npy'
        with self.work:
            if not file.exists():
                audio = self._render(self.recipes[key])
                draft = self.cache/f'.{key}.{os.getpid()}'
                with draft.open('wb') as f:
                    np.save(f, audio.astype(np.float32))
                os.replace(draft, file)
                self._clean(file)
        os.utime(file)
        return np.load(file, mmap_mode='r')

    def _clean(self, new):
        total = 0
        for p in sorted(self.cache.glob('*.npy'), key=lambda p: p.stat().st_mtime, reverse=True):
            total += p.stat().st_size
            if total > 1.5e9 and p != new:
                p.unlink()

    def _render(self, recipe):
        import project
        s = self._session(recipe['revision'], recipe.get('part'), recipe.get('sound'))
        s._settling = True  # A newer save must not flow into this revision.
        end = (s.bars+1)*s.beats_per_bar
        s.master.gain_db, s.master.clip = 0, False  # The page adds both to the sum.
        if 'rest' in recipe:
            rest = s.render(end, final=True)
            for name, stem in recipe['rest']:
                strip = s.strips.get(name)
                level = 1 if strip is None else 10**(strip.gain_db/20)*np.minimum(
                    1, [1-strip.pan, 1+strip.pan] if 'pan' not in strip.automation else [1, 1])
                rest = rest-self._stem(stem)*level
            return rest if np.abs(rest).max() > 1e-3 else np.zeros((1, 2))
        name = recipe['part']
        if name in s.strips:
            for field in ('gain_db', *(() if 'pan' in s[name].automation else ('pan',))):
                project.put(s, name, field, 0)
            project.put(s, name, 'mute', False)
        return s.master.process(s.render(end, solo=name, master=False), final=True)

    # Choosing a sound

    def sounds(self, part, query):
        """Replacements that fit the part. Only words typed by the listener go online."""
        with self.work:
            s = self._session()
        query = ' '.join(query.split())
        words = query.lower().split()
        if callable(s[part].source):
            row = getattr(s[part].source, 'row', None)
            rows = []
            try:
                found = _surge().find(*words) if words else _surge().find(row['category']) if row else []
                rows = [dict(id=x['id'], name=x['name'], note='playing now' if row and x['id'] == row['id'] else x['category'])
                        for x in found[:60]]
            except FileNotFoundError:
                pass  # No local synth bank
            if query and len(rows) < 12:
                from instruments import phrase_keys
                keys = phrase_keys(s, part, -np.inf, np.inf) or [60]
                rows += [dict(id=x.id, name=' '.join(x.hit.title.split())[:60], note=x.hit.source)
                         for x in s.box.find(query, keys=keys, limit=24) if x.kind not in ('shot', 'surge')]
            return dict(sounds=rows)
        from alternatives import project
        rows = []
        for uid, _ in list(project(s.box)):  # Finish reading before titles open the index again.
            name = s.box.title(uid)
            if all(w in name.lower() for w in words):
                rows.append(dict(id=uid, name=name, note='playing now' if uid == getattr(s[part], '_sound_id', None) else 'in this project'))
        rows.sort(key=lambda x: x['note'] != 'playing now')
        if query:
            known = {x['name'] for x in rows}  # Tried sounds are already in the project.
            rows += [dict(id=x.id, name=x.hit.title.split('/')[-1][:60], note=x.hit.id.split(':')[0])
                     for x in s.box.find(query, limit=36, web=False) if x.kind == 'shot' and x.hit.title not in known
                     and f"{x.hit.id.split(':')[0]} {x.hit.title}" not in known]
        return dict(sounds=rows)

    def upload(self, name, data):
        """A file dropped on a track."""
        from tempfile import TemporaryDirectory
        from soundbox import SoundBox
        name = Path(name).name or 'sample.wav'
        with self.work, TemporaryDirectory() as folder:
            path = Path(folder)/('upload'+Path(name).suffix.lower())
            path.write_bytes(data)
            import incoming
            with incoming.silent():
                try:
                    sound = SoundBox(self.root).add(path, name=name)
                    _seconds(sound)
                except Exception:
                    raise ValueError(f'{name} is not a readable audio file') from None
        return dict(id=sound.stem, name=name)

    def trial(self, part, sound):
        """Hear a sound inside the song before it is chosen."""
        import project
        with self.work:
            s = self._session(None, part, sound)
            data = project.state(s)
            recipe = dict(revision=s._revision, part=part, sound=sound)
            key = self._stem_key(s, data, part, recipe)
            self._stem(key)
            return dict(stem=key, sound=data['parts'][part]['sound'].get('name') or '',
                        notes=self._notes(s, self._events(s).get(part, [])))

    # Changes

    def act(self, action, data):
        with self.work:
            s = self._session()
            if action == 'undo' and data.get('revision') != s._revision:
                raise Stale('The song has just changed. Try again')
            if action == 'undo':
                s.undo()
            elif action == 'tempo':
                self._tempo(s, data['bpm'])
            elif action == 'note':
                self._note(s, **{k: v for k, v in data.items() if k != 'revision'})
            elif action == 'keep':
                (s.keep if data['on'] else s.release)(data['part'], said='marked in the player')
            elif action == 'mix':
                s[data['part']].set(**{k: data[k] for k in ('gain_db', 'pan', 'mute') if k in data})
            elif action == 'sound':
                s.swap(data['part'], self._source(s, data['part'], data['sound']))
            else:
                raise ValueError(f'No action {action!r}')
            s.save()
            import project
            if s in project._open:
                project._open.remove(s)
            return self.song()


    def _note(self, s, part, at=None, key=None, to=None, pitch=None):
        """Add, move or remove one hit or note. `at` and `to` are written beats, None stands for nothing there."""
        s._hold(part, 'notes')
        source, own = s[part].source, [e for e in s.song.events if e.part == part]
        def there(beat, key):
            return [e for e in own if abs(e.beat-beat) < 1e-3 and (e.key is None if key is None else e.key is not None and abs(e.key-key) < .01)]
        old = [] if at is None else there(at, key)
        if at is not None and not old:
            raise Stale('The song has just changed. Try again')
        gone, new = {*old[:1]}, None
        if to is not None:
            if not 0 <= to < (s.bars+1)*s.beats_per_bar:
                raise ValueError('Stay inside the song')
            if old:
                new = replace(old[0], beat=float(to), key=old[0].key if pitch is None else float(pitch))
            else:
                # A new hit takes its level and length from the nearest one.
                near = min(own, key=lambda e: abs(e.beat-to), default=None)
                gain, pan, duration, offset, rate = (near.gain, near.pan, near.duration, near.offset, near.rate) if near else (
                    1., 0., 1. if callable(source) else None, 0., 1.)
                new = Event(part, float(to), source, gain, pan, duration, offset, rate, float(pitch) if callable(source) else None)
            if new.key is not None:
                accepts(s[part].player(new).source, part, new.beat, new.key, new.gain)
            gone.update(there(to, new.key))  # Two equal hits on one beat would only be louder.
        s.song.events = [new if new and old and e is old[0] else e for e in s.song.events if e not in gone or (new and old and e is old[0])]
        if new and not old:
            s.song.events.append(new)

    def _tempo(self, s, bpm):
        from effects import delay
        before, s.bpm = s.bpm, bpm
        for strip in (*s.strips.values(), s.master):
            for name, effect in strip.effects.items():
                kind, values = getattr(effect, 'recipe', None) or ('', {})
                if kind == 'delay':  # Echoes stay on the beat.
                    strip.effects[name] = delay(**{**values, 'seconds': values['seconds']*before/bpm})


def _surge():
    import surge
    return surge


def _seconds(source):
    import soundfile as sf
    if isinstance(source, np.ndarray):
        return len(source)/44100
    return sf.info(str(source)).duration


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _mine(self):
        """Another website must not reach this server through the browser."""
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        return host in ('127.0.0.1', 'localhost')

    def _send(self, code, body, kind='application/json', **headers):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(body)

    def _answer(self, work):
        self.server.seen = time.monotonic()
        if not self._mine():
            return self._send(403, dict(error='Local requests only'))
        try:
            work()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Stale as exc:
            self._send(409, dict(error=str(exc)))
        except FileNotFoundError as exc:
            self._send(404, dict(error=str(exc)))
        except ValueError as exc:
            self._send(400, dict(error=str(exc)))
        except Exception as exc:
            self._send(500, dict(error=f'{type(exc).__name__}: {exc}'))

    def do_GET(self):
        def work():
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            player = self.server.player
            if url.path == '/api/ping':
                return self._send(200, dict(root=str(player.root)))
            if url.path == '/api/song':
                return self._send(200, player.song())
            if url.path == '/api/audio':
                body = player.audio(query['key'], int(query['chunk']))
                return self._send(204 if body is None else 200, body or b'', 'application/octet-stream')
            if url.path == '/api/sounds':
                return self._send(200, player.sounds(query['part'], query.get('q', '')))
            name = 'index.html' if url.path == '/' else url.path[1:]
            if name not in {p.name for p in PAGE.iterdir()}:
                return self._send(404, dict(error='Not found'))
            self._send(200, (PAGE/name).read_bytes(), TYPES.get(Path(name).suffix, 'text/plain'))
        self._answer(work)

    def do_POST(self):
        def work():
            # Browsers cannot add this header from another origin without asking first.
            if self.headers.get('X-One-Take') != '1':
                return self._send(403, dict(error='Local requests only'))
            size, url, player = int(self.headers.get('Content-Length', 0)), urlparse(self.path), self.server.player
            if url.path == '/api/upload':
                if size > 60e6:
                    raise ValueError('Choose a file below 60 MB')
                return self._send(200, player.upload(parse_qs(url.query)['name'][0], self.rfile.read(size)))
            data = json.loads(self.rfile.read(min(size, 65536)) or b'{}')
            if url.path == '/api/try':
                return self._send(200, player.trial(data['part'], data['sound']))
            self._send(200, player.act(url.path.removeprefix('/api/'), data))
        self._answer(work)


def serve(root):
    root = Path(root).resolve()
    port = 8700+int(sha256(str(root).encode()).hexdigest(), 16) % 200  # The same song keeps its link.
    try:
        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError:
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    server.player, server.seen = Player(root), time.monotonic()
    note = root/'.takes'/'ui.json'
    note.parent.mkdir(exist_ok=True)
    note.write_text(json.dumps(dict(url=f'http://127.0.0.1:{server.server_port}/', pid=os.getpid())))

    def watch():
        while time.monotonic()-server.seen < IDLE:
            time.sleep(60)
        server.shutdown()
    Thread(target=watch, daemon=True).start()
    server.serve_forever()


def running(root):
    """The link of a live player for this folder."""
    try:
        url = json.loads((root/'.takes'/'ui.json').read_text())['url']
        with urlopen(url+'api/ping', timeout=2) as reply:
            return url if json.load(reply)['root'] == str(root) else None
    except (OSError, ValueError, KeyError):
        return None


def start(root='.'):
    root = Path(root).resolve()
    if not (root/'song.json').is_file():
        raise SystemExit(f'No song.json in {root}. Save the song first with s.save()')
    url = running(root)
    if url is None:
        (root/'.takes').mkdir(exist_ok=True)
        with (root/'.takes'/'ui.log').open('w') as log:
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(root), '--serve'], cwd=root,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(100):
            time.sleep(.1)
            url = running(root)
            if url or process.poll() is not None:
                break
    if url is None:
        raise SystemExit('The player did not start: '+(root/'.takes'/'ui.log').read_text()[-600:])
    return url


def main():
    parser = argparse.ArgumentParser(description='Open the micro sequencer for the song in this folder and print its link.')
    parser.add_argument('folder', nargs='?', default='.')
    parser.add_argument('--serve', action='store_true', help='stay in the foreground')
    args = parser.parse_args()
    if args.serve:
        return serve(args.folder)
    print(f'{start(args.folder)}\nGive this link to the listener, or open it in your browser tool. It follows every save.')


if __name__ == '__main__':
    main()
