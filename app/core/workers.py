"""后台工作线程：扫描、在线检索、写入。"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import List, Optional, Sequence

from PySide6.QtCore import QObject, QThread, Signal

from .batch import apply_pending, load_tracks, scan_folder
from .models import Track
from .online import LyricService, SongHit


class ScanWorker(QThread):
    """扫描目录并读取标签。"""

    progress = Signal(int, int, str)
    finished_ok = Signal(list)
    failed = Signal(str)

    def __init__(self, paths: Sequence[Path], recurse: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._recurse = recurse

    def run(self) -> None:
        try:
            files: List[tuple[Path, Path]] = []   # (文件, 所属源根目录)
            seen = set()
            for path in self._paths:
                path = Path(path)
                root = path if path.is_dir() else path.parent
                for found in scan_folder(path, self._recurse):
                    key = str(found).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append((found, root))
            total = len(files)
            tracks: List[Track] = []
            for index, (file, root) in enumerate(files, 1):
                if self.isInterruptionRequested():
                    break
                loaded = load_tracks([file])
                for track in loaded:
                    track.source_root = root
                tracks.extend(loaded)
                if loaded:
                    self.progress.emit(index, total, loaded[0].path.name)
            self.finished_ok.emit(tracks)
        except Exception as exc:  # 保证 UI 不会卡死
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class PluginLoadWorker(QThread):
    """加载插件目录。"""

    finished_ok = Signal(list)
    failed = Signal(str)

    def __init__(self, service: LyricService, directories: Sequence[Path], parent=None) -> None:
        super().__init__(parent)
        self._service = service
        self._dirs = list(directories)

    def run(self) -> None:
        try:
            plugins = self._service.load_plugins(self._dirs)
            self.finished_ok.emit(plugins)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class SearchWorker(QThread):
    """在线搜索歌词。"""

    finished_ok = Signal(object, list)  # (SongHit|None, 所有命中)
    failed = Signal(str)

    def __init__(
        self,
        service: LyricService,
        keyword: str,
        title: str = "",
        artist: str = "",
        enabled: Optional[Sequence[str]] = None,
        threshold: float = 0.62,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._keyword = keyword
        self._title = title
        self._artist = artist
        self._enabled = enabled
        self._threshold = threshold

    def run(self) -> None:
        try:
            hits = self._service.search_all(self._keyword, self._enabled)
            best = self._service.pick_best(hits, self._title, self._artist, self._threshold)
            self.finished_ok.emit(best, hits)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class LyricFetchWorker(QThread):
    """按选定的搜索命中抓歌词。"""

    finished_ok = Signal(str, str)  # (lrc 文本, 来源描述)
    failed = Signal(str)

    def __init__(self, service: LyricService, hit: SongHit, parent=None) -> None:
        super().__init__(parent)
        self._service = service
        self._hit = hit

    def run(self) -> None:
        try:
            text = self._service.fetch_lyric(self._hit)
            source = f"{self._hit.platform} · {self._hit.title}"
            self.finished_ok.emit(text, source)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AutoLyricWorker(QThread):
    """批量自动匹配在线歌词。"""

    track_done = Signal(int, object, str)   # (索引, Track, 说明)
    progress = Signal(int, int)
    finished_ok = Signal(int, int)          # (成功, 失败)

    def __init__(
        self,
        service: LyricService,
        tracks: Sequence[Track],
        enabled: Optional[Sequence[str]] = None,
        threshold: float = 0.62,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._tracks = list(tracks)
        self._enabled = enabled
        self._threshold = threshold
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        ok = fail = 0
        total = len(self._tracks)
        for index, track in enumerate(self._tracks, 1):
            if self._cancel.is_set() or self.isInterruptionRequested():
                break
            note = ""
            try:
                hit, lyric, _ = self._service.fetch_for_track(
                    track.title_for_search,
                    track.artist,
                    self._enabled,
                    self._threshold,
                    track.duration,
                )
                if hit is None:
                    note = "未匹配到"
                    fail += 1
                elif not lyric:
                    note = f"匹配到但无歌词（{hit.platform}）"
                    fail += 1
                else:
                    track.lyrics = lyric
                    track.lyrics_source = f"在线·{hit.platform}"
                    note = f"{hit.title} - {hit.artist}"
                    ok += 1
                    if hit.artwork and not track.cover_bytes:
                        track.artwork_url = hit.artwork
            except Exception as exc:
                note = f"{type(exc).__name__}: {exc}"
                fail += 1
            self.track_done.emit(index - 1, track, note)
            self.progress.emit(index, total)
        self.finished_ok.emit(ok, fail)


class WriteWorker(QThread):
    """批量写入标签。"""

    progress = Signal(int, int, str)
    finished_ok = Signal(object)  # BatchResult

    def __init__(self, tracks: Sequence[Track], parent=None) -> None:
        super().__init__(parent)
        self._tracks = list(tracks)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        def on_progress(index: int, total: int, track: Track) -> None:
            self.progress.emit(index, total, track.path.name)

        result = apply_pending(self._tracks, on_progress, self._cancel)
        self.finished_ok.emit(result)


class BatchMatchWorker(QThread):
    """批量搜索候选：每首歌取若干条最相近的结果，不做写入。"""

    track_done = Signal(int, object, list, str)   # (序号, Track, 候选列表, 说明)
    progress = Signal(int, int)
    finished_ok = Signal(int, int)                # (有候选数, 无候选数)

    def __init__(
        self,
        service: LyricService,
        tracks: Sequence[Track],
        enabled: Optional[Sequence[str]] = None,
        limit: int = 5,
        tolerance: float = 90.0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._tracks = list(tracks)
        self._enabled = enabled
        self._limit = limit
        self._tolerance = tolerance
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        from .online import duration_reject, score_hit

        ok = empty = 0
        total = len(self._tracks)
        for index, track in enumerate(self._tracks, 1):
            if self._cancel.is_set() or self.isInterruptionRequested():
                break
            note = ""
            hits: list = []
            track.duration_mismatch = False
            try:
                if track.needs_manual:
                    note = "缺歌名或歌手"
                else:
                    keyword = f"{track.title_for_search} {track.artist}".strip()
                    raw_hits = self._service.search_all(keyword, self._enabled, per_plugin=6)
                    if not raw_hits and track.artist:
                        raw_hits = self._service.search_all(
                            track.title_for_search, self._enabled, per_plugin=6
                        )
                    # 时长差太多的直接丢掉：几分钟的歌不会被一分钟的结果顶掉
                    local = track.duration
                    pool = [
                        h for h in raw_hits
                        if not duration_reject(local, h.duration, self._tolerance)
                    ]
                    dropped = len(raw_hits) - len(pool)
                    # 按匹配度排序，同时按 歌名+歌手 去重
                    scored = sorted(
                        pool,
                        key=lambda h: score_hit(h, track.title_for_search, track.artist, local),
                        reverse=True,
                    )
                    seen = set()
                    for hit in scored:
                        if score_hit(hit, track.title_for_search, track.artist, local) < 0.30:
                            continue
                        key = (hit.title.strip().lower(), hit.artist.strip().lower())
                        if key in seen:
                            continue
                        seen.add(key)
                        hits.append(hit)
                        if len(hits) >= self._limit:
                            break
                    if hits:
                        note = hits[0].display
                        if dropped:
                            note += f"（按时长排除 {dropped} 条）"
                    else:
                        note = (
                            f"没有时长相近的结果（已排除 {dropped} 条）"
                            if dropped
                            else "没有足够相近的结果"
                        )
                    # 有搜索结果但全被时长挡掉：多半是歌名歌手读反了，界面上要闪一下提醒
                    track.duration_mismatch = bool(raw_hits and dropped and not hits)
            except Exception as exc:
                note = f"{type(exc).__name__}: {exc}"
            track.candidates = list(hits)
            track.match_note = note
            if hits:
                ok += 1
            else:
                empty += 1
            self.track_done.emit(index - 1, track, hits, note)
            self.progress.emit(index, total)
        self.finished_ok.emit(ok, empty)


class ApplyHitWorker(QThread):
    """选定一条结果后：取歌词 + 下载封面 + 写入标签，一次完成。"""

    progress = Signal(str)              # 过程说明
    finished_ok = Signal(str, bool, str)  # (来源, 是否写入封面, 说明)
    failed = Signal(str)

    def __init__(
        self,
        service: LyricService,
        track: Track,
        hit: SongHit,
        lyric_mode: str = "auto",
        keep_existing_cover: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._track = track
        self._hit = hit
        self._mode = lyric_mode
        self._keep_cover = keep_existing_cover

    def run(self) -> None:
        from .batch import chosen_meta, materialize_target, rename_to_title, sync_after_rename
        from .lyrics import tidy_lyrics
        from .tagger import friendly_write_error, guess_cover_mime, write_tags

        track = self._track
        hit = self._hit
        try:
            self.progress.emit("正在获取歌词…")
            text = self._service.fetch_lyric(hit)
            text = tidy_lyrics(text, self._mode) if text else ""
            if not text.strip():
                self.failed.emit("这条结果没有歌词")
                return

            cover = None
            wrote_cover = False
            # 自带封面（文件里已有或本次已选）则不替换
            if not (self._keep_cover and (track.has_cover or track.cover_bytes)):
                if hit.artwork:
                    self.progress.emit("正在下载封面…")
                    try:
                        import urllib.request

                        req = urllib.request.Request(
                            hit.artwork,
                            headers={"User-Agent": "Mozilla/5.0 FullMusicTagger"},
                        )
                        with urllib.request.urlopen(req, timeout=15) as resp:
                            data = resp.read()
                        if data:
                            cover = (data, guess_cover_mime(data))
                            wrote_cover = True
                    except Exception:
                        # 封面失败不影响歌词写入
                        cover = None

            self.progress.emit("正在写入标签…")
            target = materialize_target(track)
            meta = chosen_meta(track)
            write_tags(
                target,
                lyrics=text,
                cover=cover,
                title=meta[0],
                artist=meta[1],
            )

            track.lyrics = text
            track.lyrics_source = f"在线·{hit.platform}"
            if cover is not None:
                track.cover_bytes = cover[0]
                track.cover_mime = cover[1]
                track.cover_source = f"在线·{hit.platform}"
            track.chosen = hit
            track.status = "已写入"
            track.error = ""
            track.duration_mismatch = False
            # 文件名只留歌名，音乐软件里不会显示成「歌名 - 未知歌手」
            if meta[0]:
                new_path = rename_to_title(track, target, meta[0])
                sync_after_rename(track, target, new_path)
                target = new_path
            # 以刚写入的那个文件为准回读，别凭内存猜「有/无」
            from .batch import refresh_tag_state

            refresh_tag_state(track, target)
            self.finished_ok.emit(f"{hit.platform} · {hit.display}", wrote_cover, "")
        except Exception as exc:
            track.status = "失败"
            track.error = friendly_write_error(exc, track.target_path)
            self.failed.emit(track.error)


class CoverFetchWorker(QThread):
    """下载在线封面。"""

    finished_ok = Signal(bytes, str, str)  # (字节, mime, 来源)
    failed = Signal(str)

    def __init__(self, url: str, parent=None) -> None:
        super().__init__(parent)
        self._url = url

    def run(self) -> None:
        try:
            import urllib.request

            request = urllib.request.Request(
                self._url, headers={"User-Agent": "Mozilla/5.0 FullMusicTagger"}
            )
            with urllib.request.urlopen(request, timeout=15) as resp:
                data = resp.read()
            from .tagger import guess_cover_mime

            self.finished_ok.emit(data, guess_cover_mime(data), self._url)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
