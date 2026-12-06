"""候选弹层只在某一行范围内生效；挪到空白/表头要立刻收。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.core.models import MATCH_AUTO, Track
from app.ui.widgets import COL_WARN, MatchTable


def build() -> MatchTable:
    table = MatchTable()
    table.resize(900, 300)
    tracks = [Track(path=Path(f"C:/x/{i}.mp3"), title=f"歌{i}", artist="某人") for i in range(4)]
    for t in tracks:
        t.match_state = MATCH_AUTO
        t.candidates = [object(), object()]
    table.set_tracks(tracks) if hasattr(table, "set_tracks") else None
    table.setRowCount(len(tracks))
    table.show()
    QApplication.processEvents()
    return table


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    table = build()
    table.resize(900, 300)
    QApplication.processEvents()

    seen: list[int] = []
    table.row_hovered.connect(seen.append)

    row0 = table.row_rect(0)
    row1 = table.row_rect(1)
    print(f"行0 矩形: {row0.x()},{row0.y()} {row0.width()}x{row0.height()}")
    print(f"行1 矩形: {row1.x()},{row1.y()} {row1.width()}x{row1.height()}")

    vp = table.viewport()

    def move_to(pos: QPoint) -> None:
        """离屏环境下 QTest.mouseMove 不一定会送事件，直接构造 MouseMove 更可靠。"""
        event = QMouseEvent(
            QEvent.MouseMove, pos, vp.mapToGlobal(pos),
            Qt.NoButton, Qt.NoButton, Qt.NoModifier,
        )
        QApplication.sendEvent(vp, event)
        QApplication.processEvents()

    # 1) 进入第 0 行
    move_to(QPoint(row0.center().x(), row0.center().y()))
    # 2) 挪到第 1 行
    move_to(QPoint(row1.center().x(), row1.center().y()))
    # 3) 挪到表格下方空白处（没有行的地方）
    move_to(QPoint(row0.center().x(), vp.height() - 4))

    print(f"hover 信号序列: {seen}")
    assert 0 in seen and 1 in seen, "应该能报告行的变化"
    assert seen[-1] == -1, f"挪到空白处必须报告 -1，实际 {seen[-1]}"

    # 行矩形不能越出 viewport
    last = table.row_rect(table.rowCount() - 1)
    assert last.right() <= vp.width(), (last.right(), vp.width())

    # 警告列不该有悬停提示（否则会和候选弹层重叠）
    warn_item = table.item(0, COL_WARN)
    assert warn_item is None or not warn_item.toolTip(), "警告列不该挂 tooltip"

    print("== 悬停范围 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
