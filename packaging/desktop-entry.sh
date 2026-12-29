#!/bin/sh
# Prints the app-drawer entry. Usage: desktop-entry.sh COMMAND
cd "$(dirname "$0")/.." || exit 1
exec /usr/bin/python3 -B - "$1" <<'P'
import sys
sys.path.insert(0, ".")
from ytconverter import meta
print(f"""[Desktop Entry]
Type=Application
Name={meta.NAME}
GenericName=Video and Audio Downloader
Comment=Save YouTube videos and audio in original or compact formats
Keywords=youtube;download;video;audio;mp3;mp4;flac;converter;
Exec={sys.argv[1]} %u
Icon={meta.APP_ID}
Terminal=false
StartupNotify=true
StartupWMClass={meta.APP_ID}
Categories=AudioVideo;""")
P
