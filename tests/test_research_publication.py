import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.research import artwork,cycle,online,paper_analysis,questions,typeset,visual


def proposals():
    return dict(ideas=[dict(id='Q'+str(i),question='Alternative '+str(i),gap='sampled heterogeneity',
            prior='source S1',prediction='difference',alternative='imbalance',falsifier='equal',
            unit='meter',test='balanced design',requires='monthly energy') for i in (1,2,3)])


def report(selection):
    return dict(reviews=[dict(id='Q'+str(i),decision='pass' if i==1 and selection else 'reject',
              significance='energy',prior_art='S1',discriminator='blocked contrast',feasibility='ready',
              fatal_flaw='',next_test='residuals') for i in (1,2,3)],selected=selection,reason='sample structure')


class ScientificTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        cfg=patch.dict(os.environ,dict(HOME=tmp.name,XDG_CONFIG_HOME=tmp.name,XDG_STATE_HOME=tmp.name),clear=True)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.s=Session(self.root,lambda *a:None,mode='api')
        self.s.api=dict(provider='openai',base_url='http://localhost/v1',model='test',api_key='')
        self.s.model='test'
        self.table='city,kwh,temp\n'+''.join(f'{i%3},{i*i%13},{i%7}\\n' for i in range(30)).replace('\\n','\n')
        (self.root/'energy.csv').write_text(self.table)

    def test_all_rejected_prevents_measurement_or_writing(self):
        with patch.object(cycle.desktop,'_ask',side_effect=[json.dumps(proposals()),json.dumps(report(None))]*2), \
             patch.object(cycle.Cycle,'experiment') as execute:
            cycle.handle(self.s,'开始自动研究 energy.csv',{})
            execute.assert_not_called()
        job=cycle.history(self.root)[0]
        self.assertEqual(job['state'],'blocked')
        self.assertFalse(any('draft' in n for n in job['files']))
        self.assertEqual(job['calls'],4)

    def test_missing_or_fatal_review_denied(self):
        verdict=report('Q1')
        self.assertEqual(questions.select(proposals(),verdict)['id'],'Q1')
        verdict['reviews'][0]['fatal_flaw']='data leakage'
        self.assertIsNone(questions.select(proposals(),verdict))
        self.assertIsNone(questions.select(proposals(),{}))

    def test_secondary_fatal_flaw_vetoes_even_a_revise(self):
        secondary=report(None)
        secondary["reviews"][0].update(decision="revise",fatal_flaw="No independent replication")
        def answer(session,route,prompt,packet):
            if questions.IDEAS in prompt:
                return json.dumps(proposals())
            return json.dumps(secondary if route[2]=="second" else report("Q1"))
        with patch.object(cycle.antigravity,"executable",return_value="agy"), \
             patch.object(cycle.desktop,"_ask",side_effect=answer), \
             patch.object(cycle.Cycle,"experiment") as experiment:
            cycle.handle(self.s,"开始自动研究，离线分析 energy.csv",{
                "reviewers":[dict(id="antigravity",model=m) for m in ("primary","second")],
                "question_batches":1})
            experiment.assert_not_called()
        job=cycle.history(self.root)[0]
        self.assertEqual(job["state"],"blocked")
        self.assertIsNone(job["approved_question"])

    def test_energy_study(self):
        def answer(s,route,prompt,packet):
            if questions.IDEAS in prompt:return json.dumps(proposals())
            if questions.REVIEW in prompt:return json.dumps(report('Q1'))
            self.assertEqual(packet.get('approved_question',{}).get('id'),'Q1')
            if 'falsifiable hypothesis' in prompt:
                return json.dumps(dict(hypothesis='Temperature',analyses=[
                    dict(kind='correlation',source='S1',x='temp',y='kwh'),
                    dict(kind='adjusted',source='S1',x='temp',y='kwh',block='city',sensitivity='city')]))
            if 'Design an original scientific figure' in prompt:return '{"blocked":"No new diagnostic"}'
            if 'full working manuscript' in prompt:return '# Energy'
            return '{"decision":"accept"}'
        with patch.object(cycle.desktop,'_ask',side_effect=answer),patch.object(online,'search') as web:
            cycle.handle(self.s,'开始自动研究，离线分析 energy.csv',{})
            web.assert_not_called()
        job=cycle.history(self.root)[0]
        self.assertEqual(job['state'],'completed')
        self.assertEqual(len([f for f in job['files'] if f.endswith('-Fig1.png')]),1)
        self.assertIn('-Fig1.png',self.s.history[-1]['content'])
        self.assertNotIn('city,kwh,temp',self.s.history[-1]['content'])

    def test_visual_routes_and_local_program(self):
        xml=b'<article><front><article-id pub-id-type="pmcid">PMC123</article-id></front><body><fig><label>Figure 1</label><caption>Control</caption><graphic xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="test.png"/></fig></body></article>'
        self.assertEqual(visual.article('PMC123',xml)['figures'][0]['caption'],'Control')
        for route,kind in [('openai','image_url'),('anthropic','image'),('responses','input_image')]:
            self.assertEqual(visual.message(('','api','test',{'provider':route}),'image',['aaaa'])[1]['type'],kind)
        self.assertEqual(visual.identify("照例文", [dict(role="user",content="https://doi.org/10.1234/abcd")]),"10.1234/abcd")
        data=[dict(id='S1',name='d.csv',table={},text=self.table)]
        p=artwork.execute(data,'t=>[{marks:t.S1.map(r=>["point",+r.temp,+r.kwh,3,0,"#331199"])}]')
        self.assertEqual(len(p[0]['marks']),30)
        for bad in ['t=>fetch("http://internal")','t=>[{marks:[["file",2,3,4,5,"#000000"]]}]']:
            with self.assertRaises(ValueError):artwork.execute(data,bad)

    def test_online_scope_and_escape(self):
        self.assertEqual(online.explicit('离线，检索词：unused'),'')
        self.assertEqual(online.explicit('联网搜索：wind power；限定'),'wind power')
        with self.assertRaises(ValueError):online.public_query('/home/private.csv')
        self.assertNotIn(r'\input{', typeset.manuscript(r'\input{test}',1,[]))
