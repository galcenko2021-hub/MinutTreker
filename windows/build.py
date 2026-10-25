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
AUTHOR = "galcenko2021"

sys.path.insert(0, str(ROOT))
from minuttreker import __version__  # noqa: E402


def version_file() -> Path:
    """Сведения о файле для «Свойства» → «Подробно»: название, описание, версия, автор."""
    nums = tuple(int(x) for x in __version__.split(".")) + (0, 0, 0)
    vers = nums[:4]
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={vers}, prodvers={vers}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041904B0', [
      StringStruct('CompanyName', '{AUTHOR}'),
      StringStruct('FileDescription', 'MinutTreker — счётчик минут в Яндекс Музыке'),
      StringStruct('FileVersion', '{".".join(map(str, vers))}'),
      StringStruct('InternalName', 'MinutTreker'),
      StringStruct('LegalCopyright', '© 2026 {AUTHOR}'),
      StringStruct('OriginalFilename', '{OUT.name}'),
      StringStruct('ProductName', 'MinutTreker'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [0x0419, 1200])])
  ]
)
"""
    path = WORK / "version_info.txt"
    path.write_text(text, encoding="utf-8")
    return path


def main() -> int:
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "MinutTreker", "--icon", ROOT / "assets" / "icon.ico",
        "--version-file", version_file(),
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
