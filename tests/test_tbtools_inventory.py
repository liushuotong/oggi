"""Check the pinned public inventory without requiring any plugin runtime."""

import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path


class Inventory(unittest.TestCase):
    def test_snapshot(self):
        path = Path(__file__).resolve().parents[1] / "docs/tbtools-plugins.md"
        rows = [
            line[2:-2].split(" | ")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith(("| store:", "| oggi:"))
        ]
        self.assertEqual(len(rows), 114)
        self.assertEqual(len({row[0] for row in rows}), 114)
        for row in rows:
            self.assertEqual(len(row), 11, row)
            self.assertTrue(all(cell.strip() for cell in row), row)
            self.assertIn(row[8], {"blocked", "done", "excluded"})
            self.assertNotEqual(row[9], "—")
        links = {r[0]: r[-1] for r in rows}
        self.assertEqual({key for key, link in links.items() if link == "—"},
                         {f"store:{i}" for i in (20, 22, 37, 72, 73, 74)})
        for key, link in links.items():
            if link != "—":
                pr = 4 if key.startswith("oggi:") else 5
                self.assertEqual(link, f"[#{pr}](https://github.com/liushuotong/oggi/pull/{pr})")
        store = [r[:3] for r in rows if r[0].startswith("store:")]
        self.assertEqual(
            Counter(r[2] for r in store),
            {
                "Basic": 2,
                "Data Analyses": 20,
                "Data Visualization": 12,
                "Sequence Analyses": 47,
                "Text or Table Manipulation": 10,
                "Misc": 16,
            },
        )
        # Only the pinned store key, ID/name and category participate in the hash.
        payload = json.dumps(
            sorted(store, key=lambda r: int(r[0][6:])), ensure_ascii=False
        )
        self.assertEqual(
            hashlib.sha256(payload.encode()).hexdigest(),
            "b2bc73d9e7d5951251e31e297ab9fa69ab1010e3ee04a51a92e7456b11890b52",
        )
        self.assertEqual(
            {r[1] for r in rows if r[2] == "Bridge"},
            {
                "TableTools.transpose",
                "TableTools.melt",
                "TableTools.castLongToWide",
                "tbtools-heatmap",
            },
        )
        self.assertEqual(
            {r[1] for r in rows if r[2] == "Add-on"},
            {"Plant GO Slim", "KEGG KO Counts", "BUSCO Review"},
        )
