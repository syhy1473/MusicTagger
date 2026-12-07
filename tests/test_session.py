"""会话保存 / 恢复 / 增量扫描测试。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))
# 测试用独立的配置目录，别污染真实用户的 %APPDATA%\FullMusicTagger
os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "session_data")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import session as sess  # noqa: E402
from app.core.models import MATCH_AUTO, MATCH_DONE, Track  # noqa: E402
from app.core.online import SongHit  # noqa: E402

WORK = ROOT / ".tmp" / "session_test"
SAMPLES = SAMPLES_DIR


def reset() -> None:
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)


def case_roundtrip() -> None:
    """保存 → 读回，字段要一致。"""
    reset()
    song = WORK / "告白 - 王欣宇.mp3"
    shutil.copy2(SAMPLES / "01-test.mp3", song)

    t = Track(path=song)
    t.title = "告白"
    t.artist = "王欣宇"
    t.duration = 197.5
    t.format_name = "MP3"
    t.has_lyrics = True
    t.has_cover = True
    t.match_state = MATCH_AUTO
    t.status = "已写入"
    hit = SongHit(title="告白", artist="王欣宇", album="专辑", duration=198.0,
                  artwork="http://x/y.jpg", platform="netease", plugin="net",
                  raw={"id": "123"})
    t.candidates = [hit, SongHit(title="告白", artist="王欣宇", album="",
                                 duration=197.0, artwork="", platform="qq",
                                 plugin="qq", raw={"id": "9"})]
    t.chosen = t.candidates[0]
    t.match_note = "测试备注"

    sess.save_session([t], [str(WORK)], "")
    assert sess.session_path().is_file(), "session.json 没写出来"

    data = sess.load_session()
    assert len(data["tracks"]) == 1, data["tracks"]
    back = data["tracks"][0]
    assert back.title == "告白", back.title
    assert back.artist == "王欣宇"
    assert abs(back.duration - 197.5) < 0.01
    assert back.match_state == MATCH_AUTO
    assert back.status == "已写入"
    assert len(back.candidates) == 2
    assert back.candidates[0].platform == "netease"
    assert back.chosen is not None and back.chosen.raw.get("id") == "123"
    assert back.match_note == "测试备注"
    assert data["source_roots"] == [str(WORK)]
    print("  保存/读回 OK")


def case_diff() -> None:
    """文件被删 / 被改动要能识别。"""
    reset()
    a = WORK / "a.mp3"
    b = WORK / "b.mp3"
    c = WORK / "c.mp3"
    for name in (a, b, c):
        shutil.copy2(SAMPLES / "01-test.mp3", name)

    tracks = [Track(path=a), Track(path=b), Track(path=c)]
    for t in tracks:
        t.title = "x"
        t.artist = "y"
    sess.save_session(tracks, [str(WORK)], "")
    data = sess.load_session()
    restored = data["tracks"]

    # 删掉 b，改动 c
    b.unlink()
    import time
    time.sleep(0.05)
    with open(c, "ab") as fh:
        fh.write(b"\x00" * 100)
    os.utime(c, None)

    gone, changed = sess.diff_with_disk(restored, data["signatures"])
    assert [str(t.path) for t in gone] == [str(b)], [t.path for t in gone]
    assert [str(t.path) for t in changed] == [str(c)], [t.path for t in changed]
    print("  增量对比 OK（删除 1 首，改动 1 首）")


def wait_scan(app: QApplication, win, rounds: int = 400) -> None:
    """等扫描线程结束（processEvents 不阻塞，所以必须带 sleep）。"""
    import time

    for _ in range(rounds):
        app.processEvents()
        worker = getattr(win, "_scan_worker", None)
        if worker is not None and worker.isFinished():
            break
        time.sleep(0.01)
    for _ in range(40):
        app.processEvents()
        time.sleep(0.005)


def case_window() -> None:
    """主窗口：恢复会话 → 自动重扫源文件夹，捡到新文件。"""
    reset()
    src = WORK / "musiclib"
    src.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SAMPLES / "01-test.mp3", src / "晴天 - 周杰伦.mp3")

    from app.ui.theme import DARK_QSS
    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)

    # 第一次：加源文件夹、扫描、写会话
    w1 = MainWindow()
    w1._add_source(str(src))
    w1._start_scan([src])
    wait_scan(app, w1)
    assert len(w1.tracks) == 1, [t.path.name for t in w1.tracks]
    w1._save_session()
    print(f"  第一次扫描：{len(w1.tracks)} 首")
    w1.close()

    # 新增一首歌，模拟"用户往文件夹里丢了个新文件"
    shutil.copy2(SAMPLES / "02-test.flac", src / "稻香 - 周杰伦.flac")

    # 第二次打开：应恢复 1 首并自动扫到第 2 首
    w2 = MainWindow()
    app.processEvents()
    w2._restore_session()
    wait_scan(app, w2)
    names = sorted(t.path.name for t in w2.tracks)
    assert len(w2.tracks) == 2, names
    assert "稻香 - 周杰伦.flac" in names, names
    print(f"  重开后自动捡到新文件：{names}")

    # 表格列数与表头
    assert w2.table.columnCount() == 10, w2.table.columnCount()
    headers = [w2.table.horizontalHeaderItem(i).text() for i in range(w2.table.columnCount())]
    assert headers == ["", "#", "歌名", "歌手", "时长", "格式", "候选", "歌词", "封面", "警告"], headers
    print(f"  表头：{headers}")
    w2.close()


def main() -> int:
    print("[1] 保存 / 读回")
    case_roundtrip()
    print("[2] 增量对比")
    case_diff()
    print("[3] 窗口恢复 + 自动重扫")
    case_window()
    print("\n== 会话测试 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
