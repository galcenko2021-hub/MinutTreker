"""Сверяет разбор истории в Java (History.java) с тем, что Python-версия сохранила в базу из того же ответа.

Запуск: .venv/Scripts/python.exe android/test/check_history.py <путь к org.json jar>
Берёт %LOCALAPPDATA%/MinutTreker/last_history.json и строки текущего аккаунта из minuttreker.db.
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JAVA_HOME = Path(r"C:\Program Files\Android\openjdk\jdk-21.0.8")
DATA = Path(os.environ["LOCALAPPDATA"]) / "MinutTreker"


def main(org_json: str) -> int:
    uid = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))["yandex_uid"]
    tmp = Path(tempfile.mkdtemp(prefix="mt_hist_check_"))
    cp = os.pathsep.join([str(tmp / "classes"), org_json])
    subprocess.run([str(JAVA_HOME / "bin" / "javac.exe"), "-encoding", "UTF-8", "-cp", org_json, "-d", str(tmp / "classes"),
                    str(ROOT / "android/src/com/minuttreker/app/History.java"),
                    str(ROOT / "android/test/com/minuttreker/app/HistoryCheck.java")], check=True)
    subprocess.run([str(JAVA_HOME / "bin" / "java.exe"), "-cp", cp, "com.minuttreker.app.HistoryCheck",
                    str(DATA / "last_history.json"), uid, str(tmp / "out.tsv")], check=True)

    java_rows, java_artists = {}, set()
    lines = (tmp / "out.tsv").read_text(encoding="utf-8").splitlines()
    days, missing = (int(x) for x in lines[0].split("\t")[1:])
    for line in lines[1:]:
        f = line.split("\t")
        if f[0] == "ART":
            java_artists.add(f[1])
            continue
        java_rows[(f[0], f[1], f[2], int(f[3]))] = (f[4], f[5], float(f[6]), f[7])

    db = sqlite3.connect(DATA / "minuttreker.db")
    py_rows = {(d, t, c, s): (title, artist, dur, cover) for d, t, c, s, title, artist, dur, cover in db.execute(
        "SELECT day, track_id, context, seq, title, artist, duration_s, cover FROM account_plays WHERE account_uid = ?",
        (uid,))}
    py_artists = {name for (name,) in db.execute("SELECT name FROM artists")}

    problems = []
    if set(java_rows) != set(py_rows):
        problems.append(f"ключи: только в Java {len(set(java_rows) - set(py_rows))}, только в Python {len(set(py_rows) - set(java_rows))}")
    filled = 0
    for key, (title, artist, dur, cover) in java_rows.items():
        if not title:
            continue  # нет полной модели — в приложении дозаполнится через /tracks
        filled += 1
        exp = py_rows.get(key)
        if exp and (title, artist, round(dur, 3), cover) != (exp[0], exp[1], round(exp[2], 3), exp[3]):
            problems.append(f"{key}: Java {(title, artist, dur, cover)} != Python {exp}")
    if not java_artists <= py_artists:
        problems.append(f"исполнители с обложкой только в Java: {sorted(java_artists - py_artists)[:5]}")
    print(f"дней {days}, строк Java {len(java_rows)} / Python {len(py_rows)}, с полной моделью {filled}, "
          f"без модели {missing}, расхождений {len(problems)}")
    for p in problems[:10]:
        print("  ", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
