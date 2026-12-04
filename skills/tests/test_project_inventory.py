#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_project_inventory.py — 全库离线盘点的回归（自造 V2/V3 夹具，不碰真实工程）。

`project_inventory.py` 的价值主张是"一个目录下所有工程，秒级摸清结构"，
所以回归重点不是格式细节（那些在 test_v2_unpack / test_unpack_info 里），而是：

  1. 目录收集：递归、只认 .smart/.smartV3、跳过 `~$` 锁文件；
  2. 系统符号必须与用户变量拆开（否则每个 V2 工程都显示 279 条，数字没意义）；
  3. V2 / V3 两条分支都要走通，V3 的 CPU 型号不被空格截断；
  4. 坏文件、口令保护的 V3 **不许抛异常**，必须降级成带"读取失败"备注的行；
  5. `main()` 的退出码：目录不存在 / 目录里没工程 → 2；
  6. 汇总数字（块数、用户变量、WARN/INFO）与逐行相加一致。

用法：python tests/test_project_inventory.py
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


import hashlib
import io
import json
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import project_inventory as inv  # noqa: E402
import test_v2_unpack as fx      # noqa: E402  复用 V2 夹具构造器

IV = bytes.fromhex("95A634684A46A970EE907649")
AAD = bytes.fromhex("4A14B3A57BC9F492EB46879462EFB9C6")
DEFAULT_PASS = b"SMART200_V3_PRJ_KEY"

DEVPROJ = (
    '<Root><device version="31" name="夹具" MajorVersion="302" DeviceType="CPU ST40">'
    "</device><DeviceVer>V03.02.00_00.00.00.00</DeviceVer></Root>"
)
GLBVAR = """<Root>
  <VarTable TableName="变量表 1">
    <Member Name="启动" Addr="I0.0" DataType="Bool" Commt="启动按钮" Retain="0" sFlags="0" />
    <Member Name="速度" Addr="VD100" DataType="Real" Retain="0" sFlags="16384" />
  </VarTable>
  <VarTable TableName="系统变量表">
    <Member Name="Always_On" Addr="SM0.0" DataType="Bool" sFlags="0" />
  </VarTable>
</Root>"""


def build_v3(path: Path, locked: bool = False) -> Path:
    """按 V3 头部 + AES-256-GCM 构造一个能真的被 v3_unpack.load 解开的工程。"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("工程/工程.devproj", DEVPROJ)
        zf.writestr("工程/m_mGlbVarTables.xml", GLBVAR)
        zf.writestr("工程/MAIN.poubin", b"\x00" * 16)
        zf.writestr("工程/SBR_0.poubin", b"\x00" * 16)
    key = hashlib.sha256(DEFAULT_PASS).digest()
    blob = AESGCM(key).encrypt(IV, buf.getvalue(), AAD)   # ct||tag

    header = b"\x00" * 4 + b"R03.01.00.00" + b"\x00" * 104
    header += b"\x00\x01" if locked else b"\x00\x02"
    header += b"\x00" * (256 - len(header))
    path.write_bytes(header + blob)
    return path


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    tmp = Path(tempfile.mkdtemp(prefix="invfix-"))
    sub = tmp / "子目录"
    sub.mkdir()
    fx.build_project(tmp / "夹具工程.smart")
    fx.build_project(sub / "带口令.smart", locked=True)
    build_v3(tmp / "运动控制.smartV3")
    build_v3(tmp / "加密的.smartV3", locked=True)
    (tmp / "坏文件.smart").write_bytes(b"SH3\x00" + b"\x00" * 200)   # 有魔数、没 zlib 流
    (tmp / "~$临时.smart").write_bytes(b"SH3\x00" + b"\x00" * 10)    # 锁文件必须被跳过
    (tmp / "笔记.txt").write_text("不是工程", encoding="utf-8")

    # ---------- 目录收集 ----------
    found = inv.collect(tmp)
    names = sorted(p.name for p in found)
    check("递归找到 5 个工程（跳过锁文件与 .txt）",
          names == ["加密的.smartV3", "坏文件.smart", "夹具工程.smart", "带口令.smart", "运动控制.smartV3"],
          str(names))
    check("~$ 锁文件被跳过", all(not p.name.startswith("~$") for p in found))

    # ---------- V2 分支 ----------
    v2row = inv.inspect(tmp / "夹具工程.smart")
    check("V2 格式标记", v2row["格式"] == "V2", v2row["格式"])
    check("V2 版本串", v2row["版本串"] == "R02.04.00.00", v2row["版本串"])
    check("V2 块数 2", v2row["块数"] == 2, str(v2row["块数"]))
    check("V2 块名 MAIN, SBR_0", v2row["块名"] == "MAIN, SBR_0", v2row["块名"])
    check("V2 用户符号表 1 张（系统表不算）", v2row["符号表"] == 1, str(v2row["符号表"]))
    check("V2 用户变量 4 条（空行不算）", v2row["用户变量"] == 4, str(v2row["用户变量"]))
    check("V2 系统符号 2 条单独统计", v2row["系统符号"] == 2, str(v2row["系统符号"]))
    check("V2 夹具没有 CPU 记录也不报错", v2row["CPU 型号"] == "", v2row["CPU 型号"])

    # 口令保护的 V2 仍然可读（zlib 不加密），只加备注
    lrow = inv.inspect(sub / "带口令.smart")
    check("口令保护的 V2 仍能解析", lrow["格式"] == "V2" and lrow["块数"] == 2, str(lrow))
    check("口令保护的 V2 备注点明仍可读", "口令保护" in lrow["备注"] and "仍可读" in lrow["备注"],
          lrow["备注"])

    # ---------- V3 分支 ----------
    v3row = inv.inspect(tmp / "运动控制.smartV3")
    check("V3 格式标记", v3row["格式"] == "V3", v3row["格式"])
    check("V3 版本串", v3row["版本串"] == "R03.01.00.00", v3row["版本串"])
    check("V3 CPU 型号不被空格截断", v3row["CPU 型号"] == "CPU ST40", v3row["CPU 型号"])
    check("V3 CPU 固件", v3row["CPU 固件"] == "V03.02.00_00.00.00.00", v3row["CPU 固件"])
    check("V3 块数 2", v3row["块数"] == 2, str(v3row["块数"]))
    check("V3 块名排序 MAIN, SBR_0", v3row["块名"] == "MAIN, SBR_0", v3row["块名"])
    check("V3 用户符号表 1 张", v3row["符号表"] == 1, str(v3row["符号表"]))
    check("V3 用户变量 2 条", v3row["用户变量"] == 2, str(v3row["用户变量"]))
    check("V3 系统符号 1 条", v3row["系统符号"] == 1, str(v3row["系统符号"]))
    check("V3 sFlags=16384（只改注释）不报 WARN/INFO",
          (v3row["WARN"], v3row["INFO"]) == (0, 0), f"{v3row['WARN']}/{v3row['INFO']}")

    # ---------- 降级不抛异常 ----------
    bad = inv.inspect(tmp / "坏文件.smart")
    check("坏文件降级成备注行", bad["备注"].startswith("读取失败"), bad["备注"])
    check("坏文件仍保留工程名", bad["工程"] == "坏文件.smart", bad["工程"])

    locked = inv.inspect(tmp / "加密的.smartV3")
    check("口令保护的 V3 记为读取失败", locked["备注"].startswith("读取失败"), locked["备注"])
    check("口令保护的 V3 说明离线不可读", "离线不可读" in locked["备注"], locked["备注"])

    # ---------- 汇总与渲染 ----------
    rows = [inv.inspect(p) for p in found]
    total_blocks = inv._total(rows, "块数")
    check("汇总块数 = 逐行相加", total_blocks == sum(int(r["块数"] or 0) for r in rows), str(total_blocks))
    check("汇总块数 = 2+2+2+0+0", total_blocks == 6, str(total_blocks))

    md = inv.render_markdown(rows)
    check("Markdown 表头含用户变量列", "用户变量" in md.splitlines()[0], md.splitlines()[0])
    check("Markdown 行数 = 表头 2 + 工程数", len(md.splitlines()) == 2 + len(rows),
          str(len(md.splitlines())))

    # ---------- main() 退出码与输出 ----------
    check("目录不存在 → 2", inv.main([str(tmp / "没有这个目录")]) == 2)
    empty = tmp / "空的"
    empty.mkdir()
    check("目录里没有工程 → 2", inv.main([str(empty)]) == 2)

    out_csv = tmp / "盘点.csv"
    check("--out 写出 CSV → 0", inv.main([str(tmp), "--out", str(out_csv)]) == 0)
    text = out_csv.read_text(encoding="utf-8-sig")
    check("CSV 有表头且行数对", len(text.strip().splitlines()) == 1 + len(rows),
          str(len(text.strip().splitlines())))
    check("CSV 表头与 FIELDS 一致", text.splitlines()[0].split(",") == inv.FIELDS,
          text.splitlines()[0])

    # --json 打到 stdout，直接抓回来解析
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        code = inv.main([str(tmp), "--json"])
    finally:
        sys.stdout = old
    payload = json.loads(buf.getvalue())
    check("--json 退出码 0", code == 0)
    check("--json 总数与收集一致", payload["total"] == len(rows), str(payload["total"]))
    check("--json 失败数 2（坏文件 + 加密 V3）", payload["failed"] == 2, str(payload["failed"]))
    check("--json 用户变量合计", payload["user_vars"] == 4 + 4 + 2, str(payload["user_vars"]))

    print(f"合计 33 项：PASS {33 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
