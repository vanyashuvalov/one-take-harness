"""One song across processes, agents and the listener."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

import support
from support import ROOT, hit, tone
from desk import chain, voice
from effects import delay, lowpass, reverb, saturate
from multisample import Bank
from pattern import Pattern
from session import Session
import project
import surge


class Case(support.ProjectCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(project._open.clear)

    def song(self, save=True):
        s = Session(124, key='A minor')
        s.box
        s.add('kick', hit(55))
        s.add('snare', hit(190), gain_db=-3)
        s.add('lead', voice(hit(440, 30000), 69, release=.05))
        s.place('lead', Pattern.notes([(-.25, 67, .5), (0, '1', 1, .8), (2.5, '5', 1)], beats=4).vary(ms=3), repeats=4)
        for i in range(4):
            s.bar(i).hits('kick', [0, 2]).hits('snare', [1, 3], gain=.7)
        if save:
            s.save()
        return s

    def sound(self, s, part='snare'):
        return project.state(s)['parts'][part]['sound']

    def notes(self):
        """Collect what a caller would read on stderr."""
        lines = []
        old = project.say
        project.say = lines.append
        self.addCleanup(setattr, project, 'say', old)
        return lines


class Reopening(Case):
    def test_everything_returns_and_sounds_the_same(self):
        from pedalboard import Compressor
        s = self.song(save=False)
        s.add('keys', Bank(s.box, {60: hit(262, 30000), 72: hit(523, 30000)}))
        s.bar(1).phrase('keys', [(0, 62, 2), (1, 74, 1)])
        s.song.loop('texture', hit(80, 22050), beats=1, at=4, repeats=2)
        s.swap('snare', hit(240), bar=2, bars=1)
        s['lead'].fx('space', reverb(size=.3, mix=.2)).fx('echo', delay(beats=.5, bpm=124, mix=.2), bypass=True)
        s['lead'].fx('squash', chain(Compressor(threshold_db=-20, ratio=3))).fx('warm', saturate(2)).fx(lowpass(6000))
        s.bar(1).automate('lead', 'pan', [(0, -.5), (4, .5)])
        s.duck('lead', 'kick', depth_db=4)
        s['kick'].set(pan=.1)
        s.master.fx('soft', saturate(1.2)).fade_out(.5)
        want = s.render(18, final=True)
        s.save('first')
        other = Session.open()
        np.testing.assert_array_equal(other.render(18, final=True), want)
        self.assertEqual(project.state(other), project.state(s))
        with other.edit('lead', bar=1) as p:
            self.assertEqual(len(p), 3)
        other.undo_swap('snare', bar=2)

    def test_saving_without_changes_adds_nothing(self):
        s = self.song()
        self.assertEqual(s.save()['revision'], 1)
        s['kick'].set(gain_db=-2)
        self.assertEqual(s.save(), dict(revision=2, changed='kick: mix'))
        old = Session.open(revision=1)
        self.assertEqual(old['kick'].gain_db, 0)
        self.assertEqual(old.save()['revision'], 3)
        self.assertEqual(Session.open()['kick'].gain_db, 0)

    def test_custom_code_is_named_and_never_run_silently(self):
        s = self.song(save=False)
        s.add('synth', tone)
        s.bar(0).note('synth', 0, 60, 1)
        s['kick'].fx('odd', lambda x: x*.5)
        s.save()
        said = self.notes()
        other = Session.open()
        self.assertTrue(any('synth' in x for x in said) and any("effect 'odd'" in x for x in said))
        with self.assertRaisesRegex(ValueError, r'custom code.*set\(source=player\)'):
            other.render(4)
        other['synth'].set(source=tone)
        self.assertTrue(np.any(other.render(4)))
        self.assertTrue(any("'odd'" in m['what'] for m in other.status()['missing']))

    def test_missing_song_says_how_to_start(self):
        with self.assertRaisesRegex(FileNotFoundError, r's.save\(\)'):
            Session.open()


class Scripts(Case):
    def run_script(self, code):
        return subprocess.run([sys.executable, '-c', f'import sys; sys.path.insert(0, {str(ROOT/"kit")!r})\n'
                               'from session import Session\n'+code], capture_output=True, text=True, cwd=self.root)

    def test_short_scripts_continue_the_song(self):
        self.song()
        done = self.run_script("s = Session.open()\ns.bar(0).hit('kick', 3.5)")
        self.assertIn('Saved revision 2: kick: notes', done.stderr)
        count = len(Session.open().song.events)
        failed = self.run_script("s = Session.open()\ns.bar(0).hit('kick', 1.5)\ns.bar(0).hit('nothing', 0)")
        self.assertIn('Nothing saved because the script failed', failed.stderr)
        self.assertEqual(len(Session.open().song.events), count)
        looked = self.run_script("s = Session.open()\nprint(s)")
        self.assertIn('revision 2 by agent | kick: notes', looked.stdout)
        self.assertIn('snare.wav (', looked.stdout)
        self.assertIn('mix | snare: -3 dB', looked.stdout)
        self.assertEqual(looked.stderr, '')
        self.assertNotIn('Saved', looked.stderr)
        trial = self.run_script("s = Session.open().branch()\ns.bar(0).hit('kick', 1.5)")
        self.assertNotIn('Saved', trial.stderr)


class Listener(Case):
    def test_choice_survives_a_rerun_of_the_original_script(self):
        self.song()
        ui = Session._open(by='listener')
        ui.swap('snare', hit(300))
        chosen = self.sound(ui)
        ui.save()
        said = self.notes()
        again = self.song(save=False)
        again['snare'].set(gain_db=-9)
        again.export('take.wav', bars=4)
        self.assertEqual(self.sound(again), chosen)
        self.assertTrue(any("snare keeps the listener's sound" in x for x in said))
        reopened = Session.open()
        self.assertEqual((self.sound(reopened), reopened['snare'].gain_db), (chosen, -9))

    def test_agent_gets_a_clear_error_and_can_try_a_branch(self):
        s = self.song()
        s.keep('snare', said='leave it')
        s.save()
        s = Session.open()
        for change in (lambda: s.swap('snare', hit(90)), lambda: s.swap('snare', hit(90), bar=1, bars=1),
                       lambda: s['snare'].set(gain_db=1), lambda: s['snare'].fx('x', lowpass(500)),
                       lambda: s['snare'].automate('pan', [(0, 1)]), lambda: s.duck('snare', 'kick'),
                       lambda: s.bar(0).hit('snare', 0), lambda: s.bar(0).remove('snare'),
                       lambda: s.scene({'snare': 'x...'}), lambda: s.remove('snare'),
                       lambda: s.bar(0).sequence({'snare': Pattern('x...')})):
            with self.assertRaisesRegex(ValueError, r"listener kept its .*s\.release\('snare'"):
                change()
        with self.assertRaisesRegex(ValueError, 'listener kept'):
            with s.edit('snare') as p:
                p[0].gain = .1
        s.bar(0).hit('kick', 1)
        b = s.branch()
        b.swap('snare', hit(90))
        self.assertTrue(np.any(b.render(4)))
        said = self.notes()
        s.song.edit([e for e in s.song.events if e.part == 'snare'], lambda e: None)
        s.render(4)
        self.assertTrue(said and any(e.part == 'snare' for e in s.song.events))
        s.release('snare', 'sound', said='leave it')
        s.swap('snare', hit(90))
        with self.assertRaisesRegex(ValueError, 'kept its notes'):
            s.bar(0).hit('snare', 0)

    def test_the_answer_about_a_plugin_stays_with_the_song(self):
        s = Session(120)
        s.add('kick', hit(60))
        s.bar(0).hits('kick', [0])
        with self.assertRaisesRegex(ValueError, 'Ask the listener'):
            s.allow('Splice')
        s.allow('Splice', said='yes, up to five sounds')
        self.assertIn("plugin | Splice: allowed ('yes, up to five sounds')", str(s))
        s.save()
        s = Session.open()
        s.allow('Suno', False, said='no AI voices').save()
        s['kick'].set(gain_db=-2)
        s.save()
        text = str(Session.open())
        self.assertIn('plugin | Splice: allowed', text)
        self.assertIn('plugin | Suno: not allowed', text)

    def test_a_plugin_sound_remembers_its_service_and_prompt(self):
        s = Session(120)
        path = s.box.add(hit(60), service='ElevenLabs', prompt='dry clap')
        credit = s.box.info(path)['origins'][-1]['credit']
        self.assertEqual((credit['service'], credit['prompt']), ('ElevenLabs', 'dry clap'))

    def test_choosing_a_branch_does_not_replace_kept_parts(self):
        s = self.song()
        s.keep('snare', 'sound', said='leave it')
        kept = self.sound(s)
        b = s.branch()
        b.swap('snare', hit(90))
        b['kick'].set(gain_db=-4)
        b.save()
        now = Session.open()
        self.assertEqual((self.sound(now), now['kick'].gain_db), (kept, -4))

    def test_stale_agent_merges_and_loses_nothing(self):
        self.song()
        said = self.notes()
        agent, ui = Session.open(), Session._open(by='listener')
        agent['lead'].set(gain_db=-5)
        agent['snare'].set(source=hit(100))
        ui.swap('snare', hit(300))
        ui['kick'].set(pan=-.2)
        ui.save()
        agent.save()
        now = Session.open()
        self.assertEqual((self.sound(now), now['kick'].pan, now['lead'].gain_db), (self.sound(ui), -.2, -5))
        text = next(x for x in said if 'Both changed snare: sound' in x)
        side = Session.open(revision=int(text.split('revision=')[1].rstrip(')')))
        # The listener keeps the choice even there, while the file holds the other sound.
        saved = side._store.read(int(text.split('revision=')[1].rstrip(')')))
        self.assertNotEqual(saved['parts']['snare']['sound'], self.sound(now))

    def test_live_agent_hears_the_choice_in_its_next_render(self):
        self.song()
        agent, ui = Session.open(), Session._open(by='listener')
        agent.render(4)
        ui.swap('snare', hit(300))
        ui.save()
        np.testing.assert_array_equal(agent.render(4), ui.render(4))


class Status(Case):
    def test_draft_lists_fixes_until_checks_are_current(self):
        s = self.song()
        report = s.export('a.wav', bars=2)  # An excerpt leaves the check open, the whole song runs it.
        self.assertEqual((report['status'], report['revision']), ('draft', 2))
        self.assertTrue(any('s.scope(' in m['fix'] for m in report['missing']))
        self.assertNotIn('scope', report)
        whole = s.export('whole.wav')
        self.assertEqual(whole['missing'], [])
        self.assertIn('LUFS', whole['scope'])
        s['kick'].set(gain_db=-2)
        for m in s.status()['missing']:  # An agent only has to run what the report says.
            eval(m['fix'], dict(s=s, i=0))
        self.assertEqual(s.status()['status'], 'complete')
        # The same evidence counts in a later process.
        s = Session.open()
        self.assertEqual(s.export('b.wav', bars=4)['status'], 'complete')
        self.assertIn('last take | b.wav', str(s))
        s['kick'].set(gain_db=-1)
        self.assertEqual([m['what'] for m in s.status()['missing']], ['Scope has not checked bars 0..3 of the current song'])

    def test_clipped_file_is_a_draft_and_the_fix_works(self):
        s = self.song()
        s['kick'].set(gain_db=20)
        s.master.set(clip=False)
        report = s.export('loud.wav', bars=1)
        self.assertEqual(report['status'], 'draft')
        fix = next(m['fix'] for m in report['missing'] if 'clips at +' in m['what'])
        eval(fix.split(' or ')[0], dict(s=s))
        self.assertFalse(any('clips' in m['what'] for m in s.export('loud.wav', bars=1)['missing']))

    def test_overview_suggests_keeping_until_something_is_kept(self):
        s = self.song()
        self.assertIn("first call s.keep('kick'", str(s))
        s.keep('snare', said='leave it')
        self.assertNotIn('first call s.keep', str(s))

    def test_branch_take_is_recoverable_without_becoming_the_song(self):
        s = self.song()
        b = s.branch()
        b['kick'].set(gain_db=-20)
        report = b.export('try.wav', bars=4)
        self.assertEqual(Session.open()['kick'].gain_db, 0)
        self.assertEqual(Session.open(revision=report['revision'])['kick'].gain_db, -20)


@unittest.skipUnless((surge.location()/'host').is_file(), 'Full bank not installed')
class RealSynth(Case):
    def test_surge_song_reopens_identically(self):
        rows = surge.find()
        s = self.song(save=False)
        for name in ('Xbox 2', 'Doomsday'):
            s.add(name, surge.Patch(next(p['id'] for p in rows if p['name'] == name), macros={0: .4}))
            s.bar(0).phrase(name, [(0, 45, 3), (4, 48, 3)])
        s.isolate('Doomsday', bar=1)
        s.bar(1).note('Doomsday', 2, 52, 1)
        want = s.render(16)
        s.save()
        surge._calibrate.cache_clear()
        np.testing.assert_array_equal(Session.open().render(16), want)



class Trials(Case):
    """What weaker models ran into."""
    def test_looking_at_an_old_revision_saves_nothing(self):
        s = self.song()
        s.save()
        s['kick'].set(gain_db=-9)
        s.save()
        project._open.clear()
        old = Session.open(revision=1)
        self.assertIn('revision 1, the current song is revision 2', str(old))
        project._finish()
        self.assertEqual(Session.open()._revision, 2)
        old['kick'].set(gain_db=-3)
        project._finish()
        self.assertEqual((Session.open()._revision, Session.open()['kick'].gain_db), (3, -3))

    def test_an_old_sound_returns_alone(self):
        s = self.song()
        s.save()
        first = project.part_state(s, 'kick')['sound']
        s.swap('kick', hit(900))
        s['kick'].set(gain_db=-9)
        s.save()
        s.swap('kick', Session.open(revision=1)['kick'].source)
        s.save()
        now = project.part_state(Session.open(), 'kick')
        self.assertEqual((now['sound'], now['gain_db']), (first, -9))

    def test_an_export_keeps_the_earlier_file_and_leaves_other_takes_alone(self):
        s = self.song()
        first = s.export('take.wav')
        self.assertEqual(first['status'], 'complete')
        data = Path('take.wav').read_bytes()
        s['kick'].set(gain_db=-4)
        s.scope()
        for need in s.status()['missing']:
            eval(need['fix'], {'s': s})
        self.assertEqual(s.export('take.wav')['status'], 'complete')
        kept, = Path('.takes/earlier').iterdir()
        self.assertEqual(kept.read_bytes(), data)
        finished = Path('take.wav').read_bytes()
        s['kick'].set(gain_db=-5)
        s.export('take.wav')
        self.assertIn(finished, [p.read_bytes() for p in Path('.takes/earlier').iterdir()])
        a = s.branch('other')
        a['kick'].set(gain_db=-8)
        with self.assertRaisesRegex(FileExistsError, 'take-2'):
            a.export('take.wav')  # The listener knows this file as the song itself.
        a.export('other.wav')
        with self.assertRaisesRegex(FileExistsError, 'other-2'):
            s.export('other.wav')
        Path('mine.wav').write_bytes(b'not ours')
        with self.assertRaisesRegex(FileExistsError, 'mine-2'):
            s.export('mine.wav')

    def test_fetching_more_recordings_is_not_an_edit(self):
        s = self.song()
        s.save()
        s = Session.open()
        s._grown = {'kick'}
        s['kick'].set(source=hit(70))
        self.assertTrue(s._only_grown())
        s['kick'].set(gain_db=-3)
        self.assertFalse(s._only_grown())

    def test_old_scope_reports_drop_their_stems(self):
        import os
        from session import _tidy
        for i in range(5):
            folder = Path(f'.takes/scope-{i}')
            folder.mkdir(parents=True)
            for name in ('0.wav', 'scope.json'):
                (folder/name).write_bytes(b'x')
            os.utime(folder, (1000+i,)*2)
        _tidy(Path('.takes'))
        self.assertEqual(sorted(p.parent.name for p in Path('.takes').glob('*/*.wav')), ['scope-3', 'scope-4'])
        self.assertEqual(len([*Path('.takes').glob('*/scope.json')]), 5)

    def test_a_runaway_effect_is_named_and_render_covers_the_song(self):
        s = self.song()
        self.assertEqual(len(s.render()), len(s.render(s.bars*4)))
        s['kick'].fx('swirl', lambda x: x*np.inf)
        with self.assertRaisesRegex(ValueError, "kick: The effect 'swirl' blew up.*feedback"):
            s.scope()

    def test_the_mix_has_a_level_and_isolation_is_not_a_new_sound(self):
        s = self.song()
        s.master.set(clip=False)
        before = s.render(8)
        s.save()
        s.master.set(gain_db=-6)
        np.testing.assert_allclose(s.render(8), before*10**(-6/20), atol=1e-6)
        s.save()
        self.assertEqual(Session.open().master.gain_db, -6)
        with self.assertRaisesRegex(ValueError, 'decibels'):
            s.master.gain_db = 90
        old = project.state(s)
        new = json.loads(json.dumps(old))
        new['parts']['kick']['ranges'] = [dict(start=4, end=8, sound=None)]
        self.assertEqual(project.changes(old, new), {'kick': {'isolated bars'}})
        new['parts']['kick']['ranges'][0]['sound'] = old['parts']['snare']['sound']
        self.assertEqual(project.changes(old, new), {'kick': {'sound'}})


if __name__ == '__main__':
    unittest.main()
