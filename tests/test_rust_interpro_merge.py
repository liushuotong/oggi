"""Merge completed accession batches and validate both sources before fetch."""
import unittest
from zipfile import ZipFile
import test_rust_interpro_resume as fixture


class MergeLookup(unittest.TestCase):
    setUp = fixture.Resume.setUp
    invoke = fixture.Resume.invoke
    save = fixture.Resume.save
    replay = fixture.Resume.replay

    def pair(self, second=fixture.NONE, ids="P69905"):
        self.save(self.invoke("P00533", script=fixture.PAGE()))
        self.invoke(ids, script=second)
        self.retry = self.root / "retry.zip"
        self.out.rename(self.retry)

    def merge(self, ids=fixture.BOTH, *flags, script=None):
        return self.replay(ids, "--retry-report", str(self.retry), *flags, script=script)

    def test_merge(self):
        self.pair()
        output = self.merge(fixture.BOTH, "--architecture")
        self.assertFalse(self.log.exists())
        self.assertIn(b"P00533\tsmart\tcache\tcomplete", output["lookup.tsv"])
        self.assertIn(b"P69905\tsmart\tretry\tcomplete", output["lookup.tsv"])
        self.assertIn(b"P69905\tsmart\tno_match", output["summary.tsv"])
        self.assertIn("architecture.html", output)
        self.assertNotIn("retry.txt", output)
        self.save(output)
        new = self.replay(fixture.BOTH, "--architecture")
        for name in output.keys() - {"lookup.tsv"}:
            self.assertEqual(new[name], output[name])

    def test_duplicate(self):
        self.pair(fixture.PAGE(), "P00533")
        output = self.merge("P00533", script=fixture.NONE)
        self.assertIn(b"both", output["lookup.tsv"])
        self.assertFalse(self.log.exists())
        self.assertEqual(len(output["summary.tsv"].splitlines()), 2)

    def test_conflict(self):
        for script in (fixture.NONE, fixture.PAGE(end=8)):
            self.pair(script, "P00533")
            with self.assertRaisesRegex(SystemExit, "Conflicting"):
                self.merge(fixture.BOTH, "--keep-completed", script=fixture.NONE)
            self.assertFalse(self.log.exists())
            self.assertFalse(self.out.exists())

    def test_only_missing(self):
        self.pair()
        extra = fixture.BOTH + "Q99999\n"
        offline = self.merge(extra, "--keep-completed")
        self.assertEqual(offline["retry.txt"], b"Q99999\n")
        filled = self.merge(extra, script=fixture.NONE)
        self.assertNotIn("retry.txt", filled)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertIn("Q99999", self.log.read_text())

    def test_wrong_input(self):
        self.pair()
        with self.assertRaisesRegex(SystemExit, "No requested"):
            self.merge("P00533")
        with self.assertRaisesRegex(SystemExit, "separate ZIP"):
            self.replay(fixture.BOTH, "--retry-report", str(self.prior))
        with self.assertRaisesRegex(SystemExit, "separate ZIP"):
            self.invoke(fixture.BOTH, "--retry-report", str(self.retry), script=fixture.NONE)
        self.assertFalse(self.log.exists())

    def test_corrupt_supplement(self):
        self.pair()
        with ZipFile(self.retry, "a") as z:
            z.writestr("responses/P69905-2.json", "{}")
        with self.assertRaisesRegex(SystemExit, "unexpected cached page"):
            self.merge(script=fixture.NONE)
        self.assertFalse(self.log.exists())
