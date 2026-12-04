#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""smart200ctl —— S7-200 SMART 的可观测 CLI 前端。

能力边界（不要误标）：
  * lint 子命令：纯 CLI，只读 AWL/STL 文本，不启动 Micro/WIN SMART。
  * export/check 子命令：命令行外观，但底层仍启动【隔离的】MWSmart.exe 实例并注入引擎脚本；
    默认隐藏全部窗口，所以是“无可见界面”，不是“纯 CLI/无 GUI 进程”。
  * 只注入本工具自己启动的 PID，绝不碰用户正在编辑的实例。

依赖：smart200_mcp（与 smart200-mcp.exe 同一 Python 环境）；
      ctypes 调 Win32，无需 pywinauto。

退出码：0 通过；1 查出问题（lint 有 ERROR / check 没 PASS / export 出错）；
        3 输入错（参数、路径、读不了、selftest 发现本机缺件）；4 工具自身出错。
        本工具从不用 2。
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


import argparse
import ctypes
import ctypes.wintypes as wintypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import lint  # noqa: E402  同目录模块

VERSION = "0.2.0"

# 边界：`map` 末尾印一遍，各子命令的文本/JSON 输出里也各带一份。
# 内容来自本文件头部那段「能力边界（不要误标）」——页是给人读的，`--json` 是给下游读的。
BOUNDARY = [
    "lint 是纯 CLI：只读 AWL/STL 文本，不启动 MicroWIN，也不碰任何工程文件",
    "export 与 check 只是「无可见界面」，不是「纯 CLI」：底层仍启动隔离的 MWSmart.exe 并注入引擎脚本",
    "只注入本工具自己启动的那个 PID，绝不碰用户正在编辑的实例",
    "不下载、不写 PLC、不改工程文件：导出与校验都只读工程，产物只写到 --out 指定的目录",
    "引擎能力取决于本机装的 MicroWIN SMART 与引擎 DLL，缺件直接报输入错，不降级冒充通过",
]
SW_HIDE = 0
CREATE_NO_WINDOW = 0x08000000
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_SHOW = 0x8002
OBJID_WINDOW = 0
WINEVENT_OUTOFCONTEXT = 0x0000
PM_REMOVE = 0x0001

# 最近一次 install_launch_patch 的状态；给同进程内的无界面观察器读，不参与对外报告。
LAST_LAUNCH_STATE: dict[str, Any] = {}
_WIN_EVENT_KEEPALIVE: list[Any] = []


# --------------------------------------------------------------------------- #
# Win32 窗口控制：只作用于我们自己的 PID
# --------------------------------------------------------------------------- #
def _windows_for_pid(pid: int) -> list[int]:
    """枚举属于 pid 的顶层窗口（隐藏窗口也会被枚举到）。"""
    found: list[int] = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd: int, _: int) -> bool:
        p = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid:
            found.append(int(hwnd))
        return True

    ctypes.windll.user32.EnumWindows(CB(cb), 0)
    return found


def hide_pid_windows(pid: int, settle: float = 0.4) -> dict[str, Any]:
    """隐藏 pid 的所有顶层窗口，并回报残留可见窗口数。"""
    ctypes.windll.user32.ShowWindow  # 提前绑定，缺 Win32 时尽早炸
    for _ in range(3):
        for hwnd in _windows_for_pid(pid):
            ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
        if not any(
            ctypes.windll.user32.IsWindowVisible(h)
            for h in _windows_for_pid(pid)
        ):
            break
        time.sleep(settle)
    left = [
        h for h in _windows_for_pid(pid)
        if ctypes.windll.user32.IsWindowVisible(h)
    ]
    return {"windows": len(_windows_for_pid(pid)), "visible_after_hide": len(left)}


def visible_window_count(pid: int) -> int:
    return sum(
        1 for h in _windows_for_pid(pid)
        if ctypes.windll.user32.IsWindowVisible(h)
    )


def _smartapp_pids() -> set[int]:
    """当前所有 SmartApp 顶层窗口所属 PID（用于避开用户已打开的实例）。"""
    found: set[int] = set()
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd: int, _: int) -> bool:
        cls = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(hwnd, cls, 63)
        if cls.value == "SmartApp":
            p = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            found.add(int(p.value))
        return True

    ctypes.windll.user32.EnumWindows(CB(cb), 0)
    return found


def _hide_new_smartapp_windows(baseline: set[int], holder: dict[str, Any],
                               stop: threading.Event) -> None:
    """进程刚起来就持续抢在 UI 前隐藏窗口；只碰非 baseline / 自己 PID。"""
    while not stop.is_set():
        pid_obj = holder.get("pid")
        if pid_obj is not None:
            targets = {int(pid_obj)}
        else:
            targets = _smartapp_pids() - baseline
        for pid in targets:
            for hwnd in _windows_for_pid(pid):
                # 不判断 IsWindowVisible：MFC 会反复 ShowWindow(SW_SHOW)，
                # 无条件隐藏才不会被“已隐藏”判断漏掉。
                ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
                holder["hide_attempts"] = holder.get("hide_attempts", 0) + 1
        time.sleep(0.005)


def _start_win_event_hider(baseline: set[int], holder: dict[str, Any],
                           stop: threading.Event) -> threading.Thread:
    """用 WinEvent 钩子在窗口 CREATE/SHOW 的瞬间隐藏，抢在绘制之前。"""
    user32 = ctypes.windll.user32
    CB = ctypes.WINFUNCTYPE(
        None, ctypes.c_void_p, wintypes.DWORD, wintypes.HWND,
        ctypes.c_long, ctypes.c_long, wintypes.DWORD, wintypes.DWORD,
    )

    def cb(_hook: int, _event: int, hwnd: int, id_object: int,
           _id_child: int, _thread: int, _time: int) -> None:
        if not hwnd or id_object != OBJID_WINDOW:
            return
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        target = holder.get("pid")
        if target is not None:
            if pid.value != int(target):
                return
        else:
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 63)
            if cls.value != "SmartApp" or pid.value in baseline:
                return
        user32.ShowWindow(hwnd, SW_HIDE)

    callback = CB(cb)
    _WIN_EVENT_KEEPALIVE.append(callback)

    def pump() -> None:
        hook = user32.SetWinEventHook(
            EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, 0, callback,
            0, 0, WINEVENT_OUTOFCONTEXT,
        )
        _WIN_EVENT_KEEPALIVE.append(hook)
        msg = wintypes.MSG()
        while not stop.is_set():
            while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, PM_REMOVE):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.005)
        user32.UnhookWinEvent(hook)

    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    return thread


# --------------------------------------------------------------------------- #
# 引擎隐藏启动补丁
# --------------------------------------------------------------------------- #
def _install_globs() -> list[str]:
    """候选安装路径的 glob 列表。

    单独抽出来是为了可测：`tests/test_engine_pick.py` 会把这里换成临时目录，
    这样"没装 MicroWIN 的机器"也能验证选软件逻辑，而不是整组测试直接抛 TypeError。
    """
    # 系统盘盘符取环境变量，不写死；Program Files 的两个名字也要覆盖 32/64 位。
    sysdrive = os.environ.get("SystemDrive") or "C:"
    bases = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
    for name in ("Program Files (x86)", "Program Files"):
        bases.append(os.path.join(sysdrive + os.sep, name))
    pats = []
    for base in bases:
        if base:
            pats.append(os.path.join(base, "Siemens", "*", "MWSmart*.exe"))
    for drive in "CDEF":
        pats.append(drive + r":\smart200\MWSmart*.exe")
        pats.append(drive + r":\*Micro*WIN*\MWSmart*.exe")
    return pats


def _find_exe(want_v3: bool, patterns: list[str] | None = None) -> str | None:
    """按工程格式找对应的可执行文件。

    为什么必须自己找：`smart200_mcp.paths._scan_install()` 明确【优先返回 V2.8 的
    MWSmart.exe】，而 V2.8 打不开 `.smartV3` —— 会启动一个空窗口，标题始终是
    "STEP 7-Micro/WIN SMART"（不带工程名），引擎等标题等到 90s 超时，
    报出来的话是"工程可能没打开成功"，看着像工程坏了，其实是开错了软件。
    """
    import glob

    pats = patterns if patterns is not None else _install_globs()
    hits = [h for p in pats for h in glob.glob(p)]
    want = "mwsmartv3.exe" if want_v3 else "mwsmart.exe"
    for h in hits:
        if os.path.basename(h).lower() == want:
            return h
    return None


def pin_exe_for(project: Path, target_version: str | None) -> dict[str, Any]:
    """把 SMART200_EXE 钉到与该工程格式匹配的软件上，返回证据 dict。"""
    want_v3 = project.suffix.lower() == ".smartv3" or (target_version or "").lower() == "v3"
    exe = _find_exe(want_v3)
    before = os.environ.get("SMART200_EXE")
    info: dict[str, Any] = {
        "project_format": "V3" if want_v3 else "V2",
        "exe": exe,
        "exe_source": "auto" if exe else "missing",
        "prev_env": before,
    }
    if exe:
        os.environ["SMART200_EXE"] = exe
        if before and os.path.normcase(before) != os.path.normcase(exe):
            info["overrode_env"] = True
    return info


def _load_engine() -> Any:
    """加载 MCP 专用 Python 环境中的 smart200_mcp。"""
    try:
        from smart200_mcp import autoflow, enginelog, engine, paths  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "smart200_mcp 不可用。请用装有 smart200_mcp 的 Python 运行本工具；"
            "可先运行 scripts/check_smart_mcp.py 探测解释器路径。"
        ) from exc
    return autoflow, enginelog, engine, paths


def install_launch_patch(engine: Any, paths: Any, visible: bool) -> Any:
    """把 engine.launch_instance 换成“窗口创建瞬间隐藏”的隔离启动版本。

    实测：私有桌面（STARTUPINFO.lpDesktop）对 MWSmart 不生效，它仍把窗口建在
    用户桌面；所以改用 WinEvent 钩子在 CREATE/SHOW 事件里立刻 ShowWindow(SW_HIDE)，
    再叠加 10ms 轮询兜底。只作用于本次自己启动的 PID，绝不碰用户已打开的实例。

    恢复函数返回状态 dict，供报告记录窗口证据。
    """
    original_launch = engine.launch_instance
    global LAST_LAUNCH_STATE
    state: dict[str, Any] = {
        "requested": "visible" if visible else "hidden",
        "pids": [],
        "visible_after_hide": 0,
        "windows_seen": 0,
        "desktop_isolation": False,
        "desktops": {},
        "desktop_names": [],
        "hider": "winevent_create_show + 10ms poll",
    }
    LAST_LAUNCH_STATE = state
    if visible:
        def restore_visible() -> dict[str, Any]:
            engine.launch_instance = original_launch
            return state
        return restore_visible

    def launch_hidden(project_path: str, timeout: int = 90) -> int:
        if not os.path.exists(project_path):
            raise FileNotFoundError(project_path)

        baseline = _smartapp_pids()
        stop_hider = threading.Event()
        holder: dict[str, Any] = {"pid": None}
        state["holder"] = holder
        event_thread = _start_win_event_hider(baseline, holder, stop_hider)
        poll_thread = threading.Thread(
            target=_hide_new_smartapp_windows,
            args=(baseline, holder, stop_hider),
            daemon=True,
        )
        poll_thread.start()

        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = SW_HIDE
        proc = None
        try:
            proc = subprocess.Popen(
                [paths.mwsmart(), str(project_path)],
                startupinfo=startup,
                creationflags=CREATE_NO_WINDOW,
            )
            holder["pid"] = proc.pid
            # 关键：必须登记白名单，否则 run_script 会拒绝注入。
            engine._OWN_PIDS.add(proc.pid)
            state["pids"].append(proc.pid)
            engine.wait_ready(proc.pid, str(project_path), timeout=timeout)
            info = hide_pid_windows(proc.pid)
            state["windows_seen"] += info["windows"]
            state["visible_after_hide"] += info["visible_after_hide"]
            return proc.pid
        except Exception:
            if proc is not None:
                engine.kill_instance(proc.pid)
            raise
        finally:
            stop_hider.set()
            event_thread.join(timeout=2)
            poll_thread.join(timeout=2)
            if proc is not None:
                hide_pid_windows(proc.pid)

    engine.launch_instance = launch_hidden

    def restore() -> dict[str, Any]:
        engine.launch_instance = original_launch
        for pid in state["pids"]:
            state["visible_after_hide"] += visible_window_count(pid)
        return state

    return restore


# --------------------------------------------------------------------------- #
# 纯 CLI 静态检查
# --------------------------------------------------------------------------- #
def read_awl_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("mbcs")


def lint_files(paths: list[Path], rules: Any, version: str, cpu: str) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    total = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for p in paths:
        text = read_awl_text(p)
        diags = lint.check(lint.parse_source(text), rules, version, cpu)
        counts = {
            "ERROR": sum(d["severity"] == "ERROR" for d in diags),
            "WARN": sum(d["severity"] == "WARN" for d in diags),
            "INFO": sum(d["severity"] == "INFO" for d in diags),
        }
        for k in total:
            total[k] += counts[k]
        files.append({
            "file": str(p),
            "summary": counts,
            "diagnostics": diags,
        })
    return {"files": files, "summary": total}


# --------------------------------------------------------------------------- #
# 工程级流水线
# --------------------------------------------------------------------------- #
def _work_copy_name(project: Path) -> str:
    """临时副本的文件名：必须沿用原名。

    引擎靠主窗口标题里的工程主名判断"载入完成"，而 V3 的标题取的是工程
    **内部设备名**（= 文件名主干）。以前固定改名成 `work<后缀>`，V3 标题永远
    等不到 "work"，`check` 在 V3 上必然 90s 超时，还报成"工程可能没打开成功"。
    """
    return project.name


def analyze_project(
    project: Path,
    out_dir: Path,
    *,
    validate: bool = True,
    visible: bool = False,
    run_lint: bool = True,
    version: str = "v2",
    cpu: str = "sr_st",
) -> dict[str, Any]:
    project = project.resolve()
    if not project.exists():
        raise FileNotFoundError(project)
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    exe_info = pin_exe_for(project, version)      # 必须在 _load_engine 之前钉软件
    autoflow, enginelog, engine, paths = _load_engine()
    missing = paths.check(require_injector=True)
    if missing:
        raise RuntimeError("引擎环境自检失败：\n" + "\n".join(missing))

    work = Path(tempfile.mkdtemp(prefix="smart200ctl_"))
    report: dict[str, Any] = {
        "tool": "smart200ctl",
        "version": VERSION,
        "project": str(project),
        "output_dir": str(out_dir),
        "engine": dict(exe_info, effective=paths.mwsmart()),
        "ui": {
            "requested": "visible" if visible else "hidden",
            "pure_cli": False,
            "kernel": "isolated MWSmart.exe process + injected engine script",
            "note": "命令行外观；底层是自动化 GUI 进程，不是无 GUI 进程。",
        },
        "warnings": [],
    }
    if exe_info.get("overrode_env"):
        report["warnings"].append(
            f"环境变量 SMART200_EXE 原指向 {exe_info['prev_env']}，"
            f"与本工程格式（{exe_info['project_format']}）不符，已改用 {exe_info['exe']}。"
        )
    try:
        # 副本沿用原文件名，见 _work_copy_name 的说明。
        work_project = work / _work_copy_name(project)
        shutil.copy2(project, work_project)
        restore = install_launch_patch(engine, paths, visible)
        try:
            exported = autoflow.export_all_blocks(
                str(work_project), str(out_dir), encoding="utf-8"
            )
            report["export"] = {
                "count": exported.get("count"),
                "encoding": exported.get("encoding"),
                "blocks": [
                    {k: b[k] for k in ("block", "id", "kind", "networks", "file")}
                    for b in exported.get("blocks", [])
                ],
            }
            block_names = [b["block"] for b in exported.get("blocks", [])]
            if validate and block_names:
                val = autoflow.validate_project(str(work_project), block_names)
                report["validation"] = {
                    "completed": val.get("completed"),
                    "all_valid": val.get("all_valid"),
                    "blocks": val.get("blocks", {}),
                }
            else:
                report["validation"] = None
        finally:
            ui_state = restore()
            report["ui"].update({
                "pids": ui_state["pids"],
                "windows_seen": ui_state["windows_seen"],
                "visible_windows_detected": ui_state["visible_after_hide"],
                "desktop_isolation": ui_state["desktop_isolation"],
                "private_desktops": ui_state["desktop_names"],
            })
            if not visible and ui_state["visible_after_hide"]:
                report["warnings"].append(
                    f"隐藏窗口后仍检测到 {ui_state['visible_after_hide']} 个可见窗口，"
                    "请检查桌面/GUI 会话设置。"
                )

        if run_lint:
            rules = lint.load_rules(ROOT / "rules.json")
            files = sorted(out_dir.glob("*.awl"))
            report["lint"] = lint_files(files, rules, version, cpu)
        else:
            report["lint"] = None

        errors = report["lint"]["summary"]["ERROR"] if report["lint"] else 0
        val_ok = True
        if report["validation"] is not None:
            val_ok = bool(
                report["validation"]["completed"]
                and report["validation"]["all_valid"]
            )
        report["status"] = "PASS" if (errors == 0 and val_ok) else "FAIL"
        if report["validation"] is None and validate:
            report["warnings"].append("未取得引擎 VALIDATE 结果，不能判定程序有效。")
        return report
    finally:
        shutil.rmtree(work, ignore_errors=True)


def write_reports(report: dict[str, Any], json_path: Path | None, md_path: Path | None) -> None:
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if md_path:
        md_path.parent.mkdir(parents=True, exist_ok=True)
        ui = report["ui"]
        lines = [
            "# smart200ctl 工程检查报告",
            "",
            f"- 工程：`{report['project']}`",
            f"- 状态：**{report['status']}**",
            f"- 界面：{ui['requested']}；`pure_cli={str(ui['pure_cli']).lower()}`；内核：{ui['kernel']}",
            f"- 可见窗口残留：{ui.get('visible_windows_detected', '未知')}",
            "",
            "## 导出",
            "",
        ]
        exp = report.get("export") or {}
        lines.append(f"- 导出块数：{exp.get('count', 0)}；编码：{exp.get('encoding', '-')}")
        for b in exp.get("blocks", []):
            lines.append(f"  - {b['block']}（{b['kind']}，网络 {b['networks']}）")
        lines += ["", "## 引擎真值", ""]
        val = report.get("validation")
        if val is None:
            lines.append("- 未运行 VALIDATE。")
        else:
            lines.append(f"- completed={val['completed']}；all_valid={val['all_valid']}")
            for name, detail in val["blocks"].items():
                lines.append(
                    f"  - {name}: nets={detail.get('nets')}, "
                    f"invalid={detail.get('invalid')}, error={detail.get('error')}"
                )
        lines += ["", "## 静态检查", ""]
        lint_report = report.get("lint")
        if lint_report:
            s = lint_report["summary"]
            lines.append(f"- ERROR={s['ERROR']} WARN={s['WARN']} INFO={s['INFO']}")
            for f in lint_report["files"]:
                lines.append(f"  - `{f['file']}`")
                for d in f["diagnostics"]:
                    lines.append(
                        f"    - [{d['severity']}] {d['id']} L{d['line']}: {d['message']}"
                    )
        else:
            lines.append("- 未运行静态检查。")
        if report["warnings"]:
            lines += ["", "## 警告", ""]
            lines.extend(f"- {w}" for w in report["warnings"])
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="smart200ctl",
        description="S7-200 SMART 命令行前端：文本 lint 为真 CLI；工程 export/check 为隐藏窗口的引擎自动化。",
    )
    p.add_argument("--version", action="version", version=f"smart200ctl {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")

    q = sub.add_parser("lint", help="纯 CLI：检查 AWL/STL 文本文件，不启动软件")
    q.add_argument("files", nargs="+", type=Path, help="要检查的 STL/AWL 源文件（可给多个）")
    q.add_argument("--rules", type=Path, default=ROOT / "rules.json", help="规则文件 JSON，默认 rules.json")
    q.add_argument("--target-version", choices=["v2", "v3"], default="v2", help="目标 STL 版本：v2 / v3")
    q.add_argument("--cpu", choices=["sr_st", "cr40"], default="sr_st", help="CPU 类别：sr_st / cr40")
    q.add_argument("--json", action="store_true")

    e = sub.add_parser("export", help="从工程导出 AWL（隐藏窗口，隔离实例）")
    e.add_argument("project", type=Path, help="工程文件或目录（.smart 或目录）")
    e.add_argument("-o", "--out", type=Path, required=True, help="输出目录或文件")
    e.add_argument("--visible", action="store_true", help="调试时显示窗口")
    e.add_argument("--json", type=Path, help="报告写为 JSON 文件")
    e.add_argument("--md", type=Path, help="报告写为 Markdown 文件")

    c = sub.add_parser("check", help="导出 + lint + VALIDATE 全流水线（默认隐藏窗口）")
    c.add_argument("project", type=Path, help="工程文件或目录（.smart 或目录）")
    c.add_argument("-o", "--out", type=Path, required=True, help="输出目录或文件")
    c.add_argument("--no-validate", action="store_true", help="不跑校验，只做转换")
    c.add_argument("--no-lint", action="store_true", help="不跑 lint 静态检查")
    c.add_argument("--visible", action="store_true", help="显示 Micro/WIN 窗口（默认无头运行）")
    c.add_argument("--target-version", choices=["v2", "v3"], default="v2", help="目标 STL 版本：v2 / v3")
    c.add_argument("--cpu", choices=["sr_st", "cr40"], default="sr_st", help="CPU 类别：sr_st / cr40")
    c.add_argument("--json", type=Path, help="报告写为 JSON 文件")
    c.add_argument("--md", type=Path, help="报告写为 Markdown 文件")

    s = sub.add_parser("selftest", help="检查引擎、模板、窗口控制及用户实例数量")
    s.add_argument("--json", action="store_true")
    return p


def _emit_json(payload: dict, indent: int | None = 2) -> None:
    """唯一的 --json 出口：结论对象一律带 boundary。

    文本说「我到哪儿为止」、JSON 不说的话，下游会把「没报错」直接当结论。
    """
    print(json.dumps({**payload, "boundary": list(BOUNDARY)},
                     ensure_ascii=False, indent=indent))


def _print_boundary() -> None:
    for b in BOUNDARY:
        print(f"边界：{b}")


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["可观测 CLI 前端 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：lint（纯 CLI 查 AWL/STL 文本）、export（从工程导出 AWL）、",
              "    check（导出 + lint + VALIDATE 全流水线）、selftest（引擎与窗口能力自检）。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 通过 / 1 查出问题 / 3 输入错 / 4 工具自身出错（本工具从不用 2）"]
    return "\n".join(lines)


# 输入错与「工具自身出错」的界线。分错了两边都是假话：
# 把「路径读不了」算成 4，等于说「工具坏了」；把「工具坏了」算成 3，
# 等于说「你数据有问题」。子命令里的 try 也走这一个判断，别再各写一份。
_INPUT_LIKE: tuple[type[BaseException], ...] = (OSError, UnicodeError, KeyError, IndexError)
try:
    import csv as _csv

    _INPUT_LIKE += (_csv.Error,)
except Exception:                                            # noqa: BLE001
    pass


def _is_input_like(exc: BaseException) -> bool:
    """这个异常是「给的东西读不了 / 格式不对」，还是「工具自己坏了」。"""
    return isinstance(exc, _INPUT_LIKE)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "lint":
        try:
            rules = lint.load_rules(args.rules)
            result = lint_files(args.files, rules, args.target_version, args.cpu)
        except Exception as exc:
            if _is_input_like(exc):
                print(f"输入有问题：{type(exc).__name__}: {exc}", file=sys.stderr)
                return 3
            print(f"lint 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 4
        if args.json:
            _emit_json(result)
        else:
            for f in result["files"]:
                print(f"== {f['file']}")
                for d in f["diagnostics"]:
                    print(f"[{d['severity']}] {d['id']} L{d['line']}: {d['message']}")
                s = f["summary"]
                print(f"   ERROR={s['ERROR']} WARN={s['WARN']} INFO={s['INFO']}")
            _print_boundary()
        return 1 if result["summary"]["ERROR"] else 0

    if args.cmd == "selftest":
        info: dict[str, Any] = {"tool_version": VERSION}
        try:
            autoflow, enginelog, engine, paths = _load_engine()
            info.update({
                "python": sys.executable,
                "mwsmart": paths.mwsmart(),
                "template": paths.blank_template(),
                "dll": paths.engine_dll(),
                "injector": paths.injector(),
                "engine_missing": paths.check(require_injector=True),
                "win32": bool(ctypes.windll.user32.GetSystemMetrics(0) >= 0),
                "own_pids": sorted(engine._OWN_PIDS),
            })
        except Exception as exc:
            info["error"] = f"{type(exc).__name__}: {exc}"
        if args.json:
            _emit_json(info)
        else:
            for k, v in info.items():
                print(f"{k}: {v}")
            _print_boundary()
        # 缺件是环境问题，不是「用户程序有毛病」——退 1 等于告诉调用方
        # 「查出了问题」，而问题在本机装没装 MicroWIN。头里也写着「缺件直接报输入错」。
        return 3 if info.get("error") or info.get("engine_missing") else 0

    if args.cmd == "export":
        try:
            report = analyze_project(
                args.project, args.out,
                validate=False, run_lint=False, visible=args.visible,
            )
            write_reports(report, args.json, args.md)
        except Exception as exc:
            if _is_input_like(exc):
                print(f"输入有问题：{type(exc).__name__}: {exc}", file=sys.stderr)
                return 3
            print(f"export 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 4
        _emit_json({
            "status": report["status"],
            "ui": report["ui"],
            "blocks": report["export"]["count"],
        }, indent=None)
        return 0 if report["status"] == "PASS" else 1

    # check
    try:
        report = analyze_project(
            args.project, args.out,
            validate=not args.no_validate,
            run_lint=not args.no_lint,
            visible=args.visible,
            version=args.target_version,
            cpu=args.cpu,
        )
        write_reports(report, args.json, args.md)
    except Exception as exc:
        if _is_input_like(exc):
            print(f"输入有问题：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 3
        print(f"check 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 4
    _emit_json({
        "status": report["status"],
        "ui": report["ui"],
        "lint": report["lint"]["summary"] if report["lint"] else None,
        "validation": (
            {"completed": report["validation"]["completed"],
             "all_valid": report["validation"]["all_valid"]}
            if report["validation"] else None
        ),
        "warnings": report["warnings"],
    }, indent=None)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        if _is_input_like(_exc):
            print(f"[输入错] {type(_exc).__name__}: {_exc}", file=sys.stderr)
            print("给的文件读不到或格式不对，退出码 3 = 输入错；"
                  "若参数没问题就是工具的 bug，请反馈。", file=sys.stderr)
            _rc = 3
        else:
            _tb.print_exc()
            print("[内部错误] 工具自身出错，不是你的数据有问题（退出码 4）。"
                  "请把上面的 Traceback 反馈。", file=sys.stderr)
            _rc = 4
    sys.exit(_rc)
