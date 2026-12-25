"""Search public publisher pages, inspect archives and pin selected sounds in Sound Box."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit

import soundfile as sf

from packzip import PackZip, fetch_page

# These are live entry points, not selected instruments. A producer can browse
# any additional public index, landing page or direct archive without an adapter.
INDEXES = ('https://audizer.com/free-drum-kits/',
           'https://www.musicradar.com/news/tech/free-music-samples-royalty-free-loops-hits-and-multis-to-download-sampleradar')
_NOISE = {'a','and','free','for','kit','kits','pack','packs','sample','samples','download','the','wav'}


def _clean(value):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', value).split())[:220]


def _url(base, path):
    try:
        u = urlsplit(urljoin(base, path))
        if u.scheme == 'https' and u.hostname and u.username is None and not u.query:
            return u._replace(fragment='').geturl()
    except ValueError:
        pass


@dataclass(frozen=True)
class Page:
    title: str
    url: str

    def __str__(self):
        return f'{self.title} | {self.url}'


class _Links(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.links = {}
        self.target = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        # Publisher cards sometimes keep the descriptive text in data attributes.
        if tag == 'li' and fields.get('data-kit') and fields.get('data-tags'):
            if urlsplit(self.base).hostname == 'audizer.com':
                target = _url(self.base, '/free-drum-kits/'+fields['data-kit']+'/')
                if target:
                    self.links[target] = _clean((fields.get('data-name') or '')+' '+fields['data-tags'])
        if tag == 'a':
            self.target = _url(self.base, fields.get('href') or '')
            self.label = []

    def handle_data(self, text):
        if self.target:
            self.label.append(text)

    def handle_endtag(self, tag):
        if tag == 'a' and self.target:
            label = _clean(' '.join(self.label))
            if self.target != self.base:
                self.links.setdefault(self.target, label)
            self.target = None


@lru_cache(maxsize=12)
def _page(address):
    body, base = fetch_page(address, limit=4_000_000)
    p = _Links(base)
    p.feed(body.decode('utf-8', 'replace'))
    p.close()
    return tuple(Page(title, url) for url,title in p.links.items())


def _tokens(text):
    text = re.sub(r'hi[-_ ]?hats?', 'hat', text.casefold())
    words = set(re.findall(r'[^\W_]+', text)) - _NOISE
    return {w[:-1] if w.endswith('s') and not w.endswith('ss') and len(w)>3 else w for w in words}


class Pages(list):
    def __init__(self):
        super().__init__()
        self.errors = {}

    def __str__(self):
        out = [f'[{i}] {row}' for i,row in enumerate(self)]
        if not out:
            out.append('No matching pages. Use direct web search or try other terms.')
        if self.errors:
            out.append(f'Unavailable indexes {self.errors}')
        return '\n'.join(out)


def search(box, terms, indexes=None, limit=8):
    """Match public page metadata locally. The query never leaves the project."""
    if not terms or not all(isinstance(q,str) and q.strip() for q in terms):
        raise ValueError('Supply a sound, gesture or style')
    if not isinstance(limit,int) or limit<1:
        raise ValueError('Expected a positive page size')
    urls = INDEXES if indexes is None else ([indexes] if isinstance(indexes,str) else indexes)
    result = Pages()
    with box.operation('pack.search',phrases=len(terms)) as log:
        entries = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(_page, address) for address in dict.fromkeys(urls)]
            for i,job in enumerate(jobs):
                try:
                    for page in job.result():
                        if page.title and not page.url.lower().endswith('.zip'):
                            entries[page.url] = page
                except (OSError,ValueError) as exc:
                    result.errors[i] = type(exc).__name__
        words = set().union(*map(_tokens,terms))
        corpus = {u:_tokens(p.title+' '+urlsplit(u).path.split('/')[-1]) for u,p in entries.items()}
        frequency = Counter(word for row in corpus.values() for word in row)
        def rank(url):
            # Distinctive descriptors carry more information than ubiquitous
            # terms. Resolve ties by the query, never by the publisher's order.
            hits = words & corpus[url]
            score = sum(math.log((1+len(entries))/frequency[w]) for w in sorted(hits))
            return -score,sha256((' '.join(terms)+url).encode()).digest()
        matched = sorted((u for u in entries if corpus[u]&words),key=rank)
        # A publisher with long keyword-rich blurbs otherwise buries every
        # concise title. Surface leads across sites without promoting irrelevant
        # "drum" results over a match for a more specific musical direction.
        subject = words - {'drum','snare','kick','hat','clap','cymbal','tom','percussion'}
        first, rest, hosts = [], [], set()
        for u in matched:
            host = urlsplit(u).hostname
            if host not in hosts and (not subject or corpus[u]&subject):
                first.append(u)
                hosts.add(host)
            else:
                rest.append(u)
        result.extend(entries[u] for u in (first+rest)[:limit])
        log.update(indexes=len(jobs),errors=result.errors,pages=len(entries),
                   matches=len(matched),shown=[p.url for p in result])
    return result


def archives(box, page):
    page = page.url if isinstance(page,Page) else page
    with box.operation('pack.links') as log:
        urls = [p.url for p in _page(page) if urlsplit(p.url).path.lower().endswith('.zip')]
        log.update(host=urlsplit(page).hostname,count=len(urls))
        return urls


class Pack:
    def __init__(self, box, source, *, page=None, license=None, attribution=None):
        self.box = box
        if isinstance(source,Page):
            source = source.url
        remote = isinstance(source,str) and '://' in source
        with box.operation('pack.open') as log:
            if remote and not urlsplit(source).path.lower().endswith('.zip'):
                urls = archives(box,source)
                if not urls:
                    raise ValueError('No direct public ZIP link. Check the publisher page or use a local ZIP.')
                if len(urls)!=1:
                    raise ValueError(f'Choose a ZIP from box.pack_links(page), then box.pack(url, page=page). Found {len(urls)}.')
                page,source = page or source,urls[0]
            self.archive = PackZip(source)
            self.names = self.archive.names
            self.source = self.archive.source
            self.page = page.url if isinstance(page,Page) else page or (self.source if remote else '')
            self.credit = dict(kind='original',page=self.page,license=license or 'unverified',
                               attribution=attribution or '',tags=[self.source])
            log.update(source=self.source,mode=self.archive.mode,members=len(self.names))

    def find(self,*terms,limit=None):
        """Match each fragment against filenames first. Fall back to folder hints."""
        if limit is not None and (type(limit) is not int or limit<1):
            raise ValueError('Use a positive limit or omit it for every match')
        # A folder called Snares may contain claps too. Only use the folder
        # when the dataset names the strikes by number or another convention.
        selected = set()
        fallbacks = 0
        for term in terms:
            term = term.casefold()
            hits = [n for n in self.names if term in Path(n).name.casefold()]
            if not hits:
                hits = [n for n in self.names if term in n.casefold()]
                fallbacks += bool(hits)
            selected.update(hits)
        matches = [n for n in self.names if not terms or n in selected]
        self.box.event('pack.filter',source=self.source,matches=len(matches),
                       folder_fallbacks=fallbacks,returned=len(matches[:limit]))
        return matches[:limit]

    def pick(self, name):
        if isinstance(name,(list,tuple)):
            return {n:self.pick(n) for n in dict.fromkeys(name)}
        if name not in self.names:
            ends = [n for n in self.names if n.casefold().endswith(str(name).casefold())]
            if len(ends) != 1:
                near = ends or self.find(Path(str(name)).stem, limit=6)
                raise ValueError(f'{name} is not one file of this pack. '+(
                    'Choose one: '+', '.join(near[:6]) if near else 'List them with p.find(term) or p.names'))
            name = ends[0]
        with self.box.operation('pack.pick',source=self.source) as log:
            data = self.archive.read(name)
            # Nothing from the archive is extracted into a caller-supplied
            # path. The pinned recording retains the original bytes and credit.
            if Path(name).suffix.lower() != '.m4a':
                info = sf.info(BytesIO(data))
                if info.frames<=0 or info.channels>2 or info.duration>600:
                    raise ValueError('Expected a nonempty mono/stereo recording up to ten minutes')
            identity = sha256((self.source+'\n'+name).encode()).hexdigest()
            credit = dict(self.credit,id='pack:'+identity,title=name)
            with NamedTemporaryFile(suffix=Path(name).suffix.lower(),dir=self.box.store) as f:
                f.write(data)
                f.flush()
                path = self.box.add(f.name,name='pack/'+identity[:12]+'/'+Path(name).name,credit=credit)
            log.update(member=name,id=path.stem)
            from soundbox import active
            if active() is not None and active().root==self.box.root:
                from incoming import announce
                announce(path,name)
            return path

    def close(self):
        self.archive.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()
