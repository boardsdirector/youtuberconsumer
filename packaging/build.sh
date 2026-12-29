#!/bin/bash
# Builds both installers into dist/. Usage: build.sh CACHE_FOLDER GITHUB_OWNER
# PARTS_URL in the environment makes a test installer that gets the parts from somewhere else.
# CACHE_FOLDER needs, once: nsis/ (unpacked nsis + nsis-common), nscurl/ (NScurl.zip), 7zr.exe.
set -euo pipefail
cd "$(dirname "$0")/.."
cache=$(realpath "$1"); owner=$2
sed -i "s/^OWNER = \"[^\"]*\"/OWNER = \"$owner\"/" ytconverter/meta.py
get() { /usr/bin/python3 -B -c "from ytconverter import meta; print(meta.$1)"; }
name=$(get NAME) slug=$(get SLUG) id=$(get APP_ID) version=$(get VERSION) runtime=$(get RUNTIME) repo=$(get REPO_URL)
parts=runtime-win64-$runtime.7z
[ -f "$cache/$parts" ] || /usr/bin/python3 -B packaging/windows_runtime.py "$cache"
stage=$(mktemp -d); trap 'rm -rf "$stage"' EXIT
rm -rf dist; mkdir -p dist

# ---- Ubuntu
deb=$stage/deb; app=$deb/usr/share/$slug
mkdir -p "$app/ytconverter" "$deb/usr/bin" "$deb/usr/share/applications" "$deb/usr/share/doc/$slug" "$deb/DEBIAN"
install -m644 ytconverter/*.py "$app/ytconverter/"
install -m755 launcher.sh "$app/launcher.sh"
ln -s "../share/$slug/launcher.sh" "$deb/usr/bin/$slug"
packaging/desktop-entry.sh "$slug" > "$deb/usr/share/applications/$id.desktop"
install -Dm644 icon.svg "$deb/usr/share/icons/hicolor/scalable/apps/$id.svg"
chmod 644 "$deb/usr/share/applications/$id.desktop"
cat > "$deb/usr/share/doc/$slug/copyright" <<C
$name
Source: $repo
The app fetches yt-dlp (Unlicense) and Deno (MIT) on first start; neither is in this package.
C
chmod 644 "$deb/usr/share/doc/$slug/copyright"
install -m644 README.md "$deb/usr/share/doc/$slug/README.md"
cat > "$deb/DEBIAN/control" <<C
Package: $slug
Version: $version
Section: video
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.14), gir1.2-adw-1 (>= 1.5), ffmpeg, ca-certificates
Maintainer: $owner <$owner@users.noreply.github.com>
Homepage: $repo
Installed-Size: $(du -sk "$deb/usr" | cut -f1)
Description: save YouTube videos and audio
 Downloads videos and audio in their original quality or in compact formats.
 On first start it fetches yt-dlp and Deno from PyPI into your home folder.
C
find "$deb" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group -Zxz --build "$deb" "dist/${slug}_${version}_all.deb" >/dev/null

# ---- Windows
win=$stage/win; mkdir -p "$win/app/ytconverter" "$win/app/licenses"
install -m644 ytconverter/*.py "$win/app/ytconverter/"
install -m644 packaging/run.pyw "$win/app/"
cp "$cache"/nscurl/LICENSE*.md "$win/app/licenses/"
echo "The installer unpacks with 7zr.exe from 7-Zip, GNU LGPL: https://www.7-zip.org" > "$win/app/licenses/7-Zip.txt"
/usr/bin/python3 -B packaging/icons.py "$win"; mv "$win/icons" "$win/app/icons"
sha=$(sha256sum "$cache/$parts" | cut -d' ' -f1)
NSISDIR=$cache/nsis/usr/share/nsis "$cache/nsis/usr/bin/makensis" -V2 \
    "-DNAME=$name" "-DSLUG=$slug" "-DVERSION=$version" "-DOWNER=$owner" "-DREPO_URL=$repo" "-DRUNTIME=$runtime" \
    "-DPARTS_URL=${PARTS_URL:-$repo/releases/download/runtime-$runtime/$parts}" "-DPARTS_SHA256=$sha" \
    "-DPARTS_MB=$(( $(stat -c%s "$cache/$parts") / 1000000 ))" "-DSTAGE=$win" "-DSEVENZIP=$cache/7zr.exe" \
    "-DNSCURL=$cache/nscurl/Plugins/amd64-unicode" "-DOUT=$PWD/dist/$slug-$version-setup.exe" packaging/windows.nsi

# ---- one file with both, for sending
cat > "$stage/READ ME.txt" <<R
$name $version

WINDOWS 10 OR 11
Open $slug-$version-setup.exe. If Windows says it doesn't recognise the app,
click "More info", then "Run anyway".

UBUNTU 24.04 OR NEWER
Open a terminal in this folder and run:
    sudo apt install ./${slug}_${version}_all.deb

Both need the internet while installing and on first start.
$repo
R
sed -i 's/$/\r/' "$stage/READ ME.txt"
(cd dist && 7z a -tzip -mx=9 "$slug-$version-installers.zip" "$slug-$version-setup.exe" "${slug}_${version}_all.deb" "$stage/READ ME.txt" >/dev/null)
ls -la dist
