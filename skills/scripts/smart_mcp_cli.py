#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""smart_mcp_cli.py — 不挂 MCP server，直接用 CLI 调用 Smart200MCP 的只读函数。

用途：当 WorkBuddy 没有信任/启用 MCP server，或不想走 GUI 时，仍能完成：
  - 环境自检（doctor）
  - 工程探查 / 扫描（probe / list）
  - V2 工程离线分析（analyze / symbols / blocks / compare）
  - AWL 静态预检（check-stl）
  - 引擎侧只读：块结构概览（overview）、整工程导出（export-all）

注意分层：analyze/symbols/blocks/compare/probe/list/check-stl 是**离线**函数；
overview/export-all/xref/validate 需要 MicroWIN 引擎（隔离实例，约 4~20 秒），
输出里标 `pure_cli=false`。validate 是**权威判据**（`POU_IsValidNet`），但也不是官方编译全流程。

安全边界：只暴露只读函数。不含下载、上传、启停、写 PLC、改工程。

用法：
  python smart_mcp_cli.py doctor
  python smart_mcp_cli.py probe <.smart|.smartV3>
  python smart_mcp_cli.py list <目录> [--flat]
  python smart_mcp_cli.py analyze <V2 .smart>
  python smart_mcp_cli.py symbols <V2 .smart>
  python smart_mcp_cli.py blocks <V2 .smart>
  python smart_mcp_cli.py compare <A.smart> <B.smart>
  python smart_mcp_cli.py check-stl <.awl>
  python smart_mcp_cli.py overview <.smart|.smartV3>
  python smart_mcp_cli.py export-all <.smart|.smartV3> --out <目录> [--encoding utf-8]
  python smart_mcp_cli.py xref <.smart|.smartV3>
  python smart_mcp_cli.py validate <.smart|.smartV3> [--blocks MAIN,SBR_0]

输出：JSON。
退出码：0 成功；3 参数打错或依赖缺失；4 调用失败（本工具从不用 2）。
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
import json
import sys
from typing import Any, Callable


def _emit(result: Any, ok: bool = True) -> int:
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok else 4


def _run(fn: Callable[[], dict]) -> int:
    try:
        return _emit(fn())
    except Exception as exc:  # 上游异常如实带出，不静默吞掉
        return _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ok=False)


def _run_engine(fn: Callable[[], dict]) -> int:
    """引擎侧只读调用：静默启动 + 收尾清场，结果如实标注分层。"""
    import quiet_engine

    def wrapped() -> dict:
        result = fn()
        if isinstance(result, dict):
            result.setdefault("layer", "engine_injection")
            result.setdefault("pure_cli", False)
            result.setdefault("note", "由隔离 MicroWIN 实例导出，运行期无可见窗口；不是官方编译结论")
        return result

    return _run(lambda: quiet_engine.run(wrapped))


def _load_api() -> Any:
    try:
        from smart200_mcp import server
        return server
    except ImportError as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"Smart200MCP 未安装或不可导入：{exc}",
                    "hint": "先安装 smart200-mcp wheel 与依赖 mcp/python-snap7/pywinauto，或运行 scripts/check_smart_mcp.py 探测。",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(3)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Smart200MCP 只读 CLI（不启动 MCP server、不接真机写操作）"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="环境自检：DLL/注入器/MicroWIN/模板")

    sp = sub.add_parser("probe", help="探查工程能否离线解析（V2 可，V3 加密不可）")
    sp.add_argument("path", help="要处理的文件或目录路径")

    sp = sub.add_parser("list", help="扫描目录下所有 .smart/.smartV3")
    sp.add_argument("directory", help="要扫描的目录")
    sp.add_argument("--flat", action="store_true", help="平铺输出，不建子目录")

    for name, help_text in (
        ("analyze", "解析 V2 工程汇总：版本/符号/POU/功能框"),
        ("symbols", "列出 V2 工程用户符号"),
        ("blocks", "列出 V2 工程功能框使用直方图"),
    ):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("path", help="要处理的文件或目录路径")

    sp = sub.add_parser("compare", help="对比两个 V2 工程的符号与功能框差异")
    sp.add_argument("path_a", help="第一份文件（比较的左值）")
    sp.add_argument("path_b", help="第二份文件（比较的右值）")

    sp = sub.add_parser("check-stl", help="离线静态预检 AWL，不启动软件")
    sp.add_argument("awl_path", help="AWL 源文件路径")

    sp = sub.add_parser("overview", help="块结构概览：块清单/网络数/调用关系/未调用块（需引擎）")
    sp.add_argument("path", help="要处理的文件或目录路径")

    sp = sub.add_parser("export-all", help="整工程导出 AWL 与符号表到目录（需引擎）")
    sp.add_argument("path", help="要处理的文件或目录路径")
    sp.add_argument("--out", required=True, help="导出目录")
    sp.add_argument("--encoding", default="utf-8", help="AWL 编码，默认 utf-8")

    sp = sub.add_parser("xref", help="全工程交叉引用（需引擎）")
    sp.add_argument("path", help="要处理的文件或目录路径")

    sp = sub.add_parser("validate", help="逐块问引擎要真值：有没有无效程序段（需引擎）")
    sp.add_argument("path", help="要处理的文件或目录路径")
    sp.add_argument("--blocks", help="逗号分隔块名；不给则先取 overview 的块清单")

    return p


def main() -> int:
    args = build_parser().parse_args()
    api = _load_api()

    if args.cmd == "doctor":
        return _run(api.smart_doctor)
    if args.cmd == "probe":
        return _run(lambda: api.smart_probe(args.path))
    if args.cmd == "list":
        return _run(lambda: api.smart_list_projects(args.directory, recursive=not args.flat))
    if args.cmd == "analyze":
        return _run(lambda: api.smart_analyze(args.path))
    if args.cmd == "symbols":
        return _run(lambda: api.smart_symbols(args.path))
    if args.cmd == "blocks":
        return _run(lambda: api.smart_function_blocks(args.path))
    if args.cmd == "compare":
        return _run(lambda: api.smart_compare(args.path_a, args.path_b))
    if args.cmd == "check-stl":
        return _run(lambda: api.smart_check_stl(args.awl_path))
    if args.cmd == "overview":
        return _run_engine(lambda: api.smart_overview(args.path))
    if args.cmd == "export-all":
        return _run_engine(
            lambda: api.smart_export_all(args.path, args.out, encoding=args.encoding)
        )
    if args.cmd == "xref":
        return _run_engine(lambda: api.smart_xref(args.path))
    if args.cmd == "validate":
        def _validate() -> dict:
            names = [b.strip() for b in (args.blocks or "").split(",") if b.strip()]
            if not names:
                ov = api.smart_overview(args.path)
                names = [b.get("name") for b in ov.get("blocks", []) if b.get("name")]
            return api.smart_validate_project(args.path, names)
        return _run_engine(_validate)

    return _emit({"ok": False, "error": f"未知命令：{args.cmd}"}, ok=False)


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
