"""Stage the terminal and fast GFF executables for one Unix Conda platform."""
import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {"osx-arm64": "aarch64-apple-darwin", "osx-64": "x86_64-apple-darwin",
           "linux-64": "x86_64-unknown-linux-musl", "linux-aarch64": "aarch64-unknown-linux-musl"}
TOOLS = {"oggi/agents": ["oggi-agents-tui"], "oggi/plugins/tables_rs": ["oggi-tables"],
         "tbtools_rs": ["oggi-tbtools"], "reduce_rs": [
    "agat_sp_keep_longest_isoform", "agat_sp_extract_sequences", "agat_convert_sp_gff2bed"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=TARGETS)
    args = parser.parse_args()
    target = TARGETS[args.platform]
    dest = ROOT / "dist/native" / args.platform
    dest.mkdir(parents=True, exist_ok=True)
    builds = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "build/conda-rust")).resolve()
    env = os.environ.copy()
    if target.endswith("-musl"):
        env.setdefault("CARGO_TARGET_" + target.upper().replace("-", "_") + "_LINKER", "rust-lld")
    for crate, names in TOOLS.items():
        subprocess.run(["cargo", "build", "--release", "--locked", "--target", target,
                        "--target-dir", builds, "--manifest-path", ROOT / crate / "Cargo.toml"],
                       env=env, check=True)
        for name in names:
            shutil.copy2(builds / target / "release" / name, dest / name)


if __name__ == "__main__":
    main()
