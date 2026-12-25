"""Optional local One Take Composer bank. No downloads or bundled synth binaries."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
import patchtags
from music import SR


def location():
    return Path(os.environ.get('ONE_TAKE_SURGE',Path(__file__).resolve().parents[1]/'.surge')).resolve()


def install(composer, *, host=None, profiles=None):
    kit=Path(composer).resolve()/'Packages/TaktKit'
    framework=kit/'TaktSurge.xcframework/macos-arm64'
    data=kit/'Sources/TaktCore/Resources/Surge'
    rows=json.loads((data/'presets.json').read_bytes())
    for row in rows:
        _verify(data,row)
    target=location()
    target.mkdir(exist_ok=True,parents=True,mode=0o700)
    # Verify the exact factory patch set before replacing a working installation.
    with TemporaryDirectory(dir=target) as temp:
        tmp=Path(temp)
        if host is not None:
            from shutil import copy
            copy(host,tmp/'host')
        else:
            subprocess.run(['xcrun','clang++','-std=c++17','-O2',str(Path(__file__).with_name('surge_host.cpp')),
                            '-I',str(framework/'Headers'),str(framework/'libTaktSurge.a'),'-framework','Foundation',
                            '-framework','CoreFoundation','-lsqlite3','-o',str(tmp/'host')],check=True)
        (tmp/'data').write_text(str(data))
        (tmp/'expression-v1').touch()
        names = ['host','data','expression-v1']
        if profiles is not None:
            content = Path(profiles).read_bytes()
            tags = json.loads(content)
            if len(tags)!=len(rows) or not all(patchtags.tags(row,tags) for row in rows):
                raise ValueError('Preset profiles do not match the local bank')
            # A real note detects missing shared libraries and incompatible hosts.
            output = tmp/'note.raw'
            subprocess.run([tmp/'host',data,_verify(data,rows[0]),output],
                           input=b'120 44100 66150 8\n-1 -1 -1 -1 -1 -1 -1 -1\n0 1 69 .8\n22050 1 69 0\n',
                           check=True,timeout=30)
            audio = np.fromfile(output,dtype=np.float32)
            if audio.size!=66150*2 or not np.isfinite(audio).all() or not audio.any():
                raise ValueError('Surge playback test failed')
            (tmp/'profiles-v1.json').write_bytes(content)
            names.append('profiles-v1.json')
        for name in names:
            os.replace(tmp/name,target/name)
        from shutil import rmtree
        rmtree(target/'tuning',ignore_errors=True)  # Measured with the previous host
        acoustic=Path(composer).resolve()/'Resources/AcousticSamples'
        if (acoustic/'acoustic-bank.json').is_file():
            (tmp/'acoustic').write_text(str(acoustic))
            os.replace(tmp/'acoustic',target/'acoustic')
        else:
            (target/'acoustic').unlink(missing_ok=True)
    _bank.cache_clear()
    _calibrate.cache_clear()
    if profiles is None:
        patchtags.build()
    return len(rows)


def _verify(data,row):
    path=(data/row['file']).resolve()
    if not path.is_relative_to(data) or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
        raise ValueError('Changed Surge preset: '+row['id'])
    return path


@lru_cache(maxsize=4)
def _bank(folder):
    if not (folder/'host').is_file() or not (folder/'data').is_file():
        raise FileNotFoundError('Local Surge bank unavailable. See RACK.md or choose another source.')
    data=Path((folder/'data').read_text())
    return data,json.loads((data/'presets.json').read_bytes())


def categories():
    """Category names, the largest first. Each is a search term for find()."""
    return [name for name, _ in Counter(row['category'] for row in _bank(location())[1]).most_common()]


def find(*terms):
    """AND search across name, category, author named macro controls and measured tags."""
    rows=[]
    profiles=patchtags.catalog(location())
    for p in _bank(location())[1]:
        controls=[m['name'] for m in p['macros'] if m['name'].strip()]
        row={k:p[k] for k in ('id','category','name','author')}
        text=' '.join([*row.values(),*controls]).casefold()
        tags=patchtags.tags(p,profiles)
        known=patchtags.words(text+' '+' '.join(tags))
        if all(q.casefold() in text or (w:=patchtags.words(q)) and w<=known for q in terms):
            rows.append(dict(row,controls=controls,tags=tags))
    return rows



def profile(preset):
    """Factory notes and labels. Check a changed performance in Scope."""
    row=Patch(preset,tune=False).row
    profiles=patchtags.catalog(location())
    if not patchtags.tags(row,profiles):
        raise ValueError('Missing or changed profile. Run .venv/bin/python kit/patchtags.py')
    return profiles[row['id']]


def _pitch(audio):
    """Estimate a single repeating period. Reject changing or weakly periodic frames."""
    from scipy.signal import find_peaks, correlate
    # Work on the louder channel. A stereo difference can cancel in a downmix.
    y=audio[:,np.argmax(np.sum(audio**2,axis=0))].astype(float)
    values=[]
    for at in (.08,.19,.30,.41):
        x=y[round(SR*at):round(SR*(at+.16))]
        if len(x)<.15*SR or np.max(abs(x))<max(1e-6,np.max(abs(y))*.035):
            continue
        x=x-x.mean()
        corr=correlate(x,x,method='fft')[len(x)-1:][:SR//38]
        power=np.r_[0.,np.cumsum(x*x)]
        i=np.arange(len(corr))
        corr=2*corr/np.maximum(power[-1]-power[i]+power[len(x)-i],1e-14)
        peaks=find_peaks(corr,height=.88)[0]
        if not len(peaks):
            continue
        lag=next(k for k in peaks if corr[k]>=corr[peaks].max()-.035)
        if lag<SR/2200:
            continue
        a,b,c=corr[lag-1:lag+2]
        lag+=.5*(a-c)/(a-2*b+c)
        # A chord can have a common period far below all its played pitches.
        # Require audible energy at the inferred fundamental itself.
        freq=SR/lag
        spec=abs(np.fft.rfft(np.hanning(len(x))*x,SR))
        if spec[round(freq)]<.18*spec.max():
            continue
        values.append(6900+1200*np.log2(freq/440))
    if len(values)>=3 and np.ptp(values)<20:
        return float(np.median(values))


@lru_cache(maxsize=512)
def _calibrate(folder, digest, preset, macros, voices):
    """Measure once per installation. Random phases could otherwise retune a saved song slightly."""
    note = hashlib.sha256(repr((digest,macros,voices)).encode()).hexdigest()[:24]
    file = folder/'tuning'/(note+'.json')
    try:
        c,b,a,status = json.loads(file.read_text())
        return c,b,a,status
    except (OSError,ValueError):
        pass
    result = _measure_tuning(folder,digest,preset,macros,voices)
    try:
        file.parent.mkdir(exist_ok=True)
        draft = file.with_name(f'{note}.{os.getpid()}')
        draft.write_text(json.dumps(result))
        os.replace(draft,file)
    except OSError:
        pass  # A shared bank can be read-only.
    return result


def _measure_tuning(folder, digest, preset, macros, voices):
    # One constant per patch keeps its octave, bends, vibrato, timing and FX intact.
    player=Patch(preset,voices=voices,tune=False)
    player.values=list(macros)
    def measure(cents):
        offsets=[]
        for key in (48,55,62):
            x=player._play([(0,1,key,.82)],round(.63*SR),120,SR,cents)
            pitch=_pitch(x)
            if pitch is None:
                return None
            offsets.append((pitch-100*key+600)%1200-600)
        if np.ptp(offsets)<=15:
            return round(float(np.median(offsets)),2)
    before=measure(0)
    if before is None or abs(before)>550:
        return 0.,before,None,'uncertain'
    if abs(before)<6:
        return 0.,before,before,'in tune'
    if not (folder/'expression-v1').is_file():
        return 0.,before,None,'reinstall host for tuning'
    after=measure(-before)
    if after is not None and abs(after)<min(8,abs(before)*.6):
        return -before,before,after,'corrected'
    return 0.,before,after,'unverified, original retained'


_LOUD=set()  # Parts told about once per script


class Patch:
    modes = ('poly',)  # The patch controls its own voicing and portamento.

    def __init__(self,preset,*,macros=None,voices=8,tune=True):
        self.folder=location()
        self.data,rows=_bank(self.folder)
        found=[p for p in rows if preset in (p['id'],p['name'])]
        if len(found)!=1:
            raise ValueError('Pass the unique preset id from surge.find()')
        if type(voices)!=int or not 1<=voices<=16:
            raise ValueError('Use 1–16 voices')
        self.row=found[0]
        self.voices=voices
        self.values=[-1.]*8
        names=[m['name'] for m in self.row['macros']]
        for key,value in (macros or {}).items():
            index=names.index(key) if isinstance(key,str) and key and names.count(key)==1 else key
            if type(index)!=int or not 0<=index<8 or not 0<=value<=1:
                raise ValueError('Use a unique macro name or zero-based index and a value from 0 to 1')
            self.values[index]=float(value)

        self.tune=tune

    def tuning(self):
        if not self.tune:
            return dict(cents=0.,status='original')
        c,b,a,status=_calibrate(self.folder,self.row['sha256'],self.row['id'],tuple(self.values),self.voices)
        return dict(cents=c,before=b,trial=a,status=status)

    def identity(self):
        return dict(provider='surge',id=self.row['id'],name=self.row['name'],
                    sha256=self.row['sha256'],voices=self.voices,macros=self.values.copy(),tuning=self.tuning())

    def cache_key(self):
        """Everything that shapes the audio besides the notes."""
        return ('surge',str(self.folder),self.row['sha256'],tuple(self.values),self.voices,self.tuning()['cents'])

    def __call__(self,hz,seconds,sr):
        key=round(69+12*math.log2(hz/440))
        stop=max(1,round(seconds*sr))
        return self._play([(0,1,key,.8),(stop,1,key,0)],stop+sr,120,sr)

    def _play(self,events,length,bpm,rate,cents=None):
        if cents is None:
            cents=self.tuning()['cents']
        file=_verify(self.data,self.row)
        text=[(bpm,rate,length,self.voices),self.values,*events]
        with TemporaryDirectory() as temp:
            out=Path(temp)/'render.raw'
            subprocess.run([self.folder/'host',self.data,file,out,*([str(cents)] if cents else [])],input=''.join(
                ' '.join(map(str,line))+'\n' for line in text),text=True,
                stdout=subprocess.DEVNULL,check=True,timeout=max(30,4*length/rate))
            audio=np.fromfile(out,dtype=np.float32).reshape(-1,2)
        if len(audio)!=length or not np.isfinite(audio).all():
            raise ValueError('Invalid Surge output')
        return audio

    def check_note(self,part,beat,key,gain):
        if gain<0:
            raise ValueError(f'{part} at beat {beat:g}: gain {gain:g} is below 0')
        if gain>1 and part not in _LOUD:
            _LOUD.add(part)
            print(f'[Surge] {part}: gain above 1 plays as velocity 1, the hardest this synth can play. '
                  f's[{part!r}].set(gain_db=...) makes the part louder',file=sys.stderr)
        if not 0<=key<=127 or key!=int(key):
            raise ValueError(f'{part} at beat {beat:g}: Surge needs a whole MIDI key from 0 to 127, got {key:g}')

    def render_lane(self,song,notes,length,mode):
        # Direct edits to the score can bypass the earlier checks.
        if mode not in self.modes:
            raise ValueError('Use poly on the strip. Surge controls its own voicing and portamento.')
        events=[]
        pans={}
        for i,n in enumerate(notes,1):
            start=song.frames(n.beat)
            if start>=length or n.gain==0:
                continue
            self.check_note(n.part,n.beat,n.key,n.gain)
            if start<0:
                raise ValueError(f'{n.part} at beat {n.beat:g}: Surge cannot start before beat 0. Move the pickup later')
            end=max(start+1,song.frames(n.beat+n.duration))
            events.append((start,i,int(n.key),min(1.,float(n.gain))))
            pans.setdefault(start,[]).append(n.pan)
            if end<length:
                events.append((end,i,int(n.key),0))
        if not events:
            return np.zeros((length,2),dtype=np.float32)
        # Release before a same-frame retrigger. All voices share a stereo
        # output, so pan follows each onset group with a short smoothing ramp.
        events.sort(key=lambda x:(x[0],x[3]!=0))
        x=self._play(events,length,song.bpm,SR)
        last=0.
        starts=sorted(pans)
        for a,b in zip(starts,starts[1:]+[length]):
            value=float(np.clip(np.mean(pans[a]),-1,1))
            size=min(128,b-a)
            p=np.linspace(last,value,size)
            x[a:a+size]*=np.sqrt(np.column_stack([1-p,1+p]))
            x[a+size:b]*=np.sqrt([1-value,1+value])
            last=value
        return x


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='install':
        print(install(sys.argv[2]),'verified presets')
    else:
        print(categories())
