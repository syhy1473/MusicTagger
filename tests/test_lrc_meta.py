from pathlib import Path

import shutil, os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from app.core.models import Track
from app.core.batch import attach_local_lyrics, resolve_meta, apply_pending
from app.core.tagger import read_snapshot
from app.core.lyrics import parse_lrc_meta

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "tests" / "samples"   # 随仓库一起分发的测试样本

_counter = [0]

# 用仓库里自带的样本，别依赖用户桌面的文件
SAMPLE = SAMPLES_DIR / "02-test.flac"


def make(stem, lrc=None):
    """建一份样本：文件名是 `stem`，可选同名 .lrc。"""
    _counter[0] += 1
    work = ROOT / ".tmp" / "lrc_test" / f"case{_counter[0]}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    src = work / (stem + ".flac")
    shutil.copy2(SAMPLE, src)
    if lrc is not None:
        (work / (stem + ".lrc")).write_text(lrc, encoding="utf-8")
    t = Track(path=src)
    t.classify()
    t.fill_from_filename()
    attach_local_lyrics(t)
    return t, src


def case_parse_meta():
    print("== 1. parse_lrc_meta ==")
    m = parse_lrc_meta("[ti:告白]\n[ar:王欣宇]\n[al:告白]\n[00:01.00]x\n")
    assert m == {"title": "告白", "artist": "王欣宇", "album": "告白"}, m
    assert parse_lrc_meta("[00:01.00]没有元信息") == {"title": "", "artist": "", "album": ""}
    assert parse_lrc_meta("")["title"] == ""
    print("   OK")


def case_reversed_fixed_by_lrc():
    print("== 2. 反向命名 + LRC 头部纠正 ==")
    t, _ = make("王欣宇 - 告白", lrc="[ti:告白]\n[ar:王欣宇]\n[00:01.00]第一句\n[00:03.00]第二句\n")
    # 挂歌词时就已经核对过顺序，不用等到写入
    assert (t.title, t.artist) == ("告白", "王欣宇"), (t.title, t.artist)
    assert t.order_fixed and not t.swapped_order
    assert resolve_meta(t) == ("告白", "王欣宇"), resolve_meta(t)

    r = apply_pending([t])
    assert r.success == 1, r
    snap = read_snapshot(t.path)
    assert (snap.title, snap.artist) == ("告白", "王欣宇"), (snap.title, snap.artist)
    assert t.path.stem == "告白", t.path.stem
    print("   OK 写入:", snap.title, "/", snap.artist, "文件名:", t.path.name)


def case_already_correct():
    print("== 3. 顺序本来就对，不能乱翻 ==")
    t, _ = make("晴天 - 周杰伦", lrc="[ti:晴天]\n[ar:周杰伦]\n[00:01.00]x\n")
    assert (t.title, t.artist) == ("晴天", "周杰伦"), (t.title, t.artist)
    assert resolve_meta(t) == ("晴天", "周杰伦"), resolve_meta(t)
    assert not t.order_fixed
    print("   OK")


def case_no_lrc():
    print("== 4. 没有 LRC，靠文件名 ==")
    t, _ = make("稻香 - 周杰伦")
    assert resolve_meta(t) == ("稻香", "周杰伦"), resolve_meta(t)
    print("   OK")


def case_partial_meta():
    print("== 5. LRC 只有一半元信息，不乱动 ==")
    t, _ = make("夜曲 - 周杰伦", lrc="[ti:夜曲]\n[00:01.00]x\n")
    assert resolve_meta(t) == ("夜曲", "周杰伦"), resolve_meta(t)
    assert not t.order_fixed
    print("   OK")


def case_stable():
    print("== 6. 反复取 meta 不会翻来翻去 ==")
    t, _ = make("王欣宇 - 告白", lrc="[ti:告白]\n[ar:王欣宇]\n[00:01.00]x\n")
    first = resolve_meta(t)
    for _ in range(5):
        assert resolve_meta(t) == first, resolve_meta(t)
    assert first == ("告白", "王欣宇"), first
    print("   OK 稳定为:", first)


def case_punctuation():
    print("== 7. 标点差异也能识别 ==")
    t, _ = make("王欣宇 - 告白", lrc="[ti:告白]\n[ar:王欣宇·]\n[00:01.00]x\n")
    assert resolve_meta(t) == ("告白", "王欣宇"), resolve_meta(t)
    print("   OK")


def case_lrc_authoritative():
    print("== 8. LRC 明确写了反过来的顺序，以 LRC 为准 ==")
    t, _ = make("告白 - 王欣宇", lrc="[ti:王欣宇]\n[ar:告白]\n[00:01.00]x\n")
    got = resolve_meta(t)
    assert got == ("王欣宇", "告白"), got
    print("   OK 采信 LRC:", got)


def main():
    case_parse_meta()
    case_reversed_fixed_by_lrc()
    case_already_correct()
    case_no_lrc()
    case_partial_meta()
    case_stable()
    case_punctuation()
    case_lrc_authoritative()
    print("== 全部通过 ==")


if __name__ == "__main__":
    main()
