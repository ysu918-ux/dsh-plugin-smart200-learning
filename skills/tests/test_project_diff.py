#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_project_diff.py — 两工程离线对比的回归（自造 V2/V3 夹具，不碰真实工程）。

`project_diff.py` 服务的是"四版迭代法"：同一题目的底座版/调试板/完成版并排放着，
要回答"这版比上版多了什么"。它最容易错的地方不是解析，而是**口径**：

  1. 系统符号表必须排除（否则每份工程都"少了 279 条"）；
  2. 跨格式（V2↔V3）不能比类型名（V2 是尺寸名、V3 是 IEC 类型名，比了满屏假变更）；
  3. 常量不是地址，不能混进地址占用；
  4. 结构无差异但文件确实不同时，必须**明说**差异在未解析区段，不能让用户误以为两版一样；
  5. 退出码 0/1/2 要能被 shell 直接用。

用法：python tests/test_project_diff.py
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
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import project_diff as pdiff     # noqa: E402
import test_v2_unpack as fx      # noqa: E402  # gbk/mem_entry/const_entry/symbol_table/pou

IV = bytes.fromhex("95A634684A46A970EE907649")
AAD = bytes.fromhex("4A14B3A57BC9F492EB46879462EFB9C6")
DEFAULT_PASS = b"SMART200_V3_PRJ_KEY"


# ---------------------------------------------------------------- V2 夹具
def v2_body(entries: list[bytes], blocks: list[tuple[int, str]] | None = None,
            pad: int = 0, ip: tuple[int, int, int, int] = (192, 168, 0, 1)) -> bytes:
    """最小 V2 解压体：前导段 → 程序块（MAIN 后跟 pad 字节）→ 符号表段。"""
    blocks = blocks or [(0x03E8, "MAIN"), (0x03E9, "SBR_0")]
    body = bytes([0x1C])
    body += struct.pack("<HHHH", 208, 201, 102, 1)
    body += b"\x03"
    body += struct.pack("<I", 2) + bytes(ip) + b"\x00"
    body += fx.gbk("V02.08.02.01_00.03.00.01") + b"\x00"
    body += fx.gbk("夹具工程") + b"\x00"
    body += b"\x00" + b"\x00" * 3
    for k, (ptype, name) in enumerate(blocks):
        body += fx.pou(ptype, 0, name)
        if k == 0 and pad:
            body += b"\x00" * pad
    body += b"\x06" + struct.pack("<H", 2)
    body += fx.symbol_table("表格 1", 0, entries)
    body += fx.symbol_table("系统符号", 1, [
        fx.mem_entry(0, "Always_On", 0x00, 0x01, 0, sub=0x0002, comment="始终接通"),
    ])
    return body


def v2_project(path: Path, entries: list[bytes] | None = None, **kw) -> Path:
    if entries is None:
        entries = [
            fx.mem_entry(0, "启动", 0x01, 0x01, 0),
            fx.mem_entry(1, "计数", 0x10, 0x04, 100),          # VW100
            fx.const_entry(2, "上限", 500),
        ]
    body = v2_body(entries, **kw)
    raw = b"SH3\x00" + b"R02.04.00.00" + b"\x00" * 26
    raw += b"\x00\x00" + b"\x00" * 64 + struct.pack("<I", len(body))
    raw += zlib.compress(body, 6)
    path.write_bytes(raw)
    return path


# ---------------------------------------------------------------- V3 夹具
def v3_project(path: Path, blocks=("MAIN", "SBR_0"),
               members=(("启动", "I0.0", "Bool"), ("速度", "VD100", "Real")),
               device="CPU ST40") -> Path:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    devproj = (f'<Root><device version="31" name="夹具" DeviceType="{device}"></device>'
               "<DeviceVer>V03.02.00_00.00.00.00</DeviceVer></Root>")
    rows = "".join(
        f'<Member Name="{n}" Addr="{a}" DataType="{t}" Retain="0" sFlags="0" />'
        for n, a, t in members)
    glb = (f'<Root><VarTable TableName="变量表 1">{rows}</VarTable>'
           '<VarTable TableName="系统变量表">'
           '<Member Name="Always_On" Addr="SM0.0" DataType="Bool" sFlags="0" />'
           "</VarTable></Root>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("工程/工程.devproj", devproj)
        zf.writestr("工程/m_mGlbVarTables.xml", glb)
        for b in blocks:
            zf.writestr(f"工程/{b}.poubin", b"\x00" * (16 * (1 + len(b))))
    key = hashlib.sha256(DEFAULT_PASS).digest()
    blob = AESGCM(key).encrypt(IV, buf.getvalue(), AAD)
    header = b"\x00" * 4 + b"R03.01.00.00" + b"\x00" * 104 + b"\x00\x02"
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

    tmp = Path(tempfile.mkdtemp(prefix="difffix-"))

    base = v2_project(tmp / "底座.smart")
    same = v2_project(tmp / "同副本.smart")                       # 与 base 字节相同
    padded = v2_project(tmp / "填充.smart", pad=100)              # 只多了块体填充
    other_ip = v2_project(tmp / "改IP.smart", ip=(10, 0, 0, 9))   # 结构同、字节不同

    # ---------- 完全相同 ----------
    d = pdiff.compare(base, base)
    check("自比无差异", d["diff_count"] == 0, str(d["diff_count"]))
    check("自比 md5 相同", d["files"]["identical"] is True)
    d2 = pdiff.compare(base, same)
    check("不同路径的同一副本仍判相同", d2["files"]["identical"] is True and d2["diff_count"] == 0,
          str(d2["diff_count"]))

    # ---------- 块体尺寸 ----------
    d3 = pdiff.compare(base, padded)
    names = [c["name"] for c in d3["spans"]["changed"]]
    check("填充后 MAIN 尺寸被识别为变化", names == ["MAIN"], str(names))
    check("尺寸差正好是填充量", d3["spans"]["changed"][0]["delta"] == 100,
          str(d3["spans"]["changed"]))
    check("可比块数 = 2", d3["spans"]["compared"] == 2, str(d3["spans"]["compared"]))
    check("尺寸变化计入差异总数", d3["diff_count"] == 1, str(d3["diff_count"]))

    # ---------- 结构无差异但文件不同 ----------
    d4 = pdiff.compare(base, other_ip)
    check("只改 IP：结构无差异", d4["diff_count"] == 0, str(d4["diff_count"]))
    check("只改 IP：文件判为不同", d4["files"]["identical"] is False)
    txt = pdiff.render_text(d4)
    check("无结构差异时明说差异在未解析区段", "差异落在本工具不解析的区段" in txt, txt[-120:])

    # ---------- 符号表增删改 ----------
    entries_b = [
        fx.mem_entry(0, "启动", 0x01, 0x01, 0),                  # 不变
        fx.mem_entry(1, "计数", 0x10, 0x04, 200),                # VW100 → VW200
        fx.const_entry(2, "上限", 500, comment="改过的注释"),     # 只改注释
        fx.mem_entry(3, "新变量", 0x20, 0x01, 5),                # 新增 M5.0
    ]
    # 类型变更：同名同址，尺寸码 0x04(WORD) → 0x02(BYTE)
    entries_c = [
        fx.mem_entry(0, "启动", 0x01, 0x01, 0),
        fx.mem_entry(1, "计数", 0x10, 0x02, 100),
        fx.const_entry(2, "上限", 500),
    ]
    mod = v2_project(tmp / "改过.smart", entries=entries_b)
    typ = v2_project(tmp / "改类型.smart", entries=entries_c)

    d5 = pdiff.compare(base, mod)
    added = [s["name"] for s in d5["symbols"]["added"]]
    removed = [s["name"] for s in d5["symbols"]["removed"]]
    changed = {(c["name"], c["field"]): (c["old"], c["new"]) for c in d5["symbols"]["changed"]}
    check("新增变量被识别", added == ["新变量"], str(added))
    check("没有删除时 removed 为空", removed == [], str(removed))
    check("地址变更被识别", changed.get(("计数", "addr")) == ("VW100", "VW200"), str(changed))
    check("注释变更被识别", changed.get(("上限", "comment")) == ("", "改过的注释"), str(changed))
    check("系统符号表默认不参与", "Always_On" not in added + removed, str(added + removed))

    d6 = pdiff.compare(base, mod, include_system=True)
    check("--include-system 时系统符号也算进比对范围",
          d6["a"]["symbols"] == d5["a"]["symbols"] + 1,
          f"{d6['a']['symbols']} vs {d5['a']['symbols']}")

    d7 = pdiff.compare(base, typ)
    types = {(c["name"], c["field"]): (c["old"], c["new"]) for c in d7["symbols"]["changed"]}
    check("类型变更被识别", types.get(("计数", "type")) == ("WORD", "BYTE"), str(types))

    # ---------- 地址占用 ----------
    only_b = d5["addr"]["only_b"].get("V", [])
    check("新增地址进 only_b", "VW200" in only_b, str(d5["addr"]["only_b"]))
    check("旧地址进 only_a", "VW100" in d5["addr"]["only_a"].get("V", []),
          str(d5["addr"]["only_a"]))
    all_addr = json.dumps(d5["addr"], ensure_ascii=False)
    check("常量不当地址", "常量" not in all_addr, all_addr)

    # ---------- 块清单差异 ----------
    one = v2_project(tmp / "只有MAIN.smart", blocks=[(0x03E8, "MAIN")])
    d8 = pdiff.compare(base, one)
    check("块只在 A 被识别", d8["blocks"]["only_a"] == ["SBR_0"], str(d8["blocks"]))
    check("块差异计入总数", d8["diff_count"] >= 1, str(d8["diff_count"]))

    # ---------- 渲染 ----------
    txt5 = pdiff.render_text(d5)
    check("文本输出含块体尺寸小节", "块体尺寸" in txt5)
    check("文本输出含合计", "合计" in txt5)
    check("文本输出列出新增变量", "新变量" in txt5)
    md = pdiff.render_markdown(d5)
    check("Markdown 有表头", "| 项 | A | B |" in md, md.splitlines()[0])
    check("Markdown 有合计加粗", "**" in md)

    # ---------- V3 与跨格式 ----------
    v3a = v3_project(tmp / "v3a.smartV3", blocks=("MAIN", "SBR_0"))
    v3b = v3_project(tmp / "v3b.smartV3", blocks=("MAIN", "SBR_1"),
                     members=(("启动", "I0.0", "Bool"), ("速度", "VD100", "Real"),
                              ("新点", "Q0.0", "Bool")))
    d9 = pdiff.compare(v3a, v3b)
    check("V3 块差异被识别", d9["blocks"]["only_a"] == ["SBR_0"] and d9["blocks"]["only_b"] == ["SBR_1"],
          str(d9["blocks"]))
    check("V3 块尺寸来自 .poubin", d9["spans"]["compared"] == 1, str(d9["spans"]))
    check("V3 新增变量被识别", [s["name"] for s in d9["symbols"]["added"]] == ["新点"],
          str([s["name"] for s in d9["symbols"]["added"]]))
    check("V3 系统变量表被排除",
          "Always_On" not in [s["name"] for s in d9["symbols"]["removed"] + d9["symbols"]["added"]])

    d10 = pdiff.compare(base, v3a)
    check("跨格式被标记", d10["cross_format"] is True)
    check("跨格式提示出现在文本输出", "跨格式" in pdiff.render_text(d10))
    cross_types = [c for c in d10["symbols"]["changed"] if c["field"] == "type"]
    check("跨格式不比类型", cross_types == [], str(cross_types))

    # ---------- main() 退出码 ----------
    def run(argv):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            return pdiff.main(argv), buf.getvalue()
        finally:
            sys.stdout = old

    code, out = run([str(base), str(base), "--json"])
    payload = json.loads(out)
    check("--json 可解析且无差异", code == 0 and payload["diff_count"] == 0, str(code))
    check("--json 含 files 指纹", "files" in payload and "a_md5" in payload["files"])

    code, _ = run([str(base), str(padded)])
    check("有差异退出码 1", code == 1, str(code))
    code, _ = run([str(base), str(tmp / "没有这个文件.smart")])
    # 文件不存在是「你给错了」，不是「判不了」：2 在本工具只留给「解析不了」
    check("文件不存在退出码 3", code == 3, str(code))

    print(f"合计 35 项：PASS {35 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
