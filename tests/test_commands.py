"""Commands that any agent with a shell can run."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import soundfile as sf

import support
from support import ROOT, hit


class Commands(support.ProjectCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, cwd=self.root)

    def test_hear_lists_cards_plots_and_audio(self):
        for name, hz in (('a', 80), ('b', 300)):
            sf.write(self.root/f'{name}.wav', hit(hz), 44100)
        done = self.run_tool(ROOT/'kit'/'hear.py', 'a.wav', 'b.wav')
        self.assertEqual(done.returncode, 0, done.stderr)
        cards = [json.loads(x) for x in done.stdout.splitlines() if x.startswith('{')]
        self.assertEqual([c['name'] for c in cards], ['a.wav', 'b.wav'])
        files = [Path(x.split('  ')[0]) for x in done.stdout.splitlines() if x.startswith('/')]
        self.assertEqual([f.suffix for f in files], ['.png', '.png', '.wav', '.wav'])
        self.assertTrue(all(f.is_file() for f in files))

    def test_hear_opens_the_sources_of_a_session_excerpt(self):
        from session import Session
        s = Session(120)
        s.box
        s.add('kick', hit(60))
        s.bar(0).hits('kick', [0, 2])
        done = self.run_tool(ROOT/'kit'/'hear.py', s.listen(bar=0)['file'])
        self.assertIn('dry source '+s['kick']._sound_id[:12], done.stdout)

    def test_hear_shows_a_phrase_without_recordings(self):
        from session import Session
        from support import tone
        s = Session(120)
        s.box
        s.add('synth', tone)
        s.bar(0).note('synth', 0, 60, 2)
        done = self.run_tool(ROOT/'kit'/'hear.py', s.listen('synth', bar=0)['file'])
        self.assertIn('"kind": "render"', done.stdout)
        self.assertIn('.png', done.stdout)

    def test_hear_accepts_the_pick_of_a_recording(self):
        import soundbox
        box = soundbox.SoundBox(self.root)
        uid = box.add(hit(70), name='boom.wav').stem
        with box._db() as db:
            db.execute('INSERT INTO choices(token,data,ref) VALUES(?,?,?)',
                       ('pick-0123456789ab', json.dumps(dict(kind='shot', id='local:boom')), uid))
        done = self.run_tool(ROOT/'kit'/'hear.py', 'pick-0123456789ab')
        self.assertIn('boom.wav', done.stdout, done.stderr)

    def test_file_search_never_fails_silently(self):
        wrong = self.run_tool(ROOT/'kit'/'desk.py', 'sounds', 'kick')
        self.assertIn('kick is not a folder', wrong.stderr)
        self.assertIn('Nothing found', self.run_tool(ROOT/'kit'/'desk.py', 'sounds', self.root, 'kick').stdout)

    def test_hear_explains_a_missing_file(self):
        done = self.run_tool(ROOT/'kit'/'hear.py', 'nothing.wav')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Cannot open:', done.stderr)
        self.assertNotIn('Traceback', done.stderr)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg not installed')
    def test_study_prints_files_to_open(self):
        import numpy as np
        sf.write(self.root/'song.wav', np.tile(hit(110, 22050), (12, 1)), 44100)
        done = self.run_tool(ROOT/'kit'/'reference'/'study.py', 'song.wav', '--seconds', 4)
        self.assertEqual(done.returncode, 0, done.stderr)
        files = [Path(x.split('  ')[0]) for x in done.stdout.splitlines() if x.startswith('/')]
        self.assertTrue(files and all(f.is_file() for f in files), done.stdout)
        raw = self.run_tool(ROOT/'kit'/'reference'/'study.py', 'song.wav', '--seconds', 4, '--json')
        self.assertIn('timeline', json.loads(raw.stdout))


class Words(support.ProjectCase):
    def test_the_guide_search_takes_whole_questions(self):
        from desk import find
        self.assertTrue(find('underground 808 clipping'))
        self.assertIn('808', find('zzzqqq 808')[0].casefold())
        self.assertEqual(find('zzzqqq'), [])
        Path('far.md').write_text('early\n'+'x '*200+'needle here\nlast needle')
        rows = find('needle zzzqqq', root=Path.cwd())
        self.assertEqual([r.split()[0] for r in rows], ['far.md:2', 'far.md:3'])
        self.assertIn('needle here', rows[0])

    def test_points_are_removed_and_long_patterns_explained(self):
        from support import hit
        from session import Session, Pattern
        p = Pattern.hits([0, 1, 2, 3], beats=4)
        p.remove(p[1], 3)
        self.assertEqual([e.beat for e in p], [0, 2])
        s = Session(120)
        s.add('kick', hit(55))
        s.bar(0).place('kick', Pattern.hits([0, 4, 12], beats=16))
        with self.assertRaisesRegex(ValueError, r"bar=0, bars=4\) as p") as caught:
            s.bar(3).remove('kick')
        with s.edit('kick', bar=0, bars=4) as p:
            exec(str(caught.exception).split('as p: ')[1])
        self.assertEqual([e.beat for e in s.song.events], [0, 4])


class Extras(support.ProjectCase):
    def test_full_fetches_the_stem_model_once_and_replaces_a_broken_one(self):
        import hashlib
        from unittest import mock
        import banks
        model = self.root/'htdemucs.onnx'
        fetched = []

        def get(path, url, digest):
            fetched.append(url)
            path.write_bytes(b'model')

        with mock.patch.object(sys, 'prefix', str(self.root)), mock.patch.object(banks, '_get', get), \
                mock.patch.object(banks, 'STEMS', ('https://example.test/m', hashlib.sha256(b'model').hexdigest())), \
                mock.patch.object(banks.subprocess, 'run'):
            banks.reference_tools()
            banks.reference_tools()
            self.assertEqual(len(fetched), 1)
            model.write_bytes(b'half')
            banks.reference_tools()
        self.assertEqual((len(fetched), model.read_bytes()), (2, b'model'))


if __name__ == '__main__':
    unittest.main()
