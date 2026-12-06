"""自定义控件：歌曲表格、悬停候选面板、封面预览、状态标签。"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
COL_LYRIC = 7
COL_COVER = 8
COL_WARN = 9

HEADERS = ["", "#", "歌名", "歌手", "时长", "格式", "候选", "歌词", "封面", "警告"]

# 各列初始宽度（用户可拖动表头边界自由调整）
INITIAL_WIDTHS = {
    COL_MARK: 28,
    COL_INDEX: 40,
    COL_TITLE: 230,
    COL_ARTIST: 190,
    COL_DURATION: 58,
    COL_FORMAT: 58,
    COL_CAND: 78,
    COL_LYRIC: 56,
    COL_COVER: 56,
    COL_WARN: 56,
}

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
        # 所有列都用 Interactive：拖动边界时 Qt 只改被拖的那一列，
        # 方向与鼠标一致（向右拖左边变宽）。千万不要用 Stretch，
        # 否则 Qt 会把宽度差反补给拉伸列，导致拖动方向整个反过来。
        for col in range(len(HEADERS)):
            header.setSectionResizeMode(col, QHeaderView.Interactive)
        for col, width in INITIAL_WIDTHS.items():
            self.setColumnWidth(col, width)
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(24)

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
            # 列宽由用户拖动决定，右边可能留下空白：白边最多延伸到视口右缘
            right = min(last.right(), self.viewport().width() - 1)
            rect = QRect(
                first.left() + 1,
                first.top() + 1,
                max(0, right - first.left() - 1),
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
    def row_rect(self, row: int) -> QRect:
        """返回某行在 viewport 坐标系里的矩形（用于判断鼠标是否还在这一行上）。"""
        if row < 0 or row >= self.rowCount():
            return QRect()
        first = self.visualRect(self.model().index(row, 0))
        last = self.visualRect(self.model().index(row, self.columnCount() - 1))
        if not first.isValid() or not last.isValid():
            return QRect()
        right = min(last.right(), self.viewport().width() - 1)
        return QRect(first.left(), first.top(), max(0, right - first.left()), first.height())

    def eventFilter(self, obj, event) -> bool:
        if obj is self.viewport():
            if event.type() == QEvent.MouseMove:
                index = self.indexAt(event.pos())
                row = index.row() if index.isValid() else -1
                if row != self._hover_row:
                    self._hover_row = row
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

    def show_for(self, track: Track, anchor: QRect) -> None:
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
        self.move(self._place(anchor))
        self.show()
        self.raise_()
        self._close_timer.stop()

    def _place(self, anchor: QRect) -> QPoint:
        """把弹层放在这一行的**外面**（优先正下方），别压住这一行自己的信息。"""
        w, h = self.width(), self.height()
        if anchor.isNull() or not anchor.isValid():
            return self._clamp(QCursor.pos() + QPoint(24, 14))
        screen = QApplication.screenAt(anchor.center()) or self.screen()
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)

        gap = 8
        x = anchor.left() + 24
        # 水平方向兜住，别跑出屏幕
        x = min(max(x, area.left() + 4), area.right() - w - 4)

        below = anchor.bottom() + gap
        above = anchor.top() - gap - h
        if below + h <= area.bottom():
            y = below
        elif above >= area.top():
            y = above
        else:
            # 上下都塞不下（很少见）：退到右侧
            y = max(area.top() + 4, min(anchor.top(), area.bottom() - h - 4))
            x = min(anchor.right() + gap, area.right() - w - 4)
        return QPoint(x, y)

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
    """歌词状态：只看文件里**实际有没有**，不看「准备好了还没写」。"""
    if track.has_lyrics:
        return "有", "#57d38c"
    return "无", "#e2b64e"


def cover_tag(track: Track) -> tuple[str, str]:
    """封面状态：只看文件里**实际有没有**，不看「准备好了还没写」。"""
    if track.has_cover:
        return "有", "#57d38c"
    return "无", "#e2b64e"


def state_tooltip(track: Track) -> str:
    """标记列的悬停说明：匹配状态 + 歌词封面的具体情况。"""
    lines = [f"匹配状态：{state_text(track)}", f"歌词：{track.lyrics_state}", f"封面：{track.cover_state}"]
    if track.match_note:
        lines.append(track.match_note)
    if track.error:
        lines.append(f"错误：{track.error}")
    return "\n".join(lines)


def warn_tag(track: Track) -> tuple[str, str]:
    """警告列：("!", 颜色) / ("?", 颜色) / ("", "")。

    `!` 红色表示会挡住处理（缺歌名歌手、没有匹配结果、写入失败）；
    `?` 黄色表示能处理但值得看一眼（缺歌手、歌名是猜的、时长对不上等）。
    """
    level = track.warning_level
    if level == "error":
        return "!", "#f07171"
    if level == "warn":
        return "?", "#e2b64e"
    return "", ""


def warn_tooltip(track: Track) -> str:
    """警告列的悬停说明：把能总结出原因的问题逐条写出来。"""
    items = track.warning_list()
    if not items:
        return "一切正常，可以放心处理"
    lines = []
    for level, text in items:
        lines.append(("⚠ " if level == "error" else "· ") + text)
    return "\n".join(lines)
