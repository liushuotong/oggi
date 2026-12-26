import io
import json
import unittest
from collections import Counter
from contextlib import redirect_stdout

from oggi.agents.tools.categories import catalog
from oggi.agents.tools.registry import describe
from oggi.cli import _dispatch
from oggi.plugins.tbtools_map import records, search


class StoreMapTests(unittest.TestCase):
    def test_routes(self):
        rows = records()
        self.assertEqual(len(rows), 107)
        self.assertEqual(len({r["row"] for r in rows}), 107)
        self.assertEqual(
            Counter(r["scope"] for r in rows),
            {
                "核心或已接入": 86,
                "辅助": 1,
                "未接入": 6,
                "部分": 10,
                "其他": 2,
                "稳定性待验证": 2,
            },
        )
        tools = {i["name"] for g in catalog() for i in g["tools"]}
        for r in rows:
            if r["scope"] == "未接入":
                self.assertFalse(r["command"])
                self.assertNotIn("help tool=", describe(f"tbtools:#{r['row']}"))
            else:
                self.assertIn(r["command"], tools)

    def test_collision(self):
        for code, ids in [("p00640", [21, 84]), ("P00512", [71, 94])]:
            self.assertEqual([r["row"] for r in search(code)], ids)
            self.assertIn("Multiple matches", describe("tbtools:" + code))

    def test_shared(self):
        self.assertEqual([r["row"] for r in search("ena-transfer")], [97, 98])
        for row in (97, 98):
            self.assertIn("Transfer stability unverified", describe(f"tbtools:#{row}"))
        self.assertIn("help tool=gfa-view", describe("tbtools:himt toolkit"))
        self.assertFalse(search("#2x"))
        self.assertFalse(search("..."))

    def test_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            _dispatch(["tbtools-map", "P00491", "--json"])
        self.assertEqual(json.loads(out.getvalue())[0]["command"], "slides-export")

    def test_shared_presets(self):
        presets = {r["row"]: r["preset"] for r in records() if r["preset"]}
        self.assertEqual(set(presets), {8, 13, 35, 48, 70, 71, 97, 98})
        self.assertEqual(presets[8]["batch"], "both")
        self.assertTrue(presets[13]["deseq2"])
        self.assertTrue(presets[71]["ends"])
        self.assertNotIn("ends", presets[70])
        self.assertFalse(
            any(x.get("fetch") or x.get("resolve-runs") for x in presets.values())
        )

    def test_help_presets(self):
        self.assertIn("--architecture --evidence smart", describe("tbtools:P00060"))
        self.assertIn("--architecture --evidence ipr", describe("tbtools:P00290"))
        self.assertNotIn("--ends", describe("tbtools:#94"))
