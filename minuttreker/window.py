"""Открывает интерфейс отдельным окном: Microsoft Edge в режиме приложения (без вкладок и адресной строки)."""

import logging
import os
import subprocess
import webbrowser
import winreg
from pathlib import Path

log = logging.getLogger(__name__)


def _edge_path() -> str | None:
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as key:
                path = winreg.QueryValue(key, None)
                if path and Path(path).exists():
                    return path
        except OSError:
            pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        path = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and path.exists():
            return str(path)
    return None


def open_app_window(url: str) -> None:
    edge = _edge_path()
    if edge:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([edge, f"--app={url}", "--window-size=1360,960"], creationflags=flags, close_fds=True)
    else:
        log.info("Edge не найден, открываю в браузере по умолчанию")
        webbrowser.open(url)
