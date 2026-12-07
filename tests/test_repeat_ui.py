"""界面层的重复写入保护：写完一次再点一次，应当弹警告且不再写。"""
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
os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "repeat_ui_data")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.core.models import Track  # noqa: E402
from app.core.tagger import read_snapshot  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

WORK = ROOT / ".tmp" / "repeat_ui"
LYRIC = "[00:01.00]第一行\n[00:03.00]第二行"


def pump(app, rounds: int = 60) -> None:
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.01)


def wait_write(app, win, rounds: int = 400) -> None:
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.01)
        worker = getattr(win, "_write_worker", None)
        if worker is None or not worker.isRunning():
            return


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    # 上一轮跑完会留下改名后的副本（歌名.mp3 等），整目录清掉才不会互相干扰
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    src = SAMPLES_DIR / "01-test.mp3"
    path = WORK / "01-test.mp3"
    shutil.copy2(src, path)

    win = MainWindow()
    win.show()
    pump(app)

    track = Track(path=path)
    track.title = "歌名"
    track.artist = "歌手"
    track.lyrics = LYRIC
    win.tracks = [track]
    win._rebuild_table()
    win._update_stats()
    pump(app)

    # 第一次写入
    win._run_write([track])
    wait_write(app, win)
    pump(app, 30)
    assert track.status == "已写入", track.status
    assert track.written_sig, "写完应当记下指纹"
    # 写完会把文件名改成歌名，后续一律用 track.path
    path = track.path
    assert path.exists(), f"文件应当还在：{path}"
    first_mtime = path.stat().st_mtime
    print(f"第一次写入：状态={track.status} 有指纹={bool(track.written_sig)} 文件={path.name}")

    # 第二次：应当被拦下，弹警告，不进入写入
    called = {"box": 0}
    original = QMessageBox.warning

    def fake_warning(*args, **kwargs):
        called["box"] += 1
        return QMessageBox.Ok

    QMessageBox.warning = staticmethod(fake_warning)
    try:
        win._write_current_row_for_test = None
        win._current_row = 0
        win._write_current()
        pump(app, 20)
    finally:
        QMessageBox.warning = original

    assert called["box"] == 1, f"应当弹一次警告，实际 {called['box']}"
    assert path.stat().st_mtime == first_mtime, "文件不该被再次改写"
    print("[OK] 写完再点一次：弹出警告，文件没有被再次改写")

    # 内容改了之后可以再写（写完文件名会变成歌名，后续要跟 track.path 走）
    track.lyrics = LYRIC + "\n[00:05.00]第三行"
    track.mark_touched()
    win._current_row = 0
    win._run_write([track])
    wait_write(app, win)
    pump(app, 30)
    from app.core.tagger import read_lyrics_text

    target = track.path
    assert target.exists(), f"写完应当还在：{target}"
    text = read_lyrics_text(target)
    assert "第三行" in text, text
    print("[OK] 内容改过之后可以正常重写")

    win.close()
    print("== 界面层重复写入保护 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
