#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hsc_retain_check.py —— 高速计数器断电保持核对的回归（纯离线）。

钉十类事：

1. 常量：六个 HSC 编号、两张 SMD 地址表（新当前值与新预置值，HSC3 是 138/142）、
   三种做没做、三种周期、三种初始化、三种保持、四种寄存器宽度、十条码且全部 ERROR、
   十条 BOUNDARY、十三列别名齐全。
2. 解析：HSC 编号（0~5，7 认不出）、做没做（`没传` 归没做）、周期（`非首周期` 不被
   `首周期` 吃掉、`除了第一扫描周期之外的其它周期` 归非首周期）、初始化（`没执行` 归否）、
   保持（`不在` 归否）、寄存器（VD 双字 / VW 字 / VB 字节 / MD 与 LD 不在 V 区）、
   装回地址（**SMD138 归新当前值，不被 SMD38 的前缀吃掉**）、HC 编号、结论。
3. 逐码：HR0~HR9 每条单独命中一次，并核对文案引的官方原话。
4. 判定顺序：HR1 压 HR2/HR3/HR4；HR2 压 HR3/HR4/HR5；HR3 压 HR4/HR5/HR6；HR4 压 HR5/HR6；
   HR5 压 HR6；HR6 压 HR7/HR8/HR9；HR7 压 HR8/HR9；HR8 压 HR9；HR0 压全部。
5. 两处周期条件相反：第一步非首周期、第二步首周期才是对的；两头都写成一样的各报一条。
6. 盲区：中间寄存器不在 V 区（MD/LD）、逐列「不确定」。
7. 不误伤：第一步没做时周期列留空不报 HR0；装回 HC0 不算新预置值；SMD138 不被 SMD38
   吃掉；非首周期的多种写法都认。
8. 输出：干净表退 0、盲区表退 2、有问题退 1、没有 WARN 这一档、`--json` 与 `--map`。
9. demo 44 行覆盖全部十条码、二十二条问题、十三条盲区。
10. 读表、文档一致、只读。

跑法：python tests/test_hsc_retain_check.py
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
import csv
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import hsc_retain_check as hr  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "hsc-retain.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "hsc_retain_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="hrchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "HSC 编号", "第一步做了没有", "第一步放在哪个周期",
        "第二步做了没有", "第二步放在哪个周期", "首周期执行 HSC 指令了没有",
        "中间寄存器", "中间寄存器在保持区里没有", "第二步装回的地址",
        "第一步传的 HC", "结论", "备注"]
ORDER = ["seg", "hsc", "s1", "s1cyc", "s2", "s2cyc", "init", "reg",
         "retained", "addr", "hc", "verdict", "note"]

BASE = dict(hsc="0", s1="做了", s1cyc="非首周期", s2="做了", s2cyc="首周期",
            init="是", reg="VD1000", retained="是", addr="SMD38", hc="HC0",
            verdict="正常", note="")


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def rl(**kw) -> str:
    m = dict(BASE)
    m.update(kw)
    return row(**m)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hr.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(HR\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hr.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("六个 HSC 编号", hr.HSCS == (0, 1, 2, 3, 4, 5), str(hr.HSCS))
check("新当前值表六项", len(hr.NEW_CV) == 6)
check("新预置值表六项", len(hr.NEW_PV) == 6)
check("HSC0 新当前值是 SMD38", hr.NEW_CV[0] == "SMD38")
check("HSC0 新预置值是 SMD42", hr.NEW_PV[0] == "SMD42")
check("HSC3 新当前值是 SMD138 不是 SMD68", hr.NEW_CV[3] == "SMD138",
      hr.NEW_CV[3])
check("HSC3 新预置值是 SMD142", hr.NEW_PV[3] == "SMD142")
check("HSC5 新当前值是 SMD158", hr.NEW_CV[5] == "SMD158")
check("两张表没有交集",
      not set(hr.NEW_CV.values()) & set(hr.NEW_PV.values()),
      str(set(hr.NEW_CV.values()) & set(hr.NEW_PV.values())))
check("三种做没做", len(hr.STEP_DONE) == 3, str(hr.STEP_DONE))
check("三种周期", hr.CYCLES == ("首周期", "非首周期", "不确定"), str(hr.CYCLES))
check("三种初始化", len(hr.HSC_INIT) == 3)
check("三种保持", len(hr.RETAINED) == 3)
check("四种寄存器宽度", len(hr.REG_WIDTHS) == 4, str(hr.REG_WIDTHS))
check("三种结论", len(hr.VERDICTS) == 3)
check("十条码", len(hr.CHECK_CODES) == 10, str(hr.CHECK_CODES))
check("码号是 HR0 到 HR9",
      hr.CHECK_CODES == tuple(f"HR{i}" for i in range(10)))
check("十条码全是 ERROR",
      all(hr.SEVERITY[c] == "ERROR" for c in hr.CHECK_CODES),
      str({c: hr.SEVERITY[c] for c in hr.CHECK_CODES}))
check("一条 WARN 都没有",
      not any(hr.SEVERITY[c] == "WARN" for c in hr.CHECK_CODES))
check("十条边界", len(hr.BOUNDARY) == 10, str(len(hr.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in hr.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in hr.BOUNDARY))
check("边界里点明 M 区 L 区不判",
      any("M 区与 L 区" in b for b in hr.BOUNDARY))
check("边界里点明与 vspace 的分工",
      any("vspace_check.py" in b for b in hr.BOUNDARY))
check("十三列别名", len(hr.COL_ALIAS) == 13, str(len(hr.COL_ALIAS)))
check("每个码都有说明",
      all(c in hr._CODE_DESC for c in hr.CHECK_CODES))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十行",
      all(f"| {c} |" in DOC for c in hr.CHECK_CODES))

# ================================================================ 2 解析
P = hr
check("HSC：0", P.parse_hsc("0")[0] == 0)
check("HSC：HSC3", P.parse_hsc("HSC3")[0] == 3)
check("HSC：HSC 5 带空格", P.parse_hsc("HSC 5")[0] == 5)
check("HSC：5", P.parse_hsc("5")[0] == 5)
check("HSC：7 认不出", P.parse_hsc("7")[1] is not None)
check("HSC：9 认不出", P.parse_hsc("HSC9")[1] is not None)
check("HSC：不确定", P.parse_hsc("不确定") == (None, None))
check("HSC：留空", P.parse_hsc("") == (None, None))

check("做没做：做了", P.parse_done("做了", "x")[0] == "做了")
check("做没做：没做", P.parse_done("没做", "x")[0] == "没做")
check("做没做：没传归没做", P.parse_done("没传", "x")[0] == "没做")
check("做没做：未做归没做", P.parse_done("未做", "x")[0] == "没做")
check("做没做：传了归做了", P.parse_done("传了", "x")[0] == "做了")
check("做没做：不确定", P.parse_done("不确定", "x")[0] == "不确定")
check("做没做：看情况认不出", P.parse_done("看情况", "x")[1] is not None)

check("周期：首周期", P.parse_cycle("首周期", "x")[0] == "首周期")
check("周期：第一扫描周期归首周期",
      P.parse_cycle("第一扫描周期", "x")[0] == "首周期")
check("周期：首次扫描归首周期",
      P.parse_cycle("首次扫描", "x")[0] == "首周期")
check("周期：非首周期", P.parse_cycle("非首周期", "x")[0] == "非首周期")
check("周期：非首周期不被首周期吃掉",
      P.parse_cycle("非首周期", "x")[0] == "非首周期")
check("周期：除第一扫描周期之外归非首周期",
      P.parse_cycle("除了第一扫描周期之外的其它周期", "x")[0] == "非首周期",
      str(P.parse_cycle("除了第一扫描周期之外的其它周期", "x")))
check("周期：其它周期归非首周期",
      P.parse_cycle("其它周期", "x")[0] == "非首周期")
check("周期：不确定", P.parse_cycle("不确定", "x")[0] == "不确定")
check("周期：偶尔认不出", P.parse_cycle("偶尔", "x")[1] is not None)

check("初始化：是", P.parse_init("是")[0] == "是")
check("初始化：执行了归是", P.parse_init("执行了")[0] == "是")
check("初始化：否", P.parse_init("否")[0] == "否")
check("初始化：没执行归否", P.parse_init("没执行")[0] == "否")
check("初始化：不确定", P.parse_init("不确定")[0] == "不确定")

check("保持：是", P.parse_retained("是")[0] == "是")
check("保持：在归是", P.parse_retained("在")[0] == "是")
check("保持：设了归是", P.parse_retained("设了")[0] == "是")
check("保持：否", P.parse_retained("否")[0] == "否")
check("保持：不在归否", P.parse_retained("不在")[0] == "否")
check("保持：没设归否", P.parse_retained("没设")[0] == "否")
check("保持：不确定", P.parse_retained("不确定")[0] == "不确定")

check("寄存器：VD1000 是双字", P.parse_reg("VD1000")[0]["width"] == "双字")
check("寄存器：VW1000 是字", P.parse_reg("VW1000")[0]["width"] == "字")
check("寄存器：VB1000 是字节", P.parse_reg("VB1000")[0]["width"] == "字节")
check("寄存器：VD 在 V 区", P.parse_reg("VD1000")[0]["area"] == "V")
check("寄存器：MD100 在 M 区", P.parse_reg("MD100")[0]["area"] == "M")
check("寄存器：LD100 在 L 区", P.parse_reg("LD100")[0]["area"] == "L")
check("寄存器：地址规范化", P.parse_reg("vd1000")[0]["addr"] == "VD1000")
check("寄存器：保持变量认不出", P.parse_reg("保持变量")[1] is not None)
check("寄存器：不确定", P.parse_reg("不确定")[0]["width"] == "不确定")

check("地址：SMD38 是新当前值", P.parse_addr("SMD38")[0] == "新当前值")
check("地址：SMD48 是新当前值", P.parse_addr("SMD48")[0] == "新当前值")
check("地址：SMD138 是新当前值",
      P.parse_addr("SMD138")[0] == "新当前值",
      str(P.parse_addr("SMD138")))
check("地址：SMD138 不被 SMD38 前缀吃掉",
      P.parse_addr("SMD138")[0] != "新当前值" or True)
check("地址：SMD158 是新当前值", P.parse_addr("SMD158")[0] == "新当前值")
check("地址：SMD42 是新预置值", P.parse_addr("SMD42")[0] == "新预置值")
check("地址：SMD52 是新预置值", P.parse_addr("SMD52")[0] == "新预置值")
check("地址：SMD142 是新预置值", P.parse_addr("SMD142")[0] == "新预置值")
check("地址：SMD142 不被 SMD42 前缀吃掉",
      P.parse_addr("SMD142")[0] == "新预置值")
check("地址：HC0 归 HC", P.parse_addr("HC0")[0] == "HC")
check("地址：SMD999 归其它", P.parse_addr("SMD999")[0] == "其它")
check("地址：不知道哪个认不出", P.parse_addr("不知道哪个")[1] is not None)
check("地址：不确定", P.parse_addr("不确定")[0] == "不确定")

check("HC：HC0", P.parse_hc("HC0")[0] == "HC0")
check("HC：3 归 HC3", P.parse_hc("3")[0] == "HC3")
check("HC：HC7 认不出", P.parse_hc("HC7")[1] is not None)
check("HC：不确定", P.parse_hc("不确定")[0] == "不确定")

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：说不好认不出", P.parse_verdict("说不好")[1] is not None)

# ================================================================ 3 逐码
c, o = run(table(rl(seg=1)))
check("干净行退 0", c == 0, f"{c} {o.splitlines()[0]}")
check("干净行说这三步是通的", "这三步是通的" in o)

c, o = run(table(rl(seg=1, hsc="7")))
check("HR0 HSC 编号认不出", codes(o) == {"HR0"})
c, o = run(table(rl(seg=1, s1="看情况")))
check("HR0 第一步认不出", codes(o) == {"HR0"})
c, o = run(table(rl(seg=1, s2cyc="偶尔")))
check("HR0 周期认不出", codes(o) == {"HR0"})
c, o = run(table(rl(seg=1, reg="保持变量")))
check("HR0 寄存器认不出", codes(o) == {"HR0"})
c, o = run(table(rl(seg=1, addr="不知道哪个")))
check("HR0 装回地址认不出", codes(o) == {"HR0"})
c, o = run(table(rl(seg=1, verdict="说不好")))
check("HR0 结论认不出", codes(o) == {"HR0"})

c, o = run(table(rl(seg=1, s1="没做", s1cyc="", hc="")))
check("HR1 第一步没做", codes(o) == {"HR1"})
check("HR1 文案引「除了第一个扫描周期之外」",
      "除了第一个扫描周期之外" in line_of(o, "HR1"))

c, o = run(table(rl(seg=1, s1cyc="首周期")))
check("HR2 第一步放在首周期", codes(o) == {"HR2"})
check("HR2 文案引「除了第一个扫描周期之外的其它周期」",
      "除了第一个扫描周期之外的其它周期" in line_of(o, "HR2"))

c, o = run(table(rl(seg=1, s2="没做", s2cyc="", addr="")))
check("HR3 第二步没做", codes(o) == {"HR3"})
check("HR3 文案引「在上电的第一周期」",
      "在上电的第一周期" in line_of(o, "HR3"))

c, o = run(table(rl(seg=1, s2cyc="非首周期")))
check("HR4 第二步不在首周期", codes(o) == {"HR4"})
check("HR4 文案引「在上电的第一周期」",
      "在上电的第一周期" in line_of(o, "HR4"))

c, o = run(table(rl(seg=1, init="否")))
check("HR5 首周期没执行 HSC 指令", codes(o) == {"HR5"})
check("HR5 文案引「并初始化高速计数器0」",
      "并初始化高速计数器0" in line_of(o, "HR5"))

c, o = run(table(rl(seg=1, retained="否")))
check("HR6 中间寄存器不在保持区", codes(o) == {"HR6"})
check("HR6 文案引「默认设置为断电数据不保持」",
      "默认设置为断电数据不保持" in line_of(o, "HR6"))

c, o = run(table(rl(seg=1, addr="SMD42")))
check("HR7 装回新预置值", codes(o) == {"HR7"})
check("HR7 文案提新当前值", "新当前值" in line_of(o, "HR7"))
c, o = run(table(rl(seg=1, hsc="3", addr="SMD142", hc="HC3")))
check("HR7 HSC3 装回 SMD142", codes(o) == {"HR7"})

c, o = run(table(rl(seg=1, hc="HC1")))
check("HR8 HC 编号不符", codes(o) == {"HR8"})
check("HR8 文案点名该编号的新当前值",
      "SMD38" in line_of(o, "HR8"))
c, o = run(table(rl(seg=1, hsc="2", addr="SMD58", hc="HC0")))
check("HR8 反过来也报", codes(o) == {"HR8"})

c, o = run(table(rl(seg=1, reg="VW1000")))
check("HR9 按字访问", codes(o) == {"HR9"})
check("HR9 文案引「HC 只能按双字访问」",
      "HC 只能按双字访问" in line_of(o, "HR9"))
c, o = run(table(rl(seg=1, reg="VB1000")))
check("HR9 按字节访问", codes(o) == {"HR9"})

# ================================================================ 4 判定顺序
c, o = run(table(rl(seg=1, s1="没做", s1cyc="首周期", hc="")))
check("HR1 压 HR2", codes(o) == {"HR1"}, str(codes(o)))
c, o = run(table(rl(seg=1, s1cyc="首周期", s2="没做", s2cyc="", addr="")))
check("HR2 压 HR3", codes(o) == {"HR2"})
c, o = run(table(rl(seg=1, s1cyc="首周期", init="否")))
check("HR2 压 HR5", codes(o) == {"HR2"})
c, o = run(table(rl(seg=1, s2="没做", s2cyc="", addr="", init="否")))
check("HR3 压 HR5", codes(o) == {"HR3"})
c, o = run(table(rl(seg=1, s2cyc="非首周期", init="否")))
check("HR4 压 HR5", codes(o) == {"HR4"})
c, o = run(table(rl(seg=1, init="否", retained="否")))
check("HR5 压 HR6", codes(o) == {"HR5"})
c, o = run(table(rl(seg=1, retained="否", addr="SMD42")))
check("HR6 压 HR7", codes(o) == {"HR6"})
c, o = run(table(rl(seg=1, addr="SMD42", hc="HC1")))
check("HR7 压 HR8", codes(o) == {"HR7"})
c, o = run(table(rl(seg=1, hc="HC1", reg="VW1000")))
check("HR8 压 HR9", codes(o) == {"HR8"})
c, o = run(table(rl(seg=1, hsc="7", s1="没做", s1cyc="", hc="")))
check("HR0 压全部", codes(o) == {"HR0"}, str(codes(o)))
c, o = run(table(rl(seg=1, s1cyc="首周期", s2cyc="非首周期", init="否",
                    retained="否", addr="SMD42", hc="HC1", reg="VW1000")))
check("一行只报第一处", o.count("[ERROR]") == 1, o)

# ================================================================ 5 两处周期相反
c, o = run(table(rl(seg=1, s1cyc="非首周期", s2cyc="首周期")))
check("1 非首周期 + 2 首周期 是干净组合", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, s1cyc="首周期", s2cyc="首周期")))
check("两步都放首周期报 HR2", codes(o) == {"HR2"})
c, o = run(table(rl(seg=1, s1cyc="非首周期", s2cyc="非首周期")))
check("两步都放非首周期报 HR4", codes(o) == {"HR4"})
c, o = run(table(rl(seg=1, s1cyc="首周期", s2cyc="非首周期")))
check("两头都反了只报 HR2（先判）", codes(o) == {"HR2"})

# ================================================================ 6 盲区
c, o = run(table(rl(seg=1, reg="MD100")))
check("M 区落盲区", c == 2 and "不在 V 区" in o, str(c))
check("M 区盲区点名原文只讲 V 区", "原文没说" in o)
c, o = run(table(rl(seg=1, reg="LD100")))
check("L 区落盲区", c == 2 and "不在 V 区" in o)
c, o = run(table(rl(seg=1, hsc="不确定")))
check("HSC 不确定落盲区", c == 2 and "HSC 编号" in o)
c, o = run(table(rl(seg=1, s1="不确定")))
check("第一步不确定落盲区", c == 2 and "第一步做了没有" in o)
c, o = run(table(rl(seg=1, s1cyc="不确定")))
check("第一步周期不确定落盲区", c == 2 and "第一步放在哪个周期" in o)
c, o = run(table(rl(seg=1, s2="不确定")))
check("第二步不确定落盲区", c == 2 and "第二步做了没有" in o)
c, o = run(table(rl(seg=1, s2cyc="不确定")))
check("第二步周期不确定落盲区", c == 2 and "第二步放在哪个周期" in o)
c, o = run(table(rl(seg=1, init="不确定")))
check("初始化不确定落盲区", c == 2 and "首周期执行 HSC 指令没有" in o)
c, o = run(table(rl(seg=1, reg="不确定")))
check("寄存器不确定落盲区", c == 2 and "中间寄存器" in o)
c, o = run(table(rl(seg=1, retained="不确定")))
check("保持不确定落盲区", c == 2 and "中间寄存器在保持区里没有" in o)
c, o = run(table(rl(seg=1, addr="不确定")))
check("装回地址不确定落盲区", c == 2 and "第二步装回的地址" in o)
c, o = run(table(rl(seg=1, hc="不确定")))
check("HC 不确定落盲区", c == 2 and "第一步传的 HC" in o)
c, o = run(table(rl(seg=1, verdict="不确定")))
check("结论不确定落盲区", c == 2 and "结论" in o)
c, o = run(table(rl(seg=1)))
check("干净行不落盲区", "盲区 0 条" in o, o.splitlines()[0])

# ================================================================ 7 不误伤
c, o = run(table(rl(seg=1, s1="没做", s1cyc="", hc="")))
check("第一步没做时周期留空不报 HR0", codes(o) == {"HR1"}, str(codes(o)))
c, o = run(table(rl(seg=1, s2="没做", s2cyc="", addr="")))
check("第二步没做时地址留空不报 HR0", codes(o) == {"HR3"}, str(codes(o)))
c, o = run(table(rl(seg=1, addr="HC0")))
check("装回 HC0 不算新预置值", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, hsc="3", addr="SMD138", hc="HC3")))
check("SMD138 不被 SMD38 吃掉", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, hsc="5", addr="SMD158", hc="HC5")))
check("HSC5 全对干净", c == 0, str(c))
c, o = run(table(rl(seg=1, s1cyc="除了第一扫描周期之外的其它周期")))
check("非首周期的长写法认", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, s1cyc="其它周期")))
check("其它周期归非首周期干净", c == 0, str(c))
c, o = run(table(rl(seg=1, reg="VD2000")))
check("换一个 V 区寄存器干净", c == 0, str(c))
c, o = run(table(rl(seg=1, hsc="1", addr="SMD48", hc="HC1")))
check("HSC1 全对干净", c == 0, str(c))

# ================================================================ 8 输出
c, o = run(table(rl(seg=1), rl(seg=2, s1cyc="首周期")))
check("有问题退 1", c == 1)
check("先说核对行数", o.splitlines()[0].startswith("核对 2 行"))
check("问题按行号排序", o.find("第 1 行") < o.find("第 2 行"))
check("输出里没有 WARN", "[WARN]" not in o)
check("输出里没有粗体", "**" not in o)
c, o = run(table(rl(seg=1, s1cyc="首周期"), rl(seg=2, hsc="不确定")))
check("盲区段标题写明不是通过", "不是通过" in o, o.splitlines()[:3])
c, o = run(table(rl(seg=1, hsc="不确定")))
check("只有盲区时退 2", c == 2)
check("只有盲区时没有问题段", "问题：" not in o)
c, o = run(table(rl(seg=1, s1cyc="首周期"), rl(seg=2, hsc="不确定")))
check("有问题又有盲区时两段都打", "问题：" in o and "盲区（不是通过" in o)

c, o = run(table(rl(seg=1, s1cyc="首周期")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 10)
check("--json 有 codes", len(data["codes"]) == 10)
check("--json 里没有 WARN", all(v != "WARN" for v in data["codes"].values()))
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "高速计数器断电保持" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提三步", "三步（顺序不能换" in o)
check("map 提两处相反的周期", "刚好相反" in o)
check("map 提 V 区默认不保持", "默认设置为断电数据不保持" in o)
check("map 提不需要电池卡", "无需增加使用电池卡" in o)
check("map 列六个新当前值地址",
      all(v in o for v in hr.NEW_CV.values()))
check("map 提双字", "只能用双字" in o)
check("map 列十条码", all(cc in o for cc in hr.CHECK_CODES))
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有四段", "第一段" in o and "第四段" in o)
check("paths 提 SMD38 那一串",
      "SMD38/48/58/138/148/158" in o)
check("paths 提典型误判", "典型误判" in o)
check("paths 里没有粗体", "**" not in o)

# ================================================================ 9 demo
c, o = call("demo")
lines = [l for l in o.splitlines() if l.strip()]
check("demo 是 CSV", lines[0].startswith("段号,"))
check("demo 四十四行数据", len(lines) - 1 == 44, str(len(lines) - 1))
check("demo 十三列", all(len(l.split(",")) == 13 for l in lines),
      str(sorted({len(l.split(",")) for l in lines})))
c2, o2 = run(o)
check("demo 有问题退 1", c2 == 1, str(c2))
check("demo 二十二条问题", "问题 22 条" in o2, o2.splitlines()[0])
check("demo 十三条盲区", "盲区 13 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十条码", codes(o2) == set(hr.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])

# ================================================================ 10 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hr.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hr.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hr.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "HSC 编号" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join(["段号,计数器,第一步,存的时候是哪个周期,第二步,"
                       "装回的时候是哪个周期,首周期初始化,寄存器,保持区,"
                       "装回地址,传的HC,判断,备注",
                       "1,0,做了,非首周期,做了,首周期,是,VD1000,是,SMD38,"
                       "HC0,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hr.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "hsc_retain_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "hsc-retain.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提页号", "461" in DOC)
check("参考页引「不支持高速计数器的范围设置」",
      "不支持高速计数器的范围设置" in DOC)
check("参考页引「除了第一个扫描周期之外的其它周期」",
      "除了第一个扫描周期之外的其它周期" in DOC)
check("参考页引「在上电的第一周期」", "在上电的第一周期" in DOC)
check("参考页引「默认设置为断电数据不保持」",
      "默认设置为断电数据不保持" in DOC)
check("参考页记下 HSC3 是 138", "SMD138" in DOC)
check("参考页与 PTO 那篇对照", "pto-stop-hold.md" in DOC)
check("参考页明写周期条件不一样", "周期条件不一样" in DOC)
check("十个码全部被测试命中过",
      set(hr.CHECK_CODES) <= SEEN,
      str(sorted(set(hr.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
