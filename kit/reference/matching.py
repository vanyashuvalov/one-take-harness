"""Match authorized media against the public results of the current request."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import re
import unicodedata

from . import evidence


def _norm(text):
    return ' '.join(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC',text).casefold()))


def style_request(brief):
    """A style brief can use labelled examples. Requests for a particular recording stay strict."""
    return (bool(re.search(r'\b(?:type[- ]?beat|тайп[- ]?бит|in the style of|в стиле|inspired by|beat like|бит как у)\b',brief,re.I))
            and not re.search(r'\b(?:originals? only|only (?:their |the )?(?:originals?|actual|official)|'
                              r'no (?:substitutes|proxies|alternatives|type beats|indirect references)|original recordings|original tracks|videos? only|только (?:оригиналы|видео)|без (?:замен|аналогов))\b',brief,re.I))


def artists_for(brief, artists=None):
    """Hosts can supply public credits for free-form briefs. Never search the whole brief."""
    if isinstance(artists,str):
        artists=(artists,)
    if not artists:
        marker=re.search(r'\b(?:type[- ]?beat|тайп[- ]?бит)\b',brief,re.I)
        style=re.search(r'\b(?:in the style of|inspired by|beat like|в стиле|бит как у)\s+',brief,re.I)
        # Never forward the user's whole message to a public service. Only use a short
        # public credit from a known form. Ambiguous artist briefs need host extraction.
        if style:
            credit=re.split(r'[,;?!\n]|\s+(?:with|featuring|с)\s+',brief[style.end():],maxsplit=1,flags=re.I)[0]
        elif marker:
            credit=re.sub(r'^\s*(?:(?:make|write|produce|create|сделай|напиши)\s+)?'
                          r'(?:(?:me|an?|original|new|мне|оригинальный)\s+)*','',brief[:marker.start()],flags=re.I)
        else:
            return ()
        credit=credit.strip().rstrip('.')
        if not re.fullmatch(r"[\w .’'&×-]{1,96}",credit):
            raise ValueError('A public artist list is required for this brief')
        artists=re.split(r'\s*(?:×|&)\s*|\s+(?:x|and|и)\s+',credit,flags=re.I)
    names={}
    for artist in artists:
        if (not isinstance(artist,str) or not _norm(artist) or len(artist)>96 or
                re.search(r'[/\\@:\n?#=]|[.](?:wav|aif[f]?|m[4p][av34]|flac|ogg|opus|webm|mov|mkv|txt|zip)\b'
                          r'|\b(?:private|confidential|references|личный|приватный)\b',artist,re.I)):
            raise ValueError('Use public artist credits only')
        names[_norm(artist)]=artist.strip()
    return tuple(names.values())


def _credit(author):
    return _norm(re.sub(r'\s+-\s+Topic$', '', author,flags=re.I))


def _subject(title,artist):
    return ' '+_norm(artist)+' ' in ' '+_norm(title)+' '


def _track(title,author):
    # A compilation, alternate spelling or video upload must not multiply one work.
    name=re.sub(r'\s*[\[(](?:official )?(?:music video|audio|visualizer|video)[\])]\s*$','',title,flags=re.I)
    parts=re.split(r'\s+[-–—]\s+',name,maxsplit=1)
    return _norm(parts[-1] if len(parts)==2 and _norm(parts[0])==_credit(author) else name)


def _subjects(kind,author,title,artists):
    if kind=='recording':
        if re.search(r'\b(?:type beat|remake|karaoke|cover|sped up|slowed)\b',_norm(title)):
            return ()
        credits={_credit(author),*(_credit(c) for c in re.split(r'\s+(?:&|x|feat\.?|ft\.?)\s+|,\s+',author,flags=re.I))}
        return tuple(a for a in artists if _norm(a) in credits)
    # An artist name on a free beat or a reaction video is not a lesson.
    if re.search(r'\b(?:reaction|album review|dance tutorial|lyrics explained)\b',_norm(title)):
        return ()
    if not re.search(r'\b(?:beats?|drums?|fl studio|synths?|synthesizer|sound design|bass|808s?|mixing|'
                     r'production|remake|melod(?:y|ies)|ableton|logic pro|arrangement|producer|cookup|'
                     r'бит|биты|бита|драмки|бас|мелодия|сведение)\b',_norm(title)):
        return ()
    # Producers often credit the beatmaker in the title. Keep the teaching verb,
    # production topic and full artist match separate so ordinary beats stay out.
    if not author or not re.search(r'\b(?:tutorial|lesson|how (?:to|i|we)|breakdown|cookup|cook up|'
                                   r'how (?:\w+ ){1,5}(?:makes?|made|produces?|produced)|c[oó]mo (?:fazer|hacer)|'
                                   r'walkthrough|making|production secrets|как сделать|разбор|туториал)\b',_norm(title)):
        return ()
    return tuple(a for a in artists if _subject(title,a))


def _author(row):
    return row.get('artist','') if row['kind']=='recording' else row.get('context','')


def _type_subjects(row,artists):
    """An online producer upload can demonstrate a style without changing the credit."""
    title=row['title']
    marker=re.search(r'\b(?:type[ -]?beat|тайп[ -]?бит)\b',title,re.I)
    if (not marker or not _author(row) or row['kind']!='recording'
            or re.search(r'\b(tutorial|breakdown|remake|how to|lesson|reaction|review|cover)\b',_norm(title))):
        return ()
    # A suffix like "(prod. X)" names the creator, not a second target style.
    label=title[:marker.start()]
    if not re.sub(r'\b(?:free|for profit)\b','',_norm(label)).strip():
        label=re.split(r'\b(?:prod(?:uced)?|by|feat|ft)\b',title[marker.end():],maxsplit=1,flags=re.I)[0]
    return tuple(a for a in artists if _subject(label,a))


def _linked(item,row):
    # Same artist, title and duration on disk are never sufficient. A trusted host must
    # bind readable media to a URL actually discovered in this search window.
    if (item.work!=row['source'] or item.kind!=row['kind'] or item.guide
            or _credit(item.author)!=_credit(row['credit'])
            or _track(item.title,item.author)!=_track(row['title'],item.author)):
        return False
    if item.complete and row.get('duration'):
        return bool(item.available) and abs(item.available-row['duration'])<=2
    return bool(item.available) and item.available>=59.95


def _recent(refs):
    seq,_,_=evidence.window(refs.box)
    with refs.box._db() as db:
        log=db.execute("SELECT details FROM log WHERE seq>? AND op='refs.search' AND status='ok'",(seq,)).fetchall()
    ids=dict.fromkeys(i for details, in log for i in json.loads(details).get('ids',[]))
    for token in ids:
        row=refs.candidate(token)
        if row['provider']!='local':
            yield row


def discover(refs,artists,attempt=0,*,style=False,catalog_only=False):
    """Search each credit separately. Widen the catalog and change the lesson query on retry."""
    topics=('production tutorial','FL Studio sound design breakdown','how to make drums and melody')
    terms=[(a,term,kind) for a in artists for term,kind in
           [(a,False),(a+' '+topics[min(attempt,len(topics)-1)],True)]]
    if style:
        # Crossover beats often appear only under the combined artist names.
        joint=' x '.join(reversed(artists) if attempt%2 else artists)+' type beat'
        if len(artists)>1 and len(joint)<=240:
            terms.insert(0,(artists[0],joint,False))
        terms.extend((a,a+' type beat'+(' instrumental' if attempt else ''),False) for a in artists)
    def query(pair):
        artist,q,lesson=pair
        # Only confirmed public credits enter this lookup. Retries keep the same search window.
        credits=artists if not attempt and not lesson and q==artist else ()
        # Diagnostics query raw listings without the extra providers that screen media for reuse.
        return refs.find(q,lesson=lesson,limit=min(20,8+6*attempt),public_only=not catalog_only,credits=credits)
    warnings=[]
    # A hit for one collaborator must not hide a failed search for another.
    with ThreadPoolExecutor(4) as pool:
        for _ in range(2):
            again=[]
            for (artist,term,lesson),result in zip(terms,pool.map(query,terms)):
                warnings.extend(result['warnings'])
                if term!=artist and not lesson:
                    continue
                if not any(artist in _subjects(row['kind'],_author(row),row['title'],(artist,))
                           for row in result['candidates']):
                    again.append((artist,artist+' '+topics[(attempt+1)%len(topics)] if lesson else artist,lesson))
            if not again:
                break
            terms=again
    return warnings


@dataclass
class Findings:
    artists: tuple
    leads: list
    matches: dict
    offline: bool=False

    def describe(self):
        # Counts distinguish a missing search from missing media. Never expose a local path.
        summary=[]
        for artist in self.artists:
            for kind in evidence.KINDS:
                rows=[r for r in self.leads if r['kind']==kind and artist in r['subjects']]
                ready=[k for k,r in self.matches.items() if r['kind']==kind and artist in r['subjects']]
                summary.append(dict(artist=artist,kind=kind,found=len(rows),available=ready,
                                    direct=[k for k in ready if not self.matches[k].get('basis')]))
        return dict(coverage=summary,leads=self.leads,
                    evidence={k:r.get('basis','credited recording' if r['kind']=='recording' else 'video lesson')
                              for k,r in self.matches.items()})

    def visible(self,library,required):
        # Expose only verified sources or explicit attachments to the researcher.
        return {k:v for k,v in library.items() if k in self.matches or v.work in required}

    def check(self,keys,library,required,fit=None):
        if not self.offline:
            missing=[r['artist']+' '+r['kind'] for r in self.describe()['coverage'] if not r['found']]
            if missing:
                raise ValueError('Public search has not covered '+', '.join(missing))
        seen=set()
        reasons=set()
        covered={k:set() for k in evidence.KINDS}
        lines=[]
        for k in keys:
            item=library[k]
            link=self.matches.get(k)
            if not link:
                if item.work in required:
                    lines.append('Supplied extra material. Does not count towards artist coverage.')
                    continue
                raise ValueError('Unmatched '+item.kind+' '+k+'. Choose media linked to the requested credits.')
            identity=(item.kind,_credit(item.author),_track(item.title,item.author))
            if identity in seen:
                raise ValueError('Repeated recording or lesson across releases')
            seen.add(identity)
            covered[item.kind].update(link['subjects'])
            basis=link.get('basis','')
            if item.kind=='recording' and basis:
                reason=fit.get(k) if isinstance(fit,dict) else None
                if not isinstance(reason,str) or len(reason.strip())<24 or _norm(reason) in reasons:
                    raise ValueError('Explain the musical fit and limitation of each indirect recording in fit.')
                reasons.add(_norm(reason))
            lines.append(' · '.join([item.kind,basis or 'direct',', '.join(link['subjects']),
                                     link['credit'],link['title'],link['source']]))
        # A style label identifies the target, not a required performer. Explicit
        # works are enforced independently by selection(), before this coverage check.
        gaps=[]
        for kind,minimum in [('recording',3),('lesson',2)]:
            missing=[a for a in self.artists if a not in covered[kind]]
            count=sum(t[0]==kind for t in seen)
            if missing or count<minimum:
                gaps.append(f'{count}/{minimum} matched {kind}s. Missing credits: '+', '.join(missing))
        if gaps:
            raise ValueError(' '.join(gaps))
        return lines


def resolve(refs,artists,library,*,offline=False,style=False):
    """Separate live leads from the subset with available and verified inputs."""
    leads={}
    matches={}
    eligible={k:s for k,s in library.items()
              if s.complete or (s.available is not None and s.available>=59.95)}
    for row in (() if offline else _recent(refs)):
        author=_author(row)
        subjects=_subjects(row['kind'],author,row['title'],artists)
        style_subjects=_type_subjects(row,artists) if style and not subjects else ()
        if artists and not (subjects or style_subjects):
            continue
        lead=dict(id=row['id'],kind=row['kind'],title=row['title'],credit=author,source=row['source'],
                  subjects=subjects or style_subjects,duration=row.get('duration'))
        if style_subjects:
            lead['basis']='public type beat, not a recording by the named artist'
        leads[row['source']]=lead
        for key,item in eligible.items():
            if _linked(item,lead):
                matches[key]=lead
    for key,item in eligible.items():
        if item.guide:
            if offline or not style:
                continue
            item.guide.validate()
            if (item.kind!='lesson' or item.sha256!=item.guide.sha256 or item.work!=item.guide.url
                    or item.title!=item.guide.title or item.author!=item.guide.author):
                raise ValueError('Written lesson identity changed')
            subjects=tuple(a for a in artists if _subject(item.title,a))
            if subjects:
                lead=dict(id=key,kind='lesson',title=item.title,credit=item.author,subjects=subjects,
                          source=item.work,basis='written tutorial')
                matches[key]=leads[item.work]=lead
        elif offline:
            subjects=_subjects(item.kind,item.author,item.title,artists)
            if subjects or not artists:
                matches[key]=dict(id=key,kind=item.kind,title=item.title,credit=item.author,
                                  subjects=subjects,duration=item.available,source='Explicit attachment')
    return Findings(artists,list(leads.values()),matches,offline)


def inventory(refs,artists,items,*,offline=False,connect=None,style=False):
    from .library import Source
    # Only the host may supply media for a live result. Keep previous sessions, archives
    # and filesystem enumeration outside discovery, including after a retry.
    def add(sources):
        known={s.sha256 for s in items.values()}
        for item in sources:
            if item.sha256 not in known:
                key='media-'+item.sha256[:12]
                if key in items:
                    raise ValueError('Conflicting source handle')
                items[key]=item
                known.add(item.sha256)
    found=resolve(refs,artists,items,offline=offline,style=style)
    if not offline and connect and found.leads:
        urls={r['source'] for r in found.leads}
        add(s for s in connect(tuple(dict(row) for row in found.leads))
            if not s.guide and not s.user_score and s.work in urls)
        found=resolve(refs,artists,items,style=style)
    if style and artists and not offline:
        from . import guides
        missing=any(r['kind']=='lesson' and not r['available'] for r in found.describe()['coverage'])
        teachers={_norm(items[k].author) for k,r in found.matches.items() if r['kind']=='lesson'}
        if missing or len(teachers)<2:
            with refs.box.operation('refs.search',kind='lesson',local_only=False) as log:
                articles,warnings=guides.discover(artists)
                log.update(matches=len(articles),public_matches=len(articles),warnings=len(warnings),
                           provider_error=bool(warnings),provider='written guides',issues=warnings)
                add(Source(g.url,g.title,'lesson',None,g.sha256,complete=True,author=g.author,
                           guide=g) for g in articles)
            found=resolve(refs,artists,items,style=True)
    refs.box.event('refs.matched',candidates=len(found.leads),linked=len(found.matches))
    return found
