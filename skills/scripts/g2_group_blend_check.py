#!/usr/bin/env python3
"""G2 轴组过渡模式组合核对（S7-200 SMART，离线只读）

判什么
------
轴组（Axis Group）做连续插补时，两条运动指令怎么衔接，由三个管脚共同决定：

    BufferMode      新指令是打断前一条、排队、还是压着过渡点不停车
    TransitionMode  前一条与这一条的轨迹在过渡点怎么接
    TransitionParam 过渡的强度（1~100）

官方《BufferMode 与 TransitionMode 的组合说明》给了一张 3 × 4 的矩阵，其中
有四格是「报错」——这两个管脚不是随便填的，填错了指令根本不执行。本工具
把这张矩阵变成可查的：既能单点问 `combo --buffer Aborting --tm TMStartVelocity`，
也能把整张过渡表逐行核对。

另外判三件事：哪四条指令才支持这两个管脚、一个轴组最多缓冲几条、以及
TransitionParam 的取值范围。

不判什么
--------
不读工程文件、不连设备、不跑运动。轴的类型与网络角色归 `g2_motion_combo_check.py`，
轴数/资源归 `g2_motion_res_check.py`，向导轴的点位归 `motion_check.py`。
本工具只管「这两个管脚填的组合成不成立」。

四个子命令
----------
    python g2_group_blend_check.py map
    python g2_group_blend_check.py combo --buffer Aborting --tm TMStartVelocity
    python g2_group_blend_check.py demo > 过渡表.csv
    python g2_group_blend_check.py check 过渡表.csv [--fw V3.3] [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, BufferMode, TransitionMode, TransitionParam, 轴组, 固件, 批次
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
# official：《S7-200 SMART G2-运动控制-轴组指令-BufferMode与TransitionMode
# 的组合说明》2026-10-28（materialaggregation_5651）
# official：《S7-200 SMART G2-运动控制-轴组指令-BufferMode说明》2026-10-28
# （materialaggregation_5653）
# official：《S7-200 SMART G2 运动控制轴组指令TransitionMode 说明》
# 2026-10-28（materialaggregation_5652）

# BufferMode：0 / 1 / 2 三页一致；BlendingHigh 的编号两页不一致 ——
# 5651 的矩阵列头写 5，5653 的正文写 10。本包两个都认，不替官方裁决。
BUFFER_VALUES: dict[int, str] = {
    0: "aborting",
    1: "buffered",
    2: "blending_low",
    5: "blending_high",
    10: "blending_high",
}
BUFFER_LABEL = {
    "aborting": "Aborting",
    "buffered": "Buffered",
    "blending_low": "BlendingLow",
    "blending_high": "BlendingHigh",
}
# BlendingHigh 的两种写法（用于 GB9 的混用提示）
BLENDING_HIGH_NUMBERS = (5, 10)

# TransitionMode：三个值两页一致
TM_VALUES: dict[int, str] = {
    0: "tm_none",
    1: "tm_start_velocity",
    10: "tm_reset_abort",
}
TM_LABEL = {
    "tm_none": "TMNone",
    "tm_start_velocity": "TMStartVelocity",
    "tm_reset_abort": "TMResetAbort",
}

# 组合矩阵（official 5651）。True = 官方表里给了行为说明，False = 官方写「报错」。
COMBO_OK: dict[tuple[str, str], bool] = {
    ("tm_none", "aborting"): True,
    ("tm_none", "buffered"): True,
    ("tm_none", "blending_low"): True,
    ("tm_none", "blending_high"): True,
    ("tm_start_velocity", "aborting"): False,
    ("tm_start_velocity", "buffered"): True,
    ("tm_start_velocity", "blending_low"): True,
    ("tm_start_velocity", "blending_high"): True,
    ("tm_reset_abort", "aborting"): True,
    ("tm_reset_abort", "buffered"): True,
    ("tm_reset_abort", "blending_low"): False,
    ("tm_reset_abort", "blending_high"): False,
}

# 官方只写「报错」，原因这两条是本包的解释（inferred）
COMBO_WHY = {
    ("tm_start_velocity", "aborting"):
        "TMStartVelocity 是速度叠加：把前一段的减速段与后一段的加速段叠在一起，"
        "前提是前一段还在跑；Aborting 会立刻打断前一段，没有可叠加的对象",
    ("tm_reset_abort", "blending_low"):
        "TMResetAbort 要求先沿切线减速、再反向折返回到被打断的位置；"
        "Blending 要求不停车直接压过过渡点，两者对同一段轨迹的要求相反",
    ("tm_reset_abort", "blending_high"):
        "TMResetAbort 要求先沿切线减速、再反向折返回到被打断的位置；"
        "Blending 要求不停车直接压过过渡点，两者对同一段轨迹的要求相反",
}

# 八条轴组指令（official 5653 的表格）
GROUP_CMDS: dict[str, dict] = {
    "MC_GROUPENABLE": {"buffer": False, "next_buffer": False},
    "MC_GROUPDISABLE": {"buffer": False, "next_buffer": False},
    "MC_GROUPRESET": {"buffer": False, "next_buffer": False},
    "MC_GROUPSTOP": {"buffer": False, "next_buffer": False},
    "MC_MOVELINEARABSOLUTE": {"buffer": True, "next_buffer": True},
    "MC_MOVELINEARRELATIVE": {"buffer": True, "next_buffer": True},
    "MC_MOVECIRCULARABSOLUTE": {"buffer": True, "next_buffer": True},
    "MC_MOVECIRCULARRELATIVE": {"buffer": True, "next_buffer": True},
}
MOTION_CMDS = tuple(k for k, v in GROUP_CMDS.items() if v["buffer"])
# 显示用的规范写法（键是大写，给人看要驼峰）
CMD_DISPLAY = {
    "MC_GROUPENABLE": "MC_GroupEnable",
    "MC_GROUPDISABLE": "MC_GroupDisable",
    "MC_GROUPRESET": "MC_GroupReset",
    "MC_GROUPSTOP": "MC_GroupStop",
    "MC_MOVELINEARABSOLUTE": "MC_MoveLinearAbsolute",
    "MC_MOVELINEARRELATIVE": "MC_MoveLinearRelative",
    "MC_MOVECIRCULARABSOLUTE": "MC_MoveCircularAbsolute",
    "MC_MOVECIRCULARRELATIVE": "MC_MoveCircularRelative",
}
# TransitionMode 只在这四条插补指令上是管脚（official 5651 / 5652）
TM_CMDS = MOTION_CMDS

MAX_BUFFERED = 8            # official 5653：每个轴组最多可缓冲 8 条指令
TP_MIN, TP_MAX = 1, 100     # official 5651：TransitionParam 有效范围 1~100
AXIS_GROUP_MIN = (3, 3)     # 轴组（笛卡尔 + 直线/圆弧插补）V3.3 才支持

CHECK_CODES = tuple(f"GB{i}" for i in range(10))
CODE_TITLE = {
    "GB0": "行认不出（指令、BufferMode、TransitionMode 或数值认不出）",
    "GB1": "固件不到 V3.3，没有轴组，这两个管脚根本不存在",
    "GB2": "这条指令不支持 BufferMode",
    "GB3": "TransitionMode 只对四条插补指令有效",
    "GB4": "BufferMode 与 TransitionMode 的组合官方写「报错」",
    "GB5": "TransitionParam 超出 1~100",
    "GB6": "TMNone 下 TransitionParam 不起作用",
    "GB7": "同一批下发的缓冲指令超过 8 条",
    "GB8": "上一条是 GroupStop，后面不能接缓冲命令",
    "GB9": "BlendingHigh 在同一张表里混用了 5 与 10 两种写法",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["GB6"] = "WARN"     # 不影响执行，只是参数白填
SEVERITY["GB9"] = "WARN"     # 两个编号官方都出现过，混用只是不好读

BOUNDARY = [
    "只判管脚组合成不成立，不判轨迹算得对不对——插补的点位、速度、加减速度都不算",
    "轴的类型、网络角色、报文号归 g2_motion_combo_check.py，本工具不碰",
    "轴数、物理可动轴、编码器轴这些资源归 g2_motion_res_check.py，本工具不碰",
    "脉冲轴与向导轴的点位归 motion_check.py，本工具只管轴组",
    "BlendingHigh 的编号官方两页不一致（5651 列头写 5、5653 正文写 10），"
    "本包两个都认，不替官方裁决",
    "BlendingLow 与 BlendingHigh 的实际速度行为官方两页说法不一致"
    "（5651 脚注说没有区别、5653 说一个取低速一个取高速，且 5653 那一格"
    "前半句也写着「较低」），本包不判两者的速度差别",
    "TransitionParam 在 TMStartVelocity 下的取值范围官方没写，只写了 TMResetAbort 是 1~100，"
    "所以前者不判范围",
    "官方只写「报错」，不给错误码，本包也不编错误码",
    "缓冲队列的推进靠前一条指令的 Done，这是运行时行为，静态表里看不出来，本包不判",
    "轴组本身的合法性（IRT 轴进轴组按固件分代、PTO 与 IRT 不同组、单组最多 3 轴）归 "
    "g2_motion_res_check.py 的 R8a~R8f，指令与轴组的组合归 g2_motion_combo_check.py；"
    "本工具只按用户给的轴组名分组",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "程序段", "段", "序号", "步"),
    "cmd": ("cmd", "指令", "功能块", "fb", "指令名"),
    "buffer": ("buffer", "buffermode", "缓冲", "缓冲模式"),
    "tm": ("tm", "transitionmode", "过渡", "过渡模式"),
    "tp": ("tp", "transitionparam", "过渡参数", "参数", "百分比"),
    "group": ("group", "轴组", "组", "轴组名"),
    "fw": ("fw", "固件", "版本", "firmware"),
    "batch": ("batch", "批次", "批", "同批"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> str | None:
    """'MC_MoveLinearAbsolute' / 'mc_move linear absolute' → 规范名。"""
    s = _up(text).replace("-", "").replace("_", "")
    if not s:
        return None
    for name in GROUP_CMDS:
        if name.replace("_", "") == s:
            return name
    return None


def parse_buffer(text: str | None) -> tuple[str | None, int | None, str | None]:
    """返回 (规范值, 原始数字, 错误说明)。"""
    s = _s(text)
    if not s:
        return None, None, None
    u = _up(s)
    if re.fullmatch(r"\d+", u):
        n = int(u)
        if n in BUFFER_VALUES:
            return BUFFER_VALUES[n], n, None
        return None, n, (f"BufferMode 没有 {n} 这个值——官方只有 "
                         f"0 Aborting / 1 Buffered / 2 BlendingLow / 5 或 10 BlendingHigh")
    table = {
        "ABORTING": "aborting", "打断": "aborting", "中断": "aborting",
        "BUFFERED": "buffered", "缓存": "buffered", "排队": "buffered",
        "BLENDINGLOW": "blending_low", "低速混合": "blending_low",
        "BLENDINGHIGH": "blending_high", "高速混合": "blending_high",
    }
    v = table.get(u)
    if v is None:
        return None, None, (f"BufferMode「{s}」认不出——给 Aborting / Buffered / "
                            f"BlendingLow / BlendingHigh，或直接给数字")
    return v, None, None


def parse_tm(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if re.fullmatch(r"\d+", u):
        n = int(u)
        if n in TM_VALUES:
            return TM_VALUES[n], None
        return None, (f"TransitionMode 没有 {n} 这个值——官方只有 "
                      f"0 TMNone / 1 TMStartVelocity / 10 TMResetAbort")
    table = {
        "TMNONE": "tm_none", "无": "tm_none", "不处理": "tm_none",
        "TMSTARTVELOCITY": "tm_start_velocity", "速度叠加": "tm_start_velocity",
        "TMRESETABORT": "tm_reset_abort", "折返": "tm_reset_abort",
        "复位打断": "tm_reset_abort", "折返叠加": "tm_reset_abort",
    }
    v = table.get(u)
    if v is None:
        return None, (f"TransitionMode「{s}」认不出——给 TMNone / TMStartVelocity / "
                      f"TMResetAbort，或直接给数字")
    return v, None


def parse_int(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    m = re.fullmatch(r"[+-]?\d+", _up(s))
    if not m:
        return None, f"TransitionParam「{s}」不是整数——官方范围 1~100"
    return int(_up(s)), None


def parse_fw(text: str | None) -> tuple[int, int] | None:
    s = _up(text)
    if not s:
        return None
    m = re.search(r"V?(\d+)[.．](\d+)", s)
    if not m:
        m = re.search(r"V?(\d+)", s)
        if m:
            return int(m.group(1)), 0
        return None
    return int(m.group(1)), int(m.group(2))


def fw_ok(fw: tuple[int, int] | None) -> bool | None:
    """轴组要 V3.3 起。None 表示不知道。"""
    if fw is None:
        return None
    return fw >= AXIS_GROUP_MIN


# ---------------------------------------------------------------- 载入
def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            return [], f"读不出编码（试过 UTF-8 和 GBK）：{path}"

    rd = csv.DictReader(raw.splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    if "cmd" not in mapping.values():
        return [], ("表头里至少要有「指令」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        b_val, b_num, b_err = parse_buffer(g.get("buffer"))
        tm_val, tm_err = parse_tm(g.get("tm"))
        tp_val, tp_err = parse_int(g.get("tp"))
        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": parse_cmd(g.get("cmd")),
            "buffer_raw": _s(g.get("buffer")),
            "buffer": b_val,
            "buffer_num": b_num,
            "buffer_err": b_err,
            "tm_raw": _s(g.get("tm")),
            "tm": tm_val,
            "tm_err": tm_err,
            "tp_raw": _s(g.get("tp")),
            "tp": tp_val,
            "tp_err": tp_err,
            "group": _s(g.get("group")) or "轴组1",
            "fw_raw": _s(g.get("fw")),
            "fw": parse_fw(g.get("fw")),
            "batch": _s(g.get("batch")) or "1",
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    head = r["seg"] or f"第 {r['line']} 行"
    if r["cmd_raw"]:
        return f"{head}（{r['cmd_raw']}）"
    return head


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def combo_problem(tm: str, buffer: str) -> str | None:
    """组合不合法时返回解释，合法返回 None。"""
    if COMBO_OK.get((tm, buffer), True):
        return None
    why = COMBO_WHY.get((tm, buffer), "")
    return (f"{BUFFER_LABEL[buffer]} 配 {TM_LABEL[tm]} 官方写「报错」——"
            f"{why}")


def check(rows: list[dict], fw_default: tuple[int, int] | None = None
          ) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_fw = 0
    no_buffer = 0

    for r in rows:
        if r["cmd"] is None:
            _add(findings, "GB0", _label(r),
                 f"认不出指令「{r['cmd_raw']}」——只认轴组那八条："
                 f"MC_GroupEnable / MC_GroupDisable / MC_GroupReset / MC_GroupStop / "
                 f"MC_MoveLinearAbsolute / MC_MoveLinearRelative / "
                 f"MC_MoveCircularAbsolute / MC_MoveCircularRelative")
            continue
        if r["buffer_err"]:
            _add(findings, "GB0", _label(r), r["buffer_err"])
            continue
        if r["tm_err"]:
            _add(findings, "GB0", _label(r), r["tm_err"])
            continue
        if r["tp_err"]:
            _add(findings, "GB0", _label(r), r["tp_err"])
            continue

        fw = r["fw"] or fw_default
        if fw is None:
            no_fw += 1
        elif not fw_ok(fw):
            _add(findings, "GB1", _label(r),
                 f"固件 V{fw[0]}.{fw[1]} 没有轴组——官方兼容矩阵里 IRT 轴组"
                 f"（笛卡尔坐标系 + 直线/圆弧插补）到 V3.3 才支持，"
                 f"V3.2 及以下是「这一项不存在」而不是「配错了」")
            continue

        spec = GROUP_CMDS[r["cmd"]]
        if not spec["buffer"] and r["buffer"]:
            _add(findings, "GB2", _label(r),
                 f"{CMD_DISPLAY[r['cmd']]} 不支持 BufferMode——官方表里这条指令的"
                 f"「是否可以指定为缓冲模式」写的是 NO，"
                 f"能填 BufferMode 的只有四条插补指令")
            continue
        if r["cmd"] not in TM_CMDS and r["tm"]:
            _add(findings, "GB3", _label(r),
                 f"{CMD_DISPLAY[r['cmd']]} 没有 TransitionMode 这个管脚——"
                 f"官方列的是 MC_MoveLinearRelative / MC_MoveLinearAbsolute / "
                 f"MC_MoveCircularRelative / MC_MoveCircularAbsolute 四条")
            continue

        if r["tm"] and r["buffer"]:
            prob = combo_problem(r["tm"], r["buffer"])
            if prob:
                _add(findings, "GB4", _label(r), prob)
                continue

        if r["tp"] is not None:
            # 范围只在 TMResetAbort 下有官方依据；TMStartVelocity 也用这个参数
            # 但官方没写范围，不判。
            if r["tm"] == "tm_reset_abort" and (
                    r["tp"] < TP_MIN or r["tp"] > TP_MAX):
                _add(findings, "GB5", _label(r),
                     f"TransitionParam 填了 {r['tp']}，官方有效范围是 "
                     f"{TP_MIN}~{TP_MAX}（轴组最大加/减速度的百分比）")
                continue
            if r["tm"] == "tm_none":
                _add(findings, "GB6", _label(r),
                     f"TransitionMode 是 TMNone，TransitionParam 填了 {r['tp']} 也没有作用对象——"
                     f"官方只在 TMResetAbort 与 TMStartVelocity 两处用到这个参数，"
                     f"TMNone 靠的是「相邻轨迹切向量一致就平滑过渡」")
                continue

        if not spec["buffer"]:
            continue
        if not r["buffer"]:
            no_buffer += 1

    # ---- 跨行：缓冲条数、GroupStop 后接缓冲、BlendingHigh 混用 -------- #
    findings.extend(_check_queue(rows))
    findings.extend(_check_blending_mix(rows))

    if no_fw:
        blind.append(f"有 {no_fw} 行没给固件（列里没有、也没给 --fw）——"
                     f"轴组要 V3.3 起，版本墙判不了")
    if no_buffer:
        blind.append(f"有 {no_buffer} 行 BufferMode 留空——官方没写这个管脚的默认值，"
                     f"本包不替它猜")
    return findings, blind


def _check_queue(rows: list[dict]) -> list[dict]:
    """缓冲队列的两条跨行规则：最多 8 条、GroupStop 后面不能接缓冲。"""
    out: list[dict] = []
    # 按 (轴组, 批次) 分组统计 Buffered 条数
    buckets: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        if r["cmd"] is None or not r["buffer"]:
            continue
        buckets.setdefault((r["group"], r["batch"]), []).append(r)

    for (group, batch), items in buckets.items():
        buffered = [r for r in items if r["buffer"] == "buffered"]
        if len(buffered) > MAX_BUFFERED:
            first = buffered[0]
            _add(out, "GB7", _label(first),
                 f"轴组「{group}」第 {batch} 批里有 {len(buffered)} 条 Buffered 指令，"
                 f"官方上限是 {MAX_BUFFERED} 条——超出的怎么办官方没写，"
                 f"本包按「配不下」算，别指望它会排队等更久")

    # GroupStop 后面紧跟缓冲命令
    by_group: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        if r["cmd"] is None:
            continue
        by_group.setdefault((r["group"], r["batch"]), []).append(r)
    for items in by_group.values():
        for prev, cur in zip(items, items[1:]):
            if prev["cmd"] == "MC_GROUPSTOP" and cur["buffer"] == "buffered":
                _add(out, "GB8", _label(cur),
                     f"上一条是 MC_GroupStop，这一条不能再配 Buffered——"
                     f"官方表里 GroupStop 的「是否可后接缓冲命令」写的是 NO")
    return out


def _check_blending_mix(rows: list[dict]) -> list[dict]:
    """同一张表里 BlendingHigh 同时用了 5 和 10 两种写法。"""
    nums = {r["buffer_num"] for r in rows
            if r["buffer"] == "blending_high" and r["buffer_num"] in BLENDING_HIGH_NUMBERS}
    if len(nums) < 2:
        return []
    first = next(r for r in rows
                 if r["buffer"] == "blending_high" and r["buffer_num"] in BLENDING_HIGH_NUMBERS)
    return [{
        "code": "GB9", "severity": SEVERITY["GB9"], "where": _label(first),
        "text": (f"这张表里 BlendingHigh 同时写了 5 和 10——官方两页不一致："
                 f"组合说明那页的列头是 5、BufferMode 说明那页的正文是 10。"
                 f"两个本包都认，但同一份程序里最好统一一种写法"),
    }]


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    """按显示宽度补齐（汉字算两格）。"""
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict],
           fw_default: tuple[int, int] | None) -> str:
    L: list[str] = []
    fw_txt = (f"V{fw_default[0]}.{fw_default[1]}" if fw_default
              else "按表里的固件列")
    L.append(f"轴组过渡模式核对 —— {len(rows)} 段（固件 {fw_txt}）")
    L.append("=" * 56)
    L.append("")
    L.append("一览：")
    for r in rows:
        b = BUFFER_LABEL[r["buffer"]] if r["buffer"] else "-"
        t = TM_LABEL[r["tm"]] if r["tm"] else "-"
        tp = str(r["tp"]) if r["tp"] is not None else "-"
        seg = r["seg"] or f"第{r['line']}行"
        fw = r["fw"] or fw_default
        fw_s = f"V{fw[0]}.{fw[1]}" if fw else "-"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'], 26)}{_pad(b, 14)}"
                 f"{_pad(t, 18)}{_pad(tp, 6)}{_pad(fw_s, 7)}{r['group']}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>4}] {f['severity']:<5} {f['where']} —— {f['text']}")
        L.append("")
    else:
        L.append("没查出问题。")
        L.append("")

    if blind:
        L.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            L.append(f"  · {b}")
        L.append("")

    L.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        L.append(f"  · {b}")
    return "\n".join(L)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 轴组过渡模式总账")
    L.append("=" * 56)
    L.append("")
    L.append("版本门槛（official 兼容矩阵）：轴组要 V3.3 起，V3.2 及以下没有这一项")
    L.append("")
    L.append("能填 BufferMode 与 TransitionMode 的只有四条插补指令（official 5653 / 5651）：")
    for c in TM_CMDS:
        L.append(f"  · {CMD_DISPLAY[c]}")
    L.append("")
    L.append("不能填的（official 5653 表格，两列都是 NO）：")
    L.append("  · MC_GroupEnable / MC_GroupDisable / MC_GroupReset / MC_GroupStop")
    L.append("")
    L.append("BufferMode 四个值：")
    L.append("  0  Aborting      打断当前运动，立刻切到新指令")
    L.append("  1  Buffered      进缓冲区等，前一条 Done 后无缝接上")
    L.append("  2  BlendingLow   压过过渡点，取两者中较低的速度")
    L.append("  5  BlendingHigh  压过过渡点，取两者中较高的速度")
    L.append("  10 BlendingHigh  同上，另一个编号")
    L.append("  注意：BlendingHigh 的编号官方两页不一致——组合说明那页的列头写 5，")
    L.append("        BufferMode 说明那页的正文写 10。本包两个都认，不替官方裁决。")
    L.append("")
    L.append("TransitionMode 三个值：")
    L.append("  0  TMNone          相邻轨迹切向量一致时不降速平滑过渡")
    L.append("  1  TMStartVelocity 速度叠加，不产生速度阶跃")
    L.append("  10 TMResetAbort    复位打断，按 TransitionParam 折返")
    L.append("")
    L.append("组合矩阵（official 5651，行是 TransitionMode、列是 BufferMode）：")
    head = _pad("", 18) + _pad("Aborting", 12) + _pad("Buffered", 12) + \
        _pad("BlendingLow", 14) + "BlendingHigh"
    L.append("  " + head)
    for tm in ("tm_none", "tm_start_velocity", "tm_reset_abort"):
        line = "  " + _pad(TM_LABEL[tm], 18)
        for b in ("aborting", "buffered", "blending_low", "blending_high"):
            line += _pad("合法" if COMBO_OK[(tm, b)] else "报错", 12 if b != "blending_low" else 14)
        L.append(line.rstrip())
    L.append("  官方只写「报错」，不给错误码，本包也不编。")
    L.append("")
    L.append("TransitionParam：")
    L.append(f"  有效范围 {TP_MIN}~{TP_MAX}，含义是轴组最大加/减速度的百分比，")
    L.append("  数值越大过渡过程越短。官方只在 TMResetAbort 那行给了这个范围，")
    L.append("  TMStartVelocity 下也用到它（作为第一段速度的条件），但范围没写，本包不判。")
    L.append("")
    L.append("缓冲深度：")
    L.append(f"  每个轴组最多可缓冲 {MAX_BUFFERED} 条指令（official 5653），")
    L.append("  超出的会被丢掉，现场表现是「后面的段没走」。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 轨迹算得对不对（插补点位、速度、加减速度）")
    L.append("  · BlendingLow 与 BlendingHigh 的实际速度差别——官方两页说法不一致")
    L.append("  · 缓冲队列的推进（靠前一条的 Done，属运行时行为）")
    L.append("  · 轴组本身的合法性（IRT 进轴组 V3.2 不许、V3.3 起允许等）归 "
             "g2_motion_res_check.py 的 R8a~R8f；指令与轴组的组合归 "
             "g2_motion_combo_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _demo_rows() -> list[list[str]]:
    return [
        ["段1", "MC_MoveLinearAbsolute", "Aborting", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段2", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段3", "MC_MoveCircularAbsolute", "BlendingLow", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段4", "MC_MoveLinearAbsolute", "Aborting", "TMStartVelocity", "", "轴组1", "V3.3", "1"],
        ["段5", "MC_MoveCircularRelative", "BlendingHigh", "TMResetAbort", "", "轴组1", "V3.3", "1"],
        ["段6", "MC_GroupStop", "Aborting", "", "", "轴组1", "V3.3", "1"],
        ["段7", "MC_GroupReset", "", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段8", "MC_MoveLinearRelative", "Aborting", "TMResetAbort", "200", "轴组1", "V3.3", "1"],
        ["段9", "MC_MoveLinearAbsolute", "BlendingLow", "TMNone", "50", "轴组1", "V3.3", "1"],
        ["段10", "MC_MoveLinearAbsolute", "Aborting", "TMNone", "", "轴组1", "V3.2", "1"],
        ["段11", "MC_MoveXYZ", "Aborting", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段12", "MC_GroupStop", "", "", "", "轴组1", "V3.3", "1"],
        ["段13", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "1"],
        ["段14", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段15", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段16", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段17", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段18", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段19", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段20", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段21", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段22", "MC_MoveLinearAbsolute", "Buffered", "TMNone", "", "轴组1", "V3.3", "2"],
        ["段23", "MC_MoveLinearAbsolute", "5", "TMNone", "", "轴组1", "V3.3", "3"],
        ["段24", "MC_MoveLinearAbsolute", "10", "TMNone", "", "轴组1", "V3.3", "3"],
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["段号", "指令", "BufferMode", "TransitionMode", "TransitionParam",
                "轴组", "固件", "批次"])
    for r in _demo_rows():
        w.writerow(r)
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 轴组 BufferMode × TransitionMode 组合核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_combo = sub.add_parser("combo", help="查单个组合")
    p_combo.add_argument("--buffer", required=True, help="Aborting / Buffered / BlendingLow / BlendingHigh")
    p_combo.add_argument("--tm", required=True, help="TMNone / TMStartVelocity / TMResetAbort")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="轴组叠加表 CSV（组号、叠加方式、过渡）")
    p_check.add_argument("--fw", help="整表默认固件，如 V3.3")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    if a.cmd == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.cmd == "combo":
        b, _, b_err = parse_buffer(a.buffer)
        t, t_err = parse_tm(a.tm)
        if b_err or t_err:
            print(b_err or t_err, file=sys.stderr)
            return 3
        prob = combo_problem(t, b)
        if prob is None:
            print(f"{BUFFER_LABEL[b]} + {TM_LABEL[t]}：合法")
            print("")
            print("官方给了这一格的行为说明，没有写报错。")
            return 0
        print(f"{BUFFER_LABEL[b]} + {TM_LABEL[t]}：报错")
        print("")
        print(prob)
        print("")
        print("官方只写「报错」，不给错误码；上面那句原因是本包的解释。")
        return 1

    fw_default = parse_fw(a.fw) if a.fw else None
    if a.fw and fw_default is None:
        print(f"认不出固件「{a.fw}」——给 V3.3 这种写法", file=sys.stderr)
        return 3

    rows, err = load_rows(Path(a.csv))
    if err:
        print(err, file=sys.stderr)
        return 3

    if a.map:
        print(_map_text())
        print()

    findings, blind = check(rows, fw_default)

    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows, fw_default))

    if findings:
        return 1
    return 2 if blind else 0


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
