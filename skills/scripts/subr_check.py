#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""subr_check.py —— 子程序调用语义与局部变量核对（纯离线）。

官方来源（西门子 S7-200 SMART 下载中心「常见问题大全」）：
    《子程序调用的常问问题》  .../programming/SBR_FAQ/FAQ.html （2026-01-16 版）
    《子程序和中断服务程序》  .../download/materialaggregation_456.html （2024-01-10 版）
文中「官方」均指这两页。

与包内 `struct_check.py` 的分工（**两层，不重叠**）：
    struct_check  —— 程序**结构**：128 个子程序、嵌套 8 层、中断里 4 层、
                     JMP/LBL、FOR-NEXT、SCR 段、中断连接
    本工具        —— 子程序**调用语义与局部变量**：EN 无条件、OUT 保持、
                     沿指令串台、定时器/计数器重号、TEMP 不初始化、
                     参数个数、L 区字节、中断被用户调用

子命令：
    map     官方五问 + 硬数字 + 四种参数类型 + POU 系列
    bytes   算一个子程序的 L 区占用（按参数类型逐项累加）
    demo    打印示例子程序表 CSV
    check   核对子程序表 CSV

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）
        / 3 输入错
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

# ---------------------------------------------------------------- 官方硬数字
MAX_SBR = 128              # 官方：S7-200 SMART CPU 最多可以调用 128 个子程序
NEST_SBR = 8               # 官方：子程序可以嵌套调用，一共可以嵌套 8 层
NEST_INT = 4               # 官方：中断程序一共可以嵌套 4 层子程序

# 下面三条标 observed：来自二手教材与西门子论坛答复对《S7-200 SMART 系统手册》
# 的转述，两页官方常见问题里没有写具体数字。
# observed：每个 POU 有 64 字节局部（L）存储器——这是 V2 档的上限。
# 官方《数据类型》页（2026-01-30）的存储器范围表里，V3.0 起 L 区是 LB0~LB1023
# （1024 字节），所以 V3 工程按 64 判会误报，实际上限见 store_check.py。
L_BYTES = 64
L_RESERVED = 4             # observed：LAD/FBD 编程时最后 4 个字节为软件保留
MAX_PARAM = 16             # observed：每个子程序最多 16 个输入/输出参数

L_BYTES_STL = L_BYTES
L_BYTES_LAD = L_BYTES - L_RESERVED

KINDS = {
    "主程序": "main", "main": "main", "ob1": "main", "主": "main",
    "子程序": "sbr", "sbr": "sbr", "sub": "sbr", "subroutine": "sbr",
    "中断": "int", "int": "int", "interrupt": "int", "中断程序": "int",
}
KIND_ZH = {"main": "主程序", "sbr": "子程序", "int": "中断程序"}

PARAM_KINDS = {
    "in": "IN", "输入": "IN", "输入参数": "IN",
    "out": "OUT", "输出": "OUT", "输出参数": "OUT",
    "in_out": "IN_OUT", "inout": "IN_OUT", "输入输出": "IN_OUT",
    "输入_输出": "IN_OUT", "in/out": "IN_OUT",
    "temp": "TEMP", "临时": "TEMP", "临时变量": "TEMP",
}
PARAM_ZH = {"IN": "输入", "OUT": "输出", "IN_OUT": "输入输出", "TEMP": "临时"}

# 参数类型的字节占用。官方只说「由编程软件自动分配局部变量的地址」，
# 没给逐类型的对齐规则，所以这一张表标 inferred。
TYPE_BYTES = {
    "BOOL": 1, "BYTE": 1, "CHAR": 1, "SINT": 1, "USINT": 1,
    "WORD": 2, "INT": 2, "UINT": 2,
    "DWORD": 4, "DINT": 4, "UDINT": 4, "REAL": 4, "TIME": 4,
}

CHECK_CODES = ("POU0", "POU1", "POU2", "POU3", "POU4", "POU5", "POU6",
               "POU7", "POU8", "POU9", "POU10", "POU11", "POU12")

CODE_TITLE = {
    "POU0": "程序名或类型认不出",
    "POU1": "EN 管脚前没有任何条件",
    "POU2": "输入/输出参数超过 16 个",
    "POU3": "局部变量占用超过 L 区上限",
    "POU4": "子程序用了沿指令且同周期多次调用",
    "POU5": "子程序用了定时器/计数器且同周期多次调用",
    "POU6": "同一个定时器/计数器编号被多个子程序用",
    "POU7": "OUT 参数不是每次调用都写",
    "POU8": "TEMP 变量没有先赋值就用",
    "POU9": "中断程序被用户程序调用",
    "POU10": "嵌套层数超过官方上限",
    "POU11": "条件调用时有 OUT 参数（不激活就保持）",
    "POU12": "同一嵌套级的子程序共用了 L 地址",
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "name": ("name", "程序", "程序名", "块名", "名称", "pou"),
    "kind": ("kind", "类型", "程序类型", "块类型"),
    "depth": ("depth", "层级", "嵌套层", "嵌套层级", "层数"),
    "en": ("en", "调用条件", "en条件", "使能条件", "调用方式"),
    "calls": ("calls", "调用次数", "本周期调用次数", "次数"),
    "nparam": ("nparam", "参数个数", "参数数", "输入输出个数"),
    "lbytes": ("lbytes", "局部变量字节", "局部变量", "l区字节", "l字节"),
    "lang": ("lang", "编程语言", "语言"),
    "edge": ("edge", "用沿指令", "沿指令", "沿检测"),
    "timers": ("timers", "定时器", "定时器编号", "t"),
    "counters": ("counters", "计数器", "计数器编号", "c"),
    "out_written": ("out_written", "out每次写", "out是否每次写", "输出是否每次写"),
    "temp_init": ("temp_init", "temp先赋值", "临时变量先赋值", "temp是否先赋值"),
    "called_by_user": ("called_by_user", "被用户程序调用", "用户程序调用"),
    "l_range": ("l_range", "l地址范围", "局部地址范围", "l范围"),
}

# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"[+-]?\d+", s)
    return int(s) if m else None


def parse_bool(v) -> bool | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if s in ("是", "有", "YES", "Y", "TRUE", "T", "1", "用", "用了", "开", "√"):
        return True
    if s in ("否", "无", "NO", "N", "FALSE", "F", "0", "没用", "未用", "关", "×", "-"):
        return False
    return None


def parse_tristate(v) -> str:
    """是 / 否 / 部分 / 未知。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return "unknown"
    if s in ("部分", "有的", "PART", "SOME", "一半"):
        return "part"
    b = parse_bool(s)
    if b is True:
        return "yes"
    if b is False:
        return "no"
    return "unknown"


def parse_en(v) -> str:
    """always / cond / edge / unknown。"""
    s = _s(v).lower().replace(" ", "")
    if not s:
        return "none"
    if s in ("无条件", "无", "空", "-", "none", "直接"):
        return "none"
    if "sm0.0" in s:
        return "always"
    for tok in ("沿", "脉冲", "sm0.1", "单周期"):
        if tok in s:
            return "edge"
    return "cond"


def parse_kind(v) -> str | None:
    s = _s(v).lower().replace(" ", "").replace("-", "").replace("_", "")
    if not s:
        return None
    if s in ("主程序", "main", "ob1", "主"):
        return "main"
    if s in ("子程序", "sbr", "sub", "subroutine"):
        return "sbr"
    if s in ("中断", "int", "interrupt", "中断程序"):
        return "int"
    return None


def parse_lang(v) -> str:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return "unknown"
    if "LAD" in s or "梯形" in s:
        return "lad"
    if "FBD" in s:
        return "fbd"
    if "STL" in s or "语句" in s:
        return "stl"
    return "unknown"


def parse_tc(v) -> list[str]:
    """把 T37,T38 / T37-T40 / C0 解析成规范化的编号列表。"""
    out: list[str] = []
    s = _s(v).upper().replace(" ", "")
    if not s:
        return out
    for part in re.split(r"[,;；，、/]+", s):
        p = part.strip()
        if not p:
            continue
        m = re.fullmatch(r"([TC])(\d+)\s*[-~到]\s*(?:[TC])?(\d+)", p)
        if m:
            pre, a, b = m.group(1), int(m.group(2)), int(m.group(3))
            for i in range(min(a, b), max(a, b) + 1):
                out.append(f"{pre}{i}")
            continue
        m = re.fullmatch(r"([TC])?(\d+)", p)
        if m:
            pre = m.group(1) or "T"
            out.append(f"{pre}{int(m.group(2))}")
    seen: set[str] = set()
    uniq = []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def parse_lrange(v) -> tuple[int, int] | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"L?B?(\d+)\s*[-~到]\s*L?B?(\d+)", s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (min(a, b), max(a, b))
    m = re.fullmatch(r"L?B?(\d+)", s)
    if m:
        n = int(m.group(1))
        return (n, n)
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
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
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
    if "name" not in mapping.values():
        return [], ("表头里至少要有「程序」一列（别名见文件头注释）。"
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
            "depth": parse_int(g.get("depth")),
            "depth_raw": _s(g.get("depth")),
            "en": parse_en(g.get("en")),
            "en_raw": _s(g.get("en")),
            "calls": parse_int(g.get("calls")),
            "calls_raw": _s(g.get("calls")),
            "nparam": parse_int(g.get("nparam")),
            "lbytes": parse_int(g.get("lbytes")),
            "lang": parse_lang(g.get("lang")),
            "lang_raw": _s(g.get("lang")),
            "edge": parse_bool(g.get("edge")),
            "timers": parse_tc(g.get("timers")),
            "counters": parse_tc(g.get("counters")),
            "out_written": parse_tristate(g.get("out_written")),
            "temp_init": parse_tristate(g.get("temp_init")),
            "called_by_user": parse_bool(g.get("called_by_user")),
            "l_range": parse_lrange(g.get("l_range")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _label(r: dict) -> str:
    return r["name"] or f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def l_limit(lang: str) -> tuple[int, str]:
    if lang in ("lad", "fbd"):
        return L_BYTES_LAD, f"LAD/FBD 编程时最后 {L_RESERVED} 个字节为软件保留"
    return L_BYTES_STL, "STL 编程时整个 L 区可用"


# ---------------------------------------------------------------- 检查
def check(rows: list[dict]) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    seen: set[tuple] = set()

    # ---- POU0：认不出的东西 -------------------------------------------- #
    for r in rows:
        w = _label(r)
        if not r["name"]:
            _add(findings, "POU0", "ERROR", f"第 {r['line']} 行",
                 "程序名是空的——核对表里每一行都要有一个 POU")
        if r["kind"] is None:
            _add(findings, "POU0", "ERROR", w,
                 f"类型「{r['kind_raw']}」认不出——写「主程序」「子程序」或「中断」")
        if r["depth_raw"] and r["depth"] is None:
            _add(findings, "POU0", "ERROR", w,
                 f"层级「{r['depth_raw']}」不是整数")
        if r["calls_raw"] and r["calls"] is None:
            _add(findings, "POU0", "ERROR", w,
                 f"调用次数「{r['calls_raw']}」不是整数")

    # ---- POU1：EN 管脚前没有任何条件 ------------------------------------ #
    for r in rows:
        if r["kind"] not in ("sbr", "main"):
            continue
        if r["en"] == "none":
            _add(findings, "POU1", "ERROR", _label(r),
                 "调用条件写的是「无条件」——官方原文「当子程序或者指令的使能管脚"
                 "前面没有编写任何条件时，编译后会出现一个语法错误」，"
                 "想无条件调用要填 SM0.0")

    # ---- POU2：参数个数 -------------------------------------------------- #
    for r in rows:
        if r["nparam"] is not None and r["nparam"] > MAX_PARAM:
            _add(findings, "POU2", "ERROR", _label(r),
                 f"输入/输出参数 {r['nparam']} 个，超过 {MAX_PARAM} 个——"
                 "IN、OUT、IN_OUT 三种都算在内，TEMP 不算")

    # ---- POU3：L 区字节 -------------------------------------------------- #
    for r in rows:
        if r["lbytes"] is None:
            continue
        lim, why = l_limit(r["lang"])
        if r["lbytes"] > lim:
            _add(findings, "POU3", "ERROR", _label(r),
                 f"局部变量占 {r['lbytes']} 字节，超过上限 {lim} 字节（{why}）")

    # ---- POU4：沿指令 + 多次调用 ---------------------------------------- #
    for r in rows:
        if r["edge"] is not True or r["kind"] != "sbr":
            continue
        if r["calls"] is not None and r["calls"] > 1:
            _add(findings, "POU4", "ERROR", _label(r),
                 f"子程序里用了沿指令，本周期又被调用了 {r['calls']} 次——官方原文"
                 "「每条上升沿下降沿指令都隐含一个布尔数据资源来存储上一次输入信号"
                 "的『1』、『0』状态」，同一级嵌套的子程序共用局部存储器，"
                 "所以第二次调用会读到第一次留下的状态，沿捕捉逻辑失效")

    # ---- POU5：定时器/计数器 + 多次调用 --------------------------------- #
    for r in rows:
        if r["kind"] != "sbr":
            continue
        tc = r["timers"] + r["counters"]
        if not tc:
            continue
        if r["calls"] is not None and r["calls"] > 1:
            _add(findings, "POU5", "ERROR", _label(r),
                 f"子程序里用了 {'、'.join(tc)}，本周期又被调用了 {r['calls']} 次——"
                 "官方原文「一个在内部使用了定时器或计数器的子程序，在同一时刻"
                 "被调用了多次」会让定时器/计数器资源重叠使用、相互影响")

    # ---- POU6：定时器/计数器跨子程序重号 -------------------------------- #
    used: dict[str, list[dict]] = {}
    for r in rows:
        if r["kind"] != "sbr":
            continue
        if r["calls"] is not None and r["calls"] < 1:
            continue
        for t in r["timers"] + r["counters"]:
            used.setdefault(t, []).append(r)
    for t, lst in sorted(used.items()):
        if len(lst) >= 2:
            _add(findings, "POU6", "ERROR", _label(lst[0]),
                 f"{t} 被 {'、'.join(_label(x) for x in lst)} 同时使用——官方原文"
                 "「相同编号的定时器或计数器被多个子程序使用，且同一时刻这些"
                 "子程序有两个或者以上被调用」会造成资源重叠")

    # ---- POU7：OUT 不是每次写 ------------------------------------------- #
    for r in rows:
        if r["out_written"] == "no":
            _add(findings, "POU7", "ERROR", _label(r),
                 "OUT 型参数不是每次调用都写——官方原文「对于 OUT 类型的接口变量，"
                 "必须保证每次调用程序都对其进行写操作，否则就是编程逻辑的不严密」，"
                 "局部变量「每次获取到的局部变量资源有一定的随机性」")
        elif r["out_written"] == "part":
            _add(findings, "POU7", "WARN", _label(r),
                 "只有部分 OUT 型参数每次都写——没写到的那些会保留上一次的残留值，"
                 "官方建议「考虑使用 IN_OUT 变量类型代替 OUT 变量类型」")

    # ---- POU8：TEMP 没有先赋值 ------------------------------------------ #
    for r in rows:
        if r["temp_init"] == "no":
            _add(findings, "POU8", "WARN", _label(r),
                 "TEMP 变量没有先赋值就用——局部变量「在两次 POU 执行之间不保持"
                 "其值」，而且分配时不做初始化，初值不确定")
        elif r["temp_init"] == "part":
            _add(findings, "POU8", "WARN", _label(r),
                 "只有部分 TEMP 变量是先赋值后用的——没用到的那些读到的是上一次"
                 "调用留下的残值，程序里带跳转时最容易漏")

    # ---- POU9：中断被用户程序调用 --------------------------------------- #
    for r in rows:
        if r["kind"] == "int" and r["called_by_user"] is True:
            _add(findings, "POU9", "ERROR", _label(r),
                 "中断程序被用户程序调用了——官方原文「中断服务程序不能由用户程序"
                 "调用，而只能由特定的事件触发执行」")

    # ---- POU10：嵌套层数 ------------------------------------------------- #
    for r in rows:
        d = r["depth"]
        if d is None:
            continue
        if r["kind"] == "int":
            if d > NEST_INT:
                _add(findings, "POU10", "ERROR", _label(r),
                     f"中断程序里嵌套到第 {d} 层，超过官方「中断程序一共可以嵌套 "
                     f"{NEST_INT} 层子程序」")
        elif d > NEST_SBR:
            _add(findings, "POU10", "ERROR", _label(r),
                 f"嵌套到第 {d} 层，超过官方「一共可以嵌套 {NEST_SBR} 层」")

    # ---- POU11：条件调用 + 有 OUT ---------------------------------------- #
    for r in rows:
        if r["kind"] != "sbr":
            continue
        if r["en"] in ("cond", "edge") and r["out_written"] in ("yes", "part"):
            key = ("cond_out", r["name"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "POU11", "INFO", _label(r),
                 f"调用条件是「{r['en_raw']}」而不是 SM0.0，子程序里有 OUT 参数——"
                 "官方原文「将 M0.0 复位，则子程序不再执行，输出 OUT1 保持子程序"
                 "最后一次执行的状态，不会被自动复位」")

    # ---- POU12：同一嵌套级共用 L 地址 ----------------------------------- #
    by_depth: dict[int, list[dict]] = {}
    for r in rows:
        if r["kind"] != "sbr" or r["l_range"] is None or r["depth"] is None:
            continue
        by_depth.setdefault(r["depth"], []).append(r)
    for d, lst in sorted(by_depth.items()):
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                a, b = lst[i], lst[j]
                ra, rb = a["l_range"], b["l_range"]
                if ra[0] <= rb[1] and rb[0] <= ra[1]:
                    key = ("lr", d, min(ra[0], rb[0]), max(ra[0], rb[0]))
                    if key in seen:
                        continue
                    seen.add(key)
                    _add(findings, "POU12", "WARN", _label(a),
                         f"「{_label(a)}」与「{_label(b)}」都在第 {d} 层，"
                         f"L 地址 LB{ra[0]}~LB{ra[1]} 与 LB{rb[0]}~LB{rb[1]} 重叠——"
                         "同一级嵌套里调用的多个子程序共用同一段局部存储器，"
                         "OUT 与 TEMP 会取到同层前一个子程序的残留值")

    # ---- 盲区 ------------------------------------------------------------ #
    if not any(r["nparam"] is not None for r in rows):
        blind.append("表里没有参数个数——16 个参数这一条判不了（POU2）")
    if not any(r["lbytes"] is not None for r in rows):
        blind.append("表里没有局部变量字节数——L 区 64 字节这一条判不了（POU3）")
    if not any(r["calls"] is not None for r in rows):
        blind.append("表里没有调用次数——沿指令与定时器那两条判不了（POU4 / POU5）")
    if not any(r["out_written"] != "unknown" for r in rows):
        blind.append("表里没有「OUT 是否每次写」——POU7 整条跳过")
    if not any(r["temp_init"] != "unknown" for r in rows):
        blind.append("表里没有「TEMP 是否先赋值」——POU8 整条跳过")
    if not any(r["l_range"] is not None for r in rows):
        blind.append("表里没有 L 地址范围——同一嵌套级共用 L 区这一条判不了（POU12）")
    if any(r["lang"] == "unknown" and r["lbytes"] is not None for r in rows):
        blind.append("有行给了局部变量字节数却没写编程语言——"
                     "LAD/FBD 末 4 字节保留要不要扣，判不了（POU3）")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对调用表，不读工程文件、不连设备、不监控程序",
    f"程序结构（{MAX_SBR} 个子程序、嵌套 {NEST_SBR} 层、中断里 {NEST_INT} 层、"
    "JMP/LBL、FOR-NEXT、SCR）在 struct_check.py 里判，本工具不重复",
    "子程序不激活时 OUT 保持最后一次执行的状态，这是官方描述的行为、不是故障",
    "同一条沿指令隐含一个布尔位存上次状态，所以它天生不能跨多次调用共用",
    "局部变量在两次 POU 执行之间不保持，分配时也不做初始化",
    f"L 区 {L_BYTES} 字节与 {MAX_PARAM} 个参数这两个数字标 observed——"
    "两页官方常见问题里没写，来自二手教材对系统手册的转述",
    "参数类型的字节占用（BOOL 1 / WORD 2 / DWORD 4）标 inferred，"
    "官方只说「由编程软件自动分配」",
    "递归调用会让嵌套层数无上限增长，但那是结构问题，在 struct_check.py 里判",
    "子程序里到底有没有对某个 OUT 写、对某个 TEMP 先赋值是程序逻辑，"
    "调用表里看不出来——本包只核你填的那一列",

    "L 区 64 字节是 V2 档的上限；V3.0 官方存储器范围表给到 LB0~LB1023，"
    "V3 工程请用 store_check.py 的 limits 查实际上限",]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"子程序核对 —— {len(rows)} 个 POU", "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        tail = _pad(KIND_ZH.get(r["kind"], "?"), 10)
        tail += f" 层={r['depth'] if r['depth'] is not None else '-'}"
        tail += f"  调用={r['calls'] if r['calls'] is not None else '-'}"
        tail += f"  参数={r['nparam'] if r['nparam'] is not None else '-'}"
        tail += f"  L={r['lbytes'] if r['lbytes'] is not None else '-'}B"
        if r["en_raw"]:
            tail += f"  EN={r['en_raw']}"
        tc = r["timers"] + r["counters"]
        if tc:
            tail += f"  {'/'.join(tc)}"
        lines.append(f"  {_pad(_label(r), 18)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>5}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 18)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（**不是通过**）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_bytes(vars_text: str, lang: str) -> str:
    L = ["L 区占用估算", "=" * 56, ""]
    names = [x.strip() for x in re.split(r"[,;；，\s]+", vars_text or "") if x.strip()]
    if not names:
        L.append("  没给参数类型——用 --vars \"BOOL,INT,DWORD,REAL\"")
        return "\n".join(L)

    total = 0
    L.append(f"  {_pad('序号', 6)}{_pad('数据类型', 12)}{_pad('字节', 8)}累计")
    for i, n in enumerate(names, 1):
        b = TYPE_BYTES.get(n.upper())
        if b is None:
            L.append(f"  {_pad(str(i), 6)}{_pad(n, 12)}{_pad('?', 8)}认不出这个类型")
            continue
        total += b
        L.append(f"  {_pad(str(i), 6)}{_pad(n.upper(), 12)}{_pad(str(b), 8)}{total}")
    L.append("")

    lim, why = l_limit(lang)
    L.append(f"  参数个数    {len(names)}（官方上限 {MAX_PARAM}，IN/OUT/IN_OUT 都算）")
    L.append(f"  合计占用    {total} 字节")
    L.append(f"  可用上限    {lim} 字节（{why}）")
    if total > lim:
        L.append(f"  → 超了 {total - lim} 字节，要么拆子程序、要么少用几个参数")
    else:
        L.append(f"  → 还余 {lim - total} 字节")
    L.append("")
    L.append("  逐类型的字节占用标 inferred：官方只说「由编程软件自动分配局部变量的"
             "地址」，没给对齐规则，BOOL 按 1 字节算是保守取法。")
    return "\n".join(L)


def render_map() -> str:
    L = ["子程序与局部变量速查（S7-200 SMART，官方两页）", "=" * 56, ""]

    L.append("官方五问（《子程序调用的常问问题》，2026-01-16 版）：")
    for i, (q, a) in enumerate([
        ("EN 管脚前没有任何条件？",
         "编译报语法错误；想无条件调用要填 SM0.0"),
        ("子程序不激活了，输出为什么没复位？",
         "输出保持最后一次执行的状态，不会被自动复位"),
        ("子程序里用了上升沿，多次调用为什么不正常？",
         "每条沿指令隐含一个布尔位存上次状态，同级嵌套共用局部存储器"),
        ("子程序里的定时器和计数器为什么不工作？",
         "同周期被多次调用、或同编号被多个子程序用，资源重叠"),
        ("子程序的输出为什么不正常？",
         "OUT 必须每次调用都写，否则保留随机残值；可用 IN_OUT 代替"),
    ], 1):
        L.append(f"  {i}. {q}")
        L.append(f"     → {a}")
    L.append("")

    L.append("官方硬数字（《子程序和中断服务程序》，2024-01-10 版）：")
    L.append(f"  {_pad('子程序总数', 24)}{MAX_SBR} 个")
    L.append(f"  {_pad('子程序嵌套', 24)}{NEST_SBR} 层")
    L.append(f"  {_pad('中断里嵌套子程序', 24)}{NEST_INT} 层")
    L.append(f"  {_pad('中断源', 24)}38 个（9 个预留）")
    L.append(f"  {_pad('中断能否被用户调用', 24)}不能，只能由事件触发")
    L.append(f"  {_pad('一个事件连几个中断程序', 24)}只能一个")
    L.append(f"  {_pad('多个事件能否共用一个', 24)}可以")
    L.append(f"  {_pad('子程序能否跳入跳出', 24)}不能")
    L.append("")

    L.append("局部变量（标 observed，来自二手教材对系统手册的转述）：")
    L.append(f"  {_pad('每个 POU 的 L 区', 24)}{L_BYTES} 字节")
    L.append(f"  {_pad('LAD/FBD 可用', 24)}{L_BYTES_LAD} 字节"
             f"（最后 {L_RESERVED} 个字节为软件保留）")
    L.append(f"  {_pad('STL 可用', 24)}{L_BYTES_STL} 字节")
    L.append(f"  {_pad('IN+OUT+IN_OUT 上限', 24)}{MAX_PARAM} 个（TEMP 不算）")
    L.append(f"  {_pad('同一嵌套级', 24)}多个子程序共用同一段局部存储器")
    L.append("")

    L.append("四种参数类型：")
    for k, d in [
        ("IN", "调用它的 POU 把数据传进来"),
        ("OUT", "子程序把结果送回去（必须每次写）"),
        ("IN_OUT", "进来再改再回去，用同一个地址"),
        ("TEMP", "只在本次执行中有效，两次执行之间不保持"),
    ]:
        L.append(f"  {_pad(k, 10)}{d}")
    L.append("  主程序与中断程序只有 TEMP，没有 IN/OUT/IN_OUT。")
    L.append("")

    L.append(f"POU 系列（{len(CHECK_CODES)} 条）：")
    for c in CHECK_CODES:
        L.append(f"  {_pad(c, 8)}{CODE_TITLE[c]}")
    L.append("")
    L.append("三条最常踩的：")
    L.append("  · 子程序里放一条上升沿，同周期调用两次 → 第二次必误动作")
    L.append("  · 子程序里用 T37，主程序也调用另一个用 T37 的子程序 → 互相打断")
    L.append("  · OUT 只在条件成立时赋值 → 条件不成立时保持上次的随机值")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


_DEMO_COLS = ["程序", "类型", "层级", "调用条件", "调用次数", "参数个数",
              "局部变量字节", "编程语言", "用沿指令", "定时器", "计数器",
              "OUT每次写", "TEMP先赋值", "被用户程序调用", "L地址范围"]

_DEMO_ROWS = [
    # 干净：主程序 + 一个规规矩矩的子程序
    ["主程序", "主程序", "0", "SM0.0", "1", "", "", "LAD", "否", "", "",
     "", "", "", ""],
    ["泵控制", "子程序", "1", "SM0.0", "1", "6", "20", "LAD", "否", "", "",
     "是", "是", "", "LB0-LB19"],
    # POU0：类型认不出
    ["功能块写法", "FB", "1", "SM0.0", "1", "2", "8", "LAD", "否", "", "",
     "是", "是", "", ""],
    # POU1：无条件调用
    ["无条件块", "子程序", "1", "", "1", "2", "8", "LAD", "否", "", "",
     "是", "是", "", "LB20-LB27"],
    # POU2：18 个参数
    ["参数太多", "子程序", "1", "SM0.0", "1", "18", "40", "LAD", "否", "", "",
     "是", "是", "", "LB28-LB67"],
    # POU3：LAD 下 62 字节（上限 60）
    ["L区超了", "子程序", "1", "SM0.0", "1", "4", "62", "LAD", "否", "", "",
     "是", "是", "", ""],
    # POU4：沿指令 + 同周期两次
    ["沿串台", "子程序", "1", "SM0.0", "2", "4", "12", "LAD", "是", "", "",
     "是", "是", "", ""],
    # POU5：定时器 + 两次调用
    ["定时器串台", "子程序", "1", "SM0.0", "2", "2", "8", "LAD", "否", "T37", "",
     "是", "是", "", ""],
    # POU6：T37 被另一个子程序也用
    ["另一个用T37", "子程序", "1", "M0.1", "1", "2", "8", "LAD", "否", "T37", "",
     "是", "是", "", ""],
    # POU7：OUT 不是每次写
    ["OUT没写全", "子程序", "1", "SM0.0", "1", "3", "10", "LAD", "否", "", "",
     "否", "是", "", ""],
    # POU8：TEMP 没先赋值
    ["TEMP没赋值", "子程序", "1", "SM0.0", "1", "2", "8", "LAD", "否", "", "",
     "是", "否", "", ""],
    # POU9：中断被用户程序调用
    ["定时中断", "中断", "1", "事件10", "1", "0", "4", "LAD", "否", "", "",
     "", "是", "是", ""],
    # POU10：嵌套到第 9 层
    ["第九层", "子程序", "9", "SM0.0", "1", "1", "4", "LAD", "否", "", "",
     "是", "是", "", ""],
    # POU10：中断里嵌套到第 5 层
    ["中断第五层", "中断", "5", "事件21", "1", "1", "4", "LAD", "否", "", "",
     "", "是", "", ""],
    # POU11：条件调用 + OUT
    ["条件调用块", "子程序", "1", "M2.0", "1", "3", "10", "LAD", "否", "", "",
     "是", "是", "", ""],
    # POU12：同层级 L 地址重叠
    ["共用L甲", "子程序", "1", "SM0.0", "1", "2", "8", "LAD", "否", "", "",
     "是", "是", "", "LB100-LB107"],
    ["共用L乙", "子程序", "1", "SM0.0", "1", "2", "8", "LAD", "否", "", "",
     "是", "是", "", "LB104-LB111"],
]


def _csv() -> str:
    out = [",".join(_DEMO_COLS)]
    for r in _DEMO_ROWS:
        out.append(",".join(r))
    return "\n".join(out) + "\n"


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="子程序调用语义与局部变量核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例子程序表 CSV")
    sub.add_parser("map", help="打印官方五问、硬数字、四种参数类型与 POU 系列")

    b = sub.add_parser("bytes", help="算一个子程序的 L 区占用")
    b.add_argument("--vars", default="", help='参数类型列表，如 "BOOL,INT,DWORD"')
    b.add_argument("--lang", default="lad", help="lad / fbd / stl")

    k = sub.add_parser("check", help="核对子程序表 CSV")
    k.add_argument("path", help="子程序表 CSV")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "bytes":
        print(render_bytes(args.vars, parse_lang(args.lang)))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows))
        if args.map:
            print()
            print(render_map())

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
