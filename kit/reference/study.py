"""Prepare a reference passage, its timeline and verifiable media for the author."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import secrets
import sys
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


MAX_WINDOW_SECONDS = 240


def prepare(source, start=0, seconds=60, tutorial=False, root=Path('.study'), *, overview=True, bpm=None, analysis_only=False):
    if not (0<=start<86400) or not math.isfinite(seconds) or seconds<.25:
        raise ValueError('Choose a nonnegative offset and a window of at least 0.25 seconds')
    requested=seconds
    seconds=min(float(seconds),MAX_WINDOW_SECONDS)
    if bpm is not None and not 30<=bpm<=300:
        raise ValueError('Use a tempo of 30 to 300 BPM')
    if root.is_symlink():
        raise ValueError('Reference storage must be project-local')
    # A short explicit ID avoids per-session URL wrappers. Bare paths stay local.
    source=video.full(source)
    if urlsplit(str(source)).scheme:
        with video.fetch(source,'lesson' if tutorial else 'recording') as manifest:
            return prepare(manifest,start,seconds,tutorial,root,overview=overview,bpm=bpm,analysis_only=True)
    staged=video.bundle(source)
    if staged:
        # Resolve once so the map, passage and receipt all use the same local sample clock.
        item,metadata=staged
        if tutorial!=(item.kind=='lesson'):
            raise ValueError('Use the source role recorded in the reference packet')
        source=str(item.path)
        analysis_only=True
    label=identity(source)
    out=root/secrets.token_hex(6)
    out.mkdir(parents=True,mode=0o700)
    path=Path(source).resolve()
    view=None
    if overview and not tutorial:
        try:
            # Fetched recordings can be long club versions. A file of the listener is always mapped whole.
            view=track.overview(source,label,root,analysis_only=True,limit=track.EXCERPT if start+seconds<=track.EXCERPT else 1200) if analysis_only else track.overview(source,label,root)
            path=Path(view['folder'])/'mix.wav'
        except Exception as e:
            # A failed map or missing model still leaves the verified local passage usable.
            view=dict(warnings=['Passage only. '+type(e).__name__+' '+str(e)[:180]])
    ff=('ffmpeg','-nostdin','-v','error','-n',*video.LOCAL_INPUT)
    raw=out/'passage.wav'
    video.run(*ff,'-ss',str(start),'-i',str(path),'-t',str(seconds),'-map','0:a:0',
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
        n=min(12,max(1,math.ceil(length/12)))
        for i in range(n):
            at=(i+.5)*length/n
            f=out/f'v{i}.jpg'
            video.run(*ff,'-ss',str(start+at),'-i',str(path),'-map','0:V:0','-frames:v','1',
                      '-vf','scale=min(800\\,iw):-2','-q:v','3',str(f))
            if not f.is_file() or not f.stat().st_size:
                raise ValueError('Missing tutorial frame')
            frames.append(dict(at=round(start+at,6),file=f.name,sha256=digest(f)))
    notes=[]
    if not tutorial and not analysis_only:
        try:
            whole=Path(view['folder']) if (view or {}).get('folder') else None
            if whole is None:
                track.transcribe(out,['passage'],length)
            if ((whole or out)/'notes.csv').is_file():
                notes=track.score(whole or out,start if whole else 0,length,bpm)
            if whole and (whole/'hits.csv').is_file():
                notes=track.beats(whole,start,length,bpm)+notes
                off=track.shift(whole,start,length,bpm) if bpm else None
                if off and .08<off<.92:
                    notes.insert(0,f'The kicks fall {off:.2f} beat after this grid. For whole beats use --start {start+off*60/bpm:.2f}')
        except Exception as e:
            notes=['Unavailable. '+type(e).__name__+' '+str(e)[:120]]
    result=dict(overview=view,notes=notes,bpm=bpm,source=label,folder=str(out),start=start,seconds=round(len(samples)/rate,6),
                requested=requested,tutorial=bool(tutorial),audio=audio,frames=frames,timeline=timeline,
                pulse_candidates=report['pulse_candidates_bpm'])
    # Readers can reuse a verified stereo passage without resolving the original path again.
    result['integrity']={name:digest(out/name) for name in ('passage.wav','analysis.json')}
    if label.startswith('local:'):
        result['display_name']=Path(source).name
    if staged:
        result.update(display_name=item.title,public_source=item.work,channel=item.author,
                      chapters=metadata['chapters'])
        if not item.complete:
            result['archive_offset']=item.offset
    if (view or {}).get('folder'):
        for name in ('map.png','hits.csv','notes.csv','notes.mid','texture.json','registers.json',
                     'mix.wav','drums.wav','bass.wav','other.wav','vocals.wav'):
            asset=Path(view['folder'])/name
            if asset.is_file() and not asset.is_symlink():
                result['integrity'][name]=digest(asset)
    if staged and {'registers.json','texture.json','hits.csv','map.png'}<=result['integrity'].keys():
        # Only show per-part evidence when the actual tracks and measurements survived.
        result['deep']=bool(json.loads((Path(view['folder'])/'registers.json').read_bytes()))
    (out/'receipt.json').write_text(json.dumps(result,indent=2))
    return result


DRUMS="Drums: x0.4 is a softer stroke, open is a ringing hat. A hat exactly on a snare can be the snare itself:"


def heard(r):
    if r['bpm']:
        return (f"Notes of the passage, estimates at {r['bpm']:g} BPM, beat 0 is second {r['start']:g}. "
                'Each entry: beat in the bar, notes struck together, length in beats. '+DRUMS)
    return ('Notes of the passage, estimates. Each entry: second, notes struck together, length in seconds. '
            'For beats add --bpm N and set --start to a downbeat. The whole recording is in notes.csv and hits.csv. '+DRUMS)


def describe(r):
    """The same evidence as text, with the files to open. Works in any agent."""
    lines=[f"{r['source']} | {r['start']:g}-{r['start']+r['seconds']:g}s, requested {r['requested']:g}s"]
    view=r['overview'] or {}
    lines+=['warning: '+w for w in view.get('warnings',[])]
    if view:
        lines+=['Whole recording. Stems can bleed, MIDI is approximate:',
                json.dumps({k:v for k,v in view.items() if k!='warnings'},ensure_ascii=False)]
    lines+=[f"Pulse candidates: {r['pulse_candidates']}",
            'Timeline: second, RMS dBFS, side %, band % split at 120/500/2000/6000 Hz, peak classes (not chords)']
    lines+=[json.dumps(list(row.values())) for row in r['timeline']]
    if r['notes']:
        lines+=['',heard(r),*r['notes']]
    folder=Path(r['folder']).resolve()
    images=[str(Path(view['folder']).resolve()/'map.png')+'  whole recording'] if view.get('folder') else []
    images+=[f"{folder/f['file']}  frame at {f['at']:g}s" for f in r['frames']]
    if images:
        lines+=['','Open every image with your image tool:',*images]
    lines+=['','Attach the audio if your host accepts sound. Otherwise the timeline and images are the evidence:',
            *(f"{folder/a['file']}  from {a['start']:g}s, mono" for a in r['audio']),
            f"{folder/'passage.wav'}  whole passage, stereo"]
    return '\n'.join(lines)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--start',type=float,default=0)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--tutorial',action='store_true')
    parser.add_argument('--bpm',type=float,help='Write the notes in beats of this tempo')
    parser.add_argument('--json',action='store_true',help='Machine-readable result for study.js')
    a=parser.parse_args()
    # Legacy CLI and host JS enter here. Failures have no passage receipt, so log the attempt too.
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from soundbox import SoundBox
    box = SoundBox()
    try:
        from reference.evidence import study_attempt
        with study_attempt(box,'lesson' if a.tutorial else 'recording') as log:
            result=prepare(a.source,a.start,a.seconds,a.tutorial,bpm=a.bpm)
            log.update(source=result['source'],seconds=result['seconds'],frames=len(result['frames']))
        print(json.dumps(dict(result,heard=heard(result))) if a.json else describe(result))
    except (ValueError,OSError,RuntimeError,subprocess.TimeoutExpired) as e:
        parser.exit(1,f'Passage unavailable: {e}\n')
