#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""override_check.py — S7-200 SMART 超驰（Override）的核对（离线只读）。

一句话：超驰不是「发条新指令就能接上」。它有三道收窄，任何一道不对，现象都是
「新的 GOTO 一发，轴先停下来，然后再走」——看着像超驰没生效，其实是条件不满足。

> 「超驰是指运动控制指令之间相互覆盖的情况，用户可以用新的指令覆盖正在执行的命令，
> 超驰功能一旦激活将会中止当前动作并立即执行新的命令。」

> 「S7-200 SMART V2.7目前仅支持在相同指令间触发超驰响应。支持的指令一种是通过运动
> 控制向导方式生成的AXISx_GOTO指令，另外一种是通过PLS指令。」

> 「对于AXISx_GOTO指令，仅在绝对运动模式和相对运动模式支持超驰功能」

> 「超驰功能可用于更改正在运行的 AXISx_GOTO 指令的速度、位置和运动模式，(仅支持
> 模式0 和模式1)。」

> 「PLS 指令中仅PTO 单段模式支持超驰响应。」

> 「超驰中的无效组态，将打断当前的运动（比如新的AXISx_GOTO指令为绝对运动模式，
> 但触发指令之前未建立参考点）。」

包内 `motion-check.md` 讲轴组态与 AXISx_GOTO 的 Mode 0/1/2/3，`pto-check.md` 讲脉冲
输出组态，`pto-stop-hold.md` 讲停下来之后怎么再启动，`g2-stop.md` 与 `g2-move-cmd.md`
讲 G2 的 MC_* 那几张超驰表。这一篇只讲 **G1 的 AXISx_GOTO 与 PLS 之间那一次覆盖**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `motion_check.py` | 轴组态、GOTO 的 Mode 0/1/2/3、START 要边沿 | 管「轴配得对不对」，不管两条指令之间怎么覆盖 |
| `pto_check.py` | 脉冲输出组态、控制字节各模式位 | 管组态，不管超驰响应那个开关 |
| `pto_stop_hold_check.py` | 停下来之后怎么再启动（V2.2 门槛、滤波、保持区） | 那是「先停再启」，超驰是「不停就换」 |
| `g2_stop_check.py` / `g2_move_cmd_check.py` | G2 的 MC_Stop / MC_Halt / MC_MoveAbsolute 与超驰表 | 那是 G2 的 PLCopen 指令，与 G1 的 AXISx_GOTO / PLS 不是一套 |

官方页（西门子下载中心，2024-01-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART 超驰功能 | materialaggregation_503 | 超驰的定义与优点、V2.7 版本门槛、只支持相同指令间、GOTO 的两种模式与三种可改参数、PLS 的单段限制与控制字节开关、触发后的三段行为、无效组态会打断运动 |

用法
----
    python override_check.py map
    python override_check.py paths
    python override_check.py demo
    python override_check.py check 超驰表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、指令或触发方式或固件或运动模式或
PTO 模式或超驰开关或 START 边沿或零位或要改的参数或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 轴名, 这次执行的指令, 触发方式, 固件, GOTO 运动模式, PLS 的 PTO 模式,
    控制字节使能超驰, 再触发的 START, 参考点已建立, 要改什么, 结论, 备注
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
# official：「S7-200 SMART V2.7 超驰功能」——这一页的标题就把门槛写在版本号上
FWS = ("V2.7", "V2.8 及以后", "V2.6 及更早", "不确定")
FW_FIRST = "V2.7"
FW_LOWER = "V2.6 及更早"
FW_LATER = "V2.8 及以后"

# official：「支持的指令一种是通过运动控制向导方式生成的AXISx_GOTO指令，另外一种
# 是通过PLS指令」——只有这两条有超驰，回原点/手动/设零位都没有
CMDS = ("AXISx_GOTO", "PLS", "AXISx_RSEEK", "AXISx_MAN", "AXISx_LDPOS",
        "不确定")
CMD_WITH_OVERRIDE = ("AXISx_GOTO", "PLS")
CMD_CN = {
    "AXISx_GOTO": "AXISx_GOTO（向导生成的定位指令）",
    "PLS": "PLS（脉冲输出指令）",
    "AXISx_RSEEK": "AXISx_RSEEK（回原点）",
    "AXISx_MAN": "AXISx_MAN（手动）",
    "AXISx_LDPOS": "AXISx_LDPOS（设零位）",
}

# official：「正在执行的AXISx_GOTO指令再次通过START管脚上升沿被激活」；
#           「激活另一个AXISx_GOTO指令」；「仅支持在相同指令间触发超驰响应」
TRIGGERS = ("同一指令再激活", "激活另一个同指令", "跨指令", "不确定")

# official：「仅在绝对运动模式和相对运动模式支持超驰功能」+「(仅支持模式0 和模式1)」
# 反过来就是：单速连续正转（模式 2）与反转（模式 3）没有超驰
GOTO_MODES = ("绝对", "相对", "单速连续正转", "单速连续反转", "不适用", "不确定")
GOTO_NO_OVERRIDE = ("单速连续正转", "单速连续反转")

# official：「PLS 指令中仅PTO 单段模式支持超驰响应」——反过来说就是多段没有
PTO_MODES = ("单段", "多段", "不适用", "不确定")
PTO_NO_OVERRIDE = ("多段",)

# official：「通过在PTO 控制字节 (SMB67、SMB77 和SMB567) 中使能超驰响应」
ENABLED = ("是", "否", "不适用", "不确定")

# official：「再次通过START管脚上升沿被激活」「通过上升沿重新激活正在运行的 PLS 指令」
START_EDGES = ("上升沿", "电平保持", "不适用", "不确定")

# official：「但触发指令之前未建立参考点」
REF_READY = ("是", "否", "不适用", "不确定")

# official：GOTO 能改「速度、位置和运动模式」；PLS 能改「频率和脉冲计数」
PARAMS = ("速度", "位置", "运动模式", "频率", "脉冲数", "加减速时间", "不适用",
          "不确定")
PARAMS_GOTO = ("速度", "位置", "运动模式")
PARAMS_PLS = ("频率", "脉冲数")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"OV{i}" for i in range(10))
# OV0 到 OV8 都是「条件不满足，超驰就不会按你想的那样生效」，属于功能不成立；
# OV9 是「这条路改不了这个参数」——轴照样走，只是改不成，所以是 WARN
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["OV9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "OV0": "认不出与填错（指令、触发方式、固件、运动模式、PTO 模式、超驰开关、"
           "START 边沿、零位、要改的参数、结论）",
    "OV1": "固件低于 V2.7（超驰功能从 V2.7 才有）",
    "OV2": "这条指令不支持超驰（只有 AXISx_GOTO 与 PLS 支持）",
    "OV3": "跨指令触发超驰（官方：仅支持在相同指令间触发）",
    "OV4": "AXISx_GOTO 用了单速连续旋转（只有绝对与相对支持超驰）",
    "OV5": "PLS 用了 PTO 多段（只有 PTO 单段支持超驰）",
    "OV6": "PTO 控制字节没使能超驰响应",
    "OV7": "再次激活不是 START 上升沿（电平保持不会重新触发）",
    "OV8": "绝对模式超驰但零位没建立（无效组态会打断当前运动）",
    "OV9": "要改的参数不在这一路能改的范围内（超驰改不了，得走别的路）",
}

BOUNDARY = [
    "只判这一行填的指令、版本、模式与要改的参数自不自洽，不读工程、不连设备、"
    "不改组态",
    "脉冲输出组态（通道、输出点、频率上限、控制字节的其余位）归 pto_check.py；"
    "这一篇只判「超驰响应有没有使能」这一个开关，不重复判其它位",
    "运动控制向导里的轴参数、GOTO 的 Mode 0/1/2/3 与「START 要边沿」归 "
    "motion_check.py；这一篇判的是超驰那一刻的触发方式与零位状态",
    "参考点「使能了没有」归 motion_check.py；这一篇判的是「触发那一刻零位建立了"
    "没有」——AXISx_LDPOS 也能把当前位置设成任意值来建零位，两者不是一回事",
    "停下来之后的行为（STP 定位、PLS 禁止 PTO、再启动要不要等上一个周期、"
    "断电保持位置）归 pto_stop_hold_check.py",
    "G2 的 MC_* 指令之间那几张超驰表归 g2_stop_check.py 与 g2_move_cmd_check.py，"
    "与 G1 的 AXISx_GOTO / PLS 不是一套，不互相套用",
    "PTO 控制字节里「超驰响应」是哪一位，官方这一页只说「在PTO 控制字节中使能超驰"
    "响应」，没给位号；本包只判这个开关有没有使能，不判位号，也不替你算控制字节的值",
    "超驰触发后的实际加减速曲线、耗时、会不会丢步，要示波器或 Trace 才看得见，不判",
    "GOTO 与 PLS 是否同时控同一个输出点，归 pto_check.py 与 io_conflict_check.py",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "axis": ("axis", "轴名", "轴", "轴号", "名称", "通道"),
    "cmd": ("cmd", "这次执行的指令", "指令", "本次指令", "执行的指令", "新的指令"),
    "trigger": ("trigger", "触发方式", "怎么触发", "超驰触发方式", "触发"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "gmode": ("gmode", "GOTO 运动模式", "运动模式", "GOTO 的模式", "模式"),
    "pmode": ("pmode", "PLS 的 PTO 模式", "PTO 模式", "脉冲模式", "PTO单段多段"),
    "enabled": ("enabled", "控制字节使能超驰", "超驰响应使能", "控制字节超驰位",
                "使能超驰", "超驰开关"),
    "start": ("start", "再触发的 START", "START", "START 边沿", "START 是上升沿吗",
              "START管脚"),
    "ref": ("ref", "参考点已建立", "零位已建立", "参考点", "零位", "零位建立没有"),
    "params": ("params", "要改什么", "要改的参数", "改什么", "超驰改什么",
               "这次要改的参数"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚", "不详")


def _na(u: str) -> bool:
    return "不适用" in u or "无关" in u or "跳过" in u or "用不到" in u


def parse_fw(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if "最新" in u:
        return FW_LATER, None
    # 「及以后」「以上」让下界往上抬——抬过 V2.8 就还在同一档里，抬到 V2.7 才跨档
    spans = ("及以后" in u or "及以上" in u or "以上" in u or "更高" in u
             or "之后" in u or "+" in u)
    m = re.search(r"(\d+)\.(\d+)", u)
    if m:
        maj, mi = int(m.group(1)), int(m.group(2))
        if maj >= 3 or (maj == 2 and mi >= 8):
            return FW_LATER, None
        if maj == 2 and mi == 7:
            # 「V2.7 及以后」横跨 V2.7 与更高两档，超驰跨指令那一条正好按版本分档
            return ("不确定", None) if spans else ("V2.7", None)
        if maj == 2 and mi <= 6:
            # 「V2.6 及以后」同样跨档；只写 V2.6 才是确定的低版本
            return ("不确定", None) if spans else (FW_LOWER, None)
        return None, (f"固件「{s}」认不出——只认 V2.7 / V2.8 及以后 / "
                      "V2.6 及更早 / 不确定")
    return None, (f"固件「{s}」认不出——只认 V2.7 / V2.8 及以后 / V2.6 及更早 / "
                  "不确定（请填具体版本号）")


def fw_spans(text: str | None) -> bool:
    """这一行填的固件写法是不是「及以后」这种跨档写法。"""
    u = _up(text)
    return ("及以后" in u or "及以上" in u or "以上" in u or "更高" in u
            or "之后" in u or "+" in u)


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return "不确定", None
    # 长名字先判：RSEEK / LDPOS 都含「位」或「置」这类容易撞的字，先按全名认
    if "RSEEK" in u or "回原点" in u or "寻找参考点" in u or "找参考点" in u:
        return "AXISx_RSEEK", None
    if "LDPOS" in u or "设置零位" in u or "设零位" in u or "定义位置" in u:
        return "AXISx_LDPOS", None
    if "MAN" in u or "手动" in u or "JOG" in u:
        return "AXISx_MAN", None
    if "GOTO" in u or "定位" in u or "绝对运动" in u or "相对运动" in u:
        return "AXISx_GOTO", None
    if "PLS" in u or "PTO" in u or "脉冲输出" in u or "发脉冲" in u:
        return "PLS", None
    return None, (f"指令「{s}」认不出——只认 AXISx_GOTO / PLS / AXISx_RSEEK / "
                  "AXISx_MAN / AXISx_LDPOS / 不确定")


def parse_trigger(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 跨指令先判：「跨」字只在跨指令这一档出现
    if "跨" in u or "不同指令" in u or "另一个不同" in u or "另一条指令" in u:
        return "跨指令", None
    # 「另一个」先于「同一」——「激活另一个同指令」里既有「另一个」也有「同」
    if "另一个" in u or "另一条" in u or "另一实例" in u:
        return "激活另一个同指令", None
    if "同一" in u or "再次" in u or "再激活" in u or "重新激活" in u or "同一个" in u:
        return "同一指令再激活", None
    return None, (f"触发方式「{s}」认不出——只认 同一指令再激活 / 激活另一个同指令 / "
                  "跨指令 / 不确定")


def parse_gmode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 「单速连续正转」「单速连续反转」先判：两者都含「连续」与「转」
    if "连续" in u or "单速" in u:
        if "反" in u:
            return "单速连续反转", None
        if "正" in u:
            return "单速连续正转", None
        return None, (f"运动模式「{s}」只说了「连续」，没说正转还是反转——"
                      "请填 单速连续正转 / 单速连续反转")
    if "绝对" in u:
        return "绝对", None
    if "相对" in u:
        return "相对", None
    return None, (f"GOTO 运动模式「{s}」认不出——只认 绝对 / 相对 / 单速连续正转 / "
                  "单速连续反转 / 不适用 / 不确定")


def parse_pmode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 「多段」先判：「多段包络」里也含「段」
    if "多段" in u or "包络" in u or "多" in u and "段" in u:
        return "多段", None
    if "单段" in u:
        return "单段", None
    return None, (f"PLS 的 PTO 模式「{s}」认不出——只认 单段 / 多段 / 不适用 / 不确定")


def parse_enabled(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「没使能」「没开启」里都含着「使能」「开启」
    # 注意「开关」这个词本身含「关」，所以不能用单字「关」判否
    if ("没开启" in u or "未开启" in u or "没打开" in u or "未打开" in u
            or "关闭" in u or "关掉" in u or "没开" in u or "未开" in u
            or "不开" in u):
        return "否", None
    if "开启" in u or "打开" in u:
        return "是", None
    if ("否" in u or "没" in u or "未" in u or "不" in u or "取消" in u
            or u in ("0", "FALSE", "OFF")):
        return "否", None
    if ("是" in u or "使能" in u or "开" in u or "置1" in u
            or u in ("1", "TRUE", "ON")):
        return "是", None
    return None, (f"控制字节使能超驰「{s}」认不出——只认 是 / 否 / 不适用 / 不确定")


def parse_start(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 否定先判：「不是上升沿」「没用上升沿」里都含着「上升沿」
    if ("不是上升沿" in u or "没用上升沿" in u or "没上升沿" in u
            or "不用上升沿" in u or "不是边沿" in u or "没边沿" in u
            or "电平" in u or "保持" in u or "一直为1" in u or "常1" in u):
        return "电平保持", None
    if "上升沿" in u or "边沿" in u or "脉冲" in u or "置1一次" in u:
        return "上升沿", None
    return None, (f"再触发的 START「{s}」认不出——只认 上升沿 / 电平保持 / 不适用 / "
                  "不确定")


def parse_ref(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「没建立」「未建立」里都含着「建立」
    if ("否" in u or "没" in u or "未" in u or "不" in u or "无" in u
            or "没有" in u):
        return "否", None
    if "是" in u or "建立" in u or "已" in u or "有" in u:
        return "是", None
    return None, (f"参考点已建立「{s}」认不出——只认 是 / 否 / 不适用 / 不确定")


def parse_param(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _na(u):
        return "不适用", None
    if _unknown(u):
        return "不确定", None
    # 「加减速时间」先判：它含「加速」「减速」，与「速度」不是一个词
    if ("加减速" in u or "加速" in u or "减速" in u or "ramp" in u.lower()
            or "斜坡" in u):
        return "加减速时间", None
    if "运动模式" in u or "模式" in u:
        return "运动模式", None
    if "脉冲数" in u or "脉冲个" in u or "计数" in u:
        return "脉冲数", None
    if "速度" in u:
        return "速度", None
    if "位置" in u or "目标位" in u:
        return "位置", None
    if "频率" in u:
        return "频率", None
    return None, (f"要改什么「{s}」认不出——只认 速度 / 位置 / 运动模式 / 频率 / "
                  "脉冲数 / 加减速时间 / 不适用 / 不确定")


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
    need = ("seg", "cmd", "trigger", "fw", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "cmd": "这次执行的指令", "trigger": "触发方式",
              "fw": "固件", "verdict": "结论"}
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

        cmd, e_cmd = parse_cmd(r.get("cmd"))
        trg, e_trg = parse_trigger(r.get("trigger"))
        fw, e_fw = parse_fw(r.get("fw"))
        gm, e_gm = parse_gmode(r.get("gmode"))
        pm, e_pm = parse_pmode(r.get("pmode"))
        en, e_en = parse_enabled(r.get("enabled"))
        st, e_st = parse_start(r.get("start"))
        rf, e_rf = parse_ref(r.get("ref"))
        pr, e_pr = parse_param(r.get("params"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- OV0 认不出与填错
        # 只把「这一行用得到的那几列」算进认不出：PLS 行不填 GOTO 模式是正常的
        errs = [e for e in (e_cmd, e_trg, e_fw, e_vd) if e]
        if cmd in ("AXISx_GOTO",):
            errs += [e for e in (e_gm, e_rf) if e]
        if cmd == "PLS":
            errs += [e for e in (e_pm, e_en) if e]
        if trg == "同一指令再激活":
            errs += [e for e in (e_st,) if e]
        if pr is not None or _s(r.get("params")):
            errs += [e for e in (e_pr,) if e]
        if errs:
            _add(findings, "OV0", where, errs[0])
            continue

        # ---- OV0（续）这一行本该有模式，填「不适用」等于没填
        if cmd == "AXISx_GOTO" and gm == "不适用":
            _add(findings, "OV0", where,
                 "AXISx_GOTO 一定有运动模式（0 绝对 / 1 相对 / 2 单速连续正转 / "
                 "3 单速连续反转），这一行填的是「不适用」——等于没填，"
                 "判不了这一档支不支持超驰")
            continue
        if cmd == "PLS" and pm == "不适用":
            _add(findings, "OV0", where,
                 "PLS 一定有 PTO 模式（单段或多段），这一行填的是「不适用」——"
                 "等于没填，判不了这一档支不支持超驰")
            continue

        # ---- OV1 版本门槛
        if fw == FW_LOWER:
            _add(findings, "OV1", where,
                 "固件是 V2.6 及更早——超驰功能是 V2.7 才有的，官方这一页的标题就写着"
                 "「S7-200 SMART V2.7 超驰功能」。低版本上「发新指令接上」这件事根本"
                 "不存在，现象是新指令要等上一条走完才动，改程序写法也没用，只能升固件")
            continue

        # ---- OV2 指令不支持超驰
        if cmd in ("AXISx_RSEEK", "AXISx_MAN", "AXISx_LDPOS"):
            _add(findings, "OV2", where,
                 f"{CMD_CN[cmd]}没有超驰——官方：「支持的指令一种是通过运动控制向导"
                 "方式生成的AXISx_GOTO指令，另外一种是通过PLS指令」。回原点、手动、"
                 "设零位这三条只能等它自己走完，或者先停再启（那是 "
                 "pto_stop_hold_check.py 那一层的事）")
            continue

        # ---- OV3 跨指令触发（这一条只在 V2.7 报，更高版本官方没写）
        if trg == "跨指令":
            if fw == "V2.7":
                _add(findings, "OV3", where,
                     "用一条指令去覆盖另一条指令——官方：「S7-200 SMART V2.7目前仅支持"
                     "在相同指令间触发超驰响应」。AXISx_GOTO 只能覆盖 AXISx_GOTO，"
                     "PLS 只能覆盖 PLS，交叉的时候不会超驰，只会先停再走")
                continue
            raw_fw = _s(r.get("fw"))
            blind.append(
                f"{where}：填的是跨指令触发，固件写的是「{raw_fw}」——官方那句是"
                "「S7-200 SMART V2.7目前仅支持在相同指令间触发超驰响应」，「目前」"
                "两个字让更高版本放没放开没法外推；只有明写 V2.7 的那一档判得了，"
                "更高版本与「及以后」这种跨档写法都判不了")
            continue

        # ---- OV4 GOTO 用了单速连续旋转
        if cmd == "AXISx_GOTO" and gm in GOTO_NO_OVERRIDE:
            _add(findings, "OV4", where,
                 f"AXISx_GOTO 的运动模式是「{gm}」——官方：「对于AXISx_GOTO指令，"
                 "仅在绝对运动模式和相对运动模式支持超驰功能」，可改的也只有"
                 "「(仅支持模式0 和模式1)」。Mode 的 0/1/2/3 对应绝对/相对/单速连续"
                 "正转/单速连续反转（见 motion-check.md），所以模式 2 与 3 这一档没有"
                 "超驰，发新指令不会接上，只会等它走完")
            continue

        # ---- OV5 PLS 用了 PTO 多段
        if cmd == "PLS" and pm in PTO_NO_OVERRIDE:
            _add(findings, "OV5", where,
                 "PLS 用的是 PTO 多段（包络）——官方：「PLS 指令中仅PTO 单段模式支持"
                 "超驰响应」。多段走的是一张包络表，超驰没有意义，也不会生效")
            continue

        # ---- OV6 PTO 控制字节没使能超驰响应
        if cmd == "PLS" and en == "否":
            _add(findings, "OV6", where,
                 "PTO 控制字节没使能超驰响应——官方：「通过在PTO 控制字节 (SMB67、"
                 "SMB77 和SMB567) 中使能超驰响应，激活另一个 PLS 指令」。这个开关不在"
                 "指令上，在控制字节里；不开的时候 PLS 照样能跑，只是永远不会被覆盖")
            continue

        # ---- OV7 再次激活不是上升沿
        if trg == "同一指令再激活" and st == "电平保持":
            _add(findings, "OV7", where,
                 "靠同一个指令再激活，但 START 是电平保持不是上升沿——官方：「正在执行"
                 "的AXISx_GOTO指令再次通过START管脚上升沿被激活」，PLS 那一侧也是"
                 "「通过上升沿重新激活正在运行的 PLS 指令」。电平一直为 1 的时候，"
                 "第二次激活不成立，超驰不会触发")
            continue

        # ---- OV8 绝对模式 + 零位没建立
        if cmd == "AXISx_GOTO" and gm == "绝对" and rf == "否":
            _add(findings, "OV8", where,
                 "绝对模式超驰，但触发之前零位没建立——官方把这一条直接写成反例："
                 "「超驰中的无效组态，将打断当前的运动（比如新的AXISx_GOTO指令为绝对"
                 "运动模式，但触发指令之前未建立参考点）」。结果不是「超驰生效」，"
                 "是当前运动被打断")
            continue

        # ---- OV9 要改的参数不在这一路能改的范围里（WARN：轴照样走，只是改不成）
        if pr == "加减速时间":
            _add(findings, "OV9", where,
                 "想用超驰改加减速时间——官方列的可改参数是闭口的：AXISx_GOTO 只有"
                 "「速度、位置和运动模式」，PLS 只有「频率和脉冲计数」，加减速时间"
                 "不在里面。超驰照样生效、轴照样走，但加减速改不了；要改它得改向导里"
                 "的组态或重新下装配置")
            continue
        if cmd == "AXISx_GOTO" and pr in PARAMS_PLS:
            _add(findings, "OV9", where,
                 f"AXISx_GOTO 这一路想改的是「{pr}」——官方给 GOTO 的可改参数只有"
                 "「速度、位置和运动模式」，频率与脉冲计数是 PLS 那一侧的。这一条改"
                 "不成，要改频率得走 PLS 那条路")
            continue
        if cmd == "PLS" and pr in PARAMS_GOTO:
            _add(findings, "OV9", where,
                 f"PLS 这一路想改的是「{pr}」——官方给 PLS 的可改参数只有「频率和脉冲"
                 "计数」，速度/位置/运动模式是 AXISx_GOTO 那一侧的。PLS 没有位置这个"
                 "概念，这一条改不成")
            continue

        # ---- 判不了：这一行用得到的列填了「不确定」
        unsure = []
        if fw == "不确定":
            unsure.append("固件版本（写的是「及以后」这类跨档写法，没落在 V2.7 / V2.8 及以后 / V2.6 及更早 任何一档里）"
                          if fw_spans(r.get("fw")) else "固件版本")
        if cmd == "不确定":
            unsure.append("这次执行的指令")
        if trg == "不确定":
            unsure.append("触发方式")
        if cmd == "AXISx_GOTO" and gm == "不确定":
            unsure.append("GOTO 运动模式")
        if cmd == "AXISx_GOTO" and rf == "不确定":
            unsure.append("零位建立没有")
        if cmd == "PLS" and pm == "不确定":
            unsure.append("PTO 模式")
        if cmd == "PLS" and en == "不确定":
            unsure.append("控制字节超驰开关")
        if trg == "同一指令再激活" and st == "不确定":
            unsure.append("START 是不是上升沿")
        if pr == "不确定":
            unsure.append("要改什么")
        if vd == "不确定":
            unsure.append("结论")
        if unsure:
            blind.append(f"{where}：" + "、".join(unsure)
                         + "——这几项没落到能判的那几档里，对应的判据没法定")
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
        out.append("这一行是通的：版本 V2.7 起、指令是 AXISx_GOTO 或 PLS、覆盖的是同一条"
                   "指令、模式落在超驰支持的那几档、触发条件（上升沿或控制字节开关）"
                   "满足、绝对模式之前零位已建立、要改的参数在这一路能改的范围里。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("S7-200 SMART 超驰（Override）")
    L.append("")
    L.append("官方来源：西门子下载中心 2024-01-11")
    L.append("  《S7-200 SMART 超驰功能》 materialaggregation_503")
    L.append("")
    L.append("一句话定位：超驰不是「发条新指令就能接上」，它有三道收窄。")
    L.append("  版本   V2.7 起才有")
    L.append("  指令   只在相同指令之间——AXISx_GOTO 覆盖 AXISx_GOTO，PLS 覆盖 PLS")
    L.append("  模式   GOTO 只在绝对与相对（模式 0 与 1）；PLS 只在 PTO 单段")
    L.append("")
    L.append("超驰是什么（官方原话）：")
    L.append("  「超驰是指运动控制指令之间相互覆盖的情况，用户可以用新的指令覆盖正在")
    L.append("   执行的命令，超驰功能一旦激活将会中止当前动作并立即执行新的命令。」")
    L.append("  「轴不用停止，可以平滑过渡到新的指令或是同一指令的新参数。」")
    L.append("")
    L.append("两条路，能改的东西不一样：")
    L.append("  AXISx_GOTO  模式   绝对运动、相对运动（模式 0 与 1）")
    L.append("              能改   速度、位置、运动模式")
    L.append("              触发   正在执行的 GOTO 再次被 START 上升沿激活；")
    L.append("                     或激活另一个 GOTO")
    L.append("  PLS         模式   PTO 单段")
    L.append("              能改   频率、脉冲计数")
    L.append("              触发   在 PTO 控制字节（SMB67 / SMB77 / SMB567）里使能")
    L.append("                     超驰响应，再通过上升沿重新激活；或激活另一个 PLS")
    L.append("")
    L.append("触发之后会发生什么（三句原话）：")
    L.append("  「如果速度已更改，CPU 将加速或减速，以达到新的目标速度」")
    L.append("  「如果运动方向改变，CPU 将减速至停止，然后再沿更改的方向运动」")
    L.append("  「超驰中的无效组态，将打断当前的运动（比如新的AXISx_GOTO指令为绝对")
    L.append("   运动模式，但触发指令之前未建立参考点）」")
    L.append("")
    L.append("不支持超驰的：")
    L.append("  AXISx_RSEEK（回原点）、AXISx_MAN（手动）、AXISx_LDPOS（设零位）")
    L.append("  GOTO 的模式 2 与 3（单速连续正转 / 反转）、PLS 的 PTO 多段")
    L.append("  跨指令（GOTO 覆盖 PLS 或反过来）")
    L.append("")
    L.append("十条码（同一个问题只报第一处；OV9 是 WARN，其余九条是 ERROR）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：OV0 -> OV1 -> OV2 -> OV3 -> OV4 -> OV5 -> OV6 -> OV7 -> "
             "OV8 -> OV9")
    L.append("  认不出最先；然后按「越早越致命」排：版本（功能在不在）-> 指令（这一条")
    L.append("  有没有超驰）-> 跨不跨指令 -> 模式（这一档支不支持）-> 触发条件")
    L.append("  （开关与上升沿）-> 触发之后的后果 -> 参数能不能改。")
    L.append("  前六条是「超驰根本不会触发」，OV7 与 OV8 是「触发了但不是你要的结果」，")
    L.append("  OV9 是「触发了也改不成」——所以它是 WARN，轴照样走。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("超驰这条链上的四段，各有各的卡点")
    L.append("")
    L.append("第一段：功能在不在（OV1 / OV2 / OV3）")
    L.append("  版本   V2.7 起。V2.6 及更早没有这个功能，程序怎么写都不会「接上」")
    L.append("  指令   只有 AXISx_GOTO 与 PLS。回原点、手动、设零位都没有")
    L.append("  覆盖   只在相同指令之间。跨指令不会超驰，只会先停再走")
    L.append("")
    L.append("第二段：这一档支不支持（OV4 / OV5）")
    L.append("  GOTO   绝对（模式 0）与相对（模式 1）支持；")
    L.append("         单速连续正转（模式 2）与反转（模式 3）不支持")
    L.append("  PLS    PTO 单段支持；多段（包络）不支持")
    L.append("")
    L.append("第三段：触发条件（OV6 / OV7）")
    L.append("  GOTO   同一个指令再激活要 START 上升沿；")
    L.append("         激活另一个 GOTO 不需要（那是另一条指令实例）")
    L.append("  PLS    先要在控制字节里使能超驰响应，再用上升沿重新激活；")
    L.append("         激活另一个 PLS 同样要先使能")
    L.append("  开关   SMB67 / SMB77 / SMB567——三个通道各一个")
    L.append("")
    L.append("第四段：触发之后（OV8 / OV9）")
    L.append("  零位   绝对模式超驰时，触发之前零位必须已建立，否则打断当前运动")
    L.append("  参数   GOTO 能改速度/位置/运动模式；PLS 能改频率/脉冲计数")
    L.append("         加减速时间两边都改不了")
    L.append("")
    L.append("四段是串联的：前一段不成立，后一段的现象会看起来像前一段的问题。")
    L.append("典型误判是「超驰没生效」就去查控制字节，而实际是用了模式 2 的单速连续")
    L.append("旋转——那一路本来就没有超驰。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "axis": "轴0", "cmd": "AXISx_GOTO",
             "trigger": "同一指令再激活", "fw": "V2.7", "gmode": "绝对",
             "pmode": "不适用", "enabled": "不适用", "start": "上升沿",
             "ref": "是", "params": "速度", "verdict": "正常", "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    # ---- 干净行（退 0）
    mk(1)
    mk(2, gmode="相对", trigger="激活另一个同指令", start="不适用", params="位置")
    mk(3, cmd="PLS", gmode="不适用", pmode="单段", enabled="是", ref="不适用",
       params="频率")
    mk(4, cmd="PLS", gmode="不适用", pmode="单段", enabled="是",
       trigger="激活另一个同指令", start="不适用", ref="不适用", params="脉冲数")
    mk(5, params="运动模式")
    mk(6, params="不适用")

    # ---- OV1 版本门槛
    mk(7, fw="V2.6")
    mk(8, fw="V2.0")
    # ---- OV2 指令不支持
    mk(9, cmd="AXISx_RSEEK", gmode="不适用")
    mk(10, cmd="AXISx_MAN", gmode="不适用")
    mk(11, cmd="AXISx_LDPOS", gmode="不适用")
    # ---- OV3 跨指令（V2.7）
    mk(12, trigger="跨指令")
    mk(13, cmd="PLS", gmode="不适用", pmode="单段", enabled="是",
       trigger="跨指令", ref="不适用", params="频率")
    # ---- OV4 GOTO 单速连续旋转
    mk(14, gmode="单速连续正转")
    mk(15, gmode="单速连续反转")
    # ---- OV5 PLS 多段
    mk(16, cmd="PLS", gmode="不适用", pmode="多段", enabled="是", ref="不适用",
       params="频率")
    # ---- OV6 控制字节没使能
    mk(17, cmd="PLS", gmode="不适用", pmode="单段", enabled="否", ref="不适用",
       params="频率")
    # ---- OV7 不是上升沿
    mk(18, start="电平保持")
    # ---- OV8 绝对 + 零位没建立
    mk(19, ref="否")
    # ---- OV9 参数不在这一路
    mk(20, params="加减速时间")
    mk(21, params="频率")
    mk(22, cmd="PLS", gmode="不适用", pmode="单段", enabled="是", ref="不适用",
       params="速度")
    mk(23, cmd="PLS", gmode="不适用", pmode="单段", enabled="是", ref="不适用",
       params="位置")

    # ---- OV0 五种
    mk(24, cmd="AXISx_HOME")
    mk(25, trigger="看情况")
    mk(26, gmode="快速定位")
    mk(27, verdict="说不好")
    mk(28, fw="V2.x")

    # ---- 盲区：跨版本外推（关键那一条）
    mk(29, fw="V2.8 及以后", trigger="跨指令")
    mk(30, fw="V3.3", trigger="跨指令")
    # ---- 盲区：逐列不确定
    mk(31, fw="不确定")
    mk(32, cmd="不确定", gmode="不确定")
    mk(33, trigger="不确定")
    mk(34, gmode="不确定")
    mk(35, cmd="PLS", gmode="不适用", pmode="不确定", enabled="是", ref="不适用",
       params="频率")
    mk(36, cmd="PLS", gmode="不适用", pmode="单段", enabled="不确定",
       ref="不适用", params="频率")
    mk(37, start="不确定")
    mk(38, ref="不确定")
    mk(39, params="不确定")
    mk(40, verdict="不确定")

    # ---- 钉住不误报：相对模式 + 另一个指令实例，START 不需要上升沿
    mk(41, gmode="相对", trigger="激活另一个同指令", start="电平保持", params="速度")
    # ---- 钉住不误报：PLS 单段 + 另一个 PLS，同样不需要 START 上升沿
    mk(42, cmd="PLS", gmode="不适用", pmode="单段", enabled="是",
       trigger="激活另一个同指令", start="电平保持", ref="不适用", params="频率")
    # ---- 钉住不误报：GOTO 相对模式，零位没建立也不该报 OV8
    mk(43, gmode="相对", ref="否")
    # ---- 钉住不误报：V2.8 跨指令落盲区，而 V2.7 同样的行报 OV3（与第 12 行对照）
    mk(44, fw="V2.7 及以后", trigger="跨指令")

    return D


def _demo_csv() -> str:
    cols = ["seg", "axis", "cmd", "trigger", "fw", "gmode", "pmode", "enabled",
            "start", "ref", "params", "verdict", "note"]
    cn = ["段号", "轴名", "这次执行的指令", "触发方式", "固件", "GOTO 运动模式",
          "PLS 的 PTO 模式", "控制字节使能超驰", "再触发的 START", "参考点已建立",
          "要改什么", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 超驰（Override）的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三道收窄、两条路、十条码与判定先后")
    sub.add_parser("paths", help="超驰这条链的四段与各自卡点")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对超驰表")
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
