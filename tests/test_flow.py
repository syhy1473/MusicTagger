"""流程测试：分类 → 批量搜候选 → 选一条写入（不启动界面）。

样本是 3 秒的合成音频，真实歌曲都是几分钟，直接跑时长过滤会全部落空，
所以这里既验证「时长能挡住不合理的候选」，也验证「容差放宽后能正常匹配」。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from app.core.batch import load_tracks  # noqa: E402
from app.core.config import default_plugin_dir  # noqa: E402
from app.core.models import MATCH_AUTO, MATCH_DONE, MATCH_NEED, MATCH_PENDING  # noqa: E402
from app.core.online import LyricService, duration_reject  # noqa: E402
from app.core.tagger import read_snapshot  # noqa: E402
from app.core.workers import ApplyHitWorker, BatchMatchWorker  # noqa: E402

SAMPLES = SAMPLES_DIR
WORK = ROOT / ".tmp" / "flowbox"


def prepare() -> list[Path]:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    paths = []
    for src in sorted(SAMPLES.glob("*")):
        if src.suffix.lower() in {".mp3", ".flac", ".m4a"}:
            dst = WORK / src.name
            shutil.copy2(src, dst)
            paths.append(dst)
    return paths


# 合成样本的标签是"测试歌曲一"，在线搜不到真结果，
# 因此这里把它们改名成真实歌曲来验证匹配链路。
REAL_SONGS = [("晴天", "周杰伦"), ("稻香", "周杰伦"), ("夜曲", "周杰伦")]


def main() -> int:
    app = QCoreApplication(sys.argv)

    paths = prepare()
    print(f"样本 {len(paths)} 个：{[p.name for p in paths]}")

    tracks = load_tracks(paths)
    # 用真实歌曲名替换合成标签，好走通在线匹配
    for track, (title, artist) in zip(tracks, REAL_SONGS):
        track.title, track.artist = title, artist
        track.match_state = MATCH_PENDING
    for track in tracks:
        track.classify()
        if track.needs_manual:
            track.fill_from_filename()
            if track.has_metadata:
                track.match_state = MATCH_NEED
    print("\n-- 分类结果 --")
    for track in tracks:
        print(
            f"  {track.path.name}: 曲名={track.title!r} 歌手={track.artist!r} "
            f"状态={track.match_state} 来自文件名={track.meta_from_file}"
        )

    # 测试一首缺元数据的：故意清空
    manual = tracks[0]
    manual.title, manual.artist = "", ""
    manual.classify()
    print(f"\n模拟缺信息：{manual.path.name} -> {manual.match_state} (期望 {MATCH_NEED})")
    manual.title, manual.artist = REAL_SONGS[0]
    manual.classify()
    print(f"手动填回：-> {manual.match_state} (期望 {MATCH_PENDING})")

    service = LyricService()
    plugins = service.load_plugins([default_plugin_dir()])
    usable = [p for p in plugins if p.ok]
    print(f"\n插件 {len(usable)}/{len(plugins)} 可用")

    targets = [t for t in tracks if t.has_metadata]

    # --- 1) 默认容差（90 秒）：3 秒样本对上几分钟的歌，必须被挡掉 ---
    strict = BatchMatchWorker(service, targets, None, limit=5, tolerance=90.0)
    strict_hits = {}
    strict.track_done.connect(
        lambda index, track, hits, note: strict_hits.__setitem__(str(track.path), hits)
    )
    strict.start()
    strict.wait()
    app.processEvents()
    blocked = 0
    unknown_only = 0
    for t in targets:
        hits = strict_hits.get(str(t.path)) or []
        timed = [h for h in hits if h.duration > 0]
        if not hits:
            blocked += 1
        elif not timed:
            # 只剩音源没给时长的条目（无法核对，打分时已折价）
            unknown_only += 1
        for h in timed:
            assert not duration_reject(t.duration, h.duration, 90.0), (
                f"{t.title} 匹配到时长差过大的 {h.title}（{h.duration:.0f}s）"
            )
    print(
        f"\n[时长过滤] 默认 90 秒容差：{blocked}/{len(targets)} 首全被挡掉，"
        f"{unknown_only} 首只剩时长未知项，0 首匹配到不合理时长的歌"
    )
    assert blocked + unknown_only == len(targets), "时长过滤没生效，3 秒样本不该匹配几分钟的歌"
    assert blocked >= 1, "至少应有一首被完全挡掉"

    # --- 2) 放宽容差：让合成样本也能走通匹配链路 ---
    tolerance = 600.0
    worker = BatchMatchWorker(service, targets, None, limit=5, tolerance=tolerance)
    results = {}

    def on_track(index, track, hits, note):
        results[str(track.path)] = hits
        top = hits[0].display if hits else "（无）"
        print(f"  [{index + 1}/{len(targets)}] {track.title} -> {len(hits)} 条，置顶：{top}")

    worker.track_done.connect(on_track)
    worker.start()
    worker.wait()
    app.processEvents()

    # 候选里的时长必须都在容差内
    for track in targets:
        for hit in results.get(str(track.path), []):
            assert not duration_reject(track.duration, hit.duration, tolerance), (
                f"{track.title} 的候选 {hit.title} 时长差超容差"
            )
    print(f"（容差放宽到 {tolerance:.0f} 秒后再匹配）")

    matched = [t for t in targets if t.candidates]
    print(f"\n有候选 {len(matched)}/{len(targets)}")
    if not matched:
        print("!! 没有候选，无法继续")
        return 1

    for track in targets:
        if track.candidates:
            track.match_state = MATCH_AUTO

    # 选第一条写入
    picked = targets[1] if len(targets) > 1 else targets[0]
    hit = picked.candidates[0]
    print(f"\n-- 选第 1 条写入：{picked.path.name} <- [{hit.platform}] {hit.display} --")

    before = read_snapshot(picked.path)
    print(f"  写前：歌词={before.has_lyrics} 封面={before.has_cover}")

    applied = {}
    waiter = ApplyHitWorker(service, picked, hit, "auto", True)
    waiter.finished_ok.connect(
        lambda source, cover, note: applied.update(source=source, cover=cover)
    )
    waiter.failed.connect(lambda msg: applied.update(error=msg))
    waiter.progress.connect(lambda msg: print(f"  … {msg}"))
    waiter.start()
    waiter.wait()
    app.processEvents()

    if "error" in applied:
        print(f"!! 写入失败：{applied['error']}")
        return 1

    after = read_snapshot(picked.path)
    print(
        f"  写后：歌词={after.has_lyrics} 封面={after.has_cover} "
        f"状态={picked.status} 来源={applied.get('source')}"
    )
    picked.match_state = MATCH_DONE
    print(f"  匹配状态 -> {picked.match_state}")

    ok = after.has_lyrics and after.has_cover and picked.match_state == MATCH_DONE
    print("\n== 流程测试", "通过 ==" if ok else "失败 ==")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
