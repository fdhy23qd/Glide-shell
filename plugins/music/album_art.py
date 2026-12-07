"""Small iTunes artwork lookup helper, used only from the Discord worker thread."""
import json
import urllib.parse
import urllib.request

_CACHE = {}
def get_artwork_url(title, artist):
    key = ((title or "").strip().lower(), (artist or "").strip().lower())
    if key in _CACHE:
        return _CACHE[key]
    parts = [x for x in (title, artist) if x and x.strip()]
    if not parts:
        _CACHE[key] = None
        return None
    params = urllib.parse.urlencode({"term": " ".join(parts), "media": "music", "entity": "song", "limit": 1})
    req = urllib.request.Request("https://itunes.apple.com/search?" + params, headers={"User-Agent": "GlideMusic/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=4) as response:
            results = json.load(response).get("results") or []
        art = results[0].get("artworkUrl100") if results else None
        result = art.replace("100x100bb", "600x600bb") if art else None
    except Exception:
        result = None
    _CACHE[key] = result
    return result
