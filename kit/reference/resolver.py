"""A portable verified asset and sidecar, separate from discovery and analysis."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

if __package__:
    from .library import Source
else:
    from library import Source


NAME='source.info.json'
LIMIT=128*1024*1024
FORMATS='wav,mp3,flac,ogg,mov,matroska,webm,aac,aiff'
# Restrict every reopen of a staged asset, including the final analysis pass.
LOCAL_INPUT=('-protocol_whitelist','file','-format_whitelist',FORMATS)
SUFFIXES={'.mp3','.wav','.flac','.ogg','.m4a','.mp4','.mov','.webm','.mkv','.aac','.aiff'}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def probe(path):
    data=subprocess.run(['ffprobe','-v','error',*LOCAL_INPUT,'-show_entries',
                         'format=duration:stream=codec_type,width,height','-of','json',str(path.resolve())],
                        stdin=subprocess.DEVNULL,capture_output=True,timeout=20)
    if data.returncode or len(data.stdout)>100_000:
        raise ValueError('Cannot probe reference asset')
    return json.loads(data.stdout)


def load(manifest):
    """Verify a host-created bundle. Never use an imported claim as permission to fetch a URL."""
    path=Path(manifest)
    if (path.name!=NAME or path.is_symlink() or path.parent.is_symlink()
            or not path.is_file() or path.stat().st_size>65_536):
        raise ValueError('Invalid reference manifest')
    doc=json.loads(path.read_bytes())
    if not isinstance(doc,dict) or doc.get('schema')!='one-take-source-v1':
        raise ValueError('Unknown reference manifest')
    filename=doc.get('filename')
    if not isinstance(filename,str) or filename not in {'source'+s for s in SUFFIXES}:
        raise ValueError('Invalid asset filename')
    asset=path.with_name(filename)
    if (asset.is_symlink() or not asset.is_file() or not 0<asset.stat().st_size<=LIMIT
            or digest(asset)!=doc.get('sha256')):
        raise ValueError('Missing or changed reference asset')
    if (doc.get('kind') not in ('recording','lesson') or type(doc.get('complete')) is not bool
            or not all(isinstance(doc.get(k),str) and doc[k].strip() and len(doc[k])<=512
                       for k in ('webpage_url','channel','title'))):
        raise ValueError('Missing source identity')
    url=urlsplit(doc['webpage_url'])
    if (url.scheme!='https' or not url.hostname or url.username is not None or url.port not in (None,443)
            or url.fragment or (url.query and not re.fullmatch(r'v=[A-Za-z0-9_-]{11}',url.query))):
        raise ValueError('Use a canonical public page without credentials or temporary keys')
    info=probe(asset)
    streams={x.get('codec_type') for x in info.get('streams',[])}
    seconds=float(info.get('format',{}).get('duration','nan'))
    if ('audio' not in streams or (doc['kind']=='lesson' and 'video' not in streams)
            or not .25<=seconds<=1200 or type(doc.get('duration')) not in (int,float)
            or not math.isclose(seconds,doc['duration'],abs_tol=.12)
            or type(doc.get('offset')) not in (int,float) or not 0<=doc['offset']<86400
            or (doc['complete'] and doc['offset'])):
        raise ValueError('Reference streams, offset or duration mismatch')
    chapters=doc.get('chapters')
    if not isinstance(chapters,list) or len(chapters)>256:
        raise ValueError('Invalid reference chapters')
    last=-1
    for c in chapters:
        if (not isinstance(c,dict) or set(c)!={'at','title'} or type(c['at']) not in (float,int)
                or not (0<=c['at']<seconds and last<c['at']) or not isinstance(c['title'],str)
                or not c['title'].strip() or len(c['title'])>240):
            raise ValueError('Invalid reference chapter')
        last=c['at']
    item=Source(doc['webpage_url'],doc['title'],doc['kind'],asset,doc['sha256'],
                offset=doc['offset'],available=seconds,complete=doc['complete'],author=doc['channel'],
                chapters=tuple(chapters))
    return item,dict(info,title=item.title,channel=item.author,duration=seconds,chapters=chapters,
                     webpage_url=item.work,sha256=item.sha256,kind=item.kind,offset=item.offset)


def stage(item,folder,chapters=()):
    """Called by a trusted host after acquisition. No folder scanning, login or URL lookups."""
    import license_policy
    src=item.path
    if (not src or src.is_symlink() or not src.is_file() or src.suffix.lower() not in SUFFIXES
            or not 0<src.stat().st_size<=LIMIT):
        raise ValueError('Expected one verified audio or video asset')
    folder=Path(folder)
    folder.mkdir(mode=0o700,exist_ok=False)
    try:
        dest=folder/('source'+src.suffix.lower())
        shutil.copyfile(src,dest)
        # Include only stable public fields. Raw downloader output may contain signed URLs.
        doc=dict(schema='one-take-source-v1',filename=dest.name,sha256=item.sha256,
                 webpage_url=item.work,title=item.title,channel=item.author,duration=item.available,
                 kind=item.kind,complete=item.complete,offset=item.offset,chapters=list(chapters or item.chapters),
                 **license_policy.study_rights(True))
        manifest=folder/NAME
        manifest.write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False,indent=2))
        load(manifest)
        return manifest
    except BaseException:
        shutil.rmtree(folder)
        raise


class Session:
    """One host acquisition per matched public work per brief, including retries."""
    def __init__(self,folder):
        self.folder=Path(folder)
        self.cache={}
        self.outcomes={}
        self.linked={}

    def acquire(self,key,download):
        if key not in self.cache:
            item=download()
            if item.work!=key or item.user_score or item.guide:
                raise ValueError('Resolver returned an unrelated work')
            manifest=stage(item,self.folder/('asset-'+str(len(self.cache))))
            self.cache[key]=(manifest,digest(manifest))
        manifest,original=self.cache[key]
        if manifest.is_symlink() or manifest.stat().st_size>65_536 or digest(manifest)!=original:
            raise ValueError('Reference metadata changed')
        item,_=load(manifest)
        if item.work!=key:
            raise ValueError('Reference identity changed')
        return item

    def _verified_host(self,host):
        """Only an authorized host can supply media for a catalog listing."""
        from .matching import _linked

        def usable(item,lead):
            # An excerpt, mismatched credit or missing file must not hide a better retry.
            path=item.path
            try:
                return (not item.user_score and path is not None and _linked(item,lead)
                        and not path.is_symlink() and path.is_file() and digest(path)==item.sha256)
            except OSError:
                return False

        def lookup(leads):
            # Cache matches for one brief. Never offer a previous brief's files
            # or call the host with a raw link supplied by the researcher.
            keys={(row['source'],row['kind']):row for row in leads}
            for key,row in keys.items():
                if key in self.linked and not usable(self.linked[key],row):
                    del self.linked[key]
            pending=tuple(row for key,row in keys.items() if key not in self.linked)
            if pending:
                for item in host(pending):
                    key=(item.work,item.kind)
                    if key in keys and usable(item,keys[key]):
                        self.linked.setdefault(key,item)
            for key in keys:
                if key in self.linked:
                    yield self.linked[key]
        return lookup

    def connector(self,box,host=None):
        # Scope the host cache to this brief. A bad host match must not suppress acquisition.
        if host:
            host=self._verified_host(host)
        import license_policy
        from . import catalog, commons, download

        def preflight(row):
            page=row['source']
            if page in self.cache:
                return 'media_available'
            if not download.YOUTUBE.fullmatch(page):
                return None
            if self.outcomes.get(page) in ('rights_unverified','unsupported_media'):
                return self.outcomes[page]
            try:
                with license_policy.audit(box, 'listing', row.get('id')):
                    return download.permission(catalog.youtube_details(page),row['kind'])
            except (*commons.ERRORS,OverflowError):
                return 'metadata_unavailable'

        def lookup(leads):
            # Keep the original host route. A verified host result needs no second download.
            provided=set()
            if host:
                for item in host(leads):
                    provided.add(item.work)
                    yield item
            rows=[r for r in leads if r['source'] not in provided and
                  (r['source'].startswith(commons.BASE) or download.YOUTUBE.fullmatch(r['source']))]
            # Inspect public metadata concurrently. Serialize writes to the per-brief cache.
            # A transient failure is retryable. A rights rejection holds for this request.
            with ThreadPoolExecutor(4) as pool:
                decisions=list(pool.map(preflight,rows))
            for row,decision in zip(rows,decisions):
                page=row['source']
                provider='Commons' if page.startswith(commons.BASE) else 'YouTube'
                event=dict(provider=provider,id=row.get('id'),kind=row['kind'])
                if decision and decision not in ('check_media','media_available'):
                    if self.outcomes.get(page)!=decision:
                        if decision in ('metadata_unavailable','rights_unverified'):
                            event.update(license_policy.study_rights(False))
                        box.event('refs.skipped',**event,reason=decision)
                    self.outcomes[page]=decision
                    continue
                try:
                    # Only the verified bundle lives through retries. Remove partial files
                    # and the original transport copy whether staging succeeded or failed.
                    with (TemporaryDirectory(dir=self.folder) as tmp,
                          license_policy.audit(box, 'download', row.get('id'))):
                        item=self.acquire(page,lambda: download.acquire(page,Path(tmp),row['kind'],lead=row))
                    if item.kind!=row['kind']:
                        raise ValueError('Wrong role for this media')
                except (*commons.ERRORS,OverflowError,subprocess.TimeoutExpired) as error:
                    reason=str(error) if isinstance(error,download.Unavailable) else 'acquisition_failed'
                    if isinstance(error,license_policy.Rejected):
                        reason='rights_unverified'
                    if reason in ('metadata_unavailable','rights_unverified'):
                        event.update(license_policy.study_rights(False))
                    self.outcomes[page]=reason
                    box.event('refs.acquisition_failed',**event,reason=reason,error=type(error).__name__)
                    continue
                if self.outcomes.get(page)!='media_available':
                    box.event('refs.staged',**event,sha256=item.sha256,seconds=item.available)
                self.outcomes[page]='media_available'
                yield item
        return lookup
