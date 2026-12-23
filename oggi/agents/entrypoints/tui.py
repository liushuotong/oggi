"""Launch the oggi agents terminal workbench."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import oggi
from ..tui_launcher import binary
from ..llm.provider import MODES, default_mode

def main(argv=None):
    parser = argparse.ArgumentParser(prog="oggi agents", description="Open the oggi agents terminal workbench.")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--provider", choices=MODES,
                        help="model source (otherwise use OGGI_AGENT_PROVIDER, the configured API, or a saved OGGI login)")
    parser.add_argument("--link", action="store_true",
                        help="resume the saved desktop conversation for this workspace")
    parser.add_argument("--smoke", action="store_true", help="verify the TUI/backend connection without a terminal")
    args = parser.parse_args(argv)
    mode = args.provider or default_mode()
    if mode not in MODES:
        parser.error("OGGI_AGENT_PROVIDER must be api, chatgpt or codex")
    if not args.workspace.is_dir():
        parser.error("workspace directory does not exist")
    if not args.smoke and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("interactive mode requires a terminal; use --smoke to check the installation")
    try:
        cmd = [binary(), "--python", sys.executable, "--startup-config",
               json.dumps({"workspace": str(args.workspace.resolve()), "provider": mode, "link": args.link and not args.smoke})]
        if args.smoke:
            cmd.append("--smoke")
        env = os.environ.copy()
        root = str(Path(oggi.__file__).resolve().parent.parent)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (root, env.get("PYTHONPATH"))))
        return subprocess.run(cmd, env=env).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"oggi agents: {exc}\n")
