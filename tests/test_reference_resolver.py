"""Offline checks for trusted acquisition, portable assets and local-only analysis."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from support import ProjectCase
from reference import catalog, commons, library, producer_plots, resolver, study, video, visual_study
from refs import ReferenceBox


class Assets(ProjectCase):
    def setUp(self):
        super().setUp()
        self.file=self.root/'demo.wav'
        sf.write(self.file,np.random.default_rng(1).normal(0,.01,(48000,2)),16000)
        self.page=commons.BASE+'Demo_Artist_type_beat.wav'
        self.item=library.Source(self.page,'Demo Artist type beat','recording',self.file,
                                 resolver.digest(self.file),available=3,complete=True,author='Maker')
        self.folder=self.root/'capture'

    def test_relocate_and_analyze_without_network(self):
        resolver.stage(self.item,self.folder,[dict(at=0,title='Begin')])
        self.file.unlink()
        moved=self.folder.rename(self.root/'other')/resolver.NAME
        with patch.object(video,'fetch',side_effect=AssertionError),patch('socket.create_connection',side_effect=AssertionError):
            self.assertEqual(video.info(str(moved))['chapters'][0]['title'],'Begin')
            data=study.prepare(str(moved),overview=False)
        self.assertEqual(data['source'],'local:'+self.item.sha256)
        self.assertEqual(data['public_source'],self.page)
        self.assertEqual(data['seconds'],3)
        self.assertTrue(data['audio'])
        with self.assertRaisesRegex(ValueError,'role'):
            study.prepare(str(moved),tutorial=True)

    def test_connect_denial_is_different_from_an_http_403(self):
        for stderr,code in [('Tunnel connection failed: 403 Forbidden','Proxy denied CONNECT'),
                            ('HTTP Error 403: Forbidden','HTTP Error 403')]:
            result=subprocess.CompletedProcess([],1,stderr=stderr)
            with patch.object(video.subprocess,'run',return_value=result),self.assertRaisesRegex(ValueError,code):
                video.run('unavailable')

    def test_manifest_wrong_role_incomplete_and_links(self):
        ref=resolver.stage(self.item,self.folder)
        doc=json.loads(ref.read_text())
        for change in [dict(filename='../demo.wav'),dict(kind='lesson'),dict(duration=99),
                       dict(webpage_url='https://x.com/path?signature=hidden'),dict(offset=1),
                       dict(chapters=[dict(at=3,title='End')]),dict(sha256='0'*64)]:
            ref.write_text(json.dumps({**doc,**change}))
            with self.assertRaises(ValueError):
                resolver.load(ref)
        ref.write_text(json.dumps(doc))
        p=ref.with_name('source.wav')
        p.unlink()
        p.symlink_to(self.file)
        with self.assertRaises(ValueError):
            resolver.load(ref)

    def test_reject_partial_bundle_without_overwriting(self):
        with self.assertRaises(ValueError):
            resolver.stage(replace(self.item,sha256='bogus'),self.folder)
        self.assertFalse(self.folder.exists())
        ref=resolver.stage(self.item,self.folder)
        with self.assertRaises(FileExistsError):
            resolver.stage(self.item,self.folder)
        self.assertTrue(ref.exists())

    def test_only_current_leads_and_retry_deduplication(self):
        from unittest.mock import Mock
        host=Mock(return_value=[self.item])
        lookup=resolver.Session(self.root).connector(host)
        target=dict(source=self.page,kind='recording',credit='Maker',title=self.item.title,duration=3)
        other=dict(source='https://other.invalid/track',kind='recording')
        self.assertFalse(list(lookup([other])))
        self.assertEqual(list(lookup([target])),[self.item])
        self.assertEqual(list(lookup([target])),[self.item])
        self.assertEqual(host.call_count,2)
        self.assertFalse(list(lookup([])))
        self.assertFalse(list(lookup([dict(target,kind='lesson')])))
        self.assertTrue(self.file.exists())

    def test_invalid_matches_do_not_block_a_later_retry(self):
        from unittest.mock import Mock
        target=dict(source=self.page,kind='recording',credit='Maker',title=self.item.title,duration=3)
        invalid=[replace(self.item,**kw) for kw in (dict(user_score=True),dict(title='Wrong'),
                dict(complete=False),dict(sha256='stale'),dict(path=self.root/'missing'))]
        host=Mock(side_effect=[invalid,[self.item],[]])
        lookup=resolver.Session(self.root).connector(host)
        self.assertEqual(list(lookup([target])),[])
        self.assertEqual(list(lookup([target])),[self.item])
        self.file.unlink()
        self.assertEqual(list(lookup([target])),[])
        self.assertEqual(host.call_count,3)

    def test_commons_only_gets_catalog_metadata(self):
        record=dict(user='Maker',duration=3,mime='audio/wav')
        entry=dict(title='File:Demo Artist type beat.wav',imageinfo=[record])
        with patch.object(commons,'query',return_value=dict(pages=[entry])) as metadata:
            self.assertEqual(commons.inspect(self.page).artist,'Maker')
            self.assertEqual(metadata.call_args.kwargs['iiprop'],'user|mime|size')
            for bad in [dict(user=''),dict(mime='image/png'),dict(duration=0)]:
                entry['imageinfo']=[dict(record,**bad)]
                with self.assertRaises(ValueError):
                    commons.inspect(self.page)

    def test_validation_rejects_truncated_media_and_still_lessons(self):
        self.assertEqual(resolver.validate_media(self.file,'recording',3),3)
        for kind,seconds in [('lesson',3),('recording',15)]:
            with self.assertRaisesRegex(ValueError,'incomplete_media'):
                resolver.validate_media(self.file,kind,seconds)
        with patch.object(video,'run',return_value='out_time_us=20000'):
            with self.assertRaisesRegex(ValueError,'incomplete_audio'):
                resolver.validate_media(self.file,'recording',3)

    @unittest.skipUnless(shutil.which('ffmpeg'),'Requires FFmpeg')
    def test_video_frame_clock_and_metadata(self):
        f=self.root/'test.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=128x96:rate=15',
                        '-i',str(self.file),'-c:v','mpeg4','-c:a','aac','-t','3',str(f)],check=True)
        item=replace(self.item,kind='lesson',path=f,sha256=resolver.digest(f))
        ref=resolver.stage(item,self.folder)
        with patch.object(video,'fetch',side_effect=AssertionError):
            window=video.clip(str(ref),1,1,self.root/'clip',frames=2)
            data=study.prepare(str(ref),start=1,seconds=1,tutorial=True)
        self.assertEqual(list(window['frames'].values()),[1.25,1.75])
        self.assertEqual(data['frames'][0]['at'],1.5)


class Peaks(ProjectCase):
    def test_metadata_survives_video_search_outage(self):
        raw=dict(user=dict(name='Producer'),title='Artist type beat',duration=110,id='abcd',permalink='/producer/track')
        with patch.object(catalog,'_videos',side_effect=OSError),patch.object(commons,'search',return_value=[]),\
                patch.object(producer_plots,'_data',return_value=[raw,raw,dict(raw,id='efgh',permalink='//bad')]):
            rows,warnings=catalog.search('Artist type beat','recording',limit=3,public_only=True)
        self.assertEqual([r['artist'] for r in rows],['Producer'])
        self.assertTrue(warnings)
        self.assertNotIn('audio',rows[0])

    def test_chart_cannot_claim_media_or_pass_with_the_wrong_answer(self):
        p=producer_plots.Plot('Maker','Demo type beat','https://audius.co/maker/slug','abc',100,('Demo',),120,'')
        peaks=dict(peaks=[20]*150+[200]*600,buckets=750,duration_ms=100000)
        with patch.object(producer_plots,'_data') as fetch:
            for bad in [dict(buckets=749),dict(duration_ms=48000),dict(peaks=[256]*750)]:
                fetch.return_value={**peaks,**bad}
                with self.assertRaises(ValueError):
                    producer_plots.fetch(p)
            fetch.return_value=peaks
            figure=producer_plots.fetch(p)
            with patch('secrets.randbelow',return_value=0):
                chapter=figure.chapter(self.root,1)
            self.assertEqual(chapter['kind'],'plot')
            self.assertNotIn('audio',chapter)
            self.assertEqual(figure.fingerprints(),producer_plots.fetch(replace(p,title='Other')).fingerprints())
            self.assertNotIn('texture',visual_study.verify(chapter,dict(higher='B',at=12)))
            with self.assertRaises(ValueError):
                visual_study.verify(chapter,dict(higher='A',at=12))
