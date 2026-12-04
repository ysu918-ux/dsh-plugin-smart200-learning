#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_probe_check.py —— 探针（TouchProbe）建立条件核对的回归（纯离线）。

钉十四类事：

1. **探针装在哪一侧由轴类型决定**：IRT 驱动器模式、PTO 与编码器控制器模式。
2. **IRT 轴上不能在 PLC 侧分配探针输入点**（PR1）。
3. **控制器模式必须给输入点，且只在 I0.0~I1.7 里**（PR1 / PR6）。
4. **V3.2 起三个轴状态不能触发、Homed 未置位不能触发；V3.1 不判**（PR2）。
5. **同轴同 ProbeID 的第二条静默退出**（PR3）。
6. **AbortTrigger 要有对象**（PR4），**IRT 上是整轴生效**（PR5）。
7. **探针输入点不得与 HSC/INT/Limit/STP/RPS/ZP/其它探针冲突**（PR6）。
8. **模态轴的窗口只在 WindowOnly=TRUE 时受 0~模长 约束**（PR7）。
9. **两条指令同一扫描使能时结果取决于顺序**（PR8）。
10. **填了等于没填的两种**：窗口不开却给了位置、线性轴 First 大于 Last（PR9）。
11. **判定顺序**：PR0 → PR1 → PR2 → PR3 → PR4 → PR5 → PR6 → PR7 → PR8 → PR9。
12. **calc 的窗口长度按模长求模**，跨零点要能认出来。
13. **不碰别的工具的活**：点表总账归 io_conflict_check、轴功能矩阵归 combo。
14. **--fw 默认 V3.2**，V3.3 按 V3.2 判。

跑法：python tests/test_g2_probe_check.py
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

import g2_probe_check as pr  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-probe.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_probe_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="probechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "轴类型", "ProbeID", "触发沿", "窗口开关",
        "起始位置", "结束位置", "模长", "轴状态", "已回零",
        "驱动器探针", "探针输入点", "输入点占用", "同轴同ID另一条",
        "轴上有探针在跑", "同扫描另一条"]
ORDER = ["seg", "cmd", "axis", "probe_id", "edge", "window_only", "first",
         "last", "modulo", "state", "homed", "drv_probe", "input",
         "occupied", "dup", "running", "same_scan"]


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
            code = pr.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("PR"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = pr.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


TP = dict(seg="1", cmd="MC_TouchProbe", axis="IRT", probe_id="0", edge="0",
          window_only="是", first="0", last="360", modulo="",
          state="Standby", homed="是", drv_probe="已组态", input="",
          occupied="", dup="否", running="", same_scan="否")
AB = dict(seg="1", cmd="MC_AbortTrigger", axis="IRT", probe_id="0", edge="",
          window_only="", first="", last="", modulo="", state="Standby",
          homed="是", drv_probe="已组态", input="", occupied="", dup="",
          running="1", same_scan="否")


def c(**kw):
    """一条 TouchProbe 行。"""
    m = dict(TP)
    m.update(kw)
    return run(table(row(**m)))


def a(**kw):
    """一条 AbortTrigger 行。"""
    m = dict(AB)
    m.update(kw)
    return run(table(row(**m)))


def cw(fw: str, **kw):
    """一条 TouchProbe 行，指定固件。"""
    m = dict(TP)
    m.update(kw)
    return run(table(row(**m)), "--fw", fw)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("两条指令", pr.CMDS == ("MC_TouchProbe", "MC_AbortTrigger"), str(pr.CMDS))
check("IRT 是驱动器模式", pr.MODE_FOR["IRT"] == "驱动器模式",
      pr.MODE_FOR["IRT"])
check("PTO 是控制器模式", pr.MODE_FOR["PTO"] == "控制器模式",
      pr.MODE_FOR["PTO"])
check("编码器是控制器模式", pr.MODE_FOR["编码器"] == "控制器模式",
      pr.MODE_FOR["编码器"])
check("输入点范围 I0.0~I1.7",
      (pr.INPUT_LOW, pr.INPUT_HIGH) == ((0, 0), (1, 7)),
      f"{pr.INPUT_LOW} {pr.INPUT_HIGH}")
check("触发沿 0 上升 1 下降",
      (pr.EDGE_RISE, pr.EDGE_FALL) == (0, 1), "0/1")
check("三个轴状态不能触发",
      set(pr.STATE_BLOCKED) == {"DISABLED", "HOMING", "ERRORSTOP"},
      str(pr.STATE_BLOCKED))
check("七类占用", len(pr.OCCUPY) == 7, str(pr.OCCUPY))
check("占用里有 HSC 与 ZP", "HSC" in pr.OCCUPY and "ZP" in pr.OCCUPY)
check("十二个错误码", len(pr.ERR) == 12, str(len(pr.ERR)))
check("0x000E 是探针 0", pr.ERR["E_PROBE0"] == "0x000E", pr.ERR["E_PROBE0"])
check("0x000F 是探针 1", pr.ERR["E_PROBE1"] == "0x000F", pr.ERR["E_PROBE1"])
check("0x2C00 是忙时再调", pr.ERR["E_BUSY"] == "0x2C00", pr.ERR["E_BUSY"])
check("0x2C01 是没有对象", pr.ERR["E_NOOBJ"] == "0x2C01", pr.ERR["E_NOOBJ"])
check("0x2C02 是回零中", pr.ERR["E_HOMING"] == "0x2C02", pr.ERR["E_HOMING"])
check("0x2C04 是驱动器不支持", pr.ERR["E_DRV"] == "0x2C04", pr.ERR["E_DRV"])
check("十个检查码", len(pr.CHECK_CODES) == 10, str(pr.CHECK_CODES))

# ---------------------------------------------------------------- 2. 干净行
print("--- 2. 干净行退 0 ---")
code, out = c()
check("干净 IRT TouchProbe 退 0", code == 0, out[:300])
code, out = c(axis="PTO", input="I0.5", drv_probe="")
check("干净 PTO TouchProbe 退 0", code == 0, out[:300])
code, out = c(axis="编码器", input="I1.7", drv_probe="")
check("干净编码器 TouchProbe 退 0", code == 0, out[:300])
code, out = a()
check("干净 IRT AbortTrigger 退 0", code == 0, out[:300])
code, out = a(axis="PTO", input="I0.5", drv_probe="")
check("干净 PTO AbortTrigger 退 0", code == 0, out[:300])
code, out = c(window_only="否", first="", last="")
check("不开窗口也不给位置退 0", code == 0, out[:300])
code, out = c(modulo="360", first="0", last="360")
check("模态轴窗口取到模长退 0", code == 0, out[:300])
check("干净表不出现「不是通过」", "（不是通过）" not in out, out[:300])

# ---------------------------------------------------------------- 3. PR0
print("--- 3. PR0 认不出与填错 ---")
code, out = c(cmd="MC_Probe")
check("指令认不出报 PR0", "PR0" in codes(out), out[:200])
check("PR0 说只认两条指令", "只认 MC_TouchProbe" in out, out[:240])
code, out = c(axis="伺服")
check("轴类型认不出报 PR0", "PR0" in codes(out), out[:200])
check("PR0 说只认三种轴", "只认 IRT / PTO / 编码器" in out, out[:240])
code, out = c(probe_id="2")
check("ProbeID 填 2 报 PR0", "PR0" in codes(out), out[:200])
check("ProbeID 引 0x1020", "0x1020" in out, out[:240])
code, out = c(edge="2")
check("触发沿填 2 报 PR0", "PR0" in codes(out), out[:200])
check("触发沿引 0x1023", "0x1023" in out, out[:240])
code, out = c(first="abc")
check("起始位置非数字报 PR0", "PR0" in codes(out), out[:200])
code, out = c(modulo="很长")
check("模长非数字报 PR0", "PR0" in codes(out), out[:200])
code, out = c(state="乱写")
check("轴状态认不出报 PR0", "PR0" in codes(out), out[:200])
code, out = c(input="I0.9", axis="PTO", drv_probe="")
check("输入点格式错报 PR0", "PR0" in codes(out), out[:200])
code, out = a(window_only="是")
check("Abort 填窗口报 PR0", "PR0" in codes(out), out[:240])
check("PR0 说 WindowOnly 是 TouchProbe 的引脚",
      "WindowOnly 是 MC_TouchProbe 的引脚" in out, out[:300])
code, out = a(first="10", last="20")
check("Abort 填窗口位置报 PR0", "PR0" in codes(out), out[:240])
check("PR0 说 AbortTrigger 不看窗口", "AbortTrigger 不看窗口" in out,
      out[:300])
code, out = c(cmd="", seg="2")
check("指令留空报 PR0", "PR0" in codes(out), out[:200])
code, out = c(cmd="探针")
check("指令写「探针」也认成 TouchProbe", "PR0" not in codes(out), out[:240])
code, out = c(cmd="位置锁存")
check("指令写「位置锁存」也认", "PR0" not in codes(out), out[:240])
code, out = a(cmd="中止探针")
check("指令写「中止探针」也认成 Abort", "PR0" not in codes(out), out[:240])
code, out = c(probe_id="probe1")
check("ProbeID 写 probe1 也认", "PR0" not in codes(out), out[:240])
code, out = c(edge="下降沿")
check("触发沿写「下降沿」也认", "PR0" not in codes(out), out[:240])

# ---------------------------------------------------------------- 4. PR1
print("--- 4. PR1 探针装在哪一侧 ---")
code, out = c(input="I0.2")
check("IRT 填探针输入点报 PR1", "PR1" in codes(out), out[:240])
check("PR1 引「不能在轴组态里分配探针输入点」",
      "不能在轴组态里分配探针输入点" in out, out[:300])
check("PR1 说 IRT 是驱动器模式", "驱动器模式" in out, out[:300])
code, out = c(drv_probe="未组态")
check("IRT 驱动器探针没组态报 PR1", "PR1" in codes(out), out[:240])
check("PR1 引 0x2C04", "0x2C04" in out, out[:300])
code, out = c(axis="PTO", input="", drv_probe="")
check("PTO 没填输入点报 PR1", "PR1" in codes(out), out[:240])
check("PR1 说 PTO 是控制器模式", "控制器模式" in out, out[:300])
check("PR1 引 I0.0~I1.7", "I0.0~I1.7" in out, out[:300])
code, out = c(axis="编码器", input="", drv_probe="")
check("编码器没填输入点报 PR1", "PR1" in codes(out), out[:240])
code, out = c(axis="PTO", input="I0.0", drv_probe="")
check("PTO 填了 I0.0 不报 PR1", "PR1" not in codes(out), out[:240])
code, out = c()
check("IRT 没填输入点不报 PR1", "PR1" not in codes(out), out[:240])
code, out = a(drv_probe="未组态")
check("Abort 也看驱动器探针组没组态", "PR1" in codes(out), out[:240])

# ---------------------------------------------------------------- 5. PR2
print("--- 5. PR2 前置条件与版本 ---")
code, out = c(state="Disabled")
check("Disabled 报 PR2", "PR2" in codes(out), out[:240])
check("PR2 引「轴状态机为 Disabled」", "轴状态机为 Disabled" in out,
      out[:320])
code, out = c(state="ErrorStop")
check("ErrorStop 报 PR2", "PR2" in codes(out), out[:240])
code, out = c(state="Homing")
check("Homing 报 PR2", "PR2" in codes(out), out[:240])
check("Homing 引 0x2C02", "0x2C02" in out, out[:300])
code, out = c(homed="否")
check("未回零报 PR2", "PR2" in codes(out), out[:240])
check("PR2 引 Homed 未置位", "Homed）未置位" in out or "Homed" in out,
      out[:320])
code, out = c(state="DiscreteMotion")
check("离散运动中不报 PR2", "PR2" not in codes(out), out[:240])
code, out = cw("V3.1", state="Disabled")
check("V3.1 下 Disabled 不报 PR2", "PR2" not in codes(out), out[:300])
code, out = cw("V3.1", homed="否")
check("V3.1 下未回零不报 PR2", "PR2" not in codes(out), out[:300])
code, out = cw("3.1", state="Disabled")
check("--fw 认 3.1 这种写法", "PR2" not in codes(out), out[:300])
code, out = cw("V3.3", state="Disabled")
check("V3.3 按 V3.2 判", "PR2" in codes(out), out[:300])
code, out = cw("V9.9", state="Disabled")
check("固件认不出退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 6. PR3
print("--- 6. PR3 同轴同 ProbeID ---")
code, out = c(dup="是")
check("同轴同 ID 另一条在跑报 PR3", "PR3" in codes(out), out[:300])
check("PR3 引「后一个命令报错退出」", "后一个命令报错退出" in out, out[:400])
check("PR3 说前一条不受影响", "前一个命令执行不受影响" in out, out[:400])
code, out = c(dup="否")
check("没有另一条不报 PR3", "PR3" not in codes(out), out[:240])
code, out = a(dup="是")
check("Abort 行不判 PR3", "PR3" not in codes(out), out[:240])

# ---------------------------------------------------------------- 7. PR4/PR5
print("--- 7. PR4 没有对象 / PR5 整轴连坐 ---")
code, out = a(running="0")
check("轴上没探针报 PR4", "PR4" in codes(out), out[:300])
check("PR4 引 0x2C01", "0x2C01" in out, out[:300])
code, out = a(running="1")
check("轴上一条探针不报 PR4", "PR4" not in codes(out), out[:240])
code, out = a(running="2")
check("IRT 上两条探针报 PR5", "PR5" in codes(out), out[:300])
check("PR5 引「所有 TouchProbe 实例生效」",
      "针对指定轴上的所有 TouchProbe 实例生效" in out, out[:400])
check("PR5 是 WARN", "WARN" in out, out[:400])
code, out = a(running="3")
check("IRT 上三条也报 PR5", "PR5" in codes(out), out[:300])
code, out = a(axis="PTO", input="I0.5", drv_probe="", running="2")
check("PTO 上两条探针不报 PR5", "PR5" not in codes(out), out[:300])
check("map 里说 PTO 才「仅中断指定 probeID」",
      "仅中断指定轴上具有特定 probeID" in pr._map_text())
code, out = a(running="是")
check("「是」当 1 条算，不报 PR4", "PR4" not in codes(out), out[:240])
code, out = a(running="否")
check("「否」当 0 条算，报 PR4", "PR4" in codes(out), out[:240])

# ---------------------------------------------------------------- 8. PR6
print("--- 8. PR6 输入点越界与占用 ---")
code, out = c(axis="PTO", input="I2.0", drv_probe="")
check("I2.0 越界报 PR6", "PR6" in codes(out), out[:300])
check("PR6 引 I0.0~I1.7", "I0.0~I1.7" in out, out[:320])
check("PR6 引 0x000E", "0x000E" in out, out[:320])
code, out = c(axis="PTO", input="I2.0", drv_probe="", probe_id="1")
check("probe1 越界引 0x000F", "0x000F" in out, out[:320])
code, out = c(axis="PTO", input="I0.0", drv_probe="")
check("I0.0 是边界，不报 PR6", "PR6" not in codes(out), out[:240])
code, out = c(axis="PTO", input="I1.7", drv_probe="")
check("I1.7 是边界，不报 PR6", "PR6" not in codes(out), out[:240])
code, out = c(axis="PTO", input="I0.5", occupied="HSC6", drv_probe="")
check("被 HSC6 占用报 PR6", "PR6" in codes(out), out[:300])
check("PR6 引「不得与 HSC」", "不得与 HSC" in out, out[:360])
code, out = c(axis="PTO", input="I0.5", occupied="INT0", drv_probe="")
check("被 INT 占用报 PR6", "PR6" in codes(out), out[:300])
code, out = c(axis="PTO", input="I0.5", occupied="另一探针", drv_probe="")
check("被另一探针占用报 PR6", "PR6" in codes(out), out[:300])
code, out = c(axis="PTO", input="I0.5", occupied="", drv_probe="")
check("没填占用不报 PR6", "PR6" not in codes(out), out[:240])

# ---------------------------------------------------------------- 9. PR7
print("--- 9. PR7 模态轴窗口 ---")
code, out = c(modulo="360", first="400", last="20")
check("模态轴 400 报 PR7", "PR7" in codes(out), out[:320])
check("PR7 引 0x1025", "0x1025" in out, out[:340])
check("PR7 说模态轴", "模态轴" in out, out[:340])
code, out = c(modulo="360", first="0", last="360")
check("模态轴 0~360 不报 PR7", "PR7" not in codes(out), out[:240])
code, out = c(modulo="360", first="350", last="10")
check("模态轴跨零点不报 PR7", "PR7" not in codes(out), out[:240])
code, out = c(modulo="360", first="-10", last="20")
check("模态轴负起点报 PR7", "PR7" in codes(out), out[:300])
code, out = c(first="400", last="20")
check("线性轴 400 不报 PR7", "PR7" not in codes(out), out[:300])
code, out = c(modulo="360", window_only="否", first="", last="")
check("模态轴不开窗口不判 PR7", "PR7" not in codes(out), out[:240])

# ---------------------------------------------------------------- 10. PR8
print("--- 10. PR8 同扫描两条 ---")
code, out = c(same_scan="是")
check("同扫描两条报 PR8", "PR8" in codes(out), out[:300])
check("PR8 引「先执行则报错」", "先执行则报错" in out, out[:400])
check("PR8 是 WARN", "WARN" in out, out[:300])
code, out = c(same_scan="否")
check("不同扫描不报 PR8", "PR8" not in codes(out), out[:240])

# ---------------------------------------------------------------- 11. PR9
print("--- 11. PR9 填了等于没填 ---")
code, out = c(window_only="否", first="10", last="20")
check("窗口不开却给位置报 PR9", "PR9" in codes(out), out[:320])
check("PR9 说填了等于没填", "填了等于没填" in out, out[:360])
code, out = c(window_only="否", first="", last="")
check("窗口不开也没给位置不报 PR9", "PR9" not in codes(out), out[:240])
code, out = c(first="350", last="10")
check("线性轴 First 大于 Last 报 PR9", "PR9" in codes(out), out[:320])
check("PR9 引「顺时针至」", "顺时针至" in out, out[:400])
check("PR9 说区间为空", "区间为空" in out, out[:400])
code, out = c(first="10", last="350")
check("线性轴 First 小于 Last 不报 PR9", "PR9" not in codes(out), out[:240])
code, out = c(modulo="360", first="350", last="10")
check("模态轴 First 大于 Last 不报 PR9", "PR9" not in codes(out), out[:240])
code, out = c(window_only="", first="10", last="20")
check("窗口开关留空但给了位置，按开窗口算", "PR9" not in codes(out),
      out[:300])
code, out = c(window_only="", modulo="360", first="400", last="20")
check("窗口开关留空也按开窗口判 PR7", "PR7" in codes(out), out[:320])

# ---------------------------------------------------------------- 12. 顺序
print("--- 12. 判定顺序 ---")
code, out = c(cmd="MC_Probe", axis="PTO", input="")
check("认不出先于组态", "PR0" in codes(out) and "PR1" not in codes(out),
      out[:300])
code, out = c(axis="PTO", input="", state="Disabled")
check("组态先于前置条件", "PR1" in codes(out) and "PR2" not in codes(out),
      out[:300])
code, out = c(state="Disabled", dup="是")
check("前置条件先于重复", "PR2" in codes(out) and "PR3" not in codes(out),
      out[:300])
code, out = c(dup="是", same_scan="是")
check("重复先于时序", "PR3" in codes(out) and "PR8" not in codes(out),
      out[:300])
code, out = a(running="0", same_scan="是")
check("没有对象先于时序", "PR4" in codes(out) and "PR8" not in codes(out),
      out[:300])
code, out = a(running="2", same_scan="是")
check("整轴连坐先于时序", "PR5" in codes(out) and "PR8" not in codes(out),
      out[:300])
code, out = c(axis="PTO", input="I2.0", drv_probe="", modulo="360",
              first="400", last="20")
check("输入点先于窗口", "PR6" in codes(out) and "PR7" not in codes(out),
      out[:300])
code, out = c(modulo="360", first="400", last="20", same_scan="是")
check("窗口先于时序", "PR7" in codes(out) and "PR8" not in codes(out),
      out[:300])
code, out = c(same_scan="是", window_only="否", first="10", last="20")
check("时序先于白填", "PR8" in codes(out) and "PR9" not in codes(out),
      out[:300])

# ---------------------------------------------------------------- 13. 盲区
print("--- 13. 盲区退 2 ---")
code, out = c(probe_id="")
check("缺 ProbeID 退 2", code == 2, out[:300])
check("盲区说缺 ProbeID", "没给 ProbeID" in out, out[:400])
code, out = c(state="")
check("缺轴状态退 2", code == 2, out[:300])
code, out = c(homed="")
check("缺回零标志退 2", code == 2, out[:300])
code, out = c(drv_probe="")
check("缺驱动器探针退 2", code == 2, out[:300])
code, out = c(dup="")
check("缺同轴同 ID 退 2", code == 2, out[:300])
code, out = a(running="")
check("缺轴上有几条探针退 2", code == 2, out[:300])
check("盲区说缺的是哪一条", "轴上有几条" in out, out[:400])
code, out = c()
check("填全了退 0 不是 2", code == 0, out[:300])

# ---------------------------------------------------------------- 14. calc
print("--- 14. calc ---")
code, out = call("calc", "--first", "10", "--last", "350")
check("calc 线性长度 340", "340" in out, out[:300])
check("calc 线性说区间正常", "区间正常" in out, out[:300])
code, out = call("calc", "--first", "350", "--last", "10")
check("calc 线性 First 大于 Last 说区间为空", "区间为空" in out, out[:300])
code, out = call("calc", "--first", "10", "--last", "10")
check("calc 长度 0 说退化成一点", "退化成一点" in out, out[:300])
code, out = call("calc", "--first", "350", "--last", "10", "--modulo", "360")
check("calc 模态跨零点长度 20", "20" in out, out[:300])
check("calc 模态说跨零点", "跨零点：是" in out, out[:300])
code, out = call("calc", "--first", "0", "--last", "90", "--modulo", "360")
check("calc 模态不跨零点", "跨零点：否" in out, out[:300])
check("calc 模态长度 90", "90" in out, out[:300])
code, out = call("calc", "--first", "400", "--last", "20", "--modulo", "360")
check("calc 模态超范围提示 0x1025", "0x1025" in out, out[:400])
code, out = call("calc", "--first", "10", "--last", "20", "--modulo", "0")
check("模长给 0 退 3", code == 3, out[:300])
code, out = call("calc", "--first", "10")
check("缺 --last 退 3", code == 3, out[:300])
code, out = call("calc", "--first", "abc", "--last", "20")
check("非数字退 3", code == 3, out[:300])
code, out = call("calc", "--last", "20")
check("只给 --last 退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 15. demo
print("--- 15. demo ---")
code, out = call("demo")
lines = out.strip().splitlines()
check("demo 退 0", code == 0, str(code))
check("demo 有 17 列", lines[0].count(",") == 16, lines[0])
check("demo 有 20 行数据", len(lines) == 21, str(len(lines)))
code, out = run(out)
check("demo 跑出来退 1", code == 1, str(code))
check("demo 覆盖全部 10 个码", len(SEEN) == 10, str(sorted(SEEN)))
check("一览里没有 None", "None" not in out, out[:300])

# ---------------------------------------------------------------- 16. 读表
print("--- 16. 读表 ---")
code, out = run(table(row(**TP)), enc="gbk")
check("GBK 编码的 CSV 也能读", code == 0, out[:300])
code, out = run("")
check("空文件退 3", code == 3, out[:300])
code, out = run("段号,指令\n1,MC_TouchProbe\n")
check("表头缺轴类型退 3", code == 3, out[:300])
check("缺列时说清缺什么", "轴类型" in out, out[:300])
code, out = run("\n\n" + table(row(**TP)))
check("前导空行不影响", code == 0, out[:300])
code, out = run(table(row(**TP)) + "\n\n")
check("尾部空行被跳过", code == 0, out[:300])
code, out = run("段号,FB,轴型,探针号,沿\n1,MC_TouchProbe,IRT,0,0\n")
check("列名别名能认出来", code in (0, 2), out[:300])
code, out = run("段号,指令,轴类型\n")
check("只有表头退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 17. json
print("--- 17. json ---")
code, out = run(table(row(**TP)), "--json")
data = json.loads(out)
check("json 有 rows", data["rows"] == 1, str(data)[:200])
check("json 有 fw 且是 V3.2", data["fw"] == "V3.2", str(data)[:200])
check("json 有 findings 与 blind", "findings" in data and "blind" in data)
check("json 有 boundary", len(data["boundary"]) == len(pr.BOUNDARY))
code, out = run(table(row(**TP)), "--json", "--fw", "V3.1")
check("json 里 fw 跟着参数走", json.loads(out)["fw"] == "V3.1", out[:200])

# ---------------------------------------------------------------- 18. map
print("--- 18. map ---")
code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 里有两条指令的名字", all(k in out for k in pr.CMDS))
check("map 里有驱动器模式与控制器模式",
      "驱动器模式" in out and "控制器模式" in out)
check("map 里有 I0.0~I1.7", "I0.0~I1.7" in out)
check("map 里有 0x1020", "0x1020" in out)
check("map 里有 0x1025", "0x1025" in out)
check("map 里有 0x2C00", "0x2C00" in out)
check("map 里有 0x2C01", "0x2C01" in out)
check("map 里有 0x2C02", "0x2C02" in out)
check("map 里有 0x2C04", "0x2C04" in out)
check("map 里说单次触发", "仅支持单次触发" in out)
check("map 里说 Busy 时继续检测", "指令仍继续检测" in out)
check("map 里说 V3.1 与 V3.2 的差别", "V3.1" in out and "V3.2" in out)
check("map 里说 S200 的 DI0 与 DI1", "DI0" in out and "DI1" in out)
check("map 里说只有一个测量输入能生效", "同时只有一个测量输入可以生效" in out)
check("map 里没有 markdown 粗体", "**" not in out)
check("map 里指向 io_conflict_check", "io_conflict_check.py" in out)
check("map 里指向 motion_check", "motion_check.py" in out)
check("map 里指向 g2_motion_combo_check",
      "g2_motion_combo_check.py" in out)
code, out = run(table(row(**TP)), "--map")
check("--map 会先打印总账", "探针（TouchProbe）总账" in out, out[:200])

# ---------------------------------------------------------------- 19. 文档
print("--- 19. 文档一致性 ---")
check("文档写了驱动器模式", "驱动器模式" in DOC)
check("文档写了控制器模式", "控制器模式" in DOC)
check("文档写了 I0.0~I1.7", "I0.0~I1.7" in DOC)
check("文档写了 0x1020", "0x1020" in DOC)
check("文档写了 0x1025", "0x1025" in DOC)
check("文档的码表里有 0x1025 那一行", "| `0x1025` |" in DOC)
check("文档的码表里有 0x2C00 那一行", "| `0x2C00` |" in DOC)
check("文档写了 0x2C00", "0x2C00" in DOC)
check("文档写了 0x2C01", "0x2C01" in DOC)
check("文档写了 0x2C02", "0x2C02" in DOC)
check("文档写了 0x2C04", "0x2C04" in DOC)
check("文档写了顺时针", "顺时针" in DOC)
check("文档原样引了窗口方向那句",
      "窗口范围是指 `FirstPosition` **顺时针**至 `LastPosition`" in DOC)
check("文档写了单次触发", "单次触发" in DOC)
check("文档写了 V3.1 与 V3.2 的差别",
      "V3.1" in DOC and "V3.2" in DOC)
check("文档写了 S200 的 DI0 与 DI1", "DI0" in DOC and "DI1" in DOC)
check("文档写了不得与 HSC 冲突", "不得与 HSC" in DOC)
check("文档写了与 io_conflict_check 的分工",
      "io_conflict_check.py" in DOC)
check("文档写了与 g2_motion_combo 的分工",
      "g2_motion_combo_check.py" in DOC)
check("文档写了不判锁存精度", "锁存精度" in DOC)
check("文档写了 12 个错误码", "12" in DOC and "错误码" in DOC)

# ---------------------------------------------------------------- 20. 卫生
print("--- 20. 源码卫生 ---")
check("源码里没有读工程文件", ".smart" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)
check("源码里没有连设备", "socket" not in SRC and "serial" not in SRC)
check("源码里没有残留 TODO", "TODO" not in SRC)
check("BOUNDARY 是常量", isinstance(pr.BOUNDARY, list) and len(pr.BOUNDARY) >= 5)
check("BOUNDARY 不含裸「盲区」二字",
      all("盲区" not in b for b in pr.BOUNDARY))
check("BOUNDARY 注明不改组态",
      any("不改轴组态" in b for b in pr.BOUNDARY))
check("BOUNDARY 注明点表归 io_conflict",
      any("io_conflict_check.py" in b for b in pr.BOUNDARY))

# ---------------------------------------------------------------- 21. 码表
print("--- 21. 码表一致 ---")
for code_name in pr.CHECK_CODES:
    check(f"文档里提到 {code_name}", code_name in DOC)
check("SEVERITY 里只有 PR5/PR8/PR9 是 WARN",
      {c for c, v in pr.SEVERITY.items() if v == "WARN"}
      == {"PR5", "PR8", "PR9"}, str(pr.SEVERITY))
check("十个码全触发过", len(SEEN) == 10, str(sorted(SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(1 if FAIL else 0)
