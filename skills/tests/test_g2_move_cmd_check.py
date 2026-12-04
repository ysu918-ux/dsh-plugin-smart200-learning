#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_move_cmd_check.py —— 单轴定位与点动核对的回归（纯离线）。

钉十一类事：

1. **常量**：两条指令、七条范围外的单轴指令、四种轴类型、两种轴模式、五个轴状态、
   `Standstill` 与 `Homed` 两个可触发状态、`Direction` 四档、`BufferMode` 两档、
   十条码与九 ERROR 一 WARN 的分布、九条 BOUNDARY、十六列别名齐全。
2. **解析**：指令（含范围外的单轴指令）、轴类型（编码器轴要先于虚轴判）、轴模式、
   轴状态（`ErrorStop` 先于 `Stopping`）、`Direction` 与 `BufferMode` 的整数校验、
   固件版本（V3 / V3.0 / V3.0.1 / V2.8）、结论、布尔与留空的区别。
3. **逐码**：MV0~MV9 每条单独命中一次，并核对文案引的官方原话。
4. **MV1 只对绝对定位**：点动页没写状态前提，`Disabled` 的点动行不报 MV1；三个
   不生效状态（`Disabled` / `Stopping` / `ErrorStop`）各自报一次，`Standstill` 与
   `Homed` 都算生效。
5. **MV2 与 MV3 的分界**：位置可以负、速度不能负；`Direction` 在点动行与线性轴上
   都报 MV3，但在旋转轴上报 MV4。
6. **MV6 两条分支**：点动自己填 `BufferMode`，以及绝对定位想接在点动后面。
7. **MV8 的支持面**：`PTO` 与编码器轴报错，`IRT` 与虚轴不报；`SpeedControlled=0`
   一律不报。
8. **判定顺序** MV0 → MV1 → MV7 → MV2 → MV3 → MV4 → MV5 → MV8 → MV6 → MV9，
   一行只报第一处。
9. **盲区**：没填指令 / 轴类型 / 轴状态 / 轴模式 / 目标速度 / 结论、范围外的指令、
   绝对定位填了 `SpeedControlled`、点动填了 `Jerk` 却没填固件、填「不确定」。
10. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前、行号按数字排、
    `--json` 与 `--map` 可用；`demo` 23 行覆盖全部十个码并有五条盲区。
11. **读表**与**文档一致**与**只读**。

跑法：python tests/test_g2_move_cmd_check.py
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

import g2_move_cmd_check as mv  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-move-cmd.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_move_cmd_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="mvchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "固件版本", "轴类型", "轴模式", "轴状态", "目标速度",
        "Direction", "BufferMode", "上一条指令", "SpeedControlled",
        "JogForward", "JogBackward", "加加速度", "结论", "备注"]
ORDER = ["seg", "cmd", "fw", "axis", "mode", "state", "velocity", "direction",
         "buffer", "prev", "speedctrl", "jogf", "jogb", "jerk", "verdict",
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
            code = mv.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(MV\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = mv.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", cmd="MC_MoveAbsolute", fw="V3.2", axis="IRT", mode="旋转",
            state="Standstill", velocity="100", direction="0", buffer="0",
            prev="无", speedctrl="", jogf="", jogb="", jerk="0",
            verdict="正常", note="")

JOG = dict(BASE, cmd="MC_MoveJog", direction="", buffer="", state="",
           jogf="是", jogb="否", speedctrl="0")


def r(*args: str, **kw):
    """一条绝对定位行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


def j(*args: str, **kw):
    """一条点动行。"""
    m = dict(JOG)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("只判两条指令",
      mv.CMDS == ("MC_MoveAbsolute", "MC_MoveJog"), str(mv.CMDS))
check("范围外七条单轴指令", len(mv.ROUTED) == 7, str(len(mv.ROUTED)))
check("范围外的指令都有归属",
      all(len(v) > 10 for v in mv.ROUTED.values()))
check("MC_MoveRelative 指给 motion_check",
      "motion_check.py" in mv.ROUTED["MC_MoveRelative"])
check("MC_MoveVelocity 指给 restart",
      "g2_restart_check.py" in mv.ROUTED["MC_MoveVelocity"])
check("MC_Home 指给 home", "g2_home_check.py" in mv.ROUTED["MC_Home"])
check("MC_Stop 指给 stop", "g2_stop_check.py" in mv.ROUTED["MC_Stop"])
check("MC_Halt 指给 stop", "g2_stop_check.py" in mv.ROUTED["MC_Halt"])
check("MC_TouchProbe 指给 probe",
      "g2_probe_check.py" in mv.ROUTED["MC_TouchProbe"])
check("MC_Reset 指给 power", "g2_power_check.py" in mv.ROUTED["MC_Reset"])
check("速度控制模式只两种轴支持",
      mv.SPEED_OK_AXES == ("IRT", "虚轴"), str(mv.SPEED_OK_AXES))
check("五种轴类型",
      mv.AXIS_TYPES == ("IRT", "PTO", "虚轴", "编码器轴", "不确定"),
      str(mv.AXIS_TYPES))
check("两种轴模式加不确定",
      mv.MODES == ("线性", "旋转", "不确定"), str(mv.MODES))
check("六个轴状态",
      mv.AXIS_STATES == ("Standstill", "Homed", "Disabled", "Stopping",
                         "ErrorStop", "不确定"), str(mv.AXIS_STATES))
check("可触发的状态只有两个",
      mv.MOVE_OK_STATES == ("Standstill", "Homed"), str(mv.MOVE_OK_STATES))
check("Direction 四档", mv.DIRECTIONS == (0, 1, 2, 3), str(mv.DIRECTIONS))
check("Direction 档位说明四档", len(mv.DIR_DESC) == 4, str(mv.DIR_DESC))
check("0 是正向", mv.DIR_DESC[0] == "正向")
check("1 是负向", mv.DIR_DESC[1] == "负向")
check("2 是最短距离", mv.DIR_DESC[2] == "最短距离")
check("3 是当前方向", mv.DIR_DESC[3] == "当前方向")
check("BufferMode 两档", mv.BUFFERS == (0, 1), str(mv.BUFFERS))
check("0 是打断模式", mv.BUFF_DESC[0] == "打断模式")
check("1 是缓冲模式", mv.BUFF_DESC[1] == "缓冲模式")
check("三种结论", mv.VERDICTS == ("正常", "有风险", "不确定"))
check("十条码", len(mv.CHECK_CODES) == 10, str(mv.CHECK_CODES))
check("码是 MV0 到 MV9",
      mv.CHECK_CODES == tuple(f"MV{i}" for i in range(10)))
check("MV0 是 ERROR", mv.SEVERITY["MV0"] == "ERROR")
check("MV1 是 ERROR", mv.SEVERITY["MV1"] == "ERROR")
check("MV2 是 ERROR", mv.SEVERITY["MV2"] == "ERROR")
check("MV3 是 ERROR", mv.SEVERITY["MV3"] == "ERROR")
check("MV4 是 ERROR", mv.SEVERITY["MV4"] == "ERROR")
check("MV5 是 ERROR", mv.SEVERITY["MV5"] == "ERROR")
check("MV6 是 ERROR", mv.SEVERITY["MV6"] == "ERROR")
check("MV7 是 ERROR", mv.SEVERITY["MV7"] == "ERROR")
check("MV8 是 ERROR", mv.SEVERITY["MV8"] == "ERROR")
check("MV9 是 WARN", mv.SEVERITY["MV9"] == "WARN")
check("九条 ERROR 一条 WARN",
      sum(1 for c in mv.CHECK_CODES if mv.SEVERITY[c] == "ERROR") == 9)
check("每个码都有说明", all(c in mv._CODE_DESC for c in mv.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in mv._CODE_DESC.values()))
check("说明里没有裸「盲区」",
      not any("盲区" in v for v in mv._CODE_DESC.values()))
check("Jerk 分界是 V3.0.1", mv._JERK_FW_FIX == (3, 0, 1),
      str(mv._JERK_FW_FIX))
check("BOUNDARY 九条", len(mv.BOUNDARY) == 9, str(len(mv.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in mv.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in mv.BOUNDARY))
check("BOUNDARY 说清按两者之一判",
      any("两者之一" in b for b in mv.BOUNDARY))
check("BOUNDARY 把缓冲组合指给 blend",
      any("g2_group_blend_check.py" in b for b in mv.BOUNDARY))
check("BOUNDARY 说清只引两个码",
      any("16#1080" in b and "0x1038" in b for b in mv.BOUNDARY))
check("十六列别名都齐",
      set(mv.COL_ALIAS) == set(ORDER), str(set(mv.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in mv.COL_ALIAS.values()))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("指令：MC_MoveAbsolute",
      mv.parse_cmd("MC_MoveAbsolute") == ("MC_MoveAbsolute", None))
check("指令：小写也认",
      mv.parse_cmd("mc_moveabsolute") == ("MC_MoveAbsolute", None))
check("指令：带空格也认",
      mv.parse_cmd(" MC MoveAbsolute ") == ("MC_MoveAbsolute", None))
check("指令：MC_MoveJog", mv.parse_cmd("MC_MoveJog") == ("MC_MoveJog", None))
check("指令：MC_MoveRelative 认得但不在范围",
      mv.parse_cmd("MC_MoveRelative") == ("MC_MoveRelative", None))
check("指令：MC_MoveVelocity 认得但不在范围",
      mv.parse_cmd("MC_MoveVelocity") == ("MC_MoveVelocity", None))
check("指令：MC_Halt 认得但不在范围",
      mv.parse_cmd("MC_Halt") == ("MC_Halt", None))
check("指令：留空不报", mv.parse_cmd("") == (None, None))
check("指令：中文认不出报错", mv.parse_cmd("伺服")[1] is not None)
check("指令：报错里点名两条",
      all(x in mv.parse_cmd("伺服")[1]
          for x in ("MC_MoveAbsolute", "MC_MoveJog")))
check("指令：不认识的 MC 名也报错", mv.parse_cmd("MCFoo")[1] is not None)
check("轴类型：IRT", mv.parse_axis("IRT") == ("IRT", None))
check("轴类型：IRT轴 也认", mv.parse_axis("IRT轴") == ("IRT", None))
check("轴类型：PTO", mv.parse_axis("PTO") == ("PTO", None))
check("轴类型：脉冲轴 也认", mv.parse_axis("脉冲轴") == ("PTO", None))
check("轴类型：虚轴", mv.parse_axis("虚轴") == ("虚轴", None))
check("轴类型：编码器轴", mv.parse_axis("编码器轴") == ("编码器轴", None))
check("轴类型：encoder 也认",
      mv.parse_axis("Encoder") == ("编码器轴", None))
check("轴类型：不确定", mv.parse_axis("不确定") == ("不确定", None))
check("轴类型：留空不报", mv.parse_axis("") == (None, None))
check("轴类型：认不出报错", mv.parse_axis("步进")[1] is not None)
check("轴类型：报错里点名五种",
      all(x in mv.parse_axis("步进")[1]
          for x in ("IRT", "PTO", "虚轴", "编码器轴", "不确定")))
check("轴模式：旋转", mv.parse_mode("旋转") == ("旋转", None))
check("轴模式：旋转模式 也认", mv.parse_mode("旋转模式") == ("旋转", None))
check("轴模式：rotary 也认", mv.parse_mode("Rotary") == ("旋转", None))
check("轴模式：线性", mv.parse_mode("线性") == ("线性", None))
check("轴模式：直线 也认", mv.parse_mode("直线") == ("线性", None))
check("轴模式：不确定", mv.parse_mode("不确定") == ("不确定", None))
check("轴模式：留空不报", mv.parse_mode("") == (None, None))
check("轴模式：认不出报错", mv.parse_mode("来回")[1] is not None)
check("轴状态：Standstill",
      mv.parse_state("Standstill") == ("Standstill", None))
check("轴状态：静止 也认", mv.parse_state("静止") == ("Standstill", None))
check("轴状态：Homed", mv.parse_state("Homed") == ("Homed", None))
check("轴状态：已回零 也认", mv.parse_state("已回零") == ("Homed", None))
check("轴状态：Disabled", mv.parse_state("Disabled") == ("Disabled", None))
check("轴状态：禁用 也认", mv.parse_state("禁用") == ("Disabled", None))
check("轴状态：Stopping", mv.parse_state("Stopping") == ("Stopping", None))
check("轴状态：停止中 也认", mv.parse_state("停止中") == ("Stopping", None))
check("轴状态：ErrorStop", mv.parse_state("ErrorStop") == ("ErrorStop", None))
check("轴状态：错误停止 也认",
      mv.parse_state("错误停止") == ("ErrorStop", None))
check("轴状态：ErrorStop 先于 Stopping 判",
      mv.parse_state("ErrorStop")[0] == "ErrorStop")
check("轴状态：不确定", mv.parse_state("不确定") == ("不确定", None))
check("轴状态：留空不报", mv.parse_state("") == (None, None))
check("轴状态：认不出报错", mv.parse_state("停好了")[1] is not None)
check("结论：正常", mv.parse_verdict("正常") == ("正常", None))
check("结论：有风险", mv.parse_verdict("有风险") == ("有风险", None))
check("结论：不确定", mv.parse_verdict("不确定") == ("不确定", None))
check("结论：留空不报", mv.parse_verdict("") == (None, None))
check("结论：认不出报错", mv.parse_verdict("大概")[1] is not None)
check("布尔：是", mv.parse_bool("是") is True)
check("布尔：√", mv.parse_bool("√") is True)
check("布尔：否", mv.parse_bool("否") is False)
check("布尔：×", mv.parse_bool("×") is False)
check("布尔：留空", mv.parse_bool("") is None)
check("上一条：MC_MoveJog",
      mv.parse_prev("MC_MoveJog") == ("MC_MoveJog", None))
check("上一条：无", mv.parse_prev("无") == ("", None))
check("上一条：没有 也认", mv.parse_prev("没有") == ("", None))
check("上一条：留空不报", mv.parse_prev("") == (None, None))
check("上一条：认不出报错", mv.parse_prev("先点动")[1] is not None)
check("数字：整数", mv.parse_num("100") == (100.0, None))
check("数字：负数", mv.parse_num("-50") == (-50.0, None))
check("数字：带单位也认", mv.parse_num("100 mm/s") == (100.0, None))
check("数字：留空不报", mv.parse_num("") == (None, None))
check("数字：中文报错", mv.parse_num("一百")[1] is not None)
check("数字：两个数字报错", mv.parse_num("100~200")[1] is not None)
check("整数：小数报错", mv.parse_int01("1.5", "Direction")[1] is not None)
check("整数：报错带上字段名",
      "Direction" in mv.parse_int01("1.5", "Direction")[1])
check("固件：V3.2", mv.parse_fw("V3.2") == ((3, 2, 0), None))
check("固件：不带 V 也认", mv.parse_fw("3.2") == ((3, 2, 0), None))
check("固件：V3.0.1", mv.parse_fw("V3.0.1") == ((3, 0, 1), None))
check("固件：V2.8", mv.parse_fw("V2.8") == ((2, 8, 0), None))
check("固件：留空不报", mv.parse_fw("") == (None, None))
check("固件：认不出报错", mv.parse_fw("V3")[1] is not None)
check("固件：不像 SMART 版本报错", mv.parse_fw("V4.1")[1] is not None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "这一张表里的运动参数与前提自洽" in out)

code, out = r(cmd="伺服")
check("MV0 退 1", code == 1, str(code))
check("MV0 报出（指令认不出）", codes(out) == {"MV0"}, str(codes(out)))
check("MV0 说清只认两条", "只认 MC_MoveAbsolute / MC_MoveJog" in out)

code, out = r(axis="步进")
check("MV0 抓轴类型认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(mode="来回")
check("MV0 抓轴模式认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(state="停好了")
check("MV0 抓轴状态认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(velocity="一百")
check("MV0 抓速度认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(direction="1.5")
check("MV0 抓 Direction 不是整数", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(buffer="两档")
check("MV0 抓 BufferMode 认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(speedctrl="开")
check("MV0 抓 SpeedControlled 认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(jerk="快")
check("MV0 抓 Jerk 认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(prev="先点动")
check("MV0 抓上一条认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(fw="V3")
check("MV0 抓固件认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(verdict="大概")
check("MV0 抓结论认不出", codes(out) == {"MV0"}, str(codes(out)))

code, out = r(state="Disabled")
check("MV1 报出（没使能）", codes(out) == {"MV1"}, str(codes(out)))
check("MV1 引状态前提原话",
      "只有当轴状态处于 Standstill 和 Homed 时" in out)
check("MV1 说清触发不生效", "才会生效" in out)

code, out = r(state="Stopping")
check("MV1 报出（正在停）", codes(out) == {"MV1"}, str(codes(out)))

code, out = r(state="ErrorStop")
check("MV1 报出（出错停）", codes(out) == {"MV1"}, str(codes(out)))

code, out = r(state="Homed")
check("Homed 也能触发", codes(out) == set(), str(codes(out)))
check("Homed 退 0", code == 0, str(code))

code, out = r(velocity="0")
check("MV2 报出（速度填 0）", codes(out) == {"MV2"}, str(codes(out)))
check("MV2 引只写正值", "只写「正值」" in out)
check("MV2 说清位置可以负", "位置才可以负" in out or "位置可以" in out)

code, out = r(velocity="-50")
check("MV2 报出（速度填负）", codes(out) == {"MV2"}, str(codes(out)))

code, out = r(velocity="-0.5")
check("MV2 抓小数负速度", codes(out) == {"MV2"}, str(codes(out)))

code, out = r(mode="线性", direction="1")
check("MV3 报出（线性模式填 Direction）", codes(out) == {"MV3"},
      str(codes(out)))
check("MV3 引只在旋转模式生效原话",
      "该参数只有在轴类型为旋转模式时才会生效" in out)

code, out = j(direction="0")
check("MV3 报出（点动填 Direction）", codes(out) == {"MV3"}, str(codes(out)))
check("MV3 说清点动没有这个引脚", "没有 Direction 这个输入端" in out)

code, out = r(direction="4")
check("MV4 报出", codes(out) == {"MV4"}, str(codes(out)))
check("MV4 引四档", "0 正向、1 负向" in out)
check("MV4 引最短距离", "最短距离" in out)

code, out = r(direction="-1")
check("MV4 抓负数", codes(out) == {"MV4"}, str(codes(out)))

code, out = r(direction="5")
check("MV4 抓 5", codes(out) == {"MV4"}, str(codes(out)))

code, out = r(buffer="2")
check("MV5 报出", codes(out) == {"MV5"}, str(codes(out)))
check("MV5 引两档", "0 打断模式、1 缓冲模式" in out)

code, out = r(buffer="-1")
check("MV5 抓负数", codes(out) == {"MV5"}, str(codes(out)))

code, out = j(buffer="1")
check("MV6 报出（点动填 BufferMode）", codes(out) == {"MV6"},
      str(codes(out)))
check("MV6 引无法被缓冲原话",
      "MC_MoveJog指令无法由任何运动控制指令缓冲" in out)
check("MV6 引无法缓冲到别人", "无法缓冲到任何运动控制指令" in out)

code, out = j(buffer="0")
check("MV6 点动填 0 也算填错", codes(out) == {"MV6"}, str(codes(out)))

code, out = r(prev="MC_MoveJog", buffer="1")
check("MV6 报出（想接在点动后面）", codes(out) == {"MV6"}, str(codes(out)))

code, out = r(prev="MC_MoveAbsolute", buffer="1")
check("接在绝对定位后面不报", codes(out) == set(), str(codes(out)))

code, out = j(jogf="是", jogb="是")
check("MV7 报出", codes(out) == {"MV7"}, str(codes(out)))
check("MV7 引 16#1080", "16#1080" in out)
check("MV7 说清是减速停不是急停", "减速至静止" in out)
check("MV7 说清切掉一个会自动复位", "自动复位故障" in out)

code, out = j(jogf="否", jogb="否")
check("两个方向都不给不报", codes(out) == set(), str(codes(out)))

code, out = j(axis="PTO", speedctrl="1")
check("MV8 报出（PTO）", codes(out) == {"MV8"}, str(codes(out)))
check("MV8 引支持面原话",
      "仅 IRT 轴和虚轴支持速度控制模式" in out)
check("MV8 引 0x1038", "0x1038" in out)

code, out = j(axis="编码器轴", speedctrl="1")
check("MV8 报出（编码器轴）", codes(out) == {"MV8"}, str(codes(out)))

code, out = j(axis="IRT", speedctrl="1")
check("IRT 支持速度控制不报", codes(out) == set(), str(codes(out)))

code, out = j(axis="虚轴", speedctrl="1")
check("虚轴支持速度控制不报", codes(out) == set(), str(codes(out)))

code, out = j(axis="PTO", speedctrl="0")
check("PTO 用位置控制不报", codes(out) == set(), str(codes(out)))

code, out = j(jerk="10", fw="V3.0.1")
check("MV9 报出", codes(out) == {"MV9"}, str(codes(out)))
check("MV9 是 WARN", "[WARN]  MV9" in out or "[WARN] MV9" in out, out)
check("MV9 引固件分界原话",
      "在固件版本V3.0.1及之前的版本中无效" in out)
check("MV9 说清不报错", "不报错" in out)

code, out = j(jerk="10", fw="V3.0")
check("V3.0 也落 MV9", codes(out) == {"MV9"}, str(codes(out)))

code, out = j(jerk="10", fw="V2.8")
check("V2.8 也落 MV9", codes(out) == {"MV9"}, str(codes(out)))

code, out = j(jerk="10", fw="V3.1")
check("V3.1 有效不报", codes(out) == set(), str(codes(out)))

code, out = j(jerk="0", fw="V3.0.1")
check("Jerk 填 0 不报", codes(out) == set(), str(codes(out)))

code, out = r(jerk="10", fw="V3.0.1")
check("绝对定位不判 Jerk 固件分界", codes(out) == set(), str(codes(out)))

# ---------------------------------------------------------------- 4. MV1 只对绝对定位
print("--- 4. MV1 只对绝对定位 ---")
code, out = j(state="Disabled")
check("点动 Disabled 不报 MV1", codes(out) == set(), str(codes(out)))
check("点动 Disabled 退 0", code == 0, str(code))

code, out = j(state="ErrorStop")
check("点动 ErrorStop 不报 MV1", codes(out) == set(), str(codes(out)))

check("文档写清点动不加状态前提", "点动不加状态前提" in DOC)
check("states 写清点动没写状态前提", "点动" in mv._states_text()
      and "没写状态前提" in mv._states_text())

# ---------------------------------------------------------------- 5. MV2 与 MV3
print("--- 5. MV2 与 MV3 的分界 ---")
code, out = r(velocity="0", direction="4")
check("速度先于 Direction 取值", codes(out) == {"MV2"}, str(codes(out)))

code, out = r(mode="线性", direction="4")
check("线性模式先报白填不报越界", codes(out) == {"MV3"}, str(codes(out)))

code, out = r(mode="旋转", direction="4")
check("旋转模式才报越界", codes(out) == {"MV4"}, str(codes(out)))

code, out = r(mode="旋转", direction="")
check("Direction 留空不报 MV3", codes(out) == set(), str(codes(out)))

# ---------------------------------------------------------------- 6. 顺序
print("--- 6. 顺序 ---")
code, out = r(cmd="伺服", state="Disabled")
check("认不出时只报 MV0", codes(out) == {"MV0"}, str(codes(out)))

code, out = j(jogf="是", jogb="是", velocity="0")
check("MV7 压在 MV2 前面", codes(out) == {"MV7"}, str(codes(out)))

code, out = r(velocity="0", mode="线性", direction="1")
check("MV2 压在 MV3 前面", codes(out) == {"MV2"}, str(codes(out)))

code, out = r(direction="4", buffer="2")
check("MV4 压在 MV5 前面", codes(out) == {"MV4"}, str(codes(out)))

code, out = j(buffer="2", axis="PTO", speedctrl="1")
check("MV5 压在 MV8 前面", codes(out) == {"MV5"}, str(codes(out)))

code, out = j(axis="PTO", speedctrl="1", buffer="1")
check("MV8 压在 MV6 前面", codes(out) == {"MV8"}, str(codes(out)))

code, out = j(buffer="1", jerk="10", fw="V3.0.1")
check("MV6 压在 MV9 前面", codes(out) == {"MV6"}, str(codes(out)))

code, out = r(state="Disabled", velocity="0")
check("MV1 压在 MV2 前面", codes(out) == {"MV1"}, str(codes(out)))

check("顺序声明与实现一致",
      "MV0 → MV1 → MV7 → MV2 → MV3 → MV4 → MV5 → MV8 → MV6 → MV9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("map 里也写了码表", all(c in mv._map_text() for c in mv.CHECK_CODES))

code, out = r(velocity="0")
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) == 1, out)

# ---------------------------------------------------------------- 7. 盲区
print("--- 7. 盲区 ---")
code, out = r(cmd="")
check("没填指令退 2", code == 2, str(code))
check("没填指令是盲区", "没填指令" in out)

code, out = r(cmd="MC_MoveRelative")
check("范围外的指令退 2", code == 2, str(code))
check("范围外的指令指出归谁", "motion_check.py" in out)

code, out = r(cmd="MC_MoveVelocity")
check("MC_MoveVelocity 指给 restart", "g2_restart_check.py" in out)

code, out = r(cmd="MC_Home")
check("MC_Home 指给 home", "g2_home_check.py" in out)

code, out = r(cmd="MC_Halt")
check("MC_Halt 指给 stop", "g2_stop_check.py" in out)

code, out = r(cmd="MC_TouchProbe")
check("MC_TouchProbe 指给 probe", "g2_probe_check.py" in out)

code, out = r(cmd="MC_Reset")
check("MC_Reset 指给 power", "g2_power_check.py" in out)

code, out = r(axis="")
check("没填轴类型是盲区", "没填轴类型" in out)

code, out = r(axis="不确定")
check("轴类型填不确定是盲区", "轴类型填了不确定" in out)

code, out = r(state="")
check("没填轴状态是盲区", "没填轴状态" in out)

code, out = r(state="不确定")
check("轴状态填不确定是盲区", "轴状态填了不确定" in out)

code, out = r(mode="", direction="2")
check("没填轴模式是盲区", "没填轴模式" in out)

code, out = r(mode="不确定", direction="2")
check("轴模式填不确定是盲区", "轴模式填了不确定" in out)

code, out = r(mode="", direction="")
check("Direction 留空时不追问轴模式", "没填轴模式" not in out)

code, out = r(velocity="")
check("没填目标速度是盲区", "没填目标速度" in out)

code, out = j(jerk="10", fw="")
check("点动填 Jerk 没填固件是盲区", "没填固件版本" in out)

code, out = j(jerk="0", fw="")
check("Jerk 填 0 不追问固件", "没填固件版本" not in out)

code, out = r(speedctrl="0")
check("绝对定位填 SpeedControlled 是盲区",
      "没有 SpeedControlled 这个引脚" in out)

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(verdict="不确定")
check("结论填不确定是盲区", "结论填了不确定" in out)

code, out = r(jogf="", jogb="")
check("点动两个方向都留空不落盲区", code == 0, str(code))

code, out = r(cmd="伺服", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

check("盲区段的标题写明不是通过", "不是通过" in mv.render([], ["x"], [{}]))
check("盲区段逐条带圆点", "  · 第 1 行" in mv.render([], ["第 1 行：x"], [{}]))

# ---------------------------------------------------------------- 8. 输出
print("--- 8. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in mv.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])
check("干净表首行三档计数",
      "核对 1 行，问题 0 条，没查出问题但有盲区 0 条" in out,
      out.splitlines()[0])

code, out = r(state="Disabled")
check("有问题的表也带边界", "边界：" in out)
check("首行报出问题条数", "问题 1 条" in out.splitlines()[0],
      out.splitlines()[0])

code, out = run(table(row(**dict(BASE, seg="1", jerk="10", fw="V3.0.1",
                                 cmd="MC_MoveJog", direction="", buffer="",
                                 state="", jogf="是", jogb="否")),
                      row(**dict(BASE, seg="2", state="Disabled"))))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(**dict(BASE, seg="12", state="Disabled")),
                      row(**dict(BASE, seg="3", state="Disabled"))))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**dict(BASE, state="Disabled")),
                   row(**dict(BASE, seg="2", verdict=""))),
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = mv.main(["check", str(p)])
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
check("--json 有 boundary", data["boundary"] == mv.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10, str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: mv.SEVERITY[c] for c in mv.CHECK_CODES})

code, out = r("--json", state="Disabled")
data = json.loads(out)
check("--json 报出 MV1",
      [f["code"] for f in data["findings"]] == ["MV1"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))
check("--json 每条带行号", all("where" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 单轴定位与点动的参数与前提" in out)
check("--map 之后仍有核对结果", "边界：" in out)

code, out = r("--json", "--map")
check("--json 与 --map 同时给也只出 JSON",
      isinstance(json.loads(out), dict))

# ---------------------------------------------------------------- 9. states / map
print("--- 9. states / map ---")
code, out = call("states")
check("states 退出 0", code == 0, str(code))
check("states 打出 Standstill", "Standstill" in out)
check("states 打出 Homed", "Homed" in out)
check("states 打出 Disabled", "Disabled" in out)
check("states 打出 Stopping", "Stopping" in out)
check("states 打出 ErrorStop", "ErrorStop" in out)
check("states 说清按两者之一判", "两者之一" in out)
check("states 说清 Direction 只在旋转模式",
      "只在旋转模式下生效" in out)
check("states 说清速度不靠符号", "方向不靠符号" in out)
check("states 说清 16#1080", "16#1080" in out)
check("states 说清两条指令的差别", "完全不能缓冲" in out)

code, out = call("map")
check("map 退出 0", code == 0, str(code))
check("map 带两页编号",
      all(f"materialaggregation_{n}" in out for n in ("5641", "5639")))
check("map 写清状态前提",
      "只有当轴状态处于 Standstill 和 Homed 时" in out)
check("map 写清 Direction 四档", "2-最短距离" in out)
check("map 写清 Direction 生效范围",
      "该参数只有在轴类型为旋转模式时才会生效" in out)
check("map 写清 BufferMode 两档", "0：打断模式，1：缓冲模式" in out)
check("map 写清 16#1080", "16#1080" in out)
check("map 写清速度控制支持面",
      "仅 IRT 轴和虚轴支持速度控制模式" in out)
check("map 写清 0x1038", "将返回错误码 0x1038" in out)
check("map 写清 Jerk 固件分界", "V3.0.1及之前的版本中无效" in out)
check("map 写清点动不能被缓冲",
      "无法由任何运动控制指令缓冲" in out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out)
check("map 写清只引两个码", "其余错误码不解释" in out)

# ---------------------------------------------------------------- 10. demo
print("--- 10. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十三行", len(lines) == 24, str(len(lines)))
check("demo 表头十六列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十六列", all(len(l.split(",")) == 16 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = mv.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(mv.CHECK_CODES),
      str(set(mv.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)
check("demo 首行计数", "核对 23 行，问题 14 条" in dout.splitlines()[0],
      dout.splitlines()[0])

rows = mv._demo_rows()
check("demo 行数 23", len(rows) == 23, str(len(rows)))
check("demo 段号从 1 连续",
      [x["seg"] for x in rows] == [str(i) for i in range(1, 24)])

findings, blind = mv.check(rows)
check("check 直接调用也出十个码",
      {f["code"] for f in findings} == set(mv.CHECK_CODES),
      str(set(mv.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用有十四条问题", len(findings) == 14, str(len(findings)))
check("check 直接调用有五条盲区", len(blind) == 5, str(len(blind)))
check("demo 里每行最多一条问题",
      len(findings) == len({f["where"] for f in findings}),
      str(len(findings)))

# ---------------------------------------------------------------- 11. 读表
print("--- 11. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = mv.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,指令\n1,MC_MoveAbsolute\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名中文", "结论" in out)
check("缺列时指路 map", "map" in out)

code, out = run("指令,结论\nMC_MoveAbsolute,正常\n")
check("缺段号也报出来", "段号" in out)

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = mv.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = mv.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

spaced = ["段号", "指令", "固件", "轴", "模式", "状态", "速度", "方向",
          "缓冲", "上一条", "速度控制", "正向点动", "反向点动", "Jerk",
          "判断", "说明"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = mv.main(["check", str(p)])
check("别名列名也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(**dict(BASE, seg="A1"))))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

_n[0] += 1
p = TMP / f"nofile{_n[0]}.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ncode = mv.main(["check", str(p)])
check("文件不存在退 3", ncode == 3, str(ncode))
check("文件不存在说清路径", "文件不存在" in buf.getvalue())

# ---------------------------------------------------------------- 12. 文档
print("--- 12. 文档 ---")
check("文档有十二个二级标题", DOC.count("\n## ") == 12,
      str(DOC.count("\n## ")))
check("文档有 MV 表十行", all(f"| {c} |" in DOC for c in mv.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (MV\d) \|", DOC)) == set(mv.CHECK_CODES),
      str(set(re.findall(r"\| (MV\d) \|", DOC)) ^ set(mv.CHECK_CODES)))
_docsev = dict(re.findall(r"\| (MV\d) \| (ERROR|WARN) \|", DOC))
check("文档里的严重度与常量一致",
      _docsev == {c: mv.SEVERITY[c] for c in mv.CHECK_CODES}, str(_docsev))
check("文档引状态前提原话",
      "只有当轴状态处于 Standstill 和 Homed 时，触发 MC_MoveAbsolute 指令才会生效"
      in DOC)
check("文档引位置可正可负", "指定绝对坐标的目标位置（正值或负值）" in DOC)
check("文档引速度只写正值", "运动速度（正值）" in DOC)
check("文档引 Direction 四档",
      "移动方向（0-正向，1-负向，2-最短距离，3-当前方向）" in DOC)
check("文档引 Direction 生效范围",
      "该参数只有在轴类型为旋转模式时才会生效" in DOC)
check("文档引 BufferMode 两档", "0：打断模式，1：缓冲模式" in DOC)
check("文档引双方向同时 ON 原话",
      "如果 JogForward 和 JogBackward 均为ON" in DOC)
check("文档引 16#1080", "报错16#1080" in DOC)
check("文档引自动复位继续原话", "轴将自动复位故障并继续" in DOC)
check("文档引速度控制支持面",
      "仅 IRT 轴和虚轴支持速度控制模式" in DOC)
check("文档引 0x1038", "返回错误码 0x1038" in DOC)
check("文档引点动不能被缓冲",
      "MC_MoveJog指令无法由任何运动控制指令缓冲" in DOC)
check("文档引点动不能缓冲到别人",
      "无法缓冲到任何运动控制指令" in DOC)
check("文档引 Jerk 固件分界",
      "参数“Jerk”在固件版本V3.0.1及之前的版本中无效" in DOC)
check("文档引 Standstill 与 Homed 之外不生效",
      "`Disabled`、`Stopping`、`ErrorStop`" in DOC)
check("文档写清判定顺序",
      "MV0 → MV1 → MV7 → MV2 → MV3 → MV4 → MV5 → MV8 → MV6 → MV9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清按两者之一判", "按两者之一判" in DOC)
check("文档写清填不确定落盲区", "填「不确定」也落盲区" in DOC)
check("文档写清 MV6 两条分支", "两条分支" in DOC)
check("文档写清 MV9 是 WARN", "`MV9` 是 WARN 不是 ERROR" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档带两页编号",
      all(f"materialaggregation_{n}" in DOC for n in ("5641", "5639")))
check("文档指向相邻工具",
      all(x in DOC for x in ("motion_check.py",
                             "g2_restart_check.py", "g2_stop_check.py",
                             "g2_group_blend_check.py")))
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-move-cmd.md").read_bytes()
      .count(b"\r\n") > 200)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-move-cmd.md").read_bytes()
      .replace(b"\r\n", b"").count(b"\n") == 0)

# ---------------------------------------------------------------- 13. 只读
print("--- 13. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "g2_move_cmd_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("不读工程文件", ".smart" not in SRC)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(mv.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
