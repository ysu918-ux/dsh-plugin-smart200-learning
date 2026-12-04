#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_home_check.py —— 回原点（MC_Home）建立条件核对的回归（纯离线）。

钉十四类事：

1. **Mode 只有 0 / 1 / 3**，官方没有 2。
2. **Mode=3 只支持 PTO 与 IRT**（HM1）。
3. **三种模式都要求「轴未被轴组使能」**（HM2）。
4. **模式 0/1 要求未使能或静止；主动回零要求静止**（HM3）。
5. **逼近速度必须小于回零速度**（HM4）。
6. **数字量方式要输入点与检测方向**（HM5）。
7. **伺服零位只对 IRT 成立**（HM6）。
8. **模态轴的 Position 会被折进模数范围**（HM7）。
9. **Mode=1 且 Position=0 等于没偏移**（HM8）。
10. **限位回转没勾会停机报错**（HM9）。
11. **判定顺序**：HM0 → HM1 → HM2 → HM3 → HM4 → HM5 → HM6 → HM7 → HM8 → HM9。
12. **calc 能算出回零后的轴位置**，模态轴要折模。
13. **retain 的回零状态保持表按轴分**（PTO 最脆、IRT 多圈最稳）。
14. **不碰别的工具的活**：绝对定位前回零归 g2_arc_geom、主轴回零归 g2_sync。

跑法：python tests/test_g2_home_check.py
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

import g2_home_check as hm  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-home.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_home_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="homechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "轴类型", "Mode", "Position", "轴状态", "轴组使能",
        "模长", "回零方式", "回零速度", "逼近速度", "原点偏移", "限位回转",
        "原点检测方向", "原点信号"]
ORDER = ["seg", "cmd", "axis", "mode", "position", "state", "group",
         "modulo", "homing", "speed", "approach", "offset", "limit_turn",
         "edge", "signal"]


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
            code = hm.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("HM"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hm.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


HOME = dict(seg="1", cmd="MC_Home", axis="IRT", mode="0", position="0",
            state="StandStill", group="否", modulo="", homing="", speed="",
            approach="", offset="", limit_turn="", edge="", signal="")
CFG = dict(seg="1", cmd="主动回零", axis="IRT", mode="", position="",
           state="", group="否", modulo="", homing="挡块+伺服零位",
           speed="50", approach="5", offset="10", limit_turn="是",
           edge="上升沿", signal="")


def h(**kw):
    """一条 MC_Home 行。"""
    m = dict(HOME)
    m.update(kw)
    return run(table(row(**m)))


def g(**kw):
    """一条主动回零组态行。"""
    m = dict(CFG)
    m.update(kw)
    return run(table(row(**m)))


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("两条指令", hm.CMDS == ("MC_Home", "主动回零"), str(hm.CMDS))
check("Mode 只有 0/1/3", hm.MODES == (0, 1, 3), str(hm.MODES))
check("没有 Mode=2", 2 not in hm.MODES)
check("Mode=3 只支持 PTO 与 IRT",
      set(hm.MODE3_AXES) == {"IRT", "PTO"}, str(hm.MODE3_AXES))
check("四种回零方式", len(hm.HOMINGS) == 4, str(hm.HOMINGS))
check("两种要伺服", len(hm.HOMINGS_NEED_SERVO) == 2,
      str(hm.HOMINGS_NEED_SERVO))
check("两种要数字量", len(hm.HOMINGS_NEED_DI) == 2, str(hm.HOMINGS_NEED_DI))
check("保持表五档", len(hm.RETAIN) == 5, str(list(hm.RETAIN)))
check("PTO 有五个触发事件", len(hm.RETAIN["PTO"]) == 5,
      str(len(hm.RETAIN["PTO"])))
check("十个检查码", len(hm.CHECK_CODES) == 10, str(hm.CHECK_CODES))
check("PTO 的 MC_Power OFF 丢回零状态",
      hm.RETAIN["PTO"][0] == ("MC_Power OFF", "丢失", "保持"),
      str(hm.RETAIN["PTO"][0]))
check("IRT 多圈断电也保持",
      hm.RETAIN["IRT-多圈"][3][1] == "保持", str(hm.RETAIN["IRT-多圈"][3]))

# ---------------------------------------------------------------- 2. 干净行
print("--- 2. 干净行退 0 ---")
code, out = h()
check("干净 Mode=0 退 0", code == 0, out[:300])
code, out = h(mode="1", position="-20")
check("干净 Mode=1 退 0", code == 0, out[:300])
code, out = h(mode="3", position="0")
check("干净 Mode=3 退 0", code == 0, out[:300])
code, out = g()
check("干净组态行（挡块+伺服零位）退 0", code == 0, out[:300])
code, out = g(homing="数字量", signal="I0.3", edge="下降沿")
check("干净组态行（数字量）退 0", code == 0, out[:300])
code, out = g(homing="挡块+数字量", signal="I0.4")
check("干净组态行（挡块+数字量）退 0", code == 0, out[:300])
code, out = h(state="Disabled")
check("未使能也算静止，退 0", code == 0, out[:300])
code, out = h(state="Standby")
check("Standby 也算不在动，退 0", code == 0, out[:300])
check("干净表不出现「不是通过」", "（不是通过）" not in out, out[:300])

# ---------------------------------------------------------------- 3. HM0
print("--- 3. HM0 认不出与填错 ---")
code, out = h(mode="2")
check("Mode 填 2 报 HM0", "HM0" in codes(out), out[:240])
check("HM0 说官方没有 Mode=2", "没有 Mode=2" in out, out[:300])
code, out = h(cmd="MC_HomeDirect")
check("指令认不出报 HM0", "HM0" in codes(out), out[:240])
check("HM0 说只认两条", "只认 MC_Home" in out, out[:300])
code, out = h(axis="伺服")
check("轴类型认不出报 HM0", "HM0" in codes(out), out[:240])
check("HM0 说只认四种轴", "只认 IRT / PTO / 虚轴 / 编码器" in out, out[:320])
code, out = h(state="乱写")
check("轴状态认不出报 HM0", "HM0" in codes(out), out[:240])
code, out = g(homing="找磁铁")
check("回零方式认不出报 HM0", "HM0" in codes(out), out[:240])
check("HM0 列了四种方式", "挡块+伺服零位" in out, out[:340])
code, out = g(edge="斜着来")
check("检测方向认不出报 HM0", "HM0" in codes(out), out[:240])
code, out = h(position="abc")
check("Position 非数字报 HM0", "HM0" in codes(out), out[:240])
code, out = g(speed="很快")
check("速度非数字报 HM0", "HM0" in codes(out), out[:240])
code, out = g(position="100")
check("组态行填 Position 报 HM0", "HM0" in codes(out), out[:240])
check("HM0 说组态行不填位置值", "组态行不填位置值" in out, out[:340])
code, out = g(mode="3")
check("组态行填 Mode 报 HM0", "HM0" in codes(out), out[:240])
code, out = h(speed="50")
check("MC_Home 行填回零速度报 HM0", "HM0" in codes(out), out[:240])
check("HM0 说速度在向导里组态", "在轴向导里组态" in out, out[:340])
code, out = h(signal="I0.2")
check("MC_Home 行填原点信号报 HM0", "HM0" in codes(out), out[:240])
code, out = h(mode="绝对")
check("Mode 写「绝对」也认", "HM0" not in codes(out), out[:240])
code, out = h(mode="相对", position="5")
check("Mode 写「相对」也认", "HM0" not in codes(out), out[:240])
code, out = g(homing="挡块+数字量", signal="I0.1")
check("回零方式写全名也认", "HM0" not in codes(out), out[:240])

# ---------------------------------------------------------------- 4. HM1
print("--- 4. HM1 Mode=3 的轴类型墙 ---")
code, out = h(axis="虚轴", mode="3")
check("虚轴用 Mode=3 报 HM1", "HM1" in codes(out), out[:300])
check("HM1 引「只支持 PTO 轴和 IRT 轴」", "只支持 PTO 轴和 IRT 轴" in out,
      out[:360])
code, out = h(axis="编码器", mode="3")
check("编码器用 Mode=3 报 HM1", "HM1" in codes(out), out[:300])
code, out = g(axis="虚轴")
check("虚轴的主动回零组态行报 HM1", "HM1" in codes(out), out[:300])
code, out = g(axis="编码器")
check("编码器的主动回零组态行报 HM1", "HM1" in codes(out), out[:300])
code, out = h(axis="PTO", mode="3")
check("PTO 用 Mode=3 不报 HM1", "HM1" not in codes(out), out[:300])
code, out = h(axis="虚轴", mode="0")
check("虚轴用 Mode=0 不报 HM1", "HM1" not in codes(out), out[:300])

# ---------------------------------------------------------------- 5. HM2
print("--- 5. HM2 轴组使能 ---")
code, out = h(group="是")
check("轴组使能时报 HM2", "HM2" in codes(out), out[:300])
check("HM2 引「轴未被轴组使能」", "轴未被轴组使能" in out, out[:360])
code, out = g(group="是")
check("组态行也判轴组使能", "HM2" in codes(out), out[:300])
code, out = h(group="否")
check("没被轴组使能不报 HM2", "HM2" not in codes(out), out[:240])

# ---------------------------------------------------------------- 6. HM3
print("--- 6. HM3 轴状态 ---")
code, out = h(state="DiscreteMotion")
check("Mode=0 时在离散运动报 HM3", "HM3" in codes(out), out[:300])
check("HM3 引「未使能状态或静止状态」", "未使能状态或静止状态" in out,
      out[:400])
code, out = h(state="ErrorStop")
check("Mode=0 时错误停止报 HM3", "HM3" in codes(out), out[:300])
code, out = h(mode="1", state="ContinuousMotion")
check("Mode=1 时在连续运动报 HM3", "HM3" in codes(out), out[:300])
code, out = h(mode="3", state="ContinuousMotion")
check("Mode=3 时在运动报 HM3", "HM3" in codes(out), out[:300])
check("HM3 说主动回零要求静止", "静止状态" in out, out[:400])
code, out = h(mode="3", state="StandStill")
check("Mode=3 + 静止不报 HM3", "HM3" not in codes(out), out[:240])
code, out = h(mode="3", state="Disabled")
check("Mode=3 + 未使能进盲区", code == 2, out[:400])
code, out = h(mode="0", state="Standby")
check("Mode=0 + Standby 不报 HM3", "HM3" not in codes(out), out[:240])
code, out = h(mode="0", state="Homing")
check("Mode=0 时回零中报 HM3", "HM3" in codes(out), out[:300])

# ---------------------------------------------------------------- 7. HM4
print("--- 7. HM4 速度关系 ---")
code, out = g(speed="5", approach="50")
check("逼近速度大于回零速度报 HM4", "HM4" in codes(out), out[:300])
check("HM4 引「要小于」", "要小于" in out, out[:340])
code, out = g(speed="50", approach="50")
check("两者相等也报 HM4", "HM4" in codes(out), out[:300])
code, out = g(speed="50", approach="5")
check("逼近小于回零不报 HM4", "HM4" not in codes(out), out[:240])
code, out = g(approach="")
check("缺逼近速度进盲区", code == 2, out[:400])
code, out = g(speed="")
check("缺回零速度进盲区", code == 2, out[:400])

# ---------------------------------------------------------------- 8. HM5
print("--- 8. HM5 数字量方式要输入点 ---")
code, out = g(homing="数字量", signal="")
check("数字量方式没给输入点报 HM5", "HM5" in codes(out), out[:320])
check("HM5 说没有输入点无从搜索", "无从搜索" in out, out[:360])
code, out = g(homing="挡块+数字量", signal="")
check("挡块+数字量没给输入点也报 HM5", "HM5" in codes(out), out[:320])
code, out = g(homing="数字量", signal="I0.3", edge="")
check("数字量方式没给检测方向进盲区", code == 2, out[:400])
code, out = g(homing="挡块+伺服零位", signal="I0.5")
check("伺服零位方式填了输入点进盲区", code == 2, out[:400])

# ---------------------------------------------------------------- 9. HM6
print("--- 9. HM6 伺服零位只对 IRT ---")
code, out = g(axis="PTO", homing="伺服零位")
check("PTO 用伺服零位报 HM6", "HM6" in codes(out), out[:320])
check("HM6 说后面没有伺服驱动器", "没有伺服驱动器" in out, out[:400])
code, out = g(axis="PTO", homing="挡块+伺服零位")
check("PTO 用挡块+伺服零位也报 HM6", "HM6" in codes(out), out[:320])
code, out = g(axis="PTO", homing="数字量", signal="I0.4")
check("PTO 的数字量组态进盲区", code == 2, out[:400])
check("盲区说 PTO 那一页未收录", "未收录" in out, out[:400])

# ---------------------------------------------------------------- 10. HM7
print("--- 10. HM7 模态轴折模 ---")
code, out = h(position="400", modulo="360")
check("模态轴 400 报 HM7", "HM7" in codes(out), out[:320])
check("HM7 引「处于模数范围内」", "模数范围内" in out, out[:400])
check("HM7 是 WARN", "WARN" in out, out[:340])
code, out = h(position="-1", modulo="360")
check("模态轴负值报 HM7", "HM7" in codes(out), out[:320])
code, out = h(position="0", modulo="360")
check("模态轴 0 不报 HM7", "HM7" not in codes(out), out[:240])
code, out = h(position="359", modulo="360")
check("模态轴 359 不报 HM7", "HM7" not in codes(out), out[:240])
code, out = h(position="400")
check("线性轴 400 不报 HM7", "HM7" not in codes(out), out[:240])

# ---------------------------------------------------------------- 11. HM8
print("--- 11. HM8 相对回零填 0 ---")
code, out = h(mode="1", position="0")
check("Mode=1 且 Position=0 报 HM8", "HM8" in codes(out), out[:320])
check("HM8 说位置没变", "位置没变" in out, out[:360])
code, out = h(mode="1", position="-20")
check("Mode=1 填非 0 不报 HM8", "HM8" not in codes(out), out[:240])
code, out = h(mode="0", position="0")
check("Mode=0 填 0 不报 HM8", "HM8" not in codes(out), out[:240])

# ---------------------------------------------------------------- 12. HM9
print("--- 12. HM9 限位回转 ---")
code, out = g(limit_turn="否")
check("限位回转没勾报 HM9", "HM9" in codes(out), out[:320])
check("HM9 引「轴会停止，指令报错」", "轴会停止，指令报错" in out,
      out[:400])
code, out = g(limit_turn="是")
check("限位回转勾了不报 HM9", "HM9" not in codes(out), out[:240])

# ---------------------------------------------------------------- 13. 顺序
print("--- 13. 判定顺序 ---")
code, out = h(mode="2", axis="虚轴")
check("认不出先于轴类型墙", "HM0" in codes(out) and "HM1" not in codes(out),
      out[:300])
code, out = h(axis="虚轴", mode="3", group="是")
check("轴类型墙先于轴组", "HM1" in codes(out) and "HM2" not in codes(out),
      out[:300])
code, out = h(group="是", state="DiscreteMotion")
check("轴组先于轴状态", "HM2" in codes(out) and "HM3" not in codes(out),
      out[:300])
code, out = g(speed="5", approach="50", homing="数字量", signal="")
check("速度关系先于输入点", "HM4" in codes(out) and "HM5" not in codes(out),
      out[:300])
code, out = g(axis="PTO", homing="数字量", signal="")
check("输入点先于伺服墙", "HM5" in codes(out) and "HM6" not in codes(out),
      out[:300])
code, out = h(position="400", modulo="360", mode="1")
check("折模先于填 0 判定", "HM7" in codes(out) and "HM8" not in codes(out),
      out[:320])
code, out = g(limit_turn="否", homing="数字量", signal="")
check("输入点先于限位回转", "HM5" in codes(out) and "HM9" not in codes(out),
      out[:320])

# ---------------------------------------------------------------- 14. 盲区
print("--- 14. 盲区退 2 ---")
code, out = h(mode="")
check("缺 Mode 退 2", code == 2, out[:400])
check("盲区说缺 Mode", "没给 Mode" in out, out[:400])
code, out = h(state="")
check("缺轴状态退 2", code == 2, out[:400])
code, out = h(group="")
check("缺轴组使能退 2", code == 2, out[:400])
check("盲区说轴组是三种模式都要的", "三种模式都要求" in out, out[:400])
code, out = g(axis="PTO", homing="数字量", signal="I0.4")
check("PTO 组态行退 2", code == 2, out[:400])
code, out = h()
check("填全了退 0 不是 2", code == 0, out[:300])

# ---------------------------------------------------------------- 15. calc
print("--- 15. calc ---")
code, out = call("calc", "--mode", "1", "--current", "120",
                 "--position", "-20")
check("Mode=1 算出 100", "100" in out, out[:300])
check("Mode=1 给出加法过程", "120 + Position -20" in out, out[:300])
code, out = call("calc", "--mode", "1", "--current", "120", "--position", "0")
check("Mode=1 填 0 时提示等于没改", "什么都没改" in out, out[:400])
code, out = call("calc", "--mode", "0", "--position", "400")
check("Mode=0 直接给位置", "400" in out, out[:300])
code, out = call("calc", "--mode", "0", "--position", "400", "--modulo", "360")
check("模态轴折出 40", "生效值 40" in out and "被折进模数范围" in out,
      out[:400])
code, out = call("calc", "--mode", "3", "--position", "0")
check("Mode=3 也走绝对", "绝对位置值" in out, out[:300])
code, out = call("calc", "--mode", "2", "--position", "0")
check("calc 的 Mode=2 退 3", code == 3, out[:300])
code, out = call("calc", "--position", "0")
check("calc 缺 --mode 退 3", code == 3, out[:300])
code, out = call("calc", "--mode", "1", "--position", "5")
check("Mode=1 缺 --current 退 3", code == 3, out[:300])
code, out = call("calc", "--mode", "0")
check("calc 缺 --position 退 3", code == 3, out[:300])
code, out = call("calc", "--mode", "0", "--position", "abc")
check("calc 非数字退 3", code == 3, out[:300])
code, out = call("calc", "--mode", "0", "--position", "5", "--modulo", "0")
check("calc 模长 0 退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 16. retain
print("--- 16. retain ---")
code, out = call("retain", "--axis", "PTO")
check("retain PTO 退 0", code == 0, str(code))
check("PTO 表里五个事件都在",
      all(e in out for e, _, _ in hm.RETAIN["PTO"]), out[:600])
check("PTO 说 MC_Power OFF 就丢", "MC_Power OFF 就丢回零状态" in out,
      out[:600])
code, out = call("retain", "--axis", "虚轴")
check("虚轴 MC_Power OFF 保持", "保持" in out, out[:400])
code, out = call("retain", "--axis", "IRT")
check("IRT 默认按增量式算", "IRT-增量" in out, out[:400])
check("增量式断电不确定", "不确定" in out, out[:600])
code, out = call("retain", "--axis", "IRT", "--multi")
check("--multi 走多圈", "IRT-多圈" in out, out[:400])
check("多圈断电也保持", "多圈绝对值编码器连断电" in out, out[:600])
code, out = call("retain", "--axis", "编码器")
check("编码器表能出", code == 0, out[:400])
code, out = call("retain", "--axis", "伺服")
check("轴认不出退 3", code == 3, out[:300])
code, out = call("retain")
check("缺 --axis 退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 17. demo
print("--- 17. demo ---")
code, out = call("demo")
lines = out.strip().splitlines()
check("demo 退 0", code == 0, str(code))
check("demo 有 15 列", lines[0].count(",") == 14, lines[0])
check("demo 有 20 行数据", len(lines) == 21, str(len(lines)))
code, out = run(out)
check("demo 跑出来退 1", code == 1, str(code))
check("demo 覆盖全部 10 个码", len(SEEN) == 10, str(sorted(SEEN)))
check("一览里没有 None", "None" not in out, out[:300])

# ---------------------------------------------------------------- 18. 读表
print("--- 18. 读表 ---")
code, out = run(table(row(**HOME)), enc="gbk")
check("GBK 编码的 CSV 也能读", code == 0, out[:300])
code, out = run("")
check("空文件退 3", code == 3, out[:300])
code, out = run("段号,指令\n1,MC_Home\n")
check("表头缺轴类型退 3", code == 3, out[:300])
check("缺列时说清缺什么", "轴类型" in out, out[:300])
code, out = run("\n\n" + table(row(**HOME)))
check("前导空行不影响", code == 0, out[:300])
code, out = run(table(row(**HOME)) + "\n\n")
check("尾部空行被跳过", code == 0, out[:300])
code, out = run("段号,FB,轴型,模式,位置\n1,MC_Home,IRT,0,0\n")
check("列名别名能认出来", code in (0, 2), out[:300])
code, out = run("段号,指令,轴类型\n")
check("只有表头退 3", code == 3, out[:300])

# ---------------------------------------------------------------- 19. json
print("--- 19. json ---")
code, out = run(table(row(**HOME)), "--json")
data = json.loads(out)
check("json 有 rows", data["rows"] == 1, str(data)[:200])
check("json 有 findings 与 blind", "findings" in data and "blind" in data)
check("json 有 boundary", len(data["boundary"]) == len(hm.BOUNDARY))
code, out = run(table(row(**HOME)), "--json", "--map")
check("--json 与 --map 能一起用", "回原点（MC_Home）总账" in out, out[:200])

# ---------------------------------------------------------------- 20. map
print("--- 20. map ---")
code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 里有三个 Mode", "Mode=0" in out and "Mode=1" in out
      and "Mode=3" in out)
check("map 里说没有 Mode=2", "没有 Mode=2" in out)
check("map 里有四种回零方式", "使用数字量输入作为原点信号" in out)
check("map 里说逼近速度要小于回零速度", "「逼近速度」要小于「回零速度」" in out)
check("map 里说限位回转不勾会停机报错", "轴停止、指令报错" in out)
check("map 里说原点偏移 0 时重合", "为 0 时重合" in out)
check("map 里区分零位信号与原点信号", "零位信号" in out and "原点信号" in out)
check("map 里说 Mode=3 只支持 PTO 与 IRT", "只支持 PTO 轴和 IRT 轴" in out)
check("map 里说绝对定位前必须回零", "必须要触发 MC_Home" in out)
check("map 里有回零状态保持那一节", "回零状态保持" in out)
check("map 里没有 markdown 粗体", "**" not in out)
check("map 里指向 g2_arc_geom_check", "g2_arc_geom_check.py" in out)
check("map 里指向 g2_sync_check", "g2_sync_check.py" in out)
check("map 里指向 g2_motion_combo_check",
      "g2_motion_combo_check.py" in out)
check("map 里指向 motion_check", "motion_check.py" in out)
code, out = run(table(row(**HOME)), "--map")
check("--map 会先打印总账", "回原点（MC_Home）总账" in out, out[:200])

# ---------------------------------------------------------------- 21. 文档
print("--- 21. 文档一致性 ---")
check("文档写了三个 Mode", "Mode=0" in DOC and "Mode=1" in DOC
      and "Mode=3" in DOC)
check("文档说没有 Mode=2", "没有 Mode=2" in DOC)
check("文档写了四种方式", "使用参考挡块及数字量输入作为原点信号" in DOC)
check("文档写了逼近速度要小于回零速度", "逼近速度" in DOC and "小于" in DOC)
check("文档写了限位回转", "触碰硬件限位后自动回转" in DOC)
check("文档写了原点偏移 0 重合", "重合" in DOC)
check("文档写了模态轴折模", "模数范围" in DOC)
check("文档写了轴组使能", "轴未被轴组使能" in DOC)
check("文档写了编码器 ENC_Enable", "ENC_Enable" in DOC)
check("文档写了 StandStill", "StandStill" in DOC)
check("文档写了回零状态保持表", "回零状态保持" in DOC)
check("文档写了 PTO 一停机就丢", "`MC_Power` OFF" in DOC)
check("文档写了 IRT 多圈最稳", "多圈" in DOC)
check("文档写了 PTO 最脆", "PTO 轴最脆" in DOC)
check("文档写了零位信号与原点信号的区别", "每转一圈" in DOC)
check("文档写了 PTO 组态页未收录", "未收录" in DOC)
check("文档写了与 g2_arc_geom 的分工", "g2_arc_geom_check.py" in DOC)
check("文档写了与 g2_sync 的分工", "g2_sync_check.py" in DOC)

# ---------------------------------------------------------------- 22. 卫生
print("--- 22. 源码卫生 ---")
check("源码里没有读工程文件", ".smart" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)
check("源码里没有连设备", "socket" not in SRC and "serial" not in SRC)
check("源码里没有残留 TODO", "TODO" not in SRC)
check("BOUNDARY 是常量", isinstance(hm.BOUNDARY, list) and len(hm.BOUNDARY) >= 5)
check("BOUNDARY 不含裸「盲区」二字",
      all("盲区" not in b for b in hm.BOUNDARY))
check("BOUNDARY 注明不改组态",
      any("不改轴组态" in b for b in hm.BOUNDARY))
check("BOUNDARY 注明 PTO 不外推",
      any("未收录" in b for b in hm.BOUNDARY))

# ---------------------------------------------------------------- 23. 码表
print("--- 23. 码表一致 ---")
for code_name in hm.CHECK_CODES:
    check(f"文档里提到 {code_name}", code_name in DOC)
check("SEVERITY 里只有 HM7/HM8/HM9 是 WARN",
      {c for c, v in hm.SEVERITY.items() if v == "WARN"}
      == {"HM7", "HM8", "HM9"}, str(hm.SEVERITY))
check("十个码全触发过", len(SEEN) == 10, str(sorted(SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(1 if FAIL else 0)
