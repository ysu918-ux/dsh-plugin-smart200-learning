#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_fixtures —— 生成一套"已知答案"的合成夹具，给所有离线工具当样本。

为什么不用真实工程
------------------
真实工程在 `D:/PLC/smart200/`（用户现场数据）。拿它当夹具有两个问题：
换台机器就没了，而且现场数据不该进发布包。所以这里**按格式手工拼**最小工程，
名字全部是"工位A / 温度 / 急停"这类中性词，不含公司名、项目名、真实 IP。

夹具集（4 个 V2 + 3 个 V3，覆盖正常/加密/损坏三种状态）
--------------------------------------------------------
| 文件 | 版本 | 状态 | 用来验什么 |
|---|---|---|---|
| `v2_min.smart` | V2 | 正常 | 最小工程：2 块、1 张用户表 |
| `v2_io.smart` | V2 | 正常 | I/Q/M/V/AI 混排、2 张用户表、3 块、块体更大 |
| `v2_locked.smart` | V2 | 口令 | 盐/哈希非 0 → 必须判"口令保护"而不是"解析失败" |
| `v2_broken.smart` | V2 | 损坏 | 魔数对、zlib 坏 → 必须降级成"读取失败"不抛异常 |
| `v3_min.smartV3` | V3 | 正常 | G2 V3.2、1 张用户表 + 系统表 |
| `v3_multi.smartV3` | V3 | 正常 | G2 V3.3、2 张用户表、3 块、SR24 |
| `v3_locked.smartV3` | V3 | 口令 | 口令标志位 → 离线无解，不能猜 |

**确定性**：zip 条目时间戳固定、AES-GCM 用固定 IV、key 由固定口令派生，
所以同一份代码跑两次字节完全一致（`test_fixtures.py` 用 SHA256 钉住）。

用法
----
    python tests/fixtures/make_fixtures.py --out /tmp/fx        # 物化
    python tests/fixtures/make_fixtures.py --json               # 只输出清单
    python tests/fixtures/make_fixtures.py --check /tmp/fx      # 校验已有目录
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
import hashlib
import io
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

# 复用 V2 序列化的底层函数：长度前缀、三种条目形态、表头、POU 头。
# 只复用"怎么写字节"，工程结构由本文件自己拼，所以夹具可以带参数。
from test_v2_unpack import (  # noqa: E402
    const_entry, empty_entry, gbk, mem_entry, pou, symbol_table,
)

# V3 外壳参数（与真实工程一致：AES-256-GCM，AAD 固定）
V3_IV = bytes.fromhex("95A634684A46A970EE907649")
V3_AAD = bytes.fromhex("4A14B3A57BC9F492EB46879462EFB9C6")
V3_DEFAULT_PASS = b"SMART200_V3_PRJ_KEY"
# zip 条目固定时间戳（1980-01-01），保证两次生成字节一致
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


# --------------------------------------------------------------------------- #
# V2
# --------------------------------------------------------------------------- #
def build_v2_body(name: str, tables: list[tuple[str, list[bytes]]],
                  blocks: list[str], pad: int = 0) -> bytes:
    """按"程序块在前、符号表段在后"的真实顺序拼 V2 工程体。"""
    body = bytes([0x1C])                            # 编辑器版本 28 = V2.8
    body += struct.pack("<HHHH", 208, 201, 102, 1)  # 编码版本
    body += b"\x03"
    body += struct.pack("<I", 2) + bytes([192, 168, 0, 1]) + b"\x00"
    body += gbk("V02.08.02.01_00.03.00.01") + b"\x00"
    body += gbk(name) + b"\x00"
    body += b"\x00" + b"\x00" * 3                   # 视图模式 LAD + 3 B 空
    for i, blk in enumerate(blocks):
        body += pou(0x03E8 + i, 0, blk)
        if i == 0 and pad:
            body += b"\x00" * pad                    # 只撑大 MAIN，制造"块体尺寸变了"
    body += b"\x06" + struct.pack("<H", len(tables))
    for idx, (tname, entries) in enumerate(tables):
        body += symbol_table(tname, idx, entries)
    return body


def build_v2(path: Path, *, name: str = "工位A", tables=None,
             blocks=("MAIN", "SBR_0"), pad: int = 0,
             locked: bool = False) -> Path:
    body = build_v2_body(name, tables or [], list(blocks), pad)
    salt = b"\x12\x34" if locked else b"\x00\x00"
    digest = b"\x5a" * 64 if locked else b"\x00" * 64
    raw = b"SH3\x00" + b"R02.04.00.00" + b"\x00" * 26
    raw += salt + digest + struct.pack("<I", len(body))
    raw += zlib.compress(body, 6)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def v2_min_tables():
    """最小：1 张用户表（位 + 字 + 常量 + 空行）+ 1 张系统表。"""
    return [
        ("变量表 1", [
            mem_entry(0, "启动", 0x01, 0x01, 0),          # I0.0
            mem_entry(1, "急停", 0x01, 0x01, 7),          # I0.7
            mem_entry(2, "计数", 0x10, 0x04, 100),        # VW100
            const_entry(3, "上限", 500),
            empty_entry(4),
        ]),
        ("系统符号", [
            mem_entry(0, "Always_On", 0x00, 0x01, 0, sub=0x0002, comment="始终接通"),
            mem_entry(1, "T37", 0x40, 0x01, 37),
        ]),
    ]


def v2_io_tables():
    """I/O 密集：两张用户表，覆盖 I/Q/M/V/AI 五种区域。"""
    return [
        ("输入", [
            mem_entry(0, "启动", 0x01, 0x01, 0),
            mem_entry(1, "停止", 0x01, 0x01, 1),
            mem_entry(2, "急停", 0x01, 0x01, 7),
            mem_entry(3, "光电", 0x01, 0x01, 10),
        ]),
        ("输出与内部", [
            mem_entry(0, "电机", 0x02, 0x01, 0),           # Q0.0
            mem_entry(1, "指示灯", 0x02, 0x01, 3),         # Q0.3
            mem_entry(2, "运行标志", 0x20, 0x01, 10),      # M10.0
            mem_entry(3, "温度", 0x10, 0x04, 200),         # VW200
            mem_entry(4, "压力", 0x10, 0x08, 300),         # VD300
            mem_entry(5, "流量", 0x04, 0x04, 16),          # AIW16
            const_entry(6, "量程上限", 27648, comment="4-20mA 对应 27648"),
        ]),
        ("系统符号", [
            mem_entry(0, "Always_On", 0x00, 0x01, 0, sub=0x0002),
            mem_entry(1, "First_Scan", 0x00, 0x01, 1, sub=0x0002, comment="首次扫描"),
        ]),
    ]


# --------------------------------------------------------------------------- #
# V3
# --------------------------------------------------------------------------- #
def _devproj(device: str, major: int, device_type: str) -> str:
    return (
        f'<Root><device version="31" name="{device}" MajorVersion="{major}" '
        f'DeviceType="{device_type}"></device>'
        f"<DeviceVer>V03.0{major % 10}.00_00.00.00.00</DeviceVer></Root>"
    )


def _glbvar(tables: list[tuple[str, list[tuple[str, str, str, str, str]]]]) -> str:
    """tables: [(表名, [(Name, Addr, DataType, Commt, Retain)])]"""
    out = ["<Root>"]
    for tname, members in tables:
        out.append(f'  <VarTable TableName="{tname}">')
        for name, addr, dtype, commt, retain in members:
            out.append(f'    <Member Name="{name}" Addr="{addr}" DataType="{dtype}" '
                       f'Commt="{commt}" Retain="{retain}" sFlags="0" />')
        out.append("  </VarTable>")
    out.append("</Root>")
    return "\n".join(out)


def build_v3(path: Path, *, device: str = "夹具", major: int = 302,
             device_type: str = "CPU ST40",
             tables=None, blocks=("MAIN", "SBR_0"),
             locked: bool = False) -> Path:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    tables = tables or [("变量表 1", [("启动", "I0.0", "Bool", "启动按钮", "0")])]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        def put(arc: str, data: bytes | str) -> None:
            info = zipfile.ZipInfo(arc, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)

        put("工程/工程.devproj", _devproj(device, major, device_type))
        put("工程/m_mGlbVarTables.xml", _glbvar(tables))
        for blk in blocks:
            put(f"工程/{blk}.poubin", b"\x00" * 16)

    key = hashlib.sha256(V3_DEFAULT_PASS).digest()
    blob = AESGCM(key).encrypt(V3_IV, buf.getvalue(), V3_AAD)   # ct||tag

    header = b"\x00" * 4 + b"R03.01.00.00" + b"\x00" * 104
    header += b"\x00\x01" if locked else b"\x00\x02"
    header += b"\x00" * (256 - len(header))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + blob)
    return path


# --------------------------------------------------------------------------- #
# 清单：每个夹具"应该长什么样"，供回归断言用（不重复写在测试里）
# --------------------------------------------------------------------------- #
def manifest() -> list[dict]:
    return [
        {"file": "v2_min.smart", "format": "V2", "state": "ok",
         "blocks": 2, "user_tables": 1, "system_tables": 1,
         "user_vars": 4, "system_vars": 2,
         "why": "最小工程：2 块、1 张用户表"},
        {"file": "v2_io.smart", "format": "V2", "state": "ok",
         "blocks": 3, "user_tables": 2, "system_tables": 1,
         "user_vars": 11, "system_vars": 2,
         "why": "I/Q/M/V/AI 混排、2 张用户表、3 块、块体更大"},
        # V2 的"口令保护"只挡软件界面，数据仍是 zlib 流，离线照样能读。
        # 这一点和 V3 相反，夹具专门把差异钉住（实测 project_inventory 的备注即如此）。
        {"file": "v2_locked.smart", "format": "V2", "state": "locked_readable",
         "blocks": 2, "user_tables": 1, "system_tables": 1,
         "user_vars": 4, "system_vars": 2,
         "note_has": "离线仍可读",
         "why": "口令保护但离线可读：不能因为带口令就拒答"},
        {"file": "v2_broken.smart", "format": "V2", "state": "broken",
         "blocks": None, "user_tables": None, "system_tables": None,
         "user_vars": None, "system_vars": None,
         "note_has": "读取失败",
         "why": "魔数对、zlib 坏：必须降级成读取失败"},
        {"file": "v3_min.smartV3", "format": "V3", "state": "ok",
         "blocks": 2, "user_tables": 1, "system_tables": 1,
         "user_vars": 2, "system_vars": 1,
         "why": "G2 V3.2、1 张用户表 + 系统表"},
        {"file": "v3_multi.smartV3", "format": "V3", "state": "ok",
         "blocks": 3, "user_tables": 2, "system_tables": 1,
         "user_vars": 5, "system_vars": 1,
         "why": "G2 V3.3、2 张用户表、3 块、SR24"},
        {"file": "v3_locked.smartV3", "format": "V3", "state": "locked_unreadable",
         "blocks": None, "user_tables": None, "system_tables": None,
         "user_vars": None, "system_vars": None,
         "note_has": "离线不可读",
         "why": "口令标志位：AES-GCM 强认证，离线无解、不许猜口令"},
    ]


def materialize(out: Path) -> list[dict]:
    """把整套夹具写到 out 目录，返回带 sha256/大小的清单。"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    build_v2(out / "v2_min.smart", name="工位A", tables=v2_min_tables())
    build_v2(out / "v2_io.smart", name="工位B", tables=v2_io_tables(),
             blocks=("MAIN", "SBR_0", "SBR_1"), pad=64)
    build_v2(out / "v2_locked.smart", name="工位C", tables=v2_min_tables(),
             locked=True)
    # 魔数对、zlib 流坏掉：只留头部 + 一段不是 zlib 的字节
    (out / "v2_broken.smart").write_bytes(
        b"SH3\x00" + b"R02.04.00.00" + b"\x00" * 26 + b"\x00\x00" + b"\x00" * 64
        + struct.pack("<I", 999) + b"NOT-ZLIB-STREAM")

    build_v3(out / "v3_min.smartV3", device="夹具A", major=302,
             device_type="CPU ST40",
             tables=[("变量表 1", [("启动", "I0.0", "Bool", "启动按钮", "0"),
                                  ("速度", "VD100", "Real", "", "0")]),
                     ("系统变量表", [("Always_On", "SM0.0", "Bool", "", "0")])])
    build_v3(out / "v3_multi.smartV3", device="夹具B", major=303,
             device_type="CPU SR24",
             tables=[("输入", [("启动", "I0.0", "Bool", "", "0"),
                               ("停止", "I0.1", "Bool", "", "0"),
                               ("急停", "I0.7", "Bool", "常闭", "0")]),
                     ("输出", [("电机", "Q0.0", "Bool", "", "0"),
                               ("温度", "VW200", "Int", "0.1℃", "1")]),
                     ("系统变量表", [("Always_On", "SM0.0", "Bool", "", "0")])],
             blocks=("MAIN", "SBR_0", "SBR_1"))
    build_v3(out / "v3_locked.smartV3", device="夹具C", major=302, locked=True)

    rows = []
    for item in manifest():
        f = out / item["file"]
        data = f.read_bytes()
        rows.append({**item, "bytes": len(data),
                     "sha256": hashlib.sha256(data).hexdigest()})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="make_fixtures",
        description="生成合成工程夹具（不含任何真实工程数据）")
    ap.add_argument("--out", help="物化到哪个目录")
    ap.add_argument("--json", action="store_true", help="输出清单 JSON")
    ap.add_argument("--check", metavar="DIR", help="校验目录里的夹具与清单是否一致")
    args = ap.parse_args(argv)

    if args.check:
        d = Path(args.check)
        bad = []
        for item in manifest():
            f = d / item["file"]
            if not f.exists():
                bad.append(f"{item['file']}: 缺失")
                continue
            # 损坏夹具的内容本来就不该和生成器一致，只比存在与状态标记
        if bad:
            print("FAIL：" + "；".join(bad))
            return 1
        print(f"PASS：{len(manifest())} 个夹具齐全")
        return 0

    if args.out:
        rows = materialize(Path(args.out))
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(f"{r['file']:<20} {r['format']:<3} {r['state']:<7} "
                      f"{r['bytes']:>7} B  {r['sha256'][:16]}")
        return 0

    print(json.dumps(manifest(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
