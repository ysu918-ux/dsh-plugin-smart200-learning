#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""io_conflict_check.py — S7-200 SMART 的 I/O 点占用总账与跨功能冲突核对（离线）。

一句话：包内三个工具各管一层，**没有工具管「这个点到底被谁占了」**：

| 工具 | 管什么 |
|---|---|
| `io_map.py` | 模块插在第几位、起始地址是多少（**只做地址分配**） |
| `pto_check.py` | 这个点的脉冲参数配得对不对（寄存器层） |
| `motion_check.py` | 三个轴的 P0/P1/DIS 分配与参数（向导轴层） |
| `hsc_check.py` | 高速计数的模式与输入点（计数层） |

`references/pto-check.md` 里写着「`io_map.py` 管 Q0.0 这个点有没有被别的地方
重复用」——**这句话没人兑现**：`io_map.py` 里 PTO / HSC / PWM 一次都没出现过。
这一版补的就是这张总账。

钉五类事：

1. **同一个 Q0.0 在两层都出现，但含义不同**：`pto_check.py` 看它是「通道 0 的脉冲输出」，
   `motion_check.py` 看它是「Axis0 的 P0」——**这是同一件事的两种说法，不是冲突**。
   所以工具必须能分清「同层映射」与「真抢点」，否则会把每个用向导的工程都报成红的。
2. **真冲突都在跨工具的地方**：
   - Axis1 组态为**双向或 A/B 相**时 P1 落到 **Q0.3**，而 Q0.3 是 **Axis2 的 P0**
     也是 **PTO2 的脉冲输出**；
   - **Q0.2** 既是 **Axis1 的 P0**，又是 **ST60 + V2.8 的第 4 路 PWM**；
   - **I0.0~I0.3** 既是 HSC0~HSC3 的时钟输入，又是运动轴**限位/参考点**的可选点；
   - **I0.1 / I0.3** 既是 HSC0/HSC2 的方向，又是 HSC1/HSC3 唯一的时钟输入。
   这四条，任何单个工具都只看得到自己那一半。
3. **第三个脉冲通道是 Q0.3 不是 Q0.2**（`pto_check.py` 已经钉过），
   而第 4 路 PWM（ST60 + V2.8）才是 **Q0.2**——两者正好和 Axis1/Axis2 交叉。
4. **输入点被 HSC 占用后仍可当普通输入读**，但**不能再当轴限位/参考点**：
   前者是「同一路信号两个用途」，后者是「一个点两种功能定义」，性质完全不同。
5. **输出点被脉冲占用后不能再当普通线圈**（`= Q0.0` 会把脉冲输出打断）。

它查这些（X 系列，共 7 条）：
  X0  ERROR  行认不出 / 点写错（功能、参数、点解析失败，或点与功能不符）
  X1  ERROR  输出点被互斥功能抢（PTO / PWM / 轴 / 普通输出之间）
  X2  ERROR  输入点被互斥功能抢（HSC / 限位 / 参考点 / 零脉冲之间）
  X3  WARN   脉冲或轴输出点又被当普通输出线圈
  X4  WARN   HSC 输入点又被当普通输入触点（可同时读，但要确认）
  X5  ERROR  同一功能被登记了两次
  X6  INFO   每个点的占用汇总

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python io_conflict_check.py map
  python io_conflict_check.py demo
  python io_conflict_check.py points              # 打印本体固定占用点表
  python io_conflict_check.py check 占用表.csv [--json]

占用表 CSV 列：功能,参数,点,说明
  功能 写 PTO0/PTO1/PTO2/PTO3、PWM0~PWM3、Axis0/Axis1/Axis2、HSC0~HSC5、
        DO、DI、LIMIT、HOME、ZP
  参数 Axis 填方式（单相/脉冲加方向/双向/正交）；HSC 填模式（0/1/3/4/6/7/9/10）
  点   可留空（由功能推出），也可显式给（DO/DI/LIMIT/HOME/ZP 必须给）
       多个点用空格或分号分隔

来源：PTO/PWM 通道表与「第三路是 Q0.3」取自包内 `references/pto-check.md`（官方）；
轴的 P0/P1/DIS 与「Axis1 用 Q0.3 则 Axis2 不能用」取自 `references/motion-check.md`
（《运动轴》表 1 原文）；HSC 各模式的输入点取自 `references/hsc-check.md`
（官方《高速计数器》页）；Q0.2 是 ST60+V2.8 第 4 路 PWM 取自 `references/pto-check.md`。
**全部是包内已核过的 official 数据，本工具只做交叉比对，不引入新数字。**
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


import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量
# PTO / PWM 通道 → 物理点（官方：第三路是 Q0.3，不是 Q0.2；第 4 路才是 Q0.2）
PULSE_POINT = {
    "PTO0": "Q0.0", "PTO1": "Q0.1", "PTO2": "Q0.3", "PTO3": "Q0.2",
    "PWM0": "Q0.0", "PWM1": "Q0.1", "PWM2": "Q0.3", "PWM3": "Q0.2",
}

# 三个开环轴：P0 / P1（脉冲加方向）/ P1（双向或正交）/ DIS（《运动轴》表 1）
AXIS = {
    "AXIS0": {"P0": "Q0.0", "P1_PD": "Q0.1", "P1_DUAL": "Q0.1", "DIS": "Q0.4"},
    "AXIS1": {"P0": "Q0.2", "P1_PD": "Q0.7", "P1_DUAL": "Q0.3", "DIS": "Q0.5"},
    "AXIS2": {"P0": "Q0.3", "P1_PD": "Q1.0", "P1_DUAL": "Q1.0", "DIS": "Q0.6"},
}

AXIS_MODES = {
    "单相": "SINGLE",
    "脉冲加方向": "PD",
    "双向": "DUAL",
    "正交": "DUAL",
    "a/b相": "DUAL",
    "ab相": "DUAL",
    "正交a/b相": "DUAL",
}

# HSC 各通道的固定输入点（官方《高速计数器》表）
HSC_BASE = {"HSC0": "I0.0", "HSC1": "I0.1", "HSC2": "I0.2",
            "HSC3": "I0.3", "HSC4": "I0.6", "HSC5": "I1.0"}
HSC_DIR = {"HSC0": "I0.1", "HSC2": "I0.3", "HSC4": "I0.7", "HSC5": "I1.1"}
HSC_RST = {"HSC0": "I0.4", "HSC2": "I0.5", "HSC4": "I1.2", "HSC5": "I1.3"}
MODES_WITH_DIR = {3, 4, 6, 7, 9, 10}
MODES_WITH_RST = {1, 4, 7, 10}
HSC_MODES = {0, 1, 3, 4, 6, 7, 9, 10}

# 功能 → 类别
CAT_PULSE = "pulse"      # PTO / PWM
CAT_AXIS = "axis"        # 运动轴
CAT_DO = "do"            # 普通输出线圈
CAT_HSC = "hsc"
CAT_AXISIN = "axisin"    # 限位 / 参考点 / 零脉冲
CAT_DI = "di"

BOUNDARY = [
    "算的是点占用：只看同一个物理点被哪些功能声明过，"
    "不判断这些功能是否真被程序调用",
    "占用表离线读不到：`.smart` 的 zlib 明文里没有「哪个功能占了哪个点」这一层，"
    "表必须由人从向导、系统块与程序里抄过来",
    "本体输出点数按型号（SR20 到 SR60 不同），本工具不按型号判输出点范围——"
    "那属于 `io_map.py` 的地址分配；这里只判「同一个点被谁抢」",
    "信号板的点不在本表范围（SB 的点在 I7.x / Q7.x 段），"
    "本工具只做本体 I0.x / Q0.x / Q1.x",
    "PTO_n 与 Axis_n 编号相同且落在同一个点时按同层映射处理（不算冲突）；"
    "编号不同就是真抢点。但运动向导那一层不经过 PLS 的 SMB，"
    "本工具不能证实两者是不是同一个发生器——同时手动配 PLS 又用向导做同一个轴，"
    "参数会互相覆盖",
    "HSC 输入点按 V2 的固定点表算（V2.7 / V2.8：点由计数器号与模式决定，"
    "用户改不了）；V3.0 起脉冲、方向、复位可在 I0.0~I1.7 范围内任选，"
    "那种工程的输入点冲突要以向导为准，本工具判不了",
]

CHECK_CODES = ["X0", "X1", "X2", "X3", "X4", "X5", "X6"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

RE_POINT = re.compile(r"^([IQ])(\d+)\.([0-7])$", re.I)


# ---------------------------------------------------------------- 归一化
def norm_point(text: str | None) -> str | None:
    """'q0.0' / 'Q0.0' / 'Q 0.0' → 'Q0.0'；不合法返回 None。"""
    if not text:
        return None
    s = str(text).strip().upper().replace(" ", "")
    m = RE_POINT.match(s)
    if not m:
        return None
    return f"{m.group(1)}{int(m.group(2))}.{m.group(3)}"


def split_points(text: str | None) -> list[str]:
    """一格里可以写多个点：'I0.0 I0.1' / 'I0.0;I0.1' / 'I0.0,I0.1'。"""
    if not text:
        return []
    parts = re.split(r"[;,\s，、]+", str(text).strip())
    out = []
    for p in parts:
        if not p:
            continue
        n = norm_point(p)
        if n:
            out.append(n)
    return out


def norm_func(text: str | None) -> tuple[str, str] | None:
    """功能名 → (类别, 规范名)。认不出返回 None。"""
    if not text:
        return None
    s = str(text).strip().upper().replace(" ", "").replace("-", "")
    if s in PULSE_POINT:
        return (CAT_PULSE, s)
    if s in AXIS:
        return (CAT_AXIS, s)
    if s in HSC_BASE:
        return (CAT_HSC, s)
    if s in ("DO", "Q", "OUT", "输出", "普通输出", "线圈"):
        return (CAT_DO, "DO")
    if s in ("DI", "I", "IN", "输入", "普通输入", "触点"):
        return (CAT_DI, "DI")
    if s in ("LIMIT", "限位", "正限位", "负限位", "STP", "硬限位"):
        return (CAT_AXISIN, "LIMIT")
    if s in ("HOME", "参考点", "回零", "原点", "RPS"):
        return (CAT_AXISIN, "HOME")
    if s in ("ZP", "零脉冲", "零位", "Z相"):
        return (CAT_AXISIN, "ZP")
    return None


def norm_axis_mode(text: str | None) -> str | None:
    if not text:
        return "PD"          # 不写按「脉冲加方向」算（最常见）
    s = str(text).strip().lower().replace(" ", "")
    s = s.replace("＋", "+").replace("－", "-")
    if s in ("单相", "single", "1", "one"):
        return "SINGLE"
    if s in ("脉冲加方向", "pulse+dir", "pd", "pulse-dir", "方向"):
        return "PD"
    if s in ("双向", "dual", "cw/ccw", "cwccw", "正交", "a/b相", "ab相",
             "正交a/b相", "ab", "quad"):
        return "DUAL"
    return None


def norm_hsc_mode(text) -> int | None:
    if text is None or str(text).strip() == "":
        return 0             # 不写按模式 0 算（最简模式）
    s = str(text).strip()
    m = re.match(r"^(\d+)$", s)
    if not m:
        return None
    v = int(m.group(1))
    return v if v in HSC_MODES else None


# ---------------------------------------------------------------- 展开
def expand(func: str, cat: str, param: str | None,
           explicit: list[str]) -> tuple[list[str], str | None]:
    """把一行功能展开成物理点集合。返回 (点列表, 错误说明)。"""
    if cat == CAT_PULSE:
        return [PULSE_POINT[func]], None

    if cat == CAT_AXIS:
        mode = norm_axis_mode(param)
        if mode is None:
            return [], (f"Axis 的方式「{param}」认不出"
                        "（写 单相 / 脉冲加方向 / 双向 / 正交）")
        a = AXIS[func]
        pts = [a["P0"], a["DIS"]]
        if mode == "PD":
            pts.append(a["P1_PD"])
        elif mode == "DUAL":
            pts.append(a["P1_DUAL"])
        return pts, None

    if cat == CAT_HSC:
        mode = norm_hsc_mode(param)
        if mode is None:
            return [], (f"HSC 的模式「{param}」认不出"
                        "（只有 0 / 1 / 3 / 4 / 6 / 7 / 9 / 10）")
        pts = [HSC_BASE[func]]
        if mode in MODES_WITH_DIR and func in HSC_DIR:
            pts.append(HSC_DIR[func])
        if mode in MODES_WITH_RST and func in HSC_RST:
            pts.append(HSC_RST[func])
        return pts, None

    # DO / DI / LIMIT / HOME / ZP 必须显式给点
    if not explicit:
        return [], f"「{func}」必须自己在「点」列写具体点"
    return explicit, None


def side_of(cat: str) -> str:
    return "in" if cat in (CAT_HSC, CAT_AXISIN, CAT_DI) else "out"


def validate_points(func: str, cat: str, param: str | None,
                    explicit: list[str]) -> str | None:
    """点写错了吗。返回错误说明或 None。"""
    if not explicit:
        return None

    # 1) 输入功能不能用 Q 点，输出功能不能用 I 点
    want = side_of(cat)
    for p in explicit:
        if want == "out" and p.startswith("I"):
            return (f"「{func}」是输出功能，但点写成了 {p}——"
                    "I 是输入区，输出只能落 Q0.x / Q1.x")
        if want == "in" and p.startswith("Q"):
            return (f"「{func}」是输入功能，但点写成了 {p}——"
                    "Q 是输出区，输入只能落 I0.x / I1.x")

    # 2) 点是不是这个功能真能落的点
    if cat == CAT_PULSE:
        fixed = PULSE_POINT[func]
        if explicit != [fixed]:
            return (f"「{func}」的输出点是固定的 {fixed}，不是 "
                    f"{' '.join(explicit)}。"
                    "PTO0/PWM0 是 Q0.0、PTO1/PWM1 是 Q0.1、"
                    "**PTO2/PWM2 是 Q0.3**、第 4 路（PTO3/PWM3）才是 Q0.2")
        return None

    if cat == CAT_HSC:
        mode = norm_hsc_mode(param)
        legal, _ = expand(func, cat, param, [])
        if mode is None:
            return None
        extra = [p for p in explicit if p not in legal]
        if extra:
            return (f"「{func}」模式 {mode} 只用 {' '.join(legal)}，"
                    f"没有 {' '.join(extra)}——"
                    "HSC 的点由计数器号与模式决定，用户改不了")
        return None

    if cat == CAT_AXIS:
        a = AXIS[func]
        legal = {a["P0"], a["P1_PD"], a["P1_DUAL"], a["DIS"]}
        extra = [p for p in explicit if p not in legal]
        if extra:
            return (f"「{func}」只能落 {a['P0']} / {a['P1_PD']} 或 "
                    f"{a['P1_DUAL']} / {a['DIS']}，没有 {' '.join(extra)}——"
                    "轴的输出点是固定的，用户改不了（只能选使不使能 DIS）")
        return None

    return None


def same_channel(a: dict, b: dict) -> bool:
    """PTO_n 与 Axis_n 编号相同、落同一个点：同层映射，不算冲突。

    注意**不能按点号推编号**：Axis1 的 P0 是 Q0.2，而 Q0.2 是第 4 路（通道 3）
    的输出点——「轴 1 就用通道 1」在这里不成立。
    """
    ca, cb = a["cat"], b["cat"]
    if {ca, cb} == {CAT_PULSE, CAT_AXIS}:
        na = a["func"]
        nb = b["func"]
        if ca == CAT_AXIS:
            na, nb = nb, na
        # na 形如 PTO2 / PWM2；nb 形如 AXIS2
        return na[-1] == nb[-1]
    return False


# ---------------------------------------------------------------- 读入
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "文件是空的"
    sample = text.splitlines()[0]
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in sample:
            delim = cand
            break
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], "只有表头没有数据行"

    def pick(row: dict, *names: str) -> str:
        for n in names:
            for k, v in row.items():
                if k and k.strip() == n:
                    return (v or "").strip()
        for n in names:
            for k, v in row.items():
                if k and n in k:
                    return (v or "").strip()
        return ""

    out = []
    for i, row in enumerate(rows, start=2):
        func_raw = pick(row, "功能", "用途", "function", "func")
        param = pick(row, "参数", "方式", "模式", "param")
        pt_raw = pick(row, "点", "占用点", "地址", "point")
        if not func_raw and not pt_raw:
            continue
        parsed = norm_func(func_raw)
        out.append({
            "line": i,
            "func_raw": func_raw,
            "cat": parsed[0] if parsed else None,
            "func": parsed[1] if parsed else None,
            "param": param,
            "pt_raw": pt_raw,
            "explicit": split_points(pt_raw),
            "note": pick(row, "说明", "备注", "note"),
        })
    if not out:
        return [], "占用表里没有一行填了功能或点"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    HINT_FUNC = ("功能列写 PTO0~PTO3、PWM0~PWM3、Axis0~Axis2、HSC0~HSC5、"
                 "DO、DI、LIMIT、HOME、ZP。只有 DO/DI/LIMIT/HOME/ZP 才必须自己给点")

    # ---- 逐行展开 ----
    occ: dict[str, list[dict]] = {}
    seen_funcs: dict[str, int] = {}
    cats: set[str] = set()
    for r in rows:
        if r["func"] is None:
            if r["explicit"]:
                add("X0", "ERROR", f"第 {r['line']} 行",
                    f"功能「{r['func_raw'] or '没填'}」认不出（只给了点）",
                    HINT_FUNC, basis="official", conf="确定")
            else:
                add("X0", "ERROR", f"第 {r['line']} 行",
                    f"功能「{r['func_raw'] or '没填'}」与点「{r['pt_raw'] or '没填'}」都认不出",
                    HINT_FUNC + "；点写 Q0.0 / I0.1 这种形式",
                    basis="official", conf="确定")
            continue

        pts, err = expand(r["func"], r["cat"], r["param"], r["explicit"])
        if err:
            add("X0", "ERROR", f"第 {r['line']} 行",
                f"「{r['func_raw']}」：{err}",
                "Axis 的方式只有 单相 / 脉冲加方向 / 双向 / 正交；"
                "HSC 的模式只有 0 / 1 / 3 / 4 / 6 / 7 / 9 / 10。"
                "方式决定 P1 落在哪个点，猜错就把冲突判反",
                basis="official", conf="确定")
            continue

        perr = validate_points(r["func"], r["cat"], r["param"], r["explicit"])
        if perr:
            add("X0", "ERROR", f"第 {r['line']} 行", perr,
                "点与功能不匹配时，冲突会算在错的点上。先按 `points` 子命令"
                "核一遍这个功能到底落哪几个点",
                basis="official", conf="确定")
            continue

        if not pts:
            add("X0", "ERROR", f"第 {r['line']} 行",
                f"「{r['func_raw']}」展开出 0 个点",
                "检查功能与参数列是否配套（Axis 要方式、HSC 要模式）",
                basis="official", conf="确定")
            continue

        cats.add(r["cat"])

        # 重复登记：一个轴 / 一个通道只能写一行
        if r["cat"] in (CAT_PULSE, CAT_AXIS, CAT_HSC):
            key = r["func"]
        else:
            key = f"{r['func']}/{' '.join(pts)}"
        if key in seen_funcs:
            add("X5", "ERROR", f"第 {r['line']} 行",
                f"「{r['func_raw']}」与第 {seen_funcs[key]} 行重复登记",
                "同一功能登记两次会把汇总与冲突都算两遍。"
                "一个轴 / 一个通道 / 同一个点上的同一用途只写一行",
                basis="official", conf="确定")
        else:
            seen_funcs[key] = r["line"]

        for p in pts:
            occ.setdefault(p, []).append({
                "line": r["line"], "func": r["func"], "cat": r["cat"],
                "param": r["param"], "raw": r["func_raw"],
            })

    # ---- 逐点判冲突 ----
    for point in sorted(occ, key=_point_key):
        users = occ[point]
        if len(users) < 2:
            continue
        side = side_of(users[0]["cat"])

        # 普通 DO / DI 是「叠加用途」，一个点只报一次，不按占用者个数重复报
        plain_cat = CAT_DO if side == "out" else CAT_DI
        plain = [u for u in users if u["cat"] == plain_cat]
        hard_users = [u for u in users if u["cat"] != plain_cat]
        if plain and hard_users:
            names = "、".join(dict.fromkeys(u["raw"] for u in hard_users))
            if side == "out":
                add("X3", "WARN", point,
                    f"「{names}」占了 {point}，而它又被当普通输出线圈用",
                    f"{point} 已经由 {names} 驱动。程序里再写 "
                    f"`= {point}` 会在每个扫描周期把脉冲/使能信号打断——"
                    "现象是「电机走走停停」「脉冲发不完」。"
                    "把普通输出换到没被占用的点",
                    basis="official", conf="高度可能")
            else:
                add("X4", "WARN", point,
                    f"「{names}」占了 {point}，而它又被当普通输入触点读",
                    "这一路信号被两个用途同时读**是允许的**（同一路电平，"
                    "计数与读状态互不影响）。但要确认你确实想这么做——"
                    "把编码器 A 相当成启动按钮是常见的抄错",
                    basis="inferred", conf="高度可能")

        for i in range(len(hard_users)):
            for j in range(i + 1, len(hard_users)):
                a, b = hard_users[i], hard_users[j]
                if a["func"] == b["func"] and a["param"] == b["param"]:
                    continue        # 同一行重复点，不重复报
                if same_channel(a, b):
                    continue        # PTO_n 与 Axis_n 的同层映射
                if side == "out":
                    add("X1", "ERROR", point,
                        f"「{a['raw']}」与「{b['raw']}」都占 {point}",
                        _out_action(a, b, point),
                        basis="official", conf="确定")
                else:
                    add("X2", "ERROR", point,
                        f"「{a['raw']}」与「{b['raw']}」都占 {point}",
                        _in_action(a, b, point),
                        basis="official", conf="确定")

    # ---- 汇总 ----
    for point in sorted(occ, key=_point_key):
        users = occ[point]
        names = "、".join(u["raw"] for u in users)
        add("X6", "INFO", point,
            f"{point} 被 {len(users)} 个功能声明：{names}",
            "", basis="official", conf="确定")

    # ---- 盲区 ----
    if not occ and rows:
        blind.append("没有一行能展开出物理点，什么都没比")
    elif cats and not (cats & {CAT_PULSE, CAT_AXIS, CAT_HSC, CAT_AXISIN}):
        blind.append("表里只有普通 DO / DI，没有脉冲、运动轴、高速计数、轴输入的行"
                     "——跨功能冲突（X1 / X2 / X3 / X4）无从查起")

    return findings, blind


def _point_key(p: str):
    m = RE_POINT.match(p)
    if not m:
        return (9, 9, 9)
    return (0 if m.group(1) == "I" else 1, int(m.group(2)), int(m.group(3)))


def _axis_role(func: str, point: str) -> str:
    """这个轴把这个点当什么用。"""
    a = AXIS[func]
    if point == a["P0"]:
        return "P0（脉冲输出）"
    if point == a["DIS"]:
        return "DIS（轴使能输出）"
    if a["P1_PD"] == a["P1_DUAL"]:
        return "P1（方向信号，双向/正交时是第二路脉冲）"
    if point == a["P1_PD"]:
        return "P1（「脉冲加方向」方式下的方向信号）"
    if point == a["P1_DUAL"]:
        return "P1（「双向 / 正交」方式下的第二路脉冲）"
    return "某个轴输出"


def _out_action(a: dict, b: dict, point: str) -> str:
    cats = {a["cat"], b["cat"]}
    if cats == {CAT_PULSE, CAT_PULSE}:
        return (f"同一路输出不能既配 PTO 又配 PWM：{a['func']} 与 {b['func']} 是"
                f"同一个物理点 {point}，一个点只有一个发生器。"
                "想改工作方式就把控制字节的 bit6 改掉，不要另配一个通道")
    if cats == {CAT_AXIS, CAT_AXIS}:
        return (f"两个轴抢同一个点。最典型的是 **Axis1 组态为双向或 A/B 相时 P1 落到 "
                f"Q0.3**，而 Q0.3 正是 Axis2 的 P0——此时 **Axis2 不能使用**。"
                "把 Axis1 改成「脉冲加方向」（P1 落 Q0.7），或者干脆不用 Axis2")
    if cats == {CAT_PULSE, CAT_AXIS}:
        pulse = a if a["cat"] == CAT_PULSE else b
        axis = b if pulse is a else a
        role = _axis_role(axis["func"], point)
        tail = ("注意**轴号与脉冲通道号不是顺着排的**：Axis1 的 P0 落在 Q0.2，"
                "而 Q0.2 是第 4 路（通道 3）的点。"
                "如果这个轴是用向导做的，就不要再手动配 PLS 通道；"
                "如果 PLS 是手动配的，就不能同时用向导的同一个轴")
        return (f"脉冲通道与运动轴抢同一个点：{pulse['func']} 的输出点就是 "
                f"{PULSE_POINT[pulse['func']]}，而 {axis['func']} 也把它当 {role}。"
                f"一个点只有一个发生器。{tail}")
    return f"{point} 只能由一个功能驱动，把其中一个挪到空闲点"


def _in_action(a: dict, b: dict, point: str) -> str:
    cats = {a["cat"], b["cat"]}
    if cats == {CAT_HSC, CAT_HSC}:
        if point == "I0.1":
            return ("两路高速计数抢同一个输入点：**I0.1 既是 HSC0 的方向 / 时钟 B，"
                    "又是 HSC1 唯一的时钟输入**。HSC1 只有这一个点，被占就整路不能用。"
                    "HSC0 改用模式 0 / 1（不带方向）才能和 HSC1 共存")
        if point == "I0.3":
            return ("两路高速计数抢同一个输入点：**I0.3 既是 HSC2 的方向 / 时钟 B，"
                    "又是 HSC3 唯一的时钟输入**。HSC3 只有这一个点，被占就整路不能用。"
                    "HSC2 改用模式 0 / 1（不带方向）才能和 HSC3 共存")
        return (f"两路高速计数抢同一个输入点。注意 HSC1 与 HSC3 **只有一个输入点**"
                f"（I0.1 / I0.3），被别的计数器当方向用掉就整路作废")
    if cats == {CAT_HSC, CAT_AXISIN}:
        return (f"高速计数的输入点又被当成运动轴的限位 / 参考点 / 零脉冲。"
                f"**I0.0~I0.3 既是 HSC0~HSC3 的时钟输入，又是轴限位可选点**——"
                f"一个点不能同时承担两种功能定义。把轴输入换到 I0.4~I0.7 或 "
                f"I1.0~I1.3（零脉冲 ZP 例外，只能 I0.0~I0.3）")
    if cats == {CAT_AXISIN, CAT_AXISIN}:
        return ("两个轴输入用了同一个点。官方明确："
                "**同一个输入点不能被重复定义**（限位、参考点、零脉冲都算）。"
                "跨轴也算——三个轴的 STP 不能共用一个点")
    return f"{point} 只能承担一种输入功能"


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int, right: bool) -> str:
    def w(s: str) -> int:
        return sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    s = str(text)
    pad = max(0, width - w(s))
    return (" " * pad + s) if right else (s + " " * pad)


def _row(cells: list[tuple[str, int, bool]]) -> str:
    out = []
    for i, (t, w, r) in enumerate(cells):
        out.append(str(t) if i == len(cells) - 1 else _pad(t, w, r))
    return "  " + " ".join(out)


def render(rows: list[dict], findings: list[dict], blind: list[str]) -> str:
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head = f"{len(rows)} 行；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"
    if soft:
        head += f"，另有 {len(soft)} 条提示"

    L = ["S7-200 SMART I/O 点占用总账（离线）", "=" * 46, head]

    if rows:
        L += ["", "占用表"]
        L.append(_row([("行", 4, True), ("功能", 10, False),
                       ("参数", 12, False), ("点", 20, False),
                       ("", 0, False)]))
        for r in rows:
            func = r["func_raw"] or "?"
            param = r["param"] or "—"
            if r["explicit"]:
                pts = " ".join(r["explicit"])
            elif r["cat"]:
                pts, _ = expand(r["func"], r["cat"], r["param"], [])
                pts = " ".join(pts) if pts else "?"
            else:
                pts = "?"
            L.append(_row([(str(r["line"]), 4, True), (func, 10, False),
                           (param, 12, False), (pts, 20, False), ("", 0, False)]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
        if soft:
            L.append(f"（另有 {len(soft)} 条提示，不是问题）")
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                         int(x["code"][1:]))):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in sorted(soft, key=lambda x: _point_key(x["subject"] or "?")):
            L.append(f"  [INFO ] {f['code']} {f['msg']}")

    L += ["", "官方口径（全部取自包内已核过的页）：",
          "  · 脉冲通道：PTO0/PWM0 是 **Q0.0**、PTO1/PWM1 是 **Q0.1**、"
          "**PTO2/PWM2 是 Q0.3**、第 4 路（ST60 + V2.8 PWM）是 **Q0.2**",
          "  · 运动轴：P0 = Q0.0 / Q0.2 / Q0.3，P1 = Q0.1 / Q0.7 或 Q0.3 / Q1.0，"
          "DIS = Q0.4 / Q0.5 / Q0.6",
          "  · **Axis1 组态为双向或 A/B 相时 P1 落到 Q0.3**，而 Q0.3 正是 Axis2 的 P0",
          "  · **轴号与脉冲通道号不是顺着排的**：Axis1 的 P0 是 Q0.2，"
          "而 Q0.2 是第 4 路（通道 3）的点",
          "  · 高速计数：HSC0=I0.0、HSC1=I0.1、HSC2=I0.2、HSC3=I0.3、"
          "HSC4=I0.6、HSC5=I1.0（方向与复位点按模式加）——**这是 V2 的固定点表**，"
          "V3.0 起可在 I0.0~I1.7 任选",
          "  · **I0.0~I0.3 既是 HSC0~HSC3 的时钟输入，又是轴限位可选点**",
          "  · 同一个输入点不能被重复定义（限位、参考点、零脉冲都算，跨轴也算）",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- map
def render_map() -> str:
    L = ["S7-200 SMART I/O 点占用速查", "=" * 42, ""]

    L += ["一、输出点：谁可能占它", ""]
    L.append(_row([("点", 7, False), ("脉冲通道", 12, False),
                   ("运动轴", 30, False), ("备注", 0, False)]))
    rows = [
        ("Q0.0", "PTO0 / PWM0", "Axis0 P0", "脉冲与轴是**同一件事**"),
        ("Q0.1", "PTO1 / PWM1", "Axis0 P1（脉冲加方向/双向）", "方向信号"),
        ("Q0.2", "PTO3 / PWM3", "Axis1 P0", "**第 4 路 PWM 在这里**（ST60+V2.8）"),
        ("Q0.3", "PTO2 / PWM2", "Axis1 P1（双向/正交）、Axis2 P0",
         "**最容易撞的一个点**"),
        ("Q0.4", "—", "Axis0 DIS", "轴使能输出"),
        ("Q0.5", "—", "Axis1 DIS", ""),
        ("Q0.6", "—", "Axis2 DIS", ""),
        ("Q0.7", "—", "Axis1 P1（脉冲加方向）", "方向信号"),
        ("Q1.0", "—", "Axis2 P1", "方向信号"),
    ]
    for p, pulse, axis, note in rows:
        L.append(_row([(p, 7, False), (pulse, 12, False),
                       (axis, 30, False), (note, 0, False)]))
    L += ["",
          "  **第三个脉冲通道是 Q0.3，不是 Q0.2**；第 4 路（ST60 + V2.8 的 PWM）才是 Q0.2。",
          "  两者正好和 Axis1 / Axis2 交叉——这就是跨工具冲突的来源。",
          "  **轴号与通道号不是顺着排的**：Axis1 的 P0 是 Q0.2（通道 3 的点），"
          "Axis2 的 P0 才是 Q0.3（通道 2 的点）。", ""]

    L += ["二、输入点：谁可能占它", ""]
    L.append(_row([("点", 7, False), ("高速计数", 20, False),
                   ("轴输入", 0, False)]))
    for p in ("I0.0", "I0.1", "I0.2", "I0.3", "I0.4", "I0.5",
              "I0.6", "I0.7", "I1.0", "I1.1", "I1.2", "I1.3"):
        hsc = []
        for k in HSC_BASE:
            if HSC_BASE[k] == p:
                hsc.append(f"{k} 时钟")
            if HSC_DIR.get(k) == p:
                hsc.append(f"{k} 方向")
            if HSC_RST.get(k) == p:
                hsc.append(f"{k} 复位")
        if p in ("I0.0", "I0.1", "I0.2", "I0.3"):
            ax = "限位/参考点可选；**零脉冲只能这四路**"
        else:
            ax = "限位/参考点可选"
        L.append(_row([(p, 7, False),
                       ("、".join(hsc) if hsc else "—", 20, False),
                       (ax, 0, False)]))
    L += ["",
          "  **I0.0~I0.3 既是 HSC0~HSC3 的时钟输入，又是运动轴限位的可选点**——",
          "  一个点不能同时承担两种功能定义。",
          "  这张表是 **V2 的固定点表**（点由计数器号与模式决定，改不了）；",
          "  **V3.0 起脉冲/方向/复位可在 I0.0~I1.7 范围内任选**，以向导为准。", ""]

    L += ["三、五条跨工具冲突（单个工具都只看得到一半）", "",
          "  1. **Axis1 双向/正交 → P1 落 Q0.3 → 撞 Axis2 的 P0**"
          "（此时 Axis2 不能用）；",
          "  2. **Q0.2 既是 Axis1 的 P0，又是 ST60 + V2.8 的第 4 路 PWM**；",
          "  3. **I0.1 既是 HSC0 的方向，又是 HSC1 唯一的时钟输入**；"
          "I0.3 同理（HSC2 方向 / HSC3 时钟）；",
          "  4. **I0.0~I0.3 既是 HSC 时钟，又是轴限位可选点**；",
          "  5. **脉冲通道的点被当普通线圈用**（`= Q0.0` 会把脉冲打断）。", ""]

    L += ["四、两种「不算冲突」要说清", "",
          "  1. **PTO_n 与 Axis_n 编号相同、落同一个点是同层映射**：Axis0 的 P0 就是 "
          "PTO0 的 Q0.0，两种说法指同一件事；",
          "  2. **HSC 占用的输入点仍可当普通输入读**：同一路电平两个用途互不影响，"
          "但**不能再当轴限位/参考点**。", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def render_points() -> str:
    L = ["本体固定占用点表（由功能推导，不按型号）", "=" * 42, ""]
    L.append(_row([("功能", 9, False), ("参数", 12, False),
                   ("占用的点", 0, False)]))
    for k in ("PTO0", "PTO1", "PTO2", "PTO3", "PWM0", "PWM1", "PWM2", "PWM3"):
        L.append(_row([(k, 9, False), ("—", 12, False),
                       (PULSE_POINT[k], 0, False)]))
    for k in ("AXIS0", "AXIS1", "AXIS2"):
        a = AXIS[k]
        L.append(_row([(k, 9, False), ("单相", 12, False),
                       (f"{a['P0']} {a['DIS']}", 0, False)]))
        L.append(_row([("", 9, False), ("脉冲加方向", 12, False),
                       (f"{a['P0']} {a['P1_PD']} {a['DIS']}", 0, False)]))
        L.append(_row([("", 9, False), ("双向/正交", 12, False),
                       (f"{a['P0']} {a['P1_DUAL']} {a['DIS']}", 0, False)]))
    for k in ("HSC0", "HSC1", "HSC2", "HSC3", "HSC4", "HSC5"):
        for mode in (0, 1, 3, 4, 6, 7, 9, 10):
            pts, err = expand(k, CAT_HSC, str(mode), [])
            if err:
                continue
            L.append(_row([(k, 9, False), (f"模式 {mode}", 12, False),
                           (" ".join(pts), 0, False)]))
    return "\n".join(L)


# ---------------------------------------------------------------- demo
DEMO = """功能,参数,点,说明
PTO0,,,轴0 脉冲
Axis0,脉冲加方向,,与 PTO0 是同一通道（不算冲突）
PWM0,,,同一路又配了 PWM（一个点只有一个发生器）
PTO2,,,轴2 脉冲
Axis1,双向,,P1 落到 Q0.3，与 Axis2 的 P0 撞
Axis2,脉冲加方向,,P0 是 Q0.3
PWM3,,,第 4 路 PWM 在 Q0.2，与 Axis1 的 P0 撞
HSC0,4,,I0.0 I0.1 I0.4
HSC1,0,,只有 I0.1，与 HSC0 的方向撞
HSC1,0,,同一个计数器又登记了一次
LIMIT,,I0.0,限位接到 I0.0（与 HSC0 时钟撞）
DO,,Q0.0,程序里又把 Q0.0 当普通线圈
DI,,I0.1,普通输入读 I0.1（可同时读）
PTO1,,Q0.2,通道 1 的点是 Q0.1，不是 Q0.2
Axis0,乱写,,方式认不出
坏行,,,功能与点都没填对
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="io_conflict_check.py",
        description="S7-200 SMART I/O 点占用总账与跨功能冲突核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：输出点/输入点谁可能占、五条跨工具冲突")
    sub.add_parser("points", help="打印本体固定占用点表（功能 → 点）")
    sub.add_parser("demo", help="输出一份故意留错的占用表 CSV")

    pk = sub.add_parser("check", help="核对占用表 CSV")
    pk.add_argument("file", help="I/O 分配表 CSV（地址、用途、所属块）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "points":
        print(render_points())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0
    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        findings, blind = check(rows)
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rows, findings, blind))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        if hard:
            return 1
        if blind:
            return 2
        return 0

    ap.print_help()
    return 3


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _input_like = (OSError, UnicodeError, KeyError, IndexError)
        try:
            import csv as _csv
            _input_like += (_csv.Error,)
        except Exception:
            pass
        if isinstance(_exc, _input_like):
            print(f"[输入错] {type(_exc).__name__}: {_exc}", file=sys.stderr)
            print("给的文件读不到或格式不对，退出码 3 = 输入错；"
                  "若参数没问题就是工具的 bug，请反馈。", file=sys.stderr)
            _rc = 3
        else:
            _tb.print_exc()
            print("[内部错误] 工具自身出错，不是你的数据有问题（退出码 4）。"
                  "请把上面的 Traceback 反馈。", file=sys.stderr)
            _rc = 4
    sys.exit(_rc)
