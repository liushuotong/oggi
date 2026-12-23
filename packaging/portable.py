"""Assemble a relocatable desktop using an isolated Python runtime and native tools."""
from pathlib import Path
import argparse
import hashlib
import os
import shutil
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CROSS = ROOT / "build/cross"
NATIVE = ("oggi-agents-tui", "agat_sp_keep_longest_isoform", "agat_sp_extract_sequences", "agat_convert_sp_gff2bed")


def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst)
    dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)


def package_code(bundle,site):
    tracked = subprocess.check_output(["git","ls-files","-z","oggi","orthofinder_hog","legacy_imports",
                                       "reduce_rs","subcoli_rs"],cwd=ROOT).decode().split("\0")
    for name in tracked:
        if not name:continue
        dest=Path(name)
        if dest.parts[0]=="legacy_imports":dest=dest.relative_to("legacy_imports")
        copy(ROOT/name,site/dest)
    for f in ["agents/agents/"+name+".py" for name in ("table_inspect","chat_records","chat_titles","desktop_info","desktop_workflow","diagnostics","environment","family_design","link")] + [
            "agents/research/cycle.py","agents/research/desktop.py","agents/llm/antigravity.py","agents/llm/desktop_profiles.py","agents/llm/usage_log.py","agents/tools/categories.py","plugins/utilities.py","plugins/skill_actions.py",
            "plugins/tbtools_plugins.py", "plugins/genome_library.py", "plugins/PluginHost.java"]:
        copy(ROOT/"oggi"/f,site/"oggi"/f)
    for f in (ROOT/"oggi/desktop").iterdir():
        if f.suffix==".py" or f.name=="mark.png":copy(f,site/"oggi/desktop"/f.name)
    for name in ["LICENSE","THIRD_PARTY_NOTICES.md"]:copy(ROOT/name,bundle/name)


def windows(bundle):
    native=CROSS/"windows-native"
    tools=CROSS/"windows-tools"
    site=bundle/"runtime/Lib/site-packages"
    for f in ["python.exe","pythonw.exe"]:
        if not (bundle/"runtime"/f).is_file():raise ValueError("Missing "+f)
    for name in ("oggi.exe",):copy(native/name,bundle/name)
    for name in [*(n+".exe" for n in NATIVE),"oggi_subcoli.dll"]:copy(native/name,bundle/"bin"/name)
    for name in ["diamond.exe","DIAMOND-LICENSE.txt","mcl/mcl.exe","mcl/cygwin1.dll","mcl/COPYING"]:
        copy(tools/name,bundle/"bin"/name)
    for folder in CROSS.glob("winbuild.*/clang64/share/licenses"):
        shutil.copytree(folder,bundle/"licenses/toolchain",dirs_exist_ok=True)
    package_code(bundle,site)
    (bundle/"Install.txt").write_text("""oggi 3.3.0 | Windows x64

解压整个文件夹，双击 oggi-desktop.exe 打开桌面版。双击 oggi.exe 打开终端版。
请勿单独移动 exe 文件。模型和密钥在设置中配置。使用外部工具前，请先安装对应程序和数据库。

Extract the whole folder before opening oggi-desktop.exe. Keep bin and runtime next to it.
Open oggi.exe for the terminal, or run oggi.exe --help in PowerShell for CLI commands.
Includes Python, Electron, the Rust tools, DIAMOND, PyHMMER and MCL. Additional tools and databases
depend on the workflow. Git and Codex integrations require separate installations.
""",encoding="utf-8-sig")


def linux(bundle,work):
    runtime=bundle/"runtime"
    if not runtime.exists():
        shutil.copytree(work/"sys/python",runtime,symlinks=True,ignore=shutil.ignore_patterns(
            "site-packages","include","__pycache__","*.pyc","pip*","idle3*","2to3*","pydoc3*","python*-config"))
    site=runtime/"lib/python3.11/site-packages"
    if not site.exists():
        shutil.copytree(work/"site",site,symlinks=True,ignore=shutil.ignore_patterns("bin","__pycache__","*.pyc",".lock"))
    for name in NATIVE:copy(work/"rust/x86_64-unknown-linux-musl/release"/name,bundle/"bin"/name)
    shutil.copytree(work/"linux-tools",bundle,dirs_exist_ok=True,symlinks=True)
    package_code(bundle,site)
    for name in ("oggi","oggi-desktop","install.sh","Install.txt"):
        copy(ROOT/"packaging/linux"/name,bundle/name)
    copy(ROOT/"assets/oggi/oggi-128.png",bundle/"oggi.png")


def verify(folder):
    private=[str(Path.home()).encode(),str(ROOT).encode(),b"/private/var/folders/"]
    for f in folder.rglob("*"):
        if f.is_symlink():
            if f.readlink().is_absolute() or not f.resolve(strict=True).is_relative_to(folder):
                raise ValueError(f"Non-portable link: {f}")
        elif f.is_file():
            if f.name in {".env","AGENTS.md",".DS_Store","api.json",".gitconfig"} or any(s in f.read_bytes() for s in private):
                raise ValueError(f"Unexpected local content: {f}")
    print("Staged",folder,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform",choices=("windows","linux"))
    parser.add_argument("--work",type=Path)
    parser.add_argument("--archive",type=Path)
    opt=parser.parse_args()
    folder=CROSS/opt.platform/"oggi"
    if opt.platform=="windows":windows(folder)
    else:linux(folder,opt.work)
    subprocess.run([sys.executable,"-B",ROOT/"desktop/electron/build.py",opt.platform,folder],check=True)
    verify(folder)
    if opt.archive:
        if opt.archive.exists():raise FileExistsError(opt.archive)
        if opt.platform=="windows":
            with zipfile.ZipFile(opt.archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(folder.rglob("*")):
                    if f.is_file():z.write(f,f.relative_to(folder.parent))
        else:
            def info(h):
                h.uid=h.gid=0
                h.uname=h.gname="root"
                return h
            with tarfile.open(opt.archive,"x:gz",compresslevel=5) as t:t.add(folder,"oggi",filter=info)
        print(opt.archive,hashlib.sha256(opt.archive.read_bytes()).hexdigest())
