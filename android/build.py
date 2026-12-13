"""Сборка MinutTreker.apk без Gradle и Android Studio: aapt2 → javac → d8 → zipalign → apksigner.

Запуск: .venv/Scripts/python.exe android/build.py
Нужны Android SDK (platforms/android-36, build-tools/36.1.0) и JDK 17+.
Сборка идёт в папке без кириллицы в пути: инструменты Android не всегда понимают «Проекты».
"""

import os
import secrets
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SDK = Path(os.environ.get("ANDROID_SDK_ROOT") or (Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk"))
BUILD_TOOLS = SDK / "build-tools" / "36.1.0"
ANDROID_JAR = SDK / "platforms" / "android-36" / "android.jar"
JAVA_HOME = Path(os.environ.get("JAVA_HOME") or r"C:\Program Files\Android\openjdk\jdk-21.0.8")
BUILD = Path(os.environ["LOCALAPPDATA"]) / "MinutTrekerBuild"
# Ключ подписи: обновления ставятся поверх, только если подписаны тем же ключом — не терять.
KEYSTORE_DIR = HERE / "keystore"
VERSION_CODE, VERSION_NAME = 10, "1.9"
OUT = ROOT / "dist" / "MinutTreker-Android.apk"

JAVA = JAVA_HOME / "bin" / "java.exe"
ENV = dict(os.environ, JAVA_HOME=str(JAVA_HOME))


def run(*cmd) -> None:
    subprocess.run([str(c) for c in cmd], check=True, env=ENV)


def keystore() -> tuple[Path, Path]:
    """Ключ подписи в android/keystore; при первой сборке создаётся со случайным паролем."""
    ks, pw = KEYSTORE_DIR / "minuttreker.jks", KEYSTORE_DIR / "password.txt"
    if not ks.exists():
        KEYSTORE_DIR.mkdir(exist_ok=True)
        password = secrets.token_urlsafe(18)
        pw.write_text(password, encoding="ascii")
        tmp = BUILD / "new.jks"
        run(JAVA_HOME / "bin" / "keytool.exe", "-genkeypair", "-keystore", tmp, "-alias", "minuttreker",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "36500", "-storepass", password,
            "-keypass", password, "-dname", "CN=MinutTreker")
        shutil.copy(tmp, ks)
    shutil.copy(ks, BUILD / "sign.jks")
    shutil.copy(pw, BUILD / "sign.txt")
    return BUILD / "sign.jks", BUILD / "sign.txt"


def main() -> int:
    shutil.rmtree(BUILD, ignore_errors=True)
    shutil.copytree(HERE / "res", BUILD / "res")
    shutil.copytree(HERE / "src", BUILD / "src")
    shutil.copy(HERE / "AndroidManifest.xml", BUILD / "AndroidManifest.xml")
    (BUILD / "assets" / "web").mkdir(parents=True)
    for name in ("phone.html", "common.js", "favicon.svg"):  # тот же интерфейс, что на ПК
        shutil.copy(ROOT / "web" / name, BUILD / "assets" / "web" / name)

    aapt2 = BUILD_TOOLS / "aapt2.exe"
    run(aapt2, "compile", "--dir", BUILD / "res", "-o", BUILD / "res.zip")
    run(aapt2, "link", "-o", BUILD / "base.apk", "-I", ANDROID_JAR, "--manifest", BUILD / "AndroidManifest.xml",
        "--min-sdk-version", "26", "--target-sdk-version", "34",
        "--version-code", VERSION_CODE, "--version-name", VERSION_NAME,
        "-A", BUILD / "assets", "--java", BUILD / "gen", BUILD / "res.zip")

    sources = sorted((BUILD / "src").rglob("*.java")) + sorted((BUILD / "gen").rglob("*.java"))
    # java.* — из JDK (--release 8), android.* — из android.jar; лямбды под Android переписывает d8.
    run(JAVA_HOME / "bin" / "javac.exe", "-encoding", "UTF-8", "--release", "8", "-Xlint:-options",
        "-classpath", ANDROID_JAR, "-d", BUILD / "classes", *sources)
    classes = sorted((BUILD / "classes").rglob("*.class"))
    (BUILD / "dex").mkdir()
    run(JAVA, "-cp", BUILD_TOOLS / "lib" / "d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "26",
        "--lib", ANDROID_JAR, "--output", BUILD / "dex", *classes)

    # Собираем архив заново (а не дописываем в него): иначе zipalign ругается на заголовки.
    with zipfile.ZipFile(BUILD / "base.apk") as src, zipfile.ZipFile(BUILD / "unsigned.apk", "w") as dst:
        for info in src.infolist():
            entry = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            entry.compress_type = info.compress_type  # resources.arsc должен остаться несжатым
            dst.writestr(entry, src.read(info))
        entry = zipfile.ZipInfo("classes.dex")
        entry.compress_type = zipfile.ZIP_DEFLATED
        dst.writestr(entry, (BUILD / "dex" / "classes.dex").read_bytes())
    run(BUILD_TOOLS / "zipalign.exe", "-p", "-f", "4", BUILD / "unsigned.apk", BUILD / "aligned.apk")

    ks, pw = keystore()
    apksigner = BUILD_TOOLS / "lib" / "apksigner.jar"
    run(JAVA, "-jar", apksigner, "sign", "--ks", ks, "--ks-pass", f"file:{pw}",
        "--out", BUILD / "MinutTreker.apk", BUILD / "aligned.apk")
    run(JAVA, "-jar", apksigner, "verify", "--verbose", BUILD / "MinutTreker.apk")

    OUT.parent.mkdir(exist_ok=True)
    shutil.copy(BUILD / "MinutTreker.apk", OUT)
    print(f"Готово: {OUT} ({OUT.stat().st_size // 1024} КБ)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
