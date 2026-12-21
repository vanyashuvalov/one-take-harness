"""Inspect a public ZIP directory and read chosen audio in memory. Never extract archive paths."""
from collections import Counter
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
from pathlib import Path
import os
import re
import socket
import stat
from threading import Lock
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as DeflateError


_SUFFIXES = {'.wav', '.wave', '.aif', '.aiff', '.flac', '.mp3', '.ogg', '.opus', '.m4a', '.caf'}
_TAIL = 65535 + 22  # Maximum ZIP comment and end-of-directory record.
_INDEX = 8_000_000
_MEMBER = 64_000_000
_FALLBACK = 32_000_000


def _target(url):
    if not isinstance(url, str) or len(url) > 8192 or re.search(r'[\x00-\x1f\x7f\\]', url):
        raise ValueError('Invalid pack URL')
    u = urlsplit(url)
    if (u.scheme != 'https' or not u.hostname or u.username is not None
            or u.port not in (None, 443) or '%' in u.hostname):
        raise ValueError('Use public HTTPS without credentials on the default port')
    host = u.hostname.encode('idna').decode('ascii')
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise OSError('No pack host address')
    for _, _, _, _, address in addresses:
        ip = ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError('Pack source must resolve to public addresses')
    return u, host, addresses[0][4][0]


def validate_url(url):
    """Return a public provenance link. Never persist a provider's signed query."""
    return _target(url)[0]._replace(query='', fragment='').geturl()


def _get(url, limit, span=None):
    # A negative start requests the ZIP tail. Later reads require the exact
    # absolute interval and the same archive length, even after redirects.
    for _ in range(5):
        u, host, ip = _target(url)
        path = quote(u.path or '/', safe="/%:@!$&'()*+,;=-._~")
        query = quote(u.query, safe="/?:@!$&'()*+,;=%-._~")
        headers = {'User-Agent': 'OneTakeHarness/1.0', 'Accept-Encoding': 'identity'}
        if span:
            first, stop, total = span
            headers['Range'] = f'bytes={first}' if first < 0 else f'bytes={first}-{stop-1}'
        with closing(HTTPSConnection(host, timeout=12)) as conn:
            # Pin the validated public IP for transport while preserving
            # hostname verification, TLS SNI and Host for the original domain.
            conn._create_connection = lambda _, timeout, source: socket.create_connection(
                (ip, 443), timeout, source)
            conn.request('GET', urlunsplit(('', '', path, query, '')), headers=headers)
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader('Location'):
                    url = urljoin(url, response.getheader('Location'))
                    continue
                if span and first < 0 and response.status == 416:
                    # Hosts that reject suffix ranges can still serve small packs.
                    span = None
                    continue
                if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
                    raise ValueError('Expected an unencoded pack response')
                expected = None
                if span and response.status == 206:
                    match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.getheader('Content-Range', ''))
                    if not match:
                        raise ValueError('Missing or malformed Content-Range')
                    begin, end, size = map(int, match.groups())
                    if first < 0:
                        first, stop, total = max(0, size+first), size, size
                    if (begin, end+1, size) != (first, stop, total) or stop <= first:
                        raise ValueError('The archive changed or the server returned a different range')
                    expected = limit = stop-first
                elif response.status != 200 or (span and first >= 0):
                    raise OSError(f'Pack HTTP {response.status}, expected a matching response')
                length = response.getheader('Content-Length')
                if length is not None and int(length) > limit:
                    raise ValueError('Response too large without byte ranges. Use a local ZIP')
                body = bytearray()
                deadline = monotonic()+65
                while len(body) <= limit:
                    chunk = response.read1(min(128*1024, limit+1-len(body)))
                    if not chunk:
                        break
                    body.extend(chunk)
                    if monotonic() > deadline:
                        raise TimeoutError('Pack transfer deadline exceeded')
                if len(body) > limit:
                    raise ValueError('Pack response exceeds size limit')
                if (expected is not None and len(body) != expected) or (
                        length is not None and len(body) != int(length)):
                    raise ValueError('Truncated pack response')
                return bytes(body), url, total if expected is not None else None
    raise ValueError('Too many pack redirects')


def fetch_page(url, limit=2_000_000):
    """Bounded public page fetch under the same redirect policy as the ZIP reader."""
    if not 0 < limit <= _INDEX:
        raise ValueError('Use a positive page size up to 8 MB')
    try:
        data, final, _ = _get(url, limit)
    except HTTPException as exc:
        raise OSError('Invalid pack page response') from exc
    return data, urlsplit(final)._replace(query='', fragment='').geturl()


class _Archive:
    """A seekable window for zipfile. Bound its directory read before parsing entries."""
    def __init__(self, source):
        self.local = None
        self.pos = 0
        self.cap = _INDEX
        if isinstance(source, str) and '://' in source:
            self.data, self.url, size = _get(source, _FALLBACK, (-_TAIL, None, None))
            self.mode = 'range' if size is not None else 'buffer'
            self.size = size or len(self.data)
            self.base = self.size-len(self.data)
            self.source = urlsplit(source)._replace(query='', fragment='').geturl()
        else:
            path = Path(source)
            if path.is_symlink() or not path.is_file():
                raise ValueError('Use a regular local ZIP or a direct public HTTPS link')
            self.source, self.mode = path.name, 'local'
            self.local = path.open('rb')
            self.size = os.fstat(self.local.fileno()).st_size

    def close(self):
        if self.local:
            self.local.close()

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence]+offset
        if pos < 0:
            raise OSError('Negative ZIP offset')
        self.pos = pos
        return self.pos

    def select(self, entry):
        self.cap = _MEMBER
        if self.mode == 'range':
            # Coalesce local header, filename, extra fields and data into
            # a single request for typical WAV and FLAC members.
            start = entry.header_offset
            if not 0 <= start < self.size:
                raise ValueError('Invalid member offset')
            stop = min(self.size, start + entry.compress_size + 4096)
            self._window(start, stop)

    def _window(self, start, stop):
        if self.base <= start and stop <= self.base+len(self.data):
            return
        self.data, _, _ = _get(self.url, stop-start, (start, stop, self.size))
        self.base = start

    def read(self, n=-1):
        start = self.pos
        count = self.size-start if n < 0 else n
        if count > self.cap:
            raise ValueError('ZIP directory or member exceeds size limit')
        stop = min(self.size, start+count)
        if start >= stop:
            return b''
        self.pos = stop
        if self.local:
            self.local.seek(start)
            return self.local.read(stop-start)
        self._window(start, stop)
        return self.data[start-self.base:stop-self.base]


def _audio(info):
    name = info.filename
    # Ignore sidecars, hidden metadata, path tricks and non-regular Unix entries.
    if (name != info.orig_filename or len(name) > 1024 or re.search(r'[:\\\x00-\x1f\x7f]', name)
            or any(not bit or bit.startswith('.') or bit == '__MACOSX' for bit in name.split('/'))
            or Path(name).suffix.lower() not in _SUFFIXES
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
        return False
    # Bound each selected sound independently. A large library by itself is fine.
    return (info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not info.flag_bits & 1
            and 0 < info.file_size <= _MEMBER and 0 < info.compress_size <= _MEMBER
            and info.file_size <= 256*info.compress_size)


class PackZip:
    def __init__(self, source):
        try:
            self._stream = _Archive(source)
            try:
                self._zip = ZipFile(self._stream)
            except Exception:
                self._stream.close()
                raise
        except (BadZipFile, NotImplementedError, HTTPException) as exc:
            raise ValueError('Expected a readable ZIP archive') from exc
        self._lock = Lock()
        self.source, self.mode = self._stream.source, self._stream.mode
        counts = Counter(i.filename for i in self._zip.infolist())
        self.names = tuple(i.filename for i in self._zip.infolist()
                           if counts[i.filename] == 1 and _audio(i))

    def read(self, name):
        # A batch of simultaneous selections shares one seekable range window.
        with self._lock:
            return self._read(name)

    def _read(self, name):
        if name not in self.names or self._zip.fp is None:
            raise ValueError('Choose an available audio member from this open pack')
        item = self._zip.getinfo(name)
        try:
            self._stream.select(item)
            # ZipFile checks the local filename, member overlap and CRC. Reject
            # truncated output even if a malformed header reported a larger file.
            with self._zip.open(item) as member:
                data = member.read(item.file_size+1)
        except (BadZipFile, DeflateError, HTTPException, EOFError, NotImplementedError) as exc:
            raise ValueError('Damaged or unsupported ZIP member') from exc
        if len(data) != item.file_size:
            raise ValueError('Incorrect ZIP member length')
        return data

    def close(self):
        with self._lock:
            self._zip.close()
            self._stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
