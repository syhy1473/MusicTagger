"""歌名歌手写反了：确认之后要真的对调回来，不能只提示。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.batch import apply_pending, resolve_meta
from app.core.models import Track
from app.core.online import SongHit
from app.core.session import dict_to_track, track_to_dict
from app.core.tagger import read_snapshot, write_tags

WORK = ROOT / ".tmp" / "swap_order_test"


def fresh() -> None:
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)


def sample(name: str) -> Path:
    src = SAMPLES_DIR / name
    dst = WORK / name
    shutil.copy2(src, dst)
    return dst


def case_confirmed_swap() -> None:
    print("== 确认顺序反了：写入时自动对调 ==")
    track = Track(path=WORK / "告白 - 王欣宇.mp3")
    track.title, track.artist = "王欣宇", "告白"     # 标签是反的
    track.swapped_order = True                       # 反序才搜得到，已实证

    title, artist = resolve_meta(track)
    assert (title, artist) == ("告白", "王欣宇"), (title, artist)
    assert (track.title, track.artist) == ("告白", "王欣宇")
    assert track.order_fixed, "纠正之后要留下标记"
    assert not track.swapped_order, "标记要清掉，否则每调一次就翻一次"
    print(f"  写入用: 歌名={title} 歌手={artist}")


def case_idempotent() -> None:
    print("== 反复取 meta 不会来回翻 ==")
    track = Track(path=WORK / "x.mp3")
    track.title, track.artist = "王欣宇", "告白"
    track.swapped_order = True
    for _ in range(5):
        resolve_meta(track)
    assert (track.title, track.artist) == ("告白", "王欣宇"), (track.title, track.artist)
    print("  连调 5 次仍是 歌名=告白 歌手=王欣宇")


def case_filename_not_evidence() -> None:
    print("== 没确认过就不动，不拿文件名当证据 ==")
    track = Track(path=WORK / "告白 - 王欣宇.mp3")
    track.title, track.artist = "王欣宇", "告白"
    # 没有 swapped_order：文件名虽然正好相反，也一律不改
    title, artist = resolve_meta(track)
    assert (title, artist) == ("王欣宇", "告白"), (title, artist)
    assert not track.order_fixed
    print("  未确认 -> 保持原样，交给用户点 ⇄")


def case_normal_untouched() -> None:
    print("== 正常顺序不受影响 ==")
    track = Track(path=WORK / "告白 - 王欣宇.mp3")
    track.title, track.artist = "告白", "王欣宇"
    assert resolve_meta(track) == ("告白", "王欣宇")
    assert not track.order_fixed
    print("  正常顺序原样写出")


def case_chosen_wins() -> None:
    print("== 有选中候选时以候选为准 ==")
    track = Track(path=WORK / "whatever.mp3")
    track.title, track.artist = "王欣宇", "告白"
    track.swapped_order = True
    track.chosen = SongHit(title="告白", artist="王欣宇", album="告白", duration=249.0,
                           artwork="", platform="netease", plugin="netease")
    assert resolve_meta(track) == ("告白", "王欣宇")
    print("  候选歌名歌手优先")


def case_missing_field() -> None:
    print("== 缺字段不崩 ==")
    track = Track(path=WORK / "only-artist.mp3")
    track.artist = "王欣宇"
    track.swapped_order = True
    assert resolve_meta(track) == (None, "王欣宇"), resolve_meta(track)
    print("  只有歌手时不对调，原样返回")


def case_write_to_file() -> None:
    print("== 端到端：反标签的文件写完之后顺序正确 ==")
    path = sample("01-test.mp3")
    # 先把标签写成反的
    write_tags(path, lyrics=None, cover=None, title="王欣宇", artist="告白")
    snap = read_snapshot(path)
    assert (snap.title, snap.artist) == ("王欣宇", "告白"), snap

    track = Track(path=path, title=snap.title, artist=snap.artist)
    track.swapped_order = True
    track.lyrics = "[00:01.00]第一行"

    res = apply_pending([track])
    assert res.success == 1, res.messages
    final = read_snapshot(track.target_path)
    assert final.title == "告白", final.title
    assert final.artist == "王欣宇", final.artist
    print(f"  文件 {track.target_path.name}: 歌名={final.title} 歌手={final.artist}")


def case_session_roundtrip() -> None:
    print("== 会话存得下 order_fixed ==")
    track = Track(path=WORK / "s.mp3")
    track.title, track.artist = "告白", "王欣宇"
    track.order_fixed = True
    data = track_to_dict(track)
    assert data.get("order_fixed") is True, data.get("order_fixed")
    back = dict_to_track(data)
    assert back.order_fixed is True
    # 老会话里没有这个键，不能崩
    old = dict(data)
    old.pop("order_fixed")
    assert dict_to_track(old).order_fixed is False
    print("  新会话带回标记，老会话缺字段按 False")


def case_warning_text() -> None:
    print("== 警告文案区分「可能反」和「已纠正」 ==")
    unsure = Track(path=WORK / "w1.mp3")
    unsure.title, unsure.artist = "王欣宇", "告白"
    unsure.swapped_order = True
    msgs = [m for _, m in unsure.warning_list()]
    assert any("很可能是反" in m for m in msgs), msgs

    fixed = Track(path=WORK / "w2.mp3")
    fixed.title, fixed.artist = "告白", "王欣宇"
    fixed.order_fixed = True
    msgs = [m for _, m in fixed.warning_list()]
    assert any("已自动对调" in m for m in msgs), msgs
    assert not any("很可能反" in m for m in msgs), msgs
    print("  两种情况文案不同")


def main() -> int:
    fresh()
    try:
        case_confirmed_swap()
        case_idempotent()
        case_filename_not_evidence()
        case_normal_untouched()
        case_chosen_wins()
        case_missing_field()
        case_write_to_file()
        case_session_roundtrip()
        case_warning_text()
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    print()
    print("== 歌名歌手对调修正 全部通过 ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
