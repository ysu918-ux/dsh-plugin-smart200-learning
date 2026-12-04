#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pid_check.py — PID 回路组态体检（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：包内关于 PID 只有一句散文「先查使能、采样、内存冲突，再整定」，
而这四条里**三条是纯静态可查的**，第四条（整定）官方自己都说「没有经验参数」。
也就是说：PID 出问题，八成不是参数没调好，是组态就错了——而组态全在表里。

官方给了硬数字，可以算：

  1. **回路表有三个长度，不是一个**：
       36 字节 = 活动表（9 个 REAL，偏移 0~35）——指令块只需要这么多
       80 字节 = 经典 S7-200 完整表（36~79 留给自整定）
      120 字节 = 向导分配的运算数据区（还含标准化程序的中间变量）
     按 36 给向导留地方，后面的回路一定压上来。
  2. **回路数分代**：V2.8 及以上 16 个，低于 V2.8 只有 8 个。
     而且**向导和指令块共用这批名额**，回路号不能重复。
  3. **采样时间靠定时中断保证**，所以「表里写的 Ts」和「实际多久调一次」
     必须一致。SMB34 定时**最大 255 ms**，1 s 采样得 250 ms × 4 次。
     Ts 写 1 s 但每 100 ms 调一次，积分作用就是按 Ts 算的 10 倍。
  4. **归一化跨度 SMART 是 27648**，经典 S7-200 是 32000。
     从老程序移植过来除以 32000，PV 永远到不了 1.0，输出永远打不满。
     4~20 mA 的零点 SMART 是 **5530**，经典是 6400。

它查这些（P 系列）：
  P0  回路号缺失 / 认不出 / 超出该固件的上限
  P1  回路号重复（向导与指令块共用名额）
  P2  回路表地址重叠，或预留字节数不够
  P3  没有采样节拍（在主程序循环里调 PID）
  P4  实际采样间隔与表里的 Ts 不一致（算出倍率）
  P5  Ts 超过 255 ms 却只调一次 / 中断周期本身超过 255 ms
  P6  向导已占用 SMB34，用户又用这个中断或往里写值
  P7  向导子程序没有用 SM0.0 无条件调用
  P8  归一化除数写成 32000（SMART 是 27648）
  P9  4~20 mA 零点写成 6400（SMART 是 5530）
  P10 积分/微分时间当秒用，或想关积分却把 Ti 写成 0
  P11 反作用符号写反（Kc 与 Ti/Td 双负）
  P12 手动模式下输出不在 0.0~1.0，或手动时还给 AQW 赋值
  P13 向导参数表被用户重新分配符号名（PID 会不执行）
  P14 双向 PID 用在 V2.8 之前的固件上

用法：
  python pid_check.py demo
  python pid_check.py map
  python pid_check.py calc --ts 1s --itv 250ms --div 4
  python pid_check.py calc --raw 13824 --span 27648
  python pid_check.py calc --ti 10
  python pid_check.py check pid.csv [--json]

CSV 列（一行一个回路，表头可用中文别名，顺序随意，缺列即不判）：
  loop / 回路          必填：0~15
  fw / 固件            选填：V2.5 / 2.8（决定回路数上限 8 还是 16）
  mode / 方式          选填：向导 / 指令块 / 自编程
  table / 表起址       选填：VB100 / VW100 / VD100 / 100
  tsize / 表长         选填：36 / 80 / 120（字节）
  ts / 采样时间        选填：1.0s / 250ms
  ti / 积分时间        选填：10（分钟）/ inf
  td / 微分时间        选填：0（分钟）
  kc / 增益            选填：1.0 / -1.0
  itv / 中断周期       选填：250ms / 100ms
  div / 分频           选填：4（每 4 次中断调一次）
  pv / 过程值量程      选填：0~27648 / -27648~27648 / 5530~27648
  sp / 设定值范围      选填：0~100 / 0~1
  out / 输出量程       选填：0~27648 / 5530~27648 / 数字量
  smb34 / 占用SMB34    选填：是 / 否
  enable / 使能        选填：SM0.0 / 条件
  manual / 手动        选填：是 / 否
  man / 手动输出       选填：0.5（0.0~1.0 的实数）
  aqw / 手动写输出     选填：是 / 否（手动时是否还编程给 AQW 赋值）
  sym / 符号冲突       选填：是 / 否（是否又给向导参数分配了符号名）
  span / 归一化除数    选填：27648 / 32000
  bi / 双向            选填：是 / 否（双向 PID，V2.8+）

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。回路表偏移 0~35 是官方公开的九个 REAL；
      36 之后（自整定 / 向导扩展区）官方只写「120 字节参数表」而未逐字段公开，
      所以只按整块长度查重叠，**不逐字段判**。自整定能不能用取决于固件与软件版本，
      离线不判。PID 参数本身该取多少，官方明说「没有经验参数」，本工具不猜。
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

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9",
                "P10", "P11", "P12", "P13", "P14")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只判组态这一层（回路表、回路数、采样、使能、量程）：PID 参数该取多少不猜，官方明说「没有可用的经验参数值」",
    "回路表偏移 36 之后的逐字段布局官方未公开：只按整块长度查重叠，不逐字段判；Kc 取负与 Ti/Td 取负叠加后的净效果标 inferred",
    "模拟量通道组态归 analog_cfg_check.py、AIW 是不是真接到模块上归 io_map.py、三处值是否一致归 acq_reconcile.py",
    "自整定能否使用取决于固件与软件版本，离线不判",
]

# ---- 官方数字 -------------------------------------------------------- #
# 官方「PID 功能介绍」页：回路表活动长度 36 字节（9 个 REAL，偏移 0~35）
TABLE_ACTIVE = 36
# 经典 S7-200 完整回路表 80 字节（36~79 留给自整定变量）
TABLE_CLASSIC = 80
# 官方向导页原文：PID 指令（功能块）使用了一个 120 个字节的 V 区参数表
TABLE_WIZARD = 120

# 官方：V2.8 及以上最多 16 个回路，低于 V2.8 最多 8 个；向导与指令块共用名额
LOOPS_OLD = 8
LOOPS_V28 = 16
FW_V28 = (2, 8)

# 官方：SMB34 定时最大 255 ms
SMB34_MAX_MS = 255.0

# 官方：SMART 模拟量满量程 27648；4 mA 对应 5530
SPAN_SMART = 27648
OFFSET20_LOW_SMART = 5530
SPAN_BIPOLAR_SMART = 55296          # ±27648 的跨度
# 经典 S7-200：0~32000、4 mA 对应 6400（跨代移植最常见的两个数）
SPAN_CLASSIC = 32000
OFFSET20_LOW_CLASSIC = 6400

# 官方：不想积分就把 Ti 设很大，比如 10000.0
TI_OFF_SUGGEST = 10000.0

# 官方：回路表偏移 0~35 的九个 REAL
LOOP_FIELDS = [
    ("0", "过程变量 PVn", "REAL", "输入：反馈值，0.0~1.0"),
    ("4", "设定值 SPn", "REAL", "输入：给定值，0.0~1.0"),
    ("8", "输出 Mn", "REAL", "输入/输出：0.0~1.0"),
    ("12", "增益 Kc", "REAL", "输入：可正可负，负值 = 反作用"),
    ("16", "采样时间 Ts", "REAL", "输入：单位**秒**，必须为正"),
    ("20", "积分时间 Ti", "REAL", "输入：单位**分钟**"),
    ("24", "微分时间 Td", "REAL", "输入：单位**分钟**"),
    ("28", "积分项前值 Mx", "REAL", "输入/输出：0.0~1.0"),
    ("32", "过程变量前值 PVn-1", "REAL", "输入/输出：上次采样的 PV"),
]

MODE_ALIAS = {
    "向导": "wizard", "wizard": "wizard", "pid向导": "wizard", "pidwizard": "wizard",
    "指令块": "instr", "指令": "instr", "instr": "instr", "pid指令": "instr",
    "pid指令块": "instr", "功能块": "instr",
    "自编程": "calc", "自己算": "calc", "手写": "calc", "calc": "calc",
}

FIELDS = {
    "loop": ("loop", "回路", "回路号", "pid", "pid号"),
    "fw": ("fw", "固件", "固件版本", "版本", "cpu固件"),
    "mode": ("mode", "方式", "实现方式", "调用方式", "类型"),
    "table": ("table", "表起址", "回路表", "参数表", "起始地址", "地址"),
    "tsize": ("tsize", "表长", "长度", "预留", "预留字节"),
    "ts": ("ts", "采样时间", "采样周期", "采样"),
    "ti": ("ti", "积分时间", "积分"),
    "td": ("td", "微分时间", "微分"),
    "kc": ("kc", "增益", "比例", "比例系数", "p"),
    "itv": ("itv", "中断周期", "定时中断", "中断"),
    "div": ("div", "分频", "每几次中断", "n", "计数"),
    "pv": ("pv", "过程值量程", "反馈量程", "pv量程", "输入量程"),
    "sp": ("sp", "设定值范围", "给定量程", "sp范围", "给定"),
    "out": ("out", "输出量程", "输出", "输出类型"),
    "smb34": ("smb34", "占用smb34", "写smb34", "定时中断34", "smb34占用"),
    "enable": ("enable", "使能", "使能方式", "调用条件"),
    "manual": ("manual", "手动", "手动模式"),
    "man": ("man", "手动输出", "手动输出值", "manualoutput"),
    "aqw": ("aqw", "手动写输出", "手动时写aqw", "重复赋值"),
    "sym": ("sym", "符号冲突", "重新命名", "符号名", "重分配符号"),
    "span": ("span", "归一化除数", "除数", "标定除数", "跨度"),
    "bi": ("bi", "双向", "双向pid", "双向输出"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


# ---------------------------------------------------------------- 归一化
def norm_mode(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    return MODE_ALIAS.get(s)


def norm_yes(text: str) -> bool | None:
    s = (text or "").strip().lower().replace(" ", "")
    if s in ("是", "y", "yes", "true", "1", "有", "√", "✓"):
        return True
    if s in ("否", "n", "no", "false", "0", "无", "×", "x"):
        return False
    return None


def parse_fw(text: str) -> tuple[int, int] | None:
    """V2.8 / 2.8 / v2.8.0 → (2, 8)。认不出返回 None。"""
    m = re.search(r"(\d+)\s*[.．]\s*(\d+)", (text or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def loop_limit(fw: tuple[int, int] | None) -> int:
    """官方：V2.8 及以上 16 个，低于 V2.8 8 个。固件未知时按 8 保守判。"""
    if fw is None:
        return LOOPS_OLD
    return LOOPS_V28 if fw >= FW_V28 else LOOPS_OLD


def parse_ms(text: str) -> float | None:
    """250ms / 0.25s / 1 秒 → 毫秒。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|毫秒|s|秒)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "s"
    return val if unit in ("ms", "毫秒") else val * 1000.0


def parse_num(text: str) -> float | None:
    """实数；inf / ∞ / 无限大 → math.inf。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s in ("inf", "∞", "无限大", "无穷", "最大"):
        return math.inf
    try:
        return float(s)
    except ValueError:
        return None


def parse_ts(text: str) -> float | None:
    """采样时间 → 秒。接受 1.0s / 250ms / 1.0（无单位按秒）。"""
    ms = parse_ms(text)
    return None if ms is None else ms / 1000.0


def parse_addr(text: str) -> int | None:
    """VB100 / VW100 / VD100 / V100 / 100 → 100（字节地址）。"""
    s = (text or "").strip().upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"V?[BWD]?(\d+)", s)
    if not m:
        return None
    return int(m.group(1))


def parse_range(text: str) -> tuple[float, float] | None:
    """0~27648 / -27648~27648 / ±27648 / 5530~27648 → (lo, hi)。"""
    s = (text or "").strip().replace(" ", "")
    if not s:
        return None
    low = s.lower()
    if any(k in low for k in ("数字量", "pwm", "占空比", "开关量")):
        return None
    if s.startswith("±") or s.startswith("+-"):
        v = parse_num(s[1:] if s.startswith("±") else s[2:])
        return (-v, v) if v is not None else None
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)[~～\-－](-?\d+(?:\.\d+)?)", s)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def table_bytes(mode: str | None) -> int | None:
    """该实现方式至少要独占多少字节。"""
    if mode == "wizard":
        return TABLE_WIZARD
    if mode == "instr":
        return TABLE_ACTIVE
    return None


def fmt_ms(ms: float) -> str:
    if ms >= 1000:
        return f"{ms / 1000:g} s"
    return f"{ms:g} ms"


def is_offset20(rng: tuple[float, float] | None) -> bool:
    return rng is not None and rng[0] > 0


# ---------------------------------------------------------------- 读表
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "PID 表是空的"
    raw = list(csv.DictReader(text.splitlines()))
    if not raw:
        return [], "PID 表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(raw, start=2):
        loop_raw = _pick(row, "loop")
        if not loop_raw and not _pick(row, "table"):
            continue
        loop = None
        try:
            loop = int(float(loop_raw))
        except ValueError:
            loop = None
        out.append({
            "line": i,
            "loop": loop,
            "loop_raw": loop_raw,
            "fw": parse_fw(_pick(row, "fw")),
            "fw_raw": _pick(row, "fw"),
            "mode": norm_mode(_pick(row, "mode")),
            "mode_raw": _pick(row, "mode"),
            "table": parse_addr(_pick(row, "table")),
            "table_raw": _pick(row, "table"),
            "tsize": parse_num(_pick(row, "tsize")),
            "tsize_raw": _pick(row, "tsize"),
            "ts": parse_ts(_pick(row, "ts")),
            "ts_raw": _pick(row, "ts"),
            "ti": parse_num(_pick(row, "ti")),
            "ti_raw": _pick(row, "ti"),
            "td": parse_num(_pick(row, "td")),
            "td_raw": _pick(row, "td"),
            "kc": parse_num(_pick(row, "kc")),
            "kc_raw": _pick(row, "kc"),
            "itv": parse_ms(_pick(row, "itv")),
            "itv_raw": _pick(row, "itv"),
            "div": parse_num(_pick(row, "div")),
            "div_raw": _pick(row, "div"),
            "pv": parse_range(_pick(row, "pv")),
            "pv_raw": _pick(row, "pv"),
            "sp": parse_range(_pick(row, "sp")),
            "sp_raw": _pick(row, "sp"),
            "out": parse_range(_pick(row, "out")),
            "out_raw": _pick(row, "out"),
            "smb34": norm_yes(_pick(row, "smb34")),
            "enable": _pick(row, "enable"),
            "manual": norm_yes(_pick(row, "manual")),
            "man": parse_num(_pick(row, "man")),
            "man_raw": _pick(row, "man"),
            "aqw": norm_yes(_pick(row, "aqw")),
            "sym": norm_yes(_pick(row, "sym")),
            "span": parse_num(_pick(row, "span")),
            "span_raw": _pick(row, "span"),
            "bi": norm_yes(_pick(row, "bi")),
        })
    if not out:
        return [], "PID 表里没有一行填了回路号"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    # ---- 全局：固件决定回路数上限 ----
    fws = {r["fw"] for r in rows if r["fw"] is not None}
    fw_known = bool(fws)
    if len(fws) > 1:
        blind.append(f"表里出现多个固件版本 {sorted(fws)}，回路数上限按每个回路各自判")
    limit = loop_limit(min(fws) if fws else None)
    if not fw_known:
        blind.append("没给固件版本：回路数上限按 V2.8 之前的 "
                     f"{LOOPS_OLD} 个保守判（V2.8 及以上是 {LOOPS_V28} 个）")

    seen: dict[int, dict] = {}
    used: list[tuple[int, int, dict]] = []      # (起址, 结束, 行)

    for r in rows:
        subj = (f"{r['loop_raw']} 号回路（第 {r['line']} 行）"
                if r["loop_raw"] else f"第 {r['line']} 行")

        # ---- P0 回路号 ----
        if r["loop"] is None:
            add("P0", "ERROR", subj,
                f"回路号认不出：{r['loop_raw'] or '（空）'}",
                "回路号是 0 起的整数；V2.8 之前 0~7，V2.8 及以上 0~15")
            continue
        if r["loop"] < 0 or r["loop"] >= limit:
            add("P0", "ERROR", subj,
                f"回路号 {r['loop']} 超出上限 {limit}",
                ("官方：V2.8 及以上最多 16 个 PID 回路，低于 V2.8 最多 8 个。"
                 "而且**向导与指令块共用这批名额**——不是各 8 个"
                 if limit == LOOPS_V28 else
                 "官方：低于 V2.8 的固件最多 8 个 PID 回路（V2.8 起才是 16 个）。"
                 "如果这台是 V2.8+，把固件列填上再判"))
        # ---- P1 回路号重复 ----
        if r["loop"] in seen:
            add("P1", "ERROR", subj,
                f"回路号 {r['loop']} 与第 {seen[r['loop']]['line']} 行重复",
                "官方：向导与指令块**共用**这批名额（不是各 8 个），"
                "回路号不能重复——用向导时对应回路的指令块也会被调用，"
                "重复会产生预想不到的结果")
        else:
            seen[r["loop"]] = r

        # ---- P2 回路表地址重叠 / 预留不足 ----
        need = table_bytes(r["mode"])
        if r["tsize"] is not None and need is not None and r["tsize"] < need:
            if r["tsize"] <= TABLE_ACTIVE + 0.5:
                why = ("36 字节只是**活动表**（9 个 REAL，偏移 0~35）。"
                       "向导还要放标准化程序的中间变量，官方原文是「120 个字节的 V 区参数表」")
            elif r["tsize"] <= TABLE_CLASSIC + 0.5:
                why = ("80 字节是**经典 S7-200** 的完整回路表（36~79 留给自整定）。"
                       "S7-200 SMART 的向导按官方原文要 120 字节")
            else:
                why = f"官方要求至少 {need} 字节"
            add("P2", "ERROR", subj,
                f"回路表只预留了 {r['tsize']:g} 字节，"
                f"{'向导' if r['mode'] == 'wizard' else '指令块'}至少要 {need} 字节",
                why + "。少留的部分会被下一个回路或别的变量压上来，"
                "表现是「参数自己会变」「PID 不动作」")
        if r["table"] is not None:
            size = int(r["tsize"]) if r["tsize"] and r["tsize"] != math.inf else (
                need or TABLE_ACTIVE)
            used.append((r["table"], r["table"] + size, r))
        elif r["mode"] == "wizard":
            blind.append(f"{subj} 没给回路表起址，地址重叠（P2）未判")

        # ---- P14 双向 PID 的固件门槛 ----
        if r["bi"] is True and r["fw"] is not None and r["fw"] < FW_V28:
            add("P14", "ERROR", subj,
                f"双向 PID 用在固件 {r['fw_raw']} 上",
                "官方：双向 PID 是 V2.8 的新功能（同一版还把回路数从 8 提到 16）。"
                "低于 V2.8 的固件没有这个选项")
        if r["bi"] is True and r["out"] is not None:
            if r["out"][0] == 0:
                add("P14", "WARN", subj,
                    f"双向 PID 配了单极性输出量程 {r['out'][0]:g}~{r['out'][1]:g}",
                    "双向 PID 的负向输出会走到 -1.0（官方例：制冷时输出基于 -1.0），"
                    "单极性量程表达不了负值。要么改双极性（±27648），"
                    "要么确认向导里给的是两路分开的输出",
                    basis="official", conf="高度可能")

        # ---- P3 / P4 / P5 采样节拍 ----
        ts_ms = r["ts"] * 1000.0 if r["ts"] not in (None, math.inf) else None
        if r["ts"] is not None and r["ts"] <= 0:
            add("P4", "ERROR", subj, f"采样时间 Ts = {r['ts']:g}，必须是正数",
                "Ts 是公式里的分母（Ts/Ti、Td/Ts），0 或负值算不出来")
        if r["mode"] == "wizard":
            # 向导自己管 SMB34，采样节拍由向导定，不需要用户填 itv
            if r["itv"] is not None and ts_ms is not None:
                actual = r["itv"] * (r["div"] or 1)
                if abs(actual - ts_ms) > 0.02 * ts_ms:
                    add("P4", "WARN", subj,
                        f"向导回路的采样时间 {fmt_ms(ts_ms)} 与填的中断 "
                        f"{fmt_ms(r['itv'])}×{r['div'] or 1:g} 对不上",
                        "向导是用 SMB34 定时中断按采样时间自己排的，"
                        "中断周期不该由用户另填。这两列对不上，说明表里的中断列"
                        "是抄的别处的值，不是这个回路的")
        elif r["mode"] == "instr":
            if r["itv"] is None:
                add("P3", "WARN", subj,
                    "没有给中断周期"
                    + ("（只填了分频，没有基准周期就算不出实际采样间隔）"
                       if r["div"] is not None else "（中断周期/分频都空）"),
                    "官方：PID 指令块可以放在主程序或子程序里调，但**不推荐**——"
                    "循环时间每个周期都可能不同，保证不了精确采样。"
                    "建议用定时中断 SMB34/SMB35，周期 ≤ 255 ms")
            else:
                if r["itv"] > SMB34_MAX_MS:
                    add("P5", "ERROR", subj,
                        f"定时中断周期 {fmt_ms(r['itv'])} 超过 SMB34 的上限 "
                        f"{SMB34_MAX_MS:g} ms",
                        "官方：SMB34 定时最大 255 ms。要 1 s 采样就做 250 ms 中断，"
                        "再累加判断每 4 次执行一次 PID")
                div = r["div"] if r["div"] not in (None, 0) else 1.0
                actual = r["itv"] * div
                if ts_ms is not None and ts_ms > 0:
                    ratio = actual / ts_ms
                    if abs(ratio - 1) > 0.02:
                        faster = ratio < 1
                        factor = max(ratio, 1 / ratio)
                        extra = ""
                        if ts_ms > SMB34_MAX_MS:
                            n = math.ceil(ts_ms / 250.0)
                            extra = (f"另外 Ts 超过 {SMB34_MAX_MS:g} ms，"
                                     f"一次中断做不到——官方做法是 250 ms 中断 × {n} 次"
                                     f"（250×{n} = {250 * n} ms）")
                        how = (f"放大到原来的 {factor:.3g} 倍" if faster
                               else f"削弱到原来的 1/{factor:.3g}")
                        add("P4", "ERROR", subj,
                            f"实际每 {fmt_ms(actual)} 调一次，"
                            f"但表里 Ts 写的是 {fmt_ms(ts_ms)}"
                            f"（相差 {factor:.3g} 倍）",
                            "官方：**编程时指定的采样时间必须与实际的采样时间一致**。"
                            f"积分/微分项都是按 Ts 算的，现在实际"
                            f"{'快' if faster else '慢'}了 {factor:.3g} 倍，"
                            f"积分作用就被{how}。"
                            "改中断周期/分频，或者把 Ts 改成实际值"
                            + ("。" + extra if extra else ""))

        # ---- P6 SMB34 占用 ----
        if r["smb34"] is True:
            add("P6", "ERROR", subj,
                "向导/程序两边都在用 SMB34 定时中断（或往里写了值）",
                "官方：PID 向导中断用的就是 SMB34 定时中断。用了向导之后，"
                "**其它编程不要再使用这个中断，也不要向 SMB34 写入新数值，"
                "否则 PID 将停止工作**")

        # ---- P7 使能方式 ----
        en = (r["enable"] or "").strip().upper().replace(" ", "")
        if r["mode"] == "wizard":
            if not en:
                blind.append(f"{subj} 没给使能方式，SM0.0 无条件调用（P7）未判")
            elif en != "SM0.0":
                add("P7", "ERROR", subj,
                    f"向导子程序用「{r['enable']}」使能，不是 SM0.0",
                    "官方：必须用 SM0.0 无条件调用 PIDx_CTRL，**SM0.0 后面不能串联"
                    "任何其它条件，也不能有越过它的跳转**；在子程序里调用时，"
                    "调用它的子程序也必须只用 SM0.0 调用")

        # ---- P8 归一化除数 ----
        if r["span"] is not None:
            if abs(r["span"] - SPAN_CLASSIC) < 1:
                add("P8", "ERROR", subj,
                    f"归一化除数写成 {SPAN_CLASSIC}",
                    f"官方：S7-200 SMART 模拟量满量程是 **{SPAN_SMART}**，"
                    f"{SPAN_CLASSIC} 是**经典 S7-200** 的。按 {SPAN_CLASSIC} 除，"
                    f"AIW 到 {SPAN_SMART} 时 PV 只有 {SPAN_SMART / SPAN_CLASSIC:.3g}，"
                    "永远到不了 1.0，输出也永远打不满")
        for key, rng in (("pv", r["pv"]), ("out", r["out"])):
            if rng is not None and abs(rng[1] - SPAN_CLASSIC) < 1:
                add("P8", "ERROR", subj,
                    f"{'过程值' if key == 'pv' else '输出'}量程上限定成 {SPAN_CLASSIC:g}",
                    f"官方：S7-200 SMART 是 0~{SPAN_SMART} / ±{SPAN_SMART}"
                    f"（20% 偏移 {OFFSET20_LOW_SMART}~{SPAN_SMART}）；"
                    f"{SPAN_CLASSIC} 是经典 S7-200 的体系")

        # ---- P9 4~20 mA 零点 ----
        for key, rng in (("pv", r["pv"]), ("out", r["out"])):
            if rng is None or not is_offset20(rng):
                continue
            if abs(rng[0] - OFFSET20_LOW_CLASSIC) < 1:
                add("P9", "ERROR", subj,
                    f"{'过程值' if key == 'pv' else '输出'}的 4~20 mA 零点写成 "
                    f"{OFFSET20_LOW_CLASSIC:g}",
                    f"官方：S7-200 SMART 的 20% 偏移量程是 "
                    f"**{OFFSET20_LOW_SMART}~{SPAN_SMART}（不可改变）**，"
                    f"4 mA 对应 {OFFSET20_LOW_SMART}。{OFFSET20_LOW_CLASSIC} 是"
                    f"经典 S7-200 在 {SPAN_CLASSIC} 体系下的 20%")
            elif abs(rng[0] - OFFSET20_LOW_SMART) > 1:
                add("P9", "WARN", subj,
                    f"20% 偏移量程下限是 {rng[0]:g}，不是 {OFFSET20_LOW_SMART}",
                    f"官方：选了 20% 偏移之后取值范围固定为 "
                    f"{OFFSET20_LOW_SMART}~{SPAN_SMART}，向导里改不了")

        # ---- P10 Ti / Td 单位 ----
        if r["ti"] is not None:
            if r["ti"] == 0:
                add("P10", "ERROR", subj, "积分时间 Ti 写成 0",
                    "官方：不想积分要把 Ti 设成**很大**（比如 10000.0），不是设 0。"
                    "Ti=0 在公式 Ts/Ti 里是除以零")
            elif 0 < r["ti"] < 1:
                add("P10", "WARN", subj,
                    f"积分时间 Ti = {r['ti']:g}",
                    f"Ti 的单位是**分钟**，{r['ti']:g} 表示 {r['ti'] * 60:g} 秒。"
                    "如果你本意是「秒」，那要除以 60 再填")
        if r["td"] is not None:
            if r["td"] == 0:
                pass    # 官方：Td=0 就是不用微分，控制器作 PI，正常
            elif 0 < r["td"] < 0.1:
                add("P10", "WARN", subj,
                    f"微分时间 Td = {r['td']:g}",
                    f"Td 的单位是**分钟**，{r['td']:g} 只有 {r['td'] * 60:g} 秒。"
                    "确认不是把秒当分钟填了")

        # ---- P11 反作用符号 / 三项全灭 ----
        kc = r["kc"]
        ti = r["ti"]
        td = r["td"]
        if kc is not None:
            if kc == 0:
                # Kc=0 本身合法（纯 I 或 I+D 控制，官方：此时按 Kc=1.0 算）。
                # 只有「比例 0 + 无积分 + 无微分」三项全灭才是真的不动作。
                no_i = ti is None or ti == math.inf or ti == 0
                no_d = td is None or td == 0
                if no_i and no_d:
                    add("P11", "ERROR", subj,
                        "增益 0、积分时间无限大、微分时间 0 —— 三项都不起作用",
                        "官方：增益为 0 时计算积分/微分项会把 Kc 当作 1.0 看待，"
                        "所以纯积分是能工作的。但积分时间设成无限大之后 (Ts/Ti)≈0，"
                        "比例项又被 0 乘掉，输出就只剩积分项前值 Mx 不变了")
            elif kc < 0 and ti is not None and ti < 0:
                add("P11", "WARN", subj,
                    "增益 Kc 与积分时间 Ti 同时取负",
                    "官方：Kc 取负 = 反作用；Kc=0 时 Ti/Td 取负 = 反作用。"
                    "两处都取负，反作用叠加两次就变回正作用了。通常只改一处",
                    basis="inferred", conf="高度可能")

        # ---- P12 手动模式 ----
        if r["manual"] is True:
            if r["man"] is not None and not (0.0 <= r["man"] <= 1.0):
                add("P12", "ERROR", subj,
                    f"手动输出值 {r['man']:g} 不在 0.0~1.0",
                    "官方：手动控制输出参数是一个 0.0~1.0 的实数，"
                    "代表输出的 0%~100%，**不是直接去改变输出值**。"
                    f"要 50% 就填 0.5，不要填 13824")
            if r["aqw"] is True:
                add("P12", "ERROR", subj,
                    "手动模式下还编程给 AQW 赋值",
                    "官方：手动时 PID 停止计算，输出直接取手动输出值。"
                    "此时**不要另外编程或直接给 AQW 赋值**，两处写同一个输出会打架")
            if r["man"] is None:
                blind.append(f"{subj} 开了手动模式但没给手动输出值，P12 未判")

        # ---- P13 符号名冲突 ----
        if r["sym"] is True:
            add("P13", "ERROR", subj,
                "向导分配的参数表地址又被用户重新分配了符号名",
                "官方：向导会自动为该参数表分配符号名，**用户不要再自己为这些参数"
                "分配符号名，否则将导致 PID 控制不执行**")

    # ---- 全局：地址重叠 ----
    used.sort(key=lambda x: x[0])
    for i in range(len(used)):
        for j in range(i + 1, len(used)):
            a_start, a_end, a_row = used[i]
            b_start, b_end, b_row = used[j]
            if b_start >= a_end:
                break
            if a_row is b_row:
                continue
            add("P2", "ERROR",
                f"{b_row['loop_raw']} 号回路（第 {b_row['line']} 行）",
                f"回路表 VB{b_start} 起与 {a_row['loop_raw']} 号回路"
                f"（第 {a_row['line']} 行，VB{a_start}~VB{a_end - 1}）重叠",
                f"每个回路要独占一段 V 区：指令块 {TABLE_ACTIVE} 字节、"
                f"向导 {TABLE_WIZARD} 字节。两个回路压在一起，"
                "表现是「一个回路动另一个也跟着变」")

    # ---- 全局：总数 ----
    real = [r for r in rows if r["loop"] is not None]
    if len(real) > limit:
        add("P1", "ERROR", "整表",
            f"共 {len(real)} 个回路，超过该固件的上限 {limit}",
            "官方：V2.8 及以上最多 16 个，低于 V2.8 最多 8 个；"
            "向导与指令块共用这批名额")

    # ---- 盲区 ----
    if any(r["mode"] == "wizard" for r in rows):
        blind.append("回路表偏移 36 之后（自整定 / 向导扩展区）官方未逐字段公开，"
                     "只按整块长度查重叠，不逐字段判")
        blind.append("自整定（PID 预调节 / 精确调节）能不能用取决于固件与软件版本，离线不判")
    if any(r["mode"] is None and r["mode_raw"] for r in rows):
        blind.append("有回路的实现方式认不出（应写 向导 / 指令块 / 自编程）")
    blind.append("PID 参数（Kc/Ti/Td）该取多少，官方明说「没有经验参数」，本工具不猜")
    blind.append("PV 采样值稳不稳、输出通道动不动，要开环测试，离线看不到")

    return findings, blind


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["PID 回路组态体检（离线）", "=" * 44,
             f"{len(rows)} 个回路；发现 {len(findings)} 条"]
    if rows:
        head = [("回路", 5, True), ("方式", 8, False), ("表起址", 8, False),
                ("表长", 6, True), ("Ts", 9, True), ("Ti", 7, True),
                ("Td", 6, True), ("Kc", 7, True)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            mode = {"wizard": "向导", "instr": "指令块",
                    "calc": "自编程"}.get(r["mode"] or "", "—")
            cells = [
                (str(r["loop"]) if r["loop"] is not None else "?", 5, True),
                (mode, 8, False),
                (f"VB{r['table']}" if r["table"] is not None
                 else (r["table_raw"] or "—"), 8, False),
                (f"{r['tsize']:g}" if r["tsize"] is not None else "—", 6, True),
                (f"{r['ts']:g}s" if r["ts"] is not None and r["ts"] != math.inf
                 else "—", 9, True),
                ("inf" if r["ti"] == math.inf else
                 (f"{r['ti']:g}" if r["ti"] is not None else "—"), 7, True),
                (f"{r['td']:g}" if r["td"] is not None else "—", 6, True),
                (f"{r['kc']:g}" if r["kc"] is not None else "—", 7, True),
            ]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
        lines.append("  （Ts 单位秒；Ti / Td 单位分钟）")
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
    lines += ["", "官方口径（S7-200 SMART PID）：",
              f"  · 回路表活动长度 {TABLE_ACTIVE} 字节（9 个 REAL，偏移 0~35）；"
              f"向导运算数据区 {TABLE_WIZARD} 字节",
              f"  · 回路数：V2.8 及以上 {LOOPS_V28} 个，低于 V2.8 {LOOPS_OLD} 个；"
              "向导与指令块共用名额、回路号不能重复",
              "  · 采样时间靠定时中断保证；SMB34 最大 255 ms；"
              "向导占用 SMB34 后不要再用、不要再写",
              f"  · 归一化：单极 0~{SPAN_SMART}、双极 ±{SPAN_SMART}、"
              f"20% 偏移 {OFFSET20_LOW_SMART}~{SPAN_SMART}（不可改变）",
              "  · Ts 单位**秒**，Ti / Td 单位**分钟**；Td=0 即不用微分；"
              "关积分要把 Ti 设很大（如 10000.0）",
              "  · 向导子程序必须 SM0.0 无条件调用，后面不能串条件、不能有跳过它的跳转",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART PID —— 官方表速查", "=" * 44,
             "", "一、回路表偏移（九个 REAL，共 36 字节）", ""]
    lines.append("  " + _pad("偏移", 7) + _pad("变量", 21) + _pad("类型", 7) + "说明")
    for off, name, typ, note in LOOP_FIELDS:
        lines.append("  " + _pad(off, 7) + _pad(name, 21) + _pad(typ, 7) + note)
    lines += ["",
              "  例：PV 放在 VD200，则 SP 必须在 VD204、Mn 必须在 VD208"
              "（偏移 +4 各一个双字）。",
              "",
              "二、三个长度别搞混", "",
              f"  {TABLE_ACTIVE:>4} 字节　活动回路表：偏移 0~35 的九个 REAL，"
              "**指令块只需要这么多**",
              f"  {TABLE_CLASSIC:>4} 字节　经典 S7-200 完整表：36~79 留给自整定变量",
              f"  {TABLE_WIZARD:>4} 字节　S7-200 SMART 向导的运算数据区"
              "（还含标准化程序的中间变量）",
              "",
              "  按 36 字节给向导留地方，后面的回路一定压上来——",
              "  表现是「参数自己会变」「一个回路动另一个跟着动」。",
              "",
              "三、回路数与固件", "",
              "  " + _pad("固件", 12) + _pad("回路数", 9) + "说明"]
    lines += [
        "  " + _pad("V2.8 及以上", 12) + _pad(str(LOOPS_V28), 9)
        + "同一版新增：双向 PID、PID 预调节与精确调节",
        "  " + _pad("低于 V2.8", 12) + _pad(str(LOOPS_OLD), 9) + "老版上限",
        "",
        "  · **向导与指令块共用这批名额**，回路号不能重复",
        "  · V2.8 固件只有 -0AA1 订货号能升，-0AA0 结尾的升不上去",
        "",
        "四、量程三档（向导里选）", "",
        "  " + _pad("标定方式", 17) + _pad("取值范围", 20) + "说明",
        "  " + _pad("单极性", 17) + _pad(f"0 ~ {SPAN_SMART}", 20) + "0~10 V / 0~20 mA",
        "  " + _pad("双极性", 17) + _pad(f"-{SPAN_SMART} ~ +{SPAN_SMART}", 20)
        + "±10 V / ±5 V",
        "  " + _pad("单极 + 20% 偏移", 17)
        + _pad(f"{OFFSET20_LOW_SMART} ~ {SPAN_SMART}", 20) + "4~20 mA，**不可改变**",
        "  " + _pad("温度 ×10", 17) + _pad("—", 20) + "°C 或 °F，读数是实际温度的 10 倍",
        "",
        "  经典 S7-200 是 0~32000、4 mA 对应 6400。移植过来直接照抄这两个数，",
        "  PV 永远到不了 1.0，输出永远打不满。",
        "",
        "五、调用要求", "",
        "  · 采样时间精度靠**定时中断**保证；SMB34 定时**最大 255 ms**",
        "  · 1 s 采样：先做 250 ms 中断，累加判断每 4 次执行一次 PID",
        "  · 向导中断用的就是 SMB34 —— 用完之后不要再使用该中断，",
        "    也不要向 SMB34 写入新数值，**否则 PID 将停止工作**",
        "  · 向导子程序必须 **SM0.0 无条件调用**：后面不能串条件、",
        "    不能有越过它的跳转；在子程序里调用时，调用它的子程序也只能用 SM0.0",
        "  · 采样时间在向导里定，**完成后不能在程序中或状态表中修改**",
        "",
        "六、无扰切换（PID 指令块自带）", "",
        "  EN 端 0 → 1 时，指令自动做三件事：",
        "    1. SPn ← 当前 PVn（设定值等于当前反馈，没有偏差就不用调）",
        "    2. PVn-1 ← 当前 PVn",
        "    3. Mx ← 当前 Mn（积分项前值等于当前输出）",
        "  所以：手动期间**禁止更新回路表里的设定值**，切换完再调。",
        "  EN = 0 时计算停止、Mn 不变，此时可以手动改回路表里的输出单元。",
        "  用向导时，因为隔了一层外壳子程序，无扰切换能力**受限**：",
        "    自动→手动：先让手动输出值等于当前实际输出值",
        "    手动→自动：先把当前反馈量换算成相应的给定值",
        "",
        "七、七条最容易错的", "",
        "  · **Ti / Td 单位是分钟，Ts 是秒**（差 60 倍）",
        "  · 想关积分要把 Ti 设**很大**（如 10000.0），不是设 0",
        "  · **Kc = 0 时按 1.0 算**；这时要反作用得把 Ti/Td 设负",
        "  · 手动输出是 **0.0~1.0 的百分比**，不是 13824 这样的原始值",
        "  · 手动时**不要另外编程给 AQW 赋值**",
        "  · 向导自动分配的符号名**不要自己再分配**，否则 PID 不执行",
        "  · 回路表里 PV / SP / Mn 都必须在 **0.0~1.0**，超了会出错",
              ]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    lines = [x.replace("**", "") for x in lines]
    return "\n".join(lines)


def render_calc(args) -> str:
    lines = ["PID 组态换算", "=" * 30, ""]
    did = False

    # ---- 采样节拍 ----
    if args.ts or args.itv:
        ts_ms = parse_ms(args.ts) if args.ts else None
        itv_ms = parse_ms(args.itv) if args.itv else None
        div = args.div if args.div else 1.0
        if ts_ms is None or itv_ms is None:
            return "\n".join(lines + ["要同时给 --ts 和 --itv（--div 默认 1）"])
        actual = itv_ms * div
        ratio = actual / ts_ms
        lines += [f"表里 Ts          {fmt_ms(ts_ms)}",
                  f"中断 {fmt_ms(itv_ms)} × {div:g}  =  实际 {fmt_ms(actual)}"]
        if abs(ratio - 1) <= 0.02:
            lines.append("结论：一致，积分/微分项按 Ts 算与实际相符")
        else:
            faster = ratio < 1
            factor = max(ratio, 1 / ratio)
            how = (f"放大到原来的 {factor:.3g} 倍" if faster
                   else f"削弱到原来的 1/{factor:.3g}")
            lines += [f"结论：**不一致**，实际比 Ts "
                      f"{'快' if faster else '慢'} {factor:.3g} 倍",
                      f"      积分作用会被{how}"]
            if itv_ms > SMB34_MAX_MS:
                lines.append(f"      另外：{fmt_ms(itv_ms)} 超过 SMB34 上限 "
                             f"{SMB34_MAX_MS:g} ms")
            elif ts_ms > SMB34_MAX_MS and abs(div - 1) < 1e-9:
                n = math.ceil(ts_ms / 250.0)
                lines.append(f"      Ts 超过 255 ms，一次中断做不到；官方做法是 "
                             f"250 ms 中断 × {n} 次"
                             f"（250×{n} = {250 * n} ms）")
        did = True

    # ---- 归一化 ----
    if args.raw is not None:
        span = args.span if args.span else SPAN_SMART
        raw = args.raw
        if args.bipolar:
            norm = raw / (2 * span) + 0.5
            mode = f"双极（跨度 {2 * span:g}，偏移 0.5）"
            expr = f"{raw:g} / {2 * span:g} + 0.5"
        elif args.offset20:
            lo = OFFSET20_LOW_SMART if span == SPAN_SMART else OFFSET20_LOW_CLASSIC
            norm = (raw - lo) / (span - lo)
            mode = f"20% 偏移（{lo:g}~{span:g}）"
            expr = f"({raw:g} - {lo:g}) / {span - lo:g}"
        else:
            norm = raw / span
            mode = f"单极（跨度 {span:g}，偏移 0）"
            expr = f"{raw:g} / {span:g}"
        lines += [f"原始值 {raw:g} → 归一化 {norm:.6g}　[{mode}]",
                  f"  算式：{expr}"]
        if norm < 0 or norm > 1:
            lines.append("  **超出 0.0~1.0**：PID 回路表只接受这个区间，超了会出错")
        if span == SPAN_CLASSIC:
            lines.append(f"  注意：{SPAN_CLASSIC} 是经典 S7-200 的量程；"
                         f"S7-200 SMART 是 {SPAN_SMART}")
        did = True

    # ---- Ti / Td 单位 ----
    if args.ti is not None or args.td is not None:
        if args.ti is not None:
            v = parse_num(args.ti)
            if v is None:
                return "\n".join(lines + [f"积分时间认不出：{args.ti}"])
            if v == math.inf:
                lines.append("积分时间 inf：相当于没有积分作用（官方：设最大值即无积分）")
            elif v == 0:
                lines.append("积分时间 0：**错**。不想积分要把 Ti 设很大（如 10000.0），"
                             "Ti=0 在 Ts/Ti 里是除以零")
            else:
                lines.append(f"积分时间 {v:g} 分钟 = {v * 60:g} 秒"
                             f"（官方单位是**分钟**，不是秒）")
        if args.td is not None:
            v = parse_num(args.td)
            if v is None:
                return "\n".join(lines + [f"微分时间认不出：{args.td}"])
            if v == 0:
                lines.append("微分时间 0：不用微分，控制器作 PI 调节器（官方）")
            else:
                lines.append(f"微分时间 {v:g} 分钟 = {v * 60:g} 秒"
                             f"（官方单位是**分钟**）")
        did = True

    if not did:
        lines.append("给一组参数：")
        lines.append("  --ts 1s --itv 250ms --div 4      采样节拍是否一致")
        lines.append("  --raw 13824 --span 27648         归一化到 0.0~1.0")
        lines.append("  --raw 5530 --offset20            4~20 mA 的 0%")
        lines.append("  --raw -13824 --bipolar           双极性归一化")
        lines.append("  --ti 10                          积分时间单位换算")
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """回路,固件,方式,表起址,表长,采样时间,积分时间,微分时间,增益,中断周期,分频,过程值量程,设定值范围,输出量程,占用SMB34,使能,手动,手动输出,手动写输出,符号冲突,归一化除数,双向
0,V2.5,向导,VB100,120,1.0s,10,0,1.0,250ms,4,0~27648,0~100,0~27648,是,SM0.0,否,,,,27648,否
1,V2.5,指令块,VB200,36,0.5s,0,0,1.0,100ms,1,0~32000,0~1,0~32000,否,条件,否,,,,32000,否
1,V2.5,指令块,VB400,36,1.0s,10,0,1.0,250ms,4,0~27648,0~100,0~27648,否,SM0.0,否,,,,27648,否
2,V2.5,指令块,VB150,36,1.0s,10,0,1.0,250ms,4,0~27648,0~100,5530~27648,否,SM0.0,是,1.5,是,,27648,否
3,V2.5,指令块,VB600,36,2.0s,10,0,1.0,250ms,1,0~27648,0~100,0~27648,否,SM0.0,否,,,,27648,否
9,V2.5,指令块,VB800,36,1.0s,10,0,1.0,250ms,4,0~27648,0~100,0~27648,否,SM0.0,否,,,,27648,是
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PID 回路组态体检（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例 PID 表 CSV")
    sub.add_parser("map", help="打印官方表速查")

    c = sub.add_parser("calc", help="采样节拍 / 归一化 / 时间单位换算")
    c.add_argument("--ts", help="表里写的采样时间，如 1s / 250ms")
    c.add_argument("--itv", help="定时中断周期，如 250ms")
    c.add_argument("--div", type=float, help="每几次中断调一次（默认 1）")
    c.add_argument("--raw", type=float, help="原始整数值，如 13824")
    c.add_argument("--span", type=float, help=f"跨度（默认 {SPAN_SMART}）")
    c.add_argument("--bipolar", action="store_true", help="双极性归一化")
    c.add_argument("--offset20", action="store_true", help="4~20 mA 的 20% 偏移")
    c.add_argument("--ti", help="积分时间（分钟）")
    c.add_argument("--td", help="微分时间（分钟）")

    p = sub.add_parser("check", help="核对 PID 回路表")
    p.add_argument("table", help="PID 表 CSV")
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
