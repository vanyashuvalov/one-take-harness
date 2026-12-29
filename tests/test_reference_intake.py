"""Researcher nominations must reach the module without bypassing media provenance."""
import json
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from support import ProjectCase
from reference import catalog, commons, intake, library, matching, open_beats, producer_plots, production, resolver
from refs import ReferenceBox


class Intake(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.refs.begin()
        self.names=('Demo Artist','Second Artist')
        self.page=commons.BASE+'Demo_Artist_type_beat.wav'
        self.url='https://www.youtube.com/watch?v=11111111111'
        self.entry=commons.Record(self.page,'Demo Artist type beat','Producer',65,'audio/wav')

    def test_lesson_phrasings_still_need_credit_and_production_context(self):
        for title in ("How Starboy makes evil beats for Demo Artist", "Como fazer beats no estilo do Demo Artist",
                      "Cómo hacer beats para Demo Artist"):
            self.assertEqual(matching._subjects("lesson","Teacher",title,self.names),("Demo Artist",))
        for title in ("Demo Artist type beat", "How X makes beats for Demo", "How X made Demo Artist famous",
                      "Reaction to how X makes beats for Demo Artist"):
            self.assertFalse(matching._subjects("lesson","Teacher",title,self.names))

    def test_producer_and_lesson_results_are_rechecked_before_use(self):
        song=dict(url='https://youtu.be/11111111111?si=private',author='Wrong name',license='CC0')
        lesson=dict(url='https://www.youtube.com/watch?v=22222222222')
        details=[dict(title='Demo Artist type beat',context='Producer',duration=92),
                 dict(title='How to make a Second Artist type beat',context='Teacher',duration=129)]
        def read(page):
            return details[0 if page==self.url else 1].copy()
        with patch.object(catalog,'youtube_details',side_effect=read) as get:
            pages,notes=intake.receive(self.refs,self.names,dict(producer_search=[song,song],lesson_search=[lesson]))
        self.assertEqual(get.call_count,2)
        self.assertFalse(pages)
        self.assertNotIn('private',str(notes))
        found=matching.resolve(self.refs,self.names,{},style=True)
        self.assertEqual([r['credit'] for r in found.leads],['Producer','Teacher'])
        self.assertFalse(found.matches)
        results=intake.report(self.refs,notes,{},found)
        self.assertEqual([r['status'] for r in results],['listing_only','duplicate','listing_only'])
        self.refs.begin()
        self.assertFalse(matching.resolve(self.refs,self.names,{},style=True).leads)

    def test_tutorial_and_beat_cannot_be_swapped(self):
        with patch.object(catalog,'youtube_details',return_value=dict(
                title='How to make a Demo Artist type beat',context='Tutor',duration=240)):
            _,notes=intake.receive(self.refs,self.names,dict(producer_search=[self.url]))
        self.assertEqual(notes[0]['status'],'unmatched')
        with patch.object(commons,'inspect',return_value=self.entry):
            _,notes=intake.receive(self.refs,self.names,dict(lesson_search=[self.page]))
        self.assertEqual(notes[0]['status'],'lesson_has_no_video')
        self.assertFalse(list(matching._recent(self.refs)))

    def test_researcher_can_nominate_a_new_public_file_and_get_a_real_handle(self):
        def supply(leads):
            self.assertEqual([row['source'] for row in leads],[self.page])
            path=self.root/'demo.wav'
            sf.write(path,np.random.default_rng(1).normal(0,.01,(65*8000,2)),8000)
            return [library.Source(self.page,self.entry.title,'recording',path,resolver.digest(path),
                                   available=65,complete=True,author=self.entry.artist)]
        get=Mock(side_effect=supply)
        prompt_log=[]
        def researcher(prompt):
            offer=json.loads(prompt.splitlines()[-1])
            prompt_log.append(offer)
            return json.dumps({'producer_search':[{'url':self.page}]})
        with patch.object(catalog,'search',return_value=([],[])),\
                patch('reference.guides.discover',return_value=([],[])),\
                patch.object(open_beats,'search',return_value=([],[])),\
                patch.object(commons,'inspect',return_value=self.entry),\
                self.assertRaises(production.Incomplete):
            production.run(self.refs,'Demo Artist type beat',researcher,Mock(),Mock(),attempts=2,connect=get)
        self.assertFalse(prompt_log[0]['sources'])
        self.assertEqual(len(prompt_log[1]['sources']),1)
        self.assertEqual(next(iter(prompt_log[1]['sources'].values()))['work'],self.page)
        self.assertEqual(prompt_log[2]['discovery']['previous_submissions'][0]['status'],'media_available')
        self.assertEqual(get.call_count,1)
        self.assertTrue((self.root/'demo.wav').is_file())
        self.assertEqual(self.refs.status()['recording']['seconds'],0)

    def test_creator_pages_after_repeated_listings_are_checked(self):
        pages=[{'url':f'https://freesound.org/people/Creator/sounds/{i}/','artist':self.names[0]}
               for i in range(1,10)]
        with patch.object(catalog,'youtube_details',return_value=dict(title='Demo Artist type beat',
                          context='Creator',duration=82)) as get:
            leads,notes=intake.receive(self.refs,self.names,dict(producer_search=[self.url]*15+pages))
        self.assertEqual(get.call_count,1)
        self.assertEqual(leads,pages)
        self.assertEqual(len(notes),24)
        with patch.object(open_beats,'_check',return_value=None) as verify:
            open_beats.check_pages(self.names,leads)
            self.assertEqual(verify.call_count,9)

    def test_untrusted_urls_never_become_requests(self):
        raw=['file:///private/album.wav','https://127.0.0.1/hidden','https://www.youtube.com.evil/watch?v=11111111111',
             'https://audius.co/artist/track?sig=hidden',None,{'url':{}},'https://example.com/mix.mp3']
        with patch.object(catalog,'youtube_details') as youtube,patch.object(commons,'inspect') as verify,\
                patch.object(producer_plots,'listing') as listing:
            pages,notes=intake.receive(self.refs,self.names,dict(producer_search=raw))
        self.assertFalse(pages)
        for mock in (youtube,verify,listing):
            mock.assert_not_called()
        self.assertEqual(len(notes),len(raw))
        self.assertNotIn('hidden',str(notes))
        self.assertFalse(list(matching._recent(self.refs)))

    def test_freesound_discovery_from_research_notes(self):
        page='https://freesound.org/people/Producer/sounds/123456/'
        proposal={'url':page,'artist':self.names[0]}
        pages,notes=intake.receive(self.refs,self.names,dict(producer_search=[proposal]))
        self.assertEqual(pages,[proposal])
        self.assertEqual(notes[0]['status'],'check_original')
        self.assertFalse(list(matching._recent(self.refs)))

    def test_pipe_in_audius_permalink_and_encoded_slashes(self):
        raw=dict(user=dict(name='Creator'),title='Demo Artist Type Beat',duration=120,id='a1b',
                 permalink='/artist/name-|-beat')
        row,=producer_plots._rows([raw],1)
        self.assertEqual(row['source'],'https://audius.co/artist/name-%7C-beat')
        self.assertFalse(producer_plots._PAGE.fullmatch('https://audius.co/artist/name-%2F-beat'))
        with patch.object(producer_plots,'listing',return_value=row) as lookup:
            _,notes=intake.receive(self.refs,self.names,dict(producer_search=[
                row['source'],row['source'].replace('%7C','|')]))
        lookup.assert_called_once()
        self.assertEqual([n['status'] for n in notes],['listed','duplicate'])

    def test_unrelated_or_redirected_catalog_ids_are_not_contacts(self):
        page='https://audius.co/artist/title'
        with patch.object(producer_plots,'HTTPSConnection') as conn,patch.object(producer_plots,'_data') as data:
            response=conn.return_value.getresponse.return_value.__enter__.return_value
            response.status=302
            response.getheader.return_value='https://example.invalid/v1/tracks/abc'
            with self.assertRaises(ValueError):
                producer_plots.listing(page)
            data.assert_not_called()
            response.getheader.return_value='/v1/tracks/abc'
            data.return_value=dict(id='def',user=dict(name='Artist'),title='Demo Artist type beat',duration=90,
                                   permalink='/artist/title')
            with self.assertRaises(ValueError):
                producer_plots.listing(page)
