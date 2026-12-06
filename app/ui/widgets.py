"""自定义控件：歌曲表格、悬停候选面板、封面预览、状态标签。"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.models import (
    MATCH_AUTO,
    MATCH_CHOSEN,
    MATCH_DONE,
    MATCH_NEED,
    MATCH_NONE,
    Track,
)

COL_MARK = 0
COL_INDEX = 1
COL_TITLE = 2
COL_ARTIST = 3
COL_DURATION = 4
COL_FORMAT = 5
COL_CAND = 6
COL_STATE = 7

HEADERS = ["", "#", "歌名", "歌手", "时长", "格式", "候选", "状态"]

# 需要描白边的匹配状态
BORDER_STATES = {MATCH_AUTO, MATCH_CHOSEN, MATCH_DONE}


class MatchTable(QTableWidget):
    """主表格：接受拖入，按匹配状态给行描白边。"""

    files_dropped = Signal(list)
    row_hovered = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(0, len(HEADERS), parent)
        self.setHorizontalHeaderLabels(HEADERS)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(30)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        header = self.horizontalHeader()
        header.setSectionResizeMode(COL_MARK, QHeaderView.Fixed)
        header.setSectionResizeMode(COL_INDEX, QHeaderView.Fixed)
        # 歌名固定 240，剩余宽度给歌手，避免歌名把整行撑太长
        header.setSectionResizeMode(COL_TITLE, QHeaderView.Interactive)
        header.setSectionResizeMode(COL_ARTIST, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_DURATION, QHeaderView.Fixed)
        header.setSectionResizeMode(COL_FORMAT, QHeaderView.Fixed)
        header.setSectionResizeMode(COL_CAND, QHeaderView.Fixed)
        header.setSectionResizeMode(COL_STATE, QHeaderView.Fixed)
        self.setColumnWidth(COL_MARK, 30)
        self.setColumnWidth(COL_INDEX, 40)
        self.setColumnWidth(COL_TITLE, 240)
        self.setColumnWidth(COL_DURATION, 58)
        self.setColumnWidth(COL_FORMAT, 58)
        self.setColumnWidth(COL_CAND, 76)
        self.setColumnWidth(COL_STATE, 150)
        header.setHighlightSections(False)

        self._border_rows: set[int] = set()
        self._hover_row = -1
        self.viewport().installEventFilter(self)

    # ---------------------------------------------------------------- 白边
    def set_border_rows(self, rows) -> None:
        self._border_rows = set(rows)
        self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._border_rows:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(255, 255, 255, 200))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        last_col = self.columnCount() - 1
        for row in sorted(self._border_rows):
            if row < 0 or row >= self.rowCount() or self.isRowHidden(row):
                continue
            first = self.visualRect(self.model().index(row, 0))
            last = self.visualRect(self.model().index(row, last_col))
            if not first.isValid() or not last.isValid():
                continue
            rect = QRect(
                first.left() + 1,
                first.top() + 1,
                last.right() - first.left() - 1,
                first.height() - 2,
            )
            painter.drawRoundedRect(rect, 5, 5)
        painter.end()

    # ---------------------------------------------------------------- 拖拽
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths: List[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local:
                paths.append(local)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()

    # ---------------------------------------------------------------- 悬停
    def eventFilter(self, obj, event) -> bool:
        if obj is self.viewport():
            if event.type() == QEvent.MouseMove:
                index = self.indexAt(event.pos())
                row = index.row() if index.isValid() else -1
                if row != self._hover_row:
                    self._hover_row = row
                    if row >= 0:
                        self.row_hovered.emit(row)
            elif event.type() == QEvent.Leave:
                self._hover_row = -1
                self.row_hovered.emit(-1)
        return super().eventFilter(obj, event)


class CandidatePopup(QFrame):
    """悬停/点击时浮出的候选列表，点一条即选中。"""

    chosen = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint)
        self.setObjectName("CandidatePopup")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self.head = QLabel("候选结果")
        self.head.setObjectName("PopupHead")
        layout.addWidget(self.head)

        self.hint = QLabel("点一条即写入歌词与封面")
        self.hint.setObjectName("PopupHint")
        layout.addWidget(self.hint)

        self.list = QListWidget()
        self.list.setObjectName("PopupList")
        self.list.setAlternatingRowColors(True)
        self.list.setFixedHeight(150)
        self.list.itemClicked.connect(self._on_clicked)
        layout.addWidget(self.list)

        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.setInterval(320)
        self._close_timer.timeout.connect(self.hide)

        self.setStyleSheet(
            """
            QFrame#CandidatePopup {
                background: #131b26;
                border: 1px solid #2b3648;
                border-radius: 10px;
            }
            QLabel#PopupHead {
                color: #e8eef7;
                font-size: 13px;
                font-weight: 600;
                background: transparent;
            }
            QLabel#PopupHint {
                color: #6c7f99;
                font-size: 11px;
                background: transparent;
            }
            QListWidget#PopupList {
                background: #0f1621;
                border: 1px solid #1d2534;
                border-radius: 6px;
                color: #cfd9e8;
                font-size: 12px;
                outline: none;
            }
            QListWidget#PopupList::item {
                padding: 4px 6px;
                border-radius: 4px;
            }
            QListWidget#PopupList::item:hover {
                background: #1a2433;
            }
            QListWidget#PopupList::item:selected {
                background: #1b3a5c;
                color: #9fdcff;
            }
            """
        )

    def _on_clicked(self, item: QListWidgetItem) -> None:
        index = item.data(Qt.UserRole)
        if index is not None:
            self.chosen.emit(int(index))

    def show_for(self, track: Track, global_pos: QPoint) -> None:
        self.head.setText(f"「{track.display_name}」的候选")
        self.hint.setText(
            "点一条即写入歌词与封面"
            + ("（已有封面，不替换）" if (track.has_cover or track.cover_bytes) else "")
        )
        self.list.clear()
        if not track.candidates:
            self.list.addItem(QListWidgetItem("（还没有候选，点右侧「搜索候选」）"))
        for index, hit in enumerate(track.candidates):
            mark = "★ " if index == 0 else "   "
            item = QListWidgetItem(f"{mark}[{hit.platform}] {hit.title} — {hit.artist}")
            item.setData(Qt.UserRole, index)
            item.setToolTip(
                f"{hit.album or '未知专辑'}\n时长 {hit.duration_text} · 音源 {hit.platform}"
            )
            if track.chosen is not None and hit is track.chosen:
                item.setBackground(QColor("#1b3a5c"))
                item.setForeground(QColor("#9fdcff"))
            self.list.addItem(item)
        self.list.setFixedHeight(min(190, 34 + 25 * max(1, self.list.count())))
        self.adjustSize()
        self.move(self._clamp(global_pos + QPoint(24, 14)))
        self.show()
        self.raise_()
        self._close_timer.stop()

    def _clamp(self, pos: QPoint) -> QPoint:
        screen = self.screen()
        if screen is None:
            return pos
        area = screen.availableGeometry()
        x = min(max(pos.x(), area.left()), area.right() - self.width())
        y = min(max(pos.y(), area.top()), area.bottom() - self.height())
        return QPoint(x, y)

    # 鼠标在弹层里时不关
    def enterEvent(self, event) -> None:
        self._close_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._close_timer.start()
        super().leaveEvent(event)


class CoverPreview(QLabel):
    """封面预览：圆角裁切、保持比例。"""

    def __init__(self, size: int = 168, parent=None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setObjectName("PreviewCover")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setText("无封面")
        self._pixmap: Optional[QPixmap] = None

    def set_image(self, data: Optional[bytes], placeholder: str = "无封面") -> None:
        if not data:
            self.clear_image(placeholder)
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            self.clear_image("图片无法读取")
            return
        self._pixmap = pixmap
        self._render()

    def set_from_path(self, path, placeholder: str = "无封面") -> bool:
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.clear_image(placeholder)
            return False
        self._pixmap = pixmap
        self._render()
        return True

    def clear_image(self, text: str = "无封面") -> None:
        self._pixmap = None
        self.setPixmap(QPixmap())
        self.setText(text)

    def _render(self) -> None:
        if self._pixmap is None:
            return
        side = self._size - 6
        scaled = self._pixmap.scaled(
            side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        x = max(0, (scaled.width() - side) // 2)
        y = max(0, (scaled.height() - side) // 2)
        cropped = scaled.copy(x, y, side, side)

        rounded = QPixmap(side, side)
        rounded.fill(Qt.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, side, side, 8, 8)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, cropped)
        painter.end()
        self.setPixmap(rounded)
        self.setText("")


class StatChip(QWidget):
    """左侧统计小卡：数字 + 说明。"""

    def __init__(self, label: str, value: str = "0", parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(0)
        self._value = QLabel(value)
        self._value.setStyleSheet(
            "color:#6fd3ff; font-size:16px; font-weight:700; background:transparent;"
        )
        self._label = QLabel(label)
        self._label.setStyleSheet("color:#6c7f99; font-size:10px; background:transparent;")
        layout.addWidget(self._value)
        layout.addWidget(self._label)
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setStyleSheet("background:#111823; border:1px solid #1d2534; border-radius:7px;")

    def set_value(self, value) -> None:
        self._value.setText(str(value))


def mark_text(track: Track) -> str:
    """左侧标记列的文字。"""
    if track.match_state == MATCH_NEED:
        return "!"
    if track.status == "已写入" or track.match_state == MATCH_DONE:
        return "✓"
    if track.match_state == MATCH_CHOSEN:
        return "✓"
    if track.match_state == MATCH_AUTO:
        return "●"
    if track.match_state == MATCH_NONE:
        return "?"
    return "·"


def mark_color(track: Track) -> str:
    if track.match_state == MATCH_NEED:
        return "#f0a04a"      # 橙色感叹号
    if track.status == "失败":
        return "#f07171"
    if track.match_state in {MATCH_CHOSEN, MATCH_DONE} or track.status == "已写入":
        return "#57d38c"
    if track.match_state == MATCH_AUTO:
        return "#9fdcff"
    if track.match_state == MATCH_NONE:
        return "#8b98ab"
    return "#5f7288"


def state_text(track: Track, busy: str = "") -> str:
    if busy:
        return busy
    if track.status == "失败":
        return "失败"
    if track.status == "写入中":
        return "写入中"
    if track.status == "已写入":
        return "已写入"
    if track.match_state == MATCH_NEED:
        return "需补充信息"
    if track.match_state == MATCH_NONE:
        return "无候选"
    if track.match_state == MATCH_CHOSEN:
        return "已选择"
    if track.match_state == MATCH_AUTO:
        return "已匹配待选"
    return "待处理"


def cand_text(track: Track) -> str:
    if not track.candidates:
        return "—"
    if track.chosen is not None:
        try:
            pos = track.candidates.index(track.chosen) + 1
        except ValueError:
            pos = 0
        return f"{pos}/{len(track.candidates)} 条" if pos else f"{len(track.candidates)} 条"
    return f"{len(track.candidates)} 条"


def format_duration(seconds: float) -> str:
    if not seconds:
        return "--:--"
    total = int(seconds)
    return f"{total // 60}:{total % 60:02d}"


def lyric_tag(track: Track) -> tuple[str, str]:
    """歌词状态：("有", 颜色) 或 ("无", 颜色)。"""
    if track.lyrics or track.has_lyrics:
        return "有", "#57d38c"
    return "无", "#5f7288"


def cover_tag(track: Track) -> tuple[str, str]:
    """封面状态：("有", 颜色) 或 ("无", 颜色)。"""
    if track.cover_bytes or track.has_cover:
        return "有", "#57d38c"
    return "无", "#5f7288"


def status_cell(track: Track, busy: str = "") -> tuple[str, str]:
    """状态列：匹配状态 + 歌词/封面有无。返回 (文字, 颜色)。"""
    state = state_text(track, busy)
    lyric, _ = lyric_tag(track)
    cover, _ = cover_tag(track)
    text = f"{state} · 词{lyric}图{cover}"
    if busy:
        color = "#9fdcff"
    elif track.status == "失败":
        color = "#f07171"
    elif track.status == "已写入" or track.match_state == MATCH_DONE:
        color = "#57d38c"
    elif track.match_state == MATCH_NEED:
        color = "#f0a04a"
    elif track.match_state == MATCH_NONE:
        color = "#8b98ab"
    else:
        color = "#6c7f99"
    return text, color


def status_tooltip(track: Track) -> str:
    """状态列的悬停说明。"""
    lines = [f"匹配状态：{state_text(track)}", f"歌词：{track.lyrics_state}", f"封面：{track.cover_state}"]
    if track.error:
        lines.append(f"错误：{track.error}")
    return "\n".join(lines)
