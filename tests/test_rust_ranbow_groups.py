"""Offline collection of repeated identifiers across historical reports."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def item(key="a", label="x", n=1, tied=False):
    value = f"{key}\t{label}\t{n}\t0\t{n}\n"
    return (
        ">>>>\t"
        + value
        + (f">>>>\t{key}\tother\t{n}\t0\t{n}\n" if tied else "")
        + "++++\t"
        + value
    )


@unittest.skipUnless(executable(), "requires Rust")
class Groups(unittest.TestCase):
    def run_pair(self, a, b, *opts):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for name, parts in [("a", a), ("b", b)]:
                if parts is None:
                    continue
                with ZipFile(root / (name + ".zip"), "w") as z:
                    for i, s in enumerate(parts):
                        z.writestr(f"{i}/ranbow.single.eval", s)
            other = ["--other", str(root / "b.zip")] if b else []
            out = root / "out.zip"
            args = command_parser("ranbow-eval").parse_args(
                [
                    "--input",
                    str(root / "a.zip"),
                    *other,
                    "--group-ids",
                    *opts,
                    "-o",
                    str(out),
                ]
            )
            args.func(args)
            with ZipFile(out) as z:
                return {n: z.read(n).decode() for n in z.namelist()}

    def test_reorder(self):
        x, y = item(), item(label="y")
        z = self.run_pair([x, y + x], [y + x + x])
        self.assertIn("a\tsame\t3\t3\t3\t0\t0\t3", z["groups.tsv"])

    def test_shift(self):
        z = self.run_pair([item() * 3], [item() * 2])
        self.assertIn("a\tmultiplicity_changed\t3\t2\t2\t1\t0\t2", z["groups.tsv"])
        self.assertIn("3\t2\t-1", z["frequencies.tsv"])

    def test_labels(self):
        z = self.run_pair([item() * 2], [item() + item(label="y")])
        self.assertIn("labels_changed\t2\t2\t1\t1\t1\t1", z["groups.tsv"])

    def test_metrics(self):
        z = self.run_pair([item() * 2], [item() + item(n=2)])
        self.assertIn("metrics_changed\t2\t2\t1\t1\t1\t2", z["groups.tsv"])

    def test_tie(self):
        z = self.run_pair([item()], [item(tied=True)])
        self.assertIn("metrics_changed", z["groups.tsv"])

    def test_missing(self):
        z = self.run_pair([item()], [item("b")])
        self.assertIn("a\tfirst_only", z["groups.tsv"])
        self.assertIn("b\tsecond_only", z["groups.tsv"])

    def test_escape(self):
        z = self.run_pair([item("</script>")], [item()])
        self.assertEqual(z["index.html"].count("</script>"), 1)
        self.assertIn("</script>", z["groups.tsv"])

    def test_flags(self):
        for flag in ["--summary-only", "--by-shard"]:
            with self.assertRaises(SystemExit):
                self.run_pair([item()], [item()], flag)

    def test_needs_pair(self):
        with self.assertRaises(SystemExit):
            self.run_pair([item()], None)

    def test_legacy(self):
        with self.assertRaises(SystemExit):
            self.run_pair(["1 2\n"], [item()])


@unittest.skipUnless(executable(), "requires Rust")
class Reopen(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.parts("left", {"0": item(), "10": item(tied=True), "2": ""})
        self.b = self.parts("right", {"0": item(n=3), "1": "", "2": item()})

    def parts(self, name, parts):
        return self.save(name, {f"{k}/ranbow.single.eval": v for k, v in parts.items()})

    def save(self, name, entries):
        path = self.root / (name + ".zip")
        with ZipFile(path, "w") as z:
            for k, v in entries.items():
                z.writestr(k, v)
        return path

    def files(self, path):
        with ZipFile(path) as z:
            return {k: z.read(k) for k in z.namelist()}

    def execute(self, name, path, *opts):
        out = self.root / (name + ".zip")
        args = command_parser("ranbow-eval").parse_args(
            ["--input", str(path), "-o", str(out), *map(str, opts)]
        )
        args.func(args)
        return out

    def test_merged_pair(self):
        a, b = self.execute("a", self.a), self.execute("b", self.b)
        before = self.execute("orig", self.a, "--other", self.b, "--by-shard")
        after = self.execute("after", a, "--other", b, "--by-shard")
        self.assertEqual(self.files(before), self.files(after))
        self.assertEqual(self.files(a), self.files(self.execute("again", a)))

    def test_shard_presence(self):
        path = self.execute("ab", self.a, "--other", self.b, "--by-shard")
        files = self.files(path)
        rows = files["shards.tsv"].decode().splitlines()[1:]
        self.assertEqual(rows[::5], ["0\tboth\trecords\t1\t1\t0",
                                   "1\tsecond_only\trecords\t\t0\t",
                                   "2\tboth\trecords\t0\t1\t1",
                                   "10\tfirst_only\trecords\t1\t\t"])
        self.assertEqual(rows[1], "0\tboth\tmatches\t1\t3\t2")
        self.assertIn(b"shards.tsv", files["index.html"])

    def test_counts(self):
        raw = self.parts("counts", {"0": "2 1\n", "1": "", "10": "0 0\n"})
        merged = self.execute("merged", raw)
        self.assertEqual(self.files(merged), self.files(self.execute("again", merged)))
        totals = self.files(self.execute("diff", raw, "--other", merged, "--summary-only"))
        self.assertIn(b"10\tboth\tperfect\t0\t0\t0", totals["shards.tsv"])
        self.assertNotIn("changes.tsv", totals)

    def test_blocks(self):
        raw = self.parts("blocks", {"0": "454\na b\nillumina\nx (3,1)<--\n", "1": ""})
        merged = self.execute("merged", raw)
        self.assertEqual(self.files(merged), self.files(self.execute("again", merged)))

    def test_plain_input(self):
        raw = self.root / "result.sing"
        raw.write_text(item())
        merged = self.execute("merged", raw)
        self.assertEqual(self.files(merged), self.files(self.execute("again", merged)))
        with self.assertRaises(SystemExit):
            self.execute("invalid", merged, "--other", self.b, "--by-shard")

    def test_invalid_tables(self):
        saved = self.files(self.execute("merged", self.a))
        for key, old, new in [
            ("selected.tsv", b"10\t1", b"11\t1"),
            ("summary.tsv", b"10\tcandidates", b"0\tcandidates"),
            ("summary.tsv", b"all\ttotal\t2", b"all\ttotal\t3"),
            ("summary.tsv", b"0\tcandidates\t1", b"0\tcandidates\t999"),
            ("result.sing", b"1\t0\t1", b"2\t0\t2"),
        ]:
            changed = saved[key].replace(old, new)
            self.assertNotEqual(changed, saved[key])
            bad = self.save("changed", {**saved, key: changed})
            with self.assertRaises(SystemExit):
                self.execute("fail", bad)
            self.assertFalse((self.root / "fail.zip").exists())

    def test_incomplete(self):
        saved = self.files(self.execute("merged", self.a))
        del saved["summary.tsv"]
        with self.assertRaises(SystemExit):
            self.execute("invalid", self.save("missing", saved))

    def test_grouped_does_not_assume_stable_processors(self):
        path = self.execute("ab", self.a, "--other", self.b, "--group-ids")
        self.assertNotIn("shards.tsv", self.files(path))
