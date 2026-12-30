"""Exercise search, access and real local analysis without any commercial recordings."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import json
import subprocess

import soundfile as sf
from support import ProjectCase, SR, hit
from reference import evidence, catalog, study
from refs import ReferenceBox
from session import Session


class References(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.refs.begin()
        self.r=Path('References')
        self.r.mkdir()
        self.wav=self.r/'A signal.wav'
        sf.write(self.wav,hit(90,SR*2),SR)

    def test_real_file_and_external_receipts(self):
        result=self.refs.find('signal',local=True)
        key=result['candidates'][0]['id']
        self.assertEqual(self.refs.status()['recording']['status'],'metadata_only')
        with patch.object(study.track,'overview',return_value=None),patch.object(study.track,'transcribe'):
            data=self.refs.open(key,seconds=1)
            self.refs.open(key,start=.5,seconds=1)
        item=self.refs.status()['recording']
        self.assertEqual(item['status'],'analyzed')
        self.assertEqual((item['sources'],item['seconds']),(1,1.5))
        self.assertIsNone(item['delivered'])
        clips=list(evidence.passages(self.root))
        seen={('input_audio',h) for p in clips for h in p['audio']}
        self.assertEqual(evidence.overview(self.refs.box,received=seen)['recording']['status'],'delivered')
        (Path(data['folder'])/'a0.wav').write_bytes(b'broken')
        self.assertEqual(self.refs.status()['recording']['seconds'],1)

    def test_short_video_requires_frame_and_audio(self):
        file=self.r/'tutorial.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=s=96x96:d=2',
                        '-i',str(self.wav),'-shortest','-c:v','mpeg4',str(file)],check=True)
        data=self.refs.open(str(file),seconds=1,lesson=True)
        seen={('input_audio',data['audio'][0]['sha256'])}
        self.assertEqual(evidence.overview(self.refs.box,received=seen)['lesson']['status'],'analyzed')
        seen.add(('input_image',data['frames'][0]['sha256']))
        self.assertEqual(evidence.overview(self.refs.box,received=seen)['lesson']['status'],'delivered')

    def test_first_source_search_and_independent_windows(self):
        import shutil
        shutil.rmtree(self.root / '.study', ignore_errors=True)
        out=StringIO()
        with redirect_stderr(out):
            self.refs.box.reference_checkpoint()
            ReferenceBox().box.reference_checkpoint()
        self.assertEqual(out.getvalue().count('[Reference Box]'),1)
        self.refs.text('article')
        self.assertEqual(self.refs.status()['recording']['status'],'text_only')
        self.refs.begin()
        self.assertEqual(self.refs.status()['recording']['status'],'not_attempted')
        with self.assertRaises(ValueError):
            self.refs.open('missing.wav')
        self.assertEqual(self.refs.status()['recording']['status'],'unavailable')
        self.assertEqual(self.refs.status()['lesson']['status'],'not_attempted')

    def test_lesson_chapters_and_audio_are_different(self):
        lesson='https://www.youtube.com/watch?v=abc123xyz00'
        row=dict(title='Production',source=lesson,provider='YouTube')
        fixture=dict(videoDetails=dict(videoId=lesson[-11:],lengthSeconds='200',
                                       shortDescription='0:00 Introduction\n1:12 Harmony'))
        with patch.object(catalog,'search',return_value=([row],[])):
            key=self.refs.find('example',lesson=True)['candidates'][0]['id']
        with patch.object(catalog,'_request',return_value='var ytInitialPlayerResponse = '+json.dumps(fixture)):
            self.assertEqual(self.refs.open(key)['chapters'][-1]['at'],72)
        self.assertEqual(self.refs.status()['lesson']['status'],'metadata_only')
        with patch.object(catalog,'_request',side_effect=OSError('offline')),self.assertRaises(ValueError):
            self.refs.open(key)
        self.assertEqual(self.refs.status()['lesson']['check_errors'],1)
        self.assertEqual(self.refs.status()['lesson']['status'],'metadata_only')

    def test_file_inside_references_is_never_an_automatic_one_shot(self):
        self.refs.box.refresh()
        self.assertFalse(self.refs.box.recent(3,refresh=False))
        s=Session(120,box=self.refs.box)
        s.add('kick',hit(90))
        s.bar(0).hits('kick',[0,2])
        report=s.export('out.wav')
        self.assertEqual(report['status'],'complete')
        self.assertEqual(report['research']['recording']['status'],'not_attempted')
        self.assertEqual(report['pipeline']['research'],report['research'])

    def test_wrong_id_cannot_masquerade_as_a_failed_media_attempt(self):
        key=self.refs.find('signal',local=True)['candidates'][0]['id']
        self.assertEqual(key,'ref-1')
        with self.assertRaisesRegex(ValueError,'Unknown candidate.*ref-1'):
            self.refs.open('ref-1e7e9900')
        self.assertEqual(self.refs.status()['recording']['status'],'metadata_only')
        self.assertEqual(ReferenceBox().candidate(key)['title'],'A signal')
        self.assertEqual(self.refs.find('signal',local=True)['candidates'][0]['id'],key)

    def test_compound_query_broadens_once_with_disclosure(self):
        song=dict(trackId=10,kind='song',trackName='Signal',artistName='Artist',collectionId=1)
        with patch.object(catalog,'_request',side_effect=['{"results":[]}',json.dumps(dict(results=[song]))]) as request:
            result=self.refs.find('Artist Producer')
        self.assertEqual(len(result['candidates']),1)
        self.assertEqual(request.call_args.args[2]['term'],'Artist')
        self.assertIn('Verify collaborators',result['warnings'][-1])

    def test_unrelated_results_do_not_hide_the_main_credit(self):
        def response(artist):
            song=dict(trackId=10,kind='song',trackName='Signal',artistName=artist,collectionId=1)
            return json.dumps(dict(results=[song]))
        with patch.object(catalog,'_request',side_effect=[response('OK Band'),response('A Name')]) as request:
            result=self.refs.find('A Name and ok')
        self.assertEqual(request.call_args.args[2]['term'],'A Name')
        self.assertEqual(result['candidates'][0]['title'],'A Name — Signal')
        self.assertIn('Discarded unrelated matches',result['warnings'][0])
        with patch.object(catalog,'_request',return_value=response('A NAME and ok')) as request:
            self.refs.find('A Name and ok')
        request.assert_called_once()

    def test_compressed_frame_rounding_only_affects_reminder(self):
        report={k:dict(status='analyzed',sources=n,seconds=59.989*n,seconds_by_source=[59.989]*n,
                       with_frames=n) for k,n in [('recording',3),('lesson',2)]}
        out=StringIO()
        with patch.object(evidence,'overview',return_value=report),redirect_stderr(out):
            evidence.remind(self.refs.box)
        self.assertNotIn('partial',out.getvalue())
        self.assertIn('119.978s',out.getvalue())

    def test_automatic_chapters_are_counted_separately(self):
        lessons=[dict(title='Tutorial',context=name,provider='YouTube',source='https://www.youtube.com/watch?v='+str(i)*11)
                 for i,name in enumerate(['one','one','two','three'])]
        with patch.object(catalog,'search',return_value=(lessons,[])):
            rows=self.refs.find('FX',lesson=True)['candidates']
        with patch.object(catalog,'chapters',return_value=dict(chapters=[dict(at=0,title='Start')])):
            self.refs.chapter_hints(rows)
        summary=self.refs.status()['lesson']
        self.assertEqual((summary['checks'],summary['automatic_checks'],summary['chapters']),(2,2,2))
        self.assertEqual(summary['status'],'metadata_only')
        self.assertNotIn('public_chapters',rows[1])

    def test_partial_chunks_and_external_paths(self):
        with self.assertRaises(ValueError):
            self.refs.open('../outside.wav')
        with patch.object(study.track,'overview',return_value=None),patch.object(study.track,'transcribe'):
            data=self.refs.open(str(self.wav))
        file=Path(data['folder'])/'receipt.json'
        data['audio'][0]['seconds']=.4
        file.write_text(json.dumps(data))
        self.assertEqual(self.refs.status()['recording']['sources'],0)

    def test_interrupted_operation_does_not_prove_media_access_or_failure(self):
        with evidence.study_attempt(self.refs.box,'lesson'):
            report=ReferenceBox().status()['lesson']
            self.assertEqual(report['status'],'started_unconfirmed')
            self.assertEqual(report.get('failed_studies',0),0)
            self.assertEqual(report['sources'],0)
        self.assertEqual(self.refs.status()['lesson'].get('unconfirmed_studies',0),0)
        with self.assertRaises(ValueError):
            self.refs.open('missing.wav')
        self.assertEqual(self.refs.status()['recording']['status'],'unavailable')

    def test_search_error_is_distinct_from_empty_results(self):
        with patch.object(catalog,'_request',side_effect=[TimeoutError(),'{"results":[]}']):
            self.refs.find('abc')
            self.refs.find('abc')
        r=self.refs.status()['recording']
        self.assertEqual((r['search_errors'],r['empty_searches']),(1,1))
