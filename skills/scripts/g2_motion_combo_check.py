#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_motion_combo_check.py — G2 运动控制组态合法性核对（离线，不连设备）。

一句话：`g2_motion_res_check.py` 管**数量**（几根轴、几张凸轮表够不够），
`motion_check.py` 管 **V2 三轴向导**，这一版管**组合能不能成立**——
「这根轴配这个功能，官方到底允许不允许」。

**数量够不等于配得出来。** v5.47.0 把六项上限做成了算术，但它回答不了
「3 根 IRT 轴没超 8，为什么其中一个凸轮同步就是不工作」。这一层是官方
用七八条 FAQ 一条一条说「不支持」说出来的，散在页面各处，没有工具收拢。

钉五类事：

1. **RT 网络上的伺服不能用运动控制指令**。官方原话：「如果伺服组态在 RT 网络则
   不支持使用运动控制指令，可以参考 V90 通过 epos 方式控制」。所以「RT 轴」这个
   说法本身就要小心——它不是一个能跑 `MC_*` 的轴，而是一个**只能走驱动器
   epos（基本定位器）** 的站。填了 RT 又填定位/速度/扭矩/齿轮/凸轮/轴组，
   六项全是错的。
2. **本机不能作 PROFINET IRT 从站**。SMART 可以做 IO 控制器、可以做智能设备
   （I-device），但**不能做 IRT 从站**——IRT 从站要求等时同步的硬件支持，
   这一代没有。
3. **脉冲轴与 IRT 轴之间不能做齿轮或凸轮同步**。这一条原文有歧义，见第 5 点。
4. **IRT 轴对报文与伺服有硬要求**：主报文只能是 **5 号或 105 号**，且伺服必须
   支持动态伺服控制（DSC）。用 DSC 时还有两个附加条件——**驱动器第一个编码器
   必须作为轴的第一个编码器**、报文必须是 5 或 105（两条其实是同一件事的两面）。
5. **FAQ 5 的原文有两种读法，必须挑明**。原文是「脉冲轴和 IRT 轴可以做齿轮或
   凸轮同步吗？不支持。」可以读作「两者**之间**不能跨类型同步」，也可以读作
   「两者**都**不能做同步」。本工具按**前者**判，因为《G2 V3.2 新功能概述》正文
   明写「支持单轴，凸轮，齿轮运动」——若按后者，正文与 FAQ 会自相矛盾。
   按前者的代价是：**同类型之间（PTO↔PTO、IRT↔IRT）的同步不判死**，
   而其他跨类型组合（如虚拟↔PTO）官方没说过，只标盲区。

它查这些（K 系列，共 11 条）：
  K0  ERROR  轴类型 / 网络角色 / 功能 / DSC / 报文号 认不出
  K1  ERROR  RT 网络组态的伺服用了运动控制指令（六项功能任一）
  K2  ERROR  本机作 PROFINET IRT 从站
  K3  ERROR  脉冲轴与 IRT 轴之间做齿轮/凸轮同步（官方明确不支持）
  K4  ERROR  IRT 轴的报文号不是 5 或 105
  K5  ERROR  IRT 轴的伺服不支持 DSC
  K6  ERROR  用了 DSC 但驱动器第一个编码器没作轴的第一个编码器
  K7  WARN   扭矩模式用在非 IRT 轴（官方未限定轴类型，只标盲区）
  K8  WARN   其他跨类型同步（虚拟↔PTO 等，官方未明说）
  K9  WARN   主从轴配对问题（主轴填了自己、或主轴号在表里不存在）
  K10 INFO   汇总（轴数、功能分布、按类型的判定结果）

**不重复判的两条**（去跑 `g2_motion_res_check.py`）：
  · IRT 轴不得配进轴组 → 那个工具的 R8
  · IRT 轴在 V3.0/V3.1 上不存在 → 那个工具的 R4

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python g2_motion_combo_check.py map
  python g2_motion_combo_check.py codes
  python g2_motion_combo_check.py demo
  python g2_motion_combo_check.py calc --type IRT --func 定位+齿轮 --dsc 是 --msg 5
  python g2_motion_combo_check.py calc --type RT --func 定位
  python g2_motion_combo_check.py check 轴组态表.csv [--json]

轴组态表 CSV 列（一行一根轴）：
  轴号,轴类型,网络角色,固件,伺服DSC,报文号,首编码器,功能,主轴

  轴类型    PTO / IRT / RT / 虚拟 / 编码器
  网络角色  控制器 / 智能设备 / 从站（本机在 PROFINET 里扮什么）
  伺服DSC   是 / 否（仅 IRT 轴要填；不填按盲区处理）
  报文号    5 / 105（IRT 轴只认这两个）
  首编码器  是 / 否（驱动器第一个编码器是否用作轴的第一个编码器）
  功能      定位 / 速度 / 扭矩 / 齿轮 / 凸轮 / 轴组，用 `+` 分隔
  主轴      齿轮或凸轮时填主轴轴号

来源：五条「不支持」与 IRT 轴的报文/DSC 要求，全部取自官方
《S7-200 SMART G2 V3.2 新功能概述》（2026-08-26，materialaggregation_4050）
的常见问题第 4/5/6/7/9 条与正文「运动控制（PLCOpen）」段。
**本工具只做组合判定，不引入新数字。**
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
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------- 常量
AXIS_TYPES = {
    "PTO": "脉冲轴（本地 PTO 输出）",
    "IRT": "PN IRT 轴（等时同步）",
    "RT": "PN RT 轴（实时、非等时）",
    "虚拟": "虚拟轴（无物理输出）",
    "编码器": "本地编码器轴",
}
AXIS_ALIAS = {
    "PTO": "PTO", "脉冲": "PTO", "脉冲轴": "PTO", "PLS": "PTO",
    "IRT": "IRT", "IR": "IRT", "IRT轴": "IRT", "等时": "IRT",
    "RT": "RT", "RT轴": "RT",
    "虚拟": "虚拟", "虚拟轴": "虚拟", "VIRT": "虚拟", "VIRTUAL": "虚拟",
    "编码器": "编码器", "编码器轴": "编码器", "ENC": "编码器", "ENCODER": "编码器",
}

ROLES = {"控制器": "控制器", "IO控制器": "控制器", "主站": "控制器",
         "智能设备": "智能设备", "I-DEVICE": "智能设备", "IDEVICE": "智能设备",
         "从站": "从站", "IRT从站": "从站", "设备": "智能设备"}

FUNCS = {
    "定位": "单轴定位（MC_MoveAbsolute 等）",
    "速度": "速度模式",
    "扭矩": "扭矩模式（MC_TorqueControl / Range / Limiting）",
    "齿轮": "齿轮同步",
    "凸轮": "凸轮同步",
    "轴组": "轴组直线插补",
}
# 这六项全部属于「运动控制指令」，RT 网络上的伺服一项都用不了
MC_FUNCS = ("定位", "速度", "扭矩", "齿轮", "凸轮", "轴组")
SYNC_FUNCS = ("齿轮", "凸轮")

# IRT 轴只认这两个主报文
IRT_MESSAGES = (5, 105)
# IRT 轴 / IRT 运动控制从 V3.2 才有（版本门槛在 g2_motion_res_check.py 的 R4）
FW_IRT_FROM = (3, 2)
FW_V32_IRREVERSIBLE = "V3.2"

# 本机 PROFINET 角色：能做控制器、能做智能设备，**不能做 IRT 从站**
ROLE_IRT_SLAVE_OK = False

BOUNDARY = [
    "FAQ 5 的原文有两种读法：官方「脉冲轴和 IRT 轴可以做齿轮或凸轮同步吗？"
    "不支持。」可读作「两者之间不能跨类型同步」，也可读作「两者都不能做同步」。"
    "本工具按前者判，依据是同一页正文「支持单轴，凸轮，齿轮运动」——若按后者，"
    "正文与 FAQ 会自相矛盾。按前者的代价是同类型同步不判死；"
    "若官方真实口径是后者，本工具会漏报，请以页面原文为准",
    "本工具只判组合能否成立，不判数量：几根轴、几根 IRT、几张凸轮表够不够，"
    "看 `g2_motion_res_check.py`（R0–R10）；IRT 轴不得配进轴组是那个工具的 R8、"
    "IRT 轴在 V3.0/V3.1 上不存在是 R4，本工具都不重复判",
    "官方只给「不支持」，没给替代方案的细节：RT 网络走 V90 的 epos（基本定位器）"
    "是官方指向，但 epos 怎么组态不在本工具范围，也不在本包其它工具范围",
    "三类官方未逐条说明：扭矩模式是否只限 IRT 轴、虚拟轴能否做同步、"
    "本地编码器轴能否参与同步——本工具只标疑点，不判死",
    "固件 V3.2 不能降级到 V3.1 及任何更早版本是官方注意项，属升级决策；"
    "本工具只在表里填了 V3.2 时提醒一句，不把它当组态错误",
    "轴组态表离线读不到（`.smart` 的 zlib 明文里没有工艺对象、轴类型、"
    "报文号这一层），表必须人工从运动控制向导或工艺对象里抄过来，工具不猜",
    "不组态、不下载、不连设备：只回答「这张表在纸面上有没有踩到官方明确的禁令」，"
    "配得出来还要在软件里真组一遍、编译、下载、现场验",
]

CHECK_CODES = ["K0", "K1", "K2", "K3", "K4", "K5",
               "K6", "K7", "K8", "K9", "K10"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

HEADER = "轴号,轴类型,网络角色,固件,伺服DSC,报文号,首编码器,功能,主轴"


# ---------------------------------------------------------------- 归一化
def _up(text: str | None) -> str:
    return str(text or "").strip().upper().replace(" ", "").replace("\u3000", "")


def norm_axis(text: str | None) -> str | None:
    """'IRT' / 'irt轴' / '脉冲轴' / '虚拟轴' → 规范轴类型。"""
    s = _up(text)
    if not s:
        return None
    if s in AXIS_ALIAS:
        return AXIS_ALIAS[s]
    s2 = s.replace("轴", "")
    if s2 in AXIS_ALIAS:
        return AXIS_ALIAS[s2]
    return None


def norm_role(text: str | None) -> str | None:
    s = _up(text)
    if not s:
        return None
    if s in ROLES:
        return ROLES[s]
    s2 = s.replace("-", "").replace("_", "")
    for k, v in ROLES.items():
        if k.replace("-", "") == s2:
            return v
    return None


def parse_funcs(text: str | None) -> tuple[list[str], str | None]:
    if text is None:
        return [], None
    s = str(text).strip()
    if s == "":
        return [], None
    out: list[str] = []
    for p in re.split(r"[+＋,，/、;；\s]+", s):
        p = p.strip()
        if not p:
            continue
        if p in FUNCS:
            if p not in out:
                out.append(p)
        else:
            return [], f"功能「{p}」认不出——只认 {'/'.join(FUNCS)}"
    return out, None


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in ("是", "Y", "YES", "1", "TRUE", "T", "有", "支持", "√", "开"):
        return True
    if s in ("否", "N", "NO", "0", "FALSE", "F", "无", "不支持", "×", "-", "关"):
        return False
    return None


def parse_msg(text: str | None) -> tuple[int | None, str | None]:
    """报文号：'5' / '105' / '报文5' / '5号报文'。"""
    s = _up(text)
    if not s:
        return None, None
    m = re.search(r"\d+", s)
    if not m:
        return None, f"报文号「{text}」认不出——这里要写数字，如 5 或 105"
    return int(m.group()), None


def parse_fw(text: str | None) -> tuple[int, int] | None:
    s = _up(text)
    if not s:
        return None
    m = re.search(r"V?(\d+)[.．](\d+)", s)
    if not m:
        m = re.search(r"V?(\d+)", s)
        if m:
            return int(m.group(1)), 0
        return None
    return int(m.group(1)), int(m.group(2))


def parse_axis_no(text: str | None) -> tuple[int | None, str | None]:
    s = _up(text)
    if not s:
        return None, None
    m = re.search(r"\d+", s)
    if not m:
        return None, f"轴号「{text}」认不出——这里要写数字"
    return int(m.group()), None


# ---------------------------------------------------------------- 判定
def judge_one(axis: str, role: str | None, funcs: list[str],
              dsc: bool | None, msg: int | None,
              first_enc: bool | None, master: int | None,
              self_no: int | None, master_type: str | None) -> list[dict]:
    """单根轴的组合判定。返回 [{code,severity,msg,hint}]。"""
    out: list[dict] = []

    def add(code, sev, msg_, hint=""):
        out.append({"code": code, "severity": sev, "msg": msg_, "hint": hint})

    # ---- K2 本机作 IRT 从站（与轴类型无关，只要角色是从站）
    if role == "从站" and not ROLE_IRT_SLAVE_OK:
        add("K2", "ERROR",
            "网络角色填了「从站」——本机不支持做 PROFINET IRT 从站",
            "SMART 能做 IO 控制器，也能做智能设备（I-device）把数据交给上位 PLC，"
            "但**不能做 IRT 从站**（等时同步从站需要硬件支持，这一代没有）。"
            "要把数据交给上位做等时同步，只能换硬件或把同步主控放到驱动器侧")

    # ---- K1 RT 网络伺服用了运动控制指令
    if axis == "RT":
        used = [f for f in funcs if f in MC_FUNCS]
        if used:
            add("K1", "ERROR",
                f"RT 网络组态的伺服填了运动控制指令（{'、'.join(used)}）——不支持",
                "官方原话：「如果伺服组态在 RT 网络则不支持使用运动控制指令，"
                "可以参考 V90 通过 epos 方式控制」。RT 轴不是一个能跑 MC_* 的轴，"
                "而是一个只能走驱动器 epos（基本定位器）的站；"
                "要用 MC_Power / MC_MoveAbsolute 这套，必须把伺服组态到 IRT 网络")

    # ---- K4 / K5 / K6 IRT 轴的报文与 DSC 要求
    if axis == "IRT":
        if msg is not None and msg not in IRT_MESSAGES:
            add("K4", "ERROR",
                f"IRT 轴的报文号填了 {msg}，不是 5 或 105",
                "官方：IRT 轴支持的主报文只有 **5 号报文**与 **105 号报文**。"
                "1 号 / 3 号 / 102 号等标准报文即使驱动器支持，也不能用于 IRT 轴")
        if dsc is False:
            add("K5", "ERROR",
                "IRT 轴的伺服填了「不支持 DSC」——IRT 轴要求伺服支持动态伺服控制",
                "官方：IRT 轴「还需要伺服支持动态伺服控制 (DSC)」。"
                "驱动器不支持 DSC 就只能退回 RT 网络走 epos，而 RT 网络又不支持 MC_*")
        if dsc is True and first_enc is False:
            add("K6", "ERROR",
                "用了 DSC，但驱动器第一个编码器没作轴的第一个编码器",
                "官方要求：「将驱动器的电机编码器（报文中的第一个编码器）"
                "用作轴的第一个编码器」。用 DSC 时若拿第二个编码器当轴反馈，"
                "DSC 不成立，位置环表现会与预期不符")

    # ---- K7 扭矩模式用在非 IRT 轴
    if "扭矩" in funcs and axis != "IRT":
        add("K7", "WARN",
            f"{AXIS_TYPES.get(axis, axis)}上填了扭矩模式——官方没限定轴类型，标盲区",
            "《G2 V3.2 新功能概述》正文只写「支持多种控制模式：位置模式、速度模式和"
            "扭矩模式」并新增 MC_TorqueControl / MC_TorqueRange / MC_TorqueLimiting，"
            "**没写哪些轴类型支持扭矩**。扭矩通常依赖力/力矩反馈，"
            "脉冲轴一般没有这条通路——先按不支持准备，到软件里实测确认")

    # ---- K3 / K8 齿轮或凸轮同步的两端轴类型
    sync = [f for f in funcs if f in SYNC_FUNCS]
    if sync and master is not None and self_no is not None and master == self_no:
        add("K9", "WARN",
            f"主轴填了 {master}，就是这根轴自己——自同步没有意义",
            "齿轮/凸轮同步必须是一根轴跟随另一根轴；主轴填自己，"
            "软件里会拒绝或退化成不动")
    elif sync and master is not None and master_type is None:
        add("K9", "WARN",
            f"主轴号 {master} 在表里找不到",
            "主轴必须也是本表里的一行（它同样要占一个轴资源）。"
            "填了不存在的轴号，要么是抄错了，要么是主轴漏登记")
    elif sync and master_type is not None and axis != master_type:
        pair = {axis, master_type}
        if pair == {"PTO", "IRT"}:
            add("K3", "ERROR",
                f"{AXIS_TYPES.get(axis, axis)}跟随 {AXIS_TYPES.get(master_type, master_type)}"
                f"做{'、'.join(sync)}同步——官方明确不支持跨这两类",
                "官方 FAQ 原文：「S7-200 SMART G2 V3.2 的脉冲轴和 IRT 轴可以做齿轮或"
                "凸轮同步吗？不支持。」脉冲轴与 IRT 轴是两个不同的时间基准"
                "（本地脉冲发生器 vs 等时同步总线），跨它们做同步不成立。"
                "要么两根都做 PTO、要么两根都做 IRT")
        else:
            add("K8", "WARN",
                f"{AXIS_TYPES.get(axis, axis)}跟随 {AXIS_TYPES.get(master_type, master_type)}"
                f"做{'、'.join(sync)}同步——官方没说过这种组合，标盲区",
                "官方只明确了「脉冲轴与 IRT 轴之间不支持」这一对，"
                "其他跨类型组合（虚拟轴、本地编码器轴参与同步）没有逐条说明。"
                "先按不成立准备，到软件里实测")

    return out


def analyze(entries: list[dict], fw: tuple[int, int] | None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, msg_, hint=""):
        findings.append({"code": code, "severity": sev, "msg": msg_, "hint": hint})

    # 轴号 → 轴类型（供主从配对查表）
    type_of: dict[int, str] = {}
    for e in entries:
        if e.get("axis") and e.get("no") is not None:
            type_of[e["no"]] = e["axis"]

    # ---- K0 认不出
    for e in entries:
        if e.get("axis") is None:
            add("K0", "ERROR",
                f"第 {e['line']} 行轴类型「{e.get('raw_axis') or '（空）'}」认不出",
                f"只认 {'/'.join(AXIS_TYPES)}；别名（脉冲、脉冲轴、VIRT、ENC）也认")
        if e.get("role_err"):
            add("K0", "ERROR", f"第 {e['line']} 行：{e['role_err']}",
                f"只认 {'/'.join(sorted(set(ROLES.values())))}")
        if e.get("func_err"):
            add("K0", "ERROR", f"第 {e['line']} 行：{e['func_err']}", "")
        if e.get("msg_err"):
            add("K0", "ERROR", f"第 {e['line']} 行：{e['msg_err']}", "")

    # ---- 逐轴判定
    for e in entries:
        axis = e.get("axis")
        if axis is None:
            continue
        master = e.get("master")
        master_type = type_of.get(master) if master is not None else None
        for f in judge_one(axis, e.get("role"), e.get("funcs") or [],
                           e.get("dsc"), e.get("msg"), e.get("first_enc"),
                           master, e.get("no"), master_type):
            f["msg"] = f"第 {e['line']} 行（轴 {e.get('no') or '—'}）：" + f["msg"]
            findings.append(f)

    # ---- 盲区：IRT 轴缺 DSC / 报文 / 首编码器
    for e in entries:
        if e.get("axis") != "IRT":
            continue
        no = e.get("no") or "—"
        if e.get("dsc") is None:
            blind.append(f"轴 {no} 是 IRT 轴但没填「伺服DSC」——"
                         f"DSC 是 IRT 轴的硬要求，不填就没法判 K5/K6")
        if e.get("msg") is None:
            blind.append(f"轴 {no} 是 IRT 轴但没填报文号——"
                         f"官方只认 5 与 105，不填就没法判 K4")
        elif e.get("msg") in IRT_MESSAGES and e.get("dsc") is True \
                and e.get("first_enc") is None:
            blind.append(f"轴 {no} 用了 DSC 但没填「首编码器」——"
                         f"没法判 K6")

    # ---- K10 汇总（INFO）
    if entries:
        n = len([e for e in entries if e.get("axis")])
        by_type: dict[str, int] = {}
        by_func: dict[str, int] = {}
        for e in entries:
            if not e.get("axis"):
                continue
            by_type[e["axis"]] = by_type.get(e["axis"], 0) + 1
            for f in e.get("funcs") or []:
                by_func[f] = by_func.get(f, 0) + 1
        type_txt = "、".join(f"{k} {v} 根" for k, v in by_type.items()) or "无"
        func_txt = "、".join(f"{k} {v} 根" for k, v in by_func.items()) or "无"
        hint = f"按轴类型：{type_txt}；按功能：{func_txt}"
        if fw == FW_IRT_FROM:
            hint += ("\n表里固件是 V3.2——**这个版本不能降级到 V3.1 及任何更早版本**"
                     "（官方注意项），升级前先确认回退方案")
        add("K10", "INFO",
            f"共 {n} 根轴，其中 {len([e for e in entries if e.get('axis') == 'IRT'])} 根 IRT",
            hint)

    return findings, blind


# ---------------------------------------------------------------- 读表
def _cell(row: list[str], idx: int) -> str:
    return row[idx].strip() if idx < len(row) else ""


def build_entry(line: int, no_txt: str, axis_txt: str, role_txt: str,
                fw_txt: str, dsc_txt: str, msg_txt: str, enc_txt: str,
                func_txt: str, master_txt: str) -> dict:
    no, no_err = parse_axis_no(no_txt)
    axis = norm_axis(axis_txt)
    role = norm_role(role_txt)
    role_err = None
    if _up(role_txt) and role is None:
        role_err = f"网络角色「{role_txt}」认不出"
    funcs, func_err = parse_funcs(func_txt)
    msg, msg_err = parse_msg(msg_txt)
    master, _ = parse_axis_no(master_txt)
    return {
        "line": line, "no": no, "no_err": no_err,
        "raw_axis": axis_txt, "axis": axis,
        "role": role, "role_err": role_err,
        "fw": parse_fw(fw_txt),
        "dsc": parse_bool(dsc_txt),
        "msg": msg, "msg_err": msg_err,
        "first_enc": parse_bool(enc_txt),
        "funcs": funcs, "func_err": func_err,
        "master": master,
    }


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "文件编码认不出（试过 utf-8 / gbk / gb18030）"

    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return [], "文件是空的"
    if len(rows) < 2:
        return [], "只有表头，没有数据行"

    head = [c.strip() for c in rows[0]]
    need = ["轴号", "轴类型", "功能"]
    for n in need:
        if n not in head:
            return [], f"表头要有「{'」「'.join(need)}」三列（其余列可选）"
    idx = {n: head.index(n) for n in head}

    def get(r, name):
        return _cell(r, idx[name]) if name in idx else ""

    out: list[dict] = []
    for n, r in enumerate(rows[1:], start=2):
        out.append(build_entry(
            n, get(r, "轴号"), get(r, "轴类型"), get(r, "网络角色"),
            get(r, "固件"), get(r, "伺服DSC"), get(r, "报文号"),
            get(r, "首编码器"), get(r, "功能"), get(r, "主轴")))
    return out, None


# ---------------------------------------------------------------- 渲染
def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _w(s))
    return (" " * gap + s) if right else (s + " " * gap)


def _emit(L: list[str], f: dict) -> None:
    L.append(f"  {f['code']:4s} {f['severity']:5s} {f['msg']}")
    hint = f.get("hint") or ""
    for i, ln in enumerate(hint.splitlines()):
        L.append(("        → " if i == 0 else "          ") + ln)


def render_map() -> str:
    L = ["G2 V3.2 运动控制组态合法性（离线速查）", "=" * 52, ""]

    L.append("五条官方明确的「不支持」")
    L.append("  K1  RT 网络组态的伺服，六项运动控制指令一项都不能用")
    L.append("        → 走 V90 的 epos（基本定位器）；要用 MC_* 必须组到 IRT 网络")
    L.append("  K2  本机不能作 PROFINET IRT 从站")
    L.append("        → 能做 IO 控制器、能做智能设备（I-device），就是不能做 IRT 从站")
    L.append("  K3  脉冲轴与 IRT 轴之间不能做齿轮或凸轮同步")
    L.append("        → 两根都做 PTO、或两根都做 IRT")
    L.append("  K4  IRT 轴的主报文只有 5 号与 105 号")
    L.append("  K5  IRT 轴要求伺服支持动态伺服控制（DSC）")
    L.append("  K6  用 DSC 时，驱动器第一个编码器必须作轴的第一个编码器")
    L.append("")

    L.append("轴类型一览")
    L.append("  " + _pad("轴类型", 8) + _pad("含义", 30) + "能不能跑 MC_*")
    for k, v in AXIS_TYPES.items():
        can = {"PTO": "能（本地脉冲）", "IRT": "能（等时同步）",
               "RT": "**不能**（只能 epos）", "虚拟": "能（无物理输出）",
               "编码器": "未明说（盲区）"}[k]
        L.append("  " + _pad(k, 8) + _pad(v, 30) + can)
    L.append("")

    L.append("六项功能")
    for k, v in FUNCS.items():
        L.append(f"  {_pad(k, 6)} {v}")
    L.append("")

    L.append("不重复判的两条（去跑 g2_motion_res_check.py）")
    L.append("  · IRT 轴不得配进轴组 → 那个工具的 R8")
    L.append("  · IRT 轴在 V3.0/V3.1 上不存在 → 那个工具的 R4")
    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def render_codes() -> str:
    L = ["g2_motion_combo_check.py — G2 运动控制组态合法性核对", "",
         "检查码（K 系列，共 11 条）："]
    for code, sev, msg in (
        ("K0", "ERROR", "轴类型 / 网络角色 / 功能 / DSC / 报文号 认不出"),
        ("K1", "ERROR", "RT 网络组态的伺服用了运动控制指令（六项功能任一）"),
        ("K2", "ERROR", "本机作 PROFINET IRT 从站"),
        ("K3", "ERROR", "脉冲轴与 IRT 轴之间做齿轮/凸轮同步（官方明确不支持）"),
        ("K4", "ERROR", "IRT 轴的报文号不是 5 或 105"),
        ("K5", "ERROR", "IRT 轴的伺服不支持 DSC"),
        ("K6", "ERROR", "用了 DSC 但驱动器第一个编码器没作轴的第一个编码器"),
        ("K7", "WARN", "扭矩模式用在非 IRT 轴（官方未限定轴类型，标盲区）"),
        ("K8", "WARN", "其他跨类型同步（虚拟↔PTO 等，官方未明说）"),
        ("K9", "WARN", "主从轴配对问题（主轴填自己、主轴号不存在）"),
        ("K10", "INFO", "汇总（轴数、功能分布、V3.2 不可降级提醒）"),
    ):
        L.append(f"  {code:4s} {sev:5s} {msg}")
    L += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 有盲区 / 3 输入错", "",
          "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_calc(entry: dict) -> str:
    findings, blind = analyze([entry], entry.get("fw"))
    L = ["G2 运动控制组态判定（单轴）", "=" * 52, ""]
    axis = entry.get("axis")
    L.append(f"  轴类型  {axis or '—'}  {AXIS_TYPES.get(axis, '')}")
    if entry.get("role"):
        L.append(f"  网络角色 {entry['role']}")
    if entry.get("funcs"):
        L.append(f"  功能    {'、'.join(entry['funcs'])}")
    if axis == "IRT":
        dsc = {True: "是", False: "否", None: "未填"}[entry.get("dsc")]
        enc = {True: "是", False: "否", None: "未填"}[entry.get("first_enc")]
        L.append(f"  伺服DSC  {dsc}    报文号 {entry.get('msg') or '未填'}    "
                 f"首编码器 {enc}")
    L.append("")
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    if not hard:
        L.append("  这条组合没查出问题。")
    else:
        for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            _emit(L, {**f, "msg": f["msg"].split("：", 1)[-1]
                      if f["msg"].startswith("第 1 行（轴") else f["msg"]})
    if blind:
        L.append("")
        L.append("  盲区：")
        for b in blind:
            L.append(f"  · {b}")
    L += ["", "  组合成立不代表能跑：数量上限看 g2_motion_res_check.py，"
              "点占用看 io_conflict_check.py。"]
    return "\n".join(L)


def render(entries: list[dict], findings: list[dict], blind: list[str]) -> str:
    L = ["G2 运动控制组态合法性核对", "=" * 52, ""]

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings if f["severity"] == "INFO"]
    hard.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"]))

    if not hard:
        L.append("  这张表没查出问题。")
    else:
        L.append(f"  查出 {len(hard)} 条：")
        for f in hard:
            _emit(L, f)
    if info:
        L.append("")
        for f in info:
            _emit(L, f)
    if blind:
        L.append("")
        L.append("  盲区（没查出问题，但这次没条件查）：")
        for b in blind:
            L.append(f"  · {b}")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


DEMO = """轴号,轴类型,网络角色,固件,伺服DSC,报文号,首编码器,功能,主轴
1,PTO,控制器,V3.2,,,,定位,
2,IRT,控制器,V3.2,是,5,是,定位+齿轮,1
3,IRT,控制器,V3.2,否,5,是,定位,
4,IRT,控制器,V3.2,是,3,是,定位,
5,IRT,控制器,V3.2,是,105,否,定位,
6,RT,控制器,V3.2,,,,定位,
7,虚拟,控制器,V3.2,,,,凸轮,1
8,PTO,控制器,V3.2,,,,齿轮,8
9,PTO,控制器,V3.2,,,,齿轮,99
10,IRT,从站,V3.2,是,5,是,定位,
11,XYZ,控制器,V3.2,,,,定位,
12,PTO,控制器,V3.2,,,,扭矩,
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="g2_motion_combo_check.py",
        description="S7-200 SMART G2 V3.2 运动控制组态合法性核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：五条不支持、轴类型、六项功能、不重复判的两条")
    sub.add_parser("codes", help="检查码说明")
    sub.add_parser("demo", help="输出一份故意留错的轴组态表 CSV")

    pc = sub.add_parser("calc", help="单轴快速判定")
    pc.add_argument("--type", dest="axis", default="", help="轴类型：PTO/IRT/RT/虚拟/编码器")
    pc.add_argument("--role", default="", help="网络角色：控制器/智能设备/从站")
    pc.add_argument("--func", default="", help="功能，用 + 分隔，如 定位+齿轮")
    pc.add_argument("--dsc", default="", help="伺服是否支持 DSC：是/否")
    pc.add_argument("--msg", dest="msgno", default="", help="报文号：5 / 105")
    pc.add_argument("--first-enc", default="", help="驱动器第一个编码器是否作轴的第一个编码器：是/否")
    pc.add_argument("--master", default="", help="主轴轴号（齿轮/凸轮时）")
    pc.add_argument("--fw", default="", help="固件版本，如 V3.2")

    pk = sub.add_parser("check", help="核对轴组态表 CSV")
    pk.add_argument("file", help="运动组合表 CSV（同一轴上的指令组合）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "codes":
        print(render_codes())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0

    if args.cmd == "calc":
        if not args.axis.strip():
            print("输入有问题：calc 至少给 --type（PTO/IRT/RT/虚拟/编码器）")
            return 3
        entry = build_entry(1, "1", args.axis, args.role, args.fw,
                            args.dsc, args.msgno, args.first_enc,
                            args.func, args.master)
        if entry["axis"] is None:
            print(f"输入有问题：轴类型「{args.axis}」认不出——"
                  f"只认 {'/'.join(AXIS_TYPES)}")
            return 3
        if entry["func_err"] or entry["role_err"] or entry["msg_err"]:
            print(f"输入有问题：{entry['func_err'] or entry['role_err'] or entry['msg_err']}")
            return 3
        print(render_calc(entry))
        findings, _ = analyze([entry], entry.get("fw"))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        return 1 if hard else 0

    if args.cmd == "check":
        path = Path(args.file)
        entries, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        fw = None
        for e in entries:
            if e.get("fw"):
                fw = e["fw"]
                break
        findings, blind = analyze(entries, fw)
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(entries, findings, blind))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        if hard:
            return 1
        if blind:
            return 2
        return 0

    ap.print_help()
    return 3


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
