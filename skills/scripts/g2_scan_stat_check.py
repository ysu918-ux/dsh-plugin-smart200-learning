#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_scan_stat_check.py — G2 多任务扫描时间统计核对（离线，不连设备）。

一句话：`scan_check.py` 管**主循环预算与看门狗**（只认 `SMW22/24/26`，单位 **毫秒**），
这一版管 **G2 新增的三组任务统计量**——OB2 任务、Motion 运动任务、
以及 MAIN 的**微秒档**。它算的是「这些统计量本身对不对、占周期多少」。

钉五类事：

1. **MAIN 的扫描时间有两套地址，单位不同、位宽不同**。老的是 `SMW22/24/26`
   （WORD，**毫秒**，只有上次/最小/最大三个）；G2 新增 `SMD520/524/528/532`
   （DWORD，**微秒**，多了平均值）。同一件事两套地址，**混读就是差 1000 倍**——
   把 3200 微秒当成 3200 毫秒，会得出「扫描周期 3.2 秒」这种结论，然后去删程序。
2. **OB2 与 Motion 是 G2 才有的两个新任务**，各有七个字：上次 / 最小 / 最大 /
   平均 / **超出周期次数** / **运行周期** / **存在位**。
3. **「超出周期次数」比「最大值」更直接**。最大值只告诉你最坏一次有多坏，
   超出次数告诉你**这件事发生过几次**——偶发超时看次数，性能评估看最大值。
4. **统计量之间有硬约束，违反就是抄错了**：最小 ≤ 上次 ≤ 最大、平均必须落在
   [最小, 最大] 之间。这四条不等式不需要任何官方阈值，纯逻辑就能判。
5. **存在位是前置条件**。`SMB474`（OB2）/ `SMB475`（Motion）说这个任务不存在时，
   那七个字没有意义——读到非零值只说明**抄错了行**或**读错了地址**。
6. **位宽不一样，别照抄**。OB2 与 Motion 的七个字全是 **WORD**（16 位），
   存微秒只能表到 **65.535 ms**；MAIN 的微秒档四个字是 **DWORD**（32 位）。
   写进表里的数超过位宽上限，那一定不是从 SM 区读出来的（U11）。

它查这些（U 系列，共 12 条）：
  U0  ERROR  任务名 / 数值 认不出
  U1  ERROR  最小值大于最大值
  U2  ERROR  上次值大于最大值
  U3  ERROR  平均值不在 [最小, 最大] 区间内
  U4  ERROR  最大值超过运行周期（这个任务一个周期跑不完）
  U5  WARN   最大值占用运行周期过高（默认 80%）
  U6  ERROR  超出次数 > 0 但最大值没超周期（两者对不上）
  U7  ERROR  存在位说「否」但统计量有非零值
  U8  WARN   数值疑似填错单位（毫秒档填了微秒值，或反过来）
  U9  ERROR  MAIN 的毫秒档与微秒档对不上（同一台 CPU 不该出现两个答案）
  U10 INFO   汇总（三组任务的占用率对比、谁最紧）
  U11 ERROR  数值超过该地址的位宽上限（WORD 65535 / DWORD 4294967295）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python g2_scan_stat_check.py map
  python g2_scan_stat_check.py codes
  python g2_scan_stat_check.py demo
  python g2_scan_stat_check.py calc --task OB2 --max 4800 --cycle 2000 --exceed 12
  python g2_scan_stat_check.py check 扫描统计表.csv [--json]

扫描统计表 CSV 列（一行一次读数；同一个任务可以填多行，比如优化前后各抄一行）：
  任务,上次,最小,最大,平均,超出次数,运行周期,存在

  任务      MAIN-ms / MAIN-us / OB2 / Motion（MAIN-ms 填毫秒，其余填微秒）
  超出次数  只有 OB2 与 Motion 有这一项，其余留空
  运行周期  只有 OB2 与 Motion 有这一项，其余留空
  存在      只有 OB2 与 Motion 有这一项，填 是/否

来源：地址、名称、单位与「V3 G2（V3.2）」的引入标记，全部取自本包
`references/system-symbols.md`——**那张表是离线从工程文件内置的系统符号表里抽出来的**
（147 个 V2 工程逐条一致；V3 G2 为 448 条，本机唯一 G2 工程），证据级别 **observed**，
不是官方手册正文。中文说明也是软件里带的。
**本工具只做一致性判定与占用率算术，不引入新数字。**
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
T_MAIN_MS = "MAIN_ms"
T_MAIN_US = "MAIN_us"
T_OB2 = "OB2"
T_MOTION = "Motion"

# 三组任务 + MAIN 的两个档位。地址取自 references/system-symbols.md（observed）。
TASKS = {
    T_MAIN_MS: {
        "label": "MAIN 主循环（毫秒档）",
        "unit": "ms",
        "fw": "V2（V2.8）",
        "addr": {"last": "SMW22", "min": "SMW24", "max": "SMW26"},
        "fields": ("last", "min", "max"),
    },
    T_MAIN_US: {
        "label": "MAIN 主循环（微秒档，G2）",
        "unit": "us",
        "fw": "V3 G2（V3.2）",
        "addr": {"last": "SMD520", "min": "SMD524", "max": "SMD528",
                 "avg": "SMD532"},
        "fields": ("last", "min", "max", "avg"),
    },
    T_OB2: {
        "label": "OB2 任务（G2）",
        "unit": "us",
        "fw": "V3 G2（V3.2）",
        "addr": {"last": "SMW450", "min": "SMW452", "max": "SMW454",
                 "avg": "SMW458", "exceed": "SMW456", "cycle": "SMW460",
                 "exist": "SMB474"},
        "fields": ("last", "min", "max", "avg", "exceed", "cycle", "exist"),
    },
    T_MOTION: {
        "label": "Motion 运动任务（G2）",
        "unit": "us",
        "fw": "V3 G2（V3.2）",
        "addr": {"last": "SMW462", "min": "SMW464", "max": "SMW466",
                 "avg": "SMW470", "exceed": "SMW468", "cycle": "SMW472",
                 "exist": "SMB475"},
        "fields": ("last", "min", "max", "avg", "exceed", "cycle", "exist"),
    },
}

TASK_ALIAS = {
    "MAIN-MS": T_MAIN_MS, "MAIN_MS": T_MAIN_MS, "MAINMS": T_MAIN_MS,
    "MAIN毫秒": T_MAIN_MS, "主循环毫秒": T_MAIN_MS, "MAIN(MS)": T_MAIN_MS,
    "MAIN-US": T_MAIN_US, "MAIN_US": T_MAIN_US, "MAINUS": T_MAIN_US,
    "MAIN微秒": T_MAIN_US, "主循环微秒": T_MAIN_US, "MAIN(US)": T_MAIN_US,
    "OB2": T_OB2, "OB2任务": T_OB2, "OB2TASK": T_OB2,
    "MOTION": T_MOTION, "运动": T_MOTION, "运动任务": T_MOTION,
    "MC": T_MOTION, "MOTION任务": T_MOTION,
}

FIELD_LABEL = {
    "last": "上次扫描",
    "min": "最小扫描",
    "max": "最大扫描",
    "avg": "平均扫描",
    "exceed": "超出周期次数",
    "cycle": "运行周期",
    "exist": "存在位",
}

# 占用率阈值（本包工程判断，不是官方数字）
BUSY_PCT = 80.0

# 毫秒档「最大」超过这个值基本可以断定填的是微秒
MS_SUSPECT = 1000
# 微秒档「最大」低于这个值基本可以断定填的是毫秒
US_SUSPECT = 100

# 各统计字的位宽上限（取自 system-symbols.md 的类型列）
# OB2 / Motion 的七个字全是 WORD；MAIN 的微秒档四个字是 DWORD
WORD_MAX = 65535
DWORD_MAX = 4294967295
TASK_LIMIT = {
    T_MAIN_MS: WORD_MAX,
    T_MAIN_US: DWORD_MAX,
    T_OB2: WORD_MAX,
    T_MOTION: WORD_MAX,
}

BOUNDARY = [
    "地址与单位取自工程内置系统符号表（observed），不是官方手册正文："
    "`references/system-symbols.md` 那张表是从 147 个 V2 工程（逐条一致）与本机"
    "唯一 G2 工程的内置符号表里抽出来的。中文说明也是软件里带的，"
    "与手册措辞可能不同，以软件里的系统符号表为准",
    "算的是统计量的一致性与占用率，不是测量：这些字本身由 CPU 写，"
    "工具只能判「你抄下来的这组数自相矛盾吗」「占周期多少」；"
    "真实扫描时间仍以在线监控为准",
    "「超出周期次数」的判定依赖「运行周期」那一栏：官方没给这两个字的"
    "比较公式，本工具按「最大值 > 运行周期 即超一次」推；"
    "次数与实际记录窗口的关系（有没有溢出、什么时候清零）官方未写，不判",
    "占用率阈值 80% 是本包工程判断（inferred），不是官方数字；"
    "官方只给「超出周期次数」这个计数，没给「多少算忙」的分级",
    "MAIN 两套地址的交叉校验按 25% 容差：毫秒档是截断取整，"
    "3 ms 可能是 3400 us，所以容差不能按精确值算；差异超容差只说明"
    "其中一处抄错了，不能反推哪一处错",
    "OB2 与 Motion 的统计字是 WORD，存微秒只能表到 65.535 ms："
    "真跑到这个量级时读到的数会回绕，官方没写溢出后的行为，本工具不判；"
    "U11 只判「表里的数超过位宽上限」这一种确定的抄写错误",
    "`MC_USER_TASK` 的扫描速率没有系统符号地址：官方概述页说 PLC 信息页"
    "新增了这一项，但系统符号表里查不到对应地址，所以本工具不判，"
    "要看只能到软件的 PLC 信息页看",
    "统计表离线读不到（`.smart` 的 zlib 明文里没有运行时统计值这一层），"
    "表必须人工从在线监控或程序里读 SM 区抄过来，工具不猜",
    "不连设备、不读实时值、不启停：只回答「这组数在纸面上对不对」",
]

CHECK_CODES = ["U0", "U1", "U2", "U3", "U4", "U5",
               "U6", "U7", "U8", "U9", "U10", "U11"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

HEADER = "任务,上次,最小,最大,平均,超出次数,运行周期,存在"


# ---------------------------------------------------------------- 归一化
def _up(text: str | None) -> str:
    return str(text or "").strip().upper().replace(" ", "").replace("\u3000", "")


def norm_task(text: str | None) -> str | None:
    s = _up(text)
    if not s:
        return None
    if s in TASK_ALIAS:
        return TASK_ALIAS[s]
    s2 = s.replace("-", "_").replace("(", "").replace(")", "")
    for k, v in TASK_ALIAS.items():
        if k.replace("-", "_").replace("(", "").replace(")", "") == s2:
            return v
    return None


def parse_num(text: str | None, label: str = "数值") -> tuple[int | None, str | None]:
    if text is None:
        return None, None
    s = str(text).strip().replace(" ", "").replace("\u3000", "")
    if s == "":
        return None, None
    if not re.match(r"^[+-]?\d+$", s):
        return None, f"{label}「{text}」认不出——这里要写十进制整数"
    v = int(s)
    if v < 0:
        return None, f"{label}「{text}」是负数，统计时间不可能是负的"
    return v, None


def parse_bool(text: str | None) -> tuple[bool | None, str | None]:
    s = _up(text)
    if not s:
        return None, None
    if s in ("是", "Y", "YES", "1", "TRUE", "T", "有", "存在", "√", "开"):
        return True, None
    if s in ("否", "N", "NO", "0", "FALSE", "F", "无", "不存在", "×", "-", "关"):
        return False, None
    return None, (f"存在位「{text}」认不出——填 是 / 否 / 开 / 关 / √ / × 都认，"
                    "空着表示没填（进盲区，不当成否）")


# ---------------------------------------------------------------- 核算
def build_entry(line: int, task_txt: str, last_txt: str, min_txt: str,
                max_txt: str, avg_txt: str, exceed_txt: str,
                cycle_txt: str, exist_txt: str) -> dict:
    task = norm_task(task_txt)
    vals: dict[str, int | None] = {}
    errs: list[str] = []
    bad: list[str] = []
    for key, raw in (("last", last_txt), ("min", min_txt), ("max", max_txt),
                     ("avg", avg_txt), ("exceed", exceed_txt),
                     ("cycle", cycle_txt)):
        v, e = parse_num(raw, FIELD_LABEL[key])
        if e:
            errs.append(e)
            bad.append(key)
        vals[key] = v
    exist, e = parse_bool(exist_txt)
    if e:
        errs.append(e)
        bad.append("exist")
    return {
        "line": line, "raw_task": task_txt, "task": task,
        "vals": vals, "exist": exist, "errs": errs, "bad": bad,
    }


def analyze(entries: list[dict], busy_pct: float = BUSY_PCT) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, msg_, hint=""):
        findings.append({"code": code, "severity": sev, "msg": msg_, "hint": hint})

    by_task: dict[str, dict] = {}

    for e in entries:
        task = e.get("task")
        if task is None:
            add("U0", "ERROR",
                f"第 {e['line']} 行任务名「{e.get('raw_task') or '（空）'}」认不出",
                "只认 MAIN-ms / MAIN-us / OB2 / Motion（别名：主循环毫秒、主循环微秒、"
                "运动任务、MC 也认）")
            continue
        for msg in e.get("errs") or []:
            add("U0", "ERROR", f"第 {e['line']} 行：{msg}", "")
        by_task.setdefault(task, e)

    # 逐行判定：同一个任务可以填多行（不同时刻各抄一行），每行独立查，
    # 不能按任务名去重——去重会把第二行静默吞掉
    for e in entries:
        task = e.get("task")
        if task is None:
            continue
        meta = TASKS[task]
        unit = meta["unit"]
        v = e["vals"]
        tag = f" {meta['label']}"
        ln = f"第 {e['line']} 行{tag}"

        last, mn, mx = v.get("last"), v.get("min"), v.get("max")
        avg, exceed, cycle = v.get("avg"), v.get("exceed"), v.get("cycle")

        # ---- U7 存在位说否却有值
        if meta["addr"].get("exist") and e.get("exist") is False:
            nonzero = [FIELD_LABEL[k] for k in ("last", "min", "max", "avg",
                                                "exceed", "cycle")
                       if v.get(k)]
            if nonzero:
                add("U7", "ERROR",
                    f"{ln}：存在位填「否」，但{'、'.join(nonzero)}有值",
                    f"`{meta['addr']['exist']}` 说这个任务不存在时，"
                    f"那七个统计字没有意义——读到非零只说明**抄错了行**或"
                    f"**读错了地址**。先把存在位与地址核对一遍，别去解释这些数")

        # ---- U1 最小 > 最大
        if mn is not None and mx is not None and mn > mx:
            add("U1", "ERROR",
                f"{ln}：最小值 {mn} 大于最大值 {mx}（单位 {unit}）",
                "最小 ≤ 最大是定义决定的，不需要任何官方阈值。"
                "这两个字抄反了，或者把两次不同时间点的读数混在一行")

        # ---- U2 上次 > 最大
        if last is not None and mx is not None and last > mx:
            add("U2", "ERROR",
                f"{ln}：上次值 {last} 大于最大值 {mx}（单位 {unit}）",
                "最大值应覆盖进入 RUN 以来的**每一次**扫描，包括最近这一次。"
                "上次大于最大只有两种可能：抄错了，或者最大值那一个字"
                "还没被这次扫描刷新（后者只在刚进入 RUN 的一瞬间成立）")

        # ---- U3 平均不在区间
        if avg is not None and mn is not None and mx is not None:
            if not (mn <= avg <= mx):
                add("U3", "ERROR",
                    f"{ln}：平均值 {avg} 不在 [{mn}, {mx}] 区间内（单位 {unit}）",
                    "平均值必然是若干次采样的算术平均，落在最小与最大之间。"
                    "落在外面说明三个字里至少有一个抄错了")

        # ---- U4 / U5 / U6 与运行周期比
        if cycle is not None:
            if cycle == 0:
                add("U4", "ERROR",
                    f"{ln}：运行周期填了 0",
                    "运行周期为 0 时占用率无法计算，也没法判「超没超」。"
                    "这一项要填这个任务被设定成多久跑一次")
            elif mx is not None:
                over = mx > cycle
                pct = 100.0 * mx / cycle
                if over:
                    times = f"，超出 {mx - cycle}"
                    extra = ""
                    if exceed is not None:
                        extra = (f"；表里记的超出次数是 {exceed}"
                                 if exceed else "；但表里记的超出次数是 0，两者对不上")
                    add("U4", "ERROR",
                        f"{ln}：最大值 {mx} 超过运行周期 {cycle}"
                        f"（占用 {pct:.0f}%{times}）{extra}",
                        "最大值超过周期意味着**这一次任务没在下一个周期到来前跑完**——"
                        "它会挤占后续周期，并且 `超出周期次数` 那一栏应该不为 0。"
                        "要么把这个任务的活减下来，要么把周期放长")
                elif pct >= busy_pct:
                    if avg is not None and cycle:
                        avg_txt = f"这一行的平均占用是 {100.0 * avg / cycle:.0f}%。"
                    else:
                        avg_txt = "这组没填平均值，看不出常态占用。"
                    add("U5", "WARN",
                        f"{ln}：最大值占运行周期 {pct:.0f}%，高于 {busy_pct:.0f}% 阈值",
                        "阈值是本包工程判断（inferred），不是官方数字。"
                        "占用高不一定是错，但余量薄——再加一点活就会变成 U4。"
                        + avg_txt)

                # ---- U6 超出次数 > 0 但最大值没超
                if exceed is not None and exceed > 0 and not over:
                    add("U6", "ERROR",
                        f"{ln}：超出次数 {exceed}，但最大值 {mx} 没超过周期 {cycle}",
                        "两个数对不上。要么「运行周期」填大了（那不是这一档的实际周期），"
                        "要么超出次数是从别的任务抄过来的。"
                        "次数是累计值、进 RUN 才清零，换过周期的话历史次数会留着——"
                        "这种情况要说明是哪一段时期记的")
        elif mx is not None and meta["addr"].get("cycle"):
            blind.append(f"{meta['label']} 没填运行周期——"
                         f"没法判 U4/U5/U6（占用率与超出次数都要跟周期比）")

        # ---- U11 数值超过该地址的位宽上限
        lim = TASK_LIMIT.get(task)
        if lim:
            over_f = [FIELD_LABEL[k] for k in ("last", "min", "max", "avg",
                                               "exceed", "cycle")
                      if v.get(k) is not None and v[k] > lim]
            if over_f:
                kind = "WORD（16 位）" if lim == WORD_MAX else "DWORD（32 位）"
                add("U11", "ERROR",
                    f"{ln}：{'、'.join(over_f)}超过 {kind}上限 {lim}（单位 {unit}）",
                    f"这一组的统计字是 {kind}，最大只能表示 {lim}；"
                    f"单位是{unit}，换成毫秒就是 {lim / 1000:,.3f} ms。"
                    f"写进表里的数超过上限，说明这一格"
                    f"**不是从 SM 区读出来的**——多半是手算的、或者按毫秒换算后"
                    f"填进了微秒档。MAIN 的微秒档是 DWORD，能到 4294967295 us，"
                    f"两组位宽不一样，别照抄")

        # ---- U8 单位疑似错填
        if mx is not None:
            if unit == "ms" and mx >= MS_SUSPECT:
                add("U8", "WARN",
                    f"{ln}：最大值 {mx} ms 太大了，疑似把微秒值填进了毫秒档",
                    f"毫秒档是 `{meta['addr']['max']}`（WORD，毫秒）；"
                    f"微秒档是 `SMD528`（DWORD，微秒）。{mx} ms = {mx / 1000:.3g} 秒，"
                    f"看门狗默认 500 ms 早就停机了。**差 1000 倍是这一组最常见的错**")
            if unit == "us" and mx < US_SUSPECT and mx > 0:
                add("U8", "WARN",
                    f"{ln}：最大值 {mx} us 太小了，疑似把毫秒值填进了微秒档",
                    f"微秒档里 {mx} us = {mx / 1000:.3g} ms，一个扫描周期不可能这么短。"
                    f"毫秒档是 `SMW26`（WORD，毫秒）；微秒档是 `SMD528`（DWORD，微秒）")

        # ---- 盲区：缺关键项（解析失败的那几项已经由 U0 报过，不再算盲区）
        bad = set(e.get("bad") or ())
        missing = [FIELD_LABEL[k] for k in ("last", "min", "max")
                   if v.get(k) is None and k not in bad]
        if missing and meta["fields"]:
            blind.append(f"{meta['label']} 缺{'、'.join(missing)}——"
                         f"这几条一致性判定（U1/U2/U3）做不了")

    # ---- U9 MAIN 两档交叉校验
    if T_MAIN_MS in by_task and T_MAIN_US in by_task:
        e_ms, e_us = by_task[T_MAIN_MS], by_task[T_MAIN_US]
        a, b = e_ms["vals"], e_us["vals"]
        for key in ("last", "min", "max"):
            ms, us = a.get(key), b.get(key)
            if ms is None or us is None:
                continue
            tol = max(1000, int(ms * 1000 * 0.25))
            if abs(us - ms * 1000) > tol:
                add("U9", "ERROR",
                    f"MAIN 的{FIELD_LABEL[key]}两档对不上（第 {e_ms['line']} 行 "
                    f"{ms} ms ≈ {ms * 1000} us，第 {e_us['line']} 行却写 {us} us）",
                    "同一台 CPU 的同一件事不该有两个答案。"
                    "毫秒档是 `SMW22/24/26`（WORD，毫秒），微秒档是 `SMD520/524/528`"
                    "（DWORD，微秒）。**差 1000 倍、或者其中一个抄错了行**，"
                    "容差按 25% 是因为毫秒档是截断取整（3 ms 可能是 3400 us）")

    # ---- U10 汇总
    if by_task:
        rows = []
        for task, e in by_task.items():
            meta = TASKS[task]
            v = e["vals"]
            if v.get("max") is None:
                continue
            if v.get("cycle"):
                pct = 100.0 * v["max"] / v["cycle"] if v["cycle"] else 0.0
                rows.append((pct, f"{meta['label']} 最大 {v['max']} {meta['unit']}"
                                   f" / 周期 {v['cycle']} = {pct:.0f}%"))
            else:
                rows.append((-1.0, f"{meta['label']} 最大 {v['max']} {meta['unit']}"
                                   f"（无周期，不算占用率）"))
        rows.sort(reverse=True)
        tight = rows[0][1] if rows and rows[0][0] >= 0 else "无（没有带周期的任务）"
        nrow = sum(1 for e in entries if e.get("task"))
        extra = f"、{nrow} 行" if nrow != len(by_task) else ""
        add("U10", "INFO",
            f"共 {len(by_task)} 组任务{extra}，最紧的是：{tight}",
            "\n".join(t for _, t in rows) or "没有可比的项")

    return findings, blind


# ---------------------------------------------------------------- 读表
def _cell(row: list[str], idx: dict, name: str) -> str:
    i = idx.get(name)
    return row[i].strip() if i is not None and i < len(row) else ""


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
    if "任务" not in head:
        return [], "表头要有「任务」列（其余列可选）"
    idx = {n: i for i, n in enumerate(head)}

    out: list[dict] = []
    for n, r in enumerate(rows[1:], start=2):
        out.append(build_entry(
            n, _cell(r, idx, "任务"), _cell(r, idx, "上次"), _cell(r, idx, "最小"),
            _cell(r, idx, "最大"), _cell(r, idx, "平均"),
            _cell(r, idx, "超出次数"), _cell(r, idx, "运行周期"),
            _cell(r, idx, "存在")))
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
    L = ["G2 多任务扫描时间统计（离线速查）", "=" * 56, ""]

    L.append("四组统计量（MAIN 两档 / OB2 / Motion）× 七个统计字"
             "（地址与单位取自工程内置系统符号表，observed）")
    for task, meta in TASKS.items():
        L.append("")
        lim = TASK_LIMIT.get(task)
        kind = ""
        if lim:
            kind = ("   WORD（最大 65535）" if lim == WORD_MAX
                    else "   DWORD（最大 4294967295）")
        L.append(f"  {meta['label']}   单位 {meta['unit']}   {meta['fw']}{kind}")
        for k in ("last", "min", "max", "avg", "exceed", "cycle", "exist"):
            addr = meta["addr"].get(k)
            if addr:
                L.append(f"    {_pad(FIELD_LABEL[k], 14)} {addr}")
        if task == T_MAIN_MS:
            L.append("    （只有三项，没有平均 / 超出次数 / 运行周期 / 存在位）")
        if task == T_MAIN_US:
            L.append("    （多了平均值，但没有超出次数 / 运行周期 / 存在位）")

    L += ["",
          "**MAIN 有两套地址，单位不同、位宽不同**——这是最容易错的一处：",
          "  SMW22/24/26  WORD  毫秒  老地址，只有上次/最小/最大",
          "  SMD520/524/528/532  DWORD  微秒  G2 新增，多了平均值",
          "  两档差 1000 倍：把 SMD528 的 3200 当毫秒读，就是 3.2 秒，",
          "  会得出「扫描周期 3.2 秒」，然后去删程序。",
          "",
          "统计量之间的硬约束（不需要任何官方阈值）：",
          "  最小 ≤ 上次 ≤ 最大，且 最小 ≤ 平均 ≤ 最大",
          "  最大值 > 运行周期  →  这一次没跑完，超出次数应不为 0",
          ""]

    L.append("不判的两处")
    L.append("  · MC_USER_TASK 的扫描速率：官方概述页说 PLC 信息页新增了，"
             "但系统符号表里查不到地址")
    L.append("  · 超出次数的清零时机与记录窗口：官方未写")
    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def render_codes() -> str:
    L = ["g2_scan_stat_check.py — G2 多任务扫描时间统计核对", "",
         "检查码（U 系列，共 12 条）："]
    for code, sev, msg in (
        ("U0", "ERROR", "任务名 / 数值 认不出"),
        ("U1", "ERROR", "最小值大于最大值"),
        ("U2", "ERROR", "上次值大于最大值"),
        ("U3", "ERROR", "平均值不在 [最小, 最大] 区间内"),
        ("U4", "ERROR", "最大值超过运行周期（一个周期跑不完）"),
        ("U5", "WARN", "最大值占用运行周期过高（默认 80%）"),
        ("U6", "ERROR", "超出次数 > 0 但最大值没超周期"),
        ("U7", "ERROR", "存在位说「否」但统计量有非零值"),
        ("U8", "WARN", "数值疑似填错单位（毫秒/微秒混填）"),
        ("U9", "ERROR", "MAIN 的毫秒档与微秒档对不上"),
        ("U10", "INFO", "汇总（三组任务占用率对比）"),
        ("U11", "ERROR", "数值超过该地址的位宽上限（WORD/DWORD）"),
    ):
        L.append(f"  {code:4s} {sev:5s} {msg}")
    L += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 有盲区 / 3 输入错", "",
          "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_calc(entry: dict, busy_pct: float) -> str:
    meta = TASKS[entry["task"]]
    v = entry["vals"]
    L = ["G2 扫描统计判定（单任务）", "=" * 56, ""]
    L.append(f"  任务  {meta['label']}    单位 {meta['unit']}    {meta['fw']}")
    L.append("")
    for k in ("last", "min", "max", "avg", "exceed", "cycle"):
        if v.get(k) is not None:
            u = "次" if k == "exceed" else meta["unit"]
            L.append("  " + _pad(FIELD_LABEL[k], 16) + f"{v[k]:>8d}  {u}"
                     + (f"   → {meta['addr'][k]}" if k in meta["addr"] else ""))
    if entry.get("exist") is not None:
        L.append("  " + _pad("存在位", 16)
                 + _pad("是" if entry["exist"] else "否", 8, right=True)
                 + (f"   → {meta['addr']['exist']}" if "exist" in meta["addr"] else ""))
    L.append("")
    findings, blind = analyze([entry], busy_pct)
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    if not hard:
        L.append("  这组数没查出问题。")
    else:
        for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]], int(x["code"][1:]))):
            _emit(L, {**f, "msg": f["msg"].split("：", 1)[-1]})
    if blind:
        L.append("")
        L.append("  盲区：")
        for b in blind:
            L.append(f"  · {b}")
    L += ["", "  扫描预算与看门狗看 scan_check.py（只认 SMW22/24/26，毫秒档）。"]
    return "\n".join(L)


def render(entries: list[dict], findings: list[dict], blind: list[str]) -> str:
    L = ["G2 多任务扫描时间统计核对", "=" * 56, ""]

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings if f["severity"] == "INFO"]
    hard.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], int(x["code"][1:])))

    if not hard:
        L.append("  这组数没查出问题。")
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


DEMO = """任务,上次,最小,最大,平均,超出次数,运行周期,存在
MAIN-ms,3,2,15,,,,
MAIN-us,3200,2800,25000,4100,,,
OB2,1200,900,4800,1500,12,2000,是
Motion,800,700,3200,900,0,4000,是
MAIN-ms,900,800,3200,,,,
MAIN-us,50,40,80,60,,,
OB2,100,900,500,,0,2000,是
OB2,900,100,500,300,0,2000,是
OB2,300,100,500,900,0,2000,是
OB2,100,50,200,120,0,2000,否
Motion,800,700,1500,900,3,4000,是
OB2,1200,900,1480,1100,0,70000,是
Bad,100,50,200,120,0,2000,是
OB2,1.5,50,200,120,0,2000,是
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="g2_scan_stat_check.py",
        description="S7-200 SMART G2 多任务扫描时间统计核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：三组任务的地址表、单位、约束、不判的两处")
    sub.add_parser("codes", help="检查码说明")
    sub.add_parser("demo", help="输出一份故意留错的扫描统计表 CSV")

    pc = sub.add_parser("calc", help="单任务快速判定")
    pc.add_argument("--task", default="", help="MAIN-ms / MAIN-us / OB2 / Motion")
    pc.add_argument("--last", default="", help="上次扫描")
    pc.add_argument("--min", default="", help="最小扫描")
    pc.add_argument("--max", default="", help="最大扫描")
    pc.add_argument("--avg", default="", help="平均扫描")
    pc.add_argument("--exceed", default="", help="超出周期次数")
    pc.add_argument("--cycle", default="", help="运行周期")
    pc.add_argument("--exist", default="", help="存在位：是/否")
    pc.add_argument("--busy", default="", help=f"占用率阈值（默认 {BUSY_PCT:.0f}%%）")

    pk = sub.add_parser("check", help="核对扫描统计表 CSV")
    pk.add_argument("file", help="扫描统计表 CSV（扫描周期、占用率、诊断位）")
    pk.add_argument("--busy", default="", help=f"占用率阈值（默认 {BUSY_PCT:.0f}%%）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    def busy_of(txt: str) -> float:
        s = str(txt or "").strip().replace("%", "")
        if not s:
            return BUSY_PCT
        try:
            v = float(s)
        except ValueError:
            return BUSY_PCT
        return v if v > 1 else v * 100.0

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
        if not args.task.strip():
            print("输入有问题：calc 至少给 --task（MAIN-ms / MAIN-us / OB2 / Motion）")
            return 3
        entry = build_entry(1, args.task, args.last, args.min, args.max,
                            args.avg, args.exceed, args.cycle, args.exist)
        if entry["task"] is None:
            print(f"输入有问题：任务名「{args.task}」认不出——"
                  f"只认 MAIN-ms / MAIN-us / OB2 / Motion")
            return 3
        if entry["errs"]:
            print(f"输入有问题：{entry['errs'][0]}")
            return 3
        if all(v is None for v in entry["vals"].values()) and entry["exist"] is None:
            print("输入有问题：至少给一个数值（--last / --min / --max / --avg / "
                  "--exceed / --cycle / --exist）")
            return 3
        b = busy_of(args.busy)
        print(render_calc(entry, b))
        findings, _ = analyze([entry], b)
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        return 1 if hard else 0

    if args.cmd == "check":
        path = Path(args.file)
        entries, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        b = busy_of(args.busy)
        findings, blind = analyze(entries, b)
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
