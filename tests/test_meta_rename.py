"""歌名/歌手写入 + 文件名只留歌名 + 时长对不上要打标记。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.batch import apply_pending, chosen_meta, rename_to_title, safe_name, sync_after_rename
from app.core.models import MATCH_CHOSEN, Track
from app.core.online import SongHit
from app.core.tagger import guessed_format, read_lyrics_text, read_snapshot, write_tags

WORK = ROOT / ".tmp" / "meta_test"


def fresh() -> None:
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)


def sample(name: str) -> Path:
    src = SAMPLES_DIR / name
    dst = WORK / name
    shutil.copy2(src, dst)
    return dst


def case_write_title_artist() -> None:
    print("== 歌名/歌手写进标签 ==")
    for name in ("01-test.mp3", "02-test.flac", "03-test.m4a"):
        path = sample(name)
        write_tags(path, lyrics="[00:01.00]第一行", title="正确的歌名", artist="正确的歌手")
        snap = read_snapshot(path)
        assert snap.title == "正确的歌名", (name, snap.title)
        assert snap.artist == "正确的歌手", (name, snap.artist)
        assert snap.has_lyrics, name
        print(f"  {name:14s} 格式={guessed_format(path):5s} 歌名={snap.title} 歌手={snap.artist}")


def case_safe_name() -> None:
    print("== 文件名合法化 ==")
    cases = {
        "a/b:c*d?": "a_b_c_d_",
        "  歌名  ": "歌名",
        "结尾有点...": "结尾有点",
        "": "未命名",
    }
    for raw, want in cases.items():
        got = safe_name(raw)
        assert got == want, (raw, got, want)
        print(f"  {raw!r:14s} -> {got!r}")


def case_chosen_meta() -> None:
    print("== 写入用的是候选信息，不是文件自带 ==")
    track = Track(path=WORK / "x.mp3", title="文件里的歌名", artist="文件里的歌手")
    track.chosen = SongHit(title="候选歌名", artist="候选歌手", album="", duration=200.0,
                           artwork="", platform="netease", plugin="netease")
    title, artist = chosen_meta(track)
    assert (title, artist) == ("候选歌名", "候选歌手"), (title, artist)
    print(f"  文件里={track.title}/{track.artist}  候选={title}/{artist}")

    # 没有选中候选时，回退用它自己的歌名歌手 —— 否则音乐软件里还是「未知歌手」
    blank = Track(path=WORK / "y.mp3", title="文件里的歌名", artist="文件里的歌手")
    assert chosen_meta(blank) == ("文件里的歌名", "文件里的歌手")
    print("  没有选中候选时用文件里的歌名歌手，不留空")

    empty = Track(path=WORK / "z.mp3")
    assert chosen_meta(empty) == (None, None)
    print("  两者都空时返回 (None, None)，不写空标签")


def case_rename() -> None:
    print("== 写完后文件名只留歌名 ==")
    src = sample("01-test.mp3")
    track = Track(path=src, title="测试歌曲一", artist="鲸鱼娘")
    track.chosen = SongHit(title="晴天", artist="周杰伦", album="叶惠美", duration=269.0,
                           artwork="", platform="qq", plugin="qq")
    track.match_state = MATCH_CHOSEN
    track.lyrics = "[00:01.00]第一行\n[00:05.00]第二行"

    res = apply_pending([track])
    assert res.success == 1, res.messages
    target = track.target_path
    assert target.name == "晴天.mp3", target.name
    assert not src.exists(), "旧文件名应该已经不在了"
    snap = read_snapshot(target)
    assert snap.title == "晴天", snap.title
    assert snap.artist == "周杰伦", snap.artist
    assert snap.has_lyrics
    assert "第一行" in read_lyrics_text(target)
    print(f"  写入后: {target.name}  歌名={snap.title} 歌手={snap.artist} 歌词={snap.has_lyrics}")

    # 同名文件已存在时不能覆盖
    other = WORK / "已存在.mp3"
    shutil.copy2(target, other)
    keep = target.read_bytes()
    again = rename_to_title(track, target, "已存在")
    assert again != other, "不该覆盖已存在的同名文件"
    assert other.read_bytes() == keep
    assert again.name.startswith("已存在 ("), again.name
    print(f"  同名冲突时改叫: {again.name}")


def case_rename_syncs_output() -> None:
    print("== 复制模式下改名要同步落点 ==")
    old = WORK / "原名.flac"
    new = WORK / "新名.flac"
    track = Track(path=WORK / "src.flac", out_path=old)
    track.copy_mode = True
    sync_after_rename(track, old, new)
    assert track.out_path == new, track.out_path
    print(f"  out_path 跟着改到 {track.out_path.name}")


def case_flag() -> None:
    print("== 时长全对不上时打标记 ==")
    t = Track(path=WORK / "z.mp3", title="王欣宇", artist="告白", duration=249.0)
    t.match_state = "无结果"
    t.match_note = "没有时长相近的结果（已排除 12 条）"
    t.duration_mismatch = True
    warned = t.warning_list()
    assert warned, "应该至少有一条警告"
    text = " ".join(x[1] for x in warned)
    assert "时长" in text, text
    print(f"  警告: {text[:60]}…")

    t2 = Track(path=WORK / "z2.mp3", title="晴天", artist="周杰伦", duration=269.0)
    t2.match_state = "无结果"
    t2.match_note = "没有足够相近的结果"
    t2.duration_mismatch = False
    text2 = " ".join(x[1] for x in t2.warning_list())
    assert "正反两种" not in text2, text2
    print("  正常无结果时不提时长对不上")


def main() -> int:
    fresh()
    case_safe_name()
    case_write_title_artist()
    case_chosen_meta()
    case_rename()
    case_rename_syncs_output()
    case_flag()
    print("\n== 歌名歌手写入 / 改名 / 标记 全部通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
