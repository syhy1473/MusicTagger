"""界面样式表。"""
from __future__ import annotations

DARK_QSS = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }

QWidget#Root {
    background: #10141c;
    color: #dbe3f0;
}

QWidget#SideBar {
    background: #0b0f16;
    border-right: 1px solid #1d2534;
}

QScrollArea#SideScroll {
    background: #0b0f16;
    border: none;
}

QScrollArea#SideScroll > QWidget > QWidget {
    background: #0b0f16;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 0;
}

QScrollBar::handle:vertical {
    background: #243044;
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: #33445e;
}

QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {
    height: 0;
    background: none;
    border: none;
}

QLabel#StatsLine {
    color: #7c8ba3;
    font-size: 11px;
    background: #0e141d;
    border: 1px solid #1c2736;
    border-radius: 6px;
    padding: 6px 8px;
}

QLabel#Brand {
    color: #6fd3ff;
    font-size: 17px;
    font-weight: 700;
    padding: 4px 2px;
}

QLabel#BrandSub {
    color: #5c6b84;
    font-size: 11px;
}

QLabel#SectionTitle {
    color: #8fa2bd;
    font-size: 12px;
    font-weight: 600;
    padding: 7px 2px 2px 2px;
}

QPushButton {
    background: #1b2433;
    color: #cfdcf0;
    border: 1px solid #273349;
    border-radius: 7px;
    padding: 7px 14px;
    font-size: 13px;
}
QPushButton:hover { background: #243147; border-color: #35507a; }
QPushButton:pressed { background: #16202e; }
QPushButton:disabled { color: #4c5a70; background: #151c28; border-color: #1e2735; }

QPushButton#Primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #1e88e5, stop:1 #29b6f6);
    color: #04121f;
    font-weight: 700;
    border: none;
    padding: 9px 22px;
}
QPushButton#Primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #2196f3, stop:1 #4fc3f7);
}
QPushButton#Primary:disabled {
    background: #1a2534;
    color: #55637a;
}

QPushButton#Ghost {
    background: transparent;
    border: 1px solid #273349;
    color: #9fb0c8;
}
QPushButton#Ghost:hover { border-color: #3d5c8a; color: #cfe4ff; }

QPushButton#SwapBtn {
    background: #1b2433;
    color: #6fd3ff;
    border: 1px solid #2b3d55;
    border-radius: 6px;
    padding: 0;
    font-size: 14px;
    font-weight: 700;
}
QPushButton#SwapBtn:hover {
    background: #223349;
    border-color: #3f6b9b;
    color: #9fdcff;
}
QPushButton#SwapBtn:pressed { background: #16202e; }

QLineEdit, QComboBox, QSpinBox {
    background: #161e2b;
    border: 1px solid #273349;
    border-radius: 6px;
    padding: 6px 9px;
    color: #dbe3f0;
    selection-background-color: #1e88e5;
}
QLineEdit:focus, QComboBox:focus { border-color: #2b7fd4; }

QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background: #161e2b;
    border: 1px solid #273349;
    selection-background-color: #1e4a75;
    color: #dbe3f0;
}

QTableWidget {
    background: #0e131c;
    alternate-background-color: #121924;
    gridline-color: #1a2331;
    border: 1px solid #1d2534;
    border-radius: 8px;
    color: #cdd9ea;
    selection-background-color: #1b3a5c;
    selection-color: #ffffff;
}
QTableWidget::item { padding: 5px 6px; }
QHeaderView {
    background: #141c28;
}
QHeaderView::section {
    background: #141c28;
    color: #8296b2;
    border: none;
    border-right: 1px solid #1a2331;
    border-bottom: 1px solid #1d2534;
    padding: 7px 6px;
    font-size: 12px;
    font-weight: 600;
}
/* 列宽可拖动：表头里没有 section 覆盖的空白区也用深色，避免露出系统浅色 */
QHeaderView::section:last,
QHeaderView::up-arrow, QHeaderView::down-arrow { background: #141c28; }
QTableCornerButton::section {
    background: #141c28;
    border: none;
}

QTextEdit, QPlainTextEdit {
    background: #0e131c;
    border: 1px solid #1d2534;
    border-radius: 8px;
    color: #cfdcee;
    padding: 8px;
    selection-background-color: #1e4a75;
}

QTabWidget::pane {
    border: 1px solid #1d2534;
    border-radius: 8px;
    background: #0e131c;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: #7d8fa8;
    padding: 8px 16px;
    border: none;
    font-size: 13px;
}
QTabBar::tab:selected {
    color: #6fd3ff;
    border-bottom: 2px solid #29b6f6;
}
QTabBar::tab:hover { color: #b8cbe4; }

QProgressBar {
    background: #141c28;
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    border-radius: 4px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #1e88e5, stop:1 #4dd0e1);
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #2a374d;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #3a4d6b; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
}
QScrollBar::handle:horizontal {
    background: #2a374d;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QGroupBox {
    border: 1px solid #1d2534;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 8px;
    color: #8fa2bd;
    font-size: 12px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #6fa8dc;
}

QCheckBox, QRadioButton { color: #b6c6dc; spacing: 7px; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 15px; height: 15px;
    border: 1px solid #33445f;
    border-radius: 4px;
    background: #131a26;
}
QCheckBox::indicator:checked {
    background: #1e88e5;
    border-color: #1e88e5;
}

QLabel#PreviewCover {
    background: #0b0f16;
    border: 1px solid #1d2534;
    border-radius: 8px;
    color: #3f4c60;
    font-size: 12px;
}

QLabel#StatusText { color: #6c7f99; font-size: 12px; }
QLabel#Counter { color: #8fa2bd; font-size: 12px; }

QStatusBar {
    background: #0b0f16;
    color: #6c7f99;
    border-top: 1px solid #1d2534;
}

QMenu {
    background: #161e2b;
    border: 1px solid #273349;
    color: #cfdcf0;
    padding: 4px;
}
QMenu::item { padding: 6px 24px 6px 16px; border-radius: 5px; }
QMenu::item:selected { background: #1e4a75; }
QMenu::separator { height: 1px; background: #273349; margin: 4px 8px; }

QSplitter::handle { background: #1d2534; }
QSplitter::handle:horizontal { width: 1px; }

QToolTip {
    background: #1b2433;
    color: #dbe3f0;
    border: 1px solid #33445f;
    padding: 5px;
}

QFrame#ToolBar {
    background: #0f1520;
    border: 1px solid #1d2534;
    border-radius: 8px;
}

QFrame#DetailCard {
    background: #0f1520;
    border: 1px solid #1d2534;
    border-radius: 10px;
}

QLabel#DetailTitle {
    color: #e8eef7;
    font-size: 14px;
    font-weight: 600;
}

QListWidget {
    background: #0e131c;
    alternate-background-color: #121924;
    border: 1px solid #1d2534;
    border-radius: 8px;
    color: #cdd9ea;
    outline: none;
}
QListWidget::item { padding: 6px 8px; border-radius: 5px; }
QListWidget::item:hover { background: #172232; }
QListWidget::item:selected { background: #1b3a5c; color: #ffffff; }

QListWidget#SrcList {
    background: #0c121a;
    border: 1px solid #1a2534;
    border-radius: 6px;
    font-size: 11px;
    color: #9fb0c8;
}

QListWidget#SrcList::item {
    padding: 3px 6px;
    border-radius: 4px;
}

QTableWidget::item:hover { background: #16202e; }
"""
