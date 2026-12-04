#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""圆弧插补的几何参数核对（S7-200 SMART G2 轴组，离线只读）

判什么
------
G2 的轴组圆弧指令有两条：`MC_MoveCircularAbsolute` 与 `MC_MoveCircularRelative`
（官方 2026-10-28 两页）。它们在笛卡尔坐标系做圆弧插补，官方给的**定义圆弧的
办法有三种**：

    · 通过经过点和目标位置定义（起点、经过点、目标位置）
    · 通过圆心和目标位置定义（起点、圆心、目标位置）
    · 通过半径和目标位置定义（起点、半径、目标位置）

第三种情况官方明写「存在 4 条可能的圆弧路径，由参数 PathChoice 指定选用的路径」。

包内 `g2_group_blend_check.py` 管的是「两条插补指令怎么接」（BufferMode 与
TransitionMode），`g2_motion_combo_check.py` 管轴类型与五条不支持，
`g2_motion_res_check.py` 管资源预算——**没有一处管「这一段圆弧本身画不画得出来」**。
改动前 `grep` 确认：`PathChoice`、`CenterPoint`、`StartPoint` 在包里**零命中**。

本工具把三种定义方式各自的无解条件变成可算的：

    圆心法    起点到圆心的距离 d1 与终点到圆心的距离 d2 必须相等，
              官方给的允许误差阈值是 T = R/200
    半径法    半径必须够长——半弦长 |SE|/2 超过半径就画不出弧
    经过点法  三点必须不共线，共线则没有唯一的圆

不判什么
--------
不读工程文件、不连设备、不改工程、不生成轴组组态。轴组过渡归
`g2_group_blend_check.py`、轴类型与「不支持」清单归 `g2_motion_combo_check.py`、
资源预算归 `g2_motion_res_check.py`、脉冲轴点位归 `motion_check.py`、
错误代码含义归 `motion_check.py` 的错误码表。本工具只算几何。

四个子命令
----------
    python g2_arc_geom_check.py map
    python g2_arc_geom_check.py calc --mode 圆心 --start 0,0 --end 100,0 --center 50,0
    python g2_arc_geom_check.py demo > 圆弧表.csv
    python g2_arc_geom_check.py check 圆弧表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、坐标不是数字）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 定义方式, 起点, 终点, 圆心, 半径, 经过点, PathChoice,
    轴组类型, 固件, 已回零, 加速度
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
import math
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量
# official：西门子 S7-200 SMART 下载中心，两页（均 2026-10-28 版）
#   《S7-200 SMART G2 运动控制轴组指令MC_MoveCircularRelative》  materialaggregation_5654
#   《S7-200 SMART G2 运动控制轴组指令MC_MoveCircularAbsolute》  materialaggregation_5656
#
# 原话：「S7-200 SMART G2 V3.3 版本新增了轴组运动指令：MC_MoveCircularAbsolute、
#        MC_MoveCircularRelative」
ARC_MIN_FW = (3, 3)

# 原话：「这两个指令支持IRT轴组和虚轴轴组，不支持PTO轴组。」
GROUP_IRT = "IRT"
GROUP_VIRT = "虚拟"
GROUP_PTO = "PTO"
GROUPS = (GROUP_IRT, GROUP_VIRT, GROUP_PTO)
GROUP_OK = (GROUP_IRT, GROUP_VIRT)

CMDS = ("MC_MoveCircularAbsolute", "MC_MoveCircularRelative")
CMD_ABS = "MC_MoveCircularAbsolute"
CMD_REL = "MC_MoveCircularRelative"

# 三种定义圆弧的办法（official 原文的小标题）
MODE_VIA = "经过点"
MODE_CENTER = "圆心"
MODE_RADIUS = "半径"
MODES = (MODE_VIA, MODE_CENTER, MODE_RADIUS)
MODE_ZH = {
    MODE_VIA: "通过经过点和目标位置定义",
    MODE_CENTER: "通过圆心和目标位置定义",
    MODE_RADIUS: "通过半径和目标位置定义",
}

# 原话：「存在 4 条可能的圆弧路径，由参数 PathChoice 指定选用的路径。」
PATH_CHOICES = 4

# 原话：「T: 允许误差阈值，T=R/200」
TOL_DIVISOR = 200

# 原话：「如果 acc 或 dec 小于 1×10−5，自动调整为轴组配置的最大加速度或减速度。」
ACC_MIN = 1e-5
# 原话：「如果 jerk 小于 1×10−4，自动调整为 0。」
JERK_MIN = 1e-4

# 三点共线的判据：|(B-A)×(C-A)| / (|BA|·|CA|) = sin(夹角)。
# 这个阈值是本包的工程判断（inferred），官方只给了「经过点」这一种定义方式、
# 没写三点共线时怎么办。
COLLINEAR_SIN = 1e-6

CHECK_CODES = tuple(f"CI{i}" for i in range(8))
CODE_TITLE = {
    "CI0": "行认不出或填错（定义方式/轴组类型认不出，坐标不是数字，维数不一致）",
    "CI1": "固件不到 V3.3，或者用的是不支持圆弧的 PTO 轴组",
    "CI2": "圆心法：起点到圆心的距离与终点到圆心的距离差超过 T=R/200",
    "CI3": "半径法：半径比半弦长还短，这一段圆弧画不出来",
    "CI4": "经过点法：三点共线，没有唯一的圆",
    "CI5": "半径法：没给 PathChoice，4 条路径里选不出走哪条",
    "CI6": "绝对定位却没回零（MC_MoveCircularAbsolute 要求 Homed=1）",
    "CI7": "加速度填 0 或过小，会被自动调成轴组配置的最大加速度",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["CI6"] = "ERROR"   # 官方列为前置条件，不满足就是跑不起来
SEVERITY["CI7"] = "WARN"    # 不报错，但行为跟「慢慢起步」的预期相反

BOUNDARY = [
    "只算这一段圆弧的几何能不能成立，不读工程、不连设备、不改轴组组态",
    "轴组两条指令怎么接（BufferMode 与 TransitionMode）归 "
    "g2_group_blend_check.py，本工具只看单条指令的几何参数",
    "轴类型与五条「不支持」清单归 g2_motion_combo_check.py，"
    "本工具只按「IRT / 虚轴 / PTO」三档判这一条指令能不能用",
    "资源预算归 g2_motion_res_check.py，脉冲轴点位归 motion_check.py",
    "PathChoice 的 4 个取值各自对应哪条路径，官方给的是图，"
    "本工具只判「填没填、是不是 0~3」，不替官方解释每一档走哪边",
    "圆心法里 R 取起点到圆心的距离，所以 T=R/200 也按这个 R 算；"
    "官方没写两个半径不一致时以哪个为准，本包不裁决",
    "三点共线的判据 sin<1e-6 是本包的工程判断，官方没写共线时怎么办",
    "圆弧在 3D 下的姿态（法向量、辅助轴参与不参与）官方只给图，本包不判",
    "本工具不改工程、不生成轴组组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "mode": ("mode", "定义方式", "方式", "圆弧定义", "定义"),
    "start": ("start", "起点", "起始点", "startpoint"),
    "end": ("end", "终点", "目标位置", "目标点", "endpoint"),
    "center": ("center", "圆心", "圆心点", "centerpoint"),
    "radius": ("radius", "半径", "r"),
    "via": ("via", "经过点", "中间点", "经过位置"),
    "path_choice": ("path_choice", "pathchoice", "路径选择", "路径",
                    "path选择"),
    "group": ("group", "轴组类型", "轴组", "轴组种类", "组类型"),
    "fw": ("fw", "固件", "固件版本", "版本", "version"),
    "homed": ("homed", "已回零", "回零", "homed1", "是否回零"),
    "acc": ("acc", "加速度", "acc值", "加加速度前的加速度"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "会", "已回零", "√", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不会", "不", "没", "未回零", "×", "-", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "定义方式没填"
    u = _up(s)
    table = {
        "经过点": MODE_VIA, "通过经过点": MODE_VIA, "三点": MODE_VIA,
        "经过点和目标位置": MODE_VIA, "VIA": MODE_VIA, "THREEPOINT": MODE_VIA,
        "圆心": MODE_CENTER, "通过圆心": MODE_CENTER, "中心": MODE_CENTER,
        "圆心和目标位置": MODE_CENTER, "CENTER": MODE_CENTER,
        "半径": MODE_RADIUS, "通过半径": MODE_RADIUS, "R": MODE_RADIUS,
        "半径和目标位置": MODE_RADIUS, "RADIUS": MODE_RADIUS,
    }
    v = table.get(u)
    if v is None:
        return None, (f"定义方式「{s}」认不出——只认 经过点 / 圆心 / 半径 "
                      f"（官方那三种定义圆弧的办法）")
    return v, None


def parse_group(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "IRT": GROUP_IRT, "IRT轴组": GROUP_IRT, "PNIRT": GROUP_IRT,
        "PROFINETIRT": GROUP_IRT, "等时": GROUP_IRT,
        "虚拟": GROUP_VIRT, "虚轴": GROUP_VIRT, "虚拟轴": GROUP_VIRT,
        "虚轴轴组": GROUP_VIRT, "虚拟轴组": GROUP_VIRT, "VIRTUAL": GROUP_VIRT,
        "PTO": GROUP_PTO, "PTO轴组": GROUP_PTO, "脉冲": GROUP_PTO,
        "脉冲轴组": GROUP_PTO, "脉冲输出": GROUP_PTO,
    }
    v = table.get(u)
    if v is None:
        return None, (f"轴组类型「{s}」认不出——只认 IRT / 虚拟（虚轴）/ PTO")
    return v, None


def parse_point(text: str | None) -> tuple[tuple[float, ...] | None, str | None]:
    s = _s(text)
    if not s:
        return None, "坐标没填"
    parts = [p for p in re.split(r"[,，;；\s]+", s) if p]
    vals: list[float] = []
    for p in parts:
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", p):
            return None, f"坐标「{s}」里的「{p}」不是数字"
        vals.append(float(p))
    if len(vals) < 2:
        return None, f"坐标「{s}」至少要有两个数（X,Y）"
    if len(vals) > 3:
        return None, f"坐标「{s}」最多三个数（X,Y,Z）"
    return tuple(vals), None


def parse_point_opt(text: str | None) -> tuple[tuple[float, ...] | None, str | None]:
    """可选的坐标列：留空不算错，填了才校验。"""
    if not _s(text):
        return None, None
    return parse_point(text)


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", s):
        return None, f"「{s}」不是数字"
    return float(s), None


def parse_int(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    if not re.fullmatch(r"[+-]?\d+", s):
        return None, f"「{s}」不是整数"
    return int(s), None


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in YES:
        return True
    if s in NO:
        return False
    return None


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


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s).replace("_", "").replace("-", "")
    if u in ("MCMOVECIRCULARABSOLUTE", "圆弧绝对", "绝对"):
        return CMD_ABS, None
    if u in ("MCMOVECIRCULARRELATIVE", "圆弧相对", "相对"):
        return CMD_REL, None
    return None, (f"指令「{s}」认不出——只认 MC_MoveCircularAbsolute / "
                  f"MC_MoveCircularRelative")


# ---------------------------------------------------------------- 几何
def dist(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _pad3(p: tuple[float, ...]) -> tuple[float, float, float]:
    v = list(p) + [0.0] * (3 - len(p))
    return (v[0], v[1], v[2])


def cross_sin(a: tuple[float, ...], b: tuple[float, ...],
              c: tuple[float, ...]) -> float:
    """三点夹角的正弦绝对值；0 表示共线。"""
    ax, ay, az = _pad3(a)
    bx, by, bz = _pad3(b)
    cx, cy, cz = _pad3(c)
    u = (bx - ax, by - ay, bz - az)
    v = (cx - ax, cy - ay, cz - az)
    cr = (u[1] * v[2] - u[2] * v[1],
          u[2] * v[0] - u[0] * v[2],
          u[0] * v[1] - u[1] * v[0])
    mag = math.sqrt(cr[0] ** 2 + cr[1] ** 2 + cr[2] ** 2)
    lu = math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2)
    lv = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    if lu == 0 or lv == 0:
        return 0.0
    return mag / (lu * lv)


def circum_radius(a: tuple[float, ...], b: tuple[float, ...],
                  c: tuple[float, ...]) -> float | None:
    """三点外接圆半径；共线时返回 None。"""
    ax, ay, az = _pad3(a)
    bx, by, bz = _pad3(b)
    cx, cy, cz = _pad3(c)
    u = (bx - ax, by - ay, bz - az)
    v = (cx - ax, cy - ay, cz - az)
    cr = (u[1] * v[2] - u[2] * v[1],
          u[2] * v[0] - u[0] * v[2],
          u[0] * v[1] - u[1] * v[0])
    mag = math.sqrt(cr[0] ** 2 + cr[1] ** 2 + cr[2] ** 2)
    if mag == 0:
        return None
    ab = dist(a, b)
    bc = dist(b, c)
    ca = dist(c, a)
    return ab * bc * ca / (2.0 * mag)


def center_geometry(start, end, center) -> dict:
    d1 = dist(start, center)
    d2 = dist(end, center)
    tol = d1 / TOL_DIVISOR
    diff = abs(d1 - d2)
    return {
        "d1": d1, "d2": d2, "R": d1, "tol": tol, "diff": diff,
        "ok": d1 > 0 and diff <= tol,
        "degenerate": d1 == 0,
        "chord": dist(start, end),
    }


def radius_geometry(start, end, radius) -> dict:
    chord = dist(start, end)
    need = chord / 2.0
    return {
        "chord": chord, "need": need, "R": radius,
        "ok": radius >= need,
        "paths": PATH_CHOICES,
    }


def via_geometry(start, via, end) -> dict:
    sin = cross_sin(start, via, end)
    return {
        "sin": sin, "R": circum_radius(start, via, end),
        "ok": sin > COLLINEAR_SIN,
        "chord": dist(start, end),
    }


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

    rd = csv.DictReader(raw.lstrip("\r\n").splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    for n in ("mode", "start", "end"):
        if n not in mapping.values():
            return [], ("表头里至少要有「定义方式」「起点」「终点」三列"
                        f"（别名见文件头注释）。认出来的列："
                        f"{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}

        mode, mode_err = parse_mode(g.get("mode"))
        start, start_err = parse_point(g.get("start"))
        end, end_err = parse_point(g.get("end"))
        center, center_err = parse_point_opt(g.get("center"))
        via, via_err = parse_point_opt(g.get("via"))
        radius, radius_err = parse_num(g.get("radius"))
        pc, pc_err = parse_int(g.get("path_choice"))
        group, group_err = parse_group(g.get("group"))
        cmd, cmd_err = parse_cmd(g.get("cmd"))
        acc, acc_err = parse_num(g.get("acc"))

        errs = [e for e in (mode_err, start_err, end_err, center_err, via_err,
                            radius_err, pc_err, group_err, cmd_err, acc_err) if e]
        dim_err = None
        pts = [p for p in (start, end, center, via) if p is not None]
        if len({len(p) for p in pts}) > 1:
            dim_err = ("起点、终点、圆心、经过点的维数不一致——"
                       "同一段圆弧里要么都写两维，要么都写三维")

        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": cmd,
            "mode_raw": _s(g.get("mode")),
            "mode": mode,
            "start": start, "start_raw": _s(g.get("start")),
            "end": end, "end_raw": _s(g.get("end")),
            "center": center, "center_raw": _s(g.get("center")),
            "via": via, "via_raw": _s(g.get("via")),
            "radius": radius, "radius_raw": _s(g.get("radius")),
            "path_choice": pc, "path_raw": _s(g.get("path_choice")),
            "group": group, "group_raw": _s(g.get("group")),
            "fw": parse_fw(g.get("fw")), "fw_raw": _s(g.get("fw")),
            "homed": parse_bool(g.get("homed")),
            "acc": acc,
            "err": (errs[0] if errs else dim_err),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["seg"]:
        return f"第{r['seg']}段"
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") or "0"


def verdict(r: dict) -> str:
    """一句话结论，给一览用。"""
    if r["err"]:
        return "认不出"
    if r["start"] and r["end"] and dist(r["start"], r["end"]) == 0:
        return "起点与终点重合（整圆，官方没写怎么走）"
    mode = r["mode"]
    if mode == MODE_CENTER:
        if r["center"] is None:
            return "圆心法缺圆心"
        g = center_geometry(r["start"], r["end"], r["center"])
        if g["degenerate"]:
            return "圆心与起点重合，半径 0"
        if g["ok"]:
            return (f"d1={_fmt(g['d1'])} d2={_fmt(g['d2'])} "
                    f"差 {_fmt(g['diff'])} ≤ T {_fmt(g['tol'])}")
        return (f"终点不在圆上：d1={_fmt(g['d1'])} d2={_fmt(g['d2'])} "
                f"差 {_fmt(g['diff'])} > T {_fmt(g['tol'])}")
    if mode == MODE_RADIUS:
        if r["radius"] is None:
            return "半径法缺半径"
        g = radius_geometry(r["start"], r["end"], r["radius"])
        if g["ok"]:
            tail = "" if r["path_choice"] is not None else "，但没给 PathChoice"
            return (f"|SE|={_fmt(g['chord'])} 半弦长 {_fmt(g['need'])} "
                    f"≤ R {_fmt(g['R'])}，{PATH_CHOICES} 条路径{tail}")
        return (f"半径不够：R {_fmt(g['R'])} < 半弦长 {_fmt(g['need'])}")
    if r["via"] is None:
        return "经过点法缺经过点"
    g = via_geometry(r["start"], r["via"], r["end"])
    if g["ok"]:
        rad = f" R≈{_fmt(g['R'])}" if g["R"] is not None else ""
        return f"三点定圆{rad}"
    return "三点共线，没有唯一的圆"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_fw = 0
    no_group = 0
    no_homed = 0
    zero_chord = 0

    for r in rows:
        if r["err"]:
            _add(findings, "CI0", _label(r), r["err"])
            continue

        if r["fw"] is None:
            no_fw += 1
        if r["group"] is None:
            no_group += 1
        if r["homed"] is None and r["cmd"] in (CMD_ABS, None):
            no_homed += 1

        # 硬件墙：版本与轴组类型
        fw_bad = r["fw"] is not None and r["fw"] < ARC_MIN_FW
        grp_bad = r["group"] == GROUP_PTO
        if fw_bad or grp_bad:
            why = []
            if fw_bad:
                why.append(f"固件 {r['fw_raw']} 上还没有这两条指令——官方原话"
                           f"「S7-200 SMART G2 V3.3 版本新增了轴组运动指令："
                           f"MC_MoveCircularAbsolute、MC_MoveCircularRelative」")
            if grp_bad:
                why.append("PTO 轴组跑不了圆弧——官方原话「这两个指令支持IRT轴组"
                           "和虚轴轴组，不支持PTO轴组」")
            _add(findings, "CI1", _label(r),
                 "；".join(why) + "。这不是「配错了」，是「这一条跑不起来」")
            continue

        mode = r["mode"]

        chord0 = dist(r["start"], r["end"]) == 0
        if chord0:
            zero_chord += 1
        elif mode == MODE_CENTER:
            if r["center"] is None:
                _add(findings, "CI0", _label(r),
                     "定义方式是「圆心」，但圆心那一列是空的——圆心法要用"
                     "起点、圆心、目标位置三个点")
                continue
            g = center_geometry(r["start"], r["end"], r["center"])
            if g["degenerate"]:
                _add(findings, "CI2", _label(r),
                     "圆心与起点重合，半径是 0——这样定不出一个圆。"
                     "圆心法要的是起点、圆心、目标位置三个不重合的点")
                continue
            if not g["ok"]:
                _add(findings, "CI2", _label(r),
                     f"起点到圆心的距离 d1={_fmt(g['d1'])}，终点到圆心的距离 "
                     f"d2={_fmt(g['d2'])}，两者差 {_fmt(g['diff'])}，超过允许误差"
                     f"阈值 T=R/200={_fmt(g['tol'])}——终点不在这个圆上。"
                     f"官方只给了 d1、d2、T=R/200 这三个量，没说超了会怎样，"
                     f"但一个终点不在圆上的圆弧没有唯一解，别指望它自己修")
                continue

        elif mode == MODE_RADIUS:
            if r["radius"] is None:
                _add(findings, "CI0", _label(r),
                     "定义方式是「半径」，但半径那一列是空的")
                continue
            g = radius_geometry(r["start"], r["end"], r["radius"])
            if not g["ok"]:
                _add(findings, "CI3", _label(r),
                     f"起点到终点的距离 |SE|={_fmt(g['chord'])}，半弦长是 "
                     f"{_fmt(g['need'])}，而给的半径只有 {_fmt(g['R'])}——"
                     f"半弦长超过半径就画不出弧。官方这一页只说「存在 4 条可能的"
                     f"圆弧路径」，没说半径太小时怎么办，本包按几何判无解")
                continue
            if r["path_choice"] is None:
                _add(findings, "CI5", _label(r),
                     f"半径法没给 PathChoice——官方原话「在该情况下，存在 "
                     f"{PATH_CHOICES} 条可能的圆弧路径，由参数 PathChoice 指定选用的"
                     f"路径」。不给就等于让系统自己挑，现场看到的「走了大半圈」"
                     f"「方向反了」多半就是这一条")
                continue
            if not 0 <= r["path_choice"] < PATH_CHOICES:
                _add(findings, "CI0", _label(r),
                     f"PathChoice 填了 {r['path_choice']}，超出 0~{PATH_CHOICES - 1}"
                     f"——官方只说有 {PATH_CHOICES} 条路径，本包按四档判")
                continue

        else:  # 经过点
            if r["via"] is None:
                _add(findings, "CI0", _label(r),
                     "定义方式是「经过点」，但经过点那一列是空的——"
                     "这一种要用起点、经过点、目标位置三个点")
                continue
            g = via_geometry(r["start"], r["via"], r["end"])
            if not g["ok"]:
                _add(findings, "CI4", _label(r),
                     f"起点、经过点、终点三点共线（夹角正弦 {g['sin']:.2e} < "
                     f"{COLLINEAR_SIN:g}）——共线的三点没有唯一的圆，半径会趋向"
                     f"无穷大。官方没写共线时怎么办，本包按几何判无解")
                continue

        if r["cmd"] == CMD_ABS and r["homed"] is False:
            _add(findings, "CI6", _label(r),
                 "MC_MoveCircularAbsolute 要求轴组里所有成员轴已回零——官方在"
                 "前置条件里比相对定位多列了这一条「轴组中的所有成员轴已回零"
                 "（Homed=1）」。相对定位没有这一条，所以「相对能走、绝对不走」"
                 "先看回零")
            continue

        if r["acc"] is not None and 0 <= r["acc"] < ACC_MIN:
            _add(findings, "CI7", _label(r),
                 f"加速度填的是 {r['acc']:g}，小于 {ACC_MIN:g}——官方原话"
                 f"「如果 acc 或 dec 小于 1×10−5，自动调整为轴组配置的最大加速度"
                 f"或减速度」。所以填 0 不是「不动」，而是「用最大加速度冲出去」，"
                 f"跟「慢慢起步」的预期正好相反")
            continue

    if no_fw:
        blind.append(f"有 {no_fw} 行没给固件版本——这两条指令要 V3.3 起，"
                     f"版本墙判不了")
    if no_group:
        blind.append(f"有 {no_group} 行没给轴组类型——PTO 轴组跑不了圆弧，"
                     f"这一条判不了")
    if no_homed:
        blind.append(f"有 {no_homed} 行没说回没回零——绝对定位要求 Homed=1，"
                     f"相对定位没这一条，这一条判不了")
    if zero_chord:
        blind.append(f"有 {zero_chord} 段的起点与终点重合——那是整圆，"
                     f"官方这两页没写整圆怎么走（路径、方向、PathChoice 都涉及），"
                     f"本包不判")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"圆弧插补几何核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一段圆弧画不画得出来）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        mode = r["mode_raw"] or "-"
        L.append(f"  {_pad(seg, 10)}{_pad(mode, 10)}{_pad(r['cmd_raw'] or '-', 26)}"
                 f"{verdict(r)}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>3}] {f['severity']:<5} {f['where']} —— {f['text']}")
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
    L.append("圆弧插补几何总账")
    L.append("=" * 56)
    L.append("")
    L.append("两条指令（official）：")
    L.append("  MC_MoveCircularAbsolute  从当前位置沿圆弧走到指定的绝对位置")
    L.append("  MC_MoveCircularRelative  从当前位置沿圆弧走到指定的相对位置")
    L.append("  支持 2D 和 3D 圆弧运动")
    L.append("")
    L.append("版本与轴组（official 原话）：")
    L.append("  「S7-200 SMART G2 V3.3 版本新增了轴组运动指令：")
    L.append("   MC_MoveCircularAbsolute、MC_MoveCircularRelative」")
    L.append("  「这两个指令支持IRT轴组和虚轴轴组，不支持PTO轴组。」")
    L.append("")
    L.append("三种定义圆弧的办法（official 三个小标题）：")
    L.append("  通过经过点和目标位置定义  用起点、经过点、目标位置")
    L.append("  通过圆心和目标位置定义    用起点、圆心、目标位置")
    L.append("  通过半径和目标位置定义    用起点、半径、目标位置")
    L.append("")
    L.append("几何判据：")
    L.append("  圆心法  d1 = 起点到圆心的距离，d2 = 终点到圆心的距离")
    L.append("          官方给的允许误差阈值 T=R/200，所以 |d1-d2| 要落在 T 以内")
    L.append("          差超过 T 就是终点不在这个圆上")
    L.append("  半径法  |SE| = 起点到终点的距离，半弦长 = |SE|/2")
    L.append("          半径必须不小于半弦长，否则画不出弧")
    L.append(f"          半径法「存在 {PATH_CHOICES} 条可能的圆弧路径，由参数 "
             f"PathChoice 指定选用的路径」")
    L.append("  经过点法 三点定唯一的一个圆，三点共线时半径趋向无穷大")
    L.append("")
    L.append("方向怎么判（official 原话）：")
    L.append("  「必须在正视图（第三坐标轴正方向指向观察者）下判定旋转方向，")
    L.append("   其中逆时针为正向，顺时针为负向。」")
    L.append("  所以「方向反了」先确认是不是从正视图看的——从背面看正反就对调了。")
    L.append("")
    L.append("参数超限的三种处理（official，三种后果不一样）：")
    L.append("  ① vel/acc/dec 超过轴组配置的最大值        立即报错")
    L.append("  ② 其在组成轴的分量值超过单轴最大限制      系统自动调整参数而不报错")
    L.append("  ③ acc 或 dec 小于 1×10−5                 自动调整为轴组配置的最大加速度")
    L.append("     jerk 小于 1×10−4                      自动调整为 0")
    L.append("  所以「填超了却没报错」是第 ② 种，「填 0 却冲得最猛」是第 ③ 种。")
    L.append("")
    L.append("指令重启（official）：")
    L.append("  「不支持指令重启。若触发指令重启，系统将忽略该操作。」")
    L.append("  想重走这一段，得先停再重新给 Execute，不是再触发一次。")
    L.append("")
    L.append("前置条件（两条指令不一样）：")
    L.append("  共同  轴组组态正确；轴组已启用并处于 GroupStandby 或 GroupMoving；")
    L.append("        轴组中所有成员轴已经被使能")
    L.append("  仅绝对 轴组中的所有成员轴已回零（Homed=1）")
    L.append("  相对定位没有回零这一条，所以「相对能走、绝对不走」先看回零。")
    L.append("")
    L.append("辅助轴（official）：")
    L.append("  目标位置/位移是 ARRAY[0..3] of REAL，Array[0..2] 是 X/Y/Z，")
    L.append("  Array[3] 是辅助轴；只有 IRT 轴组与虚轴轴组支持辅助轴。")
    L.append("  辅助轴不参与空间轨迹合成，按比例严格随动。")
    L.append("  辅助轴有位移时执行辅助轴运动，FB 不会报错。")
    L.append("")
    L.append("本包不判：")
    L.append("  · PathChoice 四个取值各走哪条路径——官方给的是图")
    L.append("  · 3D 圆弧的姿态（法向量）——官方给的是图")
    L.append("  · 轴组两条指令怎么接 → g2_group_blend_check.py")
    L.append("  · 轴类型与五条不支持 → g2_motion_combo_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


DEMO_COLS = ["段号", "指令", "定义方式", "起点", "终点", "圆心", "半径",
             "经过点", "PathChoice", "轴组类型", "固件", "已回零", "加速度"]
DEMO_KEYS = ["seg", "cmd", "mode", "start", "end", "center", "radius",
             "via", "path_choice", "group", "fw", "homed", "acc"]


def _demo_rows() -> list[dict]:
    base = {"seg": "", "cmd": CMD_REL, "mode": MODE_CENTER, "start": "0,0",
            "end": "100,0", "center": "50,0", "radius": "", "via": "",
            "path_choice": "", "group": GROUP_IRT, "fw": "V3.3",
            "homed": "", "acc": "100"}

    def row(**kw) -> dict:
        m = dict(base)
        m.update(kw)
        return m

    return [
        # 干净三行：三种定义方式各一条
        row(seg="1"),
        row(seg="2", mode=MODE_RADIUS, radius="60", path_choice="0",
            group=GROUP_VIRT, homed=""),
        row(seg="3", cmd=CMD_ABS, mode=MODE_VIA, via="50,50", homed="是"),
        # CI0 坐标不是数字
        row(seg="4", start="0,零"),
        # CI1 版本墙
        row(seg="5", fw="V3.2"),
        # CI1 PTO 轴组
        row(seg="6", group=GROUP_PTO),
        # CI2 圆心法 d1 与 d2 差太多
        row(seg="7", center="30,0"),
        # CI3 半径不够
        row(seg="8", mode=MODE_RADIUS, radius="40", path_choice="0"),
        # CI4 三点共线
        row(seg="9", mode=MODE_VIA, via="50,0"),
        # CI5 半径法缺 PathChoice
        row(seg="10", mode=MODE_RADIUS, radius="60"),
        # CI6 绝对定位没回零
        row(seg="11", cmd=CMD_ABS, homed="否"),
        # CI7 加速度填 0
        row(seg="12", acc="0"),
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(DEMO_COLS)
    for r in _demo_rows():
        w.writerow([r[k] for k in DEMO_KEYS])
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="圆弧插补几何参数核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="算一段圆弧的几何")
    p_calc.add_argument("--mode", required=True, help="经过点 / 圆心 / 半径")
    p_calc.add_argument("--start", required=True, help="起点，如 0,0")
    p_calc.add_argument("--end", required=True, help="终点，如 100,0")
    p_calc.add_argument("--center", help="圆心（圆心法）")
    p_calc.add_argument("--via", help="经过点（经过点法）")
    p_calc.add_argument("--radius", help="半径（半径法）")
    p_calc.add_argument("--path-choice", help="PathChoice，0~3")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="圆弧插补参数表 CSV（半径、圆心、方向、公差）")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    if a.cmd == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.cmd == "calc":
        return _calc(a)

    rows, err = load_rows(Path(a.csv))
    if err:
        print(err, file=sys.stderr)
        return 3

    if a.map:
        print(_map_text())
        print()

    findings, blind = check(rows)

    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows))
    if findings:
        return 1
    return 2 if blind else 0


def _calc(a) -> int:
    mode, err = parse_mode(a.mode)
    if err:
        print(err, file=sys.stderr)
        return 3
    start, err = parse_point(a.start)
    if err:
        print(err, file=sys.stderr)
        return 3
    end, err = parse_point(a.end)
    if err:
        print(err, file=sys.stderr)
        return 3
    if len(start) != len(end):
        print("起点与终点的维数不一致——要么都写两维，要么都写三维",
              file=sys.stderr)
        return 3

    print(f"{MODE_ZH[mode]}：")
    print("")

    if mode == MODE_CENTER:
        if not a.center:
            print("圆心法要给 --center", file=sys.stderr)
            return 3
        center, err = parse_point(a.center)
        if err:
            print(err, file=sys.stderr)
            return 3
        if len(center) != len(start):
            print("圆心的维数与起点不一致", file=sys.stderr)
            return 3
        g = center_geometry(start, end, center)
        print(f"  d1 起点到圆心   {_fmt(g['d1'])}")
        print(f"  d2 终点到圆心   {_fmt(g['d2'])}")
        print(f"  差 |d1-d2|      {_fmt(g['diff'])}")
        print(f"  T=R/200         {_fmt(g['tol'])}（R 取 d1={_fmt(g['R'])}）")
        print(f"  弦长 |SE|       {_fmt(g['chord'])}")
        print("")
        if g["ok"]:
            print("  结论            终点在这个圆上，圆心法成立")
            return 0
        print("  结论            终点不在这个圆上——差超过 T，这一段没有唯一解")
        return 1

    if mode == MODE_RADIUS:
        if not a.radius:
            print("半径法要给 --radius", file=sys.stderr)
            return 3
        radius, err = parse_num(a.radius)
        if err:
            print(err, file=sys.stderr)
            return 3
        g = radius_geometry(start, end, radius)
        print(f"  弦长 |SE|       {_fmt(g['chord'])}")
        print(f"  半弦长 |SE|/2   {_fmt(g['need'])}")
        print(f"  半径 R          {_fmt(g['R'])}")
        print("")
        if not g["ok"]:
            print("  结论            半径比半弦长还短，这一段圆弧画不出来")
            return 1
        print(f"  结论            半径够，存在 {PATH_CHOICES} 条可能的路径")
        pc, err = parse_int(a.path_choice)
        if err:
            print(err, file=sys.stderr)
            return 3
        if pc is None:
            print("  PathChoice      没给——4 条路径里选不出走哪条，系统自己挑")
            return 1
        if not 0 <= pc < PATH_CHOICES:
            print(f"  PathChoice      填了 {pc}，超出 0~{PATH_CHOICES - 1}")
            return 3
        print(f"  PathChoice      {pc}（本包只判在 0~{PATH_CHOICES - 1} 之内，"
              f"不解释每一档走哪边——官方给的是图）")
        return 0

    if not a.via:
        print("经过点法要给 --via", file=sys.stderr)
        return 3
    via, err = parse_point(a.via)
    if err:
        print(err, file=sys.stderr)
        return 3
    if len(via) != len(start):
        print("经过点的维数与起点不一致", file=sys.stderr)
        return 3
    g = via_geometry(start, via, end)
    print(f"  夹角正弦        {g['sin']:.6e}")
    print(f"  共线阈值        {COLLINEAR_SIN:g}（本包工程判断，官方没写）")
    if g["R"] is None:
        print("  外接圆半径      无（三点共线）")
    else:
        print(f"  外接圆半径      {_fmt(g['R'])}")
    print(f"  弦长 |SE|       {_fmt(g['chord'])}")
    print("")
    if g["ok"]:
        print("  结论            三点定唯一一个圆，经过点法成立")
        return 0
    print("  结论            三点共线，没有唯一的圆（半径趋向无穷大）")
    return 1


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
