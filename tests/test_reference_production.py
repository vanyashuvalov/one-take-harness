"""Regression cases for the C host boundary. None of these tests use the public network."""
from dataclasses import replace
from pathlib import Path
import copy
import json
from unittest.mock import Mock, patch

import mido

from support import ProjectCase
from refs import ReferenceBox
from reference import depth, production as gate, relay
from reference.library import Source


class Production(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.lib={}
        self.doc=dict(header='five sources',chapters=[],images={},sha256='packet',report='report')
        self.rows=[]
        self.media=[]
        self.pick=json.dumps({'recordings':[1,2,3],'lessons':[4,5]})
        self.text='Brief\nfive sources\n'
        for i in range(1,6):
            kind='recording' if i<=3 else 'lesson'
            self.lib[str(i)]=Source(str(i),'Example '+str(i),kind,Path(str(i)),str(i),available=60,author=str(i))
            self.media.append(dict(kind=kind,source='local:'+str(i),start=0,end=60,audio=[str(i)],
                                   frames=list(range(5)) if i>3 else []))
            c=dict(kind=kind,text='Source '+str(i),images=[str(i)])
            self.doc['images'][str(i)]=str(i)
            self.text+=c['text']+'\n'
            row=dict(chapter=i,limits='Estimates can contain bleed')
            if i<=3:
                c.update(checks=dict(median=38,kick=17,lane='bass',frequent={'bass':['D2']}))
                row.update(median=38,kick=17,**{k:f'Observation {i} for {k} D2' for k in ('pitch','texture','drums','form')})
            else:
                c.update(frame_bounds=[i,55])
                row.update(frames=[i,55],action=f'Visible editing step {i}',effect=f'Specific outcome {i}')
            self.doc['chapters'].append(c)
            self.rows.append(row)
        self.images=list(self.doc['images'].values())

    def test_missing_separator_stops_before_retrying_research(self):
        source=self.root/'test.wav'
        source.write_bytes(b'test')
        item=replace(self.lib['1'],path=source,sha256=gate.study.digest(source))
        def dossier(*args,**kwargs):
            return gate._analyze(self.refs,item)
        research=Mock(return_value=self.pick)
        writer=Mock()
        with patch.object(gate.stems,'weights',return_value=None),patch.object(gate,'dossier',side_effect=dossier):
            with self.assertRaisesRegex(gate.MissingStems,'Install Full'):
                gate.run(self.refs,'Brief',research,Mock(),writer)
        self.assertEqual(research.call_count,1)
        self.assertNotIn('find --new',research.call_args.args[0])
        writer.assert_not_called()

    def test_catalog_counts_cannot_replace_analysis(self):
        for counts in ({},{'recording':{'web_attempts':1,'web_candidates':3},'lesson':{'web_attempts':1}}):
            with self.assertRaises(gate.Incomplete):
                gate.verify_search(counts)
        with self.assertRaises(gate.Incomplete):
            gate.verify_search(dict(lesson=dict(web_attempts=1)),offline=True)
        gate.verify_search({},offline=True)
        with self.assertRaises(gate.Incomplete):
            gate.verify_items(list(self.lib.values()),[])

    def test_failed_sources_return_to_research_and_stop(self):
        # A successful search before the new brief cannot clear a fresh production run.
        for kind in ('recording','lesson'):
            self.refs.box.event('refs.search',kind=kind,local_only=False,public_matches=6)
        research,read,write=Mock(return_value=self.pick),Mock(),Mock()
        with self.assertRaisesRegex(gate.Incomplete,'Research blocked'):
            gate.run(self.refs,'Brief',research,read,write,attempts=2)
        self.assertEqual(research.call_count,2)
        read.assert_not_called()
        write.assert_not_called()

    def test_wrong_sources_and_short_duplicates(self):
        gate.selection(self.lib,self.pick,required=['1'])
        for key,change in [('4',dict(author='5')),('2',dict(work='3')),('1',dict(available=16)),('5',dict(kind='recording'))]:
            with self.subTest(key=key,change=change), self.assertRaises(gate.Incomplete):
                gate.selection({**self.lib,key:replace(self.lib[key],**change)},self.pick)
        with self.assertRaises(gate.Incomplete):
            gate.selection(self.lib,self.pick,['missing'])
        with self.assertRaises(gate.Incomplete):
            gate.selection(self.lib,json.dumps({**json.loads(self.pick),'gaps':'No matching file'}))

    def test_missing_duplicate_and_partial_media(self):
        selected=list(self.lib.values())
        gate.verify_items(selected,self.media)
        for index,change in [(0,dict(end=16)),(3,dict(frames=[1]*5)),(2,dict(audio=['1'])),(2,dict(source='other'))]:
            media=copy.deepcopy(self.media)
            media[index].update(change)
            with self.assertRaises(gate.Incomplete):
                gate.verify_items(selected,media)
        selected[0]=replace(selected[0],complete=True,available=16)
        self.media[0]['end']=16
        gate.verify_items(selected,self.media)

    def test_observed_delivery_is_required(self):
        answer=json.dumps(self.rows)
        gate.verify_reading(self.doc,answer,self.text,self.images)
        for text,images in [(self.text,[]),(self.text,self.images[::-1]),(self.text[:-3],self.images)]:
            with self.assertRaises(gate.Incomplete):
                gate.verify_reading(self.doc,answer,text,images)
        self.doc['chapters'][-1]['frame_bounds']=[]
        with self.assertRaises(gate.Incomplete):
            gate.verify_reading(self.doc,answer,self.text,self.images)

    def test_each_observation_is_required(self):
        for i,key,value in [(0,'pitch','Wrong register C5'),(1,'kick',16),(0,'median',39),(0,'drums',''),
                            (0,'form',self.rows[1]['form']),(2,'texture','skipped'),(3,'action',''),
                            (4,'frames',[6,54]),(4,'effect',None)]:
            rows=copy.deepcopy(self.rows)
            rows[i][key]=value
            with self.subTest(field=key), self.assertRaises(gate.Incomplete):
                gate.verify_reading(self.doc,json.dumps(rows),self.text,self.images)

    def test_retry_repairs_delivery_before_resuming_the_same_author(self):
        read=Mock(side_effect=[('bad','[]',self.text,[]),('correct',json.dumps(self.rows),self.text,self.images)])
        research=Mock(return_value=self.pick)
        write=Mock(return_value='original music')
        with patch.object(gate,'dossier',return_value=self.doc),patch.object(relay,'writer_input',side_effect=lambda *a:[{}]),patch.object(relay,'packet',return_value=self.doc):
            result=gate.run(self.refs,'Brief',research,read,write,required=['1'])
        self.assertEqual(result,'original music')
        self.assertEqual((research.call_count,read.call_count),(1,2))
        write.assert_called_once_with('correct','Brief',self.rows)

    def test_midi_checks_timing_as_well_as_pitch(self):
        m=mido.MidiFile(ticks_per_beat=1000)
        t=m.add_track('bass estimates')
        t.append(mido.MetaMessage('set_tempo',tempo=1000000))
        t.append(mido.Message('note_on',note=38,velocity=75,time=20))
        t.append(mido.Message('note_off',note=38,time=80))
        m.save(self.root/'notes.mid')
        table=self.root/'notes.csv'
        table.write_text('second,length,note,part\n0.02,0.08,D2,bass\n')
        self.assertEqual(depth.midi_stats(self.root),1)
        table.write_text(table.read_text().replace('0.02','0.05'))
        with self.assertRaises(ValueError):
            depth.midi_stats(self.root)

    def test_midi_count_must_come_from_the_validated_chapter(self):
        self.doc['chapters'][0]['checks']['midi_events']=12
        with self.assertRaises(gate.Incomplete):
            gate.verify_reading(self.doc,json.dumps(self.rows),self.text,self.images)
        self.rows[0]['midi_events']=12
        gate.verify_reading(self.doc,json.dumps(self.rows),self.text,self.images)

    def test_invalid_answers_never_resume_and_handoff_expires(self):
        from reference import evidence
        writer=ReferenceBox(self.root/'author')
        write=Mock()
        with patch.object(gate,'dossier',return_value=self.doc),patch.object(relay,'writer_input',side_effect=lambda *a:[{}]),patch.object(relay,'packet',return_value=self.doc):
            rejected=Mock(return_value=('unverified','[]',self.text,self.images[:-1]))
            with self.assertRaisesRegex(gate.Incomplete,'Author review incomplete'):
                gate.run(self.refs,'Brief',lambda prompt:self.pick,rejected,write,attempts=2)
            write.assert_not_called()
            read=Mock(return_value=('verified',json.dumps(self.rows),self.text,self.images))
            gate.run(self.refs,'Brief',lambda prompt:self.pick,read,write,author_box=lambda s:writer.box)
        write.assert_called_once()
        self.assertEqual(evidence.production_overview(writer.box)['lesson']['status'],'charts_reviewed')
        self.assertEqual(writer.status()['lesson'].get('web_attempts',0),0)
        writer.begin()
        self.assertEqual(evidence.production_overview(writer.box)['lesson']['status'],'not_attempted')

    def test_cached_stem_must_match_the_original_render(self):
        from reference import track
        import hashlib
        name='local:abc'
        key=hashlib.sha256(('activity-v3:'+name+':False').encode()).hexdigest()[:24]
        folder=self.root/('track-'+key)
        folder.mkdir()
        file=folder/'bass.wav'
        file.write_bytes(b'original')
        manifest=dict(folder=str(folder),source=name,files=['bass.wav'],hashes={'bass.wav':hashlib.sha256(file.read_bytes()).hexdigest()})
        (folder/'summary.json').write_text(json.dumps(manifest))
        with patch.object(track.stems,'weights',return_value=None):
            self.assertEqual(track.overview('unused',name,self.root,analysis_only=True),manifest)
            relative=dict(manifest,folder=folder.name)
            (folder/'summary.json').write_text(json.dumps(relative))
            self.assertEqual(track.overview('unused',name,self.root,analysis_only=True),manifest)
            file.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'Incomplete track cache'):
                track.overview('unused',name,self.root,analysis_only=True)
