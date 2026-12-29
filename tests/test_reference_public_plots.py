"""Public chart discovery without any network traffic or recorded material."""
from dataclasses import replace
from email.message import Message
from hashlib import sha1
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from reference import public_plots as plots


def png(size):
    out = BytesIO()
    Image.new('RGB', size).save(out, format='PNG')
    return out.getvalue()


class Reply(BytesIO):
    def __init__(self, body=b'', location=None, mime='image/png'):
        super().__init__(body)
        self.status = 302 if location else 200
        self.headers = Message()
        self.headers['Content-type'] = mime
        if location:
            self.headers['Location'] = location

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class PublicPlots(unittest.TestCase):
    def setUp(self):
        self.spectrum, self.waveform = png((944, 593)), png((800, 200))
        self.meta = dict(identifier='new-release', mediatype='audio', creator='Example', title='Release')
        self.song = dict(kind='song', artistName='Example', artistId=90, collectionId=101,
                         trackId=102, trackName='New Sun', collectionName='Release',
                         trackTimeMillis=90000, releaseDate='2024-05-01')
        self.original = dict(name='disc/01 New Sun.flac', source='original', artist='Example',
                             title='New Sun', album='Release', length='90.03')

        def derivative(kind, suffix, body):
            return dict(original=self.original['name'], name='disc/01 New Sun'+suffix,
                        source='derivative', format=kind, size=str(len(body)), sha1=sha1(body).hexdigest())
        self.files = [self.original, derivative('Spectrogram','_spectrogram.png',self.spectrum),
                      derivative('PNG','.png',self.waveform)]
        self.request = self.enterContext(patch.object(plots.catalog, '_request', side_effect=self.metadata))
        self.conn = self.enterContext(patch.object(plots, 'HTTPSConnection'))

    def metadata(self, host, path, params):
        if host == 'itunes.apple.com':
            if path == '/search':
                return json.dumps(dict(results=[dict(artistName='Example', artistId=90)]))
            self.assertEqual((path,params['id']), ('/lookup',90))
            return json.dumps(dict(results=[self.song]))
        self.assertEqual(host, 'archive.org')
        if path == '/advancedsearch.php':
            self.assertIn('creator:"Example"', params['q'])
            return json.dumps(dict(response=dict(docs=[self.meta,
                dict(self.meta, identifier='fake-remix'), dict(self.meta, identifier='78_historical'),
                dict(self.meta, identifier='another', creator='Wrong')])))
        self.assertEqual(path, '/metadata/new-release')
        return json.dumps(dict(metadata=self.meta,files=self.files))

    def candidate(self):
        rows, warnings = plots.discover(['Example'])
        self.assertEqual(warnings, [])
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_verified_pair_and_storage_redirect(self):
        plot = self.candidate()
        self.assertEqual(plot.catalog, 'https://music.apple.com/us/album/101?i=102')
        self.assertEqual(plot.duration, 90.03)
        self.assertTrue(plot.spectrum.endswith('/new-release/disc/01%20New%20Sun_spectrogram.png'))
        calls = []
        def server(host, timeout):
            class Connection:
                def request(self, method, target, headers):
                    self.path = target
                    calls.append((host, target))
                def getresponse(self):
                    if host == 'archive.org':
                        return Reply(location='https://ia123.us.archive.org/2/items/'+self.path.split('/download/')[1])
                    return Reply(spec if self.path.endswith('_spectrogram.png') else wave)
                def close(self):
                    pass
            return Connection()
        spec, wave = self.spectrum, self.waveform
        self.conn.side_effect = server
        self.assertEqual(plots.fetch(plot), (spec,wave))
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(path.endswith('.png') for _,path in calls))

    def test_wrong_artist_release_duration_or_derivative(self):
        for field, value in [('artistName','Wrong'), ('artistId',91), ('trackName','Other'),
                             ('collectionName','Singles'), ('trackTimeMillis',91099), ('releaseDate','1953-03-21')]:
            with self.subTest(field=field), patch.dict(self.song, {field:value}):
                self.assertFalse(plots.discover(['Example'])[0])
        for obj, field, value in [(self.files[2],'original','another'),(self.files[1],'sha1','x'),
                                  (self.files[2],'source','original'),(self.files[1],'size','999999999'),
                                  (self.meta,'date','1935'),(self.meta,'subject','Leaked tracks'),
                                  (self.original,'artist','Other'),(self.original,'length','nan')]:
            with self.subTest(field=field), patch.dict(obj, {field:value}):
                self.assertFalse(plots.discover(['Example'])[0])
        self.conn.assert_not_called()

    def test_tampered_url_or_stale_metadata(self):
        plot = self.candidate()
        for field, value in [('spectrum','https://other.invalid/one.png'),('waveform','https://archive.org/file'),
                             ('catalog','https://other.invalid/track'),('page','new-release'),
                             ('page','https://archive.org/details/../escaped'),('spectrum_sha1','0'*40)]:
            with self.assertRaises(ValueError):
                plots.fetch(replace(plot, **{field:value}))
        self.conn.assert_not_called()

    def test_forbidden_redirects(self):
        plot = self.candidate()
        target = plot.waveform.split('/download/')[1]
        for url in ['https://archive.org.bad.example/1/items/'+target,
                    'https://other.example@ia.archive.org/2/items/'+target,
                    'http://ia.archive.org/2/items/'+target,
                    'https://ia.archive.org/2/items/'+target+'?extra',
                    'https://ia.archive.org/2/items/another-item/chart.png']:
            self.conn.reset_mock()
            self.conn.return_value.getresponse.return_value = Reply(location=url)
            with self.assertRaises(ValueError):
                plots._png(plot.waveform, plot.waveform_sha1, (800,200))
            self.assertEqual(self.conn.call_count, 1)

    def test_signature_hash_mime_and_shape(self):
        plot = self.candidate()
        for body, digest, mime in [(self.waveform,'0'*40,'image/png'),
                                    (self.waveform,plot.waveform_sha1,'text/plain'),
                                    (b'bad',sha1(b'bad').hexdigest(),'image/png'),
                                    (self.spectrum,plot.spectrum_sha1,'image/png')]:
            self.conn.return_value.getresponse.return_value = Reply(body,mime=mime)
            with self.assertRaises(ValueError):
                plots._png(plot.waveform, digest, (800,200))

    def test_single_transient_failure_retries(self):
        def intermittent(*args):
            if self.request.call_count == 1:
                raise TimeoutError()
            return self.metadata(*args)
        self.request.side_effect = intermittent
        self.candidate()
        self.assertEqual(self.request.call_count, 5)
        self.request.reset_mock()
        self.request.side_effect = ValueError('Search response exceeded limits')
        self.assertFalse(plots.discover(['Example'])[0])
        self.assertEqual(self.request.call_count, 1)

    def test_offline_search_is_reported(self):
        self.request.side_effect = TimeoutError()
        rows, warnings = plots.discover(['Example'])
        self.assertFalse(rows)
        self.assertTrue(warnings)
        self.assertEqual(self.request.call_count, 2)
