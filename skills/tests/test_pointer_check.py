#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pointer_check.py — 间接寻址（指针）核对的回归。

钉九类事：

1. **规则表与官方原文一致**：能存指针的只有 VD / LD / AC1-AC3（**AC0 不在内**）、
   能指向十个区、不能指向 HC / L / 累加器、步长 +1 / +2 / +4。这些写死在测试里，
   改源码不改测试就会红。
2. **11 个码逐条可达**（IA0~IA10），且 DEMO 表能把它们全触发。
3. **IA1 的边界**：AC1/AC2/AC3/VD/LD 放行；AC0、VW、MD、常数都报。
4. **IA5 的四种宽度 × 三个步长**：只有「步长 = 宽度字节数」才放行。
5. **IA6 的边界值**：终点正好等于上限不报，超 1 字节就报。
6. **IA3 的对称陷阱**：L 能存指针（`LD0` 放行），但指针不能指向 L（`LB0` 报）。
7. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区。
8. **参考页与源码一致**：三处存放、十个区、三类不行、步长三条、inferred 标记。
9. **变异测试三处**：把 AC0 加进白名单、把双字宽度改成 2、把 L 从黑名单去掉
   ——对应码必须消失，证明它真在比而不是照抄。

跑法：python tests/test_pointer_check.py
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


import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import pointer_check as pc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "pointer-addressing.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "pointer_check.py").read_text(encoding="utf-8")

HEADER = pc.HEADER


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def entry(store: str = "VD100", create: str = "MOVD", area: str = "V",
          base: str = "VB100", width: str = "D", step: str = "+4",
          count: str = "5", limit: str = "", dual: str = "否",
          name: str = "T", line: int = 2) -> dict:
    row = {"名称": name, "指针存放": store, "创建指令": create,
           "目标区": area, "基址": base, "访问宽度": width,
           "偏移": step, "元素个数": count, "区上限": limit,
           "兼作数据": dual}
    return pc.build_entry(row, line)


def codes(entries, fw: str = "V2.8", cpu: str = "SR40") -> list[str]:
    fs, _ = pc.judge(entries, fw, cpu)
    out = [f["code"] for f in fs]
    for c in out:
        SEEN.add(c)
    return out


def run(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = pc.main(list(argv))
    return code, buf.getvalue()


def write_tmp(text: str, name: str = "ptr.csv", encoding: str = "utf-8") -> Path:
    d = Path(tempfile.mkdtemp())
    p = d / name
    p.write_text(text, encoding=encoding)
    return p


# ---------------------------------------------------------------- 1 规则表
def test_tables() -> None:
    print("\n--- 1. 规则表与官方原文一致 ---")
    ok("**能存指针的三处**", set(pc.PTR_STORE_OK) == {"VD", "LD", "AC1", "AC2", "AC3"},
       str(set(pc.PTR_STORE_OK)))
    ok("**AC0 不在白名单**", "AC0" not in pc.PTR_STORE_OK)
    ok("AC0 在「看着像但不是」里", "AC0" in pc.PTR_STORE_BAD)
    ok("VW 也在「看着像但不是」里", "VW" in pc.PTR_STORE_BAD)
    ok("常数也在「看着像但不是」里", "CONST" in pc.PTR_STORE_BAD)

    ok("**能指向的十个区**",
       set(pc.TARGET_OK) == {"I", "Q", "V", "M", "S", "SM", "AI", "AQ", "T", "C"},
       str(set(pc.TARGET_OK)))
    ok("**不能指向 HC / L / 累加器**",
       set(pc.TARGET_BAD) == {"HC", "L", "AC"}, str(set(pc.TARGET_BAD)))
    ok("T 注明「仅当前值」", "当前值" in pc.TARGET_OK["T"])
    ok("C 注明「仅当前值」", "当前值" in pc.TARGET_OK["C"])

    ok("**步长：字节 1**", pc.WIDTH["B"] == 1)
    ok("**步长：字 2**", pc.WIDTH["W"] == 2)
    ok("**步长：双字 4**", pc.WIDTH["D"] == 4)
    ok("**步长：实数 4**", pc.WIDTH["REAL"] == 4)
    ok("INT 也是字宽", pc.WIDTH["INT"] == 2)
    ok("DINT 也是双字宽", pc.WIDTH["DINT"] == 4)

    ok("**建指针只认 MOVD**", pc.CREATE_OK == {"MOVD"})
    ok("MOVW 在「错法」里", "MOVW" in pc.CREATE_BAD)
    ok("MOVB 在「错法」里", "MOVB" in pc.CREATE_BAD)

    ok("**M 区 V2.x 到 MB31（32 字节）**",
       pc.M_BYTES["V2.7"] == 32 and pc.M_BYTES["V2.8"] == 32, str(pc.M_BYTES))
    ok("**M 区 V3.0 到 MB63（64 字节）**", pc.M_BYTES["V3.0"] == 64)

    ok("**11 条码**", len(pc.CHECK_CODES) == 11, str(pc.CHECK_CODES))
    ok("码是 IA0~IA10 连续",
       pc.CHECK_CODES == [f"IA{i}" for i in range(11)], str(pc.CHECK_CODES))
    ok("IA10 是 INFO",
       pc.CODE_TITLE["IA10"][0] == "INFO")
    ok("IA8/IA9 是 WARN",
       pc.CODE_TITLE["IA8"][0] == "WARN" and pc.CODE_TITLE["IA9"][0] == "WARN")


# ---------------------------------------------------------------- 2 逐码可达
def test_all_codes() -> None:
    print("\n--- 2. 十一个码逐条可达 ---")
    p = write_tmp(pc.DEMO)
    code, out = run("check", str(p), "--fw", "V2.8", "--cpu", "SR40")
    for c in pc.CHECK_CODES:
        ok(f"DEMO 能触发 {c}", c in out)
    ok("DEMO 有 ERROR 或 WARN 时退 1", code == 1, str(code))
    ok("DEMO 每行都是 10 列",
       all(len(r) == 10 for r in pc._DEMO_ROWS),
       str([len(r) for r in pc._DEMO_ROWS]))

    # IA0 缺列
    ok("**缺访问宽度报 IA0**",
       "IA0" in codes([entry(width="")]))
    ok("缺元素个数报 IA0", "IA0" in codes([entry(count="")]))
    ok("缺基址报 IA0", "IA0" in codes([entry(base="")]))
    ok("个数为 0 报 IA0", "IA0" in codes([entry(count="0")]))
    ok("个数为负号串报 IA0", "IA0" in codes([entry(count="-3")]))

    # IA1
    ok("**AC0 报 IA1**", "IA1" in codes([entry(store="AC0")]))
    ok("AC1 不报 IA1", "IA1" not in codes([entry(store="AC1")]))
    ok("AC2 不报 IA1", "IA1" not in codes([entry(store="AC2")]))
    ok("AC3 不报 IA1", "IA1" not in codes([entry(store="AC3")]))
    ok("VD 不报 IA1", "IA1" not in codes([entry(store="VD100")]))
    ok("LD 不报 IA1", "IA1" not in codes([entry(store="LD0")]))
    ok("**VW 报 IA1**", "IA1" in codes([entry(store="VW100")]))
    ok("**MD 报 IA1**", "IA1" in codes([entry(store="MD0")]))
    ok("**常数报 IA1**", "IA1" in codes([entry(store="常数")]))
    ok("IA1 的 AC0 报文点出「AC0 不在其中」",
       any("AC0 不在其中" in f["hint"]
           for f in pc.judge([entry(store="AC0")])[0] if f["code"] == "IA1"))
    ok("IA1 的 VW 报文讲截断而不是念 AC0",
       any("截断" in f["hint"] and "AC0 写进去" not in f["hint"]
           for f in pc.judge([entry(store="VW100")])[0] if f["code"] == "IA1"))

    # IA2
    ok("MOVD 不报 IA2", "IA2" not in codes([entry(create="MOVD")]))
    ok("**MOVW 报 IA2**", "IA2" in codes([entry(create="MOVW")]))
    ok("**MOVB 报 IA2**", "IA2" in codes([entry(create="MOVB")]))
    ok("没填创建指令进盲区",
       any("创建指令" in b for b in pc.judge([entry(create="")])[1]))

    # IA3
    ok("**HC 报 IA3**", "IA3" in codes([entry(area="HC", base="HC0")]))
    ok("**L 报 IA3**", "IA3" in codes([entry(area="L", base="LB0")]))
    ok("**累加器报 IA3**", "IA3" in codes([entry(area="AC", base="AC1")]))
    ok("V 不报 IA3", "IA3" not in codes([entry(area="V")]))
    ok("T 不报 IA3", "IA3" not in codes([entry(area="T", base="T5", width="W",
                                             step="+2")]))
    ok("不认识的区报 IA3",
       "IA3" in codes([entry(area="XY", base="VB0")]))
    ok("IA3 的报文点出「L 能存不能指」",
       any("L 可以存指针，但指针不能指向 L" in f["hint"]
           for f in pc.judge([entry(area="L", base="LB0")])[0]
           if f["code"] == "IA3"))

    # IA4
    ok("**V0.0 报 IA4**", "IA4" in codes([entry(base="V0.0")]))
    ok("**I0.1 报 IA4**", "IA4" in codes([entry(base="I0.1", area="I")]))
    ok("**M2.3 报 IA4**", "IA4" in codes([entry(base="M2.3", area="M")]))
    ok("VB0 不报 IA4", "IA4" not in codes([entry(base="VB0")]))
    ok("VW0 不报 IA4", "IA4" not in codes([entry(base="VW0")]))

    # IA5
    ok("**B +1 放行**", "IA5" not in codes([entry(width="B", step="+1")]))
    ok("**B +2 报 IA5**", "IA5" in codes([entry(width="B", step="+2")]))
    ok("**W +2 放行**", "IA5" not in codes([entry(width="W", step="+2")]))
    ok("**W +1 报 IA5**", "IA5" in codes([entry(width="W", step="+1")]))
    ok("**D +4 放行**", "IA5" not in codes([entry(width="D", step="+4")]))
    ok("**D +2 报 IA5**", "IA5" in codes([entry(width="D", step="+2")]))
    ok("**REAL +4 放行**", "IA5" not in codes([entry(width="REAL", step="+4")]))
    ok("**REAL +1 报 IA5**", "IA5" in codes([entry(width="REAL", step="+1")]))
    ok("没填偏移进盲区",
       any("偏移" in b for b in pc.judge([entry(step="")])[1]))

    # IA6
    ok("**终点正好等于上限不报**",
       "IA6" not in codes([entry(base="VB100", width="W", step="+2",
                                count="10", limit="120")]))
    ok("**超 1 字节就报**",
       "IA6" in codes([entry(base="VB100", width="W", step="+2",
                             count="10", limit="119")]))
    ok("IA6 的报文给出算式",
       any("(10 − 1) × 2 + 2" in f["hint"]
           for f in pc.judge([entry(base="VB100", width="W", step="+2",
                                    count="10", limit="119")])[0]
           if f["code"] == "IA6"))
    ok("V 区按官方表判越界（V2.8 SR40 = 20480）",
       "IA6" in codes([entry(base="VB20470", width="D", step="+4",
                             count="10", limit="")]))
    ok("V 区 20480 内不报",
       "IA6" not in codes([entry(base="VB20460", width="D", step="+4",
                                 count="2", limit="")]))
    ok("没给型号时 V 区越界进盲区",
       any("V 区上限需要型号与固件" in b
           for b in pc.judge([entry(base="VB20470")], "", "")[1]))
    ok("I 区没给上限进盲区",
       any("没给" in b for b in pc.judge(
           [entry(area="I", base="IB0", width="B", step="+1", count="8")],
           "V2.8", "SR40")[1]))

    # IA7
    ok("**T 按双字报 IA7**",
       "IA7" in codes([entry(area="T", base="T5", width="D", step="+4")]))
    ok("**C 按双字报 IA7**",
       "IA7" in codes([entry(area="C", base="C3", width="D", step="+4")]))
    ok("T 按字不报 IA7",
       "IA7" not in codes([entry(area="T", base="T5", width="W", step="+2")]))
    ok("T 按字节不报 IA7",
       "IA7" not in codes([entry(area="T", base="T5", width="B", step="+1")]))

    # IA8
    ok("**兼作数据=是 报 IA8**", "IA8" in codes([entry(dual="是")]))
    ok("兼作数据=否 不报 IA8", "IA8" not in codes([entry(dual="否")]))
    ok("兼作数据没填不报 IA8", "IA8" not in codes([entry(dual="")]))
    ok("IA8 显示完整存储名",
       any("VD100" in f["msg"] for f in pc.judge([entry(dual="是")])[0]
           if f["code"] == "IA8"))

    # IA9
    two = [entry(store="VD900", base="VB900", name="A", line=2),
           entry(store="VD900", base="VB940", name="B", line=3)]
    ok("**同一个 VD 两行报 2 条 IA9**",
       codes(two).count("IA9") == 2, str(codes(two)))
    ok("不同 VD 不报 IA9",
       "IA9" not in codes([entry(store="VD900", line=2),
                           entry(store="VD904", base="VB940", line=3)]))
    ok("IA9 显示完整存储名",
       any("VD900" in f["msg"] for f in pc.judge(two)[0] if f["code"] == "IA9"))


# ---------------------------------------------------------------- 3 汇总
def test_summary() -> None:
    print("\n--- 3. IA10 汇总 ---")
    fs, _ = pc.judge([entry(name="表A", base="VB100", width="D", step="+4",
                            count="5")], "V2.8", "SR40")
    hint = [f["hint"] for f in fs if f["code"] == "IA10"][0]
    ok("**汇总给出覆盖区间 100~119**", "第 100~119 字节" in hint, hint)
    ok("汇总写明个数与宽度", "5 个 双字" in hint, hint)
    ok("汇总标出干净", "干净" in hint, hint)

    fs, _ = pc.judge([entry(name="坏表", store="AC0")], "V2.8", "SR40")
    hint = [f["hint"] for f in fs if f["code"] == "IA10"][0]
    ok("汇总标出 ERROR 条数", "ERROR 1 条" in hint, hint)

    fs, _ = pc.judge([entry(name="缺表", width="")], "V2.8", "SR40")
    hint = [f["hint"] for f in fs if f["code"] == "IA10"][0]
    ok("认不出的行在汇总里写「未计入」", "未计入" in hint, hint)


# ---------------------------------------------------------------- 4 解析
def test_parse() -> None:
    print("\n--- 4. 地址与宽度解析 ---")
    ok("parse_store VD100", pc.parse_store("VD100") == ("VD", 100))
    ok("parse_store AC1", pc.parse_store("AC1") == ("AC1", None))
    ok("parse_store AC0", pc.parse_store("AC0") == ("AC0", None))
    ok("parse_store VW100", pc.parse_store("VW100") == ("VW", 100))
    ok("parse_store 带 & 也认", pc.parse_store("&VB100") == ("VB", 100))
    ok("parse_store 小写也认", pc.parse_store("vd100") == ("VD", 100))
    ok("parse_store 常数", pc.parse_store("常数") == ("CONST", None))

    ok("parse_base VB100", pc.parse_base("VB100") == ("V", 100, False))
    ok("parse_base VW100", pc.parse_base("VW100") == ("V", 100, False))
    ok("parse_base I0.0 是位", pc.parse_base("I0.0") == ("I", 0, True))
    ok("parse_base AIW16", pc.parse_base("AIW16") == ("AI", 16, False))
    ok("parse_base T5", pc.parse_base("T5") == ("T", 5, False))
    ok("parse_base HC0", pc.parse_base("HC0") == ("HC", 0, False))
    ok("parse_base LB0", pc.parse_base("LB0") == ("L", 0, False))
    ok("parse_base 空 → None", pc.parse_base("") == (None, None, False))

    ok("parse_width B", pc.parse_width("B") == "B")
    ok("parse_width real 小写", pc.parse_width("real") == "REAL")
    ok("parse_width 乱写 → None", pc.parse_width("X") is None)

    ok("parse_step +4", pc.parse_step("+4") == 4)
    ok("parse_step 4", pc.parse_step("4") == 4)
    ok("parse_step ×4 也认", pc.parse_step("×4") == 4)
    ok("parse_step 空 → None", pc.parse_step("") is None)

    ok("目标区留空时从基址推",
       pc.build_entry({"名称": "x", "指针存放": "VD1", "创建指令": "MOVD",
                       "目标区": "", "基址": "VB100", "访问宽度": "D",
                       "偏移": "+4", "元素个数": "2", "区上限": "",
                       "兼作数据": "否"}, 2)["area"] == "V")


# ---------------------------------------------------------------- 5 退出码
def test_io_and_exit() -> None:
    print("\n--- 5. 四种退出码与读表 ---")
    clean = HEADER + "\n干净表,VD100,MOVD,V,VB100,D,+4,5,,否\n"
    p = write_tmp(clean)
    code, out = run("check", str(p), "--fw", "V2.8", "--cpu", "SR40")
    ok("**干净表退 0（不因 BOUNDARY 退 2）**", code == 0, str(code))
    ok("干净表写明没有查出问题", "没有查出问题" in out, out[:200])

    p2 = write_tmp(clean)
    code, _ = run("check", str(p2))
    ok("**没给型号时 V 区越界无从查 → 退 2**", code == 2, str(code))

    bad = HEADER + "\n坏表,AC0,MOVD,V,VB100,D,+4,5,,否\n"
    code, _ = run("check", str(write_tmp(bad)), "--fw", "V2.8", "--cpu", "SR40")
    ok("**有 ERROR 退 1**", code == 1, str(code))

    warn = HEADER + "\n警表,VD100,MOVD,V,VB100,D,+4,5,,是\n"
    code, _ = run("check", str(write_tmp(warn)), "--fw", "V2.8", "--cpu", "SR40")
    ok("**只有 WARN 也退 1**", code == 1, str(code))

    code, _ = run("check", str(write_tmp("名称,指针存放\nx,VD1\n")))
    ok("**缺列退 3**", code == 3, str(code))
    code, _ = run("check", "/no/such/file.csv")
    ok("**文件不存在退 3**", code == 3, str(code))
    code, _ = run("check", str(write_tmp("")))
    ok("**空表退 3**", code == 3, str(code))

    code, _ = run("check", str(write_tmp(clean, encoding="gbk")),
                  "--fw", "V2.8", "--cpu", "SR40")
    ok("GBK 文件也能读", code == 0, str(code))

    code, out = run("check", str(write_tmp(bad)), "--fw", "V2.8",
                    "--cpu", "SR40", "--json")
    d = json.loads(out)
    ok("--json 能解析", isinstance(d, dict) and "findings" in d)
    ok("--json 里有 IA1", any(f["code"] == "IA1" for f in d["findings"]))

    code, out = run("codes")
    ok("codes 退 0", code == 0)
    ok("codes 列出 11 条", all(c in out for c in pc.CHECK_CODES))

    code, out = run("map")
    ok("map 退 0", code == 0)
    ok("**map 无行尾空白**",
       not any(ln != ln.rstrip() for ln in out.splitlines()))

    code, out = run("demo")
    ok("demo 退 0", code == 0)
    ok("demo 是 1 行表头 + 13 行数据",
       len(out.strip().splitlines()) == 14,
       str(len(out.strip().splitlines())))

    code, out = run("offs", "--width", "D", "--count", "8")
    ok("offs 退 0", code == 0)
    ok("**offs 8 个双字占 32 字节**", "32 字节" in out, out)
    ok("offs 第 8 个在 +28", "28" in out.split("第 8 个在")[1][:12], out)
    code, out = run("offs", "--width", "W", "--count", "4")
    ok("offs 4 个字占 8 字节", "8 字节" in out, out)
    code, _ = run("offs", "--width", "X")
    ok("offs 宽度认不出退 3", code == 3, str(code))

    code, out = run("calc", "--store", "AC0", "--create", "MOVD",
                    "--base", "VB100", "--width", "D", "--step", "+4",
                    "--count", "5", "--fw", "V2.8", "--cpu", "SR40")
    ok("**calc 抓出 AC0**", code == 1 and "IA1" in out, f"{code} {out[:80]}")
    code, out = run("calc", "--store", "VD100", "--create", "MOVD",
                    "--base", "VB100", "--width", "D", "--step", "+4",
                    "--count", "5", "--fw", "V2.8", "--cpu", "SR40")
    ok("calc 干净退 0", code == 0, str(code))
    ok("calc 给出终点字节", "第 120 字节" in out, out)


# ---------------------------------------------------------------- 6 渲染
def test_render() -> None:
    print("\n--- 6. 渲染与边界 ---")
    m = pc.render_map()
    ok("map 有六节", all(k in m for k in
                         ("一、", "二、", "三、", "四、", "五、", "六、")))
    ok("map 写明 AC0 不在列表", "AC0 不在这个列表里" in m, m[:200])
    ok("map 写明 L 的对称陷阱", "L 可以存指针，但指针不能指向 L" in m)
    ok("map 写出 MOVD 两行示例",
       "MOVD  &VB100, VD100" in m and "MOVD  *VD100, VD200" in m)
    ok("map 写出 +1 / +2 / +4", all(x in m for x in ("+1", "+2", "+4")))
    ok("map 有边界节", "边界（永远成立，不算盲区）" in m)

    ok("**BOUNDARY 不含裸「盲区」二字**",
       all("盲区" not in b.replace("不算盲区", "") for b in pc.BOUNDARY),
       str([b for b in pc.BOUNDARY if "盲区" in b.replace("不算盲区", "")]))

    fs, bl = pc.judge([entry(store="AC0")], "V2.8", "SR40")
    out = pc.render_check(fs, bl, "V2.8", "SR40")
    ok("check 渲染无行尾空白",
       not any(ln != ln.rstrip() for ln in out.splitlines()))
    ok("check 渲染带固件型号行", "V2.8 / SR40" in out)

    ok("calc 渲染无行尾空白",
       not any(ln != ln.rstrip()
               for ln in pc.render_calc(entry(), "V2.8", "SR40").splitlines()))
    ok("offs 渲染无行尾空白",
       not any(ln != ln.rstrip()
               for ln in pc.render_offs("D", 8).splitlines()))
    ok("codes 渲染无行尾空白",
       not any(ln != ln.rstrip() for ln in pc.render_codes().splitlines()))


# ---------------------------------------------------------------- 7 参考页
def test_docs() -> None:
    print("\n--- 7. 参考页与源码一致 ---")
    ok("参考页有十节", DOC.count("\n## ") >= 10, str(DOC.count("\n## ")))
    ok("参考页列出三处存放",
       all(k in DOC for k in ("VD100", "LD0", "AC1")))
    ok("参考页写明 AC0 不在列表", "AC0" in DOC and "不在这个列表里" in DOC)
    ok("参考页列出十个区",
       all(k in DOC for k in ("I", "Q", "V", "M", "S", "AI", "AQ", "SM")))
    ok("参考页写明不能访问位/HC/L",
       "单个位" in DOC and "HC" in DOC and "L" in DOC)
    ok("参考页写明 L 的对称陷阱", "L 能存指针，但指针不能指向 L" in DOC)
    ok("参考页写明必须 MOVD", "移动双字" in DOC)
    ok("参考页写明三条步长",
       "指针值加 1" in DOC and "指针值加 2" in DOC and "指针值加 4" in DOC)
    ok("参考页列出 11 条码", all(c in DOC for c in pc.CHECK_CODES))
    ok("参考页有来源表", "| 事项 | 来源 |" in DOC)
    ok("参考页标出 official", "official" in DOC)
    ok("参考页写明不猜指针值", "不猜" in DOC and "原始数值" in DOC)
    ok("参考页写明与 vspace 的分工", "vspace_check.py" in DOC)
    ok("参考页写明不重复判对齐", "V8" in DOC)
    ok("参考页写明指针表离线读不到", "离线读不到" in DOC)

    ok("源码 docstring 写明 11 条", "共 11 条" in SRC)
    ok("源码 docstring 写明 AC0", "AC0" in SRC)
    ok("源码 docstring 写明不连设备", "不连设备" in SRC)


# ---------------------------------------------------------------- 8 变异
def test_mutation() -> None:
    print("\n--- 8. 变异测试 ---")
    saved = dict(pc.PTR_STORE_OK)
    try:
        pc.PTR_STORE_OK["AC0"] = "V 区双字"
        ok("**把 AC0 加进白名单后 IA1 消失（证明它真在比）**",
           "IA1" not in codes([entry(store="AC0")]))
    finally:
        pc.PTR_STORE_OK.clear()
        pc.PTR_STORE_OK.update(saved)
    ok("还原后 IA1 回来", "IA1" in codes([entry(store="AC0")]))

    saved_w = dict(pc.WIDTH)
    try:
        pc.WIDTH["D"] = 2
        ok("**把双字宽度改成 2 后 D +4 变成报错**",
           "IA5" in codes([entry(width="D", step="+4")]))
    finally:
        pc.WIDTH.clear()
        pc.WIDTH.update(saved_w)
    ok("还原后 D +4 不再报 IA5",
       "IA5" not in codes([entry(width="D", step="+4")]))

    saved_o = dict(pc.TARGET_OK)
    saved_b = dict(pc.TARGET_BAD)
    try:
        pc.TARGET_OK["L"] = "局部存储器"
        del pc.TARGET_BAD["L"]
        ok("**把 L 加进可访问名单后 IA3 消失（证明它真在比）**",
           "IA3" not in codes([entry(area="L", base="LB0")]))
    finally:
        pc.TARGET_OK.clear()
        pc.TARGET_OK.update(saved_o)
        pc.TARGET_BAD.clear()
        pc.TARGET_BAD.update(saved_b)
    ok("还原后 IA3 回来", "IA3" in codes([entry(area="L", base="LB0")]))


def main() -> int:
    test_tables()
    test_all_codes()
    test_summary()
    test_parse()
    test_io_and_exit()
    test_render()
    test_docs()
    test_mutation()

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[2:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
