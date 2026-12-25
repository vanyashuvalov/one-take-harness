"""Recorded loops: tempo, cuts, saving and the messages an agent acts on."""
from contextlib import redirect_stderr
import io
import unittest

import numpy as np
import soundfile as sf

from support import ProjectCase, SR, hit, tone
from loops import Loop, loop
from session import Session


def groove(bpm, beats=(0, 1, 2, 3), length=4, tail=0):
    """Clicks of different pitch, so a cut can be recognized."""
    x = np.zeros((round((length*60/bpm+tail)*SR), 2), 'float32')
    for i, b in enumerate(beats):
        h, at = hit(300*(i+1), 6000)*np.linspace(1, 0, 6000, dtype='float32')[:, None], round(b*60*SR/bpm)
        x[at:at+len(h)] += h[:len(x)-at]
    return x


def starts(x, gap=.05):
    """Beats of the song are measured from the sound itself, in seconds."""
    loud = np.flatnonzero(np.abs(x).max(1) > .1)
    return [i/SR for k, i in enumerate(loud) if k == 0 or i-loud[k-1] > gap*SR]


def pitch(x):
    return float(np.argmax(np.abs(np.fft.rfft(x[:4000, 0]*np.hanning(4000), 1 << 16)))*SR/(1 << 16))


class Playing(ProjectCase):
    def song(self, source, tempo=120, **options):
        s = Session(tempo)
        s.box
        with redirect_stderr(io.StringIO()) as said:
            s.add('break', loop(source, **options))
        self.said = said.getvalue()
        return s

    def test_a_long_note_repeats_the_loop_in_the_song_tempo(self):
        s = self.song(groove(100), 125, bars=1)
        s.bar(0).phrase('break', [(0, 0, 32)])
        self.assertEqual(s.bars, 8)
        x = s.render(32, solo='break', master=False)
        found = starts(x)
        self.assertEqual(len(found), 32)
        np.testing.assert_allclose(found, np.arange(32)*60/125, atol=.012)
        self.assertAlmostEqual(pitch(x), 300, delta=12)  # Stretched, not sped up.
        self.assertIn('Hits at beat: 0 mid, 1 mid', self.said)

    def test_the_exact_tempo_leaves_the_recording_alone(self):
        source = groove(120)
        s = self.song(source, 120, bars=1)
        s.bar(0).phrase('break', [(0, 0, 4)])
        np.testing.assert_allclose(s.render(4, solo='break', master=False), source, atol=1e-6)

    def test_speed_moves_the_pitch(self):
        s = self.song(groove(100), 150, bars=1, fit='speed')
        s.bar(0).phrase('break', [(0, 0, 4)])
        x = s.render(4, master=False)
        self.assertAlmostEqual(pitch(x), 450, delta=12)
        np.testing.assert_allclose(starts(x), np.arange(4)*.4, atol=.006)

    def test_hits_move_without_a_change_in_sound(self):
        source = groove(100)
        for tempo in (150, 80):
            s = Session(tempo)
            with redirect_stderr(io.StringIO()):
                s.add('break', loop(source, bars=1, fit='hits'))
            s.bar(0).phrase('break', [(0, 0, 4)])
            x = s.render(4, master=False)
            np.testing.assert_allclose(starts(x), np.arange(4)*60/tempo, atol=.002)
            at, was = round(2*60*SR/tempo), round(2*60*SR/100)
            apart = min(np.abs(x[at+i:at+i+4000]-source[was:was+4000]).max() for i in range(-30, 31))
            self.assertLess(apart, .002)

    def test_pieces_in_a_new_order(self):
        s = self.song(groove(120), bars=1)
        s.bar(0).phrase('break', [(0, 2, .5), (1, 0, .5), (2, 3, 1, .5)])
        x = s.render(4, master=False)
        for beat, hz in ((0, 900), (1, 300), (2, 1200)):
            self.assertAlmostEqual(pitch(x[round(beat*.5*SR):]), hz, delta=12)
        self.assertEqual(len(starts(x)), 3)

    def test_neighbouring_pieces_rebuild_a_loose_performance(self):
        # The second hit is 25 ms early, the third 30 ms late. A cut on the grid would click or lose them.
        source = groove(120, (0, .95, 2.06, 3))
        s = self.song(source, bars=1)
        s.bar(0).phrase('break', [(i, i, 1) for i in range(4)])
        x = s.render(4, master=False)
        np.testing.assert_allclose(starts(x), starts(source), atol=.001)
        s.bar(0).remove('break')
        s.bar(0).phrase('break', [(0, 0, 1)])  # The early second hit must not leak in.
        self.assertEqual(len(starts(s.render(4, master=False))), 1)

    def test_the_ending_rings_past_the_last_bar(self):
        x = groove(120, tail=.5)
        x[:, :] += tone(220, len(x)/SR, SR)[:len(x), None]*.3
        s = self.song(x, bars=1, bpm=120)
        s.bar(0).phrase('break', [(0, 0, 4)])
        out = s.render(8, master=False)
        self.assertGreater(np.abs(out[2*SR+2000:2*SR+8000]).max(), .02)
        self.assertEqual(np.abs(out[round(2.6*SR):]).max(), 0)

    def test_a_texture_keeps_its_pace_and_has_no_seam(self):
        rng = np.random.default_rng(1)
        noise = rng.normal(0, .1, (3*SR, 2)).astype('float32')
        s = self.song(noise, 90, fit='free')
        s.bar(0).phrase('break', [(0, 0, 16)])
        x = s.render(16, master=False)
        level = [np.sqrt(np.mean(x[i:i+2000]**2)) for i in range(4000, len(x)-4000, 2000)]
        self.assertGreater(min(level), .07)
        self.assertLess(max(level), .13)

    def test_it_is_saved_and_follows_a_new_tempo(self):
        sf.write('Dusty 100 BPM.wav', groove(100), SR)
        s = self.song('Dusty 100 BPM.wav', 110, semitones=-2)
        s.bar(0).phrase('break', [(0, 0, 8)])
        before = s.render(8)
        s.save()
        s = Session.open()
        self.assertIsInstance(s['break'].source, Loop)
        np.testing.assert_array_equal(s.render(8), before)
        s.bpm = 140
        np.testing.assert_allclose(starts(s.render(8, master=False))[:4], np.arange(4)*60/140, atol=.012)

    def test_transpose_moves_a_loop_only_by_name(self):
        s = self.song(groove(120), bars=1)
        s.add('lead', tone)
        s.bar(0).phrase('break', [(0, 0, 4)]).phrase('lead', [(0, 60, 1)])
        with redirect_stderr(io.StringIO()) as said:
            s.transpose(3)
        self.assertIn('Loops keep their pitch: break', said.getvalue())
        self.assertEqual([e.key for e in s.song.events], [0, 63])
        with redirect_stderr(io.StringIO()):
            s.transpose(12, 'break')
        self.assertEqual([e.key for e in s.song.events], [0, 63])
        self.assertAlmostEqual(pitch(s.render(4, solo='break', master=False)), 600, delta=25)


class Messages(ProjectCase):
    def test_an_unknown_length_lists_the_options(self):
        with self.assertRaisesRegex(ValueError, 'bars=2 is 160 BPM'):
            loop(groove(160, length=8))

    def test_the_length_and_tempo_must_fit_the_file(self):
        with self.assertRaisesRegex(ValueError, 'the recording has 2.00 s'):
            loop(groove(120), bars=4, bpm=120)
        with self.assertRaisesRegex(ValueError, 'Check the number of bars'):
            loop(groove(120), bars=16)

    def test_a_long_recording_with_a_named_tempo_gives_its_first_bars(self):
        sf.write('Set 120 BPM.wav', groove(120, length=16), SR)
        long = loop('Set 120 BPM.wav', bars=1)
        self.assertEqual((long.beats, long.bpm), (4, 120))
        self.assertIn('12 more beats', str(long))
        # The name counts in half time here, the given length is right.
        self.assertAlmostEqual(loop('Set 120 BPM.wav', bars=8).bpm, 240)

    def test_a_melodic_loop_names_its_notes_and_drums_do_not(self):
        chord = sum(tone(hz, 2, SR) for hz in (220, 261.63, 329.63))
        self.assertEqual(sorted(loop(chord, bars=1).notes()), ['A', 'C', 'E'])
        self.assertEqual(sorted(loop(chord, bars=1, semitones=2).notes()), ['B', 'D', 'F#'])
        self.assertEqual(loop(groove(120), bars=1).notes(), [])

    def test_a_pitch_instead_of_a_place_is_explained(self):
        s = Session(120)
        with redirect_stderr(io.StringIO()):
            s.add('break', loop(groove(120), bars=1))
        with self.assertRaisesRegex(ValueError, 'the beat inside the loop'):
            s.bar(0).phrase('break', [(0, 60, 4)])
        self.assertEqual(s.song.events, [])


if __name__ == '__main__':
    unittest.main()
