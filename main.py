"""程序入口。"""
from __future__ import annotations

import sys
from pathlib import Path

# 允许直接运行本文件（打包后 sys._MEIPASS 已包含 app 包）
if not getattr(sys, "frozen", False):
    ROOT = Path(__file__).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
else:
    ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _resource(*parts: str) -> Path:
    return ROOT.joinpath(*parts)


def self_test() -> int:
    """无界面自检：依赖、插件桥接、标签读写。"""
    print("== 全音乐歌词封面助手 自检 ==")
    ok = True

    try:
        import mutagen
        from mutagen.mp3 import MP3
        from mutagen.flac import FLAC
        from mutagen.mp4 import MP4

        print(f"[OK] mutagen {mutagen.version_string}")
    except Exception as exc:
        ok = False
        print(f"[!!] mutagen 导入失败: {exc}")

    try:
        from PySide6 import __version__ as qtv
        from PySide6.QtWidgets import QApplication  # noqa: F401

        print(f"[OK] PySide6 {qtv}")
    except Exception as exc:
        ok = False
        print(f"[!!] PySide6 导入失败: {exc}")

    from app.providers.bridge import find_node
    from app.providers.bridge import NodeBridge

    node = find_node()
    if node:
        print(f"[OK] Node.js: {node}")
    else:
        ok = False
        print("[!!] 未找到 Node.js，在线音源不可用")

    bridge = NodeBridge(_resource("app", "providers", "node_bridge.js"))
    if node:
        try:
            info = bridge.call("ping", timeout=15)
            print(f"[OK] 桥接进程: {info}")
            from app.core.config import default_plugin_dir

            plugins = bridge.scan(default_plugin_dir())
            good = [p for p in plugins if p.get("platform") and not p.get("error")]
            print(f"[OK] 音源插件: {len(good)}/{len(plugins)} 可用")
            for p in plugins:
                mark = "OK" if (p.get("platform") and not p.get("error")) else "!!"
                print(f"     [{mark}] {p.get('name')} ({p.get('platform')})")
        except Exception as exc:
            ok = False
            print(f"[!!] 桥接失败: {exc}")
        finally:
            bridge.close()

    from app.core.tagger import find_cover_in_folder  # noqa: F401
    from app.core.lyrics import tidy_lyrics

    print(f"[OK] LRC 解析: {tidy_lyrics('[00:01.00]测试\\n[00:03.00]第二行')!r}")
    print("\n== 自检结束 ==", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


def _apply_palette(app) -> None:
    """显式设定深色调色板，避免跟随系统浅色主题/强调色。"""
    from PySide6.QtGui import QColor, QPalette

    palette = QPalette()
    window = QColor("#10141c")
    base = QColor("#0e131c")
    alt = QColor("#121924")
    text = QColor("#dbe3f0")
    dim = QColor("#6c7f99")
    accent = QColor("#1b3a5c")

    palette.setColor(QPalette.Window, window)
    palette.setColor(QPalette.WindowText, text)
    palette.setColor(QPalette.Base, base)
    palette.setColor(QPalette.AlternateBase, alt)
    palette.setColor(QPalette.Text, text)
    palette.setColor(QPalette.Button, QColor("#1b2433"))
    palette.setColor(QPalette.ButtonText, text)
    palette.setColor(QPalette.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.Highlight, accent)
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor("#1b2433"))
    palette.setColor(QPalette.ToolTipText, text)
    palette.setColor(QPalette.PlaceholderText, dim)
    palette.setColor(QPalette.Link, QColor("#6fd3ff"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#4c5a70"))
    app.setPalette(palette)
    app.setStyle("Fusion")


def main() -> int:
    if "--selftest" in sys.argv:
        return self_test()

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from app.ui.main_window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("全音乐 · 歌词封面助手")
    app.setOrganizationName("FullMusicTagger")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    _apply_palette(app)

    # 首次运行：把内置音源插件装到用户目录
    from app.core.config import ensure_plugins_installed

    try:
        ensure_plugins_installed()
    except Exception:
        pass

    icon_path = _resource("assets", "icon.png")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
