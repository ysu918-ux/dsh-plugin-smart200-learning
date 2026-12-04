#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""for_next_check.py —— FOR-NEXT 循环：跑几次、嵌套几层、这一圈吃掉多少扫描时间。

离线只读。读一张现场表（CSV），判「循环少跑一次 / 嵌套超 8 层 / 加了循环扫描周期
变长甚至停机」这条链断在哪一环。

唯一依据：官方《FOR-NEXT循环指令》materialaggregation_429.html（2024-01-10）；
第五节那条推断的旁证是《计数器指令》materialaggregation_432.html（2024-01-10）。

用法：
  python scripts/for_next_check.py map
  python scripts/for_next_check.py paths
  python scripts/for_next_check.py demo
  python scripts/for_next_check.py check 循环表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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

# 官方：可以嵌套，嵌套深度为 8 层
DEPTH_MAX = 8

# 官方：每条 FOR 指令需要有一条 NEXT 指令与之成对出现
NEXT_YES = "有"
NEXT_NO = "没有"
NEXT_UNK = "不确定"
NEXTS = (NEXT_YES, NEXT_NO, NEXT_UNK)

# INIT / FINAL 是 INT（16 位有符号常数）
INT_LO, INT_HI = -32768, 32767

# 循环体里不该出现的东西（官方对「子程序同周期多次调用」写过，对 FOR 是推断）
LOOP_WORDS = ("上升沿", "下降沿", "沿", "定时器", "TONR", "TON", "TOF",
              "计数器", "CTUD", "CTU", "CTD")

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

CHECK_CODES = tuple(f"FN{i}" for i in range(7))
# FN4 是「预算可能不够、要看整段程序」；FN5 是推断（官方只对子程序写了那句）
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["FN4"] = "WARN"
SEVERITY["FN5"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "FN0": "认不出 / 填错（设备空、层或起止值或耗时不是数）",
    "FN1": "FOR 没有配对的 NEXT",
    "FN2": "嵌套深度超过 8 层",
    "FN3": "起始值大于终止值，循环体一次都不执行",
    "FN4": "这一圈的耗时超过目标扫描周期",
    "FN5": "循环体里用了上升沿 / 定时器 / 计数器",
    "FN6": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不读工程、不连 CPU、不反汇编程序",
    "指令的执行时间官方这一页没给，单次耗时必须现场量或估，本工具不编",
    "看门狗的默认时间与「会不会真的停机」要看整段程序，归 scan-check.md",
    "循环体里改 FINAL 是官方给的退出手段，合法，不判写法好坏",
    "循环体内的间接寻址越界（用 INDX 当指针）归 pointer-addressing.md",
    "V3.x 与 V2.x 在循环上的差异官方这一页没写，不跨代外推",
    "循环期间来了中断会怎样官方这一页没写，不判",
    "FOR 与 NEXT 之外的循环写法（跳转拼出来的循环）不在本页范围",
    "循环体里调用子程序、子程序里再用定时器或计数器，这种间接情形不判",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "blk": ("块", "程序块", "所在块"),
    "depth": ("嵌套层", "层", "嵌套深度"),
    "init": ("起始值", "INIT", "初值"),
    "final": ("终止值", "FINAL", "终值"),
    "nxt": ("有NEXT", "NEXT", "配套NEXT"),
    "body": ("循环体里的指令", "循环体", "循环体内的指令"),
    "cost": ("单次耗时us", "单次耗时", "单次us"),
    "target": ("目标扫描周期ms", "目标扫描周期", "扫描周期上限"),
    "symptom": ("现象",),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "depth", "init", "final", "nxt")
REQUIRED_CN = {"obj": "设备", "depth": "嵌套层", "init": "起始值",
               "final": "终止值", "nxt": "有NEXT"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/")


# ---------------------------------------------------------------- 解析
_INT_RE = re.compile(r"^[+-]?\d+$")
_NUM_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


def parse_depth(raw: str) -> tuple[int | str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「嵌套层」空着（最外层填 1）"
    if _unk(t):
        return UNK, None
    if not _INT_RE.match(t):
        return None, f"「嵌套层」填的「{t}」不是整数"
    n = int(t)
    if n < 1:
        return None, "「嵌套层」从 1 起（最外层是 1，不是 0）"
    return n, None


def parse_int_val(raw: str, label: str) -> tuple[int | str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, f"「{label}」空着"
    if _unk(t):
        return UNK, None
    if not _INT_RE.match(t):
        return None, f"「{label}」填的「{t}」不是整数（INIT / FINAL 是 INT 常数）"
    n = int(t)
    if n < INT_LO or n > INT_HI:
        return None, (f"「{label}」填的 {n} 超出 INT 范围 "
                      f"{INT_LO}~{INT_HI}")
    return n, None


def parse_next(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「有NEXT」空着（有 / 没有 / 不确定）"
    if _unk(t):
        return NEXT_UNK, None
    # 否定先判：「没有」里含着「有」
    if "没" in t or "无" in t or "缺" in t or "不成对" in t:
        return NEXT_NO, None
    if "有" in t or "成对" in t or "配了" in t:
        return NEXT_YES, None
    return None, f"「有NEXT」填的「{t}」认不出（有 / 没有 / 不确定）"


def parse_num(raw: str, label: str) -> tuple[float | str | None, str | None]:
    t = _s(raw)
    if not t:
        return UNK, None
    if _unk(t):
        return UNK, None
    if not _NUM_RE.match(t):
        return None, f"「{label}」填的「{t}」不是数"
    v = float(t)
    if v < 0:
        return None, f"「{label}」不能是负数"
    return v, None


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t:
        return VD_BAD, None
    if "正常" in t:
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


def parse_body(raw: str) -> tuple[str, str | None]:
    """返回 (命中的词, None) 或 ("", None)；认不出返回 ("?", 提示)。"""
    t = _s(raw)
    if not t:
        return "", None
    if _unk(t):
        return "?", None
    up = t.upper()
    for w in LOOP_WORDS:
        if w in up or w in t:
            return w, None
    return "", None


def parse_symptom(raw: str) -> dict:
    t = _s(raw)
    stop = ("停机" in t or "看门狗" in t or "红灯" in t or "SF" in t.upper()
            or "致命" in t)
    slow = ("周期变长" in t or "变慢" in t or "扫描时间" in t or "延迟" in t)
    zero = ("一次都没" in t or "没执行" in t or "没进循环" in t or "像没写" in t)
    return {"stop": stop, "slow": slow, "zero": zero, "raw": t}


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    idx: dict[str, int] = {}
    norm = [_s(h).replace(" ", "") for h in header]
    for key, aliases in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {a.replace(" ", "") for a in aliases}:
                idx[key] = i
                break
    return idx


def load_rows(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    if not data:
        return [], "文件里没有内容"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "CSV 读不出编码（试过 utf-8 与 gbk）"
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], "文件里没有内容"
    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    if len(reader) < 2:
        return [], "只有表头，没有数据行"
    pos = _pick(reader[0])
    miss = [k for k in REQUIRED if k not in pos]
    if miss:
        return [], ("表头缺列：" + "、".join(REQUIRED_CN[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = _s(raw[i]) if i < len(raw) else ""
        r["_obj"] = r.get("obj") or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _add(findings: list, code: str, row: int, label: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "row": row, "where": f"第 {row} 行（{label}）",
                     "text": text, "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    findings: list[dict] = []
    blind: list[str] = []
    stats: list[dict] = []

    for r in rows:
        row = r["_row"]
        obj = r.get("obj", "")
        label = obj or "?"
        n_before = len(findings)

        # ---- FN0 设备与各列认得出来吗
        if not obj:
            _add(findings, "FN0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "counted": False})
            continue
        depth, d_err = parse_depth(r.get("depth", ""))
        init, i_err = parse_int_val(r.get("init", ""), "起始值")
        final, f_err = parse_int_val(r.get("final", ""), "终止值")
        nxt, n_err = parse_next(r.get("nxt", ""))
        cost, c_err = parse_num(r.get("cost", ""), "单次耗时us")
        target, t_err = parse_num(r.get("target", ""), "目标扫描周期ms")
        errs = [e for e in (d_err, i_err, f_err, n_err, c_err, t_err) if e]
        if errs:
            _add(findings, "FN0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "counted": False})
            continue

        # ---- FN1 成对：官方「每条 FOR 指令需要有一条 NEXT 指令与之成对出现」
        if nxt == NEXT_NO:
            _add(findings, "FN1", row, label,
                 "FOR 没有配对的 NEXT。官方：「每条 FOR 指令需要有一条 NEXT 指令"
                 "与之成对出现」——成对是结构前提，缺了它层数与次数都无从谈起，"
                 "先把 NEXT 补上再谈别的")
            stats.append({"row": row, "obj": obj, "counted": False})
            continue

        if nxt == NEXT_UNK:
            blind.append(f"第 {row} 行：「有NEXT」填的是不确定。"
                         f"缺 NEXT 时这个 FOR 结构不成立，判不了")

        # ---- FN2 嵌套深度：官方 8 层
        if depth == UNK:
            blind.append(f"第 {row} 行：「嵌套层」填的是不确定。"
                         f"官方上限是 8 层，不知道在第几层就判不了")
        elif isinstance(depth, int) and depth > DEPTH_MAX:
            _add(findings, "FN2", row, label,
                 f"嵌套 {depth} 层，官方上限是 8 层。数法要分清：深度是"
                 f"「同时打开的 FOR 个数」，不是「一共写了几个 FOR」——"
                 f"三段并列的 FOR 加起来是 3 个、深度仍是 1")

        # ---- FN3 次数：官方 INIT 复制到 INDX，INDX 大于 FINAL 才终止
        times: int | None = None
        if isinstance(init, int) and isinstance(final, int):
            times = final - init + 1
            if init > final:
                _add(findings, "FN3", row, label,
                     f"起始值 {init} 大于终止值 {final}。官方语义：使能有效时先把 "
                     f"INIT 复制到 INDX，INDX 大于 FINAL 就终止——所以循环体一次都"
                     f"不执行，现象是「循环体像没写」，而编译、下载、监控全正常")

        # ---- FN4 这一圈吃掉多少扫描时间
        if times is not None and times > 0:
            if cost == UNK or target == UNK:
                miss = "单次耗时" if cost == UNK else "目标扫描周期"
                blind.append(f"第 {row} 行：这一圈要跑 {times} 次，但「{miss}」"
                             f"填的是不确定——没有它就乘不出这一圈花多少，判不了")
            elif isinstance(cost, float) and isinstance(target, float):
                total_ms = times * cost / 1000.0
                if target <= 0:
                    blind.append(f"第 {row} 行：目标扫描周期填的是 {target:g} ms。"
                                 f"没有正的预算就判不了这一圈算不算多")
                elif total_ms > target:
                    pct = total_ms / target * 100.0
                    _add(findings, "FN4", row, label,
                         f"这一圈 {times} 次 × {cost:g} us ≈ {total_ms:.1f} ms，"
                         f"超过你填的目标扫描周期 {target:g} ms（占 {pct:.0f}%）。"
                         f"官方：「在一个扫描周期内执行循环完毕后才会向下执行，"
                         f"循环次数越多，会导致扫描周期时间延长越多」——次数过多或"
                         f"死循环会让扫描周期超过看门狗时间，CPU 停机、SF/DIAG 红灯"
                         f"常亮。要么减次数，要么把活拆到多次扫描里做")

        # ---- FN5 循环体里不该出现的东西（推断）
        hit, _ = parse_body(r.get("body", ""))
        if hit == "?":
            blind.append(f"第 {row} 行：「循环体里的指令」填的是不确定。"
                         f"循环体同一次扫描里被执行多次，里面放了什么决定判不判得了")
        elif hit:
            _add(findings, "FN5", row, label,
                 f"循环体里出现了「{hit}」。官方在计数器页写过：「当子程序在同一"
                 f"周期内被多次调用时，不能使用上升沿、下降沿、定时器和计数器」——"
                 f"循环体一次扫描里被执行 N 次，机理相同：沿检测靠「上一次的状态位」，"
                 f"这个位在一次扫描内不会刷新，所以只有第一次有效；定时器与计数器的"
                 f"当前值在同一次扫描里多次累加，等于把时基压缩了 N 倍。"
                 f"这一条是推断（官方没有对 FOR 直接写这一句），所以只报 WARN")

        # ---- FN6 结论与事实
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        if verdict is None and v_err:
            _add(findings, "FN0", row, label, v_err)
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "FN6", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        # 现象说停机、可这一行算出来没超预算：看门狗要看整段，不在这里下结论
        sym = parse_symptom(r.get("symptom", ""))
        if sym["stop"] and not any(f["code"] == "FN4" and f["row"] == row
                                   for f in findings):
            blind.append(f"第 {row} 行：现象写着停机 / 看门狗 / 红灯，可这一行按"
                         f"次数与单次耗时算出来没超目标周期。看门狗看的是整段程序的"
                         f"总扫描时间，不只看这一个循环，判不了")

        stats.append({"row": row, "obj": obj, "counted": True})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_count = sum(1 for s in stats if s.get("counted"))
    n_x = len(rows) - n_count
    tail = f" / 算不出循环次数 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（能算出循环次数 {n_count} 行{tail}），"
               f"问题 {len(findings)} 条，没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["row"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这几行是通的：")
        out.append("  每条 FOR 都有配对的 NEXT；嵌套不超过 8 层；")
        out.append("  起始值不大于终止值；这一圈的耗时没超过目标扫描周期；")
        out.append("  循环体里没有沿、定时器、计数器。")
        out.append("  注意这只是说这张表填的值自不自洽：循环有没有真的执行、")
        out.append("  整段程序的扫描时间够不够，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("FOR-NEXT 循环：跑几次、嵌套几层、这一圈吃掉多少扫描时间，七条码")
    L.append("")
    L.append("依据：官方《FOR-NEXT循环指令》materialaggregation_429.html（2024-01-10）")
    L.append("")
    L.append("一、循环次数 = FINAL − INIT + 1（两端都算）")
    L.append("  使能有效时先把 INIT 复制到 INDX；每跑一次循环体 INDX 加 1；")
    L.append("  INDX 大于 FINAL 才终止。官方两个例子：")
    L.append("    INIT=1  FINAL=10 → 循环体 10 次，退出后 INDX=11")
    L.append("    INIT=0  FINAL=10 → 循环体 11 次，退出后 INDX=11")
    L.append("  所以「1 到 10 是 9 次」是错的——少的那一次不报错，只让结果差一个数")
    L.append("")
    L.append("二、成对与嵌套")
    L.append("  每条 FOR 需要一条 NEXT；可以嵌套，嵌套深度 8 层")
    L.append("  深度是「同时打开的 FOR 个数」，不是「一共写了几个 FOR」")
    L.append("")
    L.append("三、起止值反了会一次都不执行")
    L.append("  INIT > FINAL 时 INDX 一进来就大于 FINAL，循环体直接跳过，")
    L.append("  编译下载监控全正常，现象是「循环体像没写」")
    L.append("")
    L.append("四、使能复位")
    L.append("  使能无效时循环体不执行；每次使能有效，指令自动把各参数复位——")
    L.append("  所以它不是「暂停继续」，重新使能是从 INIT 重头再来")
    L.append("")
    L.append("五、这一圈直接加在扫描周期上")
    L.append("  一圈跑完才往下走；次数过多或死循环会让扫描周期超过看门狗时间，")
    L.append("  报看门狗超时的致命错误，CPU 停机、SF/DIAG 红灯常亮")
    L.append("  本工具算：总耗时(ms) = 次数 × 单次耗时(us) ÷ 1000，与目标周期比")
    L.append("  单次耗时与目标周期都要现场量或填，官方这一页没给任何执行时间")
    L.append("")
    L.append("六、循环体里别放沿 / 定时器 / 计数器（推断）")
    L.append("  官方对「子程序同周期多次调用」写了「不能使用上升沿、下降沿、")
    L.append("  定时器和计数器」；循环体同理，但官方没有对 FOR 直接写这一句，")
    L.append("  所以只报 WARN")
    L.append("")
    L.append("七、退出循环的办法")
    L.append("  官方：「可以在 FOR/NEXT 指令处于循环过程中时，在循环体中修改")
    L.append("  FINAL（终止循环次数）数值」——这是合法手段，不判写法好坏")
    L.append("")
    L.append("八、七条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("九、判定先后")
    L.append("  FN0 → FN1 → FN2 → FN3 → FN4 → FN5 → FN6")
    L.append("  FN0 与 FN1 命中后这一行不再往下判（含 FN6）：结构不成立，后面无从谈起")
    L.append("  FN4 与 FN5 是 WARN：一个要看整段程序，一个是推断出来的隐患")
    L.append("")
    L.append("十、不判什么")
    L.append("  指令执行时间：官方没给，本包不编")
    L.append("  看门狗默认时间与会不会真停机：归 scan-check.md")
    L.append("  用 INDX 当指针时越界：归 pointer-addressing.md")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("循环不对，按「结构对不对 → 层数超没超 → 次数算对没有 →")
    L.append("时间够不够 → 循环体里放了什么」五步排。")
    L.append("")
    L.append("第 1 步：FOR 与 NEXT 成对没有")
    L.append("  官方要求每条 FOR 配一条 NEXT。缺 NEXT 时先补结构，别算次数。→ FN1")
    L.append("")
    L.append("第 2 步：嵌套几层")
    L.append("  上限 8 层。数「同时打开的 FOR 个数」，不是数一共写了几个 FOR。→ FN2")
    L.append("")
    L.append("第 3 步：次数算对没有")
    L.append("  次数 = FINAL − INIT + 1。INIT > FINAL 时一次都不执行。")
    L.append("  「少跑一次」的典型是 1~10 算成 9 次。→ FN3")
    L.append("")
    L.append("第 4 步：这一圈花多少时间")
    L.append("  次数 × 单次耗时 ÷ 1000，与目标扫描周期比。超了就是预算问题，")
    L.append("  不是「程序写错」——要么减次数，要么把活拆到多次扫描里。→ FN4")
    L.append("")
    L.append("第 5 步：循环体里放了什么")
    L.append("  沿、定时器、计数器放在循环体里，一次扫描里会被执行多次。→ FN5")
    L.append("")
    L.append("五步都对、现象还在时：只报判不了。整段程序的扫描时间、看门狗到底")
    L.append("超没超、循环有没有真的执行，离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,块,嵌套层,起始值,终止值,有NEXT,循环体里的指令,"
                "单次耗时us,目标扫描周期ms,现象,结论,备注")

_DEMO = """1号机,主程序,1,1,10,有,ADD_I,20,20,求和正确,正常,
2号机,主程序,1,1,10,没有,ADD_I,20,20,,有问题,FN1 缺NEXT
3号机,主程序,9,1,10,有,ADD_I,20,20,,有问题,FN2 九层
4号机,主程序,9,10,1,有,ADD_I,20,20,循环体像没写,有问题,FN2+FN3
5号机,主程序,1,1,10000,有,ADD_I,500,20,扫描周期变长,有问题,FN4 吃预算
6号机,主程序,1,1,10,有,上升沿+ADD_I,20,20,,有问题,FN5 循环体里放了沿
7号机,主程序,9,1,10,有,ADD_I,20,20,,正常,FN2+FN6
8号机,主程序,1,0,10,有,ADD_I,20,不确定,,不确定,判不了：目标周期不知道
9号机,子程序,2,1,5,有,ADD_I,20,20,求和正确,正常,
10号机,主程序,不确定,1,10,有,ADD_I,20,20,扫描周期变长,有问题,判不了：层数不知道
11号机,主程序,1,1,10,不确定,ADD_I,20,20,,不确定,判不了：NEXT 有没有不知道
12号机,主程序,1,1,1000,有,CTU,30,10,CPU 停机 SF 红灯常亮,有问题,FN4+FN5
13号机,主程序,1,1,10,有,ADD_I,不确定,20,扫描周期变长,有问题,判不了：单次耗时不知道
,主程序,1,1,10,有,ADD_I,20,20,,正常,FN0 设备名空着
15号机,主程序,1,十,10,有,ADD_I,20,20,,不确定,FN0 起始值填错
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="FOR-NEXT 循环的次数、层数与扫描时间核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="次数怎么算、8 层嵌套、看门狗、七条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本循环表 CSV")

    p_chk = sub.add_parser("check", help="核对一张循环表 CSV")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "paths":
        print(_paths_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_text())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind, stats = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "stats": stats,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, stats, rows))

    if findings:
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
