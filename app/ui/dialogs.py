"""对话框：音源插件管理、关于。"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.config import Settings
from ..core.online import PluginInfo


class PluginDialog(QDialog):
    """管理音源插件目录与启用状态。"""

    def __init__(self, settings: Settings, plugins: Sequence[PluginInfo], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("音源插件")
        self.resize(760, 520)
        self._settings = settings
        self._plugins = list(plugins)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(
            "勾选需要启用的音源。插件文件来自 MusicFree 生态（.plugin.js），"
            "放到插件目录后点「重新扫描」即可识别。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("StatusText")
        layout.addWidget(hint)

        # 目录行
        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        self._dir_label = QLabel()
        self._dir_label.setObjectName("StatusText")
        self._dir_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._refresh_dir_label()
        dir_row.addWidget(QLabel("插件目录："))
        dir_row.addWidget(self._dir_label, 1)
        add_dir = QPushButton("添加目录")
        add_dir.setObjectName("Ghost")
        add_dir.clicked.connect(self._add_dir)
        dir_row.addWidget(add_dir)
        rescan = QPushButton("重新扫描")
        rescan.clicked.connect(self._rescan)
        dir_row.addWidget(rescan)
        layout.addLayout(dir_row)

        # 表格
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["启用", "音源", "名称", "版本", "状态"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 52)
        self.table.setColumnWidth(1, 100)
        self.table.setColumnWidth(3, 76)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate()

    # ------------------------------------------------------------ 内部
    def _refresh_dir_label(self) -> None:
        dirs = self._settings.plugin_dirs or []
        self._dir_label.setText("；".join(dirs) if dirs else "（未设置）")

    def _add_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "选择插件目录")
        if not chosen:
            return
        if chosen not in self._settings.plugin_dirs:
            self._settings.plugin_dirs.append(chosen)
            self._refresh_dir_label()
            self._rescan()

    def _rescan(self) -> None:
        from ..core.online import LyricService

        service = LyricService()
        try:
            dirs = [Path(p) for p in self._settings.plugin_dirs if p]
            self._plugins = service.load_plugins(dirs)
            self._populate()
        except Exception as exc:
            QMessageBox.warning(self, "扫描失败", f"{type(exc).__name__}: {exc}")
        finally:
            service.close()

    def _populate(self) -> None:
        enabled = set(self._settings.enabled_platforms or [])
        self.table.setRowCount(0)
        for info in self._plugins:
            row = self.table.rowCount()
            self.table.insertRow(row)

            check = QCheckBox()
            check.setChecked(info.platform in enabled if enabled else info.ok)
            check.setEnabled(info.ok)
            holder = QWidget()
            box = QHBoxLayout(holder)
            box.setContentsMargins(8, 0, 0, 0)
            box.addWidget(check)
            self.table.setCellWidget(row, 0, holder)

            self.table.setItem(row, 1, QTableWidgetItem(info.platform or "—"))
            self.table.setItem(row, 2, QTableWidgetItem(info.name))
            self.table.setItem(row, 3, QTableWidgetItem(info.version or "—"))
            status = "可用" if info.ok else f"不可用：{info.error[:60]}"
            item = QTableWidgetItem(status)
            if not info.ok:
                item.setForeground(Qt.red)
            self.table.setItem(row, 4, item)

            check.setProperty("platform", info.platform)

    def selected_platforms(self) -> List[str]:
        out: List[str] = []
        for row in range(self.table.rowCount()):
            holder = self.table.cellWidget(row, 0)
            if holder is None:
                continue
            check = holder.findChild(QCheckBox)
            if check is not None and check.isChecked():
                platform = check.property("platform")
                if platform:
                    out.append(platform)
        return out

    def accept(self) -> None:
        self._settings.enabled_platforms = self.selected_platforms()
        super().accept()


class AboutDialog(QDialog):
    """关于本软件。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("关于")
        self.setFixedWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(9)

        title = QLabel("全音乐 · 歌词封面助手")
        title.setStyleSheet("font-size:18px; font-weight:700; color:#6fd3ff;")
        layout.addWidget(title)

        body = QLabel(
            "给本地音乐文件批量补上歌词与封面。\n\n"
            "支持格式：MP3 / FLAC / M4A\n"
            "歌词标签：USLT（MP3）、LYRICS（FLAC）、©lyr（M4A）\n"
            "封面标签：APIC（MP3）、picture（FLAC）、covr（M4A）\n\n"
            "在线歌词由 MusicFree 生态的音源插件提供，"
            "插件版权归各自作者所有。\n\n"
            "技术栈：Python · PySide6 · mutagen · Node.js"
        )
        body.setWordWrap(True)
        body.setObjectName("StatusText")
        layout.addWidget(body)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Ok).setText("知道了")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
