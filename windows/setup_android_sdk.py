"""Восстанавливает платформу и инструменты Android из официального репозитория Google.
Сохраняет SDK в .build-tools/sdk; SHA сверяется с метаданными Google.
Лицензия Android SDK должна быть предварительно принята пользователем.
"""
import hashlib
import shutil
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / '.build-tools'
BASE = 'https://dl.google.com/android/repository/'


def main():
    DEST.mkdir(exist_ok=True)
    metadata = DEST/'repository.xml'
    if not metadata.exists():
        with urllib.request.urlopen(BASE+'repository2-3.xml', timeout=180) as request:
            data = request.read()
        ET.fromstring(data)  # не кэшируем недокачанный файл
        metadata.write_bytes(data)
    root = ET.fromstring(metadata.read_bytes())
    for package, target in [('platforms;android-36', 'platforms/android-36'), ('build-tools;36.1.0', 'build-tools/36.1.0')]:
        dest = DEST/'sdk'/target
        if dest.exists():
            print('Уже установлен:', target)
            continue
        node = next(n for n in root if n.attrib.get('path') == package)
        archive = next(a for a in node.findall('./archives/archive') if a.findtext('host-os') in (None, 'windows'))
        complete = archive.find('complete')
        url = complete.findtext('url')
        checksum = complete.find('checksum')
        kind = checksum.attrib.get('type', 'sha1')
        path = DEST/url
        if not path.exists():
            print('Скачиваю:', url, flush=True)
            with urllib.request.urlopen(BASE+url, timeout=180) as src, path.open('wb') as out:
                shutil.copyfileobj(src, out)
        if hashlib.new(kind, path.read_bytes()).hexdigest() != checksum.text.strip():
            raise RuntimeError('Контрольная сумма не совпала: '+url)
        unpack = DEST/('unpack-'+target.replace('/', '-'))
        unpack.mkdir(exist_ok=True)
        with zipfile.ZipFile(path) as z:
            for entry in z.infolist():
                resolved = (unpack/entry.filename).resolve()
                if not resolved.is_relative_to(unpack.resolve()):
                    raise ValueError('Некорректный путь в архиве')
            z.extractall(unpack)
        candidates = [p for p in unpack.iterdir() if p.is_dir()]
        if len(candidates) != 1:
            raise RuntimeError('Неожиданная структура SDK')
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(candidates[0], dest)
        print('Установлен:', target, flush=True)


if __name__ == '__main__':
    main()
