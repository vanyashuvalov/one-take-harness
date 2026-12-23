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
            self.box.find('dark evolving 808')
            self.assertTrue(synths.called)
            synths.reset_mock()
            self.box.find('dark evolving kick')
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

    def test_missing_bank_is_not_reported_as_searched(self):
        found = self.box.find('warm lead')
        self.assertIn('Surge XT (not installed)', found.empty)


class Packs(ProjectCase):
    def test_local_kit_gives_a_playable_original(self):
        sf.write('sub.wav', hit(45), SR)
        with ZipFile('kit.zip', 'w') as z:
            z.write('sub.wav', 'Kit/808s/808 Deep.wav')
        with SoundBox(self.root).pack('kit.zip') as pack:
            path = pack.pick(pack.find('808')[0])
        self.assertEqual(sf.info(path).frames, 8000)

    def test_plural_and_singular_find_the_same_kit(self):
        tree = [dict(type='blob', path=f'samples/{name}s/{name}-01.wav', sha=name) for name in ('kick', 'hat')]
        with patch.object(samples, '_tree', return_value=tree):
            for query in ('kick', 'kicks', 'punchy kicks'):
                rows = samples.search(query, sources='packs')
                self.assertEqual([r.title for r in rows], ['octal samples/kicks/kick-01.wav'], query)


if __name__ == '__main__':
    unittest.main()
