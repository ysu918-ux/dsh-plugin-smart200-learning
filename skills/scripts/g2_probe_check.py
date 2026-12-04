#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_probe_check.py — S7-200 SMART G2 探针（TouchProbe）的建立条件核对（离线只读）。

一句话：包内三层都有人管，**没有一处管「这一条探针命令建不立得起来」**：

| 工具 | 管什么 |
|---|---|
| `g2_motion_combo_check.py` | 一根轴能配哪些功能（轴类型与功能矩阵） |
| `io_conflict_check.py` | 这个 I/O 点被谁占了（X 系列，**还没有探针这一层**） |
| `hsc_check.py` | 高速计数的模式与输入点（计数层，不是探针） |
| `motion_check.py` | 错误码表（本工具只引用探针那 12 个码） |

改动前 `grep` 确认：`MC_TouchProbe`、`MC_AbortTrigger`、`ProbeType`、
`TriggerInput`、`RecordedPosition`、`ProbeStatus`、`位置锁存`、`探针输入`
在包里**全部零命中**（`MC_TouchProbe` 只在 `g2_torque_check.py` 的一句
「下一版候选」里出现过）。

现场的真实形态是四条：**抓不到位置**（窗口没开或方向反了）、
**抓到的位置是上一次的**（单次触发、Done 后没重新给沿）、
**两条探针互相打架**（同轴同 ProbeID，后一条静默报错退出）、
**只停了一条却全停了**（IRT 轴的 AbortTrigger 是整轴生效）。
四条里有三条不报错。

三条官方来源（西门子下载中心，均为 2026-11-11）：
  《S7-200 SMART G2 基本指令-MC_TouchProbe》   materialaggregation_5635
  《S7-200 SMART G2 基本指令-MC_AbortTrigger》  materialaggregation_5634
  《S7-200 SMART G2-IRT轴探针功能说明》         materialaggregation_5676

用法
----
    python g2_probe_check.py map
    python g2_probe_check.py calc --first 350 --last 10 --modulo 360
    python g2_probe_check.py demo
    python g2_probe_check.py check 探针表.csv [--fw V3.2] [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字、固件认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 轴类型, ProbeID, 触发沿, 窗口开关, 起始位置, 结束位置, 模长,
    轴状态, 已回零, 驱动器探针, 探针输入点, 输入点占用,
    同轴同ID另一条, 轴上有探针在跑, 同扫描另一条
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
CMD_TP = "MC_TouchProbe"
CMD_AB = "MC_AbortTrigger"
CMDS = (CMD_TP, CMD_AB)
CMD_ZH = {
    CMD_TP: "探针捕获",
    CMD_AB: "中止探针",
}

AX_IRT = "IRT"
AX_PTO = "PTO"
AX_ENC = "编码器"
AXES = (AX_IRT, AX_PTO, AX_ENC)

# official：探针装在哪一侧、谁做位置锁存
MODE_FOR = {
    AX_IRT: "驱动器模式",
    AX_PTO: "控制器模式",
    AX_ENC: "控制器模式",
}

# official：「每个单轴范围为 [I0.0~I1.7]」
INPUT_LOW = (0, 0)
INPUT_HIGH = (1, 7)

# official：TriggerEdge 0 = 上升沿、1 = 下降沿
EDGE_RISE = 0
EDGE_FALL = 1

# official：V3.2 起轴状态机为这三个时不能触发
STATE_BLOCKED = ("DISABLED", "HOMING", "ERRORSTOP")
STATE_ZH = {
    "DISABLED": "Disabled（未使能）",
    "STANDBY": "Standby（待机）",
    "DISCRETEMOTION": "DiscreteMotion（离散运动）",
    "CONTINUOUSMOTION": "ContinuousMotion（连续运动）",
    "SYNCHRONIZEDMOTION": "SynchronizedMotion（同步运动）",
    "HOMING": "Homing（回零中）",
    "STOPPING": "Stopping（停止中）",
    "ERRORSTOP": "ErrorStop（错误停止）",
}

# official：探针输入点不得与这七类冲突
OCCUPY = ("HSC", "INT", "LIMIT", "STP", "RPS", "ZP", "探针")

# official：探针相关错误码（5676 那一页的第 8 节整张表）
ERR = {
    "E_PROBE0": "0x000E",
    "E_PROBE1": "0x000F",
    "E_ID": "0x1020",
    "E_WINDOW": "0x1022",
    "E_EDGE": "0x1023",
    "E_NOTEN": "0x1024",
    "E_MODWIN": "0x1025",
    "E_BUSY": "0x2C00",
    "E_NOOBJ": "0x2C01",
    "E_HOMING": "0x2C02",
    "E_ENC": "0x2C03",
    "E_DRV": "0x2C04",
}

FW_V31 = "V3.1"
FW_V32 = "V3.2"
FW_DEFAULT = FW_V32

CHECK_CODES = ("PR0", "PR1", "PR2", "PR3", "PR4", "PR5", "PR6", "PR7",
               "PR8", "PR9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PR5"] = "WARN"
SEVERITY["PR8"] = "WARN"
SEVERITY["PR9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

BOUNDARY = [
    "只判这一行探针命令自不自洽，不读工程、不连设备、不改轴组态与驱动器参数",
    "轴类型与功能的完整矩阵归 g2_motion_combo_check.py，本工具只判"
    "「探针这三条路各要什么组态」",
    "I/O 点表的整体占用归 io_conflict_check.py，本工具只判官方为探针列出的"
    "那七类占用（HSC、INT、Limit、STP、RPS、ZP、其它探针）",
    "错误码含义归 motion_check.py 的错误码表，本工具只引用探针那 12 个码",
    "探针的实际锁存精度、抖动、信号电平与线长不在本工具里",
    "驱动器端怎么组态探针（S200 的引导式快速设置、DI0 与 DI1 勾选）"
    "在驱动器软件里，本工具只认「组态了没有」这一个结论",
    "MC_TouchProbe 的 FB 实例忙不忙、Execute 给了几个扫描周期是运行期行为，"
    "静态表里看不出来",
    "本工具不改工程、不生成组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "axis": ("axis", "轴类型", "轴种类", "轴型"),
    "probe_id": ("probeid", "probe_id", "探针号", "探针id", "编号",
                 "探针编号"),
    "edge": ("edge", "触发沿", "边沿", "沿", "triggeredge", "触发边缘"),
    "window_only": ("windowonly", "window_only", "窗口开关", "窗口",
                    "仅窗口", "窗口使能"),
    "first": ("first", "起始位置", "窗口起点", "起点", "firstposition"),
    "last": ("last", "结束位置", "窗口终点", "终点", "lastposition"),
    "modulo": ("modulo", "模长", "循环周期", "模数", "周期长度", "模长值"),
    "state": ("state", "轴状态", "状态", "轴状态机"),
    "homed": ("homed", "已回零", "回零", "回零标志"),
    "drv_probe": ("drv_probe", "驱动器探针", "驱动探针", "驱动器组态",
                  "驱动器探针组态", "驱动器侧探针"),
    "input": ("input", "探针输入点", "输入点", "探针点", "探针输入"),
    "occupied": ("occupied", "输入点占用", "点占用", "占用", "被谁占用"),
    "dup": ("dup", "同轴同id另一条", "同轴同id", "重复", "同轴同探针号另一条",
            "同轴同id已在跑"),
    "running": ("running", "轴上有探针在跑", "轴上探针数", "在跑探针数",
                "轴上有几条探针在跑", "轴上在跑"),
    "same_scan": ("same_scan", "同扫描另一条", "同扫描", "同时使能",
                  "同周期另一条"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "已组态", "组态了",
       "已使能", "在跑", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "未组态", "没组态", "不支持", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, ("指令没填——这一列要么写 MC_TouchProbe，要么写 "
                      "MC_AbortTrigger")
    u = _up(s).replace("_", "").replace("-", "")
    if u in ("MCTOUCHPROBE", "TOUCHPROBE", "探针捕获", "探针", "捕获",
             "位置锁存"):
        return CMD_TP, None
    if u in ("MCABORTTRIGGER", "ABORTTRIGGER", "中止探针", "中止", "取消探针"):
        return CMD_AB, None
    return None, (f"指令「{s}」认不出——只认 MC_TouchProbe（探针捕获）与 "
                  f"MC_AbortTrigger（中止探针）")


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "轴类型没填"
    u = _up(s)
    table = {
        "IRT": AX_IRT, "IRT轴": AX_IRT, "PNIRT": AX_IRT,
        "PROFINETIRT": AX_IRT, "等时": AX_IRT,
        "PTO": AX_PTO, "PTO轴": AX_PTO, "脉冲": AX_PTO, "脉冲轴": AX_PTO,
        "编码器": AX_ENC, "编码器轴": AX_ENC, "ENCODER": AX_ENC,
    }
    v = table.get(u)
    if v is None:
        return None, f"轴类型「{s}」认不出——只认 IRT / PTO / 编码器"
    return v, None


def parse_probe_id(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s).replace("PROBE", "").replace("探针", "").replace("#", "")
    if u in ("0", "1"):
        return int(u), None
    return None, (f"ProbeID「{s}」无效——官方错误码 {ERR['E_ID']}"
                  f"「指令的输入 ProbeID 无效（只能是 0 或 1）」")


def parse_edge(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in ("0", "上升", "上升沿", "上升缘", "RISE", "RISING", "正跳变"):
        return EDGE_RISE, None
    if u in ("1", "下降", "下降沿", "下降缘", "FALL", "FALLING", "负跳变"):
        return EDGE_FALL, None
    return None, (f"触发沿「{s}」认不出——官方错误码 {ERR['E_EDGE']}"
                  f"「中断沿触发模式非法（仅支持 0：上升沿，1：下降沿）」")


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
        "STANDBY": "STANDBY", "待机": "STANDBY", "就绪": "STANDBY",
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
                      f"DiscreteMotion / ContinuousMotion / "
                      f"SynchronizedMotion / Homing / Stopping / ErrorStop")
    return v, None


def parse_point(text: str | None) -> tuple[tuple[int, int] | None, str | None]:
    """把 I0.5 / I1.7 / Q0.0 解析成 (byte, bit)。"""
    s = _s(text)
    if not s:
        return None, None
    m = re.fullmatch(r"[Ii]?\s*([0-9]+)\.([0-7])", s)
    if not m:
        return None, f"输入点「{s}」认不出——写 I0.0 这种形式"
    return (int(m.group(1)), int(m.group(2))), None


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
        pid, pid_err = parse_probe_id(g.get("probe_id"))
        edge, edge_err = parse_edge(g.get("edge"))
        first, first_err = parse_num(g.get("first"))
        last, last_err = parse_num(g.get("last"))
        modulo, modulo_err = parse_num(g.get("modulo"))
        state, state_err = parse_state(g.get("state"))
        pt, pt_err = parse_point(g.get("input"))

        errs = [e for e in (cmd_err, axis_err, pid_err, edge_err, first_err,
                            last_err, modulo_err, state_err, pt_err) if e]

        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": cmd,
            "axis_raw": _s(g.get("axis")),
            "axis": axis,
            "pid": pid, "pid_raw": _s(g.get("probe_id")),
            "edge": edge, "edge_raw": _s(g.get("edge")),
            "window_raw": _s(g.get("window_only")),
            "window": parse_bool(g.get("window_only")),
            "first": first, "first_raw": _s(g.get("first")),
            "last": last, "last_raw": _s(g.get("last")),
            "modulo": modulo, "modulo_raw": _s(g.get("modulo")),
            "state": state, "state_raw": _s(g.get("state")),
            "homed": parse_bool(g.get("homed")),
            "drv": parse_bool(g.get("drv_probe")),
            "pt": pt, "pt_raw": _s(g.get("input")),
            "occupied_raw": _s(g.get("occupied")),
            "dup": parse_bool(g.get("dup")),
            "running_raw": _s(g.get("running")),
            "running": _parse_count(g.get("running")),
            "same_scan": parse_bool(g.get("same_scan")),
            "err": (errs[0] if errs else None),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _parse_count(text: str | None) -> int | None:
    """「轴上有探针在跑」列：认数字，也认「是 / 否」。"""
    s = _up(text)
    if not s:
        return None
    if re.fullmatch(r"\d+", s):
        return int(s)
    b = parse_bool(text)
    if b is None:
        return None
    return 1 if b else 0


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


def _is_modulo(r: dict) -> bool:
    """模长填了就是模态轴，没填就是线性轴。"""
    return r["modulo"] is not None


def _window_on(r: dict) -> bool:
    """窗口开没开：明说了按明说的；留空时「填了位置就算开」。"""
    if r["window"] is not None:
        return r["window"]
    return r["first"] is not None or r["last"] is not None


def _wrong_params(r: dict) -> list[str]:
    """这一条指令没有、但这一行填了的参数。"""
    bad = []
    if r["cmd"] == CMD_AB:
        if r["window_raw"]:
            bad.append("窗口开关（WindowOnly 是 MC_TouchProbe 的引脚，"
                       "MC_AbortTrigger 只有 Axis / TriggerInput / Execute "
                       "三个引脚）")
        if r["first_raw"] or r["last_raw"]:
            bad.append("窗口位置（FirstPosition 与 LastPosition 是 "
                       "MC_TouchProbe 的引脚，AbortTrigger 不看窗口）")
    return bad


def verdict(r: dict) -> str:
    """一句话结论，给一览用。"""
    if r["err"]:
        return "认不出"
    what = CMD_ZH[r["cmd"]]
    pid = f" probe{r['pid']}" if r["pid"] is not None else ""
    win = ""
    if r["cmd"] == CMD_TP and _window_on(r):
        tail = " 跨零点" if (_is_modulo(r) and r["first"] is not None
                          and r["last"] is not None
                          and r["last"] < r["first"]) else ""
        win = f" 窗口 {_fmt(r['first'])}→{_fmt(r['last'])}{tail}"
    mod = f" 模长{_fmt(r['modulo'])}" if _is_modulo(r) else ""
    edge = ""
    if r["cmd"] == CMD_TP and r["edge"] is not None:
        edge = " 上升沿" if r["edge"] == EDGE_RISE else " 下降沿"
    return f"{r['axis_raw']} {what}{pid}{edge}{win}{mod}"


def check(rows: list[dict], fw: str = FW_DEFAULT) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_pid = 0
    no_state = 0
    no_homed = 0
    no_drv = 0
    no_dup = 0
    no_running = 0

    for r in rows:
        if r["err"]:
            _add(findings, "PR0", _label(r), r["err"])
            continue

        bad = _wrong_params(r)
        if bad:
            _add(findings, "PR0", _label(r),
                 "；".join(bad) + "——填给一条没有这个引脚的指令，系统不会读它，"
                 "但人会以为它生效了")
            continue

        # ---- PR1 探针装在哪一侧、组没组（硬件墙）
        if r["axis"] == AX_IRT:
            if r["pt_raw"]:
                _add(findings, "PR1", _label(r),
                     f"IRT 轴是驱动器模式——探针接驱动器侧、由驱动器锁存，"
                     f"官方原话「PLC 程序中无需、也不能在轴组态里分配探针"
                     f"输入点」，这一行却填了探针输入点 {r['pt_raw']}")
                continue
            if r["drv"] is False:
                _add(findings, "PR1", _label(r),
                     f"IRT 轴的驱动器探针没组态——官方前置条件「对于 PN IRT 轴，"
                     f"驱动器的探针功能配置成功」，不满足时报 "
                     f"{ERR['E_DRV']}「驱动器不支持探针功能」")
                continue
            if r["drv"] is None:
                no_drv += 1
        else:
            if not r["pt_raw"]:
                _add(findings, "PR1", _label(r),
                     f"{r['axis_raw']} 是控制器模式——探针接 CPU 侧数字量输入"
                     f"（I0.0~I1.7）、由 PLC 直接检测并读取总线周期反馈位置，"
                     f"这一行没填探针输入点")
                continue

        # ---- PR2 前置条件（V3.2 起收紧）
        if fw != FW_V31:
            if r["state"] in STATE_BLOCKED:
                zh = STATE_ZH.get(r["state"], r["state"])
                if r["state"] == "HOMING":
                    _add(findings, "PR2", _label(r),
                         f"轴状态是 {zh}——官方错误码 {ERR['E_HOMING']}"
                         f"「执行时发现轴正在执行回零操作」，回零期间不能调 "
                         f"MC_TouchProbe 或 MC_AbortTrigger")
                else:
                    _add(findings, "PR2", _label(r),
                         f"轴状态是 {zh}——V3.2 起「轴状态机为 Disabled、"
                         f"Homing 或 ErrorStop 时，不能触发 MC_TouchProbe」，"
                         f"V3.1 上这一条不成立")
                continue
            if r["homed"] is False:
                _add(findings, "PR2", _label(r),
                     f"回零标志 Homed 没置位——V3.2 起「回零标志（Homed）"
                     f"未置位时，不能触发 MC_TouchProbe」；V3.1 上这一条"
                     f"不成立，从 V3.1 迁上来的程序最容易漏补使能与回零逻辑")
                continue
            if r["state"] is None:
                no_state += 1
            if r["homed"] is None:
                no_homed += 1

        # ---- PR3 同轴同 ProbeID 已经有另一条在跑
        if r["cmd"] == CMD_TP:
            if r["pid"] is None:
                no_pid += 1
            if r["dup"] is True:
                _add(findings, "PR3", _label(r),
                     f"同一轴号、同一 ProbeID 已经有另一条 MC_TouchProbe 在跑"
                     f"——官方「如果两个 MC_TouchProbe 命令具有相同的轴编号和"
                     f"探针 ID，则后一个命令报错退出，前一个命令执行不受"
                     f"影响」，所以两条都想抓位置时后一条永远抓不到，"
                     f"而前一条照跑")
                continue
            if r["dup"] is None:
                no_dup += 1

        # ---- PR4 AbortTrigger 得有个对象
        if r["cmd"] == CMD_AB:
            if r["running"] is None:
                no_running += 1
            elif r["running"] == 0:
                _add(findings, "PR4", _label(r),
                     f"轴上没有正在运行的 MC_TouchProbe——AbortTrigger 的"
                     f"前置条件就是「轴上正在运行 MC_TouchProbe 指令」，"
                     f"不满足报 {ERR['E_NOOBJ']}")
                continue
            elif r["axis"] == AX_IRT and r["running"] >= 2:
                _add(findings, "PR5", _label(r),
                     f"IRT 轴的 AbortTrigger 会把这条轴上所有激活的探针一起"
                     f"停掉——官方「由于底层协议定义的 AbortTrigger 命令针对"
                     f"指定轴上的所有 TouchProbe 实例生效，而非单个」，"
                     f"这一行显示该轴上有 {r['running']} 条在跑，想只停一条"
                     f"做不到；PTO 轴才是「仅中断指定 probeID」")
                continue

        # ---- PR6 控制器模式的输入点能不能用
        if r["axis"] != AX_IRT:
            if r["pt"] is not None:
                if not (INPUT_LOW <= r["pt"] <= INPUT_HIGH):
                    code = ERR["E_PROBE0"] if r["pid"] == 0 else ERR["E_PROBE1"]
                    _add(findings, "PR6", _label(r),
                         f"探针输入点 {r['pt_raw']} 超出范围——官方「每个单轴"
                         f"范围为 [I0.0~I1.7]」，越界报 {code}「探针 "
                         f"{r['pid'] if r['pid'] is not None else '?'} 输入点"
                         f"被占用或者输入点超出范围」")
                    continue
                if r["occupied_raw"]:
                    code = ERR["E_PROBE0"] if r["pid"] == 0 else ERR["E_PROBE1"]
                    _add(findings, "PR6", _label(r),
                         f"探针输入点 {r['pt_raw']} 已被 "
                         f"{r['occupied_raw']} 占用——官方「这些探针不得与 "
                         f"HSC、INT、Limit、STP、RPS、ZP 或任何其它正在使用的"
                         f"探针输入冲突」，冲突时报 {code}")
                    continue

        # ---- PR7 模态轴的窗口范围
        if r["cmd"] == CMD_TP and _is_modulo(r) and _window_on(r):
            over = [v for v in (r["first"], r["last"])
                    if v is not None and (v < 0 or v > r["modulo"])]
            if over:
                _add(findings, "PR7", _label(r),
                     f"模态轴（模长 {_fmt(r['modulo'])}）在 WindowOnly=TRUE 时"
                     f"填了 {_fmt(over[0])}——官方错误码 {ERR['E_MODWIN']}"
                     f"「WindowOnly = TRUE 时，模态轴 FirstPosition / "
                     f"LastPosition 不在范围（0~模长）」")
                continue

        # ---- PR8 同一次扫描里两条一起使能
        if r["same_scan"] is True:
            _add(findings, "PR8", _label(r),
                 f"同一次扫描里 MC_TouchProbe 与 MC_AbortTrigger 同时使能"
                 f"——官方「MC_AbortTrigger 先执行则报错；MC_TouchProbe 先"
                 f"执行，则 MC_AbortTrigger 取消 MC_TouchProbe 操作」，"
                 f"结果取决于执行顺序，本包不裁决，只提醒别靠这个顺序干活")
            continue

        # ---- PR9 填了等于没填
        if r["cmd"] == CMD_TP:
            if r["window"] is False and (r["first_raw"] or r["last_raw"]):
                _add(findings, "PR9", _label(r),
                     f"WindowOnly 填的是否，却又给了起始位置与结束位置"
                     f"——官方「如果设置为 True，则仅在窗口期内"
                     f"（FirstPosition~LastPosition）的触发事件有效」，"
                     f"窗口不开时这两个位置不参与判断，填了等于没填")
                continue
            if (not _is_modulo(r) and r["first"] is not None
                    and r["last"] is not None and r["first"] > r["last"]):
                _add(findings, "PR9", _label(r),
                     f"线性轴（没给模长）的起始位置 {_fmt(r['first'])} 大于"
                     f"结束位置 {_fmt(r['last'])}——官方说窗口是「FirstPosition"
                     f" 顺时针至 LastPosition」，线性轴没有循环、顺时针就是"
                     f"正向，区间为空意味着永远不触发")
                continue

    if no_pid:
        blind.append(f"有 {no_pid} 行没给 ProbeID——探针号决定用 probe0 还是 "
                     f"probe1，也决定越界时报 {ERR['E_PROBE0']} 还是 "
                     f"{ERR['E_PROBE1']}")
    if no_state:
        blind.append(f"有 {no_state} 行没给轴状态——V3.2 起 Disabled、Homing、"
                     f"ErrorStop 三种状态下不能触发，没给就判不了")
    if no_homed:
        blind.append(f"有 {no_homed} 行没给回零标志——V3.2 起 Homed 未置位"
                     f"不能触发，没给就判不了")
    if no_drv:
        blind.append(f"有 {no_drv} 行是 IRT 轴但没说驱动器探针组没组态——"
                     f"那是驱动器模式的前提")
    if no_dup:
        blind.append(f"有 {no_dup} 行是 MC_TouchProbe 但没说同轴同 ProbeID "
                     f"是否已有另一条在跑")
    if no_running:
        blind.append(f"有 {no_running} 行是 MC_AbortTrigger 但没给轴上有几条"
                     f"探针在跑——那是它唯一的前置条件")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict],
           fw: str = FW_DEFAULT) -> str:
    L: list[str] = []
    L.append(f"探针建立条件核对 —— {len(rows)} 段（按 {fw} 判）")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一条探针命令是怎么配的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 18)}"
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
    L.append("探针（TouchProbe）总账")
    L.append("=" * 56)
    L.append("")
    L.append("两条指令（official）：")
    L.append("  MC_TouchProbe     探针触发时捕获并记录轴的当前位置")
    L.append("  MC_AbortTrigger   取消或中止一个已激活的 MC_TouchProbe 操作")
    L.append("")
    L.append("探针装在哪一侧，由轴类型决定（official）：")
    L.append("  轴类型    位置检测方   探针接入        位置来源        组态位置")
    L.append("  PN IRT    驱动器       驱动器侧        PROFIdrive 报文  驱动器（如 S200）")
    L.append("  PTO       PLC           CPU I0.0~I1.7   总线周期反馈    轴组态")
    L.append("  编码器     PLC           CPU I0.0~I1.7   总线周期反馈    轴组态")
    L.append("")
    L.append("  官方原话：「对于 PN IRT 轴，TouchProbe 仅支持驱动器模式，")
    L.append("  由驱动器执行探针位置检测，须在驱动器端组态探针。而 PTO 和")
    L.append("  编码器仅支持控制器模式，直接读取 PLC 接收到的总线周期反馈位置。」")
    L.append("  所以 IRT 轴上「在轴组态里分配探针输入点」这件事是不存在的：")
    L.append("  「PLC 程序中无需、也不能在轴组态里分配探针输入点」。")
    L.append("")
    L.append("MC_TouchProbe 的引脚（official）：")
    L.append("  Axis            轴名称")
    L.append("  TriggerInput    引用触发信号源，需建 MC_TRIGGER_REF 类型的全局变量")
    L.append("  Execute         上升沿触发该指令")
    L.append("  WindowOnly      TRUE 则仅在窗口期内（FirstPosition~LastPosition）")
    L.append("                  的触发事件有效")
    L.append("  FirstPosition   接受触发事件的起始位置（正方向），值包含在窗口中")
    L.append("  LastPosition    窗口的停止位置，值包含在窗口中")
    L.append("  输出            RecordedPosition / Done / Busy / CommandAborted /")
    L.append("                  Error / ErrorID")
    L.append("")
    L.append("MC_TRIGGER_REF 的两个要素（official）：")
    L.append("  ProbeID      0 → 已关联轴组态 probe0；1 → 已关联轴组态 probe1")
    L.append("  TriggerEdge  0 → 探针的上升沿有效；1 → 探针的下降沿有效")
    L.append("")
    L.append("窗口的方向（official 原文）：")
    L.append("  「窗口范围是指 FirstPosition 顺时针至 LastPosition」")
    L.append("  所以模态轴上 First 大于 Last 是合法的（跨零点），")
    L.append("  线性轴上 First 大于 Last 则区间为空、永远不触发。")
    L.append("  线性轴「仅当轴当前位置处于 FirstPosition 与 LastPosition 区间内")
    L.append("  时，TouchProbe 才检测探针并输出有效结果」；")
    L.append("  模态轴「FirstPosition 与 LastPosition 对循环周期求模」。")
    L.append("")
    L.append("单次触发（official 原文）：")
    L.append("  「MC_TouchProbe 仅支持单次触发：探针成功检测到一次后 Done 置为")
    L.append("  TRUE，功能块完成；需再次捕获须重新施加 Execute 上升沿。」")
    L.append("  以及「当 MC_TouchProbe 处于 Busy 状态时，即使轴已超出")
    L.append("  [FirstPosition, LastPosition] 且探针未触发，指令仍继续检测，")
    L.append("  不会报错」——所以「跑过了还没停」是正常的，别当成窗口没生效。")
    L.append("")
    L.append("V3.1 与 V3.2 的差别（official）：")
    L.append("  V3.1  探针与轴状态机无关、与回零标志无关，可在较宽泛的条件下触发")
    L.append("  V3.2  轴状态机为 Disabled、Homing 或 ErrorStop 时不能触发；")
    L.append("        回零标志 Homed 未置位时不能触发")
    L.append("  从 V3.1 迁上来的程序要补使能与回零逻辑，否则指令因前置条件")
    L.append("  不满足而无法执行——这一条是本工具 --fw 的唯一用途。")
    L.append("")
    L.append("两条指令的差别（official）：")
    L.append("  IRT 轴  「由于底层协议定义的 AbortTrigger 命令针对指定轴上的所有")
    L.append("          TouchProbe 实例生效，而非单个」，AbortTrigger 会终止")
    L.append("          该轴上所有当前激活的 TouchProbe")
    L.append("  PTO 轴  「仅中断指定轴上具有特定 probeID 的探针」")
    L.append("  所以同一根 IRT 轴上开两个探针时，「只停第二个」做不到。")
    L.append("")
    L.append("超驰响应（official）：")
    L.append("  · MC_TouchProbe 可由 MC_AbortTrigger 中止")
    L.append("  · MC_TouchProbe 无法被任何运动控制指令缓冲")
    L.append("  · 新的 MC_TouchProbe 不会中止或缓冲任何其他激活的运动控制指令")
    L.append("  · 即使 AbortTrigger 的 Execute 置位，MC_TouchProbe 的")
    L.append("    CommandAborted 也不会立即变高，于下一个 IPO 周期生效")
    L.append("  · 两条在下一个 IPO 之前同时使能：AbortTrigger 先执行则报错；")
    L.append("    TouchProbe 先执行则 AbortTrigger 取消 TouchProbe")
    L.append("")
    L.append("输入点的硬约束（official）：")
    L.append("  「每个单轴范围为 [I0.0~I1.7]。这些探针不得与 HSC、INT、Limit、")
    L.append("  STP、RPS、ZP 或任何其它正在使用的探针输入冲突。」")
    L.append("")
    L.append("探针相关错误码（official，5676 第 8 节整张表）：")
    L.append(f"  {ERR['E_PROBE0']}  探针 0 输入点被占用或者输入点超出范围")
    L.append(f"  {ERR['E_PROBE1']}  探针 1 输入点被占用或者输入点超出范围")
    L.append(f"  {ERR['E_ID']}  指令的输入 ProbeID 无效（只能是 0 或 1）")
    L.append(f"  {ERR['E_WINDOW']}  有窗口时 WindowStart / WindowEnd 非法，"
             f"超过浮点数最大/最小限制")
    L.append(f"  {ERR['E_EDGE']}  中断沿触发模式非法（仅支持 0 上升沿、1 下降沿）")
    L.append(f"  {ERR['E_NOTEN']}  探针未启用")
    L.append(f"  {ERR['E_MODWIN']}  WindowOnly = TRUE 时，模态轴 FirstPosition /")
    L.append(f"          LastPosition 不在范围（0~模长）")
    L.append(f"  {ERR['E_BUSY']}  Busy = TRUE 时再次调用 Execute")
    L.append(f"  {ERR['E_NOOBJ']}  执行 MC_AbortTrigger 时发现没有运行 MC_TouchProbe")
    L.append(f"  {ERR['E_HOMING']}  执行时发现轴正在执行回零操作")
    L.append(f"  {ERR['E_ENC']}  编码器错误（仅供 PN IRT 轴）")
    L.append(f"  {ERR['E_DRV']}  驱动器不支持探针功能（仅供 PN IRT 轴）")
    L.append("")
    L.append("S200 侧的探针（official）：")
    L.append("  · 只有 DI0、DI1 可用于测量输入，要在「引导式快速设置 → IO 配置」")
    L.append("    里勾上「用作测头」")
    L.append("  · 测量输入在驱动中处理，用 PROFIdrive 报文的编码器控制字与状态字")
    L.append("  · PROFIdrive 报文中实际值同时只有一个测量输入可以生效")
    L.append("  · 最多可用 PROFIdrive 配置 2 个测量输入")
    L.append("")
    L.append("本包不判：")
    L.append("  · 探针的实际锁存精度、抖动、信号电平与线长")
    L.append("  · 驱动器端怎么组态探针（在驱动器软件里，只看「组了没有」）")
    L.append("  · FB 实例忙不忙、Execute 给了几个扫描周期（运行期行为）")
    L.append("  · 轴类型与功能的完整矩阵 → g2_motion_combo_check.py")
    L.append("  · I/O 点表的整体占用 → io_conflict_check.py")
    L.append("  · 错误码含义 → motion_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- calc
def _calc(a) -> int:
    first, err1 = parse_num(a.first)
    last, err2 = parse_num(a.last)
    modulo, err3 = parse_num(a.modulo)
    for e in (err1, err2, err3):
        if e:
            print(e, file=sys.stderr)
            return 3
    if first is None or last is None:
        print("要同时给 --first 与 --last（窗口的起点与终点）", file=sys.stderr)
        return 3
    if modulo is not None and modulo <= 0:
        print(f"模长要给正数，收到 {modulo:g}", file=sys.stderr)
        return 3

    L: list[str] = []
    if modulo is None:
        L.append("线性轴（没给模长）")
        L.append(f"  窗口 {_fmt(first)} → {_fmt(last)}")
        L.append(f"  长度 {_fmt(last - first)}")
        if last < first:
            L.append("  区间为空：线性轴没有循环，「顺时针」就是正向，"
                     "First 大于 Last 等于永远不触发")
        elif last == first:
            L.append("  长度 0：窗口退化成一点，只有恰好停在这一点才可能命中")
        else:
            L.append("  区间正常，轴位置落在两端之间（含端点）时才检测探针")
    else:
        L.append(f"模态轴（模长 {_fmt(modulo)}）")
        L.append(f"  窗口 {_fmt(first)} 顺时针 → {_fmt(last)}")
        span = (last - first) % modulo
        L.append(f"  长度 {_fmt(span)}（按模长求模）")
        cross = last < first
        L.append("  跨零点：" + ("是——窗口绕过 0 点" if cross else "否"))
        over = [v for v in (first, last) if v < 0 or v > modulo]
        if over:
            L.append(f"  {_fmt(over[0])} 不在 [0, {_fmt(modulo)}] 里："
                     f"WindowOnly=TRUE 时报 {ERR['E_MODWIN']}"
                     f"「模态轴 FirstPosition / LastPosition 不在范围」；"
                     f"WindowOnly=FALSE 时官方说会对循环周期求模，"
                     f"填的值和生效的值不是一回事")
        else:
            L.append(f"  两个端点都在 [0, {_fmt(modulo)}] 里，合法")
    L.append("")
    L.append("官方原话：「窗口范围是指 FirstPosition 顺时针至 LastPosition」；")
    L.append("模态轴「FirstPosition 与 LastPosition 对循环周期求模」。")
    print("\n".join(L))
    return 0


# ---------------------------------------------------------------- demo
DEMO_COLS = ["段号", "指令", "轴类型", "ProbeID", "触发沿", "窗口开关",
             "起始位置", "结束位置", "模长", "轴状态", "已回零",
             "驱动器探针", "探针输入点", "输入点占用", "同轴同ID另一条",
             "轴上有探针在跑", "同扫描另一条"]
DEMO_KEYS = ["seg", "cmd", "axis", "probe_id", "edge", "window_only",
             "first", "last", "modulo", "state", "homed", "drv_probe",
             "input", "occupied", "dup", "running", "same_scan"]


def _demo_rows() -> list[dict]:
    def row(**kw):
        base = dict.fromkeys(DEMO_KEYS, "")
        base.update(seg="", cmd=CMD_TP, axis=AX_IRT, probe_id="0",
                    edge="0", window_only="是", first="0", last="360",
                    modulo="", state="Standby", homed="是",
                    drv_probe="已组态", input="", occupied="", dup="否",
                    running="", same_scan="否")
        base.update(kw)
        return base

    return [
        # 干净：IRT 驱动器模式、窗口 0~360
        row(seg="1"),
        # 干净：PTO 控制器模式、输入点 I0.5
        row(seg="2", axis=AX_PTO, input="I0.5", drv_probe=""),
        # 干净：AbortTrigger 停一条 IRT 探针
        row(seg="3", cmd=CMD_AB, edge="", window_only="", first="", last="",
            running="1"),
        # PR0 指令名认不出
        row(seg="4", cmd="MC_Probe"),
        # PR0 ProbeID 填 2
        row(seg="5", probe_id="2"),
        # PR0 AbortTrigger 填了窗口
        row(seg="6", cmd=CMD_AB, edge="", running="1"),
        # PR1 IRT 轴填了探针输入点
        row(seg="7", input="I0.2"),
        # PR1 PTO 轴没填输入点
        row(seg="8", axis=AX_PTO, input="", drv_probe=""),
        # PR1 IRT 驱动器探针没组态
        row(seg="9", drv_probe="未组态"),
        # PR2 轴状态 Disabled
        row(seg="10", state="Disabled"),
        # PR2 未回零
        row(seg="11", homed="否"),
        # PR3 同轴同 ID 已有另一条在跑
        row(seg="12", dup="是"),
        # PR4 Abort 时轴上没有探针
        row(seg="13", cmd=CMD_AB, edge="", window_only="", first="", last="",
            running="0"),
        # PR5 IRT 轴上有两条探针，Abort 会全停
        row(seg="14", cmd=CMD_AB, edge="", window_only="", first="", last="",
            running="2"),
        # PR6 输入点超出 I0.0~I1.7
        row(seg="15", axis=AX_PTO, input="I2.0", drv_probe=""),
        # PR6 输入点被 HSC 占用
        row(seg="16", axis=AX_PTO, input="I0.5", occupied="HSC6",
            drv_probe=""),
        # PR7 模态轴窗口超出模长
        row(seg="17", modulo="360", first="400", last="20"),
        # PR8 同扫描两条一起使能
        row(seg="18", same_scan="是"),
        # PR9 窗口不开却给了位置
        row(seg="19", window_only="否", first="10", last="20"),
        # PR9 线性轴 First 大于 Last
        row(seg="20", first="350", last="10"),
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(DEMO_COLS)
    for r in _demo_rows():
        w.writerow([r[k] for k in DEMO_KEYS])
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def parse_fw(text: str | None) -> tuple[str | None, str | None]:
    s = _up(text)
    if not s:
        return FW_DEFAULT, None
    if s in ("V3.1", "3.1", "V31", "G1"):
        return FW_V31, None
    if s in ("V3.2", "3.2", "V32", "V3.3", "3.3", "V33"):
        return FW_V32, None
    return None, f"固件「{text}」认不出——只认 V3.1 与 V3.2（V3.3 按 V3.2 判）"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="探针（TouchProbe）的建立条件核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="窗口长度与是否跨零点")
    p_calc.add_argument("--first", help="窗口起始位置 FirstPosition")
    p_calc.add_argument("--last", help="窗口结束位置 LastPosition")
    p_calc.add_argument("--modulo", help="模长（模态轴才给）")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="探针组态表 CSV（输入点、触发沿、用途）")
    p_check.add_argument("--fw", default=None,
                         help="固件版本 V3.1 / V3.2（默认 V3.2）")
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

    fw, fw_err = parse_fw(a.fw)
    if fw_err:
        print(fw_err, file=sys.stderr)
        return 3

    rows, err = load_rows(Path(a.csv))
    if err:
        print(err, file=sys.stderr)
        return 3

    if a.map:
        print(_map_text())
        print()

    findings, blind = check(rows, fw)

    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "fw": fw,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows, fw))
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
