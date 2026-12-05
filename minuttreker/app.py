"""Фоновое приложение: трекер ПК, синхронизация аккаунта, веб-сервер интерфейса и значок в трее."""

import getpass
import logging
import sys
import time
from datetime import date

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import __version__, autostart, config
from .backend import Backend
from .icon import MENU_QSS, app_icon
from .storage import Storage, fmt_duration
from .tracker import NowPlaying, PcTracker
from .web import WebServer
from .window import open_app_window

log = logging.getLogger(__name__)
INSTANCE_NAME = f"MinutTreker-{getpass.getuser()}"
BROWSER_SYNC_S = 5 * 60
CHECKPOINT_S = 5 * 60


class _Bridge(QObject):
    now_playing = Signal(object)


class App:
    def __init__(self, start_hidden: bool):
        self.qapp = QApplication.instance()
        self.settings = config.load_settings()
        self.storage = Storage(config.DB_PATH)
        self._last_checkpoint = 0.0
        self.backend = Backend(self.storage)
        self.web = WebServer(self.backend)
        self.backend.web = self.web
        self.web.start()
        self.playing = False

        self._build_tray()

        self.bridge = _Bridge()
        self.bridge.now_playing.connect(self.on_now_playing)
        self.tracker = PcTracker(self.storage, self.settings["app_match"], self._on_tracker_change)
        self.tracker.start()

        self.server = QLocalServer()
        QLocalServer.removeServer(INSTANCE_NAME)
        self.server.listen(INSTANCE_NAME)
        self.server.newConnection.connect(self._on_second_instance)

        self.tick_timer = QTimer(interval=30_000, timeout=self.tick)
        self.tick_timer.start()
        self.sync_timer = QTimer(interval=max(5, self.settings["sync_interval_min"]) * 60_000,
                                 timeout=self.backend.sync)
        self.sync_timer.start()
        QTimer.singleShot(2_000, self.backend.sync)
        self.tick()

        self.qapp.aboutToQuit.connect(self.shutdown)
        if not start_hidden:
            self.open_window()

    # --- трей ---------------------------------------------------------------

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon())
        menu = QMenu()
        menu.setStyleSheet(MENU_QSS)
        menu.addAction("Открыть MinutTreker", self.open_window)
        self.today_action = menu.addAction("Сегодня: —")
        self.today_action.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Войти в Яндекс по QR-коду…", lambda: self.open_window("#login"))
        menu.addAction("Обновить историю аккаунта", self.backend.sync)
        self.autostart_action = QAction("Запускать вместе с Windows", menu, checkable=True)
        self.autostart_action.setChecked(autostart.is_enabled())
        self.autostart_action.toggled.connect(autostart.set_enabled)
        menu.addAction(self.autostart_action)
        menu.addSeparator()
        menu.addAction("Выход", self.qapp.quit)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_window()

    def _on_second_instance(self) -> None:
        conn = self.server.nextPendingConnection()
        if conn:
            conn.close()
        self.open_window()

    def open_window(self, anchor: str = "") -> None:
        open_app_window(self.web.url + anchor)

    def tick(self) -> None:
        self.backend.cloud.start()
        # Музыку в браузере засчитываем по истории аккаунта — пока он играет, обновляем её чаще.
        if time.time() - self.tracker.browser_playing_at < BROWSER_SYNC_S:
            self.backend.sync_if_older(BROWSER_SYNC_S)
        today = fmt_duration(self.storage.day_total(date.today()))
        self.today_action.setText(f"Сегодня: {today}")
        self.tray.setToolTip(f"MinutTreker {__version__}\nСегодня: {today}")
        self.autostart_action.blockSignals(True)
        self.autostart_action.setChecked(autostart.is_enabled())
        self.autostart_action.blockSignals(False)
        self._protect_data()

    def _protect_data(self) -> None:
        """Каждые 5 минут переносит журнал в основной файл базы и раз в день делает её копию."""
        if time.time() - self._last_checkpoint < CHECKPOINT_S:
            return
        self._last_checkpoint = time.time()
        try:
            self.storage.checkpoint()
            if self.storage.backup(config.BACKUP_DIR):
                log.info("Резервная копия базы сохранена в %s", config.BACKUP_DIR)
        except Exception:
            log.exception("Не удалось сохранить базу на диск или сделать копию")

    def _on_tracker_change(self, np: NowPlaying) -> None:
        self.backend.set_now(np)  # поток трекера
        self.bridge.now_playing.emit(np)

    def on_now_playing(self, np: NowPlaying) -> None:
        playing = np.state == "playing"
        if playing != self.playing:
            self.playing = playing
            self.tray.setIcon(app_icon(playing=playing))

    def shutdown(self) -> None:
        self.tracker.stop()
        self.web.stop()
        self.tray.hide()
        self.storage.close()


def _already_running() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_NAME)
    if sock.waitForConnected(500):
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=config.LOG_PATH, encoding="utf-8", level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    qapp = QApplication(sys.argv)
    qapp.setApplicationName("MinutTreker")
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(app_icon())
    if _already_running():
        return 0  # уже запущенная копия сама откроет окно
    app = App(start_hidden="--tray" in sys.argv)  # noqa: F841 — держим ссылку до выхода
    return qapp.exec()
