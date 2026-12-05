"""Полный цикл: офлайн-замер → HTTP → сервер → кэш другого устройства."""
import tempfile
import threading
import unittest
from datetime import datetime, date
from pathlib import Path
from unittest import mock
import requests
from http.server import ThreadingHTTPServer
from minuttreker import config
from minuttreker.cloud import Cloud
from minuttreker.storage import Storage
from minuttreker.sync_server import Handler
from minuttreker.sync_store import SyncStore


class CloudTest(unittest.TestCase):
    def test_offline_retry_and_remote_statistics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(config, 'DATA_DIR', root), mock.patch.object(config, 'SETTINGS_PATH', root/'settings.json'):
                storage = Storage(root/'local.db')
                cloud = Cloud(storage)
                store = SyncStore(root/'server.db')
                server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
                server.store, server.token = store, 'a'*40
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    s = config.load_settings()
                    s.update(cloud_url=f'http://127.0.0.1:{server.server_port}', cloud_token=config.encrypt_token('a'*40))
                    config.save_settings(s)
                    now = datetime(2026, 12, 4, 12).timestamp()
                    ident, _ = storage.begin_segment(now, 'Track', 'Artist', '')
                    storage.extend_segment(ident, now+120)
                    # Отказ сети/авторизации не удаляет накопленный замер.
                    server.token = 'b'*40
                    cloud.worker(s)
                    self.assertTrue(cloud.error)
                    self.assertEqual(len(storage.export_segments()), 1)
                    server.token = 'a'*40
                    unauthorized = requests.get(s['cloud_url']+'/sync/v1/events', timeout=5)
                    self.assertEqual(unauthorized.status_code, 401)
                    cloud.worker(s)
                    cloud.worker(s)
                    self.assertFalse(cloud.error)
                    rows = store.device_events('owner', s['cloud_device'])
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]['end']-rows[0]['start'], 120)
                    storage.extend_segment(ident, now+180)
                    cloud.worker(s)
                    self.assertEqual(len(store.device_events('owner', s['cloud_device'])), 1)
                    self.assertEqual(store.device_events('owner', s['cloud_device'])[0]['end']-now, 180)
                    # Приложение телефона отправляет тот же формат интервалов.
                    response = requests.post(s['cloud_url']+'/sync/v1/events', headers={'Authorization': 'Bearer '+server.token},
                        json={'device_id': 'phone-test', 'events': [dict(event_id='1',start=now,end=now+300,title='Phone',artist='Artist',source='phone:1')]}, timeout=5)
                    self.assertEqual(response.status_code, 200)
                    cloud.worker(s)
                    payload = cloud.remote_stats('phone-test', 'day', date(2026,12,4), date(2026,12,5))
                    self.assertEqual(payload['pc'], 5)
                    self.assertEqual(payload['tracks_count'], 1)
                    self.assertEqual(cloud.snapshot()['devices'], [s['cloud_device'], 'phone-test'])
                    # Без сети статистика берётся из кэша, а не с сервера.
                    server.shutdown()
                    self.assertEqual(cloud.remote_stats('phone-test', 'day', date(2026,12,4), date(2026,12,5))['pc'], 5)
                finally:
                    server.shutdown(); server.server_close()
                    store.close(); cloud.cache.close(); storage.close()
