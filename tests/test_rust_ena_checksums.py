"""External checksum lists must not change ENA download selection."""
import gzip
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import test_rust_ena_public as public

A = public.DOC
B = "vol1/project/b"
H = "fe01ce2a7fbac8fafaed7c982a04e229"
TABLE = f"public_ftp\tpublic_bytes\n{A}\t4\n{B}\t4\n"
SUMS = f"{H}  a\nMD5 (b) = {H}\n"


class Checksums(TestCase):
    setUp = public.PublicFiles.setUp
    run_list = public.PublicFiles.run_list

    def check(self, data=SUMS, table=TABLE, *opts):
        source = self.root / "checks.md5.gz"
        source.write_bytes(gzip.compress(data.encode()))
        return self.run_list(table, "--md5-list", str(source), *opts)

    def test_formats(self):
        result = self.check(f"\ufeff{H.upper()} *./a\r\n{H}\t{B}\n")
        self.assertEqual(result, self.check())
        self.assertEqual(result["manifest.tsv"].count(H.encode()), 2)

    def test_repeated_basename(self):
        data = f"{H}  https://ftp.ebi.ac.uk/pub/{A}\n{H} *{public.READ}"
        self.assertEqual(self.check(data, public.BOTH), self.run_list(public.BOTH))
        with self.assertRaisesRegex(SystemExit, "ambiguous"):
            self.check(SUMS, public.BOTH)

    def test_coverage(self):
        for text in ("", f"{H}  a", SUMS + f"{H}  {A}", SUMS + f"{H}  vol1/other/b"):
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.check(text)
            self.assertFalse(self.out.exists())

    def test_conflict_before_fetch(self):
        with patch("oggi.plugins.rust_suite.resolve_program", return_value="/bin/false"):
            with self.assertRaisesRegex(SystemExit, "conflicts"):
                self.check(f"{'0'*32}  {A}\n", public.HEADER+A+public.META,
                           "--fetch", "--protocol", "https")
        self.assertFalse(self.out.exists())

    def test_malformed(self):
        for bad in ("../b", "https://evil.invalid/b", "b extra", "**b", "vol1//b", "b\x00"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.check(f"{H}  a\n{H}  {bad}")
        with self.assertRaises(SystemExit):
            self.check(SUMS.replace(H, "x"*32))

    def test_audit(self):
        with ZipFile(self.files, "w") as z:
            z.writestr("a", b"demo")
            z.writestr("b", b"bad!")
        result = self.check(SUMS, TABLE, "--audit-downloads", "--import-downloads", str(self.files))
        self.assertIn(b"verified", result["audit.tsv"])
        self.assertEqual(result["retry.tsv"].decode(), public.HEADER+"ftp.sra.ebi.ac.uk/"+B+public.META)

    def test_size_still_required(self):
        with ZipFile(self.files, "w") as z:
            z.writestr("a", b"demo")
        with self.assertRaisesRegex(SystemExit, "size and MD5"):
            self.check(SUMS, A+"\n"+B, "--import-downloads", str(self.files))

    def test_expanded_limit(self):
        with self.assertRaisesRegex(SystemExit, "32 MiB"):
            self.check(SUMS+" "*(32<<20))
