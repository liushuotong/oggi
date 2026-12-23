"""Local TBtools-II Pure Java plugins. Installation never executes plugin code."""
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import re
import json
from functools import lru_cache
import zipfile

_lock = threading.Lock()
_MARK = ".oggi-tbtools"
_LIMIT = 2 * 1024**3


def _store():
    return Path.home() / ".local/share/oggi/tbtools"


def runtime():
    mac = Path("/Applications/TBtools-II.app/Contents")
    roots = [mac / "java/app", Path.home() / "Applications/TBtools-II.app/Contents/java/app",
             Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "TBtools-II",
             Path("/opt/TBtools-II"), Path.home() / ".TBtools"]
    configured = os.environ.get("OGGI_TBTOOLS_JAR")
    jars = [Path(configured).expanduser()] if configured else [
        root / name for root in roots if root.is_absolute()
        for name in ("TBtools_JRE1.6.jar", "app/TBtools_JRE1.6.jar", "TBtools.jar")]
    for jar in jars:
        if not jar.is_file():
            continue
        try:
            with zipfile.ZipFile(jar) as host:
                if "Plugin/PluginUtils.class" not in host.namelist():
                    continue
        except (OSError, zipfile.BadZipFile):
            continue
        exe = "java.exe" if sys.platform == "win32" else "java"
        base = jar.parent
        choices = [base.parent.parent / "PlugIns/jre.bundle/Contents/Home/bin" / exe]
        choices += [root / folder / "bin" / exe for root in (base, base.parent) for folder in ("runtime", "jre", "jdk")]
        if os.getenv("JAVA_HOME"):
            choices.append(Path(os.environ["JAVA_HOME"]) / "bin" / exe)
        java = shutil.which("java")
        if java and not (sys.platform == "darwin" and java == "/usr/bin/java"):
            choices.append(Path(java))
        for candidate in choices:
            if candidate.is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate, jar
    return None


def _valid(name):
    return (bool(name) and not name.startswith(".") and name == name.strip()
            and not name.endswith(".") and not PureWindowsPath(name).is_reserved()
            and not any(ord(c) < 32 or c in '/\\:*?"<>|' for c in name))


def _unpack(source, stage):
    if source.suffix.lower() not in (".plugin", ".zip") or not source.is_file():
        raise ValueError("请选择 .plugin 或 .zip 文件 / Select a .plugin or .zip file")
    with zipfile.ZipFile(source) as package:
        entries = package.infolist()
        if len(entries) > 20000 or sum(e.file_size for e in entries) > _LIMIT:
            raise ValueError("插件包过大 / Package exceeds 2 GiB or 20,000 entries")
        for entry in entries:
            parts = entry.filename.rstrip("/").split("/")
            if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
                continue
            if (not all(map(_valid, parts)) or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.flag_bits & 1):
                raise ValueError("插件包含无效路径或加密文件 / Invalid path or encrypted package")
            target = stage.joinpath(*parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(entry) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    roots = list(stage.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise ValueError("请保留单个插件根目录 / Expected one plugin folder")
    folder = roots[0]
    jars = [p for p in folder.iterdir() if p.suffix.lower() == ".jar" and p.is_file()]
    if len(jars) != 1:
        raise ValueError("插件目录需要一个主 JAR / Expected one main JAR")
    with zipfile.ZipFile(jars[0]) as jar:
        if "Plugin/PluginInject.class" not in jar.namelist():
            raise ValueError("缺少插件入口 / Missing Plugin.PluginInject")
    return folder


def _installed(root):
    if not root.exists():
        return {}
    return {p.name: p for p in root.iterdir() if _valid(p.name) and not p.is_symlink()
            and p.is_dir() and (p / _MARK).is_file() and not (p / _MARK).is_symlink()}


def manage(action, value, workspace):
    root = _store()
    with _lock:
        host = runtime()
        installed = _installed(root)
        if action == "install":
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as temp:
                try:
                    folder = _unpack(Path(value), Path(temp))
                except zipfile.BadZipFile as exc:
                    raise ValueError("插件包或 JAR 已损坏 / Invalid plugin archive or JAR") from exc
                dest = root / folder.name
                if dest.exists() or dest.is_symlink():
                    raise ValueError("名称已占用，请先卸载旧版 / Name in use, uninstall the old version first")
                (folder / _MARK).write_text("1")
                folder.rename(dest)
        elif action == "remove":
            if value not in installed:
                raise ValueError("找不到插件 / Plugin not found")
            shutil.rmtree(installed[value])
        elif action != "list":
            raise ValueError("Unknown plugin action")
        return {"items": sorted(_installed(root), key=str.casefold), "available": host is not None,
                "host": str(host[1]) if host else "", "tools": catalog(host)}


_TABLES = {
    "TableTools.transpose": ("转置 TSV 表格", "Transpose a TSV table"),
    "TableTools.melt": ("宽表转三列长表", "Melt a wide TSV into three columns"),
    "TableTools.castLongToWide": ("三列长表转宽表", "Cast a three-column TSV to wide format"),
}


def _env():
    keys = "HOME USER USERNAME USERPROFILE APPDATA LOCALAPPDATA SYSTEMROOT WINDIR COMSPEC TEMP TMP TMPDIR PATH LANG LC_ALL"
    return {k: os.environ[k] for k in keys.split() if k in os.environ}


@lru_cache(maxsize=128)
def _entry(jar, javap, version):
    """Inspect bytecode without loading classes or constructing a panel."""
    with zipfile.ZipFile(jar) as z:
        names = [n for n in z.namelist()
                 if re.fullmatch(r"(?:[A-Za-z_]\w*/)*(?:\w*Core|PluginInject)\.class", n)]
        if not names or len(names) > 32:
            return None
        found = []
        with tempfile.TemporaryDirectory() as temp:
            for n in names:
                if z.getinfo(n).file_size > 4_000_000:
                    continue
                path = Path(temp) / "inspect.class"
                path.write_bytes(z.read(n))
                result = subprocess.run([javap, "-public", str(path)], env=_env(), cwd=temp,
                                        stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode:
                    continue
                for params in re.findall(r"public static (?:void|boolean) process\(([^()]*)\)",
                                         result.stdout.decode(errors="replace")):
                    types = params.split(", ")
                    if (2 <= len(types) <= 5 and len(set(types)) == 1
                            and types[0] in ("java.io.File", "java.nio.file.Path", "java.lang.String")):
                        found.append((n[:-6].replace("/", "."), types[0], len(types) - 1))
        return found[0] if len(found) == 1 else None


def _adapter(folder, host):
    try:
        jar, = [p for p in folder.iterdir() if p.suffix.lower() == ".jar" and not p.is_symlink()]
        st = jar.stat()
        javap = host[0].with_name("javap.exe" if sys.platform == "win32" else "javap")
        return _entry(jar, javap, (st.st_ino, st.st_mtime_ns, st.st_size))
    except (zipfile.BadZipFile, OSError, ValueError, subprocess.TimeoutExpired, RuntimeError):
        return None


def catalog(host):
    tools = []
    if host:
        with zipfile.ZipFile(host[1]) as z:
            if "biocjava/rpc/handler/TableToolsHandler.class" in z.namelist():
                tools.extend(dict(name=k, zh=zh, en=en, inputs=1, builtin=True)
                             for k, (zh, en) in _TABLES.items())
    for name, folder in sorted(_installed(_store()).items()):
        adapter = _adapter(folder, host) if host and name not in _TABLES else None
        count = adapter[2] if adapter else 0
        tools.append(dict(name=name, inputs=count, builtin=False,
                          zh=f"{count} 个输入文件 → 1 个结果文件" if count else "未识别到后台接口",
                          en=f"{count} input file(s) → 1 output" if count else "No supported headless entry"))
    return tools


def description():
    return json.dumps(catalog(runtime()), ensure_ascii=False)[:12000]


def add_parser(sp):
    p = sp.add_parser("tbtools-plugin", help="Run a local TBtools plugin without a window")
    p.add_argument("--plugin", required=True, help="Exact installed name or TableTools operation")
    p.add_argument("--input", required=True, action="append", help="Workspace file, repeat in argument order")
    p.add_argument("-o", "--output", required=True, help="New workspace output file")
    p.set_defaults(func=run)
    return p


def prepare(args, workspace):
    host = runtime()
    if not host:
        raise ValueError("需要 TBtools-II 和 JDK 11+ / Install TBtools-II and JDK 11+")
    if args.plugin in _TABLES:
        with zipfile.ZipFile(host[1]) as z:
            if "biocjava/rpc/handler/TableToolsHandler.class" not in z.namelist():
                raise ValueError("TBtools-II lacks TableToolsHandler")
        count, call = 1, ["--table", args.plugin]
    else:
        folder = _installed(_store()).get(args.plugin)
        adapter = _adapter(folder, host) if folder else None
        if not adapter:
            raise ValueError("插件未安装或无后台接口 / Missing plugin or unsupported headless entry")
        cls, kind, count = adapter
        call = [str(folder), cls, kind]
    if len(args.input) != count:
        raise ValueError(f"{args.plugin} requires {count} input file(s)")
    root = workspace.resolve()
    paths = [(root / p).resolve() for p in [*args.input, args.output]]
    if not all(p.is_relative_to(root) for p in paths):
        raise ValueError("TBtools paths must stay inside the workspace")
    if (root / args.output).is_symlink() or paths[-1].exists() or paths[-1] in paths[:-1]:
        raise ValueError(f"Choose a new output file: {args.output}")
    return host, call, paths[:-1], paths[-1]


def run(args):
    host, call, sources, dest = prepare(args, Path.cwd())
    java, jar = host
    if any(not p.is_file() for p in sources):
        raise ValueError("Expected regular input files")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        work = Path(temp)
        inputs = []
        for i, src in enumerate(sources):
            # Third-party processors receive working copies, never the source files.
            clone = work / str(i) / src.name
            clone.parent.mkdir()
            shutil.copyfile(src, clone)
            inputs.append(str(clone))
        output = work / "result" / dest.name
        output.parent.mkdir()
        proc = subprocess.run([java, "-Djava.awt.headless=true", "-cp", jar,
                               Path(__file__).with_name("PluginHost.java"), *call, *inputs, str(output)],
                              cwd=work, env=_env(), stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode or output.is_symlink() or not output.is_file() or not output.stat().st_size:
            raise ValueError(f"{args.plugin}: failed or no output produced")
        with output.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    print(json.dumps({"plugin": args.plugin, "output": args.output, "bytes": dest.stat().st_size},
                     ensure_ascii=False))
