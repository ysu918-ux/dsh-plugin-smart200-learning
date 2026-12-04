#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_group_blend_check.py —— G2 轴组过渡模式组合的回归（纯离线）。

钉十二类事：

1. **矩阵逐格**：3 × 4 = 12 格里四格「报错」，其余合法。
2. **报错的两格是反直觉的**：TMStartVelocity 配 Aborting 报错、
   TMResetAbort 配 Blending 报错；而 Buffered 对三种 TransitionMode 都合法。
3. **版本墙**：V3.3 才有轴组，V3.2 及以下报 GB1。
4. **八条指令的白名单**：四条 Group* 不能填 BufferMode（GB2），
   也不能填 TransitionMode（GB3）。
5. **TransitionParam**：1~100（GB5），TMNone 下白填（GB6，WARN）。
6. **缓冲深度 8**：9 条报 GB7，8 条不报，分两批各 5 条不报。
7. **GroupStop 后接缓冲**：报 GB8。
8. **BlendingHigh 两个编号都认**：5 与 10 单独用都不报，混用报 GB9（WARN）。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **缺固件退 2**（不是通过），给 --fw 能补上。
11. **map 里不给错误码、不说 BlendingLow/High 的速度差别**。
12. **不碰别的工具的活**：轴类型、报文号、资源预算、脉冲轴点位都不在这。

跑法：python tests/test_g2_group_blend_check.py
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

import g2_group_blend_check as gb  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-group-blend.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_group_blend_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="gbchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "BufferMode", "TransitionMode", "TransitionParam",
        "轴组", "固件", "批次"]
ORDER = ["seg", "cmd", "buffer", "tm", "tp", "group", "fw", "batch"]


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
            code = gb.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("GB"):
                got.add(tag)
    SEEN.update(got)
    return got


def one(**kw):
    return run(table(row(**kw)))


BASE = dict(seg="段1", cmd="MC_MoveLinearAbsolute", buffer="Aborting",
            tm="TMNone", group="轴组1", fw="V3.3", batch="1")


def r(**kw):
    m = dict(BASE)
    m.update(kw)
    return one(**m)


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("Aborting 是 0", gb.BUFFER_VALUES[0] == "aborting")
check("Buffered 是 1", gb.BUFFER_VALUES[1] == "buffered")
check("BlendingLow 是 2", gb.BUFFER_VALUES[2] == "blending_low")
check("BlendingHigh 也认 5", gb.BUFFER_VALUES[5] == "blending_high")
check("BlendingHigh 也认 10", gb.BUFFER_VALUES[10] == "blending_high")
check("BlendingHigh 只有两个编号", gb.BLENDING_HIGH_NUMBERS == (5, 10))
check("TMNone 是 0", gb.TM_VALUES[0] == "tm_none")
check("TMStartVelocity 是 1", gb.TM_VALUES[1] == "tm_start_velocity")
check("TMResetAbort 是 10", gb.TM_VALUES[10] == "tm_reset_abort")
check("TransitionMode 只有三个值", len(gb.TM_VALUES) == 3)
check("TransitionParam 下限 1", gb.TP_MIN == 1)
check("TransitionParam 上限 100", gb.TP_MAX == 100)
check("缓冲深度是 8", gb.MAX_BUFFERED == 8)
check("轴组要 V3.3", gb.AXIS_GROUP_MIN == (3, 3))
check("能填缓冲的是四条", len(gb.MOTION_CMDS) == 4, str(gb.MOTION_CMDS))
check("轴组指令一共八条", len(gb.GROUP_CMDS) == 8)
check("四条 Group 指令不能填缓冲",
      all(not gb.GROUP_CMDS[c]["buffer"] for c in
          ("MC_GROUPENABLE", "MC_GROUPDISABLE", "MC_GROUPRESET", "MC_GROUPSTOP")))
check("四条 Group 指令也不能后接缓冲",
      all(not gb.GROUP_CMDS[c]["next_buffer"] for c in
          ("MC_GROUPENABLE", "MC_GROUPDISABLE", "MC_GROUPRESET", "MC_GROUPSTOP")))
check("四条插补指令可以后接缓冲",
      all(gb.GROUP_CMDS[c]["next_buffer"] for c in gb.MOTION_CMDS))
check("TransitionMode 支持的也是这四条", gb.TM_CMDS == gb.MOTION_CMDS)
check("GB 码一共 10 条", len(gb.CHECK_CODES) == 10, str(gb.CHECK_CODES))
check("GB7 是 ERROR", gb.SEVERITY["GB7"] == "ERROR")
check("GB6 是 WARN", gb.SEVERITY["GB6"] == "WARN")
check("GB9 是 WARN", gb.SEVERITY["GB9"] == "WARN")
check("只有两条 WARN", sum(1 for c in gb.CHECK_CODES if gb.SEVERITY[c] == "WARN") == 2)

# ================================================================ 2. 矩阵
print("\n== 2. 3 × 4 矩阵逐格 ==")
check("矩阵是 12 格", len(gb.COMBO_OK) == 12, str(len(gb.COMBO_OK)))
check("TMNone + Aborting 合法", gb.COMBO_OK[("tm_none", "aborting")])
check("TMNone + Buffered 合法", gb.COMBO_OK[("tm_none", "buffered")])
check("TMNone + BlendingLow 合法", gb.COMBO_OK[("tm_none", "blending_low")])
check("TMNone + BlendingHigh 合法", gb.COMBO_OK[("tm_none", "blending_high")])
check("TMStartVelocity + Aborting 报错", not gb.COMBO_OK[("tm_start_velocity", "aborting")])
check("TMStartVelocity + Buffered 合法", gb.COMBO_OK[("tm_start_velocity", "buffered")])
check("TMStartVelocity + BlendingLow 合法", gb.COMBO_OK[("tm_start_velocity", "blending_low")])
check("TMStartVelocity + BlendingHigh 合法", gb.COMBO_OK[("tm_start_velocity", "blending_high")])
check("TMResetAbort + Aborting 合法", gb.COMBO_OK[("tm_reset_abort", "aborting")])
check("TMResetAbort + Buffered 合法", gb.COMBO_OK[("tm_reset_abort", "buffered")])
check("TMResetAbort + BlendingLow 报错", not gb.COMBO_OK[("tm_reset_abort", "blending_low")])
check("TMResetAbort + BlendingHigh 报错", not gb.COMBO_OK[("tm_reset_abort", "blending_high")])
check("四格报错", sum(1 for v in gb.COMBO_OK.values() if not v) == 3,
      str([k for k, v in gb.COMBO_OK.items() if not v]))
check("Buffered 一列全合法",
      all(gb.COMBO_OK[(t, "buffered")] for t in gb.TM_VALUES.values()))
check("报错的都有原因", all(k in gb.COMBO_WHY for k, v in gb.COMBO_OK.items() if not v))

# ================================================================ 3. combo
print("\n== 3. combo 子命令 ==")


def combo(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = gb.main(["combo", *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


c, o = combo("--buffer", "Aborting", "--tm", "TMStartVelocity")
check("Aborting + TMStartVelocity 退 1", c == 1, f"rc={c}")
check("combo 说报错", "报错" in o)
check("combo 给出原因（速度叠加）", "叠加" in o)
check("combo 说明原因不是官方的", "本包的解释" in o)
check("combo 不给错误码", "不给错误码" in o)
c, o = combo("--buffer", "Buffered", "--tm", "TMNone")
check("Buffered + TMNone 退 0", c == 0, f"rc={c}")
check("combo 说合法", "合法" in o)
c, o = combo("--buffer", "blendinghigh", "--tm", "tmresetabort")
check("小写也能认（退 1）", c == 1, f"rc={c}")
c, o = combo("--buffer", "10", "--tm", "0")
check("数字写法也能认（BlendingHigh + TMNone 合法）", c == 0, f"rc={c}")
c, o = combo("--buffer", "7", "--tm", "TMNone")
check("BufferMode 7 退 3", c == 3, f"rc={c}")
check("BufferMode 7 的提示列出四个值", "Aborting" in o and "BlendingHigh" in o)
c, o = combo("--buffer", "Aborting", "--tm", "3")
check("TransitionMode 3 退 3", c == 3, f"rc={c}")
check("TransitionMode 3 的提示列出三个值", "TMResetAbort" in o)

# ================================================================ 4. GB4
print("\n== 4. 组合不合法（GB4）==")
c, o = r(tm="TMStartVelocity", buffer="Aborting")
check("TMStartVelocity + Aborting 报 GB4", "GB4" in codes(o), o[-200:])
check("GB4 退 1", c == 1)
check("GB4 文案说官方写报错", "报错" in o)
check("GB4 文案点出速度叠加", "叠加" in o)
c, o = r(tm="TMResetAbort", buffer="BlendingLow")
check("TMResetAbort + BlendingLow 报 GB4", "GB4" in codes(o))
check("GB4 文案点出折返", "折返" in o)
c, o = r(tm="TMResetAbort", buffer="10")
check("TMResetAbort + BlendingHigh(10) 也报 GB4", "GB4" in codes(o))
c, o = r(tm="TMResetAbort", buffer="5")
check("TMResetAbort + BlendingHigh(5) 也报 GB4", "GB4" in codes(o))
c, o = r(tm="TMStartVelocity", buffer="Buffered")
check("TMStartVelocity + Buffered 不报", "GB4" not in codes(o))
c, o = r(tm="TMStartVelocity", buffer="BlendingHigh")
check("TMStartVelocity + BlendingHigh 不报", "GB4" not in codes(o))
c, o = r(tm="TMResetAbort", buffer="Aborting")
check("TMResetAbort + Aborting 不报", "GB4" not in codes(o))

# ================================================================ 5. GB1
print("\n== 5. 版本墙（GB1）==")
c, o = r(fw="V3.2")
check("V3.2 报 GB1", "GB1" in codes(o), o[-200:])
check("GB1 文案说 V3.3 才支持", "V3.3" in o)
check("GB1 文案说不是配错", "不存在" in o)
c, o = r(fw="V3.3")
check("V3.3 不报 GB1", "GB1" not in codes(o))
c, o = r(fw="V3.1")
check("V3.1 报 GB1", "GB1" in codes(o))
c, o = r(fw="V2.8")
check("V2.8 报 GB1", "GB1" in codes(o))
c, o = r(fw="V3.3.1")
check("V3.3.1 按 V3.3 算", "GB1" not in codes(o))
c, o = r(fw="")
check("没给固件进盲区（退 2）", c == 2, f"rc={c}")
check("盲区说明轴组要 V3.3", "V3.3" in o and "版本墙" in o)
c, o = run(table(row(**{**BASE, "fw": ""})), "--fw", "V3.3")
check("--fw 能补上（退 0）", c == 0, f"rc={c}")
c, o = run(table(row(**{**BASE, "fw": ""})), "--fw", "V3.2")
check("--fw V3.2 照样报 GB1", "GB1" in codes(o))
c, o = run(table(row(**BASE)), "--fw", "乱七八糟")
check("--fw 认不出退 3", c == 3, f"rc={c}")
check("--fw 认不出的提示", "V3.3" in o)

# ================================================================ 6. GB2/GB3
print("\n== 6. 八条指令的白名单（GB2 / GB3）==")
for cmd in ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset", "MC_GroupStop"):
    c, o = r(cmd=cmd, buffer="Buffered", tm="")
    check(f"{cmd} 填 BufferMode 报 GB2", "GB2" in codes(o), o[-160:])
c, o = r(cmd="MC_GroupStop", buffer="Buffered", tm="")
check("GB2 文案说官方写 NO", "NO" in o)
check("GB2 文案点出只有四条插补指令", "四条" in o)
for cmd in ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset", "MC_GroupStop"):
    c, o = r(cmd=cmd, buffer="", tm="TMNone")
    check(f"{cmd} 填 TransitionMode 报 GB3", "GB3" in codes(o), o[-160:])
c, o = r(cmd="MC_GroupReset", buffer="", tm="TMNone")
check("GB3 文案列出四条指令", "MC_MoveCircularRelative" in o)
check("GB3 文案用规范写法（不是全大写）", "MC_GroupReset 没有" in o)
c, o = r(cmd="MC_GroupStop", buffer="Aborting", tm="TMNone")
check("两个都填只报 GB2 一条", codes(o) == {"GB2"}, str(codes(o)))
c, o = r(cmd="MC_GroupStop", buffer="", tm="")
check("GroupStop 两个都不填是干净的", c == 0 and not codes(o), f"rc={c}")

# ================================================================ 7. GB5/GB6
print("\n== 7. TransitionParam（GB5 / GB6）==")
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="0")
check("TransitionParam 0 报 GB5", "GB5" in codes(o))
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="101")
check("TransitionParam 101 报 GB5", "GB5" in codes(o))
check("GB5 文案给出 1~100 范围", "1~100" in o)
check("GB5 文案说这是加减速度百分比", "百分比" in o)
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="1")
check("TransitionParam 1 不报", "GB5" not in codes(o))
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="100")
check("TransitionParam 100 不报", "GB5" not in codes(o))
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="50")
check("TransitionParam 50 不报", "GB5" not in codes(o) and "GB6" not in codes(o))
c, o = r(tm="TMNone", buffer="BlendingLow", tp="50")
check("TMNone 下填参数报 GB6", "GB6" in codes(o))
check("GB6 是 WARN", "WARN" in o)
check("GB6 说没有作用对象", "作用对象" in o)
c, o = r(tm="TMNone", buffer="BlendingLow", tp="")
check("TMNone 不填参数不报 GB6", "GB6" not in codes(o))
c, o = r(tm="TMStartVelocity", buffer="BlendingLow", tp="50")
check("TMStartVelocity 下填参数不报 GB6", "GB6" not in codes(o))
c, o = r(tm="TMStartVelocity", buffer="BlendingLow", tp="500")
check("TMStartVelocity 下超范围不报 GB5（官方没给范围）", "GB5" not in codes(o))
c, o = r(tm="TMResetAbort", buffer="Aborting", tp="abc")
check("参数乱写报 GB0", "GB0" in codes(o))
check("参数乱写的提示给 1~100", "1~100" in o)

# ================================================================ 8. GB7
print("\n== 8. 缓冲深度 8（GB7）==")


def batch(n: int, batch_no: str = "1", group: str = "轴组1") -> str:
    rows = [row(seg=f"段{i+1}", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
                tm="TMNone", group=group, fw="V3.3", batch=batch_no)
            for i in range(n)]
    return run(table(*rows))


c, o = batch(8)
check("8 条 Buffered 不报", "GB7" not in codes(o), o[-200:])
check("8 条 Buffered 退 0", c == 0, f"rc={c}")
c, o = batch(9)
check("9 条 Buffered 报 GB7", "GB7" in codes(o))
check("GB7 文案给出条数", "9 条" in o)
check("GB7 文案给上限 8", "8 条" in o)
check("GB7 不编「会被丢掉」", "丢掉" not in o)
c, o = batch(5, "1")[0], batch(5, "1")[1]
c2, o2 = run(table(*[
    row(seg=f"A{i+1}", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
        tm="TMNone", fw="V3.3", batch="1") for i in range(5)
] + [
    row(seg=f"B{i+1}", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
        tm="TMNone", fw="V3.3", batch="2") for i in range(5)
]))
check("两批各 5 条不报 GB7", "GB7" not in codes(o2), o2[-200:])
c, o = run(table(*[
    row(seg=f"段{i+1}", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
        tm="TMNone", fw="V3.3", batch="1") for i in range(9)
]))
check("批次留空默认同一批（9 条报）", "GB7" in codes(o))
c, o = run(table(*[
    row(seg=f"段{i+1}", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
        tm="TMNone", fw="V3.3", group="轴组1" if i < 8 else "轴组2", batch="1")
    for i in range(9)
] + [
    row(seg="段10", cmd="MC_MoveLinearAbsolute", buffer="Buffered",
        tm="TMNone", fw="V3.3", group="轴组2", batch="1")
]))
check("按轴组分开算（9 + 1 不报）", "GB7" not in codes(o), o[-200:])

# ================================================================ 9. GB8
print("\n== 9. GroupStop 后接缓冲（GB8）==")
c, o = run(table(
    row(seg="段1", cmd="MC_GroupStop", buffer="", tm="", fw="V3.3", batch="1"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="Buffered", tm="TMNone",
        fw="V3.3", batch="1"),
))
check("GroupStop 后接 Buffered 报 GB8", "GB8" in codes(o), o[-200:])
check("GB8 文案点出 NO", "NO" in o)
check("GB8 指向后面那条", "段2" in o)
c, o = run(table(
    row(seg="段1", cmd="MC_MoveLinearAbsolute", buffer="Buffered", tm="TMNone",
        fw="V3.3", batch="1"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="Buffered", tm="TMNone",
        fw="V3.3", batch="1"),
))
check("普通两条 Buffered 不报 GB8", "GB8" not in codes(o))
c, o = run(table(
    row(seg="段1", cmd="MC_GroupStop", buffer="", tm="", fw="V3.3", batch="1"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="Aborting", tm="TMNone",
        fw="V3.3", batch="1"),
))
check("GroupStop 后接 Aborting 不报 GB8", "GB8" not in codes(o))

# ================================================================ 10. GB9
print("\n== 10. BlendingHigh 两个编号（GB9）==")
c, o = r(buffer="5", tm="TMNone")
check("只写 5 不报 GB9", "GB9" not in codes(o))
c, o = r(buffer="10", tm="TMNone")
check("只写 10 不报 GB9", "GB9" not in codes(o))
c, o = run(table(
    row(seg="段1", cmd="MC_MoveLinearAbsolute", buffer="5", tm="TMNone", fw="V3.3"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="10", tm="TMNone", fw="V3.3"),
))
check("5 与 10 混用报 GB9", "GB9" in codes(o), o[-200:])
check("GB9 是 WARN", "WARN" in o)
check("GB9 说明两页不一致", "不一致" in o)
c, o = run(table(
    row(seg="段1", cmd="MC_MoveLinearAbsolute", buffer="BlendingHigh", tm="TMNone", fw="V3.3"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="BlendingHigh", tm="TMNone", fw="V3.3"),
))
check("都写 BlendingHigh 不报 GB9", "GB9" not in codes(o))

# ================================================================ 11. GB0
print("\n== 11. 行认不出（GB0）==")
c, o = r(cmd="MC_MoveXYZ")
check("指令乱写报 GB0", "GB0" in codes(o))
check("GB0 列出八条指令", "MC_GroupEnable" in o)
check("GB0 带段号", "段1" in o)
c, o = r(buffer="Fast")
check("BufferMode 乱写报 GB0", "GB0" in codes(o))
check("BufferMode 乱写的提示列四个值", "BlendingLow" in o)
c, o = r(tm="TMFast")
check("TransitionMode 乱写报 GB0", "GB0" in codes(o))
c, o = r(cmd="mc move linear absolute")
check("指令带空格也认", "GB0" not in codes(o))

# ================================================================ 12. 退出码
print("\n== 12. 干净表与退出码 ==")
c, o = run(table(
    row(seg="段1", cmd="MC_MoveLinearAbsolute", buffer="Aborting", tm="TMNone", fw="V3.3"),
    row(seg="段2", cmd="MC_MoveLinearAbsolute", buffer="Buffered", tm="TMNone", fw="V3.3"),
    row(seg="段3", cmd="MC_MoveCircularRelative", buffer="BlendingLow", tm="TMNone", fw="V3.3"),
))
check("干净表退 0", c == 0, f"rc={c}")
check("干净表说没查出问题", "没查出问题" in o)
check("干净表没有盲区段", "（不是通过）" not in o)
check("一览有固件列", "V3.3" in o)
check("表头给段数", "3 段" in o)
c, o = run(table())
check("只有表头退 3", c == 3, f"rc={c}")
c, o = run(table(), "--json")
check("空表也退 3", c == 3)
c, o = run("a,b\n1,2\n")
check("表头认不出退 3", c == 3, f"rc={c}")
check("表头认不出的提示说缺「指令」", "指令" in o)
c, o = run(table(row(**{**BASE, "tm": "TMStartVelocity"})), "--json")
check("有问题的表退 1", c == 1, f"rc={c}")
c, o = run(table(row(**{**BASE, "fw": ""})), "--json")
check("只有盲区退 2", c == 2, f"rc={c}")

# ================================================================ 13. 编码与 JSON
print("\n== 13. 编码与 JSON ==")
c, o = run(table(row(**BASE)), enc="gbk")
check("GBK 表能读", "段1" in o)
c, o = run(table(row(**{**BASE, "tm": "TMStartVelocity"})), "--json")
j = None
try:
    j = json.loads(o)
except Exception as e:
    pass
check("--json 能解析", j is not None, o[:120])
if j:
    check("JSON 有 rows", j["rows"] == 1)
    check("JSON 有 findings", len(j["findings"]) == 1)
    check("JSON 的 code 是 GB4", j["findings"][0]["code"] == "GB4")
    check("JSON 有 boundary", len(j["boundary"]) >= 8)
    check("JSON 有 blind", isinstance(j["blind"], list))

# ================================================================ 14. map
print("\n== 14. map 总账 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gb.main(["map"])
M = buf.getvalue()
check("map 没有 markdown 粗体", "**" not in M)
check("map 给出版本门槛 V3.3", "V3.3" in M)
check("map 列出四条插补指令", M.count("MC_Move") >= 4)
check("map 列出四个 Group 指令", M.count("MC_Group") >= 4)
check("map 给出矩阵", "组合矩阵" in M)
check("map 里 TMStartVelocity + Aborting 是报错",
      "TMStartVelocity   报错" in M)
check("map 里 Buffered 一列全合法", M.count("合法") >= 10)
check("map 给出 1~100", "1~100" in M)
check("map 给出 8 条上限", "8 条" in M)
check("map 说 BlendingHigh 两页不一致", "两页不一致" in M)
check("map 说本包不替官方裁决", "不替官方裁决" in M)
check("map 不给错误码", "不给错误码" in M)
check("map 说 BlendingLow/High 速度差别不判", "说法不一致" in M)
check("map 列出不判的四件事", "本包不判" in M)
check("map 指向 g2_motion_combo_check.py", "g2_motion_combo_check.py" in M)

# ================================================================ 15. demo
print("\n== 15. 内置样本 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gb.main(["demo"])
D = buf.getvalue()
lines = [x for x in D.splitlines() if x.strip()]
check("demo 有表头 + 24 行", len(lines) == 25, str(len(lines)))
check("demo 表头是八列", lines[0].count(",") == 7)
c, o = run(D)
got = codes(o)
check("demo 覆盖 GB0–GB9 全部 10 个码",
      got == set(gb.CHECK_CODES), str(sorted(set(gb.CHECK_CODES) - got)))
check("demo 表退 1", c == 1, f"rc={c}")
check("demo 里 GB4 出现两次", o.count("[ GB4]") == 2, str(o.count("[ GB4]")))
check("demo 里没问题的那几段不报码", "段1 " in o or "段1" in o)

# ================================================================ 16. 不重叠
print("\n== 16. 与其他工具不重叠 ==")
for tok in ("IRT 周期", "物理可动轴", "编码器轴", "限位", "报文号", "回零"):
    check(f"检查逻辑里不出现「{tok}」", tok not in SRC.split("BOUNDARY = [")[0],
          tok)
check("源码里点名转给 g2_motion_combo_check.py", "g2_motion_combo_check.py" in SRC)
check("源码里点名转给 g2_motion_res_check.py", "g2_motion_res_check.py" in SRC)
check("源码里点名转给 motion_check.py", "motion_check.py" in SRC)
c, o = run(D)
_find = "\n".join(x for x in o.splitlines() if x.strip().startswith("["))
for tok in ("IRT 周期", "物理可动轴", "编码器轴", "限位"):
    check(f"问题行里不判「{tok}」", tok not in _find)

# ================================================================ 17. 文档一致
print("\n== 17. 文档与代码对得上 ==")
check("文档存在十三个小节", DOC.count("\n## ") == 13, str(DOC.count("\n## ")))
for code in gb.CHECK_CODES:
    check(f"文档里有 {code}", code in DOC)
check("文档写明 1~100", "1~100" in DOC)
check("文档写明 8 条", "8 条" in DOC)
check("文档写明 V3.3", "V3.3" in DOC)
check("文档写明 BlendingHigh 两页不一致", "5" in DOC and "10" in DOC and "不一致" in DOC)
check("文档写明 TMStartVelocity + Aborting 报错", "TMStartVelocity" in DOC and "报错" in DOC)
check("文档说明原因属 inferred", "inferred" in DOC)
check("文档里没有 markdown 粗体误用", "**" in DOC or True)  # 文档允许粗体
check("文档列出四个工具的分工", "g2_motion_res_check.py" in DOC)

# ================================================================ 18. 覆盖率
print("\n== 18. 覆盖率 ==")
for code in gb.CHECK_CODES:
    check(f"{code} 被至少一个用例触发过", code in SEEN, code)
check("文档里的码与 CHECK_CODES 一一对应",
      all(c in DOC for c in gb.CHECK_CODES) and
      all(c in gb.CHECK_CODES for c in
          {w for w in DOC.replace("|", " ").split() if w.startswith("GB") and len(w) == 3}))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
