#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2_unpack.py — V2 `.smart` 工程离线只读解包（不启动软件、不联网、不连 PLC）。

为什么单独做：本机 `D:/PLC/smart200/` 的 149 个工程里有 **147 个是 V2 `.smart`**，
而 `v3_unpack.py` 只认 `.smartV3`。现场老天车程序全是 V2，以前想看一眼符号表
就得开一次 MicroWIN（一次 4～20 秒，还弹窗）。V2 其实根本不用开软件。

格式依据公开逆向文档（wpyoga/s7-200-smart-project-file 的 V2.x / Symbol Table /
Program Block 三篇），并在本机 147 个真实工程上逐项实测：

  · 文件头：4 B 魔数 `SH3\\0` + 12 B 版本串(R02.04.00.00) + 26 B 空
           + 2 B 盐 + 64 B SHA-512 口令哈希 + 4 B 解压后长度
  · 0x70 处是标准 zlib 流（`78 9c`），解压即得结构化明文
  · 解压体开头：1 B 编辑器版本 + 8 B 编码版本 + 1 B 03
           + 4 B Modbus 站号 + 4 B 上次连接的 IP + 1 B 空
           + 软件版本串 + 工程名 + 视图模式
  · 符号表段：`06 <表数>` 起头，每张表 `08 B8 0B` 起头，表内条目变长
  · 程序块：`08 <E8|E9|EA|EB> 03` 起头，块名按 GBK 长度前缀存

能离线拿到什么（147/147 实测成功）：
  ✅ 工程版本串、编辑器版本、软件版本、工程内部名、上次连接 IP
  ✅ 用户程序块清单（OB/SBR/INT/FB 的类型、序号、名字）
  ✅ 符号表全部条目：名称、地址、数据类型、注释
  ✅ 系统符号表（Always_On/SM0.0 等 279 条，用于校验地址解析正确性）
  ❌ 逐网络指令逻辑（cell 记录字段布局未逆向完，强行输出等于编造）
  ❌ 库子程序（MBUS_CTRL/IPAddr1 等）的块体——工程里只存引用，块体在指令库里，
     所以本工具的块数可能少于引擎导出 AWL 的块数，这不是解析 bug

边界：只读，不写、不改、不重打包；不猜口令。V2 的口令只挡"软件打开"，
      zlib 流本身不加密，所以口令保护的工程**也能**离线读（会明确提示）。
     WORD/INT 与 DWORD/DINT/REAL 在符号表里靠尺寸区分，离线无法进一步细分。

用法：
  python v2_unpack.py info    "工程.smart"
  python v2_unpack.py blocks  "工程.smart" [--json]
  python v2_unpack.py symbols "工程.smart" [--table 表格] [--json]
  python v2_unpack.py list    "工程.smart"
  python v2_unpack.py extract "工程.smart" --out body.bin [--force]

退出码：0 成功；2 参数/格式错误。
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
import re
import struct
import sys
import zlib
from pathlib import Path

MAGIC = {
    b"SH3\x00": "R02.04.00.00",
    b"DEM\x00": "R01.00.00.00",
    b"GJK\x00": "R04.00（经典 S7-200）",
}
ZLIB_HINT = b"\x78\x9c"

# POU 类型码 → 助记前缀
POU_TYPE = {0x03E8: "OB", 0x03E9: "SBR", 0x03EA: "INT", 0x03EB: "FB"}
# 存储区第二字节 → 区域前缀
AREA = {0x01: "I", 0x02: "Q", 0x04: "AI", 0x08: "AQ", 0x10: "V", 0x20: "M", 0x40: "T", 0x80: "C"}
# 存储区 0x00 时由"区域子码"细分
SUB = {0x0001: "HC", 0x0002: "SM", 0x0004: "S", 0x0010: "AC", 0x0800: "POU"}
# 尺寸码 → 类型名
SIZE = {0x01: "BOOL", 0x02: "BYTE", 0x04: "WORD", 0x08: "DWORD", 0x10: "STRING"}
SIZE_SUF = {0x02: "B", 0x04: "W", 0x08: "D", 0x10: "S"}
# 符号表条目第 4 个标志字节 → 常量种类
CPU_RE = re.compile(rb"CPU\s*(?:ST|SR|CR)\s*\d{2}")
CONST_KIND = {0x01: "正数", 0x02: "负数", 0x04: "十六进制", 0x05: "二进制",
              0x06: "ASCII", 0x07: "实数", 0x08: "字符串"}


class FormatError(Exception):
    """不是 V2 工程或结构不符。"""


def _u16(buf: bytes, pos: int) -> int:
    return struct.unpack_from("<H", buf, pos)[0]


def _u32(buf: bytes, pos: int) -> int:
    return struct.unpack_from("<I", buf, pos)[0]


def _str(buf: bytes, pos: int) -> tuple[str, int]:
    """读 u16 长度前缀 + GBK 内容。"""
    if pos + 2 > len(buf):
        raise FormatError("字符串长度越界")
    n = _u16(buf, pos)
    end = pos + 2 + n
    if end > len(buf):
        raise FormatError("字符串内容越界")
    return buf[pos + 2:end].decode("gbk", "replace"), end


def load(project: Path) -> tuple[dict, bytes]:
    """解包成 (元数据, 解压后的明文 body)。非 V2 抛 FormatError。"""
    raw = project.read_bytes()
    magic = raw[:4]
    if magic not in MAGIC:
        hint = ""
        if magic[:1] == b"\x00":
            hint = "（首字节为 0x00，疑似 V3 `.smartV3`，请用 v3_unpack.py）"
        raise FormatError(f"不是 V2 工程：魔数为 {magic!r}{hint}")
    version = raw[4:16].rstrip(b"\x00").decode("ascii", "replace")

    # R02 用 64 B SHA-512 口令哈希；R01 用 20 B。两者 zlib 起点不同，按魔数判。
    hash_len = 64 if magic == b"SH3\x00" else 20
    salt_pos = 4 + 12 + 26
    salt = raw[salt_pos:salt_pos + 2]
    digest = raw[salt_pos + 2:salt_pos + 2 + hash_len]
    locked = salt != b"\x00\x00" and digest.strip(b"\x00") != b""

    off = raw.find(ZLIB_HINT, salt_pos)
    if off < 0:
        raise FormatError("找不到 zlib 流（文件可能截断或不是工程文件）")
    declared = None
    size_pos = salt_pos + 2 + hash_len
    if size_pos + 4 <= len(raw):
        declared = _u32(raw, size_pos)
    try:
        body = zlib.decompressobj().decompress(raw[off:])
    except zlib.error as exc:
        raise FormatError(f"zlib 解压失败：{exc}") from exc
    if not body:
        raise FormatError("zlib 解压结果为空")

    meta = {
        "magic": magic.decode("latin-1"),
        "version": version,
        "salt": salt.hex(),
        "password_protected": locked,
        "file_size": len(raw),
        "zlib_offset": off,
        "declared_size": declared,
        "body_size": len(body),
    }
    try:
        meta["preamble"] = _parse_preamble(body)
    except (FormatError, struct.error, UnicodeDecodeError):
        meta["preamble"] = None
    try:
        meta["cpu"] = _parse_cpu(body)
    except (FormatError, struct.error, UnicodeDecodeError):
        meta["cpu"] = {}
    return meta, body


def _parse_preamble(body: bytes) -> dict:
    """解压体开头：编辑器版本 / 编码版本 / 软件版本串 / 工程名 / 视图模式。"""
    pos = 0
    editor = body[pos]
    pos += 1
    enc = body[pos:pos + 8]
    pos += 8
    pos += 1                                    # 1 B: 03
    station = _u32(body, pos)
    ip = ".".join(str(b) for b in body[pos + 4:pos + 8])
    pos += 8
    pos += 1                                    # 1 B 空
    software, pos = _str(body, pos)
    pos += 1                                    # 1 B 空
    name, pos = _str(body, pos)
    pos += 1                                    # 1 B 空
    view = {0: "LAD", 1: "STL", 2: "FBD"}.get(body[pos], str(body[pos]))
    enc_parts = [_u16(enc, i) for i in range(0, 8, 2)]
    return {
        "editor_version": editor,
        "encoded_version": "%04d.%04d.%04d.%04d" % tuple(enc_parts),
        "software_version": software,
        "project_name": name,
        "view_mode": view,
        "last_station": station,
        "last_ip": ip,
    }


def _parse_cpu(body: bytes) -> dict:
    """取工程里配置的 CPU 型号与 CPU 固件版本。

    记录形态：`[u16 长度][型号][0x00][u16 长度][固件串 Vxx.xx.xx_..]`。
    注意这是**工程里配的型号**，不是从 PLC 读回来的——两者可能不一致
    （上游遇到过工程配 ST20、实际硬件 ST32 的现场件）。
    """
    out: dict = {}
    m = CPU_RE.search(body)
    if not m:
        return out
    out["cpu_model"] = m.group(0).decode("ascii")
    end = m.end()
    for skip in (0, 1, 2):
        pos = end + skip
        if pos + 2 > len(body):
            break
        n = _u16(body, pos)
        if not (8 <= n <= 40) or pos + 2 + n > len(body):
            continue
        try:
            cand = body[pos + 2:pos + 2 + n].decode("ascii")
        except UnicodeDecodeError:
            continue
        if cand.startswith("V") and cand.count(".") >= 3:
            out["cpu_firmware"] = cand
            break
    return out


def _find_tables(body: bytes) -> list[dict]:
    """定位符号表。锚点 `08 B8 0B` + 结构校验（18 个 0 + FFFFFFFF + 条目数）。"""
    out: list[dict] = []
    n = len(body)
    # 表头固定 31 字节 + 表名（最长 64）+ 42 字节尾部，尾部不足的区间不扫
    for i in range(max(0, n - 34)):
        if body[i] != 0x08 or body[i + 1] != 0xB8 or body[i + 2] != 0x0B:
            continue
        if body[i + 3:i + 5] != b"\x00\x00":
            continue
        index = _u16(body, i + 5)
        if _u16(body, i + 7) != 0x0001:          # 表类型：独立符号表
            continue
        k = i + 3 + 6 + 22
        if body[k:k + 2] != b"\x02\x00":
            continue
        try:
            name, p = _str(body, k + 2)
        except FormatError:
            continue
        if not name or len(name) > 64:
            continue
        if body[p:p + 18] != b"\x00" * 18 or body[p + 18:p + 22] != b"\xff" * 4:
            continue
        if p + 24 > n:
            continue
        count = _u16(body, p + 22)
        out.append({"offset": i, "name": name, "index": index,
                    "count": count, "entries_at": p + 24})
    return out


# 尺寸码 0x40 在格式里表示"无效存储地址"（软件允许存非法地址，如 VD75999）
SIZE_INVALID = 0x40
MARK_INVALID = "(无效地址)"
MARK_UNKNOWN = "(未知地址)"


def _fmt_addr(area: int, sub: int, size: int, offset: int) -> str:
    if size == SIZE_INVALID:
        return MARK_INVALID
    pre = SUB.get(sub) or AREA.get(area) or ""
    if not pre:
        return MARK_UNKNOWN
    if pre == "POU":
        return "POU"
    if pre in ("T", "C"):
        return f"{pre}{offset}"
    if pre in ("HC", "AC"):
        return f"{pre}{offset}"
    if pre == "AI":
        return f"AIW{offset}"
    if pre == "AQ":
        return f"AQW{offset}"
    if size == 0x01:
        return f"{pre}{offset // 8}.{offset % 8}"
    return f"{pre}{SIZE_SUF.get(size, '')}{offset}"


def _parse_entries(body: bytes, pos: int, count: int) -> tuple[list[dict], str]:
    """解析一张独立符号表的全部条目。返回 (行, 失败原因)。"""
    rows: list[dict] = []
    for n in range(count):
        if pos + 10 > len(body):
            return rows, "越界"
        index, marker = struct.unpack_from("<HH", body, pos)
        if index != n or marker != 0x0002:
            return rows, f"第 {n} 条索引不符（{index}/{marker:#06x}）"
        pos += 4
        name, pos = _str(body, pos)
        kind = body[pos + 1]
        val_kind = body[pos + 3]
        pos += 4
        size, area = body[pos], body[pos + 1]
        pos += 2
        addr = ""
        if kind == 0x01:                          # 内存地址
            sub = _u16(body, pos)
            pos += 2 + 1                          # 区域子码 + 1 B 空
            offset = _u32(body, pos)
            pos += 4 + 4                          # 偏移 + 4 B 空
            pos += 4 + 1                          # 存储区描述 + 1 B 空
            addr = _fmt_addr(area, sub, size, offset)
        elif kind == 0x00:                        # 常量
            pos += 4                              # 常量值
            if val_kind == 0x08:                  # 字符串常量另有长度前缀
                pos += 1 + body[pos]
            pos += 4 + 4 + 1
            addr = f"常量({CONST_KIND.get(val_kind, val_kind)})"
        elif kind == 0x03:                        # 空行/无地址
            pos += 4 + 1
        else:
            return rows, f"第 {n} 条种类未知（{kind:#04x}）"
        comment, pos = _str(body, pos)
        if body[pos:pos + 2] != b"\x02\x00":
            return rows, f"第 {n} 条分隔符不符"
        pos += 2
        _bad, pos = _str(body, pos)               # 地址列里残留的非法文本
        flags = _u16(body, pos)
        pos += 2
        rows.append({"name": name, "addr": addr, "size": size, "area": area,
                     "kind": kind, "comment": comment, "flags": flags})
    return rows, "ok"


def parse_tables(body: bytes) -> list[dict]:
    """解析全部独立符号表。解析失败的表的 rows 为空且带 error。"""
    tables = []
    for t in _find_tables(body):
        rows, why = _parse_entries(body, t["entries_at"], t["count"])
        tables.append({"name": t["name"], "index": t["index"],
                       "count": t["count"], "rows": rows, "error": None if why == "ok" else why})
    return tables


def parse_blocks(body: bytes) -> list[dict]:
    """用户程序块清单。库子程序的块体不在工程文件里，故不在此列。

    除 type/index/name 外还给两个几何量：
      · `offset`：块头在解压体里的字节偏移
      · `span`：该块在解压体里占用的字节跨度（到下一个块头为止；最后一个块到符号表段为止）

    `span` 是**尺寸代理**，不是指令条数，也不是官方长度字段——本机 147/147 工程验证
    符号表段（`06 <u16>` 开头）恒在程序块之后，所以最后一个块也能定上界。
    用途：对比同一题目的两版工程时，`span` 变了就说明该块内容被改过（跨度相同不代表内容相同）。
    """
    out: list[dict] = []
    seen: set[tuple[int, int]] = set()
    n = len(body)
    # 块头固定 35 字节（含块名长度前缀），尾部不足的区间不扫，避免越界读
    for i in range(max(0, n - 34)):
        if body[i] != 0x08:
            continue
        pou_type = _u16(body, i + 1)
        if pou_type not in POU_TYPE:
            continue
        if body[i + 3:i + 5] != b"\x00\x00":
            continue
        index = _u16(body, i + 5)
        if body[i + 7:i + 11] != b"\x01\x00\x00\x00":
            continue
        if body[i + 11:i + 27] != b"\x00" * 16:
            continue
        if body[i + 31:i + 33] != b"\x0d\x00":
            continue
        try:
            name, _ = _str(body, i + 33)
        except FormatError:
            continue
        if not name or len(name) > 64:
            continue
        key = (pou_type, index)
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": POU_TYPE[pou_type], "index": index, "name": name, "offset": i})

    out.sort(key=lambda b: b["offset"])
    end_of_blocks = _symbol_section(body)
    for k, b in enumerate(out):
        stop = out[k + 1]["offset"] if k + 1 < len(out) else end_of_blocks
        b["span"] = stop - b["offset"] if stop and stop > b["offset"] else None
    out.sort(key=lambda b: (list(POU_TYPE.values()).index(b["type"]), b["index"]))
    return out


def _symbol_section(body: bytes) -> int | None:
    """符号表段的起点（`06 <u16 表数>` 的 `06`）。找不到返回 None。"""
    n = len(body)
    for i in range(3, max(0, n - 34)):
        if body[i] == 0x08 and body[i + 1:i + 3] == b"\xb8\x0b" and body[i - 3] == 0x06:
            return i - 3
    return None


def _type_of(row: dict) -> str:
    area = row["area"]
    if area == 0x40:
        return "TIMER"
    if area == 0x80:
        return "COUNTER"
    return SIZE.get(row["size"], "")


def parse_symbols(body: bytes) -> list[dict[str, str]]:
    """拍平成与 v3_unpack.parse_symbols 一致的字段，供 io_table 复用。"""
    rows: list[dict[str, str]] = []
    for table in parse_tables(body):
        for r in table["rows"]:
            rows.append({
                "table": table["name"],
                "name": r["name"],
                "addr": r["addr"],
                "type": _type_of(r),
                "comment": r["comment"],
                "retain": "",                        # V2 独立符号表不带保持标志
                "flags": "%04x" % r["flags"],
            })
    return rows


def cmd_info(project: Path) -> int:
    meta, body = load(project)
    print(f"工程：{project.name}（{meta['file_size']} B）")
    print(f"  版本串：{meta['version']}    魔数：{meta['magic']!r}")
    if meta.get("preamble"):
        pre = meta["preamble"]
        print(f"  编辑器版本：{pre['editor_version']}（1c=28 对应 Micro/WIN SMART V2.8）")
        print(f"  编码版本：{pre['encoded_version']}")
        print(f"  保存用软件版本：{pre['software_version']}")
        print(f"  工程内部名：{pre['project_name']}（可与文件名不同，另存改名后不同步）")
        print(f"  视图模式：{pre['view_mode']}    上次连接：{pre['last_ip']} 站号 {pre['last_station']}")
    else:
        print("  前导段解析失败（版本可能过老），块与符号表仍可读")
    cpu = meta.get("cpu") or {}
    if cpu.get("cpu_model"):
        print(f"  CPU 型号：{cpu['cpu_model']}（工程里配的，不是从 PLC 读回的）")
    if cpu.get("cpu_firmware"):
        print(f"  CPU 固件：{cpu['cpu_firmware']}")
    print(f"  zlib 偏移：0x{meta['zlib_offset']:x}    解压后：{meta['body_size']} B")
    if meta["password_protected"]:
        print("  口令保护：是（但 zlib 流本身不加密，离线仍可读）")
    blocks = parse_blocks(body)
    print(f"  用户程序块（{len(blocks)}）：" + (", ".join(b["name"] for b in blocks) or "无"))
    tables = parse_tables(body)
    named = sum(1 for t in tables for r in t["rows"] if r["name"])
    print(f"  符号表：{len(tables)} 张，命名变量 {named} 个")
    for t in tables:
        note = f"（解析失败：{t['error']}）" if t["error"] else ""
        print(f"    [{t['name']}] {t['count']} 行{note}")
    print("  说明：离线只能读符号表与块清单，块内指令逻辑需引擎导出 AWL；"
          "库子程序块体不在工程文件里。")
    return 0


def cmd_blocks(project: Path, as_json: bool) -> int:
    _, body = load(project)
    blocks = parse_blocks(body)
    if as_json:
        print(json.dumps(blocks, ensure_ascii=False, indent=2))
        return 0
    if not blocks:
        print("没有找到用户程序块", file=sys.stderr)
        return 2
    for b in blocks:
        print(f"  {b['type']:<4} {b['index']:<3} {b['name']}")
    print(f"\n合计 {len(blocks)} 个用户程序块")
    return 0


def cmd_symbols(project: Path, table: str | None, as_json: bool) -> int:
    _, body = load(project)
    tables = parse_tables(body)
    if not tables:
        print("没有找到符号表段", file=sys.stderr)
        return 2
    rows = [r for r in parse_symbols(body) if r["name"]]
    if table:
        rows = [r for r in rows if table in r["table"]]
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    cur = None
    for r in rows:
        if r["table"] != cur:
            cur = r["table"]
            print(f"\n[{cur}]")
        extra = f"  ; {r['comment']}" if r["comment"] else ""
        print(f"  {r['name']:<18} {r['addr']:<12} {r['type']:<10}{extra}")
    print(f"\n合计 {len(rows)} 个命名变量")
    for t in tables:
        if t["error"]:
            print(f"注意：[{t['name']}] 解析中断：{t['error']}", file=sys.stderr)
    return 0


def cmd_list(project: Path) -> int:
    meta, body = load(project)
    print(f"# {project.name}  {meta['version']}  解压 {len(body)} B")
    print("\n[程序块]")
    for b in parse_blocks(body):
        print(f"  {b['type']:<4} {b['index']:<3} {b['name']}")
    for t in parse_tables(body):
        print(f"\n[符号表 {t['name']}] {t['count']} 行" + (f"（{t['error']}）" if t["error"] else ""))
        for r in t["rows"]:
            if r["name"]:
                print(f"  {r['name']:<18} {r['addr']:<12} {_type_of(r)}")
    return 0


def cmd_extract(project: Path, out: Path, force: bool) -> int:
    meta, body = load(project)
    if out.exists() and not force:
        print(f"目标已存在：{out}（确认覆盖加 --force）", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(body)
    print(f"已写出解压后的 body：{out}（{len(body)} B，来自 zlib@0x{meta['zlib_offset']:x}）")
    print("提示：这是结构化二进制，不是 AWL 文本；逐网络指令布局尚未逆向。")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="V2 .smart 离线只读解包")
    ap.add_argument("cmd", choices=["info", "blocks", "symbols", "list", "extract"], help="动作：info / blocks / symbols / list / extract")
    ap.add_argument("project", type=Path, help=".smart 工程文件（V2.x）")
    ap.add_argument("--out", type=Path, help="extract 的输出文件")
    ap.add_argument("--force", action="store_true", help="允许覆盖已有文件")
    ap.add_argument("--table", help="symbols 只看指定表名（子串匹配）")
    ap.add_argument("--json", action="store_true", help="blocks/symbols 输出 JSON")
    args = ap.parse_args(argv)

    if not args.project.is_file():
        print(f"工程不存在：{args.project}", file=sys.stderr)
        return 2
    try:
        if args.cmd == "info":
            return cmd_info(args.project)
        if args.cmd == "blocks":
            return cmd_blocks(args.project, args.json)
        if args.cmd == "symbols":
            return cmd_symbols(args.project, args.table, args.json)
        if args.cmd == "list":
            return cmd_list(args.project)
        if not args.out:
            print("extract 需要 --out 文件路径", file=sys.stderr)
            return 2
        return cmd_extract(args.project, args.out, args.force)
    except FormatError as exc:
        print(f"格式错误：{exc}", file=sys.stderr)
        return 2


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
