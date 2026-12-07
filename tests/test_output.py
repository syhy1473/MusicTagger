"""输出目录 + 时长过滤的测试。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.batch import (  # noqa: E402
    apply_pending,
    clear_outputs,
    materialize_target,
    plan_outputs,
)
from app.core.models import Track  # noqa: E402
from app.core.online import (  # noqa: E402
    DURATION_REJECT,
    DURATION_UNKNOWN_FACTOR,
    SongHit,
    duration_factor,
    duration_reject,
    score_hit,
)

WORK = ROOT / ".tmp" / "out_test"
SAMPLES = SAMPLES_DIR


def _fresh(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)


def test_duration() -> None:
    # ≤3 秒完全一致
    assert duration_factor(200, 201) == 1.0
    # 差 60 秒明显打折
    f60 = duration_factor(200, 260)
    assert 0.3 < f60 < 0.7, f60
    # 差 200 秒压到最低
    assert abs(duration_factor(200, 400) - 0.12) < 1e-6
    # 任一侧为 0（音源没给时长）不按差值惩罚
    assert duration_factor(0, 200) == 1.0
    assert duration_factor(200, 0) == DURATION_UNKNOWN_FACTOR

    # 默认容差下：几分钟的歌允许几十秒误差，但不会放到 90 秒那么松
    assert not duration_reject(240, 240 - 60)   # 差 60 秒，仍在 4 分钟曲的容差内
    assert duration_reject(240, 240 - 85)       # 差 85 秒，超出 72 秒容差
    assert duration_reject(240, 60)
    assert not duration_reject(0, 60)          # 本地没时长就不排除
    # 长曲（5 分钟以上）用满默认 90 秒
    assert not duration_reject(400, 400 - 90)
    # 容差可调
    assert not duration_reject(240, 60, tolerance=300)
    # 短片段在默认容差下按比例收紧：3 秒 vs 83 秒必须排除
    assert duration_reject(3, 83)
    assert not duration_reject(3, 12)
    # 但用户主动放宽容差后不再收紧
    assert not duration_reject(3, 83, tolerance=300)
    print("  时长系数/排除 OK")


def test_score_with_duration() -> None:
    title, artist = "晴天", "周杰伦"
    good = SongHit("晴天", "周杰伦", "叶惠美", 269, "", "qq", "qq")
    bad = SongHit("晴天", "周杰伦", "叶惠美", 65, "", "qq", "qq")
    s_good = score_hit(good, title, artist, 269)
    s_bad = score_hit(bad, title, artist, 269)
    assert s_good > s_bad, (s_good, s_bad)
    print(f"  时长参与打分 OK（{s_good:.3f} > {s_bad:.3f}）")


def test_plan_and_copy() -> None:
    _fresh(WORK)
    src = WORK / "src"
    (src / "周杰伦").mkdir(parents=True)
    out = WORK / "out"

    a = src / "01-test.mp3"
    b = src / "周杰伦" / "02-test.flac"
    shutil.copy2(SAMPLES / "01-test.mp3", a)
    shutil.copy2(SAMPLES / "02-test.flac", b)

    t1 = Track(path=a)
    t1.source_root = src
    t2 = Track(path=b)
    t2.source_root = src
    tracks = [t1, t2]

    plan_outputs(tracks, out)
    assert t1.out_path == out / "01-test.mp3", t1.out_path
    assert t2.out_path == out / "周杰伦" / "02-test.flac", t2.out_path
    assert t1.is_copy and t2.is_copy

    # 真正复制 + 写入
    target = materialize_target(t1)
    assert target == t1.out_path and target.is_file()
    assert a.is_file(), "源文件必须还在"
    # 源文件不该被改动
    assert a.stat().st_size == (SAMPLES / "01-test.mp3").stat().st_size
    print(f"  输出规划/复制 OK（结构保持：{t2.out_path.relative_to(out)}）")

    # 清空后回到原地
    clear_outputs(tracks)
    assert t1.out_path is None and not t1.is_copy
    assert materialize_target(t1) == a
    print("  清除输出计划 OK")


def test_apply_writes_copy() -> None:
    _fresh(WORK / "apply")
    src = WORK / "apply" / "src"
    src.mkdir(parents=True)
    out = WORK / "apply" / "out"
    sample = src / "01-test.mp3"
    shutil.copy2(SAMPLES / "01-test.mp3", sample)

    from app.core.tagger import read_lyrics_text, read_snapshot

    old_lyric = read_lyrics_text(sample)

    track = Track(path=sample)
    track.source_root = src
    track.lyrics = "[00:01.00]复制模式测试歌词\n[00:05.00]第二行"
    plan_outputs([track], out)

    result = apply_pending([track])
    assert result.success == 1, result.messages
    dest = track.out_path
    assert dest.is_file(), "副本没生成"

    # 源文件必须原样不动
    assert read_lyrics_text(sample) == old_lyric, "源文件的歌词被改动了"
    # 副本里必须是新歌词
    assert "复制模式测试歌词" in read_lyrics_text(dest), "副本里没有写入新歌词"
    assert read_snapshot(dest).has_lyrics
    print(
        f"  写入副本 OK（源文件歌词未变，副本已写入新歌词"
        f" {dest.stat().st_size} 字节）"
    )


def main() -> int:
    assert SAMPLES.is_dir(), f"缺少样本目录 {SAMPLES}"
    test_duration()
    test_score_with_duration()
    test_plan_and_copy()
    test_apply_writes_copy()
    print("== 输出目录 / 时长过滤测试 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
