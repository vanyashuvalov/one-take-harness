"""Optional musical operations over an ordinary Song. No implicit processing."""
from dataclasses import replace
from pathlib import Path
import re
import numpy as np
import soundfile as sf
from music import SR, stereo
from score import Song, Clip, key, pitch, onset_ms, phrase, hits
from studio import fork, voice, instrument, audition


def take(song, part, source, span=None):
    """Swap a voice or one-shot on a branch. No changes to surrounding parts."""
    branch = fork(song)
    events = branch.region(*(span or (-np.inf, np.inf)), part=part)
    if not events or any((e.key is not None) != callable(source) for e in events):
        raise ValueError('Expected matching events and a compatible source')
    branch.edit(events, lambda e: replace(e, source=source))
    return branch


def mix(song, start, end, *, mute=(), solo=(), fx=None):
    """Part effects accept float stereo arrays. Render from zero for effect history."""
    if not 0 <= start < end:
        raise ValueError('Expected a positive beat range')
    mute = (mute,) if isinstance(mute, str) else mute
    solo = (solo,) if isinstance(solo, str) else solo
    fx = fx or {}
    out = np.zeros((song.frames(end)-song.frames(start), 2), np.float32)
    for part in dict.fromkeys(e.part for e in song.events):
        if part in mute or (solo and part not in solo):
            continue
        if part in fx:
            raw = song.render(end, part=part)
            wet = stereo(fx[part](raw))
            if wet.shape != raw.shape:
                raise ValueError('Effect must preserve timeline length')
            out += wet[song.frames(start):]
        else:
            out += song.render(end, start, part)
    return out


def chain(*effects):
    from pedalboard import Pedalboard
    board = Pedalboard(list(effects))
    # Reset between alternate takes to avoid leaking effect tails.
    effect = lambda x: board(np.ascontiguousarray(x.T), SR, reset=True).T
    effect.board = board
    return effect


def play(plugin, notes, bpm, end):
    """Render a whole MIDI phrase through a loaded instrument, including overlaps."""
    from mido import Message
    events = []
    for beat, pitch, length, velocity in notes:
        n = key(pitch)
        if n != int(n) or length <= 0 or beat < 0 or not 1 <= velocity <= 127:
            raise ValueError('Expected integer MIDI pitch, positive length and velocity')
        for kind, pos in [('note_on', beat), ('note_off', beat+length)]:
            events.append(Message(kind, note=int(n), velocity=velocity, time=pos*60/bpm))
    # End a previous note before reattacking the same key at the same instant.
    events.sort(key=lambda m: (m.time, m.type))
    return stereo(plugin(events, duration=end*60/bpm, sample_rate=SR, num_channels=2, reset=True).T)


def previews(folder, renders, *, match=False):
    """Write separate float WAVs. Working copies never replace an earlier take."""
    folder = Path(folder)
    clips = list(renders.values())
    if match:
        clips, _ = audition(*clips)
    folder.mkdir(parents=True, exist_ok=False)
    files = {}
    for i, (label, clip) in enumerate(zip(renders, clips)):
        path = folder/f'{i+1:02}.wav'
        sf.write(path, stereo(clip), SR, subtype='FLOAT')
        files[label] = path
    return files


def sounds(folder, *terms):
    """Local filename search with duration and channels. No bundled sound bank."""
    if not Path(folder).is_dir():
        raise ValueError(f'{folder} is not a folder. Use: desk.py sounds FOLDER [terms]. To search all sources use box.find')
    for p in sorted(Path(folder).rglob('*')):
        if p.suffix.lower() not in {'.wav','.flac','.mp3','.ogg','.aif','.aiff'} or not p.is_file():
            continue
        if all(t.casefold() in str(p.relative_to(folder)).casefold() for t in terms):
            try:
                info = sf.info(p)
            except sf.LibsndfileError:
                continue
            yield p, round(info.duration, 3), info.channels


def _row(name, i, line, at):
    """Show the match itself, not only the start of a long line."""
    cut = max(0, at-60) if 150 < at < len(line) else 0
    return f"{name}:{i} {'… ' if cut else ''}{line[cut:cut+180]}"


def find(query, root=Path(__file__).resolve().parent):
    """Search Markdown on demand. The whole phrase first, then lines with the most and the rarest of its words."""
    phrase, words = query.casefold().strip(), dict.fromkeys(re.findall(r"[\w#'-]+", query.casefold()))
    exact, partial, count = [], [], dict.fromkeys(words, 0)
    for p in sorted(Path(root).rglob('*.md')):
        name = p.relative_to(root).as_posix()
        for i, line in enumerate(p.read_text().splitlines(), 1):
            text = line.casefold()+(' '+name.casefold() if i == 1 else '')
            if phrase in text:
                exact.append(_row(name, i, line, text.index(phrase)))
                continue
            found = {w: m.start() for w in words if (m := re.search(rf'\b{re.escape(w)}', text))}
            for w in found:
                count[w] += 1
            if found:
                partial.append((found, name, i, line))
    partial.sort(key=lambda x: -sum(1/count[w] for w in x[0])-len(x[0]))
    return [*exact, *(_row(*place, found[min(found, key=count.get)]) for found, *place in partial)]


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['find', 'sounds'])
    ap.add_argument('terms', nargs='+')
    ap.add_argument('--limit', type=int, default=12)
    a = ap.parse_args()
    results = find(' '.join(a.terms)) if a.action == 'find' else sounds(*a.terms)
    from itertools import islice
    try:
        rows = list(islice(results, a.limit))
    except ValueError as error:
        ap.error(str(error))
    phrase = ' '.join(a.terms)
    if a.action == 'find' and len(phrase.split()) > 1 and rows and phrase.casefold() not in rows[0].casefold():
        print(f'No line has the whole phrase {phrase!r}. Closest matches by word:')
    print(*rows or ['Nothing found. Try one shorter word'+(', or research it on the web.' if a.action == 'find' else '.')], sep='\n')
