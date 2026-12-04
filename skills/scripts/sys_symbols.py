#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sys_symbols.py — 系统符号表（SM 区）离线速查、比对与合并（零引擎、零软件）。

为什么做：每份工程文件里都**内置一份完整的系统符号表**（V2 是 279 条、V3 G1 是 389 条、
V3 G2 是 448 条），带名称、地址、类型和中文说明。学习者最常问的"SM0.1 是什么"
"时钟位有哪些""为什么手册里有 SM2000.4 我的 CPU 不认"，全都能从这里离线答。

本机校验（`D:/PLC/smart200`，149 个工程）：
  · V2 的 279 条在 **147/147** 个工程里逐字节一致（同一份内置表）
  · V3 按 CPU/固件分两份：G1（ST40 / V03.00.01）389 条、G2（ST32 / V03.02.00）448 条
  · 三者是**包含关系**：V2 ⊂ G1 V3.0 ⊂ G2 V3.2（只在前者、不在后者的条目数都是 0）
  · 全部 41850 行都有名称和中文说明，无空名、无空注释、无同址两名

用法：
  python sys_symbols.py show <工程>                    # 打印整张系统符号表
  python sys_symbols.py show <工程> --area SM --grep 时钟
  python sys_symbols.py diff <工程A> <工程B>            # B 比 A 多了/少了哪些位
  python sys_symbols.py union A B C --out 表.md         # 合并成一张带"引入版本"列的表

退出码：0 成功（diff 无差异）；1 diff 有差异；2 无法比较（工程解析不了，判不了）；
        3 输入错（参数、路径、读失败、筛不出条目）。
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_inventory as pinv  # noqa: E402
import symbol_audit as sa  # noqa: E402

FIELDS = ["地址", "名称", "类型", "说明"]


# 边界：`map` 末尾印一遍，各子命令的文本/JSON 输出里也各带一份。
# 内容来自本文件头部那段「为什么做」里的三条实测结论。
BOUNDARY = [
    "只读工程文件里内置的那张系统符号表：不联网、不开软件、不改工程",
    "只覆盖 SM 区系统符号；用户符号表归 symbol_audit.py，两件事别混",
    "三份内置表是包含关系（V2 ⊂ V3 G1 ⊂ V3 G2），但「B 比 A 多」只说明这份工程的内置表多，不代表这个 CPU 支持全部",
    "内置表按 CPU 与固件分，不按手册分：手册里有的位（例如某些 2000 段）本机 CPU 可能根本没有",
    "diff 的「多/少」是两份工程内置表之差，不是官方固件升级变更清单",
    "union 只并排合并，不改写条目的名称与说明；同址不同名会各占一行，由人判断",
]
def _sort_key(addr: str):
    """地址按区域 + 位序号数值排，别按字符串排（否则 SM10 会跑到 SM2 前面）。"""
    parsed = sa.parse_addr(addr)
    if parsed is None:
        return (99, 0, 0, addr)
    area, bit, width = parsed
    order = {"SM": 0, "S": 1, "AI": 2, "AQ": 3, "I": 4, "Q": 5, "M": 6, "V": 7}
    return (order.get(area, 50), bit, width, addr)


def extract(project: Path) -> tuple[list[dict], dict]:
    """工程 → (系统符号行, 元信息)。系统符号表按表名识别（`系统符号` / `系统变量表`）。"""
    p = pinv.profile(project)
    rows = [s for s in p["symbols"] if s.get("table", "") in sa.SYSTEM_TABLES]
    rows.sort(key=lambda s: _sort_key(s.get("addr", "")))
    meta = {
        "file": project.name,
        "format": p["format"],
        "version": p["version"],
        "cpu": p["cpu"],
        "firmware": p["firmware"],
        "count": len(rows),
    }
    return rows, meta


def label_of(meta: dict) -> str:
    """给合并表用的版本标签，例如 `V2 V02.08` / `V3 V03.02`；`--labels` 可覆盖。"""
    if meta.get("_label"):
        return str(meta["_label"])
    fw = (meta.get("firmware") or "").split("_")[0] or meta.get("version", "")
    return f"{meta.get('format', '?')} {fw}".strip()


def by_addr(rows: list[dict]) -> dict[str, dict]:
    return {s["addr"]: s for s in rows if s.get("addr")}


def diff(a: list[dict], b: list[dict]) -> dict:
    A, B = by_addr(a), by_addr(b)
    only_a = [A[k] for k in sorted(A.keys() - B.keys(), key=_sort_key)]
    only_b = [B[k] for k in sorted(B.keys() - A.keys(), key=_sort_key)]
    changed = []
    for k in sorted(A.keys() & B.keys(), key=_sort_key):
        if A[k].get("name") != B[k].get("name"):
            changed.append({"addr": k, "field": "名称", "old": A[k].get("name"), "new": B[k].get("name")})
        if (A[k].get("comment") or "") != (B[k].get("comment") or ""):
            changed.append({"addr": k, "field": "说明",
                            "old": A[k].get("comment"), "new": B[k].get("comment")})
    return {"only_a": only_a, "only_b": only_b, "changed": changed}


def union(tables: list[tuple[list[dict], dict]]) -> list[dict]:
    """多份系统符号表 → 一张带"引入"列的合并表（第一个工程视为基准版本）。"""
    first = by_addr(tables[0][0])
    seen: dict[str, dict] = {}
    for rows, meta in tables:
        lab = label_of(meta)
        for s in rows:
            addr = s.get("addr", "")
            if not addr:
                continue
            if addr not in seen:
                seen[addr] = {"地址": addr, "名称": s.get("name", ""),
                              "类型": s.get("type", ""), "说明": s.get("comment", ""),
                              "引入": label_of(tables[0][1]) if addr in first else lab}
    return [seen[k] for k in sorted(seen, key=_sort_key)]


def _cells(sym: dict) -> dict:
    """原始符号行（addr/name/type/comment）→ 表格行（中文列名）。"""
    return {"地址": sym.get("addr", ""), "名称": sym.get("name", ""),
            "类型": sym.get("type", ""), "说明": sym.get("comment", "")}


def render_rows(rows: list[dict], with_since: bool = False) -> str:
    """渲染成 Markdown 表。**单元格里的换行必须压平**——系统符号的说明是多行的，
    原样输出会把一行表格拆成两行，整张表就废了。`|` 也要转义。"""
    cols = FIELDS + (["引入"] if with_since else [])

    def cell(v) -> str:
        return " ".join(str(v if v is not None else "").split()).replace("|", "\\|")

    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(cell(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines)


def cmd_show(args) -> int:
    rows, meta = extract(args.project)
    if args.area:
        want = args.area.upper()
        rows = [r for r in rows if (r.get("addr") or "").upper().startswith(want)]
    if args.grep:
        kw = args.grep
        rows = [r for r in rows
                if kw in (r.get("name") or "") or kw in (r.get("comment") or "")
                or kw in (r.get("addr") or "")]
    if args.json:
        print(json.dumps({"meta": meta, "rows": rows, "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print(f"{meta['file']} 里没有匹配的系统符号。", file=sys.stderr)
        return 3
    print(f"{meta['file']}  [{meta['format']} {meta['version']}]  "
          f"{meta['cpu'] or '-'} / {meta['firmware'] or '-'}  系统符号 {meta['count']} 条"
          + (f"，筛后 {len(rows)} 条" if len(rows) != meta["count"] else ""))
    print(render_rows([_cells(r) for r in rows]))
    _print_boundary()
    return 0


def cmd_diff(args) -> int:
    ra, ma = extract(args.a)
    rb, mb = extract(args.b)
    d = diff(ra, rb)
    if args.json:
        print(json.dumps({"a": ma, "b": mb, "diff": d, "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(f"A  {ma['file']}  {label_of(ma)}  系统符号 {ma['count']} 条")
        print(f"B  {mb['file']}  {label_of(mb)}  系统符号 {mb['count']} 条")
        if d["only_a"]:
            print(f"\n只在 A（{len(d['only_a'])} 条）：")
            for s in d["only_a"]:
                print(f"  {s['addr']:<10} {s.get('name', ''):<22} {s.get('comment', '')}")
        if d["only_b"]:
            print(f"\n只在 B（{len(d['only_b'])} 条）：")
            for s in d["only_b"]:
                print(f"  {s['addr']:<10} {s.get('name', ''):<22} {s.get('comment', '')}")
        if d["changed"]:
            print(f"\n同址不同文（{len(d['changed'])} 处）：")
            for c in d["changed"]:
                print(f"  {c['addr']:<10} {c['field']}：{c['old']} → {c['new']}")
        if not (d["only_a"] or d["only_b"] or d["changed"]):
            print("\n两份系统符号表完全一致。")
        _print_boundary()
    return 0 if not (d["only_a"] or d["only_b"] or d["changed"]) else 1


def cmd_union(args) -> int:
    tables = [extract(p) for p in args.projects]
    if not tables:
        print("至少给一个工程。", file=sys.stderr)
        return 3
    if args.labels:
        labs = [x.strip() for x in args.labels.split(",")]
        if len(labs) != len(tables):
            print(f"--labels 给了 {len(labs)} 个，工程有 {len(tables)} 个。", file=sys.stderr)
            return 3
        for (rows_i, meta), lab in zip(tables, labs):
            meta["_label"] = lab
    rows = union(tables)
    text = render_rows(rows, with_since=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"已写 {len(rows)} 行到 {args.out}"
              f"（合并 {len(tables)} 份：{', '.join(label_of(m) for _, m in tables)}）")
    else:
        print(text)
    _print_boundary()
    return 0


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["系统符号表速查 / 比对 / 合并 —— 能做什么、到哪儿为止", "=" * 52, ""]
    lines += ["能：show（打印某工程内置的系统符号表，可按区域与关键词筛）、",
              "    diff（比两个工程的内置表，列出只在 A / 只在 B / 同址不同文）、",
              "    union（多份并排合并成一张带「引入版本」列的表）。零引擎、零软件。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 成功（diff 无差异）/ 1 diff 有差异 / 2 无法比较（工程解析不了）"
              " / 3 输入错（参数、路径、读失败、筛不出条目）"]
    return "\n".join(lines)


def _print_boundary() -> None:
    for b in BOUNDARY:
        print(f"边界：{b}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="系统符号表离线速查 / 比对 / 合并（零引擎）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")

    p_show = sub.add_parser("show", help="打印某工程的系统符号表")
    p_show.add_argument("project", type=Path, help="工程文件或目录（.smart 或目录）")
    p_show.add_argument("--area", help="只保留该区域前缀，如 SM")
    p_show.add_argument("--grep", help="按名称/说明/地址做子串过滤")
    p_show.add_argument("--json", action="store_true")

    p_diff = sub.add_parser("diff", help="比两个工程的系统符号表")
    p_diff.add_argument("a", type=Path, help="第一份工程（比较的左值）")
    p_diff.add_argument("b", type=Path, help="第二份工程（比较的右值）")
    p_diff.add_argument("--json", action="store_true")

    p_union = sub.add_parser("union", help="多份合并成一张带引入版本列的表")
    p_union.add_argument("projects", type=Path, nargs="+", help="要合并的工程（可给多个）")
    p_union.add_argument("--labels", help="逗号分隔的版本标签，顺序与工程一致")
    p_union.add_argument("--out", type=Path, help="输出文件路径（不给则打到终端）")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    try:
        if args.cmd == "show":
            return cmd_show(args)
        if args.cmd == "diff":
            return cmd_diff(args)
        return cmd_union(args)
    except SystemExit as exc:
        print(f"读取失败：工程无法离线解析（exit {exc.code}）。", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"读取失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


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
