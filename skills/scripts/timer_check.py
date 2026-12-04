#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""timer_check.py — 定时器 / 计数器资源与分辨率核对（纯离线）。

为什么值得单做一个：包内讲定时器的地方只有一句「TON/TONR/TOF 别搞混」，
但现场关于定时器的抱怨几乎全是一个形状：

  「我设了 2 秒，实际 0.2 秒就动作了」
  「PT 填了 1000，怎么是 100 秒」
  「T37 能当 TONR 用吗」
  「想定一个小时，怎么设都不对」
  「同一个子程序调了两次，定时器乱了」

根因只有一条：**定时器的分辨率不是设的，是编号决定的**。你选 T37 那一刻，
分辨率就定死成 100 ms 了；PT 填的是「多少个分辨率」，不是毫秒。所以
「PT=1000 想定 1 秒」在 T37 上是 **100 秒**，在 T32 上才是 1 秒。

官方把编号表给全了（S7-200 SMART 与经典 S7-200 一致）：

  | 指令族 | 分辨率 | 最大定时值 | 编号 |
  |---|---|---|---|
  | TONR（可保持） | 1 ms | 32.767 s | **T0, T64** |
  | TONR | 10 ms | 327.67 s | T1-T4, T65-T68 |
  | TONR | 100 ms | 3276.7 s | T5-T31, T69-T95 |
  | TON / TOF | 1 ms | 32.767 s | **T32, T96** |
  | TON / TOF | 10 ms | 327.67 s | T33-T36, T97-T100 |
  | TON / TOF | 100 ms | 3276.7 s | T37-T63, T101-T255 |

四条最容易踩的推论：

  1. **T0-T31 与 T64-T95 是 TONR 专用号段**。官方原话：「如 T7 只能用作 TONR，
     而不能用于 TON 或 TOF。」——T37 与 T7 只差一位数字，一个是 100 ms 的 TON，
     一个是 100 ms 的 TONR，指令用错就报错或者行为不对。
  2. **最大定时值 = 32767 × 分辨率**，所以 1 ms 档最多 32.767 s、10 ms 档
     327.67 s（5.46 分钟）、100 ms 档 3276.7 s（54.6 分钟）。**想定一个小时，
     只能上 100 ms 档，而且 PT 要写 36000**。
  3. **同一个编号不能同时当 TON 和 TOF**，也不能重复定时（官方明说）。
     计数器同理：「编号相同的加计数器、加/减计数器和减计数器会访问相同的当前值」。
  4. **子程序在同一周期内被多次调用时，不能使用定时器和计数器**（官方原话，
     连上升沿/下降沿一起禁）。这条在「同一个子程序调两次」的项目里是硬伤。

它查这些（T 系列定时器 / Z 系列计数器）：

  T0   类型或编号认不出
  T1   定时器编号越界（T0-T255）
  T2   指令与号段不匹配（TONR 用了 TON/TOF 号段，或反过来）
  T3   声明的分辨率与编号实际分辨率不符
  T4   实际延时（PT × 分辨率）与期望延时对不上
  T5   期望延时超过该档最大定时值（选错档了）
  T6   PT 超出 1~32767
  T7   同一编号同时用于 TON 与 TOF（或重复定时）
  T8   子程序被多次调用却用了定时器 / 计数器
  T9   1 ms 档做精确定时，但扫描周期可能大于 1 ms
  T10  定时中断事件号写错（T32 是 21、T96 是 22）
  T11  TONR 的定时器位不保持，却依赖它保持
  Z0   计数器编号认不出或越界（C0-C255）
  Z1   同一计数器编号被多个计数器使用
  Z2   PV 超出 1~32767
  Z3   期望计数值超过 32767（单计数器做不到）

用法：
  python timer_check.py demo
  python timer_check.py map
  python timer_check.py calc --timer T37 --pt 20
  python timer_check.py calc --delay 1h
  python timer_check.py calc --delay 10min
  python timer_check.py check 定时器表.csv [--json]

CSV 列（一行一个定时器或计数器，表头可用中文别名，顺序随意，缺列即不判）：
  name / 位置        选填：主程序 网络 3
  kind / 类型        必填：TON / TOF / TONR / CTU / CTD / CTUD
  no / 编号          必填：T37 / C12
  pt / 预设值        选填：20（定时器是分辨率个数，计数器是 PV）
  unit / 以为的分辨率 选填：100ms / 10ms / 1ms / s
  delay / 期望延时    选填：2s / 10min / 1h / 500ms
  sub / 所在子程序    选填：SBR0
  calls / 每周期调用次数 选填：2
  event / 事件号      选填：21（只有 T32 / T96 有定时中断）
  keep / 依赖位保持   选填：是 / 否（TONR 专用）

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。编号表、最大定时值、PV 范围都是官方给的；
      **「1 ms 定时器只能在中断程序里用」这句话官方定时器页里没有**——本包不判，
      只提示「更新不与扫描周期同步」。定时器与计数器是否共用同一批编号资源，
      官方没有说明，**不判**。实际扫描周期、程序里到底怎么调子程序，离线看不到。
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

# ---- 官方表：定时器编号与分辨率 -------------------------------------- #
MAX_NO = 255                    # T0-T255 / C0-C255
MAX_PT = 32767                  # 16 位有符号正半区
MIN_PT = 1
MAX_COUNT = 32767               # 官方：计数器计数范围 0~32767

FAM_TONR = "tonr"
FAM_TONTOF = "tontof"
FAM_LABEL = {FAM_TONR: "TONR（可保持）", FAM_TONTOF: "TON / TOF（不保持）"}

# (指令族, 分辨率 ms, 编号列表)；编号列表用 (起, 止) 闭区间
TIMER_TABLE = [
    (FAM_TONR, 1, [(0, 0), (64, 64)]),
    (FAM_TONR, 10, [(1, 4), (65, 68)]),
    (FAM_TONR, 100, [(5, 31), (69, 95)]),
    (FAM_TONTOF, 1, [(32, 32), (96, 96)]),
    (FAM_TONTOF, 10, [(33, 36), (97, 100)]),
    (FAM_TONTOF, 100, [(37, 63), (101, 255)]),
]

# 官方表 1 原样的「最大定时值」写法（用秒做换算会把 327.67 变成 5.4612 分钟，对不上官方表）
MAX_DELAY_TEXT = {
    1: "32.767 s（0.546 min）",
    10: "327.67 s（5.46 min）",
    100: "3276.7 s（54.6 min）",
}

# 官方：定时器 T32/T96 的定时中断，对应事件号 21、22
TIMER_INT_EVENT = {32: 21, 96: 22}

# 本工具会报出的全部代码（回归测试用它跟文档表对齐，并做覆盖检查）
CHECK_CODES = ("T0", "T1", "T2", "T3", "T4", "T5", "T6", "T7",
               "T8", "T9", "T10", "T11",
               "Z0", "Z1", "Z2", "Z3")

TIMER_KINDS = {"ton": FAM_TONTOF, "tof": FAM_TONTOF, "tonr": FAM_TONR}
COUNTER_KINDS = {"ctu", "ctd", "ctud"}

KIND_ALIAS = {
    "ton": "ton", "接通延时": "ton", "延时接通": "ton",
    "tof": "tof", "断开延时": "tof", "延时断开": "tof",
    "tonr": "tonr", "保持型": "tonr", "保持型接通延时": "tonr", "可保持": "tonr",
    "ctu": "ctu", "增计数": "ctu", "加计数": "ctu",
    "ctd": "ctd", "减计数": "ctd",
    "ctud": "ctud", "增减计数": "ctud", "加减计数": "ctud",
}

COL_ALIAS = {
    "name": ("name", "位置", "名称", "说明", "程序位置"),
    "kind": ("kind", "类型", "指令", "指令类型"),
    "no": ("no", "编号", "定时器", "计数器", "号"),
    "pt": ("pt", "预设值", "设定值", "pv"),
    "unit": ("unit", "以为的分辨率", "分辨率", "时基", "单位"),
    "delay": ("delay", "期望延时", "延时", "目标延时", "期望时间"),
    "sub": ("sub", "所在子程序", "子程序", "sbr"),
    "calls": ("calls", "每周期调用次数", "调用次数", "调用"),
    "event": ("event", "事件号", "中断事件", "中断"),
    "keep": ("keep", "依赖位保持", "位保持", "保持"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).replace(",", "").replace("_", "")
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_kind(v) -> str | None:
    s = _s(v).lower().replace(" ", "").replace("-", "").replace("/", "")
    return KIND_ALIAS.get(s)


def parse_no(v) -> tuple[str, int] | None:
    """T37 / t37 / C12 / 37（无字母时靠 kind 判）→ ('T', 37)。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"([TC])?(\d{1,4})", s)
    if not m:
        return None
    letter = m.group(1)
    n = int(m.group(2))
    return (letter, n) if letter else ("", n)


def parse_unit(v) -> int | None:
    """以为的分辨率 → 毫秒数（1 / 10 / 100）。"""
    s = _s(v).lower().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|毫秒|s|秒)", s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2)
    if unit in ("s", "秒"):
        n *= 1000.0
    return int(round(n)) if n in (1.0, 10.0, 100.0) else None


def parse_delay(v) -> float | None:
    """期望延时 → 秒。认 2s / 500ms / 10min / 1h / 1.5s / 2 秒。"""
    s = _s(v).lower().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|毫秒|s|秒|min|分|分钟|h|小时|时)", s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2)
    if unit in ("ms", "毫秒"):
        return n / 1000.0
    if unit in ("min", "分", "分钟"):
        return n * 60.0
    if unit in ("h", "小时", "时"):
        return n * 3600.0
    return n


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
    if "kind" not in mapping.values() or "no" not in mapping.values():
        return [], ("表头里至少要有「类型」和「编号」两列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "name": _s(g.get("name")),
            "kind": parse_kind(g.get("kind")),
            "kind_raw": _s(g.get("kind")),
            "no": parse_no(g.get("no")),
            "no_raw": _s(g.get("no")),
            "pt": parse_int(g.get("pt")),
            "unit": parse_unit(g.get("unit")),
            "unit_raw": _s(g.get("unit")),
            "delay": parse_delay(g.get("delay")),
            "delay_raw": _s(g.get("delay")),
            "sub": _s(g.get("sub")),
            "calls": parse_int(g.get("calls")),
            "event": parse_int(g.get("event")),
            "keep": parse_yes(g.get("keep")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 判定
def timer_slot(n: int) -> tuple[str, int] | None:
    """定时器编号 → (允许的指令族, 分辨率 ms)。越界返回 None。"""
    if not 0 <= n <= MAX_NO:
        return None
    for fam, res, spans in TIMER_TABLE:
        for lo, hi in spans:
            if lo <= n <= hi:
                return (fam, res)
    return None


def max_delay_s(res_ms: int) -> float:
    return MAX_PT * res_ms / 1000.0


def fmt_sec(s: float) -> str:
    """秒数 → 人读的写法。

    只在小时间上换算成小时，**中间不转分钟**：一转分钟，官方的
    327.67 s 就变成「5.4612 分钟」、3276.7 s 变成「54.612 分钟」，
    跟官方表对不上，现场也没人按分钟记这个数。
    .5g 是为了让 32.767 不被显示成 32.77。
    """
    if s >= 3600:
        return f"{s / 3600:.5g} 小时"
    if s >= 1:
        return f"{s:.5g} 秒"
    return f"{s * 1000:.5g} 毫秒"


def ratio_text(big: float, small: float) -> str:
    """big/small 的倍数说法，避免 0.1 被格式化成「0 倍」。"""
    r = big / small
    if r >= 1:
        return f"放大到原来的 {r:.4g} 倍"
    return f"缩小到原来的 1/{1 / r:.4g}"


def best_slot_for(seconds: float) -> tuple[int, int] | None:
    """给定延时，返回建议的 (分辨率 ms, PT)。

    **从最粗的档开始试**：能装下就用最粗的，因为档越粗越省扫描时间。
    第一版是从最细的档开始试的，结果「2 秒」被建议用 1 ms 档 PT=2000——
    技术上没错，但主程序里做 2 秒延时用 1 ms 档纯属浪费，还会把扫描周期拖长。
    """
    for res in (100, 10, 1):
        if seconds <= max_delay_s(res):
            pt = seconds * 1000.0 / res
            if pt >= 1 and abs(pt - round(pt)) < 1e-9:
                return (res, int(round(pt)))
    for res in (100, 10, 1):          # 没有整数解时退回能装下的最粗档
        if seconds <= max_delay_s(res):
            return (res, int(round(seconds * 1000.0 / res)))
    return None


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action=""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    # 同一编号的重复使用：编号 → [(kind, 行)]
    seen_t: dict[int, list[dict]] = {}
    seen_c: dict[int, list[dict]] = {}
    ms1_hint_done = False

    for r in rows:
        subj = r["name"] or f"第 {r['line']} 行"

        # ---- T0 认不出 ----
        bad = []
        if r["kind"] is None:
            bad.append(f"类型「{r['kind_raw']}」")
        if r["no"] is None:
            bad.append(f"编号「{r['no_raw']}」")
        if r["unit_raw"] and r["unit"] is None:
            bad.append(f"分辨率「{r['unit_raw']}」")
        if r["delay_raw"] and r["delay"] is None:
            bad.append(f"期望延时「{r['delay_raw']}」")
        if bad:
            add("T0", "ERROR", subj, "认不出：" + "、".join(bad),
                "类型写 TON / TOF / TONR / CTU / CTD / CTUD；编号写 T37 / C12；"
                "分辨率写 1ms / 10ms / 100ms；期望延时写 2s / 10min / 1h / 500ms")
            continue

        kind = r["kind"]
        letter, n = r["no"]
        is_timer = kind in TIMER_KINDS

        # ---- 编号字母与类型对不上 ----
        if letter and letter != ("T" if is_timer else "C"):
            add("T0", "ERROR", subj,
                f"类型是 {kind.upper()}（{'定时器' if is_timer else '计数器'}），"
                f"编号却写成 {letter}{n}",
                "定时器用 T，计数器用 C。这两批编号是分开的，写错了就是"
                "在操作另一个资源")
            continue

        if is_timer:
            # ---- T1 编号越界 ----
            if n > MAX_NO:
                add("T1", "ERROR", subj, f"定时器编号 T{n} 越界",
                    f"官方：**256 个**定时器，编号 **T0-T255**。T{n} 不存在，"
                    "编译不过或指向别的东西")
                continue

            slot = timer_slot(n)
            if slot is None:                       # 理论上不会发生，兜底
                add("T1", "ERROR", subj, f"定时器编号 T{n} 不在官方表里", "")
                continue
            fam, res = slot
            seen_t.setdefault(n, []).append(r)

            # ---- T2 指令与号段 ----
            if fam != TIMER_KINDS[kind]:
                need = FAM_LABEL[fam]
                add("T2", "ERROR", subj,
                    f"T{n} 是 {need} 的号段，却用 {kind.upper()} 指令",
                    f"官方原话：「如 T7 只能用作 TONR，而不能用于 TON 或 TOF」。"
                    f"**T0-T31 与 T64-T95 只能做 TONR**；"
                    f"**T32-T63 与 T96-T255 只能做 TON / TOF**。"
                    f"要 {kind.upper()} 且分辨率 {res} ms，"
                    f"可用编号见 `timer_check.py map`")

            # ---- T3 声明的分辨率 ----
            if r["unit"] is not None and r["unit"] != res:
                add("T3", "ERROR", subj,
                    f"表里以为分辨率是 {r['unit']} ms，T{n} 实际是 {res} ms",
                    "分辨率由**编号**决定、不能另设。这一条对不上时，"
                    "PT 的含义就跟着错——按以为的算和实际差 "
                    f"**{ratio_text(res, r['unit'])}**")

            # ---- T6 PT 范围 ----
            if r["pt"] is not None and not (MIN_PT <= r["pt"] <= MAX_PT):
                add("T6", "ERROR", subj,
                    f"PT = {r['pt']:,} 超出 1~{MAX_PT:,}",
                    "PT 是 16 位有符号整数的正半区，最大 32767。"
                    f"T{n} 是 {res} ms 档，PT 最多 {MAX_PT}，"
                    f"对应最长 {fmt_sec(max_delay_s(res))}")

            # ---- T4 实际延时 vs 期望 ----
            # 选档本身就不够时（T5）不再报 T4：这时 PT 怎么改都装不下，
            # 给出「PT 应该写 36000」是**错建议**（36000 > 32767）。
            actual = (r["pt"] * res / 1000.0) if r["pt"] is not None else None
            over = r["delay"] is not None and r["delay"] > max_delay_s(res)
            if (not over and actual is not None and r["delay"] is not None
                    and r["delay"] > 0):
                if abs(actual - r["delay"]) > max(1e-6, r["delay"] * 0.001):
                    want_pt = r["delay"] * 1000.0 / res
                    add("T4", "ERROR", subj,
                        f"PT={r['pt']} × {res} ms = {fmt_sec(actual)}，"
                        f"期望 {fmt_sec(r['delay'])}"
                        f"（{ratio_text(actual, r['delay'])}）",
                        f"PT 填的是「多少个 {res} ms」，不是毫秒。"
                        f"在这个编号上想要 {fmt_sec(r['delay'])}，PT 应该写 "
                        f"**{want_pt:g}**（"
                        + ("整数，可以直接用" if abs(want_pt - round(want_pt)) < 1e-9
                           else "不是整数，得换更细的档")
                        + "）")

            # ---- T5 选档不够 ----
            if over:
                alt = best_slot_for(r["delay"])
                if alt:
                    a_res, a_pt = alt
                    hint = (f"要 {fmt_sec(r['delay'])}，得用 **{a_res} ms 档**"
                            f"（PT = {a_pt}）")
                else:
                    hint = (f"要 {fmt_sec(r['delay'])}，**最大档（100 ms，"
                            f"上限 {fmt_sec(max_delay_s(100))}）也不够**，"
                            "得用多个定时器串联或改用计数器/时钟位")
                add("T5", "ERROR", subj,
                    f"期望 {fmt_sec(r['delay'])} 超过 {res} ms 档的上限 "
                    f"{fmt_sec(max_delay_s(res))}",
                    f"最大定时值 = 32767 × 分辨率。{hint}")

            # ---- T9 1 ms 档与扫描周期（全表只报一次，不按行刷屏） ----
            if res == 1 and r["pt"] is not None and not ms1_hint_done:
                ms1_hint_done = True
                add("T9", "WARN", "1 ms 档",
                    f"表里用了 1 ms 档定时器（如 T{n}，PT={r['pt']} → "
                    f"{fmt_sec(actual) if actual else '—'}）",
                    "官方：1 ms 分辨率定时器的**定时器位与当前值更新不与扫描周期同步**，"
                    "「对于大于 1 ms 的程序扫描周期，在一个扫描周期内，定时器位和当前值"
                    "刷新多次」。所以拿它当「精确延时」只有在扫描周期稳定且远小于 1 ms 时"
                    "才成立；主程序里做秒级延时没必要用 1 ms 档，反而更吃扫描时间。"
                    "（官方定时器页**没有**「1 ms 定时器只能用在中断里」这句话，"
                    "本包不据此判错）")

            # ---- T10 定时中断事件号 ----
            if r["event"] is not None:
                exp = TIMER_INT_EVENT.get(n)
                if exp is None:
                    add("T10", "ERROR", subj,
                        f"T{n} 没有定时中断，表里却填了事件号 {r['event']}",
                        "官方：**只有 T32 与 T96 的定时时间可设置为 1~32767 ms，"
                        "对应中断事件号 21、22**。其它编号不能做定时中断源")
                elif r["event"] != exp:
                    add("T10", "ERROR", subj,
                        f"T{n} 的定时中断事件号是 {exp}，表里写 {r['event']}",
                        "官方：**T32 → 21、T96 → 22**。"
                        + ("21/22 正好是 PLS 事件号 19/20 后面的那两个，"
                           "所以「21 是 PLS2」这种记法是错的——PLS2 是 34。"
                           if r["event"] == 34 else ""))

            # ---- T11 TONR 的位不保持 ----
            if kind == "tonr" and r["keep"]:
                add("T11", "INFO", subj,
                    "TONR 的**当前值**保持，但**定时器位不保持**",
                    "官方原话：「定时器 TONR 的保持性**仅对当前值有效，"
                    "定时器位不具有保持性**」。所以断电再上电，当前值还在、"
                    "接着计时，但**位是关断的**——程序里靠这个位去驱动的东西"
                    "不会自动恢复。系统默认 T0-T31、T64-T95 已在保持范围里")

        else:
            # ---- Z0 计数器编号 ----
            if n > MAX_NO:
                add("Z0", "ERROR", subj, f"计数器编号 C{n} 越界",
                    f"官方：计数器编号 **C0-C255**，共 256 个，"
                    "CTU / CTD / CTUD **共用这一批编号**")
                continue
            seen_c.setdefault(n, []).append(r)

            # ---- Z2 PV 范围 ----
            if r["pt"] is not None and not (MIN_PT <= r["pt"] <= MAX_PT):
                add("Z2", "ERROR", subj,
                    f"PV = {r['pt']:,} 超出 1~{MAX_PT:,}",
                    "官方：**计数器计数范围 0~32767**，PV 取 1~32767。"
                    "超了不会「计到那么多」，而是在边界上不动或直接判不成立")

            # ---- Z3 期望计数值超范围 ----
            if r["delay"] is not None:
                add("Z3", "WARN", subj,
                    "计数器行填了「期望延时」，这个字段对计数器不适用",
                    "计数器数的是**脉冲个数**不是时间。如果要按时间计数，"
                    "请把期望值写在 PV 列；如果确实要「计到某个数」，"
                    f"注意单计数器上限 {MAX_COUNT:,}")

    # ---- T7 同一编号重复 ----
    for n, rs in seen_t.items():
        kinds = {r["kind"] for r in rs}
        names = "、".join(r["name"] or f"第 {r['line']} 行" for r in rs)
        if len(rs) > 1:
            if "ton" in kinds and "tof" in kinds:
                add("T7", "ERROR", f"T{n}",
                    f"同一个 T{n} 既当 TON 又当 TOF（{names}）",
                    "官方原话：「**不能将同一个定时器号同时用作 TOF 和 TON**。"
                    "例如，不能既有 TON T32 又有 TOF T32。也不能重复使用同一定时器号"
                    "定时。」两个指令共用同一个当前值，谁先到就按谁算，"
                    "现场表现是「延时忽长忽短」")
            else:
                add("T7", "WARN", f"T{n}",
                    f"同一个 T{n} 被用了 {len(rs)} 次（{names}）",
                    "官方：不能重复使用同一定时器号定时。同一个编号只有一份当前值，"
                    "两处同时定时会互相覆盖——「一个地方动另一个也跟着动」")

    # ---- Z1 同一计数器编号重复 ----
    for n, rs in seen_c.items():
        if len(rs) > 1:
            names = "、".join(r["name"] or f"第 {r['line']} 行" for r in rs)
            add("Z1", "ERROR", f"C{n}",
                f"同一个 C{n} 被 {len(rs)} 个计数器使用（{names}）",
                "官方原话：「由于每个计数器有一个当前值，因此请勿将同一计数器编号"
                "分配给多个计数器。（**编号相同的加计数器、加/减计数器和减计数器"
                "会访问相同的当前值**）」")

    # ---- T8 子程序多次调用 ----
    sub_hits: dict[str, list[dict]] = {}
    for r in rows:
        if r["sub"] and r["kind"] is not None:
            sub_hits.setdefault(r["sub"], []).append(r)
    for sub, rs in sub_hits.items():
        calls = max((r["calls"] or 0) for r in rs)
        if calls > 1:
            names = "、".join(r["name"] or f"第 {r['line']} 行" for r in rs)
            add("T8", "ERROR", sub,
                f"{sub} 每周期被调用 {calls} 次，里面却用了 {len(rs)} 个"
                f"定时器/计数器（{names}）",
                "官方原话：「**当子程序在同一周期内被多次调用时，不能使用上升沿、"
                "下降沿、定时器和计数器**。」同一个子程序被调两次，里面的定时器/"
                "计数器只有一份实例，第二次调用会把第一次的状态搅乱——"
                "现象是「计数翻倍」「定时时间减半」「同一个定时器一会儿到一会儿不到」。"
                "做法：把定时器移到主程序，或用 SBR 参数把实例号传进来（自己实现多实例）")

    # ---- 盲区（只放「缺列导致没判」的，不放永远成立的说明） ----
    # 只有「写了子程序却没给调用次数」才算盲区；全在主程序里时 T8 本来就不适用
    if any(r["sub"] for r in rows) and not any(r["calls"] is not None for r in rows):
        blind.append("有行填了「所在子程序」但没给「每周期调用次数」，"
                     "T8（子程序多次调用里用定时器）未判")
    if not any(r["delay"] is not None for r in rows if r["kind"] in TIMER_KINDS):
        blind.append("定时器行没给「期望延时」，T4（PT × 分辨率对不上）与 "
                     "T5（选档不够）未判")

    return findings, blind


# 永远成立、但**不算盲区**的边界说明——否则干净的输入表也只能退 2
BOUNDARY = [
    "定时器与计数器是否共用同一批编号资源，官方定时器页没有说明，不判",
    "「1 ms 定时器只能用在中断程序里」这句话官方定时器页里没有，本包不据此判错",
    "实际扫描周期多长、程序里子程序到底怎么调、有没有被向导轴占用 T/C，离线看不到",
    "定时器/计数器的实际当前值、位状态要在线看，离线只有组态",
    "同一编号在中断程序与主程序里同时使用的情况，离线只能按表里的行判",
]


# ---------------------------------------------------------------- 输出
def fmt_no(letter: str, n: int) -> str:
    return f"{letter}{n}"


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    n_bad = sum(1 for f in findings if f["severity"] in ("ERROR", "WARN"))
    n_info = len(findings) - n_bad
    head = f"{len(rows)} 个定时器/计数器；" + (f"{n_bad} 条问题" if n_bad
                                              else "没有 ERROR / WARN")
    if n_info:
        head += f"，{n_info} 条提示"
    lines = ["定时器 / 计数器资源与分辨率（离线）", "=" * 44, head]

    if rows:
        head_cells = [("位置", 24, False), ("类型", 6, False), ("编号", 7, False),
                      ("PT", 7, True), ("分辨率", 8, True), ("实际延时", 14, True)]
        lines += ["", " ".join(_pad(t, w, rt) for t, w, rt in head_cells)]
        for r in rows:
            kind = r["kind"]
            letter, n = r["no"] if r["no"] else ("?", 0)
            if kind in TIMER_KINDS and 0 <= n <= MAX_NO:
                slot = timer_slot(n)
                res = f"{slot[1]} ms" if slot else "—"
                act = (fmt_sec(r["pt"] * slot[1] / 1000.0)
                       if (slot and r["pt"] is not None) else "—")
            elif kind in COUNTER_KINDS:
                res, act = "—", "—"
            else:
                res, act = "—", "—"
            cells = [
                (r["name"] or f"第 {r['line']} 行", 24, False),
                (kind.upper() if kind else (r["kind_raw"] or "—"), 6, False),
                (fmt_no(letter, n) if r["no"] else (r["no_raw"] or "—"), 7, False),
                (f"{r['pt']:,}" if r["pt"] is not None else "—", 7, True),
                (res, 8, True),
                (act, 14, True),
            ]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))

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
    lines += ["", "官方口径（S7-200 SMART 定时器 / 计数器）：",
              "  · 定时器 **256 个**（T0-T255），分辨率由**编号**决定：1 ms / 10 ms / 100 ms",
              "  · **T0-T31 与 T64-T95 只能做 TONR**；**T32-T63 与 T96-T255 只能做 TON/TOF**",
              "  · 最大定时值 = 32767 × 分辨率 → 32.767 s / 327.67 s / 3276.7 s",
              "  · **T32、T96 可做定时中断，事件号 21、22**",
              "  · 计数器 **256 个**（C0-C255），计数范围 0~32767，PV 1~32767",
              "  · 同一编号不能同时当 TON 与 TOF，也不能重复定时 / 重复计数",
              "  · **子程序同一周期内被多次调用时，不能使用定时器和计数器**",
              "", "边界：编号表与上限是官方给的；「1 ms 只能中断里用」官方没写，不判。"]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 定时器 / 计数器 —— 官方表速查", "=" * 52,
             "", "一、定时器编号与分辨率（官方表 1，原样）", ""]
    lines.append("  " + _pad("指令族", 21) + _pad("分辨率", 8)
                 + _pad("最大定时值", 22) + "编号")
    for fam, res, spans in TIMER_TABLE:
        ids = "、".join(f"T{lo}" if lo == hi else f"T{lo}-T{hi}" for lo, hi in spans)
        lines.append("  " + _pad(FAM_LABEL[fam], 21) + _pad(f"{res} ms", 8)
                     + _pad(MAX_DELAY_TEXT[res], 22) + ids)
    lines += ["",
              "  · **分辨率由编号决定，不能另设**——选了 T37 那一刻就是 100 ms",
              "  · **PT 填的是「多少个分辨率」，不是毫秒**：T37 写 PT=20 是 2 秒，"
              "T33 写 PT=20 是 0.2 秒",
              "  · **T0-T31、T64-T95 只能 TONR**（官方：「如 T7 只能用作 TONR」）",
              "  · **最大定时值 = 32767 × 分辨率**，所以 10 ms 档最多 5.46 分钟、"
              "100 ms 档最多 54.6 分钟",
              "",
              "二、想定多久该选哪一档", ""]
    lines.append("  " + _pad("想要的延时", 16) + _pad("建议用", 12) + "PT")
    for label, sec in (("0.5 秒", 0.5), ("2 秒", 2.0), ("30 秒", 30.0),
                       ("5 分钟", 300.0), ("30 分钟", 1800.0),
                       ("1 小时", 3600.0), ("2 小时", 7200.0)):
        alt = best_slot_for(sec)
        if alt:
            lines.append("  " + _pad(label, 16) + _pad(f"{alt[0]} ms 档", 12)
                         + str(alt[1]))
        else:
            lines.append("  " + _pad(label, 16) + _pad("**做不到**", 12)
                         + "最大档也只有 3276.7 s")
    lines += ["",
              "  · 1 ms 档上限 **32.767 秒**，10 ms 档 **327.67 秒**，"
              "100 ms 档 **3276.7 秒**",
              "  · 超过 54.6 分钟的延时，单个定时器**做不到**，要串联或改用计数器",
              "  · 这张表按「**最省扫描时间**」给建议——能装下就用最粗的档。"
              "要更高精度就往上调一档，PT 按比例放大（同一延时，PT × 分辨率 = 毫秒数）",
              "",
              "三、定时中断", "",
              "  · **只有 T32 与 T96** 能配定时中断，时间范围 1~32767 ms",
              "  · 事件号：**T32 → 21、T96 → 22**",
              "  · 这两个号正好跟在 PLS 的 19/20 后面，所以**别把 21 当成 PLS2**"
              "——PLS2 是 34",
              "",
              "四、计数器（C0-C255，256 个）", "",
              "  · 三种指令 **CTU / CTD / CTUD 共用 C0-C255 这一批编号**",
              "  · **计数范围 0~32767**，PV 取 1~32767",
              "  · CTU：增到 32767 为止，当前值 ≥ PV 时**位接通**",
              "  · CTD：减到 0 为止，当前值 = 0 时**位接通**",
              "  · CTUD：持续增减直到复位，当前值 ≥ PV 时**位接通**",
              "  · 上电 / 首次扫描：**位关断**，当前值可保留",
              "  · 同一个编号**两种寻址**：字（当前值）与位（状态）",
              "",
              "五、六个最容易错的", "",
              "  · **PT 是分辨率个数不是毫秒**——「设 2 秒实际 0.2 秒」就是这一条",
              "  · **T0-T31 与 T64-T95 只能 TONR**，T37 与 T7 差一位、指令族不同",
              "  · **同一编号不能既当 TON 又当 TOF**，也不能重复定时",
              "  · **子程序同一周期被调多次时不能用定时器/计数器**（连沿指令一起禁）",
              "  · **想定 1 小时，单个定时器做不到**——最粗的 100 ms 档也只到 54.6 分钟"
              "（PT 上限 32767），要串联或改用计数器数时钟位",
              "  · **TONR 只保持当前值，位不保持**——断电回来位是关断的",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_calc(args) -> str:
    lines = ["定时器换算", "=" * 44]
    did = False

    if args.no:
        p = parse_no(args.no)
        if p is None:
            return "\n".join(lines + ["", f"编号认不出：{args.no}"])
        letter, n = p
        if letter == "C" or n > MAX_NO:
            return "\n".join(lines + ["", f"T{n} 不存在（定时器是 T0-T255）"])
        slot = timer_slot(n)
        fam, res = slot
        lines += ["", f"  T{n}",
                  f"  → 只能做 **{FAM_LABEL[fam]}**",
                  f"  → 分辨率 **{res} ms**",
                  f"  → 最大定时值 **{fmt_sec(max_delay_s(res))}**（PT 上限 32767）",
                  f"  → 可选编号："
                  + "、".join(f"T{lo}" if lo == hi else f"T{lo}-T{hi}"
                              for f2, r2, spans in TIMER_TABLE
                              if f2 == fam and r2 == res for lo, hi in spans)]
        if n in TIMER_INT_EVENT:
            lines.append(f"  → 可做定时中断，事件号 **{TIMER_INT_EVENT[n]}**")
        did = True

    if args.timer:
        p = parse_no(args.timer)
        if p is None:
            return "\n".join(lines + ["", f"编号认不出：{args.timer}"])
        _, n = p
        if n > MAX_NO:
            return "\n".join(lines + ["", f"T{n} 不存在（定时器是 T0-T255）"])
        slot = timer_slot(n)
        fam, res = slot
        lines += ["", f"  T{n}：{FAM_LABEL[fam]}，{res} ms 档"]
        if args.pt is not None:
            pt = int(args.pt)
            lines += [f"  → PT = {pt:,} → 实际延时 **{fmt_sec(pt * res / 1000.0)}**"]
            if pt > MAX_PT:
                lines.append(f"  → **PT 超过 {MAX_PT:,}**，这个编号装不下")
        if args.delay is not None:
            want = parse_delay(str(args.delay))
            if want is None:
                lines.append(f"  → 期望延时认不出：{args.delay}")
            else:
                need = want * 1000.0 / res
                lines += [f"  → 想要 {fmt_sec(want)}，PT 应写 **{need:g}**"
                          + ("（整数，可用）" if abs(need - round(need)) < 1e-9
                             else "（**不是整数**，这个档做不出精确值）")]
                if need > MAX_PT:
                    alt = best_slot_for(want)
                    if alt:
                        lines.append(f"  → **超过本档上限**，要 {alt[0]} ms 档、"
                                     f"PT = {alt[1]}")
                    else:
                        lines.append("  → **超过所有档的上限**，单定时器做不到")
        did = True

    if args.delay is not None and not args.timer:
        want = parse_delay(str(args.delay))
        if want is None:
            lines.append(f"  → 期望延时认不出：{args.delay}")
        else:
            lines += ["", f"  期望延时 {fmt_sec(want)}"]
            for res in (1, 10, 100):
                ok = want <= max_delay_s(res)
                pt = want * 1000.0 / res
                if not ok:
                    tail = "**不够**"
                elif abs(pt - round(pt)) < 1e-9 and pt >= 1:
                    tail = f"可以，PT = {pt:g}"
                else:
                    tail = f"PT = {pt:g}（**不是整数**，这一档做不出精确值）"
                lines.append(f"  → {res:3d} ms 档（上限 {max_delay_s(res):g} s）：" + tail)
            alt = best_slot_for(want)
            lines += ["", "  结论：" + (f"用 **{alt[0]} ms 档**，PT = **{alt[1]}**"
                                       if alt else
                                       "**单个定时器做不到**（最大档上限 3276.7 秒）")]
            did = True

    if not did:
        lines += ["", "  给一个数就能算：",
                  "    --no T37                    这个编号能做什么、分辨率多少",
                  "    --timer T37 --pt 20         算出实际延时",
                  "    --timer T37 --delay 2s      算出 PT 该写多少",
                  "    --delay 1h                  该选哪一档、PT 写多少"]
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


_DEMO_COLS = ["位置", "类型", "编号", "预设值", "以为的分辨率", "期望延时",
              "所在子程序", "每周期调用次数", "事件号", "依赖位保持"]
_DEMO_ROWS = [
    ["N3 送料延时", "TON", "T37", "20", "100ms", "2s", "", "", "", ""],
    ["N5 冷却延时", "TON", "T33", "20", "100ms", "2s", "", "", "", ""],
    ["N7 累计运行", "TONR", "T7", "100", "100ms", "10s", "", "", "", "是"],
    ["N9 断线保持", "TONR", "T37", "50", "100ms", "5s", "", "", "", ""],
    ["N11 长时间等待", "TON", "T40", "1000", "100ms", "1h", "", "", "", ""],
    ["N13 精确定时", "TON", "T32", "2000", "1ms", "2s", "", "", "21", ""],
    ["SBR0 气缸伸出", "TON", "T37", "10", "100ms", "1s", "SBR0", "2", "", ""],
    ["N17 产量计数", "CTU", "C12", "500", "", "", "", "", "", ""],
    ["N19 报警计数", "CTU", "C12", "300", "", "", "", "", "", ""],
    ["N21 超长计数", "CTU", "C20", "40000", "", "", "", "", "", ""],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="定时器 / 计数器资源与分辨率核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例定时器表 CSV")
    sub.add_parser("map", help="打印官方编号表、选档表与计数器表")

    c = sub.add_parser("calc", help="编号 → 分辨率 / 实际延时 / 该选哪一档")
    c.add_argument("--no", help="编号，如 T37")
    c.add_argument("--timer", help="编号（与 --pt / --delay 一起用），如 T37")
    c.add_argument("--pt", help="预设值，如 20")
    c.add_argument("--delay", help="期望延时，如 2s / 10min / 1h")

    p = sub.add_parser("check", help="核对定时器 / 计数器组态")
    p.add_argument("table", help="定时器表 CSV")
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
