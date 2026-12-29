"""Checks that "copied untouched" is true: hashes each stream against YouTube's raw one.

    /usr/bin/python3 tests/exact.py EMPTY_FOLDER
"""
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytconverter import engine, presets  # noqa: E402

out, url = Path(sys.argv[1]).resolve(), "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def hashes(path, kind):
    # MP4 leaves out AV1's empty 2-byte frame markers, so compare AV1 by its decoded pictures instead.
    codec = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"{kind}:0", "-show_entries",
                            "stream=codec_name", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    how = [] if "av1" in codec else ["-c", "copy"]
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:{kind}:0", *how, "-f", "streamhash",
                        "-hash", "md5", "-"], capture_output=True, text=True, check=True)
    return r.stdout.strip().split("=")[-1]


def check(pid):
    p, d = presets.BY_ID[pid], out / pid
    done = engine.Job(url, pid, str(d)).run()
    lines = []
    for kind, pick in (("v", 0), ("a", 1)) if p.kind == "video" else (("a", 0),):
        fmt = p.format.split("/")[0]
        fmt = fmt.split("+")[pick] if p.kind == "video" else fmt
        raw = d / f"raw-{kind}"
        code, _, err = engine.Proc().run([*engine.YTDLP, "--ignore-config", "-q", "--fixup", "never", "-f", fmt, "-S",
                                          p.sort_for(None), "-o", raw, "--", url])
        assert code == 0, err
        lines.append((hashes(done, kind) == hashes(raw, kind), f"{pid} {kind}: {hashes(done, kind)} {hashes(raw, kind)}"))
    return lines


with ThreadPoolExecutor(3) as pool:
    rows = [x for r in pool.map(check, [p.id for p in presets.PRESETS if not p.reencodes]) for x in r]
for same, text in rows:
    print("same     " if same else "DIFFERENT", text)
sys.exit(not all(s for s, _ in rows))
