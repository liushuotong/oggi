"""Overlay a verified Electron distribution onto a staged oggi payload."""
from pathlib import Path
import json,plistlib,shutil,sys,os,subprocess
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(src,dst)

def stage_computer_use(res, *, prebuilt=None):
    native=HERE/"native"
    output=res.parent/"MacOS/oggi-computer-use"
    output.parent.mkdir(parents=True,exist_ok=True)
    if prebuilt:
        copy(Path(prebuilt),output)
    else:
        subprocess.run(["xcrun","swiftc","-parse-as-library","-swift-version","6","-O",
                        "-target","arm64-apple-macosx14.0",*sorted(native.glob("*.swift")),"-o",output],check=True)
    subprocess.run(["codesign","--force","--sign","-","--timestamp=none",output],check=True)
    for name in ("LICENSE.deepseek","LICENSE.cua-driver"):
        copy(native/name,res/"Licenses"/name)

def stage_frontend(platform,res):
    for f in ["package.json","main.cjs","preload.cjs","popout.html","services/terminals.cjs","services/chat-state.cjs","services/computer-use.cjs","services/computer-browser.cjs","services/computer-dom.cjs","services/prepare-pty.cjs","index.html","build/ui.js","build/ui.css","build/catalog.json"]:
        copy(HERE/f,res/"app"/f)
    # Only ship the native binding for the target, not all development dependencies.
    pty=HERE/"node_modules/node-pty"
    dest=res/"app/node_modules/node-pty"
    for name in ("package.json","LICENSE"):
        copy(pty/name,dest/name)
    shutil.copytree(pty/"lib",dest/"lib",dirs_exist_ok=True,ignore=shutil.ignore_patterns("*.map","test","*.test.js"))
    arch={"mac":"darwin-arm64","windows":"win32-x64","linux":"linux-x64"}[platform]
    native=Path("prebuilds")/arch
    if not (pty/native).exists():
        native=Path("build/Release")
    if not (pty/native/("conpty.node" if platform=="windows" else "pty.node")).is_file():
        raise RuntimeError(f"Missing node-pty binding for {arch}. Build on the target platform.")
    shutil.copytree(pty/native,dest/native,dirs_exist_ok=True,ignore=shutil.ignore_patterns("obj*","*.pdb"))
    if platform=="mac":
        (dest/native/"spawn-helper").chmod(0o755)
        for binary in ("pty.node","spawn-helper"):
            subprocess.run(["codesign","--force","--sign","-","--timestamp=none",dest/native/binary],check=True)
    copy(HERE/"node_modules/flexlayout-react/LICENSE",res/"Licenses/FlexLayout-LICENSE")

LEGACY_ADAPTERS = ("PluginHost.java", "tbtools_plugins.py", "tbtools.py")


def stage_sources(site):
    """The app and its CLI use the same Python package, including new modules."""
    package = site/"oggi"
    # Copy source files only. Preserve staged native libraries, avoid collecting
    # local build products and unrelated untracked workspace data.
    paths = subprocess.check_output(["git","ls-files","-z","oggi"],cwd=ROOT).decode().split("\0")
    for name in paths:
        if not name or not (ROOT/name).is_file():
            continue
        if Path(name).parent == Path("oggi/plugins") and Path(name).name in LEGACY_ADAPTERS:
            continue
        copy(ROOT/name,site/name)
    if not (package/"agents/entrypoints/study.py").is_file():
        raise RuntimeError("Incomplete desktop sources: missing research CLI entry point")
    for name in LEGACY_ADAPTERS:
        (package/"plugins"/name).unlink(missing_ok=True)
    for name in ("__main__.py","app.py","canvas.py","design.py","panels.py","widgets.py","mark.png"):
        (package/"desktop"/name).unlink(missing_ok=True)


def stage(platform,source,bundle):
    if platform=="mac":
        contents=bundle/"Contents"
        mac=source/"Electron.app/Contents"
        res=contents/"Resources"
        subprocess.run(["ditto", mac/"Frameworks", contents/"Frameworks"],check=True)
        shutil.copytree(mac/"Resources",res,dirs_exist_ok=True,ignore=shutil.ignore_patterns("default_app.asar","electron.icns"))
        copy(mac/"MacOS/Electron",contents/"MacOS/oggi")
        for name in ["LICENSE","LICENSES.chromium.html"]:copy(source/name,res/"Licenses"/("Electron-"+name))
        plist=plistlib.loads((mac/"Info.plist").read_bytes())
        plist.pop("ElectronAsarIntegrity",None)
        plist.update(CFBundleName="oggi",CFBundleDisplayName="oggi",CFBundleIdentifier="org.oggi.desktop",
                     CFBundleExecutable="oggi",CFBundleIconFile="oggi.icns",CFBundleVersion="3.3.0",
                     CFBundleShortVersionString="3.3.0",LSMinimumSystemVersion="14.0")
        (contents/"Info.plist").write_bytes(plistlib.dumps(plist))
        site=res
        runtime=res/"runtime"
    else:
        win=platform=="windows"
        target=bundle if win else bundle/"desktop"
        shutil.copytree(source,target,dirs_exist_ok=True,symlinks=True,
            ignore=shutil.ignore_patterns("default_app.asar","electron.exe","LICENSE"))
        copy(source/"LICENSE",target/"LICENSE.electron")
        if win:copy(source/"electron.exe",bundle/"oggi-desktop.exe")
        else:
            copy(ROOT/"packaging/linux/oggi-desktop",bundle/"oggi-desktop")
            (target/"electron").chmod(0o755)
        res=target/"resources"
        runtime=bundle/"runtime"
        site=runtime/("Lib" if win else "lib/python3.11")/"site-packages"
    stage_frontend(platform,res)
    if platform=="mac":stage_computer_use(res)
    stage_sources(site)
    for pattern in ("lib/tcl8*","lib/tk8*","lib/tcl9*","lib/tk9*","lib/libtk*.dylib","lib/libtcl*.dylib","lib/python3.11/tkinter","lib/python3.11/lib-dynload/_tkinter*","Lib/tkinter","DLLs/_tkinter.pyd","DLLs/tk*.dll","DLLs/tcl*.dll","tcl"):
        for path in runtime.glob(pattern):
            if path.is_dir() and not path.is_symlink():shutil.rmtree(path)
            else:path.unlink()
    if platform=="mac":
        subprocess.run(["codesign","--force","--deep","--sign","-","--timestamp=none",str(bundle)],check=True)
        subprocess.run(["codesign","--verify","--deep","--strict",str(bundle)],check=True)

if __name__=="__main__":
    stage(sys.argv[1],Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())
