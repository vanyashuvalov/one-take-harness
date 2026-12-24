"""The same checks against the installed Full bank. Core installs skip these."""
import unittest

import numpy as np

import support
from session import Session
import surge


@unittest.skipUnless((surge.location()/'host').is_file(), 'Full bank not installed')
class RealSurge(support.ProjectCase):
    def setUp(self):
        super().setUp()
        self.bass = next(p['id'] for p in surge.find() if p['category'] == 'Bass')
        self.s = Session(120)
        self.s.add('bass', surge.Patch(self.bass))

    def test_full_velocity_and_silent_notes_play(self):
        self.s.bar(0).phrase('bass', [(0, 36, 1, 1.), (1, 48, 1, 0), (2, 43, 1, .5)])
        x = self.s.render(4, master=False)
        self.assertTrue(np.isfinite(x).all())
        self.assertGreater(abs(x).max(), .001)

    def test_bad_input_leaves_a_playing_part_alone(self):
        self.s.bar(0).note('bass', 0, 36, 1)
        before = list(self.s.song.events)
        for key, gain, message in ((128, .8, 'whole MIDI key'), (36.5, .8, 'whole MIDI key')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.s.bar(0).phrase('bass', [(1, 36, 1), (2, key, 1, gain)])
        with self.assertRaisesRegex(ValueError, 'supports poly only'):
            self.s['bass'].set(mode='legato')
        self.assertEqual(self.s.song.events, before)
        self.assertTrue(np.any(self.s.render(4)))


if __name__ == '__main__':
    unittest.main()
