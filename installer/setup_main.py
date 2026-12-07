"""歌曲补全 —— 安装程序（tkinter，免管理员）。

不依赖 Inno Setup / NSIS：安装包自己是一个 PyInstaller 打出来的 exe，
真正的程序文件以 ZIP 形式追加在 exe 尾部（见 scripts/build_setup.py），
运行时按尾部记录偏移读出，边解压边显示进度。

装到 %LOCALAPPDATA%\\Programs\\歌曲补全，全程不碰 UAC。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, List, Optional, Tuple

APP_TITLE = "歌曲补全"
APP_VERSION = "1.0.0"
EXE_NAME = "歌曲补全.exe"
MAGIC = b"FMPAYLD1"
TRAILER = 16  # 8 字节偏移 + 8 字节 magic
TOP_DIR = "歌曲补全-无音源版"  # payload.zip 里的顶层目录名

BG = "#10141c"
CARD = "#151c28"
FG = "#dbe3f0"
DIM = "#7c8ba3"
ACCENT = "#29b6f6"
LINE = "#1e2736"


# --------------------------------------------------------------- 载荷读取
class _TailFile:
    """把文件尾部的 ZIP 段包装成一个独立的可 seek 文件对象。"""

    def __init__(self, handle, base: int, size: int) -> None:
        self._f = handle
        self._base = base
        self._size = size
        self._pos = 0

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self._pos = offset
        elif whence == 1:
            self._pos += offset
        else:
            self._pos = self._size + offset
        self._pos = max(0, min(self._pos, self._size))
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, count: int = -1) -> bytes:
        remain = self._size - self._pos
        if count is None or count < 0 or count > remain:
            count = remain
        self._f.seek(self._base + self._pos)
        data = self._f.read(count)
        self._pos += len(data)
        return data

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def close(self) -> None:
        pass


def open_payload() -> zipfile.ZipFile:
    exe = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
    handle = open(exe, "rb")
    handle.seek(0, os.SEEK_END)
    total = handle.tell()
    if total < TRAILER:
        raise RuntimeError("安装包不完整（缺少载荷）")
    handle.seek(total - TRAILER)
    tail = handle.read(TRAILER)
    base = int.from_bytes(tail[:8], "little")
    magic = tail[8:]
    if magic != MAGIC:
        raise RuntimeError("安装包不完整（找不到载荷标记），可能被截断")
    size = total - TRAILER - base
    if size <= 0:
        raise RuntimeError("安装包不完整（载荷长度为 0）")
    return zipfile.ZipFile(_TailFile(handle, base, size))


# --------------------------------------------------------------- 系统动作
def default_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / APP_TITLE


def _known_folder(csidl: int) -> Optional[Path]:
    """用 SHGetFolderPathW 拿系统目录（桌面可能被重定向成「桌面」这类中文名）。"""
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        result = ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
        if result == 0 and buf.value:
            return Path(buf.value)
    except Exception:  # noqa: BLE001
        pass
    return None


CSIDL_DESKTOPDIRECTORY = 0x0010
CSIDL_PROGRAMS = 0x0002


def desktop_dir() -> Path:
    found = _known_folder(CSIDL_DESKTOPDIRECTORY)
    if found and found.is_dir():
        return found
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    for name in ("Desktop", "桌面"):
        candidate = home / name
        if candidate.is_dir():
            return candidate
    return home / "Desktop"


def start_menu_dir() -> Path:
    found = _known_folder(CSIDL_PROGRAMS)
    if found and found.is_dir():
        return found / APP_TITLE
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_TITLE


def make_shortcut(link: Path, target: Path, workdir: Optional[Path] = None,
                  icon: Optional[Path] = None) -> None:
    """用 PowerShell 的 WScript.Shell 建 .lnk，不需要管理员。

    注意：必须走 -EncodedCommand。直接 -Command 传中文路径会被 powershell.exe
    按 ANSI 代码页（936）解析，中文变成乱码，快捷方式就建到别的地方或直接失败。
    """
    link.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{link}');"
        "$s.TargetPath='{target}';"
        "$s.WorkingDirectory='{work}';"
        "$s.IconLocation='{icon}';"
        "$s.Description='给本地音乐批量补上歌词与封面';"
        "$s.Save()"
    ).format(
        link=str(link).replace("'", "''"),
        target=str(target).replace("'", "''"),
        work=str(workdir or target.parent).replace("'", "''"),
        icon=str(icon or target).replace("'", "''"),
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


UNINSTALL_PS1 = r"""# 歌曲补全 卸载脚本（由安装程序生成）
# 自己删不掉自己，所以第一次先把活交给临时目录里的副本，由它来删
param([string]$Pass = 'first', [string]$Dir = '')
$ErrorActionPreference = 'SilentlyContinue'
$myPath = $MyInvocation.MyCommand.Path
$here = Split-Path -Parent $myPath
$appname = '{appname}'

function Remove-App {
    param([string]$dir)
    $manifest = Join-Path $dir 'install_manifest.json'
    $targets = @()
    if (Test-Path $manifest) {
        $targets = Get-Content $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    }

    # 先删快捷方式
    $lnk = @(
        (Join-Path ([Environment]::GetFolderPath('Desktop')) ($appname + '.lnk')),
        (Join-Path ([Environment]::GetFolderPath('Programs')) ($appname + '\' + $appname + '.lnk')),
        (Join-Path ([Environment]::GetFolderPath('Programs')) ('卸载 ' + $appname + '.lnk'))
    )
    foreach ($x in $lnk) { if (Test-Path $x) { Remove-Item $x -Force } }
    $sm = Join-Path ([Environment]::GetFolderPath('Programs')) $appname
    if (Test-Path $sm) { Remove-Item $sm -Recurse -Force }

    # 删文件：等两秒，让主程序退出
    Start-Sleep -Seconds 2
    foreach ($t in $targets) {
        $p = Join-Path $dir $t
        if (Test-Path $p) { Remove-Item $p -Force }
    }

    # 清掉自己留下的两个文件，再清空目录
    foreach ($own in @('install_manifest.json', 'uninstall.ps1')) {
        $p = Join-Path $dir $own
        if (Test-Path $p) { Remove-Item $p -Force }
    }
    Get-ChildItem $dir -Directory | ForEach-Object { Remove-Item $_.FullName -Recurse -Force }
    if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }

    # 删注册表卸载项
    Remove-Item -Path ('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\' + $appname) -Recurse -Force
}

if ($Pass -eq 'second') {
    if (-not $Dir) { $Dir = $here }
    Remove-App -dir $Dir
    Remove-Item $myPath -Force
    exit
}

# 第一次：把自己复制到临时目录，把安装目录一起传过去，让副本去做
$tmp = Join-Path $env:TEMP ('fm_uninstall_' + [guid]::NewGuid().ToString('N') + '.ps1')
Copy-Item $myPath $tmp -Force
Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $tmp + '"'),'-Pass','second','-Dir',('"' + $here + '"') -WindowStyle Hidden
exit
"""

REG_UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{name}"


def write_uninstall(install_dir: Path, files: List[str]) -> None:
    """生成卸载脚本 + 文件清单 + HKCU 卸载项（这样「应用和功能」里能看到）。"""
    (install_dir / "install_manifest.json").write_text(
        json.dumps(files, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    script = UNINSTALL_PS1.replace("{appname}", APP_TITLE)
    (install_dir / "uninstall.ps1").write_text(script, encoding="utf-8-sig")

    try:
        import winreg

        key_path = REG_UNINSTALL.format(name=APP_TITLE)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_TITLE)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, APP_TITLE)
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(install_dir / EXE_NAME))
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, 240 * 1024)
            winreg.SetValueEx(
                key,
                "UninstallString",
                0,
                winreg.REG_SZ,
                f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{install_dir / "uninstall.ps1"}"',
            )
            winreg.SetValueEx(
                key,
                "QuietUninstallString",
                0,
                winreg.REG_SZ,
                f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{install_dir / "uninstall.ps1"}"',
            )
    except Exception:
        pass


# --------------------------------------------------------------- 安装流程
class Installer(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE} {APP_VERSION} 安装程序")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.geometry("620x440")
        self._center(620, 440)

        self.target_var = tk.StringVar(value=str(default_dir()))
        self.desktop_var = tk.BooleanVar(value=True)
        self.startmenu_var = tk.BooleanVar(value=True)
        self.run_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="准备就绪")
        self.progress_var = tk.DoubleVar(value=0.0)
        self._installing = False
        self._done = False

        self._build()
        self._show_step(0)

    # -- 布局
    def _center(self, w: int, h: int) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")

    def _build(self) -> None:
        self.header = tk.Frame(self, bg=BG, height=92)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)

        inner = tk.Frame(self.header, bg=BG)
        inner.pack(fill="both", expand=True, padx=26, pady=18)
        tk.Label(inner, text="🐋  歌曲补全", bg=BG, fg=ACCENT,
                 font=("Microsoft YaHei UI", 18, "bold")).pack(anchor="w")
        tk.Label(inner, text="给本地音乐批量补上歌词与封面 · 安装程序",
                 bg=BG, fg=DIM, font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(2, 0))

        tk.Frame(self, bg=LINE, height=1).pack(fill="x")

        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=26, pady=16)

        # --- 步骤 1：选目录与选项
        self.page_setup = tk.Frame(self.body, bg=BG)

        tk.Label(self.page_setup, text="安装到", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w")
        row = tk.Frame(self.page_setup, bg=BG)
        row.pack(fill="x", pady=(6, 14))
        self.entry = tk.Entry(row, textvariable=self.target_var, bg="#0c121a", fg=FG,
                              insertbackground=FG, relief="flat",
                              highlightthickness=1, highlightbackground="#1d2736",
                              highlightcolor="#2b6fa8", font=("Microsoft YaHei UI", 10))
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(row, text="浏览…", command=self._pick_dir, bg="#1b2433", fg=FG,
                  activebackground="#243146", activeforeground=FG, relief="flat",
                  font=("Microsoft YaHei UI", 9), padx=12, cursor="hand2"
                  ).pack(side="left", padx=(8, 0), ipady=3)

        tk.Label(self.page_setup, text="没有管理员权限也能装，只装给当前用户。",
                 bg=BG, fg=DIM, font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(0, 14))

        box = tk.Frame(self.page_setup, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        for text, var in (
            ("在桌面创建快捷方式", self.desktop_var),
            ("在开始菜单创建快捷方式", self.startmenu_var),
            ("安装完成后立即运行", self.run_var),
        ):
            cb = tk.Checkbutton(box, text=text, variable=var, bg=CARD, fg=FG,
                                activebackground=CARD, activeforeground=FG,
                                selectcolor="#0c121a", font=("Microsoft YaHei UI", 9),
                                anchor="w", cursor="hand2", bd=0, highlightthickness=0)
            cb.pack(fill="x", padx=12, pady=5)
        # --- 步骤 2：进度
        self.page_progress = tk.Frame(self.body, bg=BG)
        tk.Label(self.page_progress, text="正在安装…", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        self.bar = ttk.Progressbar(self.page_progress, variable=self.progress_var,
                                   maximum=100.0, length=540)
        self.bar.pack(fill="x", pady=(16, 10))
        self.status_label = tk.Label(self.page_progress, textvariable=self.status_var,
                                     bg=BG, fg=DIM, font=("Microsoft YaHei UI", 9),
                                     anchor="w", justify="left")
        self.status_label.pack(fill="x")

        # --- 步骤 3：完成
        self.page_done = tk.Frame(self.body, bg=BG)
        self.done_title = tk.Label(self.page_done, text="安装完成", bg=BG, fg="#57d38c",
                                   font=("Microsoft YaHei UI", 14, "bold"))
        self.done_title.pack(anchor="w", pady=(6, 10))
        self.done_text = tk.Label(self.page_done, text="", bg=BG, fg=DIM,
                                  font=("Microsoft YaHei UI", 9), justify="left", anchor="w")
        self.done_text.pack(fill="x")

        tk.Frame(self, bg=LINE, height=1).pack(fill="x")
        footer = tk.Frame(self, bg=BG, height=58)
        footer.pack(fill="x")
        footer.pack_propagate(False)
        self.btn_cancel = tk.Button(footer, text="取消", command=self.destroy,
                                    bg="#1b2433", fg=FG, activebackground="#243146",
                                    activeforeground=FG, relief="flat",
                                    font=("Microsoft YaHei UI", 9), width=9, cursor="hand2")
        self.btn_cancel.pack(side="right", padx=(8, 22), pady=14, ipady=3)
        self.btn_next = tk.Button(footer, text="开始安装", command=self._on_next,
                                  bg="#1e88e5", fg="#04121f", activebackground="#29b6f6",
                                  activeforeground="#04121f", relief="flat",
                                  font=("Microsoft YaHei UI", 9, "bold"), width=12, cursor="hand2")
        self.btn_next.pack(side="right", pady=14, ipady=3)

    def _show_step(self, index: int) -> None:
        for page in (self.page_setup, self.page_progress, self.page_done):
            page.pack_forget()
        if index == 0:
            self.page_setup.pack(fill="both", expand=True)
            self.btn_next.config(text="开始安装", state="normal")
            self.btn_cancel.config(text="取消", state="normal")
        elif index == 1:
            self.page_progress.pack(fill="both", expand=True)
            self.btn_next.config(text="安装中…", state="disabled")
            self.btn_cancel.config(text="取消", state="disabled")
        else:
            self.page_done.pack(fill="both", expand=True)
            self.btn_next.config(text="完成", state="normal")
            self.btn_cancel.pack_forget()

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.target_var.get() or str(Path.home()))
        if chosen:
            self.target_var.set(chosen)

    def _on_next(self) -> None:
        if self._done:
            self.destroy()
            return
        target = Path(self.target_var.get().strip() or default_dir())
        if not target.is_absolute():
            messagebox.showerror("路径不对", "请填一个完整的绝对路径。")
            return
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            messagebox.showerror("这个目录不能写", f"{target}\n\n{exc}\n\n换一个目录试试。")
            return

        self._installing = True
        self._show_step(1)
        threading.Thread(target=self._install, args=(target,), daemon=True).start()

    # -- 真正的安装
    def _install(self, target: Path) -> None:
        try:
            written = _unpack(target, self._progress)

            self._progress(99.0, "正在创建快捷方式…")
            exe = target / EXE_NAME
            if not exe.is_file():
                raise RuntimeError(f"没有找到 {EXE_NAME}，安装包可能不完整")

            if self.desktop_var.get():
                make_shortcut(desktop_dir() / f"{APP_TITLE}.lnk", exe, target)
            if self.startmenu_var.get():
                folder = start_menu_dir()
                make_shortcut(folder / f"{APP_TITLE}.lnk", exe, target)
                make_shortcut(
                    folder / f"卸载 {APP_TITLE}.lnk",
                    Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe",
                    target,
                )

            self._progress(99.5, "正在登记卸载信息…")
            write_uninstall(target, written)
            self._progress(100.0, "完成")

            self.after(0, lambda: self._finish(target, None))
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda e=exc: self._finish(target, e))

    def _progress(self, value: float, text: str) -> None:
        def apply() -> None:
            self.progress_var.set(min(100.0, max(0.0, value)))
            self.status_var.set(text)

        self.after(0, apply)

    def _finish(self, target: Path, error: Optional[BaseException]) -> None:
        self._installing = False
        self._done = True
        if error is not None:
            self.done_title.config(text="安装失败", fg="#f07171")
            self.done_text.config(text=f"{type(error).__name__}: {error}")
            self.btn_next.config(text="关闭")
            return

        self.done_title.config(text="安装完成", fg="#57d38c")
        lines = [f"已安装到：{target}", "", "双击桌面或开始菜单里的「歌曲补全」就能用了。"]
        lines.append("")
        lines.append("提示：这一版不带音源。第一次打开会在侧栏提示「还没有音源」，")
        lines.append("点「音源」→「导入音源文件」，选 .plugin.js 或 zip 即可。")
        self.done_text.config(text="\n".join(lines))
        self.btn_next.config(text="完成")
        # 装完别让窗口一直杵在那儿：勾了「立即运行」就快点让开，否则停留几秒
        run_now = bool(self.run_var.get())
        self.after(1500 if run_now else 5000, self._auto_close)

        if run_now:
            try:
                subprocess.Popen([str(target / EXE_NAME)], cwd=str(target),
                                 creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            except OSError:
                pass

    def _auto_close(self) -> None:
        """完成页停留几秒后自动退出（用户已经手动关掉的话这里什么都不做）。"""
        if self._done and self.winfo_exists():
            try:
                self.destroy()
            except tk.TclError:
                pass


def _unpack(target: Path, progress=None) -> List[str]:
    """把 exe 尾部的载荷展开到 target，返回写出的相对路径清单。"""
    written: List[str] = []
    with open_payload() as bundle:
        members = [m for m in bundle.infolist() if not m.is_dir()]
        total = sum(m.file_size for m in members) or 1
        done = 0
        for member in members:
            rel = member.filename
            if rel.startswith(TOP_DIR + "/"):
                rel = rel[len(TOP_DIR) + 1:]
            if not rel or rel.endswith("/"):
                continue
            clean = Path(rel)
            if clean.is_absolute() or ".." in clean.parts:
                continue
            dest = target / clean
            dest.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, length=1 << 20)
            written.append(clean.as_posix())
            done += member.file_size
            if progress:
                progress(100.0 * done / total, f"正在展开：{clean.name}")
    return written


def silent_install(target: Path) -> int:
    """无界面安装：--silent --dir=D:\\some\\where [--no-shortcuts]"""
    try:
        written = _unpack(target)
        exe = target / EXE_NAME
        if not exe.is_file():
            raise RuntimeError(f"没有找到 {EXE_NAME}，安装包可能不完整")
        if "--no-shortcuts" not in sys.argv:
            make_shortcut(desktop_dir() / f"{APP_TITLE}.lnk", exe, target)
            folder = start_menu_dir()
            make_shortcut(folder / f"{APP_TITLE}.lnk", exe, target)
            make_shortcut(
                folder / f"卸载 {APP_TITLE}.lnk",
                Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe",
                target,
            )
        write_uninstall(target, written)
        print(f"已安装到 {target}，共 {len(written)} 个文件")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"安装失败：{type(exc).__name__}: {exc}")
        return 1


def _arg_dir() -> Optional[Path]:
    for index, arg in enumerate(sys.argv):
        if arg.startswith("--dir="):
            return Path(arg.split("=", 1)[1].strip('"'))
        if arg == "--dir" and index + 1 < len(sys.argv):
            return Path(sys.argv[index + 1])
    return None


def main() -> int:
    if "--silent" in sys.argv:
        return silent_install(_arg_dir() or default_dir())
    try:
        app = Installer()
    except Exception as exc:  # noqa: BLE001
        try:
            messagebox.showerror("安装程序无法启动", f"{type(exc).__name__}: {exc}")
        except Exception:
            print(exc)
        return 1
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
