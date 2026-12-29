#!/bin/sh
# For working on the app: puts this folder's copy in your own app drawer, without a package.
set -e
cd "$(dirname "$0")/.."
slug=$(/usr/bin/python3 -B -c 'from ytconverter import meta; print(meta.SLUG)')
id=$(/usr/bin/python3 -B -c 'from ytconverter import meta; print(meta.APP_ID)')
share="$HOME/.local/share"
mkdir -p "$HOME/.local/bin" "$share/applications"
ln -sfn "$PWD/launcher.sh" "$HOME/.local/bin/$slug"
install -Dm644 icon.svg "$share/icons/hicolor/scalable/apps/$id.svg"
packaging/desktop-entry.sh "$HOME/.local/bin/$slug" > "$share/applications/$id.desktop"
desktop-file-validate "$share/applications/$id.desktop"
gtk-update-icon-cache -q -f -t "$share/icons/hicolor" || true
update-desktop-database "$share/applications" || true
echo "installed $slug"
