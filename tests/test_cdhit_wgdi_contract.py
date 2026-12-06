"""External tool argument contracts, with no third-party executable required."""
import configparser
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oggi.clustering import cdhit
from oggi.synteny import wgdi


class CDHitFlags(unittest.TestCase):
    def command(self, **options):
        with patch.object(cdhit.subprocess, 'run') as invoked:
            cdhit.cdhit('in.fa', 'out', verbose=False, **options)
        return invoked.call_args.args[0]

    def test_default_leaves_absolute_unmatched_limit_at_cd_hit_default(self):
        cmd = self.command()
        self.assertNotIn('-u', cmd)
        self.assertNotIn('-U', cmd)

    def test_absolute_limit_is_integer_not_fraction(self):
        args = cdhit.build_parser().parse_args(['-i', 'in', '-o', 'out', '-U', '8'])
        cmd = self.command(U=args.U)
        self.assertEqual(cmd[cmd.index('-U') + 1], '8')

    def test_legacy_fraction_caps_each_sequence_without_relaxing_stricter_limits(self):
        cmd = self.command(u=0.5, uL=0.25, uS=1.0)
        self.assertEqual((cmd[cmd.index('-uL')+1], cmd[cmd.index('-uS')+1]), ('0.25', '0.5'))
        self.assertNotIn('-u', cmd)


class WgdiConfiguration(unittest.TestCase):
    def test_pairwise_config_matches_query_and_subject_gene_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name in ('A', 'B'):
                (d / (name + '.pep')).write_text('>' + name + '1\nMPEPTIDE\n')
                (d / (name + '.bed')).write_text('chr1\t0\t24\t' + name + '1\t0\t+\n')
            def check_config(conf, verbose):
                parser = configparser.ConfigParser()
                parser.read(conf)
                data = parser['collinearity']
                # run_pair_diamond searches the second proteome against the first.
                self.assertTrue(data.getboolean('blast_reverse'))
                self.assertNotIn('over_gap', data)
                Path(data['savefile']).write_text('# Alignment 1: score=100 pvalue=0.01 N=1 chr1&chr1 plus\nA1 1 B1 1 1\n')
            with patch.object(wgdi, 'run_pair_diamond') as diamond, patch.object(wgdi, 'run_wgdi_icl', side_effect=check_config):
                anchors = wgdi.run_all_vs_all(str(d), str(d), str(d/'out'), verbose=False)
            self.assertEqual([Path(p).name for p in diamond.call_args.args[:2]], ['A.pep', 'B.pep'])
            self.assertEqual(anchors[['assembly_1','gene_1','assembly_2','gene_2']].values.tolist(), [['A','A1','B','B1']])

    def test_does_not_send_string_gap_threshold_to_wgdi_075(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'wgdi.conf'
            wgdi.write_wgdi_conf(path, 'a','b','c','d','hits','result')
            p = configparser.ConfigParser(); p.read(path)
            self.assertNotIn('over_gap', p['collinearity'])
