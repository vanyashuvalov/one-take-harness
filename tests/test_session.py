import unittest

import numpy as np
import soundfile as sf

from support import ProjectCase, SR, hit, tone
from pattern import Pattern
from session import Session
from surge import Patch
from versions import Versions


class Hosted(Patch):
    """A Surge player without the synth. Only its input checks are under test."""
    def __init__(self):
        pass

    cache_key = None

    def tuning(self):
        return dict(cents=0.)

    def _play(self, events, length, bpm, rate, cents=None):
        return np.full((length, 2), .1, np.float32)


class GridErrors(ProjectCase):
    def test_a_sample_root_can_be_a_note_name(self):
        from session import voice
        note = np.sin(2*np.pi*55*np.arange(44100)/44100).astype('float32')
        named, number = (voice(note, root)(110, .5, 44100) for root in ('A1', 33))
        self.assertTrue(np.array_equal(named, number))

    def test_midi_numbers_in_a_grid_name_the_note(self):
        s = Session(120, key='A minor')
        s.add('bass', tone)
        with self.assertRaisesRegex(ValueError, 'scale degree 45, not MIDI. Write A2'):
            s.scene({'bass': '45 . . . '*4})
        with self.assertRaisesRegex(ValueError, '3.75 beats does not fill 4 beats'):
            s.scene({'bass': Pattern('1'+' .'*14)})


class EarlyErrors(ProjectCase):
    def setUp(self):
        super().setUp()
        self.s = Session(120, key='C minor')
        self.s.add('lead', Hosted())

    def test_an_unplayable_note_is_rejected_without_a_partial_phrase(self):
        with self.assertRaisesRegex(ValueError, 'lead at beat 5: Surge needs a whole MIDI key'):
            self.s.bar(1).phrase('lead', [(0, 60, 1), (1, 62.5, 1)])
        self.assertEqual(self.s.song.events, [])

    def test_gain_above_one_plays_at_full_velocity_and_says_so_once(self):
        import contextlib, io
        import surge
        surge._LOUD.clear()
        played, player = [], self.s['lead'].source
        plain = player._play
        player._play = lambda events, *a, **k: played.extend(events) or plain(events, *a, **k)
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.s.bar(0).phrase('lead', [(0, 60, 1, 1.2), (1, 62, 1, 1.5), (2, 64, 1, .5)])
            self.s.render(4)
        self.assertEqual([e[3] for e in played if e[3]], [1, 1, .5])
        self.assertEqual(said.getvalue().count('gain above 1'), 1)

    def test_unplayable_keys(self):
        for key in (60.5, 128, -1):
            with self.subTest(key), self.assertRaisesRegex(ValueError, 'whole MIDI key'):
                self.s.bar(0).note('lead', 0, key, 1)

    def test_pattern_and_edit_leave_the_score_alone(self):
        with self.assertRaisesRegex(ValueError, 'whole MIDI key'):
            self.s.place('lead', Pattern.notes([(0, 60, 1), (1, 60.5, 1)], beats=4))
        self.assertEqual(self.s.song.events, [])
        self.s.bar(0).note('lead', 0, 60, 1)
        before = list(self.s.song.events)
        with self.assertRaises(ValueError):
            with self.s.edit('lead') as p:
                p[0].pitch = 60.5
        self.assertEqual(self.s.song.events, before)

    def test_unsupported_voice_mode(self):
        with self.assertRaisesRegex(ValueError, 'supports poly only, not legato'):
            self.s['lead'].set(mode='legato')
        self.assertEqual(self.s['lead'].mode, 'poly')
        self.s.add('bass', tone, mode='legato')
        with self.assertRaisesRegex(ValueError, 'supports poly only'):
            self.s.swap('bass', Hosted())
        self.assertIs(self.s['bass'].source, tone)

    def test_swap_checks_the_written_part(self):
        self.s.add('bass', tone)
        self.s.bar(0).note('bass', 0, 40.5, 1)
        with self.assertRaisesRegex(ValueError, 'bass at beat 0: Surge needs a whole'):
            self.s.swap('bass', Hosted())
        self.assertIs(self.s['bass'].source, tone)

    def test_render_names_a_note_changed_directly(self):
        from dataclasses import replace
        self.s.bar(0).note('lead', 0, 60, 1)
        self.s.song.edit(self.s.song.events, lambda e: replace(e, key=60.5))
        with self.assertRaisesRegex(ValueError, 'lead at beat 0: Surge needs a whole'):
            self.s.render(4)

    def test_valid_notes_and_other_players_are_unaffected(self):
        self.s.bar(0).phrase('lead', [(0, '1+5'.split('+'), 1, 1.), (1, 60, 1, 0)])
        self.s.add('bass', tone)
        self.s.bar(0).note('bass', 0, 40.5, 1, 1.8)
        self.assertTrue(np.any(self.s.render(4)))

    def test_listen_opens_one_sound(self):
        with self.assertRaisesRegex(TypeError, 'opens one sound.*s.audition'):
            self.s.box.listen(['a.wav', 'b.wav'])


class Projects(ProjectCase):
    def song(self):
        s = Session(120)
        s.add('kick', hit(55))
        s.add('snare', hit(190))
        s.add('bass', tone)
        for bar in range(6):
            s.bar(bar).hits('kick', [0, 2]).hits('snare', [1, 3]).note('bass', 0, 40, 3)
        return s

    def stems(self, s):
        out = dict.fromkeys(s.strips)
        s.render(24, master=False, _stems=out)
        return out

    def test_new_snare_in_one_section_changes_nothing_else(self):
        old = self.stems(self.song())
        s = self.song()
        s.layer('snare', 'snare chorus', hit(240), bar=2, bars=2)
        s.bar(2).remove('snare', bars=2)
        new = self.stems(s)
        a, b = s.song.frames(8), s.song.frames(16)
        snare = new['snare']+new['snare chorus']
        np.testing.assert_array_equal(new['kick'], old['kick'])
        np.testing.assert_array_equal(new['bass'], old['bass'])
        np.testing.assert_array_equal(snare[:a], old['snare'][:a])
        np.testing.assert_array_equal(snare[b:], old['snare'][b:])
        self.assertFalse(np.array_equal(snare[a:b], old['snare'][a:b]))

    def test_export_decodes_and_never_overwrites(self):
        s = self.song()
        for name in ('take.wav', 'take.mp3'):
            report = s.export(name, bars=6)
            self.assertAlmostEqual(report['seconds'], 12, delta=.06)
            self.assertFalse(report['over_full_scale'])
        first = (self.root/'take.wav').read_bytes()
        s.export('take.wav', bars=5)
        # An earlier draft moves aside and keeps its bytes.
        self.assertIn(first, [p.read_bytes() for p in (self.root/'.takes/earlier').iterdir()])

    def test_saved_version_reopens(self):
        self.song().export('take.wav', bars=6)
        (self.root/'song.py').write_text('tempo = 120\n')
        history = Versions(self.root)
        first = history.save('first', take='take.wav', files=['song.py'])
        original = (self.root/'take.wav').read_bytes()
        (self.root/'song.py').write_text('tempo = 90\n')
        second = history.save('second', take='take.wav', files=['song.py'], parent=first)
        take = history.restore(first, 'revision')
        self.assertEqual(take.read_bytes(), original)
        self.assertEqual((self.root/'revision/song.py').read_text(), 'tempo = 120\n')
        self.assertEqual(history.diff(first, second)['changed'], ['song.py'])


if __name__ == '__main__':
    unittest.main()
