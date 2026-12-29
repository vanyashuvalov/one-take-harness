"""Visual studies must reach the producer and must never count as access to recordings."""
from io import BytesIO
import json
import hashlib
import soundfile as sf
from pathlib import Path
from unittest.mock import Mock, patch
import numpy as np
from PIL import Image

from support import ProjectCase
from test_reference_guides import NDA, GL, STEPS
from reference import guides, library, matching, open_beats, production, public_plots, relay
from refs import ReferenceBox


def pixels(i):
    def png(im):
        out=BytesIO()
        im.save(out,format='PNG')
        return out.getvalue()
    spec=np.zeros((593,943+i%2),np.uint8)
    spec[88:488,899]=np.linspace(255,5,400)
    spec[30:545,58:858]=100
    spec[30:545,58:98]=5
    spec[30:545,298:338]=245-i
    image=Image.fromarray(spec)
    image.putpalette([n for n in range(256) for _ in range(3)])
    wave=np.zeros((200,800,2),np.uint8)
    wave[:,:,1]=255
    wave[80-i:120+i,:,1]=0
    return png(image),png(Image.fromarray(wave))


class VisualStudy(ProjectCase):
    def setUp(self):
        super().setUp()
        self.refs=ReferenceBox()
        self.brief='Make an original Demo Artist x Second Artist type beat.'
        self.names=matching.artists_for(self.brief)
        self.guides=[guides.Guide(NDA,'Demo Artist Type Beat','NDA Company',STEPS),
                     guides.Guide(GL,'Second Artist Type Beat','Godlike Sounds Editorial',STEPS[::-1])]
        self.plots=[public_plots.Plot(self.names[i%2],str(i),'Album',str(i),'page','spectrum','wave',90,'','')
                    for i in range(3)]
        self.enterContext(patch('reference.guides.discover',return_value=(self.guides,[])))
        self.enterContext(patch('reference.catalog.search',return_value=([],[])))
        self.web=self.enterContext(patch('reference.open_beats.search',return_value=([],['HTTP 429'])))
        self.search=self.enterContext(patch('reference.public_plots.discover',return_value=(self.plots,[])))
        self.fetch=self.enterContext(patch('reference.public_plots.fetch',side_effect=lambda p:pixels(int(p.title))))
        self.write=Mock()
        self.pick=dict(plots=['p0','p1','p2'],lessons=['g0','g1'],fit={f'p{i}':f'artist fit {i}' for i in range(3)})

    def choose(self,request):
        self.assertEqual(json.loads(request.splitlines()[-1])['brief'],self.brief)
        return json.dumps(self.pick)

    def read(self,parts):
        text='\n'.join(p['text'] for p in parts if 'text' in p)
        self.assertNotIn('"checks"',text)
        self.assertIn(self.brief,text)
        rows=[dict(chapter=i+1,brighter='B',at=13,form=f'Visible gap near change {i}',
                   texture=f'Spectral movement and peak {i}',implication=f'Consider timing delta {i}',
                   limits='No recording available') for i in range(3)]
        for i,g in enumerate(self.guides):
            rows.append(dict(chapter=i+4,anchors=[' '.join(b.split()[:5]) for _,b in g.sections[::3]],
                             action=f'Specific technique explanation {i}',effect=f'Text and chart near {i}',
                             limits='Lesson text only'))
        from hashlib import sha256
        return ('author',json.dumps(rows),text,[sha256(Path(p['image']).read_bytes()).hexdigest()
                                               for p in parts if 'image' in p])

    def run_visual(self,reader):
        with patch('reference.visual_study.secrets.randbelow',return_value=0):
            production.run(self.refs,self.brief,self.choose,reader,self.write,attempts=1)

    def test_partial_only_and_wrong_answers(self):
        with self.assertRaises(production.VisualOnly) as result:
            self.run_visual(self.read)
        self.assertEqual(len(result.exception.observations),5)
        self.assertEqual(result.exception.session,'author')
        self.write.assert_not_called()
        self.web.assert_called_once_with(self.names)
        status=self.refs.status()
        self.assertEqual(status['recording']['status'],'public_plots_reviewed')
        self.assertEqual(status['recording']['sources'],0)
        self.assertEqual(status['recording']['seconds'],0)
        self.assertEqual(status['recording']['public_plots_reviewed'],3)
        self.assertEqual(status['lesson']['written_reviewed'],2)
        self.assertEqual(status['lesson']['with_frames'],0)
        doc=relay.packet(self.root,result.exception.report)
        _,answer,text,images=self.read(relay.writer_input(self.root,self.brief,doc['report']))
        for key,value in [('at',91),('at',float('nan')),('brighter','A'),('form','')]:
            rows=json.loads(answer)
            rows[0][key]=value
            with self.assertRaises(production.Incomplete):
                production.verify_reading(doc,json.dumps(rows),text,images)

    def test_missing_images_or_lesson_never_logged(self):
        for mode in ('image','text'):
            def reader(parts):
                session,reply,text,images=self.read(parts)
                return session,reply,text if mode=='image' else self.brief,images[:-1] if mode=='image' else images
            with self.assertRaisesRegex(production.Incomplete,'Author review incomplete'):
                self.run_visual(reader)
            self.assertNotIn('public_plots_reviewed',self.refs.status()['recording'])
        self.write.assert_not_called()

    def test_offline_means_no_search_including_visual(self):
        with self.assertRaises(production.Incomplete):
            production.run(self.refs,self.brief,lambda _:'{}',self.read,self.write,offline=True,attempts=1)
        self.web.assert_not_called()
        self.search.assert_not_called()
        self.write.assert_not_called()

    def test_repeated_evidence_never_opens_producer(self):
        self.fetch.side_effect=lambda p:pixels(0)
        reader=Mock()
        with self.assertRaisesRegex(production.Incomplete,'duplicated'):
            self.run_visual(reader)
        reader.assert_not_called()
        self.write.assert_not_called()

    def test_connector_uses_only_fresh_search(self):
        beat=open_beats.Beat('Demo Artist type beat','Producer','https://example.invalid/track',80)
        self.web.return_value=([beat],[])
        p=self.root/'input.wav'
        sf.write(p,np.zeros(8000*80),8000)
        item=library.Source(beat.url,beat.title,'recording',p,hashlib.sha256(p.read_bytes()).hexdigest(),
                            available=80,author=beat.author)
        self.refs.begin()
        production._discover_beats(self.refs,self.names)
        current={}
        self.assertFalse(matching.resolve(self.refs,self.names,current,style=True).matches)
        matching.inventory(self.refs,self.names,current,connect=lambda leads:[item],style=True)
        # The style lookup also returns two written guides. Count only audio matches.
        found=matching.resolve(self.refs,self.names,current,style=True)
        self.assertEqual([row['source'] for row in found.matches.values() if row['kind']=='recording'],[beat.url])
        self.refs.begin()
        self.assertFalse(matching.resolve(self.refs,self.names,current).matches)


    def test_manual_rights_claim_never_appears_as_a_verified_source(self):
        offered=[]
        unchecked='https://example.invalid/media.mp3'
        def researcher(prompt):
            offer=json.loads(prompt.splitlines()[-1])
            if 'plots' in offer:
                return self.choose(prompt)
            offered.append(offer['sources'])
            return json.dumps(dict(public_pages=[dict(artist=self.names[0],url=unchecked,license='cc0')]))
        with patch('reference.video.fetch') as acquire, self.assertRaises(production.VisualOnly):
            with patch('reference.visual_study.secrets.randbelow',return_value=0):
                production.run(self.refs,self.brief,researcher,self.read,self.write,attempts=2)
        self.assertEqual(len(offered),2)
        self.assertNotIn(unchecked,json.dumps(offered))
        acquire.assert_not_called()
        self.write.assert_not_called()

    def test_verified_host_file_returns_to_researcher(self):
        url='https://freesound.org/people/Producer/sounds/123456/'
        beat=open_beats.Beat('Demo Artist type beat','Producer',url,80)
        offered=[]
        files=[]
        def researcher(prompt):
            offer=json.loads(prompt.splitlines()[-1])
            if 'plots' in offer:
                return self.choose(prompt)
            offered.append(offer['sources'])
            return json.dumps(dict(public_pages=[dict(artist=self.names[0],url=url)]))
        def decoded(leads):
            if url not in {r["source"] for r in leads}:
                return []
            p=self.root/'from-host.wav'
            sf.write(p,np.zeros(8000*80),8000)
            files.append(p)
            return [library.Source(url,beat.title,'recording',p,hashlib.sha256(p.read_bytes()).hexdigest(),available=80,author=beat.author)]
        with patch.object(open_beats,'check_pages',return_value=([beat],[])) as checked, patch(
                'reference.visual_study.secrets.randbelow',return_value=0), self.assertRaises(production.VisualOnly):
            production.run(self.refs,self.brief,researcher,self.read,self.write,attempts=1,connect=decoded)
        self.assertEqual(len(offered),2)
        self.assertNotIn(url,json.dumps(offered[0]))
        self.assertIn(url,json.dumps(offered[1]))
        checked.assert_called_once_with(self.names,[dict(artist=self.names[0],url=url)])
        self.assertTrue(files[0].exists())  # The connected file belongs to the host.
        self.write.assert_not_called()
