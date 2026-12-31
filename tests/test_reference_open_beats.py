"""Synthetic HTML and in-memory audio. No network access or recorded music."""
from dataclasses import replace
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from reference import open_beats as beats

ARTIST = 'Example Artist'
TITLE = 'Example Artist type beat'
URL = 'https://freesound.org/people/Producer/sounds/123456/'
PATH = '/previews/123/123456_815-lq.mp3'
LICENSE = 'http://creativecommons.org/publicdomain/zero/1.0/'


def page(title=TITLE, description='I produced this original beat from scratch.', duration=98):
    return (f'<meta property="og:audio:artist" content="Producer"><meta property="og:url" content="{URL}">'
            f'<meta property="og:audio:title" content="{title}">'
            '<div class="bw-player" data-size="big" data-sound-id="123456" data-user-id="815" '
            f'data-title="{title}" data-duration="{duration}" data-remix-group="false" '
            f'data-mp3="https://cdn.freesound.org{PATH}"></div>'
            f'<div id="soundDescriptionSection"><div><p>{description}</p></div></div>'
            f'<a title="Go to the full license text" href="{LICENSE}">Creative Commons 0</a>').encode()


def index(**changes):
    row = dict(source='freesound', license='cc0', title=TITLE, duration=98000, foreign_landing_url=URL)
    return json.dumps(dict(results=[{**row, **changes}])).encode()


def fixture(seconds):
    import numpy as np
    import soundfile as sf
    data = BytesIO()
    sf.write(data, np.random.default_rng(7).normal(0, .01, seconds * 44100), 44100, format='MP3')
    return data.getvalue()


@patch.dict(os.environ, {'FREESOUND_API_KEY': ''})
class SearchTests(unittest.TestCase):
    @patch.object(beats, '_read')
    def test_search_only_fetches_the_index_and_first_party_text(self, read):
        read.side_effect = [index(), page()]
        found, warnings = beats.search((ARTIST,))
        self.assertEqual(warnings, [])
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].title, found[0].author, found[0].url, found[0].duration),
                         (TITLE, 'Producer', URL, 98.))
        self.assertEqual([c.args[0] for c in read.call_args_list], ['api.openverse.org', 'freesound.org'])
        self.assertIn('q=Example+Artist', read.call_args_list[0].args[1])

    @patch.dict(os.environ, {'FREESOUND_API_KEY': 'fake-key'})
    @patch.object(beats, '_read')
    def test_direct_search_keeps_key_on_the_search_request_only(self, read):
        row = dict(name=TITLE, url=URL, duration=98., license=LICENSE)
        read.side_effect = [json.dumps(dict(results=[row])).encode(), page()]
        self.assertEqual(len(beats.search((ARTIST,))[0]), 1)
        first, second = read.call_args_list
        self.assertEqual(first.args[0], 'freesound.org')
        self.assertNotIn('fake-key', first.args[1])
        self.assertEqual(first.kwargs['headers']['Authorization'], 'Token fake-key')
        self.assertFalse(second.kwargs)

    @patch.object(beats, '_read')
    def test_never_attribute_a_type_beat_to_any_requested_artist(self, read):
        read.side_effect = [index(), page(), index()]
        self.assertEqual(beats.search((ARTIST, 'Producer')), ([], []))

    @patch.object(beats, 'HTTPSConnection')
    def test_redirect_oversized_and_429_fail_closed(self, connect):
        response = connect.return_value.getresponse.return_value.__enter__.return_value
        response.headers = Message()
        response.headers['Content-Type'] = 'application/json'
        for status in (302, 429, 200):
            connect.reset_mock()
            response.status = status
            response.read1.return_value = b'x' * 65536
            found, warnings = beats.search((ARTIST, 'Another Artist'))
            self.assertFalse(found)
            self.assertTrue(warnings)
            self.assertEqual(connect.call_count, 1)
            if status != 200:
                self.assertIn(str(status), warnings[0])
                response.read1.assert_not_called()

    @patch.object(beats, '_read')
    def test_recheck_before_reading_any_media(self, read):
        read.side_effect = [index(), page()]
        beat, = beats.search((ARTIST,))[0]
        with TemporaryDirectory() as directory:
            for changed in (page(duration=99),
                            page(description='I produced this beat. New edition.')):
                read.reset_mock()
                read.side_effect = [changed]
                with self.assertRaises(ValueError):
                    beats.acquire(beat, Path(directory))
                self.assertEqual(read.call_count, 1)
            read.reset_mock()
            with self.assertRaises(ValueError):
                beats.acquire(replace(beat, url='https://example.org/'), Path(directory))
            read.assert_not_called()
            self.assertFalse(list(Path(directory).iterdir()))

    @patch.object(beats, '_read')
    def test_count_decoded_seconds_and_keep_excerpt_private(self, read):
        data = fixture(98)
        read.side_effect = [index(), page(), page(), fixture(65), page(), data]
        beat, = beats.search((ARTIST,))[0]
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            with self.assertRaises(ValueError):
                beats.acquire(beat, folder)
            self.assertFalse(list(folder.iterdir()))
            source = beats.acquire(beat, folder)
            self.assertEqual(read.call_args.args[:3], ('cdn.freesound.org', PATH, 'audio/mpeg'))
            self.assertEqual((source.author, source.work, source.kind), ('Producer', URL, 'recording'))
            self.assertFalse(source.complete)
            self.assertAlmostEqual(source.available, 98., delta=.2)
            self.assertEqual(source.sha256, sha256(data).hexdigest())
            self.assertEqual(source.path.parent, folder)
            self.assertFalse(source.path.stat().st_mode & 0o077)
            self.assertEqual(source.path.read_bytes(), data)
