"""Resolve original CC0 and public-domain works from Wikimedia Commons."""
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.parse import quote, unquote, urlencode, urlsplit

import license_policy
from . import matching, open_beats
from .library import Source

BASE='https://commons.wikimedia.org/wiki/File:'
HEADERS={'User-Agent':'OneTakeHarness/1.2 (https://github.com/vanyashuvalov/one-take-harness; reference metadata)'}
LIMIT=32*1024*1024
SUFFIXES={'.ogg':{'application/ogg','audio/ogg'},'.flac':{'audio/flac'},'.wav':{'audio/wav','audio/x-wav'},
          '.mp3':{'audio/mpeg'},'.webm':{'video/webm','audio/webm'}}
ERRORS=(ValueError,TypeError,KeyError,AttributeError,HTTPException,OSError,RecursionError)


def query(**args):
    query=urlencode(dict(action='query',format='json',formatversion=2,**args))
    raw=open_beats._read('commons.wikimedia.org','/w/api.php?'+query,'application/json',
                         monotonic()+8,headers=HEADERS)
    value=json.loads(raw)
    if not isinstance(value,dict) or 'query' not in value:
        raise ValueError('Commons catalog unavailable')
    return value['query']


def filename(page):
    if not isinstance(page,str) or not page.startswith(BASE):
        raise ValueError('Expected a Wikimedia Commons file page')
    name=unquote(page[len(BASE):]).replace(' ','_')
    if (not re.fullmatch(r"[\w.()'!,+-]{1,180}",name)
            or Path(name).suffix.lower() not in SUFFIXES or '..' in name):
        raise ValueError('Unsupported Commons filename')
    return name


@dataclass(frozen=True)
class Record:
    source: str
    title: str
    artist: str
    duration: float
    size: int
    checksum: str
    path: str
    mime: str


def inspect(page):
    name=filename(page)
    fields='LicenseShortName|LicenseUrl|License|Copyrighted|Artist|Credit|AttributionRequired'
    entry,=query(titles='File:'+name,prop='imageinfo',iiprop='url|user|mime|size|sha1|extmetadata',
                 iiextmetadatafilter=fields)['pages']
    meta,=entry['imageinfo']
    tags=meta['extmetadata']
    author=meta['user']
    decision=license_policy.commons(tags,author)
    if not decision.accepted:
        raise license_policy.Rejected('No verified original CC0 or public-domain work',decision)
    url=urlsplit(meta['url'])
    # Never follow a redirect or a download URL provided by a research model.
    if (entry['title'].replace(' ','_')!='File:'+name or filename(meta['descriptionurl'])!=name
            or url.scheme!='https' or url.netloc!='upload.wikimedia.org' or url.fragment
            or not re.fullmatch(r'/wikipedia/commons/[a-f0-9]/[a-f0-9]{2}/[^/]+',url.path)
            or unquote(url.path.rsplit('/',1)[1])!=name or meta['mime'] not in SUFFIXES[Path(name).suffix.lower()]
            or type(meta['size']) is not int or not 0<meta['size']<=LIMIT
            or not .25<=float(meta['duration'])<=1200 or not re.fullmatch('[0-9a-f]{40}',meta['sha1'])):
        raise ValueError('Inconsistent Commons catalog entry')
    return Record(meta['descriptionurl'],Path(name).stem.replace('_',' '),author,float(meta['duration']),
                  meta['size'],meta['sha1'],url.path,meta['mime'])


def acquire(page,folder,kind='recording',*,lead=None):
    record=inspect(page)
    if kind=='lesson' and record.mime!='video/webm':
        raise ValueError('A video lesson needs picture and sound')
    if lead and (lead['source']!=record.source or lead['kind']!=kind or lead.get('credit')!=record.artist
                 or lead.get('title')!=record.title or abs(lead['duration']-record.duration)>2):
        raise ValueError('Commons listing changed')
    payload=open_beats._read('upload.wikimedia.org',record.path,record.mime,monotonic()+30,
                             headers=HEADERS,limit=record.size)
    # Check the publisher's file identity, then use SHA-256 for the portable packet.
    if len(payload)!=record.size or hashlib.sha1(payload).hexdigest()!=record.checksum:
        raise ValueError('Public file changed after lookup')
    with NamedTemporaryFile(dir=folder,suffix=Path(filename(page)).suffix.lower(),delete=False) as f:
        f.write(payload)
    return Source(record.source,record.title,kind,Path(f.name),hashlib.sha256(payload).hexdigest(),
                  available=record.duration,complete=True,author=record.artist)


def search(terms):
    artists=matching.artists_for(terms)
    if not artists:
        return []
    try:
        rows=query(list='search',srsearch=' '.join('"'+a+'"' for a in artists)+' "type beat"',
                   srnamespace=6,srlimit=12)['search']
    except ERRORS:
        # The full-text index may be down while the file-name index is healthy.
        rows=query(list='allpages',apnamespace=6,apprefix=artists[0],aplimit=30)['allpages']
    results=[]
    for hit in rows:
        if len(results)>=2:
            break
        try:
            name=hit['title'].removeprefix('File:').replace(' ','_')
            page=BASE+quote(name)
            title=Path(filename(page)).stem.replace('_',' ')
            if (not any(open_beats._matches(title,a) for a in artists)
                    or not matching._type_subjects(dict(title=title,artist='unverified',kind='recording'),artists)):
                continue
            item=inspect(page)
            if item.duration>=60:
                results.append(dict(provider='Commons',artist=item.artist,source=item.source,title=item.title,
                                    duration=item.duration,artist_match='unconfirmed'))
        except ERRORS:
            continue
    return results
