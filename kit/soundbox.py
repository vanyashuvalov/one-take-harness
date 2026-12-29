"""Project audio, provenance and listening. Only explicit discovery requests can use the network."""
import argparse
import base64
from contextlib import closing, contextmanager
from functools import lru_cache
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import monotonic, time
from uuid import uuid4

VERSION = 'box-1.7'
AUDIO = {'.wav', '.wave', '.flac', '.aif', '.aiff', '.ogg', '.mp3', '.opus', '.m4a', '.caf'}
SKIP = {'.git', '.venv', '__pycache__', 'node_modules', 'kit', 'deps', 'home', '.takes', '.soundbox', '.study', 'References'}
ROOM = Path(__file__).resolve().parents[1]
RUN = uuid4().hex
# Keep encoded chunks below common 1 MiB shell output caps and align base64 triplets.
CHUNK = 3 * 240_000


@lru_cache(maxsize=1)
def active():
    """Only the isolated composer gets implicit project storage."""
    if Path.home().resolve() == ROOM/'home' and (ROOM/'AGENTS.md').is_file():
        try:
            return SoundBox(ROOM)
        except (OSError, sqlite3.Error, ValueError) as exc:
            print('[Sound Box] Storage unavailable', type(exc).__name__, file=sys.stderr)


def _stamp(path):
    st = path.stat()
    return f'{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}'


def _credit(data):
    # Preserve separate provenance even when providers serve identical bytes.
    # Never copy signed download URLs or credentials into the project index.
    allowed = ('id', 'kind', 'title', 'page', 'license', 'license_url', 'attribution', 'tags', 'bpm', 'key',
               'service', 'prompt')
    def clean(m):
        return re.sub(r'[?#].*', '', re.sub(r'://[^/]*@', '://', m[0]))
    def scrub(v):
        if isinstance(v, str):
            return re.sub(r'https?://\S+', clean, v)
        if isinstance(v, (list, tuple)):
            return [scrub(item) for item in v]
        return v if isinstance(v, (int, float)) else None
    return {k: scrub(v) for k, v in (data or {}).items() if k in allowed}


class SoundBox:
    quiet = False  # Reopened songs print their own overview

    def __init__(self, root='.'):
        self.root = Path(root).resolve()
        self.store = self.root/'.soundbox'
        self.files = self.store/'audio'
        self.decoded = self.store/'decoded'
        self.clips = self.store/'clips'
        for folder in (self.store, self.files, self.decoded, self.clips):
            if folder.is_symlink():
                raise ValueError('Sound Box needs project-local storage')
            folder.mkdir(parents=True, exist_ok=True)
        self._scan = None
        if not (self.store/'.gitignore').exists():
            (self.store/'.gitignore').write_text('*\n')
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sounds(
                    id TEXT PRIMARY KEY, suffix TEXT, version TEXT, status TEXT, data TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS origins(
                    seq INTEGER PRIMARY KEY, name TEXT, stamp TEXT, id TEXT, parent TEXT,
                    action TEXT, credit TEXT, created REAL);
                CREATE INDEX IF NOT EXISTS names ON origins(name, seq);
                CREATE INDEX IF NOT EXISTS ids ON origins(id, seq);
                CREATE TABLE IF NOT EXISTS instruments(ref TEXT PRIMARY KEY, data TEXT);
                CREATE TABLE IF NOT EXISTS choices(token TEXT PRIMARY KEY, data TEXT, ref TEXT);
                CREATE TABLE IF NOT EXISTS auditions(stamp TEXT PRIMARY KEY, items TEXT);
                CREATE TABLE IF NOT EXISTS log(
                    seq INTEGER PRIMARY KEY, created REAL, run TEXT, version TEXT, op TEXT,
                    status TEXT, ms REAL, details TEXT);
            """)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.store/'index.sqlite', timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def event(self, op, status='ok', *, since=None, **details):
        # Only structured operation facts. No shell output, exception text or user prompts.
        try:
            ms = round(1000*(monotonic()-since), 2) if since is not None else None
            with self._db() as db:
                db.execute('INSERT INTO log VALUES(NULL,?,?,?,?,?,?,?)',
                           (time(), RUN, VERSION, op, status, ms, json.dumps(details)))
        except (sqlite3.Error, OSError, ValueError, TypeError):
            pass  # A logging failure must never change a render.

    @contextmanager
    def operation(self, op, **details):
        start = monotonic()
        try:
            yield details
        except Exception as exc:
            self.event(op, 'error', since=start, **details, error=type(exc).__name__)
            raise
        else:
            self.event(op, since=start, **details)

    def events(self, limit=25):
        with self._db() as db:
            return [dict(r, details=json.loads(r['details'])) for r in
                    db.execute('SELECT * FROM log ORDER BY seq DESC LIMIT ?', (limit,))]

    def _name(self, path):
        return str(path.relative_to(self.root)) if path.is_relative_to(self.root) else path.name

    def _snapshot(self, source, stamp):
        # A stable copy makes reruns independent of mutable filenames and path-based DSP caches.
        sha = hashlib.sha256()
        with source.open('rb') as src, NamedTemporaryFile(dir=self.files, delete=False) as tmp:
            draft = Path(tmp.name)
            try:
                for block in iter(lambda: src.read(1 << 20), b''):
                    sha.update(block)
                    tmp.write(block)
                tmp.flush()
                if stamp != _stamp(source):
                    raise OSError('Source is still being written')
                uid = sha.hexdigest()
                suffix = source.suffix.lower() if source.suffix.lower() in AUDIO else '.audio'
                with self._db() as db:
                    db.execute("INSERT OR IGNORE INTO sounds VALUES(?,?,?,'pending',NULL,NULL)",
                               (uid, suffix, VERSION))
                    suffix = db.execute('SELECT suffix FROM sounds WHERE id=?', (uid,)).fetchone()[0]
                    dest = self.files/(uid+suffix)
                    if not dest.exists():
                        draft.chmod(0o444)
                        os.replace(draft, dest)
                return dest
            finally:
                draft.unlink(missing_ok=True)

    def _decode(self, dest, cause):
        """Recover unsupported containers and imprecise MP3 lengths without changing the original."""
        from incoming import measure
        from soundprofile import enrich
        with self.operation('decode', id=dest.stem, reason=type(cause).__name__, decoder='ffmpeg'):
            # Accept local audio containers only. Keep rate, channel count and native level.
            with NamedTemporaryFile(suffix='.wav', dir=self.decoded, delete=False) as tmp:
                draft = Path(tmp.name)
            try:
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-y',
                                '-protocol_whitelist', 'file', '-format_whitelist', 'mov,mp3,ogg,aac',
                                '-i', str(dest), '-map', '0:a:0', '-map_metadata', '-1',
                                '-c:a', 'pcm_f32le', str(draft)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=180, check=True)
                row = enrich(draft, measure(draft))
                row.update(file=dest.name, decoder='ffmpeg', decode_reason=type(cause).__name__)
                draft.chmod(0o444)
                os.replace(draft, self.decoded/(dest.stem+'.wav'))
                return row
            finally:
                draft.unlink(missing_ok=True)

    def _analyze(self, dest):
        with self.operation('analyze', id=dest.stem) as log:
            try:
                from incoming import measure
                from soundprofile import enrich
                import soundfile as sf
                try:
                    row = enrich(dest, measure(dest))
                    row['decoder'] = 'soundfile'
                except (ValueError, sf.SoundFileError) as cause:
                    if dest.suffix not in ('.mp3', '.m4a', '.ogg', '.opus'):
                        raise
                    row = self._decode(dest, cause)
                # The extra evidence is optional. Errors must not erase a valid
                # profile, change the audio, or force a second decoder.
                try:
                    from timbre import measure as motion
                    pcm = self.decoded/(dest.stem+'.wav') if row['decoder']=='ffmpeg' else dest
                    detail = motion(pcm, row['profile'])
                    if detail:
                        json.dumps(detail, allow_nan=False)
                        row['timbre'] = detail
                    log['timbre'] = bool(detail)
                except Exception as exc:
                    self.event('timbre', 'error', id=dest.stem, error=type(exc).__name__)
                data = json.dumps(row, allow_nan=False)
                log.update(rate=row['rate'], seconds=row['file_seconds'], channels=row['channels'])
            except Exception as exc:
                with self._db() as db:
                    db.execute("UPDATE sounds SET status='failed',version=?,error=?,data=NULL WHERE id=?",
                               (VERSION, type(exc).__name__, dest.stem))
                raise
            with self._db() as db:
                db.execute("UPDATE sounds SET status='ready',version=?,data=?,error=NULL WHERE id=?",
                           (VERSION, data, dest.stem))
            # A missing portable copy must never make a usable recording unplayable.
            from soundview import sidecar
            try:
                sidecar(self, dest.stem, VERSION, row)
            except OSError as exc:
                self.event('profile.write', 'error', id=dest.stem, error=type(exc).__name__)

    def add(self, source, *, parent=None, action='import', credit=None, name=None, retry=True,
            service=None, prompt=None):
        """Pin a file or a 44.1 kHz float array. Return a playable path even if analysis fails.

        service and prompt remember the plugin a sound came from and what it was asked for."""
        if service or prompt:
            credit = dict(credit or {}, service=service or 'unnamed', prompt=prompt or '')
        from numpy import ndarray
        if isinstance(source, ndarray):
            from scipy.io import wavfile
            from music import SR, stereo
            # The engine plays float32. Avoid timestamped PEAK chunks on generated copies
            # so an unchanged array receives the same ID on subsequent assignments.
            samples = stereo(source) if source.ndim == 2 and source.shape[1] == 2 else source.astype('float32')
            with NamedTemporaryFile(suffix='.wav', dir=self.clips) as tmp:
                wavfile.write(tmp.name, SR, samples)
                return self.add(tmp.name, name=name or 'generated.wav', parent=parent, action=action, credit=credit)
        source = Path(source).resolve()
        if source.parent in (self.files, self.decoded):
            return self.path(source.stem)
        if not source.is_file():
            self.event('import', 'error', error='FileNotFoundError')
            raise FileNotFoundError(source)
        label = name or self._name(source)
        stamp = _stamp(source)
        origin = json.dumps(_credit(credit), sort_keys=True)
        parent_id = self.path(parent).stem if parent is not None else None
        with self._db() as db:
            old = db.execute('SELECT * FROM origins JOIN sounds USING(id) WHERE name=? ORDER BY seq DESC LIMIT 1',
                             (label,)).fetchone()
        known = old and old['stamp'] == stamp and (self.files/(old['id']+old['suffix'])).is_file()
        if known:
            dest = self.files/(old['id']+old['suffix'])
        else:
            with self.operation('import') as log:
                dest = self._snapshot(source, stamp)
                log.update(id=dest.stem, parent=parent_id)
        # The scanner and the download adapter can finish in either order. Commit a single
        # path change, retaining extra credit records without creating new audio revisions.
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT * FROM origins WHERE name=? ORDER BY seq DESC LIMIT 1',
                             (label,)).fetchone()
            same = old and old['id'] == dest.stem
            if same and not parent_id:
                parent_id = old['parent']
            if same and not credit:
                origin = old['credit']
            # A file may already have been auto-indexed before the author labels its use.
            relabel = same and action != 'import' and action != old['action']
            if not same or relabel or old['credit'] != origin or old['parent'] != parent_id:
                db.execute('INSERT INTO origins VALUES(NULL,?,?,?,?,?,?,?)',
                           (label, stamp, dest.stem, parent_id, action, origin, time()))
            elif old['stamp'] != stamp:
                db.execute('UPDATE origins SET stamp=? WHERE seq=?', (stamp, old['seq']))
        return self._playable(dest, retry)

    def _playable(self, dest, retry=False):
        # Per-file locks release on process death. Never hold a database lock during DSP.
        copy = self.decoded/(dest.stem+'.wav')
        with dest.open('rb') as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self._db() as db:
                status, version, data = db.execute('SELECT status,version,data FROM sounds WHERE id=?',
                                                   (dest.stem,)).fetchone()
            decoded = data and json.loads(data).get('decoder') == 'ffmpeg'
            if (version != VERSION or status == 'pending' or (retry and status == 'failed')
                    or (status == 'ready' and not (self.files/(dest.stem+'.scope.json')).is_file())
                    or (decoded and not copy.is_file())):
                try:
                    self._analyze(dest)
                except Exception:
                    # Unsupported formats remain available for a different decoder or a later retry.
                    return dest
                with self._db() as db:
                    data = db.execute('SELECT data FROM sounds WHERE id=?', (dest.stem,)).fetchone()[0]
                decoded = json.loads(data).get('decoder') == 'ffmpeg'
        return copy if decoded else dest

    def start(self):
        """Surface the last cards immediately and collect unobserved files while playing."""
        if self._scan is None or self._scan.done():
            from concurrent.futures import ThreadPoolExecutor
            recent = [] if self.quiet else self.recent(3, refresh=False)
            if recent:
                print('[Sound Box]', json.dumps(recent), file=sys.stderr)
            pool = ThreadPoolExecutor(max_workers=1)
            self._scan = pool.submit(self._reconcile)
            pool.shutdown(wait=False)

    def refresh(self):
        scan, self._scan = self._scan, None
        if scan is not None:
            scan.result()
        return self._reconcile()

    def _reconcile(self):
        """Reconcile shell downloads, C writers and archives. Never follow links out of the project."""
        changed = []
        with self._db() as db:
            cache = {r['name']: r for r in db.execute(
                'SELECT name,stamp,id,suffix,status,version FROM origins JOIN sounds USING(id) ORDER BY seq')}
        with self.operation('refresh') as log:
            for folder, dirs, files in os.walk(self.root):
                dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(folder)/d).is_symlink())
                for filename in sorted(files):
                    p = Path(folder)/filename
                    if p.suffix.lower() not in AUDIO or p.is_symlink() or not p.is_file():
                        continue
                    try:
                        if not p.resolve().is_relative_to(self.root):
                            continue
                        old = cache.get(self._name(p))
                        if (old and old['stamp'] == _stamp(p) and old['version'] == VERSION
                                and old['status'] != 'pending' and (self.files/(old['id']+old['suffix'])).is_file()):
                            continue
                        changed.append(self.add(p, retry=False))
                    except OSError as exc:
                        self.event('refresh.file', 'error', error=type(exc).__name__)
            log['count'] = len(changed)
            if changed and self.root == ROOM and Path.home().resolve() == ROOM/'home':
                print('[Sound Box] New files', len(changed), json.dumps(self.recent(3, refresh=False)), file=sys.stderr)
        return changed

    def path(self, sound):
        """Accept either a path or an unambiguous ID from a card."""
        if isinstance(sound, str) and re.fullmatch('[0-9a-f]{8,64}', sound):
            with self._db() as db:
                hits = db.execute('SELECT id,suffix FROM sounds WHERE id LIKE ? LIMIT 2', (sound+'%',)).fetchall()
            if len(hits) != 1:
                raise KeyError(f'Unknown or ambiguous ID {sound}')
            return self._playable(self.files/(hits[0]['id']+hits[0]['suffix']))
        if isinstance(sound, str) and re.fullmatch('pick-[0-9a-f]{12}', sound):
            from discovery import _options
            if _options(self, sound)[0]['kind'] != 'shot':
                raise ValueError(f'{sound} is an instrument, not one recording. Hear it with box.listen, '
                                 'play it with s.add(part, box.pick(id))')
            return self.path(self.pick(sound))
        return self.add(sound, retry=False)

    def original(self, sound):
        """Return the untouched input, even when the player needs a decoded copy."""
        record = self.info(sound)
        return self.files/(record['id']+record['suffix'])

    def info(self, sound):
        uid = self.path(sound).stem
        with self._db() as db:
            record = dict(db.execute('SELECT * FROM sounds WHERE id=?', (uid,)).fetchone())
            record['origins'] = [dict(r, credit=json.loads(r['credit'])) for r in
                                  db.execute('SELECT * FROM origins WHERE id=? ORDER BY seq', (uid,))]
        record['analysis'] = json.loads(record.pop('data') or 'null')
        return record

    def title(self, sound):
        """A readable name: the credited title or the file name of its first import."""
        first = self.info(sound)['origins'][0]
        return first['credit'].get('title') or Path(first['name']).name

    def history(self, source):
        from itertools import groupby
        with self._db() as db:
            rows = db.execute('SELECT id FROM origins WHERE name=? ORDER BY seq',
                              (self._name(Path(source).resolve()),))
            return [uid for uid, _ in groupby(r[0] for r in rows)]

    def recent(self, limit=12, *, refresh=True):
        from soundview import card
        if refresh:
            self.refresh()
        with self._db() as db:
            rows = db.execute('''SELECT name,id,status,error,data,MAX(seq) AS pos FROM origins
                                 JOIN sounds USING(id) GROUP BY id ORDER BY pos DESC LIMIT ?''', (limit,))
            result = []
            for row in rows:
                profile = card(json.loads(row['data'])) if row['data'] else {}
                result.append(dict(id=row['id'][:12], name=row['name'], status=row['status'],
                                   error=row['error'], **profile))
        self.event('cards', 'returned', count=len(result), ids=[r['id'] for r in result])
        return result

    def reference_checkpoint(self):
        # Skip repeated nagging once the real reference_ready.json gate has already passed.
        if (self.root / '.study' / 'reference_ready.json').is_file():
            return
        from reference.evidence import remind
        remind(self)

    def packs(self, *queries, indexes=None, limit=8):
        """Rank live publisher pages, or search a supplied public index."""
        import webpacks
        self.reference_checkpoint()
        return webpacks.search(self, queries, indexes, limit)

    def pack_links(self, page):
        """List direct archive links on a public landing page."""
        import webpacks
        return webpacks.archives(self, page)

    def pack(self, source, *, page=None, license=None, attribution=None):
        """Inspect a publisher page or ZIP and choose audio members by name."""
        from webpacks import Pack
        return Pack(self, source, page=page, license=license, attribution=attribution)

    def find(self, *queries, keys=None, limit=12, allow_by=False, similar_to=None, max_seconds=12,
             sources=None, web=True):
        """Explore public phrases together. Supply keys for banks and Surge alongside one-shots."""
        self.reference_checkpoint()
        from discovery import find
        return find(self, queries, keys=keys, limit=limit, allow_by=allow_by,
                    similar_to=similar_to, max_seconds=max_seconds, sources=sources, web=web)

    def words(self):
        """The names, categories and tags that find() can match. Pick search words from here."""
        from discovery import vocabulary
        return vocabulary()

    def pick(self, token, *, root=None, retry=False):
        """Fetch one result, then recall it offline. A shot with a known root becomes a player."""
        from discovery import pick
        return pick(self, token, root=root, retry=retry)

    def instruments(self, query, *, limit=6):
        """Look up playable banks by public instrument terms. No audio is fetched."""
        from banksearch import search
        with self.operation('instrument.search') as log:
            found = search(query, limit=limit)
            log['results'] = [hit.id for hit in found]
            return found

    def instrument(self, source, *, keys=None, title=None, **env):
        """Open a search hit, project bank ID, public name, local root map or folder."""
        from instruments import instrument
        return instrument(self, source, keys=keys, title=title, **env)

    def alternatives(self, role, *, query=None, like=None, within=None, online=None,
                     limit=4, diverse=True, max_seconds=None, sources=None, allow_by=False):
        """Find playable originals by role. Only public terms go online, never the anchor."""
        from alternatives import find
        return find(self, role, query=query, like=like, within=within, online=online,
                    limit=limit, diverse=diverse, max_seconds=max_seconds, sources=sources,
                    allow_by=allow_by)

    def near(self, sound=None, *, within=None, limit=6, diverse=False):
        """Acoustic neighbors or a spread of alternatives. Return playable immutable paths."""
        from soundprofile import neighbors
        with self.operation('near', diverse=diverse) as log:
            anchor = self.path(sound).stem if sound is not None else None
            if within is None:
                from alternatives import project
                pool = dict(project(self))
            else:
                items = within.values() if isinstance(within, dict) else within
                pool = {r['id']: r['analysis'] for r in (self.info(p) for p in items) if r['analysis']}
            row = pool.pop(anchor, None)
            if anchor and not row:
                row = self.info(anchor)['analysis']
                if row is None:
                    raise ValueError('Analysis unavailable for the anchor')
            ids = neighbors(row, pool, limit, diverse)
            log.update(anchor=anchor, pool=len(pool), results=ids)
            return [self.path(uid) for uid in ids]

    def listen(self, sound, *, start=0, seconds=None, mode='stereo', rate=None, screens=True, auto=False):
        """Prepare a clip. The receiving audio tool determines whether it reaches a listener."""
        from listen import prepare
        from soundview import bind, linked, phrase, show
        if isinstance(sound, (list, tuple, set, dict)):
            raise TypeError('box.listen opens one sound. Call it once per ID or path. To compare sounds in the '
                            'music use s.audition(part, within=options, bar=i).')
        identity=None
        if isinstance(sound,str) and sound.startswith('pick-'):
            from discovery import _options
            data,_=_options(self,sound)
            if data['kind']!='shot':
                # Analyze a disposable performance. Playback of the original ID
                # still opens the live instrument, including its native effects.
                player=self.pick(sound)
                notes=data.get('keys') or [60]
                note=notes[len(notes)//2]
                with self.operation(data['kind']+'.preview',token=sound,note=note) as preview:
                    synth=data['kind']=='surge'
                    identity=player.identity() if synth else player.describe([note])
                    preview.update(identity)
                    sound=self.add(player(440*2**((note-69)/12),1.4,44100),
                                   name=data['id']+'.wav',action=data['kind']+'.preview',
                                   credit=dict(title=player.row['name'] if synth else player.title,provider=data['kind']))
        with self.operation('clip.prepare', mode=mode) as log:
            # Replaying a listening copy should never add it to the sample pool.
            items = []
            source = Path(sound) if isinstance(sound, (str, Path)) else None
            # An audio-only trial must never reattach source cards, solos or identifiers.
            # Recognize a portable copy by its neutral filenames and adjacent manifest.
            hidden = False
            if source is not None and re.fullmatch(r'(?:[A-Z]|reel)\.wav', source.name):
                try:
                    with (source.parent/'manifest.json').open() as stream:
                        manifest = json.loads(stream.read(4096))
                    if isinstance(manifest, dict) and manifest.get('audio_only') is True:
                        files = manifest.get('files')
                        hidden = (source.is_file() and not source.is_symlink() and isinstance(files, dict)
                                  and (manifest.get('reel') == source.name if source.name == 'reel.wav'
                                       else files.get(source.stem) == source.name))
                except (OSError, ValueError):
                    pass
            if hidden:
                screens = auto = False
            elif source is not None and source.is_file():
                items = linked(self, source)
            if hidden or (source is not None and source.resolve().is_relative_to(self.clips)):
                path = Path(sound).resolve()
                log['input_clip'] = path.name
            else:
                path = self.path(sound)
                log['id'] = path.stem
            if auto and seconds is None and not items:
                seconds = 8
            result = prepare(path, folder=self.clips, start=start, seconds=seconds, mode=mode, rate=rate)
            log.update({k: v for k, v in result.items() if k != 'file'})
            if identity is not None:
                result['notes'].append(dict(patch=identity,note=note))
            log['clip'] = Path(result['file']).name
            if screens:
                # Resolve the original IDs before re-encoding. A comparison WAV only
                # contains the mix and cannot tell us which one-shot made each hit.
                try:
                    if not items and 'id' in log:
                        items = [dict(id=log['id'], kind='file', start=result['start'], seconds=result['seconds'])]
                    # A rendered synth has no recording behind it. Show the phrase itself.
                    result['screens'] = show(self, items) if items else [phrase(self, result['file'])]
                    if not auto:
                        bind(self, result['file'], items)
                except Exception as exc:
                    self.event('scope.unavailable','error',clip=log['clip'],error=type(exc).__name__)
                    result['notes'].append('Scope unavailable: '+type(exc).__name__)
            return result

    def transfer(self, clip, index=None):
        """Transfer a WAV in bounded chunks or record an explicit host submission."""
        if not re.fullmatch(r'listen-[A-Za-z0-9_-]+\.wav|scope-[0-9a-f]{64}\.png', clip):
            raise ValueError('Use the generated clip name')
        path = self.clips/clip
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(clip)
        if index is None:
            if clip.endswith('.png'):
                self.event('scope.submit', 'host_reported', page=clip)
            else:
                self.event('clip.submit', 'host_reported', clip=clip)
            return
        with self.operation('clip.chunk', clip=clip, index=index) as log:
            with path.open('rb') as stream:
                stream.seek(index*CHUNK)
                data = stream.read(CHUNK)
            if not data:
                raise ValueError('No payload at this offset')
            sys.stdout.buffer.write(base64.b64encode(data))
            sys.stdout.buffer.flush()
            log['bytes'] = len(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest='cmd', required=True)
    for name in ('recent', 'events'):
        cmd.add_parser(name).add_argument('--limit', type=int, default=12)
    cmd.add_parser('info').add_argument('sound')
    play = cmd.add_parser('listen')
    play.add_argument('sound')
    play.add_argument('--start', type=float, default=0)
    play.add_argument('--seconds', type=float)
    play.add_argument('--mode', default='stereo')
    play.add_argument('--rate', type=int)
    play.add_argument('--base64', action='store_true')
    play.add_argument('--host', action='store_true')
    send = cmd.add_parser('chunk')
    send.add_argument('clip')
    send.add_argument('index', type=int)
    cmd.add_parser('submitted').add_argument('clip', nargs='+')
    args = parser.parse_args()
    box = active() or SoundBox()
    if args.cmd in ('chunk', 'submitted'):
        if args.cmd == 'submitted':
            for name in args.clip:
                box.transfer(name)
        else:
            box.transfer(args.clip, args.index)
        return
    if args.cmd == 'listen':
        result = box.listen(args.sound, start=args.start, seconds=args.seconds, mode=args.mode, rate=args.rate,
                            screens=not args.base64, auto=args.host)
        path = Path(result['file'])
        def describe(item):
            path = Path(item['file'])
            size = path.stat().st_size
            item.update(clip=path.name, chunks=math.ceil(size/CHUNK), encoded_size=4*math.ceil(size/3))
        describe(result)
        for page in result.get('screens', []):
            describe(page)
            # Dry auditions retain native channels, sample rate and gain. Do not
            # mistake a custom instrument's rendered lane for an isolated hit.
            if args.host:
                page['solos'] = []
                for entry in page['cards']:
                    if entry['kind'] == 'source':
                        solo = box.listen(entry['id'], seconds=8, screens=False)
                        describe(solo)
                        page['solos'].append(dict(solo, id=entry['id']))
        if args.base64:
            # This log attests to a written payload only. Host truncation or model omission is possible.
            with box.operation('clip.stdout', clip=path.name) as log:
                data = path.read_bytes()
                sys.stdout.buffer.write(base64.b64encode(data))
                sys.stdout.buffer.flush()
                log.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            return
    elif args.cmd == 'info':
        result = box.info(args.sound)
    elif args.cmd == 'recent':
        result = box.recent(args.limit)
    else:
        result = box.events(args.limit)
    print(json.dumps(result, indent=2, allow_nan=False))


import hints
hints.guard(SoundBox)


if __name__ == '__main__':
    main()
