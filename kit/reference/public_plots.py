"""Discover published Archive PNGs. Chart inspection is neither listening nor a media license."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha1
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
import json
import re
from time import monotonic
from unicodedata import normalize
from urllib.parse import quote, unquote, urlsplit

from PIL import Image

from . import catalog


@dataclass(frozen=True)
class Plot:
    artist: str
    title: str
    release: str
    catalog: str
    page: str
    spectrum: str
    waveform: str
    duration: float
    spectrum_sha1: str
    waveform_sha1: str


_ITEM = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}')
_SKIP = re.compile(r'(?<![a-z0-9])(?:leaks?|leaked|unreleased|bootleg|fake|remix(?:es)?|'
                   r'fan[ -]?made|slowed|sped[ -]?up|mashup|78|lp|karaoke|demo|playlist|'
                   r'extended intro|type beat|remaster(?:ed)?)(?![a-z0-9])', re.I)
_ERRORS = (HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError)
_MAX = 2_000_000


def _key(value):
    return re.sub(r'[\W_]+', '', normalize('NFKC', value).casefold()) if isinstance(value, str) else ''


def _json(host, path, **params):
    # Retry transport and service failures once. Size limits and parsing errors stand.
    try:
        body = catalog._request(host, path, params)
    except (OSError, HTTPException, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc) != 'Search unavailable':
            raise
        body = catalog._request(host, path, params)
    return json.loads(body)


def _songs(artist):
    # Direct song search omits entire releases for some artists. Resolve the top
    # exact artist first and keep only its own recent tracks, not namesakes.
    artists = _json('itunes.apple.com', '/search', term=artist, entity='musicArtist', limit=8)
    uid = next((a['artistId'] for a in artists['results']
                if _key(a.get('artistName')) == _key(artist)), None)
    if type(uid) is not int or uid <= 0:
        return {}
    result = _json('itunes.apple.com', '/lookup', id=uid, entity='song', limit=200)
    index = {}
    for row in result['results']:
        if (row.get('kind') != 'song' or row.get('artistId') != uid
                or _key(row.get('artistName')) != _key(artist)
                or not re.match(r'20\d{2}-', row.get('releaseDate', ''))):
            continue
        track, album, ms = (row.get(k) for k in ('trackId', 'collectionId', 'trackTimeMillis'))
        name = catalog._text(row.get('trackName'))
        release = catalog._text(row.get('collectionName'))
        if not name or not release or not all(type(n) is int and n > 0 for n in (track, album, ms)):
            continue
        link = f'https://music.apple.com/us/album/{album}?i={track}'
        index.setdefault((_key(name), _key(release)), (ms / 1000, link))
    return index


def _candidates(artist, songs):
    response = _json('archive.org', '/advancedsearch.php',
                     q=f'mediatype:audio AND creator:"{artist}"', rows=80, output='json',
                     **{'fl[]': 'identifier,title,creator'})
    releases = {album for _, album in songs if len(album) >= 3}
    candidates = {}
    for row in response['response']['docs']:
        ident, name = row.get('identifier', ''), row.get('title', '')
        if (not _ITEM.fullmatch(ident) or _key(row.get('creator')) != _key(artist)
                or _SKIP.search(ident + ' ' + name)):
            continue
        title = _key(name)
        candidates[ident] = (0 if title in releases else
                             1 if any(album in title for album in releases) else 2)
    return sorted(candidates, key=candidates.get)[:8]


def _image(ident, file):
    name = file['name']
    if (not name.endswith('.png') or len(name) > 400 or re.search(r'[\\%?#\x00-\x1f]', name)
            or any(part in ('', '.', '..') for part in name.split('/'))
            or not re.fullmatch('[0-9a-f]{40}', file.get('sha1', ''))
            or not 0 < int(file.get('size', 0)) <= _MAX):
        raise ValueError('Invalid PNG metadata')
    return f'https://archive.org/download/{ident}/{quote(name)}', file['sha1']


def _release(ident, artist):
    data = _json('archive.org', '/metadata/' + ident)
    meta = data['metadata']
    if (meta.get('identifier') != ident or meta.get('mediatype') != 'audio'
            or _key(meta.get('creator')) != _key(artist)
            or _SKIP.search(' '.join(str(meta.get(k,'')) for k in ('identifier','title','subject','description')))
            or re.match(r'(?:18|19)\d\d', str(meta.get('date') or meta.get('year')))):
        return
    # Bind both derivatives to the very same original, not just a similar filename.
    files = data['files']
    derivatives = {(r.get('original'), r.get('format')): r for r in files
                   if r.get('source') == 'derivative' and r.get('format') in ('Spectrogram', 'PNG')}
    for row in files:
        if row.get('source') != 'original':
            continue
        name = row.get('name','')
        title, album = catalog._text(row.get('title')), catalog._text(row.get('album'))
        if (not title or not album or _key(row.get('artist')) != _key(artist)
                or _key(row.get('creator', artist)) != _key(artist)
                or _SKIP.search(' '.join((name, title, album)))
                or not re.search(r'\.(mp3|flac|wav|m4a|ogg)$', name, re.I)):
            continue
        try:
            duration = float(row['length'])
            spec, wave = (derivatives[name, fmt] for fmt in ('Spectrogram', 'PNG'))
            stem = name.rsplit('.', 1)[0]
            if (not 60 <= duration <= 1200 or spec['name'] != stem+'_spectrogram.png'
                    or wave['name'] != stem+'.png'):
                continue
            spectrum, sh = _image(ident, spec)
            waveform, wh = _image(ident, wave)
        except (KeyError, ValueError, TypeError):
            continue
        yield dict(artist=artist, title=title, release=album, duration=duration,
                   page='https://archive.org/details/'+ident, spectrum=spectrum, waveform=waveform,
                   spectrum_sha1=sh, waveform_sha1=wh)


def discover(artists):
    """Return a bounded set of independently matched PNG pairs and coverage warnings."""
    if isinstance(artists, str):
        artists = [artists]
    plots, warnings = [], []
    for artist in dict.fromkeys(artists):
        if not _key(artist) or len(artist) > 100 or re.search(r'["\\\x00-\x1f]', artist):
            raise ValueError('Use a public artist name')
        matched = {}
        try:
            songs = _songs(artist)
            ids = _candidates(artist, songs)
        except _ERRORS:
            warnings.append(f'{artist}: public metadata unavailable.')
            continue
        def read(ident):
            try:
                return list(_release(ident, artist))
            except _ERRORS:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            for rows in pool.map(read, ids):
                if rows is None:
                    warnings.append(f'{artist}: an archive item was unavailable.')
                    continue
                for row in rows:
                    key = _key(row['title']), _key(row['release'])
                    song = songs.get(key)
                    if song and abs(song[0] - row['duration']) <= 1:
                        matched.setdefault(key[0], Plot(**row, catalog=song[1]))
        if not matched:
            warnings.append(f'{artist}: no verified public chart pairs.')
        # Preserve catalog ranking across releases instead of filling the list from one upload.
        rank = {song[1]: i for i, song in enumerate(songs.values())}
        plots.extend(sorted(matched.values(), key=lambda r: rank[r.catalog])[:16])
    return plots, warnings


def _png(url, digest, dimensions):
    # Only Archive may redirect the canonical PNG, and only to an Archive
    # storage node for the same item and derivative. Never follow a media link.
    original = urlsplit(url)
    suffix = unquote(original.path.removeprefix('/download/'))
    deadline = monotonic() + 22
    for hop in range(3):
        u = urlsplit(url)
        path = unquote(u.path)
        valid = (u.netloc == 'archive.org' and path == '/download/' + suffix) if not hop else (
            re.fullmatch(r'(?:[a-z0-9-]+\.)+archive\.org', u.netloc)
            and re.fullmatch(r'/(?:\d+/)?items/' + re.escape(suffix), path))
        if (not valid or u.scheme != 'https' or u.query or u.fragment
                or not suffix.endswith('.png') or monotonic() >= deadline):
            raise ValueError('Unexpected chart location')
        conn = HTTPSConnection(u.netloc, timeout=max(.1, deadline - monotonic()))
        try:
            conn.request('GET', u.path, headers={'Accept':'image/png'})
            with conn.getresponse() as res:
                if res.status in (301,302,303,307,308):
                    url = res.getheader('Location', '')
                    continue
                if res.status != 200 or res.headers.get_content_type() != 'image/png':
                    raise ValueError('Chart unavailable')
                content = bytearray()
                while block := res.read1(65536):
                    if len(content) + len(block) > _MAX or monotonic() >= deadline:
                        raise ValueError('Chart exceeded limits')
                    content.extend(block)
        finally:
            conn.close()
        if not content.startswith(b'\x89PNG\r\n\x1a\n') or sha1(content).hexdigest() != digest:
            raise ValueError('Chart checksum mismatch')
        with Image.open(BytesIO(content), formats=('PNG',)) as image:
            # Spectrum label widths vary across Archive generations.
            shape = (image.size == dimensions if dimensions else
                     512 <= image.width <= 2048 and 384 <= image.height <= 1024)
            if not shape or image.is_animated:
                raise ValueError('Unexpected chart dimensions')
            image.verify()
        return bytes(content)
    raise ValueError('Too many chart redirects')


def fetch(plot):
    """Return verified spectrogram and waveform PNG bytes, in that order."""
    prefix = 'https://archive.org/details/'
    ident = plot.page.removeprefix(prefix)
    if (not plot.page.startswith(prefix) or not _ITEM.fullmatch(ident)
            or not re.fullmatch(r'https://music\.apple\.com/us/album/[1-9]\d*\?i=[1-9]\d*', plot.catalog)):
        raise ValueError('Unexpected chart source')
    if not any(
            Plot(**row, catalog=plot.catalog) == plot for row in _release(ident, plot.artist)):
        raise ValueError('Chart metadata changed')
    with ThreadPoolExecutor(max_workers=2) as pool:
        spectrum = pool.submit(_png, plot.spectrum, plot.spectrum_sha1, None)
        waveform = pool.submit(_png, plot.waveform, plot.waveform_sha1, (800, 200))
        return spectrum.result(), waveform.result()
