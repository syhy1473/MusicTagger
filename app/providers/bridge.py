"""Node 桥接客户端：与 node_bridge.js 子进程通信。"""
from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


class PluginError(RuntimeError):
    """插件调用出错。"""


def find_node() -> Optional[str]:
    """定位 node 可执行文件。"""
    exe = "node.exe" if os.name == "nt" else "node"
    found = shutil.which("node") or shutil.which(exe)
    if found:
        return found
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / exe,
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / exe,
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / exe,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def locate_bridge_script() -> Path:
    """定位 node_bridge.js，兼容源码运行与 PyInstaller 打包。"""
    candidates: List[Path] = []
    try:
        candidates.append(Path(__file__).with_name("node_bridge.js"))
    except (NameError, OSError):
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "app" / "providers" / "node_bridge.js")
    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / "app" / "providers" / "node_bridge.js")
    candidates.append(exe_dir / "_internal" / "app" / "providers" / "node_bridge.js")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


class NodeBridge:
    """长驻的 Node 子进程，负责加载 MusicFree 插件。"""

    def __init__(self, script_path: Optional[Path] = None) -> None:
        self.script_path = Path(script_path or locate_bridge_script())
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None
        self._lines: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._lock = threading.Lock()
        self._next_id = 0
        self.last_error = ""
        atexit.register(self.close)

    # ---------------------------------------------------------------- 进程
    @property
    def available(self) -> bool:
        return find_node() is not None

    def _ensure_started(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        node = find_node()
        if node is None:
            raise PluginError("未找到 Node.js，无法使用在线音源插件")
        if not self.script_path.is_file():
            raise PluginError(f"缺少桥接脚本：{self.script_path}")

        creation = {}
        if os.name == "nt":
            creation["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            [node, str(self.script_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(self.script_path.parent),
            **creation,
        )
        self._lines = queue.Queue()
        self._reader = threading.Thread(
            target=self._pump, args=(self._proc, self._lines), daemon=True
        )
        self._reader.start()
        return self._proc

    @staticmethod
    def _pump(proc: subprocess.Popen, sink: "queue.Queue[Optional[dict]]") -> None:
        """后台线程：持续读 stdout，解析成 dict 投入队列。"""
        assert proc.stdout is not None
        try:
            for raw in iter(proc.stdout.readline, b""):
                text = raw.decode("utf-8", errors="replace").strip()
                if not text or not text.startswith("{"):
                    continue
                try:
                    sink.put(json.loads(text))
                except json.JSONDecodeError:
                    continue
        except (ValueError, OSError):
            pass
        finally:
            sink.put(None)  # 结束标记

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    def restart(self) -> None:
        self.close()

    # ---------------------------------------------------------------- 调用
    def call(self, cmd: str, timeout: float = 45.0, **payload: Any) -> Any:
        """同步调用一个命令。"""
        with self._lock:
            proc = self._ensure_started()
            self._next_id += 1
            req_id = self._next_id
            request = {"id": req_id, "cmd": cmd, **payload}
            line = json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n"
            try:
                proc.stdin.write(line)  # type: ignore[union-attr]
                proc.stdin.flush()  # type: ignore[union-attr]
            except (BrokenPipeError, OSError) as exc:
                self.close()
                raise PluginError(f"桥接进程已退出：{exc}") from exc

            reply = self._wait_reply(req_id, timeout)
            if reply is None:
                raise PluginError("桥接进程无响应（超时）")
            if not reply.get("ok"):
                raise PluginError(reply.get("error") or "插件调用失败")
            return reply.get("data")

    def _wait_reply(self, req_id: int, timeout: float) -> Optional[dict]:
        import time

        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                payload = self._lines.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                continue
            if payload is None:
                self.close()
                raise PluginError("桥接进程意外结束")
            if payload.get("id") == req_id:
                return payload
            # 不匹配的响应（上一轮超时残留）直接丢弃

    # ---------------------------------------------------------------- 封装
    def scan(self, directory) -> List[Dict[str, Any]]:
        data = self.call("scan", dir=str(directory))
        return list(data.get("plugins") or [])

    def search(self, plugin: str, keyword: str, page: int = 1) -> Dict[str, Any]:
        return self.call("search", plugin=plugin, keyword=keyword, page=page)

    def lyric(self, plugin: str, item: dict) -> Dict[str, str]:
        return self.call("lyric", plugin=plugin, item=item)

    def detail(self, plugin: str, item: dict) -> Dict[str, Any]:
        return self.call("detail", plugin=plugin, item=item)


_shared: Optional[NodeBridge] = None


def shared_bridge() -> NodeBridge:
    """全局共享的桥接实例。"""
    global _shared
    if _shared is None:
        _shared = NodeBridge()
    return _shared
