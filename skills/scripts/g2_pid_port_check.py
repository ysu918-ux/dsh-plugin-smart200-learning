#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_pid_port_check.py — G1 到 G2 迁移里 PID 的后果核对（离线只读）。

一句话：PID 这一块的坑不在「迁不迁得过去」，而在**改不改向导**——不改，两种源版本
都是「功能一样、下载后可直接用」；改了，官方只在「V2.7 及以下 + 在 2.8 保存过 +
没改过向导」这一条下写了后果：先弹一个框，点「是」自动更新引脚，然后
ErrorCode 处还得自己补一个字节的地址。漏了最后这一步，块能编译、PID 不干活。

> 「如果要迁移的PID向导使用V2.8版本软件和固件创建的，那么迁移后PID功能和V2.8
> 版本一样，下载后可以直接使用。」

> 「低版本（V2.7及以下）PID项目，在V2.8版本软件打开并保存，但未在V2.8版本软件中
> 修改过PID向导，迁移到V3.2版本软件后如果不需要修改PID向导，则迁移后和之前功能
> 一样，下载后可以直接使用；如果需要修改PID向导，修改后编程界面会提示：『该POU
> 包含一个或多个对参数化子例程的无效引用，是否更新所有块调用参数？』点击『是』会
> 自动更新引脚参数，ErrorCode处需要添加一个字节的地址。」

> 「S7-200 SMART G2 与 S7-200 SMART一样，支持16路PID控制，支持模拟量输出及PWM
> 输出。」

包内 `pid-check.md` 讲的是 PID 组态本身（回路表偏移、采样时间、增益积分微分、
手自动切换、报警上下限），这一篇只讲迁移：**迁完功能还在不在、改向导会碰到什么、
ErrorCode 要不要补地址、回路数会不会变**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `pid_check.py` | PID 组态本身（回路表、Ts、Kc/Ti/Td、手自动、量程、回路数上限） | 不管迁移路径，也不管迁移后改向导会碰到什么 |
| `g2_migrate_check.py` | 整个工程的迁移方式与模块得失 | 只看模块层（DP01、信号板、补模块），不看 PID 这一块 |
| `g2_hsc_port_check.py` | 同一批迁移里 HSC 的后果 | 与 PID 无关 |
| `hw_diag_check.py` | 扩展模块诊断字 | 与迁移无关 |

官方页（西门子下载中心，2026-07-31）：

| 页 | 编号 | 内容 |
|---|---|---|
| PID移植 | materialaggregation_5486 | 两档源版本各自结果、改向导的提示框、ErrorCode 补一个字节、16 路与两种输出 |

用法
----
    python g2_pid_port_check.py map
    python g2_pid_port_check.py paths
    python g2_pid_port_check.py demo
    python g2_pid_port_check.py check 移植表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、源版本或迁移方式或回路数或
2.8 处理方式或改不改向导或点没点或 ErrorCode 或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 工程创建版本, 迁移方式, 源工程 PID 回路数,
    低版本工程在 2.8 里怎么处理过, 迁移后要不要改 PID 向导,
    迁移后点没点「是」更新引脚, ErrorCode 补没补一个字节的地址,
    期望迁移后 PID 回路数, 结论, 备注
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
SRC_VERSIONS = ("V2.7 及更早", "V2.8", "V3.0", "不确定")

# official：只有 V2.8 或 V3.0 创建的工程能迁；更早的要在 2.8 里打开并保存
MIGRATABLE_FROM = ("V2.8", "V3.0")

# official PID 页只写了 V2.8 与「V2.7 及以下」两档，V3.0 工程的 PID 后果没写
PID_DOCUMENTED_SRC = "V2.8"

METHODS = ("迁移", "打开", "不确定")

# official 原话是「在V2.8版本软件打开并保存，但未在V2.8版本软件中修改过PID向导」，
# 五个值正好把这一句拆成可判的格子
HANDLED28 = ("保存过没改", "保存过且改过", "没保存过", "不适用", "不确定")

REEDITS = ("要改", "不改", "不确定")
CLICKEDS = ("点了", "没点", "没遇到提示", "不确定")
ERRCODES = ("补了", "没补", "不知道")

VERDICTS = ("正常", "有风险", "不确定")

# official：「支持16路PID控制」。G2 与 G1 同一条；低于 V2.8 的老版本只有 8 路
# （见 pid-check.md 引的 PID 功能介绍页），所以源工程那一档另有上限。
MAX_LOOPS = 16
OLD_MAX_LOOPS = 8

CHECK_CODES = tuple(f"PD{i}" for i in range(7))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PD6"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PD0": "认不出与填错（源版本、迁移方式、回路数、2.8 处理方式、改不改向导、"
           "点没点「是」、ErrorCode、结论）",
    "PD1": "源工程创建于 V2.7 及更早，却没在 2.8 里打开并保存（官方：要先在 2.8 "
           "中打开并保存，然后迁移）",
    "PD2": "源工程低于 V2.8 却有超过 8 路 PID（那一代只有 8 个回路，版本或回路数"
           "填错了）",
    "PD3": "PID 回路数超过 16（官方：G2 与 S7-200 SMART 一样支持 16 路）",
    "PD4": "要改 PID 向导却没点「是」更新引脚参数（官方：点击「是」会自动更新"
           "引脚参数）",
    "PD5": "点了「是」但 ErrorCode 没补一个字节的地址（官方：ErrorCode 处需要"
           "添加一个字节的地址）",
    "PD6": "期望迁移后回路数与源工程不一致（官方：迁移后和之前功能一样，迁移不"
           "替你增删回路）",
}

BOUNDARY = [
    "只判这一行填的迁移路径与期待自不自洽，不读工程、不连设备、不改组态",
    "PID 组态本身（回路表偏移、采样时间、增益积分微分、手自动、量程、报警上下限）"
    "归 pid_check.py，这一篇不重复判",
    "信号板与扩展模块的迁移归 g2_migrate_check.py，HSC 那一块归 "
    "g2_hsc_port_check.py，本篇只讲 PID 这一块的后果",
    "官方这一页只写了「迁移」这条路（File -> Operations -> Migrate 或 Ctrl+M），"
    "用「打开」的 PID 后果没写，判不了",
    "官方只在「V2.7 及以下 + 在 2.8 打开保存过 + 未改过向导」那一条下写了改向导的"
    "提示与 ErrorCode 补地址，V2.8 与 V3.0 建的向导改起来会怎样没写，判不了",
    "官方用两张截图给「V2.8版本指令」与「V3.2版本指令」的差别，本包读不到图，"
    "引脚具体增删了哪一个判不了",
    "官方只说「ErrorCode处需要添加一个字节的地址」，没说为什么会丢、也没说该补"
    "哪个地址，本篇只判补没补、不判补在哪",
    "迁移后 PID 实际控制效果（超调、震荡、稳态误差）要下载后在线看曲线，离线判不了",
    "G2 的 PID 能力上限（16 路、模拟量输出与 PWM 输出）与 G1 相同，已在 "
    "pid-check.md 里讲过，本篇只在回路数上引用一次",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "src": ("src", "工程创建版本", "源版本", "原工程版本", "创建版本"),
    "method": ("method", "迁移方式", "怎么迁", "用哪个按钮", "打开还是迁移"),
    "loops": ("loops", "源工程 PID 回路数", "源回路数", "回路数", "几个回路",
              "源工程有几个 PID"),
    "handled": ("handled", "低版本工程在 2.8 里怎么处理过", "2.8 里怎么处理",
                "在 2.8 里处理过吗", "2.8 处理", "有没有在 2.8 保存"),
    "reedit": ("reedit", "迁移后要不要改 PID 向导", "要不要改向导", "改不改向导",
               "迁移后改向导吗", "还用改吗"),
    "clicked": ("clicked", "迁移后点没点「是」更新引脚", "点没点是",
                "有没有点是", "点了吗", "更新引脚了吗"),
    "errcode": ("errcode", "ErrorCode 补没补一个字节的地址", "ErrorCode",
                "补地址了吗", "ErrorCode 地址"),
    "wantloops": ("wantloops", "期望迁移后 PID 回路数", "期望回路数",
                  "迁移后几个回路", "迁完回路数"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "没有", "关")

_LOOP_SUFFIX = "路个条组回数PID/·()（）"


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚")


def parse_src(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    # 2.8 必须先于 2.7 判：低版本写法里也可能带上「2.8」这两个字符
    if "2.8" in u:
        return "V2.8", None
    if "3.0" in u or u == "V3":
        return "V3.0", None
    for old in ("2.7", "2.6", "2.5", "2.4", "2.3", "2.2", "2.1", "2.0"):
        if old in u:
            return "V2.7 及更早", None
    if "更早" in u or "以前" in u or "老版本" in u or "早期" in u or "低版本" in u:
        return "V2.7 及更早", None
    return None, (f"工程创建版本「{s}」认不出——只认 V2.7 及更早 / V2.8 / V3.0 / "
                  "不确定")


def parse_method(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    # 迁移先判：「先打开再迁移」这种写法落在这条路上，它说的确实是迁移
    if "迁移" in u or "MIGRATE" in u or "CTRL+M" in u or "转换" in u:
        return "迁移", None
    if "打开" in u or "OPEN" in u or "直接开" in u:
        return "打开", None
    return None, f"迁移方式「{s}」认不出——只认 迁移 / 打开 / 不确定"


def parse_loops(text: str | None) -> tuple[int | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    m = re.search(r"\d+", u)
    if not m:
        return None, (f"回路数「{s}」认不出——填数字（0 表示没有 PID 回路），"
                      "或填不确定")
    rest = u[:m.start()] + u[m.end():]
    if rest.strip(_LOOP_SUFFIX):
        return None, (f"回路数「{s}」认不出——只认数字加「路 / 个 / 回路」这类写法，"
                      "或填不确定")
    return int(m.group(0)), None


def parse_handled28(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不适用" in u or "无关" in u or "跳过" in u:
        return "不适用", None
    # 否定先判：「没保存过」里含着「保存过」
    if ("没保存" in u or "未保存" in u or "没打开" in u or "没在" in u
            or "没有保存" in u):
        return "没保存过", None
    # 再判改没改：「保存过没改」里含着「没改」，「没改过」里含着「改过」
    if "没改" in u or "未改" in u or "没修改" in u or "没有改" in u:
        return "保存过没改", None
    if "改过" in u or "修改过" in u or "改动了" in u:
        return "保存过且改过", None
    if "保存" in u:
        return "保存过没改", None
    return None, (f"在 2.8 里的处理方式「{s}」认不出——只认 保存过没改 / "
                  "保存过且改过 / 没保存过 / 不适用 / 不确定")


def parse_reedit(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「不改」里含着「改」，「不需要修改」里含着「修改」
    if ("不改" in u or "不用改" in u or "不需要" in u or "不打算" in u
            or "没打算" in u or "无需" in u or "不用动" in u):
        return "不改", None
    if "要改" in u or "需要改" in u or "改" in u or "修改" in u or "动一下" in u:
        return "要改", None
    return None, f"改不改向导「{s}」认不出——只认 要改 / 不改 / 不确定"


def parse_clicked(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 「没遇到提示」先于「点了」判，两者是不同的事
    if ("没遇到" in u or "没弹" in u or "没提示" in u or "没有提示" in u
            or "没看到" in u or "没出现" in u):
        return "没遇到提示", None
    # 否定先判：「点了否」里含着「点了」
    if ("没点" in u or "没按" in u or "没确认" in u or "点了否" in u
            or "选了否" in u or "没更新" in u or "没理会" in u):
        return "没点", None
    if ("点了" in u or "按了" in u or "确认了" in u or "选了是" in u
            or "更新了" in u):
        return "点了", None
    return None, (f"点没点「是」「{s}」认不出——只认 点了 / 没点 / 没遇到提示 / "
                  "不确定")


def parse_errcode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不知道", None
    # 否定先判：「没补」里含着「补」
    if ("没补" in u or "未补" in u or "没加" in u or "没填" in u
            or "没给" in u or "不需要" in u or "没写" in u):
        return "没补", None
    if ("补了" in u or "加了" in u or "填了" in u or "给了" in u
            or "补上" in u or "有地址" in u or "写上了" in u):
        return "补了", None
    return None, (f"ErrorCode 补没补「{s}」认不出——只认 补了 / 没补 / 不知道")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("正常", "没问题", "OK", "好", "无风险"):
        return "正常", None
    if u in ("有风险", "风险", "有问题", "要改", "不通过"):
        return "有风险", None
    if _unknown(u):
        return "不确定", None
    return None, f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定"


def parse_bool(text: str | None) -> bool | None:
    s = _s(text)
    if not s:
        return None
    u = _up(s)
    if u in (x.upper() for x in NO):
        return False
    if u in (x.upper() for x in YES):
        return True
    return None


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
    need = ("seg", "src", "method", "loops", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "src": "工程创建版本", "method": "迁移方式",
              "loops": "源工程 PID 回路数", "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_seg"] = _s(r.get("seg")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    seg = r.get("_seg") or r.get("seg") or "?"
    return f"第 {seg} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _is_num(v) -> bool:
    return isinstance(v, int)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        src, e_src = parse_src(r.get("src"))
        method, e_method = parse_method(r.get("method"))
        loops, e_loops = parse_loops(r.get("loops"))
        handled, e_handled = parse_handled28(r.get("handled"))
        reedit, e_reedit = parse_reedit(r.get("reedit"))
        clicked, e_clicked = parse_clicked(r.get("clicked"))
        errc, e_errc = parse_errcode(r.get("errcode"))
        want, e_want = parse_loops(r.get("wantloops"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- PD0 认不出与填错
        errs = [e for e in (e_src, e_method, e_loops, e_handled, e_reedit,
                            e_clicked, e_errc, e_want, e_vd) if e]
        if errs:
            _add(findings, "PD0", where, errs[0])
            continue

        no_pid = (_is_num(loops) and loops == 0
                  and _is_num(want) and want == 0)

        # ---- 「打开」这条路：官方只写了「迁移」
        if method == "打开":
            if _is_num(want) and want > MAX_LOOPS:
                _add(findings, "PD3", where,
                     f"期望 {want} 路 PID——官方：「S7-200 SMART G2 与 S7-200 "
                     "SMART一样，支持16路PID控制」，16 是上限，G2 没有放开这个数")
                continue
            if _is_num(loops) and loops > MAX_LOOPS:
                _add(findings, "PD3", where,
                     f"源工程填了 {loops} 路 PID——官方：「支持16路PID控制」，"
                     "超过 16 的回路数在 G1 与 G2 上都建不出来，这一格先怀疑填错")
                continue
            if (not no_pid and _is_num(loops) and _is_num(want)
                    and loops != want):
                _add(findings, "PD6", where,
                     f"源工程 {loops} 路、期望迁移后 {want} 路——官方对两档源版本"
                     "都写「迁移后和之前功能一样」，迁移不会替你增删回路；少掉的"
                     "回路要确认程序里没调用对应 PID 指令块，新增的回路要重新走"
                     "向导生成回路表与中断")
                continue
            if not no_pid:
                blind.append(
                    f"{where}：迁移方式填了「打开」——官方这一页只写了「迁移」"
                    "（File -> Operations -> Migrate 或 Ctrl+M），用「打开」迁"
                    "过去 PID 会变成什么样没写，判不了")
            continue

        # ---- PD1 版本门槛
        if src == "V2.7 及更早" and handled == "没保存过":
            _add(findings, "PD1", where,
                 "源工程创建于 V2.7 及更早，却没在 2.8 里打开并保存——官方："
                 "「只有使用 STEP 7-Micro/WIN SMART（2.8 版）或 STEP 7-Micro/WIN "
                 "SMART V3（3.0 版）创建的项目才能迁移到 3.2 版。对于在 "
                 "STEP 7-Micro/WIN SMART（2.8 版）之前版本中创建的项目，需要在 "
                 "2.8 版 中打开并保存，然后将其迁移到 STEP 7-Micro/WIN SMART V3"
                 "（3.2 版）」")
            continue

        # ---- PD2 老版本回路数上限
        if (src == "V2.7 及更早" and _is_num(loops)
                and loops > OLD_MAX_LOOPS):
            _add(findings, "PD2", where,
                 f"源工程创建于 V2.7 及更早，却填了 {loops} 路 PID——低于 V2.8 的"
                 f"版本只有 {OLD_MAX_LOOPS} 个回路（16 路是从 V2.8 才有的），"
                 "要么工程创建版本填错了，要么回路数填错了，两种都得回去核")
            continue

        # ---- PD3 回路数超过 16
        if _is_num(want) and want > MAX_LOOPS:
            _add(findings, "PD3", where,
                 f"期望 {want} 路 PID——官方：「S7-200 SMART G2 与 S7-200 SMART"
                 "一样，支持16路PID控制」，16 是上限，G2 没有放开这个数")
            continue
        if _is_num(loops) and loops > MAX_LOOPS:
            _add(findings, "PD3", where,
                 f"源工程填了 {loops} 路 PID——官方：「支持16路PID控制」，"
                 "超过 16 的回路数在 G1 与 G2 上都建不出来，这一格先怀疑填错")
            continue

        # ---- PD4 / PD5 改向导那两个坑（官方只写了低版本这一条）
        documented = (src == "V2.7 及更早" and handled == "保存过没改"
                      and not no_pid)
        if documented and reedit == "要改":
            if clicked == "没点":
                _add(findings, "PD4", where,
                     "要改 PID 向导却没点「是」——官方：「如果需要修改PID向导，"
                     "修改后编程界面会提示：『该POU包含一个或多个对参数化子例程的"
                     "无效引用，是否更新所有块调用参数？』点击『是』会自动更新引脚"
                     "参数」。不点，引脚参数就还是旧的，块调用与向导生成的新接口"
                     "对不上")
                continue
            if clicked == "点了" and errc == "没补":
                _add(findings, "PD5", where,
                     "点了「是」但 ErrorCode 没补一个字节的地址——官方在「会自动"
                     "更新引脚参数」后面紧跟一句「ErrorCode处需要添加一个字节的"
                     "地址」。这一步最容易漏：块能编译、下载也能跑，PID 就是不动作，"
                     "或者 ErrorCode 读出乱值")
                continue

        # ---- PD6 回路数被改了
        if (not no_pid and _is_num(loops) and _is_num(want)
                and loops != want):
            _add(findings, "PD6", where,
                 f"源工程 {loops} 路、期望迁移后 {want} 路——官方对两档源版本都写"
                 "「迁移后和之前功能一样」，迁移不会替你增删回路；少掉的回路要确认"
                 "程序里没调用对应 PID 指令块，新增的回路要重新走向导生成回路表与"
                 "中断")
            continue

        # ---- 盲区
        if src is None:
            blind.append(f"{where}：没填工程创建版本（判不了能不能直接迁）")
        elif src == "不确定":
            blind.append(f"{where}：工程创建版本填了不确定（判不了能不能直接迁）")
        elif src == "V3.0":
            blind.append(f"{where}：工程是 V3.0 建的——官方这一页只写了 V2.8 与 "
                         "V2.7 及以下两档的 PID 后果，V3.0 工程迁过去 PID 怎么处理"
                         "没写，判不了")
        if method is None:
            blind.append(f"{where}：没填迁移方式（判不了是「迁移」还是「打开」）")
        elif method == "不确定":
            blind.append(f"{where}：迁移方式填了不确定（判不了用哪个按钮）")
        if loops is None:
            blind.append(f"{where}：没填源工程 PID 回路数（判不了有没有 PID 要迁）")
        elif loops == "不确定":
            blind.append(f"{where}：源工程回路数填了不确定（判不了有没有 PID 要迁）")
        if want is None:
            blind.append(f"{where}：没填期望迁移后回路数（判不了回路数会不会变）")
        elif want == "不确定":
            blind.append(f"{where}：期望回路数填了不确定（判不了回路数会不会变）")
        if src == "V2.7 及更早":
            if handled is None:
                blind.append(f"{where}：没填低版本工程在 2.8 里怎么处理过"
                             "（判不了能不能直接迁）")
            elif handled == "不确定":
                blind.append(f"{where}：2.8 里的处理方式填了不确定"
                             "（判不了能不能直接迁）")
            elif handled == "不适用":
                blind.append(f"{where}：源工程是 V2.7 及更早，却又填「不适用」——"
                             "两处对不上，判不了")
            elif handled == "保存过且改过":
                blind.append(
                    f"{where}：低版本工程在 2.8 里改过向导——官方只写了「未在 "
                    "V2.8 版本软件中修改过PID向导」这一条，改过的迁过去会怎样没写，"
                    "判不了（改向导时会弹「该POU包含一个或多个对参数化子例程的无效"
                    "引用」，点「是」后 ErrorCode 处需要添加一个字节的地址——这两句"
                    "官方只写在前一条下）")
        if no_pid:
            if vd is None:
                blind.append(f"{where}：没填结论（判不了这一行要不要往下追）")
            elif vd == "不确定":
                blind.append(f"{where}：结论填了不确定（这一行要不要往下追还没定）")
            continue
        if reedit is None:
            blind.append(f"{where}：没填迁移后要不要改 PID 向导"
                         "（判不了会不会碰到提示框与 ErrorCode）")
        elif reedit == "不确定":
            blind.append(f"{where}：改不改向导填了不确定"
                         "（判不了会不会碰到提示框与 ErrorCode）")
        if reedit == "要改":
            if clicked is None:
                blind.append(f"{where}：没填点没点「是」（判不了引脚参数更新没有）")
            elif clicked == "不确定":
                blind.append(f"{where}：点没点「是」填了不确定"
                             "（判不了引脚参数更新没有）")
            elif clicked == "没遇到提示":
                blind.append(f"{where}：填了要改向导又说没遇到提示——官方写的是"
                             "「修改后编程界面会提示」，两处对不上，判不了改的到底"
                             "是不是 PID 向导")
            if clicked == "点了":
                if errc is None:
                    blind.append(f"{where}：没填 ErrorCode 补没补一个字节的地址"
                                 "（判不了 PID 会不会不动作）")
                elif errc == "不知道":
                    blind.append(f"{where}：ErrorCode 补没补填了不知道"
                                 "（判不了 PID 会不会不动作）")
        if reedit == "不改" and clicked == "点了":
            blind.append(f"{where}：填了不改向导却又点了「是」——判不了点的是哪个"
                         "提示，也判不了 ErrorCode 要不要补")
        if clicked == "没点" and errc == "补了":
            blind.append(f"{where}：没点「是」却补了 ErrorCode 地址——引脚还没更新"
                         "就补地址，判不了补在了哪个引脚上")
        if src == "V2.8" and reedit == "要改":
            blind.append(
                f"{where}：向导是 V2.8 建的又要改——官方只写了「迁移后PID功能和"
                "V2.8版本一样，下载后可以直接使用」，改向导会不会弹「该POU包含"
                "一个或多个对参数化子例程的无效引用」、要不要给 ErrorCode 补一个"
                "字节的地址，这一页没写，判不了")
        if vd is None:
            blind.append(f"{where}：没填结论（判不了这一行要不要往下追）")
        elif vd == "不确定":
            blind.append(f"{where}：结论填了不确定（这一行要不要往下追还没定）")

    return findings, blind


# ---------------------------------------------------------------- 输出
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但有盲区 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("盲区（不是通过，是判不了）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这一张表里的迁移路径与期待自洽：版本门槛过了、回路数没超上限、"
                   "要改向导的记得点了「是」并把 ErrorCode 的地址补上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G1 到 G2 迁移里的 PID")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-07-31")
    L.append("  《PID移植》 materialaggregation_5486")
    L.append("")
    L.append("一句话定位：")
    L.append("  不改向导，两档源版本都是「功能一样、下载后可直接用」；")
    L.append("  改向导，只有低版本那一条写了后果——弹框、点「是」、ErrorCode 补地址。")
    L.append("")
    L.append("四个格子（源版本 × 改不改向导）：")
    L.append("  V2.8 建的            不改：功能与 V2.8 一样，下载后可直接用")
    L.append("                       要改：官方没写")
    L.append("  V2.7 及以下、2.8 保存过且没改过向导")
    L.append("                       不改：功能与原来一样，下载后可直接用")
    L.append("                       要改：弹「该POU包含一个或多个对参数化子例程")
    L.append("                             的无效引用，是否更新所有块调用参数？」")
    L.append("                             -> 点「是」自动更新引脚参数")
    L.append("                             -> ErrorCode 处需要添加一个字节的地址")
    L.append("  V2.7 及以下、2.8 里改过向导   官方没写")
    L.append("  V3.0 建的                    官方没写")
    L.append("")
    L.append("版本门槛（两条都写在迁移说明里）：")
    L.append("  只有 2.8 或 V3(3.0) 建的工程能迁；更早的要在 2.8 里打开并保存。")
    L.append("")
    L.append("能力上限（与 G1 相同）：")
    L.append("  16 路 PID、模拟量输出、PWM 输出。低于 V2.8 的老版本只有 8 路。")
    L.append("")
    L.append("七条码（同一个问题只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：PD0 -> PD1 -> PD2 -> PD3 -> PD4 -> PD5 -> PD6")
    L.append("  认不出最先、版本门槛是前提、老版本回路数先核、目标上限再核、")
    L.append("  改向导的两个坑按操作顺序排、回路数变动是最后的外围提醒。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只读：不读工程、不连设备、不改组态。")
    L.append("PID 组态本身（回路表、采样时间、增益积分微分、手自动、量程）归")
    L.append("pid_check.py，这一篇不重复。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("PID 迁移的四条分支：源版本 × 改不改向导")
    L.append("")
    L.append("【源版本】V2.7 及更早")
    L.append("  没在 2.8 里打开保存")
    L.append("    结果   迁不了")
    L.append("    办法   先在 2.8 版里打开并保存，再迁移到 3.2")
    L.append("  在 2.8 里保存过、没改过向导")
    L.append("    不改向导")
    L.append("      结果   功能与原来一样，下载后可直接使用")
    L.append("    要改向导")
    L.append("      第一步  改完编程界面提示：")
    L.append("              「该POU包含一个或多个对参数化子例程的无效引用，")
    L.append("               是否更新所有块调用参数？」")
    L.append("      第二步  点「是」，自动更新引脚参数")
    L.append("      第三步  ErrorCode 处需要添加一个字节的地址")
    L.append("  在 2.8 里改过向导")
    L.append("    结果   官方没写")
    L.append("")
    L.append("【源版本】V2.8")
    L.append("  不改向导")
    L.append("    结果   功能与 V2.8 一样，下载后可直接使用")
    L.append("  要改向导")
    L.append("    结果   官方没写")
    L.append("")
    L.append("【源版本】V3.0")
    L.append("  结果   官方这一页没写 V3.0 工程的 PID 后果")
    L.append("")
    L.append("【能力】与 G1 相同")
    L.append("  回路数  16 路（低于 V2.8 的老版本 8 路）")
    L.append("  输出    模拟量输出、PWM 输出")
    L.append("")
    L.append("【另一条路】「打开」")
    L.append("  官方这一页只写了「迁移」（File -> Operations -> Migrate 或 Ctrl+M），")
    L.append("  用「打开」迁过去 PID 会变成什么样，没写。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "src": "V2.8", "method": "迁移", "loops": "4", "handled": "不适用",
        "reedit": "不改", "clicked": "", "errcode": "", "wantloops": "4",
        "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    # 干净四行
    mk(1)                                              # V2.8 不改向导
    mk(2, src="V2.7 及更早", handled="保存过没改")       # 低版本不改向导
    mk(3, src="V2.7 及更早", handled="保存过没改",
       reedit="要改", clicked="点了", errcode="补了")    # 低版本要改、三步都做了
    mk(4, loops="0", wantloops="0", reedit="",
       handled="不适用")                                # 没有 PID
    # PD1
    mk(5, src="V2.7 及更早", handled="没保存过")
    mk(6, src="更早的版本", handled="没在 2.8 里打开保存")
    # PD2
    mk(7, src="V2.7 及更早", handled="保存过没改", loops="12", wantloops="12")
    mk(8, src="V2.7 及更早", handled="保存过没改", loops="9", wantloops="9")
    # PD3
    mk(9, wantloops="20")
    mk(10, loops="20", wantloops="16")
    # PD4 / PD5
    mk(11, src="V2.7 及更早", handled="保存过没改", reedit="要改",
       clicked="没点")
    mk(12, src="V2.7 及更早", handled="保存过没改", reedit="要改",
       clicked="点了", errcode="没补")
    # PD6
    mk(13, loops="4", wantloops="2")
    mk(14, loops="4", wantloops="6")
    # 盲区
    mk(15, src="")
    mk(16, method="")
    mk(17, loops="")
    mk(18, wantloops="")
    mk(19, reedit="")
    mk(20, src="V2.7 及更早", handled="保存过没改", reedit="要改", clicked="")
    mk(21, src="V2.7 及更早", handled="保存过没改", reedit="要改",
       clicked="点了", errcode="不知道")
    mk(22, src="V3.0")
    mk(23, method="打开")
    mk(24, src="V2.7 及更早", handled="保存过且改过")
    mk(25, src="V2.7 及更早", handled="不确定")
    mk(26, src="V2.7 及更早", handled="保存过没改", reedit="要改",
       clicked="没遇到提示")
    mk(27, reedit="不改", clicked="点了")
    mk(28, src="V2.8", reedit="要改")
    mk(29, verdict="")
    mk(30, src="V2.7 及更早", handled="不适用")
    # PD0
    mk(31, method="拖进去")
    mk(32, loops="几路")
    mk(33, handled="随便")
    mk(34, src="V2.8", reedit="要改", clicked="没点", errcode="补了")
    return rows


def _demo_csv() -> str:
    order = ["seg", "src", "method", "loops", "handled", "reedit", "clicked",
             "errcode", "wantloops", "verdict", "note"]
    head = ["段号", "工程创建版本", "迁移方式", "源工程 PID 回路数",
            "低版本工程在 2.8 里怎么处理过", "迁移后要不要改 PID 向导",
            "迁移后点没点「是」更新引脚", "ErrorCode 补没补一个字节的地址",
            "期望迁移后 PID 回路数", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G1 到 G2 迁移里 PID 的后果核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="四个格子、版本门槛、七条码")
    sub.add_parser("paths", help="源版本 × 改不改向导的四条分支")
    sub.add_parser("demo", help="输出三十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对移植表")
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
