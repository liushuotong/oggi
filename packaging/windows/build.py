"""Build a portable Windows x64 CPU distribution. Run with Python 3.11+ and Cargo."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PYTHON = "3.13.17"
DIAMOND = "v2.2.9"
MCL_BASE = ("https://raw.githubusercontent.com/BioLayout/BioLayout/1dfc6c5b3976b57b16b8bb76138f3775b77a6231/"
            "src/main/resources/Resources/MCL/Win64")
MCL_FILES = {
    "mcl.exe": "280f03fa806bb4e9bbdb24611d376c8d6471fbaed400b6cd4f9871a429ee0b0e",
    "cygwin1.dll": "45452af8a1a9f80354a1660130fdace8396453c538e4a22c3f5b7a36ec28b165",
}
NATIVE = ("oggi-agents-tui.exe", "oggi-tbtools.exe", "agat_sp_keep_longest_isoform.exe",
          "agat_sp_extract_sequences.exe", "agat_convert_sp_gff2bed.exe", "oggi_subcoli.dll")


def fetch(url, dest, checksum):
    urllib.request.urlretrieve(url, dest)
    if hashlib.sha256(dest.read_bytes()).hexdigest() != checksum:
        raise ValueError(f"Checksum mismatch for {url}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-dir", type=Path, help="existing Windows binaries for cross-packaging")
    parser.add_argument("--wheelhouse", type=Path, help="use previously downloaded dependency wheels")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = work / "oggi"
        runtime = bundle / "runtime"
        tools = bundle / "bin"
        tools.mkdir(parents=True)
        native = args.native_dir
        if native is None:
            if sys.platform != "win32":
                parser.error("cross-packaging requires --native-dir")
            for crate in ("oggi/agents", "tbtools_rs", "reduce_rs", "subcoli_rs"):
                subprocess.run(["cargo", "build", "--locked", "--release", "--target-dir", work / "target",
                                "--manifest-path", ROOT / crate / "Cargo.toml"], check=True)
            subprocess.run(["cargo", "build", "--locked", "--release", "--target-dir", work / "target",
                            "--manifest-path", ROOT / "oggi/plugins/tables_rs/Cargo.toml"], check=True)
            native = work / "target/release"
            subprocess.run(["rustc", "--edition=2021", "-O", ROOT / "packaging/windows/launcher.rs",
                            "-o", native / "oggi.exe"], check=True)
        shutil.copy2(native / "oggi.exe", bundle)
        for name in (*NATIVE, "oggi-tables.exe"):
            shutil.copy2(native / name, tools)
        fetch(f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
              work / "python.zip", "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38")
        with zipfile.ZipFile(work / "python.zip") as archive:
            archive.extractall(runtime)
        (runtime / "python313._pth").write_text("python313.zip\n.\nLib/site-packages\nimport site\n", encoding="ascii")
        fetch(f"https://github.com/bbuchfink/diamond/releases/download/{DIAMOND}/diamond-windows.zip",
              work / "diamond.zip", "72c38e1bf0e0822389f72192ec284479ea8df92ad89435b38a38a04e412006b3")
        with zipfile.ZipFile(work / "diamond.zip") as archive:
            archive.extract("diamond.exe", tools)
        urllib.request.urlretrieve(f"https://raw.githubusercontent.com/bbuchfink/diamond/{DIAMOND}/LICENSE",
                                   tools / "DIAMOND-LICENSE.txt")
        mcl = tools / "mcl"
        mcl.mkdir()
        for name, checksum in MCL_FILES.items():
            fetch(f"{MCL_BASE}/{name}", mcl / name, checksum)
        shutil.copy2(ROOT / "orthofinder_hog/LICENSE", mcl / "COPYING")
        pip = [sys.executable, "-m", "pip"]
        subprocess.run([*pip, "wheel", "--no-deps", "-w", work, ROOT], check=True)
        wheels = [str(next(work.glob("oggi-*.whl"))), "pyhmmer>=0.12.3,<0.13", "tzdata",
                  "mcp>=1.12,<2", "json5>=0.9,<1", "matplotlib>=3.7,<4", "pypdfium2>=4.30,<6", "pywin32>=310", "colorama"]
        offline = ["--no-index", "--find-links", args.wheelhouse] if args.wheelhouse else []
        subprocess.run([*pip, "install", "--platform", "win_amd64", "--implementation", "cp",
                        "--python-version", "3.13", "--only-binary=:all:", "--no-compile",
                        "--target", runtime / "Lib/site-packages", *offline, *wheels], check=True)
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copy2(ROOT / name, bundle)
        shutil.copy2(ROOT / "packaging/windows/README.md", bundle / "README.md")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(work))


if __name__ == "__main__":
    main()
