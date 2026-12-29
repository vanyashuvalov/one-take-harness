"""Style evidence can widen a type-beat search without relabelling the source."""
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from support import ProjectCase
from test_reference_guides import NDA, GL, STEPS
from reference import evidence, guides, library, matching, production, review, relay
from refs import ReferenceBox


class Styles(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.refs.begin()
        self.names=('Demo Artist','Second Artist')
        self.guides=[guides.Guide(NDA,'Demo Artist Type Beat','NDA Company',STEPS),
                     guides.Guide(GL,'Second Artist Type Beat','Godlike Sounds Editorial',STEPS)]
        self.songs={str(i):library.Source('local:'+str(i),'Track '+str(i),'recording',Path(str(i)),str(i),
                                           author='Independent',available=65,complete=True) for i in range(3)}
        self.works={**self.songs,**{str(i):library.Source(g.url,g.title,'lesson',None,g.sha256,author=g.author,
                                            complete=True,guide=g) for i,g in enumerate(self.guides,3)}}
        self.pick=dict(recordings=['0','1','2'],lessons=['3','4'],limits='Only indirect recordings.',
                       fit={k:f'Independently labelled style study, example {k}' for k in self.songs})

    def test_labelled_files_and_producer_neighbors_never_count(self):
        items={'1':replace(self.songs['0'],title='Demo Artist type beat'),
               '2':replace(self.songs['1'],title='Second Artist type beat'),
               '3':replace(self.songs['2'],author='Another Artist',work='youtube:11111111111')}
        with patch('reference.guides.discover',return_value=([],[])):
            found=matching.inventory(self.refs,self.names,items,style=True)
        self.assertFalse(found.matches)
        self.assertFalse(found.visible(items,()))

    def test_online_type_beats_are_separate_from_originals(self):
        rows=[]
        songs={}
        for i,song in self.songs.items():
            title=self.names[int(i)%2]+' type beat - '+i
            url='https://www.youtube.com/watch?v='+i*11
            rows.append(dict(id=i,source=url,title=title,kind='recording',artist='Independent',duration=65))
            songs[i]=replace(song,work=url,title=title)
        with patch.object(matching,'_recent',return_value=rows):
            self.assertFalse(matching.resolve(self.refs,self.names,songs).matches)
            all_items={**self.works,**songs}
            found=matching.resolve(self.refs,self.names,all_items,style=True)
            self.assertEqual(len(found.matches),5)
            self.assertTrue(all('type beat' in found.matches[k]['basis'] for k in songs))
            self.assertTrue(all(not row['direct'] for row in found.describe()['coverage']))
            with self.assertRaisesRegex(ValueError,'indirect'):
                found.check(list(all_items),all_items,())
            found.check(list(all_items),all_items,(),self.pick['fit'])
            found.matches['extra']=dict(kind='recording',subjects=['Demo Artist'])
            # An unused artist release must not veto a producer-only set.
            found.check(list(all_items),all_items,(),self.pick['fit'])

    def test_joint_beats_and_producer_suffix(self):
        row=dict(kind='recording',artist='Uploader',title='[Free] Demo Artist x Second Artist Type Beat')
        self.assertEqual(matching._type_subjects(row,self.names),tuple(self.names))
        row['title']='Type beat — Demo Artist (prod. Second Artist)'
        self.assertEqual(matching._type_subjects(row,self.names),('Demo Artist',))
        with patch.object(self.refs,'find',return_value={'warnings':[], 'candidates':[]}) as call:
            matching.discover(self.refs,self.names,style=True)
        terms={c.args[0] for c in call.call_args_list}
        self.assertTrue({'Demo Artist x Second Artist type beat','Demo Artist type beat',
                         'Second Artist type beat'}<=terms)

    def test_type_beat_search_rejects_unrelated_titles_and_tutorials(self):
        for title in ['How to make a Demo Artist Type Beat','Demo Artist Type Beat reaction',
                      'Second Artists type beat','Demo Artist song','Demo Artist Type Beat tutorial']:
            row=dict(kind='recording',title=title,artist='Uploader')
            self.assertFalse(matching._type_subjects(row,self.names))
        self.assertFalse(matching.style_request('Demo Artist type beat, originals only'))
        self.assertTrue(matching.style_request('Demo Artist x Second Artist type beat'))

    def test_search_is_metadata_only_and_preserves_uploader(self):
        from reference import catalog
        row=dict(provider='YouTube',context='Uploader',title='Demo Artist Type Beat',
                 source='https://www.youtube.com/watch?v=11111111111',duration=121)
        with patch.object(catalog,'_videos',return_value=[row]), patch.object(
                catalog,'_local',side_effect=AssertionError('scanned files')):
            result=self.refs.find('Demo Artist type beat')
        self.assertEqual(result['candidates'][0]['artist'],'Uploader')
        self.assertFalse(matching.resolve(self.refs,self.names,{},style=True).matches)

    def test_airgap_never_discovers_guides_or_credits(self):
        with patch('reference.guides.discover') as books, patch('reference.catalog._request') as pages:
            found=matching.inventory(self.refs,self.names,{},style=True,offline=True)
            self.assertFalse(found.matches)
            books.assert_not_called()
            pages.assert_not_called()

    def test_additional_lesson_is_allowed_but_two_authors_still_required(self):
        third=library.Source('movie','Third','lesson',Path('v'),'v',author='NDA Company',available=80)
        items=dict(self.works,v=third)
        production.selection(items,json.dumps(dict(self.pick,lessons=['3','4','v'])))
        for ids in (['3','v'],['3','3','4']):
            with self.assertRaises(production.Incomplete):
                production.selection(items,json.dumps(dict(self.pick,lessons=ids)))
        with self.assertRaises(production.Incomplete):
            production.selection(items,json.dumps(dict(self.pick,gaps='required recording missing')))

    def test_written_lesson_cannot_change_byline_or_content(self):
        for change in (dict(author='Other'),dict(sha256='X'),dict(work=GL),dict(title='Alternate')):
            wrong={**self.works,'3':replace(self.works['3'],**change)}
            with self.assertRaises(production.Incomplete):
                production.selection(wrong,json.dumps(self.pick))

    def test_a_syndicated_guide_counts_once(self):
        with self.assertRaisesRegex(production.Incomplete,'Duplicate written lesson'):
            production.verify_items([],[],guides=self.guides)

    def test_written_review_requires_text_receipt_and_anchors(self):
        packet=review.build(self.refs,(),studies=[],guides=self.guides)
        doc=relay.packet(self.root,packet['report'])
        self.assertFalse(doc['images'])
        self.assertEqual(doc['chapters'][0]['sections'],4)
        doc['chapters'].insert(0,dict(kind='lesson',images=['frame'],frame_bounds=[2,52],text='first'))
        doc['images']['frame']='H'
        text=doc['header']+'\n'.join(c['text'] for c in doc['chapters'])
        rows=[dict(chapter=1,frames=[2,52],action='Visible editing step',effect='Shorter playback',limits='Unknown effect')]
        for n in (2,3):
            rows.append(dict(chapter=n,anchors=['Choose a synth sound','Repeat the original hook'],
                             action=f'Edit described by instructor {n}',effect=f'Different production method {n}',limits='Text only evidence'))
        production.verify_reading(doc,json.dumps(rows),text,['H'])
        for bad in (dict(frames=[0,60]),dict(anchors=['wrong','wrong']),dict(anchors=['. . . .','Repeat the original hook'])):
            with self.assertRaises(production.Incomplete):
                production.verify_reading(doc,json.dumps([*rows[:2],dict(rows[2],**bad)]),text,['H'])
        with self.assertRaises(production.Incomplete):
            production.verify_reading(doc,json.dumps(rows),doc['header'],['H'])

    def test_only_confirmed_written_reviews_count_and_never_as_video(self):
        self.refs.text('Any article',lesson=True)
        self.assertFalse(self.refs.status()['lesson'].get('written_reviewed'))
        for _ in range(2):
            self.refs.box.event('refs.reviewed',written=2)
        report=evidence.overview(self.refs.box)['lesson']
        self.assertEqual(report['status'],'written_reviewed')
        self.assertEqual((report['written_reviewed'],report['sources'],report['seconds'],report['with_frames']),(2,0,0,0))
        self.refs.begin()
        self.assertFalse(evidence.overview(self.refs.box)['lesson'].get('written_reviewed'))

    def test_explicit_named_forms_and_strict_exceptions(self):
        for brief in ['Demo Artist×Second Artist type beat','Make a beat like Demo Artist and Second Artist']:
            self.assertEqual(matching.artists_for(brief),self.names)
        self.assertEqual(matching.artists_for('бит как у А и Б'),('А','Б'))
        for clause in ('no proxies','only their originals','study both original tracks','только оригиналы'):
            self.assertFalse(matching.style_request('Demo Artist type beat, '+clause))
