from unittest.mock import patch
from zipfile import ZipFile
import unittest

import soundfile as sf

from support import ProjectCase, SR, hit
import discovery
import samples
import surge
from soundbox import SoundBox
from webpacks import Page, Pages

LEAD = Page('Trap kit 808 bass', 'https://example.com/kit/')


def pages(*rows):
    out = Pages()
    out.extend(rows)
    return out


class Names(unittest.TestCase):
    ROWS = [dict(id=n, sha256=n, name=n, category=c, author='', macros=[])
            for n, c in (('Sub 1', 'Bass'), ('Dirty', 'Bass'), ('EP 1', 'Keys'), ('Warm Air', 'Pads'))]
    TAGS = dict(Dirty=['dark', 'dense'], **{'EP 1': ['bright'], 'Warm Air': ['bright', 'wide']})

    def titles(self, query):
        profiles = {n: dict(sha256=n, tags=t) for n, t in self.TAGS.items()}
        with (patch.object(surge, '_bank', return_value=(None, self.ROWS)), patch('pathlib.Path.is_file', return_value=True),
              patch('patchtags.catalog', return_value=profiles)):
            found = [h.title for h in discovery._synths(query, 9)]
            self.assertEqual({r['id'] for r in surge.find(query)} <= set(r['id'] for r in self.ROWS), True)
        return found

    def test_only_literal_names_and_measured_tags_match(self):
        self.assertEqual(self.titles('dark bass'), ['Bass / Dirty ~ dark, dense', 'Bass / Sub 1'])
        self.assertEqual(self.titles('warm'), ['Pads / Warm Air ~ bright, wide'])  # A name, not a guess at dark
        self.assertEqual(self.titles('wide pad'), ['Pads / Warm Air ~ wide, bright'])
        for guess in ('rhodes', '808', 'mellow', 'lofi'):
            self.assertEqual(self.titles(guess), [], guess)


class Routing(ProjectCase):
    def setUp(self):
        super().setUp()
        self.box = SoundBox(self.root)
        self.shots = samples.Results()
        self.leads = pages(LEAD)
        # No installed bank, on every machine that runs this.
        for target, value in ((patch.object(samples, 'search', side_effect=lambda *a, **k: self.shots), None),
                              (patch.object(surge, 'location', return_value=self.root/'no-bank'), None),
                              (patch.object(discovery, '_acoustics', return_value=[]), None)):
            target.start()
            self.addCleanup(target.stop)
        packs = patch.object(SoundBox, 'packs', side_effect=lambda *a, **k: self.leads)
        self.packs = packs.start()
        self.addCleanup(packs.stop)

    def test_percussion_terms_reach_publisher_kits(self):
        for query in ('808 bass', '808s', 'TR-808', 'tr909 hats', 'rimshot', 'shaker', 'crashes', 'conga',
                      'amen break', 'perc one-shots', 'dusty snare', 'hi-hats'):
            with self.subTest(query):
                self.assertEqual(self.box.find(query).pages, [LEAD])

    def test_other_terms_do_not(self):
        for query in ('warm pad', 'grand piano', 'breakfast', 'trim', 'perceptive', '1808'):
            with self.subTest(query):
                self.assertIsNone(self.box.find(query).pages)

    def test_deliberate_restrictions_still_win(self):
        self.assertIsNone(self.box.find('808 bass', web=False).pages)
        self.assertIsNone(self.box.find('808 bass', sources='packs').pages)
        self.packs.assert_not_called()

    def test_pitched_808_keeps_the_synth_route(self):
        with patch.object(discovery, '_synths', return_value=[]) as synths:
            self.box.find('dark animated 808')
            self.assertTrue(synths.called)
            synths.reset_mock()
            self.box.find('dark animated kick')
            self.assertFalse(synths.called)

    def test_empty_result_explains_itself(self):
        self.shots.counts = {'packs': 0}
        self.shots.errors = {'freesound': 'credentials unavailable'}
        found = self.box.find('808 bass')
        text = str(found)
        self.assertEqual(found.errors, {'1/freesound': 'credentials unavailable'})
        self.assertIn('packs', found.empty)
        self.assertNotIn('freesound', found.empty)
        self.assertNotIn('publisher pages', found.empty)
        self.assertIn('Partial search: freesound credentials unavailable', text)
        self.assertIn('Searched without a match: packs', text)
        self.assertIn('box.pack(results.pages[0])', text)

    def test_empty_result_without_leads_offers_another_route(self):
        self.leads = pages()
        found = self.box.find('808 bass')
        self.assertIn('publisher pages', found.empty)
        self.assertIn('Next: try box.packs', str(found))

    def test_unnamed_drum_falls_back_to_broader_kits(self):
        self.packs.side_effect = lambda *q, **k: self.leads if q == ('cymbal',) else pages()
        found = self.box.find('crash')
        self.assertEqual((found.pages, found.nearby), ([LEAD], 'cymbal'))
        self.assertIn('No page names this sound', str(found))
        self.packs.side_effect = lambda *q, **k: self.leads
        self.assertEqual(self.box.find('shaker').nearby, '')

    def test_a_word_without_a_match_is_named(self):
        with patch.object(discovery, '_synths', return_value=[discovery.LocalHit('x', 'Keys / EP 1 ~ dark', 'x')]):
            found = self.box.find('dark rhodes', sources='surge')
        self.assertEqual(found.unmatched, ['rhodes'])
        self.assertIn('box.words()', str(found))

    def test_more_matched_words_come_first(self):
        rows = [discovery.LocalHit(t, t, 'x') for t in ('Bass / Piano Bass', 'Keys / Electric Piano')]
        with patch.object(discovery, '_synths', return_value=rows):
            found = self.box.find('electric piano', sources='surge')
        self.assertEqual([o.hit.title for o in found], ['Keys / Electric Piano', 'Bass / Piano Bass'])
        self.assertEqual(found.unmatched, [])

    def test_missing_bank_is_not_reported_as_searched(self):
        found = self.box.find('warm lead')
        self.assertIn('Surge XT (not installed)', found.empty)


class Packs(ProjectCase):
    def test_local_kit_gives_a_playable_original(self):
        sf.write('sub.wav', hit(45), SR)
        with ZipFile('kit.zip', 'w') as z:
            z.write('sub.wav', 'Kit/808s/808 Deep.wav')
        with SoundBox(self.root).pack('kit.zip') as pack:
            full = pack.find('808')[0]
            path = pack.pick(full.split('/')[-1].upper())  # The end of one path is enough
            self.assertEqual(path, pack.pick(full))
            with self.assertRaisesRegex(ValueError, 'not one file of this pack'):
                pack.pick('missing.wav')
        self.assertEqual(sf.info(path).frames, 8000)

    def test_plural_and_singular_find_the_same_kit(self):
        tree = [dict(type='blob', path=f'samples/{name}s/{name}-01.wav', sha=name) for name in ('kick', 'hat')]
        with patch.object(samples, '_tree', return_value=tree):
            for query in ('kick', 'kicks', 'punchy kicks'):
                rows = samples.search(query, sources='packs')
                self.assertEqual([r.title for r in rows], ['octal samples/kicks/kick-01.wav'], query)


if __name__ == '__main__':
    unittest.main()
