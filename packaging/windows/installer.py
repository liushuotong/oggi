"""Build the per-user Windows installer on macOS or Linux with NSIS 3.

    python3 packaging/windows/installer.py build/cross/windows/oggi dist/oggi-setup.exe 3.3.0

Pass only a clean, staged distribution. Use makensis from PATH or extract a
Homebrew bottle in build/cross/nsis/makensis/<version>. No source files or
uninstall manifests are read from the destination machine.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def mark(target):
    sizes = (16, 24, 32, 48, 64, 128)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    body = bytearray()
    for size in sizes:
        png = (ROOT / f"assets/oggi/oggi-{size}.png").read_bytes()
        offset = 6 + 16 * len(sizes) + len(body)
        header += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), offset)
        body.extend(png)
    target.write_bytes(header + body)


def manifest(root, files, remove):
    """Enumerate once. Never let NSIS expand wildcards or remove whole trees."""
    for name in ("oggi.exe", "oggi-desktop.exe", "runtime/pythonw.exe"):
        if not (root / name).is_file():
            raise ValueError(f"Missing {name} in staged distribution")
    seen = {"uninstall.exe"}
    installs, deletes, directories = [], [], []
    for folder, dirs, names in os.walk(root):
        rel = Path(folder).relative_to(root)
        dirs.sort()
        dest = "$INSTDIR" if not rel.parts else "$INSTDIR\\" + str(rel).replace("/", "\\")
        installs.append(f'SetOutPath "{dest}"')
        if rel.parts:
            directories.append(f'RMDir "{dest}"')
        for name in dirs + sorted(names):
            item = rel / name
            key = str(item).casefold()
            if (key in seen or (root / item).is_symlink() or name.endswith((" ", "."))
                    or re.search(r'[\x00-\x1f"<>:*?|$\\]', name)
                    or name in (".DS_Store", ".git", ".env", ".oggi", ".ssh", ".codex")):
                raise ValueError(f"Unexpected or unsafe distribution entry: {item}")
            seen.add(key)
            if name in dirs:
                continue
            if not (root / item).is_file():
                raise ValueError(f"Not a regular file: {item}")
            installs.append(f'File "${{SOURCE}}/{item}"')
            deletes.append(f'Delete "{dest}\\{name}"')
    files.write_text("\n".join(installs) + "\n", encoding="utf-8-sig")
    remove.write_text("\n".join(deletes + directories[::-1]) + "\n", encoding="utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    source, output = args.payload.resolve(), args.output.resolve()
    if source in output.parents or not re.fullmatch(r"[A-Za-z0-9_.+-]+", args.version):
        parser.error("Invalid output location or version")
    output.parent.mkdir(exist_ok=True, parents=True)
    env = os.environ.copy()
    local = sorted((ROOT / "build/cross/nsis/makensis").glob("*/bin/makensis"))
    if local:
        compiler = local[-1]
        env["NSISDIR"] = str(compiler.parents[1] / "share/nsis")
    elif shutil.which("makensis"):
        compiler = "makensis"
    else:
        parser.error("NSIS 3 makensis is required")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        files, remove, icon = folder/"files.nsh", folder/"remove.nsh", folder/"oggi.ico"
        manifest(source, files, remove)
        mark(icon)
        subprocess.run([compiler, "-V2", f"-DVERSION={args.version}", f"-DSOURCE={source}",
                        f"-DOUTPUT={output}", f"-DFILES={files}", f"-DREMOVE={remove}",
                        f"-DMARK={icon}", Path(__file__).with_name("desktop.nsi").resolve()],
                       env=env, check=True)
    print(output)


if __name__ == "__main__":
    main()
