"""The local player answers the listener and nobody else."""
import json
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from support import ProjectCase, hit
import project
from session import Session
import ui


class Player(ProjectCase):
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
        a = s.branch('quiet')
        a['snare'].gain_db = -9
        a.export('a.wav')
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

    def test_choose_keep_and_undo_reach_the_song(self):
        code, song = self.ask('api/song')
        self.assertEqual(code, 200, song)
        self.assertEqual([(v['label'], v['used']) for v in song['versions']], [('Original', True), ('quiet', False)])
        code, song = self.act('choose', name='quiet', revision=song['revision'])
        self.assertEqual((code, Session.open()['snare'].gain_db), (200, -9))
        self.assertEqual([(v['label'], v['used']) for v in song['versions']], [('Original', False), ('quiet', True)])
        self.assertEqual(Session.open()._keeps, {})  # Choosing is not a request to freeze the part.
        code, song = self.act('keep', part='kick', on=True, revision=song['revision'])
        with self.assertRaisesRegex(ValueError, 'kept its sound'):
            Session.open().swap('kick', hit(70))
        code, song = self.act('keep', part='kick', on=False, revision=song['revision'])
        code, song = self.act('choose', name=None, revision=song['revision'])
        self.assertEqual((code, Session.open()['snare'].gain_db), (200, 0))
        code, song = self.act('undo', revision=song['revision'])
        self.assertEqual((code, Session.open()['snare'].gain_db), (200, -9))

    def test_a_stale_page_changes_nothing(self):
        before = (self.root/'song.json').read_bytes()
        code, answer = self.act('undo', revision=99)
        self.assertEqual((code, 'has changed' in answer['error']), (409, True))
        self.assertEqual((self.root/'song.json').read_bytes(), before)

    def test_audio_and_shape_of_every_version_and_part(self):
        _, song = self.ask('api/song')
        now, quiet = (v['revision'] for v in song['versions'])
        got = [self.ask('api/audio?revision='+x) for x in (f'{now}', f'{quiet}', f'{now}&part=kick', f'{quiet}&part=snare')]
        self.assertTrue(all(code == 200 and body[:4] == b'RIFF' for code, body in got))
        self.assertEqual(len({body for _, body in got}), 4)
        loud, soft = (self.ask(f'api/peaks?revision={n}')[1]['parts']['snare'] for n in (now, quiet))
        self.assertAlmostEqual(max(soft)/max(loud), 10**(-9/20), delta=.02)
        self.assertEqual(self.ask('api/audio?revision=99')[0], 404)
        self.assertEqual(self.ask(f'api/audio?revision={now}&part=flute')[0], 404)

    def test_other_websites_and_files_are_refused(self):
        self.assertEqual(self.ask('api/undo', {})[0], 403)
        self.assertEqual(self.ask('api/song', Host='example.com')[0], 403)
        for path in ('../ui.py', '%2e%2e/ui.py', 'song.json'):
            self.assertEqual(self.ask(path)[0], 404)
        self.assertEqual(self.ask('')[0], 200)


if __name__ == '__main__':
    unittest.main()
