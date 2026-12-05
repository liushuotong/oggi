"""Launch the bundled GFA-Agent Rust terminal UI against the OGGI backend."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def binary():
    override = os.environ.get("OGGI_AGENT_TUI_BIN")
    if override:
        return Path(override).expanduser().resolve(strict=True)
    source = Path(__file__).resolve().parent / "tui"
    fingerprint = hashlib.sha256()
    for name in ("Cargo.toml", "Cargo.lock", "gfa-tui.rs"):
        fingerprint.update((source / name).read_bytes())
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "oggi" / "agents"
    target = cache / fingerprint.hexdigest()[:16]
    executable = target / "release" / "gfa-tui"
    if not executable.is_file():
        cargo = shutil.which("cargo") or Path.home() / ".cargo" / "bin" / "cargo"
        if not Path(cargo).is_file():
            raise ValueError("The first build needs Cargo. Install Rust or set OGGI_AGENT_TUI_BIN to a built OGGI TUI.")
        print("Building the OGGI terminal UI (first launch)…", file=sys.stderr)
        subprocess.run([cargo, "build", "--release", "--locked", "--manifest-path", source / "Cargo.toml",
                        "--target-dir", target, "--bin", "gfa-tui"], check=True)
    return executable


def main(argv=None):
    parser = argparse.ArgumentParser(prog="oggi agents", description="Open the GFA-Agent terminal workbench for OGGI.")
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
        root = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (root, env.get("PYTHONPATH"))))
        return subprocess.run(cmd, env=env).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"oggi agents: {exc}\n")
