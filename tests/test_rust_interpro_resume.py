"""Isolated HTTP response fixtures for error recovery and offline report replay."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
import test_rust_formats as fixtures

PAGE = fixtures.Formats.page
FIRST = PAGE(count=2, nxt="https://www.ebi.ac.uk/interpro/api/entry/smart/protein/uniprot/P00533/?cursor=test")
SECOND = PAGE(entry="SM00456", count=2)
NONE = "printf '\\n204'"
BOTH = "P00533\nP69905\n"


class Resume(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "ids.txt"
        self.out = self.root / "out.zip"
        self.prior = self.root / "old.zip"
        self.client = self.root / "curl"
        self.log = self.root / "calls"

    def invoke(self, ids, *flags, script=None, db="smart"):
        self.src.write_text(ids)
        self.out.unlink(missing_ok=True)
        self.log.unlink(missing_ok=True)
        self.client.write_text('#!/bin/sh\nset -eu\nfor url do :; done\necho "$url" >> "$(dirname "$0")/calls"\n'
                               + (script or "exit 1") + "\n")
        self.client.chmod(0o700)
        args = command_parser("interpro-table").parse_args([
            "--input", str(self.src), "--database", db, *flags, "-o", str(self.out),
            *(["--fetch"] if script else []),
        ])
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(self.client)):
            args.func(args)
        with ZipFile(self.out) as z:
            return {name:z.read(name) for name in z.namelist()}

    def save(self, data):
        with ZipFile(self.prior, "w") as z:
            for name, raw in data.items():
                z.writestr(name, raw)

    def replay(self, ids, *flags, **kwargs):
        return self.invoke(ids, "--resume-report", str(self.prior), *flags, **kwargs)

    def test_offline_pages(self):
        original = self.invoke("P00533", script=f'case "$url" in *cursor=*) {SECOND};; *) {FIRST};; esac')
        self.save(original)
        new = self.replay("p00533\nP00533", "--architecture")
        self.assertFalse(self.log.exists())
        for name, data in original.items():
            self.assertEqual(new[name], data)
        self.assertIn("architecture.html", new)
        self.assertNotIn("retry.txt", new)

    def test_partial_page_is_discarded(self):
        script = f'case "$url" in *cursor=*) exit 7;; *P00533*) {FIRST};; *) {NONE};; esac'
        part = self.invoke(BOTH, "--keep-completed", "--architecture", script=script)
        self.assertEqual(part["retry.txt"], b"P00533\n")
        self.assertIn(b"request_failed", part["lookup.tsv"])
        self.assertIn(b"no_match", part["summary.tsv"])
        self.assertNotIn(b"P00533", part["summary.tsv"] + part["matches.tsv"] + part["annotations.tsv"])
        self.assertFalse(any(n.startswith("responses/") for n in part))
        self.save(part)
        new = self.replay(BOTH, "--keep-completed", script=PAGE())
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertIn("P00533", self.log.read_text())
        self.assertNotIn("retry.txt", new)
        self.assertEqual(new["lookup.tsv"].count(b"complete"), 2)

    def test_invalid_cache_stops_before_network(self):
        original = self.invoke("P00533", script=PAGE())
        for key in ["summary.tsv", "annotations.tsv", "matches.tsv", "responses/P00533-1.json",
                    "responses/P00533-2.json"]:
            self.save({**original,key:b"invalid"})
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.replay(BOTH, "--keep-completed", script=NONE)
            self.assertFalse(self.log.exists())
            self.assertFalse(self.out.exists())

    def test_source_mismatch(self):
        self.save(self.invoke("P00533", script=PAGE()))
        with self.assertRaisesRegex(SystemExit, "Wrong database"):
            self.replay(BOTH, db="interpro", script=NONE)
        self.assertFalse(self.log.exists())

    def test_missing_offline_and_subset(self):
        self.save(self.invoke("P00533", script=PAGE()))
        with self.assertRaisesRegex(SystemExit, "No cached"):
            self.replay(BOTH)
        new = self.replay(BOTH, "--keep-completed")
        self.assertEqual(new["retry.txt"], b"P69905\n")
        self.assertIn(b"not_cached", new["lookup.tsv"])
        self.save(self.replay(BOTH, script=NONE))
        new = self.replay("P69905")
        self.assertNotIn(b"P00533", new["summary.tsv"])
        self.assertFalse(any(n.startswith("responses/") for n in new))

    def test_rate_limit(self):
        self.save(self.invoke("P00533", script=PAGE()))
        new = self.replay(BOTH+"Q99999", "--keep-completed", script="printf '\\n429'")
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertIn(b"rate_limited", new["lookup.tsv"])
        self.assertIn(b"not_attempted", new["lookup.tsv"])
        self.assertEqual(new["retry.txt"], b"P69905\nQ99999\n")

    def test_invalid_reply_and_empty(self):
        with self.assertRaisesRegex(SystemExit, "No complete"):
            self.invoke("P00533", "--keep-completed", script="exit 7")
        self.assertFalse(self.out.exists())
        self.save(self.invoke("P00533", script=PAGE()))
        new = self.replay(BOTH, "--keep-completed", script="printf 'bad\\n200'")
        self.assertIn(b"invalid_response", new["lookup.tsv"])

    def test_local_option_conflicts(self):
        with self.assertRaises(SystemExit):
            self.invoke("P00533", "--keep-completed", db="local")
        self.save(self.invoke("P00533", script=NONE))
        for flags in (["--entry-list", str(self.src)], ["--evidence","ipr"], ["--report-batch"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.replay(BOTH, "--architecture", *flags)

    def partial_query(self):
        self.save(self.invoke("P00533", db="interpro", script=NONE))
        return self.replay(BOTH, "--keep-completed", db="interpro")

    def families(self, data, mapping=None):
        self.save(data)
        dest = self.root / "members.zip"
        dest.unlink(missing_ok=True)
        target = self.root / "targets.txt"
        target.write_text("IPR000001\n")
        opts = ["--input", str(self.prior), "--family-list", str(target), "-o", str(dest)]
        if mapping:
            table = self.root / "map.tsv"
            table.write_text("id\tgene\n" + mapping)
            opts.extend(["--gene-map", str(table)])
        args = command_parser("family-members").parse_args(opts)
        args.func(args)
        with ZipFile(dest) as z:
            return {name: z.read(name) for name in z.namelist()}

    def test_pending_vs_no_match(self):
        data = self.partial_query()
        result = self.families(data, "P00533\tA\nP69905\tB\n")
        self.assertEqual(result["retry.txt"], b"P69905\n")
        self.assertEqual(result["lookup.tsv"], data["lookup.tsv"])
        self.assertIn(b"P00533\t0\nP69905\tNA\n", result["protein-matrix.tsv"])
        self.assertIn(b"A\t0\nB\tNA\n", result["gene-matrix.tsv"])
        self.assertIn(b"P69905\tB\tlookup_not_cached\t\t\n", result["proteins.tsv"])
        self.assertIn(b"B\t1\t0\t1\tunavailable", result["gene-coverage.tsv"])

    def test_pending_mixed_gene(self):
        result = self.families(self.partial_query(), "P00533\tA\nP69905\tA\n")
        self.assertIn(b"A\t2\t1\t1\tpartial", result["gene-coverage.tsv"])
        self.assertIn(b"A\t0\n", result["gene-matrix.tsv"])

    def test_pending_failure_reasons(self):
        data = self.partial_query()
        for reason in (b"request_failed", b"invalid_response", b"not_attempted",
                       b"rate_limited", b"response_limit"):
            result = self.families({**data, "lookup.tsv": data["lookup.tsv"].replace(b"not_cached", reason)})
            self.assertIn(b"lookup_" + reason, result["evidence.tsv"])

    def test_pending_inconsistent(self):
        data = self.partial_query()
        log = data["lookup.tsv"]
        for change in [log.replace(b"interpro", b"smart"), log.replace(b"not_cached", b"complete"),
                       log.replace(b"cache\tcomplete", b"none\tnot_cached"),
                       log.replace(b"not_cached", b"unsupported"), log + log.splitlines(True)[1],
                       log.splitlines(True)[0]+log.splitlines(True)[2]]:
            with self.subTest(log=change), self.assertRaises(SystemExit):
                self.families({**data, "lookup.tsv": change})
            self.assertFalse((self.root / "members.zip").exists())

    def test_pending_retry_tampering(self):
        data = self.partial_query()
        for key in ("lookup.tsv", "retry.txt"):
            with self.assertRaises(SystemExit):
                self.families({k: v for k, v in data.items() if k != key})
        self.save({**data, "retry.txt": b"P00533\n"})
        with self.assertRaisesRegex(SystemExit, "Retry list"):
            self.replay(BOTH, db="interpro", script=NONE)
        self.assertFalse(self.log.exists())

    def test_pending_recovered(self):
        self.save(self.partial_query())
        data = self.replay(BOTH, db="interpro", script=NONE)
        result = self.families(data)
        self.assertNotIn("retry.txt", result)
        self.assertIn(b"P69905\t0\n", result["protein-matrix.tsv"])

    def test_pending_incomplete_mapping(self):
        with self.assertRaisesRegex(SystemExit, "Incomplete protein"):
            self.families(self.partial_query(), "P00533\tA\n")

    def smart_partial(self):
        self.save(self.invoke("P00533", script=NONE))
        return self.replay(BOTH, "--keep-completed")

    def merged(self, first, second=None, *flags):
        self.save(first)
        dest = self.root / "merged.zip"
        dest.unlink(missing_ok=True)
        opts = ["--input", str(self.prior), "--architecture", *flags, "-o", str(dest)]
        if second is not None:
            other = self.root / "other.zip"
            with ZipFile(other, "w") as z:
                for name, raw in second.items():
                    z.writestr(name, raw)
            opts.extend(["--compare-report", str(other)])
        args = command_parser("interpro-table").parse_args(opts)
        args.func(args)
        with ZipFile(dest) as z:
            return {name: z.read(name) for name in z.namelist()}

    def test_two_missing_sources(self):
        a, b = self.partial_query(), self.smart_partial()
        b["lookup.tsv"] = b["lookup.tsv"].replace(b"not_cached", b"rate_limited")
        out = self.merged(a, b)
        self.assertEqual(out, self.merged(b, a))
        self.assertEqual(out, self.merged(out))
        self.assertEqual(out["pending-lookups.tsv"], b"id\tdatabase\tstatus\nP69905\tinterpro\tnot_cached\nP69905\tsmart\trate_limited\n")
        for name in ("retry-interpro.txt", "retry-smart.txt"):
            self.assertEqual(out[name], b"P69905\n")
            self.assertIn(name.encode(), out["architecture.html"])
        result = self.families(out)
        self.assertIn(b"P69905\tNA\n", result["protein-matrix.tsv"])
        self.assertIn(b"lookup_pending", result["proteins.tsv"])

    def test_one_completed_source(self):
        a = self.invoke(BOTH, db="interpro", script=NONE)
        out = self.merged(a, self.smart_partial())
        self.assertNotIn("retry-interpro.txt", out)
        self.assertEqual(out["retry-smart.txt"], b"P69905\n")
        self.assertIn(b"P69905\t0\n", self.families(out)["protein-matrix.tsv"])

    def test_merged_integrity(self):
        out = self.merged(self.partial_query(), self.smart_partial())
        log = out["pending-lookups.tsv"]
        for changes in [{"retry-smart.txt": b"P00533\n"}, {"retry.txt": b"P69905\n"},
                        {"pending-lookups.tsv": log + log.splitlines(True)[1]},
                        {"pending-lookups.tsv": log.replace(b"not_cached", b"complete")},
                        {"pending-lookups.tsv": log.replace(b"P69905", b"P00533"),
                         "retry-smart.txt": b"P00533\n", "retry-interpro.txt": b"P00533\n"}]:
            for check in (self.merged, self.families):
                with self.subTest(changes=changes, check=check), self.assertRaises(SystemExit):
                    check({**out, **changes})

    def test_mixed_missing_manifest(self):
        out = self.merged(self.partial_query())
        for name in ["pending-lookups.tsv", "retry-interpro.txt"]:
            with self.assertRaises(SystemExit):
                self.merged({k:v for k,v in out.items() if k != name})

    def test_source_retry_disagrees(self):
        with self.assertRaises(SystemExit):
            self.merged({**self.partial_query(), "retry.txt": b"P00533\n"}, self.smart_partial())

    def test_merged_complete(self):
        out = self.merged(self.invoke(BOTH, db="interpro", script=NONE), self.invoke(BOTH, script=NONE))
        self.assertNotIn("pending-lookups.tsv", out)
        self.assertNotIn(b'id="pending"', out["architecture.html"])
