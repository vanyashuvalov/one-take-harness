"""On-demand sample discovery. Only preview() and use() request audio."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from email.utils import parsedate_to_datetime
from functools import lru_cache
from hashlib import sha256, sha1
from http.client import HTTPException
from io import BytesIO
from itertools import zip_longest
import json
import math
import os
from pathlib import Path
import re
import socket
import sys
import time
import warnings
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


MEDIA_LIMIT = 64_000_000
MAX_TRANSFER_SECONDS = 420
FS = 'https://freesound.org/apiv2/'
PULSE = 'https://mcp.studiosphere.space/mcp'
OV = 'https://api.openverse.org/v1/audio/'
AUDIO_HOSTS = {'cdn.freesound.org', 'freesound.org', 'pulse.studiosphere.space',
               'upload.wikimedia.org', 'api.openverse.org'}


class RateLimit(ValueError):
    """Only a scope, a quota type and a wait time may cross the room boundary."""
    def __init__(self, scope, daily, seconds):
        if scope not in ('search','originals'):
            raise ValueError('Unknown quota scope')
        self.scope = scope
        self.daily = bool(daily)
        self.seconds = max(1,math.ceil(seconds))
        kind = 'daily limit' if daily else 'cooldown'
        super().__init__(f'HTTP 429 {kind} on {scope}, recheck in {self.seconds}s or switch source')

    @classmethod
    def from_http(cls, error, scope):
        header = (error.headers or {}).get('Retry-After')
        try:
            body = error.read(4096).lower()
        except (OSError, HTTPException, ValueError):
            body = b''
        finally:
            error.close()
        daily = bool(re.search(rb'\b\d+\s*/\s*day\b|\bdaily\b|\bper day\b',body))
        # The original endpoint sometimes reports a daily cap with no reset.
        # Throttle further checks locally without promising a reset time.
        delay = 3600 if daily else 61
        if header:
            try:
                delay = (int(header) if header.isdecimal()
                         else parsedate_to_datetime(header).timestamp()-time.time())
            except (TypeError,ValueError,OverflowError,OSError):
                pass
        return cls(scope,daily,delay)


def provider_reason(exc):
    """Return safe feedback for the room, including already-sanitized search results."""
    if isinstance(exc,HTTPError):
        return f'HTTP {exc.code}'
    if isinstance(exc,TimeoutError) and 'shared cooldown' in str(exc):
        return 'shared minute budget, switch source'
    if isinstance(exc,TimeoutError):
        return 'timed out'
    if isinstance(exc,OverflowError):
        return 'size limit exceeded'
    message = str(exc)
    if re.fullmatch(r'HTTP 429 (?:daily limit|cooldown) on (?:search|originals), recheck in \d{1,12}s or switch source',message):
        return message
    match = re.search(r'\bHTTP(?: Error)? ([45][0-9]{2})\b',message)
    if match:
        return 'HTTP '+match[1]
    if message in ('timed out','size limit exceeded','credentials unavailable',
                   'shared minute budget, switch source'):
        return message
    if message in ('Set FREESOUND_API_KEY for direct search','Freesound OAuth2 is not connected',
                   'Freesound original requires OAuth2 FREESOUND_ACCESS_TOKEN'):
        return 'credentials unavailable'
    return 'unavailable'


def _openverse_request(send):
    # Room-local HOME persists across scripts. Serialize the first probe so
    # simultaneous Commons and Openverse lookups share a refused request.
    import fcntl
    root = Path.home()/'.cache'/'OneTakeHarness'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (root/'openverse.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        path = root/'openverse.json'
        if path.exists():
            state = json.loads(path.read_text())
            remaining = state['until']-time.time()
            if remaining>0:
                raise RateLimit('search',state['daily'],remaining)
        try:
            return send()
        except HTTPError as error:
            if error.code!=429:
                raise
            pause = RateLimit.from_http(error,'search')
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(until=time.time()+pause.seconds,daily=pause.daily)))
            tmp.replace(path)
            raise pause from None


@dataclass(frozen=True)
class Sample:
    id: str                 # Stable origin ID across search engines
    title: str
    page: str
    license: str
    license_url: str
    attribution: str
    preview_url: str
    original_url: str = ''
    seconds: float = None
    bpm: float = None
    key: str = None
    tags: tuple = ()

    @property
    def origin(self):
        # An aggregator is not a second source for the same upstream audio.
        host = urlsplit(self.original_url or self.preview_url).hostname or ''
        if host=='freesound.org' or host.endswith('.freesound.org') or self.id.startswith('freesound:'):
            return 'freesound.org'
        return host


class Results(list):
    """Keep partial results usable while exposing unavailable providers."""
    def __init__(self):
        super().__init__()
        self.errors = {}
        self.counts = {}

    def __str__(self):
        rows = [f'{i} {x.id} {x.title} {x.license} ' +
                ' '.join(str(v) for v in (x.seconds, x.bpm, x.key, *x.tags[:5]) if v is not None)
                for i, x in enumerate(self)]
        return '\n'.join([f'{self.counts} errors={self.errors}', *rows])


def _safe(url):
    u = urlsplit(url)
    if u.scheme != 'https' or u.hostname not in AUDIO_HOSTS or u.username or u.port not in (None,443):
        raise ValueError('Unverified media host. Review the source page manually.')
    return url


class _Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Provider credentials and MCP session IDs must never travel to a CDN.
        return super().redirect_request(req, fp, code, msg, headers, _safe(newurl))


def _read(url, headers=None, data=None, limit=2_000_000):
    if url.startswith(FS) and Path(__file__).with_name('freesound_host.py').is_file():
        import freesound_host
        return freesound_host.request(lambda: _http(url,headers,data,limit),limit==MEDIA_LIMIT)
    if url.startswith(OV+'?'):
        return _openverse_request(lambda: _http(url,headers,data,limit))
    return _http(url,headers,data,limit)


def _http(url,headers,data,limit):
    req = Request(url, data, {'User-Agent':'OneTakeHarness/1.0'})
    for k,v in (headers or {}).items():
        req.add_unredirected_header(k, v)
    with build_opener(_Redirect).open(req, timeout=12) as r:
        # Keep the socket idle timeout. A moving transfer earns more time per
        # byte, capped so a trickle cannot occupy a worker indefinitely.
        if limit==MEDIA_LIMIT:
            started = time.monotonic()
            body = bytearray()
            while len(body)<=limit:
                chunk = r.read1(min(128*1024,limit+1-len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if time.monotonic()-started > min(MAX_TRANSFER_SECONDS, 110+len(body)/24_000):
                    raise TimeoutError('Media transfer deadline exceeded')
            body = bytes(body)
        else:
            body = r.read(limit+1)
        if len(body)>limit:
            raise ValueError('Provider response exceeds size limit')
        return body, r.headers


def _query(url, params, headers=None):
    return json.loads(_read(url+'?'+urlencode(params), headers)[0])


def _local_key(original=False):
    # The host module is deliberately absent from isolated kits.
    if sys.platform != 'darwin' or not Path(__file__).with_name('freesound_host.py').is_file():
        return None
    import pwd
    if Path.home() != Path(pwd.getpwuid(os.getuid()).pw_dir):
        return None
    import freesound_host
    return freesound_host.access() if original else freesound_host.read_item('FREESOUND_API_KEY')


def _room_request(**message):
    # A private Unix socket exists only for the lifetime of this author run.
    path = Path.home()/'.onetake-samples.sock'
    if not path.is_socket():
        return None
    with socket.socket(socket.AF_UNIX) as conn:
        # The host sends the length only after fetching the whole original.
        # Allow slow transfers while retaining a separate short lookup timeout.
        original = message.get('op')=='original'
        conn.settimeout(MAX_TRANSFER_SECONDS+90 if original else 45)
        conn.connect(str(path))
        conn.sendall(json.dumps(message).encode()+b'\n')
        with conn.makefile('rb') as f:
            label = 'Freesound '+str(message.get('uid','search'))
            try:
                size = int(f.readline(16))
            except TimeoutError as exc:
                raise TimeoutError(label+' room wait expired') from exc
            if size == -429:
                # Older hosts send only the numeric status and close.
                status = f.readline(64)
                match = re.fullmatch(rb'(search|originals) ([01]) ([0-9]{1,12})\n',status)
                if match:
                    raise RateLimit(match[1].decode(),int(match[2]),int(match[3]))
            if -599<=size<=-400:
                raise ValueError(f'{label} HTTP {-size}')
            if size == -2:
                raise ValueError('size limit exceeded')
            if size == -3:
                raise ValueError('shared minute budget, switch source')
            if size == -1:
                raise TimeoutError(label+' provider timed out')
            if not 0 < size <= MEDIA_LIMIT:
                raise ValueError(label+' room request rejected or unavailable')
            data = f.read(size)
            if len(data)!=size:
                raise ValueError('Incomplete Freesound response')
            return data


def _original_status():
    # Search metadata can still be useful while new originals are paused.
    # Cached originals remain usable. Older brokers do not support this query.
    try:
        if _room_request(op='original_status') is None and Path(__file__).with_name('freesound_host.py').is_file():
            import freesound_host
            return freesound_host.paused('originals')
    except RateLimit as limit:
        return limit
    except (ValueError,OSError):
        pass


def _auth(original=False):
    oauth = os.getenv('FREESOUND_ACCESS_TOKEN') or (original and _local_key(True))
    if oauth:
        return {'Authorization':'Bearer '+oauth}
    if original:
        raise ValueError('Freesound original requires OAuth2 FREESOUND_ACCESS_TOKEN')
    key = os.getenv('FREESOUND_API_KEY') or _local_key()
    if not key:
        raise ValueError('Set FREESOUND_API_KEY for direct search')
    return {'Authorization':'Token '+key}


def _openverse(q, n, page, by, commons=False, **_):
    params = dict(q=q, license='cc0,by' if by else 'cc0', page_size=n, page=page)
    if commons:
        params['source']='wikimedia_audio'
    data = _query(OV,params)
    for x in data['results']:
        if x.get('category')=='pronunciation' or (commons and x['source']!='wikimedia_audio'):
            continue
        link = x['foreign_landing_url']
        match = re.search(r'/(?:sounds|s)/(\d+)',link) if x['source']=='freesound' else None
        uid = 'freesound:'+match[1] if match else 'openverse:'+x['id']
        # Freesound's Openverse URL is a transcoded preview, even for a WAV title.
        original = FS+'sounds/'+match[1]+'/download/' if match else (
            x['url'] if x['source'] in ('wikimedia_audio','wikimedia') else '')
        license_url = re.sub(r'/deed[.][a-zA-Z_-]+/?$', '/', x.get('license_url') or '')
        yield Sample(uid,x['title'],link,x['license'],license_url,x['attribution'],
                     x['url'],original,(x.get('duration') or 0)/1000 or None,
                     tags=tuple(t['name'] for t in x.get('tags') or []))


def _freesound(q, n, page, by, similar_to=None, **_):
    room = _room_request(op='search',q=q,n=n,page=page,by=by,similar_to=similar_to)
    if room is not None:
        for record in json.loads(room):
            record['tags'] = tuple(record['tags'])
            yield Sample(**record)
        return
    license_filter = 'license:("Creative Commons 0" OR "Attribution")' if by else 'license:"Creative Commons 0"'
    params = dict(query=q, page_size=n, page=page, group_by_pack=1, filter=license_filter,
                  fields='id,name,url,license,username,previews,duration,tags')
    if similar_to:
        params['similar_to'] = similar_to
    for x in _query(FS+'search/',params,_auth())['results']:
        uid = str(x['id'])
        lic = x['license']
        yield Sample('freesound:'+uid,x['name'],x['url'],'cc0' if '/zero/' in lic else 'by',
                     lic, f"{x['name']} by {x['username']} {x['url']} {lic}",
                     x['previews']['preview-hq-mp3'],FS+'sounds/'+uid+'/download/',
                     x['duration'],tags=tuple(x['tags']))


def _pulse_call(tool, args):
    # Only the two free catalog operations are part of this adapter.
    if tool not in ('search_open_loops','get_open_loop'):
        raise ValueError('Unsupported loop operation')
    h = {'Content-Type':'application/json','Accept':'application/json, text/event-stream'}

    def send(method, params, seq=None):
        msg = dict(jsonrpc='2.0',method=method,params=params)
        if seq:
            msg['id'] = seq
        body, meta = _read(PULSE,h,json.dumps(msg).encode())
        if meta.get('Mcp-Session-Id'):
            h['Mcp-Session-Id'] = meta['Mcp-Session-Id']
        if seq:
            text = body.decode()
            lines = [s[5:].strip() for s in text.splitlines() if s.startswith('data:')]
            for line in lines or [text]:
                item = json.loads(line)
                if item.get('id')==seq and 'result' in item:
                    return item['result']
            raise ValueError('Pulse request failed')
    init = send('initialize',dict(protocolVersion='2025-06-18', capabilities={},
                                   clientInfo=dict(name='OneTakeHarness',version='1')),1)
    h['MCP-Protocol-Version'] = init['protocolVersion']
    send('notifications/initialized',{})
    result = send('tools/call',dict(name=tool,arguments=args),2)
    if result.get('isError'):
        raise ValueError('Pulse rejected the query')
    return result['structuredContent']


def _loop(x):
    return Sample('pulse:'+x['pol_id'],x['title'],x['page_url'],x['license'],x['license_url'],
                  x['attribution'],x['preview_url'],x['download_url'],x['duration_seconds'],
                  x.get('bpm'),x.get('key'),tuple(x['tags']))


def _pulse(q, n, page, by, bpm=None, key=None, role=None, **_):
    args = dict(q=q,limit=n,offset=(page-1)*n)
    if not by:
        args['license'] = 'CC0-1.0'
    args.update({k:v for k,v in dict(project_bpm=bpm,key=key,role=role).items() if v is not None})
    return map(_loop,_pulse_call('search_open_loops',args)['items'])


CC0 = 'https://creativecommons.org/publicdomain/zero/1.0/'
BY3 = 'https://creativecommons.org/licenses/by/3.0/'

# Metadata is fetched on demand from reviewed upstream revisions. No audio
# index ships with the room. A pack never authorizes other paths in a fork.
PACKS = {
    'octal': ('octalmusic/octal-samples','22d222ce36e290ba3792c776811aa9c69dcc8776','Octal',CC0),
    'fashion': ('sfzinstruments/karoryfer.fashionbass','0703973b300a6bacb837602be9b588ab64732a72','Karoryfer Samples',CC0),
    'growly': ('sfzinstruments/karoryfer.growlybass','4f483268fc66b5a6d5781d421c0d11b8d08d3fc6','Karoryfer Samples',CC0),
    'salamander': ('sfzinstruments/SalamanderGrandPiano','3382bf9496bba2486f5ab0de55a264d1dfc38404','Alexander Holm',BY3),
}


_KIT_PARTS = set('kick hat snare shaker clap cymbal tom crash ride riser noise'.split())


@lru_cache(maxsize=16)
def _tree(repo,rev):
    return _query(f'https://api.github.com/repos/{repo}/git/trees/{rev}',{'recursive':1})['tree']


def _packs(q,n,page,by,**_):
    seed = ' '.join(q.lower().split())+'\0'
    words = set(re.findall(r'[a-z0-9#]+',q.lower().replace('hi-hat','hat').replace('hihat','hat')))
    pitches = {w for w in words if re.fullmatch('[a-g][#b]?[0-9]',w)}
    # Producers search for kicks and hats as often as for one kick.
    words |= {w[:-1] for w in words if w.endswith('s') and w[:-1] in _KIT_PARTS}
    drums = words & _KIT_PARTS
    names = []
    if drums:
        names.append('octal')
    if 'bass' in words and not words & {'drum','reese','synth','sub','808'}:
        names.extend(['fashion','growly'])
    if by and words & {'piano','grand','salamander'} and not words & {'electric','rhodes'}:
        names.append('salamander')
    batches = []
    for name in names:
        repo,rev,author,lic = PACKS[name]
        rows = []
        for entry in _tree(repo,rev):
            path = entry['path']
            if entry['type']!='blob' or not path.lower().endswith(('.wav','.flac')):
                continue
            terms = set(re.findall(r'[a-z#]+[0-9]?',path.lower()))
            if name=='octal':
                if not path.startswith('samples/') or not drums & {w.rstrip('s') if w!='crash' else w for w in terms}:
                    continue
                if words & {'open','closed'} and not words & terms & {'open','closed'}:
                    continue
            elif name=='salamander':
                if not re.search(r'/[A-G]#?\dv\d+\.flac$',path):
                    continue
            elif path.split('/')[0] not in ('notes','sustain','staccato'):
                continue
            if pitches and not pitches & terms:
                continue
            score = len(terms & words)
            if name=='growly' and path.startswith('sustain/') and 'staccato' not in words:
                score+=0.5
            if name=='salamander' and re.search(r'v[6789]\.flac$',path):
                score+=0.5
            # Vary only ties between equally relevant pack members. Preserve
            # the same ordering across pages and repeated normalized queries.
            tie = sha256((seed+entry['sha']).encode()).digest()
            rows.append((-score,tie,path,entry['sha']))
        batch=[]
        for _,_,path,blob in sorted(rows)[(page-1)*n:page*n]:
            ref = repo+'/'+rev+'/'+quote(path)
            url = 'https://raw.githubusercontent.com/'+ref
            link = f'https://github.com/{repo}/blob/{rev}/'+quote(path)
            # This pinned release's LICENSES.md distinguishes the two processed
            # cymbals from the kit's synthesized one-shots.
            tags = ()
            if name == 'octal':
                origin = 'processed Uzu cymbal' if path.startswith('samples/cymbals/') else 'synthesized'
                tags = ('house-core', origin)
            batch.append(Sample(name+':'+blob, name+' '+path,link,'cc0' if lic==CC0 else 'by',
                                lic,f'{author} — {path} {link} {lic}',url,url,tags=tags))
        batches.append(batch)
    for row in zip_longest(*batches):
        yield from filter(None,row)


def _commons(q,n,page,by,**kwargs):
    yield from _openverse(q,n,page,by,commons=True)


PROVIDERS = dict(openverse=_openverse, freesound=_freesound, pulse=_pulse,
                 packs=_packs,commons=_commons)



def _allowed(x, by):
    # Double-check the canonical license URL even when the remote filter succeeds.
    u = urlsplit(x.license_url or '')
    return u.hostname in ('creativecommons.org','www.creativecommons.org') and (
        u.path.rstrip('/')=='/publicdomain/zero/1.0' or
        bool(by and re.fullmatch(r'/licenses/by/[1-4]\.\d/?',u.path) and x.attribution))


def search(query, *, sources=None, limit=12, page=1, allow_by=False, bpm=None,
           key=None, role=None, similar_to=None, max_seconds=None):
    """One page per source, interleaved by provider rank. Musical filters target Pulse."""
    if max_seconds is not None and max_seconds<=0:
        raise ValueError("max_seconds must be positive")
    if not 1<=limit<=50 or page<1 or (not query.strip() and not similar_to):
        raise ValueError('Supply a query, limit 1..50 and page >= 1')
    names = list(PROVIDERS) if sources is None else ([sources] if isinstance(sources,str) else list(sources))
    if not names or set(names)-PROVIDERS.keys():
        raise ValueError(f'Choose from {list(PROVIDERS)}')
    if similar_to and names!=['freesound']:
        raise ValueError('Use similar() for Freesound similarity')
    out = Results()
    def fetch(name):
        from soundbox import active
        from contextlib import nullcontext
        box = active()
        with (box.operation('search', provider=name) if box else nullcontext({})) as log:
            try:
                found = [x for x in PROVIDERS[name](query,limit,page,allow_by,bpm=bpm,key=key,
                         role=role,similar_to=similar_to) if _allowed(x,allow_by) and
                         (max_seconds is None or x.seconds is not None and x.seconds<=max_seconds)]
            except (OSError, HTTPException, ValueError) as exc:
                log['reason'] = provider_reason(exc)
                raise
            log['count'] = len(found)
            return found
    batches = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {name:pool.submit(fetch,name) for name in dict.fromkeys(names)}
        for name,job in jobs.items():
            try:
                batch = job.result()
                out.counts[name] = len(batch)
                batches.append(batch)
            except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
                out.errors[name] = provider_reason(exc)
    if 'freesound' in out.counts and (paused := _original_status()):
        out.errors['freesound.originals'] = provider_reason(paused)
    # Rank across origins, not search engines. Two indexes for one host
    # should not double its weight in the first page.
    origins = {}
    for row in zip_longest(*batches):
        for hit in row:
            if hit:
                origins.setdefault(hit.origin,[]).append(hit)
    seen = set()
    for row in zip_longest(*origins.values()):
        for x in row:
            if x and x.id not in seen and x.preview_url not in seen:
                seen.update((x.id,x.preview_url))
                out.append(x)
    return out


def search_parts(queries, **options):
    """Search arbitrary part names together. Keep results available for later selection."""
    if not queries:
        return {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {q:pool.submit(search,q,**options) for q in dict.fromkeys(queries.values())}
        return {part:jobs[q].result() for part,q in queries.items()}


def similar(sample, **options):
    uid = sample.id if isinstance(sample,Sample) else str(sample)
    uid = uid.removeprefix('freesound:')
    if not uid.isdigit():
        raise ValueError('Expected a Freesound ID or result')
    return search('',sources='freesound',similar_to=uid,**options)


def _original(uid, expected):
    # Cache entries are scoped to both ID and license. Revalidate on every miss.
    if not re.fullmatch('[0-9]{1,12}',uid):
        raise ValueError('Invalid Freesound ID')
    if Path(__file__).with_name('freesound_host.py').is_file():
        import freesound_host
        return freesound_host.cached_original(uid,expected,lambda: _download(uid,expected))
    return _download(uid,expected)


def _download(uid,expected):
    base = FS+'sounds/'+uid+'/'
    meta = _query(base,dict(fields='license,filesize'),_auth())
    def canonical(url):
        u = urlsplit(url)
        return (u.hostname,u.path.rstrip('/'))
    if canonical(meta['license'])!=canonical(expected):
        raise ValueError('Freesound license changed')
    if meta['filesize']>MEDIA_LIMIT:
        raise OverflowError('Freesound original exceeds size limit')
    headers = _auth(True)
    start = time.monotonic()
    for attempt in range(2):
        try:
            body = _read(base+'download/',headers,limit=MEDIA_LIMIT)[0]
            if len(body)!=meta['filesize']:
                raise ConnectionError('Incomplete original '+uid)
            return body
        except (TimeoutError, ConnectionError, URLError, HTTPException) as exc:
            # Retry a short transport interruption once. Respect access errors,
            # provider throttling and the room deadline after a slow transfer.
            if isinstance(exc, HTTPError) and exc.code not in (502,503,504):
                raise
            if isinstance(exc,TimeoutError) and 'shared cooldown' in str(exc):
                raise
            if attempt or time.monotonic()-start>20:
                if isinstance(getattr(exc,'reason',exc),TimeoutError):
                    raise TimeoutError('Freesound '+uid+' provider timed out') from exc
                raise
            time.sleep(0.4)


def _save(x, folder, original):
    from soundbox import active
    box = active()
    if not box:
        return _store_sample(x, folder, original)
    with box.operation('download', provider=x.id.split(':')[0], original=original) as log:
        try:
            result = _store_sample(x, folder, original)
        except (OSError, HTTPException, ValueError, OverflowError) as exc:
            log['reason'] = provider_reason(exc)
            raise
        log['id'] = result.stem.rsplit('-', 1)[-1]
        return result


def _store_sample(x, folder, original):
    if not _allowed(x,True):
        raise ValueError('Unverified license')
    if original and x.id.startswith('pulse:'):
        fresh = _loop(_pulse_call('get_open_loop',dict(pol_id=x.id.split(':')[1])))
        if (fresh.id,fresh.license_url,fresh.license)!=(x.id,x.license_url,x.license):
            raise ValueError('Loop identity or license changed. Search again.')
        x = fresh
    url = x.original_url if original else x.preview_url
    pack = x.id.split(':')[0]
    if pack in PACKS:
        repo,rev,_,license_url = PACKS[pack]
        if (not url.startswith(f'https://raw.githubusercontent.com/{repo}/{rev}/')
                or '..' in url or x.license_url!=license_url):
            raise ValueError('Unverified pack version')
    else:
        _safe(url)
    import soundfile as sf
    data = None
    if original and x.id.startswith('freesound:'):
        uid = x.id.split(':')[1]
        if not uid.isdigit() or url != FS+'sounds/'+uid+'/download/':
            raise ValueError('Invalid Freesound download endpoint')
        data = _room_request(op='original',uid=uid,license_url=x.license_url)
        if data is None:
            data = _original(uid,x.license_url)
    else:
        data,_ = _read(url,limit=MEDIA_LIMIT)
    if pack in PACKS and sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()!=x.id.split(':')[1]:
        raise ValueError('Pack bytes do not match upstream blob')
    info = sf.info(BytesIO(data))
    if info.frames<=0 or info.channels>2 or info.duration>600:
        raise ValueError('Expected a nonempty mono/stereo sample of at most ten minutes')
    digest = sha256(data).hexdigest()
    kind = 'original' if original else 'preview'
    stem = re.sub('[^a-zA-Z0-9_-]','_',x.id)+'-'+kind+'-'+digest[:12]
    ext = {'MPEG':'mp3','AIFF':'aif'}.get(info.format,info.format.lower())
    path = Path(folder)/(stem+'.'+ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = dict(**asdict(x),kind=kind,sha256=digest,format=info.format,samplerate=info.samplerate)
    path.write_bytes(data)
    from incoming import announce
    record['scope'] = announce(path, f'{kind} {x.id} {x.title[:64]}', credit=record)
    path.with_suffix('.json').write_text(json.dumps(record,indent=2)+'\n')
    return path


def preview(selected, folder='.samples'):
    """Return Session.compare sources. Only explicitly selected previews are fetched."""
    import soundfile as sf
    if isinstance(selected,Sample):
        selected = [selected]
    # Keep downloads explicit and bounded. Repeated IDs need only one request.
    hits = {x.id.replace(':','_'):x for x in selected}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {label:pool.submit(_save,x,folder,False) for label,x in hits.items()}
        paths = {}
        for label,job in jobs.items():
            try:
                paths[label] = job.result()
            except (OSError, HTTPException, ValueError, sf.SoundFileError) as exc:
                if len(hits)==1:
                    raise
                warnings.warn(f'Skipping {label}: {provider_reason(exc)}', stacklevel=2)
        if not paths:
            raise ValueError('No playable previews')
        return paths


def use(sample, folder='.samples'):
    """Download one source file without converting or substituting a preview."""
    if not sample.original_url:
        raise ValueError('Original unavailable via adapter. Review '+sample.page)
    return _save(sample,folder,True)


@dataclass(frozen=True)
class Selection:
    sample: Sample
    path: Path
    basis: str
    failures: tuple = ()


def _profile(path):
    """Compare onset, decay and spectral balance locally, independent of gain."""
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        x = f.read(4*rate,always_2d=True,dtype='float32')
    if not len(x) or not np.isfinite(x).all() or not np.max(abs(x)):
        raise ValueError('Empty reference')
    x = x[np.argmax(abs(x).max(axis=1)>.03*np.max(abs(x))):]
    energy = np.sum(x*x,axis=1).cumsum()
    times = np.searchsorted(energy,energy[-1]*np.array([.1,.5,.95]))/rate
    size = 2048
    x = np.pad(x,((0,(-len(x))%size),(0,0))).reshape(-1,size,x.shape[1])
    power = (abs(np.fft.rfft(x,axis=1))**2).sum(axis=(0,2))
    bands = np.histogram(np.fft.rfftfreq(size,1/rate),
                         [0,90,200,500,1000,2200,4500,8500,24000],weights=power)[0]
    return np.r_[np.sqrt(bands/max(float(bands.sum()),1e-15)),.15*np.log1p(times*100)]


def resolve(chosen, candidates=(), *, query=None, reference=None, folder='.samples',
            allow_by=False, limit=4):
    """Use the exact original or return a clearly labelled independent alternative."""
    import numpy as np
    import soundfile as sf
    if not 1<=limit<=6 or not _allowed(chosen,allow_by):
        raise ValueError('Check shortlist size (1..6) and attribution permission')
    errors = []
    recoverable = (OSError, HTTPException, ValueError, OverflowError, sf.SoundFileError)

    def failure(x,exc):
        errors.append(f'{x.id}: {provider_reason(exc)}')

    try:
        return Selection(chosen,use(chosen,folder),'exact')
    except recoverable as exc:
        failure(chosen,exc)
    seen = {chosen.id,chosen.original_url,chosen.preview_url} - {""}
    pool = []

    def add(items):
        for x in items:
            if (not x.original_url or x.origin==chosen.origin or x.id in seen or
                x.original_url in seen or x.preview_url in seen or not _allowed(x,allow_by)):
                continue
            # Do not swap a short hit for a full loop.
            if chosen.seconds and x.seconds and max(chosen.seconds,x.seconds)>max(2,4*min(chosen.seconds,x.seconds)):
                continue
            seen.update((x.id,x.original_url,x.preview_url))
            pool.append(x)

    add(candidates)
    if query and len(pool)<limit:
        providers = {'freesound.org': ['packs','commons','pulse'],
                     'pulse.studiosphere.space':['packs','commons','freesound'],
                     'raw.githubusercontent.com':['freesound','openverse','pulse','commons'],
                     'upload.wikimedia.org':['freesound','packs','pulse']}
        found = search(query,sources=providers.get(chosen.origin),limit=limit,allow_by=allow_by)
        add(found)
        errors.extend(f'{k}: {v}' for k,v in found.errors.items())
    target = None
    if reference is not None:
        try:
            target = _profile(reference)
        except recoverable as exc:
            failure(chosen,exc)

    def score(x):
        if target is None:
            words = lambda y: set(re.findall('[a-z0-9]+',' '.join((y.title,*y.tags)).lower()))
            return -len(words(x)&words(chosen)),x,None
        # Some libraries publish the original directly. Reuse those bytes.
        direct = x.preview_url==x.original_url
        path = use(x,folder) if direct else _save(x,folder,False)
        return float(np.linalg.norm(_profile(path)-target)),x,path if direct else None

    ranked = []
    with ThreadPoolExecutor(max_workers=3) as workers:
        jobs = [(x,workers.submit(score,x)) for x in pool[:limit]]
        for x,job in jobs:
            try:
                ranked.append(job.result())
            except recoverable as exc:
                failure(x,exc)
    for _,x,path in sorted(ranked,key=lambda item:item[0]):
        try:
            return Selection(x,path or use(x,folder),'audio' if target is not None else 'metadata',tuple(errors))
        except recoverable as exc:
            failure(x,exc)
    raise ValueError('No independent original. Try another query or licensed web source. '+' | '.join(errors))
