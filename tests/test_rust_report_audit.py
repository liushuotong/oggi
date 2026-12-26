"""Aggregate checks on synthetic historical reports, including unavailable values."""

import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from test_rust_fimo_collection import FIRST
from test_rust_ipr_catalog import scan
from test_rust_review_details import examples

from oggi import command_parser

IDS = (18, 35, 48, 49, 75, 76, 77, 84)


def samples(root):
    cases = examples(root)
    with ZipFile(root / "reports.zip", "w") as z:
        z.writestr("a.tsv", scan() + scan("B", db="Pfam", ipr="-"))
        z.writestr("b.tsv", scan("C", db="Pfam"))
    with ZipFile(root / "logs.zip", "a") as z:
        z.writestr("empty.tsv", FIRST.splitlines()[0] + "\n")
    with (root / "families.tsv").open("a") as f:
        f.write("A\tIPR000001\tfamily\tA\n")
    with (root / "graph.gfa").open("a") as f:
        f.write("S\tC\t*\n")
    p = root / "spans.paf"
    p.write_text(
        p.read_text().replace("\t42\t", "\t255\t", 1).replace("\t42\t", "\t0\t")
    )
    return {
        i: (cases[i][0], cases[i][1], (cases[i][2] + " --report-audit").strip())
        for i in IDS
    }


def extract(data):
    return list(
        csv.DictReader(StringIO(data["report-audit.tsv"].decode()), delimiter="\t")
    )


class Audit(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cases = samples(self.root)
        self.count = 0

    def invoke(self, i, opts=None):
        cmd, name, flags = self.cases[i]
        args = (opts if opts is not None else flags).split()
        if "--catalog" in args:
            args[args.index("--catalog") + 1] = str(self.root / "test.meme")
        self.count += 1
        out = self.root / f"{self.count}.zip"
        parsed = command_parser(cmd).parse_args(
            ["--input", str(self.root / name), *args, "-o", str(out)]
        )
        parsed.func(parsed)
        with ZipFile(out) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_outputs(self):
        for i in IDS:
            with self.subTest(row=i):
                actual = self.invoke(i)
                old = self.invoke(i, self.cases[i][2].replace("--report-audit", ""))
                expected = {"report-audit.tsv", "report-audit.html"}
                if i == 84:
                    expected.update({"graph-audit.tsv", "graph-audit.html"})
                if i in (35, 48):
                    expected.update({"identifier-audit.tsv", "identifier-audit.html"})
                self.assertEqual(set(actual) - set(old), expected)
                self.assertIn(b'href="report-audit.tsv"', actual["report-audit.html"])
                for k in old:
                    self.assertEqual(old[k], actual[k], k)
                combined = self.invoke(i, self.cases[i][2] + " --review-details")
                self.assertEqual(
                    actual["report-audit.tsv"], combined["report-audit.tsv"]
                )
                self.assertIn(
                    b'href="review-details.tsv"', combined["review-details.html"]
                )

    def test_shards(self):
        r = extract(self.invoke(18))[0]
        self.assertEqual((r["tied"], r["totals_match"]), ("1", "true"))
        with ZipFile(self.root / "shards.zip", "w") as z:
            z.writestr("1/ranbow.single.eval", "0 0\n1 3\n")
        r = extract(self.invoke(18))[0]
        self.assertEqual(
            (r["zero_total"], r["tie_fraction_known"], r["mismatch_fraction"]),
            ("1", "", "0.75"),
        )

    def test_selection(self):
        smart = extract(self.invoke(35))
        ipr = extract(self.invoke(48))
        self.assertEqual(smart[0]["source_absent"], "1")
        self.assertEqual(smart[1]["selected_fraction_known"], "")
        self.assertEqual(ipr[0]["no_explicit_link"], "1")
        self.assertEqual(ipr[1]["selected_fraction_known"], "1.0")
        for i in (35, 48):
            self.assertEqual(
                extract(self.invoke(i, self.cases[i][2].replace("--entry-matrix", ""))),
                extract(self.invoke(i)),
            )

    def test_family_and_aliases(self):
        r = extract(self.invoke(49))[0]
        self.assertEqual(
            (r["members"], r["extra_rows"], r["unmapped_members"]), ("1", "1", "1")
        )
        by = {r["source"]: r for r in extract(self.invoke(75))}
        self.assertEqual(by["A"]["catalog_state"], "ambiguous")
        self.assertEqual(by["A"]["targets"], "2")
        self.assertEqual(by["unknown"]["catalog_state"], "absent")

    def test_q_values(self):
        a, b, c = extract(self.invoke(76))
        self.assertEqual((a["q_missing"], a["repeated_name_rows"]), ("1", "1"))
        self.assertEqual(b["q_fraction"], "0.0")
        self.assertEqual(c["q_fraction"], "")
        self.assertEqual({r["totals_match"] for r in [a, b, c]}, {"true"})

    def test_unknowns(self):
        a, b = extract(self.invoke(77))
        self.assertEqual((a["mapq_unavailable"], a["mean_known_mapq"]), ("1", ""))
        self.assertEqual((b["mapq_zero"], b["mean_known_mapq"]), ("1", "0.0"))
        a, b = extract(self.invoke(84))
        self.assertEqual(a["median_bp"], "15.0")
        self.assertEqual((b["unknown"], b["median_bp"]), ("1", ""))

    def test_bad_modes(self):
        for i in (35, 48, 76, 77, 84):
            with (
                self.subTest(row=i),
                self.assertRaisesRegex(SystemExit, "report-audit"),
            ):
                self.invoke(i, "--report-audit")
        with self.assertRaisesRegex(SystemExit, "report-audit"):
            self.invoke(35, "--report-audit --architecture --report-batch")

    def audit_labels(self, i, flags=None):
        data = self.invoke(i, flags)
        return {
            row["id"]: row
            for row in csv.DictReader(
                StringIO(data["identifier-audit.tsv"].decode()), delimiter="\t"
            )
        }

    def test_same_label_across_reports(self):
        with ZipFile(self.root / "reports.zip", "w") as z:
            z.writestr("a.tsv", scan() + scan("B", db="Pfam", ipr="-"))
            z.writestr(
                "b.tsv", scan("A", db="Pfam", ipr="-") + scan("B", db="Pfam", ipr="-")
            )
            z.writestr("c.tsv", scan("A") + scan("a"))
        for i, key in [(35, "source_absent_reports"), (48, "unlinked_reports")]:
            rows = self.audit_labels(i)
            self.assertEqual(set(rows), {"A", "B", "a"})
            self.assertEqual(rows["A"]["selected_reports"], "R0001,R0003")
            self.assertEqual(rows["A"][key], "R0002")
            self.assertEqual(rows["A"]["status_varies"], "true")
            self.assertEqual(rows["A"]["known"], "2")
            self.assertEqual(rows["B"]["selected_fraction_known"], "")
            self.assertEqual(rows["B"]["status_varies"], "false")
            self.assertEqual(rows["a"]["not_listed"], "2")

    def test_unlisted_is_not_missing_source(self):
        for i in (35, 48):
            rows = self.audit_labels(i)
            self.assertEqual(rows["A"]["not_listed"], "1")
            self.assertEqual(rows["A"]["source_absent"], "0")
            self.assertEqual(rows["A"]["no_explicit_link"], "0")
            self.assertEqual(rows["A"]["reported_no_match"], "0")
            self.assertEqual(rows["A"]["status_varies"], "false")
            self.assertEqual(
                rows,
                self.audit_labels(i, self.cases[i][2].replace("--entry-matrix", "")),
            )

    def test_archive_order_independent(self):
        rows = self.audit_labels(35)
        with ZipFile(self.root / "reports.zip", "w") as z:
            z.writestr("b.tsv", scan("C", db="Pfam"))
            z.writestr("a.tsv", scan() + scan("B", db="Pfam", ipr="-"))
        self.assertEqual(rows, self.audit_labels(35))

    def check_components(self, text, other=None):
        (self.root / "graph.gfa").write_text(text)
        flags = self.cases[84][2]
        if other:
            ref = self.root / "other.gfa"
            ref.write_text(other)
            pairs = self.root / "pair.paf"
            pairs.write_text("A\t8\t0\t8\t+\tA\t8\t0\t8\t8\t8\t60\n")
            flags += f" --reference {ref} --alignments {pairs}"
        data = self.invoke(84, flags)
        rows = list(
            csv.DictReader(StringIO(data["graph-audit.tsv"].decode()), delimiter="\t")
        )
        self.assertTrue(rows)
        self.assertTrue(all(r["all_ok"] == "true" for r in rows))
        return rows

    def test_parallel_loops(self):
        first, second = self.check_components(
            "S\tA\t*\nS\tB\t*\nS\tC\t*\n"
            "L\tA\t+\tB\t-\t0M\nL\tB\t+\tA\t-\t0M\n"
            "L\tA\t+\tA\t+\t0M\nL\tA\t-\tA\t-\t0M\n"
        )
        self.assertEqual(
            [
                first[k]
                for k in (
                    "links",
                    "degree_sum",
                    "self_loops",
                    "extra_parallel_links",
                    "cycle_rank",
                )
            ],
            ["4", "8", "2", "2", "3"],
        )
        self.assertEqual(
            (second["segments"], second["degree_sum"], second["cycle_rank"]),
            ("1", "0", "0"),
        )

    def test_independent_graphs(self):
        a, b = self.check_components(
            "S\tA\t*\tLN:i:8\n", "S\tA\t*\tLN:i:8\nL\tA\t+\tA\t-\t0M\n"
        )
        self.assertEqual((a["graph"], a["links"]), ("input", "0"))
        self.assertEqual((b["graph"], b["links"]), ("reference", "1"))

    def test_no_links(self):
        rows = self.check_components("S\tA\t*\nS\tB\t*\tLN:i:15\n")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["degree_sum"] == "0" for r in rows))
