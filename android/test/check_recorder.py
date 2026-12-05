"""Проверка переходов: нет метаданных, два источника, пауза."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JAVA = Path(r"C:\Program Files\Android\openjdk\jdk-21.0.8\bin")
SRC = ROOT / "android/src/com/minuttreker/app"
with tempfile.TemporaryDirectory(prefix="mt_recorder_") as tmp:
    subprocess.run([str(JAVA / "javac.exe"), "-encoding", "UTF-8", "-d", tmp,
                    str(SRC / "Recorder.java"), str(SRC / "RecordingCoordinator.java"),
                    str(ROOT / "android/test/com/minuttreker/app/RecorderCheck.java")], check=True)
    subprocess.run([str(JAVA / "java.exe"), "-cp", tmp, "com.minuttreker.app.RecorderCheck"], check=True)
