"""Prepare a reference passage, its timeline and verifiable media for the author."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import secrets
import subprocess
from urllib.parse import parse_qs, urlsplit

import soundfile as sf

if __package__:
    from . import video, analyze, track
else:
    import video, analyze, track


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def identity(source):
    # Different URLs for the same upload share one timeline. No signed URL enters the log.
    if not video.remote(source):
        return 'local:'+digest(Path(source))
    url=urlsplit(source)
    tiktok=url.hostname.split('.')[-2]=='tiktok'
    code=url.path.rstrip('/').split('/')[-1]
    if url.path=='/watch':
        code=parse_qs(url.query).get('v',[''])[0]
    if not re.fullmatch(r'[A-Za-z0-9_-]{4,80}',code):
        raise ValueError('Use a direct link to one recording')
    return ('tiktok:' if tiktok else 'youtube:')+code


def prepare(source, start=0, seconds=60, tutorial=False, root=Path('.study'), *, overview=True):
    if not (0<=start<86400 and .25<=seconds<=60):
        raise ValueError('Choose a nonnegative offset and a window of 0.25 to 60 seconds')
    # A short explicit ID avoids per-session URL wrappers. Bare paths stay local.
    if isinstance(source,str) and re.fullmatch(r'yt:[A-Za-z0-9_-]{11}',source):
        source='https://www.youtube.com/watch?v='+source[3:]
    label=identity(source)
    out=root/secrets.token_hex(6)
    out.mkdir(parents=True,mode=0o700)
    path=Path(source).resolve() if label.startswith('local:') else None
    offset=start
    view=None
    if overview and not tutorial:
        try:
            view=track.overview(source,label,root)
            path=Path(view['folder'])/'mix.wav'
        except Exception as e:
            # A blocked full download or optional model must leave passage study usable.
            view=dict(warnings=['Passage only. '+type(e).__name__+' '+str(e)[:180]])
    if path is None:
        fmt='bv[height<=720][vcodec^=avc]+ba[ext=m4a]/b[height<=720]/b' if tutorial else 'ba[ext=m4a]/ba/b'
        video.fetch(source,'--download-sections',f'*{start}-{start+seconds}',
                    '-f',fmt,'--merge-output-format','mp4','-o',str(out/'source.%(ext)s'))
        path,=out.glob('source.*')
        offset=0
    ff=('ffmpeg','-nostdin','-v','error','-n')
    raw=out/'passage.wav'
    video.run(*ff,'-ss',str(offset),'-i',str(path),'-t',str(seconds),'-map','0:a:0',
              '-ar','44100','-ac','2',str(raw))
    length=sf.info(raw).duration
    if length<.25:
        raise ValueError('No usable audio at this offset')
    # Measure the stereo original. Compact mono listening clips travel alongside this
    # map and are not suitable for inferring stereo width or fine high-frequency detail.
    report=analyze.analyze(raw,window=6)
    timeline=[dict(at=round(start+r['start'],3),rms=r['rms_dbfs'],side=r.get('side_pct'),
                   bands=r.get('bands_pct'),peaks=r.get('pitch_peaks')) for r in report['windows']]
    (out/'analysis.json').write_text(json.dumps(report,indent=2))
    mono=out/'listen.wav'
    video.run(*ff,'-i',str(raw),'-ar','24000','-ac','1',str(mono))
    samples,rate=sf.read(mono,dtype='int16')
    mono.unlink()
    audio=[]; frames=[]
    # One bounded attachment per interval. Only returned bytes count as delivered.
    size=12*rate
    for i in range(0,len(samples),size):
        part=samples[i:i+size]
        f=out/f'a{i//size}.wav'
        sf.write(f,part,rate)
        audio.append(dict(start=round(start+i/rate,6),seconds=round(len(part)/rate,6),
                          file=f.name,sha256=digest(f)))
    if tutorial:
        n=math.ceil(length/12)
        for i in range(n):
            at=(i+.5)*length/n
            f=out/f'v{i}.jpg'
            video.run(*ff,'-ss',str(offset+at),'-i',str(path),'-frames:v','1',
                      '-vf','scale=min(800\\,iw):-2','-q:v','3',str(f))
            if f.is_file():
                frames.append(dict(at=round(start+at,6),file=f.name,sha256=digest(f)))
    result=dict(overview=view,source=label,folder=str(out),start=start,seconds=round(len(samples)/rate,6),
                requested=seconds,audio=audio,frames=frames,timeline=timeline,
                pulse_candidates=report['pulse_candidates_bpm'])
    (out/'receipt.json').write_text(json.dumps(result,indent=2))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--start',type=float,default=0)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--tutorial',action='store_true')
    a=parser.parse_args()
    try:
        print(json.dumps(prepare(a.source,a.start,a.seconds,a.tutorial)))
    except (ValueError,OSError,RuntimeError,subprocess.TimeoutExpired) as e:
        parser.exit(1,f'Passage unavailable: {e}\n')
