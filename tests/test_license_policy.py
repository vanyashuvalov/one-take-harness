"""Offline policy and audit tests. No live catalog or media requests."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import json

from support import ProjectCase
import license_policy as policy
from reference import catalog, download, resolver
from refs import ReferenceBox


class LicensePolicy(ProjectCase):
    def test_public_domain_needs_a_whole_work_statement(self):
        def check(description, kind='recording'):
            return policy.youtube(dict(title='Test',context='Publisher',channel_id='UC'+'a'*22,
                                       description=description),kind)
        full='I dedicate my original composition and recording to the public domain.'
        lesson='I dedicate this video and its soundtrack to the public domain.'
        for text in (full,'I release my original composition and recording under CC0-1.0.',
                     'I release my original composition and recording under Creative Commons Zero.'):
            self.assertTrue(check(text).accepted)
        self.assertTrue(check(lesson,'lesson').accepted)
        for text in ('',lesson,'Public domain','I dedicate my composition to the public domain.',
                     'Example:\n'+full,full+'\nNoncommercial use only',full+'\nCC BY-SA',
                     full+'\nThis is not public domain.',full+'\nCredit required.'):
            self.assertFalse(check(text).accepted,text)
        self.assertFalse(check(full,'lesson').accepted)

    def test_commons_without_license_link_needs_positive_public_domain_fields(self):
        tags=dict(LicenseShortName='Public domain',License='pd',Copyrighted='False',
                  Credit='<span class="int-own-work">',Artist='Author',AttributionRequired='false')
        def check(data):
            return policy.commons({k:dict(value=v) for k,v in data.items()},'Author')
        self.assertTrue(check(tags).accepted)
        for key in tags:
            self.assertFalse(check({k:v for k,v in tags.items() if k!=key}).accepted,key)
        for changes in (dict(LicenseUrl=policy.BY3),dict(License='cc-by'),dict(Copyrighted='True'),
                        dict(AttributionRequired='true'),dict(Artist='Other'),dict(LicenseShortName='CC0')):
            self.assertFalse(check({**tags,**changes}).accepted,changes)

    def test_sample_terms_do_not_grant_recording_rights(self):
        self.assertTrue(policy.sample(policy.CC0,'',False).accepted)
        self.assertFalse(policy.sample(policy.BY3,'Author',False).accepted)
        self.assertTrue(policy.sample(policy.BY3,'Author',True).accepted)
        self.assertIn('attribution_present',policy.sample(policy.BY3,'  ',True).failed)
        for url in ('',policy.CC0.replace('.org','.org.invalid'),policy.BY3.replace('/by/','/by-sa/'),
                    policy.BY3.replace('/by/','/by-nc/')):
            self.assertFalse(policy.sample(url,'Author',True).accepted)
        self.assertFalse(policy.beat_index(policy.BY3,direct=True))
        self.assertFalse(policy.pack_allowed('salamander',False))
        self.assertTrue(policy.pack_allowed('salamander',True))
        self.assertFalse(policy.pack_license('octal',policy.BY3))
        self.assertFalse(policy.composer('CC-BY-3.0'))
        self.assertFalse(policy.vsco((6555,'0'*40)))

    def test_commons_separates_identity_from_terms(self):
        tags={'LicenseShortName':'CC0','LicenseUrl':policy.CC0,'AttributionRequired':'false',
              'Credit':'<span class="int-own-work">','Artist':'A &amp; B'}
        def check():
            return policy.commons({k:dict(value=v) for k,v in tags.items()},'A & B')
        self.assertTrue(check().accepted)
        tags['LicenseUrl']=policy.CC0.replace('commons.org','commonsXorg')
        tags['Artist']='Other'
        self.assertEqual(check().failed,('official_url','uploader_is_artist'))

    def test_audit_is_scoped_and_does_not_record_provider_text(self):
        self.assertEqual(policy.recent_checks(self.root),[])
        self.assertFalse((self.root/'.soundbox').exists())
        box=ReferenceBox()
        def evaluate(number):
            with policy.audit(box.box,'listing',str(number)):
                return policy.youtube(dict(description='private text'), 'recording')
        with ThreadPoolExecutor(3) as pool:
            decisions=list(pool.map(evaluate,range(5)))
        self.assertTrue(all('dedication' in d.failed for d in decisions))
        policy.youtube({},'recording')
        audit=policy.recent_checks(self.root)
        self.assertEqual(sorted(row['item'] for row in audit),list('01234'))
        self.assertTrue(all(row['rights_status']=='unknown' and
                            row['commercial_use']=='not_cleared' for row in audit))
        self.assertNotIn('private text',json.dumps(audit))
        box.begin()
        self.assertEqual(policy.recent_checks(self.root),[])

    def test_recheck_is_independent_of_the_listing(self):
        box=ReferenceBox()
        row=dict(id='ref-1',source='https://www.youtube.com/watch?v=abcd1234xyz',kind='recording')
        good=dict(title='Test',context='Publisher',channel_id='UC'+'a'*22,duration=3,
                  description='I dedicate my original composition and recording under CC0.')
        session=resolver.Session(self.root)
        with patch.object(catalog,'youtube_details',side_effect=[good,dict(good,description='')]), \
             patch.object(download.video,'_transfer',side_effect=AssertionError):
            self.assertEqual(list(session.connector(box.box)([row])),[])
        audit=policy.recent_checks(self.root)
        self.assertEqual([(e['stage'],e['accepted']) for e in audit],[('listing',True),('download',False)])
        self.assertEqual([e['rights_status'] for e in audit],['study_only','unknown'])
        self.assertIn('full_work',audit[-1]['failed'])
        self.assertEqual(session.outcomes[row['source']],'rights_unverified')

    def test_disallowed_and_stale_selections_do_not_reopen_prior_chapters(self):
        refs=ReferenceBox()
        candidate=dict(title='Test',provider='YouTube',artist='Name',duration=3,
                       source='https://www.youtube.com/watch?v=abcd1234xyz')
        with patch.object(catalog,'search',return_value=([candidate],[])):
            key=refs.find('Test')['candidates'][0]['id']
        with patch.object(catalog,'youtube_details',return_value={}), \
             patch.object(download,'acquire',side_effect=AssertionError):
            result=refs.review(key,download=True)
            self.assertIn('rights_unverified',result['header'])
            self.assertEqual(result['chapters'],[])
            refs.begin()
            with self.assertRaises(ValueError):
                refs.review(key,download=True)
        self.assertFalse(list((self.root/'.study').glob('selected-*')))
