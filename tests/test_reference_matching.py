"""Artist coverage, public discovery and linked file tests without external media."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
from unittest.mock import Mock, patch

from support import ProjectCase
from refs import ReferenceBox
from reference import matching, production, library


class Matching(ProjectCase):
    def setUp(self):
        super().setUp()
        # Test the original library and catalog contracts without live publishers.
        self.enterContext(patch('reference.guides.discover',return_value=([],[])))
        self.enterContext(patch('reference.open_beats.search',return_value=([],[])))
        self.enterContext(patch('reference.catalog.youtube_details',return_value={}))
        self.refs=ReferenceBox()
        self.refs.begin()
        self.brief='Make an original OsamaSon x Ken Carson type beat.'
        self.names=('OsamaSon','Ken Carson')
        self.items={}
        for n,(author,title) in enumerate([('OsamaSon','A'),('OsamaSon','B'),('Ken Carson','C'),
                                            ('Teacher One','OsamaSon production tutorial'),
                                            ('Teacher Two','How to make a Ken Carson type beat')],1):
            kind='recording' if n<=3 else 'lesson'
            url=('https://music.apple.com/us/album/1?i='+str(n) if n<=3 else
                 'https://www.youtube.com/watch?v='+str(n)*11)
            self.items[str(n)]=library.Source(url,title,kind,Path(str(n)),str(n),
                                             available=64,complete=True,author=author)
        self.pick=json.dumps(dict(recordings=['1','2','3'],lessons=['4','5'],gaps=''))

    def search(self,query,kind,*args,**kw):
        rows=[]
        for code,item in self.items.items():
            if item.kind!=kind:
                continue
            if kind=='recording':
                rows.append(dict(provider='Apple Music',source='https://music.apple.com/us/album/1?i='+code,
                                 title=item.author+' — '+item.title,artist=item.author,duration=64))
            else:
                rows.append(dict(provider='YouTube',source='https://www.youtube.com/watch?v='+code*11,
                                 context=item.author,title=item.title,duration=64))
        return rows,[]

    def scan(self):
        with patch('reference.catalog.search',side_effect=self.search):
            matching.discover(self.refs,self.names)

    def test_both_credits_and_fresh_current_window(self):
        self.assertEqual(matching.artists_for(self.brief), self.names)
        self.assertEqual(matching.artists_for('a private link https://x.example/song'),())
        self.scan()
        found=matching.resolve(self.refs,self.names,self.items)
        self.assertEqual(len(found.matches),5)
        self.assertEqual(len(found.check(list(self.items),self.items,())),5)
        self.refs.begin()
        self.assertFalse(matching.resolve(self.refs,self.names,self.items).matches)

    def test_old_trios_fail_before_decoding(self):
        self.scan()
        wrong={'1':('Original beat','BACKDOOR - Rage Instrumental'),'2':('@ripali','umakemesick'),
               '3':('@ripali','reject'),'4':('Garasu','How to make a JERK beat for Nettspend'),
               '5':('JD Beatz','Lil Uzi Vert production breakdown')}
        previous={key:replace(s,title=wrong[key][1],author=wrong[key][0]) for key,s in self.items.items()}
        with patch.object(production,'_analyze') as analyze:
            with self.assertRaisesRegex(production.Incomplete,'Unmatched'):
                production.dossier(self.refs,previous,self.pick,brief=self.brief)
            analyze.assert_not_called()

    def test_missing_artist_wrong_technique_and_required_extras(self):
        self.scan()
        for k,change in [('1',dict(author='OsamaSon type beat')),('2',dict(available=20)),
                         ('3',dict(author='OsamaSon')),('4',dict(title='Nettspend tutorial')),
                         ('5',dict(title='Ken Carson x OsamaSon FREE beat'))]:
            items={**self.items,k:replace(self.items[k],**change)}
            found=matching.resolve(self.refs,self.names,items)
            self.assertNotIn(k,found.matches)
            with self.assertRaises(ValueError):
                found.check(list(items),items,[items[k].work])
        one=matching.resolve(self.refs,self.names,self.items,offline=True)
        with self.assertRaisesRegex(ValueError,'Ken Carson'):
            one.check(['1','2','4'],self.items,())
        with self.assertRaisesRegex(ValueError,'Repeated'):
            one.check(['1','1','3','4','5'],self.items,())

    def test_linked_provider_called_after_discovery_and_never_offline(self):
        connect=Mock(return_value=self.items.values())
        self.scan()
        items={}
        with patch('reference.catalog._local',side_effect=AssertionError('local discovery')):
            found=matching.inventory(self.refs,self.names,items,connect=connect)
            self.assertEqual(len(connect.call_args.args[0]),5)
            self.assertEqual(len(found.matches),5)
            matching.inventory(self.refs,self.names,{},offline=True,connect=connect)
        connect.assert_called_once()

    def test_new_material_enters_selection_but_empty_library_never_opens_author(self):
        read=Mock()
        calls=[]
        def choose(prompt):
            data=json.loads(prompt.splitlines()[-1])
            calls.append(data['discovery']['coverage'])
            return self.pick
        with patch('reference.catalog.search',side_effect=self.search):
            with self.assertRaisesRegex(production.Incomplete,'No matching authorized media'):
                production.run(self.refs,self.brief,choose,read,Mock(),attempts=2)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(row['found'] and not row['available'] for row in calls[0]))
        read.assert_not_called()

    def test_retry_specific_missing_lesson_search(self):
        calls=[]
        def lookup(q,kind,*a,**kw):
            calls.append((q,kind))
            if q.startswith('Ken Carson production'):
                return [],['YouTube search unavailable.']
            return self.search(q,kind)
        with patch('reference.catalog.search',side_effect=lookup):
            matching.discover(self.refs,self.names)
        self.assertEqual(len(calls),5)
        self.assertIn(('Ken Carson FL Studio sound design breakdown','lesson'),calls)

    def test_project_directory_ignored_even_with_matching_tags(self):
        folder=self.root/'References'
        folder.mkdir()
        file=folder/'unknown.flac'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','anullsrc=r=8000:cl=mono',
                        '-t','64','-metadata','artist=OsamaSon','-metadata','title=A',file],check=True)
        (folder/'not-local.flac').symlink_to(file)
        self.scan()
        items={}
        f=matching.inventory(self.refs,self.names,items)
        self.assertFalse(items)
        self.assertFalse(f.matches)
        self.assertNotIn(str(folder),json.dumps(f.describe()))

    def test_credits_are_in_verified_packet(self):
        from reference import review, relay
        d=review.build(self.refs,(),studies=[],credits=['OsamaSon · Sample lesson'])
        parts=relay.writer_input(self.root,self.brief,d['report'])
        self.assertIn('OsamaSon · Sample lesson',parts[1]['text'])

    def test_research_can_resolve_an_additional_web_result_before_selection(self):
        # The original regression fixed the inventory before the researcher found a useful lesson.
        offers=[]
        def lookup(q,kind,*a,**kw):
            rows,_=self.search(q,kind)
            return ([r for r in rows if r['title'].startswith('How to')==(q=='different teacher')],[])
        def provider(rows):
            from reference.resolver import digest
            for lead in rows:
                key=lead['source'][-1]
                path=self.root/key
                path.write_bytes(key.encode())
                yield replace(self.items[key],path=path,sha256=digest(path))
        def research(prompt):
            offer=json.loads(prompt.splitlines()[-1])
            offers.append(offer)
            if len(offers)==1:
                self.refs.find('different teacher',lesson=True)
            return json.dumps({'recordings':[],'lessons':[],'gaps':'No selection during this test'})
        with patch('reference.catalog.search',side_effect=lookup):
            with self.assertRaises(production.Incomplete):
                production.run(self.refs,self.brief,research,Mock(),Mock(),attempts=1,connect=provider)
        self.assertEqual([len(o['sources']) for o in offers],[4,5])

    def test_old_library_callbacks_and_collections_are_rejected(self):
        reader,writer,old=Mock(),Mock(),Mock(return_value=self.items)
        for kw in ({'folders':[self.root]},{'archives':[self.root]},{'library':old}):
            with self.assertRaises(TypeError):
                production.run(self.refs,self.brief,Mock(),reader,writer,**kw)
        with self.assertRaises(TypeError):
            production.run(self.refs,self.brief,old,Mock(),reader,writer)
        with self.assertRaisesRegex(production.Incomplete,'explicitly requested'):
            production.run(self.refs,self.brief,Mock(),reader,writer,supplied=self.items)
        old.assert_not_called()
        reader.assert_not_called()
        writer.assert_not_called()

    def test_no_automatic_inventory_on_retries_or_unstructured_briefs(self):
        for brief in (self.brief,'An energetic instrumental'):
            read,writer=Mock(),Mock()
            prompts=[]
            def choose(prompt):
                prompts.append(json.loads(prompt.splitlines()[-1]))
                return self.pick
            with patch('reference.catalog.search',side_effect=self.search), patch(
                    'reference.catalog._local',side_effect=AssertionError('local search')), patch.object(
                    production,'_analyze',side_effect=AssertionError('unexpected read')):
                with self.assertRaises(production.Incomplete):
                    production.run(self.refs,brief,choose,read,writer,attempts=2)
            self.assertEqual([p['sources'] for p in prompts],[{},{}])
            read.assert_not_called()
            writer.assert_not_called()

    def test_genre_only_cannot_skip_provenance_by_calling_dossier(self):
        self.scan()
        stale={key:replace(row,work='local:'+key) for key,row in self.items.items()}
        with patch.object(production,'_analyze') as analyze:
            with self.assertRaisesRegex(production.Incomplete,'Unmatched'):
                production.dossier(self.refs,stale,self.pick,brief='An energetic instrumental')
            analyze.assert_not_called()

    def test_open_does_not_fall_back_to_project_sources(self):
        self.scan()
        row=next(r for r in matching._recent(self.refs) if r['kind']=='recording')
        with patch('reference.catalog._local',side_effect=AssertionError('scanned files')):
            result=self.refs.open(row['id'])
        self.assertNotIn('local_matches',result)
        self.assertEqual(result['access'],'metadata_only')

    def test_only_current_url_can_match_a_provider_result(self):
        self.scan()
        stale=[replace(row,work='local:'+row.sha256) for row in self.items.values()]
        items={}
        found=matching.inventory(self.refs,self.names,items,connect=lambda leads:stale)
        self.assertFalse(found.matches)
        self.assertFalse(items)
        self.assertFalse(matching.resolve(self.refs,self.names,dict(enumerate(stale))).matches)

    def test_excerpts_and_reactions_cannot_fill_quotas(self):
        self.scan()
        partial=replace(self.items['1'],work='youtube:11111111111',
                        available=16,complete=False)
        reaction=replace(self.items['5'],title='Reaction to Ken Carson breakdown')
        bad=matching.resolve(self.refs,self.names,{'1':partial,'5':reaction},offline=True)
        self.assertFalse(bad.matches)
        self.assertEqual(matching.artists_for('Write a beat in the style of OsamaSon & Ken Carson'),self.names)

    def test_longer_brief_does_not_drop_credits_or_publish_local_names(self):
        for prompt in ('Make an original OsamaSon x Ken Carson type beat with dark drums.',
                       'Сделай OsamaSon × Ken Carson тайп бит с басом',
                       'In the style of OsamaSon and Ken Carson, but quiet.'):
            self.assertEqual(matching.artists_for(prompt,()),self.names)
        for prompt in ('Private Demo.wav type beat','References/session.mp3 type beat','A recording.m4a type beat'):
            with self.assertRaises(ValueError):
                matching.artists_for(prompt)

    def test_unrelated_library_titles_are_not_forwarded(self):
        self.scan()
        items=dict(self.items,secret=replace(self.items['1'],title='Private demo',author='Someone'))
        found=matching.resolve(self.refs,self.names,items)
        self.assertNotIn('secret',found.visible(items,()))
        prompt=library.choose_request(self.brief,found.visible(items,()),findings=found.describe())
        self.assertNotIn('Private demo',prompt)
        self.assertNotIn('secret',prompt)

    def test_archive_does_not_supply_missing_public_discovery(self):
        self.scan()
        self.refs.begin()
        items={k:replace(s,work='youtube:'+k*11)
               for k,s in self.items.items()}
        found=matching.resolve(self.refs,self.names,items)
        self.assertFalse(found.matches)
        self.assertFalse(found.leads)
        with self.assertRaisesRegex(ValueError,'Public search'):
            found.check(list(items),items,())

    def test_tutorial_needs_music_evidence(self):
        for title in ['How to draw Ken Carson','How I met OsamaSon','Ken Carson dance tutorial']:
            self.assertFalse(matching._subjects('lesson','Teacher',title,self.names))
