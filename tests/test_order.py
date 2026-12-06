"""歌名/歌手正反两种顺序同时匹配的自测。

不需要联网：用一个假的 LyricService，按关键词返回预设结果。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.online import (  # noqa: E402
    BothOrderResult,
    SongHit,
    rank_hits,
    search_both_orders,
)


def make_hit(title: str, artist: str, duration: float, platform: str = "test") -> SongHit:
    return SongHit(
        title=title, artist=artist, album="", duration=duration,
        artwork="", platform=platform, plugin=f"{platform}.plugin.js",
    )


class FakeService:
    """按关键词查表的假服务。记录收到的关键词，供断言使用。"""

    def __init__(self, table: dict) -> None:
        self.table = table
        self.keywords: list = []

    def search_all(self, keyword, enabled=None, per_plugin=10):
        self.keywords.append(keyword)
        return list(self.table.get(keyword, []))


def case_rank() -> None:
    hits = [
        make_hit("晴天", "周杰伦", 269.0),
        make_hit("晴天 (Live)", "周杰伦", 402.0),
        make_hit("晴天", "周杰伦", 12.0),
        make_hit("晴天", "周杰伦", 268.0),   # 与第一条同名同歌手，应被去重
    ]
    kept, best, dropped = rank_hits(hits, "晴天", "周杰伦", local_duration=269.0)
    titles = [h.title for h in kept]
    assert "晴天" in titles, titles
    assert dropped >= 1, f"短片段应被时长挡掉，实际 dropped={dropped}"
    assert best > 0.6, best
    assert len(kept) <= 3, titles
    print(f"  rank_hits: 保留 {len(kept)} 条，最高分 {best:.2f}，挡掉 {dropped} 条")


def case_reverse_wins() -> None:
    """标签被读反（歌名栏里装的其实是歌手名），对调之后才搜得到时长对得上的结果。"""
    # 本地：歌名="王欣宇"、歌手="告白"（读反了，真名反着）
    svc = FakeService(
        {
            "王欣宇 告白": [make_hit("王欣宇", "告白", 58.0)],           # 只有一分钟试听
            "告白 王欣宇": [make_hit("告白", "王欣宇", 249.0)],          # 真正的完整版
        }
    )
    result = search_both_orders(
        svc, title="王欣宇", artist="告白", local_duration=249.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert isinstance(result, BothOrderResult)
    assert result.hits, "应该至少有一条候选"
    assert abs(result.hits[0].duration - 249.0) < 1, result.hits[0].duration
    assert result.hits[0].title == "告白", result.hits[0].title
    assert result.swapped is True, "应标记为「按反序搜到」"
    assert set(svc.keywords) == {"王欣宇 告白", "告白 王欣宇"}, svc.keywords
    print(f"  反序胜出: {result.hits[0].title}-{result.hits[0].artist} "
          f"{result.hits[0].duration:.0f}s（正序 {result.forward_best:.2f} / "
          f"反序 {result.reverse_best:.2f}）")


def case_forward_wins() -> None:
    """正常情况：正序分够高，就直接用，不再对调去搜第二轮。"""
    svc = FakeService(
        {
            "晴天 周杰伦": [make_hit("晴天", "周杰伦", 269.0)],
            "周杰伦 晴天": [make_hit("晴天", "周杰伦", 269.0)],
        }
    )
    result = search_both_orders(
        svc, title="晴天", artist="周杰伦", local_duration=269.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert result.hits, "应该有候选"
    assert result.swapped is False, "同分时应保持正序"
    assert result.second_round is False, "正序够可靠，不该再搜第二轮"
    assert svc.keywords == ["晴天 周杰伦"], svc.keywords
    print(f"  正序够可靠，只搜一轮: {result.hits[0].title}-{result.hits[0].artist}")


def case_weak_forward_then_reverse() -> None:
    """正序有时长对得上的结果就不再补搜；哪怕分数一般也够用。"""
    svc = FakeService(
        {
            "白告 宇欣王": [make_hit("白告", "宇欣王", 249.0)],
            "宇欣王 白告": [make_hit("告白", "王欣宇", 249.0)],
        }
    )
    result = search_both_orders(
        svc, title="白告", artist="宇欣王", local_duration=249.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert result.second_round is False, "正序已有可用结果，不该再搜第二轮"
    assert svc.keywords == ["白告 宇欣王"], svc.keywords
    print(f"  正序有时长对得上的结果就收手（分数 {result.forward_best:.2f}）")


def case_reuse_forward_raw() -> None:
    """批量匹配会自己先搜第一轮，把这批结果传进来时不应再重复搜一次。"""
    svc = FakeService({"告白 王欣宇": [make_hit("告白", "王欣宇", 55.0)]})
    first = list(svc.table["告白 王欣宇"])
    result = search_both_orders(
        svc, title="告白", artist="王欣宇", local_duration=249.0,
        tolerance=90.0, limit=5, threshold=0.30, forward_raw=first,
    )
    assert svc.keywords == ["王欣宇 告白"], svc.keywords
    assert result.second_round is True
    print("  传入第一轮结果时不会重复搜")


def case_only_reverse() -> None:
    """正序一条都没有、只有反序有（且反序结果看着确实是对调过的），也要用上。"""
    # 本地标签是反的：歌名里装的是歌手名
    svc = FakeService({"周杰伦 夜曲": [], "夜曲 周杰伦": [make_hit("夜曲", "周杰伦", 227.0)]})
    result = search_both_orders(
        svc, title="周杰伦", artist="夜曲", local_duration=227.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert result.hits and result.swapped, (result.hits, result.swapped)
    assert result.hits[0].title == "夜曲" and result.hits[0].artist == "周杰伦"
    print("  只有反序有结果时也能用上")


def case_no_artist() -> None:
    """没有歌手时只搜一次，不该白跑两遍。"""
    svc = FakeService({"晴天": [make_hit("晴天", "", 269.0)]})
    result = search_both_orders(
        svc, title="晴天", artist="", local_duration=269.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert result.hits and svc.keywords == ["晴天"], svc.keywords
    print("  没有歌手时只搜一次")


def case_same_name() -> None:
    """歌名和歌手一模一样时也只搜一次。"""
    svc = FakeService({"某某": [make_hit("某某", "某某", 200.0)]})
    result = search_both_orders(
        svc, title="某某", artist="某某", local_duration=200.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert svc.keywords == ["某某"], svc.keywords
    print("  歌名歌手相同时只搜一次")


def case_duration_reject_all() -> None:
    """两边搜到的都被时长挡掉：hits 为空，dropped 有值，供界面闪黄提醒。"""
    svc = FakeService(
        {
            "告白 王欣宇": [make_hit("告白", "王欣宇", 55.0)],
            "王欣宇 告白": [make_hit("告白", "王欣宇", 61.0)],
        }
    )
    result = search_both_orders(
        svc, title="告白", artist="王欣宇", local_duration=249.0,
        tolerance=90.0, limit=5, threshold=0.30,
    )
    assert not result.hits, result.hits
    assert result.raw_hits >= 2, result.raw_hits
    assert result.dropped >= 2, result.dropped
    print(f"  全被时长挡掉: 搜到 {result.raw_hits} 条，挡掉 {result.dropped} 条")


def case_empty_title() -> None:
    svc = FakeService({})
    result = search_both_orders(svc, title="", artist="周杰伦", local_duration=100.0)
    assert not result.hits and not svc.keywords, (result.hits, svc.keywords)
    print("  没有歌名时什么都不搜")


def main() -> int:
    print("== 正反顺序匹配测试 ==")
    case_rank()
    case_reverse_wins()
    case_forward_wins()
    case_weak_forward_then_reverse()
    case_reuse_forward_raw()
    case_only_reverse()
    case_no_artist()
    case_same_name()
    case_duration_reject_all()
    case_empty_title()
    print("== 通过 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
