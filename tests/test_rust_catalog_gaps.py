"""Offline catalog reconciliation never dispatches a command from a TSV."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from oggi import command_parser
from oggi.plugins.tbtools_map import SOURCE


class CatalogGaps(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with SOURCE.open(encoding="utf-8-sig") as f:
            self.table = list(csv.reader(f, delimiter="\t"))
        self.by = {int(r[0]): r for r in self.table[1:]}

    def check(self, html=False):
        src = self.root / "input.tsv"
        with src.open("w") as f:
            csv.writer(f, delimiter="\t").writerows(self.table)
        dst = self.root / ("out.html" if html else "out.tsv")
        args = command_parser("plugin-status").parse_args(
            ["--input", str(src), "--catalog-gaps", "-o", str(dst)]
        )
        args.func(args)
        if html:
            return dst.read_text()
        with dst.open() as f:
            return {int(r["原行"]): r for r in csv.DictReader(f, delimiter="\t")}

    def test_snapshot(self):
        data = self.check()
        self.assertEqual(set(data), {20, 22, 37, 72, 73, 74})
        self.assertTrue(
            all(
                r["清单比对"] == "一致" and r["注册情况"] == "未接入"
                for r in data.values()
            )
        )
        self.assertIn("注册缺口 6 项 · 清单差异 0 项", self.check(True))

    def test_identity_and_missing(self):
        self.by[21][2] = "<script>oops</script>"
        self.table.remove(self.by[35])
        self.table.append(["999", "P00640", "new", "other", "fake", ""])
        self.by[20][4] = "plugin-status"
        data = self.check()
        self.assertEqual(data[20]["注册情况"], "未接入")
        self.assertEqual(data[20]["清单比对"], "命令变化")
        self.assertEqual(data[21]["清单比对"], "编号或名称变化")
        self.assertNotIn(84, data)
        self.assertEqual(data[35]["清单比对"], "清单缺行")
        self.assertEqual(data[999]["清单比对"], "仅清单有")
        html = self.check(True)
        self.assertNotIn("<script>oops", html)
        self.assertIn("&lt;script&gt;", html)

    def test_duplicate(self):
        self.table.append(self.by[20])
        with self.assertRaisesRegex(SystemExit, "Duplicate store line"):
            self.check()

    def test_reorder(self):
        self.table[1:] = reversed(self.table[1:])
        self.assertEqual(list(self.check()), [20, 22, 37, 72, 73, 74])
