"""Changes limited to some bars: sounds, notes, automation and ducking."""
import unittest

import numpy as np
from scipy.signal import welch

import support
from support import SR, hit, tone
from session import Session
import surge


class Drifting(surge.Patch):
    """A stand-in for a live synth. Notes depend on earlier ones and, as in Surge, on the run."""
    total = 0

    def __init__(self, hz=1., seed=None):
        self.hz, self.runs, self.seed = hz, 0, seed

    def tuning(self):
        return dict(cents=0.)

    def identity(self):
        return dict(provider='test')

    def cache_key(self):
        return 'drifting', self.hz

    def _play(self, events, length, bpm, rate, cents=None):
        self.runs += 1
        Drifting.total += 1
        drift = Drifting.total if self.seed is None else self.seed
        out = np.zeros(length, np.float32)
        ons = [e for e in events if e[3]]
        for count, (at, _, key, gain) in enumerate(ons):
            t = np.arange(min(length-at, SR))/SR
            out[at:at+len(t)] += gain*.2*np.sin(2*np.pi*self.hz*440*2**((key-69)/12)*t+count+drift)*np.exp(-4*t)
        return np.column_stack([out, out])


class Case(support.ProjectCase):
    def song(self, source=None, bars=6):
        s = Session(120)
        s.add('kick', hit(55))
        s.add('lead', source or Drifting())
        for i in range(bars):
            s.bar(i).hits('kick', [0, 2]).phrase('lead', [(0, 48, 1), (1.5, 55, 1, .7), (3, 60, 1)])
        return s

    def lane(self, s, part='lead', end=24, start=0):
        return s.render(end, start, solo=part, master=False)


class LiveSynth(Case):
    def test_swapped_bars_leave_the_rest_identical(self):
        s = self.song()
        old = self.lane(s)
        other = Drifting(3)
        s.swap('lead', other, bar=2, bars=2)
        new = self.lane(s)
        a, b = s.song.frames(8), s.song.frames(16)
        np.testing.assert_array_equal(new[:a-SR//100], old[:a-SR//100])
        self.assertFalse(np.array_equal(new[a:b], old[a:b]))
        # After the range the new notes may ring. The old lane under them is exact.
        t = b+SR
        np.testing.assert_array_equal(new[t:], old[t:])
        s.undo_swap('lead', bar=3)
        np.testing.assert_array_equal(self.lane(s), old)

    def test_old_sound_does_not_play_in_the_range(self):
        s = self.song()
        silent = surge_silent()
        s.swap('lead', silent, bar=2, bars=2)
        gap = self.lane(s)[s.song.frames(8)+SR+SR//2:s.song.frames(16)-SR//50]
        self.assertFalse(np.any(gap))

    def test_isolated_note_edits(self):
        plain, s = self.song(), self.song()
        old = self.lane(s)
        s.isolate('lead', bar=2)
        np.testing.assert_array_equal(self.lane(s), old)
        for x in (plain, s):
            with x.edit('lead', bar=2) as p:
                p.events.pop()
        b = s.song.frames(12)
        self.assertFalse(np.array_equal(self.lane(plain)[b:], old[b:]))
        np.testing.assert_array_equal(self.lane(s)[b:], old[b:])
        a = s.song.frames(8)-SR//100
        np.testing.assert_array_equal(self.lane(s)[:a], old[:a])

    def test_touching_ranges_and_open_end(self):
        s = self.song()
        old = self.lane(s)
        s.swap('lead', surge_silent(), bar=2, bars=1)
        s.swap('lead', surge_silent(), bar=3)
        x = self.lane(s)
        a = s.song.frames(8)-SR//100
        np.testing.assert_array_equal(x[:a], old[:a])
        self.assertFalse(np.any(x[s.song.frames(12)-SR//100:]))

    def test_excerpt_matches_full_render_and_lane_is_reused(self):
        source = Drifting()
        s = self.song(source)
        s.swap('lead', Drifting(3), bar=2, bars=2)
        full = self.lane(s)
        runs = source.runs
        f = s.song.frames
        # Endings on, just inside and just before both fades.
        for end in (16, 15.995, 12, 8, 7.995, 7.98):
            with self.subTest(end):
                np.testing.assert_array_equal(self.lane(s, end=end, start=4), full[f(4):f(end)])
        s['lead'].automate('gain_db', [(4, -30)]).automate('lowpass', [(4, 300), (9, 9000)])
        full = self.lane(s)
        np.testing.assert_array_equal(self.lane(s, end=4.005), full[:f(4.005)])
        s['lead'].automation = {}
        self.assertEqual(source.runs, runs)

    def test_project_keeps_the_performance(self):
        def fresh():
            s = self.song()
            s.box  # A new Session in the same project, as after a restart.
            return s
        s = fresh()
        preview = self.lane(s, end=6)
        full = self.lane(s, end=32)
        np.testing.assert_array_equal(preview, full[:len(preview)])
        # Long songs evict the memory cache.
        s._dry.entries.clear()
        s._dry.size = 0
        np.testing.assert_array_equal(self.lane(s, end=32), full)
        np.testing.assert_array_equal(self.lane(fresh(), end=32), full)
        saved, = (self.root/'.takes'/'lanes').glob('*.npy')
        saved.write_bytes(b'damaged')
        self.assertTrue(np.any(self.lane(fresh())))
        self.assertEqual(np.load(saved).shape[1], 2)

    def test_store_drops_the_oldest_lanes(self):
        s = self.song()
        s.box
        s._dry.disk = 1
        self.lane(s)
        s.bar(0).note('lead', 0, 72, 1)
        self.lane(s)
        self.assertEqual(len(list((self.root/'.takes'/'lanes').glob('*.npy'))), 1)

    def test_pickup_moves_with_its_bar(self):
        from pattern import Pattern
        s = self.song(Drifting(seed=1))
        s.place('lead', Pattern.notes([(-.25, 67, .5), (0, 48, 1)], beats=4), bar=2, replace=True)
        old = self.lane(s)
        s.swap('lead', surge_silent(), bar=2)
        a = s.song.frames(7.75)
        np.testing.assert_array_equal(self.lane(s)[:a-SR//100], old[:a-SR//100])
        s2 = self.song(Drifting(seed=1))
        s2.bar(2).remove('lead')
        # Only the ringing of earlier notes remains once the pickup is replaced.
        np.testing.assert_array_equal(self.lane(s)[a:s.song.frames(12)-SR//50], self.lane(s2)[a:s.song.frames(12)-SR//50])


def surge_silent():
    class Silent(Drifting):
        def cache_key(self):
            return 'silent',

        def _play(self, events, length, *_):
            return np.zeros((length, 2), np.float32)
    return Silent()


class Rules(Case):
    def test_clear_errors_change_nothing(self):
        s = self.song()
        s.swap('lead', tone, bar=2, bars=2)
        kept = s['lead'].ranges
        with self.assertRaisesRegex(ValueError, r"already have their own sound.*undo_swap\('lead', bar=2\)"):
            s.swap('lead', tone, bar=3, bars=2)
        with self.assertRaisesRegex(ValueError, 'No attacks'):
            s.swap('lead', tone, bar=20, bars=1)
        with self.assertRaisesRegex(ValueError, 'same source type'):
            s.swap('lead', hit(90), bar=0, bars=1)
        with self.assertRaisesRegex(ValueError, 'no separate sound'):
            s.undo_swap('lead', bar=0)
        self.assertIs(s['lead'].ranges, kept)

    def test_notes_must_suit_the_sound_of_their_bar(self):
        s = self.song(tone)
        s.swap('lead', Drifting(), bar=2, bars=1)
        count = len(s.song.events)
        with self.assertRaisesRegex(ValueError, 'whole MIDI key'):
            s.bar(2).phrase('lead', [(0, 60, 1), (1, 60.5, 1)])
        with self.assertRaisesRegex(ValueError, 'whole MIDI key'):
            with s.edit('lead', bar=2) as p:
                p[0].pitch = 60.5
        self.assertEqual(len(s.song.events), count)
        s.bar(3).note('lead', 0, 60.5, 1)

    def test_repeated_swap_undoes_in_order_and_branches_are_separate(self):
        s = self.song(tone)
        old = self.lane(s)
        first, second = (lambda *a: tone(*a)*.5), (lambda *a: tone(*a)*.25)
        s.swap('lead', first, bar=2, bars=1)
        one = self.lane(s)
        other = s.branch()
        other.swap('lead', second, bar=2, bars=1)
        np.testing.assert_array_equal(self.lane(s), one)
        other.undo_swap('lead', bar=2)
        np.testing.assert_array_equal(self.lane(other), one)
        other.undo_swap('lead', bar=2)
        np.testing.assert_array_equal(self.lane(other), old)

    def test_samples_and_legato(self):
        s = self.song()
        before = self.lane(s, 'kick')
        s.swap('kick', hit(90), bar=2, bars=2)
        x = self.lane(s, 'kick')
        a, b = s.song.frames(8), s.song.frames(16)
        np.testing.assert_array_equal(x[:a], before[:a])
        np.testing.assert_array_equal(x[b:], before[b:])
        self.assertFalse(np.array_equal(x[a:b], before[a:b]))
        s.add('bass', tone, mode='legato', glide_ms=20)
        s['bass'].set(mode='mono')
        self.assertEqual(s['bass'].glide_ms, 0)
        s['bass'].set(mode='legato', glide_ms=20)
        s.bar(1).phrase('bass', [(0, 40, 4), (4, 43, 4)])
        s.swap('bass', lambda *v: tone(*v)*.1, bar=2, bars=1)
        y = self.lane(s, 'bass')
        self.assertAlmostEqual(abs(y[s.song.frames(9):s.song.frames(11)]).max(), .03, places=3)

    def test_views_and_export_name_the_range(self):
        s = self.song(tone)
        s.box
        s.swap('kick', hit(90), bar=2, bars=2)
        s.duck('lead', 'kick')
        s.bar(1).automate('lead', 'lowpass', [(0, 300), (4, 5000)])
        self.assertIn('bars 2..3', s.view())
        self.assertIn('lowpass beat 4-8: 300>5000', s.view())
        self.assertIn('duck kick', s.view())
        self.assertIn('bars 2..3', s.arrangement())
        self.assertEqual(len(s._assigned(s.strips)), 3)
        s.export('take.wav', bars=6)


class Automation(Case):
    def test_only_the_written_span_changes(self):
        s = self.song(tone)
        old = self.lane(s)
        a, b = s.song.frames(8), s.song.frames(16)
        for control, points, back in (('gain_db', [(0, 0), (8, -20)], 0), ('pan', [(0, 0), (8, 1)], 0),
                                      ('lowpass', [(0, 20000), (8, 200)], 20000), ('highpass', [(0, 20), (8, 3000)], 20)):
            with self.subTest(control):
                s.bar(2).automate('lead', control, points)
                s.bar(4).automate('lead', control, [(0, back)])
                x = self.lane(s)
                np.testing.assert_array_equal(x[:a], old[:a])
                self.assertFalse(np.array_equal(x[a:b], old[a:b]))
                np.testing.assert_array_equal(x[b+SR//50:], old[b+SR//50:])
                np.testing.assert_array_equal(self.lane(s, end=14, start=9),
                                              x[s.song.frames(9):s.song.frames(14)])
                s['lead'].automate(control, None)
                np.testing.assert_array_equal(self.lane(s), old)

    def test_levels_hold_and_jump_without_a_click(self):
        s = Session(120)
        s.add('dc', np.ones(SR*8, np.float32))
        s.bar(0).hit('dc', 0)
        s['dc'].automate('gain_db', [(4, 0), (8, -20)]).automate('gain_db', [(12, 6)])
        x = s.render(16, master=False)[:, 0]
        f = s.song.frames
        self.assertAlmostEqual(20*np.log10(x[f(6)]), -10, delta=.01)
        self.assertAlmostEqual(20*np.log10(x[f(12)-1]), -20, delta=.01)
        self.assertAlmostEqual(20*np.log10(x[f(13)]), 6, delta=.01)
        self.assertLess(abs(np.diff(x)).max(), .03)

    def test_filter_matches_its_cutoff(self):
        s = Session(120)
        noise = np.random.default_rng(1).normal(0, .1, SR*8).astype('float32')
        s.add('noise', noise)
        s.bar(0).hit('noise', 0)
        flat = self.lane(s, 'noise', 16)[SR:]
        for kind, stop in (('lowpass', 4000), ('highpass', 250)):
            s['noise'].automate(kind, [(0, 1000)])
            hz, power = welch(self.lane(s, 'noise', 16)[SR:, 0], SR, nperseg=8192)
            _, ref = welch(flat[:, 0], SR, nperseg=8192)
            db = lambda f: 10*np.log10(np.mean((power/ref)[abs(hz-f) < f*.08]))
            self.assertAlmostEqual(db(1000), -3, delta=.6)
            self.assertAlmostEqual(db(stop), -24, delta=1.5)
            s['noise'].automate(kind, None)

    def test_bad_moves_are_rejected(self):
        s = self.song(tone)
        for control, points in (('cutoff', [(0, 1)]), ('lowpass', [(0, 5)]), ('gain_db', []),
                                ('pan', [(0, 0), (0, 1)]), ('gain_db', [(0, float('nan'))])):
            with self.subTest(control), self.assertRaises(ValueError):
                s['lead'].automate(control, points)
        self.assertEqual(s['lead'].automation, {})


class Ducking(Case):
    def test_depth_recovery_and_removal(self):
        s = Session(120)
        s.add('kick', hit(55))
        s.add('pad', np.ones(SR*8, np.float32))
        s.bar(0).hit('pad', 0)
        s.bar(1).hits('kick', [0, 2])
        old = self.lane(s, 'pad', 16)
        s.duck('pad', 'kick', depth_db=12, attack_ms=5, release_ms=100)
        x = self.lane(s, 'pad', 16)
        a = s.song.frames(4)
        np.testing.assert_array_equal(x[:a], old[:a])
        self.assertAlmostEqual(20*np.log10(x[a:a+SR//10].min()), -12, delta=.05)
        np.testing.assert_array_equal(x[a+SR//5:s.song.frames(6)], old[a+SR//5:s.song.frames(6)])
        s['kick'].set(mute=True)
        np.testing.assert_array_equal(self.lane(s, 'pad', 16), x)
        with self.assertRaisesRegex(ValueError, 'still ducks pad'):
            s.remove('kick')
        s.duck('pad', 'kick', depth_db=0)
        np.testing.assert_array_equal(self.lane(s, 'pad', 16), old)
        s.remove('kick')

    def test_comparing_kick_patterns_moves_the_dip(self):
        s = self.song(tone)
        s.duck('lead', 'kick', depth_db=20)
        report = s.compare('kick', patterns=dict(a='x...x...x...x...', b='..x...x...x...x.'), bar=2)
        import soundfile as sf
        x, _ = sf.read(report['file'])
        s.scene({'kick': '..x...x...x...x.'}, bar=2, replace=True)
        want = s.render(12, 8)
        at = round(report['starts_s']['b']*SR)
        np.testing.assert_allclose(x[at:at+len(want)], want, atol=1e-6)


@unittest.skipUnless((surge.location()/'host').is_file(), 'Full bank not installed')
class RealSynth(Case):
    def test_ranges_with_factory_patches(self):
        rows = surge.find()
        for name in ('Leads/Untamed', 'Winds/Flute 1', 'Pads/Safety', 'Bass/Doomsday'):
            category, title = name.split('/')
            preset = next(p['id'] for p in rows if (p['category'], p['name']) == (category, title))
            with self.subTest(name):
                s = self.song(surge.Patch(preset))
                old = self.lane(s)
                s.isolate('lead', bar=2)
                s.bar(2).remove('lead')
                x = self.lane(s)
                a, b = s.song.frames(8), s.song.frames(12)
                np.testing.assert_array_equal(x[:a-SR//100], old[:a-SR//100])
                self.assertFalse(np.array_equal(x[a:b], old[a:b]))
                np.testing.assert_array_equal(x[b:], old[b:])


if __name__ == '__main__':
    unittest.main()
