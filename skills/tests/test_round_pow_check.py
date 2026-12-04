#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_round_pow_check.py —— 取整与幂运算的写法与数值回归（纯离线）。

钉九类事：

1. 常量：六条码且只有 MA4 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」、
   容差 0.002、ln10 的值。
2. 数学：round_half_up 在 .5 上往远离 0 走（16.5→17、-16.5→-17）、
   trunc 在 .5 上向 0 走（16.5→16、-16.5→-16）、pow_value 复算官方三个例子。
3. 解析：算式（5的3次方 / 5^3 / 125开3次方 / 125开三次方 / 125的3次方根 /
   9开方 / lg5 / log10 5 / 以10为底5 / ln5 / 自然对数5 / 16.5取整 /
   10的n次方 认不出 / 符号算式认不出）、指令（ROUND / 四舍五入 / TRUNC / 截断 /
   舍去 / EXP / 自然指数 / LN / 自然对数 / LOG 不认 / POW 不认 / SQRT 不认）、
   数值（负数 / 汉字「三」/ 不确定 / 空 / 非数）、结论（否定先判）。
4. 逐码：MA0~MA5 每条单独命中一次，并核对文案引的官方原话。
5. 组合：MA1+MA5、MA3+MA5 可叠；MA0 命中后不再往下判；结论认不出的 MA0
   不挡 MA3，且同一行码号从小到大。
6. 取整专项：16.2 不报、16.5 用 ROUND 要 17、用 TRUNC 要 16、负数的 .5 两边都对。
7. 幂与对数专项：官方四个例子复算一致、误填 EXP(5) 得 148.413、
   没换底差 2.302585 倍、换了底不报。
8. 判不了与不误伤：want 空、lg 用 LN 但没填实际结果、16.2 却要 99、
   算式不确定；干净表退 0。
9. 输出与 demo：退 0/1/2/3、缺列报列名、`--json`、`--map`、gbk、带逗号字段、
   表头别名、`calc --expr`、`calc --selfcheck` 四条全对；demo 十五行九问题三判不了、
   六码全覆盖、WARN 只有 MA4。文档与编码：参考页引官方原话、有六条码表、有来源、
   有「不判什么」、写明 434 不引用；脚本纯 LF，参考页 CRLF。

跑法：python tests/test_round_pow_check.py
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
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import round_pow_check as rp  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "round-pow.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "round_pow_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="rpchk_"))
_n = [0]

HEAD = "设备,算式,用的指令,指令输入,期望结果,实际结果,结论,备注"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8") -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(text.encode(enc))
    return p


def R(obj="1号机", expr="5的3次方", cmd="EXP", inp="4.828314",
      want="125", actual="", verdict=""):
    # 默认是一行「算对了」的：IN 填的是 3*LN(5)，期望 125
    return (obj, expr, cmd, inp, want, actual, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = rp.load_rows(p)
    assert not err, err
    return rp.check(rs)


def codes(rows) -> list[str]:
    f, b, s = run(rows)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows) -> str:
    f, b, s = run(rows)
    return " | ".join(x["text"] for x in f)


def blinds(rows) -> list[str]:
    f, b, s = run(rows)
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = rp.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("六条码", rp.CHECK_CODES == tuple(f"MA{i}" for i in range(6)),
      str(rp.CHECK_CODES))
check("只有 MA4 是 WARN",
      [c for c in rp.CHECK_CODES if rp.SEVERITY[c] != "ERROR"] == ["MA4"],
      str([c for c in rp.CHECK_CODES if rp.SEVERITY[c] != "ERROR"]))
check("其余五条是 ERROR",
      all(rp.SEVERITY[c] == "ERROR" for c in rp.CHECK_CODES if c != "MA4"))
check("每条码都有说明", all(c in rp._CODE_DESC for c in rp.CHECK_CODES))
check("八条 BOUNDARY", len(rp.BOUNDARY) == 8, str(len(rp.BOUNDARY)))
check("BOUNDARY 没有粗体", all("**" not in b for b in rp.BOUNDARY))
check("BOUNDARY 没有裸「盲区」", all("盲区" not in b for b in rp.BOUNDARY))
check("容差是 0.002", rp.REL == 0.002, str(rp.REL))
check("ln10 的值", abs(rp.LN10 - 2.302585092994046) < 1e-12, str(rp.LN10))
check("四条指令", rp.CMDS == ("ROUND", "TRUNC", "EXP", "LN"), str(rp.CMDS))
check("六种算式类别", len({rp.KIND_POW, rp.KIND_ROOT, rp.KIND_LG,
                          rp.KIND_LN, rp.KIND_ROUND, rp.KIND_UNK}) == 6)

# ================================================================ 2 数学
print("---- 2 数学 ----")
check("四舍五入 16.5 → 17", rp.round_half_up(16.5) == 17, str(rp.round_half_up(16.5)))
check("四舍五入 16.2 → 16", rp.round_half_up(16.2) == 16)
check("四舍五入 16.8 → 17", rp.round_half_up(16.8) == 17)
check("四舍五入 -16.5 → -17", rp.round_half_up(-16.5) == -17,
      str(rp.round_half_up(-16.5)))
check("截断 16.5 → 16", rp.trunc(16.5) == 16, str(rp.trunc(16.5)))
check("截断 16.8 → 16", rp.trunc(16.8) == 16)
check("截断 -16.5 → -16", rp.trunc(-16.5) == -16, str(rp.trunc(-16.5)))
check("截断 16.2 → 16", rp.trunc(16.2) == 16)
check("16.2 两条一样", rp.round_half_up(16.2) == rp.trunc(16.2))
check("16.5 两条差 1", rp.round_half_up(16.5) - rp.trunc(16.5) == 1)
check("5 的 3 次方 = 125", abs(rp.pow_value(5, 3) - 125) < 1e-9,
      str(rp.pow_value(5, 3)))
check("125 开 3 次方 = 5", abs(rp.pow_value(125, 1 / 3) - 5) < 1e-9,
      str(rp.pow_value(125, 1 / 3)))
check("5 的 1.5 次方 = 11.18034", abs(rp.pow_value(5, 1.5) - 11.18034) < 1e-5,
      str(rp.pow_value(5, 1.5)))
check("e 的 5 次方 = 148.413159", abs(math.exp(5) - 148.413159) < 1e-6)
check("lg5 = 0.698970", abs(math.log10(5) - 0.69897) < 1e-6)
check("ln5 = 1.609438", abs(math.log(5) - 1.609438) < 1e-6)
check("ln5 与 lg5 差 ln10 倍", abs(math.log(5) / math.log10(5) - rp.LN10) < 1e-9)

# ================================================================ 3 解析
print("---- 3 解析 ----")
e = rp.parse_expr("5的3次方")[0]
check("算式 5的3次方", e["kind"] == rp.KIND_POW and e["x"] == 5 and e["y"] == 3,
      str(e))
check("算式 5^3", rp.parse_expr("5^3")[0]["y"] == 3)
check("算式 5的三次方（汉字）", rp.parse_expr("5的三次方")[0]["y"] == 3,
      str(rp.parse_expr("5的三次方")))
e = rp.parse_expr("125开3次方")[0]
check("算式 125开3次方", e["kind"] == rp.KIND_ROOT and abs(e["y"] - 1 / 3) < 1e-9,
      str(e))
check("算式 125开三次方", rp.parse_expr("125开三次方")[0]["n"] == 3)
e = rp.parse_expr("125的3次方根")[0]
check("算式 125的3次方根", e["kind"] == rp.KIND_ROOT and e["n"] == 3, str(e))
check("算式 9开方 是 2 次方根", rp.parse_expr("9开方")[0]["y"] == 0.5)
check("算式 9开平方 是 2 次方根", rp.parse_expr("9开平方")[0]["y"] == 0.5)
e = rp.parse_expr("lg5")[0]
check("算式 lg5", e["kind"] == rp.KIND_LG and e["x"] == 5, str(e))
check("算式 log10 5", rp.parse_expr("log10 5")[0]["kind"] == rp.KIND_LG)
check("算式 以10为底5", rp.parse_expr("以10为底5")[0]["kind"] == rp.KIND_LG)
check("算式 ln5", rp.parse_expr("ln5")[0]["kind"] == rp.KIND_LN)
check("算式 自然对数5", rp.parse_expr("自然对数5")[0]["kind"] == rp.KIND_LN)
e = rp.parse_expr("16.5取整")[0]
check("算式 16.5取整", e["kind"] == rp.KIND_ROUND and e["x"] == 16.5, str(e))
check("算式 -8开2次方 带负号", rp.parse_expr("-8开2次方")[0]["x"] == -8)
check("算式 10的n次方 认不出", rp.parse_expr("10的n次方")[0] is None,
      str(rp.parse_expr("10的n次方")))
check("算式 符号算式认不出", rp.parse_expr("10的(n-3)次方")[0] is None)
check("算式 空着报错", rp.parse_expr("")[0] is None and "空着" in rp.parse_expr("")[1])
check("算式 认不出报错", rp.parse_expr("算个数")[0] is None
      and "认不出" in rp.parse_expr("算个数")[1])
check("算式 不确定", rp.parse_expr("不确定")[0]["kind"] == rp.KIND_UNK)

check("指令 ROUND", rp.parse_cmd("ROUND") == (rp.CMD_ROUND, None))
check("指令 四舍五入", rp.parse_cmd("四舍五入") == (rp.CMD_ROUND, None))
check("指令 TRUNC", rp.parse_cmd("TRUNC") == (rp.CMD_TRUNC, None))
check("指令 截断", rp.parse_cmd("截断") == (rp.CMD_TRUNC, None))
check("指令 舍去", rp.parse_cmd("舍去小数") == (rp.CMD_TRUNC, None))
check("指令 EXP", rp.parse_cmd("EXP") == (rp.CMD_EXP, None))
check("指令 自然指数", rp.parse_cmd("自然指数") == (rp.CMD_EXP, None))
check("指令 LN", rp.parse_cmd("LN") == (rp.CMD_LN, None))
check("指令 自然对数", rp.parse_cmd("自然对数") == (rp.CMD_LN, None))
check("指令 LOG 不认（不断言不存在）",
      rp.parse_cmd("LOG")[0] is None and "不判有没有" in rp.parse_cmd("LOG")[1],
      str(rp.parse_cmd("LOG")))
check("指令 POW 不认", rp.parse_cmd("POW")[0] is None)
check("指令 SQRT 不认", rp.parse_cmd("SQRT")[0] is None)
check("指令 空着报错", rp.parse_cmd("")[0] is None and "空着" in rp.parse_cmd("")[1])
check("指令 不确定判不了", rp.parse_cmd("不确定")[0] is None)

check("数值 16.5", rp.parse_num("16.5") == (16.5, None))
check("数值 -8", rp.parse_num("-8") == (-8.0, None))
check("数值 汉字三", rp.parse_num("三") == (3.0, None), str(rp.parse_num("三")))
check("数值 空着算不确定", rp.parse_num("") == (rp.UNK, None))
check("数值 不确定", rp.parse_num("不确定") == (rp.UNK, None))
check("数值 非数报错", rp.parse_num("十六")[0] is None
      and "不是一个数" in rp.parse_num("十六")[1])

check("结论 正常", rp.parse_verdict("正常") == (rp.VD_OK, None))
check("结论 有问题", rp.parse_verdict("有问题") == (rp.VD_BAD, None))
check("结论 不正常 否定先判", rp.parse_verdict("不正常") == (rp.VD_BAD, None))
check("结论 不对 否定先判", rp.parse_verdict("不对") == (rp.VD_BAD, None))
check("结论 空着不判", rp.parse_verdict("") == (None, None))
check("结论 不确定", rp.parse_verdict("不确定") == (rp.VD_UNK, None))
check("结论 认不出", rp.parse_verdict("大概吧")[0] is None)

check("搭配 幂 + EXP", rp._fits(rp.KIND_POW, rp.CMD_EXP) is True)
check("搭配 幂 + LN 不搭", rp._fits(rp.KIND_POW, rp.CMD_LN) is False)
check("搭配 幂 + ROUND 不搭", rp._fits(rp.KIND_POW, rp.CMD_ROUND) is False)
check("搭配 开方 + EXP", rp._fits(rp.KIND_ROOT, rp.CMD_EXP) is True)
check("搭配 常用对数 + LN", rp._fits(rp.KIND_LG, rp.CMD_LN) is True)
check("搭配 常用对数 + ROUND 不搭", rp._fits(rp.KIND_LG, rp.CMD_ROUND) is False)
check("搭配 取整 + ROUND", rp._fits(rp.KIND_ROUND, rp.CMD_ROUND) is True)
check("搭配 取整 + TRUNC", rp._fits(rp.KIND_ROUND, rp.CMD_TRUNC) is True)
check("搭配 取整 + EXP 不搭", rp._fits(rp.KIND_ROUND, rp.CMD_EXP) is False)

# ================================================================ 4 逐码
print("---- 4 逐码 ----")
check("MA0 设备空着", codes([R(obj="")]) == ["MA0"], str(codes([R(obj="")])))
check("MA0 算式认不出", codes([R(expr="算个数")]) == ["MA0"])
check("MA0 指令认不出", codes([R(cmd="LOG")]) == ["MA0"])
check("MA0 数值认不出", codes([R(want="一百")]) == ["MA0"])
check("MA0 指令与算式不搭", codes([R(cmd="ROUND")]) == ["MA0"],
      str(codes([R(cmd="ROUND")])))
check("MA0 结论认不出", codes([R(verdict="大概吧")]) == ["MA0"])

check("MA1 底数填进 EXP", codes([R(inp="5", want="125")]) == ["MA1"],
      str(codes([R(inp="5", want="125")])))
check("MA1 实际值是 e 的底数次方",
      codes([R(inp="不确定", actual="148.413159", want="125")]) == ["MA1"],
      str(codes([R(inp="不确定", actual="148.413159", want="125")])))
check("MA1 文案说 IN 要填指数", "IN 要填指数，不是底数" in texts(
    [R(inp="5", want="125")]))
check("MA1 文案给正确写法", "EXP(3*LN(5))" in texts([R(inp="5", want="125")]))
check("MA1 文案点出 148.413159", "148.413159" in texts([R(inp="5", want="125")]))
check("MA1 文案说不报错", "差这么多也不报错" in texts([R(inp="5", want="125")]))
check("MA1 填对了不报", codes([R()]) == [])

check("MA2 没换底", codes([R(expr="lg5", cmd="LN", inp="5", want="0.69897",
                            actual="1.609438")]) == ["MA2"],
      str(codes([R(expr="lg5", cmd="LN", inp="5", want="0.69897",
                   actual="1.609438")])))
check("MA2 文案说差 ln10 倍", "2.302585" in texts(
    [R(expr="lg5", cmd="LN", inp="5", want="0.69897", actual="1.609438")]))
check("MA2 文案给换底写法", "LN(5)/LN(10)" in texts(
    [R(expr="lg5", cmd="LN", inp="5", want="0.69897", actual="1.609438")]))
check("MA2 换了底不报", codes([R(expr="lg5", cmd="LN", inp="5",
                                 want="0.69897", actual="0.69897")]) == [])

check("MA3 ROUND 却要截断", codes([R(expr="16.5取整", cmd="ROUND", inp="16.5",
                                      want="16")]) == ["MA3"])
check("MA3 TRUNC 却要四舍五入", codes([R(expr="16.5取整", cmd="TRUNC", inp="16.5",
                                        want="17")]) == ["MA3"])
check("MA3 文案引官方 16.5 例子", "VD10=16.5" in texts(
    [R(expr="16.5取整", cmd="ROUND", inp="16.5", want="16")]))

check("MA4 对 0 取对数", codes([R(expr="ln0", cmd="LN", inp="0", want="不确定")])
      == ["MA4"])
check("MA4 对负数取常用对数",
      codes([R(expr="lg-5", cmd="LN", inp="不确定", want="不确定")]) == ["MA4"],
      str(codes([R(expr="lg-5", cmd="LN", inp="不确定", want="不确定")])))
check("MA4 负数开偶次方", codes([R(expr="-8开2次方", inp="不确定",
                                   want="不确定")]) == ["MA4"])
check("负数开奇次方不报 MA4", codes([R(expr="-8开3次方", inp="不确定",
                                      want="不确定")]) == [],
      str(codes([R(expr="-8开3次方", inp="不确定", want="不确定")])))
check("MA4 是 WARN", run([R(expr="ln0", cmd="LN", inp="0", want="不确定")])[0][0]
      ["severity"] == "WARN")
check("MA4 文案说官方没写越界返回什么", "没写越界时指令返回什么" in texts(
    [R(expr="ln0", cmd="LN", inp="0", want="不确定")]))

check("MA5 结论正常但有问题", codes([R(expr="16.5取整", cmd="TRUNC", inp="16.5",
                                      want="17", verdict="正常")]) == ["MA3", "MA5"],
      str(codes([R(expr="16.5取整", cmd="TRUNC", inp="16.5", want="17",
                   verdict="正常")])))
check("MA5 文案说结论要改", "结论要么改成" in texts(
    [R(expr="16.5取整", cmd="TRUNC", inp="16.5", want="17", verdict="正常")]))

# ================================================================ 5 组合
print("---- 5 组合 ----")
check("MA1+MA5 可叠", codes([R(inp="5", want="125", verdict="正常")])
      == ["MA1", "MA5"], str(codes([R(inp="5", want="125", verdict="正常")])))
check("MA0 命中就停", codes([R(obj="", cmd="ROUND")]) == ["MA0"])
check("MA0 指令不搭就停", codes([R(cmd="ROUND", verdict="正常")]) == ["MA0"])
check("MA0 结论认不出不挡 MA3",
      codes([R(expr="16.5取整", cmd="ROUND", inp="16.5", want="16",
               verdict="大概吧")]) == ["MA0", "MA3"],
      str(codes([R(expr="16.5取整", cmd="ROUND", inp="16.5", want="16",
                   verdict="大概吧")])))
check("同一行码号从小到大",
      codes([R(expr="16.5取整", cmd="TRUNC", inp="16.5", want="17",
               verdict="正常")]) == ["MA3", "MA5"])

# ================================================================ 6 取整专项
print("---- 6 取整专项 ----")
check("16.2 用 TRUNC 要 16 不报", codes([R(expr="16.2取整", cmd="TRUNC",
                                          inp="16.2", want="16")]) == [])
check("16.2 用 ROUND 要 16 不报", codes([R(expr="16.2取整", cmd="ROUND",
                                          inp="16.2", want="16")]) == [])
check("16.5 用 ROUND 要 17 不报", codes([R(expr="16.5取整", cmd="ROUND",
                                          inp="16.5", want="17")]) == [])
check("16.5 用 TRUNC 要 16 不报", codes([R(expr="16.5取整", cmd="TRUNC",
                                          inp="16.5", want="16")]) == [])
check("16.8 用 ROUND 要 17 不报", codes([R(expr="16.8取整", cmd="ROUND",
                                          inp="16.8", want="17")]) == [])
check("-16.5 用 ROUND 要 -17 不报", codes([R(expr="-16.5取整", cmd="ROUND",
                                           inp="-16.5", want="-17")]) == [],
      str(codes([R(expr="-16.5取整", cmd="ROUND", inp="-16.5", want="-17")])))
check("-16.5 用 TRUNC 要 -16 不报", codes([R(expr="-16.5取整", cmd="TRUNC",
                                           inp="-16.5", want="-16")]) == [],
      str(codes([R(expr="-16.5取整", cmd="TRUNC", inp="-16.5", want="-16")])))
check("-16.5 用 ROUND 要 -16 报 MA3", codes([R(expr="-16.5取整", cmd="ROUND",
                                             inp="-16.5", want="-16")]) == ["MA3"])

# ================================================================ 7 幂与对数专项
print("---- 7 幂与对数专项 ----")
check("官方例子 5 的 3 次方填对不报", codes([R()]) == [])
check("官方例子 125 开 3 次方填对不报",
      codes([R(expr="125开3次方", inp="1.609438", want="5", actual="5")]) == [])
check("官方例子 5 的 1.5 次方填对不报",
      codes([R(expr="5的1.5次方", inp="2.414157", want="11.18034",
               actual="11.18034")]) == [],
      str(codes([R(expr="5的1.5次方", inp="2.414157", want="11.18034",
                   actual="11.18034")])))
check("开方用 EXP 才对，用 ROUND 不搭",
      codes([R(expr="125开3次方", cmd="ROUND", inp="1.609438", want="5")])
      == ["MA0"])
check("lg5 换了底不报", codes([R(expr="lg5", cmd="LN", inp="5",
                                 want="0.69897", actual="0.69897")]) == [])
check("ln5 直接用 LN 不报", codes([R(expr="ln5", cmd="LN", inp="5",
                                    want="1.609438", actual="1.609438")]) == [])
check("lg5 差 2.302585 倍才算 MA2",
      codes([R(expr="lg5", cmd="LN", inp="5", want="0.69897",
               actual="0.69897")]) == [])

# ================================================================ 8 判不了与不误伤
print("---- 8 判不了与不误伤 ----")
check("want 空着判不了", len(blinds([R(want="")])) == 1,
      str(blinds([R(want="")])))
check("want 空着说没填期望", "没填「期望结果」" in blinds([R(want="")])[0])
check("lg 用 LN 没填实际结果判不了",
      "看不出有没有做换底" in blinds([R(expr="lg5", cmd="LN", inp="5",
                                        want="0.69897")])[0],
      str(blinds([R(expr="lg5", cmd="LN", inp="5", want="0.69897")])))
check("16.2 却要 99 判不了（问题不在取整上）",
      any("问题不在取整上" in b for b in blinds(
          [R(expr="16.2取整", cmd="ROUND", inp="16.2", want="99")])),
      str(blinds([R(expr="16.2取整", cmd="ROUND", inp="16.2", want="99")])))
check("算式不确定判不了", len(blinds([R(expr="不确定")])) == 1)
check("算式不确定不报码", codes([R(expr="不确定")]) == [],
      str(codes([R(expr="不确定")])))
check("幂用 LN 不搭报 MA0", codes([R(cmd="LN")]) == ["MA0"],
      str(codes([R(cmd="LN")])))

clean = [R(obj="1号机"), R(obj="2号机", expr="16.5取整", cmd="ROUND",
                           inp="16.5", want="17"),
         R(obj="3号机", expr="lg5", cmd="LN", inp="5", want="0.69897",
           actual="0.69897"),
         R(obj="4号机", expr="16.2取整", cmd="TRUNC", inp="16.2", want="16",
           verdict="正常")]
f, b, s = run(clean)
check("干净表没有问题", f == [], str([x["code"] for x in f]))
check("干净表没有判不了", b == [], str(b))
p = write(csv_of(clean))
c0, out0 = run_main(["check", str(p)])
check("干净表退 0", c0 == 0, f"code={c0}")
check("干净表说这几行是通的", "这几行是通的" in out0)
check("干净表也说清只是自洽", "只是说这张表里的算式与数值自洽" in out0)
check("干净表点出 .5 边界", "16.5 这种 .5 边界也对得上" in out0)

# ================================================================ 9 输出与 demo
print("---- 9 输出与 demo ----")
p1 = write(csv_of([R(inp="5", want="125")]))
c1, out1 = run_main(["check", str(p1)])
check("有问题退 1", c1 == 1, f"code={c1}")
check("问题行带码号与行号", "MA1 第 1 行" in out1, out1[:80])
check("输出有边界节", "边界：" in out1)
check("输出边界八条", out1.count("  · ") >= 8, str(out1.count("  · ")))

p2 = write(csv_of([R(want="")]))
c2, out2 = run_main(["check", str(p2)])
check("只判不了退 2", c2 == 2, f"code={c2}")
check("判不了不说通过", "不是通过，是没依据" in out2)

p_warn = write(csv_of([R(obj="1号机", expr="ln0", cmd="LN", inp="0",
                         want="不确定"),
                       R(obj="2号机", inp="5", want="125")]))
cw, outw = run_main(["check", str(p_warn)])
check("MA4 是 WARN 排在 ERROR 之后（跨行）",
      outw.index("MA1 第 2 行") < outw.index("MA4 第 1 行"),
      outw[outw.index("问题："):outw.index("问题：") + 120])

c3, out3 = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", c3 == 3, f"code={c3}")
check("文件不存在有提示", "文件不存在" in out3)
check("文件不存在不抛栈", "Traceback" not in out3)

c4, out4 = run_main(["check", str(write(""))])
check("空文件退 3", c4 == 3, f"code={c4}")
check("空文件提示没内容", "没有内容" in out4)

c5, out5 = run_main(["check", str(write(HEAD + "\n"))])
check("只有表头退 3", c5 == 3, f"code={c5}")
check("只有表头提示没数据行", "没有数据行" in out5)

bad_head = "设备,算式,指令输入,期望结果,实际结果,结论"
c6, out6 = run_main(["check", str(write(
    bad_head + "\n1号机,5的3次方,4.828314,125,,\n"))])
check("缺列退 3", c6 == 3, f"code={c6}")
check("缺列报列名", "用的指令" in out6, out6[:80])
check("缺列说看 map", "map" in out6)

p7 = write(csv_of([R(inp="5", want="125")]))
c7, out7 = run_main(["check", str(p7), "--json"])
d = json.loads(out7)
check("--json 可解析", isinstance(d, dict))
check("--json 有 rows", d["rows"] == 1, str(d.get("rows")))
check("--json 有 findings", len(d["findings"]) == 1, str(len(d["findings"])))
check("--json 有 blind", d["blind"] == [])
check("--json 有 boundary", len(d["boundary"]) == 8)
check("--json 有 codes", d["codes"]["MA4"] == "WARN")
check("--json 每条有 severity", all("severity" in x for x in d["findings"]))
check("--json 每条有 where", all("where" in x for x in d["findings"]))

c8, out8 = run_main(["check", str(p7), "--map"])
check("--map 有前置说明", "两条取整、两条指数对数" in out8)
check("--map 排在结论前面", out8.index("两条取整") < out8.index("核对 1 行"))

rs9, err9 = rp.load_rows(write(csv_of([R()]), enc="gbk"))
check("gbk 能读", err9 == "", err9)
check("gbk 读出来还是 1 行", len(rs9) == 1, str(len(rs9)))

comma = HEAD + '\n1号机,"5的3次方,按官方写法",EXP,4.828314,125,,正常,\n'
rs10, err10 = rp.load_rows(write(comma))
check("带逗号字段能读", err10 == "", err10)
check("带逗号字段没串列", rs10 and rs10[0].get("cmd") == "EXP",
      str(rs10[0].get("cmd") if rs10 else ""))

alias = "机台,要算的,助记符,输入,期望,实际,结论"
rs11, err11 = rp.load_rows(write(alias + "\n1号机,5的3次方,EXP,5,125,,\n"))
check("表头别名能认", err11 == "", err11)
c11, out11 = run_main(["check", str(write(alias + "\n1号机,5的3次方,EXP,5,125,,\n"))])
check("别名表能判出 MA1", c11 == 1 and "MA1" in out11, f"code={c11}")

c12, out12 = run_main(["calc", "--expr", "5的3次方"])
check("calc 退 0", c12 == 0, f"code={c12}")
check("calc 给正确写法", "EXP(3*LN(5))" in out12)
check("calc 给结果 125", "125.000000" in out12)
check("calc 给误填值", "148.413159" in out12)
check("calc 算式认不出退 3", run_main(["calc", "--expr", "算个数"])[0] == 3)
check("calc 不给参数退 3", run_main(["calc"])[0] == 3)
c13, out13 = run_main(["calc", "--expr", "16.5取整"])
check("calc 取整给两条结果", "ROUND：17" in out13 and "TRUNC：16" in out13, out13)
check("calc 取整说分岔", "分岔" in out13)
c14, out14 = run_main(["calc", "--expr", "16.2取整"])
check("calc 16.2 说两条一样", "两条指令结果一样" in out14, out14)
c15, out15 = run_main(["calc", "--selfcheck"])
check("selfcheck 退 0", c15 == 0, f"code={c15}")
check("selfcheck 四条全对", "四条对上 4 条" in out15, out15)
check("selfcheck 不出现 FAIL", "[FAIL]" not in out15)

c16, out16 = run_main(["map"])
check("map 退 0", c16 == 0)
check("map 有六条码", all(f"  {c}" in out16 for c in rp.CHECK_CODES))
check("map 有判定先后", "MA0 → MA1 → MA2 → MA3 → MA4 → MA5" in out16)
check("map 说 MA0 命中就停", "MA0 命中后这一行不再往下判" in out16)
check("map 写 .5 分岔", "唯一分歧" in out16)
c17, out17 = run_main(["paths"])
check("paths 退 0", c17 == 0)
check("paths 有四步", all(x in out17 for x in ("第 1 步", "第 2 步", "第 3 步", "第 4 步")))
check("paths 说四步都对只报判不了", "只报判不了" in out17)

p_demo = write(rp._demo_text())
drows, derr = rp.load_rows(p_demo)
check("demo 能读", derr == "", derr)
check("demo 表头与测试一致", rp._DEMO_HEADER == HEAD, rp._DEMO_HEADER)
check("demo 十五行", len(drows) == 15, str(len(drows)))
df, dbl, dst = rp.check(drows)
check("demo 九条问题", len(df) == 9, str(len(df)))
check("demo 三条判不了", len(dbl) == 3, str(len(dbl)))
check("demo 六条码全覆盖", {x["code"] for x in df} == set(rp.CHECK_CODES),
      str(sorted({x["code"] for x in df})))
check("demo WARN 只有 MA4",
      sorted({x["code"] for x in df if x["severity"] == "WARN"}) == ["MA4"],
      str(sorted({x["code"] for x in df if x["severity"] == "WARN"})))
c18, out18 = run_main(["check", str(p_demo)])
check("demo 退 1", c18 == 1, f"code={c18}")
check("demo 统计行对得上",
      "核对 15 行（幂与开方 6 行 / 对数 4 行 / 取整 4 行 / "
      "前提不成立或没能分类 1 行），问题 9 条，没查出问题但判不了 3 条" in out18,
      out18[:130])
check("demo 每条备注里写的码都报了",
      all(any(x["code"] == c and x["row"] == r for x in df)
          for c, r in (("MA1", 2), ("MA2", 3), ("MA3", 5), ("MA3", 6),
                       ("MA5", 6), ("MA4", 10), ("MA4", 11), ("MA0", 12),
                       ("MA0", 15))),
      str([(x["code"], x["row"]) for x in df]))
check("demo 干净行没被误报",
      not any(x["row"] in (1, 4, 7, 8, 9) for x in df),
      str([(x["code"], x["row"]) for x in df if x["row"] in (1, 4, 7, 8, 9)]))

check("参考页引「采用四舍五入的原则」", "采用四舍五入的原则" in DOC)
check("参考页引「舍去小数位取整的原则」", "舍去小数位取整的原则" in DOC)
check("参考页引 16.5 官方例子", "ROUND 得 17、TRUNC 得 16" in DOC)
check("参考页引 EXP 官方原话", "IN 输入端填写转换后的指数位置的值" in DOC)
check("参考页引官方 125", "125" in DOC)
check("参考页引官方 11.18034", "11.18034" in DOC)
check("参考页引 148.413", "148.413" in DOC)
check("参考页引 2.302585", "2.302585" in DOC)
check("参考页写换底公式", "lg5 = ln5/ln10" in DOC or "lg5=ln5/ln10" in DOC)
check("参考页有六条码表", all(f"| **{c}** |" in DOC for c in rp.CHECK_CODES))
check("参考页有来源节", "## 九、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页写明 434 不引用", "materialaggregation_434" in DOC and "不引用" in DOC)
check("参考页引官方自我提醒", "抛砖引玉" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100 and
      DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本引用官方页码", "materialaggregation_433" in SRC
      and "materialaggregation_436" in SRC)

check("六条码都被测到过", set(rp.CHECK_CODES) <= SEEN,
      str(sorted(set(rp.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
