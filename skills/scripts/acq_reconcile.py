#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""acq_reconcile.py — 同一个信号、四条采集路径，为什么看到三个值（纯离线）。

现场最常见的一句抱怨是「**同一个温度，触摸屏是 52.3，数据日志是 520，
Trace 曲线又像在慢慢漂**」。三条路读的是同一个 AIW，值却对不上——
因为"读"这件事在四条路径上根本不是一回事：

  Trace       CPU 内轨迹缓冲，MAIN 扫描同步 / IRT / 1 ms 固定三种采样
  触摸屏      按采集周期轮询，读的是"最新值"
  数据日志    程序沿触发 DATx_WRITE，写一次算一条，周期由程序决定
  报警        事件驱动，位变化或超限的那一瞬间才记

对账失败几乎总是这五类之一，而且前两类能算到小数：

  1. **量纲零点**。0~20 mA 对应 0~27648，但 **4~20 mA 对应 5530~27648**
     （官方原话）。按 0 起点换算 4~20 mA 信号，4 mA 处会显示成满量程的 20%，
     满量程处又恰好正确——所以"高端挺准、低端差一大截"。
  2. **温度模块 10 倍**。EM AT04/AR02/AR04 读到的热电偶/热电阻值是**实际温度的 10 倍**
     （AIW16 里 520 = 52.0 ℃）。一处除了 10、一处没除，就差整整十倍。
  3. **采样周期不匹配**。周期比最短脉冲还长 → 漏采；落在脉冲宽度的 1/2~1 之间
     → 奈奎斯特边界，时漏时不漏。
  4. **事件 vs 轮询**。200 ms 的瞬动报警，报警历史里有，画面上根本没亮过。
  5. **时间基准不同**。CPU 时钟与 PC 时钟没对，CSV 的时间列和 Trace 的时间轴错位。

用法：
  python acq_reconcile.py demo
  python acq_reconcile.py scale --mode 4-20ma --eng 0,100 --raw 5530
  python acq_reconcile.py check 采集对账.csv
  python acq_reconcile.py check 采集对账.csv --json

CSV 列（一行一个「信号 × 路径」，表头可用中文别名，顺序随意）：
  signal / 信号 / 测点              必填，同一信号的各路径用同一个名字
  path / 路径 / 采集路径            必填：trace / hmi / log / alarm
  mode / 信号类型 / 制式            选填：0-20ma / 4-20ma / rtd / tc / other
  type / 数据类型                   选填：REAL / INT / WORD / DINT / DWORD
  raw_low / 原始下限, raw_high / 原始上限    CPU 里的数字范围
  eng_low / 工程下限, eng_high / 工程上限    对应物理量范围
  period / 周期 / 采集周期 ms        轮询路径填（trace/hmi/log）
  pulse / 最短脉冲 / 最短脉冲宽度 ms  同一信号填一次即可
  time_base / 时间基准              选填：cpu / pc / none

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区（没给周期或最短脉冲）；
       3 输入错。

边界：**只算采集这一层**。不算程序逻辑、不算传感器精度、不算模块本身的转换误差
      （那是硬件指标）。偏差是"按你填的量程算出来会差多少"，不是实测值。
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
import sys
from pathlib import Path

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9",
                "R10", "R11")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 官方口径（西门子下载中心「模拟量比例换算」）
RAW_4MA_LOW = 5530          # 4 mA 对应的 CPU 内部数值（不是 0）
RAW_20MA_HIGH = 27648       # 20 mA 对应的 CPU 内部数值
TEMP_DIV = 10               # 热电阻/热电偶模块读到的是实际温度的 10 倍

PATH_ALIAS = {
    "trace": "trace", "轨迹": "trace", "曲线": "trace", "trace曲线": "trace",
    "hmi": "hmi", "触摸屏": "hmi", "屏": "hmi", "面板": "hmi", "上位机": "hmi",
    "log": "log", "数据日志": "log", "日志": "log", "datalog": "log",
    "alarm": "alarm", "报警": "alarm", "报警记录": "alarm",
}
PATH_ZH = {"trace": "Trace", "hmi": "触摸屏", "log": "数据日志", "alarm": "报警"}
# 事件驱动路径没有"采样周期"概念
EVENT_PATHS = {"alarm"}
# 轮询路径需要周期
POLL_PATHS = {"trace", "hmi", "log"}

MODE_ALIAS = {
    "0-20ma": "0-20ma", "0~20ma": "0-20ma", "0-20": "0-20ma", "0~20": "0-20ma",
    "单极性": "0-20ma", "0-20mA": "0-20ma",
    "4-20ma": "4-20ma", "4~20ma": "4-20ma", "4-20": "4-20ma", "4~20": "4-20ma",
    "rtd": "rtd", "热电阻": "rtd", "rt": "rtd",
    "tc": "tc", "热电偶": "tc",
    "other": "other", "其它": "other", "其他": "other", "其他模拟量": "other",
}
TEMP_MODES = {"rtd", "tc"}

TYPE_WIDTH = {"BOOL": 1, "BYTE": 8, "WORD": 16, "INT": 16,
              "DWORD": 32, "DINT": 32, "REAL": 32}
TYPE_ALIAS = {
    "位": "BOOL", "字节": "BYTE", "字": "WORD", "整数": "INT",
    "双字": "DWORD", "双整数": "DINT", "浮点": "REAL", "实数": "REAL", "float": "REAL",
}

FIELDS = {
    "signal": ("signal", "信号", "信号名", "测点", "点位"),
    "path": ("path", "路径", "采集路径", "通道", "来源"),
    "mode": ("mode", "信号类型", "类型制式", "制式", "信号制式"),
    "type": ("type", "数据类型", "plc类型", "datatype"),
    "raw_low": ("raw_low", "原始下限", "原始低限", "raw_l", "原始值下限"),
    "raw_high": ("raw_high", "原始上限", "原始高限", "raw_h", "原始值上限"),
    "eng_low": ("eng_low", "工程下限", "工程低限", "eng_l", "工程量下限"),
    "eng_high": ("eng_high", "工程上限", "工程高限", "eng_h", "工程量上限"),
    "period": ("period", "周期", "采样周期", "采集周期", "周期ms"),
    "pulse": ("pulse", "最短脉冲", "最短脉冲宽度", "脉冲宽度", "脉冲ms"),
    "time_base": ("time_base", "时间基准", "时钟", "时间源"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def norm_path(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    return PATH_ALIAS.get(s.lower()) or PATH_ALIAS.get(s)


def norm_mode(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    low = s.lower()
    return MODE_ALIAS.get(low) or MODE_ALIAS.get(s)


def norm_type(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    up = s.upper()
    if up in TYPE_WIDTH:
        return up
    return TYPE_ALIAS.get(s.lower()) or TYPE_ALIAS.get(s)


def norm_base(text: str) -> str | None:
    s = (text or "").strip().lower()
    if not s:
        return None
    if s in ("cpu", "plc", "cpu时钟", "plc时钟"):
        return "cpu"
    if s in ("pc", "上位机", "电脑", "pc时钟"):
        return "pc"
    if s in ("none", "无", "没有"):
        return "none"
    return None


def _num(text: str) -> float | None:
    s = (text or "").strip().replace("，", "").replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "对账表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "对账表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        signal = _pick(row, "signal")
        if not signal:
            continue
        out.append({
            "line": i,
            "signal": signal,
            "path": norm_path(_pick(row, "path")),
            "path_raw": _pick(row, "path"),
            "mode": norm_mode(_pick(row, "mode")),
            "mode_raw": _pick(row, "mode"),
            "type": norm_type(_pick(row, "type")),
            "type_raw": _pick(row, "type"),
            "raw_low": _num(_pick(row, "raw_low")),
            "raw_high": _num(_pick(row, "raw_high")),
            "eng_low": _num(_pick(row, "eng_low")),
            "eng_high": _num(_pick(row, "eng_high")),
            "period": _num(_pick(row, "period")),
            "pulse": _num(_pick(row, "pulse")),
            "time_base": norm_base(_pick(row, "time_base")),
        })
    if not out:
        return [], "对账表里没有一行填了信号名"
    # 最短脉冲是信号级属性，同一信号填一次就够——补到缺的行上，
    # 否则同一信号的其它路径会被当成"没给脉冲"进盲区。
    pulse_of: dict[str, float] = {}
    for r in out:
        if r["pulse"] is not None:
            pulse_of.setdefault(r["signal"], r["pulse"])
    for r in out:
        if r["pulse"] is None and r["signal"] in pulse_of:
            r["pulse"] = pulse_of[r["signal"]]
    return out, None


def to_eng(r: dict, raw: float) -> float | None:
    """按通用公式 Ov = (Osh-Osl)*(Iv-Isl)/(Ish-Isl) + Osl 换算。

    官方给的公式就是这一条，0~20 mA 与 4~20 mA 的差别全在 Isl 上
    （0 还是 5530），公式本身不变。
    """
    isl, ish = r["raw_low"], r["raw_high"]
    osl, osh = r["eng_low"], r["eng_high"]
    if None in (isl, ish, osl, osh) or ish == isl:
        return None
    return (osh - osl) * (raw - isl) / (ish - isl) + osl


def deviation(a: dict, b: dict) -> dict | None:
    """两条路径在**同一个原始值**上换算结果的差异。

    同一物理量在 CPU 里的数字是唯一的，所以拿同一个 Iv 去比才有意义。
    探针优先取两条路径量程的**交集**——4~20 mA 那条的 5530 正好落在 0 起点那条
    的量程里，这一点最能说明问题（4 mA 处本该是 0，按 0 起点会显示成满量程的 20%）。
    交集为空时才退回并集，并且只取并集端点与中点。
    """
    lows = [v for v in (a["raw_low"], b["raw_low"]) if v is not None]
    highs = [v for v in (a["raw_high"], b["raw_high"]) if v is not None]
    if not lows or not highs:
        return None
    lo, hi = max(lows), min(highs)
    if lo >= hi:                       # 交集为空，退回并集
        lo, hi = min(lows), max(highs)
    probes = sorted({lo, (lo + hi) / 2, hi})
    worst = None
    for raw in probes:
        va, vb = to_eng(a, raw), to_eng(b, raw)
        if va is None or vb is None:
            continue
        diff = va - vb
        if worst is None or abs(diff) > abs(worst["diff"]):
            worst = {"raw": raw, "a": va, "b": vb, "diff": diff}
    return worst


def _by_signal(rows: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["signal"], []).append(r)
    return groups


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    for r in rows:
        if r["path"] is None:
            add("R0", "ERROR", f"{r['signal']}（第 {r['line']} 行）",
                f"采集路径认不出：{r['path_raw'] or '(空)'}",
                "填 trace / hmi / log / alarm（或 轨迹/触摸屏/数据日志/报警）")
        if r["mode_raw"] and r["mode"] is None:
            add("R0", "ERROR", f"{r['signal']}（第 {r['line']} 行）",
                f"信号类型认不出：{r['mode_raw']}",
                "填 0-20ma / 4-20ma / rtd / tc / other")

    for r in rows:
        if r["path"] is None:
            continue
        subj = f"{r['signal']}·{PATH_ZH[r['path']]}（第 {r['line']} 行）"

        # R11 量程缺失或反了（BOOL 是位信号，没有"量程"这回事，跳过）
        if r["type"] != "BOOL":
            if r["raw_low"] is None or r["raw_high"] is None:
                add("R11", "ERROR", subj, "原始量程没填全",
                    "换算必须有原始上下限，否则算不出工程值")
            elif r["raw_high"] == r["raw_low"]:
                add("R11", "ERROR", subj,
                    f"原始上下限相同（{r['raw_low']}）", "上下限相等等于量程为 0，除零")
            elif r["raw_high"] < r["raw_low"]:
                add("R11", "ERROR", subj,
                    f"原始上限 {r['raw_high']} 小于下限 {r['raw_low']}",
                    "上下限填反了；按反的算出来的值符号是错的")
        if r["eng_low"] is None or r["eng_high"] is None:
            add("R11", "ERROR", subj, "工程量程没填全",
                "没有工程上下限，就不知道这个数字代表多少物理量")
        elif r["eng_high"] < r["eng_low"]:
            add("R11", "ERROR", subj,
                f"工程上限 {r['eng_high']} 小于下限 {r['eng_low']}",
                "上下限填反了（反向仪表才允许这样，需注明）")

        # R9 4~20mA 用了 0 起点
        if r["mode"] == "4-20ma" and r["raw_low"] is not None:
            if abs(r["raw_low"] - RAW_4MA_LOW) > 0.5:
                add("R9", "WARN", subj,
                    f"4~20 mA 信号的原始下限是 {r['raw_low']:.0f}，"
                    f"官方是 {RAW_4MA_LOW}",
                    f"4 mA 对应 {RAW_4MA_LOW}、20 mA 对应 {RAW_20MA_HIGH}。"
                    "按 0 起点换算，低端会偏高、满量程处才正确——"
                    "现场表现就是「高端挺准、低端差一大截」",
                    basis="official", conf="确定")

        # R10 温度模块 10 倍
        if r["mode"] in TEMP_MODES and None not in (r["raw_low"], r["raw_high"],
                                                    r["eng_low"], r["eng_high"]):
            span_raw = r["raw_high"] - r["raw_low"]
            span_eng = r["eng_high"] - r["eng_low"]
            if span_eng and abs(span_raw - TEMP_DIV * span_eng) > 1e-6:
                add("R10", "WARN", subj,
                    f"温度模块读到的是实际温度的 {TEMP_DIV} 倍，"
                    f"但原始量程跨度 {span_raw:g} ≠ {TEMP_DIV}×{span_eng:g}",
                    f"按官方口径，AIW 里的数字应是工程值的 {TEMP_DIV} 倍"
                    f"（如 520 = 52.0 ℃），原始量程应写成 "
                    f"{r['eng_low'] * TEMP_DIV:g}~{r['eng_high'] * TEMP_DIV:g}。"
                    "一处除了 10、一处没除，就差整整十倍",
                    basis="official", conf="确定")

        # R4 / R5 采样周期 vs 最短脉冲（事件路径不适用）
        if r["path"] in POLL_PATHS:
            if r["period"] is None:
                blind.append(f"{r['signal']}·{PATH_ZH[r['path']]} 没给采集周期，R3/R4/R5 未做")
            elif r["period"] <= 0:
                add("R3", "ERROR", subj, f"采集周期 {r['period']:g} ms 不是正数",
                    "周期为 0 或负数没有意义")
            elif r["pulse"] is None:
                blind.append(f"{r['signal']} 没给最短脉冲，R4/R5/R6 未做")
            elif r["pulse"] > 0:
                if r["period"] > r["pulse"]:
                    miss = (1 - r["pulse"] / r["period"]) * 100
                    add("R4", "WARN", subj,
                        f"采集周期 {r['period']:g} ms 长于最短脉冲 "
                        f"{r['pulse']:g} ms，约 {miss:.0f}% 的脉冲会被漏掉",
                        "比周期短的脉冲根本采不到；要么缩短周期，"
                        "要么改用事件触发（报警/沿触发日志）来抓它",
                        basis="inferred", conf="高度可能")
                elif r["period"] > r["pulse"] / 2:
                    add("R5", "WARN", subj,
                        f"采集周期 {r['period']:g} ms 落在最短脉冲 "
                        f"{r['pulse']:g} ms 的 1/2~1 之间",
                        "奈奎斯特边界：时漏时不漏，表现为「有时候抓得到」。"
                        "要稳定抓到，周期需 ≤ 脉冲宽度的 1/2",
                        basis="inferred", conf="高度可能")

    for signal, group in _by_signal(rows).items():
        good = [g for g in group if g["path"]]
        if len(good) < 2:
            if good:
                add("R8", "INFO", signal, "只有一条采集路径，无法对账",
                    "要比较至少需要两条路径（比如触摸屏 + 数据日志）",
                    basis="observed")
            continue

        # R1 量程不一致
        spans = {(g["raw_low"], g["raw_high"], g["eng_low"], g["eng_high"]) for g in good}
        if len(spans) > 1:
            worst = None
            for i in range(len(good)):
                for j in range(i + 1, len(good)):
                    d = deviation(good[i], good[j])
                    if d and (worst is None or abs(d["diff"]) > abs(worst[1]["diff"])):
                        worst = ((good[i], good[j]), d)
            detail = ""
            if worst:
                (ga, gb), d = worst
                detail = (f"；原始值 {d['raw']:g} 处，"
                          f"{PATH_ZH[ga['path']]} 算出 {d['a']:g}、"
                          f"{PATH_ZH[gb['path']]} 算出 {d['b']:g}，"
                          f"差 {d['diff']:g}")
            add("R1", "ERROR", signal,
                f"{len(good)} 条路径的量程不一致（原始或工程上下限不同）{detail}",
                "同一个信号必须用同一套量程换算，否则显示值必然不同；"
                "先把量程统一，再谈谁对谁错",
                basis="observed")

        # R2 类型宽度不一致
        widths = {(g["type"], TYPE_WIDTH.get(g["type"] or "")) for g in good
                  if g["type"] is not None}
        if len({w for _, w in widths}) > 1:
            names = "、".join(f"{PATH_ZH[g['path']]}={g['type']}"
                             for g in good if g["type"] is not None)
            add("R2", "ERROR", signal,
                f"各路径的数据类型宽度不同：{names}",
                "REAL 占 32 位、INT/WORD 占 16 位；按 16 位去读 REAL 只拿到高半字，"
                "显示出来是 1.7e+38 那种大数（细节见 references/hmi-tag-check.md）",
                basis="observed")

        # R3 采样周期相差 ≥ 10 倍
        periods = [(g["path"], g["period"]) for g in good
                   if g["path"] in POLL_PATHS and g["period"]]
        if len(periods) >= 2:
            lo = min(periods, key=lambda x: x[1])
            hi = max(periods, key=lambda x: x[1])
            if lo[1] > 0 and hi[1] / lo[1] >= 10:
                add("R3", "WARN", signal,
                    f"采集周期相差 {hi[1] / lo[1]:.0f} 倍"
                    f"（{PATH_ZH[lo[0]]} {lo[1]:g} ms vs "
                    f"{PATH_ZH[hi[0]]} {hi[1]:g} ms）",
                    "周期差一个数量级时，两条曲线看起来「一个跟得上、一个跟不上」，"
                    "这不是谁坏了；对账前先统一到同一周期，或只比趋势不比瞬时值",
                    basis="inferred", conf="高度可能")

        # R6 事件路径能看到、轮询路径看不到
        events = [g for g in good if g["path"] in EVENT_PATHS]
        polls = [g for g in good if g["path"] in POLL_PATHS and g["period"]]
        if events and polls:
            worst_poll = max(polls, key=lambda g: g["period"])
            pulse = next((g["pulse"] for g in good if g["pulse"] is not None), None)
            if pulse is not None and pulse > 0 and pulse < worst_poll["period"]:
                add("R6", "WARN", signal,
                    f"最短脉冲 {pulse:g} ms 短于{PATH_ZH[worst_poll['path']]}的采集周期 "
                    f"{worst_poll['period']:g} ms",
                    "报警是事件驱动、轮询是周期性读「最新值」，所以会出现"
                    "「报警历史里有、画面上没亮过」。别据此判定报警丢了",
                    basis="inferred", conf="高度可能")

        # R7 时间基准不一致
        bases = {(g["time_base"]) for g in good if g["time_base"] is not None}
        if len(bases) > 1:
            names = "、".join(f"{PATH_ZH[g['path']]}={g['time_base']}"
                             for g in good if g["time_base"] is not None)
            add("R7", "WARN", signal,
                f"各路径的时间基准不同：{names}",
                "CPU 时钟与 PC 时钟没对时，CSV 的时间列和 Trace 的时间轴会整体错位；"
                "先对时再谈「为什么同一时刻的值不一样」",
                basis="observed")

    return findings, blind


def plan(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        lo, hi = r["raw_low"], r["raw_high"]
        out.append({
            "signal": r["signal"], "path": r["path"],
            "mode": r["mode"], "type": r["type"],
            "raw": f"{lo:g}~{hi:g}" if lo is not None and hi is not None else "—",
            "eng": (f"{r['eng_low']:g}~{r['eng_high']:g}"
                    if r["eng_low"] is not None and r["eng_high"] is not None else "—"),
            "period": r["period"], "pulse": r["pulse"],
            "time_base": r["time_base"],
        })
    return out


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["同一信号的采集侧对账（离线）", "=" * 44,
             f"{len({r['signal'] for r in rows})} 个信号 / {len(rows)} 条路径；"
             f"发现 {len(findings)} 条"]
    if rows:
        head = [("信号", 10, False), ("路径", 8, False), ("制式", 8, False),
                ("类型", 6, False), ("原始量程", 14, False), ("工程量程", 12, False),
                ("周期", 7, True), ("最短脉冲", 8, True)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            cells = [(r["signal"], 10, False),
                     (PATH_ZH.get(r["path"] or "", "?"), 8, False),
                     (r["mode"] or "—", 8, False),
                     (r["type"] or "—", 6, False),
                     (r["raw"], 14, False), (r["eng"], 12, False),
                     (f"{r['period']:g}" if r["period"] else "—", 7, True),
                     (f"{r['pulse']:g}" if r["pulse"] else "—", 8, True)]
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
    lines += ["", "换算公式（官方）：Ov = (Osh-Osl)*(Iv-Isl)/(Ish-Isl) + Osl",
              f"  0~20 mA → 0~{RAW_20MA_HIGH}；4~20 mA → {RAW_4MA_LOW}~{RAW_20MA_HIGH}；"
              f"热电阻/热电偶读数是实际温度的 {TEMP_DIV} 倍",
              "", "边界："]
    for _b in BOUNDARY:
        lines.append(f"  · {_b}")
    return "\n".join(lines)


DEMO = """信号,路径,信号类型,数据类型,原始下限,原始上限,工程下限,工程上限,周期,最短脉冲,时间基准
炉温,触摸屏,rtd,REAL,0,1000,0,100,1000,200,cpu
炉温,数据日志,rtd,REAL,0,1000,0,100,60000,200,cpu
炉温,Trace,rtd,REAL,0,1000,0,100,1,200,cpu
管网压力,触摸屏,4-20ma,REAL,0,27648,0,1.6,1000,300,cpu
管网压力,数据日志,4-20ma,REAL,5530,27648,0,1.6,10000,300,cpu
启停信号,触摸屏,,BOOL,,,0,1,1000,200,pc
启停信号,报警,,BOOL,,,0,1,,200,cpu
"""


def render_scale(mode: str, eng_low: float, eng_high: float, raw: float) -> str:
    base = {"raw_low": 0.0, "raw_high": float(RAW_20MA_HIGH),
            "eng_low": eng_low, "eng_high": eng_high}
    right = dict(base)
    if mode == "4-20ma":
        right["raw_low"] = float(RAW_4MA_LOW)
    elif mode in TEMP_MODES:
        right["raw_high"] = float(TEMP_DIV) * (eng_high - eng_low) + eng_low * TEMP_DIV
        base["raw_high"] = right["raw_high"]
    v0 = to_eng(base, raw)
    v1 = to_eng(right, raw)
    lines = [f"单点换算（原始值 {raw:g} → 工程值）", "=" * 40,
             f"按 0 起点  ({base['raw_low']:g}~{base['raw_high']:g}) → {v0:g}"]
    if mode == "4-20ma":
        lines.append(f"按 5530 起点（{right['raw_low']:g}~{right['raw_high']:g}）→ {v1:g}"
                     f"　← 4~20 mA 的正解")
        if v1:
            lines.append(f"两者相差 {v0 - v1:g}（占满量程 "
                         f"{abs(v0 - v1) / (eng_high - eng_low) * 100:.1f}%）")
        lines += ["", "为什么低端差得最多：4 mA 对应 5530，而按 0 起点算时",
                  "5530 已经走到了量程的 20%，满量程 27648 处两条线又重合。",
                  "所以现场看到的是「高端挺准、低端差一大截」。"]
    elif mode in TEMP_MODES:
        lines += ["", f"温度模块读到的数字是实际温度的 {TEMP_DIV} 倍，",
                  f"所以原始上限应是 {right['raw_high']:g}（= {TEMP_DIV} × "
                  f"{eng_high - eng_low:g}）。",
                  "原始量程按 10 倍填、工程量程按实际填，公式自己会把 10 除掉。"]
    else:
        lines.append(f"（{mode} 模式没有零点偏移，0 起点即正解）")
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自 `references/acq-reconcile.md` 第六节——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "只算采集这一层：不算程序逻辑、不算传感器精度、不算模块本身的转换误差（那是硬件指标）",
    "偏差是算出来的，不是实测的：含义是「按你填的量程算会差多少」，不是「我测到差多少」",
    "不知道就不查：没给周期时那几条不做，没给最短脉冲时那几条也不做",
    "有几项没做时退出码是 2，表示没查出问题但有没做的，不是通过",
    "只有一条路径时无法对账，只报一条提示，不猜另一条路径的值",
    "采样定理那几条是信号处理常识、不是西门子文档，据此给的是「可能漏采」的推断",
]


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["采集侧对账 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：两条路径（触摸屏与 PLC）读同一个信号时的量程换算差异、",
              "    采集周期与最短脉冲的匹配、奈奎斯特边界提示、原始值范围。", ""]
    lines += ["判据码见 `references/acq-reconcile.md` 的表（R 系列）。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有几项没做（不是通过）/ 3 输入错",
              "只读离线：不连 PLC、不读真实组态、不写任何文件。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="同一信号的采集侧对账（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="能做什么、到哪儿为止（边界与退出码）")
    sub.add_parser("demo", help="打印示例对账表 CSV")

    s = sub.add_parser("scale", help="单点换算（4~20mA 的 5530 起点对比）")
    s.add_argument("--mode", default="4-20ma",
                   help="0-20ma / 4-20ma / rtd / tc（默认 4-20ma）")
    s.add_argument("--eng", default="0,100", help="工程下限,工程上限（默认 0,100）")
    s.add_argument("--raw", type=float, required=True, help="要换算的原始值")

    p = sub.add_parser("check", help="核对采集对账表")
    p.add_argument("table", help="对账表 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0

    if args.cmd == "scale":
        mode = norm_mode(args.mode)
        if mode is None:
            print(f"信号类型认不出：{args.mode}；可用 0-20ma / 4-20ma / rtd / tc",
                  file=sys.stderr)
            return 3
        parts = [x.strip() for x in args.eng.split(",")]
        if len(parts) != 2:
            print("--eng 要写成 下限,上限", file=sys.stderr)
            return 3
        try:
            lo, hi = float(parts[0]), float(parts[1])
        except ValueError:
            print(f"--eng 不是数字：{args.eng}", file=sys.stderr)
            return 3
        if hi == lo:
            print("--eng 上下限不能相等", file=sys.stderr)
            return 3
        print(render_scale(mode, lo, hi, args.raw))
        return 0

    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows)
    stats = plan(rows)

    if args.json:
        print(json.dumps({"rows": stats, "findings": findings, "blind": blind,
                          "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(render(findings, stats, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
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
