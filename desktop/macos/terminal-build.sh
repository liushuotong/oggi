# Sourced by build.sh. Only build SwiftTerm's macOS library, excluding the
# portable graphics packages for other platforms and the example programs.
terminal_revision=2ac12e98beadedc67cd56e622285a38f369075b8
terminal_cache="${XDG_CACHE_HOME:-$HOME/Library/Caches}/oggi/SwiftTerm"
terminal_lib="$terminal_cache/$terminal_revision-static-$(uname -m)-$(swiftc -version 2>&1 | head -1 | shasum | cut -c1-12)"
if [[ ! -f "$terminal_lib/libSwiftTerm.a" ]]; then
  mkdir -p "$terminal_cache"
  (
    set -e
    scratch=$(mktemp -d "$terminal_cache/build.XXXXXXXX")
    trap 'rm -rf "$scratch"' EXIT
    cd "$scratch"
    git -c advice.detachedHead=false clone -q --depth 1 --branch v1.99.6 https://github.com/migueldeicaza/SwiftTerm.git source
    cd source
    [[ $(git rev-parse HEAD) == "$terminal_revision" ]] || exit 1
    swiftc Sources/SwiftTermBuildInfoGenerator/*.swift -o ../generator
    ../generator "$PWD" "$scratch/BuildInfo.swift" "$scratch/Terminfo.swift"
    mkdir ../library
    cp LICENSE ../library/SwiftTerm-LICENSE
    find Sources/SwiftTerm -name '*.swift' > ../sources
    swiftc -target "$(uname -m)-apple-macos14.0" -module-name SwiftTerm -j 4 -enable-batch-mode \
      -parse-as-library -c -emit-module -emit-module-path ../library/SwiftTerm.swiftmodule \
      @../sources ../BuildInfo.swift ../Terminfo.swift
    xcrun libtool -static -o ../library/libSwiftTerm.a ./*.o
    mv ../library "$terminal_lib"
  )
fi
cp "$terminal_lib/SwiftTerm-LICENSE" "$res/"
