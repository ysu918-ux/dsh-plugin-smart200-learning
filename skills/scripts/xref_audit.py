#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xref_audit.py — 跨块体检：双线圈、只读不写、未调用块、引用缺失块。

为什么单独做：`lint.py` 逐块看文本，**看不见跨块冲突**。同一个 Q0.0 在两个子程序里
各写一个 `=` 线圈，逐块检查永远合法，但现场就是"输出乱跳"。这类问题只能靠全工程
交叉引用（引擎侧 `smart_xref`）发现。

检查项（全部是**人工复核候选**，不是编译错误、不是官方结论）：

| ID | 含义 | 依据 |
|---|---|---|
| X1 | 同一地址有 ≥2 个 `=`/赋值类写者（经典双线圈） | xref 的 `addresses[].writers` |
| X2 | 同一地址混用 `=` 与 `S`/`R`（自保持与线圈互相打架） | 同上，按 op 区分 |
| X3 | M/V 区地址只被读、从未被写（大概率恒 0） | 同上 |
| X4 | 子程序/中断块从未被 CALL，也没被 ATCH 挂上 | overview 的 `never_called` + `attaches` |
| X5 | CALL/ATCH 指向不存在的块 | overview 的 `referenced_but_missing` |

用法：
  python xref_audit.py map                              # 能做什么、到哪儿为止
  python xref_audit.py <工程.smart|.smartV3>            # 引擎侧现取 xref + overview
  python xref_audit.py --from-json xref.json            # 离线：只做 X1~X3
  python xref_audit.py <工程> --json                    # JSON 输出
  python xref_audit.py <工程> --no-overview             # 跳过 X4/X5（省一次引擎启动）

退出码：0 有结果（无论是否命中）；2 判不了（给的 JSON 里没有 `addresses` 这一层）；
        3 输入错或缺依赖；4 引擎调用失败。

边界：xref 的读写方向是**上游启发式判定**（认不出的指令族按"读"记），X3 因此可能误报；
X1/X2 依赖 op 字段，符号名引用记在 `symbols` 里不参与地址级判断。真值仍以软件编译与
`POU_IsValidNet` 为准。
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
from collections import Counter
from pathlib import Path
from typing import Any

WRITE_OPS = {"=", "S", "R", "TON", "TOF", "TONR", "CTU", "CTD", "CTUD", "MOVB", "MOVW", "MOVD", "MOVR"}
COIL_OPS = {"="}
LATCH_OPS = {"S", "R"}
BIT_AREAS = {"M", "V"}
SEVERITY = {"X1": "WARN", "X2": "WARN", "X3": "INFO", "X4": "INFO", "X5": "ERROR"}

# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自本文件头部那段 `边界：`——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "读写方向是上游启发式判定（认不出的指令族按「读」记），只读不写那一条因此可能误报",
    "双线圈与自保持打架依赖 op 字段；符号名引用记在 symbols 里，不参与地址级判断",
    "全部是人工复核候选，不是编译错误、不是官方结论；真值以软件编译与 POU_IsValidNet 为准",
    "未调用块与引用缺失块要引擎侧 overview：给 --no-overview 或离线缺 overview 时这两项不做，不猜块调用关系",
    "要起一个 MicroWIN 实例（内置静默补丁），不联网、不改工程文件、不下载到 PLC",
    "退出码 0 表示「查到了结果」而不是「干净」——有没有问题看 findings",
]


def _loc(ref: dict) -> str:
    return f"{ref.get('block', '?')} 网络{ref.get('network', '?')} 第{ref.get('instr', '?')}条 {ref.get('op', '')}"


def audit(xref: dict, overview: dict | None = None) -> dict:
    """纯函数：吃 xref/overview 的 JSON，吐候选清单。不碰文件、不调引擎。"""
    findings: list[dict] = []

    for item in xref.get("addresses", []) or []:
        addr = item.get("address", "")
        area = (item.get("area") or addr[:1] or "").upper()
        writers = [w for w in (item.get("writers") or []) if (w.get("op") or "") in WRITE_OPS]
        readers = item.get("readers") or []

        coils = [w for w in writers if w.get("op") in COIL_OPS]
        latches = [w for w in writers if w.get("op") in LATCH_OPS]

        if len(coils) > 1:
            findings.append({
                "id": "X1", "severity": SEVERITY["X1"], "address": addr,
                "msg": f"{addr} 有 {len(coils)} 处 = 线圈，同一扫描周期内后写覆盖先写",
                "sites": [_loc(w) for w in coils],
            })
        if coils and latches:
            findings.append({
                "id": "X2", "severity": SEVERITY["X2"], "address": addr,
                "msg": f"{addr} 同时被 = 线圈与 S/R 指令写，置位与线圈会互相覆盖",
                "sites": [_loc(w) for w in coils + latches],
            })
        if area in BIT_AREAS and writers and not readers:
            findings.append({
                "id": "X3", "severity": SEVERITY["X3"], "address": addr,
                "msg": f"{addr} 只写不读，写的值没有参与任何逻辑（确认是否多余）",
                "sites": [_loc(w) for w in writers],
            })
        if area in BIT_AREAS and readers and not writers:
            findings.append({
                "id": "X3", "severity": SEVERITY["X3"], "address": addr,
                "msg": f"{addr} 只读不写，程序里没有写入点，大概率恒 0（除非上位机/外部写入）",
                "sites": [_loc(r) for r in readers],
            })

    if overview:
        attached = set()
        for blk in overview.get("blocks", []) or []:
            for a in blk.get("attaches", []) or []:
                attached.add(str(a).upper())
        for name in overview.get("never_called", []) or []:
            if str(name).upper() in attached:
                continue
            findings.append({
                "id": "X4", "severity": SEVERITY["X4"], "address": "",
                "msg": f"块 {name} 从未被 CALL，也没被 ATCH 挂到事件上（未使用或漏调用）",
                "sites": [str(name)],
            })
        for name in overview.get("referenced_but_missing", []) or []:
            findings.append({
                "id": "X5", "severity": SEVERITY["X5"], "address": "",
                "msg": f"引用了不存在的块 {name}，编译会失败",
                "sites": [str(name)],
            })

    counts: dict[str, int] = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"findings": findings, "summary": dict(sorted(counts.items())),
            "total": len(findings), "boundary": list(BOUNDARY)}


def blocks_from_xref(xref: dict) -> dict:
    """只用 xref 的 calls/attaches 推"未调用块"与"引用缺失块"，省一次引擎启动。

    上游 `smart_xref` 的 `calls` 已经包含每块的 calls/attaches，所以不必再单独调
    `smart_overview`——**每次引擎调用都要起一个 MicroWIN 实例，能省就省**。
    """
    names = [b.get("name") for b in (xref.get("blocks") or []) if b.get("name")]
    upper = {n.upper() for n in names}
    called: set[str] = set()
    attached: set[str] = set()
    for entry in xref.get("calls") or []:
        for n in entry.get("calls") or []:
            called.add(str(n).upper())
        for n in entry.get("attaches") or []:
            attached.add(str(n).upper())
    never = [
        n for n in names
        if n.upper() not in called and n.upper() not in attached
        and n.upper() not in {"MAIN", "OB1"}
    ]
    missing = sorted(called - upper)
    return {"blocks": [{"name": n, "calls": [], "attaches": []} for n in names],
            "never_called": never, "referenced_but_missing": missing}


def aggregate_audit(per_project: list[dict[str, Any]]) -> dict[str, Any]:
    """把逐工程的 xref_audit 结果汇总成批次清单（纯函数，便于回归）。"""
    by_id: Counter[str] = Counter()
    by_sev: Counter[str] = Counter()
    items: list[dict[str, Any]] = []
    for entry in per_project:
        for f in entry.get("findings", []) or []:
            by_id[f["id"]] += 1
            by_sev[f["severity"]] += 1
            items.append({
                "project": entry.get("project", ""),
                "id": f["id"],
                "severity": f["severity"],
                "address": f.get("address", ""),
                "msg": f.get("msg", ""),
            })
    return {
        "projects_audited": len(per_project),
        "by_id": dict(sorted(by_id.items())),
        "by_severity": dict(sorted(by_sev.items())),
        "items": items[:200],
        "items_total": len(items),
    }


def _load_api():
    try:
        from smart200_mcp import server
    except ImportError as exc:
        print(json.dumps({"ok": False, "error": f"Smart200MCP 不可导入：{exc}",
                          "hint": "先跑 scripts/check_smart_mcp.py 探测",
                          "boundary": list(BOUNDARY)}, ensure_ascii=False, indent=2))
        raise SystemExit(3)
    return server


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["跨块体检 —— 能做什么、到哪儿为止", "=" * 40, ""]
    lines += ["能：整个工程交叉引用层面的五类形式问题——同一地址有多个写者（双线圈）、",
              "    同一地址混用线圈与置位/复位、M/V 区只读不写、子程序从未被调用、",
              "    调用了不存在的块。逐块看文本看不见这些，只有全工程交叉引用能发现。", ""]
    lines += [f"判据码 {len(SEVERITY)} 个（X1–X5），逐条含义见 "
              f"`references/tool-catalog.md` 里本工具那一行。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 有结果（无论是否命中）/ 2 判不了 / 3 输入错或缺依赖 / 4 引擎调用失败"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    # 老用法 `xref_audit.py <工程>` / `xref_audit.py --from-json x.json` 继续有效：
    # 第一个词不是子命令就按 check 走，否则加 `map` 就成了破坏性变更。
    # `-h` / `--help` 放行（HP4）：不放行的话顶层 help 永远看不见，`map` 摸不到。
    if not raw or (raw[0] not in ("map", "check")
                   and raw[0] not in ("-h", "--help")):
        raw = ["check"] + raw

    ap = argparse.ArgumentParser(prog="xref_audit.py",
                                 description="跨块体检：双线圈/只读不写/未调用块/引用缺失块")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")
    p = sub.add_parser("check", help="体检一个工程（或已有的 xref JSON）")
    p.add_argument("project", nargs="?", type=Path, help="工程路径（与 --from-json 二选一）")
    p.add_argument("--from-json", type=Path, help="离线：已有 smart_xref 的 JSON 输出")
    p.add_argument("--overview-json", type=Path, help="离线：已有 smart_overview 的 JSON")
    p.add_argument("--no-overview", action="store_true", help="跳过 X4/X5")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(raw)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.from_json:
        xref = json.loads(args.from_json.read_text(encoding="utf-8"))
        overview = json.loads(args.overview_json.read_text(encoding="utf-8")) if args.overview_json else None
        result = audit(xref, overview)
    else:
        if not args.project or not args.project.is_file():
            print("需要工程路径或 --from-json", file=sys.stderr)
            return 3
        api = _load_api()
        import quiet_engine
        try:
            # 一次引擎调用拿到全部信息；overview 由 xref 的 calls/attaches 推出来。
            # quiet_engine.run 负责隐藏启动 + 收掉本次新增的 commL8Host。
            xref = quiet_engine.run(lambda: api.smart_xref(str(args.project)))
            overview = None if args.no_overview else blocks_from_xref(xref)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}",
                              "boundary": list(BOUNDARY)}, ensure_ascii=False, indent=2))
            return 4
        result = audit(xref, overview)
        result["layer"] = "engine_injection"
        result["pure_cli"] = False
        result["project"] = str(args.project)

    # 形状不对就是判不了，不能当「没查出问题」：一份空 dict 会让 X1~X3 全部静默跳过，
    # 输出「未发现跨块候选」，读的人以为查过了。判定类的 2 就是留给这种情况的。
    if "addresses" not in xref:
        print("判不了：这份 JSON 里没有 addresses 这一层（不像 smart_xref 的输出）",
              file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if not result["findings"]:
        print("未发现跨块候选（不代表程序正确，只是这几类形式没出现）")
        for b in BOUNDARY:
            print(f"边界：{b}")
        return 0
    for f in result["findings"]:
        print(f"[{f['severity']}] {f['id']} {f['msg']}")
        for s in f["sites"][:6]:
            print(f"      {s}")
        if len(f["sites"]) > 6:
            print(f"      …另有 {len(f['sites']) - 6} 处")
    print(f"\n合计 {result['total']} 条：{result['summary']}")
    for b in BOUNDARY:
        print(f"边界：{b}")
    return 0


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
