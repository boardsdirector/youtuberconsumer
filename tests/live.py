"""Downloads a short public video in every format and checks the streams. Needs the internet.

    /usr/bin/python3 tests/live.py OUTPUT_FOLDER [URL]
"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytconverter import engine, presets  # noqa: E402

out = sys.argv[1]
url = sys.argv[2] if len(sys.argv) > 2 else "https://www.youtube.com/watch?v=jNQXAC9IVRw"
info = engine.probe(url)
print(info["title"], info["duration"], "s")


def check(p):
    want = info["options"][p.id][0]
    said = []
    try:
        f = engine.Job(url, p.id, out, want.get("res"), True, want, lambda a, b: said.append((a, b))).run()
    except engine.Failed as e:
        return False, f"FAIL {p.id}: {e}\n{e.detail[-600:]}"
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", f],
                                  capture_output=True, text=True).stdout)
    s = [x.get("codec_name") or x["codec_type"] for x in d["streams"]]
    good = s[0] in WANT[p.id]
    fr = [a for a, _ in said if a is not None]
    stages = list(dict.fromkeys(b for a, b in said if a is None))
    return good, (f"{'ok  ' if good else 'FAIL'} {p.id:15} {f.name:24} {s} {f.stat().st_size / 1e6:.2f} MB "
                  f"(est {want['bytes'] / 1e6:.2f}) steady progress={fr == sorted(fr)} {stages}")


# The first stream must be one of these.
WANT = {"original": ("vp9", "av1", "h264"), "mp4": ("h264",), "small": ("av1", "vp9"), "resolve": ("dnxhd",),
        "audio-original": ("opus", "aac"), "m4a": ("aac",), "mp3": ("mp3",), "flac": ("flac",), "wav": ("pcm_s16le",)}
with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(check, presets.PRESETS))
print("\n".join(text for _, text in results))
bad = sum(not good for good, _ in results)
left = list(Path(out).glob(engine.STAGING_PREFIX + "*"))
print("leftover working folders:", left)
sys.exit(bool(bad or left))
