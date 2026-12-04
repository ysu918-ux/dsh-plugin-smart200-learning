#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_symbol_import.py — CSV 点表写回 V2 工程符号表的回归（自造夹具，不碰真实工程）。

这个工具是**唯一会改工程文件**的脚本，所以测试的重点不是"功能对不对"，
而是"会不会把别人的工程弄坏"：

  1. 地址编码必须与 `v2_unpack._fmt_addr` 双向一致（尺寸码是**字节数**不是位宽——
     按位宽理解会把 VW100 写成 VB100，读回是 BYTE，这条踩过）；
  2. 条目重建必须逐字节等于原文（`check` 的证明题，实机 43076 条 100% 一致）；
  3. 写回后**表头段与后续段必须逐字节不变**，只有目标表那一段被替换；
  4. 该拒绝的一律拒绝：V3、带口令、系统表、表不存在、out==project、没实测过的地址类型；
  5. 模板工程的字节与 mtime 不许变（只改副本）。

用法：python tests/test_symbol_import.py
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
import struct
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import symbol_import as si   # noqa: E402
import v3_unpack as v3        # noqa: E402
import test_v2_unpack as fx  # noqa: E402  # build_project / build_body 造夹具
import v2_unpack as v2       # noqa: E402


def main() -> int:
    failures = 0
    n_checks = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures, n_checks
        n_checks += 1
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    tmp = Path(tempfile.mkdtemp(prefix="symimp-"))

    # ---------------- 1. 地址编码（与 _fmt_addr 双向） ----------------
    good = {
        "I0.0": (1, 0, 0x01, 0), "I0.7": (1, 0, 0x01, 7), "I1.0": (1, 0, 0x01, 8),
        "IB0": (1, 0, 0x02, 0), "IW2": (1, 0, 0x04, 2),
        "Q0.0": (2, 0, 0x01, 0), "M3.4": (32, 0, 0x01, 28), "M0.0": (32, 0, 0x01, 0),
        "V10.2": (16, 0, 0x01, 82), "VB100": (16, 0, 0x02, 100),
        "VW100": (16, 0, 0x04, 100), "VD100": (16, 0, 0x08, 100),
        "SM0.0": (0, 2, 0x01, 0), "SMB2": (0, 2, 0x02, 2),
        "S7.0": (0, 4, 0x01, 56), "T37": (64, 0, 0x01, 37), "C0": (128, 0, 0x01, 0),
    }
    for addr, want in good.items():
        got = si.encode_addr(addr)
        check(f"编码 {addr}", got == want, f"{got} != {want}")

    check("尺寸码是字节数：VW=4/VD=8/VB=2",
          (si.encode_addr("VW0")[2], si.encode_addr("VD0")[2], si.encode_addr("VB0")[2])
          == (4, 8, 2))
    check("大小写不敏感", si.encode_addr("i0.0") == si.encode_addr("I0.0"))
    check("前后空格容错", si.encode_addr("  VW100 ") == (16, 0, 4, 100))

    bad = {
        "V100": "缺尺寸字母", "I8.9": "位号只能是", "Q0.8": "位号只能是",
        "T3.1": "T 区", "Ｉ0.0": "非半角", "X0.0": "不认识的地址前缀", "": "地址为空",
    }
    for addr, why in bad.items():
        try:
            si.encode_addr(addr)
            check(f"拒绝 {addr!r}", False, "没拦住")
        except si.Refuse as exc:
            check(f"拒绝 {addr!r}", why in str(exc), str(exc))

    # ---------------- 2. 条目重建 = 原文 ----------------
    proj = fx.build_project(tmp / "夹具工程.smart")
    _meta, body = v2.load(proj)
    tabs = v2._find_tables(body)
    check("夹具里有两张表", len(tabs) == 2, str([t["name"] for t in tabs]))
    all_ok = True
    total = 0
    for t in tabs:
        rows, why = si.walk(body, t["entries_at"], t["count"])
        if why != "ok":
            all_ok = False
            continue
        for row in rows:
            total += 1
            if si.rebuild(row) != body[row["start"]:row["end"]]:
                all_ok = False
    check(f"重建逐字节一致（{total} 条）", all_ok and total == 7, str(total))

    for addr in ("I0.0", "VW100", "VD100", "SM0.0", "T37"):
        e = si.build_entry(0, "点", addr, "注释")
        rows, _ = si.walk(e, 0, 1)
        check(f"新造条目可读回 {addr}",
              rows and rows[0]["addr"] == addr and si.rebuild(rows[0]) == e,
              str(rows[0]["addr"] if rows else None))

    try:
        si.build_entry(0, "模拟量", "AIW0", "")
        check("AIW0 应被拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("AIW0 被拒绝（没有样本）", "没实测过" in str(exc), str(exc))
    try:
        si.build_entry(0, "", "I0.0", "")
        check("空名称应被拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("空名称被拒绝", "名称为空" in str(exc), str(exc))

    # ---------------- 3. CSV 解析 ----------------
    csv1 = tmp / "带表头.csv"
    csv1.write_text("表名,名称,地址,数据类型,注释,保持\n表格 1,启动,I0.0,BOOL,启动按钮,\n",
                    encoding="utf-8-sig")
    rows = si.parse_csv(csv1)
    check("标准表头解析", len(rows) == 1 and rows[0]["名称"] == "启动"
          and rows[0]["地址"] == "I0.0" and rows[0]["注释"] == "启动按钮", str(rows))

    csv2 = tmp / "无表头.csv"
    csv2.write_text("启动,I0.0,启动按钮\n停止,I0.1\n", encoding="utf-8")
    rows = si.parse_csv(csv2)
    check("无表头按 名称,地址,注释 读",
          [r["名称"] for r in rows] == ["启动", "停止"] and rows[1]["地址"] == "I0.1", str(rows))

    csv3 = tmp / "别名.csv"
    csv3.write_text("符号名,绝对地址,说明\n启动,I0.0,启动按钮\n", encoding="utf-8")
    rows = si.parse_csv(csv3)
    check("列名别名可识别", rows and rows[0]["名称"] == "启动" and rows[0]["注释"] == "启动按钮",
          str(rows))

    csv4 = tmp / "缺列.csv"
    csv4.write_text("名称,注释\n启动,按钮\n", encoding="utf-8")
    try:
        si.parse_csv(csv4)
        check("缺地址列应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("缺地址列被拒绝", "缺" in str(exc), str(exc))

    # ---------------- 4. 写回：只动目标段 ----------------
    csv5 = tmp / "要写的.csv"
    csv5.write_text("名称,地址,注释\n启动,I0.0,启动按钮\n新增,VW100,新点\n", encoding="utf-8")
    out = tmp / "生成.smart"
    before = (proj.stat().st_size, proj.stat().st_mtime_ns)
    rep = si.apply(proj, si.parse_csv(csv5), out)
    check("写后校验全过", rep["verify"]["all_ok"], str(rep["verify"]))
    check("表头段逐字节不变", rep["verify"]["head_identical"])
    check("后续段逐字节不变", rep["verify"]["tail_identical"])
    check("声明长度与实际一致", rep["verify"]["declared_size_ok"])
    # 夹具表里有 5 条（4 条命名 + 1 条空行），CSV 只改「启动」的注释、加 1 条 → 6 条
    check("条目数 = 原 5 条 + 1 新增", rep["verify"]["table_count"] == 6,
          str(rep["verify"]["table_count"]))
    check("模板字节与 mtime 都没变", (proj.stat().st_size, proj.stat().st_mtime_ns) == before)
    check("输出文件存在且非空", out.is_file() and out.stat().st_size > 0)

    # 读回：新点在里面，系统符号表没被动
    _m2, body2 = v2.load(out)
    rows2 = v2.parse_symbols(body2)
    by = {r["name"]: r for r in rows2 if r["name"]}
    check("读回新点地址正确", by.get("新增", {}).get("addr") == "VW100", str(by.get("新增")))
    check("读回注释正确", by.get("启动", {}).get("comment") == "启动按钮")
    check("系统符号表没被动", by.get("Always_On", {}).get("addr") == "SM0.0")
    # 用户表 5 条命名（原 4 + 新增 1）+ 系统表 2 条
    check("命名变量合计 7 个（用户 5 + 系统 2）",
          len([r for r in rows2 if r["name"]]) == 7, str([r["name"] for r in rows2 if r["name"]]))

    # 同一份 CSV 再写一次：应当幂等（除索引重排外不再变化）
    out2 = tmp / "再写一次.smart"
    rep2 = si.apply(out, si.parse_csv(csv5), out2)
    check("二次写入仍然校验通过", rep2["verify"]["all_ok"], str(rep2["verify"]))
    check("二次写入字节完全一致（幂等）", out2.read_bytes() == out.read_bytes())

    # ---------------- 5. 该拒绝的都拒绝 ----------------
    def refuse(name: str, fn, needle: str) -> None:
        try:
            fn()
            check(name, False, "没拦住")
        except si.Refuse as exc:
            check(name, needle in str(exc), str(exc))

    refuse("out == project 被拒绝",
           lambda: si.apply(proj, si.parse_csv(csv5), proj), "不能等于")
    refuse("目标表是系统表被拒绝",
           lambda: si.apply(proj, si.parse_csv(csv5), out, table="系统符号"), "系统符号表")
    refuse("表不存在被拒绝",
           lambda: si.apply(proj, si.parse_csv(csv5), out, table="没有这表"), "没有名为")
    refuse("CSV 里地址类型不认识就整体拒绝",
           lambda: si.apply(proj, [{"名称": "模拟", "地址": "AIW0", "注释": ""}], out), "没实测过")

    locked = fx.build_project(tmp / "带口令.smart", locked=True)
    refuse("带口令工程被拒绝",
           lambda: si.apply(locked, si.parse_csv(csv5), tmp / "锁out.smart"), "带口令")

    fake_v3 = tmp / "假V3.smartV3"      # 注意别用名字 v3，会遮住 v3_unpack 模块
    fake_v3.write_bytes(b"\x00" * 32 + b"R03.00.00.00")
    refuse("V3 头但打不开的文件被拒绝",
           lambda: si.apply(fake_v3, si.parse_csv(csv5), tmp / "v3out.smartV3"), "V3 工程打不开")

    # ---------------- 6. CLI 退出码 ----------------
    def run(argv: list[str]) -> tuple[int, str, str]:
        out_s, err_s = io.StringIO(), io.StringIO()
        old_o, old_e = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out_s, err_s
        try:
            return si.main(argv), out_s.getvalue(), err_s.getvalue()
        finally:
            sys.stdout, sys.stderr = old_o, old_e

    code, _o, _e = run(["check", str(proj)])
    check("check 一致 → 0", code == 0, str(code))
    code, _o, _e = run(["check", str(tmp / "没有这个目录")])
    check("check 路径不存在 → 3", code == 3, str(code))
    code, _o, _e = run(["apply", str(tmp / "没有.smart"), str(csv5), "--out", str(out)])
    check("工程不存在 → 3", code == 3, str(code))
    code, _o, _e = run(["apply", str(proj), str(tmp / "没有.csv"), "--out", str(out)])
    check("CSV 不存在 → 3", code == 3, str(code))
    code, _o, err = run(["apply", str(proj), str(csv5)])
    check("apply 缺 --out → 3", code == 3 and "需要 --out" in err, str(code))
    code, _o, err = run(["apply", str(locked), str(csv5), "--out", str(out)])
    check("带口令 → 3", code == 3 and "带口令" in err, str(code))
    code, out_s, _e = run(["apply", str(proj), str(csv5), "--out", str(tmp / "cli.smart")])
    check("正常写回 → 0 且打印判定", code == 0 and "写后校验" in out_s, str(code))


    # ---------------- 7. V3：XML 文本手术 + 字节级 zip 手术 ----------------
    # 为什么单独测：V3 写回曾经整包重打 zip，结果软件打不开——python 的 zipfile
    # 把 GBK 条目名重编码成 UTF-8、还把路径里的 `\` 换成 `/`。所以必须字节级手术。
    check("V3 类型推断：位→BOOL", si._v3_infer_type("I0.0") == "BOOL")
    check("V3 类型推断：VB/VW/VD", (si._v3_infer_type("VB0"), si._v3_infer_type("VW0"),
                                   si._v3_infer_type("VD0")) == ("BYTE", "WORD", "DWORD"))
    check("V3 类型推断：CSV 声明优先", si._v3_infer_type("VD0", "REAL") == "REAL")
    check("V3 类型推断：T/C", (si._v3_infer_type("T37"), si._v3_infer_type("C0"))
          == ("TIMER", "COUNTER"))
    try:
        si._v3_infer_type("VD0") and si._v3_infer_type("XYZ1")
        check("V3 推不出类型应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("V3 推不出类型被拒绝", "推不出数据类型" in str(exc), str(exc))

    check("V3 区域识别", (si._v3_area_of("SM0.0"), si._v3_area_of("VD20"), si._v3_area_of(""))
          == ("SM", "VD", ""))

    v3xml = (
        '<tables>'
        '<VarTable TableType="VT" TableName="变量表 1">'
        '<Member Name="当前位置" AccessName="当前位置" DataType="REAL" ExtendedDataType="4096" '
        'IniVal="0.0" Retain="0" Bind="1" sFlags="0" Addr="VD20"/>'
        '<Member ExtendedDataType="0" Retain="0" Bind="0" sFlags="8"/>'
        '</VarTable>'
        '<VarTable TableType="IOS" TableName="I/O 变量">'
        '<Member Name="输入1" AccessName="输入1" DataType="BOOL" ExtendedDataType="3758096386" '
        'Retain="0" Bind="1" sFlags="0" Addr="I0.1"/>'
        '<Member ExtendedDataType="0" Retain="0" Bind="0" sFlags="8"/>'
        '</VarTable>'
        '<VarTable TableType="SDVT" TableName="系统变量表">'
        '<Member Name="Always_On" AccessName="Always_On" DataType="BOOL" '
        'ExtendedDataType="1610612738" Retain="0" Bind="1" sFlags="0" Addr="SM0.0"/>'
        '</VarTable>'
        '</tables>')

    check("V3 按区域选表：I/Q → I/O 变量",
          si._v3_pick_table(v3xml, [{"地址": "I0.0"}, {"地址": "Q0.1"}]) == "I/O 变量")
    check("V3 按区域选表：V 区 → 变量表 1",
          si._v3_pick_table(v3xml, [{"地址": "VD0"}]) == "变量表 1")

    newx, plan = si._v3_rewrite_xml(v3xml, "I/O 变量",
                                    [{"名称": "启动", "地址": "I0.0", "注释": "启动按钮"}])
    check("V3 新增：占用空行而不是追加", newx.count("<Member ") == v3xml.count("<Member ")
          and "启动" in newx and plan["add"][0]["addr"] == "I0.0")
    check("V3 新增：描述符继承同表先例", 'Name="启动"' in newx and '3758096386' in newx)
    check("V3 新增：其它表原样不动",
          si._v3_rewrite_xml(v3xml, "I/O 变量", [{"名称": "启动", "地址": "I0.0"}])[0]
          .split('<VarTable TableType="SDVT"')[1]
          == v3xml.split('<VarTable TableType="SDVT"')[1])

    try:
        si._v3_rewrite_xml(v3xml, "变量表 1", [{"名称": "计数", "地址": "VW10"}])
        check("V3 无先例应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("V3 无先例被拒绝且给出绕法",
              "推不出 ExtendedDataType" in str(exc) and "样板" in str(exc), str(exc))

    # 字节级 zip 手术：GBK 名字 + 反斜杠必须原样保留
    def mini_zip() -> bytes:
        names = ["工程 1\\程序块\\MAIN.poubin".encode("gbk"),
                 "工程 1\\m_mGlbVarTables.xml".encode("gbk")]
        out = bytearray()
        centrals = []
        for raw_name in names:
            data = b"x" * 40
            payload = zlib.compressobj(9, zlib.DEFLATED, -15)
            comp = payload.compress(data) + payload.flush()
            off = len(out)
            out += b"PK\x03\x04" + struct.pack("<HHHHHIIIHH", 20, 0, 8, 0, 0x21,
                                                zlib.crc32(data) & 0xFFFFFFFF,
                                                len(comp), len(data), len(raw_name), 0)
            out += raw_name + comp
            centrals.append((raw_name, off, comp, data))
        cd_start = len(out)
        for raw_name, off, comp, data in centrals:
            out += b"PK\x01\x02" + struct.pack("<HHHHHHIIIHHHHHII", 20, 20, 0, 8, 0, 0x21,
                                                zlib.crc32(data) & 0xFFFFFFFF,
                                                len(comp), len(data), len(raw_name), 0, 0, 0, 0, 0, off)
            out += raw_name
        out += b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(centrals), len(centrals),
                                            len(out) - cd_start, cd_start, 0)
        return bytes(out)

    src_zip = mini_zip()
    new_zip, hit_name = si._zip_replace(src_zip, b"m_mGlbVarTables.xml", b"<tables/>" + b" " * 10)
    check("zip 手术：名字是 GBK 且保留反斜杠",
          hit_name.endswith(b"m_mGlbVarTables.xml") and b"\\" in hit_name, str(hit_name))
    entries_new = si._zip_entries(new_zip)
    check("zip 手术：条目名逐字节不变",
          [e["name"] for e in entries_new] == [e["name"] for e in si._zip_entries(src_zip)])
    check("zip 手术：非目标条目数据不变",
          zipfile.ZipFile(io.BytesIO(new_zip)).read(
              zipfile.ZipFile(io.BytesIO(new_zip)).infolist()[0]) == b"x" * 40)
    check("zip 手术：目标条目已替换",
          zipfile.ZipFile(io.BytesIO(new_zip)).read(
              zipfile.ZipFile(io.BytesIO(new_zip)).infolist()[1]).startswith(b"<tables/>"))
    check("zip 手术：结果仍是合法 zip", zipfile.ZipFile(io.BytesIO(new_zip)).testzip() is None)

    # 完整 V3 写回：造一个真 AES-GCM 加密的工程
    def build_v3(path: Path, locked: bool = False) -> Path:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("工程/m_mGlbVarTables.xml", v3xml)
            z.writestr("工程/MAIN.poubin", b"\x00" * 16)
        key = hashlib.sha256(v3.DEFAULT_PASS).digest()
        blob = AESGCM(key).encrypt(v3.IV, buf.getvalue(), v3.AAD)
        head = b"\x00" * 4 + b"R03.01.00.00" + b"\x00" * 104
        head += b"\x00\x01" if locked else b"\x00\x02"
        head += b"\x00" * (256 - len(head))
        path.write_bytes(head + blob)
        return path

    v3proj = build_v3(tmp / "夹具.smartV3")
    v3out = tmp / "夹具_out.smartV3"
    rep3 = si.apply(v3proj, [{"名称": "启动", "地址": "I0.0", "注释": "启动按钮"}], v3out)
    check("V3 写回：格式标记为 V3", rep3.get("format") == "V3", str(rep3.get("format")))
    check("V3 写回：校验全过", rep3["verify"]["all_ok"], str(rep3["verify"]))
    check("V3 写回：自动选中 I/O 变量表", rep3["plan"]["table"] == "I/O 变量",
          str(rep3["plan"]["table"]))
    check("V3 写回：模板未被改动",
          v3proj.read_bytes()[:4] == b"\x00\x00\x00\x00" and rep3["template_untouched"])

    _v, _f, zf3 = v3.load(v3out)
    rows3 = v3.parse_symbols(zf3, next(i for i in zf3.infolist()
                                      if i.filename.endswith("m_mGlbVarTables.xml")))
    check("V3 写回：新符号读得回来",
          any(r["name"] == "启动" and r["addr"] == "I0.0" for r in rows3),
          str([(r["name"], r["addr"]) for r in rows3]))

    locked3 = build_v3(tmp / "锁.smartV3", locked=True)
    try:
        si.apply(locked3, [{"名称": "启动", "地址": "I0.0"}], tmp / "锁_out.smartV3")
        check("V3 带口令应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("V3 带口令被拒绝", "打不开" in str(exc) or "口令" in str(exc), str(exc))

    try:
        si.apply(v3proj, [{"名称": "启动", "地址": "I0.0"}], v3out, replace=True)
        check("V3 --replace 应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("V3 --replace 被拒绝", "--replace" in str(exc), str(exc))


    # ---------------- 10. 「保持」列（Retain）：三态，不许静默吞掉 ----------------
    check("保持：空 → 未指定", si._parse_retain("") is None)
    check("保持：是 → True", si._parse_retain("是") is True)
    check("保持：1/true 也认", si._parse_retain("1") is True and si._parse_retain("true") is True)
    check("保持：否 → False", si._parse_retain("否") is False)
    check("保持：0 → False", si._parse_retain("0") is False)
    try:
        si._parse_retain("也许")
        check("保持：看不懂应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("保持：看不懂被拒绝", "保持" in str(exc), str(exc))

    csv_retain = tmp / "带保持.csv"
    csv_retain.write_text("名称,地址,数据类型,注释,保持\n"
                          "甲,VD0,REAL,,是\n乙,VD4,REAL,,否\n丙,VD8,REAL,,\n",
                          encoding="utf-8-sig")
    got = {r["名称"]: r["保持"] for r in si.parse_csv(csv_retain)}
    check("保持：CSV 三态读得对", got == {"甲": True, "乙": False, "丙": None}, str(got))

    # V2 的符号表没有保持字段（147 工程 1413 条用户符号 flags 全 0）→ 必须拒绝
    v2keep = fx.build_project(tmp / "保持V2.smart")
    try:
        si.apply(v2keep, [{"名称": "甲", "地址": "VD0", "保持": True}], tmp / "保持V2out.smart")
        check("V2 保持=是 应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("V2 保持=是 被拒绝", "保持" in str(exc), str(exc))

    # ---------------- 11. V3 的 Retain 必须继承，不许一律写 0 ----------------
    v3retain_xml = (
        '<tables>'
        '<VarTable TableType="VT" TableName="变量表 1">'
        '<Member Name="累计" AccessName="累计" DataType="REAL" ExtendedDataType="4096" '
        'IniVal="0.0" Retain="1" Bind="1" sFlags="0" Addr="VD20"/>'
        '<Member ExtendedDataType="0" Retain="0" Bind="0" sFlags="8"/>'
        '</VarTable>'
        '</tables>')
    nx, _p1 = si._v3_rewrite_xml(v3retain_xml, "变量表 1",
                                 [{"名称": "累计", "地址": "VD24", "注释": "改地址"}])
    check("V3 改地址时 Retain 继承为 1", 'Addr="VD24"' in nx and 'Retain="1"' in nx, nx[:300])
    nx2, _p2 = si._v3_rewrite_xml(v3retain_xml, "变量表 1",
                                  [{"名称": "累计", "地址": "VD24", "保持": False}])
    check("V3 CSV 明确 保持=否 才写 0", 'Retain="0"' in nx2.split("</VarTable>")[0], nx2[:300])
    nx3, _p3 = si._v3_rewrite_xml(v3retain_xml, "变量表 1",
                                  [{"名称": "新增", "地址": "VD28", "数据类型": "REAL",
                                    "保持": True}])
    check("V3 新增时可写 Retain=1", 'Retain="1"' in nx3 and "新增" in nx3, nx3[:300])

    # ---------------- 12. V3 多表分派：整表导出能整表写回 ----------------
    v3multi = build_v3(tmp / "多表.smartV3")
    v3multi_out = tmp / "多表_out.smartV3"
    repm = si.apply(v3multi, [
        {"表名": "变量表 1", "名称": "速度", "地址": "VD0", "数据类型": "REAL"},
        {"表名": "I/O 变量", "名称": "启动2", "地址": "I0.0", "数据类型": "BOOL"},
    ], v3multi_out)
    _v, _f, zfm = v3.load(v3multi_out)
    rowsm = v3.parse_symbols(zfm, next(i for i in zfm.infolist()
                                      if i.filename.endswith("m_mGlbVarTables.xml")))
    by = {r["name"]: (r["table"], r["addr"]) for r in rowsm}
    check("V3 多表：变量表 1 写进去了", by.get("速度") == ("变量表 1", "VD0"), str(by.get("速度")))
    check("V3 多表：I/O 变量 也写进去了", by.get("启动2") == ("I/O 变量", "I0.0"),
          str(by.get("启动2")))
    check("V3 多表：计划里分表列出", set(repm["plan"]["tables"]) == {"变量表 1", "I/O 变量"},
          str(repm["plan"]["tables"]))

    # ---------------- 13. 写不回去的行：跳过并报名字，不许静默丢 ----------------
    w, sk = si._split_writable([
        {"名称": "甲", "地址": "VD0"},
        {"名称": "无址", "地址": ""},
        {"名称": "有址", "地址": "VD4", "表名": "FB实例表"},
    ])
    check("拆分：只留可写的", [r["名称"] for r in w] == ["甲"], str([r["名称"] for r in w]))
    check("拆分：无地址被跳过并给原因",
          any(x["名称"] == "无址" and "地址" in x["why"] for x in sk), str(sk))
    check("拆分：FB 实例表整表跳过",
          any(x["名称"] == "有址" and "不写" in x["why"] for x in sk), str(sk))
    try:
        si._split_writable([{"名称": "", "地址": "VD9"}])
        check("拆分：有地址没名称应拒绝", False, "没拦住")
    except si.Refuse as exc:
        check("拆分：有地址没名称被拒绝", "名称" in str(exc), str(exc))

    # ---------------- 14. 往返闭环（离线替身，不需要 Excel 也不需要引擎） ----------------
    csv_rt = tmp / "往返.csv"
    csv_rt.write_text("名称,地址,数据类型,注释,保持\n"
                      "启动,I0.0,,启动按钮,\n速度,VD20,REAL,线速度,\n",
                      encoding="utf-8-sig")
    rt_mid = tmp / "往返V2_mid.smart"
    si.apply(fx.build_project(tmp / "往返V2.smart"), si.parse_csv(csv_rt), rt_mid)
    rep_rt = si.roundtrip(rt_mid)
    check("往返：V2 逐字段一致", rep_rt["ok"] and not rep_rt["diff"],
          str(rep_rt.get("diff"))[:300])
    check("往返：V2 四条可写行都进得去", rep_rt.get("writable") == 4, str(rep_rt.get("writable")))
    check("往返：常量行被跳过而不是打断整批",
          any("常量" in x["why"] for x in rep_rt.get("skipped", [])), str(rep_rt.get("skipped")))

    rep_rt3 = si.roundtrip(build_v3(tmp / "往返V3.smartV3"))
    check("往返：V3 逐字段一致", rep_rt3["ok"] and not rep_rt3["diff"],
          str(rep_rt3.get("diff"))[:300])
    check("往返：V3 结果标记为 ok", rep_rt3.get("status") == "ok", str(rep_rt3.get("status")))

    # 带口令工程：往返应"跳过"而不是"不一致"
    rep_lock = si.roundtrip(fx.build_project(tmp / "往返锁.smart", locked=True))
    check("往返：带口令工程算跳过不算失败",
          rep_lock.get("status") == "skipped" and rep_lock["ok"], str(rep_lock.get("status")))

    # ---------------- 15. 写 Retain=1 必须带「这不是断电保持」的警示 ----------------
    v3w = build_v3(tmp / "警示.smartV3")
    repw = si.apply(v3w, [{"名称": "累计2", "地址": "VD28", "数据类型": "REAL", "保持": True}],
                    tmp / "警示_out.smartV3")
    check("写 Retain=1 会提示「要靠系统块保持范围」",
          any("保持范围" in w for w in repw.get("warnings") or []),
          str(repw.get("warnings")))
    repn = si.apply(v3w, [{"名称": "累计3", "地址": "VD32", "数据类型": "REAL"}],
                    tmp / "警示_out2.smartV3")
    check("不写 Retain 时不加多余警示",
          not any("保持范围" in w for w in repn.get("warnings") or []),
          str(repn.get("warnings")))

    print(f"合计 {n_checks} 项：PASS {n_checks - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
