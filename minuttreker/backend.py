"""Логика приложения для веб-интерфейса: статистика, статус, синхронизация, вход по QR.

Все методы потокобезопасны: их вызывают обработчики HTTP-запросов из разных потоков.
"""

import logging
import os
import secrets
import threading
import time
from datetime import date

from . import account, autostart, config
from .storage import MONTHS_GEN, WEEKDAYS, Storage, period_bounds, shift_anchor
from .tracker import NowPlaying

log = logging.getLogger(__name__)

PERIODS = ("day", "week", "month")
TOP_N = 6
BROWSER_KEEP_S = 12 * 24 * 3600  # Яндекс отдаёт историю за 10 дней — дольше ждать совпадения нет смысла


def cover_url(uri: str, size: str = "200x200") -> str:
    """avatars.yandex.net/...%% → https-ссылка на картинку нужного размера."""
    return "https://" + uri.replace("%%", size) if uri else ""


def stats_payload(storage: Storage, period: str, anchor: date | None, today: date) -> dict:
    """Данные для getView() во фронтенде; минуты — дробные, округляет интерфейс."""
    if period not in PERIODS:
        period = "day"
    anchor = min(anchor or today, today)
    st = storage.period_stats(period, anchor, today)
    is_current = st.start <= today < st.end

    if period == "day":
        buckets = [{"pc": b.pc_s / 60, "other": 0.0, "current": b.current, "date": None, "title": b.tooltip}
                   for b in st.buckets]
    else:
        buckets = [{"pc": b.pc_s / 60, "other": b.account_s / 60, "current": b.current, "date": b.day.isoformat(),
                    "title": f"{WEEKDAYS[b.day.weekday()]}, {b.day.day} {MONTHS_GEN[b.day.month - 1]}"}
                   for b in st.buckets]

    nxt = shift_anchor(period, anchor, 1)
    return {
        "period": period,
        "date": anchor.isoformat(),
        "today": today.isoformat(),
        "nav_label": st.title,
        "chart_title": "По часам" if period == "day" else "По дням",
        "prev": shift_anchor(period, anchor, -1).isoformat(),
        "next": nxt.isoformat() if period_bounds(period, nxt)[0] <= today else None,
        "show_today": not is_current,
        "is_today": period == "day" and anchor == today,
        "pc": st.pc_s / 60,
        "other": st.account_s / 60,
        "tracks_count": st.plays,
        "prev_total": st.prev_total_s / 60,
        "days_elapsed": st.days_elapsed,
        "buckets": buckets,
        "tracks": [{"name": t.name, "artist": t.sub, "min": t.seconds / 60,
                    "plays": t.plays, "estimated_plays": t.estimated_plays, "cover": cover_url(t.cover)}
                   for t in st.top_tracks[:TOP_N]],
        "artists": [{"name": a.name, "min": a.seconds / 60, "cover": cover_url(a.cover)}
                    for a in st.top_artists[:TOP_N]],
    }


class LoginFlow:
    """Вход по QR-коду в фоне; интерфейс опрашивает snapshot()."""

    def __init__(self, on_success):
        self._lock = threading.Lock()
        self._on_success = on_success
        self._cancel = False
        self._thread: threading.Thread | None = None
        self.state = "idle"  # idle | starting | waiting | done | error
        self.code: account.LoginCode | None = None
        self.deadline = 0.0
        self.login = ""
        self.error = ""

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive() and not self._cancel:
                return  # уже ждём подтверждения — показываем тот же код
            self._cancel = False
            self.state, self.code, self.error = "starting", None, ""
            self._thread = threading.Thread(target=self._run, name="qr-login", daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        with self._lock:
            self._cancel = True
            if self.state in ("starting", "waiting"):
                self.state = "idle"

    def _on_code(self, code: account.LoginCode) -> None:
        with self._lock:
            self.code, self.deadline, self.state = code, time.monotonic() + code.expires_in, "waiting"

    def _run(self) -> None:
        try:
            result = account.login_with_qr(self._on_code, lambda: self._cancel)
        except account.LoginCancelled:
            return
        except account.LoginError as e:
            self._finish("error", error=str(e))
        except Exception:
            log.exception("Вход по QR-коду не удался")
            self._finish("error", error="Не получилось связаться с Яндексом. Проверьте интернет и попробуйте ещё раз.")
        else:
            self._finish("done", login=result.login)
            self._on_success()

    def _finish(self, state: str, login: str = "", error: str = "") -> None:
        with self._lock:
            if not self._cancel:
                self.state, self.login, self.error = state, login, error

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "user_code": self.code.user_code if self.code else "",
                "url": self.code.url if self.code else "",
                "seconds_left": max(0, int(self.deadline - time.monotonic())) if self.code else 0,
                "login": self.login,
                "error": self.error,
            }

    def url(self) -> str:
        with self._lock:
            return self.code.url if self.code and self.state == "waiting" else ""


class Backend:
    def __init__(self, storage: Storage):
        self.storage = storage
        self.storage.account_uid = config.load_settings()["yandex_uid"]
        self.now = NowPlaying("closed")
        self.web = None  # WebServer, проставляет app.py
        self.syncing = False
        self.sync_error = ""
        self._sync_lock = threading.Lock()
        self.login = LoginFlow(on_success=self._after_login)
        from .cloud import Cloud
        self.cloud = Cloud(storage)
        from .updates import Updater
        self.updates = Updater()

    # --- чтение -------------------------------------------------------------

    def stats(self, period: str, date_str: str, device: str = '') -> dict:
        try:
            anchor = date.fromisoformat(date_str) if date_str else None
        except ValueError:
            anchor = None
        if device and device != config.load_settings()['cloud_device']:
            return self.cloud.remote_stats(device, period, anchor, date.today())
        return stats_payload(self.storage, period, anchor, date.today())

    def status(self) -> dict:
        settings = config.load_settings()
        last_sync = self.storage.get_meta("last_sync")
        return {
            "now": {"state": self.now.state, "title": self.now.title, "artist": self.now.artist,
                    "source": self.now.source},
            "account": {
                "logged_in": bool(settings["yandex_token"]),
                "login": settings["yandex_login"],
                "last_sync": float(last_sync) if last_sync else None,
                "syncing": self.syncing,
                "sync_error": self.sync_error,
            },
            "autostart": autostart.is_enabled(),
            "lan": {"enabled": bool(settings["lan_enabled"]), "url": self.web.lan_url() if self.web else ""},
            "today_min": self.storage.day_total(date.today()) / 60,
            "cloud": self.cloud.snapshot(),
            "updates": self.updates.snapshot(),
        }

    # --- действия -----------------------------------------------------------

    def set_now(self, np: NowPlaying) -> None:
        self.now = np

    def sync(self) -> bool:
        """Запускает загрузку истории аккаунта в фоне; False — если уже идёт или нет входа."""
        if not config.load_settings()["yandex_token"]:
            return False
        with self._sync_lock:
            if self.syncing:
                return False
            self.syncing = True
        threading.Thread(target=self._sync_worker, name="account-sync", daemon=True).start()
        return True

    def sync_if_older(self, max_age_s: float) -> bool:
        """Обновляет историю, если она старше max_age_s (пока играет браузер — чтобы минуты появились быстрее)."""
        last = self.storage.get_meta("last_sync")
        if last and time.time() - float(last) < max_age_s:
            return False
        return self.sync()

    def _sync_worker(self) -> None:
        try:
            account.sync_history(self.storage)
            self.storage.purge_browser_segments(time.time() - BROWSER_KEEP_S)
            self.storage.checkpoint()  # загруженное сразу в основной файл базы
            self.sync_error = ""
        except account.NotLoggedIn:
            self.sync_error = ""
        except Exception as e:
            log.exception("Не удалось загрузить историю аккаунта")
            unauthorized = type(e).__name__ == "UnauthorizedError"
            self.sync_error = ("Вход в Яндекс устарел — войдите заново." if unauthorized
                               else "Не удалось обновить историю (нет связи с Яндексом?). Повторю позже.")
        finally:
            self.syncing = False

    def _after_login(self) -> None:
        self.storage.account_uid = config.load_settings()["yandex_uid"]  # мог войти другой аккаунт
        self.sync_error = ""
        self.sync()

    def logout(self) -> None:
        self.login.cancel()
        account.logout()
        self.sync_error = ""

    def set_autostart(self, enabled: bool) -> None:
        autostart.set_enabled(enabled)

    def set_lan(self, enabled: bool) -> dict:
        settings = config.load_settings()
        settings["lan_enabled"] = enabled
        if enabled and not settings["lan_key"]:
            settings["lan_key"] = secrets.token_urlsafe(16)
        config.save_settings(settings)
        if self.web:
            self.web.restart()
        return {"enabled": enabled, "url": self.web.lan_url() if self.web else ""}

    def open_data_folder(self) -> None:
        os.startfile(config.DATA_DIR)
