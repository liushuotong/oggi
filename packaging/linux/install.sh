#!/bin/sh
# Register the extracted directory for this user. No root access or network needed.
set -eu
root=$(dirname "$(readlink -f "$0")")
path="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$path"
target="$path/oggi.desktop"
if [ -e "$target" ] && ! grep -Fxq 'X-Desktop-File-Install-Version=oggi' "$target"; then
    echo "Existing desktop entry left unchanged: $target" >&2
    exit 1
fi
escaped=$(printf '%s' "$root" | sed 's/[\\"$\x60]/\\\\&/g;s/%/%%/g')
cat > "$target" <<DESKTOP
[Desktop Entry]
Type=Application
Name=oggi
Comment=Plant gene families, synteny and phylogeny
Exec="$escaped/oggi-desktop"
Icon=$root/oggi.png
Terminal=false
Categories=Science;Biology;
X-Desktop-File-Install-Version=oggi
DESKTOP
chmod 644 "$target"
echo "Registered $target"
