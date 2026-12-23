"""Tests of blinded discovery with no credentials or network."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from oggi.agents.research import cycle,scoping,questions,relevance
from oggi.agents.agents.conversation import Session
from unittest import mock
import os


class ScopeTests(unittest.TestCase):
    def test_different_public_queries_and_hidden_identifiers(self):
        self.assertEqual(cycle.intent('/discover research topic'),'start')
        opts=scoping.parse_discovery('/discover --through 2018 --batches 2 --exclude-doi 10.1000/excluded snow melt')
        self.assertEqual(opts['topic'],'snow melt')
        self.assertEqual(scoping.terms('{"queries":["A","a","./private.tsv","B"]}'),['A','B'])
        for arg in ('--batches 0','--minutes 0','--batches 100','--exclude-doi junk'):
            with self.assertRaises(ValueError):scoping.parse_discovery('/discover '+arg+' context')

    def test_indexes_cursor_chain_and_date(self):
        urls=[]
        def fetch(url):
            urls.append(url)
            params=parse_qs(urlsplit(url).query)
            if 'crossref.org' in url:
                self.assertIn('until-pub-date:2018-12-31',params['filter'][0])
                return {'message':{'items':[dict(DOI='10.1000/one',title=['Snow evidence'],published={'date-parts':[[2012]]})],'total-results':1}}
            if 'citations' in url or 'references' in url:
                key='citation' if 'citations' in url else 'reference'
                return {'hitCount':1,key+'List':{key:[dict(title='Too recent',pubYear=2022)]}}
            self.assertIn('FIRST_PDATE',params['query'][0])
            return {'hitCount':2,'resultList':{'result':[dict(doi='10.1000/one',title='Snow evidence',pubYear=2012,pmid='2',abstractText='Found'),
               dict(title='Hidden article',pubYear=2017,doi='10.1000/excluded')]}}
        opts=scoping.parse_discovery('/discover --through 2018 --exclude-doi 10.1000/excluded snow')
        with patch.object(scoping.online,'_fetch',side_effect=fetch):
            out=scoping.sweep(['snow'],through=2018,exclude=lambda p:scoping.filter_excluded(opts,p))
        self.assertEqual(len(urls),4)
        self.assertEqual(out['unique'],1)
        self.assertEqual(len(out['catalog'][0]['via']),2)
        self.assertNotIn('Hidden article',str(out))

    def test_blind_mode_excludes_history_and_do_not_draft(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'HOME':tmp,'XDG_STATE_HOME':tmp,'XDG_CONFIG_HOME':tmp},clear=True):
            s=Session(Path(tmp).resolve(),lambda *a:None,mode='api')
            s.api=dict(provider='openai',base_url='http://localhost/v1',model='test',api_key='')
            s.model='test'
            s.history=[dict(role='user',content='private previously reported result')]
            def generated(session,route,prompt,packet):
                self.assertNotIn('private previously',str(packet))
                self.assertNotIn('10.1000/excluded',str(packet))
                if relevance.RESOLVE in prompt:
                    return json.dumps(dict(sense='urban shade',entities=['trees'],context=['urban'],uncertain=False))
                if relevance.VERIFY in prompt:
                    return json.dumps(dict(matches=[dict(id=1,entity='trees',context='urban')]))
                if scoping.PLAN in prompt:return '{"queries":["urban cooling"]}'
                if scoping.CHALLENGE in prompt:return '{"queries":["trees shade"]}'
                if scoping.MAP in prompt:return '{"claims":[{"source":"L1","claim":"finding"},{"source":"L10","claim":"fake"}]}'
                if questions.IDEAS in prompt:
                    self.assertEqual(len(packet['evidence_map']['claims']),1)
                    return json.dumps(dict(ideas=[dict(id=f'Q{i}',question='q',prior='L1',gap='g',alternative='b',prediction='p',unit='city',test='t',requires='d',falsifier='f') for i in (1,2,3)]))
                if questions.REVIEW in prompt:
                    return json.dumps(dict(reviews=[dict(id=f'Q{i}',decision='pass',significance='s',prior_art='a',discriminator='d',feasibility='yes',next_test='t',fatal_flaw='') for i in (1,2,3)],selected='Q1',reason='controls'))
                raise AssertionError('unexpected call')
            value=dict(shortlist=[dict(title='trees',doi='10.1000/other',excerpt='urban cooling',year='2017')],unique=1,ledger=[])
            with patch.object(cycle.desktop,'_ask',side_effect=generated),patch.object(scoping,'sweep',return_value=value),patch.object(scoping.online,'_fetch',return_value=dict(message=dict(items=[dict(DOI='10.1000/excluded',title=['Excluded paper'])]))),patch.object(cycle,'_sources') as sources,patch.object(cycle.publication,'prepare') as prep:
                cycle.handle(s,'/discover --through 2018 --exclude-doi 10.1000/excluded urban heat',{})
                job=cycle.history(s.workspace)[0]
                self.assertEqual(job['state'],'completed')
                self.assertFalse(any('draft' in f for f in job['files']))
                sources.assert_not_called()
                prep.assert_not_called()

    def test_ambiguity_is_topic_dependent(self):
        scope=relevance.profile(json.dumps(dict(sense="electric arcs",ambiguous=True,uncertain=False,
            entities=["ARC"],expansions=["electric arc"],context=["plasma","electrode","ARC"],
            conflicts=["archive"])))
        rows=[dict(title=t,excerpt=a) for t,a in [
            ("ARC","archive management"),("archive ARC","plasma data"),
            ("ARC","arc arc"),("ARC plasma",""),("ARCHE","plasma"),
            ("Electric arc","no effect of plasma"),("Electric arc archive","electrode tests")]]
        self.assertEqual([relevance.screen(scope,p)['status'] for p in rows],
                         ['collision','mixed','uncertain','title_only','background','candidate','mixed'])
        raw=json.dumps(dict(matches=[dict(id=i,entity=a,context=b) for i,a,b in [
            (2,'ARC','plasma'),(4,'ARC','plasma'),(6,'arc','electrode'),(6,'arc','arc'),
            (7,'electric arc','electrode'),(0,'ARC','plasma')]]))
        self.assertEqual(relevance.verify(scope,rows,raw),{7})
        negative=json.dumps(dict(matches=[dict(id=6,entity='arc',context='plasma')]))
        self.assertEqual(relevance.verify(scope,rows,negative),{6})
        self.assertEqual(relevance.verify(scope,rows,'invalid'),set())
        scope.update(sense='archive',expansions=[],context=['archive'],conflicts=['plasma'])
        self.assertEqual(relevance.screen(scope,rows[0])['status'],'candidate')
        self.assertEqual(relevance.screen(scope,rows[5])['status'],'collision')

    def test_no_unresolved_search_or_wrong_citation_chase(self):
        fake=mock.Mock(job=dict(goal='ARC',public_query='ARC'))
        fake.calls.return_value=['{"sense":"multiple possible fields","uncertain":true}']
        with patch.object(scoping,'sweep') as sweep:
            self.assertEqual(scoping.research(fake,'ARC'),[])
            sweep.assert_not_called()
        scope=relevance.profile(json.dumps(dict(sense="urban heat",uncertain=False,
            entities=["HI"],context=["city"],conflicts=["greeting"])))
        rows=[dict(title='HI',excerpt=a,pmid=str(i),via=[1]) for i,a in
              enumerate(['greeting','city','city greeting',''])]
        get=mock.Mock()
        chosen=scoping.shortlist(rows,['HI'],[dict(query='HI',relation='')],scope,collect=get)
        self.assertEqual({call.args[2] for call in get.call_args_list if not call.kwargs.get('hydrate')},{'1'})
        self.assertIn('EXT_ID:3',get.call_args_list[-1].args[1])
        self.assertEqual({p['pmid'] for p in chosen},{'1','2'})

    def test_english_expansion_adjacent_evidence_and_focus(self):
        fake=mock.Mock(job={})
        fake.calls.side_effect=[['{"sense":"范围","uncertain":false,"entities":["ABC"],"context":["城市"]}'],
            [json.dumps(dict(sense="urban heat",entities=["ABC"],uncertain=False,
                 context=["city"],related=["concrete"],lens=["cooling"]))]]
        scope=relevance.resolve(fake,"城市 ABC")
        self.assertIn("city",scope["context"])
        rows=[dict(title="ABC",excerpt="city",via=[1],pmid=str(i)) for i in range(50)]
        rows.append(dict(title="Cooling from concrete",excerpt="city parks",via=[1],pmid="60"))
        picked=scoping.shortlist(rows,["ABC"],[dict(query="ABC",relation="")],scope)
        self.assertIn(rows[-1],picked)
        self.assertEqual(rows[-1]["relevance"]["status"],'adjacent')
        hit=dict(id=1,entity='concrete',context='cooling')
        for kind,expected in [('direct',set()),('related',{1})]:
            self.assertEqual(relevance.verify(scope,rows[-1:],json.dumps(dict(matches=[dict(hit,kind=kind)]))),expected)

    def test_citation_abstract_respects_blind_boundaries(self):
        scope=relevance.profile(json.dumps(dict(sense="power",entities=["ARC"],context=["grid"],uncertain=False)))
        def fetch(url):
            if 'crossref.org' in url:
                return {'message':{'items':[],'total-results':0}}
            if 'references' in url or 'citations' in url:
                key='reference' if 'references' in url else 'citation'
                return {'hitCount':1,key+'List':{key:[dict(title='ARC news',id='123',source='MED',pubYear=2016)]}}
            q=parse_qs(urlsplit(url).query)['query'][0]
            if 'EXT_ID:' in q:
                self.assertIn('2018-12-31',q)
                data=[dict(title='ARC news',pmid='123',pubYear=2016,abstractText='grid'),
                      dict(title='ARC leak',pmid='123',pubYear=2023,abstractText='grid')]
            else:
                data=[dict(title='ARC power',pmid='2',pubYear=2016,abstractText='grid')]
            return dict(hitCount=len(data),resultList=dict(result=data))
        with patch.object(scoping.online,'_fetch',side_effect=fetch):
            v=scoping.sweep(['power'],through=2018,scope=scope)
        self.assertEqual({p['title'] for p in v['shortlist']},{'ARC news','ARC power'})
        self.assertNotIn('leak',str(v))

    def test_rejected_batch_reads_new_abstracts_and_recovers(self):
        scope=relevance.profile(json.dumps(dict(sense="heat",entities=["ARC"],context=["city"],uncertain=False)))
        initial=[dict(title='A',doi='10.1000/a',id='L1',excerpt='city')]
        previous=[dict(title='A again',doi='10.1000/a',id='L2'),dict(title='B',id='L3')]
        unseen=[dict(title='ARC use',excerpt='city')]
        j=dict(scope=scope,unread=unseen,surveys={'landscape':dict(papers=initial),
               'prior-art-1':dict(papers=previous)})
        fake=mock.Mock(job=j)
        fake.calls.return_value=['{"matches":[{"id":1,"kind":"direct","entity":"ARC","context":"city"}]}']
        for _ in range(2):
            papers=scoping.next_batch(fake,initial,2)
            self.assertEqual([p['id'] for p in papers],['L1','L3','L4'])
        fake.calls.assert_called_once()
        self.assertEqual(j['unread'],[])
