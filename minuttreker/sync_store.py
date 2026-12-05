"""Хранилище замеров устройств для будущего сервера синхронизации.

Клиент отправляет полный интервал с постоянным event_id. Повторная доставка
безопасна, а более старый end не сокращает уже полученный замер.
account_id задаётся сервером после проверки доступа, не из тела запроса.
"""
import math
import sqlite3
import threading


class SyncStore:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id TEXT NOT NULL, device_id TEXT NOT NULL, event_id TEXT NOT NULL,
                start REAL NOT NULL, end REAL NOT NULL, title TEXT NOT NULL, artist TEXT NOT NULL,
                source TEXT NOT NULL,
                UNIQUE(account_id,device_id,event_id)
            );
        ''')

    def close(self):
        self.db.close()

    def upload(self, account_id, device_id, events):
        if not isinstance(events, list) or len(events) > 500:
            raise ValueError('Одна отправка — не более 500 замеров')
        rows = []
        for e in events:
            if not isinstance(e, dict):
                raise ValueError('Некорректный замер')
            event_id = e.get('event_id')
            start, end = e.get('start'), e.get('end')
            if not isinstance(event_id, str) or not 1 <= len(event_id) <= 128:
                raise ValueError('Некорректный идентификатор')
            if any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end)):
                raise ValueError('Некорректное время')
            if start < 0 or end < start or end - start > 24 * 3600:
                raise ValueError('Некорректный интервал')
            title, artist, source = (e.get(k, '') for k in ('title', 'artist', 'source'))
            if any(not isinstance(s, str) or len(s) > 1024 for s in (title, artist, source)):
                raise ValueError('Некорректные данные трека')
            rows.append((account_id, device_id, event_id, start, end, title, artist, source))
        with self.lock, self.db:
            for row in rows:
                old = self.db.execute('SELECT start,source,end,title,artist FROM events WHERE account_id=? AND device_id=? AND event_id=?', row[:3]).fetchone()
                if old and old[:2] != (row[3], row[7]):
                    raise ValueError('Начало и источник существующего замера менять нельзя')
                if old and row[4] <= old[2] and row[5:7] == old[3:5]:
                    continue
                # REPLACE даёт новый seq: получатели увидят продление интервала.
                self.db.execute('''INSERT OR REPLACE INTO events
                    (account_id,device_id,event_id,start,end,title,artist,source)
                    VALUES (?,?,?,?,MAX(?,COALESCE((SELECT end FROM events
                      WHERE account_id=? AND device_id=? AND event_id=?),0)),?,?,?)''',
                    (*row[:5], *row[:3], *row[5:]))
        return len(rows)

    def changes(self, account_id, after=0, limit=500):
        if type(after) is not int or after < 0:
            raise ValueError('Некорректная позиция синхронизации')
        limit = min(500, max(1, limit))
        with self.lock:
            rows = self.db.execute('''SELECT seq,device_id,event_id,start,end,title,artist,source
                FROM events WHERE account_id=? AND seq>? ORDER BY seq LIMIT ?''',
                (account_id, after, limit)).fetchall()
        keys = ('cursor', 'device_id', 'event_id', 'start', 'end', 'title', 'artist', 'source')
        return [dict(zip(keys, row)) for row in rows]

    def device_ids(self, account_id):
        with self.lock:
            return [r[0] for r in self.db.execute('SELECT DISTINCT device_id FROM events WHERE account_id=? ORDER BY device_id', (account_id,))]

    def device_events(self, account_id, device_id):
        with self.lock:
            rows = self.db.execute('SELECT event_id,start,end,title,artist,source FROM events WHERE account_id=? AND device_id=? ORDER BY start', (account_id, device_id)).fetchall()
        return [dict(zip(('event_id', 'start', 'end', 'title', 'artist', 'source'), r)) for r in rows]
