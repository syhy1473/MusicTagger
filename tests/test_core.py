"""核心自测：三种格式的标签读写、LRC 处理。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.lyrics import (  # noqa: E402
    is_lrc,
    lyrics_line_count,
    normalize_lrc,
    parse_lrc,
    tidy_lyrics,
)
from app.core.tagger import (  # noqa: E402
    extract_cover_bytes,
    find_cover_in_folder,
    read_snapshot,
    write_tags,
)

SAMPLES = SAMPLES_DIR
WORK = ROOT / ".tmp" / "core_test"

SAMPLE_LRC = """[ti:测试]
[ar:鲸鱼娘]
[00:12.50]第一行歌词
[00:08.20]第二行歌词
[00:08.20]第二行歌词
[00:15.00]第三行歌词
"""


def make_cover() -> bytes:
    from PIL import Image
    import io

    img = Image.new("RGB", (300, 300), (30, 120, 200))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def main() -> int:
    failures = []

    # ---- LRC
    assert is_lrc(SAMPLE_LRC)
    entries, _ = parse_lrc(SAMPLE_LRC)
    assert entries[0][0] == 8200, entries[0]
    normalized = normalize_lrc(SAMPLE_LRC)
    assert normalized.count("[00:08.20]") == 1, "去重失败"
    assert normalized.index("[00:08.20]") < normalized.index("[00:12.50]"), "排序失败"
    assert lyrics_line_count(SAMPLE_LRC) == 4, lyrics_line_count(SAMPLE_LRC)
    print(f"[OK] LRC 解析/规范化：{len(entries)} 条，{lyrics_line_count(SAMPLE_LRC)} 行")
    print(f"     文本模式：{tidy_lyrics(SAMPLE_LRC, 'text')!r}")

    # ---- 标签写入
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    cover = make_cover()
    print(f"[OK] 测试封面：{len(cover)} 字节")

    for name in ("01-test.mp3", "02-test.flac", "03-test.m4a"):
        src = SAMPLES / name
        if not src.is_file():
            failures.append(f"缺少样本 {src}")
            continue
        dst = WORK / name
        shutil.copy2(src, dst)

        write_tags(dst, SAMPLE_LRC, (cover, "image/jpeg"))
        snap = read_snapshot(dst)
        found = extract_cover_bytes(dst)

        ok = (
            snap.has_lyrics
            and snap.has_cover
            and found is not None
            and len(found[0]) > 1000
            and (found[1] or "").startswith("image/")
        )
        mark = "OK" if ok else "FAIL"
        print(
            f"[{mark}] {name:14s} 歌词={snap.has_lyrics} 封面={snap.has_cover} "
            f"封面={len(found[0]) if found else 0}B {found[1] if found else ''}"
        )
        if not ok:
            failures.append(name)

    # ---- 歌词可读回
    from app.core.tagger import read_lyrics_text

    for name in ("01-test.mp3", "02-test.flac", "03-test.m4a"):
        dst = WORK / name
        if not dst.is_file():
            continue
        text = read_lyrics_text(dst)
        same = "[00:08.20]第二行歌词" in text
        print(f"[{'OK' if same else 'FAIL'}] {name:14s} 回读歌词 {len(text)} 字")
        if not same:
            failures.append(f"{name} 歌词回读")

    print()
    if failures:
        print("失败：", failures)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
