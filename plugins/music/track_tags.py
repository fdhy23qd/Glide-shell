"""Read audio tags and embedded artwork for Glide Music Shell."""
import base64
from pathlib import Path

try:
    from mutagen import File as MutagenFile
except ImportError:
    MutagenFile = None

AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".mp4", ".aac", ".ogg", ".oga", ".opus", ".wav"}

def _fallback(path):
    stem = Path(path).stem
    for sep in (" - ", " – ", " — "):
        if sep in stem:
            artist, title = stem.split(sep, 1)
            if artist.strip() and title.strip():
                return title.strip(), artist.strip()
    return stem, ""

def _first(tags, key):
    try:
        value = tags.get(key)
        if not value:
            return ""
        value = value[0] if isinstance(value, list) else value
        return str(value).strip()
    except Exception:
        return ""

def read_track_info(path):
    title, artist = _fallback(path)
    result = {"title": title, "artist": artist, "album": "", "duration_ms": 0}
    if MutagenFile is None:
        return result
    try:
        audio = MutagenFile(path, easy=True)
        if audio is None:
            return result
        result["duration_ms"] = int((audio.info.length or 0) * 1000)
        tags = audio.tags
        if tags:
            result["title"] = _first(tags, "title") or title
            result["artist"] = _first(tags, "artist") or _first(tags, "albumartist") or artist
            result["album"] = _first(tags, "album")
    except Exception:
        pass
    return result

def read_embedded_cover(path):
    if MutagenFile is None:
        return None
    try:
        audio = MutagenFile(path)
        if audio is None:
            return None
        pictures = getattr(audio, "pictures", None)
        if pictures:
            front = [p for p in pictures if getattr(p, "type", 0) == 3]
            return (front or pictures)[0].data
        tags = audio.tags
        if not tags:
            return None
        if hasattr(tags, "getall"):
            frames = tags.getall("APIC")
            if frames:
                front = [f for f in frames if getattr(f, "type", 0) == 3]
                return (front or frames)[0].data
        covr = tags.get("covr") if hasattr(tags, "get") else None
        if covr:
            return bytes(covr[0])
        blocks = tags.get("metadata_block_picture") if hasattr(tags, "get") else None
        if blocks:
            from mutagen.flac import Picture
            pics = []
            for block in blocks:
                try:
                    pics.append(Picture(base64.b64decode(block)))
                except Exception:
                    pass
            if pics:
                front = [p for p in pics if getattr(p, "type", 0) == 3]
                return (front or pics)[0].data
    except Exception:
        pass
    return None
