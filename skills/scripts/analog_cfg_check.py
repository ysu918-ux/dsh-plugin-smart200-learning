#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""analog_cfg_check.py — 模拟量输入通道组态核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：S7-200 SMART 的模拟量输入**量程是在系统块里组态的，不是拨码**，
而组态规则里有两条最容易踩、又完全离线可查的：

  1. **两个通道一组**。官方原话："偶数编号通道所选的类型同样适用于对应的奇数编号通道：
     通道 0 选定的类型也会应用于通道 1，通道 2 选定的类型也会应用于通道 3。"
     所以"我只把通道 1 设成电流"这件事根本做不到——它会连带改掉通道 0。
  2. **电流型只有 0-20mA 一档**。官方列的取值范围是 ±2.5V / ±5V / ±10V / 0-20mA，
     **没有 4-20mA 选项**。所以 4~20mA 传感器必须按 0-20mA 组态，
     靠程序里 5530 这个起点去换算（见 references/acq-reconcile.md）。

再叠一条 RTD 的差异：**热电阻模块是逐通道组态的**（电阻/热敏电阻 × 2/3/4 线制），
和 AE 模块的"两通道一组"正好相反。两个模块的规则混着记，一定会配错。

它查这些（G 系列，通道组态）：
  G0 通道号或信号类型认不出
  G1 AE 模块同一通道组（0/1、2/3、4/5、6/7）信号类型不一致
  G2 AE 模块同一通道组量程不一致
  G3 AE 模块被填了热电阻类型
  G4 RTD 模块被填了电压/电流类型
  G5 电流型量程不是 0-20mA（官方电流只有这一档）
  G6 电压型量程不在 ±2.5/±5/±10V 里
  G7 传感器是 4~20mA，但程序换算的原始下限不是 5530
  G8 抑制频率不是 50 Hz（中国工频）
  G9 平滑设成"强"且信号变化很快（会掩盖短脉冲）
  G10 电阻型（2/3/4 线）却组态了温度标定
  G11 两线制热电阻（精度低于三/四线制，只提示）
  G12 AE 模块被填了温度标定（AE 根本没有这一项）
  G13 热敏电阻型没填温度标定（读数没有单位解释）

它查这些（H 系列，报警与断线诊断 —— v5.38.0 补）：
  H0 报警项认不出
  H1 AE 模块填了「断路」（官方 AE 报警只有三项，没有断路）
  H2 「用户电源」写在通道节点（官方在「模块参数」节点组态）
  H3 该通道报警全部禁用（超限与断线都不会报）
  H4 平滑设成「强」又开了超限报警（强平滑会削峰）
  H5 传感器是 4~20mA 却没开超下限报警（断线时读数接近 0，只能靠它发现）
  H6 热电阻没开断路报警（断线时读数可能是个看似合理的值）
  H7 整张表没有「报警」列（H 系列整块没执行，只提示，不算通过也不算盲区）

用法：
  python analog_cfg_check.py demo
  python analog_cfg_check.py map
  python analog_cfg_check.py check 通道组态.csv
  python analog_cfg_check.py check 通道组态.csv --json

CSV 列（一行一个通道，表头可用中文别名，顺序随意）：
  module / 模块            必填：位置或型号，如 em0 / AE08 / AR02
  channel / 通道           必填：0~7
  kind / 信号类型          选填：电压电流 / 热电阻（能从型号猜出来时可省）
  range / 量程             选填：±2.5V / ±5V / ±10V / 0-20mA
  rtd_type / RTD类型       选填：电阻4线 / 电阻3线 / 电阻2线 / 热敏电阻3线 …
  unit / 标定              选填：摄氏度 / 华氏
  rejection / 抑制         选填：10 / 50 / 60 / 400（Hz）
  smoothing / 平滑         选填：无 / 弱 / 中 / 强
  sensor / 传感器制式      选填：4-20mA / 0-20mA / 0-10V / Pt100 …
  prog_raw_low / 程序原始下限   选填，程序里换算用的起点
  pulse / 最短脉冲 ms      选填，用于判断平滑是否掩盖
  alarm / 报警             选填：超上限 / 超下限 / 断路 / 用户电源 / 无（多个用 ; 分隔）

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做模拟量输入**（AE / AR 系列）。
      · **模拟量输出（AQ）不判**——官方《模拟量输出》那一页的正文实际是
        《数字量输出》的内容（页面串了），拿不到 AQ 的组态项，不猜。
      · **热电偶模块（AT）不判**——官方门户里没有这一页
        （`TC.html` / `TC_input.html` / `Thermocouple.html` 三个地址都是「网页不存在」，
        站内检索也只回到《模拟量输入》与《RTD 模拟量输入》两页），不猜。
      · 组态表里**没有「报警」列**时，H 系列整块不执行，会明确提示一句，不装作查过。
      传感器到底接的是什么、接线端子对不对，离线看不到。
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
CHECK_CODES = ("G0", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9",
                "G10", "G11", "G12", "G13", "H0", "H1", "H2", "H3", "H4",
                "H5", "H6", "H7")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只做模拟量输入（AE / AR 系列）：AQ 的组态项不判——官方《模拟量输出》那一页的正文实际是《数字量输出》的内容（页面串了），拿不到就不猜；换算与量程另见 aq_check.py",
    "AT 热电偶模块不判：官方门户里没有这一页（TC.html / TC_input.html / Thermocouple.html 三个地址都是「网页不存在」）",
    "组态表里没有「报警」列时 H 系列整块不执行，会明确打一条 H7 提示（这是「这一维没提供」，不是「查过了没问题」）",
    "传感器实际接的是什么、端子接对没有，离线看不到：只比「组态写的」与「程序假设的」",
    "抑制 / 平滑 / 标定这些项没填就不判，不拿默认值猜",
]

# 官方口径（西门子下载中心「模拟量输入」/「RTD 模拟量输入」）
VOLT_RANGES = {"2.5", "5", "10"}       # ±2.5V / ±5V / ±10V
CURR_RANGE = "0-20"                     # 电流型只有 0-20mA 一档
RAW_4MA_LOW = 5530                      # 4mA 对应的原始值（4~20mA 靠程序换算）
REJECTION_HZ = {"10", "50", "60", "400"}
SMOOTH_LEVELS = ("无", "弱", "中", "强")
RTD_WIRES = {"2": "两线制", "3": "三线制", "4": "四线制"}

# 报警项：AE 与 RTD 不一样，这是本节最容易判反的一条
ALARM_AE = ("超上限", "超下限", "用户电源")          # 官方 AE 报警只有这三项
ALARM_RTD = ("断路", "超上限", "超下限", "用户电源")  # RTD 多一项「断路」
ALARM_ALIAS = {
    "超上限": "超上限", "超出上限": "超上限", "上限": "超上限", "上溢": "超上限",
    "超上限报警": "超上限",
    "超下限": "超下限", "超出下限": "超下限", "下限": "超下限", "下溢": "超下限",
    "超下限报警": "超下限",
    "断路": "断路", "断线": "断路", "开路": "断路", "断开": "断路",
    "用户电源": "用户电源", "电源": "用户电源", "24v": "用户电源", "用户电源报警": "用户电源",
}
ALARM_NONE = {"无", "禁用", "关闭", "关", "否", "none", "off", "-", "—"}
ALARM_SPLIT = re.compile(r"[;；,，/、|]+")
# AE 模块两通道一组：偶数通道决定奇数通道
GROUP_SIZE = 2
LINE_50HZ = "50"

KIND_ALIAS = {
    "电压电流": "ae", "电压/电流": "ae", "ae": "ae", "电压": "ae", "电流": "ae",
    "rtd": "rtd", "热电阻": "rtd", "电阻": "rtd",
    "tc": "tc", "热电偶": "tc",
}
FIELDS = {
    "module": ("module", "模块", "位置", "模块位置", "槽位"),
    "channel": ("channel", "通道", "通道号", "ch"),
    "kind": ("kind", "信号类型", "类型", "模块类型"),
    "range": ("range", "量程", "取值范围", "范围"),
    "rtd_type": ("rtd_type", "rtd类型", "热电阻类型", "接线方式"),
    "unit": ("unit", "标定", "温度标定", "单位"),
    "rejection": ("rejection", "抑制", "抑制频率", "工频"),
    "smoothing": ("smoothing", "平滑", "平滑等级"),
    "sensor": ("sensor", "传感器", "传感器制式", "信号制式"),
    "prog_raw_low": ("prog_raw_low", "程序原始下限", "原始下限", "程序起点"),
    "pulse": ("pulse", "最短脉冲", "脉冲宽度", "脉冲ms"),
    "alarm": ("alarm", "报警", "报警组态", "报警项", "启用报警"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def norm_kind(text: str, module: str = "") -> str | None:
    """信号类型。没填就按型号前缀猜：AE→ae、AR→rtd、AT→tc。

    型号不一定写在模块列开头——常见写法是 `em0 AE08`、`模块1 AR02`，
    槽位号在前、型号在后。所以不能 `^AE` 死锚开头，得在整串里找
    "AE/AR/AT 后面跟数字"这个型号特征（左边不能紧贴字母，避免误吞别的词）。
    """
    s = (text or "").strip()
    if s:
        low = s.lower()
        return KIND_ALIAS.get(low) or KIND_ALIAS.get(s)
    up = (module or "").upper()
    for prefix, kind in (("AE", "ae"), ("AR", "rtd"), ("AT", "tc")):
        if re.search(rf"(?<![A-Z]){prefix}\d", up):
            return kind
    return None


def norm_range(text: str) -> str | None:
    """量程 → '2.5' / '5' / '10' / '0-20'。认 ±2.5V、+/-5v、0~20mA 这些写法。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if "20" in s and ("ma" in s or "毫安" in s):
        return CURR_RANGE
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m and ("v" in s or "伏" in s):
        v = m.group(1)
        return v if v in VOLT_RANGES else f"?{v}"
    return None


def norm_rtd(text: str) -> tuple[str, str] | None:
    """RTD 类型 → (种类, 线制)。种类：电阻 / 热敏电阻。"""
    s = (text or "").strip()
    if not s:
        return None
    kind = "热敏电阻" if ("热敏" in s or "thermistor" in s.lower()) else "电阻"
    m = re.search(r"([234])", s)
    if not m:
        return None
    return kind, m.group(1)


def norm_rejection(text: str) -> str | None:
    s = (text or "").strip().lower().replace("hz", "").strip()
    if not s:
        return None
    return s if s in REJECTION_HZ else f"?{s}"


def norm_smoothing(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    if s in SMOOTH_LEVELS:
        return s
    low = s.lower()
    return {"none": "无", "weak": "弱", "medium": "中", "strong": "强"}.get(low)


def norm_alarm(text: str) -> tuple[set[str], str] | None:
    """报警项 → (已识别的集合, 认不出的原文)。

    `None` 表示「没填」（空单元格）。填了「无/禁用」返回 `(set(), "")`，
    与「没填」是两件事——前者是明确禁用，后者是这一维没提供。
    多个报警用 `;` `,` `/` `、` `|` 分隔都认。
    """
    s = (text or "").strip()
    if not s:
        return None
    if s.lower() in ALARM_NONE:
        return set(), ""
    got: set[str] = set()
    bad: list[str] = []
    for part in ALARM_SPLIT.split(s):
        p = part.strip()
        if not p:
            continue
        low = p.lower()
        if low in ALARM_NONE:
            continue
        key = ALARM_ALIAS.get(low) or ALARM_ALIAS.get(p)
        if key:
            got.add(key)
        else:
            bad.append(p)
    return got, "、".join(bad)


def _num(text: str) -> float | None:
    s = (text or "").strip().replace(",", "")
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
        return [], "组态表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "组态表没有数据行（只有表头？）"
    # 表头里到底有没有「报警」这一列——决定了 H 系列是「没查」还是「查过」
    headers = [h.strip().lower() for h in (rows[0].keys() if rows else []) if h]
    has_alarm_col = any(a.lower() in headers for a in FIELDS["alarm"])
    out = []
    for i, row in enumerate(rows, start=2):
        module = _pick(row, "module")
        ch_raw = _pick(row, "channel")
        if not module and not ch_raw:
            continue
        out.append({
            "line": i,
            "module": module or "—",
            "channel": int(ch_raw) if ch_raw.isdigit() else None,
            "channel_raw": ch_raw,
            "kind": norm_kind(_pick(row, "kind"), module),
            "kind_raw": _pick(row, "kind"),
            "range": norm_range(_pick(row, "range")),
            "range_raw": _pick(row, "range"),
            "rtd": norm_rtd(_pick(row, "rtd_type")),
            "rtd_raw": _pick(row, "rtd_type"),
            "unit": _pick(row, "unit"),
            "rejection": norm_rejection(_pick(row, "rejection")),
            "smoothing": norm_smoothing(_pick(row, "smoothing")),
            "sensor": _pick(row, "sensor"),
            "prog_raw_low": _num(_pick(row, "prog_raw_low")),
            "pulse": _num(_pick(row, "pulse")),
            "alarm_raw": _pick(row, "alarm"),
            "alarm": norm_alarm(_pick(row, "alarm")),
            "alarm_col": has_alarm_col,
        })
    if not out:
        return [], "组态表里没有一行填了模块或通道"
    return out, None


def is_4_20(sensor: str) -> bool:
    s = (sensor or "").replace(" ", "").lower()
    return "4" in s and "20" in s and ("ma" in s or "毫安" in s)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    for r in rows:
        subj = f"{r['module']} 通道 {r['channel_raw'] or '?'}（第 {r['line']} 行）"

        if r["channel"] is None:
            add("G0", "ERROR", subj, f"通道号认不出：{r['channel_raw'] or '(空)'}",
                "填 0~7；通道号决定它属于哪个通道组（0/1、2/3…）")
        elif r["channel"] < 0:
            add("G0", "ERROR", subj, f"通道号 {r['channel']} 不是自然数",
                "通道号从 0 开始")
        if r["kind"] is None:
            add("G0", "ERROR", subj,
                f"信号类型认不出：{r['kind_raw'] or '(空)'}",
                "填「电压电流」或「热电阻」；也可以让模块型号带前缀（AE/AR/AT）自动判")
            continue
        if r["kind"] == "tc":
            blind.append(f"{subj} 是热电偶模块，组态规则本轮未取得可引用页面，G 系列未判")
            continue

        # G3 / G4 类型与模块种类不符
        if r["kind"] == "ae":
            if r["rtd"] is not None:
                add("G3", "ERROR", subj,
                    f"电压/电流模块却填了热电阻类型：{r['rtd_raw']}",
                    "AE 模块只组态电压/电流量程，没有 RTD 线制这回事")
            if r["unit"]:
                add("G12", "ERROR", subj,
                    f"电压/电流模块却填了温度标定：{r['unit']}",
                    "官方 AE 页的组态项只有类型、量程、抑制、平滑、报警，"
                    "**没有温度标定**；标定是 RTD 页才有的项。"
                    "填在这里说明这一行抄串了，或者本意是测温却选错了模块")
            # G5 电流量程只有 0-20mA 一档
            if re.search(r"4\s*[-~～]\s*20", r["range_raw"] or ""):
                add("G5", "WARN", subj,
                    f"量程写的是 {r['range_raw']}，但官方电流量程只有 0-20mA 一档",
                    "4~20mA 传感器照样按 0-20mA 组态，靠程序里 5530 这个起点换算；"
                    "组态里没有 4-20mA 可选项",
                    basis="official", conf="确定")
            # G6 量程
            if r["range"] is None:
                if r["range_raw"]:
                    add("G6", "ERROR", subj, f"量程认不出：{r['range_raw']}",
                        "填 ±2.5V / ±5V / ±10V / 0-20mA")
            elif r["range"].startswith("?"):
                add("G6", "ERROR", subj,
                    f"电压量程 {r['range'][1:]}V 不在 ±2.5/±5/±10V 里",
                    "官方只给这三档电压量程；填别的值模块根本不认")
        else:
            if r["range"] is not None:
                add("G4", "ERROR", subj,
                    f"热电阻模块却填了电压/电流量程：{r['range_raw']}",
                    "AR 模块逐通道选的是线制（电阻/热敏电阻 × 2/3/4 线），不是电压电流量程")
            if r["rtd"] is None and r["rtd_raw"]:
                add("G0", "ERROR", subj,
                    f"RTD 类型认不出：{r['rtd_raw']}",
                    "写「电阻4线」「电阻3线」「电阻2线」「热敏电阻3线」这类")
            if r["rtd"] and r["rtd"][0] == "电阻" and r["unit"]:
                add("G10", "WARN", subj,
                    f"电阻型（{RTD_WIRES[r['rtd'][1]]}）同时填了温度标定：{r['unit']}",
                    "官方明注：电阻 2/3/4 线制无法组态温度系数和温度标定。"
                    "软件里这两项不可能同时选上——要么这份组态抄错了，"
                    "要么本意就是测温，那类型得选「热敏电阻」那几档"
                    "（或改用热电偶模块），而不是「电阻」",
                    basis="official", conf="高度可能")
            if r["rtd"] and r["rtd"][0] == "热敏电阻" and not r["unit"]:
                add("G13", "WARN", subj, "热敏电阻型没填温度标定",
                    "官方 RTD 页的标定只有「摄氏度」与「华氏」两项。"
                    "热敏电阻是测温的，不选标定，读回来的数就没有单位解释——"
                    "而电阻型反过来是**不能**选标定（G10），两者别弄反",
                    basis="official", conf="高度可能")
            if r["rtd"] and r["rtd"][1] == "2":
                add("G11", "INFO", subj, "两线制热电阻",
                    "官方：三线制或四线制可补偿线路电阻，测量精度显著更高；"
                    "两线制只在引线很短、精度要求不高时用",
                    basis="official")

        # G7 4~20mA 的起点
        if is_4_20(r["sensor"]) and r["prog_raw_low"] is not None:
            if abs(r["prog_raw_low"] - RAW_4MA_LOW) > 0.5:
                add("G7", "ERROR", subj,
                    f"传感器是 4~20mA，但程序换算的原始下限是 "
                    f"{r['prog_raw_low']:g}（应为 {RAW_4MA_LOW}）",
                    "组态里电流型只有 0-20mA 一档，4mA 对应的是 5530；"
                    "按 0 起点换算，低端会偏高、满量程处才对——"
                    "现场表现就是「高端准、低端差一大截」")
        elif is_4_20(r["sensor"]) and r["prog_raw_low"] is None:
            blind.append(f"{subj} 传感器是 4~20mA，但没给程序原始下限，G7 未判")

        # G8 抑制频率（没填就不判——不是每个工程都记了这一项）
        if r["rejection"] is None:
            pass
        elif r["rejection"].startswith("?"):
            add("G8", "WARN", subj,
                f"抑制频率 {r['rejection'][1:]} Hz 不在 10/50/60/400 里",
                "官方只给这四个频率点", basis="official")
        elif r["rejection"] != LINE_50HZ:
            add("G8", "WARN", subj,
                f"抑制频率设成 {r['rejection']} Hz",
                "国内工频是 50 Hz，抑制点设成 10/60/400 会放走工频干扰或压掉有用信号；"
                "只有现场确实是 60 Hz 电网才选 60",
                basis="inferred", conf="高度可能")

        # G9 平滑 + 短脉冲
        if r["smoothing"] == "强" and r["pulse"] is not None and r["pulse"] > 0:
            add("G9", "WARN", subj,
                f"平滑设成「强」，而信号最短脉冲只有 {r['pulse']:g} ms",
                "强平滑会在多个周期上取平均，把短脉冲抹平；"
                "要抓瞬变就调弱或无，要稳定读数才用强",
                basis="inferred", conf="高度可能")

        # ---- H 系列：报警与断线诊断（v5.38.0 补） ----
        if r["alarm_col"] and r["kind"] in ("ae", "rtd"):
            al = r["alarm"]
            if al is None:
                blind.append(f"{subj} 没填报警组态，H 系列未判")
            else:
                got, bad = al
                if bad:
                    add("H0", "ERROR", subj, f"报警项认不出：{bad}",
                        "官方只给四项：超上限 / 超下限 / 断路 / 用户电源"
                        "（AE 模块没有「断路」）；填「无」表示全部禁用，多个用 ; 分隔")
                allowed = ALARM_AE if r["kind"] == "ae" else ALARM_RTD
                extra = got - set(allowed)
                if "断路" in extra:
                    add("H1", "ERROR", subj,
                        "AE 模块填了「断路」报警，但官方 AE 报警只有三项",
                        "《模拟量输入》页列的报警是 超出上限 / 超出下限 / 用户电源，"
                        "**没有断路**；只有 RTD 多一项「断路」——因为热电阻模块会向 "
                        "I+/I- 输出恒定电流，断线才测得出来。AE 接的是外部变送器的"
                        "电压/电流信号，模块不输出激励，所以没有断线检测，软件里也勾不上")
                    extra = extra - {"断路"}
                if extra:
                    add("H0", "ERROR", subj,
                        f"报警项不属于该模块类型：{'、'.join(sorted(extra))}",
                        "按模块类型只认对应的那几项")
                if "用户电源" in got:
                    add("H2", "ERROR", subj, "「用户电源」报警写在了通道节点",
                        "官方：用户电源报警在系统块「模块参数」(Module Parameters) 节点"
                        "组态，**不在通道组态里**。写在通道表里说明这一项抄错了位置，"
                        "在通道下拉框里根本找不到它")
                if not got:
                    add("H3", "WARN", subj, "该通道所有报警都是禁用状态",
                        "超限不报、断线也不报，程序里拿不到任何报警位——"
                        "现场抱怨「超限了 PLC 没反应」多半就是这里没勾")
                if r["smoothing"] == "强" and ({"超上限", "超下限"} & got):
                    add("H4", "WARN", subj,
                        "平滑设成「强」，同时开了超上限/超下限报警",
                        "强平滑是把组态周期数内的值取平均再送给程序，尖峰会被抹平，"
                        "超限报警可能一直不触发。要抓超限就把平滑调弱或关掉，"
                        "或把报警阈值留出余量",
                        basis="inferred", conf="高度可能")
                if is_4_20(r["sensor"]) and "超下限" not in got:
                    add("H5", "WARN", subj,
                        "传感器是 4~20mA，却没开「超下限」报警",
                        "4~20mA 断线时回路电流掉到 0，模块读回来接近 0 或负值——"
                        "这不是「温度很低」，是断线。不开超下限报警，程序只能看到一个"
                        "「看起来正常但偏小」的数。这是 4~20mA 唯一能间接发现断线的办法",
                        basis="inferred", conf="高度可能")
                if r["kind"] == "rtd" and "断路" not in got:
                    add("H6", "INFO", subj, "热电阻没开「断路」报警",
                        "官方 RTD 报警含「断路」，这是热电阻特有的断线检测。"
                        "不开的话，断线时读回来的可能是个看似合理的值，靠人眼看数据"
                        "发现不了",
                        basis="official")

    # G1 / G2 通道成组（只对 AE 模块，官方：偶数通道决定奇数通道）
    # 分组时**不按 kind 过滤**：同一组里一条填"电压电流"、一条填"热电阻"，
    # 本身就是表抄错了，得让 G1 报出来。若先按 kind 过滤，G1 永远触发不了。
    groups: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        if r["channel"] is None or r["channel"] < 0 or r["kind"] is None:
            continue
        groups.setdefault((r["module"], r["channel"] // GROUP_SIZE), []).append(r)

    for (module, gidx), members in groups.items():
        chs = sorted(m["channel"] for m in members)
        label = f"{module} 通道组 {gidx * GROUP_SIZE}/{gidx * GROUP_SIZE + 1}"
        kinds = {m["kind"] for m in members}
        if len(kinds) > 1:
            add("G1", "ERROR", label,
                f"组内信号类型不一致（涉及通道 {'、'.join(str(c) for c in chs)}）",
                "官方：两个通道一组，偶数通道选的类型同样适用于对应的奇数通道。"
                "同组不可能一个是电压电流、一个是热电阻——这份组态抄错了",
                basis="official", conf="确定")
            continue
        if kinds != {"ae"}:
            continue          # 纯 RTD 组是逐通道的，不套成组规则
        ranges = {m["range"] for m in members if m["range"] is not None}
        if len(ranges) > 1:
            add("G2", "ERROR", label,
                f"组内量程不一致：{'、'.join(sorted(str(x) for x in ranges))}",
                "同组的类型和量程是绑在一起的，改一个就改了整组",
                basis="official", conf="确定")

    if rows and not any(r["alarm_col"] for r in rows):
        add("H7", "INFO", "整张表",
            "没有「报警」列，H 系列（报警与断线诊断）没有检查",
            "要看报警，就把系统块「模拟量输入 / RTD 模拟量输入」里的报警勾选"
            "抄成一列，多项用 ; 分隔（如「超上限;超下限」）；"
            "填「无」表示明确全部禁用，与「没填」不是一回事")

    return findings, blind


def render_map() -> str:
    L = ["模拟量通道组态速查（系统块 → 模拟量输入 / RTD 模拟量输入）", "=" * 56, ""]
    L += ["一、通道类型与量程",
          "  AE（电压/电流）：**两个通道一组**，偶数通道的类型与量程同样适用于奇数通道",
          "    电压量程只有 ±2.5V / ±5V / ±10V；电流量程只有 **0-20mA**（没有 4-20mA 档）",
          "    不同通道组可以接不同信号类型",
          "  RTD（热电阻）：**逐通道**选类型，六项 —— 电阻 / 热敏电阻 × 4 线 / 3 线 / 2 线",
          ""]
    L += ["二、报警项对照（本节最容易判反的一条）", ""]
    L.append("  " + _pad("模块", 8) + _pad("断路", 8) + _pad("超上限", 8)
             + _pad("超下限", 10) + "用户电源")
    L.append("  " + _pad("AE", 8) + _pad("无", 8) + _pad("有", 8)
             + _pad("有", 10) + "有（模块参数节点）")
    L.append("  " + _pad("RTD", 8) + _pad("有", 8) + _pad("有", 8)
             + _pad("有", 10) + "有（模块参数节点）")
    L += ["",
          "  → **「断路」只有 RTD 有**。RTD 模块向 I+/I- 输出恒定电流，断线才测得出来；",
          "    AE 接的是外部变送器的电压/电流信号，模块不输出激励，所以没有断线检测。",
          "  → **「用户电源」不在通道节点**，它在系统块「模块参数」节点组态。",
          "    在通道下拉框里找它，永远找不到。", ""]
    L += ["三、温度标定（只对 RTD 的测温类型有效）", ""]
    L.append("  " + _pad("模块 / 类型", 24) + _pad("能否选标定", 12) + "说明")
    for a, b, c in (("AE（电压/电流）", "不能", "AE 页的组态项里没有标定"),
                    ("RTD 电阻 2/3/4 线", "不能", "官方：无法组态温度系数与温度标定"),
                    ("RTD 热敏电阻 2/3/4 线", "应当选", "测温用，不选就没有单位解释")):
        L.append("  " + _pad(a, 24) + _pad(b, 12) + c)
    L += ["", "  标定只有两项：**摄氏度 / 华氏**。", ""]
    L += ["四、抑制与平滑",
          "  抑制：**10 / 50 / 60 / 400 Hz**（国内工频 50 Hz，选别的会放走工频干扰）",
          "  平滑：**无 / 弱 / 中 / 强**——强平滑是取平均，尖峰会没，超限报警可能不触发",
          ""]
    L += ["五、四个最容易判反的点",
          "  1. **AE 没有「断路」报警**。它是三项，不是四项；软件里也勾不上。",
          "  2. **「用户电源」在「模块参数」节点**，不在通道节点。",
          "  3. **电阻型不能选标定、热敏电阻型应当选标定**——两者正好相反。",
          "  4. **4~20mA 的断线只能靠「超下限」间接发现**：断线时电流掉到 0，",
          "     读回来是个「看起来正常但偏小」的数，不是错误码。", ""]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["模拟量输入通道组态核对（离线）", "=" * 44,
             f"{len(rows)} 个通道；发现 {len(findings)} 条"]
    if rows:
        head = [("模块", 8, False), ("通道", 5, True), ("类型", 8, False),
                ("量程", 8, False), ("RTD/线制", 12, False),
                ("抑制", 6, True), ("平滑", 6, False), ("报警", 16, False)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            rng = r["range"]
            if rng == CURR_RANGE:
                rng = "0-20mA"
            elif rng and rng.startswith("?"):
                rng = f"?{rng[1:]}V"
            elif rng:
                rng = f"±{rng}V"
            else:
                rng = "—"
            rtd = (f"{r['rtd'][0]}{RTD_WIRES[r['rtd'][1]]}" if r["rtd"] else "—")
            kind = {"ae": "电压/电流", "rtd": "热电阻", "tc": "热电偶"}.get(
                r["kind"] or "", "?")
            cells = [(r["module"], 8, False),
                     (r["channel_raw"] or "?", 5, True),
                     (kind, 8, False), (rng, 8, False), (rtd, 12, False),
                     (r["rejection"] or "—", 6, True),
                     (r["smoothing"] or "—", 6, False),
                     (_alarm_text(r), 16, False)]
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
    lines += ["", "官方口径（系统块 → 模拟量输入 / RTD 模拟量输入）：",
              "  · 电压/电流模块**两个通道一组**，偶数通道的类型与量程同样适用于奇数通道",
              "  · 电压量程只有 ±2.5V / ±5V / ±10V；电流量程只有 **0-20mA**（没有 4-20mA 档）",
              "  · 热电阻模块**逐通道**选线制（电阻/热敏电阻 × 2/3/4 线）",
              "  · 抑制 10/50/60/400 Hz；平滑 无/弱/中/强",
              "  · 电阻型 2/3/4 线制无法组态温度系数与温度标定；热敏电阻型才有标定",
              "  · **报警项 AE 与 RTD 不一样**：AE 是 超上限/超下限/用户电源（**无断路**），"
              "RTD 多一项 **断路**",
              "  · **「用户电源」报警在「模块参数」节点组态**，不在通道节点",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def _alarm_text(r: dict) -> str:
    if not r.get("alarm_col"):
        return "（无此列）"
    if r.get("alarm") is None:
        return "—"
    got, bad = r["alarm"]
    if not got and not bad:
        return "全禁用"
    parts = sorted(got)
    if bad:
        parts.append(f"?{bad}")
    return ";".join(parts)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """模块,通道,信号类型,量程,RTD类型,标定,抑制,平滑,传感器制式,程序原始下限,最短脉冲,报警
em0 AE08,abc,电压电流,±10V,,,50,中,,,,"超上限"
em0 AE08,0,混合,±10V,,,50,中,,,,"超上限"
em0 AE08,0,电压电流,±10V,,,50,中,,,,"超上限"
em0 AE08,1,电压电流,±5V,,,50,中,,,,"超上限"
em0 AE08,2,电压电流,±10V,电阻3线,,50,中,,,,"超上限"
em0 AE08,3,电压电流,4-20mA,,,50,中,,,,"超上限"
em0 AE08,4,电压电流,±12V,,,50,中,,,,"超上限"
em0 AE08,5,电压电流,0-20mA,,,50,中,4-20mA,0,,"超上限"
em0 AE08,6,电压电流,±10V,,,60,中,,,,"超上限"
em0 AE08,7,电压电流,±10V,,,50,强,,,200,"超上限"
em1 AR02,0,热电阻,,电阻3线,摄氏度,50,强,Pt100,,,"超上限"
em1 AR02,1,热电阻,,电阻2线,摄氏度,50,强,Pt100,,,"超上限"
em1 AR02,2,热电阻,,热敏电阻2线,,50,中,,,,"超上限"
em1 AR02,3,热电阻,±10V,,,50,中,,,,"超上限"
em1 AR02,4,热电阻,,电阻4线,,50,中,,,,"超上限"
em2 AE04,0,电压电流,±10V,,摄氏度,50,中,,,,"超上限"
em3 AE04,0,电压电流,±10V,,,50,中,,,,"超上限"
em3 AE04,1,热电阻,,电阻3线,摄氏度,50,中,,,,"超上限"
em4 AE04,0,电压电流,0-20mA,,,50,中,4-20mA,5530,,"超上限"
em4 AE04,1,电压电流,±10V,,,50,中,,,,"断路"
em4 AE04,2,电压电流,±10V,,,50,中,,,,"用户电源"
em4 AE04,3,电压电流,±10V,,,50,中,,,,"超压"
em4 AE04,4,电压电流,±10V,,,50,中,,,,"无"
em4 AE04,5,电压电流,±10V,,,50,中,,,,
em5 AT04,0,热电偶,,,,50,中,,,,"超上限"
"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="模拟量输入通道组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例组态 CSV")
    sub.add_parser("map", help="打印通道类型/报警项/标定适用性速查")

    p = sub.add_parser("check", help="核对通道组态")
    p.add_argument("table", help="通道组态 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0

    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows)

    if args.json:
        # 解析出来的行里可能有 set（同一格写了多个值），json 认不出，转成排序后的列表
        print(json.dumps({"rows": [{k: v for k, v in r.items()} for r in rows],
                          "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2,
                         default=lambda o: sorted(o) if isinstance(o, set) else str(o)))
    else:
        print(render(findings, rows, blind))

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
