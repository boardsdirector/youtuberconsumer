"""Draws icon.svg as PNGs (hicolor layout) and a Windows .ico. Usage: icons.py OUT_FOLDER"""
import subprocess
import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg  # noqa: E402

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from ytconverter import meta  # noqa: E402

out = Path(sys.argv[1])
svg = Rsvg.Handle.new_from_file(str(root / "icon.svg"))
pngs = []
for size in (16, 24, 32, 48, 64, 128, 256):
    image = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    box = Rsvg.Rectangle()
    box.x = box.y = 0
    box.width = box.height = size
    svg.render_document(cairo.Context(image), box)
    png = out / f"icons/hicolor/{size}x{size}/apps/{meta.APP_ID}.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    image.write_to_png(str(png))
    pngs.append(png)
subprocess.run(["icotool", "-c", "-o", out / "icon.ico", *pngs[:-1], f"--raw={pngs[-1]}"], check=True)

# The picture beside the installer's first and last page (Windows wants an old-style BMP).
side = cairo.ImageSurface(cairo.FORMAT_RGB24, 328, 628)
c = cairo.Context(side)
shade = cairo.LinearGradient(0, 0, 0, 628)
shade.add_color_stop_rgb(0, 0.29, 0.25, 0.39)
shade.add_color_stop_rgb(1, 0.12, 0.09, 0.19)
c.set_source(shade)
c.paint()
box = Rsvg.Rectangle()
box.x, box.y, box.width, box.height = 64, 200, 200, 200
svg.render_document(c, box)
side.write_to_png(str(out / "side.png"))
subprocess.run(["convert", out / "side.png", "-resize", "164x314!", "-type", "TrueColor", f"BMP3:{out / 'side.bmp'}"],
               check=True)
