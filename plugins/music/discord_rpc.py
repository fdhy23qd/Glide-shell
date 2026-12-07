"""Discord Rich Presence worker, based on Glide Music's implementation."""
import queue
import threading
from pypresence import Presence, DiscordNotFound, PipeClosed
from album_art import get_artwork_url

class DiscordRPC:
    def __init__(self, client_id, large_image="glide_logo"):
        self.client_id = str(client_id)
        self.large_image = large_image
        self._queue = queue.Queue()
        self._rpc = None
        self._connected = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        if not self._thread.is_alive():
            self._thread.start()

    def update_track(self, title, artist, position_ms=0, duration_ms=0, playing=True):
        self._queue.put(("update", {"title": title or "Glide Music", "artist": artist or "",
            "position_ms": int(position_ms or 0), "duration_ms": int(duration_ms or 0), "playing": bool(playing)}))

    def clear(self):
        self._queue.put(("clear", None))

    def shutdown(self):
        self._queue.put(("stop", None))

    def _connect(self):
        try:
            self._rpc = Presence(self.client_id)
            self._rpc.connect()
            self._connected = True
        except Exception:
            self._connected = False

    def _run(self):
        self._connect()
        while True:
            try:
                action, data = self._queue.get(timeout=5)
            except queue.Empty:
                if not self._connected:
                    self._connect()
                continue
            if action == "stop":
                if self._connected:
                    try:
                        self._rpc.close()
                    except Exception:
                        pass
                return
            if not self._connected:
                self._connect()
                if not self._connected:
                    continue
            try:
                if action == "clear":
                    self._rpc.clear()
                else:
                    self._do_update(data)
            except (PipeClosed, BrokenPipeError, DiscordNotFound):
                self._connected = False
            except Exception:
                self._connected = False

    def _do_update(self, data):
        pos = _fmt(data["position_ms"])
        if data["duration_ms"] > 0:
            pos += " / " + _fmt(data["duration_ms"])
        state = (data["artist"] + " • " if data["artist"] else "") + pos
        artwork = get_artwork_url(data["title"], data["artist"]) or self.large_image
        label = (data["artist"] + " - " if data["artist"] else "") + data["title"]
        self._rpc.update(details=data["title"][:128], state=state[:128], large_image=artwork,
            large_text=label[:128], small_image="play" if data["playing"] else "pause",
            small_text="Играет" if data["playing"] else "Пауза")

def _fmt(ms):
    minutes, seconds = divmod(max(0, int(ms // 1000)), 60)
    return f"{minutes}:{seconds:02}"
