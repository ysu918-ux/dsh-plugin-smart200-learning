#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_v90_abs_check.py —— 读 V90 绝对值编码器核对的回归（纯离线）。

钉十二类事：

1. 常量：三种编码器类型、三种组态开关、三种校准、四种 DO 状态（1-0-1 是唯一有效组合）、
   四种 r2507（3 是唯一有效值）、三种取值方式、三种测量系统、四种齿轮比（2^20 是公式
   假设值）、四种 P29003、四种 P29250、三种地址一致、三种波特率、三种报文长度、
   十条码且全部 ERROR、十条 BOUNDARY、十六列别名齐全。
2. 解析：编码器（`不是绝对值` 归增量）、组态开关（`没启用` 归否）、校准（`没做过` 归没做）、
   DO 状态（只认 1-0-1）、r2507（只认 3）、取值方式（`直接读` 归直接读）、测量系统、
   齿轮比（`没设` 不被 `设成` 吃掉）、P29003 / P29250（只认 0 与 1）、地址一致
   （`不一致` 归否）、波特率（只认 38400）、报文长度（只认 4PKW0PZD）、结论。
3. 逐码：AB0~AB9 每条单独命中一次，并核对文案引的官方原话。
4. 链路串联：AB1 压全部；AB2/AB3/AB4 逐级；AB5 在 AB4 之后；AB7 三种写法。
5. 判定顺序 AB0 → AB1 → … → AB9，一行只报第一处。
6. 盲区：逐列「不确定」「没读」「没设」、DO 没接却说 r2507、相对脉冲加改过齿轮比
   （原文那一档的假设条件没写，判不了）。
7. 不误伤：相对脉冲 + 齿轮比 2^20 干净；齿轮比没设落盲区而不是报 AB9。
8. 输出：干净表退 0、盲区表退 2、有问题退 1、全部 ERROR（没有 WARN 这一档）、
   `--json` 与 `--map` 可用。
9. demo 44 行覆盖全部十条码、二十二条问题、十九条盲区。
10. 读表、文档一致、只读。

跑法：python tests/test_v90_abs_check.py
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

import v90_abs_check as ab_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "v90-abs.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "v90_abs_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="abchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "电机编码器类型", "组态启用了从驱动器读绝对位置没有",
        "V90 做过 ABS 校准没有", "DO1/DO2/DO3 状态", "r2507 值", "D_Pos 怎么取",
        "测量系统", "P29247 电子齿轮比", "P29003 控制模式", "P29250 绝对位置模式",
        "USS 地址一致", "USS 波特率", "USS 报文长度", "结论", "备注"]
ORDER = ["seg", "encoder", "enabled", "calibrated", "dostate", "r2507",
         "dpostake", "measure", "gear", "p29003", "p29250", "usssync",
         "baud", "frame", "verdict", "note"]

BASE = dict(encoder="绝对值", enabled="是", calibrated="做了", dostate="1-0-1",
            r2507="3", dpostake="完成位上升沿", measure="工程单位", gear="2^20",
            p29003="0", p29250="1", usssync="是", baud="38400",
            frame="4PKW0PZD", verdict="正常", note="")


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
            code = ab_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(AB\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ab_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("三种编码器类型", ab_chk.ENCODERS == ("绝对值", "增量", "不确定"),
      str(ab_chk.ENCODERS))
check("三种组态开关", len(ab_chk.ENABLED) == 3)
check("三种校准", ab_chk.CALIBRATED == ("做了", "没做", "不确定"))
check("四种 DO 状态", len(ab_chk.DO_STATES) == 4, str(ab_chk.DO_STATES))
check("有效的 DO 组合是 1-0-1", ab_chk.DO_OK == "1-0-1")
check("四种 r2507", len(ab_chk.R2507S) == 4)
check("有效的 r2507 是 3", ab_chk.R2507_OK == "3")
check("三种取值方式", len(ab_chk.D_POS_TAKES) == 3)
check("三种测量系统", len(ab_chk.MEASURE_SYSTEMS) == 3)
check("四种齿轮比", len(ab_chk.GEAR_RATIOS) == 4, str(ab_chk.GEAR_RATIOS))
check("公式假设的齿轮比是 2^20", ab_chk.GEAR_ASSUMED == "2^20")
check("2^20 等于 1048576", ab_chk.GEAR_VALUE == 1048576)
check("四种 P29003", len(ab_chk.P29003S) == 4)
check("P29003 要设成 0", ab_chk.P29003_OK == "0")
check("四种 P29250", len(ab_chk.P29250S) == 4)
check("P29250 要设成 1", ab_chk.P29250_OK == "1")
check("三种地址一致", len(ab_chk.IN_SYNC) == 3)
check("三种波特率", len(ab_chk.BAUDS) == 3)
check("波特率是 38400", ab_chk.BAUD_OK == "38400")
check("三种报文长度", len(ab_chk.FRAMES) == 3)
check("报文是 4PKW0PZD", ab_chk.FRAME_OK == "4PKW0PZD")
check("三种结论", len(ab_chk.VERDICTS) == 3)
check("十条码", len(ab_chk.CHECK_CODES) == 10, str(ab_chk.CHECK_CODES))
check("码号是 AB0 到 AB9",
      ab_chk.CHECK_CODES == tuple(f"AB{i}" for i in range(10)))
check("十条码全是 ERROR",
      all(ab_chk.SEVERITY[c] == "ERROR" for c in ab_chk.CHECK_CODES),
      str({c: ab_chk.SEVERITY[c] for c in ab_chk.CHECK_CODES}))
check("一条 WARN 都没有",
      not any(ab_chk.SEVERITY[c] == "WARN" for c in ab_chk.CHECK_CODES))
check("十条边界", len(ab_chk.BOUNDARY) == 10, str(len(ab_chk.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in ab_chk.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in ab_chk.BOUNDARY))
check("十六列别名", len(ab_chk.COL_ALIAS) == 16, str(len(ab_chk.COL_ALIAS)))
check("每个码都有说明",
      all(c in ab_chk._CODE_DESC for c in ab_chk.CHECK_CODES))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十行",
      all(f"| {c} |" in DOC for c in ab_chk.CHECK_CODES))

# ================================================================ 2 解析
P = ab_chk
check("编码器：绝对值", P.parse_encoder("绝对值")[0] == "绝对值")
check("编码器：增量", P.parse_encoder("增量")[0] == "增量")
check("编码器：不是绝对值归增量",
      P.parse_encoder("不是绝对值")[0] == "增量")
check("编码器：不确定", P.parse_encoder("不确定")[0] == "不确定")
check("编码器：留空", P.parse_encoder("") == (None, None))
check("编码器：光电式认不出", P.parse_encoder("光电式")[1] is not None)

check("组态开关：是", P.parse_enabled("是")[0] == "是")
check("组态开关：勾了归是", P.parse_enabled("勾了")[0] == "是")
check("组态开关：否", P.parse_enabled("否")[0] == "否")
check("组态开关：没启用归否", P.parse_enabled("没启用")[0] == "否")
check("组态开关：不确定", P.parse_enabled("不确定")[0] == "不确定")

check("校准：做了", P.parse_calibrated("做了")[0] == "做了")
check("校准：做过归做了", P.parse_calibrated("做过 ABS")[0] == "做了")
check("校准：没做", P.parse_calibrated("没做")[0] == "没做")
check("校准：没做过归没做", P.parse_calibrated("没做过")[0] == "没做")
check("校准：不确定", P.parse_calibrated("不确定")[0] == "不确定")

check("DO：1-0-1", P.parse_dostate("1-0-1")[0] == "1-0-1")
check("DO：101 归 1-0-1", P.parse_dostate("101")[0] == "1-0-1")
check("DO：1-1-1 归其它", P.parse_dostate("1-1-1")[0] == "其它")
check("DO：0-1-0 归其它", P.parse_dostate("0-1-0")[0] == "其它")
check("DO：1-0-0 归其它（只看前两位会漏）",
      P.parse_dostate("1-0-0")[0] == "其它")
check("DO：没接", P.parse_dostate("没接")[0] == "没接")
check("DO：不确定", P.parse_dostate("不确定")[0] == "不确定")
check("DO：乱写认不出", P.parse_dostate("不好说")[1] is not None)

check("r2507：3", P.parse_r2507("3")[0] == "3")
check("r2507：4 归其它", P.parse_r2507("4")[0] == "其它")
check("r2507：没读", P.parse_r2507("没读")[0] == "没读")
check("r2507：不确定", P.parse_r2507("不确定")[0] == "不确定")

check("取值：完成位上升沿", P.parse_dpostake("完成位上升沿")[0] == "完成位上升沿")
check("取值：上升沿归完成位上升沿",
      P.parse_dpostake("用上升沿转移")[0] == "完成位上升沿")
check("取值：直接读", P.parse_dpostake("直接读")[0] == "直接读")
check("取值：没锁存归直接读", P.parse_dpostake("没锁存")[0] == "直接读")
check("取值：没用上升沿归直接读",
      P.parse_dpostake("没用上升沿")[0] == "直接读")
check("取值：不确定", P.parse_dpostake("不确定")[0] == "不确定")

check("测量系统：工程单位", P.parse_measure("工程单位")[0] == "工程单位")
check("测量系统：毫米归工程单位", P.parse_measure("毫米")[0] == "工程单位")
check("测量系统：相对脉冲", P.parse_measure("相对脉冲")[0] == "相对脉冲")
check("测量系统：脉冲归相对脉冲", P.parse_measure("脉冲")[0] == "相对脉冲")
check("测量系统：不确定", P.parse_measure("不确定")[0] == "不确定")

check("齿轮比：2^20", P.parse_gear("2^20")[0] == "2^20")
check("齿轮比：1048576 归 2^20", P.parse_gear("1048576")[0] == "2^20")
check("齿轮比：没设", P.parse_gear("没设")[0] == "没设")
check("齿轮比：默认归没设", P.parse_gear("默认")[0] == "没设")
check("齿轮比：其它值", P.parse_gear("其它值")[0] == "其它值")
check("齿轮比：设成 2^19 归其它值",
      P.parse_gear("设成 2^19")[0] == "其它值")
check("齿轮比：没改成 2^20 归没设",
      P.parse_gear("没改成 2^20")[0] == "没设")
check("齿轮比：不确定", P.parse_gear("不确定")[0] == "不确定")

check("P29003：0", P.parse_p29003("0")[0] == "0")
check("P29003：2 归其它", P.parse_p29003("2")[0] == "其它")
check("P29003：没设", P.parse_p29003("没设")[0] == "没设")
check("P29003：不确定", P.parse_p29003("不确定")[0] == "不确定")
check("P29003：乱写认不出", P.parse_p29003("看情况")[1] is not None)

check("P29250：1", P.parse_p29250("1")[0] == "1")
check("P29250：0 归其它", P.parse_p29250("0")[0] == "其它")
check("P29250：没设", P.parse_p29250("没设")[0] == "没设")

check("地址：是", P.parse_usssync("是")[0] == "是")
check("地址：一致归是", P.parse_usssync("一致")[0] == "是")
check("地址：否", P.parse_usssync("否")[0] == "否")
check("地址：不一致归否", P.parse_usssync("不一致")[0] == "否")
check("地址：不确定", P.parse_usssync("不确定")[0] == "不确定")

check("波特率：38400", P.parse_baud("38400")[0] == "38400")
check("波特率：19200 归其它", P.parse_baud("19200")[0] == "其它")
check("波特率：不确定", P.parse_baud("不确定")[0] == "不确定")

check("报文：4PKW0PZD", P.parse_frame("4PKW0PZD")[0] == "4PKW0PZD")
check("报文：4 个 PKW 0 个 PZD",
      P.parse_frame("4 个 PKW 0 个 PZD")[0] == "4PKW0PZD")
check("报文：2PKW2PZD 归其它", P.parse_frame("2PKW2PZD")[0] == "其它")
check("报文：4PKW4PZD 归其它（不查 PZD 会漏）",
      P.parse_frame("4PKW4PZD")[0] == "其它")
check("报文：不确定", P.parse_frame("不确定")[0] == "不确定")

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：无风险归正常", P.parse_verdict("无风险")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：不确定", P.parse_verdict("不确定")[0] == "不确定")

# ================================================================ 3 逐码
c, o = run(table(rl(seg=1, encoder="增量")))
check("AB1 命中", codes(o) == {"AB1"}, str(codes(o)))
check("AB1 引两种编码器原话",
      "增量编码器类型及绝对值编码器类型" in line_of(o, "AB1"))
check("AB1 引支持此功能那句",
      "结合使用时，支持此功能" in line_of(o, "AB1"))

c, o = run(table(rl(seg=1, p29003="其它")))
check("AB2 命中", codes(o) == {"AB2"}, str(codes(o)))
check("AB2 引 P29003 原话",
      "P29003 = 0" in line_of(o, "AB2"))

c, o = run(table(rl(seg=1, p29250="其它")))
check("AB3 命中", codes(o) == {"AB3"}, str(codes(o)))
check("AB3 引 P29250 原话",
      "P29250 = 1" in line_of(o, "AB3"))

c, o = run(table(rl(seg=1, usssync="否")))
check("AB4 命中（地址）", codes(o) == {"AB4"}, str(codes(o)))
check("AB4 点名地址", "地址与 PLC 侧不一致" in line_of(o, "AB4"))
c, o = run(table(rl(seg=1, baud="其它")))
check("AB4 命中（波特率）", codes(o) == {"AB4"}, str(codes(o)))
check("AB4 点名波特率", "波特率不是 38400" in line_of(o, "AB4"))
c, o = run(table(rl(seg=1, frame="其它")))
check("AB4 命中（报文）", codes(o) == {"AB4"}, str(codes(o)))
check("AB4 点名报文", "报文不是 4 个 PKW 加 0 个 PZD" in line_of(o, "AB4"))
check("AB4 引 USS 注意原话",
      "需要对V90里的参数P29004设置一致的USS地址" in line_of(o, "AB4"))
c, o = run(table(rl(seg=1, usssync="否", baud="其它", frame="其它")))
check("AB4 三样都错时三项都点名",
      line_of(o, "AB4").count("、") >= 2, line_of(o, "AB4"))

c, o = run(table(rl(seg=1, enabled="否")))
check("AB5 命中", codes(o) == {"AB5"}, str(codes(o)))
check("AB5 引组态原话",
      "需启用从驱动器里读取1FL6伺服电机绝对值编码器的位置" in line_of(o, "AB5"))

c, o = run(table(rl(seg=1, calibrated="没做")))
check("AB6 命中", codes(o) == {"AB6"}, str(codes(o)))
check("AB6 引 ABS 原话",
      "r2521正确显示必须先将V90驱动器ABS" in line_of(o, "AB6"))

c, o = run(table(rl(seg=1, r2507="其它")))
check("AB7 命中（r2507 不对）", codes(o) == {"AB7"}, str(codes(o)))
check("AB7 第一种写法提「且」", "是「且」" in line_of(o, "AB7"))
c, o = run(table(rl(seg=1, dostate="其它")))
check("AB7 命中（DO 不对）", codes(o) == {"AB7"}, str(codes(o)))
check("AB7 第二种写法提只满足一半",
      "只满足一半" in line_of(o, "AB7"))
c, o = run(table(rl(seg=1, dostate="其它", r2507="其它")))
check("AB7 命中（两个都不对）", codes(o) == {"AB7"}, str(codes(o)))
check("AB7 第三种写法提两个都不满足",
      "两个条件都不满足" in line_of(o, "AB7"))

c, o = run(table(rl(seg=1, dpostake="直接读")))
check("AB8 命中", codes(o) == {"AB8"}, str(codes(o)))
check("AB8 引完成位原话",
      "需要采用完成位的上升沿转移该数值" in line_of(o, "AB8"))
check("AB8 也引「只在完成位=1 时有效」",
      "只在AXISx_ABSPOS 指令的完成位=1时有效" in line_of(o, "AB8"))

c, o = run(table(rl(seg=1, gear="其它值", measure="工程单位")))
check("AB9 命中", codes(o) == {"AB9"}, str(codes(o)))
check("AB9 引假设条件原话",
      "P29247 = 2^20=1048576" in line_of(o, "AB9"))

c, o = run(table(rl(seg=1, encoder="光电式")))
check("AB0 命中（编码器）", codes(o) == {"AB0"}, str(codes(o)))
c, o = run(table(rl(seg=1, dostate="不好说")))
check("AB0 命中（DO）", codes(o) == {"AB0"}, str(codes(o)))
c, o = run(table(rl(seg=1, frame="不知道多少")))
check("AB0 命中（报文）", codes(o) == {"AB0"}, str(codes(o)))
c, o = run(table(rl(seg=1, verdict="看情况")))
check("AB0 命中（结论）", codes(o) == {"AB0"}, str(codes(o)))
c, o = run(table(rl(seg=1, p29003="看情况")))
check("AB0 命中（P29003）", codes(o) == {"AB0"}, str(codes(o)))

# ================================================================ 4 链路串联
c, o = run(table(rl(seg=1, encoder="增量", enabled="否", p29003="其它")))
check("AB1 压 AB2 / AB5", codes(o) == {"AB1"}, str(codes(o)))
c, o = run(table(rl(seg=1, p29003="其它", p29250="其它", usssync="否")))
check("AB2 压 AB3 / AB4", codes(o) == {"AB2"}, str(codes(o)))
c, o = run(table(rl(seg=1, p29250="其它", usssync="否", enabled="否")))
check("AB3 压 AB4 / AB5", codes(o) == {"AB3"}, str(codes(o)))
c, o = run(table(rl(seg=1, usssync="否", enabled="否", calibrated="没做")))
check("AB4 压 AB5 / AB6", codes(o) == {"AB4"}, str(codes(o)))
c, o = run(table(rl(seg=1, enabled="否", calibrated="没做", r2507="其它")))
check("AB5 压 AB6 / AB7", codes(o) == {"AB5"}, str(codes(o)))
c, o = run(table(rl(seg=1, calibrated="没做", r2507="其它", dpostake="直接读")))
check("AB6 压 AB7 / AB8", codes(o) == {"AB6"}, str(codes(o)))
c, o = run(table(rl(seg=1, r2507="其它", dpostake="直接读", gear="其它值")))
check("AB7 压 AB8 / AB9", codes(o) == {"AB7"}, str(codes(o)))
c, o = run(table(rl(seg=1, dpostake="直接读", gear="其它值")))
check("AB8 压 AB9", codes(o) == {"AB8"}, str(codes(o)))
c, o = run(table(rl(seg=1, encoder="光电式", p29003="其它")))
check("AB0 压全部", codes(o) == {"AB0"}, str(codes(o)))

# ================================================================ 5 不误伤
c, o = run(table(rl(seg=1, measure="相对脉冲", gear="2^20")))
check("相对脉冲 + 默认齿轮比干净", c == 0 and codes(o) == set(),
      f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, measure="毫米")))
check("毫米也算工程单位但不报", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, dostate="没接", r2507="没读")))
check("DO 没接且没读 r2507 落盲区不报错", c == 2 and codes(o) == set(),
      f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, gear="没设")))
check("齿轮比没设落盲区不报 AB9", c == 2 and codes(o) == set(),
      f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, gear="其它值", measure="相对脉冲")))
check("相对脉冲 + 改过齿轮比落盲区",
      c == 2 and codes(o) == set() and "假设条件一个字没写" in o, f"{c}")

# ================================================================ 6 盲区
for seg, kw, name in [
    (1, dict(encoder="不确定"), "编码器类型"),
    (2, dict(enabled="不确定"), "组态开关"),
    (3, dict(calibrated="不确定"), "ABS 校准"),
    (4, dict(dostate="不确定"), "DO 状态"),
    (5, dict(r2507="没读"), "r2507"),
    (6, dict(dpostake="不确定"), "取值方式"),
    (7, dict(measure="不确定"), "测量系统"),
    (8, dict(gear="没设"), "电子齿轮比"),
    (9, dict(p29003="没设"), "P29003"),
    (10, dict(p29250="不确定"), "P29250"),
    (11, dict(usssync="不确定"), "USS 地址"),
    (12, dict(baud="不确定"), "USS 波特率"),
    (13, dict(frame="不确定"), "USS 报文长度"),
    (14, dict(verdict="不确定"), "结论"),
]:
    c, o = run(table(rl(seg=seg, **kw)))
    check(f"{name} 不确定退 2", c == 2, str(c))

c, o = run(table(rl(seg=1, dostate="没接", r2507="3")))
check("DO 没接却说 r2507=3 落矛盾盲区",
      c == 2 and "却填了 r2507 的值" in o, str(c))
c, o = run(table(rl(seg=1, dostate="没接", r2507="其它")))
check("DO 没接却说 r2507 是其它也落矛盾盲区",
      c == 2 and "却填了 r2507 的值" in o, str(c))
c, o = run(table(rl(seg=1, gear="其它值", measure="相对脉冲")))
check("相对脉冲那档的假设没写，落盲区",
      c == 2 and "相对脉冲那一档的公式" in o, str(c))

# ================================================================ 7 输出
c, o = run(table(rl(seg=1)))
check("干净表退 0", c == 0, str(c))
check("干净表有一句结论", "这一条链是通的" in o)
check("干净表仍然列边界", "边界：" in o)
c, o = run(table(rl(seg=1, encoder="增量")))
check("有问题退 1", c == 1, str(c))
c, o = run(table(rl(seg=1, verdict="不确定")))
check("只有盲区退 2", c == 2, str(c))
check("盲区段写明不是通过", "不是通过" in o)

c, o = run(table(rl(seg=2, encoder="增量"), rl(seg=1, p29003="其它")))
check("按行号排序", o.find("第 1 行") < o.find("第 2 行"),
      f"{o.find('第 1 行')} {o.find('第 2 行')}")
check("输出里没有 WARN", "[WARN]" not in o)

c, o = run(table(rl(seg=1, encoder="增量")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 10)
check("--json 有 codes", len(data["codes"]) == 10)
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "读 V90 绝对值编码器数值" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提六件事", "读得到吗" in o)
check("map 提四个值", "DO1 = 1、DO2 = 0、DO3 = 1、r2507 = 3" in o)
check("map 提完成位", "完成位的上升沿" in o)
check("map 提两种数据类型", "real" in o and "DINT" in o)
check("map 提 2^20", "2^20=1048576" in o)
check("map 列十条码", all(cc in o for cc in ab_chk.CHECK_CODES))
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有四段", "第一段" in o and "第四段" in o)
check("paths 提 X12", "X12" in o)
check("paths 提 r2521 无效时的处置", "提示用户当前r2521无效" in o)
check("paths 里没有粗体", "**" not in o)

# ================================================================ 8 demo
c, o = call("demo")
lines = [l for l in o.splitlines() if l.strip()]
check("demo 是 CSV", lines[0].startswith("段号,"))
check("demo 四十四行数据", len(lines) - 1 == 44, str(len(lines) - 1))
check("demo 十六列", all(len(l.split(",")) == 16 for l in lines))
c2, o2 = run(o)
check("demo 有问题退 1", c2 == 1, str(c2))
check("demo 二十二条问题", "问题 22 条" in o2, o2.splitlines()[0])
check("demo 十九条盲区", "盲区 19 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十条码", codes(o2) == set(ab_chk.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])

# ================================================================ 9 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ab_chk.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ab_chk.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ab_chk.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "电机编码器类型" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join(["段号,编码器,组态启用读取,ABS 校准,DO 状态,r2507,"
                       "D_Pos 取值,测量单位,电子齿轮比,P29003,P29250,USS 地址,"
                       "波特率,报文长度,判断,备注",
                       "1,绝对值,是,做了,1-0-1,3,完成位上升沿,工程单位,2^20,0,1,"
                       "是,38400,4PKW0PZD,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ab_chk.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "v90_abs_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "v90-abs.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提页号", "3397" in DOC)
check("参考页提四个值", "DO1=1,DO2=0和DO3=1且r2507=3" in DOC)
check("参考页记下相对脉冲那档没写假设", "假设条件一个字没写" in DOC)
check("参考页记下表格不完整", "没写是哪个参数号" in DOC)
check("参考页与 v5.90 那篇对照", "v5.90.0" in DOC)
check("十个码全部被测试命中过",
      set(ab_chk.CHECK_CODES) <= SEEN,
      str(sorted(set(ab_chk.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
