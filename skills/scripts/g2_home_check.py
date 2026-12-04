#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_home_check.py — S7-200 SMART G2 回原点（MC_Home）的建立条件核对（离线只读）。

一句话：包内三层都碰过回零，**没有一处管「这一条回零命令建不立得起来」**：

| 工具 | 管什么 |
|---|---|
| `g2_arc_geom_check.py` | 绝对位置指令要多一条「已回零」（只判那一条前提） |
| `g2_sync_check.py` | 齿轮同步时不要在主轴上调 `MC_Home`（只提醒危险） |
| `g2_probe_check.py` | 探针前置条件里的「已回零」（只看 Homed 置没置位） |
| `motion_check.py` | 错误码表（本工具只引用回零相关的几句） |

改动前 `grep` 确认：`HomeMode`、`MC_HomeDirect`、`被动回零` 在包里
**零命中**，`MC_Home` 只出现在 FB 类型清单与「不要在主轴上回零」那句提醒里——
**知道有这么一条指令，不知道它的三种 Mode 各干什么、哪一种只认哪种轴**。

现场的真实形态是四条：**回零后位置不对**（Mode 0 与 1 搞反）、
**上电就得重新回零**（不知道哪些轴的回零状态会丢）、
**主动回零撞限位就停机报错**（没勾「触碰硬件限位后自动回转」）、
**逼近速度比回零速度还快**（官方要求前者必须小于后者）。
四条里有两条不报错。

两条官方来源（西门子下载中心，均为 2026-11-11）：
  《S7-200 SMART G2 基本指令-MC_Home》        materialaggregation_5709
  《S7-200 SMART G2 IRT轴回原点设置》         materialaggregation_5630

用法
----
    python g2_home_check.py map
    python g2_home_check.py calc --mode 1 --current 120 --position -20
    python g2_home_check.py calc --mode 0 --position 400 --modulo 360
    python g2_home_check.py retain --axis PTO
    python g2_home_check.py demo
    python g2_home_check.py check 回零表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字、轴认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 轴类型, Mode, Position, 轴状态, 轴组使能, 模长,
    回零方式, 回零速度, 逼近速度, 原点偏移, 限位回转, 原点检测方向, 原点信号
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
CMD_HOME = "MC_Home"
CMD_CFG = "主动回零"
CMDS = (CMD_HOME, CMD_CFG)
CMD_ZH = {
    CMD_HOME: "回原点调用",
    CMD_CFG: "主动回零组态",
}

AX_IRT = "IRT"
AX_PTO = "PTO"
AX_VIRT = "虚轴"
AX_ENC = "编码器"
AXES = (AX_IRT, AX_PTO, AX_VIRT, AX_ENC)

# official：Mode 只有 0 / 1 / 3，没有 2
MODE_ABS = 0
MODE_REL = 1
MODE_ACTIVE = 3
MODES = (MODE_ABS, MODE_REL, MODE_ACTIVE)
MODE_ZH = {
    MODE_ABS: "绝对式直接回零",
    MODE_REL: "相对式直接回零",
    MODE_ACTIVE: "主动回零",
}

# official：Mode=3 只支持 PTO 轴和 IRT 轴
MODE3_AXES = (AX_IRT, AX_PTO)

# official：四种回零方式（IRT 轴回原点设置那一页）
HOME_SERVO = "伺服零位"
HOME_DOG_SERVO = "挡块+伺服零位"
HOME_DI = "数字量"
HOME_DOG_DI = "挡块+数字量"
HOMINGS = (HOME_SERVO, HOME_DOG_SERVO, HOME_DI, HOME_DOG_DI)
# 前两种要伺服驱动器给零位信号，只有 IRT 轴成立
HOMINGS_NEED_SERVO = (HOME_SERVO, HOME_DOG_SERVO)
# 后两种用 PLC 侧数字量输入
HOMINGS_NEED_DI = (HOME_DI, HOME_DOG_DI)

# 轴状态
STATE_DISABLED = "DISABLED"
STATE_STANDBY = "STANDBY"
STATE_STANDSTILL = "STANDSTILL"
STATE_MOVING = ("DISCRETEMOTION", "CONTINUOUSMOTION", "HOMING",
                "SYNCHRONIZEDMOTION")
STATE_ERROR = "ERRORSTOP"
STATE_ZH = {
    "DISABLED": "Disabled（未使能）",
    "STANDBY": "Standby（已使能、无运动）",
    "STANDSTILL": "StandStill（静止）",
    "DISCRETEMOTION": "DiscreteMotion（离散运动）",
    "CONTINUOUSMOTION": "ContinuousMotion（连续运动）",
    "SYNCHRONIZEDMOTION": "SynchronizedMotion（同步运动）",
    "HOMING": "Homing（回零中）",
    "STOPPING": "Stopping（停止中）",
    "ERRORSTOP": "ErrorStop（错误停止）",
}

# official：回零状态保持表（5709 那一页的两张表）
# (轴型键, 触发事件) -> (回零状态, 轴位置)
RETAIN = {
    AX_PTO: (
        ("MC_Power OFF", "丢失", "保持"),
        ("CPU STOP -> RUN", "丢失", "重置"),
        ("重新执行 MC_Home 但未完成", "丢失", "根据实际位置变化"),
        ("PLC 断电", "丢失", "重置"),
        ("程序下载", "丢失", "重置"),
    ),
    AX_VIRT: (
        ("MC_Power OFF", "保持", "保持"),
        ("CPU STOP -> RUN", "保持", "保持"),
        ("重新执行 MC_Home 但未完成", "丢失", "保持"),
        ("PLC 断电", "丢失", "重置"),
        ("程序下载", "丢失", "重置"),
    ),
    AX_ENC: (
        ("MC_Power OFF", "保持", "保持"),
        ("CPU STOP -> RUN", "保持", "保持"),
        ("重新执行 MC_Home 但未完成", "丢失", "根据实际位置变化"),
        ("PLC 断电", "丢失", "重置"),
        ("程序下载", "丢失", "重置"),
    ),
    "IRT-增量": (
        ("MC_Power OFF", "保持", "保持"),
        ("CPU STOP -> RUN", "保持", "保持"),
        ("重新执行 MC_Home 但未完成", "丢失", "根据实际位置变化"),
        ("PLC 断电/伺服断联", "丢失",
         "增量式：不确定的值；单圈绝对值：按实际位置变化，溢出后不可靠"),
        ("程序下载", "丢失", "保持"),
    ),
    "IRT-多圈": (
        ("MC_Power OFF", "保持", "保持"),
        ("CPU STOP -> RUN", "保持", "保持"),
        ("重新执行 MC_Home 但未完成", "丢失", "根据实际位置变化"),
        ("PLC 断电/伺服断联", "保持", "保持"),
        ("程序下载", "保持", "保持"),
    ),
}

CHECK_CODES = ("HM0", "HM1", "HM2", "HM3", "HM4", "HM5", "HM6", "HM7",
               "HM8", "HM9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["HM7"] = "WARN"
SEVERITY["HM8"] = "WARN"
SEVERITY["HM9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

BOUNDARY = [
    "只判这一行回零参数自不自洽，不读工程、不连设备、不改轴组态与向导参数",
    "主动回原点的四种方式这一页只对 IRT 轴写了，PTO 的组态页本包未收录，"
    "PTO 行不套这四种方式",
    "轴类型与功能的完整矩阵归 g2_motion_combo_check.py",
    "错误码含义归 motion_check.py，本工具只引用回零相关的几句",
    "绝对定位前要不要回零归 g2_arc_geom_check.py，本工具只看 Homed 置没置位",
    "同步时不要在主轴上调 MC_Home 归 g2_sync_check.py",
    "回零的实际行程、挡块位置、限位在哪里、编码器零位信号有没有，"
    "离线都看不到",
    "本工具不改工程、不生成组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "axis": ("axis", "轴类型", "轴种类", "轴型"),
    "mode": ("mode", "模式", "回零模式", "回原点模式", "mode值"),
    "position": ("position", "位置值", "位置", "目标位置", "原点位置"),
    "state": ("state", "轴状态", "状态", "轴状态机"),
    "group": ("group", "轴组使能", "被轴组使能", "轴组", "组使能"),
    "modulo": ("modulo", "模长", "循环周期", "模数", "模长值"),
    "homing": ("homing", "回零方式", "回原点方式", "找原点方式", "方式"),
    "speed": ("speed", "回零速度", "寻找速度", "搜索速度"),
    "approach": ("approach", "逼近速度", "接近速度", "爬行速度"),
    "offset": ("offset", "原点偏移", "偏移", "参考点偏移", "原点偏移量"),
    "limit_turn": ("limit_turn", "限位回转", "触碰限位后自动回转",
                   "自动回转", "限位后反转"),
    "edge": ("edge", "原点检测方向", "检测方向", "有效边沿", "边沿"),
    "signal": ("signal", "原点信号", "信号", "原点输入", "输入点"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已使能", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, ("指令没填——这一列要么写 MC_Home（调用），要么写 "
                      "主动回零（组态行）")
    u = _up(s).replace("_", "").replace("-", "")
    if u in ("MCHOME", "HOME", "回原点", "回零", "回原点调用"):
        return CMD_HOME, None
    if u in ("主动回零", "主动回原点", "组态", "回零组态", "主动回零组态"):
        return CMD_CFG, None
    return None, (f"指令「{s}」认不出——只认 MC_Home（回原点调用）与 "
                  f"主动回零（组态行）")


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "轴类型没填"
    u = _up(s)
    table = {
        "IRT": AX_IRT, "IRT轴": AX_IRT, "PNIRT": AX_IRT,
        "PROFINETIRT": AX_IRT, "等时": AX_IRT,
        "PTO": AX_PTO, "PTO轴": AX_PTO, "脉冲": AX_PTO, "脉冲轴": AX_PTO,
        "虚轴": AX_VIRT, "虚拟": AX_VIRT, "虚拟轴": AX_VIRT, "VIRTUAL": AX_VIRT,
        "编码器": AX_ENC, "编码器轴": AX_ENC, "ENCODER": AX_ENC,
    }
    v = table.get(u)
    if v is None:
        return None, f"轴类型「{s}」认不出——只认 IRT / PTO / 虚轴 / 编码器"
    return v, None


def parse_mode(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "0": MODE_ABS, "绝对": MODE_ABS, "绝对式": MODE_ABS,
        "绝对直接": MODE_ABS, "直接绝对": MODE_ABS,
        "1": MODE_REL, "相对": MODE_REL, "相对式": MODE_REL,
        "相对直接": MODE_REL, "直接相对": MODE_REL,
        "3": MODE_ACTIVE, "主动": MODE_ACTIVE, "主动回零": MODE_ACTIVE,
        "主动回原点": MODE_ACTIVE,
    }
    v = table.get(u)
    if v is None:
        return None, (f"Mode「{s}」认不出——只认 0（绝对式直接回零）、"
                      f"1（相对式直接回零）、3（主动回零）；"
                      f"官方没有 Mode=2")
    return v, None


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", s):
        return None, f"「{s}」不是数字"
    return float(s), None


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in YES:
        return True
    if s in NO:
        return False
    return None


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    alias = {
        "DISABLED": "DISABLED", "禁用": "DISABLED", "未使能": "DISABLED",
        "STANDBY": "STANDBY", "待机": "STANDBY",
        "STANDSTILL": "STANDSTILL", "静止": "STANDSTILL",
        "静止状态": "STANDSTILL",
        "DISCRETEMOTION": "DISCRETEMOTION", "离散运动": "DISCRETEMOTION",
        "CONTINUOUSMOTION": "CONTINUOUSMOTION", "连续运动": "CONTINUOUSMOTION",
        "SYNCHRONIZEDMOTION": "SYNCHRONIZEDMOTION",
        "同步运动": "SYNCHRONIZEDMOTION",
        "HOMING": "HOMING", "回零中": "HOMING", "回原点中": "HOMING",
        "STOPPING": "STOPPING", "停止中": "STOPPING",
        "ERRORSTOP": "ERRORSTOP", "错误停止": "ERRORSTOP",
        "错误停机": "ERRORSTOP",
    }
    v = alias.get(u)
    if v is None:
        return None, (f"轴状态「{s}」认不出——写 Disabled / Standby / "
                      f"StandStill / DiscreteMotion / ContinuousMotion / "
                      f"SynchronizedMotion / Homing / Stopping / ErrorStop")
    return v, None


def parse_homing(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s).replace("＋", "+")
    table = {
        "伺服零位": HOME_SERVO, "伺服零位信号": HOME_SERVO,
        "零位信号": HOME_SERVO, "编码器零位": HOME_SERVO,
        "伺服": HOME_SERVO,
        "挡块+伺服零位": HOME_DOG_SERVO, "参考挡块+伺服零位": HOME_DOG_SERVO,
        "挡块+零位": HOME_DOG_SERVO, "参考挡块+零位信号": HOME_DOG_SERVO,
        "数字量": HOME_DI, "数字量输入": HOME_DI, "开关": HOME_DI,
        "原点开关": HOME_DI,
        "挡块+数字量": HOME_DOG_DI, "参考挡块+数字量": HOME_DOG_DI,
        "挡块+开关": HOME_DOG_DI, "参考挡块+数字量输入": HOME_DOG_DI,
    }
    v = table.get(u)
    if v is None:
        return None, (f"回零方式「{s}」认不出——只认伺服零位、"
                      f"挡块+伺服零位、数字量、挡块+数字量")
    return v, None


def parse_edge(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in ("上升沿", "上升", "上升缘", "RISE", "RISING", "0"):
        return "上升沿", None
    if u in ("下降沿", "下降", "下降缘", "FALL", "FALLING", "1"):
        return "下降沿", None
    return None, f"原点检测方向「{s}」认不出——只认上升沿与下降沿"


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
    for n in ("cmd", "axis"):
        if n not in mapping.values():
            return [], ("表头里至少要有「指令」「轴类型」两列"
                        f"（别名见文件头注释）。认出来的列："
                        f"{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}

        cmd, cmd_err = parse_cmd(g.get("cmd"))
        axis, axis_err = parse_axis(g.get("axis"))
        mode, mode_err = parse_mode(g.get("mode"))
        pos, pos_err = parse_num(g.get("position"))
        state, state_err = parse_state(g.get("state"))
        modulo, modulo_err = parse_num(g.get("modulo"))
        homing, homing_err = parse_homing(g.get("homing"))
        speed, speed_err = parse_num(g.get("speed"))
        appr, appr_err = parse_num(g.get("approach"))
        offset, offset_err = parse_num(g.get("offset"))
        edge, edge_err = parse_edge(g.get("edge"))

        errs = [e for e in (cmd_err, axis_err, mode_err, pos_err, state_err,
                            modulo_err, homing_err, speed_err, appr_err,
                            offset_err, edge_err) if e]

        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": cmd,
            "axis_raw": _s(g.get("axis")),
            "axis": axis,
            "mode": mode, "mode_raw": _s(g.get("mode")),
            "pos": pos, "pos_raw": _s(g.get("position")),
            "state": state, "state_raw": _s(g.get("state")),
            "group": parse_bool(g.get("group")),
            "group_raw": _s(g.get("group")),
            "modulo": modulo, "modulo_raw": _s(g.get("modulo")),
            "homing": homing, "homing_raw": _s(g.get("homing")),
            "speed": speed, "speed_raw": _s(g.get("speed")),
            "appr": appr, "appr_raw": _s(g.get("approach")),
            "offset": offset, "offset_raw": _s(g.get("offset")),
            "limit_turn": parse_bool(g.get("limit_turn")),
            "edge": edge, "edge_raw": _s(g.get("edge")),
            "signal_raw": _s(g.get("signal")),
            "err": (errs[0] if errs else None),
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


def _fmt(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v:g}"


def _wrong_params(r: dict) -> list[str]:
    """这一条指令没有、但这一行填了的参数。"""
    bad = []
    if r["cmd"] == CMD_HOME:
        for key, label in (("homing_raw", "回零方式（那是主动回零组态行的事，"
                                          "MC_Home 只看 Mode 与 Position）"),
                           ("speed_raw", "回零速度（在轴向导里组态，"
                                         "不是 MC_Home 的引脚）"),
                           ("appr_raw", "逼近速度（同上）"),
                           ("offset_raw", "原点偏移（同上）"),
                           ("signal_raw", "原点信号（同上）")):
            if r[key]:
                bad.append(label)
    else:
        if r["mode_raw"]:
            bad.append("Mode（主动回零就是 Mode=3 那一档，组态行不填 Mode）")
        if r["pos_raw"]:
            bad.append("Position（组态行不填位置值，回零后定位到哪儿由 "
                       "MC_Home 的 Position 给）")
    return bad


def verdict(r: dict) -> str:
    """一句话结论，给一览用。"""
    if r["err"]:
        return "认不出"
    what = CMD_ZH[r["cmd"]]
    mode = ""
    if r["mode"] is not None:
        mode = f" {MODE_ZH[r['mode']]}"
    pos = f" 位置{_fmt(r['pos'])}" if r["pos"] is not None else ""
    homing = f" {r['homing']}" if r["homing"] else ""
    sp = ""
    if r["speed"] is not None or r["appr"] is not None:
        sp = f" 速度{_fmt(r['speed'])}→{_fmt(r['appr'])}"
    return f"{r['axis_raw']} {what}{mode}{pos}{homing}{sp}"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_state = 0
    no_group = 0
    no_edge = 0
    no_signal = 0
    no_speed = 0
    no_mode = 0
    pto_cfg = 0

    for r in rows:
        if r["err"]:
            _add(findings, "HM0", _label(r), r["err"])
            continue

        bad = _wrong_params(r)
        if bad:
            _add(findings, "HM0", _label(r),
                 "；".join(bad) + "——填给一条没有这个引脚的指令，"
                 "系统不会读它，但人会以为它生效了")
            continue

        # ---- HM1 Mode=3 的轴类型墙
        if r["cmd"] == CMD_CFG and r["axis"] not in MODE3_AXES:
            _add(findings, "HM1", _label(r),
                 f"{r['axis_raw']} 不能主动回零——官方「模式 3 只支持 PTO 轴和"
                 f" IRT 轴」，所以这一轴类型上没有「主动回原点」这一档，"
                 f"组态行也就不成立")
            continue
        if r["cmd"] == CMD_HOME and r["mode"] == MODE_ACTIVE \
                and r["axis"] not in MODE3_AXES:
            _add(findings, "HM1", _label(r),
                 f"Mode=3（主动回零）用在 {r['axis_raw']} 上——官方「模式 3 "
                 f"只支持 PTO 轴和 IRT 轴」，虚轴与编码器轴只能走 Mode 0 与 1")
            continue

        # ---- HM2 轴组使能
        if r["group"] is True:
            _add(findings, "HM2", _label(r),
                 f"轴已被轴组使能——官方前置条件里「轴未被轴组使能」是模式 0、"
                 f"1、3 都要求的一条；被轴组占着的时候回零会报错，"
                 f"要先解除轴组")
            continue
        if r["group"] is None:
            no_group += 1

        # ---- HM3 轴状态
        if r["cmd"] == CMD_HOME:
            if r["mode"] in (MODE_ABS, MODE_REL):
                if r["state"] in STATE_MOVING or r["state"] == STATE_ERROR:
                    zh = STATE_ZH.get(r["state"], r["state"])
                    _add(findings, "HM3", _label(r),
                         f"轴状态是 {zh}——官方对模式 0 与 1 的状态要求是"
                         f"「其他轴：必须处于未使能状态或静止状态"
                         f"（Axis_Status.Disabled =TRUE or "
                         f"Axis_Status.StandStill = TRUE）」，运动中或错误"
                         f"停止下回零会失败")
                    continue
                if r["state"] is None:
                    no_state += 1
            elif r["mode"] == MODE_ACTIVE:
                if r["state"] in STATE_MOVING or r["state"] == STATE_ERROR:
                    zh = STATE_ZH.get(r["state"], r["state"])
                    _add(findings, "HM3", _label(r),
                         f"轴状态是 {zh}——官方对主动回零的要求是「轴必须处于"
                         f"静止状态（Axis_Status=StandStill）」，而且"
                         f"「相关的 PTO 轴和 IRT 轴都必须处于静止状态"
                         f"(Axis_Status.StandStill = TRUE)」")
                    continue
                if r["state"] in (STATE_DISABLED, STATE_STANDBY):
                    no_state += 1
                elif r["state"] is None:
                    no_state += 1
            else:
                no_mode += 1
        else:
            # 组态行：只看速度与方式，轴状态不判（组态时轴可以不动，
            # 官方这一页也没给组态阶段的状态要求）
            pass

        # ---- HM4 逼近速度必须小于回零速度
        if r["cmd"] == CMD_CFG:
            if r["speed"] is not None and r["appr"] is not None:
                if r["appr"] >= r["speed"]:
                    _add(findings, "HM4", _label(r),
                         f"逼近速度 {_fmt(r['appr'])} 不小于回零速度 "
                         f"{_fmt(r['speed'])}——官方「「逼近速度」要小于"
                         f"「回零速度」」，反了的话最后那一段接近会以更快"
                         f"的速度冲过去，定位精度全丢")
                    continue
            elif r["speed"] is None or r["appr"] is None:
                no_speed += 1

        # ---- HM5 数字量方式要输入点与检测方向
        if r["cmd"] == CMD_CFG and r["homing"] in HOMINGS_NEED_DI:
            if not r["signal_raw"]:
                _add(findings, "HM5", _label(r),
                     f"回零方式是「{r['homing']}」却没给原点信号输入点——"
                     f"官方这一档的输入信号是「选择原点信号」，"
                     f"用数字量输入做原点信号时没有输入点就无从搜索")
                continue
            if r["edge"] is None:
                no_edge += 1
        elif r["cmd"] == CMD_CFG and r["homing"] in HOMINGS_NEED_SERVO:
            if r["signal_raw"]:
                no_signal += 1

        # ---- HM6 伺服零位只对 IRT 成立
        if r["cmd"] == CMD_CFG:
            if r["axis"] != AX_IRT:
                if r["homing"] in HOMINGS_NEED_SERVO:
                    _add(findings, "HM6", _label(r),
                         f"回零方式「{r['homing']}」要伺服驱动器给零位信号，"
                         f"而 {r['axis_raw']} 后面没有伺服驱动器——这一页"
                         f"（IRT轴回原点设置）的四种方式都是围绕伺服与"
                         f"驱动器零位写的")
                    continue
                # PTO 的数字量方式：官方没收录 PTO 的组态页，不外推
                pto_cfg += 1
                continue

        # ---- HM7 模态轴的 Position 会被折进模数范围
        if r["cmd"] == CMD_HOME and r["modulo"] is not None:
            if r["pos"] is not None and (r["pos"] < 0
                                         or r["pos"] >= r["modulo"]):
                _add(findings, "HM7", _label(r),
                     f"模态轴（模长 {_fmt(r['modulo'])}）的 Position 填了 "
                     f"{_fmt(r['pos'])}——官方「对于模态轴，MC_Home 对 "
                     f"Position 引脚的值进行转换以处于模数范围内，"
                     f"然后将其设置为轴位置」，所以填的值和生效的值不是"
                     f"一回事")
                continue

        # ---- HM8 Mode=1 且 Position=0，等于没偏移
        if r["cmd"] == CMD_HOME and r["mode"] == MODE_REL \
                and r["pos"] == 0:
            _add(findings, "HM8", _label(r),
                 f"Mode=1（相对式直接回零）的 Position 填的是 0——"
                 f"官方「Mode=1 时，轴的位置等于当前轴位置 + 参数 Position "
                 f"的值」，加 0 等于什么都没改，回零会「成功」但位置没变")
            continue

        # ---- HM9 限位回转没勾
        if r["cmd"] == CMD_CFG and r["limit_turn"] is False:
            _add(findings, "HM9", _label(r),
                 f"「触碰硬件限位后自动回转」没勾——官方「勾选后，在搜索"
                 f"原点信号的过程中，如果触发了硬件限位，轴会自动反向继续"
                 f"搜索。否则，轴会停止，指令报错」，现场表现为"
                 f"「回零跑一半停了、还报了个错」")
            continue

    if no_mode:
        blind.append(f"有 {no_mode} 行没给 Mode——0、1、3 三种模式的"
                     f"前置条件与后果都不一样，没给就判不了")
    if no_state:
        blind.append(f"有 {no_state} 行没给轴状态（或给的是官方没写判法的"
                     f"那几档）——模式 0 与 1 要求「未使能或静止」、"
                     f"主动回零要求「静止」")
    if no_group:
        blind.append(f"有 {no_group} 行没说轴有没有被轴组使能——"
                     f"「轴未被轴组使能」是三种模式都要求的前置条件")
    if no_speed:
        blind.append(f"有 {no_speed} 行没同时给回零速度与逼近速度——"
                     f"「逼近速度要小于回零速度」这条判不了")
    if no_edge:
        blind.append(f"有 {no_edge} 行是数字量方式但没给原点检测方向——"
                     f"官方「有效的输入信号有两个边沿，指定其中一个边沿"
                     f"作为原点信号」")
    if no_signal:
        blind.append(f"有 {no_signal} 行是伺服零位方式却填了原点信号——"
                     f"这一档的原点信号由驱动器给，PLC 侧不该有输入点，"
                     f"填了是不是多配了要看组态")
    if pto_cfg:
        blind.append(f"有 {pto_cfg} 行是 PTO 的主动回零组态——那一页本包"
                     f"未收录，四种方式不往 PTO 外推")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"回原点核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一条回零是怎么配的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 12)}"
                 f"{verdict(r)}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>3}] {f['severity']:<5} {f['where']} —— "
                     f"{f['text']}")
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
    L.append("回原点（MC_Home）总账")
    L.append("=" * 56)
    L.append("")
    L.append("一句话（official）：「直接设置轴位置或者通过搜索参考点的方式")
    L.append("回原点，将 CPU 中的轴位置与实际的轴位置进行匹配。」")
    L.append("使用要点：「在轴做绝对位置定位前必须要触发 MC_Home 指令。」")
    L.append("")
    L.append("三个 Mode（official）：")
    L.append("  Mode=0  绝对式直接回零点，轴的位置值为参数 Position 的值")
    L.append("  Mode=1  相对式直接回零点，轴的位置等于当前轴位置 + Position")
    L.append("  Mode=3  主动回零点，轴的位置值为 Position 的值，")
    L.append("          回零参数在目标轴的向导中进行设置")
    L.append("  注意：官方只给了 0 / 1 / 3，没有 Mode=2。")
    L.append("")
    L.append("三个 Mode 的适用轴（official）：")
    L.append("  Mode=0  适用于所有轴")
    L.append("  Mode=1  适用于所有轴")
    L.append("  Mode=3  只支持 PTO 轴和 IRT 轴")
    L.append("  而且「执行主动回原点之前，必须在轴「主动回原点」页面中")
    L.append("  正确组态参数且相关的 PTO 轴和 IRT 轴都必须处于静止状态")
    L.append("  (Axis_Status.StandStill = TRUE)」。")
    L.append("")
    L.append("Position 的含义随 Mode 变（official）：")
    L.append("  Mode=1  对当前轴位置偏移 Position 后作为绝对位置")
    L.append("  Mode=0、3  轴的绝对位置值")
    L.append("  所以 Mode=1 填 0 等于「位置不变」——回零会成功，位置没动。")
    L.append("")
    L.append("模态轴（official）：")
    L.append("  「对于模态轴，MC_Home 对 Position 引脚的值进行转换以处于")
    L.append("  模数范围内，然后将其设置为轴位置。」")
    L.append("  所以模长 360 上填 400，生效的是 40。")
    L.append("")
    L.append("前置条件（official）：")
    L.append("  绝对直接回零（模式 0）与相对直接回零（模式 1）：")
    L.append("    轴已正确组态 / 轴已启用 / 轴未被轴组使能")
    L.append("    编码器轴：必须处于使能状态(Axis_Status.ENC_Enable = TRUE)")
    L.append("    其他轴：必须处于未使能状态或静止状态")
    L.append("            (Axis_Status.Disabled =TRUE or")
    L.append("             Axis_Status.StandStill = TRUE)")
    L.append("  主动回零（模式 3）：")
    L.append("    支持 PTO 轴和 IRT 轴 / 轴未被轴组使能")
    L.append("    轴必须处于静止状态（Axis_Status=StandStill）")
    L.append("")
    L.append("IRT 轴主动回原点的四种方式（official）：")
    L.append("  1 使用来自伺服驱动器的零位信号")
    L.append("  2 使用参考挡块及来自伺服驱动器的零位信号")
    L.append("  3 使用数字量输入作为原点信号")
    L.append("  4 使用参考挡块及数字量输入作为原点信号")
    L.append("")
    L.append("四种方式的回零顺序（official，注意第一步用的是哪个速度）：")
    L.append("  方式 1  逼近速度在逼近方向搜零位信号 → 检测到 →")
    L.append("          回零速度运动到原点位置")
    L.append("          （这一档第一步就是逼近速度，没有回零速度的搜索段）")
    L.append("  方式 2  回零速度沿回零方向搜挡块上升沿 → 逼近速度在逼近")
    L.append("          方向搜零位信号 → 回零速度运动到原点位置")
    L.append("  方式 3  回零速度沿回零方向搜原点信号上升沿 → 逼近速度在")
    L.append("          逼近方向搜原点信号下降沿 → 回零速度运动到原点位置")
    L.append("  方式 4  回零速度沿回零方向搜挡块上升沿 → 逼近速度在逼近")
    L.append("          方向搜原点信号 → 回零速度运动到原点位置")
    L.append("")
    L.append("组态项（official）：")
    L.append("  回零方向        搜索原点信号的初始运动方向")
    L.append("  逼近方向        最后接近原点信号的方向")
    L.append("  触碰硬件限位后自动回转  勾选则撞限位后自动反向继续搜索；")
    L.append("                  否则轴停止、指令报错")
    L.append("  回零速度        搜索原点信号的速度")
    L.append("  逼近速度        搜到原点信号后立刻以逼近速度继续运行、")
    L.append("                  并以逼近方向再次接近；")
    L.append("                  「逼近速度」要小于「回零速度」")
    L.append("  原点偏移        最终原点位置与原点信号的偏移；为 0 时重合")
    L.append("  原点检测方向    有效输入信号有两个边沿，指定其中一个作为")
    L.append("                  原点信号")
    L.append("")
    L.append("零位信号与原点信号不是一回事（official）：")
    L.append("  零位信号  通常由增量式编码器产生，每转一圈一个，")
    L.append("            在回零过程中可以当作高精度的原点信号")
    L.append("  原点信号  定位系统原点的基准位置，可以是参考挡块信号的")
    L.append("            某个边沿，也可以是高精度的零位信号")
    L.append("")
    L.append("回零状态保持（official，retain 子命令看单轴）：")
    L.append("  PTO 轴在 MC_Power OFF 后就丢回零状态、轴位置保持；")
    L.append("  CPU STOP->RUN、PLC 断电、程序下载都会丢且轴位置重置。")
    L.append("  虚轴与编码器轴在 MC_Power OFF 与 CPU STOP->RUN 下都保持。")
    L.append("  IRT 轴（增量式与单圈绝对值）除了断电与未完成的回零之外都保持；")
    L.append("  IRT 轴（多圈绝对值）连 PLC 断电与程序下载都保持。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 回零的实际行程、挡块位置、限位在哪里、零位信号有没有")
    L.append("  · PTO 的主动回原点组态（那一页本包未收录，四种方式不往外推）")
    L.append("  · 轴类型与功能的完整矩阵 → g2_motion_combo_check.py")
    L.append("  · 绝对定位前要不要回零 → g2_arc_geom_check.py")
    L.append("  · 同步时不要在主轴上调 MC_Home → g2_sync_check.py")
    L.append("  · 错误码含义 → motion_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- calc
def _calc(a) -> int:
    mode, err = parse_mode(a.mode)
    if err:
        print(err, file=sys.stderr)
        return 3
    if mode is None:
        print("要给 --mode（0 绝对式直接回零 / 1 相对式直接回零 / "
              "3 主动回零）", file=sys.stderr)
        return 3
    pos, e1 = parse_num(a.position)
    cur, e2 = parse_num(a.current)
    mod, e3 = parse_num(a.modulo)
    for e in (e1, e2, e3):
        if e:
            print(e, file=sys.stderr)
            return 3
    if pos is None:
        print("要给 --position（Position 引脚的值）", file=sys.stderr)
        return 3
    if mod is not None and mod <= 0:
        print(f"模长要给正数，收到 {mod:g}", file=sys.stderr)
        return 3

    L: list[str] = []
    L.append(f"Mode={mode}（{MODE_ZH[mode]}）")
    if mode == MODE_REL:
        if cur is None:
            print("Mode=1 要知道当前轴位置，请给 --current", file=sys.stderr)
            return 3
        result = cur + pos
        L.append(f"  当前位置 {_fmt(cur)} + Position {_fmt(pos)} = "
                 f"{_fmt(result)}")
        L.append("  官方「Mode=1 时，轴的位置等于当前轴位置 + 参数 Position"
                 " 的值」")
        if pos == 0:
            L.append("  Position 填 0 等于什么都没改：回零会「成功」，"
                     "位置还是原来的")
    else:
        result = pos
        L.append(f"  回零后轴位置 = Position = {_fmt(pos)}")
        L.append("  官方「Mode=0、3 时，轴的绝对位置值」")
    if mod is not None:
        folded = result % mod
        L.append(f"  模态轴（模长 {_fmt(mod)}）：生效值 {_fmt(folded)}")
        if folded != result:
            L.append(f"  {_fmt(result)} 被折进模数范围——官方「对于模态轴，"
                     f"MC_Home 对 Position 引脚的值进行转换以处于模数"
                     f"范围内」")
        else:
            L.append("  填的值本来就在模数范围里，不会被折")
    print("\n".join(L))
    return 0


def _retain(a) -> int:
    key, err = parse_axis(a.axis)
    if err:
        print(err, file=sys.stderr)
        return 3
    if key is None:
        print("要给 --axis（IRT / PTO / 虚轴 / 编码器；IRT 还可以写 "
              "IRT-多圈）", file=sys.stderr)
        return 3
    if key == AX_IRT:
        key = "IRT-增量" if a.multi is None else ("IRT-多圈" if a.multi
                                                 else "IRT-增量")
    table = RETAIN.get(key)
    if table is None:
        print(f"「{a.axis}」认不出——IRT 要区分增量式/单圈与多圈，"
              f"用 --multi 选", file=sys.stderr)
        return 3
    L: list[str] = []
    L.append(f"{key} 轴的回零状态保持（official）")
    L.append("=" * 56)
    L.append(f"  {'触发事件':<26}{'回零状态':<8}轴位置")
    for event, flag, pos in table:
        L.append(f"  {_pad(event, 26)}{_pad(flag, 8)}{pos}")
    L.append("")
    if key == AX_PTO:
        L.append("  PTO 轴是最脆的一档：MC_Power OFF 就丢回零状态，"
                 "所以「停机再开就得重新回零」。")
    elif key == "IRT-多圈":
        L.append("  多圈绝对值编码器连断电与程序下载都保持，"
                 "这是它贵的地方。")
    elif key == "IRT-增量":
        L.append("  增量式编码器断电后位置不确定，单圈绝对值按实际位置"
                 "变化、但内部计数溢出后不可靠。")
    L.append("")
    L.append("官方原话：「回零状态」与「轴位置」是两列，别混——")
    L.append("丢了回零状态不等于轴位置也变了。")
    print("\n".join(L))
    return 0


# ---------------------------------------------------------------- demo
DEMO_COLS = ["段号", "指令", "轴类型", "Mode", "Position", "轴状态",
             "轴组使能", "模长", "回零方式", "回零速度", "逼近速度",
             "原点偏移", "限位回转", "原点检测方向", "原点信号"]
DEMO_KEYS = ["seg", "cmd", "axis", "mode", "position", "state", "group",
             "modulo", "homing", "speed", "approach", "offset",
             "limit_turn", "edge", "signal"]


def _demo_rows() -> list[dict]:
    def home(**kw):
        base = dict.fromkeys(DEMO_KEYS, "")
        base.update(seg="", cmd=CMD_HOME, axis=AX_IRT, mode="0",
                    position="0", state="StandStill", group="否",
                    modulo="", homing="", speed="", approach="", offset="",
                    limit_turn="", edge="", signal="")
        base.update(kw)
        return base

    def cfg(**kw):
        base = dict.fromkeys(DEMO_KEYS, "")
        base.update(seg="", cmd=CMD_CFG, axis=AX_IRT, mode="", position="",
                    state="", group="否", modulo="", homing=HOME_DOG_SERVO,
                    speed="50", approach="5", offset="10", limit_turn="是",
                    edge="上升沿", signal="")
        base.update(kw)
        return base

    return [
        # 干净：Mode=0 直接设位置
        home(seg="1"),
        # 干净：Mode=1 相对偏移
        home(seg="2", mode="1", position="-20"),
        # 干净：Mode=3 主动回零
        home(seg="3", mode="3", position="0"),
        # 干净：IRT 主动回零组态（挡块+伺服零位）
        cfg(seg="4"),
        # 干净：数字量方式，给了输入点与检测方向
        cfg(seg="5", homing=HOME_DI, signal="I0.3", edge="下降沿"),
        # HM0 Mode 填 2（官方没有这一档）
        home(seg="6", mode="2"),
        # HM0 组态行填了 Position
        cfg(seg="7", position="100"),
        # HM0 MC_Home 行填了回零速度
        home(seg="8", speed="50"),
        # HM1 Mode=3 用在虚轴上
        home(seg="9", axis=AX_VIRT, mode="3"),
        # HM1 虚轴的主动回零组态行
        cfg(seg="10", axis=AX_VIRT),
        # HM2 轴已被轴组使能
        home(seg="11", group="是"),
        # HM3 Mode=0 但轴在离散运动
        home(seg="12", state="DiscreteMotion"),
        # HM3 Mode=3 但轴在 ErrorStop
        home(seg="13", mode="3", state="ErrorStop"),
        # HM4 逼近速度不小于回零速度
        cfg(seg="14", speed="5", approach="50"),
        # HM5 数字量方式没给输入点
        cfg(seg="15", homing=HOME_DI, signal="", edge="上升沿"),
        # HM6 PTO 用伺服零位
        cfg(seg="16", axis=AX_PTO, homing=HOME_SERVO),
        # HM7 模态轴 Position 超出模数范围
        home(seg="17", position="400", modulo="360"),
        # HM8 Mode=1 且 Position=0
        home(seg="18", mode="1", position="0"),
        # HM9 限位回转没勾
        cfg(seg="19", limit_turn="否"),
        # 盲区：PTO 的数字量组态（那一页未收录）
        cfg(seg="20", axis=AX_PTO, homing=HOME_DI, signal="I0.4"),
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
        description="回原点（MC_Home）的建立条件核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="回零后的轴位置")
    p_calc.add_argument("--mode", help="0 绝对式直接回零 / 1 相对式 / 3 主动回零")
    p_calc.add_argument("--position", help="Position 引脚的值")
    p_calc.add_argument("--current", help="当前轴位置（Mode=1 要用）")
    p_calc.add_argument("--modulo", help="模长（模态轴才给）")
    p_ret = sub.add_parser("retain", help="回零状态保持表")
    p_ret.add_argument("--axis", help="IRT / PTO / 虚轴 / 编码器")
    p_ret.add_argument("--multi", action="store_true",
                       help="IRT 轴用多圈绝对值编码器")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="回原点组态表 CSV（模式、开关、速度、偏移）")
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

    if a.cmd == "retain":
        return _retain(a)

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
