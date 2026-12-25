"""Search hints measured on factory settings. Never rate or modify a patch."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from tempfile import NamedTemporaryFile

import numpy as np
from music import SR


def measure(audio):
    # Measure channels before summing power so phase differences cannot hide partials.
    x=np.asarray(audio,dtype=float)
    env=np.sqrt(np.mean(x.reshape(-1,SR//100,2)**2,axis=(1,2)))
    peak=env.max()
    if peak<1e-6:
        return None
    env/=peak
    onset=np.flatnonzero(env>=.5)[0]
    frames=x[:SR].reshape(20,-1,2)
    power=np.sum(abs(np.fft.rfft(frames*np.hanning(frames.shape[1])[None,:,None],axis=1))**2,axis=2)
    total=power.sum(1)
    active=total>total.max()*.01
    if not active.any():
        return None
    spectra=power[active]/total[active,None]
    centroid=np.mean(spectra@np.arange(power.shape[1])*20)
    # Remove level and pan before measuring stereo disagreement.
    l,r=x.T
    corr=np.sum(l*r)/max(np.sqrt(np.sum(l*l)*np.sum(r*r)),1e-20)
    if min(np.sum(l*l),np.sum(r*r))<.01*max(np.sum(l*l),np.sum(r*r)):
        corr=1
    return dict(rise_ms=int(onset*10),held_pct=round(float(np.median(env[75:99]))*100,2),
                tail_ms=int(max(0,np.flatnonzero(env>.05)[-1]-99)*10),
                centroid_hz=round(float(centroid)),correlation=round(float(corr),3),
                top3_pct=round(float(np.mean(np.sort(spectra)[:,-3:].sum(1)))*100,2),
                change=round(float(np.median(np.abs(np.diff(spectra,axis=0)).sum(1))),3) if len(spectra)>1 else None)


def probe(row):
    import surge
    p=surge.Patch(row['id'],tune=False)
    notes=(36,48) if row['category']=='Bass' else (48,67)
    measurements={}
    for key in notes:
        # One second held, then one second of release. No normalization or inserts.
        x=p._play([(0,1,key,.8),(SR,1,key,0)],2*SR,120,SR)
        measurements[str(key)]=measure(x)
    return row['id'],dict(sha256=row['sha256'],notes=measurements,tags=describe(measurements))


def build():
    import surge
    folder=surge.location()
    with ThreadPoolExecutor(3) as pool:
        rows=dict(pool.map(probe,surge._bank(folder)[1]))
    # A failed probe must never expose a partial catalog.
    with NamedTemporaryFile('w',dir=folder,delete=False) as f:
        json.dump(rows,f,allow_nan=False)
    os.replace(f.name,folder/'profiles-v1.json')
    return len(rows)


_TRAITS=(('rise_ms',20,110,('immediate','rounded','swelling')),
         ('held_pct',30,65,('decaying','fading','sustained')),
         ('tail_ms',100,700,('tight','lingering','trailing')),
         ('centroid_hz',320,900,('dark','midrange','bright')),
         ('correlation',.6,.96,('wide','stereo','narrow')),
         ('top3_pct',48,80,('dense','balanced-peaks','focused')),
         ('change',.16,.59,('steady','shifting','animated')))
TAGS=[t for *_,labels in _TRAITS for t in labels]+['register-sensitive']


def describe(notes):
    # Broad traits are retrieval hints. Keep register disagreement visible and
    # avoid inferring instruments, genres or production techniques from spectra.
    tags=[]
    for key,low,high,labels in _TRAITS:
        values=[m[key] for m in notes.values() if m and m[key] is not None]
        if not values:
            continue
        if min(values)<=low and max(values)>=high:
            tags.append('register-sensitive')
            continue
        value=np.mean(values)
        tags.append(labels[0 if value<=low else 2 if value>=high else 1])
    return list(dict.fromkeys(tags))


def words(text):
    """The literal words of a name or a question. Only a plural s is ignored. Meaning is the reader's job."""
    return {w.removesuffix('s') for w in re.findall('[a-z]+|[0-9]+',text.lower())}


def catalog(folder):
    path=folder/'profiles-v1.json'
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_bytes())
    except (OSError,ValueError):
        return {}  # The optional lookup must not block ordinary patch playback.


def tags(row,profiles):
    record=profiles.get(row['id'],{})
    if record.get('sha256')!=row['sha256']:
        return []
    return record.get('tags',[])


if __name__=='__main__':
    print(build(),'patches measured')
