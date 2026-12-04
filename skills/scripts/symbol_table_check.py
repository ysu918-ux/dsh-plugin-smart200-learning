#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""symbol_table_check.py —— 符号表：一个名字只能给一个地址用，23 与 79 是硬上限。

离线只读。读一张手抄或导出的符号表（CSV），判「符号名太长 / 注释太长 /
同一个名字在两张全局表里各写了一次 / 改完名程序里还显示旧名」这几件事。

唯一依据：官方《符号表》materialaggregation_126.html（2024-01-05）。

用法：
  python scripts/symbol_table_check.py map
  python scripts/symbol_table_check.py paths
  python scripts/symbol_table_check.py demo
  python scripts/symbol_table_check.py check 符号表.csv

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

# 官方：「符号名的最大长度为 23 个字符」「在注释栏最多允许键入 79 个字符」
NAME_MAX = 23
COMMENT_MAX = 79

TT_GLOBAL = "全局"
TT_LOCAL = "局部"
TT_UNK = "不确定"
TTS = (TT_GLOBAL, TT_LOCAL, TT_UNK)

# 官方正文写「仅绝对，仅符号，符号和地址」，菜单里那一项叫「符号：绝对」
AM_ABS = "仅绝对"
AM_SYM = "仅符号"
AM_BOTH = "符号：绝对"
AM_UNK = "不确定"
AMS = (AM_ABS, AM_SYM, AM_BOTH, AM_UNK)
AM_SYMBOLIC = (AM_SYM, AM_BOTH)      # 这两种下改名会留下旧名
AM_ALIASES = {
    "符号和地址": AM_BOTH, "符号绝对": AM_BOTH, "符号:绝对": AM_BOTH,
    "符号＋绝对": AM_BOTH, "符号+绝对": AM_BOTH,
}

YN_YES = "是"
YN_NO = "否"
YN_UNK = "不确定"
YNS = (YN_YES, YN_NO, YN_UNK)

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

CHECK_CODES = tuple(f"SY{i}" for i in range(7))
# SY5 是唯一的 WARN：程序逻辑没坏，坏的是显示，但看到旧名的人会以为改名失败
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["SY5"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "SY0": "认不出 / 行内无法解释（符号名空、全局行地址空、地址认不出、表名或表类型空）",
    "SY1": "符号名超过 23 个字符",
    "SY2": "注释超过 79 个字符",
    "SY3": "同一张全局符号表里同一个符号名出现两次",
    "SY4": "两张全局符号表里出现同一个符号名",
    "SY5": "在仅符号 / 符号：绝对下改了名，程序里会显示旧名并带绿色波浪下划线",
    "SY6": "结论写正常，但现象列写着问题（自相矛盾）",
}

BOUNDARY = [
    "只判这张表自身的写法与重名，不打开 Micro/WIN SMART、不读工程、不下载",
    "符号名允许哪些字符（首字符能不能是数字、能不能用关键字、扩展 ASCII）官方这一页没写，不判",
    "一个地址挂两个符号名合不合法官方这一页没写，不判；地址层面的重叠归 symbol_audit.py 的 S1",
    "全局与局部之间同名，官方只分别讲了两种、没说两者之间，不判",
    "局部变量表有没有地址列官方这一页没写；本包对局部行不要求地址，填了只按形式判",
    "符号表能不能导出导入、批量替换，官方这一页没写，不判",
    "改完名要不要重新编译或重新下载，官方这一页没写，只判显示刷新这一层",
    "地址合不合法、范围够不够、类型对不对归 store-range.md 与 symbol_audit.py",
    "重名只看名字本身、不看地址：同名不同址也算重名（官方约束的是名字）",
]

_ADDR_RE = re.compile(r"^([A-Za-z]{1,3})(\d+)(?:\.(\d+))?$")

# 认得出的存储区（只用来判「地址形式认不认得出」，不判范围与合法性）
AREAS = {
    "V", "VB", "VW", "VD", "M", "MB", "MW", "MD", "I", "IB", "IW", "ID",
    "Q", "QB", "QW", "QD", "T", "C", "HC", "S", "SB", "SW", "SD",
    "SM", "SMB", "SMW", "SMD", "AI", "AQ", "AC", "L", "LD", "LW",
}

COL_ALIAS = {
    "table": ("符号表", "表名", "表"),
    "ttype": ("表类型", "类型"),
    "name": ("符号名", "名称", "符号"),
    "addr": ("地址", "绝对地址"),
    "comment": ("注释", "说明"),
    "addrmode": ("寻址方式", "寻址"),
    "renamed": ("这次改过名", "改过名", "刚改过名"),
    "symptom": ("现象",),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("table", "ttype", "name", "addr")
REQUIRED_CN = {"table": "符号表", "ttype": "表类型", "name": "符号名", "addr": "地址"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/")


# ---------------------------------------------------------------- 解析
def parse_addr(tok: str) -> tuple[str | None, dict | None, str | None]:
    """返回 (kind, info, err)。kind 是 area / symbol。只判形式，不判范围。"""
    t = tok.strip()
    if not t:
        return None, None, "地址为空"
    m = _ADDR_RE.match(t)
    if not m:
        return None, None, f"地址「{t}」认不出（要写成 V0.0 / VW100 / I0.0 这种形式）"
    pre, num, bit = m.group(1).upper(), m.group(2), m.group(3)
    if pre not in AREAS:
        return None, None, f"地址「{t}」的存储区 `{pre}` 认不出"
    return "area", {"prefix": pre, "base": int(num), "bit": bit}, None


def parse_ttype(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "表类型空着（全局 / 局部）"
    if _unk(t):
        return TT_UNK, None
    if "局部" in t:
        return TT_LOCAL, None
    if "全局" in t:
        return TT_GLOBAL, None
    return None, f"表类型「{t}」认不出（全局 / 局部 / 不确定）"


def parse_addrmode(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return AM_UNK, None
    if _unk(t):
        return AM_UNK, None
    if t in AMS:
        return t, None
    key = t.replace(" ", "")
    if key in AM_ALIASES:
        return AM_ALIASES[key], None
    if "绝对" in t and "符号" in t:
        return AM_BOTH, None
    if "符号" in t:
        return AM_SYM, None
    if "绝对" in t:
        return AM_ABS, None
    return None, f"寻址方式「{t}」认不出（仅绝对 / 仅符号 / 符号：绝对 / 不确定）"


def parse_yesno(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return YN_NO, None          # 没填就按「没改过名」算，不额外报
    if _unk(t):
        return YN_UNK, None
    if t.startswith("是") or t in ("Y", "y", "yes", "改过"):
        return YN_YES, None
    if t.startswith("否") or t in ("N", "n", "no", "没改", "没改过"):
        return YN_NO, None
    return None, f"「这次改过名」填的「{t}」认不出（是 / 否 / 不确定）"


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None            # 没填不报，也不参与 SY6
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t:
        return VD_BAD, None
    if "正常" in t:
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


def parse_symptom(raw: str) -> dict:
    t = _s(raw)
    return {
        "old_name": ("旧名" in t or "旧符号" in t or "原来的名" in t
                     or "还是改之前" in t),
        "wave": ("波浪" in t or "下划线" in t or "绿色" in t),
        "ok": t in ("正常", "没问题", "无", "没有"),
        "raw": t,
    }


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
        r["_table"] = r.get("table") or str(n)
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
    seen: dict[str, list[tuple[int, str, str]]] = {}   # name -> [(row, table, ttype)]
    stats: list[dict] = []

    for r in rows:
        row = r["_row"]
        table = r.get("table", "")
        name = r.get("name", "")
        addr = r.get("addr", "")
        label = f"{table}/{name or '?'}"

        # ---- 表名与表类型
        if not table:
            _add(findings, "SY0", row, label, "符号表这一列空着，不知道这一行属于哪张表")
            stats.append({"row": row, "table": "", "name": name, "skip": True})
            continue
        ttype, ttype_err = parse_ttype(r.get("ttype", ""))
        if ttype is None:
            _add(findings, "SY0", row, label, ttype_err or "表类型认不出")
            stats.append({"row": row, "table": table, "name": name, "skip": True})
            continue

        # ---- 符号名
        if not name:
            _add(findings, "SY0", row, label, "符号名空着——这一行只有一个地址，没有名字")
            stats.append({"row": row, "table": table, "name": "", "skip": True})
            continue

        # ---- 地址：全局行必填，局部行可空
        if ttype == TT_GLOBAL and not addr:
            _add(findings, "SY0", row, label,
                 "全局符号行没有地址。符号表就是给地址起名字，只有名字没有地址等于没定义")
            stats.append({"row": row, "table": table, "name": name, "skip": True})
            continue
        addr_kind, _addr_info, addr_err = parse_addr(addr)
        if addr and addr_kind is None:
            _add(findings, "SY0", row, label, addr_err or "地址认不出")
            stats.append({"row": row, "table": table, "name": name, "skip": True})
            continue

        # ---- SY1 名字长度
        if len(name) > NAME_MAX:
            _add(findings, "SY1", row, label,
                 f"符号名 {len(name)} 个字符，超过官方上限 {NAME_MAX} 个字符"
                 f"（官方：「符号名的最大长度为 23 个字符」）。"
                 f"中文也算一个字符，不是按字节数算")

        # ---- SY2 注释长度
        comment = r.get("comment", "")
        if len(comment) > COMMENT_MAX:
            _add(findings, "SY2", row, label,
                 f"注释 {len(comment)} 个字符，超过官方上限 {COMMENT_MAX} 个字符"
                 f"（官方：「在注释栏最多允许键入 79 个字符」）")

        # ---- 重名：SY3 表内、SY4 跨表
        prev = seen.get(name, [])
        same_table = [p for p in prev if p[1] == table]
        other_global = [p for p in prev if p[2] == TT_GLOBAL and p[1] != table]
        other_local = [p for p in prev if p[2] == TT_LOCAL and p[1] != table]

        if ttype == TT_GLOBAL:
            if same_table:
                _add(findings, "SY3", row, label,
                     f"这张全局符号表里第 {same_table[0][0]} 行已经有一个「{name}」了。"
                     f"官方：「不允许将相同的符号名多次用作全局符号赋值，在单个符号表中……均不得如此」")
            elif other_global:
                _add(findings, "SY4", row, label,
                     f"「{name}」已经在另一张全局符号表「{other_global[0][1]}」"
                     f"第 {other_global[0][0]} 行用过。官方那句是「在单个符号表中和"
                     f"几个符号表内均不得如此」——两张表各写一次也不行，"
                     f"约束的是「全局符号」这个身份，不是「在哪张表里」")
            elif other_local:
                blind.append(f"第 {row} 行：「{name}」在一张局部变量表"
                             f"（{other_local[0][1]} 第 {other_local[0][0]} 行）里也有。"
                             f"官方只分别讲了全局与局部，没说两者之间能不能同名，判不了")
        else:  # 局部
            if same_table:
                blind.append(f"第 {row} 行：同一张局部变量表（{table}）里第 "
                             f"{same_table[0][0]} 行已经有一个「{name}」。"
                             f"官方只说了「多个不同局部变量表」可以重名，"
                             f"同一张表内重复没写，判不了")
            elif other_global:
                blind.append(f"第 {row} 行：「{name}」在全局符号表"
                             f"（{other_global[0][1]} 第 {other_global[0][0]} 行）里也有。"
                             f"官方只分别讲了全局与局部，没说两者之间能不能同名，判不了")
            # 不同局部表之间重名：官方明说可以，不报
            _ = other_local

        seen.setdefault(name, []).append((row, table, ttype))

        # ---- SY5 改完名程序里还是旧名
        mode, mode_err = parse_addrmode(r.get("addrmode", ""))
        if mode is None:
            _add(findings, "SY0", row, label, mode_err or "寻址方式认不出")
        renamed, rn_err = parse_yesno(r.get("renamed", ""))
        if renamed is None:
            _add(findings, "SY0", row, label, rn_err or "「这次改过名」认不出")
        sym = parse_symptom(r.get("symptom", ""))

        if renamed == YN_YES and mode in AM_SYMBOLIC:
            _add(findings, "SY5", row, label,
                 f"现在是在「{mode}」下改的名——官方常见问题说的正是这一种："
                 f"程序里会仍然显示修改前的符号名，并带绿色波浪下划线。"
                 f"修法是先切「视图 → 仅绝对」，改名，再切回「符号：绝对」")
        elif renamed == YN_YES and mode == AM_ABS and sym["old_name"]:
            blind.append(f"第 {row} 行：说改过名、程序里还是旧名，但寻址方式是「仅绝对」。"
                         f"官方这一页只解释了「仅符号 / 符号：绝对」下改名这一种成因，"
                         f"仅绝对下的旧名残留判不了")
        elif renamed == YN_UNK and mode in AM_SYMBOLIC and sym["old_name"]:
            blind.append(f"第 {row} 行：程序里还是旧名、寻址方式又是「{mode}」，"
                         f"但「这次改过名」填的是不确定——不知道是不是官方说的那一种，判不了")
        elif renamed == YN_NO and (sym["old_name"] or sym["wave"]) and mode != AM_ABS:
            blind.append(f"第 {row} 行：有「{sym['raw']}」这个现象，但这一行写的是没改过名。"
                         f"官方这一页只解释了「改名之后旧名残留」这一种成因，"
                         f"没改过名时的波浪线判不了")

        # ---- SY6 结论与现象矛盾
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        if verdict is None and v_err:
            _add(findings, "SY0", row, label, v_err)
        if verdict == VD_OK and sym["raw"] and not sym["ok"]:
            _add(findings, "SY6", row, label,
                 f"结论填的是「正常」，可现象列写着「{sym['raw']}」——"
                 f"这两栏是矛盾的。结论要么改成「有问题」，要么把原因查清再填")

        stats.append({"row": row, "table": table, "name": name,
                      "ttype": ttype, "addr": addr, "skip": False})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_g = sum(1 for s in stats if s.get("ttype") == TT_GLOBAL)
    n_l = sum(1 for s in stats if s.get("ttype") == TT_LOCAL)
    tables = sorted({s["table"] for s in stats if s["table"]})
    n_x = len(rows) - n_g - n_l
    tail = f" / 没能分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行符号（全局 {n_g} 行 / 局部 {n_l} 行{tail}，"
               f"涉及 {len(tables)} 张表），问题 {len(findings)} 条，"
               f"没查出问题但判不了 {len(blind)} 条")
    out.append("")

    dup: dict[str, list[str]] = {}
    for s in stats:
        if s.get("skip") or not s["name"]:
            continue
        dup.setdefault(s["name"], []).append(f"{s['table']}(第 {s['row']} 行)")
    multi = {k: v for k, v in dup.items() if len(v) > 1}
    if multi:
        out.append("重名的名字（同名不同址也算重名）：")
        for k, v in multi.items():
            out.append(f"  {k}：{'、'.join(v)}")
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
        out.append("这张符号表这几条是通的：")
        out.append("  符号名都在 23 个字符以内，注释都在 79 个字符以内；")
        out.append("  没有同一个名字在两张全局表里各写一次；局部表之间的重名是官方允许的；")
        out.append("  改过名的行没有停在「仅符号 / 符号：绝对」上。")
        out.append("  注意这只是说这一页给的规则都对得上：符号名允许哪些字符、"
                   "一个地址挂两个名字合不合法、地址范围够不够，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("符号表：一个名字只能给一个地址用，符号名 23、注释 79 是硬上限，七条码")
    L.append("")
    L.append("依据：官方《符号表》materialaggregation_126.html（2024-01-05）")
    L.append("")
    L.append("一、官方五条硬规则")
    L.append("  可以建立多个符号表")
    L.append("  不允许将相同的符号名多次用作全局符号赋值，在单个符号表中和几个符号表内均不得如此")
    L.append("  可以在多个不同局部变量表中多次使用相同的符号名称")
    L.append("  符号名的最大长度为 23 个字符")
    L.append("  在注释栏最多允许键入 79 个字符")
    L.append("  23 与 79 都是字符数：一个汉字算一个，不按字节算")
    L.append("")
    L.append("二、重名分四种情况，官方只说了三种")
    L.append("  同一张全局表里两次        → 不行（SY3）")
    L.append("  两张全局表各一次          → 不行（SY4，官方「几个符号表内均不得如此」）")
    L.append("  两张局部表各一次          → 可以（官方明说）")
    L.append("  全局与局部之间同名        → 官方没说，判不了")
    L.append("  同一张局部表内重名        → 官方只说「不同局部变量表」，判不了")
    L.append("")
    L.append("三、三种寻址方式")
    L.append("  仅绝对      视图 → 仅绝对      只显示 V0.0 这种地址")
    L.append("  仅符号      视图 → 仅符号      只显示名字（如「启动」）")
    L.append("  符号和地址  视图 → 符号：绝对  名字与地址都显示")
    L.append("  正文叫「符号和地址」，菜单叫「符号：绝对」——同一个东西的两个名字")
    L.append("  入口两处：工具 → 选项 → 常规；或视图菜单。改的是同一个设置")
    L.append("")
    L.append("四、改完名程序里还是旧名（官方常见问题）")
    L.append("  现象：程序里仍显示修改前的符号名，且该字符显示绿色波浪下划线")
    L.append("  原因：在「仅符号」或「符号：绝对」下直接在符号表里改了名")
    L.append("  修法：先切「视图 → 仅绝对」→ 改名 → 再切回「符号：绝对」")
    L.append("  官方只解释了这一种成因；没改过名、或当前是仅绝对时的波浪线，判不了")
    L.append("")
    L.append("五、七条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  SY0 → SY1 → SY2 → SY3/SY4 → SY5 → SY6（SY6 与前面几条独立）")
    L.append("  SY0 命中后这一行不再往下判，也不参与重名统计（地址不可信的行，名字也不可信）")
    L.append("  SY1 到 SY5 可以叠：名字超长和跨表重名是两件事，都要改")
    L.append("  SY6 只看结论与现象两栏：结论写正常、现象却写着问题，就是矛盾")
    L.append("  SY5 是唯一的 WARN：程序逻辑没坏，坏的是显示")
    L.append("")
    L.append("七、不判什么")
    L.append("  符号名允许哪些字符（首字符、关键字、扩展 ASCII）：官方这一页只给了长度")
    L.append("  一个地址挂两个符号名合不合法：官方没写；地址重叠归 symbol_audit.py 的 S1")
    L.append("  地址范围与类型：归 store-range.md 与 symbol_audit.py")
    L.append("  改完名要不要重新编译或下载：官方这一页没写")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("符号表这五步，按「这一行填全了没有 → 名字与注释超没超 → 撞没撞名 →")
    L.append("改名的顺序对不对 → 结论和事实对不对」排，不按原文章节排。")
    L.append("")
    L.append("第 1 步：这一行填全了没有")
    L.append("  表名、表类型、符号名都要有；全局行还要有地址（局部行可空）。")
    L.append("  地址认不出（写成「温度输入」这种文字）也算没填全。")
    L.append("  能排除：表格抄错、漏列。→ SY0")
    L.append("")
    L.append("第 2 步：名字与注释超没超")
    L.append("  符号名 > 23 个字符、注释 > 79 个字符。中文算一个字符，不按字节。")
    L.append("  能排除：打到一半输不进去、注释被截断。→ SY1 / SY2")
    L.append("")
    L.append("第 3 步：这个名字在别处出现过没有")
    L.append("  先看同一张全局表里有没有，再看别的全局表里有没有。")
    L.append("  两张全局表各写一次也不行——官方那句约束的是「全局符号」这个身份。")
    L.append("  两张局部表之间重名是官方允许的，不报。")
    L.append("  能排除：交叉引用里跳来跳去、监控时两个名字指向同一处。→ SY3 / SY4")
    L.append("")
    L.append("第 4 步：改名的顺序对不对")
    L.append("  改过名 + 当前是「仅符号」或「符号：绝对」= 程序里会留旧名和绿色波浪线。")
    L.append("  修法是先切「仅绝对」再改。")
    L.append("  能排除：改完名程序里不刷新。→ SY5")
    L.append("")
    L.append("第 5 步：结论和事实对不对")
    L.append("  结论填「正常」，可前面几步已经判出问题——结论要么改，要么把原因查清。→ SY6")
    L.append("")
    L.append("五步都对、现象还在时：只报判不了。符号名允许哪些字符、一个地址挂两个名字")
    L.append("合不合法，官方这一页都没写，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("符号表,表类型,符号名,地址,注释,寻址方式,这次改过名,现象,结论,备注")

_DEMO = """全局1,全局,启动,V0.0,一号泵启动按钮,符号：绝对,否,,正常,
全局1,全局,停止,V0.1,一号泵停止按钮,符号：绝对,否,,正常,
全局1,全局,一号泵运行状态,V10.0,运行反馈,符号：绝对,否,,正常,
全局1,全局,一号泵运行状态指示灯故障复位按钮备用触点信号延时,V20.0,,符号：绝对,否,,正常,SY1 名字 24 个字符
全局1,全局,液位高,VW100,高液位报警,符号：绝对,否,,正常,
全局1,全局,液位高,VW102,,符号：绝对,否,,正常,SY3 同一张全局表里重名
全局2,全局,启动,V30.0,二号泵启动,符号：绝对,否,,正常,SY4 与全局1 的「启动」撞了
全局2,全局,压力,VW200,压力变送器装在二号池北侧，量程 0 到 1.6 兆帕，输出 4-20mA，接 AM06 第二个通道，现场调试时发现零点漂移，已在程序里加了偏移补偿，等换季再复校一次,符号：绝对,否,,正常,SY2 注释超 79
主程序局部,局部,点动,V0.0,局部变量，可以重名,符号：绝对,否,,正常,
子程序1局部,局部,点动,V0.0,另一张局部表也叫点动，官方允许,符号：绝对,否,,正常,
全局1,全局,,VW300,符号名空着,符号：绝对,否,,正常,SY0 只有地址没有名字
全局1,全局,温度,温度输入,地址写成文字,符号：绝对,否,,正常,SY0 地址认不出
全局1,全局,报警字,VW400,改名后程序里还是旧名,仅符号,是,程序里还是旧名,正常,SY5 改名顺序错了
全局1,全局,累计量,VD500,,仅绝对,是,程序里还是旧名,正常,判不了：仅绝对下没有这条解释
全局1,全局,流量,VW600,注释正常,符号：绝对,否,绿色波浪下划线,正常,判不了：没改过名，官方没讲这种成因
全局1,全局,手动,VB700,,不确定,不确定,,不确定,
全局1,全局,自动,VB701,,符号：绝对,否,,正常,
全局2,全局,急停,I0.0,输入点也能起名,符号：绝对,否,,正常,
全局2,全局,泵故障,Q0.0,,符号：绝对,否,,正常,
全局2,全局,累计运行小时,VD1000,,符号：绝对,否,,正常,
全局1,全局,变频器频率给定值备用通道,VW800,,符号：绝对,否,,正常,
全局1,全局,超长注释测试,VW900,这一行故意把注释写得特别长，用来验证七十九个字符这条上限是不是真的在判，还是只是写在文档里好看，数一数到底有多少个字符，再数一遍确认它确实超过了七十九个字符，够长了,符号：绝对,否,,正常,SY2
全局2,全局,温度,VW210,,符号：绝对,否,,正常,
全局1,全局,电机电流,VW950,,符号：绝对,否,,正常,
全局2,全局,电机电流,VW952,,符号：绝对,否,,正常,SY4 与全局1 的「电机电流」撞了
主程序局部,局部,点动,V0.2,同一张局部表里又来一次,符号：绝对,否,,正常,判不了：同一张局部表内重名官方没写
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="符号表的写法与重名核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="五条硬规则、四种重名、三种寻址方式、七条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本符号表 CSV")

    p_chk = sub.add_parser("check", help="核对一张符号表 CSV")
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
