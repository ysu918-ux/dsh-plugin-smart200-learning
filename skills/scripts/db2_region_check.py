#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""db2_region_check.py —— DB2 区：1 MB 怎么分、谁能访问、强制上限 128。

离线只读。读一张现场表（CSV），判「程序里写 DB2W0 编译报错 / HMI 按 DB2 地址填读不到 /
就强制了十几个变量怎么说超了」这条链断在哪一环。

唯一依据：官方《S7-200 SMART V3.0 数据块 (DB) 编辑器介绍》
materialaggregation_3793（2025-12-08）。

用法：
  python scripts/db2_region_check.py map
  python scripts/db2_region_check.py paths
  python scripts/db2_region_check.py demo
  python scripts/db2_region_check.py check DB2表.csv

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

PL_SYM = "程序里符号寻址"
PL_ABS = "程序里绝对地址"
PL_NA = "程序不访问"
PL_UNK = "不确定"
PLS = (PL_SYM, PL_ABS, PL_NA, PL_UNK)

HM_ABS = "HMI绝对地址"
HM_SYM = "HMI符号"
HM_V = "HMI用V区地址"
HM_NA = "没有HMI"
HM_UNK = "不确定"
HMS = (HM_ABS, HM_SYM, HM_V, HM_NA, HM_UNK)

ZONE_RW = "前896KB读写区"
ZONE_RO = "后128KB只读区"
ZONE_BOTH = "两边都有"
ZONE_UNK = "不确定"
ZONES = (ZONE_RW, ZONE_RO, ZONE_BOTH, ZONE_UNK)

WR_YES = "要写"
WR_RO = "只读"
WR_UNK = "不确定"
WRS = (WR_YES, WR_RO, WR_UNK)

FM_CHART = "状态图表里强制"
FM_PROG = "程序里用指令强制"
FM_NA = "没强制"
FM_UNK = "不确定"
FMS = (FM_CHART, FM_PROG, FM_NA, FM_UNK)

RES_OK = "一切正常"
RES_PLC = "程序报错"
RES_HMI = "HMI读不到"
RES_WRITE = "写不进去"
RES_FORCE = "强制报错"
RES_NOTYET = "还没试"
RES_UNK = "不确定"
RESULTS = (RES_OK, RES_PLC, RES_HMI, RES_WRITE, RES_FORCE, RES_NOTYET, RES_UNK)

VERDICTS = ("正常", "有风险", "不确定")

TOTAL_KB = 1024      # 1 MB
RW_KB = 896          # 前 896 KB 读/写
RO_KB = 128          # 后 128 KB 只读
MAX_FORCES = 128

CHECK_CODES = tuple(f"BK{i}" for i in range(10))
# BK7 判的是「想在程序里强制」，这是认知问题不是缺陷，现场多半已改用置位，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["BK7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "BK0": "认不出 / 填错（版本、程序访问、HMI 访问、区段、读写意图、占用、强制数、强制位置、结果、结论）",
    "BK1": "软件不是 V3.0 及以上，却按 DB2 这一套填",
    "BK2": "程序里用绝对地址访问 DB2",
    "BK3": "HMI 用符号访问 DB2",
    "BK4": "要写的变量落在后 128 KB 只读区",
    "BK5": "DB2 占用超过 1024 KB（1 MB）",
    "BK6": "强制的基本类型个数超过 128",
    "BK7": "想在程序里强制（程序里没有强制指令）",
    "BK8": "HMI 用 V 区地址访问 DB2 变量（读不到）",
    "BK9": "结论写正常，但这一行有原因、或结果不是「一切正常」",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不启动 Micro/WIN SMART、不读工程、不编译",
    "官方这一页只写 V3.0 新增 DB2，V2.x 的替代做法本包没有依据，不编",
    "DB2 内部偏移怎么分配官方这一页未写，不判具体落点",
    "后 128 KB 只读区是给谁用的官方未写，不判用途",
    "HMI 侧地址的具体书写格式官方只给图，不判写法",
    "强制会不会影响扫描周期、会不会踩别的变量官方未写，不判",
    "V 区多大、M 区上限多少归 store-range.md 与 store_check.py",
    "八项前置条件都对、结果却不对时不出结论，只报判不了",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "工程", "工程名"),
    "ver": ("ver", "软件版本", "编程软件版本", "软件", "版本"),
    "pl": ("pl", "程序访问方式", "程序怎么访问", "程序访问", "程序里"),
    "hm": ("hm", "HMI访问方式", "HMI怎么访问", "HMI访问", "HMI"),
    "zone": ("zone", "变量所在区段", "所在区段", "区段", "落在哪"),
    "write": ("write", "要写还是只读", "读写意图", "要写吗", "读写"),
    "kb": ("kb", "DB2占用KB", "占用KB", "占用", "DB2占用"),
    "forces": ("forces", "强制个数", "强制数", "强制了多少"),
    "fm": ("fm", "强制在哪做", "强制方式", "在哪强制"),
    "result": ("result", "结果", "实际结果", "现象"),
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
    # 「以下」先判：「V3.0以下」里也含 3.0
    if "以下" in t or "低于" in t or "不到" in t or "小于" in t or "旧" in t:
        return VER_V2, None
    if "及以上" in t or "以上" in t or "满足" in t or "够" in t:
        return VER_V3, None
    if "V3" in t or "3.0" in t or "3.1" in t or "3.2" in t or "3.3" in t:
        return VER_V3, None
    if "V2" in t or "2." in t:
        return VER_V2, None
    return None, f"软件版本「{raw}」认不出（V3.0及以上 / V2.x及以下）"


def parse_pl(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "程序访问方式为空"
    if _unk(t):
        return PL_UNK, None
    if "不访问" in t or "不涉及" in t or "没用" in t or "没有程序" in t:
        return PL_NA, None
    # 绝对先判：它是错的一侧
    if "绝对" in t or "直接写" in t or "硬写" in t:
        return PL_ABS, None
    if "符号" in t:
        return PL_SYM, None
    return None, f"程序访问方式「{raw}」认不出（程序里符号寻址 / 程序里绝对地址 / 程序不访问）"


def parse_hm(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "HMI访问方式为空"
    if _unk(t):
        return HM_UNK, None
    if "没有" in t or "无HMI" in t or "不涉及" in t or "没HMI" in t:
        return HM_NA, None
    # V 区地址先判：它是「读错地方」那一侧，且文案里也可能带「地址」二字
    if "V区" in t or "VW" in t or "VD" in t or "V变量" in t:
        return HM_V, None
    if "符号" in t:
        return HM_SYM, None
    if "绝对" in t:
        return HM_ABS, None
    return None, f"HMI访问方式「{raw}」认不出（HMI绝对地址 / HMI符号 / HMI用V区地址 / 没有HMI）"


def parse_zone(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "变量所在区段为空"
    if _unk(t):
        return ZONE_UNK, None
    # 两边先判：它同时含着「896」与「128」
    if "两边" in t or "都有" in t or "两段" in t or "全部" in t:
        return ZONE_BOTH, None
    # 只读先判：它是危险的一侧
    if "只读" in t or "后128" in t or "后 128" in t or "128" in t:
        return ZONE_RO, None
    if "读写" in t or "前896" in t or "896" in t:
        return ZONE_RW, None
    return None, f"变量所在区段「{raw}」认不出（前896KB读写区 / 后128KB只读区 / 两边都有）"


def parse_write(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "要写还是只读为空"
    if _unk(t):
        return WR_UNK, None
    if "只读" in t or "不写" in t or "读就" in t:
        return WR_RO, None
    if "要写" in t or "写" in t or "改" in t:
        return WR_YES, None
    return None, f"要写还是只读「{raw}」认不出（要写 / 只读）"


def parse_kb(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "DB2占用为空"
    if _unk(t) or "不涉及" in t or "没占用" in t:
        return None, "DB2占用为空"
    m = re.search(r"[\d.]+", t)
    if not m:
        return None, f"DB2占用「{raw}」里没有数字"
    try:
        v = float(m.group(0))
    except ValueError:
        return None, f"DB2占用「{raw}」不是数字"
    if "MB" in t:
        v *= 1024
    return int(round(v)), None


def parse_forces(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "").replace(",", "")
    if not t:
        return None, "强制个数为空"
    if _unk(t) or "不涉及" in t or "没强制" in t:
        return None, "强制个数为空"
    m = re.search(r"\d+", t)
    if not m:
        return None, f"强制个数「{raw}」里没有数字"
    return int(m.group(0)), None


def parse_fm(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "强制在哪做为空"
    if _unk(t):
        return FM_UNK, None
    if "没强制" in t or "不涉及" in t or "没做" in t or "没强制过" in t:
        return FM_NA, None
    # 「程序状态」也是合法的调试界面，先于「程序」判
    if "程序状态" in t or "状态图表" in t or "图表" in t:
        return FM_CHART, None
    if "程序" in t or "指令" in t or "代码里" in t:
        return FM_PROG, None
    return None, f"强制在哪做「{raw}」认不出（状态图表里强制 / 程序里用指令强制 / 没强制）"


def parse_result(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结果为空"
    if _unk(t):
        return RES_UNK, None
    if "还没试" in t or "没试" in t or "没做过" in t or "还没做" in t:
        return RES_NOTYET, None
    if "强制" in t:
        return RES_FORCE, None
    if "写不进" in t or "写不了" in t or "写不进去" in t:
        return RES_WRITE, None
    if "HMI" in t and ("读不到" in t or "读不出" in t or "没有" in t):
        return RES_HMI, None
    if "读不到" in t or "读不出" in t:
        return RES_HMI, None
    if "编译" in t or "报错" in t:
        return RES_PLC, None
    if "一切正常" in t or "正常" in t or "成功" in t or "能用" in t:
        return RES_OK, None
    return None, f"结果「{raw}」认不出（一切正常 / 程序报错 / HMI读不到 / 写不进去 / 强制报错 / 还没试）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if t in ("正常", "OK", "没问题", "已解决"):
        return "正常", None
    if "判不了" in t or _unk(t):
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
    need = ("obj", "pl", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "pl": "程序访问方式", "verdict": "结论"}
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

        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- BK0 认不出：结论是必需的，空着也算
        if verdict is None:
            _add(findings, "BK0", where, verdict_err or "认不出")
            continue

        ver, ver_err = parse_ver(r.get("ver"))
        pl, pl_err = parse_pl(r.get("pl"))
        hm, hm_err = parse_hm(r.get("hm"))
        zone, zone_err = parse_zone(r.get("zone"))
        write, write_err = parse_write(r.get("write"))
        kb, kb_err = parse_kb(r.get("kb"))
        forces, forces_err = parse_forces(r.get("forces"))
        fm, fm_err = parse_fm(r.get("fm"))
        result, result_err = parse_result(r.get("result"))

        # 列里填了认不出的词也归 BK0；空着不算填错
        bad = None
        for msg in (ver_err, pl_err, hm_err, zone_err, write_err, kb_err,
                    forces_err, fm_err, result_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # BK0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "BK0", where, bad)
            continue

        before = len(findings)
        blind_before = len(blind)

        # ---- BK1 版本
        if ver is None or ver == VER_UNK:
            blind.append(f"{where}：软件版本填的是「不确定」或没填，"
                         f"判不出这一行该按 V3 还是 V2.x 来看")
        elif ver == VER_V2:
            _add(findings, "BK1", where,
                 "软件版本不是 V3.0 及以上。官方原话：「S7-200 SMART V3.0新增了基于可编程"
                 "变量的DB2用户存储区域。」V2.x 没有这个区——"
                 "在 V2 工程里写 DB2 不是「地址越界」，是这个区压根不存在")

        if ver == VER_V3:
            # ---- BK2 程序里绝对地址
            if pl is None or pl == PL_UNK:
                blind.append(f"{where}：程序访问方式填的是「不确定」或没填，"
                             f"判不出程序里用的是符号还是绝对地址")
            elif pl == PL_ABS:
                _add(findings, "BK2", where,
                     "程序里用绝对地址访问 DB2。官方原话：「在PLC编程中，只能使用符号寻址"
                     "来访问DB2。」V 区可以写 VW100，DB2 不行——"
                     "程序里必须用变量名，由软件在编译时翻译成 DB2 里的实际地址。"
                     "「写 DB2W0 编译报错」不是软件有 bug")

            # ---- BK3 / BK8 HMI 侧
            if hm is None or hm == HM_UNK:
                blind.append(f"{where}：HMI 访问方式填的是「不确定」或没填，"
                             f"判不出 HMI 那边用的是绝对地址、符号还是 V 区地址")
            elif hm == HM_SYM:
                _add(findings, "BK3", where,
                     "HMI 用符号访问 DB2。官方原话：「PLC与 HMI 通信时，必须使用绝对寻址"
                     "来访问DB2区域。」这一条和程序侧正好相反：程序里必须符号，"
                     "HMI 上必须绝对。只记一条就会在另一头翻车")
            elif hm == HM_V:
                _add(findings, "BK8", where,
                     "HMI 上用 V 区地址访问 DB2 变量。DB2 的变量不在 V 区里——"
                     "用 VW100 这类地址读到的是 V 区里那一格，不是 DB2 里的那个变量。"
                     "官方要求 HMI 侧对 DB2 用绝对寻址，指的就是 DB2 自己的地址")

            # ---- BK4 后 128 KB 只读
            if zone is None or zone == ZONE_UNK:
                blind.append(f"{where}：变量所在区段填的是「不确定」或没填，"
                             f"判不出落在读/写区还是只读区")
            elif write is None or write == WR_UNK:
                blind.append(f"{where}：要写还是只读填的是「不确定」或没填，"
                             f"判不出这些变量需不需要写")
            elif write == WR_YES and zone in (ZONE_RO, ZONE_BOTH):
                _add(findings, "BK4", where,
                     "要写的变量落在后 128 KB 只读区。官方原话：「前896KB存储为读/写，"
                     "后128KB为只读。」只读就是硬限制：程序写不进去，读没问题。"
                     "要把这些变量挪到前 896 KB 里")

            # ---- BK5 占用超 1 MB
            if kb is None:
                blind.append(f"{where}：DB2 占用填的是「不确定」或没填，"
                             f"判不出有没有超过 1024 KB")
            elif kb > TOTAL_KB:
                _add(findings, "BK5", where,
                     f"DB2 占用 {kb} KB 超过上限。官方：「DB2 区域的大小为 1 MB。"
                     f"前896KB存储为读/写，后128KB为只读」——896 加 128 正好 1024 KB，"
                     f"没有余量。超了就得把一部分变量挪到 V 区，或者减掉不用的 FB 实例")

            # ---- BK6 强制个数
            if forces is None:
                blind.append(f"{where}：强制个数填的是「不确定」或没填，"
                             f"判不出有没有超过 128")
            elif forces > MAX_FORCES:
                _add(findings, "BK6", where,
                     f"强制的基本类型个数 {forces} 超过 128。官方：「DB2 区域最多支持 128 个"
                     f"用于强制的基本类型(BOOL/BYTE/WORD/INT/DWORD/DINT/REAL)变量或变量成员。"
                     f"如果强制使用复杂类型变量或变量成员，则计数包括所有基本数据类型节点"
                     f"成员变量。」——数的是成员不是变量：一个 UDT 里有 10 个基本类型成员，"
                     f"强制它就占 10 个名额")

            # ---- BK7 在程序里强制
            if fm is None or fm == FM_UNK:
                blind.append(f"{where}：强制在哪做填的是「不确定」或没填，"
                             f"判不出是在状态图表里做的还是想在程序里做")
            elif fm == FM_PROG:
                _add(findings, "BK7", where,
                     "想在程序里强制。官方只说「在状态图表和程序状态中，均可读写、强制和"
                     "取消强制 DB2 区域中的变量」——强制是调试功能，不是程序功能，"
                     "S7-200 SMART 指令集里没有 FORCE 这一类指令。"
                     "程序里想做同样的事只能自己写置位/复位，那是普通写操作，不是强制",
                     sev="WARN")

        # ---- 结果本身
        bad_result = result in (RES_PLC, RES_HMI, RES_WRITE, RES_FORCE, RES_NOTYET)
        if result is None or result == RES_UNK:
            blind.append(f"{where}：结果填的是「不确定」或没填，判不出这件事到底成没成")
        elif result == RES_NOTYET:
            blind.append(f"{where}：结果填的是「还没试」，八项前置条件能核对，"
                         f"但成不成还没验证过")
        elif bad_result and len(findings) == before and len(blind) == blind_before:
            blind.append(f"{where}：结果是「{result}」，但表里填的八项前置条件都对——"
                         f"说明断在表没问到的环节（FB 实例个数、变量绑定情况、"
                         f"HMI 驱动类型之类），这些表里没有列，判不了")

        # ---- BK9 对账
        if verdict == "正常" and (len(findings) > before or bad_result):
            _add(findings, "BK9", where,
                 "结论写的是「正常」，但这一行要么有上面列出的原因，"
                 "要么结果不是「一切正常」。先把结论改成有风险再往下查")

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
        out.append("  V3.0 及以上；程序里符号寻址、HMI 上绝对地址；"
                   "要写的变量落在前 896 KB；")
        out.append("  占用不超过 1024 KB；强制的基本类型个数不超过 128；"
                   "强制在状态图表里做。")
        out.append("  注意这只是说表里填的对得上：DB2 内部怎么分配偏移、"
                   "后 128 KB 给谁用，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("DB2 区：1 MB 怎么分、谁能访问、强制上限 128，十条码")
    L.append("")
    L.append("依据：官方《S7-200 SMART V3.0 数据块 (DB) 编辑器介绍》"
             "materialaggregation_3793（2025-12-08）")
    L.append("")
    L.append("一、DB2 是什么")
    L.append("  V3.0 新增，基于可编程变量的用户存储区域")
    L.append("  只有 V3.0 及以上才有；V2.x 里写 DB2 不是越界，是这个区不存在")
    L.append("")
    L.append("二、1 MB 怎么分")
    L.append("  前 896 KB 读/写")
    L.append("  后 128 KB 只读")
    L.append("  896 + 128 = 1024 KB = 1 MB，正好用完，没有余量")
    L.append("")
    L.append("三、程序里只能符号寻址")
    L.append("  官方：在PLC编程中，只能使用符号寻址来访问DB2")
    L.append("  写 DB2W0 编译报错不是 bug，这个区不接受绝对地址")
    L.append("")
    L.append("四、HMI 必须绝对寻址")
    L.append("  官方：PLC与HMI通信时，必须使用绝对寻址来访问DB2区域")
    L.append("  与程序侧正好相反；用 V 区地址读到的是 V 区那一格")
    L.append("")
    L.append("五、未绑定地址的变量自动落 DB2")
    L.append("  官方：编译后所有未绑定到地址的全局变量和 FB 实例的地址均在 DB2 中分配")
    L.append("  变量全绑了 V/M/I/Q，DB2 里就没有它")
    L.append("")
    L.append("六、所有类型能用所有指令")
    L.append("  包括布尔数组和复杂类型，不需要绕开")
    L.append("")
    L.append("七、强制上限 128，计数口径是成员")
    L.append("  最多 128 个基本类型变量或变量成员")
    L.append("  强制复杂类型时，计数包括所有基本数据类型节点成员变量")
    L.append("")
    L.append("八、强制只在状态图表与程序状态里")
    L.append("  程序里没有强制指令，想「在程序里强制」只能自己写置位/复位")
    L.append("")
    L.append("九、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("十、判定先后")
    L.append("  BK0 -> BK1 -> BK2 -> BK3 -> BK4 -> BK5 -> BK6 -> BK7 -> BK8 -> BK9")
    L.append("  BK2 与 BK8 是两个方向的错：程序里用绝对地址 / HMI 上用 V 区地址；")
    L.append("  BK4 与 BK5 可以同时命中：把只读区当可写用，同时总占用还超了 1 MB。")
    L.append("")
    L.append("十一、表要哪些列")
    L.append("  设备、软件版本、程序访问方式、HMI访问方式、变量所在区段、")
    L.append("  要写还是只读、DB2占用KB、强制个数、强制在哪做、结果、结论、备注")
    L.append("  必需：设备、程序访问方式、结论。其余按情况填，填了才判。")
    L.append("  软件版本写「V3.0及以上 / V2.x及以下」；")
    L.append("  程序访问方式写「程序里符号寻址 / 程序里绝对地址 / 程序不访问」；")
    L.append("  HMI访问方式写「HMI绝对地址 / HMI符号 / HMI用V区地址 / 没有HMI」；")
    L.append("  变量所在区段写「前896KB读写区 / 后128KB只读区 / 两边都有」；")
    L.append("  要写还是只读写「要写 / 只读」；DB2占用KB 只填数字，带 MB 会按 1024 换算；")
    L.append("  强制在哪做写「状态图表里强制 / 程序里用指令强制 / 没强制」；")
    L.append("  结果写「一切正常 / 程序报错 / HMI读不到 / 写不进去 / 强制报错 / 还没试」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("DB2 访问不通的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先确认软件是 V3.0 及以上")
    L.append("  DB2 是 V3.0 新增的区，V2.x 里根本没有。")
    L.append("  能排除：在 V2 工程里写 DB2 报错这一类。")
    L.append("")
    L.append("二、程序侧：用的是符号还是绝对地址")
    L.append("  程序里只能符号寻址，写 DB2W0 编译就报错。")
    L.append("  能排除：编译报错、地址不认这一类。")
    L.append("")
    L.append("三、HMI 侧：用的是绝对地址、符号还是 V 区地址")
    L.append("  HMI 必须绝对寻址；用 V 区地址读到的是 V 区那一格。")
    L.append("  能排除：HMI 读不到、读回来是 0 这一类。")
    L.append("")
    L.append("四、变量落在哪一段")
    L.append("  前 896 KB 读/写，后 128 KB 只读；要写的不能在只读段。")
    L.append("  能排除：写不进去、写下去没反应这一类。")
    L.append("")
    L.append("五、总占用有没有超过 1 MB")
    L.append("  896 加 128 正好 1024 KB，没有余量。")
    L.append("  能排除：变量放不下、编译提示空间不足这一类。")
    L.append("")
    L.append("六、强制：个数与位置")
    L.append("  最多 128 个基本类型成员；强制只能在状态图表与程序状态里做。")
    L.append("  能排除：强制报错、程序里找不到强制指令这一类。")
    L.append("")
    L.append("顺序为什么不能反：第一步判「这个区在不在」，第二步到第三步判「两头各自该用什么"
             "寻址方式」，")
    L.append("第四步到第五步判「变量放不放得下」，第六步判「调试功能怎么用」。")
    L.append("前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,软件版本,程序访问方式,HMI访问方式,变量所在区段,要写还是只读,"
                "DB2占用KB,强制个数,强制在哪做,结果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    V3, V2 = "V3.0及以上", "V2.8"
    P_SYM, P_ABS, P_NA = "程序里符号寻址", "程序里绝对地址", "程序不访问"
    H_ABS, H_SYM, H_V, H_NA = "HMI绝对地址", "HMI符号", "HMI用V区地址", "没有HMI"
    Z_RW, Z_RO, Z_BOTH = "前896KB读写区", "后128KB只读区", "两边都有"
    W_YES, W_RO = "要写", "只读"
    F_CHART, F_PROG, F_NA = "状态图表里强制", "程序里用指令强制", "没强制"
    R_OK, R_PLC = "一切正常", "程序报错"
    R_HMI, R_WRITE, R_FORCE, R_NY = "HMI读不到", "写不进去", "强制报错", "还没试"

    def add(obj, ver, pl, hm, zone, write, kb, forces, fm, result, verdict, note):
        R.append([obj, ver, pl, hm, zone, write, kb, forces, fm, result,
                  verdict, note])

    # ---- 干净行（三行）
    add("设备A", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_OK, "正常", "符号进、绝对出，占 800 KB")
    add("设备B", V3, P_SYM, H_NA, Z_RW, W_RO, "512", "0", F_NA,
        R_OK, "正常", "没有 HMI，只读不写")
    add("设备C", V3, P_SYM, H_ABS, Z_RO, W_RO, "1024", "128", F_CHART,
        R_OK, "正常", "顶到 1 MB，只读区只读，强制正好 128")

    # ---- BK0 认不出（三行）
    add("设备D", "新版本", P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_OK, "有风险", "BK0：软件版本认不出")
    add("设备E", V3, "随便访问", H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_OK, "有风险", "BK0：程序访问方式认不出")
    add("设备F", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", "随便",
        R_OK, "有风险", "BK0：强制位置认不出")

    # ---- BK1 不是 V3（两行）
    add("设备G", V2, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_PLC, "有风险", "BK1：V2.x 没有 DB2")
    add("设备H", V2, P_ABS, H_V, Z_RW, W_YES, "800", "50", F_CHART,
        R_PLC, "有风险", "BK1：V2 工程里写 DB2 报错")

    # ---- BK2 程序里绝对地址（两行）
    add("设备I", V3, P_ABS, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_PLC, "有风险", "BK2：程序里写 DB2W0")
    add("设备J", V3, P_ABS, H_NA, Z_RW, W_YES, "300", "0", F_NA,
        R_PLC, "有风险", "BK2：V 区习惯带过来")

    # ---- BK3 HMI 符号（两行）
    add("设备K", V3, P_SYM, H_SYM, Z_RW, W_YES, "800", "50", F_CHART,
        R_HMI, "有风险", "BK3：HMI 上填了符号")
    add("设备L", V3, P_SYM, H_SYM, Z_RO, W_RO, "200", "0", F_NA,
        R_HMI, "有风险", "BK3：程序对了 HMI 错了")

    # ---- BK4 只读区要写（两行）
    add("设备M", V3, P_SYM, H_ABS, Z_RO, W_YES, "900", "50", F_CHART,
        R_WRITE, "有风险", "BK4：后 128 KB 里要写")
    add("设备N", V3, P_SYM, H_ABS, Z_BOTH, W_YES, "1000", "50", F_CHART,
        R_WRITE, "有风险", "BK4：两边都有且要写")

    # ---- BK5 占用超 1 MB（两行）
    add("设备O", V3, P_SYM, H_ABS, Z_RW, W_YES, "1200", "50", F_CHART,
        R_PLC, "有风险", "BK5：占用 1200 KB")
    add("设备P", V3, P_SYM, H_ABS, Z_RW, W_YES, "1.2MB", "50", F_CHART,
        R_PLC, "有风险", "BK5：填 1.2MB 也换算成 1229")

    # ---- BK6 强制超 128（两行）
    add("设备Q", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "200", F_CHART,
        R_FORCE, "有风险", "BK6：强制 200 个")
    add("设备R", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "129", F_CHART,
        R_FORCE, "有风险", "BK6：只超一个也不行")

    # ---- BK7 想在程序里强制（两行）
    add("设备S", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_PROG,
        R_OK, "有风险", "BK7：程序里没有强制指令")
    add("设备T", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_PROG,
        R_OK, "正常", "BK7+BK9：找不到强制还说正常")

    # ---- BK8 HMI 用 V 区地址（两行）
    add("设备U", V3, P_SYM, H_V, Z_RW, W_YES, "800", "50", F_CHART,
        R_HMI, "有风险", "BK8：HMI 填 VW100")
    add("设备V", V3, P_SYM, H_V, Z_RO, W_RO, "400", "0", F_NA,
        R_HMI, "有风险", "BK8：读回来是 0")

    # ---- BK9 结论写正常但有原因（两行）
    add("设备W", V3, P_ABS, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_PLC, "正常", "BK9：编译报错还写正常")
    add("设备X", V3, P_SYM, H_V, Z_RW, W_YES, "800", "50", F_CHART,
        R_HMI, "正常", "BK9：HMI 读不到还写正常")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_OK, "有风险", "版本不确定")
    add("设备Z", V3, "不确定", H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_OK, "有风险", "程序访问方式不确定")
    add("设备AA", V3, P_SYM, H_ABS, "不确定", W_YES, "800", "50", F_CHART,
        R_OK, "有风险", "区段不确定")
    add("设备AB", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "不确定", F_CHART,
        R_OK, "有风险", "强制个数不确定")
    add("设备AC", V3, P_SYM, H_ABS, Z_RW, W_YES, "800", "50", F_CHART,
        R_NY, "有风险", "还没试")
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
        description="DB2 区：1 MB 怎么分、谁能访问、强制上限 128 的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="1 MB 怎么分、两侧寻址、强制口径、十条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场 DB2 表")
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
