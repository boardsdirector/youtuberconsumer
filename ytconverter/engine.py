"""Runs yt-dlp and ffmpeg. No GTK in here, so it can be tested on its own."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import install_engine, meta, presets

WINDOWS = sys.platform == "win32"
_BASE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") if WINDOWS else \
    Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
DATA = Path(os.environ.get("YTCONVERTER_DATA") or _BASE / meta.SLUG)
ENGINE = DATA / "engine"
# The app's own Python also runs yt-dlp. On Windows, python.exe rather than the windowless
# pythonw.exe, because we need its output.
PYTHON = Path(sys.executable).with_name("python.exe") if WINDOWS else Path("/usr/bin/python3")
YTDLP = [str(PYTHON), "-m", "yt_dlp"]
STAGING_PREFIX = f".{meta.SLUG}-"


class Cancelled(Exception):
    pass


class Failed(Exception):
    """str() is the sentence for the user; .detail is what the tool actually said."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


def _env() -> dict:
    # yt-dlp finds deno (needed for YouTube) and ffmpeg through PATH. Leave out library paths
    # that a snap or a virtualenv may have set in whatever started us.
    env = {k: v for k, v in os.environ.items()
           if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    if WINDOWS:
        env["PATH"] = os.pathsep.join([str(ENGINE / "bin"), str(PYTHON.parent), env.get("PATH", "")])
    else:
        env["PATH"] = f"{ENGINE / 'bin'}:/usr/local/bin:/usr/bin:/bin"
    env["PYTHONPATH"] = str(ENGINE / "site")
    env.pop("PYTHONDONTWRITEBYTECODE", None)       # yt-dlp starts much faster once compiled
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# ------------------------------------------------------------------ links

def clean_url(text: str) -> str | None:
    text = text.strip()
    if not text or re.search(r"\s", text):
        return None
    if "://" not in text and re.match(r"^[\w-]+(\.[\w-]+)+(/|$)", text):
        text = "https://" + text
    p = urlparse(text)
    return text if p.scheme in ("http", "https") and "." in (p.hostname or "") else None


def _is_youtube(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def playlist_in(url: str) -> bool:
    """A link to one video that was opened from a playlist (not YouTube's endless mixes)."""
    p = urlparse(url)
    q = parse_qs(p.query)
    lst = (q.get("list") or [""])[0]
    single = "v" in q or (p.hostname or "").endswith("youtu.be")
    return _is_youtube(url) and single and bool(lst) and not lst.startswith("RD")


# ------------------------------------------------------------------ errors

_ERRORS = (
    ("LIVE_NOW", "This is a live stream or premiere. Try again once it has finished."),
    (r"will begin in|premieres in", "This hasn't been released yet. Try again once it has finished."),
    (r"confirm you.re not a bot", "YouTube is refusing this connection as a suspected bot. "
     "A VPN is the usual cause: switch server or turn it off for this app, then try again."),
    (r"confirm your age|age.restricted", "This video is age-restricted, so YouTube only shows it to signed-in viewers."),
    (r"private video", "This video is private."),
    (r"members.only|join this channel", "This video is for channel members only."),
    (r"not available in your country|blocked it in your country", "This video is blocked in your country."),
    (r"video (is )?unavailable|has been removed|no longer available|account .*terminated", "This video isn't available any more."),
    (r"unsupported url|is not a valid url", "There is no video at this link."),
    (r"http error 429", "YouTube says there were too many requests. Wait a while, then try again."),
    (r"http error 403|requested format is not available|nsig|signature|only images are available",
     "YouTube refused the download. This usually means the download engine is out of date: "
     "choose Update Download Engine in the menu, then try again."),
    (r"no space left", "The disk is full."),
    (r"name resolution|getaddrinfo|network is unreachable|timed out|connection (refused|reset)|"
     r"failed to resolve|no route to host", "Couldn't reach the site. Check the internet connection."),
    (r"permission denied|read-only file system", "The app isn't allowed to write to that folder."),
)


def explain(output: str) -> str:
    errors = [ln for ln in output.splitlines() if "ERROR" in ln] or output.strip().splitlines()[-1:]
    text = "\n".join(errors)
    for pattern, message in _ERRORS:
        if re.search(pattern, text, re.I):
            return message
    last = re.sub(r"^.*ERROR:\s*", "", errors[-1]) if errors else ""
    return last or "It stopped without saying why."


# ------------------------------------------------------------------ processes

_OWN_GROUP = {"creationflags": 0x08000000} if WINDOWS else {"start_new_session": True}    # no console window


class Proc:
    """A child process that can be cancelled together with everything it started."""

    def __init__(self):
        self._p: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.cancelled = False

    def run(self, cmd, on_line=None, cwd=None) -> tuple[int, str, str]:
        with self._lock:
            if self.cancelled:
                raise Cancelled
            self._p = subprocess.Popen(
                [str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", env=_env(), cwd=cwd, **_OWN_GROUP)
        p, err, out = self._p, [], []
        reader = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
        reader.start()
        for line in p.stdout:
            if on_line:
                on_line(line.rstrip("\n"))
            else:
                out.append(line)
        code = p.wait()
        reader.join(timeout=2)
        if self.cancelled:
            raise Cancelled
        return code, "".join(out), "".join(err)

    def cancel(self):
        with self._lock:
            self.cancelled = True
            p = self._p
        if not p or p.poll() is not None:
            return
        if WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL,
                           capture_output=True, **_OWN_GROUP)
            if p.poll() is None:
                p.kill()
            return
        self._signal(p, signal.SIGTERM)

        def make_sure():
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._signal(p, signal.SIGKILL)
        threading.Thread(target=make_sure, daemon=True).start()

    @staticmethod
    def _signal(p, sig):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass


def _need_engine():
    if not engine_version():
        raise Failed("The download engine isn't installed. Choose Update Download Engine in the menu to install it.")


def probe(url: str, playlist=False, proc: Proc | None = None) -> dict:
    _need_engine()
    cmd = [PYTHON, Path(__file__).with_name("probe.py"), url] + (["--playlist"] if playlist else [])
    code, out, err = (proc or Proc()).run(cmd)
    if code != 0:
        raise Failed(explain(err), err)
    return json.loads(out.strip().splitlines()[-1])


def engine_version() -> str | None:
    if not (ENGINE / "site/yt_dlp/__init__.py").exists():
        return None
    return install_engine.installed(ENGINE).get("yt-dlp")


def update_engine(report=lambda fraction, text: None) -> str:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        return install_engine.install(ENGINE, report)
    except (OSError, RuntimeError) as e:
        raise Failed("The download engine couldn't be installed. " + explain(str(e)), repr(e)) from e


def newer_app() -> str | None:
    """The version number of a newer release of this app on GitHub, if there is one."""
    if not meta.OWNER:
        return None
    url = f"https://api.github.com/repos/{meta.OWNER}/{meta.SLUG}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": meta.SLUG, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        tag = json.load(r)["tag_name"].lstrip("v")
    nums = [[int(x) for x in re.findall(r"\d+", v)] for v in (tag, meta.VERSION)]
    return tag if nums[0] > nums[1] else None


# ------------------------------------------------------------------ files

def free_bytes(folder: str | Path) -> int | None:
    p = Path(folder)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def unique(path: Path) -> Path:
    n, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


def place(src: Path, folder: Path) -> Path:
    """Move a finished file into place without ever replacing one that is already there."""
    while True:
        dest = unique(folder / src.name)
        try:
            os.close(os.open(dest, os.O_CREAT | os.O_EXCL))     # claim the name first
        except FileExistsError:
            continue
        os.replace(src, dest)
        return dest


# ------------------------------------------------------------------ one download

_PROGRESS = ("download:@P\t%(progress.downloaded_bytes)s\t%(progress.total_bytes,progress.total_bytes_estimate)s"
             "\t%(progress.speed)s\t%(progress.eta)s\t%(progress.filename)s")
_STAGES = {"Merger": "Joining video and audio", "ExtractAudio": "Preparing the audio",
           "VideoRemuxer": "Finishing the file", "Metadata": "Adding title and chapters",
           "EmbedThumbnail": "Adding the cover picture", "EmbedSubtitle": "Adding subtitles"}


def _num(s: str) -> float:
    try:
        return float(s)
    except ValueError:
        return 0.0


class Job:
    """Download one video. report(fraction or None, text) is called from the worker thread."""

    def __init__(self, url: str, preset_id: str, folder: str, res: int | None = None,
                 subtitles=False, expected: dict | None = None, report=lambda fraction, text: None):
        self.url, self.preset, self.folder = url, presets.BY_ID[preset_id], Path(folder)
        self.res, self.subtitles, self.expected = res, subtitles, expected or {}
        self.report, self.proc = report, Proc()

    def cancel(self):
        self.proc.cancel()

    def command(self, staging: Path) -> list[str]:
        p = self.preset
        cmd = [*YTDLP, "--ignore-config", "--no-playlist", "--newline", "--no-colors", "--windows-filenames",
               "--progress", "--progress-delta", "0.2", "--progress-template", _PROGRESS,
               "--progress-template", "postprocess:@S\t%(progress.postprocessor)s",
               "--print", "before_dl:@T\t%(filesize,filesize_approx)s", "--print", "after_move:@F\t%(filepath)s",
               "--no-simulate", "--no-quiet", "--retries", "10", "--fragment-retries", "10", "--socket-timeout", "20",
               "--no-mtime", "-P", str(staging), "-o", "%(title).180B.%(ext)s",
               "--embed-metadata", *p.ytdlp_args(self.res)]
        if p.thumbnail:
            cmd += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
        if p.subtitles and self.subtitles:
            cmd += ["--embed-subs", "--sub-langs", "all,-live_chat"]
        return cmd + ["--", self.url]

    def run(self) -> Path:
        _need_engine()
        self._check_space()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=self.folder))
        except OSError as e:
            raise Failed(f"Can't save to {self.folder}: {e.strerror}.", str(e)) from e
        try:
            done = self._download(staging)
            if self.preset.dnxhr:
                done = self._to_dnxhr(done)
            if self.proc.cancelled:
                raise Cancelled
            return place(done, self.folder)
        except OSError as e:
            raise Failed(explain(str(e)), str(e)) from e
        finally:
            _remove(staging)

    def _check_space(self):
        down, final = self.expected.get("download_bytes") or 0, self.expected.get("bytes") or 0
        # The streams and the finished file exist side by side for a moment.
        need, free = down + max(down, final), free_bytes(self.folder)
        if free is not None and need > free:
            raise Failed(f"Not enough space: this needs about {size_text(need)} while it works, "
                         f"and the disk has {size_text(free)} free.")

    def _download(self, staging: Path) -> Path:
        state = {"started": False, "total": 0.0, "file": None, "done": 0.0, "current": 0.0, "path": None}

        def line(text: str):
            if text.startswith("@P\t"):
                if not state["started"]:
                    return              # subtitle files come first and are tiny
                _, got, total, speed, eta, name = text.split("\t", 5)
                if name != state["file"]:
                    state["done"] += state["current"]
                    state["file"] = name
                state["current"] = _num(got)
                whole = max(state["total"], state["done"] + _num(total))
                parts = [f"{size_text(state['done'] + state['current'])}" + (f" of {size_text(whole)}" if whole else "")]
                if _num(speed):
                    parts.append(f"{size_text(_num(speed))}/s")
                    left = (whole - state["done"] - state["current"]) / _num(speed)
                    if whole and left >= 1:
                        parts.append(f"{time_text(left)} left")
                self.report(min((state["done"] + state["current"]) / whole, 1.0) if whole else None, " · ".join(parts))
            elif text.startswith("@S\t"):
                stage = _STAGES.get(text.split("\t")[1])
                if stage:
                    if self.preset.reencodes and stage == _STAGES["ExtractAudio"]:
                        stage = f"Converting to {self.preset.id.upper()}"
                    self.report(None, stage)
            elif text.startswith("@T\t"):
                state["started"] = True
                state["total"] = _num(text.split("\t")[1])
            elif text.startswith("@F\t"):
                state["path"] = text.split("\t", 1)[1]

        self.report(None, "Contacting the site")
        code, _, err = self.proc.run(self.command(staging), on_line=line, cwd=staging)
        path = Path(state["path"]) if state["path"] else None
        if code != 0 or not path or not path.is_file():
            raise Failed(explain(err), err)
        return path

    def _to_dnxhr(self, src: Path) -> Path:
        seconds = self._duration(src)
        dest = src.with_suffix(".mov")

        def line(text: str):
            key, _, value = text.partition("=")
            if key == "out_time_us" and seconds:
                f = min(_num(value) / 1e6 / seconds, 1.0)
                self.report(f, f"Converting for Resolve · {f:.0%}")

        self.report(None, "Converting for Resolve")
        code, _, err = self.proc.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", "-i", src,
             "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "dnxhd", "-profile:v", "dnxhr_lb", "-pix_fmt", "yuv422p",
             "-c:a", "pcm_s16le", dest], on_line=line)
        if code != 0:
            raise Failed("The conversion failed. " + explain(err), err)
        return dest

    def _duration(self, path: Path) -> float:
        _, out, _ = self.proc.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", path])
        return _num(out.strip())


def _remove(folder: Path):
    # Windows won't delete a file that a just-stopped program still holds for a moment.
    for _ in range(20 if WINDOWS else 1):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.25)


def sweep(folder: str | Path):
    """Remove working folders that a crash or power cut left behind (only ones over a day old)."""
    try:
        for d in Path(folder).glob(STAGING_PREFIX + "*"):
            if d.is_dir() and not d.is_symlink() and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


# ------------------------------------------------------------------ text

def size_text(n: float) -> str:
    for unit, div, digits in (("GB", 1e9, 1), ("MB", 1e6, 0), ("kB", 1e3, 0)):
        if n >= div:
            return f"{n / div:.{digits}f} {unit}"
    return f"{n:.0f} B"


def time_text(s: float) -> str:
    s = int(s)
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60} min"
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def clock(s: float | None) -> str:
    if not s:
        return ""
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"
