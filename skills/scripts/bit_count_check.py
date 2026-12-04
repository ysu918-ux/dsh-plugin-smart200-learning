#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bit_count_check.py —— 位计数：统计一个字节、字或双字里 1 的个数。

离线只读。读一张手抄的位计数程序核对表，判「8 台设备跑了几台」这类程序
断在哪一步：循环次数、移位指令宽度、看没看 SM1.1、上一周期值放哪、什么时候清零。

唯一依据：官方《子程序例程（统计一个字节、字或双字当中1的个数）》
materialaggregation_454.html（2024-01-10）。
同系列的《移位指令》materialaggregation_434.html 正文需登录，
本工具只引用它露出的两句（三大类分法、SHL_W 为字左移），不外推。

用法：
  python scripts/bit_count_check.py map
  python scripts/bit_count_check.py paths
  python scripts/bit_count_check.py demo
  python scripts/bit_count_check.py calc --value 182
  python scripts/bit_count_check.py calc --selfcheck
  python scripts/bit_count_check.py check 位计数表.csv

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

W8, W16, W32 = 8, 16, 32
WIDTHS = (W8, W16, W32)
WIDTH_CN = {W8: "字节", W16: "字", W32: "双字"}

DIR_L, DIR_R = "左", "右"

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

BIT_OK = "SM1.1"        # 移出位
BIT_NONE = "没判"
BIT_OTHER = "别的东西"

PREV_INOUT = "INOUT"
PREV_TEMP = "TEMP"
PREV_VAR = "普通变量"
PREV_NONE = "不做变化检测"

CLR_FIRST = "首次循环"
CLR_EVERY = "每次调用"
CLR_NEVER = "从不清零"

CHECK_CODES = tuple(f"BC{i}" for i in range(7))
# BC5 是「从不清零」——有些设计要的就是累计值，官方例程只是没这么用，只提醒不判死
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["BC5"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "BC0": "认不出或填错（设备空、位宽或循环次数或移位指令认不出）",
    "BC1": "位宽与数据宽度对不上（循环次数不是 8/16/32，或统计对象地址宽度不符）",
    "BC2": "移位指令的宽度与位宽不一致（字节数据用字左移）",
    "BC3": "判断的不是 SM1.1（移出位）",
    "BC4": "上一周期值放在 TEMP（官方页脚勘误：改成 INOUT）",
    "BC5": "从不清零（每周期累加，数字越滚越大）",
    "BC6": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表里的写法与官方例程对不对得上，不打开工程、不连 CPU、不看梯形图",
    "移位指令与判断 SM1.1 之间隔了别的指令（会把 SM1.1 改掉），表里看不到顺序，判不了",
    "FOR-NEXT 嵌套、循环体里放沿/定时器/计数器归 for_next_check.py，本页不重复",
    "统计结果存哪个地址、会不会跟别的变量打架归 vspace_check.py / store_check.py",
    "循环移位与普通移位哪条更快，官方没写，不判",
    "负数、REAL 的位模式：统计的是位模式不是数值大小，本页不管类型解释",
    "子程序里 TEMP / INOUT 的完整规则归 subroutine.md 与 subr_check.py，本页只引用结论",
    "官方例程那几张程序图里的具体网络看不到文字，只按官方文字说明判",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "src": ("统计对象", "输入", "要统计的"),
    "width": ("位宽", "宽度", "数据宽度"),
    "times": ("循环次数", "循环", "次数"),
    "sh": ("移位指令", "指令", "助记符"),
    "bit": ("判断移出位", "移出位", "判断"),
    "prev": ("上一周期值", "上次值", "中间变量"),
    "clear": ("清零时机", "清零"),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "width", "times", "sh")
REQUIRED_CN = {"obj": "设备", "width": "位宽", "times": "循环次数", "sh": "移位指令"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/", "空")


# ---------------------------------------------------------------- 位宽
_CN_WIDTH = {"八": W8, "十六": W16, "三十二": W32}
_TIMES_UNIT_RE = re.compile(r"\s*(?:次|遍|圈)$")


def parse_width(raw: str) -> tuple[int | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「位宽」空着（字节 8 / 字 16 / 双字 32）"
    if _unk(t):
        return None, "「位宽」填的是不确定，判不了"
    # 双字先判：「双字」里含「字」，「字节」里也含「字」
    if "双字" in t or "DWORD" in t.upper() or "DW" in t.upper():
        return W32, None
    if "字节" in t or "BYTE" in t.upper():
        return W8, None
    if "字" in t or "WORD" in t.upper():
        return W16, None
    m = re.search(r"\d+", t)
    if m and int(m.group(0)) in WIDTHS:
        return int(m.group(0)), None
    return None, f"「位宽」填的「{t}」认不出（字节 8 / 字 16 / 双字 32，或直接写数字）"


def parse_times(raw: str) -> tuple[int | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「循环次数」空着（字节 8 次 / 字 16 次 / 双字 32 次）"
    if _unk(t):
        return None, "「循环次数」填的是不确定，判不了"
    body = _TIMES_UNIT_RE.sub("", t).strip()
    if body in _CN_WIDTH:
        return _CN_WIDTH[body], None
    if re.fullmatch(r"\d+", body):
        n = int(body)
        if n <= 0:
            return None, f"「循环次数」填的是 {n}，循环至少得跑一次"
        if n > 999:
            return None, f"「循环次数」填的是 {n}，这个数不像是统计 8/16/32 位用的"
        return n, None
    return None, f"「循环次数」填的「{t}」不是一个整数"


# ---------------------------------------------------------------- 移位指令
def parse_shift(raw: str) -> tuple[dict | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「移位指令」空着（如 字节左移 / 字右移 / SHL_W）"
    if _unk(t):
        return None, "「移位指令」填的是不确定，判不了"
    up = t.upper().replace(" ", "").replace("_", "")
    cycle = ("循环" in t) or ("ROL" in up) or ("ROR" in up)
    if "左" in t or "SHL" in up or "ROL" in up:
        d = DIR_L
    elif "右" in t or "SHR" in up or "ROR" in up:
        d = DIR_R
    else:
        return None, (f"「移位指令」填的「{t}」看不出是左移还是右移"
                      f"（写 字节左移 / 字右移 / SHL_W 这几种）")
    w: int | None = None
    if "双字" in t:
        w = W32
    elif "字节" in t:
        w = W8
    elif "字" in t:
        w = W16
    elif up.endswith("DW") or up.endswith("D"):
        w = W32
    elif up.endswith("B"):
        w = W8
    elif up.endswith("W"):
        w = W16
    return {"w": w, "dir": d, "cycle": cycle, "raw": t}, None


# ---------------------------------------------------------------- 其它列
def parse_bit(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None                      # 空着 → 判不了，不算填错
    if _unk(t):
        return None, None
    up = t.upper().replace(" ", "")
    if "SM1.1" in up or "溢出位" in t:
        return BIT_OK, None
    if t in ("无", "没判", "不看", "不判断", "没有", "无判断", "不用"):
        return BIT_NONE, None
    return BIT_OTHER, None


def parse_prev(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return None, None
    up = t.upper().replace(" ", "").replace("_", "").replace("-", "")
    if "TEMP" in up or "临时" in t:
        return PREV_TEMP, None
    if "INOUT" in up or "输入输出" in t or "IN-OUT" in t:
        return PREV_INOUT, None
    if t in ("无", "不做", "不做变化检测", "不检测", "没有"):
        return PREV_NONE, None
    return PREV_VAR, None


def parse_clear(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return None, None
    if "从不清零" in t or "不清零" in t or t in ("无", "不", "没有"):
        return CLR_NEVER, None
    if "首次" in t or "第一次" in t or "首圈" in t or "第一圈" in t:
        return CLR_FIRST, None
    if "每次" in t or "每周期" in t:
        return CLR_EVERY, None
    return None, None


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t or "不对" in t:
        return VD_BAD, None
    if "正常" in t or t == "对":
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


# 统计对象地址 → 宽度。只认 V/I/M/Q/S 这几个常见区，别的当没写
_ADDR_RE = re.compile(r"([VIQMSTL])([BWD])(\d+)", re.I)
_ADDR_W = {"B": W8, "W": W16, "D": W32}


def parse_src_width(raw: str) -> int | None:
    t = _s(raw)
    if not t:
        return None
    m = _ADDR_RE.search(t)
    if not m:
        return None
    return _ADDR_W[m.group(2).upper()]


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

        # ---- BC0 设备与各列认得出来吗
        if not obj:
            _add(findings, "BC0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "width": None})
            continue

        width, w_err = parse_width(r.get("width", ""))
        times, t_err = parse_times(r.get("times", ""))
        sh, s_err = parse_shift(r.get("sh", ""))
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        errs = [e for e in (w_err, t_err, s_err) if e]
        if errs:
            _add(findings, "BC0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "width": None})
            continue
        # 结论认不出也是 BC0，但只占这一条、不挡后面的判定。
        # 放在这里而不是行尾，是为了让同一行的码号始终从小到大排。
        if v_err:
            _add(findings, "BC0", row, label, v_err)

        # ---- BC1 位宽这条链：循环次数、统计对象地址
        if times != width:
            hint = ""
            if sh and sh["cycle"] and times > width:
                hint = (f"而且用的是循环移位——挤出去的位会从另一头绕回来，"
                        f"多移一轮就把同一批 1 又数一遍（算术必然）")
            elif times > width:
                hint = "多移的次数多半只是白跑（官方这一页没写移入什么，标 inferred）"
            else:
                hint = "少移的次数意味着有一头根本没数到，结果偏小而且不报错"
            _add(findings, "BC1", row, label,
                 f"位宽是 {width}（{WIDTH_CN[width]}），循环次数却填了 {times}。"
                 f"官方例程的原话是「由于一个字节为8位，所以循环次数为8」——"
                 f"字节 8 次、字 16 次、双字 32 次，次数必须等于位宽。{hint}")
        sw = parse_src_width(r.get("src", ""))
        if sw is not None and sw != width:
            if width < sw:
                tail2 = (f"只数了低 {width} 位，另外 {sw - width} 位没数到，"
                         f"结果偏小而且不报错")
            else:
                tail2 = (f"地址只有 {sw} 位，按 {width} 位统计会把相邻的 "
                         f"{width - sw} 位也数进来——数出来的是隔壁设备的状态")
            _add(findings, "BC1", row, label,
                 f"统计对象填的是「{r.get('src', '')}」，按地址看是 {sw} 位"
                 f"（{WIDTH_CN[sw]}），可位宽填的是 {width}——{tail2}")

        # ---- BC2 移位指令的宽度
        if sh["w"] is None:
            blind.append(f"第 {row} 行：「移位指令」写的是「{sh['raw']}」，"
                         f"看不出是字节、字还是双字，判不了宽度对不对")
        elif sh["w"] != width:
            if width > sh["w"]:
                why = (f"移位指令比数据窄，高 {width - sh['w']} 位从头到尾没被数到——"
                       f"结果只会偏小，而且不报错")
            else:
                why = (f"移位指令比数据宽，移一次挤出去的是更宽那一级的最高位，"
                       f"多出来的 {sh['w'] - width} 位是相邻字节的内容，"
                       f"会把隔壁那台设备的状态也数进来")
            _add(findings, "BC2", row, label,
                 f"位宽是 {width}（{WIDTH_CN[width]}），可「{sh['raw']}」是 "
                 f"{sh['w']} 位的移位。官方例程用的是「字节左移指令」，宽度跟着数据走。"
                 f"{why}")

        # ---- BC3 判断的是不是 SM1.1
        bit, _ = parse_bit(r.get("bit", ""))
        if bit == BIT_NONE:
            _add(findings, "BC3", row, label,
                 "「判断移出位」填的是不判。官方程序段 6 是「利用特殊寄存器 SM1.1 "
                 "检测移位指令移出位是否为 1，若为 1 则执行自累加」——"
                 "不看移出位，累加的就变成「移位次数」，不是 1 的个数")
        elif bit == BIT_OTHER:
            _add(findings, "BC3", row, label,
                 f"判断的是「{r.get('bit', '')}」，不是 SM1.1。移出位只进 SM1.1"
                 f"（系统符号表里叫 Overflow_Illegal），别的位判断的是别的东西")
        elif bit is None and not _s(r.get("bit", "")):
            blind.append(f"第 {row} 行：没填「判断移出位」，判不了有没有看 SM1.1")

        # ---- BC4 上一周期值放在哪
        prev, _ = parse_prev(r.get("prev", ""))
        if prev == PREV_TEMP:
            _add(findings, "BC4", row, label,
                 "上一周期值放在 TEMP 里。TEMP 只在本次执行中有效、两次执行之间不保持，"
                 "还会取到同层前一个子程序的残留值——拿它存「上一扫描周期的值」等于没存。"
                 "官方这一页的页脚自己写了勘误：「子程序中TEMP1变量没有先赋值后使用，"
                 "TEMP变量类型需要改成INOUT变量类型」")

        # ---- BC5 清零时机
        clear, _ = parse_clear(r.get("clear", ""))
        if clear == CLR_NEVER:
            _add(findings, "BC5", row, label,
                 "从不清零。官方程序段 4 是「第一次循环时，清零输出计数」——"
                 "一次都不清，就是每个扫描周期往上加，数字越滚越大"
                 "（现场那句「台数一直涨」就是这么来的）。要的本来就是累计值时"
                 "才这么写，所以只提醒、不判死")

        # ---- BC6 结论与事实
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "BC6", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        stats.append({"row": row, "obj": obj, "width": width})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n8 = sum(1 for s in stats if s.get("width") == W8)
    n16 = sum(1 for s in stats if s.get("width") == W16)
    n32 = sum(1 for s in stats if s.get("width") == W32)
    n_x = len(rows) - n8 - n16 - n32
    tail = f" / 认不出或没分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（字节 {n8} 行 / 字 {n16} 行 / 双字 {n32} 行{tail}），"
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
        out.append("  循环次数等于位宽（字节 8 / 字 16 / 双字 32）；")
        out.append("  移位指令的宽度跟数据一致；判断的是 SM1.1（移出位）；")
        out.append("  上一周期值没放 TEMP；清零放在第一次循环里。")
        out.append("  注意这只是说这张表里的写法跟官方例程对得上：")
        out.append("  程序里到底怎么写的、移位与判断之间插没插别的指令，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- calc
def parse_value(raw: str) -> tuple[int | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "calc 要么给 --value，要么给 --selfcheck"
    body = t.replace(" ", "").replace("_", "")
    m = re.fullmatch(r"(?:2#|0B|0b)([01]+)", body)
    if m:
        return int(m.group(1), 2), None
    m = re.fullmatch(r"(?:16#|0X|0x)([0-9A-Fa-f]+)", body)
    if m:
        return int(m.group(1), 16), None
    m = re.fullmatch(r"8#([0-7]+)", body)
    if m:
        return int(m.group(1), 8), None
    if re.fullmatch(r"-?\d+", body):
        return int(body), None
    return None, f"「{t}」不是一个数（认 182 / 16#B6 / 2#10110110 这几种写法）"


def _bits_text(v: int, width: int) -> str:
    s = format(v & ((1 << width) - 1), f"0{width}b")
    if width == 8:
        return "2#" + s
    half = width // 2
    return "2#" + s[:half] + "_" + s[half:]


def _calc_text(v: int, width: int | None) -> str:
    L: list[str] = []
    if v < 0:
        L.append(f"{v} 是负数。统计的是位模式，负数按补码看是另一回事，")
        L.append("本工具不替你解释类型，请先把值转成无符号再数。")
        return "\n".join(L)
    if width is None:
        width = W8 if v <= 0xFF else (W16 if v <= 0xFFFF else W32)
    if v > (1 << width) - 1:
        L.append(f"{v} 装不进 {width} 位（上限 {1 << width}）。")
        L.append("换个更宽的位宽再看，或者先确认这个值到底该用字节、字还是双字。")
        return "\n".join(L)
    cnt = bin(v).count("1")
    L.append(f"值：{v}（{_bits_text(v, width)}），位宽 {width}（{WIDTH_CN[width]}）")
    L.append(f"1 的个数：{cnt}  0 的个数：{width - cnt}")
    L.append("")
    L.append("怎么数出来的：每移一次只有一位被挤出，看它是不是 1，是就加一；")
    L.append(f"移够 {width} 次，整个数就过完了。左右移都行，方向只影响先后顺序。")
    if width == W8:
        L.append("")
        L.append(f"8 台设备的场景（I0.0~I0.7）：{cnt} 台在运行。")
    return "\n".join(L)


_SELF_CHECK = [
    ("0", 8, 0),
    ("255", 8, 8),
    ("182", 8, 5),
    ("2#10110110", 8, 5),
    ("16#55", 8, 4),
    ("65535", 16, 16),
    ("4294967295", 32, 32),
]


def _selfcheck_text() -> str:
    L: list[str] = ["用固定的几组值自校验（位计数是纯算术，对不上就是实现坏了）：", ""]
    ok = 0
    for raw, width, want in _SELF_CHECK:
        v, err = parse_value(raw)
        if err:
            L.append(f"  [FAIL] {raw}：{err}")
            continue
        got = bin(v).count("1")
        hit = got == want
        ok += 1 if hit else 0
        L.append(f"  [{'OK  ' if hit else 'FAIL'}] {raw:<12} = {_bits_text(v, width):<22}"
                 f" → 1 的个数 {got}（期望 {want}）")
    L.append("")
    L.append(f"{len(_SELF_CHECK)} 组对上 {ok} 组。")
    return "\n".join(L)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("位计数：统计一个字节、字或双字里 1 的个数，七条码")
    L.append("")
    L.append("依据：官方《子程序例程（统计一个字节、字或双字当中1的个数）》")
    L.append("      materialaggregation_454.html（2024-01-10）")
    L.append("")
    L.append("一、官方场景")
    L.append("  8 台设备的运行反馈 I0.0~I0.7，统计目前正在运行的设备个数")
    L.append("  三个子程序 Count_Byte / Count_Word / Count_DWord，一套算法三种宽度")
    L.append("")
    L.append("二、算法三步（官方程序段 3~7）")
    L.append("  1 循环：一个字节 8 位，所以循环 8 次")
    L.append("  2 移位：字节左移，也可以字节右移")
    L.append("  3 判断：用 SM1.1 看移出位是不是 1，是就自累加")
    L.append("")
    L.append("三、位宽与次数")
    L.append("  字节 VB/IB/MB  8 位   循环 8 次   结果 0~8")
    L.append("  字   VW/IW/MW 16 位   循环 16 次  结果 0~16")
    L.append("  双字 VD/ID/MD 32 位   循环 32 次  结果 0~32")
    L.append("  次数少了漏一头；次数多了普通移位多半白跑，循环移位会重复计数")
    L.append("")
    L.append("四、另外两处")
    L.append("  变化检测：存上一周期值，没变就不重算（上电第一拍输出是初值 0）")
    L.append("  清零：第一次循环时清零；一次都不清就是每周期往上加")
    L.append("  官方页脚勘误：存上一周期值的变量不能放 TEMP，要改成 INOUT")
    L.append("")
    L.append("五、七条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  BC0 → BC1 → BC2 → BC3 → BC4 → BC5 → BC6")
    L.append("  BC0 命中后这一行不再往下判（含 BC6）")
    L.append("  BC5 是 WARN：要的本来就是累计值时，从不清零是对的")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("「8 台设备跑了几台」数不对，按「位宽 → 次数 → 指令宽度 →")
    L.append("看没看 SM1.1 → 上一周期值与清零」五步排。")
    L.append("")
    L.append("第 1 步：位宽是多少")
    L.append("  统计对象是 VB/IB/MB 就是 8 位，VW/IW/MW 是 16 位，VD/ID/MD 是 32 位。")
    L.append("  地址宽度与「位宽」对不上，先改这个。→ BC1")
    L.append("")
    L.append("第 2 步：循环次数等于位宽吗")
    L.append("  8 / 16 / 32，一个不能多、一个不能少。→ BC1")
    L.append("")
    L.append("第 3 步：移位指令的宽度跟着数据走吗")
    L.append("  字节数据用字节移位。字节配字移位会把相邻字节的内容数进来。→ BC2")
    L.append("")
    L.append("第 4 步：判断的是不是 SM1.1")
    L.append("  移出位只进 SM1.1，而且必须紧跟在移位指令后面。→ BC3")
    L.append("")
    L.append("第 5 步：上一周期值放哪、什么时候清零")
    L.append("  存上一周期值不能放 TEMP（官方页脚勘误：改 INOUT）→ BC4")
    L.append("  清零放在第一次循环里；一次都不清就是每周期往上加 → BC5")
    L.append("")
    L.append("五步都对、数还不对时：只报判不了。移位与判断之间插没插别的指令、")
    L.append("程序实际怎么跑，离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = "设备,统计对象,位宽,循环次数,移位指令,判断移出位,上一周期值,清零时机,结论,备注"

_DEMO = """1号机,I0.0~I0.7,8,8,字节左移,SM1.1,INOUT,首次循环,正常,标准写法
2号机,I0.0~I0.7,8,16,字节左移,SM1.1,INOUT,首次循环,有问题,BC1 次数 16 统计字节
3号机,VW100,16,16,字左移,SM1.1,INOUT,首次循环,正常,字的标准写法
4号机,VW100,16,16,字节左移,SM1.1,INOUT,首次循环,有问题,BC2 字节指令移字
5号机,VD200,32,32,双字右移,SM1.1,INOUT,首次循环,正常,双字标准写法
6号机,I0.0~I0.7,8,8,字节左移,SM0.0,INOUT,首次循环,有问题,BC3 判断的不是移出位
7号机,I0.0~I0.7,8,8,字节左移,无,INOUT,首次循环,有问题,BC3 不判移出位
8号机,I0.0~I0.7,8,8,字节左移,SM1.1,TEMP,首次循环,有问题,BC4 TEMP 存上一周期
9号机,I0.0~I0.7,8,8,字节左移,SM1.1,INOUT,从不清零,有问题,BC5 越滚越大
10号机,I0.0~I0.7,8,8,字节左移,SM1.1,INOUT,每次调用,正常,每周期都清也对
11号机,VD200,8,8,字节左移,SM1.1,INOUT,首次循环,有问题,BC1 双字只数低 8 位
12号机,VW100,16,16,字循环左移,SM1.1,INOUT,首次循环,正常,循环移位次数正好也对
13号机,VW100,16,32,字循环左移,SM1.1,INOUT,首次循环,有问题,BC1 多移一轮重复计数
14号机,I0.0~I0.7,8,8,字节左移,SM1.1,TEMP,首次循环,正常,BC4+BC6 结论写正常
15号机,I0.0~I0.7,8,8,,SM1.1,INOUT,首次循环,不确定,BC0 移位指令空着
16号机,I0.0~I0.7,8,8,左移,SM1.1,INOUT,首次循环,不确定,判不了：指令没写宽度
17号机,I0.0~I0.7,8,8,字节左移,,INOUT,首次循环,不确定,判不了：没填判断移出位
,I0.0~I0.7,8,8,字节左移,SM1.1,INOUT,首次循环,正常,BC0 设备空着
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="位计数核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="官方例程、三步算法、位宽表、七条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本位计数表 CSV")

    p_calc = sub.add_parser("calc", help="数一个值里有几个 1")
    p_calc.add_argument("--value", help="如 182 / 16#B6 / 2#10110110")
    p_calc.add_argument("--width", type=int, choices=WIDTHS,
                        help="位宽 8/16/32，不给就按数值大小取最小的")
    p_calc.add_argument("--selfcheck", action="store_true", help="用固定几组值自校验")

    p_chk = sub.add_parser("check", help="核对一张位计数表 CSV")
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
        if not a.value:
            print("calc 要么给 --value，要么给 --selfcheck")
            return 3
        v, err = parse_value(a.value)
        if err:
            print(err)
            return 3
        print(_calc_text(v, a.width))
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
