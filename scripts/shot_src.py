"""离屏渲染侧栏，检查源文件夹的增删按钮是否正常。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.config import load_settings, save_settings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / ".tmp" / "ui"
OUT.mkdir(parents=True, exist_ok=True)


def state(win) -> str:
    return "扫描=%s 移除=%s 清空文件夹=%s 清空歌曲=%s" % (
        win.btn_scan.isEnabled(),
        win.btn_remove_src.isEnabled(),
        win.btn_clear_src.isEnabled(),
        win.btn_clear_tracks.isEnabled(),
    )


def main() -> int:
    app = QApplication(sys.argv)
    settings = load_settings()
    settings.source_roots = []
    save_settings(settings)

    win = MainWindow()
    win.resize(1360, 820)
    win.show()

    print("空列表：", state(win))

    for folder in (Path.home() / "Music", Path.home() / "Desktop"):
        if folder.is_dir():
            win._add_source(str(folder))
    print("添加后：", state(win), "| 条目数", win.src_list.count())

    win.grab().save(str(OUT / "sidebar_sources.png"))
    print("截图：", OUT / "sidebar_sources.png")

    win.src_list.setCurrentRow(0)
    win._remove_source()
    print("移除一条后：条目数", win.src_list.count(),
          "| settings", len(win.settings.source_roots))

    while win.src_list.count():
        win.src_list.takeItem(0)
    win.settings.source_roots = []
    save_settings(win.settings)
    win._sync_source_buttons()
    print("清空后：", state(win))

    QTimer.singleShot(0, app.quit)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
