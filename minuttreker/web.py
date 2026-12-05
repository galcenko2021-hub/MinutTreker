"""Локальный веб-сервер: отдаёт интерфейс из web/ и JSON API /api/v1/...

Защита:
- запросы принимаются только с правильным заголовком Host (против DNS rebinding);
- POST требует заголовок X-MinutTreker: сторонний сайт в браузере не может его
  отправить без CORS, а CORS сервер не разрешает;
- с других устройств (телефон по Wi-Fi) — только если доступ включён и в ссылке
  или cookie передан секретный ключ; настройки ПК с телефона менять нельзя.
"""

import io
import ipaddress
import json
import logging
import secrets
import socket
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import segno

from . import config

log = logging.getLogger(__name__)

WEB_DIR = config.RESOURCE_DIR / "web"
DEFAULT_PORT = 48123
PAGES = {
    "/": ("desktop.html", "text/html; charset=utf-8"),
    "/phone": ("phone.html", "text/html; charset=utf-8"),
    "/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
PC_ONLY = {"autostart", "lan", "open-data-folder", "lan/qr.svg", "cloud/config", "updates/check", "updates/open"}
MAX_BODY = 16 * 1024


def local_ip() -> str:
    """IP этого ПК в домашней сети (UDP connect ничего не отправляет)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 80))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def qr_svg(text: str) -> bytes:
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", scale=8, border=0, dark="#17122B", light=None, xmldecl=False)
    return buf.getvalue()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # на Windows это позволило бы занять чужой порт

    def __init__(self, addr, backend, lan_key: str, lan_ip: str):
        super().__init__(addr, _Handler)
        self.backend = backend
        self.lan_key = lan_key
        self.lan_ip = lan_ip

    def allowed_hosts(self) -> set[str]:
        port = self.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.lan_key:
            hosts.add(f"{self.lan_ip}:{port}")
        return hosts


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    server_version = "MinutTreker"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.client_address[0], fmt % args)

    # --- доступ -------------------------------------------------------------

    def _is_local(self) -> bool:
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def _query_key(self) -> str:
        return parse_qs(urlparse(self.path).query).get("k", [""])[0]

    def _authorized(self) -> bool:
        if (self.headers.get("Host") or "").lower() not in self.server.allowed_hosts():
            return False
        if self._is_local():
            return True
        if not self.server.lan_key:
            return False
        cookie = SimpleCookie(self.headers.get("Cookie") or "").get("mt_key")
        key = self._query_key() or (cookie.value if cookie else "")
        return secrets.compare_digest(key, self.server.lan_key)

    # --- ответы -------------------------------------------------------------

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if status >= 400:
            # После ошибки соединение не переиспользуем: в нём может остаться непрочитанное тело запроса.
            self.send_header("Connection", "close")
            self.close_connection = True
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json({"error": message}, status)

    # --- маршруты -----------------------------------------------------------

    def do_GET(self):
        if not self._authorized():
            return self._error(403, "forbidden")
        url = urlparse(self.path)
        if url.path in PAGES:
            name, ctype = PAGES[url.path]
            extra = {}
            if not self._is_local() and self._query_key():
                # Телефон открыл ссылку с ключом — дальше ключ ходит в cookie.
                extra["Set-Cookie"] = (f"mt_key={self.server.lan_key}; Path=/; HttpOnly; "
                                       "SameSite=Strict; Max-Age=31536000")
            return self._send(200, (WEB_DIR / name).read_bytes(), ctype, extra)
        if not url.path.startswith("/api/v1/"):
            return self._error(404, "not found")
        route = url.path[len("/api/v1/"):]
        if route in PC_ONLY and not self._is_local():
            return self._error(403, "only on this PC")
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        backend = self.server.backend
        try:
            if route == "stats":
                if q.get('device'):
                    return self._json(backend.stats(q.get("period", "day"), q.get("date", ""), q['device']))
                return self._json(backend.stats(q.get("period", "day"), q.get("date", "")))
            if route == "status":
                return self._json(backend.status())
            if route == "login/status":
                return self._json(backend.login.snapshot())
            if route == "login/qr.svg":
                link = backend.login.url()
                return self._send(200, qr_svg(link), "image/svg+xml") if link else self._error(404, "no code")
            if route == "lan/qr.svg":
                link = backend.web.lan_url() if backend.web else ""
                return self._send(200, qr_svg(link), "image/svg+xml") if link else self._error(404, "lan off")
        except ValueError:
            return self._error(400, "invalid settings")
        except Exception:
            log.exception("Ошибка API %s", route)
            return self._error(500, "internal error")
        return self._error(404, "not found")

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._error(400, "bad length")
        if length > MAX_BODY:
            return self._error(413, "too large")
        raw = self.rfile.read(length) if length else b""
        if not self._authorized() or self.headers.get("X-MinutTreker") != "1":
            return self._error(403, "forbidden")
        route = urlparse(self.path).path.removeprefix("/api/v1/")
        if route in PC_ONLY and not self._is_local():
            return self._error(403, "only on this PC")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            return self._error(400, "bad json")
        backend = self.server.backend
        try:
            if route == "cloud/config":
                backend.cloud.configure(body.get('url', ''), body.get('token', ''))
                return self._json({'ok': True})
            if route == "updates/check":
                return self._json({'started': backend.updates.start()})
            if route == "updates/open":
                backend.updates.open_folder()
                return self._json({'ok': True})
            if route == "cloud/sync":
                return self._json({'started': backend.cloud.start(force=True)})
            if route == "sync":
                return self._json({"started": backend.sync()})
            if route == "login/start":
                backend.login.start()
                return self._json(backend.login.snapshot())
            if route == "login/cancel":
                backend.login.cancel()
                return self._json({"ok": True})
            if route == "logout":
                backend.logout()
                return self._json({"ok": True})
            if route == "autostart":
                backend.set_autostart(bool(body.get("enabled")))
                return self._json({"enabled": bool(body.get("enabled"))})
            if route == "lan":
                return self._json(backend.set_lan(bool(body.get("enabled"))))
            if route == "open-data-folder":
                backend.open_data_folder()
                return self._json({"ok": True})
        except ValueError:
            return self._error(400, "invalid settings")
        except Exception:
            log.exception("Ошибка API %s", route)
            return self._error(500, "internal error")
        return self._error(404, "not found")


class WebServer:
    def __init__(self, backend, port: int = DEFAULT_PORT):
        self.backend = backend
        self.port = port
        self._httpd: _Server | None = None
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def lan_url(self) -> str:
        httpd = self._httpd
        if not httpd or not httpd.lan_key:
            return ""
        return f"http://{httpd.lan_ip}:{self.port}/phone?k={httpd.lan_key}"

    def start(self) -> None:
        with self._lock:
            settings = config.load_settings()
            lan = bool(settings["lan_enabled"] and settings["lan_key"])
            host = "0.0.0.0" if lan else "127.0.0.1"
            for port in (self.port, 0):  # если порт занят — любой свободный
                try:
                    httpd = _Server((host, port), self.backend, settings["lan_key"] if lan else "",
                                    local_ip() if lan else "")
                    break
                except OSError:
                    log.warning("Порт %s занят", port)
            self.port = httpd.server_address[1]
            self._httpd = httpd
            threading.Thread(target=httpd.serve_forever, name="web", daemon=True).start()
            log.info("Веб-интерфейс: %s%s", self.url, " (+ доступ по Wi-Fi)" if lan else "")

    def stop(self) -> None:
        with self._lock:
            if self._httpd:
                self._httpd.shutdown()
                self._httpd.server_close()
                self._httpd = None

    def restart(self) -> None:
        # Перезапуск из потока запроса: shutdown() ждёт serve_forever, поэтому — в отдельном потоке.
        def go():
            self.stop()
            self.start()

        threading.Thread(target=go, daemon=True).start()
