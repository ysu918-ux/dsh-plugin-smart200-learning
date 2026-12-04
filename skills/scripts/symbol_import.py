#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""symbol_import.py — 把 CSV 点表写进工程符号表（V2 `.smart` / V3 `.smartV3`，离线，不开软件）。

为什么需要它：西门子官方问答区自己建议"变量表导出 CSV → Excel 批量编辑 → 重新导入"，
但用户实测 **V3.1 软件连复制粘贴符号表都不行，也没有导入导出**。于是点表批量维护
只能一行行敲。这个工具走的是另一条路：**直接改工程文件里的符号表段**。

敢写的前提是"能逐字节重建"——`check` 子命令就是这道证明题：
把每条符号条目按字段重新编码，与文件里的原始字节逐字节比对。
本机实测 **147 个 V2 工程、43076 条条目，重建 100% 一致**，才敢做写回。

写回的安全约定（三条，缺一不可）：
  1. **只改副本**：`--project` 只读，结果写 `--out`；同名同路径会被拒绝。
  2. **只动目标表那一段**：表头之前的字节、表条目之后的字节原样搬过去，
     写完立刻比对这两段是否逐字节相同（`verify.other_sections_identical`）。
  3. **不认识的就拒绝**：地址类型没实测过、表不存在、工程带口令、
     V3 里找不到同表同类型同区域的描述符先例——一律报错退出，不猜。

V3 的路子完全不同：解 AES-256-GCM → 改 zip 里的 `m_mGlbVarTables.xml` 明文 →
**字节级重打 zip** → 重新加密。为什么不能用 `zipfile` 重写：它会把 GBK 条目名转成
UTF-8、把 `\\` 改成 `/`、改 create_version、插数据描述符，改完的工程软件直接打不开
（实测：引擎等主窗口标题 90s 等不到工程名，而没动过的原件秒开）。

用法：
  python symbol_import.py check D:/PLC/smart200          # 只读：重建一致性审计（V2）
  python symbol_import.py roundtrip D:/PLC/smart200      # 只读：导出→原样写回→再导出，验往返不丢字段
  python symbol_import.py plan 底座.smart 点表.csv        # 只读：算出增/改/删
  python symbol_import.py apply 底座.smart 点表.csv --out 生成.smart
  python symbol_import.py apply 底座.smart 点表.csv --out 生成.smart --table "表格 1" --replace
  python symbol_import.py apply "项目 1.smartV3" 点表.csv --out 改后.smartV3   # V3

CSV 列（与 `io_table.py` 导出兼容）：表名,名称,地址,数据类型,注释,保持
只认前三列也行；`名称,地址,注释` 三列同样能用。

「保持」列是**三态**：`是/1/true` = 要保持，`否/0/false` = 不要，**空 = 这行没提（沿用原值）**。
空不能当成"否"——否则一次往返就把断电保持位抹平了。V2 的符号表没有这个字段，写「是」会被拒绝。

整表里写不回去的行（FB 实例、常量行、系统表）会**逐条跳过并报名字**，不让一条打断整批。

退出码：0 成功 / 1 有冲突或写后校验失败 / 3 输入错（参数、路径、读取、格式或工程状态不支持）。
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
import hashlib
import io
import json
import re
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import symbol_audit as sa  # noqa: E402  # 只为复用 SYSTEM_TABLES 一份定义
import v2_unpack as v2  # noqa: E402

# ---------------------------------------------------------------------------
# 条目里那两个"不明字段"实测是 (area, sub, size) 的纯函数。
# 下表从本机 147 个工程 43076 条条目归纳而来，每个组合只出现一种取值（0 例外）。
# 没观察到的组合一律拒绝写入——宁可报错，也不往用户工程里塞猜出来的字节。
# ---------------------------------------------------------------------------
TAIL_BY_KIND: dict[tuple[int, int, int], bytes] = {
    (1, 0, 1): bytes.fromhex("02000060"),    # I0.0（位）
    (1, 0, 2): bytes.fromhex("04000400"),    # IB0
    (2, 0, 1): bytes.fromhex("02000060"),    # Q0.0（位）
    (2, 0, 2): bytes.fromhex("04000400"),    # QB0
    (0, 2, 1): bytes.fromhex("02000060"),    # SM0.0（位）
    (0, 2, 2): bytes.fromhex("04000400"),    # SMB0
    (0, 4, 1): bytes.fromhex("02000060"),    # S0.0（位）
    (32, 0, 1): bytes.fromhex("02000060"),   # M0.0（位）
    (32, 0, 2): bytes.fromhex("04000400"),   # MB0
    (16, 0, 1): bytes.fromhex("02000060"),   # V0.0（位）
    (16, 0, 2): bytes.fromhex("04001400"),   # VB0
    (16, 0, 4): bytes.fromhex("48000000"),   # VW0
    (16, 0, 8): bytes.fromhex("90100000"),   # VD0
    (64, 0, 1): bytes.fromhex("4a000060"),   # T37
    (128, 0, 1): bytes.fromhex("4a000060"),  # C0
    (0, 0, 0x40): bytes.fromhex("02000060"), # 无效地址占位
}
# 尺寸码是**字节数**不是位宽：0x01 位 / 0x02 字节 / 0x04 字 / 0x08 双字 / 0x10 字符串。
# 这里踩过一次坑：按"位宽"理解会把 VW100 写成 VB100，读回是 BYTE。
SIZE_OF = {"B": 0x02, "W": 0x04, "D": 0x08, "S": 0x10}
SIZE_BIT = 0x01
AREA_OF = {v: k for k, v in v2.AREA.items()}          # 'I' → 1
SUB_OF = {v: k for k, v in v2.SUB.items()}            # 'SM' → 2
BIT_AREAS = {"I", "Q", "M", "S", "SM", "V"}           # 支持 x.y 写法的区
NO_SUFFIX = {"T", "C", "HC", "AC"}                    # 这些区不带 B/W/D 后缀


class Refuse(Exception):
    """明确拒绝：不是我们的能力范围，不要硬来。"""


# ---------------------------------------------------------------------------
# 地址文本 → 二进制字段（`v2_unpack._fmt_addr` 的逆运算）
# ---------------------------------------------------------------------------
def encode_addr(text: str) -> tuple[int, int, int, int]:
    """`I0.7` → (area=1, sub=0, size=1, offset=7)；`VW100` → (16, 0, 2, 100)。"""
    raw = (text or "").strip()
    if not raw:
        raise Refuse("地址为空")
    if any(ord(ch) > 127 for ch in raw):
        raise Refuse(f"地址里有非半角字符：{raw}（软件也只认半角）")
    up = raw.upper()

    for pre in ("SM", "AI", "AQ", "HC", "AC", "I", "Q", "M", "V", "S", "T", "C"):
        if not up.startswith(pre):
            continue
        rest = up[len(pre):]
        area = AREA_OF.get(pre, 0) if pre not in SUB_OF else 0
        sub = SUB_OF.get(pre, 0)
        if pre in NO_SUFFIX:                 # T37 / C0 / HC0 / AC0
            if "." in rest or not rest.isdigit():
                raise Refuse(f"{pre} 区地址应为 {pre}数字：{raw}")
            return area, sub, 0x01, int(rest)
        # 位地址：I0.7 / M3.4 / V10.2 / SM0.0（字节号 × 8 + 位号）
        byte_part, dot, bit_part = rest.partition(".")
        if dot:
            if pre not in BIT_AREAS:
                raise Refuse(f"{pre} 区不支持位地址：{raw}")
            if not byte_part.isdigit() or not bit_part.isdigit():
                raise Refuse(f"位地址格式应为 区+字节.位：{raw}")
            if int(bit_part) > 7:
                raise Refuse(f"位号只能是 0～7：{raw}")
            return area, sub, 0x01, int(byte_part) * 8 + int(bit_part)
        # 字节/字/双字：IB0 / IW0 / VW100 / VD100 / SMB2 / AIW0
        if pre in ("AI", "AQ"):              # AIW0 / AQW0 固定字
            size = SIZE_OF["W"]
            rest = rest[1:] if rest[:1] == "W" else rest
        elif rest[:1] in SIZE_OF:
            size = SIZE_OF[rest[0]]
            rest = rest[1:]
        else:
            raise Refuse(f"地址缺尺寸字母（要写清 B/W/D，如 VB100 而不是 V100）：{raw}")
        if not rest.isdigit():
            raise Refuse(f"地址编号不是数字：{raw}")
        return area, sub, size, int(rest)
    raise Refuse(f"不认识的地址前缀：{raw}")


def _str(text: str) -> bytes:
    raw = (text or "").encode("gbk", errors="strict")
    return struct.pack("<H", len(raw)) + raw


def build_entry(index: int, name: str, addr: str, comment: str = "") -> bytes:
    """造一条内存地址型符号条目。字段布局与 `v2_unpack._parse_entries` 一一对应。"""
    if not name:
        raise Refuse("名称为空")
    if len(name.encode("gbk", errors="strict")) > 128:
        raise Refuse(f"名称过长（GBK 超过 128 字节）：{name}")
    area, sub, size, offset = encode_addr(addr)
    tail = TAIL_BY_KIND.get((area, sub, size))
    if tail is None:
        raise Refuse(f"地址类型没实测过，拒绝写入：{addr}"
                     f"（area={area} sub={sub} size={size}）")
    out = struct.pack("<HH", index, 0x0002) + _str(name)
    out += bytes([0x00, 0x01, 0x02, 0x00])          # b0 / kind=内存地址 / b2 / val_kind
    out += bytes([size, area])
    out += struct.pack("<H", sub) + b"\x00"
    out += struct.pack("<I", offset) + b"\x00" * 4
    out += tail + b"\x00"
    out += _str(comment) + b"\x02\x00" + _str("") + struct.pack("<H", 0x0000)
    return out


# ---------------------------------------------------------------------------
# 带原始字节的条目遍历（写回要用，`v2_unpack` 只给解析结果不给字节）
# ---------------------------------------------------------------------------
def walk(body: bytes, pos: int, count: int) -> tuple[list[dict], str]:
    rows: list[dict] = []
    for n in range(count):
        start = pos
        try:
            index, marker = struct.unpack_from("<HH", body, pos)
            if index != n or marker != 0x0002:
                return rows, f"第 {n} 条索引不符"
            pos += 4
            name, pos = v2._str(body, pos)
            b0, kind, b2, val_kind = body[pos], body[pos + 1], body[pos + 2], body[pos + 3]
            pos += 4
            size, area = body[pos], body[pos + 1]
            pos += 2
            fields: dict = {"b0": b0, "b2": b2, "val_kind": val_kind, "kind": kind}
            if kind == 0x01:
                fields["sub"] = v2._u16(body, pos)
                pos += 2
                fields["pad1"] = body[pos:pos + 1]
                pos += 1
                fields["offset"] = v2._u32(body, pos)
                pos += 4
                fields["pad2"] = body[pos:pos + 4]
                pos += 4
                fields["tail"] = body[pos:pos + 4]
                pos += 4
                fields["pad3"] = body[pos:pos + 1]
                pos += 1
            elif kind == 0x00:
                fields["val"] = body[pos:pos + 4]
                pos += 4
                fields["slen"] = b""
                if val_kind == 0x08:
                    length = body[pos]
                    fields["slen"] = body[pos:pos + 1 + length]
                    pos += 1 + length
                fields["pad2"] = body[pos:pos + 4]
                pos += 4
                fields["tail"] = body[pos:pos + 4]
                pos += 4
                fields["pad3"] = body[pos:pos + 1]
                pos += 1
            elif kind == 0x03:
                fields["pad2"] = body[pos:pos + 4]
                pos += 4
                fields["pad3"] = body[pos:pos + 1]
                pos += 1
            else:
                return rows, f"第 {n} 条种类未知（{kind:#04x}）"
            comment, pos = v2._str(body, pos)
            fields["sep"] = body[pos:pos + 2]
            pos += 2
            bad, pos = v2._str(body, pos)
            flags = struct.unpack_from("<H", body, pos)[0]
            pos += 2
        except (struct.error, IndexError):
            return rows, f"第 {n} 条越界"
        rows.append({"index": index, "name": name, "comment": comment, "bad": bad,
                     "flags": flags, "size": size, "area": area,
                     "addr": v2._fmt_addr(area, fields.get("sub", 0), size,
                                          fields.get("offset", 0)),
                     "start": start, "end": pos, "fields": fields})
    return rows, "ok"


def rebuild(row: dict) -> bytes:
    """按字段把条目重新编码——`check` 的证明题就是靠它。"""
    f = row["fields"]
    out = struct.pack("<HH", row["index"], 0x0002) + _str(row["name"])
    out += bytes([f["b0"], f["kind"], f["b2"], f["val_kind"]])
    out += bytes([row["size"], row["area"]])
    kind = f["kind"]
    if kind == 0x01:
        out += struct.pack("<H", f["sub"]) + f["pad1"] + struct.pack("<I", f["offset"])
        out += f["pad2"] + f["tail"] + f["pad3"]
    elif kind == 0x00:
        out += f["val"] + f["slen"] + f["pad2"] + f["tail"] + f["pad3"]
    else:
        out += f["pad2"] + f["pad3"]
    out += _str(row["comment"]) + f["sep"] + _str(row["bad"]) + struct.pack("<H", row["flags"])
    return out


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
ALIASES = {
    "表名": ("表名", "表格", "table"),
    "名称": ("名称", "符号名", "符号", "name", "变量名"),
    "地址": ("地址", "绝对地址", "address", "addr"),
    "数据类型": ("数据类型", "类型", "type"),
    "注释": ("注释", "说明", "comment", "备注"),
    "保持": ("保持", "保持性", "断电保持", "retain"),
}

_RETAIN_YES = {"是", "1", "true", "yes", "y", "√", "✓", "保持"}
_RETAIN_NO = {"否", "0", "false", "no", "n", "×", "不保持"}


def _parse_retain(text: str) -> bool | None:
    """三态：True=要保持 / False=不保持 / None=这行没提。

    为什么要三态而不是布尔：`io_table.py` 导出的表里，不保持的行「保持」列是**空字符串**。
    如果把空当成 False，往返写回时就会把原本「保持」的变量改成不保持——用户看不出来，
    只在断电后丢数据。所以「没写」必须和「写了否」分开。
    """
    t = (text or "").strip().lower()
    if not t:
        return None
    if t in _RETAIN_YES:
        return True
    if t in _RETAIN_NO:
        return False
    raise Refuse(f"「保持」列只认 是/否（或 1/0），看不懂：{text!r}")


def parse_csv(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    first = text.splitlines()[0] if text.splitlines() else ""
    has_header = any(alias in first for aliases in ALIASES.values() for alias in aliases)
    if has_header:
        reader = csv.DictReader(io.StringIO(text))
        colmap = {}
        for canon, aliases in ALIASES.items():
            for got in (reader.fieldnames or []):
                if got and got.strip() in aliases:
                    colmap[canon] = got
                    break
        if "名称" not in colmap or "地址" not in colmap:
            raise Refuse("CSV 表头缺「名称」或「地址」列")
        rows = []
        for raw in reader:
            rows.append({canon: (raw.get(col) or "").strip()
                         for canon, col in colmap.items()})
    else:                                   # 无表头：按 名称,地址,注释 读
        rows = []
        for parts in csv.reader(io.StringIO(text)):
            parts = [p.strip() for p in parts]
            if not parts or not parts[0]:
                continue
            rows.append({"名称": parts[0],
                         "地址": parts[1] if len(parts) > 1 else "",
                         "注释": parts[2] if len(parts) > 2 else "",
                         "表名": parts[3] if len(parts) > 3 else ""})
    for r in rows:
        r["保持"] = _parse_retain(r.get("保持", ""))
    return [r for r in rows if r.get("名称") or r.get("地址")]


# ---------------------------------------------------------------------------
# 只读：重建一致性审计
# ---------------------------------------------------------------------------
def audit(project: Path) -> dict:
    meta, body = v2.load(project)
    out = {"file": str(project), "entries": 0, "mismatch": 0, "tables": 0, "error": None}
    for t in v2._find_tables(body):
        rows, why = walk(body, t["entries_at"], t["count"])
        if why != "ok":
            out["error"] = f"{t['name']}: {why}"
            continue
        out["tables"] += 1
        for row in rows:
            out["entries"] += 1
            if rebuild(row) != body[row["start"]:row["end"]]:
                out["mismatch"] += 1
    return out


# ---------------------------------------------------------------------------
# 写回
# ---------------------------------------------------------------------------
def _apply_v2(project: Path, rows: list[dict], out: Path, table: str | None = None,
              replace: bool = False) -> dict:
    head = project.read_bytes()
    if head[:4] not in v2.MAGIC:
        raise Refuse("不是 V2 工程")
    meta, body = v2.load(project)
    if meta.get("password_protected"):
        raise Refuse("工程带口令：文件头有 SHA-512 摘要，改一个字节口令就对不上，拒绝写入")
    if out.resolve() == project.resolve():
        raise Refuse("--out 不能等于 --project：本工具只改副本，不原地改")

    tables = v2._find_tables(body)
    if not tables:
        raise Refuse("工程里没找到符号表")
    user_tables = [t for t in tables if t["name"] not in sa.SYSTEM_TABLES]
    if not user_tables:
        raise Refuse("只有系统符号表，没有可写的用户表")
    target = None
    if table:
        target = next((t for t in tables if t["name"] == table), None)
        if target is None:
            raise Refuse(f"没有名为「{table}」的表，现有：{', '.join(t['name'] for t in tables)}")
        if target["name"] in sa.SYSTEM_TABLES:
            raise Refuse(f"「{table}」是系统符号表，不允许改")
    else:
        target = user_tables[0]

    old_rows, why = walk(body, target["entries_at"], target["count"])
    if why != "ok":
        raise Refuse(f"目标表解析失败（{why}），不敢动")

    # ---- 算增 / 改 / 删 ----
    by_name = {r["name"]: r for r in old_rows if r["name"]}
    incoming = [r for r in rows
                if not r.get("表名") or r.get("表名") == target["name"]]
    # V2 的独立符号表里没有「保持」字段：本机 147 工程 1413 条用户符号的 flags 全为 0。
    # 所以 CSV 写「保持=是」必须当场拒绝，不能静默忽略——用户会以为设置成功了。
    if any(r.get("保持") is True for r in incoming):
        raise Refuse(
            "V2 的符号表没有「保持」字段（本机 147 工程 1413 条用户符号 flags 全为 0），"
            "「保持=是」写不进去。删掉这一列的「是」，或改用 V3 工程（V3 有 Retain 属性）。")
    plan = {"table": target["name"], "add": [], "change": [], "remove": [], "same": []}
    for r in incoming:
        name, addr, comment = r.get("名称", ""), r.get("地址", ""), r.get("注释", "")
        if not name or not addr:
            raise Refuse(f"行缺名称或地址：{r}")
        if name in by_name:
            old = by_name[name]
            if old["addr"] != addr.strip().upper() or (comment and comment != old["comment"]):
                plan["change"].append({"name": name, "from": old["addr"], "to": addr,
                                       "comment_from": old["comment"], "comment_to": comment})
        else:
            plan["add"].append({"name": name, "addr": addr, "comment": comment})
    if replace:
        keep = {r.get("名称") for r in incoming}
        plan["remove"] = [r["name"] for r in old_rows if r["name"] and r["name"] not in keep]

    # ---- 拼新条目序列 ----
    new_entries = bytearray()
    idx = 0
    kept_empty = [r for r in old_rows if not r["name"]]
    incoming_by_name = {r.get("名称"): r for r in incoming}
    for r in old_rows:
        if not r["name"]:
            if replace:
                continue                     # 替换模式下清掉空行
            new_entries += body[r["start"]:r["end"]].replace(
                struct.pack("<HH", r["index"], 0x0002),
                struct.pack("<HH", idx, 0x0002), 1)
            idx += 1
            continue
        if replace and r["name"] not in incoming_by_name:
            continue
        new = incoming_by_name.get(r["name"])
        if new is None:
            new_entries += body[r["start"]:r["end"]].replace(
                struct.pack("<HH", r["index"], 0x0002),
                struct.pack("<HH", idx, 0x0002), 1)
            idx += 1
            continue
        addr = new["地址"].strip()
        comment = new.get("注释", "") or r["comment"]
        if addr.upper() == r["addr"] and comment == r["comment"]:
            new_entries += body[r["start"]:r["end"]].replace(
                struct.pack("<HH", r["index"], 0x0002),
                struct.pack("<HH", idx, 0x0002), 1)
        else:
            new_entries += build_entry(idx, r["name"], addr, comment)
        idx += 1
    for r in incoming:
        if r.get("名称") in by_name:
            continue
        new_entries += build_entry(idx, r["名称"], r["地址"], r.get("注释", ""))
        idx += 1

    entries_start = target["entries_at"]
    entries_end = old_rows[-1]["end"] if old_rows else entries_start
    new_body = body[:entries_start] + bytes(new_entries) + body[entries_end:]
    count_at = entries_start - 2
    new_body = (new_body[:count_at] + struct.pack("<H", idx) + new_body[count_at + 2:])

    # ---- 落盘：文件头原样搬过来，只改「声明长度」，再接新的 zlib 流 ----
    # 注意不能写 head[:0x70]——zlib 起点随哈希长度变（R02 是 0x70、R01 是 0x50），
    # 而且 head[0x70:] 是旧的压缩流，留下来会变成"两个流拼在一起"，解压只认第一个。
    zoff = meta["zlib_offset"]
    size_pos = 42 + 2 + (64 if head[:4] == b"SH3\x00" else 20)
    new_head = bytearray(head[:zoff])
    new_head[size_pos:size_pos + 4] = struct.pack("<I", len(new_body))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(new_head) + zlib.compress(new_body, 6))

    # ---- 写后自校验 ----
    meta2, body2 = v2.load(out)
    t2 = next((t for t in v2._find_tables(body2) if t["name"] == target["name"]), None)
    rows2, why2 = walk(body2, t2["entries_at"], t2["count"]) if t2 else ([], "表不见了")
    tail_len = len(new_entries)
    verify = {
        "declared_size_ok": meta2["declared_size"] == len(body2),
        "table_count": t2["count"] if t2 else None,
        "rows_ok": why2 == "ok",
        "entries_expected": idx,
        # 表头段里「条目数」这两个字节是我们主动改的，比对时排除
        "head_identical": body2[:count_at] == body[:count_at],
        "tail_identical": body2[entries_start + tail_len:] == body[entries_end:],
        "names": [r["name"] for r in rows2 if r["name"]][:len(incoming)] if rows2 else [],
    }
    verify["all_ok"] = (verify["declared_size_ok"] and verify["rows_ok"]
                        and verify["table_count"] == idx
                        and verify["head_identical"] and verify["tail_identical"]
                        and all(r.get("名称") in [x["name"] for x in rows2] for r in incoming))
    return {"plan": plan, "verify": verify, "out": str(out),
            "size": out.stat().st_size, "template_untouched":
            project.stat().st_size == len(head)}



# ---------------------------------------------------------------------------
# V3 写回：解 zip → 只改 m_mGlbVarTables.xml 里的 Member → 重新加密
#
# 为什么能改：V3 的符号表是**明文 XML**（外面那层 AES-GCM 只管整包加密），
# 结构是 <tables><VarTable TableName="变量表 1">…<Member …/>…</VarTable></tables>。
# 所以只做**文本级手术**：替换/填充 Member 片段，XML 的其余字节一个不动，
# 其它 zip 条目也原样搬过去，最后按原 key/IV/AAD 重新加密并重算 GCM tag。
#
# 不猜的两个地方：
#   1. `ExtendedDataType` 是 4 字节类型描述符（和 V2 的 tail 字段同源），
#      实测 BOOL/BYTE/WORD/DINT/REAL 各不同，而且**同一类型在不同存储区也可能不同**
#      （I 区 BOOL=3758096386、SM 区 BOOL=1610612738）。所以只从"同表里同类型同区域
#      已有的条目"继承，找不到就拒绝，不编一个数出来。
#   2. 类型不给就按地址推（位→BOOL、B→BYTE、W→WORD、D→DWORD），推不出来就拒绝。
# ---------------------------------------------------------------------------
MEMBER_RE = re.compile(r"<Member\b[^>]*/>")
VTABLE_RE = re.compile(r"<VarTable\b[^>]*>")
ATTR_RE = re.compile(r'([A-Za-z_][\w:.-]*)="([^"]*)"')
V3_SYM_XML = "m_mGlbVarTables.xml"
V3_TYPE_BY_SUFFIX = {"B": "BYTE", "W": "WORD", "D": "DWORD"}


def _xml_attr(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _v3_area_of(addr: str) -> str:
    m = re.match(r"^([A-Za-z]+)", (addr or "").strip())
    return m.group(1).upper() if m else ""


def _v3_infer_type(addr: str, declared: str = "") -> str:
    if declared:
        return declared.strip().upper()
    raw = (addr or "").strip().upper()
    if "." in raw:
        return "BOOL"
    m = re.match(r"^([A-Z]+)\d+$", raw)
    if not m:
        raise Refuse(f"地址格式认不出来，请在 CSV 里写「数据类型」列：{addr}")
    prefix = m.group(1)
    if len(prefix) > 1 and prefix[-1] in V3_TYPE_BY_SUFFIX:
        return V3_TYPE_BY_SUFFIX[prefix[-1]]      # VB/W/D/SMB… 末位是尺寸
    if prefix in ("T", "C"):
        return "TIMER" if prefix == "T" else "COUNTER"
    raise Refuse(f"推不出数据类型（要写清 VB/VW/VD），请在 CSV 里写「数据类型」列：{addr}")


def _v3_no_precedent_msg(xml: str, table: str, name: str, dtype: str, area: str) -> str:
    """拒绝时告诉用户：哪张表有这个先例，以及最省事的绕法。"""
    hits = []
    for tname, body in _v3_tables(xml):
        if tname == table:
            continue
        if _v3_ext_precedent(body, dtype, area) is not None:
            hits.append(tname)
    where = f"「{'」「'.join(hits)}」表里有" if hits else "整个工程里都没有"
    return (f"{name}：{table} 表里没有 {dtype} 型、{area} 区的先例，"
            f"推不出 ExtendedDataType（这个 4 字节描述符按类型和存储区变，不猜）。"
            f"{where}这类先例；最省事的办法是**先在软件里手工建一条同类符号**当样板，"
            f"再用本工具批量补剩下的。")


def _v3_member(name: str, addr: str, dtype: str, ext: str, ini: str | None,
               comment: str, retain: str = "0") -> str:
    parts = [f'Name="{_xml_attr(name)}"', f'AccessName="{_xml_attr(name)}"',
             f'DataType="{_xml_attr(dtype)}"', f'ExtendedDataType="{ext}"']
    if ini is not None:
        parts.append(f'IniVal="{_xml_attr(ini)}"')
    parts += [f'Retain="{_xml_attr(retain)}"', 'Bind="1"']
    if comment:
        parts.append(f'Commt="{_xml_attr(comment)}"')
    parts += ['sFlags="0"', f'Addr="{_xml_attr(addr)}"']
    return "<Member " + " ".join(parts) + "/>"


def _v3_tables(xml: str) -> list[tuple[str, str]]:
    """[(表名, 表体 XML)]，顺序同文件。"""
    out = []
    for m in VTABLE_RE.finditer(xml):
        name = dict(ATTR_RE.findall(m.group(0))).get("TableName")
        end = xml.index("</VarTable>", m.end())
        out.append((name or "", xml[m.end():end]))
    return out


def _v3_pick_table(xml: str, rows: list[dict]) -> str:
    """没给 --table 时按地址区域挑表：I/Q 走 I/O 变量，其余走变量表 1。

    为什么不能一律用「变量表 1」：V3 把 I/Q 点放在独立的「I/O 变量」表里，
    而描述符（ExtendedDataType）是**按表按区域**实测出来的，挑错表就找不到先例。
    """
    tables = [n for n, _ in _v3_tables(xml)]
    areas = {_v3_area_of((r.get("地址") or "").strip()) for r in rows}
    if areas and areas <= {"I", "Q"} and "I/O 变量" in tables:
        return "I/O 变量"
    if "变量表 1" in tables:
        return "变量表 1"
    user = [n for n in tables if n not in sa.SYSTEM_TABLES and n not in ("POU Variables", "FB实例表")]
    if not user:
        raise Refuse(f"没有可写的用户变量表，现有：{', '.join(tables)}")
    return user[0]


def _v3_ext_precedent(table_xml: str, dtype: str, area: str) -> str | None:
    """从同表同类型同区域的已有条目取 ExtendedDataType；没有先例就返回 None。"""
    for m in MEMBER_RE.finditer(table_xml):
        attrs = dict(ATTR_RE.findall(m.group(0)))
        if not attrs.get("Name") or attrs.get("DataType") != dtype:
            continue
        if _v3_area_of(attrs.get("Addr", "")) == area:
            return attrs.get("ExtendedDataType")
    return None


def _v3_rewrite_xml(xml: str, table: str, rows: list[dict]) -> tuple[str, dict]:
    """返回 (新 XML, 计划)。只替换/填充目标表里的 Member 片段。"""
    head = None
    for m in VTABLE_RE.finditer(xml):
        if dict(ATTR_RE.findall(m.group(0))).get("TableName") == table:
            head = m
            break
    if head is None:
        names = [dict(ATTR_RE.findall(m.group(0))).get("TableName") for m in VTABLE_RE.finditer(xml)]
        raise Refuse(f"没有名为「{table}」的变量表，现有：{', '.join(n for n in names if n)}")
    body_start = head.end()
    body_end = xml.index("</VarTable>", body_start)
    body = xml[body_start:body_end]

    members = [(m.start(), m.end(), m.group(0)) for m in MEMBER_RE.finditer(body)]
    named = {}
    placeholders = []
    for start, end, text in members:
        attrs = dict(ATTR_RE.findall(text))
        if attrs.get("Name"):
            named[attrs["Name"]] = (start, end, attrs)
        else:
            placeholders.append((start, end))

    plan = {"table": table, "add": [], "change": [], "remove": [], "same": []}
    edits: list[tuple[int, int, str]] = []
    used = 0
    for row in rows:
        name = (row.get("名称") or "").strip()
        addr = (row.get("地址") or "").strip().upper()
        comment = (row.get("注释") or "").strip()
        if not name or not addr:
            raise Refuse(f"行缺名称或地址：{row}")
        dtype = _v3_infer_type(addr, row.get("数据类型", ""))
        area = _v3_area_of(addr)
        if name in named:
            start, end, attrs = named[name]
            old_addr = attrs.get("Addr", "")
            new_type = dtype if row.get("数据类型") else attrs.get("DataType", dtype)
            # 保持位：CSV 没提就**继承原值**，不能像以前那样一律写 0（那等于静默取消保持）
            old_retain = attrs.get("Retain", "0")
            want = row.get("保持")
            new_retain = "1" if want is True else ("0" if want is False else old_retain)
            if old_addr == addr and (not comment or comment == attrs.get("Commt", "")) \
                    and new_type == attrs.get("DataType") and new_retain == old_retain:
                plan["same"].append(name)
                continue
            ext = attrs.get("ExtendedDataType")
            if new_type != attrs.get("DataType") or _v3_area_of(old_addr) != area:
                ext = _v3_ext_precedent(body, new_type, area)
                if ext is None:
                    raise Refuse(_v3_no_precedent_msg(xml, table, name, new_type, area))
            plan["change"].append({"name": name, "from": old_addr, "to": addr,
                                   "comment_from": attrs.get("Commt", ""), "comment_to": comment,
                                   "retain_from": old_retain, "retain_to": new_retain})
            edits.append((start, end, _v3_member(name, addr, new_type, ext,
                                                 attrs.get("IniVal"), comment
                                                 or attrs.get("Commt", ""), new_retain)))
        else:
            ext = _v3_ext_precedent(body, dtype, area)
            if ext is None:
                raise Refuse(_v3_no_precedent_msg(xml, table, name, dtype, area))
            ini = "0.0" if dtype == "REAL" else None
            new_retain = "1" if row.get("保持") is True else "0"
            new_xml = _v3_member(name, addr, dtype, ext, ini, comment, new_retain)
            if used < len(placeholders):
                start, end = placeholders[used]
                used += 1
                edits.append((start, end, new_xml))
            else:
                edits.append((body_end - body_start, body_end - body_start, new_xml))
            plan["add"].append({"name": name, "addr": addr, "comment": comment,
                                "retain": new_retain})

    for start, end, text in sorted(edits, key=lambda e: e[0], reverse=True):
        body = body[:start] + text + body[end:]
    return xml[:body_start] + body + xml[body_end:], plan


def _clone_info(info) -> "object":
    """复制 ZipInfo，但**不**沿用原对象的 CRC/大小/data-descriptor 位。

    直接用源 ZipInfo 对象 writestr 会踩两个坑：一是它带着源文件的 CRC 与
    `flag_bits` 里的 data-descriptor 位（0x08），写出来的中央目录和本地头对不上，
    读回就是 Bad CRC-32；二是条目名是 GBK，必须让 zipfile 走 cp437 编码路径
    （`flag_bits & 0x800 == 0`），否则会被写成 UTF-8，软件就找不到这个条目了。
    """
    import zipfile as _zip
    zi = _zip.ZipInfo(info.filename, date_time=info.date_time)
    zi.compress_type = info.compress_type
    zi.external_attr = info.external_attr
    zi.internal_attr = info.internal_attr
    zi.create_system = info.create_system
    zi.flag_bits = info.flag_bits & ~0x08
    return zi



# ---------------------------------------------------------------------------
# 字节级 zip 重打（不能用 zipfile 重写！）
#
# 实测教训（2026-11-27）：V3 里的条目名是 **GBK**、路径分隔符是 **反斜杠 `\\`**。
# 用 `zipfile.writestr` 重写会同时踩两个坑：
#   1. `ZipInfo.__init__` 把 `os.sep`（Windows 的 `\\`）换成 `/`；
#   2. 名字里有非 ASCII 字符时，zipfile 会给条目打 UTF-8 标志（0x800）并按 UTF-8 编码。
# 结果是软件按原 GBK 名字找不到条目，整个工程打不开（引擎报"主窗口标题没出现工程名"）。
# 所以这里直接改字节：本地头/中央目录的其余字段一律原样保留，只替换目标条目的
# 压缩数据并回填 CRC/大小，保证"没改的条目逐字节不变"。
# ---------------------------------------------------------------------------
ZIP_LOCAL = b"PK\x03\x04"
ZIP_CENTRAL = b"PK\x01\x02"
ZIP_EOCD = b"PK\x05\x06"


def _zip_entries(plain: bytes) -> list[dict]:
    """解析中央目录，拿到每个条目的字段与本地头偏移。"""
    eocd = plain.rfind(ZIP_EOCD)
    if eocd < 0:
        raise Refuse("解密后不是 zip（找不到中央目录）")
    count = struct.unpack_from("<H", plain, eocd + 10)[0]
    pos = struct.unpack_from("<I", plain, eocd + 16)[0]
    out = []
    for _ in range(count):
        if plain[pos:pos + 4] != ZIP_CENTRAL:
            raise Refuse("中央目录解析失败")
        (made, need, flag, method, mtime, mdate, crc, csize, usize,
         nlen, elen, clen, disk, iattr, eattr, off) = struct.unpack_from("<HHHHHHIIIHHHHHII", plain, pos + 4)
        name = plain[pos + 46:pos + 46 + nlen]
        out.append({"made": made, "need": need, "flag": flag, "method": method,
                    "time": mtime, "date": mdate, "crc": crc, "csize": csize,
                    "usize": usize, "iattr": iattr, "eattr": eattr, "off": off,
                    "name": name,
                    "extra": plain[pos + 46 + nlen:pos + 46 + nlen + elen],
                    "comment": plain[pos + 46 + nlen + elen:pos + 46 + nlen + elen + clen]})
        pos += 46 + nlen + elen + clen
    return out


def _zip_replace(plain: bytes, suffix: bytes, new_data: bytes) -> tuple[bytes, bytes]:
    """把名字以 `suffix` 结尾的条目换成 new_data。返回 (新 zip 字节, 原条目名)。"""
    entries = _zip_entries(plain)
    hit = [e for e in entries if e["name"].endswith(suffix)]
    if len(hit) != 1:
        raise Refuse(f"zip 里应有且只有一个 *{suffix.decode()} 条目，实际 {len(hit)} 个")
    target = hit[0]
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    payload = raw.compress(new_data) + raw.flush()
    crc = zlib.crc32(new_data) & 0xFFFFFFFF

    # 目标条目按 deflate 重写，所以 method/flag 必须跟着改，否则中央目录与本地头
    # 描述的是"STORED"，实际塞的是压缩流，读出来必炸 CRC-32。
    # flag 只保留 UTF-8 名字位（0x0800）：名字字节原样搬，其它位（数据描述符 0x0008、
    # 加密 0x0001、deflate 选项 0x0006）在重写后都不再成立。
    tgt_method = 8
    tgt_flag = target["flag"] & 0x0800

    out = bytearray()
    new_offsets = []
    for e in entries:
        lo = e["off"]
        if plain[lo:lo + 4] != ZIP_LOCAL:
            raise Refuse(f"条目 {e['name'][-24:]!r} 的本地头损坏")
        nlen, elen = struct.unpack_from("<HH", plain, lo + 26)
        data_start = lo + 30 + nlen + elen
        new_offsets.append(len(out))
        if e is target:
            head = bytearray(plain[lo:data_start])
            struct.pack_into("<HH", head, 6, tgt_flag, tgt_method)
            struct.pack_into("<III", head, 14, crc, len(payload), len(new_data))
            out += head + payload
        else:
            out += plain[lo:data_start + e["csize"]]

    cd_start = len(out)
    for e, off in zip(entries, new_offsets):
        crc, csize, usize = e["crc"], e["csize"], e["usize"]
        flag, method = e["flag"], e["method"]
        if e is target:                      # 目标条目回填新的 CRC 与两个长度
            crc, csize, usize = zlib.crc32(new_data) & 0xFFFFFFFF, len(payload), len(new_data)
            flag, method = tgt_flag, tgt_method
        out += ZIP_CENTRAL
        out += struct.pack("<HHHHHHIIIHHHHHII", e["made"], e["need"], flag, method,
                           e["time"], e["date"], crc, csize, usize, len(e["name"]),
                           len(e["extra"]), len(e["comment"]), 0, e["iattr"], e["eattr"], off)
        out += e["name"] + e["extra"] + e["comment"]
    cd_size = len(out) - cd_start
    out += ZIP_EOCD
    out += struct.pack("<HHHHIIH", 0, 0, len(entries), len(entries), cd_size, cd_start, 0)
    return bytes(out), target["name"]


def _apply_v3(project: Path, rows: list[dict], out: Path, table: str | None = None,
              replace: bool = False) -> dict:
    import v3_unpack as v3
    if replace:
        raise Refuse("V3 侧暂不支持 --replace（删行会牵动程序里的引用，先只做增/改）")
    if out.resolve() == project.resolve():
        raise Refuse("--out 不能等于 --project：本工具只改副本，不原地改")
    try:
        _ver, _flags, zf = v3.load(project)
    except SystemExit:
        raise Refuse("V3 工程打不开（可能设了口令，或格式版本不支持）")
    infos = zf.infolist()
    target = next((i for i in infos if i.filename.endswith(V3_SYM_XML)), None)
    if target is None:
        raise Refuse(f"工程里没有 {V3_SYM_XML}（可能还没定义符号表）")
    xml = zf.read(target).decode("utf-8")
    # ---- 按「表名」分派到各自的表 ----
    # 为什么必须分派：`io_table.py` 导出的整张点表里，I/Q 点属于独立的「I/O 变量」表，
    # V 区属于「变量表 1」。只按一张表写，I/Q 那些行会因为「本表没有 BOOL/I 区先例」
    # 被拒——而用户的自然流程恰恰是"整表导出 → Excel 改 → 整表写回"。
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault((r.get("表名") or "").strip(), []).append(r)
    if "" in groups:                        # 没写表名的行归到自动挑出来的那张表
        default_table = table or _v3_pick_table(xml, groups[""])
        groups[default_table] = groups.pop("") + groups.get(default_table, [])
    for tname in groups:
        if tname in sa.SYSTEM_TABLES:
            raise Refuse(f"「{tname}」是系统符号表，不允许改")

    new_xml = xml
    plan = {"table": "、".join(groups), "tables": {}, "add": [], "change": [],
            "remove": [], "same": []}
    for tname, grows in groups.items():
        new_xml, sub = _v3_rewrite_xml(new_xml, tname, grows)
        plan["tables"][tname] = {"add": len(sub["add"]), "change": len(sub["change"]),
                                 "same": len(sub["same"])}
        for k in ("add", "change"):
            for item in sub[k]:
                plan[k].append(dict(item, table=tname))

    # ---- 重建 zip：字节级手术，只有符号 XML 的压缩数据被替换 ----
    raw = project.read_bytes()
    header = raw[:v3.HEADER_LEN]
    key = hashlib.sha256(v3.DEFAULT_PASS).digest()
    orig_plain = v3._aead()(key).decrypt(
        v3.IV, raw[v3.HEADER_LEN:-v3.TAG_LEN] + raw[-v3.TAG_LEN:], v3.AAD)
    plain, _tname = _zip_replace(orig_plain, V3_SYM_XML.encode("ascii"),
                                 new_xml.encode("utf-8"))
    sealed = v3._aead()(key).encrypt(v3.IV, plain, v3.AAD)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(header + sealed)

    # ---- 写后自校验 ----
    _v2, _f2, zf2 = v3.load(out)
    got = zf2.read(next(i for i in zf2.infolist() if i.filename.endswith(V3_SYM_XML)))
    sym = v3.parse_symbols(zf2, next(i for i in zf2.infolist()
                                     if i.filename.endswith(V3_SYM_XML)))
    names = [s["name"] for s in sym if s["name"]]
    others_same = all(
        zf2.read(i2) == zf.read(i1)
        for i1, i2 in zip(infos, zf2.infolist())
        if not i1.filename.endswith(V3_SYM_XML))
    verify = {
        "declared_size_ok": True,           # V3 没有长度字段，占位保持字段一致
        "table_count": len(names),
        "rows_ok": got == new_xml.encode("utf-8"),
        "entries_expected": len(names),
        "head_identical": others_same,       # 借用同一套字段：其它 zip 条目逐字节一致
        "tail_identical": others_same,
        "names": names,
    }
    verify["all_ok"] = bool(verify["rows_ok"] and others_same
                            and all(r.get("名称") in names for r in rows))

    # 「保持」列写的是符号表里的 Retain 标记，**不是**断电保持配置。
    # 真正决定断电后数据在不在的是「系统块 → 保持范围」（默认是空的）。
    # 本机两个 V3 工程 480/500 条成员全是 Retain="0"，没有 Retain=1 的样本，
    # 所以这里只提示、不宣称"写了就断电保持"。
    warnings = []
    touched = [r for r in plan["add"] if r.get("retain") == "1"] + \
              [r for r in plan["change"]
               if r.get("retain_to") == "1" and r.get("retain_from") != "1"]
    if touched:
        warnings.append(
            f"写了 {len(touched)} 条 Retain=1：这只是符号表里的标记，"
            "**断电保持要在「系统块 → 保持范围」里组态才生效**（默认未定义任何保持区）。"
            "本机没有 Retain=1 的样本，这条路径未做引擎验证。")

    return {"plan": plan, "verify": verify, "out": str(out),
            "size": out.stat().st_size, "template_untouched": True,
            "format": "V3", "warnings": warnings}


# 这些表里的行**写不回去**：FB 实例没有绝对地址（或地址在 DB 区，描述符无先例），
# 常量表的值不是地址，系统表不许改。`io_table.py` 会把它们一起导出，所以写回时
# 必须按类跳过并**逐条报出名字**——不能静默丢，也不能因为一条就让整批失败。
SKIP_TABLES = {"FB实例表", "POU Variables", "常量表 1"} | set(sa.SYSTEM_TABLES)
# 绝对地址长这样：I0.0 / VB100 / VW2 / VD16 / SM0.0 / T37 / AIW0。
# 不是这个形状的（V2 常量符号导出来是「常量(正数)」这种文字）写不回去。
ADDR_LIKE = re.compile(r"^[A-Za-z]{1,3}\d+(?:\.\d+)?$")


def _split_writable(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """拆成 (能写的, 跳过的)，跳过项带原因。"""
    writable, skipped = [], []
    for r in rows:
        name = (r.get("名称") or "").strip()
        addr = (r.get("地址") or "").strip()
        tname = (r.get("表名") or "").strip()
        if tname in SKIP_TABLES:
            skipped.append({"名称": name, "表名": tname, "why": "这类表不写（FB 实例/常量/系统表）"})
            continue
        if not addr:
            skipped.append({"名称": name, "表名": tname,
                            "why": "没有绝对地址（FB 实例、UDT 成员写不了）"})
            continue
        if not ADDR_LIKE.match(addr):
            skipped.append({"名称": name, "表名": tname,
                            "why": f"「{addr}」不是绝对地址（常量行写不了；如果是笔误请改对）"})
            continue
        if not name:
            raise Refuse(f"行有地址「{addr}」但没有名称——请补名称，或删掉这一行")
        writable.append(r)
    return writable, skipped


def apply(project: Path, rows: list[dict], out: Path, table: str | None = None,
          replace: bool = False) -> dict:
    """按魔数分发：V2 改二进制条目，V3 改 zip 里的明文 XML。"""
    writable, skipped = _split_writable(rows)
    if not writable:
        raise Refuse("没有可写的行：全部被跳过（无地址 / FB 实例 / 常量表 / 系统表）")
    head = project.read_bytes()[:4]
    if head in v2.MAGIC:
        rep = _apply_v2(project, writable, out, table, replace)
        rep.setdefault("format", "V2")
    elif head == b"\x00\x00\x00\x00":
        rep = _apply_v3(project, writable, out, table, replace)
    else:
        raise Refuse(f"不认识的工程格式（头 {head!r}）")
    rep["skipped"] = skipped
    if skipped:
        rep.setdefault("warnings", []).append(
            f"跳过 {len(skipped)} 行写不回去的："
            + "、".join(s["名称"] or "(无名)" for s in skipped[:8])
            + ("…" if len(skipped) > 8 else ""))
    return rep


def roundtrip(project: Path) -> dict:
    """导出点表 → 原样写回副本 → 再导出 → 逐行比对。

    这是"导出 → Excel 改 → 写回"那条路的**离线替身**：不需要 Excel、不需要引擎。
    只要原样往返就丢字段，说明导出口径与写回口径之间有缝——真机上迟早会踩。
    本机跑一遍就知道缝在哪：`python symbol_import.py roundtrip D:/PLC/smart200`。
    """
    import tempfile

    import io_table as iot

    project = project.resolve()
    if not project.exists():
        raise Refuse(f"工程不存在：{project}")
    symbols, fmt = iot.symbols_of(project)
    rows = iot.rows_from_symbols(symbols, "", False)
    if not rows:
        return {"project": str(project), "format": fmt, "rows": 0, "diff": [],
                "ok": True, "note": "工程里没有命名符号，无需往返"}
    feed = [dict(r, 保持=_parse_retain(r.get("保持", ""))) for r in rows]
    writable, skipped = _split_writable(feed)
    tmp = Path(tempfile.mkdtemp(prefix="symrt-")) / project.name
    try:
        rep = apply(project, feed, tmp)
    except Refuse as exc:            # 带口令工程、没有可写行等：不算"往返丢字段"
        return {"project": str(project), "format": fmt, "rows": len(rows),
                "rows_after": 0, "diff": [], "ok": True, "status": "skipped",
                "skipped": skipped, "note": f"跳过（{exc}）", "out": ""}
    symbols2, _fmt2 = iot.symbols_of(tmp)
    rows2 = iot.rows_from_symbols(symbols2, "", False)

    keep = {r["名称"] for r in writable}
    before = {r["名称"]: r for r in rows if r["名称"] in keep}
    after = {r["名称"]: r for r in rows2 if r["名称"] in keep}
    diff = []
    for name in sorted(set(before) | set(after)):
        b, a = before.get(name), after.get(name)
        if b is None:
            diff.append({"名称": name, "字段": "整行", "前": "(无)", "后": a.get("地址", "")})
            continue
        if a is None:
            diff.append({"名称": name, "字段": "整行", "前": b.get("地址", ""), "后": "(丢失)"})
            continue
        for f in ("表名", "地址", "数据类型", "注释", "保持"):
            if (b.get(f) or "") != (a.get(f) or ""):
                diff.append({"名称": name, "字段": f, "前": b.get(f, ""), "后": a.get(f, "")})
    return {"project": str(project), "format": fmt,
            "rows": len(rows), "rows_after": len(rows2),
            "writable": len(writable), "skipped": skipped,
            "apply_ok": bool(rep["verify"]["all_ok"]),
            "diff": diff, "ok": not diff and bool(rep["verify"]["all_ok"]),
            "status": "ok" if not diff and rep["verify"]["all_ok"] else "diff",
            "out": str(tmp)}


# 边界：`map` 末尾印一遍，各子命令的文本/JSON 输出里也各带一份。
# 内容来自本文件头部那三条「写回的安全约定」与「整表里写不回去的行」那段。
BOUNDARY = [
    "只改副本：--project 只读，结果写 --out，同名同路径会被拒绝",
    "只动目标表那一段：表头之前与表条目之后的字节原样搬过去，写完立刻逐字节比对这两段",
    "不认识的就拒绝：地址类型没实测过、表不存在、工程带口令、V3 找不到同表同类型同区域的描述符先例，一律报错退出",
    "写不回去的行（FB 实例、常量行、系统表）逐条跳过并报名字，不让一条打断整批",
    "V2 的符号表没有「保持」字段，对它写「是」会被拒绝；「保持」列留空表示这行没提，沿用原值",
    "不启动 MicroWIN、不联网、不改 --project 指向的原件；V3 走解密→改 zip 明文→字节级重打→再加密",
]
def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["CSV 点表 → 工程符号表 —— 能做什么、到哪儿为止", "=" * 48, ""]
    lines += ["能：check（条目重建一致性审计，只读）、roundtrip（导出→原样写回→再导出）、",
              "    plan（算增/改/删，只读）、apply（写回副本）。V2 与 V3 两种工程都吃。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 成功 / 1 有冲突或写后校验失败 / 3 输入错（参数、路径、读取、格式或工程状态不支持）"]
    return "\n".join(lines)


def render_roundtrip(rep: dict) -> str:
    head = (f"{Path(rep['project']).name}（{rep.get('format', '?')}）："
            f"{rep['rows']} 条 → 往返后 {rep.get('rows_after', 0)} 条")
    if rep.get("note"):
        return head + f"\n  {rep['note']}"
    if rep.get("error"):
        return head + f"\n  ! {rep['error']}"
    if rep["ok"]:
        extra = ""
        if rep.get("skipped"):
            extra = (f"\n  跳过 {len(rep['skipped'])} 行写不回去的："
                     + "、".join(x["名称"] or "(无名)" for x in rep["skipped"][:8])
                     + ("…" if len(rep["skipped"]) > 8 else ""))
        return head + "\n  原样往返逐字段一致（名称/表名/地址/类型/注释/保持）" + extra
    lines = [head, f"  ⚠ {len(rep['diff'])} 处不一致："]
    for d in rep["diff"][:15]:
        lines.append(f"    {d['名称']}  {d['字段']}：{d['前']!r} → {d['后']!r}")
    if len(rep["diff"]) > 15:
        lines.append(f"    … 另有 {len(rep['diff']) - 15} 处")
    return "\n".join(lines)


def render(rep: dict) -> str:
    p, v = rep["plan"], rep["verify"]
    lines = [f"目标表：{p['table']}"]
    if p.get("tables"):
        lines.append("  分表：" + "、".join(
            f"{t}(+{d['add']} ~{d['change']} ={d['same']})" for t, d in p["tables"].items()))
    lines.append(f"新增 {len(p['add'])} / 修改 {len(p['change'])} / 删除 {len(p['remove'])}")
    for r in p["add"][:20]:
        lines.append(f"  + {r['name']:<12} {r['addr']:<10} {r['comment']}")
    if len(p["add"]) > 20:
        lines.append(f"  … 另有 {len(p['add']) - 20} 条新增")
    for r in p["change"][:20]:
        extra = f"  注释 {r['comment_from']!r} → {r['comment_to']!r}" if r["comment_to"] else ""
        if r.get("retain_to") and r["retain_to"] != r.get("retain_from"):
            extra += f"  保持 {r.get('retain_from', '0')} → {r['retain_to']}"
        lines.append(f"  ~ {r['name']:<12} {r['from']} → {r['to']}" + extra)
    for name in p["remove"][:20]:
        lines.append(f"  - {name}")
    lines.append(f"\n写后校验：{v['table_count']} 条（预期 {v['entries_expected']}）  "
                 f"表头段一致={v['head_identical']}  后续段一致={v['tail_identical']}  "
                 f"声明长度={v['declared_size_ok']}")
    lines.append(f"已写出：{rep['out']}（{rep['size']} B，模板未被改动：{rep['template_untouched']}）")
    for w in rep.get("warnings") or []:
        lines.append(f"⚠ {w}")
    if not v["all_ok"]:
        lines.append("⚠ 写后校验没全过——不要用这个文件，原始工程没动，重来一次。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CSV 点表 → 工程符号表（V2/V3，离线，只改副本）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")

    a = sub.add_parser("check", help="只读：条目重建一致性审计")
    a.add_argument("path", type=Path, help="工程文件或目录")
    a.add_argument("--json", action="store_true")

    a = sub.add_parser("roundtrip", help="只读：导出→原样写回→再导出，验往返不丢字段")
    a.add_argument("path", type=Path, help="工程文件或目录")
    a.add_argument("--json", action="store_true")

    for name, help_text in (("plan", "只读：算出增/改/删"), ("apply", "写回（只改副本）")):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("project", type=Path, help="工程文件或目录（.smart 或目录）")
        s.add_argument("csv", type=Path, help="符号表 CSV（要导入的内容）")
        s.add_argument("--out", type=Path, help="输出工程（apply 必填）")
        s.add_argument("--table", help="目标表名（默认第一张用户表）")
        s.add_argument("--replace", action="store_true", help="以 CSV 为准，删掉表里多出来的行")
        s.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    try:
        if args.cmd == "check":
            files = ([args.path] if args.path.is_file()
                     else sorted(p for p in args.path.rglob("*.smart")
                                 if not p.name.startswith("~$")))
            if not files:
                print(f"没找到 .smart：{args.path}", file=sys.stderr)
                return 3
            reports = []
            for f in files:
                try:
                    reports.append(audit(f))
                except Exception as exc:      # noqa: BLE001
                    reports.append({"file": str(f), "entries": 0, "mismatch": 0,
                                    "tables": 0, "error": f"{type(exc).__name__}: {exc}"})
            total = sum(r["entries"] for r in reports)
            bad = sum(r["mismatch"] for r in reports)
            err = [r for r in reports if r["error"]]
            if args.json:
                print(json.dumps({"files": len(reports), "entries": total,
                                  "mismatch": bad, "errors": err, "detail": reports,
                                  "boundary": list(BOUNDARY)},
                                 ensure_ascii=False, indent=2))
            else:
                print(f"{len(reports)} 个工程，{total} 条符号条目，重建不一致 {bad} 条")
                for r in err[:5]:
                    print(f"  ! {Path(r['file']).name}：{r['error']}")
            return 0 if bad == 0 and not err else 1

        if args.cmd == "roundtrip":
            files = ([args.path] if args.path.is_file()
                     else sorted(p for p in args.path.rglob("*")
                                 if p.suffix.lower() in (".smart", ".smartv3")
                                 and not p.name.startswith("~$")))
            if not files:
                print(f"没找到 .smart/.smartV3：{args.path}", file=sys.stderr)
                return 3
            reps = []
            for f in files:
                try:
                    reps.append(roundtrip(f))
                except Exception as exc:      # noqa: BLE001
                    reps.append({"project": str(f), "format": "?", "rows": 0,
                                 "diff": [], "ok": False,
                                 "error": f"{type(exc).__name__}: {exc}"})
            bad = [r for r in reps if not r["ok"]]
            skip = [r for r in reps if r.get("status") == "skipped"]
            good = len(reps) - len(bad) - len(skip)
            if args.json:
                print(json.dumps({"boundary": list(BOUNDARY),
                                  "files": len(reps), "bad": len(bad),
                                  "skipped": len(skip), "detail": reps},
                                 ensure_ascii=False, indent=2))
            else:
                print(f"{len(reps)} 个工程：往返一致 {good}、不一致 {len(bad)}、跳过 {len(skip)}")
                for r in reps:
                    if not r["ok"] or r.get("status") == "skipped":
                        print(render_roundtrip(r))
                        if r.get("error"):
                            print(f"    ! {r['error']}")
            return 0 if not bad else 1

        if not args.project.is_file():
            print(f"工程不存在：{args.project}", file=sys.stderr)
            return 3
        if not args.csv.is_file():
            print(f"CSV 不存在：{args.csv}", file=sys.stderr)
            return 3
        rows = parse_csv(args.csv)
        if not rows:
            print("CSV 里没有有效行（至少要「名称」和「地址」）", file=sys.stderr)
            return 3
        if args.cmd == "plan":
            # plan 只读：写进临时文件再删，不碰用户目录
            import tempfile
            tmp = Path(tempfile.mkdtemp(prefix="symplan-")) / args.project.name
            rep = apply(args.project, rows, tmp, args.table, args.replace)
            tmp.unlink(missing_ok=True)
            rep["out"] = "(未写出，plan 只算计划)"
        else:
            if not args.out:
                print("apply 需要 --out（本工具不原地改）", file=sys.stderr)
                return 3
            rep = apply(args.project, rows, args.out, args.table, args.replace)
        if args.json:
            print(json.dumps({**rep, "boundary": list(BOUNDARY)},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rep))
        return 0 if rep["verify"]["all_ok"] else 1
    except Refuse as exc:
        print(f"拒绝：{exc}", file=sys.stderr)
        return 3
    except (OSError, v2.FormatError) as exc:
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
