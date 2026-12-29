"""Inspect public listings or extract a window from a verified lesson or local video."""
import argparse
from contextlib import contextmanager
from tempfile import TemporaryDirectory
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import os
import secrets
from urllib.parse import urlsplit

if __package__:
    from .resolver import LOCAL_INPUT
else:
    from resolver import LOCAL_INPUT

ROOTS = ('youtube.com', 'youtu.be', 'tiktok.com')

def _media_env():
    env = os.environ.copy()
    parts = [x for x in env.get('PATH', '').split(os.pathsep) if x]
    for extra in ('/opt/homebrew/bin', '/usr/local/bin'):
        if extra not in parts and Path(extra).is_dir():
            parts.append(extra)
    env['PATH'] = os.pathsep.join(parts)
    return env


def full(source):
    """yt:ID is a short form that survives any shell and host."""
    if isinstance(source, str) and re.fullmatch(r'yt:[A-Za-z0-9_-]{11}', source):
        return 'https://www.youtube.com/watch?v='+source[3:]
    if isinstance(source,str):
        short=re.fullmatch(r'https://(?:youtu\.be/|(?:m\.|www\.)?youtube\.com/shorts/)'
                           r'([A-Za-z0-9_-]{11})(?:\?si=[A-Za-z0-9_-]+)?',source)
        if short:
            return 'https://www.youtube.com/watch?v='+short[1]
    return source


def remote(source):
    url = urlsplit(source)
    if not url.scheme:
        if not Path(source).is_file():
            raise ValueError('Local video not found')
        return False
    host = url.hostname or ''
    if (url.scheme != 'https' or url.username is not None or url.port not in (None,443)
            or not any(host == root or host.endswith('.'+root) for root in ROOTS)):
        raise ValueError('Use a public HTTPS YouTube or TikTok video link')
    return True


def run(*args, timeout=60):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, errors='replace', timeout=timeout, env=_media_env())
    if p.returncode:
        # Signed CDN links are short-lived and must stay out of author notes.
        if re.search(r'(?:tunnel connection failed|proxy CONNECT aborted|CONNECT [^\n]*?)[: ]+403\b',p.stderr,re.I):
            raise ValueError('Proxy denied CONNECT (403) before TLS. No media was obtained.')
        error = re.sub(r'https?://\S+', '[url]', p.stderr)
        raise ValueError(error.strip()[-500:] or 'Media tool failed')
    return p.stdout


def _yt_dlp(url, *args):
    deno = Path(sys.executable).with_name('deno')  # Full installs it beside Python.
    runtime = f'deno:{deno}' if deno.is_file() else 'node'
    # Ignore personal settings and credentials. Each invocation handles one video.
    return run(sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist',
               '--no-plugin-dirs', '--no-progress', '--js-runtimes', runtime,
               '--socket-timeout', '15', '--retries', '3', '--fragment-retries', '3',
               *args, '--', url, timeout=150)


def _transfer(url,folder,kind,info):
    # Bind the extractor to the exact publisher record again before the first byte.
    # A recording needs just audio. A lesson needs synchronized picture and audio.
    fmt=('b[protocol=https][height<=720][ext=mp4]/b[protocol=https][height<=720]/'
         'bv[protocol=https][height<=720][ext=mp4]+ba[protocol=https][ext=m4a]/'
         'bv*[height<=720]+ba/b[height<=720]/b'
         if kind=='lesson' else 'ba[protocol=https][ext=m4a]/ba[protocol=https]/ba/b')
    check=f"!is_live & id = {url[-11:]}"
    target=str(folder).replace('%','%%')+'/source.%(ext)s'
    raw=_yt_dlp(url,'--match-filter',check,'--max-filesize','128M','-f',fmt,
                '--print','after_move:%(.{id,channel_id,duration,chapters})j',
                '--no-simulate','-o',target)
    if not raw.strip():
        raise ValueError('No verified media stream')
    return json.loads(raw)


@contextmanager
def fetch(source,kind):
    """Resolve the old URL interface once, then share one verified file with every analyzer."""
    if not __package__ and str(Path(__file__).resolve().parents[1]) not in sys.path:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from reference import download, resolver
    with TemporaryDirectory(prefix='one-take-fetch-') as tmp:
        item=download.acquire(source,tmp,kind)
        yield str(resolver.stage(item,Path(tmp)/'asset'))


def bundle(source):
    # Only explicit One Take sidecars can bind assets. Never infer paths from web metadata.
    if not urlsplit(str(source)).scheme and Path(source).name=='source.info.json':
        if __package__:
            from . import resolver
        else:
            import resolver
        return resolver.load(source)
    return None


def info(source):
    staged=bundle(source)
    if staged:
        return staged[1]
    if remote(source):
        raw = _yt_dlp(source, '--simulate', '--print',
                    '%(.{id,title,channel,duration,chapters})j')
        if not raw.strip():
            raise ValueError('No playable video found')
        return json.loads(raw)
    return json.loads(run('ffprobe','-v','error',*LOCAL_INPUT,'-show_entries',
                          'format=duration:stream=codec_type,width,height','-of','json',
                          str(Path(source).resolve())))


class Limit(ValueError):
    pass


def clip(source, start, seconds, out, frames=3):
    if not (0 <= start < 86400 and 0.25 <= seconds <= 60 and 1 <= frames <= 10):
        raise Limit('Nothing was loaded. Use a nonnegative start, 0.25–60 seconds and 1–10 frames')
    staged=bundle(source)
    if staged:
        if staged[0].kind!='lesson':
            raise ValueError('The packet contains a recording, not a video lesson')
        source=str(staged[0].path)
    if urlsplit(str(source)).scheme:
        with fetch(source,'lesson') as manifest:
            return clip(manifest,start,seconds,out,frames)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    path, offset = Path(source).resolve(), start
    origin=start+(staged[0].offset if staged else 0)
    ff = ('ffmpeg','-nostdin','-v','error','-n',*LOCAL_INPUT)
    wav = out/'audio.wav'
    run(*ff,'-ss',str(offset),'-i',str(path),'-t',str(seconds),
        '-map','0:a:0','-ar','44100','-ac','2',str(wav))
    duration = float(info(str(wav))['format']['duration'])
    if not math.isfinite(duration) or duration < seconds-0.12:
        raise ValueError('Short soundtrack. Check duration and request a smaller window')
    times = {}
    for i in range(frames):
        t = seconds*(i+.5)/frames
        name = f'frame-{i+1}.jpg'
        run(*ff,'-ss',str(offset+t),'-i',str(path),'-map','0:V:0',
            '-frames:v','1','-q:v','2',str(out/name))
        if not (out/name).is_file():
            raise ValueError('Missing frame. Check the requested range')
        times[name] = round(origin+t,3)
    # A manifest marks a complete inspection window. The times are requested source times.
    result = dict(source=staged[0].work if staged else source,start=origin,seconds=seconds,frames=times,audio=wav.name)
    (out/'window.json').write_text(json.dumps(result,indent=2))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--start',type=float)
    parser.add_argument('--seconds',type=float,default=12)
    parser.add_argument('--frames',type=int,default=3)
    parser.add_argument('--out')
    a = parser.parse_args()
    a.source = full(a.source)
    try:
        if a.start is None:
            result = info(a.source)
        else:
            folder = a.out or ('window-'+secrets.token_hex(4))
            result = dict(folder=folder,**clip(a.source,a.start,a.seconds,folder,a.frames))
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
        parser.exit(1, f'{exc}\n' if isinstance(exc,Limit) else f'Video unavailable: {exc}\n')
