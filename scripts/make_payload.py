"""把绿色版目录打成安装器要用的 payload.zip。

用法：
    python scripts\\make_payload.py                    用 .tmp\\stage_lite\\歌曲补全-无音源版
    python scripts\\make_payload.py --stage <目录>      指定别的目录
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STAGE = ROOT / ".tmp" / "stage_lite" / "歌曲补全-无音源版"
PAYLOAD = ROOT / "installer" / "payload.zip"


def build(stage: Path, out: Path) -> Path:
    if not stage.is_dir():
        raise SystemExit(f"找不到绿色版目录：{stage}")
    exe = stage / "歌曲补全.exe"
    if not exe.is_file():
        raise SystemExit(f"目录里没有 歌曲补全.exe：{stage}")

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()

    source = stage.parent
    print(f"打包 {stage} → {out}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in sorted(stage.rglob("*")):
            if path.is_dir():
                continue
            # 目录结构保留在 zip 里，解压时按相对路径铺开
            arcname = path.relative_to(source).as_posix()
            bundle.write(path, arcname)

    raw = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
    print(f"原目录 {raw / 1024 / 1024:.1f} MB → 压缩包 {out.stat().st_size / 1024 / 1024:.1f} MB")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default=str(DEFAULT_STAGE))
    parser.add_argument("--out", default=str(PAYLOAD))
    args = parser.parse_args()
    build(Path(args.stage), Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
