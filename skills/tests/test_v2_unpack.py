#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_v2_unpack.py — V2 `.smart` 离线解包的回归（自己造夹具，不碰真实工程）。

为什么不拿真工程当夹具：真实工程在 `D:/PLC/smart200/`，换机器就没了；
回归门禁必须能在任何机器上跑。所以这里按格式文档手工拼一个最小 V2 工程，
顺便把字段布局"写成代码"，以后谁改解析器，这里会立刻响。

验的是最容易写错的几处：
  1. 魔数/版本串识别，V3 文件要被明确拒绝而不是瞎解析；
  2. 前导段（编辑器版本/软件版本/工程内部名/上次 IP）；
  3. 口令标志：盐非 0 且哈希非 0 才算保护；
  4. 符号表变长条目的三种形态（内存地址 / 常量 / 空行）都要能连续走完；
  5. 地址拼装：位地址 I0.7、字地址 VW100、定时器 T3、系统位 SM0.0；
  6. 空名条目不出现在点表里；系统符号表默认被排除。

用法：python tests/test_v2_unpack.py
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


import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import io_table  # noqa: E402
import v2_unpack as v2  # noqa: E402


def gbk(text: str) -> bytes:
    """u16 长度前缀 + GBK 内容。"""
    raw = text.encode("gbk")
    return struct.pack("<H", len(raw)) + raw


def mem_entry(index: int, name: str, area: int, size: int, offset: int,
              sub: int = 0, comment: str = "") -> bytes:
    """内存地址型条目（kind=01）。"""
    out = struct.pack("<HH", index, 0x0002) + gbk(name)
    out += bytes([0x00, 0x01, 0x02, 0x00])          # 位域：内存地址
    out += bytes([size, area])
    out += struct.pack("<H", sub) + b"\x00"         # 区域子码 + 1 B 空
    out += struct.pack("<I", offset) + b"\x00" * 4  # 偏移 + 4 B 空
    out += struct.pack("<HH", 0x0002, 0x6000) + b"\x00"
    out += gbk(comment) + b"\x02\x00" + gbk("")
    return out + struct.pack("<H", 0x0000)


def const_entry(index: int, name: str, value: int, comment: str = "") -> bytes:
    """常量型条目（kind=00）。"""
    out = struct.pack("<HH", index, 0x0002) + gbk(name)
    out += bytes([0x00, 0x00, 0x01, 0x01])          # 位域：正数常量
    out += bytes([0x04, 0x01])                      # 2 字节 + 常量区
    out += struct.pack("<I", value) + b"\x00" * 4
    out += struct.pack("<HH", 0x0098, 0x0000) + b"\x00"
    out += gbk(comment) + b"\x02\x00" + gbk("")
    return out + struct.pack("<H", 0x0000)


def empty_entry(index: int) -> bytes:
    """空行（kind=03），末尾标志 2A 00 = 只有注释。"""
    out = struct.pack("<HH", index, 0x0002) + gbk("")
    out += bytes([0x00, 0x03, 0x00, 0x00, 0x00, 0x00])
    out += b"\x00" * 5
    out += gbk("") + b"\x02\x00" + gbk("")
    return out + struct.pack("<H", 0x002A)


def symbol_table(name: str, index: int, entries: list[bytes]) -> bytes:
    out = bytes([0x08]) + b"\xb8\x0b" + b"\x00\x00"
    out += struct.pack("<H", index) + b"\x01\x00"
    out += b"\x00" * 22
    out += b"\x02\x00" + gbk(name)
    out += b"\x00" * 18 + b"\xff" * 4
    out += struct.pack("<H", len(entries))
    return out + b"".join(entries)


def pou(pou_type: int, index: int, name: str) -> bytes:
    out = bytes([0x08]) + struct.pack("<H", pou_type) + b"\x00\x00"
    out += struct.pack("<H", index) + b"\x01\x00\x00\x00"
    out += b"\x00" * 16
    out += b"\x01\x00\x00\x00" + b"\x0d\x00"
    return out + gbk(name)


def build_body(pad: int = 0) -> bytes:
    """`pad` 是塞在 MAIN 块后面的填充字节数，用来制造"块体尺寸变了"的场景。

    注意顺序：真实工程里**程序块在前、符号表段在后**（本机 147/147 如此），
    夹具也照这个顺序拼，否则 `parse_blocks` 的 span 上界逻辑测不到。
    """
    body = bytes([0x1C])                            # 编辑器版本 28 = V2.8
    body += struct.pack("<HHHH", 208, 201, 102, 1)  # 编码版本
    body += b"\x03"
    body += struct.pack("<I", 2) + bytes([192, 168, 0, 1]) + b"\x00"
    body += gbk("V02.08.02.01_00.03.00.01") + b"\x00"
    body += gbk("夹具工程") + b"\x00"
    body += b"\x00" + b"\x00" * 3                   # 视图模式 LAD + 3 B 空

    body += pou(0x03E8, 0, "MAIN") + b"\x00" * pad
    body += pou(0x03E9, 0, "SBR_0")

    body += b"\x06" + struct.pack("<H", 2)          # 符号表段：2 张表
    body += symbol_table("表格 1", 0, [
        mem_entry(0, "启动", 0x01, 0x01, 0),        # I0.0
        mem_entry(1, "急停", 0x01, 0x01, 7),        # I0.7
        mem_entry(2, "计数", 0x10, 0x04, 100),      # VW100
        const_entry(3, "上限", 500),                # 常量
        empty_entry(4),
    ])
    body += symbol_table("系统符号", 1, [
        mem_entry(0, "Always_On", 0x00, 0x01, 0, sub=0x0002, comment="始终接通"),  # SM0.0
        mem_entry(1, "T37", 0x40, 0x01, 37),        # T37
    ])
    return body


def build_project(path: Path, locked: bool = False, pad: int = 0) -> Path:
    body = build_body(pad)
    salt = b"\x12\x34" if locked else b"\x00\x00"
    digest = b"\x5a" * 64 if locked else b"\x00" * 64
    raw = b"SH3\x00" + b"R02.04.00.00" + b"\x00" * 26
    raw += salt + digest + struct.pack("<I", len(body))
    raw += zlib.compress(body, 6)
    path.write_bytes(raw)
    return path


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="v2fix-"))
    proj = build_project(tmp / "夹具工程.smart")
    meta, body = v2.load(proj)

    check("魔数识别为 SH3", meta["magic"] == "SH3\x00", repr(meta["magic"]))
    check("版本串 R02.04.00.00", meta["version"] == "R02.04.00.00", meta["version"])
    check("zlib 起点 0x70", meta["zlib_offset"] == 0x70, hex(meta["zlib_offset"]))
    check("声明长度与实际解压一致", meta["declared_size"] == len(body),
          f"{meta['declared_size']} vs {len(body)}")

    pre = meta["preamble"] or {}
    check("编辑器版本 28", pre.get("editor_version") == 28, str(pre.get("editor_version")))
    check("软件版本串", pre.get("software_version") == "V02.08.02.01_00.03.00.01",
          str(pre.get("software_version")))
    check("工程内部名", pre.get("project_name") == "夹具工程", str(pre.get("project_name")))
    check("上次连接 IP", pre.get("last_ip") == "192.168.0.1", str(pre.get("last_ip")))
    check("视图模式 LAD", pre.get("view_mode") == "LAD", str(pre.get("view_mode")))
    check("未设口令", meta["password_protected"] is False)

    locked = build_project(tmp / "带口令.smart", locked=True)
    lmeta, _ = v2.load(locked)
    check("盐+哈希非零判为口令保护", lmeta["password_protected"] is True)

    blocks = v2.parse_blocks(body)
    check("块清单 OB+SBR", [(b["type"], b["name"]) for b in blocks] == [("OB", "MAIN"), ("SBR", "SBR_0")],
          str(blocks))
    check("块顺序：程序块在前、符号表段在后", blocks[0]["name"] == "MAIN", str(blocks))

    # 块跨度：MAIN 塞了 100 B 填充，跨度应比空块大；最后一个块的上界是符号表段
    padded = build_project(tmp / "带填充.smart", pad=100)
    _, pbody = v2.load(padded)
    pb = {b["name"]: b for b in v2.parse_blocks(pbody)}
    check("MAIN 跨度随填充增长", pb["MAIN"]["span"] == blocks[0]["span"] + 100,
          f"{pb['MAIN']['span']} vs {blocks[0]['span']}")
    check("最后一个块的上界是符号表段（不是文件尾）",
          pb["SBR_0"]["span"] == v2._symbol_section(pbody) - pb["SBR_0"]["offset"],
          f"{pb['SBR_0']['span']}")

    tables = v2.parse_tables(body)
    check("两张符号表且都无中断", len(tables) == 2 and all(not t["error"] for t in tables),
          str([(t["name"], t["error"]) for t in tables]))

    rows = v2.parse_symbols(body)
    by_name = {r["name"]: r for r in rows if r["name"]}
    check("位地址 I0.0", by_name["启动"]["addr"] == "I0.0", by_name["启动"]["addr"])
    check("位地址 I0.7（不串到 I1.0）", by_name["急停"]["addr"] == "I0.7", by_name["急停"]["addr"])
    check("字地址 VW100", by_name["计数"]["addr"] == "VW100", by_name["计数"]["addr"])
    check("系统位 SM0.0", by_name["Always_On"]["addr"] == "SM0.0", by_name["Always_On"]["addr"])
    check("定时器 T37", by_name["T37"]["addr"] == "T37", by_name["T37"]["addr"])
    check("常量不当作地址", by_name["上限"]["addr"].startswith("常量"), by_name["上限"]["addr"])
    check("注释带出来", by_name["Always_On"]["comment"] == "始终接通", by_name["Always_On"]["comment"])
    check("类型映射 BOOL/WORD/TIMER",
          (by_name["启动"]["type"], by_name["计数"]["type"], by_name["T37"]["type"])
          == ("BOOL", "WORD", "TIMER"),
          str([by_name[k]["type"] for k in ("启动", "计数", "T37")]))

    io_rows = io_table.rows_from_symbols(rows, "io", False)
    check("点表默认排除系统符号表", all(r["表名"] != "系统符号" for r in io_rows), str(io_rows))
    check("点表 --only io 只剩 I 点", [r["地址"] for r in io_rows] == ["I0.0", "I0.7"],
          str([r["地址"] for r in io_rows]))
    check("空名条目被跳过", all(r["名称"] for r in io_rows))

    # V3 文件必须被明确拒绝，而不是按 V2 硬解析
    v3ish = tmp / "假的.smartV3"
    v3ish.write_bytes(b"\x00" * 4 + b"R03.01.00.00" + b"\x00" * 300)
    try:
        v2.load(v3ish)
        check("V3 文件被拒绝", False, "竟然解析成功了")
    except v2.FormatError as exc:
        check("V3 文件被拒绝且提示换工具", "v3_unpack" in str(exc), str(exc))

    print(f"合计 25 项：PASS {25 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
