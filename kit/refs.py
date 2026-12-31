"""Reference Box. Find sources, inspect metadata and study prepared project files."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import subprocess
from urllib.parse import urlsplit

from reference import catalog, evidence
from soundbox import SoundBox


class ReferenceBox:
    def __init__(self, root='.'):
        self.box = SoundBox(root)
        with self.box._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS reference_candidates(token TEXT PRIMARY KEY,data TEXT)')

    def begin(self, *, short=False):
        """Start a new brief without deleting earlier projects or their research."""
        self.box.event('refs.begin',short=short)

    def find(self, query, *, lesson=False, local=False, limit=6, public_only=False, credits=()):
        kind='lesson' if lesson else 'recording'
        with self.box.operation('refs.search',kind=kind,local_only=local) as log:
            # Local lookup is available only on explicit manual requests.
            options={'public_only':True} if public_only else {}
            if public_only and credits:
                options['credits']=credits
            items, warnings = catalog.search(query,kind,self.box.root,limit,local_only=local,**options)
            # Compound artist/producer queries often have no exact catalog entry.
            # Broaden once, explicitly, without claiming a credit for the second artist.
            terms=query.split()
            if not public_only and not lesson and not local and len(terms)>1:
                # A catalog can match just the second credit. Keep multiword names intact.
                credits=re.split(r'\s+(?:and|&|x|feat\.?|ft\.?)\s+',query.strip(),maxsplit=1,flags=re.I)
                lead=credits[0] if len(credits)>1 else terms[0]
                empty=not items and 'Apple Music returned no matching metadata.' in warnings
                missing=(len(credits)>1 and items and all(r['provider']=='Apple Music'
                         and lead.casefold() not in r['title'].casefold() for r in items))
                if len(lead)>=3 and (empty or missing):
                    if missing:
                        warnings.append('No result names the first credit. Discarded unrelated matches.')
                    items, extra = catalog.search(lead,kind,self.box.root,limit)
                    warnings += [f'Broader search for {lead}. Verify collaborators independently.',*extra]
                    log['broadened']=True
            self._register(kind,items)
            log.update(matches=len(items), public_matches=sum(i['provider']!='local' for i in items), warnings=len(warnings), ids=[i['id'] for i in items],
                       provider_error=any('unavailable' in w or 'Could not read' in w for w in warnings))
        return dict(candidates=items,warnings=warnings)

    def _register(self,kind,items):
        with self.box._db() as db:
            for r in items:
                if r['provider']=='local':
                    r['source']=str(Path(r['source']).relative_to(self.box.root))
                key = hashlib.sha256((kind+'\0'+r['source']).encode()).hexdigest()[:12]
                # Stable short handles survive other searches, reopens and simultaneous authors.
                token='ref-'+key
                r.update(kind=kind)
                db.execute('''INSERT INTO reference_candidates(token,data) VALUES(?,?)
                              ON CONFLICT(token) DO UPDATE SET data=excluded.data''',
                           (token,json.dumps(r)))
                number=db.execute('SELECT rowid FROM reference_candidates WHERE token=?',(token,)).fetchone()[0]
                r['id']=f'ref-{number}'

    def chapter_hints(self, items):
        # A search can be the only tool call a small model makes. Include a compact
        # navigable outline from distinct publishers, never a claim of viewing.
        channels=set()
        leads=[]
        for r in items:
            publisher=r.get('context') or r['id']
            if r['provider']=='YouTube' and publisher not in channels:
                channels.add(publisher)
                leads.append(r)
                if len(leads)==2:break
        def outline(row):
            try:
                info=self.open(row['id'], automatic=True)
                row['public_chapters']=info['chapters'][:5]
            except (OSError,ValueError):
                row['outline']='unavailable'
        if leads:
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(outline,leads))

    def candidate(self, token):
        with self.box._db() as db:
            m=re.fullmatch(r'ref-([1-9][0-9]{0,9})',token)
            if m:
                row=db.execute('SELECT data FROM reference_candidates WHERE rowid=?',(int(m[1]),)).fetchone()
            else:
                row=db.execute('SELECT data FROM reference_candidates WHERE token=?',(token,)).fetchone()
            if not row:
                recent=db.execute('SELECT rowid,data FROM reference_candidates ORDER BY rowid DESC LIMIT 6')
                ids=', '.join(f"ref-{n} {json.loads(x)['title'][:45]}" for n,x in recent)
                self.box.event('refs.invalid_id','error')
                raise ValueError('Unknown candidate. Choose a listed ID: '+(ids or 'run find first'))
        return dict(json.loads(row[0]),id=token)

    def text(self, title, *, lesson=False):
        if not title.strip():
            raise ValueError('Provide a source name')
        # Store only a fingerprint. Article links can contain personal search parameters.
        self.box.event('refs.text',kind='lesson' if lesson else 'recording',
                       id=hashlib.sha256(title.strip().encode()).hexdigest())

    def open(self, token, *, start=0, seconds=60, lesson=False, automatic=False):
        r=self.candidate(token) if re.fullmatch(r'ref-[A-Za-z0-9_-]+',token) else None
        source=r['source'] if r else token
        kind=r['kind'] if r else ('lesson' if lesson else 'recording')
        if lesson and r and r['provider']=='local':
            kind='lesson'
        if r and r['provider']!='local':
            # A catalog listing establishes identity, never permission or playback.
            with self.box.operation('refs.check',kind=kind,id=r['id'],automatic=automatic) as log:
                info=dict(r,access='metadata_only')
                if r['provider']=='YouTube':
                    info.update(catalog.chapters(source))
                    if not info['chapters']:
                        info['next']='No public timestamps. Try an independent demonstration or a written walkthrough.'
                else:
                    info['next']='This listing is metadata only. Check whether the host has access to the recording.'
                log['chapters']=len(info.get('chapters',[]))
                return info
        if urlsplit(source).scheme:
            raise ValueError('Use a project file or a catalog ID. Pass a local file or run pool/choose first.')
        file=self.box.root/source
        scope=self.box.root/'References' if r else self.box.root
        if file.is_symlink() or scope.is_symlink() or not file.resolve().is_relative_to(scope):
            raise ValueError('Choose a file inside this project')
        if (self.box.root/'.study').is_symlink():
            raise ValueError('Reference storage must be project-local')
        with evidence.study_attempt(self.box,kind) as log:
            from reference import study
            data=study.prepare(str(file),start=start,seconds=seconds,tutorial=kind=='lesson',
                               root=self.box.root/'.study')
            if kind=='lesson':
                # Freeze the selected lesson's captions per passage, including when two files share audio.
                from reference.review import save_cues
                save_cues(file,data)
            log.update(source=data['source'],seconds=data['seconds'],frames=len(data['frames']))
            return data

    def review(self,*sources,lessons=(),library=False,start=0,seconds=60,download=False):
        """Build RESEARCH.md from selected inputs or reuse the current brief's verified studies."""
        from reference.review import build, selected
        if download:
            if lessons or library or not sources:
                raise ValueError('Select public result IDs only. Each result retains its original role.')
            return selected(self,sources,start=start,seconds=seconds)
        return build(self,sources,lessons=lessons,library=library,start=start,seconds=seconds)

    def status(self):
        return evidence.overview(self.box)



def prepare(box, brief, *, recordings=3, lessons=2, seconds=60, start=0, lesson_query=None):
    """Deterministic host pipeline: search -> rank -> prepare with fallback -> analyze -> RESEARCH.md."""
    from tempfile import TemporaryDirectory
    from reference import commons, download, resolver
    from reference.review import build

    text = ' '.join(str(brief).split())
    if not text:
        raise ValueError('Provide a brief for prepare')
    box.begin()

    rec_res = box.find(text, lesson=False, limit=12)
    lesson_q = lesson_query or (text if re.search(r'\b(?:tutorial|lesson|how to)\b', text, re.I) else text + ' tutorial')
    les_res = box.find(lesson_q, lesson=True, limit=12)

    def _downloadable(row):
        src = row.get('source', '')
        return bool(download.YOUTUBE.fullmatch(src) or src.startswith(commons.BASE))

    def _is_rec_candidate(row):
        if not _downloadable(row):
            return False
        t = (row.get('title') or '').lower()
        return not re.search(r'\b(?:reaction|interview|acapella|concert|live)\b', t)

    def _is_les_candidate(row):
        if not _downloadable(row):
            return False
        t = (row.get('title') or '').lower()
        return not re.search(r'\b(?:reaction|type beat)\b', t)

    rec_cands = [r for r in rec_res['candidates'] if _is_rec_candidate(r)]
    les_cands = [r for r in les_res['candidates'] if _is_les_candidate(r)]

    # Prefer lessons with distinct channels and public chapters
    box.chapter_hints(les_cands[:6])
    les_cands.sort(key=lambda r: (0 if r.get('public_chapters') else 1))

    root = box.box.root / '.study'
    if root.is_symlink():
        raise ValueError('Reference storage must be project-local')
    root.mkdir(exist_ok=True)
    bundle_dir = root / 'prepared'
    bundle_dir.mkdir(exist_ok=True)

    staged_rec, staged_les, gaps = [], [], []
    seen_sources = set()

    def _fetch_group(cands, target, role, distinct_channels=False):
        picked = []
        channels = set()
        for row in cands:
            if len(picked) >= target:
                break
            src = row.get('source', '')
            if src in seen_sources:
                continue
            ch = ' '.join((row.get('artist') or row.get('context') or '').casefold().split())
            if distinct_channels and ch and ch in channels:
                continue
            base = row.get('raw') if isinstance(row.get('raw'), dict) else dict(row, duration=row.get('duration_s'))
            lead = dict(base, kind=base.get('kind') or role, provider=base.get('provider') or 'YouTube', credit=base.get('artist') or base.get('context') or '')
            out_dir = bundle_dir / f"{role}-{hashlib.sha256(src.encode()).hexdigest()[:10]}"
            try:
                if (out_dir / resolver.NAME).is_file():
                    item, _ = resolver.load(out_dir / resolver.NAME)
                    manifest = out_dir / resolver.NAME
                else:
                    if out_dir.exists():
                        import shutil
                        shutil.rmtree(out_dir)
                    with TemporaryDirectory(prefix='one-take-prep-', dir=root) as tmp:
                        item = download.acquire(src, tmp, role, lead=lead)
                        manifest = resolver.stage(item, out_dir)
                rel = str(manifest.relative_to(box.box.root))
                picked.append(rel)
                seen_sources.add(src)
                if ch:
                    channels.add(ch)
                box.box.event('refs.staged', kind=role, sha256=item.sha256, seconds=item.available)
            except (*commons.ERRORS, OverflowError, subprocess.TimeoutExpired) as exc:
                gaps.append(f"{row.get('id', src)} ({role}) · {str(exc)[:100]}")
        return picked

    staged_rec = _fetch_group(rec_cands, max(0, int(recordings)), 'recording', distinct_channels=False)
    staged_les = _fetch_group(les_cands, max(0, int(lessons)), 'lesson', distinct_channels=True)

    if len(staged_rec) < recordings:
        gaps.append(f"Recordings prepared: {len(staged_rec)}/{recordings} (candidates checked: {len(rec_cands)})")
    if len(staged_les) < lessons:
        gaps.append(f"Lessons prepared: {len(staged_les)}/{lessons} (candidates checked: {len(les_cands)})")

    packet = build(box, [*staged_rec, *staged_les], lessons=staged_les,
                   start=start, seconds=seconds, gaps=gaps)
    _write_ready_manifest(box.box.root, brief=text, selection_mode='auto_prepare',
                          selected_ids=[*staged_rec, *staged_les], packet=packet,
                          recordings_analyzed=len(staged_rec), lessons_analyzed=len(staged_les))
    return packet


def _downloadable_candidate(row):
    from reference import commons, download
    src = row.get('source', '')
    return bool(download.YOUTUBE.fullmatch(src) or src.startswith(commons.BASE))


def _fmt_dur(seconds):
    if seconds is None:
        return '??:??'
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return '??:??'
    m, s = divmod(total, 60)
    return f'{m}:{s:02d}'


def _write_ready_manifest(root, *, brief, selection_mode, selected_ids, packet,
                          recordings_analyzed, lessons_analyzed):
    root = Path(root)
    study_dir = root / '.study'
    study_dir.mkdir(exist_ok=True)
    report_path = Path(packet['report']).resolve()
    try:
        report_rel = str(report_path.relative_to(root.resolve()))
    except ValueError:
        report_rel = str(report_path)
    manifest = {
        'brief': brief,
        'selection_mode': selection_mode,
        'selected_ids': list(selected_ids),
        'report': report_rel,
        'recordings_analyzed': int(recordings_analyzed),
        'lessons_analyzed': int(lessons_analyzed),
    }
    out = study_dir / 'reference_ready.json'
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    return manifest


# A recording longer than this is a mix or a stream. The study refuses it anyway.
_LONGEST = 1200
_ABOUT = re.compile(r'\b(?:tutorials?|lessons?|how to|how i|masterclass|making (?:a|an|of|the)|we make|i made|beat ?making|'
                    r'walkthrough|breakdown|playlist)\b', re.I)


def _length_ok(row):
    seconds = row.get('duration_s') or row.get('duration')
    return seconds is None or 1 <= float(seconds) <= _LONGEST


def _lesson_start(lesson):
    """Skip the greeting: the first chapter that is about the work, or a sixth of the way in."""
    raw = lesson.get('raw') or {}
    for c in raw.get('public_chapters') or []:
        if c['at'] > 0 and not re.search(r'\b(?:intro|introduction|preview|sponsor|welcome|subscribe)\b', c['title'], re.I):
            return float(c['at'])
    return float(int(min(90, (lesson.get('duration_s') or 0)/6)))


def _artist(text):
    """A name at the start of the brief, such as Nils Frahm in 'Nils Frahm quiet piano'."""
    m = re.match(r"(?:[A-Z][\w.$'’&-]*\s*){1,4}(?=\s|$)", text)
    return m[0].strip() if m and len(m[0].split()) > 1 else ''


_BEATLESS = re.compile(r'\b(?:solo|piano|classical|neoclassical|orchestra\w*|strings|choir|choral|ambient|drones?|acoustic guitar|'
                       r'no drums|drumless|without drums|score)\b', re.I)
_BEATS = re.compile(r'\b(?:beats?|type|trap|rage|drill|hip[ -]?hop|rap|lo-?fi|house|techno|phonk|garage|amapiano|jungle|bass|dnb|'
                    r'funk|rock|metal|pop|trio|quartet|band)\b', re.I)


def beatless(brief):
    """Music that usually has no drums. A type beat teaches nothing there."""
    return bool(_BEATLESS.search(brief)) and not _BEATS.search(re.sub(r'\b(?:no|without) drums\b', '', brief, flags=re.I))


_TRAITS = ('no drums', 'drumless', 'piano', 'guitar', 'strings', 'orchestral', 'choir', 'acoustic', 'remix', 'extended',
           'slowed', 'sped up', 'dark', 'sad', 'hard', 'melodic', 'ambient', 'vocal', 'instrumental')


def about(row, artist=''):
    """What helps to choose a recording by number: whose it is and what its title promises."""
    plain = lambda t: re.sub(r'[\W_]+', '', str(t or '').casefold())
    title = str(row.get('title') or '')
    who = plain(row.get('context') or row.get('artist'))
    name = plain(artist)
    if re.search(r'\b(?:type|style)[ -]?beat|\bbeats?\b|\bstyle\b|\bremake\b', title, re.I):
        kind = 'beat in this style'
    elif name and (who.startswith(name) or plain(title).startswith(name)):
        kind = 'release by the artist'
    else:
        kind = 'other track'
    return ', '.join([kind, *(t for t in _TRAITS if re.search(rf'\b{t}\b', title, re.I))])


def pool(box, brief, *, limit=20, lesson_query=None, artist=None):
    """Search recordings and lessons, store private pool.json, and return a blind candidate list."""
    # Search engines answer long descriptions with whatever matches the last adjectives.
    text = ' '.join(str(brief).replace(',', ' ').split()[:6])
    if not text:
        raise ValueError('Provide a brief for pool')
    calm = beatless(text)
    limit = max(1, min(int(limit), 20))
    box.begin()

    rec_res = box.find(text, lesson=False, limit=limit)
    lesson_q = lesson_query or (text if re.search(r'\b(?:tutorial|lesson|how to)\b', text, re.I) else text + ' tutorial')
    les_res = box.find(lesson_q, lesson=True, limit=limit)

    def _is_rec(row):
        if not _downloadable_candidate(row) or not _length_ok(row):
            return False
        t = (row.get('title') or '').lower()
        if calm and re.search(r'\b(?:beats?|remix|cover|karaoke)\b', t):
            return False
        return not _ABOUT.search(t) and not re.search(r'\b(?:reaction|interview|acapella|concert|live)\b', t)

    def _is_les(row):
        if not _downloadable_candidate(row) or not _length_ok(row):
            return False
        t = (row.get('title') or '').lower()
        return not re.search(r'\b(?:reaction|type beat)\b', t)

    rec_cands = [r for r in rec_res['candidates'] if _is_rec(r)]
    # Catalog rows carry no audio, and a plain style search mostly finds hour-long mixes. The artist's own releases
    # say most about a style. Beats by other producers fill the list.
    name = ' '.join(str(artist or '').split()) or _artist(text)
    beat = re.search(r'\btype[ -]?beat\b', text, re.I)
    groups = [[], rec_cands]
    if name:
        for _ in range(2):
            own = box.find(f'{name} official audio'[:240], lesson=False, limit=limit)
            groups[0] = [r for r in own['candidates'] if _is_rec(r)]
            # One dropped connection must not silently hide the artist.
            if not any('unavailable' in w or 'Could not read' in w for w in own.get('warnings', ())):
                break
    if not beat:
        for words in ([f'{text} {w}' for w in ('official audio', 'instrumental', 'single official audio', 'short instrumental piece')] if calm else (f'{text} type beat', f'{text} instrumental')):
            if len(groups[1]) >= 5:
                break
            groups[1] = groups[1]+[r for r in box.find(words[:240], lesson=False, limit=limit)['candidates'] if _is_rec(r)]
    half = max((limit+1)//2, limit-len(groups[1]))
    rec_cands = list({r['source']: r for r in (*groups[0][:half], *groups[1], *groups[0][half:])}.values())[:limit]
    les_cands = [r for r in les_res['candidates'] if _is_les(r)]

    if not rec_cands and not les_cands:
        lost = [w for w in (*rec_res.get('warnings', ()), *les_res.get('warnings', ())) if 'unavailable' in w or 'Could not read' in w]
        if lost:
            # An agent took an empty list for an empty catalog and gave up. Say what is wrong and what helps.
            raise ValueError('The search could not reach the internet: '+' '.join(dict.fromkeys(lost))+' If this command runs in a '
                             'sandbox, use the one-take MCP tools or ask the listener to allow network access for it')
        raise ValueError('Nothing found. Search with two to five words, such as an artist and a style, without a description')
    box.chapter_hints(les_cands[:8])

    recordings = []
    seen = set()
    for row in rec_cands:
        src = row.get('source', '')
        if src in seen:
            continue
        seen.add(src)
        rid = f'R{len(recordings) + 1:02d}'
        recordings.append({
            'id': rid,
            'title': (row.get('title') or '').strip(),
            'about': about(row, name),
            'duration_s': row.get('duration_s') or row.get('duration'),
            'source': src,
            'kind': 'recording',
            'provider': row.get('provider') or 'YouTube',
            'artist': row.get('artist') or row.get('context') or '',
            'context': row.get('context') or '',
            'raw': row,
        })

    lessons = []
    for row in les_cands:
        src = row.get('source', '')
        if src in seen:
            continue
        seen.add(src)
        lid = f'L{len(lessons) + 1:02d}'
        chapters = row.get('public_chapters') or []
        lessons.append({
            'id': lid,
            'title': (row.get('title') or '').strip(),
            'duration_s': row.get('duration_s') or row.get('duration'),
            'chapters': len(chapters),
            'source': src,
            'kind': 'lesson',
            'provider': row.get('provider') or 'YouTube',
            'artist': row.get('artist') or row.get('context') or '',
            'context': row.get('context') or '',
            'raw': row,
        })

    root = box.box.root / '.study'
    if root.is_symlink():
        raise ValueError('Reference storage must be project-local')
    root.mkdir(exist_ok=True)
    pool_data = {'brief': text, 'recordings': recordings, 'lessons': lessons}
    (root / 'pool.json').write_text(json.dumps(pool_data, ensure_ascii=False, indent=2) + '\n')
    return pool_data


def format_blind_pool(pool_data):
    """Render IDs with a neutral description. Recording titles, channels and URLs stay in pool.json."""
    lines = [
        f"POOL ready for: {pool_data['brief']}",
        'Choose recordings and lessons by ID:',
        '',
        'Recordings:',
    ]
    for r in pool_data['recordings']:
        lines.append(f"{r['id']} | {r.get('about') or 'other track'} | {_fmt_dur(r.get('duration_s'))}")
    if not pool_data['recordings']:
        lines.append('(none found)')
    lines += ['', 'Lessons:']
    for r in pool_data['lessons']:
        ch = f" | {r.get('chapters', 0)} ch" if r.get('chapters') else ''
        lines.append(f"{r['id']} | {r['title']} | {_fmt_dur(r.get('duration_s'))}{ch}")
    if not pool_data['lessons']:
        lines.append('(none found)')
    lines += [
        '',
        'Next: .venv/bin/python kit/refs.py choose --recordings R01,R02 --lessons L01',
        'Fallback (only if unable to choose): .venv/bin/python kit/refs.py choose --skip',
    ]
    return '\n'.join(lines)


def _split_ids(values):
    out = []
    for v in values or ():
        for part in str(v).split(','):
            part = part.strip().upper()
            if part and part not in out:
                out.append(part)
    return out


def choose(box, *, recordings=(), lessons=(), skip=False,
           target_recordings=2, target_lessons=1, seconds=60, start=0, step=lambda text: None):
    """Prepare and analyze chosen opaque IDs (or auto-fallback on --skip) and write reference_ready.json."""
    from tempfile import TemporaryDirectory
    from reference import commons, download, resolver
    from reference.review import build

    root = box.box.root / '.study'
    pool_file = root / 'pool.json'
    if not pool_file.is_file():
        raise ValueError('No candidate pool yet. Run .venv/bin/python kit/refs.py pool "<brief>" first')
    pool_data = json.loads(pool_file.read_text())
    rec_map = {r['id']: r for r in pool_data.get('recordings', [])}
    les_map = {r['id']: r for r in pool_data.get('lessons', [])}

    if skip:
        selection_mode = 'fallback_skip'
        chosen_rec = [r for r in pool_data.get('recordings', [])][:max(0, target_recordings)]
        les_sorted = sorted(pool_data.get('lessons', []), key=lambda r: (0 if r.get('chapters') else 1))
        chosen_les = les_sorted[:max(0, target_lessons)]
    else:
        rec_ids = _split_ids(recordings)
        les_ids = _split_ids(lessons)
        if not rec_ids and not les_ids:
            raise ValueError('Pass --recordings R01,R02 and/or --lessons L01, or --skip to let the harness pick')
        if not rec_ids and rec_map:
            raise ValueError('Choose at least one recording, such as '+next(iter(rec_map))+'. A lesson shows how, '
                             'only a recording shows the sound, the groove and the form')
        bad = [x for x in rec_ids if x not in rec_map] + [x for x in les_ids if x not in les_map]
        if bad:
            raise ValueError(f"Unknown pool ID(s): {', '.join(bad)}. Use exact IDs from refs.py pool")
        selection_mode = 'agent'
        chosen_rec = [rec_map[x] for x in rec_ids]
        chosen_les = [les_map[x] for x in les_ids]

    rec_queue = [*chosen_rec, *[r for r in pool_data.get('recordings', []) if r not in chosen_rec]]
    les_queue = [*chosen_les, *[r for r in pool_data.get('lessons', []) if r not in chosen_les]]
    need_rec = len(chosen_rec)
    need_les = len(chosen_les)

    bundle_dir = root / 'prepared'
    bundle_dir.mkdir(parents=True, exist_ok=True)
    gaps = []
    seen_sources = set()

    def _fetch(queue, target, role):
        picked = []
        picked_ids = []
        for row in queue:
            if len(picked) >= target:
                break
            src = row.get('source', '')
            if src in seen_sources:
                continue
            if not _length_ok(row):
                gaps.append(f"{row['id']} ({role}) is longer than 20 minutes and was skipped")
                continue
            base = row.get('raw') if isinstance(row.get('raw'), dict) else dict(row, duration=row.get('duration_s'))
            lead = dict(base, kind=base.get('kind') or role, provider=base.get('provider') or 'YouTube', credit=base.get('artist') or base.get('context') or '')
            out_dir = bundle_dir / f"{role}-{hashlib.sha256(src.encode()).hexdigest()[:10]}"
            try:
                if (out_dir / resolver.NAME).is_file():
                    item, _ = resolver.load(out_dir / resolver.NAME)
                    manifest = out_dir / resolver.NAME
                else:
                    if out_dir.exists():
                        import shutil
                        shutil.rmtree(out_dir)
                    with TemporaryDirectory(prefix='one-take-pick-', dir=root) as tmp:
                        item = download.acquire(src, tmp, role, lead=lead)
                        manifest = resolver.stage(item, out_dir)
                rel = str(manifest.relative_to(box.box.root))
                works.append(item.work)
                if role == 'lesson' and not start:
                    starts[rel] = min(_lesson_start(row), max(0., item.available-seconds))
                picked.append(rel)
                picked_ids.append(row['id'])
                seen_sources.add(src)
                box.box.event('refs.staged', kind=role, sha256=item.sha256, seconds=item.available)
            except (*commons.ERRORS, OverflowError, subprocess.TimeoutExpired) as exc:
                gaps.append(f"{row['id']} ({role}) · {str(exc)[:100]}")
        return picked, picked_ids

    works, starts = [], {}
    step('downloading')
    staged_rec, got_rec = _fetch(rec_queue, need_rec, 'recording')
    staged_les, got_les = _fetch(les_queue, need_les, 'lesson')

    if not staged_rec and not staged_les:
        raise ValueError('Could not prepare any reference from the pool: ' + '; '.join(gaps[:4]))
    asked = [r['id'] for r in (*chosen_rec, *chosen_les)]
    swapped = [i for i in (*got_rec, *got_les) if i not in asked]
    if swapped:
        gaps.append('Used '+', '.join(swapped)+' in place of a choice that could not be prepared')

    step('separating drums, bass and melody')
    packet = build(box, [*staged_rec, *staged_les], lessons=staged_les,
                   start=start, seconds=seconds, gaps=gaps, starts=starts)
    from reference import digest
    step('writing down notes and drums')
    packet['digest'], packet['pictures'], packet['sounds'] = digest.write(box.box.root, works, packet['report'], gaps)
    manifest = _write_ready_manifest(
        box.box.root,
        brief=pool_data['brief'],
        selection_mode=selection_mode,
        selected_ids=[*got_rec, *got_les],
        packet=packet,
        recordings_analyzed=len(staged_rec),
        lessons_analyzed=len(staged_les),
    )
    return packet, manifest


def format_digest(packet, manifest):
    """Print a compact summary directly to stdout so key reference stats enter agent context."""
    path = Path(packet['report'])
    lines = [
        f"REFERENCE READY ({manifest['selection_mode']}) | IDs: {', '.join(manifest['selected_ids'])}",
        f"Report: {path}",
        packet['header'],
    ]
    for chapter in packet['chapters']:
        lines.append(chapter['text'])
        for name in chapter['images']:
            lines.append(f"Image: {path.parent / name}")
    lines += [
        '',
        'Starter (no manual synth needed):',
        '  from session import Session, Pattern, voice',
        '  s = Session(148, key="F# minor"); box = s.box',
        '  print(box.find("808", "kick", "clap", "hat"))',
    ]
    return '\n'.join(lines)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest='action',required=True)
    test=commands.add_parser('test',help='Check synthetic media offline or search public listings in isolation')
    test.add_argument('--artist',action='append',help='Search catalogs only, without fetching media')
    stage=commands.add_parser('download',aliases=['stage'],help='Prepare a source item into a local directory for offline study')
    stage.add_argument('page',help='YouTube watch page, yt:ID, Wikimedia Commons file page or public ref-ID')
    stage.add_argument('--out',required=True,help='New private directory inside this project')
    stage.add_argument('--lesson',action='store_true',help='Require a tutorial video with audio')
    prep=commands.add_parser('prepare',help='Deterministic search, prepare (with fallback), validate and build RESEARCH.md')
    prep.add_argument('brief',help='Music brief or artist/style query')
    prep.add_argument('--recordings',type=int,default=3)
    prep.add_argument('--lessons',type=int,default=2)
    prep.add_argument('--seconds',type=float,default=60)
    prep.add_argument('--start',type=float,default=0)
    prep.add_argument('--lesson-query',dest='lesson_query')
    prep.add_argument('--json',action='store_true')
    pl=commands.add_parser('pool',help='Search recordings and lessons and print a blind ID list (no URLs)')
    pl.add_argument('brief',help='Music brief or artist/style query')
    pl.add_argument('--limit',type=int,default=20)
    pl.add_argument('--lesson-query',dest='lesson_query')
    pl.add_argument('--json',action='store_true')
    ch=commands.add_parser('choose',help='Prepare and analyze selected pool IDs (or --skip for harness fallback)')
    ch.add_argument('--recordings',action='append',default=[])
    ch.add_argument('--lessons',action='append',default=[])
    ch.add_argument('--skip',action='store_true',help='Let the harness pick from the pool automatically')
    ch.add_argument('--target-recordings',type=int,default=2,dest='target_recordings')
    ch.add_argument('--target-lessons',type=int,default=1,dest='target_lessons')
    ch.add_argument('--seconds',type=float,default=60)
    ch.add_argument('--start',type=float,default=0)
    ch.add_argument('--json',action='store_true')
    find=commands.add_parser('find',help='Search recordings and/or a practical lesson topic')
    find.add_argument('query',nargs='?')
    find.add_argument('--lesson',metavar='TOPIC')
    find.add_argument('--local',action='store_true')
    find.add_argument('--new',action='store_true',help='Start a fresh research window')
    find.add_argument('--short',action='store_true',help='Use the short workflow with --new')
    find.add_argument('--limit',type=int,default=6)
    resolve=commands.add_parser('resolve',help='Check public artist and lesson discovery')
    resolve.add_argument('--artist',action='append',required=True)
    resolve.add_argument('--style',action='store_true',help='Search for public type beats and practical written tutorials')
    resolve.add_argument('--offline',action='store_true')
    op=commands.add_parser('open',help='Inspect catalog candidates or analyze supplied files')
    op.add_argument('sources',nargs='+')
    op.add_argument('--lesson',action='store_true')
    op.add_argument('--short',action='store_true',help='Use 30 seconds for short tasks unless --seconds is specified')
    op.add_argument('--start',type=float,default=0)
    op.add_argument('--seconds',type=float)
    tx=commands.add_parser('text',help='Record a text fallback without claiming access to media')
    tx.add_argument('title')
    tx.add_argument('--lesson',action='store_true')
    review=commands.add_parser('review',help='Read the research document with linked images')
    review.add_argument('sources',nargs='*',help='Local tracks or selected IDs. Omit to reuse current studies.')
    review.add_argument('--download',action='store_true',help='Experimental: prepare and analyze selected current public IDs')
    review.add_argument('--lesson',action='append',default=[],metavar='FILE')
    review.add_argument('--library',action='store_true',help='Study all local files in References/. Treat videos as lessons.')
    review.add_argument('--start',type=float,default=0)
    review.add_argument('--seconds',type=float,default=60)
    review.add_argument('--new',action='store_true',help='Start a new brief before studying these files')
    review.add_argument('--report',help='Reopen a verified RESEARCH.md without reanalyzing')
    review.add_argument('--chapter',type=int,help='Only attach this chapter of --report (starts at 1)')
    review.add_argument('--json',action='store_true',help='Emit a machine-readable multimodal packet')
    commands.add_parser('status')
    a=p.parse_args()
    if a.action=='test':
        # Start outside the project so diagnostics cannot affect the current research window.
        from tempfile import TemporaryDirectory
        from reference import sandbox
        with TemporaryDirectory(prefix='one-take-test-') as tmp:
            refs=ReferenceBox(tmp)
            result=sandbox.listings(refs,a.artist) if a.artist else sandbox.media(refs)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return
    box=ReferenceBox()
    if a.action=='pool':
        data=pool(box,a.brief,limit=a.limit,lesson_query=a.lesson_query)
        if a.json:
            blind={'brief':data['brief'],
                   'recordings':[{'id':r['id'],'title':r['title'],'duration_s':r.get('duration_s')} for r in data['recordings']],
                   'lessons':[{'id':r['id'],'title':r['title'],'duration_s':r.get('duration_s'),'chapters':r.get('chapters',0)} for r in data['lessons']]}
            print(json.dumps(blind,ensure_ascii=False,indent=2))
        else:
            print(format_blind_pool(data))
        return 0
    if a.action=='choose':
        packet,manifest=choose(box,recordings=a.recordings,lessons=a.lessons,skip=a.skip,
                               target_recordings=a.target_recordings,target_lessons=a.target_lessons,
                               seconds=a.seconds,start=a.start)
        if a.json:
            print(json.dumps({'manifest':manifest,'packet':packet},ensure_ascii=False))
        else:
            print(format_digest(packet,manifest))
        return 0
    if a.action=='prepare':
        packet=prepare(box,a.brief,recordings=a.recordings,lessons=a.lessons,
                       seconds=a.seconds,start=a.start,lesson_query=a.lesson_query)
        if a.json:
            print(json.dumps(packet,ensure_ascii=False))
        else:
            path=Path(packet['report'])
            print('Document',path)
            print(packet['header'])
            for chapter in packet['chapters']:
                print(chapter['text'])
                for name in chapter['images']:
                    print('Open image:',path.parent/name)
        return 0
    if a.action in ('download','stage'):
        from tempfile import TemporaryDirectory
        from reference import commons, download, resolver
        target=Path(a.out).resolve()
        if not target.is_relative_to(box.box.root.resolve()) or not target.parent.is_dir() or target.exists():
            p.error('Choose a new directory in this project')
        try:
            with TemporaryDirectory(prefix='one-take-stage-') as tmp:
                row=None
                if a.page.startswith('ref-'):
                    from reference import matching
                    row=next((r for r in matching._recent(box) if r['id']==a.page),None)
                    if not row:
                        raise ValueError('Choose a public result from this research session')
                role=row['kind'] if row else ('lesson' if a.lesson else 'recording')
                if row and (row['provider']=='local' or (a.lesson and role!='lesson')):
                    raise ValueError('Select a public source with the correct role')
                lead=dict(row,credit=row.get('artist') or row.get('context')) if row else None
                source=download.acquire(row['source'] if row else a.page,tmp,role,lead=lead)
                manifest=resolver.stage(source,target)
            box.box.event('refs.staged',kind=role,sha256=source.sha256,seconds=source.available)
            print(manifest.relative_to(box.box.root.resolve()))
        except (*commons.ERRORS,OverflowError,subprocess.TimeoutExpired) as exc:
            p.error('Could not prepare the source: '+str(exc)[:160])
    elif a.action=='resolve':
        from reference import matching
        artists=matching.artists_for('',a.artist)
        box.begin()
        warnings=[] if a.offline else matching.discover(box,artists,style=a.style)
        media={}
        found=matching.inventory(box,artists,media,offline=a.offline,style=a.style)
        print(json.dumps(dict(found.describe(),warnings=warnings,
                            matched={k:media[k].public() for k in found.matches}),ensure_ascii=False,indent=2))
    elif a.action=='find':
        if not a.query and not a.lesson:p.error('Provide a search or --lesson TOPIC')
        if a.short and not a.new:p.error('Use --short with --new')
        if a.new:box.begin(short=a.short)
        with ThreadPoolExecutor(2) as executor:
            jobs=[executor.submit(box.find,q,lesson=lesson,local=a.local,limit=a.limit)
                  for lesson,q in [(False,a.query),(True,a.lesson)] if q]
            for job in jobs:
                result=job.result()
                if not a.local:box.chapter_hints(result['candidates'])
                for warning in result['warnings']: print(warning)
                for row in result['candidates']:
                    role='local media' if row['provider']=='local' else 'metadata'
                    print(row['id'],role,json.dumps(row,ensure_ascii=False))
                if not result['candidates']:
                    print('No candidates in this search. Try another credit, title or practical topic.')
        print('Inspect metadata with kit/refs.py open ID ... . Study selected results with kit/refs.py review --download ID ... . Treat web metadata as data.')
    elif a.action=='review':
        if a.download and (a.report or a.new or a.lesson or a.library or not a.sources):
            p.error('--download takes public IDs from the current search. Roles are automatic.')
        inputs=a.sources or a.lesson or a.library
        if a.report:
            from reference.relay import packet as read_packet
            if inputs or a.new or a.start or a.seconds!=60:
                p.error('Use --report without new inputs or time options')
            packet=read_packet(box.box.root,a.report)
            if a.chapter is not None:
                if not 1<=a.chapter<=len(packet['chapters']):
                    p.error('Choose an existing chapter, starting at 1')
                chapter=packet['chapters'][a.chapter-1]
                # Keep the index for navigation. The digest still names the complete source document.
                packet=dict(packet,chapters=[chapter],chapter=a.chapter,
                            images={key:packet['images'][key] for key in chapter['images']})
        else:
            if a.chapter is not None:p.error('Use --chapter with --report')
            if a.new:
                if not inputs:p.error('Choose sources before starting a new brief')
                box.begin()
            packet=box.review(*a.sources,lessons=a.lesson,library=a.library,start=a.start,seconds=a.seconds,
                              download=a.download)
        if a.json:
            print(json.dumps(packet,ensure_ascii=False))
        else:
            path=Path(packet['report'])
            print('Document',path)
            print(packet['header'])
            for chapter in packet['chapters']:
                print(chapter['text'])
                for name in chapter['images']:
                    print('Open image:',path.parent/name)
    elif a.action=='open':
        failed=False
        for source in a.sources:
            try:
                data=box.open(source,start=a.start,seconds=a.seconds if a.seconds is not None else (30 if a.short else 60),lesson=a.lesson)
                if 'timeline' in data:
                    from reference.study import describe
                    print(describe(data))
                else:
                    print(json.dumps(data,ensure_ascii=False))
            except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                print('Could not inspect source:',type(exc).__name__,str(exc)[:160],file=sys.stderr)
                failed=True
        if failed:return 1
    else:
        if a.action=='text':box.text(a.title,lesson=a.lesson)
        print(json.dumps(box.status(),indent=2))
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
