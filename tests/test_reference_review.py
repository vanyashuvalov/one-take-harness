"""Offline regression tests for the research packet and the two-session transfer."""
from pathlib import Path
import json
import subprocess
from unittest.mock import patch

import soundfile as sf
from support import ProjectCase, SR, hit
from reference import relay, study
from refs import ReferenceBox


class Review(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.files=Path('References')
        self.files.mkdir()
        self.wav=self.files/'North.wav'
        sf.write(self.wav,hit(90,SR*3),SR)
        for name in ('overview','transcribe'):
            mock=patch.object(study.track,name,return_value=None)
            mock.start()
            self.addCleanup(mock.stop)

    def test_document_reuse_and_isolation(self):
        doc=self.refs.review(str(self.wav),start=1,seconds=1)
        self.assertEqual(len(doc['images']),1)
        self.assertIn('1–2 s',doc['chapters'][0]['label'])
        text=Path(doc['report']).read_text()
        self.assertIn('1-spectrum.png',text)
        self.assertIn('Band levels',text)
        self.assertEqual(self.refs.status()['recording']['delivered'],None)
        with patch.object(study,'prepare',side_effect=AssertionError):
            reused=self.refs.review()
        self.assertEqual(reused['images'],doc['images'])
        self.assertFalse(self.refs.review('absent.wav')['chapters'])
        self.refs.begin()
        self.assertFalse(self.refs.review()['chapters'])

    def test_explicit_local_footage_with_timed_captions(self):
        clip=self.files/'board.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=s=120x120:d=3',
                        '-i',str(self.wav),'-shortest','-c:v','mpeg4',str(clip)],check=True)
        clip.with_suffix('.vtt').write_text('WEBVTT\n\n00:00.000 --> 00:01.000\nEarlier\n\n'
                                         '00:01.000 --> 00:02.000\nShelf ![x](remote)\n')
        doc=self.refs.review(library=True,start=1,seconds=1)
        self.assertEqual(len(doc['chapters']),2)
        chapter=next(c for c in doc['chapters'] if c['kind']=='lesson')
        self.assertIn('Shelf',chapter['text'])
        self.assertNotIn('Earlier',chapter['text'])
        self.assertNotIn('![x]',chapter['text'])
        self.assertTrue(any(s.endswith('-frames.png') for s in chapter['images']))

    def test_missing_and_changed_evidence(self):
        data=self.refs.open(str(self.wav),seconds=1)
        directory=Path(data['folder'])
        (directory/'passage.wav').write_bytes(b'x')
        doc=self.refs.review()
        self.assertNotIn('1-spectrum.png',doc['images'])
        (directory/'analysis.json').write_text('{}')
        self.assertFalse(self.refs.review()['chapters'])

    def test_metadata_never_yields_a_chart(self):
        with patch.object(self.refs,'open',return_value=dict(access='metadata_only',title='Title')):
            doc=self.refs.review('ref-1')
        self.assertFalse(doc['chapters'])
        self.assertIn('Catalog only',doc['header'])
        self.assertFalse(doc['images'])

    def test_transfer_never_reuses_an_earlier_brief(self):
        self.refs.review(library=True)
        with self.assertRaises(ValueError):
            relay.study_transfer(self.root,'question',lambda *args:None,lambda parts:None)
        def prepare(root,request):
            self.assertIn('question',request)
            self.refs.review(library=True)
            return 'private researcher note'
        parts=relay.study_transfer(self.root,'question',prepare,lambda parts:parts)
        self.assertTrue(parts[0]['text'].startswith('question'))
        self.assertTrue(parts[-1]['image'].is_file())
        self.assertNotIn('private researcher note',str(parts))

    def test_relay_does_not_attach_changed_or_linked_files(self):
        doc=self.refs.review(library=True)
        asset=Path(doc['report']).parent/next(iter(doc['images']))
        original=asset.read_bytes()
        asset.write_bytes(b'bad')
        with self.assertRaises(ValueError):relay.packet(self.root,doc['report'])
        external=self.root/'not-a-report.png'
        external.write_bytes(original)
        asset.unlink()
        asset.symlink_to(external)
        with self.assertRaises(ValueError):relay.packet(self.root,doc['report'])
        with self.assertRaises(ValueError):relay.packet(self.root,'../RESEARCH.md')

    def test_no_out_of_project_media(self):
        nested=self.files/'nested'
        nested.mkdir()
        outside=self.root/'outside.wav'
        sf.write(outside,hit(300,SR),SR)
        (nested/'link.wav').symlink_to(outside)
        doc=self.refs.review(library=True)
        self.assertEqual(len(doc['chapters']),1)
        self.assertNotIn('outside',json.dumps(doc))

    def test_selection_passes_evidence_to_the_writer_once(self):
        def choose(request):
            self.assertIn('North.wav',request)
            self.assertNotIn(str(self.root),request)
            return '[1,"1"]'
        parts=relay.local_study(self.refs,'Study North',choose,lambda parts:parts)
        self.assertIn('Study North',parts[0]['text'])
        self.assertEqual(sum('image' in p for p in parts),1)
        self.assertEqual(self.refs.status()['recording']['study_starts'],1)
        for reply in ('[]','["../secret"]','[true]','[5]'):
            with self.assertRaises(ValueError):
                relay.prepare(self.refs,relay.inventory(self.root),reply)

    def test_candidate_lesson_captions_are_bound_to_the_passage(self):
        clip=self.files/'board.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=s=120x120:d=3',
                        '-i',str(self.wav),'-shortest','-c:v','mpeg4',str(clip)],check=True)
        clip.with_suffix('.srt').write_text('1\n00:00:00,000 --> 00:00:02,000\nOriginal\n')
        token=self.refs.find('board',local=True,lesson=True)['candidates'][0]['id']
        result=self.refs.review(lessons=[token])
        self.assertEqual(result['chapters'][0]['kind'],'lesson')
        clip.with_suffix('.srt').write_text('1\n00:00:00,000 --> 00:00:02,000\nChanged\n')
        reused=self.refs.review()
        self.assertIn('Original',reused['chapters'][0]['text'])
        self.assertNotIn('Changed',reused['chapters'][0]['text'])
        with self.assertRaises(ValueError):
            self.refs.review(start=42)

    def test_single_author_receives_only_the_explicit_sources(self):
        extra=self.files/'Other.wav'
        sf.write(extra,hit(330,SR),SR)
        parts=relay.direct_transfer(self.refs,'Use North but leave otherworldly choices to me',lambda p:p)
        self.assertEqual(len([p for p in parts if 'image' in p]),1)
        self.assertIn('North.wav',parts[1]['text'])
        self.assertNotIn('Other.wav',str(parts))
        with self.assertRaises(ValueError):
            relay.direct_transfer(self.refs,'New music',lambda p:p)
        folder=self.files/'second'
        folder.mkdir()
        (folder/self.wav.name).write_bytes(self.wav.read_bytes())
        with self.assertRaises(ValueError):
            relay.direct_transfer(self.refs,'North',lambda p:p)
        explicit=relay.direct_transfer(self.refs,'Study my file',lambda p:p,sources=extra)
        self.assertIn('Other.wav',explicit[1]['text'])
        with self.assertRaises(ValueError):
            relay.direct_transfer(self.refs,'Study my file',lambda p:p,sources=['../secret.wav'])

    def test_reopening_a_single_chapter_never_restarts_the_analyzer(self):
        import io
        import refs
        from contextlib import redirect_stdout, redirect_stderr
        sf.write(self.files/'Other.wav',hit(330,SR),SR)
        doc=self.refs.review(library=True)
        args=['refs.py','review','--json','--report',doc['report'],'--chapter']
        text=io.StringIO()
        with (patch('sys.argv',args+['2']), patch.object(study,'prepare',side_effect=AssertionError),
              redirect_stdout(text)):
            self.assertEqual(refs.main(),0)
        part=json.loads(text.getvalue())
        self.assertEqual(part['chapters'],doc['chapters'][1:])
        self.assertEqual(list(part['images']),doc['chapters'][1]['images'])
        for bad in (args+['0'],args+['1','--new'],args+['3'],['refs.py','review','--chapter','1']):
            with patch('sys.argv',bad), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                refs.main()

    def test_catalog_roles_and_unsupported_topics(self):
        catalog={'1':'References/Set A/Loop.wav','2':'References/Studio/Board.mp4'}
        prompt=relay.select_prompt('Find an exercise in echo design',catalog)
        self.assertIn('"collection": "Studio"',prompt)
        self.assertIn('"recordings"',prompt)
        self.assertIn('"lessons"',prompt)
        self.assertEqual(relay.selected_ids(catalog,'{"recordings":[1],"lessons":["2"]}'),{'1','2'})
        self.assertEqual(relay.selected_ids(catalog,'{"recordings":[],"lessons":[]}'),set())
        for bad in ('{"recordings":[2],"lessons":[]}', '{"recordings":[],"lessons":[1]}',
                    '{"recordings":[1]}', '{"recordings":[true],"lessons":[]}', '{"recordings":[],"lessons":"2"}'):
            with self.assertRaises(ValueError):
                relay.selected_ids(catalog,bad)

    def test_first_stage_may_choose_by_topic(self):
        observe=[]
        def choose(prompt):
            observe.append(prompt)
            return '{"recordings":["1"],"lessons":[]}'
        parts=relay.local_study(self.refs,'Find a bass example',choose,lambda parts:parts)
        self.assertEqual(len(observe),1)
        self.assertIn('North.wav',parts[1]['text'])
        self.assertEqual(sum('image' in p for p in parts),1)

    def test_missing_selection_is_logged_without_opening_media(self):
        with self.assertRaisesRegex(ValueError,'No matching sources'):
            relay.local_study(self.refs,'An absent lesson',lambda p:'{"recordings":[],"lessons":[]}',
                                 lambda p:self.fail('No evidence to hand off'))
        event=self.refs.box.events()[0]
        self.assertEqual((event['op'],event['status']),('refs.selection','error'))
        self.assertEqual(event['details']['selected'],0)
        self.assertNotIn('absent',str(event))
        self.assertIsNone(self.refs.status()['recording']['delivered'])
