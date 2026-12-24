"""Offline four-source estimates. Optional, locally provisioned HTDemucs ONNX graph."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import sys

import numpy as np
from scipy.fft import rfft, irfft
from scipy.signal.windows import hann
import soundfile as sf

MODEL='abaac48bc8fd55fa672268c8f13228b9b00f52f0c4cd10945048982eca4643bc'
NAMES=('drums','bass','other','vocals')
RATE=44100
SIZE=343980
HOP=1024
WIN=hann(4096,sym=False).astype('f')
COUNT=336


def weights():
    if custom:=os.getenv('ONE_TAKE_DEMUCS'):
        return Path(custom)
    for base in sys.path:
        if base and Path(base).name in ('deps','site-packages'):
            path=Path(base)/'one_take_models'/'htdemucs.onnx'
            if path.is_file():
                return path
    path=Path(sys.prefix)/'htdemucs.onnx'  # Beside the packages, so no variable is needed.
    return path if path.is_file() else None


def transform(mix):
    # The graph consumes centered 4096-sample Hann frames without Nyquist.
    # The first retained frame is centered 512 samples into the original chunk.
    padded=np.pad(mix,((0,0),(1536,1536+COUNT*HOP-SIZE)),mode='reflect')
    frames=np.lib.stride_tricks.sliding_window_view(padded,4096,axis=-1)[:,::HOP][:,:COUNT]
    z=rfft(frames*WIN,norm='ortho')[:,:,:-1]
    return np.stack([z.real,z.imag],axis=1).reshape(1,4,COUNT,2048).swapaxes(-1,-2).copy()


def inverse(spec):
    z=(spec[...,::2,:,:]+1j*spec[...,1::2,:,:]).swapaxes(-1,-2)
    frames=irfft(z,n=4096,norm='ortho')*WIN
    # Four overlapping periodic Hann windows have squared sum 1.5. Missing
    # outer frames are zero in this export. Context is recovered across chunks.
    out=np.zeros((*frames.shape[:-2],(COUNT+3)*HOP),dtype='f')
    lanes=out.reshape(*out.shape[:-1],-1,HOP)
    for i,block in enumerate(np.split(frames,4,axis=-1)):
        lanes[...,i:i+COUNT,:]+=block
    return out[...,1536:1536+SIZE]/1.5


def separate(wav,folder,model):
    import onnxruntime as ort
    with model.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=MODEL:
            raise ValueError('Unknown separation model checksum')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=min(4,os.cpu_count() or 1)
    engine=ort.InferenceSession(str(model),opts,providers=['CPUExecutionProvider'])
    with ExitStack() as stack:
        src=stack.enter_context(sf.SoundFile(wav))
        if src.samplerate!=RATE or src.channels!=2 or not len(src):
            raise ValueError('Decode to 44100 Hz stereo first')
        total=len(src)
        avg=power=energy=0.
        for block in src.blocks(blocksize=RATE):
            mid=block.mean(axis=1)
            avg+=mid.sum()/total
            power+=mid@mid/total
            energy+=np.square(block).mean()*len(block)/total
        gain=max(np.sqrt(max(0.,power-avg**2)),.01*np.sqrt(energy))
        if not np.isfinite(gain) or gain<1e-8:
            raise ValueError('No usable input')
        streams=[stack.enter_context(sf.SoundFile(folder/(n+'.wav'),'x',RATE,2,subtype='PCM_16')) for n in NAMES]
        overlap=SIZE//4
        ramp=np.linspace(0,1,overlap,dtype='f')
        pending=None
        for start in range(0,total,SIZE-overlap):
            length=min(total-start,SIZE)
            # Supply actual left context to the last short block, preserving source time.
            left=min(start,(SIZE-length)//2)
            src.seek(start-left)
            x=src.read(length+left,dtype='float32').T
            chunk=np.zeros((2,SIZE),dtype='f')
            chunk[:,:x.shape[1]]=(x-avg)/gain
            spec,wave=engine.run(['spec','wav'],{'mix':chunk[None],'mag':transform(chunk)})
            raw=(inverse(spec[0])+wave[0])[...,left:left+length]*gain+avg
            if not np.isfinite(raw).all() or raw.shape!=(4,2,length):
                raise ValueError('Invalid separation output')
            if pending is not None:
                raw[...,:overlap]=raw[...,:overlap]*ramp+pending*(1-ramp)
            last=start+length==total
            stop=length if last else length-overlap
            for stream,stem in zip(streams,raw):
                stream.write(stem[:,:stop].T)
            if last:
                break
            pending=raw[...,stop:].copy()
        if not all(f.tell()==total for f in streams):
            raise ValueError('Mismatched source length')
