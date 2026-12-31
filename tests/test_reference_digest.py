"""The study text on synthetic material with known tempo, key and pattern."""
import csv
import json
from pathlib import Path
from unittest.mock import patch
import unittest

import numpy as np
import soundfile as sf

from support import ProjectCase
import prep
import refs
from reference import digest


def pattern(bpm=147, bars=24, start=1.):
    step = 15/bpm
    rows = []
    for bar in range(bars):
        for lane, at in (('kick', (0, 7, 10)), ('snare', (8,)), ('hat', range(0, 16, 2))):
            rows += [(start+(16*bar+i)*step, lane, 1.) for i in at]
    return sorted(rows)


class DigestTests(ProjectCase):
    def test_tempo_and_pattern(self):
        rows = pattern()
        bpm, fit = digest.tempo(rows)
        self.assertAlmostEqual(bpm, 147, delta=.1)
        found = digest.groove(rows, bpm)
        self.assertTrue(found['grids']['kick'].startswith('x... ...x ..x. ....'))
        self.assertIn('half time', found['feel'])
        bar = 240/147
        self.assertAlmostEqual(((found['downbeat']-1)/bar+.5) % 1, .5, delta=.05)
        self.assertEqual(digest.tempo(rows[:10])[0], None)

    def test_bass_decides_between_relative_keys(self):
        folder = self.root/'notes'
        folder.mkdir()
        scale = ['A4', 'B4', 'C5', 'D5', 'E5', 'G5', 'E5', 'C5']
        for home, want in (('A2', 'A minor'), ('C3', 'C major')):
            with (folder/'notes.csv').open('w') as f:
                csv.writer(f).writerows([['second', 'length', 'note', 'part'], *([i, 1, n, 'other'] for i, n in enumerate(scale)),
                                         *([i, 2, home, 'bass'] for i in range(4))])
            self.assertEqual(digest.key_of_notes(folder)[0][0], want)

    def test_key_names_and_melody_alone(self):
        folder = self.root/'track'
        folder.mkdir()
        t = np.arange(44100*4)/44100
        # A minor: tonic, minor third and fifth.
        chord = sum(np.sin(2*np.pi*f*t) for f in (220, 261.63, 329.63, 440))*.1
        silence = np.zeros_like(chord)
        parts = dict(mix=[chord]*4, other=[chord]*4, bass=[silence, silence, silence, chord*3], drums=[silence, silence, silence, chord*3],
                     vocals=[silence]*4)
        for name, blocks in parts.items():
            sf.write(folder/f'{name}.wav', np.concatenate(blocks), 44100)
        self.assertIn('A minor', digest.key(folder))
        self.assertEqual(digest.alone(folder, 16), (0., 12.))
        with (folder/'notes.csv').open('w') as f:
            csv.writer(f).writerows([['second', 'length', 'note', 'part'], [0, 1, 'A3', 'other']])
        names = digest.share(folder, self.root/'named', 2)
        self.assertEqual(names, ['reference-2.wav', 'drums-2.wav', 'bass-2.wav', 'melody-2.wav', 'vocals-2.wav', 'notes-2.csv'])
        self.assertTrue(all((self.root/'named'/n).is_file() for n in names))


def row(n, title, seconds=150, **k):
    return dict(id=f'x{n}', source=f'https://www.youtube.com/watch?v=abcdefgh{n:03d}', title=title, duration_s=seconds, **k)


class PoolTests(ProjectCase):
    def find(self, answers):
        class Box:
            box = type('B', (), dict(root=self.root))()
            asked = []

            def begin(self):
                pass

            def chapter_hints(self, rows, *a, **k):
                return rows

            def find(self, text, *, lesson=False, limit=20):
                self.asked.append(text)
                return dict(candidates=answers(text, lesson))

            def songs(self, text, *, limit=10):
                return self.find(text)
        return Box()

    def test_recordings_leave_out_mixes_and_tutorials(self):
        box = self.find(lambda text, lesson: [row(9, 'How to make rage')] if lesson else [
            row(1, 'Night drive'), row(2, 'House mix 2026', 4000), row(3, 'Making a rage beat from scratch'),
            row(4, 'Rage beat tutorial'), row(5, 'Second song')])
        data = refs.pool(box, 'rage')
        self.assertEqual([r['title'] for r in data['recordings']], ['Night drive', 'Second song'])
        self.assertEqual(box.asked, ['rage', 'rage tutorial'])

    def test_recordings_are_offered_without_names(self):
        data = dict(brief='x', lessons=[dict(id='L01', title='How to mix')], recordings=[
            dict(id='R01', title='Nils Frahm - Says', about=refs.about(dict(title='Nils Frahm - Says'), 'Nils Frahm'))])
        text = prep._format_scan(data)
        self.assertIn('R01 | release by the artist', text)
        self.assertNotIn('Says', text)
        self.assertIn('How to mix', text)
        self.assertEqual(refs.about(dict(title='Nils Frahm Type Beat (No Drums)'), 'Nils Frahm'), 'beat in this style, no drums')

    def test_only_section_names_pass_as_chapters(self):
        for title, kept in (('INTRO', True), ('Hook 2', True), ('Fighting My Demons', False)):
            self.assertEqual(bool(digest._SECTION.search(title)), kept)

    def test_the_artist_comes_first(self):
        box = self.find(lambda text, lesson: [] if lesson else [dict(row(7, 'Says'), context='Nils Frahm')] if text == 'Nils Frahm' else [row(1, 'Sad piano')])
        for more in ({}, dict(artist='Nils Frahm')):
            data = refs.pool(box, 'Nils Frahm quiet piano' if not more else 'quiet piano', **more)
            self.assertEqual([r['title'] for r in data['recordings']], ['Says', 'Sad piano'])
        self.assertEqual(refs._artist('dark techno'), '')

    def test_study_needs_a_recording(self):
        box = self.find(lambda text, lesson: [row(9, 'How to make rage')] if lesson else [row(1, 'Night drive')])
        refs.pool(box, 'rage')
        with self.assertRaisesRegex(ValueError, 'at least one recording'):
            refs.choose(box, lessons=['L01'])

    def test_lesson_starts_after_the_greeting(self):
        chapters = [dict(at=0, title='Intro'), dict(at=20, title='Introduction'), dict(at=74, title='Drums')]
        self.assertEqual(refs._lesson_start(dict(raw=dict(public_chapters=chapters), duration_s=600)), 74)
        self.assertEqual(refs._lesson_start(dict(duration_s=300)), 50)


if __name__ == '__main__':
    unittest.main()
