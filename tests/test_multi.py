"""多选与候选弹层范围测试（离屏）。"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FULLMUSIC_DATA_DIR", str(ROOT / ".tmp" / "multi_data"))

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.models import Track  # noqa: E402
from app.core.online import SongHit  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


def make_tracks(count: int) -> list[Track]:
    tracks: list[Track] = []
    for i in range(count):
        track = Track(path=ROOT / f".tmp/multi/song{i}.mp3")
        track.title = f"歌{i}"
        track.artist = "歌手"
        track.duration = 200.0
        track.has_lyrics = True
        track.has_cover = True
        track.candidates = [
            SongHit(
                title=f"歌{i}",
                artist="歌手",
                album="专辑",
                duration=200.0,
                artwork="",
                platform="netease",
                plugin="netease",
            )
        ]
        tracks.append(track)
    return tracks


def pump(app: QApplication, times: int = 6) -> None:
    for _ in range(times):
        app.processEvents()
        time.sleep(0.005)


def case_multiselect(win: MainWindow) -> None:
    table = win.table
    win._rebuild_table()
    pump(win.windowHandle().screen().virtualSiblings() and QApplication.instance())
    assert table.rowCount() == 5, table.rowCount()
    assert table.selectionMode().name == "ExtendedSelection", table.selectionMode()

    # 全选
    win._select_all_rows()
    pump(QApplication.instance())
    picked = win._selected_tracks()
    assert len(picked) == 5, f"全选应选中 5 首，实际 {len(picked)}"
    print(f"[OK] 全选：选中 {len(picked)} 首")

    # 取消选择
    win._clear_selection()
    pump(QApplication.instance())
    assert win._selected_tracks() == [], "取消选择后不应有选中项"
    print("[OK] 取消选择")

    # 反选：先只选第 0 行
    table.selectRow(0)
    pump(QApplication.instance())
    assert len(win._selected_tracks()) == 1
    win._invert_selection()
    pump(QApplication.instance())
    inverted = win._selected_tracks()
    assert len(inverted) == 4, f"反选应选中 4 首，实际 {len(inverted)}"
    assert all(t.title != "歌0" for t in inverted), "反选后不该包含原来选中的那一首"
    print("[OK] 反选：原本 1 首 → 剩下 4 首")

    # 程序化多选（模拟 Ctrl 点）
    selection = table.selectionModel()
    selection.clearSelection()
    model = table.model()
    for row in (1, 3):
        selection.select(
            model.index(row, 0),
            QItemSelectionModel.Select | QItemSelectionModel.Rows,
        )
    pump(QApplication.instance())
    ctrl_picked = win._selected_tracks()
    assert [t.title for t in ctrl_picked] == ["歌1", "歌3"], [t.title for t in ctrl_picked]
    print(f"[OK] Ctrl 点加选：{[t.title for t in ctrl_picked]}")


def case_popup_zone(win: MainWindow) -> None:
    table = win.table
    table.selectRow(0)
    pump(QApplication.instance())

    # 直接在行上显示弹层
    win._hover_row = 0
    win._show_popup()
    pump(QApplication.instance())
    assert win.popup.isVisible(), "弹层应当显示"

    pop = win.popup.frameGeometry()
    row_local = table.row_rect(0)
    assert row_local.isValid()
    top_left = table.viewport().mapToGlobal(row_local.topLeft())
    row_global_x = top_left.x() + 20
    row_global_y = top_left.y() + row_local.height() // 2

    class FakeCursor:
        def __init__(self, pos: QPoint) -> None:
            self._pos = pos

        def pos(self) -> QPoint:
            return self._pos

    import app.ui.main_window as mw

    original = mw.QCursor
    try:
        # 1) 鼠标在弹层里：必须留着（这就是用户选不了候选的根因）
        mw.QCursor = type("C", (FakeCursor,), {})  # type: ignore[misc]
        mw.QCursor.pos = staticmethod(lambda: pop.center())  # type: ignore[attr-defined]
        assert win._cursor_in_popup_zone(), "鼠标在弹层里应当算在范围内"
        win._watch_popup()
        pump(QApplication.instance())
        assert win.popup.isVisible(), "鼠标在弹层里时弹层不该被关掉"
        print("[OK] 鼠标移到候选上：弹层保持显示")

        # 2) 鼠标在行内：留着
        mw.QCursor.pos = staticmethod(lambda: QPoint(row_global_x, row_global_y))  # type: ignore[attr-defined]
        assert win._cursor_in_popup_zone(), "鼠标在行内应当算在范围内"
        print("[OK] 鼠标在那一行内：弹层保持显示")

        # 3) 鼠标挪到远处空白：判定离开
        mw.QCursor.pos = staticmethod(lambda: QPoint(5, 5))  # type: ignore[attr-defined]
        assert not win._cursor_in_popup_zone(), "鼠标在远处空白处不该算在范围内"
        win._recheck_after_leave()
        pump(QApplication.instance())
        assert not win.popup.isVisible(), "鼠标挪到空白处后弹层应当收起"
        print("[OK] 鼠标挪到空白处：弹层收起")

        # 4) 弹层从行里到弹层之间的通道也算范围内
        win._hide_popup()
        pump(QApplication.instance())
        # 重新显示之前把鼠标放回这一行上，否则定时器会立刻判定离开
        row_local0 = table.row_rect(0)
        row_tl0 = table.viewport().mapToGlobal(row_local0.topLeft())
        mw.QCursor.pos = staticmethod(  # type: ignore[attr-defined]
            lambda p=QPoint(row_tl0.x() + 20, row_tl0.y() + row_local0.height() // 2): p
        )
        win._hover_row = 0
        win._show_popup()
        pump(QApplication.instance())
        assert win.popup.isVisible(), "弹层应当重新显示"
        pop = win.popup.frameGeometry()
        row_local = table.row_rect(0)
        row_top_left = table.viewport().mapToGlobal(row_local.topLeft())
        row_mid_y = row_top_left.y() + row_local.height() // 2
        gap_y = pop.top() - 3 if pop.top() > row_mid_y else pop.bottom() + 3
        gap_point = QPoint(max(pop.left(), row_top_left.x() + 20), gap_y)
        mw.QCursor.pos = staticmethod(lambda p=gap_point: p)  # type: ignore[attr-defined]
        assert win._cursor_in_popup_zone(), (
            f"行与弹层之间的通道应当算在范围内 gap={gap_point} "
            f"pop={pop} zones={win._popup_zone()}"
        )
        print("[OK] 行与弹层之间的通道：算在范围内")
    finally:
        mw.QCursor = original


def main() -> int:
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    # 别让自动恢复会话在测试中途把 tracks 清掉
    win._session_restored = True
    win.resize(1360, 820)
    win.show()
    pump(app, 10)

    win.tracks = make_tracks(5)
    win._row_busy.clear()
    win._rebuild_table()
    win._update_stats()
    pump(app, 8)

    case_multiselect(win)
    case_popup_zone(win)

    win.close()
    print("== 多选与候选弹层 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
