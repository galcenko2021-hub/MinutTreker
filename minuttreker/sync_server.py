"""Сервер приёма замеров: python -m minuttreker.sync_server --db sync.db.

MINUTTREKER_SYNC_TOKEN — отдельный секрет синхронизации, не токен Яндекса.
Слушает только loopback; для интернета требуется HTTPS reverse proxy.
Пока это подготовленный сервер: приложения ещё не подключены к нему.
"""
import argparse
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .sync_store import SyncStore


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # заголовки доступа и названия треков не пишем в журнал

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization', '').encode(),
                                   ('Bearer ' + self.server.token).encode())

    def do_GET(self):
        if not self.authorized():
            return self.reply(401, {'error': 'Требуется ключ синхронизации'})
        path = urlparse(self.path)
        if path.path != '/sync/v1/events':
            return self.reply(404, {'error': 'Нет такого адреса'})
        try:
            cursor = int(parse_qs(path.query).get('after', ['0'])[0])
            rows = self.server.store.changes('owner', cursor)
            self.reply(200, {'events': rows, 'cursor': rows[-1]['cursor'] if rows else cursor})
        except ValueError:
            self.reply(400, {'error': 'Некорректная позиция синхронизации'})

    def do_POST(self):
        if not self.authorized():
            return self.reply(401, {'error': 'Требуется ключ синхронизации'})
        if self.path != '/sync/v1/events':
            return self.reply(404, {'error': 'Нет такого адреса'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1024 * 1024:
                return self.reply(413, {'error': 'Слишком большой запрос'})
            body = json.loads(self.rfile.read(size))
            device = body.get('device_id')
            if not isinstance(device, str) or not 1 <= len(device) <= 128:
                raise ValueError('Некорректное устройство')
            accepted = self.server.store.upload('owner', device, body.get('events'))
            self.reply(200, {'accepted': accepted})
        except (ValueError, AttributeError, TypeError) as e:
            self.reply(400, {'error': str(e)})

    def setup(self):
        super().setup()
        self.connection.settimeout(15)


def main():
    parser = argparse.ArgumentParser(description='Общее хранилище MinutTreker')
    parser.add_argument('--db', default='sync.db')
    parser.add_argument('--port', type=int, default=48124)
    parser.add_argument('--host', default='127.0.0.1')
    args = parser.parse_args()
    token = os.environ.get('MINUTTREKER_SYNC_TOKEN', '')
    if len(token) < 32:
        parser.error('Задайте MINUTTREKER_SYNC_TOKEN (отдельный случайный ключ, минимум 32 символа)')
    store = SyncStore(args.db)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.token, server.store = token, store
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


if __name__ == '__main__':
    main()
