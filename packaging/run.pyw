"""Starts the app on Windows. Run by the Start menu shortcut with the bundled pythonw.exe."""
import ctypes
import os
import sys

os.environ["PANGOCAIRO_BACKEND"] = "fc"     # the same text drawing as on Ubuntu
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from ytconverter import meta  # noqa: E402

ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(meta.APP_ID)     # its own taskbar button
from ytconverter.ui import main  # noqa: E402

sys.exit(main(sys.argv))
