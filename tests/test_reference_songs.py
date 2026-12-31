"""The search for recordings uses the words of the listener and the length filter of the site."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/'kit')]
import refs
from reference import catalog


def row(key, title, channel, duration=180):
    return dict(title=title, provider='YouTube', duration=duration, source='https://www.youtube.com/watch?v='+key*11, context=channel)


class SongsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.box = refs.ReferenceBox(temp.name)
        self.asked = []

    def pool(self, rows, brief, **k):
        def videos(query, sp=None):
            self.asked.append(query)
            return [dict(r) for r in rows] if sp == catalog._LENGTHS[0] else []
        with patch.object(catalog, '_videos', side_effect=videos), patch.object(self.box, 'chapter_hints'):
            return [r['title'] for r in refs.pool(self.box, brief, **k)['recordings']]

    def test_words_are_not_changed_and_clutter_is_left_out(self):
        rows = [row('a', 'Short clip', 'X', 8), row('b', 'Top 50 Dark Ambient Albums', 'Y'), row('c', 'Night Road', 'Z')]
        self.assertEqual(self.pool(rows, 'dark ambient'), ['Night Road'])
        self.assertEqual(set(self.asked), {'dark ambient', 'dark ambient tutorial', 'dark ambient tutorial production tutorial'} & set(self.asked))
        self.assertFalse(any('beat' in q or 'official' in q for q in self.asked))

    def test_the_channel_of_the_artist_comes_first(self):
        rows = [row('a', 'Ken Carson - A (Video)', 'Other'), row('b', 'Ken Carson - B', 'KenCarsonVEVO'), row('c', 'Ken Carson - C', 'Ken Carson')]
        self.assertEqual(self.pool(rows, 'rage', artist='Ken Carson')[-1], 'Ken Carson - A (Video)')

    def test_one_failed_page_keeps_the_other(self):
        with patch.object(catalog, '_videos', side_effect=[OSError, [row('a', 'A', 'X')]]):
            rows, warnings = catalog.songs('house')
        self.assertEqual((len(rows), len(warnings)), (1, 1))


if __name__ == '__main__':
    unittest.main()
