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


class Notes(support.ProjectCase):
    def test_a_struck_again_pitch_stays_two_notes(self):
        import numpy as np
        from reference import track
        t = np.arange(61)*.0116
        active = np.r_[np.ones(60, bool)]
        attack = np.zeros(60)
        attack[[1, 30]] = .9
        self.assertEqual([(int(i), int(k)) for i, k in track.strikes(t, active, attack)], [(1, 30), (30, 60)])

    def test_drum_strokes_come_as_text(self):
        import numpy as np
        from reference import track
        rate, rng = 44100, np.random.default_rng(2)
        t = np.arange(rate//4)/rate
        kick = np.sin(2*np.pi*(50*t+4*(1-np.exp(-t*40))))*np.exp(-t*14)
        snare = .5*np.sin(2*np.pi*230*t)*np.exp(-t*16)+.15*rng.standard_normal(len(t))*np.exp(-t*18)
        noise = np.fft.rfft(rng.standard_normal(len(t)))
        noise[:len(noise)*8000//22050] = 0
        hat = .1*np.fft.irfft(noise, len(t))*np.exp(-t*70)
        x = np.zeros(int(4.5*rate))
        for sound, beats in ((kick, (0, 2, 4, 6)), (snare, (1, 3, 5, 7)), (hat, np.arange(16)/2)):
            for beat in beats:
                i = int(beat*rate/2)
                x[i:i+len(t)] += sound
        sf.write('drums.wav', np.stack([x, x], 1), rate)
        found = track.hits(Path('drums.wav'))
        for lane, beats in (('kick', [0, 2, 4, 6]), ('snare', [1, 3, 5, 7])):
            self.assertEqual([round(at*2, 1) for at, name, *_ in found if name == lane], beats)
        self.assertLessEqual({n/2 for n in range(16)}, {round(at*2, 1) for at, name, *_ in found if name == 'hat'})
        Path('hits.csv').write_text('second,drum,strength,open\n0,kick,1,0\n0.5,hat,0.4,1\n2,snare,0.9,0\n')
        self.assertEqual(track.beats('.', 0, 4, bpm=120),
                         ['drums', 'bar 0 | kick 0.00 | hat 1.00 x0.4 open', 'bar 1 | snare 0.00'])

    def test_a_late_kick_names_the_start_of_the_beat(self):
        from reference import track
        rows = ''.join(f'{.3+i/2},kick,1,0\n' for i in range(8))
        Path('hits.csv').write_text('second,drum,strength,open\n'+rows)
        self.assertAlmostEqual(track.shift('.', 0, 4, 120), .6)
        Path('hits.csv').write_text('second,drum,strength,open\n0.3,kick,1,0\n')
        self.assertIsNone(track.shift('.', 0, 4, 120))

    def test_a_nearly_silent_stem_gives_no_notes(self):
        from reference import track
        for name, gain in (('mix', 1), ('bass', .7), ('vocals', .01)):
            sf.write(name+'.wav', gain*hit(110, 22050), 44100)
        self.assertEqual(track.present(Path('.'), ['bass', 'vocals']), ['bass'])

    def test_the_notes_of_a_passage_come_as_text(self):
        from reference import track
        Path('notes.csv').write_text('second,length,note,part\n0.5,0.25,A1,bass\n1.0,0.5,E4,other\n1.01,0.5,C4,other\n'
                                     '2.5,0.5,A1,bass\n9,1,C2,bass\n')
        self.assertEqual(track.score('.', .5, 4, bpm=120),
                         ['bass', 'bar 0 | 0.00 A1 0.5', 'bar 1 | 0.00 A1 1', 'other', 'bar 0 | 1.00 C4+E4 1'])
        self.assertEqual(track.score('.', 8, 4), ['bass', '9.00 C2 1', 'other', 'no notes found'])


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
