#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pto_stop_hold_check.py — PTO 轴的停止、再启动与断电保持位置核对（离线只读）。

一句话：脉冲轴现场最常问的三件事是连在一起的——「急停停不住」「停了起不来」
「断电后位置归零」。三件事各有一页官方正文，而且每一页都给了可以拿来对账的
硬规则，不是操作演示。

> 「使用 S7-200 SMART 创建运动控制向导， 可启用 STP 定位，立即停止脉冲串输出。」

> 「为最快响应 STP 输入信号，立即停止脉冲串输出，应注意在系统块里修改STP 信号
> （例如 I0.2）的输入滤波时间为最小值 0.2 μs。」

> 「为了确保新的滤波时间立即生效，必须关闭 CPU 电源后再开启。」

> 「V2.2固件的CPU PTO停止后可以立即再次启动，不需要有上一个有效脉冲的周期时间延迟。」

> 「由于在 PTO 操作正在产生脉冲时被禁止，再次执行 PLS 指令之前必须要有时间延迟，
> 并要确保其等于上一个有效脉冲的最大周期时间。」

> 「如果在 PTO 操作正在产生脉冲时被禁止，该脉冲将内在地完成其整个周期时间，不会
> 出现在输出端。」

> 「若在脉冲内在完成之前设置使能位并执行 PLS 指令，将导致非致命错误以及指令被忽略。」

> 「S7-200 SMART 断电重启后由于初始化指令的执行，当前位置会复位为0。」

包内 `pto-check.md` 讲的是脉冲输出组态（通道、输出点、频率上限、控制字节、事件号），
`motion-check.md` 讲运动控制向导的轴参数，这一篇只讲**停下来之后**：停得下来吗、
停完能不能马上再走、断电了位置还在不在。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `pto_check.py` | 脉冲输出组态（P0–P15：输出点、通道数、频率上限、控制字节位、事件号） | 不管停止路径与再启动时序 |
| `motion_check.py` | 运动控制向导里的轴参数与指令参数 | 不管 STP 滤波与版本门槛 |
| `clear_check.py` / `store_check.py` | 清除存储区与断电保持区的范围 | 不管「位置值要不要保住」这件事 |
| `g2_stop_check.py` | G2 的 MC_Stop / MC_Halt 与超驰 | 那是 G2 的指令层，与 PLS/STP 不是一套 |

官方页（西门子下载中心，三篇都是 2024-01-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| PTO如何立即停止发送脉冲 | materialaggregation_3393 | STP 定位与 PLS 禁止两条路、滤波 0.2 μs、四条硬规则 |
| PTO立即停止后如何快速再次启动 | materialaggregation_3392 | V2.2 与 V2.1 的版本门槛、Tdelay = 1/Fmax、两种延迟做法、STP 复位 |
| CPU断电重启后保持运动控制当前位置值 | materialaggregation_3396 | 两个断电保持区、第一扫描周期传送、初始化 DONE 位触发装载 |

用法
----
    python pto_stop_hold_check.py map
    python pto_stop_hold_check.py paths
    python pto_stop_hold_check.py demo
    python pto_stop_hold_check.py check 停止保持表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、固件或期望停止或停止方式或 STP
响应或滤波或断电或间隔或延迟做法或期望保持或保持区数量或是否在范围或首周期或装载
或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, CPU 固件版本, 期望停止效果, 实际停止方式,
    STP 响应设成立即停止没有, STP 输入滤波时间,
    改滤波后断过电没有, 停止到再启动的间隔, 再启动的延迟做法,
    期望断电后保持位置, 设了几个断电保持区,
    保持区在系统块保持范围内, 第一扫描周期传了当前位置没有,
    装载用什么触发, 结论, 备注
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
# official 3392：V2.2 固件的 CPU 停止后可立即再启动；V2.1 必须等一个周期
FWS = ("V2.1 及更早", "V2.2 及以后", "不确定")
FW_NEEDS_DELAY = "V2.1 及更早"

WANT_STOPS = ("立即停止", "减速停止", "不关心", "不确定")

# official 3393：两条路——STP 定位、PLS 禁止 PTO
STOP_WAYS = ("STP 定位", "PLS 禁止 PTO", "没配", "不确定")

# official 3393：「启用 I0.2 作为 STP 信号，选择响应为『立即停止』」
# 其他响应值这一页没有列全，所以这一列只记「有没有设成立即停止」，不记具体名字
STP_RESPONSES = ("是", "否", "不适用", "不确定")

# official 3393：「修改STP 信号（例如 I0.2）的输入滤波时间为最小值 0.2 μs」
FILTERS = ("0.2 微秒", "其它值", "没改", "不适用", "不确定")
MIN_FILTER_US = 0.2
# official 3393：「可能不会检测到持续时间少于 12.8 ms 的短『0』脉冲事件」
FILTER_SETTLE_MS = 12.8

POWERCYCLES = ("断过", "没断", "不适用", "不确定")

# official 3392：Tdelay = 1 / Fmax，必须等于上一个有效脉冲的最大周期时间
GAPS = ("立即", "够一个周期", "不到一个周期", "不适用", "不确定")

# official 3392：两种延迟做法——定时中断（SMB34 = Tdelay）、
# PTO 空闲位（SM66.7 / SM77.7 / SM566.7）加程序执行错误位 SM4.3 与 16#05
DELAY_METHODS = ("定时中断", "空闲位法", "没用", "不适用", "不确定")
ERROR_CODE_NONFATAL = "16#05"

WANT_HOLDS = ("要", "不要", "不确定")

# official 3396：第 1 步「设置两个个断电保持区域：VD1000、VD1004」
ZONES = ("两个", "一个", "没设", "不适用", "不确定")

IN_RANGES = ("是", "否", "不适用", "不确定")
FIRST_SCANS = ("有", "没", "不适用", "不确定")

# official 3396：第 3 步「用初始化指令『AXIS0_CTRL』的DONE位来触发修改位置指令」
LOADS = ("初始化 DONE", "上电就装", "不适用", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"PH{i}" for i in range(11))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
# 改了滤波却没断电：断电重启一次就生效，属调试期的一次性动作，不是设计错
SEVERITY["PH4"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PH0": "认不出与填错（固件、期望停止、停止方式、STP 响应、滤波、断电、间隔、"
           "延迟做法、期望保持、保持区数量、是否在范围、首周期、装载、结论）",
    "PH1": "期望立即停止，但停止方式没配（官方只有 STP 定位与 PLS 禁止 PTO 两条路）",
    "PH2": "期望立即停止，STP 信号响应却没设成「立即停止」",
    "PH3": "要立即停，STP 输入滤波时间却没改成最小值 0.2 μs",
    "PH4": "改了滤波时间却没断电重启（新滤波要重新上电才生效）",
    "PH5": "固件 V2.1 及更早，却停止后立即再启动（必须先等一个周期）",
    "PH6": "固件 V2.1 及更早，再启动前等的时间不到一个周期（Tdelay = 1/Fmax）",
    "PH7": "期望断电后保持位置，但断电保持区没设或只设了一个（官方三步要两个）",
    "PH8": "断电保持区不在系统块设的保持范围内（断电照样丢）",
    "PH9": "第一扫描周期没把当前位置传到保持区（断电后当前位置已是 0）",
    "PH10": "装载位置没用初始化指令的 DONE 位触发（装进去的还是初始化后的 0）",
}

BOUNDARY = [
    "只判这一行填的配置与期待自不自洽，不读工程、不连设备、不改组态",
    "脉冲输出组态本身（通道、输出点 Q0.0/Q0.1/Q0.3、频率上限、控制字节位、事件号）"
    "归 pto_check.py 的 P 系列，这一篇不重复判",
    "运动控制向导里的轴参数（脉冲数、加减速时间、软限位、回原点方式）归 "
    "motion_check.py，这一篇不重复判",
    "断电保持区的地址与长度归 store_check.py 与 clear_check.py 的范围判据，"
    "这一篇只判「位置值有没有走那三步」",
    "立即停止的实际响应时间取决于当时的 PTO 频率与输入滤波，要示波器量，离线判不了",
    "官方提到 LBL 跳转次数多、PTO 频率低时可能造成 CPU 看门狗超时，这要在线看 "
    "CPU 信息才看得见，不判",
    "断电后位置能保持多久取决于超级电容或电池板与保持区大小，官方这一页没给数值，不判",
    "官方 3396 的例程条件写「STEP 7-Micro/WIN SMART V2.3」「SMART CPU固件版本:V2.3"
    "（其他版本亦可）」，所以它不构成版本门槛；V2.2 那条门槛来自 3392，两篇不是一回事",
    "官方 3396 第 1 步写「设置两个个断电保持区域：VD1000、VD1004」，第 2 步说传送到 "
    "VD1004，第 3 步说把 VD1000 装载到 VD200，前后不是同一个地址；本篇按「两个不同的区」"
    "判，不替原文统一哪个是哪个",
    "三篇正文里的图片（接线图、程序截图、非致命错误界面）读不到，引脚号与网络号不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "fw": ("fw", "CPU 固件版本", "固件版本", "固件", "CPU固件", "CPU 版本"),
    "wantstop": ("wantstop", "期望停止效果", "期望停止", "要立即停吗", "停止期望",
                 "停机要求"),
    "stopway": ("stopway", "实际停止方式", "停止方式", "怎么停",
                "立即停止用的哪条路", "停机方式"),
    "stpresp": ("stpresp", "STP 响应设成立即停止没有", "STP 响应", "STP信号响应",
                "STP 响应是立即停止吗", "STP响应设置"),
    "filter": ("filter", "STP 输入滤波时间", "滤波时间", "输入滤波",
               "STP 输入滤波", "滤波"),
    "powercycle": ("powercycle", "改滤波后断过电没有", "断过电吗",
                   "断电重启过没有", "改完滤波断电了吗"),
    "gap": ("gap", "停止到再启动的间隔", "再启动间隔", "停完多久再启动",
            "两次启动之间的间隔", "间隔"),
    "delaymethod": ("delaymethod", "再启动的延迟做法", "延迟做法", "怎么等",
                    "延迟怎么实现"),
    "wanthold": ("wanthold", "期望断电后保持位置", "期望保持位置", "位置保持",
                 "断电后位置要保持吗", "位置保持要求"),
    "zones": ("zones", "设了几个断电保持区", "保持区数量", "断电保持区",
              "设了几个保持区"),
    "inrange": ("inrange", "保持区在系统块保持范围内", "在保持范围内吗",
                "保持区在范围内", "保持区是否在保持范围"),
    "firstscan": ("firstscan", "第一扫描周期传了当前位置没有", "首周期传了吗",
                  "第一个扫描周期", "首扫描周期"),
    "load": ("load", "装载用什么触发", "装载触发", "怎么装回当前位置",
             "装回当前位置用什么触发"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

_COUNT_SUFFIX = "台路个条组套回数轴设备伺服"


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚")


def _na(u: str) -> bool:
    return "不适用" in u or "无关" in u or "跳过" in u


def parse_fw(text: str | None) -> tuple[str | None, str | None]:
    """官方 3392 的分界是 V2.2：V2.2 起停止后可立即再启动。"""
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    m = re.search(r"2\.(\d+)", u)
    if m:
        return ("V2.2 及以后" if int(m.group(1)) >= 2 else "V2.1 及更早"), None
    if re.search(r"3\.\d+", u):
        # V3.x 是 G2 的固件，比 V2.2 新，同样不需要那个延迟
        return "V2.2 及以后", None
    return None, (f"固件版本「{s}」认不出——只认 V2.1 及更早 / V2.2 及以后 / "
                  "不确定")


def parse_wantstop(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不关心" in u or "无所谓" in u or "都行" in u or "不重要" in u:
        return "不关心", None
    # 否定先判：「不立即」里含着「立即」
    if "不立即" in u or "不是立即" in u or "无需立即" in u:
        return "减速停止", None
    if "不减速" in u or "无需减速" in u:
        return "立即停止", None
    if "减速" in u:
        return "减速停止", None
    if "立即" in u or "马上" in u:
        return "立即停止", None
    return None, (f"期望停止效果「{s}」认不出——只认 立即停止 / 减速停止 / "
                  "不关心 / 不确定")


def parse_stopway(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「没配 STP」里含着「STP」
    if "没配" in u or "未配" in u or "没有配" in u or "没设" in u or "都没" in u:
        return "没配", None
    has_stp = "STP" in u.upper()
    has_pls = "PLS" in u.upper()
    if has_stp and has_pls:
        return None, (f"停止方式「{s}」同时提到 STP 与 PLS——官方给的是两条互斥的"
                      "路，只能填一条")
    if has_stp:
        return "STP 定位", None
    if has_pls:
        return "PLS 禁止 PTO", None
    return None, (f"停止方式「{s}」认不出——只认 STP 定位 / PLS 禁止 PTO / 没配 / "
                  "不确定")


def parse_stpresp(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 布尔一律先判否：「不是立即」里含着「是」
    if ("否" in u or "没" in u or "未" in u or "不是" in u or "没有" in u
            or "不" in u):
        return "否", None
    if "是" in u or "设了" in u or "选了" in u or "立即" in u:
        return "是", None
    return None, (f"STP 响应「{s}」认不出——这一列只记有没有设成立即停止，"
                  "只认 是 / 否 / 不适用 / 不确定")


def parse_filter(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 否定先判：「没改」与「改成」是两件事
    if ("没改" in u or "未改" in u or "没动" in u or "没设" in u or "默认" in u
            or "没调" in u):
        return "没改", None
    if "0.2" in u or "0．2" in u or "0,2" in u:
        return "0.2 微秒", None
    if "其它" in u or "其他" in u or "别的" in u or "改" in u or "调" in u:
        return "其它值", None
    return None, (f"STP 输入滤波时间「{s}」认不出——只认 0.2 微秒 / 其它值 / 没改 / "
                  "不适用 / 不确定")


def parse_powercycle(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    if ("没断" in u or "未断" in u or "没重启" in u or "未重启" in u
            or "没重新" in u or "没上电" in u or "没有" in u):
        return "没断", None
    if "断过" in u or "重启过" in u or "重新上电" in u or "断电" in u:
        return "断过", None
    return None, (f"改滤波后断过电没有「{s}」认不出——只认 断过 / 没断 / 不适用 / "
                  "不确定")


def parse_gap(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 「不到一个周期」里含着「一个周期」
    if ("不到" in u or "不够" in u or "没等" in u or "没到" in u or "少于" in u
            or "小于" in u):
        return "不到一个周期", None
    if "够" in u or "等了" in u or "一个周期" in u:
        return "够一个周期", None
    if "立即" in u or "马上" in u:
        return "立即", None
    return None, (f"停止到再启动的间隔「{s}」认不出——只认 立即 / 够一个周期 / "
                  "不到一个周期 / 不适用 / 不确定")


def parse_delaymethod(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 否定先判：「没用定时中断」里含着「定时中断」
    if "没用" in u or "未用" in u or "没有用" in u or "没做" in u or "不用" in u:
        return "没用", None
    if "定时中断" in u or "SMB34" in u.upper() or "T32" in u.upper():
        return "定时中断", None
    if ("空闲" in u or "SM66.7" in u or "SM4.3" in u or "错误位" in u
            or "GET_ERROR" in u.upper()):
        return "空闲位法", None
    return None, (f"再启动的延迟做法「{s}」认不出——只认 定时中断 / 空闲位法 / 没用 / "
                  "不适用 / 不确定")


def parse_wanthold(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「不要」里含着「要」，「不保持」里含着「保持」
    if "不要" in u or "不用" in u or "不需要" in u or "不保持" in u or "无需" in u:
        return "不要", None
    if "要" in u or "需要" in u or "保持" in u:
        return "要", None
    return None, (f"期望断电后保持位置「{s}」认不出——只认 要 / 不要 / 不确定")


def parse_zones(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 「没设两个」里含着「两个」
    if ("没设" in u or "未设" in u or "没建" in u or "没有" in u
            or "没做" in u):
        return "没设", None
    if "两个" in u or "2个" in u or "两处" in u or "两块" in u or "2 个" in u:
        return "两个", None
    if "一个" in u or "1个" in u or "一处" in u or "1 个" in u:
        return "一个", None
    return None, (f"断电保持区数量「{s}」认不出——只认 两个 / 一个 / 没设 / "
                  "不适用 / 不确定")


def parse_inrange(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 布尔先判否：「不在」里含着「在」
    if ("否" in u or "不在" in u or "没在" in u or "超出" in u or "不包括" in u
            or "不覆盖" in u or "不" in u):
        return "否", None
    if "是" in u or "在" in u or "覆盖" in u or "包括" in u:
        return "是", None
    return None, (f"保持区在不在保持范围内「{s}」认不出——只认 是 / 否 / 不适用 / "
                  "不确定")


def parse_firstscan(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 「没有」里含着「有」
    if "没" in u or "未" in u or "不" in u:
        return "没", None
    if "有" in u or "传了" in u or "传过" in u:
        return "有", None
    return None, (f"第一扫描周期传了当前位置没有「{s}」认不出——只认 有 / 没 / "
                  "不适用 / 不确定")


def parse_load(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if _na(u):
        return "不适用", None
    # 否定先判：「没用 DONE」里含着「DONE」
    if ("上电就装" in u or "一上电" in u or "上电就" in u or "没用" in u
            or "不用" in u or "没等" in u or "没" in u):
        return "上电就装", None
    if "DONE" in u.upper() or "初始化完成" in u or "完成位" in u:
        return "初始化 DONE", None
    return None, (f"装载用什么触发「{s}」认不出——只认 初始化 DONE / 上电就装 / "
                  "不适用 / 不确定")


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


def parse_bool(text: str | None) -> bool | None:
    s = _s(text)
    if not s:
        return None
    u = s.replace(" ", "").upper()
    if u in ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
             "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "开"):
        return True
    if u in ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×",
             "-", "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消",
             "关闭", "OFF", "没有", "关"):
        return False
    return None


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
    need = ("seg", "fw", "wantstop", "stopway", "wanthold", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "fw": "CPU 固件版本", "wantstop": "期望停止效果",
              "stopway": "实际停止方式", "wanthold": "期望断电后保持位置",
              "verdict": "结论"}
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


def _is_num(v) -> bool:
    return isinstance(v, int)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        fw, e_fw = parse_fw(r.get("fw"))
        wantstop, e_ws = parse_wantstop(r.get("wantstop"))
        stopway, e_sw = parse_stopway(r.get("stopway"))
        stpresp, e_sr = parse_stpresp(r.get("stpresp"))
        filt, e_fl = parse_filter(r.get("filter"))
        pc, e_pc = parse_powercycle(r.get("powercycle"))
        gap, e_gap = parse_gap(r.get("gap"))
        dm, e_dm = parse_delaymethod(r.get("delaymethod"))
        want, e_wh = parse_wanthold(r.get("wanthold"))
        zones, e_zn = parse_zones(r.get("zones"))
        inr, e_ir = parse_inrange(r.get("inrange"))
        fs, e_fs = parse_firstscan(r.get("firstscan"))
        load, e_ld = parse_load(r.get("load"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- PH0 认不出与填错
        errs = [e for e in (e_fw, e_ws, e_sw, e_sr, e_fl, e_pc, e_gap, e_dm,
                            e_wh, e_zn, e_ir, e_fs, e_ld, e_vd) if e]
        if errs:
            _add(findings, "PH0", where, errs[0])
            continue

        fw_blind = (fw == "不确定")

        # ---- PH1 要立即停却两条路都没配
        if wantstop == "立即停止" and stopway == "没配":
            _add(findings, "PH1", where,
                 "期望立即停止，但停止方式填的是「没配」——官方这一页只给了两条路："
                 "「使用 S7-200 SMART 创建运动控制向导， 可启用 STP 定位，立即停止"
                 "脉冲串输出」与「使用 PLS 指令编程， 禁止 PTO 操作，可立即停止脉冲"
                 "串输出」。两条都没配的时候，脉冲串会一直发到脉冲数用完，没有第三"
                 "条路")
            continue

        # ---- PH2 STP 响应没设成立即停止
        if (wantstop == "立即停止" and stopway == "STP 定位"
                and stpresp == "否"):
            _add(findings, "PH2", where,
                 "要立即停，但 STP 信号响应没设成「立即停止」——官方：「启用 I0.2 "
                 "作为 STP 信号，选择响应为『立即停止』」。其他响应值这一页没有列全，"
                 "所以这一列只记有没有设成立即停止；既然要的是立即停，这一项就不能"
                 "是别的")
            continue

        # ---- PH3 滤波没改成 0.2 μs
        if (wantstop == "立即停止" and stopway == "STP 定位"
                and stpresp == "是" and filt in ("没改", "其它值")):
            _add(findings, "PH3", where,
                 "要立即停，STP 输入滤波时间却不是最小值——官方：「为最快响应 STP "
                 "输入信号，立即停止脉冲串输出，应注意在系统块里修改STP 信号"
                 "（例如 I0.2）的输入滤波时间为最小值 0.2 μs」。PTO 频率越高，"
                 "脉冲串走得越快，滤波还是默认值的时候，STP 信号进来要过完滤波才"
                 "被认到，这段延迟就是「按下去了还在走」")
            continue

        # ---- PH4 改了滤波没断电重启
        if (wantstop == "立即停止" and stopway == "STP 定位"
                and stpresp == "是" and filt == "0.2 微秒"
                and pc == "没断"):
            _add(findings, "PH4", where,
                 "滤波时间改成了 0.2 μs，但没断电重启——官方：「为了确保新的滤波"
                 "时间立即生效，必须关闭 CPU 电源后再开启」。原文还写了这段过渡期的"
                 "风险：新的『0』电平输入值可能需要保持长达 12.8 ms 的累积时间，"
                 "滤波器才会完全响应新输入，这期间持续时间少于 12.8 ms 的短『0』"
                 "脉冲可能不被检测到或不被计数。这一条断电重启一次就生效，属调试期"
                 "的一次性动作，所以是 WARN")
            continue

        # ---- PH5 / PH6 版本门槛与延迟够不够
        if gap in ("立即", "不到一个周期"):
            if fw_blind:
                blind.append(
                    f"{where}：固件版本填「不确定」，而这一行填的是"
                    f"「{gap}」——能不能不等就再启动取决于固件是不是 V2.2 及以上"
                    "（官方：「V2.2固件的CPU PTO停止后可以立即再次启动，不需要有上"
                    "一个有效脉冲的周期时间延迟」），版本不知道就判不了")
                continue
            if fw == FW_NEEDS_DELAY and gap == "立即":
                _add(findings, "PH5", where,
                     "固件是 V2.1 及更早，却停止后立即再启动——官方：「V2.2固件的"
                     "CPU PTO停止后可以立即再次启动，不需要有上一个有效脉冲的周期"
                     "时间延迟」。反过来读，V2.1 及更早没有这个豁免："
                     "「再次执行 PLS 指令之前必须要有时间延迟，并要确保其等于上一个"
                     "有效脉冲的最大周期时间」。不等就发，结果是「导致非致命错误"
                     "以及指令被忽略」")
                continue
            if fw == FW_NEEDS_DELAY and gap == "不到一个周期":
                _add(findings, "PH6", where,
                     "固件是 V2.1 及更早，再启动前等的时间不到一个周期——官方给的"
                     "是 Tdelay = 1 / Fmax，即「上一个有效脉冲的最大周期时间」。"
                     "原文还有一句容易被忽略：「PTO 频率越小，PTO 操作被禁止后内在"
                     "地完成该脉冲的周期时间越长」——频率低的时候这个延迟反而是最长"
                     "的，按高频算出来的短延迟不够用")
                continue

        # ---- PH7 保持区数量不够
        if want == "要" and zones in ("没设", "一个"):
            _add(findings, "PH7", where,
                 f"期望断电后保持位置，但断电保持区填的是「{zones}」——官方第 1 步是"
                 "「设置两个个断电保持区域：VD1000、VD1004」，第 2 步把当前位置写进"
                 "保持区，第 3 步再把保持区装回当前位置。一个区装不下「当前值」与"
                 "「保持值」两个角色，第二步写进去的就是第三步要装回来的那个地址，"
                 "断电后两边一起归零")
            continue

        # ---- PH8 保持区不在保持范围内
        if want == "要" and zones == "两个" and inr == "否":
            _add(findings, "PH8", where,
                 "断电保持区不在系统块设的保持范围内——官方第 1 步的前提是这两个区"
                 "属于「断电保持区域」；系统块里 V 区的保持范围没覆盖到这两个地址时，"
                 "断电后它们与别的不保持的 V 区一样被清掉，第三步装回来的还是 0")
            continue

        # ---- PH9 第一扫描周期没传
        if want == "要" and zones == "两个" and inr == "是" and fs == "没":
            _add(findings, "PH9", where,
                 "第一扫描周期没把当前位置传到保持区——官方第 2 步是「将当前值位置值"
                 "在第一个扫面周期内传送到保持位置VD1004内」。原文开头还写了原因："
                 "「S7-200 SMART 断电重启后由于初始化指令的执行，当前位置会复位为0」，"
                 "所以第一个扫描周期里读到的当前位置已经是 0，这时候不写，保持区里"
                 "留下的就是上一轮的旧值或者 0")
            continue

        # ---- PH10 装载没用 DONE 位
        if (want == "要" and zones == "两个" and inr == "是"
                and fs == "有" and load == "上电就装"):
            _add(findings, "PH10", where,
                 "装载位置没用初始化指令的 DONE 位触发——官方第 3 步是「当初始化完成"
                 "后，用初始化指令『AXIS0_CTRL』的DONE位来触发修改位置指令"
                 "『AXIS0_CTRL』,将保持位置VD1000装载到当前位置VD200」。上电就装会"
                 "被紧随其后的初始化清掉，等于白装；顺序必须是先等初始化完成，再装")
            continue

        # ---- 矛盾：走 PLS 这条路，却在填 STP 的响应与滤波
        if stopway == "PLS 禁止 PTO" and (
                stpresp == "是"
                or filt in ("0.2 微秒", "其它值", "没改")):
            blind.append(
                f"{where}：停止方式填的是 PLS 禁止 PTO，却填了 STP 的响应与滤波——"
                "这两项属于 STP 定位那条路（官方：「启用 STP 信号和立即停止」配"
                "「修改输入滤波时间」），走 PLS 这条时它们不起作用。这一行到底走的是"
                "哪条路，判不了")
            continue

        # ---- 矛盾：两条路都没配，却在填再启动的间隔
        if stopway == "没配" and gap in ("立即", "够一个周期", "不到一个周期"):
            blind.append(
                f"{where}：停止方式填的是「没配」，却填了再启动的间隔——没有停止动作"
                "就没有「停下来之后」这件事，这一行的再启动时序判不了")
            continue

        # ---- 矛盾：要保位置，保持区却填不适用
        if want == "要" and zones == "不适用":
            blind.append(
                f"{where}：期望断电后保持位置，断电保持区却填了「不适用」——官方那三"
                "步是两个区加两次传送，不适用的时候这三步无从谈起，判不了")
            continue

        # ---- 各列填「不确定」
        unsure = []
        if fw == "不确定":
            unsure.append("固件版本")
        if wantstop == "不确定":
            unsure.append("期望停止效果")
        if stopway == "不确定":
            unsure.append("停止方式")
        if stpresp == "不确定":
            unsure.append("STP 响应")
        if filt == "不确定":
            unsure.append("STP 输入滤波时间")
        if pc == "不确定":
            unsure.append("改滤波后断没断电")
        if gap == "不确定":
            unsure.append("再启动间隔")
        if dm == "不确定":
            unsure.append("延迟做法")
        if want == "不确定":
            unsure.append("期望断电后保持位置")
        if zones == "不确定":
            unsure.append("保持区数量")
        if inr == "不确定":
            unsure.append("保持区是否在保持范围内")
        if fs == "不确定":
            unsure.append("第一扫描周期有没有传")
        if load == "不确定":
            unsure.append("装载用什么触发")
        if vd == "不确定":
            unsure.append("结论")
        if unsure:
            blind.append(f"{where}：" + "、".join(unsure)
                         + "填的是「不确定」，这几项对应的判据没法定")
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
        out.append("这一张表里的停止与保持是自洽的：停得下来的路选对了、STP 响应与"
                   "滤波配到了立即停止、再启动的时序按固件版本对上了、断电保持走了"
                   "两个区加两次传送这三步。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("PTO 轴的停止、再启动与断电保持位置")
    L.append("")
    L.append("官方来源：西门子下载中心（三篇都是 2024-01-11）")
    L.append("  《PTO如何立即停止发送脉冲》        materialaggregation_3393")
    L.append("  《PTO立即停止后如何快速再次启动》  materialaggregation_3392")
    L.append("  《CPU断电重启后保持运动控制当前位置值》 materialaggregation_3396")
    L.append("")
    L.append("一句话定位：三件事是一条链——停得下来、停完马上能走、断电位置还在。")
    L.append("")
    L.append("一、停得下来：只有两条路")
    L.append("  STP 定位    「可启用 STP 定位，立即停止脉冲串输出」")
    L.append("              前提：STP 信号响应选「立即停止」")
    L.append("              前提：该输入的滤波时间改成最小值 0.2 μs")
    L.append("              前提：改完必须断电重启，否则新滤波不生效")
    L.append("  PLS 禁止    「使用 PLS 指令编程， 禁止 PTO 操作，可立即停止脉冲串输出」")
    L.append("              做法：复位控制字节使能位（SM67.7 / SM77.7 / SM567.7）")
    L.append("              再执行 PLS；或用中断（I0.2 上升沿，事件号 EVNT=4）")
    L.append("")
    L.append("二、停完马上能走：看固件")
    L.append(f"  V2.2 及以后  「停止后可以立即再次启动，不需要……周期时间延迟」")
    L.append(f"  V2.1 及更早  必须先等 Tdelay = 1 / Fmax（上一个有效脉冲的最大周期）")
    L.append("  两种等法    定时中断（SMB34 = Tdelay）")
    L.append("              空闲位法（SM66.7 / SM77.7 / SM566.7 为 1 且 SM4.3 = 0）")
    L.append("              有错时用 GET_ERROR 取 16#05，循环回到判断点")
    L.append("  为什么必须等  官方：「该脉冲将内在地完成其整个周期时间，不会出现在")
    L.append("                输出端」；不等就发「将导致非致命错误以及指令被忽略」")
    L.append("")
    L.append("三、断电位置还在：三步")
    L.append("  第 1 步  设两个断电保持区（原文举例 VD1000、VD1004）")
    L.append("  第 2 步  第一个扫描周期把当前位置传送到保持区")
    L.append("  第 3 步  初始化完成后，用 AXIS0_CTRL 的 DONE 位触发修改位置，")
    L.append("           把保持位置装载回当前位置")
    L.append("  为什么三步都要  「断电重启后由于初始化指令的执行，当前位置会复位为0」")
    L.append("")
    L.append("一处原文的不一致（不替它统一）：")
    L.append("  第 1 步写「设置两个个断电保持区域：VD1000、VD1004」，")
    L.append("  第 2 步写「传送到保持位置VD1004内」，")
    L.append("  第 3 步写「将保持位置VD1000装载到当前位置VD200」。")
    L.append("  三步里的地址不是同一个。本篇只判「两个不同的区」，不判哪个是哪个。")
    L.append("")
    L.append("十一条码（同一个问题只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：PH0 -> PH1 -> PH2 -> PH3 -> PH4 -> PH5 -> PH6 -> PH7 -> "
             "PH8 -> PH9 -> PH10")
    L.append("  认不出最先、停止那一段按操作顺序（选路 -> 响应 -> 滤波 -> 断电）、")
    L.append("  再启动那一段先判版本门槛再判等得够不够、保持那一段按官方三步的")
    L.append("  顺序（数量 -> 范围 -> 首周期 -> 装载触发）。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("三条路，各有各的前提")
    L.append("")
    L.append("路径 A：要立即停（PH1 / PH2 / PH3 / PH4 管这一条）")
    L.append("  A1 先选路：STP 定位 还是 PLS 禁止 PTO。两条都没有就是 PH1。")
    L.append("  A2 走 STP：响应必须是「立即停止」（PH2），")
    L.append("             该输入的滤波时间必须改成 0.2 μs（PH3），")
    L.append("             改完必须断电重启（PH4）。")
    L.append("  A3 走 PLS：复位控制字节使能位再执行 PLS，或在中断里禁止 PTO。")
    L.append("             这条路不需要改滤波，也不需要 STP 响应——填了就是矛盾。")
    L.append("")
    L.append("路径 B：停了要马上再走（PH5 / PH6 管这一条）")
    L.append("  B1 先看固件：V2.2 及以后不用等；V2.1 及更早必须等。")
    L.append("  B2 等多久：Tdelay = 1 / Fmax，等于上一个有效脉冲的最大周期时间。")
    L.append("  B3 怎么等：定时中断（SMB34）或空闲位法（SM66.7 + SM4.3 + 16#05）。")
    L.append("  B4 两个坑：频率越低这个周期越长；LBL 跳转多时可能撞上看门狗超时。")
    L.append("  B5 走 STP 的还有第三件事：STP 使能即停车，要再发脉冲得先复位 STP 信号；")
    L.append("     人工没法干预时，把输出点（例 Q1.0）接回输入点（例 I0.1）做自复位。")
    L.append("")
    L.append("路径 C：断电位置还要在（PH7 / PH8 / PH9 / PH10 管这一条）")
    L.append("  C1 数量：两个区（PH7）。")
    L.append("  C2 范围：这两个区要在系统块设的保持范围内（PH8）。")
    L.append("  C3 时机：第一个扫描周期把当前位置写进保持区（PH9）。")
    L.append("  C4 顺序：初始化完成后用 DONE 位触发装载，不能上电就装（PH10）。")
    L.append("")
    L.append("三条路互不替代：停得住不代表停完能马上走，能马上走也不代表断电不丢位置。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "fw": "V2.2 及以后", "wantstop": "立即停止",
             "stopway": "STP 定位", "stpresp": "是", "filter": "0.2 微秒",
             "powercycle": "断过", "gap": "立即", "delaymethod": "不适用",
             "wanthold": "不要", "zones": "不适用", "inrange": "不适用",
             "firstscan": "不适用", "load": "不适用", "verdict": "正常",
             "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    # ---- 干净行（退 0）
    mk(1)
    mk(2, fw="V2.1 及更早", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="不适用", powercycle="不适用", gap="够一个周期",
       delaymethod="定时中断")
    mk(3, fw="V2.7", wantstop="减速停止", stpresp="否", filter="没改",
       powercycle="不适用", gap="不适用", wanthold="要", zones="两个",
       inrange="是", firstscan="有", load="初始化 DONE")
    mk(4, fw="V2.1 及更早", wantstop="不关心", stopway="PLS 禁止 PTO",
       stpresp="不适用", filter="不适用", powercycle="不适用",
       gap="够一个周期", delaymethod="空闲位法", wanthold="要", zones="两个",
       inrange="是", firstscan="有", load="初始化 DONE")
    mk(5, fw="2.3", gap="立即", delaymethod="没用")

    # ---- PH1
    mk(6, stopway="没配", stpresp="不适用", filter="不适用",
       powercycle="不适用", gap="不适用")
    # ---- PH2
    mk(7, stpresp="否")
    # ---- PH3 两种写法
    mk(8, filter="没改", powercycle="不适用")
    mk(9, filter="其它值", powercycle="不适用")
    # ---- PH4
    mk(10, powercycle="没断")
    # ---- PH5 两种写法
    mk(11, fw="V2.1 及更早", wantstop="不关心", stopway="PLS 禁止 PTO",
       stpresp="不适用", filter="不适用", powercycle="不适用", gap="立即",
       delaymethod="没用")
    mk(12, fw="2.1", gap="立即", delaymethod="定时中断")
    # ---- PH6
    mk(13, fw="V2.1 及更早", wantstop="不关心", stopway="PLS 禁止 PTO",
       stpresp="不适用", filter="不适用", powercycle="不适用",
       gap="不到一个周期", delaymethod="定时中断")
    # ---- PH7 两种写法
    mk(14, wanthold="要", zones="没设")
    mk(15, wanthold="要", zones="一个")
    # ---- PH8
    mk(16, wanthold="要", zones="两个", inrange="否")
    # ---- PH9
    mk(17, wanthold="要", zones="两个", inrange="是", firstscan="没")
    # ---- PH10
    mk(18, wanthold="要", zones="两个", inrange="是", firstscan="有",
       load="上电就装")

    # ---- PH0 三种（其余在回归里逐项验）
    mk(19, fw="最新版")
    mk(20, stopway="两种都用了")
    mk(21, verdict="看情况")
    mk(22, fw="2.1.3 测试版", gap="够一个周期", delaymethod="定时中断",
       wantstop="不关心", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="不适用", powercycle="不适用")

    # ---- 盲区：逐列不确定
    mk(23, fw="不确定", wantstop="不关心", stopway="PLS 禁止 PTO",
       stpresp="不适用", filter="不适用", powercycle="不适用", gap="不适用")
    mk(24, wantstop="不确定")
    mk(25, stopway="不确定", stpresp="不适用", filter="不适用",
       powercycle="不适用")
    mk(26, stpresp="不确定")
    mk(27, filter="不确定", powercycle="不适用")
    mk(28, powercycle="不确定")
    mk(29, fw="V2.1 及更早", gap="不确定", delaymethod="不适用")
    mk(30, fw="V2.1 及更早", gap="够一个周期", delaymethod="不确定")
    mk(31, wanthold="不确定", zones="不确定", inrange="不确定",
       firstscan="不确定", load="不确定")
    mk(32, wanthold="要", zones="不确定")
    mk(33, wanthold="要", zones="两个", inrange="不确定")
    mk(34, wanthold="要", zones="两个", inrange="是", firstscan="不确定")
    mk(35, wanthold="要", zones="两个", inrange="是", firstscan="有",
       load="不确定")
    mk(36, verdict="不确定")

    # ---- 盲区：版本门槛判不了
    mk(37, fw="不确定", gap="立即", delaymethod="没用", wantstop="不关心",
       stopway="PLS 禁止 PTO", stpresp="不适用", filter="不适用",
       powercycle="不适用")
    mk(38, fw="不确定", gap="不到一个周期", delaymethod="定时中断",
       wantstop="不关心", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="不适用", powercycle="不适用")

    # ---- 盲区：三种自相矛盾
    mk(39, wantstop="不关心", stopway="PLS 禁止 PTO", stpresp="是",
       filter="不适用", powercycle="不适用", gap="不适用")
    mk(40, wantstop="不关心", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="0.2 微秒", powercycle="断过", gap="不适用")
    mk(41, wantstop="不关心", stopway="没配", stpresp="不适用",
       filter="不适用", powercycle="不适用", gap="够一个周期")
    mk(42, wanthold="要", zones="不适用")

    # ---- 两条路径上「不适用」写得对的干净行，钉住不误报
    mk(43, fw="V2.1 及更早", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="不适用", powercycle="不适用", gap="够一个周期",
       delaymethod="空闲位法", wanthold="不要", zones="不适用",
       inrange="不适用", firstscan="不适用", load="不适用")
    mk(44, wantstop="减速停止", stpresp="否", filter="其它值",
       powercycle="没断", gap="立即", delaymethod="没用")

    return D


def _demo_csv() -> str:
    cols = ["seg", "fw", "wantstop", "stopway", "stpresp", "filter",
            "powercycle", "gap", "delaymethod", "wanthold", "zones",
            "inrange", "firstscan", "load", "verdict", "note"]
    cn = ["段号", "CPU 固件版本", "期望停止效果", "实际停止方式",
          "STP 响应设成立即停止没有", "STP 输入滤波时间",
          "改滤波后断过电没有", "停止到再启动的间隔", "再启动的延迟做法",
          "期望断电后保持位置", "设了几个断电保持区",
          "保持区在系统块保持范围内", "第一扫描周期传了当前位置没有",
          "装载用什么触发", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="PTO 轴的停止、再启动与断电保持位置核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条路、版本门槛、三步与十一条码")
    sub.add_parser("paths", help="三条路各自的前提")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对停止保持表")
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
