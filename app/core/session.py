"""会话持久化：把歌曲列表、匹配结果、已选音源存到本地，下次打开直接恢复。

每次启动会对已保存的源文件夹重扫一遍，把新增 / 已删除 / 已变动的文件同步进来，
所以不用担心硬盘上有新歌没被发现。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import app_data_dir
from .models import MATCH_PENDING, Track
from .online import SongHit

SESSION_VERSION = 1


def session_path() -> Path:
    return app_data_dir() / "session.json"


def _file_signature(path: Path) -> Tuple[int, int]:
    """(大小, 修改时间戳秒)。用于判断文件是否变动。"""
    try:
        st = path.stat()
        return int(st.st_size), int(st.st_mtime)
    except OSError:
        return -1, -1


def _hit_to_dict(hit: Any) -> Dict[str, Any]:
    raw = getattr(hit, "raw", None) or {}
    return {
        "platform": getattr(hit, "platform", "") or "",
        "id": str(raw.get("id") or ""),
        "title": getattr(hit, "title", "") or "",
        "artist": getattr(hit, "artist", "") or "",
        "album": getattr(hit, "album", "") or "",
        "duration": float(getattr(hit, "duration", 0.0) or 0.0),
        "artwork": getattr(hit, "artwork", "") or "",
        "plugin": getattr(hit, "plugin", "") or "",
    }


def _dict_to_hit(data: Dict[str, Any]) -> SongHit:
    raw: Dict[str, Any] = {}
    song_id = str(data.get("id") or "")
    if song_id:
        raw["id"] = song_id
    return SongHit(
        title=data.get("title", "") or "",
        artist=data.get("artist", "") or "",
        album=data.get("album", "") or "",
        duration=float(data.get("duration") or 0.0),
        artwork=data.get("artwork", "") or "",
        platform=data.get("platform", "") or "",
        plugin=data.get("plugin", "") or "",
        raw=raw,
    )


def track_to_dict(track: Track) -> Dict[str, Any]:
    size, mtime = _file_signature(track.path)
    return {
        "path": str(track.path),
        "size": size,
        "mtime": mtime,
        "title": track.title,
        "artist": track.artist,
        "album": track.album,
        "duration": track.duration,
        "format_name": track.format_name,
        "has_lyrics": track.has_lyrics,
        "has_cover": track.has_cover,
        "match_state": track.match_state,
        "match_note": track.match_note,
        "meta_from_file": track.meta_from_file,
        "swapped_order": track.swapped_order,
        "order_fixed": track.order_fixed,
        "status": track.status,
        "format_note": track.format_note,
        "chosen": _hit_to_dict(track.chosen) if track.chosen is not None else None,
        "candidates": [_hit_to_dict(h) for h in (track.candidates or [])][:12],
        "lyrics_written": bool(track.lyrics and track.status == "已写入"),
        "written_sig": "yes" if track.written_sig else "",
        "source_root": str(track.source_root) if track.source_root else "",
    }


def dict_to_track(data: Dict[str, Any]) -> Optional[Track]:
    raw_path = data.get("path") or ""
    if not raw_path:
        return None
    track = Track(path=Path(raw_path))
    track.title = data.get("title", "") or ""
    track.artist = data.get("artist", "") or ""
    track.album = data.get("album", "") or ""
    track.duration = float(data.get("duration") or 0.0)
    track.format_name = data.get("format_name", "") or ""
    track.has_lyrics = bool(data.get("has_lyrics"))
    track.has_cover = bool(data.get("has_cover"))
    track.match_state = data.get("match_state") or MATCH_PENDING
    track.match_note = data.get("match_note", "") or ""
    track.meta_from_file = bool(data.get("meta_from_file"))
    track.swapped_order = bool(data.get("swapped_order"))
    track.order_fixed = bool(data.get("order_fixed"))
    track.status = data.get("status", "待处理") or "待处理"
    track.format_note = data.get("format_note", "") or ""
    chosen = data.get("chosen")
    track.chosen = _dict_to_hit(chosen) if isinstance(chosen, dict) else None
    candidates = data.get("candidates") or []
    track.candidates = [
        _dict_to_hit(item) for item in candidates if isinstance(item, dict)
    ]
    root = data.get("source_root") or ""
    track.source_root = Path(root) if root else None
    # 上次写进去的内容指纹。会话里不存歌词正文，光凭指纹没法再核对，
    # 于是退化成占位标记：知道「写过」，就当没改过，别再重复写。
    from .models import RESTORED_MARK

    track.written_sig = RESTORED_MARK if data.get("written_sig") else ""
    return track


def save_session(
    tracks: List[Track],
    source_roots: List[str],
    output_dir: str = "",
) -> None:
    """把当前歌曲列表写盘。写失败不影响使用。"""
    path = session_path()
    payload = {
        "version": SESSION_VERSION,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_roots": list(source_roots),
        "output_dir": output_dir,
        "tracks": [track_to_dict(t) for t in tracks],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        pass


def load_session() -> Dict[str, Any]:
    """读回上次的会话。文件不存在或损坏时返回空结构。"""
    empty: Dict[str, Any] = {
        "source_roots": [],
        "output_dir": "",
        "tracks": [],
        "saved_at": "",
        "signatures": {},
    }
    path = session_path()
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty
    if not isinstance(raw, dict):
        return empty
    if int(raw.get("version") or 0) != SESSION_VERSION:
        return empty
    tracks: List[Track] = []
    signatures: Dict[str, tuple] = {}
    for item in raw.get("tracks") or []:
        if isinstance(item, dict):
            track = dict_to_track(item)
            if track is not None:
                tracks.append(track)
                signatures[str(track.path)] = (
                    int(item.get("size") if item.get("size") is not None else -1),
                    int(item.get("mtime") if item.get("mtime") is not None else -1),
                )
    roots = [str(p) for p in (raw.get("source_roots") or []) if p]
    return {
        "source_roots": roots,
        "output_dir": raw.get("output_dir") or "",
        "tracks": tracks,
        "saved_at": raw.get("saved_at") or "",
        "signatures": signatures,
    }


def clear_session() -> None:
    path = session_path()
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass


def diff_with_disk(
    tracks: List[Track],
    signatures: Dict[str, tuple],
) -> Tuple[List[Track], List[Track]]:
    """对比保存的列表和硬盘现状。

    返回 (已删除的 Track, 文件有变动的 Track)。签名缺失的不做判断。
    """
    gone: List[Track] = []
    changed: List[Track] = []
    for track in tracks:
        path = Path(track.path)
        if not path.is_file():
            gone.append(track)
            continue
        saved = signatures.get(str(track.path))
        if not saved:
            continue
        size, mtime = _file_signature(path)
        if saved[0] >= 0 and (size != saved[0] or mtime != saved[1]):
            changed.append(track)
    return gone, changed

