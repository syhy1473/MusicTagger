"""音频标签读写：歌词（USLT/LYRICS/©lyr）与封面（APIC/picture/covr）。"""
from __future__ import annotations

import io
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import mutagen
from mutagen.id3 import APIC, TIT2, TPE1, ID3, USLT, ID3NoHeaderError
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4, MP4Cover
from mutagen.mp3 import MP3

from .lyrics import is_lrc, lyrics_to_text

# 常见的封面文件名（小写比较）
COVER_FILENAMES = (
    "cover.jpg", "cover.jpeg", "cover.png", "cover.webp",
    "folder.jpg", "folder.jpeg", "folder.png",
    "front.jpg", "front.jpeg", "front.png",
    "album.jpg", "albumart.jpg", "albumartsmall.jpg",
    "artwork.jpg", "artwork.png",
)

MIME_BY_SUFFIX = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
}

FORMAT_LABELS_FULL = {
    "mp3": "MP3",
    "flac": "FLAC",
    "m4a": "M4A",
    "ogg": "OGG",
    "wav": "WAV",
    "aiff": "AIFF",
    "wma": "WMA",
}


@dataclass
class TagSnapshot:
    """一个文件的标签现状。"""

    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    track_no: int = 0
    has_lyrics: bool = False
    has_cover: bool = False
    format_name: str = ""
    error: str = ""


def format_name_of(path) -> str:
    suffix = Path(path).suffix.lower()
    return {
        ".mp3": "MP3", ".flac": "FLAC", ".m4a": "M4A", ".mp4": "M4A",
        ".ogg": "OGG", ".opus": "OPUS", ".wav": "WAV",
        ".aiff": "AIFF", ".wma": "WMA",
    }.get(suffix, suffix.lstrip(".").upper())


def _skip_id3v2(handle) -> int:
    """跳过开头的 ID3v2 标签，返回其后偏移；没有则返回 0。"""
    handle.seek(0)
    head = handle.read(10)
    if len(head) < 10 or head[:3] != b"ID3":
        return 0
    size_bytes = head[6:10]
    size = (
        ((size_bytes[0] & 0x7F) << 21)
        | ((size_bytes[1] & 0x7F) << 14)
        | ((size_bytes[2] & 0x7F) << 7)
        | (size_bytes[3] & 0x7F)
    )
    footer = 10 if head[5] & 0x10 else 0
    return 10 + size + footer


def detect_format(path) -> str:
    """按文件内容判断真实格式，返回 'mp3' / 'flac' / 'm4a' / 'ogg' / 'wav' / 'aiff' / 'wma' / ''。

    不信任扩展名：网上常见把 MP3 改名成 .flac 的文件。
    """
    path = Path(path)
    try:
        with path.open("rb") as handle:
            offset = _skip_id3v2(handle)
            handle.seek(offset)
            head = handle.read(12)
    except OSError:
        return ""

    if len(head) >= 4 and head[:4] == b"fLaC":
        return "flac"
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return "m4a"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    if head[:16] == b"0&\xb2u\x8ef\xcf\x11\xa6\xd9\x00\xaa\x00b\xcel":
        return "wma"
    # MPEG 帧同步：11 个 1
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return "mp3"
    # 前面有 ID3v2 但后面既不是 fLaC 也不是帧同步，仍按 MP3 处理
    if offset > 0:
        return "mp3"
    return ""


def guessed_format(path) -> str:
    """真实格式；探测失败时退回扩展名。"""
    fmt = detect_format(path)
    if fmt:
        return fmt
    suffix = Path(path).suffix.lower()
    return {
        ".mp3": "mp3", ".flac": "flac", ".m4a": "m4a", ".mp4": "m4a",
        ".aac": "m4a", ".ogg": "ogg", ".opus": "ogg",
        ".wav": "wav", ".aiff": "aiff", ".aif": "aiff", ".wma": "wma",
    }.get(suffix, "")


def format_mismatch(path) -> str:
    """扩展名与实际内容不符时，返回一句人话说明；否则返回空串。"""
    actual = detect_format(path)
    if not actual:
        return ""
    suffix = Path(path).suffix.lower()
    claimed = {
        ".mp3": "mp3", ".flac": "flac", ".m4a": "m4a", ".mp4": "m4a",
        ".aac": "m4a", ".ogg": "ogg", ".opus": "ogg",
        ".wav": "wav", ".aiff": "aiff", ".aif": "aiff", ".wma": "wma",
    }.get(suffix, "")
    if not claimed or claimed == actual:
        return ""
    labels = {
        "mp3": "MP3", "flac": "FLAC", "m4a": "M4A",
        "ogg": "OGG", "wav": "WAV", "aiff": "AIFF", "wma": "WMA",
    }
    return f"扩展名是 {labels.get(claimed, claimed.upper())}，实际内容是 {labels.get(actual, actual.upper())}"


def guess_cover_mime(data: bytes, fallback: str = "image/jpeg") -> str:
    """按文件头判断图片类型。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    return fallback


def read_snapshot(path) -> TagSnapshot:
    """读取文件当前的标题、歌手、歌词、封面状态。"""
    path = Path(path)
    kind = guessed_format(path)
    snap = TagSnapshot(format_name=FORMAT_LABELS_FULL.get(kind, kind.upper()))
    try:
        if kind == "mp3":
            audio = MP3(str(path))
            snap.duration = audio.info.length if audio.info else 0.0
            tags = audio.tags
            if tags is not None:
                snap.title = str(tags.get("TIT2", "") or "")
                snap.artist = str(tags.get("TPE1", "") or "")
                snap.album = str(tags.get("TALB", "") or "")
                snap.has_lyrics = bool(tags.getall("USLT"))
                snap.has_cover = bool(tags.getall("APIC"))
                trck = str(tags.get("TRCK", "") or "")
                if trck:
                    try:
                        snap.track_no = int(trck.split("/")[0])
                    except ValueError:
                        snap.track_no = 0
        elif kind == "flac":
            audio = FLAC(str(path))
            snap.duration = audio.info.length if audio.info else 0.0
            snap.title = (audio.get("title") or [""])[0]
            snap.artist = (audio.get("artist") or [""])[0]
            snap.album = (audio.get("album") or [""])[0]
            snap.has_lyrics = bool(
                audio.get("lyrics") or audio.get("unsyncedlyrics")
                or audio.get("syncedlyrics")
            )
            snap.has_cover = bool(audio.pictures)
            track = (audio.get("tracknumber") or [""])[0]
            if track:
                try:
                    snap.track_no = int(str(track).split("/")[0])
                except ValueError:
                    snap.track_no = 0
        elif kind == "m4a":
            audio = MP4(str(path))
            snap.duration = audio.info.length if audio.info else 0.0
            tags = audio.tags or {}
            snap.title = (tags.get("\xa9nam") or [""])[0]
            snap.artist = (tags.get("\xa9ART") or [""])[0]
            snap.album = (tags.get("\xa9alb") or [""])[0]
            snap.has_lyrics = bool(tags.get("\xa9lyr"))
            snap.has_cover = bool(tags.get("covr"))
            trkn = tags.get("trkn")
            if trkn:
                snap.track_no = int(trkn[0][0])
        else:
            audio = mutagen.File(str(path), easy=True)
            if audio is None:
                snap.error = "不支持的文件格式"
                return snap
            snap.duration = getattr(audio.info, "length", 0.0)
            snap.title = (audio.get("title") or [""])[0]
            snap.artist = (audio.get("artist") or [""])[0]
    except Exception as exc:  # 损坏文件、非音频等
        snap.error = _friendly_error(exc, path)
    return snap


def friendly_write_error(exc: Exception, path=None) -> str:
    """把写入标签时的异常翻译成人话。"""
    text = str(exc)
    # mutagen 会把底层的 PermissionError 包成 MutagenError，只能看文本
    if isinstance(exc, PermissionError) or "Permission denied" in text or "拒绝访问" in text:
        if path is not None and not _can_write(path):
            return (
                "没有写入权限。\n"
                "文件可能被设为「只读」，或者正被播放器/网盘同步占用。\n"
                "可以右键文件 → 属性 → 去掉「只读」，或先关掉占用它的程序再试。"
            )
        return "没有写入权限（可能被播放器或网盘同步占用）"
    if isinstance(exc, FileNotFoundError) or "No such file" in text:
        return "文件不存在或已被移动"
    if isinstance(exc, OSError) and "No space left" in text:
        return "磁盘空间不足"
    if isinstance(exc, ValueError):
        return str(exc)
    name = type(exc).__name__
    if name in {"FLACNoHeaderError", "HeaderNotFoundError", "MP4StreamInfoError"}:
        detail = _friendly_error(exc, path) if path is not None else ""
        return detail or f"文件格式异常（{name}）"
    return f"{name}: {exc}"


def _can_write(path) -> bool:
    """尽量判断文件现在能不能写（只读属性 / 独占占用）。"""
    try:
        p = Path(path)
        if not (p.stat().st_mode & stat.S_IWRITE):
            return False
        with open(p, "r+b"):
            return True
    except OSError:
        return False


def _friendly_error(exc: Exception, path) -> str:
    """把底层异常翻译成人话。"""
    name = type(exc).__name__
    text = str(exc)
    if name == "FLACNoHeaderError":
        actual = detect_format(path)
        if actual and actual != "flac":
            label = FORMAT_LABELS_FULL.get(actual, actual.upper())
            return (
                f"文件内容实际是 {label}，不是 FLAC。"
                f"程序会按 {label} 处理；如需彻底纠正可自行改扩展名。"
            )
        return "文件不是有效的 FLAC（可能已损坏或下载不完整）"
    if name == "HeaderNotFoundError":
        actual = detect_format(path)
        if actual:
            label = FORMAT_LABELS_FULL.get(actual, actual.upper())
            return f"文件内容实际是 {label}，与扩展名不符"
        return "找不到音频头，文件可能已损坏"
    if name == "MP4StreamInfoError":
        return "文件不是有效的 MP4/M4A（可能已损坏）"
    if isinstance(exc, PermissionError):
        return "没有权限读写该文件（可能被其他程序占用）"
    if isinstance(exc, FileNotFoundError):
        return "文件不存在或已被移动"
    return f"{name}: {text}"


# --------------------------------------------------------------------------
# 封面自动发现
# --------------------------------------------------------------------------

def find_cover_in_folder(folder) -> Optional[Path]:
    """在同目录里按约定文件名找封面（不区分大小写）。"""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    by_lower = {}
    for entry in folder.iterdir():
        if entry.is_file():
            by_lower.setdefault(entry.name.lower(), entry)
    for name in COVER_FILENAMES:
        hit = by_lower.get(name)
        if hit is not None:
            return hit
    # 退一步：任意 jpg/png 但名字里带 cover/album/front
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        lower = entry.name.lower()
        if lower.endswith((".jpg", ".jpeg", ".png", ".webp")) and any(
            key in lower for key in ("cover", "album", "front", "artwork", "folder")
        ):
            return entry
    return None


def load_cover_bytes(path) -> tuple[bytes, str]:
    """读入封面字节并判断 mime。"""
    path = Path(path)
    data = path.read_bytes()
    mime = guess_cover_mime(data, MIME_BY_SUFFIX.get(path.suffix.lower(), "image/jpeg"))
    return data, mime


def extract_cover_bytes(path) -> Optional[tuple[bytes, str]]:
    """从音频文件里读出已有封面。"""
    path = Path(path)
    kind = guessed_format(path)
    try:
        if kind == "mp3":
            audio = MP3(str(path))
            if audio.tags is None:
                return None
            pics = audio.tags.getall("APIC")
            if pics:
                return pics[0].data, pics[0].mime or guess_cover_mime(pics[0].data)
        elif kind == "flac":
            audio = FLAC(str(path))
            if audio.pictures:
                pics = sorted(audio.pictures, key=lambda p: 0 if p.type == 3 else 1)
                return pics[0].data, pics[0].mime or guess_cover_mime(pics[0].data)
        elif kind == "m4a":
            audio = MP4(str(path))
            covers = (audio.tags or {}).get("covr")
            if covers:
                fmt = covers[0].imageformat
                mime = "image/png" if fmt == MP4Cover.FORMAT_PNG else "image/jpeg"
                return bytes(covers[0]), mime
    except Exception:
        return None
    return None


def read_lyrics_text(path) -> str:
    """读出文件里已有的歌词文本（LRC 或纯文本）。"""
    path = Path(path)
    kind = guessed_format(path)
    try:
        if kind == "mp3":
            audio = MP3(str(path))
            if audio.tags is None:
                return ""
            frames = audio.tags.getall("USLT")
            return str(frames[0].text) if frames else ""
        if kind == "flac":
            audio = FLAC(str(path))
            for key in ("lyrics", "unsyncedlyrics", "syncedlyrics"):
                values = audio.get(key)
                if values:
                    return str(values[0])
            return ""
        if kind == "m4a":
            audio = MP4(str(path))
            values = (audio.tags or {}).get("\xa9lyr")
            return str(values[0]) if values else ""
        audio = mutagen.File(str(path), easy=True)
        if audio is not None:
            values = audio.get("lyrics") or audio.get("unsyncedlyrics")
            if values:
                return str(values[0])
    except Exception:
        return ""
    return ""


# --------------------------------------------------------------------------
# 写入
# --------------------------------------------------------------------------

def _clear_readonly(path: Path) -> bool:
    """去掉只读属性；返回原本是否是只读。"""
    try:
        mode = path.stat().st_mode
    except OSError:
        return False
    if mode & stat.S_IWRITE:
        return False
    try:
        os.chmod(path, mode | stat.S_IWRITE | stat.S_IREAD)
        return True
    except OSError:
        return False


def _restore_readonly(path: Path) -> None:
    """把只读属性加回去（原本只读的文件，改完仍是只读）。"""
    try:
        mode = path.stat().st_mode
        os.chmod(path, mode & ~stat.S_IWRITE)
    except OSError:
        pass


def _atomic_rewrite(path: Path, writer) -> None:
    """把文件复制到临时文件，改副本后再替换，避免写坏原文件。

    网上下的音乐常带「只读」属性（复制过来的也会继承），
    这时临时副本同样只读、mutagen 打不开、替换也会被拒，所以要先把属性清掉，
    写完再按原样恢复。
    """
    path = Path(path)
    target_was_readonly = _clear_readonly(path)
    tmp_path: Optional[Path] = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=path.stem + ".", suffix=path.suffix, dir=str(path.parent)
        )
        os.close(fd)
        tmp_path = Path(tmp_name)
        # 复制会连同只读属性一起继承，再清一次
        shutil.copy2(path, tmp_path)
        _clear_readonly(tmp_path)
        writer(tmp_path)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                _clear_readonly(tmp_path)
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        if target_was_readonly and path.exists():
            _restore_readonly(path)


def _write_mp3(
    tmp_path: Path,
    lyrics: Optional[str],
    cover: Optional[tuple[bytes, str]],
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> None:
    try:
        tags = ID3(str(tmp_path))
    except ID3NoHeaderError:
        tags = ID3()

    # 移除旧歌词/封面再写，避免堆积多条
    if lyrics is not None:
        tags.delall("USLT")
        tags.add(USLT(encoding=3, lang="XXX", desc="", text=lyrics))
    if cover is not None:
        data, mime = cover
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
    if title is not None:
        tags.delall("TIT2")
        tags.add(TIT2(encoding=3, text=title))
    if artist is not None:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=3, text=artist))
    tags.save(str(tmp_path), v2_version=3)


def _write_flac(
    tmp_path: Path,
    lyrics: Optional[str],
    cover: Optional[tuple[bytes, str]],
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> None:
    audio = FLAC(str(tmp_path))
    if lyrics is not None:
        audio["LYRICS"] = [lyrics]
        if is_lrc(lyrics):
            audio["UNSYNCEDLYRICS"] = [lyrics_to_text(lyrics)]
        else:
            audio.pop("UNSYNCEDLYRICS", None)
    if cover is not None:
        data, mime = cover
        audio.clear_pictures()
        pic = Picture()
        pic.type = 3
        pic.mime = mime
        pic.desc = "Cover"
        pic.data = data
        pic.width, pic.height, pic.depth = _probe_image_size(data)
        audio.add_picture(pic)
    if title is not None:
        audio["TITLE"] = [title]
    if artist is not None:
        audio["ARTIST"] = [artist]
    audio.save()


def _write_m4a(
    tmp_path: Path,
    lyrics: Optional[str],
    cover: Optional[tuple[bytes, str]],
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> None:
    audio = MP4(str(tmp_path))
    if audio.tags is None:
        audio.add_tags()
    if lyrics is not None:
        audio["\xa9lyr"] = [lyrics]
    if cover is not None:
        data, mime = cover
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(data, imageformat=fmt)]
    if title is not None:
        audio["\xa9nam"] = [title]
    if artist is not None:
        audio["\xa9ART"] = [artist]
    audio.save()


def _probe_image_size(data: bytes) -> tuple[int, int, int]:
    """尽量取图片宽高与位深，失败则填 0。"""
    try:
        from PIL import Image  # 可选依赖

        with Image.open(io.BytesIO(data)) as img:
            mode_depth = {"1": 1, "L": 8, "P": 8, "RGB": 24, "RGBA": 32, "CMYK": 32}
            return img.width, img.height, mode_depth.get(img.mode, 24)
    except Exception:
        return 0, 0, 0


def write_tags(
    path,
    lyrics: Optional[str] = None,
    cover: Optional[tuple[bytes, str]] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> None:
    """给单个文件写入歌词、封面，以及歌名/歌手。

    lyrics 为 None 表示不动歌词；cover 为 None 表示不动封面；
    title/artist 为 None 表示不动这两个字段。
    """
    path = Path(path)
    if lyrics is None and cover is None and title is None and artist is None:
        return
    kind = guessed_format(path)
    if not kind:
        raise ValueError(f"无法识别的音频格式：{path.name}")

    def _writer(tmp: Path) -> None:
        if kind == "mp3":
            _write_mp3(tmp, lyrics, cover, title, artist)
        elif kind == "flac":
            _write_flac(tmp, lyrics, cover, title, artist)
        elif kind == "m4a":
            _write_m4a(tmp, lyrics, cover, title, artist)
        elif kind == "ogg":
            _write_ogg(tmp, lyrics, cover, title, artist)
        else:
            raise ValueError(f"{FORMAT_LABELS_FULL.get(kind, kind)} 暂不支持写入标签")

    _atomic_rewrite(path, _writer)


def _write_ogg(
    tmp_path: Path,
    lyrics: Optional[str],
    cover: Optional[tuple[bytes, str]],
    title: Optional[str] = None,
    artist: Optional[str] = None,
) -> None:
    import base64

    from mutagen.oggopus import OggOpus
    from mutagen.oggvorbis import OggVorbis

    try:
        audio = OggOpus(str(tmp_path))
        key = "metadata_block_picture"
    except Exception:
        audio = OggVorbis(str(tmp_path))
        key = "METADATA_BLOCK_PICTURE"

    if lyrics is not None:
        audio["LYRICS"] = [lyrics]
    if cover is not None:
        data, mime = cover
        pic = Picture()
        pic.type = 3
        pic.mime = mime
        pic.desc = "Cover"
        pic.data = data
        audio[key] = [base64.b64encode(pic.write()).decode("ascii")]
    if title is not None:
        audio["TITLE"] = [title]
    if artist is not None:
        audio["ARTIST"] = [artist]
    audio.save()
