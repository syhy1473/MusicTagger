"""配置管理：插件目录、音源选择、界面偏好。"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


def _data_dir_name() -> str:
    """按发行版区分数据目录。

    无音源版必须和内置音源的版本隔开，否则用户之前装过的插件会被无音源版
    读到，看上去就像「这一版还带着音源」。判定方式：exe 旁边如果有
    `lite.marker`，或者可执行文件所在目录名带「无音源」，就用
    `FullMusicTagger-Lite`。
    """
    try:
        exe_dir = Path(sys.executable).resolve().parent
    except (OSError, RuntimeError):
        return "FullMusicTagger"
    if (exe_dir / "lite.marker").is_file():
        return "FullMusicTagger-Lite"
    if "无音源" in exe_dir.name:
        return "FullMusicTagger-Lite"
    return "FullMusicTagger"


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
        path = Path(base) / _data_dir_name()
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


def repair_mojibake(path: str) -> str:
    """把被 GBK/UTF-8 双向错编码搞坏的路径还原回正确写法。

    历史上用 PowerShell 5.1 改过配置，它按 GBK 读 UTF-8 再以 UTF-8 写回，
    「桌面」就变成了「妗岄潰」。这类字符串可以逆推：
    `s.encode('gbk').decode('utf-8')` 成功且结果不同，就说明是乱码。
    只在**原路径根本不存在、还原后确实存在**时才采信，避免误伤真中文路径。
    """
    if not path or os.path.exists(path):
        return path
    try:
        fixed = path.encode("gbk").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return path
    if fixed and fixed != path and os.path.exists(fixed):
        return fixed
    return path


def path_is_sane(path: str) -> bool:
    """判断存下来的路径是不是还能用。

    除了「替换字符」这种明显损坏，历史上还出现过用 PowerShell 5.1 处理
    UTF-8 配置文件导致的乱码（例如「桌面」被写成「妗岄潰」），这类路径
    本身是合法字符串、只是指向不存在的目录。这里只把**看起来还能用**的
    路径放行，其余丢弃，避免界面上出现指向空气的条目。
    """
    if not path:
        return False
    if "\ufffd" in path:
        return False
    return True


def unique_paths(paths: List[str]) -> List[str]:
    """按 Windows 规则去重（大小写不敏感、统一斜杠），保持原有顺序。"""
    seen: set[str] = set()
    result: List[str] = []
    for raw in paths:
        if not raw or not path_is_sane(raw):
            continue
        try:
            key = os.path.normcase(os.path.normpath(raw))
        except (OSError, ValueError):
            continue
        if key in seen:
            continue
        seen.add(key)
        result.append(raw)
    return result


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
    # 清理历史遗留：先尝试还原被 GBK/UTF-8 错编码的路径，再去重、丢弃损坏项
    settings.source_roots = [
        p
        for p in unique_paths([repair_mojibake(x) for x in (settings.source_roots or [])])
        if Path(p).is_dir()
    ]
    settings.output_dir = repair_mojibake(settings.output_dir or "")
    if not path_is_sane(settings.output_dir) or not Path(settings.output_dir).is_dir():
        settings.output_dir = ""
    settings.last_folder = repair_mojibake(settings.last_folder or "")
    if not path_is_sane(settings.last_folder) or not Path(settings.last_folder).is_dir():
        settings.last_folder = ""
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
