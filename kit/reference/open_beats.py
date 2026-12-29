"""Find creator-dedicated Freesound type beats. An index hit never grants media access."""
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
from http.client import HTTPSConnection, HTTPException
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.parse import urlencode

import license_policy
from .library import Source
from .matching import artists_for, _norm, _type_subjects

_SITE = 'https://freesound.org'
_PAGE = re.compile(re.escape(_SITE) + r'/people/([A-Za-z0-9_.-]{1,64})/sounds/([1-9][0-9]{0,9})/')


@dataclass(frozen=True)
class Beat:
    title: str
    author: str
    url: str
    duration: float
    _artist: str = field(repr=False)
    _proof: str = field(repr=False)


class _Unavailable(ValueError):
    pass


def _read(host, path, mime, deadline, *, headers=None, limit=1_500_000):
    # Explicit HTTPS connections never follow redirects or load linked page assets.
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    conn = HTTPSConnection(host, timeout=min(8, remaining))
    try:
        conn.request('GET', path, headers={'Accept': mime, **(headers or {})})
        with conn.getresponse() as res:
            if res.status != 200:
                raise _Unavailable(f'HTTP {res.status}')
            if res.headers.get_content_type() != mime or res.headers.get('Content-Encoding', 'identity') != 'identity':
                raise _Unavailable('unexpected response')
            data = bytearray()
            while len(data) <= limit:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                if conn.sock:
                    conn.sock.settimeout(min(8, remaining))
                chunk = res.read1(65536)
                if not chunk:
                    return bytes(data)
                data.extend(chunk)
            raise _Unavailable('size limit')
    finally:
        conn.close()


def _candidates(artist, deadline):
    # Use the documented search API or the public index. Never crawl search pages.
    token = os.getenv('FREESOUND_API_KEY')
    if token:
        params = dict(query=artist, filter=license_policy.freesound_filter(False)+' duration:[60 TO 900]',
                      fields='url,name,duration,license', page_size=30)
        data = _read('freesound.org', '/apiv2/search/?' + urlencode(params), 'application/json',
                     deadline, headers={'Authorization': 'Token ' + token})
    else:
        params = dict(q=artist, source='freesound', license=license_policy.openverse_filter(False), page_size=30)
        data = _read('api.openverse.org', '/v1/audio/?' + urlencode(params), 'application/json', deadline)
    rows = json.loads(data)['results']
    if not isinstance(rows, list):
        raise _Unavailable('invalid result list')
    for row in rows[:30]:
        if not license_policy.beat_index(row['license'],direct=bool(token)):
            continue
        if token:
            url, title, duration = row['url'], row['name'], float(row['duration'])
        else:
            if row['source'] != 'freesound':
                continue
            url, title = row['foreign_landing_url'], row['title']
            duration = float(row.get('duration') or 0) / 1000
        if 60 <= duration <= 900 and _PAGE.fullmatch(url) and _matches(title, artist):
            yield url


def _matches(title, artist):
    # Apply the same title semantics to file verification as to catalog discovery.
    row=dict(title=title,kind='recording',artist='publisher')
    return (len(title)<=180 and license_policy.beat_title(_norm(title))
            and bool(_type_subjects(row,(artist,))))


class _Detail(HTMLParser):
    """Only publisher metadata, the main sound and the uploader's description."""
    def __init__(self):
        super().__init__()
        self.meta, self.players, self.licenses, self.description = {}, [], [], []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'div' and (self.depth or a.get('id') == 'soundDescriptionSection'):
            self.depth += 1
        if self.depth:
            return
        if tag == 'meta' and 'property' in a:
            self.meta[a['property']] = a.get('content')
        if tag == 'div' and a.get('data-size') == 'big' and 'bw-player' in a.get('class', '').split():
            self.players.append(a)
        if tag == 'a' and a.get('title') == 'Go to the full license text':
            self.licenses.append(a.get('href', ''))

    def handle_data(self, text):
        if self.depth:
            self.description.append(text)

    def handle_endtag(self, tag):
        if tag == 'div' and self.depth:
            self.depth -= 1


def _check(url, artist, deadline):
    match = _PAGE.fullmatch(url)
    if not match or not _norm(match[1]) or not _norm(artist):
        raise ValueError('Invalid Freesound work')
    author, sid = match.groups()
    page = _Detail()
    page.feed(_read('freesound.org', url[len(_SITE):], 'text/html', deadline).decode())
    page.close()
    if (page.depth or len(page.players) != 1 or page.meta.get('og:url') != url
            or page.meta.get('og:audio:artist') != author):
        raise _Unavailable('unverified detail page')
    player = page.players[0]
    title, uid = player['data-title'], player['data-user-id']
    seconds = float(player['data-duration'])
    desc = _norm(' '.join(page.description))
    decision=license_policy.beat_page(page.licenses,player.get('data-remix-group'),desc,_norm(title),_norm(artist))
    if (not decision.accepted or player['data-sound-id'] != sid
            or page.meta.get('og:audio:title') != title or not _matches(title, artist)
            or _norm(author).replace(' ', '') == _norm(artist).replace(' ', '')
            or not 60 <= seconds <= 900 or not re.fullmatch(r'[1-9][0-9]{0,11}', uid)):
        return None
    # Only the preview explicitly published for this sound AND uploader may be read.
    path = f'/previews/{int(sid)//1000}/{sid}_{uid}-lq.mp3'
    if player['data-mp3'] != 'https://cdn.freesound.org' + path:
        return None
    proof = hashlib.sha256((path + '\n' + desc).encode()).hexdigest()
    return Beat(title, author, url, seconds, artist, proof), path


def search(artists) -> tuple[list[Beat], list[str]]:
    found, warnings = {}, []
    deadline = monotonic() + 20
    names = artists_for('', artists)
    requested = {_norm(name).replace(' ', '') for name in names}
    for artist in names:
        provider = 'Freesound' if os.getenv('FREESOUND_API_KEY') else 'Openverse'
        try:
            for url in _candidates(artist, deadline):
                if url in found:
                    continue
                provider = 'Freesound'
                checked = _check(url, artist, deadline)
                if checked and _norm(checked[0].author).replace(' ', '') not in requested:
                    found[url] = checked[0]
                if len(found) == 6:
                    return list(found.values()), warnings
        except (_Unavailable, OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, _Unavailable) else 'metadata unavailable'
            warnings.append(f'Freesound search incomplete ({provider}: {reason}).')
            break  # A blocked or rate-limited index is not a negative result.
    return list(found.values()), warnings


def check_pages(artists, pages):
    """Take public leads from the live researcher, without trusting their attribution."""
    names=artists_for('', artists)
    requested={_norm(name).replace(' ', '') for name in names}
    found,warnings={},[]
    deadline=monotonic()+20
    if not isinstance(pages,list):
        return [], ['Expected a list of producer pages.']
    for row in pages:
        if not isinstance(row,dict):
            continue
        url,artist=row.get('url'),row.get('artist')
        if (not isinstance(url,str) or not _PAGE.fullmatch(url) or url in found
                or not isinstance(artist,str) or artist not in names):
            continue
        try:
            verified=_check(url,artist,deadline)
            if verified and _norm(verified[0].author).replace(' ', '') not in requested:
                found[url]=verified[0]
        except (_Unavailable,OSError,HTTPException,ValueError,TypeError,KeyError,OverflowError) as exc:
            reason=str(exc) if isinstance(exc,_Unavailable) else type(exc).__name__
            warnings.append(f'Producer page verification failed ({reason}).')
            if isinstance(exc,_Unavailable) and str(exc)=='HTTP 429':
                break
    return list(found.values()),warnings


def acquire(beat: Beat, folder: Path) -> Source:
    """Return a verified excerpt. The caller owns and removes the private session folder."""
    import soundfile as sf

    deadline = monotonic() + 25
    checked = _check(beat.url, beat._artist, deadline)
    if not checked or checked[0] != beat:
        raise ValueError('Unverified or changed Freesound metadata')
    data = _read('cdn.freesound.org', checked[1], 'audio/mpeg', deadline, limit=16_000_000)
    # Headers and declared duration can outlive a truncated preview. Count decoded frames.
    with sf.SoundFile(BytesIO(data)) as audio:
        if audio.format != 'MP3' or audio.channels not in (1, 2):
            raise ValueError('Expected an MP3 excerpt')
        frames = 0
        signal = False
        while len(block := audio.read(32768, dtype='float32')):
            frames += len(block)
            signal |= bool(abs(block).max() > 1e-5)
            if frames > (beat.duration + 1) * audio.samplerate:
                raise ValueError('Mismatched recording duration')
        seconds = frames / audio.samplerate
    if not signal or seconds < 60 or abs(seconds-beat.duration)>1:
        raise ValueError('Require a full-length rendition with at least 60 decoded seconds')
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Expected a private session directory')
    with NamedTemporaryFile(dir=folder, suffix='.mp3', delete=False) as out:
        try:
            out.write(data)
            out.flush()
        except OSError:
            Path(out.name).unlink(missing_ok=True)
            raise
    return Source(beat.url, beat.title, 'recording', Path(out.name), hashlib.sha256(data).hexdigest(),
                  available=seconds, complete=False, author=beat.author)
