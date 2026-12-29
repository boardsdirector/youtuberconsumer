"""Look a link up. Runs under the engine's Python (the one that has yt-dlp) and prints one JSON object.

    python probe.py URL [--playlist]
"""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import presets  # noqa: E402

import yt_dlp  # noqa: E402

CODECS = {"avc1": "H.264", "avc3": "H.264", "hev1": "H.265", "hvc1": "H.265", "vp9": "VP9",
          "vp09": "VP9", "vp8": "VP8", "av01": "AV1", "mp4a": "AAC", "opus": "Opus",
          "ac-3": "Dolby Digital", "ec-3": "Dolby Digital+", "vorbis": "Vorbis", "mp3": "MP3"}


def codec(name):
    return CODECS.get((name or "").split(".")[0], (name or "").split(".")[0])


class Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): print(msg, file=sys.stderr)


BASE = {"quiet": True, "no_warnings": True, "logger": Quiet(), "noprogress": True,
        "socket_timeout": 20, "skip_download": True}


def choose(info, preset, res):
    """Ask yt-dlp itself which streams it would take, so the app never promises something else."""
    opts = {**BASE, "format": preset.format, "format_sort": preset.sort_for(res).split(",")}
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            got = ydl.process_ie_result(copy.deepcopy(info), download=False)
        except yt_dlp.utils.YoutubeDLError:
            return None
    parts = got.get("requested_formats") or [got]
    video = next((f for f in parts if f.get("vcodec") not in (None, "none")), None)
    audio = next((f for f in parts if f.get("acodec") not in (None, "none")), None)
    secs = info.get("duration") or 0
    size = 0
    for f in parts:
        n = f.get("filesize") or f.get("filesize_approx") or (f.get("tbr") or 0) * 125 * secs
        if not n:
            size = 0
            break
        size += n
    out = {"download_bytes": int(size), "bytes": int(size), "acodec": codec(audio and audio.get("acodec")),
           "abr": round((audio or {}).get("abr") or 0), "channels": (audio or {}).get("audio_channels")}
    if preset.kind == "video":
        if not video:
            return None
        w, h, fps = video.get("width") or 0, video.get("height") or 0, video.get("fps") or 0
        out.update(width=w, height=h, fps=round(fps), vcodec=codec(video.get("vcodec")),
                   hdr=(video.get("dynamic_range") or "SDR") != "SDR", res=min(w, h) or None,
                   label=presets.res_label(w, h) if w and h else "Best available",
                   format_id=video.get("format_id"))
        if preset.dnxhr:
            out["bytes"] = presets.dnxhr_bytes(w, h, fps, secs)
    elif preset.audio_kbps:
        out["bytes"] = int(preset.audio_kbps * 125 * secs)
    return out


def thumbnail(info):
    if (info.get("extractor_key") or info.get("ie_key") or "").lower() == "youtube":
        return f"https://i.ytimg.com/vi/{info['id']}/mqdefault.jpg"
    return info.get("thumbnail")


def probe(url, playlist):
    opts = {**BASE, "extract_flat": "in_playlist", "noplaylist": not playlist}
    with yt_dlp.YoutubeDL(opts) as ydl:
        # Leave stream selection to choose(); here a video without a "best" format is fine.
        info = ydl.extract_info(url, download=False, process=False)
        while info.get("_type") in ("url", "url_transparent"):
            info = ydl.extract_info(info["url"], download=False, process=False)
        if info.get("_type") in ("playlist", "multi_video"):
            entries = []
            for e in info.get("entries") or []:
                if not e:
                    continue
                link = e.get("webpage_url") or e.get("url")
                if link and e.get("title") not in ("[Private video]", "[Deleted video]"):
                    entries.append({"url": link, "title": e.get("title") or link,
                                    "duration": e.get("duration"), "channel": e.get("channel") or e.get("uploader")})
            return {"type": "playlist", "title": info.get("title") or "Playlist", "entries": entries,
                    "channel": info.get("channel") or info.get("uploader")}

    if info.get("is_live") or info.get("live_status") == "is_upcoming":
        raise yt_dlp.utils.YoutubeDLError("LIVE_NOW")
    heights = sorted({min(f["width"], f["height"]) for f in info.get("formats") or []
                      if f.get("vcodec") != "none" and f.get("width") and f.get("height")}, reverse=True)
    options = {}
    for p in presets.PRESETS:
        rows, seen = [], set()
        for res in (heights or [None]) if p.kind == "video" else [None]:
            c = choose(info, p, res)
            if c and c.get("format_id") not in seen:
                seen.add(c.get("format_id"))
                rows.append(c)
        if rows:
            options[p.id] = rows
    return {"type": "video", "title": info.get("title") or url, "url": info.get("webpage_url") or url,
            "channel": info.get("channel") or info.get("uploader"), "duration": info.get("duration"),
            "thumbnail": thumbnail(info), "options": options,
            "subtitles": sorted(k for k in (info.get("subtitles") or {}) if k != "live_chat")}


if __name__ == "__main__":
    try:
        print(json.dumps(probe(sys.argv[1], "--playlist" in sys.argv[2:])))
    except yt_dlp.utils.YoutubeDLError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
