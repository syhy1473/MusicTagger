# -*- coding: utf-8 -*-
"""Node 桥接客户端：与 node_bridge.js 子进程通信。"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import threading
import time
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
    """长驻的 Node 子进程，负责加载 MusicFree 插件。

    多个线程可以同时调用 ``call()``：写请求由写锁排队，等回包则各等各的，
    回包由读取线程按 id 分发，谁也不挡谁。桥接进程那边同样是并发处理，
    所以「7 个音源一起搜」是并行的，不再是一条链慢慢往下串。
    """

    def __init__(self, script_path: Optional[Path] = None) -> None:
        self.script_path = Path(script_path or locate_bridge_script())
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None
        self._pending: Dict[int, dict] = {}
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._next_id = 0
        self._dead = False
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
        with self._cond:
            self._pending.clear()
            self._dead = False
        self._reader = threading.Thread(
            target=self._pump, args=(self._proc,), daemon=True
        )
        self._reader.start()
        return self._proc

    def _pump(self, proc: subprocess.Popen) -> None:
        """后台线程：持续读 stdout，按 id 把回包交给等待的调用方。"""
        assert proc.stdout is not None
        try:
            for raw in iter(proc.stdout.readline, b""):
                text = raw.decode("utf-8", errors="replace").strip()
                if not text or not text.startswith("{"):
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    continue
                with self._cond:
                    self._pending[payload.get("id")] = payload
                    self._cond.notify_all()
        except (ValueError, OSError):
            pass
        finally:
            with self._cond:
                self._dead = True
                self._cond.notify_all()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        with self._cond:
            self._dead = True
            self._cond.notify_all()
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
        """调用一个命令。多线程可同时进入，互不阻塞。"""
        with self._write_lock:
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
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                payload = self._pending.pop(req_id, None)
                if payload is not None:
                    return payload
                if self._dead:
                    raise PluginError("桥接进程意外结束")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(min(remaining, 0.5))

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
