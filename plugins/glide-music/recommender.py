"""
Рекомендации для Glide Music, версия 2: оценивает каждый трек по нескольким сигналам сразу.

Сигналы (у каждого свой вес, веса подстраиваются под ваши лайки и пропуски):
  artist   — близость к исполнителям, которых вы слушаете (Deezer «related»)
  genre    — совпадение жанрового профиля (жанры альбомов исполнителя)
  context  — что вы слушаете в это время суток и в будни/выходные
  lang     — письменность исполнителя/названия (кириллица, латиница, …)
  era      — близость к «вашей» эпохе (по годам выхода альбомов)
Плюс: последовательности (что обычно играет после текущего исполнителя) и
осознанный эксперимент — ~20% выдачи берётся не по рейтингу, чтобы не застрять в пузыре.

Источник данных — публичный Deezer API (без ключа). Зависимости: PyQt6 + стандартная библиотека.

Расширение (этап 2, аудио): Recommender.extra_scorers["audio"] = fn(candidate) -> 0..1;
новый сигнал автоматически войдёт в сумму и в обучение весов.
"""

import json
import math
import os
import random
import re
import threading
import time
import urllib.parse
import urllib.request

from PyQt6.QtCore import QObject, pyqtSignal

from library import app_dir

API = "https://api.deezer.com"
HEADERS = {"User-Agent": "GlideMusic/1.0"}
CACHE_TTL = 12 * 3600
INFO_TTL = 30 * 24 * 3600
EXPLORE_SHARE = 0.2
DEFAULT_W = {"artist": 1.0, "genre": 0.8, "context": 0.5, "lang": 0.4, "era": 0.3}
LEARN_RATE = 0.15
PART_RU = {"night": "ночь", "morning": "утро", "day": "день", "evening": "вечер"}
_NOISE = re.compile(r"\s*[\(\[].*?[\)\]]|\s+-\s+(remaster|live|radio|single|version).*$", re.I)

_rl_lock = threading.Lock()
_last_call = [0.0]


def _norm(text):
    return _NOISE.sub("", text or "").casefold().strip()


def track_key(artist, title):
    return f"{_norm(artist)}|{_norm(title)}"


def script_of(text):
    """Преобладающая письменность: cyr / lat / oth."""
    c = l = o = 0
    for ch in text or "":
        if not ch.isalpha():
            continue
        n = ord(ch)
        if 0x400 <= n <= 0x52F:
            c += 1
        elif n < 0x250:
            l += 1
        else:
            o += 1
    if not (c or l or o):
        return "?"
    return max((("cyr", c), ("lat", l), ("oth", o)), key=lambda x: x[1])[0]


def context_keys(now=None):
    """('evening', 'we') — часть суток и тип дня; по ним копится контекстный вкус."""
    t = time.localtime(now)
    part = ("night" if t.tm_hour < 6 else "morning" if t.tm_hour < 12
            else "day" if t.tm_hour < 18 else "evening")
    return part, ("we" if t.tm_wday >= 5 else "wd")


def _get(path, **params):
    with _rl_lock:                                   # лимит Deezer ≈ 50 запросов / 5 с
        wait = 0.12 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path, data):
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _unit(d):
    s = sum(v for v in d.values() if v > 0)
    return {k: v / s for k, v in d.items() if v > 0} if s > 0 else {}


def _cos(a, b):
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0.0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


# ───────────────────────────── вкус ─────────────────────────────

class Taste:
    """Всё, что плеер узнал о вас: оценки исполнителей (общие и по контексту),
    переходы между исполнителями, чёрный список и обученные веса сигналов."""

    def __init__(self):
        self._file = app_dir("data") / "taste.json"
        self._lock = threading.Lock()
        d = _load(self._file, {})
        self.artists = d.get("artists", {})            # исполнитель -> балл
        self.ctx = d.get("ctx", {})                    # "p:evening"/"d:we" -> {исполнитель: балл}
        self.trans = d.get("trans", {})                # прошлый -> {следующий: сколько раз}
        self.last = d.get("last", "")
        self.disliked = set(d.get("disliked", []))
        self.dismissed = set(d.get("dismissed", []))
        self.w = dict(DEFAULT_W)
        self.w.update(d.get("w", {}))

    def _bump_unlocked(self, artist, delta, decay=True):
        part, day = context_keys()
        if decay:
            for k in self.artists:                      # свежее важнее старого
                self.artists[k] *= 0.995
        self.artists[artist] = max(-3.0, self.artists.get(artist, 0.0) + delta)
        for key in ("p:" + part, "d:" + day):
            b = self.ctx.setdefault(key, {})
            b[artist] = max(-3.0, b.get(artist, 0.0) + delta)

    def record(self, info, listened_ms, duration_ms=None):
        """Вызвать, когда трек закончился или его переключили."""
        artist = _norm(info.get("artist"))
        if not artist:
            return
        duration_ms = duration_ms or info.get("duration_ms") or 0
        ratio = listened_ms / duration_ms if duration_ms else 0.5
        if ratio >= 0.8:
            delta = 1.0
        elif ratio < 0.25 and listened_ms < 30_000:
            delta = -0.5
        else:
            delta = 0.3
        with self._lock:
            self._bump_unlocked(artist, delta)
            if self.last and self.last != artist and delta > 0:
                tr = self.trans.setdefault(self.last, {})
                tr[artist] = tr.get(artist, 0) + 1
            self.last = artist
        self.save()

    def bump(self, artist, delta):
        with self._lock:
            self._bump_unlocked(_norm(artist), delta, decay=False)
        self.save()

    def learn(self, features, y):
        """Подстройка весов: y>0 — понравилось, y<0 — нет. Признак выше 0.5 двигает вес по знаку y."""
        with self._lock:
            for name, v in features.items():
                cur = self.w.get(name, 0.5)
                self.w[name] = min(3.0, max(0.1, cur + LEARN_RATE * y * (v - 0.5)))
        self.save()

    def dislike_artist(self, artist):
        with self._lock:
            self.disliked.add(_norm(artist))
        self.save()

    def dismiss(self, artist, title):
        with self._lock:
            self.dismissed.add(track_key(artist, title))
        self.save()

    def weights(self, library_infos):
        """{исполнитель: (вес, имя для показа)}: история + 0.3 за каждый трек библиотеки."""
        w, names = {}, {}
        for info in library_infos:
            a = _norm(info.get("artist"))
            if a:
                w[a] = w.get(a, 0.0) + 0.3
                names.setdefault(a, info["artist"])
        with self._lock:
            for a, v in self.artists.items():
                w[a] = w.get(a, 0.0) + v
        return {a: (v, names.get(a, a)) for a, v in w.items() if v > 0 and a not in self.disliked}

    def ctx_scores(self, part, day):
        with self._lock:
            out = dict(self.ctx.get("p:" + part, {}))
            for a, v in self.ctx.get("d:" + day, {}).items():
                out[a] = out.get(a, 0.0) + 0.5 * v
        return out

    def save(self):
        with self._lock:
            data = {"artists": self.artists, "ctx": self.ctx, "trans": self.trans,
                    "last": self.last, "disliked": sorted(self.disliked),
                    "dismissed": sorted(self.dismissed), "w": self.w}
        _save(self._file, data)


# ──────────────────────────── подбор ────────────────────────────

class Recommender(QObject):
    """refresh(library_infos) → recommendations_ready(list[dict]) / failed(str)."""

    recommendations_ready = pyqtSignal(list)
    failed = pyqtSignal(str)

    SEEDS = 5            # любимых исполнителей за проход (+1 случайный «для разнообразия»)
    RELATED = 6          # похожих исполнителей на каждого
    PER_ARTIST = 3
    LIMIT = 30

    def __init__(self, taste):
        super().__init__()
        self.taste = taste
        self.extra_scorers = {}      # имя -> fn(candidate) -> 0..1 (например, аудио-сходство)
        self._cache_file = app_dir("cache") / "recs.json"
        self._ids_file = app_dir("cache") / "deezer_ids.json"
        self._info_file = app_dir("cache") / "deezer_artists.json"
        self._ids = _load(self._ids_file, {})
        self._ainfo = _load(self._info_file, {})
        self._genres = None
        self._busy = False

    # --- публичное ---

    def cached(self):
        d = _load(self._cache_file, {})
        fresh = time.time() - d.get("ts", 0) < CACHE_TTL and d.get("part") == context_keys()[0]
        return d.get("items", []) if fresh else []

    def refresh(self, library_infos, force=False):
        if self._busy:
            return
        if not force:
            items = self._filter(self.cached())
            if items:
                self.recommendations_ready.emit(items)
                return
        self._busy = True
        threading.Thread(target=self._run, args=(list(library_infos),), daemon=True).start()

    def feedback(self, item, y):
        """y: +1 понравилось, +0.5 дослушал превью, −1 не интересно, −1.5 исполнитель не нравится."""
        if item.get("features"):
            self.taste.learn(item["features"], y)

    # --- справочники Deezer ---

    def _filter(self, items):
        t = self.taste
        return [i for i in items if track_key(i["artist"], i["title"]) not in t.dismissed
                and _norm(i["artist"]) not in t.disliked]

    def _genre_names(self):
        if self._genres is None:
            data = _get("/genre").get("data") or []
            self._genres = {g["id"]: g["name"] for g in data if g.get("id")}
        return self._genres

    def _artist_id(self, name):
        key = _norm(name)
        if key not in self._ids:
            data = _get("/search/artist", q=name, limit=1).get("data") or []
            self._ids[key] = data[0]["id"] if data else None
        return self._ids[key]

    def _info(self, aid, name):
        """Жанры (по альбомам) и медианный год исполнителя; кэш на 30 дней."""
        k = str(aid)
        e = self._ainfo.get(k)
        if e and time.time() - e["ts"] < INFO_TTL:
            return e
        names = self._genre_names()
        genres, years = {}, []
        for a in _get(f"/artist/{aid}/albums", limit=12).get("data") or []:
            gn = names.get(a.get("genre_id"))
            if gn:
                genres[gn] = genres.get(gn, 0) + 1
            y = (a.get("release_date") or "")[:4]
            if y.isdigit():
                years.append(int(y))
        years.sort()
        e = {"name": name, "genres": genres, "ts": time.time(),
             "year": years[len(years) // 2] if years else None}
        self._ainfo[k] = e
        return e

    # --- основной проход ---

    def _run(self, infos):
        errors = []
        try:
            t = self.taste
            weights = t.weights(infos)
            if not weights:
                self.failed.emit("Пока нечего анализировать: послушайте несколько треков.")
                return
            part, day = context_keys()
            ctx = t.ctx_scores(part, day)
            own = {track_key(i.get("artist", ""), i.get("title", "")) for i in infos}
            own_artists = {_norm(i.get("artist", "")) for i in infos}
            top_w = max(v[0] for v in weights.values())

            # 1. профили пользователя: жанры, контекст, письменность, эпоха
            ranked = sorted(weights, key=lambda a: -weights[a][0])
            resolve = ranked[:12] + [a for a in sorted(ctx, key=lambda a: -ctx[a])
                                     if ctx[a] > 0 and a not in ranked[:12]][:4]
            prof = {}
            for a in resolve:
                try:
                    display = weights[a][1] if a in weights else a
                    aid = self._artist_id(display)
                    if aid:
                        prof[a] = self._info(aid, display)
                except Exception as e:
                    errors.append(e)
            G, C, S, ys = {}, {}, {}, []
            for a, inf in prof.items():
                w = weights[a][0] if a in weights else 0.0
                gv = _unit(inf["genres"])
                if w > 0:
                    for g, v in gv.items():
                        G[g] = G.get(g, 0.0) + w * v
                    s = script_of(weights[a][1])
                    S[s] = S.get(s, 0.0) + w
                    if inf["year"]:
                        ys.append((inf["year"], w))
                if ctx.get(a, 0) > 0:
                    for g, v in gv.items():
                        C[g] = C.get(g, 0.0) + ctx[a] * v
            G, C = _unit(G), _unit(C)
            C = C or G
            s_max = max(S.values()) if S else 1.0
            user_year = (sum(y * w for y, w in ys) / sum(w for _, w in ys)) if ys else None

            # 2. кого брать за основу: вес + бонус тем, кто обычно идёт после текущего исполнителя
            tr = t.trans.get(t.last, {})
            tr_sum = sum(tr.values()) or 1
            sw = {a: weights[a][0] * (1 + 2 * tr.get(a, 0) / tr_sum) for a in weights}
            pool, seeds = list(sw), []
            while pool and len(seeds) < self.SEEDS:
                pick = random.choices(pool, weights=[sw[a] for a in pool])[0]
                pool.remove(pick)
                seeds.append(pick)
            if pool:
                seeds.append(random.choice(pool))        # случайный — расширяет круг

            # 3. кандидаты и их оценка
            cands = {}

            def add_artist(aid, name, sim, seed_name, same):
                inf = self._info(aid, name)
                gv = _unit(inf["genres"])
                f_genre, f_ctx = _cos(G, gv), _cos(C, gv)
                top_genre = max(inf["genres"], key=inf["genres"].get) if inf["genres"] else ""
                f_era = 0.5
                if inf["year"] and user_year:
                    f_era = max(0.0, 1 - abs(inf["year"] - user_year) / 25)
                for pos, tr_ in enumerate(_get(f"/artist/{aid}/top",
                                               limit=self.PER_ARTIST + 3).get("data") or []):
                    k = track_key(tr_["artist"]["name"], tr_["title"])
                    if k in own or k in t.dismissed or not tr_.get("preview"):
                        continue
                    sc = script_of(tr_["artist"]["name"] + " " + tr_["title"])
                    cand = {
                        "title": tr_["title"], "artist": tr_["artist"]["name"],
                        "album": tr_.get("album", {}).get("title", ""),
                        "cover": tr_.get("album", {}).get("cover_medium", ""),
                        "preview": tr_["preview"], "link": tr_.get("link", ""),
                        "genre": top_genre, "seed": seed_name, "same": same,
                    }
                    f = {"artist": max(0.0, sim * (1 - pos * 0.08)), "genre": f_genre,
                         "context": f_ctx, "lang": S.get(sc, 0.0) / s_max, "era": f_era}
                    for n, fn in self.extra_scorers.items():
                        try:
                            f[n] = float(fn(cand))
                        except Exception:
                            pass
                    cand["features"] = f
                    cand["score"] = sum(t.w.get(n, 0.5) * v for n, v in f.items()) \
                        + random.random() * 0.03
                    if k not in cands or cands[k]["score"] < cand["score"]:
                        cands[k] = cand

            for a in seeds:
                try:
                    w, display = weights[a]
                    sid = self._artist_id(display)
                    if not sid:
                        continue
                    swn = min(1.0, w / top_w)
                    add_artist(sid, display, 0.8 * swn, display, True)
                    rel = _get(f"/artist/{sid}/related", limit=self.RELATED).get("data") or []
                    for i, ar in enumerate(rel):
                        if _norm(ar["name"]) not in t.disliked:
                            add_artist(ar["id"], ar["name"], swn * (1 - i / (len(rel) + 1)),
                                       display, False)
                except Exception as e:
                    errors.append(e)

            # жанровый заход: артисты из ваших топ-жанров этого времени суток, без «related»
            try:
                by_name = {v: k for k, v in self._genre_names().items()}
                for g, _ in sorted(C.items(), key=lambda x: -x[1])[:2]:
                    gid = by_name.get(g)
                    arts = _get(f"/genre/{gid}/artists").get("data") or [] if gid else []
                    for ar in random.sample(arts, min(5, len(arts))):
                        if _norm(ar["name"]) not in t.disliked:
                            try:
                                add_artist(ar["id"], ar["name"], 0.0, "", False)
                            except Exception as e:
                                errors.append(e)
            except Exception as e:
                errors.append(e)

            if not cands:
                self.failed.emit("Не удалось получить рекомендации: "
                                 + (str(errors[-1]) if errors else "ничего не нашлось"))
                return

            # 4. итоговая выдача: рейтинг + эксперимент
            allc = sorted(cands.values(), key=lambda c: -c["score"])
            n_explore = int(self.LIMIT * EXPLORE_SHARE)
            out, per = [], {}

            def take(c, explore):
                a = _norm(c["artist"])
                if per.get(a, 0) >= 2:
                    return False
                per[a] = per.get(a, 0) + 1
                c["explore"] = explore
                c["reason"] = ("Для разнообразия — попробуйте что-то новое" if explore
                               else self._reason(c, t.w, part))
                out.append(c)
                return True

            for c in allc:
                if len(out) >= self.LIMIT - n_explore:
                    break
                take(c, False)
            rest = [c for c in allc if c not in out]
            while rest and len(out) < self.LIMIT:
                wts = [(0.2 + c["features"]["genre"])
                       * (0.3 if _norm(c["artist"]) in own_artists else 1.0) for c in rest]
                c = random.choices(rest, weights=wts)[0]
                rest.remove(c)
                take(c, True)

            _save(self._info_file, self._ainfo)
            _save(self._ids_file, self._ids)
            _save(self._cache_file, {"ts": time.time(), "part": part, "items": out})
            self.recommendations_ready.emit(out)
        except Exception as e:
            self.failed.emit(f"Не удалось получить рекомендации: {e}")
        finally:
            self._busy = False

    @staticmethod
    def _reason(c, w, part):
        """Объясняем подбор самым весомым сигналом."""
        f = c["features"]
        best = max(f, key=lambda n: w.get(n, 0.5) * f[n])
        if best == "artist":
            return (f"Вы часто слушаете {c['seed']}" if c["same"] else f"Похоже на {c['seed']}")
        if best == "context":
            return f"Под ваш {PART_RU[part]}" + (f": {c['genre']}" if c["genre"] else "")
        if best == "genre":
            return f"Ваш жанр: {c['genre']}" if c["genre"] else "Близко по жанру"
        if best in ("lang", "era"):
            return "Тот же язык и эпоха, что у вашей музыки"
        return "Похоже по звучанию"


