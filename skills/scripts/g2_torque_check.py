#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扭矩三条指令的分工与参数核对（S7-200 SMART G2，离线只读）

判什么
------
G2 有**三条**跟扭矩有关的指令，它们干的是三件不同的事：

    MC_TorqueControl    切进扭矩控制模式，或者在原有模式下叠加一个附加扭矩
    MC_TorqueLimiting   限住扭矩/力矩的上限，外加固定挡块检测
    MC_TorqueRange      实时设定扭矩的上下限（带方向的限幅）

包内 `g2_motion_combo_check.py` 只在一句「控制模式含位置/速度/扭矩，新增
MC_TorqueControl 等三条」里提到它们，`official-techniques.md` 也是同一句。
改动前 `grep` 确认：`扭矩控制`、`扭矩限幅`、`MC_TouchProbe`、`MC_TorqueRange`
的参数名全都没有落点——**「有这三条指令」有人管，「三条各干什么、哪条配哪个
报文、能不能同时跑」没人管**。

最容易混的四件事，本工具各有一条码：

    报文        Control 与 Range 走 750，Limiting 走 105
    互斥        Limiting 在跑的时候不允许 Control 或 Range 也在跑
    位置环      Limiting 的固定停止检测要位置环生效，扭矩模式把它关掉了
    单位        Control 用 Nm，另两条用百分比

不判什么
--------
不读工程文件、不连设备、不改工程、不生成轴组或报文组态。轴类型组合归
`g2_motion_combo_check.py`、轴组插补归 `g2_group_blend_check.py`、
齿轮与凸轮归 `g2_sync_check.py`、错误码含义归 `motion_check.py`。
本工具只判「这一行扭矩参数自不自洽」。

四个子命令
----------
    python g2_torque_check.py map
    python g2_torque_check.py calc --ref 0.5625 --torque 0.13
    python g2_torque_check.py calc --ref 0.5625 --raw 0x0ECA
    python g2_torque_check.py demo > 扭矩表.csv
    python g2_torque_check.py check 扭矩表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 轴类型, 报文, Mode, 单位, 设定值, 下限值, 斜坡,
    驱动器就绪, 位置环生效, 同时执行的扭矩指令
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
# official：西门子 S7-200 SMART 下载中心，三页
#   《S7-200 SMART G2 基本指令-MC_TorqueControl》       materialaggregation_5649
#   《S7-200 SMART G2 基本指令-MC_TorqueLimiting》      materialaggregation_5648
#   《S7-200 SMART G2 V3.2 基本指令-MC_TorqueRange》    materialaggregation_5647
CMD_CTRL = "MC_TorqueControl"
CMD_LIM = "MC_TorqueLimiting"
CMD_RANGE = "MC_TorqueRange"
CMDS = (CMD_CTRL, CMD_LIM, CMD_RANGE)
CMD_ZH = {
    CMD_CTRL: "扭矩控制",
    CMD_LIM: "扭矩限幅",
    CMD_RANGE: "扭矩上下限",
}

# 原话：Control「扭矩数据通过 750 报文传输」；Range「通过 SIEMENS 附加报文
# 750」；Limiting「该指令要求驱动器全面支持西门子 105 报文」
MSG_750 = "750"
MSG_105 = "105"
MSGS = (MSG_750, MSG_105)
MSG_FOR = {
    CMD_CTRL: MSG_750,
    CMD_RANGE: MSG_750,
    CMD_LIM: MSG_105,
}

# 原话：Control「单位：Nm」；Limiting「以百分比形式（%）」；
# Range「表示基准扭矩的百分比」
UNIT_NM = "Nm"
UNIT_PCT = "%"
UNITS = (UNIT_NM, UNIT_PCT)
UNIT_FOR = {
    CMD_CTRL: UNIT_NM,
    CMD_LIM: UNIT_PCT,
    CMD_RANGE: UNIT_PCT,
}

# 三条都要求 IRT 轴：Control「对 IRT 轴对应的驱动器进行扭矩控制」、
# Range 前置条件「IRT 已轴正确配置」、Limiting 要求驱动器支持 105 报文
AXIS_IRT = "IRT"
AXIS_PTO = "PTO"
AXIS_VIRT = "虚拟"
AXIS_ENC = "编码器"
AXES = (AXIS_IRT, AXIS_PTO, AXIS_VIRT, AXIS_ENC)
AXIS_OK = AXIS_IRT

# 原话：Control 的 Torque「有效范围：驱动器参考扭矩的正负200%」
TORQUE_MAX_PCT = 200

# 原话：Limiting 的 Limit「有效范围 [0, 100]」「若提供的参数值超出有效范围
# [0, 100]，系统将报告"参数非法"错误」
LIMIT_MIN, LIMIT_MAX = 0, 100

# 原话：Range 的 UpperLimit「有效值范围为[0, 200]」「超范围时，实际生效值为
# 2 × 扭矩基准值」；LowerLimit「有效值范围为[-200, 0]」「实际生效值为
# -2 × 扭矩基准值」
RANGE_UPPER_MIN, RANGE_UPPER_MAX = 0, 200
RANGE_LOWER_MIN, RANGE_LOWER_MAX = -200, 0
RANGE_OVER_FACTOR = 2

# 原话：「实际附加转矩 = 附加扭矩设定值 ÷ (16#4000) × P2003」
RAW_FULL = 0x4000

# Mode 的两套含义：Control 是「附加扭矩 / 扭矩控制模式」，
# Limiting 是「扭矩限值 / 固定停止检测」
MODE_CTRL_ADD = 0
MODE_CTRL_TORQUE = 1
MODE_LIM_LIMIT = 0
MODE_LIM_CLAMP = 1

# 原话：Control 的 Mode=1「会启用驱动器的扭矩控制模式（STW1.14=1）」，
# Mode=0「不会启用（STW1.14=0）」
STW1_14 = {MODE_CTRL_ADD: 0, MODE_CTRL_TORQUE: 1}

CHECK_CODES = tuple(f"TQ{i}" for i in range(8))
CODE_TITLE = {
    "TQ0": "行认不出或填错（指令/轴类型/报文/单位认不出，Mode 越界，参数填给没有它的指令）",
    "TQ1": "轴类型不是 IRT，扭矩三条都要 IRT 轴对应的驱动器",
    "TQ2": "报文与指令不匹配（Control 与 Range 要 750，Limiting 要 105）",
    "TQ3": "Limiting 在跑的时候不允许 Control 或 Range 也在跑",
    "TQ4": "固定停止检测要求位置环生效，而这一行把轴放在扭矩模式",
    "TQ5": "TorqueRange 的上下限符号反了（上限不能为负、下限不能为正）",
    "TQ6": "TorqueLimiting 的 Limit 超出 [0, 100]，官方会报「参数非法」",
    "TQ7": "TorqueRange 的上下限超出范围，超出的那一侧静默按 2 倍基准生效",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["TQ7"] = "WARN"   # 不报错，被静默改成 2 倍基准

BOUNDARY = [
    "只判这一行扭矩参数自不自洽，不读工程、不连设备、不改轴组或报文组态",
    "轴类型组合的全量清单归 g2_motion_combo_check.py，本工具只判"
    "「扭矩这三条要不要求 IRT 轴」这一条",
    "齿轮与凸轮同步归 g2_sync_check.py，轴组插补归 g2_group_blend_check.py",
    "错误码含义归 motion_check.py 的错误码表，本工具只引用「参数非法」这一句",
    "MC_TorqueControl 的 Torque 填的是 Nm，是否超出参考扭矩的正负 200% "
    "要拿驱动器参考扭矩去比，本工具不判",
    "三条指令的报文到底怎么组态（750 与 105 各自的 PZD 长度）不在本工具里",
    "固定停止检测的跟随误差阈值在「扭矩限值及固定停止检测」窗口里配，"
    "本工具只看位置环生不生效",
    "本工具不改工程、不生成组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "axis": ("axis", "轴类型", "轴种类", "轴型"),
    "msg": ("msg", "报文", "报文号", "telegram", "报文类型"),
    "mode": ("mode", "模式", "指令模式", "mode值"),
    "unit": ("unit", "单位", "量纲"),
    "value": ("value", "设定值", "扭矩值", "上限值", "限值", "limit",
              "upperlimit", "torque"),
    "lower": ("lower", "下限值", "下限", "lowerlimit"),
    "ramp": ("ramp", "斜坡", "扭矩斜坡", "torqueramp", "每秒扭矩变化"),
    "drive": ("drive", "驱动器就绪", "就绪", "driveready", "drive ready"),
    "pos_loop": ("pos_loop", "位置环生效", "位置环", "位置闭环"),
    "others": ("others", "同时执行的扭矩指令", "同时执行", "其他扭矩指令",
               "并存指令"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "生效", "已就绪", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "不生效", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "指令没填——这一列要么写 MC_TorqueControl，要么写 MC_TorqueLimiting，要么写 MC_TorqueRange"
    u = _up(s).replace("_", "").replace("-", "")
    if u in ("MCTORQUECONTROL", "扭矩控制", "扭矩模式"):
        return CMD_CTRL, None
    if u in ("MCTORQUELIMITING", "MCTORQUELIMIT", "扭矩限幅", "限幅", "固定停止",
             "固定挡块"):
        return CMD_LIM, None
    if u in ("MCTORQUERANGE", "扭矩上下限", "上下限", "扭矩范围"):
        return CMD_RANGE, None
    return None, (f"指令「{s}」认不出——只认 MC_TorqueControl（扭矩控制）、"
                  f"MC_TorqueLimiting（扭矩限幅）、MC_TorqueRange（扭矩上下限）")


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "轴类型没填"
    u = _up(s)
    table = {
        "IRT": AXIS_IRT, "IRT轴": AXIS_IRT, "PNIRT": AXIS_IRT,
        "PROFINETIRT": AXIS_IRT, "等时": AXIS_IRT,
        "PTO": AXIS_PTO, "PTO轴": AXIS_PTO, "脉冲": AXIS_PTO, "脉冲轴": AXIS_PTO,
        "虚拟": AXIS_VIRT, "虚轴": AXIS_VIRT, "虚拟轴": AXIS_VIRT, "VIRTUAL": AXIS_VIRT,
        "编码器": AXIS_ENC, "编码器轴": AXIS_ENC, "ENCODER": AXIS_ENC,
    }
    v = table.get(u)
    if v is None:
        return None, (f"轴类型「{s}」认不出——只认 IRT / PTO / 虚拟（虚轴）"
                      f" / 编码器")
    return v, None


def parse_msg(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "报文没填——扭矩这三条里 Control 与 Range 要 750，Limiting 要 105"
    u = _up(s)
    if u in ("750", "报文750", "标准报文750", "SIEMENS750", "附加报文750"):
        return MSG_750, None
    if u in ("105", "报文105", "标准报文105", "SIEMENS105", "附加报文105"):
        return MSG_105, None
    return None, (f"报文「{s}」认不出——只认 750 与 105"
                  f"（官方这两条路：750 走附加扭矩，105 走扭矩限幅与固定停止）")


def parse_mode(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "0": MODE_CTRL_ADD, "附加扭矩": MODE_CTRL_ADD, "附加转矩": MODE_CTRL_ADD,
        "扭矩限值": MODE_CTRL_ADD, "扭矩限幅": MODE_CTRL_ADD, "限值": MODE_CTRL_ADD,
        "1": MODE_CTRL_TORQUE, "扭矩模式": MODE_CTRL_TORQUE,
        "扭矩控制模式": MODE_CTRL_TORQUE, "固定停止": MODE_CTRL_TORQUE,
        "固定挡块": MODE_CTRL_TORQUE, "固定停止检测": MODE_CTRL_TORQUE,
    }
    v = table.get(u)
    if v is None:
        return None, f"Mode「{s}」认不出——只认 0 与 1"
    return v, None


def parse_unit(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "NM": UNIT_NM, "N.M": UNIT_NM, "牛米": UNIT_NM, "牛·米": UNIT_NM,
        "NM/NM": UNIT_NM,
        "%": UNIT_PCT, "百分": UNIT_PCT, "百分比": UNIT_PCT, "PCT": UNIT_PCT,
    }
    v = table.get(u)
    if v is None:
        return None, f"单位「{s}」认不出——只认 Nm 与 %"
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
    for n in ("cmd", "axis", "msg"):
        if n not in mapping.values():
            return [], ("表头里至少要有「指令」「轴类型」「报文」三列"
                        f"（别名见文件头注释）。认出来的列："
                        f"{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}

        cmd, cmd_err = parse_cmd(g.get("cmd"))
        axis, axis_err = parse_axis(g.get("axis"))
        msg, msg_err = parse_msg(g.get("msg"))
        mode, mode_err = parse_mode(g.get("mode"))
        unit, unit_err = parse_unit(g.get("unit"))
        value, value_err = parse_num(g.get("value"))
        lower, lower_err = parse_num(g.get("lower"))
        ramp, ramp_err = parse_num(g.get("ramp"))

        errs = [e for e in (cmd_err, axis_err, msg_err, mode_err, unit_err,
                            value_err, lower_err, ramp_err) if e]

        rows.append({
            "line": i,
            "seg": _s(g.get("seg")),
            "cmd_raw": _s(g.get("cmd")),
            "cmd": cmd,
            "axis_raw": _s(g.get("axis")),
            "axis": axis,
            "msg_raw": _s(g.get("msg")),
            "msg": msg,
            "mode": mode, "mode_raw": _s(g.get("mode")),
            "unit": unit, "unit_raw": _s(g.get("unit")),
            "value": value, "value_raw": _s(g.get("value")),
            "lower": lower, "lower_raw": _s(g.get("lower")),
            "ramp": ramp, "ramp_raw": _s(g.get("ramp")),
            "drive": parse_bool(g.get("drive")),
            "pos_loop": parse_bool(g.get("pos_loop")),
            "others_raw": _s(g.get("others")),
            "others": _parse_others(g.get("others")),
            "err": (errs[0] if errs else None),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _parse_others(text: str | None) -> list[str]:
    """「同时执行的扭矩指令」列：认得出几条算几条。"""
    s = _s(text)
    if not s:
        return []
    got = []
    for part in re.split(r"[,，;；/、+\s]+", s):
        if not part:
            continue
        v, err = parse_cmd(part)
        if v and v not in got:
            got.append(v)
    return got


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
    if r["cmd"] == CMD_CTRL:
        if r["lower_raw"]:
            bad.append("下限值（LowerLimit 是 MC_TorqueRange 的引脚，"
                       "Control 只有 Torque 与 TorqueRamp）")
    elif r["cmd"] == CMD_LIM:
        if r["ramp_raw"]:
            bad.append("斜坡（TorqueRamp 是 MC_TorqueControl 的引脚，"
                       "Limiting 只有 Limit）")
        if r["lower_raw"]:
            bad.append("下限值（LowerLimit 是 MC_TorqueRange 的引脚，"
                       "Limiting 只有一个 Limit）")
    elif r["cmd"] == CMD_RANGE:
        if r["mode_raw"]:
            bad.append("Mode（MC_TorqueRange 没有这个引脚——上下限本身就带方向，"
                       "上限只能为正、下限只能为负）")
        if r["ramp_raw"]:
            bad.append("斜坡（TorqueRamp 是 MC_TorqueControl 的引脚，"
                       "Range 的上下限是实时生效的）")
    return bad


def verdict(r: dict) -> str:
    """一句话结论，给一览用。"""
    if r["err"]:
        return "认不出"
    what = CMD_ZH[r["cmd"]]
    mode = ""
    if r["mode"] is not None and r["cmd"] != CMD_RANGE:
        if r["cmd"] == CMD_CTRL:
            mode = " 附加扭矩" if r["mode"] == MODE_CTRL_ADD else " 扭矩模式"
        else:
            mode = " 限值" if r["mode"] == MODE_LIM_LIMIT else " 固定停止"
    val = ""
    if r["value"] is not None:
        unit = r["unit"] or UNIT_FOR[r["cmd"]]
        val = f" {_fmt(r['value'])}{unit}"
    low = ""
    if r["lower"] is not None:
        low = f"/{_fmt(r['lower'])}{r['unit'] or UNIT_FOR[r['cmd']]}"
    return (f"{r['axis_raw']} {what}{mode}{val}{low} "
            f"报文{r['msg_raw']}")


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_mode = 0
    no_unit = 0
    no_drive = 0
    no_pos_loop = 0
    no_value = 0
    ctrl_over = 0

    for r in rows:
        if r["err"]:
            _add(findings, "TQ0", _label(r), r["err"])
            continue

        wrong = _wrong_params(r)
        if wrong:
            _add(findings, "TQ0", _label(r),
                 "；".join(wrong) + "——填给一条没有这个引脚的指令，"
                 "系统不会读它，但人会以为它生效了")
            continue

        want = UNIT_FOR[r["cmd"]]
        if r["unit"] is not None and r["unit"] != want:
            _add(findings, "TQ0", _label(r),
                 f"单位填的是「{r['unit_raw']}」，而 {r['cmd_raw']} 用的是"
                 f"{want}——官方这一页写的是"
                 + ("「单位：Nm」" if want == UNIT_NM
                    else "「以百分比形式（%）」")
                 + f"。同一个数字在两种单位下差着几倍到几十倍，"
                   f"填错单位不会报错，只会限错或拧错")
            continue

        if r["axis"] is not None and r["axis"] != AXIS_OK:
            _add(findings, "TQ1", _label(r),
                 f"轴类型是 {r['axis_raw']}，而扭矩这三条都要 IRT 轴——官方"
                 f"原话「使用 MC_TorqueControl 指令对 IRT 轴对应的驱动器进行"
                 f"扭矩控制」，另两页的前置条件也都是「IRT 轴正确配置」。"
                 f"脉冲轴没有 750/105 报文这条路，虚拟轴后面没有驱动器")
            continue

        want_msg = MSG_FOR[r["cmd"]]
        if r["msg"] is not None and r["msg"] != want_msg:
            _add(findings, "TQ2", _label(r),
                 f"{r['cmd_raw']} 配的是 {r['msg_raw']} 报文，而它要 {want_msg}"
                 f"——官方 FAQ 原话「MC_TorqueRange 指令通过 750 报文实现，"
                 f"而 MC_TorqueLimit 指令通过 105 报文实现」，Control 那一页"
                 f"写的是「扭矩数据通过 750 报文传输」，Limiting 那一页写的是"
                 f"「该指令要求驱动器全面支持西门子 105 报文」。"
                 f"报文不对不是「限得不准」，是这一条根本没数据通路")
            continue

        if r["cmd"] == CMD_LIM and r["others"]:
            clash = [CMD_ZH[c] for c in r["others"] if c != CMD_LIM]
            if clash:
                _add(findings, "TQ3", _label(r),
                     "MC_TorqueLimiting 在跑的时候，"
                     + "、".join(clash) + "也在跑——官方原话「如果当前已有 "
                     "MC_TorqueControl 或 MC_TorqueRange 等扭矩控制指令正在"
                     "执行，则不允许调用该指令」。三条都在往驱动器的同一组"
                     "扭矩字里写，谁最后写谁算")
                continue

        if (r["cmd"] == CMD_LIM and r["mode"] == MODE_LIM_CLAMP
                and r["pos_loop"] is False):
            _add(findings, "TQ4", _label(r),
                 "Mode 填的是 1（固定停止检测），但位置环不生效——官方原话"
                 "「该模式需要在电机位置环生效，若电机工作在非位置环时，"
                 "如扭矩控制模式时，该模式不生效」。所以「进了扭矩模式还想"
                 "顶到挡块」这个组合不成立，要么退回位置环，要么改用别的办法")
            continue

        if r["cmd"] == CMD_RANGE:
            up, lo = r["value"], r["lower"]
            if up is not None and up < 0:
                _add(findings, "TQ5", _label(r),
                     f"上限值填了 {_fmt(up)}——官方原话「上限值不能为负数，"
                     f"表示电机正向转动」。上限填负数不是「往反方向限」，"
                     f"是这一格填错了位置：反向要用下限值")
                continue
            if lo is not None and lo > 0:
                _add(findings, "TQ5", _label(r),
                     f"下限值填了 {_fmt(lo)}——官方原话「下限值不能为正数，"
                     f"表示电机反向转动」。下限填正数不是「往上抬」，"
                     f"是这一格填错了位置：正向要用上限值")
                continue
            over = []
            if up is not None and up > RANGE_UPPER_MAX:
                over.append(f"上限 {_fmt(up)} 超过 {RANGE_UPPER_MAX}")
            if lo is not None and lo < RANGE_LOWER_MIN:
                over.append(f"下限 {_fmt(lo)} 低于 {RANGE_LOWER_MIN}")
            if over:
                _add(findings, "TQ7", _label(r),
                     "；".join(over) + "——官方原话「超范围时，实际生效值为 "
                     f"{RANGE_OVER_FACTOR} × 扭矩基准值」（下限那一侧是 "
                     f"−{RANGE_OVER_FACTOR} × 基准）。不报错，"
                     f"只是你以为限在 250%，实际是满量程的两倍")
                continue

        if r["cmd"] == CMD_LIM and r["value"] is not None:
            if not LIMIT_MIN <= r["value"] <= LIMIT_MAX:
                _add(findings, "TQ6", _label(r),
                     f"Limit 填了 {_fmt(r['value'])}，超出 [{LIMIT_MIN}, "
                     f"{LIMIT_MAX}]——官方原话「若提供的参数值超出有效范围 "
                     f"[0, 100]，系统将报告「参数非法」错误」。这一条跟 Range "
                     f"不一样：Range 超范围是静默改成 2 倍基准，Limiting 超范围"
                     f"直接报错")
                continue

        if (r["cmd"] == CMD_CTRL and r["ramp"] is not None
                and r["ramp"] == 0):
            _add(findings, "TQ7", _label(r),
                 "TorqueRamp 填的是 0.0——官方原话「初始值为 0.0 时，Torque "
                 "值直接发送给驱动器，这种情况下可由用户决定 Torque 如何变化」。"
                 "所以填 0 不是「慢慢加」，是「没有斜坡、阶跃给过去」；"
                 "想要斜坡就填每秒多少 Nm")
            continue

        # 只做统计，不进 findings
        if r["mode"] is None and r["cmd"] in (CMD_CTRL, CMD_LIM):
            no_mode += 1
        if r["unit"] is None:
            no_unit += 1
        if r["drive"] is None:
            no_drive += 1
        if r["cmd"] == CMD_LIM and r["pos_loop"] is None:
            no_pos_loop += 1
        if r["value"] is None:
            no_value += 1
        if (r["cmd"] == CMD_CTRL and r["value"] is not None
                and r["unit"] in (None, UNIT_NM)
                and abs(r["value"]) > 1e6):
            ctrl_over += 1

    if no_value:
        blind.append(f"有 {no_value} 行没给设定值——扭矩值、Limit、上下限都判不了")
    if no_mode:
        blind.append(f"有 {no_mode} 行没给 Mode——附加扭矩还是扭矩模式、"
                     f"限值还是固定停止，都判不了")
    if no_unit:
        blind.append(f"有 {no_unit} 行没给单位——按指令的官方单位算，"
                     f"填错了本工具看不出来")
    if no_drive:
        blind.append(f"有 {no_drive} 行没说驱动器就绪——三条的前置条件都有"
                     f"「Drive Ready 为 1」，这一条判不了")
    if no_pos_loop:
        blind.append(f"有 {no_pos_loop} 行没说位置环生不生效——"
                     f"固定停止检测要求位置环，这一条判不了")
    if ctrl_over:
        blind.append(f"有 {ctrl_over} 行的 Torque 数值大得不像 Nm——"
                     f"官方只说「有效范围：驱动器参考扭矩的正负 200%」，"
                     f"要拿参考扭矩去比才判得准，本工具不判")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"扭矩三条指令核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一条扭矩是怎么配的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 20)}"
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
    L.append("扭矩三条指令总账")
    L.append("=" * 56)
    L.append("")
    L.append("三条指令干三件不同的事（official）：")
    L.append("  MC_TorqueControl   切进扭矩控制模式，或者在原有模式下叠加附加扭矩")
    L.append("  MC_TorqueLimiting  限住扭矩上限，外加固定挡块检测")
    L.append("  MC_TorqueRange     实时设定扭矩的上下限（带方向）")
    L.append("")
    L.append("一张表看清三条的差别：")
    L.append("  项             Control            Limiting           Range")
    L.append("  报文           750                105                750")
    L.append("  单位           Nm                 百分比 %           百分比 %")
    L.append("  范围           参考扭矩 ±200%     [0, 100]           [0,200] / [-200,0]")
    L.append("  触发方式       Enable（电平）     Enable（电平）     Enable（电平）")
    L.append("  引脚           Axis / Enable /    Axis / Enable /    Axis / Enable /")
    L.append("                 Torque /           Mode / Limit       UpperLimit /")
    L.append("                 TorqueRamp /                          LowerLimit")
    L.append("                 Mode")
    L.append("")
    L.append("MC_TorqueControl 的 Mode（official 原文）：")
    L.append("  Mode = 0  速度模式，提供附加扭矩，指令执行期间不会启用驱动器的")
    L.append("            扭矩控制模式（STW1.14=0）")
    L.append("  Mode = 1  扭矩控制模式，指令执行期间会启用（STW1.14=1）")
    L.append("  两者只差一个 STW1.14，但 Mode=0 时定位指令还能照跑、")
    L.append("  Mode=1 时位置环就交出去了。")
    L.append("")
    L.append("Torque 与 TorqueRamp（official 原文）：")
    L.append("  Torque      可缺省。Mode=0 代表附加扭矩，Mode=1 代表设置的扭矩值。")
    L.append(f"              有效范围：驱动器参考扭矩的正负 {TORQUE_MAX_PCT}%。")
    L.append("              单位：Nm。Enable 置 1 后可继续更新。")
    L.append("  TorqueRamp  每秒扭矩变化。有效范围：大于等于 0.0。单位 Nm/s。")
    L.append("              「初始值为 0.0 时，Torque 值直接发送给驱动器，")
    L.append("              这种情况下可由用户决定 Torque 如何变化。」")
    L.append("              「初始值不为 0.0 时，从当前 Torque 以 TorqueRamp")
    L.append("              逐步变化到目标 Torque。」")
    L.append("  所以 TorqueRamp=0 不是「慢慢加」，是「没有斜坡」。")
    L.append("")
    L.append("附加扭矩与驱动侧数值怎么对应（official FAQ）：")
    L.append(f"  「实际附加转矩 = 附加扭矩设定值 ÷ (16#{RAW_FULL:04X}) × P2003」")
    L.append("  例：设定 0.13 Nm、参考转矩 P2003 = 0.5625 Nm 时，")
    L.append(f"  报文里是 0.13 ÷ 0.5625 × {RAW_FULL} = 3786 = 16#0ECA。")
    L.append("  驱动侧只显示两位小数，所以设定的 0.008 Nm 会显示成 0.01 Nm。")
    L.append("")
    L.append("MC_TorqueLimiting 的两个 Mode（official 原文）：")
    L.append("  Mode = 0  扭矩/力限值：实际扭矩 < 限制值时速度闭环，")
    L.append("            实际扭矩 >= 限制值时扭矩闭环、轴降速")
    L.append("  Mode = 1  固定停止检测：轴以设定扭矩夹紧在挡块处")
    L.append("  「该模式需要在电机位置环生效，若电机工作在非位置环时，")
    L.append("   如扭矩控制模式时，该模式不生效。」")
    L.append("")
    L.append("固定停止检测的三条退出路径（official）：")
    L.append("  正常进入   持续监测跟随误差是否超过预设阈值，超过就判定碰到挡块")
    L.append("             进入后中止当前运动、记录实际位置、进 Standstill，")
    L.append("             并产生维持扭矩夹紧")
    L.append("  正常脱离   执行与挡块方向相反的运动指令，实际位置与记录位置的差")
    L.append("             超出定位容差即判定脱离")
    L.append("  异常脱离   没执行反向指令，位置却意外脱离 → 报「异常脱离 InClamping」，")
    L.append("             轴进 ErrorStop，要用 MC_Reset 复位")
    L.append("  夹紧时再执行同方向指令 → 报「InClamping 下执行 FB 错误」，")
    L.append("  但轴不进 ErrorStop，电机继续压着挡块。")
    L.append("")
    L.append("限幅解除的危险（official 警告）：")
    L.append("  「在此减速过程中，如果立即解除扭矩限制，这可能导致轴发生不受控制")
    L.append("   的加速，即「飞车」现象（位置模式）。」")
    L.append("  所以「限住了、减速了、赶紧放开」这个动作本身就是危险的。")
    L.append("")
    L.append("三条之间的关系（official）：")
    L.append("  「如果当前已有 MC_TorqueControl 或 MC_TorqueRange 等扭矩控制指令")
    L.append("   正在执行，则不允许调用该指令（MC_TorqueLimiting）。」")
    L.append("  报文也不同：Range 走 750，Limiting 走 105——")
    L.append("  所以 Range 在限幅功能上更灵活，可以与更多的报文组合。")
    L.append("")
    L.append("扭矩基准值从哪儿来（official）：")
    L.append("  优先从驱动器获取。取不到且勾了「使用离线值」→ 用离线值；")
    L.append("  勾了离线值但与在线值不一致 → 仍用在线值，并触发")
    L.append("  轴警告 Axis_Status.Config_Warning；")
    L.append("  取不到在线值又没勾离线值 → 配置错误，驱动器 Ready 置不起来。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 750 与 105 报文各自的 PZD 长度与组态")
    L.append("  · Control 的 Torque 是否超出参考扭矩的正负 200%（要参考扭矩）")
    L.append("  · 固定停止检测的跟随误差阈值（在配置窗口里配）")
    L.append("  · 轴类型组合全量清单 → g2_motion_combo_check.py")
    L.append("  · 错误码表 → motion_check.py")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


DEMO_COLS = ["段号", "指令", "轴类型", "报文", "Mode", "单位", "设定值",
             "下限值", "斜坡", "驱动器就绪", "位置环生效", "同时执行的扭矩指令"]
DEMO_KEYS = ["seg", "cmd", "axis", "msg", "mode", "unit", "value", "lower",
             "ramp", "drive", "pos_loop", "others"]


def _demo_rows() -> list[dict]:
    base = {"seg": "", "cmd": CMD_CTRL, "axis": AXIS_IRT, "msg": MSG_750,
            "mode": "0", "unit": UNIT_NM, "value": "1.2", "lower": "",
            "ramp": "0.5", "drive": "是", "pos_loop": "", "others": ""}

    def row(**kw) -> dict:
        m = dict(base)
        m.update(kw)
        return m

    return [
        # 干净三行：三条各一条
        row(seg="1"),
        row(seg="2", cmd=CMD_LIM, msg=MSG_105, mode="0", unit=UNIT_PCT,
            value="60", ramp="", pos_loop="是"),
        row(seg="3", cmd=CMD_RANGE, msg=MSG_750, mode="", unit=UNIT_PCT,
            value="150", lower="-150", ramp=""),
        # TQ0 参数填给没有它的指令（Control 填了下限值）
        row(seg="4", lower="-50"),
        # TQ0 Range 填了 Mode
        row(seg="5", cmd=CMD_RANGE, msg=MSG_750, unit=UNIT_PCT, value="150",
            lower="-150", ramp=""),
        # TQ0 单位与指令不匹配（Limiting 填了 Nm）
        row(seg="6", cmd=CMD_LIM, msg=MSG_105, mode="0", unit=UNIT_NM,
            value="60", ramp="", pos_loop="是"),
        # TQ1 轴类型不是 IRT
        row(seg="7", axis=AXIS_PTO),
        # TQ2 Control 配了 105 报文
        row(seg="8", msg=MSG_105),
        # TQ2 Limiting 配了 750 报文
        row(seg="9", cmd=CMD_LIM, msg=MSG_750, mode="0", unit=UNIT_PCT,
            value="60", ramp="", pos_loop="是"),
        # TQ3 Limiting 在跑的时候 Control 也在跑
        row(seg="10", cmd=CMD_LIM, msg=MSG_105, mode="0", unit=UNIT_PCT,
            value="60", ramp="", pos_loop="是", others="MC_TorqueControl"),
        # TQ4 固定停止检测但位置环不生效
        row(seg="11", cmd=CMD_LIM, msg=MSG_105, mode="1", unit=UNIT_PCT,
            value="60", ramp="", pos_loop="否"),
        # TQ5 Range 的上限填了负数
        row(seg="12", cmd=CMD_RANGE, msg=MSG_750, mode="", unit=UNIT_PCT,
            value="-50", lower="-150", ramp=""),
        # TQ6 Limiting 的 Limit 超出 [0,100]
        row(seg="13", cmd=CMD_LIM, msg=MSG_105, mode="0", unit=UNIT_PCT,
            value="120", ramp="", pos_loop="是"),
        # TQ7 Range 的上限超出 200（静默按 2 倍基准）
        row(seg="14", cmd=CMD_RANGE, msg=MSG_750, mode="", unit=UNIT_PCT,
            value="250", lower="-150", ramp=""),
        # TQ7 Control 的 TorqueRamp 填了 0（没有斜坡）
        row(seg="15", ramp="0"),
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
        description="扭矩三条指令的分工与参数核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="扭矩与百分比与 750 报文原始值互换")
    p_calc.add_argument("--ref", help="驱动器参考扭矩 P2003，单位 Nm")
    p_calc.add_argument("--torque", help="设定扭矩，单位 Nm")
    p_calc.add_argument("--raw", help="750 报文里的原始值，可写 0x0ECA 或 3786")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="转矩组态表 CSV（轴、转矩限值、单位）")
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


def parse_raw(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.upper().replace(" ", "")
    m = re.fullmatch(r"(?:0X|16#)([0-9A-F]+)", u)
    if m:
        return int(m.group(1), 16), None
    if re.fullmatch(r"\d+", u):
        return int(u), None
    return None, f"原始值「{s}」认不出——可以写 0x0ECA 或 3786"


def _calc(a) -> int:
    ref, err = parse_num(a.ref)
    if err:
        print(f"--ref 不对：{err}", file=sys.stderr)
        return 3
    if ref is None:
        print("要给 --ref（驱动器参考扭矩 P2003，单位 Nm）", file=sys.stderr)
        return 3
    if ref <= 0:
        print("--ref 要一个大于 0 的参考扭矩（单位 Nm）", file=sys.stderr)
        return 3

    if a.torque is None and a.raw is None:
        print("要给 --torque（Nm）或 --raw（报文原始值）其中一个",
              file=sys.stderr)
        return 3

    print("扭矩换算（官方：实际附加转矩 = 附加扭矩设定值 ÷ (16#4000) × P2003）：")
    print("")
    print(f"  参考扭矩 P2003   {_fmt(ref)} Nm")

    if a.torque is not None:
        tq, err = parse_num(a.torque)
        if err:
            print(f"--torque 不对：{err}", file=sys.stderr)
            return 3
        raw = tq / ref * RAW_FULL
        pct = tq / ref * 100
        ival = int(raw)
        print(f"  设定扭矩         {_fmt(tq)} Nm")
        print(f"  占参考扭矩       {pct:.2f}%")
        print(f"  报文原始值       {ival} = 16#{ival & 0xFFFF:04X}")
        print("")
        print("  取整方式         本包按截断算——官方 FAQ 那个例子里 0.13 Nm")
        print("                   对应 16#0ECA（3786），四舍五入会得 0ECB。")
        print("                   官方没写怎么取整，本包选能对上那个例子的")
        print("")
        if abs(pct) > TORQUE_MAX_PCT:
            print(f"  结论             超出官方给的有效范围（参考扭矩的正负 "
                  f"{TORQUE_MAX_PCT}%）")
            print("                   官方没说超了会怎样，本工具只指出这一条")
            return 1
        print("  结论             落在参考扭矩的正负 "
              f"{TORQUE_MAX_PCT}% 以内")
        print(f"                   驱动侧只显示两位小数，所以设定的 0.008 Nm "
              f"会显示成 0.01 Nm")
        return 0

    raw, err = parse_raw(a.raw)
    if err:
        print(f"--raw 不对：{err}", file=sys.stderr)
        return 3
    tq = raw / RAW_FULL * ref
    pct = raw / RAW_FULL * 100
    print(f"  报文原始值       {raw} = 16#{raw:04X}")
    print(f"  占参考扭矩       {pct:.2f}%")
    print(f"  实际附加转矩     {tq:.6f} Nm")
    print("")
    if abs(pct) > TORQUE_MAX_PCT:
        print(f"  结论             超出官方给的有效范围（参考扭矩的正负 "
              f"{TORQUE_MAX_PCT}%）")
        return 1
    print(f"  结论             落在参考扭矩的正负 {TORQUE_MAX_PCT}% 以内")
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
