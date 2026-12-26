"""Desktop ENA preferences stay local and never become workflow arguments."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import test_rust_ena_public as public


@unittest.skipIf(os.name == "nt", "POSIX fixture client")
class EnaPreference(unittest.TestCase):
    run_list = public.PublicFiles.run_list

    def setUp(self):
        public.PublicFiles.setUp(self)
        self.key = self.root / "test file 认证.pem"
        self.key.write_text("not a credential")
        self.pref = self.root / "oggi/ena-public.json"
        self.pref.parent.mkdir()
        self.save(self.key)
        self.client = self.root / "ascp"
        self.client.write_text("""#!/bin/sh
set -eu
test -z "${OGGI_ENA_AUTH+x}"
test "$4" = "$EXPECTED_TEST_PATH"
echo hit >> "$0.calls"
printf demo > "$7"
""")
        self.client.chmod(0o700)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root),
                                     EXPECTED_TEST_PATH=str(self.key)))
        os.environ.pop("OGGI_ENA_AUTH", None)
        self.enterContext(patch("oggi.plugins.rust_suite.resolve_program", return_value=str(self.client)))

    def save(self, path, version=1):
        self.pref.write_text(json.dumps(dict(version=version, path=str(path))))
        self.pref.chmod(0o600)

    def rejected(self):
        with self.assertRaisesRegex(SystemExit, "OGGI_ENA_AUTH") as e:
            self.run_list(public.BOTH, "--fetch")
        self.assertNotIn(str(self.root), str(e.exception))
        self.assertFalse(self.out.exists())
        self.assertFalse(self.client.with_suffix(".calls").exists())

    def test_local(self):
        data = self.run_list(public.BOTH, "--fetch")
        self.assertEqual(data["manifest.tsv"].count(b"retrieved"), 2)
        for value in data.values():
            self.assertNotIn(str(self.root).encode(), value)
            self.assertNotIn(self.key.read_bytes(), value)

    def test_override(self):
        self.save("invalid")
        os.environ["OGGI_ENA_AUTH"] = str(self.key)
        self.assertIn(b"retrieved", self.run_list(public.BOTH, "--fetch")["manifest.tsv"])

    def test_empty_override(self):
        os.environ["OGGI_ENA_AUTH"] = ""
        self.rejected()

    def test_bad_config(self):
        for text in ("[]", "invalid", " "*16385, '{"version":1,"path":"relative"}'):
            self.pref.write_text(text)
            self.rejected()
        self.save(self.key, 2)
        self.rejected()

    def test_unsafe_config(self):
        self.pref.chmod(0o644)
        self.rejected()
        other = self.pref.with_suffix(".old")
        self.pref.rename(other)
        other.chmod(0o600)
        self.pref.symlink_to(other)
        self.rejected()

    def test_file_removed(self):
        self.key.unlink()
        self.rejected()
        self.key.touch()
        self.rejected()
        self.key.unlink()
        self.key.symlink_to(self.client)
        self.rejected()

    def test_offline(self):
        self.pref.write_text("invalid")
        data = self.run_list(public.BOTH)
        self.assertEqual(len(data["manifest.tsv"].splitlines()), 3)
        self.assertFalse(self.client.with_suffix(".calls").exists())

    def test_forget(self):
        self.pref.unlink()
        self.rejected()
        self.assertTrue(self.key.exists())

    def test_empty_override_file_never_launches_client(self):
        empty = self.root / "empty"
        empty.touch()
        os.environ["OGGI_ENA_AUTH"] = str(empty)
        self.rejected()

    def test_preferences_cannot_be_their_own_auth_file(self):
        self.save(self.pref)
        self.rejected()
        os.environ["OGGI_ENA_AUTH"] = str(self.pref)
        self.rejected()

    def test_public_transports_do_not_inherit_private_session(self):
        names = ("ASPERA_SCP_PASS", "ASPERA_SCP_KEY", "ASPERA_SCP_TOKEN",
                 "ASPERA_SCP_FILEPASS", "ASPERA_PASS", "OGGI_ENA_AUTH")
        checks = "".join('test -z "${' + name + '+x}"\n' for name in names)
        self.client.write_text("#!/bin/sh\nset -eu\n" + checks + """
case "$1" in
  -P) test "$4" = "$EXPECTED_TEST_PATH"; printf demo > "$7" ;;
  -q) while [ "$1" != --output ]; do shift; done; printf demo > "$2" ;;
  *) exit 1 ;;
esac
""")
        with patch.dict(os.environ, {name: "fixture" for name in names}):
            os.environ["OGGI_ENA_AUTH"] = str(self.key)
            for protocol in ("aspera", "https"):
                with self.subTest(protocol=protocol):
                    data = self.run_list(public.BOTH, "--fetch", "--protocol", protocol)
                    self.assertEqual(data["manifest.tsv"].count(b"retrieved"), 2)
                    self.assertEqual(os.environ["ASPERA_SCP_PASS"], "fixture")
