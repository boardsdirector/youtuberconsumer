#!/bin/bash
# Publishes the version in meta.py on GitHub. Usage: release.sh CACHE_FOLDER
# Needs a signed-in "gh". Creates the public repository the first time.
set -euo pipefail
cd "$(dirname "$0")/.."
cache=$(realpath "$1")
owner=$(gh api user --jq .login)
packaging/build.sh "$cache" "$owner"
get() { /usr/bin/python3 -B -c "from ytconverter import meta; print(meta.$1)"; }
slug=$(get SLUG) version=$(get VERSION) runtime=$(get RUNTIME) name=$(get NAME)
# GitHub's private address, so no real email ends up in the public history
git config user.name "$owner"
git config user.email "$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"')"
git add -A
git diff --cached --quiet || git commit -q -m "$name $version" -m "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
gh repo view "$owner/$slug" >/dev/null 2>&1 || gh repo create "$slug" --public --description "Saves YouTube videos and audio, for Windows and Ubuntu"
git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$owner/$slug.git"
git -c credential.helper= -c credential.helper='!gh auth git-credential' push -q -u origin main
if ! gh release view "runtime-$runtime" -R "$owner/$slug" >/dev/null 2>&1; then
    gh release create "runtime-$runtime" "$cache/runtime-win64-$runtime.7z" -R "$owner/$slug" --latest=false \
        --title "Windows parts $runtime" --notes "Python, GTK and ffmpeg. The Windows installer downloads this by itself. Licences and sources are listed inside, in the licenses folder."
fi
gh release create "v$version" dist/* -R "$owner/$slug" --latest --title "$name $version" \
    --notes "**Windows 10/11:** \`$slug-$version-setup.exe\`. **Ubuntu 24.04+:** \`${slug}_${version}_all.deb\`. The zip holds both, for sending to someone."
echo "https://github.com/$owner/$slug/releases/latest"
