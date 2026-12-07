"""把 dist 里的产物传到 GitHub Releases。

用法（PowerShell）：
    $env:GITHUB_TOKEN = "ghp_xxx"     # 只需要一次 repo 权限
    python scripts\\publish_release.py

token 只从环境变量读，不写入任何文件。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
OWNER = "syhy1473"
REPO = "-MusicTagger"
TAG = "v1.0"
NAME = "歌曲补全 v1.0"
NOTES = DIST / "RELEASE_NOTES_v1.0.md"
ASSETS = [
    DIST / "歌曲补全-安装版-v1.0.exe",
    DIST / "歌曲补全-无音源版-v1.0.zip",
]


def api(url: str, token: str, method: str = "GET", data=None, ctype="application/json"):
    body = None if data is None else (data if isinstance(data, bytes) else json.dumps(data).encode())
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "SongTagger-release")
    if body is not None:
        req.add_header("Content-Type", ctype)
    return urllib.request.urlopen(req, timeout=120)


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("缺少 GITHUB_TOKEN 环境变量。")
        return 2

    files = [p for p in ASSETS if p.is_file()]
    if not files:
        print("dist 里没找到要发布的文件：")
        for p in ASSETS:
            print("  ", p.name)
        return 2

    notes = NOTES.read_text(encoding="utf-8") if NOTES.is_file() else f"{NAME}"

    # 1. 建 release
    payload = {"tag_name": TAG, "name": NAME, "body": notes, "draft": False, "prerelease": False}
    try:
        resp = api(f"https://api.github.com/repos/{OWNER}/{REPO}/releases", token, "POST", payload)
        release = json.load(resp)
        print(f"release 已建立：{release['html_url']}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        if exc.code == 422 and "already_exists" in detail:
            resp = api(f"https://api.github.com/repos/{OWNER}/{REPO}/releases/tags/{TAG}", token)
            release = json.load(resp)
            print(f"release 已存在，复用：{release['html_url']}")
        else:
            print(f"建 release 失败 {exc.code}：{detail[:400]}")
            return 1

    upload_url = release["upload_url"].split("{")[0]

    # 2. 传附件
    for path in files:
        size_mb = path.stat().st_size / 1024 / 1024
        print(f"上传 {path.name}（{size_mb:.1f} MB）…", end=" ", flush=True)
        url = f"{upload_url}?name={urllib.parse.quote(path.name)}"
        req = urllib.request.Request(url, data=path.read_bytes(), method="POST")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Content-Type", "application/octet-stream")
        req.add_header("User-Agent", "SongTagger-release")
        try:
            info = json.load(urllib.request.urlopen(req, timeout=900))
            print(f"OK（{info['size'] / 1024 / 1024:.1f} MB）")
        except urllib.error.HTTPError as exc:
            print(f"失败 {exc.code}：{exc.read().decode('utf-8', 'ignore')[:300]}")
            return 1

    print(f"\n完成：{release['html_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
