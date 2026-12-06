"""打包：输出到 .tmp\stage，产物再压缩成 dist 下的 zip。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "FullMusicTagger"
DISPLAY_NAME = "全音乐歌词封面助手"
STAGE = ROOT / ".tmp" / "stage"
DIST = ROOT / "dist"

bridge = ROOT / "app" / "providers"
node_modules = bridge / "node_modules"
sep = ";"
cmd = [
    sys.executable, "-m", "PyInstaller",
    "--noconfirm", "--clean", "--windowed",
    "--name", APP_NAME,
    "--icon", str(ROOT / "assets" / "icon.ico"),
    "--distpath", str(STAGE),
    "--workpath", str(ROOT / "build"),
    "--specpath", str(ROOT / "build"),
    "--collect-submodules", "mutagen",
]
for m in ("id3", "mp3", "mp4", "flac", "ogg", "oggvorbis", "oggopus", "asf", "aiff"):
    cmd += ["--hidden-import", f"mutagen.{m}"]
for m in ("tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
          "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtQuick",
          "PySide6.QtQml", "PySide6.QtDesigner", "PySide6.QtCharts",
          "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtNfc",
          "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql",
          "PySide6.QtTest", "matplotlib", "numpy", "scipy", "pandas"):
    cmd += ["--exclude-module", m]
for entry in (
    f"{ROOT / 'assets'}{sep}assets",
    f"{bridge / 'node_bridge.js'}{sep}app/providers",
    f"{node_modules}{sep}app/providers/node_modules",
    f"{bridge / 'package.json'}{sep}app/providers",
):
    cmd += ["--add-data", entry]
cmd.append(str(ROOT / "main.py"))

print("开始打包…")
rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
if rc != 0:
    raise SystemExit(f"打包失败 rc={rc}")

src = STAGE / APP_NAME
final = STAGE / DISPLAY_NAME
if final.exists():
    shutil.rmtree(final)
src.rename(final)
exe = final / f"{APP_NAME}.exe"
if exe.is_file():
    exe.rename(final / f"{DISPLAY_NAME}.exe")

total = sum(f.stat().st_size for f in final.rglob("*") if f.is_file())
print(f"完成：{final / (DISPLAY_NAME + '.exe')}")
print(f"大小：{total / 1024 / 1024:.1f} MB")

zip_base = DIST / f"{DISPLAY_NAME}-v1.0"
zip_path = DIST / f"{DISPLAY_NAME}-v1.0.zip"
if zip_path.exists():
    zip_path.unlink()
print("压缩中…")
shutil.make_archive(str(zip_base), "zip", root_dir=str(STAGE), base_dir=DISPLAY_NAME)
print(f"zip：{zip_path}  {zip_path.stat().st_size / 1024 / 1024:.1f} MB")
