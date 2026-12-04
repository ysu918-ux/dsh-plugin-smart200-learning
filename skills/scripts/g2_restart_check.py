#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_restart_check.py — S7-200 SMART G2 指令重启（Instruction Restart）的核对（离线只读）。

一句话：包内把「重复调用」「持续调用」「Busy 时再给沿」都当成**错误**写过，
而 V3.2 起这件事是**官方功能**，而且有它自己的一整套规矩：

| 工具 | 说过什么 |
|---|---|
| `g2_probe_check.py` | 「Done 之后要重新给沿」（探针的第二次捕获） |
| `g2_home_check.py` | 「`Execute` 是沿触发，Done 之后再来一次必须重新给沿」 |
| `g2_sync_check.py` | 同步指令的重复调用 |
| `g2_motion_combo_check.py` | 一根轴能配哪些功能 |

改动前 `grep` 确认：`指令重启`、`Instruction Restart`、`可更新参数`、
`重新装载` 在包里**零命中**；`CommandAborted` 只在错误码表里出现过。

现场的真实形态是四条：**改了参数再给沿，位置却按「当前点 + 新位移」跑**
（参考点搞错，差出一个「当前已走距离」）、**改了不该改的参数，沿给了没反应
也不报错**、**实例已经 Done 了又给沿，以为是重启其实是新的运动**、
**沿打在另一个实例上，原实例莫名其妙 CommandAborted**。
四条里有三条不报错。

一条官方来源（西门子下载中心，2026-11-11）：
  《S7-200 SMART G2 指令重启》               materialaggregation_5633

用法
----
    python g2_restart_check.py map
    python g2_restart_check.py params --cmd MC_MoveRelative
    python g2_restart_check.py calc --origin 0 --current 46 --distance 150
    python g2_restart_check.py demo
    python g2_restart_check.py check 重启表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字、指令或
状态认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 实例状态, 触发方式, 改了参数, 轴状态, 轴类型, 当前段,
    给定速度, 参考点, 原始起始点, 原目标, 新值, 另一实例, 固件版本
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
# official：V3.2 起才有这个功能
FW_MIN = "V3.2"
FW_ORDER = ("V2.0", "V2.8", "V3.0", "V3.1", "V3.2", "V3.3")

CMD_ABS = "MC_MoveAbsolute"
CMD_REL = "MC_MoveRelative"
CMD_VEL = "MC_MoveVelocity"
CMD_STOP = "MC_Stop"
CMD_HALT = "MC_Halt"
CMD_GEAR = "MC_GearIn"
CMD_CAM = "MC_CamIn"
CMDS = (CMD_ABS, CMD_REL, CMD_VEL, CMD_STOP, CMD_HALT, CMD_GEAR, CMD_CAM)

# 包内见过、但**不在**官方允许清单里的指令（用于 RS2 说清楚是哪一类）
CMD_OTHER = ("MC_Home", "MC_Power", "MC_Reset", "MC_TouchProbe",
             "MC_AbortTrigger", "MC_MoveJog", "MC_MoveSuperImposed",
             "MC_GroupEnable", "MC_GroupDisable", "MC_GroupStop",
             "MC_MoveLinearAbsolute", "MC_MoveLinearRelative",
             "MC_MoveCircularAbsolute", "MC_MoveCircularRelative")

# official：可更新参数表（单轴五条 + 齿轮凸轮两条）
UPDATABLE = {
    CMD_ABS: ("Position", "Velocity", "Acceleration", "Deceleration"),
    CMD_REL: ("Distance", "Velocity", "Acceleration", "Deceleration"),
    CMD_VEL: ("Velocity", "Acceleration", "Deceleration"),
    CMD_STOP: ("Deceleration",),
    CMD_HALT: ("Deceleration",),
    CMD_GEAR: ("RatioNumerator", "RatioDenominator", "Acceleration",
               "Deceleration"),
    CMD_CAM: ("CamTable",),
}

# 包内认得的运动参数名（用于区分「认不出」与「不可更新」）
KNOWN_PARAMS = {
    "Position", "Distance", "Velocity", "Acceleration", "Deceleration",
    "Jerk", "Direction", "CamTable", "RatioNumerator", "RatioDenominator",
    "SpeedControlled", "BufferMode", "Execute", "Master", "Slave",
    "MasterOffset", "SlaveOffset", "StartMode", "WindowOnly",
}

# official 注意：MC_MoveVelocity 改 SpeedControlled 需上升沿才生效，
# 这个行为本身也算一次指令重启——所以它不落 RS6。
SPEEDCTRL = "SpeedControlled"

STATE_BUSY = ("BUSY", "BUFFER")
STATE_DONE = "DONE"
STATE_ERROR = "ERROR"
STATE_ABORT = "COMMANDABORTED"
STATE_IDLE = "未触发"
STATES = (STATE_BUSY[0], STATE_BUSY[1], STATE_DONE, STATE_ERROR,
          STATE_ABORT, STATE_IDLE)
STATE_ZH = {
    "BUSY": "Busy（执行中）",
    "BUFFER": "Buffer（排队未执行）",
    "DONE": "Done（已完成）",
    "ERROR": "Error（出错）",
    "COMMANDABORTED": "CommandAborted（被打断）",
    "未触发": "未触发（Execute 从没给过沿）",
}

EDGE_RISE = "上升沿"
EDGE_HOLD = "保持1"
EDGE_FALL = "下降沿"
EDGE_NONE = "无"
EDGES = (EDGE_RISE, EDGE_HOLD, EDGE_FALL, EDGE_NONE)

AX_DISABLED = "DISABLED"
AX_ERRORSTOP = "ERRORSTOP"
AX_STATES = ("DISABLED", "STANDBY", "STANDSTILL", "DISCRETEMOTION",
             "CONTINUOUSMOTION", "SYNCHRONIZEDMOTION", "HOMING", "STOPPING",
             "ERRORSTOP")

PHASE_END = ("C", "位置监视")
PHASE_VEL = ("速度监视",)
PHASES = ("A", "B", "C", "位置监视", "速度监视", "-")

REF_ORIGIN = "原始起始点"
REF_CURRENT = "当前轴位置"
REFS = (REF_ORIGIN, REF_CURRENT)

CHECK_CODES = ("RS0", "RS1", "RS2", "RS3", "RS4", "RS5", "RS6", "RS7",
               "RS8", "RS9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["RS5"] = "WARN"
SEVERITY["RS6"] = "WARN"
SEVERITY["RS7"] = "WARN"
SEVERITY["RS8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

BOUNDARY = [
    "只判这一行重启参数自不自洽，不读工程、不连设备、不改程序",
    "运动曲线怎么变、加减速规划算得对不对不判",
    "指令重启与中断在曲线形状上「基本一致」，本包不比较两者的曲线",
    "轴能不能跑、限位与急停在不在归现场的电气与安全回路",
    "可更新参数表只按官方这一页，官方没列的参数本包不当成可更新",
    "实例的 Busy 与 buffer 是运行时状态，离线只能按你填的那一列判",
    "MC_TouchProbe 在 Execute 置高期间改轴 ID 那条不判——探针不属这七条",
    "错误码含义归 motion_check.py，本工具不解释码（重启本来也不报错）",
    "本工具不改工程、不生成程序、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "state": ("state", "实例状态", "状态", "fb状态", "实例的状态"),
    "edge": ("edge", "触发方式", "触发", "沿", "execute"),
    "changed": ("changed", "改了参数", "修改的参数", "改的参数",
                "更新参数", "改了哪些参数"),
    "axis_state": ("axis_state", "轴状态", "轴的状态", "轴状态机"),
    "axis_type": ("axis_type", "轴类型", "轴种类", "轴型"),
    "phase": ("phase", "当前段", "运动段", "给定值段"),
    "given_v": ("given_v", "给定速度", "当前给定速度", "速度给定"),
    "ref_point": ("ref_point", "参考点", "参考基准", "目标位移参考点"),
    "origin": ("origin", "原始起始点", "起始点", "原起点", "原始起点"),
    "old_target": ("old_target", "原目标", "原目标位置", "第一次目标"),
    "new_value": ("new_value", "新值", "新目标", "新位移", "重启后的值"),
    "other_inst": ("other_inst", "另一实例", "是否另一实例", "触发对象"),
    "fw": ("fw", "固件版本", "版本", "固件"),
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
        return None, "指令没填——这一列要写允许重启的七条指令之一"
    u = _up(s).replace("_", "").replace("-", "")
    table = {
        "MCMOVEABSOLUTE": CMD_ABS, "绝对运动": CMD_ABS, "绝对定位": CMD_ABS,
        "MCMOVERELATIVE": CMD_REL, "相对运动": CMD_REL, "相对定位": CMD_REL,
        "MCMOVEVELOCITY": CMD_VEL, "速度运动": CMD_VEL, "速度控制": CMD_VEL,
        "MCSTOP": CMD_STOP, "停止": CMD_STOP,
        "MCHALT": CMD_HALT, "暂停": CMD_HALT, "halt": CMD_HALT,
        "MCGEARIN": CMD_GEAR, "齿轮同步": CMD_GEAR, "齿轮": CMD_GEAR,
        "MCCAMIN": CMD_CAM, "凸轮同步": CMD_CAM, "凸轮": CMD_CAM,
    }
    v = table.get(u)
    if v is None:
        for other in CMD_OTHER:
            if u == _up(other).replace("_", ""):
                # 包内认得、但不允许重启的指令：交给 RS2 判，
                # 不在这里当「认不出」
                return other, None
        return None, (f"指令「{s}」认不出——只认 MC_MoveAbsolute / "
                      f"MC_MoveRelative / MC_MoveVelocity / MC_Stop / "
                      f"MC_Halt / MC_GearIn / MC_CamIn")
    return v, None


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "BUSY": "BUSY", "执行中": "BUSY", "忙": "BUSY",
        "BUFFER": "BUFFER", "BUFFERED": "BUFFER", "排队": "BUFFER",
        "缓冲区": "BUFFER", "缓冲": "BUFFER",
        "DONE": "DONE", "完成": "DONE", "已完成": "DONE",
        "ERROR": "ERROR", "出错": "ERROR", "错误": "ERROR",
        "COMMANDABORTED": "COMMANDABORTED", "ABORTED": "COMMANDABORTED",
        "被打断": "COMMANDABORTED", "中止": "COMMANDABORTED",
        "未触发": "未触发", "没触发": "未触发", "IDLE": "未触发",
    }
    v = table.get(u)
    if v is None:
        return None, (f"实例状态「{s}」认不出——只认 Busy / Buffer / Done / "
                      f"Error / CommandAborted / 未触发")
    return v, None


def parse_edge(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in ("上升沿", "上升", "上升缘", "RISE", "RISING", "0->1", "01",
             "正跳变"):
        return EDGE_RISE, None
    if u in ("保持1", "保持", "常1", "常ON", "常通", "HOLD", "1"):
        return EDGE_HOLD, None
    if u in ("下降沿", "下降", "下降缘", "FALL", "FALLING", "1->0", "10",
             "负跳变"):
        return EDGE_FALL, None
    if u in ("无", "没有", "没给", "-"):
        return EDGE_NONE, None
    return None, (f"触发方式「{s}」认不出——只认上升沿 / 保持1 / 下降沿 / 无")


def parse_axis_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    alias = {
        "DISABLED": "DISABLED", "禁用": "DISABLED", "未使能": "DISABLED",
        "STANDBY": "STANDBY", "待机": "STANDBY",
        "STANDSTILL": "STANDSTILL", "静止": "STANDSTILL",
        "DISCRETEMOTION": "DISCRETEMOTION", "离散运动": "DISCRETEMOTION",
        "CONTINUOUSMOTION": "CONTINUOUSMOTION", "连续运动": "CONTINUOUSMOTION",
        "SYNCHRONIZEDMOTION": "SYNCHRONIZEDMOTION",
        "同步运动": "SYNCHRONIZEDMOTION",
        "HOMING": "HOMING", "回零中": "HOMING",
        "STOPPING": "STOPPING", "停止中": "STOPPING",
        "ERRORSTOP": "ERRORSTOP", "错误停止": "ERRORSTOP",
    }
    v = alias.get(u)
    if v is None:
        return None, (f"轴状态「{s}」认不出——写 Disabled / Standby / "
                      f"StandStill / DiscreteMotion / ContinuousMotion / "
                      f"SynchronizedMotion / Homing / Stopping / ErrorStop")
    return v, None


def parse_phase(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "A": "A", "A段": "A", "加速": "A", "加速段": "A",
        "B": "B", "B段": "B", "匀速": "B", "匀速段": "B",
        "C": "C", "C段": "C", "减速": "C", "减速段": "C",
        "位置监视": "位置监视", "位置环": "位置监视",
        "速度监视": "速度监视", "速度环": "速度监视",
        "-": "-", "无": "-",
    }
    v = table.get(u)
    if v is None:
        return None, (f"当前段「{s}」认不出——只认 A / B / C / 位置监视 / "
                      f"速度监视 / -")
    return v, None


def parse_ref(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in ("原始起始点", "原起始点", "原始起点", "原起点", "起始点", "ORIGIN"):
        return REF_ORIGIN, None
    if u in ("当前轴位置", "当前位置", "当前点", "CURRENT"):
        return REF_CURRENT, None
    return None, (f"参考点「{s}」认不出——只认原始起始点 / 当前轴位置")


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


def parse_fw(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s).replace("V", "")
    if u in ("20", "2.0"):
        return "V2.0", None
    if u in ("28", "2.8"):
        return "V2.8", None
    if u in ("30", "3.0"):
        return "V3.0", None
    if u in ("31", "3.1"):
        return "V3.1", None
    if u in ("32", "3.2"):
        return "V3.2", None
    if u in ("33", "3.3"):
        return "V3.3", None
    return None, f"固件版本「{s}」认不出——写 V2.0 / V2.8 / V3.0 / V3.1 / V3.2 / V3.3"


def fw_lt(fw: str, base: str) -> bool:
    try:
        return FW_ORDER.index(fw) < FW_ORDER.index(base)
    except ValueError:
        return False


def parse_changed(text: str | None) -> tuple[list[str], list[str], str | None]:
    """把「改了参数」拆成 (认得的, 认不出的, 错)。"""
    s = _s(text)
    if not s:
        return [], [], None
    raw = [p for p in re.split(r"[,;/、，\s]+", s) if p]
    known, unknown = [], []
    for p in raw:
        hit = None
        for name in KNOWN_PARAMS:
            if _up(name) == _up(p):
                hit = name
                break
        if hit is None:
            unknown.append(p)
        elif hit not in known:
            known.append(hit)
    return known, unknown, None


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    pos: dict[str, int] = {}
    norm = [re.sub(r"[\s_\-]", "", h).lower() for h in header]
    for key, names in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {re.sub(r"[\s_\-]", "", n).lower() for n in names}:
                pos[key] = i
                break
    return pos


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "CSV 读不出编码（试过 utf-8 / GBK / UTF-16）"
    rows_in = list(csv.reader(io.StringIO(text)))
    rows_in = [r for r in rows_in if any(_s(c) for c in r)]
    if not rows_in:
        return [], "CSV 是空的"
    header = rows_in[0]
    pos = _pick(header)
    need = ("seg", "cmd")
    lack = [k for k in need if k not in pos]
    if lack:
        label = {"seg": "段号", "cmd": "指令"}
        return [], ("表头缺列：" + "、".join(label[k] for k in lack) +
                    "（这一列必须有）")

    def cell(row: list[str], key: str) -> str:
        i = pos.get(key)
        if i is None or i >= len(row):
            return ""
        return _s(row[i])

    rows: list[dict] = []
    for i, raw_row in enumerate(rows_in[1:], start=1):
        g = {k: cell(raw_row, k) for k in COL_ALIAS}
        cmd, cmd_err = parse_cmd(g["cmd"])
        state, state_err = parse_state(g["state"])
        edge, edge_err = parse_edge(g["edge"])
        ax_state, ax_err = parse_axis_state(g["axis_state"])
        phase, phase_err = parse_phase(g["phase"])
        ref, ref_err = parse_ref(g["ref_point"])
        given_v, gv_err = parse_num(g["given_v"])
        origin, o_err = parse_num(g["origin"])
        old_target, ot_err = parse_num(g["old_target"])
        new_value, nv_err = parse_num(g["new_value"])
        fw, fw_err = parse_fw(g["fw"])
        changed, unknown, _ = parse_changed(g["changed"])

        errs = [e for e in (cmd_err, state_err, edge_err, ax_err, phase_err,
                            ref_err, gv_err, o_err, ot_err, nv_err, fw_err)
                if e]
        if unknown:
            errs.append("改了参数里认不出：" + "、".join(unknown) +
                        "（只认 " + " / ".join(sorted(KNOWN_PARAMS)) + "）")

        rows.append({
            "line": i,
            "seg": _s(g["seg"]),
            "cmd_raw": _s(g["cmd"]),
            "cmd": cmd,
            "state": state, "state_raw": _s(g["state"]),
            "edge": edge, "edge_raw": _s(g["edge"]),
            "changed": changed, "changed_raw": _s(g["changed"]),
            "axis_state": ax_state, "axis_raw": _s(g["axis_state"]),
            "axis_type": _up(g["axis_type"]),
            "phase": phase, "phase_raw": _s(g["phase"]),
            "given_v": given_v, "given_v_raw": _s(g["given_v"]),
            "ref": ref, "ref_raw": _s(g["ref_point"]),
            "origin": origin, "old_target": old_target,
            "new_value": new_value,
            "other": parse_bool(g["other_inst"]),
            "other_raw": _s(g["other_inst"]),
            "fw": fw, "fw_raw": _s(g["fw"]),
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


def targets(r: dict) -> tuple[float | None, float | None]:
    """按两种参考点各算一遍新目标：(相对原始起始点, 相对当前轴位置)。"""
    if r["new_value"] is None:
        return None, None
    by_origin = None
    if r["origin"] is not None:
        by_origin = r["origin"] + r["new_value"]
    return by_origin, None


def verdict(r: dict) -> str:
    if r["err"]:
        return "认不出"
    bits = []
    if r["cmd"]:
        bits.append(r["cmd"].replace("MC_Move", "").replace("MC_", ""))
    if r["state"]:
        bits.append(r["state"])
    if r["edge"]:
        bits.append(r["edge"])
    if r["changed"]:
        bits.append("改" + "+".join(r["changed"]))
    return " ".join(bits) if bits else "-"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_fw = 0
    no_state = 0
    no_edge = 0
    no_changed = 0
    no_phase = 0
    no_given = 0
    no_ref = 0

    for r in rows:
        if r["err"]:
            _add(findings, "RS0", _label(r), r["err"])
            continue

        if r["fw"] is None:
            no_fw += 1
        if r["state"] is None:
            no_state += 1
        if r["edge"] is None:
            no_edge += 1
        if not r["changed"]:
            no_changed += 1

        # ---- RS1 版本墙
        if r["fw"] is not None and fw_lt(r["fw"], FW_MIN):
            _add(findings, "RS1", _label(r),
                 f"固件 {r['fw']} 没有指令重启——官方「S7-200 SMART G2 从 V3.2 "
                 f"版本新增了指令重启功能」，而且「STEP 7-Micro/WIN SMART V3.2 "
                 f"及以上」才给这个能力；V3.1 及以下在 Busy 时给沿不会重新装载"
                 f"参数")
            continue

        # ---- RS2 指令不在允许清单里
        if r["cmd"] not in CMDS:
            _add(findings, "RS2", _label(r),
                 f"{r['cmd_raw']} 不支持指令重启——官方允许在运动状态下重启的"
                 f"只有七条：MC_MoveAbsolute、MC_MoveRelative、MC_Halt、"
                 f"MC_MoveVelocity、MC_Stop、MC_GearIn、MC_CamIn")
            continue

        # ---- RS3 实例已退出 Busy，或轴跑不了
        if r["state"] in (STATE_DONE, STATE_ERROR, STATE_ABORT):
            _add(findings, "RS3", _label(r),
                 f"实例已经是 {STATE_ZH[r['state']]}，不在 Busy——官方「实例已"
                 f"退出 Busy 状态：Done、CommandAborted 或 Error 已置位时，"
                 f"再次触发属于启动新的运动，不属于指令重启」，"
                 f"两种行为的参考点与 CommandAborted 都不一样")
            continue
        if r["state"] == STATE_IDLE:
            _add(findings, "RS3", _label(r),
                 f"实例从没被 Execute 上升沿启动过——官方前置条件第一条是"
                 f"「运动控制 FB 实例已由 Execute 上升沿触发并启动」，"
                 f"没启动过就没有「重启」可言")
            continue
        if r["axis_state"] in (AX_DISABLED, AX_ERRORSTOP):
            _add(findings, "RS3", _label(r),
                 f"轴处于 {r['axis_raw']}——官方「轴处于 Disabled 或 ErrorStop "
                 f"状态时无法执行运动指令；若故障原因未消除，即使完成重启，"
                 f"轴仍将重新进入 ErrorStop 状态」")
            continue

        # ---- RS4 触发方式不是 0→1
        if r["edge"] is not None and r["edge"] != EDGE_RISE:
            if r["edge"] == EDGE_FALL:
                msg = ("官方「Execute 的下降沿不会停止、亦不影响实际指令的"
                       "执行」——它既不停也不重启，这一行什么都不会发生")
            elif r["edge"] == EDGE_HOLD:
                msg = ("官方「指令重启必须通过 Execute 的 0→1 跳变实现，"
                       "Execute 保持为 1 不会触发重启」——一直给 1 等于没给")
            else:
                msg = ("没有沿就没有重启——官方「指令重启必须通过 Execute 的 "
                       "0→1 跳变实现」")
            _add(findings, "RS4", _label(r), msg)
            continue

        # ---- RS5 沿打在另一个实例上
        if r["other"] is True:
            _add(findings, "RS5", _label(r),
                 "这次上升沿打在另一个实例上——官方「若实际触发的是其它功能块"
                 "实例，系统按中断处理，原实例的 CommandAborted 将被置位；"
                 "可据此判断触发对象是否正确」，所以看到原实例 CommandAborted "
                 "先怀疑沿给错了地方")
            continue

        # ---- RS6 改了非可更新参数
        allowed = UPDATABLE[r["cmd"]]
        bad = [p for p in r["changed"] if p not in allowed]
        if bad and not (r["cmd"] == CMD_VEL and SPEEDCTRL in bad):
            _add(findings, "RS6", _label(r),
                 f"改了 {('、'.join(bad))}——{r['cmd']} 的可更新参数只有 "
                 f"{('、'.join(allowed))}。官方「如果修改了非可更新参数，"
                 f"即使重新触发功能块实例，系统也将忽略该触发请求」，"
                 f"不产生错误报告，所以现场看到的是「沿给了没反应」")
            continue

        # ---- RS7 目标位置更新发生在给定值结束之后
        touch_pos = [p for p in r["changed"] if p in ("Position", "Distance")]
        if touch_pos:
            if r["phase"] is None:
                no_phase += 1
            elif r["phase"] in PHASE_END:
                _add(findings, "RS7", _label(r),
                     f"当前段是 {r['phase']}，而这次改的是 "
                     f"{('、'.join(touch_pos))}——官方「目标位置的更新发生在"
                     f"给定值已经结束之后：以 IRT 轴为例，轴进入 C 段进行位置"
                     f"监视后，目标位置更新的重启将被忽略」")
                continue

        # ---- RS8 速度指令在给定速度已到 0 之后
        if r["cmd"] == CMD_VEL:
            if r["given_v"] is None:
                no_given += 1
            elif r["phase"] in PHASE_VEL and r["given_v"] == 0:
                _add(findings, "RS8", _label(r),
                     "速度指令的给定速度已经到 0、且进入速度监视——官方"
                     "「速度控制指令在给定速度已到 0 之后：以 IRT 轴为例，"
                     "进入速度监视后不再响应重启」")
                continue

        # ---- RS9 MC_MoveRelative 的参考点
        if r["cmd"] == CMD_REL:
            if r["ref"] is None:
                no_ref += 1
            elif r["ref"] == REF_CURRENT:
                _add(findings, "RS9", _label(r),
                     "MC_MoveRelative 的重启按「当前轴位置」算新位移——官方"
                     "「指令重启后目标位移相对于前一个运动的原始起始点计算，"
                     "因此最终停止位置为 150，而非重启触发点位置与新位移之和」，"
                     "按当前点算会多走一段「已经走过的距离」")
                continue

    if no_fw:
        blind.append(f"有 {no_fw} 行没给固件版本——V3.2 起才有指令重启，"
                     f"不给就判不了这一条")
    if no_state:
        blind.append(f"有 {no_state} 行没给实例状态——Busy 才算重启，"
                     f"Done / Error / CommandAborted 都已经是新的运动")
    if no_edge:
        blind.append(f"有 {no_edge} 行没给触发方式——保持为 1 与下降沿都不会"
                     f"触发重启，不给就判不了")
    if no_changed:
        blind.append(f"有 {no_changed} 行没说改了哪些参数——官方「仅在可更新"
                     f"参数被修改后…来实现」，不知道改了什么就判不了会不会生效")
    if no_phase:
        blind.append(f"有 {no_phase} 行改了目标位置却没给当前段——"
                     f"「给定值结束之后不再响应目标位置更新」这一条判不了")
    if no_given:
        blind.append(f"有 {no_given} 行是速度指令却没给当前给定速度——"
                     f"「给定速度到 0 之后不再响应重启」判不了")
    if no_ref:
        blind.append(f"有 {no_ref} 行是 MC_MoveRelative 却没给参考点——"
                     f"重启按原始起始点算还是按当前点算，结论差一整段行程")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"指令重启核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一条重启是怎么给的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 22)}"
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
    L.append("指令重启（Instruction Restart）总账")
    L.append("=" * 56)
    L.append("")
    L.append("一句话（official）：")
    L.append("  「在运动控制功能块（FB）实例处于 Busy 状态期间，通过向同一")
    L.append("  实例再次施加 Execute 上升沿，使该实例重新装载输入参数，并基于")
    L.append("  轴当前实时运动状态与新参数重新进行运动规划。」")
    L.append("  效果：不中止当前运动、不切换实例，就能改目标位置、速度、")
    L.append("  加减速度。")
    L.append("")
    L.append("版本墙（official）：")
    L.append("  S7-200 SMART G2 从 V3.2 版本新增；软件要 STEP 7-Micro/WIN")
    L.append("  SMART V3.2 及以上。V3.1 及以下没有这个功能。")
    L.append("")
    L.append("允许在运动状态下重启的七条（official）：")
    L.append("  MC_MoveAbsolute / MC_MoveRelative / MC_Halt /")
    L.append("  MC_MoveVelocity / MC_Stop / MC_GearIn / MC_CamIn")
    L.append("")
    L.append("前置条件（official）：")
    L.append("  · 实例已由 Execute 上升沿触发并启动")
    L.append("  · 该实例当前处于 Busy 状态（正在执行或处于 buffer 状态）")
    L.append("  · 该 FB 实例支持重复触发功能")
    L.append("  · 重新触发时提供的所有输入参数均合法")
    L.append("  重新触发后参数被更新，而且 CommandAborted 不会置位。")
    L.append("")
    L.append("可更新参数（official，params 子命令看单条）：")
    L.append("  指令                Position/Distance  Velocity  Acc  Dec  其它")
    L.append("  MC_MoveAbsolute           Y             Y      Y    Y")
    L.append("  MC_MoveRelative           Y             Y      Y    Y")
    L.append("  MC_MoveVelocity           -             Y      Y    Y")
    L.append("  MC_Stop                   -             -      -    Y")
    L.append("  MC_Halt                   -             -      -    Y")
    L.append("  MC_GearIn                 -             -      Y    Y")
    L.append("                            RatioNumerator / RatioDenominator 也可改")
    L.append("  MC_CamIn                  仅 CamTable")
    L.append("  改别的参数：系统忽略该触发请求，不产生错误报告。")
    L.append("")
    L.append("与中断（Abort）的区别（official）：")
    L.append("  两者的运动曲线变化「基本一致」，区别在「目标位移的参考点」：")
    L.append("    指令重启  目标位移相对于前一个运动的「原始起始点」")
    L.append("    中断      以指令触发时的「当前轴位置」为起点")
    L.append("  还有一个可观测的差别：指令重启不会让 CommandAborted 置位；")
    L.append("  以 BufferMode = 0（打断模式）触发其它实例时，被中断的指令")
    L.append("  其 CommandAborted 会置位。")
    L.append("  官方例子：起点 0、Distance 100，跑到 46 时改成 Distance 150，")
    L.append("  最终停在 150，而不是 46 + 150 = 196。")
    L.append("")
    L.append("不生效的四种情况（official）：")
    L.append("  1 修改了非可更新参数——忽略，且不报错")
    L.append("  2 目标位置的更新发生在给定值已经结束之后——IRT 轴进入 C 段")
    L.append("    进行位置监视后，目标位置更新的重启被忽略")
    L.append("  3 速度控制指令在给定速度已到 0 之后——进入速度监视后不再响应")
    L.append("  4 实例已退出 Busy——Done / CommandAborted / Error 置位后再触发")
    L.append("    属于「启动新的运动」，不属于指令重启")
    L.append("")
    L.append("六条注意（official）：")
    L.append("  · Execute 的下降沿不会停止、也不影响执行；重启必须 0→1，")
    L.append("    保持为 1 不触发")
    L.append("  · 若实际触发的是其它实例，按中断处理，原实例 CommandAborted")
    L.append("    置位——可据此判断触发对象是否正确")
    L.append("  · 处于 buffer 状态、尚未执行的实例同样算 Busy，再触发属重启")
    L.append("  · 轴 Disabled 或 ErrorStop 无法执行；故障未消除时即使重启，")
    L.append("    轴仍会重新进入 ErrorStop")
    L.append("  · MC_TouchProbe 的 Execute 置高期间改轴 ID，重新触发针对新轴 ID")
    L.append("  · MC_MoveVelocity 改 SpeedControlled 需上升沿才生效，这也算一次")
    L.append("    重启；MC_MoveJog 改该管脚立即生效")
    L.append("")
    L.append("警告（official）：")
    L.append("  运动中改目标位置或速度，可能导致机械超出预期行程或与其它设备")
    L.append("  干涉。应用前必须确认软硬限位、急停回路与机械防护有效。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 运动曲线怎么变、加减速规划算得对不对")
    L.append("  · 轴能不能跑、限位与急停在不在（那是电气与安全回路）")
    L.append("  · 探针在 Execute 置高期间改轴 ID（探针不属这七条）")
    L.append("  · 指令重启与中断的曲线形状差异（官方说「基本一致」）")
    L.append("  · 错误码含义 → motion_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _params(a) -> int:
    cmd, err = parse_cmd(a.cmd)
    if err:
        print(err, file=sys.stderr)
        return 3
    if cmd is None:
        print("要给 --cmd", file=sys.stderr)
        return 3
    if cmd not in UPDATABLE:
        print(f"{cmd} 不在允许重启的七条里——它没有可更新参数表可言",
              file=sys.stderr)
        return 3
    allowed = UPDATABLE[cmd]
    L: list[str] = []
    L.append(f"{cmd} 的可更新参数（official）")
    L.append("=" * 56)
    for p in allowed:
        L.append(f"  · {p}")
    L.append("")
    L.append(f"  共 {len(allowed)} 个。改其余参数（Jerk、Direction、BufferMode、")
    L.append("  Execute 等）不会被读取，官方「如果修改了非可更新参数，即使重新")
    L.append("  触发功能块实例，系统也将忽略该触发请求」，而且不产生错误报告。")
    if cmd == CMD_VEL:
        L.append("")
        L.append("  例外：MC_MoveVelocity 改 SpeedControlled 需上升沿才生效，")
        L.append("  这个行为本身也算一次指令重启；MC_MoveJog 改该管脚立即生效。")
    if cmd == CMD_REL:
        L.append("")
        L.append("  注意：Distance 相对于前一个运动的原始起始点，不是重启点。")
    if cmd == CMD_CAM:
        L.append("")
        L.append("  MC_CamIn 只有 CamTable 可改，其余管脚一概不读。")
    print("\n".join(L))
    return 0


def _calc(a) -> int:
    origin, err1 = parse_num(a.origin)
    current, err2 = parse_num(a.current)
    distance, err3 = parse_num(a.distance)
    for err in (err1, err2, err3):
        if err:
            print(err, file=sys.stderr)
            return 3
    if distance is None:
        print("要给 --distance（重启后新的位移）", file=sys.stderr)
        return 3
    if origin is None and current is None:
        print("至少给 --origin 或 --current 之一", file=sys.stderr)
        return 3

    L: list[str] = []
    L.append("重启后的停止位置（official 口径）")
    L.append("=" * 56)
    if origin is not None:
        L.append(f"  原始起始点 {_fmt(origin)} + 新位移 {_fmt(distance)}"
                 f" = {_fmt(origin + distance)}   ← 指令重启")
    if current is not None:
        L.append(f"  当前轴位置 {_fmt(current)} + 新位移 {_fmt(distance)}"
                 f" = {_fmt(current + distance)}   ← 中断")
    if origin is not None and current is not None:
        diff = current - origin
        L.append("")
        L.append(f"  两者相差 {_fmt(diff)}——正好是「重启之前已经走过的距离」。")
        L.append("  官方例子：起点 0、Distance 100，跑到 46 时改成 Distance 150，")
        L.append("  最终停在 150，而不是 46 + 150 = 196。")
        if diff != 0:
            L.append(f"  按当前点算会多走 {_fmt(diff)}，机械上就是这一段行程。")
    L.append("")
    L.append("  注意：这条口径只对 MC_MoveRelative 的 Distance 成立；")
    L.append("  MC_MoveAbsolute 的 Position 本来就是绝对位置，与参考点无关。")
    print("\n".join(L))
    return 0


# ---------------------------------------------------------------- demo
DEMO_COLS = ["段号", "指令", "实例状态", "触发方式", "改了参数", "轴状态",
             "轴类型", "当前段", "给定速度", "参考点", "原始起始点",
             "原目标", "新值", "另一实例", "固件版本"]
DEMO_KEYS = ["seg", "cmd", "state", "edge", "changed", "axis_state",
             "axis_type", "phase", "given_v", "ref_point", "origin",
             "old_target", "new_value", "other_inst", "fw"]


def _demo_rows() -> list[dict]:
    def rs(**kw):
        base = dict.fromkeys(DEMO_KEYS, "")
        base.update(seg="", cmd=CMD_REL, state="BUSY", edge="上升沿",
                    changed="Distance,Velocity", axis_state="DiscreteMotion",
                    axis_type="IRT", phase="B", given_v="5", ref_point="原始起始点",
                    origin="0", old_target="100", new_value="150",
                    other_inst="否", fw="V3.2")
        base.update(kw)
        return base

    return [
        # 干净：相对运动重启，参考点对
        rs(seg="1"),
        # 干净：绝对运动重启，改 Position
        rs(seg="2", cmd=CMD_ABS, changed="Position,Velocity"),
        # 干净：MC_Stop 只改 Deceleration
        rs(seg="3", cmd=CMD_STOP, changed="Deceleration", ref_point=""),
        # 干净：齿轮同步改比值
        rs(seg="4", cmd=CMD_GEAR, changed="RatioNumerator,RatioDenominator",
           ref_point=""),
        # 干净：buffer 里的实例也算 Busy
        rs(seg="5", state="BUFFER"),
        # 干净：MC_MoveVelocity 改 SpeedControlled（需上升沿，但算重启）
        rs(seg="6", cmd=CMD_VEL, changed="SpeedControlled", phase="B",
           given_v="10", ref_point=""),
        # RS0 指令认不出
        rs(seg="7", cmd="MC_Move"),
        # RS0 状态认不出
        rs(seg="8", state="跑着"),
        # RS1 V3.1 没有这个功能
        rs(seg="9", fw="V3.1"),
        # RS2 探针不支持重启
        rs(seg="10", cmd="MC_TouchProbe"),
        # RS3 实例已经 Done
        rs(seg="11", state="Done"),
        # RS3 轴在 ErrorStop
        rs(seg="12", axis_state="ErrorStop"),
        # RS4 一直保持 1
        rs(seg="13", edge="保持1"),
        # RS4 下降沿
        rs(seg="14", edge="下降沿"),
        # RS5 沿打在另一个实例上
        rs(seg="15", other_inst="是"),
        # RS6 MC_Halt 改了 Velocity
        rs(seg="16", cmd=CMD_HALT, changed="Velocity", ref_point=""),
        # RS7 目标位置更新在 C 段之后
        rs(seg="17", cmd=CMD_ABS, changed="Position", phase="C"),
        # RS8 速度指令给定速度已到 0
        rs(seg="18", cmd=CMD_VEL, changed="Velocity", phase="速度监视",
           given_v="0", ref_point=""),
        # RS9 参考点填了当前轴位置
        rs(seg="19", ref_point="当前轴位置"),
        # 盲区：没给固件版本
        rs(seg="20", fw=""),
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
        description="指令重启（Instruction Restart）的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="能力总账")
    p_par = sub.add_parser("params", help="某条指令的可更新参数")
    p_par.add_argument("--cmd", help="允许重启的七条指令之一（MC_MoveAbsolute / MC_Stop / MC_Halt 等，可填中文名）")
    p_calc = sub.add_parser("calc", help="重启后的停止位置")
    p_calc.add_argument("--origin", help="原始起始点")
    p_calc.add_argument("--current", help="当前轴位置")
    p_calc.add_argument("--distance", help="重启后的新位移")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="重启流程表 CSV（步骤、指令、状态、现象）")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0

    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.sub == "params":
        return _params(a)

    if a.sub == "calc":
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
