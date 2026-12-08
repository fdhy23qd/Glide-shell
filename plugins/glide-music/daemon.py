#!/usr/bin/env python3
"""Glide Music Shell backend. Local-only JSON API; playback and MPRIS live here."""
import json, os, random, threading, time, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PyQt6.QtCore import QCoreApplication, QTimer, QUrl, QObject, pyqtSignal, pyqtSlot
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput

from track_tags import AUDIO_EXTS, read_track_info, read_embedded_cover
from media_session import create_media_session
from discord_rpc import DiscordRPC
from album_art import get_artwork_url
from recommender import Taste, Recommender, track_key

DATA = Path(os.environ.get("XDG_DATA_HOME", str(Path.home()/".local/share"))) / "glide-music-shell"
DATA.mkdir(parents=True, exist_ok=True)
COVER = DATA / "cover"
SETTINGS = DATA / "state.json"
CLIENT_ID = "1539734149970002093"

class Engine(QObject):
    scanFinished = pyqtSignal(object)
    tagsReady = pyqtSignal(object)
    artworkReady = pyqtSignal(object)
    def __init__(self):
        super().__init__()
        self.app = QCoreApplication([])
        self.player = QMediaPlayer()
        self.audio = QAudioOutput()
        self.player.setAudioOutput(self.audio)
        self.library, self.queue, self.history = [], [], []
        self._tag_cache = {}
        self.scanFinished.connect(self._apply_scan)
        self.tagsReady.connect(self._apply_tags)
        self.artworkReady.connect(self._apply_artwork)
        self.cover_url = ""
        self._artwork_generation = 0
        self._snapshot = {}
        self.current = -1
        self.shuffle, self.loop = False, ""
        self.volume = 0.8
        self._resume_position = 0
        self._pending_position = 0
        self.search = ""
        self.session = create_media_session(lambda: self.audio.volume())
        cmd = self.session.commands
        cmd.play.connect(self.play); cmd.pause.connect(self.pause); cmd.toggle.connect(self.toggle)
        cmd.stop.connect(self.stop); cmd.next.connect(self.next); cmd.previous.connect(self.previous)
        cmd.seek.connect(self.seek); cmd.set_shuffle.connect(self.set_shuffle); cmd.set_loop.connect(self.set_loop)
        self.discord = DiscordRPC(CLIENT_ID)
        self.discord.start()
        self.discord_on = True

        # Персональные рекомендации используют тот же профиль прослушивания,
        # но работают отдельно от основного движка и не заменяют его MPRIS-сессию.
        self.taste = Taste()
        self.recommender = Recommender(self.taste)
        self.recommendations = []
        self.recommendation_status = "Нажми «Рекомендации», чтобы подобрать музыку"
        self.recommender.recommendations_ready.connect(self._on_recommendations)
        self.recommender.failed.connect(self._on_recommendation_failed)
        self._listened_ms = 0
        self._preview_item = None
        self._preview_soft = set()
        self.preview_audio = QAudioOutput()
        self.preview_player = QMediaPlayer()
        self.preview_player.setAudioOutput(self.preview_audio)
        self.preview_player.positionChanged.connect(self._preview_position)
        self.listen_timer = QTimer()
        self.listen_timer.setInterval(1000)
        self.listen_timer.timeout.connect(self._accumulate_listening)
        self.listen_timer.start()
        self.app.aboutToQuit.connect(self._record_current_track)
        self.player.positionChanged.connect(self.position_changed)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.playbackStateChanged.connect(self.playback_changed)
        self.player.mediaStatusChanged.connect(self.media_status_changed)
        self.load_state()
        self.audio.setVolume(self.volume)
        if self.current >= 0:
            self.load(self.current, autoplay=False, pos=self._resume_position)
        self.save_timer = QTimer()
        self.save_timer.setInterval(5000)
        self.save_timer.timeout.connect(self.save)
        self.save_timer.start()
        self.timer = QTimer()
        self.timer.setInterval(15000)
        self.timer.timeout.connect(self.update_rpc)
        self.timer.start()
        self.snapshot_timer = QTimer()
        self.snapshot_timer.setInterval(500)
        self.snapshot_timer.timeout.connect(self._refresh_snapshot)
        self.snapshot_timer.start()
        self._refresh_snapshot()

    def load_state(self):
        try:
            d=json.loads(SETTINGS.read_text())
            self.library=d.get("library",[]); self.shuffle=bool(d.get("shuffle",False))
            self.loop=d.get("loop",""); self.volume=float(d.get("volume",0.8))
            self._resume_position=int(d.get("position",0) or 0)
            last=d.get("current")
            if last in self.library: self.current=self.library.index(last)
        except Exception: pass

    def save(self):
        try:
            SETTINGS.write_text(json.dumps({"library":self.library,"shuffle":self.shuffle,"loop":self.loop,
                "volume":self.volume,"current":self.path,"position":self._pending_position or self.player.position()},ensure_ascii=False))
        except OSError: pass

    @property
    def path(self): return self.library[self.current] if 0 <= self.current < len(self.library) else ""
    @property
    def info(self):
        if not self.path: return {}
        if self.path not in self._tag_cache: self._tag_cache[self.path] = read_track_info(self.path)
        return self._tag_cache[self.path]
    def scan(self, folder):
        def worker():
            found=[]
            for root, dirs, names in os.walk(folder):
                dirs.sort(key=str.casefold)
                for name in sorted(names,key=str.casefold):
                    p=str(Path(root)/name)
                    if Path(name).suffix.lower() in AUDIO_EXTS: found.append(p)
            found=list(dict.fromkeys(found))
            self.scanFinished.emit(found)
            batch={}
            for p in found:
                batch[p]=read_track_info(p)
                if len(batch)>=80:
                    self.tagsReady.emit(batch); batch={}
            if batch: self.tagsReady.emit(batch)
        threading.Thread(target=worker,daemon=True).start()
        return 0
    def _apply_scan(self, found):
        self.library=found; self.current=-1; self.queue=[]; self.history=[]
        self._tag_cache={}
        self.save()
    def _apply_tags(self, tags):
        self._tag_cache.update(tags)

    def add_files(self, paths):
        for p in paths:
            p=str(Path(p).expanduser())
            if Path(p).is_file() and Path(p).suffix.lower() in AUDIO_EXTS and p not in self.library: self.library.append(p)
        self.save()
    def load(self, index, autoplay=True, pos=0):
        if not 0 <= index < len(self.library): return
        next_path = self.library[index]
        if self.path and self.path != next_path:
            self._record_current_track()
        self.current=index; p=self.path
        self._pending_position=int(pos or 0)
        self.player.setSource(QUrl.fromLocalFile(p))
        if self._pending_position and self.player.duration()>0:
            self.player.setPosition(self._pending_position); self._pending_position=0
        if autoplay: self.player.play()
        self.history.append(p); self.history=self.history[-500:]
        self.session.set_track(self.info.get("title",""),self.info.get("artist",""),self.info.get("album",""),self.info.get("duration_ms",0))
        self.session.set_modes(self.shuffle,self.loop)
        self.set_cover()
        self.save()
    def set_cover(self):
        # Each track gets its own generation so a slow search for the previous
        # track cannot replace the artwork of the currently selected one.
        self._artwork_generation += 1
        generation = self._artwork_generation
        self.cover_url = ""
        try:
            data = read_embedded_cover(self.path)
            if data:
                COVER.write_bytes(data)
                self.session.set_cover(COVER, "")
            else:
                COVER.unlink(missing_ok=True)
                info = self.info
                title, artist = info.get("title", ""), info.get("artist", "")
                def lookup():
                    url = get_artwork_url(title, artist) or ""
                    self.artworkReady.emit((generation, url))
                threading.Thread(target=lookup, daemon=True).start()
        except Exception:
            pass

    def _apply_artwork(self, result):
        generation, url = result
        if generation != self._artwork_generation:
            return
        self.cover_url = url or ""
        self.session.set_cover(None, self.cover_url)
    def _accumulate_listening(self):
        if self.path and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._listened_ms += self.listen_timer.interval()

    def _record_current_track(self):
        if not self.path or self._listened_ms <= 0:
            return
        listened = self._listened_ms
        self._listened_ms = 0
        info = self.info
        if info.get("artist"):
            self.taste.record(info, listened, self.player.duration() or info.get("duration_ms") or 0)

    def _recommendation_library_infos(self):
        infos = []
        for path in self.library:
            info = self._tag_cache.get(path)
            if info is None:
                try:
                    info = read_track_info(path)
                    self._tag_cache[path] = info
                except Exception:
                    continue
            infos.append({
                "title": info.get("title", ""),
                "artist": info.get("artist", ""),
                "album": info.get("album", ""),
                "duration_ms": info.get("duration_ms", 0),
            })
        return infos

    def _on_recommendations(self, items):
        self.recommendations = list(items or [])
        self.recommendation_status = f"Рекомендации: {len(self.recommendations)}" if self.recommendations else "Ничего не нашлось"

    def _on_recommendation_failed(self, message):
        self.recommendation_status = str(message)

    def _preview_position(self, position):
        item = self._preview_item
        if item and position >= 20_000:
            key = track_key(item.get("artist", ""), item.get("title", ""))
            if key not in self._preview_soft:
                self._preview_soft.add(key)
                self.recommender.feedback(item, 0.5)

    def _recommendation_command(self, data):
        action = data.get("recommendation_action", "refresh")
        index = int(data.get("index", -1))
        item = self.recommendations[index] if 0 <= index < len(self.recommendations) else None
        if action == "refresh":
            infos = self._recommendation_library_infos()
            if not infos:
                self.recommendation_status = "Сначала добавь музыку в библиотеку"
                return
            self.recommendation_status = "Подбираю рекомендации…"
            self.recommender.refresh(infos, force=bool(data.get("force", False)))
        elif action == "preview" and item:
            url = QUrl(item.get("preview", ""))
            if not url.isValid() or url.scheme() != "https":
                self.recommendation_status = "Превью недоступно"
                return
            if (self.preview_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                    and self.preview_player.source() == url):
                self.preview_player.pause()
                return
            self.player.pause()
            self._preview_item = item
            self.preview_player.setSource(url)
            self.preview_player.play()
        elif action == "like" and item:
            self.taste.bump(item.get("artist", ""), 0.7)
            self.recommender.feedback(item, 1.0)
            self.recommendation_status = "Запомнил: нравится"
        elif action == "dismiss" and item:
            self.taste.dismiss(item.get("artist", ""), item.get("title", ""))
            self.recommender.feedback(item, -1.0)
            self.recommendations = [x for x in self.recommendations
                if track_key(x.get("artist", ""), x.get("title", "")) != track_key(item.get("artist", ""), item.get("title", ""))]
        elif action == "dislike_artist" and item:
            self.taste.dislike_artist(item.get("artist", ""))
            self.recommender.feedback(item, -1.5)
            artist = item.get("artist", "").casefold()
            self.recommendations = [x for x in self.recommendations
                if x.get("artist", "").casefold() != artist]

    def play(self):
        if self.preview_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.preview_player.stop()
        if self.path: self.player.play()
        elif self.library: self.load(0)
    def pause(self): self.player.pause()
    def toggle(self):
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.pause()
        else: self.play()
    def stop(self): self._record_current_track(); self.player.stop()
    def next(self):
        if self.queue:
            p=self.queue.pop(0)
            if p in self.library: self.load(self.library.index(p)); return
        if not self.library: return
        if self.shuffle:
            remaining=[i for i,p in enumerate(self.library) if p not in self.history]
            if not remaining: self.history=self.history[-1:]; remaining=[i for i in range(len(self.library)) if i!=self.current]
            self.load(random.choice(remaining or [self.current]))
        else:
            nxt=self.current+1
            if nxt>=len(self.library):
                if self.loop!="all": self.stop(); return
                nxt=0
            self.load(nxt)
    def previous(self):
        if self.player.position()>5000: self.player.setPosition(0); return
        if len(self.history)>1:
            prev=self.history[-2]
            if prev in self.library: self.load(self.library.index(prev))
        elif self.library: self.load(max(0,self.current-1))
    def seek(self, ms): self.player.setPosition(max(0,int(ms)))
    def set_shuffle(self,on):
        self.shuffle=bool(on); self.session.set_modes(self.shuffle,self.loop); self.save()
    def set_loop(self,mode):
        self.loop=mode if mode in ("one","all") else ""; self.session.set_modes(self.shuffle,self.loop); self.save()
    def position_changed(self,pos):
        self.session.set_position(pos)
    def duration_changed(self,dur):
        self.session.set_length(dur)
        if self._pending_position and dur>0:
            self.player.setPosition(min(self._pending_position,dur)); self._pending_position=0
    def playback_changed(self,state):
        playing=state==QMediaPlayer.PlaybackState.PlayingState
        if playing and self.preview_player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self.preview_player.stop()
        self.session.set_status("Playing" if playing else ("Paused" if state==QMediaPlayer.PlaybackState.PausedState else "Stopped"))
        self.update_rpc()
    def media_status_changed(self,status):
        if status==QMediaPlayer.MediaStatus.EndOfMedia:
            self._record_current_track()
            if self.loop=="one": self.player.setPosition(0); self.player.play()
            else: self.next()
    def update_rpc(self):
        if not self.path or not self.discord_on: self.discord.clear(); return
        i=self.info
        self.discord.update_track(i.get("title"),i.get("artist"),self.player.position(),self.player.duration(),
            self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState)
    def _refresh_snapshot(self):
        i=self.info
        items=[]
        for p in self.library:
            tag=self._tag_cache.get(p) or {"title":Path(p).stem,"artist":""}
            items.append({"path":p,"title":tag.get("title") or Path(p).stem,"artist":tag.get("artist","")})
        self._snapshot={"ok":True,"library":items,"current":self.path,"track":i,
            "position":self.player.position(),"duration":self.player.duration(),
            "playing":self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState,
            "shuffle":self.shuffle,"loop":self.loop,"volume":self.audio.volume(),"queue":list(self.queue),"artwork_url":self.cover_url,
            "recommendations":self.recommendations,"recommendation_status":self.recommendation_status,
            "preview_playing":self.preview_player.playbackState()==QMediaPlayer.PlaybackState.PlayingState}
    def state(self):
        return dict(self._snapshot)
    def command(self,d):
        a=d.get("action","")
        if a=="scan": return {"count":self.scan(d.get("path",""))}
        if a=="recommend": self._recommendation_command({"action":"refresh","force":d.get("force",False)})
        elif a=="recommend_action": self._recommendation_command(d)
        if a=="add": self.add_files(d.get("paths",[]))
        elif a=="play": self.play()
        elif a=="pause": self.pause()
        elif a=="toggle": self.toggle()
        elif a=="stop": self.stop()
        elif a=="next": self.next()
        elif a=="previous": self.previous()
        elif a=="seek": self.seek(d.get("position",0))
        elif a=="volume": self.audio.setVolume(max(0,min(1,float(d.get("value",0.8))))); self.volume=self.audio.volume(); self.save()
        elif a=="track": self.load(int(d.get("index",-1)))
        elif a=="shuffle": self.set_shuffle(d.get("value",False))
        elif a=="loop": self.set_loop(d.get("value",""))
        elif a=="queue": 
            p=d.get("path","")
            if p in self.library and p not in self.queue: self.queue.append(p)
        elif a=="remove":
            p=d.get("path","")
            if p in self.library:
                idx=self.library.index(p); self.library.remove(p)
                if idx==self.current: self.stop(); self.current=-1
                elif idx<self.current: self.current-=1
                self.save()
        elif a=="discord": self.discord_on=bool(d.get("value",True))
        return {"ok":True}

engine=None
dispatcher=None
class Dispatcher(QObject):
    commandReceived = pyqtSignal(object)
    def __init__(self):
        super().__init__()
        self.commandReceived.connect(self.run)
    @pyqtSlot(object)
    def run(self,d):
        engine.command(d)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def _send(self, code, payload, ctype="application/json"):
        body=payload if isinstance(payload,bytes) else json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type",ctype); self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("Access-Control-Allow-Headers","Content-Type"); self.send_header("Access-Control-Allow-Methods","GET,POST,OPTIONS")
        self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_OPTIONS(self): self._send(200,{})
    def do_GET(self):
        if self.path.startswith("/cover"):
            try:
                data = COVER.read_bytes()
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    content_type = "image/png"
                elif data.startswith(bytes((255, 216, 255))):
                    content_type = "image/jpeg"
                elif data.startswith((b"GIF87a", b"GIF89a")):
                    content_type = "image/gif"
                elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    content_type = "image/webp"
                else:
                    content_type = "application/octet-stream"
                self._send(200, data, content_type)
            except OSError:
                self._send(404, b"")
        elif self.path.startswith("/state"): self._send(200,engine.state())
        else: self._send(404,{"ok":False})
    def do_POST(self):
        try: d=json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or b"{}")
        except Exception: self._send(400,{"ok":False}); return
        if self.path != "/command": self._send(404,{"ok":False}); return
        dispatcher.commandReceived.emit(d)
        self._send(200,{"ok":True})

def main():
    global engine, dispatcher
    engine=Engine(); dispatcher=Dispatcher()
    server=ThreadingHTTPServer(("127.0.0.1",17861),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    engine.app.exec()
if __name__=="__main__": main()
