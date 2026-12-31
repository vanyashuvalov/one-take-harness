"""Exercise the diagnostic CLI without network access or a real library."""
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest.mock import patch

from support import ProjectCase
import refs


class ReferenceSandbox(ProjectCase):
    def setUp(self):
        super().setUp()
        import shutil
        shutil.rmtree(self.root / '.study', ignore_errors=True)
        for api in ('socket.create_connection','reference.download.permission','reference.download.acquire',
                    'reference.commons.inspect','reference.commons.search','reference.open_beats._check',
                    'reference.video._yt_dlp','reference.catalog._local'):
            self.enterContext(patch(api,side_effect=AssertionError(api)))

    def command(self,*args):
        out=StringIO()
        with patch('sys.argv',['refs.py','test',*args]), redirect_stdout(out):
            refs.main()
        self.assertEqual(list(self.root.iterdir()),[])
        return json.loads(out.getvalue())

    def test_analysis_has_no_metadata_or_network_dependency(self):
        with patch('reference.catalog._request',side_effect=AssertionError('unexpected web request')):
            report=self.command()
        self.assertEqual(report['mode'],'synthetic_only')
        self.assertEqual(report['counts'],{'recording':3,'lesson':2})
        self.assertEqual(report['seconds'],15)
        self.assertGreaterEqual(report['frames'],2)

    def test_search_keeps_uncleared_listings_out_of_project_and_playback(self):
        def videos(query, **more):
            lesson='tutorial' in query
            title='How to make Demo Artist beats' if lesson else 'Demo Artist type beat'
            return [dict(provider='YouTube',duration=120,context='Demo Producer',title=title,
                         source='https://www.youtube.com/watch?v='+('a' if lesson else 'b')*11)]
        with patch('reference.catalog._videos',side_effect=videos), \
             patch('reference.catalog._recordings',return_value=[]):
            report=self.command('--artist','Demo Artist')
        self.assertEqual(report['mode'],'catalog_only')
        self.assertEqual(report['counts'],{'type_beat':1,'lesson':1})
        self.assertEqual(report['media_analyzed'],0)
        self.assertFalse(report['evidence'])
        self.assertTrue(all(not row['available'] for row in report['coverage']))
        self.assertTrue(all('id' not in row for row in report['leads']))

    def test_failed_analysis_cleans_private_session(self):
        with patch('reference.download._validate',side_effect=ValueError('invalid_media')):
            with self.assertRaisesRegex(ValueError,'invalid_media'):
                self.command()
        self.assertEqual(list(self.root.iterdir()),[])
