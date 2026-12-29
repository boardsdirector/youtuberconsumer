"""Drives the real window and saves pictures of it. Run on a private display, never the desktop:

    DBUS_SESSION_BUS_ADDRESS=disabled: xvfb-run -a -s "-screen 0 1200x900x24" /usr/bin/python3 tests/window.py OUT_FOLDER SCENARIO
"""
import os
import subprocess
import sys
import time
from pathlib import Path

out, scenario = Path(sys.argv[1]).resolve(), sys.argv[2]
out.mkdir(parents=True, exist_ok=True)
os.environ["GSK_RENDERER"] = "cairo"
os.environ["ADW_DISABLE_PORTAL"] = "1"      # there is none here, and waiting for it takes 25 s
os.environ["GTK_USE_PORTAL"] = "0"
os.environ["GTK_A11Y"] = "none"
real = Path.home() / ".local/share/youtuberconsumer"
data = out / f"data-{scenario}"
data.mkdir(exist_ok=True)
if scenario != "firstrun" and not (data / "engine").exists():
    (data / "engine").symlink_to(real / "engine")
os.environ["YTCONVERTER_DATA"] = str(data)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytconverter import ui  # noqa: E402
from ytconverter.ui import GLib  # noqa: E402

app = ui.App()
app.set_flags(app.get_flags() | ui.Gio.ApplicationFlags.NON_UNIQUE)
app.register()
app.activate()
win = app.win
win.settings["folder"] = str(out / f"saved-{scenario}")
win._refresh_folder()
ctx = GLib.MainContext.default()


def wait(cond, seconds, what):
    end = time.time() + seconds
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        if cond():
            return
        time.sleep(0.01)
    raise SystemExit(f"FAIL {scenario}: gave up waiting for {what}")


def settle(s=0.7):
    end = time.time() + s
    wait(lambda: time.time() > end, s + 5, "settle")


def shot(name):
    settle()
    subprocess.run(["import", "-window", "root", out / f"{scenario}-{name}.png"], check=True)


def page():
    return win.stack.get_visible_child_name()


ZOO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
BBB = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"

if scenario == "download":
    shot("1-empty")
    win.url.set_text(ZOO)                       # as if pasted: must look up by itself
    wait(lambda: page() == "form", 40, "lookup")
    win.add_to_queue()
    win.audio_btn.set_active(True)
    win.rows["mp3"][1].set_active(True)
    win.add_to_queue()
    assert [i.state for i in win.items()] == ["running", "waiting"]
    wait(lambda: all(i.state == "done" for i in win.items()), 60, "downloads")
    shot("2-done")
    names = sorted(p.name for p in Path(win.settings["folder"]).iterdir())
    assert names == ["Me at the zoo.mkv", "Me at the zoo.mp3"], names
    assert ui.load_settings()["kind"] == "audio" and ui.load_settings()["audio"] == "mp3"
elif scenario == "big":
    win.open_url(BBB)
    wait(lambda: page() == "form", 40, "lookup")
    settle(2)
    shot("1-video")
    win.rows["mp4"][1].set_active(True)
    assert win._limit() == 1080
    win.rows["resolve"][1].set_active(True)
    assert win._limit() == 2160, "4K must come back after visiting MP4"
    assert "Too big" in win.space_note.get_label()
    win.quality.set_selected(2)
    win.rows["small"][1].set_active(True)
    assert win._limit() == 1080, "a hand-picked resolution must stick"
    win.rows["resolve"][1].set_active(True)
    shot("2-resolve")
    win.audio_btn.set_active(True)
    shot("3-audio")
    win.video_btn.set_active(True)
    win.rows["original"][1].set_active(True)
    win.quality.set_selected(0)
    win.add_to_queue()
    wait(lambda: win.items()[0].bar.get_fraction() > 0.005, 40, "progress")
    shot("4-running")
    win.items()[0].cancel()
    wait(lambda: win.items()[0].state == "cancelled", 10, "cancel")
    left = list(Path(win.settings["folder"]).iterdir())
    assert not left, left
    win.items()[0].retry()                      # and quitting halfway must clean up too
    wait(lambda: win.items()[0].bar.get_fraction() > 0.005, 40, "progress again")
    for i in win.items():
        i.cancel()
    win._wait_then_close(60)
    wait(lambda: app.win is None, 10, "window to close")
    left = list((out / "saved-big").iterdir())
    assert not left, left
elif scenario == "noengine":
    (data / "engine").unlink()                  # it vanishes while the app is open
    win.open_url(ZOO)
    wait(lambda: page() == "error", 10, "error page")
    assert "engine isn" in win.error.get_description()
elif scenario == "firstrun":
    assert page() == "setup"
    win.open_url(ZOO)                           # a link given before the setup is done must not be lost
    wait(lambda: win.setup_bar.get_fraction() > 0.1, 30, "setup progress")
    shot("1-setup")
    wait(lambda: page() == "form", 60, "setup and then the lookup")
elif scenario == "playlist":
    win.open_url("https://www.youtube.com/watch?v=tlS5Y2vm02c&list=PLzH6n4zXuckquVnQ0KlMDxyT5YE-sA8Ps")
    wait(lambda: page() == "form", 40, "lookup")
    assert win.whole.get_visible() and not win._many()
    win.look_up(playlist=True)
    wait(lambda: page() == "form", 40, "playlist")
    win._toggle_all()
    assert not win.go.get_sensitive()
    win.checks[0].set_active(True)
    win.entries.set_expanded(True)
    win.set_default_size(640, 820)
    shot("1-playlist")
elif scenario == "error":
    win.open_url("https://www.youtube.com/watch?v=xxxxxxxxxxx")
    wait(lambda: page() == "error", 40, "error page")
    shot("1-error")
print("ok", scenario, flush=True)
os._exit(0)
