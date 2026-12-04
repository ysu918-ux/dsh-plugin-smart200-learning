#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""io_table.py — 从工程离线导出点表（I/O + V 区 + 注释），CSV/JSON。

为什么单独做：现场最常要的不是"程序逻辑"，而是一张能打印、能贴到电柜门上的点表。
两种工程都支持，全程不装 MicroWIN、不开软件、不连 PLC：
  · V3 `.smartV3` —— 符号表是 XML 明文（见 `references/mcp-and-binary.md` §二.5）
  · V2 `.smart`   —— zlib 解压后按变长条目解析（见 `v2_unpack.py`）
格式按魔数自动判别，调用方不用管是 V2 还是 V3。

用法：
  python io_table.py "工程.smartV3" --out 点表.csv
  python io_table.py "工程.smart"   --out 点表.csv
  python io_table.py "工程.smart"   --only io          # 只看 I/Q
  python io_table.py "工程.smart"   --only v           # 只看 V 区
  python io_table.py "工程.smart"   --include-system   # 连系统符号表一起出
  python io_table.py "工程.smart"   --json             # 输出 JSON 而非 CSV

边界：只读符号表，**不读程序逻辑**；符号没命名（只有地址）的点不会出现在表里；
口令保护的 V3 工程直接拒绝（V2 的口令只挡软件打开，离线仍可读）。
V2 的 WORD/INT 与 DWORD/DINT/REAL 只能按尺寸区分，无法进一步细分。
CSV 用 UTF-8-BOM，Excel 双击不乱码。

退出码：0 成功；2 参数/格式错误；3 缺 cryptography；4 口令保护或解密失败。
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
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_unpack as v2  # noqa: E402
import v3_unpack as v3  # noqa: E402

FIELDS = ["表名", "名称", "地址", "数据类型", "注释", "保持"]
# 两张系统表都不该混进现场点表：V3 叫「系统变量表」，V2 叫「系统符号」
SYSTEM_TABLES = {"系统变量表", "系统符号"}
ADDR_RE = re.compile(r"^([A-Z]+)(\d+)(?:\.(\d+))?$")


def addr_key(addr: str) -> tuple[str, int, int]:
    """地址自然排序：I0.2 排在 I0.10 前面，而不是字典序。"""
    m = ADDR_RE.match((addr or "").upper())
    if not m:
        return ("~", 1 << 30, 0)
    area, major, minor = m.group(1), int(m.group(2)), int(m.group(3) or 0)
    return (area, major, minor)


def symbols_of(project: Path) -> tuple[list[dict[str, str]], str]:
    """按魔数判别 V2/V3，返回 (符号行, 格式标记)。"""
    head = project.read_bytes()[:4]
    if head in v2.MAGIC:
        _, body = v2.load(project)
        return v2.parse_symbols(body), "V2"
    _, _, zf = v3.load(project)
    target = next((i for i in zf.infolist() if i.filename.endswith("m_mGlbVarTables.xml")), None)
    if target is None:
        print("工程内没有符号表（V3 缺 m_mGlbVarTables.xml）", file=sys.stderr)
        raise SystemExit(2)
    return v3.parse_symbols(zf, target), "V3"


def rows_from_symbols(symbols: list[dict[str, str]], only: str, include_system: bool) -> list[dict[str, str]]:
    rows = []
    for s in symbols:
        table, addr = s.get("table", ""), s.get("addr", "")
        if not s.get("name"):
            continue
        if table in SYSTEM_TABLES and not include_system:
            continue
        area = (addr[:1] or "").upper()
        if only == "io" and area not in {"I", "Q"}:
            continue
        if only == "v" and area != "V":
            continue
        rows.append({
            "表名": table,
            "名称": s.get("name", ""),
            "地址": addr,
            "数据类型": s.get("type", ""),
            "注释": s.get("comment", ""),
            "保持": "是" if s.get("retain") == "1" else "",
        })
    rows.sort(key=lambda r: (r["表名"], addr_key(r["地址"]), r["名称"]))
    return rows


def write_csv(rows: list[dict[str, str]], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="工程离线点表导出（V2 .smart / V3 .smartV3 自动识别）")
    ap.add_argument("project", type=Path, help="工程文件或目录（.smart 或解包后的目录）")
    ap.add_argument("--out", type=Path, help="CSV 输出路径（不给则打印到屏幕）")
    ap.add_argument("--only", choices=["io", "v", "all"], default="all", help="筛选：io=I/Q，v=V 区，all=全部")
    ap.add_argument("--include-system", action="store_true", help="包含系统符号表（默认排除）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 而不是 CSV")
    args = ap.parse_args(argv)

    if not args.project.is_file():
        print(f"工程不存在：{args.project}", file=sys.stderr)
        return 2
    try:
        symbols, fmt = symbols_of(args.project)
    except SystemExit as exc:  # v3_unpack 已打印原因并给出退出码
        return int(exc.code or 2)
    except v2.FormatError as exc:
        print(f"格式错误：{exc}", file=sys.stderr)
        return 2

    rows = rows_from_symbols(symbols, args.only, args.include_system)
    if not rows:
        print(f"筛选后没有命名变量（{fmt} 工程）；试试 --include-system 或 --only all", file=sys.stderr)
        return 2

    if args.json:
        text = json.dumps(rows, ensure_ascii=False, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
            print(f"已写 {len(rows)} 行到 {args.out}")
        else:
            print(text)
        return 0

    if args.out:
        write_csv(rows, args.out)
        print(f"已写 {len(rows)} 行到 {args.out}")
        return 0

    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    print(f"# 合计 {len(rows)} 行", file=sys.stderr)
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
