"""在线歌词检索：通过 MusicFree 音源插件拿歌词与封面。"""
from __future__ import annotations

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..providers.bridge import NodeBridge, PluginError
from .lyrics import is_lrc

# 常见的噪声后缀，比对时可忽略
_NOISE = re.compile(
    r"[\(（\[【].*?[\)）\]】]|"
    r"\b(official|mv|live|remix|cover|inst|instrumental|伴奏|翻唱|现场|"
    r"高音质|无损|完整版|原唱|女声|男声|dj|demo)\b",
    re.IGNORECASE,
)


@dataclass
class PluginInfo:
    """一个已加载的音源插件。"""

    file: str
    name: str
    platform: str
    version: str = ""
    author: str = ""
    description: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.platform)


@dataclass
class SongHit:
    """一条搜索结果。"""

    title: str
    artist: str
    album: str
    duration: float
    artwork: str
    platform: str
    plugin: str
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def duration_text(self) -> str:
        if not self.duration:
            return "--:--"
        total = int(self.duration)
        return f"{total // 60}:{total % 60:02d}"

    @property
    def display(self) -> str:
        album = f" · {self.album}" if self.album else ""
        return f"{self.title} - {self.artist}{album}"


def normalize_text(text: str) -> str:
    """规整文本用于相似度比对。"""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).lower()
    text = _NOISE.sub(" ", text)
    text = re.sub(r"[\s\-_·、，,。.／/\\|:：]+", "", text)
    return text.strip()


def similarity(left: str, right: str) -> float:
    """计算两段文本的相似度（0~1）。"""
    a, b = normalize_text(left), normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if a in b or b in a:
        # 短串被长串包含：按长度比打折，避免「晴天」命中一大堆 B 站长标题
        ratio = min(la, lb) / max(la, lb)
        return 0.55 + 0.45 * ratio
    # 用最长公共子序列比例衡量
    prev = [0] * (lb + 1)
    for i in range(1, la + 1):
        cur = [0] * (lb + 1)
        ca = a[i - 1]
        for j in range(1, lb + 1):
            if ca == b[j - 1]:
                cur[j] = prev[j - 1] + 1
            else:
                cur[j] = cur[j - 1] if cur[j - 1] > prev[j] else prev[j]
        prev = cur
    return prev[lb] / max(la, lb)


def score_hit(hit: SongHit, title: str, artist: str, duration: float = 0.0) -> float:
    """给一条结果打分。

    给了本地时长时会算时长相近度：几分钟的歌不可能匹配到一分钟不到的结果，
    因此时长差得离谱的直接重罚，排在候选列表末尾。
    """
    title_score = similarity(hit.title, title)
    if not artist:
        score = title_score
    else:
        artist_score = similarity(hit.artist, artist)
        # 标题为主，歌手为辅
        score = title_score * 0.72 + artist_score * 0.28
    if duration > 0 and hit.duration > 0:
        score *= duration_factor(duration, hit.duration)
    return score


# 时长容差：|差值| 在 FREE 秒内视为完全一致，之后线性衰减到 MAX_DELTA 秒
DURATION_FREE = 3.0
DURATION_MAX_DELTA = 120.0
# 差得超过这个秒数就基本不可能是同一首歌（可在设置里调）
DURATION_REJECT = 90.0
# 另外再按比例收紧：本地时长的 30% 以内，且至少给 10 秒
DURATION_RATIO = 0.30
DURATION_MIN_TOLERANCE = 10.0
# 音源没给时长时的打分折价（无法核对，但也不能当满分）
DURATION_UNKNOWN_FACTOR = 0.72
# 第一轮最好那条到了这个分数，就认为"确实搜到这首歌了"，不再对调歌名歌手补搜。
# 实测：标签正常时正确结果基本都在 0.95 以上；标签读反时正序只会搜到
# 「别人转的、时长勉强对得上」的干扰项，分数集中在 0.50~0.60。
# 取 0.75 正好把这两类分开，又留出足够余量给歌名带版本后缀的情况。
WEAK_SCORE = 0.75


def duration_factor(local: float, remote: float) -> float:
    """时长相近度系数（0.12~1.0）。

    差值 ≤ 3 秒不打折；3~120 秒线性从 1.0 掉到 0.12。
    远端没给时长时无法核对，给一个中等折价，避免压过有确切时长的候选。
    """
    if local <= 0:
        return 1.0
    if remote <= 0:
        return DURATION_UNKNOWN_FACTOR
    delta = abs(local - remote)
    if delta <= DURATION_FREE:
        return 1.0
    span = DURATION_MAX_DELTA - DURATION_FREE
    ratio = min(1.0, (delta - DURATION_FREE) / span)
    return 1.0 - 0.88 * ratio


def effective_tolerance(local: float, tolerance: float = DURATION_REJECT) -> float:
    """实际生效的容差（秒）。

    默认容差下对短音频收紧：3 秒的片段只容忍 10 秒差，
    整曲（几分钟）才用满 tolerance。用户主动把容差调得比默认更宽，
    说明他自己要放宽，此时不再按比例收紧。
    """
    if tolerance <= 0:
        tolerance = DURATION_REJECT
    if local <= 0 or tolerance > DURATION_REJECT:
        return tolerance
    scaled = local * DURATION_RATIO
    return max(DURATION_MIN_TOLERANCE, min(tolerance, scaled))


def duration_reject(local: float, remote: float, tolerance: float = DURATION_REJECT) -> bool:
    """时长差太多，直接判为不是同一首。

    tolerance 是允许的最大差值（秒），可在设置里调；
    实际判定用 effective_tolerance，短音频会收得更紧。
    远端没给时长（0）时无法判断，交给名字/歌手分去裁决。
    """
    if local <= 0 or remote <= 0:
        return False
    return abs(local - remote) > effective_tolerance(local, tolerance)


def rank_hits(
    hits: Sequence[SongHit],
    title: str,
    artist: str,
    local_duration: float = 0.0,
    tolerance: float = DURATION_REJECT,
    limit: int = 5,
    threshold: float = 0.30,
) -> Tuple[List[SongHit], float, int]:
    """按时长过滤 + 匹配度排序 + 去重。返回 (保留的候选, 最高分, 被时长挡掉几条)。"""
    pool = [h for h in hits if not duration_reject(local_duration, h.duration, tolerance)]
    dropped = len(hits) - len(pool)
    scored = sorted(
        pool,
        key=lambda h: score_hit(h, title, artist, local_duration),
        reverse=True,
    )
    kept: List[SongHit] = []
    seen = set()
    for hit in scored:
        score = score_hit(hit, title, artist, local_duration)
        if score < threshold:
            continue
        key = ((hit.title or "").strip().lower(), (hit.artist or "").strip().lower())
        if key in seen:
            continue
        seen.add(key)
        kept.append(hit)
        if len(kept) >= limit:
            break
    best = score_hit(kept[0], title, artist, local_duration) if kept else 0.0
    return kept, best, dropped


@dataclass
class BothOrderResult:
    """歌名/歌手正序与反序各匹配一次之后的结果。"""

    hits: List[SongHit] = field(default_factory=list)
    swapped: bool = False          # 最终采用的是「反序」那一次
    forward_best: float = 0.0
    reverse_best: float = 0.0
    forward_hits: int = 0
    reverse_hits: int = 0
    raw_hits: int = 0              # 两次合起来搜到多少条（去重前）
    dropped: int = 0               # 被时长挡掉多少条
    second_round: bool = False     # 正序不够看，又补搜了一次反序

    @property
    def any_hits(self) -> bool:
        return bool(self.hits)


def search_both_orders(
    service: "LyricService",
    title: str,
    artist: str,
    local_duration: float = 0.0,
    enabled: Optional[Sequence[str]] = None,
    tolerance: float = DURATION_REJECT,
    limit: int = 5,
    threshold: float = 0.30,
    per_plugin: int = 6,
    forward_raw: Optional[Sequence[SongHit]] = None,
) -> BothOrderResult:
    """先按正常顺序搜一轮；只有这一轮不可靠时，才对调歌名歌手补搜第二轮。

    为什么不再每首都搜两遍：每首歌的次数翻倍，用户能明显感觉到慢。
    而绝大多数歌的标签本来就是对的，正序一轮就能搜到**时长对得上**的结果，
    这时候再搜一遍纯属浪费。

    只有这一轮「时长对得上、但名字对不上」时，才怀疑是歌名歌手被读反了，
    对调之后再搜第二轮。对调后如果搜到了时长相符、歌名歌手也能对上的结果，
    就采用它并标记 ``swapped``，界面上会提示「这次是按对调顺序搜到的」。
    """
    title = (title or "").strip()
    artist = (artist or "").strip()
    result = BothOrderResult()

    if not title:
        return result

    # 没有歌手、或歌名歌手完全一样：对调之后关键词还是同一个，只搜一轮
    if not artist or artist.lower() == title.lower():
        hits = service.search_all(title, enabled, per_plugin=per_plugin)
        kept, best, dropped = rank_hits(
            hits, title, artist, local_duration, tolerance, limit, threshold
        )
        result.hits = kept
        result.forward_best = best
        result.forward_hits = len(kept)
        result.raw_hits = len(hits)
        result.dropped = dropped
        return result

    # ---- 第一轮：正常顺序
    if forward_raw is not None:
        # 调用方已经搜过这一轮了（批量匹配是两轮分开跑的），直接复用，不重复搜
        first_raw = list(forward_raw)
    else:
        first_raw = list(
            service.search_all(f"{title} {artist}", enabled, per_plugin=per_plugin) or []
        )
    forward_raw = first_raw
    forward, forward_best, forward_dropped = rank_hits(
        forward_raw, title, artist, local_duration, tolerance, limit, threshold
    )
    result.forward_best = forward_best
    result.forward_hits = len(forward)
    result.raw_hits = len(forward_raw)
    result.dropped = forward_dropped

    # ---- 判断这一轮算不算搜到了：时长对得上、而且名字也对得上，就不用再折腾了
    if forward and forward_best >= WEAK_SCORE:
        result.hits = forward
        return result

    # ---- 第二轮：对调歌名歌手再搜
    result.second_round = True
    reverse_raw = list(service.search_all(f"{artist} {title}", enabled, per_plugin=per_plugin) or [])
    reverse, reverse_best, reverse_dropped = rank_hits(
        reverse_raw, artist, title, local_duration, tolerance, limit, threshold
    )
    result.reverse_best = reverse_best
    result.reverse_hits = len(reverse)
    result.raw_hits += len(reverse_raw)
    result.dropped += reverse_dropped

    if reverse and (reverse_best > forward_best or not forward):
        result.hits = reverse
        result.swapped = True
    else:
        result.hits = forward
    return result


class LyricService:
    """封装插件检索，线程安全由调用方保证。"""

    def __init__(self, bridge: Optional[NodeBridge] = None) -> None:
        self.bridge = bridge or NodeBridge()
        self._plugins: List[PluginInfo] = []

    # ------------------------------------------------------------ 插件管理
    def load_plugins(self, directories: Sequence[Path]) -> List[PluginInfo]:
        """扫描所有插件目录。"""
        seen: Dict[str, PluginInfo] = {}
        for directory in directories:
            try:
                raw = self.bridge.scan(directory)
            except PluginError:
                continue
            for item in raw:
                file = item.get("file", "")
                if not file or file in seen:
                    continue
                info = PluginInfo(
                    file=file,
                    name=item.get("name") or Path(file).stem,
                    platform=item.get("platform") or "",
                    version=item.get("version") or "",
                    author=item.get("author") or "",
                    description=item.get("description") or "",
                    error=item.get("error") or "",
                )
                seen[file] = info
        self._plugins = sorted(seen.values(), key=lambda p: (not p.ok, p.name))
        return self._plugins

    @property
    def plugins(self) -> List[PluginInfo]:
        return list(self._plugins)

    def usable_plugins(self, enabled: Optional[Sequence[str]] = None) -> List[PluginInfo]:
        """可用的插件，可按平台过滤。"""
        allowed = set(enabled) if enabled else None
        out = []
        for plugin in self._plugins:
            if not plugin.ok:
                continue
            if allowed is not None and plugin.platform not in allowed:
                continue
            out.append(plugin)
        return out

    # ------------------------------------------------------------ 搜索
    def _fetch_plugin(
        self, plugin: PluginInfo, keyword: str, per_plugin: int
    ) -> List[SongHit]:
        """问一个插件。失败就当它没结果，不让整批搜索挂掉。"""
        try:
            res = self.bridge.search(plugin.file, keyword, 1)
        except (PluginError, Exception):
            return []
        out: List[SongHit] = []
        for item in (res.get("items") or [])[:per_plugin]:
            out.append(
                SongHit(
                    title=item.get("title", ""),
                    artist=item.get("artist", ""),
                    album=item.get("album", ""),
                    duration=float(item.get("duration") or 0),
                    artwork=item.get("artwork", ""),
                    platform=item.get("platform") or plugin.platform,
                    plugin=plugin.file,
                    raw={"_raw": item.get("_raw"), "_id": item.get("id")},
                )
            )
        return out

    def search_all(
        self,
        keyword: str,
        enabled: Optional[Sequence[str]] = None,
        per_plugin: int = 10,
        workers: Optional[int] = None,
    ) -> List[SongHit]:
        """在所有可用插件里搜索。

        插件之间是**同时**问的：7 个音源一起发出请求，总耗时接近最慢的那一个，
        而不是排成一条队一个个来。返回顺序仍按插件顺序，结果稳定可复现。
        """
        keyword = (keyword or "").strip()
        if not keyword:
            return []
        plugins = self.usable_plugins(enabled)
        if not plugins:
            return []
        if len(plugins) == 1 or (workers is not None and workers <= 1):
            chunks = [self._fetch_plugin(p, keyword, per_plugin) for p in plugins]
        else:
            limit = min(len(plugins), workers or len(plugins))
            with ThreadPoolExecutor(max_workers=limit) as pool:
                chunks = list(
                    pool.map(lambda p: self._fetch_plugin(p, keyword, per_plugin), plugins)
                )
        hits: List[SongHit] = []
        for chunk in chunks:
            hits.extend(chunk)
        return hits

    def pick_best(
        self,
        hits: Sequence[SongHit],
        title: str,
        artist: str,
        threshold: float = 0.62,
        duration: float = 0.0,
    ) -> Optional[SongHit]:
        """从结果里挑最匹配的一条。"""
        best: Optional[SongHit] = None
        best_score = 0.0
        for hit in hits:
            if duration_reject(duration, hit.duration):
                continue
            score = score_hit(hit, title, artist, duration)
            if score > best_score:
                best, best_score = hit, score
        if best is not None and best_score >= threshold:
            return best
        return None

    # ------------------------------------------------------------ 歌词
    def fetch_lyric(self, hit: SongHit, prefer_translation: bool = False) -> str:
        """取一条结果的歌词。"""
        raw = hit.raw.get("_raw")
        if raw is None:
            raise PluginError("搜索结果缺少原始数据")
        data = self.bridge.lyric(hit.plugin, raw)
        lrc = data.get("rawLrc") or ""
        if prefer_translation and data.get("translation"):
            return merge_translation(lrc, data["translation"])
        return lrc

    def fetch_for_track(
        self,
        title: str,
        artist: str,
        enabled: Optional[Sequence[str]] = None,
        threshold: float = 0.62,
        duration: float = 0.0,
    ) -> Tuple[Optional[SongHit], str, List[SongHit]]:
        """为单曲检索并抓取歌词。返回 (选中, 歌词, 全部候选)。"""
        keyword = f"{title} {artist}".strip() if artist else title
        hits = self.search_all(keyword, enabled)
        if not hits and artist:
            hits = self.search_all(title, enabled)
        best = self.pick_best(hits, title, artist, threshold, duration)
        if best is None:
            return None, "", hits
        try:
            lyric = self.fetch_lyric(best)
        except PluginError:
            return best, "", hits
        return best, lyric, hits

    def close(self) -> None:
        self.bridge.close()


def merge_translation(lrc: str, translation: str) -> str:
    """把翻译逐行附加到原歌词同一时间戳上（同一时间戳两行）。"""
    if not translation:
        return lrc
    if not is_lrc(lrc) or not is_lrc(translation):
        return lrc
    from .lyrics import parse_lrc

    pairs, _ = parse_lrc(translation)
    mapping = {ms: text for ms, text in pairs if text}
    if not mapping:
        return lrc
    entries, _ = parse_lrc(lrc)
    out: List[str] = []
    for ms, text in entries:
        mm, rest = divmod(ms, 60_000)
        ss, msec = divmod(rest, 1000)
        stamp = f"[{mm:02d}:{ss:02d}.{msec // 10:02d}]"
        out.append(stamp + text)
        extra = mapping.get(ms)
        if extra and extra != text:
            out.append(stamp + extra)
    return "\n".join(out)
