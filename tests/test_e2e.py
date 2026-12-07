"""端到端测试：扫描 → 在线匹配 → 封面 → 写入 → 回读。"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本
sys.path.insert(0, str(ROOT))

from app.core.batch import apply_pending, scan_folder, load_tracks  # noqa: E402
from app.core.online import LyricService  # noqa: E402
from app.core.tagger import extract_cover_bytes, read_snapshot  # noqa: E402

SRC = SAMPLES_DIR
WORK = ROOT / ".tmp" / "e2e"
PLUGINS = ROOT / ".tmp" / "plugins" / "ext"


def main() -> int:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)

    # 造 3 个真实曲目：时长要和真实歌曲接近，否则会被时长过滤挡掉
    import subprocess

    ffmpeg = r"C:\Apps\ffmpeg\bin\ffmpeg.exe"
    songs = [
        ("01-晴天.mp3", "晴天", "周杰伦", 269),
        ("02-稻香.flac", "稻香", "周杰伦", 223),
        ("03-夜曲.m4a", "夜曲", "周杰伦", 227),
    ]
    for name, title, artist, seconds in songs:
        out = WORK / name
        subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i",
             "anullsrc=r=44100:cl=stereo", "-t", str(seconds),
             "-metadata", f"title={title}", "-metadata", f"artist={artist}",
             "-metadata", "album=测试专辑", str(out)],
            capture_output=True, check=True,
        )

    files = scan_folder(WORK)
    print(f"[1] 扫描到 {len(files)} 个文件")
    tracks = load_tracks(files)
    for t in tracks:
        print(f"    {t.path.name:16s} {t.title} - {t.artist}")

    # 在线匹配
    service = LyricService()
    plugins = service.load_plugins([PLUGINS])
    print(f"[2] 音源插件 {len(plugins)} 个，可用 {len([p for p in plugins if p.ok])}")

    ok = fail = 0
    for track in tracks:
        hit, lyric, hits = service.fetch_for_track(
            track.title_for_search, track.artist, duration=track.duration
        )
        if hit is not None and lyric:
            track.lyrics = lyric
            track.lyrics_source = f"在线·{hit.platform}"
            ok += 1
            delta = abs(track.duration - hit.duration)
            print(
                f"    ✓ {track.title:6s} ← {hit.platform}/{hit.title} "
                f"({len(lyric)} 字, 时长差 {delta:.0f}s)"
            )
            # 顺带下载封面
            if hit.artwork:
                try:
                    import urllib.request

                    req = urllib.request.Request(
                        hit.artwork, headers={"User-Agent": "Mozilla/5.0"}
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        data = resp.read()
                    from app.core.tagger import guess_cover_mime

                    track.cover_bytes = data
                    track.cover_mime = guess_cover_mime(data)
                    track.cover_source = "在线封面"
                except Exception as exc:
                    print(f"      封面下载失败: {exc}")
        else:
            fail += 1
            print(f"    ✗ {track.title:6s} 未匹配")
    print(f"[3] 在线匹配 成功 {ok} 失败 {fail}")
    service.close()

    # 写入
    result = apply_pending(tracks)
    print(f"[4] 写入 成功 {result.success} 失败 {result.failed}")
    for msg in result.messages:
        print("    !", msg)

    # 回读
    all_ok = True
    for track in tracks:
        snap = read_snapshot(track.path)
        cover = extract_cover_bytes(track.path)
        entries = 0
        text = ""
        if track.path.suffix.lower() == ".mp3":
            from mutagen.id3 import ID3

            tags = ID3(str(track.path))
            frames = tags.getall("USLT")
            if frames:
                text = str(frames[0].text)
                entries = text.count("[")
        elif track.path.suffix.lower() == ".flac":
            from mutagen.flac import FLAC

            audio = FLAC(str(track.path))
            vals = audio.get("lyrics")
            if vals:
                text = str(vals[0])
                entries = text.count("[")
        else:
            from mutagen.mp4 import MP4

            audio = MP4(str(track.path))
            vals = (audio.tags or {}).get("\xa9lyr")
            if vals:
                text = str(vals[0])
                entries = text.count("[")

        good = snap.has_lyrics and snap.has_cover and cover is not None and entries > 5
        print(
            f"[5] {track.path.name:16s} 歌词={snap.has_lyrics} 封面={snap.has_cover} "
            f"封面字节={len(cover[0]) if cover else 0} 时间轴行={entries} => "
            f"{'OK' if good else 'FAIL'}"
        )
        all_ok = all_ok and good
        if text:
            print("      歌词首行:", text.splitlines()[0][:60])

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
