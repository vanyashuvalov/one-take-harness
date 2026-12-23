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


if __name__ == '__main__':
    unittest.main()
