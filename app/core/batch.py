"""批量处理引擎：扫描、预览、写入。"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence

import shutil

from .lyrics import (
    is_lrc,
    iter_lyric_candidates,
    parse_lrc_meta,
    read_lyric_file,
    tidy_lyrics,
)
from .models import ENABLED_EXTENSIONS, Track, format_label, guess_from_filename
from .tagger import (
    find_cover_in_folder,
    format_mismatch,
    friendly_write_error,
    load_cover_bytes,
    read_snapshot,
    write_tags,
)


@dataclass
class BatchResult:
    total: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    messages: List[str] = field(default_factory=list)


def refresh_tag_state(track: Track, path: Optional[Path] = None) -> None:
    """按磁盘上的真实标签刷新 has_lyrics / has_cover。

    界面上的「歌词/封面 有 无」必须反映文件里实际写了什么，
    不能拿内存里「准备好要写的内容」充数。
    """
    target = path or track.target_path
    try:
        snap = read_snapshot(target)
    except Exception:
        return
    track.has_lyrics = snap.has_lyrics
    track.has_cover = snap.has_cover
    if not track.title:
        track.title = snap.title
    if not track.artist:
        track.artist = snap.artist


def chosen_meta(track: Track) -> tuple[Optional[str], Optional[str]]:
    """标签里该写的歌名与歌手。

    优先用选中的匹配结果 —— 文件自带的信息常常是「未知歌手」，读出来没用。
    没有选中候选时（比如只挂了同目录的 .lrc 就点写入），
    退回到这首歌自己的歌名/歌手（可能来自标签、手动填写或文件名）。
    """
    hit = track.chosen
    title = str(getattr(hit, "title", "") or "").strip() if hit is not None else ""
    artist = str(getattr(hit, "artist", "") or "").strip() if hit is not None else ""
    if not title:
        title = (track.title or "").strip()
    if not artist:
        artist = (track.artist or "").strip()
    return (title or None, artist or None)


def resolve_meta(track: Track) -> tuple[Optional[str], Optional[str]]:
    """最终要写进标签的歌名与歌手。

    在 chosen_meta 之上再加三层兜底：
      1) 已经确认「歌名歌手反了」的，先就地纠正，免得反着写回文件
         （网上很多资源把歌名歌手写反了，照抄写回去播放器里就是反的）；
      2) 标签和文件名都没有时，用同目录同名 .lrc 头部的 [ti:] [ar:]；
      3) 还是空的话，从文件名里猜一次，
         否则写进去是空的，音乐软件里就显示「未知歌手」。
    """
    # 顺序反了的，先就地纠正，免得反着写回文件
    track.repair_reversed_order()
    title, artist = chosen_meta(track)
    if title and artist:
        return title, artist
    if not (title and artist):
        # .lrc 头部的元信息是配这首歌的，比文件名靠谱
        title = title or (track.lrc_title or "").strip() or None
        artist = artist or (track.lrc_artist or "").strip() or None
    if title and artist:
        return title, artist
    guess_title, guess_artist = guess_from_filename(track.path)
    title = title or guess_title or None
    artist = artist or guess_artist or None
    return title, artist


def scan_folder(folder, recurse: bool = True) -> List[Path]:
    """扫描目录里的音频文件。"""
    folder = Path(folder)
    if folder.is_file():
        return [folder] if folder.suffix.lower() in ENABLED_EXTENSIONS else []
    if not folder.is_dir():
        return []
    pattern = "**/*" if recurse else "*"
    found = [
        p for p in folder.glob(pattern)
        if p.is_file() and p.suffix.lower() in ENABLED_EXTENSIONS
    ]
    return sorted(found, key=lambda p: (str(p.parent).lower(), p.name.lower()))


def load_tracks(paths: Iterable[Path], progress: Optional[Callable[[int, int], None]] = None) -> List[Track]:
    """读取文件标签，构造 Track 列表。"""
    paths = list(paths)
    tracks: List[Track] = []
    total = len(paths)
    for index, path in enumerate(paths, 1):
        snap = read_snapshot(path)
        track = Track(
            path=Path(path),
            title=snap.title,
            artist=snap.artist,
            album=snap.album,
            duration=snap.duration,
            track_no=snap.track_no,
            has_lyrics=snap.has_lyrics,
            has_cover=snap.has_cover,
            format_name=snap.format_name or format_label(path),
            format_note=format_mismatch(path),
        )
        if snap.error:
            track.status = "读取失败"
            track.error = snap.error
        tracks.append(track)
        if progress is not None:
            progress(index, total)
    return tracks


def attach_local_lyrics(track: Track, mode: str = "auto") -> bool:
    """给单曲挂上同目录同名歌词文件。

    顺手把 LRC 头部的 [ti:] [ar:] 记到 track 上 —— 同名歌词一定是配这首歌的，
    里面写的歌名歌手比文件名可靠：文件名可能是「歌手 - 歌名」，LRC 头部则总是
    「[ti:歌名][ar:歌手]」。写入标签时会拿它核对顺序，倒了的就对调回来。
    """
    for candidate in iter_lyric_candidates(track.path.parent, track.path.stem):
        try:
            text = read_lyric_file(candidate)
        except OSError as exc:
            track.error = f"读取歌词失败：{exc}"
            return False
        meta = parse_lrc_meta(text)
        if meta["title"]:
            track.lrc_title = meta["title"]
        if meta["artist"]:
            track.lrc_artist = meta["artist"]
        # 立刻用 LRC 头部核对一次顺序，别等写入时才发现是反的
        track.repair_reversed_order()
        text = tidy_lyrics(text, mode)
        if not text:
            continue
        track.lyrics = text
        track.lyrics_source = candidate.name
        return True
    return False


def attach_local_lyrics_bulk(tracks: Sequence[Track], mode: str = "auto") -> int:
    """批量挂本地歌词，返回命中数量。"""
    hits = 0
    for track in tracks:
        if attach_local_lyrics(track, mode):
            hits += 1
    return hits


def attach_folder_covers(tracks: Sequence[Track], override: bool = False) -> int:
    """按目录批量挂封面（同目录 cover/folder/front）。"""
    cache: dict[Path, Optional[tuple[bytes, str]]] = {}
    hits = 0
    for track in tracks:
        folder = track.path.parent
        if folder not in cache:
            cover_path = find_cover_in_folder(folder)
            if cover_path is None:
                cache[folder] = None
            else:
                try:
                    cache[folder] = load_cover_bytes(cover_path)
                except OSError:
                    cache[folder] = None
        cover = cache[folder]
        if cover is None:
            continue
        if track.has_cover and not override and track.cover_bytes is None:
            continue
        track.cover_bytes = cover[0]
        track.cover_mime = cover[1]
        track.cover_source = "同目录"
        track.mark_touched()
        hits += 1
    return hits


def plan_outputs(tracks: Sequence[Track], out_dir) -> int:
    """给每首歌算出去输出目录里的落点。

    单个源目录时保持其内部子目录结构；多个源目录时，
    前面再套一层源目录名，避免不同音乐库的同名文件互相顶掉。
    返回无法计算的数量（一般是没设源目录且路径异常）。
    """
    out_dir = Path(out_dir)
    roots = []
    for track in tracks:
        if track.source_root is not None and track.source_root not in roots:
            roots.append(track.source_root)
    multi = len(roots) > 1
    used: set[str] = set()
    done = 0
    for track in tracks:
        if track.source_root is not None:
            try:
                rel = track.path.relative_to(track.source_root)
            except ValueError:
                rel = Path(track.path.name)
            if multi:
                rel = Path(track.source_root.name) / rel
        else:
            rel = Path(track.path.name)
        dest = out_dir / rel
        # 同名冲突时加序号，避免互相覆盖
        key = str(dest).lower()
        if key in used:
            stem, suffix = dest.stem, dest.suffix
            n = 2
            while True:
                candidate = dest.with_name(f"{stem} ({n}){suffix}")
                if str(candidate).lower() not in used:
                    dest = candidate
                    break
                n += 1
            key = str(dest).lower()
        used.add(key)
        track.out_path = dest
        track.copy_mode = True
        done += 1
    return len(tracks) - done


def clear_outputs(tracks: Sequence[Track]) -> None:
    """清空输出计划（回到原地写入）。"""
    for track in tracks:
        track.out_path = None
        track.copy_mode = False


def materialize_target(track: Track) -> Path:
    """确保输出副本存在，返回真正要写入的路径。"""
    if not track.copy_mode:
        return track.path
    dest = track.out_path
    if dest is None:
        raise ValueError("还没有算好输出位置，请先在左侧勾选「复制到输出文件夹」并选择目录")
    dest.parent.mkdir(parents=True, exist_ok=True)
    need_copy = True
    if dest.is_file():
        try:
            if dest.stat().st_size == track.path.stat().st_size:
                need_copy = False
        except OSError:
            need_copy = True
    if need_copy:
        shutil.copy2(track.path, dest)
    return dest


_UNSAFE_NAME = '\\/:*?"<>|'


def safe_name(text: str) -> str:
    """把歌曲名变成合法的 Windows 文件名。"""
    cleaned = "".join("_" if ch in _UNSAFE_NAME or ord(ch) < 32 else ch for ch in text)
    cleaned = cleaned.strip().strip(".")
    return cleaned or "未命名"


def rename_to_title(track: Track, target: Path, title: str) -> Optional[Path]:
    """把文件改成只用歌名命名，返回新路径（没改则返回原路径）。

    只改文件名，目录不变。目标已存在时加序号，绝不覆盖别的文件。
    """
    title = (title or "").strip()
    if not title:
        return target
    wanted = safe_name(title)
    if wanted.lower() == target.stem.lower():
        return target
    suffix = target.suffix
    dest = target.with_name(wanted + suffix)
    n = 2
    while dest.exists() and dest.resolve() != target.resolve():
        dest = target.with_name(f"{wanted} ({n}){suffix}")
        n += 1
    if dest.resolve() == target.resolve():
        return target
    try:
        target.rename(dest)
    except OSError:
        return target
    return dest


def sync_after_rename(track: Track, old: Path, new: Path) -> None:
    """改名后把 Track 里的路径字段同步过去，界面和后续操作才不会指向旧文件。"""
    if old == new:
        return
    if track.out_path is not None and track.out_path == old:
        track.out_path = new
    elif track.path == old:
        # 原地写入：改的就是源文件本身
        track.path = new


def apply_pending(
    tracks: Sequence[Track],
    progress: Optional[Callable[[int, int, Track], None]] = None,
    cancel: Optional[threading.Event] = None,
) -> BatchResult:
    """执行写入。只处理有歌词或封面的曲目。"""
    result = BatchResult()
    pending = [
        t for t in tracks
        if (t.lyrics is not None) or (t.cover_bytes is not None)
    ]
    result.total = len(pending)
    total = len(pending)
    for index, track in enumerate(pending, 1):
        if cancel is not None and cancel.is_set():
            result.messages.append("已取消")
            break
        # 已经写过、且内容一个字都没改：不再重复写，避免把文件反复改坏
        if track.unchanged_since_write:
            track.status = "已写入"
            result.skipped += 1
            result.messages.append(f"{track.path.name}: 内容没变，跳过重复写入")
            if progress is not None:
                progress(index, total, track)
            continue
        track.status = "写入中"
        try:
            cover = (track.cover_bytes, track.cover_mime) if track.cover_bytes else None
            target = materialize_target(track)
            # 歌名/歌手优先用选中结果的，音乐软件里才不会显示「未知歌手」
            meta = resolve_meta(track)
            write_tags(
                target,
                lyrics=track.lyrics,
                cover=cover,
                title=meta[0],
                artist=meta[1],
            )
            track.status = "已写入"
            # 写完以磁盘为准回读一次，别凭内存猜「有/无」
            refresh_tag_state(track, target)
            track.error = ""
            # 文件名只留歌名
            if meta[0]:
                new_path = rename_to_title(track, target, meta[0])
                sync_after_rename(track, target, new_path)
            # 记下这次写进去的内容，再点一次就不会重复写
            track.mark_written()
            result.success += 1
        except Exception as exc:
            track.status = "失败"
            track.error = friendly_write_error(exc, track.target_path)
            result.failed += 1
            result.messages.append(f"{track.path.name}: {track.error}")
        if progress is not None:
            progress(index, total, track)
    return result


def preview_text(track: Track, limit: int = 12) -> str:
    """返回歌词预览文本。"""
    if not track.lyrics:
        return "（这首歌还没有歌词）"
    lines = [ln.strip() for ln in track.lyrics.splitlines() if ln.strip()]
    if is_lrc(track.lyrics):
        shown = lines[: limit]
    else:
        shown = lines[: limit]
    more = "" if len(lines) <= limit else f"\n…（共 {len(lines)} 行）"
    return "\n".join(shown) + more
