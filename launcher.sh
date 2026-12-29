#!/bin/sh
# Installed as the "youtuberconsumer" command. Usage: youtuberconsumer [LINK]
# Works from this folder and once installed. Uses the system Python, which has the GTK bindings.
app=$(dirname "$(readlink -f "$0")")
unset LD_LIBRARY_PATH LD_PRELOAD GTK_PATH GIO_MODULE_DIR GSETTINGS_SCHEMA_DIR LOCPATH GDK_PIXBUF_MODULE_FILE PYTHONHOME
PYTHONPATH="$app" PYTHONDONTWRITEBYTECODE=1 exec /usr/bin/python3 -P -m ytconverter "$@"
