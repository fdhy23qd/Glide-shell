"""MPRIS2 service used by Glide Music Shell."""
import asyncio
import os
from dbus_next import NameFlag, RequestNameReply, Variant
from dbus_next.aio import MessageBus
from dbus_next.service import PropertyAccess, ServiceInterface, dbus_property, method, signal

class MPRISRoot(ServiceInterface):
    def __init__(self, commands):
        super().__init__("org.mpris.MediaPlayer2")
        self.commands = commands
    @dbus_property(access=PropertyAccess.READ)
    def Identity(self) -> "s": return "Glide Music"
    @dbus_property(access=PropertyAccess.READ)
    def CanQuit(self) -> "b": return False
    @dbus_property(access=PropertyAccess.READ)
    def CanRaise(self) -> "b": return False
    @dbus_property(access=PropertyAccess.READ)
    def HasTrackList(self) -> "b": return False
    @dbus_property(access=PropertyAccess.READ)
    def SupportedUriSchemes(self) -> "as": return ["file"]
    @dbus_property(access=PropertyAccess.READ)
    def SupportedMimeTypes(self) -> "as": return ["audio/mpeg", "audio/flac", "audio/x-wav", "audio/ogg", "audio/opus", "audio/mp4"]
    @method()
    def Quit(self): pass
    @method()
    def Raise(self): pass

class MPRISPlayer(ServiceInterface):
    def __init__(self, commands, loop, volume_getter):
        super().__init__("org.mpris.MediaPlayer2.Player")
        self.commands, self.loop, self.volume_getter = commands, loop, volume_getter
        self.title, self.artist, self.album, self.length = "Glide Music", [], "", 0
        self.art_url, self.track_no, self._status, self._position = "", 0, "Stopped", 0
        self.loop_status, self.shuffle = "None", False
    def _track_id(self): return f"/org/glide/music/track/{self.track_no}"
    @method()
    def Play(self): self.commands.play.emit()
    @method()
    def Pause(self): self.commands.pause.emit()
    @method()
    def PlayPause(self): self.commands.toggle.emit()
    @method()
    def Stop(self): self.commands.stop.emit()
    @method()
    def Next(self): self.commands.next.emit()
    @method()
    def Previous(self): self.commands.previous.emit()
    @method()
    def Seek(self, offset: "x"): self.commands.seek.emit(max(0, self._position + int(offset) // 1000))
    @method()
    def SetPosition(self, track_id: "o", position: "x"):
        if track_id == self._track_id(): self.commands.seek.emit(int(position) // 1000)
    @method()
    def OpenUri(self, uri: "s"): pass
    @signal()
    def Seeked(self) -> "x": return int(self._position) * 1000
    @dbus_property(access=PropertyAccess.READ)
    def PlaybackStatus(self) -> "s": return self._status
    @dbus_property(access=PropertyAccess.READ)
    def Metadata(self) -> "a{sv}":
        meta = {"mpris:trackid": Variant("o", self._track_id()), "xesam:title": Variant("s", self.title),
                "xesam:artist": Variant("as", self.artist), "mpris:length": Variant("x", int(self.length) * 1000)}
        if self.album: meta["xesam:album"] = Variant("s", self.album)
        if self.art_url: meta["mpris:artUrl"] = Variant("s", self.art_url)
        return meta
    @dbus_property(access=PropertyAccess.READ)
    def Position(self) -> "x": return int(self._position) * 1000
    @dbus_property()
    def LoopStatus(self) -> "s": return self.loop_status
    @LoopStatus.setter
    def LoopStatus(self, value: "s"):
        if value in ("None", "Track", "Playlist"):
            self.commands.set_loop.emit({"None": "", "Track": "one", "Playlist": "all"}[value])
    @dbus_property()
    def Shuffle(self) -> "b": return self.shuffle
    @Shuffle.setter
    def Shuffle(self, value: "b"): self.commands.set_shuffle.emit(bool(value))
    @dbus_property(access=PropertyAccess.READ)
    def Rate(self) -> "d": return 1.0
    @dbus_property(access=PropertyAccess.READ)
    def MinimumRate(self) -> "d": return 1.0
    @dbus_property(access=PropertyAccess.READ)
    def MaximumRate(self) -> "d": return 1.0
    @dbus_property(access=PropertyAccess.READ)
    def Volume(self) -> "d":
        try: return float(self.volume_getter())
        except Exception: return 1.0
    @dbus_property(access=PropertyAccess.READ)
    def CanGoNext(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def CanGoPrevious(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def CanPlay(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def CanPause(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def CanSeek(self) -> "b": return True
    @dbus_property(access=PropertyAccess.READ)
    def CanControl(self) -> "b": return True
    def set_track(self, title, artist, album, duration_ms):
        self.title, self.artist, self.album = title or "Glide Music", ([artist] if artist else []), album or ""
        self.length, self.art_url = int(duration_ms or 0), ""
        self.track_no += 1
        self._notify({"Metadata": self.Metadata})
    def set_length(self, duration_ms):
        if int(duration_ms or 0) != self.length:
            self.length = int(duration_ms or 0); self._notify({"Metadata": self.Metadata})
    def set_art_url(self, url):
        if url != self.art_url:
            self.art_url = url or ""; self._notify({"Metadata": self.Metadata})
    def set_modes(self, shuffle, loop):
        status = {"one": "Track", "all": "Playlist"}.get(loop, "None")
        changed = {}
        if bool(shuffle) != self.shuffle: self.shuffle = bool(shuffle); changed["Shuffle"] = self.shuffle
        if status != self.loop_status: self.loop_status = status; changed["LoopStatus"] = status
        if changed: self._notify(changed)
    def set_playback_status(self, status):
        if status != self._status: self._status = status; self._notify({"PlaybackStatus": status})
    def set_position(self, position_ms, seeked=False):
        self._position = int(position_ms or 0)
        if seeked: self.loop.call_soon_threadsafe(self.Seeked)
    def _notify(self, changed):
        self.loop.call_soon_threadsafe(lambda: self.emit_properties_changed(changed))

async def start_mpris(commands, volume_getter):
    loop = asyncio.get_running_loop()
    bus = await MessageBus().connect()
    root, player = MPRISRoot(commands), MPRISPlayer(commands, loop, volume_getter)
    bus.export("/org/mpris/MediaPlayer2", root)
    bus.export("/org/mpris/MediaPlayer2", player)
    reply = await bus.request_name("org.mpris.MediaPlayer2.GlideMusic", NameFlag.DO_NOT_QUEUE)
    if reply != RequestNameReply.PRIMARY_OWNER:
        await bus.request_name(f"org.mpris.MediaPlayer2.GlideMusic.instance{os.getpid()}", NameFlag.DO_NOT_QUEUE)
    return player
