#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_golden.py — 包内 STL lint 的 golden 回归门禁（流程文档 D2）。

用例源自独立项目 smart200-lint 0.5.0 的 tests/run_tests.py 并新增零预设用例，随包分发后
可在只装了技能包的机器上直接跑，不依赖引擎、不启动 Micro/WIN、不连 PLC：
  python tests/run_golden.py

断言三项：退出码、规则 ID 集合、严重度计数；末尾再查一次相同输入逐字节一致。
这是"改完有没有退化"的门禁，不是官方编译，也不是真机验证。
退出码：0 全通过；1 有用例失败。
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


import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import lint  # noqa: E402

CASES = [
    {
        "name": "合法 v2/sr_st 零诊断",
        "file": "valid.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 0,
        "ids": set(),
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 0},
    },
    {
        "name": "非法 v2/cr40 多规则命中",
        "file": "invalid.stl",
        "version": "v2",
        "cpu": "cr40",
        "exit": 1,
        "ids": {"T001", "T002", "T003", "T004", "I001", "I002", "I003", "I004"},
        "counts": {"ERROR": 6, "WARN": 2, "INFO": 1},  # MOVB 已纳入已知，G002 不再误报
    },
    {
        "name": "合法 v3/sr_st（T500 与 *VD100）",
        "file": "v3.stl",
        "version": "v3",
        "cpu": "sr_st",
        "exit": 0,
        "ids": set(),
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 0},
    },
    {
        "name": "同一文本按 v2 检查 T500 越界",
        "file": "v3.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 1,
        "ids": {"T001"},
        "counts": {"ERROR": 1, "WARN": 0, "INFO": 0},
    },
    {
        "name": "合法计数器（C0/C1 与 PV 上界 32767）",
        "file": "counters_valid.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 0,
        "ids": set(),
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 0},
    },
    {
        "name": "非法计数器（越界/重号/PV形式/PV越界）",
        "file": "counters_invalid.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 1,
        "ids": {"C001", "C002", "C003", "C004"},
        "counts": {"ERROR": 4, "WARN": 0, "INFO": 0},
    },
    {
        "name": "PT/PV 常数为 0 只报 T005/C005 提示",
        "file": "zero_operand.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 0,
        "ids": {"T005", "C005"},
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 2},
    },
    {
        "name": "子程序多次调用触发 G001/G003",
        "file": "multi_call.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 0,
        "ids": {"G001", "G003"},
        "counts": {"ERROR": 0, "WARN": 1, "INFO": 1},
    },
    {
        "name": "真实工程风格边沿/逻辑栈/电路块零 G002 误报",
        "file": "realstyle_valid.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 0,
        "ids": set(),
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 0},
    },
    {
        "name": "经典 S7-200 专属指令 NETR/NETW 触发 M001",
        "file": "classic_only.stl",
        "version": "v2",
        "cpu": "sr_st",
        "exit": 1,
        "ids": {"M001"},
        "counts": {"ERROR": 2, "WARN": 0, "INFO": 0},
    },
    {
        # G2 V3.2 新增指令（R_TRIG/F_TRIG/CTU_DINT/CTD_DINT/CTUD_DINT/IEC_TON/IEC_TOF）
        # 必须"已知但不立规则"：不产生 G002 噪声，也不得因操作数形式不同而误报 T004/C004。
        "name": "G2 V3.2 新指令零误报（已知性识别）",
        "file": "v32_instructions.stl",
        "version": "v3",
        "cpu": "sr_st",
        "exit": 0,
        "ids": set(),
        "counts": {"ERROR": 0, "WARN": 0, "INFO": 0},
    },
]


def run(args: list[str]) -> tuple[int, str]:
    stream = io.StringIO()
    with redirect_stdout(stream):
        code = lint.main(args)
    return code, stream.getvalue()


def main() -> int:
    failures = 0
    for case in CASES:
        args = [
            str(ROOT / "tests" / case["file"]),
            "--version", case["version"],
            "--cpu", case["cpu"],
            "--json",
        ]
        code, output = run(args)
        payload = json.loads(output)
        ids = {item["id"] for item in payload["diagnostics"]}
        ok = (
            code == case["exit"]
            and ids == case["ids"]
            and payload["summary"] == case["counts"]
        )
        print(f"[{'PASS' if ok else 'FAIL'}] {case['name']} exit={code} ids={sorted(ids)}")
        if not ok:
            failures += 1
            print("  expected:", case["exit"], sorted(case["ids"]), case["counts"])
            print("  actual  :", code, sorted(ids), payload["summary"])

    args = [str(ROOT / "tests" / "invalid.stl"), "--version", "v2", "--cpu", "cr40", "--json"]
    code_a, output_a = run(args)
    code_b, output_b = run(args)
    deterministic = code_a == code_b and output_a == output_b
    print(f"[{'PASS' if deterministic else 'FAIL'}] 相同输入输出逐字节一致")
    if not deterministic:
        failures += 1

    print(f"合计 {len(CASES) + 1} 项，失败 {failures} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
