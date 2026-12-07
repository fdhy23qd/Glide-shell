"""MPRIS media session adapter for Glide Music Shell."""
import asyncio
import sys
import threading
from PyQt6.QtCore import QObject, pyqtSignal

class MediaCommands(QObject):
    play = pyqtSignal()
    pause = pyqtSignal()
    toggle = pyqtSignal()
    stop = pyqtSignal()
    next = pyqtSignal()
    previous = pyqtSignal()
    seek = pyqtSignal(int)
    raise_window = pyqtSignal()
    set_shuffle = pyqtSignal(bool)
    set_loop = pyqtSignal(str)

class NullSession:
    name = ""
    def __init__(self, commands): self.commands = commands
    def set_track(self, title, artist, album, duration_ms): pass
    def set_length(self, duration_ms): pass
    def set_status(self, status): pass
    def set_position(self, position_ms, seeked=False): pass
    def set_cover(self, path, url): pass
    def set_modes(self, shuffle, loop): pass
    def close(self): pass

class MprisSession(NullSession):
    name = "MPRIS"
    def __init__(self, commands, volume_getter):
        super().__init__(commands)
        self._player = None
        self._pending = []
        self._lock = threading.Lock()
        from mpris import start_mpris
        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                player = loop.run_until_complete(start_mpris(commands, volume_getter))
            except Exception as exc:
                print("Glide Music MPRIS unavailable:", exc, flush=True)
                return
            with self._lock:
                self._player = player
                pending, self._pending = self._pending, []
            for callback in pending:
                callback(player)
            loop.run_forever()
        threading.Thread(target=run, daemon=True).start()

    def _call(self, callback):
        with self._lock:
            player = self._player
            if player is None:
                self._pending.append(callback)
                return
        callback(player)

    def set_track(self, title, artist, album, duration_ms):
        self._call(lambda p: p.set_track(title, artist, album, duration_ms))
    def set_length(self, duration_ms):
        self._call(lambda p: p.set_length(duration_ms))
    def set_status(self, status):
        self._call(lambda p: p.set_playback_status(status))
    def set_position(self, position_ms, seeked=False):
        with self._lock: player = self._player
        if player is not None: player.set_position(position_ms, seeked)
    def set_modes(self, shuffle, loop):
        self._call(lambda p: p.set_modes(shuffle, loop))
    def set_cover(self, path, url):
        art = path.as_uri() if path else (url or "")
        self._call(lambda p: p.set_art_url(art))

def create_media_session(volume_getter):
    commands = MediaCommands()
    if sys.platform.startswith("linux"):
        try: return MprisSession(commands, volume_getter)
        except Exception as exc: print("Glide Music MPRIS unavailable:", exc, flush=True)
    return NullSession(commands)
