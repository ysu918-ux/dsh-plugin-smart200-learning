#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sweep_projects.find_edge_multicall 的纯文本回归（不启动引擎、不连 PLC）。

样本来自官方《子程序调用的常问问题》第3问的场景：含 EU 的子程序被
CALL 两次。断言只产出"人工复核候选"，不产出 lint 规则诊断。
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
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sweep_projects  # noqa: E402

MAIN = """ORGANIZATION_BLOCK MAIN:OB1
BEGIN
Network 1
LD     SM0.0
CALL   SBR_0
Network 2
LD     SM0.0
CALL   SBR_0
END_ORGANIZATION_BLOCK
"""

SBR_EDGE = """SUBROUTINE_BLOCK SBR_0:SBR0
BEGIN
Network 1
LD     I0.0
EU
=      M0.0
END_SUBROUTINE_BLOCK
"""

SBR_PLAIN = """SUBROUTINE_BLOCK SBR_0:SBR0
BEGIN
Network 1
LD     I0.0
=      M0.0
END_SUBROUTINE_BLOCK
"""


def build(sbr_text: str) -> tuple[dict, Path]:
    td = tempfile.mkdtemp(prefix="s200_cross_")
    base = Path(td)
    main = base / "main.awl"
    sbr = base / "sbr.awl"
    main.write_text(MAIN, encoding="utf-8")
    sbr.write_text(sbr_text, encoding="utf-8")
    report = {"export": {"blocks": [
        {"block": "MAIN", "file": str(main)},
        {"block": "SBR_0", "file": str(sbr)},
    ]}}
    return report, base


def main() -> int:
    failures = 0
    report, base = build(SBR_EDGE)
    hits = sweep_projects.find_edge_multicall(report, base)
    ok = len(hits) == 1 and hits[0]["block"] == "SBR_0" and hits[0]["call_count"] == 2 and hits[0]["edge_instructions"] == {"EU": 1}
    print(f"[{'PASS' if ok else 'FAIL'}] 多次调用含 EU 的子程序产出候选：{hits}")
    if not ok:
        failures += 1

    report2, base2 = build(SBR_PLAIN)
    hits2 = sweep_projects.find_edge_multicall(report2, base2)
    ok2 = hits2 == []
    print(f"[{'PASS' if ok2 else 'FAIL'}] 无沿指令时零候选：{hits2}")
    if not ok2:
        failures += 1

    print(f"合计 2 项：PASS {2 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
