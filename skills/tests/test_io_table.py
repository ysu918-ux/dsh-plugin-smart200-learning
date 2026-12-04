#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_io_table.py — 点表导出的纯文本回归（不碰工程文件、不需要 cryptography）。

只验三件容易写错的事：
  1. 系统变量表默认被排除；
  2. `--only io` / `--only v` 的地址筛选；
  3. 地址按自然序排（I0.2 在 I0.10 之前，不是字典序）。

用法：python tests/test_io_table.py
退出码：0 全通过；1 有失败。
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


import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import io_table  # noqa: E402

SYMBOLS = [
    {"table": "I/O 变量", "name": "启动", "addr": "I0.2", "type": "BOOL", "comment": "面板按钮", "retain": "0"},
    {"table": "I/O 变量", "name": "停止", "addr": "I0.10", "type": "BOOL", "comment": "", "retain": "0"},
    {"table": "I/O 变量", "name": "运行", "addr": "Q0.1", "type": "BOOL", "comment": "", "retain": "0"},
    {"table": "变量表 1", "name": "计数", "addr": "VW100", "type": "INT", "comment": "", "retain": "1"},
    {"table": "系统变量表", "name": "SM0.0", "addr": "SM0.0", "type": "BOOL", "comment": "", "retain": "0"},
    {"table": "I/O 变量", "name": "", "addr": "I0.4", "type": "BOOL", "comment": "", "retain": "0"},
]


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    all_rows = io_table.rows_from_symbols(SYMBOLS, "all", False)
    check("默认排除系统变量表", all(r["表名"] != "系统变量表" for r in all_rows), str(all_rows))
    check("未命名成员被跳过", all(r["名称"] for r in all_rows))
    check("地址自然序：I0.2 在 I0.10 之前",
          [r["地址"] for r in all_rows] == ["I0.2", "I0.10", "Q0.1", "VW100"],
          str([r["地址"] for r in all_rows]))

    io_rows = io_table.rows_from_symbols(SYMBOLS, "io", False)
    check("--only io 只留 I/Q", {r["地址"][0] for r in io_rows} == {"I", "Q"}, str(io_rows))
    v_rows = io_table.rows_from_symbols(SYMBOLS, "v", False)
    check("--only v 只留 V 区", [r["地址"] for r in v_rows] == ["VW100"], str(v_rows))

    sys_rows = io_table.rows_from_symbols(SYMBOLS, "all", True)
    check("--include-system 才带系统表", any(r["表名"] == "系统变量表" for r in sys_rows))
    check("保持位映射", any(r["保持"] == "是" for r in all_rows if r["名称"] == "计数"))

    print(f"合计 7 项：PASS {7 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
