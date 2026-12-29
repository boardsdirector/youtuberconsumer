# YouTuber Consumer

A desktop app for Windows and Ubuntu that saves YouTube videos and audio, either exactly as YouTube stores them or in compact formats.

## Install

Get the newest version from [Releases](../../releases/latest).

**Windows 10 or 11:** open the `setup.exe`. It downloads about 50 MB and doesn't need an administrator password. If Windows says it doesn't recognise the app, click **More info**, then **Run anyway**: the installer isn't signed with a paid certificate.

**Ubuntu 24.04 or newer:** download the `.deb`, open a terminal in that folder and run

    sudo apt install ./youtuberconsumer_*_all.deb

On first start the app downloads another 50 MB or so: [yt-dlp](https://github.com/yt-dlp/yt-dlp), which does the actual downloading, and [Deno](https://deno.com), which yt-dlp needs for YouTube.

## Formats

| Format | What it is | Re-encoded? |
|---|---|---|
| Original quality (MKV) | YouTube's best streams, up to 4K/8K and HDR | No |
| Plays anywhere (MP4) | H.264 + AAC, 1080p at most | No |
| Small file (MP4) | AV1 + AAC, about half the size of the MP4 above at the same resolution | No |
| For DaVinci Resolve (MOV) | DNxHR LB + PCM | Yes |
| Original audio | Usually Opus | No |
| M4A | AAC | No |
| MP3 V0, FLAC, WAV | Made from the Opus stream | Yes |

YouTube has no lossless streams. FLAC and WAV keep the sound as it is on YouTube but can't improve it.

Private, members-only and age-restricted videos don't work, because the app doesn't sign in. Only download what you have the right to.

## If downloads stop working

YouTube changes often. Choose **Update Download Engine** in the menu, then try again.

## What it connects to

YouTube (or the site you paste a link to), PyPI for the download engine, and GitHub at each start to see whether there is a newer version. Nothing else.

## Working on it

- `ytconverter/`: the app. `meta.py` holds its name and version, `presets.py` the formats, `probe.py` looks links up, `engine.py` runs yt-dlp and ffmpeg, `install_engine.py` fetches yt-dlp, `ui.py` is the window (GTK 4 and libadwaita).
- `packaging/install-here.sh` puts this folder's copy in your own app drawer.
- `packaging/build.sh` builds both installers, `packaging/release.sh` publishes them.
- Settings and the download engine are in `~/.local/share/youtuberconsumer` or `%LOCALAPPDATA%\youtuberconsumer`.

The tests use the internet and a private virtual display, and can all run at the same time:

    /usr/bin/python3 tests/live.py EMPTY_FOLDER      # every format, real downloads
    /usr/bin/python3 tests/exact.py EMPTY_FOLDER     # "not re-encoded" is true
    DBUS_SESSION_BUS_ADDRESS=disabled: xvfb-run -a -s "-screen 0 1200x900x24" \
        /usr/bin/python3 tests/window.py EMPTY_FOLDER SCENARIO   # download, big, playlist, error, noengine, firstrun
