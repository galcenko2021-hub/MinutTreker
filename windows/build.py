"""Сборка MinutTreker-Windows.exe: один файл, запускается без установки Python.

Запуск: .venv/Scripts/python.exe windows/build.py   (нужен pip install pyinstaller)
Результат: dist/MinutTreker-Windows.exe
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ["LOCALAPPDATA"]) / "MinutTrekerBuild" / "pyinstaller"
OUT = ROOT / "dist" / "MinutTreker-Windows.exe"


def main() -> int:
    shutil.rmtree(WORK, ignore_errors=True)
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "MinutTreker", "--icon", ROOT / "assets" / "icon.ico",
        "--add-data", f"{ROOT / 'web'}{os.pathsep}web",  # интерфейс: desktop.html, phone.html, common.js
        "--collect-all", "winrt",  # медиа-сессии Windows: модули, .pyd и таблицы _table.pywinrt
        "--collect-submodules", "yandex_music",
        "--exclude-module", "tkinter",
        "--workpath", WORK / "work", "--specpath", WORK, "--distpath", WORK / "dist",
        ROOT / "MinutTreker.pyw",
    ]
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)
    OUT.parent.mkdir(exist_ok=True)
    shutil.copy(WORK / "dist" / "MinutTreker.exe", OUT)
    print(f"Готово: {OUT} ({OUT.stat().st_size // (1024 * 1024)} МБ)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
