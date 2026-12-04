#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data_block_check.py —— 数据块的写法：第一行必须显式地址，隐式行前面要留空格。

离线只读。读一份从数据块编辑器里贴出来的文本（一行一个赋值），逐行判地址形式、
算隐式推进、判两个值有没有落在同一段地址上。

唯一依据：官方《数据块的使用》materialaggregation_128.html（2024-01-05）。

用法：
  python scripts/data_block_check.py map
  python scripts/data_block_check.py paths
  python scripts/data_block_check.py demo
  python scripts/data_block_check.py check 数据块.txt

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
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

# 官方：可对 V 存储区的字节（V 或 VB）、字（VW）或双字（VD）地址赋值
ADDR_WIDTH = {"V": 1, "VB": 1, "VW": 2, "VD": 4}

# 别的存储区：出现在数据块里就是写错地方了
OTHER_AREAS = {
    "M", "MB", "MW", "MD", "I", "IB", "IW", "ID", "Q", "QB", "QW", "QD",
    "T", "C", "HC", "S", "SB", "SW", "SD", "SM", "SMB", "SMW", "SMD",
    "AI", "AQ", "AC", "LD", "LW", "L",
}

# 各宽度能表示的范围（下界取有符号、上界取无符号，见 store-range.md）
RANGE = {1: (-128, 255), 2: (-32768, 65535), 4: (-2147483648, 4294967295)}

# 官方：只允许逗号、制表符或空格作分隔符
LEGAL_SEP = re.compile(r"[,\t ]+")
# 这些不是分隔符，出现就是抄错了
BAD_SEP = ("，", "、", "|", "；")

# 官方：注释前面带双正斜杠 //
BAD_COMMENT = (";", "REM")

# 推算用：整数占一个字、实数占一个双字（官方只说「数据值大小」，没给对照表）
BYTES_OF = {"int": 2, "real": 4, "hex2": 2, "hex4": 4, "str": None}

CHECK_CODES = tuple(f"DB{i}" for i in range(10))
# DB7 依赖「整数占一个字」这条推断，而且同一地址写两遍语法上并不非法
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["DB7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "DB0": "认不出 / 行内无法解释（只有地址没有值、引号不闭合、值里有怪字符）",
    "DB1": "第一个赋值行没有显式地址",
    "DB2": "隐式行前面没留空格（纯数字顶格，被当成了地址）",
    "DB3": "地址不在 V 区（写了 M / I / Q / T / C 等）",
    "DB4": "地址写了位（V100.0），数据块只到字节 / 字 / 双字",
    "DB5": "数据值超出该宽度能表示的范围",
    "DB6": "数据值不是常数（引用了别的地址或写了表达式）",
    "DB7": "两个值落在同一段地址上（隐式推进撞上显式地址，或同一地址写了两遍）",
    "DB8": "分隔符不合法（全角逗号、竖线、顿号）",
    "DB9": "注释写法不是 //（用了 ; 或 REM）",
}

BOUNDARY = [
    "只判这份文本自身的写法与地址推进，不打开 Micro/WIN SMART、不读工程、不下载",
    "「什么值算几个字节」官方只说「根据数据值大小」，没给对照表；本包按整数 2 字节、"
    "实数 4 字节推算，字符串不推，所以推进出来的地址仅供参考",
    "不解析符号表：用符号名做地址时只报判不了，不查它对应哪个地址",
    "不判地址对齐：VB100 之后隐式推进会落在 V101（奇地址），官方没要求对齐，不判",
    "不判 V 区总大小与越界，那取决于型号与固件，归 store-range.md",
    "不判下载之后初值留不留，归 download-init.md",
    "不判 DB2 区：数据块编辑器写的是 V 区，DB2 归 db2-region.md",
    "不判字符串初值的转义与长度规则，官方这一页没写",
    "文本里有多处认不出时只报第一处，不猜后面的",
]

_ADDR_RE = re.compile(r"^([A-Za-z]{1,3})(\d+)(?:\.(\d+))?$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_INT_RE = re.compile(r"^[+-]?\d+$")
_REAL_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+[eE][+-]?\d+|\d+\.\d*[eE][+-]?\d+)$")
_HEX_RE = re.compile(r"^[0-9A-Fa-f]+$")


# ---------------------------------------------------------------- 解析
def _strip_comment(line: str) -> tuple[str, str]:
    i = line.find("//")
    if i < 0:
        return line, ""
    return line[:i], line[i:]


def _find_bad_comment(code: str) -> tuple[str, int] | None:
    """找 `;` 与 `REM`，以及不在 16# 里的 `#`。"""
    semi, rem = BAD_COMMENT
    i = code.find(semi)
    if i >= 0:
        return semi, i
    up = code.upper()
    i = up.find(rem)
    if i >= 0:
        return rem, i
    i = 0
    while True:
        i = code.find("#", i)
        if i < 0:
            break
        # `16#FF` 里的 # 是十六进制前缀，不是注释
        if i >= 2 and code[i - 2:i].lower() == "16":
            i += 1
            continue
        return "#", i
    return None


def parse_addr(tok: str) -> tuple[str | None, dict | None, str | None]:
    """返回 (kind, info, err)。kind 是 v / other / symbol / digit。"""
    t = tok.strip()
    if not t:
        return None, None, "地址为空"
    if _INT_RE.match(t):
        # 顶格的纯数字：本来想写隐式值，却忘了留空格
        return "digit", None, None
    m = _ADDR_RE.match(t)
    if not m:
        # 不像任何已知区的地址形式：官方允许写符号名，本包只报判不了
        return "symbol", {"name": t}, None
    pre, num, bit = m.group(1).upper(), m.group(2), m.group(3)
    if pre in ADDR_WIDTH:
        if bit is not None:
            return "bit", {"prefix": pre, "base": int(num), "bit": bit}, None
        return "v", {"prefix": pre, "base": int(num), "width": ADDR_WIDTH[pre]}, None
    if pre in OTHER_AREAS:
        return "other", {"prefix": pre, "base": int(num)}, None
    if bit is not None:
        return "other", {"prefix": pre, "base": int(num)}, None
    # 不像任何已知区：当成符号名
    return "symbol", {"name": t}, None


def parse_value(tok: str) -> tuple[str | None, int | float | None, int | None,
                                   str | None, str | None]:
    """返回 (kind, value, bytes, err, err_code)。

    kind: int / real / hex2 / hex4 / str。
    err_code 分两级：「不是常数」归 DB6（写成了地址引用或表达式），
    其余（引号不闭合、十六进制写错、认不出）归 DB0。
    """
    t = tok.strip()
    if not t:
        return None, None, None, "数据值为空", "DB0"
    low = t.lower()
    if low.startswith("16#"):
        body = t[3:]
        if not _HEX_RE.match(body):
            return None, None, None, f"十六进制常数「{t}」写错了", "DB0"
        v = int(body, 16)
        if v <= 0xFFFF:
            return "hex2", v, BYTES_OF["hex2"], None, None
        if v <= 0xFFFFFFFF:
            return "hex4", v, BYTES_OF["hex4"], None, None
        return None, None, None, f"十六进制常数「{t}」超过 32 位", "DB0"
    if t[0] in "\"'":
        if len(t) >= 2 and t[-1] == t[0]:
            return "str", None, None, None, None
        return None, None, None, f"字符串「{t}」引号不闭合", "DB0"
    if _INT_RE.match(t):
        return "int", int(t), BYTES_OF["int"], None, None
    if _REAL_RE.match(t):
        return "real", float(t), BYTES_OF["real"], None, None
    if _IDENT_RE.match(t) or any(op in t for op in "+-*/"):
        return None, None, None, f"数据值「{t}」不是常数（数据块里只能写常数）", "DB6"
    return None, None, None, f"数据值「{t}」认不出", "DB0"


# ---------------------------------------------------------------- 判定
def _add(findings: list, code: str, row: int, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "where": f"第 {row} 行", "row": row,
                     "text": text, "severity": sev or SEVERITY[code]})


def _fmt_addr(start: int, width: int) -> str:
    if width <= 1:
        return f"V{start}"
    return f"V{start}~V{start + width - 1}"


def check(text: str) -> tuple[list[dict], list[str], list[dict]]:
    findings: list[dict] = []
    blind: list[str] = []
    alloc: list[dict] = []

    cursor: int | None = None       # 下一个可用字节地址
    used: list[tuple[int, int, int]] = []   # (start, end, row)
    seen_first = False

    for row, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r")
        if not line.strip():
            continue

        code, _comment = _strip_comment(line)
        if not code.strip():
            continue          # 只有注释的行，按空行算

        indent = line[:1] in (" ", "\t")

        # ---- DB9 注释写法
        bad_c = _find_bad_comment(code)
        if bad_c is not None:
            mark, pos = bad_c
            _add(findings, "DB9", row,
                 f"注释写法不是 `//`：这一行里有 `{mark}`。官方只认双正斜杠 `//`，"
                 f"`{mark}` 后面的内容不会被当成注释，而是继续按数据解析，于是整行认不出")
            code = code[:pos]

        # ---- DB8 分隔符
        bad_s = [m for m in BAD_SEP if m in code]
        if bad_s:
            _add(findings, "DB8", row,
                 f"分隔符不合法：出现了 `{bad_s[0]}`。官方原话是「允许使用逗号、制表符或"
                 f"空格作为地址和数据值之间的分隔符」——全角逗号、竖线、顿号都不算")
            for m in bad_s:
                code = code.replace(m, " ")

        toks = [t for t in LEGAL_SEP.split(code.strip()) if t]
        if not toks:
            continue

        # ---- 第一行必须显式地址
        if not seen_first:
            seen_first = True
            if indent:
                _add(findings, "DB1", row,
                     "第一个赋值行没有显式地址。官方原话：「数据块的第一行必须分配显式地址。"
                     "可使用存储器地址（绝对地址）或符号表中以前分配给地址的符号名称"
                     "（符号地址）。」——从 V0 起算只是本包的假设，地址仅供参考")

        if indent:
            addr_kind, addr_info = None, None
            values = toks
        else:
            addr_kind, addr_info, addr_err = parse_addr(toks[0])
            values = toks[1:]
            if addr_kind == "digit":
                _add(findings, "DB2", row,
                     f"这一行顶格写了 `{toks[0]}`，会被当成**地址**而不是数据值。"
                     f"官方原话：「它预期地址或符号名称出现在第一个位置。如果继续输入一个"
                     f"隐式数据值条目，输入隐式赋值前在地址位置输入至少一个空格。」"
                     f"——想接着上一行往后写，就在行首留一个空格")
                continue
            if addr_kind is None:
                _add(findings, "DB0", row, addr_err or "地址认不出")
                continue
            if addr_kind == "other":
                _add(findings, "DB3", row,
                     f"地址 `{toks[0]}` 不在 V 区。官方原话：「数据块允许您向 V 存储器的"
                     f"特定位置分配常数」——只能对 V 区的字节（V 或 VB）、字（VW）或双字"
                     f"（VD）赋值。别的区要么用 MOVE 在程序里写，要么根本不该有初值")
                continue
            if addr_kind == "bit":
                _add(findings, "DB4", row,
                     f"地址 `{toks[0]}` 写了位。数据块只到字节 / 字 / 双字（官方原文"
                     f"「字节（V 或 VB）、字（VW）或双字（VD）」）——位初值没有地方写，"
                     f"要在程序第一个扫描周期里自己置")
                continue
            if addr_kind == "symbol":
                blind.append(f"第 {row} 行：地址用的是符号名「{addr_info['name']}」，"
                             f"本包不解析符号表，判不出它落在哪个地址，后面的隐式推进也就断了")
                cursor = None
                continue

        if not values:
            _add(findings, "DB0", row, "只有地址，后面没有数据值")
            continue

        # ---- 逐个值
        if addr_kind == "v":
            start = addr_info["base"]
            decl_width = addr_info["width"]
        else:
            if cursor is None:
                if seen_first and row > 1:
                    # 上一行是符号名或已经断了，这一行的地址推不出来
                    blind.append(f"第 {row} 行：这一行没有地址，而上一行的地址没算出来"
                                 f"（上一行是符号名或字符串，落在哪儿不知道），"
                                 f"接着往后推的位置判不了")
                    continue
                start = 0
            else:
                start = cursor
            decl_width = None

        pos = start
        line_ok = True
        size_unknown = False
        for tok in values:
            kind, val, nbytes, verr, ecode = parse_value(tok)
            if kind is None:
                _add(findings, ecode or "DB0", row, verr or f"数据值「{tok}」认不出")
                line_ok = False
                break
            if kind == "str":
                blind.append(f"第 {row} 行：值 `{tok}` 是字符串。官方这一页只说了"
                             f"「数字值或字符串」，没给字符串占几个字节，"
                             f"这一行之后接着往后推的地址就算不出来了")
                line_ok = False
                size_unknown = True
                break

            width = decl_width if decl_width is not None else nbytes
            lo, hi = RANGE[width]
            if isinstance(val, int) and not (lo <= val <= hi):
                _add(findings, "DB5", row,
                     f"值 {val} 超出 {width} 字节能表示的范围（{lo} ~ {hi}）。"
                     f"这是按 store-range.md 那张宽度表算的，不是数据块自己的规则")
                line_ok = False
                break

            seg = (pos, pos + width)
            clash = next((u for u in used if not (seg[1] <= u[0] or seg[0] >= u[1])), None)
            if clash:
                _add(findings, "DB7", row,
                     f"{_fmt_addr(pos, width)} 与第 {clash[2]} 行已经占过的 "
                     f"{_fmt_addr(clash[0], clash[1] - clash[0])} 重叠。"
                     f"隐式推进是按「整数占一个字、实数占一个双字」推算的（官方只说"
                     f"「根据数据值大小」，没给对照表），所以这条只报提醒；"
                     f"同一地址写两遍在语法上并不非法，但没有意义",
                     sev="WARN")
            used.append((seg[0], seg[1], row))
            alloc.append({"row": row, "addr": _fmt_addr(pos, width),
                          "value": tok, "bytes": width})
            pos += width

        if line_ok:
            cursor = pos
        elif size_unknown:
            # 字符串占了几个字节官方没给，下一个隐式地址从哪儿起算无从得知
            cursor = None

    return findings, blind, alloc


# ---------------------------------------------------------------- 渲染
def _counts(text: str) -> tuple[int, int, int]:
    n = e = i = 0
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            n += 1
            continue
        code, _c = _strip_comment(line)
        if not code.strip():
            n += 1
            continue
        if line[:1] in (" ", "\t"):
            i += 1
        else:
            e += 1
    return e, i, n


def render(findings: list[dict], blind: list[str], alloc: list[dict],
           text: str) -> str:
    e, i, blank = _counts(text)
    out: list[str] = []
    out.append(f"核对 {e + i} 行赋值（显式 {e} 行 / 隐式 {i} 行，另有空行与纯注释 {blank} 行），"
               f"问题 {len(findings)} 条，没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if alloc:
        out.append("地址分配（整数按 2 字节、实数按 4 字节推算；字符串不推）：")
        for a in alloc:
            out.append(f"  第 {a['row']} 行  {a['addr']:<14} {a['value']}")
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
        out.append("这份数据块这一条链是通的：")
        out.append("  第一个赋值行有显式地址；隐式行前面都留了空格；地址都在 V 区、"
                   "没有写位；")
        out.append("  值都是常数、没超范围；推算出来的地址之间没有重叠。")
        out.append("  注意这只是说写法与推进对得上：符号名对应哪个地址、V 区够不够大、"
                   "下载后留不留，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("数据块的写法：第一行必须显式地址、隐式行要留空格、推进靠值的大小，十条码")
    L.append("")
    L.append("依据：官方《数据块的使用》materialaggregation_128.html（2024-01-05）")
    L.append("")
    L.append("一、数据块不是独立的 DB 块")
    L.append("  官方：数据块允许您向 V 存储器的特定位置分配常数（数字值或字符串）")
    L.append("  可对 V 存储区的字节（V 或 VB）、字（VW）或双字（VD）地址赋值")
    L.append("  所以「新建 DB3 放配方」在 SMART 上无处可建——配方就是 V 区的一段地址")
    L.append("  唯一独立的区是 DB2（V3.0 起），归 db2-region.md，不是这个编辑器")
    L.append("")
    L.append("二、四条硬规则")
    L.append("  第一行必须分配显式地址（绝对地址或符号表中的符号名）")
    L.append("  后续行可显式也可隐式；一行可以写多个值")
    L.append("  地址或符号名必须出现在第一个位置；隐式条目要在地址位置留至少一个空格")
    L.append("  分隔符只允许逗号、制表符、空格；注释只有双正斜杠 //")
    L.append("")
    L.append("三、为什么第二行只写个 300 会报地址非法")
    L.append("  编辑器只看行首有没有东西：顶格 → 第一个词当地址")
    L.append("  留了空格或制表符 → 这一行只有数据值，地址接着上一行往后推")
    L.append("  官方注：「在输入非显性地址的行上的数据值前输入一个空格」")
    L.append("")
    L.append("四、推进靠什么")
    L.append("  官方只说「根据先前的地址分配及数据值大小（字节、字或双字）」")
    L.append("  没给「什么值算几个字节」的对照表")
    L.append("  本包按整数 2 字节、实数 4 字节推算并标 inferred；字符串不推")
    L.append("")
    L.append("五、地址只能到字节 / 字 / 双字")
    L.append("  V100.0 是错的：数据块不是位表，位初值要在程序里自己置")
    L.append("  V 后面不写宽度（V100）按字节算")
    L.append("")
    L.append("六、ENTER 与 CTRL+ENTER")
    L.append("  ENTER：格式化该行（对齐地址列、数据和注释；大写 V 存储区地址）")
    L.append("  CTRL+ENTER：把地址自动增到下一个可用地址")
    L.append("  大小写不用管，编辑器会统一成大写 V")
    L.append("")
    L.append("七、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("八、判定先后")
    L.append("  先按行拆（注释 → 分隔符 → 地址 / 值），再判 DB1 → DB2 → DB3 → DB4 → "
             "DB6 → DB5 → DB7")
    L.append("  DB0 一旦命中，这一行不再往下判。只有 DB7 是 WARN。")
    L.append("")
    L.append("九、输入什么")
    L.append("  直接把数据块编辑器里的那几行贴进一个文本文件，一行一个赋值，原样保留行首空格")
    L.append("  空行与纯注释行会跳过；行首留了空格的行按隐式行处理")
    L.append("  例：")
    L.append("    VW0 100 // 一号罐液位")
    L.append("    VW2 200")
    L.append("     300")
    L.append("    VD10 3.5 // 温度")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("数据块写错的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先看第一个赋值行有没有地址")
    L.append("  第一行必须是显式地址，这是官方四条规则里的第一条。")
    L.append("  能排除：整份数据块地址错位这一类。")
    L.append("")
    L.append("二、再看隐式行前面有没有留空格")
    L.append("  顶格的数字会被当成地址，报的错是「地址非法」而不是「值非法」。")
    L.append("  能排除：明明写的是值、却报地址非法这一类。")
    L.append("")
    L.append("三、看地址在不在 V 区、有没有写位")
    L.append("  数据块只给 V 区赋值，而且只到字节 / 字 / 双字。")
    L.append("  能排除：把 M 区、定时器编号、位地址写进数据块这一类。")
    L.append("")
    L.append("四、看值是不是常数、有没有超范围")
    L.append("  数据块里只能写常数；宽度装不下就会截断或报错。")
    L.append("  能排除：写了 VW200 当值、VB 里塞 300 这一类。")
    L.append("")
    L.append("五、最后看推进出来的地址有没有撞车")
    L.append("  隐式推进是按值的大小算的，算完要和后面的显式地址对一遍。")
    L.append("  能排除：两行写到同一段地址、后者把前者盖掉这一类。")
    L.append("")
    L.append("顺序为什么不能反：前两步定「这一行到底是地址还是值」，第三步定「地址合不合法」，")
    L.append("第四步才轮到值本身，第五步要等前面都成立才有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO = """ 100 // DB1：第一个赋值行没有显式地址
VW10 100 // 干净
VW12 200 // 干净
 300 // 干净：隐式，接在 VW12 后面
VW20 400 // 干净
VD30 3.5 // 干净
 4.5 // 干净：隐式实数
VB100 255 // 干净：字节上限
 1 // 干净：隐式，落在 V101
VW200 -32768 // 干净：有符号下限
VD300 2147483647 // 干净：双字上限
300 // DB2：顶格纯数字，被当成地址
MW500 5 // DB3：不在 V 区
T37 100 // DB3：定时器编号
Q0.0 1 // DB3：输出位
V100.0 1 // DB4：写了位
VB600 300 // DB5：字节装不下 300
VW602 70000 // DB5：字装不下 70000
VW604 -40000 // DB5：小于 -32768
VD606 5000000000 // DB5：超过 4294967295
VW608 VW200 // DB6：值不是常数
VW610 1+2 // DB6：值是表达式
VW612 5 // 干净
 6 // 干净：落在 V614
VW614 7 // DB7：与上一行隐式推进的地址重叠
VW700 5 ; 一号罐 // DB9：注释写法不是 //
VW702，5 // DB8：全角逗号
VW704|5 // DB8：竖线
VW706 5、6 // DB8：顿号
VW800 5 REM 注释 // DB9：用了 REM
VW900 5 // 干净
Tank_Level 5 // 判不了：符号名，不查符号表
 7 // 判不了：上一行是符号名，推不下去
VW902 "ABC" // 判不了：字符串占几个字节官方没给
VW904 5 // 干净
Level2 5 // 判不了：符号名
VW906 5 // 干净
VW908 "XY" // 判不了：字符串
 5 // 判不了：上一行是字符串，占几个字节不知道
VW910 5 // 干净：显式地址不受影响
VW950 // DB0：只有地址没有值
VW952 "AB // DB0：引号不闭合
VW954 5 // 干净
"""


def _demo_text() -> str:
    return _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="数据块的写法与地址推进核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="数据块不是独立 DB、四条硬规则、推进、十条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本数据块文本")

    p_chk = sub.add_parser("check", help="核对一份数据块文本")
    p_chk.add_argument("txt", help="文本文件路径（数据块编辑器里贴出来的那几行）")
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

    path = Path(a.txt)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    data = path.read_bytes()
    if not data:
        print("文件里没有内容")
        return 3
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        print("文本读不出编码（试过 utf-8 与 gbk）")
        return 3
    if not text.strip():
        print("文件里只有空行")
        return 3

    findings, blind, alloc = check(text)
    if a.json:
        e, i, blank = _counts(text)
        print(json.dumps({
            "explicit": e,
            "implicit": i,
            "blank": blank,
            "alloc": alloc,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, alloc, text))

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
