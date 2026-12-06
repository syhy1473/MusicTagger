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
        from .online import WEAK_SCORE, rank_hits, search_both_orders

        ok = empty = 0
        total = len(self._tracks)
        done = 0
        # 第一轮没搜到足够可靠结果的，留到第二轮对调歌名歌手再搜
        pending: list = []

        def finish(track: Track, index: int, hits: list, note: str) -> None:
            nonlocal ok, empty, done
            track.candidates = list(hits)
            track.match_note = note
            if hits:
                ok += 1
            else:
                empty += 1
            done += 1
            self.track_done.emit(index - 1, track, hits, note)
            self.progress.emit(done, total)

        def stopped() -> bool:
            return self._cancel.is_set() or self.isInterruptionRequested()

        # ---- 第一轮：只按正常顺序（歌名在前）搜
        for index, track in enumerate(self._tracks, 1):
            if stopped():
                return
            track.duration_mismatch = False
            track.swapped_order = False
            if track.needs_manual:
                finish(track, index, [], "缺歌名或歌手")
                continue
            try:
                hits = self._service.search_all(
                    f"{track.title_for_search} {track.artist}".strip(),
                    self._enabled,
                    per_plugin=6,
                )
                kept, best, dropped = rank_hits(
                    hits,
                    track.title_for_search,
                    track.artist,
                    local_duration=track.duration,
                    tolerance=self._tolerance,
                    limit=self._limit,
                    threshold=0.30,
                )
            except Exception as exc:
                finish(track, index, [], f"{type(exc).__name__}: {exc}")
                continue

            if kept and best >= WEAK_SCORE:
                # 正常顺序就找到了确凿的结果，不用再补搜
                finish(track, index, kept, self._note(kept, dropped, "", False))
                continue
            # 要么没结果，要么只有「时长勉强对得上、名字对不上」的弱结果，
            # 留到第二轮对调歌名歌手再试（第一轮的结果带过去，不重复搜）
            pending.append((index, track, hits, dropped))

        # ---- 第二轮：只对第一轮不太对劲的歌，把歌名歌手对调再搜
        for index, track, raw_first, dropped_first in pending:
            if stopped():
                return
            try:
                result = search_both_orders(
                    self._service,
                    track.title_for_search,
                    track.artist,
                    local_duration=track.duration,
                    enabled=self._enabled,
                    tolerance=self._tolerance,
                    limit=self._limit,
                    threshold=0.30,
                    forward_raw=raw_first,
                )
                hits = result.hits
                track.swapped_order = result.swapped
                if result.swapped:
                    # 反序才搜得到，等于确认了原标签的歌名歌手是反的。
                    # 光提示不够——后面的写入会照抄 Track 上的字段，
                    # 所以这里必须真的对调，否则写回文件还是反的。
                    track.repair_reversed_order()
                raw_hits = result.raw_hits
                dropped = result.dropped
                if hits:
                    note = self._note(hits, dropped, "", result.swapped)
                else:
                    note = (
                        f"没有时长相近的结果（已排除 {dropped} 条）"
                        if dropped
                        else "没有足够相近的结果"
                    )
                track.duration_mismatch = bool(not hits and raw_hits and dropped)
            except Exception as exc:
                hits = []
                note = f"{type(exc).__name__}: {exc}"
            finish(track, index, hits, note)

        self.finished_ok.emit(ok, empty)

    @staticmethod
    def _note(hits: list, dropped: int, prefix: str, swapped: bool) -> str:
        note = hits[0].display if hits else ""
        if swapped:
            note += "（歌名歌手对调后才搜到，已自动采用）"
        if dropped:
            note += f"（按时长排除 {dropped} 条）"
        return (prefix + note) if prefix else note


class ApplyHitWorker(QThread):
    """选定一条结果后：取歌词 + 下载封面 + 写入标签，一次完成。"""

    progress = Signal(str)              # 过程说明
    finished_ok = Signal(str, bool, str)  # (来源, 是否写入封面, 说明)
    skipped = Signal(str)               # 内容和上次写进去的一模一样，没重复写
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
        from .batch import materialize_target, rename_to_title, resolve_meta, sync_after_rename
        from .lyrics import tidy_lyrics
        from .tagger import friendly_write_error, guess_cover_mime, write_tags

        track = self._track
        hit = self._hit
        try:
            # 上一次已经写过，这次又要写同样的东西：不重复写，提醒一下就行
            if track.same_as_written(hit):
                self.skipped.emit(
                    "这首歌已经写过一次，内容没有改动，没有重复写入。"
                    "想重写请先换一条匹配结果，或改一下歌词/封面。"
                )
                return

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
            meta = resolve_meta(track)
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
            # 记下这次写进去的内容，再点一次就不会重复写
            track.mark_written()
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
