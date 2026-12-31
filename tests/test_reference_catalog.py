"""Offline search fixtures contain metadata only."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from reference import catalog


class CatalogTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.refs = self.root / 'References'
        self.refs.mkdir()
        request = patch.object(catalog, '_request')
        self.request = request.start()
        self.addCleanup(request.stop)

    def test_local_only_respects_scope(self):
        album = self.refs / 'Band'
        album.mkdir()
        song = album / 'My_Song.FLAC'
        song.touch()
        (album / 'My_Song.txt').touch()
        private = self.root / 'Band My Song.mp3'
        private.touch()
        (self.refs / private.name).symlink_to(private)
        rows, warnings = catalog.search('band my song', 'recording', self.root, local_only=True)
        self.assertEqual(rows, [dict(title='My_Song', source=str(song), provider='local')])
        self.assertFalse(warnings)
        self.request.assert_not_called()

    def test_linked_references_directory_is_out_of_scope(self):
        self.refs.rmdir()
        self.refs.symlink_to(self.root, target_is_directory=True)
        (self.root / 'private.mov').touch()
        self.assertEqual(catalog.search('private', 'lesson', self.root, local_only=True), ([], []))

    def test_apple_metadata_never_exposes_external_media(self):
        song = dict(trackId=54, kind='song', trackName='Example', artistName='Artist',
                    collectionId=72, trackTimeMillis=150500, previewUrl='https://media.invalid/x',
                    trackViewUrl='https://music.apple.com.invalid/trick')
        self.request.return_value = json.dumps(dict(results=[dict(song, trackId='some-url'), song, song]))
        (self.refs / 'Artist PRIVATE.wav').touch()
        rows, warnings = catalog.search('Artist', 'recording', self.root)
        self.assertFalse(warnings)
        self.assertEqual([row['provider'] for row in rows], ['Apple Music'])
        self.assertEqual(rows[0]['source'], 'https://music.apple.com/us/album/72?i=54')
        self.assertEqual(rows[0]['duration'], 150.5)
        self.assertNotIn('invalid', json.dumps(rows))
        self.request.assert_called_once_with('itunes.apple.com', '/search',
                                             dict(term='Artist', media='music', entity='song', limit=6))

    def test_credit_ranks_before_song_title_without_local_media(self):
        song=dict(kind='song',trackName='A Name',collectionId=7)
        rows=[dict(song,artistName=artist,trackId=i) for i,artist in
              enumerate(['Somebody','Other & A Name','A Name'],1)]
        self.request.return_value=json.dumps(dict(results=rows))
        (self.refs/'A Name.wav').touch()
        items,_=catalog.search('a name','recording',self.root)
        self.assertEqual([r.get('artist_match') for r in items],['exact','partial','unconfirmed'])

    def test_lesson_prioritizes_full_demonstrations(self):
        def video(key, length):
            return dict(videoRenderer=dict(videoId=key, title=dict(runs=[dict(text='Working with breaks')]),
                                           lengthText=dict(simpleText=length)))
        videos = [video('12345678901', '0:30'), video('1234567?x=a', '3:45'), video('abcdefgh-_1', '1:03:04')]
        section = dict(itemSectionRenderer=dict(contents=videos))
        primary = dict(sectionListRenderer=dict(contents=[section]))
        page = dict(contents=dict(twoColumnSearchResultsRenderer=dict(primaryContents=primary)))
        self.request.return_value = '<script>var ytInitialData = ' + json.dumps(page) + ';</script>'
        rows, warnings = catalog.search('breakbeat production tutorial', 'lesson', self.root, limit=1)
        self.assertFalse(warnings)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source'], 'https://www.youtube.com/watch?v=abcdefgh-_1')
        self.assertEqual(rows[0]['duration'], 3784)
        self.request.assert_called_once_with('www.youtube.com', '/results',
                                             dict(search_query='breakbeat production tutorial', sp=catalog._LENGTHS[1]))

    def test_failed_web_search_never_falls_back_to_files(self):
        (self.refs / 'lesson.mov').touch()
        for failure in (TimeoutError(), '<html>Consent required</html>'):
            self.request.side_effect = [failure]
            rows, warnings = catalog.search('lesson', 'lesson', self.root)
            self.assertEqual(rows, [])
            self.assertEqual(warnings, ['YouTube search unavailable.'])

    def test_bad_input_never_runs_search(self):
        for args in [('', 'lesson', 6), ('a' * 241, 'lesson', 6), ('song', 'other', 1),
                     ('song', 'recording', 0), ('song', 'lesson', 200)]:
            query, kind, limit = args
            with self.assertRaises(ValueError):
                catalog.search(query, kind, self.root, limit)
        self.request.assert_not_called()

    def test_joint_recordings_come_from_performer_credits_only(self):
        song = dict(kind='song',trackName='Together',trackId=42,collectionId=9,
                    artistName='Second Artist & First',previewUrl='https://media.invalid/file')
        solo = dict(song,artistName='First',artistId=7,trackName='Solo',trackId=52)
        self.request.side_effect = [
            json.dumps(dict(results=[solo])),
            json.dumps(dict(results=[dict(song,artistName='Other',trackName='First x Second Artist'),
                                     dict(song,artistName='First & Second Artists'),
                                     dict(song,trackName='Together (Remake)'),song]))]
        rows, warnings = catalog.search('First','recording',self.root,limit=3,public_only=True,
                                        credits=('First','Second Artist'))
        self.assertFalse(warnings)
        self.assertEqual([r['artist'] for r in rows],['First','Second Artist & First'])
        self.assertNotIn('media.invalid',json.dumps(rows))
        self.assertEqual(self.request.call_args_list[1].args[2]['id'],7)

    def test_ambiguous_or_unavailable_artist_id_keeps_solo_search(self):
        solo=dict(kind='song',trackName='Solo',artistName='First',trackId=6,collectionId=2,artistId=1)
        for ambiguous in (True,False):
            self.request.reset_mock()
            rows=[solo,dict(solo,artistId=2,trackId=7)] if ambiguous else [solo]
            self.request.side_effect=[json.dumps(dict(results=rows)),TimeoutError()]
            found,warnings=catalog.search('First','recording',self.root,public_only=True,
                                           credits=('First','Second Artist'))
            self.assertEqual(len(found),len(rows))
            self.assertEqual(self.request.call_count,1 if ambiguous else 2)
            self.assertEqual(bool(warnings),not ambiguous)
