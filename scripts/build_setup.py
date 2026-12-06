"""把安装程序 + payload 组装成单个 setup exe。

安装程序本身用 PyInstaller 打成 onefile（含 tkinter），
再把 payload.zip 追加到 exe 尾部，最后写 16 字节尾标：
    [8 字节 base 偏移][8 字节 MAGIC]
留出 16 字节给尾标，所以 base 偏移 = 原长度 + 16。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer"
BUILD = ROOT / ".tmp" / "setup_build"
DIST = ROOT / "dist"
MAGIC = b"FMPAYLD1"
SETUP_NAME = "歌曲补全-安装版-v1.0"

def run(cmd: list[str]) -> None:
    print(" ".join(cmd[:6]), "…")
    rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
    if rc != 0:
        raise SystemExit(f"失败 rc={rc}")


def main() -> int:
    payload = INSTALLER / "payload.zip"
    if not payload.is_file():
        raise SystemExit("先跑 scripts\\make_payload.py 生成 installer\\payload.zip")

    BUILD.mkdir(parents=True, exist_ok=True)
    run([
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "歌曲补全-安装程序",
        "--icon", str(ROOT / "assets" / "icon.ico"),
        "--distpath", str(BUILD),
        "--workpath", str(ROOT / "build_setup"),
        "--specpath", str(ROOT / "build_setup"),
        "--exclude-module", "PySide6",
        "--exclude-module", "PIL",
        "--exclude-module", "mutagen",
        str(INSTALLER / "setup_main.py"),
    ])

    stub = BUILD / "歌曲补全-安装程序.exe"
    if not stub.is_file():
        raise SystemExit("没打出安装程序 stub")

    DIST.mkdir(parents=True, exist_ok=True)
    out = DIST / f"{SETUP_NAME}.exe"
    if out.exists():
        out.unlink()

    with open(stub, "rb") as src, open(out, "wb") as dst:
        shutil.copyfileobj(src, dst, length=1 << 20)
        base = dst.tell()                 # 载荷（zip）在这个偏移开始
        with open(payload, "rb") as pay:
            shutil.copyfileobj(pay, dst, length=1 << 20)
        dst.write(base.to_bytes(8, "little") + MAGIC)

    print(f"安装包：{out}  {out.stat().st_size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
