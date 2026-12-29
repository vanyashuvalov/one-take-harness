"""Offline checks using signals with known timing and frequency ranges."""
from io import BytesIO
import unittest

import numpy as np
from PIL import Image
import soundfile as sf

from support import SR
from reference import strips


def render(samples, rate, start):
    wav, png = BytesIO(), BytesIO()
    # Opposite channel polarities must not make real energy disappear.
    sf.write(wav, np.column_stack([samples, -samples]), rate, format='WAV')
    wav.seek(0)
    text = strips.render(wav, png, start=start)
    axis, *rows = text.split('```text\n')[1].split('\n```')[0].splitlines()
    return axis[6:], [row[6:] for row in rows], np.asarray(Image.open(png).convert('RGB'))


class ReferenceStrips(unittest.TestCase):
    def test_band_changes_and_half_second_gap_share_an_axis(self):
        t = np.arange(8 * SR) / SR
        hz = np.select([t < 2, t < 4], [90, 800], default=6000)
        x = .3 * np.sin(2 * np.pi * hz * t)
        x[(t >= 6) & (t < 6.5)] = 0
        axis, rows, image = render(x, SR, 12.5)
        self.assertEqual(axis.split(), ['12.5', '14.5', '16.5', '18.5', '20.5'])
        self.assertEqual(axis.index('20.5'), len(rows[0]))
        for seconds, active in ((1, 0), (3, 1), (5, 2), (6.25, None), (7, 2)):
            column = int(seconds * len(rows[0]) / 8)
            pixel = int(104 + seconds * 1200 / 8)
            for i, row in enumerate(rows):
                self.assertEqual(row[column] in '▇█', i == active)
                self.assertEqual(image[320 + 30 * i, pixel, 0] > 200, i == active)
            self.assertEqual(image[52:292, pixel, 0].max() > 200, active is not None)

    def test_brief_dropout_between_text_cells_is_visible_at_sixty_seconds(self):
        rate = 16000
        t = np.arange(60 * rate) / rate
        x = .3 * np.sin(2 * np.pi * 800 * t)
        x[(t >= 1.25) & (t < 1.75)] = 0
        axis, rows, _ = render(x, rate, 0)
        self.assertEqual(len(rows[1]), 120)
        self.assertEqual(axis.index('10'), 20)
        self.assertEqual(rows[1][1], '█')
        self.assertTrue(all(c in '▃▄▅' for c in rows[1][2:4]))
        self.assertEqual(rows[1][4], '█')

    def test_fade_and_relative_loss_are_distinct(self):
        # Even when displayed levels have hit their floor, band shares may differ.
        power = np.ones((40, 3))
        power[10:30] *= 1e-4
        bars = np.where(power.T < .01, 0, 1)
        self.assertNotIn('share drop', str(strips._drops(power, bars, 40, 8)))
        power[15:25, 0] *= 1e-6
        lines = strips._drops(power, bars, 40, 8)
        self.assertIn('Low share drop (s) 43.00–45.00', lines)
        self.assertIn('Low quiet (s) 42.00–46.00', lines)

    def test_silence_with_fractional_source_times(self):
        with np.errstate(divide='raise', invalid='raise'):
            axis, rows, image = render(np.zeros(SR // 4), SR, 81000.125)
        self.assertEqual(axis.split()[-1], '81000.375')
        self.assertTrue(all(set(row) == {'·'} for row in rows))
        self.assertLess(image[52:292, 104:1304, 0].max(), 80)

    def test_same_take_differences_on_source_clock_only(self):
        sr = 44100
        t = np.arange(5 * sr) / sr
        bass = .25 * np.sin(2 * np.pi * 80 * t)
        tone = .2 * np.sin(2 * np.pi * 1000 * t)
        first = bass + tone
        second = first.copy()
        second[sr:2 * sr] = tone[sr:2 * sr]
        def wav(x):
            raw = BytesIO()
            sf.write(raw, np.column_stack([x, x]), sr, format='WAV')
            raw.seek(0)
            return raw
        rows = strips.aligned_changes(wav(first), wav(second), start=12)
        self.assertEqual(len(rows), 1)
        self.assertIn('13–14 s', rows[0])
        self.assertIn('· +', rows[0])
        self.assertFalse(strips.aligned_changes(wav(first), wav(first)))
        self.assertFalse(strips.aligned_changes(wav(first), wav(tone)))
        self.assertFalse(strips.aligned_changes(wav(first), wav(tone[1:])))
        # Shared digital silence does not establish a common performance.
        first[:4 * sr] = tone[:4 * sr] = 0
        self.assertFalse(strips.aligned_changes(wav(first), wav(tone)))
