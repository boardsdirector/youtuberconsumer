"""Fetches yt-dlp and what it needs from PyPI, its official home, and checks every file's SHA-256.

Only the standard library is used, so it behaves the same on Ubuntu and Windows. A new engine is
unpacked beside the old one and swapped in at the end, so a broken download changes nothing.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

HELPERS = ("yt-dlp-ejs", "requests", "urllib3", "certifi", "charset-normalizer", "idna", "mutagen", "websockets")
WINDOWS = sys.platform == "win32"


def _get(url: str, on_bytes=None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    out = io.BytesIO()
    with urllib.request.urlopen(req, timeout=30) as r:
        while chunk := r.read(1 << 18):
            out.write(chunk)
            if on_bytes:
                on_bytes(len(chunk))
    return out.getvalue()


def _project(name: str, version: str | None = None) -> dict:
    return json.loads(_get(f"https://pypi.org/pypi/{name}/{version + '/' if version else ''}json"))


def _wheel(info: dict) -> dict:
    """The file for this computer: pure Python, or the Deno program for its processor."""
    arm = platform.machine().lower() in ("arm64", "aarch64")
    # Our Windows Python is the 64-bit Intel one everywhere; Windows on ARM runs it, and Deno, translated.
    tag = "win_amd64" if WINDOWS else ("aarch64" if arm else "x86_64")
    wheels = [u for u in info["urls"] if u["filename"].endswith(".whl")]
    for u in wheels:
        if u["filename"].endswith("-none-any.whl"):
            return u
    for u in wheels:
        name = u["filename"]
        if "-py3-none-" in name and name.endswith(tag + ".whl") and (WINDOWS or "linux" in name):
            return u
    raise RuntimeError(f"{info['info']['name']} has no version for this computer.")


def installed(engine: Path) -> dict:
    try:
        return json.loads((engine / "versions.json").read_text())
    except (OSError, ValueError):
        return {}


def install(engine: Path, report=lambda fraction, text: None) -> str:
    """Install or update. Returns the yt-dlp version."""
    report(None, "Checking for the newest version")
    main = _project("yt-dlp")
    pins = {}
    for line in main["info"]["requires_dist"] or []:
        m = re.match(r"([\w.-]+)==([\w.]+)\s*;.*extra == ['\"]pin(-deno)?['\"]", line)
        if m:
            pins[m[1].lower()] = m[2]
    files = {"yt-dlp": (main["info"]["version"], _wheel(main))}
    have = installed(engine)
    for name in (*HELPERS, "deno"):
        info = _project(name, pins.get(name))
        files[name] = (info["info"]["version"], _wheel(info))
    want = {n: v for n, (v, _) in files.items()}
    deno = "deno.exe" if WINDOWS else "deno"
    if want == have and (engine / "bin" / deno).exists():
        return want["yt-dlp"]

    new = engine.with_name("engine.new")
    shutil.rmtree(new, ignore_errors=True)
    (new / "site").mkdir(parents=True)
    (new / "bin").mkdir()
    keep_deno = have.get("deno") == want["deno"] and (engine / "bin" / deno).exists()
    todo = {n: f for n, (_, f) in files.items() if not (n == "deno" and keep_deno)}
    total, got = sum(f["size"] for f in todo.values()), 0

    def count(n):
        nonlocal got
        got += n
        report(min(got / total, 1.0), f"{got / 1e6:.0f} of {total / 1e6:.0f} MB")

    for name, f in todo.items():
        data = _get(f["url"], count)
        if hashlib.sha256(data).hexdigest() != f["digests"]["sha256"]:
            raise RuntimeError(f"The download of {name} was damaged. Try again.")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if name == "deno":
                member = next(m for m in z.namelist() if m.rsplit("/", 1)[-1] == deno)
                (new / "bin" / deno).write_bytes(z.read(member))
            else:
                z.extractall(new / "site")
    if keep_deno:
        shutil.copy2(engine / "bin" / deno, new / "bin" / deno)
    os.chmod(new / "bin" / deno, 0o755)
    (new / "versions.json").write_text(json.dumps(want, indent=2))

    old = engine.with_name("engine.old")
    shutil.rmtree(old, ignore_errors=True)
    if engine.exists():
        os.replace(engine, old)
    os.replace(new, engine)
    shutil.rmtree(old, ignore_errors=True)
    return want["yt-dlp"]
