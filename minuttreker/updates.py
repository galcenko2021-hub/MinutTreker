"""Проверка публичных релизов GitHub и проверенная загрузка, без автозапуска."""
import hashlib
import re
import threading
from urllib.parse import urlparse
import requests
from . import __version__, config

API = 'https://api.github.com/repos/galcenko2021-hub/MinutTreker'
ASSET = 'MinutTreker-Windows.exe'


def version(tag):
    m = re.fullmatch(r'v?(\d+)\.(\d+)(?:\.(\d+))?', tag or '')
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


def select_release(releases, current=__version__, name=ASSET):
    candidates = []
    for r in releases:
        if r.get('draft') or version(r.get('tag_name')) <= version(current):
            continue
        for a in r.get('assets', []):
            if a.get('name') == name and a.get('state') == 'uploaded':
                candidates.append((r, a))
    return max(candidates, key=lambda x: version(x[0]['tag_name']), default=None)


def download(session, asset, target, progress):
    digest = asset.get('digest', '')
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}', digest):
        raise ValueError('GitHub не предоставил контрольную сумму')
    size = asset.get('size', 0)
    if type(size) is not int or not 0 < size <= 250*1024*1024 or type(asset.get('id')) is not int:
        raise ValueError('Некорректный файл релиза')
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix('.part')
    try:
        with session.get(API + '/releases/assets/' + str(asset['id']),
                         headers={'Accept': 'application/octet-stream'},
                         stream=True, timeout=30, allow_redirects=False) as first:
            response = first
            extra = None
            try:
                if first.status_code in (301,302,303,307,308):
                    location = first.headers.get('Location', '')
                    u = urlparse(location)
                    if u.scheme != 'https' or u.hostname != 'release-assets.githubusercontent.com' or u.username:
                        raise ValueError('Неожиданный адрес загрузки')
                    extra = session.get(location, stream=True, timeout=30, allow_redirects=False)
                    response = extra  # ключ GitHub не передаётся на сервер файлов
                if response.status_code != 200:
                    raise ValueError('GitHub не отдал файл')
                sha, total = hashlib.sha256(), 0
                with part.open('wb') as out:
                    for chunk in response.iter_content(128*1024):
                        total += len(chunk)
                        if total > size:
                            raise ValueError('Размер файла не совпал')
                        out.write(chunk); sha.update(chunk)
                        progress(total*100//size)
                if total != size or sha.hexdigest().lower() != digest[7:].lower():
                    raise ValueError('Проверка файла не пройдена')
                part.replace(target)
            finally:
                if extra is not None: extra.close()
    finally:
        part.unlink(missing_ok=True)


class Updater:
    def __init__(self):
        self.lock = threading.Lock()
        self.state, self.message, self.latest, self.percent = 'idle', '', '', 0
        self.path = None

    def snapshot(self):
        return dict(current=__version__, latest=self.latest, state=self.state, message=self.message,
                    percent=self.percent, ready=self.path is not None)

    def start(self):
        with self.lock:
            if self.state in ('checking','downloading'): return False
            self.state, self.message, self.percent = 'checking', 'Проверяю релизы…', 0
            self.path = None
        threading.Thread(target=self.worker, daemon=True, name='updates').start()
        return True

    def worker(self):
        try:
            with requests.Session() as session:
                r = session.get(API+'/releases?per_page=100', headers={
                                'Accept':'application/vnd.github+json'}, timeout=30, allow_redirects=False)
                if r.status_code == 403 or r.status_code == 429:
                    self.state, self.message = 'error', 'GitHub временно ограничил проверки. Попробуйте позже.'
                    return
                r.raise_for_status()
                selected = select_release(r.json())
                if not selected:
                    self.state, self.message = 'current', 'Установлена последняя доступная версия.'
                    return
                release, asset = selected
                self.latest = release['tag_name'].lstrip('v')
                target = config.DATA_DIR/'updates'/self.latest/ASSET
                self.state, self.message = 'downloading', 'Новая версия найдена. Скачиваю…'
                download(session, asset, target, lambda p: setattr(self, 'percent', p))
                self.path = target
                self.state, self.message = 'ready', 'Файл скачан и проверен. Закройте старую версию и замените exe.'
        except Exception:
            self.state, self.message = 'error', 'Не удалось скачать обновление. Проверьте интернет и повторите.'

    def open_folder(self):
        if self.path and self.path.is_file():
            import os
            os.startfile(str(self.path.parent))
