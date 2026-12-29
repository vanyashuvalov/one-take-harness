"""Discover public written production lessons. No streams, scripts, accounts or user queries."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from gzip import GzipFile
from hashlib import sha256
from io import BytesIO
from zlib import error as ZlibError
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
import json
import re
from time import monotonic
from unicodedata import normalize
from xml.etree import ElementTree

# Only these English article families and the two fixed indexes may be requested.
# Artist names are matched locally, never sent as a query or used to build a URL.
_PUBLISHERS = {
    'ndacompany.de': ('/sitemap.xml', '/guides/', 'NDA Company'),
    'godlikeloops.com': ('/post-sitemap.xml', '/blog/', 'Godlike Sounds Editorial'),
}
_LIMIT = 2_000_000
_TIMEOUT = 14
_SLUG = re.compile(r'how-to-make-(?:an?-)?([a-z0-9]+(?:-[a-z0-9]+)*)-type-beat/?')
_NOISE = re.compile(r'\b(?:buy now|add to cart|shop now|coupon|discount|sign up|subscribe|download|'
                    r'free loops?|loop kits?|our (?:store|catalog|loops?)|lyrics|comments?|frequently asked questions|'
                    r'bundles?|related guides|godlike|NDA company|preset packs?|add to basket|shop|'
                    r'limited offer|promo code|watch one complete workflow)\b', re.I)
_TOPIC = re.compile(r'\b(?:beats?|drums?|hats?|kicks?|snares?|claps?|bpm|melod\w+|808s?|bass|'
                    r'chords?|synth\w*|pluck\w*|filter\w*|distort\w*|mix\w*|arrang\w*)\b', re.I)
_ACTION = re.compile(r'\b(?:add|build|choose|cut|draw|drop|keep|layer|leave|let|make|move|mute|'
                     r'pick|place|play|put|remove|repeat|set|shape|start|try|tune|turn|use|write)\b', re.I)


def _key(value):
    return re.sub('[^a-z0-9]', '', normalize('NFKD', value).casefold())


def _parse_url(url):
    if isinstance(url, str) and len(url) <= 240:
        for host, (_, prefix, _) in _PUBLISHERS.items():
            stem = 'https://' + host + prefix
            match = _SLUG.fullmatch(url[len(stem):]) if url.startswith(stem) else None
            if match:
                return host, match[1]
    raise ValueError('Unrecognized guide URL')


@dataclass(frozen=True)
class Guide:
    url: str
    title: str
    author: str
    sections: tuple[tuple[str, str], ...]

    @property
    def sha256(self):
        return sha256(json.dumps([self.url, self.title, self.author, self.sections],
                                  separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()

    def validate(self):
        host, slug = _parse_url(self.url)
        if (self.author != _PUBLISHERS[host][2] or not isinstance(self.title, str)
                or not 8 <= len(self.title) <= 240 or _key(slug) not in _key(self.title)):
            raise ValueError('Guide identity mismatch')
        if not isinstance(self.sections, tuple) or not 3 <= len(self.sections) <= 12:
            raise ValueError('A written lesson requires 3 to 12 instructional sections')
        seen, bodies, words = set(), set(), []
        for pair in self.sections:
            if not isinstance(pair, tuple) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
                raise ValueError('Invalid section')
            head, body = pair
            if (not 3 <= len(head.strip()) <= 180 or len(body) > 2800 or len(body.split()) < 35
                    or not _TOPIC.search(body) or not re.search(r'[.!?]', body)
                    or _key(head) in seen or _key(body) in bodies):
                raise ValueError('Missing or repeated instructional content')
            seen.add(_key(head))
            bodies.add(_key(body))
            words.extend(re.findall(r"[a-z0-9]+(?:['’-][a-z0-9]+)*", body.casefold()))
        # Headings, promotional copy and repeated metadata are not lesson coverage.
        if len(words) < 200 or len(set(words)) < 55 or len(set(_ACTION.findall(' '.join(words)))) < 3:
            raise ValueError('Insufficient written instruction')


def _get(host, path):
    # Retry one transient network failure. A rejected URL, redirection, non-text body
    # or an invalid tutorial is final. Repeating those requests cannot prove access.
    for attempt in range(2):
        try:
            return _once(host, path)
        except (OSError, HTTPException):
            if attempt:
                raise


def _once(host, path):
    if host not in _PUBLISHERS:
        raise ValueError('Unknown publisher')
    index = path == _PUBLISHERS[host][0]
    if not index:
        _parse_url('https://' + host + path)
    accept = ('application/xml', 'text/xml') if index else ('text/html',)
    deadline = monotonic() + _TIMEOUT
    conn = HTTPSConnection(host, timeout=_TIMEOUT)
    try:
        conn.request('GET', path, headers={'Accept': ', '.join(accept), 'Accept-Encoding': 'gzip'})
        with conn.getresponse() as response:
            # Never follow a redirect, fetch embedded assets, or interpret media as text.
            if response.status in (408, 500, 502, 503, 504):
                raise OSError('Temporary publisher failure')
            if response.status != 200 or response.headers.get_content_type() not in accept:
                raise ValueError('Expected a public text document')
            data = bytearray()
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError('Publisher timed out')
                if conn.sock is not None:
                    conn.sock.settimeout(remaining)
                block = response.read1(65536)
                if not block:
                    break
                if len(data) + len(block) > _LIMIT:
                    raise ValueError('Response exceeded limits')
                data.extend(block)
            # Sitemaps compress well. Apply the same cap to the expanded text.
            encoding = response.headers.get('Content-Encoding', 'identity').lower()
            if encoding == 'gzip':
                try:
                    with GzipFile(fileobj=BytesIO(data)) as src:
                        data = src.read(_LIMIT + 1)
                except (OSError, EOFError, ZlibError) as exc:
                    raise ValueError('Invalid compressed document') from exc
                if len(data) > _LIMIT:
                    raise ValueError('Expanded response exceeded limits')
            elif encoding != 'identity':
                raise ValueError('Unknown response encoding')
            return data.decode('utf-8')
    finally:
        conn.close()


def _index(host, artists):
    xml = _get(host, _PUBLISHERS[host][0])
    if '<!DOCTYPE' in xml or '<!ENTITY' in xml:
        raise ValueError('Unexpected sitemap declaration')
    root = ElementTree.fromstring(xml)
    hits = {}
    for node in root.findall('{*}url/{*}loc'):
        url = (node.text or '').strip()
        try:
            owner, slug = _parse_url(url)
        except ValueError:
            continue
        key = _key(slug)
        if owner == host and key in artists:
            hits.setdefault(key, url)
    return hits


class _Body(HTMLParser):
    """Static text only. Retain explicit steps, skip widgets, playlists and discussion."""
    def __init__(self):
        super().__init__()
        self.hidden = []
        self.title = ''
        self.blocks = []
        self.visible = []
        self.capture = None
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ('img', 'br', 'hr', 'source', 'meta', 'input', 'link', 'wbr', 'track', 'area', 'embed'):
            return
        info = dict(attrs)
        label = (info.get('class') or '') + ' ' + (info.get('id') or '')
        if (tag in ('script', 'style', 'nav', 'footer', 'aside', 'form', 'video', 'audio', 'iframe',
                   'button', 'svg', 'noscript', 'template', 'blockquote', 'pre', 'table')
                or 'hidden' in info or info.get('aria-hidden') == 'true'
                or re.search(r'\b(?:comments?|lyrics?|shop|promo|advert|social|sidebar|related|cta|ads?|faq)\b', label, re.I)):
            self.hidden.append(tag)
        elif self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
        elif tag in ('h1', 'h2', 'p', 'li') and not self.capture:
            self.capture, self.buf = tag, []

    def handle_data(self, data):
        if not self.hidden:
            self.visible.append(data)
            if self.capture:
                self.buf.append(data)

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
        elif tag == self.capture:
            text = ' '.join(''.join(self.buf).split())
            self.capture = None
            if tag == 'h1' and not self.title:
                self.title = text
            elif tag == 'h2':
                # Step numbers are often wrapped in a separate inline element.
                self.blocks.append((re.sub(r'^(\d+)(?=[A-Z])', r'\1 ', text), []))
            elif self.blocks and not _NOISE.search(text) and len(text.split()) >= 8:
                self.blocks[-1][1].append(text)


def _parse(url, html):
    host, _ = _parse_url(url)
    byline = _PUBLISHERS[host][2]
    parser = _Body()
    parser.feed(html)
    parser.close()
    if not re.search(r'\bby ' + re.escape(byline) + r'\b', ' '.join(' '.join(parser.visible).split()), re.I):
        raise ValueError('Missing publisher byline')
    sections = []
    for heading, paragraphs in parser.blocks:
        # These publishers append related posts and product lists after the tutorial.
        if re.match(r'(?:related guides|frequently asked|watch one complete|producer bundle|'
                    r'how (?:do you |to )use the (?:free )?loops|BPM, key and vibe)', heading, re.I):
            break
        if not heading or _NOISE.search(heading):
            continue
        # Include complete paragraphs across the article rather than truncating the final stages.
        kept = []
        for p in dict.fromkeys(paragraphs):
            if sum(map(len, kept)) + len(p) > 1600:
                break
            kept.append(p)
        body = '\n'.join(kept)
        if len(body.split()) >= 35 and _TOPIC.search(body) and _ACTION.search(body):
            sections.append((heading, body))
    guide = Guide(url, parser.title, byline, tuple(sections))
    guide.validate()
    return guide


def _read(url):
    host, _ = _parse_url(url)
    return _parse(url, _get(host, url[len('https://' + host):]))


def discover(artists: tuple[str, ...]) -> tuple[list[Guide], list[str]]:
    keys = list(dict.fromkeys(_key(a) for a in artists if isinstance(a, str) and _key(a)))
    if not keys:
        return [], ['No artist names to match.']
    warnings, found, guides = [], {}, []
    with ThreadPoolExecutor(max_workers=4) as pool:
        indexes = {h: pool.submit(_index, h, keys) for h in _PUBLISHERS}
        for host, task in indexes.items():
            try:
                found[host] = task.result()
            except (OSError, HTTPException, ValueError, ElementTree.ParseError) as exc:
                warnings.append(f'{host}: guide index unavailable ({type(exc).__name__}).')
        candidates = [hits[k] for k in keys for hits in found.values() if k in hits]
        # A long brief must not fan out to hundreds of page requests.
        if len(candidates) > 8:
            warnings.append('Guide discovery limited to eight matching pages.')
        jobs = {u: pool.submit(_read, u) for u in candidates[:8]}
        for url, job in jobs.items():
            try:
                guides.append(job.result())
            except (OSError, HTTPException, ValueError) as exc:
                warnings.append(f'{url}: no verified written lesson ({type(exc).__name__}).')
    if not candidates:
        warnings.append('No exact artist guide matched the publisher indexes.')
    # Prefer a publisher pair covering different artists. Keep alternative matches available.
    first = next(((a, b) for a in guides for b in guides if a.author != b.author and
                  _key(_parse_url(a.url)[1]) != _key(_parse_url(b.url)[1])), ())
    return [*first, *(g for g in guides if g not in first)], warnings
