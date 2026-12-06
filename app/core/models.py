"""数据模型定义。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, List, Optional, Tuple

if TYPE_CHECKING:  # 仅用于类型标注，避免循环导入
    from .online import SongHit

# 支持的音频扩展名
AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".mp4", ".aac", ".ogg", ".opus", ".wav", ".aiff", ".wma"}

# 当前启用（用户确认的核心三件套）
ENABLED_EXTENSIONS = {".mp3", ".flac", ".m4a"}

FORMAT_LABELS = {
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".m4a": "M4A",
    ".mp4": "M4A",
}

# ---------------------------------------------------------------- 匹配状态
MATCH_PENDING = "待分类"       # 刚扫描进来，还没判断
MATCH_AUTO = "已匹配"          # 自带歌名歌手，已自动搜到候选
MATCH_NEED = "需补充"          # 缺歌名或歌手，要手动填
MATCH_CHOSEN = "已选择"        # 用户已选定某条结果
MATCH_NONE = "无结果"          # 搜过但没搜到
MATCH_DONE = "已写入"

# 会话恢复时用不了的指纹占位：只表示「文件里已经有词和图」，
# 具体内容没存，按「不会再写一遍」处理。
RESTORED_MARK = "restored"


def is_audio_file(path) -> bool:
    """是否为需要处理的音频文件。"""
    return Path(path).suffix.lower() in ENABLED_EXTENSIONS


def signature_of(
    lyrics: Optional[str],
    cover: Optional[bytes],
    title: str,
    artist: str,
    tag_key: str = "",
) -> str:
    """把「要写进文件的东西」压成一个短指纹。

    歌词、封面、歌名、歌手、以及这条结果的来源/专辑，任意一样不同就是新内容。
    """
    import hashlib

    digest = hashlib.sha1()
    digest.update((lyrics or "").encode("utf-8", "ignore"))
    digest.update(b"\x00")
    if cover:
        digest.update(hashlib.sha1(cover).digest())
    digest.update(b"\x00")
    digest.update((title or "").encode("utf-8", "ignore"))
    digest.update(b"\x00")
    digest.update((artist or "").encode("utf-8", "ignore"))
    digest.update(b"\x00")
    digest.update((tag_key or "").encode("utf-8", "ignore"))
    return digest.hexdigest()


def format_label(path) -> str:
    return FORMAT_LABELS.get(Path(path).suffix.lower(), Path(path).suffix.lstrip(".").upper())


# 「歌名 - 歌手」或「歌手 - 歌名」，中间允许若干分隔符
_SPLIT_NAME = re.compile(r"\s*(?:[-–—_]{1,2}|--)\s+")


def guess_from_filename(path) -> tuple[str, str]:
    """从文件名猜 (歌名, 歌手)。猜不出返回空串。

    只做保守猜测：像「告白 - 王欣宇」这种，两边都非空才采信。
    """
    stem = Path(path).stem
    # 去掉常见后缀噪声
    stem = re.sub(r"\s*[\[\(（【][^\]\)）】]*[\]\)）】]\s*$", "", stem).strip()
    parts = [p.strip() for p in _SPLIT_NAME.split(stem) if p.strip()]
    if len(parts) == 2:
        left, right = parts
        # 绝大多数下载来的文件是「歌名 - 歌手」。
        # 少数是反过来的，猜错了也没关系：界面会把推测出来的名字标成橙色，
        # 匹配时也会自动对调再试一次；用户还能点 ⇄ 一键互换。
        return left, right
    return "", ""


@dataclass
class Track:
    """一首待处理的曲目。"""

    path: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    track_no: int = 0

    # 文件里现有的标签状态
    has_lyrics: bool = False
    has_cover: bool = False
    format_name: str = ""

    # 准备写入的内容
    lyrics: Optional[str] = None
    lyrics_source: str = ""
    cover_bytes: Optional[bytes] = None
    cover_source: str = ""
    cover_mime: str = "image/jpeg"
    artwork_url: str = ""

    # 批量匹配
    match_state: str = MATCH_PENDING
    candidates: List[Any] = field(default_factory=list)   # List[SongHit]
    chosen: Optional[Any] = None                          # Optional[SongHit]
    match_note: str = ""
    meta_from_file: bool = False   # 歌名/歌手是否来自文件名猜测
    # 同目录同名 .lrc 头部写的 [ti:] [ar:]，这是「这首歌到底叫什么」的硬证据
    lrc_title: str = ""
    lrc_artist: str = ""
    # 歌名和歌手对调之后才搜到对得上的结果（说明原标签很可能是反的）
    swapped_order: bool = False
    # 已经确认过顺序反了，并且已经自动把歌名歌手对调纠正过来
    order_fixed: bool = False
    # 搜到了结果，但没有一条时长对得上，界面上闪一闪提醒
    duration_mismatch: bool = False
    # 处理状态
    status: str = "待处理"
    error: str = ""
    # 扩展名与实际内容不符时的提示（不影响处理）
    format_note: str = ""

    # 复制模式：标签写到 out_path，源文件不动
    out_path: Optional[Path] = None
    source_root: Optional[Path] = None
    copy_mode: bool = False

    # 上一次成功写入时，写进去的内容指纹。用来判断「又点了一次写入，但什么都没改」
    written_sig: str = ""

    @property
    def target_path(self) -> Path:
        """实际要写入的文件。复制模式下是输出副本。"""
        return self.out_path or self.path

    @property
    def is_copy(self) -> bool:
        return self.out_path is not None and self.out_path != self.path

    @property
    def display_path(self) -> str:
        return str(self.target_path)

    @property
    def suffix(self) -> str:
        return self.path.suffix.lower()

    @property
    def display_name(self) -> str:
        """用于界面展示的名称。"""
        if self.artist and self.title:
            return f"{self.artist} - {self.title}"
        return self.title or self.path.stem

    @property
    def title_for_search(self) -> str:
        """用于网络搜索的歌名。"""
        return self.title or self.path.stem

    @property
    def has_metadata(self) -> bool:
        """是否同时具备歌名与歌手。"""
        return bool(self.title.strip() and self.artist.strip())

    @property
    def needs_manual(self) -> bool:
        """是否需要人工补充歌名/歌手。"""
        return not self.has_metadata

    @property
    def lyrics_state(self) -> str:
        if self.status in {"写入中", "已写入", "失败"}:
            return self.status
        if self.lyrics:
            return f"待写入（{len(self.lyrics)} 字）"
        if self.has_lyrics:
            return "已有歌词"
        return "无"

    @property
    def cover_state(self) -> str:
        if self.status in {"写入中", "已写入", "失败"}:
            return self.status
        if self.cover_bytes:
            src = self.cover_source or "已选"
            return f"待写入（{src}）"
        if self.has_cover:
            return "已有封面"
        return "无"

    @property
    def match_hint(self) -> str:
        """匹配列上显示的短标签。"""
        if self.status == "已写入" or self.match_state == MATCH_DONE:
            return "已写入"
        if self.match_state == MATCH_CHOSEN:
            return "已选择"
        if self.match_state == MATCH_NEED:
            return "需补充"
        if self.match_state == MATCH_AUTO:
            return f"已匹配 {len(self.candidates)}"
        if self.match_state == MATCH_NONE:
            return "无结果"
        if self.match_state == MATCH_PENDING:
            return "待分类"
        return self.match_state

    def classify(self) -> None:
        """判断自带信息是否齐全，设置初始匹配状态。"""
        if self.has_metadata:
            if self.match_state in {MATCH_PENDING, MATCH_NEED}:
                self.match_state = MATCH_PENDING
        else:
            self.match_state = MATCH_NEED

    def fill_from_filename(self) -> bool:
        """歌名/歌手缺失时，尝试用文件名补齐。返回是否补了内容。"""
        if self.has_metadata:
            return False
        title, artist = guess_from_filename(self.path)
        changed = False
        if title and not self.title.strip():
            self.title = title
            changed = True
        if artist and not self.artist.strip():
            self.artist = artist
            changed = True
        if changed:
            self.meta_from_file = True
            self.match_state = MATCH_PENDING
        return changed

    def repair_reversed_order(self) -> bool:
        """歌名和歌手整个反了的话，把它们对调回来。返回是否改动了。

        认三种硬证据，任意一条成立就说明顺序确实反了：

          1) 联网时「把歌名歌手对调才搜到对得上的结果」（swapped_order）。
             正着搜不到、反着搜到了，说明原标签就是反的。
          2) 同目录同名 .lrc 头部写的 [ti:] [ar:] 和当前歌名歌手互为镜像。
             那就是反的 —— LRC 头部永远是「歌名/歌手」，不会反过来。
          3) 两段文字里有一段和 LRC 的 [ti:] 完全一致、另一段和 [ar:] 一致，
             只是位置错了。

        不拿「文件名」当证据：文件名本身也可能是「歌手 - 歌名」，
        只凭「标签和文件名互为镜像」就对调，会把本来正确的文件改坏。

        修好之后把 swapped_order 清掉、记到 order_fixed 上：
        这个函数会被反复调用（每次取 meta 都调），
        留着 swapped_order 会导致每调一次就翻一次。
        """
        title = (self.title or "").strip()
        artist = (self.artist or "").strip()

        reversed_now = bool(self.swapped_order)
        if not reversed_now and title and artist and title != artist:
            # LRC 头部是这首歌自己的元信息，比文件名可信：
            # [ti:告白][ar:王欣宇] 而当前是 title=王欣宇 artist=告白
            if self.lrc_title and self.lrc_artist:
                if self._same(title, self.lrc_artist) and self._same(artist, self.lrc_title):
                    reversed_now = True

        if not reversed_now:
            return False
        if not title or not artist or title == artist:
            self.swapped_order = False
            return False

        self.title, self.artist = artist, title
        # 用过的证据立刻作废：这个函数每次取 meta 都会调，
        # 留着 lrc_title/lrc_artist 会和刚换好的标题再次互为镜像，一调就翻回去。
        self.lrc_title = ""
        self.lrc_artist = ""
        self.swapped_order = False
        self.order_fixed = True
        self.match_state = MATCH_PENDING
        return True

    @staticmethod
    def _same(left: str, right: str) -> bool:
        """两串是否指同一个名字（忽略大小写、空格与常见标点）。"""
        drop = " \t\u3000·・,，.。-_/&、"
        def norm(text: str) -> str:
            text = (text or "").lower()
            return "".join(ch for ch in text if ch not in drop)
        a, b = norm(left), norm(right)
        return bool(a) and a == b

    # ------------------------------------------------------------ 重复写入
    def payload_signature(self, planned_hit: Any = None) -> str:
        """要写进文件的内容指纹：歌词 + 封面 + 歌名 + 歌手。

        只要这几样没变，再点一次写入就是重复劳动。
        `planned_hit` 用于「选了一条新结果但还没写」时预估这次要写什么。
        """
        title, artist = self._planned_meta(planned_hit)
        hit = planned_hit if planned_hit is not None else self.chosen
        tag_key = ""
        if hit is not None:
            tag_key = "{}|{}".format(
                getattr(hit, "platform", ""), getattr(hit, "album", "")
            )
        return signature_of(self.lyrics, self.cover_bytes, title, artist, tag_key)

    def _planned_meta(self, planned_hit: Any = None) -> Tuple[str, str]:
        hit = planned_hit if planned_hit is not None else self.chosen
        if hit is not None:
            return (
                str(getattr(hit, "title", "") or "").strip(),
                str(getattr(hit, "artist", "") or "").strip(),
            )
        return self.title.strip(), self.artist.strip()

    @property
    def unchanged_since_write(self) -> bool:
        """上次写完之后，要写的内容没有任何变化。"""
        if self.written_sig == RESTORED_MARK:
            # 重开软件后只剩「文件里确实已经有词和图」这个事实，
            # 具体内容没存进会话，就当它没变过，别再写一遍。
            return True
        return bool(self.written_sig) and self.written_sig == self.payload_signature()

    def same_as_written(self, planned_hit: Any) -> bool:
        """换成的这条结果，写进去的内容和上次一模一样。"""
        if not self.written_sig or self.written_sig == RESTORED_MARK:
            return False
        return self.written_sig == self.payload_signature(planned_hit)

    def mark_written(self) -> None:
        """记下这次写进去的内容指纹。"""
        self.written_sig = self.payload_signature()

    def mark_touched(self) -> None:
        """歌名/歌词/封面被手动改过，之前的写入记录作废，允许重新写。"""
        self.written_sig = ""

    # ------------------------------------------------------------ 警告
    def warning_list(self) -> List[Tuple[str, str]]:
        """能总结出原因的问题，返回 [(等级, 说明)]。

        等级只有两种：`error` 会挡住处理，`warn` 只是提醒。
        """
        items: List[Tuple[str, str]] = []

        if self.error:
            items.append(("error", f"上次写入失败：{self.error}"))

        if self.unchanged_since_write:
            items.append(
                (
                    "warn",
                    "这首歌已经写过一次标签，写完到现在内容没任何改动。"
                    "再点写入不会重复写，免得把文件改坏；"
                    "真要重写，先换一条匹配结果或改一下歌词/封面。",
                )
            )

        if not self.title.strip() and not self.artist.strip():
            items.append(("error", "没有歌名和歌手，无法联网匹配。选中这一行，在下方填写歌名和歌手。"))
        elif not self.title.strip():
            items.append(("error", "缺少歌名，无法联网匹配。选中这一行补上歌名。"))
        elif not self.artist.strip():
            items.append(
                ("warn", "缺少歌手。只按歌名搜索，容易匹配到翻唱或其他版本，建议补上歌手。")
            )

        if self.meta_from_file:
            items.append(
                ("warn", "歌名/歌手是从文件名猜出来的，标签里原本没有。必要时会补搜一轮对调顺序。")
            )

        if self.swapped_order:
            items.append(
                ("warn", "这次是按「歌名/歌手对调」搜到的，说明原来的标签很可能是反的。")
            )

        if self.order_fixed:
            items.append(
                ("warn", "原来的标签把歌名和歌手写反了，已自动对调回来，写入时会按正确顺序写。")
            )

        if self.format_note:
            items.append(("warn", self.format_note))

        if self.duration <= 0:
            items.append(
                ("warn", "读不出这首歌的时长，没法按长度筛候选，可能匹配到试听片段或其他版本。")
            )
        elif self.duration < 60:
            items.append(
                ("warn", f"这首歌只有 {int(self.duration)} 秒，本身就短。如果它其实是完整歌曲，说明文件可能只是试听片段。")
            )

        if self.match_state == MATCH_NONE:
            detail = self.match_note or "所有音源都没搜到"
            if self.duration_mismatch:
                items.append(
                    (
                        "error",
                        f"搜到了结果，但没有一条时长对得上（{detail}）。"
                        "正序没搜到合适的，对调歌名歌手又搜了一轮也没对上，"
                        "可能是现场版、翻唱或试听片段；也可以自己改一下歌名再匹配。",
                    )
                )
            else:
                items.append(("error", f"没有匹配到结果：{detail}。可以换个写法填歌名，或在音源设置里多开几个来源。"))

        if self.duration_mismatch and self.match_state != MATCH_NONE:
            items.append(
                (
                    "warn",
                    "这次搜到的结果时长都对不上，已全部排除。"
                    "对调歌名歌手也补搜过一轮，可能只是别的版本（现场、翻唱、试听）。",
                )
            )

        if self.match_state == MATCH_CHOSEN and self.chosen is not None:
            gap = 0.0
            try:
                if self.duration > 0 and getattr(self.chosen, "duration", 0) > 0:
                    gap = abs(self.duration - float(self.chosen.duration))
            except (TypeError, ValueError):
                gap = 0.0
            if gap > 10:
                items.append(
                    ("warn", f"选中的这条和本地文件长度差了 {int(gap)} 秒，可能不是同一个版本，写入前建议试听确认。")
                )

        if self.chosen is not None and getattr(self.chosen, "platform", ""):
            if not getattr(self.chosen, "artwork", ""):
                items.append(("warn", "这条结果没有封面图，只会写入歌词。"))

        return items

    @property
    def warning_level(self) -> str:
        """`error` / `warn` / 空字符串，供列表显示图标。"""
        levels = [level for level, _ in self.warning_list()]
        if "error" in levels:
            return "error"
        if "warn" in levels:
            return "warn"
        return ""
