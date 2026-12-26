"""Compare offline XML projections with equivalent synthetic JSON metadata."""

import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable
from test_rust_ipr_catalog import json_report

NS = "https://ftp.ebi.ac.uk/pub/software/unix/iprscan/5/schemas"


def xml_report(data):
    root = ET.Element("protein-matches", xmlns=NS)
    for row in data["results"]:
        p = ET.SubElement(root, "protein")
        ET.SubElement(p, "sequence").text = row.get("sequence") or "X" * row["length"]
        for ref in row["xref"]:
            ET.SubElement(p, "xref", id=ref["id"])
        matches = ET.SubElement(p, "matches")
        for hit in row["matches"]:
            m = ET.SubElement(matches, "hmmer3-match")
            sig = hit["signature"]
            s = ET.SubElement(
                m, "signature", ac=sig["accession"], desc=sig["description"]
            )
            if entry := sig.get("entry"):
                ET.SubElement(
                    s,
                    "entry",
                    ac=entry["accession"],
                    type=entry["type"],
                    desc=entry["description"],
                )
            ET.SubElement(
                s,
                "signature-library-release",
                library=sig["signatureLibraryRelease"]["library"],
            )
            locs = ET.SubElement(m, "locations")
            for rowloc in hit["locations"]:
                loc = ET.SubElement(
                    locs,
                    "hmmer3-location",
                    start=str(rowloc["start"]),
                    end=str(rowloc["end"]),
                )
                if parts := rowloc.get("location-fragments"):
                    fragments = ET.SubElement(loc, "location-fragments")
                    for part in parts:
                        ET.SubElement(
                            fragments,
                            "hmmer3-location-fragment",
                            start=str(part["start"]),
                            end=str(part["end"]),
                        )
    return ET.tostring(root, encoding="unicode")


@unittest.skipUnless(executable(), "requires Rust")
class XmlScan(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.data = json_report()
        self.xml = xml_report(self.data)

    def call(self, content, *flags, ext="xml", tool="interpro-table", flat=False):
        src = self.root / ("report." + ext)
        src.write_bytes(content if isinstance(content, bytes) else content.encode())
        out = self.root / ("out.tsv" if flat else "out.zip")
        args = command_parser(tool).parse_args(
            ["--input", str(src), *flags, "-o", str(out)]
        )
        args.func(args)
        raw = out.read_bytes()
        out.unlink()
        if flat:
            return raw
        with ZipFile(io.BytesIO(raw)) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_equivalent_views(self):
        for view in ["all", "smart", "ipr"]:
            flags = ["--architecture", "--evidence", view]
            self.assertEqual(
                self.call(self.xml, *flags),
                self.call(json.dumps(self.data), *flags, ext="json"),
            )

    def test_family_matrix(self):
        opts = {"tool": "family-members"}
        self.assertEqual(
            self.call(self.xml, "--matrix", **opts),
            self.call(json.dumps(self.data), "--matrix", ext="json", **opts),
        )

    def test_flat_gzip(self):
        self.assertEqual(
            self.call(gzip.compress(self.xml.encode()), ext="xml.gz", flat=True),
            self.call(json.dumps(self.data), ext="json", flat=True),
        )

    def test_namespaces(self):
        ref = self.call(self.xml, "--architecture")
        self.assertEqual(
            self.call(ET.tostring(ET.fromstring(self.xml)), "--architecture"), ref
        )
        self.assertEqual(
            self.call(self.xml.replace(f' xmlns="{NS}"', ""), "--architecture"), ref
        )

    def test_mixed_archive(self):
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("a.xml.gz", gzip.compress(self.xml.encode()))
            z.writestr("b.json", json.dumps(self.data))
        files = self.call(
            buf.getvalue(),
            "--architecture",
            "--report-batch",
            "--entry-matrix",
            ext="zip",
        )
        self.assertEqual(files["R0001/summary.tsv"], files["R0002/summary.tsv"])
        self.assertNotIn(b"XXXXXXXXXXXX", b"".join(files.values()))

    def test_escape_and_sequence(self):
        data = self.xml.replace("Label", "AT&amp;T &lt;title&gt;").replace(
            "XXXXXXXXXXXX</sequence>", "XX\nXXXXXXXXXX</sequence>"
        )
        files = self.call(data, "--architecture")
        self.assertIn(b"AT&T <title>", files["annotations.tsv"])
        self.assertNotIn(b"XXXXXXXXXX", b"".join(files.values()))

    def reject(self, text):
        with self.assertRaises(SystemExit):
            self.call(text, "--architecture")
        self.assertFalse((self.root / "out.zip").exists())

    def test_structure_rejected(self):
        for s in [
            self.xml[:-3],
            self.xml + self.xml,
            self.xml.replace(NS, "urn:other"),
            self.xml.replace("matches>", "unknown>"),
            "<!DOCTYPE x>" + self.xml,
            self.xml.replace("<matches />", ""),
        ]:
            with self.subTest(case=s[:80]):
                self.reject(s)

    def test_invalid_coordinates(self):
        for old, new in [
            ('end="12"', 'end="13"'),
            ('start="9"', 'start="4"'),
            ('start="2"', 'start="0"'),
            ('id="B"', 'id="A"'),
        ]:
            self.reject(self.xml.replace(old, new))

    def test_ambiguous_fields(self):
        for field in [
            "<sequence>XXXXXXXXXXXX</sequence>",
            '<signature-library-release library="SMART" />',
            "<matches />",
        ]:
            self.assertIn(field, self.xml)
            self.reject(self.xml.replace(field, field + field))
