"""Musical evidence for the producer, independent of any quality score."""
from collections import Counter
import csv
import json

import numpy as np
import soundfile as sf

from . import pitches, stems


def registers(folder, names, duration):
    """Basic Pitch activity by MIDI register, with no playable transcription of library tracks."""
    engine = pitches.model()
    result = {}
    for name in names:
        # Reduce activations to unordered distributions. Never store the melody in the study packet.
        levels = np.zeros(88)
        active = stacked = total = 0
        holds = []
        for start in range(0, int(np.ceil(duration)), 30):
            _, scores = pitches.evidence(engine, folder/(name+'.wav'), start, min(start+30, duration))
            on = scores[:, 0] >= .32
            levels += on.sum(axis=0)
            active += int(on.any(axis=1).sum())
            stacked += int((on.sum(axis=1) > 1).sum())
            total += len(on)
            for col in on.T:
                edges = np.flatnonzero(np.diff(np.r_[False, col, False]))
                holds.extend((edges[1::2]-edges[::2]).tolist())
        if active:
            quant = np.searchsorted(levels.cumsum(), levels.sum()*np.array([.1,.5,.9])) + 21
            anchors = [pitches.label(int(i)+21) for i in levels.argsort()[::-1][:3] if levels[i]]
            result[name] = dict(midi=quant.tolist(), frequent=anchors,
                                active=round(100*active/total), poly=round(100*stacked/active),
                                median_ms=round(float(np.median(holds))*256000/22050))
    (folder/'registers.json').write_text(json.dumps(result))
    return result


def colors(folder):
    """Measure each separated channel over time. A quiet residual may be separation bleed."""
    from timbre import _texture
    data = {}
    for name in ('mix',*stems.NAMES):
        path = folder/(name+'.wav')
        windows = []
        # Keep changes across the arrangement. Describe a short active patch inside each window.
        for x in sf.blocks(path, blocksize=6*stems.RATE, always_2d=True, dtype='float32'):
            level = float(np.mean(x*x))
            if len(x)<stems.RATE//4 or level<1e-10:
                windows.append(None)
                continue
            n=stems.RATE//4
            patches=x[:len(x)//n*n].reshape(-1,n,x.shape[1])
            y=patches[np.argmax(np.mean(patches**2,axis=(1,2)))]
            texture = _texture(y,stems.RATE,float((y*y).max())) or {}
            spectrum = np.mean(abs(np.fft.rfft(y*np.hanning(n)[:,None],axis=0))**2,axis=1)
            hz = np.fft.rfftfreq(n,1/stems.RATE)
            width = np.mean(((x[:,0]-x[:,1])*.5)**2)
            windows.append(dict(db=round(10*np.log10(level),1), side=round(100*float(width)/level),
                                center=round(float(hz@spectrum)/max(1e-12,float(spectrum.sum()))),
                                texture=texture.get('hint','?'), diffuse=texture.get('diffuse_bins_pct')))
        data[name]=windows
    (folder/'texture.json').write_text(json.dumps(data))
    return data


def midi_stats(folder):
    """The note table and the user MIDI must describe the same performances, including timing."""
    import mido
    notes = mido.MidiFile(folder/'notes.mid')
    found = Counter()
    for lane in notes.tracks:
        tick = 0
        open_notes = {}
        for event in lane:
            tick += event.time
            if event.type == 'set_tempo' and event.tempo != 1000000:
                raise ValueError('Unexpected time scale in the estimated notes')
            if event.type == 'note_on' and event.velocity:
                open_notes[event.note] = tick
            elif event.type in ('note_off', 'note_on'):
                start = open_notes.pop(event.note, None)
                if start is None:
                    raise ValueError('Unmatched note')
                # The generated score uses a one-second beat. Compare to the nearest millisecond.
                found[(lane.name.removesuffix(' estimates'), pitches.label(event.note),
                       round(start*1000/notes.ticks_per_beat), round((tick-start)*1000/notes.ticks_per_beat))] += 1
        if open_notes:
            raise ValueError('Unfinished note')
    with (folder/'notes.csv').open() as f:
        rows = Counter((r['part'], r['note'],round(1000*float(r['second'])),
                        round(1000*float(r['length']))) for r in csv.DictReader(f))
    if not found or found != rows:
        raise ValueError('MIDI and note table disagree')
    return sum(found.values())


def user_features(folder, duration):
    from .track import present
    colors(folder)
    registers(folder, present(folder, ['bass','other','vocals']), duration)


def describe(folder, pin):
    from .study import digest
    # Verify the specific stem, table and plot files used to build the chapter, not just an overview flag.
    def checked(name):
        f=folder/name
        if f.is_symlink() or not f.is_file() or pin.get(name)!=digest(f):
            raise ValueError('Missing or altered track evidence: '+name)
        return f
    for name in ('mix',*stems.NAMES):
        checked(name+'.wav')
    colors_by_part=json.loads(checked('texture.json').read_bytes())
    regs=json.loads(checked('registers.json').read_bytes())
    if not regs or set(colors_by_part)!={'mix',*stems.NAMES}:
        raise ValueError('Missing pitch or texture analysis')
    lines=['', '### Pitch and harmony estimates',
           'Basic Pitch. MIDI range p10 / median / p90, frequent notes unordered, active time %, stacked % of active frames, median activation duration. Bleed and overtones can mimic notes.']
    midi_events=None
    if 'notes.mid' in pin:
        checked('notes.mid')
        checked('notes.csv')
        midi_events=midi_stats(folder)
        lines.append(f'Validated MIDI against the note table: {midi_events} note events.')
    for part,r in regs.items():
        lines.append(f"- {part}: MIDI {r['midi']}, {', '.join(r['frequent'])}, active {r['active']}%, stacked {r['poly']}%, {r['median_ms']} ms")
    lines+=['','### Texture, balance and arrangement',
            'Each column spans 6 s from the beginning of the file. RMS in dBFS, stereo side energy %, centroid in Hz and short-window texture hypotheses. Quiet stems can be leakage.']
    for part,windows in colors_by_part.items():
        def series(field):
            return ' '.join(str(x[field]) if x and x.get(field) is not None else '-' for x in windows)
        lines.append(f"- {part}: RMS {series('db')} | side {series('side')} | centroid {series('center')} | texture {series('texture')}")
        if any(x and x['texture']=='?' for x in windows):
            # Uncertain classifications still have measurable spectral spread.
            lines.append("  Diffuse bins % (not noise loudness): "+series('diffuse'))
    hits=Counter()
    with checked('hits.csv').open() as stream:
        for row in csv.DictReader(stream):
            hits[row['drum']]+=1
    # A verified empty drum table is meaningful on quiet or beatless music.
    if not hits:
        lines.append('No reliable drum onsets detected. Check the separated envelope for leakage.')
    lines+=['', '### Rhythm estimates', 'Full file stroke counts: '+', '.join(f'{k} {hits[k]}' for k in ('kick','snare','hat'))+'. Snare includes claps.']
    lane='bass' if 'bass' in regs else next(iter(regs))
    checks=dict(lane=lane,median=regs[lane]['midi'][1],kick=hits['kick'])
    checks['frequent']={k:r['frequent'] for k,r in regs.items() if k in ('bass','other')}
    if midi_events:
        checks['midi_events']=midi_events
    return lines,checks
