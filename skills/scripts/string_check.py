#!/usr/bin/env python3
"""字符串指令核对（S7-200 SMART，离线只读）

判什么
------
一张「字符串指令调用表」自相矛盾吗：字符串变量有没有留够字节、常量超没超
126 字节、`STR_CPY` 的目标装不装得下源、`STR_CAT` 拼完会不会溢出、
`SSTR_CPY` 的 `INDX + N - 1` 有没有超出源串、`STR_FIND` / `CHR_FIND` 的
起始位置在不在 1~长度 范围内、两个字符串变量的地址窗口有没有叠、
转换指令两边的地址宽度对不对、常量里有没有会让转换静默截断的字符。

不判什么
--------
不读工程文件、不连设备、不监控程序；字符串变量的实际内容看不见，
只按你填的「源长度」「现有长度」算；V 区总量归 `vspace_check.py`。

四个子命令
----------
    python string_check.py map
    python string_check.py size --text "ABC中文"
    python string_check.py size --bytes 20
    python string_check.py demo > 字符串表.csv
    python string_check.py check 字符串表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    程序, 指令, IN, IN1, IN2, OUT, INDX, N, 分配, 源长度, 现有长度, 起始位置, 说明

「分配」填的是**本行 OUT 那个字符串变量**一共分到多少字节（含首字节），
在符号表或数据块里能看到总长。OUT 不是字符串的行（`STR_LEN` / `STR_FIND` /
`CHR_FIND`）留空。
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
# official：《字符串指令》页 2025-10-21 版原文
STR_MAX_CHARS = 254          # 「字符串长度为 0 至 254 个字符」
STR_MAX_BYTES = 255          # 「最长为 255 个字节，其中第一个字符为长度字节」
CONST_MAX_BYTES = 126        # 「常数字符串……最长为 126 个字节」
LEN_BYTE = 1                 # 首字节存长度

# inferred：官方只说「中文字符并非由单字节表示」，没给编码
CJK_BYTES = 2

# 六条字符串指令（助记符取自官方例程 String.smart 的内嵌帮助，标 observed）
SIX = ("STR_LEN", "STR_CPY", "SSTR_CPY", "STR_CAT", "STR_FIND", "CHR_FIND")
CONV = ("I_S", "DI_S", "R_S", "S_I", "S_DI", "S_R")

ZH = {
    "STR_LEN": "字符串长度",
    "STR_CPY": "复制字符串",
    "SSTR_CPY": "复制子字符串",
    "STR_CAT": "字符串连接",
    "STR_FIND": "查找字符串",
    "CHR_FIND": "查找字符",
    "I_S": "整数→字符串",
    "DI_S": "双整→字符串",
    "R_S": "实数→字符串",
    "S_I": "字符串→整数",
    "S_DI": "字符串→双整",
    "S_R": "字符串→实数",
}

INSTR_ALIAS = {
    "STR_LEN": "STR_LEN", "STRLEN": "STR_LEN",
    "字符串长度": "STR_LEN", "字符串长度指令": "STR_LEN",
    "STR_CPY": "STR_CPY", "STRCPY": "STR_CPY",
    "复制字符串": "STR_CPY", "字符串复制": "STR_CPY",
    "从字符串赋值字符串": "STR_CPY",
    "SSTR_CPY": "SSTR_CPY", "SSTRCPY": "SSTR_CPY",
    "复制子字符串": "SSTR_CPY", "子字符串复制": "SSTR_CPY",
    "从字符串复制子字符串": "SSTR_CPY",
    "STR_CAT": "STR_CAT", "STRCAT": "STR_CAT",
    "字符串连接": "STR_CAT", "连接字符串": "STR_CAT",
    "STR_FIND": "STR_FIND", "STRFIND": "STR_FIND",
    "在字符串中查找字符串": "STR_FIND", "查找字符串": "STR_FIND",
    "CHR_FIND": "CHR_FIND", "CHRFIND": "CHR_FIND",
    "在字符串中查找第一个字符": "CHR_FIND", "查找字符": "CHR_FIND",
    "I_S": "I_S", "DI_S": "DI_S", "R_S": "R_S",
    "S_I": "S_I", "S_DI": "S_DI", "S_R": "S_R",
}

# 每行里哪些字段装的是「字符串变量」（要求 V 区字节地址）
STR_FIELDS = {
    "STR_LEN": ("in_",),
    "STR_CPY": ("in_", "out"),
    "SSTR_CPY": ("in_", "out"),
    "STR_CAT": ("in_", "out"),
    "STR_FIND": ("in1", "in2"),
    "CHR_FIND": ("in1", "in2"),
}

# 转换指令：数值那一侧的管脚与它要求的宽度
CONV_NUM = {
    "I_S": ("in_", "W"),
    "DI_S": ("in_", "D"),
    "R_S": ("in_", "D"),
    "S_I": ("out", "W"),
    "S_DI": ("out", "D"),
    "S_R": ("out", "D"),
}

CHECK_CODES = tuple(f"STR{i}" for i in range(15))

CODE_TITLE = {
    "STR0": "指令名认不出或程序名为空",
    "STR1": "字符串地址不合法",
    "STR2": "分配字节数超出 255 上限",
    "STR3": "复制目标装不下源字符串",
    "STR4": "连接后超出目标容量或 254 字符",
    "STR5": "子串范围超出源字符串字节长度",
    "STR6": "起始位置不在 1~长度范围内",
    "STR7": "两个字符串变量地址窗口重叠",
    "STR8": "查找指令的 OUT 填了常量",
    "STR9": "转换指令的地址宽度不匹配",
    "STR10": "常数字符串超过 126 字节",
    "STR11": "常数字符串双引号不成对",
    "STR12": "转换源中间含非数字字符（静默截断）",
    "STR13": "转换源是指数形式（不设 SM1.1）",
    "STR14": "转换源首字符即无效（会设 SM1.1）",
}

SEVERITY = {
    "STR0": "ERROR", "STR1": "ERROR", "STR2": "ERROR", "STR3": "ERROR",
    "STR4": "ERROR", "STR5": "ERROR", "STR6": "ERROR", "STR7": "WARN",
    "STR8": "ERROR", "STR9": "ERROR", "STR10": "ERROR", "STR11": "WARN",
    "STR12": "WARN", "STR13": "WARN", "STR14": "INFO",
}

BOUNDARY = [
    "只核对表里的指令与地址，不读工程文件、不连设备、不监控程序",
    "字符串变量的实际内容在表里看不到，长度一律按你填的「源长度」「现有长度」算",
    f"中文字符按 {CJK_BYTES} 个字节计是 inferred——官方只说「并非由单字节表示」，没给编码",
    "字符串变量占用 V 区的总账在 vspace_check.py 里判，本工具只判单个变量与指令参数",
    "CHR_FIND 的 IN1 与 IN2 谁是字符集，官方两处文字表述相反，本工具不据此判",
    "转换指令实际算出多少要真机或仿真，本工具只判会不会静默截断",
    "未找到时 OUT 写 0 是官方描述的行为，不是故障",
    f"STR_LEN 返回字节数，含中文时它不等于字符数——官方明写，不是缺陷",
    "SSTR_CPY 按字节切，切中文会切出半个字符——官方也明写「可能出现非预期的结果」",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "pou": ("pou", "程序", "程序名", "块名", "名称", "name"),
    "instr": ("instr", "指令", "指令名", "助记符", "指令名称"),
    "in_": ("in", "in_", "源", "源串", "输入", "in0"),
    "in1": ("in1", "串1", "字符串1", "被搜索串", "目标串"),
    "in2": ("in2", "串2", "字符串2", "查找串", "字符集"),
    "out": ("out", "输出", "目标", "目的", "out1"),
    "indx": ("indx", "索引", "起始索引", "下标"),
    "n": ("n", "长度", "字符数", "复制长度", "个数"),
    "alloc": ("alloc", "分配", "分配长度", "分配字节", "变量长度", "总长"),
    "srclen": ("srclen", "源长度", "源串长度", "实际长度"),
    "curlen": ("curlen", "现有长度", "当前长度", "已有长度"),
    "start": ("start", "起始位置", "初值", "out初值"),
    "note": ("note", "说明", "备注", "note1"),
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


_AREAS = ("SM", "AI", "AQ", "HC", "AC", "V", "I", "Q", "M", "S", "L", "T", "C")


def parse_addr(v) -> dict | None:
    """VB100 / VW100 / VD100 / MW10 / I0.0 / V100 -> {area,width,addr}"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(SM|AI|AQ|HC|AC|V|I|Q|M|S|L|T|C)([BWD])?(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    area, width, num = m.group(1), m.group(2), m.group(3)
    try:
        addr = int(float(num))
    except ValueError:
        return None
    return {"area": area, "width": width, "addr": addr}


def parse_const(v) -> str | None:
    """带成对双引号的常数字符串 -> 内容；否则 None。"""
    s = _s(v)
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    return None


def const_broken(v) -> bool:
    """像常量但双引号不成对。"""
    s = _s(v)
    return bool(s) and (s[0] == '"' or s[-1] == '"') and parse_const(s) is None


def text_bytes(t: str) -> int:
    return sum(CJK_BYTES if ord(ch) > 127 else 1 for ch in t)


def parse_instr(v) -> str | None:
    s = _s(v).upper().replace(" ", "").replace("-", "_")
    if not s:
        return None
    if s in INSTR_ALIAS:
        return INSTR_ALIAS[s]
    # 中文长名做子串匹配，长的优先，避免「字符串复制」抢「从字符串复制子字符串」
    for k in sorted((k for k in INSTR_ALIAS if not k.isascii()), key=len, reverse=True):
        if k in _s(v):
            return INSTR_ALIAS[k]
    for k in sorted((k for k in INSTR_ALIAS if k.isascii()), key=len, reverse=True):
        if s == k:
            return INSTR_ALIAS[k]
    return None


def is_string_addr(a: dict | None) -> bool:
    if not a:
        return False
    return a["area"] == "V" and a["width"] in (None, "B")


def looks_like_addr(v: str) -> bool:
    """地址一定含数字；纯字母串按常数字符串看待。"""
    return bool(re.match(r"^[A-Za-z]{1,2}[BWD]?\d", _s(v)))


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
    if "instr" not in mapping.values():
        return [], ("表头里至少要有「指令」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "pou": _s(g.get("pou")),
            "instr": parse_instr(g.get("instr")),
            "instr_raw": _s(g.get("instr")),
            "in_": _s(g.get("in_")),
            "in1": _s(g.get("in1")),
            "in2": _s(g.get("in2")),
            "out": _s(g.get("out")),
            "indx": parse_int(g.get("indx")),
            "indx_raw": _s(g.get("indx")),
            "n": parse_int(g.get("n")),
            "n_raw": _s(g.get("n")),
            "alloc": parse_int(g.get("alloc")),
            "alloc_raw": _s(g.get("alloc")),
            "srclen": parse_int(g.get("srclen")),
            "srclen_raw": _s(g.get("srclen")),
            "curlen": parse_int(g.get("curlen")),
            "curlen_raw": _s(g.get("curlen")),
            "start": parse_int(g.get("start")),
            "start_raw": _s(g.get("start")),
            "note": _s(g.get("note")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


FIELD_ZH = {"in_": "IN", "in1": "IN1", "in2": "IN2", "out": "OUT"}


def _label(r: dict) -> str:
    return r["pou"] or f"第 {r['line']} 行"


def _clip(s: str, n: int = 24) -> str:
    return s if len(s) <= n else s[:n] + "…"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _src_len(r: dict, field: str) -> int | None:
    """某个字符串字段的字节长度：常量按字符算，地址按「源长度」列算。"""
    val = r.get(field) or ""
    c = parse_const(val)
    if c is not None:
        return text_bytes(c)
    return r["srclen"]


# ---------------------------------------------------------------- 检查
def check(rows: list[dict]) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- STR0：认不出的东西 -------------------------------------------- #
    for r in rows:
        w = _label(r)
        if not r["pou"]:
            _add(findings, "STR0", f"第 {r['line']} 行",
                 "程序名是空的——表里每行都要有一个 POU 名")
        if r["instr"] is None:
            _add(findings, "STR0", w,
                 f"认不出指令「{r['instr_raw']}」——六条字符串指令是 "
                 f"{' / '.join(SIX)}，六条转换是 {' / '.join(CONV)}")

    # ---- STR1：字符串地址 ---------------------------------------------- #
    for r in rows:
        ins = r["instr"]
        if ins is None:
            continue
        w = _label(r)
        for f in STR_FIELDS.get(ins, ()):
            val = r.get(f) or ""
            if not val:
                continue
            if const_broken(val):
                continue  # 交给 STR11
            if parse_const(val) is not None:
                if f == "out":
                    _add(findings, "STR1", w,
                         "OUT 是目标地址，不能填常数字符串——"
                         f"填的是「{val}」")
                continue
            a = parse_addr(val)
            if a is None:
                if looks_like_addr(val):
                    _add(findings, "STR1", w, f"认不出这个地址：「{val}」")
                elif f == "out":
                    _add(findings, "STR1", w,
                         f"OUT 必须是地址，不能填常数字符串：「{val}」")
                else:
                    _add(findings, "STR11", w,
                         f"常数字符串必须用双引号起始和结束：「{val}」"
                         f"（CSV 里要写成 \"\"\"{val}\"\"\"）")
                continue
            if not is_string_addr(a):
                _add(findings, "STR1", w,
                     f"{FIELD_ZH[f]} 是字符串变量，必须是 V 区字节地址（VB），"
                     f"填的是「{val}」")
        # 非字符串那侧的 OUT：STR_LEN 的长度、两条查找的位置
        if ins in ("STR_LEN", "STR_FIND", "CHR_FIND") and r["out"]:
            val = r["out"]
            if parse_const(val) is not None:
                if ins != "STR_LEN":
                    _add(findings, "STR8", w,
                         "查找指令的 OUT 既是结果又是起始位置（调用前要先把起始"
                         f"位置写进 OUT），不能填常量「{parse_const(val)}」")
                else:
                    _add(findings, "STR1", w,
                         f"STR_LEN 的 OUT 是长度存放地址，不能填常量「{val}」")
            else:
                a = parse_addr(val)
                if a is None:
                    _add(findings, "STR1", w, f"认不出这个地址：「{val}」")
                elif a["area"] != "V":
                    _add(findings, "STR1", w,
                         f"OUT 要在 V 区，填的是「{val}」")

    # ---- STR9：转换指令的数值侧宽度 ------------------------------------ #
    for r in rows:
        ins = r["instr"]
        if ins not in CONV_NUM:
            continue
        w = _label(r)
        f, need = CONV_NUM[ins]
        val = r.get(f) or ""
        if not val:
            continue
        if parse_const(val) is not None or const_broken(val):
            continue
        a = parse_addr(val)
        if a is None:
            _add(findings, "STR9", w, f"认不出这个地址：「{val}」")
            continue
        got = a["width"]
        if got != need:
            _add(findings, "STR9", w,
                 f"{ins} 的 {FIELD_ZH[f]} 要用{'字' if need == 'W' else '双字'}地址"
                 f"（{'VW' if need == 'W' else 'VD'}），填的是「{val}」")
        # 转换指令的字符串那一侧
        sf = "out" if ins in ("I_S", "DI_S", "R_S") else "in_"
        sv = r.get(sf) or ""
        if sv and parse_const(sv) is None and not const_broken(sv):
            sa = parse_addr(sv)
            if sa is not None and not is_string_addr(sa):
                _add(findings, "STR1", w,
                     f"{FIELD_ZH[sf]} 是字符串变量，必须是 VB 地址，填的是「{sv}」")

    # ---- STR2：分配字节数 ---------------------------------------------- #
    for r in rows:
        if r["alloc"] is None:
            continue
        w = _label(r)
        if r["alloc"] > STR_MAX_BYTES:
            _add(findings, "STR2", w,
                 f"分配了 {r['alloc']} 字节，官方上限是 {STR_MAX_BYTES} 字节"
                 f"（{STR_MAX_CHARS} 个字符加 1 个长度字节）")
        elif r["alloc"] < 1 + 1:
            _add(findings, "STR2", w,
                 f"只分配了 {r['alloc']} 字节，连长度字节加 1 个字符都放不下")

    # ---- STR3：STR_CPY 装不装得下 -------------------------------------- #
    for r in rows:
        if r["instr"] != "STR_CPY":
            continue
        need = _src_len(r, "in_")
        cap = None if r["alloc"] is None else r["alloc"] - LEN_BYTE
        if need is None or cap is None:
            continue
        if need > cap:
            _add(findings, "STR3", _label(r),
                 f"源串 {need} 字节，目标只留了 {cap} 字节——"
                 f"复制会被截断，OUT 分配至少要 {need + LEN_BYTE} 字节")

    # ---- STR4：STR_CAT 拼完多长 ---------------------------------------- #
    for r in rows:
        if r["instr"] != "STR_CAT":
            continue
        add = _src_len(r, "in_")
        cur = r["curlen"]
        if add is None:
            continue
        if cur is None:
            continue
        need = cur + add
        if need > STR_MAX_CHARS:
            _add(findings, "STR4", _label(r),
                 f"现有 {cur} 字符再加 {add} 字符 = {need}，超过 {STR_MAX_CHARS} "
                 f"字符上限（长度字节只有 1 个，装不下）")
            continue
        cap = None if r["alloc"] is None else r["alloc"] - LEN_BYTE
        if cap is not None and need > cap:
            _add(findings, "STR4", _label(r),
                 f"现有 {cur} 字符再加 {add} 字符 = {need}，目标只留了 {cap} 字节")

    # ---- STR5：SSTR_CPY 的 INDX + N - 1 -------------------------------- #
    for r in rows:
        if r["instr"] != "SSTR_CPY":
            continue
        indx, n = r["indx"], r["n"]
        if indx is None or n is None:
            continue
        if n < 1:
            _add(findings, "STR5", _label(r), f"N 是复制长度，必须 ≥ 1，填的是 {n}")
            continue
        if indx < 1:
            _add(findings, "STR6", _label(r),
                 f"INDX 是索引，从 1 起算（不含首字节），填的是 {indx}")
            continue
        sl = r["srclen"]
        if sl is None:
            continue
        end = indx + n - 1
        if end > sl:
            _add(findings, "STR5", _label(r),
                 f"INDX {indx} 起取 {n} 个字符，取到第 {end} 个，"
                 f"源串只有 {sl} 字节——越界")

    # ---- STR6：查找指令的起始位置 -------------------------------------- #
    for r in rows:
        if r["instr"] not in ("STR_FIND", "CHR_FIND"):
            continue
        st = r["start"]
        if st is None:
            continue
        if st < 1:
            _add(findings, "STR6", _label(r),
                 f"起始位置必须在 1 至 IN1 字符串长度范围内，填的是 {st}"
                 f"（0 是「没找到」的返回值，不是合法起点）")
            continue
        sl = r["srclen"]
        if sl is not None and st > sl:
            _add(findings, "STR6", _label(r),
                 f"起始位置填了 {st}，而 IN1 只有 {sl} 字节——"
                 f"官方要求 1 至 IN1 长度范围内")

    # ---- STR7：两个字符串变量窗口重叠 ---------------------------------- #
    wins = [(r["line"], _label(r), parse_addr(r["out"])["addr"], r["alloc"])
            for r in rows
            if r["out"] and r["alloc"] is not None and is_string_addr(parse_addr(r["out"]))]
    seen: set[tuple] = set()
    for i in range(len(wins)):
        for j in range(i + 1, len(wins)):
            l1, w1, a1, n1 = wins[i]
            l2, w2, a2, n2 = wins[j]
            if a1 == a2:
                continue
            if a1 < a2 + n2 and a2 < a1 + n1:
                key = (min(a1, a2), max(a1, a2))
                if key in seen:
                    continue
                seen.add(key)
                _add(findings, "STR7", w1,
                     f"第 {l1} 行的 VB{a1}（{n1} 字节，VB{a1}~VB{a1 + n1 - 1}）"
                     f"与第 {l2} 行的 VB{a2}（{n2} 字节，VB{a2}~VB{a2 + n2 - 1}）"
                     f"重叠——两个字符串变量不能共用地址")

    # ---- STR10 / 11：常数字符串 ---------------------------------------- #
    for r in rows:
        for f in ("in_", "in1", "in2", "out"):
            val = r.get(f) or ""
            if not val:
                continue
            if const_broken(val):
                _add(findings, "STR11", _label(r),
                     f"{FIELD_ZH[f]} 的常数字符串双引号不成对：「{val}」——"
                     f"必须用双引号起始和结束")
                continue
            c = parse_const(val)
            if c is None:
                continue
            nb = text_bytes(c)
            if nb > CONST_MAX_BYTES:
                _add(findings, "STR10", _label(r),
                     f"常数字符串 {nb} 字节，官方上限 {CONST_MAX_BYTES} 字节")

    # ---- STR12 / 13 / 14：转换源的字符 -------------------------------- #
    for r in rows:
        ins = r["instr"]
        if ins not in ("S_I", "S_DI", "S_R"):
            continue
        val = r["in_"] or ""
        c = parse_const(val)
        if c is None:
            continue
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?[Ee][+-]?\d+", c):
            _add(findings, "STR13", _label(r),
                 f"「{c}」是指数形式——官方明写「无法识别科学计数法或指数形式，"
                 f"但不会设置溢出错误 SM1.1」，转换会停在 E 之前，且没人报警")
            continue
        if not c:
            continue
        if c[0] not in "0123456789+-.":
            _add(findings, "STR14", _label(r),
                 f"「{c}」首字符就是无效字符——官方明写这种情况会设置溢出错误 "
                 f"SM1.1（不是返回 0 就算了）")
            continue
        bad = [ch for ch in c[1:] if ch not in "0123456789+-. "]
        if bad:
            _add(findings, "STR12", _label(r),
                 f"「{c}」中间含非数字字符「{bad[0]}」——官方明写「当发现第一个"
                 f"无效字符时，转换终止」，会静默截断且不设 SM1.1")

    # ---- 盲区 ---------------------------------------------------------- #
    if any(r["alloc"] is None for r in rows
           if r["instr"] in ("STR_CPY", "SSTR_CPY", "STR_CAT")):
        blind.append("表里没给「分配」字节数——空间够不够那几条整条跳过")
    if any(r["srclen"] is None and parse_const(r["in_"] or "") is None
           and not const_broken(r["in_"] or "")
           for r in rows if r["instr"] in ("STR_CPY", "STR_CAT", "SSTR_CPY")):
        blind.append("源是地址而不是常量、又没给「源长度」——复制与拼接算不出长度")
    if any(r["curlen"] is None for r in rows if r["instr"] == "STR_CAT"):
        blind.append("STR_CAT 没给「现有长度」——拼完多长算不出来")
    if any(r["indx"] is None for r in rows if r["instr"] == "SSTR_CPY"):
        blind.append("SSTR_CPY 没给 INDX——起点与越界那一条跳过")
    if any(r["start"] is None for r in rows if r["instr"] in ("STR_FIND", "CHR_FIND")):
        blind.append("查找指令没给「起始位置」——起点范围那一条跳过")
    if any(parse_const(r["in_"] or "") is None for r in rows
           if r["instr"] in ("S_I", "S_DI", "S_R")):
        blind.append("转换的源是地址而不是常量——它里面到底是不是数字看不见")

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["code"], f["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"字符串指令核对 —— {len(rows)} 行", "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        tail = _pad(ZH.get(r["instr"] or "", r["instr_raw"] or "?"), 14)
        for f in ("in_", "in1", "in2", "out"):
            v = r.get(f) or ""
            if v:
                tail += f" {FIELD_ZH[f]}={_clip(v)}"
        if r["alloc"] is not None:
            tail += f" 分配={r['alloc']}B"
        lines.append(f"  {_pad(_label(r), 16)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>5}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 16)}{f['text']}")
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


def render_size(text: str | None, nbytes: int | None) -> str:
    L = ["字符串变量占用", "=" * 56, ""]
    if text is None and nbytes is None:
        L.append("  给一个 --text \"ABC中文\" 或 --bytes 20")
        return "\n".join(L)

    if text is not None:
        nb = text_bytes(text)
        L.append(f"  内容        「{text}」")
        L.append(f"  字符数      {len(text)}")
        L.append(f"  字节数      {nb}")
        L.append(f"  变量占用    {nb + LEN_BYTE} 字节（{LEN_BYTE} 个长度字节 + {nb} 个字节的字符）")
        if nb > STR_MAX_CHARS:
            L.append(f"  → 超了：变量最多 {STR_MAX_CHARS} 个字符 / {STR_MAX_BYTES} 字节")
        else:
            L.append(f"  → 还能加 {STR_MAX_CHARS - nb} 个字符")
        if nb > CONST_MAX_BYTES:
            L.append(f"  → 作为常数字符串超了：常量上限 {CONST_MAX_BYTES} 字节，"
                     f"这种长度只能放进数据块或 V 区变量")
        else:
            L.append(f"  → 作为常数字符串可以（上限 {CONST_MAX_BYTES} 字节，"
                     f"余 {CONST_MAX_BYTES - nb}）")
    else:
        assert nbytes is not None
        L.append(f"  分配        {nbytes} 字节")
        L.append(f"  可放字符    {max(0, nbytes - LEN_BYTE)} 个（全部按 ASCII 单字节算）")
        if nbytes > STR_MAX_BYTES:
            L.append(f"  → 超了：变量最多 {STR_MAX_BYTES} 字节")
        if nbytes < 1 + 1:
            L.append("  → 太小：连长度字节加 1 个字符都放不下")

    L.append("")
    L.append(f"  中文字符按 {CJK_BYTES} 字节计是 inferred——官方只说「中文字符并非由"
             "单字节表示」，没给编码；")
    L.append("  STR_LEN 返回的是字节数，所以含中文时它不等于字符数（官方明写）。")
    return "\n".join(L)


def render_map() -> str:
    L = ["字符串指令速查（S7-200 SMART，官方页 2025-10-21 + 官方例程内嵌帮助）",
         "=" * 56, ""]
    L.append("字符串怎么存：")
    L.append(f"  · 一串字符，每个字符一个字节")
    L.append(f"  · 变量：长度 0~{STR_MAX_CHARS} 个字符，最长 {STR_MAX_BYTES} 个字节，"
             f"第 1 个字节是长度字节")
    L.append(f"  · 常量：最长 {CONST_MAX_BYTES} 个字节，必须双引号起止，如 \"ABCD\"")
    L.append(f"  · 所以 VB100 放一个 10 字符的串，占 VB100~VB110，"
             f"字符从 VB101 开始")
    L.append("")

    L.append("六条字符串指令（助记符 observed：取自官方例程内嵌帮助）：")
    L.append(f"  {_pad('指令', 12)}{_pad('中文名', 16)}管脚")
    L.append(f"  {_pad('STR_LEN', 12)}{_pad('字符串长度', 16)}"
             f"IN 串 → OUT 长度（字节数，不是字符数）")
    L.append(f"  {_pad('STR_CPY', 12)}{_pad('复制字符串', 16)}IN 串 → OUT 新串")
    L.append(f"  {_pad('SSTR_CPY', 12)}{_pad('复制子字符串', 16)}"
             f"IN 串 + INDX + N → OUT 新串（按字节切）")
    L.append(f"  {_pad('STR_CAT', 12)}{_pad('字符串连接', 16)}IN 串追加到 OUT 串末尾")
    L.append(f"  {_pad('STR_FIND', 12)}{_pad('查找字符串', 16)}"
             f"IN1 里找 IN2，OUT 初值=起点，结果写回 OUT")
    L.append(f"  {_pad('CHR_FIND', 12)}{_pad('查找字符', 16)}"
             f"IN1 里找 IN2 字符集里的任意一个")
    L.append("")

    L.append("六条转换指令：")
    L.append("  数值 → 串：I_S（整数）DI_S（双整）R_S（实数）")
    L.append("  串 → 数值：S_I（整数）S_DI（双整）S_R（实数）")
    L.append("")

    L.append("四个易判反的点：")
    L.append("  · STR_LEN 返回字节数，含中文时不等于字符数（官方明写）")
    L.append("  · SSTR_CPY 的 INDX 与 N 作用对象是字节不是字符，切中文会切出半个字")
    L.append("  · 指数形式不设 SM1.1：\"1.234E6\" 转成 1.234，没人报警")
    L.append("  · 首字符就无效会设 SM1.1：\"A123\" 不是「转出 0」而是报警")
    L.append("")
    L.append("两条查找指令的起点：OUT 的初始值就是起始位置，必须落在 1~IN1 长度内；")
    L.append("没找到时 OUT 写 0，所以 0 是返回值、不是合法起点。")
    L.append("")
    L.append("CHR_FIND 的 IN1/IN2 谁是字符集，官方两处文字表述相反（网页版说在 IN1 里")
    L.append("搜 IN2 的字符集，软件内嵌帮助说在 IN2 里搜 IN1 的字符集），本工具不据此判。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["程序", "指令", "IN", "IN1", "IN2", "OUT", "INDX", "N",
              "分配", "源长度", "现有长度", "起始位置", "说明"]
_LONG = "A" * 127

_DEMO_ROWS = [
    ["主程序", "STR_XYZ", "VB100", "", "", "VB300", "", "", "", "", "", "",
     "STR0 认不出的指令"],
    ["主程序", "STR_CPY", "VB100", "", "", "MW10", "", "", "", "5", "", "",
     "STR1 目标不是 V 区"],
    ["主程序", "STR_CPY", "VB100", "", "", "VB400", "", "", "300", "5", "", "",
     "STR2 分配超 255"],
    ["主程序", "STR_CPY", "VB100", "", "", "VB300", "", "", "10", "20", "", "",
     "STR3 目标装不下"],
    ["主程序", "STR_CAT", "VB100", "", "", "VB300", "", "", "20", "10", "15", "",
     "STR4 拼接溢出"],
    ["主程序", "SSTR_CPY", "VB100", "", "", "VB300", "8", "10", "", "12", "", "",
     "STR5 子串越界"],
    ["主程序", "STR_FIND", "", "VB100", "VB120", "VW200", "", "", "", "10", "", "0",
     "STR6 起点填 0"],
    ["主程序", "STR_CPY", "VB100", "", "", "VB300", "", "", "20", "5", "", "",
     "STR7 与下一行窗口重叠"],
    ["子程序", "STR_CPY", "VB200", "", "", "VB310", "", "", "20", "5", "", "",
     "STR7 窗口压到上一行"],
    ["主程序", "CHR_FIND", "", "VB100", "VB120", '"5"', "", "", "", "10", "", "",
     "STR8 OUT 填了常量"],
    ["主程序", "I_S", "VD100", "", "", "VB300", "", "", "", "", "", "",
     "STR9 整数要 VW 不是 VD"],
    ["主程序", "STR_CPY", f'"{_LONG}"', "", "", "VB300", "", "", "200", "", "", "",
     "STR10 常量超 126 字节"],
    ["主程序", "STR_CPY", '"ABCD', "", "", "VB300", "", "", "20", "", "", "",
     "STR11 引号不成对"],
    ["主程序", "S_I", '"123A456"', "", "", "VW200", "", "", "", "", "", "",
     "STR12 中间含字母"],
    ["主程序", "S_R", '"1.234E6"', "", "", "VD200", "", "", "", "", "", "",
     "STR13 指数形式"],
    ["主程序", "S_I", '"A123"', "", "", "VW200", "", "", "", "", "", "",
     "STR14 首字符无效"],
]


def _csv() -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(_DEMO_COLS)
    for r in _DEMO_ROWS:
        wr.writerow(r)
    return buf.getvalue()


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="字符串指令核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例字符串表 CSV")
    sub.add_parser("map", help="打印字符串定义、六条指令与四个易判反点")

    sz = sub.add_parser("size", help="算一个字符串变量占多少字节")
    sz.add_argument("--text", default=None, help='字符串内容，如 "ABC中文"')
    sz.add_argument("--bytes", type=int, default=None, help="只给分配字节数，反算能放几个字符")

    k = sub.add_parser("check", help="核对字符串表 CSV")
    k.add_argument("path", help="字符串表 CSV")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "size":
        print(render_size(args.text, args.bytes))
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
