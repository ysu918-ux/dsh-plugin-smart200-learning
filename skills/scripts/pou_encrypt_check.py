#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pou_encrypt_check.py —— 工程文件与块的加密：三层保护对象、两种密码长度、三道版本墙。

离线只读。读一张现场表（CSV），判「同一把密码系统块能设、块属性里不让设 /
V2.8 加密的项目到车间打不开 / 调个带锁的块就报错」这条链断在哪一环。

唯一依据：官方《POU加密》materialaggregation_135.html（2025-12-11）、
《项目加密》materialaggregation_136.html（2024-01-05）；
CPU 密码 10~63 那组数字见《CPU加密保护》materialaggregation_137.html。

用法：
  python scripts/pou_encrypt_check.py map
  python scripts/pou_encrypt_check.py paths
  python scripts/pou_encrypt_check.py demo
  python scripts/pou_encrypt_check.py check 加密清单.csv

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

OBJ_CPU = "CPU密码"
OBJ_PROJ = "项目加密"
OBJ_POU = "POU加密"
OBJ_UNK = "不确定"
OBJS = (OBJ_CPU, OBJ_PROJ, OBJ_POU, OBJ_UNK)

# 官方两页各给一个范围：CPU 10~63、POU 10~32。项目加密这一页没写，所以不在表里。
LEN_RANGE = {OBJ_CPU: (10, 63), OBJ_POU: (10, 32)}

CAT_ALL = "四类齐"
CAT_NO_LOWER = "缺小写"
CAT_NO_UPPER = "缺大写"
CAT_NO_DIGIT = "缺数字"
CAT_NO_SPEC = "缺特殊"
CAT_UNK = "不确定"
CATS = (CAT_ALL, CAT_NO_LOWER, CAT_NO_UPPER, CAT_NO_DIGIT, CAT_NO_SPEC, CAT_UNK)

SW_NEW = "V2.8及以上"
SW_OLD = "V2.7及以下"
SW_UNK = "不确定"
SWS = (SW_NEW, SW_OLD, SW_UNK)

TGT_SAME = "同版本或更新"
TGT_OLD = "更早版本"
TGT_UNK = "不确定"
TGTS = (TGT_SAME, TGT_OLD, TGT_UNK)

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

CHECK_CODES = tuple(f"PK{i}" for i in range(6))
# PK4 是「带锁的块照样能调用」的误解
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PK4"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PK0": "认不出 / 填错（设备空、对象或类别或版本认不出）",
    "PK1": "密码长度超出这个对象的范围",
    "PK2": "四类字符缺了一类",
    "PK3": "V2.8 的 POU 加密项目要拿到更早的软件上打开或上传",
    "PK4": "把「带锁的块」当成不能用",
    "PK5": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不打开工程、不连 CPU、不改密码",
    "项目加密忘了密码怎么恢复，官方那一页没写，不判",
    "项目加密的密码长度与字符要求，官方那一页没写，不判",
    "POU 密码能不能被绕过、加密强度如何，官方没写，不判",
    "加密块对扫描时间与内存占用的影响，官方没写，不判",
    "V2.8 之前加密过的项目里那把旧密码是什么，官方只说「永久删除」，不判",
    "CPU 侧四级密码的矩阵与忘记密码的恢复归 security.md，本页不重复",
    "旧版软件（V2.7 及以下）能不能给 POU 加密，官方没写，不判",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "target": ("保护对象", "对象", "加密对象"),
    "plen": ("密码长度", "长度", "密码位数"),
    "cat": ("字符类别", "类别", "密码组成"),
    "sw": ("软件版本", "编程软件版本", "软件"),
    "tgt": ("目标软件版本", "目标版本", "以后用哪版"),
    "symptom": ("现象",),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "target", "plen", "cat")
REQUIRED_CN = {"obj": "设备", "target": "保护对象", "plen": "密码长度", "cat": "字符类别"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/")


# ---------------------------------------------------------------- 解析
_INT_RE = re.compile(r"^[+-]?\d+$")
# 现场常写成「16 位」「16个字符」，单位剥掉再判，别因为多两个字就报认不出
_LEN_UNIT_RE = re.compile(r"\s*(个字符|个|位|字符)$")


def parse_target(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「保护对象」空着（CPU密码 / 项目加密 / POU加密）"
    if _unk(t):
        return OBJ_UNK, None
    up = t.upper()
    # 「系统块」是设 CPU 密码的地方，它名字里带「块」但不是 POU，必须先判
    if "系统块" in t:
        return OBJ_CPU, None
    if "CPU" in up and "密码" in t:
        return OBJ_CPU, None
    # 主程序 / 子程序 / 中断服务程序 / OB1 都是 POU 的叫法
    if ("POU" in up or "块" in t or "子程序" in t or "中断" in t
            or "主程序" in t or "OB" in up):
        return OBJ_POU, None
    if "项目" in t or "工程" in t:
        return OBJ_PROJ, None
    if "CPU" in up:
        return OBJ_CPU, None
    return None, f"「保护对象」填的「{t}」认不出（CPU密码 / 项目加密 / POU加密）"


def parse_len(raw: str) -> tuple[int | str | None, str | None]:
    t = _s(raw)
    if not t:
        return UNK, None
    if _unk(t):
        return UNK, None
    t = _LEN_UNIT_RE.sub("", t).strip()
    if not _INT_RE.match(t):
        return None, f"「密码长度」填的「{_s(raw)}」不是整数"
    n = int(t)
    if n < 0:
        return None, "「密码长度」不能是负数"
    return n, None


def parse_cat(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return CAT_UNK, None
    if _unk(t):
        return CAT_UNK, None
    if t in CATS:
        return t, None
    if "齐" in t or "全" in t or "四类都有" in t:
        return CAT_ALL, None
    if "小写" in t:
        return CAT_NO_LOWER, None
    if "大写" in t:
        return CAT_NO_UPPER, None
    if "特殊" in t or "符号" in t:
        return CAT_NO_SPEC, None
    if "数字" in t:
        return CAT_NO_DIGIT, None
    return None, f"「字符类别」填的「{t}」认不出（四类齐 / 缺小写 / 缺大写 / 缺数字 / 缺特殊）"


def parse_sw(raw: str, label: str = "软件版本") -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return SW_UNK, None
    if _unk(t):
        return SW_UNK, None
    if "低于" in t or "更早" in t:
        return SW_OLD, None
    m = re.search(r"(\d+)\s*[.．]\s*(\d+)", t)
    if not m:
        return None, f"「{label}」填的「{t}」认不出（如 V2.8及以上 / V2.7及以下）"
    major, minor = int(m.group(1)), int(m.group(2))
    if major >= 3 or (major == 2 and minor >= 8):
        return SW_NEW, None
    return SW_OLD, None


def parse_tgt(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return TGT_UNK, None
    if _unk(t):
        return TGT_UNK, None
    if "更早" in t or "旧" in t or "低版本" in t:
        return TGT_OLD, None
    if "同版本" in t or "更新" in t or "一样" in t or "新" in t:
        return TGT_SAME, None
    # 直接填版本号的（「V2.7」「2.7」）按 2.8 这条墙折算，别因为没写「更早」就认不出
    m = re.search(r"(\d+)\s*[.．]\s*(\d+)", t)
    if m:
        major, minor = int(m.group(1)), int(m.group(2))
        return (TGT_SAME, None) if (major > 2 or (major == 2 and minor >= 8)) \
            else (TGT_OLD, None)
    return None, f"「目标软件版本」填的「{t}」认不出（同版本或更新 / 更早版本 / 不确定）"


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


def parse_symptom(raw: str) -> dict:
    t = _s(raw)
    lib = ("库" in t or "向导" in t)
    locked = ("锁" in t or "加密" in t or "打不开" in t or "看不了" in t)
    return {"lib": lib, "locked": locked, "raw": t}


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

        # ---- PK0 设备与各列认得出来吗
        if not obj:
            _add(findings, "PK0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "target": ""})
            continue
        target, t_err = parse_target(r.get("target", ""))
        plen, l_err = parse_len(r.get("plen", ""))
        cat, c_err = parse_cat(r.get("cat", ""))
        sw, s_err = parse_sw(r.get("sw", ""), "软件版本")
        tgt, g_err = parse_tgt(r.get("tgt", ""))
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        errs = [e for e in (t_err, l_err, c_err, s_err, g_err) if e]
        if errs:
            _add(findings, "PK0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "target": ""})
            continue
        # 结论认不出也是 PK0，但只占这一条、不挡后面的长度与版本判定。
        # 放在这里而不是行尾，是为了让同一行的码号始终从小到大排。
        if v_err:
            _add(findings, "PK0", row, label, v_err)

        if target == OBJ_UNK:
            blind.append(f"第 {row} 行：「保护对象」填的是不确定。"
                         f"CPU 密码、项目加密、POU 加密是三件不同的事，判不了")
            stats.append({"row": row, "obj": obj, "target": target})
            continue

        # ---- 项目加密：官方只写了怎么设，长度与字符要求没写
        if target == OBJ_PROJ:
            blind.append(f"第 {row} 行：项目加密。官方那一页只写了「文件 → 项目 → 加密、"
                         f"下次打开要输密码」，没写密码长度与字符要求，"
                         f"也不写忘了怎么恢复，判不了")

        # ---- PK1 长度：CPU 10~63、POU 10~32
        lo, hi = LEN_RANGE.get(target, (None, None))
        if lo is not None:
            if plen == UNK:
                blind.append(f"第 {row} 行：「密码长度」填的是不确定。"
                             f"{target}的长度范围是 {lo}~{hi}，不知道长度就判不了")
            elif isinstance(plen, int) and (plen < lo or plen > hi):
                if plen < lo:
                    other = (f"下界是 {lo} 位，太短软件直接不让设；"
                             f"官方还要求四类字符各至少一个")
                elif target == OBJ_POU:
                    other = ("注意 CPU 密码的上界是 63、POU 是 32，差了一倍——"
                             "33 位对 CPU 还合法、对 POU 就超了，"
                             "「系统块能设、块属性里不让设」就是这么来的")
                else:
                    other = ("注意 POU 密码的上界只有 32，CPU 才是 63——"
                             "33 位这一档 POU 早就超了")
                _add(findings, "PK1", row, label,
                     f"{target}的密码长度是 {plen}，官方范围是 {lo}~{hi}。{other}。"
                     f"（官方 POU 页原话：「密码的长度必须在 10 到 32 个字符之间」；"
                     f"CPU 密码那一页给的是 10~63）")

        # ---- PK2 字符类别
        if target in LEN_RANGE:
            if cat == CAT_UNK:
                blind.append(f"第 {row} 行：「字符类别」填的是不确定。"
                             f"官方要求至少各一个小写、大写、数字、特殊字符，判不了")
            elif cat != CAT_ALL:
                lack = {CAT_NO_LOWER: "小写字母", CAT_NO_UPPER: "大写字母",
                        CAT_NO_DIGIT: "数字", CAT_NO_SPEC: "特殊字符"}.get(cat, cat)
                _add(findings, "PK2", row, label,
                     f"密码缺{lack}。官方：「密码必须至少包含一个小写字母、一个大写字母、"
                     f"一个数字和一个特殊字符」——四类缺一类，软件根本不让设，"
                     f"不是「强度不够、能用但危险」")

        # ---- PK3 三道版本墙
        if target == OBJ_POU:
            if sw == SW_UNK:
                blind.append(f"第 {row} 行：「软件版本」填的是不确定。"
                             f"V2.8 起的 POU 加密有版本墙，不知道哪一版就判不了")
            elif tgt == TGT_UNK and sw == SW_NEW:
                blind.append(f"第 {row} 行：「目标软件版本」填的是不确定。"
                             f"V2.8 的 POU 加密项目能不能拿到旧版用，取决于目标版本，判不了")
            elif sw == SW_NEW and tgt == TGT_OLD:
                _add(findings, "PK3", row, label,
                     "V2.8 里带密码保护 POU 的项目，官方写死了两条："
                     "「STEP 7-MicroWIN SMART V2.8 中带有密码保护 POU 的项目无法在先前版本的"
                     "STEP 7-MicroWIN SMART 中打开」；「在将 V2.8 中带有密码保护 POU 的项目"
                     "下载到 CPU 后，就无法上传到先前版本的 STEP 7-MicroWIN SMART 中」——"
                     "没有降级办法，旧版软件就是读不了。要么现场统一升到 V2.8，"
                     "要么这个项目别用 V2.8 的 POU 加密")

        # ---- PK4 带锁的块照样能调用
        sym = parse_symptom(r.get("symptom", ""))
        if target == OBJ_POU and sym["lib"] and verdict == VD_BAD:
            _add(findings, "PK4", row, label,
                 "现象是调库或调向导生成的块出问题、结论当成「加密了所以不能用」。"
                 "官方：「西门子公司随编程软件 Micro/WIN SMART 提供的库指令、指令向导生成的"
                 "子程序、中断程序都加了密。加密并不妨碍使用它们」——这些块一直是带锁的，"
                 "调用它们从来没要求过密码。真正的原因在别处（参数、数据类型、调用条件）")

        # ---- PK5 结论与事实
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "PK5", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        stats.append({"row": row, "obj": obj, "target": target})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_cpu = sum(1 for s in stats if s.get("target") == OBJ_CPU)
    n_pou = sum(1 for s in stats if s.get("target") == OBJ_POU)
    n_prj = sum(1 for s in stats if s.get("target") == OBJ_PROJ)
    n_x = len(rows) - n_cpu - n_pou - n_prj
    tail = f" / 前提不成立或没能分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（CPU 密码 {n_cpu} 行 / POU 加密 {n_pou} 行 / "
               f"项目加密 {n_prj} 行{tail}），"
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
        out.append("  CPU 密码在 10~63、POU 密码在 10~32；四类字符都齐；")
        out.append("  V2.8 的 POU 加密项目没有被要求拿到更早的软件上用；")
        out.append("  带锁的块没有被当成不能用。")
        out.append("  注意这只是说这张表填的值自不自洽：密码到底设上没有、")
        out.append("  工程文件打不打得开，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("工程文件与块的加密：三层对象、两种长度、三道版本墙，六条码")
    L.append("")
    L.append("依据：官方《POU加密》materialaggregation_135.html（2025-12-11）、")
    L.append("      《项目加密》materialaggregation_136.html（2024-01-05）")
    L.append("")
    L.append("一、三层保护各保护什么")
    L.append("  CPU 密码    保护 PLC 里的程序与组态（归 security.md）")
    L.append("  项目加密    保护整个工程文件，下次打开要输密码")
    L.append("  POU 加密    保护单个块：主程序、子程序、中断服务程序")
    L.append("  三层不是叠加：CPU 1 级照样能上传，只是上传到的是加密块")
    L.append("")
    L.append("二、两个密码长度不一样")
    L.append("  CPU 密码  10 ~ 63   四类字符各至少一个")
    L.append("  POU 密码  10 ~ 32   四类字符各至少一个")
    L.append("  上界差一倍：31 位对 CPU 合法、对 POU 就超了")
    L.append("  项目加密的长度与字符要求官方那一页没写，不判")
    L.append("")
    L.append("三、POU 加密做了什么")
    L.append("  显示锁标记、不能打开查看内容")
    L.append("  下载到 CPU 再上载后仍保持加密——上传上来带锁是正常的")
    L.append("  库指令与向导生成的子程序/中断本来就加密，加密并不妨碍使用")
    L.append("")
    L.append("四、三道版本墙（V2.8 起）")
    L.append("  V2.8 带 POU 密码的项目，旧版软件打不开")
    L.append("  下载到 CPU 后，无法上传到旧版软件")
    L.append("  保护旧项目要先在 V2.8 里永久删除 POU 密码，再重新加密")
    L.append("")
    L.append("五、六条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  PK0 → PK1 → PK2 → PK3 → PK4 → PK5")
    L.append("  PK0 命中后这一行不再往下判（含 PK5）")
    L.append("  PK1 与 PK2 只对 CPU 密码与 POU 密码判；项目加密只报判不了")
    L.append("  PK4 是 WARN：带锁的块照样能调用")
    L.append("")
    L.append("七、不判什么")
    L.append("  项目加密忘了密码怎么恢复、长度与字符要求：官方没写")
    L.append("  加密强度、对扫描时间与内存的影响：官方没写")
    L.append("  V2.8 之前加密过的项目里那把旧密码是什么：官方只说「永久删除」")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("加密相关的怪现象，按「保护的是哪一层 → 密码本身合不合规 →")
    L.append("版本墙撞没撞 → 是不是把带锁当成不能用」四步排。")
    L.append("")
    L.append("第 1 步：保护对象是哪一层")
    L.append("  PLC 里的程序 → CPU 密码；整个工程文件 → 项目加密；单个块 → POU 加密。")
    L.append("  三层的密码规则不同，问清对象再谈密码。")
    L.append("")
    L.append("第 2 步：密码本身合不合规")
    L.append("  长度：CPU 10~63、POU 10~32；四类字符各至少一个。")
    L.append("  「系统块能设、块属性不让设」多半是长度超了 POU 的上界。→ PK1 / PK2")
    L.append("")
    L.append("第 3 步：版本墙撞没撞")
    L.append("  V2.8 的 POU 加密项目旧版打不开；下载后再上传到旧版也不行。→ PK3")
    L.append("")
    L.append("第 4 步：是不是把带锁当成不能用")
    L.append("  库与向导生成的块本来就带锁，调用不需要密码。→ PK4")
    L.append("")
    L.append("四步都对、现象还在时：只报判不了。密码到底设上没有、工程文件能不能打开，")
    L.append("离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = "设备,保护对象,密码长度,字符类别,软件版本,目标软件版本,现象,结论,备注"

_DEMO = """1号机,CPU密码,16,四类齐,V2.8及以上,同版本或更新,设好了,正常,
2号机,POU加密,33,四类齐,V2.8及以上,同版本或更新,块属性里不让设,有问题,PK1 33 位超 POU 上界 32
3号机,CPU密码,31,四类齐,V2.8及以上,同版本或更新,设好了,正常,31 位对 CPU 与 POU 都合法——不是反例
4号机,POU加密,12,缺特殊,V2.8及以上,同版本或更新,,有问题,PK2 缺特殊字符
5号机,POU加密,16,四类齐,V2.8及以上,更早版本,,有问题,PK3 旧版打不开
6号机,CPU密码,8,缺数字,V2.8及以上,同版本或更新,,有问题,PK1+PK2 太短且缺数字
7号机,POU加密,16,四类齐,V2.8及以上,更早版本,上传到旧版打不开,正常,PK3+PK5
8号机,POU加密,16,四类齐,V2.8及以上,同版本或更新,调库就报错,有问题,PK4 带锁不等于不能用
9号机,POU加密,16,四类齐,V2.8及以上,更早版本,调向导生成的块报错,有问题,PK3+PK4
10号机,项目加密,8,缺数字,V2.8及以上,同版本或更新,,不确定,判不了：项目加密不判长度与字符
11号机,不确定,16,四类齐,V2.8及以上,同版本或更新,,不确定,判不了：对象不知道
12号机,POU加密,不确定,四类齐,V2.8及以上,同版本或更新,,不确定,判不了：长度不知道
13号机,POU加密,16,不确定,V2.8及以上,同版本或更新,,不确定,判不了：类别不知道
,CPU密码,16,四类齐,V2.8及以上,同版本或更新,,正常,PK0 设备名空着
15号机,CPU密码,64,缺大写,V2.8及以上,同版本或更新,,有问题,PK1+PK2 超 CPU 上界且缺大写
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="工程文件与块的加密核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三层对象、两种长度、三道版本墙、六条码与判定先后")
    sub.add_parser("paths", help="四步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本加密清单 CSV")

    p_chk = sub.add_parser("check", help="核对一张加密清单 CSV")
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
