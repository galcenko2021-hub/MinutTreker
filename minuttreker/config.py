"""Пути к данным и настройки приложения.

Токен Яндекса хранится зашифрованным через Windows DPAPI: расшифровать его
может только текущий пользователь Windows на этом компьютере.
"""

import base64
import ctypes
import ctypes.wintypes
import json
import os
import sys
from pathlib import Path

APP_NAME = "MinutTreker"
# Собранный MinutTreker.exe (PyInstaller) распаковывает web/ во временную папку sys._MEIPASS.
FROZEN = getattr(sys, "frozen", False)
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME
DB_PATH = DATA_DIR / "minuttreker.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
LOG_PATH = DATA_DIR / "minuttreker.log"
BACKUP_DIR = DATA_DIR / "backups"  # ежедневные копии базы, последние 7

DEFAULTS = {
    "cloud_url": "",
    "cloud_token": "",
    "cloud_device": "",
    # Зашифрованные OAuth-токены Яндекс Музыки (base64 от DPAPI-блоба).
    "yandex_token": "",
    "yandex_refresh_token": "",
    "yandex_token_expires": 0,
    "yandex_login": "",
    # uid аккаунта, чья история показывается; после выхода остаётся, чтобы история не пропала.
    "yandex_uid": "",
    # Постоянный id установки для входа по коду (к нему Яндекс привязывает токен).
    "device_id": "",
    # Медиа-сессия Windows считается Яндекс Музыкой, если её AppUserModelID
    # содержит все эти подстроки (без учёта регистра).
    "app_match": ["yandex", "music"],
    "sync_interval_min": 20,
    # Доступ к статистике с телефона по Wi-Fi: выключен, пока пользователь не включит.
    "lan_enabled": False,
    "lan_key": "",
}


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _DataBlob:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    src, out = _blob(data), _DataBlob()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI: не удалось обработать токен")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def encrypt_token(token: str) -> str:
    return base64.b64encode(_dpapi(token.encode(), encrypt=True)).decode() if token else ""


def decrypt_token(stored: str) -> str:
    if not stored:
        return ""
    try:
        return _dpapi(base64.b64decode(stored), encrypt=False).decode()
    except (OSError, ValueError):
        return ""


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)
