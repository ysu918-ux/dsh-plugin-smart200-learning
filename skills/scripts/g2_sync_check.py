#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""齿轮与凸轮同步的建立条件核对（S7-200 SMART G2，离线只读）

判什么
------
G2 的同步指令有两条：`MC_GearIn`（按减速比让从轴跟随主轴）与 `MC_CamIn`
（按凸轮表让相位与位移同步）。包内已经有两层：

    g2_motion_combo_check.py   哪根轴能配哪个功能（PTO 与 IRT 不能同步）
    g2_motion_res_check.py     凸轮表够不够（8 表 / 361 关键点 / 65535 点）

改动前 `grep` 确认：`MC_GearIn`、`MC_CamIn`、`MC_GearOut`、`MC_CamOut`、
`RatioNumerator`、`ReferenceType`、`StartPosition`、`MasterStartDistance`、
`MasterOffset`、`SlaveOffset`、`SlavingScaling`、`InSync`、`EndOfProfile`、
`1037` 在包里**全部零命中**。也就是说：**「能配几根轴」有人管，
「这一条同步建不立得起来」没人管**。

本工具把官方两页里那些「填了不报错、但行为跟预期不一样」的判据变成可算的：

    轴类型矩阵    三行四列，只有两格是「-」（IRT 从轴配 PTO 主轴，反之亦然）
    从轴编号      GearIn 页明写「从轴编号必须大于主轴编号」
    参考类型      按主轴类型分档（IRT 0/1/2、编码器仅 1、PTO 仅 0）
    速度模式      主轴在速度模式下必须参考类型 1，否则报错 1037
    PTO 从轴      CamIn 有五个参数填了会被静默忽略（含 StartMode 默认 1）
    滞后值        参考类型 1 的非周期凸轮必须设，否则 EOP 误触发退出同步
    虚轴参考类型  设 1 等同设 0（两页挂的轴不一样，见 map）

不判什么
--------
不读工程文件、不连设备、不改工程、不生成轴组或凸轮表组态。轴类型组合归
`g2_motion_combo_check.py`、凸轮表数量归 `g2_motion_res_check.py`、
插补与点位归 `motion_check.py`、错误码表归 `motion_check.py`。本工具只判
「这一行同步参数自不自洽」。

四个子命令
----------
    python g2_sync_check.py map
    python g2_sync_check.py calc --start-pos 0 --end-pos 360
    python g2_sync_check.py calc --table-start 60 --follow 120 --mode 绝对
    python g2_sync_check.py demo > 同步表.csv
    python g2_sync_check.py check 同步表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 主轴类型, 从轴类型, 主轴号, 从轴号, 主轴模式, 参考类型,
    比例分子, 比例分母, 周期, 方向, 起始方式, 跟随距离, 主轴偏移,
    从轴偏移, 滞后值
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
# official：西门子 S7-200 SMART 下载中心，两页（均 2026-11-16 版）
#   《S7-200 SMART G2 齿轮-MC_GearIn》  materialaggregation_5644
#   《S7-200 SMART G2 凸轮-MC_CamIn》   materialaggregation_5645
CMD_GEAR = "MC_GearIn"
CMD_CAM = "MC_CamIn"
CMDS = (CMD_GEAR, CMD_CAM)
CMD_ZH = {CMD_GEAR: "齿轮", CMD_CAM: "凸轮"}

# 解除那一半的指令，不在本表里，但现场最容易填错
CMD_OUT = {
    "MCGEAROUT": "MC_GearOut",
    "MCCAMOUT": "MC_CamOut",
}

AX_IRT = "IRT"
AX_PTO = "PTO"
AX_VIRT = "虚拟"
AX_ENC = "编码器"
MASTER_TYPES = (AX_IRT, AX_PTO, AX_VIRT, AX_ENC)
SLAVE_TYPES = (AX_IRT, AX_PTO, AX_VIRT)

# 官方两页同一张表：行是从轴、列是主轴。✓ 受支持，- 不受支持。
SYNC_MATRIX = {
    (AX_IRT, AX_IRT): True,
    (AX_IRT, AX_PTO): False,
    (AX_IRT, AX_VIRT): True,
    (AX_IRT, AX_ENC): True,
    (AX_PTO, AX_IRT): False,
    (AX_PTO, AX_PTO): True,
    (AX_PTO, AX_VIRT): True,
    (AX_PTO, AX_ENC): True,
    (AX_VIRT, AX_IRT): True,
    (AX_VIRT, AX_PTO): True,
    (AX_VIRT, AX_VIRT): True,
    (AX_VIRT, AX_ENC): True,
}

# GearIn 页：「不同类型主轴支持的速度类型如下」——这张表按主轴类型。
REF_SUPPORT = {
    AX_IRT: (0, 1, 2),
    AX_VIRT: (0, 1, 2),
    AX_ENC: (1,),
    AX_PTO: (0,),
}
REF_ZH = {
    0: "指令速度（同一任务周期下的主轴设定速度）",
    1: "反馈速度（同一任务周期下获取的主轴反馈速度）",
    2: "指令速度（上个任务周期下的设定速度）",
}

# GearIn 页：「否则会报错 1037（指令不支持速度模式）」
ERR_SPEED_MODE = 1037

MODE_POS = "位置"
MODE_VEL = "速度"
MODES = (MODE_POS, MODE_VEL)

DIR_POS = "正"
DIR_NEG = "负"
DIR_ANY = "未指定"
DIRS = (DIR_POS, DIR_NEG, DIR_ANY)

START_ABS = "绝对"
START_REL = "相对"
START_MODES = (START_ABS, START_REL)

# CamIn 页脚注：PTO 从轴上「这四个参数的输入的值不会生效，使用默认参数。
# StartMode 的默认值为 1（相对运动模式），而其它参数的默认值为 0.0。」
PTO_IGNORED = ("起始方式", "跟随距离", "主轴偏移", "从轴偏移")
START_MODE_DEFAULT_PTO = START_REL

# CamIn 页：「PTO: EndOfProfile 相对于凸轮表终点最大提前 24 ms」
EOP_PTO_ADVANCE_MS = 24
# 「IRT: EndOfProfile 相对于凸轮表终点不会提前，滞后最大不超过 2 个 IRT 周期」
EOP_IRT_LAG_CYCLES = 2

CHECK_CODES = tuple(f"SG{i}" for i in range(8))
CODE_TITLE = {
    "SG0": "行认不出或填错（指令/轴类型/模式认不出，数字不对，参数填给了没有它的指令）",
    "SG1": "主轴与从轴的轴类型组合不受支持（IRT 与 PTO 之间不能同步）",
    "SG2": "齿轮同步的从轴编号不大于主轴编号",
    "SG3": "参考类型与主轴类型不匹配（编码器只认 1，PTO 只认 0）",
    "SG4": "主轴在速度模式下却没把参考类型设成 1，会报错 1037",
    "SG5": "从轴是 PTO，填了在这类轴上会被静默忽略的参数",
    "SG6": "参考类型 1 的非周期凸轮没设滞后值，EOP 会误触发退出同步",
    "SG7": "参考类型设成 1 但那个轴是虚轴，等于设成 0",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["SG5"] = "WARN"   # 填了不报错、被忽略，程序照跑
SEVERITY["SG6"] = "WARN"   # 不报错，但同步会莫名退出
SEVERITY["SG7"] = "WARN"   # 不报错，只是这一档等于没设

BOUNDARY = [
    "只判这一行同步参数自不自洽，不读工程、不连设备、不改轴组或凸轮表组态",
    "轴类型组合与五条「不支持」清单归 g2_motion_combo_check.py，"
    "本工具只用官方那张三行四列的表判「主轴×从轴」这一对",
    "凸轮表数量与关键点数归 g2_motion_res_check.py，本工具不看表里的点",
    "轴组插补（BufferMode 与 TransitionMode）归 g2_group_blend_check.py，"
    "圆弧几何归 g2_arc_geom_check.py",
    "错误码含义归 motion_check.py 的错误码表，本工具只引用 1037 这一条原文",
    "GearIn 与 CamIn 从哪个固件版本起有，官方这两页都没写，本包不判版本",
    "比例分子与分母谁除谁，官方只说「电子减速比分子与分母」，没给公式，"
    "本工具只判「填没填、是不是正数」，不算出从轴速度",
    "CamIn 那一页没写「从轴编号必须大于主轴编号」，本工具只对 GearIn 判这一条",
    "凸轮表内部两点之间怎么插补官方说得很清楚（直线插补），本工具不看凸轮表",
    "本工具不改工程、不生成组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "master": ("master", "主轴类型", "主轴种类", "主轴轴类型"),
    "slave": ("slave", "从轴类型", "从轴种类", "从轴轴类型"),
    "master_no": ("master_no", "主轴号", "主轴编号", "主编号", "主轴序号"),
    "slave_no": ("slave_no", "从轴号", "从轴编号", "从编号", "从轴序号"),
    "master_mode": ("master_mode", "主轴模式", "主轴控制模式", "模式"),
    "ref": ("ref", "参考类型", "参考", "referencetype", "参考位置类型"),
    "num": ("num", "比例分子", "分子", "rationumerator", "减速比分子"),
    "den": ("den", "比例分母", "分母", "ratiodenominator", "减速比分母"),
    "periodic": ("periodic", "周期", "是否周期", "周期执行"),
    "direction": ("direction", "方向", "方向指定"),
    "start_mode": ("start_mode", "起始方式", "起始位置方式", "startmode"),
    "follow": ("follow", "跟随距离", "跟踪距离", "masterstartdistance",
               "主轴跟踪距离"),
    "master_off": ("master_off", "主轴偏移", "主轴偏置", "masteroffset"),
    "slave_off": ("slave_off", "从轴偏移", "从轴偏置", "slaveoffset"),
    "lag": ("lag", "滞后值", "滞后", "滞后量"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "会", "√", "周期", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不会", "不", "没", "×", "-",
      "非周期", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "指令没填——这一列要么写 MC_GearIn，要么写 MC_CamIn"
    u = _up(s).replace("_", "").replace("-", "")
    if u in ("MCGEARIN", "齿轮", "齿轮同步", "GEARIN"):
        return CMD_GEAR, None
    if u in ("MCCAMIN", "凸轮", "凸轮同步", "CAMIN"):
        return CMD_CAM, None
    if u in CMD_OUT:
        return None, (f"「{s}」是解除同步的那一条（{CMD_OUT[u]}），不是建立同步的"
                      f"——本表只收 MC_GearIn 与 MC_CamIn。解除那一条管的是"
                      f"减速停止从轴，另一层的事")
    return None, (f"指令「{s}」认不出——只认 MC_GearIn（齿轮）与 "
                  f"MC_CamIn（凸轮）")


def _parse_axis(text: str | None, which: str) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, f"{which}类型没填"
    u = _up(s)
    table = {
        "IRT": AX_IRT, "IRT轴": AX_IRT, "PNIRT": AX_IRT, "PROFINETIRT": AX_IRT,
        "等时": AX_IRT, "等时同步": AX_IRT,
        "PTO": AX_PTO, "PTO轴": AX_PTO, "脉冲": AX_PTO, "脉冲轴": AX_PTO,
        "虚拟": AX_VIRT, "虚轴": AX_VIRT, "虚拟轴": AX_VIRT, "VIRTUAL": AX_VIRT,
        "编码器": AX_ENC, "编码器轴": AX_ENC, "ENCODER": AX_ENC,
    }
    v = table.get(u)
    if v is None:
        return None, (f"{which}类型「{s}」认不出——只认 IRT / PTO / 虚拟（虚轴）"
                      f" / 编码器")
    return v, None


def parse_master(text: str | None) -> tuple[str | None, str | None]:
    return _parse_axis(text, "主轴")


def parse_slave(text: str | None) -> tuple[str | None, str | None]:
    v, err = _parse_axis(text, "从轴")
    if err:
        return None, err
    if v == AX_ENC:
        return None, ("从轴填了「编码器」——官方那张表只有 IRT / PTO / 虚拟 三种"
                      "从轴，编码器只能当主轴")
    return v, None


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return MODE_POS, None
    u = _up(s)
    table = {
        "位置": MODE_POS, "位置控制": MODE_POS, "位置模式": MODE_POS,
        "POS": MODE_POS, "POSITION": MODE_POS,
        "速度": MODE_VEL, "速度控制": MODE_VEL, "速度模式": MODE_VEL,
        "VEL": MODE_VEL, "VELOCITY": MODE_VEL,
    }
    v = table.get(u)
    if v is None:
        return None, f"主轴模式「{s}」认不出——只认 位置 / 速度"
    return v, None


def parse_direction(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return DIR_ANY, None
    u = _up(s)
    table = {
        "正": DIR_POS, "正方向": DIR_POS, "正向": DIR_POS, "0": DIR_POS,
        "POS": DIR_POS, "POSITIVE": DIR_POS,
        "负": DIR_NEG, "负方向": DIR_NEG, "反向": DIR_NEG, "1": DIR_NEG,
        "NEG": DIR_NEG, "NEGATIVE": DIR_NEG,
        "未指定": DIR_ANY, "不限": DIR_ANY, "双向": DIR_ANY, "2": DIR_ANY,
        "ANY": DIR_ANY, "BOTH": DIR_ANY,
    }
    v = table.get(u)
    if v is None:
        return None, f"方向「{s}」认不出——只认 正 / 负 / 未指定"
    return v, None


def parse_start_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "绝对": START_ABS, "绝对位置": START_ABS, "0": START_ABS,
        "ABS": START_ABS, "ABSOLUTE": START_ABS,
        "相对": START_REL, "相对位置": START_REL, "1": START_REL,
        "REL": START_REL, "RELATIVE": START_REL,
    }
    v = table.get(u)
    if v is None:
        return None, f"起始方式「{s}」认不出——只认 绝对 / 相对"
    return v, None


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


def parse_ref(text: str | None) -> tuple[int | None, str | None]:
    v, err = parse_int(text)
    if err:
        return None, err
    if v is None:
        return None, None
    if v not in (0, 1, 2):
        return None, (f"参考类型填了 {v}——官方只有 0 / 1 / 2 三档"
                      f"（指令速度 / 反馈速度 / 上个周期的指令速度）")
    return v, None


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
    for n in ("cmd", "master", "slave"):
        if n not in mapping.values():
            return [], ("表头里至少要有「指令」「主轴类型」「从轴类型」三列"
                        f"（别名见文件头注释）。认出来的列："
                        f"{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}

        cmd, cmd_err = parse_cmd(g.get("cmd"))
        master, master_err = parse_master(g.get("master"))
        slave, slave_err = parse_slave(g.get("slave"))
        m_no, m_no_err = parse_int(g.get("master_no"))
        s_no, s_no_err = parse_int(g.get("slave_no"))
        mode, mode_err = parse_mode(g.get("master_mode"))
        ref, ref_err = parse_ref(g.get("ref"))
        num, num_err = parse_num(g.get("num"))
        den, den_err = parse_num(g.get("den"))
        periodic = parse_bool(g.get("periodic"))
        direction, dir_err = parse_direction(g.get("direction"))
        start_mode, sm_err = parse_start_mode(g.get("start_mode"))
        follow, follow_err = parse_num(g.get("follow"))
        m_off, m_off_err = parse_num(g.get("master_off"))
        s_off, s_off_err = parse_num(g.get("slave_off"))
        lag, lag_err = parse_num(g.get("lag"))

        errs = [e for e in (cmd_err, master_err, slave_err, m_no_err, s_no_err,
                            mode_err, ref_err, num_err, den_err, dir_err, sm_err,
                            follow_err, m_off_err, s_off_err, lag_err) if e]

        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": cmd,
            "master_raw": _s(g.get("master")),
            "master": master,
            "slave_raw": _s(g.get("slave")),
            "slave": slave,
            "master_no": m_no, "master_no_raw": _s(g.get("master_no")),
            "slave_no": s_no, "slave_no_raw": _s(g.get("slave_no")),
            "mode": mode, "mode_raw": _s(g.get("master_mode")),
            "ref": ref, "ref_raw": _s(g.get("ref")),
            "num": num, "num_raw": _s(g.get("num")),
            "den": den, "den_raw": _s(g.get("den")),
            "periodic": periodic, "periodic_raw": _s(g.get("periodic")),
            "direction": direction, "dir_raw": _s(g.get("direction")),
            "start_mode": start_mode, "start_mode_raw": _s(g.get("start_mode")),
            "follow": follow, "follow_raw": _s(g.get("follow")),
            "m_off": m_off, "m_off_raw": _s(g.get("master_off")),
            "s_off": s_off, "s_off_raw": _s(g.get("slave_off")),
            "lag": lag, "lag_raw": _s(g.get("lag")),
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


def _is_pto_slave(r: dict) -> bool:
    return r["slave"] == AX_PTO


def _wrong_params(r: dict) -> list[str]:
    """这一条指令没有、但这一行填了的参数。"""
    bad = []
    if r["cmd"] == CMD_GEAR:
        # GearIn 的引脚只有 Axis / Execute / RatioNumerator / RatioDenominator
        # / ReferenceType / BufferMode，没有凸轮那一套
        if r["periodic_raw"]:
            bad.append("周期（Periodic 是凸轮的参数，齿轮没有）")
        if r["dir_raw"]:
            bad.append("方向（Direction 是凸轮的参数，齿轮没有）")
        if r["start_mode_raw"]:
            bad.append("起始方式（StartMode 是凸轮的参数，齿轮没有）")
        if r["follow_raw"]:
            bad.append("跟随距离（MasterStartDistance 是凸轮的参数，齿轮没有）")
        if r["m_off_raw"] or r["s_off_raw"]:
            bad.append("偏移（MasterOffset / SlaveOffset 是凸轮的参数，齿轮没有）")
        if r["lag_raw"]:
            bad.append("滞后值（这是凸轮配合参考类型 1 用的，齿轮没有）")
    else:
        # CamIn 没有电子减速比，它靠凸轮表加缩放
        if r["num_raw"] or r["den_raw"]:
            bad.append("比例分子 / 比例分母（CamIn 没有减速比，它靠凸轮表"
                       "加 MasterScaling / SlavingScaling）")
    return bad


def verdict(r: dict) -> str:
    """一句话结论，给一览用。"""
    if r["err"]:
        return "认不出"
    what = CMD_ZH[r["cmd"]]
    ratio = ""
    if r["cmd"] == CMD_GEAR and r["num"] is not None and r["den"] is not None:
        ratio = f" {_fmt(r['num'])}:{_fmt(r['den'])}"
    ref = f" 参考{r['ref']}" if r["ref"] is not None else ""
    return (f"{r['master_raw']}→{r['slave_raw']} {what}{ratio}{ref}")


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_ref = 0
    no_num = 0
    gear_slave_pto_ref = 0
    no_follow = 0

    for r in rows:
        if r["err"]:
            _add(findings, "SG0", _label(r), r["err"])
            continue

        wrong = _wrong_params(r)
        if wrong:
            _add(findings, "SG0", _label(r),
                 "；".join(wrong) + "——填给一条没有这个参数的指令，"
                 "系统不会读它，但人会以为它生效了")
            continue

        # 比例这一列只对齿轮有意义；填了就得是正数
        if r["cmd"] == CMD_GEAR:
            if r["den"] is None or r["num"] is None:
                no_num += 1
            elif r["den"] <= 0:
                _add(findings, "SG0", _label(r),
                     f"比例分母填的是 {_fmt(r['den'])}——分母得是正数，"
                     f"0 除不了，负数官方两页都没给解释。本包按填错处理")
                continue
            elif r["num"] <= 0:
                _add(findings, "SG0", _label(r),
                     f"比例分子填的是 {_fmt(r['num'])}——分子得是正数，"
                     f"填 0 从轴不会动，填负数官方两页都没给解释。"
                     f"本包按填错处理")
                continue

        if r["ref"] is None:
            no_ref += 1
        if (r["cmd"] == CMD_GEAR and _is_pto_slave(r) and r["ref"] not in (None, 0)):
            gear_slave_pto_ref += 1

        # SG1 轴类型矩阵：只有 IRT↔PTO 两格是「-」
        ok = SYNC_MATRIX.get((r["slave"], r["master"]))
        if ok is False:
            _add(findings, "SG1", _label(r),
                 f"从轴 {r['slave_raw']} 配主轴 {r['master_raw']} 这一格在官方表里"
                 f"是「-」。原话「由于 PTO 控制的轴与通过 IRT 通信的轴无法实现"
                 f"严格同步，即使通过虚拟轴进行齿轮级联（例如 IRT 轴 → Virtual "
                 f"→ PTO 轴），也无法确保 IRT 和 PTO 之间的精确同步」——"
                 f"中间串一级虚拟轴也绕不过去")
            continue

        # SG2 从轴编号必须大于主轴编号（只对 GearIn 判，见 BOUNDARY）
        if (r["cmd"] == CMD_GEAR and r["master_no"] is not None
                and r["slave_no"] is not None
                and r["slave_no"] <= r["master_no"]):
            _add(findings, "SG2", _label(r),
                 f"主轴号 {r['master_no']}、从轴号 {r['slave_no']}——GearIn 页在"
                 f" Axis 参数下写的是「引导轴与跟随轴，且从轴编号必须大于主轴"
                 f"编号」。编号反了不是「同步方向反了」，是这一条根本建不起来")
            continue

        # SG3 参考类型与主轴类型不匹配（只对 GearIn 判，那张表按主轴分档）
        if r["cmd"] == CMD_GEAR and r["ref"] is not None and r["master"] is not None:
            allowed = REF_SUPPORT[r["master"]]
            if r["ref"] not in allowed:
                _add(findings, "SG3", _label(r),
                     f"参考类型填了 {r['ref']}，而主轴是 {r['master_raw']}——"
                     f"GearIn 页那张表里 {r['master_raw']} 主轴只支持 "
                     f"{'、'.join(str(x) for x in allowed)}。"
                     f"原话「不同类型主轴支持的速度类型如下：IRT 轴 支持 0，1，2；"
                     f"虚拟轴 支持 0，1，2；编码器轴 1；PTO 轴 0」")
                continue

        # SG4 速度模式下必须参考类型 1
        if (r["cmd"] == CMD_GEAR and r["mode"] == MODE_VEL
                and r["ref"] is not None and r["ref"] != 1):
            _add(findings, "SG4", _label(r),
                 f"主轴在速度模式下，参考类型却填了 {r['ref']}——官方原话"
                 f"「主轴在速度控制模式下，仅当从轴的同步参考位置被配置为主轴的"
                 f"实际位置时即 ReferenceType 设置为 1 时，从轴才能在速度模式下"
                 f"执行凸轮同步或齿轮同步运动，否则会报错 {ERR_SPEED_MODE}"
                 f"（指令不支持速度模式）」")
            continue

        # SG5 PTO 从轴：五个参数填了会被静默忽略
        # 只报「填的值跟 PTO 上的默认值不一样」的那些——填成默认值等于没填
        if r["cmd"] == CMD_CAM and _is_pto_slave(r):
            ignored = []
            if r["start_mode"] is not None and r["start_mode"] != START_MODE_DEFAULT_PTO:
                ignored.append(f"起始方式（填了 {r['start_mode_raw']}，"
                               f"PTO 上固定按默认的相对模式走）")
            if r["follow"] is not None and r["follow"] != 0:
                ignored.append(f"跟随距离（填了 {_fmt(r['follow'])}）")
            if r["m_off"] is not None and r["m_off"] != 0:
                ignored.append(f"主轴偏移（填了 {_fmt(r['m_off'])}）")
            if r["s_off"] is not None and r["s_off"] != 0:
                ignored.append(f"从轴偏移（填了 {_fmt(r['s_off'])}）")
            if r["ref"] is not None and r["ref"] != 0:
                ignored.append(f"参考类型（填了 {r['ref']}，PTO 从轴固定按 0 走）")
            if ignored:
                _add(findings, "SG5", _label(r),
                     "从轴是 PTO，这几项填了不生效：" + "；".join(ignored)
                     + "。官方脚注原话「PTO: 这四个参数的输入的值不会生效，"
                       "使用默认参数。StartMode 的默认值为 1（相对运动模式），"
                       "而其它参数的默认值为 0.0」，另有「当从轴为 PTO 时，"
                       "不支持设置此参数，默认为 0」。不报错，只是被丢掉")
                continue

        # SG6 参考类型 1 的非周期凸轮必须设滞后值
        periodic = r["periodic"] if r["periodic"] is not None else False
        if (r["cmd"] == CMD_CAM and r["ref"] == 1 and not periodic
                and (r["lag"] is None or r["lag"] == 0)):
            _add(findings, "SG6", _label(r),
                 "参考类型是 1（反馈位置）又是非周期凸轮，却没设滞后值——"
                 "官方原话「当使用 Reference Type = 1 的非周期凸轮时，必须设置"
                 "滞后值。这是为了防止由于 actual position 的波动，导致 CamIn "
                 "触发 EOP，引起凸轮同步退出」。现象是同步跑着跑着自己退了")
            continue

        # SG7 参考类型 1 但那个轴是虚轴，等于设成 0
        virt_axis = None
        if r["cmd"] == CMD_GEAR:
            virt_axis = "主轴" if r["master"] == AX_VIRT else None
        elif r["cmd"] == CMD_CAM:
            virt_axis = "从轴" if r["slave"] == AX_VIRT else None
        if virt_axis and r["ref"] == 1:
            page = "GearIn" if r["cmd"] == CMD_GEAR else "CamIn"
            _add(findings, "SG7", _label(r),
                 f"参考类型填了 1，但{virt_axis}是虚轴——{page} 页写的是"
                 f"「当{virt_axis}为虚轴时，设置为 1 等同于设置为 0」。"
                 f"不报错，只是这一档等于没设，实际按指令速度走")
            continue

        if r["follow"] is None and r["cmd"] == CMD_CAM:
            no_follow += 1

    if no_ref:
        blind.append(f"有 {no_ref} 行没给参考类型——参考类型与轴类型的搭配、"
                     f"速度模式那条 1037、滞后值那条，都判不了")
    if no_num:
        blind.append(f"有 {no_num} 行是齿轮同步但没给完整比例——比例判不了")
    if gear_slave_pto_ref:
        blind.append(f"有 {gear_slave_pto_ref} 行是齿轮且从轴为 PTO、参考类型又"
                     f"不是 0——GearIn 那一页的参考类型表是按主轴分档的，"
                     f"从轴那一侧受不受 CamIn 那条脚注限制，官方没写，本包不外推")
    if no_follow:
        blind.append(f"有 {no_follow} 行没给跟随距离——主轴从哪儿开始让从轴"
                     f"追赶，这一条判不了（不给就是默认 0.0）")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"齿轮与凸轮同步核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一条同步是怎么配的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 14)}"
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
    L.append("齿轮与凸轮同步总账")
    L.append("=" * 56)
    L.append("")
    L.append("两条指令（official）：")
    L.append("  MC_GearIn  激活相对齿轮同步——按减速比让从轴跟随主轴")
    L.append("  MC_CamIn   按凸轮表让相位（主轴）与位移（从轴）同步")
    L.append("  两条各配一条解除指令：MC_GearOut / MC_CamOut，都是减速停止从轴")
    L.append("")
    L.append("轴类型矩阵（official 两页同一张表，行是从轴、列是主轴）：")
    L.append("  从轴\\主轴    IRT    PTO    虚拟   编码器")
    L.append("  IRT           ✓      -      ✓      ✓")
    L.append("  PTO           -      ✓      ✓      ✓")
    L.append("  虚拟          ✓      ✓      ✓      ✓")
    L.append("  只有两格是「-」：IRT 从轴配 PTO 主轴、PTO 从轴配 IRT 主轴。")
    L.append("  编码器只能当主轴，官方那张表里没有「编码器从轴」这一行。")
    L.append("")
    L.append("为什么那两格不行（official 原话）：")
    L.append("  「由于 PTO 控制的轴与通过 IRT 通信的轴无法实现严格同步，")
    L.append("   即使通过虚拟轴进行齿轮级联（例如 IRT 轴 → Virtual → PTO 轴），")
    L.append("   也无法确保 IRT 和 PTO 之间的精确同步。」")
    L.append("  中间串一级虚拟轴也绕不过去——这句话把「用虚拟轴当中转」这条路")
    L.append("  明确堵上了。")
    L.append("")
    L.append("参考类型三档（official 原文）：")
    L.append("  0  指令速度（同一任务周期下的主轴设定速度）")
    L.append("  1  反馈速度（同一任务周期下获取的主轴反馈速度）")
    L.append("  2  指令速度（上个任务周期下的设定速度）")
    L.append("")
    L.append("按轴类型的支持情况——两页挂的轴不一样：")
    L.append("  GearIn 页给的是表，按主轴分档：")
    L.append("    IRT 轴 0/1/2 ；虚拟轴 0/1/2（设置为 1 等同于设置为 0）；")
    L.append("    编码器轴 仅 1 ；PTO 轴 仅 0")
    L.append("  CamIn 页不给表，只给两条脚注，按从轴说：")
    L.append("    从轴为 PTO 时不支持设置此参数，默认为 0")
    L.append("    从轴为虚轴时设置为 1 等同于设置为 0")
    L.append("  同一个「虚轴设 1 等同 0」，GearIn 页挂在主轴、CamIn 页挂在从轴。")
    L.append("  本包不裁决哪一页对，只按各自那一页判——所以 CamIn 的参考类型")
    L.append("  不套 GearIn 那张按主轴的档位表。")
    L.append("")
    L.append("速度模式下的一条硬约束（GearIn 页 official 原话）：")
    L.append("  「主轴在速度控制模式下，仅当从轴的同步参考位置被配置为主轴的")
    L.append("   实际位置时即 ReferenceType 设置为 1 时，从轴才能在速度模式下")
    L.append(f"   执行凸轮同步或齿轮同步运动，否则会报错 {ERR_SPEED_MODE}")
    L.append("   （指令不支持速度模式）。」")
    L.append("")
    L.append("从轴编号（GearIn 页 official 原话）：")
    L.append("  「Axis: 轴名称（引导轴与跟随轴，且从轴编号必须大于主轴编号）」")
    L.append("  CamIn 那一页没有这一条，所以本包只对 GearIn 判。")
    L.append("")
    L.append("PTO 从轴上不生效的参数（CamIn 页 official 脚注）：")
    L.append("  「PTO: 这四个参数的输入的值不会生效，使用默认参数。")
    L.append("    StartMode 的默认值为 1（相对运动模式），而其它参数的默认值")
    L.append("    为 0.0。」")
    L.append("  四个是 StartMode / MasterStartDistance / MasterOffset /")
    L.append("  SlaveOffset；另有「当从轴为 PTO 时，不支持设置此参数")
    L.append("  （ReferenceType），默认为 0」。")
    L.append("  填了不报错、被静默丢掉——这是本工具最想拦的一类。")
    L.append("")
    L.append("凸轮跑起来的过程（official）：")
    L.append("  主轴到达 StartPosition（凸轮表的 0 相位），穿越或正好落在都算，")
    L.append("  这时凸轮表起点执行，InCam 置 1")
    L.append("  主轴过 MasterStartDistance 时从轴开始追赶，StartSync 置 1")
    L.append("  追上之后 InSync 置 1")
    L.append("  相位与位移都是相对量：主轴绝对位置 = 凸轮表相位 + StartPosition，")
    L.append("  从轴绝对位置 = 凸轮表位移 + 起点处从轴的绝对位置")
    L.append("")
    L.append("EndOfProfile 的时序（official，两种轴不一样）：")
    L.append("  非周期凸轮：周期结束时置 TRUE 并保持")
    L.append("  周期凸轮：每个周期结束时置 1 个扫描周期")
    L.append(f"  PTO 轴：相对凸轮表终点最大提前 {EOP_PTO_ADVANCE_MS} ms")
    L.append(f"  IRT 轴：不会提前，滞后最大不超过 {EOP_IRT_LAG_CYCLES} 个 IRT 周期")
    L.append("")
    L.append("Periodic 与起终点行程（official）：")
    L.append("  起终点行程相同 → 往复凸轮")
    L.append("  起终点行程不同 → 传送凸轮")
    L.append("")
    L.append("Direction（official）：")
    L.append("  「Direction 在 InSync 为 1 时才有效。」")
    L.append("  0 正方向 / 1 负方向 / 2 未指定")
    L.append("")
    L.append("从轴超速，两种结局（official）：")
    L.append("  IRT 轴、虚轴  立即进入追赶状态，从轴以轴配置的最大速度持续运行；")
    L.append("                StartSync=1、InSync=0、EOP=0，轴对象里 VelLimit=1；")
    L.append("                重新同步后 StartSync=0、InSync=1、VelLimit=0；")
    L.append("                若超速期间主轴到了 EOP，从轴继续追到该 EOP 点再退出")
    L.append("  PTO 轴        立即报错并退出当前操作")
    L.append("  同一个「从轴被甩下」，IRT 是追回来，PTO 是直接停。")
    L.append("")
    L.append("危险动作（official 原话）：")
    L.append("  「使用 MC_GearIn 时，尽量不要在主轴上执行 MC_Home 或")
    L.append("   MC_ImmediateStop 指令，执行指令可能导致从轴快速运行（或轴报错），")
    L.append("   这种情况十分危险。」")
    L.append("  CamIn 页同一句，措辞是「可能导致从轴快速跟踪」。")
    L.append("  真要在主轴上回零或急停，先解除主轴与从轴的关系。")
    L.append("")
    L.append("解除同步（official）：")
    L.append("  MC_GearOut / MC_CamOut 都是减速停止从轴")
    L.append("  从 V3.2 起 Jerk 参数生效，适用于所有轴类型")
    L.append("  Done 位：IRT 轴看「轴处于 standstill」，PTO 轴与虚轴看「速度为 0」")
    L.append("")
    L.append("本包不判：")
    L.append("  · GearIn / CamIn 从哪个固件起有——官方这两页都没写版本门槛")
    L.append("  · 比例分子分母谁除谁——官方只说「电子减速比分子与分母」，没给公式")
    L.append("  · 轴类型组合的全量清单 → g2_motion_combo_check.py")
    L.append("  · 凸轮表数量与关键点数 → g2_motion_res_check.py")
    L.append("  · 错误码表 → motion_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


DEMO_COLS = ["段号", "指令", "主轴类型", "从轴类型", "主轴号", "从轴号",
             "主轴模式", "参考类型", "比例分子", "比例分母", "周期", "方向",
             "起始方式", "跟随距离", "主轴偏移", "从轴偏移", "滞后值"]
DEMO_KEYS = ["seg", "cmd", "master", "slave", "master_no", "slave_no",
             "master_mode", "ref", "num", "den", "periodic", "direction",
             "start_mode", "follow", "master_off", "slave_off", "lag"]


def _demo_rows() -> list[dict]:
    base = {"seg": "", "cmd": CMD_CAM, "master": AX_IRT, "slave": AX_IRT,
            "master_no": "1", "slave_no": "2", "master_mode": MODE_POS,
            "ref": "0", "num": "", "den": "", "periodic": "否",
            "direction": "未指定", "start_mode": "", "follow": "",
            "master_off": "", "slave_off": "", "lag": ""}

    def row(**kw) -> dict:
        m = dict(base)
        m.update(kw)
        return m

    return [
        # 干净四行：凸轮 IRT→IRT、齿轮 IRT→IRT、凸轮 虚拟→PTO、齿轮 编码器→虚拟
        row(seg="1", follow="0"),
        row(seg="2", cmd=CMD_GEAR, num="2", den="1", periodic="",
            direction=""),
        row(seg="3", master=AX_VIRT, slave=AX_PTO, follow="0"),
        row(seg="4", cmd=CMD_GEAR, master=AX_ENC, slave=AX_VIRT, ref="1",
            num="1", den="1", periodic="", direction=""),
        # SG0 填了「解除」那一条
        row(seg="5", cmd="MC_CamOut"),
        # SG0 凸轮填了比例
        row(seg="6", num="2", den="1"),
        # SG0 比例分母是 0
        row(seg="7", cmd=CMD_GEAR, num="1", den="0", periodic="",
            direction=""),
        # SG1 IRT 从轴配 PTO 主轴
        row(seg="8", master=AX_PTO, slave=AX_IRT),
        # SG2 从轴编号不大于主轴编号
        row(seg="9", cmd=CMD_GEAR, master_no="3", slave_no="2", num="1",
            den="1", periodic="", direction=""),
        # SG3 主轴 PTO 却填了参考类型 1
        row(seg="10", cmd=CMD_GEAR, master=AX_PTO, slave=AX_VIRT, ref="1",
            num="1", den="1", periodic="", direction=""),
        # SG4 速度模式下参考类型不是 1
        row(seg="11", cmd=CMD_GEAR, master_mode=MODE_VEL, ref="0", num="1",
            den="1", periodic="", direction=""),
        # SG5 PTO 从轴填了跟随距离
        row(seg="12", master=AX_VIRT, slave=AX_PTO, follow="50"),
        # SG6 参考类型 1 的非周期凸轮没设滞后值
        row(seg="13", ref="1", follow="0"),
        # SG7 从轴是虚轴却把参考类型设成 1（滞后值给了，免得先被 SG6 拦下）
        row(seg="14", slave=AX_VIRT, ref="1", follow="0", lag="5"),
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
        description="齿轮与凸轮同步的建立条件核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="算凸轮类型与追赶距离")
    p_calc.add_argument("--start-pos", help="凸轮表起点处的从轴行程")
    p_calc.add_argument("--end-pos", help="凸轮表终点处的从轴行程")
    p_calc.add_argument("--table-start", help="凸轮表起点（0 相位）对应的主轴位置")
    p_calc.add_argument("--follow", help="MasterStartDistance，从轴开始追赶时的主轴位置")
    p_calc.add_argument("--mode", default="绝对", help="起始方式：绝对 / 相对")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="同步组态表 CSV（齿轮/凸轮、主轴从轴、比例）")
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
    did = False
    rc = 0

    if a.start_pos is not None or a.end_pos is not None:
        s0, e0 = parse_num(a.start_pos), parse_num(a.end_pos)
        if s0[1] or e0[1]:
            print(s0[1] or e0[1], file=sys.stderr)
            return 3
        if s0[0] is None or e0[0] is None:
            print("--start-pos 与 --end-pos 要一起给", file=sys.stderr)
            return 3
        did = True
        print("凸轮类型（官方：起终点行程相同是往复凸轮，不同是传送凸轮）：")
        print(f"  起点处从轴行程   {_fmt(s0[0])}")
        print(f"  终点处从轴行程   {_fmt(e0[0])}")
        print("")
        if s0[0] == e0[0]:
            print("  结论             往复凸轮——从轴走一个来回又回到起点")
        else:
            print(f"  结论             传送凸轮——每周期从轴净走 "
                  f"{_fmt(e0[0] - s0[0])}")
        print("")

    if a.table_start is not None or a.follow is not None:
        ts, fw = parse_num(a.table_start), parse_num(a.follow)
        if ts[1] or fw[1]:
            print(ts[1] or fw[1], file=sys.stderr)
            return 3
        if ts[0] is None or fw[0] is None:
            print("--table-start 与 --follow 要一起给", file=sys.stderr)
            return 3
        mode, err = parse_start_mode(a.mode)
        if err:
            print(err, file=sys.stderr)
            return 3
        did = True
        # 官方：「MasterStartDistance 以绝对位置或 StartPosition（凸轮表起始
        # 位置）起的相对距离来指定。绝对位置或相对位置通过 StartMode 设定。」
        # 所以相对模式下它本身就是「从凸轮表起点再走多少」，不能再减一次。
        gap = fw[0] - ts[0] if mode == START_ABS else fw[0]
        print("追赶距离（官方：主轴过 MasterStartDistance 时从轴开始追赶）：")
        print(f"  凸轮表起点       {_fmt(ts[0])}（凸轮表的 0 相位）")
        print(f"  跟随距离         {_fmt(fw[0])}（起始方式 {mode}）")
        if mode == START_ABS:
            print(f"  折算追赶距离     主轴从 0 相位再走 {_fmt(gap)}")
        else:
            print(f"  折算追赶距离     跟随距离本身就是相对 0 相位的距离，"
                  f"即再走 {_fmt(gap)}")
        print("")
        if gap == 0:
            print("  结论             两点重合，主轴到凸轮表起点时从轴立刻跟上，"
                  "不用追赶")
        elif gap > 0:
            print(f"  结论             主轴还要再走 {_fmt(gap)} 才开始让从轴追赶")
            print("                   这段时间里从轴停在原处，"
                  "InCam 已经置 1 但 InSync 还是 0")
        else:
            print(f"  结论             跟随距离落在凸轮表起点之前（差 {_fmt(-gap)}）"
                  f"——主轴还没到 0 相位就已经让从轴追了")
        print("")

    if not did:
        print("要么给 --start-pos 与 --end-pos 判凸轮类型，"
              "要么给 --table-start 与 --follow 算追赶距离", file=sys.stderr)
        return 3
    return rc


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
