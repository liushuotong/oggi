"""Count direct native calls in passing tests without logging user data or argv."""
import collections
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

def main():
    from oggi.plugins.rust_tables import executable
    import oggi
    root = Path(sys.argv[1]).resolve()
    binary = executable().resolve()
    assert Path(oggi.__file__).resolve().is_relative_to(root), oggi.__file__
    assert binary.is_relative_to(root), binary
    print(oggi.__file__, binary, flush=True)
    counts = collections.defaultdict(collections.Counter)
    events = []
    original = subprocess.run
    def run(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        output = kwargs.get("stdout")
        if not (isinstance(argv, (list, tuple)) and len(argv) >= 2
                and str(argv[0]) == str(binary) and hasattr(output, "fileno")):
            return original(*args, **kwargs)
        fd = output.fileno()
        before = os.fstat(fd).st_size
        result = original(*args, **kwargs)
        if result.returncode == 0 and os.fstat(fd).st_size > before:
            events.append(argv[1])
        return result
    class Result(unittest.TextTestResult):
        def startTest(self, test):
            events.clear()
            super().startTest(test)
        def addSuccess(self, test):
            for command in events:
                counts[command][test.id()] += 1
            super().addSuccess(test)
    suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern=sys.argv[3] if len(sys.argv)>3 else 'test_rust_*.py')
    subprocess.run = run
    try:
        result = unittest.TextTestRunner(resultclass=Result).run(suite)
    finally:
        subprocess.run = original
    if not result.wasSuccessful() or not result.testsRun:
        sys.exit(1)
    Path(sys.argv[2]).write_text(json.dumps(dict(tests=result.testsRun, skipped=len(result.skipped),
        commands=counts), ensure_ascii=False, indent=2, sort_keys=True)+'\n')
if __name__ == '__main__':
    main()
