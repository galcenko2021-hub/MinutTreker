"""Сверяет Java-порт статистики (Stats.java) с Python-версией на случайных данных.

Запуск: .venv/Scripts/python.exe android/test/check_stats.py
"""

import json
import random
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from minuttreker.backend import stats_payload  # noqa: E402
from minuttreker.storage import Storage, _norm  # noqa: E402

JAVA_HOME = Path(r"C:\Program Files\Android\openjdk\jdk-21.0.8")
SRC = ROOT / "android" / "src" / "com" / "minuttreker" / "app"
TEST = ROOT / "android" / "test" / "com" / "minuttreker" / "app"

POOL = [("Кукла колдуна", "Король и Шут"), ("Мой рок-н-ролл (Remix)", "Би-2, Чичерина"), ("Numb", "Linkin Park"),
        ("We Are Mirage", "Eric Prydz, Empire Of The Sun"), ("Группа крови", "Кино"), ("Spit It Out", "Slipknot"),
        ("You're a Woman", "Bad Boys Blue"), ("Stayin’ Alive (Serban Mix)", "Bee Gees")]


def close(a, b, path="") -> list[str]:
    if isinstance(a, float) or isinstance(b, float):
        return [] if abs(float(a) - float(b)) < 1e-6 else [f"{path}: {a} != {b}"]
    if isinstance(a, dict) and isinstance(b, dict):
        if list(a) != list(b):
            return [f"{path}: ключи {list(a)} != {list(b)}"]
        return [m for k in a for m in close(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: длина {len(a)} != {len(b)}"]
        return [m for i, (x, y) in enumerate(zip(a, b)) for m in close(x, y, f"{path}[{i}]")]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def main() -> int:
    random.seed(11)
    tmp = Path(tempfile.mkdtemp(prefix="mt_java_check_"))
    st = Storage(tmp / "t.db")
    st.account_uid = "u1"
    today = date.today()
    lines = []
    d = today - timedelta(days=50)
    while d <= today:
        for _ in range(random.randint(0, 3)):
            t = datetime(d.year, d.month, d.day, random.randint(0, 23), random.randint(0, 59)).timestamp()
            for _ in range(random.randint(1, 6)):
                # Каждый пятый отрезок — без названия, как учёт по звуку на телефоне.
                title, artist = random.choice(POOL) if random.random() > 0.2 else ("", "")
                dur = random.choice([10, 25, 31, 150, 240, 3700])  # короткие, обычные и через границу часа
                seg, play = st.begin_segment(t, title, artist, "")
                st.extend_segment(seg, t + dur)
                lines.append(f"S\t{play}\t{t}\t{t + dur}\t{title}\t{artist}")
                t += dur + random.randint(0, 30)
        rows = []
        for i in range(random.randint(0, 8)):
            title, artist = random.choice(POOL)
            rows.append({"account_uid": "u1", "day": d.isoformat(), "track_id": str(i), "context": "wave",
                         "seq": 0, "title": title, "artist": artist, "duration_s": random.randint(120, 300),
                         "cover": f"avatars.yandex.net/{abs(hash(title)) % 1000}/%%"})
        st.add_account_plays(rows)
        for r in rows:
            lines.append(f"P\t{r['day']}\t{r['title']}\t{r['artist']}\t{r['duration_s']}")
        d += timedelta(days=1)
    st.add_artist_covers([("Кино", "avatars.yandex.net/kino/%%", True), ("Slipknot", "avatars.yandex.net/sk/%%", False)])
    covers, artist_covers = st._cover_maps()
    lines += [f"C\t{k}\t{v}" for k, v in covers.items()] + [f"A\t{k}\t{v}" for k, v in artist_covers.items()]
    (tmp / "data.tsv").write_text("\n".join(lines), encoding="utf-8")

    now_hour = datetime.now().hour
    queries = [(p, a, today) for p in ("day", "week", "month")
               for a in (None, today, today - timedelta(days=1), today - timedelta(days=9), today - timedelta(days=40))]
    (tmp / "queries.tsv").write_text(
        "\n".join(f"{p}\t{a.isoformat() if a else ''}\t{t.isoformat()}\t{now_hour}" for p, a, t in queries),
        encoding="utf-8")
    expected = [stats_payload(st, p, a, t) for p, a, t in queries]

    classes = tmp / "classes"
    javac = [str(JAVA_HOME / "bin" / "javac.exe"), "-encoding", "UTF-8", "-d", str(classes),
             str(SRC / "Json.java"), str(SRC / "Stats.java"), str(TEST / "StatsCheck.java")]
    subprocess.run(javac, check=True)
    subprocess.run([str(JAVA_HOME / "bin" / "java.exe"), "-cp", str(classes), "com.minuttreker.app.StatsCheck",
                    str(tmp / "data.tsv"), str(tmp / "queries.tsv"), str(tmp / "out.txt")], check=True)
    out = (tmp / "out.txt").read_text(encoding="utf-8").splitlines()

    problems = []
    for (p, a, _), exp, got in zip(queries, expected, out):
        diff = close(exp, json.loads(got))
        problems += [f"{p} {a}: {m}" for m in diff]
        if diff:  # для разбора: топ треков в обеих версиях
            print(f"{p} {a} Python:", [(t["name"], round(t["min"], 3)) for t in exp["tracks"]])
            print(f"{p} {a} Java:  ", [(t["name"], round(t["min"], 3)) for t in json.loads(got)["tracks"]])
    norm_java = out[-1].split("\t", 1)[1]
    if norm_java != _norm("Кино [Live] — Группа крови (Remix)"):
        problems.append(f"norm: {norm_java!r}")
    print(f"запросов: {len(queries)}, расхождений: {len(problems)}")
    for m in problems[:20]:
        print("  ", m)
    st.close()
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
