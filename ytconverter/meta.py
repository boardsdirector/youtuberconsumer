"""The app's name and version. Rename the app here; the packaging scripts read this file too."""
NAME = "YouTuber Consumer"
SLUG = "youtuberconsumer"
APP_ID = f"local.{SLUG}.App"
VERSION = "1.0.0"
OWNER = "boardsdirector"                      # GitHub account the releases are on; filled in by packaging/build.sh
RUNTIME = "1"                   # Windows parts (Python, GTK, ffmpeg). Raise it when they change.
REPO_URL = f"https://github.com/{OWNER}/{SLUG}"
