#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan_check.py — 扫描周期与看门狗预算核对（纯离线）。

为什么值得单做一个：包内到 v5.33.0 为止，「扫描周期」只在两处被间接提到——
`struct_check.py` 的 S12 说「FOR 循环体里调子程序会让扫描周期暴涨、超看门狗就停机」，
`pid_check.py` 说「Ts 与实际调用间隔要一致」。**但没有一处回答「我的扫描周期到底多少、
离看门狗还有多少余量、该先砍哪一块」**，而这是现场最常问的一句话：

  「PLC 隔几秒停一次，报看门狗超时，怎么办」
  「加了几个 FOR 循环以后就不稳了」
  「定时中断里干了太多活，节拍开始丢」
  「扫描时间一会儿 8 ms 一会儿 120 ms，正常吗」

官方给的硬数据（本轮逐页核实，《系统扫描时间》）：

  | 项 | 官方值 |
  |---|---|
  | 上次扫描时间 | **SMW22**（Last_Scan，毫秒值） |
  | 最小扫描时间 | **SMW24**（自进入 RUN 或复位起记录） |
  | 最大扫描时间 | **SMW26**（同上） |
  | 看门狗时间 | **500 ms**（官方原文「执行时间超过看门狗时间 500ms」） |
  | 看门狗超时的三种原因 | ① 程序过长 ② 有死循环 ③ **定时中断的执行时间大于所设定的定时间隔时间** |

它查这些（W 系列）：

  W0   数值认不出 / 类型认不出
  W1   主程序合计耗时已经超过看门狗时间（必然停机）
  W2   SMW26（历史最大）超过看门狗时间（曾经撞过）
  W3   SMW22（上次扫描）超过看门狗时间
  W4   SMW26 已达到看门狗时间的 80%（余量不足）
  W5   定时中断的执行时间 ≥ 定时间隔（官方第 3 条原因）
  W6   定时中断占用间隔的 50% 以上（节拍会丢）
  W7   扫描时间抖动过大（SMW26 与 SMW24 相差超过看门狗的一半）
  W8   看门狗设定值不是官方默认的 500 ms
  W9   实测 SMW22 与估算的主程序合计差得太多（说明有耗时来源没算进来）
  W10  数值可疑（≤0 或大得离谱）

用法：
  python scan_check.py demo
  python scan_check.py map
  python scan_check.py budget --watchdog 500 --main 120 --loop 5000 --loop-time 0.02
  python scan_check.py check 扫描表.csv [--json]

CSV 列（一行一个「耗时来源」，表头可用中文别名，顺序随意）：
  name / 位置          选填：主程序 / 100ms 中断 / 数据采集循环
  kind / 类型          必填：main（主程序）/ int（中断）/ loop（循环）/ comm（通信）/ other
  ms / 耗时            选填：这一项的耗时（毫秒）
  count / 次数         选填：loop 用，循环执行多少次
  period / 定时间隔    选填：int 用，定时中断的间隔（毫秒）
  watchdog / 看门狗    选填：看门狗时间（毫秒），不给按官方默认 500
  last / 上次扫描      选填：SMW22
  min / 最小扫描       选填：SMW24
  max / 最大扫描       选填：SMW26

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做算术，不做测量**。看门狗时间官方页面只给了 500 ms 这个值，**没有给可设置范围**，
所以本包不判「你设的 600 合不合法」；80% / 50% 这两个阈值是本包的工程判断（标 `inferred`），
只报提示、不当官方结论；扫描周期到底花在哪，要看 SMW22/24/26 的实测值和在线监控；
通信、以太网、PROFINET 对扫描时间的贡献官方这一页没写，不判。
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

WATCHDOG_DEFAULT = 500          # 官方：看门狗时间 500 ms
SCAN_SM = {"last": "SMW22", "min": "SMW24", "max": "SMW26"}
NEAR_PCT = 80                   # 本包工程判断：余量不足的阈值
INT_BUSY_PCT = 50               # 本包工程判断：中断占用间隔的阈值
MAX_PLAUSIBLE_MS = 60000        # 超过 1 分钟的数按「填错单位」处理

KIND_MAIN = "main"
KIND_INT = "int"
KIND_LOOP = "loop"
KIND_COMM = "comm"
KIND_OTHER = "other"
KIND_TEXT = {KIND_MAIN: "主程序", KIND_INT: "定时中断", KIND_LOOP: "循环",
             KIND_COMM: "通信", KIND_OTHER: "其它"}
KIND_ALIAS = {
    "main": KIND_MAIN, "主程序": KIND_MAIN, "主": KIND_MAIN, "扫描": KIND_MAIN,
    "int": KIND_INT, "中断": KIND_INT, "定时中断": KIND_INT, "int0": KIND_INT,
    "loop": KIND_LOOP, "循环": KIND_LOOP, "for": KIND_LOOP, "for循环": KIND_LOOP,
    "comm": KIND_COMM, "通信": KIND_COMM, "通讯": KIND_COMM, "以太网": KIND_COMM,
    "other": KIND_OTHER, "其它": KIND_OTHER, "其他": KIND_OTHER,
}

CHECK_CODES = ("W0", "W1", "W2", "W3", "W4", "W5",
               "W6", "W7", "W8", "W9", "W10")

COL_ALIAS = {
    "name": ("name", "位置", "名称", "说明", "程序位置", "来源"),
    "kind": ("kind", "类型", "类别", "种类"),
    "ms": ("ms", "耗时", "耗时ms", "时间", "执行时间"),
    "count": ("count", "次数", "循环次数", "执行次数"),
    "period": ("period", "定时间隔", "间隔", "周期", "间隔ms"),
    "watchdog": ("watchdog", "看门狗", "看门狗时间", "看门狗ms"),
    "last": ("last", "上次扫描", "上次扫描时间", "smw22", "last_scan"),
    "min": ("min", "最小扫描", "最小扫描时间", "smw24", "minimum_scan"),
    "max": ("max", "最大扫描", "最大扫描时间", "smw26", "maximum_scan"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_num(v) -> float | None:
    """认 120 / 120ms / 120 毫秒 / 0.02。"""
    s = _s(v).lower().replace("毫秒", "").replace("ms", "").replace(" ", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_kind(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    return KIND_ALIAS.get(s)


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
    if "kind" not in mapping.values():
        return [], ("表头里至少要有「类型」一列（main / int / loop / comm / other，"
                    f"别名见文件头注释）。认出来的列：{sorted(mapping.values()) or '无'}")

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
            "ms": parse_num(g.get("ms")),
            "ms_raw": _s(g.get("ms")),
            "count": parse_num(g.get("count")),
            "period": parse_num(g.get("period")),
            "watchdog": parse_num(g.get("watchdog")),
            "last": parse_num(g.get("last")),
            "min": parse_num(g.get("min")),
            "max": parse_num(g.get("max")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 汇总
def watchdog_of(rows: list[dict]) -> tuple[float, bool]:
    """取看门狗时间（第一行非空）。返回 (值, 是否是用户给的)。"""
    for r in rows:
        if r["watchdog"] is not None:
            return r["watchdog"], True
    return float(WATCHDOG_DEFAULT), False


def first_of(rows: list[dict], key: str) -> float | None:
    for r in rows:
        if r[key] is not None:
            return r[key]
    return None


def item_ms(r: dict) -> float:
    """这一行代表的耗时：loop 是 次数×单次，其余就是 ms。"""
    base = r["ms"] or 0.0
    if r["kind"] == KIND_LOOP and r["count"]:
        return base * r["count"]
    return base


def main_total(rows: list[dict]) -> float:
    """主程序侧合计：main + loop + comm + other（不含 int）。"""
    return sum(item_ms(r) for r in rows if r["kind"] != KIND_INT)


def int_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["kind"] == KIND_INT]


def pct(a: float, b: float) -> float:
    return (a / b * 100.0) if b else 0.0


def fmt_ms(v: float) -> str:
    if v >= 1000:
        return f"{v / 1000:.3g} s"
    return f"{v:.4g} ms"


# ---------------------------------------------------------------- 判定
def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action=""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    # ---- W0 认不出 ----
    good: list[dict] = []
    for r in rows:
        subj = r["name"] or f"第 {r['line']} 行"
        bad = []
        if r["kind"] is None:
            bad.append(f"类型「{r['kind_raw']}」")
        if r["ms_raw"] and r["ms"] is None:
            bad.append(f"耗时「{r['ms_raw']}」")
        if bad:
            add("W0", "ERROR", subj, "认不出：" + "、".join(bad),
                "类型写 main / int / loop / comm / other（或中文 主程序 / 中断 / 循环 / "
                "通信 / 其它）；耗时写 120 或 120ms 或 0.02")
            continue
        good.append(r)
    if not good:
        return findings, blind

    wd, wd_given = watchdog_of(good)
    total = main_total(good)
    last = first_of(good, "last")
    mn = first_of(good, "min")
    mx = first_of(good, "max")

    # ---- W10 数值可疑 ----
    for r in good:
        subj = r["name"] or f"第 {r['line']} 行"
        vals = [("耗时", r["ms"]), ("次数", r["count"]), ("定时间隔", r["period"])]
        for label, v in vals:
            if v is None:
                continue
            if v < 0:
                add("W10", "ERROR", subj, f"{label}是负数（{v:g}）", "耗时与次数不可能为负")
            elif label == "耗时" and v > MAX_PLAUSIBLE_MS:
                add("W10", "WARN", subj,
                    f"{label} {v:g} ms 大得离谱（超过 1 分钟）",
                    "先确认单位：官方 SMW22/24/26 都是**毫秒值**，"
                    "别把微秒或扫描次数填进来")
    if wd <= 0:
        add("W10", "ERROR", "看门狗", f"看门狗时间填成 {wd:g} ms",
            "官方给的值是 **500 ms**；填 0 会让后面所有余量判断都失去意义")
        wd = float(WATCHDOG_DEFAULT)

    # ---- W1 主程序合计超看门狗 ----
    if total > wd:
        add("W1", "ERROR", "主程序合计",
            f"主程序侧合计 {fmt_ms(total)} 已经超过看门狗 {fmt_ms(wd)}",
            "官方把「程序过长、执行时间超过看门狗时间 500ms」列为致命错误的第一条原因："
            "**CPU 停机，SF/DIAG 红灯常亮**。这一条不是「有点慢」，是**必然跑不起来**。"
            "先看下面 W9 的估算偏差，再砍最耗时的那一块（通常是 FOR 循环或通信轮询）")
    elif total > 0:
        left = wd - total
        share = pct(total, wd)
        if share >= NEAR_PCT:
            add("W4", "WARN", "主程序合计",
                f"主程序侧合计 {fmt_ms(total)} 已占看门狗的 {share:.0f}%（余量 {fmt_ms(left)}）",
                f"余量不到 {100 - NEAR_PCT}%。这一档是本包的工程判断（阈值 {NEAR_PCT}%，"
                "标 `inferred`，不是官方数字），但现场经验是："
                "**余量低于两成时，一次通信重发或一个偶发的大循环就会撞线**。"
                "做法：把 FOR 循环次数降下来、把轮询挪到定时中断、或把大段逻辑拆到慢周期任务里")

    # ---- W2 / W3 实测扫描 ----
    if mx is not None and mx > wd:
        add("W2", "ERROR", "SMW26 最大扫描",
            f"历史最大扫描时间 {fmt_ms(mx)} 超过看门狗 {fmt_ms(wd)}",
            f"官方：**{SCAN_SM['max']}（Maximum_Scan）**是「自进入 RUN 模式起或复位这些值起"
            "所记录的最大扫描时间」。它超了看门狗却还在跑，说明这个峰值出现在**某些特定"
            "工况**（某个分支、某次通信重发、某个 FOR 循环跑满）——这是「偶发停机」的直接证据，"
            "要按最坏工况去砍，不能按平均值")
    if last is not None and last > wd:
        add("W3", "ERROR", "SMW22 上次扫描",
            f"上次扫描时间 {fmt_ms(last)} 超过看门狗 {fmt_ms(wd)}",
            f"官方：**{SCAN_SM['last']}（Last_Scan）**是「最后一次扫描的扫描时间」。"
            "它超了看门狗，说明**现在这一版程序就是跑不过去的**——不是偶发")

    # W4 也要看实测峰值：估算合计没到 80%、但 SMW26 早就到 97% 的情况最常见
    if mx is not None and wd > 0 and mx <= wd and pct(mx, wd) >= NEAR_PCT:
        add("W4", "WARN", "SMW26 最大扫描",
            f"历史最大扫描 {fmt_ms(mx)} 已占看门狗的 {pct(mx, wd):.0f}%"
            f"（余量只剩 {fmt_ms(wd - mx)}）",
            f"余量不到 {100 - NEAR_PCT}%。这一档是本包的工程判断（阈值 {NEAR_PCT}%，"
            "标 `inferred`，不是官方数字）。但 SMW26 是**历史峰值**，它到了九成说明"
            "**最坏工况离撞线只差一点点**——下次通信重发、下次那个分支跑满，就停机了。"
            "做法：按峰值工况去砍，别按平均")

    if mx is not None and mn is not None and mn > 0 and wd > 0:
        spread = mx - mn
        if spread > wd / 2:
            add("W7", "WARN", "扫描时间抖动",
                f"最大 {fmt_ms(mx)} 与最小 {fmt_ms(mn)} 相差 {fmt_ms(spread)}，"
                f"超过看门狗的一半（{fmt_ms(wd / 2)}）",
                f"官方：**{SCAN_SM['min']}** 与 **{SCAN_SM['max']}** 是自进入 RUN 起记录的"
                "最小值与最大值。抖动这么大，通常是**条件分支**造成的——某个分支里有大循环、"
                "通信重发、或者浮点运算密集。做法：把最慢那条路径单独测出来，"
                "用状态表盯 SMW22 在触发那一刻的值")

    # ---- W5 / W6 定时中断 ----
    for r in int_rows(good):
        subj = r["name"] or f"第 {r['line']} 行"
        if r["ms"] is None or r["period"] is None:
            continue
        if r["period"] <= 0:
            add("W10", "ERROR", subj, f"定时间隔填成 {r['period']:g} ms",
                "定时间隔必须大于 0；定时中断的周期寄存器 SMB34/SMB35 是 1~255 ms"
                "（见 `int_check.py`）")
            continue
        if r["ms"] >= r["period"]:
            add("W5", "ERROR", subj,
                f"中断执行时间 {fmt_ms(r['ms'])} 不小于定时间隔 {fmt_ms(r['period'])}",
                "官方把「**定时中断的执行时间大于所设定的定时间隔时间**」列为看门狗超时的"
                "第三条原因。执行时间超过间隔，等于中断还没跑完下一个又来了——"
                "事件会排队堆积，主程序被挤掉，最后报看门狗超时。"
                "做法：中断里只做「取数 + 置标志」，把运算挪到主程序")
        elif pct(r["ms"], r["period"]) >= INT_BUSY_PCT:
            add("W6", "WARN", subj,
                f"中断占用了定时间隔的 {pct(r['ms'], r['period']):.0f}%"
                f"（{fmt_ms(r['ms'])} / {fmt_ms(r['period'])}）",
                f"超过 {INT_BUSY_PCT}% 是本包的工程判断（标 `inferred`）。"
                "占这么多，主程序能用的时间就被压得很薄，而且中断一旦偶发变慢就会踩到 W5。"
                "做法同上：中断只做最少的事")

    # ---- W8 看门狗不是默认值 ----
    if wd_given and wd != WATCHDOG_DEFAULT:
        add("W8", "INFO", "看门狗",
            f"看门狗填的是 {fmt_ms(wd)}，不是官方默认的 {WATCHDOG_DEFAULT} ms",
            "官方这一页只给了 500 ms 这个值，**没有给可设置范围**，所以本包不判它合不合法。"
            "提醒一句：把看门狗调大只是让报警晚一点来，不解决「程序跑不完」；"
            "调小则会让本来能跑的程序停机")

    # ---- W9 估算与实测对不上 ----
    if last is not None and total > 0 and last > 0:
        diff = abs(last - total) / last
        if diff > 0.5:
            add("W9", "WARN", "估算与实测",
                f"实测 SMW22 {fmt_ms(last)}，而按表算出来的主程序合计只有 {fmt_ms(total)}"
                f"（差 {diff * 100:.0f}%）",
                "两者差得多，说明**有耗时来源没算进来**。常见的漏项：通信轮询、"
                "以太网/串口的数据处理、模拟量刷新、库指令（PID/Modbus 库）的内部开销、"
                "以及被 `struct_check.py` S12 抓到的 FOR 循环。先把漏项补进表里再谈砍哪里")

    # ---- 盲区 ----
    if last is None and mx is None and mn is None:
        blind.append("没给 SMW22/24/26 的实测值，W2/W3/W7/W9 未判——"
                     "在状态表里读这三个字（都是毫秒值）就能补上")
    elif last is None:
        blind.append(f"没给 {SCAN_SM['last']}，W3（上次扫描超看门狗）与 W9（估算偏差）未判")
    if mx is not None and mn is None:
        blind.append(f"给了 {SCAN_SM['max']} 但没给 {SCAN_SM['min']}，W7（抖动）未判")
    # 没有中断行 = 这个程序没有定时中断，W5/W6 不适用（不是盲区，否则大多数程序永远退 2）
    if int_rows(good) and not any(r["period"] is not None for r in int_rows(good)):
        blind.append("中断行没给定时间隔，W5/W6 未判")
    if total == 0:
        blind.append("所有行的耗时都是空或 0，W1/W4 未判")

    return findings, blind


# 永远成立、但**不算盲区**的边界说明
BOUNDARY = [
    "只做算术，不做测量——真实扫描周期以 SMW22/24/26 和在线监控为准",
    "看门狗的可设置范围官方这一页没给，不判「你设的值合不合法」",
    f"{NEAR_PCT}% 与 {INT_BUSY_PCT}% 两个阈值是本包工程判断（inferred），不是官方数字",
    "通信、以太网、PROFINET 对扫描时间的贡献官方这一页没写，不判",
    "中断能不能真的按时进入、有没有重入，离线看不到",
]


# ---------------------------------------------------------------- 输出
def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


def render(rows: list[dict], findings: list[dict], blind: list[str]) -> str:
    n_bad = sum(1 for f in findings if f["severity"] in ("ERROR", "WARN"))
    n_info = len(findings) - n_bad
    wd, _ = watchdog_of(rows)
    total = main_total(rows)
    head = (f"{len(rows)} 项耗时；" + (f"{n_bad} 条问题" if n_bad else "没有 ERROR / WARN"))
    if n_info:
        head += f"，{n_info} 条提示"
    lines = ["扫描周期与看门狗预算（离线）", "=" * 44, head]

    cells = [("位置", 18, False), ("类型", 10, False), ("耗时", 11, True),
             ("次数", 7, True), ("合计", 11, True)]
    lines += ["", " ".join(_pad(t, w, rt) for t, w, rt in cells)]
    for r in rows:
        lines.append(" ".join(_pad(t, w, rt) for t, w, rt in [
            (r["name"] or f"第 {r['line']} 行", 18, False),
            (KIND_TEXT.get(r["kind"], r["kind_raw"] or "—"), 10, False),
            (fmt_ms(r["ms"]) if r["ms"] is not None else "—", 11, True),
            (f"{r['count']:g}" if r["count"] is not None else "—", 7, True),
            (fmt_ms(item_ms(r)) if (r["ms"] is not None) else "—", 11, True),
        ]))

    lines += ["", "预算："]
    lines.append(f"  · 主程序侧合计（main + loop + comm + other）　{fmt_ms(total)}")
    lines.append(f"  · 看门狗时间　　　　　　　　　　　　　　　　{fmt_ms(wd)}")
    left = wd - total
    lines.append(f"  · 余量　　　　　　　　　　　　　　　　　　　{fmt_ms(left)}"
                 + (f"（{pct(total, wd):.0f}% 已用）" if wd else ""))
    last, mn, mx = (first_of(rows, "last"), first_of(rows, "min"), first_of(rows, "max"))
    if any(v is not None for v in (last, mn, mx)):
        lines.append(f"  · 实测　{SCAN_SM['last']} {fmt_ms(last) if last is not None else '—'}"
                     f"　{SCAN_SM['min']} {fmt_ms(mn) if mn is not None else '—'}"
                     f"　{SCAN_SM['max']} {fmt_ms(mx) if mx is not None else '—'}")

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
    lines += ["", "官方口径（S7-200 SMART 扫描时间）：",
              f"  · 上次 / 最小 / 最大扫描时间 = **{SCAN_SM['last']} / {SCAN_SM['min']} / "
              f"{SCAN_SM['max']}**（都是毫秒值）",
              f"  · 看门狗时间 **{WATCHDOG_DEFAULT} ms**",
              "  · 看门狗超时的三种原因：① 程序过长 ② 有死循环 "
              "③ **定时中断的执行时间大于所设定的定时间隔时间**",
              "  · 后果：报「致命错误：看门狗超时错误」，**CPU 停机、SF/DIAG 红灯常亮**",
              "", "  · 看全表：`scan_check.py map`；快速算："
              "`scan_check.py budget --main 120 --loop 5000 --loop-time 0.02`"]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 扫描周期与看门狗 —— 官方硬数据与 W 系列", "=" * 56, "",
             "一、官方硬数据（《系统扫描时间》）", ""]
    for label, val in (
        ("上次扫描时间", f"**{SCAN_SM['last']}**（Last_Scan，毫秒值）"),
        ("最小扫描时间", f"**{SCAN_SM['min']}**（Minimum_Scan，自进入 RUN 或复位起）"),
        ("最大扫描时间", f"**{SCAN_SM['max']}**（Maximum_Scan，同上）"),
        ("看门狗时间", f"**{WATCHDOG_DEFAULT} ms**"),
        ("超时原因 ①", "程序过长，执行时间超过看门狗时间 500ms"),
        ("超时原因 ②", "程序中有死循环，执行时间超过看门狗时间 500ms"),
        ("超时原因 ③", "**定时中断的执行时间大于所设定的定时间隔时间**"),
        ("超时后果", "报「致命错误：看门狗超时错误」，**CPU 停机、SF/DIAG 红灯常亮**"),
        ("怎么看扫描时间", "① 在线连接看「PLC 信息」 ② 读 SMW22 / SMW24 / SMW26"),
    ):
        lines.append("  " + _pad(label, 18) + val)

    lines += ["", "二、W 系列 11 条", ""]
    for code, what, sev in (
        ("W0", "数值认不出 / 类型认不出", "ERROR"),
        ("W1", "主程序合计耗时已超过看门狗（必然停机）", "ERROR"),
        ("W2", "SMW26 历史最大超过看门狗（曾经撞过）", "ERROR"),
        ("W3", "SMW22 上次扫描超过看门狗", "ERROR"),
        ("W4", f"SMW26 / 合计已达到看门狗的 {NEAR_PCT}%（余量不足）", "WARN"),
        ("W5", "定时中断执行时间 ≥ 定时间隔（官方第 3 条）", "ERROR"),
        ("W6", f"定时中断占用间隔 {INT_BUSY_PCT}% 以上", "WARN"),
        ("W7", "扫描时间抖动超过看门狗的一半", "WARN"),
        ("W8", f"看门狗不是官方默认的 {WATCHDOG_DEFAULT} ms", "INFO"),
        ("W9", "实测 SMW22 与估算合计差得太多", "WARN"),
        ("W10", "数值可疑（≤0 或大得离谱）", "ERROR"),
    ):
        lines.append("  " + _pad(code, 6) + _pad(sev, 7) + what)

    lines += ["", "三、四个最容易判反的点", "",
              f"  · **{SCAN_SM['max']} 超了看门狗却还在跑**不是矛盾——它记的是**历史峰值**，"
              "说明问题只出现在某些工况，这恰恰是「偶发停机」的证据",
              "  · **看门狗调大不解决问题**：官方只说「执行时间超过看门狗时间就停机」，"
              "调大只是让报警晚点来；而这一页**没给可设置范围**，本包不判合法性",
              "  · **定时中断是第 3 条原因，不是「中断太多」**：官方说的是"
              "「执行时间大于间隔」，也就是**一个中断跑不完下一个又来了**，"
              "事件排队堆积把主程序挤掉",
              "  · **「FOR 循环会分几个周期做完」是错的**：官方——**循环在一个扫描周期"
              "内跑完**，所以「5000 次 × 0.02 ms」是实打实 100 ms 加进这一个周期，"
              "不是摊到很多周期里", "",
              "四、三个数怎么读", "",
              f"  · **{SCAN_SM['last']}** = 最后一次扫描多久 → 看「现在这一版能不能跑」",
              f"  · **{SCAN_SM['min']}** = 进入 RUN 以来最快的一次 → 看「空载有多快」",
              f"  · **{SCAN_SM['max']}** = 进入 RUN 以来最慢的一次 → 看「最坏工况」；"
              "三个值一起看才能判断是「一直慢」还是「偶尔慢」",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_budget(args) -> str:
    """快速算：给几块耗时，直接算余量。"""
    parts: list[tuple[str, float]] = []
    if args.main:
        parts.append(("主程序", args.main))
    if args.loop and args.loop_time:
        parts.append((f"循环 {args.loop:g} 次 × {args.loop_time:g} ms",
                      args.loop * args.loop_time))
    if args.comm:
        parts.append(("通信", args.comm))
    wd = args.watchdog
    total = sum(v for _, v in parts)
    lines = ["扫描周期预算（手算）", "=" * 44, ""]
    for label, v in parts:
        lines.append("  " + _pad(label, 30, False) + _pad(fmt_ms(v), 12, True))
    lines.append("  " + "-" * 42)
    lines.append("  " + _pad("合计", 30, False) + _pad(fmt_ms(total), 12, True))
    lines.append("  " + _pad("看门狗", 30, False) + _pad(fmt_ms(wd), 12, True))
    left = wd - total
    lines.append("  " + _pad("余量", 30, False) + _pad(fmt_ms(left), 12, True))
    lines.append("")
    if total > wd:
        lines.append(f"  **超了 {fmt_ms(total - wd)}**：官方第 1 条原因"
                     "（程序过长、执行时间超过看门狗）——CPU 会停机，SF/DIAG 红灯常亮")
        if args.loop and args.loop_time:
            ok = int((wd - (total - args.loop * args.loop_time)) / args.loop_time)
            lines.append(f"  若只保留主程序与通信，循环次数最多还能到 **{max(ok, 0)}** 次")
    else:
        lines.append(f"  余量占看门狗的 {100 - pct(total, wd):.0f}%"
                     + ("（不足两成，按本包工程判断属于危险区）"
                        if pct(total, wd) >= NEAR_PCT else ""))
        if args.loop and args.loop_time:
            ok = int(left / args.loop_time)
            lines.append(f"  以当前余量，循环最多还能再加 **{max(ok, 0)}** 次")
    if args.int_ms and args.int_period:
        lines.append("")
        lines.append(f"  定时中断：执行 {fmt_ms(args.int_ms)} / 间隔 {fmt_ms(args.int_period)}"
                     f" = {pct(args.int_ms, args.int_period):.0f}%")
        if args.int_ms >= args.int_period:
            lines.append("  **≥ 100%**：官方第 3 条原因（中断执行时间大于定时间隔）")
    lines += ["", "  依据：SMW22/24/26 是上次/最小/最大扫描时间（毫秒）；看门狗 500 ms。",
              "  两个阈值是本包工程判断（inferred），不是官方数字。"]
    return "\n".join(lines)


# ---------------------------------------------------------------- demo
_DEMO_COLS = ["位置", "类型", "耗时", "次数", "定时间隔",
              "看门狗", "上次扫描", "最小扫描", "最大扫描"]
_DEMO_ROWS = [
    ["主程序逻辑", "main", "18", "", "", "500", "142", "12", "486"],
    ["数据采集 FOR", "loop", "0.03", "4000", "", "", "", "", ""],
    ["以太网轮询", "comm", "6", "", "", "", "", "", ""],
    ["100ms 中断", "int", "95", "", "100", "", "", "", ""],
    ["20ms 中断", "int", "4", "", "20", "", "", "", ""],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="扫描周期与看门狗预算核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例扫描表 CSV")
    sub.add_parser("map", help="打印官方硬数据与 W 系列规则表")

    b = sub.add_parser("budget", help="手算余量")
    b.add_argument("--watchdog", type=float, default=float(WATCHDOG_DEFAULT), help="看门狗时间（ms），默认 500")
    b.add_argument("--main", type=float, default=0.0, help="主程序耗时 ms")
    b.add_argument("--loop", type=float, default=0.0, help="循环次数")
    b.add_argument("--loop-time", type=float, default=0.0, dest="loop_time",
                   help="单次循环耗时 ms")
    b.add_argument("--comm", type=float, default=0.0, help="通信耗时 ms")
    b.add_argument("--int-ms", type=float, default=0.0, dest="int_ms",
                   help="中断执行时间 ms")
    b.add_argument("--int-period", type=float, default=0.0, dest="int_period",
                   help="定时间隔 ms")

    p = sub.add_parser("check", help="核对扫描周期预算")
    p.add_argument("table", help="扫描表 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "budget":
        if not any([args.main, args.loop, args.comm, args.int_ms]):
            print("至少给一个：--main / --loop+--loop-time / --comm / --int-ms",
                  file=sys.stderr)
            return 3
        print(render_budget(args))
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
        print(render(rows, findings, blind))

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
