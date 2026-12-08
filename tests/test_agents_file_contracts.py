import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.readiness import inspect_plan
from oggi.agents.agents.conversation import Session

def plan(tool,*args,**extra):
    return validate([dict(tool=tool,args=list(args),**extra)])[0]

class FileContractTests(unittest.TestCase):
    def test_missing_mafft_and_busco_inputs_block_before_any_launch(self):
        with TemporaryDirectory() as d, patch('oggi.agents.tools.registry.shutil.which',return_value='/bin/example'):
            root=Path(d)
            for s,missing in [(plan('mafft','--auto','not-there.fa'),'not-there.fa'),(plan('busco','--manifest','not-there.tsv','-l','viridiplantae_odb12.2','-o','out'),'not-there.tsv')]:
                self.assertIn(missing,s['inputs'])
                self.assertEqual(inspect_plan([s],root)['status'],'blocked')
            b=plan('busco','-i','seqs','-l','./custom-lineage','-o','results')
            self.assertEqual(set(b['inputs']),{'seqs','./custom-lineage'})
            self.assertIn('results/busco_manifest.tsv',b['outputs'])
    def test_native_inputs_and_dependency(self):
        for s,names in [
            (plan('cdhit','-i','peps.fa','-o','cl','--assembly-map','id.tsv'),{'peps.fa','id.tsv'}),
            (plan('mmseqs','-i','x.fa','-o','prefix','--assembly-map','ids.tsv'),{'x.fa','ids.tsv'}),
            (plan('species-tree','--manifest','busco.tsv','-o','tree'),{'busco.tsv'}),
            (plan('orthofinder','-i','groups'),{'groups'}),
        ]:
            self.assertTrue(names.issubset(s['inputs']),(s,names))
    def test_external_common_file_forms_and_stdin(self):
        for tool,args,ins,outs in [
            ('mafft',['--add','extra.fa','--thread','2','aligned.fa'],['extra.fa','aligned.fa'],[]),
            ('mafft',['--auto','-'],[],[]),('trimal',['-in','input','-out','trim'],['input'],['trim']),
            ('iqtree',['-s','msa','-pre','tree'],['msa'],[]),
            ('FastTree',['-out','tree','msa'],['msa'],['tree']),
            ('hmmsearch',['--tblout','hits','model','peps'],['model','peps'],['hits']),
            ('hmmbuild',['--amino','profile','msa'],['msa'],['profile']),
            ('hmmscan',['--domtblout','hits','db','peps'],['db','peps'],['hits']),
            ('hmmpress',['profile'],['profile'],[]),('makeblastdb',['-in','peps','-out','prefix'],['peps'],[]),
            ('diamond',['makedb','--in','peps','--db','prot'],['peps'],[]),
            ('diamond',['blastp','-q','query','-o','hits','-d','db'],['query'],['hits']),
            ('MCScanX',['prefix'],['prefix.gff','prefix.blast'],['prefix.collinearity']),
            ('meme',['peps','-protein','-oc','meme_out'],['peps'],[])]:
            with self.subTest(tool=tool,args=args):
                s=plan(tool,*args);self.assertTrue(set(ins)<=set(s['inputs']),(s,ins));self.assertTrue(set(outs)<=set(s['outputs']),(s,outs))
                self.assertNotIn('-',s['inputs'])
    def test_known_outputs_and_nonfile_switch_values(self):
        s=plan('species-tree','--manifest','samples.tsv','-o','out')
        self.assertIn('out/05_astral/species_tree.treefile',s['outputs'])
        stopped=plan('species-tree','--manifest','samples.tsv','-o','out','--stop-after','align')
        self.assertNotIn('out/05_astral/species_tree.treefile',stopped['outputs'])
        self.assertIn('out/run_summary.json',stopped['outputs'])
        self.assertIn('out/wgdi_all_vs_all.anchors.tsv',plan('wgdi','--pep-dir','pep','--bed-dir','bed','-o','out')['outputs'])
        self.assertEqual(plan('FastTree','-seed','42')['inputs'],[])
        self.assertEqual(plan('mafft','--addprofile','more.fa','existing.fa')['inputs'],['more.fa','existing.fa'])
        self.assertIn('input.hmm',plan('hmmpress','-f','input.hmm')['inputs'])

    def test_results_path_and_model_share_bounded_stdout_access(self):
        with TemporaryDirectory() as d,TemporaryDirectory() as other:
            root=Path(d);out=root/'out file.fa';out.write_bytes(b'A'*9000)
            secret=Path(other)/'external';secret.write_text('must not disclose');(root/'outside').symlink_to(secret)
            captured=[];session=Session(root,lambda e,p:captured.append((e,p)),mode='api')
            session.result=dict(status='completed',steps=[dict(tool='mafft',status='completed',outputs=['outside'],stdout=out.name),dict(tool='mafft',status='failed',outputs=['not-ready'],stdout=None)],manifest='run.json')
            def last():return captured[-1][1]['item']['text']
            session.turn('/results "out file.fa"');self.assertIn('A'*8192,last());self.assertNotIn('A'*8193,last())
            for name in ('outside','not-ready','../external'):
                session.turn('/results '+name);self.assertNotIn('must not disclose',last());self.assertNotIn('A'*100,last())
            session.api = {"provider": "openai", "base_url": "https://example.test/v1", "api_key": ""}
            session.model = "fixture"
            calls=[]
            def endpoint(mode,messages,model,cancel,*,api=None):
                calls.append([dict(x) for x in messages]);return json.dumps({'action':'result','path':out.name} if len(calls)==1 else {'action':'reply','text':'done'})
            with patch('oggi.agents.llm.provider.completion',side_effect=endpoint):
                session.turn('Show the result')
            context=json.loads(calls[0][-1]['content']);self.assertEqual(context['available_outputs'],[out.name])
            self.assertIn('A'*8192,calls[1][-1]['content']);self.assertNotIn('A'*8193,calls[1][-1]['content'])
    def test_mafft_accepts_user_bound_names_and_deduplicates(self):
        s=plan('mafft','--add','addition.fa','before.fa',inputs=['before.fa'],stdout='after.fa')
        self.assertCountEqual(s['inputs'],['before.fa','addition.fa'])
