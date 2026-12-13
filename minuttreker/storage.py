"""SQLite-хранилище и подсчёт статистики.

Источники данных:
- pc_segments — точные отрезки воспроизведения в приложении Яндекс Музыки на этом ПК;
- browser_segments — точные отрезки из остальных медиа-сессий (браузер). Windows не
  говорит, какой сайт играет, поэтому отрезок засчитывается, только если трек есть
  в истории аккаунта за тот же день. Названий здесь не храним — только хэш (title_key),
  чтобы в базе не оседали названия фильмов и видео;
- account_plays — история аккаунта Яндекса: какие треки звучали в какой день
  на любых устройствах. Времени и длительности прослушивания Яндекс не отдаёт,
  поэтому для них берём длину трека (это оценка).

Если трек из истории аккаунта в тот же день звучал на ПК, его минуты берутся
из точного замера, а не из оценки, — так один трек не считается дважды.

«Всего» — только точные замеры. Историю аккаунта показываем отдельно: Яндекс пишет туда
и то, что играло на чужих устройствах с этим аккаунтом, поэтому она бывает сильно завышена.
"""

import hashlib
import re
import sqlite3
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS pc_segments (
    id       INTEGER PRIMARY KEY,
    play_id  INTEGER NOT NULL DEFAULT 0,  -- id первого отрезка этого проигрывания трека
    start_ts REAL NOT NULL,
    end_ts   REAL NOT NULL,
    title    TEXT NOT NULL,
    artist   TEXT NOT NULL DEFAULT '',
    album    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS pc_segments_start ON pc_segments(start_ts);

CREATE TABLE IF NOT EXISTS account_plays (
    account_uid TEXT NOT NULL,  -- uid аккаунта Яндекса: истории разных аккаунтов не смешиваются
    day         TEXT NOT NULL,  -- YYYY-MM-DD, как его отдаёт Яндекс
    track_id    TEXT NOT NULL,
    context     TEXT NOT NULL,  -- откуда играл трек: альбом, плейлист, волна
    seq         INTEGER NOT NULL DEFAULT 0,  -- номер повтора трека в этот день из этого источника
    title       TEXT NOT NULL,
    artist      TEXT NOT NULL DEFAULT '',
    duration_s  REAL NOT NULL DEFAULT 0,
    first_seen  REAL NOT NULL,
    cover       TEXT NOT NULL DEFAULT '',  -- обложка альбома: avatars.yandex.net/...%%
    PRIMARY KEY (account_uid, day, track_id, context, seq)
);

CREATE TABLE IF NOT EXISTS browser_segments (
    id        INTEGER PRIMARY KEY,
    play_id   INTEGER NOT NULL DEFAULT 0,
    start_ts  REAL NOT NULL,
    end_ts    REAL NOT NULL,
    title_key TEXT NOT NULL  -- хэш нормализованного названия; само название не храним
);
CREATE INDEX IF NOT EXISTS browser_segments_start ON browser_segments(start_ts);

CREATE TABLE IF NOT EXISTS artists (
    name     TEXT PRIMARY KEY,
    cover    TEXT NOT NULL DEFAULT '',  -- фото исполнителя или, если его нет, обложка альбома
    is_photo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

# Проигрывание короче этого не считается «прослушанным треком» (но минуты идут в зачёт).
MIN_PLAY_S = 30

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]
MONTHS_NOM = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль",
              "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]


@dataclass
class Bucket:
    label: str
    tooltip: str
    pc_s: float = 0.0
    account_s: float = 0.0
    day: date | None = None  # для перехода к дню по клику на столбик
    current: bool = False


@dataclass
class TopItem:
    name: str
    sub: str
    seconds: float
    cover: str = ""  # avatars.yandex.net/...%% — %% заменяется на размер картинки
    plays: int = 0
    estimated_plays: bool = False


@dataclass
class _TrackTotal:
    seconds: float = 0.0
    plays: int = 0
    estimated_plays: bool = False


@dataclass
class PeriodStats:
    kind: str
    start: date
    end: date  # не включительно
    title: str
    buckets: list[Bucket]
    pc_s: float = 0.0
    account_s: float = 0.0
    plays: int = 0
    days_elapsed: int = 1
    prev_total_s: float = 0.0
    top_tracks: list[TopItem] = field(default_factory=list)
    top_artists: list[TopItem] = field(default_factory=list)

    @property
    def total_s(self) -> float:
        """«Всего» — только точные минуты; история аккаунта (account_s) показывается отдельно."""
        return self.pc_s


@dataclass
class _Day:
    pc_s: float = 0.0
    account_s: float = 0.0
    plays: int = 0
    hours: list[float] = field(default_factory=lambda: [0.0] * 24)


def _norm(title: str) -> str:
    """Ключ для сопоставления треков из разных источников: без регистра, скобок и знаков."""
    t = re.sub(r"[\(\[].*?[\)\]]", "", title.lower())
    return re.sub(r"[\W_]+", "", t) or title.lower().strip()


def title_key(title: str) -> str:
    """Хэш нормализованного названия: по нему браузерный отрезок ищется в истории аккаунта."""
    return hashlib.sha256(_norm(title).encode()).hexdigest()[:20]


def _hour_chunks(s: float, e: float):
    """Режет отрезок по границам часов: так он верно ляжет и в часы, и в дни."""
    while s < e:
        dt = datetime.fromtimestamp(s)
        hour_end = (dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()
        chunk = min(e, hour_end) - s
        yield dt, chunk
        s += chunk


def _ts(d: date) -> float:
    return datetime(d.year, d.month, d.day).timestamp()


def period_bounds(kind: str, anchor: date) -> tuple[date, date]:
    if kind == "day":
        return anchor, anchor + timedelta(days=1)
    if kind == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=7)
    start = anchor.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt


def shift_anchor(kind: str, anchor: date, step: int) -> date:
    if kind == "day":
        return anchor + timedelta(days=step)
    if kind == "week":
        return anchor + timedelta(days=7 * step)
    month = anchor.month - 1 + step
    return date(anchor.year + month // 12, month % 12 + 1, 1)


def period_title(kind: str, start: date, end: date, today: date) -> str:
    if kind == "day":
        prefix = {0: "Сегодня", 1: "Вчера"}.get((today - start).days, WEEKDAYS[start.weekday()])
        return f"{prefix}, {start.day} {MONTHS_GEN[start.month - 1]}"
    if kind == "week":
        last = end - timedelta(days=1)
        if start.month == last.month:
            return f"{start.day} – {last.day} {MONTHS_GEN[last.month - 1]}"
        return f"{start.day} {MONTHS_GEN[start.month - 1]} – {last.day} {MONTHS_GEN[last.month - 1]}"
    return f"{MONTHS_NOM[start.month - 1]} {start.year}"


class Storage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        columns = [row[1] for row in self._db.execute("PRAGMA table_info(account_plays)")]
        if "account_uid" not in columns:
            # Первая версия не различала аккаунты и сливала их истории. Яндекс отдаёт историю
            # за последние дни заново, поэтому старую таблицу проще пересоздать.
            with self._db:
                self._db.execute("DROP TABLE account_plays")
                self._db.execute("DELETE FROM meta WHERE key = 'last_sync'")
            self._db.executescript(SCHEMA)
        elif "cover" not in columns:
            # Обложки появились позже — следующая синхронизация их дозапишет.
            self._db.execute("ALTER TABLE account_plays ADD COLUMN cover TEXT NOT NULL DEFAULT ''")
        self.account_uid = ""  # чью историю аккаунта показывать в статистике
        self._covers: tuple[str, dict[str, str]] | None = None  # (аккаунт, обложки по названию)
        self.checkpoint()

    def checkpoint(self) -> None:
        """Переносит журнал WAL в основной файл базы.

        Приложение держит базу открытой сутками, и без этого всё новое живёт только в файле
        minuttreker.db-wal: если он пропадёт, пропадут и данные (так 26.10.2026 исчезли замеры ПК).
        """
        with self._lock:
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def backup(self, folder: Path, keep: int = 7) -> Path | None:
        """Раз в день копирует базу в folder/minuttreker-ГГГГ-ММ-ДД.db и хранит последние keep копий."""
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"minuttreker-{date.today().isoformat()}.db"
        if target.exists():
            return None
        tmp = target.with_suffix(".tmp")
        dst = sqlite3.connect(tmp)
        try:
            with self._lock:
                self._db.backup(dst)
        finally:
            dst.close()
        tmp.replace(target)
        for old in sorted(folder.glob("minuttreker-*.db"))[:-keep]:
            old.unlink()
        return target

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- запись -----------------------------------------------------------

    def begin_segment(self, start_ts: float, title: str, artist: str, album: str,
                      play_id: int | None = None, kind: str = "app") -> tuple[int, int]:
        """Начинает отрезок воспроизведения. Без play_id — это новое проигрывание трека.

        kind="browser" пишет в browser_segments только хэш названия.
        """
        table = "browser_segments" if kind == "browser" else "pc_segments"
        with self._lock, self._db:
            if kind == "browser":
                cur = self._db.execute(
                    "INSERT INTO browser_segments (play_id, start_ts, end_ts, title_key) VALUES (?, ?, ?, ?)",
                    (play_id or 0, start_ts, start_ts, title_key(title)),
                )
            else:
                cur = self._db.execute(
                    "INSERT INTO pc_segments (play_id, start_ts, end_ts, title, artist, album)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (play_id or 0, start_ts, start_ts, title, artist, album),
                )
            seg_id = cur.lastrowid
            if not play_id:
                play_id = seg_id
                self._db.execute(f"UPDATE {table} SET play_id = ? WHERE id = ?", (seg_id, seg_id))
        return seg_id, play_id

    def extend_segment(self, seg_id: int, end_ts: float, kind: str = "app") -> None:
        table = "browser_segments" if kind == "browser" else "pc_segments"
        with self._lock, self._db:
            self._db.execute(f"UPDATE {table} SET end_ts = ? WHERE id = ?", (end_ts, seg_id))

    def add_account_plays(self, rows: list[dict]) -> int:
        """Сохраняет треки из истории аккаунта; возвращает, сколько из них новые."""
        now = time.time()
        with self._lock, self._db:
            before = self._db.execute("SELECT COUNT(*) FROM account_plays").fetchone()[0]
            self._db.executemany(
                "INSERT INTO account_plays"
                " (account_uid, day, track_id, context, seq, title, artist, duration_s, first_seen, cover)"
                " VALUES (:account_uid, :day, :track_id, :context, :seq, :title, :artist, :duration_s,"
                " :first_seen, :cover)"
                " ON CONFLICT DO UPDATE SET cover = excluded.cover WHERE cover = '' AND excluded.cover != ''",
                [{"seq": 0, "cover": "", **row, "first_seen": now} for row in rows],
            )
            self._covers = None
            return self._db.execute("SELECT COUNT(*) FROM account_plays").fetchone()[0] - before

    def add_artist_covers(self, covers: list[tuple[str, str, bool]]) -> None:
        """(имя, обложка, это фото) — фото исполнителя важнее обложки альбома."""
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO artists (name, cover, is_photo) VALUES (?, ?, ?)"
                " ON CONFLICT (name) DO UPDATE SET cover = excluded.cover, is_photo = excluded.is_photo"
                " WHERE excluded.is_photo > is_photo OR cover = ''",
                [(name, cover, int(is_photo)) for name, cover, is_photo in covers if name and cover],
            )

    def purge_browser_segments(self, older_than: float) -> int:
        """Удаляет старые браузерные отрезки, которых так и не оказалось в истории аккаунта."""
        with self._lock, self._db:
            known = {(day, title_key(title)) for day, title in
                     self._db.execute("SELECT DISTINCT day, title FROM account_plays")}
            old = self._db.execute("SELECT id, start_ts, title_key FROM browser_segments WHERE start_ts < ?",
                                   (older_than,)).fetchall()
            drop = [(seg_id,) for seg_id, start, key in old
                    if (datetime.fromtimestamp(start).date().isoformat(), key) not in known]
            self._db.executemany("DELETE FROM browser_segments WHERE id = ?", drop)
        return len(drop)

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # --- статистика -------------------------------------------------------

    def export_segments(self):
        """Подтверждённые замеры для обмена; история аккаунта не экспортируется."""
        from datetime import datetime
        with self._lock:
            app = self._db.execute('SELECT id,play_id,start_ts,end_ts,title,artist FROM pc_segments ORDER BY id').fetchall()
            web = self._db.execute('SELECT id,play_id,start_ts,end_ts,title_key FROM browser_segments ORDER BY id').fetchall()
            history = self._db.execute('SELECT day,title,artist FROM account_plays WHERE account_uid=?', (self.account_uid,)).fetchall()
        known = {(d, title_key(t)): (t, a) for d, t, a in history}
        out = []
        for kind, rows in (("pc", app), ("browser", web)):
            for row in rows:
                ident, play, start, end = row[:4]
                for dt, seconds in _hour_chunks(start, end):
                    title, artist = row[4:6] if kind == 'pc' else known.get((dt.date().isoformat(), row[4]), ('', ''))
                    if kind == 'browser' and not title:
                        continue
                    s = dt.timestamp()
                    out.append(dict(event_id=f'{kind}:{ident}:{int(s // 3600)}', start=s, end=s+seconds,
                                    title=title, artist=artist, source=f'{kind}:{play}'))
        return out

    def _collect(self, start: date, end: date,
                 tracks: dict[tuple[str, str], _TrackTotal] | None = None) -> dict[date, _Day]:
        """Считает минуты по дням периода [start, end); по пути копит топ треков в tracks."""
        t0, t1 = _ts(start), _ts(end)
        with self._lock:
            segs = self._db.execute(
                "SELECT play_id, start_ts, end_ts, title, artist FROM pc_segments"
                " WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
                (t0, t1),
            ).fetchall()
            web = self._db.execute(
                "SELECT play_id, start_ts, end_ts, title_key FROM browser_segments"
                " WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
                (t0, t1),
            ).fetchall()
            acc = self._db.execute(
                "SELECT day, title, artist, duration_s FROM account_plays"
                " WHERE account_uid = ? AND day >= ? AND day < ? ORDER BY rowid",  # как в Android: равные — по порядку записи
                (self.account_uid, start.isoformat(), end.isoformat()),
            ).fetchall()

        days: dict[date, _Day] = defaultdict(_Day)
        pc_titles: dict[date, set[str]] = defaultdict(set)
        play_secs: dict[tuple[date, str, int], float] = defaultdict(float)
        track_play_secs: dict[tuple[str, int, str, str], float] = defaultdict(float)
        acc_rows = [(date.fromisoformat(day_str), title, artist, dur) for day_str, title, artist, dur in acc]
        known: dict[tuple[date, str], tuple[str, str]] = {}  # (день, хэш названия) → трек из истории
        for d, title, artist, _ in acc_rows:
            known.setdefault((d, title_key(title)), (title, artist))

        def exact(dt: datetime, chunk: float, play: tuple[str, int], title: str, artist: str) -> None:
            day = days[dt.date()]
            day.pc_s += chunk
            day.hours[dt.hour] += chunk
            if not title:
                return  # «играла музыка» без названия трека (учёт по звуку на телефоне): только время
            play_secs[(dt.date(), *play)] += chunk
            pc_titles[dt.date()].add(_norm(title))
            if tracks is not None:
                tracks.setdefault((title, artist), _TrackTotal()).seconds += chunk
                track_play_secs[(*play, title, artist)] += chunk

        for play_id, s, e, title, artist in segs:
            for dt, chunk in _hour_chunks(max(s, t0), min(e, t1)):
                exact(dt, chunk, ("app", play_id), title, artist)

        for play_id, s, e, key in web:
            for dt, chunk in _hour_chunks(max(s, t0), min(e, t1)):
                track = known.get((dt.date(), key))
                if track:  # трек есть в истории Яндекса — значит, играла Яндекс Музыка, а не видео
                    exact(dt, chunk, ("browser", play_id), *track)

        for (d, *_), secs in play_secs.items():
            if secs >= MIN_PLAY_S:
                days[d].plays += 1

        if tracks is not None:
            for (_, _, title, artist), secs in track_play_secs.items():
                if secs >= MIN_PLAY_S:
                    tracks[(title, artist)].plays += 1

        # История аккаунта — отдельная оценка: во «Всего» и в число треков не входит,
        # потому что Яндекс пишет туда и прослушивания с чужих устройств на этом аккаунте.
        for d, title, artist, duration_s in acc_rows:
            days[d].account_s += duration_s
            # В топе для совпадений оставляем точный замер, чтобы не складывать два источника.
            if tracks is not None and _norm(title) not in pc_titles[d]:
                total = tracks.setdefault((title, artist), _TrackTotal())
                total.seconds += duration_s
                total.plays += 1
                total.estimated_plays = True

        return days

    def period_stats(self, kind: str, anchor: date, today: date | None = None) -> PeriodStats:
        today = today or date.today()
        start, end = period_bounds(kind, anchor)
        tracks: dict[tuple[str, str], _TrackTotal] = {}
        days = self._collect(start, end, tracks)

        st = PeriodStats(kind=kind, start=start, end=end, title=period_title(kind, start, end, today), buckets=[])
        for d in days.values():
            st.pc_s += d.pc_s
            st.account_s += d.account_s
            st.plays += d.plays

        if kind == "day":
            hours = days[start].hours if start in days else [0.0] * 24
            now_hour = datetime.now().hour if start == today else -1
            st.buckets = [
                Bucket(label=str(h), tooltip=f"{h:02d}:00 – {h + 1:02d}:00", pc_s=hours[h], current=h == now_hour)
                for h in range(24)
            ]
        else:
            d = start
            while d < end:
                day = days.get(d, _Day())
                label = WEEKDAYS_SHORT[d.weekday()] if kind == "week" else str(d.day)
                tip = f"{WEEKDAYS_SHORT[d.weekday()]}, {d.day} {MONTHS_GEN[d.month - 1]}"
                st.buckets.append(Bucket(label=label, tooltip=tip, pc_s=day.pc_s, account_s=day.account_s,
                                         day=d, current=d == today))
                d += timedelta(days=1)

        st.days_elapsed = max(1, (min(end, today + timedelta(days=1)) - start).days)

        prev_start, prev_end = period_bounds(kind, shift_anchor(kind, anchor, -1))
        st.prev_total_s = sum(d.pc_s for d in self._collect(prev_start, prev_end).values())

        covers, artist_covers = self._cover_maps()
        ranked = sorted(tracks.items(), key=lambda kv: kv[1].seconds, reverse=True)
        st.top_tracks = [TopItem(title, artist, total.seconds, covers.get(_norm(title), ""),
                                 total.plays, total.estimated_plays)
                         for (title, artist), total in ranked[:7]]
        artists: dict[str, float] = defaultdict(float)
        for (_, artist), total in tracks.items():
            for name in filter(None, (a.strip() for a in artist.split(","))):
                artists[name] += total.seconds
        st.top_artists = [
            TopItem(name, "", secs, artist_covers.get(name.lower(), ""))
            for name, secs in sorted(artists.items(), key=lambda kv: kv[1], reverse=True)[:7]
        ]
        return st

    def _cover_maps(self) -> tuple[dict[str, str], dict[str, str]]:
        """Обложки треков по нормализованному названию (из истории аккаунта) и фото исполнителей."""
        with self._lock:
            if self._covers is None or self._covers[0] != self.account_uid:
                rows = self._db.execute("SELECT title, cover FROM account_plays WHERE account_uid = ? AND cover != ''",
                                        (self.account_uid,)).fetchall()
                self._covers = (self.account_uid, {_norm(title): cover for title, cover in rows})
            artists = {name.lower(): cover for name, cover in self._db.execute("SELECT name, cover FROM artists")}
            return self._covers[1], artists

    def day_total(self, day: date) -> float:
        """Точные минуты за день (история аккаунта сюда не входит)."""
        d = self._collect(day, day + timedelta(days=1)).get(day)
        return d.pc_s if d else 0.0


def fmt_duration(seconds: float, approx: bool = False) -> str:
    minutes = int(round(seconds / 60))
    if seconds > 0 and minutes == 0:
        return "< 1 мин"
    h, m = divmod(minutes, 60)
    text = f"{h} ч {m:02d} мин" if h else f"{m} мин"
    return ("≈ " + text) if approx and seconds > 0 else text


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many
