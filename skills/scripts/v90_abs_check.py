#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v90_abs_check.py — S7-200 SMART 读 V90 绝对值编码器数值的核对（离线只读）。

一句话：`AXISx_ABSPOS` 不是「调一下就有数」的指令。它要一路前提都成立才给有效值——
电机得是绝对值编码器、组态里得勾上「从驱动器读取绝对位置」、驱动器得先做过 ABS 校准、
DO1/DO2/DO3 与 r2507 得同时满足、读回来还得用完成位上升沿锁存、最后按测量系统选对
数据类型。少一环，现象都是「读到个数但不对」或者「读到 0」。

> 「SINAMICS V90 伺服驱动器与安装了绝对值编码器的 SIMOTICS-1FL6 伺服电机结合使用时，
> 支持此功能。」

> 「如果V90的DO1=1,DO2=0和DO3=1且r2507=3,这意味着PLC可以有效地读取编码器的绝对位置，
> 此时可以通过RS485 USS通讯读取绝对位置(r2521[0]),否则r2521是无效的。」

> 「AXISx_ABSPOS 指令的D_Pos 输出，指示SINAMICS V90 伺服驱动器绝对值编码器数值，该数值
> 只在AXISx_ABSPOS 指令的完成位=1时有效，为了保证D_Pos读数的稳定值，需要采用完成位的
> 上升沿转移该数值。」

> 「其中：r2521显示V90 的编码器实际位置值，r2521正确显示必须先将V90驱动器ABS。」

> 「注：上边公式的假设条件为P29247 = 2^20=1048576, P29248 = 1, P29249 = 1」

包内 `epos.md` 讲 V90 PN 的 EPOS 报文控制，`uss.md` 讲 USS 指令库本身，
`pto-check.md` 讲脉冲输出组态，这一篇只讲**把驱动器的绝对值位置读进 PLC 的当前位置**
这一条链。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `epos.md` / `epos_check.py` | V90 PN 的 EPOS 指令库（报文 111 那一路） | 那是 PROFINET 闭环，不走 RS485 也不读 r2521 |
| `uss.md` | USS_INIT / USS_CTRL / USS_RPM 指令本身 | 管指令怎么用，不管 V90 侧要配什么 |
| `pto_check.py` | 脉冲输出组态（通道、频率、控制字节） | 不管驱动器的绝对值编码器 |
| `g2_home_check.py` | G2 IRT 轴回原点与多圈绝对值编码器 | 那是 G2 的 IRT 轴，与 G1 的 PTI + V90 不是一套 |

官方页（西门子下载中心，2024-01-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART PLC读取V90绝对值编码器数值 | materialaggregation_3397 | 编码器类型前提、V90 参数、USS 参数、组态开关、ABSPOS 与完成位、两种测量系统的公式 |

用法
----
    python v90_abs_check.py map
    python v90_abs_check.py paths
    python v90_abs_check.py demo
    python v90_abs_check.py check 绝对值表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、编码器类型或组态开关或 ABS 校准或
状态位或 r2507 或取值方式或测量系统或齿轮比或控制模式或绝对位置模式或 USS 地址或
波特率或报文长度或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 电机编码器类型, 组态启用了从驱动器读绝对位置没有, V90 做过 ABS 校准没有,
    DO1/DO2/DO3 状态, r2507 值, D_Pos 怎么取, 测量系统, P29247 电子齿轮比,
    P29003 控制模式, P29250 绝对位置模式, USS 地址一致, USS 波特率,
    USS 报文长度, 结论, 备注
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
# official：「目前1FL6电机有两种编码器类型，即增量编码器类型及绝对值编码器类型」
ENCODERS = ("绝对值", "增量", "不确定")

# official：「需启用从驱动器里读取1FL6伺服电机绝对值编码器的位置」
ENABLED = ("是", "否", "不确定")

# official：「r2521正确显示必须先将V90驱动器ABS」
CALIBRATED = ("做了", "没做", "不确定")

# official：「如果V90的DO1=1,DO2=0和DO3=1且r2507=3」
DO_STATES = ("1-0-1", "其它", "没接", "不确定")
DO_OK = "1-0-1"

# official：同上，r2507 = 3 才有效
R2507S = ("3", "其它", "没读", "不确定")
R2507_OK = "3"

# official：「需要采用完成位的上升沿转移该数值」
D_POS_TAKES = ("完成位上升沿", "直接读", "不确定")

# official：工程单位 → real；相对脉冲 → DINT
MEASURE_SYSTEMS = ("工程单位", "相对脉冲", "不确定")

# official：「注：上边公式的假设条件为P29247 = 2^20=1048576, P29248 = 1, P29249 = 1」
GEAR_RATIOS = ("2^20", "其它值", "没设", "不确定")
GEAR_ASSUMED = "2^20"
GEAR_VALUE = 1048576

# official：「P29003 控制模式 设定为PTI  P29003 = 0」
P29003S = ("0", "其它", "没设", "不确定")
P29003_OK = "0"

# official：「P29250 使能PTI 绝对位置模式  P29250 = 1」
P29250S = ("1", "其它", "没设", "不确定")
P29250_OK = "1"

IN_SYNC = ("是", "否", "不确定")

# official：「V90 USS RS485端口的波特率设置为38400bits/s」
BAUDS = ("38400", "其它", "不确定")
BAUD_OK = "38400"

# official：「报文长度为4个PKW和0个PZD的USS协议」
FRAMES = ("4PKW0PZD", "其它", "不确定")
FRAME_OK = "4PKW0PZD"

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"AB{i}" for i in range(10))
# 这一页给的每一条都是「不满足就读不到或读错」的硬条件，没有「提醒一下」这一档，
# 所以十条码全是 ERROR，不为了凑一个 WARN 去降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "AB0": "认不出与填错（编码器类型、组态开关、ABS 校准、状态位、r2507、取值方式、"
           "测量系统、齿轮比、控制模式、绝对位置模式、USS 地址、波特率、报文长度、结论）",
    "AB1": "电机不是绝对值编码器（增量编码器不支持这条指令）",
    "AB2": "P29003 不是 0（不是 PTI 控制模式）",
    "AB3": "P29250 不是 1（没使能 PTI 绝对位置模式）",
    "AB4": "USS 参数与 PLC 侧不一致（地址、波特率、报文长度）",
    "AB5": "组态里没启用「从驱动器读取绝对位置」",
    "AB6": "V90 没做过 ABS 校准（r2521 不会正确显示）",
    "AB7": "DO1/DO2/DO3 不是 1-0-1 或 r2507 不是 3（r2521 无效）",
    "AB8": "D_Pos 没在完成位上升沿锁存（读到的是中间值）",
    "AB9": "测量系统选了工程单位，电子齿轮比却不是 2^20（公式的假设条件被破坏）",
}

BOUNDARY = [
    "只判这一行填的配置与期待自不自洽，不读工程、不连设备、不改驱动器参数",
    "USS 指令本身（USS_INIT / USS_CTRL / USS_RPM 的参数与超时）归 uss.md，"
    "这一篇不重复判",
    "V90 PN 的 EPOS 报文控制（报文 111、112、105 那一路）归 epos.md 与 epos_check.py，"
    "这一篇只讲 RS485 加 PTI 这一路",
    "脉冲输出组态（通道、输出点、频率上限、控制字节位）归 pto_check.py，"
    "这一篇不重复判",
    "DO1/DO2/DO3 的实际电平要在线看驱动器或用万用表量，离线只按表上填的状态判",
    "r2507 与 r2521 是驱动器参数，要 V-ASSISTANT 或 USS 在线读才看得见，"
    "离线只按表上填的值判",
    "绝对值编码器的多圈范围、电池与掉电保持时长，官方这一页没给数值，不判",
    "D_Pos 两种测量系统的完整换算公式在原文里是图片，本包读不到图；「工程单位是 "
    "real、相对脉冲是 DINT」这一句写在 map 与参考页里当知识，不单独做判据",
    "原文 USS 参数表里波特率那一行只写「8(38400bits/s)缺省值」，没写参数号；"
    "本篇只判「是不是 38400」，不判该改哪个参数",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "encoder": ("encoder", "电机编码器类型", "编码器类型", "编码器",
                "1FL6 编码器类型"),
    "enabled": ("enabled", "组态启用了从驱动器读绝对位置没有", "组态启用读取",
                "启用从驱动器读取", "组态里勾了没有", "启用读取绝对值"),
    "calibrated": ("calibrated", "V90 做过 ABS 校准没有", "ABS 校准",
                   "做过 ABS 吗", "绝对值校准"),
    "dostate": ("dostate", "DO1/DO2/DO3 状态", "DO 状态", "三路 DO",
                "DO1DO2DO3"),
    "r2507": ("r2507", "r2507 值", "r2507", "r2507状态"),
    "dpostake": ("dpostake", "D_Pos 怎么取", "D_Pos 取值", "怎么取 D_Pos",
                 "D_Pos 取值方式"),
    "measure": ("measure", "测量系统", "测量单位", "组态的测量系统"),
    "gear": ("gear", "P29247 电子齿轮比", "电子齿轮比", "P29247",
             "齿轮比"),
    "p29003": ("p29003", "P29003 控制模式", "P29003", "控制模式"),
    "p29250": ("p29250", "P29250 绝对位置模式", "P29250", "绝对位置模式"),
    "usssync": ("usssync", "USS 地址一致", "USS 地址", "地址一致吗",
                "USS 地址与 PLC 一致"),
    "baud": ("baud", "USS 波特率", "波特率", "USS 波特率设置"),
    "frame": ("frame", "USS 报文长度", "报文长度", "PKW PZD", "报文格式"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚")


def _na(u: str) -> bool:
    return "不适用" in u or "无关" in u or "跳过" in u


def parse_encoder(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「不是绝对值」里含着「绝对值」
    if "不是绝对" in u or "非绝对" in u or "增量" in u:
        return "增量", None
    if "绝对" in u:
        return "绝对值", None
    return None, (f"编码器类型「{s}」认不出——只认 绝对值 / 增量 / 不确定")


def parse_enabled(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「没启用」里含着「启用」
    if ("否" in u or "没" in u or "未" in u or "不" in u or "没有" in u
            or "取消" in u):
        return "否", None
    if "是" in u or "勾" in u or "启用" in u or "开" in u:
        return "是", None
    return None, (f"组态里启用读取绝对值没有「{s}」认不出——只认 是 / 否 / 不确定")


def parse_calibrated(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u.replace("ABS", "")) or u in ("不确定", "不知道"):
        return "不确定", None
    # 「没做过」里含着「做过」
    if "没做" in u or "未做" in u or "没有做" in u or "没校准" in u or "未校准" in u:
        return "没做", None
    if "做了" in u or "做过" in u or "校准过" in u or "已校准" in u or "已完成" in u:
        return "做了", None
    return None, (f"ABS 校准「{s}」认不出——只认 做了 / 没做 / 不确定")


def parse_dostate(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没接" in u or "未接" in u or "没接线" in u:
        return "没接", None
    # 只认 1-0-1 这个组合，其它一律归「其它」
    digits = re.findall(r"[01]", u)
    if len(digits) >= 3:
        return ("1-0-1" if digits[:3] == ["1", "0", "1"] else "其它"), None
    if "其它" in u or "其他" in u:
        return "其它", None
    return None, (f"DO1/DO2/DO3 状态「{s}」认不出——只认 1-0-1 / 其它 / 没接 / "
                  "不确定")


def parse_r2507(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没读" in u or "未读" in u or "没看" in u:
        return "没读", None
    m = re.search(r"\d+", u)
    if m:
        return ("3" if int(m.group(0)) == 3 else "其它"), None
    if "其它" in u or "其他" in u:
        return "其它", None
    return None, (f"r2507 值「{s}」认不出——只认 3 / 其它 / 没读 / 不确定")


def parse_dpostake(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「没用上升沿」里含着「上升沿」
    if "没" in u or "未" in u or "不" in u or "直接" in u:
        return "直接读", None
    if "上升沿" in u or "完成位" in u or "锁存" in u or "转移" in u:
        return "完成位上升沿", None
    return None, (f"D_Pos 怎么取「{s}」认不出——只认 完成位上升沿 / 直接读 / 不确定")


def parse_measure(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "相对脉冲" in u or "脉冲" in u:
        return "相对脉冲", None
    if "工程" in u or "毫米" in u or "度" in u:
        return "工程单位", None
    return None, (f"测量系统「{s}」认不出——只认 工程单位 / 相对脉冲 / 不确定")


def parse_gear(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「没设」与「设成」是两件事
    if "没设" in u or "未设" in u or "没改" in u or "未改" in u or "默认" in u:
        return "没设", None
    if "1048576" in u or "2^20" in u or "2的20次" in u or "1,048,576" in u:
        return "2^20", None
    if "其它" in u or "其他" in u or "改" in u or "设成" in u:
        return "其它值", None
    return None, (f"电子齿轮比「{s}」认不出——只认 2^20 / 其它值 / 没设 / 不确定")


def _parse_zero(text: str | None, ok: str, label: str) -> tuple[str | None,
                                                                 str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没设" in u or "未设" in u or "没改" in u or "默认" in u:
        return "没设", None
    m = re.search(r"-?\d+", u)
    if m:
        return (ok if m.group(0).lstrip("-") == ok else "其它"), None
    if "其它" in u or "其他" in u:
        return "其它", None
    return None, f"{label}「{s}」认不出——只认 {ok} / 其它 / 没设 / 不确定"


def parse_p29003(text: str | None) -> tuple[str | None, str | None]:
    return _parse_zero(text, P29003_OK, "P29003 控制模式")


def parse_p29250(text: str | None) -> tuple[str | None, str | None]:
    return _parse_zero(text, P29250_OK, "P29250 绝对位置模式")


def parse_usssync(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「不一致」里含着「一致」
    if ("否" in u or "不一致" in u or "不同" in u or "没一致" in u or "不" in u
            or "错" in u):
        return "否", None
    if "是" in u or "一致" in u or "相同" in u or "对得上" in u:
        return "是", None
    return None, (f"USS 地址一致「{s}」认不出——只认 是 / 否 / 不确定")


def parse_baud(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if BAUD_OK in u:
        return "38400", None
    if "其它" in u or "其他" in u or "19200" in u or "9600" in u or "57600" in u:
        return "其它", None
    return None, (f"USS 波特率「{s}」认不出——只认 38400 / 其它 / 不确定")


def parse_frame(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    # 只认 4 个 PKW + 0 个 PZD 这个组合
    has4 = "4" in u
    has0 = "0" in u
    if "PKW" in u or "PZD" in u:
        return ("4PKW0PZD" if (has4 and has0) else "其它"), None
    if "其它" in u or "其他" in u:
        return "其它", None
    return None, (f"USS 报文长度「{s}」认不出——只认 4PKW0PZD / 其它 / 不确定")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if ("正常" in u or "没问题" in u or "无风险" in u or "没有风险" in u
            or "不危险" in u):
        return "正常", None
    if "风险" in u or "有问题" in u or "异常" in u:
        return "有风险", None
    return None, (f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定")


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
    need = ("seg", "encoder", "enabled", "measure", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "encoder": "电机编码器类型",
              "enabled": "组态启用了从驱动器读绝对位置没有",
              "measure": "测量系统", "verdict": "结论"}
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


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        enc, e_en = parse_encoder(r.get("encoder"))
        ena, e_ea = parse_enabled(r.get("enabled"))
        cal, e_ca = parse_calibrated(r.get("calibrated"))
        dos, e_do = parse_dostate(r.get("dostate"))
        r25, e_r2 = parse_r2507(r.get("r2507"))
        dp, e_dp = parse_dpostake(r.get("dpostake"))
        ms, e_ms = parse_measure(r.get("measure"))
        gr, e_gr = parse_gear(r.get("gear"))
        p03, e_03 = parse_p29003(r.get("p29003"))
        p50, e_50 = parse_p29250(r.get("p29250"))
        us, e_us = parse_usssync(r.get("usssync"))
        bd, e_bd = parse_baud(r.get("baud"))
        fr, e_fr = parse_frame(r.get("frame"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- AB0 认不出与填错
        errs = [e for e in (e_en, e_ea, e_ca, e_do, e_r2, e_dp, e_ms, e_gr,
                            e_03, e_50, e_us, e_bd, e_fr, e_vd) if e]
        if errs:
            _add(findings, "AB0", where, errs[0])
            continue

        # ---- AB1 编码器类型
        if enc == "增量":
            _add(findings, "AB1", where,
                 "电机是增量编码器——官方：「目前1FL6电机有两种编码器类型，即增量编码器"
                 "类型及绝对值编码器类型」，而这条指令的前提是「SINAMICS V90 伺服驱动器"
                 "与安装了绝对值编码器的 SIMOTICS-1FL6 伺服电机结合使用时，支持此功能」。"
                 "增量编码器上电后位置从零开始，没有「绝对位置」这个东西可读，"
                 "换指令、改参数都没用，只能换电机或改回回原点那套")
            continue

        # ---- AB2 P29003 控制模式
        if p03 == "其它":
            _add(findings, "AB2", where,
                 "P29003 不是 0——官方参数表：「P29003 控制模式 设定为PTI  P29003 = 0」。"
                 "这条链是「PLC 用 PTI 发脉冲 + RS485 读绝对值」，驱动器不在 PTI 模式下，"
                 "读回来的位置与 PLC 轴里的当前位置对不上")
            continue

        # ---- AB3 P29250 绝对位置模式
        if p50 == "其它":
            _add(findings, "AB3", where,
                 "P29250 不是 1——官方参数表：「P29250 使能PTI 绝对位置模式  P29250 = 1」。"
                 "不使能这个模式，驱动器不会把绝对值编码器的位置交给 PTI 那一路，"
                 "ABSPOS 读回来的数不跟着电机走")
            continue

        # ---- AB4 USS 参数
        bad = []
        if us == "否":
            bad.append("地址与 PLC 侧不一致")
        if bd == "其它":
            bad.append("波特率不是 38400")
        if fr == "其它":
            bad.append("报文不是 4 个 PKW 加 0 个 PZD")
        if bad:
            _add(findings, "AB4", where,
                 "USS 参数与 PLC 侧对不上：" + "、".join(bad) + "——官方注意里写"
                 "「PLC的 RS485接口的波特率和驱动器USS地址要求与V90一致, 因此， 需要对"
                 "V90里的参数P29004设置一致的USS地址。并且V90 USS RS485端口的波特率设置"
                 "为38400bits/s，报文长度为4个PKW和0个PZD的USS协议」。三样里任何一样不对，"
                 "USS 通讯就建不起来，r2521 根本读不到")
            continue

        # ---- AB5 组态开关
        if ena == "否":
            _add(findings, "AB5", where,
                 "组态里没启用「从驱动器读取绝对位置」——官方：「注意在组态轴工艺对象的"
                 "参数中需启用从驱动器里读取1FL6伺服电机绝对值编码器的位置」。不勾这一项，"
                 "ABSPOS 指令在轴组态里就没有对应的资源，调了也不会有值回来")
            continue

        # ---- AB6 ABS 校准
        if cal == "没做":
            _add(findings, "AB6", where,
                 "V90 没做过 ABS 校准——官方：「r2521显示V90 的编码器实际位置值，r2521"
                 "正确显示必须先将V90驱动器ABS」。没做校准的时候 r2521 不是电机的真实"
                 "位置，ABSPOS 读得再对也只是把错的数搬进 PLC")
            continue

        # ---- AB7 状态位与 r2507
        if dos == DO_OK and r25 == "其它":
            _add(findings, "AB7", where,
                 "DO1/DO2/DO3 是 1-0-1，但 r2507 不是 3——官方：「如果V90的DO1=1,"
                 "DO2=0和DO3=1且r2507=3,这意味着PLC可以有效地读取编码器的绝对位置，"
                 "此时可以通过RS485 USS通讯读取绝对位置(r2521[0]),否则r2521是无效的」。"
                 "这两个条件是「且」，四个值一起满足才算有效")
            continue
        if dos == "其它" and r25 == R2507_OK:
            _add(findings, "AB7", where,
                 "r2507 是 3，但 DO1/DO2/DO3 不是 1-0-1——官方那个条件是四个值一起成立："
                 "「DO1=1,DO2=0和DO3=1且r2507=3」。只满足一半的时候 r2521 仍然无效，"
                 "所以别拿 r2507=3 单独当「可以读」的依据")
            continue
        if dos == "其它" and r25 == "其它":
            _add(findings, "AB7", where,
                 "DO1/DO2/DO3 不是 1-0-1，r2507 也不是 3——官方：「如果V90的DO1=1,"
                 "DO2=0和DO3=1且r2507=3,这意味着PLC可以有效地读取编码器的绝对位置…"
                 "否则r2521是无效的」。两个条件都不满足，r2521 无效")
            continue

        # ---- AB8 完成位上升沿
        if dp == "直接读":
            _add(findings, "AB8", where,
                 "D_Pos 是直接读的，没用完成位上升沿锁存——官方：「该数值只在"
                 "AXISx_ABSPOS 指令的完成位=1时有效，为了保证D_Pos读数的稳定值，需要"
                 "采用完成位的上升沿转移该数值」。直接读会读到指令还在执行过程中的中间值，"
                 "而且同一个扫描周期里读两次可能不一样")
            continue

        # ---- AB9 工程单位公式的假设被破坏
        if ms == "工程单位" and gr == "其它值":
            _add(findings, "AB9", where,
                 "测量系统选了工程单位，电子齿轮比却不是 2^20——官方给的工程单位公式"
                 "下面注明「注：上边公式的假设条件为P29247 = 2^20=1048576, "
                 "P29248 = 1, P29249 = 1」。齿轮比改过之后那条公式不再成立，"
                 "D_Pos 的类型还是 real，量纲已经不是工程单位了")
            continue

        # ---- 判不了：相对脉冲那一档的公式与假设条件原文没写
        if ms == "相对脉冲" and gr == "其它值":
            blind.append(
                f"{where}：测量系统是相对脉冲、电子齿轮比又不是 2^20——官方那条"
                "「假设条件为 P29247 = 2^20…」只挂在工程单位那一档公式下面，"
                "相对脉冲那一档的公式在原文里是图片、假设条件一个字没写，"
                "换算对不对判不了")
            continue

        # ---- 矛盾：DO 没接，却在说 r2507 是多少
        if dos == "没接" and r25 in ("3", "其它"):
            blind.append(
                f"{where}：DO1/DO2/DO3 填的是「没接」，却填了 r2507 的值——官方那个判据"
                "是「DO1=1,DO2=0和DO3=1且r2507=3」四个值一起成立，DO 没接就少了三个条件，"
                "这一行能不能读判不了")
            continue

        # ---- 各列填「不确定」或「没读」「没设」
        unsure = []
        if enc == "不确定":
            unsure.append("编码器类型")
        if ena == "不确定":
            unsure.append("组态开关")
        if cal == "不确定":
            unsure.append("ABS 校准")
        if dos in ("不确定", "没接"):
            unsure.append("DO1/DO2/DO3 状态")
        if r25 in ("不确定", "没读"):
            unsure.append("r2507")
        if dp == "不确定":
            unsure.append("D_Pos 取值方式")
        if ms == "不确定":
            unsure.append("测量系统")
        if gr in ("不确定", "没设"):
            unsure.append("电子齿轮比")
        if p03 in ("不确定", "没设"):
            unsure.append("P29003")
        if p50 in ("不确定", "没设"):
            unsure.append("P29250")
        if us == "不确定":
            unsure.append("USS 地址")
        if bd == "不确定":
            unsure.append("USS 波特率")
        if fr == "不确定":
            unsure.append("USS 报文长度")
        if vd == "不确定":
            unsure.append("结论")
        if unsure:
            blind.append(f"{where}：" + "、".join(unsure)
                         + "——这几项填的是「不确定」或「没读」「没设」，对应的判据"
                           "没法定")
            continue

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
        out.append("这一条链是通的：绝对值编码器、PTI 模式与绝对位置模式都开着、USS 三样"
                   "对得上、组态勾了从驱动器读、驱动器做过 ABS 校准、DO 与 r2507 满足"
                   "那个「且」条件、D_Pos 用完成位上升沿锁存、测量系统与数据类型对得上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("S7-200 SMART 读 V90 绝对值编码器数值")
    L.append("")
    L.append("官方来源：西门子下载中心 2024-01-11")
    L.append("  《S7-200 SMART PLC读取V90绝对值编码器数值》 materialaggregation_3397")
    L.append("")
    L.append("一句话定位：ABSPOS 不是「调一下就有数」，它要一路前提都成立。")
    L.append("")
    L.append("读得到吗（六件事，缺一件就读不到或读到 0）：")
    L.append("  1 电机       1FL6 必须是绝对值编码器（增量编码器没有这个功能）")
    L.append("  2 控制模式   P29003 = 0（PTI）")
    L.append("  3 绝对模式   P29250 = 1（使能 PTI 绝对位置模式）")
    L.append("  4 USS 通讯   地址与 PLC 一致（P29004）、波特率 38400、报文 4PKW + 0PZD")
    L.append("  5 组态      勾上「从驱动器里读取 1FL6 伺服电机绝对值编码器的位置」")
    L.append("  6 ABS 校准  r2521 正确显示必须先将 V90 驱动器 ABS")
    L.append("")
    L.append("这一刻的 r2521 有效吗（四个值一起成立）：")
    L.append("  DO1 = 1、DO2 = 0、DO3 = 1、r2507 = 3")
    L.append("  四个都满足才能通过 RS485 USS 读 r2521[0]，否则 r2521 无效。")
    L.append("  注意这是「且」，不是「或」——只满足一半的时候 r2521 仍然无效。")
    L.append("")
    L.append("读出来怎么用（两步，都容易漏）：")
    L.append("  完成位     D_Pos 只在 AXISx_ABSPOS 的完成位 = 1 时有效；")
    L.append("             要用完成位的上升沿把数值转移出来，否则读到的是中间值")
    L.append("  数据类型   测量系统「工程单位」→ D_Pos 是 real；")
    L.append("             「相对脉冲」→ D_Pos 是 DINT。存错类型就是一堆乱码")
    L.append("")
    L.append("公式的假设条件（改了齿轮比就不成立）：")
    L.append("  原文注：「上边公式的假设条件为P29247 = 2^20=1048576, P29248 = 1, ")
    L.append("  P29249 = 1」。所以 P29247 改过之后不能直接套默认公式。")
    L.append("")
    L.append("十条码（同一个问题只报第一处，全部是 ERROR）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：AB0 -> AB1 -> AB2 -> AB3 -> AB4 -> AB5 -> AB6 -> AB7 -> "
             "AB8 -> AB9")
    L.append("  认不出最先；然后按原文的顺序：编码器类型 -> 驱动器三个参数 -> USS 通讯 ->")
    L.append("  组态开关 -> ABS 校准 -> 状态位与 r2507 -> 取值方式 -> 齿轮比与公式假设。")
    L.append("  前六条是链路前提（编码器类型、驱动器参数、通讯、组态、校准），")
    L.append("  后三条是读数本身（有效性、锁存、换算）。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("这条链上的四段，各有各的卡点")
    L.append("")
    L.append("第一段：硬件与驱动器参数（AB1 / AB2 / AB3 / AB4）")
    L.append("  接线       RS485 走 V90 的 X12，PTI 脉冲走控制信号电缆")
    L.append("  电机       1FL6 必须是绝对值编码器那一款")
    L.append("  参数       P29003 = 0、P29250 = 1、P29012/P29213 电子齿轮比按实际设")
    L.append("  USS        地址 P29004 与 PLC 一致、38400、4PKW + 0PZD")
    L.append("")
    L.append("第二段：PLC 组态（AB5）")
    L.append("  组态运动轴时勾上「从驱动器里读取 1FL6 伺服电机绝对值编码器的位置」。")
    L.append("  不勾这一项，后面调什么指令都不会有值。")
    L.append("")
    L.append("第三段：读的那一刻（AB6 / AB7）")
    L.append("  ABS 校准  没做过校准，r2521 不是电机的真实位置")
    L.append("  有效性    DO1=1、DO2=0、DO3=1、r2507=3 四个一起成立")
    L.append("  无效时    r2521 是无效的，读回来的数不能当位置用；")
    L.append("            原文建议「PLC可以通过数字量输出报警或面板来提示用户当前r2521无效」")
    L.append("")
    L.append("第四段：读出来之后（AB8 / AB9）")
    L.append("  锁存      完成位上升沿转移 D_Pos，不要直接读")
    L.append("  类型      工程单位 real / 相对脉冲 DINT")
    L.append("  换算      齿轮比不是 2^20 时，默认公式不成立")
    L.append("")
    L.append("四段是串联的：前一段没通，后一段的现象会看起来像前一段的问题。")
    L.append("典型误判是「读到 0」就去查 ABSPOS 指令写法，而实际卡在第二段没勾选。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "encoder": "绝对值", "enabled": "是",
             "calibrated": "做了", "dostate": "1-0-1", "r2507": "3",
             "dpostake": "完成位上升沿", "measure": "工程单位", "gear": "2^20",
             "p29003": "0", "p29250": "1", "usssync": "是", "baud": "38400",
             "frame": "4PKW0PZD", "verdict": "正常", "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    # ---- 干净行（退 0）
    mk(1)
    mk(2, measure="相对脉冲", verdict="正常")
    mk(3, measure="相对脉冲", gear="2^20")
    mk(4, gear="其它值", measure="相对脉冲")
    mk(5, dostate="没接", r2507="没读")

    # ---- AB1
    mk(6, encoder="增量")
    mk(7, encoder="不是绝对值，是增量")
    # ---- AB2
    mk(8, p29003="其它")
    mk(9, p29003="2")
    # ---- AB3
    mk(10, p29250="其它")
    mk(11, p29250="0")
    # ---- AB4 三种
    mk(12, usssync="否")
    mk(13, baud="其它")
    mk(14, frame="其它")
    mk(15, usssync="否", baud="其它", frame="其它")
    # ---- AB5
    mk(16, enabled="否")
    # ---- AB6
    mk(17, calibrated="没做")
    # ---- AB7 三种
    mk(18, r2507="其它")
    mk(19, dostate="其它")
    mk(20, dostate="其它", r2507="其它")
    # ---- AB8
    mk(21, dpostake="直接读")
    # ---- AB9
    mk(22, gear="其它值", measure="工程单位")
    mk(23, gear="其它值", measure="毫米")

    # ---- AB0 四种（其余在回归里逐项验）
    mk(24, encoder="光电式")
    mk(25, dostate="不好说")
    mk(26, frame="不知道多少")
    mk(27, verdict="看情况")

    # ---- 盲区：逐列不确定
    mk(28, encoder="不确定")
    mk(29, enabled="不确定")
    mk(30, calibrated="不确定")
    mk(31, dostate="不确定")
    mk(32, r2507="没读")
    mk(33, dpostake="不确定")
    mk(34, measure="不确定")
    mk(35, gear="没设")
    mk(36, p29003="没设")
    mk(37, p29250="不确定")
    mk(38, usssync="不确定")
    mk(39, baud="不确定")
    mk(40, frame="不确定")
    mk(41, verdict="不确定")

    # ---- 盲区：矛盾（DO 没接却说 r2507 是多少）
    mk(42, dostate="没接", r2507="3")
    mk(43, dostate="没接", r2507="其它")

    # ---- 钉住不误报：相对脉冲 + 齿轮比没设/其它值都不该报 AB9 误伤
    mk(44, measure="相对脉冲", gear="没设", dostate="没接", r2507="没读")

    return D


def _demo_csv() -> str:
    cols = ["seg", "encoder", "enabled", "calibrated", "dostate", "r2507",
            "dpostake", "measure", "gear", "p29003", "p29250", "usssync",
            "baud", "frame", "verdict", "note"]
    cn = ["段号", "电机编码器类型", "组态启用了从驱动器读绝对位置没有",
          "V90 做过 ABS 校准没有", "DO1/DO2/DO3 状态", "r2507 值",
          "D_Pos 怎么取", "测量系统", "P29247 电子齿轮比", "P29003 控制模式",
          "P29250 绝对位置模式", "USS 地址一致", "USS 波特率", "USS 报文长度",
          "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 读 V90 绝对值编码器数值的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="六件事、四个值、两步与十一条码")
    sub.add_parser("paths", help="这条链的四段与各自卡点")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对绝对值表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "paths":
        print(_paths_text())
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
