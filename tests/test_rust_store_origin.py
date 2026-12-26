"""Store entry identity through desktop planning, replay and execution."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from oggi.agents.agents import checkpoint
from oggi.agents.agents.conversation import Session
from oggi.agents.agents.desktop_workflow import prepare, workflow_nodes
from oggi.agents.analysis_dag.plan import validate, display
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_tables import executable
from oggi.plugins.tbtools_map import records, step_origin


class StoreOrigin(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'list.txt').write_text('vol1/sample.txt\n')
        self.session = SimpleNamespace(steps=[], run_steps=[], workspace=self.root, snapshot=lambda: None)
        self.first = dict(row=97, code='P00312')
        self.second = dict(row=98, code='P00360')
        self.raw = dict(tool='ena-transfer', args=['--input','list.txt','--protocol','https','-o','report.zip'])
        self.data = dict(tool='ena-transfer', args=' '.join(self.raw['args']), tbtools=self.first)

    def test_full_catalog(self):
        count = 0
        for item in records():
            ref = {k: item[k] for k in ('row','code')}
            if item['command']:
                self.assertEqual(step_origin(item['command'], ref), dict(ref, name=item['name']))
                count += 1
            else:
                with self.assertRaises(ValueError):
                    step_origin('', ref)
        self.assertEqual(count, 101)

    def test_invalid(self):
        for ref in [None, True, {}, dict(self.first, row=97.0), dict(self.first,row=98),
                    dict(self.first, name='fake'), dict(self.first, args=[]),
                    dict(row=18,code='P00630'), dict(row=37,code='P00062')]:
            with self.assertRaises(ValueError):
                validate([dict(self.raw, tbtools=ref)])

    def test_legacy(self):
        plain = validate([self.raw])[0]
        self.assertNotIn('tbtools', plain)
        self.assertEqual(display(plain), display(validate([dict(self.raw,tbtools=self.first)])[0]))

    def test_preview(self):
        info = prepare(self.session, dict(self.data, request='preview'))
        self.assertEqual(info['request'], 'preview')
        self.assertEqual(info['origins'][0]['row'], 97)
        self.assertEqual(self.session.steps, [])
        self.assertIn('--protocol https', info['command'])

    def test_reject_bad_append(self):
        with self.assertRaises(ValueError):
            prepare(self.session, dict(self.data,args='--input missing.txt -o report.zip'),True)
        self.assertEqual(self.session.steps, [])

    def test_workflow(self):
        left = dict(self.data,id='left',parents=[],title='a',detail='a')
        right = dict(left,id='right',parents=['left'],tbtools=self.second,
                     args='--input list.txt -o second.zip')
        nodes = workflow_nodes([right,left])
        self.assertEqual([x['tbtools']['row'] for x in nodes],[97,98])
        self.assertEqual(workflow_nodes(nodes),nodes)
        with patch.object(checkpoint,'autosave'):
            prepare(self.session, dict(tool='workflow:custom',nodes=nodes),True)
        steps = self.session.steps
        self.assertEqual(validate(steps),steps)
        self.assertEqual([r['tbtools']['row'] for r in Session.planbox(self.session)['items']],[97,98])
        self.assertEqual(steps[0]['args'],self.raw['args'])

    def test_checkpoint(self):
        path = self.root / 'saved.json'
        path.write_text(json.dumps(dict(version=1,workspace=str(self.root.resolve()),history=[],
                                        steps=[dict(self.raw,tbtools=self.first)])))
        with patch.object(checkpoint,'_path',return_value=path):
            saved = checkpoint.read(self.root,'saved')
        self.assertEqual(saved['steps'][0]['tbtools']['name'],'Aspera for HTS Data TurboDL')

    @unittest.skipUnless(executable(), 'requires Rust')
    def test_record(self):
        with patch.object(checkpoint,'autosave'):
            prepare(self.session,self.data,True)
        path,result = execute(self.session.steps,self.root,Event(),lambda *_: None)
        self.assertEqual(result['status'],'completed')
        item = json.loads(path.read_text())['steps'][0]
        self.assertEqual(item['tbtools'],dict(self.first,name='Aspera for HTS Data TurboDL'))
        self.assertEqual(item['args'],self.raw['args'])
