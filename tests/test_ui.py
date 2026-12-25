"""The sequencer answers the listener and nobody else."""
import json
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
import soundfile as sf

from support import ProjectCase, hit
from effects import delay, saturate
import project
from session import Session
import ui


class Sequencer(ProjectCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(project._open.clear)
        s = Session(120, key='A minor')
        s.box
        s.add('kick', hit(55))
        s.add('snare', hit(190))
        for i in range(2):
            s.bar(i).hits('kick', [0, 2]).hits('snare', [1, 3])
        s.save()
        self.server = ui.ThreadingHTTPServer(('127.0.0.1', 0), ui.Handler)
        self.server.player, self.server.seen = ui.Player(self.root), 0
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}/'

    def ask(self, path, data=None, **headers):
        request = Request(self.url+path, None if data is None else json.dumps(data).encode(), headers)
        try:
            with urlopen(request) as reply:
                body = reply.read()
                return reply.status, json.loads(body) if 'json' in reply.headers['Content-Type'] else body
        except HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def act(self, action, **data):
        return self.ask('api/'+action, data, **{'X-One-Take': '1'})

    def track(self, song, name):
        return next(t for t in song['tracks'] if t['name'] == name)

    def stem(self, key):
        code, body = self.ask(f'api/audio?key={key}&chunk=0')
        self.assertEqual(code, 200)
        return np.frombuffer(body, '<f4').reshape(-1, 2)

    def test_tracks_show_where_samples_start(self):
        _, song = self.ask('api/song')
        kick = self.track(song, 'kick')
        self.assertEqual([n[0] for n in kick['notes']], [0, 2, 4, 6])
        self.assertTrue(all(n[1] > 0 and n[2] is None for n in kick['notes']))
        self.assertEqual((song['bpm'], song['bars'], song['beats']), (120, 2, 4))

    def test_level_pan_and_mute_reach_the_song_and_keep_the_recording(self):
        _, song = self.ask('api/song')
        before = self.track(song, 'snare')
        code, song = self.act('mix', part='snare', gain_db=-9, pan=.5, mute=True)
        after, strip = self.track(song, 'snare'), Session.open()['snare']
        self.assertEqual((code, strip.gain_db, strip.pan, strip.mute), (200, -9, .5, True))
        self.assertEqual((after['stem'], after['kept']), (before['stem'], True))
        code, song = self.act('undo', revision=song['revision'])
        self.assertEqual((code, Session.open()['snare'].gain_db), (200, 0))

    def test_live_tracks_add_up_to_the_mix(self):
        s = Session.open()
        s['kick'].set(gain_db=-4, pan=-.3)
        s['snare'].fx('dirt', saturate(2))
        s.master.fx('glue', saturate(3))
        s.master.set(clip=False)  # The page bends the sum itself, see app.js.
        s.save()
        mix = s.render(8, final=True)
        _, song = self.ask('api/song')
        total = self.stem(song['rest']).copy()
        for t in song['tracks']:
            total += self.stem(t['stem'])*10**(t['gain_db']/20)*np.minimum(1, [1-t['pan'], 1+t['pan']])
        np.testing.assert_allclose(total, mix[:len(total)], atol=1e-4)

    def test_tempo_moves_the_notes_and_echoes(self):
        s = Session.open()
        s['snare'].fx('echo', delay(seconds=.5, mix=.3))
        s.save()
        code, song = self.act('tempo', bpm=60)
        s = Session.open()
        self.assertEqual((code, song['bpm'], s.bpm, s['snare'].effects['echo'].recipe[1]['seconds']), (200, 60, 60, 1))
        self.assertEqual([n[0] for n in self.track(song, 'kick')['notes']], [0, 2, 4, 6])
        self.assertEqual(self.act('tempo', bpm=9000)[0], 400)

    def test_a_new_sample_is_tried_before_it_is_saved(self):
        import io
        file = io.BytesIO()
        sf.write(file, hit(400), 44100, format='WAV')
        request = Request(self.url+'api/upload?name=knock.wav', file.getvalue(), {'X-One-Take': '1'})
        with urlopen(request) as reply:
            added = json.loads(reply.read())
        saved = (self.root/'song.json').read_bytes()
        code, trial = self.act('try', part='kick', sound=added['id'])
        self.assertEqual((code, trial['sound'], (self.root/'song.json').read_bytes()), (200, 'knock.wav', saved))
        self.assertGreater(np.abs(self.stem(trial['stem'])).max(), .01)
        code, song = self.act('sound', part='kick', sound=added['id'])
        kick = self.track(song, 'kick')
        self.assertEqual((code, kick['sound'], kick['stem']), (200, 'knock.wav', trial['stem']))
        code, found = self.ask('api/sounds?part=kick')
        self.assertEqual((code, found['sounds'][0]['name'], found['sounds'][0]['note']), (200, 'knock.wav', 'playing now'))
        code, answer = self.ask('api/upload?name=broken.wav', 'not audio', **{'X-One-Take': '1'})
        self.assertEqual((code, 'not a readable audio file' in answer['error']), (400, True))

    def beats(self, song, name='kick'):
        return [n[4] for n in self.track(song, name)['notes']]

    def test_hits_are_added_moved_and_removed(self):
        s = Session.open()
        s.bar(0).remove('kick').hits('kick', [(0, .9), (2.03, .4)])
        s.save()
        code, song = self.act('note', part='kick', to=2.5)
        self.assertEqual((code, self.beats(song)), (200, [0, 2.03, 2.5, 4, 6]))
        self.assertEqual(self.track(song, 'kick')['notes'][2][3], .4)  # The level of its neighbor
        code, song = self.act('note', part='kick', at=2.03, to=3.03)
        self.assertEqual((code, self.beats(song)), (200, [0, 2.5, 3.03, 4, 6]))
        code, song = self.act('note', part='kick', at=2.5, to=4)  # Onto another hit
        self.assertEqual((code, self.beats(song)), (200, [0, 3.03, 4, 6]))
        code, song = self.act('note', part='kick', at=0)
        self.assertEqual((code, self.beats(song)), (200, [3.03, 4, 6]))
        self.assertEqual(sorted(e.beat for e in Session.open().song.events if e.part == 'kick'), [3.03, 4, 6])
        self.assertEqual(self.beats(song, 'snare'), [1, 3, 5, 7])
        self.assertEqual(self.act('note', part='kick', at=0)[0], 409)
        self.assertEqual(self.act('note', part='kick', to=-1)[0], 400)
        code, song = self.act('undo', revision=song['revision'])
        self.assertEqual(self.beats(song), [0, 3.03, 4, 6])

    def test_swung_hits_and_notes_keep_their_written_place(self):
        s = Session.open()
        s.add('lead', lambda hz, seconds, sr: np.sin(np.arange(round(seconds*sr))*hz*2*np.pi/sr))
        s.bar(0).phrase('lead', [(0, 'A3', 1, .5), (0, 'C4', 1, .5)])
        s.bar(1).remove('kick').hits('kick', [.25])
        s.swing(.6, 'kick')
        s.save()
        _, song = self.ask('api/song')
        note = self.track(song, 'kick')['notes'][-1]
        self.assertGreater(note[0], note[4])
        code, song = self.act('note', part='kick', at=4.25, to=4.75)
        self.assertEqual((code, self.beats(song)[-1]), (200, 4.75))
        code, song = self.act('note', part='lead', at=0, key=60, to=2, pitch=64)
        self.assertEqual((code, [(n[4], n[2]) for n in self.track(song, 'lead')['notes']]), (200, [(0, 57), (2, 64)]))
        code, song = self.act('note', part='lead', to=3, pitch=62)
        self.assertEqual(self.track(song, 'lead')['notes'][-1][1:4], [1, 62, .5])

    def test_the_agent_may_change_a_part_again(self):
        self.act('mix', part='kick', gain_db=-3)
        with self.assertRaisesRegex(ValueError, 'kept|by hand'):
            Session.open()['kick'].set(gain_db=0)
        self.act('keep', part='kick', on=False)
        Session.open()['kick'].set(gain_db=0)

    def test_a_stale_page_changes_nothing(self):
        before = (self.root/'song.json').read_bytes()
        code, answer = self.act('undo', revision=99)
        self.assertEqual((code, 'changed' in answer['error']), (409, True))
        self.assertEqual((self.root/'song.json').read_bytes(), before)

    def test_other_websites_and_files_are_refused(self):
        self.assertEqual(self.ask('api/undo', {})[0], 403)
        self.assertEqual(self.ask('api/song', Host='example.com')[0], 403)
        for path in ('../ui.py', '%2e%2e/ui.py', 'song.json'):
            self.assertEqual(self.ask(path)[0], 404)
        self.assertEqual(self.ask('')[0], 200)


if __name__ == '__main__':
    unittest.main()
