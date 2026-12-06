"""PyInstaller 打包脚本。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "FullMusicTagger"
DISPLAY_NAME = "全音乐歌词封面助手"


def build() -> int:
    dist = ROOT / "dist"
    build_dir = ROOT / "build"

    # 桥接脚本必须与 exe 一起分发
    bridge_dir = ROOT / "app" / "providers"
    node_modules = bridge_dir / "node_modules"
    if not node_modules.is_dir():
        print("缺少 node_modules，请先在 app/providers 下执行 npm install")
        return 1

    icon = ROOT / "assets" / "icon.ico"

    sep = ";"  # Windows
    add_data = [
        f"{ROOT / 'assets'}{sep}assets",
        f"{bridge_dir / 'node_bridge.js'}{sep}app/providers",
        f"{node_modules}{sep}app/providers/node_modules",
        f"{bridge_dir / 'package.json'}{sep}app/providers",
    ]
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name", APP_NAME,
        "--icon", str(icon),
        "--distpath", str(dist),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        "--collect-submodules", "mutagen",
        "--hidden-import", "mutagen.id3",
        "--hidden-import", "mutagen.mp3",
        "--hidden-import", "mutagen.mp4",
        "--hidden-import", "mutagen.flac",
        "--hidden-import", "mutagen.ogg",
        "--hidden-import", "mutagen.oggvorbis",
        "--hidden-import", "mutagen.oggopus",
        "--hidden-import", "mutagen.asf",
        "--hidden-import", "mutagen.aiff",
        # 排除用不到的大块依赖，减小体积
        "--exclude-module", "tkinter",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.QtMultimedia",
        "--exclude-module", "PySide6.QtQuick",
        "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.QtDesigner",
        "--exclude-module", "PySide6.QtCharts",
        "--exclude-module", "PySide6.QtDataVisualization",
        "--exclude-module", "PySide6.QtBluetooth",
        "--exclude-module", "PySide6.QtNfc",
        "--exclude-module", "PySide6.QtPdf",
        "--exclude-module", "PySide6.QtPdfWidgets",
        "--exclude-module", "PySide6.QtSql",
        "--exclude-module", "PySide6.QtTest",
        "--exclude-module", "matplotlib",
        "--exclude-module", "numpy",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
    ]
    for entry in add_data:
        cmd.extend(["--add-data", entry])
    cmd.append(str(ROOT / "main.py"))

    print("开始打包…")
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode != 0:
        print("打包失败")
        return result.returncode

    src = dist / APP_NAME
    final = dist / DISPLAY_NAME
    if final.exists():
        shutil.rmtree(final)
    src.rename(final)
    exe = final / f"{APP_NAME}.exe"
    target = final / f"{DISPLAY_NAME}.exe"
    if exe.is_file():
        exe.rename(target)
    print(f"完成：{target}")
    total = sum(f.stat().st_size for f in final.rglob("*") if f.is_file())
    print(f"大小：{total / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
