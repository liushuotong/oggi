"""Explicit InterPro links from local signature reports."""

import gzip
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "ENTRY_AC\tENTRY_TYPE\tENTRY_NAME\n"
FAMILY = "IPR000001\tFamily\tExample one\n"
DOMAIN = "IPR000002\tDomain\tFamily in name\n"


def scan(name="A", db="SMART", sig="SM1", ipr="IPR000001", start=1):
    return (
        f"{name}\tmd5\t20\t{db}\t{sig}\tLabel\t{start}\t10\t1\tT\tdate\t{ipr}\tTitle\n"
    )


@unittest.skipUnless(executable(), "requires Rust")
class Catalog(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.src = self.root / "scan.tsv"
        self.src.write_text(
            scan()
            + scan(start=4)
            + scan(db="Pfam", sig="pf1")
            + scan("B", ipr="IPR000002")
            + scan("C", ipr="-")
        )
        self.catalog = self.root / "entry.list"
        self.catalog.write_text(HEADER + FAMILY + DOMAIN)
        self.out = self.root / "out.zip"

    def call(self, tool="family-members", *flags):
        args = command_parser(tool).parse_args(
            [
                "--input",
                str(self.src),
                "--entry-list",
                str(self.catalog),
                *flags,
                "-o",
                str(self.out),
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def test_smart_view(self):
        self.src.write_text(self.src.read_text() + scan("D", "Pfam", "PF2"))
        report = self.call("interpro-table", "--architecture", "--evidence", "smart")
        self.assertIn("C\tsmart\tmatched", report["summary.tsv"])
        self.assertIn("D\tsmart\tsource_absent\t1\t0", report["selection.tsv"])
        self.assertNotIn("pfam", report["matches.tsv"])
        self.assertNotIn("D\t", report["summary.tsv"])

    def test_ipr_view(self):
        report = self.call("interpro-table", "--architecture", "--evidence", "ipr")
        self.assertIn("A\tIPR000001\t2\t2\t3\t10\t20", report["ipr-coverage.tsv"])
        self.assertIn("C\tipr\tno_explicit_link\t1\t0", report["selection.tsv"])
        self.assertNotIn("C\t", report["matches.tsv"])
        self.assertIn("A\tpfam\tpf1", report["matches.tsv"])

    def test_ipr_direct(self):
        self.src.write_text(scan(db="InterPro", sig="IPR000001", ipr="-"))
        report = self.call("interpro-table", "--architecture", "--evidence", "ipr")
        self.assertIn("A\tIPR000001\t1\t1\t1\t10\t20", report["ipr-coverage.tsv"])

    def test_ipr_conflict(self):
        self.src.write_text(scan(db="InterPro", sig="IPR000002"))
        self.reject("interpro-table", "--architecture", "--evidence", "ipr")

    def test_ipr_empty(self):
        self.src.write_text(scan(ipr="-"))
        report = self.call("interpro-table", "--architecture", "--evidence", "ipr")
        self.assertEqual(len(report["matches.tsv"].splitlines()), 1)
        self.assertIn("no_explicit_link", report["selection.tsv"])

    def test_ipr_requires_local(self):
        for opts in [[], ["--architecture", "--fetch", "--database", "smart"]]:
            args = command_parser("interpro-table").parse_args(
                [
                    "--input",
                    str(self.src),
                    "--evidence",
                    "smart",
                    *opts,
                    "-o",
                    str(self.out),
                ]
            )
            with self.assertRaisesRegex(SystemExit, "--evidence"):
                args.func(args)
            self.assertFalse(self.out.exists())

    def test_ipr_bundle_recheck(self):
        self.call("interpro-table", "--architecture")
        self.src = self.out.rename(self.root / "raw.zip")
        report = self.call("interpro-table", "--architecture", "--evidence", "smart")
        self.assertIn("A\tsmart\tmatched\t1\t2\t2", report["summary.tsv"])

    def test_ipr_view_invalid_excluded(self):
        self.src.write_text(scan() + scan(db="Pfam", sig="PF1", start=15))
        self.reject("interpro-table", "--architecture", "--evidence", "smart")

    def reject(self, *args):
        with self.assertRaises(SystemExit):
            self.call(*args)
        self.assertFalse(self.out.exists())

    def test_matrix(self):
        z = self.call("family-members", "--matrix")
        self.assertEqual(
            z["protein-matrix.tsv"].splitlines()[1:], ["A\t1", "B\t0", "C\tNA"]
        )
        self.assertIn("C\t\tno_ipr_link", z["proteins.tsv"])
        self.assertIn("A\t\t1", z["members.tsv"])
        self.assertNotIn("IPR000002", z["families.tsv"])

    def test_sources(self):
        z = self.call("interpro-table", "--architecture")
        self.assertEqual(z["integrated.tsv"].count("IPR000001"), 1)
        self.assertEqual(z["links.tsv"].count("IPR000001"), 2)
        self.assertIn("unintegrated", z["links.tsv"])
        self.assertNotIn("\tinterpro\t", z["coverage.tsv"])
        self.assertEqual(len(z["matches.tsv"].splitlines()), 6)

    def test_zip(self):
        z = self.call("interpro-table", "--architecture")
        self.src = self.out.rename(self.root / "annot.zip")
        b = self.call()
        for k in ("links.tsv", "integrated.tsv"):
            self.assertEqual(z[k], b[k])

    def test_unlinked(self):
        self.src.write_text(scan(ipr="-"))
        z = self.call("family-members", "--matrix")
        self.assertIn("no_ipr_link", z["proteins.tsv"])
        self.assertEqual(len(z["members.tsv"].splitlines()), 1)

    def test_unknown(self):
        self.catalog.write_text(HEADER + FAMILY)
        self.reject()

    def test_duplicate(self):
        self.catalog.write_text(HEADER + FAMILY + DOMAIN + FAMILY)
        self.reject("interpro-table", "--architecture")

    def test_invalid(self):
        for bad in [
            "",
            "IPR000001\tOther\tTest\n",
            "IPR001\tFamily\tTest\n",
            "IPR000001\tFamily\t\n",
        ]:
            self.catalog.write_text(HEADER + bad)
            self.reject()

    def test_headers(self):
        self.catalog.write_text("id\ttype\tname\n" + FAMILY + DOMAIN)
        self.reject()

    def test_gzip(self):
        self.catalog = self.root / "entry.list.gz"
        self.catalog.write_bytes(gzip.compress((HEADER + DOMAIN + FAMILY).encode()))
        self.assertIn("Example one", self.call()["families.tsv"])

    def test_conflict(self):
        self.src.write_text(scan(db="InterPro", sig="IPR000002"))
        self.reject()

    def test_options(self):
        self.reject("interpro-table")
        self.reject(
            "interpro-table", "--architecture", "--database", "smart", "--fetch"
        )

    def test_gene_map(self):
        path = self.root / "genes.tsv"
        path.write_text("id\tgene\nA\tX\nB\tX\nC\tY\n")
        z = self.call("family-members", "--gene-map", str(path), "--matrix")
        self.assertEqual(z["gene-matrix.tsv"].splitlines()[1:], ["X\t1", "Y\tNA"])


def json_report():
    def protein(id, entry):
        match = {
            "signature": {
                "accession": "SM1",
                "description": "Label",
                "signatureLibraryRelease": {"library": "SMART"},
                "entry": entry,
            },
            "locations": [
                {
                    "start": 2,
                    "end": 11,
                    "location-fragments": [
                        {"start": 9, "end": 11},
                        {"start": 2, "end": 4},
                    ],
                },
                {"start": 10, "end": 12},
            ],
        }
        return {"xref": [{"id": id}], "sequence": "XXXXXXXXXXXX", "matches": [match]}

    a = protein(
        "A", {"accession": "IPR000001", "type": "FAMILY", "description": "Example one"}
    )
    a["xref"].append({"id": "Alias"})
    b = protein(
        "B",
        {"accession": "IPR000002", "type": "DOMAIN", "description": "Family in name"},
    )
    return {
        "results": [
            a,
            b,
            protein("C", None),
            {"xref": [{"id": "D"}], "length": 13, "matches": []},
        ]
    }


@unittest.skipUnless(executable(), "requires Rust")
class JsonScan(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = json_report()
        self.entry = self.data["results"][0]["matches"][0]["signature"]["entry"]
        self.dictionary = self.root / "entry.list"
        self.dictionary.write_text(HEADER + FAMILY + DOMAIN)
        self.out = self.root / "out.zip"

    def run_json(self, tool, *args, compressed=False):
        path = self.root / ("scan.json.gz" if compressed else "scan.json")
        raw = json.dumps(self.data).encode()
        path.write_bytes(gzip.compress(raw) if compressed else raw)
        parsed = command_parser(tool).parse_args(
            ["--input", str(path), *args, "-o", str(self.out)]
        )
        parsed.func(parsed)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def replay(self, report, *flags):
        source = self.root / "report.zip"
        with ZipFile(source, "w") as z:
            for name, data in report.items():
                z.writestr(name, data)
        self.out.unlink(missing_ok=True)
        args = command_parser("family-members").parse_args(
            ["--input", str(source), "--matrix", *flags, "-o", str(self.out)]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def test_replay_complete(self):
        direct = self.run_json("family-members", "--matrix")
        self.out.unlink()
        report = self.run_json("interpro-table", "--architecture")
        self.assertEqual(direct, self.replay(report))

    def test_replay_filtered(self):
        report = self.run_json("interpro-table", "--architecture", "--evidence", "ipr")
        result = self.replay(report)
        self.assertEqual(
            result["protein-matrix.tsv"].splitlines()[1:],
            ["A\t1", "Alias\t1", "B\t0", "C\tNA", "D\tNA"],
        )
        self.assertEqual(result["source-selection.tsv"], report["selection.tsv"])
        self.assertIn("C\t\tno_explicit_link", result["proteins.tsv"])

    def test_replay_absence(self):
        report = self.run_json(
            "interpro-table", "--architecture", "--evidence", "smart"
        )
        result = self.replay(report)
        self.assertIn("D\t\tsource_absent", result["proteins.tsv"])
        self.assertIn("C\t\tno_ipr_link", result["proteins.tsv"])

    def test_replay_conflicting_dictionary(self):
        report = self.run_json("interpro-table", "--architecture")
        self.dictionary.write_text(HEADER + FAMILY.replace("Family", "Domain") + DOMAIN)
        with self.assertRaisesRegex(SystemExit, "Conflicting"):
            self.replay(report, "--entry-list", str(self.dictionary))
        self.assertFalse(self.out.exists())

    def test_replay_incomplete(self):
        report = self.run_json("interpro-table", "--architecture")
        for remove in ("links.tsv", "integrated.tsv"):
            with self.assertRaisesRegex(SystemExit, "Incomplete"):
                self.replay({k: v for k, v in report.items() if k != remove})
            self.assertFalse(self.out.exists())

    def test_replay_broken_links(self):
        report = self.run_json("interpro-table", "--architecture")
        report["links.tsv"] = report["links.tsv"].replace("SM1", "SM3")
        with self.assertRaisesRegex(SystemExit, "disagree"):
            self.replay(report)
        self.assertFalse(self.out.exists())

    def test_replay_wrong_id(self):
        report = self.run_json("interpro-table", "--architecture")
        report["integrated.tsv"] = report["integrated.tsv"].replace(
            "Alias\t", "NotThere\t"
        )
        with self.assertRaisesRegex(SystemExit, "disagree"):
            self.replay(report)

    def test_replay_invalid_selection(self):
        report = self.run_json("interpro-table", "--architecture", "--evidence", "ipr")
        lines = report["selection.tsv"].splitlines()
        for change in [
            lines + [lines[1]],
            lines[:1] + lines[2:],
            [lines[0], lines[1].replace("selected", "source_absent"), *lines[2:]],
        ]:
            with self.assertRaises(SystemExit):
                self.replay({**report, "selection.tsv": "\n".join(change) + "\n"})
            self.assertFalse(self.out.exists())

    def test_replay_all_omitted(self):
        report = self.run_json("interpro-table", "--architecture", "--evidence", "ipr")
        for key in ["matches.tsv", "summary.tsv", "integrated.tsv", "links.tsv"]:
            report[key] = report[key].splitlines()[0] + "\n"
        report["selection.tsv"] = (
            report["selection.tsv"].splitlines()[0]
            + "\nX\tipr\tno_explicit_link\t2\t0\n"
        )
        with self.assertRaisesRegex(SystemExit, "not present"):
            self.replay(report, "--family", "IPR000001")
        panel = self.root / "panel.txt"
        panel.write_text("IPR000001\n")
        result = self.replay(report, "--family-list", str(panel))
        self.assertEqual(result["protein-matrix.tsv"].splitlines()[1:], ["X\tNA"])
        self.assertEqual(len(result["members.tsv"].splitlines()), 1)

    def test_replay_filtered_gene_map(self):
        report = self.run_json("interpro-table", "--architecture", "--evidence", "ipr")
        genes = self.root / "genes.tsv"
        genes.write_text("id\tgene\nA\tG1\nAlias\tG1\nB\tG2\nC\tG3\nD\tG3\n")
        result = self.replay(report, "--gene-map", str(genes))
        self.assertIn("G3\tNA", result["gene-matrix.tsv"])

    def test_json_architecture(self):
        z = self.run_json("interpro-table", "--architecture", compressed=True)
        self.assertIn("A\tsmart\tmatched\t1\t2\t3", z["summary.tsv"])
        self.assertIn("A\tsmart\tmatched\t12\t7\t", z["coverage.tsv"])
        self.assertIn("D\tinterproscan\tno_match\t0\t0\t0", z["summary.tsv"])
        self.assertIn("Alias\tIPR000001\tfamily", z["integrated.tsv"])
        self.assertNotIn("XXXXXXXXXXXX", "".join(z.values()))

    def test_json_family(self):
        z = self.run_json("family-members", "--matrix")
        self.assertEqual(
            z["protein-matrix.tsv"].splitlines()[1:],
            ["A\t1", "Alias\t1", "B\t0", "C\tNA", "D\tNA"],
        )
        self.assertIn("C\tsmart\tSM1\t\t\tunintegrated", z["links.tsv"])

    def test_json_flat(self):
        path = self.root / "raw.json"
        path.write_text(json.dumps(self.data))
        out = self.root / "flat.tsv"
        args = command_parser("interpro-table").parse_args(
            ["--input", str(path), "-o", str(out)]
        )
        args.func(args)
        self.assertEqual(len(out.read_text().splitlines()), 13)
        self.assertIn("A\tsmart\tSM1\t2\t4\tIPR000001\tExample one", out.read_text())

    def test_json_external_type(self):
        del self.entry["type"]
        with self.assertRaises(SystemExit):
            self.run_json("family-members")
        z = self.run_json(
            "family-members",
            "--entry-list",
            str(self.dictionary),
            "--matrix",
            compressed=True,
        )
        self.assertIn("Alias\t1", z["protein-matrix.tsv"])

    def test_json_type_conflict(self):
        self.entry["type"] = "DOMAIN"
        with self.assertRaisesRegex(SystemExit, "Conflicting entry type"):
            self.run_json(
                "interpro-table", "--architecture", "--entry-list", str(self.dictionary)
            )
        self.assertFalse(self.out.exists())

    def test_json_fragments(self):
        loc = self.data["results"][0]["matches"][0]["locations"][0]
        for first, last in [(0, 4), (2, 9), (2, 1), (3, 4)]:
            loc["location-fragments"][1] = {"start": first, "end": last}
            with self.subTest(first=first, last=last), self.assertRaises(SystemExit):
                self.run_json("interpro-table", "--architecture")
            self.assertFalse(self.out.exists())

    def test_json_inconsistent(self):
        for key, value in [
            ("xref", []),
            ("xref", [{"id": "B"}]),
            ("length", 15),
            ("matches", None),
            ("sequence", ""),
        ]:
            self.data = json_report()
            self.data["results"][0][key] = value
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.run_json("family-members")
            self.assertFalse(self.out.exists())

    def test_json_unknown_type(self):
        self.entry["type"] = "not_a_category"
        with self.assertRaises(SystemExit):
            self.run_json("family-members")
        self.assertFalse(self.out.exists())
