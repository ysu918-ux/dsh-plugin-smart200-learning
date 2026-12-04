#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hsc_check.py — 高速计数器（HSC）组态核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：HSC 这块的规则几乎全是**查表能查、算账能算**，但现场总在
四个地方栽，而且每一个都"编译不报、下载不报、就是不计数"：

  1. **SMART 只有 8 种模式**（0/1/3/4/6/7/9/10）。缺的 2/5/8/11 正是经典 S7-200
     里"带外部启动端"的那四种——官方明说"**S7-200 SMART 均不支持带外部启动端
     的高速计数器**"，所以从 200 移植过来的程序里写模式 2 会直接不工作。
  2. **HSC1 和 HSC3 只有一个输入点**（HSC1=I0.1、HSC3=I0.3），因此**只能做模式 0**。
     给它们选 A/B 相或带复位的模式，向导里根本配不出来；照抄别人的表就会配错。
  3. **滤波在计数之前**。官方表 8 给了"滤波时间 ↔ 可检测最大频率"的对应，
     而且这句话里最关键的是"**包括方向和复位输入**"——只调时钟那一路不够。
  4. **地址不是按 +10 递推的**。HSC3 的新当前值是 `SMD138`，不是 `SMD68`。

第 3 条还能算出来：官方那 13 行表全部满足

    可检测最大频率 = min( 1 / (2 × 滤波时间), 型号频率上限 )

例如 6.4 μs → 78 kHz、12.8 μs → 39 kHz、0.2 ms → 2.5 kHz、6.4 ms → 78 Hz。
所以"我这 100 kHz 编码器配 12.8 μs 滤波行不行"不用猜：39 kHz < 100 kHz，必丢。

它查这些（C 系列）：
  C0  计数器编号认不出，或超出该型号+固件支持的路数
  C1  模式不在 SMART 支持的 8 种里（2/5/8/11/12 是"带外部启动端"的）
  C2  该路 HSC 不支持这个模式（HSC1/HSC3 只有 1 个输入点，只能模式 0）
  C3  输入点与官方固定映射不符（V2：点由 HSC 号决定，用户改不了）
  C4  两路 HSC 抢同一个物理输入点（I0.1 / I0.3 是共用点）
  C5  V3 的时钟A 与 方向/时钟B 跨了字节（必须同 IB0 或同 IB1）
  C6  滤波时间与目标频率不匹配（按官方公式算，超了必丢脉冲）
  C7  方向/复位输入的滤波与时钟不一致（官方明说滤波包括这两路）
  C8  新当前值 / 新预置值地址抄错（HSC3 是 SMD138 不是 SMD68）
  C9  中断事件与该 HSC / 该模式不匹配
  C10 倍频填错：非 A/B 相模式没有倍频；A/B 相 1 倍速必须显式写 1（默认 0 是 4 倍）
  C11 频率模式要求固件 V2.8 及以上
  C12 输入电平：5V 编码器接 15V 逻辑输入读不到；集电极开路要下拉电阻
  C13 A/B 相（模式 9/10）可用路数少于总路数

用法：
  python hsc_check.py demo
  python hsc_check.py map
  python hsc_check.py calc --filter 12.8us --model ST40 --firmware V2.3
  python hsc_check.py calc --freq 100k --model SR20 --firmware V2.3
  python hsc_check.py check 组态.csv
  python hsc_check.py check 组态.csv --model ST40 --firmware V2.3 --json

CSV 列（一行一个计数器，表头可用中文别名，顺序随意，缺列即不判）：
  hsc / 计数器            必填：HSC0 ~ HSC7
  mode / 模式             必填：0/1/3/4/6/7/9/10
  model / 型号            选填：ST40、SR20、CR40s…（也可用 --model 给全局默认）
  firmware / 固件         选填：V2.3、V3.0…（也可用 --firmware 给全局默认）
  freq / 目标频率         选填：100k、100kHz、200000（外部脉冲频率，不是计数值变化率）
  filter / 输入滤波       选填：0.2us / 12.8us / 0.2ms / 6.4ms（**必须带单位**）
  clock / 时钟点          选填：I0.0（V2 固定；V3 可在 I0.0~I1.7 选）
  dir / 方向点            选填：模式 3/4/6/7/9/10 用
  reset / 复位点          选填：模式 1/4/7/10 用
  dir_filter / 方向滤波   选填，用来查"方向/复位滤波与时钟不一致"
  reset_filter / 复位滤波 选填
  ratio / 倍频            选填：1x / 4x
  event / 中断事件        选填：中断事件号，如 12
  cv_addr / 新CV地址      选填：SMD38…
  pv_addr / 新PV地址      选填：SMD42…
  freq_mode / 频率模式    选填：是 / 否
  level / 编码器电平      选填：5V / 24V / 集电极开路

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。V3 的 HSC6/HSC7 与本地编码器轴共享资源这件事只在
      命中 HSC6/7 时提示一句，不做资源预算（那是 official-advanced.md §1 的范围）。
      HSC4/HSC5 的中断事件号：官方那张中断对照表是"4 路时代"写的（29/30/31/33 标
      "-"），V2.3 起有 6 路但表没更新，所以 HSC4/HSC5 的事件号一律进盲区、不判。
      编码器实际波形、屏蔽接地、线长这些电气问题离线看不到。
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

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9",
                "C10", "C11", "C12", "C13")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只判组态表这一层：不判程序里 HSC 指令怎么调、不判编码器接线与屏蔽",
    "没写单位的滤波值不判（猜错方向比不判更害人）；HSC4/HSC5 的事件号官方对照表未更新，不判",
    "只做 S7-200 SMART：V3 的 HSC6/HSC7 与编码器轴共享资源只提示、不做预算",
    "编码器波形、屏蔽接地、线长这些电气问题离线看不到（要示波器）",
]

# ---------------------------------------------------------------- 官方口径
# 表4/表5：SMART 支持 8 种模式。槽位 0=时钟/时钟A/增时钟，1=方向/时钟B/减时钟，2=复位
MODE_SLOTS = {
    "0": (0,),
    "1": (0, 2),
    "3": (0, 1),
    "4": (0, 1, 2),
    "6": (0, 1),
    "7": (0, 1, 2),
    "9": (0, 1),
    "10": (0, 1, 2),
}
MODE_DESC = {
    "0": "内部方向控制单相",
    "1": "单相 + 外部复位",
    "3": "外部方向控制单相",
    "4": "外部方向 + 外部复位",
    "6": "双相增减时钟",
    "7": "双相增减时钟 + 外部复位",
    "9": "A/B 相正交",
    "10": "A/B 相正交 + 外部复位",
}
# 官方原话：S7-200 SMART 不支持模式 2、5、8、11、12
UNSUPPORTED_MODES = {"2", "5", "8", "11", "12"}
# 带方向/时钟B 输入的模式（C9 判"方向改变中断"用）
DIR_MODES = {"3", "4", "6", "7", "9", "10"}
RESET_MODES = {"1", "4", "7", "10"}
AB_MODES = {"9", "10"}

# 表3（官方迁移页）：V2 的输入点是固定的，由 HSC 号决定，用户改不了
V2_INPUTS = {
    0: ("I0.0", "I0.1", "I0.4"),
    1: ("I0.1", None, None),          # HSC1 只有 1 个输入点 → 只能模式 0
    2: ("I0.2", "I0.3", "I0.5"),
    3: ("I0.3", None, None),          # HSC3 同理
    4: ("I0.6", "I0.7", "I1.2"),
    5: ("I1.0", "I1.1", "I1.3"),
}
SLOT_NAME = ("时钟", "方向/时钟B", "复位")

# 表6：寻址。注意 HSC3 跳到 138，不是 68
NEW_CV = {0: "SMD38", 1: "SMD48", 2: "SMD58", 3: "SMD138", 4: "SMD148", 5: "SMD158"}
NEW_PV = {0: "SMD42", 1: "SMD52", 2: "SMD62", 3: "SMD142", 4: "SMD152", 5: "SMD162"}
# 表6：频率模式（V2.8+）。类型 0=计数 1=频率；采样周期 0=1s 1=100ms 2=10ms
HSC_TYPE_SM = {0: "SMB195", 1: "SMB197", 2: "SMB199", 3: "SMB201", 4: "SMB203", 5: "SMB205"}
HSC_SAMPLE_SM = {0: "SMB196", 1: "SMB198", 2: "SMB200", 3: "SMB202", 4: "SMB204", 5: "SMB206"}

# 表6（官方迁移页"中断事件对照"）：SMART 支持的事件号，只覆盖 HSC0~HSC3
EVENT_OK = {
    12: (0, "当前值=预置值"),
    13: (1, "当前值=预置值"),
    16: (2, "当前值=预置值"),
    17: (2, "方向改变"),
    18: (2, "外部复位"),
    27: (0, "方向改变"),
    28: (0, "外部复位"),
    32: (3, "当前值=预置值"),
}
EVENT_DEAD = {
    14: "HSC1 方向改变",
    15: "HSC1 外部复位",
    29: "HSC4 当前值=预置值",
    30: "HSC4 方向改变",
    31: "HSC4 外部复位",
    33: "HSC5 当前值=预置值",
}
# 事件号 → 需要该模式具备哪种输入
EVENT_NEEDS_SLOT = {"方向改变": 1, "外部复位": 2}

# 表8：输入滤波 ↔ 可检测最大频率。用来自证公式，也用来在 map 里打表
FILTER_TABLE = [
    ("0.2us", "200 kHz（标准型）/ 100 kHz（紧凑型、经济型）"),
    ("0.4us", "200 kHz / 100 kHz"),
    ("0.8us", "200 kHz / 100 kHz"),
    ("1.6us", "200 kHz / 100 kHz"),
    ("3.2us", "156 kHz / 100 kHz"),
    ("6.4us", "78 kHz"),
    ("12.8us", "39 kHz"),
    ("0.2ms", "2.5 kHz"),
    ("0.4ms", "1.25 kHz"),
    ("0.8ms", "625 Hz"),
    ("1.6ms", "312 Hz"),
    ("3.2ms", "156 Hz"),
    ("6.4ms", "78 Hz"),
    ("12.8ms", "39 Hz"),
]

FIELDS = {
    "hsc": ("hsc", "计数器", "高速计数器", "hsc号", "counter"),
    "mode": ("mode", "模式", "计数模式", "工作模式"),
    "model": ("model", "型号", "cpu", "cpu型号", "机型"),
    "firmware": ("firmware", "固件", "固件版本", "版本", "fw"),
    "freq": ("freq", "目标频率", "频率", "脉冲频率", "输入频率"),
    "filter": ("filter", "输入滤波", "滤波", "滤波时间"),
    "clock": ("clock", "时钟点", "时钟", "时钟输入", "脉冲点", "a相", "时钟a"),
    "dir": ("dir", "方向点", "方向", "方向输入", "b相", "时钟b"),
    "reset": ("reset", "复位点", "复位", "复位输入", "z相"),
    "dir_filter": ("dir_filter", "方向滤波", "方向滤波时间"),
    "reset_filter": ("reset_filter", "复位滤波", "复位滤波时间"),
    "ratio": ("ratio", "倍频", "计数倍频", "倍速", "计数速率"),
    "event": ("event", "中断事件", "事件", "事件号"),
    "cv_addr": ("cv_addr", "新cv地址", "新cv", "cv地址", "当前值地址"),
    "pv_addr": ("pv_addr", "新pv地址", "新pv", "pv地址", "预置值地址"),
    "freq_mode": ("freq_mode", "频率模式", "测量模式"),
    "level": ("level", "编码器电平", "电平", "信号电平", "输出形式"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def _num(text: str) -> float | None:
    s = (text or "").strip().replace(",", "").replace("，", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------- 归一化
def norm_hsc(text: str) -> int | None:
    """HSC0 / hsc 3 / 3 / HC3 → 整数号。"""
    s = (text or "").strip().upper().replace(" ", "")
    m = re.search(r"(?:HSC|HC)?0*(\d+)", s)
    if not m:
        return None
    return int(m.group(1))


def norm_mode(text: str) -> str | None:
    s = (text or "").strip().lower()
    s = re.sub(r"^(?:模式|mode)\s*", "", s)
    m = re.search(r"\d+", s)
    if not m:
        return None
    return m.group(0).lstrip("0") or "0"


def norm_point(text: str) -> str | None:
    """I0.0 / i0.0 / 0.0 → I0.0。"""
    s = (text or "").strip().upper().replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"\d+\.\d+", s):
        s = "I" + s
    if re.fullmatch(r"I\d+\.\d+", s):
        return s
    return None


def point_byte(pt: str) -> int | None:
    m = re.fullmatch(r"I(\d+)\.\d+", pt or "")
    return int(m.group(1)) if m else None


def parse_filter(text: str) -> tuple[float | None, str | None]:
    """滤波时间 → 秒。返回 (秒, 错误)。错误 'nounit' / 'bad'。

    **没写单位一律不猜**：官方给的候选值 0.2/0.4/0.8/1.6/3.2/6.4/12.8 在 μs 和 ms
    里各出现一遍，同一个数字差 1000 倍。这就是 pitfalls.md 第 45 条那个坑。
    """
    s = (text or "").strip().lower().replace("μ", "u").replace(" ", "")
    if not s:
        return None, None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(us|ums|微秒|ms|毫秒|s|秒)?", s)
    if not m:
        return None, "bad"
    val = float(m.group(1))
    unit = m.group(2)
    if unit in ("us", "ums", "微秒"):
        return val * 1e-6, None
    if unit in ("ms", "毫秒"):
        return val * 1e-3, None
    if unit in ("s", "秒"):
        return val, None
    return None, "nounit"


def parse_freq(text: str) -> float | None:
    """目标频率 → Hz。100k / 100kHz / 200000 / 1.5M 都认。"""
    s = (text or "").strip().lower().replace(" ", "").replace("hz", "")
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kmg]?)", s)
    if not m:
        return None
    val = float(m.group(1))
    mult = {"": 1.0, "k": 1e3, "m": 1e6, "g": 1e9}[m.group(2)]
    return val * mult


def norm_model(text: str) -> str | None:
    """ST40 / SR20 / CR40s → 归一化型号（大写、去空格）。"""
    s = (text or "").strip().upper().replace(" ", "").replace("-", "")
    m = re.search(r"(CR|ST|SR)(\d+)S?", s)
    return f"{m.group(1)}{m.group(2)}" if m else None


def model_family(model: str | None) -> str | None:
    """std = 标准型（ST/SR）；compact = 经济型（CR）。"""
    if not model:
        return None
    return "compact" if model.startswith("CR") else "std"


def parse_fw(text: str) -> tuple[int, int] | None:
    s = (text or "").strip().upper().replace(" ", "")
    m = re.search(r"V?(\d+)\.(\d+)", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"V(\d+)$", s)
    if m:
        return int(m.group(1)), 0
    return None


def capacity(model: str | None, fw: tuple[int, int] | None) -> dict | None:
    """型号 + 固件 → 路数与频率上限（官方表 1/表 2/表 3 与正文）。

    mixed=True 表示该型号 6 路里有两路只有 30 kHz（A/B 相只有 20 kHz）——
    官方**没有说哪两路**，所以只能提示、不能判死。
    """
    fam = model_family(model)
    if not fam or not fw:
        return None
    major, minor = fw
    if major >= 3:
        return {"count": 8, "single": 200_000, "ab": 200_000, "ab_paths": 8,
                "mixed": False, "note": "V3.0 起 8 路；单相与 A/B 相均 200 kHz，A/B 4 倍频 800 kHz"}
    if major == 2 and minor >= 3:
        if fam == "std":
            return {"count": 6, "single": 200_000, "ab": 100_000, "ab_paths": 4,
                    "mixed": True,
                    "note": "V2.3 起 6 路：单相 4@200 kHz + 2@30 kHz；A/B 相 2@100 kHz + 2@20 kHz"}
        return {"count": 4, "single": 100_000, "ab": 50_000, "ab_paths": 2,
                "mixed": False, "note": "经济型 CR：4 路，单相 100 kHz、A/B 相 50 kHz"}
    if major == 2:
        if fam == "std":
            return {"count": 4, "single": 200_000, "ab": 100_000, "ab_paths": 2,
                    "mixed": False, "note": "V2.0~V2.2 标准型：4 路，单相 200 kHz、A/B 相 100 kHz"}
        return {"count": 4, "single": 100_000, "ab": 50_000, "ab_paths": 2,
                "mixed": False, "note": "V2.0~V2.2 经济型：4 路，单相 100 kHz、A/B 相 50 kHz"}
    # V1.x
    if fam == "std":
        return {"count": 4, "single": 60_000, "ab": 40_000, "ab_paths": 2,
                "mixed": False, "note": "V1.0 标准型：4 路，单相 60 kHz、A/B 相 40 kHz"}
    return {"count": 4, "single": 30_000, "ab": 20_000, "ab_paths": 2,
            "mixed": False, "note": "V1.0 经济型（CR40）：4 路，单相 30 kHz、A/B 相 20 kHz"}


def filter_options() -> list[float]:
    """官方系统块里可选的滤波时间（秒），从小到大。"""
    out = []
    for text, _ in FILTER_TABLE:
        sec, err = parse_filter(text)
        if sec and not err:
            out.append(sec)
    return sorted(out)


def suggest_filter(need_sec: float) -> float | None:
    """在官方可选项里挑"不超过 need_sec 的最大一档"。

    比直接报 1/(2f) 有用：现场要在下拉框里选一个，5 μs 根本选不出来。
    """
    ok = [s for s in filter_options() if s <= need_sec + 1e-15]
    return max(ok) if ok else None


def max_hz_by_filter(sec: float, cap_hz: float) -> int:
    """官方表 8 的公式：可检测最大频率 = min(1/(2T), 型号上限)。

    13 行全部对得上：6.4 μs→78 kHz、12.8 μs→39 kHz、0.2 ms→2.5 kHz、6.4 ms→78 Hz。
    """
    if sec <= 0:
        return int(cap_hz)
    return int(min(1.0 / (2.0 * sec), cap_hz))


def fmt_hz(hz: float) -> str:
    """三位有效数字：官方表里的 156 / 39 / 78 / 312 / 625 / 2.5 都能对上。"""
    if hz >= 1e6:
        return f"{hz / 1e6:.3g} MHz"
    if hz >= 1e3:
        return f"{hz / 1e3:.3g} kHz"
    return f"{hz:.3g} Hz"


def fmt_filter(sec: float) -> str:
    if sec < 1e-3:
        return f"{sec * 1e6:.3g} μs"
    return f"{sec * 1e3:.3g} ms"


def low_voltage_inputs(model: str | None, fw: tuple[int, int] | None) -> set[str] | None:
    """哪些输入是"低电平逻辑"（4 V/8 mA 有效、1 V/1 mA 无效）。

    官方表 9（V2）：ST20/ST30 的 I0.0~I0.3 与 I0.6~I0.7；ST40/ST60 的 I0.0~I0.3。
    官方表 10（V3）：ST40/ST60 的 I0.0~I0.7。
    SR/CR 全系列都是 15 V/2.5 mA 逻辑，没有低电平输入。

    **返回 None = 官方表没列这个型号，判不了**。表 9/10 只列 ST20/ST30/ST40/ST60
    四个型号——`ST32` 这类 G2 型号不在里面。以前这里对它返回空集，等于断言
    「ST32 一个低电平输入都没有」，C12 随后还会写出「官方表：ST32 的低电平逻辑
    输入只有（没有）」这种**官方没说过的话**。空集是结论，None 才是「没读到」。
    """
    if not model:
        return None
    if model_family(model) == "compact" or model.startswith("SR"):
        return set()
    num = model[2:]
    if num not in ("20", "30", "40", "60"):
        return None                      # ST32 等：官方表 9/10 没列
    if fw and fw[0] >= 3:
        return {f"I0.{i}" for i in range(8)} if num in ("40", "60") else set()
    if num in ("20", "30"):
        return {f"I0.{i}" for i in range(4)} | {"I0.6", "I0.7"}
    return {f"I0.{i}" for i in range(4)}


def norm_ratio(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s in ("1", "1x", "1倍", "1倍频", "1倍速", "×1"):
        return "1x"
    if s in ("4", "4x", "4倍", "4倍频", "4倍速", "×4"):
        return "4x"
    return None


def norm_level(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if "5" in s:
        return "5v"
    if "24" in s:
        return "24v"
    if "集电极" in s or "oc" in s or "npn" in s or "pnp" in s:
        return "oc"
    return None


def norm_yes(text: str) -> bool | None:
    s = (text or "").strip().lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "1", "true", "√", "有"):
        return True
    if s in ("否", "n", "no", "0", "false", "×", "无"):
        return False
    return None


# ---------------------------------------------------------------- 读表
def load_rows(path: Path, model: str | None = None,
              fw: tuple[int, int] | None = None) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "组态表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "组态表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        hsc_raw = _pick(row, "hsc")
        if not hsc_raw:
            continue
        r_model = norm_model(_pick(row, "model")) or model
        r_fw = parse_fw(_pick(row, "firmware")) or fw
        fsec, ferr = parse_filter(_pick(row, "filter"))
        dsec, derr = parse_filter(_pick(row, "dir_filter"))
        rsec, rerr = parse_filter(_pick(row, "reset_filter"))
        ev_raw = _pick(row, "event")
        out.append({
            "line": i,
            "hsc": norm_hsc(hsc_raw),
            "hsc_raw": hsc_raw,
            "mode": norm_mode(_pick(row, "mode")),
            "mode_raw": _pick(row, "mode"),
            "model": r_model,
            "model_raw": _pick(row, "model"),
            "fw": r_fw,
            "fw_raw": _pick(row, "firmware"),
            "freq": parse_freq(_pick(row, "freq")),
            "freq_raw": _pick(row, "freq"),
            "filter": fsec, "filter_raw": _pick(row, "filter"), "filter_err": ferr,
            "clock": norm_point(_pick(row, "clock")),
            "clock_raw": _pick(row, "clock"),
            "dir": norm_point(_pick(row, "dir")),
            "reset": norm_point(_pick(row, "reset")),
            "dir_filter": dsec, "dir_filter_err": derr,
            "reset_filter": rsec, "reset_filter_err": rerr,
            "ratio": norm_ratio(_pick(row, "ratio")),
            "ratio_raw": _pick(row, "ratio"),
            "event": int(ev_raw) if ev_raw.isdigit() else None,
            "event_raw": ev_raw,
            "cv_addr": (_pick(row, "cv_addr") or "").upper().replace(" ", ""),
            "pv_addr": (_pick(row, "pv_addr") or "").upper().replace(" ", ""),
            "freq_mode": norm_yes(_pick(row, "freq_mode")),
            "level": norm_level(_pick(row, "level")),
            "level_raw": _pick(row, "level"),
        })
    if not out:
        return [], "组态表里没有一行填了计数器号"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    # 先算一遍每行"该用哪几个输入点"，供 C3/C4 共用
    claimed: dict[str, list[str]] = {}

    for r in rows:
        subj = f"HSC{r['hsc'] if r['hsc'] is not None else r['hsc_raw']}（第 {r['line']} 行）"
        cap = capacity(r["model"], r["fw"])
        is_v3 = bool(r["fw"] and r["fw"][0] >= 3)

        # ---- C0 编号与路数 ----
        if r["hsc"] is None:
            add("C0", "ERROR", subj, f"计数器号认不出：{r['hsc_raw']}",
                "写 HSC0 ~ HSC7")
            continue
        if cap is None:
            blind.append(f"{subj} 没给型号或固件，路数与频率上限未判（C0/C6/C13）")
        elif r["hsc"] >= cap["count"]:
            fw_txt = r["fw_raw"] or f"V{r['fw'][0]}.{r['fw'][1]}"
            add("C0", "ERROR", subj,
                f"{r['model']} + {fw_txt} 只有 "
                f"{cap['count']} 路 HSC（HSC0~HSC{cap['count'] - 1}）",
                f"官方：{cap['note']}。写 HSC{r['hsc']} 不会工作，"
                "编译和下载都不报错")
        if r["hsc"] in (6, 7):
            add("C0", "INFO", subj, "用到了 HSC6/HSC7",
                "官方：HSC6/HSC7 与本地编码器轴共享资源——启用其中一个只剩 1 个"
                "本地编码器轴，两个都启用则没有本地编码器轴。别把 HSC 路数和"
                "编码器轴容量分别查完就以为能满配（详见 references/official-advanced.md §1）",
                basis="official")

        # ---- C1 模式合法性 ----
        if r["mode"] is None:
            add("C1", "ERROR", subj, f"模式认不出：{r['mode_raw'] or '(空)'}",
                "写 0/1/3/4/6/7/9/10")
            continue
        if r["mode"] in UNSUPPORTED_MODES:
            add("C1", "ERROR", subj,
                f"模式 {r['mode']} 在 S7-200 SMART 上不存在",
                "官方：SMART 只有 8 种模式（0/1/3/4/6/7/9/10）。缺的 2/5/8/11/12 "
                "正是经典 S7-200 里「带外部启动端」的那几种，而官方明说"
                "「S7-200 SMART 均不支持带外部启动端的高速计数器」。"
                "从 200 移植过来的程序照抄模式号，会编译能过、就是不计数")
            continue

        slots = MODE_SLOTS[r["mode"]]

        # ---- C2 该路不支持这个模式（HSC1/HSC3 只有 1 个输入点）----
        mode_impossible = False
        if not is_v3 and r["hsc"] in V2_INPUTS:
            pts = V2_INPUTS[r["hsc"]]
            missing = [s for s in slots if pts[s] is None]
            if missing:
                mode_impossible = True
                only = pts[0]
                add("C2", "ERROR", subj,
                    f"HSC{r['hsc']} 只有 1 个输入点（{only}），"
                    f"做不了模式 {r['mode']}（{MODE_DESC[r['mode']]}）",
                    f"官方表里 HSC1=I0.1、HSC3=I0.3 都只有时钟一路，"
                    f"所以这两路只能做模式 0。要用模式 {r['mode']} 得换到 "
                    "HSC0/HSC2/HSC4/HSC5 上")

        # ---- C3 输入点与官方固定映射 ----
        if not is_v3 and r["hsc"] in V2_INPUTS:
            pts = V2_INPUTS[r["hsc"]]
            given = {0: r["clock"], 1: r["dir"], 2: r["reset"]}
            for slot in (0, 1, 2):
                got = given[slot]
                exp = pts[slot]
                if not got:
                    continue
                if slot in slots:
                    if exp and got != exp:
                        add("C3", "ERROR", subj,
                            f"{SLOT_NAME[slot]}点填的是 {got}，官方固定是 {exp}",
                            "V2 的 HSC 输入点由计数器号决定，用户在系统块里改不了；"
                            "填错说明这张表不是从系统块抄的，或者接线接到了别的端子上")
                    # exp 为 None 时 C2 已经报过"该路做不了这个模式"，这里不再重复
                elif exp is None:
                    add("C3", "ERROR", subj,
                        f"HSC{r['hsc']} 没有{SLOT_NAME[slot]}输入，却填了 {got}",
                        f"官方表里 HSC{r['hsc']} 只有 {pts[0]} 一路输入——"
                        f"写 {got} 说明这一路是按别的计数器抄的")
                else:
                    add("C3", "WARN", subj,
                        f"模式 {r['mode']} 用不到{SLOT_NAME[slot]}输入，却填了 {got}",
                        f"{SLOT_NAME[slot]}在 {got} 上没错，但模式 {r['mode']}"
                        f"（{MODE_DESC[r['mode']]}）只用 "
                        f"{'、'.join(SLOT_NAME[x] for x in slots)}。"
                        "向导里用不到的项是灰的，填了说明表不是从向导抄的")
            # 记下实际占用（用官方的点，而不是用户填的）
            for slot in slots:
                exp = pts[slot]
                if exp:
                    claimed.setdefault(exp, []).append(f"HSC{r['hsc']}")

        # ---- C5 V3 的跨字节限制 ----
        if is_v3:
            for pt in (r["clock"], r["dir"], r["reset"]):
                if pt and point_byte(pt) not in (0, 1):
                    add("C5", "ERROR", subj,
                        f"输入点 {pt} 超出 V3 的可选范围 I0.0~I1.7",
                        "V3.0 起 8 路 HSC 的脉冲/方向/复位可在 I0.0~I1.7 内选")
            b_clock = point_byte(r["clock"]) if r["clock"] else None
            b_dir = point_byte(r["dir"]) if r["dir"] else None
            if b_clock is not None and b_dir is not None and b_clock != b_dir:
                add("C5", "ERROR", subj,
                    f"时钟 A 在 IB{b_clock}、方向/时钟 B 在 IB{b_dir}，跨了字节",
                    "官方：同一通道的时钟 A 与方向/时钟 B 只能在 IB0（I0.0~I0.7）"
                    "或 IB1（I1.0~I1.7）中同时选择，不能跨字节")

        # ---- C6 滤波 vs 目标频率 ----
        cap_hz = None
        if cap:
            cap_hz = cap["ab"] if r["mode"] in AB_MODES else cap["single"]
        if r["filter_err"] == "nounit":
            add("C6", "WARN", subj,
                f"滤波时间 {r['filter_raw']} 没写单位",
                "官方给的候选值 0.2/0.4/0.8/1.6/3.2/6.4/12.8 在 μs 和 ms 里各出现一遍，"
                "同一个数字差 1000 倍。补上单位（如 1.6us 或 1.6ms）才能判",
                basis="official")
        elif r["filter_err"] == "bad":
            add("C6", "WARN", subj, f"滤波时间认不出：{r['filter_raw']}",
                "写 0.2us / 12.8us / 0.2ms / 6.4ms 这样")
        elif r["filter"] is not None and r["freq"] is not None and cap_hz:
            max_hz = max_hz_by_filter(r["filter"], cap_hz)
            if r["freq"] > max_hz:
                need = 1.0 / (2.0 * r["freq"])
                pick = suggest_filter(need)
                tip = (f"，可选项里能用的最大一档是 {fmt_filter(pick)}"
                       if pick else "，官方可选项里没有这么短的滤波")
                add("C6", "ERROR", subj,
                    f"目标 {fmt_hz(r['freq'])} 配 {fmt_filter(r['filter'])} 滤波，"
                    f"最多只能检到 {fmt_hz(max_hz)}",
                    f"官方：滤波在计数之前生效，被滤掉的脉冲 HSC 根本看不到。"
                    f"要数到 {fmt_hz(r['freq'])}，滤波得 ≤ {fmt_filter(need)}{tip}"
                    f"（公式：最大可检测频率 = 1 / (2 × 滤波时间)，再受型号上限 "
                    f"{fmt_hz(cap_hz)} 约束）")
            elif cap and cap["mixed"] and r["freq"] > (20_000 if r["mode"] in AB_MODES else 30_000) \
                    and not mode_impossible:
                tier = "20 kHz" if r["mode"] in AB_MODES else "30 kHz"
                add("C6", "WARN", subj,
                    f"目标 {fmt_hz(r['freq'])}：该型号有几路只能到 {tier}",
                    f"官方：{cap['note']}。**官方没说哪几路是低档的那几路**，"
                    "所以这条路到底能不能跑满高档频率，得按系统块概览或手册核对",
                    basis="official", conf="高度可能")
        elif r["filter"] is not None and r["freq"] is None:
            blind.append(f"{subj} 没给目标频率，滤波是否够用未判（C6）")
        elif r["freq"] is not None and r["filter"] is None:
            blind.append(f"{subj} 没给输入滤波，是否丢脉冲未判（C6）")

        # ---- C7 方向/复位输入的滤波 ----
        for slot, sec, err in ((1, r["dir_filter"], r["dir_filter_err"]),
                               (2, r["reset_filter"], r["reset_filter_err"])):
            if slot not in slots:
                continue
            if err == "nounit":
                add("C7", "WARN", subj, f"{SLOT_NAME[slot]}滤波没写单位",
                    "和时钟滤波一样，μs 与 ms 差 1000 倍")
            elif sec is not None and r["filter"] is not None and abs(sec - r["filter"]) > 1e-12:
                add("C7", "WARN", subj,
                    f"{SLOT_NAME[slot]}滤波是 {fmt_filter(sec)}，"
                    f"时钟是 {fmt_filter(r['filter'])}",
                    "官方原话：请务必把 HSC 的每路输入的滤波时间都组态成允许目标"
                    "速率的取值，**包括方向和复位输入**。方向/复位比时钟慢，"
                    "就会出现「数得对但方向翻不过来 / 复位不生效」")
            elif sec is None and r["filter"] is not None:
                blind.append(f"{subj} 用到{SLOT_NAME[slot]}输入，但没给它的滤波值（C7）")

        # ---- C8 新 CV / 新 PV 地址 ----
        if r["hsc"] in NEW_CV:
            for label, got, exp in (("新当前值", r["cv_addr"], NEW_CV[r["hsc"]]),
                                    ("新预置值", r["pv_addr"], NEW_PV[r["hsc"]])):
                if got and got != exp:
                    extra = ""
                    if r["hsc"] == 3 and got in ("SMD68", "SMD72", "SMD138", "SMD142"):
                        want = "138" if label == "新当前值" else "142"
                        extra = (f"（HSC3 不是按 +10 递推的——那是 HSC0~HSC2 的规律，"
                                 f"到 HSC3 就跳到 {want}）")
                    add("C8", "ERROR", subj,
                        f"{label}地址填的是 {got}，官方是 {exp}{extra}",
                        "官方表：新当前值 SMD38/48/58/**138**/148/158，"
                        "新预置值 SMD42/52/62/**142**/152/162；"
                        "当前计数值只读，是 HC0~HC5")

        # ---- C9 中断事件 ----
        if r["event"] is not None:
            ev = r["event"]
            if r["hsc"] in (4, 5):
                blind.append(f"{subj} 用了中断事件 {ev}：HSC4/HSC5 的事件号官方对照表"
                             "还是 4 路时代写的（29/30/31/33 标「-」），未更新，不判（C9）")
            elif ev in EVENT_OK:
                owner, kind = EVENT_OK[ev]
                if owner != r["hsc"]:
                    add("C9", "ERROR", subj,
                        f"中断事件 {ev}（{kind}）属于 HSC{owner}，不是 HSC{r['hsc']}",
                        "事件号与计数器是绑死的，挂错就是永远不触发")
                else:
                    need = EVENT_NEEDS_SLOT.get(kind)
                    if need is not None and need not in slots:
                        add("C9", "ERROR", subj,
                            f"绑了「{kind}」事件（{ev}），但模式 {r['mode']} 没有"
                            f"{SLOT_NAME[need]}端",
                            f"官方：模式 {r['mode']}（{MODE_DESC[r['mode']]}）只用 "
                            f"{'、'.join(SLOT_NAME[s] for s in slots)}。"
                            f"要用{SLOT_NAME[need]}中断，得换成带"
                            f"{SLOT_NAME[need]}的模式")
            elif ev in EVENT_DEAD:
                add("C9", "ERROR", subj,
                    f"中断事件 {ev}（{EVENT_DEAD[ev]}）在 SMART 上不支持",
                    "官方中断对照表里这一项是「-」。原因和模式缺 2/5/8/11 一样："
                    "HSC1/HSC3 没有方向和复位输入，HSC4/HSC5 那几项是 4 路时代的历史条目")
            else:
                blind.append(f"{subj} 中断事件 {ev} 不在官方对照表里，不判（C9）")
        elif r["event_raw"]:
            add("C9", "WARN", subj, f"中断事件认不出：{r['event_raw']}",
                "填事件号数字，如 12（HSC0 当前值=预置值）")

        # ---- C10 倍频 ----
        if r["mode"] in AB_MODES:
            if r["ratio"] == "1x":
                add("C10", "INFO", subj, "A/B 相选了 1 倍速",
                    "控制字里这一位是 **0=4 倍频、1=1 倍速**，默认 0 就是 4 倍频。"
                    "要 1 倍速必须显式写 1，否则实际读到的是脉冲数的 4 倍")
            elif r["ratio"] == "4x":
                add("C10", "INFO", subj, "A/B 相选了 4 倍频",
                    "4 倍频下 HC 值 = 脉冲数 × 4，按脉冲算位置/速度时要除 4；"
                    "官方另有一句：正交 4 倍计数率不等于外部脉冲频率提高 4 倍")
        elif r["ratio"]:
            add("C10", "WARN", subj,
                f"模式 {r['mode']} 不是 A/B 相，却填了倍频 {r['ratio_raw']}",
                "官方向导里「计数频率 1 倍速/4 倍速」这一项只对 A/B 相正交计数器有效，"
                "其它模式是灰的。填了说明这份组态不是从向导抄的")
        if r["ratio_raw"] and r["ratio"] is None:
            add("C10", "WARN", subj, f"倍频认不出：{r['ratio_raw']}",
                "写 1x 或 4x")

        # ---- C11 频率模式 ----
        if r["freq_mode"] is True:
            if r["fw"] and r["fw"] < (2, 8):
                add("C11", "ERROR", subj,
                    f"用了频率测量模式，但固件是 V{r['fw'][0]}.{r['fw'][1]}",
                    "官方：V2.8 固件起 HSC 才在计数模式之外增加频率模式。"
                    "早期固件写这几个 SM 位没有意义")
            elif r["hsc"] in HSC_TYPE_SM:
                add("C11", "INFO", subj, "频率测量模式",
                    f"类型位 {HSC_TYPE_SM[r['hsc']]}（0=计数模式、1=频率测量），"
                    f"采样周期 {HSC_SAMPLE_SM[r['hsc']]}"
                    "（0=1 s、1=100 ms、2=10 ms）。采样周期越短刷新越快、"
                    "但低频时分辨率越差")

        # ---- C12 输入电平 ----
        if r["level"] == "5v":
            low = low_voltage_inputs(r["model"], r["fw"])
            used = [p for p in (r["clock"], r["dir"], r["reset"]) if p]
            if low is None:
                blind.append(f"{subj} 型号 {r['model']} 的低电平输入官方表 9/表 10 "
                             "没列（只列 ST20 / ST30 / ST40 / ST60），C12 对它不判"
                             "——别把别的型号的结论套上去")
                bad = []
            else:
                bad = [p for p in used if p not in low]
            if bad and r["model"]:
                add("C12", "ERROR", subj,
                    f"5V 电平编码器接在 {'、'.join(bad)} 上，"
                    f"这些输入是 15 V/2.5 mA 逻辑，读不到",
                    f"官方表：{r['model']} 的低电平逻辑输入只有 "
                    f"{'、'.join(sorted(low)) or '（没有）'}。"
                    "5V 编码器要么接这些点，要么加电平转换")
        elif r["level"] == "oc":
            add("C12", "INFO", subj, "编码器是集电极开路输出",
                "官方：集电极开路输出要加下拉电阻，否则晶体管关断时没有东西把信号"
                "拉到低电平，转换时间取决于输入电阻和电容，会丢脉冲。"
                "官方给的值是 100 Ω / 5 W（24 V 输入下功率要够）")
        elif r["level"] == "24v":
            pass
        elif r["level_raw"]:
            add("C12", "WARN", subj, f"编码器电平认不出：{r['level_raw']}",
                "写 5V / 24V / 集电极开路")

    # ---- C4 两路 HSC 抢同一个输入点 ----
    for pt, owners in sorted(claimed.items()):
        uniq = sorted(set(owners))
        if len(uniq) > 1:
            add("C4", "ERROR", f"输入点 {pt}",
                f"被 {'、'.join(uniq)} 同时占用",
                "一个物理输入点只能承担一个功能。官方表里 HSC0 的 I0.1 与 HSC1 的"
                "时钟、HSC2 的 I0.3 与 HSC3 的时钟是同一个点——两路同时用就有一路"
                "数不到脉冲（改模式或换计数器）",
                basis="official", conf="高度可能")

    # ---- C13 A/B 相可用路数 ----
    ab_rows = [r for r in rows if r["mode"] in AB_MODES]
    if ab_rows and rows[0]["model"] and rows[0]["fw"]:
        cap = capacity(rows[0]["model"], rows[0]["fw"])
        if cap and len(ab_rows) > cap["ab_paths"]:
            add("C13", "WARN", f"{len(ab_rows)} 路 A/B 相",
                f"{rows[0]['model']} 的 A/B 相只有 {cap['ab_paths']} 路可用",
                f"官方：{cap['note']}。把「单相/双相」那行和「A/B 相」那行的数字"
                "相加就知道 A/B 相的路数少于总路数——**具体是哪几路官方未给**，"
                "要按系统块或手册核对",
                basis="inferred", conf="高度可能")

    return findings, blind


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["高速计数器（HSC）组态核对（离线）", "=" * 44,
             f"{len(rows)} 路；发现 {len(findings)} 条"]
    if rows:
        head = [("计数器", 8, False), ("模式", 5, True), ("说明", 20, False),
                ("目标频率", 10, True), ("滤波", 9, True),
                ("时钟", 7, False), ("方向", 7, False), ("复位", 7, False)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            mode = r["mode"] or "?"
            if r["mode"] in UNSUPPORTED_MODES:
                desc = "（SMART 不支持）"
            else:
                desc = MODE_DESC.get(r["mode"] or "", "?")
            cells = [(f"HSC{r['hsc'] if r['hsc'] is not None else r['hsc_raw']}", 8, False),
                     (mode, 5, True),
                     (desc, 20, False),
                     (fmt_hz(r["freq"]) if r["freq"] else "—", 10, True),
                     (fmt_filter(r["filter"]) if r["filter"] else
                      (r["filter_raw"] or "—"), 9, True),
                     (r["clock"] or "—", 7, False),
                     (r["dir"] or "—", 7, False),
                     (r["reset"] or "—", 7, False)]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 高速计数器）：",
              "  · 只有 8 种模式：0/1/3/4/6/7/9/10；2/5/8/11/12 是「带外部启动端」的，SMART 不支持",
              "  · V2 输入点固定：HSC0 I0.0/I0.1/I0.4、HSC1 **只有 I0.1**、HSC2 I0.2/I0.3/I0.5、",
              "    HSC3 **只有 I0.3**、HSC4 I0.6/I0.7/I1.2、HSC5 I1.0/I1.1/I1.3",
              "  · 所以 HSC1/HSC3 只能做模式 0；HSC0 用 I0.1 时不能同时用 HSC1",
              "  · 可检测最大频率 = min( 1 / (2 × 滤波时间), 型号上限 )；滤波在计数之前，",
              "    **方向与复位输入同样要设**",
              "  · 新当前值 SMD38/48/58/138/148/158；新预置值 SMD42/52/62/142/152/162",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 高速计数器 —— 官方表速查", "=" * 44, "",
             "一、模式与输入点（V2：点由计数器号决定，用户改不了）", ""]
    head = [("模式", 5, True), ("说明", 30, False)] + \
           [(f"HSC{i}", 15, False) for i in range(6)]
    lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
    for mode in ("0", "1", "3", "4", "6", "7", "9", "10"):
        cells = [(mode, 5, True), (MODE_DESC[mode], 30, False)]
        for i in range(6):
            pts = [V2_INPUTS[i][s] for s in MODE_SLOTS[mode] if V2_INPUTS[i][s]]
            cells.append((" ".join(pts) or "—", 15, False))
        lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    lines += ["", "  HSC1 只有 I0.1、HSC3 只有 I0.3 → 这两路只能做模式 0。",
              "  HSC0 的模式 3/4/6/7/9/10 都要用 I0.1，而 I0.1 就是 HSC1 的时钟 → 二者不能同时用。",
              "  同理 HSC2 的 I0.3 就是 HSC3 的时钟。",
              "",
              "二、V3.0 起（8 路，输入可在 I0.0~I1.7 内选）", "",
              "  · 时钟 A 与 方向/时钟 B 必须在同一个 IB（都 IB0 或都 IB1），不能跨字节",
              "  · 单相与 A/B 相均 200 kHz；A/B 相 4 倍频最高 800 kHz",
              "  · 模式仍是那 8 种",
              "",
              "三、地址（表 6）", ""]
    lines.append("  " + _pad("计数器", 8) + _pad("新当前值", 10) + _pad("新预置值", 10)
                 + _pad("当前值(只读)", 14) + _pad("类型位", 9) + "采样周期位")
    for i in range(6):
        lines.append("  " + _pad(f"HSC{i}", 8) + _pad(NEW_CV[i], 10) + _pad(NEW_PV[i], 10)
                     + _pad(f"HC{i}", 12) + _pad(HSC_TYPE_SM[i], 9) + HSC_SAMPLE_SM[i])
    lines += ["", "  注意 HSC3 跳到 138/142，不是按 +10 递推的 68/72。",
              "  类型位：0=计数模式、1=频率测量模式（V2.8 起）；"
              "采样周期：0=1 s、1=100 ms、2=10 ms",
              "",
              "四、输入滤波 ↔ 可检测最大频率（表 8）", "",
              "  " + _pad("滤波时间", 10) + "可检测最大频率"]
    for f, hz in FILTER_TABLE:
        lines.append("  " + _pad(f, 10) + hz)
    lines += ["", "  公式：最大频率 = min( 1 / (2 × 滤波时间), 型号上限 )",
              "  例：6.4 μs → 1/(2×6.4μs) = 78.1 kHz；0.2 ms → 2.5 kHz；6.4 ms → 78 Hz",
              "",
              "五、不支持的模式与事件",
              "  · 模式 2/5/8/11/12：都是「带外部启动端」的，SMART 一律不支持",
              "  · 中断事件 14/15（HSC1 方向/复位）、29/30/31（HSC4）、33（HSC5）：官方表标「-」",
              "  · HSC4/HSC5 的事件号在 V2.3 起是否变了，官方对照表未更新 → 不判",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_calc(args) -> str:
    model = norm_model(args.model or "") or None
    fw = parse_fw(args.firmware or "")
    cap = capacity(model, fw)
    cap_hz = cap["single"] if cap else 200_000
    lines = ["HSC 滤波 / 频率换算", "=" * 30]
    if cap:
        lines.append(f"型号 {model} + V{fw[0]}.{fw[1]}：{cap['note']}")
    else:
        lines.append("没给型号或固件，按标准型 200 kHz 上限算（可能偏乐观）")
    lines.append("")
    if args.filter:
        sec, err = parse_filter(args.filter)
        if err == "nounit":
            return "\n".join(lines + [f"滤波 {args.filter} 没写单位。官方候选值在 μs 和 ms "
                                      "里各出现一遍，同一个数字差 1000 倍，不猜。"])
        if sec is None:
            return "\n".join(lines + [f"滤波时间认不出：{args.filter}"])
        mh = max_hz_by_filter(sec, cap_hz)
        lines += [f"滤波 {fmt_filter(sec)} → 可检测最大频率 {fmt_hz(mh)}",
                  f"  （1 / (2 × {fmt_filter(sec)}) = {fmt_hz(1 / (2 * sec))}，"
                  f"型号上限 {fmt_hz(cap_hz)}）"]
    if args.freq:
        hz = parse_freq(args.freq)
        if hz is None:
            return "\n".join(lines + [f"频率认不出：{args.freq}"])
        need = 1.0 / (2.0 * hz)
        pick = suggest_filter(need)
        lines += [f"目标 {fmt_hz(hz)} → 滤波必须 ≤ {fmt_filter(need)}",
                  f"  （更慢的滤波就一定丢脉冲；型号上限 {fmt_hz(cap_hz)}）"]
        if pick:
            lines.append(f"  官方可选项里能用的最大一档：{fmt_filter(pick)}"
                         f"（该档可检到 {fmt_hz(max_hz_by_filter(pick, cap_hz))}）")
        else:
            lines.append("  官方可选项里没有这么短的滤波——这个频率在 SMART 上做不了")
        if hz > cap_hz:
            lines.append(f"  注意：{fmt_hz(hz)} 已超过该型号上限 {fmt_hz(cap_hz)}，"
                         "改滤波也救不回来，得换 CPU 或降频")
    if not args.filter and not args.freq:
        lines.append("给 --filter 或 --freq 之一。")
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """计数器,模式,型号,固件,目标频率,输入滤波,时钟点,方向点,复位点,倍频,中断事件,新CV地址,新PV地址,编码器电平
HSC0,9,ST40,V2.3,100k,12.8us,I0.0,I0.1,,,,SMD38,SMD42,5V
HSC1,9,ST40,V2.3,100k,0.2us,I0.1,I0.4,,,,SMD48,SMD52,24V
HSC2,0,SR20,V2.3,30k,6.4us,I0.2,,,4x,16,SMD58,SMD62,24V
HSC3,0,CR40s,V2.3,80k,1.6,,,,1x,32,SMD68,SMD72,集电极开路
HSC4,1,ST40,V2.3,20k,0.2ms,I0.6,,I1.2,,29,SMD148,SMD152,24V
HSC6,0,ST40,V3.0,200k,0.2us,I0.0,,,,,SMD38,SMD42,24V
HSC0,2,SR20,V2.3,50k,1.6ms,I0.0,,,,,SMD38,SMD42,24V
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="高速计数器（HSC）组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例组态 CSV")
    sub.add_parser("map", help="打印官方表速查")

    c = sub.add_parser("calc", help="滤波 ↔ 可检测最大频率换算")
    c.add_argument("--filter", help="滤波时间，必须带单位，如 12.8us / 0.2ms")
    c.add_argument("--freq", help="目标频率，如 100k / 200000")
    c.add_argument("--model", help="CPU 型号，如 ST40 / SR20 / CR40s")
    c.add_argument("--firmware", help="固件版本，如 V2.3 / V3.0")

    p = sub.add_parser("check", help="核对组态表")
    p.add_argument("table", help="HSC 组态 CSV")
    p.add_argument("--model", help="全局默认 CPU 型号（行内填了就以行内为准）")
    p.add_argument("--firmware", help="全局默认固件版本（行内填了就以行内为准）")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        print(render_calc(args))
        return 0

    gmodel = norm_model(args.model or "") or None
    gfw = parse_fw(args.firmware or "")
    rows, err = load_rows(Path(args.table), gmodel, gfw)
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, rows, blind))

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
