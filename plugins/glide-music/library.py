"""Storage paths for the Glide Music personal Shell plugin."""
import os
from pathlib import Path


def app_dir(kind="data"):
    if kind == "cache":
        base = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    path = base / "glide-music-shell" / kind
    path.mkdir(parents=True, exist_ok=True)
    return path
