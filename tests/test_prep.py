"""Offline unit tests for kit/prep.py, study gate validation, and window clamping."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from support import ProjectCase
import prep
from reference import study
from session import Session, has_valid_study


class PrepTests(ProjectCase):
    def test_check_env_keys(self):
        status = prep.check_env()
        self.assertEqual(set(status), {'python', 'ffmpeg', 'ffprobe', 'surge_xt', 'htdemucs'})
        text = prep.format_env(status)
        self.assertIn('ENV STATUS', text)
        self.assertIn('ffmpeg', text)

    def test_pick_member_for_role_uses_stem_not_folder_name(self):
        names = [
            'Snares/Drift Bell - Clap (hard).wav',
            'Snares/Drift Bell - Snare (hard).wav',
            'Kicks/Drift Bell - 808 Blown (hard).wav',
            'Kicks/Drift Bell - Kick Blown (hard).wav',
            'Hats/Drift Bell - Hat (hard).wav',
            'Hats/Drift Bell - Hat Hiss (hard).wav',
        ]
        self.assertEqual(prep._pick_member_for_role(names, 'snare'), 'Snares/Drift Bell - Snare (hard).wav')
        self.assertEqual(prep._pick_member_for_role(names, 'clap'), 'Snares/Drift Bell - Clap (hard).wav')
        self.assertEqual(prep._pick_member_for_role(names, '808'), 'Kicks/Drift Bell - 808 Blown (hard).wav')
        self.assertEqual(prep._pick_member_for_role(names, 'kick'), 'Kicks/Drift Bell - Kick Blown (hard).wav')
        self.assertEqual(prep._pick_member_for_role(names, 'hat'), 'Hats/Drift Bell - Hat (hard).wav')

    def test_808_root_ignores_the_click(self):
        rate = 44100
        t = np.arange(rate)/rate
        glide = np.sin(2*np.pi*np.cumsum(49+120*np.exp(-t*40))/rate)*np.exp(-t*2)
        sf.write('808.wav', .6*glide+.1*np.sin(2*np.pi*98*t), rate)
        self.assertAlmostEqual(prep._root('808.wav'), 31, delta=.3)

    def test_played_instruments_come_before_synths_that_share_the_word(self):
        ids = [f'pick-{i:012x}' for i in range(4)]
        text = '\n'.join(f'{i} {t}' for i, t in zip(ids, (
            'surge Surge XT local | Bass / Piano Bass ~ dark (felt piano)', 'surge Surge XT local | Keys / Soft Piano ~ dark (felt piano)',
            'bank X | piano (felt piano)', 'acoustic Composer CC0-1.0 | Grand Piano (felt piano)')))
        text += '\nNo name or tag above contains: felt. Search matches words literally.'
        box = type('Box', (), dict(find=lambda self, *a, **k: text))()
        unknown = {}
        rows = prep.instruments_for(box, ['felt piano'], unknown=unknown)['felt piano']
        self.assertEqual([r[0] for r in rows], [ids[2], ids[3], ids[1], ids[0]])
        self.assertEqual(unknown, {'felt piano': 'felt'})

    def test_references_are_chosen_and_replaced_by_the_program(self):
        rows = [dict(id=f'R{i:02d}', about=a) for i, a in enumerate(
            ('release by the artist', 'release by the artist', 'beat in this style', 'other track'), 1)]
        data = dict(brief='rage', recordings=rows, lessons=[dict(id='L01', chapters=0), dict(id='L02', chapters=3)])
        study_dir = Path('.study')
        study_dir.mkdir(exist_ok=True)
        (study_dir/'pool.json').write_text(json.dumps(data))
        box = type('R', (), dict(box=type('B', (), dict(root=Path.cwd()))()))()
        args = dict(brief='rage', artist='X', limit=10, lesson_query=None, target_recordings=2, target_lessons=1, seconds=60, start=0)
        with patch.object(prep.refs, 'pool', return_value=data), patch.object(prep.refs, 'choose', return_value=({}, {})) as choose:
            prep._automatic(box, type('A', (), dict(args, replace='')))
            self.assertEqual((choose.call_args[1]['recordings'], choose.call_args[1]['lessons']), (['R01', 'R03'], ['L02']))
            (study_dir/'reference_ready.json').write_text(json.dumps(dict(selected_ids=['R01', 'R03', 'L02'])))
            prep._automatic(box, type('A', (), dict(args, replace='2')))
            self.assertEqual((choose.call_args[1]['recordings'], choose.call_args[1]['lessons']), (['R01', 'R02'], ['L02']))
            self.assertNotIn('R03', (study_dir/'pool.json').read_text())
            with self.assertRaisesRegex(ValueError, 'from 1 to 2'):
                prep._automatic(box, type('A', (), dict(args, replace='3')))

    def test_starter_runs_as_printed(self):
        from support import hit
        for name in ('808', 'kick', 'hat'):
            sf.write(f'{name}.wav', hit(60), 44100)
        picked = {n: dict(path=str(self.root/f'{n}.wav')) for n in ('808', 'kick', 'hat')}
        script = prep.starter(self.root, picked, {})
        code = '\n'.join(script[2:]).replace('BPM', '140', 1).replace('KEY', 'A').replace('print(s.export', '#')
        exec(compile(code, 'song', 'exec'), {})
        self.assertIn("s['hat'].set(gain_db=-10)", code)

    def test_gate_ignores_skip_env_and_rejects_forged_manifest(self):
        import shutil
        shutil.rmtree(self.root / '.study', ignore_errors=True)
        with patch.dict(os.environ, {'ONETAKE_SKIP_REF_GATE': '1'}):
            with self.assertRaisesRegex(RuntimeError, 'prep.py suggest'):
                Session(148, key='F minor')

        # Forged manifest using drum one-shots and custom selection_mode
        study_dir = self.root / '.study' / 'forged'
        study_dir.mkdir(parents=True)
        report = study_dir / 'RESEARCH.md'
        report.write_text('# Forged\n')
        ready = self.root / '.study' / 'reference_ready.json'
        ready.write_text(json.dumps({
            'report': str(report.relative_to(self.root)),
            'selection_mode': 'local drum study',
            'selected_ids': ['.soundbox/audio/kick.wav'],
            'recordings_analyzed': 1,
            'lessons_analyzed': 0,
        }))
        self.assertFalse(has_valid_study(self.root))
        with self.assertRaises(RuntimeError):
            Session(148, key='F minor')

        # Valid manifest with .soundbox/audio path is still rejected
        ready.write_text(json.dumps({
            'report': str(report.relative_to(self.root)),
            'selection_mode': 'agent',
            'selected_ids': ['.soundbox/audio/kick.wav'],
            'recordings_analyzed': 1,
            'lessons_analyzed': 0,
        }))
        self.assertFalse(has_valid_study(self.root))

        # Properly prepared manifest passes both gate and Project.status()
        ready.write_text(json.dumps({
            'report': str(report.relative_to(self.root)),
            'selection_mode': 'agent',
            'selected_ids': ['R01', 'L01'],
            'recordings_analyzed': 1,
            'lessons_analyzed': 1,
        }))
        self.assertTrue(has_valid_study(self.root))
        s = Session(148, key='F minor')
        self.assertFalse([m for m in s.status()['missing'] if 'Reference study' in m['what']])

    def test_status_returns_draft_without_valid_study(self):
        import shutil
        shutil.rmtree(self.root / '.study', ignore_errors=True)
        s = Session(148, key='F minor', _opening=True)
        st = s.status()
        self.assertEqual(st['status'], 'draft')
        self.assertTrue(any('Reference study is missing' in m['what'] for m in st['missing']))

    def test_study_clamps_windows_above_max(self):
        wav = self.root / 'tone.wav'
        sr = 44100
        t = np.linspace(0, 2, sr * 2, endpoint=False, dtype=np.float32)
        sf.write(wav, np.stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), sr)
        res = study.prepare(str(wav), start=0, seconds=study.MAX_WINDOW_SECONDS + 60,
                            root=self.root / '.study-clamp', overview=False, analysis_only=True)
        self.assertEqual(res['requested'], study.MAX_WINDOW_SECONDS + 60)
        self.assertAlmostEqual(res['seconds'], 2.0, delta=0.05)


class HeldSounds(unittest.TestCase):
    def test_a_sub_gets_an_audible_double(self):
        found = {'sub bass': [('pick-000000000001', 'surge Surge XT local | Bass / Sub 1')]}
        text = '\n'.join(prep.starter(Path('.'), {}, found, top='pick-000000000002'))
        self.assertIn("s.layer('sub_bass', 'bass_top', s.box.pick('pick-000000000002'))", text)
        self.assertLess(text.index('s.copy('), text.index('s.layer('))
        compile(text[text.index('from session'):], 'song.py', 'exec')

    def test_held_notes_do_not_start_with_a_short_bank(self):
        rows = ['bank X | string ensemble 1', 'sfz VSCO CC0 | Cello Ensemble Pizzicato', 'surge Surge XT local | Pads / Comb Strings ~ sustained']
        order = sorted(rows, key=lambda r: prep._fits('string ensemble', None, r))
        self.assertTrue(order[0].startswith('surge'))
        self.assertEqual(prep._fits('piano', None, 'bank X | piano')[-1], False)


if __name__ == '__main__':
    unittest.main()
