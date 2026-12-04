#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""download_init_check.py —— V3.0 下载项目初始化：下载之后哪些值留得住。

离线只读。读一张现场表（CSV），判「下载完参数全变 0 / 勾了保持怎么还是清零」
这条链断在哪一环。

唯一依据：官方《S7-200 SMART V3.0 下载项目初始化》
materialaggregation_3777（2025-11-28）。

用法：
  python scripts/download_init_check.py map
  python scripts/download_init_check.py paths
  python scripts/download_init_check.py demo
  python scripts/download_init_check.py check 下载表.csv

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

VER_V3 = "V3.0及以上"
VER_V2 = "V2.x及以下"
VER_UNK = "不确定"
VERS = (VER_V3, VER_V2, VER_UNK)

AREA_V = "V区"
AREA_DB = "DB2"
AREA_BOTH = "V区与DB2"
AREA_NONE = "都不是"
AREA_UNK = "不确定"
AREAS = (AREA_V, AREA_DB, AREA_BOTH, AREA_NONE, AREA_UNK)

VRET_YES = "已设"
VRET_NO = "没设"
VRET_NA = "不涉及"
VRET_UNK = "不确定"
VRETS = (VRET_YES, VRET_NO, VRET_NA, VRET_UNK)

DBRET_YES = "已勾"
DBRET_NO = "没勾"
DBRET_NA = "不涉及"
DBRET_UNK = "不确定"
DBRETS = (DBRET_YES, DBRET_NO, DBRET_NA, DBRET_UNK)

OPT_KEEP = "保持上次运行的值"
OPT_INIT = "重新初始化"
OPT_UNK = "不确定"
OPTS = (OPT_KEEP, OPT_INIT, OPT_UNK)

WANT_KEEP = "值不变"
WANT_INIT = "回到初值"
WANT_UNK = "不确定"
WANTS = (WANT_KEEP, WANT_INIT, WANT_UNK)

ACT_SAME = "值没变"
ACT_INIT = "回到初值"
ACT_NOTYET = "还没下"
ACT_UNK = "不确定"
ACTS = (ACT_SAME, ACT_INIT, ACT_NOTYET, ACT_UNK)

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"IV{i}" for i in range(10))
# IV8 判的是「靠没设保持属性来实现回到初值」，这一次结果是对的，隐患在以后，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["IV8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "IV0": "认不出 / 填错（版本、要保住的区、两个保持、下载选项、期望、实际结果、结论）",
    "IV1": "软件不是 V3.0 及以上，却按「用户变量区保持变量」这一套填",
    "IV2": "要保住 V 区，但系统块里没设保持范围（或填了不涉及）",
    "IV3": "要保住 DB2，但全局变量表里没勾保持（或填了不涉及）",
    "IV4": "下载选的是「重新初始化」，却期望值不变",
    "IV5": "涉及的区都设了保持、下载也选了保持，却期望回到初值",
    "IV6": "四项都对、期望值不变，实际却回到初值",
    "IV7": "要保住的区填「都不是」，却期望值不变",
    "IV8": "靠「没设保持属性」来实现「回到初值」（结果对、原因不对）",
    "IV9": "结论写正常，但实际结果与期望不符、或这一行有原因",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不连 CPU、不读工程、不代替下载",
    "官方这一页只写 V3.0 改成什么样，V2.x 三个勾选块各自不勾的后果本包没有依据，不跨版本外推",
    "M 区、定时器、计数器、HSC 当前值的跨下载保持不在这一项管辖范围内，官方明说只对 V 与 DB2 有效",
    "保持范围怎么划、能划几段、覆盖哪些地址，归系统块与 store-range.md，本包不判",
    "DB2 区多大、能放多少变量归 store-range.md 与 store_check.py",
    "菜单里的清除存储区与存储卡恢复出厂归 clear-plc.md 与 memcard.md，不是下载",
    "下载后程序不跑、通讯不通这类别的问题不在这里判，这里只看值",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "CPU", "机器"),
    "ver": ("ver", "软件版本", "编程软件版本", "软件", "版本"),
    "area": ("area", "要保住的区", "区", "存储区", "哪个区", "涉及的区"),
    "vret": ("vret", "V区保持范围", "V区保持", "V区", "V区设置"),
    "dbret": ("dbret", "DB2保持勾选", "DB2保持", "DB2", "DB2勾选"),
    "opt": ("opt", "下载选项", "下载时选的", "下载方式", "选项"),
    "want": ("want", "期望", "期望结果", "想要的结果"),
    "actual": ("actual", "实际结果", "下载后实际", "实测结果", "结果"),
    "verdict": ("verdict", "结论", "判断", "诊断结论"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper()


def _unk(t: str) -> bool:
    return t in ("不确定", "未知", "不知道", "?", "？")


# ---------------------------------------------------------------- 解析
def parse_ver(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "软件版本为空"
    if _unk(t):
        return VER_UNK, None
    # 「以下」先判：「V2.x及以下」里也含 V2，「V3.0及以上」不含以下，但先判否定更稳
    if "以下" in t or "低于" in t or "不到" in t or "小于" in t or "旧" in t:
        return VER_V2, None
    if "及以上" in t or "以上" in t or "满足" in t or "够" in t:
        return VER_V3, None
    if "V3" in t or "3.0" in t or "3.1" in t or "3.2" in t or "3.3" in t:
        return VER_V3, None
    if "V2" in t or "2." in t:
        return VER_V2, None
    return None, f"软件版本「{raw}」认不出（V3.0及以上 / V2.x及以下）"


def parse_area(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "要保住的区为空"
    if _unk(t):
        return AREA_UNK, None
    # 否定先判：「都不是」里含着「都」
    if "都不是" in t or "都不" in t or "没有" in t or "无关" in t or "不保" in t:
        return AREA_NONE, None
    # 两个区都涉及，先于单区判：「V区与DB2」里同时含着 V区 与 DB2
    if "与" in t or "和" in t or "两者" in t or "都" in t or "两个" in t or "、" in t or "," in t:
        return AREA_BOTH, None
    if "DB2" in t or "DB" in t:
        return AREA_DB, None
    if "V区" in t or t.startswith("V") or "变量区" in t:
        return AREA_V, None
    return None, f"要保住的区「{raw}」认不出（V区 / DB2 / V区与DB2 / 都不是）"


def parse_vret(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "V区保持范围为空"
    if _unk(t):
        return VRET_UNK, None
    if "不涉及" in t or "无关" in t:
        return VRET_NA, None
    # 否定先判：「没设」与「已设」都含「设」
    if "没设" in t or "未设" in t or "没配" in t or "未配" in t or "没有" in t or "无" in t:
        return VRET_NO, None
    if "已设" in t or "设了" in t or "设好" in t or "有" in t:
        return VRET_YES, None
    return None, f"V区保持范围「{raw}」认不出（已设 / 没设 / 不涉及）"


def parse_dbret(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "DB2 保持勾选为空"
    if _unk(t):
        return DBRET_UNK, None
    if "不涉及" in t or "无关" in t:
        return DBRET_NA, None
    # 否定先判：「没勾」与「已勾」都含「勾」
    if "没勾" in t or "未勾" in t or "没选" in t or "未选" in t or "没有" in t:
        return DBRET_NO, None
    if "已勾" in t or "勾了" in t or "勾选" in t or "有" in t:
        return DBRET_YES, None
    return None, f"DB2 保持勾选「{raw}」认不出（已勾 / 没勾 / 不涉及）"


def parse_opt(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "下载选项为空"
    if _unk(t):
        return OPT_UNK, None
    # 「重新初始化」先判：它不含「保持」，但「不保持」这种写法要先被排除
    if "重新" in t or "初始化" in t:
        return OPT_INIT, None
    if "保持" in t or "上次" in t or "留住" in t or "保留" in t:
        return OPT_KEEP, None
    return None, f"下载选项「{raw}」认不出（保持上次运行的值 / 重新初始化）"


def parse_want(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "期望为空"
    if _unk(t):
        return WANT_UNK, None
    # 「回到初值」先判：「值不变」不含这些词，但「初始化」与「保持」不冲突，先判更具体的一侧
    if "回到初值" in t or "初值" in t or "清零" in t or "复位" in t or "初始化" in t or "变回" in t:
        return WANT_INIT, None
    if "不变" in t or "没变" in t or "留住" in t or "保持" in t or "保留" in t:
        return WANT_KEEP, None
    return None, f"期望「{raw}」认不出（值不变 / 回到初值）"


def parse_actual(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "实际结果为空"
    if _unk(t):
        return ACT_UNK, None
    if "还没下" in t or "没下" in t or "未下" in t or "没试" in t or "还没" in t:
        return ACT_NOTYET, None
    # 「回到初值」先判：「值没变」里也有「没」
    if "回到初值" in t or "初值" in t or "清零" in t or "复位" in t or "变回" in t:
        return ACT_INIT, None
    if "没变" in t or "不变" in t or "一样" in t or "留住了" in t:
        return ACT_SAME, None
    return None, f"实际结果「{raw}」认不出（值没变 / 回到初值 / 还没下）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if t in ("正常", "OK", "没问题", "已解决"):
        return "正常", None
    if "不确定" in t or "判不了" in t or _unk(t):
        return "不确定", None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有风险" in t or "有问题" in t or "异常" in t:
        return "有风险", None
    if "正常" in t:
        return "正常", None
    return None, f"结论「{raw}」认不出（正常 / 有风险 / 不确定）"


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
    header = reader[0]
    pos = _pick(header)
    need = ("obj", "ver", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "ver": "软件版本", "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_obj"] = _s(r.get("obj")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    return f"第 {r['_row']} 行（{r.get('_obj') or '?'}）"


def _add(findings: list, code: str, where: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        ver, ver_err = parse_ver(r.get("ver"))
        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- IV0 认不出：版本与结论是必需的，空着也算
        if ver is None or verdict is None:
            _add(findings, "IV0", where,
                 ver_err or verdict_err or "认不出")
            continue

        area, area_err = parse_area(r.get("area"))
        vret, vret_err = parse_vret(r.get("vret"))
        dbret, dbret_err = parse_dbret(r.get("dbret"))
        opt, opt_err = parse_opt(r.get("opt"))
        want, want_err = parse_want(r.get("want"))
        actual, actual_err = parse_actual(r.get("actual"))

        # 列里填了认不出的词也归 IV0；空着不算填错
        bad = None
        for msg in (area_err, vret_err, dbret_err, opt_err, want_err, actual_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # IV0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "IV0", where, bad)
            continue

        before = len(findings)
        mismatch = False

        # ---- IV1 软件版本不是 V3.0 及以上
        if ver == VER_V2:
            _add(findings, "IV1", where,
                 "软件版本不是 V3.0 及以上。官方：V3.0 在下载项目页面去掉了程序块、"
                 "数据块和系统块选项，增加了用户变量区保持变量选项——这一项是 V3.0 才有的。"
                 "V2.x 的下载页是三个勾选块，问的是「下哪些内容」，不是「下完值怎么办」。"
                 "本包对这一套判据只有 V3.0 及以上的官方依据，不跨版本外推")
        elif ver == VER_UNK:
            blind.append(f"{where}：软件版本填的是「不确定」或没填，"
                         f"判不出这一行该按 V3.0 还是 V2.x 的下载页来看")

        # V3.0 及以上的判据链（版本不确定时不判，版本是 V2.x 时也不判）
        if ver == VER_V3:
            # ---- IV7 区填「都不是」却期望值不变
            if area is None or area == AREA_UNK:
                blind.append(f"{where}：要保住的区填的是「不确定」或没填，"
                             f"判不出该查 V 区还是 DB2")
            elif area == AREA_NONE:
                if want == WANT_KEEP:
                    _add(findings, "IV7", where,
                         "要保住的区填的是「都不是」，却期望下载后值不变。"
                         "这一项官方明说「仅对 V 和 DB2 的保持范围有效」——"
                         "两个区都不涉及，就没有任何东西被这一项保护，"
                         "下载后该初始化的照旧初始化")
            else:
                area_v = area in (AREA_V, AREA_BOTH)
                area_db = area in (AREA_DB, AREA_BOTH)

                # ---- IV2 / IV3 两个资格
                v_ok, v_known = True, True
                if area_v:
                    if vret is None or vret == VRET_UNK:
                        v_ok = v_known = False
                        blind.append(f"{where}：V 区保持范围填的是「不确定」或没填，"
                                     f"判不出 V 区的值有没有资格被留住")
                    elif vret == VRET_YES:
                        v_ok = True
                    else:
                        v_ok = False
                        if want == WANT_KEEP:
                            _add(findings, "IV2", where,
                                 "要保住 V 区，但系统块里没设保持范围"
                                 + ("（这一格填的是「不涉及」，与「要保住 V 区」自相矛盾）"
                                    if vret == VRET_NA else "")
                                 + "。官方要留住的 V 区地址必须先在系统块里设好保持范围；"
                                 "注意不是整个 V 区都保得住，只有落在范围里的地址才保得住")

                db_ok, db_known = True, True
                if area_db:
                    if dbret is None or dbret == DBRET_UNK:
                        db_ok = db_known = False
                        blind.append(f"{where}：DB2 保持勾选填的是「不确定」或没填，"
                                     f"判不出 DB2 的值有没有资格被留住")
                    elif dbret == DBRET_YES:
                        db_ok = True
                    else:
                        db_ok = False
                        if want == WANT_KEEP:
                            _add(findings, "IV3", where,
                                 "要保住 DB2，但全局变量表里没勾保持"
                                 + ("（这一格填的是「不涉及」，与「要保住 DB2」自相矛盾）"
                                    if dbret == DBRET_NA else "")
                                 + "。官方要留住 DB2 的值，得在全局变量表里定义 DB2 区域变量"
                                 "并勾选保持复选框；只勾下载页那一项不管用")

                all_set = v_ok and db_ok
                all_known = v_known and db_known

                # ---- IV4 选重新初始化却期望值不变
                if opt is None or opt == OPT_UNK:
                    blind.append(f"{where}：下载选项填的是「不确定」或没填，"
                                 f"判不出这次下载选的是保持还是重新初始化")
                elif opt == OPT_INIT and want == WANT_KEEP:
                    _add(findings, "IV4", where,
                         "下载选的是「重新初始化」，却期望值不变。官方原话是："
                         "「下载时选择重新初始化，对于设置了保持属性的 DB2 和 V 区地址，"
                         "也将被重置初始化。」注意「也将」两个字——它不是「只清没设保持的」，"
                         "而是连设了保持的一起清。想让保持区留住，这一项必须选「保持上次运行的值」")

                if want is None or want == WANT_UNK:
                    blind.append(f"{where}：期望填的是「不确定」或没填，"
                                 f"判不出这次下载想要什么结果")
                elif all_known:
                    # ---- IV5 / IV8 期望回到初值
                    if want == WANT_INIT and opt == OPT_KEEP:
                        if all_set:
                            _add(findings, "IV5", where,
                                 "涉及的区都设了保持、下载也选了「保持上次运行的值」，"
                                 "却期望回到初值——这两件事是对着干的。官方：勾了保持、"
                                 "且地址有保持属性时，下载后保持下载之前的值不变。"
                                 "要真的回到初值，下载选项得选「重新初始化」")
                        else:
                            _add(findings, "IV8", where,
                                 "期望回到初值，结果也确实会回到初值——但不是因为你选对了，"
                                 "而是因为涉及的区里至少有一个没设保持属性。官方："
                                 "「对于没有设置保持属性的 DB2 和 V 区地址，即使选择保持上次"
                                 "运行的值，下载后也会被初始化。」这次碰巧对了，"
                                 "哪天给它们设上保持属性，同样的操作就会把值留住，"
                                 "而你以为它会清",
                                 sev="WARN")

                    # ---- IV6 期望值不变、四项都对，实际却回到初值
                    if want == WANT_KEEP and opt == OPT_KEEP and all_set:
                        if actual is None or actual == ACT_UNK:
                            blind.append(f"{where}：实际结果填的是「不确定」或没填，"
                                         f"判不出这次下载到底把值动了没有")
                        elif actual == ACT_INIT:
                            _add(findings, "IV6", where,
                                 "四项都对——V 区设了保持范围、DB2 勾了保持、下载选了"
                                 "「保持上次运行的值」、期望值不变，实际却回到初值。"
                                 "说明还有东西没覆盖到：检查保持范围是不是真的包含你关心的"
                                 "那几个地址（不是整个 V 区都保得住），"
                                 "以及那些值是不是被程序在启动时又写了一遍")

        # ---- IV9 对账
        # 「期望」与「实际」是两套词表（值不变 / 值没变），先归一成语义再比，
        # 否则字面不同会把干净行判成不符
        def _sem(v: str | None) -> str | None:
            if v in (WANT_KEEP, ACT_SAME):
                return "keep"
            if v in (WANT_INIT, ACT_INIT):
                return "init"
            return None

        sw, sa = _sem(want), _sem(actual)
        mismatch = bool(sw and sa and sw != sa)
        if verdict == "正常" and (len(findings) > before or mismatch):
            _add(findings, "IV9", where,
                 "结论写的是「正常」，但这一行要么有上面列出的原因，"
                 "要么实际结果与期望不符。下载把值动了不是正常状态，"
                 "先把结论改成有风险再往下查")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这张表填的这一条链是通的：")
        out.append("  V3.0 及以上；要保住的区落在 V 与 DB2 之内；V 区在系统块里设了保持范围、"
                   "DB2 在全局变量表里勾了保持；下载时选的是「保持上次运行的值」。")
        out.append("  注意这只是说表里填的对得上：官方这一项仅对 V 和 DB2 的保持范围有效，"
                   "M 区、定时器、计数器、HSC 当前值不在它的管辖范围内。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("V3.0 下载项目初始化：下载之后哪些值留得住，十条码")
    L.append("")
    L.append("依据：官方《S7-200 SMART V3.0 下载项目初始化》"
             "materialaggregation_3777（2025-11-28）")
    L.append("")
    L.append("一、V3.0 改了什么")
    L.append("  去掉了程序块、数据块、系统块三个勾选块")
    L.append("  增加了「用户变量区保持变量」一项")
    L.append("  两个问法不一样：前者问「下哪些内容」，后者问「下完值怎么办」")
    L.append("")
    L.append("二、这一项只管两个区")
    L.append("  官方：用户变量区保持变量选项功能仅对 V 和 DB2 的保持范围有效。")
    L.append("  M 区、定时器、计数器、HSC 当前值都不在这一项管辖范围内。")
    L.append("")
    L.append("三、要留住值，三件事缺一不可")
    L.append("  DB2：全局变量表里定义 DB2 区域变量并勾选保持复选框")
    L.append("  V 区：系统块里设置保持范围（不是整个 V 区都保得住）")
    L.append("  下载：勾选「保持上次运行的值」")
    L.append("")
    L.append("四、两个选项的真实差别")
    L.append("  保持上次运行的值 -> 有资格的值留住，没资格的初始化")
    L.append("  重新初始化       -> 全部初始化，设了保持的也一起清")
    L.append("")
    L.append("五、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  IV0 -> IV1 -> IV2 -> IV3 -> IV4 -> IV5 -> IV6 -> IV7 -> IV8 -> IV9")
    L.append("  IV2 与 IV4 可以同时命中（两处都得改）；")
    L.append("  IV5 与 IV8 互斥：前者是「都设了保持所以留住了、期望落空」，")
    L.append("  后者是「都没设保持所以清掉了、期望达成但原因不对」。")
    L.append("")
    L.append("七、表要哪些列")
    L.append("  设备、软件版本、要保住的区、V区保持范围、DB2保持勾选、下载选项、")
    L.append("  期望、实际结果、结论、备注")
    L.append("  必需：设备、软件版本、结论。其余按情况填，填了才判。")
    L.append("  软件版本写「V3.0及以上 / V2.x及以下」；")
    L.append("  要保住的区写「V区 / DB2 / V区与DB2 / 都不是」；")
    L.append("  V区保持范围写「已设 / 没设 / 不涉及」；DB2保持勾选写「已勾 / 没勾 / 不涉及」；")
    L.append("  下载选项写「保持上次运行的值 / 重新初始化」；")
    L.append("  期望写「值不变 / 回到初值」；实际结果写「值没变 / 回到初值 / 还没下」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("下载后值没留住的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先确认软件是 V3.0 及以上")
    L.append("  V3.0 才有「用户变量区保持变量」这一项；V2.x 的下载页是三个勾选块。")
    L.append("  能排除：拿 V3.0 的说法去解释 V2.x 的现象这一类。")
    L.append("")
    L.append("二、确认要留住的是不是 V 区或 DB2")
    L.append("  官方：这一项仅对 V 和 DB2 的保持范围有效。")
    L.append("  能排除：想靠它保住 M 区、定时器、计数器、HSC 当前值这一类。")
    L.append("")
    L.append("三、V 区：系统块里设了保持范围没有")
    L.append("  不是整个 V 区都保得住，只有落在范围里的地址才保得住。")
    L.append("  能排除：范围没设、或者设了但不含那几个字节这一类。")
    L.append("")
    L.append("四、DB2：全局变量表里勾了保持没有")
    L.append("  要定义 DB2 区域变量并勾选保持复选框。")
    L.append("  能排除：只勾了下载页、属性没设这一类——官方明说没设属性的会被初始化。")
    L.append("")
    L.append("五、下载页选的是哪一个")
    L.append("  「重新初始化」连设了保持的一起清，这是最容易被当成「清非保持区」的一项。")
    L.append("  能排除：选错选项这一类，也是「我勾了保持怎么还清零」的另一个答案。")
    L.append("")
    L.append("顺序为什么不能反：第一步判「这一套说法适不适用」，第二步判「这个区管不管」，")
    L.append("第三步到第四步判「值有没有资格被留住」，第五步判「这一次有没有让它留住」。")
    L.append("前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,软件版本,要保住的区,V区保持范围,DB2保持勾选,下载选项,"
                "期望,实际结果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []

    def add(obj, ver, area, vret, dbret, opt, want, actual, verdict, note):
        R.append([obj, ver, area, vret, dbret, opt, want, actual, verdict, note])

    # ---- 干净行（三行）
    add("设备A", "V3.0及以上", "V区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "正常", "V 区设了范围、下载选了保持")
    add("设备B", "V3.0及以上", "DB2", "不涉及", "已勾", "保持上次运行的值",
        "值不变", "值没变", "正常", "DB2 勾了保持")
    add("设备C", "V3.0及以上", "V区与DB2", "已设", "已勾", "重新初始化",
        "回到初值", "回到初值", "正常", "要清就选重新初始化，对得上")

    # ---- IV0 认不出（三行）
    add("设备D", "新版本", "V区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "有风险", "IV0：软件版本认不出")
    add("设备E", "V3.0及以上", "M区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "有风险", "IV0：要保住的区认不出")
    add("设备F", "V3.0及以上", "V区", "已设", "不涉及", "随便选的",
        "值不变", "值没变", "有风险", "IV0：下载选项认不出")

    # ---- IV1 不是 V3.0（两行）
    add("设备G", "V2.8", "V区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV1：V2.x 没有这一项")
    add("设备H", "V2.x及以下", "DB2", "不涉及", "已勾", "重新初始化",
        "值不变", "回到初值", "有风险", "IV1：V2.x 下载页是三个勾选块")

    # ---- IV2 V 区没设保持范围（两行）
    add("设备I", "V3.0及以上", "V区", "没设", "不涉及", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV2：系统块里没设保持范围")
    add("设备J", "V3.0及以上", "V区与DB2", "没设", "已勾", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV2：V 区没设，DB2 设了也没用")

    # ---- IV3 DB2 没勾保持（两行）
    add("设备K", "V3.0及以上", "DB2", "不涉及", "没勾", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV3：全局变量表里没勾保持")
    add("设备L", "V3.0及以上", "V区与DB2", "已设", "没勾", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV3：DB2 没勾")

    # ---- IV4 选重新初始化却期望值不变（两行）
    add("设备M", "V3.0及以上", "V区", "已设", "不涉及", "重新初始化",
        "值不变", "回到初值", "有风险", "IV4：选重新初始化，设了保持也清")
    add("设备N", "V3.0及以上", "V区与DB2", "已设", "已勾", "重新初始化",
        "值不变", "回到初值", "有风险", "IV4：核弹选项")

    # ---- IV5 都设了却期望回初值（两行）
    add("设备O", "V3.0及以上", "V区", "已设", "不涉及", "保持上次运行的值",
        "回到初值", "值没变", "有风险", "IV5：设了保持就不会回初值")
    add("设备P", "V3.0及以上", "V区与DB2", "已设", "已勾", "保持上次运行的值",
        "回到初值", "值没变", "有风险", "IV5：期望与设置对着干")

    # ---- IV6 都对却还是回初值（两行）
    add("设备Q", "V3.0及以上", "V区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV6：保持范围不含那几个字节")
    add("设备R", "V3.0及以上", "V区与DB2", "已设", "已勾", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV6：程序启动时又写了一遍")

    # ---- IV7 区填都不是（两行）
    add("设备S", "V3.0及以上", "都不是", "不涉及", "不涉及", "保持上次运行的值",
        "值不变", "回到初值", "有风险", "IV7：两个区都不涉及，没东西被保护")
    add("设备T", "V3.0及以上", "都不是", "已设", "已勾", "保持上次运行的值",
        "值不变", "值没变", "有风险", "IV7：说都不是，却填了已设已勾")

    # ---- IV8 靠没设属性实现清零（两行）
    add("设备U", "V3.0及以上", "V区", "没设", "不涉及", "保持上次运行的值",
        "回到初值", "回到初值", "有风险", "IV8：碰巧清了，不是设置对")
    add("设备V", "V3.0及以上", "V区与DB2", "已设", "没勾", "保持上次运行的值",
        "回到初值", "回到初值", "有风险", "IV8：DB2 没勾所以清了")

    # ---- IV9 结论写正常但有原因（两行）
    add("设备W", "V3.0及以上", "V区", "没设", "不涉及", "保持上次运行的值",
        "值不变", "回到初值", "正常", "IV9：明明没设范围却写正常")
    add("设备X", "V3.0及以上", "V区与DB2", "已设", "已勾", "重新初始化",
        "值不变", "回到初值", "正常", "IV9：明明选了重新初始化却写正常")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", "V区", "已设", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "有风险", "版本不确定")
    add("设备Z", "V3.0及以上", "不确定", "已设", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "有风险", "区不确定")
    add("设备AA", "V3.0及以上", "V区", "不确定", "不涉及", "保持上次运行的值",
        "值不变", "值没变", "有风险", "V 区保持范围不确定")
    add("设备AB", "V3.0及以上", "DB2", "不涉及", "不确定", "保持上次运行的值",
        "值不变", "值没变", "有风险", "DB2 勾选不确定")
    add("设备AC", "V3.0及以上", "V区", "已设", "不涉及", "不确定",
        "值不变", "值没变", "有风险", "下载选项不确定")
    return R


def _demo_csv() -> str:
    buf = io.StringIO()
    buf.write(_DEMO_HEADER + "\n")
    for row in _demo_rows():
        buf.write(",".join(row) + "\n")
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="V3.0 下载项目初始化：下载之后哪些值留得住的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="V3.0 改了什么、三件事、十条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场下载表")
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
        sys.stdout.write(_demo_csv())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, rows))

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
