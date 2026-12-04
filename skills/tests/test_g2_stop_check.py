#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_stop_check.py —— 停止与暂停指令语义核对的回归（纯离线）。

钉十二类事：

1. **两条指令的范围**：只判 MC_Stop 与 MC_Halt；另两个名字（MC_ImmediateStop、
   MC_GroupStop）落盲区并指出归谁。
2. **三张超驰表**：Stop 能被 MC_Power 与 MC_ImmediateStop 中止；Stop 能中止十条
   （含 MC_Home）；Halt 能中止十条（**不含** MC_Home）；Halt 减速中能被五条缓冲。
3. **不对称**：MC_Home 在 Stop 的列表里、不在 Halt 的列表里；MC_PhasingRelative
   反过来。
4. **Stop 是电平语义**：Execute 仍为 TRUE 才保持 Stopping，Done 且 Execute 为
   FALSE 才到 StandStill（ST3）。
5. **Stop 不可缓冲**（ST2），Halt 可缓冲五条。
6. **扭矩模式 Mode 1 下 Stop 不生效**（ST4）。
7. **轴类型适用面**：IRT / PTO / 虚轴适用；RT 组态的伺服与轴组不适用（ST5）。
8. **Jerk 与固件**：V3.0.1 及之前无效（ST8）；MC_Stop 页没写这条，落盲区。
9. **状态期望**：Stopping 是过渡态、Disabled 归 MC_Power（ST9）。
10. **判定顺序** ST0 → ST1 → ST5 → ST4 → ST3 → ST2 → ST9 → ST7 → ST8 → ST6，
    一行只报第一处。
11. **lists 子命令**能把三张表单独打出来。
12. **BOUNDARY 不算盲区**，干净表能退 0；源码只读不写、不联网、不碰设备。

跑法：python tests/test_g2_stop_check.py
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

import g2_stop_check as st  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-stop.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_stop_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="stopchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "固件版本", "轴类型", "正在执行的运动", "减速度",
        "加加速度", "Execute 写法", "期望停止后状态", "期望减速中可接新指令",
        "期望停止后直接再启动", "扭矩控制模式", "结论", "备注"]
ORDER = ["seg", "cmd", "fw", "axis", "running", "decel", "jerk", "exec",
         "want_state", "want_buffer", "want_restart", "torque_mode",
         "verdict", "note"]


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
            code = st.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(ST\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = st.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", cmd="MC_Stop", fw="V3.2", axis="IRT",
            running="MC_MoveAbsolute", decel="100", jerk="0",
            exec="电平保持", want_state="StandStill", want_buffer="否",
            want_restart="否", torque_mode="否", verdict="正常", note="")


def r(*args: str, **kw):
    """一条停止行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("只判两条指令", st.CMDS == ("MC_Stop", "MC_Halt"), str(st.CMDS))
check("两个范围外的名字",
      set(st.ROUTED) == {"MC_ImmediateStop", "MC_GroupStop"}, str(st.ROUTED))
check("范围外的名字都有说明",
      all(len(v) > 10 for v in st.ROUTED.values()))
check("六种轴类型",
      st.AXIS_TYPES == ("IRT", "PTO", "虚轴", "轴组", "RT", "不确定"),
      str(st.AXIS_TYPES))
check("四种状态",
      st.STATES == ("Stopping", "StandStill", "Disabled", "不确定"),
      str(st.STATES))
check("两种 Execute 写法",
      st.EXEC_STYLES == ("电平保持", "脉冲"), str(st.EXEC_STYLES))
check("Stop 能中止十条", len(st.STOP_ABORT) == 10, str(len(st.STOP_ABORT)))
check("Halt 能中止十条", len(st.HALT_ABORT) == 10, str(len(st.HALT_ABORT)))
check("Halt 减速中可缓冲五条", len(st.HALT_BUFFER) == 5,
      str(len(st.HALT_BUFFER)))
check("Halt 可被九条中止", len(st.HALT_KILLED_BY) == 9,
      str(len(st.HALT_KILLED_BY)))
check("Stop 只能被两条中止",
      st.STOP_KILLED_BY == ("MC_Power", "MC_ImmediateStop"),
      str(st.STOP_KILLED_BY))
check("Jerk 的固件分界是 V3.0.1", st.JERK_FW_FIX == (3, 0, 1),
      str(st.JERK_FW_FIX))
check("三种结论", st.VERDICTS == ("正常", "有风险", "不确定"))
check("十条码", len(st.CHECK_CODES) == 10, str(st.CHECK_CODES))
check("码是 ST0 到 ST9",
      st.CHECK_CODES == tuple(f"ST{i}" for i in range(10)))
check("ST0 是 ERROR", st.SEVERITY["ST0"] == "ERROR")
check("ST1 是 ERROR", st.SEVERITY["ST1"] == "ERROR")
check("ST2 是 ERROR", st.SEVERITY["ST2"] == "ERROR")
check("ST3 是 ERROR", st.SEVERITY["ST3"] == "ERROR")
check("ST4 是 ERROR", st.SEVERITY["ST4"] == "ERROR")
check("ST5 是 ERROR", st.SEVERITY["ST5"] == "ERROR")
check("ST6 是 WARN", st.SEVERITY["ST6"] == "WARN")
check("ST7 是 WARN", st.SEVERITY["ST7"] == "WARN")
check("ST8 是 WARN", st.SEVERITY["ST8"] == "WARN")
check("ST9 是 WARN", st.SEVERITY["ST9"] == "WARN")
check("六条 ERROR 四条 WARN",
      sum(1 for c in st.CHECK_CODES if st.SEVERITY[c] == "ERROR") == 6)
check("每个码都有说明", all(c in st._CODE_DESC for c in st.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in st._CODE_DESC.values()))
check("BOUNDARY 九条", len(st.BOUNDARY) == 9, str(len(st.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in st.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in st.BOUNDARY))
check("BOUNDARY 说清范围外的两个名字不判",
      any("MC_ImmediateStop" in b and "MC_GroupStop" in b for b in st.BOUNDARY))
check("BOUNDARY 把重启指给 g2_restart_check.py",
      any("g2_restart_check.py" in b for b in st.BOUNDARY))
check("十四列别名都齐",
      set(st.COL_ALIAS) == set(ORDER), str(set(st.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in st.COL_ALIAS.values()))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("指令：MC_Stop", st.parse_cmd("MC_Stop") == ("MC_Stop", None))
check("指令：小写也认", st.parse_cmd("mc_stop") == ("MC_Stop", None))
check("指令：带空格也认", st.parse_cmd(" MC Stop ") == ("MC_Stop", None))
check("指令：MC_Halt", st.parse_cmd("MC_Halt") == ("MC_Halt", None))
check("指令：MC_ImmediateStop 认得但不判",
      st.parse_cmd("MC_ImmediateStop") == ("MC_ImmediateStop", None))
check("指令：MC_GroupStop 认得但不判",
      st.parse_cmd("MC_GroupStop") == ("MC_GroupStop", None))
check("指令：MC_MoveJog 认得是 MC 指令名",
      st.parse_cmd("MC_MoveJog") == ("MC_MoveJog", None))
check("指令：留空不报", st.parse_cmd("") == (None, None))
check("指令：中文认不出报错", st.parse_cmd("停止")[1] is not None)
check("指令：报错里点名两条",
      "MC_Stop" in st.parse_cmd("停止")[1]
      and "MC_Halt" in st.parse_cmd("停止")[1])
check("固件：V3.2", st.parse_fw("V3.2") == ((3, 2, 0), None))
check("固件：三段 V3.0.1", st.parse_fw("V3.0.1") == ((3, 0, 1), None))
check("固件：不带 V 也认", st.parse_fw("3.0.1") == ((3, 0, 1), None))
check("固件：V2.8", st.parse_fw("V2.8") == ((2, 8, 0), None))
check("固件：V3.1 大于 V3.0.1",
      st.parse_fw("V3.1")[0] > st.parse_fw("V3.0.1")[0])
check("固件：留空不报", st.parse_fw("") == (None, None))
check("固件：认不出报错", st.parse_fw("很早")[1] is not None)
check("固件：V5.0 不像 SMART", st.parse_fw("V5.0")[1] is not None)
check("轴类型：IRT", st.parse_axis("IRT") == ("IRT", None))
check("轴类型：IRT轴 也认", st.parse_axis("IRT轴") == ("IRT", None))
check("轴类型：PTO", st.parse_axis("PTO") == ("PTO", None))
check("轴类型：脉冲轴 也认", st.parse_axis("脉冲轴") == ("PTO", None))
check("轴类型：虚轴", st.parse_axis("虚轴") == ("虚轴", None))
check("轴类型：轴组", st.parse_axis("轴组") == ("轴组", None))
check("轴类型：RT", st.parse_axis("RT") == ("RT", None))
check("轴类型：不确定", st.parse_axis("不确定") == ("不确定", None))
check("轴类型：留空不报", st.parse_axis("") == (None, None))
check("轴类型：认不出报错", st.parse_axis("伺服")[1] is not None)
check("状态：Stopping", st.parse_state("Stopping") == ("Stopping", None))
check("状态：停止中也认", st.parse_state("停止中") == ("Stopping", None))
check("状态：StandStill", st.parse_state("StandStill") == ("StandStill", None))
check("状态：静止也认", st.parse_state("静止") == ("StandStill", None))
check("状态：Disabled", st.parse_state("Disabled") == ("Disabled", None))
check("状态：禁用也认", st.parse_state("禁用") == ("Disabled", None))
check("状态：留空不报", st.parse_state("") == (None, None))
check("状态：认不出报错", st.parse_state("停好了")[1] is not None)
check("写法：电平保持", st.parse_exec("电平保持") == ("电平保持", None))
check("写法：常ON 也认", st.parse_exec("常ON") == ("电平保持", None))
check("写法：脉冲", st.parse_exec("脉冲") == ("脉冲", None))
check("写法：上升沿也认", st.parse_exec("上升沿") == ("脉冲", None))
check("写法：留空不报", st.parse_exec("") == (None, None))
check("写法：认不出报错", st.parse_exec("看情况")[1] is not None)
check("运动：MC_MoveAbsolute",
      st.parse_running("MC_MoveAbsolute") == ("MC_MoveAbsolute", None))
check("运动：大小写也认", st.parse_running("mc_home") == ("MC_Home", None))
check("运动：写「无」当空闲", st.parse_running("无") == ("", None))
check("运动：写「空闲」当空闲", st.parse_running("空闲") == ("", None))
check("运动：留空不报", st.parse_running("") == (None, None))
check("运动：认不出报错", st.parse_running("走直线")[1] is not None)
check("结论：正常", st.parse_verdict("正常") == ("正常", None))
check("结论：有风险", st.parse_verdict("有风险") == ("有风险", None))
check("结论：不确定", st.parse_verdict("不确定") == ("不确定", None))
check("结论：留空不报", st.parse_verdict("") == (None, None))
check("结论：认不出报错", st.parse_verdict("大概")[1] is not None)
check("数字：整数", st.parse_num("100") == (100.0, None))
check("数字：小数", st.parse_num("12.5") == (12.5, None))
check("数字：零", st.parse_num("0") == (0.0, None))
check("数字：留空不报", st.parse_num("") == (None, None))
check("数字：非数字报错", st.parse_num("很快")[1] is not None)
check("数字：多数字报错", st.parse_num("10~20")[1] is not None)
check("布尔：是", st.parse_bool("是") is True)
check("布尔：否", st.parse_bool("否") is False)
check("布尔：留空", st.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 三张表
print("--- 3. 三张表 ---")
check("Stop 的可中止列表里有 MC_Home",
      "MC_Home" in st.abort_list("MC_Stop"))
check("Halt 的可中止列表里没有 MC_Home",
      "MC_Home" not in st.abort_list("MC_Halt"))
check("Halt 的可中止列表里有 MC_PhasingRelative",
      "MC_PhasingRelative" in st.abort_list("MC_Halt"))
check("Stop 的可中止列表里没有 MC_PhasingRelative",
      "MC_PhasingRelative" not in st.abort_list("MC_Stop"))
check("两张表只差这两处",
      set(st.STOP_ABORT) ^ set(st.HALT_ABORT)
      == {"MC_Home", "MC_PhasingRelative"},
      str(set(st.STOP_ABORT) ^ set(st.HALT_ABORT)))
check("Stop 的可缓冲列表是空的", st.buffer_list("MC_Stop") == ())
check("Halt 的可缓冲是五条", st.buffer_list("MC_Halt") == st.HALT_BUFFER)
check("可缓冲的五条都在可中止列表里",
      all(c in st.HALT_ABORT for c in st.HALT_BUFFER))
check("Stop 只能被 MC_Power 与 MC_ImmediateStop 中止",
      st.killed_by("MC_Stop") == ("MC_Power", "MC_ImmediateStop"))
check("MC_Power 能中止 Stop", "MC_Power" in st.killed_by("MC_Stop"))
check("Halt 能被 MC_Stop 中止", "MC_Stop" in st.killed_by("MC_Halt"))
check("已知运动指令去重后十三条", len(st.KNOWN_RUNNING) == 13,
      str(len(st.KNOWN_RUNNING)))
check("已知运动指令没有重复",
      len(set(st.KNOWN_RUNNING)) == len(st.KNOWN_RUNNING))

code, out = call("lists", "--cmd", "MC_Halt")
check("lists 退出 0", code == 0, str(code))
check("lists 打出缓冲五条", "减速过程中可被谁缓冲（5 条）" in out)
check("lists 打出能中止十条", "能中止谁（10 条）" in out)
check("lists 点出 MC_Home 不在列表里", "MC_Home" in out)
check("lists 说清停稳是 StandStill", "StandStill" in out)
_tail = out.split("不在它的可中止列表里")[-1]
check("lists 的缺失段不列 MC_ImmediateStop",
      "MC_ImmediateStop" not in _tail, _tail.strip())

code, out = call("lists", "--cmd", "MC_Stop")
check("lists Stop 说可缓冲是空的", "可缓冲列表是空的" in out)
check("lists Stop 说 MC_Power 能中止它", "MC_Power" in out)
check("lists Stop 的能中止列表含 MC_Home", "MC_Home" in out)

code, out = call("lists", "--cmd", "MC_GroupStop")
check("lists 范围外的退 2", code == 2, str(code))
check("lists 范围外的指出归谁", "g2_group_blend_check.py" in out)

code, out = call("lists", "--cmd", "停下")
check("lists 认不出退 3", code == 3, str(code))

code, out = call("lists")
check("lists 没给 --cmd 退 3", code == 3, str(code))
check("lists 没给 --cmd 说清要给什么", "--cmd" in out)

# ---------------------------------------------------------------- 4. 逐码
print("--- 4. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "这一张表里的停止语义自洽" in out)

code, out = r(cmd="停止")
check("ST0 退 1", code == 1, str(code))
check("ST0 报出", codes(out) == {"ST0"}, str(codes(out)))
check("ST0 说清只认两条", "只认 MC_Stop / MC_Halt" in out)

code, out = r(decel="很快")
check("ST0 抓数字写坏", "ST0" in codes(out))

code, out = r(want_state="停好了")
check("ST0 抓状态认不出", "ST0" in codes(out))

code, out = r(fw="很早")
check("ST0 抓固件认不出", "ST0" in codes(out))

code, out = r(axis="伺服")
check("ST0 抓轴类型认不出", "ST0" in codes(out))

code, out = r(cmd="MC_MoveJog")
check("ST1 报出", codes(out) == {"ST1"}, str(codes(out)))
check("ST1 说清这不是停止指令", "当停止指令用" in out)

code, out = r(cmd="MC_MoveAbsolute")
check("ST1 抓别的运动指令", "ST1" in codes(out))

code, out = r(want_buffer="是")
check("ST2 报出", codes(out) == {"ST2"}, str(codes(out)))
check("ST2 说 Stop 不可缓冲", "可缓冲列表是空的" in out)
check("ST2 把可缓冲指给 Halt", "MC_Halt" in out)

code, out = r(exec="脉冲")
check("ST3 报出（脉冲）", codes(out) == {"ST3"}, str(codes(out)))
check("ST3 说脉冲锁不住", "脉冲一次锁不住轴" in out)

code, out = r(want_restart="是")
check("ST3 报出（想直接再启动）", codes(out) == {"ST3"}, str(codes(out)))
check("ST3 引 Stopping 期间不许动", "均无法对该轴进行运动操作" in out)

code, out = r(torque_mode="是")
check("ST4 报出", codes(out) == {"ST4"}, str(codes(out)))
check("ST4 引不生效原话", "MC_STOP 不生效" in out)

code, out = r(axis="RT")
check("ST5 报出（RT）", codes(out) == {"ST5"}, str(codes(out)))
check("ST5 引 RT 组态原话", "不支持使用运动控制指令" in out)
check("ST5 提到 EPOS", "EPOS" in out)

code, out = r(axis="轴组")
check("ST5 报出（轴组）", codes(out) == {"ST5"}, str(codes(out)))
check("ST5 把轴组指给 GroupStop", "MC_GroupStop" in out)

code, out = r(decel="0")
check("ST6 报出", codes(out) == {"ST6"}, str(codes(out)))
check("ST6 说填 0 等于没设减速", "没设减速" in out)

code, out = r(decel="")
check("ST6 抓留空", "ST6" in codes(out))

code, out = r(cmd="MC_Halt", running="MC_Home")
check("ST7 报出", codes(out) == {"ST7"}, str(codes(out)))
check("ST7 说 Halt 停不了 Home", "没有 MC_Home" in out)
check("ST7 点出「按了暂停回零还在跑」", "按了暂停回零还在跑" in out)

code, out = r(cmd="MC_Stop", running="MC_PhasingRelative")
check("ST7 也抓别的列表外的对象", codes(out) == {"ST7"}, str(codes(out)))

code, out = r(running="MC_Home")
check("Stop 停 Home 不报", codes(out) == set(), str(codes(out)))

code, out = r(cmd="MC_Halt", jerk="10", fw="V3.0.1")
check("ST8 报出", codes(out) == {"ST8"}, str(codes(out)))
check("ST8 引版本原话", "V3.0.1 及之前" in out)
check("ST8 说实际出来是梯形", "梯形" in out)

code, out = r(cmd="MC_Halt", jerk="10", fw="V3.1")
check("V3.1 不再报 ST8", "ST8" not in codes(out), str(codes(out)))

code, out = r(cmd="MC_Halt", jerk="0", fw="V3.0.1")
check("Jerk 为 0 不报 ST8", "ST8" not in codes(out), str(codes(out)))

code, out = r(want_state="Stopping")
check("ST9 报出（Stopping）", codes(out) == {"ST9"}, str(codes(out)))
check("ST9 说 Stopping 是过渡态", "过渡态" in out)

code, out = r(want_state="Disabled")
check("ST9 报出（Disabled）", codes(out) == {"ST9"}, str(codes(out)))
check("ST9 把使能指给 MC_Power", "MC_Power" in out)

code, out = r(cmd="MC_Halt", exec="脉冲", want_buffer="是")
check("Halt 用脉冲不报 ST3", "ST3" not in codes(out), str(codes(out)))
check("Halt 要缓冲不报 ST2", "ST2" not in codes(out), str(codes(out)))
check("Halt 干净行退 0", code == 0, str(code))

# ---------------------------------------------------------------- 5. 顺序
print("--- 5. 顺序 ---")
code, out = r(cmd="停止", axis="RT")
check("认不出时只报 ST0", codes(out) == {"ST0"}, str(codes(out)))

code, out = r(cmd="MC_MoveJog", axis="RT")
check("ST1 压在 ST5 前面", codes(out) == {"ST1"}, str(codes(out)))

code, out = r(axis="RT", torque_mode="是")
check("ST5 压在 ST4 前面", codes(out) == {"ST5"}, str(codes(out)))

code, out = r(torque_mode="是", exec="脉冲")
check("ST4 压在 ST3 前面", codes(out) == {"ST4"}, str(codes(out)))

code, out = r(exec="脉冲", want_buffer="是")
check("ST3 压在 ST2 前面", codes(out) == {"ST3"}, str(codes(out)))

code, out = r(want_buffer="是", want_state="Stopping")
check("ST2 压在 ST9 前面", codes(out) == {"ST2"}, str(codes(out)))

code, out = r(cmd="MC_Halt", want_state="Stopping", running="MC_Home")
check("ST9 压在 ST7 前面", codes(out) == {"ST9"}, str(codes(out)))

code, out = r(cmd="MC_Halt", running="MC_Home", jerk="10", fw="V3.0.1")
check("ST7 压在 ST8 前面", codes(out) == {"ST7"}, str(codes(out)))

code, out = r(cmd="MC_Halt", jerk="10", fw="V3.0.1", decel="0")
check("ST8 压在 ST6 前面", codes(out) == {"ST8"}, str(codes(out)))

check("顺序声明与实现一致",
      "ST0 → ST1 → ST5 → ST4 → ST3 → ST2 → ST9 → ST7 → ST8 → ST6" in DOC)
check("map 里也写了码表", all(c in st._map_text() for c in st.CHECK_CODES))
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) <= 1)

# ---------------------------------------------------------------- 6. 盲区
print("--- 6. 盲区 ---")
code, out = r(cmd="")
check("没填指令退 2", code == 2, str(code))
check("没填指令是盲区", "没填指令" in out)

code, out = r(cmd="MC_ImmediateStop")
check("MC_ImmediateStop 退 2", code == 2, str(code))
check("MC_ImmediateStop 说清没有独立页", "没有独立页面" in out)

code, out = r(cmd="MC_GroupStop")
check("MC_GroupStop 是盲区", "g2_group_blend_check.py" in out)

code, out = r(fw="")
check("没填固件是盲区", "没填固件版本" in out)

code, out = r(want_state="")
check("没填期望状态是盲区", "没填期望停止后状态" in out)

code, out = r(jerk="5")
check("Stop 填 Jerk 是盲区", "MC_Stop 填了 Jerk" in out)
check("Stop 填 Jerk 不进 ST8", "ST8" not in codes(out))

code, out = r(jerk="5", fw="V3.0.1")
check("Stop 填 Jerk 且固件老也不报 ST8",
      "ST8" not in codes(out), str(codes(out)))
check("Stop 填 Jerk 且固件老仍落盲区", "MC_Stop 填了 Jerk" in out)
check("Stop 填 Jerk 且固件老退 2", code == 2, str(code))

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(decel="0", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

code, out = r(want_buffer="", want_restart="")
check("两个意图列留空不落盲区",
      "没填期望减速中可接新指令" not in out
      and "没填期望停止后直接再启动" not in out)

check("盲区段的标题写明不是通过", "不是通过" in st.render([], ["x"], [{}]))

# ---------------------------------------------------------------- 7. 输出
print("--- 7. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in st.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])

code, out = r(decel="0")
check("有问题的表也带边界", "边界：" in out)
check("首行报出三档计数", "问题 1 条" in out.splitlines()[0],
      out.splitlines()[0])

warn_first = dict(BASE, seg="1", decel="0")
err_last = dict(BASE, seg="2", cmd="MC_MoveJog")
code, out = run(table(row(**warn_first), row(**err_last)))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(**dict(BASE, seg="12", cmd="停止")),
                      row(**dict(BASE, seg="3", cmd="停止"))))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**BASE),
                   row(**dict(BASE, seg="2", decel="0")),
                   row(**dict(BASE, seg="3", cmd=""))), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = st.main(["check", str(p)])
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
check("--json 有 boundary", data["boundary"] == st.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10,
      str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: st.SEVERITY[c] for c in st.CHECK_CODES})

code, out = r("--json", decel="0")
data = json.loads(out)
check("--json 报出 ST6", [f["code"] for f in data["findings"]] == ["ST6"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 停止与暂停指令语义" in out)
check("--map 之后仍有核对结果", "边界：" in out)

# ---------------------------------------------------------------- 8. demo
print("--- 8. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十二行", len(lines) == 23, str(len(lines)))
check("demo 表头十四列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十四列", all(len(l.split(",")) == 14 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = st.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(st.CHECK_CODES),
      str(set(st.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)

rows = st._demo_rows()
check("demo 行数 22", len(rows) == 22, str(len(rows)))
check("demo 段号不重复", len({x["seg"] for x in rows}) == 22)
check("demo 段号从 1 连续", [x["seg"] for x in rows]
      == [str(i) for i in range(1, 23)])

findings, blind = st.check(rows)
check("check 直接调用也出十条码",
      {f["code"] for f in findings} == set(st.CHECK_CODES),
      str(set(st.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用也有盲区", len(blind) >= 5, str(len(blind)))

# ---------------------------------------------------------------- 9. 读表
print("--- 9. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = st.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,指令\n1,MC_Stop\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名中文", "结论" in out)

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = st.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = st.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

spaced = ["段号", "指令", "固件版本", "轴类型", "正在执行的运动", "减速度",
          "加加速度", "Execute写法", "期望停止后状态", "可缓冲",
          "再启动", "扭矩模式", "结论", "备注"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = st.main(["check", str(p)])
check("别名列名也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(**dict(BASE, seg="A1"))))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

_n[0] += 1
p = TMP / f"nofile{_n[0]}.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ncode = st.main(["check", str(p)])
check("文件不存在退 3", ncode == 3, str(ncode))
check("文件不存在说清路径", "文件不存在" in buf.getvalue())

# ---------------------------------------------------------------- 10. 文档
print("--- 10. 文档 ---")
check("文档有十个二级标题", DOC.count("\n## ") == 10, str(DOC.count("\n## ")))
check("文档有 ST 表十行", all(f"| {c} |" in DOC for c in st.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (ST\d) \|", DOC)) == set(st.CHECK_CODES),
      str(set(re.findall(r"\| (ST\d) \|", DOC)) ^ set(st.CHECK_CODES)))
check("文档引停止指令原话", "用于运动轴的停止" in DOC)
check("文档引暂停指令原话", "临时性" in DOC)
check("文档引 Stopping 锁原话", "均无法对该轴进行运动操作" in DOC)
check("文档引电平语义原话",
      "Execute 仍为 TRUE 或速度尚未归零期间" in DOC)
check("文档引 Done 且 Execute 为 FALSE", "Done 已置为 TRUE 且 Execute 为 FALSE" in DOC)
check("文档引扭矩模式不生效", "MC_STOP 不生效" in DOC)
check("文档引 Halt 转断续运动", "断续运动状态" in DOC)
check("文档引 Jerk 的曲线含义", "S 形速度曲线" in DOC)
check("文档引 Jerk 版本原话", "V3.0.1 及之前的版本中无效" in DOC)
check("文档引三条轴适用", "IRT 轴、PTO 轴和虚轴" in DOC)
check("文档引 RT 组态原话", "RT 网络则不支持" in DOC)
check("文档写清 MC_Home 的不对称",
      "MC_Halt 停不了 MC_Home" in DOC or "停不了" in DOC)
check("文档写清 MC_PhasingRelative 的反向不对称",
      "MC_PhasingRelative" in DOC)
check("文档写清两张表只差两处", "差别只有两处" in DOC)
check("文档写清缓冲与中止是两件事", "缓冲是**接上继续**" in DOC)
check("文档写清判定顺序",
      "ST0 → ST1 → ST5 → ST4 → ST3 → ST2 → ST9 → ST7 → ST8 → ST6" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清 Stop 的 Jerk 落盲区",
      "本包**落盲区**" in DOC or "落盲区" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档带 FAQ 编号", "materialaggregation_5487" in DOC)
check("文档带两页编号",
      "materialaggregation_5638" in DOC and "materialaggregation_5637" in DOC)
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_restart_check.py", "g2_probe_check.py",
                             "g2_group_blend_check.py", "motion_check.py")))
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-stop.md").read_bytes()
      .count(b"\r\n") > 200)

# ---------------------------------------------------------------- 11. 只读
print("--- 11. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF", b"\r\n" not in (ROOT / "scripts" /
                                     "g2_stop_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("map 里带两页编号",
      "materialaggregation_5638" in st._map_text()
      and "materialaggregation_5637" in st._map_text())
check("map 里说清 Stop 的可缓冲是空的",
      "可缓冲列表是空的" in st._map_text())
check("map 里说清不对称",
      "注意里面没有 MC_Home" in st._map_text())
check("map 里带两个白填", "两个「白填」" in st._map_text())

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(st.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
