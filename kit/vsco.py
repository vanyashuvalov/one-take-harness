"""On-demand VSCO 2 CE recorded layers. Read numeric SFZ roots, never run SFZ code."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from gzip import BadGzipFile, GzipFile
from hashlib import sha1
from http.client import HTTPException, IncompleteRead
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from urllib.request import Request, urlopen
import warnings
from zlib import error as ZlibError

import soundfile as sf

from instruments import remember
from multisample import Bank
from score import key
from soundbox import active


# The upstream 1.1.0 release contains both the maps and the recordings they reference.
REPO = 'sgossner/VSCO-2-CE'
REV = '28092772094b2d9f1148d84cea97f4545b8c687d'
TREE_URL = f'https://api.github.com/repos/{REPO}/git/trees/{REV}?recursive=1'
PAGE = f'https://github.com/{REPO}/blob/{REV}/'
RAW = f'https://raw.githubusercontent.com/{REPO}/{REV}/'
CC0 = 'https://creativecommons.org/publicdomain/zero/1.0/'
ERRORS = (OSError, HTTPException, ValueError, sf.SoundFileError)


@dataclass(frozen=True)
class Hit:
    id: str
    title: str
    source: str
    license: str
    url: str


def _read(url, limit):
    headers = {'User-Agent': 'OneTakeHarness/1.0'}
    if url == TREE_URL:
        headers['Accept-Encoding'] = 'gzip'
    with urlopen(Request(url, headers=headers), timeout=12) as r:
        data = r.read(limit+1)
        if len(data) > limit:
            raise ValueError('Invalid VSCO response size')
        if url == TREE_URL:
            # A bounded HTTP read can silently return less than Content-Length.
            expected = int(r.headers.get('Content-Length', 0))
            if not data or len(data) < expected:
                raise IncompleteRead(data, max(0, expected-len(data)))
            if r.headers.get('Content-Encoding', '').lower() == 'gzip':
                # Apply the same cap to expanded metadata. Read through the CRC trailer.
                try:
                    with GzipFile(fileobj=BytesIO(data)) as stream:
                        data = stream.read(limit+1)
                except (EOFError, BadGzipFile, ZlibError) as error:
                    raise IncompleteRead(data) from error
        if not 0 < len(data) <= limit:
            raise ValueError('Invalid VSCO response size')
        return data


def _metadata(name, get, validate):
    # Isolated rooms may start a new process for each operation. Cache fetched metadata
    # only inside that project. Audio goes through Sound Box and its pinned file history.
    box = active()
    if not box:
        return validate(get())
    dest = box.store / ('vsco-' + REV + '-' + name)
    if dest.is_file() and not dest.is_symlink():
        try:
            return validate(dest.read_bytes())
        except FileNotFoundError:
            pass  # Another reader already discarded the bad entry.
        except ValueError:
            dest.unlink(missing_ok=True)
    data = get()
    # A failed download or validation must leave the next process free to retry.
    result = validate(data)
    tmp = NamedTemporaryFile(dir=box.store, delete=False)
    draft = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
        draft.replace(dest)
    finally:
        draft.unlink(missing_ok=True)
    return result


def _parse_tree(data):
    tree = json.loads(data)
    if (not isinstance(tree, dict) or tree.get('sha') != REV
            or tree.get('truncated') is not False or not isinstance(tree.get('tree'), list)):
        raise ValueError('Incomplete VSCO release metadata')
    files = {}
    for row in tree['tree']:
        if not isinstance(row, dict) or 'type' not in row:
            raise ValueError('Invalid VSCO tree entry')
        if row['type'] == 'blob':
            if (not isinstance(row.get('path'), str) or type(row.get('size')) is not int
                    or not isinstance(row.get('sha'), str) or not re.fullmatch('[0-9a-f]{40}', row['sha'])):
                raise ValueError('Invalid VSCO file metadata')
            files[row['path']] = (row['size'], row['sha'])
    if files.get('LICENSE') != (6555, '670154e3538863b2d9891fd5483160fbdfc89164'):
        raise ValueError('Unexpected VSCO license')
    return files


@lru_cache(maxsize=1)
def _tree():
    # A cut-off response without a declared size may only show up while decoding JSON.
    # Retry the shared index once. Keep schema, license and size failures final.
    for attempt in range(2):
        try:
            return _metadata('tree.json', lambda: _read(TREE_URL, 2_000_000), _parse_tree)
        except (IncompleteRead, json.JSONDecodeError, UnicodeDecodeError):
            if attempt:
                raise


def _blob(path):
    size, digest = _tree()[path]
    score = path.endswith('.sfz')
    if not 0 < size <= (64_000 if score else 10_000_000):
        raise ValueError('Invalid VSCO object size')
    def get():
        return _read(RAW + quote(path), size)
    def validate(data):
        if len(data) != size or sha1(f'blob {size}\0'.encode()+data).hexdigest() != digest:
            raise ValueError('VSCO file does not match the pinned release')
        return data
    return _metadata(path, get, validate) if score else validate(get())


@lru_cache(maxsize=80)
def _regions(patch):
    text = _blob(patch+'.sfz').decode('utf8', 'replace').replace('\\', '/')
    prefix = re.search(r'(?m)^\s*default_path=(.+)$', text)
    files = {p.lower():p for p in _tree() if p.lower().endswith('.wav')}
    regions = []
    for part in text.split('<region>')[1:]:
        fields = dict(re.findall(r'(?m)^\s*(\w+)\s*=\s*([^\r\n]+)', part.split('<')[0]))
        if 'sample' not in fields or 'pitch_keycenter' not in fields:
            continue
        path = files.get(((prefix[1].strip() if prefix else '') + fields['sample'].strip()).lower())
        if not path:
            continue
        # VSCO uses different octave conventions even for solo and ensemble strings.
        # The authored pitch_keycenter is the playback root, not the note in the filename.
        root = int(fields['pitch_keycenter'])
        lo, hi = int(fields.get('lovel',0)), int(fields.get('hivel',127))
        if 0 <= root <= 127 and 0 <= lo <= hi <= 127:
            regions.append((root, lo, hi, path))
    if not regions:
        raise ValueError('No mapped recordings in this VSCO instrument')
    return regions


def _title(name):
    words = re.findall('[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|[0-9]+', name.replace('-', ' '))
    terms = {'S':'Solo', 'F':'French', 'Ens':'Ensemble', 'Stac':'Staccato', 'Sus':'Sustain',
             'Vib':'Vibrato', 'VB':'Vibrato', 'NV':'Nonvibrato', 'Pizz':'Pizzicato',
             'Spic':'Spiccato', 'Trem':'Tremolo', 'Exp':'Expressive', 'VS':'Piano'}
    return ' '.join(terms.get(w,w) for w in words)


@lru_cache(maxsize=1)
def _patches():
    # Infer families and instrument names from the live directory structure.
    groups = {}
    for path in _tree():
        if path.count('/') >= 2 and path.lower().endswith('.wav'):
            family, group = path.lower().split('/')[:2]
            for token in re.findall('[a-z]{3,}',group):
                groups.setdefault(token, set()).add(family)
    result = {}
    for name in _tree():
        if not re.fullmatch('[A-Za-z0-9-]+[.]sfz', name) or name.endswith('-KS.sfz') or name=='GM-StylePerc.sfz':
            continue
        patch = name[:-4]
        terms = set(_title(patch).lower().split())
        result[patch] = terms.union(*(groups.get(w, set()) for w in terms))
    return result


def _keys(keys):
    notes = sorted(set(round(key(n)) for n in keys))
    if not notes or notes[0] < 0 or notes[-1] > 127:
        raise ValueError('Supply the MIDI notes played in the phrase')
    return notes


def _select(patch, notes, velocity, take):
    layers = {}
    for root, lo, hi, path in _regions(patch):
        if lo <= velocity <= hi:
            layers.setdefault(root, []).append(path)
    if not layers:
        raise ValueError('No VSCO region at this velocity')
    roots = sorted({min(layers, key=lambda r:(abs(n-r),r)) for n in notes})
    if len(roots) > 12:
        roots = [roots[round(i*(len(roots)-1)/11)] for i in range(12)]
    return {r: sorted(layers[r])[(take-1)%len(layers[r])] for r in roots}


def _hit(patch, velocity, take):
    if patch not in _patches() or not 1 <= velocity <= 127 or not 1 <= take <= 9:
        raise ValueError('Use a VSCO search result')
    return Hit(f'VSCO:{patch}:{velocity}:{take}', f'{_title(patch)} velocity {velocity} take {take}',
               'VSCO', 'CC0', PAGE+patch+'.sfz')


def search(query, *, keys, limit=4):
    """Find relevant articulations and velocity layers without requesting audio."""
    notes = _keys(keys)
    terms = set(re.findall('[a-z]+[0-9]*', query.lower())) if isinstance(query,str) else set()
    if not terms or type(limit) is not int or not 1 <= limit <= 12:
        raise ValueError('Supply public instrument terms and limit 1..12')
    dynamics = {'pp':18, 'soft':28, 'quiet':28, 'mp':50, 'mf':80,
                'loud':112, 'hard':112, 'forte':112, 'ff':120}
    velocity = next((v for w,v in dynamics.items() if w in terms), 64)
    take = 2 if 'rr2' in terms else 1
    aliases = {'stac':'staccato','stab':'staccato','short':'staccato','sus':'sustain',
               'sustained':'sustain','long':'sustain','section':'ensemble','string':'strings',
               'pizz':'pizzicato','plucked':'pizzicato','muted':'mute','vib':'vibrato',
               'violins':'violin','horns':'horn','bass':'contrabass'}
    words = {aliases.get(w,w) for w in terms}
    # Match the instrument before the articulation. An ensemble of strings must not
    # satisfy a brass section request simply because both names contain 'section'.
    qualifiers = set('solo ensemble sustain vibrato staccato pizzicato tremolo spiccato mute '
                     'quiet loud expressive straight harmon nonvibrato'.split())
    instruments = words - qualifiers
    ranked = {p: (len(tags & instruments), len(tags & words)) for p,tags in _patches().items()
              if tags & (instruments or words)}
    if not ranked:
        return []
    best = max(ranked.values())
    # Spread a broad family query over instruments before fetching extra maps of one player.
    seen, patches, extra = set(), [], []
    for name, rank in sorted(ranked.items()):
        if rank == best:
            family = frozenset(_title(name).lower().split()) - qualifiers
            (extra if family in seen else patches).append(name)
            seen.add(family)
    patches = (patches+extra)[:max(4,limit)]
    hits, failures = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {p:pool.submit(_select,p,notes,velocity,take) for p in patches}
        for patch, job in jobs.items():
            try:
                roots = job.result()
            except ERRORS as exc:
                failures.append(type(exc).__name__)
                continue
            distance = sum(min(abs(n-r) for r in roots) for n in notes)
            hits.append((distance,_hit(patch,velocity,take)))
    if failures:
        if not hits:
            raise OSError(f'No usable VSCO maps: {failures}')
        warnings.warn(f'Skipped VSCO maps: {failures}', stacklevel=2)
    return [h for _,h in sorted(hits, key=lambda pair:pair[0])[:limit]]


def _pin(box, hit, root, path):
    label = '.soundbox/vsco/'+REV+'/'+path
    history = box.history(box.root/label)
    if history:
        try:
            return box.path(history[-1])
        except (FileNotFoundError, KeyError):
            pass
    data = _blob(path)
    info = sf.info(BytesIO(data))
    if info.format not in ('WAV','WAVEX') or not info.frames or info.channels not in (1,2):
        raise ValueError('Expected a nonempty mono or stereo recording')
    page = PAGE+quote(path)
    credit = dict(id=hit.id+':'+str(root), title=hit.title, page=page, kind='original',
                  license=hit.license, license_url=CC0, key=root,
                  attribution=f'VSCO 2 CE - Sam Gossner and Simon Dalzell, edited by Elan Hickler. {page} {hit.url} {CC0}')
    with NamedTemporaryFile(dir=box.clips, suffix='.wav') as f:
        f.write(data)
        f.flush()
        return box.add(f.name, name=label, action='bank', credit=credit)


def load(hit, box, *, keys):
    """Pin one velocity layer using the nearest mapped roots for the played phrase."""
    uid = hit if isinstance(hit, str) else hit.id
    m = re.fullmatch(r'VSCO:([A-Za-z0-9-]+):(\d{1,3}):([1-9])',uid)
    if not m:
        raise ValueError('Invalid VSCO instrument ID')
    choice = _hit(m[1],int(m[2]),int(m[3]))
    if not isinstance(hit,str) and hit != choice:
        raise ValueError('VSCO metadata changed')
    with box.operation('vsco.load', provider=choice.id) as log:
        selected = _select(m[1], _keys(keys), int(m[2]),int(m[3]))
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {n:pool.submit(_pin,box,choice,n,p) for n,p in selected.items()}
            bank = Bank(box,{n:job.result() for n,job in jobs.items()},title=choice.title)
        bank.provider_id = choice.id
        bank.follow_score = True
        log.update(ref=remember(box, bank), roots=list(bank.roots), ids=bank.ids)
        return bank
