"""What each choice in the app means. Pure Python: used by the GTK app and by the engine's Python.

YouTube only ever serves lossy streams, so "lossless" here means "the stream exactly as YouTube
stores it, not encoded a second time". FLAC and WAV hold that audio without losing any more.
"""
from __future__ import annotations

from dataclasses import dataclass

# DRC = YouTube's "stable volume" copy of a track. We always want the untouched one.
_CLEAN = "[format_id!*=drc]"
_STEREO = f"{_CLEAN}[audio_channels<=?2]"

# DNxHR LB needs about this many bits per pixel (90 Mbit/s at 1080p60).
DNXHR_LB_BITS_PER_PIXEL = 90e6 / (1920 * 1080 * 60)


@dataclass(frozen=True)
class Preset:
    id: str
    kind: str                   # "video" or "audio"
    title: str
    detail: str
    reencodes: bool
    format: str
    # yt-dlp sort fields. "lang" stays first so an auto-dubbed track is never picked over the
    # original. "{res}" becomes the chosen resolution limit.
    sort: str
    args: tuple[str, ...] = ()
    subtitles: bool = False
    thumbnail: bool = True
    dnxhr: bool = False
    audio_kbps: int = 0         # for size estimates of converted audio

    def sort_for(self, res: int | None) -> str:
        return self.sort.replace("{res}", f"res:{res}" if res else "res")

    def ytdlp_args(self, res: int | None) -> list[str]:
        return ["-f", self.format, "-S", self.sort_for(res), *self.args]


_OPUS_FIRST = f"ba[acodec=opus]{_STEREO}/ba{_STEREO}/ba/b"

PRESETS: tuple[Preset, ...] = (
    Preset(
        "original", "video", "Original quality (MKV)",
        "YouTube's best streams, copied untouched. Up to 4K/8K and HDR.",
        False, f"bv+ba{_CLEAN}/bv+ba/b",
        # VP9 before AV1: YouTube gives VP9 about twice the bitrate, and more graphics cards decode it.
        "lang,{res},fps,hdr:12,vcodec:vp9.2,channels,acodec,proto,size,br",
        ("--merge-output-format", "mkv", "--remux-video", "mkv"), subtitles=True),
    Preset(
        "mp4", "video", "Plays anywhere (MP4)",
        "H.264 and AAC, copied untouched. For phones, TVs and sharing. YouTube stops at 1080p for this one.",
        False, f"bv[vcodec^=avc1]+ba[acodec^=mp4a]{_STEREO}/b[vcodec^=avc1]/bv+ba/b",
        "lang,{res},fps,hdr:sdr,vcodec,acodec,proto,size,br",
        ("--merge-output-format", "mp4", "--remux-video", "mp4"), subtitles=True),
    Preset(
        "small", "video", "Small file (MP4, AV1)",
        "YouTube's own compact AV1 version, copied untouched. Needs a fairly recent player.",
        False, f"bv+ba[acodec^=mp4a]{_STEREO}/bv+ba/b",
        "lang,{res},fps,hdr:sdr,vcodec:av01,acodec,proto,size,br",
        ("--merge-output-format", "mp4", "--remux-video", "mp4"), subtitles=True),
    Preset(
        "resolve", "video", "For DaVinci Resolve (MOV)",
        "Converted to DNxHR LB and PCM, which free Resolve on Linux can open. Very large files.",
        True, f"bv+ba{_STEREO}/bv+ba/b",
        "lang,{res},fps,hdr:sdr,vcodec:vp9.2,acodec,proto,size,br",
        ("--merge-output-format", "mkv", "--remux-video", "mkv"),
        thumbnail=False, dnxhr=True, audio_kbps=1536),

    Preset(
        "audio-original", "audio", "Original audio (Opus)",
        "YouTube's best audio stream, copied untouched. The best quality for its size.",
        False, _OPUS_FIRST, "lang,acodec,proto,size,br", ("-x", "--audio-format", "best")),
    Preset(
        "m4a", "audio", "M4A (AAC)",
        "YouTube's AAC stream, copied untouched. Good for iPhones, cars and older players.",
        False, f"ba[acodec^=mp4a]{_STEREO}/ba[acodec^=mp4a]/ba/b", "lang,acodec,proto,size,br",
        ("-x", "--audio-format", "m4a")),
    Preset(
        "mp3", "audio", "MP3 (V0)",
        "Converted at the highest variable quality. Works on everything.",
        True, _OPUS_FIRST, "lang,acodec,proto,size,br",
        ("-x", "--audio-format", "mp3", "--audio-quality", "0"), audio_kbps=245),
    Preset(
        "flac", "audio", "FLAC (lossless)",
        "Loses nothing further and is easy to edit, but can't sound better than the original.",
        True, _OPUS_FIRST, "lang,acodec,proto,size,br",
        ("-x", "--audio-format", "flac", "--ppa", "ExtractAudio+ffmpeg_o:-sample_fmt s16"),
        audio_kbps=850),
    Preset(
        "wav", "audio", "WAV (uncompressed)",
        "For audio editors that need it. The largest audio file.",
        True, _OPUS_FIRST, "lang,acodec,proto,size,br",
        ("-x", "--audio-format", "wav"), thumbnail=False, audio_kbps=1536),
)

BY_ID = {p.id: p for p in PRESETS}


def dnxhr_bytes(width: int, height: int, fps: float, seconds: float) -> int:
    return int((width * height * (fps or 30) * DNXHR_LB_BITS_PER_PIXEL + 1536e3) * seconds / 8)


def res_label(width: int, height: int) -> str:
    """The name YouTube would use: judged by the 16:9 frame the picture fits in, either way up."""
    short, long = sorted((width or 0, height or 0))
    p = max(short, round(long * 9 / 16))
    for std in (4320, 2160, 1440, 1080, 720, 480, 360, 240, 144):
        if abs(p - std) <= std * 0.04:
            p = std
            break
    return {4320: "4320p (8K)", 2160: "2160p (4K)"}.get(p, f"{p}p")
