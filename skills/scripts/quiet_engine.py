#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""quiet_engine.py — 引擎调用的静默与收尾（Windows）。

两个必须做的事，缺一个用户就会看到"刷出一排图标 / 一堆后台"：

1. **静默启动**：MicroWIN 没有 COM/CLI，只能起 exe 再注入 DLL。上游
   `engine.launch_instance` 是裸 `Popen`，窗口可见；这里换成
   `smart200ctl.install_launch_patch`（WinEvent CREATE/SHOW 钩子 + 轮询）。
2. **收尾清场**：`MWSmartV3.exe` 退出后，Siemens 通信宿主 `commL8Host.exe`
   会留在后台（本机实测一次一个，父进程变成 svchost，按父 PID 追不到）。
   这里用"调用前后 PID 差集"精确清掉本次新增的那些，**绝不按进程名批量杀**
   ——用户自己开着的 MicroWIN / TIA 的通信宿主不能被误伤。

用法：
    import quiet_engine
    result = quiet_engine.run(lambda: api.smart_xref(path))
"""
from __future__ import annotations
import os as _os_utf8
import sys as _sys_utf8
_os_utf8.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _s in (_sys_utf8.stdout, _sys_utf8.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
del _s


import os
import subprocess
import sys
import time
from typing import Any, Callable

# V2.8 引擎起 commL8Host.exe，V3 引擎起 commL8HostV3.exe。两个都要清，
# 否则跑完 V3 会在后台留一个宿主（用户看不到但一直在跑）。
CHILD_NAMES = ("commL8Host.exe", "commL8HostV3.exe")
CHILD_NAME = CHILD_NAMES[0]      # 兼容旧调用方


def _pids(name: str) -> set[int]:
    """用 Toolhelp 快照取同名进程 PID（纯 stdlib，不依赖 psutil）。"""
    if os.name != "nt":
        return set()
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32 = ctypes.windll.kernel32
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == -1:
        return set()
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    found: set[int] = set()
    try:
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == name.lower():
                found.add(int(entry.th32ProcessID))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return found


def install(visible: bool = False) -> bool:
    """装隐藏启动补丁。返回是否装成功（失败不阻断只读查询）。"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import smart200ctl as ctl
        _, _, engine, paths = ctl._load_engine()
        ctl.install_launch_patch(engine, paths, visible=visible)
        return True
    except Exception:  # noqa: BLE001
        return False


def _all_pids() -> set[int]:
    """两种宿主进程的 PID 合集。"""
    out: set[int] = set()
    for name in CHILD_NAMES:
        out |= _pids(name)
    return out


def cleanup_since(before: set[int], wait: float = 1.2) -> list[int]:
    """清掉本次新增的通信宿主。before 是调用前的 PID 集合。"""
    if os.name != "nt":
        return []
    time.sleep(wait)
    new = _all_pids() - before
    killed = []
    for pid in sorted(new):
        try:
            r = subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                               capture_output=True, timeout=10)
            if r.returncode == 0:
                killed.append(pid)
        except Exception:  # noqa: BLE001
            pass
    return killed


def run(fn: Callable[[], Any], visible: bool = False) -> Any:
    """装补丁 → 调用 → 清场。返回原函数结果。"""
    before = _all_pids()
    install(visible=visible)
    try:
        return fn()
    finally:
        killed = cleanup_since(before)
        if killed and os.environ.get("SMART200_VERBOSE"):
            print(f"[quiet_engine] 清理通信宿主：{killed}", file=sys.stderr)


if __name__ == "__main__":
    # 只做体检，不提供"按名杀"的开关：用户自己开着的 MicroWIN/TIA 也用它，
    # 按名批量杀会误伤。要清就走 run() 的前后差集。
    for name in CHILD_NAMES:
        left = _pids(name)
        print(f"当前 {name}: {len(left)} 个 -> {sorted(left)}")
    print("本模块只在 run() 里清'本次新增'的宿主；不提供按名批量清理。")
