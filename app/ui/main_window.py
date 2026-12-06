"""主窗口：按「扫描 → 分类 → 批量搜候选 → 悬停选结果 → 写入」的流程组织。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QPoint,
    QRect,
    QTimer,
    QUrl,
    Qt,
)
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.batch import (
    attach_folder_covers,
    attach_local_lyrics_bulk,
    clear_outputs,
    plan_outputs,
    preview_text,
    refresh_tag_state,
)
from ..core.config import (
    Settings,
    default_plugin_dir,
    load_settings,
    repair_mojibake,
    save_settings,
)
from ..core.lyrics import lyrics_line_count, tidy_lyrics
from ..core.session import (
    clear_session,
    diff_with_disk,
    load_session,
    save_session,
)
from ..core.models import (
    MATCH_AUTO,
    MATCH_CHOSEN,
    MATCH_DONE,
    MATCH_NEED,
    MATCH_NONE,
    MATCH_PENDING,
    Track,
)
from ..core.online import LyricService, SongHit
from ..core.tagger import extract_cover_bytes
from ..core.workers import (
    ApplyHitWorker,
    BatchMatchWorker,
    PluginLoadWorker,
    ScanWorker,
    WriteWorker,
)
from .dialogs import AboutDialog, PluginDialog
from .theme import DARK_QSS
from .widgets import (
    BORDER_STATES,
    COL_ARTIST,
    COL_CAND,
    COL_COVER,
    COL_DURATION,
    COL_FORMAT,
    COL_INDEX,
    COL_LYRIC,
    COL_MARK,
    COL_TITLE,
    COL_WARN,
    CandidatePopup,
    CoverPreview,
    MatchTable,
    cand_text,
    cover_tag,
    format_duration,
    lyric_tag,
    mark_color,
    mark_text,
    state_text,
    warn_tag,
    warn_tooltip,
    state_tooltip,
)

BUSY_MATCHING = "搜索中…"
BUSY_WRITING = "写入中…"


class MainWindow(QMainWindow):
    """应用主窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("歌曲补全")
        self.resize(1360, 820)
        self.setMinimumSize(1080, 620)

        self.settings: Settings = load_settings()
        self.tracks: List[Track] = []
        self.service = LyricService()
        self.plugins: list = []

        self._row_busy: dict[int, str] = {}
        self._queue: list[tuple[Track, int]] = []
        self._batch_running = False
        self._current_row: int = -1
        self._hover_row: int = -1
        self._popup_row: int = -1
        self._scan_worker: Optional[ScanWorker] = None
        self._match_worker: Optional[BatchMatchWorker] = None
        self._apply_worker: Optional[ApplyHitWorker] = None
        self._write_worker: Optional[WriteWorker] = None
        self._plugin_worker: Optional[PluginLoadWorker] = None
        self._loading_detail = False
        # 没有音源时引导导入，只自动弹一次
        self._plugin_prompted = False

        self.setStyleSheet(DARK_QSS)
        self._build_ui()
        self._update_stats()

        self._popup_timer = QTimer(self)
        self._popup_timer.setSingleShot(True)
        self._popup_timer.setInterval(380)
        self._popup_timer.timeout.connect(self._show_popup)

        # 弹层只在「这一行 + 中间通道 + 弹层本身」这块范围内有效：
        # 鼠标从行里往弹层挪的时候会经过别的行，不能一离开那一行就关，
        # 否则永远点不到候选。范围判定统一在 _cursor_in_popup_zone 里。
        self._popup_watch = QTimer(self)
        self._popup_watch.setInterval(90)
        self._popup_watch.timeout.connect(self._watch_popup)

        # 离开范围后的缓冲：鼠标可能正从别的行上穿过去，给够时间
        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.setInterval(400)
        self._leave_timer.timeout.connect(self._recheck_after_leave)

        # 会话自动保存：任何状态变化后 1.5 秒落盘一次
        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._session_timer.setInterval(1500)
        self._session_timer.timeout.connect(self._save_session)

        # 歌名/歌手闪一闪：提示「搜到的结果时长全对不上，多半是名字读反了」
        self._flash_on = False
        self._flash_left = 0
        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(460)
        self._flash_timer.timeout.connect(self._tick_flash)

        QTimer.singleShot(200, self._load_plugins)
        QTimer.singleShot(400, self._restore_session)

    # ================================================================ 界面
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16, 14, 16, 10)
        body_layout.setSpacing(10)
        body_layout.addWidget(self._build_toolbar())

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self._build_table())
        splitter.addWidget(self._build_detail())
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 4)
        splitter.setSizes([420, 330])
        splitter.setChildrenCollapsible(False)
        body_layout.addWidget(splitter, 1)
        body_layout.addWidget(self._build_progress())
        outer.addWidget(body, 1)

    # ---------------------------------------------------------------- 侧栏
    def _build_sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("SideBar")
        side.setFixedWidth(236)

        outer = QVBoxLayout(side)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("SideScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        inner = QWidget()
        inner.setObjectName("SideBar")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(6)
        scroll.setWidget(inner)

        brand = QLabel("🐋 歌曲补全")
        brand.setObjectName("Brand")
        layout.addWidget(brand)
        sub = QLabel("歌词 · 封面 批量写入")
        sub.setObjectName("BrandSub")
        layout.addWidget(sub)

        layout.addWidget(self._section("一、添加音乐（可多个）"))
        layout.addWidget(self._btn("＋ 添加文件", self._pick_files))
        layout.addWidget(self._btn("📁 添加文件夹", self._pick_folder, ghost=True))

        self.src_list = QListWidget()
        self.src_list.setObjectName("SrcList")
        self.src_list.setFixedHeight(84)
        self.src_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.src_list.setTextElideMode(Qt.ElideMiddle)
        self.src_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.src_list.setToolTip("选中后点「移除选中」，或直接双击、按 Delete 键移除")
        self.src_list.itemDoubleClicked.connect(self._on_src_double)
        self.src_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.src_list.customContextMenuRequested.connect(self._on_src_menu)
        # Delete 键也能移除选中项
        for key in ("Delete", "Backspace"):
            shortcut = QShortcut(QKeySequence(key), self.src_list)
            shortcut.setContext(Qt.WidgetShortcut)
            shortcut.activated.connect(self._remove_source)
        layout.addWidget(self.src_list)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_scan = self._btn("扫描全部", self._scan_sources, primary=True)
        row.addWidget(self.btn_scan, 1)
        self.btn_clear_tracks = self._btn("清空歌曲", self._clear_tracks, ghost=True)
        row.addWidget(self.btn_clear_tracks)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_remove_src = self._btn("移除选中", self._remove_source, ghost=True)
        row2.addWidget(self.btn_remove_src, 1)
        self.btn_clear_src = self._btn("清空文件夹", self._clear_sources, ghost=True)
        row2.addWidget(self.btn_clear_src, 1)
        layout.addLayout(row2)
        self._restore_sources()
        self._sync_source_buttons()

        layout.addWidget(self._section("二、输出"))
        self.copy_out = QCheckBox("复制到输出文件夹")
        self.copy_out.setToolTip("勾选后：源文件原样保留，改好的副本写到输出文件夹里")
        self.copy_out.setChecked(bool(self.settings.output_dir))
        self.copy_out.stateChanged.connect(self._on_copy_mode_changed)
        layout.addWidget(self.copy_out)

        self.out_label = QLabel(self._out_label_text())
        self.out_label.setObjectName("StatusText")
        self.out_label.setWordWrap(False)
        self.out_label.setToolTip(self.settings.output_dir or "未设置")
        layout.addWidget(self.out_label)
        layout.addWidget(self._btn("选择输出文件夹", self._pick_output_dir, ghost=True))

        layout.addWidget(self._section("三、处理"))
        self.btn_match = self._btn(
            "① 批量在线匹配", self._batch_match, primary=True,
            tip="只搜候选，不动文件。搜完把鼠标停在某一行，就能看到这一首的候选。",
        )
        layout.addWidget(self.btn_match)
        self.btn_accept = self._btn(
            "② 采纳置顶并写入", self._accept_all_top, primary=True,
            tip="每首都直接采用排第一的候选，取歌词 + 封面并写进文件。"
                "想自己挑，就别点这个，改用鼠标悬停逐首点选。",
        )
        layout.addWidget(self.btn_accept)
        self.btn_write = self._btn(
            "③ 写入已挂好的歌词封面", self._write_all,
            tip="不联网，只把已经准备好的内容写进文件：同名的 .lrc 歌词、"
                "同目录的 cover/folder 图片，以及你手动选过的候选。",
        )
        layout.addWidget(self.btn_write)
        layout.addWidget(self._btn("用文件名补歌名歌手", self._fill_from_filename, ghost=True))

        layout.addSpacing(4)
        # 统计压成一行文字，占位小、不挤
        self.stats_label = QLabel("还没有歌曲")
        self.stats_label.setObjectName("StatsLine")
        self.stats_label.setWordWrap(True)
        self.stats_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.stats_label.setToolTip("")
        layout.addWidget(self.stats_label)

        layout.addStretch(1)

        # 底部：音源状态（一行，细节放 tooltip）+ 两个小链接按钮
        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.plugin_label = QLabel("音源：加载中…")
        self.plugin_label.setObjectName("StatusText")
        self.plugin_label.setWordWrap(False)
        self.plugin_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.plugin_label.mousePressEvent = lambda _event: self._open_plugins()
        footer.addWidget(self.plugin_label, 1)
        link_style = "background:transparent;border:none;color:#5f7288;font-size:11px;padding:2px;"
        for text, slot in (("音源", self._open_plugins), ("关于", self._open_about)):
            link = QPushButton(text)
            link.setCursor(Qt.PointingHandCursor)
            link.setStyleSheet(link_style)
            link.clicked.connect(slot)
            footer.addWidget(link, 0)
        layout.addLayout(footer)
        return side

    def _out_label_text(self) -> str:
        folder = self.settings.output_dir
        if not folder:
            return "未设置：直接改源文件"
        if not self.copy_out.isChecked():
            return "未启用：直接改源文件"
        name = Path(folder).name or folder
        return f"输出：{name}（保留子目录）"

    def _on_copy_mode_changed(self) -> None:
        if not hasattr(self, "detail_title"):
            return
        if self.copy_out.isChecked() and not self.settings.output_dir:
            # 没设过输出目录就先取消勾选，选完目录再勾回来
            self.copy_out.blockSignals(True)
            self.copy_out.setChecked(False)
            self.copy_out.blockSignals(False)
            self._pick_output_dir()
            if not self.settings.output_dir:
                self.out_label.setText(self._out_label_text())
                return
            self.copy_out.blockSignals(True)
            self.copy_out.setChecked(True)
            self.copy_out.blockSignals(False)
        self.out_label.setText(self._out_label_text())
        self._refresh_output_plan()

    def _pick_output_dir(self) -> None:
        start = self.settings.output_dir or self.settings.last_folder or ""
        folder = QFileDialog.getExistingDirectory(self, "选择输出文件夹", start)
        if not folder:
            return
        self.settings.output_dir = folder
        save_settings(self.settings)
        self.copy_out.blockSignals(True)
        self.copy_out.setChecked(True)
        self.copy_out.blockSignals(False)
        self.out_label.setText(self._out_label_text())
        self.out_label.setToolTip(folder)
        self._refresh_output_plan()

    def _output_dir(self) -> Optional[Path]:
        if not self.copy_out.isChecked():
            return None
        folder = repair_mojibake(self.settings.output_dir or "")
        if not folder:
            return None
        if folder != self.settings.output_dir:
            # 配置里存的是错编码路径，用还原后的；顺手把配置修回去
            self.settings.output_dir = folder
            save_settings(self.settings)
        try:
            path = Path(folder)
        except (OSError, ValueError):
            return None
        # 目录不存在就建出来；建不出来说明路径坏了，宁可退回原地写入并提示
        if not path.is_dir():
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError:
                return None
        return path

    def _ensure_output_plan(self) -> None:
        """复制模式下，确保每首歌都有输出落点；缺失就立刻重算。"""
        out = self._output_dir()
        if out is None or not self.tracks:
            return
        if all(t.out_path is not None for t in self.tracks):
            return
        plan_outputs(self.tracks, out)

    def _refresh_output_plan(self) -> None:
        """按当前设置重新计算每首歌写到哪儿。"""
        out = self._output_dir()
        if self.copy_out.isChecked() and out is None:
            # 勾了复制却没有可用目录：绝不能悄悄改写源文件
            self._say(
                "输出文件夹不可用，已改为直接写源文件",
                f"设置里的输出目录：{self.settings.output_dir or '（空）'}\n"
                "请重新点「选择输出文件夹」。",
            )
            self.out_label.setText("输出目录无效：将直接改源文件")
        if out is None or not self.tracks:
            clear_outputs(self.tracks)
        else:
            plan_outputs(self.tracks, out)
        self._rebuild_table()
        current = self._track_at(self._current_row)
        if current is not None:
            self._show_track(current)

    def _on_tolerance_changed(self, value: float) -> None:
        self.settings.duration_tolerance = float(value)
        save_settings(self.settings)

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    @staticmethod
    def _btn(
        text: str,
        slot,
        primary: bool = False,
        ghost: bool = False,
        tip: str = "",
    ) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(slot)
        if primary:
            button.setObjectName("Primary")
            button.setMinimumHeight(36)
        elif ghost:
            button.setObjectName("Ghost")
        if tip:
            button.setToolTip(tip)
        return button

    # ---------------------------------------------------------------- 工具栏
    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("ToolBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选：输入歌名或歌手…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFixedWidth(240)
        self.filter_edit.textChanged.connect(self._rebuild_table)
        layout.addWidget(self.filter_edit)

        self.state_filter = QComboBox()
        self.state_filter.addItems(["全部", "需补充信息", "已匹配未选", "已写入", "无结果"])
        self.state_filter.currentIndexChanged.connect(self._rebuild_table)
        layout.addWidget(self.state_filter)

        tol_label = QLabel("时长容差")
        tol_label.setObjectName("StatusText")
        layout.addWidget(tol_label)
        self.tol_spin = QDoubleSpinBox()
        self.tol_spin.setRange(5.0, 600.0)
        self.tol_spin.setSingleStep(5.0)
        self.tol_spin.setDecimals(0)
        self.tol_spin.setSuffix(" 秒")
        self.tol_spin.setValue(float(self.settings.duration_tolerance or 90.0))
        self.tol_spin.setToolTip(
            "本地时长与音源时长相差超过这个秒数就不列为候选。\n"
            "几分钟的歌不会被一分钟不到的结果顶掉。默认 90 秒。"
        )
        self.tol_spin.valueChanged.connect(self._on_tolerance_changed)
        layout.addWidget(self.tol_spin)

        layout.addStretch(1)

        # 多选：Ctrl+A 全选、Ctrl 点加选、Shift 点选一段、表格空白处可直接框选
        self.btn_all = self._btn("全选", self._select_all_rows, ghost=True)
        self.btn_invert = self._btn("反选", self._invert_selection, ghost=True)
        self.btn_none = self._btn("取消选择", self._clear_selection, ghost=True)
        for button in (self.btn_all, self.btn_invert, self.btn_none):
            button.setToolTip("Ctrl+A 全选 · Ctrl 点加选 · Shift 点选一段 · 表格空白处拖动框选")
            layout.addWidget(button)

        self.only_audio = QCheckBox("仅显示未写入")
        self.only_audio.stateChanged.connect(self._rebuild_table)
        layout.addWidget(self.only_audio)

        self.cover_keep = QCheckBox("已有封面不替换")
        self.cover_keep.setChecked(True)
        layout.addWidget(self.cover_keep)

        self._tb_hint = QLabel("悬停某行可查看候选，点一条即写入")
        self._tb_hint.setObjectName("StatusText")
        layout.addWidget(self._tb_hint)
        self._toolbar = bar
        return bar

    def resizeEvent(self, event) -> None:
        """窗口变窄时按优先级收起工具栏上的次要控件，别让它挤出边界。"""
        super().resizeEvent(event)
        width = self.width()
        hint = getattr(self, "_tb_hint", None)
        if hint is not None:
            hint.setVisible(width >= 1240)
        narrow = width < 1120
        for name in ("btn_invert", "btn_none"):
            button = getattr(self, name, None)
            if button is not None:
                button.setVisible(not narrow)
        edit = getattr(self, "filter_edit", None)
        if edit is not None:
            edit.setFixedWidth(240 if width >= 1240 else 150)

    # ---------------------------------------------------------------- 表格
    def _build_table(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.table = MatchTable()
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.table.files_dropped.connect(self._on_dropped)
        self.table.row_hovered.connect(self._on_row_hovered)
        self.table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self.table, 1)

        # 表格上的快捷键：全选 / 取消选择
        for key, slot in (
            ("Ctrl+A", self._select_all_rows),
            ("Ctrl+Shift+A", self._clear_selection),
        ):
            shortcut = QShortcut(QKeySequence(key), self.table)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        self.popup = CandidatePopup(self)
        self.popup.chosen.connect(self._on_popup_chosen)
        return wrap

    # ---------------------------------------------------------------- 详情
    def _build_detail(self) -> QWidget:
        card = QFrame()
        card.setObjectName("DetailCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(14)

        # 左：封面
        left = QVBoxLayout()
        left.setSpacing(6)
        self.detail_cover = CoverPreview(150)
        left.addWidget(self.detail_cover, 0, Qt.AlignHCenter)
        left.addWidget(self._btn("取同目录封面", self._use_folder_cover, ghost=True))
        left.addWidget(self._btn("选本地图片", self._choose_cover, ghost=True))
        left.addStretch(1)
        layout.addLayout(left)

        # 中：信息表单
        mid = QVBoxLayout()
        mid.setSpacing(7)
        self.detail_title = QLabel("未选择歌曲")
        self.detail_title.setObjectName("DetailTitle")
        self.detail_title.setWordWrap(True)
        mid.addWidget(self.detail_title)

        self.detail_meta = QLabel("")
        self.detail_meta.setObjectName("StatusText")
        self.detail_meta.setWordWrap(True)
        mid.addWidget(self.detail_meta)

        form = QHBoxLayout()
        form.setSpacing(8)
        form.addWidget(QLabel("歌名"))
        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText("填写歌名")
        self.edit_title.textChanged.connect(self._on_meta_edited)
        form.addWidget(self.edit_title, 1)

        form.addWidget(QLabel("歌手"))
        self.edit_artist = QLineEdit()
        self.edit_artist.setPlaceholderText("填写歌手")
        self.edit_artist.textChanged.connect(self._on_meta_edited)
        form.addWidget(self.edit_artist, 1)

        self.btn_swap = QPushButton("⇄")
        self.btn_swap.setObjectName("SwapBtn")
        self.btn_swap.setFixedSize(30, 26)
        self.btn_swap.setToolTip("歌名与歌手互换（标签里的信息有可能是反的）")
        self.btn_swap.setCursor(Qt.PointingHandCursor)
        self.btn_swap.clicked.connect(self._swap_meta)
        form.addWidget(self.btn_swap)
        mid.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self._btn("用此信息匹配这首", self._match_current, primary=True))
        actions.addWidget(self._btn("只写这一首", self._write_current, ghost=True))
        actions.addStretch(1)
        mid.addLayout(actions)

        self.cand_label = QLabel("候选结果（点一条即写入歌词与封面）")
        self.cand_label.setObjectName("SectionTitle")
        mid.addWidget(self.cand_label)

        self.cand_list = QListWidget()
        self.cand_list.setAlternatingRowColors(True)
        self.cand_list.setMinimumHeight(96)
        self.cand_list.itemClicked.connect(self._on_candidate_clicked)
        mid.addWidget(self.cand_list, 1)
        layout.addLayout(mid, 1)

        # 右：歌词
        right = QVBoxLayout()
        right.setSpacing(6)
        self.lyric_label = QLabel("歌词预览")
        self.lyric_label.setObjectName("SectionTitle")
        right.addWidget(self.lyric_label)
        self.lyric_view = QTextEdit()
        self.lyric_view.setReadOnly(True)
        self.lyric_view.setMinimumWidth(300)
        right.addWidget(self.lyric_view, 1)
        layout.addLayout(right, 1)

        self._set_detail_enabled(False)
        return card

    def _set_detail_enabled(self, enabled: bool) -> None:
        for widget in (
            self.edit_title,
            self.edit_artist,
            self.btn_swap,
            self.detail_cover,
            self.cand_list,
        ):
            widget.setEnabled(enabled)

    # ---------------------------------------------------------------- 进度条
    def _build_progress(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(8)
        layout.addWidget(self.progress, 1)
        self.progress_text = QLabel("就绪")
        self.progress_text.setObjectName("StatusText")
        self.progress_text.setMinimumWidth(260)
        self.progress_text.setToolTip("")
        layout.addWidget(self.progress_text)
        return bar

    def _say(self, message: str, detail: str = "", timeout: int = 0) -> None:
        """把提示写进底部进度区（没有独立状态栏）。

        短句走 progress_text；长一点的说明放 tooltip，避免把布局撑歪。
        """
        text = message.replace("\n", " ").strip()
        if len(text) > 60:
            text = text[:58] + "…"
        self.progress_text.setText(text)
        self.progress_text.setToolTip(detail or message)

    # ================================================================ 插件
    def _load_plugins(self) -> None:
        directories = [Path(p) for p in self.settings.plugin_dirs] if self.settings.plugin_dirs else [
            default_plugin_dir()
        ]
        self._plugin_worker = PluginLoadWorker(self.service, directories, self)
        self._plugin_worker.finished_ok.connect(self._on_plugins_loaded)
        self._plugin_worker.failed.connect(self._on_plugins_failed)
        self._plugin_worker.start()

    def _on_plugins_loaded(self, plugins) -> None:
        self.plugins = plugins
        usable = [p for p in plugins if getattr(p, "ok", False)]
        if usable:
            names = "、".join(p.name or p.platform for p in usable)
            self.plugin_label.setText(f"音源 {len(usable)} 个可用")
            self.plugin_label.setToolTip(names)
            self.plugin_label.setStyleSheet("color:#57d38c; font-size:11px;")
        else:
            self.plugin_label.setText("还没有音源 · 点这里导入" if not plugins else "音源 0 个可用")
            self.plugin_label.setToolTip(
                "点这里打开音源设置，用「导入音源文件」把 .plugin.js 或 zip 加进来"
            )
            self.plugin_label.setStyleSheet(
                "color:#f0a04a; font-size:11px; background:transparent;"
            )
            self.plugin_label.setCursor(Qt.PointingHandCursor)
        self._say(f"已加载 {len(usable)} 个音源插件")

    def _on_plugins_failed(self, message: str) -> None:
        self.plugin_label.setText("音源加载失败")
        self.plugin_label.setToolTip(message)
        self.plugin_label.setStyleSheet("color:#f07171; font-size:11px;")

    def _open_plugins(self) -> None:
        dialog = PluginDialog(self.settings, self.plugins, self)
        if dialog.exec():
            self.settings = load_settings()
            self._load_plugins()

    def _open_about(self) -> None:
        AboutDialog(self).exec()

    def _restore_sources(self) -> None:
        for folder in self.settings.source_roots:
            if Path(folder).is_dir():
                self._append_source_row(folder)

    def _append_source_row(self, folder: str) -> bool:
        """往列表里加一个源文件夹；已经加过就跳过（返回 False）。

        这里必须去重：_restore_sources() 与 _restore_session() 会先后各加一遍，
        不去重的话每启动一次列表就多一份，越攒越多。
        """
        if self._source_index(folder) is not None:
            return False
        item = QListWidgetItem(Path(folder).name or folder)
        item.setData(Qt.UserRole, folder)
        item.setToolTip(folder)
        self.src_list.addItem(item)
        return True

    def _norm_path(self, folder: str) -> str:
        """Windows 路径归一化（大小写、斜杠、结尾分隔符）。"""
        try:
            return os.path.normcase(os.path.normpath(folder))
        except (OSError, ValueError):
            return folder

    def _source_index(self, folder: str) -> Optional[int]:
        """已经存在的源文件夹在第几行，没有返回 None。"""
        target = self._norm_path(folder)
        for i in range(self.src_list.count()):
            item = self.src_list.item(i)
            existing = item.data(Qt.UserRole) or item.text()
            if self._norm_path(existing) == target:
                return i
        return None

    def _source_folders(self) -> list[str]:
        return [
            self.src_list.item(i).data(Qt.UserRole) or self.src_list.item(i).text()
            for i in range(self.src_list.count())
        ]

    def _add_source(self, folder: str) -> bool:
        folder = str(Path(folder))
        if self._source_index(folder) is not None:
            return False
        if not self._append_source_row(folder):
            return False
        self.settings.source_roots = self._source_folders()
        save_settings(self.settings)
        self._sync_source_buttons()
        return True

    def _on_src_double(self, item: QListWidgetItem) -> None:
        row = self.src_list.row(item)
        self.src_list.takeItem(row)
        self.settings.source_roots = self._source_folders()
        save_settings(self.settings)
        self._sync_source_buttons()

    def _remove_source(self) -> None:
        """移除当前选中的那个源文件夹（多选时一并移除）。"""
        items = self.src_list.selectedItems()
        if not items:
            self._say("先在列表里点一个文件夹，再点「移除选中」")
            return
        for item in items:
            self.src_list.takeItem(self.src_list.row(item))
        self.settings.source_roots = self._source_folders()
        save_settings(self.settings)
        self._sync_source_buttons()
        self._say(f"已移除 {len(items)} 个源文件夹")

    def _clear_sources(self) -> None:
        """清空整个源文件夹列表（不动已经在列表里的歌曲）。"""
        if not self.src_list.count():
            return
        count = self.src_list.count()
        answer = QMessageBox.question(
            self,
            "清空源文件夹",
            f"要从列表里移除这 {count} 个源文件夹吗？\n"
            "（只会清空这个清单，硬盘上的文件不会动，已扫描到的歌曲也还在）",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.src_list.clear()
        self.settings.source_roots = []
        save_settings(self.settings)
        self._sync_source_buttons()
        self._say("源文件夹列表已清空")

    def _on_src_menu(self, pos: QPoint) -> None:
        """右键菜单：移除 / 在资源管理器里打开。"""
        item = self.src_list.itemAt(pos)
        if item is None:
            return
        self.src_list.setCurrentItem(item)
        menu = QMenu(self)
        act_remove = menu.addAction("移除这个文件夹")
        act_open = menu.addAction("在资源管理器里打开")
        chosen = menu.exec(self.src_list.mapToGlobal(pos))
        if chosen is act_remove:
            self._remove_source()
        elif chosen is act_open:
            folder = item.data(Qt.UserRole)
            if folder and Path(folder).is_dir():
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _sync_source_buttons(self) -> None:
        """没有源文件夹时把「扫描全部 / 移除选中 / 清空文件夹」置灰。"""
        if not hasattr(self, "src_list"):
            return
        has_src = self.src_list.count() > 0
        for name in ("btn_scan", "btn_remove_src", "btn_clear_src"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(has_src)
        clear_btn = getattr(self, "btn_clear_tracks", None)
        if clear_btn is not None:
            clear_btn.setEnabled(bool(self.tracks))

    def _scan_sources(self) -> None:
        folders = [Path(f) for f in self._source_folders()]
        folders = [p for p in folders if p.is_dir()]
        if not folders:
            QMessageBox.information(self, "提示", "先添加至少一个音乐文件夹。")
            return
        self._start_scan(folders)

    def _enabled_platforms(self):
        return self.settings.enabled_platforms or None

    # ================================================================ 添加文件
    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择音乐文件", self.settings.last_folder or "",
            "音频文件 (*.mp3 *.flac *.m4a)",
        )
        if paths:
            self.settings.last_folder = str(Path(paths[0]).parent)
            save_settings(self.settings)
            self._start_scan([Path(p) for p in paths])

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择音乐文件夹（可多次添加）", self.settings.last_folder or ""
        )
        if not folder:
            return
        self.settings.last_folder = folder
        added = self._add_source(folder)
        self._say(
            f"已加入源文件夹：{folder}" if added else "这个文件夹已经在列表里了"
        )

    def _on_dropped(self, paths: List[str]) -> None:
        items = [Path(p) for p in paths]
        for path in items:
            if path.is_dir():
                self._add_source(str(path))
        self._start_scan(items)

    def _start_scan(self, paths: List[Path]) -> None:
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return
        self.progress.setRange(0, 0)
        self.progress_text.setText("正在读取音乐文件…")
        self._scan_worker = ScanWorker(paths, recurse=self.settings.recurse_subdirs, parent=self)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished_ok.connect(self._on_scan_done)
        self._scan_worker.failed.connect(self._on_scan_failed)
        self._scan_worker.start()

    def _on_scan_progress(self, index: int, total: int, name: str) -> None:
        self.progress_text.setText(f"正在读取 {index}/{total}：{name}")

    def _on_scan_done(self, tracks: List[Track]) -> None:
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        existing = {str(t.path) for t in self.tracks}
        added = 0
        for track in tracks:
            if str(track.path) in existing:
                continue
            # 分类：自带歌名歌手 → 可自动匹配；缺信息 → 标记需补充
            track.classify()
            # 缺信息时先尝试用文件名猜，猜到了仍标记为「待确认」
            if track.needs_manual:
                track.fill_from_filename()
                if track.has_metadata:
                    track.match_note = "歌名歌手取自文件名，需确认"
                    track.match_state = MATCH_NEED
            self.tracks.append(track)
            added += 1
        self._refresh_output_plan()
        self._update_stats()
        self._sync_source_buttons()
        need = sum(1 for t in self.tracks if t.match_state == MATCH_NEED)
        self.progress_text.setText(f"已添加 {added} 首，共 {len(self.tracks)} 首")
        if need:
            self._say(
                f"{need} 首缺少歌名或歌手，选中后在下方填写，再点「用此信息匹配这首」"
            )
        else:
            self._say("信息齐全，可以点「① 批量在线匹配」")

    def _on_scan_failed(self, message: str) -> None:
        self.progress.setRange(0, 100)
        self.progress_text.setText("读取失败")
        QMessageBox.warning(self, "读取失败", message)

    def _clear_tracks(self) -> None:
        if not self.tracks:
            return
        clear_outputs(self.tracks)
        self.tracks.clear()
        self._row_busy.clear()
        self._current_row = -1
        self._rebuild_table()
        self._update_stats()
        self._show_track(None)
        self.progress_text.setText("就绪")
        self._sync_source_buttons()

    # ================================================================ 表格渲染
    def _visible_tracks(self) -> List[tuple[int, Track]]:
        keyword = self.filter_edit.text().strip().lower()
        mode = self.state_filter.currentText()
        only_todo = self.only_audio.isChecked()
        rows: List[tuple[int, Track]] = []
        for index, track in enumerate(self.tracks):
            if keyword:
                blob = f"{track.title} {track.artist} {track.path.name}".lower()
                if keyword not in blob:
                    continue
            if only_todo and track.status == "已写入":
                continue
            if mode == "需补充信息" and track.match_state != MATCH_NEED:
                continue
            if mode == "已匹配未选" and track.match_state not in {MATCH_AUTO, MATCH_CHOSEN}:
                continue
            if mode == "已写入" and not (track.status == "已写入" or track.match_state == MATCH_DONE):
                continue
            if mode == "无结果" and track.match_state != MATCH_NONE:
                continue
            rows.append((index, track))
        return rows

    def _rebuild_table(self) -> None:
        if not hasattr(self, "table"):
            return
        rows = self._visible_tracks()
        self.table.setUpdatesEnabled(False)
        self.table.clearContents()
        self.table.setRowCount(len(rows))

        border_rows: list[int] = []
        for row, (index, track) in enumerate(rows):
            busy = self._row_busy.get(index, "")
            if not busy and track.match_state in BORDER_STATES:
                border_rows.append(row)

            mark_item = QTableWidgetItem(mark_text(track))
            mark_item.setTextAlignment(Qt.AlignCenter)
            mark_item.setForeground(QColor(mark_color(track)))
            mark_item.setToolTip(state_tooltip(track))
            font = mark_item.font()
            font.setBold(True)
            mark_item.setFont(font)
            self.table.setItem(row, COL_MARK, mark_item)

            idx_item = QTableWidgetItem(str(row + 1))
            idx_item.setTextAlignment(Qt.AlignCenter)
            idx_item.setForeground(QColor("#5f7288"))
            self.table.setItem(row, COL_INDEX, idx_item)

            flash = self._flash_color(track)
            title_normal = "#8b98ab" if not track.title else "#dbe3f0"
            title_item = QTableWidgetItem(track.title or track.path.stem)
            tip = [str(track.path)]
            if track.is_copy:
                tip.append(f"→ 输出到 {track.target_path}")
            if track.match_note:
                tip.append(track.match_note)
            if track.error:
                tip.append(track.error)
            if track.duration_mismatch:
                tip.append("搜到的结果时长全都对不上（正反两种顺序都试过了），可能是别的版本（现场、翻唱、试听）")
            title_item.setToolTip("\n".join(tip))
            title_item.setData(Qt.UserRole + 1, title_normal)
            title_item.setForeground(QColor(flash or title_normal))
            if flash:
                bold = title_item.font()
                bold.setBold(True)
                title_item.setFont(bold)
            self.table.setItem(row, COL_TITLE, title_item)

            artist_normal = "#8b98ab" if not track.artist else (
                "#e2b64e" if track.meta_from_file else "#dbe3f0"
            )
            artist_item = QTableWidgetItem(track.artist or "—")
            if track.duration_mismatch:
                artist_item.setToolTip("搜到的结果时长全都对不上（正反两种顺序都试过了），可能是别的版本")
            elif track.meta_from_file:
                artist_item.setToolTip("取自文件名，请确认")
            artist_item.setData(Qt.UserRole + 1, artist_normal)
            artist_item.setForeground(QColor(flash or artist_normal))
            if flash:
                bold = artist_item.font()
                bold.setBold(True)
                artist_item.setFont(bold)
            self.table.setItem(row, COL_ARTIST, artist_item)

            dur_item = QTableWidgetItem(format_duration(track.duration))
            dur_item.setTextAlignment(Qt.AlignCenter)
            dur_item.setForeground(QColor("#8b98ab"))
            self.table.setItem(row, COL_DURATION, dur_item)

            fmt_item = QTableWidgetItem(track.format_name or "—")
            fmt_item.setTextAlignment(Qt.AlignCenter)
            if track.format_note:
                fmt_item.setForeground(QColor("#e2b64e"))
                fmt_item.setToolTip(track.format_note + "\n已按真实格式处理，不影响写入。")
            self.table.setItem(row, COL_FORMAT, fmt_item)

            lyric_value, lyric_color = lyric_tag(track)
            lyric_item = QTableWidgetItem(lyric_value)
            lyric_item.setTextAlignment(Qt.AlignCenter)
            lyric_item.setForeground(QColor(lyric_color))
            lyric_item.setToolTip(f"歌词：{track.lyrics_state}")
            self.table.setItem(row, COL_LYRIC, lyric_item)

            cover_value, cover_color = cover_tag(track)
            cover_item = QTableWidgetItem(cover_value)
            cover_item.setTextAlignment(Qt.AlignCenter)
            cover_item.setForeground(QColor(cover_color))
            cover_item.setToolTip(f"封面：{track.cover_state}")
            self.table.setItem(row, COL_COVER, cover_item)

            cand_item = QTableWidgetItem(cand_text(track))
            cand_item.setTextAlignment(Qt.AlignCenter)
            cand_item.setForeground(QColor("#9fdcff" if track.candidates else "#5f7288"))
            cand_item.setToolTip(state_tooltip(track))
            self.table.setItem(row, COL_CAND, cand_item)

            warn_value, warn_color = warn_tag(track)
            warn_item = QTableWidgetItem(warn_value)
            warn_item.setTextAlignment(Qt.AlignCenter)
            warn_item.setForeground(QColor(warn_color))
            # 警告列不做悬停预览：那样会和候选弹层同时冒出来互相打架，只能点击查看
            if warn_value:
                font = warn_item.font()
                font.setBold(True)
                warn_item.setFont(font)
            self.table.setItem(row, COL_WARN, warn_item)

        self.table.set_border_rows(border_rows)
        self.table.setUpdatesEnabled(True)
        self._visible = rows
        self._queue_save()

    def _refresh_row(self, track_index: int) -> None:
        for row, (index, _track) in enumerate(getattr(self, "_visible", [])):
            if index == track_index:
                break
        else:
            return
        self._rebuild_table()

    # ================================================================ 选择
    def _selected_index(self) -> int:
        rows = getattr(self, "_visible", [])
        current = self.table.currentRow()
        if 0 <= current < len(rows):
            return rows[current][0]
        return -1

    def _on_selection(self) -> None:
        track = self._track_at(self._selected_index())
        if track is not None:
            self._show_track(track)

    def _selected_tracks(self) -> List[Track]:
        """表格里当前选中的那些歌（可能是多行，框选/Ctrl 点/Ctrl+A 都算）。"""
        rows = getattr(self, "_visible", [])
        picked = self.table.selectionModel().selectedRows() if rows else []
        result: List[Track] = []
        for index in sorted(picked, key=lambda m: m.row()):
            row = index.row()
            if 0 <= row < len(rows):
                result.append(rows[row][1])
        return result

    def _select_all_rows(self) -> None:
        if not self.table.rowCount():
            return
        self.table.selectAll()
        self._say(f"已选中全部 {self.table.rowCount()} 首（Ctrl 点可加选，Shift 点可选一段）")

    def _invert_selection(self) -> None:
        rows = getattr(self, "_visible", [])
        if not rows:
            return
        chosen = {t.path for t in self._selected_tracks()}
        model = self.table.selectionModel()
        selection = QItemSelection()
        for row, (_index, track) in enumerate(rows):
            if track.path in chosen:
                continue
            selection.select(self.table.model().index(row, 0), self.table.model().index(row, self.table.columnCount() - 1))
        model.select(selection, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self._say(f"已反选，当前选中 {len(self._selected_tracks())} 首")

    def _clear_selection(self) -> None:
        self.table.clearSelection()
        self._say("已取消选择")

    def _track_at(self, index: int) -> Optional[Track]:
        if 0 <= index < len(self.tracks):
            return self.tracks[index]
        return None

    # ------------------------------------------------------------ 警告列
    def _track_of_row(self, row: int) -> Optional[Track]:
        """表格行号 → Track（行会被筛选打乱，不能直接拿行号当索引）。"""
        rows = getattr(self, "_visible", [])
        if 0 <= row < len(rows):
            return rows[row][1]
        return None

    def _on_cell_clicked(self, row: int, column: int) -> None:
        if column != COL_WARN:
            return
        track = self._track_of_row(row)
        if track is None:
            return
        title = track.title or track.path.stem
        QMessageBox.information(
            self,
            "这一行的问题",
            f"《{title}》\n\n{warn_tooltip(track)}",
        )

    def _warn_count(self, level: str) -> int:
        return sum(1 for t in self.tracks if t.warning_level == level)

    def _show_track(self, track: Optional[Track]) -> None:
        self._loading_detail = True
        if track is None:
            self._set_detail_enabled(False)
            self.detail_title.setText("未选择歌曲")
            self.detail_meta.setText("在左侧添加音乐，或在表格中选中一首")
            self.edit_title.clear()
            self.edit_artist.clear()
            self.detail_cover.clear_image()
            self.lyric_view.clear()
            self.cand_list.clear()
            self._loading_detail = False
            return

        self._set_detail_enabled(True)
        self._current_row = self.tracks.index(track) if track in self.tracks else -1
        self.detail_title.setText(track.path.name)
        bits = [
            f"格式 {track.format_name}",
            f"时长 {format_duration(track.duration)}",
            f"歌词 {'有' if track.has_lyrics else '无'}",
            f"封面 {'有' if (track.has_cover or track.cover_bytes) else '无'}",
        ]
        if track.format_note:
            bits.append(track.format_note)
        if track.is_copy:
            bits.append(f"输出 → {track.target_path}")
        elif self._output_dir() is not None:
            bits.append(f"就地改源文件 → {track.target_path}")
        self.detail_meta.setText(" · ".join(bits))
        self.detail_meta.setToolTip(
            f"源文件：{track.path}\n写入位置：{track.target_path}"
        )
        self.edit_title.setText(track.title)
        self.edit_artist.setText(track.artist)

        cover = track.cover_bytes
        if not cover:
            found = extract_cover_bytes(track.path)
            if found:
                cover = found[0]
        self.detail_cover.set_image(cover, "无封面")

        text = track.lyrics or ""
        if not text:
            self.lyric_view.setPlainText("（暂无歌词）")
            self.lyric_label.setText("歌词预览")
        else:
            lines = lyrics_line_count(text)
            self.lyric_label.setText(f"歌词预览 · {lines} 行")
            self.lyric_view.setPlainText(text[:4000])

        self._fill_candidates(track)
        self._loading_detail = False

    def _fill_candidates(self, track: Track) -> None:
        self.cand_list.clear()
        if not track.candidates:
            item = QListWidgetItem("（还没有候选，点「① 批量在线匹配」或「用此信息匹配这首」）")
            item.setForeground(QColor("#5f7288"))
            self.cand_list.addItem(item)
            return
        for index, hit in enumerate(track.candidates):
            mark = "★ " if index == 0 else "· "
            item = QListWidgetItem(
                f"{mark}[{hit.platform}] {hit.title} — {hit.artist}  ({hit.duration_text})"
            )
            item.setData(Qt.UserRole, index)
            item.setToolTip(f"{hit.album or '未知专辑'}\n音源 {hit.platform}")
            if track.chosen is not None and hit is track.chosen:
                item.setBackground(QColor("#1b3a5c"))
                item.setForeground(QColor("#9fdcff"))
            self.cand_list.addItem(item)

    # ================================================================ 悬停候选
    def _popup_zone(self) -> List[QRect]:
        """鼠标算作「还在和候选打交道」的范围。

        包含三块：这一行本身、弹层本身、以及两者之间的那段纵向通道
        （弹层挂在行下方，鼠标往下挪的一瞬间会经过别的行，不能算离开）。
        """
        rects: List[QRect] = []
        if not self.popup.isVisible():
            return rects
        pop = self.popup.frameGeometry()
        rects.append(pop)
        row = self._popup_row
        if row < 0 or row >= self.table.rowCount():
            return rects
        local = self.table.row_rect(row)
        if not local.isValid():
            return rects
        top_left = self.table.viewport().mapToGlobal(local.topLeft())
        row_rect = QRect(top_left, local.size())
        rects.append(row_rect)
        left = max(row_rect.left(), pop.left())
        right = min(row_rect.right(), pop.right())
        if right > left:
            top = min(row_rect.bottom(), pop.top()) - 4
            bottom = max(row_rect.top(), pop.bottom()) + 4
            rects.append(QRect(left, top, right - left, bottom - top))
        return rects

    def _cursor_in_popup_zone(self) -> bool:
        cursor = QCursor.pos()
        return any(rect.contains(cursor) for rect in self._popup_zone())

    def _on_row_hovered(self, row: int) -> None:
        previous = self._hover_row
        self._hover_row = row
        if row < 0:
            self._popup_timer.stop()
            # 挪出表格了：只有在弹层范围外才算离开，鼠标是往弹层里去就留着
            if self.popup.isVisible() and not self._cursor_in_popup_zone():
                self._candidate_leaving()
            return
        if row == self._popup_row and self.popup.isVisible():
            return
        self._popup_timer.stop()
        self._popup_timer.start()
        if previous != row and self.popup.isVisible():
            # 换了一行：别立刻关，给鼠标从这一行挪到弹层的时间
            if not self._cursor_in_popup_zone():
                self._candidate_leaving()

    def _show_popup(self) -> None:
        row = self._hover_row
        if row < 0 or row >= self.table.rowCount():
            return
        track = self._track_at(self._visible_track_index(row))
        if track is None:
            return
        if not track.candidates:
            return
        self._leave_timer.stop()
        self._popup_row = row
        # 弹层挂在这一行的外面（下方优先），不要压住这一行自己的信息
        local = self.table.row_rect(row)
        if local.isValid():
            top_left = self.table.viewport().mapToGlobal(local.topLeft())
            anchor = QRect(top_left, local.size())
        else:
            anchor = QRect(QCursor.pos(), QCursor.pos())
        self.popup.show_for(track, anchor)
        self._popup_watch.start()

    def _hide_popup(self) -> None:
        self._leave_timer.stop()
        self._popup_watch.stop()
        if self.popup.isVisible():
            self.popup.hide()
        self._popup_row = -1

    def _watch_popup(self) -> None:
        """弹层只在「这一行 + 通道 + 弹层」这块范围里生效。"""
        if not self.popup.isVisible():
            self._popup_watch.stop()
            return
        if self._popup_row < 0:
            self._hide_popup()
            return
        if self._cursor_in_popup_zone():
            self._leave_timer.stop()
            return
        self._candidate_leaving()

    def _candidate_leaving(self) -> None:
        """离开范围：给 400ms 缓冲（鼠标穿过别的行去点候选的时间）。"""
        self._popup_watch.stop()
        self._leave_timer.start()

    def _recheck_after_leave(self) -> None:
        """缓冲结束时再确认一次：回到范围内就留着，否则收起。"""
        if not self.popup.isVisible():
            return
        if self._cursor_in_popup_zone():
            self._popup_watch.start()
            return
        self._hide_popup()

    def _visible_track_index(self, row: int) -> int:
        rows = getattr(self, "_visible", [])
        if 0 <= row < len(rows):
            return rows[row][0]
        return -1

    def _on_popup_chosen(self, candidate_index: int) -> None:
        track = self._track_at(self._visible_track_index(self._popup_row))
        if track is None:
            return
        self._hide_popup()
        self._apply_candidate(track, candidate_index)

    def _on_candidate_clicked(self, item: QListWidgetItem) -> None:
        track = self._track_at(self._current_row)
        if track is None:
            return
        index = item.data(Qt.UserRole)
        if index is None:
            return
        self._apply_candidate(track, int(index))

    # ================================================================ 匹配
    def _fill_from_filename(self) -> None:
        if not self.tracks:
            return
        changed = sum(1 for t in self.tracks if t.fill_from_filename())
        self._rebuild_table()
        self._update_stats()
        self._say(f"已用文件名补齐 {changed} 首（橙色歌手名请确认）")

    def _on_meta_edited(self) -> None:
        if self._loading_detail:
            return
        track = self._track_at(self._current_row)
        if track is None:
            return
        track.title = self.edit_title.text().strip()
        track.artist = self.edit_artist.text().strip()
        track.mark_touched()
        if track.has_metadata:
            if track.match_state == MATCH_NEED:
                track.match_state = MATCH_PENDING
            track.meta_from_file = False
        else:
            track.match_state = MATCH_NEED
        self._rebuild_table()
        self._update_stats()

    def _swap_meta(self) -> None:
        """歌名和歌手互换，然后按新信息重新匹配。"""
        track = self._track_at(self._current_row)
        if track is None:
            return
        title = self.edit_title.text().strip() or track.title
        artist = self.edit_artist.text().strip() or track.artist
        if not title and not artist:
            self._say("两个框都是空的，没有可互换的内容")
            return
        # 直接改 Track，再刷新界面，避免 textChanged 反复覆盖
        track.title = artist
        track.artist = title
        track.mark_touched()
        track.classify()
        track.candidates = []
        track.chosen = None
        track.meta_from_file = False
        # 用户亲手定过顺序了，自动纠正的标记作废
        track.swapped_order = False
        track.order_fixed = False
        track.match_note = "歌名歌手已互换，可重新匹配"
        self._show_track(track)
        self._rebuild_table()
        self._update_stats()
        self._say(
            f"已互换：歌名「{artist}」，歌手「{title}」"
        )

    def _action_scope(self) -> tuple[list[Track], bool]:
        """批量操作作用在哪些歌上。

        表格里选中了就用选中的（框选/Ctrl 点多选都算），
        一首都没选才用全部。返回 (歌曲列表, 是否只是选中部分)。
        """
        picked = self._selected_tracks()
        if picked:
            return picked, True
        return list(self.tracks), False

    def _batch_match(self) -> None:
        if not self.tracks:
            QMessageBox.information(self, "提示", "先添加音乐文件。")
            return
        if self._match_worker is not None and self._match_worker.isRunning():
            return
        scope, partial = self._action_scope()
        targets = [t for t in scope if t.has_metadata and t.status != "已写入"]
        if not targets:
            hint = "选中的这些歌" if partial else ""
            QMessageBox.information(
                self, "提示", f"{hint}没有可匹配的歌曲，请先补全歌名和歌手。"
            )
            return

        self._row_busy.clear()
        for track in targets:
            self._row_busy[self.tracks.index(track)] = BUSY_MATCHING
        self._rebuild_table()
        self.progress.setRange(0, len(targets))
        self.progress.setValue(0)
        self.btn_match.setEnabled(False)

        self._match_worker = BatchMatchWorker(
            self.service,
            targets,
            self._enabled_platforms(),
            limit=5,
            tolerance=self.settings.duration_tolerance,
            parent=self,
        )
        self._match_worker.track_done.connect(self._on_match_track)
        self._match_worker.progress.connect(self._on_match_progress)
        self._match_worker.finished_ok.connect(self._on_match_done)
        self._match_worker.start()

    def _on_match_track(self, index: int, track: Track, hits: list, note: str) -> None:
        real = self.tracks.index(track) if track in self.tracks else index
        self._row_busy.pop(real, None)
        track.candidates = list(hits)
        track.match_note = note
        if hits:
            track.match_state = MATCH_AUTO
            track.status = "待处理"
        else:
            track.match_state = MATCH_NONE
        self._rebuild_table()
        if self._current_row == real:
            self._fill_candidates(track)

    def _on_match_progress(self, index: int, total: int) -> None:
        self.progress.setValue(index)
        self.progress_text.setText(f"正在匹配 {index}/{total}")

    def _on_match_done(self, ok: int, empty: int) -> None:
        self.btn_match.setEnabled(True)
        self._row_busy.clear()
        self.progress.setValue(self.progress.maximum())
        self._rebuild_table()
        self._update_stats()
        self.progress_text.setText(f"匹配完成：{ok} 首有候选，{empty} 首无结果")
        flipped = sum(1 for t in self.tracks if t.duration_mismatch)
        if flipped:
            self._start_flash()
            self._say(
                f"{flipped} 首歌搜到的结果时长全对不上（正反顺序都试过了，多半是别的版本），已闪动标出"
            )
        else:
            self._say("把鼠标移到某首歌上，点候选里的任意一条即可写入")

    # ------------------------------------------------------------ 闪烁提示
    def _start_flash(self, rounds: int = 6) -> None:
        self._flash_left = rounds
        self._flash_on = False
        self._flash_timer.start()
        self._tick_flash()

    def _tick_flash(self) -> None:
        if self._flash_left <= 0:
            self._flash_timer.stop()
            self._flash_on = False
            self._repaint_flash()
            return
        self._flash_on = not self._flash_on
        self._flash_left -= 1
        self._repaint_flash()

    def _repaint_flash(self) -> None:
        """只改歌名/歌手两格的颜色，不重建整张表，免得卡。"""
        for row, (_index, track) in enumerate(getattr(self, "_visible", [])):
            if not track.duration_mismatch:
                continue
            flash = self._flash_color(track)
            for col in (COL_TITLE, COL_ARTIST):
                item = self.table.item(row, col)
                if item is None:
                    continue
                normal = item.data(Qt.UserRole + 1) or "#dbe3f0"
                item.setForeground(QColor(flash or normal))

    def _flash_color(self, track: Track) -> str:
        if not track.duration_mismatch or not getattr(self, "_flash_on", False):
            return ""
        return "#ffd166"

    def _match_current(self) -> None:
        track = self._track_at(self._current_row)
        if track is None:
            QMessageBox.information(self, "提示", "先在表格里选中一首歌。")
            return
        track.title = self.edit_title.text().strip()
        track.artist = self.edit_artist.text().strip()
        if not track.has_metadata:
            QMessageBox.warning(self, "缺信息", "歌名和歌手都要填写才能在线匹配。")
            return
        if self._match_worker is not None and self._match_worker.isRunning():
            return
        self._row_busy[self._current_row] = BUSY_MATCHING
        self._rebuild_table()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self._match_worker = BatchMatchWorker(
            self.service,
            [track],
            self._enabled_platforms(),
            limit=5,
            tolerance=self.settings.duration_tolerance,
            parent=self,
        )
        self._match_worker.track_done.connect(self._on_match_track)
        self._match_worker.progress.connect(self._on_match_progress)
        self._match_worker.finished_ok.connect(self._on_match_done)
        self._match_worker.start()

    # ================================================================ 应用候选
    def _apply_candidate(self, track: Track, candidate_index: int) -> None:
        if not (0 <= candidate_index < len(track.candidates)):
            return
        hit: SongHit = track.candidates[candidate_index]
        # 选的这条和上次写进去的内容一模一样：不再重复写，只提醒
        if track.same_as_written(hit):
            self._hide_popup()
            self._warn_already_written([track])
            return
        self._queue.append((track, candidate_index))
        self.popup.hide()
        self._pump_apply()

    def _pump_apply(self) -> None:
        if self._apply_worker is not None and self._apply_worker.isRunning():
            return
        if not self._queue:
            return
        track, candidate_index = self._queue.pop(0)
        if not (0 <= candidate_index < len(track.candidates)):
            QTimer.singleShot(0, self._pump_apply)
            return
        # 落点必须是最新的：复制模式下 out_path 缺失会误写原文件
        self._ensure_output_plan()
        hit: SongHit = track.candidates[candidate_index]
        real = self.tracks.index(track) if track in self.tracks else -1
        if real >= 0:
            self._row_busy[real] = BUSY_WRITING
        self._rebuild_table()
        self.progress_text.setText(f"正在写入：{track.display_name}")

        keep = self.cover_keep.isChecked()
        self._apply_worker = ApplyHitWorker(
            self.service, track, hit, self.settings.lyric_mode, keep, parent=self
        )
        self._apply_worker.progress.connect(self.progress_text.setText)
        self._apply_worker.finished_ok.connect(
            lambda source, wrote_cover, note, t=track, r=real: self._on_apply_done(
                t, r, source, wrote_cover
            )
        )
        self._apply_worker.failed.connect(lambda msg, r=real: self._on_apply_failed(r, msg))
        self._apply_worker.skipped.connect(
            lambda msg, t=track, r=real: self._on_apply_skipped(t, r, msg)
        )
        self._apply_worker.start()

    def _on_apply_skipped(self, track: Track, real: int, message: str) -> None:
        """已经写过、内容没改，没重复写。"""
        if real >= 0:
            self._row_busy.pop(real, None)
        self._rebuild_table()
        name = track.display_name
        self._say(f"没有重复写入：{name} · {message}")
        self.progress_text.setText(f"跳过重复写入：{name}")
        QTimer.singleShot(0, self._pump_apply)

    def _on_apply_done(self, track: Track, real: int, source: str, wrote_cover: bool) -> None:
        if real >= 0:
            self._row_busy.pop(real, None)
        track.match_state = MATCH_DONE
        track.status = "已写入"
        track.mark_written()
        self._rebuild_table()
        self._update_stats()
        if self._current_row == real:
            self._show_track(track)
        extra = "封面+歌词" if wrote_cover else "仅歌词（保留原封面）"
        self.progress_text.setText(f"已写入 {track.display_name}：{extra}")
        self._say(f"写入成功 · {source}")
        QTimer.singleShot(0, self._pump_apply)

    def _on_apply_failed(self, real: int, message: str) -> None:
        if real >= 0:
            self._row_busy.pop(real, None)
        self._rebuild_table()
        track = self._track_at(real)
        name = track.display_name if track else "这首歌"
        self._say(f"写入失败：{name} · {message}")
        self.progress_text.setText("写入失败")
        if not self._batch_running:
            QMessageBox.warning(self, "写入失败", f"{name}\n\n{message}")
        QTimer.singleShot(0, self._pump_apply)

    def _accept_all_top(self) -> None:
        """一键采纳每首歌的置顶候选，排队写入。"""
        scope, partial = self._action_scope()
        ready = [t for t in scope if t.candidates and t.status != "已写入"]
        if not ready:
            hint = "选中的这些歌" if partial else ""
            QMessageBox.information(
                self, "提示", f"{hint}还没有候选结果，先点「① 批量在线匹配」。"
            )
            return
        # 置顶结果和上次写进去的一模一样：跳过，不重复写
        targets = [t for t in ready if not t.same_as_written(t.candidates[0])]
        repeats = [t for t in ready if t.same_as_written(t.candidates[0])]
        if not targets:
            self._warn_already_written(repeats)
            return
        message = (
            f"将给 {len(targets)} 首歌写入各自置顶的候选结果（歌词 + 封面）。\n"
            "已有封面的会保留原封面。"
        )
        if repeats:
            message += f"\n\n另外 {len(repeats)} 首的置顶结果和上次写进去的一样，会跳过不重复写。"
        message += "\n继续吗？"
        answer = QMessageBox.question(
            self,
            "采纳置顶结果",
            message,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        self._batch_running = True
        self.progress.setRange(0, len(targets))
        self.progress.setValue(0)
        for track in targets:
            self._queue.append((track, 0))
        self._pump_apply()
        self._batch_total = len(targets)

        def check() -> None:
            if self._queue or (
                self._apply_worker is not None and self._apply_worker.isRunning()
            ):
                done = sum(
                    1 for t in self.tracks if t.status == "已写入"
                )
                self.progress.setValue(min(done, self.progress.maximum()))
                QTimer.singleShot(200, check)
            else:
                self._batch_running = False
                self.progress.setValue(self.progress.maximum())
                self._update_stats()
                self.progress_text.setText(
                    f"批量完成：{self.progress.maximum()} 首已处理"
                )

        QTimer.singleShot(200, check)

    # ================================================================ 封面
    def _use_folder_cover(self) -> None:
        track = self._track_at(self._current_row)
        if track is None:
            return
        hits = attach_folder_covers([track], override=True)
        if not hits:
            QMessageBox.information(self, "提示", "同目录没有找到 cover/folder/front 之类的图片。")
            return
        track.mark_touched()
        self.detail_cover.set_image(track.cover_bytes, "无封面")
        self._say(f"已取同目录封面：{track.cover_source}")

    def _choose_cover(self) -> None:
        track = self._track_at(self._current_row)
        if track is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择封面图片", "", "图片 (*.jpg *.jpeg *.png *.webp *.bmp)"
        )
        if not path:
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            QMessageBox.warning(self, "读取失败", str(exc))
            return
        from ..core.tagger import guess_cover_mime

        track.cover_bytes = data
        track.cover_mime = guess_cover_mime(data)
        track.cover_source = Path(path).name
        track.mark_touched()
        self.detail_cover.set_image(data)
        self._say("封面已选，点「只写这一首」或「③ 写入已挂好的歌词封面」生效")

    # ================================================================ 写入
    def _write_current(self) -> None:
        track = self._track_at(self._current_row)
        if track is None:
            return
        if track.unchanged_since_write:
            self._warn_already_written([track])
            return
        self._run_write([track])

    def _warn_already_written(self, tracks: List[Track]) -> None:
        """已经写过、内容没改：给个明确的警告，不重复写。"""
        names = "\n".join(f"· {t.display_name}" for t in tracks[:8])
        more = "" if len(tracks) <= 8 else f"\n…还有 {len(tracks) - 8} 首"
        self._say(f"没有重复写入：{len(tracks)} 首已经写过且内容没变")
        self.progress_text.setText("已写过，未重复写入")
        QMessageBox.warning(
            self,
            "已经写过，不再重复写入",
            f"下面这些歌已经写过一次标签，写完到现在内容没有任何改动：\n\n"
            f"{names}{more}\n\n"
            "为了不把文件反复改坏，这次不会重复写。\n"
            "真要重写，先换一条匹配结果，或者改一下歌词/封面再写。",
        )

    def _write_all(self) -> None:
        if not self.tracks:
            QMessageBox.information(self, "提示", "先添加音乐文件。")
            return
        scope, partial = self._action_scope()
        if partial:
            self._say(f"只处理选中的 {len(scope)} 首")
        # 状态可能是上一轮留下的，先按磁盘刷新一遍，避免该写的不写、不该写的反复写
        for track in scope:
            refresh_tag_state(track)
        # 先把同目录歌词/封面挂上（在线选过的不会被覆盖）
        attach_local_lyrics_bulk(scope, self.settings.lyric_mode)
        attach_folder_covers(scope, override=False)
        ready = [
            t for t in scope
            if (t.lyrics is not None) or (t.cover_bytes is not None)
        ]
        if not ready:
            QMessageBox.information(
                self,
                "没有可写的内容",
                "这些歌既没有挂上歌词，也没有选封面。\n\n"
                "可以先「① 批量在线匹配」搜候选，点一条结果；\n"
                "或者把同名的 .lrc 歌词文件和 cover.jpg 放进歌曲文件夹再点这里。",
            )
            return
        # 已经写过、内容又没改的，直接排除掉，不重复写
        targets = [t for t in ready if not t.unchanged_since_write]
        repeats = [t for t in ready if t.unchanged_since_write]
        if not targets:
            self._warn_already_written(repeats)
            return
        if repeats:
            answer = QMessageBox.question(
                self,
                "有一部分已经写过",
                f"这次要写 {len(targets)} 首。\n"
                f"另外 {len(repeats)} 首已经写过、内容没变，会被跳过（不重复写）。\n\n继续吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer != QMessageBox.Yes:
                return
        self._run_write(targets)

    def _run_write(self, targets: List[Track]) -> None:
        if self._write_worker is not None and self._write_worker.isRunning():
            return
        # 写入前按当前设置重新算一次落点，避免设置改过之后写到旧位置（或漏回原文件）
        self._refresh_output_plan()
        want_copy = self.copy_out.isChecked()
        where = self._output_dir()
        if want_copy and where is None:
            QMessageBox.warning(
                self,
                "输出文件夹不可用",
                f"设置的输出文件夹打不开：\n{self.settings.output_dir or '（没设置）'}\n\n"
                "为避免改动源文件，这次先不写。请重新选择输出文件夹，"
                "或者取消勾选「复制到输出文件夹」（那样会直接改源文件）。",
            )
            return
        if want_copy and not all(t.out_path is not None for t in targets):
            QMessageBox.warning(
                self,
                "落点没算好",
                "还有歌曲没有算出输出位置，这次先不写，请重试一次。",
            )
            return
        self.progress.setRange(0, len(targets))
        self.progress.setValue(0)
        self.btn_write.setEnabled(False)
        self._write_worker = WriteWorker(targets, self)
        self._write_worker.progress.connect(self._on_write_progress)
        self._write_worker.finished_ok.connect(self._on_write_done)
        self._write_worker.start()

    def _on_write_progress(self, index: int, total: int, name: str) -> None:
        self.progress.setValue(index)
        self.progress_text.setText(f"正在写入 {index}/{total}：{name}")

    def _on_write_done(self, result) -> None:
        self.btn_write.setEnabled(True)
        for track in self.tracks:
            if track.status == "已写入":
                track.match_state = MATCH_DONE
        self._rebuild_table()
        self._update_stats()
        self.progress_text.setText(
            f"完成：成功 {result.success}，跳过 {result.skipped}，失败 {result.failed}"
        )
        if self._current_row >= 0:
            self._show_track(self._track_at(self._current_row))
        if result.failed:
            detail = "\n".join(result.messages[:6])
            QMessageBox.warning(self, "部分失败", f"{result.failed} 首写入失败：\n\n{detail}")
        else:
            where = self._output_dir()
            if where is not None:
                self._say(f"全部写入完成 ✔ 副本已保存在 {where}")
            else:
                self._say("全部写入完成 ✔ 源文件已更新")

    # ================================================================ 统计
    def _update_stats(self) -> None:
        total = len(self.tracks)
        if not total:
            self.stats_label.setText("还没有歌曲")
            self.stats_label.setToolTip("")
            return
        ready = sum(1 for t in self.tracks if t.match_state in {MATCH_AUTO, MATCH_CHOSEN})
        need = sum(1 for t in self.tracks if t.match_state == MATCH_NEED)
        done = sum(1 for t in self.tracks if t.status == "已写入" or t.match_state == MATCH_DONE)
        bad = self._warn_count("error")
        warn = self._warn_count("warn")
        text = f"共 {total} 首｜写入 {done}｜候选 {ready}｜待补 {need}"
        if bad or warn:
            text += f"｜警告 {bad + warn}"
        self.stats_label.setText(text)
        self.stats_label.setToolTip(
            f"总数：{total}\n"
            f"有候选：{ready}\n"
            f"需补充信息：{need}\n"
            f"已写入：{done}\n"
            f"会挡住处理的问题：{bad}\n"
            f"值得看一眼的提醒：{warn}"
        )

    def closeEvent(self, event) -> None:
        for worker in (
            self._scan_worker,
            self._match_worker,
            self._apply_worker,
            self._write_worker,
            self._plugin_worker,
        ):
            if worker is not None and worker.isRunning():
                if hasattr(worker, "cancel"):
                    worker.cancel()
                worker.requestInterruption()
                worker.wait(2500)
        self._save_session()
        try:
            save_settings(self.settings)
        except OSError:
            pass
        event.accept()

    # ================================================================ 会话
    def _save_session(self) -> None:
        """把歌曲列表和匹配结果写盘（关闭窗口时也调用）。"""
        if not hasattr(self, "tracks"):
            return
        try:
            save_session(
                self.tracks,
                self._source_folders(),
                self.settings.output_dir or "",
            )
        except Exception:  # 保存失败绝不能影响正常使用
            pass

    def _queue_save(self) -> None:
        timer = getattr(self, "_session_timer", None)
        if timer is not None:
            timer.start()

    def _restore_session(self) -> None:
        """启动时恢复上次的列表，并对源文件夹做一次增量扫描。"""
        if not hasattr(self, "table"):
            return
        if getattr(self, "_session_restored", False):
            return
        self._session_restored = True
        data = load_session()
        saved_roots: List[str] = data.get("source_roots") or []
        tracks: List[Track] = data.get("tracks") or []

        # 源文件夹：以磁盘上实际存在的为准
        for folder in saved_roots:
            if Path(folder).is_dir():
                self._append_source_row(folder)
        self.settings.source_roots = self._source_folders()
        self._sync_source_buttons()

        if not tracks and not saved_roots:
            return

        gone, changed = diff_with_disk(tracks, data.get("signatures") or {})
        alive = [t for t in tracks if t not in gone]
        gone_set = {str(t.path) for t in gone}
        for track in alive:
            if track.chosen is not None and not track.candidates:
                track.candidates = [track.chosen]
            # 会话里没有记录写入指纹（老版本存的），但文件里确实已经有词和图：
            # 说明上次写过了，把指纹补上，免得重开之后又重复写一遍。
            if not track.written_sig and track.has_lyrics and track.has_cover:
                track.mark_written()
        self.tracks = alive
        self._rebuild_table()
        self._update_stats()
        self._refresh_output_plan()

        parts: List[str] = []
        if alive:
            parts.append(f"恢复 {len(alive)} 首")
        if gone:
            parts.append(f"移除 {len(gone)} 首（文件已不存在）")
        if parts:
            self.progress_text.setText(" · ".join(parts))

        # 对源文件夹做一次扫描，拾取新出现/改动过的文件
        folders = [Path(f) for f in self._source_folders() if Path(f).is_dir()]
        if folders:
            if gone_set:
                self._say(
                    "已恢复上次列表，" + "，".join(parts) + "；正在检查源文件夹…"
                )
            else:
                self._say(
                    "已恢复上次列表" + ("（" + "，".join(parts) + "）" if parts else "")
                    + "；正在检查源文件夹是否有新文件…"
                )
            self._start_scan(folders)
        elif parts:
            self._say(" · ".join(parts))

    # ================================================================ 统计
