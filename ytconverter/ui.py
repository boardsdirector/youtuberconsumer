"""GTK 4 / libadwaita window: paste a link, pick a format, download."""
from __future__ import annotations

import json
import subprocess
import threading
import traceback
import urllib.request
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import engine, meta, presets  # noqa: E402
from .engine import clock, size_text  # noqa: E402

APP_ID = meta.APP_ID
APP_NAME = meta.NAME
SETTINGS = engine.DATA / "settings.json"


def videos_folder() -> Path:
    """The system's Videos folder, which has another name in other languages."""
    found = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS)
    return Path(found) if found and Path(found) != Path.home() else Path.home() / "Videos"


DEFAULTS = {"folder": str(videos_folder() / "YouTube"), "kind": "video", "video": "original",
            "audio": "audio-original", "subtitles": False}
PLAYLIST_LIMITS = (("Best available", None), ("Up to 1440p", 1440), ("Up to 1080p", 1080),
                   ("Up to 720p", 720), ("Up to 480p", 480))

CSS = """
.thumb { border-radius: 10px; }
.queue-row { padding: 10px 12px; }
.queue-row progressbar trough, .queue-row progressbar progress { min-height: 4px; }
"""


def idle(fn, *args):
    GLib.idle_add(lambda: (fn(*args), False)[1])


def bg(work, done, error):
    def thread():
        try:
            result = work()
        except engine.Cancelled:
            return
        except engine.Failed as e:
            idle(error, str(e), e.detail)
        except Exception as e:      # noqa: BLE001
            idle(error, f"Something went wrong: {e}", traceback.format_exc())
        else:
            idle(done, result)
    threading.Thread(target=thread, daemon=True).start()


def load_settings() -> dict:
    try:
        saved = json.loads(SETTINGS.read_text())
        return {k: saved[k] if type(saved.get(k)) is type(v) else v for k, v in DEFAULTS.items()}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def nice_path(path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + "/") else text


def label(text="", css=(), **kw) -> Gtk.Label:
    kw.setdefault("xalign", 0)
    w = Gtk.Label(label=text, **kw)
    for c in css:
        w.add_css_class(c)
    return w


def icon_button(icon: str, tip: str, on_click) -> Gtk.Button:
    b = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
    b.add_css_class("flat")
    b.connect("clicked", lambda *_: on_click())
    return b


# ---------------------------------------------------------------- queue

class QueueItem(Gtk.ListBoxRow):
    """One download in the list on the right."""

    def __init__(self, win, title: str, about: str, make_job):
        super().__init__(activatable=False, selectable=False)
        self.win, self.title, self.about, self.make_job = win, title, about, make_job
        self.state, self.job, self.path, self.detail = "waiting", None, None, ""

        box = Gtk.Box(spacing=8)
        box.add_css_class("queue-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        self.name = label(title, ellipsize=Pango.EllipsizeMode.END, tooltip_text=title)
        self.bar = Gtk.ProgressBar(visible=False)
        self.status = label("", ("caption", "dim-label"), wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        for w in (self.name, self.bar, self.status):
            text.append(w)
        self.buttons = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        box.append(text)
        box.append(self.buttons)
        self.set_child(box)
        self._show("Waiting · " + about)

    def _show(self, status: str):
        self.status.set_label(status)
        self.bar.set_visible(self.state == "running")
        for css, on in (("error", self.state == "failed"), ("dim-label", self.state != "failed")):
            (self.status.add_css_class if on else self.status.remove_css_class)(css)
        while child := self.buttons.get_first_child():
            self.buttons.remove(child)
        add = lambda *a: self.buttons.append(icon_button(*a))   # noqa: E731
        if self.state in ("waiting", "running"):
            add("process-stop-symbolic", "Cancel", self.cancel)
        elif self.state == "done":
            add("media-playback-start-symbolic", "Open", lambda: self.win.open_file(self.path))
            add("folder-symbolic", "Show in folder", lambda: self.win.show_file(self.path))
        else:
            if self.detail:
                add("dialog-information-symbolic", "Details", lambda: self.win.show_detail(self.title, self.detail))
            add("view-refresh-symbolic", "Try again", self.retry)

    def start(self):
        self.state, self.job = "running", self.make_job()
        self.job.report = lambda f, t: idle(self._progress, f, t)
        self._show("Starting")
        threading.Thread(target=self._work, args=(self.job,), daemon=True).start()

    def _work(self, job):
        try:
            state, value, detail = "done", job.run(), ""
        except engine.Cancelled:
            state, value, detail = "cancelled", "Cancelled", ""
        except engine.Failed as e:
            state, value, detail = "failed", str(e), e.detail
        except Exception as e:      # noqa: BLE001
            state, value, detail = "failed", f"Something went wrong: {e}", traceback.format_exc()
        idle(self._finished, state, value, detail)

    def _progress(self, fraction, text):
        if self.state != "running":
            return
        self.status.set_label(text)
        if fraction is None:
            self.bar.pulse()
        else:
            self.bar.set_fraction(fraction)

    def _finished(self, state, value, detail):
        self.state, self.detail = state, detail
        if state == "done":
            self.path = value
            try:
                size = size_text(value.stat().st_size)
            except OSError:
                size = ""
            value = " · ".join(x for x in (self.about, size) if x)
            self.name.set_label(self.path.name)
            self.name.set_tooltip_text(str(self.path))
        self._show(value)
        self.win.item_finished(self)

    def cancel(self):
        if self.state == "waiting":
            self.state = "cancelled"
            self._show("Cancelled")
            self.win.queue_changed()
        elif self.state == "running":
            self.status.set_label("Cancelling")
            self.job.cancel()

    def retry(self):
        self.state, self.detail = "waiting", ""
        self.bar.set_fraction(0)
        self._show("Waiting · " + self.about)
        self.win.pump()


# ---------------------------------------------------------------- window

class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, default_width=1080, default_height=820)
        self.set_size_request(400, 420)
        self.settings = load_settings()
        self.info: dict | None = None
        self.lookup: engine.Proc | None = None
        self.updating = False
        self.checks: list[Gtk.CheckButton] = []
        self.rows: dict[str, tuple[Adw.ActionRow, Gtk.CheckButton, Gtk.Label]] = {}

        self.split = Adw.OverlaySplitView(sidebar_position=Gtk.PackType.END, min_sidebar_width=320,
                                          max_sidebar_width=400, sidebar_width_fraction=0.36)
        self.split.set_content(self._build_main())
        self.split.set_sidebar(self._build_queue())
        self.toasts = Adw.ToastOverlay(child=self.split)
        self.set_content(self.toasts)

        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 820sp"))
        bp.add_setter(self.split, "collapsed", True)
        bp.add_setter(self.queue_toggle, "visible", True)
        self.add_breakpoint(bp)

        self._actions()
        self.connect("close-request", self._on_close)
        self._sync_kind()
        self._refresh_folder()
        self.queue_changed()
        self.url.grab_focus()
        if not engine.engine_version():
            self.set_up()
        bg(engine.newer_app, self._offer_app, lambda *_: None)
        threading.Thread(target=engine.sweep, args=(self.settings["folder"],), daemon=True).start()

    # ---- layout

    def _build_main(self):
        header = Adw.HeaderBar()
        self.queue_toggle = Gtk.ToggleButton(icon_name="folder-download-symbolic", tooltip_text="Downloads",
                                             visible=False)
        self.split.bind_property("show-sidebar", self.queue_toggle, "active", 3)   # bidirectional | sync-create
        header.pack_end(self.queue_toggle)
        menu = Gio.Menu()
        menu.append("Update Download Engine", "win.update")
        menu.append("About", "win.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu",
                                       primary=True))

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=24,
                       margin_start=16, margin_end=16)
        bar = Gtk.Box(spacing=8)
        self.url = Gtk.Entry(hexpand=True, placeholder_text="Paste a YouTube link",
                             input_purpose=Gtk.InputPurpose.URL)
        self.url.connect("activate", lambda *_: self.look_up())
        self.url.connect("changed", self._on_url_changed)
        paste = Gtk.Button(label="Paste")
        paste.add_css_class("suggested-action")
        paste.connect("clicked", lambda *_: self.paste())
        bar.append(self.url)
        bar.append(paste)
        page.append(bar)

        self.stack = Gtk.Stack(vhomogeneous=False, transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(Adw.StatusPage(
            icon_name="folder-download-symbolic", title="Paste a Link to Start",
            description="You'll see the video, the formats it comes in and how big each file will be."), "empty")
        loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER, vexpand=True)
        self.spinner = Gtk.Spinner(width_request=32, height_request=32, halign=Gtk.Align.CENTER)
        loading.append(self.spinner)
        loading.append(label("Looking up the video", ("dim-label",), xalign=0.5))
        self.stack.add_named(loading, "loading")
        self.error = Adw.StatusPage(icon_name="dialog-warning-symbolic", title="Couldn't Open This Link")
        again = Gtk.Button(label="Try Again", halign=Gtk.Align.CENTER)
        again.add_css_class("pill")
        again.connect("clicked", lambda *_: self.look_up())
        self.error.set_child(again)
        self.stack.add_named(self.error, "error")
        self.stack.add_named(self._build_form(), "form")
        self.setup = Adw.StatusPage(icon_name="folder-download-symbolic", title="Getting Ready")
        works = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        self.setup_bar = Gtk.ProgressBar(width_request=280)
        self.setup_note = label("", ("dim-label",), xalign=0.5, wrap=True)
        self.setup_again = Gtk.Button(label="Try Again", halign=Gtk.Align.CENTER, visible=False)
        self.setup_again.add_css_class("pill")
        self.setup_again.connect("clicked", lambda *_: self.set_up())
        for w in (self.setup_bar, self.setup_note, self.setup_again):
            works.append(w)
        self.setup.set_child(works)
        self.stack.add_named(self.setup, "setup")
        page.append(self.stack)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True,
                                    child=Adw.Clamp(maximum_size=680, child=page))
        view = Adw.ToolbarView(content=scroll)
        view.add_top_bar(header)
        self.banner = Adw.Banner(button_label="Get It")
        self.banner.connect("button-clicked", lambda *_: Gtk.UriLauncher.new(
            meta.REPO_URL + "/releases/latest").launch(self, None, None))
        view.add_top_bar(self.banner)

        self.space_note = label("", ("caption", "dim-label"), wrap=True, hexpand=True)
        self.go = Gtk.Button(label="Download", valign=Gtk.Align.CENTER)
        self.go.add_css_class("suggested-action")
        self.go.add_css_class("pill")
        self.go.connect("clicked", lambda *_: self.add_to_queue())
        foot = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=16, margin_end=16)
        foot.append(self.space_note)
        foot.append(self.go)
        self.foot = Adw.Clamp(maximum_size=680, child=foot, visible=False)
        view.add_bottom_bar(self.foot)
        return view

    def _build_form(self):
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)

        card = Gtk.Box(spacing=14)
        self.thumb = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, width_request=160, height_request=90,
                                 can_shrink=True, overflow=Gtk.Overflow.HIDDEN)
        self.thumb.add_css_class("thumb")
        self.thumb_box = Adw.Clamp(maximum_size=160, tightening_threshold=160, child=self.thumb,
                                   valign=Gtk.Align.START, hexpand=False)
        card.append(self.thumb_box)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER, hexpand=True)
        self.video_title = label("", ("title-4",), wrap=True, lines=3, ellipsize=Pango.EllipsizeMode.END,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.video_about = label("", ("dim-label",), wrap=True)
        self.whole = Gtk.Button(label="Show the Whole Playlist", halign=Gtk.Align.START, margin_top=4)
        self.whole.connect("clicked", lambda *_: self.look_up(playlist=True))
        for w in (self.video_title, self.video_about, self.whole):
            words.append(w)
        card.append(words)
        form.append(card)

        self.entries = Adw.ExpanderRow(title="Videos in this playlist")
        self.all_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.all_btn.add_css_class("flat")
        self.all_btn.connect("clicked", self._toggle_all)
        self.entries.add_suffix(self.all_btn)
        self.entries_list = Adw.PreferencesGroup()
        self.entries_list.add(self.entries)
        self.entry_rows: list[Gtk.Widget] = []
        form.append(self.entries_list)

        switch = Gtk.Box(halign=Gtk.Align.CENTER, homogeneous=True)
        switch.add_css_class("linked")
        self.video_btn = Gtk.ToggleButton(label="Video", width_request=120)
        self.audio_btn = Gtk.ToggleButton(label="Audio Only", group=self.video_btn)
        (self.audio_btn if self.settings["kind"] == "audio" else self.video_btn).set_active(True)
        self.video_btn.connect("toggled", lambda *_: self._sync_kind())
        switch.append(self.video_btn)
        switch.append(self.audio_btn)
        form.append(switch)

        self.groups = {}
        for kind in ("video", "audio"):
            group = Adw.PreferencesGroup()
            first = None
            for p in (p for p in presets.PRESETS if p.kind == kind):
                check = Gtk.CheckButton(valign=Gtk.Align.CENTER, group=first)
                first = first or check
                row = Adw.ActionRow(title=p.title, subtitle=p.detail, use_markup=False, activatable_widget=check)
                size = label("", ("dim-label", "numeric"))
                row.add_prefix(check)
                row.add_suffix(size)
                group.add(row)
                self.rows[p.id] = (row, check, size)
                check.connect("toggled", lambda c: c.get_active() and self._sync_format())
            chosen = self.settings[kind]
            self.rows[chosen if presets.BY_ID.get(chosen) and presets.BY_ID[chosen].kind == kind
                      else DEFAULTS[kind]][1].set_active(True)
            self.groups[kind] = group
            form.append(group)

        options = Adw.PreferencesGroup()
        self.quality = Adw.ComboRow(title="Resolution")
        self.quality.connect("notify::selected", lambda *_: self._on_quality())
        self.subs = Adw.SwitchRow(title="Include subtitles", subtitle="The ones the uploader provided, in every language",
                                  active=self.settings["subtitles"])
        self.folder_row = Adw.ActionRow(title="Save to", use_markup=False, activatable=True)
        self.folder_row.add_suffix(Gtk.Image(icon_name="folder-symbolic"))
        self.folder_row.connect("activated", lambda *_: self.pick_folder())
        for r in (self.quality, self.subs, self.folder_row):
            options.add(r)
        form.append(options)
        return form

    def _build_queue(self):
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="Downloads"))
        self.clear_btn = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Clear finished")
        self.clear_btn.connect("clicked", lambda *_: self.clear_finished())
        header.pack_start(self.clear_btn)
        self.queue = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START, margin_top=6,
                                 margin_bottom=12, margin_start=12, margin_end=12)
        self.queue.add_css_class("boxed-list")
        empty = Adw.StatusPage(title="Nothing Yet", description="Downloads appear here.")
        empty.add_css_class("compact")
        self.queue_stack = Gtk.Stack()
        self.queue_stack.add_named(empty, "empty")
        self.queue_stack.add_named(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.queue), "list")
        view = Adw.ToolbarView(content=self.queue_stack)
        view.add_top_bar(header)
        return view

    def _actions(self):
        for name, fn in (("update", self.update_engine), ("about", self.about)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda *_, fn=fn: fn())
            self.add_action(a)

    # ---- looking a link up

    def paste(self):
        def got(clip, res):
            try:
                text = clip.read_text_finish(res) or ""
            except GLib.Error:
                text = ""
            if engine.clean_url(text):
                self.open_url(text.strip())
            else:
                self.toast("There's no link on the clipboard")
        self.get_clipboard().read_text_async(None, got)

    def open_url(self, text: str):
        self._setting_url = True
        self.url.set_text(text)
        self._setting_url = False
        self.look_up()

    _setting_url = False
    _last_text = ""

    def _on_url_changed(self, entry):
        text = entry.get_text()
        # A whole link arriving in one go was pasted, so there is no need to press Enter.
        if not self._setting_url and len(text) - len(self._last_text) > 10 and engine.clean_url(text):
            GLib.idle_add(lambda: (self.look_up(), False)[1])
        self._last_text = text

    def look_up(self, playlist=False):
        if self.updating:
            return      # set_up() looks the link up when it is done
        url = engine.clean_url(self.url.get_text())
        if not url:
            self.toast("That doesn't look like a link")
            return
        if self.lookup:
            self.lookup.cancel()
        self.lookup = proc = engine.Proc()
        self.info = None
        self._page("loading")

        def done(info):
            if proc is self.lookup:
                self.lookup = None
                self._show_info(info, engine.playlist_in(url) and not playlist)

        def error(message, detail):
            if proc is self.lookup:
                self.lookup = None
                self.error.set_description(GLib.markup_escape_text(message))
                self._page("error")
        bg(lambda: engine.probe(url, playlist, proc), done, error)

    def _page(self, name):
        self.stack.set_visible_child_name(name)
        self.spinner.set_spinning(name == "loading")
        self.foot.set_visible(name == "form")

    def _show_info(self, info, in_playlist):
        self.info = info
        many = info["type"] == "playlist"
        self.video_title.set_label(info["title"])
        self.whole.set_visible(in_playlist)
        self.thumb_box.set_visible(not many)
        self.thumb.set_paintable(None)
        self.entries_list.set_visible(many)
        for r in self.entry_rows:
            self.entries.remove(r)
        self.entry_rows, self.checks = [], []
        if many:
            entries = info["entries"]
            total = sum(e.get("duration") or 0 for e in entries)
            about = [info.get("channel"), f"{len(entries)} videos", clock(total)]
            for e in entries:
                check = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
                row = Adw.ActionRow(title=e["title"], subtitle=clock(e.get("duration")), use_markup=False,
                                    activatable_widget=check, title_lines=1)
                row.add_prefix(check)
                check.connect("toggled", lambda *_: self._sync_sizes())
                self.entries.add_row(row)
                self.entry_rows.append(row)
                self.checks.append(check)
        else:
            about = [info.get("channel"), clock(info.get("duration"))]
            if info.get("thumbnail"):
                self._load_thumb(info)
        self.video_about.set_label(" · ".join(x for x in about if x))
        self._sync_kind()
        self._refresh_folder()
        self._page("form")

    def _load_thumb(self, info):
        def work():
            url = info["thumbnail"]
            if not url.startswith(("https://", "http://")):
                raise ValueError(url)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return Gdk.Texture.new_from_bytes(GLib.Bytes.new(r.read(5_000_000)))
        # A missing picture isn't worth telling anyone about.
        bg(work, lambda tex: self.info is info and self.thumb.set_paintable(tex), lambda *_: None)

    # ---- keeping the form in step

    @property
    def kind(self):
        return "video" if self.video_btn.get_active() else "audio"

    def preset(self) -> presets.Preset:
        return next(p for p in presets.PRESETS if p.kind == self.kind and self.rows[p.id][1].get_active())

    def _many(self):
        return bool(self.info) and self.info["type"] == "playlist"

    def _options(self, preset_id) -> list[dict]:
        return [] if not self.info or self._many() else self.info["options"].get(preset_id, [])

    def _sync_kind(self):
        for kind, group in self.groups.items():
            group.set_visible(kind == self.kind)
        for pid, (row, check, _size) in self.rows.items():
            row.set_sensitive(self._many() or not self.info or bool(self._options(pid)))
        self._sync_format()

    def _sync_format(self):
        if not hasattr(self, "quality"):
            return      # still building
        p = self.preset()
        if p.kind == "video":
            if self._many():
                names = [n for n, _ in PLAYLIST_LIMITS]
                values = [v for _, v in PLAYLIST_LIMITS]
            else:
                opts = self._options(p.id)
                names = [self._quality_text(o) for o in opts]
                values = [o["res"] for o in opts]
            self._filling = True
            self._limits = values
            self.quality.set_model(Gtk.StringList.new(names))
            # Keep the resolution that was asked for, or the nearest one below it.
            if self._wanted and values:
                self.quality.set_selected(next((i for i, v in enumerate(values) if v and v <= self._wanted), 0))
            self._filling = False
        self.quality.set_visible(p.kind == "video")
        has_subs = self._many() or bool(self.info and self.info.get("subtitles"))
        self.subs.set_visible(p.subtitles and has_subs)
        self._sync_sizes()

    _limits: list = []
    _wanted: int | None = None      # the resolution last picked by hand; None means the best there is
    _filling = False

    def _on_quality(self):
        if not self._filling:
            self._wanted = self._limit() if self.quality.get_selected() else None
            self._sync_sizes()

    def _limit(self):
        i = self.quality.get_selected()
        return self._limits[i] if 0 <= i < len(self._limits) else None

    @staticmethod
    def _quality_text(o):
        bits = [o["label"]]
        if o["fps"] > 30:
            bits.append(f"{o['fps']} fps")
        if o["hdr"]:
            bits.append("HDR")
        return " · ".join(bits + [o["vcodec"]])

    def _choice(self, preset_id) -> dict | None:
        """The option for this format that is closest to the resolution now selected."""
        opts = self._options(preset_id)
        if not opts or presets.BY_ID[preset_id].kind == "audio":
            return opts[0] if opts else None
        if preset_id == self.preset().id:
            return opts[min(self.quality.get_selected(), len(opts) - 1)]
        return next((o for o in opts if not self._wanted or (o["res"] or 0) <= self._wanted), opts[-1])

    def _sync_sizes(self):
        if not hasattr(self, "folder_row"):
            return
        for pid, (_row, _check, size) in self.rows.items():
            c = self._choice(pid)
            bits = [c.get("label", "").split(" ")[0], size_text(c["bytes"]) if c["bytes"] else ""] if c else []
            size.set_label(" · ".join(b for b in bits if b))
        if self._many():
            n = sum(c.get_active() for c in self.checks)
            self.go.set_label(f"Download {n}" if n != 1 else "Download 1 Video")
            self.go.set_sensitive(n > 0)
            self.all_btn.set_label("Select None" if n == len(self.checks) else "Select All")
            self.entries.set_subtitle(f"{n} of {len(self.checks)} selected")
        else:
            self.go.set_label("Download")
            self.go.set_sensitive(bool(self._choice(self.preset().id)))
        self._sync_note()

    def _sync_note(self):
        p, c = self.preset(), self._choice(self.preset().id)
        text = "Converted from YouTube's stream" if p.reencodes else "Copied from YouTube without re-encoding"
        free = engine.free_bytes(self.settings["folder"])
        low = bool(c and free is not None and c["download_bytes"] + max(c["download_bytes"], c["bytes"]) > free)
        self.space_note.set_label(f"Too big for this disk, which has {size_text(free)} free. Choose another folder."
                                  if low else text)
        (self.space_note.add_css_class if low else self.space_note.remove_css_class)("error")

    def _toggle_all(self, *_):
        on = not all(c.get_active() for c in self.checks)
        for c in self.checks:
            c.set_active(on)

    def _refresh_folder(self):
        free = engine.free_bytes(self.settings["folder"])
        self.folder_row.set_subtitle(nice_path(self.settings["folder"]) +
                                     (f" · {size_text(free)} free" if free is not None else ""))
        if self.info:
            self._sync_note()

    def pick_folder(self):
        dialog = Gtk.FileDialog(title="Save Downloads To")
        if Path(self.settings["folder"]).is_dir():
            dialog.set_initial_folder(Gio.File.new_for_path(self.settings["folder"]))

        def picked(d, res):
            try:
                path = d.select_folder_finish(res).get_path()
            except GLib.Error:
                return
            if path:
                self.settings["folder"] = path
                self._refresh_folder()
                self.save()
        dialog.select_folder(self, None, picked)

    def save(self):
        self.settings.update(kind=self.kind, subtitles=self.subs.get_active())
        self.settings[self.kind] = self.preset().id
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.settings, indent=2))
            tmp.replace(SETTINGS)
        except OSError as e:
            print("settings not saved:", e)

    # ---- queue

    def items(self) -> list[QueueItem]:
        out, i = [], 0
        while r := self.queue.get_row_at_index(i):
            out.append(r)
            i += 1
        return out

    def add_to_queue(self):
        self.save()
        p, subs, folder = self.preset(), self.subs.get_active(), self.settings["folder"]
        short = p.title.split(" (")[0] if p.kind == "video" else p.title
        if self._many():
            res = self._limit() if p.kind == "video" else None
            name = self.info["title"].replace("/", "_").strip(". ")[:120] or "Playlist"
            sub = str(Path(folder) / name)
            jobs = [(e["title"], e["url"], sub, res, None, short)
                    for e, c in zip(self.info["entries"], self.checks) if c.get_active()]
        else:
            c = self._choice(p.id)
            about = f"{short} · {c['label']}" if p.kind == "video" else short
            jobs = [(self.info["title"], self.info["url"], folder, c.get("res"), c, about)]
        for title, url, where, res, expected, about in jobs:
            self.queue.append(QueueItem(self, title, about, lambda u=url, w=where, r=res, x=expected:
                                        engine.Job(u, p.id, w, r, subs, x)))
        if self.split.get_collapsed():
            self.toast("Added to downloads")
        self.pump()

    def pump(self):
        """One at a time: it keeps YouTube from throttling and conversions from fighting."""
        if not self.updating and not any(i.state == "running" for i in self.items()):
            nxt = next((i for i in self.items() if i.state == "waiting"), None)
            if nxt:
                nxt.start()
        self.queue_changed()

    def queue_changed(self):
        items = self.items()
        self.queue_stack.set_visible_child_name("list" if items else "empty")
        self.clear_btn.set_sensitive(any(i.state not in ("waiting", "running") for i in items))

    def item_finished(self, item):
        self._refresh_folder()
        self.pump()
        if not self.is_active() and not any(i.state in ("running", "waiting") for i in self.items()):
            failed = sum(i.state == "failed" for i in self.items())
            if item.state != "cancelled":
                n = Gio.Notification.new("Downloads finished" if not failed else "Downloads finished with problems")
                n.set_body(item.name.get_label() if not failed else f"{failed} didn't work")
                self.get_application().send_notification("finished", n)

    def clear_finished(self):
        for i in self.items():
            if i.state not in ("waiting", "running"):
                self.queue.remove(i)
        self.queue_changed()

    def open_file(self, path):
        if self._exists(path):
            Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).launch(self, None, None)

    def show_file(self, path):
        if not self._exists(path):
            return
        if engine.WINDOWS:
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).open_containing_folder(self, None, None)

    def _exists(self, path):
        if path and Path(path).exists():
            return True
        self.toast("That file has been moved or deleted")
        return False

    # ---- the engine, and new versions of the app

    def set_up(self):
        """First start: fetch yt-dlp. The rest of the window works as soon as it is there."""
        self.updating = True
        self.setup.set_description("Downloading the part that talks to YouTube. This only happens once.")
        self.setup_bar.set_visible(True)
        self.setup_again.set_visible(False)
        self._page("setup")

        def report(fraction, text):
            self.setup_note.set_label(text)
            self.setup_bar.set_fraction(fraction or 0)

        def done(_version):
            self.updating = False
            self._page("empty")
            if self.url.get_text():
                self.look_up()

        def error(message, _detail):
            self.updating = False
            self.setup.set_description(GLib.markup_escape_text(message))
            self.setup_note.set_label("")
            self.setup_bar.set_visible(False)
            self.setup_again.set_visible(True)
        bg(lambda: engine.update_engine(lambda f, t: idle(report, f, t)), done, error)

    def _offer_app(self, version):
        if version:
            self.banner.set_title(f"Version {version} is available")
            self.banner.set_revealed(True)

    # ---- dialogs

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, use_markup=False))

    def show_detail(self, title, detail):
        text = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=12,
                            bottom_margin=12, left_margin=12, right_margin=12)
        text.get_buffer().set_text(detail.strip())
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=text, vexpand=True))
        view.add_top_bar(Adw.HeaderBar())
        Adw.Dialog(title=title, child=view, content_width=560, content_height=360).present(self)

    def update_engine(self):
        if self.updating or any(i.state == "running" for i in self.items()):
            self.toast("Wait for the current download to finish first")
            return
        self.updating = True
        self.toast("Updating the download engine")

        def finish(text):
            self.updating = False
            self.toast(text)
            self.pump()
        bg(engine.update_engine, lambda v: finish(f"Download engine is up to date ({v})"),
           lambda message, _detail: finish(message))

    def about(self):
        def show(version):
            Adw.AboutDialog(
                application_name=APP_NAME, application_icon=APP_ID, version=meta.VERSION,
                comments="Downloads with yt-dlp and converts with ffmpeg.\n\nYouTube only offers compressed "
                         "streams. “Copied” formats keep them exactly as they are; FLAC and WAV hold the same "
                         "sound without losing any more.\n\n"
                         f"Download engine: yt-dlp {version or 'not installed'}").present(self)
        bg(engine.engine_version, show, lambda *_: show(None))

    def _on_close(self, *_):
        busy = [i for i in self.items() if i.state in ("running", "waiting")]
        if not busy:
            if self.lookup:
                self.lookup.cancel()
            return False
        d = Adw.AlertDialog(heading="Stop Downloading?", body="Unfinished downloads will be discarded.")
        d.add_response("stay", "Keep Downloading")
        d.add_response("quit", "Stop and Quit")
        d.set_response_appearance("quit", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("stay")
        d.set_close_response("stay")

        def answer(_d, r):
            if r != "quit":
                return
            for i in self.items():
                if i.state == "waiting":
                    i.state = "cancelled"
            for i in busy:
                if i.state == "running":
                    i.cancel()
            self._wait_then_close(60)
        d.connect("response", answer)
        d.present(self)
        return True

    def _wait_then_close(self, tries):
        """Let the running job remove its working folder before the window goes."""
        def check():
            nonlocal tries
            tries -= 1
            if tries > 0 and any(i.state == "running" for i in self.items()):
                return True
            self.destroy()
            return False
        GLib.timeout_add(100, check)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win: Window | None = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        icons = Path(__file__).resolve().parent.parent / "icons"
        if icons.is_dir():
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(icons))
        Gtk.Window.set_default_icon_name(APP_ID)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_command_line(self, cl):
        self.activate()
        for arg in cl.get_arguments()[1:]:
            if engine.clean_url(arg):
                self.win.open_url(arg)
                break
        return 0

    def do_window_removed(self, window):
        Adw.Application.do_window_removed(self, window)
        if window is self.win:
            self.win = None

    def do_activate(self):
        if not self.win:
            self.win = Window(self)
        self.win.present()


def main(argv) -> int:
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(APP_NAME)
    return App().run(argv)
