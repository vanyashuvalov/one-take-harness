"""One metadata search for several ways to play a part. Only pick() fetches audio."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from dataclasses import asdict, dataclass
from hashlib import sha256
from http.client import HTTPException
from itertools import zip_longest
import json
import re
from urllib.parse import urlsplit
import warnings

import soundfile as sf

import banksearch
import samples
from score import key
import vsco
import surge
import acoustic
import license_policy
import patchtags
from patchtags import words

# Named drums skip the broad synth search below. Do not add 808 here. A pitched
# 808 is also a synth sound, so it must keep that route.
_DRUMS = re.compile(r'\b(?:drum|snare|kick|clap|hat|hi-hat|hihat|ride|cymbal|tom|breakbeat|percussion|kit)s?\b',re.I)
# Words that make a publisher's kit worth showing beside the direct hits.
_KITS = re.compile(_DRUMS.pattern+r'|\b(?:tr-?)?(?:808|909|707|606)s?\b|\b(?:perc|rim|rimshot|sidestick|shaker|'
                   r'tambourine|cowbell|conga|bongo|clave|timbale|woodblock|snap|crash|amen|break|one[- ]?shot)s?\b'
                   r'|\bcrashes\b',re.I)
_ROUTES = dict(surge='Surge XT',acoustic='Composer acoustics',sfz='VSCO',bank='web banks')


@dataclass(frozen=True)
class LocalHit:
    id: str
    title: str
    sha256: str
    source: str = 'Surge XT'
    license: str = 'local'


def _acoustics(query,limit):
    wanted=words(query)-{'acoustic','composer'}
    hits=[]
    for row in acoustic.catalog()[1]:
        name=row['name']
        score=len(wanted & words(name))*2+len(wanted & words(row['category']))
        if score or not wanted:
            hits.append((score,LocalHit(row['id'],name,acoustic.signature(row),'Composer',license_policy.COMPOSER_TERMS)))
    return [h for _,h in sorted(hits,key=lambda x:x[0],reverse=True)[:limit]]


def _synths(query,limit):
    """Match the words of names, categories and measured tags. Matched tags come first in the title."""
    wanted=words(query)-{'xt','surge','preset','sound','patch'}
    if len(wanted)>1:
        wanted-={'synth','synthesizer'}
    if not wanted or not (surge.location()/'data').is_file():
        return []
    hits=[]
    profiles=patchtags.catalog(surge.location())
    rows=surge._bank(surge.location())[1]
    families=set().union(*(words(p['category']) for p in rows)) & wanted
    for row in rows:
        name,category=row['name'],row['category']
        title,family=words(name),words(category) & wanted
        tags=patchtags.tags(row,profiles)
        traits=wanted & words(' '.join(tags))
        matches=wanted & title | family
        if not matches and 'synth' in wanted and category=='Polysynths':
            matches={'synth'}
        if not matches and not traits:
            continue
        # Keep an explicit category ahead of matches in tags alone.
        if families and not family and not (families & title):
            continue
        controls=words(' '.join(m['name'] for m in row['macros']))
        score=(len(matches|traits),bool(family),len(wanted & title),len(wanted & controls))
        if tags:
            name+=' ~ '+', '.join(sorted(tags,key=lambda t:not words(t) & wanted))
        hits.append((score,LocalHit(row['id'],f'{category} / {name}',row['sha256'])))
    return [h for _,h in sorted(hits,key=lambda x:x[0],reverse=True)[:limit]]


def vocabulary():
    """Every word that finds a playable instrument. Search matches these words, so choose among them."""
    out=[]
    if (surge.location()/'data').is_file():
        out+=['Surge categories: '+', '.join(surge.categories()),
              'Surge tags, measured: '+', '.join(patchtags.TAGS)]
    if rows:=acoustic.catalog()[1]:
        out.append('Acoustic banks: '+', '.join(sorted(r['name'] for r in rows)))
    for label,names in (('VSCO',vsco.names),('Web banks',banksearch.names)):
        try:
            out.append(f'{label}: '+', '.join(names()))
        except (OSError,HTTPException,ValueError) as exc:
            out.append(f'{label}: unavailable now ({type(exc).__name__})')
    return '\n'.join(out)


@dataclass(frozen=True)
class Choice:
    id: str
    query: str
    kind: str
    hit: samples.Sample | banksearch.Hit | vsco.Hit | LocalHit

    def __str__(self):
        h = self.hit
        name = ' '.join(h.title.split())[:88]
        if self.kind == 'shot':
            seconds = '' if h.seconds is None else f' {h.seconds:.2f}s'
            label = h.id.split(':')[0] + seconds
            if h.tags:
                name += ' ['+' '.join(' '.join(h.tags[:4]).split())[:62]+']'
        else:
            label = h.source
        return f'{self.id} {self.kind} {label} {h.license} | {name} ({self.query})'


class Results(list):
    def __init__(self):
        super().__init__()
        self.errors = {}
        self.pages = None
        self.nearby = ''  # The broader word used when no page names the requested drum
        self.origins = {}
        self.empty = []  # Routes that answered without a usable match
        self.unmatched = []  # Words of an instrument search that no listed name or tag contains
        self.local_drums = ''  # A drum searched only in the installed banks

    def __str__(self):
        rows = []
        if self.pages:
            if self.nearby:
                rows.append(f'No page names this sound. Broader {self.nearby} kits, which may contain it:')
            rows.extend(['Publisher leads (verify rights and contents, use box.pack(page))', str(self.pages)])
        if self.origins:
            rows.append('Listed one-shots by provider or pack: '+str(self.origins))
            if len(self.origins)==1:
                rows.append('All of these come from one library. '+(
                    'For real kits open a page above: p = box.pack(results.pages[0]), p.find(term), p.pick(name).' if self.pages else
                    'Search the web for the requested scene or try box.packs with different terms.'))
        if self and self.pages:
            rows.append('Ready to play with box.pick(id):')
        rows.extend([str(x) for x in self] or ['No direct matches. Try a shorter public term or another source.'])
        if self.unmatched:
            rows.append(f"No name or tag above contains: {', '.join(self.unmatched)}. "
                        'Search matches words literally. print(box.words()) lists the words that exist. '
                        f'Recordings and loops come in publisher packs: print(box.packs("{self.unmatched[0]} loops"))')
        if self.errors:
            rows.append('Partial search: '+' | '.join(dict.fromkeys(
                key.split('/')[-1]+' '+reason for key,reason in self.errors.items())))
        if not self:
            if self.empty:
                rows.append('Searched without a match: '+', '.join(self.empty))
            if self.pages:
                rows.append('Next: p = box.pack(results.pages[0]), then p.find(term) and p.pick(name). '
                            'If nothing matches, read p.names (a kit may file an 808 under sub or kick) or open the '
                            'next page. If a page lists several ZIPs, choose one from box.pack_links(page).')
            elif self.local_drums:
                rows.append('The installed banks have no recordings of this drum. Real hits need a download: '
                            f'box.find({self.local_drums!r}, sources="packs"), box.pack(page) or box.add(file). '
                            'Without network access tell the listener instead of building the hit from noise.')
            else:
                rows.append('Next: try box.packs with other terms, or search the web and open a page or ZIP with box.pack.')
        return '\n'.join(rows)


def _weave(groups):
    # Give each interpretation and source a turn before showing a second page of near names.
    for row in zip_longest(*groups):
        yield from (x for x in row if x is not None)


def _said(hit):
    """The words a result is listed with."""
    return words(f"{hit.title} {' '.join(getattr(hit,'tags',None) or ())}")


def _closest(rows):
    # More matched words come first. Equal matches keep the turns that sources take.
    return sorted(rows, key=lambda row: -len(words(row[2]) & _said(row[1])))


def _one_shots(query, n, allow_by, similar_to, sources):
    opts = dict(limit=n, allow_by=allow_by)
    if similar_to:
        return samples.similar(similar_to, **opts)
    return samples.search(query, sources=sources, **opts)


def _public_original(hit):
    # Discovery persists only directly reusable public locations, never a signed link.
    u = urlsplit(hit.original_url)
    return u.scheme == 'https' and u.hostname and not (u.query or u.fragment or u.username)


def _options(box, token):
    with box._db() as db:
        row = db.execute('SELECT data,ref FROM choices WHERE token=?', (token,)).fetchone()
    if not row:
        raise KeyError('Use a pick ID printed by box.find in this project')
    return json.loads(row['data']), row['ref']


def find(box, queries, *, keys, limit, allow_by, similar_to, max_seconds, sources=None, web=True):
    if any(not isinstance(q,str) or '/' in q or '\\' in q or len(q)>500 for q in queries):
        raise ValueError('Use short public phrases, never file paths or URLs')
    terms = list(dict.fromkeys(' '.join(q.split()) for q in queries))
    if type(limit) is not int or not 1 <= limit <= 48 or max_seconds <= 0:
        raise ValueError('Use limit 1..48 and a positive max_seconds')
    notes = None if keys is None else sorted(set(round(key(k)) for k in keys))
    if notes is not None and (not notes or notes[0] < 0 or notes[-1] > 127):
        raise ValueError('Use the absolute notes or MIDI numbers of the part')
    if similar_to:
        if str(similar_to).startswith('pick-'):
            similar_to = _options(box, similar_to)[0]['id']
        if not str(similar_to).removeprefix('freesound:').isdigit():
            raise ValueError('Use a Freesound pick or public Freesound ID')
        terms.append('similar')
    if not terms or '' in terms:
        raise ValueError('Supply public search phrases or similar_to')
    out = Results()
    providers = ('freesound','packs','openverse') if sources is None else (
        [sources] if isinstance(sources,str) else list(sources))
    local={'surge','acoustic'}
    local_only=set(providers)<=local
    use_synth=sources is None or 'surge' in providers
    if not providers or set(providers)-samples.PROVIDERS.keys()-local:
        raise ValueError(f'Use sources from {list(samples.PROVIDERS)} or surge, acoustic or box.packs for web pages')
    if sources is not None and similar_to and providers!=['freesound']:
        raise ValueError('Freesound similarity accepts only sources="freesound"')
    n = min(32, max(limit, 10))
    with box.operation('discovery.find', phrases=len(queries), keys=notes, similar=bool(similar_to)) as log:
        # The bank adapters share cached indexes. Serialize lookups per adapter to
        # avoid requesting the same remote tree once for every creative direction.
        pools = [[] for _ in terms]
        with (ThreadPoolExecutor(max_workers=4) as shots, ThreadPoolExecutor(1) as sfz,
              ThreadPoolExecutor(1) as banks):
            # A list of hits from one drum kit is not a search across kits.
            # Surface live pages beside the direct hits, never as automatic imports.
            drums = _DRUMS.search(' '.join(terms))
            kits = _KITS.search(' '.join(terms))
            pages = (shots.submit(box.packs,*terms,limit=4)
                     if web and kits and sources is None and not similar_to else None)
            jobs = []
            def queue(i, kind, pool, fn, *args, **kwargs):
                jobs.append((i, kind, pool.submit(fn, *args, **kwargs)))
            for i,q in enumerate(terms):
                by_sound = similar_to if i == len(terms)-1 else None
                if not local_only:
                    queue(i, 'shot', shots, _one_shots, q, n, allow_by, by_sound,
                          [p for p in providers if p not in local])
                if use_synth and not by_sound and (notes or sources is not None or
                        (not drums and len(words(q) & set(patchtags.TAGS))>=2) or
                        re.search(r'\b(synth|synthesizer|pad|pluck|lead|keys|surge|arp)s?\b',q,re.I)):
                    queue(i,'surge',banks,_synths,q,n)
                if not by_sound and (sources is None or 'acoustic' in providers):
                    queue(i,'acoustic',banks,_acoustics,q,n)
                if local_only:
                    continue
                if notes and not by_sound:
                    queue(i, 'sfz', sfz, vsco.search, q, keys=notes, limit=4)
                    queue(i, 'bank', banks, banksearch.search, q, limit=n)
            counts = []
            answered = Counter()
            for i,kind,job in jobs:
                try:
                    hits = job.result()
                except (OSError, HTTPException, ValueError, KeyError) as exc:
                    out.errors[f'{i+1}/{kind}'] = type(exc).__name__
                    continue
                if kind == 'shot':
                    answered.update({p:0 for p in hits.counts})
                    for provider, message in hits.errors.items():
                        # Keep the status useful without logging response URLs or messages.
                        out.errors[f'{i+1}/{provider}'] = samples.provider_reason(message)
                    # Many packs have no duration metadata. Keep them visible as unknown.
                    hits = [h for h in hits if _public_original(h) and
                            (h.seconds is None or 0 < h.seconds <= max_seconds) and
                            h.id != 'freesound:'+str(similar_to).removeprefix('freesound:')]
                else:
                    name = _ROUTES[kind]
                    if kind in local and not hits and not (surge.location()/('data' if kind=='surge' else 'acoustic')).is_file():
                        name += ' (not installed)'
                    answered[name] += len(hits)
                if kind == 'bank':
                    # Rotate only exact name ties across questions. A fixed provider
                    # order otherwise gives the same GM bank every first position.
                    grouped = {}
                    for hit in hits:
                        grouped.setdefault(hit.title, []).append(hit)
                    hits = []
                    for group in grouped.values():
                        j = int(sha256(terms[i].encode()).hexdigest()[:8],16) % len(group)
                        hits.extend(group[j:]+group[:j])
                counts.append((i,kind,len(hits)))
                pools[i].append([(kind,hit,terms[i]) for hit in hits])
            if pages:
                out.pages = pages.result()
                if not out.pages and not out.pages.errors:
                    # Publishers describe a kit, not each hit in it. A kit with a crash rarely says so.
                    word = 'cymbal' if re.search(r'\b(?:crash(?:es)?|rides?|cymbals?)\b',' '.join(terms),re.I) else 'drum'
                    for word in dict.fromkeys((word,'drum')):
                        broader = box.packs(word,limit=4)
                        if broader:
                            out.pages,out.nearby = broader,word
                            break
                out.errors.update({f'pages/index-{i}':v for i,v in out.pages.errors.items()})
                answered['publisher pages'] += len(out.pages)
            out.empty = [name for name,n in answered.items() if not n]
            if local_only and drums:
                out.local_drums = terms[0]
        # Stagger source families across questions, so even a short page can show
        # both a single recording and a mapped instrument for the same musical role.
        for i, groups in enumerate(pools):
            groups[:] = [g for g in groups if g]
            if groups:
                shift = i % len(groups)
                groups[:] = groups[shift:]+groups[:shift]
        seen = set()
        with box._db() as db:
            named = bool(notes or local_only) and not similar_to
            for kind,h,q in _weave([_closest(_weave(groups)) if named else _weave(groups) for groups in pools]):
                if h.id in seen:
                    continue
                seen.add(h.id)
                data = dict(kind=kind, id=h.id)
                if kind in local:
                    data['sha256']=h.sha256
                if kind == 'shot':
                    # Previews are never substituted for originals. Store public
                    # origin information only, never a temporary signed preview.
                    data['sample'] = dict(asdict(h), preview_url='')
                else:
                    data['keys'] = notes
                payload = json.dumps(data, sort_keys=True)
                token = 'pick-'+sha256(payload.encode()).hexdigest()[:12]
                db.execute('INSERT OR IGNORE INTO choices(token,data) VALUES(?,?)', (token,payload))
                out.append(Choice(token, q, kind, h))
                if len(out) == limit:
                    break
        out.origins = dict(Counter(o.hit.id.split(':')[0] for o in out if o.kind=='shot'))
        if named:
            listed = set().union(*(_said(o.hit) for o in out))
            out.unmatched = [w for w in dict.fromkeys(re.findall('[a-z]+|[0-9]+',' '.join(terms).lower()))
                             if not words(w) <= listed]
        log.update(counts=counts, results=[(o.id,o.hit.id) for o in out], errors=out.errors,
                   origins=out.origins,empty=out.empty,web_pages=len(out.pages or ()))
        return out


def pick(box, token, *, root=None, retry=False):
    if isinstance(token, (list,tuple)):
        if root is not None:
            raise ValueError('Check and assign each recording its own root')
        out = {}
        seen = set()
        ids = dict.fromkeys(t.id if isinstance(t,Choice) else t for t in token)
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = {t:pool.submit(pick, box, t, retry=retry) for t in ids}
            for t,job in jobs.items():
                try:
                    source = job.result()
                except (OSError, KeyError, ValueError, OverflowError, HTTPException, sf.SoundFileError) as exc:
                    warnings.warn(f'{t} unavailable: {samples.provider_reason(exc)}', stacklevel=2)
                    continue
                # Two providers can serve the same WAV. Keep both credits but play it once.
                ref = source.ref if callable(source) else source.stem
                if ref not in seen:
                    out[t] = source
                    seen.add(ref)
        return out
    if isinstance(token, Choice):
        token = token.id
    with box.operation('discovery.pick', token=token) as log:
        data, ref = _options(box, token)
        kind = data['kind']
        # Retry an incomplete bank only when requested. Existing recall IDs must
        # still reproduce what the composer actually heard before that retry.
        if retry and kind == 'bank':
            ref = None
        log.update(provider=data['id'], cached=bool(ref))
        if kind != 'shot' and root is not None:
            raise ValueError('A bank already has mapped notes. Use root only for a shot.')
        if kind=='surge':
            # A pick refers to the instrument, never to its last listening copy.
            player=surge.Patch(data['id'])
            if player.row['sha256']!=data['sha256']:
                raise ValueError('Surge patch changed. Search again.')
            surge._verify(player.data,player.row)
            player.ref=token
            log.update(ref=token,patch=player.row['name'])
            return player
        if ref:
            value = box.path(ref) if kind == 'shot' else box.instrument(ref)
        else:
            if kind == 'shot':
                sample = samples.Sample(**data['sample'])
                path = samples.use(sample, folder=box.root/'.samples')
                value = box.add(path, credit=dict(asdict(sample), kind='original'))
            elif kind == 'acoustic':
                value = acoustic.load(box,data)
            elif kind == 'sfz':
                value = vsco.load(data['id'], box, keys=data['keys'])
            else:
                value = box.instrument(data['id'], keys=data['keys'])
            ref = value.stem if kind == 'shot' else value.ref
            # Only pin successful loads. A failed origin never picks a different sound.
            with box._db() as db:
                db.execute('UPDATE choices SET ref=? WHERE token=?', (ref,token))
        if kind != 'shot':
            value.follow_score = kind!='acoustic'
        log['ref'] = ref
        if root is not None:
            # The search register is not the root of a single recording.
            value = box.instrument({root:value}, title=data['sample']['title'])
            log['player'] = value.ref
        return value
