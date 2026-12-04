#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""udt_array_check.py —— UDT 与数组：V3.0 才有的两个数据类型，四条硬上限。

离线只读。读一张现场表（CSV），判「V2.x 里找不到 UDT 这一项 / 数组按 1 起数总差一个 /
UDT 加了字段之后 DB 地址全串了」这条链断在哪一环。

唯一依据：官方《S7-200 SMART V3.0 PLC 数据类型 UDT和数组》
materialaggregation_3779（2025-11-28）。

用法：
  python scripts/udt_array_check.py map
  python scripts/udt_array_check.py paths
  python scripts/udt_array_check.py demo
  python scripts/udt_array_check.py check 类型表.csv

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

KIND_UDT = "只用UDT"
KIND_ARR = "只用数组"
KIND_BOTH = "UDT加数组"
KIND_NONE = "都不用"
KIND_UNK = "不确定"
KINDS = (KIND_UDT, KIND_ARR, KIND_BOTH, KIND_NONE, KIND_UNK)

DEPTH_OK = "4层以内"
DEPTH_OVER = "超过4层"
DEPTH_NA = "没嵌套"
DEPTH_UNK = "不确定"
DEPTHS = (DEPTH_OK, DEPTH_OVER, DEPTH_NA, DEPTH_UNK)

DIM_1 = "一维"
DIM_N = "二维及以上"
DIM_NA = "没数组"
DIM_UNK = "不确定"
DIMS = (DIM_1, DIM_N, DIM_NA, DIM_UNK)

BASE_0 = "从0开始"
BASE_1 = "从1开始"
BASE_UNK = "不确定"
BASES = (BASE_0, BASE_1, BASE_UNK)

ETYPE_OK = "在允许清单里"
ETYPE_BAD = "不在允许清单里"
ETYPE_UNK = "不确定"

SYNC_YES = "重新编译过"
SYNC_NO = "没重新编译"
SYNC_NA = "没改过"
SYNC_UNK = "不确定"
SYNCS = (SYNC_YES, SYNC_NO, SYNC_NA, SYNC_UNK)

RES_OK = "一切正常"
RES_COMPILE = "编译报错"
RES_ADDR = "地址不对"
RES_DATA = "数据不对"
RES_NOTYET = "还没试"
RES_UNK = "不确定"
RESULTS = (RES_OK, RES_COMPILE, RES_ADDR, RES_DATA, RES_NOTYET, RES_UNK)

VERDICTS = ("正常", "有风险", "不确定")

# 官方给的九种数组元素类型，闭集
ETYPES = ("BOOL", "BYTE", "WORD", "INT", "DWORD", "DINT", "REAL", "STRING", "UDT")
MAX_ELEMS = 10240
MAX_DEPTH = 4

CHECK_CODES = tuple(f"UD{i}" for i in range(10))
# UD7 判的是「改了 UDT 没重新编译」，当场可能看不出问题，代价在地址对不上那天，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["UD7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "UD0": "认不出 / 填错（版本、类型、嵌套、维度、元素数、下标、最大下标、元素类型、编译、结果、结论）",
    "UD1": "软件不是 V3.0 及以上，却按 UDT / ARRAY 这一套填",
    "UD2": "UDT 嵌套超过 4 层",
    "UD3": "数组维度写成二维及以上",
    "UD4": "数组元素数超过 10240（或为 0）",
    "UD5": "下标按 1 起算",
    "UD6": "元素类型不在官方九种清单里",
    "UD7": "改了 UDT 之后没重新编译",
    "UD8": "用到的最大下标不小于元素数（越界）",
    "UD9": "结论写正常，但这一行有原因、或结果不是「一切正常」",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不启动 Micro/WIN SMART、不读工程、不编译",
    "官方这一页只写 V3 起支持，V2.x 的替代做法本包没有依据，不编",
    "二维与三维数组官方这一页只写「支持一维数组」，网上说的多维不作依据",
    "UDT 成员各自允许的数据类型官方未给，只判数组元素类型",
    "FOR 遍历数组的具体写法官方只给图、正文被登录墙挡，不判",
    "绑到 I 区 / Q 区的类型限制官方未写，不判",
    "DB 区有多大、能放多少个实例归 store-range.md 与 store_check.py",
    "八项前置条件都对、结果却不对时不出结论，只报判不了",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "工程", "工程名"),
    "ver": ("ver", "软件版本", "编程软件版本", "软件", "版本"),
    "kind": ("kind", "用的类型", "类型", "用了什么", "用的是什么"),
    "depth": ("depth", "UDT嵌套层数", "嵌套层数", "嵌套", "UDT嵌套"),
    "dim": ("dim", "数组维度", "维度", "几维"),
    "count": ("count", "数组元素数", "元素数", "元素数量", "长度"),
    "base": ("base", "下标起点", "下标", "起点"),
    "maxidx": ("maxidx", "用到的最大下标", "最大下标", "最大索引"),
    "etype": ("etype", "元素类型", "数组元素类型", "类型名"),
    "sync": ("sync", "改了UDT后", "改UDT后", "改了之后", "编译"),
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


def _na(t: str) -> bool:
    return t in ("不涉及", "没数组", "没嵌套", "无", "空", "")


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


def parse_kind(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "用的类型为空"
    if _unk(t):
        return KIND_UNK, None
    # 否定先判：「都不用」里含着「都」
    if "都不用" in t or "没有" in t or "不涉及" in t or "都不" in t:
        return KIND_NONE, None
    has_udt = "UDT" in t or "结构" in t or "自定义类型" in t
    has_arr = "数组" in t or "ARRAY" in t
    if has_udt and has_arr:
        return KIND_BOTH, None
    if has_udt:
        return KIND_UDT, None
    if has_arr:
        return KIND_ARR, None
    return None, f"用的类型「{raw}」认不出（只用UDT / 只用数组 / UDT加数组 / 都不用）"


def parse_depth(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "UDT嵌套层数为空"
    if _unk(t):
        return DEPTH_UNK, None
    if "没嵌套" in t or "不嵌套" in t or "没UDT" in t or "不涉及" in t or "没结构" in t:
        return DEPTH_NA, None
    # 「不超过」先判：它里面含着「超过」
    if "不超过" in t or "以内" in t or "未超" in t or "没超" in t:
        return DEPTH_OK, None
    if "超过" in t or "大于" in t or "超" in t or "5层" in t or "五层" in t \
            or "6层" in t or "六层" in t:
        return DEPTH_OVER, None
    if t in ("4层", "四层", "4", "四", "3层", "三层", "2层", "两层", "1层", "一层"):
        return DEPTH_OK, None
    return None, f"UDT嵌套层数「{raw}」认不出（4层以内 / 超过4层 / 没嵌套）"


def parse_dim(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "数组维度为空"
    if _unk(t):
        return DIM_UNK, None
    if "没数组" in t or "不涉及" in t or "没有数组" in t or "没用到" in t:
        return DIM_NA, None
    # 多维先判：「二维」里不含「一维」，但仍按更危险的一侧先判
    if "二维" in t or "三维" in t or "多维" in t or "2维" in t or "3维" in t:
        return DIM_N, None
    if "一维" in t or "1维" in t:
        return DIM_1, None
    return None, f"数组维度「{raw}」认不出（一维 / 二维及以上 / 没数组）"


def _int_of(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "").replace(",", "").replace("，", "")
    if not t:
        return None, "为空"
    if _unk(t) or _na(t) or "没用到" in t or "不涉及" in t:
        return None, "为空"
    m = re.search(r"\d+", t)
    if not m:
        return None, f"「{raw}」里没有数字"
    return int(m.group(0)), None


def parse_count(text: str | None) -> tuple[int | None, str | None]:
    n, err = _int_of(text)
    if n is None:
        return None, "数组元素数为空" if err == "为空" else f"数组元素数{err}"
    return n, None


def parse_maxidx(text: str | None) -> tuple[int | None, str | None]:
    n, err = _int_of(text)
    if n is None:
        return None, "用到的最大下标为空" if err == "为空" else f"用到的最大下标{err}"
    return n, None


def parse_base(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "下标起点为空"
    if _unk(t):
        return BASE_UNK, None
    if "不涉及" in t or "没数组" in t or "没用到" in t:
        return None, "下标起点为空"
    if "1开始" in t or "从1" in t or "从一开始" in t or t in ("1", "一"):
        return BASE_1, None
    if "0开始" in t or "从0" in t or "从零" in t or t in ("0", "零"):
        return BASE_0, None
    return None, f"下标起点「{raw}」认不出（从0开始 / 从1开始）"


def parse_etype(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "元素类型为空"
    if _unk(t):
        return ETYPE_UNK, None
    if "不涉及" in t or "没数组" in t or "没用到" in t:
        return None, "元素类型为空"
    if "不在" in t or "不允许" in t or "超清单" in t:
        return ETYPE_BAD, None
    if t in ETYPES:
        return ETYPE_OK, None
    # 写了具体类型名但不在九种里，按「不在清单」判，文案里带原名
    return ETYPE_BAD, None


def parse_sync(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "改了UDT后为空"
    if _unk(t):
        return SYNC_UNK, None
    if "没改" in t or "没动" in t or "不涉及" in t or "没升" in t or "没做" in t:
        return SYNC_NA, None
    # 否定先判：「没重新编译」里含着「重新编译」
    if "没重新编译" in t or "没编译" in t or "未编译" in t or "没重编" in t:
        return SYNC_NO, None
    if "重新编译" in t or "编译过" in t or "编了" in t or "重编" in t:
        return SYNC_YES, None
    return None, f"改了UDT后「{raw}」认不出（重新编译过 / 没重新编译 / 没改过）"


def parse_result(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结果为空"
    if _unk(t):
        return RES_UNK, None
    if "还没试" in t or "没试" in t or "没做过" in t or "还没做" in t:
        return RES_NOTYET, None
    if "编译" in t or "报错" in t or "编不过" in t:
        return RES_COMPILE, None
    if "地址" in t:
        return RES_ADDR, None
    if "数据" in t:
        return RES_DATA, None
    if "一切正常" in t or "正常" in t or "成功" in t or "能用" in t:
        return RES_OK, None
    return None, f"结果「{raw}」认不出（一切正常 / 编译报错 / 地址不对 / 数据不对 / 还没试）"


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
    need = ("obj", "kind", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "kind": "用的类型", "verdict": "结论"}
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

        # ---- UD0 认不出：结论是必需的，空着也算
        if verdict is None:
            _add(findings, "UD0", where, verdict_err or "认不出")
            continue

        ver, ver_err = parse_ver(r.get("ver"))
        kind, kind_err = parse_kind(r.get("kind"))
        depth, depth_err = parse_depth(r.get("depth"))
        dim, dim_err = parse_dim(r.get("dim"))
        count, count_err = parse_count(r.get("count"))
        base, base_err = parse_base(r.get("base"))
        maxidx, maxidx_err = parse_maxidx(r.get("maxidx"))
        etype, etype_err = parse_etype(r.get("etype"))
        sync, sync_err = parse_sync(r.get("sync"))
        result, result_err = parse_result(r.get("result"))

        # 列里填了认不出的词也归 UD0；空着不算填错
        bad = None
        for msg in (ver_err, kind_err, depth_err, dim_err, count_err,
                    base_err, maxidx_err, etype_err, sync_err, result_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # UD0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "UD0", where, bad)
            continue

        before = len(findings)
        blind_before = len(blind)

        # ---- UD1 版本
        if ver is None or ver == VER_UNK:
            blind.append(f"{where}：软件版本填的是「不确定」或没填，"
                         f"判不出这一行该按 V3 还是 V2.x 来看")
        elif ver == VER_V2:
            _add(findings, "UD1", where,
                 "软件版本不是 V3.0 及以上。官方原话：「S7-200 SMART 从V3版本开始支持"
                 "数据类型UDT和数组ARRAY。」V2.x 的项目树里没有 UDT 这一项、数据类型下拉里"
                 "也没有 ARRAY——这不是软件装坏了，是这一代没有")

        # V3 的判据链（版本不确定、或版本是 V2.x 时不判）
        if ver == VER_V3:
            if kind is None or kind == KIND_UNK:
                blind.append(f"{where}：用的类型填的是「不确定」或没填，"
                             f"判不出该按 UDT 还是数组的判据看")
            elif kind == KIND_NONE:
                blind.append(f"{where}：填的是「都不用」，这一行没有用到 UDT 与数组，"
                             f"本页的判据不适用")
            else:
                has_udt = kind in (KIND_UDT, KIND_BOTH)
                has_arr = kind in (KIND_ARR, KIND_BOTH)

                # ---- UD2 UDT 嵌套
                if has_udt:
                    if depth is None or depth == DEPTH_UNK:
                        blind.append(f"{where}：UDT 嵌套层数填的是「不确定」或没填，"
                                     f"判不出有没有超过 4 层")
                    elif depth == DEPTH_OVER:
                        _add(findings, "UD2", where,
                             "UDT 嵌套超过 4 层。官方原话：「其表示由不同数据类型的多个元素"
                             "组成的数据结构，嵌套深度限于 4 层。」4 层是硬上限，"
                             "第 5 层开始编译就过不去——把中间那层拆平，"
                             "或者改成用数组装同类元素")

                if has_arr:
                    # ---- UD3 维度
                    if dim is None or dim == DIM_UNK:
                        blind.append(f"{where}：数组维度填的是「不确定」或没填，"
                                     f"判不出一维还是多维")
                    elif dim == DIM_NA:
                        blind.append(f"{where}：用的类型里有数组，维度却填「没数组」，"
                                     f"这一行自相矛盾，判不了")
                    elif dim == DIM_N:
                        _add(findings, "UD3", where,
                             "数组写成了二维及以上。官方原话：「支持一维数组，元素数量最大为"
                             "10240，下标从 0 开始。」这一页只写一维。网上有文章说可以一维、"
                             "二维甚至三维，官方这一页没有这个说法——按二维写，编译就过不去。"
                             "要装二维的数据，用一维数组加下标换算，或者用 UDT 套数组")

                    # ---- UD4 元素数
                    if count is None:
                        blind.append(f"{where}：数组元素数填的是「不确定」或没填，"
                                     f"判不出有没有超过 10240")
                    elif count <= 0:
                        _add(findings, "UD4", where,
                             "数组元素数填的是 0。官方：「元素数量最大为10240」——"
                             "上限之外还有一个下限：元素数为 0 的数组没有意义，"
                             "软件也不接受")
                    elif count > MAX_ELEMS:
                        _add(findings, "UD4", where,
                             f"数组元素数 {count} 超过上限。官方：「元素数量最大为10240」。"
                             f"超出的部分不是「多分点内存」，是直接编译不过。"
                             f"要装更多，拆成两个数组，或者换 UDT 把一组字段打包")

                    # ---- UD5 下标起点
                    if base is None or base == BASE_UNK:
                        blind.append(f"{where}：下标起点填的是「不确定」或没填，"
                                     f"判不出是按 0 还是按 1 数的")
                    elif base == BASE_1:
                        _add(findings, "UD5", where,
                             "下标按 1 起算。官方：「下标从 0 开始」——第一个元素是 [0]。"
                             "按 1 数的人写 Arr[1] 拿到的是第二个，"
                             "按「元素数」写 Arr[10240] 直接越界")

                    # ---- UD6 元素类型
                    if etype is None or etype == ETYPE_UNK:
                        blind.append(f"{where}：元素类型填的是「不确定」或没填，"
                                     f"判不出在不在官方那九种里")
                    elif etype == ETYPE_BAD:
                        raw = _s(r.get("etype"))
                        _add(findings, "UD6", where,
                             f"元素类型「{raw}」不在官方清单里。官方给的九种是："
                             "BOOL、BYTE、WORD、INT、DWORD、DINT、REAL、STRING、UDT。"
                             "清单里没有 LREAL、TIME、DATE、DT、S5TIME——"
                             "这些在 S7-1200/1500 里有，在这里不是数组元素类型。"
                             "要把自定义结构放进数组，元素类型选 UDT，不是选那个 UDT 的名字")

                    # ---- UD8 越界
                    if maxidx is None:
                        blind.append(f"{where}：用到的最大下标填的是「不确定」或没填，"
                                     f"判不出有没有越界")
                    elif count is not None and count > 0 and maxidx >= count:
                        _add(findings, "UD8", where,
                             f"用到的最大下标 {maxidx} 不小于元素数 {count}——越界。"
                             f"下标从 0 开始，{count} 个元素能用的最大下标是 {count - 1}。"
                             f"越界读回来是 0 或上一次的残值，写下去会踩到相邻变量")

                # ---- UD7 改了 UDT 没重新编译
                if has_udt:
                    if sync is None or sync == SYNC_UNK:
                        blind.append(f"{where}：改了 UDT 之后有没有重新编译填的是"
                                     f"「不确定」或没填，判不出地址是不是按新定义生成的")
                    elif sync == SYNC_NO:
                        _add(findings, "UD7", where,
                             "改了 UDT 之后没重新编译。官方：「可集中更改用户自定义数据类型"
                             "(UDT)，并在程序中进行重复使用。所有使用位置都会自动更新。」"
                             "「自动更新」的生效点在编译——改的是类型定义，"
                             "程序里的地址是按编译结果生成的。不编译，DB 里的地址还是旧的，"
                             "加一个字段就把后面的字段全推后一格。当场可能看不出来，"
                             "代价在地址对不上那天",
                             sev="WARN")

        # ---- 结果本身
        bad_result = result in (RES_COMPILE, RES_ADDR, RES_DATA, RES_NOTYET)
        if result is None or result == RES_UNK:
            blind.append(f"{where}：结果填的是「不确定」或没填，判不出这件事到底成没成")
        elif result == RES_NOTYET:
            blind.append(f"{where}：结果填的是「还没试」，八项前置条件能核对，"
                         f"但成不成还没验证过")
        elif bad_result and len(findings) == before and len(blind) == blind_before:
            blind.append(f"{where}：结果是「{result}」，但表里填的八项前置条件都对——"
                         f"说明断在表没问到的环节（UDT 成员类型、绑定的区、"
                         f"实例个数之类），这些表里没有列，判不了")

        # ---- UD9 对账
        if verdict == "正常" and (len(findings) > before or bad_result):
            _add(findings, "UD9", where,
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
        out.append("  V3.0 及以上；UDT 嵌套 4 层以内；数组一维、元素数不超过 10240、"
                   "下标从 0 起算且最大下标小于元素数；")
        out.append("  元素类型落在官方那九种里；改了 UDT 之后重新编译过。")
        out.append("  注意这只是说表里填的对得上：UDT 成员各自用什么类型、"
                   "绑到 I/Q 区合不合理，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("UDT 与数组：V3.0 才有的两个数据类型，四条硬上限，十条码")
    L.append("")
    L.append("依据：官方《S7-200 SMART V3.0 PLC 数据类型 UDT和数组》"
             "materialaggregation_3779（2025-11-28）")
    L.append("")
    L.append("一、只有 V3 起才有")
    L.append("  官方：S7-200 SMART 从V3版本开始支持数据类型UDT和数组ARRAY")
    L.append("  V2.x 的项目树里没有 UDT 这一项，数据类型下拉里也没有 ARRAY")
    L.append("")
    L.append("二、UDT 是什么")
    L.append("  由多个不同数据类型元素组成的数据结构")
    L.append("  预定义 UDT 表以 SYS_ 开头、无法编辑；自己建的才能改")
    L.append("  建法：项目树 UDT 右键 -> 插入表 -> 输名称 -> 加变量")
    L.append("  可在全局变量表、变量表或 FB 实例表中使用")
    L.append("")
    L.append("三、四条硬上限")
    L.append("  UDT 嵌套深度 4 层")
    L.append("  数组只有一维（官方这一页只写一维）")
    L.append("  数组元素数最大 10240")
    L.append("  数组下标从 0 开始")
    L.append("")
    L.append("四、元素类型九种，闭集")
    L.append("  BOOL BYTE WORD INT DWORD DINT REAL STRING UDT")
    L.append("  没有 LREAL TIME DATE DT S5TIME")
    L.append("  自定义结构放进数组，元素类型选 UDT，不是选那个 UDT 的名字")
    L.append("")
    L.append("五、地址从哪来")
    L.append("  官方：编译后自动生成DB中地址，也可以绑定V区、M区、I区、Q区的地址")
    L.append("  默认不占已有 V 区；要放指定位置才去绑")
    L.append("")
    L.append("六、改 UDT 之后要重新编译")
    L.append("  官方：所有使用位置都会自动更新")
    L.append("  生效点在编译：不编译，DB 里的地址还是旧的")
    L.append("")
    L.append("七、三种访问方式")
    L.append("  删掉数组名后的 [] 访问整个数组")
    L.append("  改索引访问某个元素")
    L.append("  和 FOR 循环结合遍历")
    L.append("")
    L.append("八、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("九、判定先后")
    L.append("  UD0 -> UD1 -> UD2 -> UD3 -> UD4 -> UD5 -> UD6 -> UD7 -> UD8 -> UD9")
    L.append("  UD2 只在用到 UDT 时判；UD3 UD4 UD5 UD6 UD8 只在用到数组时判；")
    L.append("  UD5 与 UD8 可以同时命中：按 1 起算的人写 Arr[元素数]，既错起点又越界。")
    L.append("")
    L.append("十、表要哪些列")
    L.append("  设备、软件版本、用的类型、UDT嵌套层数、数组维度、数组元素数、下标起点、")
    L.append("  用到的最大下标、元素类型、改了UDT后、结果、结论、备注")
    L.append("  必需：设备、用的类型、结论。其余按情况填，填了才判。")
    L.append("  软件版本写「V3.0及以上 / V2.x及以下」；")
    L.append("  用的类型写「只用UDT / 只用数组 / UDT加数组 / 都不用」；")
    L.append("  UDT嵌套层数写「4层以内 / 超过4层 / 没嵌套」；")
    L.append("  数组维度写「一维 / 二维及以上 / 没数组」；")
    L.append("  下标起点写「从0开始 / 从1开始」；元素类型写官方九种之一；")
    L.append("  改了UDT后写「重新编译过 / 没重新编译 / 没改过」；")
    L.append("  结果写「一切正常 / 编译报错 / 地址不对 / 数据不对 / 还没试」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("UDT 与数组出问题的六步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先确认软件是 V3.0 及以上")
    L.append("  官方：从V3版本开始支持 UDT 和 ARRAY。")
    L.append("  能排除：V2.x 里找不到 UDT 菜单、下拉里没有 ARRAY 这一类。")
    L.append("")
    L.append("二、确认用的是 UDT 还是数组")
    L.append("  两者判据不同：UDT 看嵌套深度，数组看维度、元素数、下标。")
    L.append("  能排除：拿数组的判据去查 UDT、或者反过来。")
    L.append("")
    L.append("三、UDT：嵌套有没有超过 4 层")
    L.append("  官方「嵌套深度限于 4 层」。第 5 层开始编译就过不去。")
    L.append("  能排除：编译报错在类型定义这一层这一类。")
    L.append("")
    L.append("四、数组：维度、元素数、下标起点")
    L.append("  只有一维、元素数最大 10240、下标从 0 开始。")
    L.append("  能排除：差一位、越界、写二维过不去这一类。")
    L.append("")
    L.append("五、元素类型在不在那九种里")
    L.append("  BOOL BYTE WORD INT DWORD DINT REAL STRING UDT。")
    L.append("  能排除：写 LREAL / TIME 这类 S7-1200 才有的类型。")
    L.append("")
    L.append("六、改了 UDT 之后重新编译过没有")
    L.append("  官方说所有使用位置自动更新，生效点在编译。")
    L.append("  能排除：加了字段之后 DB 地址全串了这一类。")
    L.append("")
    L.append("顺序为什么不能反：第一步判「这一代有没有这个类型」，第二步判「该用哪套判据」，")
    L.append("第三步到第五步判「类型定义本身合不合法」，第六步判「改完有没有让它生效」。")
    L.append("前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,软件版本,用的类型,UDT嵌套层数,数组维度,数组元素数,下标起点,"
                "用到的最大下标,元素类型,改了UDT后,结果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    V3, V2 = "V3.0及以上", "V2.8"
    K_UDT, K_ARR, K_BOTH = "只用UDT", "只用数组", "UDT加数组"
    D_OK, D_OVER, D_NA = "4层以内", "超过4层", "没嵌套"
    M_1, M_N, M_NA = "一维", "二维", "没数组"
    B_0, B_1 = "从0开始", "从1开始"
    S_YES, S_NO, S_NA = "重新编译过", "没重新编译", "没改过"
    R_OK, R_CMP = "一切正常", "编译报错"
    R_ADDR, R_DATA, R_NY = "地址不对", "数据不对", "还没试"

    def add(obj, ver, kind, depth, dim, count, base, maxidx, etype, sync,
            result, verdict, note):
        R.append([obj, ver, kind, depth, dim, count, base, maxidx, etype, sync,
                  result, verdict, note])

    # ---- 干净行（三行）
    add("设备A", V3, K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "正常", "只用 UDT，没嵌套")
    add("设备B", V3, K_ARR, D_NA, M_1, "12", B_0, "11", "REAL",
        S_NA, R_OK, "正常", "一维 12 个，最大下标 11")
    add("设备C", V3, K_BOTH, D_OK, M_1, "10240", B_0, "10239", "UDT",
        S_YES, R_OK, "正常", "元素数顶到上限，UDT 元素")

    # ---- UD0 认不出（三行）
    add("设备D", "新版本", K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "有风险", "UD0：软件版本认不出")
    add("设备E", V3, "混着用", D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "有风险", "UD0：用的类型认不出")
    add("设备F", V3, K_ARR, D_NA, "随便", "12", B_0, "11", "REAL",
        S_NA, R_OK, "有风险", "UD0：维度认不出")

    # ---- UD1 不是 V3（两行）
    add("设备G", V2, K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_CMP, "有风险", "UD1：V2.x 没有 UDT 这一项")
    add("设备H", V2, K_ARR, D_NA, M_1, "12", B_0, "11", "REAL",
        S_NA, R_CMP, "有风险", "UD1：V2.x 下拉里没有 ARRAY")

    # ---- UD2 嵌套超 4 层（两行）
    add("设备I", V3, K_UDT, D_OVER, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_YES, R_CMP, "有风险", "UD2：嵌套 5 层")
    add("设备J", V3, K_BOTH, D_OVER, M_1, "12", B_0, "11", "UDT",
        S_YES, R_CMP, "有风险", "UD2：UDT 套太深")

    # ---- UD3 二维（两行）
    add("设备K", V3, K_ARR, D_NA, M_N, "12", B_0, "11", "REAL",
        S_NA, R_CMP, "有风险", "UD3：写成二维")
    add("设备L", V3, K_BOTH, D_OK, M_N, "12", B_0, "11", "UDT",
        S_YES, R_CMP, "有风险", "UD3：数组元素也想用二维")

    # ---- UD4 元素数（两行）
    add("设备M", V3, K_ARR, D_NA, M_1, "20000", B_0, "19999", "REAL",
        S_NA, R_CMP, "有风险", "UD4：超 10240")
    add("设备N", V3, K_ARR, D_NA, M_1, "0", B_0, "0", "REAL",
        S_NA, R_CMP, "有风险", "UD4：元素数为 0")

    # ---- UD5 下标从 1（两行）
    add("设备O", V3, K_ARR, D_NA, M_1, "12", B_1, "11", "REAL",
        S_NA, R_DATA, "有风险", "UD5：按 1 起算，差一位")
    add("设备P", V3, K_BOTH, D_OK, M_1, "12", B_1, "11", "UDT",
        S_YES, R_DATA, "有风险", "UD5：UDT 数组也按 1 数")

    # ---- UD6 元素类型（两行）
    add("设备Q", V3, K_ARR, D_NA, M_1, "12", B_0, "11", "LREAL",
        S_NA, R_CMP, "有风险", "UD6：LREAL 不在清单里")
    add("设备R", V3, K_ARR, D_NA, M_1, "12", B_0, "11", "TIME",
        S_NA, R_CMP, "有风险", "UD6：TIME 不在清单里")

    # ---- UD7 没重新编译（两行）
    add("设备S", V3, K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NO, R_OK, "有风险", "UD7：加了字段没重编译")
    add("设备T", V3, K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NO, R_OK, "正常", "UD7+UD9：地址还没串就说正常")

    # ---- UD8 越界（两行）
    add("设备U", V3, K_ARR, D_NA, M_1, "12", B_0, "12", "REAL",
        S_NA, R_DATA, "有风险", "UD8：最大下标等于元素数")
    add("设备V", V3, K_ARR, D_NA, M_1, "12", B_0, "10240", "REAL",
        S_NA, R_ADDR, "有风险", "UD8：踩到相邻变量")

    # ---- UD9 结论写正常但有原因（两行）
    add("设备W", V3, K_UDT, D_OVER, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_YES, R_CMP, "正常", "UD9：嵌套超了还写正常")
    add("设备X", V3, K_ARR, D_NA, M_1, "12", B_1, "11", "REAL",
        S_NA, R_DATA, "正常", "UD9：差一位还写正常")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "有风险", "版本不确定")
    add("设备Z", V3, "不确定", D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "有风险", "用的类型不确定")
    add("设备AA", V3, K_UDT, "不确定", M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_OK, "有风险", "嵌套层数不确定")
    add("设备AB", V3, K_ARR, D_NA, M_1, "12", "不确定", "11", "REAL",
        S_NA, R_OK, "有风险", "下标起点不确定")
    add("设备AC", V3, K_UDT, D_OK, M_NA, "不涉及", "不涉及", "不涉及", "不涉及",
        S_NA, R_NY, "有风险", "还没试")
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
        description="UDT 与数组：V3.0 才有的两个数据类型与四条硬上限的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="四条硬上限、九种元素类型、十条码与判定先后")
    sub.add_parser("paths", help="六步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场类型表")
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
