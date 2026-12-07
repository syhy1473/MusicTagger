"""复制模式落点测试：模拟「扫描后才勾选复制」，写入必须落到输出目录，源文件不动。"""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))
os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "copy_data")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.batch import materialize_target  # noqa: E402
from app.core.config import save_settings  # noqa: E402
from app.core.tagger import write_tags  # noqa: E402

WORK = ROOT / ".tmp" / "copy_test"
SAMPLES = SAMPLES_DIR


def wait_scan(app, win, rounds: int = 400) -> None:
    for _ in range(rounds):
        app.processEvents()
        worker = getattr(win, "_scan_worker", None)
        if worker is not None and worker.isFinished():
            break
        time.sleep(0.01)
    for _ in range(30):
        app.processEvents()
        time.sleep(0.005)


def test_missing_target_raises() -> None:
    """没有算好落点时，materialize_target 必须报错，不能静默改原文件。"""
    from app.core.models import Track

    t = Track(path=WORK / "src" / "晴天 - 周杰伦.mp3")
    t.copy_mode = True  # 勾了「复制到输出文件夹」，但还没算落点
    assert t.out_path is None
    try:
        materialize_target(t)
    except ValueError as exc:
        assert "输出位置" in str(exc), exc
        print(f"  未规划落点时正确报错：{exc}")
    else:
        raise AssertionError("materialize_target 应该在 out_path 为空时报错")


def test_copy_after_scan() -> None:
    """扫描之后才勾选复制：out_path 要补算，写入落输出目录，源文件不动。"""
    from app.ui.main_window import MainWindow
    from app.ui.theme import DARK_QSS

    src_dir = WORK / "src"
    out_dir = WORK / "out"
    for d in (src_dir, out_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
    song = src_dir / "晴天 - 周杰伦.mp3"
    shutil.copy2(SAMPLES / "01-test.mp3", song)
    before = song.read_bytes()
    from app.core.tagger import read_lyrics_text

    before_src_lyrics = read_lyrics_text(song)

    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)

    win = MainWindow()
    # 先按原地模式扫描
    win.copy_out.blockSignals(True)
    win.copy_out.setChecked(False)
    win.copy_out.blockSignals(False)
    win._add_source(str(src_dir))
    win._start_scan([src_dir])
    wait_scan(app, win)
    assert len(win.tracks) == 1, [t.path.name for t in win.tracks]
    track = win.tracks[0]
    assert track.out_path is None, track.out_path

    # 再切到复制模式
    win.settings.output_dir = str(out_dir)
    save_settings(win.settings)
    win.copy_out.blockSignals(True)
    win.copy_out.setChecked(True)
    win.copy_out.blockSignals(False)
    win._on_copy_mode_changed()
    assert track.out_path is not None, "勾选复制后应该立刻算好落点"
    print(f"  切到复制模式后落点：{track.out_path}")

    # 模拟点击候选后的写入（走 _ensure_output_plan + materialize_target）
    track.out_path = None
    win._ensure_output_plan()
    assert track.out_path is not None, "写入前必须重新规划落点"
    target = materialize_target(track)
    assert target == out_dir / song.name, target
    assert target.is_file(), "副本应该已经复制过去"

    write_tags(target, lyrics="[00:01.00]测试歌词", cover=None)
    assert song.read_bytes() == before, "源文件必须原封不动"
    text = target.read_text(errors="ignore") if False else None
    assert target.stat().st_size > 0
    from app.core.tagger import read_lyrics_text

    assert "测试歌词" in read_lyrics_text(target)
    assert read_lyrics_text(song) == before_src_lyrics, "源文件的歌词不该被改动"
    print(f"  副本已写入，源文件未被改动（{len(before)} 字节）")
    win.close()


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    print("[1] 未规划落点时拒绝写入")
    test_missing_target_raises()
    print("[2] 扫描后勾选复制 → 写入副本")
    test_copy_after_scan()
    print("\n== 复制模式测试 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
