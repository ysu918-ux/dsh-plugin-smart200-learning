#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_xref_audit.py — 跨块体检的纯文本回归（不启动引擎、不碰工程文件）。

用构造的 xref/overview 数据验证五类候选的判断逻辑：
  X1 双线圈（两个 `=`）、X2 `=` 与 `S/R` 混用、X3 只读不写、
  X4 未调用块（**已被 ATCH 挂上的不算**）、X5 引用缺失块。
另外钉住 v5.168.0 补的两件：`audit()` 的返回带 `boundary`（`--json` 原样打它），
以及 `map` 子命令与老写法（裸 `--from-json` / 裸工程路径）都还能用。

用法：python tests/test_xref_audit.py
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


import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import xref_audit  # noqa: E402


def site(block: str, net: int, op: str, access: str) -> dict:
    return {"block": block, "address": "Q0.0", "op": op, "access": access, "network": net, "instr": 1}


XREF = {
    "addresses": [
        {   # 两个 = 线圈 → X1
            "address": "Q0.0", "area": "Q", "total": 2,
            "writers": [site("MAIN", 1, "=", "W"), site("SBR_0", 2, "=", "W")],
            "readers": [],
        },
        {   # = 与 S 混用 → X2
            "address": "Q0.1", "area": "Q", "total": 2,
            "writers": [site("MAIN", 3, "=", "W"), site("SBR_0", 4, "S", "W")],
            "readers": [site("MAIN", 5, "A", "R")],
        },
        {   # M 区只读不写 → X3
            "address": "M0.5", "area": "M", "total": 1,
            "writers": [], "readers": [site("MAIN", 6, "A", "R")],
        },
        {   # 正常：单线圈
            "address": "Q0.2", "area": "Q", "total": 1,
            "writers": [site("MAIN", 7, "=", "W")], "readers": [],
        },
    ]
}

OVERVIEW = {
    "blocks": [
        {"name": "MAIN", "calls": ["SBR_0"], "attaches": ["INT_0"]},
        {"name": "SBR_0", "calls": [], "attaches": []},
        {"name": "INT_0", "calls": [], "attaches": []},
        {"name": "SBR_1", "calls": [], "attaches": []},
    ],
    "never_called": ["INT_0", "SBR_1"],
    "referenced_but_missing": ["SBR_9"],
}


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    result = xref_audit.audit(XREF, OVERVIEW)
    ids = [f["id"] for f in result["findings"]]
    by_id = {}
    for f in result["findings"]:
        by_id.setdefault(f["id"], []).append(f)

    check("X1 双线圈被识别", "X1" in ids and by_id["X1"][0]["address"] == "Q0.0", str(ids))
    check("X1 列出两处写入点", len(by_id["X1"][0]["sites"]) == 2, str(by_id.get("X1")))
    check("X2 =/S 混用被识别", "X2" in ids and by_id["X2"][0]["address"] == "Q0.1", str(ids))
    check("X3 只读不写被识别", any(f["address"] == "M0.5" for f in by_id.get("X3", [])), str(by_id.get("X3")))
    check("X3 不误报 Q 区单线圈", not any(f["address"] == "Q0.2" for f in by_id.get("X3", [])))
    check("X4 只报未被 ATCH 的块", [f["sites"][0] for f in by_id.get("X4", [])] == ["SBR_1"],
          str(by_id.get("X4")))
    check("X5 引用缺失块为 ERROR", by_id.get("X5", [{}])[0].get("severity") == "ERROR")
    check("汇总计数与清单一致", result["total"] == len(result["findings"]))

    only_xref = xref_audit.audit(XREF, None)
    check("不给 overview 时不做 X4/X5",
          not any(f["id"] in {"X4", "X5"} for f in only_xref["findings"]))
    check("空数据不炸", xref_audit.audit({"addresses": []}, None)["total"] == 0)

    # 批次汇总（sweep --audit 用）
    agg = xref_audit.aggregate_audit([
        {"project": "a.smart", "findings": result["findings"]},
        {"project": "b.smart", "findings": [{"id": "X5", "severity": "ERROR", "address": "", "msg": "m"}]},
    ])
    # 第一条含 X5 一次，第二条再补一次 X5 → 合计 2
    check("批次汇总按 ID 计数", agg["by_id"].get("X5") == 2 and agg["by_id"].get("X1") == 1, str(agg["by_id"]))
    check("批次汇总按严重度计数", agg["by_severity"].get("ERROR") == 2 and agg["by_severity"].get("WARN") == 2,
          str(agg["by_severity"]))
    check("批次汇总带工程名", {i["project"] for i in agg["items"]} == {"a.smart", "b.smart"})
    check("批次汇总条目总数正确", agg["items_total"] == len(result["findings"]) + 1, str(agg["items_total"]))

    # ---- 边界与 map（v5.168.0） ----
    # `audit()` 的返回就是 `--json` 打出来的那个对象，所以边界必须在这里带出去：
    # findings 为空时下游会直接把「没报问题」当结论，得让它看得到「我到哪儿为止」。
    check("audit() 的返回带 boundary，且等于 BOUNDARY",
          result.get("boundary") == list(xref_audit.BOUNDARY), str(result.get("boundary"))[:200])
    check("BOUNDARY 至少 4 条、每条 8~300 字符",
          len(xref_audit.BOUNDARY) >= 4
          and all(8 <= len(b) <= 300 for b in xref_audit.BOUNDARY), str(xref_audit.BOUNDARY))

    def _run(*argv: str) -> tuple[int, str]:
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "xref_audit.py"), *argv],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        return proc.returncode, proc.stdout + proc.stderr

    rc, out = _run("map")
    check("map 退出码 0", rc == 0, str(rc))
    check("map 把每一条 BOUNDARY 都印出来", all(b in out for b in xref_audit.BOUNDARY), out[-400:])
    check("map 的边界条数正好等于 BOUNDARY（不多不少）",
          sum(1 for line in out.splitlines() if line.startswith("  · ")) == len(xref_audit.BOUNDARY),
          out[-400:])
    check("map 说清退出码 0 不是「干净」", "查到了结果" in out, out[-300:])

    rc, out = _run("--from-json", "不存在的.json")
    check("老写法（裸 --from-json）仍按 check 走：缺文件退 3",
          rc == 3, f"rc={rc} {out[:200]}")

    # 形状不对 = 判不了。一份空 dict 会让 X1~X3 全部静默跳过，输出「未发现跨块候选」，
    # 读的人以为查过了——判定类的 2 就是留给这种情况的。
    #
    # **临时文件放系统临时目录，不放在 `tests/` 里**（v5.170.0 改）：`doc_number_check`
    # 会并发跑全部测试，而 `test_package_check` 那一刻正在 `copytree` 整包。
    # 往包内写一个随后删掉的文件，等于让另一个测试在「文件存在」与「文件消失」之间复制，
    # 撞上就是 `FileNotFoundError`——门禁偶发变红，报的却还是「汇总行不是标准形态」。
    with tempfile.TemporaryDirectory() as _td:
        bad = Path(_td) / "bad_xref.json"
        bad.write_text('{"foo": 1}', encoding="utf-8")
        rc, out = _run("--from-json", str(bad))
        check("--from-json 缺 addresses 一层 → 退 2（判不了，不是「干净」）",
              rc == 2, f"rc={rc} {out[:200]}")
        check("退 2 时把「判不了」写在 stderr 上", "判不了" in out, out[:200])

    print(f"合计 23 项：PASS {23 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
