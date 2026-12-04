#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_smart_mcp.py — Smart200 MCP 依赖闸（只读探测，不联网、不安装、不启动软件）。

回答一个问题：当前环境到底能不能用 MCP 读/改 .smart 工程？
不能时给出官方项目地址与安装要点，让 WorkBuddy 如实告知用户，绝不假装工具已存在。

用法：
  python scripts/check_smart_mcp.py
  python scripts/check_smart_mcp.py --json

退出码：0 可用；3 不可用（缺件，或参数打错——本工具从不用 2）。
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
import importlib.util
import json
import os
import shutil
import sys
import sysconfig
from pathlib import Path

PROJECTS = {
    "xzcnmb": {
        "name": "Smart200MCP v0.6.0 (42 tools, V2.8+V3)",
        "url": "https://github.com/xzcnmb/Smart200MCP",
        "install": "pip install --no-deps dist/smart200_mcp-0.6.0-py3-none-any.whl && pip install 'mcp>=2.0.0' 'python-snap7>=3.1.0' 'pywinauto>=0.6.9'",
    },
    "bulaofen": {
        "name": "Smart200-MicroWIN-MCP (25 tools, V3)",
        "url": "https://github.com/bulaofen0036-coder/Smart200-MicroWIN-MCP",
        "install": "pip install -r requirements.txt && python native/bootstrap/build.py",
    },
    "format": {
        "name": "s7-200-smart-project-file (V2 format docs + Kaitai)",
        "url": "https://github.com/wpyoga/s7-200-smart-project-file",
        "install": "离线格式参考，无需安装；V2 .smart 可解包，V3 加密不可解",
    },
}


def find_smart200_cmd() -> str | None:
    """按「环境变量 → PATH → Python Scripts → MCP 配置」的顺序找入口命令。

    环境变量排第一：mcp.json 现在指向一个 `.cmd` 启动壳（路径稳定，不随 Python
    升级变），真正的 exe 由 `SMART200_MCP_EXE` 决定。这一层要跟它读同一个变量，
    否则「配置里能用、自检说找不到」会互相矛盾。
    """
    env_exe = os.environ.get("SMART200_MCP_EXE")
    if env_exe and Path(env_exe).exists():
        return env_exe

    found = shutil.which("smart200-mcp")
    if found:
        return found

    try:
        scripts = Path(sysconfig.get_path("scripts"))
        exe = scripts / ("smart200-mcp.exe" if os.name == "nt" else "smart200-mcp")
        if exe.exists():
            return str(exe)
    except (OSError, ValueError, TypeError):
        pass

    cfg = Path.home() / ".workbuddy-ai" / "mcp.json"
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        cmd = data.get("mcpServers", {}).get("smart200", {}).get("command")
        if cmd and (Path(cmd).exists() or shutil.which(cmd)):
            return cmd
    except (OSError, ValueError, AttributeError, TypeError):
        pass

    return None


def probe() -> dict:
    out: dict = {"platform": sys.platform, "checks": {}, "usable": False, "projects": PROJECTS}

    # 1) 平台：注入依赖 Windows + MicroWIN
    is_win = sys.platform == "win32"
    out["checks"]["windows"] = is_win

    # 2) Python 依赖
    deps = {}
    for mod in ("mcp", "snap7", "pywinauto"):
        deps[mod] = importlib.util.find_spec(mod) is not None
    out["checks"]["python_deps"] = deps

    # 3) 入口命令：PATH 不在 PATH 上时，仍认 Python Scripts / mcp.json 中的绝对路径
    out["checks"]["smart200_mcp_cmd"] = find_smart200_cmd()

    # 4) MicroWIN 可执行文件（环境变量优先，再探测常见位置）
    env_exe = os.environ.get("SMART200_EXE")
    candidates = []
    if env_exe:
        candidates.append(Path(env_exe))
    # 常见安装位置优先包含 32 位 Program Files (x86)；V2/V3 常装在这里。
    bases = (
        Path("C:/Program Files (x86)/Siemens"),
        Path("C:/Program Files/Siemens"),
        Path("D:/smart200"),
        Path("D:/PLC"),
    )
    for base in bases:
        # 与上游 paths.py 一致：优先 V2.8 的 MWSmart.exe，其次 V3。
        for pattern in ("**/MWSmart.exe", "**/MWSmartV3.exe"):
            try:
                candidates.extend(list(base.glob(pattern))[:5])
            except (OSError, ValueError):
                pass
    found = [str(p) for p in candidates if p.exists()]
    out["checks"]["microwin_exe"] = found[0] if found else None

    # 5) 包内是否带运行时（本技能刻意不带）
    runtime = Path(__file__).resolve().parent.parent / "runtime"
    out["checks"]["bundled_runtime"] = runtime.exists()

    # 可用判据：Windows + Python 依赖齐 + 有入口命令 + 能找到 MicroWIN
    out["usable"] = bool(
        is_win
        and all(deps.values())
        and out["checks"]["smart200_mcp_cmd"]
        and out["checks"]["microwin_exe"]
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    r = probe()
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("Smart200 MCP 依赖探测（只读，不联网/不安装/不启动软件）\n")
        print(f"  Windows 平台        : {'YES' if r['checks']['windows'] else 'NO'}")
        for k, v in r["checks"]["python_deps"].items():
            print(f"  Python 依赖 {k:<9}: {'YES' if v else 'NO'}")
        print(f"  smart200-mcp 命令   : {'YES' if r['checks']['smart200_mcp_cmd'] else 'NO'}")
        print(f"  MicroWIN 可执行文件 : {r['checks']['microwin_exe'] or '未找到'}")
        print(f"  技能包自带运行时    : {'YES' if r['checks']['bundled_runtime'] else 'NO（设计如此）'}")
        print(f"\n结论：{'可用' if r['usable'] else '不可用'}")
        if not r["usable"]:
            print("\n可用方案（需用户自行决定安装）：")
            for key in ("xzcnmb", "bulaofen", "format"):
                p = PROJECTS[key]
                print(f"  - {p['name']}\n    {p['url']}\n    {p['install']}")
            print("\n注意：在线读写/下载/上传在两个项目里均标注“未经真机验证”，接真机先试探。")
    return 0 if r["usable"] else 3


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _input_like = (OSError, UnicodeError, KeyError, IndexError)
        try:
            import csv as _csv
            _input_like += (_csv.Error,)
        except Exception:
            pass
        if isinstance(_exc, _input_like):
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
