"""离屏截图：候选弹层范围 + 闪烁标记 + 十列布局。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FULLMUSIC_DATA_DIR"] = str(ROOT / ".tmp" / "shot_data")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication

from app.core.models import MATCH_AUTO, MATCH_DONE, MATCH_NEED, Track
from app.core.online import SongHit
from app.ui.main_window import MainWindow

OUT = ROOT / ".tmp" / "ui"
OUT.mkdir(parents=True, exist_ok=True)


def hit(title: str, artist: str, platform: str = "qq") -> SongHit:
    return SongHit(title=title, artist=artist, album="叶惠美", duration=268.0,
                   artwork="", platform=platform, plugin=platform)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.resize(1360, 820)
    win.show()
    for _ in range(6):
        app.processEvents()

    a = Track(path=Path("C:/music/晴天.mp3"), title="晴天", artist="周杰伦", duration=269.0)
    a.match_state = MATCH_DONE
    a.has_lyrics = True
    a.has_cover = True
    a.status = "已写入"

    b = Track(path=Path("C:/music/致你.flac"), title="致你", artist="yihuik苡慧", duration=271.7)
    b.match_state = MATCH_AUTO
    b.has_cover = True
    b.candidates = [
        hit("致你", "yihuik苡慧", "netease"),
        hit("致你 (女声版)", "yihuik苡慧", "kugou"),
        hit("致你", "yihuii以慧", "kuwo"),
    ]

    c = Track(path=Path("C:/music/告白.flac"), title="王欣宇", artist="告白", duration=249.0)
    c.match_state = MATCH_AUTO
    c.duration_mismatch = True
    c.match_note = "没有时长相近的结果（已排除 14 条）"

    d = Track(path=Path("C:/music/新歌.mp3"), title="", artist="", duration=0.0)
    d.match_state = MATCH_NEED

    win.tracks = [a, b, c, d]
    win._rebuild_table()
    win._update_stats()
    for _ in range(4):
        app.processEvents()

    # 常态
    win.grab().save(str(OUT / "ten_cols.png"))
    print("常态:", [win.table.item(r, col).text() for r in range(4) for col in (6,)])

    # 闪烁中的那一帧
    win._flash_on = True
    win._repaint_flash()
    app.processEvents()
    win.grab().save(str(OUT / "flash.png"))
    print("闪烁帧:", win.table.item(2, 2).foreground().color().name())

    win._flash_on = False
    win._repaint_flash()

    # 弹层（挂在这一行的下方，不压住行本身）
    win._popup_row = 1
    local = win.table.row_rect(1)
    tl = win.table.viewport().mapToGlobal(local.topLeft())
    win.popup.show_for(b, QRect(tl, local.size()))
    app.processEvents()
    win.popup.grab().save(str(OUT / "popup.png"))
    print("弹层可见:", win.popup.isVisible(), win.popup.size())

    print("列宽:", [win.table.columnWidth(i) for i in range(10)])
    win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
