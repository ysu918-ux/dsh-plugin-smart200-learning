#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_move_cmd_check.py — G2 单轴定位与点动的参数与前提核对（离线只读）。

一句话：绝对定位与点动是现场用得最多的两条单轴指令，但它们的坑**不在写法**，
而在三处——**前提**（绝对定位要求轴状态处于 Standstill 或 Homed）、**参数生效范围**
（`Direction` 四档只对旋转模式有效）、**缓冲**（`MC_MoveJog` 完全不能缓冲，两个
方向同时 ON 还会报 `16#1080`）。包内没有任何一处讲过这一层：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `motion_check.py` | 向导组态与错误码 | 管的是向导里的轴组态，不管指令参数 |
| `g2_motion_combo_check.py` | 一根轴能配哪些功能 | 只说组合报不报错 |
| `g2_restart_check.py` | Busy 期间再给沿 | 只讲 `SpeedControlled` 改值要沿，不讲支持面 |
| `g2_group_blend_check.py` | 轴组指令的 BufferMode | 轴组层，单轴层没有 |

改动前 `grep` 确认：`16#1080`、`0x1038`、`最短距离`、`旋转模式` 在包里**零命中**；
`Homed` 只在 `g2-arc-geom.md` 里作为轴组的回零前提出现过，**没有一处讲单轴绝对定位
要求轴状态处于 Standstill 或 Homed**；`Direction` 只在 `g2-sync-gear-cam.md` 里
出现过（同步轴的 `Direction` 要 `InSync=1` 才有效），与这里不是同一件事。

官方两页（西门子下载中心，2026-11-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 基本指令-MC_MoveAbsolute | materialaggregation_5641 | 状态前提、八个输入端、Direction 四档、BufferMode 两档、四张超驰表 |
| S7-200 SMART G2 基本指令-MC_MoveJog | materialaggregation_5639 | 双方向同时 ON 的 16#1080、SpeedControlled 支持面与 0x1038、完全不能缓冲、Jerk 固件分界 |

这一页给的是五样东西：

1. **绝对定位有状态前提**：「只有当轴状态处于 Standstill 和 Homed 时，触发
   MC_MoveAbsolute 指令才会生效」；
2. **符号规则不对称**：`Position` 是「正值或负值」，而 `Velocity` 只写「正值」；
3. **`Direction` 四档且只在旋转模式生效**：0 正向 / 1 负向 / 2 最短距离 / 3 当前方向，
   「该参数只有在轴类型为旋转模式时才会生效」；
4. **`MC_MoveJog` 完全不能缓冲**：「无法由任何运动控制指令缓冲」，也「无法缓冲到任何
   运动控制指令」；两个方向同时 ON 会「减速至静止状态并且报错 16#1080」；
5. **速度控制模式只对两种轴开放**：「仅 IRT 轴和虚轴支持速度控制模式。PTO 轴和
   编码器轴暂不支持该模式」，否则「返回错误码 0x1038」。

用法
----
    python g2_move_cmd_check.py map
    python g2_move_cmd_check.py states
    python g2_move_cmd_check.py demo
    python g2_move_cmd_check.py check 运动表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、指令或轴类型或轴模式或轴状态
或 Direction 或 BufferMode 或固件版本认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 固件版本, 轴类型, 轴模式, 轴状态, 目标速度, Direction,
    BufferMode, 上一条指令, SpeedControlled, JogForward, JogBackward, 加加速度,
    结论, 备注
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
CMDS = ("MC_MoveAbsolute", "MC_MoveJog")

# 认得是单轴运动指令但不在本工具范围
ROUTED = {
    "MC_MoveRelative": "相对定位的 Position 是增量、不是绝对坐标，归 motion_check.py",
    "MC_MoveVelocity": "速度指令没有目标位置，归 g2_restart_check.py（改 SpeedControlled 要沿）",
    "MC_Home": "回零与回零状态丢失归 g2_home_check.py",
    "MC_Stop": "停止与暂停语义归 g2_stop_check.py",
    "MC_Halt": "停止与暂停语义归 g2_stop_check.py",
    "MC_TouchProbe": "探针与 AbortTrigger 归 g2_probe_check.py",
    "MC_Reset": "单轴错误复位归 g2_power_check.py（MC_Power 那一层）",
}

# official：只有这两种轴支持速度控制模式
SPEED_OK_AXES = ("IRT", "虚轴")

AXIS_TYPES = ("IRT", "PTO", "虚轴", "编码器轴", "不确定")
MODES = ("线性", "旋转", "不确定")
AXIS_STATES = ("Standstill", "Homed", "Disabled", "Stopping", "ErrorStop",
               "不确定")
# official：「只有当轴状态处于 Standstill 和 Homed 时，触发 MC_MoveAbsolute
# 指令才会生效」——本包按「两者之一」判（见参考页口径）
MOVE_OK_STATES = ("Standstill", "Homed")

DIRECTIONS = (0, 1, 2, 3)
DIR_DESC = {0: "正向", 1: "负向", 2: "最短距离", 3: "当前方向"}
BUFFERS = (0, 1)
BUFF_DESC = {0: "打断模式", 1: "缓冲模式"}

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"MV{i}" for i in range(10))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["MV9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_JERK_FW_FIX = (3, 0, 1)

_CODE_DESC = {
    "MV0": "认不出与填错（指令、轴类型、轴模式、轴状态、Direction、BufferMode、"
           "SpeedControlled、固件版本、结论）",
    "MV1": "绝对定位的轴状态不是 Standstill 或 Homed（触发不生效）",
    "MV2": "目标速度不是正值（Velocity 只写「正值」，位置才可以负）",
    "MV3": "Direction 填了但不生效（Jog 没有这个引脚；线性模式不看它）",
    "MV4": "Direction 不在 0~3（0 正向 / 1 负向 / 2 最短距离 / 3 当前方向）",
    "MV5": "BufferMode 不是 0 或 1（0 打断模式 / 1 缓冲模式）",
    "MV6": "想让 MC_MoveJog 参与缓冲（它既不能被缓冲，也不能缓冲到别人）",
    "MV7": "JogForward 与 JogBackward 同时 ON（减速至静止并报 16#1080）",
    "MV8": "SpeedControlled=1 但轴不支持速度控制模式（PTO 与编码器轴报 0x1038）",
    "MV9": "Jerk 大于 0 但固件是 V3.0.1 及之前（MC_MoveJog 页写明无效）",
}

BOUNDARY = [
    "只判这一行填的参数与前提自不自洽，不读工程、不连设备、不改组态",
    "官方这两页没给完整的 ErrorID 码表，本包只引页面上明写的 16#1080 与 0x1038，"
    "其余错误码不解释",
    "轴的实际状态、是否真的回零、位置与速度是否真的到位，离线看不到，要在线看 "
    "Status 与轴状态机",
    "伺服驱动器侧的报文、编码器分辨率与传动比不判，归 g2_torque_check.py 与 "
    "motion_check.py",
    "「轴状态处于 Standstill 和 Homed」官方写的是两个状态名，本包按「两者之一」判，"
    "不再额外要求回零标志——官方这句没提标志",
    "加减速度、Jerk 的具体推荐值与单位官方这两页都没给，本包只判正负与固件分界",
    "BufferMode 与 TransitionMode 在轴组层的组合规则归 g2_group_blend_check.py",
    "单轴错误复位（MC_Reset）与轴组复位（MC_GroupReset）归 g2_power_check.py 与 "
    "g2_group_enable_check.py",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "cmd": ("cmd", "指令", "指令名", "调用哪条", "运动指令"),
    "fw": ("fw", "固件版本", "固件", "版本", "firmware"),
    "axis": ("axis", "轴类型", "轴", "轴种类"),
    "mode": ("mode", "轴模式", "模式", "线性还是旋转", "轴的运动模式"),
    "state": ("state", "轴状态", "状态", "当前轴状态", "轴的状态"),
    "velocity": ("velocity", "目标速度", "速度", "Velocity", "速度设定"),
    "direction": ("direction", "Direction", "方向", "方向参数", "移动方向"),
    "buffer": ("buffer", "BufferMode", "缓冲模式", "缓冲", "时间顺序"),
    "prev": ("prev", "上一条指令", "上一条", "前一条指令", "之前那条"),
    "speedctrl": ("speedctrl", "SpeedControlled", "速度控制", "控制模式",
                  "速度控制模式"),
    "jogf": ("jogf", "JogForward", "正向点动", "正转", "向前"),
    "jogb": ("jogb", "JogBackward", "反向点动", "反转", "向后"),
    "jerk": ("jerk", "加加速度", "Jerk", "加加速度值"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "高电平", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "低电平", "关")

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
FW_RE = re.compile(r"^[Vv]?(\d)\.(\d)(?:\.(\d))?$")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查")


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    m = NUM_RE.search(s)
    if not m:
        return None, f"「{s}」不是数字"
    rest = s[m.end():]
    if re.search(r"\d", rest):
        return None, f"「{s}」里不止一个数字，认不出填的是哪个"
    return float(m.group(0)), None


def parse_int01(text: str | None, what: str) -> tuple[int | None, str | None]:
    v, err = parse_num(text)
    if err:
        return None, err
    if v is None:
        return None, None
    if abs(v - round(v)) > 1e-9:
        return None, f"{what}「{_s(text)}」不是整数"
    return int(round(v)), None


def parse_fw(text: str | None) -> tuple[tuple[int, int, int] | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    m = FW_RE.match(s.replace(" ", ""))
    if not m:
        return None, f"固件版本「{s}」认不出——写成 V3.2 或 V3.0.1"
    v = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    if v[0] not in (2, 3):
        return None, f"固件版本「{s}」不像 SMART 的版本（V2.x 或 V3.x）"
    return v, None


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    for c in CMDS + tuple(ROUTED):
        if u == c.replace("_", "").upper():
            return c, None
    return None, (f"指令「{s}」认不出——只认 MC_MoveAbsolute / MC_MoveJog")


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if "IRT" in u:
        return "IRT", None
    if "编码" in u or "ENCODER" in u:
        return "编码器轴", None
    if "虚" in u:
        return "虚轴", None
    if "PTO" in u or "脉冲" in u:
        return "PTO", None
    return None, (f"轴类型「{s}」认不出——只认 IRT / PTO / 虚轴 / 编码器轴 / "
                  "不确定")


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "旋转" in u or "模态" in u or "ROTARY" in u.upper():
        return "旋转", None
    if "线性" in u or "直线" in u or "LINEAR" in u.upper():
        return "线性", None
    return None, f"轴模式「{s}」认不出——只认 线性 / 旋转 / 不确定"


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ERRORSTOP" in u or "错误停止" in u or "故障" in u:
        return "ErrorStop", None
    if "STOPPING" in u or "停止中" in u:
        return "Stopping", None
    if "HOMED" in u or "已回零" in u or "回零完成" in u:
        return "Homed", None
    if "STANDSTILL" in u or "静止" in u:
        return "Standstill", None
    if "DISABLED" in u or "禁用" in u:
        return "Disabled", None
    return None, (f"轴状态「{s}」认不出——只认 Standstill / Homed / Disabled / "
                  "Stopping / ErrorStop / 不确定")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("正常", "没问题", "OK", "好", "无风险"):
        return "正常", None
    if u in ("有风险", "风险", "有问题", "要改", "不通过"):
        return "有风险", None
    if _unknown(u):
        return "不确定", None
    return None, f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定"


def parse_bool(text: str | None) -> bool | None:
    s = _s(text)
    if not s:
        return None
    u = _up(s)
    if u in (x.upper() for x in YES):
        return True
    if u in (x.upper() for x in NO):
        return False
    return None


def parse_prev(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("无", "没有", "空", "没有上一条", "首条"):
        return "", None
    if not u.upper().startswith("MC"):
        return None, f"上一条指令「{s}」认不出——写 MC_xxx 或「无」"
    return u, None


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    idx: dict[str, int] = {}
    norm = [_s(h).replace(" ", "") for h in header]
    for key, aliases in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {a.replace(" ", "") for a in aliases}:
                idx[key] = i
                break
    return idx


def load_rows(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    if not data:
        return [], "文件里没有内容"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "CSV 读不出编码（试过 utf-8 与 gbk）"
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], "文件里没有内容"
    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    if len(reader) < 2:
        return [], "只有表头，没有数据行"
    header = reader[0]
    pos = _pick(header)
    need = ("seg", "cmd", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "cmd": "指令", "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_seg"] = _s(r.get("seg")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    seg = r.get("_seg") or r.get("seg") or "?"
    return f"第 {seg} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _fmt(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:g}"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        cmd, e_cmd = parse_cmd(r.get("cmd"))
        fw, e_fw = parse_fw(r.get("fw"))
        axis, e_ax = parse_axis(r.get("axis"))
        mode, e_md = parse_mode(r.get("mode"))
        state, e_st = parse_state(r.get("state"))
        vel, e_vel = parse_num(r.get("velocity"))
        dirv, e_dir = parse_int01(r.get("direction"), "Direction")
        bufv, e_buf = parse_int01(r.get("buffer"), "BufferMode")
        spd, e_spd = parse_int01(r.get("speedctrl"), "SpeedControlled")
        jerk, e_jerk = parse_num(r.get("jerk"))
        prev, e_prev = parse_prev(r.get("prev"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        jogf = parse_bool(r.get("jogf"))
        jogb = parse_bool(r.get("jogb"))

        # ---- MV0 认不出与填错
        errs = [e for e in (e_cmd, e_fw, e_ax, e_md, e_st, e_vel, e_dir, e_buf,
                            e_spd, e_jerk, e_prev, e_vd) if e]
        if errs:
            _add(findings, "MV0", where, errs[0])
            continue

        # ---- MV1 绝对定位的状态前提
        if cmd == "MC_MoveAbsolute" and state in ("Disabled", "Stopping",
                                                  "ErrorStop"):
            _add(findings, "MV1", where,
                 f"轴状态是 {state}，却期望 MC_MoveAbsolute 生效——官方："
                 "「只有当轴状态处于 Standstill 和 Homed 时，触发 MC_MoveAbsolute "
                 "指令才会生效」")
            continue

        # ---- MV7 两个方向同时 ON
        if cmd == "MC_MoveJog" and jogf is True and jogb is True:
            _add(findings, "MV7", where,
                 "JogForward 与 JogBackward 同时 ON——官方：「如果 JogForward 和 "
                 "JogBackward 均为ON，轴将减速至静止状态并且报错16#1080」；把其中"
                 "一个切 OFF 会自动复位故障并继续走，不用重新给使能")
            continue

        # ---- MV2 速度符号
        if vel is not None and vel <= 0:
            _add(findings, "MV2", where,
                 f"目标速度填了 {_fmt(vel)}——官方对 Velocity 只写「正值」，负号是"
                 "不给的；位置才可以负，速度不行。方向由 Direction（旋转模式）或 "
                 "JogForward/JogBackward 决定，不靠速度的符号")
            continue

        # ---- MV3 Direction 填了但不生效
        if dirv is not None:
            if cmd == "MC_MoveJog":
                _add(findings, "MV3", where,
                     "MC_MoveJog 没有 Direction 这个输入端——它的方向由 "
                     "JogForward 与 JogBackward 两个高电平管脚决定，填在 Direction "
                     "里不会生效，也不会报错")
                continue
            if mode == "线性":
                _add(findings, "MV3", where,
                     f"Direction 填了 {dirv}（{DIR_DESC.get(dirv, '?')}），但轴是"
                     "线性模式——官方：「该参数只有在轴类型为旋转模式时才会生效」，"
                     "线性轴上填了等于白填")
                continue

        # ---- MV4 Direction 取值
        if dirv is not None and dirv not in DIRECTIONS:
            _add(findings, "MV4", where,
                 f"Direction 填了 {dirv}——官方只给了四档：0 正向、1 负向、"
                 "2 最短距离、3 当前方向")
            continue

        # ---- MV5 BufferMode 取值
        if bufv is not None and bufv not in BUFFERS:
            _add(findings, "MV5", where,
                 f"BufferMode 填了 {bufv}——官方只给了两档：0 打断模式、1 缓冲模式")
            continue

        # ---- MV8 速度控制模式的支持面
        if spd == 1 and axis in ("PTO", "编码器轴"):
            _add(findings, "MV8", where,
                 f"SpeedControlled=1 但轴是{axis}——官方：「仅 IRT 轴和虚轴支持速度"
                 "控制模式。PTO 轴和编码器轴暂不支持该模式」，这种情况「将返回错误码 "
                 "0x1038」")
            continue

        # ---- MV6 Jog 与缓冲
        if cmd == "MC_MoveJog" and bufv is not None:
            _add(findings, "MV6", where,
                 "MC_MoveJog 这一行填了 BufferMode——官方：「MC_MoveJog指令无法由"
                 "任何运动控制指令缓冲」，而且它「无法缓冲到任何运动控制指令」；"
                 "这条指令没有 BufferMode 这个输入端")
            continue
        if bufv == 1 and prev == "MC_MoveJog":
            _add(findings, "MV6", where,
                 "上一条是 MC_MoveJog，这一条想用 BufferMode=1 接上——官方："
                 "「MC_MoveJog指令无法由任何运动控制指令缓冲」，接不上；要等它停稳"
                 "再给新指令")
            continue

        # ---- MV9 Jerk 与固件
        if cmd == "MC_MoveJog" and jerk is not None and jerk > 0 \
                and fw is not None and fw <= _JERK_FW_FIX:
            _add(findings, "MV9", where,
                 f"Jerk 填了 {_fmt(jerk)}，但固件是 V{fw[0]}.{fw[1]}"
                 f"{'.' + str(fw[2]) if fw[2] else ''}——官方（MC_MoveJog 页）："
                 "「参数“Jerk”在固件版本V3.0.1及之前的版本中无效」，填了也还是"
                 "梯形，不报错")
            continue

        # ---- 盲区
        if cmd is None:
            blind.append(f"{where}：没填指令（判不了这一行该按哪条指令判）")
        elif cmd in ROUTED:
            blind.append(f"{where}：{cmd} 不在本工具范围——{ROUTED[cmd]}")
        if axis is None:
            blind.append(f"{where}：没填轴类型（判不了速度控制模式支不支持）")
        elif axis == "不确定":
            blind.append(f"{where}：轴类型填了不确定（判不了速度控制模式支不支持）")
        if cmd == "MC_MoveAbsolute":
            if state is None:
                blind.append(f"{where}：没填轴状态（判不了绝对定位能不能生效）")
            elif state == "不确定":
                blind.append(f"{where}：轴状态填了不确定（判不了绝对定位能不能生效）")
        if dirv is not None and cmd == "MC_MoveAbsolute":
            if mode is None:
                blind.append(f"{where}：没填轴模式（判不了 Direction 生不生效）")
            elif mode == "不确定":
                blind.append(f"{where}：轴模式填了不确定（判不了 Direction 生不生效）")
        if vel is None:
            blind.append(f"{where}：没填目标速度（判不了符号对不对）")
        if cmd == "MC_MoveJog" and jerk is not None and jerk > 0 and fw is None:
            blind.append(f"{where}：Jerk 大于 0 但没填固件版本"
                         "（判不了这一条在你这版上有没有效）")
        if cmd == "MC_MoveAbsolute" and spd is not None:
            blind.append(f"{where}：MC_MoveAbsolute 没有 SpeedControlled 这个引脚"
                         "（那是 MC_MoveJog 与 MC_MoveVelocity 的）")
        if vd is None:
            blind.append(f"{where}：没填结论（判不了这一行要不要往下追）")
        elif vd == "不确定":
            blind.append(f"{where}：结论填了不确定（这一行要不要往下追还没定）")

    return findings, blind


# ---------------------------------------------------------------- 输出
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但有盲区 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("盲区（不是通过，是判不了）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这一张表里的运动参数与前提自洽：状态够、速度是正的、Direction "
                   "用在该用的地方、缓冲关系对得上、固件够新。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 单轴定位与点动的参数与前提")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 基本指令-MC_MoveAbsolute》 "
             "materialaggregation_5641")
    L.append("  《S7-200 SMART G2 基本指令-MC_MoveJog》 "
             "materialaggregation_5639")
    L.append("")
    L.append("一句话定位：")
    L.append("  坑不在写法，在三处——前提、参数生效范围、缓冲。")
    L.append("")
    L.append("MC_MoveAbsolute（绝对位置运动指令，命令轴运动至指定的绝对位置）：")
    L.append("  注意：「只有当轴状态处于 Standstill 和 Homed 时，触发 "
             "MC_MoveAbsolute 指令才会生效。」")
    L.append("  Position    指定绝对坐标的目标位置（正值或负值）")
    L.append("  Velocity    运动速度（正值）")
    L.append("  Acceleration / Deceleration  加速度/减速度")
    L.append("  Jerk        加加速度")
    L.append("  Direction   移动方向（0-正向，1-负向，2-最短距离，3-当前方向），")
    L.append("              该参数只有在轴类型为旋转模式时才会生效")
    L.append("  BufferMode  定义指令的时间顺序（0：打断模式，1：缓冲模式）")
    L.append("")
    L.append("MC_MoveJog（点动指令，命令轴按照指定的目标速度点动轴）：")
    L.append("  JogForward / JogBackward  正向 / 反向点动，高电平触发")
    L.append("  TargetSpeed               目标速度")
    L.append("  SpeedControlled           0 位置控制模式 / 1 速度控制模式")
    L.append("  使用要点：「如果 JogForward 和 JogBackward 均为ON，轴将减速至静止")
    L.append("  状态并且报错16#1080。以上情况下，将 JogForward 或 JogBackward 切换")
    L.append("  为OFF时轴将自动复位故障并继续轴向后或向前移动。」")
    L.append("  注意：「仅 IRT 轴和虚轴支持速度控制模式。PTO 轴和编码器轴暂不支持")
    L.append("  该模式。对于不支持速度控制模式的轴，将返回错误码 0x1038。」")
    L.append("  注意：「参数“Jerk”在固件版本V3.0.1及之前的版本中无效。」")
    L.append("")
    L.append("缓冲这件事两边完全相反：")
    L.append("  MC_MoveAbsolute  可被 MC_MoveAbsolute / MC_MoveRelative /")
    L.append("                   MC_MoveVelocity / MC_CamIn / MC_GearIn 缓冲")
    L.append("  MC_MoveJog       「无法由任何运动控制指令缓冲」，也「无法缓冲到")
    L.append("                   任何运动控制指令」")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方这两页没给完整的 ErrorID 码表，本工具只引页面上明写的")
    L.append("16#1080 与 0x1038，其余错误码不解释。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _states_text() -> str:
    L: list[str] = []
    L.append("轴状态（绝对定位只看这几个）")
    L.append("")
    L.append("  Standstill   静止，可以触发绝对定位")
    L.append("  Homed        已回零，可以触发绝对定位")
    L.append("  Disabled     没使能，绝对定位不生效")
    L.append("  Stopping     正在停，绝对定位不生效")
    L.append("  ErrorStop    出错停了，绝对定位不生效")
    L.append("")
    L.append("官方原话：「只有当轴状态处于 Standstill 和 Homed 时，触发 "
             "MC_MoveAbsolute")
    L.append("指令才会生效。」这句写的是两个状态名，本包按「两者之一」判，")
    L.append("不再额外要求回零标志——这句没提标志。")
    L.append("")
    L.append("两条指令的差别：")
    L.append("  绝对定位   有状态前提；有 Position 与 Direction；可以缓冲")
    L.append("  点动       没写状态前提；方向靠两个高电平管脚；完全不能缓冲")
    L.append("")
    L.append("三个容易混的地方：")
    L.append("  · Direction 只在旋转模式下生效，线性轴填了白填")
    L.append("  · Velocity 只写「正值」，方向不靠符号；Position 才可以负")
    L.append("  · 两个 Jog 同时 ON 报 16#1080，切掉一个就自动复位并继续")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "cmd": "MC_MoveAbsolute", "fw": "V3.2", "axis": "IRT", "mode": "旋转",
        "state": "Standstill", "velocity": "100", "direction": "0",
        "buffer": "0", "prev": "无", "speedctrl": "", "jogf": "", "jogb": "",
        "jerk": "0", "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                              # 干净：绝对定位
    mk(2, cmd="MC_MoveJog", direction="", buffer="", state="",
       jogf="是", jogb="否", speedctrl="0")             # 干净：点动
    mk(3, cmd="伺服")                                   # MV0 指令认不出
    mk(4, axis="步进")                                  # MV0 轴类型认不出
    mk(5, state="Disabled")                             # MV1 没使能
    mk(6, velocity="0")                                 # MV2 速度填 0
    mk(7, velocity="-50")                               # MV2 速度填负
    mk(8, mode="线性", direction="1")                    # MV3 线性模式填 Direction
    mk(9, cmd="MC_MoveJog", direction="0", buffer="",
       state="", jogf="是")                             # MV3 点动填 Direction
    mk(10, direction="4")                               # MV4 Direction 越界
    mk(11, buffer="2")                                  # MV5 BufferMode 越界
    mk(12, cmd="MC_MoveJog", direction="", buffer="1",
       state="", jogf="是")                             # MV6 点动填 BufferMode
    mk(13, prev="MC_MoveJog", buffer="1")               # MV6 想接在点动后面
    mk(14, cmd="MC_MoveJog", direction="", buffer="", state="",
       jogf="是", jogb="是")                            # MV7 两个方向同时 ON
    mk(15, cmd="MC_MoveJog", direction="", buffer="", state="",
       axis="PTO", jogf="是", speedctrl="1")            # MV8 PTO 不支持速度模式
    mk(16, cmd="MC_MoveJog", direction="", buffer="", state="",
       jogf="是", speedctrl="1")                        # 干净：IRT 支持速度模式
    mk(17, cmd="MC_MoveJog", direction="", buffer="", state="",
       jogf="是", jerk="10", fw="V3.0.1")               # MV9 Jerk 老固件无效
    mk(18, cmd="MC_MoveJog", direction="", buffer="", state="",
       jogf="是", jerk="10", fw="V3.1")                 # 干净：V3.1 有效
    mk(19, state="")                                    # 盲区：没填轴状态
    mk(20, velocity="")                                 # 盲区：没填目标速度
    mk(21, verdict="")                                  # 盲区：没填结论
    mk(22, cmd="MC_MoveRelative")                       # 盲区：不在本工具范围
    mk(23, mode="", direction="2")                      # 盲区：没填轴模式
    return rows


def _demo_csv() -> str:
    order = ["seg", "cmd", "fw", "axis", "mode", "state", "velocity",
             "direction", "buffer", "prev", "speedctrl", "jogf", "jogb",
             "jerk", "verdict", "note"]
    head = ["段号", "指令", "固件版本", "轴类型", "轴模式", "轴状态", "目标速度",
            "Direction", "BufferMode", "上一条指令", "SpeedControlled",
            "JogForward", "JogBackward", "加加速度", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 单轴定位与点动的参数与前提核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条指令的引脚、状态前提、缓冲差异与十条码")
    sub.add_parser("states", help="轴状态与两条指令的差别")
    sub.add_parser("demo", help="输出二十三行样本 CSV")

    p_chk = sub.add_parser("check", help="核对运动表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "states":
        print(_states_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, rows))

    if findings:
        return 1
    if blind:
        return 2
    return 0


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
