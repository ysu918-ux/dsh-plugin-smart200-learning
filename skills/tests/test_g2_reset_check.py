#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_reset_check.py —— 单轴错误复位（MC_Reset）核对的回归（纯离线）。

钉十一类事：

1. **常量**：四个轴状态、起点 `ErrorStop`、两个终点、两条复位指令、四条范围外的
   管理指令、三种轴角色、三种期望状态、两种 `EN` 写法、两种 `Execute` 写法、五种
   期望结果、十条码与七 ERROR 三 WARN 的分布、九条 BOUNDARY、十六列别名齐全。
2. **解析**：轴状态（`ErrorStop` 先于 `Standstill` 判）、指令（范围外认得但不判、
   不认识的 MC 名报错）、轴角色（「组」「成员」判组成员、「独立」「单轴」判独立）、
   期望状态、`EN` 写法（`SM0.0` 与「一直」都算常 ON）、`Execute` 写法（「上升沿」
   算沿）、五种期望结果（「清…Error」要先于「跑」判）、结论、布尔与留空。
3. **逐码**：RE0~RE9 每条单独命中一次，并核对文案引的官方原话。
4. **RE1 两条分支**：独立轴用 `MC_GroupReset`、轴组成员用 `MC_Reset`，两边各报一次；
   组复位对组、独立轴用单轴复位都干净。
5. **RE4 / RE5 / RE6 互斥**：三条都读「期望结果」，同一行不会都报。
6. **判定顺序** RE0 → RE1 → RE7 → RE2 → RE3 → RE5 → RE4 → RE8 → RE6 → RE9，
   一行只报第一处。
7. **盲区**：没填轴状态 / `Error` / 指令 / 轴角色 / 期望结果 / 结论、范围外的指令、
   期望成功却没填源头、期望 `Standstill` 却没填 `Enable`、填「不确定」。
8. **留空不落盲区**：`EN` / `Execute` / 「有没有指令在跑」/ 期望状态 / `Enable` /
   没等 `Done` 这几列。
9. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前、行号按数字排、`--json`
   与 `--map` 可用。
10. **demo 25 行**覆盖全部十个码并有七条盲区；`states` 打出四个状态与两条指令的
    差别。
11. **读表**与**文档一致**与**只读**。

跑法：python tests/test_g2_reset_check.py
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

import g2_reset_check as re_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-reset.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_reset_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="rechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "当前轴状态", "Error 输出", "ErrorID", "EN 写法", "Execute 写法",
        "上一条运动指令还在跑", "用哪条指令", "这条轴是", "复位后期望状态",
        "MC_Power 的 Enable", "错误源头消除没有", "复位后没等 Done 就下指令",
        "期望结果", "结论", "备注"]
ORDER = ["seg", "state", "err", "errorid", "en", "exec", "running", "cmd",
         "role", "want", "enable", "source", "early", "expect", "verdict",
         "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = re_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(RE\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = re_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", state="ErrorStop", err="是", errorid="16#2001", en="常ON",
            exec="沿", running="否", cmd="MC_Reset", role="独立轴",
            want="Standstill", enable="是", source="是", early="否",
            expect="能重新使能", verdict="正常", note="")


def r(*args: str, **kw):
    """一条复位行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四个轴状态加不确定",
      re_chk.STATES == ("ErrorStop", "Standstill", "Disabled", "Stopping",
                        "不确定"), str(re_chk.STATES))
check("复位起点是 ErrorStop", re_chk.RESET_FROM == "ErrorStop")
check("复位终点有两个",
      re_chk.RESET_TO == ("Standstill", "Disabled"), str(re_chk.RESET_TO))
check("只判两条复位指令",
      re_chk.CMDS == ("MC_Reset", "MC_GroupReset"), str(re_chk.CMDS))
check("范围外四条管理指令", len(re_chk.ROUTED) == 4, str(len(re_chk.ROUTED)))
check("范围外的指令都有归属",
      all(len(v) > 10 for v in re_chk.ROUTED.values()))
check("MC_Power 指给 power",
      "g2_power_check.py" in re_chk.ROUTED["MC_Power"])
check("MC_GroupEnable 指给 group_enable",
      "g2_group_enable_check.py" in re_chk.ROUTED["MC_GroupEnable"])
check("MC_GroupDisable 指给 group_enable",
      "g2_group_enable_check.py" in re_chk.ROUTED["MC_GroupDisable"])
check("MC_Home 指给 home", "g2_home_check.py" in re_chk.ROUTED["MC_Home"])
check("三种轴角色",
      re_chk.ROLES == ("独立轴", "轴组成员", "不确定"), str(re_chk.ROLES))
check("三种期望状态",
      re_chk.WANTS == ("Standstill", "Disabled", "不确定"), str(re_chk.WANTS))
check("两种 EN 写法加不确定",
      re_chk.EN_STYLES == ("常ON", "脉冲", "不确定"), str(re_chk.EN_STYLES))
check("两种 Execute 写法加不确定",
      re_chk.EXEC_STYLES == ("沿", "电平", "不确定"), str(re_chk.EXEC_STYLES))
check("五种期望结果",
      re_chk.EXPECTS == ("能重新使能", "复位完就能跑",
                         "顺手清掉 MC_Power 的 Error", "错误自动消失",
                         "不确定"), str(re_chk.EXPECTS))
check("三种结论", re_chk.VERDICTS == ("正常", "有风险", "不确定"))
check("十条码", len(re_chk.CHECK_CODES) == 10, str(re_chk.CHECK_CODES))
check("码是 RE0 到 RE9",
      re_chk.CHECK_CODES == tuple(f"RE{i}" for i in range(10)))
check("RE0 是 ERROR", re_chk.SEVERITY["RE0"] == "ERROR")
check("RE1 是 ERROR", re_chk.SEVERITY["RE1"] == "ERROR")
check("RE2 是 ERROR", re_chk.SEVERITY["RE2"] == "ERROR")
check("RE3 是 ERROR", re_chk.SEVERITY["RE3"] == "ERROR")
check("RE4 是 ERROR", re_chk.SEVERITY["RE4"] == "ERROR")
check("RE5 是 ERROR", re_chk.SEVERITY["RE5"] == "ERROR")
check("RE6 是 WARN", re_chk.SEVERITY["RE6"] == "WARN")
check("RE7 是 ERROR", re_chk.SEVERITY["RE7"] == "ERROR")
check("RE8 是 WARN", re_chk.SEVERITY["RE8"] == "WARN")
check("RE9 是 WARN", re_chk.SEVERITY["RE9"] == "WARN")
check("七条 ERROR 三条 WARN",
      sum(1 for c in re_chk.CHECK_CODES if re_chk.SEVERITY[c] == "ERROR") == 7)
check("每个码都有说明", all(c in re_chk._CODE_DESC for c in re_chk.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in re_chk._CODE_DESC.values()))
check("说明里没有裸「盲区」",
      not any("盲区" in v for v in re_chk._CODE_DESC.values()))
check("BOUNDARY 九条", len(re_chk.BOUNDARY) == 9, str(len(re_chk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      not any("盲区" in b for b in re_chk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in re_chk.BOUNDARY))
check("BOUNDARY 说清 Standstill 或 Disabled 是推的",
      any("inferred" in b for b in re_chk.BOUNDARY))
check("BOUNDARY 说清不解释 ErrorID",
      any("ErrorID 码表" in b for b in re_chk.BOUNDARY))
check("BOUNDARY 把轴组复位指给 group_enable",
      any("g2_group_enable_check.py" in b for b in re_chk.BOUNDARY))
check("十六列别名都齐",
      set(re_chk.COL_ALIAS) == set(ORDER),
      str(set(re_chk.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in re_chk.COL_ALIAS.values()))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("轴状态：ErrorStop",
      re_chk.parse_state("ErrorStop") == ("ErrorStop", None))
check("轴状态：错误停止 也认",
      re_chk.parse_state("错误停止") == ("ErrorStop", None))
check("轴状态：故障 也认",
      re_chk.parse_state("故障") == ("ErrorStop", None))
check("轴状态：Standstill",
      re_chk.parse_state("Standstill") == ("Standstill", None))
check("轴状态：静止 也认",
      re_chk.parse_state("静止") == ("Standstill", None))
check("轴状态：Disabled",
      re_chk.parse_state("Disabled") == ("Disabled", None))
check("轴状态：禁用 也认",
      re_chk.parse_state("禁用") == ("Disabled", None))
check("轴状态：Stopping",
      re_chk.parse_state("Stopping") == ("Stopping", None))
check("轴状态：停止中 也认",
      re_chk.parse_state("停止中") == ("Stopping", None))
check("轴状态：ErrorStop 先于 Standstill 判",
      re_chk.parse_state("ErrorStop")[0] == "ErrorStop")
check("轴状态：不确定", re_chk.parse_state("不确定") == ("不确定", None))
check("轴状态：留空不报", re_chk.parse_state("") == (None, None))
check("轴状态：认不出报错", re_chk.parse_state("停好了")[1] is not None)
check("轴状态：报错里点名四个",
      all(x in re_chk.parse_state("停好了")[1]
          for x in ("ErrorStop", "Standstill", "Disabled", "Stopping")))
check("指令：MC_Reset",
      re_chk.parse_cmd("MC_Reset") == ("MC_Reset", None))
check("指令：小写也认",
      re_chk.parse_cmd("mc_reset") == ("MC_Reset", None))
check("指令：带空格也认",
      re_chk.parse_cmd(" MC Reset ") == ("MC_Reset", None))
check("指令：MC_GroupReset",
      re_chk.parse_cmd("MC_GroupReset") == ("MC_GroupReset", None))
check("指令：MC_Power 认得但不在范围",
      re_chk.parse_cmd("MC_Power") == ("MC_Power", None))
check("指令：MC_Home 认得但不在范围",
      re_chk.parse_cmd("MC_Home") == ("MC_Home", None))
check("指令：留空不报", re_chk.parse_cmd("") == (None, None))
check("指令：中文认不出报错", re_chk.parse_cmd("复位")[1] is not None)
check("指令：报错里点名两条",
      all(x in re_chk.parse_cmd("复位")[1]
          for x in ("MC_Reset", "MC_GroupReset")))
check("指令：不认识的 MC 名也报错",
      re_chk.parse_cmd("MCFoo")[1] is not None)
check("轴角色：独立轴", re_chk.parse_role("独立轴") == ("独立轴", None))
check("轴角色：单轴 也认", re_chk.parse_role("单轴") == ("独立轴", None))
check("轴角色：轴组成员",
      re_chk.parse_role("轴组成员") == ("轴组成员", None))
check("轴角色：组里的 也认", re_chk.parse_role("组里的轴") == ("轴组成员", None))
check("轴角色：成员 也认", re_chk.parse_role("成员") == ("轴组成员", None))
check("轴角色：不确定", re_chk.parse_role("不确定") == ("不确定", None))
check("轴角色：留空不报", re_chk.parse_role("") == (None, None))
check("轴角色：认不出报错", re_chk.parse_role("半个")[1] is not None)
check("期望状态：Standstill",
      re_chk.parse_want("Standstill") == ("Standstill", None))
check("期望状态：静止 也认", re_chk.parse_want("静止") == ("Standstill", None))
check("期望状态：Disabled",
      re_chk.parse_want("Disabled") == ("Disabled", None))
check("期望状态：不确定", re_chk.parse_want("不确定") == ("不确定", None))
check("期望状态：留空不报", re_chk.parse_want("") == (None, None))
check("期望状态：认不出报错", re_chk.parse_want("回到原点")[1] is not None)
check("EN：常ON", re_chk.parse_en("常ON") == ("常ON", None))
check("EN：SM0.0 也算常 ON", re_chk.parse_en("SM0.0") == ("常ON", None))
check("EN：一直 也算常 ON", re_chk.parse_en("一直给着") == ("常ON", None))
check("EN：脉冲", re_chk.parse_en("脉冲") == ("脉冲", None))
check("EN：不确定", re_chk.parse_en("不确定") == ("不确定", None))
check("EN：留空不报", re_chk.parse_en("") == (None, None))
check("EN：认不出报错", re_chk.parse_en("看情况")[1] is not None)
check("Execute：沿", re_chk.parse_exec("沿") == ("沿", None))
check("Execute：上升沿 也认", re_chk.parse_exec("上升沿") == ("沿", None))
check("Execute：电平", re_chk.parse_exec("电平") == ("电平", None))
check("Execute：保持 也算电平", re_chk.parse_exec("一直保持") == ("电平", None))
check("Execute：不确定", re_chk.parse_exec("不确定") == ("不确定", None))
check("Execute：留空不报", re_chk.parse_exec("") == (None, None))
check("Execute：认不出报错", re_chk.parse_exec("随便")[1] is not None)
check("期望：能重新使能",
      re_chk.parse_expect("能重新使能") == ("能重新使能", None))
check("期望：恢复使能 也认",
      re_chk.parse_expect("恢复使能") == ("能重新使能", None))
check("期望：复位完就能跑",
      re_chk.parse_expect("复位完就能跑") == ("复位完就能跑", None))
check("期望：能动了 也算能跑",
      re_chk.parse_expect("复位完能动了") == ("复位完就能跑", None))
check("期望：清掉 Error 先于跑判",
      re_chk.parse_expect("顺手清掉 MC_Power 的 Error")
      == ("顺手清掉 MC_Power 的 Error", None))
check("期望：错误自动消失",
      re_chk.parse_expect("错误自动消失") == ("错误自动消失", None))
check("期望：不确定", re_chk.parse_expect("不确定") == ("不确定", None))
check("期望：留空不报", re_chk.parse_expect("") == (None, None))
check("期望：认不出报错", re_chk.parse_expect("看情况")[1] is not None)
check("结论：正常", re_chk.parse_verdict("正常") == ("正常", None))
check("结论：有风险", re_chk.parse_verdict("有风险") == ("有风险", None))
check("结论：不确定", re_chk.parse_verdict("不确定") == ("不确定", None))
check("结论：留空不报", re_chk.parse_verdict("") == (None, None))
check("结论：认不出报错", re_chk.parse_verdict("大概")[1] is not None)
check("布尔：是", re_chk.parse_bool("是") is True)
check("布尔：√", re_chk.parse_bool("√") is True)
check("布尔：否", re_chk.parse_bool("否") is False)
check("布尔：×", re_chk.parse_bool("×") is False)
check("布尔：留空", re_chk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "这一张表里的复位用法与期待自洽" in out)

code, out = r(cmd="MC_Reset 一下")
check("RE0 退 1", code == 1, str(code))
check("RE0 报出（指令认不出）", codes(out) == {"RE0"}, str(codes(out)))
check("RE0 说清只认两条", "只认 MC_Reset / MC_GroupReset" in out)

code, out = r(state="停好了")
check("RE0 抓轴状态认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(role="半个")
check("RE0 抓轴角色认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(expect="看情况")
check("RE0 抓期望认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(en="看情况")
check("RE0 抓 EN 认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(exec="随便")
check("RE0 抓 Execute 认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(want="回到原点")
check("RE0 抓期望状态认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(verdict="大概")
check("RE0 抓结论认不出", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(cmd="MC_GroupReset", role="独立轴")
check("RE1 报出（独立轴用组复位）", codes(out) == {"RE1"}, str(codes(out)))
check("RE1 引组复位范围原话",
      "用于复位处于错误状态的轴组及其所有成员轴" in out)
check("RE1 说清独立轴没有轴组", "独立轴没有轴组" in out)

code, out = r(role="轴组成员")
check("RE1 报出（组成员用单轴复位）", codes(out) == {"RE1"}, str(codes(out)))
check("RE1 引成员轴只许两条原话",
      "仅允许执行 " in out and "MC_Power" in out)
check("RE1 说清成员轴由组复位管", "MC_GroupReset 一并复位" in out)

code, out = r(cmd="MC_GroupReset", role="轴组成员")
check("组复位对组成员是干净的", codes(out) == set(), str(codes(out)))
check("组复位对组成员退 0", code == 0, str(code))

code, out = r(running="是")
check("RE7 报出", codes(out) == {"RE7"}, str(codes(out)))
check("RE7 引无法被中止原话",
      "MC_Reset 指令无法被其他任何运动控制指令中止或缓冲" in out)
check("RE7 引不中止别人原话",
      "不会中止或缓冲任何其他激活的运动控制指令" in out)
check("RE7 指路停止指令", "MC_Stop 或 MC_Halt" in out)

code, out = r(en="脉冲")
check("RE2 报出", codes(out) == {"RE2"}, str(codes(out)))
check("RE2 引需要一直导通原话", "需要一直导通" in out)
check("RE2 说清脉冲只通一个周期", "脉冲只通一个周期" in out)

code, out = r(exec="电平")
check("RE3 报出", codes(out) == {"RE3"}, str(codes(out)))
check("RE3 引沿触发原话", "沿触发" in out)
check("RE3 说清电平只算一次", "只在上升沿那一次算数" in out)

code, out = r(source="否")
check("RE5 报出", codes(out) == {"RE5"}, str(codes(out)))
check("RE5 引重启原话", "即使完成重启" in out)
check("RE5 引重进 error stop", "会重新进入error stop 状态" in out)

code, out = r(source="否", expect="错误自动消失")
check("RE5 报出（另一条分支）", codes(out) == {"RE5"}, str(codes(out)))

code, out = r(expect="复位完就能跑")
check("RE4 报出", codes(out) == {"RE4"}, str(codes(out)))
check("RE4 说清复位只清错误", "复位只把状态从 ErrorStop 带到" in out)
check("RE4 引两个终点", "Standstill 或 Disabled" in out)

code, out = r(enable="否")
check("RE8 报出", codes(out) == {"RE8"}, str(codes(out)))
check("RE8 是 WARN", "[WARN]  RE8" in out or "[WARN] RE8" in out, out)
check("RE8 引两个终点原话",
      "从 ErrorStop 状态转换为 Standstill 或 Disabled" in out)

code, out = r(expect="顺手清掉 MC_Power 的 Error")
check("RE6 报出", codes(out) == {"RE6"}, str(codes(out)))
check("RE6 引不影响实例输出原话",
      "它不会影响功能块实例的输出" in out)

code, out = r(early="是")
check("RE9 报出", codes(out) == {"RE9"}, str(codes(out)))
check("RE9 引 Busy 原话", "指令未结束" in out)
check("RE9 说清 Done 之前没到位", "Done 之前轴还没到" in out)

code, out = r(state="Standstill", err="否", errorid="")
check("Standstill 下复位不报", codes(out) == set(), str(codes(out)))

code, out = r(state="Stopping")
check("Stopping 下复位不报", codes(out) == set(), str(codes(out)))

code, out = r(state="Disabled")
check("Disabled 下复位不报", codes(out) == set(), str(codes(out)))

# ---------------------------------------------------------------- 4. RE1 两条分支
print("--- 4. RE1 两条分支 ---")
code, out = r(cmd="MC_GroupReset", role="独立轴", running="是")
check("RE1 压在 RE7 前面", codes(out) == {"RE1"}, str(codes(out)))

code, out = r(role="轴组成员", en="脉冲")
check("RE1 压在 RE2 前面", codes(out) == {"RE1"}, str(codes(out)))

code, out = r(cmd="MC_GroupReset", role="轴组成员", want="", enable="")
check("组复位对组不报 RE1", codes(out) == set(), str(codes(out)))

# ---------------------------------------------------------------- 5. RE4/RE5/RE6 互斥
print("--- 5. RE4 / RE5 / RE6 互斥 ---")
code, out = r(source="否", expect="能重新使能", enable="否")
check("期望成功 + 源头没消除只报 RE5", codes(out) == {"RE5"},
      str(codes(out)))

code, out = r(expect="复位完就能跑", enable="否")
check("期望能跑 + Enable 掉也只报 RE4", codes(out) == {"RE4"},
      str(codes(out)))

code, out = r(expect="顺手清掉 MC_Power 的 Error", enable="否", want="")
check("期望清 Error + Enable 掉也只报 RE6", codes(out) == {"RE6"},
      str(codes(out)))

check("文档写清三条互斥", "三条互斥" in DOC)

# ---------------------------------------------------------------- 6. 顺序
print("--- 6. 顺序 ---")
code, out = r(cmd="MC_Reset 一下", state="停好了")
check("认不出时只报 RE0", codes(out) == {"RE0"}, str(codes(out)))

code, out = r(running="是", en="脉冲")
check("RE7 压在 RE2 前面", codes(out) == {"RE7"}, str(codes(out)))

code, out = r(en="脉冲", exec="电平")
check("RE2 压在 RE3 前面", codes(out) == {"RE2"}, str(codes(out)))

code, out = r(exec="电平", source="否")
check("RE3 压在 RE5 前面", codes(out) == {"RE3"}, str(codes(out)))

code, out = r(source="否", enable="否")
check("RE5 压在 RE8 前面", codes(out) == {"RE5"}, str(codes(out)))

code, out = r(expect="复位完就能跑", early="是")
check("RE4 压在 RE9 前面", codes(out) == {"RE4"}, str(codes(out)))

code, out = r(enable="否", early="是")
check("RE8 压在 RE9 前面", codes(out) == {"RE8"}, str(codes(out)))

code, out = r(expect="顺手清掉 MC_Power 的 Error", early="是")
check("RE6 压在 RE9 前面", codes(out) == {"RE6"}, str(codes(out)))

check("顺序声明与实现一致",
      "RE0 → RE1 → RE7 → RE2 → RE3 → RE5 → RE4 → RE8 → RE6 → RE9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("map 里也写了码表", all(c in re_chk._map_text() for c in
                             re_chk.CHECK_CODES))

code, out = r(en="脉冲")
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) == 1, out)

# ---------------------------------------------------------------- 7. 盲区
print("--- 7. 盲区 ---")
code, out = r(state="")
check("没填轴状态退 2", code == 2, str(code))
check("没填轴状态是盲区", "没填当前轴状态" in out)

code, out = r(state="不确定")
check("轴状态填不确定是盲区", "轴状态填了不确定" in out)

code, out = r(err="")
check("没填 Error 是盲区", "没填 Error 输出" in out)

code, out = r(cmd="")
check("没填指令是盲区", "没填用哪条指令" in out)

code, out = r(cmd="MC_Power")
check("范围外的指令退 2", code == 2, str(code))
check("范围外的指令指出归谁", "g2_power_check.py" in out)

code, out = r(cmd="MC_GroupEnable")
check("MC_GroupEnable 也落盲区", "g2_group_enable_check.py" in out)

code, out = r(role="")
check("没填轴角色是盲区", "没填这条轴是独立轴还是轴组成员" in out)

code, out = r(role="不确定")
check("轴角色填不确定是盲区", "轴角色填了不确定" in out)

code, out = r(expect="")
check("没填期望结果是盲区", "没填期望结果" in out)

code, out = r(expect="不确定")
check("期望结果填不确定是盲区", "期望结果填了不确定" in out)

code, out = r(source="")
check("期望成功却没填源头是盲区", "没填错误源头消除没有" in out)

code, out = r(enable="")
check("期望 Standstill 却没填 Enable 是盲区",
      "没填 MC_Power 的 Enable 现在是什么" in out)

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(verdict="不确定")
check("结论填不确定是盲区", "结论填了不确定" in out)

code, out = r(cmd="MC_Reset 一下", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

check("盲区段的标题写明不是通过", "不是通过" in re_chk.render([], ["x"], [{}]))
check("盲区段逐条带圆点", "  · 第 1 行" in re_chk.render([], ["第 1 行：x"], [{}]))

# ---------------------------------------------------------------- 8. 留空不落盲区
print("--- 8. 留空不落盲区 ---")
code, out = r(en="", exec="", running="")
check("写法类三列留空不落盲区", code == 0, str(code))

code, out = r(want="", enable="")
check("期望状态与 Enable 留空不落盲区", code == 0, str(code))

code, out = r(early="")
check("没等 Done 留空不落盲区", code == 0, str(code))

code, out = r(errorid="")
check("ErrorID 留空不落盲区", code == 0, str(code))

code, out = r(expect="复位完就能跑", source="")
check("期望能跑时不追问源头", "没填错误源头消除没有" not in out)

# ---------------------------------------------------------------- 9. 输出
print("--- 9. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in re_chk.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])
check("干净表首行三档计数",
      "核对 1 行，问题 0 条，没查出问题但有盲区 0 条" in out,
      out.splitlines()[0])

code, out = r(en="脉冲")
check("有问题的表也带边界", "边界：" in out)
check("首行报出问题条数", "问题 1 条" in out.splitlines()[0],
      out.splitlines()[0])

code, out = run(table(row(**dict(BASE, seg="1", early="是")),
                      row(**dict(BASE, seg="2", en="脉冲"))))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(**dict(BASE, seg="12", en="脉冲")),
                      row(**dict(BASE, seg="3", en="脉冲"))))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**dict(BASE, en="脉冲")),
                   row(**dict(BASE, seg="2", verdict=""))),
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = re_chk.main(["check", str(p)])
mout = buf.getvalue()
check("混合表退 1", mcode == 1, str(mcode))
check("首行计数同时报问题与盲区",
      "问题 1 条" in mout.splitlines()[0]
      and "盲区 1 条" in mout.splitlines()[0], mout.splitlines()[0])

code, out = r("--json")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", isinstance(data["findings"], list))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == re_chk.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10,
      str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: re_chk.SEVERITY[c] for c in re_chk.CHECK_CODES})

code, out = r("--json", en="脉冲")
data = json.loads(out)
check("--json 报出 RE2",
      [f["code"] for f in data["findings"]] == ["RE2"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))
check("--json 每条带行号", all("where" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 单轴错误复位（MC_Reset）的用法与期待" in out)
check("--map 之后仍有核对结果", "边界：" in out)

code, out = r("--json", "--map")
check("--json 与 --map 同时给也只出 JSON",
      isinstance(json.loads(out), dict))

# ---------------------------------------------------------------- 10. states / map
print("--- 10. states / map ---")
code, out = call("states")
check("states 退出 0", code == 0, str(code))
check("states 打出 ErrorStop", "ErrorStop" in out)
check("states 打出 Standstill", "Standstill" in out)
check("states 打出 Disabled", "Disabled" in out)
check("states 打出 Stopping", "Stopping" in out)
check("states 引两个终点原话",
      "从 ErrorStop 状态转换为 Standstill 或 Disabled" in out)
check("states 说清复位不是使能", "复位不是使能" in out)
check("states 说清不清别人的输出",
      "不会影响功能块实例的输出" in out)
check("states 说清不保证成功", "会重新进入 error stop" in out)
check("states 说清两条指令的差别",
      "GroupErrorStop -> GroupStandby" in out)

code, out = call("map")
check("map 退出 0", code == 0, str(code))
check("map 带页编号", "materialaggregation_5636" in out)
check("map 引指令名称原话", "指令名称：确认故障。" in out)
check("map 引功能原话", "清除轴的错误状态" in out)
check("map 引不影响实例输出原话",
      "它不会影响功能块实例的输出" in out)
check("map 引重启注意原话",
      "会重新进入error stop 状态" in out)
check("map 写清 EN 要一直导通", "需要一直导通" in out)
check("map 写清 Execute 是沿", "启动位，沿触发" in out)
check("map 写清 Done 的两个终点",
      "轴状态切换为 Standstill 或 Disabled" in out)
check("map 写清 ErrorID 的用法",
      "当 Error=1 时，使用 ErrorID 表示错误信息" in out)
check("map 引两句超驰",
      "无法被其他任何运动控制指令中止或缓冲" in out
      and "不会中止或缓冲任何其他激活的运动控制指令" in out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out)
check("map 写清只判填没填", "只判「填没填」" in out)

# ---------------------------------------------------------------- 11. demo
print("--- 11. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十五列", len(lines) == 26, str(len(lines)))
check("demo 表头十六列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十六列", all(len(l.split(",")) == 16 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = re_chk.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(re_chk.CHECK_CODES),
      str(set(re_chk.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)
check("demo 首行计数", "核对 25 行，问题 14 条" in dout.splitlines()[0],
      dout.splitlines()[0])

rows = re_chk._demo_rows()
check("demo 行数 25", len(rows) == 25, str(len(rows)))
check("demo 段号从 1 连续",
      [x["seg"] for x in rows] == [str(i) for i in range(1, 26)])

findings, blind = re_chk.check(rows)
check("check 直接调用也出十个码",
      {f["code"] for f in findings} == set(re_chk.CHECK_CODES),
      str(set(re_chk.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用有十四条问题", len(findings) == 14, str(len(findings)))
check("check 直接调用有七条盲区", len(blind) == 7, str(len(blind)))
check("demo 里每行最多一条问题",
      len(findings) == len({f["where"] for f in findings}),
      str(len(findings)))

# ---------------------------------------------------------------- 12. 读表
print("--- 12. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = re_chk.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,当前轴状态\n1,ErrorStop\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名中文", "结论" in out)
check("缺列时指路 map", "map" in out)

code, out = run("当前轴状态,结论\nErrorStop,正常\n")
check("缺段号也报出来", "段号" in out)

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = re_chk.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = re_chk.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

spaced = ["段号", "轴状态", "Error", "错误码", "EN", "Execute", "还在跑",
          "指令", "轴角色", "期望状态", "Enable", "源头消除", "没等 Done",
          "期待", "判断", "说明"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = re_chk.main(["check", str(p)])
check("别名列名也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(**dict(BASE, seg="A1"))))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

_n[0] += 1
p = TMP / f"nofile{_n[0]}.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ncode = re_chk.main(["check", str(p)])
check("文件不存在退 3", ncode == 3, str(ncode))
check("文件不存在说清路径", "文件不存在" in buf.getvalue())

# ---------------------------------------------------------------- 13. 文档
print("--- 13. 文档 ---")
check("文档有十一个二级标题", DOC.count("\n## ") == 11,
      str(DOC.count("\n## ")))
check("文档有 RE 表十行", all(f"| {c} |" in DOC for c in re_chk.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (RE\d) \|", DOC)) == set(re_chk.CHECK_CODES),
      str(set(re.findall(r"\| (RE\d) \|", DOC)) ^ set(re_chk.CHECK_CODES)))
_docsev = dict(re.findall(r"\| (RE\d) \| (ERROR|WARN) \|", DOC))
check("文档里的严重度与常量一致",
      _docsev == {c: re_chk.SEVERITY[c] for c in re_chk.CHECK_CODES},
      str(_docsev))
check("文档引指令名称原话",
      "指令名称：确认故障。功能：清除轴的错误状态。" in DOC)
check("文档引复位路径原话",
      "从 ErrorStop 状态转换为 Standstill 或" in DOC)
check("文档引不影响实例输出原话", "它不会影响功能块实例的输出" in DOC)
check("文档引 EN 原话", "需要一直导通" in DOC)
check("文档引 Execute 原话", "启动位，沿触发" in DOC)
check("文档引 Done 原话",
      "轴已复位，轴状态切换为Standstill或Disabled状态" in DOC)
check("文档引 Busy 原话", "指令未结束" in DOC)
check("文档引 ErrorID 原话",
      "当Error=1时，使用ErrorID表示错误信息" in DOC)
check("文档引诊断原话",
      "结合Error 和 ErrorID错误代码，查看指令帮助或系统手册，获取错误原因" in DOC)
check("文档引第一句超驰",
      "MC_Reset 指令无法被其他任何运动控制指令中止或缓冲" in DOC)
check("文档引第二句超驰",
      "新的 MC_Reset 指令不会中止或缓冲任何其他激活的运动控制指令" in DOC)
check("文档引重启注意", "即使完成重启，如果错误没能消除" in DOC)
check("文档引组复位范围原话",
      "用于复位处于错误状态的轴组及其所有成员轴" in DOC)
check("文档引成员轴只许两条",
      "轴组内的各单轴仅允许执行" in DOC)
check("文档引不会复位单轴错误", "不会复位单轴错误" in DOC)
check("文档写清那句话的前提",
      "那句话的前提是「轴组尚未建立时」" in DOC)
check("文档写清判定顺序",
      "RE0 → RE1 → RE7 → RE2 → RE3 → RE5 → RE4 → RE8 → RE6 → RE9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清按 Enable 推", "按 `Enable` 推" in DOC)
check("文档写清 RE8 是 inferred", "| RE8 | **inferred**" in DOC)
check("文档写清填不确定落盲区", "填「不确定」也落盲区" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档带页编号", "materialaggregation_5636" in DOC)
check("文档指向相邻工具",
      all(x in DOC for x in ("g2_power_check.py",
                             "g2_group_enable_check.py",
                             "g2_move_cmd_check.py", "g2_stop_check.py")))
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-reset.md").read_bytes()
      .count(b"\r\n") > 180)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-reset.md").read_bytes()
      .replace(b"\r\n", b"").count(b"\n") == 0)

# ---------------------------------------------------------------- 14. 只读
print("--- 14. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "g2_reset_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("不读工程文件", ".smart" not in SRC)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(re_chk.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
