"""Native form dependencies must be derived from declared file fields only."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class LinkedForms(unittest.TestCase):
    def build(self, steps, linked=True):
        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / 'steps.tsv', Path(tmp) / 'flow.json'
            with src.open('w', newline='') as f:
                w = csv.writer(f, delimiter='\t')
                w.writerow(['step', 'flag', 'label', 'default'])
                for i, fields in enumerate(steps, 1):
                    for key, value in fields.items():
                        w.writerow([i, '--' + key, key, value])
            cmd = ['--input', str(src), '--program', ','.join(['#21'] * len(steps)),
                   '--oggi-form', '-o', str(dst)]
            if linked:
                cmd.append('--link-files')
            args = command_parser('form-builder').parse_args(cmd)
            args.func(args)
            return json.loads(dst.read_text())

    def branches(self):
        return [dict(input='a.zip', output='x.zip'), dict(input='b.zip', output='y.zip'),
                {'input': 'x.zip', 'merge-quality': 'y.zip', 'output': 'combined.zip',
                 'recheck-report': 'true'}]

    def test_join(self):
        flow = self.build(self.branches())
        self.assertEqual((flow['version'], flow['routing']), (2, 'file-paths'))
        self.assertEqual([s['origin']['row'] for s in flow['steps']], [21] * 3)

    def test_split(self):
        steps = self.branches()
        steps[1]['input'] = 'x.zip'
        self.assertEqual(len(self.build(steps)['steps']), 3)

    def test_requires_opt_in(self):
        with self.assertRaises(SystemExit):
            self.build(self.branches(), False)

    def test_secondary_only(self):
        steps = self.branches()[1:]
        self.assertEqual(len(self.build(steps)['steps']), 2)

    def test_single(self):
        with self.assertRaises(SystemExit):
            self.build(self.branches()[:1])

    def test_disconnected(self):
        with self.assertRaises(SystemExit):
            self.build(self.branches()[:2])

    def test_self_or_forward(self):
        for name in ['x.zip', 'y.zip', 'combined.zip']:
            steps = self.branches()
            steps[0]['input'] = name
            with self.assertRaises(SystemExit):
                self.build(steps)

    def test_duplicate_output(self):
        steps = self.branches()
        steps[-1]['output'] = 'x.zip'
        with self.assertRaises(SystemExit):
            self.build(steps)
