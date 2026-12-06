"""主窗口级：候选弹层随行进出、闪烁标记、警告列无 tooltip。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "flash_data")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.models import MATCH_AUTO, Track
from app.core.online import SongHit
from app.ui.main_window import MainWindow
from app.ui.widgets import COL_ARTIST, COL_TITLE, COL_WARN


def hit(title: str, artist: str) -> SongHit:
    return SongHit(title=title, artist=artist, album="", duration=268.0,
                   artwork="", platform="qq", plugin="qq")


def case_popup_placement(win) -> None:
    """弹层要挂在这一行的外面，不能压住这一行。"""
    win._popup_row = 0
    win._show_popup()
    QApplication.processEvents()
    rect = win.table.row_rect(0)
    top_left = win.table.viewport().mapToGlobal(rect.topLeft())
    row = QRect(top_left, rect.size())
    geo = win.popup.geometry()
    assert win.popup.isVisible(), "应该有弹层"
    assert not geo.intersects(row), (
        f"弹层不能压住这一行：弹层 {geo} / 行 {row}"
    )
    print(f"  弹层 {geo.x()},{geo.y()} {geo.width()}x{geo.height()} "
          f"在行的下方（行底 {row.bottom()}）")
    win._hide_popup()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.resize(1360, 820)
    win.show()
    for _ in range(5):
        app.processEvents()

    normal = Track(path=Path("C:/x/正常.mp3"), title="晴天", artist="周杰伦", duration=269.0)
    normal.match_state = MATCH_AUTO
    normal.candidates = [hit("晴天", "周杰伦"), hit("晴天 (Live)", "周杰伦")]

    flipped = Track(path=Path("C:/x/反了.flac"), title="王欣宇", artist="告白", duration=249.0)
    flipped.match_state = MATCH_AUTO
    flipped.candidates = [hit("致你", "yihuik苡慧")]
    flipped.duration_mismatch = True

    win.tracks = [normal, flipped]
    win._rebuild_table()
    win._update_stats()
    for _ in range(3):
        app.processEvents()

    assert win.table.rowCount() == 2, win.table.rowCount()
    assert win.table.item(0, COL_WARN) is not None
    assert not win.table.item(0, COL_WARN).toolTip(), "警告列不能挂悬停提示"

    # --- 弹层只在行内有效 ---
    vp = win.table.viewport()
    r0 = win.table.row_rect(0)
    QTest.mouseMove(vp, QPoint(r0.center().x(), r0.center().y()))
    QApplication.processEvents()
    win._on_row_hovered(0)
    win._show_popup()
    QApplication.processEvents()
    visible_in_row = win.popup.isVisible()
    print(f"停在行内有候选 -> 弹层可见: {visible_in_row}")
    assert visible_in_row

    # 模拟鼠标挪到表格下方空白：watch 应该把它收掉
    win._popup_row = 0
    win.popup.move(600, 600)

    class FakeCursor:
        @staticmethod
        def pos():
            return QPoint(5, 900)   # 屏幕最底下，远离弹层和任何一行

    import app.ui.main_window as mw

    real_cursor = mw.QCursor
    mw.QCursor = FakeCursor
    try:
        win._popup_watch.start()
        app.processEvents()
        win._watch_popup()          # 第一次判定：不在行内 -> 触发缓冲
        assert win._leave_timer.isActive(), "应该进入 300ms 缓冲"
        win._recheck_after_leave()  # 缓冲到点再确认
    finally:
        mw.QCursor = real_cursor
    print(f"离开行并等到缓冲结束 -> 弹层可见: {win.popup.isVisible()}")
    assert not win.popup.isVisible(), "挪开之后弹层必须收起"

    # 光标在弹层里就不许收
    win.popup.move(40, 40)
    win.popup.show()
    win.popup.resize(300, 200)
    win._popup_row = 0

    class InPopup:
        @staticmethod
        def pos():
            return QPoint(100, 100)

    mw.QCursor = InPopup
    try:
        win._recheck_after_leave()
    finally:
        mw.QCursor = real_cursor
    print(f"光标在弹层里 -> 弹层可见: {win.popup.isVisible()}")
    assert win.popup.isVisible(), "鼠标正在弹层里挑结果时不能收"
    win._hide_popup()
    # --- 闪烁标记 ---
    win._start_flash(rounds=4)
    app.processEvents()
    colors = set()
    for _ in range(4):
        item = win.table.item(1, COL_TITLE)
        if item is not None:
            colors.add(item.foreground().color().name())
        win._tick_flash()
        app.processEvents()
    print(f"闪烁期间出现过 {len(colors)} 种颜色: {sorted(colors)}")
    assert len(colors) >= 2, f"应该有闪烁（至少在两种颜色间切换），实际 {sorted(colors)}"

    # 闪完之后回到常态色
    win._flash_left = 0
    win._tick_flash()
    app.processEvents()
    final = win.table.item(1, COL_TITLE).foreground().color().name()
    print(f"闪完恢复颜色: {final}")
    assert final in {"#dbe3f0", "#8b98ab", "#e2b64e"}, final

    item = win.table.item(1, COL_TITLE)
    assert "时长" in (item.toolTip() or ""), item.toolTip()

    # 正常那行不该闪
    assert win._flash_color(normal) == ""
    print("正常行不闪烁 OK")

    case_popup_placement(win)

    win.close()
    print("\n== 弹层范围 / 闪烁 / 警告列 全部通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
