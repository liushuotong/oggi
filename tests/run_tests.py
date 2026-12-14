"""Strict CI entry point: failed, skipped or undiscovered tests cannot pass."""
import sys
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


def exit_code(result):
    return 0 if result.testsRun > 0 and result.wasSuccessful() and not result.skipped else 1


def main():
    directory = Path(__file__).resolve().parent
    sys.path.insert(0, str(directory.parent))
    # Exercise the installed compatibility import names in source-only runs too.
    sys.path.insert(0, str(directory.parent / "legacy_imports"))
    suite = unittest.defaultTestLoader.discover(str(directory), pattern='test_*.py')
    with tempfile.TemporaryDirectory() as state, patch.dict(os.environ, {"XDG_STATE_HOME": state}):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    code = exit_code(result)
    if result.skipped:
        print('STRICT TEST FAILURE: skipped tests are not accepted. Install all test dependencies.', file=sys.stderr)
    if result.testsRun == 0:
        print('STRICT TEST FAILURE: no tests discovered.', file=sys.stderr)
    return code


if __name__ == '__main__':
    sys.exit(main())
