"""Local-only desktop diagnostics. No shell, account queries or environment changes."""
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

CORE = {"oggi": "oggi", "numpy": "numpy", "scipy": "scipy", "pandas": "pandas",
        "biopython": "Bio", "quickjs": "quickjs", "scikit-learn": "sklearn",
        "networkx": "networkx", "hdbscan": "hdbscan"}
OPTIONAL = {"pyhmmer": "pyhmmer", "matplotlib": "matplotlib", "mcp": "mcp",
            "json5": "json5"}
if sys.platform == "win32":
    CORE["pyhmmer"] = OPTIONAL.pop("pyhmmer")
else:
    CORE.update({"PyJWT": "jwt", "cryptography": "cryptography"})

TOOLS = ("diamond", "mcl", "hmmsearch", "blastp", "makeblastdb", "cd-hit", "mmseqs",
         "mafft", "trimal", "iqtree", "iqtree2", "iqtree3", "FastTree", "astral4",
         "busco", "orthofinder", "MCScanX", "wgdi", "meme", "git")


def _package(name, module):
    result = dict(name=name, optional=name in OPTIONAL, status="ok", version="")
    try:
        loaded = importlib.import_module(module)
        version = getattr(loaded, "__version__", None)
        if version is None:
            try:
                version = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                pass
        result["version"] = str(version or "")
    except ModuleNotFoundError as exc:
        # An installed module can itself depend on a missing package.
        result["status"] = "missing" if exc.name == module else "error"
    except (Exception, SystemExit):
        result["status"] = "error"
    return result


def _probe(active_root, commands_only=False):
    # -I intentionally ignores PYTHONPATH. Restore only the known application
    # root, not the workspace, for an app using a shared Conda interpreter.
    if active_root:
        sys.path.insert(0, active_root)
    modules = {"oggi": "oggi"} if commands_only else {**CORE, **OPTIONAL}
    packages = [_package(name, module) for name, module in modules.items()]
    module = sys.modules.get("oggi")
    commands = set(getattr(module, "NATIVE_PARSERS", {})) | set(getattr(module, "TOOL_CLIS", {}))
    return dict(version=platform.python_version(), oggi=packages[0]["version"],
                packages=packages, commands=sorted(commands))


def _interpreters(home):
    yield Path(sys.executable), True
    roots = [home / folder for folder in ("miniconda3", "anaconda3", "miniforge3", "mambaforge", ".conda")]
    roots += [Path("/opt/miniconda3"), Path("/opt/anaconda3"), Path("/opt/homebrew/Caskroom/miniforge/base")]
    if os.name == "nt":
        roots += [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / name
                  for name in ("miniconda3", "anaconda3")]
    prefixes = [root / "envs" / "oggi" for root in roots]
    try:
        for line in (home / ".conda/environments.txt").read_text(encoding="utf-8").splitlines():
            path = Path(line.strip())
            if path.is_absolute() and path.name == "oggi" and not path.anchor.startswith("\\\\"):
                prefixes.append(path)
    except (OSError, UnicodeError):
        pass
    seen = set()
    for prefix in prefixes:
        try:
            path = prefix / ("python.exe" if os.name == "nt" else "bin/python")
            if not (prefix / "conda-meta/history").is_file() or not path.is_file():
                continue
            resolved = prefix.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield path, False
        except (OSError, RuntimeError):
            continue


def tool_path(python):
    folders = [python.parent]
    if os.name == "nt":
        folders += [python.parent / "Scripts", python.parent / "Library/bin"]
    return os.pathsep.join(map(str, folders))


def _inspect(python, active, *, commands_only=False):
    # For a named Conda environment, do not credit the app's own bundled tools.
    search = os.environ.get("PATH", "") if active else tool_path(python)
    tools = [dict(name=name, path=shutil.which(name, path=search) or "") for name in TOOLS]
    result = dict(label="Active" if active else "Conda oggi", active=active, python=str(python),
                  tools=tools, packages=[], commands=[], version="", oggi="", error="")
    keys = ("HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
            "LOCALAPPDATA", "APPDATA", "LANG", "LC_ALL")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(PATH=search, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    script = Path(__file__).resolve()
    try:
        argv = [str(python), "-I", "-B", str(script), str(script.parents[3]) if active else ""]
        if commands_only:
            argv.append("--commands-only")
        proc = subprocess.run(argv,
                              env=env, cwd=python.parent, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=25, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(proc.stdout)
        result.update({key: data[key] for key in ("version", "oggi", "packages", "commands")})
    except subprocess.TimeoutExpired:
        result["error"] = "Timeout"
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        result["error"] = "Interpreter check failed"
    return result


def _summary(environments, workspace, writable, zh):
    def tr(chinese, english):
        return chinese if zh else english

    lines = [tr("工作区", "Workspace") + " · " + workspace,
             tr("可写", "Writable") if writable else tr("不可写", "Not writable")]
    for item in environments:
        title = tr("当前运行环境", "Active environment") if item["active"] else item["label"]
        lines.extend(["", title, item["python"]])
        if item["error"]:
            lines.append(tr("检查超时" if item["error"] == "Timeout" else "解释器检查失败", item["error"]))
            continue
        lines.append(f'Python {item["version"]} · oggi {item["oggi"] or "—"}')
        for optional, label in [(False, tr("必需包", "Required")), (True, tr("可选包", "Optional"))]:
            group = [p for p in item["packages"] if p["optional"] == optional]
            good = sum(p["status"] == "ok" for p in group)
            lines.append(f"{label} · {good}/{len(group)} " + tr("可导入", "imported"))
            for status, reason in [("missing", tr("缺少", "Missing")), ("error", tr("导入失败", "Import failed"))]:
                errors = [p["name"] for p in group if p["status"] == status]
                if errors:
                    lines.append(reason + " · " + ", ".join(errors))
        tools = [t["name"] for t in item["tools"] if t["path"]]
        lines.append(tr("找到的工具", "Tools found") + f' · {len(tools)}/{len(item["tools"])}')
        lines.extend(", ".join(tools[i:i+5]) for i in range(0, len(tools), 5))
    return "\n".join(lines)


def report(workspace):
    workspace = Path(workspace)
    writable = workspace.is_dir() and os.access(workspace, os.W_OK | os.X_OK)
    environments = [_inspect(python, active) for python, active in _interpreters(Path.home())]
    from .environment import current
    return dict(workspace=str(workspace), writable=writable, environments=environments,
                execution=current(),
                text=_summary(environments, str(workspace), writable, False),
                zh=_summary(environments, str(workspace), writable, True))


if __name__ == "__main__":
    print(json.dumps(_probe(sys.argv[1], "--commands-only" in sys.argv[2:])))
