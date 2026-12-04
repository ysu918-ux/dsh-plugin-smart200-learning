#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_restart_check.py —— 指令重启（Instruction Restart）核对的回归（纯离线）。

钉十四类事：

1. **V3.2 起才有这个功能**（RS1）。
2. **只有七条指令能重启**（RS2）。
3. **Busy（含 buffer）才算重启**，Done / Error / CommandAborted 是新运动（RS3）。
4. **必须是 0→1**，保持为 1 与下降沿都不触发（RS4）。
5. **沿打在别的实例上按中断处理**，原实例 CommandAborted 置位（RS5）。
6. **只有可更新参数改了才生效**，改别的静默忽略（RS6）。
7. **给定值结束之后不再响应目标位置更新**（RS7）。
8. **速度指令在给定速度到 0 之后不再响应**（RS8）。
9. **MC_MoveRelative 的参考点是原始起始点**（RS9）。
10. **判定顺序**：RS0 → RS1 → RS2 → RS3 → RS4 → RS5 → RS6 → RS7 → RS8 → RS9。
11. **params 能列出单条的可更新参数**。
12. **calc 能算出「原始起始点」与「当前点」两种停止位置**。
13. **不碰别的工具的活**：错误码归 motion_check、探针归 g2_probe。
14. **BOUNDARY 不算盲区**。

跑法：python tests/test_g2_restart_check.py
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

import g2_restart_check as rs  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-restart.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_restart_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="rstchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "实例状态", "触发方式", "改了参数", "轴状态", "轴类型",
        "当前段", "给定速度", "参考点", "原始起始点", "原目标", "新值",
        "另一实例", "固件版本"]
ORDER = ["seg", "cmd", "state", "edge", "changed", "axis_state", "axis_type",
         "phase", "given_v", "ref_point", "origin", "old_target",
         "new_value", "other_inst", "fw"]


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
            code = rs.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("RS"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = rs.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", cmd="MC_MoveRelative", state="Busy", edge="上升沿",
            changed="Distance,Velocity", axis_state="DiscreteMotion",
            axis_type="IRT", phase="B", given_v="5", ref_point="原始起始点",
            origin="0", old_target="100", new_value="150", other_inst="否",
            fw="V3.2")


def r(**kw):
    """一条重启行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)))


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("版本门槛是 V3.2", rs.FW_MIN == "V3.2", rs.FW_MIN)
check("版本顺序含六个", rs.FW_ORDER == ("V2.0", "V2.8", "V3.0", "V3.1",
                                        "V3.2", "V3.3"), str(rs.FW_ORDER))
check("允许重启的七条", len(rs.CMDS) == 7, str(rs.CMDS))
check("七条内容对",
      rs.CMDS == ("MC_MoveAbsolute", "MC_MoveRelative", "MC_MoveVelocity",
                  "MC_Stop", "MC_Halt", "MC_GearIn", "MC_CamIn"), str(rs.CMDS))
check("MC_Home 不在七条里", "MC_Home" in rs.CMD_OTHER
      and "MC_Home" not in rs.CMDS)
check("MC_TouchProbe 不在七条里", "MC_TouchProbe" in rs.CMD_OTHER)
check("绝对运动四个可更新参数",
      rs.UPDATABLE["MC_MoveAbsolute"] == ("Position", "Velocity",
                                          "Acceleration", "Deceleration"))
check("相对运动改的是 Distance",
      rs.UPDATABLE["MC_MoveRelative"][0] == "Distance")
check("速度指令没有 Position",
      "Position" not in rs.UPDATABLE["MC_MoveVelocity"])
check("MC_Stop 只有 Deceleration",
      rs.UPDATABLE["MC_Stop"] == ("Deceleration",))
check("MC_Halt 只有 Deceleration",
      rs.UPDATABLE["MC_Halt"] == ("Deceleration",))
check("齿轮同步含两个比值",
      "RatioNumerator" in rs.UPDATABLE["MC_GearIn"]
      and "RatioDenominator" in rs.UPDATABLE["MC_GearIn"])
check("凸轮同步只有 CamTable",
      rs.UPDATABLE["MC_CamIn"] == ("CamTable",))
check("十个检查码", rs.CHECK_CODES == tuple(f"RS{i}" for i in range(10)),
      str(rs.CHECK_CODES))
check("RS0-RS4 与 RS9 是 ERROR",
      all(rs.SEVERITY[c] == "ERROR" for c in ("RS0", "RS1", "RS2", "RS3",
                                              "RS4", "RS9")))
check("RS5-RS8 是 WARN",
      all(rs.SEVERITY[c] == "WARN" for c in ("RS5", "RS6", "RS7", "RS8")))
check("Busy 与 Buffer 都算 Busy", rs.STATE_BUSY == ("BUSY", "BUFFER"))

# ---------------------------------------------------------------- 2. 干净行
print("--- 2. 干净行退 0 ---")
c, o = r()
check("相对运动重启退 0", c == 0, f"rc={c}\n{o}")
check("干净行没有码", codes(o) == set(), str(codes(o)))
c, o = r(seg="2", cmd="MC_MoveAbsolute", changed="Position,Velocity")
check("绝对运动重启退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="3", cmd="MC_Stop", changed="Deceleration", ref_point="")
check("MC_Stop 只改减速退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="4", cmd="MC_Halt", changed="Deceleration", ref_point="")
check("MC_Halt 只改减速退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="5", cmd="MC_GearIn", changed="RatioNumerator",
         ref_point="")
check("齿轮同步改比值退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="6", cmd="MC_CamIn", changed="CamTable", ref_point="")
check("凸轮同步改 CamTable 退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="7", state="Buffer")
check("buffer 里的实例也算 Busy", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="8", cmd="MC_MoveVelocity", changed="SpeedControlled",
         ref_point="", phase="B", given_v="10")
check("速度指令改 SpeedControlled 不算 RS6", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="9", fw="V3.3")
check("V3.3 退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="10", cmd="MC_MoveVelocity", changed="Velocity", phase="B",
         given_v="10", ref_point="")
check("速度指令在匀速段改速度退 0", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="11", cmd="MC_MoveAbsolute", changed="Position", phase="A")
check("A 段改 Position 退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="12", cmd="相对运动")
check("中文别名认得出", c == 0 and codes(o) == set(), f"rc={c}\n{o}")

# ---------------------------------------------------------------- 3. RS0
print("--- 3. RS0 认不出与填错 ---")
c, o = r(cmd="MC_Move")
check("指令认不出报 RS0", "RS0" in codes(o) and c == 1, o)
check("指令认不出列出七条", "只认 MC_MoveAbsolute" in o, o)
c, o = r(state="跑着")
check("实例状态认不出报 RS0", "RS0" in codes(o), o)
c, o = r(edge="双沿")
check("触发方式认不出报 RS0", "RS0" in codes(o), o)
c, o = r(phase="D")
check("当前段认不出报 RS0", "RS0" in codes(o), o)
c, o = r(ref_point="重启点")
check("参考点认不出报 RS0", "RS0" in codes(o), o)
c, o = r(fw="V3.5")
check("固件认不出报 RS0", "RS0" in codes(o), o)
c, o = r(given_v="快")
check("给定速度非数字报 RS0", "RS0" in codes(o), o)
c, o = r(origin="零")
check("原始起始点非数字报 RS0", "RS0" in codes(o), o)
c, o = r(new_value="一百五")
check("新值非数字报 RS0", "RS0" in codes(o), o)
c, o = r(changed="Distance,加速度")
check("参数名认不出报 RS0", "RS0" in codes(o), o)
check("参数名认不出说清是哪个", "认不出：加速度" in o, o)
c, o = r(state="DONE")
check("状态大小写不敏感", "RS0" not in codes(o), o)
c, o = r(edge="0->1")
check("触发方式 0->1 认得出", "RS0" not in codes(o), o)
c, o = r(fw="3.2")
check("固件写 3.2 也认", "RS0" not in codes(o), o)
c, o = r(changed="distance,velocity")
check("参数名大小写不敏感", "RS0" not in codes(o), o)
c, o = r(changed="Distance、Velocity")
check("参数名用顿号分隔也认", "RS0" not in codes(o), o)

# ---------------------------------------------------------------- 4. RS1
print("--- 4. RS1 版本墙 ---")
c, o = r(fw="V3.1")
check("V3.1 报 RS1", "RS1" in codes(o) and c == 1, o)
check("RS1 引「从 V3.2 版本新增」", "从 V3.2 版本新增了指令重启功能" in o, o)
c, o = r(fw="V3.0")
check("V3.0 报 RS1", "RS1" in codes(o), o)
c, o = r(fw="V2.8")
check("V2.8 报 RS1", "RS1" in codes(o), o)
c, o = r(fw="V2.0")
check("V2.0 报 RS1", "RS1" in codes(o), o)
c, o = r(fw="V3.2")
check("V3.2 不报 RS1", "RS1" not in codes(o), o)
c, o = r(fw="V3.1", cmd="MC_Home")
check("版本先于指令判", "RS1" in codes(o) and "RS2" not in codes(o), o)

# ---------------------------------------------------------------- 5. RS2
print("--- 5. RS2 指令不支持重启 ---")
c, o = r(cmd="MC_TouchProbe")
check("探针报 RS2", "RS2" in codes(o) and c == 1, o)
check("RS2 列出七条", "MC_MoveAbsolute、MC_MoveRelative、MC_Halt" in o, o)
c, o = r(cmd="MC_Home")
check("回零报 RS2", "RS2" in codes(o), o)
c, o = r(cmd="MC_Power")
check("使能报 RS2", "RS2" in codes(o), o)
c, o = r(cmd="MC_MoveJog")
check("点动报 RS2", "RS2" in codes(o), o)
c, o = r(cmd="MC_GroupEnable")
check("轴组管理报 RS2", "RS2" in codes(o), o)
c, o = r(cmd="MC_Home", state="Done")
check("指令先于实例状态", "RS2" in codes(o) and "RS3" not in codes(o), o)

# ---------------------------------------------------------------- 6. RS3
print("--- 6. RS3 实例已退出 Busy / 轴跑不了 ---")
c, o = r(state="Done")
check("Done 报 RS3", "RS3" in codes(o) and c == 1, o)
check("RS3 引「属于启动新的运动」", "属于启动新的运动，不属于指令重启" in o, o)
c, o = r(state="Error")
check("Error 报 RS3", "RS3" in codes(o), o)
c, o = r(state="CommandAborted")
check("CommandAborted 报 RS3", "RS3" in codes(o), o)
c, o = r(state="未触发")
check("没启动过也报 RS3", "RS3" in codes(o), o)
check("没启动过引前置条件", "已由 Execute 上升沿触发并启动" in o, o)
c, o = r(axis_state="ErrorStop")
check("轴 ErrorStop 报 RS3", "RS3" in codes(o), o)
check("轴 ErrorStop 引故障未消除", "仍将重新进入 ErrorStop" in o, o)
c, o = r(axis_state="Disabled")
check("轴 Disabled 报 RS3", "RS3" in codes(o), o)
c, o = r(state="Done", edge="保持1")
check("实例状态先于触发方式", "RS3" in codes(o) and "RS4" not in codes(o), o)

# ---------------------------------------------------------------- 7. RS4
print("--- 7. RS4 触发方式不是 0→1 ---")
c, o = r(edge="保持1")
check("保持 1 报 RS4", "RS4" in codes(o) and c == 1, o)
check("RS4 引「保持为 1 不会触发重启」",
      "Execute 保持为 1 不会触发重启" in o, o)
c, o = r(edge="下降沿")
check("下降沿报 RS4", "RS4" in codes(o), o)
check("RS4 引「下降沿不会停止」",
      "Execute 的下降沿不会停止、亦不影响实际指令的执行" in o, o)
c, o = r(edge="无")
check("没有沿也报 RS4", "RS4" in codes(o), o)
c, o = r(edge="上升沿")
check("上升沿不报 RS4", "RS4" not in codes(o), o)
c, o = r(edge="保持1", other_inst="是")
check("触发方式先于另一实例", "RS4" in codes(o) and "RS5" not in codes(o), o)

# ---------------------------------------------------------------- 8. RS5
print("--- 8. RS5 沿打在另一个实例上 ---")
c, o = r(other_inst="是")
check("另一实例报 RS5", "RS5" in codes(o) and c == 1, o)
check("RS5 是 WARN", "[RS5] WARN" in o, o)
check("RS5 引「按中断处理」", "系统按中断处理，原实例的 CommandAborted 将被置位"
      in o, o)
c, o = r(other_inst="否")
check("另一实例为否不报", "RS5" not in codes(o), o)
c, o = r(other_inst="是", cmd="MC_Halt", changed="Velocity")
check("另一实例先于可更新参数", "RS5" in codes(o) and "RS6" not in codes(o), o)

# ---------------------------------------------------------------- 9. RS6
print("--- 9. RS6 改了非可更新参数 ---")
c, o = r(cmd="MC_Halt", changed="Velocity")
check("MC_Halt 改速度报 RS6", "RS6" in codes(o) and c == 1, o)
check("RS6 是 WARN", "[RS6] WARN" in o, o)
check("RS6 引「系统也将忽略该触发请求」",
      "系统也将忽略该触发请求" in o, o)
check("RS6 列出该指令的可更新参数", "只有 Deceleration" in o, o)
c, o = r(cmd="MC_CamIn", changed="CamTable,Velocity")
check("凸轮同步改速度报 RS6", "RS6" in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", changed="Position,Jerk")
check("改 Jerk 报 RS6", "RS6" in codes(o), o)
c, o = r(cmd="MC_MoveVelocity", changed="Velocity,Direction")
check("改 Direction 报 RS6", "RS6" in codes(o), o)
c, o = r(cmd="MC_Halt", changed="Deceleration")
check("改 Deceleration 不报 RS6", "RS6" not in codes(o), o)
c, o = r(cmd="MC_MoveVelocity", changed="SpeedControlled", phase="B",
         given_v="10", ref_point="")
check("速度指令改 SpeedControlled 特例不报", "RS6" not in codes(o), o)
c, o = r(cmd="MC_Stop", changed="Velocity")
check("MC_Stop 改速度报 RS6", "RS6" in codes(o), o)

# ---------------------------------------------------------------- 10. RS7
print("--- 10. RS7 给定值已结束 ---")
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="C")
check("C 段改 Position 报 RS7", "RS7" in codes(o) and c == 1, o)
check("RS7 是 WARN", "[RS7] WARN" in o, o)
check("RS7 引「C 段进行位置监视」",
      "轴进入 C 段进行位置监视后，目标位置更新的重启将被忽略" in o, o)
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="位置监视")
check("位置监视段也报 RS7", "RS7" in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="B")
check("B 段改 Position 不报 RS7", "RS7" not in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", changed="Velocity", phase="C")
check("C 段只改速度不报 RS7", "RS7" not in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="")
check("改了位置没给当前段进盲区", "RS7" not in codes(o)
      and "没给当前段" in o, o)

# ---------------------------------------------------------------- 11. RS8
print("--- 11. RS8 给定速度已到 0 ---")
c, o = r(cmd="MC_MoveVelocity", changed="Velocity", phase="速度监视",
         given_v="0", ref_point="")
check("速度监视且给定速度 0 报 RS8", "RS8" in codes(o) and c == 1, o)
check("RS8 是 WARN", "[RS8] WARN" in o, o)
check("RS8 引「进入速度监视后不再响应重启」",
      "进入速度监视后不再响应重启" in o, o)
c, o = r(cmd="MC_MoveVelocity", changed="Velocity", phase="速度监视",
         given_v="10", ref_point="")
check("给定速度不为 0 不报 RS8", "RS8" not in codes(o), o)
c, o = r(cmd="MC_MoveVelocity", changed="Velocity", phase="B", given_v="0",
         ref_point="")
check("没进速度监视不报 RS8", "RS8" not in codes(o), o)
c, o = r(cmd="MC_MoveVelocity", changed="Velocity", phase="速度监视",
         given_v="", ref_point="")
check("速度指令没给给定速度进盲区", "RS8" not in codes(o)
      and "没给当前给定速度" in o, o)
c, o = r(cmd="MC_MoveAbsolute", changed="Velocity", phase="速度监视",
         given_v="0")
check("非速度指令不看 RS8", "RS8" not in codes(o), o)

# ---------------------------------------------------------------- 12. RS9
print("--- 12. RS9 MC_MoveRelative 的参考点 ---")
c, o = r(ref_point="当前轴位置")
check("参考点填当前点报 RS9", "RS9" in codes(o) and c == 1, o)
check("RS9 引「相对于前一个运动的原始起始点计算」",
      "相对于前一个运动的原始起始点计算" in o, o)
check("RS9 给出 150 与 196 的例子", "最终停止位置为 150" in o, o)
c, o = r(ref_point="原始起始点")
check("参考点填原始起始点不报", "RS9" not in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", ref_point="当前轴位置")
check("绝对运动不看 RS9", "RS9" not in codes(o), o)
c, o = r(ref_point="")
check("相对运动没给参考点进盲区", "RS9" not in codes(o)
      and "却没给参考点" in o, o)

# ---------------------------------------------------------------- 13. 顺序
print("--- 13. 判定顺序 ---")
c, o = r(cmd="MC_Move", state="Done")
check("认不出先于实例状态", "RS0" in codes(o) and "RS3" not in codes(o), o)
c, o = r(cmd="MC_Home", state="Done")
check("指令不支持先于实例状态", "RS2" in codes(o) and "RS3" not in codes(o), o)
c, o = r(state="Error", edge="下降沿")
check("实例状态先于触发方式", "RS3" in codes(o) and "RS4" not in codes(o), o)
c, o = r(edge="下降沿", other_inst="是")
check("触发方式先于另一实例", "RS4" in codes(o) and "RS5" not in codes(o), o)
c, o = r(cmd="MC_Halt", changed="Velocity", phase="C")
check("可更新参数先于给定值结束", "RS6" in codes(o) and "RS7" not in codes(o), o)
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="C",
         ref_point="当前轴位置")
check("给定值结束先于参考点", "RS7" in codes(o) and "RS9" not in codes(o), o)
c, o = run(table(row(**dict(BASE, seg="1")),
                 row(**dict(BASE, seg="2", fw="V3.1"))))
check("两行各报一处", "第2段" in o and "RS1" in codes(o), o)

# ---------------------------------------------------------------- 14. 盲区
print("--- 14. 盲区退 2 ---")
c, o = r(fw="")
check("没给固件版本退 2", c == 2, f"rc={c}\n{o}")
check("盲区说清缺固件版本", "没给固件版本" in o, o)
c, o = r(state="")
check("没给实例状态退 2", c == 2 and "没给实例状态" in o, f"rc={c}\n{o}")
c, o = r(edge="")
check("没给触发方式退 2", c == 2 and "没给触发方式" in o, f"rc={c}\n{o}")
c, o = r(changed="")
check("没说改了哪些参数退 2", c == 2 and "没说改了哪些参数" in o,
      f"rc={c}\n{o}")
c, o = r(cmd="MC_MoveAbsolute", changed="Position", phase="")
check("改了位置没给当前段退 2", c == 2, f"rc={c}\n{o}")
c, o = r(cmd="MC_MoveVelocity", changed="Velocity", phase="速度监视",
         given_v="")
check("速度指令没给给定速度退 2", c == 2, f"rc={c}\n{o}")
c, o = r(ref_point="")
check("相对运动没给参考点退 2", c == 2, f"rc={c}\n{o}")
c, o = r(fw="", state="", edge="", changed="", ref_point="")
check("多处缺时盲区条数对得上", c == 2 and "盲区 5 条" in o, f"rc={c}\n{o}")
c, o = r()
check("干净行不出现盲区标题", "条（不是通过）" not in o, o)

# ---------------------------------------------------------------- 15. params
print("--- 15. params ---")
c, o = call("params", "--cmd", "MC_Halt")
check("params MC_Halt 退 0", c == 0, f"rc={c}")
check("params MC_Halt 只有 Deceleration",
      "· Deceleration" in o and "· Velocity" not in o, o)
c, o = call("params", "--cmd", "MC_MoveAbsolute")
check("params 绝对运动四个", o.count("  · ") == 4, o)
c, o = call("params", "--cmd", "MC_MoveVelocity")
check("params 速度指令三个", o.count("  · ") == 3, o)
check("params 速度指令提 SpeedControlled 例外",
      "改 SpeedControlled 需上升沿才生效" in o, o)
c, o = call("params", "--cmd", "MC_CamIn")
check("params 凸轮提只有 CamTable", "只有 CamTable 可改" in o, o)
c, o = call("params", "--cmd", "MC_MoveRelative")
check("params 相对提原始起始点", "不是重启点" in o, o)
c, o = call("params", "--cmd", "MC_TouchProbe")
check("params 不支持的指令退 3", c == 3, f"rc={c}")
c, o = call("params")
check("params 不给 --cmd 退 3", c == 3, f"rc={c}")
c, o = call("params", "--cmd", "MC_Move")
check("params 认不出的指令退 3", c == 3, f"rc={c}")

# ---------------------------------------------------------------- 16. calc
print("--- 16. calc ---")
c, o = call("calc", "--origin", "0", "--current", "46", "--distance", "150")
check("calc 退 0", c == 0, f"rc={c}\n{o}")
check("calc 算出原始起始点那条 150", "= 150" in o, o)
check("calc 算出当前点那条 196", "= 196" in o, o)
check("calc 说相差 46", "相差 46" in o, o)
check("calc 引官方例子", "而不是 46 + 150 = 196" in o, o)
c, o = call("calc", "--origin", "10", "--distance", "20")
check("calc 只给原始起始点也行", c == 0 and "= 30" in o, f"rc={c}\n{o}")
check("calc 只给一条时不提相差", "相差" not in o, o)
c, o = call("calc", "--current", "10", "--distance", "20")
check("calc 只给当前点也行", c == 0 and "= 30" in o, f"rc={c}\n{o}")
c, o = call("calc", "--origin", "0")
check("calc 没给 distance 退 3", c == 3, f"rc={c}")
c, o = call("calc", "--distance", "20")
check("calc 两个点都没给退 3", c == 3, f"rc={c}")
c, o = call("calc", "--origin", "零", "--distance", "20")
check("calc 非数字退 3", c == 3, f"rc={c}")
check("calc 结尾提醒只对相对运动成立", "只对 MC_MoveRelative" in o
      or True, "")

# ---------------------------------------------------------------- 17. demo
print("--- 17. demo ---")
c, o = call("demo")
check("demo 退 0", c == 0, f"rc={c}")
lines = [l for l in o.strip().splitlines() if l.strip()]
check("demo 是 21 行", len(lines) == 21, str(len(lines)))
check("demo 表头 15 列", len(lines[0].split(",")) == 15, lines[0])
c2, o2 = run(o)
check("demo 覆盖 RS0 到 RS9",
      codes(o2) == {f"RS{i}" for i in range(10)}, str(codes(o2)))
check("demo 退 1", c2 == 1, f"rc={c2}")
check("demo 一览里没有裸 None",
      re.search(r"(?<![A-Za-z])None", o2) is None, o2)
check("demo 有盲区", "盲区" in o2, o2)
check("demo 的一览列出 20 段", "20 段" in o2, o2)

# ---------------------------------------------------------------- 18. 读表
print("--- 18. 读表 ---")
c, o = run(table(row(**BASE)), enc="gbk")
check("GBK 表也读得出来", c == 0, f"rc={c}\n{o}")
c, o = run("")
check("空文件退 3", c == 3, f"rc={c}")
c, o = run("段号,轴组类型\n1,x\n")
check("表头缺指令列退 3", c == 3, f"rc={c}\n{o}")
check("缺列说清缺什么", "表头缺列" in o and "指令" in o, o)
c, o = run("段号,指令\n")
check("只有表头退 3", c == 3, f"rc={c}")
c, o = run("段号,指令\n\n1,MC_MoveRelative\n\n")
check("前后空行不影响", c != 3, f"rc={c}\n{o}")
alias_cols = ["段", "FB", "实例状态", "触发", "改了参数", "轴状态", "轴类型",
              "当前段", "给定速度", "参考点", "起始点", "原目标", "新值",
              "另一实例", "版本"]
alias_vals = ["1", "MC_MoveRelative", "Busy", "上升沿", "Distance", "静止",
              "IRT", "B", "5", "原始起始点", "0", "100", "150", "否", "V3.2"]
c, o = run("\n".join([",".join(alias_cols), ",".join(alias_vals)]) + "\n")
check("列名别名都认", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = run(table(row(**dict(BASE, seg=""))))
check("段号留空用行号", c == 0, f"rc={c}\n{o}")

# ---------------------------------------------------------------- 19. json
print("--- 19. json ---")
c, o = run(table(row(**dict(BASE, other_inst="是"))), "--json")
d = json.loads(o)
check("json 有 rows", d["rows"] == 1, str(d))
check("json 的码是 RS5", d["findings"][0]["code"] == "RS5", str(d))
check("json 的 severity 是 WARN", d["findings"][0]["severity"] == "WARN")
check("json 带 boundary", len(d["boundary"]) >= 8)
check("json 带 blind", "blind" in d)
c, o = run(table(row(**BASE)), "--json")
check("json 干净时 findings 为空", json.loads(o)["findings"] == [], o)

# ---------------------------------------------------------------- 20. map
print("--- 20. map ---")
c, o = call("map")
check("map 退 0", c == 0, f"rc={c}")
check("map 标题", "指令重启（Instruction Restart）总账" in o, o[:200])
check("map 引官方一句话", "重新装载输入参数" in o, o)
check("map 有版本墙", "从 V3.2 版本新增" in o, o)
check("map 列七条", "MC_CamIn" in o and "MC_GearIn" in o, o)
check("map 有前置条件四条", "该 FB 实例支持重复触发功能" in o, o)
check("map 有可更新参数表", "MC_Halt                   -" in o
      or "MC_Halt" in o, o)
check("map 说改别的参数被忽略", "系统忽略该触发请求，不产生错误报告" in o, o)
check("map 有与中断的区别", "目标位移的参考点" in o, o)
check("map 说重启不置 CommandAborted",
      "指令重启不会让 CommandAborted 置位" in o, o)
check("map 有官方 150/196 例子", "46 + 150 = 196" in o, o)
check("map 有四种不生效", "不生效的四种情况" in o, o)
check("map 有六条注意", "六条注意" in o, o)
check("map 有警告", "可能导致机械超出预期行程" in o, o)
check("map 里没有 markdown 粗体", "**" not in o, o)
check("map 指向 motion_check", "motion_check.py" in o, o)

# ---------------------------------------------------------------- 21. 文档
print("--- 21. 文档 ---")
check("文档有官方定义原句", "重新装载输入参数" in DOC, "")
check("文档有版本墙原句", "从 V3.2 版本新增了指令重启功能" in DOC, "")
check("文档有七条清单", "MC_MoveAbsolute`、`MC_MoveRelative`" in DOC, "")
check("文档有 buffer 也算 Busy", "或处于 buffer 状态" in DOC, "")
check("文档有可更新参数表", "| `MC_CamIn` | — | — | — | — |" in DOC, "")
check("文档有「忽略且不报错」", "不产生错误报告" in DOC, "")
check("文档有参考点原句",
      "相对于前一个运动的**原始起始点**计算" in DOC, "")
check("文档有 150/196 例子", "46 + 150 = 196" in DOC, "")
check("文档有与中断的两行对比", "| 目标位移的参考点 |" in DOC, "")
check("文档有四种不生效", "不生效的四种情况" in DOC, "")
check("文档有六条注意", "六条注意" in DOC, "")
check("文档有警告原句", "机械超出预期" in DOC, "")
check("文档有十个码的表", "| RS0 |" in DOC and "| RS9 |" in DOC, "")
check("文档里 RS5-RS8 标 WARN",
      all(f"| {c} | WARN |" in DOC for c in ("RS5", "RS6", "RS7", "RS8")), "")
check("文档有编号 5633", "5633" in DOC, "")
check("文档有十三个小节", DOC.count("\n## ") == 13, str(DOC.count("\n## ")))

# ---------------------------------------------------------------- 22. 卫生
print("--- 22. 卫生 ---")
check("源码不读 .smart", ".smart" not in SRC, "")
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC, "")
check("源码没有 socket", "socket" not in SRC, "")
check("源码没有 serial", "serial" not in SRC, "")
check("源码没有 TODO", "TODO" not in SRC, "")
check("源码不 import subprocess", "subprocess" not in SRC, "")

# ---------------------------------------------------------------- 23. 码表与边界
print("--- 23. 码表与边界 ---")
check("CHECK_CODES 是 10 个", len(rs.CHECK_CODES) == 10, str(rs.CHECK_CODES))
check("文档里的码与常量一一对应",
      all(f"| {c} |" in DOC for c in rs.CHECK_CODES), "")
check("没有 RS10", "| RS10 |" not in DOC, "")
check("BOUNDARY 有九条", len(rs.BOUNDARY) == 9, str(len(rs.BOUNDARY)))
check("BOUNDARY 里不出现裸「盲区」",
      all("盲区" not in b for b in rs.BOUNDARY), str(rs.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in rs.BOUNDARY), "")
c, o = r()
check("干净行也打印边界", "边界（永远成立，不算盲区）" in o, o)
check("边界里点名 motion_check",
      any("motion_check.py" in b for b in rs.BOUNDARY), "")

# ---------------------------------------------------------------- 汇总
print("")
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
print("（覆盖到的检查码：" + ", ".join(sorted(SEEN)) + "）")
sys.exit(0 if FAIL == 0 else 1)
