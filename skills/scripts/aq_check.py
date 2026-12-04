#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""aq_check.py — S7-200 SMART 模拟量输出（AQ）的换算与量程核对（离线）。

一句话：`io_map.py` 管 AQ 的**地址**（AQW16 起、信号板 AQW12），
`analog_cfg_check.py` 明确写着「**AQ 不判**」——因为官方《模拟量输出》那一页的
正文实际是《数字量输出》的内容（页面串了，v5.43.0 再次复核仍然串）。
所以「组态项有哪些」本包**仍然不猜**；但**换算与量程这一半是可以算的**，
这一版补的就是这一半。

钉五类事：

1. **输出侧的码值刻度与输入侧是同一把尺**：0~20 mA ↔ 0~27648，
   ±10 V ↔ ±27648，而 **4 mA 落在 5530 不是 0**——与输入侧完全同一个零点。
   所以「按 0 起点算 4~20 mA」这个坑，输出侧一样有，而且更隐蔽：
   输出偏低 20%，看上去像「模块坏了」或「变频器量程没设对」。
2. **输出侧没有 4~20 mA 这个硬件量程档**：硬件只有 ±10 V 与 0~20 mA 两档；
   要 4~20 mA 只能**在程序里把工程量映射到 5530~27648**。这与输入侧
   「电流量程只有 0-20 mA，没有 4-20 mA 量程档」是同一条事实的两面。
3. **11 位分辨率意味着写不出任意值**：满量程 27648 分 2^11 = 2048 份，
   一份 **13.5 个码**。所以「我写 13824 和写 13830，表上都是 5.000 V」不是故障。
4. **精度是满量程的百分比**：25 ℃ 时 ±0.5% FS、宽温 ±1.0% FS——满量程 27648
   对应 **±138 个码**，折算成 20 mA 量程是 **±0.1 mA**、10 V 量程是 **±0.05 V**。
   所以「给定 50%、实测 49.8%」在规格内，别去调程序。
5. **负载阻抗是硬指标**：电压输出 **≥ 1 kΩ**、电流输出 **≤ 500 Ω**。
   接了个 500 Ω 以上的负载还要 20 mA，模块根本推不动——现象是「电流上不去」
   「输出被拉低」，而程序里数值完全正确。

它查这些（O 系列，共 8 条）：
  O0  ERROR  行认不出（地址/量程/上下限解析失败）
  O1  ERROR  地址不是偶数（AQW 必须偶数字节对齐）
  O2  ERROR  两通道地址重叠
  O3  ERROR  量程认不出
  O4  ERROR  工程量上下限反了或相等
  O5  WARN   目标值超出工程量范围（输出会饱和）
  O6  WARN   负载阻抗与量程不匹配
  O7  INFO   每通道汇总（码值、物理量、占满量程百分比）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python aq_check.py map
  python aq_check.py demo
  python aq_check.py calc --range 4-20ma --eng 0,50 --value 25
  python aq_check.py calc --range 4-20ma --eng 0,50 --raw 5530
  python aq_check.py check 输出点表.csv [--json]

输出点表 CSV 列：通道,地址,量程,下限,上限,目标,单位,负载
  地址 可写 AQW16 / 16；量程 写 4-20ma / 0-20ma / ±10v / 0-10v
  下限/上限/目标 是工程量（同一单位）；负载 单位 Ω，可不填

来源：满量程 27648 与 4 mA 零点 5530 沿用包内 `references/acq-reconcile.md`
（官方《模拟量输入》页）；±10V/0-20mA 两档量程、11 位分辨率、±0.5%/±1.0% 精度、
负载 ≥1 kΩ / ≤500 Ω 取自《S7-200 SMART PLC 编程及应用（第 4 版）》1.1.5 节
（**二手教材，标 observed**）；AQ 路数与地址取自包内 `io_map.py`（官方已核）。
官方《模拟量输出》组态页正文串成《数字量输出》（2024-01-10 版，v5.43.0 复核仍串），
所以**组态项一律不判**，写进边界。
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
FULL = 27648          # 满量程码值
ZERO_4MA = 5530       # 4 mA 对应的码值（不是 0）
BITS = 11             # 输出分辨率位数（电压 11 位 + 符号位，电流 11 位）
STEPS = 1 << BITS     # 2048
STEP_CODES = FULL / STEPS   # 13.5 个码一档
ACC_25C = 0.005       # ±0.5% 满量程（25 ℃）
ACC_WIDE = 0.010      # ±1.0% 满量程（-20~60 ℃）
LOAD_MIN_V = 1000     # 电压输出负载下限（Ω）
LOAD_MAX_I = 500      # 电流输出负载上限（Ω）


class Rng:
    """一个输出量程：码值区间 + 物理单位 + 是不是硬件量程。"""

    def __init__(self, name: str, lo: int, hi: int, unit: str, hw: bool,
                 label: str):
        self.name = name
        self.lo = lo
        self.hi = hi
        self.unit = unit
        self.hw = hw
        self.label = label

    def phys(self, raw: float) -> float:
        """码值 → 物理量（mA 或 V）。"""
        if self.unit == "mA":
            return raw / FULL * 20.0
        return raw / FULL * 10.0

    def fmt_phys(self, raw: float) -> str:
        v = self.phys(raw)
        return f"{v:.2f} {self.unit}"


RANGES = {
    "±10v": Rng("±10v", -FULL, FULL, "V", True, "±10 V（硬件量程）"),
    "0-20ma": Rng("0-20ma", 0, FULL, "mA", True, "0~20 mA（硬件量程）"),
    "4-20ma": Rng("4-20ma", ZERO_4MA, FULL, "mA", False,
                  "4~20 mA（**软件子区间**，落在 0~20 mA 量程里）"),
    "0-10v": Rng("0-10v", 0, FULL, "V", False,
                 "0~10 V（**软件子区间**，落在 ±10 V 量程里）"),
}

# 量程别名
RANGE_ALIAS = {
    "±10v": "±10v", "10v": "±10v", "+-10v": "±10v", "-10-10v": "±10v",
    "10-10v": "±10v", "bipolar": "±10v",
    "0-20ma": "0-20ma", "0~20ma": "0-20ma", "20ma": "0-20ma",
    "0-20": "0-20ma", "020ma": "0-20ma",
    "4-20ma": "4-20ma", "4~20ma": "4-20ma", "4-20": "4-20ma",
    "420ma": "4-20ma", "4to20ma": "4-20ma",
    "0-10v": "0-10v", "0~10v": "0-10v", "0-10": "0-10v", "010v": "0-10v",
}

# 模块 → 输出路数（地址与路数由 io_map.py 核过，official）
MODULES = {
    "AQ02": (2, "EM AQ02", "纯输出模块"),
    "AQ04": (4, "EM AQ04", "纯输出模块"),
    "AQ01": (1, "SB AQ01", "信号板，地址固定 AQW12"),
    "AM03": (1, "EM AM03", "混合：2 路输入 + 1 路输出"),
    "AM06": (2, "EM AM06", "混合：4 路输入 + 2 路输出"),
}

BOUNDARY = [
    "组态项一律不判：官方《模拟量输出》页的正文串成了《数字量输出》"
    "（2024-01-10 版，v5.43.0 复核仍然串），所以「系统块里有哪些项、能不能选 4~20 mA」"
    "本工具不给答案——只算换算与量程",
    "算的是码值与工程量之间的一一映射：不判断模块实际输出到端子上是多少，"
    "那要看负载、线阻与万用表",
    "模块路数与地址来自 `io_map.py`（official）；电气规范（量程档、分辨率、"
    "精度、负载）来自二手教材，标 observed——官方页面拿不到就是拿不到，不外推",
    "4~20 mA 与 0~10 V 是软件子区间，落在 0~20 mA / ±10 V 量程里，"
    "靠程序把工程量映射到 5530~27648 / 0~27648；这不代表系统块里一定没有对应选项",
    "精度是满量程百分比：±0.5% FS（25 ℃）/ ±1.0% FS（宽温），"
    "折算 ±138 码；实际误差还含模块个体差异与温漂，本工具只给规格值",
]

CHECK_CODES = ["O0", "O1", "O2", "O3", "O4", "O5", "O6", "O7"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


# ---------------------------------------------------------------- 归一化
def norm_range(text: str | None) -> str | None:
    if not text:
        return None
    s = str(text).strip().lower().replace(" ", "")
    s = s.replace("～", "~").replace("—", "-").replace("－", "-")
    s = s.replace("毫安", "ma").replace("伏", "v")
    s = s.replace("−", "-")
    if s in RANGE_ALIAS:
        return RANGE_ALIAS[s]
    # 「4~20mA」里带了 mA 后缀但别名表没盖到
    m = re.match(r"^(\d+)\s*[-~]\s*(\d+)\s*(ma|v)$", s)
    if m:
        key = f"{m.group(1)}-{m.group(2)}{m.group(3)}"
        return RANGE_ALIAS.get(key)
    return None


def parse_addr(text: str | None) -> int | None:
    """'AQW16' / 'AQ16' / '16' → 16（字节偏移即字偏移 × 2 的口径按原值）。

    这里统一按**字地址**记：AQW16 → 16。重叠判断按字地址两两比。
    """
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "")
    if not s:
        return None
    m = re.match(r"^A?QW?(\d+)$", s)
    if m:
        return int(m.group(1))
    m = re.match(r"^AIW(\d+)$", s)
    if m:
        return -int(m.group(1))     # 负数表示「写成了输入地址」
    if re.match(r"^\d+$", s):
        return int(s)
    return None


def parse_num(text) -> float | None:
    if text is None:
        return None
    s = str(text).strip().replace(" ", "")
    if not s:
        return None
    m = re.match(r"^[-+]?\d+(?:\.\d+)?$", s)
    return float(m.group(0)) if m else None


def fmt_codes(v: float) -> str:
    return f"{int(round(v))}"


# ---------------------------------------------------------------- 换算
def eng_to_raw(value: float, eng_lo: float, eng_hi: float,
               rng: Rng) -> float:
    if eng_hi == eng_lo:
        raise ZeroDivisionError("工程量上下限相等")
    return rng.lo + (value - eng_lo) * (rng.hi - rng.lo) / (eng_hi - eng_lo)


def raw_to_eng(raw: float, eng_lo: float, eng_hi: float, rng: Rng) -> float:
    if rng.hi == rng.lo:
        raise ZeroDivisionError("量程跨度为 0")
    return eng_lo + (raw - rng.lo) * (eng_hi - eng_lo) / (rng.hi - rng.lo)


def quantize(raw: float) -> float:
    """按 11 位分辨率把码值量化到最近的档（13.5 个码一档）。"""
    return round(raw / STEP_CODES) * STEP_CODES


def pct_of_full(raw: float) -> float:
    return raw / FULL * 100.0


def acc_codes() -> float:
    return ACC_25C * FULL


# ---------------------------------------------------------------- 读入
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "文件是空的"
    sample = text.splitlines()[0]
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in sample:
            delim = cand
            break
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], "只有表头没有数据行"

    def pick(row: dict, *names: str) -> str:
        for n in names:
            for k, v in row.items():
                if k and k.strip() == n:
                    return (v or "").strip()
        for n in names:
            for k, v in row.items():
                if k and n in k:
                    return (v or "").strip()
        return ""

    out = []
    for i, row in enumerate(rows, start=2):
        ch = pick(row, "通道", "通道号", "ch", "channel")
        addr_raw = pick(row, "地址", "AQW", "addr")
        rng_raw = pick(row, "量程", "输出类型", "range")
        if not ch and not addr_raw and not rng_raw:
            continue
        out.append({
            "line": i,
            "ch": ch or f"第 {i} 行",
            "addr_raw": addr_raw,
            "addr": parse_addr(addr_raw),
            "rng_raw": rng_raw,
            "rng": norm_range(rng_raw),
            "lo_raw": pick(row, "下限", "工程量下限", "lo"),
            "hi_raw": pick(row, "上限", "工程量上限", "hi"),
            "lo": parse_num(pick(row, "下限", "工程量下限", "lo")),
            "hi": parse_num(pick(row, "上限", "工程量上限", "hi")),
            "target_raw": pick(row, "目标", "目标值", "设定", "target"),
            "target": parse_num(pick(row, "目标", "目标值", "设定", "target")),
            "unit": pick(row, "单位", "unit"),
            "load_raw": pick(row, "负载", "负载Ω", "load"),
            "load": parse_num(pick(row, "负载", "负载Ω", "load")),
            "note": pick(row, "说明", "备注", "note"),
        })
    if not out:
        return [], "点表里没有一行填了通道、地址或量程"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], cfg: dict) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    usable: list[dict] = []
    for r in rows:
        # 地址 / 上下限认不出 → O0；量程单独归 O3（否则 O3 永远轮不到）
        if r["addr"] is None or r["lo"] is None or r["hi"] is None:
            miss = []
            if r["addr"] is None:
                miss.append(f"地址「{r['addr_raw'] or '没填'}」")
            if r["lo"] is None:
                miss.append(f"下限「{r['lo_raw'] or '没填'}」")
            if r["hi"] is None:
                miss.append(f"上限「{r['hi_raw'] or '没填'}」")
            add("O0", "ERROR", f"第 {r['line']} 行",
                "、".join(miss) + " 认不出",
                "地址写 AQW16 或 16；下限与上限是**工程量**（同一单位，可带小数）。"
                "这两项缺一项就算不出码值",
                basis="official", conf="确定")
            continue
        if r["rng"] is None:
            add("O3", "ERROR", f"第 {r['line']} 行",
                f"「{r['ch']}」量程「{r['rng_raw'] or '没填'}」认不出",
                "只认四档：`4-20ma`（软件子区间）、`0-20ma`（硬件）、"
                "`±10v`（硬件）、`0-10v`（软件子区间）。"
                "写 `4~20mA`、`0-10V`、`+-10v` 这些变体也认，但写「电流」「电压」"
                "这种描述性文字认不出——**量程决定了零点在哪，猜错就整条线偏**",
                basis="official", conf="确定")
            continue
        if r["addr"] < 0:
            add("O1", "ERROR", f"第 {r['line']} 行",
                f"「{r['ch']}」地址写成了 {r['addr_raw']}（输入区）",
                "模拟量输出是 **AQW**，模拟量输入才是 AIW。写成 AIW 不会报错，"
                "但那个地址是只读的输入映像——写进去的值**根本到不了端子**，"
                "现象是「程序里数值一直在变、输出不动」",
                basis="official", conf="确定")
            continue
        if r["addr"] % 2 != 0:
            add("O1", "ERROR", f"第 {r['line']} 行",
                f"「{r['ch']}」地址是 AQW{r['addr']}（奇数字）",
                "AQW 按字寻址，字地址必须从偶数字节起：AQW16、AQW18、AQW20…。"
                "奇数字地址在编译期不报错，运行时与相邻通道**互相覆盖**",
                basis="official", conf="确定")
            continue
        if r["hi"] == r["lo"]:
            add("O4", "ERROR", f"第 {r['line']} 行",
                f"「{r['ch']}」工程量上下限都是 {r['lo']:g}",
                "上下限相等时量程跨度为 0，除零；也说明这一行还没填完。"
                "上下限是**工程量**，不是码值——写 0,50 表示 0~50 个单位",
                basis="official", conf="确定")
            continue
        if r["hi"] < r["lo"]:
            add("O4", "ERROR", f"第 {r['line']} 行",
                f"「{r['ch']}」下限 {r['lo']:g} 大于上限 {r['hi']:g}",
                "上下限反了。倒过来写就行——反向映射（大数对应小电流）"
                "确实存在，但那是**程序里做反比例**，不是把上下限写反",
                basis="official", conf="确定")
            continue
        usable.append(r)

    # 地址重叠
    for i in range(len(usable)):
        for j in range(i + 1, len(usable)):
            a, b = usable[i], usable[j]
            if a["addr"] == b["addr"]:
                add("O2", "ERROR", f"{a['ch']} / {b['ch']}",
                    f"两个通道都占 AQW{a['addr']}",
                    "同一个 AQW 被两个通道用，后写的覆盖先写的——"
                    "现象是「改 A 的输出，B 跟着变」。每个通道占**一个字**（2 字节），"
                    "地址按 16、18、20… 递增",
                    basis="official", conf="确定")

    # 目标值饱和
    for r in usable:
        if r["target"] is None:
            continue
        rng = RANGES[r["rng"]]
        if r["target"] < r["lo"] or r["target"] > r["hi"]:
            raw = eng_to_raw(r["target"], r["lo"], r["hi"], rng)
            sat = rng.lo if raw < rng.lo else rng.hi
            side = "下限" if raw < rng.lo else "上限"
            add("O5", "WARN", f"第 {r['line']} 行",
                f"「{r['ch']}」目标 {r['target']:g} 超出工程量 "
                f"{r['lo']:g}~{r['hi']:g}，输出会饱和在{side}"
                f"（{rng.fmt_phys(sat)}）",
                f"按公式算出来的码是 {fmt_codes(raw)}，超出量程 "
                f"{rng.lo}~{rng.hi}，模块只会输出 {rng.fmt_phys(sat)}。"
                "想在程序里做限幅就明确限，别指望模块帮你限——"
                "饱和时「给定再大输出也不变」很容易被当成「通道坏了」",
                basis="official", conf="确定")

    # 负载阻抗
    for r in usable:
        if r["load"] is None:
            continue
        rng = RANGES[r["rng"]]
        if rng.unit == "mA" and r["load"] > LOAD_MAX_I:
            add("O6", "WARN", f"第 {r['line']} 行",
                f"「{r['ch']}」电流输出接 {r['load']:g} Ω，"
                f"而电流输出负载上限是 {LOAD_MAX_I} Ω",
                "电流输出推不动这么大的负载：满量程 20 mA 在 "
                f"{r['load']:g} Ω 上要 {20 * r['load'] / 1000:.1f} V，"
                "超过模块的输出能力，现象是「电流上不去」「满量程只有十几毫安」。"
                f"把负载降到 {LOAD_MAX_I} Ω 以内，或改用电压输出 + 远端变送",
                basis="observed", conf="高度可能")
        if rng.unit == "V" and r["load"] < LOAD_MIN_V:
            add("O6", "WARN", f"第 {r['line']} 行",
                f"「{r['ch']}」电压输出接 {r['load']:g} Ω，"
                f"而电压输出负载下限是 {LOAD_MIN_V} Ω",
                "电压输出的负载太轻会把电流抽大、输出被拉低："
                f"满量程 10 V 在 {r['load']:g} Ω 上要 "
                f"{10 / r['load'] * 1000:.1f} mA。"
                f"把负载提到 {LOAD_MIN_V} Ω 以上（≥1 kΩ）",
                basis="observed", conf="高度可能")

    # 汇总
    for r in usable:
        rng = RANGES[r["rng"]]
        if r["target"] is not None:
            tgt = min(max(r["target"], r["lo"]), r["hi"])
            raw = eng_to_raw(tgt, r["lo"], r["hi"], rng)
        else:
            raw = rng.lo
        raw = min(max(raw, rng.lo), rng.hi)
        add("O7", "INFO", f"第 {r['line']} 行",
            f"「{r['ch']}」AQW{r['addr']} {rng.name}："
            f"工程量 {r['lo']:g}~{r['hi']:g} → 码 "
            f"{rng.lo}~{rng.hi}，"
            + (f"目标 {r['target']:g} → " if r["target"] is not None else "当前 → ")
            + f"码 {fmt_codes(raw)}（{rng.fmt_phys(raw)}，"
              f"满量程 {pct_of_full(raw):.1f}%）",
            "",
            basis="official", conf="确定")

    if not rows:
        blind.append("点表是空的，什么都没查")
    elif usable:
        if not any(r["load"] is not None for r in usable):
            blind.append("点表里没有「负载」列或全空，O6（负载阻抗）未判"
                         "——负载是 AQ 最常见的现场坑，建议补一列")
        if not any(r["target"] is not None for r in usable):
            blind.append("点表里没有「目标」列或全空，O5（饱和）未判")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int, right: bool) -> str:
    def w(s: str) -> int:
        return sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    s = str(text)
    pad = max(0, width - w(s))
    return (" " * pad + s) if right else (s + " " * pad)


def _row(cells: list[tuple[str, int, bool]]) -> str:
    out = []
    for i, (t, w, r) in enumerate(cells):
        out.append(str(t) if i == len(cells) - 1 else _pad(t, w, r))
    return "  " + " ".join(out)


def render(rows: list[dict], findings: list[dict], blind: list[str]) -> str:
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head = f"{len(rows)} 行；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"
    if soft:
        head += f"，另有 {len(soft)} 条提示"

    L = ["S7-200 SMART 模拟量输出换算与量程核对（离线）", "=" * 46, head]

    if rows:
        L += ["", "输出点表"]
        L.append(_row([("通道", 12, False), ("地址", 8, False),
                       ("量程", 9, False), ("工程量", 16, False),
                       ("目标", 9, True), ("负载", 8, True), ("", 0, False)]))
        for r in rows:
            addr = "?" if r["addr"] is None else (
                f"AIW{-r['addr']}" if r["addr"] < 0 else f"AQW{r['addr']}")
            rng = RANGES[r["rng"]].name if r["rng"] else "?"
            eng = (f"{r['lo']:g}~{r['hi']:g}" if r["lo"] is not None
                   and r["hi"] is not None else "?")
            tgt = f"{r['target']:g}" if r["target"] is not None else "—"
            load = f"{r['load']:g} Ω" if r["load"] is not None else "—"
            L.append(_row([(r["ch"], 12, False), (addr, 8, False),
                           (rng, 9, False), (eng, 16, False),
                           (tgt, 9, True), (load, 8, True), ("", 0, False)]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
        if soft:
            L.append(f"（另有 {len(soft)} 条提示，不是问题）")
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                         int(x["code"][1:]))):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in sorted(soft, key=lambda x: int(x["code"][1:])):
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [INFO ] {f['code']} {subj}{f['msg']}")
            if f.get("action"):
                L.append(f"          → {f['action']}")

    L += ["", "官方口径（满量程与零点沿用《模拟量输入》官方页，其余为二手教材）：",
          "  · 输出码值刻度与输入侧同一把尺：0~20 mA ↔ 0~27648，±10 V ↔ ±27648",
          "  · **4 mA 落在 5530 不是 0**——按 0 起点算 4~20 mA，输出偏低 20%",
          "  · 硬件只有 ±10 V 与 0~20 mA 两档；4~20 mA 是**程序里映射到 5530~27648**",
          "  · 11 位分辨率 → 2048 档 → **13.5 个码一档**；写不出任意值",
          "  · 精度 ±0.5% FS（25 ℃）/ ±1.0% FS（宽温）= **±138 个码**",
          "  · 负载：电压 **≥ 1 kΩ**、电流 **≤ 500 Ω**",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- map
def render_map() -> str:
    L = ["S7-200 SMART 模拟量输出速查", "=" * 40, ""]
    L += ["一、有哪些输出模块（地址与路数见 io_map.py）", ""]
    L.append(_row([("模块", 10, False), ("路数", 6, True),
                   ("说明", 0, False)]))
    for key, (n, name, desc) in MODULES.items():
        L.append(_row([(name, 10, False), (str(n), 6, True), (desc, 0, False)]))
    L += ["",
          "  CPU 本体**没有**模拟量输出，必须加模块或信号板。",
          "  地址：扩展模块从 **AQW16** 起按 16、18、20… 递增；"
          "信号板固定 **AQW12**。", ""]

    L += ["二、码值刻度：和输入侧是同一把尺", ""]
    L.append(_row([("码值", 8, True), ("0~20 mA", 10, True),
                   ("±10 V", 10, True), ("占满量程", 10, True), ("", 0, False)]))
    for raw in (0, ZERO_4MA, FULL // 2, FULL, -FULL):
        # 0~20 mA 量程里没有负码，-27648 那一行只对 ±10 V 有意义
        ma = f"{raw / FULL * 20:.2f} mA" if raw >= 0 else "—（无负码）"
        L.append(_row([
            (fmt_codes(raw), 8, True),
            (ma, 10, True),
            (f"{raw / FULL * 10:.2f} V", 10, True),
            (f"{pct_of_full(raw):.0f}%", 10, True),
            ("", 0, False)]))
    L += ["",
          "  **4 mA 是 5530，不是 0**。按 0 起点算 4~20 mA，"
          "整条线会低 20%——",
          "  给定 0% 时输出 0 mA（变频器认为断线），给定 100% 时才对得上。", ""]

    L += ["三、四档量程，两档是硬件、两档是软件", ""]
    L.append(_row([("写法", 9, False), ("码值区间", 14, False),
                   ("物理量", 12, False), ("性质", 0, False)]))
    for key in ("±10v", "0-20ma", "4-20ma", "0-10v"):
        r = RANGES[key]
        L.append(_row([
            (r.name, 9, False),
            (f"{r.lo}~{r.hi}", 14, False),
            (f"{r.phys(r.lo):.1f}~{r.phys(r.hi):.1f} {r.unit}", 12, False),
            ("硬件量程" if r.hw else "软件子区间（靠程序映射）", 0, False)]))
    L += ["",
          "  **输出侧没有 4~20 mA 这个硬件档**：硬件只有 ±10 V 与 0~20 mA。",
          "  要 4~20 mA，就在程序里把工程量映射到 **5530~27648**。",
          "  这与输入侧「电流量程只有 0-20 mA，没有 4-20 mA 量程档」是同一条事实的两面。", ""]

    L += ["四、分辨率与精度：写不出任意值", ""]
    L.append(f"  分辨率 {BITS} 位 → {STEPS} 档 → 满量程 {FULL} 除以 {STEPS} = "
             f"**{STEP_CODES:.1f} 个码一档**。")
    L.append(f"  所以写 13824 和写 13830，模块输出是**同一档**（5.000 V）。")
    L.append(f"  精度 ±0.5% FS（25 ℃）= **±{acc_codes():.0f} 个码** "
             f"= ±{ACC_25C * 20:.2f} mA = ±{ACC_25C * 10:.2f} V；")
    L.append(f"  宽温 ±1.0% FS = ±{ACC_WIDE * FULL:.0f} 个码。")
    L.append("  所以「给定 50%、实测 49.8%」在规格内——别去改程序。")
    L.append("")

    L += ["五、四条最容易被说错的事", "",
          "  1. **4 mA 是 5530 不是 0**——输出侧的坑比输入侧更隐蔽，"
          "因为「给定 0 就输出 0」看起来天经地义；",
          "  2. **没有 4~20 mA 硬件量程**——只有 ±10 V 与 0~20 mA，"
          "4~20 mA 是程序里映射出来的；",
          "  3. **11 位分辨率 + ±0.5% 精度**——写不出任意值，"
          "「输出和给定差一点点」通常不是故障；",
          "  4. **负载是硬指标**——电压 ≥1 kΩ、电流 ≤500 Ω，"
          "超了程序再对也没用。", ""]

    L += ["六、一次换算怎么算", "",
          "  工程量 → 码值：raw = lo_raw + (v - eng_lo) × (hi_raw - lo_raw) ÷ (eng_hi - eng_lo)",
          "  码值 → 物理量：mA = raw ÷ 27648 × 20；V = raw ÷ 27648 × 10", "",
          "  例：4~20 mA，工程量 0~50 Hz，给定 25 Hz →",
          "       raw = 5530 + (25 - 0) × (27648 - 5530) ÷ (50 - 0) = 16589",
          "       → 12.00 mA，占满量程 60.0%（占 4~20 区间 50.0%）", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


# ---------------------------------------------------------------- calc
class _BadInput(Exception):
    """`calc` 的参数值认不出。

    以前这里每处都 `return` 一句错误文本，再由 main 拿**文本前缀**去猜该不该退 3
    （`bad = ("用法", "量程认不出", …)`）。那等于把退出码挂在措辞上：
    改一个字、或者新加一条没进这张表的错误分支，调用方看到的就是「算成功了」。
    现在统一 `raise`，由 main 转成退 3，措辞怎么改都不影响退出码。
    判据在 `test_exit_contract_check` 第 9 节「同一个函数里既 raise 又 return 错误文本」。
    """


def _num(text: str, what: str) -> float:
    """把 `--value` / `--raw` 的字符串转成数。转不动是**输入错**（退 3），不是工具坏了。

    以前这里直接 `float(...)`，`--value abc` 会喷 Traceback 并退 4——
    把「用户打错字」报成「工具自身出错」，还会吓人一跳说「请把 Traceback 反馈」。
    """
    try:
        return float(text)
    except (TypeError, ValueError):
        raise _BadInput(f"{what} 要给一个数，收到 {text!r}")


def render_calc(args) -> str:
    rng_key = norm_range(args.range)
    if args.range and rng_key is None:
        raise _BadInput(f"量程认不出：{args.range}"
                        "（写 4-20ma / 0-20ma / ±10v / 0-10v）")
    if rng_key is None:
        raise _BadInput(
            "用法：--range 4-20ma --eng 0,50 --value 25\n"
            "  例：python aq_check.py calc --range 4-20ma --eng 0,50 --value 25\n"
            "      python aq_check.py calc --range 4-20ma --eng 0,50 --raw 5530\n"
            "      python aq_check.py calc --range ±10v --eng -100,100 --value 30")
    rng = RANGES[rng_key]

    eng = None
    if args.eng:
        parts = re.split(r"[,~:/]", args.eng.replace("，", ","))
        parts = [p.strip() for p in parts if p.strip()]
        if len(parts) != 2:
            raise _BadInput(f"--eng 要给两个数（下限,上限），收到 {args.eng!r}")
        lo, hi = parse_num(parts[0]), parse_num(parts[1])
        if lo is None or hi is None:
            raise _BadInput(f"--eng 里有两个数认不出：{args.eng!r}")
        if hi == lo:
            raise _BadInput("--eng 上下限相等，量程跨度为 0")
        if hi < lo:
            raise _BadInput(f"--eng 下限 {lo:g} 大于上限 {hi:g}（反了）")
        eng = (lo, hi)
    if eng is None:
        raise _BadInput("还要给工程量范围：--eng 0,50（下限,上限）")

    if args.value is None and args.raw is None:
        raise _BadInput("给一个 --value（工程量）或 --raw（码值）")

    lo, hi = eng
    L = ["S7-200 SMART 模拟量输出反算", "=" * 40,
         f"量程：{rng.label}",
         f"码值区间：{rng.lo} ~ {rng.hi}（满量程 {FULL}）",
         f"工程量：{lo:g} ~ {hi:g}"
         + (f" {args.unit}" if args.unit else ""), ""]

    if args.raw is not None:
        raw = _num(args.raw, "--raw")
        L.append(f"给定码值 {fmt_codes(raw)}：")
        if raw < rng.lo or raw > rng.hi:
            L.append(f"  **超出量程** {rng.lo}~{rng.hi}，模块会饱和在 "
                     f"{rng.fmt_phys(min(max(raw, rng.lo), rng.hi))}")
        L.append(f"  物理量：{rng.fmt_phys(raw)}")
        L.append(f"  占满量程：{pct_of_full(raw):.2f}%")
        L.append(f"  对应工程量：{raw_to_eng(raw, lo, hi, rng):.4g}")
        L.append(f"  量化后：码 {fmt_codes(quantize(raw))}"
                 f"（{rng.fmt_phys(quantize(raw))}）")
    else:
        v = _num(args.value, "--value")
        raw = eng_to_raw(v, lo, hi, rng)
        L.append(f"给定工程量 {v:g}：")
        if raw < rng.lo or raw > rng.hi:
            side = "下限" if raw < rng.lo else "上限"
            L.append(f"  **超出量程**，输出会饱和在{side} "
                     f"{rng.fmt_phys(rng.lo if raw < rng.lo else rng.hi)}")
        raw_c = min(max(raw, rng.lo), rng.hi)
        L.append(f"  码值：{fmt_codes(raw)}"
                 + ("" if raw_c == raw else f"（按量程限幅后 {fmt_codes(raw_c)}）"))
        L.append(f"  物理量：{rng.fmt_phys(raw_c)}")
        L.append(f"  占满量程：{pct_of_full(raw_c):.2f}%")
        L.append(f"  量化到 {STEP_CODES:.1f} 码一档后："
                 f"{fmt_codes(quantize(raw_c))}"
                 f"（{rng.fmt_phys(quantize(raw_c))}）")

    acc_phys = ACC_25C * (20 if rng.unit == "mA" else 10)
    L += ["",
          f"精度：±{acc_codes():.0f} 个码（±0.5% FS @25 ℃），"
          f"即 ±{acc_phys:.2f} {rng.unit}；"
          f"宽温 ±{ACC_WIDE * FULL:.0f} 码",
          f"分辨率：{BITS} 位 = {STEPS} 档 = **{STEP_CODES:.1f} 个码一档**", ""]

    if rng_key == "4-20ma":
        L += ["**这一档是软件子区间，不是硬件量程**：",
              f"  硬件只有 ±10 V 与 0~20 mA 两档；4~20 mA 靠程序映射到 "
              f"{ZERO_4MA}~{FULL}。",
              f"  所以工程量 0% 时要写 **{ZERO_4MA}**（= 4.00 mA），不是 0。",
              "  写 0 会输出 0 mA——变频器/调节阀会认为**断线**，而不是「0%」。", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
DEMO = """通道,地址,量程,下限,上限,目标,单位,负载
压力给定,AQW16,4-20ma,0,1.6,0.8,MPa,250
流量给定,AQW18,4-20ma,0,50,55,m3/h,250
频率给定,AQW20,0-20ma,0,50,25,Hz,600
阀门开度,AIW22,4-20ma,0,100,50,%,250
奇地址通道,AQW23,4-20ma,0,100,50,%,250
重复地址,AQW16,±10v,-10,10,0,V,2000
电压重载,AQW26,±10v,-100,100,50,%,300
量程乱写,AQW30,半死,0,100,50,%,250
反了,AQW28,0-20ma,100,0,50,%,250
坏行,ZZ,4-20ma,0,100,50,%,250
"""


# ---------------------------------------------------------------- 主入口
def _fixup(argv: list[str]) -> list[str]:
    """让 `--eng -100,100` 这类「值以负号开头」的参数能传进去。

    argparse 会把 `-100,100` 当成选项名，直接报「expected one argument」。
    这里把它们并成 `--eng=-100,100`，用户就不用记 `=` 的写法。
    """
    out: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--eng", "--value", "--raw") and i + 1 < len(argv):
            nxt = argv[i + 1]
            if nxt.startswith("-") and re.match(r"^-\d", nxt):
                out.append(f"{a}={nxt}")
                i += 2
                continue
        out.append(a)
        i += 1
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="aq_check.py",
        description="S7-200 SMART 模拟量输出换算与量程核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：模块路数、码值刻度、四档量程、分辨率与精度")
    sub.add_parser("demo", help="输出一份故意留错的输出点表 CSV")

    pc = sub.add_parser("calc", help="工程量 ↔ 码值 双向换算")
    pc.add_argument("--range", default=None, help="量程，如 0~20mA / 4~20mA / 0~10V")
    pc.add_argument("--eng", default=None, help="工程量下限,上限")
    pc.add_argument("--value", default=None, help="工程量值（正向）")
    pc.add_argument("--raw", default=None, help="码值（反向）")
    pc.add_argument("--unit", default=None, help="工程量单位，仅用于显示")

    pk = sub.add_parser("check", help="核对输出点表 CSV")
    pk.add_argument("file", help="模拟量组态表 CSV（通道、信号类型、量程）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(_fixup(argv))

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0
    if args.cmd == "calc":
        try:
            out = render_calc(args)
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        print(out)
        return 0
    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        findings, blind = check(rows, {})
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rows, findings, blind))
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
