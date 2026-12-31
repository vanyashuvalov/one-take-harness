"""Discover reference candidates. Search results carry no permission to use media."""
from http.client import HTTPException, HTTPSConnection
from itertools import zip_longest
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlencode


_MEDIA = {'.wav', '.mp3', '.flac', '.ogg', '.opus', '.m4a', '.aac', '.aif', '.aiff',
          '.mp4', '.mov', '.webm', '.mkv', '.m4v'}
_MAX_BYTES = 4 * 1024 * 1024
_TIMEOUT = 8


def _local(root, query):
    folder = Path(root).resolve() / 'References'
    # The project opts files in through this directory. Never follow links out.
    if folder.is_symlink() or not folder.is_dir():
        return
    words = re.findall(r'[^\W_]+', query.casefold())
    if not words:
        return
    for path in sorted(folder.rglob('*')):
        if path.suffix.lower() not in _MEDIA or path.is_symlink() or not path.is_file():
            continue
        name = str(path.relative_to(folder).with_suffix('')).casefold()
        if all(word in name for word in words) and path.resolve().is_relative_to(folder):
            yield dict(title=path.stem, source=str(path), provider='local')


def _request(host, path, params):
    # One fixed public endpoint, no redirects, browser cookies, config or media requests.
    deadline = monotonic() + _TIMEOUT
    conn = HTTPSConnection(host, timeout=_TIMEOUT)
    try:
        conn.request('GET', path + '?' + urlencode(params))
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError('Search unavailable')
            body = bytearray()
            while chunk := response.read1(65536):
                if monotonic() > deadline or len(body) + len(chunk) > _MAX_BYTES:
                    raise ValueError('Search response exceeded limits')
                body.extend(chunk)
            return body.decode('utf-8')
    finally:
        conn.close()


def _text(value):
    return ' '.join(value.split())[:240] if isinstance(value, str) else ''


def _recordings(query, limit, credits, warnings):
    raw = _request('itunes.apple.com', '/search', dict(term=query, media='music',
                                                       entity='song', limit=limit))
    items=json.loads(raw)['results']
    if len(credits)>1 and query in credits:
        try:
            # Reserve space for solo releases when collaborators have many joint credits.
            from itertools import islice
            yield from islice(_collaborations(query,credits,items),min(4,limit//2))
        except (HTTPException,OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            warnings.append('Joint credit lookup unavailable.')
    yield from _tracks(items)


def _collaborations(query, credits, items):
    # A text search for two performers can return unrelated duets. Look up each
    # public artist ID and check the track credit itself, never title or album text.
    from .matching import _subjects, _credit
    # Artist search returns homonyms. Use the unambiguous solo credit in this
    # request's song results instead of guessing from the first profile.
    matches={r.get('artistId') for r in items if isinstance(r,dict) and r.get('kind')=='song'
             and _credit(_text(r.get('artistName')))==_credit(query)}
    if len(matches)!=1:
        return
    uid=matches.pop()
    if type(uid) is not int or uid<=0:
        return
    songs=json.loads(_request('itunes.apple.com','/lookup',dict(id=uid,entity='song',limit=200)))
    for row in _tracks(songs['results']):
        people=_subjects('recording',row['artist'],row['title'],credits)
        if query in people and len(people)>1:
            yield row


def _tracks(items):
    # Only return the public album page for this track. Drop all other API links.
    for item in items:
        if not isinstance(item, dict) or item.get('kind') != 'song':
            continue
        title, artist = _text(item.get('trackName')), _text(item.get('artistName'))
        album, track = item.get('collectionId'), item.get('trackId')
        if not title or not artist or not all(type(i) is int and i > 0 for i in (album, track)):
            continue
        row = dict(title=f'{artist} — {title}', artist=artist, provider='Apple Music',
                   source=f'https://music.apple.com/us/album/{album}?i={track}',
                   context=_text(item.get('collectionName')))
        ms = item.get('trackTimeMillis')
        if type(ms) is int and ms > 0:
            row['duration'] = ms / 1000
        yield row


def _lessons(query):
    if not re.search(r'\b(tutorials?|lessons?|how to)\b', query, re.I):
        query += ' production tutorial'
    return sorted(_videos(query, sp=_LENGTHS[1]) or _videos(query), key=lambda row: row['duration'] < 120)


# The site's own length filter. Without it a plain style search returns hour-long mixes.
_LENGTHS = ('EgQQARgB', 'EgQQARgD')      # Videos under 4 minutes, videos of 4 to 20 minutes


def songs(query, limit=10):
    """Recordings of song length for exactly these words. Return (rows, warnings)."""
    pages, warnings = [], []
    for length in _LENGTHS:
        try:
            pages.append([dict(row, artist=row['context']) for row in _videos(query, sp=length)])
        except (HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            warnings.append('YouTube search unavailable.')
    # Both lengths in the order of the site, short ones first.
    rows = [r for pair in zip_longest(*pages) for r in pair if r]
    return list({r['source']: r for r in rows}.values())[:limit], warnings


def _videos(query, **more):
    page = _request('www.youtube.com', '/results', dict(search_query=query, **more))
    marker = re.search(r'var ytInitialData\s*=\s*', page)
    if not marker:
        raise ValueError('Missing search metadata')
    data, _ = json.JSONDecoder().raw_decode(page, marker.end())
    primary = data['contents']['twoColumnSearchResultsRenderer']['primaryContents']
    videos = []
    for section in primary['sectionListRenderer']['contents']:
        for item in section.get('itemSectionRenderer', {}).get('contents', []):
            video = item.get('videoRenderer')
            if not video:
                continue
            key = _text(video.get('videoId'))
            title = _text(''.join(run.get('text', '') for run in video.get('title', {}).get('runs', [])))
            clock = _text(video.get('lengthText', {}).get('simpleText'))
            if not title or not re.fullmatch(r'[\w-]{11}', key, re.ASCII):
                continue
            if not re.fullmatch(r'\d{1,3}(?::[0-5]\d){1,2}', clock):
                continue
            seconds = sum(int(n) * 60**i for i, n in enumerate(reversed(clock.split(':'))))
            channel = video.get('ownerText', {}).get('runs', [])
            videos.append(dict(title=title, provider='YouTube', duration=seconds,
                               source=f'https://www.youtube.com/watch?v={key}',
                               context=_text(channel[0].get('text')) if channel else ''))
    return videos


def search(query, kind, root=Path('.'), limit=6, *, local_only=False, public_only=False, credits=()):
    """Return (metadata rows, warnings) for a recording or lesson. Durations are seconds."""
    if kind not in ('recording', 'lesson'):
        raise ValueError('Choose recording or lesson')
    if not isinstance(query, str) or not query.strip() or len(query) > 240:
        raise ValueError('Use 1–240 characters for the search')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('Choose a limit from 1 to 20')
    query = query.strip()
    rows, warnings = [], []
    # Public discovery must never enumerate project files, even when the web request fails.
    if local_only:
        if public_only:
            raise ValueError('Choose either public or local search')
        try:
            for row in _local(root, query):
                rows.append(row)
                if len(rows) == limit:
                    break
        except OSError:
            warnings.append('Could not read all local references.')
        return rows, warnings
    beat = kind == 'recording' and re.search(r'\b(?:type[ -]?beat|beats?|instrumental|official audio)\b', query, re.I)
    provider = 'Apple Music' if kind == 'recording' and not beat else 'YouTube'
    try:
        if beat:
            # Preserve the actual uploader. An artist in a style label is not a performer credit.
            results = (dict(row, artist=row['context']) for row in _videos(query))
        else:
            results = (_recordings(query,limit,credits if public_only else (),warnings)
                       if kind=='recording' else _lessons(query))
        seen = {r['source'] for r in rows}
        for row in results:
            if row['source'] not in seen:
                seen.add(row['source'])
                rows.append(row)
                if len(rows) == limit:
                    break
        if kind=='recording':
            # A track can have the artist's name as its title. Labels describe catalog credits only.
            name=query.casefold()
            for row in rows:
                artist=row['artist'].casefold()
                row['artist_match']=('exact' if artist==name else 'partial' if name in artist else 'unconfirmed')
            rank={'exact':0, 'partial':1, 'unconfirmed':2}
            rows.sort(key=lambda r:rank.get(r.get('artist_match'),-1))
        if not seen:
            warnings.append(f'{provider} returned no matching metadata.')
    except (HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        warnings.append(f'{provider} search unavailable.')
    if public_only and beat:
        # A failure at either provider must leave the other provider's results usable.
        from . import producer_plots, commons
        try:
            uploads=producer_plots.search(query,limit if not rows else limit//2) if limit>1 or not rows else []
            rows=uploads+rows[:limit-len(uploads)]
        except (HTTPException,OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):
            warnings.append('Audius catalog search unavailable.')
        try:
            originals=commons.search(query)
            rows=(originals+rows)[:limit]
        except commons.ERRORS:
            warnings.append('Commons search unavailable.')
    return rows, warnings


def youtube_details(source):
    """Inspect the public listing only. Discard playback data and temporary links."""
    key = re.fullmatch(r'https://www\.youtube\.com/watch\?v=([\w-]{11})', source, re.ASCII)
    if not key:
        raise ValueError('Unknown lesson ID')
    try:
        page = _request('www.youtube.com', '/watch', dict(v=key[1]))
        marker = re.search(r'var ytInitialPlayerResponse\s*=\s*', page)
        if not marker:
            raise ValueError
        metadata, _ = json.JSONDecoder().raw_decode(page, marker.end())
        v = metadata['videoDetails']
        if v['videoId'] != key[1]:
            raise ValueError
        return dict(title=_text(v.get('title')),context=_text(v.get('author')),
                    duration=int(v['lengthSeconds']),description=v.get('shortDescription') or '',
                    channel_id=v.get('channelId'),live=bool(v.get('isLive') or v.get('isUpcoming')))
    except (HTTPException,OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        raise ValueError('Chapter metadata unavailable. Try another lesson or check the publisher.') from exc


def chapters(source):
    v=youtube_details(source)
    duration=v['duration']
    chapters=[]
    for line in v['description'].splitlines():
        match=re.match(r'^\s*(\d{1,3}(?::[0-5]\d){1,2})\s*[-–—:|]*\s*(.+)',line)
        if match:
            at=sum(int(x)*60**n for n,x in enumerate(reversed(match[1].split(':'))))
            if at<duration and '://' not in match[2]:
                chapters.append(dict(at=at,title=_text(match[2])[:120]))
    return dict(duration=duration,chapter_source='public description',chapters=chapters[:40])
