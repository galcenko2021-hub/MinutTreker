"""Точный учёт прослушивания на ПК через медиа-сессии Windows (SMTC).

Раз в секунду смотрим, что играет, и пишем в базу непрерывные отрезки
воспроизведения. Пауза, смена трека или сон компьютера закрывают отрезок.

Приложение Яндекс Музыки узнаём по его id в Windows. Браузер (music.yandex.ru)
Windows показывает просто как «Chrome» или «MSEdge» без адреса сайта, поэтому
все остальные медиа-сессии пишутся отдельно, а в статистику попадают, только если
трек нашёлся в истории аккаунта Яндекса за тот же день (см. storage.py).
"""

import asyncio
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .storage import Storage

log = logging.getLogger(__name__)

POLL_S = 1.0
FLUSH_S = 5.0  # как часто сохранять в базу растущий отрезок
MAX_GAP_S = 15.0  # если между опросами прошло больше (сон ПК), отрезок разрывается
STATE_NAMES = {"playing": "играет", "paused": "пауза", "closed": "не запущена"}


@dataclass(frozen=True)
class NowPlaying:
    state: str  # "closed" | "paused" | "playing"
    title: str = ""
    artist: str = ""
    album: str = ""
    source: str = "app"  # "app" — приложение Яндекс Музыки, "browser" — другая медиа-сессия


def for_display(app: NowPlaying, browsers: dict[str, NowPlaying]) -> NowPlaying:
    """Что показать в «Сейчас играет»: игра важнее паузы, приложение — браузера."""
    if app.state == "playing":
        return app
    return next((np for np in browsers.values() if np.state == "playing" and np.title), app)


class PlaybackRecorder:
    """Превращает поток наблюдений «что сейчас играет» в отрезки в базе."""

    def __init__(self, storage: Storage, kind: str = "app"):
        self.storage = storage
        self.kind = kind
        self.seg_id: int | None = None
        self.play_id: int | None = None
        self.key: tuple[str, str, str] | None = None  # трек текущего или последнего отрезка
        self.last_ts = 0.0  # когда последний раз видели, что трек играет
        self.flushed_ts = 0.0

    def observe(self, np: NowPlaying, now: float) -> None:
        if np.state != "playing" or not np.title:
            self.close()
            if np.state == "closed":
                self.key = None
            return

        key = (np.title, np.artist, np.album)
        start = now
        if self.seg_id is not None:
            gap = now - self.last_ts > MAX_GAP_S
            if key != self.key or gap:
                self.close()
                if not gap:
                    start = self.last_ts  # трек сменился без паузы: стык отдаём новому треку

        if self.seg_id is None:
            resume = self.play_id if key == self.key else None  # тот же трек после паузы
            self.seg_id, self.play_id = self.storage.begin_segment(start, *key, play_id=resume, kind=self.kind)
            self.key = key
            self.flushed_ts = start

        self.last_ts = now
        if now - self.flushed_ts >= FLUSH_S:
            self.storage.extend_segment(self.seg_id, now, kind=self.kind)
            self.flushed_ts = now

    def close(self) -> None:
        if self.seg_id is not None:
            self.storage.extend_segment(self.seg_id, self.last_ts, kind=self.kind)
            self.seg_id = None


class PcTracker(threading.Thread):
    def __init__(self, storage: Storage, app_match: list[str], on_change: Callable[[NowPlaying], None]):
        super().__init__(name="pc-tracker", daemon=True)
        self.storage = storage
        self.recorder = PlaybackRecorder(storage)
        self.browser_recorders: dict[str, PlaybackRecorder] = {}
        self.browser_playing_at = 0.0  # когда последний раз что-то играло в браузере
        self.app_match = [m.lower() for m in app_match]
        self.on_change = on_change
        self._stop_event = threading.Event()
        self._seen_apps: set[str] = set()

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=5)

    def run(self) -> None:
        asyncio.run(self._main())

    async def _main(self) -> None:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        )

        manager = None
        last: NowPlaying | None = None
        last_app_state = ""
        while not self._stop_event.is_set():
            try:
                if manager is None:
                    manager = await SessionManager.request_async()
                app, browsers = await self._read(manager)
            except Exception:
                log.exception("Не удалось прочитать медиа-сессии Windows")
                manager, app, browsers = None, NowPlaying("closed"), {}
                await asyncio.sleep(5)
            now = time.time()
            self.recorder.observe(app, now)
            self._observe_browsers(browsers, now)
            if app.state != last_app_state:
                last_app_state = app.state
                log.info("Яндекс Музыка на ПК: %s", STATE_NAMES[app.state])  # без названий треков
            shown = for_display(app, browsers)
            if shown != last:
                last = shown
                self.on_change(shown)
            await asyncio.sleep(POLL_S)
        self.recorder.close()
        for rec in self.browser_recorders.values():
            rec.close()

    def _observe_browsers(self, browsers: dict[str, NowPlaying], now: float) -> None:
        for source in set(self.browser_recorders) | set(browsers):
            np = browsers.get(source, NowPlaying("closed", source="browser"))
            self.browser_recorders.setdefault(source, PlaybackRecorder(self.storage, kind="browser")).observe(np, now)
            if np.state == "playing":
                self.browser_playing_at = now
        for source in [s for s in self.browser_recorders if s not in browsers]:
            del self.browser_recorders[source]  # сессия пропала — её отрезок уже закрыт выше

    async def _read(self, manager) -> tuple[NowPlaying, dict[str, NowPlaying]]:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
        )

        app, app_playing = None, False
        browsers: dict[str, NowPlaying] = {}
        apps = set()
        for session in manager.get_sessions():
            app_id = session.source_app_user_model_id or ""
            apps.add(app_id)
            info = session.get_playback_info()
            playing = info is not None and info.playback_status == Status.PLAYING
            if all(m in app_id.lower() for m in self.app_match):
                if app is None or (playing and not app_playing):
                    app, app_playing = session, playing
            elif playing:
                browsers[app_id] = _now_playing("playing", await session.try_get_media_properties_async(), "browser")
            elif app_id not in browsers:
                browsers[app_id] = NowPlaying("paused", source="browser")
        if apps != self._seen_apps:
            self._seen_apps = apps
            log.info("Медиа-сессии Windows: %s", sorted(apps) or "нет")

        if app is None:
            return NowPlaying("closed"), browsers
        props = await app.try_get_media_properties_async()
        return _now_playing("playing" if app_playing else "paused", props, "app"), browsers


def _now_playing(state: str, props, source: str) -> NowPlaying:
    return NowPlaying(state, (props.title or "").strip(), (props.artist or "").strip(),
                      (props.album_title or "").strip(), source)
