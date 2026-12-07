"""重复写入保护的自测：写过一次、内容没改，就不该再写第二次。"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.batch import apply_pending, refresh_tag_state  # noqa: E402
from app.core.models import Track  # noqa: E402
from app.core.tagger import read_snapshot, write_tags  # noqa: E402

SAMPLES = SAMPLES_DIR
WORK = ROOT / ".tmp" / "repeat_test"

LYRIC = "[00:01.00]第一行\n[00:03.00]第二行"


def _fresh(name: str) -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    src = SAMPLES / name
    dest = WORK / name
    if dest.exists():
        dest.unlink()
    shutil.copy2(src, dest)
    return dest


def case_signature() -> None:
    path = _fresh("01-test.mp3")
    track = Track(path=path)
    track.lyrics = LYRIC
    track.title = "歌名"
    track.artist = "歌手"
    first = track.payload_signature()
    assert track.written_sig == ""
    assert not track.unchanged_since_write
    track.mark_written()
    assert track.unchanged_since_write
    assert track.payload_signature() == first
    # 换歌词 -> 不再是「没改」
    track.lyrics = LYRIC + "\n[00:05.00]第三行"
    assert not track.unchanged_since_write
    print("[OK] 指纹：同一内容算「没改」，改了歌词就算改过")


def case_apply_skips() -> None:
    path = _fresh("02-test.flac")
    track = Track(path=path)
    track.lyrics = LYRIC
    snap = read_snapshot(path)
    track.has_lyrics = snap.has_lyrics

    first = apply_pending([track])
    assert first.success == 1 and first.skipped == 0, (first.success, first.skipped)
    assert track.written_sig, "写完应当记下指纹"
    mtime = path.stat().st_mtime
    size = path.stat().st_size

    time.sleep(0.05)
    second = apply_pending([track])
    assert second.success == 0 and second.skipped == 1, (second.success, second.skipped)
    assert path.stat().st_mtime == mtime, "文件不该被再次改写"
    assert path.stat().st_size == size
    print(f"[OK] 第二次写入被跳过：成功 {second.success}，跳过 {second.skipped}")

    # 改了歌词之后可以再写
    track.lyrics = LYRIC + "\n[00:05.00]第三行"
    third = apply_pending([track])
    assert third.success == 1, third.success
    from app.core.tagger import read_lyrics_text

    # 写完会把文件改成「歌名」，所以要跟着 track.path 走，不能用旧路径
    text = read_lyrics_text(track.path)
    assert "第三行" in text, text
    print("[OK] 内容改了之后能正常重写")


def case_same_hit() -> None:
    class FakeHit:
        title = "歌名"
        artist = "歌手"
        album = "专辑"
        platform = "netease"
        duration = 200.0
        artwork = ""
        raw = {}

    path = _fresh("03-test.m4a")
    track = Track(path=path)
    hit = FakeHit()
    track.chosen = hit
    track.lyrics = LYRIC
    track.mark_written()
    assert track.same_as_written(hit), "同一条结果不该被当成新内容"

    class OtherHit(FakeHit):
        album = "别的专辑"

    assert not track.same_as_written(OtherHit()), "换了专辑应当算新内容"
    print("[OK] 同一条候选不会被重复采纳，换一条才算新内容")


def case_session_roundtrip() -> None:
    import os

    os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "repeat_data")
    from app.core.session import dict_to_track, track_to_dict

    path = _fresh("01-test.mp3")
    track = Track(path=path)
    track.lyrics = LYRIC
    track.mark_written()
    data = track_to_dict(track)
    back = dict_to_track(data)
    assert back is not None
    assert back.written_sig, "会话里应当记住「已经写过」"
    assert back.unchanged_since_write, "从会话恢复后仍应记得已经写过"
    print("[OK] 会话保存/恢复带回写入记录，重开软件也不会重复写")


def main() -> int:
    case_signature()
    case_apply_skips()
    case_same_hit()
    case_session_roundtrip()
    print("== 重复写入保护测试 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
