"""Add a relocatable arm64 runtime to a fresh build of oggi.app."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)


def script(path, body):
    path.write_text('#!/bin/bash\nset -eu\n' + body)
    path.chmod(0o755)


def scrub_rpaths(path):
    headers = subprocess.check_output(["otool", "-l", path], text=True)
    for value in re.findall(r"cmd LC_RPATH\s+cmdsize \d+\s+path (.+?) \(offset", headers):
        if value.startswith("/"):
            subprocess.run(["install_name_tool", "-delete_rpath", value, path], check=True)


def native_tools(runtime, prefix, notices, source):
    records = {p["name"]:p for p in (json.loads(f.read_text()) for f in (prefix/"conda-meta").glob("*.json"))}
    tools = {
        "hmmer":["hmmsearch","hmmbuild","hmmpress","hmmscan","hmmfetch","hmmstat","hmmalign","hmmconvert","hmmemit"],
        "blast":["blastp","blastn","blastx","tblastn","makeblastdb"],
        "mafft":["mafft"],
        "libcxx":[], "libsqlite":[], "libzlib":[], "bzip2":[],
    }
    if source:
        recipe = Path(records["diamond"]["link"]["source"])/"info/recipe"
        sha = re.search(r'sha256: ([a-f0-9]{64})', (recipe/"meta.yaml").read_text())[1]
        if hashlib.sha256(source.read_bytes()).hexdigest() != sha:
            raise ValueError("DIAMOND source does not match the binary package recipe")
        tools["diamond"] = ["diamond"]
        copy(source, notices/"diamond"/source.name)
        for name in ["build.sh","meta.yaml.template"]:
            copy(recipe/name, notices/"diamond"/name)
    for package, names in tools.items():
        info = records[package]
        licenses = Path(info["link"]["source"])/"info/licenses"
        if licenses.is_dir():
            shutil.copytree(licenses, notices/package, dirs_exist_ok=True)
        elif package == "libsqlite":
            (notices/"SQLite.txt").write_text("SQLite is in the public domain. https://sqlite.org/copyright.html\n")
        else:
            raise ValueError("Missing license: "+package)
        for name in names:
            dst = runtime/"bin"/name
            copy(prefix/"bin"/name, dst)
            if name != "mafft":
                scrub_rpaths(dst)
    for lib in ("libc++.1.dylib","libz.1.dylib","libsqlite3.dylib","libbz2.dylib"):
        dst = runtime/"lib"/lib
        copy(prefix/"lib"/lib,dst)
        scrub_rpaths(dst)
    mafft = runtime/"bin/mafft"
    mafft.write_text(re.sub(r'(?m)^\s*prefix=/[^\n]*/libexec/mafft$', '    prefix="$(cd "$(dirname "$0")/../libexec/mafft" && pwd)"', mafft.read_text()))
    for f in (prefix/"libexec/mafft").iterdir():
        if f.is_file():
            copy(f,runtime/"libexec/mafft"/f.name)
    (notices/"tools.json").write_text(json.dumps({k:records[k]["version"] for k in tools},indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build",type=Path)
    parser.add_argument("--diamond-source",type=Path)
    args = parser.parse_args()
    work = args.build.resolve()
    prefix = Path(sys.prefix)
    app = work/"stage/oggi.app"
    res = app/"Contents/Resources"
    runtime = res/"runtime"
    notices = res/"Licenses"
    std = Path("lib/python3.11")
    python, = [p for p in (work/"python").glob("cpython-3.11.*-macos-aarch64-none") if not p.is_symlink()]
    if not (work/"site/Bio").is_dir():
        raise ValueError("Missing Python dependencies")
    runtime.mkdir()
    copy(python/"bin/python3.11",runtime/"bin/python3.11")
    ignore = shutil.ignore_patterns("__pycache__","*.pyc","*.pyo",".DS_Store","site-packages",
                                    "config-3.11-darwin","idlelib","ensurepip","turtledemo","tkinter","_tkinter*.so")
    shutil.copytree(python/std,runtime/std,ignore=ignore,symlinks=True)
    config, = (runtime/std).glob("_sysconfigdata*.py")
    config.write_text(config.read_text().replace(str(python),"/runtime")
                      .replace(str(python).removeprefix("/private"),"/runtime"))
    site = runtime/std/"site-packages"
    shutil.copytree(work/"site",site,symlinks=True,ignore=shutil.ignore_patterns("bin","__pycache__","*.pyc",".lock","direct_url.json"))
    for f in (prefix/std/"site-packages").glob("*quickjs*"):
        if f.is_dir():
            shutil.copytree(f,site/f.name,ignore=ignore)
        elif f.suffix==".so":
            copy(f,site/f.name)
    (site/"oggi.pth").write_text("../../../../\n")
    (res/"config.json").write_text('{"runtime":"bundled"}\n')
    for name in ["LICENSE","THIRD_PARTY_NOTICES.md"]:
        copy(ROOT/name,notices/name)
    # Ship only tracked source files, never config, workspace or build caches.
    tracked = subprocess.check_output(["git","ls-files","-z","oggi","orthofinder_hog","legacy_imports","reduce_rs","subcoli_rs"],cwd=ROOT).decode().split("\0")
    for name in tracked + ["oggi/plugins/tbtools_plugins.py", "oggi/plugins/genome_library.py", "oggi/plugins/PluginHost.java"]:
        if not name:
            continue
        dest = Path(name)
        if dest.parts[0] == "legacy_imports":
            dest = dest.relative_to("legacy_imports")
        copy(ROOT/name,res/dest)
    copy(work/"cargo/release/liboggi_subcoli.dylib",res/"oggi/synteny/liboggi_subcoli.dylib")
    subprocess.run(["install_name_tool","-id","@rpath/liboggi_subcoli.dylib",
                    res/"oggi/synteny/liboggi_subcoli.dylib"],check=True)
    for name in ("agat_sp_keep_longest_isoform","agat_sp_extract_sequences","agat_convert_sp_gff2bed"):
        copy(work/"cargo/release"/name,runtime/"bin"/name)
    native_tools(runtime,prefix,notices,args.diamond_source)
    script(runtime/"bin/oggi",'''here="$(cd "$(dirname "$0")" && pwd)"
export PATH="$here:$PATH"
export OGGI_AGENT_TUI_BIN="$here/../../../MacOS/oggi-agents-tui"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONSAFEPATH=1
unset PYTHONHOME PYTHONPATH
exec "$here/python3.11" -I -B -m oggi "$@"
''')
    script(res/"oggi-tui",'''here="$(cd "$(dirname "$0")" && pwd)"
exec "$here/runtime/bin/oggi" agents "$@"
''')
    for f in runtime.rglob("*"):
        if f.is_symlink() and (f.readlink().is_absolute() or not f.resolve(strict=True).is_relative_to(runtime)):
            raise ValueError("Non-portable symlink: "+str(f))
    print("Runtime staged at",runtime)


if __name__ == "__main__":
    main()
