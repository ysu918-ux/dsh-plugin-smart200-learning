#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""round_pow_check.py —— 取整与幂运算：ROUND / TRUNC / EXP / LN。

离线只读。读一张手抄的算式表，判「16.5 取整变成 16 / 10 的 n 次方不会写 /
lg 按 LN 算差了 2.3 倍」这几件事断在哪一步。

唯一依据：官方《取整指令》materialaggregation_433.html（2024-01-10）、
《自然指数与对数指令》materialaggregation_436.html（2024-01-10）。
同系列的《移位指令》正文需登录，本工具不引用。

用法：
  python scripts/round_pow_check.py map
  python scripts/round_pow_check.py paths
  python scripts/round_pow_check.py demo
  python scripts/round_pow_check.py calc --expr "5的3次方"
  python scripts/round_pow_check.py calc --selfcheck
  python scripts/round_pow_check.py check 算式表.csv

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
import math
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

CMD_ROUND = "ROUND"
CMD_TRUNC = "TRUNC"
CMD_EXP = "EXP"
CMD_LN = "LN"
CMDS = (CMD_ROUND, CMD_TRUNC, CMD_EXP, CMD_LN)

KIND_POW = "幂"
KIND_ROOT = "开方"
KIND_LG = "常用对数"
KIND_LN = "自然对数"
KIND_ROUND = "取整"
KIND_UNK = "不确定"

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

# REAL 是单精度，只有约 7 位有效数字；官方例子给到 5 位小数。
# 容差取 0.2%：比单精度误差大得多，又远小于「差 1」「差 2.3 倍」这种真错。
REL = 0.002

LN10 = math.log(10)          # 2.302585092994046

CHECK_CODES = tuple(f"MA{i}" for i in range(6))
# MA4 是「对 0 或负数取对数、对负数开偶次方」——数学上无定义，但官方没写指令怎么处理
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["MA4"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "MA0": "认不出或填错（设备空、算式或指令或数值认不出、指令与算式不搭）",
    "MA1": "幂或开方用 EXP，可输入填成了底数（应填 y·ln x）",
    "MA2": "以 10 为底的对数没换底，实际算出来的是自然对数",
    "MA3": "取整方式与期望相反（要截断却用 ROUND，要四舍五入却用 TRUNC）",
    "MA4": "对 0 或负数取对数、对负数开偶次方",
    "MA5": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表里的算式与数值自不自洽，不打开工程、不连 CPU、不看梯形图",
    "两条取整指令从哪个固件版本起才有，官方这两页没标版本，不判",
    "REAL 溢出、精度损失、EXP 最大能算到多少，官方没写，不判",
    "有没有更直接的指令（平方根、幂、以 10 为底的对数），本工具不判有没有",
    "负数开奇次方、0 的对数在指令里到底返回什么，官方没写，不判",
    "取整结果超出双整数范围时的行为，官方没写，不判",
    "带符号的 (n-3) 这类符号算式不解析，只认具体的数",
    "报文换算、模拟量换算、扫描统计里的取整各归各自的页，本页不重复",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "expr": ("算式", "要算的", "运算"),
    "cmd": ("用的指令", "指令", "助记符"),
    "inp": ("指令输入", "输入", "填的值"),
    "want": ("期望结果", "期望", "应该是"),
    "actual": ("实际结果", "实际", "算出来"),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "expr", "cmd")
REQUIRED_CN = {"obj": "设备", "expr": "算式", "cmd": "用的指令"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/", "空")


# ---------------------------------------------------------------- 数值
_CN_DIGIT = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

_NUM_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
# 算式里的数：阿拉伯数字，或「三」「两」这种小数目汉字
_N = r"([+-]?(?:\d+(?:\.\d+)?|[一二两三四五六七八九十]))"


def _to_float(tok: str) -> float | None:
    tok = tok.strip()
    if tok in _CN_DIGIT:
        return float(_CN_DIGIT[tok])
    if _NUM_RE.match(tok):
        return float(tok)
    return None


def parse_num(raw: str) -> tuple[float | str | None, str | None]:
    t = _s(raw)
    if not t:
        return UNK, None
    if _unk(t):
        return UNK, None
    v = _to_float(t)
    if v is None:
        return None, f"「{t}」不是一个数"
    return v, None


# ---------------------------------------------------------------- 算式
RE_ROOT_N1 = re.compile(_N + r"\s*的\s*" + _N + r"\s*次(?:方)?根")
RE_ROOT_N2 = re.compile(_N + r"\s*开\s*" + _N + r"\s*次方")
RE_ROOT_2 = re.compile(_N + r"\s*开(?:平方|方)")
RE_POW = re.compile(_N + r"\s*(?:的|\^)\s*" + _N + r"\s*次方")
RE_CARET = re.compile(_N + r"\s*\^\s*" + _N)
RE_LG = re.compile(r"(?:lg|LG|log10|LOG10|以10为底)\s*" + _N)
RE_LN = re.compile(r"(?:ln|LN|自然对数)\s*" + _N)
RE_ROUND = re.compile(_N + r"\s*取整")


def parse_expr(raw: str) -> tuple[dict | None, str | None]:
    """把「5的3次方」「125开三次方」「lg5」「16.5取整」解析成结构。"""
    t = _s(raw)
    if not t:
        return None, "「算式」空着（如 5的3次方 / 125开三次方 / lg5 / 16.5取整）"
    if _unk(t):
        return {"kind": KIND_UNK, "x": None, "y": None, "raw": t}, None

    m = RE_ROOT_N1.search(t) or RE_ROOT_N2.search(t)
    if m:
        x, n = _to_float(m.group(1)), _to_float(m.group(2))
        if x is None or n is None or n == 0:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_ROOT, "x": x, "y": 1.0 / n, "n": n, "raw": t}, None

    m = RE_ROOT_2.search(t)
    if m:
        x = _to_float(m.group(1))
        if x is None:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_ROOT, "x": x, "y": 0.5, "n": 2.0, "raw": t}, None

    m = RE_POW.search(t) or RE_CARET.search(t)
    if m:
        x, y = _to_float(m.group(1)), _to_float(m.group(2))
        if x is None or y is None:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_POW, "x": x, "y": y, "raw": t}, None

    m = RE_LG.search(t)
    if m:
        x = _to_float(m.group(1))
        if x is None:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_LG, "x": x, "y": None, "raw": t}, None

    m = RE_LN.search(t)
    if m:
        x = _to_float(m.group(1))
        if x is None:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_LN, "x": x, "y": None, "raw": t}, None

    m = RE_ROUND.search(t)
    if m:
        x = _to_float(m.group(1))
        if x is None:
            return None, f"「算式」填的「{t}」里的数认不出"
        return {"kind": KIND_ROUND, "x": x, "y": None, "raw": t}, None

    return None, (f"「算式」填的「{t}」认不出（认 5的3次方 / 5^3 / 125开三次方 / "
                  f"lg5 / ln5 / 16.5取整 这几种写法）")


def parse_cmd(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「用的指令」空着（ROUND / TRUNC / EXP / LN）"
    if _unk(t):
        return None, "「用的指令」填的是不确定，判不了"
    up = t.upper()
    if "ROUND" in up or "四舍五入" in t:
        return CMD_ROUND, None
    if "TRUNC" in up or "截断" in t or "舍去" in t or "舍尾" in t:
        return CMD_TRUNC, None
    if "EXP" in up or "自然指数" in t:
        return CMD_EXP, None
    if up in ("LN", "LN()") or "自然对数" in t:
        return CMD_LN, None
    # LOG / POW / SQRT 这类助记符本工具不认——不是断言它不存在，是没查到依据
    return None, (f"「用的指令」填的「{t}」本工具不认。只认 ROUND / TRUNC / EXP / LN 四条"
                  f"（官方这两页只讲这四条）；LOG、POW、SQRT 这类写法本工具不判有没有")


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t or "不对" in t:
        return VD_BAD, None
    if "正常" in t or "对" == t:
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


def _fits(kind: str, cmd: str) -> bool:
    """指令与算式搭不搭。"""
    if kind in (KIND_POW, KIND_ROOT):
        return cmd == CMD_EXP
    if kind == KIND_LG:
        return cmd == CMD_LN          # 换底之后走的就是 LN
    if kind == KIND_LN:
        return cmd == CMD_LN
    if kind == KIND_ROUND:
        return cmd in (CMD_ROUND, CMD_TRUNC)
    return False


# ---------------------------------------------------------------- 数学
def round_half_up(x: float) -> float:
    """四舍五入，.5 一律往远离 0 的方向走（Python 的 round 是银行家舍入，不能用）。"""
    return math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5)


def trunc(x: float) -> float:
    return math.floor(x) if x >= 0 else math.ceil(x)


def _close(a: float, b: float, rel: float = REL) -> bool:
    scale = max(abs(a), abs(b), 1.0)
    return abs(a - b) <= rel * scale


def _exact(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


def pow_value(x: float, y: float) -> float:
    """x 的 y 次方。走 EXP(y*LN(x)) 这条路；x<=0 时数学上无定义，返回 nan。"""
    if x <= 0:
        return float("nan")
    return math.exp(y * math.log(x))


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

        # ---- MA0 设备与各列认得出来吗
        if not obj:
            _add(findings, "MA0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "kind": ""})
            continue

        exp, e_err = parse_expr(r.get("expr", ""))
        cmd, c_err = parse_cmd(r.get("cmd", ""))
        inp, i_err = parse_num(r.get("inp", ""))
        want, w_err = parse_num(r.get("want", ""))
        actual, a_err = parse_num(r.get("actual", ""))
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        errs = [e for e in (e_err, c_err, i_err, w_err, a_err) if e]
        if errs:
            _add(findings, "MA0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "kind": ""})
            continue
        # 结论认不出也是 MA0，但只占这一条、不挡后面的判定。
        # 放在这里而不是行尾，是为了让同一行的码号始终从小到大排。
        if v_err:
            _add(findings, "MA0", row, label, v_err)

        kind = exp["kind"]
        if kind == KIND_UNK:
            blind.append(f"第 {row} 行：「算式」填的是不确定，判不了是哪一类运算")
            stats.append({"row": row, "obj": obj, "kind": ""})
            continue

        # 指令与算式不搭：算式是幂却用 ROUND、算式是取整却用 EXP，都属于填错
        if not _fits(kind, cmd):
            _add(findings, "MA0", row, label,
                 f"算式「{exp['raw']}」是{kind}，可「用的指令」填的是 {cmd}——"
                 f"{'幂与开方只能走 EXP(y*LN(x))' if kind in (KIND_POW, KIND_ROOT) else ''}"
                 f"{'取整只能走 ROUND 或 TRUNC' if kind == KIND_ROUND else ''}"
                 f"{'对数走 LN（以 10 为底要先换底）' if kind in (KIND_LG, KIND_LN) else ''}。"
                 f"指令和算式对不上，后面的数再怎么填都不对")
            stats.append({"row": row, "obj": obj, "kind": kind})
            continue

        x = exp["x"]

        # ---- MA4 定义域：0 或负数的对数、负数的偶次方根
        # 官方没写定义域，报它是因为数学上无定义，所以只到 WARN
        dom_bad = ""
        if kind in (KIND_LG, KIND_LN) and x <= 0:
            dom_bad = (f"要对 {x:g} 取{'常用' if kind == KIND_LG else '自然'}对数，"
                       f"可 0 与负数的对数在实数范围里没有定义")
        elif kind == KIND_ROOT and exp.get("n") and int(exp["n"]) % 2 == 0 and x < 0:
            dom_bad = f"要对 {x:g} 开 {int(exp['n'])} 次方，负数开偶次方在实数范围里没有定义"
        if dom_bad:
            _add(findings, "MA4", row, label,
                 f"{dom_bad}。官方这两页没写越界时指令返回什么（是报错、是 0、还是溢出），"
                 f"所以这里只提醒、不判结论；真要这么算，先在仿真里试一遍看 OUT 是什么")

        # ---- MA1 幂与开方：EXP 的输入必须是「指数」，不是底数
        if kind in (KIND_POW, KIND_ROOT) and cmd == CMD_EXP:
            right = exp["y"] * math.log(x) if x > 0 else float("nan")
            # 万一 y·ln x 正好等于底数，就分不清了，只报判不了
            ambiguous = x > 0 and _close(right, x)
            bad_input = isinstance(inp, float) and _close(inp, x) and not ambiguous
            bad_actual = (isinstance(actual, float) and x > 0
                          and _close(actual, math.exp(x)) and not ambiguous)
            good_input = isinstance(inp, float) and x > 0 and _close(inp, right)
            if (bad_input or bad_actual) and not good_input:
                hint = (f"应填 {exp['y']:g}×ln({x:g}) = {right:.6f}"
                        if x > 0 else "底数不大于 0，这条路算不了")
                _add(findings, "MA1", row, label,
                     f"EXP 算的是「e 的 IN 次方」，IN 要填指数，不是底数。"
                     f"{exp['raw']}的正确写法是 EXP({exp['y']:g}*LN({x:g}))，{hint}；"
                     f"填成 {x:g} 得到的是 e 的 {x:g} 次方"
                     f"（{math.exp(x):.6f}），不是 {x:g} 的 {exp['y']:g} 次方"
                     f"（{pow_value(x, exp['y']):.6f}）——差这么多也不报错")

        # ---- MA2 以 10 为底的对数：LN 算出来的是自然对数，差 ln10 倍
        if kind == KIND_LG and cmd == CMD_LN and x > 0:
            right_lg = math.log10(x)
            if isinstance(actual, float) and isinstance(want, float) \
                    and _close(actual, math.log(x)) and _close(want, right_lg):
                _add(findings, "MA2", row, label,
                     f"lg{x:g} = {right_lg:.6f}，而 LN({x:g}) = {math.log(x):.6f}——"
                     f"两者差 ln10 ≈ {LN10:.6f} 倍。官方给的换底写法是 "
                     f"lg{x:g} = LN({x:g})/LN(10)，只写 LN({x:g}) 拿到的是自然对数。"
                     f"看到「差了 2.3 倍」先怀疑换底，别怀疑精度")

        # ---- MA3 取整：16.5 是两条指令唯一的分岔点
        if kind == KIND_ROUND:
            hi, lo = round_half_up(x), trunc(x)
            if isinstance(want, float):
                if hi == lo:
                    if not _exact(want, hi):
                        blind.append(f"第 {row} 行：{x:g} 的小数部分不到 0.5，"
                                     f"ROUND 与 TRUNC 都是 {hi:g}，可期望结果填的是 {want:g}——"
                                     f"问题不在取整上，要去查类型、地址或扫描顺序")
                elif cmd == CMD_ROUND and _exact(want, lo):
                    _add(findings, "MA3", row, label,
                         f"{x:g} 用 ROUND 得 {hi:g}（四舍五入），TRUNC 才得 {lo:g}（舍去小数）。"
                         f"期望结果填的是 {want:g}，说明要的是截断——要么换成 TRUNC，"
                         f"要么把期望值改成 {hi:g}。官方例子：VD10=16.5 时 ROUND 得 17、"
                         f"TRUNC 得 16，两条指令只在小数部分 ≥ 0.5 时不一样")
                elif cmd == CMD_TRUNC and _exact(want, hi):
                    _add(findings, "MA3", row, label,
                         f"{x:g} 用 TRUNC 得 {lo:g}（舍去小数），ROUND 才得 {hi:g}（四舍五入）。"
                         f"期望结果填的是 {want:g}，说明要的是四舍五入——要么换成 ROUND，"
                         f"要么把期望值改成 {lo:g}")
                elif not _exact(want, hi) and not _exact(want, lo):
                    blind.append(f"第 {row} 行：{x:g} 取整只可能是 {lo:g} 或 {hi:g}，"
                                 f"可期望结果填的是 {want:g}，对不上任何一种，判不了")

        # ---- MA5 结论与事实
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "MA5", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        # ---- 剩下的进盲区
        if isinstance(want, str):            # want 是 UNK
            if not (kind in (KIND_LG, KIND_LN) and x <= 0):
                blind.append(f"第 {row} 行：没填「期望结果」，判不了算出来的数对不对")
        elif kind == KIND_LG and cmd == CMD_LN and not isinstance(actual, float):
            blind.append(f"第 {row} 行：算式是以 10 为底的对数、指令用的是 LN，"
                         f"可没填「实际结果」——看不出有没有做换底（LN(x)/LN(10)），判不了")

        stats.append({"row": row, "obj": obj, "kind": kind})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_pow = sum(1 for s in stats if s.get("kind") in (KIND_POW, KIND_ROOT))
    n_log = sum(1 for s in stats if s.get("kind") in (KIND_LG, KIND_LN))
    n_round = sum(1 for s in stats if s.get("kind") == KIND_ROUND)
    n_x = len(rows) - n_pow - n_log - n_round
    tail = f" / 前提不成立或没能分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（幂与开方 {n_pow} 行 / 对数 {n_log} 行 / "
               f"取整 {n_round} 行{tail}），"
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
        out.append("  取整用的指令与期望一致（16.5 这种 .5 边界也对得上）；")
        out.append("  幂与开方走 EXP(y*LN(x))，IN 填的是指数不是底数；")
        out.append("  以 10 为底的对数做了换底；没有对 0 或负数取对数。")
        out.append("  注意这只是说这张表里的算式与数值自洽：程序里到底怎么写的、")
        out.append("  指令有没有被跳过，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- calc
def _calc_text(exp: dict) -> str:
    kind, x, y = exp["kind"], exp["x"], exp["y"]
    L: list[str] = [f"算式：{exp['raw']}（{kind}）"]
    if kind in (KIND_POW, KIND_ROOT):
        if x <= 0:
            L.append(f"  底数 {x:g} 不大于 0，走 EXP(y*LN(x)) 这条路算不了。")
            L.append("  负数开奇次方、0 的对数在指令里返回什么，官方没写，本工具不判。")
            return "\n".join(L)
        right = y * math.log(x)
        L.append(f"  正确写法：EXP({y:g}*LN({x:g}))")
        L.append(f"  结果：{pow_value(x, y):.6f}")
        L.append(f"  拆开看：LN({x:g}) = {math.log(x):.6f}，乘 {y:g} 得 {right:.6f}，"
                 f"EXP 再取 e 的这么多次方")
        L.append(f"  若误填 EXP({x:g})：{math.exp(x):.6f} —— 那是 e 的 {x:g} 次方，"
                 f"不是 {x:g} 的 {y:g} 次方")
    elif kind == KIND_LG:
        if x <= 0:
            L.append(f"  {x:g} 的常用对数在实数范围里没有定义，官方没写指令怎么处理。")
            return "\n".join(L)
        L.append(f"  正确写法：LN({x:g})/LN(10)")
        L.append(f"  结果：{math.log10(x):.6f}")
        L.append(f"  若直接写 LN({x:g})：{math.log(x):.6f} —— 那是自然对数，"
                 f"大 ln10 ≈ {LN10:.6f} 倍")
    elif kind == KIND_LN:
        if x <= 0:
            L.append(f"  {x:g} 的自然对数在实数范围里没有定义，官方没写指令怎么处理。")
            return "\n".join(L)
        L.append(f"  正确写法：LN({x:g})")
        L.append(f"  结果：{math.log(x):.6f}")
    elif kind == KIND_ROUND:
        hi, lo = round_half_up(x), trunc(x)
        L.append(f"  ROUND：{hi:g}    TRUNC：{lo:g}")
        if hi == lo:
            L.append(f"  小数部分不到 0.5，两条指令结果一样，用哪条都对")
        else:
            L.append(f"  小数部分 ≥ 0.5，两条指令在这里分岔——"
                     f"要四舍五入用 ROUND，要舍去小数用 TRUNC")
    return "\n".join(L)


_SELF_CHECK = [
    ("5的3次方", 125.0, "EXP(3*LN(5))"),
    ("125开3次方", 5.0, "EXP((1/3)*LN(125))"),
    ("5的1.5次方", 11.18034, "EXP(1.5*LN(5))"),
]


def _selfcheck_text() -> str:
    L: list[str] = ["用官方四个例子自校验（官方《自然指数与对数指令》给的数）：", ""]
    ok = 0
    for expr, want, form in _SELF_CHECK:
        exp, err = parse_expr(expr)
        if err:
            L.append(f"  [FAIL] {expr}：{err}")
            continue
        got = pow_value(exp["x"], exp["y"])
        hit = _close(got, want, rel=1e-4)
        ok += 1 if hit else 0
        L.append(f"  [{'OK  ' if hit else 'FAIL'}] {expr} = {form} = {want:g}"
                 f"  → 复算 {got:.6f}")
    lg = math.log(5) / math.log(10)
    hit = _close(lg, 0.69897, rel=1e-4)
    ok += 1 if hit else 0
    L.append(f"  [{'OK  ' if hit else 'FAIL'}] lg5 = LN(5)/LN(10) = 0.69897"
             f"  → 复算 {lg:.6f}")
    L.append("")
    L.append(f"四条对上 {ok} 条。对不上说明浮点实现与官方例子不一致，别拿它判人。")
    return "\n".join(L)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("取整与幂运算：两条取整、两条指数对数，六条码")
    L.append("")
    L.append("依据：官方《取整指令》materialaggregation_433.html（2024-01-10）、")
    L.append("      《自然指数与对数指令》materialaggregation_436.html（2024-01-10）")
    L.append("")
    L.append("一、四条指令")
    L.append("  ROUND  实数→双整数，四舍五入    官方：16.5 → 17")
    L.append("  TRUNC  实数→双整数，舍去小数    官方：16.5 → 16")
    L.append("  EXP    e 的 IN 次方 → OUT")
    L.append("  LN     IN 的自然对数 → OUT")
    L.append("")
    L.append("二、取整只在 .5 处分岔")
    L.append("  16.2 → ROUND 16、TRUNC 16（一样）")
    L.append("  16.5 → ROUND 17、TRUNC 16（唯一分歧）")
    L.append("  16.8 → ROUND 17、TRUNC 16")
    L.append("  小数部分不到 0.5 还说「取整不对」，问题不在取整上")
    L.append("")
    L.append("三、幂与开方只能拼")
    L.append("  x 的 y 次方 = EXP(y*LN(x))")
    L.append("  5 的 3 次方 = EXP(3*LN(5)) = 125")
    L.append("  125 开 3 次方 = EXP((1/3)*LN(125)) = 5")
    L.append("  误填 EXP(5) = 148.413159（那是 e 的 5 次方）")
    L.append("")
    L.append("四、以 10 为底的对数要换底")
    L.append("  lg5 = LN(5)/LN(10) = 0.698970")
    L.append("  只写 LN(5) = 1.609438，差 ln10 ≈ 2.302585 倍")
    L.append("  「差了 2.3 倍」就是没换底的指纹")
    L.append("")
    L.append("五、六条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  MA0 → MA1 → MA2 → MA3 → MA4 → MA5")
    L.append("  MA0 命中后这一行不再往下判（含 MA5）")
    L.append("  MA1 与 MA2 要有输入或实际结果才判，只看指令名不够")
    L.append("  MA4 是 WARN：数学上无定义，但官方没写指令怎么处理")
    L.append("")
    L.append("七、不判什么")
    L.append("  版本起点、REAL 溢出与精度、有没有更直接的指令、负数开奇次方返回什么")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("算式算错，按「是哪一类 → 取整有没有 .5 → 幂的输入是底数还是指数 →")
    L.append("对数换没换底」四步排。")
    L.append("")
    L.append("第 1 步：算式是哪一类")
    L.append("  取整（ROUND/TRUNC）→ 第 2 步；幂与开方（EXP）→ 第 3 步；")
    L.append("  对数（LN，含换底）→ 第 4 步。")
    L.append("")
    L.append("第 2 步：取整——小数部分到 0.5 了吗")
    L.append("  16.5 这种 .5 边界，ROUND 得 17、TRUNC 得 16，差 1 是正常的。")
    L.append("  小数部分不到 0.5 还差 1，问题不在取整上。→ MA3")
    L.append("")
    L.append("第 3 步：幂——EXP 的 IN 填的是指数还是底数")
    L.append("  EXP 算的是 e 的 IN 次方。5 的 3 次方要填 3*LN(5)=4.828314，不是 5。")
    L.append("  填成 5 会得到 148.413159，不报错、只是错。→ MA1")
    L.append("")
    L.append("第 4 步：对数——换底了吗")
    L.append("  lg5 = LN(5)/LN(10)。只写 LN(5) 拿到的是自然对数，大 2.302585 倍。→ MA2")
    L.append("  另外 0 与负数的对数无定义，负数不能开偶次方。→ MA4")
    L.append("")
    L.append("四步都对、数还对不上时：只报判不了。REAL 精度、溢出、指令有没有被跳过，")
    L.append("离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = "设备,算式,用的指令,指令输入,期望结果,实际结果,结论,备注"

_DEMO = """1号机,5的3次方,EXP,4.828314,125,125,正常,IN 填的是 3*LN(5)，对
2号机,5的3次方,EXP,5,125,148.413159,有问题,MA1 把底数填进了 EXP
3号机,lg5,LN,5,0.69897,1.609438,有问题,MA2 没换底，大 2.302585 倍
4号机,lg5,LN,5,0.69897,0.69897,正常,换了底
5号机,16.5取整,ROUND,16.5,16,,有问题,MA3 要截断却用 ROUND
6号机,16.5取整,TRUNC,16.5,17,,正常,MA3+MA5 要四舍五入却用 TRUNC 且结论写正常
7号机,16.5取整,ROUND,16.5,17,,正常,.5 边界用 ROUND 是对的
8号机,16.2取整,TRUNC,16.2,16,,正常,小数部分不到 0.5，两条一样
9号机,125开3次方,EXP,1.609438,5,5,正常,IN 填的是 (1/3)*LN(125)，对
10号机,ln0,LN,0,,,有问题,MA4 对 0 取对数
11号机,-8开2次方,EXP,1.039721,,,不确定,MA4 负数开偶次方
12号机,5的3次方,ROUND,5,125,,不确定,MA0 指令与算式不搭
13号机,5的3次方,EXP,4.828314,,,不确定,判不了：没填期望结果
14号机,lg5,LN,5,0.69897,,不确定,判不了：没填实际结果，看不出换没换底
,16.5取整,ROUND,16.5,17,,正常,MA0 设备空着
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="取整与幂运算核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="四条指令、.5 分界、拼法、六条码与判定先后")
    sub.add_parser("paths", help="四步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本算式表 CSV")

    p_calc = sub.add_parser("calc", help="算一条算式的正确写法与结果")
    p_calc.add_argument("--expr", help="如 5的3次方 / 125开三次方 / lg5 / 16.5取整")
    p_calc.add_argument("--selfcheck", action="store_true",
                        help="用官方例子自校验")

    p_chk = sub.add_parser("check", help="核对一张算式表 CSV")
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
    if a.sub == "calc":
        if a.selfcheck:
            print(_selfcheck_text())
            return 0
        if not a.expr:
            print("calc 要么给 --expr，要么给 --selfcheck")
            return 3
        exp, err = parse_expr(a.expr)
        if err:
            print(err)
            return 3
        print(_calc_text(exp))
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
