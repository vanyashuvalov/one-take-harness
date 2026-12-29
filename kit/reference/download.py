"""Acquire a verified publisher upload for Reference Box and the standalone tools."""
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import license_policy
from . import catalog, commons, resolver, video
from .library import Source


YOUTUBE = re.compile(r'https://www\.youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})')


class Unavailable(ValueError):
    """A concise, non-sensitive status suitable for the research log."""


def permission(info,kind):
    decision=license_policy.youtube(info,kind)
    if not decision.accepted:
        return 'rights_unverified'
    if not 1<=info['duration']<=1200 or info.get('live'):
        return 'unsupported_media'
    return 'check_media'


def _validate(path,kind,expected):
    if (path.is_symlink() or not path.is_file() or path.suffix.lower() not in resolver.SUFFIXES
            or not 0<path.stat().st_size<=resolver.LIMIT):
        raise Unavailable('invalid_media')
    data=resolver.probe(path)
    streams={s['codec_type'] for s in data['streams']}
    seconds=float(data['format']['duration'])
    if ('audio' not in streams or (kind=='lesson' and 'video' not in streams)
            or not .25<=seconds<=1200 or not math.isclose(seconds,expected,abs_tol=1.1)):
        raise Unavailable('incomplete_media')
    # A large timestamp gap can mimic a complete file. Count decoded samples
    # on a new clock and use an actual moving-picture stream for lessons.
    decoded=video.run('ffmpeg','-nostdin','-v','error','-xerror',
                      *resolver.LOCAL_INPUT,'-i',str(path),'-map','0:a:0','-af','asetpts=N/SR/TB',
                      '-progress','pipe:1','-nostats','-f','null','-',timeout=90)
    times=re.findall(r'^out_time_us=(\d+)$',decoded,re.M)
    if not times or abs(int(times[-1])/1e6-seconds)>.25:
        raise Unavailable('incomplete_audio')
    if kind=='lesson':
        # A cover image or a truncated video beside a complete soundtrack is insufficient.
        for at in (0,max(0,seconds-.4)):
            result=video.run('ffmpeg','-nostdin','-v','error','-xerror',*resolver.LOCAL_INPUT,
                             '-ss',str(at),'-i',str(path),'-map','0:V:0','-frames:v','1',
                             '-progress','pipe:1','-nostats','-f','null','-',timeout=30)
            if not re.search(r'^frame=\s*1$',result,re.M):
                raise Unavailable('incomplete_video')
    return seconds


def acquire(page,folder,kind='recording',*,lead=None):
    """Accept a publisher page only. Researcher-supplied license fields have no authority."""
    if kind not in ('recording','lesson'):
        raise ValueError('Unknown media role')
    folder=Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Expected a private session directory')
    if page.startswith(commons.BASE):
        item=commons.acquire(page,folder,kind,lead=lead)
        _validate(item.path,kind,item.available)
        return item
    page=video.full(page)
    key=YOUTUBE.fullmatch(page)
    if not key:
        raise Unavailable('unsupported_page')
    try:
        info=catalog.youtube_details(page)
    except ValueError as exc:
        raise Unavailable('metadata_unavailable') from exc
    result=permission(info,kind)
    if result!='check_media':
        raise Unavailable(result)
    if lead and (lead['source']!=page or lead['kind']!=kind or lead['credit']!=info['context']
                 or lead['title']!=info['title'] or abs(lead['duration']-info['duration'])>2):
        raise Unavailable('listing_changed')
    with TemporaryDirectory(dir=folder) as tmp:
        try:
            metadata=video._transfer(page,Path(tmp),kind,info)
        except (OSError,subprocess.TimeoutExpired,ValueError) as exc:
            reason='proxy_denied' if str(exc).startswith('Proxy denied CONNECT') else 'transport_failed'
            raise Unavailable(reason) from exc
        paths=list(Path(tmp).iterdir())
        if (len(paths)!=1 or paths[0].stem!='source' or not isinstance(metadata,dict)
                or metadata.get('id')!=key[1]
                or metadata.get('channel_id')!=info['channel_id']
                or metadata.get('duration')!=info['duration']):
            raise Unavailable('download_mismatch')
        path=paths[0]
        seconds=_validate(path,kind,info['duration'])
        chapters=[]
        for c in (metadata.get('chapters') or [])[:256]:
            if not isinstance(c,dict):
                continue
            at=c.get('start_time')
            title=catalog._text(c.get('title'))
            if (type(at) in (int,float) and 0<=at<seconds and title and '://' not in title
                    and (not chapters or at>chapters[-1]['at'])):
                chapters.append(dict(at=at,title=title))
        dest=folder/(Path(tmp).name+path.suffix)
        path.rename(dest)
        return Source(page,info['title'],kind,dest,resolver.digest(dest),available=seconds,
                      complete=True,author=info['context'],chapters=tuple(chapters))
