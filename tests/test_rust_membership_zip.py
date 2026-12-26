"""Offline interoperability of set reports."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class MembershipArchive(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "sets.tsv"
        self.src.write_text("set\titem\nA\tx\nA\ty\nB\tx\nB\tz\n中\tz\n中\tx\n中\tx\n")
        self.keep = self.root / "keep.txt"
        self.keep.write_text("\ufeff中\r\nA\r\n")
        self.i = 0

    def run_tool(self, src, *flags, overlap=False, pairs=False):
        self.i += 1
        path = self.root / (str(self.i) + (".tsv" if pairs else ".zip"))
        name = "set-overlap" if overlap else "set-similarity"
        args = ["--input", str(src), "-o", str(path), *map(str, flags)]
        if not (pairs or overlap):
            args.append("--cluster-sets")
        opt = command_parser(name).parse_args(args)
        opt.func(opt)
        return path

    def files(self, path):
        with ZipFile(path) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_bidirectional(self):
        cluster = self.run_tool(self.src)
        overlap = self.run_tool(cluster, "--interactive", overlap=True)
        self.assertEqual(self.files(overlap), self.files(self.run_tool(self.src, "--interactive", overlap=True)))
        self.assertEqual(self.files(cluster), self.files(self.run_tool(overlap)))

    def test_pairs(self):
        self.assertEqual(self.run_tool(self.run_tool(self.src), pairs=True).read_bytes(),
                         self.run_tool(self.src, pairs=True).read_bytes())

    def test_recluster(self):
        sub = self.run_tool(self.run_tool(self.src), "--project-groups", self.keep)
        self.assertEqual(self.files(sub), self.files(self.run_tool(self.src, "--project-groups", self.keep)))
        self.assertIn(b"1\t2\t3", self.files(sub)["spectrum.tsv"])
        self.assertIn("venn.svg", self.files(self.run_tool(sub, overlap=True)))

    def test_invalid_groups(self):
        for value in ("A", "B\nA\nB", "B\nmissing", ""):
            self.keep.write_text(value)
            with self.assertRaises(SystemExit):
                self.run_tool(self.src, "--project-groups", self.keep)

    def test_static_report(self):
        report = self.run_tool(self.src, overlap=True)
        with self.assertRaises(SystemExit):
            self.run_tool(report)

    def corrupt(self, files, key, payload):
        path = self.root / "bad.ZIP"
        with ZipFile(path, "w") as z:
            for k, v in {**files, key: payload}.items():
                z.writestr(k, v)
        with self.assertRaises(SystemExit):
            self.run_tool(path)
        self.assertFalse((self.root / f"{self.i}.zip").exists())

    def test_cluster_tables(self):
        files = self.files(self.run_tool(self.src))
        for key in ("groups.tsv", "patterns.tsv", "members.tsv", "spectrum.tsv"):
            self.corrupt(files, key, files[key].splitlines(True)[0])
            self.corrupt(files, key, files[key] + files[key].splitlines(True)[1])

    def test_wrong_counts(self):
        files = self.files(self.run_tool(self.src, "--interactive", overlap=True))
        self.corrupt(files, "intersections.tsv", files["intersections.tsv"].replace(b"\t1\n", b"\t9\n"))
        self.corrupt(files, "members.tsv", files["members.tsv"] + b"B\tx\n")

    def test_unsafe_path(self):
        files = self.files(self.run_tool(self.src, "--interactive", overlap=True))
        self.corrupt(files, "../x", b"bad")

    def test_no_archived_markup(self):
        files = self.files(self.run_tool(self.src))
        path = self.root / "edited.zip"
        with ZipFile(path, "w") as z:
            for key, data in files.items():
                z.writestr(key, b"untrusted-html" if key == "index.html" else data)
        self.assertEqual(self.files(self.run_tool(path)), files)

    def test_128_groups(self):
        self.src.write_text("set\titem\n" + "".join(f"g{i}\tx\n" for i in range(128)))
        report = self.run_tool(self.src)
        self.assertEqual(self.files(report), self.files(self.run_tool(report)))

    def test_legacy_cluster_recomputes_curve(self):
        files = self.files(self.run_tool(self.src))
        old = self.root / "legacy.zip"
        with ZipFile(old, "w") as z:
            for key, data in files.items():
                if key != "accumulation.tsv":
                    z.writestr(key, data)
        self.assertEqual(files, self.files(self.run_tool(old)))

    def test_curve_mismatch(self):
        files = self.files(self.run_tool(self.src))
        self.corrupt(files, "accumulation.tsv", files["accumulation.tsv"][:-5])

    def test_curve_recomputed_after_subset(self):
        files = self.files(self.run_tool(self.run_tool(self.src), "--project-groups", self.keep))
        self.assertEqual(files["accumulation.tsv"].decode().splitlines()[1:], [
            "1\t2.000000000000\t2.000000000000", "2\t3.000000000000\t1.000000000000"
        ])
