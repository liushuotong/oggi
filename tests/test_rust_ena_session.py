"""Offline FASP session failures must never be reported as bad credentials."""

import os
import unittest
from unittest.mock import patch

import test_rust_ena_public as fixtures

ERR = (
    "echo 'Server aborted session: Failed to connect to management socket' >&2; exit 1"
)
OPTIONS = ("--fetch", "--https-fallback", "--session-fallback")


@unittest.skipIf(os.name == "nt", "POSIX test doubles")
class Session(unittest.TestCase):
    run_list = fixtures.PublicFiles.run_list

    def setUp(self):
        fixtures.PublicFiles.setUp(self)
        self.ascp = self.root / "ascp"
        self.curl = self.root / "curl"
        self.key = self.root / "placeholder"
        self.key.write_text("fixture only")
        self.enterContext(patch.dict(os.environ, OGGI_ENA_AUTH=str(self.key)))
        self.enterContext(
            patch(
                "oggi.plugins.rust_suite.resolve_program",
                side_effect=lambda name: str(self.root / name),
            )
        )
        self.curl.write_text("""#!/bin/sh
set -eu
test -z "${OGGI_ENA_AUTH:-}"
while [ "$1" != "--output" ];do shift;done
test ! -e "$2"
echo hit >> "$0.calls"
printf demo > "$2"
""")
        self.curl.chmod(0o700)
        self.client(ERR)

    def client(self, script):
        self.ascp.write_text(
            '#!/bin/sh\nset -eu\necho hit >> "$0.calls"\nprintf partial > "$7"\n'
            + script
            + "\n"
        )
        self.ascp.chmod(0o700)

    def test_session_denied_without_opt_in(self):
        with self.assertRaisesRegex(SystemExit, "management socket"):
            self.run_list(fixtures.BOTH, *OPTIONS[:-1])
        self.assertFalse((self.root / "curl.calls").exists())
        self.assertFalse(self.out.exists())

    def test_session_fallback(self):
        files = self.run_list(fixtures.BOTH, *OPTIONS)
        rows = files["fallback.tsv"].decode().splitlines()
        self.assertIn("fasp_session_aborted\tfasp_session_aborted\thttps", rows[1])
        self.assertIn("not_attempted\thttps", rows[2])
        self.assertEqual((self.root / "ascp.calls").read_text(), "hit\n")
        self.assertEqual((self.root / "curl.calls").read_text(), "hit\nhit\n")
        self.assertFalse(any(b"placeholder" in b for b in files.values()))

    def test_timeout(self):
        self.client("exec sleep 5")
        files = self.run_list(fixtures.BOTH, *OPTIONS, "--timeout-seconds", "1")
        self.assertIn(b"fasp_timeout", files["fallback.tsv"])

    def test_invalid_and_unknown(self):
        with self.assertRaisesRegex(SystemExit, "requires --https-fallback"):
            self.run_list(fixtures.BOTH, "--fetch", "--session-fallback")
        self.client("echo private >&2; exit 1")
        with self.assertRaisesRegex(SystemExit, "transfer failed"):
            self.run_list(fixtures.BOTH, *OPTIONS)
        self.assertFalse((self.root / "curl.calls").exists())

    def test_keep_next(self):
        self.client(
            'if [ "$(wc -l < "$0.calls")" -eq 1 ]; then '
            + ERR
            + ';fi; printf demo > "$7"'
        )
        files = self.run_list(fixtures.BOTH, "--fetch", "--keep-completed")
        self.assertIn(b"fasp_session_aborted", files["manifest.tsv"])
        self.assertIn(b"retrieved\taspera", files["manifest.tsv"])

    def test_ssh_success_before_abort(self):
        self.client(
            "echo 'LOG [asssh] authentication succeeded, proceeding.' >&2; " + ERR
        )
        with self.assertRaisesRegex(
            SystemExit, "SSH authentication succeeded.*management socket"
        ):
            self.run_list(fixtures.BOTH, "--fetch")
        rows = (
            self.run_list(fixtures.BOTH, *OPTIONS)["fallback.tsv"].decode().splitlines()
        )
        self.assertTrue(rows[0].endswith("\tssh_auth"))
        self.assertTrue(rows[1].endswith("\tsucceeded"))
        self.assertTrue(rows[2].endswith("\tnot_attempted"))

    def test_timeout_after_ssh_success(self):
        self.client(
            "echo 'LOG [asssh] authentication succeeded, proceeding.' >&2; exec sleep 12"
        )
        with self.assertRaisesRegex(
            SystemExit, "SSH authentication succeeded.*timed out"
        ):
            self.run_list(fixtures.BOTH, "--fetch", "--timeout-seconds", "4")

    def test_ssh_evidence_in_long_log(self):
        self.client(
            "echo 'LOG [asssh] authentication succeeded, proceeding.' >&2; "
            "head -c 80000 /dev/zero >&2; echo >&2; " + ERR
        )
        self.assertIn(
            b"\tsucceeded\n", self.run_list(fixtures.BOTH, *OPTIONS)["fallback.tsv"]
        )

    def test_ambiguous_ssh_log(self):
        self.client(
            "echo 'untrusted authentication succeeded, proceeding.' >&2; " + ERR
        )
        self.assertIn(
            b"\tunknown\n", self.run_list(fixtures.BOTH, *OPTIONS)["fallback.tsv"]
        )

    def test_rejection_takes_precedence(self):
        self.client(
            "echo 'LOG [asssh] authentication succeeded, proceeding.' >&2; "
            "echo 'SSH authentication failed' >&2; " + ERR
        )
        data = self.run_list(fixtures.BOTH, *OPTIONS)["fallback.tsv"]
        self.assertIn(b"\trejected\n", data)
        self.assertNotIn(b"\tsucceeded\n", data)

    def test_peer_retry_recovers_without_https(self):
        self.ascp.write_text(
            '#!/bin/sh\nset -eu\ntest ! -e "$7"\n'
            'if [ ! -f "$0.calls" ]; then touch "$0.calls"; printf partial > "$7"; '
            + ERR
            + '; fi; printf demo > "$7"\n'
        )
        files = self.run_list(fixtures.BOTH, *OPTIONS, "--retry-fasp-74")
        self.assertEqual(files["manifest.tsv"].count(b"retrieved\taspera"), 2)
        self.assertNotIn("fallback.tsv", files)
        self.assertEqual(len(files["fasp-retry.tsv"].splitlines()), 2)
        self.assertIn(b"\tretrieved\n", files["fasp-retry.tsv"])
        self.assertFalse((self.root / "curl.calls").exists())

    def test_peer_retry_exhausted_before_fallback(self):
        files = self.run_list(fixtures.BOTH, *OPTIONS, "--retry-fasp-74")
        self.assertEqual(
            (self.root / "ascp.calls").read_text().splitlines(), ["hit"] * 2
        )
        self.assertIn(b"\tfasp_session_aborted\n", files["fasp-retry.tsv"])
        self.assertIn(b"\thttps\tretrieved", files["fallback.tsv"])

    def test_retry_excludes_local_auth_and_digest_errors(self):
        for script in (
            "echo 'required management connection to port localhost:1234 failed' >&2; exit 1",
            "echo 'SSH authentication failed' >&2; exit 1",
            'printf nope > "$7"',
        ):
            self.client(script)
            (self.root / "ascp.calls").unlink(missing_ok=True)
            with self.assertRaises(SystemExit):
                self.run_list(fixtures.BOTH, "--fetch", "--retry-fasp-74")
            self.assertEqual((self.root / "ascp.calls").read_text(), "hit\n")
            self.assertFalse(self.out.exists())

    def test_retry_budget(self):
        with self.assertRaisesRegex(SystemExit, "management socket"):
            self.run_list(
                fixtures.BOTH, "--fetch", "--retry-fasp-74", "--timeout-seconds", "1"
            )
        self.assertEqual((self.root / "ascp.calls").read_text(), "hit\n")

    def test_retry_requires_aspera_fetch(self):
        for opts in [(), ("--fetch", "--protocol", "https")]:
            with self.assertRaisesRegex(SystemExit, "requires --fetch with Aspera"):
                self.run_list(fixtures.BOTH, "--retry-fasp-74", *opts)

    def test_explicit_receive_routing(self):
        self.ascp.write_text("""#!/bin/sh
set -eu
test "$1" = -P && test "$2" = 33001 || exit 1
shift 5
test "$1" = "--mode=recv" || exit 1
case "$2 $3 $8" in
"--host=fasp.ebi.ac.uk --user=fasp-ebi databases/ena/doc/a"|"--host=fasp.sra.ebi.ac.uk --user=era-fasp vol1/project/a") ;;
*) exit 2;;
esac
test "$4 $5 $6 $7" = "-O 33001 -y 0" || exit 3
printf demo > "$9"
""")
        files = self.run_list(fixtures.BOTH, "--fetch", "--fasp-recv")
        self.assertEqual(files["manifest.tsv"].count(b"retrieved\taspera"), 2)
        self.assertNotIn("fasp-retry.tsv", files)

    def test_recv_requires_aspera_fetch(self):
        for opts in [(), ("--fetch", "--protocol", "https")]:
            with self.assertRaisesRegex(SystemExit, "requires --fetch with Aspera"):
                self.run_list(fixtures.BOTH, "--fasp-recv", *opts)

    def test_failed_batch_distinguishes_file_errors(self):
        self.client(
            'if [ "$(wc -l < "$0.calls")" -eq 1 ]; then '
            + ERR
            + '; fi; echo sensitive-local-detail >&2; printf bad > "$7"'
        )
        with self.assertRaises(SystemExit) as failure:
            self.run_list(
                fixtures.BOTH, "--fetch", "--keep-completed", "--transfer-stats"
            )
        msg = str(failure.exception)
        self.assertIn("attempted=2/2", msg)
        self.assertIn("fasp_session_aborted=1", msg)
        self.assertIn("size_mismatch=1", msg)
        self.assertNotIn("sensitive-local-detail", msg)
        self.assertNotIn(str(self.root), msg)
        self.assertFalse(self.out.exists())

    def test_rejected_skips_are_not_network_failures(self):
        self.client("echo 'SSH authentication failed' >&2; exit 1")
        with self.assertRaises(SystemExit) as failure:
            self.run_list(fixtures.BOTH, "--fetch", "--keep-completed")
        msg = str(failure.exception)
        self.assertIn("attempted=1/2", msg)
        self.assertIn("not_attempted=1", msg)
        self.assertIn("auth_failed=1", msg)
        self.assertFalse(self.out.exists())

    def test_all_retries_count_files_once(self):
        with self.assertRaises(SystemExit) as failure:
            self.run_list(
                fixtures.BOTH, "--fetch", "--keep-completed", "--retry-fasp-74"
            )
        msg = str(failure.exception)
        self.assertIn("error 74", msg)
        self.assertIn("retried_files=2", msg)
        self.assertIn("fasp_session_aborted=2", msg)
        self.assertFalse(self.out.exists())
