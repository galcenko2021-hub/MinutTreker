"""Тесты API для веб-интерфейса и входа по QR: python -m unittest discover tests"""

import http.client
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from minuttreker import account, config
from minuttreker.backend import Backend, cover_url, stats_payload
from minuttreker.storage import Storage
from minuttreker.web import WebServer


class TempEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(config, "DATA_DIR", root),
            mock.patch.object(config, "SETTINGS_PATH", root / "settings.json"),
        ]
        for p in self.patches:
            p.start()
        self.storage = Storage(root / "t.db")
        self.storage.account_uid = "u1"
        t = datetime(2026, 10, 20, 12, 0).timestamp()
        seg, _ = self.storage.begin_segment(t, "Song A", "Artist 1", "")
        self.storage.extend_segment(seg, t + 600)
        self.storage.add_account_plays([
            {"account_uid": "u1", "day": "2026-10-21", "track_id": "9", "context": "wave", "title": "Song B",
             "artist": "Artist 2", "duration_s": 300},
        ])

    def tearDown(self):
        self.storage.close()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class StatsPayloadTest(TempEnv):
    def test_day_week_month(self):
        today = date(2026, 10, 24)
        day = stats_payload(self.storage, "day", date(2026, 10, 20), today)
        self.assertEqual(len(day["buckets"]), 24)
        self.assertAlmostEqual(day["buckets"][12]["pc"], 10)
        self.assertEqual(day["nav_label"], "Вторник, 20 октября")
        self.assertEqual((day["prev"], day["next"]), ("2026-10-19", "2026-10-21"))
        self.assertTrue(day["show_today"])
        self.assertEqual(day["tracks"][0], {"name": "Song A", "artist": "Artist 1", "min": 10.0,
                                           "plays": 1, "estimated_plays": False, "cover": ""})
        self.assertEqual(cover_url("avatars.yandex.net/get-music-content/1/a/%%"),
                         "https://avatars.yandex.net/get-music-content/1/a/200x200")

        week = stats_payload(self.storage, "week", None, today)
        self.assertEqual(len(week["buckets"]), 7)
        self.assertIsNone(week["next"])  # будущее не листаем
        self.assertFalse(week["show_today"])
        self.assertAlmostEqual(week["pc"] + week["other"], 15)
        self.assertEqual(week["buckets"][2]["date"], "2026-10-21")
        self.assertEqual(week["buckets"][2]["title"], "Среда, 21 октября")

        month = stats_payload(self.storage, "month", date(2027, 1, 1), today)  # дата из будущего → сегодня
        self.assertEqual(month["date"], "2026-10-24")
        self.assertEqual(len(month["buckets"]), 31)
        self.assertTrue(month["buckets"][23]["current"])


class WebServerTest(TempEnv):
    def setUp(self):
        super().setUp()
        self.backend = Backend(self.storage)
        self.web = WebServer(self.backend, port=0)
        self.backend.web = self.web
        self.web.start()

    def tearDown(self):
        self.web.stop()
        self.backend.cloud.cache.close()
        super().tearDown()

    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.web.port, timeout=5)
        h = {"Host": host or f"127.0.0.1:{self.web.port}", **(headers or {})}
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data

    def test_pages_and_api(self):
        status, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"createApp", html)
        self.assertEqual(self.request("GET", "/phone")[0], 200)
        self.assertEqual(self.request("GET", "/common.js")[0], 200)

        status, data = self.request("GET", "/api/v1/stats?period=week&date=2026-10-20")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["period"], "week")

        status, data = self.request("GET", "/api/v1/status")
        st = json.loads(data)
        self.assertFalse(st["account"]["logged_in"])
        self.assertEqual(st["now"]["state"], "closed")

    def test_protection(self):
        # Чужой Host (DNS rebinding) — отказ.
        self.assertEqual(self.request("GET", "/api/v1/status", host="evil.example:80")[0], 403)
        # POST без нашего заголовка (CSRF со стороннего сайта) — отказ.
        self.assertEqual(self.request("POST", "/api/v1/sync", {})[0], 403)
        status, data = self.request("POST", "/api/v1/sync", {}, {"X-MinutTreker": "1"})
        self.assertEqual((status, json.loads(data)), (200, {"started": False}))  # нет входа — нечего синхронизировать
        self.assertEqual(self.request("GET", "/api/v1/nope")[0], 404)
        self.assertEqual(self.request("GET", "/../minuttreker/config.py")[0], 404)


class QrLoginTest(TempEnv):
    def test_login_requests_music_scope_only(self):
        calls = []

        def fake_oauth(path, data):
            calls.append((path, data))
            if path == "device/code":
                return 200, {"device_code": "dev", "user_code": "abcd1234", "expires_in": 300, "interval": 1,
                             "verification_url": "https://ya.ru/device"}
            if len([c for c in calls if c[0] == "token"]) == 1:
                return 400, {"error": "authorization_pending"}
            return 200, {"access_token": "tok", "refresh_token": "ref", "expires_in": 31536000,
                         "scope": "music:content music:read"}

        codes = []
        fake_client = mock.Mock()
        fake_client.return_value.init.return_value.me.account.login = "alex"
        fake_client.return_value.init.return_value.me.account.uid = 42
        with mock.patch.object(account, "_oauth", side_effect=fake_oauth), \
             mock.patch.object(account, "Client", fake_client), \
             mock.patch.object(account.time, "sleep"):
            result = account.login_with_qr(codes.append, lambda: False)

        self.assertEqual(result.login, "alex")
        self.assertEqual(calls[0][1]["scope"], "music:content music:read")
        self.assertEqual(codes[0].url, "https://ya.ru/device?code=abcd1234")
        settings = config.load_settings()
        self.assertEqual(config.decrypt_token(settings["yandex_token"]), "tok")
        self.assertEqual(settings["yandex_uid"], "42")
        on_disk = json.loads(Path(config.SETTINGS_PATH).read_text(encoding="utf-8"))
        self.assertNotIn(on_disk["yandex_token"], ("tok", ""))  # на диске — только зашифрованный

    def test_denied(self):
        def fake_oauth(path, data):
            if path == "device/code":
                return 200, {"device_code": "dev", "user_code": "x", "expires_in": 300, "interval": 1}
            return 400, {"error": "access_denied"}

        with mock.patch.object(account, "_oauth", side_effect=fake_oauth), \
             mock.patch.object(account.time, "sleep"):
            with self.assertRaises(account.LoginError):
                account.login_with_qr(lambda c: None, lambda: False)


if __name__ == "__main__":
    unittest.main()
