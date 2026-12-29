"""Resolve public Wikimedia Commons catalog metadata without requesting media."""
from dataclasses import dataclass
from http.client import HTTPException
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import quote, unquote, urlencode

from . import matching, open_beats

BASE='https://commons.wikimedia.org/wiki/File:'
HEADERS={'User-Agent':'OneTakeHarness/1.2 (https://github.com/vanyashuvalov/one-take-harness; reference metadata)'}
SUFFIXES={'.ogg','.flac','.wav','.mp3','.webm'}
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
    mime: str


def inspect(page):
    name=filename(page)
    entry,=query(titles='File:'+name,prop='imageinfo',iiprop='user|mime|size')['pages']
    meta,=entry['imageinfo']
    duration=float(meta['duration'])
    # A publisher identity and valid duration are needed for matching. The
    # catalog row alone never supplies a recording or a video lesson.
    author=meta['user']
    mime=meta['mime']
    if (entry['title'].replace(' ','_')!='File:'+name or not isinstance(author,str)
            or not author.strip() or not .25<=duration<=1200
            or not (mime.startswith('audio/') or mime in ('video/webm','application/ogg'))):
        raise ValueError('Inconsistent Commons catalog entry')
    return Record(BASE+quote(name),Path(name).stem.replace('_',' '),author,duration,mime)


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
