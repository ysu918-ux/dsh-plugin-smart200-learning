#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_fb_instance_check.py —— G2 功能块实例存储核对的回归（纯离线）。

钉十二类事：

1. **八条指令分三类**：沿 2 条、IEC 计数器 3 条、IEC 定时器 3 条。
2. **版本墙是 V3.2**（不是 V3.3，轴组才是 V3.3）。
3. **实例必须放 STATIC**：放 TEMP 报 FB2，放 IN/OUT/IN_OUT 报 FB3（WARN）。
4. **放 TEMP 的三类后果各不同**：沿变常通、CV 回 0、ET 从 0 起。
5. **沿的输出只在一个循环周期内**：当持续信号用报 FB4。
6. **CTUD 同周期 CU 与 CD 都上升沿则 CV 不变**：指望还计数报 FB5。
7. **IEC 定时器分辨率统一 1 ms**：按经典 1/10/100 三档算报 FB6。
8. **IEC_TONR 的 Q 在 IN 掉电后仍保持**：以为会复位报 FB7（WARN）。
9. **一行只报第一处堵点**：FB0 → FB1 → FB2 → FB3 → FB4 → … → FB7。
10. **干净表退 0**：永远成立的边界说明不算盲区；没给固件才退 2。
11. **map 里给全八条指令、官方做法、三组硬数字**。
12. **不碰别的工具的活**：子程序归 subr_check、经典定时器归 timer_check。

跑法：python tests/test_g2_fb_instance_check.py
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

import g2_fb_instance_check as fb  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-fb-instance.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_fb_instance_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="fbchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["块", "变量", "数据类型", "存储区", "固件",
        "把沿当持续信号", "同周期CUCD都上升沿",
        "按经典定时器分辨率", "以为IN掉电Q就复位"]
ORDER = ["block", "var", "type", "area", "fw",
         "as_hold", "both_dir", "classic_res", "in_off_reset"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(m[k] for k in ORDER)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = fb.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("FB"):
                got.add(tag)
    SEEN.update(got)
    return got


def main_call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = fb.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(block="FB_2", var="RisingEdge", type="R_TRIG", area="STATIC",
            fw="V3.2", as_hold="否", both_dir="", classic_res="",
            in_off_reset="")


def r(**kw):
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)))


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("版本墙是 V3.2", fb.FB_MIN == (3, 2), str(fb.FB_MIN))
check("八条指令", len(fb.TYPES) == 8, str(len(fb.TYPES)))
check("沿两条", fb.EDGE_TYPES == ("R_TRIG", "F_TRIG"), str(fb.EDGE_TYPES))
check("IEC 计数器三条",
      fb.CNT_TYPES == ("CTU_DINT", "CTD_DINT", "CTUD_DINT"), str(fb.CNT_TYPES))
check("IEC 定时器三条",
      fb.TMR_TYPES == ("IEC_TON", "IEC_TONR", "IEC_TOF"), str(fb.TMR_TYPES))
check("R_TRIG 归沿", fb.TYPES["R_TRIG"] == fb.KIND_EDGE)
check("F_TRIG 归沿", fb.TYPES["F_TRIG"] == fb.KIND_EDGE)
check("CTUD_DINT 归计数器", fb.TYPES["CTUD_DINT"] == fb.KIND_CNT)
check("IEC_TONR 归 IEC 定时器", fb.TYPES["IEC_TONR"] == fb.KIND_TMR)
check("五栏存储区", fb.AREAS == ("STATIC", "TEMP", "IN", "OUT", "IN_OUT"),
      str(fb.AREAS))
check("唯一正确的区是 STATIC", fb.GOOD_AREA == "STATIC")
check("IEC 定时器分辨率 1 ms", fb.IEC_RES_MS == 1, str(fb.IEC_RES_MS))
check("IEC_TON 的 ET 上限是 2147483647", fb.ET_MAX == 2147483647, str(fb.ET_MAX))
check("经典三档是 1/10/100",
      fb.CLASSIC_RES_MS == (1, 10, 100), str(fb.CLASSIC_RES_MS))
check("FB 码一共 8 条", len(fb.CHECK_CODES) == 8, str(fb.CHECK_CODES))
check("只有两条 WARN",
      sum(1 for c in fb.CHECK_CODES if fb.SEVERITY[c] == "WARN") == 2,
      str([c for c in fb.CHECK_CODES if fb.SEVERITY[c] == "WARN"]))
check("FB3 是 WARN", fb.SEVERITY["FB3"] == "WARN")
check("FB7 是 WARN", fb.SEVERITY["FB7"] == "WARN")
check("FB2 是 ERROR", fb.SEVERITY["FB2"] == "ERROR")
check("FB1 是 ERROR", fb.SEVERITY["FB1"] == "ERROR")
check("BOUNDARY 至少 8 条", len(fb.BOUNDARY) >= 8, str(len(fb.BOUNDARY)))
check("标记列四个", len(fb.FLAG_SCOPE) == 4, str(len(fb.FLAG_SCOPE)))
check("持续输出只对沿", fb.FLAG_SCOPE["as_hold"] == fb.EDGE_TYPES)
check("同周期双向只对 CTUD",
      fb.FLAG_SCOPE["both_dir"] == ("CTUD_DINT",), str(fb.FLAG_SCOPE["both_dir"]))
check("掉电复位只对 IEC_TONR",
      fb.FLAG_SCOPE["in_off_reset"] == ("IEC_TONR",),
      str(fb.FLAG_SCOPE["in_off_reset"]))

# ================================================================ 2. 数据类型
print("\n== 2. 数据类型认得出 ==")
for t in fb.TYPES:
    got, err = fb.parse_type(t)
    check(f"{t} 认得出", got == t and err is None, str(err))
check("小写也认", fb.parse_type("r_trig")[0] == "R_TRIG")
check("连字符也认", fb.parse_type("IEC-TON")[0] == "IEC_TON")
check("去下划线也认", fb.parse_type("ctud dint")[0] == "CTUD_DINT")
check("前后空格无所谓", fb.parse_type("  F_TRIG  ")[0] == "F_TRIG")
check("空值报错", fb.parse_type("")[1] is not None)
check("None 报错", fb.parse_type(None)[1] is not None)
check("乱写报错", fb.parse_type("TON")[1] is not None)
check("经典 TON 不被当成 IEC_TON", fb.parse_type("TON")[0] is None)
check("报错文案列出八种", "IEC_TONR" in fb.parse_type("XX")[1])

# ================================================================ 3. 存储区
print("\n== 3. 存储区认得出 ==")
for a in fb.AREAS:
    got, err = fb.parse_area(a)
    check(f"{a} 认得出", got == a and err is None, str(err))
check("静态变量 → STATIC", fb.parse_area("静态变量")[0] == "STATIC")
check("临时变量 → TEMP", fb.parse_area("临时变量")[0] == "TEMP")
check("输入参数 → IN", fb.parse_area("输入参数")[0] == "IN")
check("输出参数 → OUT", fb.parse_area("输出参数")[0] == "OUT")
check("输入输出参数 → IN_OUT", fb.parse_area("输入输出参数")[0] == "IN_OUT")
check("IN/OUT → IN_OUT", fb.parse_area("IN/OUT")[0] == "IN_OUT")
check("小写 static 认", fb.parse_area("static")[0] == "STATIC")
check("空值报错", fb.parse_area("")[1] is not None)
check("全局认不出", fb.parse_area("全局")[1] is not None)
check("M 区认不出", fb.parse_area("M")[1] is not None)
check("报错文案列出五栏", "IN_OUT" in fb.parse_area("XX")[1])

# ================================================================ 4. 种类与固件
print("\n== 4. 种类与固件 ==")
check("沿认得出", fb.parse_kind("沿")[0] == fb.KIND_EDGE)
check("计数器认得出", fb.parse_kind("计数器")[0] == fb.KIND_CNT)
check("IEC定时器认得出", fb.parse_kind("IEC定时器")[0] == fb.KIND_TMR)
check("边沿也认", fb.parse_kind("边沿")[0] == fb.KIND_EDGE)
check("定时器也认", fb.parse_kind("定时器")[0] == fb.KIND_TMR)
check("空值返回 None 不报错", fb.parse_kind("") == (None, None))
check("乱写报错", fb.parse_kind("模拟量")[1] is not None)
check("V3.2 解析", fb.parse_fw("V3.2") == (3, 2))
check("3.2 解析", fb.parse_fw("3.2") == (3, 2))
check("V3 解析成 (3,0)", fb.parse_fw("V3") == (3, 0))
check("空值 None", fb.parse_fw("") is None)
check("乱写 None", fb.parse_fw("最新") is None)
check("V3.2 够", fb.fw_ok((3, 2)) is True)
check("V3.3 够", fb.fw_ok((3, 3)) is True)
check("V3.1 不够", fb.fw_ok((3, 1)) is False)
check("V2.8 不够", fb.fw_ok((2, 8)) is False)
check("不知道就是 None", fb.fw_ok(None) is None)

# ================================================================ 5. FB0
print("\n== 5. FB0 行认不出或填错 ==")
code, out = r(type="TON")
check("数据类型认不出报 FB0", "FB0" in codes(out) and code == 1, out[-200:])
code, out = r(area="全局")
check("存储区认不出报 FB0", "FB0" in codes(out), out[-200:])
code, out = r(type="")
check("数据类型留空报 FB0", "FB0" in codes(out))
code, out = r(area="")
check("存储区留空报 FB0", "FB0" in codes(out))
code, out = r(type="CTU_DINT", as_hold="是")
check("把沿当持续信号填在计数器上报 FB0", "FB0" in codes(out), out[-300:])
check("错配的文案提到填串行", "串行" in out, out[-300:])
code, out = r(type="R_TRIG", both_dir="是")
check("同周期双向填在沿上报 FB0", "FB0" in codes(out))
code, out = r(type="IEC_TON", in_off_reset="是")
check("掉电复位填在 IEC_TON 上报 FB0", "FB0" in codes(out))
code, out = r(type="CTUD_DINT", classic_res="是")
check("经典分辨率填在计数器上报 FB0", "FB0" in codes(out))
code, out = r(type="IEC_TONR", in_off_reset="是", area="STATIC")
check("掉电复位填在 IEC_TONR 上不报 FB0", "FB0" not in codes(out), out[-200:])

# ================================================================ 6. FB1
print("\n== 6. FB1 版本墙 ==")
code, out = r(fw="V3.1")
check("V3.1 报 FB1", "FB1" in codes(out), out[-300:])
check("V3.1 退 1", code == 1)
code, out = r(fw="V2.8")
check("V2.8 报 FB1", "FB1" in codes(out))
code, out = r(fw="V3.2")
check("V3.2 不报 FB1", "FB1" not in codes(out))
code, out = r(fw="V3.3")
check("V3.3 不报 FB1", "FB1" not in codes(out))
code, out = r(fw="")
check("没给固件不报 FB1", "FB1" not in codes(out))
check("没给固件退 2", code == 2, str(code))
check("没给固件进盲区", "盲区" in out, out[-300:])
code, out = r(fw="V3.1")
check("FB1 文案引官方原话", "从V3.2版本开始" in out, out[-500:])
check("FB1 文案说「不是配错了」", "不是「配错了」" in out, out[-500:])
for t in fb.TYPES:
    code, out = r(type=t, fw="V3.1", area="STATIC")
    check(f"{t} 在 V3.1 上都报 FB1", "FB1" in codes(out), t)

# ================================================================ 7. FB2
print("\n== 7. FB2 放 TEMP ==")
code, out = r(area="TEMP")
check("沿放 TEMP 报 FB2", "FB2" in codes(out), out[-300:])
check("沿放 TEMP 退 1", code == 1)
check("沿的后果说「每周期都判成一次沿」", "每周期都判成一次沿" in out, out[-500:])
check("沿的后果说「常通」", "常通" in out, out[-500:])
code, out = r(type="CTU_DINT", area="TEMP", var="Count")
check("计数器放 TEMP 报 FB2", "FB2" in codes(out))
check("计数器的后果说 CV 回 0", "CV 下一周期回 0" in out, out[-500:])
check("计数器的后果说「永远到不了 PV」", "永远到不了 PV" in out, out[-500:])
code, out = r(type="IEC_TON", area="TEMP", var="Delay")
check("定时器放 TEMP 报 FB2", "FB2" in codes(out))
check("定时器的后果说 ET 从 0 开始", "ET 每周期从 0 开始" in out, out[-500:])
check("定时器的后果说「永远到不了 PT」", "永远到不了 PT" in out, out[-500:])
code, out = r(area="TEMP")
check("FB2 文案引官方做法", "静态变量 STATIC" in out, out[-600:])
check("FB2 文案提 RisingEdge", "RisingEdge" in out, out[-600:])
code, out = r(area="STATIC")
check("STATIC 不报 FB2", "FB2" not in codes(out))

# ================================================================ 8. FB3
print("\n== 8. FB3 放参数区 ==")
for a in ("IN", "OUT", "IN_OUT"):
    code, out = r(area=a)
    check(f"{a} 报 FB3", "FB3" in codes(out), a)
    check(f"{a} 是 WARN", "WARN" in out, out[-300:])
    check(f"{a} 退 1", code == 1, str(code))
code, out = r(area="IN")
check("FB3 文案说「官方只写了 STATIC」", "只写了 STATIC" in out, out[-500:])
check("FB3 文案说实例状态不保存在 FB 内部", "不保存在 FB 内部" in out, out[-500:])

# ================================================================ 9. FB4
print("\n== 9. FB4 把沿当持续信号 ==")
code, out = r(as_hold="是")
check("R_TRIG 报 FB4", "FB4" in codes(out), out[-300:])
check("FB4 退 1", code == 1)
check("FB4 文案引「一个循环周期内」", "一个循环周期内" in out, out[-500:])
code, out = r(type="F_TRIG", var="FallingEdge", as_hold="是")
check("F_TRIG 也报 FB4", "FB4" in codes(out))
code, out = r(as_hold="否")
check("写「否」不报 FB4", "FB4" not in codes(out))
code, out = r(as_hold="")
check("留空不报 FB4", "FB4" not in codes(out))
code, out = r(as_hold="不会")
check("写「不会」不报 FB4", "FB4" not in codes(out))

# ================================================================ 10. FB5
print("\n== 10. FB5 CTUD 同周期双向 ==")
code, out = r(type="CTUD_DINT", var="UpDown", both_dir="是")
check("CTUD 报 FB5", "FB5" in codes(out), out[-300:])
check("FB5 退 1", code == 1)
check("FB5 文案引官方原话", "都出现了一个信号上升沿" in out, out[-600:])
check("FB5 文案说「保持不变」", "保持不变" in out, out[-600:])
code, out = r(type="CTUD_DINT", both_dir="否")
check("写「否」不报 FB5", "FB5" not in codes(out))
code, out = r(type="CTU_DINT", both_dir="否")
check("CTU 不涉及 FB5", "FB5" not in codes(out))

# ================================================================ 11. FB6
print("\n== 11. FB6 按经典分辨率 ==")
code, out = r(type="IEC_TON", var="Delay", classic_res="是")
check("IEC_TON 报 FB6", "FB6" in codes(out), out[-300:])
check("FB6 退 1", code == 1)
check("FB6 文案引「分辨率都是 1 ms」", "分辨率都是 1 ms" in out, out[-600:])
check("FB6 文案给三档", "1 / 10 / 100 ms" in out, out[-600:])
check("FB6 文案说差 10 到 100 倍", "10 倍到 100 倍" in out, out[-600:])
for t in fb.TMR_TYPES:
    code, out = r(type=t, classic_res="是")
    check(f"{t} 报 FB6", "FB6" in codes(out), t)
code, out = r(type="IEC_TON", classic_res="否")
check("写「否」不报 FB6", "FB6" not in codes(out))

# ================================================================ 12. FB7
print("\n== 12. FB7 IEC_TONR 掉电复位 ==")
code, out = r(type="IEC_TONR", var="Hold", in_off_reset="是")
check("IEC_TONR 报 FB7", "FB7" in codes(out), out[-300:])
check("FB7 是 WARN", "WARN" in out)
check("FB7 退 1", code == 1)
check("FB7 文案引「Q 仍保持置位」", "Q 仍保持置位" in out, out[-600:])
check("FB7 文案引「RESET 强制复位」", "RESET 强制复位 ET 和 Q" in out, out[-600:])
code, out = r(type="IEC_TONR", in_off_reset="否")
check("写「否」不报 FB7", "FB7" not in codes(out))
code, out = r(type="IEC_TON", in_off_reset="")
check("IEC_TON 不涉及 FB7", "FB7" not in codes(out))

# ================================================================ 13. 判定顺序
print("\n== 13. 一行只报第一处 ==")
code, out = r(fw="V3.1", area="TEMP", as_hold="是")
got = codes(out)
check("V3.1 + TEMP + 持续信号只报 FB1", got == {"FB1"}, str(got))
code, out = r(area="TEMP", as_hold="是")
got = codes(out)
check("TEMP + 持续信号只报 FB2", got == {"FB2"}, str(got))
code, out = r(area="IN", as_hold="是")
got = codes(out)
check("参数区 + 持续信号只报 FB3", got == {"FB3"}, str(got))
code, out = r(type="IEC_TONR", as_hold="", in_off_reset="是", classic_res="是")
got = codes(out)
check("IEC_TONR 两个标记都填只报 FB6", got == {"FB6"}, str(got))
code, out = r(type="TON", fw="V3.1")
got = codes(out)
check("类型认不出时不报 FB1", got == {"FB0"}, str(got))
code, out = run(table(row(block="A", type="R_TRIG", area="TEMP", fw="V3.2"),
                      row(block="B", type="CTU_DINT", area="TEMP", fw="V3.2"),
                      row(block="C", type="IEC_TOF", area="TEMP", fw="V3.2")))
check("三行各报一次 FB2", out.count("[FB2]") == 3, str(out.count("[FB2]")))

# ================================================================ 14. 后果文案
print("\n== 14. 后果推演 ==")
check("STATIC 的后果说跨周期保持",
      "跨周期保持" in fb.area_effect(fb.KIND_EDGE, "STATIC"))
check("TEMP 的沿后果提「上次查询状态」",
      "上次查询状态" in fb.area_effect(fb.KIND_EDGE, "TEMP"))
check("TEMP 的计数后果提 CV",
      "CV" in fb.area_effect(fb.KIND_CNT, "TEMP"))
check("TEMP 的定时后果提 ET",
      "ET" in fb.area_effect(fb.KIND_TMR, "TEMP"))
check("参数区的后果提「调用方每次传值」",
      "调用方每次传值" in fb.area_effect(fb.KIND_CNT, "IN"))
check("三类 TEMP 后果互不相同",
      len({fb.area_effect(k, "TEMP") for k in
           (fb.KIND_EDGE, fb.KIND_CNT, fb.KIND_TMR)}) == 3)
check("store_effect 按数据类型推种类",
      fb.store_effect("IEC_TON", "TEMP") == fb.area_effect(fb.KIND_TMR, "TEMP"))
check("STATIC 的后果不带 TEMP 字样",
      "TEMP" not in fb.area_effect(fb.KIND_EDGE, "STATIC"))

# ================================================================ 15. 退出码
print("\n== 15. 退出码 ==")
code, out = run(table(row(**{**BASE, "area": "STATIC"})))
check("干净表退 0", code == 0, str(code))
check("干净表说没查出问题", "没查出问题" in out, out[-200:])
check("干净表不因 BOUNDARY 退 2", "条（不是通过）" not in out, out[-400:])
code, out = run(table(row(**{**BASE, "area": "TEMP"})))
check("有错退 1", code == 1)
code, out = run(table(row(**{**BASE, "fw": ""})))
check("只有盲区退 2", code == 2)
code, out = run(table(row(**{**BASE, "type": ""})))
check("填错退 1 不退 2", code == 1)
code, out = main_call("check", str(TMP / "nope.csv"))
check("文件不存在退 3", code == 3, str(code))
code, out = main_call("check", str(TMP))
check("传目录退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text("", encoding="utf-8")
code, out = main_call("check", str(p))
check("空文件退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text("块,变量\nA,B\n", encoding="utf-8")
code, out = main_call("check", str(p))
check("缺数据类型与存储区退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
code, out = main_call("check", str(p))
check("只有表头退 3", code == 3, str(code))

# ================================================================ 16. 别名的列
print("\n== 16. 列别名与编码 ==")
code, out = run("块,变量,类型,变量区,版本\nA,B,R_TRIG,TEMP,V3.2\n")
check("别名表头也认", "FB2" in codes(out), out[-300:])
code, out = run("FB,NAME,DT,AREA,FW\nA,B,R_TRIG,TEMP,V3.2\n")
check("英文表头也认", "FB2" in codes(out), out[-300:])
code, out = run(table(row(**{**BASE, "area": "TEMP"})), enc="gbk")
check("GBK 表能读", "FB2" in codes(out), out[-300:])
code, out = run("\n\n" + table(row(**BASE)) + "\n", )
check("空行跳过", code == 0, str(code))

# ================================================================ 17. JSON
print("\n== 17. JSON 输出 ==")
code, out = run(table(row(**{**BASE, "area": "TEMP"})), "--json")
data = json.loads(out)
check("JSON 有 rows", data["rows"] == 1, str(data.get("rows")))
check("JSON 有 findings", len(data["findings"]) == 1)
check("JSON findings 带 code", data["findings"][0]["code"] == "FB2")
check("JSON findings 带 severity", data["findings"][0]["severity"] == "ERROR")
check("JSON findings 带 where", "FB_2" in data["findings"][0]["where"])
check("JSON 带 boundary", len(data["boundary"]) == len(fb.BOUNDARY))

# ================================================================ 18. store
print("\n== 18. store 子命令 ==")
code, out = main_call("store", "--type", "R_TRIG", "--area", "TEMP", "--fw", "V3.2")
check("store TEMP 退 0", code == 0, str(code))
check("store 给出后果", "后果" in out, out[:300])
check("store 给出正确做法", "正确做法" in out, out[:400])
check("store 说 V3.2 有这条指令", "有 R_TRIG" in out, out[:600])
code, out = main_call("store", "--kind", "沿", "--var", "RisingEdge",
                      "--type", "R_TRIG", "--area", "TEMP")
check("store 带变量名", "RisingEdge" in out, out[:200])
check("store 没给固件时说明判不了", "判不了" in out, out[:600])
code, out = main_call("store", "--type", "R_TRIG", "--area", "STATIC",
                      "--fw", "V3.1")
check("store V3.1 报版本墙", "V3.2 起" in out, out[:600])
code, out = main_call("store", "--type", "IEC_TONR", "--area", "STATIC")
check("store 列出 IEC_TONR 关键行为", "RESET 强制复位" in out, out[:800])
code, out = main_call("store", "--type", "IEC_TOF", "--area", "STATIC")
check("store 列出 IEC_TOF 关键行为", "下降沿开始计时" in out, out[:800])
code, out = main_call("store", "--type", "CTUD_DINT", "--area", "STATIC")
check("store 列出 QD 条件 CV ≤ 0", "≤ 0" in out, out[:800])
code, out = main_call("store", "--type", "CTD_DINT", "--area", "STATIC")
check("store 列出 LOAD 装载", "LOAD" in out, out[:800])
code, out = main_call("store", "--type", "IEC_TON", "--area", "STATIC")
check("store 列出 ET 上限", str(fb.ET_MAX) in out, out[:800])
code, out = main_call("store", "--type", "TON", "--area", "STATIC")
check("store 类型错退 3", code == 3, str(code))
code, out = main_call("store", "--type", "R_TRIG", "--area", "全局")
check("store 存储区错退 3", code == 3, str(code))
code, out = main_call("store", "--type", "R_TRIG", "--area", "STATIC",
                      "--kind", "计数器")
check("store 种类与类型错配退 3", code == 3, str(code))
check("store 错配文案说明归属", "属于沿" in out, out[-200:])
code, out = main_call("store", "--type", "R_TRIG", "--area", "STATIC",
                      "--fw", "最新")
check("store 固件乱写退 3", code == 3, str(code))

# ================================================================ 19. demo
print("\n== 19. demo 样本 ==")
code, out = main_call("demo")
check("demo 退 0", code == 0)
lines = [x for x in out.strip().splitlines() if x.strip()]
check("demo 有表头", lines[0].startswith("块,变量,数据类型,存储区,固件"), lines[0])
check("demo 有 12 行数据", len(lines) - 1 == 12, str(len(lines) - 1))
_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(out, encoding="utf-8")
code, dout = main_call("check", str(p))
got = codes(dout)
check("demo 退 1（有问题）", code == 1, str(code))
check("demo 覆盖 FB0", "FB0" in got, str(got))
check("demo 覆盖 FB1", "FB1" in got)
check("demo 覆盖 FB2", "FB2" in got)
check("demo 覆盖 FB3", "FB3" in got)
check("demo 覆盖 FB4", "FB4" in got)
check("demo 覆盖 FB5", "FB5" in got)
check("demo 覆盖 FB6", "FB6" in got)
check("demo 覆盖 FB7", "FB7" in got)
check("demo 里 FB0 报了两条", dout.count("[FB0]") == 2, str(dout.count("[FB0]")))
check("demo 里有三行干净的", "没查出问题" not in dout)

# ================================================================ 20. map
print("\n== 20. map 总账 ==")
code, out = main_call("map")
check("map 退 0", code == 0)
for t in fb.TYPES:
    check(f"map 列出 {t}", t in out, t)
check("map 没有 markdown 粗体", "**" not in out, "有 **")
check("map 给出版本门槛 V3.2", "V3.2" in out)
check("map 引官方做法原话", "静态变量 STATIC" in out)
check("map 列出五栏", all(a in out for a in fb.AREAS))
check("map 说分辨率 1 ms", "1 ms" in out)
check("map 给出 ET 上限", str(fb.ET_MAX) in out)
check("map 说 QD 条件是小于等于", "CV ≤ 0" in out)
check("map 说 CTUD 同周期不变", "保持不变" in out)
check("map 说 IEC_TONR 的 Q 保持", "Q 仍保持置位" in out)
check("map 说 IEC_TOF 下降沿计时", "IN 下降沿开始计时" in out)
check("map 提到官方 FAQ 的自动复位", "40% 低电平" in out)
check("map 指向 subr_check.py", "subr_check.py" in out)
check("map 指向 timer_check.py", "timer_check.py" in out)
check("map 说明离线读不到布局", "离线读不到" in out)
code, out = run(table(row(**{**BASE, "area": "TEMP"})), "--map")
check("--map 先打总账", "G2 功能块实例存储总账" in out, out[:200])
check("--map 之后还有问题", "FB2" in codes(out))

# ================================================================ 21. 不重叠
print("\n== 21. 不碰别的工具的活 ==")
code, out = main_call("map")
check("map 不列经典定时器编号表", "T37" not in out)
check("map 不列轴组过渡模式", "BlendingLow" not in out)
code, out = r(area="TEMP")
check("问题行不出现 T37", "T37" not in out)
check("问题行不出现 MC_MoveLinear", "MC_MoveLinear" not in out)
check("BOUNDARY 里没有裸「盲区」二字",
      all("盲区" not in b for b in fb.BOUNDARY),
      str([b for b in fb.BOUNDARY if "盲区" in b]))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in fb.BOUNDARY))
check("渲染的边界段带「不算盲区」", "不算盲区" in out, out[-300:])

# ================================================================ 22. 文档一致
print("\n== 22. 文档与代码对得上 ==")
check("文档存在十三个小节", DOC.count("\n## ") == 13, str(DOC.count("\n## ")))
for code_ in fb.CHECK_CODES:
    check(f"文档里有 {code_}", code_ in DOC)
check("文档写明 V3.2 起", "V3.2" in DOC)
check("文档写明 STATIC 是唯一做法", "STATIC" in DOC)
check("文档写明 TEMP 不保持", "不保持" in DOC)
check("文档写明沿的输出只在一个循环周期内", "一个循环周期内" in DOC)
check("文档写明 CTUD 同周期不变", "保持不变" in DOC)
check("文档写明分辨率 1 ms", "1 ms" in DOC)
check("文档写明 ET 上限", str(fb.ET_MAX) in DOC)
check("文档写明 IEC_TONR 的 Q 保持", "Q 仍保持置位" in DOC)
check("文档写明与 subr_check 的分工", "subr_check.py" in DOC)
check("文档写明与 timer_check 的分工", "timer_check.py" in DOC)
check("文档写明版本墙不是 V3.3", "V3.3" in DOC)
check("文档写明多重背景不判", "多重背景" in DOC)
check("文档写明边沿存储位不裁决", "不裁决" in DOC)

# ================================================================ 23. 覆盖率
print("\n== 23. 覆盖率 ==")
for code_ in fb.CHECK_CODES:
    check(f"{code_} 被至少一个用例触发过", code_ in SEEN, code_)
check("文档里的码与 CHECK_CODES 一一对应",
      all(c in DOC for c in fb.CHECK_CODES))
check("源码里没有残留 TODO", "TODO" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
