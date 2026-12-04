#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_stop_check.py — G2 停止与暂停指令语义核对（离线只读）。

一句话：`MC_Stop` 与 `MC_Halt` 都能「按减速度停」，但**停完的后果完全不同**——
Stop 把轴锁在 Stopping 状态，「除 MC_ImmediateStop 外，其他任何运动功能块均无法
对该轴进行运动操作」，且必须 Done 已置位且 Execute 落回 FALSE 才回到 StandStill；
Halt 是「临时性停止」，减速过程中还能被五条指令缓冲接上。包内没有任何一处讲过
这一层：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_restart_check.py` | Busy 期间再给沿会怎样（指令重启） | 只讲重启，不讲停完处在什么状态 |
| `g2_probe_check.py` | 探针与 AbortTrigger 的超驰 | 超驰只覆盖探针那一路 |
| `g2_group_blend_check.py` | 轴组指令的 BufferMode 与 TransitionMode | 管的是轴组，不是单轴的停止语义 |
| `motion_check.py` | 运动指令的写法与错误码 | 不判「停完能不能接着走」 |

改动前 `grep` 确认：`暂停指令`、`MC_PhasingRelative` 在包里**零命中**；
`超驰` 只在 `g2-probe.md` 里出现（探针那一路）；`可缓冲` 只在
`g2-group-blend.md` 里出现（轴组那一层）。

官方两页（西门子下载中心，2026-11-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 基本指令-MC_Stop | materialaggregation_5638 | 停止指令、Stopping 状态锁、扭矩模式不生效、超驰 |
| S7-200 SMART G2 基本指令-MC_Halt | materialaggregation_5637 | 暂停指令、StandStill、Jerk 与版本、缓冲与中止 |

这一页给的是三样东西：

1. **两个状态机**：Stop 停在 Stopping（锁定）再等 Execute 复位才到 StandStill；
   Halt 直接到 StandStill（可继续）；
2. **三张超驰表，而且不对称**——`MC_Home` 在 Stop 的可中止列表里，却**不在**
   Halt 的列表里；
3. **两个「白填」**：`Jerk` 在 V3.0.1 及之前无效（填了 S 形曲线出来是梯形）；
   扭矩控制模式（Mode 1）下 `MC_Stop` **不生效**。

用法
----
    python g2_stop_check.py map
    python g2_stop_check.py lists --cmd MC_Halt
    python g2_stop_check.py demo
    python g2_stop_check.py check 停止表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字、指令或
轴类型或状态认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 固件版本, 轴类型, 正在执行的运动, 减速度, 加加速度,
    Execute 写法, 期望停止后状态, 期望减速中可接新指令,
    期望停止后直接再启动, 扭矩控制模式, 结论, 备注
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
# official：本工具只判这两条（各有独立官方页面）
CMDS = ("MC_Stop", "MC_Halt")

# official：另外两个名字只在超驰列表里出现，没有独立页面，不判
ROUTED = {
    "MC_ImmediateStop":
        "官方只在两条指令的超驰响应里出现过这个名字，没有独立页面——"
        "本包不判它的参数与状态",
    "MC_GroupStop":
        "轴组停止归 g2_group_blend_check.py，那是轴组层的事，不是单轴的停止",
}

# official：MC_Stop 适用 IRT 轴、PTO 轴和虚轴
AXIS_TYPES = ("IRT", "PTO", "虚轴", "轴组", "RT", "不确定")

# official：Stopping 是过渡态，StandStill 是停稳，Disabled 归 MC_Power 管
STATES = ("Stopping", "StandStill", "Disabled", "不确定")

EXEC_STYLES = ("电平保持", "脉冲")

# official：新的 MC_Stop 可以中止这十条
STOP_ABORT = ("MC_Home", "MC_Halt", "MC_MoveAbsolute", "MC_MoveRelative",
              "MC_MoveVelocity", "MC_MoveJog", "MC_CamIn", "MC_GearIn",
              "MC_CamOut", "MC_GearOut")

# official：新的 MC_Halt 可以中止这十条——注意里面没有 MC_Home
HALT_ABORT = ("MC_Halt", "MC_MoveAbsolute", "MC_MoveRelative",
              "MC_MoveVelocity", "MC_MoveJog", "MC_CamIn", "MC_GearIn",
              "MC_GearOut", "MC_CamOut", "MC_PhasingRelative")

# official：MC_Halt 减速过程中可被这五条缓冲
HALT_BUFFER = ("MC_MoveAbsolute", "MC_MoveRelative", "MC_MoveVelocity",
               "MC_CamIn", "MC_GearIn")

# official：可以中止 MC_Stop 的只有这两条
STOP_KILLED_BY = ("MC_Power", "MC_ImmediateStop")

# official：可以中止 MC_Halt 的这九条
HALT_KILLED_BY = ("MC_Halt", "MC_Stop", "MC_ImmediateStop",
                  "MC_MoveAbsolute", "MC_MoveRelative", "MC_MoveVelocity",
                  "MC_MoveJog", "MC_CamIn", "MC_GearIn")

KNOWN_RUNNING = tuple(dict.fromkeys(STOP_ABORT + HALT_ABORT + HALT_KILLED_BY))

# official：「参数 Jerk 在固件版本 V3.0.1 及之前的版本中无效」
JERK_FW_FIX = (3, 0, 1)

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = ("ST0", "ST1", "ST2", "ST3", "ST4", "ST5", "ST6", "ST7",
               "ST8", "ST9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["ST6"] = "WARN"
SEVERITY["ST7"] = "WARN"
SEVERITY["ST8"] = "WARN"
SEVERITY["ST9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "ST0": "认不出与填错（指令、固件版本、轴类型、数字、状态、结论）",
    "ST1": "指令名认不出（只认 MC_Stop 与 MC_Halt）",
    "ST2": "用 MC_Stop 却期望减速过程中能接上新指令（Stop 不可缓冲）",
    "ST3": "把 MC_Stop 当成脉冲用（不复位 Execute 就想再启动 / 一个脉冲想锁住）",
    "ST4": "扭矩控制模式（Mode 1）下用 MC_Stop 期望停住（官方：不生效）",
    "ST5": "轴类型不适用（RT 组态的伺服 / 轴组不是单轴）",
    "ST6": "减速度没填或不大于 0",
    "ST7": "要中止的对象不在该指令的可中止列表里",
    "ST8": "Jerk 大于 0 但固件是 V3.0.1 及之前（Jerk 无效，出来是梯形）",
    "ST9": "期望的停止后状态与官方不符（Stopping 是过渡态 / 停止不改使能）",
}

BOUNDARY = [
    "只判这一行填的语义与参数自不自洽，不读工程、不连设备、不改组态",
    "官方没给减速度与 Jerk 的推荐值，本包不编「多少算合适」",
    "减速度与 Jerk 的单位官方这两页未写，本包只做正负与零的判断、不换算",
    "「停止判定条件」（IRT 轴把它满足时视为速度为零）由用户在组态里定，"
    "本包只接受填进来的结果、不推算",
    "轴实际有没有停稳、停了几毫秒，离线看不到，必须在线看 Done 与轴状态",
    "MC_ImmediateStop 与 MC_GroupStop 不在本工具范围内，填了只会得到「判不了」",
    "指令重启（Busy 期间再给沿）归 g2_restart_check.py，本工具不判",
    "探针的 AbortTrigger 归 g2_probe_check.py，本工具不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "cmd": ("cmd", "指令", "指令名", "用的哪条", "停止指令"),
    "fw": ("fw", "固件版本", "固件", "版本", "CPU固件"),
    "axis": ("axis", "轴类型", "轴", "轴种类"),
    "running": ("running", "正在执行的运动", "当前运动", "正在执行的指令",
                "当前指令"),
    "decel": ("decel", "减速度", "减速", "Deceleration"),
    "jerk": ("jerk", "加加速度", "加加速", "Jerk"),
    "exec": ("exec", "Execute 写法", "Execute写法", "Execute", "触发方式"),
    "want_state": ("want_state", "期望停止后状态", "停止后状态", "期望状态",
                   "停完的状态"),
    "want_buffer": ("want_buffer", "期望减速中可接新指令", "可接新指令",
                    "可缓冲", "减速中可缓冲"),
    "want_restart": ("want_restart", "期望停止后直接再启动", "可直接再启动",
                     "再启动", "停止后直接再启动"),
    "torque_mode": ("torque_mode", "扭矩控制模式", "扭矩模式", "Mode1",
                    "是否扭矩模式"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭", "关")

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
FW_RE = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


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


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s).replace("_", "").replace("-", "")
    for c in CMDS:
        if u == _up(c).replace("_", ""):
            return c, None
    for c in ROUTED:
        if u == _up(c).replace("_", ""):
            return c, None
    # 认得是 MC 指令名，但不是停止指令——交给 ST1 说清，别当填错
    if re.match(r"^MC[A-Z][A-Za-z]+$", u):
        return s, None
    return None, (f"指令「{s}」认不出——只认 MC_Stop / MC_Halt"
                  "（另两个名字见 map）")


def parse_fw(text: str | None) -> tuple[tuple | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.upper().replace("V", "").strip()
    m = FW_RE.match(u)
    if not m:
        return None, f"固件版本「{s}」认不出——写成 V3.2 这样"
    parts = [int(x) if x else 0 for x in m.groups()]
    if parts[0] < 2 or parts[0] > 4:
        return None, f"固件版本「{s}」不像 SMART 的版本（应是 V2.x / V3.x）"
    return tuple(parts), None


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    if "轴组" in u:
        return "轴组", None
    if "IRT" in u.upper():
        return "IRT", None
    if "RT" in u.upper() and "IRT" not in u.upper():
        return "RT", None
    if "虚" in u or "虚拟" in u:
        return "虚轴", None
    if "PTO" in u.upper() or "脉冲" in u:
        return "PTO", None
    return None, (f"轴类型「{s}」认不出——只认 IRT / PTO / 虚轴 / 轴组 / RT / "
                  "不确定")


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    low = u.lower()
    if low.startswith("stopping") or "停止中" in u or "过渡" in u:
        return "Stopping", None
    if low.startswith("standstill") or "静止" in u or "停稳" in u:
        return "StandStill", None
    if low.startswith("disabled") or "禁用" in u or "未使能" in u:
        return "Disabled", None
    return None, (f"停止后状态「{s}」认不出——只认 Stopping / StandStill / "
                  "Disabled / 不确定")


def parse_exec(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if u in ("电平保持", "电平", "保持", "常ON", "一直ON", "TRUE"):
        return "电平保持", None
    if u in ("脉冲", "上升沿", "一个扫描周期", "点动", "单次"):
        return "脉冲", None
    return None, (f"Execute 写法「{s}」认不出——只认 电平保持 / 脉冲")


def parse_running(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if u in ("无", "空闲", "IDLE", "没在跑", "没有", "NONE", "静止"):
        return "", None
    for c in KNOWN_RUNNING:
        if u == c.replace("_", "").upper():
            return c, None
    return None, (f"正在执行的运动「{s}」认不出——写官方指令名，"
                  "没在跑就写「无」")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("正常", "没问题", "OK", "好", "无风险"):
        return "正常", None
    if u in ("有风险", "风险", "有问题", "要改", "不通过"):
        return "有风险", None
    if u in ("不确定", "不知道", "说不清", "待查"):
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


def abort_list(cmd: str) -> tuple:
    return STOP_ABORT if cmd == "MC_Stop" else HALT_ABORT


def buffer_list(cmd: str) -> tuple:
    return () if cmd == "MC_Stop" else HALT_BUFFER


def killed_by(cmd: str) -> tuple:
    return STOP_KILLED_BY if cmd == "MC_Stop" else HALT_KILLED_BY


def _fw_text(fw: tuple) -> str:
    return "V" + ".".join(str(x) for x in fw)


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
        run, e_run = parse_running(r.get("running"))
        decel, e1 = parse_num(r.get("decel"))
        jerk, e2 = parse_num(r.get("jerk"))
        style, e3 = parse_exec(r.get("exec"))
        want, e4 = parse_state(r.get("want_state"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        w_buf = parse_bool(r.get("want_buffer"))
        w_res = parse_bool(r.get("want_restart"))
        tq = parse_bool(r.get("torque_mode"))

        # ---- ST0 认不出与填错
        errs = [e for e in (e_cmd, e_fw, e_ax, e_run, e1, e2, e3, e4, e_vd)
                if e]
        if errs:
            _add(findings, "ST0", where, errs[0])
            continue

        # ---- ST1 指令名不在可判范围
        if cmd is None:
            blind.append(f"{where}：没填指令（Stop 还是 Halt，"
                         "后面的状态与超驰全取决于它）")
            continue
        if cmd in ROUTED:
            blind.append(f"{where}：{cmd}——{ROUTED[cmd]}")
            continue
        if cmd not in CMDS:
            _add(findings, "ST1", where,
                 f"把 {cmd} 当停止指令用——本工具只判 MC_Stop 与 MC_Halt。"
                 "运动类指令之间靠「超驰」互相打断，不是拿一条运动指令去当停止用")
            continue

        # ---- ST5 轴类型不适用
        if axis == "RT":
            _add(findings, "ST5", where,
                 "轴类型写 RT——官方：「如果伺服组态在 RT 网络则不支持使用"
                 "运动控制指令」，这种组态要走 EPOS 那条路，不是换个指令能解决的")
            continue
        if axis == "轴组":
            _add(findings, "ST5", where,
                 "轴类型写「轴组」——轴组不是单轴，停止要用 MC_GroupStop，"
                 "归 g2_group_blend_check.py；本工具判的是单轴的 Stop 与 Halt")
            continue

        # ---- ST4 扭矩控制模式（Mode 1）下 Stop 不生效
        if cmd == "MC_Stop" and tq is True:
            _add(findings, "ST4", where,
                 "扭矩控制模式（MC_TorqueControl Mode 1）下用 MC_Stop 期望停住——"
                 "官方：「对于扭矩控制模式（MC_TorqueControl Mode 1），"
                 "MC_STOP 不生效」，这条指令在这个模式下根本不起作用，"
                 "要停得先切回位置环或走别的路")
            continue

        # ---- ST3 Stop 的电平语义被当成脉冲用
        if cmd == "MC_Stop" and style == "脉冲":
            _add(findings, "ST3", where,
                 "用 MC_Stop 却把 Execute 写成脉冲——官方：「在 Execute 仍为 TRUE "
                 "或速度尚未归零期间，轴将保持在 Stopping 状态。当 Done 已置为 "
                 "TRUE 且 Execute 为 FALSE 时，轴将切换至 Standstill 状态」，"
                 "所以 Execute 一落 FALSE 且 Done 起来，轴就回 StandStill 了，"
                 "脉冲一次锁不住轴")
            continue
        if cmd == "MC_Stop" and w_res is True:
            _add(findings, "ST3", where,
                 "用 MC_Stop 却期望「停止后直接再启动」——Stopping 状态下"
                 "「除 MC_ImmediateStop 外，其他任何运动功能块均无法对该轴进行"
                 "运动操作」，必须等 Done 置位且 Execute 落回 FALSE、轴回到 "
                 "StandStill 之后才能再走")
            continue

        # ---- ST2 Stop 不可缓冲
        if cmd == "MC_Stop" and w_buf is True:
            _add(findings, "ST2", where,
                 "用 MC_Stop 却期望「减速过程中能接上新指令」——官方给 MC_Stop "
                 "的可缓冲列表是空的，能中止它的只有 MC_Power 与 "
                 "MC_ImmediateStop；「减速中可被缓冲」那是 MC_Halt 的行为"
                 "（五条指令）")
            continue

        # ---- ST9 期望的停止后状态与官方不符
        if want == "Stopping":
            _add(findings, "ST9", where,
                 "期望停止后停在 Stopping——Stopping 是过渡态，"
                 "「一旦轴速度达到零……Done 输出将立即置为 TRUE」，"
                 "Execute 落回 FALSE 后就到 StandStill，稳定态不是 Stopping")
            continue
        if want == "Disabled":
            _add(findings, "ST9", where,
                 "期望停止后变成 Disabled——这两条指令都不动使能，"
                 "Disabled 只能由 MC_Power 的 Enable 落 FALSE 得到")
            continue

        # ---- ST7 要中止的对象不在可中止列表里
        if run and run not in abort_list(cmd):
            if cmd == "MC_Halt" and run == "MC_Home":
                _add(findings, "ST7", where,
                     "用 MC_Halt 去中止 MC_Home——官方的可中止列表里没有 "
                     "MC_Home（有 MC_MoveJog、MC_CamIn、MC_GearIn 这些），"
                     "而 MC_Stop 的列表里有。这就是「按了暂停回零还在跑」的来历")
            else:
                _add(findings, "ST7", where,
                     f"用 {cmd} 去中止 {run}——它不在 {cmd} 的可中止列表里"
                     f"（列表：{'、'.join(abort_list(cmd))}）")
            continue

        # ---- ST8 Jerk 与固件
        if cmd == "MC_Halt" and jerk is not None and jerk > 0 \
                and fw is not None and fw <= JERK_FW_FIX:
            _add(findings, "ST8", where,
                 f"Jerk 填了 {_fmt(jerk)}（S 形速度曲线），固件是 "
                 f"{_fw_text(fw)}——官方：「参数 Jerk 在固件版本 V3.0.1 及之前"
                 "的版本中无效」，实际出来是梯形曲线，不报错也不提示")
            continue

        # ---- ST6 减速度
        if decel is None or decel <= 0:
            _add(findings, "ST6", where,
                 "减速度没填或不大于 0——两条指令都写「按照设置的减速度减速停止」，"
                 "官方没写 0 会怎样，填 0 等于没设减速")
            continue

        # ---- 盲区
        if axis is None:
            blind.append(f"{where}：没填轴类型（判不了这条指令对这个轴适不适用）")
        if fw is None:
            blind.append(f"{where}：没填固件版本（判不了 Jerk 有没有效）")
        if want is None:
            blind.append(f"{where}：没填期望停止后状态（判不了期望对不对）")
        if cmd == "MC_Stop" and jerk is not None and jerk > 0:
            blind.append(f"{where}：MC_Stop 填了 Jerk——官方 MC_Stop 那页没写 "
                         "Jerk 与固件版本的对应关系，本包不判")
        if vd is None:
            blind.append(f"{where}：没填结论（判不了这一行要不要往下追）")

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
        out.append("这一张表里的停止语义自洽：指令选得对、状态期望与官方一致、"
                   "该能缓冲的用的是 Halt、要中止的对象在列表里。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 停止与暂停指令语义")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 基本指令-MC_Stop》 materialaggregation_5638")
    L.append("  《S7-200 SMART G2 基本指令-MC_Halt》 materialaggregation_5637")
    L.append("")
    L.append("两条都能「按减速度停」，但停完的后果完全不同：")
    L.append("  MC_Stop  停止指令")
    L.append("    适用 IRT 轴、PTO 轴、虚轴；把轴切到 Stopping 状态；")
    L.append("    「它会中断任何正在进行的运动 FB 执行」；")
    L.append("    Stopping 期间「除 MC_ImmediateStop 外，其他任何运动功能块")
    L.append("    均无法对该轴进行运动操作」；")
    L.append("    速度到零（IRT 轴满足用户设定的停止判定条件即视为零）Done 置位；")
    L.append("    「当 Done 已置为 TRUE 且 Execute 为 FALSE 时，轴将切换至")
    L.append("    Standstill 状态」；")
    L.append("    扭矩控制模式（Mode 1）下不生效。")
    L.append("  MC_Halt  暂停指令")
    L.append("    用于「临时性停止」；无论连续、断续还是同步运动状态，")
    L.append("    执行后都转为断续运动状态，速度为零后到 StandStill；")
    L.append("    减速过程中还能被五条指令缓冲接上。")
    L.append("")
    L.append("三张超驰表（注意它们不对称）：")
    L.append("  MC_Stop 可被谁中止：" + "、".join(STOP_KILLED_BY))
    L.append("  MC_Stop 能中止谁（十条）：")
    L.append("    " + "、".join(STOP_ABORT))
    L.append("  MC_Halt 可被谁中止（九条）：")
    L.append("    " + "、".join(HALT_KILLED_BY))
    L.append("  MC_Halt 能中止谁（十条，注意里面没有 MC_Home）：")
    L.append("    " + "、".join(HALT_ABORT))
    L.append("  MC_Halt 减速中可被缓冲（五条）：")
    L.append("    " + "、".join(HALT_BUFFER))
    L.append("  MC_Stop 的可缓冲列表是空的。")
    L.append("")
    L.append("两个「白填」：")
    L.append("  · Jerk 大于 0 才是 S 形曲线，等于 0 是梯形；")
    L.append("    而「参数 Jerk 在固件版本 V3.0.1 及之前的版本中无效」——")
    L.append("    填了 S 形出来是梯形，不报错。")
    L.append("  · 扭矩控制模式（MC_TorqueControl Mode 1）下 MC_Stop 不生效。")
    L.append("")
    L.append("不在本工具范围：")
    for k, v in ROUTED.items():
        L.append(f"  · {k}：{v}")
    L.append("")
    L.append("与相邻工具的分工：")
    L.append("  · g2_restart_check.py         Busy 期间再给沿会怎样（指令重启）")
    L.append("  · g2_probe_check.py           探针与 AbortTrigger 的超驰")
    L.append("  · g2_group_blend_check.py     轴组指令的 BufferMode 与 TransitionMode")
    L.append("  · motion_check.py             运动指令的写法与错误码")
    L.append("  · 本工具                      停完处在什么状态、能中止谁、谁能中止它")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方没给减速度与 Jerk 的推荐值，本工具不判「多少算合适」，")
    L.append("只判指令语义、状态期望与超驰关系对不对得上。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _lists(cmd_text: str) -> int:
    cmd, err = parse_cmd(cmd_text)
    if err:
        print(err)
        return 3
    if cmd is None:
        print("要给 --cmd MC_Stop 或 --cmd MC_Halt")
        return 3
    if cmd in ROUTED:
        print(f"{cmd}：{ROUTED[cmd]}")
        return 2
    L: list[str] = []
    L.append(cmd)
    L.append("")
    if cmd == "MC_Stop":
        L.append("停止后：Stopping（锁定）→ Done 且 Execute 为 FALSE → StandStill")
    else:
        L.append("停止后：断续运动状态 → 速度为零 → StandStill（可继续）")
    L.append("")
    L.append("可被谁中止：")
    for c in killed_by(cmd):
        L.append(f"  · {c}")
    L.append("")
    L.append(f"能中止谁（{len(abort_list(cmd))} 条）：")
    for c in abort_list(cmd):
        L.append(f"  · {c}")
    L.append("")
    buf = buffer_list(cmd)
    if buf:
        L.append(f"减速过程中可被谁缓冲（{len(buf)} 条）：")
        for c in buf:
            L.append(f"  · {c}")
    else:
        L.append("减速过程中可被缓冲：没有——官方给 MC_Stop 的可缓冲列表是空的")
    L.append("")
    missing = [c for c in KNOWN_RUNNING
               if c not in abort_list(cmd) and c != "MC_ImmediateStop"]
    if missing:
        L.append("不在它的可中止列表里：")
        L.append("  " + "、".join(missing))
    print("\n".join(L))
    return 0


def _demo_rows() -> list[dict]:
    base = {
        "cmd": "MC_Stop", "fw": "V3.2", "axis": "IRT",
        "running": "MC_MoveAbsolute", "decel": "100", "jerk": "0",
        "exec": "电平保持", "want_state": "StandStill", "want_buffer": "否",
        "want_restart": "否", "torque_mode": "否", "verdict": "正常",
        "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                              # 干净：Stop 停 MoveAbsolute
    mk(2, cmd="MC_Halt", exec="脉冲", want_buffer="是")  # 干净：Halt 可缓冲
    mk(3, cmd="停止")                                   # ST0 指令认不出
    mk(4, decel="很快")                                 # ST0 数字认不出
    mk(5, cmd="MC_ImmediateStop")                       # 盲区：不在范围内
    mk(6, axis="RT")                                    # ST5 RT 组态
    mk(7, axis="轴组")                                  # ST5 轴组不是单轴
    mk(8, torque_mode="是")                             # ST4 扭矩模式 Stop 不生效
    mk(9, exec="脉冲")                                  # ST3 Stop 当脉冲用
    mk(10, want_restart="是")                           # ST3 不复位就想再启动
    mk(11, want_buffer="是")                            # ST2 Stop 不可缓冲
    mk(12, cmd="MC_Halt", want_state="Stopping")        # ST9 Halt 期望 Stopping
    mk(13, want_state="Disabled")                       # ST9 停止不改使能
    mk(14, cmd="MC_Halt", running="MC_Home")            # ST7 Halt 中止不了 Home
    mk(15, cmd="MC_Halt", jerk="10", fw="V3.0.1")       # ST8 Jerk 老固件无效
    mk(16, decel="0")                                   # ST6 减速度为 0
    mk(17, running="MC_Home")                           # 干净：Stop 能中止 Home
    mk(18, cmd="")                                      # 盲区：没填指令
    mk(19, cmd="MC_Halt", jerk="10", fw="")             # 盲区：没填固件
    mk(20, want_state="")                               # 盲区：没填期望状态
    mk(21, jerk="5")                                    # 盲区：Stop 的 Jerk 官方没写
    mk(22, cmd="MC_MoveJog")                            # ST1 拿运动指令当停止用
    return rows


def _demo_csv() -> str:
    order = ["seg", "cmd", "fw", "axis", "running", "decel", "jerk", "exec",
             "want_state", "want_buffer", "want_restart", "torque_mode",
             "verdict", "note"]
    head = ["段号", "指令", "固件版本", "轴类型", "正在执行的运动", "减速度",
            "加加速度", "Execute 写法", "期望停止后状态", "期望减速中可接新指令",
            "期望停止后直接再启动", "扭矩控制模式", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 停止与暂停指令语义核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条指令的状态机、三张超驰表与十条码")
    sub.add_parser("demo", help="输出二十二行样本 CSV")

    p_ls = sub.add_parser("lists", help="列出某条指令的缓冲与中止关系")
    p_ls.add_argument("--cmd", help="MC_Stop 或 MC_Halt")

    p_chk = sub.add_parser("check", help="核对停止表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0
    if a.sub == "lists":
        return _lists(a.cmd)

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
