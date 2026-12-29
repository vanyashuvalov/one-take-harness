"""Synthetic HTML and in-memory audio. No network access or recorded music."""
from email.message import Message
import json
import os
from pathlib import Path
import sys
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

    @patch.object(beats, '_read')
    def test_reject_nonmatching_leads_before_detail(self, read):
        for fields in (dict(title='Example Artists type beat'), dict(title='More ' + ARTIST),
                       dict(title=TITLE + ' loop'), dict(duration=59999), dict(source='other'),
                       dict(foreign_landing_url=URL + '?mirror=1'),
                       dict(foreign_landing_url=URL.replace('.org', 'Xorg')),
                       dict(foreign_landing_url=URL.replace('://', '://user@'))):
            read.reset_mock()
            read.return_value = index(**fields)
            self.assertEqual(beats.search((ARTIST,)), ([], []))
            self.assertEqual(read.call_count, 1)

    @patch.object(beats, '_read')
    def test_reject_conflicting_listing_identity(self, read):
        for detail in (page(duration=59),page(duration='nan'),page(title='Another Singer type beat'),
                       page().replace(b'data-sound-id="123456"',b'data-sound-id="789"'),
                       page().replace(b'content="Producer"',b'content="Other"')):
            read.side_effect = [index(),detail]
            self.assertFalse(beats.search((ARTIST,))[0])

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
    def test_index_terms_do_not_trigger_media_access(self,read):
        read.side_effect=[index(license=''),page()]
        found,_=beats.search((ARTIST,))
        self.assertEqual(len(found),1)
        self.assertEqual(read.call_count,2)
        self.assertNotIn('cdn.freesound.org',repr(found))

    @patch.object(beats, '_read')
    def test_researcher_cannot_supply_a_download_or_grant_permission(self, read):
        lead=dict(artist=ARTIST,url=URL)
        for url in ('file:///tmp/music','https://freesound.org@invalid.test/', URL+'?download',URL+'../',
                    'https://cdn.freesound.org'+PATH):
            self.assertEqual(beats.check_pages([ARTIST],[dict(lead,url=url)])[0],[])
        self.assertFalse(beats.check_pages([ARTIST],[dict(lead,artist='Other')])[0])
        read.assert_not_called()
        read.return_value=page()
        checked,warnings=beats.check_pages([ARTIST],[lead,lead])
        self.assertEqual([item.url for item in checked],[URL])
        self.assertEqual(warnings,[])
        self.assertEqual(read.call_count,1)
