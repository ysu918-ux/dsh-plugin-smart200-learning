#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_aux_axis_check.py —— 辅助轴（Array[3]）建立条件核对的回归（纯离线）。

钉十四类事：

1. **只有 IRT 轴组与虚轴轴组支持辅助轴**，PTO 轴组不支持（AX1）。
2. **Array[0..2] 是 X/Y/Z，Array[3] 是辅助轴**。
3. **X/Y/Z 单位必须一致，辅助轴单位可以不同**（AX2）。
4. **同一辅助轴不可同时在两个轴组使能**（AX3）。
5. **比例变化 + Buffered / BlendingLow 会速度突变**（AX4，脚注 1）。
6. **FB1 Done 时辅助轴速度不为 0 会被强制置 0**（AX5，脚注 2）。
7. **仅辅助轴运动时不按比例随动**，填比例是白填（AX6）。
8. **仅辅助轴起步时轴组速度不为 0 会突变**（AX7，脚注 3）。
9. **判定顺序**：AX0 → AX1 → AX2 → AX3 → AX4 → AX5 → AX6 → AX7。
10. **TMStartVelocity 与 TMResetAbort 不套 AX4**（那两档是叠加）。
11. **calc 能算 r1 / r2 与各阶段 Vaux**。
12. **mode 能打印某档的三列行为**。
13. **辅助轴位移为 0 时 AX4 到 AX7 没有对象**。
14. **不碰别的工具的活**：组合合法性归 g2_group_blend、轴组归 combo / res。

跑法：python tests/test_g2_aux_axis_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_aux_axis_check as ax  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-aux-axis.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_aux_axis_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="auxchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "轴组类型", "插补轴数", "单位X", "单位Y", "单位Z",
        "辅助轴单位", "辅助轴位移", "轨迹长度", "BufferMode",
        "TransitionMode", "前一条比例", "前一条Done时辅助轴速度",
        "本条起始轴组速度", "同轴另一轴组"]
ORDER = ["seg", "cmd", "group", "n", "ux", "uy", "uz", "aux_unit", "aux",
         "path", "buffer", "trans", "prev_ratio", "prev_aux_v", "start_v",
         "other_group"]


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
            code = ax.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("AX"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ax.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", cmd="MC_MoveLinearAbsolute", group="IRT轴组", n="3",
            ux="mm", uy="mm", uz="mm", aux_unit="度", aux="20", path="100",
            buffer="Buffered", trans="TMNone", prev_ratio="0.2",
            prev_aux_v="0", start_v="0", other_group="否")


def r(**kw):
    """一条轴组运动指令行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)))


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("三个轴组类型", ax.GROUPS == ("IRT轴组", "虚轴轴组", "PTO轴组"),
      str(ax.GROUPS))
check("只有 IRT 与虚轴支持辅助轴",
      ax.GROUP_SUPPORT == ("IRT轴组", "虚轴轴组"), str(ax.GROUP_SUPPORT))
check("PTO 不在支持名单里", ax.G_PTO not in ax.GROUP_SUPPORT)
check("四条轴组运动指令", len(ax.CMDS) == 4, str(ax.CMDS))
check("Array[3] 是辅助轴", ax.AUX_INDEX == 3, str(ax.AUX_INDEX))
check("插补轴数是 2 或 3", ax.N_INTERP == (2, 3), str(ax.N_INTERP))
check("四个 BufferMode", ax.BUFFERS == ("Aborting", "Buffered", "BlendingLow",
                                        "BlendingHigh"), str(ax.BUFFERS))
check("BufferMode 编号 0/1/2/5/10",
      ax.BUFFER_CODE == {"0": "Aborting", "1": "Buffered", "2": "BlendingLow",
                         "5": "BlendingHigh", "10": "BlendingHigh"},
      str(ax.BUFFER_CODE))
check("三个 TransitionMode",
      ax.TRANS == ("TMNone", "TMStartVelocity", "TMResetAbort"), str(ax.TRANS))
check("TransitionMode 编号 0/1/10",
      ax.TRANS_CODE == {"0": "TMNone", "1": "TMStartVelocity",
                        "10": "TMResetAbort"}, str(ax.TRANS_CODE))
check("八个检查码", ax.CHECK_CODES == tuple(f"AX{i}" for i in range(8)),
      str(ax.CHECK_CODES))
check("AX0-AX3 是 ERROR",
      all(ax.SEVERITY[c] == "ERROR" for c in ("AX0", "AX1", "AX2", "AX3")))
check("AX4-AX7 是 WARN",
      all(ax.SEVERITY[c] == "WARN" for c in ("AX4", "AX5", "AX6", "AX7")))
check("轴组管理指令不含在 CMDS 里",
      not any(c in ax.CMDS for c in ax.CMD_GROUP_MGMT))

# ---------------------------------------------------------------- 2. 干净行
print("--- 2. 干净行退 0 ---")
c, o = r()
check("IRT 轴组、比例一致、Buffered 退 0", c == 0, f"rc={c}\n{o}")
check("干净行没有码", codes(o) == set(), str(codes(o)))
check("干净行没有盲区", "条（不是通过）" not in o, o)
c, o = r(seg="2", buffer="Aborting", prev_ratio="0.5")
check("Aborting 下比例不同也退 0", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="3", path="0", buffer="Aborting", prev_ratio="", start_v="0")
check("仅辅助轴（轨迹长度 0）退 0", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="4", group="虚轴轴组")
check("虚轴轴组退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="5", trans="TMStartVelocity", prev_ratio="0.5")
check("TMStartVelocity 下比例不同不报 AX4", c == 0 and "AX4" not in codes(o),
      f"rc={c}\n{o}")
c, o = r(seg="6", trans="TMResetAbort", prev_ratio="0.5")
check("TMResetAbort 下比例不同不报 AX4", c == 0 and "AX4" not in codes(o),
      f"rc={c}\n{o}")
c, o = r(seg="7", aux="0", prev_ratio="0.5")
check("辅助轴位移 0 时比例不同也不报", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="8", buffer="BlendingLow", prev_ratio="0.2")
check("BlendingLow 下比例一致退 0", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="9", buffer="BlendingHigh", prev_ratio="0.2")
check("BlendingHigh 下比例一致退 0", c == 0 and codes(o) == set(),
      f"rc={c}\n{o}")
c, o = r(seg="10", n="2", uz="")
check("2 轴组只给两个单位退 0", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = r(seg="11", aux="-15.5", path="62", prev_ratio="-0.25")
check("负的辅助轴位移合法", c == 0 and codes(o) == set(), f"rc={c}\n{o}")

# ---------------------------------------------------------------- 3. AX0
print("--- 3. AX0 认不出与填错 ---")
c, o = r(cmd="MC_MoveAbsolute")
check("指令认不出报 AX0", "AX0" in codes(o) and c == 1, o)
check("指令认不出说只认四条", "只认四条轴组运动指令" in o, o)
c, o = r(cmd="MC_GroupEnable")
check("轴组管理指令报 AX0", "AX0" in codes(o), o)
check("轴组管理指令说没有 Array[3] 位移引脚",
      "没有 Array[3] 位移引脚" in o, o)
c, o = r(group="直线轴组")
check("轴组类型认不出报 AX0", "AX0" in codes(o), o)
check("轴组类型说只认三种", "只认 IRT 轴组 / 虚轴轴组 / PTO 轴组" in o, o)
c, o = r(buffer="3")
check("BufferMode 填 3 报 AX0", "AX0" in codes(o), o)
check("BufferMode 说只认四个值",
      "只认 Aborting(0) / Buffered(1) / BlendingLow(2)" in o, o)
c, o = r(trans="2")
check("TransitionMode 填 2 报 AX0", "AX0" in codes(o), o)
check("TransitionMode 说只认三个值",
      "只认 TMNone(0) / TMStartVelocity(1) / TMResetAbort(10)" in o, o)
c, o = r(n="4")
check("插补轴数 4 报 AX0", "AX0" in codes(o), o)
check("插补轴数说最多 3 个", "轴组最多 3 个轴" in o, o)
c, o = r(n="1")
check("插补轴数 1 报 AX0", "AX0" in codes(o), o)
c, o = r(aux="很多")
check("辅助轴位移非数字报 AX0", "AX0" in codes(o), o)
c, o = r(path="一百")
check("轨迹长度非数字报 AX0", "AX0" in codes(o), o)
c, o = r(prev_ratio="0.2倍")
check("前一条比例非数字报 AX0", "AX0" in codes(o), o)
c, o = r(start_v="快")
check("起始轴组速度非数字报 AX0", "AX0" in codes(o), o)
c, o = r(cmd="直线绝对")
check("指令中文别名认得出", "AX0" not in codes(o), o)
c, o = r(cmd="圆弧相对")
check("圆弧相对认得出", "AX0" not in codes(o), o)
c, o = r(buffer="1")
check("BufferMode 编号 1 认得出", "AX0" not in codes(o), o)
c, o = r(buffer="10")
check("BufferMode 编号 10 认得出", "AX0" not in codes(o), o)
c, o = r(trans="10")
check("TransitionMode 编号 10 认得出", "AX0" not in codes(o), o)
c, o = r(group="PTO")
check("轴组类型别名 PTO 认得出", "AX0" not in codes(o), o)
c, o = r(group="虚拟")
check("轴组类型别名 虚拟 认得出", "AX0" not in codes(o), o)

# ---------------------------------------------------------------- 4. AX1
print("--- 4. AX1 PTO 轴组不支持辅助轴 ---")
c, o = r(group="PTO轴组")
check("PTO 给了辅助轴位移报 AX1", "AX1" in codes(o) and c == 1, o)
check("AX1 引「传统的 PTO（脉冲输出）轴组不支持辅助轴」",
      "传统的 PTO（脉冲输出）轴组不支持辅助轴" in o, o)
check("AX1 说填了不会动也不报错", "这一档填了不会动" in o, o)
c, o = r(group="PTO轴组", aux="0")
check("PTO 但辅助轴位移 0 不报 AX1", "AX1" not in codes(o), o)
c, o = r(group="PTO轴组", aux="")
check("PTO 没填辅助轴位移不报 AX1", "AX1" not in codes(o), o)
c, o = r(group="虚轴轴组")
check("虚轴不报 AX1", "AX1" not in codes(o), o)
c, o = r(group="IRT轴组")
check("IRT 不报 AX1", "AX1" not in codes(o), o)
c, o = r(group="PTO轴组", uy="度")
check("PTO 与单位错同时出现时先报 AX1", "AX1" in codes(o)
      and "AX2" not in codes(o), o)

# ---------------------------------------------------------------- 5. AX2
print("--- 5. AX2 插补轴单位必须一致 ---")
c, o = r(uy="度")
check("Y 与 X 单位不同报 AX2", "AX2" in codes(o) and c == 1, o)
check("AX2 引「X、Y、Z 插补轴的工程单位必须一致」",
      "X、Y、Z 插补轴的工程单位必须一致" in o, o)
check("AX2 说辅助轴单位可以不同", "辅助轴的单位可以不同" in o, o)
c, o = r(uz="inch")
check("Z 与 X 单位不同报 AX2", "AX2" in codes(o), o)
c, o = r(ux="mm", uy="mm", uz="mm", aux_unit="转")
check("辅助轴单位不同不报 AX2", "AX2" not in codes(o), o)
c, o = r(n="2", uz="")
check("2 轴组只看 X 与 Y", "AX2" not in codes(o), o)
c, o = r(n="2", uy="度")
check("2 轴组 X 与 Y 不同报 AX2", "AX2" in codes(o), o)
c, o = r(uy="")
check("单位没给全不报 AX2 但进盲区", "AX2" not in codes(o)
      and "单位没给全" in o, o)
c, o = r(uy="", other_group="是")
check("单位没给全时仍然能判 AX3", "AX3" in codes(o), o)

# ---------------------------------------------------------------- 6. AX3
print("--- 6. AX3 同一辅助轴不可同时在两个轴组 ---")
c, o = r(other_group="是")
check("同轴另一轴组报 AX3", "AX3" in codes(o) and c == 1, o)
check("AX3 引「是否可同时在多个轴组使能」",
      "是否可同时在多个轴组使能" in o, o)
check("AX3 说插补轴与辅助轴都是否", "插补轴与辅助轴都是「否」" in o, o)
c, o = r(other_group="否")
check("另一轴组为否不报 AX3", "AX3" not in codes(o), o)
c, o = r(other_group="")
check("另一轴组留空不报 AX3 但进盲区", "AX3" not in codes(o)
      and "在不在另一个轴组" in o, o)
c, o = r(other_group="是", aux="0")
check("辅助轴位移 0 时仍判 AX3", "AX3" in codes(o), o)

# ---------------------------------------------------------------- 7. AX4
print("--- 7. AX4 比例变化 + Buffered / BlendingLow ---")
c, o = r(prev_ratio="0.5")
check("比例 0.5 对 0.2 报 AX4", "AX4" in codes(o) and c == 1, o)
check("AX4 引脚注 1 原句",
      "因辅助轴位移比例变化可能导致辅助轴速度突变" in o, o)
check("AX4 给出 r1 与 r2 的具体值", "r1=0.5" in o and "r2=0.2" in o, o)
check("AX4 是 WARN", "[AX4] WARN" in o, o)
c, o = r(buffer="BlendingLow", prev_ratio="0.5")
check("BlendingLow 下也报 AX4", "AX4" in codes(o), o)
c, o = r(buffer="BlendingHigh", prev_ratio="0.5")
check("BlendingHigh 下不报 AX4（那是变速不是跳变）",
      "AX4" not in codes(o), o)
c, o = r(prev_ratio="0.2")
check("比例相同不报 AX4", "AX4" not in codes(o), o)
c, o = r(prev_ratio="0.200000001")
check("比例差极小也不报 AX4", "AX4" not in codes(o), o)
c, o = r(path="0", prev_ratio="0.5")
check("仅辅助轴不报 AX4 而报 AX6", "AX4" not in codes(o)
      and "AX6" in codes(o), o)
c, o = r(aux="0", prev_ratio="0.5")
check("辅助轴位移 0 时不报 AX4", "AX4" not in codes(o), o)
c, o = r(prev_ratio="")
check("前一条比例没给进盲区", "AX4" not in codes(o)
      and "没给前一条比例" in o, o)

# ---------------------------------------------------------------- 8. AX5
print("--- 8. AX5 FB1 Done 时辅助轴还在动 ---")
c, o = r(prev_aux_v="12")
check("前一条 Done 速度 12 报 AX5", "AX5" in codes(o) and c == 1, o)
check("AX5 引脚注 2 原句",
      "伺服会强制将辅助轴速度置 0" in o, o)
check("AX5 是 WARN", "[AX5] WARN" in o, o)
c, o = r(prev_aux_v="0")
check("前一条 Done 速度 0 不报 AX5", "AX5" not in codes(o), o)
c, o = r(prev_aux_v="0.001")
check("前一条 Done 速度 0.001 也报 AX5", "AX5" in codes(o), o)
c, o = r(prev_aux_v="12", buffer="Aborting")
check("Aborting 下不报 AX5", "AX5" not in codes(o), o)
c, o = r(prev_aux_v="")
check("前一条 Done 速度没给进盲区", "AX5" not in codes(o)
      and "前一条 Done 时的辅助轴速度" in o, o)
c, o = r(prev_aux_v="12", prev_ratio="0.5")
check("比例与 Done 速度同时错时先报 AX4", "AX4" in codes(o)
      and "AX5" not in codes(o), o)

# ---------------------------------------------------------------- 9. AX6
print("--- 9. AX6 仅辅助轴却填了比例 ---")
c, o = r(path="0", prev_ratio="0.2")
check("轨迹长度 0 且给了比例报 AX6", "AX6" in codes(o) and c == 1, o)
check("AX6 引「独立规划加减速并运行」",
      "独立规划加减速并运行" in o, o)
check("AX6 说这个比例填了等于没填", "填了等于没填" in o, o)
c, o = r(path="0", prev_ratio="")
check("仅辅助轴没给比例不报 AX6", "AX6" not in codes(o), o)
c, o = r(path="0", prev_ratio="0.2", start_v="40")
check("仅辅助轴两条都错时先报 AX6", "AX6" in codes(o)
      and "AX7" not in codes(o), o)

# ---------------------------------------------------------------- 10. AX7
print("--- 10. AX7 仅辅助轴起步时轴组速度不为 0 ---")
c, o = r(path="0", prev_ratio="", start_v="40")
check("仅辅助轴起步轴组速度 40 报 AX7", "AX7" in codes(o) and c == 1, o)
check("AX7 引脚注 3 原句",
      "辅助轴开始运动时，轴组速度不为 0" in o, o)
c, o = r(path="0", prev_ratio="", start_v="0")
check("起始轴组速度 0 不报 AX7", "AX7" not in codes(o), o)
c, o = r(path="0", prev_ratio="", start_v="")
check("起始轴组速度没给进盲区", "AX7" not in codes(o)
      and "本条起始轴组速度" in o, o)
c, o = r(path="100", start_v="40")
check("有轨迹长度时 AX7 不适用", "AX7" not in codes(o), o)

# ---------------------------------------------------------------- 11. 顺序
print("--- 11. 判定顺序 ---")
c, o = r(cmd="乱写", group="PTO轴组")
check("认不出先于 PTO", "AX0" in codes(o) and "AX1" not in codes(o), o)
c, o = r(group="PTO轴组", uy="度")
check("PTO 先于单位", "AX1" in codes(o) and "AX2" not in codes(o), o)
c, o = r(uy="度", other_group="是")
check("单位先于同轴两轴组", "AX2" in codes(o) and "AX3" not in codes(o), o)
c, o = r(other_group="是", prev_ratio="0.5")
check("同轴两轴组先于比例", "AX3" in codes(o) and "AX4" not in codes(o), o)
c, o = r(prev_ratio="0.5", prev_aux_v="12")
check("比例先于 Done 速度", "AX4" in codes(o) and "AX5" not in codes(o), o)
c, o = r(prev_ratio="0.5", prev_aux_v="12", path="0")
check("仅辅助轴时比例那条不适用，报 AX6", "AX6" in codes(o)
      and "AX4" not in codes(o), o)
c, o = r(path="0", prev_ratio="", start_v="40", other_group="是")
check("同轴两轴组先于 AX7", "AX3" in codes(o) and "AX7" not in codes(o), o)
c, o = run(table(row(**dict(BASE, seg="1")),
                 row(**dict(BASE, seg="2", prev_ratio="0.9"))))
check("两行各报一处，不互相顶替",
      "第2段" in o and "第1段" not in o.split("问题")[1], o)

# ---------------------------------------------------------------- 12. 盲区
print("--- 12. 盲区退 2 ---")
c, o = r(group="")
check("没给轴组类型退 2", c == 2, f"rc={c}\n{o}")
check("盲区说清缺的是轴组类型", "没给轴组类型" in o, o)
c, o = r(aux="")
check("没给辅助轴位移退 2", c == 2 and "没给辅助轴位移" in o, f"rc={c}\n{o}")
c, o = r(path="")
check("给了位移没给轨迹长度退 2", c == 2 and "没给轨迹长度" in o,
      f"rc={c}\n{o}")
check("盲区说清填 0 与留空结论相反", "两种判法结论相反" in o, o)
c, o = r(uy="")
check("单位没给全退 2", c == 2 and "单位没给全" in o, f"rc={c}\n{o}")
c, o = r(prev_ratio="")
check("前一条比例没给退 2", c == 2 and "没给前一条比例" in o, f"rc={c}\n{o}")
c, o = r(prev_aux_v="")
check("前一条 Done 速度没给退 2", c == 2, f"rc={c}\n{o}")
c, o = r(other_group="")
check("同轴另一轴组没说退 2", c == 2 and "在不在另一个轴组" in o,
      f"rc={c}\n{o}")
c, o = r(group="", aux="", path="", uy="", prev_ratio="", prev_aux_v="",
         other_group="")
check("多处缺时盲区条数对得上", c == 2 and "盲区 4 条" in o, f"rc={c}\n{o}")
c, o = r()
check("干净行不出现盲区标题", "条（不是通过）" not in o, o)

# ---------------------------------------------------------------- 13. calc
print("--- 13. calc ---")
c, o = call("calc", "--la1", "20", "--l1", "100", "--la2", "30", "--l2",
            "100", "--v1", "50", "--v2", "60")
check("calc 退 0", c == 0, f"rc={c}\n{o}")
check("calc 算出 r1 = 0.2", "r1 = La1/L1 = 20/100 = 0.2" in o, o)
check("calc 算出 r2 = 0.3", "r2 = La2/L2 = 30/100 = 0.3" in o, o)
check("calc 的 V1×r1 是 10", "10" in o, o)
check("calc 的 V2×r2 是 18", "18" in o, o)
check("calc 的过渡段是 28", "28" in o, o)
check("calc 提示 r1 与 r2 不同", "r1 与 r2 不同" in o, o)
check("calc 提到脚注 1", "官方脚注 1" in o, o)
c, o = call("calc", "--la1", "20", "--l1", "100", "--la2", "40", "--l2",
            "200")
check("比例相同时说相同", "r1 与 r2 相同" in o, o)
c, o = call("calc", "--la1", "20", "--l1", "0")
check("轨迹长度 0 时比例无定义", "无定义" in o, o)
check("轨迹长度 0 时说明是仅辅助轴", "仅辅助轴运动" in o, o)
c, o = call("calc")
check("calc 什么都不给退 3", c == 3, f"rc={c}")
c, o = call("calc", "--la1", "abc", "--l1", "100")
check("calc 非数字退 3", c == 3, f"rc={c}")
c, o = call("calc", "--la1", "20")
check("calc 只给 la1 也算得出来（r 无定义）", c == 0, f"rc={c}\n{o}")
c, o = call("calc", "--la1", "-5", "--l1", "50")
check("calc 支持负数位移", "-0.1" in o, o)
check("calc 结尾说明 La2/La 按原文抄",
      "本包按原文抄，不替它改成 L2" in o, o)

# ---------------------------------------------------------------- 14. mode
print("--- 14. mode ---")
c, o = call("mode", "--buffer", "Buffered")
check("mode Buffered 退 0", c == 0, f"rc={c}")
check("mode Buffered 说 FB1 Done 那一刻有风险",
      "风险在 FB1 的 Done 那一刻" in o, o)
c, o = call("mode", "--buffer", "Aborting")
check("mode Aborting 说先减速到 0", "减速停插补至速度为 0" in o, o)
check("mode Aborting 说代价是经过 0", "代价是中间必然经过 0" in o, o)
c, o = call("mode", "--buffer", "BlendingLow")
check("mode BlendingLow 引「等效于缓冲模式，Vaux = V2」",
      "等效于缓冲模式，Vaux = V2" in o, o)
check("mode BlendingLow 说三列意思不同", "三列下的意思不同" in o, o)
c, o = call("mode", "--buffer", "BlendingHigh")
check("mode BlendingHigh 说从 V1×(La1/L1) 变速到 V2",
      "从 V1×(La1/L1) 变速到 V2" in o, o)
c, o = call("mode", "--trans", "TMStartVelocity")
check("mode TMStartVelocity 给出叠加公式",
      "V1×(La1/L1) + V2×(La2/L2)" in o, o)
check("mode TMStartVelocity 说仅辅助轴那列多个 V1",
      "多了一个不带比例的 V1" in o, o)
check("mode TMStartVelocity 说 TMResetAbort 一致",
      "TMResetAbort 在轨迹过渡过程中与 TMStartVelocity 行为一致" in o, o)
c, o = call("mode", "--trans", "TMResetAbort")
check("mode TMResetAbort 走同一张表", "TMStartVelocity / TMResetAbort" in o, o)
c, o = call("mode")
check("mode 什么都不给退 3", c == 3, f"rc={c}")
c, o = call("mode", "--buffer", "9")
check("mode BufferMode 认不出退 3", c == 3, f"rc={c}")
c, o = call("mode", "--trans", "TMX")
check("mode TransitionMode 认不出退 3", c == 3, f"rc={c}")
c, o = call("mode", "--buffer", "5")
check("mode 编号 5 认得出是 BlendingHigh", "BlendingHigh" in o, o)

# ---------------------------------------------------------------- 15. demo
print("--- 15. demo ---")
c, o = call("demo")
check("demo 退 0", c == 0, f"rc={c}")
lines = [l for l in o.strip().splitlines() if l.strip()]
check("demo 是 21 行（表头 + 20）", len(lines) == 21, str(len(lines)))
check("demo 表头 16 列", len(lines[0].split(",")) == 16, lines[0])
c2, o2 = run(o)
check("demo 二十行覆盖 AX0 到 AX7",
      codes(o2) == {"AX0", "AX1", "AX2", "AX3", "AX4", "AX5", "AX6", "AX7"},
      str(codes(o2)))
check("demo 退 1", c2 == 1, f"rc={c2}")
check("demo 一览里没有 None", re.search(r"(?<![A-Za-z])None", o2) is None, o2)
check("demo 有盲区", "盲区" in o2, o2)
check("demo 的一览列出 20 段", "20 段" in o2, o2)

# ---------------------------------------------------------------- 16. 读表
print("--- 16. 读表 ---")
c, o = run(table(row(**BASE)), enc="gbk")
check("GBK 表也读得出来", c == 0, f"rc={c}\n{o}")
c, o = run("")
check("空文件退 3", c == 3, f"rc={c}")
c, o = run("\n\n\n")
check("只有空行退 3", c == 3, f"rc={c}")
c, o = run("段号,轴组类型\n1,IRT轴组\n")
check("表头缺列退 3", c == 3, f"rc={c}\n{o}")
c, o = run("指令\nMC_MoveLinearAbsolute\n")
check("缺段号说清缺什么", "表头缺列" in o and "段号" in o, o)
c, o = run("段号,指令\n")
check("只有表头退 3", c == 3, f"rc={c}")
c, o = run("段号,指令\n\n1,MC_MoveLinearAbsolute\n\n")
check("前后空行不影响", c != 3, f"rc={c}\n{o}")
alias_cols = ["段", "FB", "轴组", "插补轴数", "单位X", "单位Y", "单位Z",
              "辅助轴单位", "Array[3]", "轨迹长度", "BufferMode",
              "TransitionMode", "前一条比例", "前一条Done时辅助轴速度",
              "本条起始轴组速度", "同轴另一轴组"]
alias_vals = ["1", "MC_MoveLinearAbsolute", "IRT", "3", "mm", "mm", "mm",
              "度", "20", "100", "Buffered", "TMNone", "0.2", "0", "0", "否"]
c, o = run("\n".join([",".join(alias_cols), ",".join(alias_vals)]) + "\n")
check("列名别名都认", c == 0 and codes(o) == set(), f"rc={c}\n{o}")
c, o = run(table(row(**dict(BASE, seg=""))))
check("段号留空用行号", c == 0 and "第 1 行" not in o, f"rc={c}\n{o}")

# ---------------------------------------------------------------- 17. json
print("--- 17. json ---")
c, o = run(table(row(**dict(BASE, other_group="是"))), "--json")
d = json.loads(o)
check("json 有 rows", d["rows"] == 1, str(d))
check("json 的 findings 有一条", len(d["findings"]) == 1, str(d))
check("json 的码是 AX3", d["findings"][0]["code"] == "AX3", str(d))
check("json 的 severity 是 ERROR", d["findings"][0]["severity"] == "ERROR")
check("json 带 boundary", isinstance(d["boundary"], list)
      and len(d["boundary"]) >= 8)
check("json 带 blind", "blind" in d)
c, o = run(table(row(**BASE)), "--json")
check("json 干净时 findings 为空", json.loads(o)["findings"] == [], o)

# ---------------------------------------------------------------- 18. map
print("--- 18. map ---")
c, o = call("map")
check("map 退 0", c == 0, f"rc={c}")
check("map 标题", "辅助轴（Array[3]）总账" in o, o[:200])
check("map 引支持范围原句",
      "仅 PROFINET IRT 轴组和虚轴轴组支持辅助轴" in o, o)
check("map 说 PTO 轴组不支持", "传统的 PTO" in o and "不支持辅助轴" in o, o)
check("map 说 Array[0..2] 是 X/Y/Z", "Array[0..2]" in o, o)
check("map 说 Array[3] 专门分配给辅助轴",
      "专门分配给辅助轴" in o.replace(" 辅助轴", "辅助轴"), o)
check("map 有对比表「是否参与轨迹规划」", "是否参与轨迹规划" in o, o)
check("map 有「是否可同时在多个轴组使能」", "是否可同时在多个轴组使能" in o, o)
check("map 有 Buffered 那一行", "FB1 期间按 r1 等比例插补" in o, o)
check("map 有 Aborting 那一行", "先按 r1 减速到 0" in o, o)
check("map 有 TMStartVelocity 公式",
      "V1×(La1/L1) + V2×(La2/L2)" in o, o)
check("map 有「三列」的提醒", "分三列" in o, o)
check("map 有三个脚注", "三个脚注" in o, o)
check("map 里没有 markdown 粗体", "**" not in o, o)
check("map 指向 group_blend 工具", "g2_group_blend_check.py" in o, o)
check("map 指向 motion_combo 工具", "g2_motion_combo_check.py" in o, o)
check("map 指向 motion_res 工具", "g2_motion_res_check.py" in o, o)
check("map 指向 arc_geom 工具", "g2_arc_geom_check.py" in o, o)
check("map 指向 sync 工具", "g2_sync_check.py" in o, o)
check("map 说这一页没写固件版本", "没写固件版本" in o, o)
# v5.182.0：这一条原来是 `check("map 与 --map 一起出", True)`——恒真，什么都没验。
# `--map` 是 `check` 上的开关（先印总账再核对），所以要比的是「同一份 CSV 带不带 --map，
# 输出里同时有总账标题和核对结论」。
_demo_csv = Path(tempfile.mkdtemp()) / "aux.csv"
_demo_csv.write_text(call("demo")[1], encoding="utf-8")
_c_plain, _o_plain = call("check", str(_demo_csv))
_c_map, _o_map = call("check", str(_demo_csv), "--map")
check("`--map` 与 `map` 子命令印同一份总账",
      "辅助轴（Array[3]）总账" in _o_map and "辅助轴（Array[3]）总账" not in _o_plain,
      f"带 --map 有总账={('辅助轴（Array[3]）总账' in _o_map)} / "
      f"不带时也有={('辅助轴（Array[3]）总账' in _o_plain)}")
check("`--map` 之后核对照样跑（退出码与不带时一致）", _c_map == _c_plain,
      f"{_c_map} vs {_c_plain}")

# ---------------------------------------------------------------- 19. 文档
print("--- 19. 文档 ---")
check("文档有支持范围原句",
      "仅 PROFINET IRT 轴组和虚轴轴组支持辅助轴" in DOC, "")
check("文档有 Array[3] 映射原句", "Array[3]：专门分配给 辅助轴" in DOC, "")
check("文档有单位原句", "X、Y、Z 插补轴的工程单位必须一致" in DOC, "")
check("文档有「不参与空间轨迹合成」", "不参与空间轨迹合成" in DOC, "")
check("文档有「严格等比例随动」", "严格等比例随动" in DOC, "")
check("文档有「独立规划加减速并运行」", "独立规划加减速并运行" in DOC, "")
check("文档有脚注 1 原句",
      "因辅助轴位移比例变化可能导致辅助轴速度突变" in DOC, "")
check("文档有脚注 2 原句", "伺服会强制将辅助轴速度置 0" in DOC, "")
check("文档有脚注 3 原句",
      "辅助轴开始运动时，轴组速度不为 0" in DOC, "")
check("文档有「V1 + V2×(La2/L2)」这一列", "V1 + V2×(La2/L2)" in DOC, "")
check("文档说明 La2/La 按原文抄", "不替它改成 `L2`" in DOC, "")
check("文档说 BlendingHigh 编号 5 与 10 不一致",
      "编号官方两页写 5 与 10" in DOC, "")
check("文档有八个码的表", "| AX0 |" in DOC and "| AX7 |" in DOC, "")
check("文档里 AX4-AX7 标 WARN",
      "| AX4 | WARN |" in DOC and "| AX7 | WARN |" in DOC, "")
check("文档说轨迹长度填 0 是仅辅助轴",
      "轨迹长度填 0" in DOC, "")
check("文档说留空落盲区", "留空落盲区" in DOC or "留空 = 没说" in DOC, "")
check("文档有编号 5655", "5655" in DOC, "")
check("文档有十二个小节", DOC.count("\n## ") == 12, str(DOC.count("\n## ")))

# ---------------------------------------------------------------- 20. 卫生
print("--- 20. 卫生 ---")
check("源码不读 .smart", ".smart" not in SRC, "")
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC, "")
check("源码没有 socket", "socket" not in SRC, "")
check("源码没有 serial", "serial" not in SRC, "")
check("源码没有 TODO", "TODO" not in SRC, "")
check("源码不 import subprocess", "subprocess" not in SRC, "")

# ---------------------------------------------------------------- 21. 码表
print("--- 21. 码表与文档一致 ---")
for code in ax.CHECK_CODES:
    check(f"文档里有 {code} 这一行", f"| {code} |" in DOC, code)
check("CHECK_CODES 是 8 个", len(ax.CHECK_CODES) == 8, str(ax.CHECK_CODES))
check("文档里的码与常量一一对应",
      all(f"| {c} |" in DOC for c in ax.CHECK_CODES), "")
check("没有 AX8", "| AX8 |" not in DOC, "")

# ---------------------------------------------------------------- 22. 边界
print("--- 22. 边界 ---")
check("BOUNDARY 有九条", len(ax.BOUNDARY) == 9, str(len(ax.BOUNDARY)))
check("BOUNDARY 里不出现裸「盲区」",
      all("盲区" not in b for b in ax.BOUNDARY), str(ax.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in ax.BOUNDARY), "")
c, o = r()
check("干净行也打印边界", "边界（永远成立，不算盲区）" in o, o)
check("边界里点名 group_blend",
      any("g2_group_blend_check.py" in b for b in ax.BOUNDARY), "")
check("边界里点名 arc_geom",
      any("g2_arc_geom_check.py" in b for b in ax.BOUNDARY), "")

# ---------------------------------------------------------------- 23. 短路
print("--- 23. 辅助轴没参与时的短路 ---")
c, o = r(aux="0", prev_ratio="0.5", prev_aux_v="12", start_v="40")
check("辅助轴位移 0 时 AX4/AX5/AX7 都不报", codes(o) == set(), o)
c, o = r(aux="")
check("辅助轴位移留空时进盲区而不是报错", c == 2 and "没给辅助轴位移" in o, o)
c, o = r(aux="0", other_group="是")
check("辅助轴位移 0 但同轴两轴组仍报 AX3", "AX3" in codes(o), o)
c, o = r(aux="0", group="PTO轴组")
check("辅助轴位移 0 的 PTO 不报 AX1", "AX1" not in codes(o), o)

# ---------------------------------------------------------------- 汇总
print("")
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
print("（覆盖到的检查码：" + ", ".join(sorted(SEEN)) + "）")
sys.exit(0 if FAIL == 0 else 1)
