"""离屏渲染主窗口截图，用于核对新界面。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.models import (  # noqa: E402
    MATCH_AUTO,
    MATCH_DONE,
    MATCH_NEED,
    MATCH_NONE,
    Track,
)
from app.core.online import SongHit  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import DARK_QSS  # noqa: E402

OUT = ROOT / ".tmp" / "ui"

DEMO = [
    ("晴天.mp3", "晴天", "周杰伦", MATCH_AUTO, 3),
    ("稻香.flac", "稻香", "周杰伦", MATCH_AUTO, 4),
    ("夜曲.m4a", "夜曲", "周杰伦", MATCH_DONE, 0),
    ("告白 - 王欣宇.flac", "", "", MATCH_NEED, 0),
    ("未知文件名.mp3", "", "", MATCH_NEED, 0),
    ("冷门demo.wav", "冷门demo", "某某", MATCH_NONE, 0),
]


def fake_hits(title: str, artist: str, count: int) -> list:
    platforms = ["netease", "qq", "kugou", "kuwo", "migu", "bilibili"]
    albums = ["叶惠美", "魔杰座", "十一月的萧邦", "七里香", "范特西", "八度空间"]
    hits = []
    for i in range(count):
        hits.append(
            SongHit(
                title=title if i == 0 else f"{title} (Live{i})",
                artist=artist,
                album=albums[i % len(albums)],
                duration=269.0 + i * 7,
                artwork="",
                platform=platforms[i % len(platforms)],
                plugin="demo",
            )
        )
    return hits


def build() -> MainWindow:
    window = MainWindow()
    window.tracks = []
    for name, title, artist, state, cand in DEMO:
        track = Track(
            path=Path("C:/Music") / name,
            title=title,
            artist=artist,
            duration=250.0,
            format_name=Path(name).suffix.lstrip(".").upper(),
            match_state=state,
        )
        if state == MATCH_DONE:
            track.status = "已写入"
            track.has_lyrics = True
            track.has_cover = True
            track.lyrics = "[00:01.00]一群嗜血的蚂蚁\n[00:04.00]被腐肉所吸引"
        if cand:
            track.candidates = fake_hits(title, artist, cand)
            track.chosen = track.candidates[0]
        if state == MATCH_NEED:
            track.match_note = "缺曲名或歌手"
        window.tracks.append(track)
    window._rebuild_table()
    window._update_stats()
    window.table.selectRow(0)
    window._show_track(window.tracks[0])
    return window


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    window = build()
    window.resize(1360, 820)
    window.show()

    def shot_main() -> None:
        window.grab().save(str(OUT / "main.png"))
        print("saved", OUT / "main.png")

        # 模拟悬停到第 2 行，弹出候选
        window._hover_row = 1
        window._show_popup()
        popup = window.popup
        popup.grab().save(str(OUT / "popup.png"))
        print("saved", OUT / "popup.png", "visible=", popup.isVisible())
        popup.hide()

        # 需补充信息那一行被选中时的详情区
        window.table.selectRow(3)
        window._on_selection()
        window.grab().save(str(OUT / "need.png"))
        print("saved", OUT / "need.png")
        app.quit()

    QTimer.singleShot(500, shot_main)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
