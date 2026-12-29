"""Local evidence fixtures. No hosted media, instrument banks or web access."""
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import soundfile as sf

from support import ProjectCase, SR, hit
import pipeline_audit
import project
from reference import study
from session import Session


class PipelineAudit(ProjectCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(project._open.clear)

    def receipt(self, folder, source, start, seconds, *, tutorial=False, frames=(), files=()):
        path = Path('.study')/folder/'receipt.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(source=source, start=start, seconds=seconds, requested=60,
                                         tutorial=tutorial, frames=[dict(at=t) for t in frames],
                                         overview=dict(files=files))))
        return path

    def song(self):
        s = Session(120)
        s.box
        s.add('kick', hit(55))
        for bar in range(2):
            s.bar(bar).hits('kick', [0, 2])
        return s

    def test_prepared_recordings_do_not_count_as_listening(self):
        sf.write('pulse.wav', hit(50, SR), SR)
        with patch.object(study.track, 'transcribe'):
            r = study.prepare('pulse.wav', seconds=2, overview=False)
        receipt = json.loads((Path(r['folder'])/'receipt.json').read_bytes())
        self.assertFalse(receipt['tutorial'])
        self.assertTrue(receipt['audio'])
        self.assertEqual(receipt['seconds'], 1)
        self.assertEqual(pipeline_audit._studies(self.root, 0)[0][0]['seconds'], 1)

    def test_export_records_operations_and_distinct_prepared_intervals(self):
        self.receipt('a', 'local:abc', 8, 35, files=['map.png', 'drums.wav', 'bass.wav', 'other.wav', 'vocals.wav'])
        self.receipt('b', 'local:abc', 12, 46)
        self.receipt('c', 'local:abc', 60, 10)
        self.receipt('d', 'youtube:demo', 10, 15, tutorial=True, frames=[12, 20])
        self.receipt('e', 'youtube:demo', 18, 9, tutorial=True, frames=[20, 23])
        self.receipt('f', 'local:def', 0, 4, tutorial=True)  # An inaccessible video is still a lesson.
        s = self.song()
        s.box.event('pack.search')
        s.box.event('discovery.find')
        s.box.event('discovery.pick', 'error')
        sf.write('snare.wav', hit(190), SR)
        with ZipFile('kit.zip', 'w') as z:
            z.write('snare.wav')
        with s.box.pack('kit.zip') as pack:
            pack.pick('snare.wav')
            pack.pick('snare.wav')
        s.compare('kick', patterns=dict(a='x...', b='..x.'))
        s.arrangement()
        report = s.export('out.wav')
        p = report['pipeline']
        self.assertEqual((p['recordings'], p['recording_seconds'], p['maps'], p['stems']), (1, 60, 1, 1))
        self.assertEqual((p['lessons'], p['lesson_seconds'], p['lesson_frames']), (2, 21, 3))
        self.assertEqual((p['find'], p['pick'], p['pack_search'], p['pack_open']), (1, 0, 1, 1))
        self.assertEqual((p['pack_pick'], p['pack_imports']), (2, 1))
        self.assertEqual((p['compare'], p['arrangement'], p['scope']), (1, 1, 1))
        self.assertTrue(p['scope_current'] and p['exported'])
        event, = [e['details'] for e in s.box.events() if e['op'] == 'pipeline.summary']
        self.assertEqual(event['id'], sha256(Path('out.wav').read_bytes()).hexdigest())
        self.assertEqual(event['revision'], report['revision'])
        self.assertEqual(event['sources'][0]['ranges'], [[8, 58], [60, 70]])
        self.assertEqual(event['sources'][-1]['frames'], [12, 20, 23])
        self.assertEqual(p, {key: event[key] for key in p})

    def test_managed_window_ignores_old_receipts_and_broken_data(self):
        s = self.song()
        s.box.event('pack.search')
        s.box.event('pack.pick', id='old')
        old = self.receipt('old', 'local:old', 0, 20)
        os.utime(old, (1, 1))
        s.box.event('managed.begin', token='test')
        self.receipt('bad', 'local:bad', 0, 0).write_text('{')
        self.receipt('new', 'local:new', 15, 2)
        report = s.export('excerpt.wav', bars=1)
        self.assertEqual(report['status'], 'draft')
        p = report['pipeline']
        self.assertEqual((p['window'], p['recording_seconds'], p['skipped_receipts']), ('managed_run', 2, 1))
        self.assertEqual((p['pack_search'], p['pack_imports']), (0, 0))
        self.assertFalse(p['scope_current'])

    def test_audit_failure_preserves_the_take(self):
        s = self.song()
        with patch.object(pipeline_audit, 'record', side_effect=OSError('private details')):
            report = s.export('saved.wav')
        self.assertEqual(report['pipeline'], dict(unavailable='OSError'))
        self.assertEqual(report['status'], 'complete')
        self.assertTrue(Path('saved.wav').is_file())
        self.assertEqual(json.loads(Path('song.json').read_bytes())['take']['file'], 'saved.wav')
