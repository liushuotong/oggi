#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python_bin=${OGGI_PYTHON:-"${CONDA_PREFIX:-$HOME/miniconda3/envs/oggi}/bin/python"}
version=$("$python_bin" -B -c 'from oggi._version import __version__; print(__version__)')
dest=${1:-"$HOME/Applications/oggi.app"}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/oggi.app"
res="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$res" "$work/oggi.iconset"
"$python_bin" -B - "$res" "$(command -v node || true)" <<'PY'
import sys, json, pathlib, shutil, shlex
import oggi.agents.tui_bridge
P = pathlib.Path
root = P(sys.argv[1])
from oggi.agents.tools.registry import GROUPS, LEGACY_TBTOOLS
from oggi.agents.tools.categories import catalog
(root/"categories.json").write_text(json.dumps(catalog(desktop=True)))
(root/'tools.json').write_text(json.dumps([dict(name=k,tools=[n for n in (*native,*external) if n not in LEGACY_TBTOOLS]) for k,(native,external) in GROUPS.items()]))
bins = [P(sys.executable).parent, P.home()/'.local/bin', P('/opt/homebrew/bin'), P('/usr/local/bin')]
if sys.argv[2]: bins.append(P(sys.argv[2]).parent)
(root/'config.json').write_text(json.dumps(dict(python=sys.executable, folder=str(P.cwd()), bin=':'.join(map(str,bins)))))
launcher = root/'oggi-tui'
launcher.write_text("""#!/bin/bash
set -eu
resources="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$resources"
export OGGI_AGENT_TUI_BIN="$resources/../MacOS/oggi-agents-tui"
export PATH=""" + shlex.quote(str(P(sys.executable).parent)) + """:$PATH
exec """ + shlex.quote(sys.executable) + """ -B -P -m oggi agents "$@"
""")
launcher.chmod(0o755)
shutil.copytree('oggi',root/'oggi',ignore=shutil.ignore_patterns('target','__pycache__','.DS_Store','.pytest_cache'))
PY
cp assets/oggi/oggi-1600.png "$res/dark.png"
for n in 16 32 128 256 512; do
  sips -z "$n" "$n" "$res/dark.png" --out "$work/oggi.iconset/icon_${n}x$n.png" >/dev/null
  sips -z "$((2*n))" "$((2*n))" "$res/dark.png" --out "$work/oggi.iconset/icon_${n}x$n@2x.png" >/dev/null
done
iconutil -c icns "$work/oggi.iconset" -o "$res/oggi.icns"
cat >"$app/Contents/Info.plist" <<PLIST
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.oggi.desktop</string>
<key>CFBundleExecutable</key><string>oggi</string>
<key>CFBundleName</key><string>oggi</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>oggi</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>$version</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
cargo_target=${OGGI_CARGO_TARGET:-"$PWD/oggi/agents/target"}
cargo_bin=$(command -v cargo || echo "$HOME/.cargo/bin/cargo")
"$cargo_bin" build --locked --release --manifest-path oggi/plugins/tables_rs/Cargo.toml --target-dir "$cargo_target" --bin oggi-tables
mkdir -p "$res/bin"
cp "$cargo_target/release/oggi-tables" "$res/bin/"
codesign --force --sign - "$res/bin/oggi-tables"
"$cargo_bin" build --locked --release --manifest-path oggi/agents/Cargo.toml --target-dir "$cargo_target" --bin oggi-agents-tui
"$cargo_bin" build --locked --release --manifest-path tbtools_rs/Cargo.toml --target-dir "$cargo_target"
mkdir -p "$res/bin"
cp "$cargo_target/release/oggi-tbtools" "$res/bin/"
codesign --force --sign - "$res/bin/oggi-tbtools"
cp "$cargo_target/release/oggi-agents-tui" "$app/Contents/MacOS/"
codesign --force --sign - "$app/Contents/MacOS/oggi-agents-tui"
"$python_bin" -B desktop/electron/build.py mac "$app"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
mkdir -p "$(dirname "$dest")"
if [[ -e "$dest" ]]; then
  [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist") == org.oggi.desktop ]] || exit 1
  mv "$dest" "$work/previous.app"
fi
mv "$app" "$dest" || { mv "$work/previous.app" "$dest"; exit 1; }
echo "$dest"
