#!/bin/bash
# Build on Apple silicon, with the oggi Conda environment and its package cache.
# Expects HMMER, BLAST+, MAFFT, DIAMOND 2.2.8 and quickjs 1.19.4 in the environment.
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $(uname -sm) == "Darwin arm64" ]] || { echo 'Requires an Apple silicon Mac.' >&2; exit 1; }
export OGGI_PYTHON=${OGGI_PYTHON:-"${CONDA_PREFIX:-$HOME/miniconda3/envs/oggi}/bin/python"}
P="$OGGI_PYTHON"
version=$("$P" -B -c 'import oggi;print(oggi.__version__)')
out="$PWD/dist/oggi-$version-macOS-arm64.dmg"
[[ ! -e "$out" ]] || { echo "Already exists: $out" >&2; exit 1; }
D=$(mktemp -d /tmp/oggi-dmg.XXXXXXXX)
echo "Temporary build: $D"
export PATH="$HOME/.cargo/bin:$PATH"
export MACOSX_DEPLOYMENT_TARGET=14.0
export RUSTFLAGS="--remap-path-prefix=$HOME/.cargo=/cargo --remap-path-prefix=$PWD=/src/oggi --remap-path-prefix=$HOME=/build"
export OGGI_CARGO_TARGET="$D/cargo"
export UV_HTTP_TIMEOUT=180 UV_LINK_MODE=copy
"$P" -m pip install --target "$D/utils" --no-compile uv==0.14.0
uv="$D/utils/bin/uv"
UV_PYTHON_INSTALL_DIR="$D/python" "$uv" python install 3.11.18 --no-bin
"$uv" pip install --python "$P" --target "$D/site" --only-binary :all: -r desktop/macos/runtime-requirements.txt
"$uv" pip install --python "$P" --target "$D/layout" ds-store==1.3.4 mac-alias==2.2.4
curl -fsSL --retry 2 --max-time 600 -o "$D/diamond-2.2.8.tar.gz" https://codeload.github.com/bbuchfink/diamond/tar.gz/refs/tags/v2.2.8
for crate in reduce_rs subcoli_rs; do
    cargo build --release --locked --manifest-path "$crate/Cargo.toml" --target-dir "$OGGI_CARGO_TARGET"
done
app="$D/stage/oggi.app"
desktop/macos/build.sh "$app"
"$P" -B desktop/macos/bundle_runtime.py "$D" --diamond-source "$D/diamond-2.2.8.tar.gz"
"$P" -B packaging/check_desktop.py "$app"
"$P" -B desktop/macos/sign_bundle.py "$app"
"$P" -B desktop/macos/check_bundle.py "$app"
PYTHONPATH="$D/layout" "$P" -B desktop/macos/disk_image.py "$D" "$out"
mkdir "$D/mounted"
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$D/mounted" "$out"
trap 'hdiutil detach "$D/mounted" >/dev/null' EXIT
ditto "$D/mounted/oggi.app" "$D/Installed copy.app"
hdiutil detach "$D/mounted"
trap - EXIT
codesign --verify --deep --strict "$D/Installed copy.app"
"$P" -B desktop/macos/check_bundle.py "$D/Installed copy.app"
(cd dist && shasum -a256 "$(basename "$out")" >"$out.sha256")
echo "Verified: $out"
