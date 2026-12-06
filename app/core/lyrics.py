"""LRC 歌词的编码识别、解析与规范化。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, List, Tuple

# [mm:ss.xx] / [mm:ss:xx] / [mm:ss]
_TIME_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
# 元信息标签，如 [ar:xxx]
_META_TAG = re.compile(r"^\[(ar|ti|al|by|offset|re|ve|length|kana|hash|sign|qq|total|id):", re.IGNORECASE)


def decode_bytes(data: bytes) -> str:
    """尽力解码歌词字节串，自动识别常见编码。"""
    if not data:
        return ""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith(b"\xff\xfe\x00\x00"):
        return data[4:].decode("utf-32-le", errors="replace")
    if data.startswith(b"\x00\x00\xfe\xff"):
        return data[4:].decode("utf-32-be", errors="replace")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", errors="replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", errors="replace")

    for enc in ("utf-8", "gb18030", "big5", "shift_jis"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def read_lyric_file(path) -> str:
    """读取本地歌词文件并统一换行。"""
    text = decode_bytes(Path(path).read_bytes())
    return text.replace("\r\n", "\n").replace("\r", "\n")


def is_lrc(text: str) -> bool:
    """文本是否带时间轴。"""
    return bool(_TIME_TAG.search(text or ""))


def _fraction_to_ms(frac: str) -> int:
    if not frac:
        return 0
    frac = frac[:3]
    if len(frac) == 1:
        return int(frac) * 100
    if len(frac) == 2:
        return int(frac) * 10
    return int(frac)


def _unescape_newlines(text: str) -> str:
    """有些音源返回的是被转义过的一整行（字面量 \\n）。先还原成真正的换行，
    否则 parse_lrc 会把整段当成一行，只剩最后一句。"""
    text = text or ""
    if "\\n" not in text and "\\r" not in text:
        return text
    return text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\r", "\n")


_META_FIELD = re.compile(r"^\[(ti|ar|al):(.*?)\]\s*$", re.IGNORECASE)


def parse_lrc_meta(text: str) -> dict:
    """从 LRC 头部取 [ti:] [ar:] [al:]，取不到就留空。

    这是很有力的一条证据：同目录同名的 .lrc 一定是配这一首歌的，
    里面写的歌名歌手比文件名里的顺序可信得多 ——
    文件名可能被写成「歌手 - 歌名」，LRC 头部却总是「[ti:歌名][ar:歌手]」。
    """
    found = {"title": "", "artist": "", "album": ""}
    for line in (text or "").splitlines()[:40]:
        match = _META_FIELD.match(line.strip())
        if not match:
            continue
        key = {"ti": "title", "ar": "artist", "al": "album"}[match.group(1).lower()]
        value = match.group(2).strip()
        if value and not found[key]:
            found[key] = value
    return found


def parse_lrc(text: str) -> Tuple[List[Tuple[int, str]], List[str]]:
    """解析 LRC。

    返回 ([(毫秒, 歌词)], [没有时间轴的非注释行])。
    """
    entries: List[Tuple[int, str]] = []
    others: List[str] = []
    text = _unescape_newlines(text)
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        stamps = list(_TIME_TAG.finditer(line))
        if not stamps:
            if not _META_TAG.match(line) and not line.startswith("["):
                others.append(line)
            continue
        content = line[stamps[-1].end():].strip()
        for m in stamps:
            mm = int(m.group(1))
            ss = int(m.group(2))
            ms = _fraction_to_ms(m.group(3) or "")
            entries.append((mm * 60_000 + ss * 1000 + ms, content))
    entries.sort(key=lambda item: item[0])
    return entries, others


def normalize_lrc(text: str, keep_metadata: bool = True) -> str:
    """规范化为标准 LRC：去空行、去重、时间排序、统一 [mm:ss.xx] 格式。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not is_lrc(text):
        return text.strip("\n")

    meta: List[str] = []
    entries, _ = parse_lrc(text)
    if keep_metadata:
        for raw in text.splitlines():
            line = raw.strip()
            if _META_TAG.match(line):
                meta.append(line)

    # 去重（同一时间戳同一内容）
    seen = set()
    unique: List[Tuple[int, str]] = []
    for ms, content in entries:
        key = (ms, content)
        if key in seen:
            continue
        seen.add(key)
        unique.append((ms, content))

    out: List[str] = list(meta)
    for ms, content in unique:
        mm, rest = divmod(ms, 60_000)
        ss, msec = divmod(rest, 1000)
        out.append(f"[{mm:02d}:{ss:02d}.{msec // 10:02d}]{content}")
    return "\n".join(out)


def lyrics_to_text(text: str) -> str:
    """把 LRC 转成纯文本（去时间轴），用于不支持时间轴的场景。"""
    if not is_lrc(text):
        return (text or "").strip()
    entries, _ = parse_lrc(text)
    lines: List[str] = []
    for _, content in entries:
        if content and (not lines or lines[-1] != content):
            lines.append(content)
    return "\n".join(lines)


def lyrics_line_count(text: str) -> int:
    if not text:
        return 0
    if is_lrc(text):
        entries, _ = parse_lrc(text)
        return len(entries)
    return len([ln for ln in text.splitlines() if ln.strip()])


def tidy_lyrics(text: str, mode: str = "auto") -> str:
    """按模式整理歌词。

    mode: auto（有时间轴就规范化 LRC，否则保留纯文本）/ lrc / text
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if mode == "text":
        return lyrics_to_text(text)
    if mode == "lrc":
        return normalize_lrc(text)
    return normalize_lrc(text) if is_lrc(text) else text


def iter_lyric_candidates(folder: Path, stem: str) -> Iterable[Path]:
    """在目录里找与音频同名的歌词文件。"""
    for ext in (".lrc", ".LRC", ".txt", ".LRC.txt"):
        candidate = folder / f"{stem}{ext}"
        if candidate.is_file():
            yield candidate
