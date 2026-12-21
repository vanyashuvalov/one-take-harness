"""Find sampled instruments by name. Queries stay local. Only fetch() requests audio."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from functools import lru_cache
from http.client import HTTPException
from io import BytesIO
import json
from numbers import Integral
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
import warnings

import soundfile as sf

from soundbox import active


@dataclass(frozen=True)
class Hit:
    id: str
    title: str
    source: str
    license: str
    url: str


# Audio terms come from the banks' README and sample license, not the code licenses.
_GM = 'gleitz/midi-js-soundfonts'
_TONE = 'nbrosowsky/tonejs-instruments'
_LICENSE = {
    'FluidR3_GM': ('CC BY 3.0 US', 'by/3.0/us'),
    'MusyngKite': ('CC BY-SA 3.0', 'by-sa/3.0'),
    'FatBoy': ('CC BY-SA 3.0', 'by-sa/3.0'),
    'Tonejs': ('CC BY 3.0', 'by/3.0'),
}
_FAILURES = (OSError, ValueError, HTTPException, sf.SoundFileError)
_MAX_ROOTS = 16


def lookup(hit_id: str) -> Hit:
    """Reconstruct a previous search result offline. Availability is checked on fetch."""
    source, _, slug = hit_id.partition(':')
    pattern = r'[a-z0-9][a-z0-9-]{0,79}' if source == 'Tonejs' else r'[a-z0-9][a-z0-9_]{0,79}'
    if source not in _LICENSE or not re.fullmatch(pattern, slug):
        raise ValueError('Use the source:instrument ID returned by banksearch.search')
    directory = (f'{_TONE}/tree/master/samples/{slug}' if source == 'Tonejs' else
                 f'{_GM}/tree/gh-pages/{source}/{slug}-mp3')
    return Hit(hit_id, re.sub('[-_]', ' ', slug), source, _LICENSE[source][0],
               'https://github.com/' + directory)


def _read(source, path, limit):
    # All requests are fixed public paths. A failed mirror never changes the selected bank.
    if source == 'Tonejs':
        bases = (f'https://raw.githubusercontent.com/{_TONE}/master/',
                 f'https://cdn.jsdelivr.net/gh/{_TONE}@master/')
    else:
        bases = (f'https://gleitz.github.io/midi-js-soundfonts/{source}/',
                 f'https://cdn.jsdelivr.net/gh/{_GM}@gh-pages/{source}/')
    for base in bases:
        try:
            req = Request(base + path, headers={'User-Agent': 'OneTakeHarness/1.0'})
            with urlopen(req, timeout=8) as response:
                data = response.read(limit + 1)
                if not 0 < len(data) <= limit:
                    raise ValueError('Invalid bank response size')
                return data
        except (OSError, HTTPException, ValueError):
            if base == bases[-1]:
                raise


@lru_cache(maxsize=4)
def _index(source):
    if source == 'Tonejs':
        # Treat JavaScript strictly as text. Some bindings point one octave off
        # or reuse a file. A recording has one real root, taken from its filename.
        text = _read(source, 'Tonejs-Instruments.js', 256_000).decode()
        blocks = re.findall(r"'([a-z0-9-]+)'\s*:\s*\{([^{}]*)\}", text)
        index = {name: sorted(set(re.findall(r"'([A-G]s?\d)\.\[mp3\|ogg\]'", block)))
                 for name, block in blocks if re.fullmatch('[a-z0-9][a-z0-9-]{0,79}', name)}
        index = {name: roots for name, roots in index.items() if roots}
    else:
        names = json.loads(_read(source, 'names.json', 128_000))
        if not isinstance(names, list):
            raise ValueError('Invalid bank metadata')
        index = {name: None for name in names
                 if isinstance(name, str) and re.fullmatch('[a-z0-9][a-z0-9_]{0,79}', name)}
    if not index:
        raise ValueError('No instruments in metadata')
    return index


def _terms(text):
    # Normalize naming differences across libraries without prescribing a patch.
    text = re.sub(r'\b(?:double|upright)[ -]bass\b', 'contrabass', text.lower())
    aliases = {'fingered': 'finger', 'fingerstyle': 'finger', 'picked': 'pick',
               'pizz': 'pizzicato', 'saxophone': 'sax', 'guitars': 'guitar',
               'strings': 'string', 'synthesizer': 'synth', 'distorted': 'distortion',
               'overdrive': 'overdriven', 'keys': 'piano'}
    return {aliases.get(w, w) for w in re.findall('[a-z]+|[0-9]+', text)}


def search(query, *, limit=6) -> list[Hit]:
    """Rank live instrument names locally. Report partial outages separately from no matches."""
    if (not isinstance(query, str) or not (terms := _terms(query))
            or type(limit) is not int or not 1 <= limit <= 64):
        raise ValueError('Use English instrument terms and a limit of 1..64')
    box = active()
    with (box.operation('bank.search') if box else nullcontext({})) as log:
        ranked, failures = [], {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {s: pool.submit(_index, s) for s in _LICENSE}
            for source, job in jobs.items():
                try:
                    index = job.result()
                except _FAILURES as exc:
                    failures[source] = type(exc).__name__
                    continue
                for slug in index:
                    hit = lookup(source + ':' + slug)
                    words = _terms(hit.title)
                    matches = words & terms
                    if matches:
                        ranked.append((len(matches), len(words - terms), hit.title, hit))
        log['failures'] = failures
        if len(failures) == len(jobs):
            raise OSError(f'No bank metadata available: {failures}')
        if failures:
            warnings.warn(f'Partial bank search: {failures}', stacklevel=2)
        # Drop weak adjective-only matches if more specific instruments exist.
        ranked.sort(key=lambda x: (-x[0], x[1], x[2]))
        hits = [x[-1] for x in ranked if 2*x[0] > ranked[0][0]][:limit]
        log['count'] = len(hits)
        return hits


def _roots(hit, box):
    if hit.source != 'Tonejs':
        # MIDI.js pre-renders the same 88-key layout (A0 to C8), spelling accidentals flat.
        names = 'C Db D Eb E F Gb G Ab A Bb B'.split()
        return {n: names[n % 12] + str(n // 12 - 1) for n in range(21, 109)}
    slug = hit.id.split(':')[1]
    # Remember only the selected instrument's sparse map in this project's private cache.
    cache = box.store / f'bank-Tonejs-{slug}.json'
    if cache.is_file():
        names = json.loads(cache.read_text())
    else:
        names = _index('Tonejs').get(slug)
        if not names:
            raise ValueError('Unknown Tonejs instrument')
        with NamedTemporaryFile(dir=box.store, mode='w', delete=False) as tmp:
            json.dump(names, tmp)
        Path(tmp.name).replace(cache)
    if not isinstance(names, list) or not names or not all(
            isinstance(n, str) and re.fullmatch('[A-G]s?[0-8]', n) for n in names):
        raise ValueError('Invalid instrument note map')
    return {12*(int(n[-1])+1) + 'C D EF G A B'.index(n[0]) + ('s' in n): n for n in names}


def _spread(notes, count):
    if len(notes) <= count:
        return notes
    return [notes[round(i*(len(notes)-1)/(count-1))] for i in range(count)]


def _pin(box, hit, root, note):
    slug = hit.id.split(':')[1]
    label = f'.soundbox/banks/{hit.source}/{slug}/{note}.mp3'
    history = box.history(box.root / label)
    if history:
        try:
            return box.path(history[-1]), True
        except (FileNotFoundError, KeyError):
            pass
    if hit.source == 'Tonejs':
        path = f'samples/{slug}/{note}.mp3'
        origin = f'N. P. Brosowsky, https://github.com/{_TONE}/blob/master/sample-source-info.txt'
    else:
        path = f'{slug}-mp3/{note}.mp3'
        origin = f'{hit.source} rendered by gleitz, https://github.com/{_GM}/blob/gh-pages/README.md'
    data = _read(hit.source, path, 2_000_000)
    # Never register a provider error page, empty key or fabricated pitch as playable.
    with sf.SoundFile(BytesIO(data)) as audio:
        if not (audio.format in ('MP3', 'MPEG') and 0 < audio.frames <= 30*audio.samplerate
                and audio.channels in (1, 2)
                and audio.samplerate <= 192000 and abs(audio.read(dtype='float32')).max() > 1e-6):
            raise ValueError('Silent or invalid instrument recording')
    license_url = f'https://creativecommons.org/licenses/{_LICENSE[hit.source][1]}/'
    credit = dict(id=f'{hit.id}:{root}', title=f'{hit.title} {note}', kind='original',
                  key=root, page=hit.url, license=hit.license, license_url=license_url,
                  attribution=f'{hit.title} {note}, {origin}, {hit.url}, {hit.license} {license_url}')
    with NamedTemporaryFile(dir=box.clips, suffix='.mp3') as tmp:
        tmp.write(data)
        tmp.flush()
        return box.add(tmp.name, name=label, action='bank', credit=credit), False


def fetch(hit, box, *, keys=None) -> dict[int, Path]:
    """Pin nearest recorded roots, eight by default. Dense requests span at most 16 roots."""
    if isinstance(hit, str):
        hit = lookup(hit)
    if not isinstance(hit, Hit) or hit != lookup(hit.id):
        raise ValueError('Expected an unmodified banksearch.Hit or its ID')
    if keys is not None:
        requested = set()
        for n in keys:
            if isinstance(n, bool) or not isinstance(n, Integral) or not 0 <= n <= 127:
                raise ValueError('Expected MIDI keys 0..127')
            requested.add(int(n))
        if not requested:
            raise ValueError('Supply MIDI keys or omit keys for a sparse bank')
    with box.operation('bank.fetch', bank=hit.id) as log:
        roots = _roots(hit, box)
        ordered = sorted(roots)
        if keys is None:
            chosen = _spread(ordered, 8)
        else:
            nearest = {min(ordered, key=lambda r: abs(r-n)) for n in requested}
            chosen = _spread(sorted(nearest), _MAX_ROOTS)
        result, failures, cached = {}, {}, 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {n: pool.submit(_pin, box, hit, n, roots[n]) for n in chosen}
            for n, job in jobs.items():
                try:
                    result[n], reused = job.result()
                    cached += reused
                except _FAILURES as exc:
                    failures[n] = type(exc).__name__
        log.update(roots=list(result), cached=cached, failures=failures)
        if not result:
            raise OSError(f'No playable roots for {hit.id}: {failures}')
        if failures:
            warnings.warn(f'Missing roots for {hit.id}: {failures}', stacklevel=2)
        return result
