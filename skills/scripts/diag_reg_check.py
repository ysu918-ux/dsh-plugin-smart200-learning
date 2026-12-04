#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_reg_check.py — S7-200 SMART 诊断寄存器三层判读（离线）。

一句话：`hw_diag_check.py` 管的是**扩展模块那一层**（EM0~EM7 的 ID / 错误字节 /
报警字怎么拆）；而**另外三层**——I/O 全局位、I/O 总线计数器、CPU 与信号板自己的
报警字——包内一直没有工具判，只能靠人凭印象念。这一版补的就是这三层。

钉六类事：

1. **三层不是一回事，混着读必然读错**：
   - **I/O 全局位**：`SM5.0` 有没有 I/O 错误、`SM5.1` 数字量点数超了、
     `SM5.2` 模拟量点数超了——都是**位**；
   - **I/O 总线**：`SMW98` 是**扩展 I/O 总线奇偶校验错误的次数**，
     官方原话「每次检测到……该字的值将加 1。上电和用户写入零时，该字将清零」
     ——它是个**累加计数器**，不是「0 正常 / 1 有错」的位；
   - **CPU 与信号板**：`SMW100`（CPU 报警字）、`SMW102`（信号板报警字）是
     **位域**，和 `SMW104~SMW114`（各扩展模块）同一套格式，不是计数。
2. **信号板的地址跨代搬过家**：符号表里 `SMB28/SMB29` 是 V2 起的「信号板 ID /
   错误」，而 **V3 G1 起另有 `SMB32/SMB33` 叫「信号板 1 ID / 错误」**。
   同一块物理槽位、两代地址不同——照老手册抄到 V3 工程上，读的是另一个位置。
3. **全局位与局部读数必须互相印证**：`SM5.0` 说「没有任何 I/O 错误」而
   `SMW98` / `SMW100` / `SB_Err` / `SMW102` 里有非零值，两边必有一错
   （要么位没刷新、要么地址抄错行）。
4. **`SM5.1` / `SM5.2` 是「点数超了」不是「模块坏了」**：官方措辞是
   「过多的数字量 / 模拟量 I/O 点连接到 I/O 总线」。看到这两位置 1 先去算点数
   （`power_budget.py` / `g2_io_capacity_check.py`），别去换模块。
5. **没有信号板却报信号板错**：`SB_ID = 0` 说明这个槽位没有板子，
   此时 `SB_Err` 或 `SMW102` 非零只能是**表抄错行**，不是真故障。
6. **`SM5.0` 置 1 而三处局部读数全 0**：错误在**扩展模块那一层**
   （ID 字节 / 错误字节 / 报警字），那一层归 `hw_diag_check.py`，不在本工具范围。

它查这些（DR 系列，共 11 条）：
  DR0  ERROR  行认不出（固件认不出，或三个关键读数全空）
  DR1  ERROR  信号板地址跨代错（V2 用了 V3 才有的 SMB32/SMB33）
  DR2  ERROR  SMW98 被当报警位读（它是累加计数器）
  DR3  ERROR  SMW100 / SMW102 被当计数读（它们是报警字位域）
  DR4  ERROR  SM5.0=0 却有局部错误（全局位与局部读数矛盾）
  DR5  ERROR  SB_ID=0 却有 SB_Err 或 SMW102 非零（没有板子却报板子错）
  DR6  WARN   SM5.1 / SM5.2 = 1（是点数超了，不是模块坏了）
  DR7  WARN   SM5.0=1 但三处局部读数全 0（错误在扩展模块层，转 hw_diag）
  DR8  WARN   SB_Err 与 SMW102 一处说错一处说没错
  DR9  INFO   按读数给出「先看哪一层」
  DR10 INFO   汇总

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错。

读数表 CSV 列（表头必须一模一样，顺序不限）：
  名称,固件,SM5.0,SM5.1,SM5.2,SMW98,SMW100,SB_ID地址,SB_ID,SB_Err,SMW102,误读

  固件        V2.7 / V2.8 / V3.0
  SM5.0~5.2   0 或 1
  SMW98       十进制或 16#xx；它是**次数**
  SMW100      十进制或 16#xx；它是**报警字**
  SB_ID地址   SMB28（V2）/ SMB32（V3）；留空按固件推
  SB_ID / SB_Err / SMW102  同上；SB_ID=0 表示没有信号板
  误读        分号分隔，可写 SMW98当位 / SMW100当计数 / SMW102当计数

来源：官方《硬件诊断》（2024-01-12）表 1「特殊寄存器诊断地址」；
SM 符号名与代次归属取自包内 `sys_symbols.py` 从真实工程提取的系统符号表。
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
# 三层诊断地址（官方表 1 给地址，符号表给名字与代次）
LAYERS = {
    "全局位": [
        ("SM5.0", "有没有 I/O 错误", "位", "V2"),
        ("SM5.1", "数字量 I/O 点是否过多", "位", "V2"),
        ("SM5.2", "模拟量 I/O 点是否过多", "位", "V2"),
    ],
    "I/O 总线": [
        ("SMW98", "扩展 I/O 总线奇偶校验错误**次数**", "计数器", "V2"),
    ],
    "CPU": [
        ("SMW100", "CPU 诊断报警代码", "报警字", "V2"),
        ("SMB6", "CPU 型号（CPU_ID）", "编码", "V2"),
        ("SMB7", "I/O 类型（CPU_IO）", "编码", "V2"),
    ],
    "信号板": [
        ("SMB28", "信号板 ID（SB_ID，V2 口径）", "编码", "V2"),
        ("SMB29", "信号板错误（SB_Err，V2 口径）", "位", "V2"),
        ("SMW102", "信号板诊断报警代码（SB_Alarm）", "报警字", "V2"),
        ("SMB32", "信号板 1 ID（SB1_ID，V3 口径）", "编码", "V3.0"),
        ("SMB33", "信号板 1 错误（SB1_Err，V3 口径）", "位", "V3.0"),
    ],
}

FW_ALL = ("V2.7", "V2.8", "V3.0")
FW_ALIAS = {
    "V2.7": "V2.7", "V2.8": "V2.8", "V3.0": "V3.0",
    "V2": "V2.8", "V3": "V3.0", "V2.X": "V2.8", "V3.X": "V3.0",
    "2.7": "V2.7", "2.8": "V2.8", "3.0": "V3.0",
}

# 信号板地址的跨代归属（符号表 observed）
SB_ADDR_V2 = ("SMB28", "SMB29")
SB_ADDR_V3 = ("SMB32", "SMB33")

# 「误读」列认的写法
MISREAD = {
    "SMW98当位": "SMW98",
    "SMW98当报警位": "SMW98",
    "SMW100当计数": "SMW100",
    "SMW102当计数": "SMW102",
}
MISREAD_TARGET = {"SMW98", "SMW100", "SMW102"}

CHECK_CODES = ["DR0", "DR1", "DR2", "DR3", "DR4", "DR5",
               "DR6", "DR7", "DR8", "DR9", "DR10"]

CODE_TITLE = {
    "DR0": ("ERROR", "行认不出"),
    "DR1": ("ERROR", "信号板地址跨代错"),
    "DR2": ("ERROR", "SMW98 被当报警位读"),
    "DR3": ("ERROR", "SMW100/SMW102 被当计数读"),
    "DR4": ("ERROR", "SM5.0 与局部读数矛盾"),
    "DR5": ("ERROR", "没有信号板却报信号板错"),
    "DR6": ("WARN", "点数超了不是模块坏了"),
    "DR7": ("WARN", "错误在扩展模块层"),
    "DR8": ("WARN", "错误字节与报警字不一致"),
    "DR9": ("INFO", "先看哪一层"),
    "DR10": ("INFO", "汇总"),
}

BOUNDARY = [
    "地址取自官方《硬件诊断》表 1（2024-01-12）：SMB5 / SMW98 / SMB6~SMB7 / "
    "SMW100 / SMB8~SMB19 / SMW104~SMW114 / SMB28~SMB29 / SMW102 逐条可查；"
    "工具不连设备、不读 CPU、不监控 SM 区，判的是「你抄下来的这张读数表自相矛盾吗」",
    "SM 符号名与代次归属取自包内 `sys_symbols.py` 从真实工程提取的系统符号表"
    "（observed，不是手册正文）：`SMB6 CPU_ID`、`SMB7 CPU_IO`、`SMB28 SB_ID`、"
    "`SMB29 SB_Err`、`SMB32 SB1_ID`、`SMB33 SB1_Err`、`SMW98 EM_Parity_Err`、"
    "`SMW100 CPU_Alarm`、`SMW102 SB_Alarm`",
    "「信号板地址为什么搬过家」是推断（inferred）：符号表显示 V3 G1 起新增 "
    "`SMB31 P2_Config`（端口 2），而信号板地址从 `SMB28/29` 变成 `SMB32/33`——"
    "「端口 2 占了中间两个字所以信号板后移」说得通，但官方没有明说，"
    "所以只作为解释给出，判定只看符号表里的代次归属",
    "`SM5.1` / `SM5.2` 的「点数超了」只判置位，不判到底超了多少："
    "点数账在 `power_budget.py` 与 `g2_io_capacity_check.py`，本工具不重复算",
    "扩展模块那一层（EM0~EM7 的 ID / 错误字节 / 报警字）不在本工具范围："
    "那是 `hw_diag_check.py` 的活，本工具只在 `SM5.0=1` 而三处局部读数全 0 时"
    "指一句「去那边」",
    "读数表离线读不到：`.smart` 的 zlib 明文里没有运行时 SM 值这一层，"
    "表必须由人从在线监控或「PLC 信息」抄过来",
    "不判报警字的位含义：`SMW100` / `SMW102` 与 `SMW104~SMW114` 是同一套位域格式，"
    "拆位在 `hw_diag_check.py` 的 `alarm` 子命令里做，本工具只判「有没有把位域当计数念」",
]

HEADER = ("名称,固件,SM5.0,SM5.1,SM5.2,SMW98,SMW100,"
          "SB_ID地址,SB_ID,SB_Err,SMW102,误读")


# ---------------------------------------------------------------- 工具函数
def _pad(s: str, w: int, right: bool = False) -> str:
    s = str(s)
    n = w - sum(2 if ord(c) > 0x2E7F else 1 for c in s)
    if n <= 0:
        return s
    return (" " * n + s) if right else (s + " " * n)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).upper()


def _num(s: str):
    """'0' / '1' / '25' / '16#19' → int；空或认不出 → None"""
    t = (s or "").strip()
    if not t:
        return None
    m = re.match(r"^16#([0-9A-Fa-f]{1,4})$", t)
    if m:
        return int(m.group(1), 16)
    m = re.match(r"^0[xX]([0-9A-Fa-f]{1,4})$", t)
    if m:
        return int(m.group(1), 16)
    m = re.match(r"^(\d{1,5})$", t)
    if m:
        return int(m.group(1))
    return None


def _bit(s: str):
    v = _num(s)
    if v is None:
        return None
    return v if v in (0, 1) else None


def norm_fw(s: str):
    return FW_ALIAS.get(_norm(s))


def norm_sb_addr(s: str):
    t = _norm(s)
    if not t:
        return None
    return t if t in (SB_ADDR_V2 + SB_ADDR_V3) else None


def parse_misread(s: str):
    """'SMW98当位;SMW100当计数' → {'SMW98','SMW100'}；认不出的记在返回的第二个值里"""
    out, bad = set(), []
    for part in re.split(r"[;；,，]", s or ""):
        t = _norm(part)
        if not t:
            continue
        if t in MISREAD:
            out.add(MISREAD[t])
        else:
            bad.append(part.strip())
    return out, bad


def default_sb_addr(fw: str):
    if fw == "V3.0":
        return "SMB32"
    if fw in ("V2.7", "V2.8"):
        return "SMB28"
    return None


# ---------------------------------------------------------------- 判定
def build_entry(row: dict, lineno: int):
    bad = []
    name = (row.get("名称") or "").strip() or f"第 {lineno} 行"

    fw_raw = row.get("固件", "")
    fw = norm_fw(fw_raw)
    if fw is None:
        bad.append("固件")

    b0 = _bit(row.get("SM5.0", ""))
    b1 = _bit(row.get("SM5.1", ""))
    b2 = _bit(row.get("SM5.2", ""))
    w98 = _num(row.get("SMW98", ""))
    w100 = _num(row.get("SMW100", ""))

    sb_addr_raw = row.get("SB_ID地址", "")
    sb_addr = norm_sb_addr(sb_addr_raw)
    sb_addr_given = bool(_norm(sb_addr_raw))
    if sb_addr_given and sb_addr is None:
        bad.append("SB_ID地址")

    sb_id = _num(row.get("SB_ID", ""))
    sb_err = _num(row.get("SB_Err", ""))
    w102 = _num(row.get("SMW102", ""))

    mis, mis_bad = parse_misread(row.get("误读", ""))
    if mis_bad:
        bad.append("误读")

    return {
        "name": name, "line": lineno, "fw": fw, "fw_raw": (fw_raw or "").strip(),
        "b0": b0, "b1": b1, "b2": b2,
        "w98": w98, "w100": w100,
        "sb_addr": sb_addr, "sb_addr_given": sb_addr_given,
        "sb_id": sb_id, "sb_err": sb_err, "w102": w102,
        "mis": mis, "bad": bad,
    }


def judge(entries):
    findings = []
    blind = []

    def add(code, sev, msg, hint):
        findings.append({"code": code, "severity": sev,
                         "msg": msg, "hint": hint})

    for e in entries:
        tag = f"第 {e['line']} 行「{e['name']}」"

        if e["bad"]:
            add("DR0", "ERROR",
                f"{tag}：认不出（{'、'.join(e['bad'])}）",
                "**固件**写 V2.7 / V2.8 / V3.0（信号板地址归属靠它判）；"
                "**SM5.0 / SM5.1 / SM5.2** 只填 0 或 1；"
                "**SMW98 / SMW100 / SMW102** 填十进制或 `16#xx`；"
                "**误读**只认 `SMW98当位`、`SMW100当计数`、`SMW102当计数`")
            continue

        if e["b0"] is None and e["w98"] is None and e["w100"] is None:
            add("DR0", "ERROR",
                f"{tag}：三个关键读数全空（SM5.0 / SMW98 / SMW100）",
                "至少要有一样才判得下去。这三样正好对应三层：全局位、总线计数、"
                "CPU 报警字——只抄了信号板那几个字节的话，判不了全局矛盾")
            continue

        # ---- DR1 信号板地址跨代
        if e["sb_addr"]:
            if e["fw"] in ("V2.7", "V2.8") and e["sb_addr"] in SB_ADDR_V3:
                add("DR1", "ERROR",
                    f"{tag}：固件是 {e['fw']}，却用 `{e['sb_addr']}` 读信号板",
                    "符号表里 `SMB32 SB1_ID` / `SMB33 SB1_Err` 标的是 **V3 G1（V3.0）**，"
                    "V2 时代没有这两个地址。照 V3 的资料抄到 V2 工程上，"
                    "读的是一个**当时不存在的位置**——PLC 不报错，只给你一个 0，"
                    "于是你以为「信号板没问题」")
            elif e["fw"] == "V3.0" and e["sb_addr"] in SB_ADDR_V2:
                add("DR1", "WARN",
                    f"{tag}：固件是 V3.0，却用 `{e['sb_addr']}` 读信号板",
                    "符号表里 V3 G1 起另有 `SMB32 SB1_ID` / `SMB33 SB1_Err` 叫"
                    "「信号板 1」，而 `SMB28/SMB29` 是 V2 起的「信号板」。"
                    "两代都列着，所以这不算错地址——但**同一个物理槽位在两代里名字不同**，"
                    "照哪一代的资料念要心里有数。若现场是 V3 的 1 号板，用 SMB32/SMB33 更贴")

        # ---- DR2 / DR3 误读
        if "SMW98" in e["mis"]:
            add("DR2", "ERROR",
                f"{tag}：把 `SMW98` 当报警位读",
                "官方原文：「**每次检测到扩展 I/O 总线发生奇偶校验错误时，该字的值将加 1。"
                "上电和用户写入零时，该字将清零**」——它是**累加次数**，不是"
                "「0 = 正常 / 1 = 有错」的位。读到 7 不是「错 7 次里的第 1 次」，"
                "而是**一共错了 7 次**；读到 0 也不代表没出过问题（上电就清零）")
        if "SMW100" in e["mis"]:
            add("DR3", "ERROR",
                f"{tag}：把 `SMW100` 当计数读",
                "`SMW100` 是 **CPU 的诊断报警代码（报警字）**，和 "
                "`SMW104~SMW114`（各扩展模块）是**同一套位域格式**："
                "bit15 方向、bit14 范围、bit13~8 通道号、bit7~0 报警码。"
                "把它当一个整数念，会把「整个通道范围超出上限」读成「报警 4007」")
        if "SMW102" in e["mis"]:
            add("DR3", "ERROR",
                f"{tag}：把 `SMW102` 当计数读",
                "`SMW102` 是**信号板的诊断报警代码（报警字）**，与 `SMW100` 同一套位域。"
                "要拆位用 `hw_diag_check.py alarm`，别当整数念")

        # ---- DR4 全局位与局部读数矛盾
        local = [("SMW98", e["w98"]), ("SMW100", e["w100"]),
                 ("SB_Err", e["sb_err"]), ("SMW102", e["w102"])]
        nz = [(k, v) for k, v in local if v is not None and v > 0]
        if e["b0"] == 0 and nz:
            add("DR4", "ERROR",
                f"{tag}：`SM5.0` 说没有 I/O 错误，但 "
                f"{'、'.join(f'{k}={v}' for k, v in nz)} 非零",
                "`SM5.0` 的定义是「**存在任何 I/O 错误时置位为 1**」。"
                "它说没有、而局部读数说有时，两边必有一错：要么 `SM5.0` 那个位没刷新"
                "（或抄的是上电瞬间的值），要么**地址抄错了行**。"
                "先回核一遍地址，再怀疑硬件")

        # ---- DR5 没有信号板却报错
        if e["sb_id"] is not None and e["sb_id"] == 0:
            bad_sb = [(k, v) for k, v in (("SB_Err", e["sb_err"]),
                                          ("SMW102", e["w102"]))
                      if v is not None and v > 0]
            if bad_sb:
                add("DR5", "ERROR",
                    f"{tag}：`SB_ID=0`（这个槽位没有信号板），但 "
                    f"{'、'.join(f'{k}={v}' for k, v in bad_sb)} 非零",
                    "没有板子就不会有板子的错误。这种情况只有一个来源："
                    "**表抄错行了**——把别的槽位的值填到了信号板这一行。"
                    "先回头核槽位，别去现场找那块不存在的板子")

        # ---- DR6 点数超了
        if e["b1"] == 1 or e["b2"] == 1:
            which = []
            if e["b1"] == 1:
                which.append("`SM5.1`（数字量 I/O 点过多）")
            if e["b2"] == 1:
                which.append("`SM5.2`（模拟量 I/O 点过多）")
            add("DR6", "WARN",
                f"{tag}：{'、'.join(which)} 置位",
                "官方措辞是「**过多的数字量 / 模拟量 I/O 点连接到 I/O 总线**」——"
                "这是**点数超了**，不是模块坏了。先去算点数与槽位："
                "`power_budget.py`（5V 与 24V 两本账）、`g2_io_capacity_check.py`（G2 的 16 个槽位）、"
                "`io_map.py`（地址有没有越界）。换模块解决不了点数超限")

        # ---- DR7 错误在扩展模块层
        if e["b0"] == 1 and not nz:
            add("DR7", "WARN",
                f"{tag}：`SM5.0` 置 1，但三处局部读数全 0",
                "`SM5.0` 说有 I/O 错误，而总线计数、CPU 报警字、信号板两处都没数——"
                "**错误在扩展模块那一层**（各槽的 ID 字节 / 错误字节 / 报警字）。"
                "那一层归 `hw_diag_check.py`：`... alarm 16#4007` 拆报警字、"
                "`... check 诊断表.csv` 判槽位与字段有没有对不上")

        # ---- DR8 错误字节与报警字不一致
        if (e["sb_err"] is not None and e["w102"] is not None
                and e["sb_id"] not in (None, 0)):
            if (e["sb_err"] > 0) != (e["w102"] > 0):
                add("DR8", "WARN",
                    f"{tag}：`SB_Err={e['sb_err']}` 与 `SMW102={e['w102']}` 说法不一致",
                    "`SB_Err` 是**错误字节**（有错/没错），`SMW102` 是**报警字**"
                    "（错在哪个通道、什么类型）。正常情况下两者要么都没数、"
                    "要么都有数——一个有数一个没数，多半是**只抄了一个**，"
                    "或者其中一个抄的是别的槽位的值")

        # ---- DR9 定位建议
        advice = []
        if e["b1"] == 1 or e["b2"] == 1:
            advice.append("先算点数（`power_budget.py` / `g2_io_capacity_check.py`）")
        if e["w98"] and e["w98"] > 0:
            advice.append(f"`SMW98={e['w98']}` 是**累计次数**，说明扩展总线上出过"
                          f" {e['w98']} 次奇偶校验错——查背板接触、EM 供电、"
                          f"总线电缆走向与变频器干扰，不是查组态")
        if e["w100"] and e["w100"] > 0:
            advice.append(f"`SMW100={e['w100']}` 是 CPU 报警字，"
                          f"用 `hw_diag_check.py alarm {e['w100']}` 拆位")
        if e["sb_err"] and e["sb_err"] > 0:
            advice.append(f"信号板错误字节 `SB_Err={e['sb_err']}`：先确认板子在位"
                          f"（`SB_ID` 非 0）再看板子类型对不对")
        if e["w102"] and e["w102"] > 0:
            advice.append(f"`SMW102={e['w102']}` 是信号板报警字，"
                          f"用 `hw_diag_check.py alarm {e['w102']}` 拆位")
        if not advice:
            advice.append("三层读数都干净：全局位没报错、总线计数为 0、"
                          "CPU 与信号板报警字为 0")
        add("DR9", "INFO",
            f"{tag}：先看哪一层",
            "\n".join(f"  · {a}" for a in advice))

    # ---- DR10 汇总
    rows = []
    for e in entries:
        if e["bad"]:
            rows.append(f"  {_pad(e['name'], 12)}→ 认不出，未计入")
            continue
        flags = []
        flags.append("SM5.0=1" if e["b0"] == 1 else "SM5.0=0" if e["b0"] == 0 else "SM5.0=—")
        flags.append(f"SMW98={e['w98']}" if e["w98"] is not None else "SMW98=—")
        flags.append(f"SMW100={e['w100']}" if e["w100"] is not None else "SMW100=—")
        if e["sb_id"] is not None:
            flags.append(f"SB_ID={e['sb_id']}")
        mine = [f for f in findings
                if f["msg"].startswith(f"第 {e['line']} 行")]
        ne = sum(1 for f in mine if f["severity"] == "ERROR")
        nw = sum(1 for f in mine if f["severity"] == "WARN")
        sev = "干净"
        if ne or nw:
            sev = " / ".join(x for x in (
                f"ERROR {ne} 条" if ne else "", f"WARN {nw} 条" if nw else "") if x)
        rows.append(f"  {_pad(e['name'], 12)}→ {'，'.join(flags)}（{sev}）")
    if rows:
        add("DR10", "INFO",
            f"共 {len(entries)} 台",
            "每台的三个关键读数：\n" + "\n".join(rows))

    # 盲区
    for e in entries:
        if e["bad"]:
            continue
        tag = f"第 {e['line']} 行「{e['name']}」"
        if e["b0"] is None:
            blind.append(f"{tag}：没填 `SM5.0`——判不了 DR4（全局位与局部读数对不对得上）")
        if e["w98"] is None:
            blind.append(f"{tag}：没填 `SMW98`——判不了总线这一层有没有出过错")
        if e["sb_addr_given"] is False and e["fw"]:
            # 地址没填就按固件推，不盲；只在固件也认不出时才算盲（已进 bad）
            pass

    return findings, blind


# ---------------------------------------------------------------- 渲染
def render_map() -> str:
    L = ["诊断寄存器三层速查（离线）", "=" * 56, ""]
    L.append("  **三层不是一回事**：位 / 计数器 / 报警字，混着读必然读错。")
    for layer, items in LAYERS.items():
        L.append("")
        L.append(f"【{layer}】")
        for addr, what, kind, fw in items:
            L.append(f"  {_pad(addr, 8)}{_pad(kind, 7)}{_pad(fw, 7)}{what}")

    L += ["", "一、I/O 全局位（三个位）"]
    L.append("  `SM5.0` 存在任何 I/O 错误时置 1")
    L.append("  `SM5.1` 过多的**数字量** I/O 点连到总线")
    L.append("  `SM5.2` 过多的**模拟量** I/O 点连到总线")
    L.append("    SM5.1 / SM5.2 置位是**点数超了**，不是模块坏了——先算点数")

    L += ["", "二、I/O 总线：SMW98 是次数，不是位"]
    L.append("  官方原话：「每次检测到扩展 I/O 总线发生奇偶校验错误时，该字的值将加 1。")
    L.append("  上电和用户写入零时，该字将清零」")
    L.append("    读到 7 = **一共错了 7 次**，不是「错 7 次里的第 1 次」")
    L.append("    读到 0 不代表没出过问题——**上电就清零**")
    L.append("    它指向的是物理层：背板接触、EM 供电、总线电缆走向、变频器干扰")

    L += ["", "三、CPU 与信号板：都是报警字（位域）"]
    L.append("  `SMW100` CPU 诊断报警代码；`SMW102` 信号板诊断报警代码")
    L.append("  与 `SMW104~SMW114`（各扩展模块）**同一套格式**：")
    L.append("    bit15 方向 / bit14 范围 / bit13~8 通道号 / bit7~0 报警码")
    L.append("  拆位用 `hw_diag_check.py alarm 16#4007`，别当整数念")

    L += ["", "四、信号板的地址跨代搬过家"]
    L.append("  V2：`SMB28` 信号板 ID、`SMB29` 信号板错误、`SMW102` 报警字")
    L.append("  V3：`SMB32` 信号板 1 ID、`SMB33` 信号板 1 错误（`SMW102` 仍在）")
    L.append("    同一块物理槽位、两代地址不同——照老手册抄到 V3 工程上，")
    L.append("    读的是另一个位置，而 PLC 不报错、只给你一个 0")

    L += ["", "五、三层怎么配合看"]
    L.append("  `SM5.0=0` 而局部有非零 → 位没刷新或地址抄错行，先核地址")
    L.append("  `SM5.0=1` 而三处局部全 0 → 错误在**扩展模块那一层**，转 `hw_diag_check.py`")
    L.append("  `SB_ID=0` 却有 `SB_Err` 或 `SMW102` → 没有板子，只能是表抄错行")
    L.append("  `SB_Err` 与 `SMW102` 一个有数一个没数 → 只抄了一个，或抄错槽位")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [ln.rstrip().replace("**", "") for ln in L]
    return "\n".join(ln.rstrip() for ln in L)


def render_codes() -> str:
    L = ["诊断寄存器检查码（DR 系列，共 11 条）", "=" * 56, ""]
    for c in CHECK_CODES:
        sev, title = CODE_TITLE[c]
        L.append(f"  {_pad(c, 6)}{_pad(sev, 7)}{title}")
    L.append("")
    L.append("  退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("          2 没查出问题但有盲区（**不是通过**）/ 3 输入错")
    return "\n".join(ln.rstrip() for ln in L)


_DEMO_ROWS = [
    # 名称, 固件, SM5.0, SM5.1, SM5.2, SMW98, SMW100, SB_ID地址, SB_ID, SB_Err, SMW102, 误读
    ["S1", "V2.8", "0", "0", "0", "0", "0", "SMB28", "1", "0", "0", ""],
    ["S2", "V2.8", "0", "0", "0", "7", "0", "SMB28", "1", "0", "0", ""],
    ["S3", "V3.0", "0", "0", "0", "0", "0", "SMB32", "1", "0", "0", ""],
    ["S4", "V2.8", "1", "1", "0", "0", "0", "SMB28", "1", "0", "0", ""],
    ["S5", "V2.8", "1", "0", "0", "0", "0", "SMB28", "1", "0", "0", ""],
    ["S6", "V2.8", "1", "0", "0", "0", "0", "SMB28", "0", "16#19", "0", ""],
    ["S7", "V2.8", "0", "0", "0", "0", "0", "SMB28", "1", "16#02", "0", ""],
    ["S8", "V2.8", "1", "0", "0", "3", "16#4007", "SMB28", "1", "0", "0", ""],
    ["S9", "V2.8", "1", "0", "0", "0", "0", "SMB28", "1", "0", "0", "SMW98当位"],
    ["S10", "V3.0", "1", "0", "0", "0", "16#4007", "SMB28", "1", "0", "0",
     "SMW100当计数;SMW102当计数"],
    ["S11", "V2.8", "1", "0", "0", "0", "0", "", "1", "0", "0", ""],
    ["S12", "V2.8", "0", "0", "0", "0", "0", "SMB32", "1", "0", "0", ""],
    ["S13", "V9.9", "0", "0", "0", "0", "0", "", "1", "0", "0", ""],
]
for _r in _DEMO_ROWS:
    assert len(_r) == 12, _r

DEMO = HEADER + "\n" + "\n".join(",".join(r) for r in _DEMO_ROWS) + "\n"


def _emit(L, f, first: bool) -> None:
    L.append(f"  {_pad(f['code'], 6)}{_pad(f['severity'], 7)}{f['msg']}")
    for ln in f["hint"].split("\n"):
        if ln.startswith("  "):
            L.append(f"    {ln}")
        else:
            L.append(f"        → {ln}")


def render_check(findings, blind) -> str:
    L = ["诊断寄存器核对", "=" * 56, ""]
    errs = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    infos = [f for f in findings if f["severity"] == "INFO"]
    if errs:
        L.append(f"  查出 {len(errs)} 条：")
        for f in errs:
            _emit(L, f, True)
        L.append("")
    else:
        L.append("  没有查出问题。")
        L.append("")
    for f in infos:
        _emit(L, f, False)
    L.append("")
    if blind:
        L.append(f"  这次没条件查的 {len(blind)} 处：")
        for b in blind:
            L.append(f"    · {b}")
        L.append("")
    L.append("边界（永远成立，不算盲区）：")
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(ln.rstrip() for ln in L)


def render_calc(e) -> str:
    L = ["单台快速判定", "=" * 56, ""]
    findings, blind = judge([e])
    errs = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    if not errs:
        L.append("  这一台没查出问题。")
    for f in errs:
        _emit(L, f, True)
    infos = [f for f in findings if f["severity"] == "INFO"]
    for f in infos:
        _emit(L, f, False)
    if blind:
        L.append("")
        L.append("  这次没条件查的：")
        for b in blind:
            L.append(f"    · {b}")
    return "\n".join(ln.rstrip() for ln in L)


# ---------------------------------------------------------------- 读表
def load_rows(text: str):
    text = text.lstrip("\ufeff")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in first:
            delim = cand
            break
    rdr = csv.DictReader(io.StringIO(text), delimiter=delim)
    rows = []
    for i, r in enumerate(rdr, 2):
        rows.append((i, {(k or "").strip(): (v or "") for k, v in r.items()}))
    return rows


def run_check(path: str):
    p = Path(path)
    if not p.exists():
        return 3, f"找不到文件：{path}"
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gbk", errors="replace")
    rows = load_rows(text)
    if not rows:
        return 3, "表是空的"
    head = set(rows[0][1].keys())
    need = {h.strip() for h in HEADER.split(",")}
    miss = need - head
    if miss:
        return 3, ("表头缺列：" + "、".join(sorted(miss)) +
                   "\n需要的列是：" + HEADER)
    entries = [build_entry(r, i) for i, r in rows]
    findings, blind = judge(entries)
    return None, (findings, blind, entries)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 诊断寄存器三层判读（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="三层诊断地址速查")
    sub.add_parser("codes", help="列出 DR0~DR10")
    sub.add_parser("demo", help="输出一份故意留错的读数表 CSV")

    pc = sub.add_parser("calc", help="单台快速判定")
    pc.add_argument("--fw", default="", help="固件：V2.7 / V2.8 / V3.0")
    pc.add_argument("--sm50", default="", help="SM5.0：0/1")
    pc.add_argument("--sm51", default="", help="SM5.1：0/1")
    pc.add_argument("--sm52", default="", help="SM5.2：0/1")
    pc.add_argument("--smw98", default="", help="SMW98（次数）")
    pc.add_argument("--smw100", default="", help="SMW100（报警字）")
    pc.add_argument("--sb-addr", default="", help="SB_ID 地址：SMB28 / SMB32")
    pc.add_argument("--sb-id", default="", help="SB_ID")
    pc.add_argument("--sb-err", default="", help="SB_Err")
    pc.add_argument("--smw102", default="", help="SMW102（报警字）")
    pc.add_argument("--misread", default="", help="误读，分号分隔")
    pc.add_argument("--json", action="store_true")

    pk = sub.add_parser("check", help="核对读数表 CSV")
    pk.add_argument("file", help="诊断寄存器表 CSV（寄存器、位、含义）")
    pk.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "map":
        print(render_map())
        return 0
    if a.cmd == "codes":
        print(render_codes())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if a.cmd == "calc":
        row = {"名称": "calc", "固件": a.fw, "SM5.0": a.sm50,
               "SM5.1": a.sm51, "SM5.2": a.sm52, "SMW98": a.smw98,
               "SMW100": a.smw100, "SB_ID地址": a.sb_addr, "SB_ID": a.sb_id,
               "SB_Err": a.sb_err, "SMW102": a.smw102, "误读": a.misread}
        e = build_entry(row, 1)
        findings, blind = judge([e])
        if a.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render_calc(e))
        if any(f["severity"] in ("ERROR", "WARN") for f in findings):
            return 1
        return 2 if blind else 0

    if a.cmd == "check":
        rc, res = run_check(a.file)
        if rc is not None:
            print(res, file=sys.stderr)
            return rc
        findings, blind, entries = res
        if a.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render_check(findings, blind))
        if any(f["severity"] in ("ERROR", "WARN") for f in findings):
            return 1
        return 2 if blind else 0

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
