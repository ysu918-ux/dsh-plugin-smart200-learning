#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""epos_check.py —— S7-200 SMART EPOS 指令库（SINA_POS）参数核对（纯离线）。

官方来源：《SIMATIC S7-200 SMART EPOS 指令库典型应用》V1.0.0 1/2023
（STEP 7-Micro/WIN SMART V2.7）。文中「官方」均指这一份。

三条运动控制路径的分工（官方原文）：
    运动控制向导 / PLS 指令 —— 针对高速脉冲输出的**开环**运动控制
    EPOS 指令库             —— 针对带 **PN 通信的闭环**运动控制指令库

本工具只核 EPOS 这一条，且**只核参数表**：不读工程、不连设备、不发一帧报文。

子命令：
    map     官方硬数据 + SINA_POS 参数表 + 两张表的字节布局 + EP 系列
    bits    解一个 ConfigEpos 双字（例 0x0103），未定义的位不猜
    demo    打印示例通信表 CSV
    check   核对通信表 CSV

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）
        / 3 输入错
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
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 官方硬数字
SW_MIN = (2, 4)            # 官方：STEP7 Micro/WIN SMART V2.4 以上（或装 V2.4 SINAMIC control 库更新工具）
CPU_FAMILY_MIN = (2, 7)    # 官方：硬件需求 SIMATIC S7-200 SMART V2.7 产品家族
LIB_EPOS_BYTES = 188       # 官方对话框原文：指令库 'SINAMICS Control (v1.1)' 需要 188 个字节的全局 V 存储器
TELEGRAM = 111             # 官方：在驱动侧必须激活基本定位功能，并使用西门子 111 通信报文
TELEGRAM_WORDS = 12        # 官方：库存储区的 VB0~VB23 为 111 报文的 12 个控制字
LIMIT_FW_MIN = (1, 5, 1)   # 官方：V90 固件在 V1.05.01 以上（限位开关接 PLC 时）
VASSIST_MIN = (1, 8)       # 官方：V-ASSISTANT 更新到 V1.08 以上
TRIGGER_CYCLES_MIN = 2     # 官方：间隔推荐大于 2 个通信周期

CTRL_BYTES = 12            # 官方：Control_table 字节偏移 0~11
STAT_BYTES = 8             # 官方：Status_table 字节偏移 0~7
MODE_MIN, MODE_MAX = 1, 8  # 官方：ModePos 1~8，且不能为 0
SEG_NO_MIN, SEG_NO_MAX = 0, 15   # 官方：程序段「转到」范围 0-15
OVERV_MAX = 199            # 官方：OverV 设定速度百分比 0~199%
OVERACC_MAX = 100          # 官方：OverAcc 0~100%
OVERDEC_MAX = 100          # 官方：OverDec 0~100%

MODE_NAMES = {
    1: "相对定位",
    2: "绝对定位",
    3: "设定速度",
    4: "主动回零",
    5: "设置参考点",
    6: "运行程序段",
    7: "速度点动",
    8: "位置点动",
}

# 官方 Control_table 字节 0（位 7 → 位 0，逐行转写）
CTRL_BYTE0 = [
    (7, "保留"), (6, "保留"), (5, "AckError"), (4, "不用"),
    (3, "Jog2"), (2, "Jog1"), (1, "Negative"), (0, "Positive"),
]
# 官方 Status_table 字节 0（位 7 → 位 0）
STAT_BYTE0 = [
    (7, "保留"), (6, "OverRange_Error"), (5, "AxisError"), (4, "AxisWarn"),
    (3, "Lockout"), (2, "AxisRef"), (1, "AxisPosOk"), (0, "AxisEnabled"),
]
# 官方 ConfigEpos 位定义（只列官方给了的；%X4 与 %X5 官方表里没有）
CONFIG_BITS = [
    (0, "OFF2 停止"),
    (1, "OFF3 停止"),
    (2, "激活软件限位"),
    (3, "激活硬件限位"),
    (6, "零点开关信号"),
    (7, "外部程序块切换"),
    (8, "ModePos=2、3 时设定值连续改变（不需要重新触发）"),
]
CONFIG_BIT_MAX = 8
CONFIG_UNDEFINED = (4, 5)

# 官方「运行程序段下不同任务模式」的任务模式表（ModePos=6 时 Position 填段号）
SEG_TASK_MODES = [
    ("定位", "未使用"),
    ("固定挡块", "设置固定停止点的转矩设定值，单位是[0.01 Nm]"),
    ("循环_正向", "未使用"),
    ("循环_负向", "未使用"),
    ("等待", "设置等待时间，单位[ms]"),
    ("转到", "设置下一步的程序步序号，范围是 0-15"),
    ("设置_O", "设置需要置位的 DO 点，0x01=DO1 置位，0x02=DO2 置位，0x03=都置位"),
    ("复位_O", "设置需要复位的 DO 点，0x01=DO1 复位，0x02=DO2 复位，0x03=都复位"),
    ("急动", "激活或禁止急动功能，1=激活，0=禁止；JERK 就是 S 加减速功能"),
]

# SINA_POS 程序块引脚（官方参数表逐行转写）
PINS = [
    ("ModePos", "INT", "运行模式 1=相对定位 2=绝对定位 3=设定速度 4=主动回零 "
                       "5=设置参考点 6=运行程序段 7=速度点动 8=位置点动"),
    ("Position", "DINT", "ModePos=1 或 2 时的位置设定值[LU]；ModePos=6 时的程序段号"),
    ("Velocity", "DINT", "ModePos=1、2、3 时的速度设定值 [1000LU/min]"),
    ("EnableAxis", "BOOL", "伺服运行命令：0=停止 1=启动"),
    ("CancelTraversing", "BOOL", "0=取消当前的运行任务 1=不取消当前的运行任务"),
    ("IntermediateStop", "BOOL", "0=暂停当前运行任务 1=不暂停当前运行任务"),
    ("Execute", "BOOL", "激活请求的模式"),
    ("St_I_add", "DWORD", "PROFINET 通信报文 I 存储区起始地址的指针"),
    ("St_Q_add", "DWORD", "PROFINET 通信报文 Q 存储区起始地址的指针"),
    ("Control_table", "DWORD", "Control_table 起始地址的指针，例如 &VB8000"),
    ("Status_table", "DWORD", "Status_table 起始地址的指针，例如 &VB7500"),
    ("ActVelocity", "DWORD", "实际速度（十六进制的 40000000h 对应 p2000 参数设置的转速）"),
    ("ActPosition", "DWORD", "实际位置[LU]"),
    ("Warn_code", "WORD", "来自 V90 PN 的警告代码信息"),
    ("Fault_code", "WORD", "来自 V90 PN 的故障代码信息"),
    ("Done", "BOOL", "当操作模式为相对运动或绝对运动时达到目标位置"),
]

CHECK_CODES = ("EP0", "EP1", "EP2", "EP3", "EP4", "EP5", "EP6",
               "EP7", "EP8", "EP9", "EP10", "EP11", "EP12")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "name": ("name", "名称", "轴", "轴名", "调用点"),
    "mode_pos": ("mode_pos", "modepos", "模式", "运行模式"),
    "position": ("position", "位置", "位置设定值", "程序段号"),
    "velocity": ("velocity", "速度", "速度设定值"),
    "enable_axis": ("enable_axis", "enableaxis", "伺服使能", "使能"),
    "cancel_trav": ("cancel_trav", "canceltraversing", "取消运行任务"),
    "inter_stop": ("inter_stop", "intermediatestop", "暂停"),
    "execute": ("execute", "触发"),
    "st_i": ("st_i", "st_i_add", "报文i", "报文I区", "i指针"),
    "st_q": ("st_q", "st_q_add", "报文q", "报文Q区", "q指针"),
    "ctrl": ("ctrl", "control_table", "控制表", "controltable"),
    "stat": ("stat", "status_table", "状态表", "statustable"),
    "lib_vb": ("lib_vb", "libvb", "库存储区", "库区"),
    "over_v": ("over_v", "overv", "速度百分比"),
    "over_acc": ("over_acc", "overacc", "加速度百分比"),
    "over_dec": ("over_dec", "overdec", "减速度百分比"),
    "config": ("config", "configepos", "配置字"),
    "sw": ("sw", "软件版本", "软件"),
    "cpu_fw": ("cpu_fw", "cpufw", "cpu家族", "cpu代次",
                "硬件版本", "家族", "产品家族"),
    "telegram": ("telegram", "报文", "报文号", "通信报文"),
    "v90_fw": ("v90_fw", "v90fw", "v90固件", "驱动固件"),
    "vas": ("vas", "v-assistant", "vassistant", "调试软件"),
    "trig_ms": ("trig_ms", "触发间隔", "间隔"),
    "comm_ms": ("comm_ms", "通信周期", "周期"),
    "limit_plc": ("limit_plc", "限位接plc", "限位接PLC", "限位在plc"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    for pre in ("MODEPOS=", "POSITION=", "VELOCITY=", "OVER", "#"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_dword(v) -> int | None:
    """ConfigEpos 这类双字：支持 0x 十六进制、16# 西门子写法、纯十进制。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if s.startswith("16#"):
        try:
            return int(s[3:], 16)
        except ValueError:
            return None
    if s.startswith("0X"):
        try:
            return int(s[2:], 16)
        except ValueError:
            return None
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_bool(v) -> bool | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "true", "1", "√", "有", "on", "接plc", "开", "t"):
        return True
    if s in ("否", "n", "no", "false", "0", "×", "无", "off", "关", "-", "f"):
        return False
    return None


def parse_ptr(v) -> tuple[tuple[str, int] | None, bool]:
    """解析指针。返回 ((区, 字节偏移) 或 None, 是否带 & 前缀)。

    官方注意 3：「一定要按照标准的指针格式填写，如 &VB8000 和 &VB7500，
    错误的格式会导致功能异常」——所以「带不带 &」本身就是要判的东西。
    """
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None, False
    amp = s.startswith("&")
    if amp:
        s = s[1:]
    m = re.fullmatch(r"([IQVMS])([BWD])?(\d+)", s)
    if not m:
        return None, amp
    return (m.group(1), int(m.group(3))), amp


def parse_vb(v) -> int | None:
    """库存储区这类「VB0」写法：去 &、去 VB/VW/VD 前缀，纯数字也认。"""
    s = _s(v).upper().replace(" ", "").lstrip("&")
    if not s:
        return None
    m = re.fullmatch(r"V[BWD]?(\d+)", s)
    if m:
        return int(m.group(1))
    return parse_int(s)


def parse_ver(v) -> tuple[int, ...] | None:
    s = _s(v).upper().replace(" ", "").lstrip("V")
    if not s:
        return None
    if not re.fullmatch(r"\d+(\.\d+)*", s):
        return None
    return tuple(int(x) for x in s.split("."))


def parse_used(text: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for part in re.split(r"[,;；，]", text or ""):
        p = part.strip().upper().replace(" ", "")
        if not p:
            continue
        m = re.fullmatch(r"V?[BWD]?(\d+)\s*[-~到]\s*V?[BWD]?(\d+)", p)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.append((min(a, b), max(a, b)))
        elif re.fullmatch(r"V?[BWD]?(\d+)", p):
            v = int(re.sub(r"[^\d]", "", p))
            out.append((v, v))
    return out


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
    if "mode_pos" not in mapping.values():
        return [], ("表头里至少要有「ModePos」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        ctrl, ctrl_amp = parse_ptr(g.get("ctrl"))
        stat, stat_amp = parse_ptr(g.get("stat"))
        st_i, st_i_amp = parse_ptr(g.get("st_i"))
        st_q, st_q_amp = parse_ptr(g.get("st_q"))
        rows.append({
            "line": i,
            "name": _s(g.get("name")),
            "mode_pos": parse_int(g.get("mode_pos")),
            "mode_raw": _s(g.get("mode_pos")),
            "position": parse_int(g.get("position")),
            "position_raw": _s(g.get("position")),
            "velocity": parse_int(g.get("velocity")),
            "velocity_raw": _s(g.get("velocity")),
            "enable_axis": parse_bool(g.get("enable_axis")),
            "cancel_trav": parse_bool(g.get("cancel_trav")),
            "inter_stop": parse_bool(g.get("inter_stop")),
            "execute": parse_bool(g.get("execute")),
            "st_i": st_i,
            "st_i_amp": st_i_amp,
            "st_i_raw": _s(g.get("st_i")),
            "st_q": st_q,
            "st_q_amp": st_q_amp,
            "st_q_raw": _s(g.get("st_q")),
            "ctrl": ctrl,
            "ctrl_amp": ctrl_amp,
            "ctrl_raw": _s(g.get("ctrl")),
            "stat": stat,
            "stat_amp": stat_amp,
            "stat_raw": _s(g.get("stat")),
            "lib_vb": parse_vb(g.get("lib_vb")),
            "lib_raw": _s(g.get("lib_vb")),
            "over_v": parse_int(g.get("over_v")),
            "over_acc": parse_int(g.get("over_acc")),
            "over_dec": parse_int(g.get("over_dec")),
            "config": parse_dword(g.get("config")),
            "config_raw": _s(g.get("config")),
            "sw": parse_ver(g.get("sw")),
            "sw_raw": _s(g.get("sw")),
            "cpu_fw": parse_ver(g.get("cpu_fw")),
            "cpu_fw_raw": _s(g.get("cpu_fw")),
            "telegram": parse_int(g.get("telegram")),
            "telegram_raw": _s(g.get("telegram")),
            "v90_fw": parse_ver(g.get("v90_fw")),
            "v90_fw_raw": _s(g.get("v90_fw")),
            "vas": parse_ver(g.get("vas")),
            "vas_raw": _s(g.get("vas")),
            "trig_ms": parse_int(g.get("trig_ms")),
            "comm_ms": parse_int(g.get("comm_ms")),
            "limit_plc": parse_bool(g.get("limit_plc")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 位与布局
def bits_of(v: int) -> list[int]:
    return [b for b in range(32) if (v >> b) & 1]


def config_bit_name(b: int) -> str:
    for bit, name in CONFIG_BITS:
        if bit == b:
            return name
    if b in CONFIG_UNDEFINED:
        return "官方表里没有定义"
    return "官方表里没有定义"


def _label(r: dict) -> str:
    if r["name"]:
        return r["name"]
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


# ---------------------------------------------------------------- 检查
def check(rows: list[dict], v_size: int | None = None,
          used: list[tuple[int, int]] | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []
    seen: set[tuple] = set()

    for r in rows:
        w = _label(r)

        # ---- EP0：认不出的东西 ------------------------------------------ #
        if r["mode_pos"] is None:
            _add(findings, "EP0", "ERROR", w,
                 f"ModePos「{r['mode_raw']}」认不出——官方给了 1~8 八个模式，"
                 "填整数")
        if r["ctrl"] is None and r["ctrl_raw"]:
            _add(findings, "EP0", "ERROR", w,
                 f"Control_table「{r['ctrl_raw']}」解析不出指针——"
                 "官方注意 3：「一定要按照标准的指针格式填写，如 &VB8000」")
        if r["stat"] is None and r["stat_raw"]:
            _add(findings, "EP0", "ERROR", w,
                 f"Status_table「{r['stat_raw']}」解析不出指针——"
                 "官方注意 3：「如 &VB7500，错误的格式会导致功能异常」")
        if r["ctrl"] and r["ctrl"][0] != "V":
            _add(findings, "EP0", "ERROR", w,
                 f"Control_table 落在 {r['ctrl'][0]} 区——官方例是 &VB8000，"
                 "控制表在 V 区；落在别的区这一页没有依据")
        if r["stat"] and r["stat"][0] != "V":
            _add(findings, "EP0", "ERROR", w,
                 f"Status_table 落在 {r['stat'][0]} 区——官方例是 &VB7500，"
                 "状态表在 V 区；落在别的区这一页没有依据")
        if r["st_i"] and r["st_i"][0] != "I":
            _add(findings, "EP0", "ERROR", w,
                 f"St_I_add 指向 {r['st_i'][0]} 区——这是「PROFINET 通信报文 I "
                 "存储区起始地址的指针」，必须是 I 区（官方例 &IB128）")
        if r["st_q"] and r["st_q"][0] != "Q":
            _add(findings, "EP0", "ERROR", w,
                 f"St_Q_add 指向 {r['st_q'][0]} 区——这是「PROFINET 通信报文 Q "
                 "存储区起始地址的指针」，必须是 Q 区（官方例 &QB128）")
        if r["st_i"] and not r["st_i_amp"]:
            _add(findings, "EP0", "WARN", w,
                 "St_I_add 没写 & 前缀——官方例是 &IB128，指针必须带 &")
        if r["st_q"] and not r["st_q_amp"]:
            _add(findings, "EP0", "WARN", w,
                 "St_Q_add 没写 & 前缀——官方例是 &QB128，指针必须带 &")
        if r["ctrl"] and not r["ctrl_amp"]:
            _add(findings, "EP0", "WARN", w,
                 "Control_table 没写 & 前缀——官方注意 3：「一定要按照标准的指针"
                 "格式填写，如 &VB8000 和 &VB7500，错误的格式会导致功能异常」")
        if r["stat"] and not r["stat_amp"]:
            _add(findings, "EP0", "WARN", w,
                 "Status_table 没写 & 前缀——官方注意 3：「如 &VB7500，错误的格式"
                 "会导致功能异常」")
        if r["config_raw"] and r["config"] is None:
            _add(findings, "EP0", "ERROR", w,
                 f"ConfigEpos「{r['config_raw']}」解析不出双字——"
                 "写 0x0103 或 16#103 或十进制 259")

        # ---- EP1：ModePos 范围（官方注意 4） ----------------------------- #
        if r["mode_pos"] is not None and not (MODE_MIN <= r["mode_pos"] <= MODE_MAX):
            extra = ("——**ModePos 不能为 0**" if r["mode_pos"] == 0 else "")
            _add(findings, "EP1", "ERROR", w,
                 f"ModePos={r['mode_pos']} 不在 1~8 之间{extra}。"
                 "官方注意 4：「注意 ModePos 不能为 0，可以设置成 1~8 的任意模式，"
                 "**特别是初次上电启动时**」——上电默认值是 0，"
                 "所以「第一次上电轴不动」先查这一格")

        # ---- EP2：ConfigEpos.%X0 / %X1 必须始终为 1（官方注意 2） -------- #
        if r["config"] is not None:
            for bit, nm in ((0, "OFF2 停止"), (1, "OFF3 停止")):
                if not (r["config"] >> bit) & 1:
                    _add(findings, "EP2", "ERROR", w,
                         f"ConfigEpos.%X{bit}（{nm}）没有置 1——官方注意 2："
                         "「无论在哪种 ModePos 之下，ConfigEpos.%X0 和 "
                         "ConfigEpos.%X1 都需要始终为 1」。这两个位是伺服使能的"
                         "前置条件，缺一个轴就不动，而 Error 不报")

        # ---- EP3：ModePos 与 Position / Velocity 的配对 ------------------- #
        m = r["mode_pos"]
        if m in (1, 2):
            if r["position"] is None:
                _add(findings, "EP3", "ERROR", w,
                     f"ModePos={m}（{MODE_NAMES[m]}）没填 Position——"
                     "官方参数表：Position 是「ModePos=1 或 2 时的位置设定值[LU]」")
            if r["velocity"] is None:
                _add(findings, "EP3", "WARN", w,
                     f"ModePos={m}（{MODE_NAMES[m]}）没填 Velocity——"
                     "官方参数表：Velocity 是「ModePos=1、2、3 时的速度设定值」，"
                     "不填等于速度 0")
            elif r["velocity"] == 0:
                _add(findings, "EP3", "WARN", w,
                     f"ModePos={m} 的 Velocity=0——速度设定值为 0，"
                     "定位指令会立刻「到目标」，看不出错但轴不动")
        elif m == 3:
            if r["velocity"] is None:
                _add(findings, "EP3", "ERROR", w,
                     "ModePos=3（设定速度）没填 Velocity——"
                     "这个模式唯一有用的设定值就是速度")
            elif r["velocity"] == 0:
                _add(findings, "EP3", "ERROR", w,
                     "ModePos=3（设定速度）的 Velocity=0——"
                     "速度模式给 0 就是原地不动")
            if r["position"] is not None:
                _add(findings, "EP3", "INFO", w,
                     f"ModePos=3（设定速度）填了 Position={r['position']}——"
                     "官方参数表里 Position 只在 ModePos=1/2（位置设定值）与 "
                     "ModePos=6（程序段号）有意义，这一格会被忽略")
        elif m == 6:
            if r["position"] is None:
                _add(findings, "EP3", "ERROR", w,
                     "ModePos=6（运行程序段）没填 Position——"
                     "这个模式下 Position 是**程序段号**，不是位置")
            elif not (SEG_NO_MIN <= r["position"] <= SEG_NO_MAX):
                _add(findings, "EP3", "ERROR", w,
                     f"ModePos=6 的 Position={r['position']} 不是合法程序段号——"
                     f"官方程序段「转到」范围是 {SEG_NO_MIN}-{SEG_NO_MAX}；"
                     "这一格在模式 6 下是段号、在模式 1/2 下才是位置，"
                     "填错不会报错只会跑错段")
            if r["velocity"] is not None:
                _add(findings, "EP3", "INFO", w,
                     f"ModePos=6（运行程序段）填了 Velocity={r['velocity']}——"
                     "段内的速度在 V-ASSISTANT 的程序段表里配，这一格被忽略")
        elif m in (4, 5):
            for key, nm in (("position", "Position"), ("velocity", "Velocity")):
                if r[key] is not None:
                    _add(findings, "EP3", "INFO", w,
                         f"ModePos={m}（{MODE_NAMES[m]}）填了 {nm}={r[key]}——"
                         "官方参数表里这一格只在 1/2/3/6 有意义，此处被忽略")
        elif m in (7, 8):
            for key, nm in (("position", "Position"), ("velocity", "Velocity")):
                if r[key] is not None:
                    _add(findings, "EP3", "INFO", w,
                         f"ModePos={m}（{MODE_NAMES[m]}）填了 {nm}={r[key]}——"
                         "点动用的是 Control_table 字节 0 的 Jog1/Jog2 位，"
                         "这两格被忽略")

        # ---- EP6：OverV / OverAcc / OverDec 越界 ------------------------- #
        if r["over_v"] is not None and not (0 <= r["over_v"] <= OVERV_MAX):
            _add(findings, "EP6", "ERROR", w,
                 f"OverV={r['over_v']} 越界——官方：Control_table 字节 2~3 的"
                 f"「OverV：设定速度百分比 0~{OVERV_MAX}%」")
        if r["over_acc"] is not None and not (0 <= r["over_acc"] <= OVERACC_MAX):
            _add(findings, "EP6", "ERROR", w,
                 f"OverAcc={r['over_acc']} 越界——官方：字节 4~5 的"
                 f"「OverAcc：ModePos=1、2、3 时的设定加速度百分比 "
                 f"0~{OVERACC_MAX}%」")
        if r["over_dec"] is not None and not (0 <= r["over_dec"] <= OVERDEC_MAX):
            _add(findings, "EP6", "ERROR", w,
                 f"OverDec={r['over_dec']} 越界——官方：字节 6~7 的"
                 f"「OverDec：ModePos=1、2、3 时的设定减速度百分比 "
                 f"0~{OVERDEC_MAX}%」")

        # ---- EP7：%X8 只在模式 2/3 有效 ---------------------------------- #
        if r["config"] is not None and (r["config"] >> 8) & 1:
            if m is not None and m not in (2, 3):
                _add(findings, "EP7", "WARN", w,
                     f"ConfigEpos.%X8 置了 1，但 ModePos={m}"
                     f"（{MODE_NAMES.get(m, '?')}）——官方原文：「该功能仅在模式 2"
                     "（绝对定位）和模式 3（速度模式）下有效」。"
                     "在别的模式下这一位不起作用，改设定值仍然必须重新触发 Execute")

        # ---- EP8：%X7 只在模式 6 有意义 ---------------------------------- #
        if r["config"] is not None and (r["config"] >> 7) & 1:
            if m is not None and m != 6:
                _add(findings, "EP8", "WARN", w,
                     "ConfigEpos.%X7（外部程序块切换）置了 1，但 "
                     f"ModePos={m}（{MODE_NAMES.get(m, '?')}）——"
                     "官方：外部切换信号是报文中 STW1.13 位、对应 "
                     "ConfigEpos.%X7，「当需要在一个程序段的运动过程或者运行结束后"
                     "根据条件执行下个程序段时」才用它。不在模式 6 下没有程序段可切")

        # ---- EP9：限位接 PLC 的三个前提 ---------------------------------- #
        if r["config"] is not None and (r["config"] >> 3) & 1:
            if r["limit_plc"] is False:
                _add(findings, "EP9", "ERROR", w,
                     "ConfigEpos.%X3（激活硬件限位）置了 1，但表里写着限位不接 PLC——"
                     "官方：「在实际和 V90 的应用中，限位开关都接到 V90 上，"
                     "但实际应用中客户有需要把限位接到 PLC 上」。接在 V90 上时"
                     "限位由驱动自己处理，不需要这一位")
            if r["v90_fw"] is not None and r["v90_fw"] < LIMIT_FW_MIN:
                _add(findings, "EP9", "ERROR", w,
                     "限位接 PLC 要求 V90 固件在 V1.05.01 以上，"
                     f"表里是 {r['v90_fw_raw']}——"
                     "官方：「实现上述功能需要 V90 的固件在 V1.05.01 以上，"
                     "可以设置 P29150=4」")
            if r["vas"] is not None and r["vas"] < VASSIST_MIN:
                _add(findings, "EP9", "WARN", w,
                     "限位接 PLC 时调试软件要 V1.08 以上，"
                     f"表里是 {r['vas_raw']}——"
                     "官方：「如果使用 V90 调试软件，需要调试软件 V-ASSISTANT "
                     "更新到 V1.08 以上」")

        # ---- EP10：必须用 111 报文 --------------------------------------- #
        if r["telegram"] is not None and r["telegram"] != TELEGRAM:
            _add(findings, "EP10", "ERROR", w,
                 f"报文号填的是 {r['telegram']}——官方：「EPOS 库中的 SINA_POS "
                 f"功能块可配合 V90 PN 驱动中的基本定位功能使用，在驱动侧必须激活"
                 f"基本定位功能，并使用西门子 {TELEGRAM} 通信报文」。"
                 "报文选错，SINA_POS 读到的状态字与控制字位置全不对")

        # ---- EP11：触发间隔 > 2 个通信周期 ------------------------------- #
        if (r["trig_ms"] is not None and r["comm_ms"] is not None
                and r["comm_ms"] > 0):
            need = r["comm_ms"] * TRIGGER_CYCLES_MIN
            if r["trig_ms"] < need:
                _add(findings, "EP11", "WARN", w,
                     f"触发间隔 {r['trig_ms']} ms，通信周期 {r['comm_ms']} ms——"
                     f"官方注意 5：「要求首先更新 ModePos、Position 和 Velocity "
                     f"等参数，然后触发 Execute，之间间隔推荐大于 "
                     f"{TRIGGER_CYCLES_MIN} 个通信周期，以通信周期 4ms 为例，"
                     f"建议 10ms」。{TRIGGER_CYCLES_MIN} 个周期就是 {need} ms，"
                     "间隔太短会丢设定值，现象是「偶尔跑到上一次的位置」")

        # ---- EP12：版本门槛 ---------------------------------------------- #
        if r["sw"] is not None and r["sw"] < SW_MIN:
            _add(findings, "EP12", "ERROR", w,
                 f"软件 {r['sw_raw']} 低于 V{SW_MIN[0]}.{SW_MIN[1]}——官方：EPOS 库的两种"
                 "安装方法之一就是「安装 STEP7 Micro/WIN V2.4 以上版本软件」，"
                 "另一种是单独装 V2.4 的 SINAMIC control 库更新工具。"
                 "低于 V2.4 又没装更新工具，库文件夹里没有 SINAMICS Control")
        if r["cpu_fw"] is not None and r["cpu_fw"] < CPU_FAMILY_MIN:
            _add(findings, "EP12", "WARN", w,
                 f"CPU 家族填的是 {r['cpu_fw_raw']}，官方这一篇的硬件需求是 "
                 f"「SIMATIC S7-200 SMART V{CPU_FAMILY_MIN[0]}."
                 f"{CPU_FAMILY_MIN[1]} 产品家族」——低于这个代次本包不判，"
                 "要按你手上那台的手册核")

        # ---- EP5：两张表互相重叠 ----------------------------------------- #
        # 下面的库区与两张表检查都按**地址**去重：同一段库区 / 同一张表被多行
        # 引用时只报一次，否则一张表里十行同址会把输出刷满。
        if r["ctrl"] and r["stat"]:
            c0, c1 = r["ctrl"][1], r["ctrl"][1] + CTRL_BYTES - 1
            s0, s1 = r["stat"][1], r["stat"][1] + STAT_BYTES - 1
            if c0 <= s1 and s0 <= c1 and ("ov", c0, s0) not in seen:
                seen.add(("ov", c0, s0))
                _add(findings, "EP5", "ERROR", f"表 VB{c0} / VB{s0}",
                     f"Control_table（VB{c0}~VB{c1}，{CTRL_BYTES} 字节）与 "
                     f"Status_table（VB{s0}~VB{s1}，{STAT_BYTES} 字节）重叠——"
                     "一个是你写进去的控制字，一个是驱动回给你的状态字，"
                     "叠在一起就是自己把自己的状态盖掉")

        for key, nm, n in (("ctrl", "Control_table", CTRL_BYTES),
                           ("stat", "Status_table", STAT_BYTES)):
            if r[key] and v_size is not None:
                end = r[key][1] + n - 1
                if end >= v_size and (key + "_size", r[key][1]) not in seen:
                    seen.add((key + "_size", r[key][1]))
                    _add(findings, "EP5", "ERROR", f"{nm} VB{r[key][1]}",
                         f"{nm} 从 VB{r[key][1]} 起占 {n} 字节，要到 VB{end}，"
                         f"而 V 区只有 {v_size} 字节（VB0~VB{v_size - 1}）")

        # ---- EP4：库存储区 ----------------------------------------------- #
        if r["lib_vb"] is not None:
            l0 = r["lib_vb"]
            l1 = l0 + LIB_EPOS_BYTES - 1
            if (v_size is not None and l1 >= v_size
                    and ("lib_size", l0) not in seen):
                seen.add(("lib_size", l0))
                _add(findings, "EP4", "ERROR", f"库区 VB{l0}",
                     f"库存储区从 VB{l0} 起要占 {LIB_EPOS_BYTES} 字节"
                     f"（VB{l0}~VB{l1}），而 V 区只有 {v_size} 字节"
                     f"（VB0~VB{v_size - 1}）——官方对话框原文：「指令库 "
                     f"'SINAMICS Control (v1.1)' 需要 {LIB_EPOS_BYTES} 个字节的"
                     "全局 V 存储器」")
            for u0, u1 in used:
                key = ("lib_used", l0, u0, u1)
                if l0 <= u1 and u0 <= l1 and key not in seen:
                    seen.add(key)
                    _add(findings, "EP4", "ERROR", f"库区 VB{l0}",
                         f"库存储区 VB{l0}~VB{l1} 落在程序已占用的 "
                         f"VB{u0}~VB{u1} 里——官方注意 1：「SINA_POS 指令使用时"
                         "需注意库存储区地址分配，**程序中其他地方不能占用**」")
            for key, nm, n in (("ctrl", "Control_table", CTRL_BYTES),
                               ("stat", "Status_table", STAT_BYTES)):
                if r[key]:
                    t0, t1 = r[key][1], r[key][1] + n - 1
                    tag = (key + "_lib", t0, l0)
                    if l0 <= t1 and t0 <= l1 and tag not in seen:
                        seen.add(tag)
                        _add(findings, "EP5", "ERROR", f"{nm} VB{t0}",
                             f"{nm} VB{t0}~VB{t1} 压在库存储区 VB{l0}~VB{l1} 里——"
                             "官方注意 1 只对库存储区写了「程序中其他地方不能占用」，"
                             "Control_table / Status_table 落在库区里会被库覆盖"
                             "（这一条是按同一原则推的，标 inferred）")

    # ---- 盲区 ----------------------------------------------------------- #
    if not any(r["lib_vb"] is not None for r in rows):
        blind.append(f"表里没有库存储区——{LIB_EPOS_BYTES} 字节的库区要手动分配，"
                     "没有起始地址就判不了 EP4 / EP5")
    if not any(r["config"] is not None for r in rows):
        blind.append("表里没有 ConfigEpos——判不了 EP2（%X0/%X1 必须始终为 1）、"
                     "EP7（%X8 只在模式 2/3）、EP8（%X7 只在模式 6）、"
                     "EP9（激活硬件限位）")
    if not any(r["ctrl"] is not None or r["stat"] is not None for r in rows):
        blind.append("表里没有 Control_table 或 Status_table——两张表的"
                     f"重叠（{CTRL_BYTES} 与 {STAT_BYTES} 字节）与越界都判不了（EP5）")
    if not any(r["over_v"] is not None or r["over_acc"] is not None
               or r["over_dec"] is not None for r in rows):
        blind.append("表里没有 OverV / OverAcc / OverDec——判不了 EP6")
    if not any(r["telegram"] is not None for r in rows):
        blind.append(f"表里没有报文号——官方要求必须用 {TELEGRAM} 通信报文，"
                     "没填就判不了 EP10")
    if not any(r["trig_ms"] is not None and r["comm_ms"] is not None
               for r in rows):
        blind.append("表里没有触发间隔或通信周期——判不了 EP11"
                     f"（官方：间隔推荐大于 {TRIGGER_CYCLES_MIN} 个通信周期）")
    if not any(r["sw"] is not None for r in rows):
        blind.append(f"表里没有软件版本——V{SW_MIN[0]}.{SW_MIN[1]} 是 EPOS 库的"
                     "安装门槛，没填就判不了 EP12 的软件那一半")
    if not any(r["v90_fw"] is not None for r in rows):
        blind.append("表里没有 V90 固件版本——限位接 PLC 要求 V1.05.01 以上，"
                     "没填就判不了 EP9 的固件那一条")
    if v_size is None and any(r["lib_vb"] is not None or r["ctrl"] is not None
                              or r["stat"] is not None for r in rows):
        blind.append("没给 V 区大小——库存储区 188 字节、Control_table 12 字节、"
                     "Status_table 8 字节会不会超出 V 区判不了（EP4 / EP5）")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对参数表，不读工程文件、不连设备、不发一帧报文",
    "三条运动控制路径分工：运动控制向导与 PLS 是开环脉冲，EPOS 指令库是带 PN 通信的闭环",
    f"指令库 'SINAMICS Control (v1.1)' 占 {LIB_EPOS_BYTES} 字节全局 V 存储器，"
    "官方对话框原文，不能与程序中其他地方重叠",
    "ConfigEpos 的 %X4 与 %X5 官方表里没有定义，本包不猜它们是什么",
    "Status_table 字节 1 官方只写「Error ID5：识别错误类型」，没有码表，本包不内置",
    "Warn_code 与 Fault_code 是 V90 PN 的代码，官方这一页没有码表，本包不内置",
    "Control_table 字节 0 的 bit6/bit7 与整个字节 1 官方标「保留」",
    "官方例程「仅作为简单功能讲解，不能直接用于实际项目」——本工具也不替它保证",
    "VB0~VB23 是 111 报文 12 个控制字这一段来自「限位开关」那一节的例程，"
    "不是所有组态都相同",
    "V2.4 是软件版本门槛，V2.7 是官方这一篇的硬件家族，两者不是一回事",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"EPOS 参数核对 —— {len(rows)} 条", "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        m = r["mode_pos"]
        mtext = f"{m} {MODE_NAMES.get(m, '?')}" if m is not None else "?"
        tail = f"ModePos={_pad(mtext, 14)}"
        tail += f"  Position={r['position'] if r['position'] is not None else '-'}"
        tail += f"  Velocity={r['velocity'] if r['velocity'] is not None else '-'}"
        if r["ctrl"]:
            tail += f"  Ctrl=&VB{r['ctrl'][1]}"
        if r["lib_vb"] is not None:
            tail += f"  Lib=VB{r['lib_vb']}"
        lines.append(f"  {_pad(_label(r), 16)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 20)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（**不是通过**）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_bits(config: int | None) -> str:
    L = ["ConfigEpos 位解码", "=" * 56, ""]
    if config is None:
        L.append("  没给值——用 --config 0x0103 这种写法")
        return "\n".join(L)
    L.append(f"  值      0x{config:08X}（十进制 {config}）")
    L.append("")
    L.append(f"  {_pad('位', 8)}{_pad('V 地址示例', 16)}功能")
    base = 8008
    for b in bits_of(config):
        byte_off = base + b // 8
        bit_no = b % 8
        L.append(f"  {_pad('%X' + str(b), 8)}"
                 f"{_pad(f'VB{byte_off}.{bit_no}', 16)}{config_bit_name(b)}")
    zero = [b for b in range(CONFIG_BIT_MAX + 1) if not (config >> b) & 1]
    if zero:
        L.append("")
        L.append("  没有置 1 的位：" + "、".join(f"%X{b}" for b in zero))
        for need in (0, 1):
            if need in zero:
                L.append(f"  ** %X{need} 必须始终为 1（官方注意 2）**")
    L.append("")
    L.append("  官方表里只定义了 %X0/%X1/%X2/%X3/%X6/%X7/%X8；"
             "%X4 与 %X5 官方表里没有定义，本包不猜。")
    return "\n".join(L)


def render_map() -> str:
    L = ["S7-200 SMART EPOS 指令库 —— 官方硬数据与 EP 系列", "=" * 56, "",
         "一、三条运动控制路径（官方原文）", ""]
    L += ["  运动控制向导      开环，走高速脉冲输出",
          "  PLS 指令          开环，走高速脉冲输出",
          "  EPOS 指令库       闭环，走 PROFINET（V90 PN）",
          "",
          "  官方：「其中前两种是针对高速脉冲输出的开环运动控制，最后一种是针对",
          "  带 PN 通信的闭环运动控制指令库。」", ""]

    L += ["二、官方硬数据", ""]
    for label, val in (
        ("软件门槛", f"STEP7 Micro/WIN SMART V{SW_MIN[0]}.{SW_MIN[1]} 以上"),
        ("CPU 家族", f"SIMATIC S7-200 SMART V{CPU_FAMILY_MIN[0]}."
                     f"{CPU_FAMILY_MIN[1]} 产品家族"),
        ("库名与版本", "SINAMICS Control (v1.1)"),
        ("库占 V 存储器", f"{LIB_EPOS_BYTES} 字节（全局）"),
        ("通信报文", f"西门子 {TELEGRAM} 通信报文（必须）"),
        ("报文控制字", f"VB0~VB{TELEGRAM_WORDS * 2 - 1} 为 {TELEGRAM} 报文的 "
                       f"{TELEGRAM_WORDS} 个控制字"),
        ("Control_table", f"{CTRL_BYTES} 字节（偏移 0~{CTRL_BYTES - 1}）"),
        ("Status_table", f"{STAT_BYTES} 字节（偏移 0~{STAT_BYTES - 1}）"),
        ("ModePos", f"{MODE_MIN}~{MODE_MAX}，**不能为 0**"),
        ("程序段号", f"{SEG_NO_MIN}~{SEG_NO_MAX}"),
        ("OverV", f"0~{OVERV_MAX}%"),
        ("OverAcc / OverDec", f"0~{OVERACC_MAX}%"),
        ("触发间隔", f"> {TRIGGER_CYCLES_MIN} 个通信周期（4ms 周期 → 建议 10ms）"),
        ("限位接 PLC", "V90 固件 V1.05.01 以上 + P29150=4"),
        ("调试软件", "V-ASSISTANT V1.08 以上（限位接 PLC 时）"),
    ):
        L.append(f"  {_pad(label, 18)}{val}")
    L.append("")

    L += ["三、SINA_POS 程序块引脚（16 个）", ""]
    for name, typ, desc in PINS:
        L.append(f"  {_pad(name, 18)}{_pad(typ, 8)}{desc}")
    L.append("")

    L += ["四、Control_table 布局（12 字节）", "",
          f"  {_pad('字节', 6)}{_pad('内容', 12)}说明"]
    for b, nm in ((0, "控制位"), (1, "保留"),
                  ("2~3", "OverV"), ("4~5", "OverAcc"),
                  ("6~7", "OverDec"), ("8~11", "ConfigEpos")):
        desc = {
            0: "位 7/6 保留、位 5 AckError、位 4 不用、位 3 Jog2、位 2 Jog1、"
               "位 1 Negative、位 0 Positive",
            1: "官方标「保留」",
            "2~3": f"设定速度百分比 0~{OVERV_MAX}%",
            "4~5": f"ModePos=1、2、3 时的设定加速度百分比 0~{OVERACC_MAX}%",
            "6~7": f"ModePos=1、2、3 时的设定减速度百分比 0~{OVERDEC_MAX}%",
            "8~11": "ConfigEpos 双字，位定义见下",
        }[b]
        L.append(f"  {_pad(str(b), 6)}{_pad(nm, 12)}{desc}")
    L.append("")
    L.append("  ConfigEpos 位定义（官方只给了这七个）：")
    for bit, nm in CONFIG_BITS:
        L.append(f"    %X{bit}  {nm}")
    L.append("  %X4 与 %X5 官方表里没有定义，本包不猜。")
    L.append("")

    L += ["五、Status_table 布局（8 字节）", ""]
    L.append(f"  {_pad('字节', 6)}{_pad('内容', 14)}说明")
    L.append(f"  {_pad('0', 6)}{_pad('状态位', 14)}"
             + "、".join(f"位{b}={nm}" for b, nm in reversed(STAT_BYTE0)))
    L.append(f"  {_pad('1', 6)}{_pad('Error ID5', 14)}识别错误类型（官方无码表）")
    L.append(f"  {_pad('2~3', 6)}{_pad('Actmode', 14)}当前激活的运行模式")
    L.append(f"  {_pad('4~5', 6)}{_pad('POS ZSW1', 14)}POS ZSW1 状态字 1")
    L.append(f"  {_pad('6~7', 6)}{_pad('POS ZSW2', 14)}POS ZSW2 状态字 1")
    L.append("")

    L += ["六、运行程序段的任务模式（ModePos=6）", "",
          f"  {_pad('任务模式', 14)}Parameter 含义"]
    for nm, desc in SEG_TASK_MODES:
        L.append(f"  {_pad(nm, 14)}{desc}")
    L.append("")

    L += ["七、EP 系列（本工具查的 13 条）", ""]
    for code, desc in (
        ("EP0", "ModePos / 指针 / 报文号 / ConfigEpos 认不出，或指针落错区、少 &"),
        ("EP1", "ModePos 不在 1~8（含 =0，官方注意 4 点名「初次上电」）"),
        ("EP2", "ConfigEpos.%X0 或 %X1 没有始终为 1（官方注意 2）"),
        ("EP3", "ModePos 与 Position / Velocity 的配对（模式 6 的 Position 是段号）"),
        ("EP4", f"库存储区不足 {LIB_EPOS_BYTES} 字节，或与程序已占用 V 区重叠"),
        ("EP5", "Control_table / Status_table 互相重叠、压在库区里、或超出 V 区"),
        ("EP6", f"OverV / OverAcc / OverDec 越界（{OVERV_MAX}% 与 {OVERACC_MAX}%）"),
        ("EP7", "ConfigEpos.%X8 置了但 ModePos 不是 2/3"),
        ("EP8", "ConfigEpos.%X7 置了但 ModePos 不是 6"),
        ("EP9", "限位接 PLC 的三个前提（V90 固件 / V-ASSISTANT / 是否真接 PLC）"),
        ("EP10", f"报文号不是 {TELEGRAM}"),
        ("EP11", f"触发间隔不足 {TRIGGER_CYCLES_MIN} 个通信周期"),
        ("EP12", f"软件低于 V{SW_MIN[0]}.{SW_MIN[1]}，或 CPU 家族低于 "
                 f"V{CPU_FAMILY_MIN[0]}.{CPU_FAMILY_MIN[1]}"),
    ):
        L.append(f"  {code:>4}  {desc}")
    L.append("")

    L += ["八、来源分级", "",
          "  official   V2.4 软件门槛 / V2.7 产品家族 / 188 字节库 / 111 报文 /",
          "             12 字节 Control_table 与 8 字节 Status_table 的字段与字节数 /",
          "             16 个引脚与类型 / ModePos 1~8 / 段号 0~15 / OverV 199% 与",
          "             OverAcc、OverDec 100% / V90 固件 V1.05.01 与 P29150=4 /",
          "             V-ASSISTANT V1.08 / 「间隔推荐大于 2 个通信周期」/",
          "             「ConfigEpos.%X0 和 %X1 都需要始终为 1」/「ModePos 不能为 0」",
          "  inferred   「Control_table / Status_table 不能压在库存储区里」——",
          "             官方注意 1 只对库存储区写了「程序中其他地方不能占用」，",
          "             这一条按同一原则推；%X4 与 %X5 的含义不推",
          "  observed   无（本工具不读工程、不连设备、不发一帧报文）", ""]

    L += ["九、盲区（不判的部分）", "",
          "  · Error ID5（Status_table 字节 1）官方只写「识别错误类型」，没有码表",
          "  · Warn_code 与 Fault_code 是 V90 PN 的代码，官方这一页没有码表",
          "  · ConfigEpos 的 %X4 与 %X5 官方表里没有定义",
          "  · Control_table 字节 0 的 bit6/bit7 与字节 1 官方标「保留」",
          "  · 点动用的是 Jog1/Jog2 位，本工具不收这两列",
          "  · 表里看不到程序是否真的调用了 SINA_POS，也看不到触发时序",
          "  · 官方例程「不能直接用于实际项目」，本包不替它保证", ""]

    L += ["十、工具分工", "",
          f"  {_pad('epos_check.py', 24)}EPOS 指令库（闭环 PN）的参数与两张表（本篇）",
          f"  {_pad('motion_check.py', 24)}运动控制向导（开环脉冲）的组态与错误代码",
          f"  {_pad('pto_check.py', 24)}PLS / PTO / PWM 的脉冲输出组态",
          f"  {_pad('g2_motion_res_check.py', 24)}G2 运动控制资源预算",
          f"  {_pad('vspace_check.py', 24)}V 区大小与占用总账（--v-size 从那里取）",
          f"  {_pad('profinet_map.py', 24)}PROFINET 站身份与设备名", ""]
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_COLS = ["名称", "ModePos", "Position", "Velocity", "EnableAxis",
              "CancelTraversing", "IntermediateStop", "Execute",
              "St_I_add", "St_Q_add", "Control_table", "Status_table",
              "库存储区", "OverV", "OverAcc", "OverDec", "ConfigEpos",
              "软件版本", "CPU家族", "报文", "V90固件", "V-ASSISTANT",
              "触发间隔", "通信周期", "限位接PLC"]
# 覆盖 EP0~EP12（EP4 要 --v-size 或 --used、EP5 要 v-size 才全出）
_DEMO_ROWS = [
    # 0 完全正常：模式 2 绝对定位，%X0/%X1 置 1（0x0103 = X0+X1+X8）
    ["轴1", "2", "100000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 1 ModePos=0（EP1）
    ["上电默认", "0", "0", "0", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 2 模式 6 段号越界（EP3）
    ["跑段越界", "6", "20", "", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 3 ConfigEpos 缺 %X1（EP2）
    ["缺 OFF3", "2", "100000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0101", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 4 OverV 越界（EP6）
    ["超速比", "3", "", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "250", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 5 %X8 用在模式 1（EP7）
    ["连续改错模式", "1", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 6 %X7 用在模式 2（EP8）
    ["外部切换错模式", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0183", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 7 限位接 PLC 但固件不够（EP9）
    ["限位老固件", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#010B", "V2.7", "V2.7", "111", "V1.03.00",
     "V1.06", "10", "4", "是"],
    # 8 报文不是 111（EP10）
    ["报文选错", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "1", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 9 触发间隔不足（EP11）
    ["触发太快", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "4", "4", "否"],
    # 10 软件版本低（EP12）
    ["老软件", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.3", "V2.3", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 11 两张表重叠（EP5）
    ["表重叠", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB8006", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 12 指针少 & 且落错区（EP0）
    ["指针乱写", "2", "5000", "1000", "是", "是", "是", "是",
     "IB128", "QB128", "VB8000", "QB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 13 模式 1 缺 Position（EP3）
    ["缺位置", "1", "", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB0",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
    # 14 库存储区与程序占用重叠（EP4，要 --used）
    ["库区被占", "2", "5000", "1000", "是", "是", "是", "是",
     "&IB128", "&QB128", "&VB8000", "&VB7500", "VB100",
     "100", "100", "100", "16#0103", "V2.7", "V2.7", "111", "V1.05.01",
     "V1.08", "10", "4", "否"],
]

DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EPOS 指令库参数核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例通信表 CSV")
    sub.add_parser("map", help="打印官方硬数据、引脚、两张表布局与 EP 系列")

    b = sub.add_parser("bits", help="解一个 ConfigEpos 双字")
    b.add_argument("--config", default="", help="0x0103 或 16#103 或十进制")

    k = sub.add_parser("check", help="核对通信表 CSV")
    k.add_argument("path", help="通信表 CSV")
    k.add_argument("--v-size", default="", help="V 区字节数，如 8192 或 8KB")
    k.add_argument("--used", default="", help='程序已占用的 V 区，如 "VB100-200"')
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "bits":
        print(render_bits(parse_dword(args.config) if args.config else None))
        return 0

    v_size = None
    if args.v_size:
        s = args.v_size.strip().upper().replace(" ", "")
        m = re.fullmatch(r"(\d+)\s*(KB|K)?", s)
        if not m:
            print(f"错误：--v-size「{args.v_size}」解析不出字节数，写成 8192 或 8KB",
                  file=sys.stderr)
            return 3
        v_size = int(m.group(1)) * (1024 if m.group(2) else 1)

    used = parse_used(args.used)
    if args.used and not used:
        print(f"错误：--used「{args.used}」解析不出区间，写成 VB0-200 这种形式",
              file=sys.stderr)
        return 3

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows, v_size, used)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
            "v_size": v_size,
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows))
        if args.map:
            print()
            print(render_map())

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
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
