"""Public ENA directory routing with local stand-ins for both transports."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser


DOC = "databases/ena/doc/a"
READ = "vol1/project/a"
HEADER = "public_ftp\tpublic_bytes\tpublic_md5\n"
META = "\t4\tfe01ce2a7fbac8fafaed7c982a04e229\n"
BOTH = HEADER + DOC + META + READ + META


class PublicFiles(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "list.tsv"
        self.out = self.root / "out.zip"
        self.files = self.root / "files.zip"

    def run_list(self, text, *options):
        self.src.write_text(text)
        self.out.unlink(missing_ok=True)
        args = command_parser("ena-transfer").parse_args([
            "--input", str(self.src), "--file-group", "public", *options, "-o", str(self.out)
        ])
        args.func(args)
        with ZipFile(self.out) as z:
            return {n:z.read(n) for n in z.namelist()}

    def test_url_forms(self):
        lines = [DOC, "/pub/"+DOC, "ftp.ebi.ac.uk/pub/"+DOC, "https://ftp.ebi.ac.uk/pub/"+DOC,
                 "ftp://ftp.ebi.ac.uk/pub/"+DOC, "fasp.ebi.ac.uk:"+DOC, "fasp-ebi@fasp.ebi.ac.uk:/"+DOC,
                 READ, "era-fasp@fasp.sra.ebi.ac.uk:"+READ, "https://ftp.sra.ebi.ac.uk/"+READ]
        raw = self.run_list("\n".join(lines))["manifest.tsv"].decode().splitlines()
        self.assertEqual([line.split("\t")[0] for line in raw[1:]], [DOC, READ])

    def test_no_cross_host_or_outside_path(self):
        for path in ["ftp.sra.ebi.ac.uk/"+DOC, "fasp.ebi.ac.uk:"+READ, "ftp.ebi.ac.uk/pub/"+READ,
                     "databases/ena/../other", "https://ftp.ebi.ac.uk/pub/databases/ena/",
                     "ftp.ebi.ac.uk.evil/pub/"+DOC, "https://x@ftp.ebi.ac.uk/pub/"+DOC,
                     "https://ftp.ebi.ac.uk/pub/"+DOC+"?x", "ftp.ebi.ac.uk/pub/databases/other/a",
                     "fasp.ebi.ac.uk:databases/ena/%2e%2e/x", "https://"+DOC, "vol1//a"]:
            with self.subTest(path=path), self.assertRaises(SystemExit):
                self.run_list(path)
            self.assertFalse(self.out.exists())

    def test_conflicting_columns(self):
        with self.assertRaisesRegex(SystemExit, "Conflicting ENA paths"):
            self.run_list("public_ftp\tpublic_aspera\n"+DOC+"\t"+READ)

    def test_separate_catalog(self):
        with self.assertRaises(SystemExit):
            self.run_list(DOC, "--file-group", "fastq")
        with self.assertRaises(SystemExit):
            self.run_list(DOC, "--resolve-runs")

    def test_audit_retry_and_reopen(self):
        with ZipFile(self.files, "w") as z:
            z.writestr("client/"+READ, b"demo")
        data = self.run_list(BOTH, "--import-downloads", str(self.files), "--audit-downloads")
        self.assertEqual(data["retry.tsv"].decode(), HEADER+"ftp.ebi.ac.uk/pub/"+DOC+META)
        result = self.run_list(data["retry.tsv"].decode())
        self.assertIn(DOC.encode(), result["manifest.tsv"])
        result = self.run_list(BOTH, "--import-downloads", str(self.files))
        self.assertEqual(result["retry.tsv"], data["retry.tsv"])

    def test_ambiguous_basename(self):
        for path in ["client/a", "client/databases/ena/other/a"]:
            with ZipFile(self.files, "w") as z:
                z.writestr(path, b"demo")
            with self.assertRaises(SystemExit):
                self.run_list(BOTH, "--import-downloads", str(self.files))

    def test_import_and_reuse(self):
        with ZipFile(self.files, "w") as z:
            z.writestr("client/pub/"+DOC, b"demo")
            z.writestr("client/"+READ, b"demo")
        self.run_list(BOTH, "--import-downloads", str(self.files))
        self.out.replace(self.files)
        data = self.run_list(BOTH, "--reuse", str(self.files))
        self.assertEqual(data["manifest.tsv"].count(b"reused"), 2)
        self.assertEqual(data["00001-a"], data["00002-a"])

    def test_transport_routing(self):
        for method, expected in [
            ("aspera", ["fasp-ebi@fasp.ebi.ac.uk:"+DOC, "era-fasp@fasp.sra.ebi.ac.uk:"+READ]),
            ("https", ["https://ftp.ebi.ac.uk/pub/"+DOC, "https://ftp.sra.ebi.ac.uk/"+READ]),
        ]:
            client = self.root / method
            client.write_text('#!/bin/sh\nset -eu\nwhile [ "$#" -gt 2 ]; do shift; done\n' +
                              ('echo "$1" >> "$0.calls"\nprintf demo > "$2"\n' if method=="aspera" else
                               'echo "$2" >> "$0.calls"\nprintf demo > "$1"\n'))
            client.chmod(0o700)
            with patch.dict(os.environ, {"OGGI_ENA_AUTH":str(client)}), patch(
                "oggi.plugins.rust_suite.resolve_program", return_value=str(client)
            ):
                self.run_list(BOTH, "--protocol", method, "--fetch")
            self.assertEqual(client.with_suffix(".calls").read_text().splitlines(), expected)
