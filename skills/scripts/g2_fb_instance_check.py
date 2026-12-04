#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""G2 功能块里实例变量放哪儿的核对（S7-200 SMART G2，离线只读）

判什么
------
G2（V3.2 起）新增了八条指令：两条沿（R_TRIG / F_TRIG）、三条 IEC 计数器
（CTU_DINT / CTD_DINT / CTUD_DINT）、三条 IEC 定时器（IEC_TON / IEC_TONR /
IEC_TOF）。它们跟经典 EU/ED、C0~C255、T32~T127 最大的区别是：

    这三类指令的「上次状态 / 当前计数值 / 已累计时间」不是存在指令自己身上，
    而是存在调用它的那个实例里。

官方《S7-200 SMART G2 FB中上升沿的使用》给的唯一做法是：

    「打开功能块 FB_2，在本地变量表中新建静态变量 STATIC，数据类型选择
      R_TRIG / F_TRIG，并分配变量名 RisingEdge、FallingEdge」
    「在主程序中调用功能块并分配实例」

所以实例变量必须落在 STATIC（静态变量）区。放进 TEMP 的后果是确定的：
TEMP 每个周期不保持，实例里存的「上次查询状态」下一周期就没了——

    · R_TRIG / F_TRIG 每周期都判成一次沿，输出退化成常通
    · CTU_DINT 的 CV 每周期回 0，永远到不了 PV
    · IEC_TON 的 ET 每周期从 0 开始，永远到不了 PT

包内 29 处提到这几条指令名，`subr_check.py` 也判过「子程序里放沿不能同周期
调两次」，但那是**子程序的局部存储区共用**；**FB 的实例存储区**这一层，
全包零命中。本工具补这一层。

不判什么
--------
不读工程文件、不连设备、不改工程、不生成变量表。子程序那一层归
`subr_check.py`；经典定时器编号与分辨率的对应归 `timer_check.py`；G2 轴组
归 `g2_group_blend_check.py`。本工具只管「实例变量放哪儿、放错了会怎样」。

四个子命令
----------
    python g2_fb_instance_check.py map
    python g2_fb_instance_check.py store --kind 沿 --var RisingEdge --type R_TRIG --area TEMP
    python g2_fb_instance_check.py demo > FB实例表.csv
    python g2_fb_instance_check.py check FB实例表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    块, 变量, 数据类型, 存储区, 固件,
    把沿当持续信号, 同周期CUCD都上升沿, 按经典定时器分辨率, 以为IN掉电Q就复位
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
# official：西门子 S7-200 SMART 下载中心，三页（均 2026-10-28 版）
#   《S7-200 SMART G2 FB中上升沿的使用》      materialaggregation_5622
#   《S7-200 SMART G2 FB中计数器的使用》      materialaggregation_5623
#   《S7-200 SMART G2 FB中IEC定时器的使用》   materialaggregation_5624
#
# 版本墙原话：「S7-200 SMART G2 从V3.2版本开始指令集新增了两种沿信号指令」
FB_MIN = (3, 2)

KIND_EDGE = "沿"
KIND_CNT = "计数器"
KIND_TMR = "IEC定时器"
KIND_ZH = {KIND_EDGE: "沿", KIND_CNT: "计数器", KIND_TMR: "IEC 定时器"}

TYPES = {
    # 沿
    "R_TRIG": KIND_EDGE,
    "F_TRIG": KIND_EDGE,
    # IEC 计数器
    "CTU_DINT": KIND_CNT,
    "CTD_DINT": KIND_CNT,
    "CTUD_DINT": KIND_CNT,
    # IEC 定时器
    "IEC_TON": KIND_TMR,
    "IEC_TONR": KIND_TMR,
    "IEC_TOF": KIND_TMR,
}
EDGE_TYPES = ("R_TRIG", "F_TRIG")
CNT_TYPES = ("CTU_DINT", "CTD_DINT", "CTUD_DINT")
TMR_TYPES = ("IEC_TON", "IEC_TONR", "IEC_TOF")

AREA_STATIC = "STATIC"
AREA_TEMP = "TEMP"
AREA_PARAM = ("IN", "OUT", "IN_OUT")
AREAS = (AREA_STATIC, AREA_TEMP) + AREA_PARAM

# 官方做法里唯一的正确区
GOOD_AREA = AREA_STATIC

# 三种 IEC 定时器的分辨率（official：「分辨率都是 1 ms」）
IEC_RES_MS = 1
# 经典定时器按编号分三档（归 timer_check.py），IEC 那三种跟它没有对应关系
CLASSIC_RES_MS = (1, 10, 100)
# IEC_TON 的 ET 上限（official：「最大能累计到 2147483647」）
ET_MAX = 2147483647

CHECK_CODES = tuple(f"FB{i}" for i in range(8))
CODE_TITLE = {
    "FB0": "行认不出或填错（种类/存储区/数据类型认不出，或标记列与数据类型不匹配）",
    "FB1": "固件不到 V3.2，这八条指令根本不存在",
    "FB2": "实例变量放在 TEMP，每周期重建，边沿/计数/计时全丢",
    "FB3": "实例变量放在参数区（IN/OUT/IN_OUT），官方只给了 STATIC",
    "FB4": "把沿指令的输出当持续信号用",
    "FB5": "指望 CTUD_DINT 同周期 CU 与 CD 都上升沿时还计数",
    "FB6": "按经典定时器 1/10/100 ms 三档去算 IEC 定时器",
    "FB7": "以为 IEC_TONR 的 Q 在 IN 掉电后会复位",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["FB3"] = "WARN"     # 官方只写了 STATIC，参数区的后果是推的
SEVERITY["FB7"] = "WARN"     # 不是编不过，是用法跟语义不符

BOUNDARY = [
    "只判 FB 本地变量表里实例变量放在哪个区、怎么用，不读工程、不连设备",
    "沿指令在子程序里同周期多次调用的问题归 subr_check.py（那一层讲的是"
    "同一嵌套级共用局部存储区），本工具讲的是 FB 的实例存储区，两层不重叠",
    "经典定时器 TON/TONR/TOF 的编号与 1/10/100 ms 分辨率对应关系归 "
    "timer_check.py，本工具只判三种 IEC 定时器",
    "FB 实例在 .smart 工程文件里的实际布局离线读不到，本包不判",
    "一个 FB 被多个块调用时多重背景实例的 DB 编号怎么分，官方这一页没写，"
    "本包不判",
    "R_TRIG 与 F_TRIG 的「边沿存储位」到底占几位，官方两页措辞不同"
    "（一处写「指定实例中保存的上次查询状态」、一处写「通过边沿存储位记录」），"
    "本包不裁决，也不给字节数",
    "三种 IEC 定时器与经典定时器编号之间有没有对应关系，官方没给，本包不推",
    "本工具不改工程、不生成变量表、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "block": ("block", "块", "块名", "功能块", "fb", "fb名"),
    "var": ("var", "变量", "变量名", "名称", "实例", "实例名"),
    "type": ("type", "数据类型", "类型", "指令", "指令类型", "dt"),
    "area": ("area", "存储区", "区域", "变量区", "本地变量区", "区"),
    "fw": ("fw", "固件", "固件版本", "版本", "cpu固件", "version"),
    "as_hold": ("as_hold", "把沿当持续信号", "沿当持续", "持续输出",
                "期望持续输出", "要持续输出"),
    "both_dir": ("both_dir", "同周期cucd都上升沿", "同周期双向", "双向同周期",
                 "cucd同周期", "同周期都上升沿"),
    "classic_res": ("classic_res", "按经典定时器分辨率", "经典分辨率",
                    "按经典三档", "经典三档", "按编号算分辨率"),
    "in_off_reset": ("in_off_reset", "以为in掉电q就复位", "in掉电复位",
                     "掉电复位", "以为掉电复位", "in断开q复位"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "会", "要", "对", "√", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不会", "不", "没", "不对", "×", "-", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_type(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "数据类型没填"
    u = _up(s).replace("-", "_")
    if u in TYPES:
        return u, None
    # 容忍 IEC TON / IEC-TON / RTRIG 这类写法
    squashed = u.replace("_", "")
    for k in TYPES:
        if k.replace("_", "") == squashed:
            return k, None
    return None, (f"数据类型「{s}」认不出——只认 R_TRIG / F_TRIG / CTU_DINT / "
                  f"CTD_DINT / CTUD_DINT / IEC_TON / IEC_TONR / IEC_TOF 八种")


def parse_kind(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "沿": KIND_EDGE, "边沿": KIND_EDGE, "沿指令": KIND_EDGE,
        "EDGE": KIND_EDGE, "TRIG": KIND_EDGE,
        "计数器": KIND_CNT, "计数": KIND_CNT, "CNT": KIND_CNT,
        "COUNT": KIND_CNT, "IEC计数器": KIND_CNT,
        "IEC定时器": KIND_TMR, "定时器": KIND_TMR, "IEC": KIND_TMR,
        "TMR": KIND_TMR, "TIMER": KIND_TMR, "IEC计时器": KIND_TMR,
    }
    v = table.get(u)
    if v is None:
        return None, (f"种类「{s}」认不出——只认 沿 / 计数器 / IEC定时器")
    return v, None


def parse_area(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "存储区没填"
    u = _up(s).replace("-", "_")
    table = {
        "STATIC": "STATIC", "静态": "STATIC", "静态变量": "STATIC",
        "STATIC变量": "STATIC", "静态区": "STATIC",
        "TEMP": "TEMP", "临时": "TEMP", "临时变量": "TEMP",
        "临时区": "TEMP", "TEMP变量": "TEMP",
        "IN": "IN", "输入": "IN", "输入参数": "IN",
        "OUT": "OUT", "输出": "OUT", "输出参数": "OUT",
        "IN_OUT": "IN_OUT", "INOUT": "IN_OUT", "输入输出": "IN_OUT",
        "输入输出参数": "IN_OUT", "IN/OUT": "IN_OUT",
    }
    v = table.get(u)
    if v is None:
        return None, (f"存储区「{s}」认不出——只认 STATIC / TEMP / IN / OUT / "
                      f"IN_OUT（本地变量表里那五栏）")
    return v, None


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in YES:
        return True
    if s in NO:
        return False
    return None


def parse_fw(text: str | None) -> tuple[int, int] | None:
    s = _up(text)
    if not s:
        return None
    m = re.search(r"V?(\d+)[.．](\d+)", s)
    if not m:
        m = re.search(r"V?(\d+)", s)
        if m:
            return int(m.group(1)), 0
        return None
    return int(m.group(1)), int(m.group(2))


def fw_ok(fw: tuple[int, int] | None) -> bool | None:
    """这八条指令要 V3.2 起。None 表示不知道。"""
    if fw is None:
        return None
    return fw >= FB_MIN


# ---------------------------------------------------------------- 后果推演
def area_effect(kind: str, area: str) -> str:
    """实例变量放在这个区，会怎样。"""
    if area == GOOD_AREA:
        return "实例状态存在 STATIC 里，跨周期保持——官方给的做法"
    if area == AREA_TEMP:
        if kind == KIND_EDGE:
            return ("TEMP 每周期不保持，实例里存的「上次查询状态」下一周期就没了，"
                    "沿指令会每周期都判成一次沿，输出退化成常通")
        if kind == KIND_CNT:
            return ("TEMP 每周期不保持，CV 下一周期回 0，永远到不了 PV，"
                    "Q 永远不会置位")
        return ("TEMP 每周期不保持，ET 每周期从 0 开始，永远到不了 PT，"
                "Q 永远不会置位")
    return ("参数区由调用方每次传值，实例状态不保存在 FB 内部——官方这一页只写了 "
            "STATIC 这一种做法，本包不认为放参数区能存住实例")


def store_effect(dtype: str, area: str) -> str:
    return area_effect(TYPES[dtype], area)


# ---------------------------------------------------------------- 载入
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

    rd = csv.DictReader(raw.lstrip("\r\n").splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    need = ("type", "area")
    for n in need:
        if n not in mapping.values():
            return [], (f"表头里至少要有「数据类型」与「存储区」两列（别名见文件头"
                        f"注释）。认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        dt, dt_err = parse_type(g.get("type"))
        area, area_err = parse_area(g.get("area"))
        rows.append({
            "line": i,
            "block": _s(g.get("block")),
            "var": _s(g.get("var")),
            "type_raw": _s(g.get("type")),
            "type": dt,
            "type_err": dt_err,
            "area_raw": _s(g.get("area")),
            "area": area,
            "area_err": area_err,
            "fw_raw": _s(g.get("fw")),
            "fw": parse_fw(g.get("fw")),
            "as_hold": parse_bool(g.get("as_hold")),
            "both_dir": parse_bool(g.get("both_dir")),
            "classic_res": parse_bool(g.get("classic_res")),
            "in_off_reset": parse_bool(g.get("in_off_reset")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    parts = [p for p in (r["block"], r["var"]) if p]
    if parts:
        return " / ".join(parts)
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _flag_name(field: str) -> str:
    return {
        "as_hold": "把沿当持续信号",
        "both_dir": "同周期CUCD都上升沿",
        "classic_res": "按经典定时器分辨率",
        "in_off_reset": "以为IN掉电Q就复位",
    }[field]


# 每个标记列只对哪些数据类型有意义
FLAG_SCOPE = {
    "as_hold": EDGE_TYPES,
    "both_dir": ("CTUD_DINT",),
    "classic_res": TMR_TYPES,
    "in_off_reset": ("IEC_TONR",),
}


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_fw = 0

    for r in rows:
        if r["type_err"]:
            _add(findings, "FB0", _label(r), r["type_err"])
            continue
        if r["area_err"]:
            _add(findings, "FB0", _label(r), r["area_err"])
            continue

        dt = r["type"]
        kind = TYPES[dt]

        # 标记列填在了不匹配的数据类型上——这一行本身填错了
        bad_flag = None
        for field, scope in FLAG_SCOPE.items():
            if r[field] is True and dt not in scope:
                bad_flag = (field, scope)
                break
        if bad_flag:
            field, scope = bad_flag
            _add(findings, "FB0", _label(r),
                 f"「{_flag_name(field)}」这一列只对 {' / '.join(scope)} 有意义，"
                 f"这一行的数据类型是 {dt}，请核对是不是填串行了")
            continue

        if r["fw"] is None:
            no_fw += 1

        ok = fw_ok(r["fw"])
        if ok is False:
            _add(findings, "FB1", _label(r),
                 f"固件 {r['fw_raw']} 上根本没有 {dt} 这条指令——官方原话"
                 f"「S7-200 SMART G2 从V3.2版本开始指令集新增了两种沿信号指令」，"
                 f"三种 IEC 计数器与三种 IEC 定时器也是同一批。这不是「配错了」，"
                 f"是「这一项不存在」，V3.1 及以下的变量表里选不到这个数据类型")
            continue

        if r["area"] == AREA_TEMP:
            _add(findings, "FB2", _label(r),
                 f"{dt} 的实例放在 TEMP 区——{area_effect(kind, AREA_TEMP)}。"
                 f"官方那三页给的唯一做法是「在本地变量表中新建静态变量 STATIC，"
                 f"数据类型选择 R_TRIG / F_TRIG，并分配变量名 RisingEdge、"
                 f"FallingEdge」，计数器与 IEC 定时器那两页写的是同一个做法")
            continue

        if r["area"] in AREA_PARAM:
            _add(findings, "FB3", _label(r),
                 f"{dt} 的实例放在 {r['area']} 参数区——{area_effect(kind, r['area'])}。"
                 f"官方三页只写了 STATIC 这一种做法，没有一句说参数区也可以")
            continue

        if r["as_hold"] is True:
            _add(findings, "FB4", _label(r),
                 f"{dt} 的输出只在一个循环周期内为 ON——官方原话「输出将在一个"
                 f"循环周期内为\"ON\"或\"1\"」。拿它直接驱一个要一直保持的输出，"
                 f"下一个周期就断了，要保持得自己用置位指令或另建一个 STATIC 位"
                 f"记住")
            continue

        if r["both_dir"] is True:
            _add(findings, "FB5", _label(r),
                 f"同一程序周期里 CU 与 CD 都出现上升沿时 CV 不变——官方原话"
                 f"「如果在一个程序周期内输入 CU 和 CD 都出现了一个信号上升沿，"
                 f"则参数 CV 的当前计数器值保持不变」。指望「加一次再减一次」或者"
                 f"「两边都算」，结果都是原地不动")
            continue

        if r["classic_res"] is True:
            _add(findings, "FB6", _label(r),
                 f"三种 IEC 定时器的分辨率都是 1 ms——官方原话「分辨率都是 1 ms」。"
                 f"经典定时器按编号分 {' / '.join(str(x) for x in CLASSIC_RES_MS)} ms "
                 f"三档，那套编号跟 IEC 定时器没有对应关系，按经典那套去推 PT 会"
                 f"差 10 倍到 100 倍")
            continue

        if r["in_off_reset"] is True:
            _add(findings, "FB7", _label(r),
                 f"IEC_TONR 的 Q 在 IN 掉电后仍保持置位——官方原话「即使检测到 IN "
                 f"下降沿，Q 仍保持置位」「RESET 强制复位 ET 和 Q」。想让 Q 掉，"
                 f"得给 RESET，光把 IN 断掉不会复位")
            continue

    if no_fw:
        blind.append(f"有 {no_fw} 行没给固件版本——这八条指令要 V3.2 起，"
                     f"版本墙这一条判不了")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"G2 功能块实例存储核对 —— {len(rows)} 个变量")
    L.append("=" * 56)
    L.append("")
    L.append("一览（实例放这儿会怎样）：")
    for r in rows:
        if r["type"] and r["area"]:
            eff = area_effect(TYPES[r["type"]], r["area"])
        elif r["type_err"]:
            eff = "数据类型认不出"
        elif r["area_err"]:
            eff = "存储区认不出"
        else:
            eff = "认不出"
        if len(eff) > 46:
            eff = eff[:44] + "…"
        var = r["var"] or f"第{r['line']}行"
        L.append(f"  {_pad(r['block'] or '-', 10)}{_pad(var, 16)}"
                 f"{_pad(r['type_raw'] or '-', 12)}{_pad(r['area_raw'] or '-', 9)}"
                 f"{eff}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>3}] {f['severity']:<5} {f['where']} —— {f['text']}")
        L.append("")
    else:
        L.append("没查出问题。")
        L.append("")

    if blind:
        L.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            L.append(f"  · {b}")
        L.append("")

    L.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        L.append(f"  · {b}")
    return "\n".join(L)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 功能块实例存储总账")
    L.append("=" * 56)
    L.append("")
    L.append("版本门槛：官方原话「S7-200 SMART G2 从V3.2版本开始指令集新增了")
    L.append("两种沿信号指令」——V3.1 及以下的变量表里选不到这些数据类型。")
    L.append("")
    L.append("八条指令分三类，三类都要在 FB 的本地变量表里建 STATIC：")
    L.append("  沿        R_TRIG（上升沿）    F_TRIG（下降沿）")
    L.append("  计数器    CTU_DINT            CTD_DINT            CTUD_DINT")
    L.append("  IEC定时器 IEC_TON             IEC_TONR            IEC_TOF")
    L.append("")
    L.append("官方给的唯一做法（原文）：")
    L.append("  「打开功能块 FB_2，在本地变量表中新建静态变量 STATIC，数据类型")
    L.append("   选择 R_TRIG / F_TRIG，并分配变量名 RisingEdge、FallingEdge」")
    L.append("  「在主程序中调用功能块并分配实例」")
    L.append("  三种 IEC 计数器与三种 IEC 定时器那两页写的是同一个做法，只是")
    L.append("  数据类型换成 CTU_DINT / IEC_TON 这一族。")
    L.append("")
    L.append("本地变量表五栏，只有 STATIC 存得住实例：")
    L.append("  STATIC   跨周期保持——实例放这里（官方做法）")
    L.append("  TEMP     每周期不保持——放这儿等于每周期重新建一个实例")
    L.append("  IN       调用方每次传值")
    L.append("  OUT      调用方每次收值")
    L.append("  IN_OUT   调用方给地址、被调块读写")
    L.append("")
    L.append("放 TEMP 的具体后果（按三类分）：")
    L.append("  沿       「上次查询状态」下一周期就没了，每周期都判成一次沿，")
    L.append("           输出退化成常通")
    L.append("  计数器   CV 每周期回 0，永远到不了 PV，Q 永远不会置位")
    L.append("  IEC定时器 ET 每周期从 0 开始，永远到不了 PT，Q 永远不会置位")
    L.append("")
    L.append("沿指令的硬数字（official）：")
    L.append("  R_TRIG  检测输入能流 CLK 的从\"0\"到\"1\"的状态变化，把 CLK 当前值")
    L.append("          与「指定实例中保存的上次查询状态」比较；输出在一个循环")
    L.append("          周期内为 ON")
    L.append("  F_TRIG  检测从\"1\"到\"0\"，上次查询状态「通过边沿存储位记录」")
    L.append("  注意    官方两页对「上次状态存哪儿」的措辞不同（一处说实例、")
    L.append("          一处说边沿存储位），本包不裁决、也不给字节数")
    L.append("")
    L.append("IEC 计数器的硬数字（official）：")
    L.append("  CTU_DINT   CU 上升沿 CV 加 1，直到数据类型上限；到上限后 CU 不再")
    L.append("             影响；CV ≥ PV 则 Q 置位；RESET 为 1 时 CV 复位为 0")
    L.append("  CTD_DINT   CD 上升沿 CV 减 1，直到 0；到 0 后 CD 不再影响；")
    L.append("             LOAD 为 1 时 CV 设为 PV；CV 等于 0 则 Q 置位")
    L.append("  CTUD_DINT  同一周期 CU 与 CD 都出现上升沿则 CV 保持不变；")
    L.append("             QU 条件 CV ≥ PV，QD 条件 CV ≤ 0（是小于等于，不是小于）；")
    L.append("             RESET 为 1 时 CU、CD、LOAD 都不影响")
    L.append("")
    L.append("IEC 定时器的硬数字（official）：")
    L.append("  分辨率    三种都是 1 ms，与经典定时器 1 / 10 / 100 ms 三档无关")
    L.append("  IEC_TON   IN 上升沿启动，ET 从 0 起，最大 2147483647；")
    L.append("            IN 变 0 则 ET 复位清零")
    L.append("  IEC_TONR  累积 IN 为 1 的时间，ET 到 PT 置 Q；即使 IN 下降沿，")
    L.append("            Q 仍保持置位；只有 RESET 能强制复位 ET 和 Q")
    L.append("  IEC_TOF   IN 上升沿置 Q，IN 下降沿开始计时，ET 到 PT 复位 Q；")
    L.append("            计时结束后在 IN 变回 1 之前保持计时结束时的状态")
    L.append("")
    L.append("官方 FAQ 里那个「定时器自动复位」的例子：")
    L.append("  1000 ms 后超时 → M0.0 置位 → 又去复位定时器 → 400 ms 之后 Q0.0")
    L.append("  接通，所以波形是 40% 低电平、60% 高电平。要点是复位靠程序自己")
    L.append("  给，IEC_TON 不会自己重来。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 子程序里沿指令同周期多次调用 → subr_check.py")
    L.append("  · 经典定时器编号与分辨率对应 → timer_check.py")
    L.append("  · 实例在 .smart 里的实际布局（离线读不到）")
    L.append("  · 多重背景实例的 DB 编号怎么分（官方没写）")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _demo_rows() -> list[list[str]]:
    return [
        # 干净三行
        ["FB_2", "RisingEdge", "R_TRIG", "STATIC", "V3.2", "否", "", "", ""],
        ["FB_3", "Count", "CTU_DINT", "STATIC", "V3.2", "", "否", "", ""],
        ["FB_4", "Delay", "IEC_TON", "STATIC", "V3.3", "", "", "否", ""],
        # FB1 版本墙
        ["FB_5", "RisingEdge", "R_TRIG", "STATIC", "V3.1", "否", "", "", ""],
        # FB2 放 TEMP
        ["FB_6", "FallingEdge", "F_TRIG", "TEMP", "V3.2", "否", "", "", ""],
        # FB3 放参数区
        ["FB_7", "Count", "CTU_DINT", "IN", "V3.2", "", "否", "", ""],
        # FB4 把沿当持续信号
        ["FB_8", "RisingEdge", "R_TRIG", "STATIC", "V3.2", "是", "", "", ""],
        # FB5 同周期双向
        ["FB_9", "UpDown", "CTUD_DINT", "STATIC", "V3.2", "", "是", "", ""],
        # FB6 按经典分辨率
        ["FB_10", "Delay", "IEC_TON", "STATIC", "V3.2", "", "", "是", ""],
        # FB7 以为 IN 掉电 Q 复位
        ["FB_11", "Hold", "IEC_TONR", "STATIC", "V3.2", "", "", "", "是"],
        # FB0 存储区认不出
        ["FB_12", "Edge", "R_TRIG", "全局", "V3.2", "否", "", "", ""],
        # FB0 标记列填串行
        ["FB_13", "Count", "CTU_DINT", "STATIC", "V3.2", "是", "", "", ""],
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["块", "变量", "数据类型", "存储区", "固件",
                "把沿当持续信号", "同周期CUCD都上升沿",
                "按经典定时器分辨率", "以为IN掉电Q就复位"])
    for r in _demo_rows():
        w.writerow(r)
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 功能块实例存储核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_st = sub.add_parser("store", help="算一个实例放这儿会怎样")
    p_st.add_argument("--kind", help="沿 / 计数器 / IEC定时器（可省，按数据类型推）")
    p_st.add_argument("--var", default="", help="变量名，如 RisingEdge")
    p_st.add_argument("--type", required=True,
                      help="R_TRIG / F_TRIG / CTU_DINT / CTD_DINT / CTUD_DINT / "
                           "IEC_TON / IEC_TONR / IEC_TOF")
    p_st.add_argument("--area", required=True,
                      help="STATIC / TEMP / IN / OUT / IN_OUT")
    p_st.add_argument("--fw", help="固件版本，如 V3.2")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="功能块实例表 CSV（实例、所属块、存储区）")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    if a.cmd == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.cmd == "store":
        dt, err = parse_type(a.type)
        if err:
            print(err, file=sys.stderr)
            return 3
        area, err = parse_area(a.area)
        if err:
            print(err, file=sys.stderr)
            return 3
        kind, err = parse_kind(a.kind)
        if err:
            print(err, file=sys.stderr)
            return 3
        if kind and kind != TYPES[dt]:
            print(f"种类「{a.kind}」与数据类型 {dt} 不匹配——{dt} 属于"
                  f"{KIND_ZH[TYPES[dt]]}", file=sys.stderr)
            return 3
        fw = parse_fw(a.fw)
        if a.fw and fw is None:
            print(f"固件「{a.fw}」认不出——给 V3.2 这样的写法", file=sys.stderr)
            return 3

        name = f"{a.var}（{dt}）" if a.var else dt
        print(f"实例 {name} 放在 {area}：")
        print("")
        print(f"  后果      {area_effect(TYPES[dt], area)}")
        print(f"  正确做法  本地变量表里新建 STATIC 变量，数据类型选 {dt}")
        print("")
        if fw is not None:
            if fw_ok(fw) is False:
                print(f"  版本墙    固件 {a.fw} 上没有 {dt} 这条指令，"
                      f"要 V3.2 起")
            else:
                print(f"  版本墙    固件 {a.fw} 有 {dt}")
        else:
            print("  版本墙    没给固件，判不了（这八条指令要 V3.2 起）")
        print("")
        print(f"  {dt} 的关键行为")
        for line in _type_facts(dt):
            print(f"    · {line}")
        return 0

    rows, err = load_rows(Path(a.csv))
    if err:
        print(err, file=sys.stderr)
        return 3

    if a.map:
        print(_map_text())
        print()

    findings, blind = check(rows)

    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows))

    if findings:
        return 1
    return 2 if blind else 0


def _type_facts(dtype: str) -> list[str]:
    if dtype == "R_TRIG":
        return [
            "检测输入能流 CLK 从\"0\"到\"1\"的变化",
            "把 CLK 当前值与「指定实例中保存的上次查询状态」比较",
            "输出只在一个循环周期内为 ON",
        ]
    if dtype == "F_TRIG":
        return [
            "检测输入能流 CLK 从\"1\"到\"0\"的变化",
            "上次查询状态「通过边沿存储位记录」",
            "输出只在一个循环周期内为 ON",
        ]
    if dtype == "CTU_DINT":
        return [
            "CU 上升沿 CV 加 1，直到数据类型上限",
            "到上限后 CU 的信号状态不再影响该指令",
            "CV ≥ PV 则 Q 置位",
            "RESET 为 1 时 CV 复位为 0",
        ]
    if dtype == "CTD_DINT":
        return [
            "CD 上升沿 CV 减 1，直到 0",
            "到 0 后 CD 不再影响该指令",
            "LOAD 为 1 时 CV 设为 PV",
            "CV 等于 0 则 Q 置位",
        ]
    if dtype == "CTUD_DINT":
        return [
            "同一周期 CU 与 CD 都出现上升沿则 CV 保持不变",
            "QU 条件 CV ≥ PV",
            "QD 条件 CV ≤ 0（是小于等于，不是小于）",
            "RESET 为 1 时 CU、CD、LOAD 都不影响",
        ]
    if dtype == "IEC_TON":
        return [
            f"分辨率 {IEC_RES_MS} ms",
            "IN 上升沿启动，ET 从 0 起",
            f"ET 最大能累计到 {ET_MAX}",
            "IN 变 0 则 ET 复位清零",
        ]
    if dtype == "IEC_TONR":
        return [
            f"分辨率 {IEC_RES_MS} ms",
            "累积 IN 为 1 的时间，ET 到 PT 置 Q",
            "即使检测到 IN 下降沿，Q 仍保持置位",
            "RESET 强制复位 ET 和 Q",
        ]
    return [
        f"分辨率 {IEC_RES_MS} ms",
        "IN 上升沿置 Q",
        "IN 下降沿开始计时，ET 到 PT 复位 Q",
        "计时结束后在 IN 变回 1 之前保持计时结束时的状态",
    ]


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
