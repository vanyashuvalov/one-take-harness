"""Verify permission, transfer and delivery separately, without any network or music."""
import json
from pathlib import Path
import subprocess
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from support import ProjectCase
from reference import catalog, download, production, resolver, study, track, video
from refs import ReferenceBox


class Download(ProjectCase):
    def setUp(self):
        super().setUp()
        self.page='https://www.youtube.com/watch?v=abcd1234xyz'
        self.record=dict(channel_id='UC'+'a'*22,context='Producer',duration=3,title='Demo Artist type beat',
                         description='I dedicate my original composition and recording to the public domain under CC0.')
        self.lesson=dict(self.record,title='How to make a Demo Artist type beat',
                         description='I release this video and its soundtrack under CC0.')
        self.lookup=self.enterContext(patch.object(catalog,'youtube_details',return_value=self.record))
        self.request=self.enterContext(patch.object(video,'_yt_dlp',side_effect=self.transfer))
        self.refs=ReferenceBox()
        self.refs.begin()

    def transfer(self,page,*args):
        self.assertEqual(page,self.page)
        filt=args[args.index('--match-filter')+1]
        for term in ['!is_live','channel_id = '+self.record['channel_id'],'id = abcd1234xyz','duration = 3']:
            self.assertIn(term,filt)
        self.assertNotIn('--simulate',args)
        self.assertIn('--max-filesize',args)
        fmt=args[args.index('-f')+1]
        pattern=args[args.index('-o')+1]
        path=Path(pattern.replace('%(ext)s','wav'))
        sf.write(path,np.random.default_rng(5).normal(0,.01,(3*16000,2)),16000)
        if 'height' in fmt:
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=128x96:rate=10',
                            '-i',str(path),'-c:v','mpeg4','-c:a','aac','-t','3',str(path.with_suffix('.mp4'))],check=True)
            path.unlink()
        return json.dumps(dict(id=page[-11:],channel_id=self.record['channel_id'],duration=3,
                               chapters=[dict(start_time=0,title='Intro'),dict(start_time=1,title='https://secret'),
                                         dict(start_time=2,title='End'),dict(start_time=6,title='Outside')]))

    def test_unverified_never_calls_media_transport(self):
        for desc in ['', 'Free download CC0', 'All samples are CC0.', 'Creative Commons Attribution',
                     'I release this composition and recording under CC0. Remix of a hit.',
                     self.record['description']+' All rights reserved.',
                     'Example:\n'+self.record['description'], self.lesson['description']]:
            self.lookup.return_value=dict(self.record,description=desc)
            with self.assertRaisesRegex(download.Unavailable,'rights_unverified'):
                download.acquire(self.page,self.root)
        self.lookup.return_value=dict(self.record,live=True)
        with self.assertRaisesRegex(download.Unavailable,'unsupported_media'):
            download.acquire(self.page,self.root)
        self.request.assert_not_called()

    def test_unknown_rights_remain_metadata_only(self):
        row=dict(title='Demo Artist type beat',provider='YouTube',source=self.page,artist='Producer',
                 duration=3,rights_status='study_only',commercial_use='allowed')
        with patch.object(catalog,'search',return_value=([row],[])):
            found=self.refs.find('Demo Artist type beat')['candidates'][0]
        self.lookup.return_value=dict(self.record,description='')
        session=resolver.Session(self.root)
        self.assertEqual(list(session.connector(self.refs.box)([found])),[])
        skipped,=[e['details'] for e in self.refs.box.events() if e['op']=='refs.skipped']
        self.assertEqual(skipped['reason'],'rights_unverified')
        for entry in (found,self.refs.candidate(found['id']),skipped):
            self.assertEqual(entry['rights_status'],'unknown')
            self.assertEqual(entry['commercial_use'],'not_cleared')
        self.request.assert_not_called()

    def test_private_and_arbitrary_urls_never_contact_a_provider(self):
        for url in ['https://www.youtube.com.fake/watch?v=abcd1234xyz','https://localhost/track.wav',
                    self.page+'&auth=private','file:///tmp/a.mp4','http://127.0.0.1/video','yt:../fake']:
            with self.assertRaises(download.Unavailable):
                download.acquire(url,self.root)
        self.lookup.assert_not_called()
        self.request.assert_not_called()

    def test_cli_and_standalone_share_verified_sidecar(self):
        with patch('sys.argv',['refs.py','download','yt:abcd1234xyz','--out','example']):
            from refs import main
            self.assertEqual(main(),0)
        manifest=str(self.root/'example'/resolver.NAME)
        doc=json.loads(Path(manifest).read_text())
        self.assertEqual(doc['rights_status'],'study_only')
        self.assertEqual(doc['commercial_use'],'not_cleared')
        self.assertEqual([r['title'] for r in video.info(manifest)['chapters']],['Intro','End'])
        self.assertNotIn('secret',Path(manifest).read_text())
        self.assertEqual(self.refs.status()['recording']['seconds'],0)
        r=study.prepare(manifest,overview=False)
        self.assertEqual(r['public_source'],self.page)
        self.assertEqual(r['seconds'],3)
        self.request.assert_called_once()
        direct=study.prepare(self.page,overview=False)
        self.assertEqual(direct['source'],r['source'])
        self.assertEqual(direct['chapters'],r['chapters'])

    def test_selected_lesson_keeps_its_role_and_removes_the_download(self):
        from refs import main
        from contextlib import redirect_stdout
        from io import StringIO
        self.lookup.return_value=self.lesson
        row=dict(provider='YouTube',source=self.page,context='Producer',title=self.lesson['title'],duration=3)
        with patch.object(catalog,'search',return_value=([row],[])):
            key=self.refs.find('demo',lesson=True)['candidates'][0]['id']
        out=StringIO()
        with patch('sys.argv',['refs.py','review','--download',key,key,'--json']),redirect_stdout(out):
            self.assertEqual(main(),0)
        doc=json.loads(out.getvalue())
        self.request.assert_called_once()
        self.assertEqual([c['kind'] for c in doc['chapters']],['lesson'])
        self.assertIn(self.page,doc['chapters'][0]['text'])
        self.assertIn('1-frames.png',doc['images'])
        self.assertFalse(list((self.root/'.study').glob('selected-*')))
        self.assertTrue((self.root/doc['report']).is_file())

    def test_lesson_needs_full_video_permission_and_real_frames(self):
        with self.assertRaises(download.Unavailable):
            video.clip(self.page,0,2,self.root/'wrong')
        self.request.assert_not_called()
        self.lookup.return_value=self.lesson
        result=study.prepare(self.page,seconds=2,tutorial=True)
        self.assertAlmostEqual(result['seconds'],2,delta=.05)
        self.assertEqual(len(result['frames']),1)
        self.assertEqual(result['public_source'],self.page)
        clip=video.clip(self.page,0,2,self.root/'video',frames=2)
        self.assertEqual(clip['source'],self.page)
        self.assertEqual(len(clip['frames']),2)

    def test_changed_metadata_or_partial_transfer_is_not_published(self):
        bad=dict(source=self.page,kind='recording',credit='Other',title=self.record['title'],duration=3)
        with self.assertRaisesRegex(download.Unavailable,'listing_changed'):
            download.acquire(self.page,self.root,lead=bad)
        self.request.assert_not_called()
        folder=self.root/'cache'
        folder.mkdir()
        def wrong(*args):
            data=json.loads(self.transfer(*args))
            return json.dumps(dict(data,channel_id='UC'+'b'*22))
        def broken(*args):
            path=Path(args[args.index('-o')+1].replace('%(ext)s','wav'))
            path.write_bytes(b'partial')
            raise ValueError('Proxy denied CONNECT (403) before TLS https://secret')
        def short(*args):
            data=self.transfer(*args)
            path=Path(args[args.index('-o')+1].replace('%(ext)s','wav'))
            sf.write(path,np.zeros(10000),16000)
            return data
        for callback,reason in [(wrong,'download_mismatch'),(broken,'proxy_denied'),(short,'incomplete_media')]:
            self.request.side_effect=callback
            with self.assertRaisesRegex(download.Unavailable,reason):
                download.acquire(self.page,folder)
            self.assertFalse(list(folder.iterdir()))

    def test_no_second_transfer_on_map_failure_or_unverified_fallback(self):
        with patch.object(track,'overview',side_effect=ValueError('unavailable')):
            r=study.prepare(self.page)
        self.assertTrue(r['overview']['warnings'])
        self.request.assert_called_once()
        self.lookup.return_value=dict(self.record,description='')
        with self.assertRaisesRegex(download.Unavailable,'rights_unverified'):
            study.prepare(self.page)
        self.request.assert_called_once()

    def test_managed_discovery_rechecks_eligibility_and_deduplicates(self):
        offers=[]
        def research(prompt):
            offers.append(json.loads(prompt.splitlines()[-1]))
            return json.dumps(dict(producer_search=[dict(url=self.page,license='CC0')]))
        def run():
            with patch.object(catalog,'search',return_value=([],[])),patch('reference.guides.discover',return_value=([],[])),\
                    patch('reference.open_beats.search',return_value=([],[])),self.assertRaises(production.Incomplete):
                production.run(self.refs,'Demo Artist type beat',research,Mock(),Mock(),attempts=2)
        run()
        self.request.assert_called_once()
        self.assertEqual(next(iter(offers[-1]['sources'].values()))['work'],self.page)
        self.assertEqual(offers[-1]['discovery']['previous_submissions'][0]['status'],'media_available')
        self.assertEqual(self.refs.status()['recording']['seconds'],0)
        self.lookup.return_value=dict(self.record,description='FREE')
        offers.clear()
        run()
        self.request.assert_called_once()
        self.assertFalse(offers[-1]['sources'])
        self.assertEqual(offers[-1]['discovery']['previous_submissions'][0]['reason'],'rights_unverified')

    def test_permission_is_rechecked_at_transfer_and_never_granted_by_a_lead(self):
        session=resolver.Session(self.root)
        self.lookup.side_effect=[self.record,dict(self.record,description='Removed')]
        row=dict(source=self.page,kind='recording',license='CC0',artist='Demo Artist')
        self.assertEqual(list(session.connector(self.refs.box)([row])),[])
        self.assertEqual(session.outcomes[self.page],'rights_unverified')
        self.request.assert_not_called()

    def test_short_link_drops_tracking_and_stale_ref_ids_are_rejected(self):
        self.assertEqual(video.full('https://youtu.be/abcd1234xyz?si=private'),self.page)
        with patch.object(catalog,'search',return_value=([dict(provider='YouTube',source=self.page,
                artist='Producer',title=self.record['title'],duration=3)],[])):
            item=self.refs.find('demo')['candidates'][0]
        self.refs.begin()
        with patch('sys.argv',['refs.py','download',item['id'],'--out','old']),patch('sys.stderr'),self.assertRaises(SystemExit):
            from refs import main
            main()
        self.request.assert_not_called()
        self.lookup.assert_not_called()

    def test_lesson_cannot_use_a_recording_or_a_missing_last_frame(self):
        with video.fetch(self.page,'recording') as manifest:
            with self.assertRaisesRegex(ValueError,'recording'):
                video.clip(manifest,0,1,self.root/'clip')
        self.lookup.return_value=self.lesson
        with patch.object(video,'run',side_effect=['out_time_us=3000000','frame=1','frame=0']),\
                self.assertRaisesRegex(download.Unavailable,'incomplete_video'):
            download.acquire(self.page,self.root,'lesson')

    def test_duration_cannot_hide_a_short_audio_stream(self):
        with patch.object(video,'run',return_value='out_time_us=1200000'),\
                self.assertRaisesRegex(download.Unavailable,'incomplete_audio'):
            download.acquire(self.page,self.root)

    def test_effect_library_does_not_cover_beats_or_other_publishers(self):
        info=dict(self.record,title='Rain sound effects',context='SFXMint',
                  description='All sounds released under CC0. https://sfxmint.com/sounds/rain')
        self.assertEqual(download.permission(info,'recording'),'rights_unverified')
        info['channel_id']='UCjFPJ0SIj9U9aYG0pF9WU9g'
        self.assertEqual(download.permission(info,'recording'),'check_media')
        self.assertEqual(download.permission(info,'lesson'),'rights_unverified')
        self.assertEqual(download.permission(dict(info,title='Type beat with sound effects'),'recording'),'rights_unverified')
