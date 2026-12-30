"""Unified preparation and study shell: env -> scan -> study -> palette."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
KIT = Path(__file__).resolve().parent
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

import refs
from soundbox import SoundBox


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
        lines.append(f"{r['id']} | {r['title']} | {refs._fmt_dur(r.get('duration_s'))}")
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
        'Next: .venv/bin/python kit/prep.py study --recordings R01,R02 --lessons L01',
        'Fallback: .venv/bin/python kit/prep.py study --skip',
    ]
    return '\n'.join(lines)


def _format_study(packet, manifest):
    path = Path(packet['report'])
    lines = [
        f"STUDY READY ({manifest['selection_mode']}) | IDs: {', '.join(manifest['selected_ids'])}",
        f"Report: {path}",
        packet['header'],
    ]
    for chapter in packet['chapters']:
        lines.append(chapter['text'])
        for name in chapter['images']:
            lines.append(f"Image: {path.parent / name}")
    lines += [
        '',
        'Next (pick sounds after reading the analysis above):',
        '  .venv/bin/python kit/prep.py palette "<character from analysis>" --roles "808,kick,clap,hat,snare"',
    ]
    return '\n'.join(lines)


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


def palette(box, character, *, roles=('808', 'kick', 'clap', 'hat', 'snare'),
            pack_id=None, keys=None, limit=5):
    """Search packs (and live Surge presets when installed) after study, or import a chosen pack."""
    study_dir = box.root / '.study'
    study_dir.mkdir(exist_ok=True)
    packs_file = study_dir / 'packs.json'
    warning = None
    if not (study_dir / 'reference_ready.json').is_file():
        warning = 'note: run prep.py scan/study first so palette matches the analyzed material.'

    surge_leads = []
    if (ROOT / '.surge' / 'data').exists() and keys:
        try:
            res = box.find(character, keys=keys, limit=limit)
            for m in re.findall(r'pick-[0-9a-f]{12}[^\n]*', str(res)):
                surge_leads.append(m.strip())
        except Exception as exc:
            surge_leads.append(f'unavailable ({type(exc).__name__})')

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
        return dict(mode='imported', warning=warning, pack=chosen, picked=picked,
                    shorten_hints=shorten_hints, surge_leads=surge_leads)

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

    packs_file.write_text(json.dumps({'character': character, 'packs': packs}, ensure_ascii=False, indent=2) + '\n')
    return dict(mode='search', warning=warning, character=character, packs=packs, surge_leads=surge_leads)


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
        lines += [
            '',
            'Next: .venv/bin/python kit/prep.py palette "<character>" --pack P01 --roles "808,kick,clap,hat,snare"',
        ]
        return '\n'.join(lines)

    lines += [f"PALETTE ready: {data['pack']['id']} | {data['pack']['title']}", '', 'Samples:']
    for role, item in data['picked'].items():
        note = f" | note {item['note']}" if item.get('note') else ''
        lines.append(f"  {role:<6} | dur {item['duration_ms']} ms | tail {item['tail_ms']} ms{note} | {item['member']}")
    if data.get('surge_leads'):
        lines += ['', 'Live synth preset leads:']
        lines.extend(f'  {x}' for x in data['surge_leads'][:5])
    lines += ['', 'Starter:']
    lines.append('  from session import Session, Pattern, voice')
    lines.append('  s = Session(144, key="A# minor")')
    for role, item in data['picked'].items():
        lines.append(f"  s.add({role!r}, {item['path']!r}, align=True)")
    for hint in data.get('shorten_hints', ()):
        lines.append(f'  {hint}')
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)

    env_p = sub.add_parser('env', help='Check local Python, FFmpeg, Surge XT and HTDemucs availability')
    env_p.add_argument('--json', action='store_true')

    scan_p = sub.add_parser('scan', help='Collect a blind candidate list (max 20 per group)')
    scan_p.add_argument('brief', help='Style or artist brief')
    scan_p.add_argument('--limit', type=int, default=20)
    scan_p.add_argument('--lesson-query', dest='lesson_query')
    scan_p.add_argument('--json', action='store_true')

    study_p = sub.add_parser('study', help='Prepare and analyze selected IDs (or --skip for auto)')
    study_p.add_argument('--recordings', action='append', default=[])
    study_p.add_argument('--lessons', action='append', default=[])
    study_p.add_argument('--skip', action='store_true')
    study_p.add_argument('--target-recordings', type=int, default=2, dest='target_recordings')
    study_p.add_argument('--target-lessons', type=int, default=1, dest='target_lessons')
    study_p.add_argument('--seconds', type=float, default=60)
    study_p.add_argument('--start', type=float, default=0)
    study_p.add_argument('--json', action='store_true')

    auto_p = sub.add_parser('auto', help='Run scan + auto-select + study in one command (for user terminal handoff)')
    auto_p.add_argument('brief', help='Style or artist brief')
    auto_p.add_argument('--limit', type=int, default=20)
    auto_p.add_argument('--lesson-query', dest='lesson_query')
    auto_p.add_argument('--target-recordings', type=int, default=2, dest='target_recordings')
    auto_p.add_argument('--target-lessons', type=int, default=1, dest='target_lessons')
    auto_p.add_argument('--seconds', type=float, default=60)
    auto_p.add_argument('--start', type=float, default=0)
    auto_p.add_argument('--json', action='store_true')

    pal_p = sub.add_parser('palette', help='Find and import drum/synth sounds matching the analyzed character')
    pal_p.add_argument('character', help='Sound character described after study')
    pal_p.add_argument('--roles', default='808,kick,clap,hat,snare')
    pal_p.add_argument('--pack', dest='pack_id')
    pal_p.add_argument('--keys')
    pal_p.add_argument('--limit', type=int, default=5)
    pal_p.add_argument('--json', action='store_true')

    a = p.parse_args()
    if a.action == 'env':
        status = check_env()
        print(json.dumps(status, indent=2) if a.json else format_env(status))
        return 0

    if a.action == 'auto':
        rbox = refs.ReferenceBox()
        refs.pool(rbox, a.brief, limit=a.limit, lesson_query=a.lesson_query)
        packet, manifest = refs.choose(
            rbox, skip=True,
            target_recordings=a.target_recordings, target_lessons=a.target_lessons,
            seconds=a.seconds, start=a.start,
        )
        if a.json:
            print(json.dumps({'manifest': manifest, 'packet': packet}, ensure_ascii=False))
        else:
            print(_format_study(packet, manifest))
        return 0

    if a.action == 'scan':
        rbox = refs.ReferenceBox()
        data = refs.pool(rbox, a.brief, limit=a.limit, lesson_query=a.lesson_query)
        if a.json:
            blind = {
                'brief': data['brief'],
                'recordings': [{'id': r['id'], 'title': r['title'], 'duration_s': r.get('duration_s')} for r in data['recordings']],
                'lessons': [{'id': r['id'], 'title': r['title'], 'duration_s': r.get('duration_s'), 'chapters': r.get('chapters', 0)} for r in data['lessons']],
            }
            print(json.dumps(blind, ensure_ascii=False, indent=2))
        else:
            print(_format_scan(data))
        return 0

    if a.action == 'study':
        rbox = refs.ReferenceBox()
        packet, manifest = refs.choose(
            rbox, recordings=a.recordings, lessons=a.lessons, skip=a.skip,
            target_recordings=a.target_recordings, target_lessons=a.target_lessons,
            seconds=a.seconds, start=a.start,
        )
        if a.json:
            print(json.dumps({'manifest': manifest, 'packet': packet}, ensure_ascii=False))
        else:
            print(_format_study(packet, manifest))
        return 0

    sbox = SoundBox()
    roles = tuple(r.strip() for r in a.roles.split(',') if r.strip())
    data = palette(sbox, a.character, roles=roles, pack_id=a.pack_id,
                   keys=_parse_keys(a.keys), limit=a.limit)
    print(json.dumps(data, ensure_ascii=False, indent=2) if a.json else format_palette(data))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
