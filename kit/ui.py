"""A small local player for the listener: loop bars, compare variants, choose, keep and undo.

.venv/bin/python kit/ui.py starts it for the song in this folder, prints a link and returns.
The page follows every new save. Nothing leaves this computer."""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
PAGE = HERE/'ui'
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.woff2': 'font/woff2'}
IDLE = 2*3600  # An open page keeps asking, so this counts from the moment it was closed.


class Stale(Exception):
    """The page shows an older song."""


class Player:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.cache = self.root/'.takes'/'ui'
        self.work = Lock()

    def _session(self, revision=None):
        import project
        from session import Session
        s = Session._open(self.root, revision, 'listener')
        project._open.remove(s)  # Only an explicit choice in the page may save.
        return s

    def head(self):
        from project import Store
        return Store(self.root).read()

    def takes(self, doc):
        """What can be compared: the song now, the version it replaced and the open variants."""
        variants, chosen = doc.get('variants', {}), doc.get('chosen')
        out = [dict(id=str(variants[chosen]['fork']), name=None, label='Original', change='')] if chosen in variants else []
        out.append(dict(id='song', name=chosen, label=chosen or 'Song now', change=variants.get(chosen, {}).get('change', '')))
        out += [dict(id=str(v['revision']), name=name, label=name, change=v['change'])
                for name, v in list(variants.items())[-6:] if name != chosen]
        return out

    def song(self):
        doc = self.head()
        rows = []
        for name, p in doc['parts'].items():
            sound = p['sound']
            rows.append(dict(name=name, sound=sound.get('name') or sound.get('custom') or '', gain_db=p['gain_db'],
                             mute=p['mute'], notes=len(p['notes']), kept=doc['kept'].get(name)))
        unit = doc['beats_per_bar']
        # Saved rows drop trailing defaults, so a plain hit may be just its beat.
        last = max([r[0]+(r[2] if len(r) > 2 and r[1] is not None and r[2] else 1e-6)
                    for p in doc['parts'].values() for r in p['notes']], default=0)
        bars = max(1, -int(-(last/unit-1e-6)//1))
        return dict(title=self.root.name, revision=doc['revision'], bpm=doc['bpm'], key=doc['key'], beats=unit, bars=bars,
                    parts=rows, takes=self.takes(doc), log=[[n, by, text] for n, by, text in reversed(doc['log'])],
                    undo=doc.get('previous') is not None)

    def audio(self, take, revision):
        """The mix of a take, or one part of the song."""
        doc = self.head()
        part = take[5:] if take.startswith('part:') else None
        number = doc['revision'] if take == 'song' or part is not None else int(take)
        if number == doc['revision'] and revision != number:
            raise Stale('The song has changed')
        names = list(doc['parts'])
        file = self.cache/f'{number:06}'/('mix.wav' if part is None else f'{names.index(part)}.wav')
        with self.work:
            if not file.exists():
                self._render(number, None if number == doc['revision'] else number)
        return file

    def _render(self, number, revision):
        import numpy as np
        import soundfile as sf
        from music import SR
        s = self._session(revision)
        order = {name: i for i, name in enumerate(s.strips)}
        draft = self.cache/f'.{number:06}.{os.getpid()}'
        draft.mkdir(parents=True, exist_ok=True)
        end = s.bars*s.beats_per_bar
        left = set(order)

        def keep(name, audio):
            if name in left:
                left.remove(name)
                sf.write(draft/f'{order[name]}.wav', audio, SR, subtype='PCM_16')
        mix = s.render(end, final=True, _stems=keep)
        for name in left:  # Muted or empty
            sf.write(draft/f'{order[name]}.wav', np.zeros_like(mix), SR, subtype='PCM_16')
        sf.write(draft/'mix.wav', mix, SR, subtype='PCM_16')
        shutil.rmtree(self.cache/f'{number:06}', ignore_errors=True)
        os.replace(draft, self.cache/f'{number:06}')
        done = sorted((p for p in self.cache.glob('[0-9]*') if p.is_dir()), key=lambda p: p.stat().st_mtime)
        for old in done[:-10]:
            shutil.rmtree(old, ignore_errors=True)

    def act(self, action, data):
        with self.work:
            s = self._session()
            if data.get('revision') != s._revision:
                raise Stale('The song has changed. Listen to the new version first')
            if action == 'choose':
                s.choose(data['name'])
            elif action == 'undo':
                s.undo()
            elif action == 'keep':
                (s.keep if data['on'] else s.release)(data['part'], said='marked in the player')
            else:
                raise ValueError(f'No action {action!r}')
            s.save()
            import project
            if s in project._open:
                project._open.remove(s)
        return self.song()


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
                return self._send(200, player.audio(query['take'], int(query['revision'])).read_bytes(), 'audio/wav')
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
            data = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 65536)) or b'{}')
            self._send(200, self.server.player.act(self.path.removeprefix('/api/'), data))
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
    parser = argparse.ArgumentParser(description='Open a local player for the song in this folder and print its link.')
    parser.add_argument('folder', nargs='?', default='.')
    parser.add_argument('--serve', action='store_true', help='stay in the foreground')
    args = parser.parse_args()
    if args.serve:
        return serve(args.folder)
    print(f'{start(args.folder)}\nGive this link to the listener, or open it in your browser tool. It follows every save.')


if __name__ == '__main__':
    main()
