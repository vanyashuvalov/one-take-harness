"""Wrong calls explain themselves, bars move as one piece and variants stay beside the song."""
import subprocess
import sys
import unittest

import numpy as np

from support import ProjectCase, ROOT, hit
from effects import delay, lowpass
from session import Pattern, Session, chord, voice
import project


class Case(ProjectCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(project._open.clear)

    def song(self, bars=4, save=True):
        s = Session(120, key='A minor', box=None)
        s.box
        s.add('kick', hit(55))
        s.add('snare', hit(190))
        s.add('lead', voice(hit(440, 30000), 69, release=.05))
        for i in range(bars):
            s.bar(i).hits('kick', [0, 2]).hits('snare', [1, 3]).phrase('lead', [(0, 57+i, 1), (1.5, 60, .5)])
        if save:
            s.save()
        return s

    def run_script(self, code):
        return subprocess.run([sys.executable, '-c', f'import sys; sys.path.insert(0, {str(ROOT/"kit")!r})\n'
                               'from session import Session\n'+code], capture_output=True, text=True, cwd=self.root)

    def count(self, s, part, bar):
        return len([e for e in s.song.events if e.part == part and bar*4 <= e.beat < bar*4+4])


class Hints(Case):
    def test_wrong_calls_name_the_right_one_and_change_nothing(self):
        s = self.song()
        before = len(s.song.events)
        b = s.bar(0)
        p = Pattern('x...')
        for call, text in [
                (lambda: setattr(s, 'tempo', 90), 's.bpm'), (lambda: s.parts, 's.strips'), (lambda: s.solo('kick'), 's.listen'),
                (lambda: setattr(s, 'swing', .6), 'is a command'), (lambda: s.lissten(), r'mean s\.listen'),
                (lambda: setattr(s['kick'], 'volume_db', -3), 'gain_db'), (lambda: setattr(s['kick'], 'gain_db', 99), '-120 to 24'),
                (lambda: s['kick'].set(volume=-3), 'gain_db=-3'), (lambda: s['kik'], "mean 'kick'.*Parts: kick, snare, lead"),
                (lambda: s['kick'].fx('reverb', mix=.2), r'reverb\(mix=0.2, size=.4\)'), (lambda: s['kick'].fx('nothing'), 'no effect'),
                (lambda: s.master.fx('reverb'), r's\.master\.fx'), (lambda: b.automate('kick', 'volume', [(0, 0)]), "mean 'gain_db'"),
                (lambda: b.note('lead', 3, 'Am7', 1), r"chord\('Am7'\)"), (lambda: b.note('lead', 3, 'A', 1), 'octave'),
                (lambda: b.note('lead', 3, 'A3', 1, gain=100), '0.79'), (lambda: b.note('lead', 3, 'A3', 1, gain=-6), 'gain_db=-6'),
                (lambda: b.phrase('lead', [dict(beat=3, pitch='A3', duration=1)]), r"\(3, 'A3', 1\)"),
                (lambda: b.hits('kick', [1, 3], gain=[1, .5]), r'\(1, 1\), \(3, 0.5\)'), (lambda: b.hits('kick', [1, 0]), 'already plays'),
                (lambda: b.place('kick', Pattern('x...')), 'already plays'), (lambda: b.clear('kick'), r'b\.remove'),
                (lambda: b.note('lead', 3, 'A3', length=1), 'mean duration=1'), (lambda: b.note('lead', 3, 'A3'), 'still needs duration'),
                (lambda: setattr(p[0], 'velocity', .5), r'p\[i\]\.gain'), (lambda: s.swap('kick', '909 kick'), r"box\.find\('909 kick'\)"),
                (lambda: s.swing(58), '0.58'), (lambda: setattr(s, 'key', 'D minor'), 's.transpose'), (lambda: s.box.search('x'), r'box\.find'),
                (lambda: s.keep('kick', 'rhythm', said='x'), "Use 'sound'"), (lambda: Session.open(by='listener'), 'no by=')]:
            with self.assertRaisesRegex(Exception, text):
                call()
        self.assertEqual((len(s.song.events), s.bpm, s['kick'].gain_db), (before, 120, 0))

    def test_errors_inside_a_correct_call_stay_untouched(self):
        s = self.song()
        s['kick'].fx('broken', lambda audio: audio.nothing())
        with self.assertRaisesRegex(AttributeError, "ndarray.*nothing"):
            s.render(4)

    def test_direct_settings_equal_the_command(self):
        s = self.song()
        s['kick'].gain_db, s['snare'].mute = -6, True
        s.save()
        s = Session.open()
        self.assertEqual((s['kick'].gain_db, s['snare'].mute), (-6, True))

    def test_accents_and_chords(self):
        s = self.song(save=False)
        s.bar(5).hits('kick', [(0, 1), (1, .5)])
        self.assertEqual([e.gain for e in s.song.events if e.beat >= 20], [1, .5])
        self.assertEqual(chord('Am7'), [57, 60, 64, 67])
        self.assertEqual(chord('C/E', 4), [52, 60, 64, 67])
        self.assertEqual(chord('F#m', inversion=1), [57, 61, 66])


class Bars(Case):
    def test_repeated_bars_sound_the_same(self):
        s = self.song(bars=2)
        s.bar(0).automate('lead', 'gain_db', [(0, -12), (4, 0)])
        s.bar(1).automate('lead', 'lowpass', [(1, 4000), (3, 800)])
        s.swap('snare', hit(300), bar=1, bars=1)
        s['lead'].fx('tone', lowpass(3000))
        one = s.render(8, solo=('kick', 'snare'))
        s.copy(0, bars=2, repeats=3)
        self.assertEqual(s.bars, 8)
        x = s.render(32, solo=('kick', 'snare'))
        for i in range(4):
            at = s.song.frames(8*i)
            np.testing.assert_allclose(x[at:at+s.song.frames(7.9)], one[:s.song.frames(7.9)], atol=1e-6)
        for i in (1, 2, 3):
            for control in ('gain_db', 'lowpass'):
                from automation import CONTROLS, curve
                line = curve(s['lead'].automation[control], s.song, s.song.frames(32), CONTROLS[control][2])
                n, at = s.song.frames(7.9), s.song.frames(8*i)
                skip = 300  # The seam itself takes 5 ms.
                np.testing.assert_allclose(line[at+skip:at+n], line[skip:n], atol=.02, rtol=1e-3)

    def test_copy_never_overwrites_silently(self):
        s = self.song()
        with self.assertRaisesRegex(ValueError, r"already have notes.*replace=True.*s\.insert"):
            s.copy(0, to=2)
        with self.assertRaisesRegex(ValueError, 'overlap'):
            s.copy(0, bars=3, to=1)
        s.copy(0, to=2, parts='kick', replace=True)
        self.assertEqual(self.count(s, 'kick', 2), 2)

    def test_insert_and_cut_are_inverse(self):
        s = self.song()
        s.bar(1).automate('lead', 'gain_db', [(0, -9), (8, 0)])
        s.swap('snare', hit(300), bar=2, bars=1)
        want = s.render(16)
        s.insert(2, bars=2)
        self.assertEqual((s.bars, self.count(s, 'kick', 2), self.count(s, 'kick', 4)), (6, 0, 2))
        self.assertEqual((s['snare'].ranges[0].start, s['snare'].ranges[0].end), (16, 20))
        s.cut(2, bars=2)
        np.testing.assert_allclose(s.render(16), want, atol=1e-4)

    def test_tempo_transpose_and_swing_are_reversible_settings(self):
        s = self.song()
        want = s.render(16)
        s.transpose(2)
        self.assertEqual((s.key, min(e.key for e in s.song.events if e.part == 'lead')), ('B minor', 59))
        s.transpose(-2)
        s.swing(.6)
        lead = [e.beat for e in s.score().events if e.part == 'lead'][:2]
        self.assertEqual(lead, [0, 1.6])
        s.save()
        s = Session.open()
        self.assertIn('swing 0.6', str(s))
        s.swing(.5)
        np.testing.assert_array_equal(s.render(16), want)
        s.bpm = 90
        s.save()
        self.assertEqual((Session.open().bpm, len(s.render(16)) > len(want)), (90, True))

    def test_kept_notes_travel_with_their_bars(self):
        s = self.song()
        s.keep('kick', said='love it')
        s.save()
        s = Session.open()
        s.copy(0, bars=4)
        s.save()
        s = Session.open()
        self.assertEqual((s.bars, self.count(s, 'kick', 6)), (8, 2))
        with self.assertRaisesRegex(ValueError, 'kept its notes'):
            s.cut(0)


class Honest(Case):
    def inspect(self, s):
        for part in project.state(s)['parts'].values():
            s.box.listen(part['sound']['sound'])

    def test_complete_needs_every_bar(self):
        s = self.song(bars=4)
        self.inspect(s)
        s.scope(bar=0, bars=2)
        self.assertEqual(s.status()['missing'], [dict(what='Scope has not checked bars 2..3', fix='s.scope(bar=2, bars=2)')])
        s.scope(bar=2, bars=2)
        self.assertEqual(s.status()['status'], 'complete')
        report = s.export('half.wav', bars=2)
        self.assertEqual((report['status'], report['missing'][0]['what']), ('draft', 'The file holds 2 of 4 bars'))
        self.assertEqual(s.export('all.wav')['status'], 'complete')
        s.bar(3).hit('kick', 1)
        s.scope(bar=0, bars=1)
        self.assertEqual(s.status()['status'], 'draft')
        s.scope()
        self.assertEqual(s.status()['status'], 'complete')

    def test_a_failed_script_saves_nothing_at_all(self):
        self.song()
        before = (self.root/'song.json').read_bytes()
        for line in ("s.keep('kick', said='love it')", "a = s.branch('A'); a['kick'].set(gain_db=-3)", "s.undo", "s.swing(.6)"):
            done = self.run_script(f"s = Session.open()\n{line}\nraise SystemError('x')")
            self.assertEqual((self.root/'song.json').read_bytes(), before, line)
        done = self.run_script("s = Session.open()\ns.keep('kick', said='love it')")
        self.assertIn("kick: keep sound, notes, mix ('love it')", done.stderr)
        s = Session.open()
        self.assertIn("kept by the listener | kick: sound, notes, mix ('love it')", str(s))
        self.run_script("s = Session.open()\ns.release('kick', 'sound', said='change the kick')\ns.box\nraise SystemError('x')")
        with self.assertRaisesRegex(ValueError, 'kept its sound'):
            Session.open().swap('kick', hit(70))

    def test_choices_need_the_listeners_words(self):
        s = self.song()
        with self.assertRaisesRegex(ValueError, 'Quote the listener'):
            s.keep('kick')
        s.keep('kick', said='love it')
        with self.assertRaisesRegex(ValueError, r's\.branch'):
            s.release('kick')
        s.release('kick', said='try another kick')
        s.swap('kick', hit(70))


class Variants(Case):
    def test_variants_are_stored_with_the_song_and_swapped_by_name(self):
        self.song()
        done = self.run_script("s = Session.open()\na = s.branch('quiet')\na['lead'].set(gain_db=-12)\n"
                               "b = s.branch('wide')\nb['lead'].set(pan=.5)\nb.bar(0).hit('kick', 3)")
        self.assertEqual(done.returncode, 0, done.stderr)
        s = Session.open()
        self.assertEqual((s['lead'].gain_db, s['lead'].pan), (0, 0))
        self.assertIn("variant | 'quiet': lead: mix | s.choose('quiet') makes it the song", str(s))
        s['snare'].set(gain_db=-2)
        s.choose('quiet')
        s.save()
        s = Session.open()
        self.assertEqual((s['lead'].gain_db, s['snare'].gain_db), (-12, -2))
        self.assertIn("'quiet': lead: mix | chosen", str(s))
        s.choose('wide').save()
        s = Session.open()
        self.assertEqual((s['lead'].gain_db, s['lead'].pan, s['snare'].gain_db, self.count(s, 'kick', 0)), (0, .5, -2, 3))
        with self.assertRaisesRegex(ValueError, "mean 'quiet'"):
            s.choose('quite')

    def test_choose_in_the_same_script_and_take_name(self):
        s = self.song()
        a = s.branch('low')
        a['lead'].set(gain_db=-12)
        a.export('a.wav')
        self.assertIn('| a.wav', str(s))
        s.choose('low').save()
        self.assertEqual(Session.open()['lead'].gain_db, -12)

    def test_undo_walks_back_and_can_name_a_part(self):
        s = self.song()
        s['kick'].set(gain_db=-1)
        s.save()
        s['snare'].set(gain_db=-2)
        s.bpm = 100
        s.save()
        s['kick'].set(gain_db=-3)
        s.save()
        s = Session.open()
        s.undo('kick').save()
        self.assertEqual((s['kick'].gain_db, s['snare'].gain_db, s.bpm), (-1, -2, 100))
        s.undo('kick').save()
        self.assertEqual(s['kick'].gain_db, 0)
        with self.assertRaisesRegex(ValueError, 'No earlier version of kick'):
            s.undo('kick')
        s = Session.open()
        s.undo().save()
        self.assertEqual(s['kick'].gain_db, -1)
        s['lead'].set(gain_db=-9)
        s.undo()  # Unsaved edits go first.
        self.assertEqual((s['lead'].gain_db, s['kick'].gain_db), (0, -1))

    def test_undo_respects_kept_parts(self):
        s = self.song()
        s['kick'].set(gain_db=-1)
        s.save()
        s.keep('kick', said='love it')
        s.save()
        s['snare'].set(gain_db=-2)
        s.save()
        s.undo().save()
        self.assertEqual((s['snare'].gain_db, s['kick'].gain_db), (0, -1))
        with self.assertRaisesRegex(ValueError, 'kept its mix'):
            s.undo('kick')

    def test_delay_warns_after_a_tempo_change(self):
        s = self.song()
        s['lead'].fx('echo', delay(beats=.5, bpm=s.bpm, mix=.2))
        import contextlib, io
        text = io.StringIO()
        with contextlib.redirect_stderr(text):
            s.bpm = 90
        self.assertIn('lead: echo', text.getvalue())


class Hits(Case):
    def test_shorten_ends_a_hit_and_the_tail_comes_back(self):
        import soundfile as sf
        s = self.song()
        long = np.zeros((44100, 2), np.float32)
        long[2000:] = .5
        s.add('ring', long, align=True)
        s.bar(0).hits('ring', [0])
        before = s.render(4, solo='ring')
        s.shorten('ring', 300)
        after = s.render(4, solo='ring')
        self.assertGreater(abs(after[:4000]).max(), .4)
        np.testing.assert_allclose(after[:6000], before[:6000], atol=1e-4)
        self.assertEqual(abs(after[round(.301*44100):]).max(), 0)
        s.undo_swap('ring')
        np.testing.assert_array_equal(s.render(4, solo='ring'), before)
        with self.assertRaisesRegex(ValueError, 'already ends'):
            s.shorten('ring', 5000)
        with self.assertRaisesRegex(ValueError, 'shorten the notes'):
            s.shorten('lead', 300)

    def test_one_unsuitable_sound_leaves_the_others_in_an_audition(self):
        from support import tone
        s = self.song()
        def poly(*a):
            return tone(*a)
        poly.modes = ('poly',)
        s.add('low', lambda *a: tone(*a), mode='mono')
        s.bar(0).phrase('low', [(0, 48, 1), (1, 50, 1)])
        trial = s.audition('low', within={'synth': poly, 'good': lambda *a: .5*tone(*a)}, bar=0)
        self.assertEqual(list(trial['starts_s']), ['current', 'good'])
        self.assertIn('poly only', trial['errors']['synth'])
        with self.assertRaisesRegex(ValueError, 'None of the alternatives'):
            s.audition('low', within={'synth': poly}, bar=0)

    def test_scope_names_a_lost_bass_and_a_silent_filter_move(self):
        s = Session(120)
        def sine(hz, seconds, sr):
            x = .5*np.sin(2*np.pi*hz*np.arange(round(seconds*sr))/sr)
            return np.column_stack([x, x]).astype('float32')
        s.add('sub', sine)
        s.bar(0).phrase('sub', [(0, 'E1', 4), (4, 'E1', 4)])
        s.bar(1).automate('sub', 'lowpass', [(0, 20000), (3, 2000)])
        text = s.scope()['summary']
        self.assertIn('small speakers lose this part', text)
        self.assertIn('lowpass move is hardly audible', text)
        s['sub'].automate('lowpass', None)
        s.bar(1).automate('sub', 'lowpass', [(0, 20000), (1, 20)])
        self.assertNotIn('hardly audible', s.scope()['summary'])

    def test_scope_names_a_bass_that_is_too_quiet(self):
        s = Session(120)
        s.add('sub', lambda hz, seconds, sr: (.3*np.sin(2*np.pi*hz*np.arange(round(seconds*sr))/sr)).astype('float32')).set(gain_db=-24)
        s.add('lead', lambda hz, seconds, sr: (.3*np.sin(2*np.pi*hz*np.arange(round(seconds*sr))/sr)).astype('float32'))
        s.bar(0).phrase('sub', [(0, 'E1', 4)]).phrase('lead', [(0, 'A4', 4)])
        text = s.scope()['summary']
        self.assertIn('quieter than lead', text)
        self.assertIn('sub', s.scope(['sub', 'lead'])['summary'])
        with self.assertRaisesRegex(ValueError, 'phrase writes its rows once'):
            s.bar(1).phrase('sub', [(0, 'E1', 4)], bars=2)

    def test_a_card_printed_on_arrival_counts_as_shown(self):
        import contextlib, io
        s = self.song()
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            s.add('new', hit(420))
        self.assertRegex(said.getvalue(), r'tail \d+ ms')
        s.bar(0).hits('new', [0])
        self.assertFalse([m for m in s.status()['missing'] if m['what'].startswith('new')])


class Guide(Case):
    def test_links_between_the_guides_lead_somewhere(self):
        import re
        def anchors(path):
            heads = re.findall(r'^#+ (.+)$', path.read_text(), re.M)
            return {re.sub(r'[^\w\- ]', '', h.strip().lower()).replace(' ', '-') for h in heads}
        for page in [*ROOT.glob('*.md'), *(ROOT/'kit').rglob('*.md')]:
            for link in re.findall(r'\]\(([^)\s]+)\)', page.read_text()):
                if '://' in link or link.startswith('mailto:'):
                    continue
                name, _, anchor = link.partition('#')
                target = (page.parent/name).resolve() if name else page
                self.assertTrue(target.exists(), f'{page.name}: {link}')
                if anchor and target.suffix == '.md':
                    self.assertIn(anchor, anchors(target), f'{page.name}: {link}')

    def test_the_short_guide_is_one_text_and_its_calls_work(self):
        guide = (ROOT/'AGENTS.md').read_text()
        self.assertIn('kit/prep.py env', guide)
        self.assertIn('kit/prep.py scan', guide)
        self.assertIn('kit/prep.py study', guide)
        self.assertIn('kit/prep.py palette', guide)
        from effects import reverb
        s = self.song()
        s.bar(4).phrase('lead', [(0, 'A3', 1), (1, 57, 1), (2, '5', 1), (3, chord('Am7'), 1, .8)])
        s.bar(4).hits('kick', [0, 2, (3.5, .6)])
        s.bar(5).place('lead', Pattern.notes([(0, 'A3', 1)], beats=4), repeats=2)
        s.bar(5).scene({'kick': Pattern('x...x...x...x...')}, bars=2)
        with s.edit('kick', bar=5, bars=2) as p:
            p[0].gain, p[1].ms = .5, 8
        s.copy(0, bars=2, to=8, repeats=2, parts=None)
        s.insert(4, bars=1)
        s.cut(4, bars=1)
        s.bpm = 92
        s.swing(.58, 'lead', 'kick')
        s.transpose(2, 'lead')
        s['kick'].set(gain_db=-3, pan=.2, mute=False)
        s['lead'].fx('space', reverb(size=.4, mix=.2))
        s.bar(0).automate('lead', 'gain_db', [(0, -6), (4, 0)])
        s.duck('lead', 'kick', depth_db=6)
        s.swap('snare', hit(300), bar=1, bars=1)
        s.layer('snare', 'snare 2', hit(700))
        for file in (s.listen(bar=0, bars=2), s.listen('lead'), s.listen('snare', sound=hit(150)),
                     s.audition('snare', within={'low': hit(150)}, bar=0)):
            self.assertIn('file', file)
        self.assertIn('summary', s.scope(bar=0, bars=2))
        self.assertEqual(s.export('take.wav', tail_beats=4)['starts_after_end'], 0)


if __name__ == '__main__':
    unittest.main()
