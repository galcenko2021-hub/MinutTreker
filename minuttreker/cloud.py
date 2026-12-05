"""Отправка локальных замеров и локальный кэш статистики других устройств."""
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse
import requests
from . import config
from .sync_store import SyncStore
from .storage import Storage


def validate_url(url):
    p = urlparse(url)
    if p.scheme != 'https' and not (p.scheme == 'http' and p.hostname in ('localhost', '127.0.0.1')):
        raise ValueError('Укажите HTTPS-адрес сервера')
    if not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError('Некорректный адрес сервера')
    return url.rstrip('/')


class Cloud:
    def __init__(self, storage):
        self.storage = storage
        self.cache = SyncStore(config.DATA_DIR / 'devices.db')
        self.cache.db.execute('CREATE TABLE IF NOT EXISTS sent (grp TEXT,eid TEXT, signature TEXT, PRIMARY KEY(grp,eid))')
        self.busy = False
        self.error = ''
        self.last = 0
        self.attempt = 0
        self.lock = threading.Lock()
        s = config.load_settings()
        if not s['cloud_device']:
            s['cloud_device'] = 'pc-' + uuid.uuid4().hex
            config.save_settings(s)

    def configure(self, url, token):
        url = validate_url(url) if url else ''
        if url and (not isinstance(token, str) or len(token) < 32 or len(token) > 1024):
            raise ValueError('Ключ должен содержать от 32 до 1024 символов')
        with self.lock:
            if self.busy:
                raise ValueError('Дождитесь окончания синхронизации')
            s = config.load_settings()
            s.update(cloud_url=url, cloud_token=config.encrypt_token(token) if url else '')
            config.save_settings(s)
            self.attempt = 0
        self.start(force=True)

    def snapshot(self):
        s = config.load_settings()
        # Отдельный кэш для каждого сервера/ключа, чтобы не смешать разные группы.
        group = self.group(s)
        return dict(configured=bool(s['cloud_url']), url=s['cloud_url'], device_id=s['cloud_device'],
                    devices=self.cache.device_ids(group), syncing=self.busy,
                    last_sync=float(self.storage.get_meta('cloud_last:' + group, '0')), error=self.error)

    @staticmethod
    def group(s):
        import hashlib
        return hashlib.sha256((s['cloud_url'] + s['cloud_token']).encode()).hexdigest()

    def start(self, force=False):
        with self.lock:
            if self.busy or (not force and time.time()-self.attempt < 60):
                return False
            s = config.load_settings()
            if not s['cloud_url']:
                return False
            self.busy = True
            self.attempt = time.time()
        threading.Thread(target=self.worker, args=(s,), daemon=True, name='device-sync').start()
        return True

    def worker(self, s):
        try:
            url = validate_url(s['cloud_url']) + '/sync/v1/events'
            headers = {'Authorization': 'Bearer ' + config.decrypt_token(s['cloud_token'])}
            group = self.group(s)
            events = self.storage.export_segments()
            import hashlib, json
            def signature(e):
                return hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()
            with self.cache.lock:
                sent = dict(self.cache.db.execute('SELECT eid,signature FROM sent WHERE grp=?', (group,)))
            events = [e for e in events if sent.get(e['event_id']) != signature(e)]
            # Локальная база — надёжная очередь: при сбое повторяем, сервер не дублирует запись.
            for i in range(0, len(events), 500):
                r = requests.post(url, json=dict(device_id=s['cloud_device'], events=events[i:i+500]),
                                  headers=headers, timeout=30, allow_redirects=False)
                r.raise_for_status()
                if r.status_code != 200 or r.json().get('accepted') != len(events[i:i+500]):
                    raise ValueError('Сервер не подтвердил приём')
                with self.cache.lock, self.cache.db:
                    self.cache.db.executemany('INSERT OR REPLACE INTO sent VALUES (?,?,?)',
                        [(group, e['event_id'], signature(e)) for e in events[i:i+500]])
            cursor_key = 'cloud_cursor:' + group
            cursor = int(self.storage.get_meta(cursor_key, '0'))
            while True:
                r = requests.get(url, params={'after': cursor}, headers=headers, timeout=30, allow_redirects=False)
                r.raise_for_status()
                body = r.json()
                rows = body['events']
                if not rows:
                    break
                for e in rows:
                    self.cache.upload(group, e['device_id'], [e])
                next_cursor = int(body['cursor'])
                if next_cursor <= cursor:
                    raise ValueError('Неверный ответ сервера')
                cursor = next_cursor
                self.storage.set_meta(cursor_key, str(cursor))
            self.last, self.error = time.time(), ''
            self.storage.set_meta('cloud_last:' + group, str(self.last))
        except Exception:
            self.error = 'Обмен не завершён. Замеры сохранены; повторю при появлении связи.'
        finally:
            self.busy = False

    def remote_stats(self, device_id, period, anchor, today):
        from .backend import stats_payload
        s = config.load_settings()
        rows = self.cache.device_events(self.group(s), device_id)
        st = Storage(Path(':memory:'))
        try:
            plays = {}
            for e in rows:
                source = e['source'] or e['event_id']
                play = plays.get(source)
                seg, play = st.begin_segment(e['start'], e['title'], e['artist'], '', play_id=play)
                plays[source] = play
                st.extend_segment(seg, e['end'])
            return stats_payload(st, period, anchor, today)
        finally:
            st.close()
