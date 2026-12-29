"""Isolated checks for public search and media analysis."""
from collections import Counter

from . import matching


def listings(refs, artists):
    names=matching.artists_for('',artists)
    refs.begin()
    warnings=matching.discover(refs,names,style=True,catalog_only=True)
    # Listings end here. Keep artist credits, style labels and missing media explicit.
    found=matching.resolve(refs,names,{},style=True)
    counts=Counter('type_beat' if row.get('basis') else row['kind'] for row in found.leads)
    # Temporary IDs can collide with real handles in the caller's project.
    report=found.describe()
    for row in report['leads']:
        row.pop('id',None)
    return dict(mode='catalog_only',counts=dict(counts),media_analyzed=0,warnings=warnings,**report)


def _signal(folder, number, kind):
    from . import resolver, video
    from .library import Source

    lesson=kind=='lesson'
    path=folder/(str(number)+('.mkv' if lesson else '.wav'))
    # Generate the inputs here so the test never consumes a URL or a project file.
    picture=('-f','lavfi','-i',f'testsrc2=size=160x120:rate={number+8}','-c:v','ffv1') if lesson else ()
    video.run('ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
              f'anoisesrc=sample_rate=44100:amplitude=0.08:seed={number}',
              *picture,'-c:a','pcm_s16le','-t','3',str(path),timeout=15)
    seconds=resolver.validate_media(path,kind,3)
    return Source(f'https://fixture.invalid/{number}',f'Test signal {number}',kind,path,
                  resolver.digest(path),available=seconds,complete=True,author='One Take test')


def media(refs):
    from . import evidence, production, resolver

    root=refs.box.root
    refs.begin()
    session=resolver.Session(root)
    items=[]
    for number,kind in enumerate(('recording',)*3+('lesson',)*2,1):
        asset=_signal(root,number,kind)
        items.append(session.acquire(asset.work,lambda: asset))
    # Exercise the same bundle, map, frame and integrity checks used by the producer.
    # The offline diagnostic also runs on Core and cannot qualify as a C session.
    folders=[production._analyze(refs,item,require_stems=False) for item in items]
    by_folder={p['folder']:p for p in evidence.passages(root)}
    passages=[by_folder[f] for f in folders if f in by_folder]
    production.verify_items(items,passages)
    return dict(mode='synthetic_only',counts=dict(Counter(p['kind'] for p in passages)),
                frames=sum(len(p['frames']) for p in passages),
                seconds=sum(p['end']-p['start'] for p in passages))
