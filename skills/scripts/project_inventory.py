#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""project_inventory.py — 全库离线盘点（一个目录下所有 V2/V3 工程，零引擎、零软件）。

为什么单独做：`sweep_projects.py` 要逐个导出 AWL 才能跑 lint，25 个工程要几十分钟到几小时
（每个工程都要起一次 MicroWIN）。但**结构性指标根本不需要 AWL**——CPU 型号、块清单、
符号表规模、符号表体检结果，全都能离线拿。于是：

  · 想快速摸清"这一库工程都是什么状况" → 用本工具，秒级
  · 想跑规则 lint（T/C/I/M/G 那套） → 才需要 `sweep_projects.py` 导出 AWL

能力全部复用已有模块，不新增逆向假设：
  `v2_unpack`（V2 解包）/ `v3_unpack`（V3 解包）/ `symbol_audit`（S1–S6 体检）

用法：
  python project_inventory.py "D:/PLC/smart200"
  python project_inventory.py "D:/PLC/smart200" --out 盘点.csv
  python project_inventory.py "D:/PLC/smart200" --markdown
  python project_inventory.py "D:/PLC/smart200" --json --limit 20

边界：只读，不改任何工程；只给**结构**指标，不含程序逻辑与规则 lint 结论；
      体检列是 S1–S6 的计数，不是官方编译结论。

退出码：0 成功；2 参数错误或目录里没有工程。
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
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import symbol_audit as sa  # noqa: E402
import v2_unpack as v2  # noqa: E402
import v3_unpack as v3  # noqa: E402

FIELDS = ["工程", "格式", "版本串", "CPU 型号", "CPU 固件", "块数", "块名",
          "符号表", "用户变量", "系统符号", "WARN", "INFO", "问题摘要", "备注"]


def _count(symbols: list[dict[str, str]]) -> tuple[int, int, int]:
    """(用户符号表数, 用户变量数, 系统符号数)。

    系统表每个工程都带一份（V2 固定 279 条、V3 是"系统变量表"），混进用户变量里会让
    "变量数"失去意义（每个工程都显示 279），必须拆开单列。
    """
    tables: set[str] = set()
    user = sysb = 0
    for s in symbols:
        name = s.get("table", "")
        if name in sa.SYSTEM_TABLES:
            if s.get("name"):
                sysb += 1
            continue
        if name:
            tables.add(name)
        if s.get("name"):
            user += 1
    return len(tables), user, sysb


def profile(project: Path) -> dict:
    """工程 → 结构化档案（格式/版本/CPU/块/符号/备注）。解析失败抛异常，由调用方决定怎么降级。

    `inspect()` 与 `project_diff.py` 共用这一层，保证"盘点看到的数字"与"对比看到的数字"同源，
    不会出现同一个工程两个工具报不同块数的情况。
    """
    with project.open("rb") as fh:              # 只读 4 B 判魔数，别把整包读进内存
        head = fh.read(4)
    notes: list[str] = []

    if head in v2.MAGIC:
        meta, body = v2.load(project)
        tables = v2.parse_tables(body)
        cpu = meta.get("cpu") or {}
        if meta["password_protected"]:
            notes.append("口令保护（离线仍可读）")
        broken = [t["name"] for t in tables if t["error"]]
        if broken:
            notes.append("表解析中断：" + ", ".join(broken))
        blocks = v2.parse_blocks(body)
        return {
            "format": "V2",
            "version": meta["version"],
            "cpu": cpu.get("cpu_model", ""),
            "firmware": cpu.get("cpu_firmware", ""),
            "blocks": [b["name"] for b in blocks],
            # V2 没有官方长度字段，用"到下一个块头"的字节跨度当尺寸代理
            "block_spans": {b["name"]: b.get("span") for b in blocks},
            "symbols": v2.parse_symbols(body),
            "notes": notes,
        }

    version, _flags, zf = v3.load(project)
    names = [v3.decode_name(i) for i in zf.infolist()]
    dev = v3.parse_device(zf)
    target = next((i for i in zf.infolist()
                   if i.filename.endswith("m_mGlbVarTables.xml")), None)
    blocks = v3.blocks_of(names)
    # V3 的块体就是 zip 里的 `.poubin` 条目，未压缩长度是真实大小
    spans: dict[str, int | None] = {}
    for info, dec in zip(zf.infolist(), names):
        if dec.lower().endswith(".poubin"):
            spans[Path(dec).stem] = info.file_size
    return {
        "format": "V3",
        "version": version,
        "cpu": dev.get("DeviceType", ""),
        "firmware": dev.get("DeviceVer", ""),
        "blocks": blocks,
        "block_spans": {b: spans.get(b) for b in blocks},
        "symbols": v3.parse_symbols(zf, target) if target is not None else [],
        "notes": notes,
    }


def inspect(project: Path) -> dict:
    """单个工程 → 一行盘点。任何解析失败都降级成带备注的行，不抛异常。"""
    row = {k: "" for k in FIELDS}
    row["工程"] = project.name
    with project.open("rb") as fh:
        head = fh.read(4)
    try:
        p = profile(project)
    except SystemExit as exc:
        # v3_unpack 一律退 3（输入错），口令保护要单独看保护标志才分得出来
        try:
            locked = v3.is_locked(project)
        except (OSError, ValueError):
            locked = False
        row["格式"] = "V2" if head in v2.MAGIC else "V3"
        row["备注"] = ("读取失败：口令保护（V3 离线不可读，需软件另存副本）"
                       if locked else f"读取失败：格式不受支持（exit {exc.code}）")
        return row
    except (v2.FormatError, ValueError, OSError) as exc:
        row["备注"] = f"读取失败：{type(exc).__name__}"
        row["格式"] = "V2" if head in v2.MAGIC else "?"
        return row

    ntab, user, sysb = _count(p["symbols"])
    row.update({
        "格式": p["format"],
        "版本串": p["version"],
        "CPU 型号": p["cpu"],
        "CPU 固件": p["firmware"],
        "块数": len(p["blocks"]),
        "块名": ", ".join(p["blocks"]),
        "符号表": ntab,
        "用户变量": user,
        "系统符号": sysb,
        "备注": "；".join(p["notes"]),
    })

    findings = sa.audit(p["symbols"], p["format"])
    summary = sa.summarize(findings)
    row["WARN"] = summary["by_severity"].get("WARN", 0)
    row["INFO"] = summary["by_severity"].get("INFO", 0)
    if summary["by_id"]:
        row["问题摘要"] = " ".join(f"{k}×{v}" for k, v in summary["by_id"].items())
    return row


def collect(root: Path) -> list[Path]:
    out: list[Path] = []
    for pattern in ("*.smart", "*.smartV3"):
        out.extend(root.rglob(pattern))
    # 跳过 Excel/Word 生成的临时锁文件与回收站残留
    return sorted(p for p in out if not p.name.startswith("~$"))


def render_markdown(rows: list[dict]) -> str:
    cols = ["工程", "格式", "CPU 型号", "块数", "用户变量", "WARN", "INFO", "问题摘要"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines)


def _total(rows: list[dict], key: str) -> int:
    out = 0
    for r in rows:
        try:
            out += int(r.get(key) or 0)
        except (TypeError, ValueError):
            pass
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="全库离线盘点（V2/V3 工程，零引擎）")
    ap.add_argument("root", type=Path, help="工程目录（递归查找 *.smart / *.smartV3）")
    ap.add_argument("--out", type=Path, help="CSV 输出路径（不给则打印到屏幕）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--markdown", action="store_true", help="输出 Markdown 表格")
    ap.add_argument("--limit", type=int, default=0, help="屏幕输出最多显示多少行（0=全部）")
    args = ap.parse_args(argv)

    if not args.root.is_dir():
        print(f"目录不存在：{args.root}", file=sys.stderr)
        return 2
    projects = collect(args.root)
    if not projects:
        print(f"目录里没有 .smart / .smartV3 工程：{args.root}", file=sys.stderr)
        return 2

    rows = [inspect(p) for p in projects]
    failed = [r for r in rows if r["备注"].startswith("读取失败")]
    total_warn = _total(rows, "WARN")
    total_info = _total(rows, "INFO")
    total_blocks = _total(rows, "块数")
    total_vars = _total(rows, "用户变量")

    if args.json:
        payload = {"root": str(args.root), "total": len(rows), "failed": len(failed),
                   "blocks": total_blocks, "user_vars": total_vars,
                   "warn": total_warn, "info": total_info, "rows": rows}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"已写 {len(rows)} 行到 {args.out}"
              f"（块 {total_blocks} / 用户变量 {total_vars}"
              f" / WARN {total_warn} / INFO {total_info} / 读取失败 {len(failed)}）")
        return 0

    if args.markdown:
        shown = rows[:args.limit] if args.limit else rows
        print(render_markdown(shown))
        if args.limit and len(rows) > args.limit:
            print(f"\n（只显示前 {args.limit} 行，共 {len(rows)} 个工程）")
        return 0

    shown = rows[:args.limit] if args.limit else rows
    for r in shown:
        print(f"{r['工程']}  [{r['格式']}] {r['CPU 型号'] or '-'}  块 {r['块数']}  "
              f"变量 {r['用户变量']}  体检 {r['WARN']}W/{r['INFO']}I"
              + (f"  ← {r['备注']}" if r['备注'] else ""))
    if args.limit and len(rows) > args.limit:
        print(f"…（只显示前 {args.limit} 行）")
    print(f"\n合计 {len(rows)} 个工程：块 {total_blocks} / 用户变量 {total_vars}"
          f" / WARN {total_warn} / INFO {total_info} / 读取失败 {len(failed)}")
    print("说明：只给结构指标，不含程序逻辑与规则 lint；体检计数是 S1–S6 复核候选。")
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
