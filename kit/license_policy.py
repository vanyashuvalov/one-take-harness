"""Runtime audio license decisions. Checks depend only on supplied metadata.

Reference media and reusable samples have different rules. A bank's terms apply
only to that bank. An importer's description is provenance, never authorization
for a later network request. File identity and decoding are checked separately.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from html import unescape
import re
from urllib.parse import urlsplit


def study_rights(accepted):
    # A failed check is not a grant of noncommercial rights. Even a successful
    # study check never clears a recording for inclusion in a commercial mix.
    return dict(rights_status='study_only' if accepted else 'unknown',
                commercial_use='not_cleared')


@dataclass(frozen=True)
class Decision:
    source: str
    expected: str
    passed: tuple[str, ...]
    failed: tuple[str, ...]

    @property
    def accepted(self):
        return bool(self.passed) and not self.failed

    def report(self):
        # Only controlled rule names go in project logs. Never copy provider text or URLs.
        data = dict(source=self.source, expected=self.expected, accepted=self.accepted,
                    passed=list(self.passed), failed=list(self.failed))
        if self.source in ('YouTube', 'Wikimedia Commons', 'Freesound recording'):
            data.update(study_rights(self.accepted))
        return data


_audit = ContextVar('license_audit', default=None)


@contextmanager
def audit(box, stage, item=None):
    # Bind logging to one operation. Concurrent searches never share another project's sink.
    token = _audit.set((box, stage, item))
    try:
        yield
    finally:
        _audit.reset(token)


def _decision(source, expected, **checks):
    result = Decision(source, expected, tuple(k for k,v in checks.items() if v),
                      tuple(k for k,v in checks.items() if not v))
    if target := _audit.get():
        box, stage, item = target
        box.event('license.check', stage=stage, item=item, **result.report())
    return result


class Rejected(ValueError):
    def __init__(self, message, decision):
        super().__init__(message)
        self.decision=decision


# Complete recordings and lessons
_ZERO = r'(?:CC[ -]?0|Creative Commons Zero)(?:[ .-]+1\.0)?'
_PUBLIC = r'(?:into|to) the public domain'
DEDICATION = re.compile(r'\b(?:'+_ZERO+'|'+_PUBLIC+r')\b|creativecommons\.org/publicdomain/zero/1\.0/', re.I)
CONFLICT = re.compile(
    r'\b(?:remix|re-?upload|remake|bootleg|leak(?:ed)?|cover|sample[ds]?|sample pack|'
    r'loop kit|third.party|feat|ft|mashup|provided to youtube|all rights reserved|'
    r'non[ -]?commercial|nonprofit|lease|purchase|free for profit|credit required|'
    r'not (?:under |released under )?cc0|cc.by|except|copyrighted|exclusive rights|'
    r'not (?:in (?:the )?)?public domain|not (?:for )?commercial|personal use only|'
    r'no commercial use|no redistribution|permission required|restrictions apply)\b|©', re.I)


def _original(title, text, kind, channel):
    # An upload may advertise a CC0 sample pack while its backing track is protected.
    # Require first-person dedication of the complete work, including the soundtrack.
    scope = (r'(?:composition and (?:sound )?recording|(?:sound )?recording and composition)'
             if kind=='recording' else r'(?:video (?:and|including) (?:its |the )?(?:audio|soundtrack))')
    # A direct dedication can cover the work without a named license. A bare
    # "public domain" label or a statement about only one component cannot.
    work = r'(?:this |my )(?:entire |complete )?(?:original |own )?'+scope
    zero = (r'I (?:release|dedicate|have released|have dedicated) '+work+
            r' (?:'+_PUBLIC+r' )?(?:under |using |as )?'+_ZERO)
    direct = r'I (?:dedicate|have dedicated) '+work+' '+_PUBLIC
    claim = re.compile('(?:'+zero+'|'+direct+r')[.!]?', re.I)
    # Ignore quotes, partial grants and example license language. Only the
    # publisher's own stand-alone declaration can cover the entire upload.
    if (not re.search(r'\b(?:quote|example|template|disclaimer|how to license|excluding)\b',text,re.I)
            and any(claim.fullmatch(line.strip()) for line in text.splitlines())):
        return True
    # SFXMint publishes its public effects library at https://sfxmint.com/license.
    # Pin the channel ID. A copied display name or a link to a pack proves nothing.
    return (kind=='recording' and channel=='UCjFPJ0SIj9U9aYG0pF9WU9g'
            and bool(re.search(r'\bsound effects\b',title,re.I))
            and not re.search(r'\b(?:music|beats?|instrumental|song|mix|tutorial|melody|track)\b',title+' '+text,re.I)
            and 'released under CC0' in text and 'https://sfxmint.com/sounds/' in text)


def youtube(info, kind):
    def string(key):
        v=info.get(key)
        return v if isinstance(v,str) else ''
    title, text, channel = map(string,('title','description','channel_id'))
    return _decision('YouTube', 'CC0 or explicit public-domain dedication',
                     source_identity=bool(title and string('context') and re.fullmatch(r'UC[\w-]{22}',channel,re.ASCII)),
                     recognized_role=kind in ('recording','lesson'),
                     dedication=DEDICATION.search(text),
                     no_conflicting_terms=not CONFLICT.search(title+' '+text),
                     full_work=_original(title,text,kind,channel))


def commons(tags, author):
    def field(key):
        value=tags.get(key,{}).get('value')
        return value if isinstance(value,str) else ''
    artist=unescape(re.sub('<[^>]+>','',field('Artist'))).strip()
    name, code, url = map(field, ('LicenseShortName','License','LicenseUrl'))
    identity = dict(no_attribution=field('AttributionRequired')=='false',
                    original_work='class="int-own-work"' in field('Credit'),
                    uploader_is_artist=author and artist==author)
    if code=='pd' or name=='Public domain':
        # Commons often omits LicenseUrl for public-domain files. The structured
        # declaration must be complete and consistent even when no URL is supplied.
        return _decision('Wikimedia Commons', 'Public domain',
                         license_name=name=='Public domain', public_domain_code=code=='pd',
                         no_copyright=field('Copyrighted').casefold()=='false',
                         consistent_url='LicenseUrl' not in tags or re.fullmatch(
                             r'https?://creativecommons\.org/publicdomain/mark/1\.0/(?:deed\.en)?',url),
                         **identity)
    return _decision('Wikimedia Commons', 'CC0',
                     license_name=name=='CC0' and ('License' not in tags or code=='cc0'),
                     official_url=re.fullmatch(r'https?://creativecommons\.org/publicdomain/zero/1\.0/(?:deed\.en)?',url),
                     **identity)


_CC0 = re.compile(r'https?://creativecommons\.org/publicdomain/zero/1\.0/')
_EXCLUDE = re.compile(
    r'\b(?:reposts?|re posts?|reuploads?|re uploads?|remix(?:es|ed)?|remakes?|covers?|bootleg|samples?|sampled|sampling|'
    r'loops?|looped|stems?|isolated|one shots?|acapella|vocals?|drum kit|melody only|drums only|bass only|'
    r'preview|demo|snippet|intro|excerpt|unfinished|wip|tutorial|breakdown|reaction|mashup|'
    r'instrumental version|official|feat|ft|collab|borrowed|copyright|license|rights|attribution|'
    r'not|stolen|ripped|youtube|soundcloud|beats?stars|noncommercial|non commercial|purchase|lease|'
    r'contains|downloaded|copied|credits?|unlicensed|permission|reworked|flipped|recreated|part [0-9]+)\b')
_CREATOR = re.compile(
    r'\b(?:i (?:made|produced|composed|created|wrote) (?:this|the) (?:original |full )*(?:beat|instrumental|track)|'
    r'my (?:own )?original (?:beat|instrumental|track)|(?:beat|track|instrumental) (?:produced|made|composed|created) by me)\b')


def beat_index(license_value, *, direct):
    # Index hits only nominate candidates. The publisher page must pass again.
    return bool(_CC0.fullmatch(license_value)) if direct else license_value=='cc0'


def beat_title(title):
    return not _EXCLUDE.search(title)


def beat_page(licenses, remix, description, title, artist):
    """Text inputs are normalized with reference.matching._norm by the provider."""
    return _decision('Freesound recording', 'CC0',
                     single_license=len(licenses)==1,
                     official_url=len(licenses)==1 and _CC0.fullmatch(licenses[0]),
                     original_upload=remix=='false',
                     creator_statement=_CREATOR.search(description),
                     no_conflicting_terms=beat_title(title) and not _EXCLUDE.search(description),
                     independent_producer=not re.search(r'\b(?:by|prod) '+re.escape(artist)+r'\b',
                                                        title+' '+description))


# Samples and pinned packs
CC0 = 'https://creativecommons.org/publicdomain/zero/1.0/'
BY3 = 'https://creativecommons.org/licenses/by/3.0/'

# Metadata is fetched on demand from reviewed upstream revisions. No audio
# index ships with the room. A pack never authorizes other paths in a fork.
PACKS = {
    'octal': ('octalmusic/octal-samples','22d222ce36e290ba3792c776811aa9c69dcc8776','Octal',CC0),
    'fashion': ('sfzinstruments/karoryfer.fashionbass','0703973b300a6bacb837602be9b588ab64732a72','Karoryfer Samples',CC0),
    'growly': ('sfzinstruments/karoryfer.growlybass','4f483268fc66b5a6d5781d421c0d11b8d08d3fc6','Karoryfer Samples',CC0),
    'salamander': ('sfzinstruments/SalamanderGrandPiano','3382bf9496bba2486f5ab0de55a264d1dfc38404','Alexander Holm',BY3),
}


COMPOSER_TERMS = 'CC0-1.0'


def sample_label(url):
    path=urlsplit(url).path
    if path.rstrip('/')=='/publicdomain/zero/1.0':
        return 'cc0'
    if re.fullmatch(r'/licenses/by/[1-4]\.\d/?',path):
        return 'by'
    return 'unknown'


def openverse_license(url):
    return re.sub(r'/deed[.][a-zA-Z_-]+/?$', '/', url or '')


def openverse_filter(allow_by):
    return 'cc0,by' if allow_by else 'cc0'


def freesound_filter(allow_by):
    return 'license:("Creative Commons 0" OR "Attribution")' if allow_by else 'license:"Creative Commons 0"'


def pulse_filter(allow_by):
    return {} if allow_by else {'license':'CC0-1.0'}


def sample(url, attribution, allow_by):
    # Verify the canonical license independently of provider search filters.
    try:
        u=urlsplit(url if isinstance(url,str) else '')
    except ValueError:
        u=urlsplit('')
    label=sample_label(u.geturl())
    by=label=='by'
    return _decision('Sample', 'CC0 or CC BY' if allow_by else 'CC0',
                     official_url=u.scheme in ('http','https') and u.netloc.lower() in
                                  ('creativecommons.org','www.creativecommons.org'),
                     supported_license=label in ('by','cc0'),
                     attribution_enabled=not by or allow_by,
                     attribution_present=not by or isinstance(attribution,str) and attribution.strip())


def allowed_sample(item, by):
    return sample(item.license_url,item.attribution,by).accepted


def same_freesound_license(actual, expected):
    def canonical(url):
        u=urlsplit(url)
        return (u.hostname,u.path.rstrip('/'))
    return _decision('Freesound original', 'as listed', same_license=canonical(actual)==canonical(expected)).accepted


def same_loop_license(actual, expected):
    return _decision('Pulse', 'as listed', same_url=actual.license_url==expected.license_url,
                     same_license=actual.license==expected.license).accepted


def pack_license(pack, url):
    return _decision(pack, PACKS[pack][3], same_license=url==PACKS[pack][3]).accepted


def pack_allowed(pack, allow_by):
    _, _, author, url = PACKS[pack]
    return sample(url,author,allow_by).accepted


# Recorded instrument banks. Sample terms can differ from the code license.
BANKS = {
    'FluidR3_GM': ('CC BY 3.0 US', 'by/3.0/us'),
    'MusyngKite': ('CC BY-SA 3.0', 'by-sa/3.0'),
    'FatBoy': ('CC BY-SA 3.0', 'by-sa/3.0'),
    'Tonejs': ('CC BY 3.0', 'by/3.0'),
}

def composer(license_value):
    return _decision('Composer', COMPOSER_TERMS, license_name=license_value==COMPOSER_TERMS).accepted


def vsco(license_blob):
    # The reviewed VSCO revision is bound to this exact LICENSE file.
    return _decision('VSCO', 'CC0', pinned_license=license_blob==(
        6555, '670154e3538863b2d9891fd5483160fbdfc89164')).accepted


def recent_checks(root):
    """Read only this brief. An empty audit means unknown, never permission."""
    from contextlib import closing
    import json
    from pathlib import Path
    import sqlite3

    db = Path(root).resolve()/'.soundbox'/'index.sqlite'
    if not db.is_file() or db.parent.is_symlink() or db.is_symlink():
        return []
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)) as connection:
        rows = connection.execute("""SELECT details FROM log WHERE op='license.check'
            AND seq > COALESCE((SELECT MAX(seq) FROM log WHERE op IN ('refs.begin','managed.begin')
                               AND status='ok'),0) ORDER BY seq""")
        return [json.loads(row[0]) for row in rows]


def summary():
    """Display the policy for this installation without contacting any provider."""
    print('YouTube studies              CC0 or explicit whole-work public-domain dedication')
    print('Wikimedia Commons            CC0 or confirmed public-domain metadata, own work')
    print('Freesound recordings         CC0 with publisher and whole-work checks')
    print('Sample search                CC0 by default. Optional CC BY with attribution')
    print('Imported packs               Declared terms only, no automatic verification')
    print('Composer and VSCO           ', COMPOSER_TERMS, 'and pinned CC0')
    for bank,(name,_) in BANKS.items():
        print(f'{bank:28} {name}')
    for pack,(_,_,_,url) in PACKS.items():
        print(f'{pack:28} {url}')
    print('\nSample search                Default   Attribution enabled')
    for name,url,credit in [
            ('CC0', CC0, ''), ('CC BY with credit', BY3, 'Author'), ('CC BY missing credit', BY3, ''),
            ('CC BY-SA',BY3.replace('/by/', '/by-sa/'),'Author'),
            ('CC BY-NC',BY3.replace('/by/', '/by-nc/'),'Author'), ('Unspecified', '', '')]:
        flags=['PASS' if sample(url,credit,by).accepted else 'FAIL' for by in (False,True)]
        print(f'{name:28} {flags[0]:9} {flags[1]}')


if __name__=='__main__':
    summary()
    checks = recent_checks('.')
    print(f'\nCurrent brief · {len(checks)} recorded license checks')
    for check in checks:
        state = 'PASS' if check['accepted'] else 'FAIL'
        print(state, check['item'] or '-', check['stage'], check['source'], check['expected'])
        if 'rights_status' in check:
            print('  rights',check['rights_status'],'| commercial use',check['commercial_use'])
        print('  passed', ', '.join(check['passed']) or '-')
        if check['failed']:
            print('  failed', ', '.join(check['failed']))
