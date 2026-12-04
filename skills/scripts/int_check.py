#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""int_check.py — 中断事件号与中断程序核对（纯离线）。

为什么值得单做一个：包内已经有三个工具各自管一段事件号——
`pto_check` 管 19/20/34、`timer_check` 管 21/22、`hsc_check` 管 12/13/16-18/27/28/32，
但**没有任何一处把它们并成一张能查的总账**。而现场关于中断的问题，恰恰是「号记错了」：

  「我挂 34 号，以为是 HSC4 的外部复位，结果一动就进中断」
  「同一个事件挂了两个程序，只有一个在跑」
  「ATCH 写了，中断从来不进」
  「定时中断 0 想设 500 ms，怎么设都只有 255」
  「CR40 上挂 35 号，编译就报错」

**34 号那条是跨代陷阱**：经典 S7-200 的 34 是「HSC4 外部复位」，
而 **S7-200 SMART 的 34 是 PLS2（脉冲计数完成）**。同号不同义，从 200 移植过来的
程序照抄事件号，行为完全不对且不报错。

官方给的硬数字：

  | 项 | 官方值 |
  |---|---|
  | 中断源总数 | **最多 38 个**（其中 **9 个预留**） |
  | 三大类与优先级 | 通信 > I/O > 时基（由高到低） |
  | 中断例程编号 | **0 ~ 127** |
  | EVNT 可用范围（CR40） | **0-13、16-18、21-23、27、28、32** |
  | EVNT 可用范围（标准型） | **0-13、16-18、21-28、32、35-38** |
  | 信号板输入事件 | **35/36 = 输入 0 上升/下降沿，37/38 = 输入 1 上升/下降沿**，CR40 **不支持** |
  | 定时中断 0/1 | 事件 **10 / 11**，周期寄存器 **SMB34 / SMB35**（字节，1~255 ms） |

它查这些（E 系列）：
  E0   事件号 / 中断程序号 / 型号认不出
  E1   事件号超过 38（不存在）
  E2   事件号不在该 CPU 的官方 EVNT 范围里
  E3   事件号在官方对照表里但 SMART 不支持（14/15/29/30/31/33）
  E4   归属写错（这个号属于别的资源）
  E5   中断程序号超出 0~127
  E6   同一个事件号被多个中断程序连接
  E7   有 ATCH 却没有全局允许中断（ENI）
  E8   定时中断周期超出 1~255 ms
  E9   定时中断的周期寄存器配错（10→SMB34、11→SMB35）
  E10  CR40 用了信号板事件（35-38）
  E11  同一个事件既 ATCH 又 DTCH（等于没连）

用法：
  python int_check.py demo
  python int_check.py map
  python int_check.py event 34          # 查单个事件号
  python int_check.py event 26
  python int_check.py check 中断表.csv [--json]

CSV 列（一行一个 ATCH，表头可用中文别名，顺序随意，缺列即不判）：
  name / 位置        选填：主程序 网络 5
  event / 事件号     必填：19
  int / 中断程序号   选填：INT0 / 0
  owner / 归属       选填：PLS0 / HSC2 / T32（写了就核对）
  cpu / 型号         选填：ST40 / CR40
  fw / 固件          选填：V2.5
  period / 周期      选填：100（定时中断，ms）
  reg / 周期寄存器   选填：SMB34
  eni / 全局允许中断 选填：是 / 否
  dtch / 已分离      选填：是 / 否

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。中断源总数、INT 编号范围、EVNT 范围、信号板事件、
定时中断的两套寄存器都是官方给的。**但有 14 个事件号本包没有取得官方逐号页面**
（0-7 的 I/O 中断具体是哪一位哪个沿），**不猜，只标盲区**；
另外**官方中断页的 EVNT 范围里没有 19/20/34，而官方 PLS 页明确说这三个是 PLS 的**
——两页不一致，本包按「19/20/34 已知存在、不因 EVNT 范围而判错」处理，并把这条
不一致记进盲区。实际中断能否触发、有没有重入，离线看不到。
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

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

MAX_EVENT = 38                  # 官方：最多 38 个中断源（9 个预留）
MAX_INT = 127                   # 官方：中断例程编号 0~127
RESERVED = 9                    # 官方：9 个预留

# 官方表 2：EVNT 的有效操作数范围（按 CPU）
EVNT_RANGE = {
    "cr40": [(0, 13), (16, 18), (21, 23), (27, 28), (32, 32)],
    "std": [(0, 13), (16, 18), (21, 28), (32, 32), (35, 38)],
}
CPU_CR40 = {"CR40"}
CPU_STD = {"SR20", "SR40", "ST40", "SR60", "ST60", "ST30", "ST20", "SR30"}

# 已验证归属：(归属资源, 动作, 依据分级, 备注)
EVENT_OWNER = {
    10: ("定时中断 0", "周期到", "official", "周期寄存器 SMB34"),
    11: ("定时中断 1", "周期到", "inferred", "周期寄存器 SMB35"),
    12: ("HSC0", "当前值=预置值", "official", ""),
    13: ("HSC1", "当前值=预置值", "official", ""),
    16: ("HSC2", "当前值=预置值", "official", ""),
    17: ("HSC2", "方向改变", "official", ""),
    18: ("HSC2", "外部复位", "official", ""),
    19: ("PLS0", "脉冲计数完成", "official", ""),
    20: ("PLS1", "脉冲计数完成", "official", ""),
    21: ("T32", "定时中断", "official", "时间 1~32767 ms"),
    22: ("T96", "定时中断", "official", "时间 1~32767 ms"),
    27: ("HSC0", "方向改变", "official", ""),
    28: ("HSC0", "外部复位", "official", ""),
    32: ("HSC3", "当前值=预置值", "official", ""),
    # 自由口通信（v5.36.0 核实）：SMART 的 RCV 页与例程页给了 9 / 23 / 24；
    # 8 / 25 / 26 只在 S7-200 自由口专文的文字里给全，SMART 未取得同样明确的文字 → inferred
    8: ("端口 0 字符接收", "每收到一个字符", "inferred", "字符暂存 SMB2、校验状态 SM3.0"),
    9: ("端口 0 发送完成", "XMT 发完", "official", "发送空闲时 SM4.5 = 1"),
    23: ("端口 0 接收完成", "RCV 结束", "official", ""),
    24: ("端口 1 接收完成", "RCV 结束", "official", ""),
    25: ("端口 1 字符接收", "每收到一个字符", "inferred", "与端口 0 共用 SMB2 / SM3"),
    26: ("端口 1 发送完成", "XMT 发完", "inferred", "发送空闲时 SM4.6 = 1"),
    34: ("PLS2", "脉冲计数完成", "official", "**经典 S7-200 的 34 是 HSC4 外部复位**"),
    35: ("信号板输入 0", "上升沿", "official", "CR40 不支持"),
    36: ("信号板输入 0", "下降沿", "official", "CR40 不支持"),
    37: ("信号板输入 1", "上升沿", "official", "CR40 不支持"),
    38: ("信号板输入 1", "下降沿", "official", "CR40 不支持"),
}

# 官方对照表里有、但 SMART 不支持（hsc_check 的 EVENT_DEAD，v5.26.0 核实）
EVENT_DEAD = {
    14: "HSC1 方向改变",
    15: "HSC1 外部复位",
    29: "HSC4 当前值=预置值",
    30: "HSC4 方向改变",
    31: "HSC4 外部复位",
    33: "HSC5 当前值=预置值",
}

# 在官方 EVNT 范围里、但本包没取得逐号归属
# v5.32.0 时是 14 个（0-9 与 23-26）。v5.36.0 核实自由口通信后，
# 8 / 9 / 23 / 24 / 25 / 26 六个号都有归属了，只剩 0-7 这 8 个 I/O 中断。
EVENT_UNKNOWN = set(range(0, 8))
N_UNKNOWN = len(EVENT_UNKNOWN)          # 8

# 本工具会报出的全部代码（回归测试用它跟文档表对齐，并做覆盖检查）
CHECK_CODES = ("E0", "E1", "E2", "E3", "E4", "E5",
               "E6", "E7", "E8", "E9", "E10", "E11")

TIMER_INT_REG = {10: "SMB34", 11: "SMB35"}
SMB_PERIOD_MAX = 255            # SMB34/SMB35 是字节

COL_ALIAS = {
    "name": ("name", "位置", "名称", "说明", "程序位置"),
    "event": ("event", "事件号", "中断事件", "事件", "evnt"),
    "int": ("int", "中断程序号", "中断程序", "中断例程", "中断号"),
    "owner": ("owner", "归属", "资源", "归属资源"),
    "cpu": ("cpu", "型号", "cpu型号", "plc型号"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "period": ("period", "周期", "定时周期", "周期ms"),
    "reg": ("reg", "周期寄存器", "寄存器"),
    "eni": ("eni", "全局允许中断", "允许中断", "eni"),
    "dtch": ("dtch", "已分离", "分离", "dtch"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).replace(",", "")
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_event(v) -> int | None:
    """认 19 / EV19 / 事件19 / 19号。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(?:EV|EVNT|事件|EVENT)?(\d{1,3})号?", s)
    if not m:
        return None
    return int(m.group(1))


def parse_int_no(v) -> int | None:
    """认 INT0 / int0 / 0 / 中断0。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(?:INT|中断|INT_)?(\d{1,3})", s)
    if not m:
        return None
    return int(m.group(1))


# 紧凑型的 s 有两层意思，别当噪声处理：
#   只有带 s 才是型号 → CR20 / CR30
#   带 s 与不带 s 是两台不同机器 → CR40 / CR40s、CR60 / CR60s
# 官方《通过软件更新固件》materialaggregation_134（2026-01-04）逐字：
#   「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、CPU CR40s 和 CPU CR60s，
#     V2.3 版本不适用于 CR40 和 CR 60 CPU」
#   「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」
CR_S_ONLY = ("CR20", "CR30")


def parse_cpu(v) -> str | None:
    """型号写法全包统一：`(ST|SR|CR)` + 两位数字，紧凑型另带可选 s。

    紧凑型是**六个**型号，s 在两组上的意义不一样（官方《通过软件更新固件》
    materialaggregation_134 逐字：「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、
    CPU CR40s 和 CPU CR60s，V2.3 版本不适用于 CR40 和 CR 60 CPU」；
    「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」）：

    - `CR20s` / `CR30s`：**s 是名字的一部分**，`CR20` / `CR30` 不是型号。
    - `CR40` / `CR40s`、`CR60` / `CR60s`：**两台不同的机器**。CR40/CR60 有
      卡槽、固件只到 V2.2；CR40s/CR60s 没有卡槽，只能软件 + RS485。差一个 s，
      更新方式正好相反——所以 s 不能归一掉，也不能当成噪声吞掉。
    - `ST` / `SR` 不带 s，`ST40s` / `SR24s` 不是型号。

    以前这里两种错法都出现过：吞掉 s（`CR40s` 被当成 `CR40` 给答案）和
    一律要求带 s（`CR40s` 被判「认不出」）。两种都是拿命名当噪声。
    """
    s = _s(v).upper().replace(" ", "").replace("-", "")
    if not s:
        return None
    m = re.fullmatch(r"(ST|SR|CR)(\d{2})(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in CR_S_ONLY and not suf:
            return None          # CR20 / CR30 不是型号
        return key + ("s" if suf else "")
    if suf:
        return None              # ST40s / SR24s 不是型号
    return key

def parse_yes(v) -> bool | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "1", "true", "要", "√", "对"):
        return True
    if s in ("否", "n", "no", "0", "false", "不", "×", "错"):
        return False
    return None


def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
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
    if "event" not in mapping.values():
        return [], ("表头里至少要有「事件号」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "name": _s(g.get("name")),
            "event": parse_event(g.get("event")),
            "event_raw": _s(g.get("event")),
            "int": parse_int_no(g.get("int")),
            "int_raw": _s(g.get("int")),
            "owner": _s(g.get("owner")),
            "cpu": parse_cpu(g.get("cpu")),
            "cpu_raw": _s(g.get("cpu")),
            "fw": _s(g.get("fw")),
            "period": parse_int(g.get("period")),
            "reg": _s(g.get("reg")).upper().replace(" ", ""),
            "eni": parse_yes(g.get("eni")),
            "dtch": parse_yes(g.get("dtch")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 判定
def in_range(ev: int, cpu: str | None) -> bool | None:
    """事件号是否在该 CPU 的官方 EVNT 范围里。

    官方表 2 只给了**两列**：标准型与 CR40。所以只有这两类能判——
    型号不在两列里就是判不了，返回 None，由调用方记盲区。
    以前这里是「不是 CR40 就当标准型」，于是 ST32 / SR24 / CR60 这些表里
    从没列过的型号也拿到了标准型的范围：答得又具体又错，而且一句提示都没有。
    """
    if cpu is None:
        return None
    if cpu in CPU_CR40:
        key = "cr40"
    elif cpu in CPU_STD:
        key = "std"
    else:
        return None
    for lo, hi in EVNT_RANGE[key]:
        if lo <= ev <= hi:
            return True
    return False


def is_cr40(cpu: str | None) -> bool:
    return cpu in CPU_CR40


def owner_of(ev: int) -> tuple[str, str, str, str] | None:
    return EVENT_OWNER.get(ev)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    eni_on = any(r["eni"] is True for r in rows)
    unknown_hit: set[int] = set()
    unknown_range: set[str] = set()   # 型号不在「标准型 / CR40」两列里的

    pls_outside: list[str] = []      # 用了 19/20/34 的行（官方中断页范围里没列）

    def add(code, sev, subject, msg, action=""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    for r in rows:
        subj = r["name"] or f"第 {r['line']} 行"

        # ---- E0 认不出 ----
        bad = []
        if r["event"] is None:
            bad.append(f"事件号「{r['event_raw']}」")
        if r["int_raw"] and r["int"] is None:
            bad.append(f"中断程序号「{r['int_raw']}」")
        if r["cpu_raw"] and r["cpu"] is None:
            bad.append(f"型号「{r['cpu_raw']}」")
        if bad:
            add("E0", "ERROR", subj, "认不出：" + "、".join(bad),
                "事件号写 19 这种；中断程序号写 INT0 或 0；型号写 ST40 / CR40 这种")
            continue

        ev = r["event"]

        # ---- E1 超出总数 ----
        if ev > MAX_EVENT:
            add("E1", "ERROR", subj, f"事件号 {ev} 不存在",
                f"官方：S7-200 SMART **最多 38 个中断源**（其中 {RESERVED} 个预留），"
                f"事件号只到 **{MAX_EVENT}**。{ev} 不是合法的 EVNT 操作数")
            continue

        # ---- E3 官方表里有但 SMART 不支持 ----
        if ev in EVENT_DEAD:
            add("E3", "ERROR", subj,
                f"事件号 {ev}（{EVENT_DEAD[ev]}）在官方对照表里，但 **SMART 不支持**",
                "这是从经典 S7-200 的表照抄来的号。SMART 的 HSC 事件号是**重排过**的，"
                "不是经典那套 16-18 / 23-25 / 26-28 / 29-31。"
                "写进去要么编译不过，要么永远不触发。用 `int_check.py map` 查可用号")
            continue

        # ---- E10 CR40 用信号板事件 ----
        # 必须排在 E2 前面：CR40 的 EVNT 范围本来就不含 35-38，先判 E2 会把这一行
        # 吃掉，E10 永远不触发（v5.32.0 第一版就是这么错的）。E10 更具体，先报。
        if is_cr40(r["cpu"]) and 35 <= ev <= 38:
            got = EVENT_OWNER.get(ev)
            what = f"（{got[0]} 的{got[1]}）" if got else ""
            add("E10", "ERROR", subj,
                f"CR40 不支持信号板事件 {ev}{what}",
                "官方表 1 的 CR40 那一列，35/36/37/38 全是 **N**——"
                "紧凑型 CR40 没有信号板插槽，也就没有信号板输入中断。"
                "要信号板输入沿中断，得换 SR/ST 系列")
            continue

        # ---- E2 不在该 CPU 的 EVNT 范围 ----
        ok = in_range(ev, r["cpu"])
        if ok is None and r["cpu"]:
            # 表 2 只有「标准型」与「CR40」两列。别的型号（ST32 / SR24 / CR60 /
            # CR20s…）没读过对应列，就不判——但必须说出来，否则用户会以为查过了。
            unknown_range.add(r["cpu"])
        if ok is False:
            # 19/20/34 是已知的 PLS 事件，官方中断页的 EVNT 范围里却没列
            # ——两页不一致，不判错，记盲区
            if ev in (19, 20, 34):
                pls_outside.append(f"{subj}（{ev} 号）")
            else:
                limit = ("CR40：0-13、16-18、21-23、27、28、32"
                         if is_cr40(r["cpu"])
                         else "标准型：0-13、16-18、21-28、32、35-38")
                add("E2", "ERROR", subj,
                    f"事件号 {ev} 不在 {r['cpu']} 的官方 EVNT 范围里",
                    f"官方表 2 给的范围是 {limit}。范围外的号 ATCH 不上，"
                    "中断永远不进")
                continue

        # ---- E5 中断程序号 ----
        if r["int"] is not None and not (0 <= r["int"] <= MAX_INT):
            add("E5", "ERROR", subj,
                f"中断程序号 INT{r['int']} 超出 0~{MAX_INT}",
                f"官方表 2：中断例程编号是**常数 0 到 {MAX_INT}**，"
                "也就是最多 128 个中断程序")

        # ---- E4 归属写错 ----
        if r["owner"]:
            got = owner_of(ev)
            if got is not None:
                real = got[0]
                if not _owner_match(r["owner"], real):
                    # 句子用列表拼，避免「非 34 号时末尾只剩一个孤零零的句号」
                    parts = [f"官方：事件号 {ev} 是 **{real}** 的「{got[1]}」"]
                    if ev == 34:
                        parts.append("**这一条是跨代陷阱**：经典 S7-200 的 34 是"
                                     "「HSC4 外部复位」，SMART 的 34 是 PLS2。"
                                     "从 200 移植过来的程序照抄号，"
                                     "行为完全不对且不报错")
                    if ev in (19, 20, 34):
                        parts.append("PLS 的完成中断要判「脉冲发完了」，"
                                     "号记错时会去等一个永远不来（或提前来）的事件")
                    parts.append(f"归属列按 **{real}** 记")
                    add("E4", "ERROR", subj,
                        f"归属写 {r['owner']}，事件号 {ev} 实际属于 {real}"
                        f"（{got[1]}）", "。".join(parts) + "。")
            else:
                unknown_hit.add(ev)

        # ---- E8 / E9 定时中断周期 ----
        if ev in TIMER_INT_REG:
            want_reg = TIMER_INT_REG[ev]
            if r["reg"] and r["reg"] != want_reg:
                add("E9", "ERROR", subj,
                    f"事件 {ev} 的周期寄存器是 {want_reg}，表里写 {r['reg']}",
                    "官方例程：**定时中断 0 → 事件 10 → SMB34**，"
                    "**定时中断 1 → 事件 11 → SMB35**。写错寄存器等于周期根本没设，"
                    "中断会按上一次的值（或 0）跑")
            if r["period"] is not None:
                if r["period"] < 1 or r["period"] > SMB_PERIOD_MAX:
                    add("E8", "ERROR", subj,
                        f"定时中断周期 {r['period']} ms 超出 1~{SMB_PERIOD_MAX}",
                        f"{want_reg} 是**一个字节**，所以只能 1~{SMB_PERIOD_MAX} ms。"
                        "想更长的周期：用 T32/T96 的定时中断（事件 21/22，"
                        "1~32767 ms），或者在里面数次数")

        # ---- E11 既 ATCH 又 DTCH ----
        if r["dtch"] is True:
            add("E11", "WARN", subj,
                f"事件 {ev} 这一行既 ATCH 又 DTCH（已分离）",
                "官方：DTCH 是「将中断事件号与中断服务程序之间的关联切断，"
                "**并禁止该中断事件**」。同一处先连后断，等于没连——"
                "如果本意是「运行中才断开」，应该用条件调用 DTCH，"
                "而不是把两件事写在一起")

    # ---- E6 同一事件多个中断程序 ----
    by_event: dict[int, list[dict]] = {}
    for r in rows:
        if r["event"] is not None and r["int"] is not None:
            by_event.setdefault(r["event"], []).append(r)
    for ev, rs in by_event.items():
        ints = {r["int"] for r in rs}
        if len(ints) > 1:
            parts = []
            for r in rs:
                where = r["name"] or f"第 {r['line']} 行"
                parts.append(f"INT{r['int']}（{where}）")
            names = "、".join(parts)
            add("E6", "ERROR", f"事件 {ev}",
                f"同一个事件 {ev} 被连接到 {len(ints)} 个中断程序：{names}",
                "官方把 ATCH 定义成「连接某中断事件**所要调用的程序段**」——"
                "**一个中断事件只能连接一个中断服务程序**。后一次 ATCH 会覆盖前一次，"
                "现场表现是「只写了两个程序，只有一个在跑」，"
                "而且**没有任何报错**。做法：一个事件只连一个程序，"
                "需要两个动作就在那个程序里依次做。"
                "反过来**是允许的**：多个中断事件可以连接同一个中断服务程序"
                "（官方原文），这种情况本工具不报")

    # ---- E7 有 ATCH 没有 ENI ----
    if rows and not eni_on and any(r["eni"] is not None for r in rows):
        add("E7", "ERROR", "全局中断",
            "表里所有行都标了「全局允许中断 = 否」",
            "官方：**ENI 是全局允许中断，DISI 是全局禁止中断**。ATCH 只是把事件"
            "连到程序上，**没有 ENI 就一个中断都不会执行**——这是「ATCH 写了、"
            "中断从来不进」最常见的原因。做法：初始化里 ATCH 之后调一次 ENI")

    # ---- 盲区（只放「这一张表特有的」没查到的东西） ----
    if unknown_hit:
        nums = "、".join(str(n) for n in sorted(unknown_hit))
        blind.append(f"事件号 {nums} 在官方 EVNT 范围里，但本包没有取得逐号归属页面，"
                     "归属未核对")
    if pls_outside:
        blind.append("、".join(pls_outside) + " 用的是 PLS 的 19/20/34 号，"
                     "**官方中断页的 EVNT 范围里没有列这三个号**，而官方 PLS 页明确"
                     "说它们是 PLS 的——两页不一致，本包**不判**（按已知存在处理）")
    if unknown_range:
        blind.append("、".join(sorted(unknown_range)) + " 的官方 EVNT 范围本包没读到"
                     "（表 2 只给了标准型与 CR40 两列），E2 对这几个型号不判——"
                     "别把标准型的范围套上去")
    if not any(r["cpu"] for r in rows):
        blind.append("没给 CPU 型号，E2（EVNT 范围）与 E10（CR40 不支持信号板）未判")
    if not any(r["eni"] is not None for r in rows):
        blind.append("没有「全局允许中断」列，E7（ATCH 了但没 ENI）未判")

    return findings, blind


def _owner_match(given: str, real: str) -> bool:
    """归属列的写法很自由，做归一化比较。"""
    g = given.upper().replace(" ", "").replace("_", "").replace("-", "")
    r = real.upper().replace(" ", "").replace("_", "").replace("-", "")
    if g == r:
        return True
    # HSC2 / 高速计数器2 / hsc2
    m1 = re.fullmatch(r"(?:HSC|高速计数器)(\d)", g)
    m2 = re.fullmatch(r"(?:HSC|高速计数器)(\d)", r)
    if m1 and m2:
        return m1.group(1) == m2.group(1)
    # 定时中断0 / 定时中断 0
    m1 = re.fullmatch(r"(?:定时中断|TIMERINT)(\d)", g)
    m2 = re.fullmatch(r"(?:定时中断|TIMERINT)(\d)", r)
    if m1 and m2:
        return m1.group(1) == m2.group(1)
    # 信号板输入0
    m1 = re.fullmatch(r"(?:信号板输入|信号板|SB)(\d)", g)
    m2 = re.fullmatch(r"(?:信号板输入|信号板|SB)(\d)", r)
    if m1 and m2:
        return m1.group(1) == m2.group(1)
    return False


# 永远成立、但**不算盲区**的边界说明
# 判据：换个表也不会变 → 放这里。否则干净表永远退 2，`0` 就形同虚设
# （pto_check / timer_check 各踩过一次，这是第三次）
BOUNDARY = [
    "中断的实际触发、重入、执行时间要在线看，离线只有组态",
    "同一事件号在多个程序块里被 ATCH 的情况，离线只能按表里的行判",
    f"0-7 这 {N_UNKNOWN} 个 I/O 事件号（每号对应哪一位、哪个沿），本包没取得官方页面，"
    "只按范围判、不按归属判（用 `int_check.py map` 看哪些号是已知的）",
    "官方中断页的 EVNT 范围没列 19/20/34，而官方 PLS 页说它们是 PLS 的——"
    "两页不一致，本包按「已知存在」处理、不因范围判错",
]


# ---------------------------------------------------------------- 输出
def fmt_event(ev: int) -> str:
    return f"{ev:>2}"


def event_line(ev: int) -> str:
    """一行描述：号 + 归属 + 依据。★ = 官方逐号页面已核实。"""
    if ev in EVENT_DEAD:
        return f"  {ev:>2}　·　{EVENT_DEAD[ev]}　（**SMART 不支持**）"
    got = EVENT_OWNER.get(ev)
    if got:
        owner, kind, basis, note = got
        tail = f"　{note}" if note else ""
        mark = "★" if basis == "official" else "·"
        extra = "" if basis == "official" else f"　[{basis}]"
        return f"  {ev:>2}　{mark}　{owner}　{kind}{extra}{tail}"
    if ev in EVENT_UNKNOWN:
        return f"  {ev:>2}　·　（本包未取得逐号归属）"
    return f"  {ev:>2}　·　（未知）"


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    n_bad = sum(1 for f in findings if f["severity"] in ("ERROR", "WARN"))
    n_info = len(findings) - n_bad
    head = f"{len(rows)} 条 ATCH；" + (f"{n_bad} 条问题" if n_bad
                                       else "没有 ERROR / WARN")
    if n_info:
        head += f"，{n_info} 条提示"
    lines = ["中断事件号与中断程序（离线）", "=" * 44, head]

    if rows:
        cells = [("位置", 20, False), ("事件", 5, True), ("归属", 16, False),
                 ("INT", 6, True), ("型号", 7, False), ("周期", 7, True)]
        lines += ["", " ".join(_pad(t, w, rt) for t, w, rt in cells)]
        for r in rows:
            ev = r["event"]
            got = EVENT_OWNER.get(ev) if ev is not None else None
            owner = r["owner"] or (got[0] if got else "—")
            if ev is not None and not r["owner"]:
                # 越界号不该渲染成「未取得归属」——它不是查不到，是不存在
                if ev > MAX_EVENT:
                    owner = "不存在"
                elif ev in EVENT_DEAD:
                    owner = "**不支持**"
                elif got is None:
                    owner = "未取得归属"
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in [
                (r["name"] or f"第 {r['line']} 行", 20, False),
                (fmt_event(ev) if ev is not None else (r["event_raw"] or "—"), 5, True),
                (owner, 16, False),
                (f"INT{r['int']}" if r["int"] is not None else "—", 6, True),
                (r["cpu"] or "—", 7, False),
                (f"{r['period']} ms" if r["period"] is not None else "—", 7, True),
            ]))

    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if BOUNDARY:
        lines += ["", "边界（永远存在，不算盲区）："]
        lines += [f"  · {b}" for b in BOUNDARY]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 中断）：",
              f"  · 最多 **{MAX_EVENT} 个**中断源（其中 **{RESERVED} 个预留**），"
              "三大类：通信 / I/O / 时基，优先级由高到低",
              f"  · 中断例程编号 **0 ~ {MAX_INT}**",
              "  · 事件 10 / 11 = 定时中断 0 / 1，周期寄存器 **SMB34 / SMB35**"
              f"（字节，1~{SMB_PERIOD_MAX} ms）",
              "  · 事件 21 / 22 = T32 / T96 定时中断（1~32767 ms）",
              "  · 事件 19 / 20 / 34 = PLS0 / PLS1 / **PLS2**",
              "  · 事件 35-38 = 信号板输入 0/1 的上升/下降沿，**CR40 不支持**",
              "  · ATCH 连接、DTCH 切断并禁止、ENI 全局允许、DISI 全局禁止（事件仍排队）、"
              "CLR_EVNT 清空队列",
              "  · 查单个号：`int_check.py event 34`；看全表：`int_check.py map`"]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 中断事件号 —— 统一总账", "=" * 52,
             "", "一、官方硬数字", ""]
    for label, val in (
        ("中断源总数", f"最多 **{MAX_EVENT} 个**（其中 {RESERVED} 个预留）"),
        ("三大类与优先级", "通信 > I/O > 时基（由高到低）"),
        ("中断例程编号", f"**0 ~ {MAX_INT}**（最多 128 个中断程序）"),
        ("EVNT 范围（CR40）", "0-13、16-18、21-23、27、28、32"),
        ("EVNT 范围（标准型）", "0-13、16-18、21-28、32、35-38"),
        ("定时中断周期寄存器", "事件 10 → **SMB34**、事件 11 → **SMB35**（字节，1~255 ms）"),
    ):
        lines.append("  " + _pad(label, 20) + val)
    lines += ["", "二、逐号总账（★ = 官方逐号页面已核实）", ""]
    for ev in range(0, MAX_EVENT + 1):
        lines.append(event_line(ev))
    lines += ["",
              "  · **★ 的号**来自官方 PLS 页（19/20/34）、定时器页（21/22）、"
              "中断页（35-38）、定时中断例程（10）",
              "  · **11** 号是定时中断 1，由 10 号类推，标 `inferred`",
              "  · **12/13/16-18/27/28/32** 来自 HSC 页（v5.26.0 核实）",
              "  · **14/15/29-31/33** 在官方对照表里但 **SMART 不支持**——"
              "SMART 的 HSC 事件号是**重排过**的",
              "  · **8 / 9 / 23 / 24 / 25 / 26** 来自自由口通信（v5.36.0 核实）："
              "字符接收 8、发送完成 9（端口 0）、接收完成 23（端口 0）、接收完成 24（端口 1）、"
              "字符接收 25、发送完成 26（端口 1）",
              "  · **0-7**（8 个 I/O 中断）本包**没有取得逐号页面**，只按范围判、不猜归属",
              "",
              "三、34 号是跨代陷阱", "",
              "  | 平台 | 34 号是什么 |",
              "  |---|---|",
              "  | 经典 S7-200 | HSC4 外部复位 |",
              "  | **S7-200 SMART** | **PLS2（脉冲计数完成）** |",
              "",
              "  从 200 移植过来的程序照抄事件号，**行为完全不对且不报错**——"
              "本来等「编码器复位」，结果在「脉冲发完」时进中断。",
              "",
              "四、两套定时中断，别搞混", "",
              "  | | 定时中断 0 / 1 | 定时器中断 |",
              "  |---|---|---|",
              "  | 事件号 | **10 / 11** | **21 / 22**（T32 / T96） |",
              "  | 周期从哪来 | **SMB34 / SMB35** | 定时器的 PT |",
              "  | 周期范围 | **1~255 ms**（字节） | **1~32767 ms** |",
              "",
              "  PID 向导占的就是 **SMB34**（定时中断 0），所以「向导已占用 SMB34，"
              "其它编程不要再用」说的是这一套；和 T32/T96 那套是两回事。",
              "",
              "五、四条指令", "",
              "  · **ATCH**　连接某中断事件所要调用的程序段",
              "  · **DTCH**　切断关联，**并禁止该中断事件**",
              "  · **ENI**　　全局允许中断；**DISI** 全局禁止（但事件仍然排队等候）",
              "  · **CLR_EVNT**　清空中断队列",
              "",
              "六、五个最容易错的", "",
              "  · **ATCH 了但没 ENI**——一个中断都不会执行",
              "  · **一个事件连两个程序**——后连的覆盖先连的，只有一个在跑，且不报错",
              "  · **34 号当成 HSC4 外部复位**——SMART 里是 PLS2",
              "  · **定时中断 0 想设 500 ms**——SMB34 是字节，最大 255",
              "  · **CR40 上挂 35 号信号板中断**——官方表 1 那一列是 N",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_event(arg: str) -> str:
    ev = parse_event(arg)
    lines = ["中断事件号查询", "=" * 44, ""]
    if ev is None:
        return "\n".join(lines + [f"  事件号认不出：{arg}"])
    if ev > MAX_EVENT:
        return "\n".join(lines + [
            f"  {ev}　**不存在**",
            f"  官方：最多 {MAX_EVENT} 个中断源（其中 {RESERVED} 个预留），"
            f"事件号只到 {MAX_EVENT}"])
    if ev in EVENT_DEAD:
        return "\n".join(lines + [
            f"  {ev}　{EVENT_DEAD[ev]}",
            "",
            "  **在官方对照表里，但 S7-200 SMART 不支持。**",
            "  这是从经典 S7-200 的表照抄来的号——SMART 的 HSC 事件号重排过，"
            "不是经典那套 16-18 / 23-25 / 26-28 / 29-31。"])
    got = EVENT_OWNER.get(ev)
    if got:
        owner, kind, basis, note = got
        basis_cn = ("官方页面已核实" if basis == "official"
                    else "由同类事件推断（没拿到官方逐号页）")
        lines += [f"  {ev}　**{owner}**　{kind}", f"  依据：{basis_cn}"]
        if note and ev not in TIMER_INT_REG:      # 10/11 的寄存器下一段单独写
            lines.append(f"  备注：{note}")
        if ev == 34:
            lines += ["", "  **跨代陷阱**：经典 S7-200 的 34 是「HSC4 外部复位」，"
                      "SMART 的 34 是 PLS2。同号不同义。"]
        if ev in TIMER_INT_REG:
            lines += ["", f"  周期寄存器：**{TIMER_INT_REG[ev]}**（字节，1~255 ms）"]
        if 35 <= ev <= 38:
            lines += ["", "  **CR40 不支持**（官方表 1 的 CR40 列是 N）"]
        in_std = is_in_range_std(ev)
        in_cr = is_in_range_cr40(ev)
        lines += ["", f"  官方 EVNT 范围：标准型 {'在' if in_std else '**不在**'}；"
                      f"CR40 {'在' if in_cr else '**不在**'}"]
        if not in_std and not in_cr:
            lines.append("  **两个范围里都没有它**——官方中断页的 EVNT 范围没列 19/20/34，"
                         "而官方 PLS 页明确说它们是 PLS 的。两页不一致，"
                         "本包按「已知存在」处理，**不因范围判错**。")
        return "\n".join(lines)
    if ev in EVENT_UNKNOWN:
        return "\n".join(lines + [
            f"  {ev}　（本包未取得逐号归属）",
            "",
            "  这个号在官方 EVNT 范围里，但本包**没有取得官方逐号页面**，"
            "所以不猜它属于哪个资源。请查《S7-200 SMART 系统手册》的中断事件表。",
            "",
            "  能确定的是：它**不是** PLS（19/20/34）、**不是** T32/T96（21/22）、"
            "**不是**信号板（35-38）。"])
    return "\n".join(lines + [f"  {ev}　（未知）"])


def is_in_range_std(ev: int) -> bool:
    return in_range(ev, "ST40") is True


def is_in_range_cr40(ev: int) -> bool:
    return in_range(ev, "CR40") is True


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


_DEMO_COLS = ["位置", "事件号", "中断程序号", "归属", "型号", "固件",
              "周期", "周期寄存器", "全局允许中断", "已分离"]
_DEMO_ROWS = [
    ["N1 送料脉冲完成", "19", "INT0", "PLS0", "ST40", "V2.5", "", "", "是", "否"],
    ["N3 编码器复位", "34", "INT1", "HSC4外部复位", "ST40", "V2.5", "", "", "是", "否"],
    ["N5 100ms 节拍", "10", "INT2", "定时中断0", "ST40", "V2.5", "100", "SMB34", "是", "否"],
    ["N7 长周期节拍", "10", "INT3", "定时中断0", "ST40", "V2.5", "500", "SMB35", "是", "否"],
    ["N9 物料到位", "12", "INT4", "HSC1", "ST40", "V2.5", "", "", "是", "否"],
    ["N11 编码器方向", "17", "INT5", "HSC2", "ST40", "V2.5", "", "", "是", "否"],
    ["N13 急停", "35", "INT6", "信号板输入0", "CR40", "V2.5", "", "", "是", "否"],
    ["N15 计数器预置", "29", "INT7", "HSC4", "ST40", "V2.5", "", "", "是", "否"],
    ["N17 串口接收", "8", "INT200", "", "ST40", "V2.5", "", "", "是", "是"],
    ["N19 备用", "40", "INT9", "", "ST40", "V2.5", "", "", "是", "否"],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="中断事件号与中断程序核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例中断表 CSV")
    sub.add_parser("map", help="打印统一事件号总账与四条指令")

    e = sub.add_parser("event", help="查单个事件号")
    e.add_argument("n", help="事件号，如 34")

    p = sub.add_parser("check", help="核对中断事件号与中断程序")
    p.add_argument("table", help="中断表 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "event":
        print(render_event(args.n))
        return 0

    rows, err = load_rows(Path(args.table))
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
