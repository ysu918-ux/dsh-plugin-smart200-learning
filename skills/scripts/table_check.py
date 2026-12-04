#!/usr/bin/env python3
"""表格指令核对（S7-200 SMART，离线只读）

判什么
------
一张「表格指令调用表」自相矛盾吗：表格最大条目数有没有超 100、
`ATT` 会不会在表满时硬填、`FIFO` / `LIFO` 会不会从空表里读、
表格读写有没有用沿触发、`FND` 的 `INDX` 起点在不在 0~当前条目-1 范围内、
`FILL` 的 `N` 在不在 1~255、`FILL` 有没有把最大条目数一起清掉、
数据与索引参数能不能写回。

不判什么
--------
不读工程文件、不连设备、不监控程序；表格里的实际内容和运行时的条目数
看不到，一律按你填的「最大条目」「当前条目」算；V 区总账归 `vspace_check.py`。

四个子命令
----------
    python table_check.py map
    python table_check.py layout --tbl VW0 --entries 20
    python table_check.py demo > 表格表.csv
    python table_check.py check 表格表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    程序, 指令, TBL, DATA, PTN, INDX, N, 触发, 最大条目, 当前条目, 说明

「最大条目」「当前条目」填的是**静态值**——初始化时写进 TL / EC 的那两个数。
运行中 EC 会变，表里填的是你核对那一刻的值。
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
# official：《表格指令》页 2026-01-16 版原文
MAX_ENTRIES = 100            # 「一个表格最多有 100 个数据条目（不包含最大条目数和实际条目数）」
FILL_MIN, FILL_MAX = 1, 255  # 「N 的取值范围是 1 到 255」
HEAD_WORDS = 2               # 第一个字 TL、第二个字 EC
TL_MIN = 1                   # 最大条目数至少 1，否则 ATT 一进去就满

# 指令族
FILL, ATT, FND, FIFO, LIFO = "FILL", "ATT", "FND", "FIFO", "LIFO"

# 查表的四种比较（SMART 是四条独立指令，不是经典 S7-200 的 CMD 1~4）
FND_FORMS = ("FND=", "FND<>", "FND>", "FND<")

# 需要沿触发的（官方「所有的表格读取和写入指令都必须用上升沿或下降沿
# 指令触发激活」——FILL 是建表/初始化，不在这一句的范围内）
EDGE_REQUIRED = (ATT, FND, FIFO, LIFO)

INSTR_ALIAS = {
    "FILL": FILL, "FILL_N": FILL, "FILLN": FILL,
    "存储器填充": FILL, "内存填充": FILL, "填充": FILL,
    "ATT": ATT, "AD_T_TBL": ATT, "ADTTBL": ATT,
    "填表": ATT, "增加至表格": ATT, "添加到表格": ATT,
    "FIFO": FIFO, "先入先出": FIFO,
    "LIFO": LIFO, "后入先出": LIFO, "后进先出": LIFO,
}
for _f in FND_FORMS:
    INSTR_ALIAS[_f] = FND
INSTR_ALIAS.update({
    "FND": FND, "TBL_FIND": FND, "FINDTBL": FND,
    "查表": FND, "表格查找": FND,
})

ZH = {FILL: "存储器填充", ATT: "填表", FND: "查表", FIFO: "先入先出", LIFO: "后入先出"}

CHECK_CODES = tuple(f"TBL{i}" for i in range(12))

CODE_TITLE = {
    "TBL0": "指令名认不出或程序名为空",
    "TBL1": "表格地址不是 V 区字地址",
    "TBL2": "最大条目数超过 100",
    "TBL3": "最大条目数小于 1",
    "TBL4": "表已满还在填（会置 SM1.4）",
    "TBL5": "空表还在读（FIFO/LIFO）",
    "TBL6": "表格读写没用沿触发",
    "TBL7": "查表起点不在 0~当前条目-1 范围",
    "TBL8": "FILL 的 N 不在 1~255",
    "TBL9": "FILL 覆盖到最大条目数",
    "TBL10": "数据/索引参数不能写回",
    "TBL11": "数据/匹配值不是字",
}

SEVERITY = {
    "TBL0": "ERROR", "TBL1": "ERROR", "TBL2": "ERROR", "TBL3": "ERROR",
    "TBL4": "ERROR", "TBL5": "ERROR", "TBL6": "ERROR", "TBL7": "ERROR",
    "TBL8": "ERROR", "TBL9": "ERROR", "TBL10": "ERROR", "TBL11": "ERROR",
}

BOUNDARY = [
    "只核对表里的调用与静态值，不读工程文件、不连设备、不监控程序",
    "表格里的实际内容与运行时的条目数看不到，一律按你填的「最大条目」「当前条目」算",
    f"一个表格最多 {MAX_ENTRIES} 个数据条目，这是官方给的；TL 与 EC 两个头字不算在里面",
    f"FILL 的 N 上限 {FILL_MAX} 与表格 {MAX_ENTRIES} 条目是两个数，别混",
    "表满时置 SM1.4 是官方系统符号描述，那一位要在线看，离线只判「会不会满」",
    "表空时有没有对应的溢出位，官方这两处都没写，本包不判",
    "「查表指令的表格式与 ATT 不同、TBL 要高一个字」是 S7-200 经典版手册的说法，"
    "SMART 页没写，本包不据此判",
    "经典 S7-200 用 CMD 参数 1~4 区分四种比较，SMART 是四条独立指令，本包不接受 CMD",
    "表格窗口与 V 区其他变量的总账归 vspace_check.py，本工具只判单个表格",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "pou": ("pou", "程序", "程序名", "块名", "名称", "name"),
    "instr": ("instr", "指令", "指令名", "助记符", "指令名称"),
    "tbl": ("tbl", "表格", "表格地址", "表首址", "table"),
    "data": ("data", "数据", "数据地址", "数值", "写入值"),
    "ptn": ("ptn", "匹配值", "查找值", "pattern"),
    "indx": ("indx", "索引", "索引地址", "下标", "index"),
    "n": ("n", "个数", "填充个数", "长度"),
    "istart": ("istart", "indx初值", "索引初值", "起始索引", "起点"),
    "edge": ("edge", "触发", "触发方式", "沿", "调用条件"),
    "tl": ("tl", "最大条目", "最大条目数", "表长", "容量"),
    "ec": ("ec", "当前条目", "当前条目数", "实际条目", "已用"),
    "note": ("note", "说明", "备注"),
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


def parse_addr(v) -> dict | None:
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


def is_word_addr(a: dict | None) -> bool:
    """字地址：宽度 W，或没写宽度（VW 的简写 V100 也算字）。"""
    return bool(a) and a["width"] in (None, "W")


def parse_instr(v) -> tuple[str | None, str]:
    """返回 (指令族, 原样规范化后的名字)。"""
    raw = _s(v)
    s = raw.upper().replace(" ", "").replace("，", ",")
    if not s:
        return None, ""
    if s in INSTR_ALIAS:
        return INSTR_ALIAS[s], s
    for k in sorted((k for k in INSTR_ALIAS if not k.isascii()), key=len, reverse=True):
        if k in raw:
            return INSTR_ALIAS[k], raw
    # FND 后面跟比较符的写法：FND >= / FND = 之类
    m = re.fullmatch(r"FND\s*([=<>]+)", s)
    if m:
        return FND, s
    return None, raw


def parse_edge(v) -> str:
    """edge / always / none / unknown。"""
    s = _s(v).lower().replace(" ", "")
    if not s:
        return "none"
    if s in ("无条件", "无", "-", "none", "直接"):
        return "none"
    if "sm0.0" in s:
        return "always"
    for tok in ("沿", "脉冲", "sm0.1", "单次", "触发"):
        if tok in s:
            return "edge"
    if s in ("是", "有", "yes", "y"):
        return "edge"
    if s in ("否", "无沿", "常通", "no", "n"):
        return "always"
    return "unknown"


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
        fam, name = parse_instr(g.get("instr"))
        rows.append({
            "line": i,
            "pou": _s(g.get("pou")),
            "instr": fam,
            "instr_raw": name or _s(g.get("instr")),
            "tbl": _s(g.get("tbl")),
            "data": _s(g.get("data")),
            "ptn": _s(g.get("ptn")),
            "indx": _s(g.get("indx")),
            "n": parse_int(g.get("n")),
            "n_raw": _s(g.get("n")),
            "istart": parse_int(g.get("istart")),
            "istart_raw": _s(g.get("istart")),
            "edge": parse_edge(g.get("edge")),
            "edge_raw": _s(g.get("edge")),
            "tl": parse_int(g.get("tl")),
            "ec": parse_int(g.get("ec")),
            "note": _s(g.get("note")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _label(r: dict) -> str:
    return r["pou"] or f"第 {r['line']} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


# ---------------------------------------------------------------- 检查
def check(rows: list[dict]) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- TBL0 ---------------------------------------------------------- #
    for r in rows:
        if not r["pou"]:
            _add(findings, "TBL0", f"第 {r['line']} 行",
                 "程序名是空的——表里每行都要有一个 POU 名")
        if r["instr"] is None:
            _add(findings, "TBL0", _label(r),
                 f"认不出指令「{r['instr_raw']}」——表格指令是 FILL / ATT / "
                 f"FND= / FND<> / FND> / FND< / FIFO / LIFO")

    # ---- TBL1：地址 ---------------------------------------------------- #
    # FILL 没有 TBL 参数，它的 TBL 列复用成 OUT（填充起点），所以只要求字地址；
    # 其余四条要求 V 区字地址。
    for r in rows:
        if r["instr"] is None:
            continue
        val = r["tbl"]
        if not val:
            continue
        a = parse_addr(val)
        if a is None:
            _add(findings, "TBL1", _label(r), f"认不出这个地址：「{val}」")
            continue
        if r["instr"] == FILL:
            if not is_word_addr(a):
                _add(findings, "TBL1", _label(r),
                     f"FILL 的 OUT 是填充起点，要是字地址（VW/MW），"
                     f"填的是「{val}」")
            continue
        if a["area"] != "V":
            _add(findings, "TBL1", _label(r),
                 f"TBL 是表格首址，要在 V 区（VW），填的是「{val}」")
        elif not is_word_addr(a):
            _add(findings, "TBL1", _label(r),
                 f"TBL 是字地址（VW），填的是「{val}」——字节地址装不下条目数")

    # ---- TBL2 / TBL3：最大条目数 --------------------------------------- #
    for r in rows:
        if r["tl"] is None:
            continue
        w = _label(r)
        if r["tl"] > MAX_ENTRIES:
            _add(findings, "TBL2", w,
                 f"最大条目填了 {r['tl']}，官方上限是 {MAX_ENTRIES} 个数据条目"
                 f"（TL 与 EC 两个头字不算）")
        elif r["tl"] < TL_MIN:
            _add(findings, "TBL3", w,
                 f"最大条目填了 {r['tl']}，至少要是 {TL_MIN}——"
                 f"填 0 等于表一进去就满")

    # ---- TBL4：表满还在填 ---------------------------------------------- #
    for r in rows:
        if r["instr"] != ATT:
            continue
        tl, ec = r["tl"], r["ec"]
        if tl is None or ec is None:
            continue
        if ec >= tl:
            _add(findings, "TBL4", _label(r),
                 f"当前条目 {ec} 已经不小于最大条目 {tl}，还在 ATT——"
                 f"官方系统符号写明「当填表指令尝试过度填充表格时」置位 SM1.4，"
                 f"数据不会进表")

    # ---- TBL5：空表还在读 ---------------------------------------------- #
    for r in rows:
        if r["instr"] not in (FIFO, LIFO):
            continue
        if r["ec"] is None:
            continue
        if r["ec"] <= 0:
            _add(findings, "TBL5", _label(r),
                 f"当前条目是 {r['ec']}，空表还在做 {ZH[r['instr']]}——"
                 f"读出来的是上一次留在 DATA 里的旧值，而条目数会变成负数")

    # ---- TBL6：沿触发 -------------------------------------------------- #
    for r in rows:
        if r["instr"] not in EDGE_REQUIRED:
            continue
        if r["edge"] == "edge":
            continue
        if r["edge"] == "unknown":
            continue  # 认不出的触发方式落进盲区，不当成违规
        if r["edge"] == "none":
            _add(findings, "TBL6", _label(r),
                 f"{ZH[r['instr']]} 没写触发条件——官方「所有的表格读取和写入"
                 f"指令都必须用上升沿或下降沿指令触发激活」")
        else:
            _add(findings, "TBL6", _label(r),
                 f"{ZH[r['instr']]} 是常通触发——每个扫描周期都会执行一次，"
                 f"官方要求用上升沿或下降沿")

    # ---- TBL7：查表起点 ------------------------------------------------ #
    for r in rows:
        if r["instr"] != FND:
            continue
        if not r["indx"]:
            continue
        if not is_word_addr(parse_addr(r["indx"])) and parse_addr(r["indx"]) is not None:
            _add(findings, "TBL7", _label(r),
                 f"INDX 是字地址（VW），填的是「{r['indx']}」")
            continue
        iv = r["istart"]
        if iv is None:
            continue
        ec = r["ec"]
        if iv < 0:
            _add(findings, "TBL7", _label(r), f"INDX 初值是 {iv}，不能为负")
        elif ec is not None and iv >= ec and ec > 0:
            _add(findings, "TBL7", _label(r),
                 f"INDX 初值 {iv} 已经不小于当前条目 {ec}——"
                 f"条目编号从 0 开始，起点最多到 {ec - 1}")

    # ---- TBL8：FILL 的 N ----------------------------------------------- #
    for r in rows:
        if r["instr"] != FILL:
            continue
        if r["n"] is None:
            continue
        if not (FILL_MIN <= r["n"] <= FILL_MAX):
            _add(findings, "TBL8", _label(r),
                 f"FILL 的 N 填了 {r['n']}，官方范围是 {FILL_MIN} 到 {FILL_MAX}")

    # ---- TBL9：FILL 覆盖到 TL ------------------------------------------ #
    # 表格首址从其他四条指令的 TBL 列收集；FILL 的 TBL 列是 OUT。
    # 官方例程复位表格时就是 FILL 从 VW2（EC）起填，所以覆盖到 EC 不算错，
    # 覆盖到 TL 才是把表结构清掉。
    homes = {parse_addr(r["tbl"])["addr"] for r in rows
             if r["instr"] in (ATT, FND, FIFO, LIFO)
             and r["tbl"] and parse_addr(r["tbl"]) is not None}
    for r in rows:
        if r["instr"] != FILL:
            continue
        out_a = parse_addr(r["tbl"]) if r["tbl"] else None
        n = r["n"]
        if out_a is None or n is None or n < 1:
            continue
        lo, hi = out_a["addr"], out_a["addr"] + 2 * n - 2
        hit = sorted(h for h in homes if lo <= h <= hi)
        if hit:
            _add(findings, "TBL9", _label(r),
                 f"FILL 从 VB{lo} 起填 {n} 个字（到 VB{hi}），"
                 f"覆盖了表格首址 VB{hit[0]}——最大条目数会被一起清掉；"
                 f"复位表格要从 EC 那个字起填")

    # ---- TBL10：能不能写回 --------------------------------------------- #
    for r in rows:
        if r["instr"] in (FIFO, LIFO) and r["data"]:
            if parse_addr(r["data"]) is None:
                _add(findings, "TBL10", _label(r),
                     f"{ZH[r['instr']]} 的 DATA 是结果要写进去的地方，"
                     f"不能填常量「{r['data']}」")
        if r["instr"] == FND and r["indx"]:
            if parse_addr(r["indx"]) is None:
                _add(findings, "TBL10", _label(r),
                     f"查表的 INDX 要写回匹配位置，不能填常量「{r['indx']}」")

    # ---- TBL11：宽度 --------------------------------------------------- #
    for r in rows:
        for f, label in (("data", "DATA"), ("ptn", "PTN")):
            val = r[f]
            if not val:
                continue
            a = parse_addr(val)
            if a is None:
                continue
            if a["width"] == "D":
                _add(findings, "TBL11", _label(r),
                     f"{label} 是字（一个字一条目），填的是双字「{val}」")
            elif a["width"] == "B" and a["area"] in ("V", "M", "L"):
                _add(findings, "TBL11", _label(r),
                     f"{label} 是字，填的是字节地址「{val}」")

    # ---- 盲区 ---------------------------------------------------------- #
    if any(r["tl"] is None for r in rows if r["instr"] in (ATT, FND, FIFO, LIFO)):
        blind.append("没给「最大条目」——上限与表满那几条跳过")
    if any(r["ec"] is None for r in rows if r["instr"] in (ATT, FND, FIFO, LIFO)):
        blind.append("没给「当前条目」——表满、空表、查表起点三条都跳过")
    if any(r["edge"] == "unknown" for r in rows if r["instr"] in EDGE_REQUIRED):
        blind.append("触发方式认不出——沿触发那一条跳过")

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["code"], f["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"表格指令核对 —— {len(rows)} 行", "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        tail = _pad(ZH.get(r["instr"] or "", r["instr_raw"] or "?"), 14)
        if r["tbl"]:
            tail += f" TBL={r['tbl']}"
        if r["data"]:
            tail += f" DATA={r['data']}"
        if r["ptn"]:
            tail += f" PTN={r['ptn']}"
        if r["indx"]:
            tail += f" INDX={r['indx']}"
        if r["n"] is not None and r["instr"] == FILL:
            tail += f" N={r['n']}"
        if r["istart"] is not None:
            tail += f" 起点={r['istart']}"
        if r["tl"] is not None or r["ec"] is not None:
            tail += f" 条目={r['ec'] if r['ec'] is not None else '-'}/" \
                    f"{r['tl'] if r['tl'] is not None else '-'}"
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


def render_layout(tbl: str, entries: int | None) -> str:
    L = ["表格内存布局", "=" * 56, ""]
    a = parse_addr(tbl)
    if a is None:
        L.append(f"  认不出表格首址「{tbl}」——给一个 VW 地址，如 --tbl VW0")
        return "\n".join(L)
    if entries is None:
        L.append("  再给一个 --entries 20（表格放几个条目）")
        return "\n".join(L)
    if entries < TL_MIN or entries > MAX_ENTRIES:
        L.append(f"  entries={entries} 超出 1~{MAX_ENTRIES}，下面按它照样算")

    base = a["addr"]
    L.append(f"  表格首址    VB{base}（VW{base}）")
    L.append(f"  最大条目 TL  VW{base}   ← 第一个字")
    L.append(f"  实际条目 EC  VW{base + 2}   ← 第二个字")
    if entries >= 1:
        d0 = base + 2 * HEAD_WORDS
        dn = d0 + 2 * (entries - 1)
        L.append(f"  数据条目     VW{d0} ~ VW{dn}（共 {entries} 条，"
                 f"每条一个字）")
        total = 2 * (HEAD_WORDS + entries)
        L.append(f"  合计占用     {total} 字节（VB{base} ~ VB{base + total - 1}）")
        L.append("")
        L.append(f"  查表时 INDX 的取值是 0 ~ {entries - 1}（条目编号从 0 开始），")
        L.append(f"  未找到时 INDX 会等于当前条目数，最多到 {entries}。")
    L.append("")
    L.append(f"  一个表格最多 {MAX_ENTRIES} 个数据条目，超出就是官方上限之外。")
    return "\n".join(L)


def render_map() -> str:
    L = ["表格指令速查（S7-200 SMART，官方页 2026-01-16 + 官方例程注释）",
         "=" * 56, ""]
    L.append("五条指令与流程：")
    L.append(f"  {_pad('指令', 22)}{_pad('中文名', 14)}管脚")
    L.append(f"  {_pad('FILL / FILL_N', 22)}{_pad('存储器填充', 14)}"
             f"IN, OUT, N（N = {FILL_MIN}~{FILL_MAX}）")
    L.append(f"  {_pad('ATT', 22)}{_pad('填表', 14)}DATA, TBL")
    L.append(f"  {_pad('FND= / <> / > / <', 22)}{_pad('查表', 14)}TBL, PTN, INDX")
    L.append(f"  {_pad('FIFO', 22)}{_pad('先入先出', 14)}TBL, DATA")
    L.append(f"  {_pad('LIFO', 22)}{_pad('后入先出', 14)}TBL, DATA")
    L.append("")
    L.append("建表 → 填表 → 查表 → 出表：")
    L.append("  FILL 建表（定 TL、清 EC）→ ATT 填 → FND 查 → FIFO / LIFO 取")
    L.append("")
    L.append("表格长什么样：")
    L.append("  VW0 = 最大条目数 TL")
    L.append("  VW2 = 实际条目数 EC")
    L.append("  VW4 起 = 数据条目，一个字一条")
    L.append(f"  最多 {MAX_ENTRIES} 个数据条目（TL 与 EC 不算在内）")
    L.append("")
    L.append("四个易判反的点：")
    L.append("  · 表格读写指令必须用上升沿或下降沿触发，常通会每扫描执行一次")
    L.append("  · 查表的 INDX 是条目编号、从 0 开始，搜索前必须先设为 0")
    L.append("  · 未找到时 INDX 等于当前条目数，不是 -1 也不是 0")
    L.append("  · 表满时 ATT 置 SM1.4（官方系统符号原文「当填表指令尝试过度填充"
             "表格时」）")
    L.append("")
    L.append("两条不要跨代搬的说法：")
    L.append("  · 经典 S7-200 用 CMD 参数 1~4 区分 = / <> / > / <，")
    L.append("    SMART 是四条独立指令，没有 CMD 这个参数")
    L.append("  · 经典手册说查表的 TBL 要比 ATT 的高一个字（表格式不同），")
    L.append("    SMART 这一页没写，本包不据此判")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["程序", "指令", "TBL", "DATA", "PTN", "INDX", "N",
              "INDX初值", "触发", "最大条目", "当前条目", "说明"]

_DEMO_ROWS = [
    ["主程序", "TABLE_XYZ", "VW0", "", "", "", "", "", "上升沿", "", "", "TBL0 认不出"],
    ["主程序", "ATT", "MW0", "VW100", "", "", "", "", "上升沿", "20", "5",
     "TBL1 表不在 V 区"],
    ["主程序", "ATT", "VW0", "VW100", "", "", "", "", "上升沿", "150", "5", "TBL2 超 100 条"],
    ["主程序", "ATT", "VW0", "VW100", "", "", "", "", "上升沿", "0", "", "TBL3 最大条目 0"],
    ["主程序", "ATT", "VW0", "VW100", "", "", "", "", "上升沿", "20", "20", "TBL4 表已满"],
    ["主程序", "FIFO", "VW0", "VW200", "", "", "", "", "上升沿", "20", "0", "TBL5 空表读"],
    ["主程序", "ATT", "VW0", "VW100", "", "", "", "", "常通", "20", "5", "TBL6 没沿触发"],
    ["主程序", "FND=", "VW0", "", "10", "VW300", "", "10", "上升沿", "20", "10",
     "TBL7 起点越界"],
    ["主程序", "FILL_N", "VW400", "0", "", "", "300", "", "上升沿", "", "", "TBL8 N 超 255"],
    ["主程序", "FILL_N", "VW0", "0", "", "", "5", "", "上升沿", "", "", "TBL9 清掉 TL"],
    ["主程序", "LIFO", "VW0", "5", "", "", "", "", "上升沿", "20", "3",
     "TBL10 DATA 是常量"],
    ["主程序", "ATT", "VW0", "VD100", "", "", "", "", "上升沿", "20", "5",
     "TBL11 数据是双字"],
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
    ap = argparse.ArgumentParser(description="表格指令核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例表格表 CSV")
    sub.add_parser("map", help="打印五条表格指令、内存布局与四个易判反点")

    lo = sub.add_parser("layout", help="算一个表格的内存布局")
    lo.add_argument("--tbl", default="VW0", help="表格首址，如 VW0")
    lo.add_argument("--entries", type=int, default=None, help="条目数，如 20")

    k = sub.add_parser("check", help="核对表格表 CSV")
    k.add_argument("path", help="表格表 CSV")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "layout":
        print(render_layout(args.tbl, args.entries))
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
