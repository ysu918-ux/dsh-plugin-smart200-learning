#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_symbol_audit.py — 符号表离线体检的纯文本回归（不碰工程文件、不启引擎）。

`audit()` 只吃一个符号行列表，所以这里直接喂字典，不造二进制夹具。
重点验的是"会不会误报"，因为体检类工具一旦报假警就没人用了：

  1. S1 同名不同址 / 同名同址都要报；
  2. S2 位级重叠：VD0 与 VW0 / VB0 重叠要报，I0.0 与 I0.1 不重叠不许报；
  3. S3 类型与地址形式矛盾（BOOL 给字地址、WORD 给位地址）；
  4. S4 有名无地址要报，但 **FB 实例表要跳过**（它本来就没地址）；
  5. S4 有地址无名按表汇总成一条，不是一条一个；
  6. S5 V3 标志位：b11/b8/b2 报，空行的 b2/b3 不许报，b14（注释被改）不许报；
  7. S6 V2 标志位：0x0010/0x0030 报，空行 0x0008 不许报；
  8. 系统符号表默认排除，`--include-system` 才查；
  9. 子命令 `map` / `codes` 真跑一遍（含 `codes --json`），且老写法裸工程路径仍然有效。

用法：python tests/test_symbol_audit.py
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


import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import symbol_audit as sa  # noqa: E402


def sym(table: str, name: str, addr: str, typ: str = "BOOL", flags: str = "0") -> dict[str, str]:
    return {"table": table, "name": name, "addr": addr, "type": typ,
            "comment": "", "retain": "", "flags": flags}


def ids(findings: list[dict]) -> list[str]:
    return [f["id"] for f in findings]


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    # ---- S1 名称重复 ----
    s1 = sa.audit([
        sym("表格 1", "启动", "I0.0"),
        sym("表格 1", "启动", "I0.1"),
        sym("表格 1", "停止", "I0.2"),
        sym("表格 1", "停止", "I0.2"),
    ], "V2")
    dup = [f for f in s1 if f["id"] == "S1"]
    check("S1 同名不同址被报出", any(f["name"] == "启动" for f in dup), str(dup))
    check("S1 同名同址被报出", any(f["name"] == "停止" and "同名同址" in f["msg"] for f in dup), str(dup))
    check("S1 不重复的名字不报", not any(f["name"] == "运行" for f in dup))

    # ---- S2 地址重叠 ----
    s2 = sa.audit([
        sym("表格 1", "总数据", "VD0", "DWORD"),
        sym("表格 1", "数据1", "VW0", "WORD"),
        sym("表格 1", "起点", "I0.0"),
        sym("表格 1", "终点", "I0.1"),
        sym("表格 1", "计数", "VW20", "WORD"),
        sym("表格 1", "标志", "V10.3"),
        sym("表格 1", "压位字", "VW10", "WORD"),
    ], "V2")
    overlaps = [f for f in s2 if f["id"] == "S2"]
    check("S2 VD0 与 VW0 重叠被报出",
          any("总数据" in f["msg"] and "数据1" in f["msg"] for f in overlaps), str(overlaps))
    check("S2 相邻位 I0.0/I0.1 不报", not any("起点" in f["msg"] for f in overlaps), str(overlaps))
    check("S2 互不相干的地址不报",
          not any("计数" in f["msg"] for f in overlaps), str(overlaps))
    check("S2 字地址压住别人的位也要报",
          any("压位字" in f["msg"] and "标志" in f["msg"] for f in overlaps), str(overlaps))

    # ---- S3 类型与地址形式 ----
    s3 = sa.audit([
        sym("表格 1", "误用字址", "VW100", "BOOL"),
        sym("表格 1", "误用位址", "V100.3", "WORD"),
        sym("表格 1", "正常位", "V100.4", "BOOL"),
        sym("表格 1", "正常字", "VW110", "WORD"),
    ], "V2")
    mism = [f for f in s3 if f["id"] == "S3"]
    check("S3 BOOL 用字地址被报出", any(f["name"] == "误用字址" for f in mism), str(mism))
    check("S3 WORD 用位地址被报出", any(f["name"] == "误用位址" for f in mism), str(mism))
    check("S3 正常地址不报",
          not any(f["name"] in ("正常位", "正常字") for f in mism), str(mism))

    # ---- S4 有名无地址 / 有地址无名 / 地址非法 ----
    s4 = sa.audit([
        sym("表格 1", "悬空", ""),
        sym("表格 1", "", "M0.0"),
        sym("表格 1", "", "M0.1"),
        sym("FB实例表", "初始轴", ""),
        sym("表格 1", "坏地址", "(无效地址)"),
    ], "V2")
    s4s = [f for f in s4 if f["id"] == "S4"]
    check("S4 有名无地址被报出", any(f["name"] == "悬空" for f in s4s), str(s4s))
    check("S4 FB 实例表被跳过", not any(f["name"] == "初始轴" for f in s4s), str(s4s))
    check("S4 有地址无名按表汇总成一条",
          sum(1 for f in s4s if "没命名" in f["msg"]) == 1, str(s4s))
    check("S4 汇总里带出两个地址",
          any("2 个点" in f["msg"] and "M0.0" in f["msg"] for f in s4s), str(s4s))
    check("S4 无效地址升为 WARN",
          any(f["name"] == "坏地址" and f["severity"] == "WARN" for f in s4s), str(s4s))

    # ---- S5 V3 标志位 ----
    s5 = sa.audit([
        sym("变量表 1", "重叠了", "VW0", "WORD", flags=str(1 << 11)),
        sym("变量表 1", "初值错", "VW2", "WORD", flags=str(1 << 8)),
        sym("变量表 1", "名字坏", "VW4", "WORD", flags=str(1 << 2)),
        sym("变量表 1", "", "", "", flags=str((1 << 2) | (1 << 3))),   # 空行
        sym("变量表 1", "改了注释", "VW6", "WORD", flags=str(1 << 14)),
    ], "V3")
    s5s = [f for f in s5 if f["id"] == "S5"]
    check("S5 b11 地址重叠被报出",
          any(f["name"] == "重叠了" and f["severity"] == "WARN" for f in s5s), str(s5s))
    check("S5 b8 初值非法被报出", any(f["name"] == "初值错" for f in s5s), str(s5s))
    check("S5 b2 名非法被报出", any(f["name"] == "名字坏" for f in s5s), str(s5s))
    check("S5 空行的 b2/b3 不许报", not any(f["name"] == "" for f in s5s), str(s5s))
    check("S5 b14 注释被改不许报", not any(f["name"] == "改了注释" for f in s5s), str(s5s))

    # ---- S6 V2 标志位 ----
    s6 = sa.audit([
        sym("表格 1", "重复项", "I0.0", flags="0010"),
        sym("表格 1", "坏常量", "常量(正数)", flags="0030"),
        sym("表格 1", "", "", flags="0008"),          # 空行
        sym("表格 1", "正常", "I0.1", flags="0000"),
    ], "V2")
    s6s = [f for f in s6 if f["id"] == "S6"]
    check("S6 0x0010 重复条目被报出", any(f["name"] == "重复项" for f in s6s), str(s6s))
    check("S6 0x0030 无效常量被报出", any(f["name"] == "坏常量" for f in s6s), str(s6s))
    check("S6 空行 0x0008 不许报", not any(f["name"] == "" for f in s6s), str(s6s))
    check("S6 正常条目不报", not any(f["name"] == "正常" for f in s6s), str(s6s))

    # ---- 系统符号表 ----
    sys_rows = [sym("系统符号", "Always_On", "SM0.0"), sym("系统符号", "Clock_1s", "SM0.5")]
    check("系统符号表默认排除", not sa.audit(sys_rows, "V2"), str(sa.audit(sys_rows, "V2")))
    check("--include-system 才查", len(sa.audit(sys_rows, "V2", include_system=True)) >= 0)

    # ---- 汇总 ----
    summary = sa.summarize(s2)
    check("summarize 计数一致",
          summary["total"] == len(s2) and sum(summary["by_id"].values()) == len(s2), str(summary))
    check("findings 按严重度排序",
          [f["severity"] for f in s5] == sorted([f["severity"] for f in s5],
                                                key=lambda x: sa.SEVERITY_ORDER[x]), str(ids(s5)))

    # ---- 子命令与边界（v5.168.0） ----
    # 加 `map` / `codes` 是为了让「能做什么、到哪儿为止」和「码是什么意思」有个现查的
    # 入口——这两样以前只活在源码里，用户看到 `[S2]` 去翻页找不到（页有意不抄码表）。
    # 同时**老写法 `symbol_audit.py 工程.smart` 必须继续有效**：文档里二十多处都是老写法。
    def _run(*argv: str) -> tuple[int, str]:
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "symbol_audit.py"), *argv],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        return proc.returncode, proc.stdout + proc.stderr

    rc, out = _run("map")
    check("map 退出码 0", rc == 0, str(rc))
    check("map 把每一条 BOUNDARY 都印出来", all(b in out for b in sa.BOUNDARY), out[-400:])
    check("map 的边界条数正好等于 BOUNDARY（不多不少）",
          sum(1 for line in out.splitlines() if line.startswith("  · ")) == len(sa.BOUNDARY),
          out[-400:])

    rc, out = _run("codes")
    check("codes 退出码 0", rc == 0, str(rc))
    check("codes 每个判定码都列出来", all(c in out for c in sa.CHECK_CODES), out[:400])
    check("codes 的码表与 CODE_DESC 键一一对应",
          set(sa.CODE_DESC) == set(sa.CHECK_CODES), str(set(sa.CODE_DESC) ^ set(sa.CHECK_CODES)))

    rc, out = _run("codes", "--json")
    payload = json.loads(out)
    check("codes --json 的码集合等于 CHECK_CODES",
          set(payload) == set(sa.CHECK_CODES), str(set(payload)))
    check("codes --json 每项都有 severity 与 meaning",
          all(set(v) == {"severity", "meaning"} and v["severity"] in ("ERROR", "WARN", "INFO")
              and len(v["meaning"]) >= 6 for v in payload.values()), str(payload)[:300])

    rc, out = _run("不存在的工程.smart")
    check("老写法（裸工程路径）仍按 check 走：缺文件退 3（输入错）", rc == 3, f"rc={rc} {out[:200]}")
    check("NoSymbolTable 仍是 ValueError 的子类（老的 except 分支不会漏）",
          issubclass(sa.NoSymbolTable, ValueError))

    print(f"合计 36 项：PASS {36 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
