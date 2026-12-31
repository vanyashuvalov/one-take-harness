"""Everything a producer needs from a study in one text: form, groove, notes, timbre, balance and the files."""
import csv
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import numpy as np
import soundfile as sf

NAMES = 'C C# D D# E F F# G G# A A# B'.split()
# The separated part and the name the agent sees, always with the number of its reference.
PARTS = dict(mix='reference', drums='drums', bass='bass', other='melody', vocals='vocals')
# Krumhansl and Kessler key profiles.
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def strokes(folder):
    file = Path(folder) / 'hits.csv'
    if not file.is_file():
        return []
    with file.open() as f:
        return [(float(r['second']), r['drum'], float(r['strength'])) for r in csv.DictReader(f)]


def tempo(rows):
    """The tempo whose sixteenth grid holds the strokes best, and how well (0-1). None without a steady grid."""
    at = np.array([t for t, _, _ in rows])
    if len(at) < 24:
        return None, 0
    weight = np.array([w for _, _, w in rows])
    bpm = np.arange(80, 180, .02)
    fit = np.zeros(len(bpm))
    # Fold 24-second stretches apart, so one short break does not smear the whole grid.
    parts = 0
    for a in np.arange(at[0], at[-1], 24):
        pick = (at >= a) & (at < a+24)
        if pick.sum() < 12:
            continue
        turns = np.exp(2j*np.pi*np.outer(bpm*4/60, at[pick]-a))
        fit += abs(turns @ weight[pick]) / weight[pick].sum()
        parts += 1
    if not parts:
        return None, 0
    fit /= parts
    best = int(fit.argmax())
    # A tempo and a multiple can fit equally. Backbeats decide between them in groove().
    return (float(bpm[best]), float(fit[best])) if fit[best] > .45 else (None, float(fit[best]))


def groove(rows, bpm, cycle=32):
    """Fold the strokes on two bars of sixteenths. Returns grids by drum and the share of bars that agree."""
    step = 15/bpm
    best = None
    ends = rows[-1][0]
    # The fullest half minute carries the main pattern.
    window = max(np.arange(rows[0][0], max(rows[0][0]+1, ends-20), 4), key=lambda a: sum(a <= t < a+32 for t, _, _ in rows))
    part = [r for r in rows if window <= r[0] < window+32]
    if len(part) < 12:
        return None
    phase = np.angle(sum(w*np.exp(2j*np.pi*(t-window)/step) for t, _, w in part))/2/np.pi*step
    first = window+phase
    table = {k: np.zeros(cycle) for k in ('kick', 'snare', 'hat')}
    for t, lane, w in part:
        table[lane][int(round((t-first)/step)) % cycle] += 1
    count = max(1, 32/step/cycle)
    share = {k: v/count for k, v in table.items()}
    for shift in range(cycle):
        k, s = np.roll(share['kick'], -shift), np.roll(share['snare'], -shift)
        k, s = np.minimum(k, 1), np.minimum(s, 1)
        # A bar starts on a kick. The backbeat sits on 2 and 4, or on 3 in half time.
        both = s[[4, 12, 20, 28]].mean()
        half = s[[8, 24]].mean()
        value = k[0] + .5*k[16] + max(both, half) * 2 - s[[0, 16]].mean()
        if best is None or value > best[0]+1e-9:
            best = (value, shift, both, half)
    _, shift, both, half = best
    grids = {}
    for lane, row in share.items():
        row = np.roll(row, -shift)
        if row.max() < .4:
            continue
        text = ''.join('x' if v >= .5 else '.' for v in row)
        grids[lane] = ' '.join(text[i:i+4] for i in range(0, cycle, 4))
    if not grids:
        return None
    feel = 'backbeat on 2 and 4' if both > .5 and both >= half else 'half time, backbeat on 3' if half > .5 else ''
    return dict(grids=grids, feel=feel, start=round(float(window), 1), downbeat=max(0., float(first+shift*step)))


def key(folder, seconds=90):
    """The two best keys by the energy of the pitch classes. An estimate, never a transcription."""
    folder = Path(folder)
    files = [folder/f'{n}.wav' for n in ('other', 'bass')]
    if not all(f.is_file() for f in files):
        files = [folder/'mix.wav']
    chroma = np.zeros(12)
    for file in files:
        x, rate = sf.read(file, frames=int(seconds*44100), dtype='float32', always_2d=True)
        x = x.mean(1)
        n = 16384
        f = np.fft.rfftfreq(n, 1/rate)
        use = (f > 60) & (f < 1800)
        midi = 69+12*np.log2(f[use]/440)
        near = abs(midi-midi.round()) < .3
        classes = midi.round().astype(int) % 12
        total = np.zeros(12)
        for i in range(0, len(x)-n, n//2):
            p = abs(np.fft.rfft(x[i:i+n]*np.hanning(n)))[use]
            top = p > .1*p.max() if p.max() > 1e-3 else np.zeros(len(p), bool)
            row = np.bincount(classes[near & top], weights=p[near & top], minlength=12)
            total += row/max(1e-9, row.sum())
        chroma += total/max(1e-9, total.sum())
    if chroma.sum() < .5 or np.ptp(chroma) < 1e-6:
        return []
    fits = [(np.corrcoef(chroma, np.roll(profile, i))[0, 1], f'{NAMES[i]} {mode}')
            for i in range(12) for profile, mode in ((MAJOR, 'major'), (MINOR, 'minor'))]
    fits.sort(reverse=True)
    return [name for value, name in fits[:2] if value > .5]


def _fits(row):
    return {f'{NAMES[i]} {mode}': float(np.corrcoef(row, np.roll(profile, i))[0, 1])
            for i in range(12) for profile, mode in ((MAJOR, 'major'), (MINOR, 'minor'))}


def key_of_notes(folder):
    """Key from the estimated notes. The melody gives the scale, the bass shows which of its notes is home."""
    from reference.pitches import label
    file = Path(folder)/'notes.csv'
    if not file.is_file():
        return None
    height = {label(n): n for n in range(21, 109)}
    tune, bass = np.zeros(12), np.zeros(12)
    with file.open() as f:
        for r in csv.DictReader(f):
            if r['part'] != 'vocals':      # Often leftovers of other parts in instrumentals
                (bass if r['part'] == 'bass' else tune)[height[r['note']] % 12] += min(float(r['length']), 2)
    if tune.sum() < 4:
        return None
    tune /= tune.sum()
    low = bass/bass.sum() if bass.sum() > 4 else np.zeros(12)
    first, both = _fits(tune), _fits(tune+low)
    score = {k: .5*first[k]+.5*both[k]+.2*low[NAMES.index(k.split()[0])]/max(low.max(), 1e-9) for k in first}
    keys = sorted(score, key=score.get, reverse=True)[:2]
    common = lambda row: ' '.join(f'{NAMES[i]} {100*row[i]:.0f}%' for i in np.argsort(row)[::-1][:7] if row[i] > .04)
    return keys, 'melody '+common(tune)+('; bass '+common(low) if low.any() else '')


def form(folder, seconds):
    """Loudness of the mix and of each part in four-second steps, on one scale."""
    folder = Path(folder)
    found = {}
    for name in ('mix', 'drums', 'bass', 'other', 'vocals'):
        file = folder/f'{name}.wav'
        if file.is_file():
            rate = sf.info(file).samplerate
            found[name] = np.array([20*np.log10(np.sqrt(np.mean(b**2))+1e-9)
                                    for b in sf.blocks(file, blocksize=4*rate, dtype='float32') if len(b) > rate])
    if not len(found.get('mix', ())):
        return []
    marks = '·▁▂▃▄▅▆▇█'
    top = found['mix'].max()
    draw = lambda row: ''.join(marks[int(np.clip((v-top+40)/40*8.99, 0, 8))] for v in row)
    out = ['form, one mark per 4 s, · is silent:', *(f'  {PARTS[k]:<9} {draw(v)}' for k, v in found.items())]
    drums = found.get('drums')
    if drums is not None and drums.max() > top-25:
        on = drums > np.percentile(drums, 90)-14
        edges = np.flatnonzero(np.diff(np.r_[False, on, False])).reshape(-1, 2)
        spans = [f'{a*4}–{min(seconds, b*4):.0f}' for a, b in edges if b-a > 1][:8]
        out.append('drums play at (s): ' + ', '.join(spans))
    return out


def alone(folder, seconds):
    """The first stretch where the melody plays without drums and bass, or None. Its notes are the cleanest."""
    folder = Path(folder)
    rows = {}
    for name in ('drums', 'bass', 'other'):
        file = folder/f'{name}.wav'
        if not file.is_file():
            return None
        rate = sf.info(file).samplerate
        rows[name] = np.array([np.mean(b**2) for b in sf.blocks(file, blocksize=2*rate, dtype='float32')])
    clear = (rows['other'] > 4*(rows['drums']+rows['bass'])) & (rows['other'] > 1e-5)
    edges = np.flatnonzero(np.diff(np.r_[False, clear, False])).reshape(-1, 2)
    long = [(a*2., min(seconds, b*2.)) for a, b in edges if (b-a)*2 >= 6]
    return long[0] if long else None


def timbre(folder, at, seconds=30):
    """Level against the mix, brightness, width and texture of every separated part where the song is full."""
    file = Path(folder)/'texture.json'
    if not file.is_file():
        return []
    data = json.loads(file.read_text())
    rows = {k: [x for x in v[int(at//6):int((at+seconds)//6)+1] if x] for k, v in data.items()}
    if not rows.get('mix'):
        return []
    mean = lambda part, field: float(np.mean([x[field] for x in part]))
    base = mean(rows['mix'], 'db')
    out = []
    for name, part in rows.items():
        if name == 'mix' or not part or mean(part, 'db') < base-25:
            continue
        hints = [x['texture'] for x in part if x['texture'] != '?']
        kind = max(set(hints), key=hints.count) if hints else 'mixed'
        out.append(f"  {PARTS[name]}: {mean(part, 'db')-base:+.0f} dB, brightness {mean(part, 'center'):.0f} Hz, side {mean(part, 'side'):.0f}%, {kind}")
    return ['timbre in the full part, level against the mix:', *out] if out else []


def transcribe(folder):
    """Write notes.csv and notes.mid for the whole recording once."""
    from reference import track
    folder = Path(folder)
    if not (folder/'notes.csv').is_file():
        split = (folder/'bass.wav').is_file()
        names = track.present(folder, ['bass', 'other', 'vocals']) if split else ['mix']
        track.transcribe(folder, names, sf.info(folder/'mix.wav').duration)


def notes(folder, start, bpm, seconds, bars=16, number=1):
    """Notes and drum strokes as text, from a downbeat. The MIDI file holds the whole recording."""
    from reference import track
    folder = Path(folder)
    length = min(bars*240/bpm if bpm else 32, seconds-start)
    lines = []
    if (folder/'hits.csv').is_file():
        lines += track.beats(folder, start, length, bpm)
    if (folder/'notes.csv').is_file():
        lines += track.score(folder, start, length, bpm)
    if not lines:
        return []
    unit = 'beats, bar 0 starts there' if bpm else 'seconds'
    lines = [f'{PARTS[x]} {number}:' if x in PARTS else x for x in lines]
    out = [f'notes and strokes, {start:.2f}–{start+length:.2f} s in {unit}. Each entry: position, notes together, length. '
           'x0.4 is a softer stroke:', *lines]
    solo = alone(folder, seconds) if (folder/'notes.csv').is_file() else None
    if solo:
        # Outside the full part, so it is not printed twice.
        a, b = solo[0], min(solo[1], solo[0]+(8*240/bpm if bpm else 16))
        if b <= start or a >= start+length:
            # Keep the grid of the full part.
            a = start-240/bpm*np.floor((start-a)/(240/bpm)+1e-6) if bpm else a
            text = track.score(folder, max(0., a), b-max(0., a), bpm)
            if 'other' in text:
                k = text.index('other')
                stop = next((i for i in range(k+1, len(text)) if text[i] in PARTS), len(text))
                out += [f'melody {number} without drums and bass, from {max(0., a):.2f} s, the cleanest reading:', *text[k+1:stop]]
    return out


def share(folder, dest, number):
    """Plain names for the files of one reference: reference-1.wav, melody-1.wav, bass-1.wav and so on."""
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for source, name in [*((f'{k}.wav', f'{v}-{number}.wav') for k, v in PARTS.items()), ('notes.mid', f'notes-{number}.mid'),
                         ('notes.csv', f'notes-{number}.csv'), ('hits.csv', f'strokes-{number}.csv')]:
        path, link = Path(folder)/source, dest/name
        link.unlink(missing_ok=True)
        if path.is_file():
            try:
                os.link(path, link)
            except OSError:
                shutil.copyfile(path, link)
            out.append(name)
    return out


def _clock(seconds):
    return f'{int(seconds)//60}:{int(seconds)%60:02d}'


_SECTION = re.compile(r'\b(?:intro|verse|hook|chorus|pre-?chorus|bridge|outro|drop|break(?:down)?|build(?:-?up)?|interlude|solo)\b', re.I)


def recording(receipt, number, dest, studied=None):
    view = receipt.get('overview') or {}
    lines, score, at = [], [], 0.
    bpm = None
    folder = view.get('folder')
    seconds = view.get('seconds') or receipt['seconds']
    chapters = [f"{_clock(c['at'])} {c['title']}" for c in receipt.get('chapters', [])
                if _SECTION.search(str(c['title']))][:8]      # Names of sections only, a chapter can also be a song title
    if chapters:
        lines.append('chapters: ' + ' | '.join(chapters))
    if folder and Path(folder).is_dir():
        rows = strokes(folder)
        bpm, fit = tempo(rows)
        pattern = groove(rows, bpm) if bpm else None
        if bpm:
            whole = round(bpm) if abs(bpm-round(bpm)) < .12 else round(bpm, 1)
            other = f'{whole/2:g}' if whole >= 120 else f'{whole*2:g}'
            lines.append(f'tempo: {whole:g} BPM, can also be counted as {other}' + ('' if fit > .7 else ' (loose grid, check)'))
        else:
            near = [f'{v:g}' for v in view.get('pulse_candidates_bpm', []) if 65 <= v <= 185]
            lines.append('tempo: no steady drum grid' + (f", candidates {', '.join(near)}" if near else ''))
        cut = seconds > view.get('limit', 1200)-1
        lines.append((f'length: more than {_clock(seconds)}, analyzed up to there' if cut else f'length: {_clock(seconds)}')+(f', about {round(seconds*bpm/240)} bars' if bpm else ''))
        try:
            transcribe(folder)
        except (OSError, RuntimeError, ValueError) as e:
            score = [f'gap: no notes, {type(e).__name__}']
        heard = key_of_notes(folder)
        keys, share_of = heard or (key(folder), '')
        if keys:
            lines.append('key: probably ' + ' or '.join(keys) + (f'. Time on each note: {share_of}' if share_of else ''))
        lines += form(folder, seconds)
        if pattern:
            lines.append(f"drums, two bars of sixteenths from the fullest part ({pattern['start']:g} s)"
                         + (f", {pattern['feel']}" if pattern['feel'] else '') + ':')
            lines += [f'  {lane:<5} {grid}' for lane, grid in pattern['grids'].items()]
        at = pattern['downbeat'] if pattern else float(receipt['start'])
        lines += timbre(folder, at)
        try:
            score += notes(folder, at, bpm if pattern else None, seconds, number=number)
        except (OSError, RuntimeError, ValueError) as e:
            score = [f'gap: no notes, {type(e).__name__}']
        file = Path(folder)/'registers.json'
        if file.is_file():
            from reference.pitches import label
            for name, r in json.loads(file.read_text()).items():
                if r.get('active', 0) < 10:
                    continue
                low, _, high = r['midi']
                lines.append(f"{PARTS[name]}: range {label(low)}–{label(high)}, sounds {r['active']}% of the time, "
                             f"{'mostly chords' if r['poly'] > 45 else 'mostly single notes'}, typical note {r['median_ms']} ms")
    loud = sorted((r for r in receipt.get('timeline', []) if r.get('bands')), key=lambda r: -r['rms'])[:4]
    if loud:
        bands = np.mean([r['bands'] for r in loud], axis=0)
        side = [r['side'] for r in loud if r.get('side') is not None]
        lines.append('loud part: ' + ', '.join(f'{b:.0f}% {n}' for b, n in zip(bands, ('sub and kick', 'low mids', 'mids', 'presence', 'air')))
                     + (f', stereo side {np.mean(side):.0f}%' if side else '') + f", RMS {np.mean([r['rms'] for r in loud]):.0f} dBFS")
    for w in view.get('warnings', []):
        lines.append('gap: no separate drums and bass, the stem model is missing. The tool install adds it'
                     if w.startswith('Stem separation') else 'gap: ' + w[:140])
    lines += score
    if folder:
        lines.append(f"files of the whole recording in {dest}: {', '.join(share(folder, dest, number))}")
    if studied is not None:
        studied.append(dict(seconds=round(seconds, 1), bpm=bpm and round(bpm, 1)))
    return lines, at


def clips(dest, number, at):
    """Small copies of the full part to attach for models that can listen: the mix and its separated parts."""
    from reference import video
    out = []
    for name in ('reference', 'melody', 'bass', 'drums'):
        source, small = dest/f'{name}-{number}.wav', dest/f'{name}-{number}.mp3'
        if source.is_file():
            video.run('ffmpeg', '-nostdin', '-v', 'error', '-y', *video.LOCAL_INPUT, '-ss', f'{at:.3f}', '-i', str(source),
                      '-t', '24', '-ac', '1', '-ar', '24000', '-b:a', '48k', str(small))
            out.append(str(small))
    return out


def lesson(receipt):
    lines = []
    chapters = [f"{_clock(c['at'])} {c['title']}" for c in receipt.get('chapters', [])[:12]]
    if chapters:
        lines.append('chapters: ' + ' | '.join(chapters))
    lines.append(f"frames from {_clock(receipt['start'])} to {_clock(receipt['start']+receipt['seconds'])}: look for the "
                 'patterns, sounds and effect chains on the screen')
    return lines


def write(root, works, report, gaps=()):
    """Return (text, images, sounds) for the studied works and keep the text beside the report."""
    root, report = Path(root), Path(report)
    found = {}
    for file in (root/'.study').glob('*/receipt.json'):
        try:
            r = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        name = r.get('public_source') or r.get('display_name')
        if name in works and (name not in found or file.stat().st_mtime > found[name][0]):
            found[name] = (file.stat().st_mtime, r)
    lines, images, sounds = [], [], []
    page = report.read_text() if report.is_file() else ''
    count = dict(Reference=0, Lesson=0)
    studied = []
    dest = (root/'.study'/'references').resolve()
    for name in works:
        if name not in found:
            lines += ['gap: one of the chosen sources could not be analyzed', '']
            continue
        r = found[name][1]
        video = r.get('tutorial')
        kind = 'Lesson' if video else 'Reference'
        count[kind] += 1
        number = count[kind]
        # Sources go by number, like their files: melody-1.wav, bass-2.wav. Names lead the writer away from the sound.
        lines.append(f'## {kind} {number}')
        if video:
            lines += lesson(r)
        else:
            text, at = recording(r, number, dest, studied)
            lines += text
            try:
                sounds += clips(dest, number, at)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                pass  # The measurements above do not depend on the listening copy.
        lines.append('')
        # The report numbers its chapters. Take the one picture that says most for each.
        at = page.find(json.dumps(name)) if r.get('public_source') else -1
        heads = re.findall(r'^## (\d+)\. ', page[:at], re.M) if at >= 0 else []
        image = report.parent/f"{heads[-1]}-{'frames' if video else 'track'}.png" if heads else None
        if image and image.is_file():
            named = dest/f'{kind.lower()}-{number}.png'
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(image, named)
            images.append(str(named))
    if studied:
        dest.mkdir(parents=True, exist_ok=True)
        (dest/'studied.json').write_text(json.dumps(studied))
    lines += [f'gap: {g}' for g in gaps]
    text = '\n'.join(lines).strip()
    (report.parent/'DIGEST.md').write_text(text+'\n')
    return text, images, sounds
