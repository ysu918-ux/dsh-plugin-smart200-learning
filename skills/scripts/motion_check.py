#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motion_check.py — 运动控制（向导轴）组态核对（纯离线）。

为什么值得单做一个：包内到 v5.34.0 为止，讲「运动控制」的地方全是散文——
`official-techniques.md` 一段、`pto_check.py` 只管 PLS 寄存器层（SMW68/控制字节/事件号），
而**运动控制向导生成的 AXISx_* 那一层完全空白**。可现场关于轴的问题恰恰全在这一层：

  「轴不走，一使能就报警」
  「找原点找不到，撞了限位才停」
  「走相对定位总是差一点点，来回越多差越多」
  「向导里配了 3 个轴，第三个怎么都动不了」
  「绝对定位报错，说没有零位置」

这些都不是「参数调不好」，是**组态本身矛盾**。官方把三个轴的 I/O 分配、11 条指令的
使用准则、寻参考点四模式全写明了（本轮逐页核实）：

  | 项 | 官方值 |
  |---|---|
  | 轴数 | **3 个**开环位置控制轴 |
  | 速度范围 | **每秒 2 个脉冲 ~ 每秒 100,000 个脉冲**（2 Hz ~ 100 kHz） |
  | 移动曲线 | **最多 32 组**，每组**最多 16 步** |
  | 寻参考点模式 | **4 种**，每种可选起始寻找方向与最终接近方向 |
  | 输出点 | Axis0 P0=Q0.0 P1=Q0.1 DIS=Q0.4；Axis1 P0=Q0.2 P1=Q0.7**或**Q0.3 DIS=Q0.5；Axis2 P0=Q0.3 P1=Q1.0 DIS=Q0.6 |
  | Axis1 用 Q0.3 的代价 | 组态为**双向或 A/B 相**时 P1 落到 Q0.3，**此时 Axis2 不能使用** |
  | 输入点 | STP 可组态为 **I0.0-I0.7、I1.0-I1.3** 中任意一个，但**同一个输入点不能被重复定义** |
  | ZP（零脉冲） | 只能用 **HSC0(I0.0) / HSC1(I0.1) / HSC2(I0.2) / HSC3(I0.3)** |
  | 指令条数 | **11 条 = 11 个子程序**，使程序存储空间增加**多达 1700 字节** |
  | 同时激活 | **同一时间仅有一条运动指令激活** |
  | GOTO 的 Mode | **0 绝对 / 1 相对 / 2 单速连续正转 / 3 单速连续反转**；Mode=0 **必须先建立零位置** |
  | RUN 的 Profile | **必须 0~31**，否则子程序返回错误 |
  | 点动分界 | 命令短于 **0.5 秒** → 按 SS_SPEED 走 JOG_INCREMENT；**0.5 秒或更长** → 加速到 JOG_SPEED |
  | 反冲补偿 | **总是正值**，缺省 0 |
  | 存储区 | 向导分配的存储区**程序中其他部分不能占用** |

四条最容易判反的：

  1. **2 Hz~100 kHz 是「脉冲」口径。** 测量系统选「工程单位」时 MAX_SPEED 是
     REAL 的「单位数/秒」，直接拿 100000 去卡它是错的——要先按每转脉冲数换算。
  2. **Axis1 用 A/B 相会吃掉 Axis2。** 不是「三个轴随便配」，是「配了 Axis1 的正交，
     Axis2 就没了」——而向导里不会拦你。
  3. **绝对定位不等于必须有参考点开关。** 官方要求的是「先建立零位置」，
     AXISx_LDPOS 也能建（把当前位置设成任意值），所以「参考点使能=否 + 用绝对定位」
     只是**不方便**，不是**非法**——这条只报提示。
  4. **点动不是「按多久走多远」。** 短于 0.5 秒走的是 JOG_INCREMENT 这个**固定距离**，
     跟按的时长无关；只有按住 0.5 秒以上才按 JOG_SPEED 连续走。

它查这些（M 系列）：

  M0   轴号认不出 / 不在 0~2 / 测量系统认不出 / MAX_SPEED 认不出
  M1   输出点与该轴的固定分配不符（官方：每个轴的输出点固定，用户不能修改）
  M2   Axis1 组态为双向或正交 → Axis2 不可用，但表里同时配了 Axis2
  M3   输入点重复定义（停止/参考点/正限位/负限位/零脉冲之间撞了同一个点）
  M4   零脉冲(ZP)输入点不是 I0.0~I0.3（不是 HSC0~HSC3 的输入）
  M5   输入点不在 CPU 本体范围（I0.0-I0.7、I1.0-I1.3；信号板 I7.x 选不到）
  M6   MAX_SPEED 越界（脉冲口径 2 Hz ~ 100 kHz）/ SS_SPEED ≥ MAX_SPEED /
       JOG_SPEED > MAX_SPEED / JOG_INCREMENT = 0
  M7   反冲补偿为负值（官方：总是正值）
  M8   寻参考点参数不合理（RP_FAST ≤ RP_SLOW / RP_SLOW 明显快于 SS_SPEED /
       模式 3、4 没给 ZP 个数 / RP_OFFSET 非零却没使能参考点）
  M9   包络越界（包络数 > 32 / 每包络步数 > 16 / 曲线号 > 31）
  M10  存储区与别的轴或已用变量重叠（官方：其他部分不能占用）

v5.55.0 又接上官方错误代码表（EC 系列）——`C_ErrorID` 读到非零时，不只是翻译码，
还要**指回组态表的那一格**：

  EC0  错误代码认不出 / 负数 / 超过 127
  EC1  报的是保留码（1 / 35 / 40 / 43~127）——保留码不该出现在实机上
  EC2  报「某某值非法」（6~25）→ 指回组态表对应那一格，并报那一格填了什么
  EC3  报「某某位置无效」（27~31、34）→ 那是位置值，本表只收输入点，对不上
  EC4  报组态块类（2/3/4/5/41/42）→ 块没下载 / 存储区被占 / 块本身坏了
  EC5  报冲突与不可用类（26/32/37/38/39）→ 含 Axis1 吃掉 Axis2 的联动
  EC6  报「输入未定义」（33/36）→ RPS / ZP 没定义
  EC7  码指向的那一格在表里**看着合法** → 怀疑 PLC 里跑的不是这张表对应的块

错误代码这条最容易用反：**码说的是「组态块里某个值不合法」，不是「轴坏了」**。
0~25 里有 20 条是「某某值非法」，报出来要回组态表那一格看，不是去换驱动器；
26~42 才是接线与组态结构的问题。

用法：
  python motion_check.py demo
  python motion_check.py map
  python motion_check.py codes                 # 官方 0~42 全表
  python motion_check.py codes 19              # 单查一个码，并指出该回查哪一格
  python motion_check.py codes --field MAX_SPEED   # 反查：哪些码跟这一格有关
  python motion_check.py calc --dist 100 --max-speed 500 --ss-speed 20 --accel 0.2 --decel 0.2
  python motion_check.py check 轴组态.csv [--used "VB1000-1200,VB2000-2048"] [--json]

CSV 列（**一行一个轴**，表头可用中文别名，顺序随意；列名清单见 `demo` 输出）：
  axis / 轴              必填：0 / 1 / 2
  unit / 测量系统         必填：脉冲（pulse）或 工程单位（eu）
  max_speed / MAX_SPEED  必填：最大速度（脉冲口径是脉冲/秒，工程单位是单位/秒）
  error / 错误代码        选填：AXISx_* 指令的 C_ErrorID 读回值（0 或空 = 没报错）
  ...

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只核对组态表，不读工程、不连 PLC、不产生运动**。运动控制错误代码
0~42 已按官方《运动控制 FAQ》图 3 的两张 JPEG **逐行转写内置**（`codes` 子命令），
43~127 官方标「保留」，本包不猜。软限位（软件行程限位）在《运动轴》与
《运动控制向导》两页里**都没有出现**，不判。指令层（同一时间仅一条激活、
CTRL 用 SM0.0、START 用边沿）属于程序写法，离线看组态表看不到，只写进 `map`
的准则里。实际接线、编码器波形、驱动器细分、机械间隙真实值，离线一律看不到。
**「码 → 该改组态表哪一格」这张映射是本包按字段名推的**，官方只给「码 + 说明」
两列，不给对应关系——所以 EC2/EC7 的话要连着表一起看，别当成官方结论。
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
import math
import re
import sys
from pathlib import Path

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

MAX_AXIS = 2                    # 官方：3 个轴（0/1/2）
MIN_HZ = 2.0                    # 官方：速度从每秒 2 个脉冲起
MAX_HZ = 100000.0               # 官方：到每秒 100,000 个脉冲
MAX_PROFILES = 32               # 官方：多达 32 组移动曲线
MAX_PROFILE_NO = 31             # 官方：AXISx_RUN 的 Profile 必须 0~31
MAX_STEPS = 16                  # 官方：每组最多 16 步
JOG_HOLD_S = 0.5                # 官方：点动命令 0.5 秒是「走固定距离」与「连续走」的分界
SLOW_RATIO = 1.5                # 本包工程判断：RP_SLOW 超过 SS_SPEED 的 1.5 倍算偏快
MAX_INSTR_BYTES = 1700          # 官方：运动指令使程序存储空间增加多达 1700 字节

# 官方《运动轴》表 1：每个轴的输出点都是固定的，用户不能修改
AXIS_IO = {
    0: {"P0": "Q0.0", "P1": ["Q0.1"], "DIS": "Q0.4"},
    1: {"P0": "Q0.2", "P1": ["Q0.7", "Q0.3"], "DIS": "Q0.5"},
    2: {"P0": "Q0.3", "P1": ["Q1.0"], "DIS": "Q0.6"},
}
AXIS_IO_TEXT = {
    0: "P0=Q0.0 / P1=Q0.1 / DIS=Q0.4",
    1: "P0=Q0.2 / P1=Q0.7（脉冲加方向）或 Q0.3（双向、A/B 相）/ DIS=Q0.5",
    2: "P0=Q0.3 / P1=Q1.0 / DIS=Q0.6",
}

# 官方：STP 可组态为 I0.0-I0.7、I1.0-I1.3 中的任意一个
CPU_INPUTS = {f"I0.{i}" for i in range(8)} | {f"I1.{i}" for i in range(4)}
# 官方：CPU 本体高速计数器输入可被组态为 ZP 输入 → HSC0(I0.0)~HSC3(I0.3)
ZP_INPUTS = {"I0.0", "I0.1", "I0.2", "I0.3"}

# 官方把输出方式分四种：单相（1 路）、脉冲加方向、双向（CW/CCW 两路）、A/B 相（正交两路）。
# 注意「脉冲加方向」与「双向」不是一回事——前者 P1 是方向信号，后者 P1 是第二路脉冲。
PULSE_SINGLE = "单相"
PULSE_DIR = "脉冲加方向"
PULSE_DUAL = "双向"
PULSE_AB = "正交"
PULSE_MODES = (PULSE_SINGLE, PULSE_DIR, PULSE_DUAL, PULSE_AB)
PULSE_ALIAS = {
    "单相": PULSE_SINGLE, "1路": PULSE_SINGLE, "单路": PULSE_SINGLE,
    "1": PULSE_SINGLE, "single": PULSE_SINGLE, "单脉冲": PULSE_SINGLE,
    "脉冲加方向": PULSE_DIR, "脉冲方向": PULSE_DIR, "脉冲+方向": PULSE_DIR,
    "pulse+dir": PULSE_DIR, "pulsedir": PULSE_DIR, "方向": PULSE_DIR,
    "双向": PULSE_DUAL, "2路": PULSE_DUAL, "2": PULSE_DUAL, "双脉冲": PULSE_DUAL,
    "cw/ccw": PULSE_DUAL, "双相": PULSE_DUAL,
    "正交": PULSE_AB, "a/b": PULSE_AB, "ab": PULSE_AB, "ab相": PULSE_AB,
    "正交相": PULSE_AB, "2路正交": PULSE_AB,
}
# 双向 / 正交都会把 Axis1 的 P1 落到 Q0.3，从而占掉 Axis2 的 P0
Q03_CONFLICT_MODES = (PULSE_DUAL, PULSE_AB)
# Axis1 的 P1 落点由输出方式唯一决定（官方原文）
AXIS1_P1_BY_MODE = {PULSE_DIR: "Q0.7", PULSE_DUAL: "Q0.3", PULSE_AB: "Q0.3"}

UNIT_PULSE = "pulse"
UNIT_EU = "eu"
UNIT_TEXT = {UNIT_PULSE: "脉冲", UNIT_EU: "工程单位"}
UNIT_ALIAS = {
    "脉冲": UNIT_PULSE, "脉冲数": UNIT_PULSE, "pulse": UNIT_PULSE, "pls": UNIT_PULSE,
    "p": UNIT_PULSE,
    "工程单位": UNIT_EU, "工程量": UNIT_EU, "工程": UNIT_EU, "eu": UNIT_EU,
    "mm": UNIT_EU, "cm": UNIT_EU, "度": UNIT_EU, "inch": UNIT_EU,
}

DIR_ALIAS = {"正向": 1, "正": 1, "正转": 1, "+": 1, "pos": 1,
             "反向": -1, "反": -1, "反转": -1, "-": -1, "neg": -1}

CHECK_CODES = ("M0", "M1", "M2", "M3", "M4", "M5",
               "M6", "M7", "M8", "M9", "M10")

# ------------------------------------------------------ 官方错误代码（图 3 转写）
# 来源：西门子官网《运动控制 FAQ》第 5 条「运动控制指令报错，无法执行指令怎么办？」
# 的**图 3**，两张 JPEG。官方只有「错误代码 / 说明」两列，**没有**「该改组态表哪一格」
# 这一列——下面的 ERR_FIELD 是按字段名推的，属于 inferred，不是官方说法。
ERROR_CODES: dict[int, str] = {
    0: "无错误",
    1: "保留",
    2: "组态块不存在",
    3: "组态块指针错误",
    4: "组态块大小超出可用的 V 存储器",
    5: "组态块格式非法",
    6: "指定的曲线过多",
    7: "指定的 STP_RSP 非法",
    8: "指定的 LIM- 非法",
    9: "指定的 LIM+ 非法",
    10: "指定的 FILTER_TIME 非法",
    11: "指定的 MEAS_SYS 非法",
    12: "指定的 RP_CFG 非法",
    13: "PLS/REV 值非法",
    14: "UNITS/REV 值非法",
    15: "RP_ZP_CNT 值非法",
    16: "JOG_INCREMENT 值非法",
    17: "MAX_SPEED 值非法",
    18: "SS_SPD 值非法",
    19: "RP_FAST 值非法",
    20: "RP_SLOW 值非法",
    21: "JOG_SPEED 值非法",
    22: "ACCEL_TIME 值非法",
    23: "DECEL_TIME 值非法",
    24: "JERK_TIME 值非法",
    25: "BKLSH_COMP 值非法",
    26: "轴不可用",
    27: "LMT+ 位置无效",
    28: "LMT- 位置无效",
    29: "STP 位置无效",
    30: "RPS 位置无效",
    31: "ZP 位置无效",
    32: "输出相位非法",
    33: '未定义 RPS 输入（如果已定义"归零"，则 RPS 也必须定义。）',
    34: "触发器位置无效",
    35: "保留",
    36: '未定义 ZP 输入（如果已定义"归零"模式 3 或 4，则 ZP 也必须定义。）',
    37: "相位 A (P0) 输出冲突",
    38: "相位 B (P1) 输出冲突",
    39: "DIS 输出冲突",
    40: "保留",
    41: "SDB0 记录大小无效",
    42: "SDB0 格式非法",
}
ERR_MAX = 127                        # 官方：43 到 127 保留
ERR_RESERVED = (1, 35, 40)           # 表里逐行写「保留」的码
ERR_RESERVED_FROM = 43               # 表里写「43 到 127 保留」

# 「某某值非法」→ 回查组态表哪一格。第一项是 load_rows 的字段名（None = 本表没有这一列），
# 第二项是给人看的名字。**这张映射是本包推的**，官方不给。
ERR_FIELD: dict[int, tuple[str | None, str]] = {
    6: ("profiles", "曲线组数（Profile 超过已配组数）"),
    7: ("stp", "STP_RSP 停止输入响应"),
    8: ("lmt_minus", "LIM- 负限位输入"),
    9: ("lmt_plus", "LIM+ 正限位输入"),
    10: (None, "FILTER_TIME 输入滤波时间"),
    11: ("unit", "MEAS_SYS 测量系统"),
    12: ("rp_mode", "RP_CFG 寻参考点配置"),
    13: ("ppr", "PLS/REV 每转脉冲数"),
    14: (None, "UNITS/REV 每转工程单位数"),
    15: ("zp_count", "RP_ZP_CNT 零脉冲个数"),
    16: ("jog_inc", "JOG_INCREMENT 点动增量"),
    17: ("max_speed", "MAX_SPEED 最大速度"),
    18: ("ss_speed", "SS_SPD 启动/停止速度"),
    19: ("rp_fast", "RP_FAST 快速寻找速度"),
    20: ("rp_slow", "RP_SLOW 慢速寻找速度"),
    21: ("jog_speed", "JOG_SPEED 点动速度"),
    22: ("accel", "ACCEL_TIME 加速时间"),
    23: ("decel", "DECEL_TIME 减速时间"),
    24: (None, "JERK_TIME 加加速度时间"),
    25: ("backlash", "BKLSH_COMP 反冲补偿"),
}
# 「某某位置无效」——说的是**位置值**，不是输入点。本表只收输入点地址，所以对不上。
ERR_POS: dict[int, tuple[str | None, str]] = {
    27: ("lmt_plus", "LMT+ 限位位置"),
    28: ("lmt_minus", "LMT- 限位位置"),
    29: ("stp", "STP 停止位置"),
    30: ("rps", "RPS 参考点位置"),
    31: ("zp", "ZP 零脉冲位置"),
    34: (None, "触发器位置"),
}
# 组态块 / SDB0 层：块本身的问题，不是某一格填错
ERR_BLOCK: dict[int, str] = {
    2: "向导生成的块没下载到 CPU，或者下载的是没跑向导的旧程序",
    3: "指令里那个块指针指向了别处",
    4: "组态块比剩下的 V 区还大",
    5: "块内容与当前固件或库版本对不上",
    41: "系统数据块 0 被改坏，或者空间不够",
    42: "系统数据块 0 的格式对不上",
}
# 冲突与不可用
ERR_CONFLICT: dict[int, str] = {
    26: "这个轴在当前组态下根本没被启用",
    32: "P0 与 P1 的相位设置对不上所选输出方式",
    37: "P0 那个点被别的轴或别的东西占了",
    38: "P1 那个点被占了（Axis1 用双向或正交就会占掉 Q0.3）",
    39: "DIS 那个点被占了",
}
# 输入未定义
ERR_UNDEF: dict[int, tuple[str, str]] = {
    33: ("rps", "RPS 参考点输入"),
    36: ("zp", "ZP 零脉冲输入"),
}
ERR_CODES = ("EC0", "EC1", "EC2", "EC3", "EC4", "EC5", "EC6", "EC7")
ALL_CODES = CHECK_CODES + ERR_CODES

COL_ALIAS = {
    "axis": ("axis", "轴", "轴号", "轴编号", "通道"),
    "name": ("name", "名称", "轴名称", "说明"),
    "unit": ("unit", "测量系统", "单位制", "测量单位", "单位"),
    "pulse": ("pulse", "脉冲输出", "脉冲方式", "输出方式", "脉冲输出方式"),
    "ppr": ("ppr", "每转脉冲", "每转脉冲数", "编码器线数"),
    "max_speed": ("max_speed", "maxspeed", "max", "最大速度", "max_speed值"),
    "ss_speed": ("ss_speed", "ssspeed", "ss", "启动停止速度", "启动/停止速度", "启停速度"),
    "jog_speed": ("jog_speed", "jogspeed", "点动速度"),
    "jog_inc": ("jog_inc", "jog_increment", "点动位移", "点动距离", "点动增量"),
    "accel": ("accel", "accel_time", "加速时间", "加速度时间"),
    "decel": ("decel", "decel_time", "减速时间", "减速度时间"),
    "backlash": ("backlash", "反冲补偿", "回程补偿", "反向间隙"),
    "rp_fast": ("rp_fast", "快速寻找速度", "快速寻找", "rp_fast值"),
    "rp_slow": ("rp_slow", "慢速寻找速度", "慢速寻找", "rp_slow值"),
    "seek_dir": ("seek_dir", "rp_seek_dir", "初始寻找方向", "寻找方向"),
    "appr_dir": ("appr_dir", "rp_appr_dir", "接近方向", "最终接近方向"),
    "rp_offset": ("rp_offset", "参考点偏移量", "参考点偏移"),
    "rp_mode": ("rp_mode", "rp模式", "寻参考点模式", "寻找模式"),
    "zp_count": ("zp_count", "zp数", "零脉冲个数", "zp个数"),
    "rp_enable": ("rp_enable", "参考点使能", "使能参考点"),
    "lmt_plus": ("lmt_plus", "正限位", "正限位点", "lmt+"),
    "lmt_minus": ("lmt_minus", "负限位", "负限位点", "lmt-"),
    "rps": ("rps", "参考点输入", "参考点输入点", "rps输入"),
    "zp": ("zp", "零脉冲输入", "零脉冲输入点", "zp输入"),
    "stp": ("stp", "停止点", "停止输入", "stp输入"),
    "profiles": ("profiles", "包络数", "曲线数", "移动曲线数"),
    "steps": ("steps", "每包络步数", "每曲线步数", "步数"),
    "profile_no": ("profile_no", "曲线号", "包络号", "profile"),
    "vb": ("vb", "存储区起始", "存储区", "向导存储区", "vb起始"),
    "vb_size": ("vb_size", "存储区大小", "存储区字节", "vbsize"),
    "absolute": ("absolute", "绝对定位", "用绝对定位", "绝对"),
    "dis_enable": ("dis_enable", "dis使能", "使能dis"),
    "p0": ("p0", "输出点p0", "p0点"),
    "p1": ("p1", "输出点p1", "p1点"),
    "dis": ("dis", "输出点dis", "dis点"),
    "error": ("error", "errorid", "c_errorid", "err", "错误代码", "错误码",
              "错误编号", "故障代码", "报错代码"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_num(v) -> float | None:
    """认 500 / 500Hz / 500 脉冲/秒 / 20.5 / 1,000。"""
    s = _s(v).lower()
    for junk in ("脉冲/秒", "脉冲/每秒", "单位/秒", "单位数/秒", "脉冲每秒",
                 "hz", "mm/s", "cm/s", "度/s", "/s", "每秒", "个脉冲", "个",
                 "脉冲", " ", ","):
        s = s.replace(junk, "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_vb(v) -> float | None:
    """认 VB1000 / VW1000 / 1000。"""
    s = _s(v).upper().replace(" ", "")
    for pre in ("VB", "VW", "VD", "V"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_axis(v) -> int | None:
    s = _s(v).lower()
    for pre in ("axis", "轴"):
        if s.startswith(pre):
            s = s[len(pre):]
    s = s.replace(" ", "").replace("#", "")
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def parse_unit(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    return UNIT_ALIAS.get(s)


def parse_pulse(v) -> str | None:
    s = _s(v).lower().replace(" ", "").replace("输出", "")
    return PULSE_ALIAS.get(s)


def parse_bool(v) -> bool | None:
    s = _s(v).lower().replace(" ", "")
    if not s:
        return None                      # 空 = 没填，不当成「否」
    if s in ("是", "y", "yes", "true", "1", "使能", "启用", "有", "开", "√", "t"):
        return True
    if s in ("否", "n", "no", "false", "0", "禁用", "不使能", "无", "关", "×", "-", "f"):
        return False
    return None


def parse_point(v) -> str:
    """把 i0.1 / I0.1 / I 0.1 统一成 I0.1。"""
    s = _s(v).upper().replace(" ", "").replace("：", ":")
    m = re.fullmatch(r"I([0-7])\.([0-7])", s)
    return f"I{m.group(1)}.{m.group(2)}" if m else s


def parse_error(v) -> int | None:
    """认 19 / 错误19 / C_ErrorID=19 / err#19 / 0。

    空、"无"、"OK" 都当「没报错」返回 None；认不出也返回 None，
    但调用方还留着 `error_raw`，非空 + None 就是「写了个认不出的东西」。
    """
    s = _s(v).upper().replace(" ", "")
    if s in ("", "-", "无", "没有", "NONE", "OK", "正常"):
        return None
    for pre in ("C_ERRORID=", "C_ERRORID", "ERRORID=", "ERRORID", "ERROR=",
                "ERROR", "ERR#", "ERR", "错误代码", "错误码", "错误", "故障代码", "#"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_used(text: str) -> list[tuple[int, int]]:
    """把 "VB1000-1200,VB2000-2048" 解析成 [(1000,1200),(2000,2048)]（含两端）。"""
    out: list[tuple[int, int]] = []
    for chunk in re.split(r"[,;，；\s]+", _s(text)):
        if not chunk:
            continue
        m = re.fullmatch(r"V?B?(\d+)\s*(?:[-~到]\s*V?B?(\d+))?", chunk, re.I)
        if not m:
            continue
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        out.append((min(a, b), max(a, b)))
    return out


def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "").replace("_", "_")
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
    if "axis" not in mapping.values():
        return [], ("表头里至少要有「轴」一列（0/1/2，别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "axis": parse_axis(g.get("axis")),
            "axis_raw": _s(g.get("axis")),
            "name": _s(g.get("name")),
            "unit": parse_unit(g.get("unit")),
            "unit_raw": _s(g.get("unit")),
            "pulse": parse_pulse(g.get("pulse")),
            "pulse_raw": _s(g.get("pulse")),
            "ppr": parse_num(g.get("ppr")),
            "max_speed": parse_num(g.get("max_speed")),
            "max_raw": _s(g.get("max_speed")),
            "ss_speed": parse_num(g.get("ss_speed")),
            "jog_speed": parse_num(g.get("jog_speed")),
            "jog_inc": parse_num(g.get("jog_inc")),
            "accel": parse_num(g.get("accel")),
            "decel": parse_num(g.get("decel")),
            "backlash": parse_num(g.get("backlash")),
            "rp_fast": parse_num(g.get("rp_fast")),
            "rp_slow": parse_num(g.get("rp_slow")),
            "seek_dir": DIR_ALIAS.get(_s(g.get("seek_dir")).lower().replace(" ", "")),
            "appr_dir": DIR_ALIAS.get(_s(g.get("appr_dir")).lower().replace(" ", "")),
            "rp_offset": parse_num(g.get("rp_offset")),
            "rp_mode": parse_num(g.get("rp_mode")),
            "zp_count": parse_num(g.get("zp_count")),
            "rp_enable": parse_bool(g.get("rp_enable")),
            "lmt_plus": parse_point(g.get("lmt_plus")),
            "lmt_minus": parse_point(g.get("lmt_minus")),
            "rps": parse_point(g.get("rps")),
            "zp": parse_point(g.get("zp")),
            "stp": parse_point(g.get("stp")),
            "profiles": parse_num(g.get("profiles")),
            "steps": parse_num(g.get("steps")),
            "profile_no": parse_num(g.get("profile_no")),
            "vb": parse_vb(g.get("vb")),
            "vb_size": parse_num(g.get("vb_size")),
            "absolute": parse_bool(g.get("absolute")),
            "dis_enable": parse_bool(g.get("dis_enable")),
            "p0": parse_point(g.get("p0")),
            "p1": parse_point(g.get("p1")),
            "dis": parse_point(g.get("dis")),
            "error_id": parse_error(g.get("error")),
            "error_raw": _s(g.get("error")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["name"]:
        return r["name"]
    if r["axis"] is not None:
        return f"Axis{r['axis']}"
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def _q03_hint(rows: list[dict]) -> str:
    """Axis1 组态成双向/正交会占掉 Q0.3，而 Q0.3 正是 Axis2 的 P0。"""
    a1 = [r for r in rows if r["axis"] == 1]
    a2 = [r for r in rows if r["axis"] == 2]
    if a1 and a2 and a1[0]["pulse"] in Q03_CONFLICT_MODES:
        return (f"；注意 Axis1 组态成了{a1[0]['pulse']}，P1 落到 Q0.3，"
                "而 Axis2 的 P0 就是 Q0.3——跟 M2 说的是同一件事")
    return ""


def _cell_verdict(code: int, r: dict) -> tuple[str, str]:
    """报错码指向的那一格，按本包**已有判据**看是「确实非法」还是「看着合法」。

    返回 (判定, 说明)，判定取 bad / ok / unknown。unknown = 本表没有这一列，
    或者有列但本包没有判据——那种情况只说「去核这一格」，不下结论。
    """
    if code in (8, 9):
        k, nm = ("lmt_minus", "LIM-") if code == 8 else ("lmt_plus", "LIM+")
        if not r[k]:
            return "bad", "这一格是空的，限位输入确实没定义"
        return "ok", f"填的是 {r[k]}（输入点地址，不是位置值）"
    if code == 33:
        if not r["rps"]:
            return "bad", "官方原文就是「未定义 RPS 输入」"
        return "ok", f"填的是 {r['rps']}"
    if code == 36:
        if not r["zp"]:
            return "bad", "官方原文就是「未定义 ZP 输入」"
        return "ok", f"填的是 {r['zp']}"
    if code == 7:
        return "unknown", "本表只有停止输入点，没有停止响应方式这一列"
    if code == 11:
        if not r["unit"]:
            return "bad", "测量系统认不出（只能写「脉冲」或「工程单位」）"
        return "ok", f"是 {UNIT_TEXT[r['unit']]}"
    if code == 12:
        v = r["rp_mode"]
        if v is None:
            return "unknown", "表里没填 RP 模式"
        if v < 0 or v > 4:
            return "bad", f"官方只有 0~4 四种寻参考点模式，这里填了 {v:g}"
        return "ok", f"填的是 {v:g}"
    if code == 17:
        v = r["max_speed"]
        if v is None:
            return "bad", "MAX_SPEED 是空的"
        if v <= 0:
            return "bad", "必须大于 0"
        if r["unit"] == UNIT_PULSE and not (MIN_HZ <= v <= MAX_HZ):
            return "bad", f"超出 {MIN_HZ:g}~{MAX_HZ:,.0f} 脉冲/秒"
        return "ok", "在合法范围内"
    if code == 18:
        v, mx = r["ss_speed"], r["max_speed"]
        if v is None:
            return "unknown", "表里没填 SS_SPEED"
        if v < 0:
            return "bad", "不能是负数"
        if mx is not None and v >= mx:
            return "bad", f"启停速度不能等于或超过 MAX_SPEED {mx:g}"
        return "ok", "小于 MAX_SPEED"
    if code == 15:
        v = r["zp_count"]
        if v is None:
            return "unknown", "表里没填 ZP 数"
        if v < 0:
            return "bad", "不能是负数"
        if r["rp_mode"] in (3, 4) and v <= 0:
            return "bad", f"RP 模式 {r['rp_mode']:g} 要求给 ZP 个数"
        return "ok", "填得下"
    if code == 25:
        v = r["backlash"]
        if v is None:
            return "unknown", "表里没填反冲补偿"
        if v < 0:
            return "bad", "官方要求总是正值"
        return "ok", "是正值"
    if code == 6:
        v = r["profiles"]
        if v is None:
            return "unknown", "表里没填曲线组数"
        if v > MAX_PROFILES:
            return "bad", f"超过官方上限 {MAX_PROFILES} 组"
        return "ok", f"没超 {MAX_PROFILES} 组"

    # 剩下这几条「值非法」有共同判据：必须大于 0（其中两条还要不超过 MAX_SPEED）
    simple = {13: ("ppr", "每转脉冲数"),
              16: ("jog_inc", "点动增量"),
              19: ("rp_fast", "快速寻找速度"),
              20: ("rp_slow", "慢速寻找速度"),
              21: ("jog_speed", "点动速度"),
              22: ("accel", "加速时间"),
              23: ("decel", "减速时间")}
    if code in simple:
        k, nm = simple[code]
        v = r[k]
        if v is None:
            return "unknown", f"表里没填{nm}"
        if v <= 0:
            return "bad", "必须大于 0"
        if code in (19, 21) and r["max_speed"] and v > r["max_speed"]:
            return "bad", f"超过 MAX_SPEED {r['max_speed']:g}"
        return "ok", "大于 0 且没超 MAX_SPEED" if code in (19, 21) else "大于 0"
    return "unknown", ""


def _show_cell(v) -> str:
    if v is None or v == "":
        return "（空）"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def check(rows: list[dict], used: list[tuple[int, int]] | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []

    # ---- M0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["axis"] is None:
            _add(findings, "M0", "ERROR", w,
                 f"轴号「{r['axis_raw']}」认不出——写 0 / 1 / 2（也可以写 Axis0）")
        elif r["axis"] < 0 or r["axis"] > MAX_AXIS:
            _add(findings, "M0", "ERROR", w,
                 f"轴号 {r['axis']} 超出范围——官方只有 3 个轴（0~{MAX_AXIS}），"
                 "向导里选不出 Axis3")
        if r["unit"] is None:
            _add(findings, "M0", "ERROR", w,
                 f"测量系统「{r['unit_raw']}」认不出——写「脉冲」或「工程单位」")
        if r["max_speed"] is None:
            _add(findings, "M0", "ERROR", w,
                 f"MAX_SPEED「{r['max_raw']}」认不出——必须是数字"
                 "（脉冲口径是脉冲/秒，工程单位是单位/秒）")
        if r["pulse_raw"] and r["pulse"] is None:
            _add(findings, "M0", "ERROR", w,
                 f"脉冲输出方式「{r['pulse_raw']}」认不出——写「单相」「双向」或「正交」")

    # ---- M1：输出点与该轴固定分配不符 ---------------------------------- #
    for r in rows:
        if r["axis"] not in AXIS_IO:
            continue
        w = _label(r)
        io = AXIS_IO[r["axis"]]
        if r["p0"] and r["p0"] != io["P0"]:
            _add(findings, "M1", "ERROR", w,
                 f"P0 填了 {r['p0']}，可 Axis{r['axis']} 的 P0 固定是 {io['P0']}"
                 "（官方：每个轴的输出点都是固定的，用户不能修改）")
        if r["p1"] and r["p1"] not in io["P1"]:
            _add(findings, "M1", "ERROR", w,
                 f"P1 填了 {r['p1']}，可 Axis{r['axis']} 的 P1 只能是 "
                 f"{' 或 '.join(io['P1'])}")
        if r["axis"] == 1 and r["p1"] and r["pulse"] in AXIS1_P1_BY_MODE:
            want = AXIS1_P1_BY_MODE[r["pulse"]]
            if r["p1"] != want:
                _add(findings, "M1", "ERROR", w,
                     f"输出方式填「{r['pulse']}」，P1 却写了 {r['p1']}——"
                     f"官方：Axis1 组态为「{r['pulse']}」时 P1 分配到 {want}。"
                     "「脉冲加方向」的 P1 是**方向信号**（落 Q0.7），"
                     "「双向」「正交」的 P1 是**第二路脉冲**（落 Q0.3），两者不是一回事")
        if r["dis"] and r["dis"] != io["DIS"]:
            _add(findings, "M1", "ERROR", w,
                 f"DIS 填了 {r['dis']}，可 Axis{r['axis']} 的 DIS 固定是 {io['DIS']}")

    # ---- M2：Axis1 用 Q0.3 会吃掉 Axis2 -------------------------------- #
    axes_present = {r["axis"] for r in rows if r["axis"] in AXIS_IO}
    for r in rows:
        if r["axis"] != 1 or r["pulse"] not in Q03_CONFLICT_MODES:
            continue
        if 2 in axes_present:
            _add(findings, "M2", "ERROR", _label(r),
                 f"Axis1 组态为「{r['pulse']}」→ P1 落到 Q0.3，"
                 "而 Q0.3 正是 Axis2 的 P0，**此时 Axis2 不能使用**，"
                 "但表里配了 Axis2——两个轴抢同一个输出点，必然有一个不动。"
                 "要么把 Axis1 改成「单相」/「脉冲加方向」，要么去掉 Axis2"
                 + ("。另外你 P1 写的是 Q0.7，与「双向/正交」这个方式本身矛盾——"
                    "方式决定落点，落点不会反过来改方式" if r["p1"] == "Q0.7" else ""))

    # ---- M4/M5：单个输入点是否合法 ------------------------------------- #
    used_pts: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        w = _label(r)
        pts = [("停止点 STP", r["stp"]), ("参考点 RPS", r["rps"]),
               ("正限位 LMT+", r["lmt_plus"]), ("负限位 LMT-", r["lmt_minus"]),
               ("零脉冲 ZP", r["zp"])]
        for label, pt in pts:
            if not pt:
                continue
            used_pts.setdefault(pt, []).append((label, w))
            if pt not in CPU_INPUTS:
                _add(findings, "M5", "ERROR", w,
                     f"{label} 用了 {pt}，可运动向导的输入点只能选 "
                     "I0.0-I0.7、I1.0-I1.3（CPU 本体）——"
                     "信号板的 I7.x 在这里选不到，界面上根本没有这一项")
        if r["zp"] and r["zp"] in CPU_INPUTS and r["zp"] not in ZP_INPUTS:
            _add(findings, "M4", "ERROR", w,
                 f"零脉冲 ZP 用了 {r['zp']}，可官方只允许 HSC0(I0.0) / HSC1(I0.1) / "
                 "HSC2(I0.2) / HSC3(I0.3)——ZP 必须走 CPU 本体高速计数器输入，"
                 f"{r['zp']} 上没有计数器，接上去也数不到零脉冲")

    # ---- M3：同一个输入点被定义了两次以上（跨轴也算） ------------------ #
    for pt, hits in used_pts.items():
        if len(hits) < 2:
            continue
        first_label, first_who = hits[0]
        for label, who in hits[1:]:
            where = who if who != first_who else first_who
            cross = "" if who == first_who else "（跨轴）"
            _add(findings, "M3", "ERROR", where,
                 f"{label} 与 {first_who} 的 {first_label} 都用了 {pt}{cross}——"
                 "官方：同一个输入点不能被重复定义，后定义的会覆盖先定义的，"
                 "现象是「限位不动作」或「回零找不到开关」。"
                 "确实想用一个开关停多个轴，就接到普通输入点，"
                 "在程序里把它分发给各轴的停止逻辑，别在向导里重复定义")

    # ---- M6：速度 ------------------------------------------------------ #
    for r in rows:
        w = _label(r)
        vmax, vss = r["max_speed"], r["ss_speed"]
        if vmax is not None and vmax <= 0:
            _add(findings, "M6", "ERROR", w, f"MAX_SPEED = {vmax:g}，必须大于 0")
        if vmax is not None and r["unit"] == UNIT_PULSE:
            if vmax < MIN_HZ:
                _add(findings, "M6", "ERROR", w,
                     f"MAX_SPEED = {vmax:g} 脉冲/秒，低于官方下限 {MIN_HZ:g} Hz——"
                     "官方速度范围是每秒 2 个脉冲到每秒 100,000 个脉冲")
            elif vmax > MAX_HZ:
                _add(findings, "M6", "ERROR", w,
                     f"MAX_SPEED = {vmax:g} 脉冲/秒，超过官方上限 {MAX_HZ:,.0f} Hz"
                     "（100 kHz）——向导里填不进去，硬写进去也发不出来")
        if vmax is not None and vss is not None:
            if vss >= vmax:
                _add(findings, "M6", "ERROR", w,
                     f"SS_SPEED = {vss:g} 不小于 MAX_SPEED = {vmax:g}——"
                     "SS_SPEED 是「启动/停止速度」，加减速曲线是从它出发到 MAX_SPEED，"
                     "两者相等就没有可加速的区间，ACCEL_TIME 失去意义")
        if vmax is not None and r["jog_speed"] is not None:
            if r["jog_speed"] > vmax:
                _add(findings, "M6", "ERROR", w,
                     f"JOG_SPEED = {r['jog_speed']:g} 大于 MAX_SPEED = {vmax:g}——"
                     "点动速度是「点动命令有效时能得到的最大速度」，不能超过轴的最大速度")
        if r["jog_inc"] is not None and r["jog_inc"] == 0:
            _add(findings, "M6", "ERROR", w,
                 "JOG_INCREMENT = 0——官方：点动命令短于 0.5 秒时走的就是这个距离，"
                 "填 0 等于「短按一下不动」，现场会以为是按钮坏了")

    # ---- M7：反冲补偿 -------------------------------------------------- #
    for r in rows:
        if r["backlash"] is not None and r["backlash"] < 0:
            _add(findings, "M7", "ERROR", _label(r),
                 f"反冲补偿 = {r['backlash']:g}，官方明确「反冲补偿总是正值」——"
                 "方向由系统自己判断，填负数会把间隙补偿反着补，越补越偏")

    # ---- M8：寻参考点 -------------------------------------------------- #
    for r in rows:
        w = _label(r)
        fast, slow = r["rp_fast"], r["rp_slow"]
        if fast is not None and slow is not None and fast <= slow:
            _add(findings, "M8", "WARN", w,
                 f"RP_FAST = {fast:g} 不大于 RP_SLOW = {slow:g}——"
                 "「快速寻找」比「慢速接近」还慢，回零会拖很久。"
                 "官方给的经验是 RP_FAST 取 MAX_SPEED 的 2/3 左右")
        if slow is not None and r["ss_speed"] is not None and r["ss_speed"] > 0:
            if slow > r["ss_speed"] * SLOW_RATIO:
                _add(findings, "M8", "WARN", w,
                     f"RP_SLOW = {slow:g} 明显快于 SS_SPEED = {r['ss_speed']:g}"
                     f"（超过 {SLOW_RATIO:g} 倍）——官方说 RP_SLOW 的典型值就是 SS_SPEED，"
                     "接近参考点的速度太快会冲过开关，回零重复性变差")
        if r["rp_mode"] is not None and r["rp_mode"] in (3, 4) and not r["zp_count"]:
            _add(findings, "M8", "ERROR", w,
                 f"寻参考点模式 {int(r['rp_mode'])} 需要指定 ZP（零脉冲）个数，"
                 "但 ZP 个数没填——模式 3 是「RPS 失效后收几个 ZP」，"
                 "模式 4 是「RPS 激活后收几个 ZP」，不填就没法定位")
        if r["rp_mode"] is not None and r["rp_mode"] not in (1, 2, 3, 4):
            _add(findings, "M8", "ERROR", w,
                 f"寻参考点模式填了 {r['rp_mode']:g}——官方只有 4 种模式（1~4）")
        if (r["rp_offset"] or 0) != 0 and r["rp_enable"] is False:
            _add(findings, "M8", "WARN", w,
                 f"RP_OFFSET = {r['rp_offset']:g} 不是 0，可参考点没使能——"
                 "偏移量是「物理 RP 到零位置的距离」，没使能参考点就没有 RP 可偏，"
                 "这个值不会生效")
        if r["absolute"] is True and r["rp_enable"] is False:
            _add(findings, "M8", "INFO", w,
                 "用了绝对定位但参考点没使能——这**不算错**：官方要求的是"
                 "「先建立零位置」，AXISx_LDPOS 也能建（把当前位置设成任意值）。"
                 "只是每次上电都得重新建立，忘了就会拿上一次的残值当绝对坐标")

    # ---- M9：包络 ------------------------------------------------------ #
    for r in rows:
        w = _label(r)
        if r["profiles"] is not None and r["profiles"] > MAX_PROFILES:
            _add(findings, "M9", "ERROR", w,
                 f"包络（移动曲线）数 = {r['profiles']:g}，超过官方上限 {MAX_PROFILES} 组")
        if r["steps"] is not None and r["steps"] > MAX_STEPS:
            _add(findings, "M9", "ERROR", w,
                 f"每包络步数 = {r['steps']:g}，超过官方上限 {MAX_STEPS} 步")
        if r["profile_no"] is not None and (r["profile_no"] < 0
                                           or r["profile_no"] > MAX_PROFILE_NO):
            _add(findings, "M9", "ERROR", w,
                 f"AXISx_RUN 的 Profile 填了 {r['profile_no']:g}——"
                 f"官方要求必须 0~{MAX_PROFILE_NO}，否则子程序直接返回错误")

    # ---- M10：存储区重叠 ----------------------------------------------- #
    spans = []
    for r in rows:
        if r["vb"] is not None and r["vb_size"]:
            start = int(r["vb"])
            spans.append((start, start + int(r["vb_size"]) - 1, _label(r)))
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            a, b = spans[i], spans[j]
            if a[0] <= b[1] and b[0] <= a[1]:
                _add(findings, "M10", "ERROR", a[2],
                     f"{a[2]} 的存储区 VB{a[0]}~VB{a[1]} 与 {b[2]} 的 "
                     f"VB{b[0]}~VB{b[1]} 重叠——官方：向导分配的存储区"
                     "程序中其他部分不能占用，两个轴压在一起会互相改参数")
    for start, end, who in spans:
        for ua, ub in used:
            if start <= ub and ua <= end:
                _add(findings, "M10", "ERROR", who,
                     f"存储区 VB{start}~VB{end} 与已用变量 VB{ua}~VB{ub} 重叠——"
                     "官方：程序中其他部分不能占用向导分配的存储区，"
                     "占了会出现「参数自己变」「轴突然停」这种查不出原因的怪现象")

    # ---- EC：C_ErrorID 读回值（v5.55.0） ------------------------------- #
    for r in rows:
        w = _label(r)
        raw, e = r["error_raw"], r["error_id"]
        if not raw:
            continue
        if e is None:
            _add(findings, "EC0", "ERROR", w,
                 f"错误代码「{raw}」认不出——写 AXISx_* 指令 C_ErrorID 的十进制值"
                 "（0~127，也认 C_ErrorID=19 这种写法）")
            continue
        if e < 0 or e > ERR_MAX:
            _add(findings, "EC0", "ERROR", w,
                 f"错误代码 {e} 超出 0~{ERR_MAX}——官方表只到 {ERR_MAX}，"
                 "再大的数不是 C_ErrorID，别把 C_Status 或 C_Profile 填进来")
            continue
        if e == 0:
            continue
        if e in ERR_RESERVED or e >= ERR_RESERVED_FROM:
            _add(findings, "EC1", "WARN", w,
                 f"错误代码 {e} 是官方表里的**保留码**"
                 f"（{ERROR_CODES.get(e, '43~127 保留')}）——保留码不该出现在实机上，"
                 "先确认读回来的到底是不是 C_ErrorID")
            continue
        if e in ERR_BLOCK:
            _add(findings, "EC4", "ERROR", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}：{ERR_BLOCK[e]}")
            continue
        if e in ERR_CONFLICT:
            _add(findings, "EC5", "ERROR", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}：{ERR_CONFLICT[e]}"
                 + _q03_hint(rows))
            continue
        if e in ERR_UNDEF:
            k, nm = ERR_UNDEF[e]
            _add(findings, "EC6", "ERROR", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——{nm} 这一格现在是 {_show_cell(r[k])}")
            continue
        if e in ERR_POS:
            k, nm = ERR_POS[e]
            cur = _show_cell(r[k]) if k else "本表没有这一列"
            _add(findings, "EC3", "WARN", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——说的是**位置值**；"
                 f"本表这一格（{nm}）是 {cur}，是输入点地址不是位置值，对不上。"
                 "位置值在向导的「位置」栏，本包不收")
            continue
        # 6~25：某某值非法 → 回查组态表那一格
        k, nm = ERR_FIELD.get(e, (None, ""))
        if k is None:
            _add(findings, "EC2", "WARN", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——本表没有「{nm}」这一列，"
                 "要去向导里核那一格")
            continue
        verdict, why = _cell_verdict(e, r)
        shown = _show_cell(r[k])
        if verdict == "bad":
            _add(findings, "EC2", "ERROR", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——回查组态表这一格：{nm} = {shown}，"
                 f"{why}。**表里就对不上**，改组态表重下，别去换驱动器")
        elif verdict == "ok":
            _add(findings, "EC7", "WARN", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——但组态表里 {nm} = {shown}，{why}。"
                 "两边对不上：PLC 里跑的多半不是这张表对应的组态块"
                 "（没下载 / 下的是旧块 / 存储区被程序占了），先把块重下一次再看")
        else:
            _add(findings, "EC2", "WARN", w,
                 f"错误代码 {e} = {ERROR_CODES[e]}——回查组态表这一格：{nm} = {shown}"
                 + (f"（{why}）" if why else "")
                 + "；本包对这一格没有判据，只报不判")

    # ---- 盲区（永远成立的话不写在这里） -------------------------------- #
    if not any(r["accel"] is not None or r["decel"] is not None for r in rows):
        blind.append("表里没有加减速时间——ACCEL_TIME / DECEL_TIME 决定从 SS_SPEED 到 "
                     "MAX_SPEED 要走多久，填得比机械允许的猛会丢步（步进）或过流（伺服），"
                     "但「多猛算猛」要看机械，离线判不了")
    if not any(r["ppr"] for r in rows):
        blind.append("表里没有每转脉冲数——测量系统选「工程单位」时，"
                     "MAX_SPEED 与位移都是工程单位，换算成脉冲要靠这个数；"
                     "没给就无法把 100 kHz 这个脉冲口径的上限换算过去")
    if not any(r["vb"] is not None for r in rows):
        blind.append("表里没有向导存储区——官方要求「程序中其他部分不能占用该向导分配的"
                     "存储区」，没给区间就只能查轴与轴之间，查不了与程序变量的重叠")
    if used and not spans:
        blind.append("给了 --used 但表里没有存储区区间，重叠没法对")
    if not any(r["error_raw"] for r in rows):
        blind.append("表里没有错误代码——官方 0~42 那张表本包已内置（`codes` 子命令），"
                     "但没给 C_ErrorID 读回值，就没法把「报的是哪条」对回「组态表哪一格填错了」")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对组态表，不读工程文件、不连 PLC、不产生任何运动",
    "错误代码 0~42 已按官方《运动控制 FAQ》图 3 的两张 JPEG 逐行转写内置，"
    "43~127 官方标「保留」，本包不猜",
    "「码 → 该改组态表哪一格」这张映射是本包按字段名推的（inferred），"
    "官方只给「码 + 说明」两列，不给对应关系",
    "软限位（软件行程限位）在《运动轴》与《运动控制向导》两页里都没有出现，"
    "本包不判「软限位设得对不对」",
    "指令层（同一时间仅一条运动指令激活、AXISx_CTRL 用 SM0.0、"
    "START 用边沿脉冲）属于程序写法，组态表里看不到",
    "2 Hz~100 kHz 是「脉冲」口径；工程单位下不套这个数，只判必须大于 0",
    "「绝对定位 + 参考点未使能」只报提示（AXISx_LDPOS 也能建零位），不算错",
    "RP_FAST 取 MAX_SPEED 的 2/3、RP_SLOW 取 SS_SPEED 是官方给的经验值，"
    "不是硬规定，所以只报 WARN",
    "轴号只有 0~2、包络 32 组、每包络 16 步、Profile 0~31 都是官方硬数字",
    "错误代码 27~31、34 说的是「位置值」，不是输入点；本表只收输入点地址",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    """按显示宽度补空格（中文算两格）。"""
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"运动控制（向导轴）组态核对 —— {len(rows)} 个轴", "=" * 56, ""]

    lines.append("轴一览：")
    for r in rows:
        ax = f"Axis{r['axis']}" if r["axis"] is not None else "?"
        unit = UNIT_TEXT.get(r["unit"], "?")
        vmax = f"{r['max_speed']:g}" if r["max_speed"] is not None else "?"
        tail = f"{vmax} {'脉冲/秒' if r['unit'] == UNIT_PULSE else '单位/秒'}"
        pulse = r["pulse"] or "单相"
        lines.append(f"  {_pad(_label(r), 14)}{_pad(ax, 9)}{_pad(unit, 8)}"
                     f"{_pad(pulse, 6)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>3}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 14)}{f['text']}")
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


def _codes_for_field(key: str) -> list[tuple[int, str]]:
    """反查：组态表这一格跟哪几个错误码有关。"""
    k = key.strip().lower().replace(" ", "")
    out: list[tuple[int, str]] = []
    for table in (ERR_FIELD, ERR_POS, ERR_UNDEF):
        for code, pair in table.items():
            fk, nm = pair
            if fk and (fk == k or k in nm.lower()):
                out.append((code, nm))
    return sorted(out)


def render_codes(only: list[int] | None = None, field: str = "") -> str:
    if field:
        hits = _codes_for_field(field)
        L = [f"「{field}」对应的错误代码（本包按字段名推的，官方不给这层对应）",
             "=" * 56, ""]
        if not hits:
            L.append(f"  没有哪个码跟「{field}」对上——要么这一格不归错误码管，")
            L.append("  要么名字写岔了（试 max_speed / ss_speed / rp_fast / backlash…）")
        else:
            for code, nm in hits:
                L.append(f"  {code:>3}  {ERROR_CODES[code]}")
                L.append(f"       回查：{nm}")
        return "\n".join(L)

    if only:
        L = []
        for e in only:
            L.append(f"错误代码 {e}")
            L.append("=" * 56)
            L.append(f"  官方说明：{ERROR_CODES[e]}")
            if e == 0:
                L.append("  含义：这条指令这次执行没报错。C_ErrorID 读回 0 就该是常态。")
            elif e in ERR_RESERVED or e >= ERR_RESERVED_FROM:
                L.append("  含义：官方表里这一格写的就是「保留」。实机上读到保留码，"
                         "先怀疑读错了变量，别去改机械。")
            elif e in ERR_BLOCK:
                L.append(f"  属于：组态块 / SDB0 层——{ERR_BLOCK[e]}")
                L.append("  这类不是「某一格填错」，是整个块没到位。先查下载与存储区。")
            elif e in ERR_CONFLICT:
                L.append(f"  属于：冲突与不可用类——{ERR_CONFLICT[e]}")
                L.append("  这类要看 I/O 分配表：P0/P1/DIS 是不是被别的轴占了。"
                         "Axis1 配成双向或正交会占掉 Q0.3，Axis2 就没了。")
            elif e in ERR_UNDEF:
                k, nm = ERR_UNDEF[e]
                L.append(f"  属于：输入未定义类——{nm} 没给")
                L.append(f"  回查组态表：{nm}（CSV 列名 {k}）")
            elif e in ERR_POS:
                k, nm = ERR_POS[e]
                L.append(f"  属于：位置值无效类——{nm}")
                L.append(f"  注意：这是**位置值**，不是输入点地址。本表只收输入点，"
                         f"位置值要去向导的「位置」栏看。")
            else:
                k, nm = ERR_FIELD.get(e, (None, ""))
                L.append(f"  属于：「某某值非法」类——回查组态表这一格：{nm}")
                if k:
                    L.append(f"  CSV 列名：{k}")
                else:
                    L.append("  本表没有这一列——要去向导里核。")
            L.append("")
        L.append("官方口径：0~25 里 20 条是「某某值非法」，报出来先回组态表改那一格，")
        L.append("不是换驱动器；26~42 才是接线与组态结构的问题。")
        return "\n".join(L)

    L = ["S7-200 SMART 运动控制错误代码（官方 0~42，图 3 转写）", "=" * 56, ""]
    for e in range(0, 43):
        L.append(f"  {e:>3}  {ERROR_CODES[e]}")
    L.append(f"  {ERR_RESERVED_FROM}~{ERR_MAX}  保留")
    L.append("")
    L.append("二、「某某值非法」这 20 条要回查组态表哪一格（本包推的，非官方）")
    L.append("")
    for e in sorted(ERR_FIELD):
        k, nm = ERR_FIELD[e]
        L.append(f"  {e:>3}  {_pad(nm, 44)}{k or '（本表没有这一列）'}")
    L.append("")
    L.append("三、「位置无效」这 6 条说的是位置值，不是输入点")
    L.append("")
    for e in sorted(ERR_POS):
        k, nm = ERR_POS[e]
        L.append(f"  {e:>3}  {nm}")
    L.append("")
    L.append("查单个码：python motion_check.py codes 19")
    L.append("反查某格：python motion_check.py codes --field max_speed")
    return "\n".join(L)


def render_map() -> str:
    lines = ["S7-200 SMART 运动控制（向导轴）—— 官方硬数据与 M 系列", "=" * 56, "",
             "一、官方硬数据", ""]
    for label, val in (
        ("轴数", f"**{MAX_AXIS + 1} 个**开环位置控制轴（Axis0 / Axis1 / Axis2）"),
        ("速度范围", f"**每秒 {MIN_HZ:g} 个脉冲 ~ 每秒 {MAX_HZ:,.0f} 个脉冲**"
                     f"（{MIN_HZ:g} Hz ~ {MAX_HZ / 1000:g} kHz）"),
        ("测量系统", "工程单位（REAL）或 脉冲数（DINT），二选一"),
        ("移动曲线", f"**最多 {MAX_PROFILES} 组**，每组**最多 {MAX_STEPS} 步**"),
        ("Profile 编号", f"**必须 0~{MAX_PROFILE_NO}**，否则 AXISx_RUN 返回错误"),
        ("寻参考点模式", "**4 种**，每种可选起始寻找方向与最终接近方向"),
        ("点动分界", f"命令短于 **{JOG_HOLD_S:g} 秒** → 走 JOG_INCREMENT 固定距离；"
                     f"**{JOG_HOLD_S:g} 秒或更长** → 加速到 JOG_SPEED 连续走"),
        ("反冲补偿", "**总是正值**，缺省 0"),
        ("指令条数", f"**11 条 = 11 个子程序**，使存储空间增加**多达 {MAX_INSTR_BYTES} 字节**"),
        ("同时激活", "**同一时间仅有一条运动指令激活**"),
        ("存储区", "向导分配的存储区**程序中其他部分不能占用**"),
    ):
        lines.append("  " + _pad(label, 16) + val)

    lines += ["", "二、三个轴的 I/O 分配（官方：输出点固定，用户不能修改）", ""]
    for ax in (0, 1, 2):
        lines.append("  " + _pad(f"Axis{ax}", 8) + AXIS_IO_TEXT[ax])
    lines += [
        "  " + _pad("输入", 8) + "STP 可组态为 **I0.0-I0.7、I1.0-I1.3** 中任意一个，"
                                  "但**同一个输入点不能被重复定义**",
        "  " + _pad("ZP", 8) + "只能用 **HSC0(I0.0) / HSC1(I0.1) / HSC2(I0.2) / "
                              "HSC3(I0.3)**",
        "  " + _pad("Axis1 代价", 8) + "组态为**双向或 A/B 相**时 P1 落到 **Q0.3**，"
                                      "而 Q0.3 是 Axis2 的 P0 → **此时 Axis2 不能使用**",
        "  " + _pad("输出方式", 8) + "**四种**：单相（1 路）/ **脉冲加方向**（P1 = 方向信号）"
                                    "/ **双向**（CW/CCW 两路）/ **正交**（A/B 相两路）。"
                                    "**「脉冲加方向」与「双向」不是一回事**："
                                    "前者的 P1 落 Q0.7、后者的 P1 落 Q0.3",
    ]

    lines += ["", "三、M 系列 11 条", ""]
    for code, what, sev in (
        ("M0", "轴号认不出 / 不在 0~2 / 测量系统或 MAX_SPEED 认不出", "ERROR"),
        ("M1", "输出点与该轴的固定分配不符", "ERROR"),
        ("M2", "Axis1 用双向或正交 → Axis2 不可用，但表里配了 Axis2", "ERROR"),
        ("M3", "输入点重复定义（停止/参考点/正负限位/零脉冲撞同一点）", "ERROR"),
        ("M4", "零脉冲 ZP 不是 I0.0~I0.3（不是 HSC0~HSC3 的输入）", "ERROR"),
        ("M5", "输入点不在 CPU 本体范围（信号板 I7.x 选不到）", "ERROR"),
        ("M6", "MAX_SPEED 越界 / SS_SPEED ≥ MAX_SPEED / JOG 越界 / JOG_INCREMENT=0", "ERROR"),
        ("M7", "反冲补偿为负值（官方：总是正值）", "ERROR"),
        ("M8", "寻参考点参数不合理（含模式 3/4 缺 ZP 个数）", "WARN/ERROR"),
        ("M9", "包络越界（32 组 / 16 步 / Profile 0~31）", "ERROR"),
        ("M10", "存储区与别的轴或已用变量重叠", "ERROR"),
    ):
        lines.append("  " + _pad(code, 6) + _pad(sev, 12) + what)

    lines += ["", "四、四个最容易判反的点", "",
              "  · **2 Hz~100 kHz 是「脉冲」口径**：测量系统选「工程单位」时 MAX_SPEED 是 "
              "REAL 的单位数/秒，直接拿 100000 去卡它是错的，要先按每转脉冲数换算",
              "  · **Axis1 用 A/B 相会吃掉 Axis2**：不是「三个轴随便配」，"
              "而向导里**不会拦你**——配完才发现第三个轴怎么都不动",
              "  · **绝对定位不等于必须有参考点开关**：官方要求的是「先建立零位置」，"
              "AXISx_LDPOS 把当前位置设成任意值也算，所以这条只报提示不报错",
              "  · **点动不是「按多久走多远」**：短于 0.5 秒走的是 JOG_INCREMENT 这个"
              "**固定距离**，跟按多久无关；按住 0.5 秒以上才按 JOG_SPEED 连续走",
              "",
              "五、11 条指令的使用准则（官方原文要点）", "",
              "  · **AXISx_CTRL**：每条轴**只用一次**、**每次扫描都调用**、"
              "**用 SM0.0 作 EN**；**MOD_EN 关闭会中止所有进行中的命令**",
              "  · **AXISx_MAN**：**运行中可以改 Speed，但 Dir 必须保持常数**；"
              "**同一时间仅能启用 RUN / JOG_P / JOG_N 之一**",
              "  · **AXISx_GOTO**：Mode **0 绝对 / 1 相对 / 2 单速连续正转 / 3 单速连续反转**；"
              "**Mode=0 必须先建立零位置**；**START 要用边沿脉冲**，"
              "否则每次扫描都发一条命令",
              "  · **AXISx_RUN**：**Profile 必须 0~31**；C_Profile / C_Step 回读当前包络与步",
              "  · **AXISx_RSEEK / LDOFF / LDPOS**：**START 都要边沿脉冲**；"
              "LDOFF 要先把机器移到起始位置；RSEEK 找到参考点后把 RP_OFFSET 载入当前位置",
              "  · **AXISx_DIS**：若 DIS 真接了驱动器的使能输入，**不使能可能导致电机不转**",
              "  · **下载**：向导改了**程序块、数据块、系统块**三种，"
              "**三种都要下载**，否则 CPU 可能拿不到全部组件",
              "",
              "六、四个数值怎么读", "",
              "  · **C_Pos** = 当前位置：脉冲口径是 **DINT 脉冲数**，工程单位是 **REAL 单位数**",
              "  · **C_Speed** = 当前速度：脉冲口径是 **DINT 脉冲/秒**，"
              "工程单位是 **REAL 单位/秒**",
              "  · **C_Dir** = 当前方向：**0 = 正向，1 = 反向**",
              "  · **Done / Error**：Done 在轴完成**任何**子程序时开启；"
              "Error 存该子程序运行时的错误代码",
              "",
              "七、错误代码（EC 系列，官方 0~42 已内置）", "",
              "  · 全表：`codes` 子命令；单查：`codes 19`；反查某格："
              "`codes --field max_speed`",
              "  · **EC0** 码认不出 / 负数 / 超过 127",
              "  · **EC1** 读到保留码（1 / 35 / 40 / 43~127）——先怀疑读错了变量",
              "  · **EC2** 「某某值非法」（6~25）→ 指回组态表那一格，并报那一格填了什么",
              "  · **EC3** 「某某位置无效」（27~31、34）→ 那是位置值，不是输入点",
              "  · **EC4** 组态块 / SDB0 层（2/3/4/5/41/42）→ 块没下载 / 存储区被占",
              "  · **EC5** 冲突与不可用（26/32/37/38/39）→ 含 Axis1 吃掉 Axis2 的联动",
              "  · **EC6** 输入未定义（33/36）→ RPS / ZP 没定义",
              "  · **EC7** 码指向的那一格在表里看着合法 → 怀疑 PLC 里跑的不是这张表",
              "  · 官方只有「码 + 说明」两列，**「该改组态表哪一格」是本包推的**",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_calc(args) -> str:
    """算一段定位要走多久（梯形 / 三角形速度曲线）。"""
    d = args.dist
    vmax = args.max_speed
    vss = args.ss_speed or 0.0
    ta = args.accel
    td = args.decel if args.decel is not None else args.accel
    lines = [f"定位时间估算 —— 距离 {d:g}，MAX_SPEED {vmax:g}，"
             f"SS_SPEED {vss:g}，ACCEL_TIME {ta:g} s，DECEL_TIME {td:g} s", "=" * 56, ""]

    if d <= 0:
        return "\n".join(lines + ["距离必须大于 0。"])
    if vmax <= 0:
        return "\n".join(lines + ["MAX_SPEED 必须大于 0。"])
    if vss < 0 or vss >= vmax:
        return "\n".join(lines + ["SS_SPEED 必须 ≥ 0 且小于 MAX_SPEED"
                                  "（否则没有可加速的区间）。"])
    if ta <= 0 or td <= 0:
        return "\n".join(lines + ["ACCEL_TIME / DECEL_TIME 必须大于 0。"])

    a_acc = (vmax - vss) / ta
    a_dec = (vmax - vss) / td
    d_acc = (vmax * vmax - vss * vss) / (2 * a_acc)
    d_dec = (vmax * vmax - vss * vss) / (2 * a_dec)

    lines.append(f"  加速度 a_acc = (MAX−SS)/ACCEL_TIME = {a_acc:g}")
    lines.append(f"  减速度 a_dec = (MAX−SS)/DECEL_TIME = {a_dec:g}")
    lines.append(f"  加速段距离 = (MAX²−SS²)/(2·a_acc) = {d_acc:.4g}")
    lines.append(f"  减速段距离 = (MAX²−SS²)/(2·a_dec) = {d_dec:.4g}")
    lines.append("")

    if d_acc + d_dec <= d:
        d_const = d - d_acc - d_dec
        t_const = d_const / vmax
        total = ta + td + t_const
        lines.append("形状：**梯形**（能加速到 MAX_SPEED 再匀速）")
        lines.append(f"  匀速段距离 = {d_const:.4g}，匀速时间 = {t_const:.4g} s")
        lines.append(f"  加速 {ta:g} s + 匀速 {t_const:.4g} s + 减速 {td:g} s")
        lines.append(f"  **总时间 ≈ {total:.4g} s**")
    else:
        # 三角形：解 (Vp²−SS²)/(2·a_acc) + (Vp²−SS²)/(2·a_dec) = D
        k = 1.0 / (2 * a_acc) + 1.0 / (2 * a_dec)
        vp2 = vss * vss + d / k
        vp = math.sqrt(max(vp2, 0.0))
        t_acc = (vp - vss) / a_acc
        t_dec = (vp - vss) / a_dec
        total = t_acc + t_dec
        lines.append("形状：**三角形**（距离太短，加速到 MAX_SPEED 之前就得开始减速）")
        lines.append(f"  实际峰值速度 = **{vp:.6g}**（只有 MAX_SPEED 的 "
                     f"{vp / vmax * 100:.1f}%）")
        lines.append(f"  加速 {t_acc:.4g} s + 减速 {t_dec:.4g} s，没有匀速段")
        lines.append(f"  **总时间 ≈ {total:.4g} s**")
        lines.append("")
        lines.append("  注意：这时 **MAX_SPEED 根本没用到**，改它不会让这一趟变快，"
                     "只有改 ACCEL_TIME / DECEL_TIME 才有效")
    lines.append("")
    lines.append("说明：这是**理想梯形曲线**的算术，不含反冲补偿、不含指令响应与"
                 "扫描周期开销；实际时间会比它长。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 样例
_DEMO_COLS = ["轴", "名称", "测量系统", "脉冲输出", "每转脉冲", "MAX_SPEED",
              "SS_SPEED", "JOG_SPEED", "JOG_INCREMENT", "加速时间", "减速时间",
              "反冲补偿", "RP_FAST", "RP_SLOW", "初始寻找方向", "接近方向",
              "参考点偏移量", "RP模式", "ZP数", "参考点使能", "正限位点", "负限位点",
              "参考点输入", "零脉冲输入", "停止点", "包络数", "每包络步数",
              "存储区起始", "存储区大小", "绝对定位", "输出点P0", "输出点P1",
              "输出点DIS", "错误代码"]
# 错误代码这两格是故意配的：
#   Axis0 报 17（MAX_SPEED 值非法），但表里 MAX_SPEED = 50000 看着合法 → EC7
#   Axis2 报 18（SS_SPD 值非法），表里 SS_SPEED = 30000 = MAX_SPEED → EC2 且确实非法
_DEMO_ROWS = [
    ["0", "送料轴", "脉冲", "单相", "10000", "50000", "500", "2000", "100",
     "0.2", "0.2", "0", "30000", "500", "反向", "正向", "0", "1", "", "是",
     "I0.5", "I0.6", "I0.2", "I0.3", "I1.0", "8", "6", "VB1000", "200", "是",
     "Q0.0", "", "Q0.4", "17"],
    ["1", "进给轴", "工程单位", "双向", "10000", "200", "10", "50", "0",
     "0.3", "0.3", "-5", "100", "10", "反向", "正向", "0", "2", "", "是",
     "I1.2", "I1.3", "I0.0", "I0.1", "I1.1", "4", "8", "VB1100", "200", "否",
     "Q0.2", "Q0.3", "Q0.5", ""],
    ["2", "分拣轴", "脉冲", "单相", "10000", "30000", "30000", "1000", "50",
     "0.15", "0.15", "2", "20000", "300", "反向", "正向", "0", "3", "", "是",
     "", "", "I0.7", "I0.4", "I1.0", "40", "20", "VB1400", "200", "是",
     "Q0.5", "Q1.0", "Q0.6", "18"],
    ["5", "备用轴", "圈", "单相", "10000", "10000", "100", "500", "10",
     "", "", "0", "", "", "", "", "0", "1", "", "否",
     "", "", "", "", "I7.0", "", "", "", "", "否",
     "", "", "", ""],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="运动控制（向导轴）组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例轴组态表 CSV")
    sub.add_parser("map", help="打印官方硬数据、I/O 分配、M 系列与指令准则")

    d = sub.add_parser("codes", help="查官方运动控制错误代码（0~42）")
    d.add_argument("code", nargs="*", type=int,
                   help="只查这几个码；一个都不给就打印全表")
    d.add_argument("--field", default="",
                   help="反查：组态表这一格跟哪几个码有关，如 max_speed")

    c = sub.add_parser("calc", help="算一段定位要走多久（梯形/三角形速度曲线）")
    c.add_argument("--dist", type=float, required=True, help="移动距离（脉冲或工程单位）")
    c.add_argument("--max-speed", type=float, required=True, help="MAX_SPEED")
    c.add_argument("--ss-speed", type=float, default=0.0, help="SS_SPEED，缺省 0")
    c.add_argument("--accel", type=float, required=True, help="ACCEL_TIME（秒）")
    c.add_argument("--decel", type=float, default=None,
                   help="DECEL_TIME（秒），不给就与 ACCEL_TIME 相同")

    k = sub.add_parser("check", help="核对轴组态表 CSV")
    k.add_argument("path", help="轴组态表 CSV")
    k.add_argument("--used", default="", help='已用变量区间，如 "VB1000-1200,VB2000-2048"')
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "codes":
        for e in args.code:
            if e < 0 or e > ERR_MAX:
                print(f"错误：错误代码 {e} 超出 0~{ERR_MAX}", file=sys.stderr)
                return 3
        if args.field and args.code:
            print("错误：--field 是反查，不要同时给具体码", file=sys.stderr)
            return 3
        print(render_codes(args.code or None, args.field))
        return 0
    if args.cmd == "calc":
        print(render_calc(args))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3
    used = parse_used(args.used)
    if args.used and not used:
        print(f"错误：--used「{args.used}」解析不出区间，写成 VB1000-1200 这种形式",
              file=sys.stderr)
        return 3

    findings, blind = check(rows, used)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
            "error_codes": list(ERR_CODES),
        }, ensure_ascii=False, indent=2))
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
