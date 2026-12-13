"""Тесты подсчёта минут: python -m unittest discover tests"""

import json
import shutil
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from yandex_music import Client

from minuttreker import account, config
from minuttreker.storage import Storage, _norm, fmt_duration
from minuttreker.tracker import NowPlaying, PlaybackRecorder, for_display

T0 = datetime(2026, 10, 20, 12, 0).timestamp()  # вторник, 12:00
A = NowPlaying("playing", "Song A", "Artist 1", "Album")
B = NowPlaying("playing", "Song B", "Artist 1, Artist 2", "Album")


class TempStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(Path(self.tmp.name) / "t.db")
        self.storage.account_uid = "u1"

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def record_session(self):
        rec = PlaybackRecorder(self.storage)
        for t in range(0, 61):  # A играет 60 с
            rec.observe(A, T0 + t)
        for t in range(61, 71):  # пауза
            rec.observe(NowPlaying("paused", "Song A", "Artist 1", "Album"), T0 + t)
        for t in range(71, 101):  # A снова играет 29 с
            rec.observe(A, T0 + t)
        for t in range(101, 201):  # сразу B, 100 с
            rec.observe(B, T0 + t)
        for t in range(300, 310):  # компьютер спал 100 с, B продолжает 9 с
            rec.observe(B, T0 + t)
        rec.observe(NowPlaying("closed"), T0 + 310)


class RecorderTest(TempStorage):
    def test_segments_and_plays(self):
        self.record_session()
        st = self.storage.period_stats("day", date(2026, 10, 20), today=date(2026, 10, 24))
        self.assertAlmostEqual(st.pc_s, 60 + 29 + 100 + 9)
        self.assertEqual(st.plays, 2)  # пауза и сон не создают новое проигрывание
        self.assertAlmostEqual(st.buckets[12].pc_s, 198)
        self.assertEqual(st.top_tracks[0].name, "Song B")
        self.assertEqual({t.name: (t.plays, t.estimated_plays) for t in st.top_tracks},
                         {"Song A": (1, False), "Song B": (1, False)})
        self.assertEqual({a.name for a in st.top_artists}, {"Artist 1", "Artist 2"})


class AccountMergeTest(TempStorage):
    def test_account_history_independent_of_local_playback(self):
        self.record_session()
        self.storage.add_account_plays([
            {"account_uid": "u1", "day": "2026-10-20", "track_id": "1", "context": "album:1",
             "title": "Song A (Remix)", "artist": "Artist 1", "duration_s": 200},  # уже посчитан на ПК
            {"account_uid": "u1", "day": "2026-10-20", "track_id": "3", "context": "wave", "title": "Song C",
             "artist": "Artist 3", "duration_s": 180},
            {"account_uid": "u1", "day": "2026-10-21", "track_id": "4", "context": "wave", "title": "Song D",
             "artist": "Artist 3", "duration_s": 200},
            # Чужой аккаунт (вход по ошибке не в тот аккаунт) в статистику не попадает.
            {"account_uid": "u2", "day": "2026-10-21", "track_id": "5", "context": "wave", "title": "Song E",
             "artist": "Artist 9", "duration_s": 999},
        ])
        # Повторная синхронизация не дублирует треки.
        self.assertEqual(self.storage.add_account_plays([
            {"account_uid": "u1", "day": "2026-10-21", "track_id": "4", "context": "wave", "title": "Song D",
             "artist": "Artist 3", "duration_s": 200}]), 0)

        day = self.storage.period_stats("day", date(2026, 10, 20), today=date(2026, 10, 24))
        self.assertAlmostEqual(day.pc_s, 198)
        self.assertAlmostEqual(day.account_s, 200 + 180)
        self.assertEqual(day.plays, 2)  # треки из истории аккаунта в число не входят
        top = {t.name: t for t in day.top_tracks}
        self.assertNotIn("Song A (Remix)", top)  # в топе использован точный замер
        self.assertEqual((top["Song A"].plays, top["Song A"].estimated_plays), (1, False))
        self.assertEqual((top["Song C"].plays, top["Song C"].estimated_plays), (1, True))

        week = self.storage.period_stats("week", date(2026, 10, 22), today=date(2026, 10, 24))
        self.assertEqual(len(week.buckets), 7)
        self.assertAlmostEqual(week.total_s, 198)  # «Всего» — только точные минуты
        self.assertAlmostEqual(week.account_s, 200 + 180 + 200)  # история — отдельно
        self.assertAlmostEqual(week.buckets[1].account_s, 200 + 180)  # вт
        self.assertAlmostEqual(week.buckets[2].account_s, 200)  # ср
        self.assertEqual(week.days_elapsed, 6)  # пн 19 – сб 24

        month = self.storage.period_stats("month", date(2026, 10, 1), today=date(2026, 10, 24))
        self.assertEqual(len(month.buckets), 31)
        self.assertEqual(month.title, "Октябрь 2026")

        self.storage.account_uid = "u2"  # вошли в другой аккаунт — видна только его история
        self.assertAlmostEqual(self.storage.period_stats("day", date(2026, 10, 21)).account_s, 999)


class BrowserTest(TempStorage):
    def test_browser_counted_only_when_in_account_history(self):
        browser = PlaybackRecorder(self.storage, kind="browser")
        song = NowPlaying("playing", "Song W", "Artist W", "", source="browser")
        film = NowPlaying("playing", "Секретный фильм", "Кинотеатр", "", source="browser")
        for t in range(0, 121):
            browser.observe(song, T0 + t)
        for t in range(121, 422):
            browser.observe(film, T0 + t)
        browser.observe(NowPlaying("closed", source="browser"), T0 + 422)
        self.storage.add_account_plays([
            {"account_uid": "u1", "day": "2026-10-20", "track_id": "1", "context": "wave",
             "title": "Song W (Remix)", "artist": "Artist W", "duration_s": 200, "cover": "avatars.yandex.net/w/%%"},
            {"account_uid": "u1", "day": "2026-10-20", "track_id": "2", "context": "wave",
             "title": "Song C", "artist": "Artist C", "duration_s": 180},
        ])

        day = self.storage.period_stats("day", date(2026, 10, 20), today=date(2026, 10, 24))
        self.assertAlmostEqual(day.pc_s, 120)  # песня из браузера — точно; фильм не засчитан
        self.assertAlmostEqual(day.account_s, 200 + 180)  # история включает и точно замеренную «Song W»
        self.assertAlmostEqual(day.buckets[12].pc_s, 120)
        tops = {t.name: (round(t.seconds), t.cover) for t in day.top_tracks}
        self.assertEqual(tops["Song W (Remix)"], (120, "avatars.yandex.net/w/%%"))  # название и обложка — из истории

        dump = "\n".join(self.storage._db.iterdump())
        self.assertNotIn("Секретный фильм", dump)  # названия из браузера в базу не попадают
        self.assertEqual(self.storage.purge_browser_segments(T0 + 10_000), 1)  # фильм удалён, песня осталась
        self.assertAlmostEqual(self.storage.period_stats("day", date(2026, 10, 20)).pc_s, 120)

    def test_for_display(self):
        app_paused = NowPlaying("paused", "A", "B")
        web = {"Chrome": NowPlaying("playing", "W", "X", source="browser")}
        self.assertEqual(for_display(app_paused, web).source, "browser")
        self.assertEqual(for_display(NowPlaying("playing", "A", "B"), web).source, "app")
        self.assertEqual(for_display(app_paused, {}), app_paused)


class CoversTest(TempStorage):
    def test_track_and_artist_covers(self):
        row = {"account_uid": "u1", "day": "2026-10-20", "track_id": "1", "context": "wave",
               "title": "Song A", "artist": "Artist 1, Artist 2", "duration_s": 200}
        self.storage.add_account_plays([row])  # старая версия: без обложки
        self.assertEqual(self.storage.add_account_plays([{**row, "cover": "avatars.yandex.net/a/%%"}]), 0)
        self.storage.add_artist_covers([("Artist 1", "avatars.yandex.net/album/%%", False),
                                        ("Artist 1", "avatars.yandex.net/photo/%%", True),
                                        ("Artist 1", "avatars.yandex.net/album2/%%", False)])
        st = self.storage.period_stats("day", date(2026, 10, 20), today=date(2026, 10, 24))
        self.assertEqual(st.top_tracks[0].cover, "avatars.yandex.net/a/%%")  # обложка дописалась
        covers = {a.name: a.cover for a in st.top_artists}
        self.assertEqual(covers, {"Artist 1": "avatars.yandex.net/photo/%%", "Artist 2": ""})  # фото важнее


class DurabilityTest(TempStorage):
    def test_data_survives_lost_wal(self):
        # 26.10.2026 пропал файл журнала minuttreker.db-wal, а с ним — всё, что не попало в основной файл.
        seg, _ = self.storage.begin_segment(T0, "Song A", "Artist 1", "")
        self.storage.extend_segment(seg, T0 + 120)
        self.storage.checkpoint()
        copy = Path(self.tmp.name) / "only-main-file.db"
        shutil.copy(Path(self.tmp.name) / "t.db", copy)  # только основной файл, без -wal
        conn = sqlite3.connect(copy)
        try:
            rows = conn.execute("SELECT count(*) FROM pc_segments").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(rows, 1)

    def test_daily_backup_keeps_last_copies(self):
        folder = Path(self.tmp.name) / "backups"
        folder.mkdir()
        for day in ("2026-10-01", "2026-10-02", "2026-10-03"):
            (folder / f"minuttreker-{day}.db").write_bytes(b"old")
        made = self.storage.backup(folder, keep=2)
        self.assertIsNotNone(made)
        self.assertIsNone(self.storage.backup(folder, keep=2))  # второй раз за день — не копирует
        self.assertEqual(sorted(p.name for p in folder.glob("*.db")),
                         ["minuttreker-2026-10-03.db", made.name])


class MigrationTest(unittest.TestCase):
    def test_old_account_table_is_recreated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            db = sqlite3.connect(path)
            db.executescript(
                "CREATE TABLE account_plays (day TEXT, track_id TEXT, context TEXT, title TEXT, artist TEXT,"
                " duration_s REAL, first_seen REAL, PRIMARY KEY (day, track_id, context));"
                "INSERT INTO account_plays VALUES ('2026-10-20', '1', 'wave', 'X', 'Y', 100, 0);"
                "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"
                "INSERT INTO meta VALUES ('last_sync', '123');")
            db.close()
            st = Storage(path)
            self.assertEqual(st.get_meta("last_sync"), "")  # следующая синхронизация скачает историю заново
            self.assertEqual(st.add_account_plays([{"account_uid": "u1", "day": "2026-10-20", "track_id": "1",
                                                     "context": "wave", "title": "X", "artist": "Y",
                                                     "duration_s": 100}]), 1)
            st.close()


class HelpersTest(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(_norm("Song (feat. X)"), _norm("song"))
        self.assertEqual(_norm("Кино [Live]"), _norm("кино"))

    def test_fmt(self):
        self.assertEqual(fmt_duration(0), "0 мин")
        self.assertEqual(fmt_duration(20), "< 1 мин")
        self.assertEqual(fmt_duration(3900), "1 ч 05 мин")
        self.assertEqual(fmt_duration(600, approx=True), "≈ 10 мин")


def _track(tid, title, ms, version=None):
    return {"id": tid, "title": title, "version": version, "durationMs": ms, "coverUri": f"avatars.yandex.net/{tid}/%%",
            "artists": [{"id": 7, "name": "Artist X",
                         "cover": {"type": "from-artist-photos", "uri": "avatars.yandex.net/x/%%"}}], "albums": []}


RAW_HISTORY = {
    "historyTabs": [
        {"date": "2026-10-23", "items": [
            {"context": {"type": "album", "data": {"itemId": {"id": "55"}}},
             "tracks": [
                 {"type": "track", "data": {"itemId": {"trackId": "1", "albumId": "55"},
                                            "fullModel": _track("1", "One", 200_000, "Live")}},
                 {"type": "track", "data": {"itemId": {"trackId": "2", "albumId": "55"}}},  # без fullModel
                 {"type": "track", "data": {"itemId": {"trackId": "1", "albumId": "55"},  # повтор
                                            "fullModel": _track("1", "One", 200_000, "Live")}},
             ]},
        ]},
        {"date": "2026-10-22", "items": [
            {"context": {"type": "wave", "data": {"itemId": {"seeds": ["user:onyourwave"]}}},
             "tracks": [{"type": "track", "data": {"itemId": {"trackId": "1", "albumId": "55"},
                                                   "fullModel": _track("1", "One", 200_000, "Live")}}]},
        ]},
    ]
}


class FakeClient(Client):
    def __init__(self, *args, **kwargs):
        super().__init__(report_unknown_fields=False)

    def init(self):
        return self

    @property
    def request(self):
        return mock.Mock(get=lambda url, params, **kw: RAW_HISTORY)

    def tracks(self, ids, *args, **kwargs):
        assert ids == ["2:55"], ids
        from yandex_music import Track
        return [Track.de_json(_track("2", "Two", 150_000), self)]


class SyncTest(TempStorage):
    def test_sync_parses_history(self):
        tmp = Path(self.tmp.name)
        (tmp / "settings.json").write_text(json.dumps({"yandex_uid": "u7"}), encoding="utf-8")
        self.storage.account_uid = ""
        with mock.patch.object(account, "Client", FakeClient), \
             mock.patch.object(account, "_access_token", return_value="token"), \
             mock.patch.object(config, "DATA_DIR", tmp), \
             mock.patch.object(config, "SETTINGS_PATH", tmp / "settings.json"):
            result = account.sync_history(self.storage)
            self.assertEqual((result.added, result.days), (4, 2))
            self.assertEqual(account.sync_history(self.storage).added, 0)
        self.assertEqual(self.storage.account_uid, "u7")  # статистика переключилась на этот аккаунт
        st = self.storage.period_stats("day", date(2026, 10, 23), today=date(2026, 10, 24))
        self.assertAlmostEqual(st.account_s, 200 + 150 + 200)  # повтор трека посчитан
        self.assertEqual([(t.name, t.cover) for t in st.top_tracks],
                         [("One (Live)", "avatars.yandex.net/1/%%"), ("Two", "avatars.yandex.net/2/%%")])
        self.assertEqual([(t.plays, t.estimated_plays) for t in st.top_tracks], [(2, True), (1, True)])
        self.assertEqual(st.top_artists[0].cover, "avatars.yandex.net/x/%%")


if __name__ == "__main__":
    unittest.main()
