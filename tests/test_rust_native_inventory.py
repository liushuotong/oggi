"""Public non-Pro inventory contracts for issue #2."""

from collections import Counter
import contextlib
import io
import json
import unittest

from oggi.cli import _dispatch
from oggi.plugins.native_inventory import manifests


class NativeInventory(unittest.TestCase):
    def query(self, key):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            _dispatch(["tbtools-map", "--manifest", key])
        return json.loads(out.getvalue())

    def test_scope_and_schema(self):
        rows = list(manifests())
        self.assertEqual(len(rows), 107)
        self.assertEqual(len({m["id"] for m in rows}), len(rows))
        self.assertEqual(sum(bool(m["command"]) for m in rows), 101)
        self.assertEqual(Counter(m["batch"] for m in rows),
                         {"native": 63, "external": 21, "network": 12, "r": 5, "blocked": 6})
        self.assertEqual(len({m["command"] for m in rows if m["command"]}), 97)
        self.assertEqual({m["id"] for m in rows if not m["command"]},
                         {f"store:{i}" for i in (20, 22, 37, 72, 73, 74)})
        for item in rows:
            self.assertTrue(item["reason"])
            self.assertEqual(bool(item["pr"]), bool(item["command"]))
            if item["command"]:
                self.assertTrue(item["parameters"], item["id"])
            else:
                self.assertEqual(item["status"], "blocked")
            if item["id"].startswith("store:"):
                self.assertLess(int(item["id"].split(":")[1]), 111)

    def test_duplicate_store_code_and_pro_exclusion(self):
        self.assertEqual(
            [r["id"] for r in self.query("P00640")], ["store:21", "store:84"]
        )
        self.assertEqual(self.query("#35")[0]["command"], "interpro-table")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.query("#111")
