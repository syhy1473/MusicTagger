"""打包：输出到 .tmp\stage，产物再压缩成 dist 下的 zip。

用法：
    python scripts\build_stage.py          打包带内置音源的完整版
    python scripts\build_stage.py --lite   打包不带音源的分离版（首次运行自行导入）
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "FullMusicTagger"
LITE = "--lite" in sys.argv
DISPLAY_NAME = "歌曲补全-无音源版" if LITE else "歌曲补全"
STAGE = ROOT / ".tmp" / ("stage_lite" if LITE else "stage")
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
data_entries = [
    f"{bridge / 'node_bridge.js'}{sep}app/providers",
    f"{node_modules}{sep}app/providers/node_modules",
    f"{bridge / 'package.json'}{sep}app/providers",
]
if LITE:
    # 分离版不带任何音源插件，只把图标塞进 assets/
    lite_assets = ROOT / ".tmp" / "lite_assets"
    if lite_assets.exists():
        shutil.rmtree(lite_assets)
    lite_assets.mkdir(parents=True)
    for icon in ("icon.ico", "icon.png"):
        src_icon = ROOT / "assets" / icon
        if src_icon.is_file():
            shutil.copy2(src_icon, lite_assets / icon)
    data_entries.insert(0, f"{lite_assets}{sep}assets")
else:
    data_entries.insert(0, f"{ROOT / 'assets'}{sep}assets")
for entry in data_entries:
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
    exe.rename(final / "歌曲补全.exe")

if LITE:
    # 标记文件：程序靠它把数据目录换成 FullMusicTagger-Lite，
    # 免得读到用户机器上先前装过的插件，看上去像「这一版还带音源」。
    (final / "lite.marker").write_text("lite\n", encoding="utf-8")

# 同步到 dist（dist 里留着的是给人双击的成品目录）
DIST.mkdir(parents=True, exist_ok=True)
dist_dir = DIST / DISPLAY_NAME
if dist_dir.exists():
    shutil.rmtree(dist_dir)
shutil.copytree(final, dist_dir)

total = sum(f.stat().st_size for f in final.rglob("*") if f.is_file())
print(f"完成：{dist_dir / '歌曲补全.exe'}")
print(f"大小：{total / 1024 / 1024:.1f} MB")

zip_base = DIST / f"{DISPLAY_NAME}-v1.0"
zip_path = DIST / f"{DISPLAY_NAME}-v1.0.zip"
if zip_path.exists():
    zip_path.unlink()
print("压缩中…")
shutil.make_archive(str(zip_base), "zip", root_dir=str(STAGE), base_dir=DISPLAY_NAME)
print(f"zip：{zip_path}  {zip_path.stat().st_size / 1024 / 1024:.1f} MB")
