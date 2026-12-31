"""MMseqs CLI output and scratch-directory isolation."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.clustering import mmseqs


class MMseqsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.input = self.root / 'family.fa'
        self.input.write_text('>0001\nM\n>1\nM\n')
        self.sentinel = self.root / 'original.txt'
        self.sentinel.write_text('prior data')
        self.output = self.root / 'hits'
        self.work = None
        self.self_hit = '1\t1\t100\t1\t0\t0\t1\t1\t1\t1\t0\t100\n'
        self.hit = '0001\t1\t90.0\t1\t0\t0\t1\t1\t1\t1\t1e-30\t70\n'

    def invoke(self, mode, *flags, fail=False):
        def run(cmd, check):
            self.work = Path(cmd[5] if mode == 'easy-search' else cmd[4])
            self.assertEqual(self.work.parent, self.root)
            (self.work / 'scratch').write_text('work')
            if fail:
                raise subprocess.CalledProcessError(1, cmd)
            if mode == 'easy-search':
                Path(cmd[4]).write_text(self.self_hit + self.hit)
            else:
                Path(cmd[3] + '_cluster.tsv').write_text('0001\t0001\n0001\t1\n')

        argv = ['mmseqs', '-M', mode, '-i', str(self.input), '-o', str(self.output),
                '--tmp', str(self.root), *flags]
        with patch.object(sys, 'argv', argv), patch.object(mmseqs.shutil, 'which', return_value='mmseqs'), \
                patch.object(mmseqs.subprocess, 'run', side_effect=run):
            mmseqs.run_mmseqs_cli()

    def test_shared_parent_survives_both_cluster_modes(self):
        for mode in ('easy-cluster', 'easy-linclust'):
            with self.subTest(mode=mode):
                self.invoke(mode)
                self.assertFalse(self.work.exists())
                self.assertEqual(self.sentinel.read_text(), 'prior data')
                self.assertTrue(self.input.exists())
                self.assertIn('0001', self.output.with_suffix('.long.tsv').read_text())

    def test_search_publishes_only_requested_hits(self):
        self.invoke('easy-search')
        self.assertEqual(self.output.read_text(), self.hit)
        self.assertEqual(self.sentinel.read_text(), 'prior data')
        self.assertFalse(self.work.exists())
        self.invoke('easy-search', '--keep-self', '--keep-tmp')
        self.assertEqual(self.output.read_text(), self.self_hit + self.hit)
        self.assertTrue((self.work / 'scratch').is_file())

    def test_failed_search_preserves_prior_output_and_unrelated_files(self):
        self.output.write_text('old hits')
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke('easy-search', fail=True)
        self.assertEqual(self.output.read_text(), 'old hits')
        self.assertEqual(self.sentinel.read_text(), 'prior data')
        self.assertFalse(self.work.exists())

    def test_shared_identifier_in_distinct_proteomes_is_not_a_self_hit(self):
        target = self.root / 'target.fa'
        target.write_text('>1\nMPQ\n')
        self.invoke('easy-search', '--target', str(target))
        self.assertEqual(self.output.read_text(), self.self_hit + self.hit)
        self.invoke('easy-search', '--target', str(self.input))
        self.assertEqual(self.output.read_text(), self.hit)
        for path in (target, self.input):
            original = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'replace an input'):
                self.invoke('easy-search', '--target', str(target), '-o', str(path))
            self.assertEqual(path.read_bytes(), original)

    def test_empty_self_search_and_invalid_output(self):
        self.hit = ''
        self.invoke('easy-search')
        self.assertEqual(self.output.read_bytes(), b'')
        self.output.write_text('prior data')
        self.self_hit = self.self_hit.strip() + '\textra\n'
        with self.assertRaisesRegex(ValueError, '12 tab-separated columns'):
            self.invoke('easy-search')
        self.assertEqual(self.output.read_text(), 'prior data')
