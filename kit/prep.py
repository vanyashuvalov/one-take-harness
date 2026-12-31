"""Unified preparation and study shell: env -> references -> palette."""
import argparse
from contextlib import contextmanager
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
KIT = Path(__file__).resolve().parent
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

import proposal
import refs
from soundbox import SoundBox


def _next(cli, tool):
    """Name the next step in the words of the caller: an MCP tool or a command."""
    return tool if os.environ.get('ONE_TAKE_MCP') else '.venv/bin/python kit/prep.py '+cli


def _which_media(name):
    extra = '/opt/homebrew/bin:/usr/local/bin'
    path = os.environ.get('PATH', '')
    merged = f'{path}:{extra}' if path else extra
    return shutil.which(name, path=merged)


def _has_htdemucs():
    env_path = os.environ.get('ONE_TAKE_DEMUCS')
    if env_path and Path(env_path).is_file():
        return True
    if (ROOT / '.venv' / 'htdemucs.onnx').is_file():
        return True
    return bool(importlib.util.find_spec('demucs'))


def check_env():
    """Return environment readiness for local composition and audio analysis."""
    return {
        'python': sys.version.split()[0],
        'ffmpeg': bool(_which_media('ffmpeg')),
        'ffprobe': bool(_which_media('ffprobe')),
        'surge_xt': (ROOT / '.surge' / 'data').exists(),
        'htdemucs': _has_htdemucs(),
    }


def format_env(status):
    def mark(ok):
        return 'ok' if ok else 'missing'
    lines = [
        'ENV STATUS',
        f"python   | {status['python']}",
        f"ffmpeg   | {mark(status['ffmpeg'])}",
        f"ffprobe  | {mark(status['ffprobe'])}",
        f"surge_xt | {mark(status['surge_xt'])}" + ('' if status['surge_xt'] else ' (live synth presets unavailable)'),
        f"htdemucs | {mark(status['htdemucs'])}" + ('' if status['htdemucs'] else ' (mix-only analysis; no stem split)'),
    ]
    return '\n'.join(lines)


def _format_scan(pool_data):
    lines = [
        f"SCAN ready for: {pool_data['brief']}",
        'Choose IDs for study:',
        '',
        'Recordings:',
    ]
    for r in pool_data['recordings']:
        lines.append(f"{r['id']} | {r.get('about') or 'other track'} | {refs._fmt_dur(r.get('duration_s'))}")
    if not pool_data['recordings']:
        lines.append('(none found)')
    lines += ['', 'Lessons:']
    for r in pool_data['lessons']:
        ch = f" | {r.get('chapters', 0)} ch" if r.get('chapters') else ''
        lines.append(f"{r['id']} | {r['title']} | {refs._fmt_dur(r.get('duration_s'))}{ch}")
    if not pool_data['lessons']:
        lines.append('(none found)')
    lines += [
        '',
        'Recordings go by number. After the study the first one you name is Reference 1, the next is Reference 2.',
        'Prefer a release by the artist, then a second recording that shows another side of the style.',
        'Next: .venv/bin/python kit/refs.py choose --recordings R01,R02 --lessons L01',
    ]
    return '\n'.join(lines)


def _format_study(packet, manifest, row=None):
    """Everything about the references in one answer. Recordings go by number, never by title."""
    return '\n'.join([
        f"STUDY READY | {manifest['recordings_analyzed']} recordings, {manifest['lessons_analyzed']} lessons",
        *([f"One Take found and downloaded them with the listener's permission of {row['date']}: \"{row['said']}\""] if row else []),
        '',
        packet['digest'],
        '',
        'Estimates. Learn the groove, balance and form, then write your own notes.',
        *(f'Image: {p}' for p in packet['pictures']),
        *(f'Audio: {p}' for p in packet['sounds']),
        '',
        'If a reference does not suit the brief, replace it by number: '
        +_next('references "<style>" --replace 2', 'references with replace=[2]')+'.',
        'Next, name the sounds this style needs: '
        +_next('palette "<character>" --drums "808,kick,clap,hat" --instruments "distorted lead,dark pad,sub bass"',
               'find_sounds with character, drums and two to five instruments')
        +_next('. For music without drums: --drums none, then no pack is needed', '. For music without drums pass drums=[], then no pack is needed').replace('.venv/bin/python kit/prep.py ', ''),
    ])


def _step(text):
    """Seen by whoever waits: jobs.py shows the last step."""
    print('step: '+text, file=sys.stderr, flush=True)


def _choice(data, replace, used, count=2):
    """IDs to study: the first found, or the used ones with some replaced."""
    rows = data['recordings']
    order = [i for i in used if i.startswith('R')]
    if replace:
        if replace[0] < 1 or replace[-1] > len(order):
            raise ValueError(f'References go by number from 1 to {len(order)}')
        out = {order[n-1] for n in replace}
        data['recordings'] = rows = [r for r in rows if r['id'] not in out]
        fresh = [r['id'] for r in rows if r['id'] not in order]
        if len(fresh) < len(out):
            raise ValueError('No other recordings are left for this brief. Study a brief with other words')
        return [fresh.pop(0) if i in out else i for i in order], [i for i in used if i.startswith('L')]
    picked = [r['id'] for r in rows[:count]]
    lessons = sorted(data['lessons'], key=lambda r: not r.get('chapters'))
    return picked, [r['id'] for r in lessons[:1]]


def study(rbox, row):
    """Search, choose, download and analyze for a permitted request. An interrupted run goes on where it stopped."""
    root = rbox.box.root/'.study'
    ready, listing, mark = root/'reference_ready.json', root/'pool.json', root/'pool.code'
    replace = sorted({int(n) for n in re.findall(r'\d+', row['replace'])})
    known = listing.is_file() and mark.is_file() and mark.read_text() == row['code']
    if replace and not known:
        if not (ready.is_file() and listing.is_file()):
            raise ValueError('Nothing to replace yet. Study references first')
        data = json.loads(listing.read_text())
        picked = _choice(data, replace, json.loads(ready.read_text())['selected_ids'])
    elif known:
        data = json.loads(listing.read_text())
        picked = data['picked']
    else:
        _step('searching')
        for attempt in range(3):
            try:
                data = refs.pool(rbox, row['brief'], limit=10, artist=row['artist'] or None)
                break
            except ValueError as exc:
                if 'could not reach the internet' not in str(exc) or attempt == 2:
                    raise
                time.sleep(3*(attempt+1))
        picked = _choice(data, [], [])
    listing.write_text(json.dumps(dict(data, picked=picked), ensure_ascii=False, indent=2)+'\n')
    mark.write_text(row['code'])
    recordings, lessons = picked
    for attempt in range(2):
        packet, manifest = refs.choose(rbox, recordings=recordings, lessons=lessons, skip=not recordings, step=_step)
        got = packet['digest'].count('## Reference ')
        # A file can arrive and still fail in the analysis. Then other recordings take its place once.
        spare = [r['id'] for r in data['recordings'] if r['id'] not in (*recordings, *manifest['selected_ids'])]
        if got or not spare:
            break
        recordings = spare[:2]
    if not got:
        ready.unlink(missing_ok=True)
        raise ValueError('None of the found recordings could be analyzed. Study a brief with other words')
    return packet, manifest


@contextmanager
def _alone(folder):
    """One study at a time per song. A second caller waits and then finds the result."""
    (folder/'.study').mkdir(parents=True, exist_ok=True)
    with (folder/'.study'/'study.lock').open('w') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def references(here, row):
    """The finished study of this request, made now if needed."""
    with _alone(here):
        text = proposal.finished(here)
        if text is None:
            text = _format_study(*study(refs.ReferenceBox(), row), row)
            part = here/'.study'/'study.part'
            part.write_text(row['code']+'\n'+text)
            part.rename(here/'.study'/'study.txt')
    return text


def _extract_pages(result_obj):
    pages = []
    raw = getattr(result_obj, 'pages', None)
    text = str(raw) if raw is not None else str(result_obj)
    for line in text.splitlines():
        m = re.search(r'\|\s*(https?://\S+)\s*$', line.strip())
        if m:
            title = re.sub(r'^\[\d+\]\s*', '', line.split('|')[0]).strip()
            pages.append((title, m.group(1)))
    return pages


def _parse_keys(text):
    if not text:
        return None
    return [k.strip() for k in str(text).split(',') if k.strip()] or None


def _pick_member_for_role(names, role):
    r = role.lower().strip()
    role_words = {
        '808': ['808'],
        'kick': ['kick'],
        'clap': ['clap'],
        'snare': ['snare'],
        'hat': ['hat', 'hihat', 'hi-hat'],
        'ohat': ['open hat', 'hiss', 'ohat', 'open'],
    }.get(r, [r])

    def _score(name):
        low = name.lower()
        if not low.endswith(('.wav', '.flac', '.aiff', '.aif', '.mp3')):
            return -100
        stem = Path(name).stem.lower()
        if not any(w in stem for w in role_words):
            return -50
        low = stem
        score = 10
        if r == 'kick' and '808' in low:
            score -= 20
        if 'ghost' in low or 'roll' in low:
            score -= 6
        if r == 'hat' and ('hiss' in low or 'open' in low):
            score -= 10
        if 'hard' in low:
            score += 4
        if 'blown' in low and r in ('808', 'kick'):
            score += 2
        if 'medium' in low:
            score += 1
        return score

    ranked = sorted(names, key=_score, reverse=True)
    if ranked and _score(ranked[0]) > 0:
        return ranked[0]
    return None


def _sample_stats(box, path):
    try:
        info = box.info(path)
        a = info.get('analysis') or {}
        dur_ms = round(float(a.get('file_seconds', 0.0)) * 1000)
        note = a.get('note') or (a.get('profile') or {}).get('note') or ''
        prof = a.get('profile') or {}
        e95 = prof.get('energy95_ms')
        tail_ms = round(float(e95)) if e95 is not None else dur_ms
        return dict(duration_ms=dur_ms, tail_ms=tail_ms, note=note)
    except Exception:
        return dict(duration_ms=0, tail_ms=0, note='')


_PLAYED = r'\b(?:pianos?|guitars?|harps?|rhodes|vibraphone|marimba|celesta|kalimba)\b'


def _fits(name, low, text):
    """Sort key: a piano is a sampled piano before a synth bass that has piano in its name."""
    synth = text.startswith('surge ')
    title = text.split('|', 1)[-1].split('~')[0].lower()
    return (not low and ('bass' in title) and 'bass' not in name.lower(),
            bool(re.search(_PLAYED, name, re.I)) and synth and 'synth' not in name.lower(),
            # One key of these presets already sounds as a whole chord.
            'chords /' in title and 'stab' not in name.lower(),
            any(w in title and w not in name.lower() for w in ('pizz', 'spicc', 'stacc')),
            # Notes of these small banks end after a few seconds. Fine for a piano, too short for held strings and pads.
            text.startswith('bank ') and not re.search(_PLAYED, name, re.I))


def instruments_for(box, names, limit=4, unknown=None):
    """Playable presets for each named sound, over the register its name suggests."""
    found = {}
    unknown = {} if unknown is None else unknown
    for name in names:
        low = re.search(r'\b(?:bass|sub|808)\b', name, re.I)
        try:
            text = str(box.find(name, keys=[29, 36, 43] if low else [53, 60, 67, 74], limit=limit*3))
        except (ValueError, OSError, RuntimeError) as exc:
            found[name] = [('', f'unavailable ({type(exc).__name__}: {str(exc)[:80]})')]
            continue
        rows = re.findall(r'^(pick-[0-9a-f]{12}) (.+)$', text, re.M)
        lost = re.search(r'^No name or tag above contains: ([^.]+)\.', text, re.M)
        if lost:
            unknown[name] = lost[1]
        rows = [(i, t) for i, t in rows if not t.startswith('shot ')] or rows
        rows.sort(key=lambda r: _fits(name, low, r[1]))      # The order of the search decides between equals
        short = lambda t: '. Notes end after about 3 s, not for held chords' if _fits(name, low, t)[-1] else ''
        found[name] = [(i, re.sub(r'\s*\([^()]*\)\s*$', '', t)[:120] + short(t)) for i, t in rows[:limit]]
    return found


def _root(path):
    """The pitch an 808 settles on as a MIDI number, or None. Its first moments glide and click."""
    import numpy as np
    import soundfile as sf
    x, rate = sf.read(path, dtype='float32', always_2d=True)
    x = x.mean(1)[int(.15*rate):int(.7*rate)]
    if len(x) < .1*rate or abs(x).max() < 1e-3:
        return None
    n = 1 << 18
    f = np.fft.rfftfreq(n, 1/rate)
    p = abs(np.fft.rfft(x*np.hanning(len(x)), n))
    use = (f > 30) & (f < 260)
    top = p[use].max()
    # The lowest strong peak is the note, louder ones above it are its overtones.
    strong = np.flatnonzero(use & (p > .5*top) & (p >= np.roll(p, 1)) & (p >= np.roll(p, -1)))
    return round(float(69+12*np.log2(f[strong[0]]/440)), 1) if len(strong) else None


def _part(name):
    return re.sub(r'\W+', '_', name.lower()).strip('_') or 'part'


# Pack samples all peak at full scale. These offsets are a balance to start from, not a finished mix.
LEVELS = (('hat', -10), ('cymbal', -12), ('ride', -12), ('crash', -12), ('perc', -9), ('shaker', -12), ('clap', -5), ('snare', -5),
          ('rim', -8), ('808', -4), ('kick', -3),
          # These play several notes at once.
          ('pad', -14), ('chord', -14), ('string', -14), ('choir', -14))


def _studied(root):
    """Length and tempo of the first studied recording, for the length of a full track."""
    try:
        return json.loads((Path(root)/'.study'/'references'/'studied.json').read_text())[0]
    except (OSError, ValueError, IndexError):
        return None


def _tops(box, found):
    top = _bass_top(box, found)
    return dict(bass_top=top, even=_evened(box, found, top))


def _bass_top(box, found):
    """An audible bass to double a chosen sub with."""
    if any(re.search(r'\bsub\b', n, re.I) and r and r[0][0] for n, r in found.items()):
        return next((i for i, t in instruments_for(box, ['warm bass'])['warm bass'] if i and 'bass / bass' in t.lower()), None)
    return None


_EVEN = -12      # LUFS of one held note. Banks differ by up to 40 dB, LEVELS expect them alike.


def _evened(box, found, top=None):
    """Gain in dB that brings each offered sound to the same loudness. {pick id: dB}"""
    import numpy as np
    from pyloudnorm import Meter
    gains = {}
    for name, token in [*((n, r[0][0]) for n, r in found.items() if r and r[0][0]), *([('bass', top)] if top else [])]:
        try:
            x = np.asarray(box.pick(token)(65.41 if re.search(r'bass|808|sub', name, re.I) else 261.63, 2., 44100))
            loud = Meter(44100).integrated_loudness(x if x.ndim > 1 else np.stack([x, x], 1))
        except Exception:      # A sound that cannot play this note keeps the usual level.
            continue
        if np.isfinite(loud):
            gains[token] = round(max(-12, min(30, _EVEN-float(loud))))
    return gains


def starter(root, picked, found, hints=(), top=None, even=None):
    """A script that already uses Session and the chosen sounds. The agent writes the music in it."""
    from session import has_valid_study
    lines = ['Starter. Save it as song.py in the project folder, write your music in it and run it with '
             f"{ROOT/'.venv/bin/python'}:", '',
             'from session import Session, Pattern, chord, voice',
             'from effects import reverb, delay, eq, saturate',
             '',
             's = Session(BPM, key="KEY minor")      # tempo and key from the study']
    if not has_valid_study(root):
        lines[-1] += '. Study references first, a new song needs them'
    tuned = {}
    for role, item in picked.items():
        path = Path(item['path'])
        path = path.relative_to(root) if path.is_relative_to(root) else path
        root_note = _root(item['path']) if role == '808' else None
        if root_note:
            tuned[_part(role)] = root_note
            lines.append(f"s.add({_part(role)!r}, voice({str(path)!r}, {root_note}, align=True))      # plays notes, {root_note} is its own pitch as a MIDI note")
        else:
            lines.append(f"s.add({_part(role)!r}, {str(path)!r}, align=True)")
    lines += [h for h in hints if not any(repr(p) in h for p in tuned)]
    for name, rows in found.items():
        if rows and rows[0][0]:
            whole = '. One note plays a whole chord, so write single notes' if 'Chords /' in rows[0][1] else ''
            lines.append(f"s.add({_part(name)!r}, s.box.pick({rows[0][0]!r}))      # {rows[0][1].split('~')[0].strip()}{whole}")
    drum = next((r for r in picked if _part(r) not in tuned), None)
    tone = next((n for n, r in found.items() if r and r[0][0]), None)
    lines += ['', '# A balance to start from, the loudness of the instruments is already evened out. Adjust it by the table that the export returns.']
    even = even or {}
    for part, token in [*((_part(p), None) for p in picked), *((_part(n), r[0][0]) for n, r in found.items() if r and r[0][0])]:
        level = next((db for word, db in LEVELS if word in part), -8)+even.get(token, 0)
        lines.append(f"s[{part!r}].set(gain_db={level})")
    for name, rows in found.items():
        if rows and rows[0][0] and re.search(r'distort|aggress|drive|gritty|hard', name, re.I):
            lines.append(f"s[{_part(name)!r}].fx('drive', saturate(3))")
    like = _studied(root)
    if like and like.get('bpm'):
        bars = max(8, round(like['seconds']*like['bpm']/240/8)*8)
        lines += ['', f"# Reference 1 runs {int(like['seconds']//60)}:{int(like['seconds'])%60:02d}, about {bars} bars at {like['bpm']:g} BPM. "
                  'Plan sections up to a similar length for a full track.']
    lines += ['', '# Bars and beats count from 0. Write your own notes, the lines below only show the form.'
              + (' See guide.' if os.environ.get('ONE_TAKE_MCP') else ' See mcp/COMPOSE.md.')]
    if drum:
        lines.append(f's.bar(0).hits({_part(drum)!r}, [0, 2.5, (3.5, .6)])')
    if tone:
        lines.append(f's.bar(0).phrase({_part(tone)!r}, [(0, "1", 1), (1.5, "5", .5, .7), (2, chord("Am7"), 2)])')
    for name in tuned:
        lines.append(f's.bar(0).phrase({name!r}, [(0, "A1", 1.5), (2.5, "E1", 1)])      # the bass line follows your harmony')
    lines.append('s.copy(0, bars=1, to=1, repeats=3)')
    sub = next((n for n, r in found.items() if r and r[0][0] and re.search(r'\bsub\b', n, re.I)), None)
    if sub and top:
        # A sub alone sits below 80 Hz, and drive adds almost nothing above it.
        lines.append(f"if any(e.part == {_part(sub)!r} for e in s.song.events):      # doubles the sub for small speakers, keep it after the notes")
        lines.append(f"    s.layer({_part(sub)!r}, 'bass_top', s.box.pick({top!r}))")
        lines.append(f"    s['bass_top'].set(gain_db={-8+even.get(top, 0)})")
        lines.append("    s['bass_top'].fx('eq', eq(low_cut=80))")
    lines += [
              'print(s.export("take.mp3", tail_beats=4))      # checks and measures the mix, read what it returns',
              's.save()']
    return lines


def palette(box, character, *, roles=('808', 'kick', 'clap', 'hat', 'snare'),
            pack_id=None, keys=None, limit=5, instruments=()):
    """Search packs (and live Surge presets when installed) after study, or import a chosen pack."""
    study_dir = box.root / '.study'
    study_dir.mkdir(exist_ok=True)
    packs_file = study_dir / 'packs.json'
    warning = None
    if not (study_dir / 'reference_ready.json').is_file():
        warning = 'note: study references first, so the sounds match the analyzed material.'

    unknown = {}
    found = instruments_for(box, instruments, unknown=unknown) if instruments else {}
    surge_leads = []
    if (ROOT / '.surge' / 'data').exists() and keys:
        try:
            res = box.find(character, keys=keys, limit=limit)
            for m in re.findall(r'pick-[0-9a-f]{12}[^\n]*', str(res)):
                surge_leads.append(m.strip())
        except Exception as exc:
            surge_leads.append(f'unavailable ({type(exc).__name__})')

    if found and not roles:
        # Music without drums needs no pack, so the starter comes at once.
        return dict(mode='starter', warning=warning, character=character, picked={}, root=str(box.root),
                    surge_leads=surge_leads, instruments=found, unknown=unknown, **_tops(box, found))

    if pack_id:
        if not packs_file.is_file():
            raise ValueError('No pack list yet. Run prep.py palette "<character>" first.')
        saved = json.loads(packs_file.read_text())
        by_id = {p['id']: p for p in saved.get('packs', [])}
        pid = pack_id.strip().upper()
        if pid not in by_id:
            raise ValueError(f"Unknown pack ID: {pid}. Choose from: {', '.join(by_id)}")
        chosen = by_id[pid]
        pk = box.pack(chosen['url'])
        names = list(getattr(pk, 'names', ()))
        if not names:
            for role in roles:
                for n in pk.find(role):
                    if n not in names:
                        names.append(n)
        picked = {}
        shorten_hints = []
        for role in roles:
            member = _pick_member_for_role(names, role)
            if not member:
                continue
            wav_path = str(pk.pick(member))
            stats = _sample_stats(box, wav_path)
            picked[role] = dict(member=member, path=wav_path, **stats)
            if role == '808' and stats['tail_ms'] > 800:
                shorten_hints.append("s.shorten('808', 600)")
            elif role == 'kick' and stats['tail_ms'] > 400:
                shorten_hints.append("s.shorten('kick', 280)")
        # Remember what was offered, so the starter after the import still has the instruments.
        found = found or {k: [tuple(r) for r in v] for k, v in saved.get('instruments', {}).items()}
        return dict(mode='imported', warning=warning, pack=chosen, picked=picked, root=str(box.root),
                    shorten_hints=shorten_hints, surge_leads=surge_leads, instruments=found, **_tops(box, found))

    # Search mode: collect unique pack leads matching character and roles
    queries = [character, *[r for r in roles if r not in character.lower()][:3]]
    seen_urls = set()
    packs = []
    for q in queries:
        if len(packs) >= max(1, int(limit)):
            break
        try:
            res = box.find(q, limit=4)
        except Exception:
            continue
        for title, url in _extract_pages(res):
            if url in seen_urls or len(packs) >= max(1, int(limit)):
                continue
            seen_urls.add(url)
            packs.append({'id': f'P{len(packs) + 1:02d}', 'title': title, 'url': url})

    packs_file.write_text(json.dumps({'character': character, 'packs': packs, 'instruments': found}, ensure_ascii=False, indent=2) + '\n')
    return dict(mode='search', warning=warning, character=character, packs=packs, surge_leads=surge_leads,
                instruments=found, unknown=unknown, root=str(box.root))


def _instrument_lines(data):
    lines = []
    for name, words in (data.get('unknown') or {}).items():
        lines += ['', f'{name}: no sound is tagged {words}. Search by a tag that exists (bright, dark, midrange, wide, dense, focused, '
                  'shifting, sustained, decaying, saw, square, bell, pluck, string, piano, organ, bass) and add drive with '
                  'saturate, tone with eq.']
    for name, rows in (data.get('instruments') or {}).items():
        lines += ['', f'{name}:'] + ([f'  {i} | {t}' if i else f'  {t}' for i, t in rows] or
                                     ['  nothing found, try plainer words such as lead, pad, pluck, bells, bass'])
    return lines


def format_palette(data):
    lines = []
    if data.get('warning'):
        lines.append(data['warning'])
    if data['mode'] == 'search':
        lines += [f"PALETTE candidates for: {data['character']}", '', 'Packs:']
        for p in data['packs']:
            lines.append(f"{p['id']} | {p['title']}")
        if not data['packs']:
            lines.append('(none found)')
        if data.get('surge_leads'):
            lines += ['', 'Live synth preset leads:']
            lines.extend(f'  {x}' for x in data['surge_leads'][:5])
        lines += _instrument_lines(data)
        lines += [
            '',
            'Next, choose a drum pack. The answer is a starter script with all these sounds: '
            +_next('palette "<character>" --pack P01 --drums "808,kick,clap,hat"', 'find_sounds with the same arguments and pack="P01"'),
        ]
        return '\n'.join(lines)

    if data['mode'] == 'starter':
        lines += [f"PALETTE without drums for: {data['character']}", *_instrument_lines(data), '',
                  *starter(Path(data['root']), {}, data['instruments'], top=data.get('bass_top'), even=data.get('even'))]
        return '\n'.join(lines)

    lines += [f"PALETTE ready: {data['pack']['id']} | {data['pack']['title']}", '', 'Samples:']
    for role, item in data['picked'].items():
        note = f" | note {item['note']}" if item.get('note') else ''
        lines.append(f"  {role:<6} | dur {item['duration_ms']} ms | tail {item['tail_ms']} ms{note} | {item['member']}")
    if data.get('surge_leads'):
        lines += ['', 'Live synth preset leads:']
        lines.extend(f'  {x}' for x in data['surge_leads'][:5])
    lines += _instrument_lines(data)
    lines += ['', *starter(Path(data['root']), data['picked'], data.get('instruments') or {}, data.get('shorten_hints', ()), data.get('bass_top'), data.get('even'))]
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)

    env_p = sub.add_parser('env', help='Check local Python, FFmpeg, Surge XT and HTDemucs availability')
    env_p.add_argument('--json', action='store_true')

    scan_p = sub.add_parser('scan', help='Collect a blind candidate list (max 20 per group)')
    scan_p.add_argument('brief', help='Style or artist brief')
    scan_p.add_argument('--limit', type=int, default=20)
    scan_p.add_argument('--artist', help='Search the own recordings of this artist too')
    scan_p.add_argument('--lesson-query', dest='lesson_query')
    scan_p.add_argument('--json', action='store_true')

    ref_p = sub.add_parser('references', help='Study music in a style. Asks for the permission of the listener first')
    ref_p.add_argument('brief', help='Style in search words, such as "Ken Carson rage"')
    ref_p.add_argument('--artist', default='', help='The artist named by the listener')
    ref_p.add_argument('--said', default='', help='Words of the listener that permit the download')
    ref_p.add_argument('--replace', default='', help='Numbers of studied references to change, such as 2')
    sub.add_parser('study', help='Run the permitted request of this song folder to the end')

    pal_p = sub.add_parser('palette', help='Find and import drum/synth sounds matching the analyzed character')
    pal_p.add_argument('character', help='Sound character described after study')
    pal_p.add_argument('--roles', '--drums', default='808,kick,clap,hat,snare')
    pal_p.add_argument('--instruments', default='', help='Melodic sounds, such as "distorted lead,dark pad,sub bass"')
    pal_p.add_argument('--pack', dest='pack_id')
    pal_p.add_argument('--keys')
    pal_p.add_argument('--limit', type=int, default=5)
    pal_p.add_argument('--json', action='store_true')

    a = p.parse_args()
    if a.action == 'env':
        status = check_env()
        print(json.dumps(status, indent=2) if a.json else format_env(status))
        return 0

    here = Path.cwd()
    if a.action in ('references', 'study'):
        row = proposal.ask(here, a.brief, a.artist, a.replace, a.said) if a.action == 'references' else proposal.current(here)
        if not row:
            raise ValueError('No request yet. Run: kit/prep.py references "<style>"')
        if not row['said']:
            print(proposal.question(row))
        elif a.action == 'study' or os.environ.get('ONE_TAKE_MCP'):
            print(references(here, row))
        else:
            # Shells of agents stop long commands. The work goes on beside them.
            sys.path.insert(0, str(ROOT/'mcp'))
            from jobs import job
            _, ok, text = job([sys.executable, str(Path(__file__).resolve()), 'study'], here, 'Run the same command again to get the result.',
                              ['study', row['code']], wait=90, mcp=False)
            print(text)
            return 0 if ok else 1
        return 0

    if a.action == 'scan':
        rbox = refs.ReferenceBox()
        data = refs.pool(rbox, a.brief, limit=a.limit, lesson_query=a.lesson_query, artist=a.artist)
        if a.json:
            blind = {
                'brief': data['brief'],
                'recordings': [{'id': r['id'], 'about': r.get('about'), 'duration_s': r.get('duration_s')} for r in data['recordings']],
                'lessons': [{'id': r['id'], 'title': r['title'], 'duration_s': r.get('duration_s'), 'chapters': r.get('chapters', 0)} for r in data['lessons']],
            }
            print(json.dumps(blind, ensure_ascii=False, indent=2))
        else:
            print(_format_scan(data))
        return 0

    sbox = SoundBox()
    roles = tuple(r.strip() for r in a.roles.split(',') if r.strip() and r.strip().lower() != 'none')
    data = palette(sbox, a.character, roles=roles, pack_id=a.pack_id,
                   keys=_parse_keys(a.keys), limit=a.limit,
                   instruments=[x.strip() for x in a.instruments.split(',') if x.strip()])
    print(json.dumps(data, ensure_ascii=False, indent=2) if a.json else format_palette(data))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
