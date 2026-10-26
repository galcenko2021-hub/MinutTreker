"""Вход в аккаунт Яндекса по QR-коду и загрузка истории прослушиваний.

Вход — официальный OAuth Device Flow Яндекса: приложение получает короткий код,
показывает QR-ссылку на страницу подтверждения, пользователь открывает её на
телефоне и разрешает доступ. Пароль приложение не видит.

Токен запрашивается только с правами Яндекс Музыки (SCOPE). Без этого Яндекс
выдал бы все права официального приложения: почту, Диск, платежи, умный дом.

История (music-history) — неофициальный API Яндекс Музыки: по каждому дню он
отдаёт список треков, сгруппированный по источнику (альбом, плейлист, волна),
без времени и длительности прослушивания.
"""

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Callable

import requests
from yandex_music import Client, MusicHistory, Track
from yandex_music.exceptions import UnauthorizedError, YandexMusicError

from . import config
from .storage import Storage

log = logging.getLogger(__name__)

# Публичные OAuth-данные официального Android-приложения Яндекс Музыки
# (их же использует библиотека yandex-music для входа по коду).
CLIENT_ID = "23cabbbdc6cd418abb4b39c32c41195d"
CLIENT_SECRET = "53bc75238f0c4d08a118e51fe9203300"
OAUTH_URL = "https://oauth.yandex.ru"
# Каталог музыки и чтение своих плейлистов и истории — больше ничего.
SCOPE = "music:content music:read"
DEVICE_NAME = "MinutTreker"
REFRESH_BEFORE_S = 14 * 24 * 3600
HTTP_TIMEOUT = 30
DEFAULT_ACCOUNT_NAME = "аккаунт Яндекса"


class NotLoggedIn(Exception):
    pass


class LoginError(Exception):
    pass


class LoginCancelled(Exception):
    pass


@dataclass
class LoginCode:
    user_code: str
    url: str  # страница подтверждения с подставленным кодом — её и кодируем в QR
    expires_in: int


@dataclass
class LoginResult:
    login: str


@dataclass
class SyncResult:
    added: int
    days: int


def _oauth(path: str, data: dict) -> tuple[int, dict]:
    resp = requests.post(f"{OAUTH_URL}/{path}", data={"client_id": CLIENT_ID, **data}, timeout=20)
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, {}


def _device_id() -> str:
    """Постоянный id этой установки: Яндекс привязывает к нему токен и позволяет его отозвать."""
    settings = config.load_settings()
    if not settings["device_id"]:
        settings["device_id"] = uuid.uuid4().hex
        config.save_settings(settings)
    return settings["device_id"]


def login_with_qr(on_code: Callable[[LoginCode], None], should_cancel: Callable[[], bool]) -> LoginResult:
    """Блокирующий вход: показывает коды, пока пользователь не подтвердит вход. Истёкший код меняется сам."""
    device_id = _device_id()
    while True:
        status, code = _oauth("device/code", {"device_id": device_id, "device_name": DEVICE_NAME, "scope": SCOPE})
        if status != 200:
            raise LoginError(code.get("error_description") or code.get("error") or f"HTTP {status}")
        expires_in = int(code.get("expires_in") or 300)
        interval = max(1, int(code.get("interval") or 5))
        base = code.get("verification_url") or "https://ya.ru/device"
        on_code(LoginCode(code["user_code"], f"{base}?code={code['user_code']}", expires_in))

        deadline = time.monotonic() + expires_in
        next_poll = time.monotonic() + interval
        while time.monotonic() < deadline:
            if should_cancel():
                raise LoginCancelled()
            if time.monotonic() < next_poll:
                time.sleep(0.2)
                continue
            next_poll = time.monotonic() + interval
            try:
                status, token = _oauth("token", {"grant_type": "device_code", "code": code["device_code"],
                                                 "client_secret": CLIENT_SECRET})
            except requests.RequestException:
                log.warning("Нет связи с Яндексом при ожидании входа, повторю")
                continue
            if status == 200:
                return _save_login(token)
            error = token.get("error")
            if error == "authorization_pending":
                continue
            if error == "expired_token":
                break
            if error == "access_denied":
                raise LoginError("Вход отклонён на странице Яндекса.")
            raise LoginError(token.get("error_description") or error or f"HTTP {status}")
        log.info("Код входа истёк, запрашиваю новый")


def _account(client: Client):
    me = client.init().me
    account = me.account if me else None
    if account is None or account.uid is None:
        raise LoginError("Яндекс не сообщил, в какой аккаунт выполнен вход.")
    return account


def _save_login(token: dict) -> LoginResult:
    access = token["access_token"]
    log.info("Вход выполнен, права токена: %s", token.get("scope") or "не указаны")
    try:
        account = _account(Client(access, report_unknown_fields=False))
    except UnauthorizedError as e:
        raise LoginError("Яндекс не принял токен.") from e
    except YandexMusicError as e:
        raise LoginError("Не удалось узнать аккаунт — проверьте интернет и попробуйте ещё раз.") from e
    settings = config.load_settings()
    expires_in = int(token.get("expires_in") or 0)
    if settings["yandex_uid"] and settings["yandex_uid"] != str(account.uid):
        log.info("Вход в другой аккаунт Яндекса: статистика переключится на его историю")
    settings.update(
        yandex_token=config.encrypt_token(access),
        yandex_refresh_token=config.encrypt_token(token.get("refresh_token") or ""),
        yandex_token_expires=int(time.time() + expires_in) if expires_in else 0,
        yandex_login=account.login or account.display_name or DEFAULT_ACCOUNT_NAME,
        yandex_uid=str(account.uid),
    )
    config.save_settings(settings)
    return LoginResult(settings["yandex_login"])


def logout() -> None:
    """Забывает токены и в фоне отзывает токен на стороне Яндекса.

    yandex_uid остаётся: уже загруженная история этого аккаунта продолжает показываться.
    """
    settings = config.load_settings()
    token = config.decrypt_token(settings["yandex_token"])
    settings.update(yandex_token="", yandex_refresh_token="", yandex_token_expires=0, yandex_login="")
    config.save_settings(settings)
    if token:
        def revoke() -> None:
            try:
                status, body = _oauth("revoke_token", {"access_token": token, "client_secret": CLIENT_SECRET})
                log.info("Отзыв токена: HTTP %s %s", status, body.get("status") or body.get("error") or "")
            except requests.RequestException:
                log.warning("Не удалось отозвать токен", exc_info=True)

        threading.Thread(target=revoke, daemon=True).start()


def _access_token() -> str:
    settings = config.load_settings()
    token = config.decrypt_token(settings["yandex_token"])
    if not token:
        raise NotLoggedIn("Вход в аккаунт Яндекса не выполнен")
    refresh = config.decrypt_token(settings["yandex_refresh_token"])
    expires = settings["yandex_token_expires"]
    if refresh and expires and expires - time.time() < REFRESH_BEFORE_S:
        try:
            status, data = _oauth("token", {"grant_type": "refresh_token", "refresh_token": refresh,
                                            "client_secret": CLIENT_SECRET})
            if status != 200:
                raise ValueError(data.get("error") or f"HTTP {status}")
            token = data["access_token"]
            settings.update(
                yandex_token=config.encrypt_token(token),
                yandex_refresh_token=config.encrypt_token(data.get("refresh_token") or refresh),
                yandex_token_expires=int(time.time() + int(data.get("expires_in") or 0)),
            )
            config.save_settings(settings)
            log.info("Токен Яндекса обновлён")
        except (requests.RequestException, KeyError, ValueError):
            log.exception("Не удалось обновить токен, работаем со старым")
    return token


def _context_key(context) -> str:
    """Стабильный ключ источника, из которого играл трек (альбом, плейлист, волна)."""
    if context is None:
        return ""
    item_id = context.data.item_id if context.data else None
    if item_id is None:
        return context.type or ""
    parts = [item_id.id, item_id.uid, item_id.kind, ",".join(item_id.seeds or [])]
    return f"{context.type}:" + ":".join(str(p) for p in parts if p)


def _fill_track(row: dict, track: Track, artist_covers: list[tuple[str, str, bool]]) -> None:
    title = track.title or "Без названия"
    row["title"] = f"{title} ({track.version})" if track.version else title
    row["artist"] = ", ".join(a.name for a in (track.artists or []) if a.name)
    row["duration_s"] = (track.duration_ms or 0) / 1000
    row["cover"] = track.cover_uri or ""
    for a in track.artists or []:
        if a.name and a.cover and a.cover.uri:
            artist_covers.append((a.name, a.cover.uri, a.cover.type == "from-artist-photos"))


def sync_history(storage: Storage) -> SyncResult:
    """Забирает историю прослушиваний из аккаунта и дописывает новые треки в базу."""
    client = Client(_access_token(), report_unknown_fields=False)
    uid = config.load_settings()["yandex_uid"]
    if not uid:  # вход выполнен старой версией, которая не запоминала аккаунт
        uid = str(_account(client).uid)
        settings = config.load_settings()
        settings["yandex_uid"] = uid
        config.save_settings(settings)
    storage.account_uid = uid
    # История весит около 2 МБ: стандартных 5 секунд библиотеки через VPN/прокси не хватает.
    raw = client.request.get(f"{client.base_url}/music-history", {"fullModelsCount": 500}, timeout=HTTP_TIMEOUT)
    # Последний ответ храним для диагностики формата (токена в нём нет).
    (config.DATA_DIR / "last_history.json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    history = MusicHistory.de_json(raw, client)

    rows: list[dict] = []
    missing: dict[str, list[dict]] = {}
    repeats: dict[tuple[str, str, str], int] = {}
    artist_covers: list[tuple[str, str, bool]] = []
    days = set()
    for tab in (history.history_tabs if history else None) or []:
        try:
            day = date.fromisoformat((tab.date or "")[:10]).isoformat()
        except ValueError:
            log.warning("Непонятная дата в истории: %r", tab.date)
            continue
        days.add(day)
        for group in tab.items or []:
            context = _context_key(group.context)
            for item in group.tracks or []:
                item_id = item.data.item_id if item.data else None
                if item.type != "track" or item_id is None or not item_id.track_id:
                    continue
                # Один трек может повторяться в дне — каждый повтор отдельная строка.
                key = (day, str(item_id.track_id), context)
                repeats[key] = repeats.get(key, -1) + 1
                row = {"account_uid": uid, "day": day, "track_id": key[1], "context": context,
                       "seq": repeats[key], "title": "", "artist": "", "duration_s": 0.0}
                full = item.data.full_model
                if isinstance(full, Track):
                    _fill_track(row, full, artist_covers)
                else:
                    ref = f"{item_id.track_id}:{item_id.album_id}" if item_id.album_id else str(item_id.track_id)
                    missing.setdefault(ref, []).append(row)
                rows.append(row)

    refs = list(missing)
    for i in range(0, len(refs), 100):
        by_id = {str(t.id): t for t in client.tracks(refs[i:i + 100], timeout=HTTP_TIMEOUT) or []}
        for ref in refs[i:i + 100]:
            track = by_id.get(ref.split(":")[0])
            for row in missing[ref]:
                if track is not None:
                    _fill_track(row, track, artist_covers)

    rows = [r for r in rows if r["title"]]
    added = storage.add_account_plays(rows)
    storage.add_artist_covers(artist_covers)
    storage.set_meta("last_sync", str(time.time()))
    log.info("История аккаунта: дней %d (%s … %s), треков %d, новых %d",
             len(days), min(days, default="-"), max(days, default="-"), len(rows), added)
    return SyncResult(added=added, days=len(days))
