"""Shortlists for one musical role. Remote search sees public terms only."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from http.client import HTTPException
import json
from pathlib import Path
import re

import numpy as np
import soundfile as sf

import samples


class Choices(dict):
    """A Session.compare source dictionary. Keys remain usable in the next process."""
    def __init__(self):
        super().__init__()
        self.cards = {}
        self.errors = {}

    def __str__(self):
        return json.dumps(dict(choices=self.cards, errors=self.errors), ensure_ascii=False)

    def audition(self, session, part, *, bar=0, bars=1, players=None, match=True):
        """Include the current strip. Tuned instruments need their own playable voices."""
        current = session[part].source
        if callable(current) and players is None:
            raise ValueError('Provide players={id: voice(path, root=...)} for pitched parts')
        choices = self if players is None else players
        if not choices or not choices.keys() <= self.keys():
            raise ValueError('Choose at least one returned ID')
        if players is None:
            # A shortlist often includes the current snare. Do not present it twice.
            uid = getattr(session[part], '_sound_id', None)
            choices = {k:v for k,v in choices.items() if uid is None or v.stem != uid}
            if not choices:
                raise ValueError('Only the current recording remains. Try another source.')
        with session.box.operation('alternatives.audition', part=part, ids=list(choices)) as log:
            result = session.compare(part, sources={'current': current, **choices}, bar=bar,
                                     bars=bars, match=match, folder=session.box.root/'.takes')
            log['clip'] = Path(result['file']).parent.name
            return result


def _words(text):
    text = re.sub(r'hi[ _-]?hat', 'hat', text.lower())
    return set(re.findall('[a-z]+', text))


def _matches(role, text):
    terms = _words(text)
    return all(w in terms or w+'s' in terms for w in _words(role))


def eligible(origins):
    # A scan can race an explicit import. The later presence of an unlabelled
    # path must not silently promote a known preview or a rendered take.
    if any(x['action'] in ('export', 'reference', 'tutorial', 'render') for x in origins):
        return False
    kinds = {x['credit'].get('kind') for x in origins}
    if 'preview' in kinds and 'original' not in kinds:
        return False
    blocked = {'reference','references','ref','refs','tutorial','tutorials','tut','render','renders',
               'draft','drafts','exports','preview','previews','takes','final','mixdown','stems'}
    return not any(blocked & _words(x['name']) for x in origins)


def project(box, role=None, max_seconds=None):
    """Local discovery ignores explicitly reserved material. Direct playback is unrestricted."""
    box.refresh()
    with box._db() as db:
        origins = {}
        for row in db.execute('SELECT id,name,credit,action FROM origins ORDER BY seq'):
            origins.setdefault(row['id'], []).append(dict(row, credit=json.loads(row['credit'])))
        for row in db.execute("SELECT id,data FROM sounds WHERE status='ready' ORDER BY id"):
            history = origins.get(row['id'], [])
            if not history or not eligible(history):
                continue
            if role is not None and not any(_matches(role, ' '.join((
                    x['name'], x['credit'].get('title') or '', ' '.join(x['credit'].get('tags') or []))))
                    for x in history):
                continue
            data = json.loads(row['data'])
            if max_seconds is None or data['file_seconds'] <= max_seconds:
                yield row['id'], data


def _fetch(box, hits, errors):
    def original(hit):
        # Never fall back to an audition preview or relabel an unrelated original.
        with box.operation('alternatives.original', provider=hit.id.split(':')[0]) as log:
            path = samples.use(hit, folder=box.root/'.samples')
            pinned = box.add(path, credit=dict(asdict(hit), kind='original'))
            log['id'] = pinned.stem
            return pinned

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [(h, pool.submit(original, h)) for h in hits]
        for h, job in jobs:
            try:
                yield job.result()
            except (ValueError, OSError, OverflowError, HTTPException, sf.SoundFileError, KeyError) as exc:
                errors[h.id] = type(exc).__name__ + (f' {exc.code}' if hasattr(exc, 'code') else '')


def _wave(path):
    x, _ = sf.read(path, dtype='float32', always_2d=True)
    return x / max(float(np.abs(x).max()), 1e-12)


def _distinct(box, ordered, rows, anchor, limit):
    # Check raw waveforms only on equal shapes. A peak-normalized copy should
    # not use up a slot. Different strikes with similar spectra still count.
    seen = {}
    kept = []
    for uid in ([anchor] if anchor else []) + ordered:
        row = rows[uid]
        key = row['rate'], row['channels'], row['file_seconds']
        group = seen.setdefault(key, [])
        if group and key[-1] <= 30:
            x = _wave(box.path(uid))
            if any(x.shape == y.shape and np.allclose(x,y,rtol=0,atol=0.0002)
                   for y in (_wave(box.path(prior)) for prior in group)):
                continue
        group.append(uid)
        if uid != anchor:
            kept.append(uid)
            if len(kept) == limit:
                break
    return kept


def find(box, role, *, query, like, within, online, limit, diverse, max_seconds, sources, allow_by):
    from soundprofile import neighbors
    from soundview import card
    # A search cap should never silently drop a recording the player chose by hand.
    explicit_limit = max_seconds
    if max_seconds is None:
        max_seconds = 6
    if not isinstance(role, str) or not role.strip() or not 1 <= limit <= 8 or max_seconds <= 0:
        raise ValueError('Supply a role, limit 1..8 and positive max_seconds')
    if online is None:
        online = within is None or query is not None
    if online and (not (query or role).strip() or '/' in (query or role) or '\\' in (query or role)):
        raise ValueError('Use a public instrument term, never a path')
    out = Choices()
    with box.operation('alternatives', online=online, diverse=diverse) as log:
        anchor = box.info(like) if like is not None else None
        if anchor and not anchor['analysis']:
            raise ValueError('Analysis unavailable for the anchor')
        if within is None:
            # Empty or non-English role tokens cannot safely identify local sources by filename.
            rows = dict(project(box, role, max_seconds)) if _words(role) else {}
        else:
            items = within.values() if isinstance(within, dict) else within
            if isinstance(items, (str, Path, np.ndarray)):
                items = [items]
            rows = {}
            for item in items:
                record = box.info(item)
                data = record['analysis']
                if data and (explicit_limit is None or data['file_seconds'] <= explicit_limit):
                    rows[record['id']] = data
        log['local'] = len(rows)
        if online:
            # Filtering on the search API would drop packs with no duration metadata.
            # Enforce the same limit on decoded originals from every provider.
            found = samples.search(query or role, sources=sources or ('freesound','packs','openverse'),
                                   limit=max(8, limit*2), allow_by=allow_by)
            out.errors.update(found.errors)
            log['found'] = found.counts
            available = [h for h in found if h.original_url and
                         (h.seconds is None or h.seconds <= max_seconds)]
            # Favor direct role matches over ambiguous uploader tags, preserving
            # provider interleaving within each group. Terms can be instrument aliases.
            available.sort(key=lambda h: not _matches(role, h.title+' '+' '.join(h.tags)))
            batch = available[:min(limit+1, 8)]
            log['requested'] = len(batch)
            for path in _fetch(box, batch, out.errors):
                data = box.info(path)['analysis']
                if data and data['file_seconds'] <= max_seconds:
                    rows[path.stem] = data
        uid = anchor['id'] if anchor else None
        rows.pop(uid, None)
        log.update(anchor=uid, pool=len(rows), failures=len(out.errors))
        # Keep a close match as well as contrasting options when the user supplies an anchor.
        ref = anchor['analysis'] if anchor else None
        order = neighbors(ref, rows, len(rows), False)
        if diverse and order:
            first = order[0]
            rest = {k:v for k,v in rows.items() if k != first}
            order = [first] + neighbors(rows[first], rest, min(len(rest), 3*limit), True) + order[1:]
            order = list(dict.fromkeys(order))
        if anchor:
            rows[uid] = ref
        selected = _distinct(box, order, rows, uid, limit)
        log['results'] = selected
        for key in selected:
            detail = box.info(key)
            history = detail['origins']
            credit = next((x['credit'] for x in reversed(history) if x['credit'].get('kind')=='original'), {})
            data = rows[key]
            label = key[:12]
            out[label] = box.path(key)
            out.cards[label] = dict(name=credit.get('title') or history[-1]['name'],
                                    source=credit.get('id','local'), license=credit.get('license','check origin'),
                                    **card(data))
    return out
