"""ENA study, experiment and sample report expansion."""

import gzip
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEAD = "run_accession\tstudy_accession\tsecondary_study_accession\tsample_accession\tsecondary_sample_accession\texperiment_accession\tfastq_ftp\tfastq_bytes\tfastq_md5\n"
ROW = "ERR000001\tPRJEB1\tERP000001\tSAMEA1\tERS000001\tERX000001\tvol1/a\t4\tfe01ce2a7fbac8fafaed7c982a04e229\n"
SECOND = (
    ROW.replace("ERR000001", "ERR000002")
    .replace("SAMEA1", "SAMEA2")
    .replace("ERS000001", "ERS000002")
)


@unittest.skipUnless(executable(), "requires Rust")
class Groups(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.src = self.root / "ids.txt"
        self.out = self.root / "plan.zip"
        self.report = self.root / "local.tsv.gz"
        self.client = self.root / "curl"
        self.client.write_text("""#!/bin/sh
set -eu
while [ "$1" != "--output" ];do shift;done
echo "$3" >> "$(dirname "$0")/calls"
case "$3" in
*accession=PRJEB1*) cp "$(dirname "$0")/project" "$2";;
*accession=*) cp "$(dirname "$0")/sample" "$2";;
https://ftp.sra.ebi.ac.uk/vol1/a) printf demo > "$2";;
*) exit 5;;
esac
""")
        self.client.chmod(0o700)

    def call(self, ids="PRJEB1", data=HEAD + ROW + SECOND, online=False, extra=()):
        self.src.write_text(ids)
        args = [
            "--input",
            str(self.src),
            "--expand-accessions",
            "--protocol",
            "https",
            "-o",
            str(self.out),
            *extra,
        ]
        if online:
            args += ["--resolve-runs"]
            (self.root / "project").write_text(data)
            (self.root / "sample").write_text(HEAD + ROW)
        else:
            self.report.write_bytes(gzip.compress(data.encode()))
            args += ["--run-catalog", str(self.report)]
        parsed = command_parser("ena-transfer").parse_args(args)
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(self.client)
        ):
            parsed.func(parsed)
        with ZipFile(self.out) as z:
            return {k: z.read(k) for k in z.namelist()}

    def reject(self, *args, **kwargs):
        with self.assertRaises(SystemExit):
            self.call(*args, **kwargs)
        self.assertFalse(self.out.exists())

    def test_aliases(self):
        z = self.call(
            "prjeb1\nPRJEB1\nERP000001\nSAMEA1\nERS000001\nERX000001\nERR000001"
        )
        self.assertEqual(z["accession-runs.tsv"].count(b"\n"), 10)
        self.assertEqual(z["run-ids.txt"], b"ERR000001\nERR000002\n")
        self.assertIn(b"PRJEB1\tstudy\t2\t1\t4", z["accessions.tsv"])
        self.assertEqual(z["manifest.tsv"].count(b"planned"), 1)
        self.assertFalse((self.root / "calls").exists())

    def test_replay(self):
        z = self.call()
        self.out.unlink()
        self.assertEqual(z, self.call(data=z["metadata.tsv"].decode()))

    def test_subset(self):
        z = self.call("SAMEA2")
        self.assertNotIn(b"ERR000001", z["metadata.tsv"])
        self.assertEqual(z["run-ids.txt"], b"ERR000002\n")

    def test_multifile(self):
        data = HEAD + ROW.replace(
            "vol1/a\t4\t", "vol1/a;vol1/b\t4;4\tfe01ce2a7fbac8fafaed7c982a04e229;"
        )
        self.assertIn(b"1\t2\t8", self.call(data=data)["accessions.tsv"])

    def test_unknown(self):
        self.reject("ERS000003")

    def test_bad_ids(self):
        for id in ("", "SRX", "PRJEB1?", "ERR000001&x", "SAMEA1/2", "XYZ1234"):
            self.reject(id, online=True)
        self.assertFalse((self.root / "calls").exists())

    def test_conflict(self):
        self.reject(data=HEAD + ROW + ROW.replace("SAMEA1", "SAMEA2"))
        self.reject(data=HEAD + ROW + SECOND.replace("\t4\t", "\t5\t"))

    def test_headers(self):
        self.reject(data=HEAD.replace("fastq_md5", "fastq_ftp") + ROW)
        self.reject(data=HEAD + ROW.replace("ERX000001", "ERS000001"))

    def test_online(self):
        z = self.call("PRJEB1\nSAMEA1", online=True)
        self.assertEqual(z["runs.tsv"].count(b"\tena\t"), 2)
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 2)

    def test_wrong_membership(self):
        self.reject("SAMEA2", online=True)
        self.reject("PRJEB1\nSAMEA1", data=HEAD + SECOND, online=True)

    def test_download(self):
        z = self.call(online=True, extra=["--fetch"])
        self.assertEqual(z["00001-a"], b"demo")
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 2)

    def test_sources(self):
        self.reject(extra=["--resolve-runs"])

    def test_online_limit(self):
        self.reject("\n".join(f"ERX{i:06}" for i in range(101)), online=True)
        self.assertFalse((self.root / "calls").exists())
