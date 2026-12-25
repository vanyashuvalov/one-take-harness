"""Play a bank, bring another performance into a real phrase, keep or undo."""
from collections.abc import Mapping
from hashlib import sha256
import json
from pathlib import Path
import re

from multisample import Bank
from score import key


def instrument(box, source, *, keys=None, title=None, **env):
    """Source can be local roots, a directory, a public search, a result or a pinned instrument."""
    import banksearch
    with box.operation('instrument.open') as log:
        if isinstance(source, str) and re.fullmatch('bank-[a-f0-9]{24}', source):
            # Recall the exact recordings and envelope heard in the earlier session,
            # even if the upstream bank or a local file has changed.
            with box._db() as db:
                row = db.execute('SELECT data FROM instruments WHERE ref=?', (source,)).fetchone()
            if row is None:
                raise KeyError('Instrument is not pinned to this project')
            spec = json.loads(row[0])
            result = Bank(box, {int(k):v for k,v in spec['files'].items()},
                          title=title or spec['title'], **{**spec['env'], **env}).take(spec['take'])
            result.provider_id = spec['provider']
        elif isinstance(source, (Mapping, Path)) or isinstance(source, str) and Path(source).is_dir():
            result = Bank(box, source, title=title, **env)
        else:
            if isinstance(source, str):
                if ':' in source:
                    source = banksearch.lookup(source)
                else:
                    hits = box.instruments(source, limit=1)
                    if not hits:
                        raise ValueError('No banks matched. Try different words or supply local roots.')
                    source = hits[0]
            if keys is not None:
                keys = [round(key(k)) for k in keys]
            roots = banksearch.fetch(source, box, keys=keys)
            result = Bank(box, roots, title=title or source.title, **env)
            result.provider_id = source.id
            result.follow_score = True
        log.update(ref=remember(box, result), ids=result.ids, provider=getattr(result,'provider_id',None))
        return result


def remember(box, bank):
    spec = bank.recipe()
    text = json.dumps(spec, sort_keys=True, allow_nan=False)
    ref = 'bank-'+sha256(text.encode()).hexdigest()[:24]
    with box._db() as db:
        db.execute('INSERT OR IGNORE INTO instruments VALUES(?,?)', (ref, text))
    bank.ref = ref
    return ref


def phrase_keys(session, part, start, end):
    if session[part].mode=='legato':
        from playing import groups_for
        notes = [e for e in session.song.events if e.part==part and e.key is not None]
        # A slide plays the first recording continuously. Never log the later
        # target pitches as separate recordings that the producer actually used.
        return [g[0].key for g in groups_for(session.song,notes,'legato')
                if g[0].beat<end and g[-1].beat+g[-1].duration>start]
    return [e.key for e in session.song.events if e.part == part and e.key is not None
            and e.beat < end and e.beat+e.duration > start]


def sample_items(bank, keys, label, **extra):
    """One item per distinct source actually assigned to the notes in this window."""
    groups = {}
    for note in dict.fromkeys(keys):
        groups.setdefault(bank.at(note).stem, []).append(note)
    return [dict(id=uid, kind='source', label=str(label), notes=notes,
                 bank=bank.title, **extra) for uid, notes in groups.items()]


def _identity(player):
    if hasattr(player, 'cuts'):  # A loop
        return player.cache_key()
    import surge
    if isinstance(player,surge.Patch):
        return ('surge',player.row['sha256'],tuple(player.values),player.voices,player.tune)
    if isinstance(player, Bank):
        return ('bank', tuple((n, player.at(n)) for n in player.roots), tuple(sorted(player._env.items())),tuple(sorted(player.cents.items())))
    if getattr(player,'sample_path',None) is not None:
        return ('sample', player.sample_path, player.root)
    return ('custom', id(player))


def _anchor(player, note):
    if isinstance(player, Bank):
        return player.at(note)
    return getattr(player, 'sample_path', None)


def _pitched(box, current, query, within, keys, limit, diverse, errors):
    # A local selection never publishes the lane name or searches outside the supplied set.
    if within is None:
        if not query:
            raise ValueError('Supply public instrument terms or within={label: player}')
        if hasattr(current, 'cuts'):
            raise ValueError('This part plays a loop. Compare loops: within={"other": loop(path, bars=2)}')
        options = {h.id:h for h in box.instruments(query,limit=limit+2)}
    else:
        if not isinstance(within, Mapping):
            raise ValueError('Use within={label: player} for pitched parts')
        options = within
    seen = {_identity(current)}
    candidates = {}
    for name, value in options.items():
        if not isinstance(name,str) or name == 'current':
            raise ValueError('Use text labels other than current')
        if getattr(current, 'provider_id', None) and getattr(value,'id',None)==current.provider_id:
            continue
        try:
            player = value if callable(value) else box.instrument(value, keys=keys)
        except (OSError, ValueError, KeyError) as exc:
            errors[name] = type(exc).__name__
            continue
        identity = _identity(player)
        if identity not in seen:
            seen.add(identity)
            candidates[name] = player
        if within is None and len(candidates) >= limit:
            break
    # Compare timbre near the middle of the played pitches. This orders previews only.
    # Distinct instruments may share this one recording, so keep all other choices.
    note = sorted(keys)[len(keys)//2]
    anchor = _anchor(current,note)
    refs = {k:_anchor(v,note) for k,v in candidates.items()}
    if anchor is not None and any(v is not None for v in refs.values()):
        files = [v for v in refs.values() if v is not None]
        close = box.near(anchor, within=files, limit=len(files))
        if diverse and len(close)>2:
            close = close[:1] + box.near(close[0], within=close[1:], diverse=True, limit=len(close)-1)
        order = {path:i for i,path in enumerate(close)}
        candidates = dict(sorted(candidates.items(),key=lambda x:order.get(refs[x[0]],len(order))))
    return dict(list(candidates.items())[:limit])


class Audition(dict):
    """A reel remains JSON-compatible. Keeping a source is a separate, reversible edit."""
    def __init__(self, session, part, options, report, errors):
        super().__init__(report, errors=errors)
        self._session, self._part, self._options = session, part, options
        self['recall'] = {k:remember(session.box,v) if isinstance(v,Bank)
                          else v.stem if isinstance(v,Path) else getattr(v,'ref',None) for k,v in options.items()}

    def keep(self, label):
        s, part = self._session, self._part
        if s[part].source is not self._options['current']:
            raise ValueError('The instrument changed since this audition')
        return s[part] if label=='current' else s.swap(part,self._options[label])


def audition(s, part, query=None, *, within=None, bar=0, bars=1, limit=None,
             diverse=True, match=True, _blind=False, _reel=False, **search):
    """Search, audition and optionally retain sounds on the actual scored phrase."""
    box = s.box
    start,end = s._span(bar,bars)
    s._cover([part])
    current = s[part].source
    if limit is None:  # Play everything the caller chose, or two finds.
        limit = min(8,max(2,len(within))) if isinstance(within,(Mapping,list,tuple,set)) else 2
    if not 1 <= limit <= 8:
        raise ValueError('Use 1..8 alternatives')
    if query is not None and within is not None:
        raise ValueError('Use a public query or an explicit local set')
    errors = {}
    with box.operation('instrument.audition', part=part, bar=bar, bars=bars,
                       pitched=callable(current), online=query is not None) as log:
        if callable(current):
            if search:
                raise ValueError('Hit filters apply to percussion. Use within for custom players.')
            keys = phrase_keys(s,part,start,end)
            if not keys:
                raise ValueError('Select a phrase containing notes from this instrument')
            picks = _pitched(box,current,query,within,keys,limit,diverse,errors)
        else:
            # Never turn a private strip label into a public query by default.
            anchor = getattr(s[part], '_sound_id', None)
            picks = box.alternatives(query or part, within=within, like=anchor, limit=limit,
                                     diverse=diverse, online=query is not None, **search)
            errors.update(picks.errors)
        if not callable(current) and isinstance(within,Mapping):
            # Keep the producer's labels usable by trial.keep across both input types.
            if 'current' in within or any(not isinstance(k,str) for k in within):
                raise ValueError('Use text labels other than current')
            labels = {}
            for label,source in within.items():
                labels.setdefault(box.info(source)['id'],label)
            picks = {labels[path.stem]:path for path in picks.values()}
        if callable(current) and s[part].follow:
            line = phrase_keys(s,part,float('-inf'),float('inf'))
            picks = {k:cover(box,v,line) for k,v in picks.items()}
        log.update(count=len(picks), failures=len(errors))
        if not picks:
            raise ValueError(f'No distinct alternatives. Try another source or local set. {errors}')
        options = {'current':current, **picks}
        if _blind:
            from blind import session_trial
            return session_trial(s, part, options, start, end, errors, _reel)
        report = s.compare(part, sources=options, bar=bar, bars=bars, match=match,
                           folder=box.root/'.takes', _errors=errors)
        options = {k:v for k,v in options.items() if k in report['starts_s']}
        result = Audition(s,part,options,report,errors)
        log.update(clip=Path(report['file']).parent.name, recall=result['recall'])
        return result


def cover(box, player, keys, *, retry=False):
    """Extend only a live public instrument, never a recalled recipe or a local one-shot."""
    if not isinstance(player,Bank) or not getattr(player,'follow_score',False):
        return player
    import banksearch
    import warnings
    from http.client import HTTPException
    import soundfile as sf
    used = {round(k) for k in keys if 0<=k<=127}
    missing = used - set(player.roots) - (set() if retry else getattr(player,'_tried',set()))
    if not missing:
        return player
    provider = player.provider_id
    # Budget applies to the complete instrument. A passage can be extended after
    # audition without fetching every chromatic pitch or replacing earlier recordings.
    limit = 12 if provider.startswith('VSCO:') else 16
    free = limit-len(player.roots)
    if free<=0:
        return player
    chosen = []
    for _ in range(min(free,len(missing))):
        covered = [*player.roots,*chosen]
        k = max(missing,key=lambda n:(min(abs(n-r) for r in covered),-n))
        chosen.append(k)
        missing.remove(k)
    with box.operation('instrument.cover',provider=provider,requested=len(chosen)) as log:
        try:
            if provider.startswith('VSCO:'):
                import vsco
                extra = vsco.load(provider,box,keys=sorted(chosen)).roots
            else:
                extra = banksearch.fetch(provider,box,keys=sorted(chosen))
        except (OSError,KeyError,ValueError,HTTPException,sf.SoundFileError) as exc:
            # Keep the last audible patch on a network failure. Avoid repeated
            # requests per stem. A fresh sketch or explicit retry may try again.
            log.update(fallback=type(exc).__name__)
            warnings.warn(f'Using existing roots for {player.title}: {type(exc).__name__}',stacklevel=2)
            extra = {}
        paths = dict(extra)
        paths.update(player._paths)
        if len(paths)>len(player.roots):
            out = Bank(box,paths,title=player.title,**player._env).take(player._take)
            out.provider_id = provider
            out.follow_score = True
            log.update(ref=remember(box,out),roots=len(out.roots))
        else:
            from copy import copy
            out = copy(player)
        out._tried = getattr(player,'_tried',set()) | set(chosen)
        return out


def coverage(session, part):
    """Report actual source reach, without inventing a sustain loop or rating a timbre."""
    from music import SR, load
    player = session[part].source
    if not isinstance(player,Bank):
        raise ValueError('Coverage needs a mapped instrument')
    notes = [e for e in session.song.events if e.part==part and e.key is not None]
    if session[part].mode=='legato':
        keys = phrase_keys(session,part,float('-inf'),float('inf'))
        return dict(player.describe(keys),short_gates=None,first_short=[],ref=player.ref,
                    continuous=True)
    info = player.describe([e.key for e in notes])
    # Physical file length is an upper bound. The recording may decay much earlier.
    gaps = []
    for e in notes:
        shift = e.key-player._nearest(e.key)
        seconds = len(load(player.at(e.key)))/SR/2**(shift/12)
        gate = e.duration*60/session.song.bpm
        if gate-seconds>1/SR:
            gaps.append(dict(beat=e.beat,key=e.key,short_ms=round(1000*(gate-seconds),2)))
    return dict(info,short_gates=len(gaps),first_short=gaps[:5],ref=player.ref)
