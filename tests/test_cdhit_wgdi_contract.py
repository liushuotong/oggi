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
