"""Ready effects: what they do, what song.json keeps and what old songs sound like."""
from contextlib import redirect_stderr
import io
import json
import unittest

import numpy as np

from support import ProjectCase, SR, hit, tone
import dsp
import effects
from effects import chorus, compress, crush, delay, eq, highpass, limit, lowpass, phaser, reverb, saturate, tape, width
import project
from session import Session


def stereo(x):
    return np.column_stack([x, x]).astype('float32')


def level(x, hz):
    """Amplitude of one frequency in the left channel."""
    x = x[SR//4:, 0]
    return 2*abs(np.mean(x*np.exp(-2j*np.pi*hz*np.arange(len(x))/SR)))


READY = dict(eq=eq(low_cut=35, high_cut=15000, bells=[(300, -3), (2500, 2, .8)], low_shelf=(90, 1), high_shelf=(8000, 1.5, .7)),
             compress=compress(threshold_db=-24, mix=.6, gain_db=2), limit=limit(ceiling_db=-3, gain_db=4), saturate=saturate(3, mix=.5),
             tape=tape(.6, tone=.4), reverb=reverb(size=.4, mix=.2), delay=delay(seconds=.2, mix=.3), lowpass=lowpass(900),
             highpass=highpass(200), chorus=chorus(), phaser=phaser(), crush=crush(bits=6, rate_hz=11025), width=width(.3))


class Clipper(unittest.TestCase):
    def test_it_matches_one_take_composer(self):
        t = np.arange(4000)/SR
        x = 1.2*np.sin(2*np.pi*220*t)*np.exp(-9*t)
        # Printed by the master of TaktDSP.cpp with its delay removed.
        np.testing.assert_allclose(dsp.softclip(stereo(x))[200:3900:331, 0], [-0.0164, -0.8953, 0.8993, -0.2824, -0.5296, 0.888, -0.4309, -0.2494, 0.7103, -0.4859, -0.0376, 0.4653], atol=5e-4)

    def test_quiet_audio_is_untouched_and_loud_audio_stays_inside(self):
        quiet = stereo(tone(300, 1, SR))
        np.testing.assert_array_equal(dsp.softclip(quiet), quiet)
        self.assertLess(np.abs(dsp.softclip(quiet*40)).max(), 1)
        self.assertEqual(dsp.softclip(np.zeros((0, 2), 'float32')).shape, (0, 2))

    def test_blocks_leave_no_seams(self):
        x = stereo(tone(300, 3, SR))*3
        np.testing.assert_allclose(dsp.softclip(x)[60000:], dsp.softclip(x[50000:])[10000:], atol=1e-6)


class Ready(unittest.TestCase):
    def test_every_effect_keeps_length_type_and_silence(self):
        self.assertEqual(READY.keys(), effects.READY.keys())
        for name, fx in READY.items():
            with self.subTest(name):
                y = fx(stereo(tone(500, 1, SR)))
                self.assertEqual((y.shape, np.isfinite(y).all()), ((SR, 2), True))
                self.assertLess(np.abs(fx(np.zeros((SR, 2), 'float32'))).max(), 1e-4)

    def test_eq_moves_the_named_bands(self):
        fx = eq(low_cut=100, bells=[(1000, -6)])
        self.assertAlmostEqual(20*np.log10(level(fx(stereo(tone(1000, 1, SR))), 1000)/.3), -6, delta=.2)
        self.assertLess(level(fx(stereo(tone(30, 1, SR))), 30), .06)

    def test_limit_holds_the_ceiling_and_leaves_quiet_sound(self):
        quiet = stereo(tone(300, 1, SR))
        self.assertLess(np.abs(limit(ceiling_db=-3)(quiet*5)).max(), 10**(-3/20)+.005)
        np.testing.assert_allclose(limit(ceiling_db=-3)(quiet), quiet, atol=1e-3)

    def test_saturation_keeps_the_level_and_does_not_fold_back(self):
        x = stereo(tone(9000, 1, SR))
        self.assertLess(abs(20*np.log10(level(saturate(4)(x), 9000)/.3)), 3)
        self.assertLess(level(saturate(4)(x), 44100-27000), .001)  # The third harmonic, folded.
        self.assertGreater(level(saturate(4, clean=False)(x), 44100-27000), .02)

    def test_width_folds_to_mono(self):
        x = np.column_stack([tone(300, 1, SR), tone(500, 1, SR)])
        y = width(0)(x)
        np.testing.assert_array_equal(y[:, 0], y[:, 1])
        np.testing.assert_allclose(width(1)(x), x, atol=1e-6)

    def test_a_low_sample_gets_its_true_note(self):
        import soundfile as sf
        import tempfile
        from scope import analyze
        with tempfile.NamedTemporaryFile(suffix='.wav') as f:
            sf.write(f.name, tone(41.2, 2, 48000), 48000)
            meta = analyze(f.name)[0]
            self.assertEqual(meta['steady_note'], 'E1 +0c')
            self.assertAlmostEqual(meta['spectral_peaks_hz'][0], 41.2, delta=.3)
            t = np.arange(48000)/48000
            sf.write(f.name, .5*np.sin(2*np.pi*(45*t+20*(1-np.exp(-6*t)))), 48000)
            self.assertIsNone(analyze(f.name)[0]['steady_note'])

    def test_a_wrong_setting_names_the_right_one(self):
        for call, text in ((lambda: compress(threshold=-20), 'threshold_db=-20'), (lambda: compress(ratio=.5), 'ratio is 1 to 100'),
                           (lambda: eq(bells=[300]), 'hz, db'), (lambda: limit(ceiling=-1), 'ceiling_db=-1'),
                           (lambda: tape(3), 'amount is 0 to 1'), (lambda: saturate(0), 'drive')):
            with self.subTest(text), self.assertRaisesRegex((TypeError, ValueError), text):
                call()


class Songs(ProjectCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(project._open.clear)

    def song(self):
        s = Session(120, key='A minor')
        s.box
        s.add('kick', hit(55))
        s.bar(0).hits('kick', [0, 1, 2, 3])
        return s

    def test_every_effect_survives_reopening(self):
        s = self.song()
        for name, fx in READY.items():
            s['kick'].fx(name, fx)
            s.master.fx(name, fx, bypass=True)
        s.save()
        before = s.render(4)
        project._open.clear()
        again = Session.open()
        self.assertEqual(list(again['kick'].effects), list(READY))
        np.testing.assert_allclose(again.render(4), before, atol=1e-5)

    def test_new_songs_have_the_clipper_and_old_songs_do_not(self):
        s = self.song()
        s['kick'].set(gain_db=12).fx('dirt', saturate(4, clean=False))
        s.save()
        self.assertIn('soft clipper', str(s))
        self.assertLess(np.abs(s.render(4)).max(), 1)
        file = self.root/'song.json'
        doc = json.loads(file.read_text())
        self.assertTrue(doc['master'].pop('clip'))
        file.write_text(json.dumps(doc))
        project._open.clear()
        old = Session.open()
        self.assertFalse(old.master.clip)
        self.assertGreater(np.abs(old.render(4)).max(), 1)
        self.assertNotIn('clean', project.state(old)['parts']['kick']['effects'][0][1]['saturate'])
        old.master.set(clip=True)
        old.save()
        project._open.clear()
        self.assertTrue(Session.open().master.clip)

    def test_reports_say_how_much_is_clipped(self):
        s = self.song()
        self.assertFalse(any('clipper' in n for n in s.export('soft.wav')['notes']))
        s['kick'].set(gain_db=15)
        report = s.export('loud.wav')
        note = next(n for n in report['notes'] if 'soft clipper' in n)
        self.assertRegex(note, r'takes up to \d+\.\d dB .* bar 0 \(from 0\)\. .*gain_db=-\d')
        self.assertFalse(report['over_full_scale'])
        self.assertGreater(report['lufs'], -30)
        self.assertIn('LUFS', s.scope()['summary'])
        self.assertIn('soft clipper', s.scope()['summary'])
        with self.assertRaisesRegex(ValueError, 'True or False'):
            s.master.set(clip=.5)

    def test_custom_code_is_reported_at_once(self):
        s, said = self.song(), io.StringIO()
        with redirect_stderr(said):
            s['kick'].fx('mine', lambda x: x*.5)
            s.master.fx('glue', compress())
        self.assertIn("s['kick'] effect 'mine' is custom code", said.getvalue())
        self.assertNotIn('glue', said.getvalue())


if __name__ == '__main__':
    unittest.main()
