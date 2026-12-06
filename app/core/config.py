"""配置管理：插件目录、音源选择、界面偏好。"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


def app_data_dir() -> Path:
    """返回应用数据目录。

    可用环境变量 FULLMUSIC_DATA_DIR 覆盖（测试和绿色版便携模式会用）。
    """
    override = os.environ.get("FULLMUSIC_DATA_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
    if base:
        path = Path(base) / "FullMusicTagger"
    else:
        path = Path.home() / ".fullmusic"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_plugin_dir() -> Path:
    """默认插件目录（应用数据目录下的 plugins）。"""
    path = app_data_dir() / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    """用户设置。"""

    plugin_dirs: List[str] = field(default_factory=list)
    enabled_platforms: List[str] = field(default_factory=list)
    lyric_mode: str = "auto"          # auto / lrc / text
    overwrite_existing: bool = False
    skip_tagged: bool = True
    recurse_subdirs: bool = True
    auto_match_threshold: float = 0.62
    last_folder: str = ""
    # 输出目录：留空=原地写入；填了=复制到该目录再写，源文件不动
    output_dir: str = ""
    source_roots: List[str] = field(default_factory=list)   # 上次选过的源文件夹
    duration_tolerance: float = 90.0                        # 时长差超过这么多秒直接排除

    def plugin_path_list(self) -> List[Path]:
        dirs = [Path(p) for p in self.plugin_dirs if p]
        if not dirs:
            dirs = [default_plugin_dir()]
        return [d for d in dirs if d.is_dir()]


def bundled_plugin_dir() -> Optional[Path]:
    """随程序分发的内置插件目录（打包后位于 _internal/assets/plugins）。"""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "plugins")
    here = Path(__file__).resolve()
    candidates.append(here.parents[2] / "assets" / "plugins")  # 源码运行
    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / "_internal" / "assets" / "plugins")
    candidates.append(exe_dir / "assets" / "plugins")
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("*.plugin.js")):
            return candidate
    return None


def ensure_plugins_installed() -> int:
    """首次运行时把内置插件复制到用户插件目录，返回新增数量。"""
    source = bundled_plugin_dir()
    if source is None:
        return 0
    target = default_plugin_dir()
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    for plugin in source.glob("*.plugin.js"):
        destination = target / plugin.name
        if destination.exists():
            continue
        try:
            shutil.copy2(plugin, destination)
            copied += 1
        except OSError:
            continue
    return copied


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def load_settings() -> Settings:
    path = settings_path()
    if not path.is_file():
        return Settings(plugin_dirs=[str(default_plugin_dir())])
    try:
        raw: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings(plugin_dirs=[str(default_plugin_dir())])
    settings = Settings()
    for key, value in raw.items():
        if hasattr(settings, key):
            setattr(settings, key, value)
    if not settings.plugin_dirs:
        settings.plugin_dirs = [str(default_plugin_dir())]
    return settings


def save_settings(settings: Settings) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, path)
