"""Cross-process checkpoint behavior and per-file measurements."""

import csv
import os
import unittest
from unittest.mock import patch

import test_rust_ena_public as fixtures

ONE = fixtures.HEADER + fixtures.DOC + fixtures.META
FLAGS = ("--fetch", "--fasp-recv", "--fasp-resume")
SCRIPT = """#!/bin/sh
set -eu
while [ "$1" != "-k" ]; do shift; done
test "$2" = 2
while [ "$#" -gt 2 ]; do shift; done
if [ ! -f "$2" ]; then
 printf de > "$2"
 printf private > "$2.aspx"
 exit 1
fi
test "$(cat "$2")" = de
test "$(cat "$2.aspx")" = private
printf mo >> "$2"
echo 'LOG Source bytes transferred                    :          2' >&2
"""


@unittest.skipIf(os.name == "nt", "POSIX fixtures")
class Resume(unittest.TestCase):
    run_list = fixtures.PublicFiles.run_list

    def setUp(self):
        fixtures.PublicFiles.setUp(self)
        self.client = self.root / "ascp"
        self.client.write_text(SCRIPT)
        self.client.chmod(0o700)
        self.cache = self.root / "cache"
        self.enterContext(
            patch.dict(
                os.environ,
                XDG_CACHE_HOME=str(self.cache),
                OGGI_ENA_AUTH=str(self.client),
            )
        )
        self.enterContext(
            patch(
                "oggi.plugins.rust_suite.resolve_program", return_value=str(self.client)
            )
        )

    def interrupt(self, data=ONE):
        with self.assertRaisesRegex(SystemExit, "transfer failed"):
            self.run_list(data, *FLAGS)
        self.assertFalse(self.out.exists())

    def test_restart(self):
        self.interrupt()
        z = self.run_list(ONE, *FLAGS)
        self.assertEqual(z["00001-a"], b"demo")
        self.assertFalse(any(b"private" in v for v in z.values()))
        (row,) = csv.DictReader(
            z["transfer-stats.tsv"].decode().splitlines(), delimiter="\t"
        )
        self.assertEqual(
            (row["prior_logical_bytes"], row["ascp_source_bytes"], row["goodput_mbps"]),
            ("2", "2", ""),
        )
        self.assertEqual(list(self.cache.rglob("payload*")), [])

    def test_unchanged_after_reorder(self):
        self.interrupt(fixtures.HEADER + fixtures.READ + fixtures.META)
        z = self.run_list(fixtures.BOTH, *FLAGS, "--keep-completed")
        self.assertEqual(z["00002-a"], b"demo")
        self.assertNotIn("00001-a", z)

    def test_identity_isolation(self):
        self.interrupt()
        self.interrupt(ONE.replace("fe01", "ae01"))
        self.interrupt(ONE.replace("\t4\t", "\t5\t"))
        self.interrupt(ONE.replace(fixtures.DOC, fixtures.READ))
        self.assertEqual(len(list(self.cache.rglob("payload"))), 4)

    def test_bad_digest_clears_checkpoint(self):
        self.interrupt()
        self.client.write_text(SCRIPT.replace("printf mo", "printf xx"))
        with self.assertRaisesRegex(SystemExit, "MD5 mismatch"):
            self.run_list(ONE, *FLAGS)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.cache.rglob("payload*")), [])

    def test_unsafe_sidecar(self):
        self.interrupt()
        side = next(self.cache.rglob("payload.aspx"))
        side.unlink()
        side.symlink_to(self.src)
        with self.assertRaisesRegex(SystemExit, "Unsafe ENA"):
            self.run_list(ONE, *FLAGS)
        self.assertEqual(self.src.read_text(), ONE)

    def test_busy(self):
        import fcntl

        self.interrupt()
        with next(self.cache.rglob(".lock")).open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(SystemExit, "checkpoint is busy"):
                self.run_list(ONE, *FLAGS)

    def test_requirements(self):
        for args in [
            ("--transfer-stats",),
            ("--fetch", "--fasp-resume"),
            (*FLAGS, "--https-fallback"),
        ]:
            with self.assertRaises(SystemExit):
                self.run_list(ONE, *args)
        with self.assertRaisesRegex(SystemExit, "size and MD5"):
            self.run_list(fixtures.DOC, *FLAGS)
        self.assertFalse(self.cache.exists())

    def test_stats(self):
        self.client.write_text('#!/bin/sh\nfor last do :;done;printf demo > "$last"\n')
        data = self.run_list(fixtures.BOTH, "--fetch", "--transfer-stats")
        rows = list(
            csv.DictReader(
                data["transfer-stats.tsv"].decode().splitlines(), delimiter="\t"
            )
        )
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertEqual(r["resume_evidence"], "fresh")
            self.assertEqual(r["verified_bytes"], "4")
            self.assertGreater(float(r["elapsed_ms"]), 0)
            self.assertGreater(float(r["goodput_mbps"]), 0)
        self.assertNotIn("transfer-stats.tsv", self.run_list(ONE, "--fetch"))

    def test_complete_after_client_failure(self):
        self.client.write_text(SCRIPT.replace("printf de", "printf demo"))
        self.interrupt()
        self.client.write_text("#!/bin/sh\nexit 17\n")
        z = self.run_list(ONE, *FLAGS)
        self.assertEqual(z["00001-a"], b"demo")
        (row,) = csv.DictReader(
            z["transfer-stats.tsv"].decode().splitlines(), delimiter="\t"
        )
        self.assertEqual(
            [
                row[k]
                for k in (
                    "status",
                    "protocol",
                    "prior_logical_bytes",
                    "ascp_source_bytes",
                    "goodput_mbps",
                    "elapsed_ms",
                )
            ],
            ["reused", "local", "4", "", "", ""],
        )
        self.assertEqual(row["resume_evidence"], "verified_local")
        self.assertFalse(list(self.cache.rglob("payload*")))

    def test_full_length_is_not_proof(self):
        self.client.write_text(SCRIPT.replace("printf de", "printf xxxx"))
        self.interrupt()
        self.interrupt()

    def test_later_failure_retains_verified_file(self):
        self.client.write_text("""#!/bin/sh
while [ "$#" -gt 2 ]; do shift; done
case "$1" in
 *project*) exit 1 ;;
 *) printf demo > "$2" ;;
esac
""")
        self.interrupt(fixtures.BOTH)
        self.client.write_text(self.client.read_text().replace("*project*", "*doc*"))
        z = self.run_list(fixtures.BOTH, *FLAGS)
        self.assertEqual([z["00001-a"], z["00002-a"]], [b"demo"] * 2)
        self.assertEqual(
            [
                r["status"]
                for r in csv.DictReader(
                    z["manifest.tsv"].decode().splitlines(), delimiter="\t"
                )
            ],
            ["reused", "retrieved"],
        )
        self.assertFalse(list(self.cache.rglob("payload*")))

    def test_recovery_merged_with_archives(self):
        from test_rust_ena_merge import cache

        self.client.write_text(SCRIPT.replace("printf de", "printf demo"))
        self.interrupt()
        old = self.root / "old.zip"
        retry = self.root / "retry.zip"
        cache(old, {"project/a": b"demo"})
        cache(retry, {"project/a": b"demo"})
        self.client.write_text("#!/bin/sh\nexit 17\n")
        z = self.run_list(
            fixtures.BOTH, *FLAGS, "--reuse", str(old), "--reuse-retry", str(retry)
        )
        (row,) = csv.DictReader(z["merge.tsv"].decode().splitlines(), delimiter="\t")
        self.assertEqual(
            [row[k] for k in ("both", "downloaded", "missing", "total", "checkpoint")],
            ["1", "0", "0", "2", "1"],
        )
        self.assertIn(b"checkpoint\treused\tsize+md5", z["sources.tsv"])

    def test_complete_without_sdk_or_auth(self):
        self.client.write_text(SCRIPT.replace("printf de", "printf demo"))
        self.interrupt()
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            patch.dict(os.environ, OGGI_ENA_AUTH=""),
        ):
            self.assertEqual(self.run_list(ONE, *FLAGS)["00001-a"], b"demo")
            with self.assertRaisesRegex(SystemExit, "OGGI_ENA_AUTH"):
                self.run_list(ONE, *FLAGS)
            self.assertFalse(self.out.exists())

    def test_no_sdk_does_not_accept_corrupt_cache(self):
        self.client.write_text(SCRIPT.replace("printf de", "printf xxxx"))
        self.interrupt()
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            self.assertRaisesRegex(SystemExit, "selected local transfer client"),
        ):
            self.run_list(ONE, *FLAGS)
        self.assertFalse(self.out.exists())

    def test_sdk_partial_and_checkpoint_are_not_new_download(self):
        self.client.write_text("""#!/bin/sh
for dest do :; done
if [ ! -f "$dest.partial" ]; then
  printf de > "$dest.partial"
  printf metadata > "$dest.aspera-ckpt"
  exit 1
fi
test "$(cat "$dest.partial")" = de || exit 9
test -f "$dest.aspera-ckpt" || exit 10
printf mo >> "$dest.partial"
mv "$dest.partial" "$dest"
echo 'LOG Source bytes transferred : 2' >&2
""")
        self.interrupt()
        z = self.run_list(ONE, *FLAGS)
        (row,) = csv.DictReader(
            z["transfer-stats.tsv"].decode().splitlines(), delimiter="\t"
        )
        self.assertEqual(
            [
                row[k]
                for k in ("prior_logical_bytes", "ascp_source_bytes", "goodput_mbps")
            ],
            ["2", "2", ""],
        )
        self.assertEqual(z["00001-a"], b"demo")
        self.assertFalse(list(self.cache.rglob("payload*")))

    def test_partial_length_does_not_promote_invalid_file(self):
        self.interrupt()
        payload = next(self.cache.rglob("payload"))
        payload.with_suffix(".partial").write_bytes(b"xxxx")
        payload.unlink()
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            self.assertRaisesRegex(SystemExit, "selected local transfer client"),
        ):
            self.run_list(ONE, *FLAGS)
        self.assertFalse(self.out.exists())
        self.assertEqual(payload.with_suffix(".partial").read_bytes(), b"xxxx")

    def test_cleanup_leaves_unrelated_files(self):
        self.interrupt()
        other = next(self.cache.rglob("payload")).parent / "notes.txt"
        other.write_text("keep")
        self.run_list(ONE, *FLAGS)
        self.assertEqual(other.read_text(), "keep")

    def test_verified_sdk_partial_can_be_recovered_offline(self):
        self.interrupt()
        payload = next(self.cache.rglob("payload"))
        payload.with_suffix(".partial").write_bytes(b"demo")
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            z = self.run_list(ONE, *FLAGS)
        self.assertEqual(z["00001-a"], b"demo")
        self.assertIn(b"reused\tlocal", z["manifest.tsv"])
        self.assertFalse(list(self.cache.rglob("payload*")))

    def test_resume_evidence(self):
        for source, expected, difference in [
            ("2", "partial_source", "2"),
            ("3", "partial_source", "1"),
            ("4", "full_source", "0"),
            ("5", "excess_source", ""),
            ("0", "zero_source", ""),
            ("missing", "unreported", ""),
        ]:
            with self.subTest(source=source):
                self.client.write_text(
                    SCRIPT.replace(":          2", ":          " + source)
                )
                self.interrupt()
                data = self.run_list(ONE, *FLAGS)
                row = next(
                    csv.DictReader(
                        data["transfer-stats.tsv"].decode().splitlines(), delimiter="\t"
                    )
                )
                self.assertEqual(row["resume_evidence"], expected)
                self.assertEqual(row["verified_minus_source_bytes"], difference)
                self.assertEqual(row["goodput_mbps"], "")
                self.out.unlink(missing_ok=True)
