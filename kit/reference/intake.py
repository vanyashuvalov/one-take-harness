"""Resolve a researcher's nominated pages against public catalog records for this brief."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from time import monotonic
import re

from . import catalog, commons, matching, open_beats, producer_plots

_YT=re.compile(r'https://(?:(?:www\.|m\.)?youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([a-zA-Z0-9_-]{11})(?:[?&].*)?')


def _lookup(page,kind,names):
    # Provider records supply the role, title, author and duration. Never trust text
    # supplied by the researcher to grant access, or follow a user-selected media URL.
    if page.startswith(commons.BASE):
        item=commons.inspect(page)
        if kind=='lesson' and item.mime!='video/webm':
            return None,'lesson_has_no_video'
        row=dict(provider='Commons',source=item.source,title=item.title,artist=item.artist,
                 context=item.artist,duration=item.duration)
    elif _YT.fullmatch(page):
        info=catalog.youtube_details(page)
        row=dict(provider='YouTube',source=page,artist=info['context'],context=info['context'],
                 title=info['title'],duration=info['duration'])
    elif producer_plots._PAGE.fullmatch(page) and kind=='recording':
        row=producer_plots.listing(page)
    else:
        return None,'unsupported_page'
    row['kind']=kind
    if kind=='lesson':
        related=matching._subjects(kind,row['context'],row['title'],names)
    else:
        related=matching._type_subjects(row,names) or matching._subjects(kind,row['artist'],row['title'],names)
    if not related or not row['duration'] or not matching._author(row):
        return None,'unmatched'
    return row,'listed'


def receive(refs,names,reply):
    """Take leads from both the structured submission and the researcher's discoveries."""
    if not isinstance(reply,dict):
        return [],[]
    current={(r['source'],r['kind']) for r in matching._recent(refs)}
    seen=set()
    pages=[]
    proposals=[]
    notes=[]
    # Deduplicate before provider calls. A long list of video IDs must never
    # crowd out creator pages at the end of the submission.
    for field in ('public_pages','producer_search','lesson_search'):
        entries=reply.get(field,[])
        if not isinstance(entries,list):
            continue
        for index,entry in enumerate(entries):
            raw=entry.get('url') if isinstance(entry,dict) else entry
            note=dict(field=field,index=index)
            notes.append(note)
            if not isinstance(raw,str) or not raw or len(raw)>512:
                note['status']='invalid_page'
                continue
            # Keep private parameters, source titles and unsupported URLs out of logs.
            short=_YT.fullmatch(raw)
            page=('https://www.youtube.com/watch?v='+short[1]) if short else raw
            if producer_plots._PAGE.fullmatch(page):
                page=producer_plots.canonical(page)
            kind='lesson' if field=='lesson_search' or (isinstance(entry,dict) and entry.get('kind')=='lesson') else 'recording'
            identity=(page,kind)
            note.update(work=sha256(page.encode()).hexdigest()[:16],kind=kind)
            if identity in seen:
                note['status']='duplicate'
                continue
            seen.add(identity)
            if identity in current:
                note['status']='already_listed'
                continue
            if open_beats._PAGE.fullmatch(page) and kind=='recording':
                artist=entry.get('artist') if isinstance(entry,dict) else None
                choices=[artist] if artist in names else names
                pages.extend(dict(artist=a,url=page) for a in choices)
                note['status']='check_original'
            else:
                proposals.append((page,kind,note))

    deadline=monotonic()+30
    def inspect(proposal):
        page,kind,note=proposal
        if monotonic()>deadline:
            note['status']='deferred'
            return None
        try:
            row,note['status']=_lookup(page,kind,names)
            if row:
                note['work']=sha256(row['source'].encode()).hexdigest()[:16]
            return row
        except (*commons.ERRORS,OverflowError):
            note['status']='unverified_page'
            return None

    if proposals:
        with ThreadPoolExecutor(4) as pool:
            rows=list(filter(None,pool.map(inspect,proposals)))
        for kind in ('recording','lesson'):
            verified=[r for r in rows if r['kind']==kind]
            if verified:
                with refs.box.operation('refs.search',kind=kind,local_only=False) as log:
                    refs._register(kind,verified)
                    log.update(provider='researcher',matches=len(verified),public_matches=len(verified),
                               ids=[r['id'] for r in verified])
    return pages,notes


def report(refs,notes,inventory,findings,outcomes=None):
    # A page can be resolved without supplying a single byte of audio. Show the
    # distinction to the next research attempt, including a failed provider check.
    if not notes:
        return []
    verified={(sha256(s.work.encode()).hexdigest()[:16],s.kind) for k,s in inventory.items()
              if not s.guide and k in findings.matches}
    ids={sha256(r['source'].encode()).hexdigest()[:16]:r['id'] for r in findings.leads}
    reasons={sha256(page.encode()).hexdigest()[:16]:reason for page,reason in (outcomes or {}).items()}
    for note in notes:
        if note.get('work') in ids:
            note['id']=ids[note['work']]
        if note['status'] in ('listed','already_listed','check_original'):
            if (note['work'],note['kind']) in verified:
                note['status']='media_available'
            elif note['status']=='check_original':
                note['status']='source_or_media_unverified'
            else:
                note['status']='listing_only'
                reason=reasons.get(note['work'])
                if reason and reason!='media_available':
                    note['reason']=reason
    refs.box.event('refs.submissions',results=notes)
    return [{k:v for k,v in n.items() if k not in ('work','kind')} for n in notes]
