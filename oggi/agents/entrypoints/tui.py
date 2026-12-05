"""Launch the oggi agents terminal workbench."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import oggi
from ..tui_launcher import binary

def main(argv=None):
    parser = argparse.ArgumentParser(prog="oggi agents", description="Open the oggi agents terminal workbench.")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--smoke", action="store_true", help="verify the TUI/backend connection without a terminal")
    args = parser.parse_args(argv)
    if not args.workspace.is_dir():
        parser.error("workspace directory does not exist")
    if not args.smoke and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("interactive mode requires a terminal; use --smoke to check the installation")
    try:
        cmd = [binary(), "--python", sys.executable, "--startup-config",
               json.dumps({"workspace": str(args.workspace.resolve())})]
        if args.smoke:
            cmd.append("--smoke")
        env = os.environ.copy()
        root = str(Path(oggi.__file__).resolve().parent.parent)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (root, env.get("PYTHONPATH"))))
        return subprocess.run(cmd, env=env).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"oggi agents: {exc}\n")
