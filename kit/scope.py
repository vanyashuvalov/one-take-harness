"""Visual inspection for one-shots, stems and mixes. All time arguments are seconds."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pyloudnorm import Meter
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont
from scipy.signal import correlate, find_peaks

WIDTH = 820
# Bound the image and FFT buffers, never the number of inputs to a comparison.
ROWS_PER_PAGE = 6
INK, MUTED, MINT = '#edf2fb', '#a4afc5', '#67e2c1'


def db(x):
    return round(float(20*np.log10(max(1e-8, x))), 2) if x > 0 else None


def channel_match(x, sr):
    """Describe level bias separately from shared waveform shape."""
    if x.shape[1]!=2 or len(x)<2:
        return None
    left,right = x.astype(float).T
    l,r = np.linalg.norm(left),np.linalg.norm(right)
    if min(l,r)==0:
        return None
    result = dict(right_minus_left_db=round(float(20*np.log10(r/l)),2))
    # A periodic note can match at several offsets. Report a local fit only,
    # never infer a physical delay or perceived width from its best lag.
    left -= left.mean()
    right -= right.mean()
    scale = np.linalg.norm(left)*np.linalg.norm(right)
    if not scale:
        return result
    radius = round(.0005*sr)
    mid = len(x)-1
    result.update(zero_corr=round(float(np.dot(right,left)/scale),4))
    # Avoid full-track FFT allocations. Zoom for timing on long material.
    if len(x)<round(.01*sr) or len(x)>10*sr:
        return result
    fit = correlate(right,left)[mid-radius:mid+radius+1]/scale
    k = int(np.argmax(abs(fit)))
    result.update(fit_samples=k-radius,fit_corr=round(float(fit[k]),4))
    return result


def _window(f, start, end):
    sr = f.samplerate
    i = round(start*sr)
    j = len(f) if end is None else min(len(f), round(end*sr))
    if not 0 <= i < j or f.channels not in (1, 2):
        raise ValueError('Select a nonempty mono or stereo interval')
    return sr, i, j


def analyze(path, start=0, end=None):
    with sf.SoundFile(path) as f:
        sr, i, j = _window(f, start, end)
        f.seek(i)
        x = f.read(j-i, dtype='float32', always_2d=True)
    if not np.isfinite(x).all():
        raise ValueError('Invalid audio')
    # Use channel energy throughout. Opposite polarities can vanish in a mono sum.
    power = np.mean(x.astype(float)**2, axis=1)
    peak = np.max(abs(x))
    rms = np.sqrt(power.mean())
    block = max(1, round(sr*.001))
    env = np.sqrt(np.add.reduceat(power, np.arange(0,len(x),block))/block)
    onset = int(np.argmax(env >= env.max()*.03162))*block
    elapsed = np.cumsum(power)
    def quantile(q):
        if not rms:
            return None
        return round(1000*int(np.searchsorted(elapsed, elapsed[-1]*q))/sr, 2)
    # Bounded batches keep long mixes inspectable. Pad both edges to retain the first impulse.
    n = 2048
    padded = np.pad(x, ((n//2,n//2),(0,0)))
    frames = np.lib.stride_tricks.sliding_window_view(padded, n, axis=0)
    hop = min(n//4, max(1, len(x)//WIDTH))
    offsets = np.arange(0,len(x),hop)
    window = np.hanning(n)
    spec = np.zeros((n//2+1, WIDTH))
    avg = np.zeros(n//2+1)
    for batch in range(0,len(offsets),256):
        t = offsets[batch:batch+256]
        a = np.fft.rfft(frames[t]*window, axis=-1)*2/window.sum()
        p = np.mean(abs(a)**2,axis=1)
        avg += p.sum(axis=0)
        np.maximum.at(spec.T, t*WIDTH//len(x), p)
    avg /= len(offsets)
    if len(x)<WIDTH:
        spec = spec[:,(np.arange(WIDTH)*len(x)//WIDTH)*WIDTH//len(x)]
    hz = np.fft.rfftfreq(n, 1/sr)
    peaks = find_peaks(avg)[0]
    strong = sorted(peaks, key=avg.__getitem__, reverse=True)[:3]
    split = onset+round(.08*sr)
    stereo = dict(full=channel_match(x,sr),first_80ms=channel_match(x[onset:split],sr),
                  after_80ms=channel_match(x[split:],sr))
    corr = (stereo['full'] or {}).get('zero_corr')
    meta = dict(file=Path(path).name, start_s=i/sr, duration_s=len(x)/sr, rate=sr,
                channels=x.shape[1], peak_dbfs=db(peak), rms_dbfs=db(rms), lr_correlation=corr, stereo=stereo,
                onset_ms=round(onset*1000/sr,2) if rms else None,
                envelope_peak_ms=round(int(env.argmax())*block*1000/sr,2) if rms else None,
                energy_05_ms=quantile(.05), energy_95_ms=quantile(.95),
                power_centroid_hz=round(float(hz@avg/avg.sum())) if rms else None,
                above_4k_pct=round(float(100*avg[hz>=4000].sum()/avg.sum()),2) if rms and sr>8000 else None,
                **_low(x, sr, onset, [float(hz[k]) for k in strong]))
    return meta, x, onset, hz, spec, avg


def _profile_strip(d, label, y, p):
    """The streaming measurements cover the entire file, even for a short plot."""
    d.rectangle((24,y,1236,y+61),fill='#1b2232')
    duration = p['intervals'][-1]['end_s']
    label(36,y+9,f'Full file    {duration:.3f} s',15,INK,183)
    stereo = p['stereo']
    match = {True:'yes', False:'no', None:'n/a'}
    flag = 'Mono' if stereo is None else 'L/R gain only    '+match[stereo['same_up_to_gain']]
    label(36,y+34,flag,14,MUTED)
    for x, key in zip((234,358,482), ('onset','attack','tail')):
        ms = p[key+'_ms']
        label(x,y+9,key.capitalize(),14,MUTED)
        label(x,y+33,'n/a' if ms is None else f'{ms} ms',15,MINT,118)
    # Sum the profile's power fractions, never the displayed, peak-fitted FFT bins.
    bands = [('0-80 Hz', ('0-80',)), ('80-250 Hz', ('80-250',)),
             ('250 Hz-1 kHz', ('250-500','500-1000')), ('1-4 kHz', ('1000-2000','2000-4000')),
             ('4 kHz+', ('4000-8000','8000+'))]
    for j, (caption, names) in enumerate(bands):
        x = 620+122*j
        fraction = sum(p['band_energy'][name] for name in names)
        label(x,y+9,caption,14,MUTED)
        label(x,y+33,'n/a' if p['silent'] else f'{100*fraction:.1f}%',15)
        d.line((x+58,y+42,x+103,y+42),fill='#364156',width=5)
        pixels = round(46*fraction)
        if pixels:
            d.line((x+58,y+42,x+57+pixels,y+42),fill=MINT,width=5)


def draw(rows, fit=False, *, axes=None, offset=0, page=''):
    rich = all(isinstance(row[0].get('profile'), dict) for row in rows)
    stride = 438 if rich else 378
    image = Image.new('RGB',(1260,(94 if rich else 82)+stride*len(rows)),'#10141e')
    d = ImageDraw.Draw(image)
    def label(x,y,text,size=15,color=INK,limit=None):
        text = str(text)
        # The bundled Latin font cannot display Cyrillic sample names.
        face = None
        if not text.isascii():
            face = next((path for path in ('/System/Library/Fonts/Supplemental/Arial.ttf',
                        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf') if Path(path).is_file()), None)
        while True:
            font = ImageFont.truetype(face,size) if face else ImageFont.load_default(size=size)
            if not limit or size <= 9 or d.textlength(text,font=font) <= limit:
                break
            size -= 1
        d.text((x,y),text,font=font,fill=color)
    def wave(x,y,w,h,a,span):
        d.rectangle((x,y,x+w-1,y+h),fill='#1b2232')
        edges = np.linspace(0,span,w+1).astype(int)
        for k in range(a.shape[1]):
            center = y+h*(k+.5)/a.shape[1]
            scale = h/(2*a.shape[1])
            d.line((x,center,x+w-1,center),fill='#364156')
            for col,(l,r) in enumerate(zip(edges,edges[1:])):
                if l >= len(a):
                    break
                v = a[l:max(l+1,r),k]
                d.line((x+col,center-scale*v.max(),x+col,center-scale*v.min()),fill=[MINT,'#8eacff'][k])
    duration, ceiling = axes or (max(row[0]['duration_s'] for row in rows),
                                 max(row[3][-1] for row in rows))
    grid = np.geomspace(ceiling,40,166)
    label(24,17,'ONE TAKE    /    SCOPE'+page,22,INK,273)
    shared = 1
    if rich:
        # A float recording may exceed digital full scale. Preserve level ratios
        # without drawing out of bounds or changing the measured dBFS values.
        if not fit:
            shared = 1/max(1, *(float(np.max(abs(row[1]))) for row in rows))
        scale = 'peak fit per window' if fit else f'shared gain {20*np.log10(shared):+.2f} dB'
        label(301,20,f'Wave + FFT 2048   /   {scale}      Attack zoom   /   peak fit',15)
        label(24,48,'Levels measured before display gain. Axis in file seconds. Window times in ms from its start. Full file shows timing and band energy.',14,MUTED)
        label(964,40,'-90',13,MUTED)
        label(1042,40,'Display dBFS',13,MUTED)
        label(1213,40,'0',13,MUTED)
    else:
        label(310,21,('Peak-fit per row' if fit else 'Original levels')+'    /    L + R    /    FFT 2048    /    -90 to 0 dBFS',15,MUTED)
    colors = np.array([[19,23,39],[48,47,95],[113,70,154],[214,94,113],[255,184,99],[255,250,199]])
    ramp = np.stack([np.interp(np.linspace(0,5,256),np.arange(6),c) for c in colors.T],1).astype('uint8')
    image.paste(Image.fromarray(np.tile(ramp,(11,1,1))),(964,25))
    def fmt(v):
        return 'n/a' if v is None else str(v)
    for idx,(m,a,onset,hz,spec,avg) in enumerate(rows):
        y = (79 if rich else 65)+stride*idx
        sr = m['rate']
        label(24,y,f"{offset+idx+1:02}   {m.get('part',m['file'])[:37]}",18,INK,402)
        bias = (m['stereo']['full'] or {}).get('right_minus_left_db')
        label(439,y+2,"Peak "+fmt(m['peak_dbfs'])+"   RMS "+fmt(m['rms_dbfs'])+" dBFS    R-L "+fmt(bias)+" dB    corr "+fmt(m['lr_correlation']),14,MUTED,480 if rich else None)
        label(932,y+2,('Window    ' if rich else '')+f"{m['duration_s']:.3f} s     /     {sr} Hz",15,MINT)
        gain = 1/max(float(np.max(abs(a))),1e-12) if fit else shared
        spec, avg = spec*gain**2, avg*gain**2
        wave(76,y+33,WIDTH,89,a*gain,round(duration*sr))
        # Fit the local attack separately so low-level transients stay visible.
        hit = a[onset:onset+round(.08*sr)]
        wave(932,y+33,288,89,hit/max(float(np.max(abs(hit))),1e-12),round(.08*sr))
        if rich:
            label(12,y+65,'Window',14,MUTED)
            label(24,y+129,'s',13,MUTED)
            zoom = f"onset {m['onset_ms']} ms" if m['onset_ms'] is not None else 'no onset'
            label(932,y+130,'Attack   /   80 ms   /   '+zoom,15,MUTED,300)
        else:
            label(24,y+65,'Full',14,MUTED)
            label(932,y+130,'80 ms fitted  ·  onset '+fmt(m['onset_ms'])+' ms',15,MUTED)
        for k in range(5):
            stamp = f"{m['start_s']+duration*k/4:.3f}"
            if rich:
                t = 76+(WIDTH-1)*k/4
                d.line((t,y+123,t,y+127),fill=MUTED)
                label(t-d.textlength(stamp,font=ImageFont.load_default(size=13))/2,y+129,stamp,13,MUTED)
            else:
                label(76+k*200,y+129,stamp,13,MUTED)
        # Pool frequency bins so narrow high resonances survive downsampling.
        pix = np.zeros((len(grid),WIDTH))
        band = np.clip(np.searchsorted(-grid,-hz),0,len(grid)-1)
        np.maximum.at(pix,band,spec)
        nearest = np.minimum(len(hz)-1,np.round(grid/hz[1]).astype(int))
        empty = np.bincount(band,minlength=len(grid))==0
        pix[empty] = spec[nearest[empty]]
        pix[grid>hz[-1]]=0
        heat = ramp[np.clip((10*np.log10(pix+1e-12)+90)*255/90,0,255).astype(int)]
        if rich:
            # On the shared log axis, bins above this file's Nyquist have no data.
            heat[grid>hz[-1]] = (16,20,30)
        # Share the time axis even when the candidates have unequal lengths.
        width = max(1,round(WIDTH*m['duration_s']/duration))
        image.paste(Image.fromarray(heat).resize((width,len(grid))),(76,y+158))
        for f in (40,100,500,1000,4000,10000,20000):
            if f<=ceiling:
                label(12 if rich else 18,y+150+int(165*np.log(ceiling/f)/np.log(ceiling/40)),
                      f'{f} Hz' if rich else f,13,MUTED)
        label(932,y+160,'Mean spectrum   /   log Hz'+('   /   dBFS' if rich else ''),15)
        for level in [0,-30,-60,-90]:
            yy=y+187-level
            d.line((932,yy,1220,yy),fill='#30384c')
            label(1225,yy-7,level,11,MUTED)
        valid = hz>=40
        xx = 932+288*np.log(hz[valid]/40)/np.log(ceiling/40)
        yy = y+187-np.clip(10*np.log10(avg[valid]+1e-12),-90,0)
        d.line(list(zip(xx,yy)),fill=MINT,width=2)
        for f in (40,200,1000,5000,20000):
            if f<=ceiling:
                x = 932+288*np.log(f/40)/np.log(ceiling/40)
                half = d.textlength(str(f),font=ImageFont.load_default(size=12))/2 if rich else 10
                label(x-half,y+283,f,12,MUTED)
        # The display FFT and the streaming profile use different windows. For
        # a complete file use the same statistics on screen and in its card.
        stats = m
        if rich:
            p = m['profile']
            if not m['start_s'] and m['duration_s'] == p['intervals'][-1]['end_s']:
                high = sum(p['band_energy'][b] for b in ('4000-8000','8000+'))
                stats = dict(p, power_centroid_hz=p['centroid_hz'],
                             above_4k_pct=None if p['silent'] else round(100*high,2))
        label(76,y+337,'Energy 5-95%    '+fmt(stats['energy_05_ms'])+' - '+fmt(stats['energy_95_ms'])+' ms     /     Power centroid    '+fmt(stats['power_centroid_hz'])+' Hz     /     Above 4 kHz    '+fmt(stats['above_4k_pct'])+'%',15,MUTED if rich else INK,840 if rich else None)
        peaks = ', '.join(map(str,m['spectral_peaks_hz']))
        label(932,y+337,'Peaks    '+(peaks+' Hz' if peaks or not rich else 'n/a'),14,MINT)
        if rich:
            _profile_strip(d,label,y+363,m['profile'])
        else:
            d.line((24,y+364,1236,y+364),fill='#30384c')
    return image


def inspect_audio(paths, out='scope', start=0, end=None, fit=False, *, labels=None):
    """One ordered report. Each row names its PNG page relative to the JSON."""
    from soundbox import active
    paths = list(paths)
    box = active()
    if box:
        with box.operation('scope.inspect', count=len(paths), start=start, end=end):
            return _inspect(paths, out, start, end, fit, box, labels)
    return _inspect(paths, out, start, end, fit, None, labels)


def _inspect(paths, out, start, end, fit, box, labels):
    if not paths:
        raise ValueError('Select at least one audio file')
    if labels is not None and len(labels)!=len(paths):
        raise ValueError('Supply one label per file')
    data = Path(str(out)+'.json')
    pages = [Path(str(out)+('.png' if not i else f'-{i+1}.png'))
             for i in range((len(paths)+ROWS_PER_PAGE-1)//ROWS_PER_PAGE)]
    # Check every page for source aliases once, including hard links.
    def identity(path):
        stat = Path(path).stat()
        return stat.st_dev,stat.st_ino
    originals = {identity(p) for p in paths}
    for dest in (*pages,data):
        if dest.is_symlink() or (dest.exists() and identity(dest) in originals):
            raise ValueError('Output must be separate from source audio')
    sources = [box.path(p) if box and Path(p).suffix.lower() in ('.m4a','.mp3','.ogg','.opus')
               else p for p in paths]
    # Shared axes keep different lengths and rates comparable across page breaks.
    axes = None
    if len(pages)>1:
        duration = ceiling = 0
        for src in sources:
            with sf.SoundFile(src) as f:
                sr, i, j = _window(f,start,end)
            duration, ceiling = max(duration,(j-i)/sr), max(ceiling,sr/2)
        axes = duration, ceiling
    meta = []
    data.parent.mkdir(parents=True,exist_ok=True)
    # A bad late input must not replace the first pages of a previous report.
    with TemporaryDirectory(dir=data.parent) as tmp:
        for number,png in enumerate(pages,1):
            offset = (number-1)*ROWS_PER_PAGE
            rows = []
            for k,src in enumerate(sources[offset:offset+ROWS_PER_PAGE],offset):
                row = analyze(src,start,end)
                row[0].update(file=Path(paths[k]).name, plot=png.name, **_balance(row))
                if labels is not None:
                    row[0]['part'] = str(labels[k])
                rows.append(row)
                meta.append(row[0])
            page = f'   {number}/{len(pages)}' if len(pages)>1 else ''
            draw(rows,fit,axes=axes,offset=offset,page=page).save(Path(tmp)/png.name)
        (Path(tmp)/data.name).write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n')
        for dest in (*pages,data):
            (Path(tmp)/dest.name).replace(dest)
    return meta


def _balance(row):
    """What a mix decision needs: loudness and where the energy sits."""
    meta, x, _, hz, _, avg = row
    if meta['rms_dbfs'] is None:
        return dict(lufs=None, bands_pct=None)
    loud = Meter(meta['rate']).integrated_loudness(x) if len(x) > .4*meta['rate'] else -np.inf
    part = np.bincount(np.searchsorted((80, 250, 1000, 4000), hz, side='right'), weights=avg, minlength=5)/avg.sum()
    return dict(lufs=round(float(loud), 1) if np.isfinite(loud) else None, bands_pct='/'.join(f'{100*v:.0f}' for v in part))


_NOTES = 'C C# D Eb E F F# G Ab A Bb B'.split()


def _low(x, sr, onset, peaks):
    """The plot's FFT is 20 Hz coarse, two semitones at 40 Hz. Measure low peaks on a longer window.

    steady_note names a low tone that holds its pitch, so a bass sample can be given its root."""
    def near(at, seconds, hz):
        y = x[at:at+round(seconds*sr)].astype(float)
        if len(y) < sr*.08:
            return None
        n = max(1 << 17, 2*len(y))
        power = np.sum(np.abs(np.fft.rfft(y*np.hanning(len(y))[:, None], n, axis=0))**2, axis=1)
        f = np.fft.rfftfreq(n, 1/sr)
        wide = sr/2048
        band = np.flatnonzero((f >= max(20, hz-wide)) & (f <= hz+wide))
        k = band[power[band].argmax()]
        a, b, c = np.log(power[k-1:k+2]+1e-30)
        return float(f[k]+(.5*(a-c)/(a-2*b+c) if a-2*b+c else 0)*f[1])
    fine = [(near(onset, 1, hz) or hz) if 20 < hz < 500 else hz for hz in peaks]
    note = None
    if peaks and peaks[0] < 200:
        early, late = near(onset+round(.1*sr), .4, peaks[0]), near(onset+round(.3*sr), .4, peaks[0])
        if early and late and abs(12*np.log2(late/early)) < .3:
            midi = 69+12*np.log2(late/440)
            key = round(midi)
            note = f'{_NOTES[key % 12]}{key//12-1} {round(100*(midi-key)):+d}c'
    return dict(spectral_peaks_hz=[round(f, 1) if f < 500 else round(f) for f in fine], steady_note=note)


def brief(rows, bpm=None):
    """Compact measurements, one row per original file or time selection."""
    if bpm is not None and (not np.isfinite(bpm) or bpm<=0):
        raise ValueError('BPM must be positive')
    header = 'file | onset_ms | peak_at_ms | energy95_ms | peak_dBFS | LUFS | <80/80-250/250-1k/1-4k/>4k_% | R-L_dB | LR_corr'
    if bpm is not None:
        header += ' | energy95_beats'
    lines = [header]
    for m in rows:
        balance = m['stereo']['full'] or {}
        values = [m.get('part',m['file']), m['onset_ms'], m['envelope_peak_ms'], m['energy_95_ms'],
                  m['peak_dbfs'], m['lufs'], m['bands_pct'], balance.get('right_minus_left_db'),
                  m['lr_correlation']]
        if bpm is not None:
            end = m['energy_95_ms']
            values.append(None if end is None else round(end*bpm/60000,3))
        lines.append(' | '.join('–' if v is None else str(v) for v in values))
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--brief',action='store_true',help='Print a compact table. Full JSON remains on disk.')
    parser.add_argument('--bpm',type=float,help='Show energy timing in beats in the brief table.')
    parser.add_argument('files',nargs='+')
    parser.add_argument('--fit',action='store_true',help='Fit plots to each file peak. Measurements stay original.')
    parser.add_argument('--start',type=float,default=0)
    parser.add_argument('--end',type=float)
    parser.add_argument('--out',default='scope',help='Output prefix for PNG and JSON')
    args = parser.parse_args()
    rows = inspect_audio(args.files,args.out,args.start,args.end,args.fit)
    print(brief(rows,args.bpm) if args.brief else json.dumps(rows,allow_nan=False))
