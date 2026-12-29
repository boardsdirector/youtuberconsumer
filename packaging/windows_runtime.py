"""Builds the Windows parts: Python, GTK and ffmpeg, without anything the app doesn't use.

    /usr/bin/python3 packaging/windows_runtime.py CACHE_FOLDER

Reads windows-packages.tsv (MSYS2 packages with their SHA-256). Leaves CACHE_FOLDER/runtime and
CACHE_FOLDER/runtime-win64-N.7z. Needs zstd, tar, 7z, objdump, glib-compile-schemas and icotool.
"""
import hashlib
import re
import shutil
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from ytconverter import meta  # noqa: E402

MIRROR = "https://mirror.msys2.org/mingw/ucrt64/"
FFMPEG = ("https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.7z",
          "835b9a733445ba7a56a37a26cf7bde84e2f3ce7da2a8ec984276bb2abb1b922c")
SKIP_STDLIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "__pycache__", "pydoc_data", "turtle.py"}
SKIP_PYD = re.compile(r"_(tkinter|sqlite3|curses|curses_panel|test.*|ctypes_test|dbm|gdbm|xx.*)[.-]")

cache = Path(sys.argv[1]).resolve()
pkgs, tree, out = cache / "pkgs", cache / "msys/ucrt64", cache / "runtime"


def fetch(url, sha, dest):
    if not dest.exists():
        with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
    if hashlib.sha256(dest.read_bytes()).hexdigest() != sha:
        raise SystemExit(f"{dest} doesn't match its checksum")


def unpack(name):
    unz = subprocess.Popen(["zstd", "-dcq", pkgs / name], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-xf", "-", "-C", cache / "msys", "--exclude=*.a", "--exclude=include", "--exclude=.*"],
                   stdin=unz.stdout, check=True)


pkgs.mkdir(parents=True, exist_ok=True)
rows = [ln.split("\t") for ln in (HERE / "windows-packages.tsv").read_text().splitlines()]
with ThreadPoolExecutor(8) as pool:
    list(pool.map(lambda r: fetch(MIRROR + r[0], r[1], pkgs / r[0]), rows))
    fetch(*FFMPEG, cache / "ffmpeg.7z")
    if not tree.exists():
        (cache / "msys").mkdir(exist_ok=True)
        list(pool.map(unpack, [r[0] for r in rows]))
if not (cache / "ffmpeg/ffmpeg.exe").exists():
    subprocess.run(["7z", "e", "-y", f"-o{cache / 'ffmpeg'}", cache / "ffmpeg.7z", "*/bin/ffmpeg.exe",
                    "*/bin/ffprobe.exe", "*/LICENSE", "*/README.txt"], check=True, stdout=subprocess.DEVNULL)

shutil.rmtree(out, ignore_errors=True)
(out / "bin").mkdir(parents=True)

# Python's own library, and PyGObject
lib = next((tree / "lib").glob("python3.*"))
shutil.copytree(lib, out / "lib" / lib.name, ignore=lambda d, names: [
    n for n in names if n in SKIP_STDLIB or n.startswith("config-") or SKIP_PYD.match(n)
    or (Path(d).name == "site-packages" and not re.match(r"(gi|cairo|pycairo|PyGObject|pygobject)", n))])
shutil.copytree(tree / "lib/girepository-1.0", out / "lib/girepository-1.0")

# Programs, then every DLL they need, found by following their import tables
have = {p.name.lower(): p for p in (tree / "bin").glob("*.dll")}
start = [tree / "bin/python.exe", tree / "bin/pythonw.exe", tree / "bin/gdbus.exe", *out.glob("lib/python3*/**/*.pyd")]
for typelib in ("Gtk-4.0", "Adw-1", "Gio-2.0", "GdkPixbuf-2.0", "PangoCairo-1.0", "GioWin32-2.0", "GdkWin32-4.0"):
    raw = (tree / f"lib/girepository-1.0/{typelib}.typelib").read_bytes()
    start += [have[n.decode().lower()] for n in re.findall(rb"lib[\w.+-]+\.dll", raw) if n.decode().lower() in have]
seen, todo = set(), list(start)
while todo:
    f = todo.pop()
    if f in seen:
        continue
    seen.add(f)
    text = subprocess.run(["objdump", "-p", f], capture_output=True, text=True, check=True).stdout
    todo += [have[n.lower()] for n in re.findall(r"DLL Name: (\S+)", text) if n.lower() in have]
for f in seen:
    if f.parent == tree / "bin":
        shutil.copy2(f, out / "bin" / f.name)
for name in ("ffmpeg.exe", "ffprobe.exe"):
    shutil.copy2(cache / "ffmpeg" / name, out / "bin" / name)

# Settings schemas, icons and fonts setup
shutil.copytree(tree / "share/glib-2.0/schemas", out / "share/glib-2.0/schemas")
subprocess.run(["glib-compile-schemas", out / "share/glib-2.0/schemas"], check=True)
for theme in ("Adwaita", "hicolor"):
    shutil.copytree(tree / "share/icons" / theme, out / "share/icons" / theme,
                    ignore=shutil.ignore_patterns("cursors", "*.cache"))
if (tree / "etc/fonts").exists():
    shutil.copytree(tree / "etc/fonts", out / "etc/fonts", symlinks=False, ignore_dangling_symlinks=True)

# Licences of everything inside
shutil.copytree(tree / "share/licenses", out / "licenses", ignore=shutil.ignore_patterns("tcl", "tk"))
(out / "licenses/ffmpeg").mkdir()
for name in ("LICENSE", "README.txt"):
    shutil.copy2(cache / "ffmpeg" / name, out / "licenses/ffmpeg" / name)
(out / "licenses/README.txt").write_text(
    "These parts are free software, included unchanged and under their own licences, found in this folder.\r\n\r\n"
    "Python, GTK, libadwaita and their libraries come from MSYS2. Source: https://packages.msys2.org\r\n"
    + "".join(f"  {r[0]}\r\n" for r in rows) +
    "\r\nffmpeg 9.1 (GPL version 3) is the \"essentials\" build from https://www.gyan.dev/ffmpeg/builds/\r\n"
    "Source: https://github.com/FFmpeg/FFmpeg/tree/n9.1 and ffmpeg/README.txt for its libraries.\r\n")
(out / "runtime-version.txt").write_text(meta.RUNTIME)

archive = cache / f"runtime-win64-{meta.RUNTIME}.7z"
archive.unlink(missing_ok=True)
subprocess.run(["7z", "a", "-mx=9", "-md=256m", "-mmt=4", "-ms=on", archive, "."], cwd=out, check=True,
               stdout=subprocess.DEVNULL)
size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
print(f"{len(seen)} programs and libraries, {size / 1e6:.0f} MB unpacked, {archive.stat().st_size / 1e6:.0f} MB packed")
