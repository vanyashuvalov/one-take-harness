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
from music import SR


def location():
    return Path(os.environ.get('ONE_TAKE_SURGE',Path(__file__).resolve().parents[1]/'.surge')).resolve()


def install(composer):
    kit=Path(composer).resolve()/'Packages/TaktKit'
    framework=kit/'TaktSurge.xcframework/macos-arm64'
    data=kit/'Sources/TaktCore/Resources/Surge'
    rows=json.loads((data/'presets.json').read_bytes())
    for row in rows:
        _verify(data,row)
    target=location()
    target.mkdir(exist_ok=True,parents=True,mode=0o700)
    # Build locally from the user's existing checkout. Publish a complete pair
    # of paths only after a successful link and a bank integrity check.
    with TemporaryDirectory(dir=target) as temp:
        tmp=Path(temp)
        subprocess.run(['xcrun','clang++','-std=c++17','-O2',str(Path(__file__).with_name('surge_host.cpp')),
                        '-I',str(framework/'Headers'),str(framework/'libTaktSurge.a'),'-framework','Foundation',
                        '-framework','CoreFoundation','-lsqlite3','-o',str(tmp/'host')],check=True)
        (tmp/'data').write_text(str(data))
        for name in ('host','data'):
            os.replace(tmp/name,target/name)
    _bank.cache_clear()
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
    return dict(Counter(row['category'] for row in _bank(location())[1]))


def find(*terms):
    """AND search across name, category, author and named macro controls."""
    rows=[]
    for p in _bank(location())[1]:
        controls=[m['name'] for m in p['macros'] if m['name'].strip()]
        row={k:p[k] for k in ('id','category','name','author')}
        text=' '.join([*row.values(),*controls]).casefold()
        if all(q.casefold() in text for q in terms):
            rows.append(dict(row,controls=controls))
    return rows


class Patch:
    def __init__(self,preset,*,macros=None,voices=8):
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

    def identity(self):
        return dict(provider='surge',id=self.row['id'],name=self.row['name'],
                    sha256=self.row['sha256'],voices=self.voices,macros=self.values.copy())

    def __call__(self,hz,seconds,sr):
        key=round(69+12*math.log2(hz/440))
        stop=max(1,round(seconds*sr))
        return self._play([(0,1,key,.8),(stop,1,key,0)],stop+sr,120,sr)

    def _play(self,events,length,bpm,rate):
        file=_verify(self.data,self.row)
        text=[(bpm,rate,length,self.voices),self.values,*events]
        with TemporaryDirectory() as temp:
            out=Path(temp)/'render.raw'
            subprocess.run([self.folder/'host',self.data,file,out],input=''.join(
                ' '.join(map(str,line))+'\n' for line in text),text=True,
                stdout=subprocess.DEVNULL,check=True,timeout=max(30,4*length/rate))
            audio=np.fromfile(out,dtype=np.float32).reshape(-1,2)
        if len(audio)!=length or not np.isfinite(audio).all():
            raise ValueError('Invalid Surge output')
        return audio

    def render_lane(self,song,notes,length,mode):
        if mode!='poly':
            raise ValueError('Use poly on the strip. Surge controls its own voicing and portamento.')
        events=[]
        pans={}
        for i,n in enumerate(notes,1):
            start=song.frames(n.beat)
            if start>=length or n.gain==0:
                continue
            if start<0 or not 0<=n.key<=127 or n.key!=int(n.key) or not 0<n.gain<=1:
                raise ValueError('Surge expects nonnegative times, whole MIDI keys and velocities 0–1')
            end=max(start+1,song.frames(n.beat+n.duration))
            events.append((start,i,int(n.key),float(n.gain)))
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
