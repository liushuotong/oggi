"""Locate or build the Rust frontend bundled with oggi agents."""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

def binary():
    override = os.environ.get("OGGI_AGENT_TUI_BIN")
    if override:
        return Path(override).expanduser().resolve(strict=True)
    installed = Path(sys.prefix) / "libexec" / "oggi" / "oggi-agents-tui"
    if installed.is_file():
        return installed
    source = Path(__file__).resolve().parent
    fingerprint = hashlib.sha256()
    for path in [source / "Cargo.toml", source / "Cargo.lock", *sorted((source / "rust").rglob("*.rs"))]:
        fingerprint.update(str(path.relative_to(source)).encode())
        fingerprint.update(path.read_bytes())
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "oggi" / "agents"
    target = cache / fingerprint.hexdigest()[:16]
    suffix = ".exe" if os.name == "nt" else ""
    executable = target / "release" / ("oggi-agents-tui" + suffix)
    if not executable.is_file():
        cargo = shutil.which("cargo") or Path.home() / ".cargo" / "bin" / ("cargo" + suffix)
        if not Path(cargo).is_file():
            raise ValueError("The first build needs Cargo. Install Rust or set OGGI_AGENT_TUI_BIN to a built oggi TUI.")
        print("Building the oggi terminal UI (first launch)…", file=sys.stderr)
        subprocess.run([cargo, "build", "--release", "--locked", "--manifest-path", source / "Cargo.toml",
                        "--target-dir", target, "--bin", "oggi-agents-tui"], check=True)
    return executable
