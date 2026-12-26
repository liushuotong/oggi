"""Topology of existing GFA links, including parallel records and loops."""
import csv
import io
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from oggi import command_parser


def parts(n, edges, skip_node=None, skip_link=None):
    adj = [set() for _ in range(n)]
    for i, (a,b) in enumerate(edges):
        if i != skip_link and skip_node not in (a,b):
            adj[a].add(b)
            adj[b].add(a)
    remain = set(range(n)) - {skip_node}
    result = []
    while remain:
        group = {remain.pop()}
        stack = list(group)
        while stack:
            new = adj[stack.pop()] & remain
            remain -= new
            group.update(new)
            stack.extend(new)
        result.append(group)
    return result


class Topology(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_view(self, n, edges, *extra, audit=True):
        src = self.root / "network.gfa"
        dest = self.root / "result.zip"
        dest.unlink(missing_ok=True)
        src.write_text("".join(f"S\t{i}\t*\tLN:i:10\n" for i in range(n))
                       + "".join(f"L\t{a}\t+\t{b}\t-\t0M\n" for a,b in edges))
        args = command_parser("gfa-view").parse_args(
            ["--input", str(src), "-o", str(dest), *extra] + (["--topology"] if audit else []))
        args.func(args)
        with ZipFile(dest) as z:
            self.files = z.namelist()
            self.page = z.read("index.html").decode()
            return {k: list(csv.DictReader(io.StringIO(z.read(k).decode()), delimiter="\t"))
                    for k in self.files if k.endswith(".tsv")}

    def check_graph(self, n, edges):
        data = self.run_view(n, edges)
        base = parts(n, edges)
        groups = data["topology.tsv"]
        self.assertEqual(len(groups), len(base))
        self.assertEqual(sum(int(g["cycle_rank"]) for g in groups), len(edges)-n+len(base))
        self.assertEqual(len(data["topology-nodes.tsv"]), n)
        self.assertEqual(len(data["topology-links.tsv"]), len(edges))
        for i, row in enumerate(data["topology-nodes.tsv"]):
            k = len(parts(n,edges,skip_node=i)) - len(base) + 1
            self.assertEqual(int(row["parts_after_removal"]), k)
            self.assertEqual(row["articulation"], str(k > 1).lower())
        for i, row in enumerate(data["topology-links.tsv"]):
            split = parts(n, edges, skip_link=i)
            bridge = len(split) > len(base)
            self.assertEqual(row["bridge"], str(bridge).lower())
            if bridge:
                sizes = sorted(len(s) for s in split if s.intersection(edges[i]))
                self.assertEqual([int(row["smaller_side"]),int(row["larger_side"])], sizes)
            else:
                self.assertFalse(row["smaller_side"] or row["larger_side"])

    def test_multigraph(self):
        self.check_graph(8, [(0,1),(1,0),(0,0),(1,2),(2,3),(2,4),(5,6)])

    def test_star_root(self):
        self.check_graph(7, [(0,i) for i in range(1,7)])

    def test_disconnected(self):
        self.check_graph(4, [])

    def test_random_removal(self):
        rng = Random(169)
        for _ in range(30):
            n = rng.randint(1,20)
            self.check_graph(n, [(rng.randrange(n),rng.randrange(n)) for _ in range(rng.randrange(42))])

    def test_long_chain(self):
        data = self.run_view(5000, [(i,i+1) for i in range(4999)])
        self.assertEqual(data["topology.tsv"][0]["bridges"], "4999")
        self.assertEqual(data["topology.tsv"][0]["articulations"], "4998")

    def test_default_and_paths(self):
        self.run_view(3, [(0,1)], audit=False)
        self.assertNotIn("topology.tsv", self.files)
        self.run_view(3, [(0,1)], "--paths")
        self.assertIn("paths.html", self.files)
        self.assertIn("topology.tsv", self.files)

    def test_compare(self):
        ref = self.root / "ref.gfa"
        ref.write_text("S\tx\t*\tLN:i:10\n")
        paf = self.root / "pair.paf"
        paf.write_text("0\t10\t0\t10\t+\tx\t10\t0\t10\t10\t10\t60\n")
        data = self.run_view(2, [(0,1)], "--reference", str(ref), "--alignments", str(paf))
        self.assertEqual(data["reference/topology.tsv"][0]["bridges"], "0")
        self.assertEqual(data["topology.tsv"][0]["bridges"], "1")

    def test_fai_only(self):
        src = self.root / "sample.fai"
        src.write_text("a\t3\t3\t3\t4\n")
        args = command_parser("gfa-view").parse_args(
            ["--input", str(src), "--topology", "-o", str(self.root / "out.zip")])
        with self.assertRaisesRegex(SystemExit, "GFA graph"):
            args.func(args)
