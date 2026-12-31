"""Full recording evidence. All artifacts share one decoded sample clock."""
import csv
import fcntl
import hashlib
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import minimum_filter1d
from scipy.signal import correlate, find_peaks
import soundfile as sf

if __package__:
    from . import stems, pitches, video
else:
    import stems, pitches, video

SR=stems.RATE
WIDTH=1240
ROWS=170
STEP=441
HOP=128


def frames(path, size, hop):
    win=np.hanning(size).astype('f')[:,None]
    with sf.SoundFile(path) as f:
        for start in range(0,len(f),hop*128):
            f.seek(max(0,start-size//2))
            x=f.read(min(len(f),start+127*hop+size//2)-f.tell(),dtype='float32')
            n=min(128,(len(f)-start+hop-1)//hop)
            pad=max(0,size//2-start)
            x=np.pad(x,((pad,max(0,(n-1)*hop+size-len(x)-pad)),(0,0)))
            block=np.lib.stride_tricks.sliding_window_view(x,size,axis=0)[::hop][:n]
            # Preserve energy even when opposite channels cancel in mono.
            yield np.mean(abs(rfft(block*win.T,axis=-1))**2,axis=1)


def spectrum(path, length):
    hop=min(1024,max(1,length//WIDTH))
    edges=np.geomspace(25,20000,ROWS+1)
    bins=np.clip(np.rint(edges*4096/SR).astype(int),1,2048)
    # Several low rows may share one Fourier bin. Show the measured resolution.
    out=np.zeros((WIDTH,ROWS),'f')
    pos=0
    for p in frames(path,4096,hop):
        cs=np.cumsum(p,axis=1,dtype=np.float64)
        lo=bins[:-1]-1
        hi=np.maximum(bins[1:]-1,lo+1)
        level=(cs[:,hi]-cs[:,lo])/(hi-lo)
        ix=(np.arange(len(p))+pos)*hop*WIDTH//length
        np.maximum.at(out,ix,level)
        pos+=len(p)
    return out.T[::-1]


def attacks(path, folder):
    bins=np.searchsorted(np.fft.rfftfreq(2048,1/SR),[150,3500])
    values=[]
    last=None
    for p in frames(path,2048,STEP):
        x=np.sqrt(p)
        rise=np.maximum(0,np.diff(x,axis=0,prepend=x[:1] if last is None else last))
        values.append(np.add.reduceat(rise,[0,*bins],axis=1))
        last=x[-1:]
    curve=np.concatenate(values)
    curve/=np.maximum(1e-6,curve.max(axis=0))
    rows=[]
    for name,x in zip(('low','mid','high'),curve.T):
        for i in find_peaks(x,distance=3,prominence=.09,height=.12)[0]:
            rows.append((round(i*.01,3),name,round(float(x[i]),3)))
    with (folder/'rises.csv').open('w') as f:
        w=csv.writer(f)
        w.writerow(['second','band','relative_rise'])
        w.writerows(sorted(rows))
    # Return competing pulse periods. A double-time pulse can fit just as well.
    if len(curve)<400 or len(rows)<4:
        return []
    x=curve-curve.mean(axis=0)
    ac=sum(correlate(a,a,method='fft')[len(a)-1:len(a)+151] for a in x.T)
    peaks=[i for i in find_peaks(ac)[0] if 25<=i<=150 and ac[i]>.08*ac[0]]
    bpms=[]
    for i in sorted(peaks,key=lambda i:-ac[i])[:6]:
        a,b,c=ac[i-1:i+2]
        lag=i+.5*(a-c)/(a-2*b+c) if 2*b!=a+c else i
        bpms.append(round(float(6000/lag),1))
    return sorted(bpms)


# The smallest stroke to report, against the strong strokes of its band and against what still rings there.
LANES=dict(kick=(.35,.5),snare=(.12,.5),hat=(.12,.3))


def hits(path):
    """Drum strokes by band: (second, lane, strength 0..1 within the lane, hat rings open)."""
    freq=np.fft.rfftfreq(1024,1/SR)
    masks=[(freq>=a)&(freq<b) for a,b in ((30,110),(200,1500),(7000,16000),(500,1500))]
    env=np.sqrt(np.concatenate([np.stack([p[:,m].sum(axis=1) for m in masks],axis=1) for p in frames(path,1024,HOP)]))
    pad=32
    env=np.pad(env,((pad,40),(0,0)))  # A stroke may open or close the file
    middle=env[:,3]

    def weight(i):
        """Low end against body at a stroke. A lone kick has over 2, a kick with a snare about 1, a snare near 0."""
        low,body=env[i-14:i+16,:2].max(axis=0)-env[i-26:i-14,:2].mean(axis=0)
        return max(0,low)/max(1e-9,body)

    out,kicks=[],[]
    for k,(lane,(least,over)) in enumerate(LANES.items()):
        # A stroke is a jump above the level just before it. Low drums can take 50 ms to swell.
        back=17 if lane=='kick' else 5
        rise=np.maximum(0,env[:,k]-minimum_filter1d(env[:,k],back,origin=back//2))
        at=find_peaks(rise,distance=9)[0]
        at=at[(at>=26)&(at<len(env)-26)]
        if not len(at) or rise.max()<=1e-6:
            continue
        full=np.percentile(rise[at],95)
        plain=np.percentile([middle[i-14:i+10].max() for i in kicks],25) if kicks else 0
        for i in at:
            if rise[i]<max(least*full,over*env[i,k]):
                continue
            if lane=='kick':
                if weight(i)<.5:
                    continue  # The low end of a snare is not a kick
                kicks.append(i)
            elif lane=='snare' and any(abs(i-x)<20 for x in kicks):
                # A clap on a kick sounds on after 60 ms, or is far louder there than the other kicks are.
                rings=middle[i+18:i+26].mean()>.5*middle[i:i+6].max()
                if weight(i)>(3 if rings else 1) and middle[i-4:i+10].max()<2.5*plain:
                    continue
            j=i  # Report the start of the jump, not its top
            while i-j<back+3 and rise[j-1]>.3*rise[i]:
                j-=1
            out.append((max(0,j-pad)*HOP/SR,lane,min(1,float(rise[i]/full)),bool((env[i:i+38,k]>.3*env[i,k]).all())))
    out.sort()
    keep=[]
    for t,lane,force,still in out:
        # One clap is several bursts, and one low drum can jump twice.
        gap=dict(kick=.08,snare=.1,hat=.03)[lane]
        if any(x[1]==lane and 0<t-x[0]<gap and (lane=='kick' or x[2]>force*.8) for x in out):
            continue
        if lane=='kick':
            force=max(x[2] for x in out if x[1]==lane and 0<=x[0]-t<gap)
        busy=any(x[1]=='hat' and 0<abs(x[0]-t)<.11 or x[1]=='snare' and abs(x[0]-t)<.03 for x in out)
        keep.append((round(float(t),3),lane,round(force,2),lane=='hat' and still and not busy))
    return keep


def strikes(t, active, attack):
    """Split one held pitch where it is struck again. Yields (from, to) frames."""
    for i,k in np.flatnonzero(np.diff(np.r_[False,active,False])).reshape(-1,2):
        cuts=[i]
        for m in range(i+1,k-1):
            if attack[m]>=.5 and attack[m]==attack[max(0,m-5):m+6].max():
                if t[m]-t[cuts[-1]]>=.07:
                    cuts.append(m)
                elif len(cuts)==1:
                    cuts[0]=m  # The pitch often shows a moment before its own attack
        yield from zip(cuts,[*cuts[1:],k])


def transcribe(folder, names, duration):
    import mido
    engine=pitches.model()
    midi=mido.MidiFile(ticks_per_beat=1000)
    # A neutral transport gives 1 ms per tick. Never snap to a guessed beat.
    midi.add_track('Seconds').append(mido.MetaMessage('set_tempo',tempo=1000000))
    notes=[]
    for channel,name in enumerate(names):
        chunks=[pitches.evidence(engine,folder/(name+'.wav'),i,min(i+30,duration))
                for i in range(0,int(np.ceil(duration)),30)]
        t=np.r_[np.concatenate([x for x,_ in chunks]),duration]
        level,attack=np.concatenate([y for _,y in chunks]).transpose(1,0,2)
        found=[(t[i],t[k],j,float(level[i:k,j].mean())) for j in range(88)
               for i,k in strikes(t,level[:,j]>=.32,attack[:,j])
               if t[k]-t[i]>=.058 and attack[max(0,i-4):i+6,j].max()>=.3]
        lower=[[x for x in found if x[2]==j] for j in range(88)]
        events=[]
        for start,end,j,strength in found:
            # Overtones sound with a stronger note an octave, a twelfth or two octaves below.
            if any(a-.05<=start<b and strength<.8*s for d in (12,19,24,28,31) if j>=d for a,b,_,s in lower[j-d]):
                continue
            a,b=round(float(start)*1000),round(float(end)*1000)
            events.extend([(a,80,j+21),(b,0,j+21)])
            notes.append((a/1000,b/1000,j+21,name))
        tr=midi.add_track(name+' estimates')
        prev=0
        for at,v,n in sorted(events):
            tr.append(mido.Message('note_on' if v else 'note_off',time=at-prev,note=n,velocity=v,channel=channel))
            prev=at
        tr.append(mido.MetaMessage('end_of_track',time=round(duration*1000)-prev))
    if notes:
        midi.save(folder/'notes.mid')
        with (folder/'notes.csv').open('w') as f:
            w=csv.writer(f)
            w.writerow(['second','length','note','part'])
            w.writerows((a,round(b-a,3),pitches.label(n),name) for a,b,n,name in sorted(notes))
    return notes


def score(folder, start, seconds, bpm=None):
    """The estimated notes of a passage as text, one line per 4 seconds or per bar of 4 beats."""
    unit=60/bpm if bpm else 1
    height={pitches.label(n):n for n in range(21,109)}
    with (Path(folder)/'notes.csv').open() as f:
        rows=[(float(r['second']),float(r['length']),r['note'],r['part']) for r in csv.DictReader(f)]
    out=[]
    for part in dict.fromkeys(r[3] for r in rows):
        lines={}
        group=None
        for at,length,note,_ in (r for r in rows if r[3]==part and start-.03<=r[0]<start+seconds):
            if group is None or at-group[0]>.04:
                group=(at,{})
                beat=max(0,(at-start)/unit) if bpm else at
                line=int((beat+.05)//4) if bpm else int((at-start)//4)
                lines.setdefault(line,[]).append((max(0,beat-4*line) if bpm else beat,group[1]))
            group[1].setdefault(round(length/unit,1) or .1,[]).append(note)
        out.append(part)
        out+=[(f'bar {i} | ' if bpm else '')+' | '.join(f'{at:.2f} '+', '.join('+'.join(sorted(n,key=height.get))+f' {length:g}' for length,n in g.items())
                                                       for at,g in row) for i,row in sorted(lines.items())] or ['no notes found']
    return out


def plot(folder, names, notes, length):
    from PIL import Image, ImageDraw, ImageFont
    secs=length/SR
    left=106
    im=Image.new('RGB',(left+WIDTH+38,485+50*len(names)),'#101823')
    draw=ImageDraw.Draw(im)
    font=ImageFont.load_default(size=15)
    def label(x,y,s):
        draw.text((x,y),s,font=font,fill='#dde7f6')
    label(16,10,'ONE TAKE    /    Source time (s)      ·      spectrum (peak per row and column, relative dB)      ·      waveforms on a shared scale')
    power=spectrum(folder/'mix.wav',length)
    scale=np.clip(1+10*np.log10(np.maximum(1e-12,power/max(1e-9,float(power.max()))))/75,0,1)
    colors=np.array([[10,17,30],[30,44,89],[43,124,155],[241,138,88],[255,240,191]])
    rgb=np.stack([np.interp(scale,np.linspace(0,1,len(ch)),ch) for ch in colors.T],axis=2)
    im.paste(Image.fromarray(rgb.astype('uint8')),(left,65))
    for hz in (16000,4000,1000,250,60,25):
        y=65+ROWS*np.log(20000/hz)/np.log(800)
        label(14,y-9,str(hz)+' Hz')
    for k,name in enumerate(names):
        y=269+50*k
        label(14,y-10,name)
        env=np.zeros(WIDTH)
        for i,x in enumerate(sf.blocks(folder/(name+'.wav'),blocksize=SR,dtype='float32')):
            ix=(np.arange(len(x))+i*SR)*WIDTH//length
            np.maximum.at(env,ix,np.max(abs(x),axis=1))
        for j,a in enumerate(np.minimum(1,env)**.6*21):
            draw.line((left+j,y-a,left+j,y+a),fill='#89d4ca')
    top=250+50*len(names)
    # Library studies show aggregate pitch ranges instead of an empty piano roll.
    ranges=folder/'registers.json'
    if not notes and ranges.is_file():
        regs=json.loads(ranges.read_bytes())
        for i in range(11):
            x=left+i*WIDTH//10
            draw.line((x,60,x,top-7),fill='#536075')
            label(x-12,38,f'{secs*i/10:.1f}')
        label(14,top+8,'Estimated MIDI registers    /    p10 to p90     |     median     /     frequent notes, unordered')
        for j,(name,row) in enumerate(regs.items()):
            y=top+58+j*46
            label(14,y-9,name)
            lo,mid,hi=row['midi']
            axis=lambda v: left+round((v-21)*9)
            draw.line((left,y,axis(108),y),fill='#354459',width=2)
            draw.line((axis(lo),y,axis(hi),y),fill='#89d4ca',width=6)
            draw.line((axis(mid),y-8,axis(mid),y+8),fill='white',width=3)
            label(left+815,y-9,f'{lo} / {mid} / {hi}        '+', '.join(row['frequent']))
        im.quantize(128).save(folder/'map.png')
        return
    label(14,top,'Note estimates, shape only. Read the notes as text    /    amber = accompaniment or mix     blue = bass     green = vocals' if notes else 'No note estimates')
    for n in (24,48,72,96):
        y=top+25+2*(108-n)
        label(14,y-9,pitches.label(n))
        draw.line((left,y,left+WIDTH,y),fill='#253246')
    for a,b,n,name in notes:
        y=top+25+2*(108-n)
        draw.line((left+a*WIDTH/secs,y,left+b*WIDTH/secs,y),fill={'bass':'#65c7ff','vocals':'#8fe388'}.get(name,'#ffba70'),width=2)
    for i in range(11):
        x=left+i*WIDTH//10
        draw.line((x,60,x,im.height-30),fill='#536075')
        for y in (38,im.height-25):
            label(x-12,y,f'{secs*i/10:.1f}')
    im.quantize(128).save(folder/'map.png')


def beats(folder, start, seconds, bpm=None):
    """The drum strokes of a passage as text, on the same lines as score()."""
    unit=60/bpm if bpm else 1
    with (Path(folder)/'hits.csv').open() as f:
        rows=[(float(r['second']),r['drum'],float(r['strength']),r['open']=='1') for r in csv.DictReader(f)]
    lines={}
    for at,lane,force,still in rows:
        if not start-.03<=at<start+seconds:
            continue
        beat=max(0,(at-start)/unit)
        line=int((beat+.05)//4)
        text=f'{max(0,beat-4*line) if bpm else at:.2f}'+(f' x{force:.1f}' if force<.75 else '')+(' open' if still else '')
        lines.setdefault(line,{}).setdefault(lane,[]).append(text)
    return ['drums',*((f'bar {i} | ' if bpm else '')+' | '.join(f"{lane} {', '.join(row[lane])}" for lane in LANES if lane in row)
                      for i,row in sorted(lines.items()))] if lines else ['drums','no strokes found']


def shift(folder, start, seconds, bpm):
    """Beats from start to the nearest later beat of the kick, or None when the kicks keep no common beat."""
    with (Path(folder)/'hits.csv').open() as f:
        at=[float(r['second']) for r in csv.DictReader(f) if r['drum']=='kick' and start<=float(r['second'])<start+seconds]
    if len(at)<4:
        return None
    mean=np.mean(np.exp(2j*np.pi*(np.array(at)-start)*bpm/60))
    return float(np.angle(mean)/2/np.pi%1) if abs(mean)>.7 else None


def present(folder, names):
    """Skip stems that only hold faint leftovers of the other instruments."""
    def power(name):
        return sum(float(np.sum(x**2)) for x in sf.blocks(folder/(name+'.wav'),blocksize=SR,dtype='float32'))
    floor=power('mix')*10**-2.5
    return [n for n in names if power(n)>floor]


def describe(folder, separated, warnings, *, analysis_only=False):
    length=sf.info(folder/'mix.wav').frames
    duration=length/SR
    names=['mix',*stems.NAMES] if separated else ['mix']
    src='drums' if separated else 'mix'
    pulse=attacks(folder/(src+'.wav'),folder)
    extra=[]
    try:
        melodic=present(folder,['bass','other','vocals']) if separated else ['mix']
        if analysis_only:
            from reference import depth
            depth.registers(folder,melodic,duration)
            extra.append('registers.json')
            notes=[]
        else:
            notes=transcribe(folder,melodic,duration)
    except Exception as e:
        warnings.append('MIDI unavailable: '+type(e).__name__+' '+str(e)[:120])
        notes=[]
    if separated:
        has_drums = present(folder,['drums'])
        with (folder/'hits.csv').open('w') as f:
            w=csv.writer(f)
            w.writerow(['second','drum','strength','open'])
            if has_drums:
                w.writerows((t,lane,force,int(still)) for t,lane,force,still in hits(folder/'drums.wav'))
    plot(folder,names,notes,length)
    if analysis_only and separated:
        depth.colors(folder)
        extra.append('texture.json')
    files=[n+'.wav' for n in names]+['map.png','rises.csv']+extra
    if (folder/'hits.csv').is_file():
        files.append('hits.csv')
    if notes:
        files+=['notes.mid','notes.csv']
    return dict(seconds=round(duration,6),files=files,pulse_candidates_bpm=pulse,
                rises_from=src,note_candidates=len(notes),warnings=warnings)


# Separation takes about as long as a third of the music. Four minutes hold the intro and the main part.
EXCERPT=240


def overview(source,label,root,*,analysis_only=False,limit=1200):
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    model=stems.weights()
    mode='activity-v3:' if analysis_only else 'v3:'
    part=f':{limit}' if limit<1200 else ''
    key=hashlib.sha256((mode+label+':'+str(model is not None)+part).encode()).hexdigest()[:24]
    dest=root/('track-'+key)
    # Concurrent studies share one render. Failed or partial files never become a hit.
    with (root/(key+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        summary=dest/'summary.json'
        def digest(file):
            with file.open('rb') as stream:
                return hashlib.file_digest(stream,'sha256').hexdigest()
        if dest.is_symlink() or summary.is_symlink():
            raise ValueError('Unexpected track cache link')
        if summary.is_file():
            data=json.loads(summary.read_text())
            # Validate against the original analysis, before minting another passage receipt.
            # The study CLI uses a relative root and Reference Box uses an absolute
            # one. Both must hit the same verified render, never another project's cache.
            saved=data.get('folder')
            if (data.get('source')==label and isinstance(saved,str)
                    and Path(saved).absolute()==dest.absolute() and data.get('files')
                    and all(Path(f).name==f and not (dest/f).is_symlink() and (dest/f).is_file()
                            and digest(dest/f)==data.get('hashes',{}).get(f) for f in data['files'])):
                return dict(data,folder=str(dest))
            raise ValueError('Incomplete track cache. Check '+dest.name+' and retry')
        # Network acquisition belongs to Reference Box. A failed map must never trigger
        # an independent URL download for a shorter passage.
        if not label.startswith('local:') or not Path(source).is_file():
            raise ValueError('Prepare a verified recording before mapping it')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            folder=Path(tmp)
            wav=folder/'mix.wav'
            # Protect the host against live sets and unusually long uploads.
            video.run('ffmpeg','-nostdin','-v','error',*video.LOCAL_INPUT,'-i',str(Path(source).resolve()),'-map','0:a:0',
                      '-t',str(limit if limit<1200 else 1201),'-ar',str(SR),'-ac','2','-c:a','pcm_f32le',str(wav),timeout=120)
            if not .25<=sf.info(wav).duration<=1200:
                raise ValueError('Automatic maps cover recordings from 0.25 s to 20 min. Using passage only.')
            warnings=[]
            separated=False
            if model:
                print(f'Separating {label}: drums, bass, vocals and the rest. Once per recording, it can take up to '
                      f'its own length ({sf.info(wav).duration/60:.0f} min). Run in the background if your shell stops '
                      'long commands', file=sys.stderr, flush=True)
                try:
                    # Limit graph memory when a producer studies several sources at once.
                    with (root/'separation.lock').open('a') as slot:
                        fcntl.flock(slot,fcntl.LOCK_EX)
                        stems.separate(wav,folder,model)
                    separated=True
                except Exception as e:
                    warnings.append('Separation unavailable: '+type(e).__name__+' '+str(e)[:120])
                    for n in stems.NAMES:
                        (folder/(n+'.wav')).unlink(missing_ok=True)
            else:
                warnings.append('Stem separation is not installed, so this covers the mix alone. sh install.sh adds it')
            data=dict(folder=str(dest),limit=limit,**describe(folder,separated,warnings,analysis_only=analysis_only))
            data.update(source=label,hashes={f:digest(folder/f) for f in data['files']})
            (folder/'summary.json').write_text(json.dumps(data,indent=2))
            folder.rename(dest)
            return data
