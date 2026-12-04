#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_hsc_port_check.py — G1 到 G2 迁移里高速计数器的后果核对（离线只读）。

一句话：HSC 这块的坑不在「迁不迁得过去」，而在**两条路 × 三种 CPU 出来的结果不一样**，
而且经济型 CR 是硬失败——不换标准型 CPU 就根本打不开。

> 「在 STEP 7‑Micro/WIN SMART（2.8 版）中创建的带有 HSC 的项目，若CPU为标准型CPU
> ST/SR40、ST/SR60，使用V3.2版本STEP 7‑Micro/WIN SMART打开项目后，CPU类型保持不变，
> 订货号发生变化，CPU固件版本会调整为V3.0。程序调用均保持原状，不必调整。」

> 「在 STEP 7‑Micro/WIN SMART（2.8 版）中创建的带有 HSC 的项目，若CPU为标准型CPU
> ST/SR20、ST/SR30，使用V3.2版本STEP 7‑Micro/WIN SMART打开项目后，CPU类型变更为
> ST32，订货号发生变化，CPU固件版本会调整为V3.2。HSC向导、输入滤波设置、程序调用
> 均保持原状，不必调整。」

> 「在 STEP 7‑Micro/WIN SMART（2.8版）中创建的带有 HSC 的项目，若CPU为经济型CPU
> CR20s/CR30s/CR40s/CR60s、CR40/CR60，此时使用STEP 7‑Micro/WIN SMART（V3.2版）打开
> 项目时提示打开失败。可在 STEP 7‑Micro/WIN SMART（2.8 版）中将CPU更换为标准型CPU
> 后再执行打开操作。」

包内 `hsc-check.md` 讲的是组态本身（模式、滤波、地址、中断、倍频、能力上限），
这一篇只讲迁移：**迁完之后型号变不变、固件变成几、向导要不要重设**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `hsc_check.py` | HSC 组态本身（模式、输入点、滤波、地址、中断、倍频） | 不管迁移路径，也不管迁移后型号与固件怎么变 |
| `g2_migrate_check.py` | 整个工程的迁移方式与模块得失 | 只看模块层（DP01、信号板、补模块），不看 HSC 这块 |
| `hw_diag_check.py` | 扩展模块诊断字 | 与迁移无关 |

官方页（西门子下载中心，2026-09-30）：

| 页 | 编号 | 内容 |
|---|---|---|
| HSC移植 | materialaggregation_5590 | 打开与迁移两条路、三种 CPU 各自结果、经济型硬失败、迁移后必做 |
| PID移植 | materialaggregation_5486 | 同一批迁移规则（V2.8 起才能迁、更早要先在 2.8 保存） |

用法
----
    python g2_hsc_port_check.py map
    python g2_hsc_port_check.py paths
    python g2_hsc_port_check.py demo
    python g2_hsc_port_check.py check 移植表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、源版本或 CPU 或迁移方式或型号或
固件或重设写法或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 工程创建版本, 源 CPU 型号, 迁移方式, 源工程有没有 HSC 向导,
    迁移后还用不用 HSC, 期望迁移后 CPU 型号, 期望迁移后固件,
    期望订货号变不变, 迁移后重设时钟信号与滤波, 结论, 备注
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

# official HSC 页只写了 V2.8 工程的两条路径，V3.0 工程的 HSC 后果没写
HSC_DOCUMENTED_SRC = "V2.8"

CPUS = ("ST20/SR20", "ST30/SR30", "ST40/SR40", "ST60/SR60",
        "CR20s", "CR30s", "CR40s", "CR60s", "CR40", "CR60", "ST32", "不确定")

# official：V3.0 不支持 ST/SR20、ST/SR30 与 CR/CRs —— 但 HSC 页写的是
# 「用 V3.2 打开 ST/SR20、ST/SR30 会变成 ST32」，两条并不冲突：
# 前者说的是「迁到 V3.0」，后者说的是「迁到 G2（V3.2）」。
STD_20_30 = ("ST20/SR20", "ST30/SR30")
STD_40_60 = ("ST40/SR40", "ST60/SR60")
ECONOMY = ("CR20s", "CR30s", "CR40s", "CR60s", "CR40", "CR60")

METHODS = ("打开", "迁移", "不确定")

HAS_HSC = ("有", "无", "不确定")
STILL_HSC = ("继续用", "不用了", "不确定")

WANT_MODELS = ("ST32", "保持原型号", "不确定")
WANT_FWS = ("V3.0", "V3.2", "不确定")
ORDER_NOS = ("变", "不变", "不确定")
RESETS = ("设了", "没设", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"HS{i}" for i in range(9))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["HS8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "HS0": "认不出与填错（源版本、CPU 型号、迁移方式、有没有 HSC、还用不用、"
           "期望型号、期望固件、订货号、重设写法、结论）",
    "HS1": "源工程创建于 V2.8 之前（要先在 2.8 里打开并保存，再迁到 V3.2）",
    "HS2": "经济型 CR 用「打开」（官方：提示打开失败，要先把 CPU 换成标准型）",
    "HS3": "经济型 CR 用「迁移」（官方：提示迁移失败，要先把 CPU 换成标准型）",
    "HS4": "用「迁移」却期望 CPU 型号保持原样（迁移一律变成 ST32）",
    "HS5": "「打开」迁 ST/SR40、60 却期望固件 V3.2（官方：调整为 V3.0）",
    "HS6": "「打开」迁 ST/SR20、30 却期望型号不变或固件 V3.0（官方：变 ST32、V3.2）",
    "HS7": "迁移后没重开 HSC 向导选时钟信号与滤波时间（官方：需要设）",
    "HS8": "期望订货号不变（官方：订货号发生变化）",
}

BOUNDARY = [
    "只判这一行填的迁移路径与期待自不自洽，不读工程、不连设备、不改组态",
    "HSC 组态本身（模式、输入点、滤波数值、地址、中断、倍频上限）归 "
    "hsc_check.py，这一篇不重复判",
    "经济型 CR 换成标准型之后具体选哪一档，官方只说「更换为标准型CPU」，本包不替"
    "用户选型",
    "「打开」在 ST/SR20、30 上会清空信号板与扩展模块配置，这条代价归 "
    "g2_migrate_check.py 的 MG2，本篇只讲 HSC 这一块的后果",
    "工程是 V3.0 创建的，官方 HSC 移植页只写了 V2.8 工程的两条路径，V3.0 工程迁"
    "过去 HSC 怎么处理没写，判不了",
    "迁移后 HSC 实际能不能计数，要下载后在线看计数与中断，离线判不了",
    "输入滤波的具体数值怎么配，归 hsc_check.py；这一篇只判「有没有重设」",
    "G2 的 HSC 能力上限（8 路、200 kHz、4 倍频 800 kHz、I0.0~I1.7 可配）已在 "
    "hsc-check.md 里，这一篇不重复",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "src": ("src", "工程创建版本", "源版本", "原工程版本", "创建版本"),
    "cpu": ("cpu", "源 CPU 型号", "源 CPU", "CPU 型号", "原 CPU", "CPU"),
    "method": ("method", "迁移方式", "怎么迁", "用哪个按钮", "打开还是迁移"),
    "hashsc": ("hashsc", "源工程有没有 HSC 向导", "有没有 HSC", "有 HSC 吗",
               "HSC 向导", "用了 HSC 没有"),
    "still": ("still", "迁移后还用不用 HSC", "还用不用", "迁移后还用吗",
              "HSC 还要不要"),
    "wantmodel": ("wantmodel", "期望迁移后 CPU 型号", "期望型号", "型号期待",
                  "迁完是什么型号"),
    "wantfw": ("wantfw", "期望迁移后固件", "期望固件", "固件期待",
               "迁完是哪个固件"),
    "order": ("order", "期望订货号变不变", "订货号", "订货号变吗",
              "备件要不要改"),
    "reset": ("reset", "迁移后重设时钟信号与滤波", "重设向导", "重设",
              "有没有重设", "时钟与滤波"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "没有", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查")


def parse_src(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "2.8" in u:
        return "V2.8", None
    if "3.0" in u or u == "V3":
        return "V3.0", None
    for old in ("2.7", "2.6", "2.5", "2.4", "2.3", "2.2", "2.1", "2.0"):
        if old in u:
            return "V2.7 及更早", None
    if "更早" in u or "以前" in u or "老版本" in u or "早期" in u:
        return "V2.7 及更早", None
    return None, (f"工程创建版本「{s}」认不出——只认 V2.7 及更早 / V2.8 / V3.0 / "
                  "不确定")


def parse_cpu(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").replace("/", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ST32" in u:
        return "ST32", None
    # 紧凑型六个型号：CR20s / CR30s / CR40s / CR60s 与 CR40 / CR60。
    # CR40s 要先于 CR40 判，否则 CR40s 会被当成 CR40——这两台机器更新方式相反。
    for n in ("20", "30", "40", "60"):
        if f"CR{n}S" in u:
            return f"CR{n}s", None
    for n in ("40", "60"):
        if f"CR{n}" in u:
            return f"CR{n}", None
    for n in ("20", "30", "40", "60"):
        if f"ST{n}" in u or f"SR{n}" in u:
            return f"ST{n}/SR{n}", None
    return None, (f"CPU 型号「{s}」认不出——只认 ST20/SR20 / ST30/SR30 / "
                  "ST40/SR40 / ST60/SR60 / CR20s / CR30s / CR40s / CR60s / "
                  "CR40 / CR60 / ST32 / 不确定")


def parse_method(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if "迁移" in u or "MIGRATE" in u or "CTRL+M" in u or "转换" in u:
        return "迁移", None
    if "打开" in u or "OPEN" in u or "直接开" in u:
        return "打开", None
    return None, f"迁移方式「{s}」认不出——只认 打开 / 迁移 / 不确定"


def parse_has_hsc(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没用" in u or "没用过" in u or "没有" in u or "无" in u or "不用" in u:
        return "无", None
    if "有" in u or "用了" in u or "用过" in u or "用着" in u:
        return "有", None
    return None, f"有没有 HSC 向导「{s}」认不出——只认 有 / 无 / 不确定"


def parse_still(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不用" in u or "不再" in u or "弃用" in u or "去掉" in u or "删了" in u:
        return "不用了", None
    if "继续" in u or "还用" in u or "保留" in u or "沿用" in u:
        return "继续用", None
    return None, (f"迁移后还用不用 HSC「{s}」认不出——只认 继续用 / 不用了 / "
                  "不确定")


def parse_want_model(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ST32" in u:
        return "ST32", None
    if "保持" in u or "不变" in u or "还是原" in u or "原型号" in u:
        return "保持原型号", None
    return None, (f"期望型号「{s}」认不出——只认 ST32 / 保持原型号 / 不确定")


def parse_want_fw(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if "3.2" in u:
        return "V3.2", None
    if "3.0" in u:
        return "V3.0", None
    return None, f"期望固件「{s}」认不出——只认 V3.0 / V3.2 / 不确定"


def parse_order(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不变" in u or "不改" in u or "还是原" in u or "照旧" in u:
        return "不变", None
    if "变" in u or "改" in u or "换" in u:
        return "变", None
    return None, f"订货号「{s}」认不出——只认 变 / 不变 / 不确定"


def parse_reset(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没" in u or "未" in u or "没有" in u or "不用重设" in u:
        return "没设", None
    if "设了" in u or "重设" in u or "配了" in u or "选了" in u or "设好" in u:
        return "设了", None
    return None, f"重设写法「{s}」认不出——只认 设了 / 没设 / 不确定"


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
    need = ("seg", "src", "cpu", "method", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "src": "工程创建版本", "cpu": "源 CPU 型号",
              "method": "迁移方式", "verdict": "结论"}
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


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        src, e_src = parse_src(r.get("src"))
        cpu, e_cpu = parse_cpu(r.get("cpu"))
        method, e_method = parse_method(r.get("method"))
        has, e_has = parse_has_hsc(r.get("hashsc"))
        still, e_still = parse_still(r.get("still"))
        want_model, e_wm = parse_want_model(r.get("wantmodel"))
        want_fw, e_wf = parse_want_fw(r.get("wantfw"))
        order, e_order = parse_order(r.get("order"))
        reset, e_reset = parse_reset(r.get("reset"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- HS0 认不出与填错
        errs = [e for e in (e_src, e_cpu, e_method, e_has, e_still, e_wm,
                            e_wf, e_order, e_reset, e_vd) if e]
        if errs:
            _add(findings, "HS0", where, errs[0])
            continue

        # ---- HS1 源版本早于 V2.8
        if src == "V2.7 及更早":
            _add(findings, "HS1", where,
                 "源工程创建于 V2.8 之前——官方：「只有使用 STEP 7-Micro/WIN SMART"
                 "（2.8 版）或 STEP 7-Micro/WIN SMART V3（3.0 版）创建的项目才能"
                 "迁移到 3.2 版。对于在 STEP 7-Micro/WIN SMART（2.8 版）之前版本中"
                 "创建的项目，需要在 2.8 版 中打开并保存」")
            continue

        # ---- HS2 / HS3 经济型 CR 硬失败
        if cpu in ECONOMY and method == "打开":
            _add(findings, "HS2", where,
                 f"经济型 {cpu} 用「打开」——官方：「此时使用STEP 7‑Micro/WIN "
                 "SMART（V3.2版）打开项目时提示打开失败。可在 STEP 7‑Micro/WIN "
                 "SMART（2.8 版）中将CPU更换为标准型CPU后再执行打开操作」")
            continue
        if cpu in ECONOMY and method == "迁移":
            _add(findings, "HS3", where,
                 f"经济型 {cpu} 用「迁移」——官方：「此时使用STEP 7‑Micro/WIN "
                 "SMART（V3.2版）迁移功能时提示迁移失败。可在 STEP 7‑Micro/WIN "
                 "SMART（2.8 版）中将CPU更换为标准型CPU后再执行迁移操作」")
            continue

        # ---- HS4 迁移却期望型号保持
        if method == "迁移" and want_model == "保持原型号":
            _add(findings, "HS4", where,
                 "用「迁移」却期望 CPU 型号保持原样——官方：「此时使用"
                 "STEP 7‑Micro/WIN SMART（V3.2版）迁移功能，系统会将原CPU迁移为"
                 "ST32」，迁移这一路不保留原型号，一律变 ST32")
            continue

        # ---- HS5 打开 + 40/60 期望固件 V3.2
        if method == "打开" and cpu in STD_40_60 and want_fw == "V3.2":
            _add(findings, "HS5", where,
                 f"用「打开」迁 {cpu} 却期望固件 V3.2——官方：「使用V3.2版本"
                 "STEP 7‑Micro/WIN SMART打开项目后，CPU类型保持不变，订货号发生"
                 "变化，CPU固件版本会调整为V3.0」，这一档固件是 V3.0，不是 V3.2")
            continue

        # ---- HS6 打开 + 20/30 期望型号不变或固件 V3.0
        if method == "打开" and cpu in STD_20_30 and (
                want_fw == "V3.0" or want_model == "保持原型号"):
            _add(findings, "HS6", where,
                 f"用「打开」迁 {cpu} 却期望型号不变或固件 V3.0——官方：「CPU类型"
                 "变更为ST32，订货号发生变化，CPU固件版本会调整为V3.2」，这一档"
                 "型号会变成 ST32、固件是 V3.2")
            continue

        # ---- HS7 迁移后没重设时钟与滤波
        if has == "有" and still == "继续用" and reset == "没设":
            _add(findings, "HS7", where,
                 "迁移后没重开 HSC 向导——官方在两条路后面各写了一遍：「需要打开"
                 "高速计数器向导，选择时钟信号，并设置对应的滤波时间」（迁移那条"
                 "写的是「迁移后，需要打开高速计数器向导，选择时钟信号，并设置对应"
                 "的滤波时间」）；不设这一遍，计数器可能根本不计数")
            continue

        # ---- HS8 期望订货号不变
        if order == "不变":
            _add(findings, "HS8", where,
                 "期望订货号不变——官方三种情况都写了「订货号发生变化」/「产品订货"
                 "号变更」，换 G2 必然换订货号，图纸、备件、BOM 都要跟着改")
            continue

        # ---- 盲区
        if src is None:
            blind.append(f"{where}：没填工程创建版本（判不了能不能直接迁）")
        elif src == "不确定":
            blind.append(f"{where}：工程创建版本填了不确定（判不了能不能直接迁）")
        elif src == "V3.0":
            blind.append(f"{where}：工程是 V3.0 建的——官方 HSC 移植页只写了 V2.8 "
                         "工程的两条路径，V3.0 工程迁过去 HSC 怎么处理没写，判不了")
        if cpu is None:
            blind.append(f"{where}：没填源 CPU 型号（判不了走哪条路、结果是什么）")
        elif cpu == "不确定":
            blind.append(f"{where}：CPU 型号填了不确定（判不了走哪条路）")
        if method is None:
            blind.append(f"{where}：没填迁移方式（判不了是「打开」还是「迁移」）")
        elif method == "不确定":
            blind.append(f"{where}：迁移方式填了不确定（判不了用哪个按钮）")
        if has is None:
            blind.append(f"{where}：没填源工程有没有 HSC 向导（判不了要不要重设）")
        elif has == "不确定":
            blind.append(f"{where}：有没有 HSC 填了不确定（判不了要不要重设）")
        if has == "有":
            if still is None:
                blind.append(f"{where}：没填迁移后还用不用 HSC"
                             "（判不了要不要重设向导）")
            elif still == "不确定":
                blind.append(f"{where}：还用不用 HSC 填了不确定"
                             "（判不了要不要重设向导）")
        if has == "无" and still == "继续用":
            blind.append(f"{where}：填了「没有 HSC 向导」又说「迁移后继续用 HSC」，"
                         "两处对不上，判不了")
        if want_model is None:
            blind.append(f"{where}：没填期望迁移后 CPU 型号（判不了型号期待对不对）")
        elif want_model == "不确定":
            blind.append(f"{where}：期望型号填了不确定（判不了型号期待对不对）")
        if want_fw is None:
            blind.append(f"{where}：没填期望迁移后固件（判不了固件期待对不对）")
        elif want_fw == "不确定":
            blind.append(f"{where}：期望固件填了不确定（判不了固件期待对不对）")
        if order is None:
            blind.append(f"{where}：没填期望订货号变不变（判不了备件要不要改）")
        elif order == "不确定":
            blind.append(f"{where}：订货号填了不确定（判不了备件要不要改）")
        if has == "有" and still == "继续用" and reset is None:
            blind.append(f"{where}：没填迁移后有没有重设时钟信号与滤波"
                         "（判不了计数器会不会不计数）")
        elif has == "有" and still == "继续用" and reset == "不确定":
            blind.append(f"{where}：重设填了不确定（判不了计数器会不会不计数）")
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
        out.append("这一张表里的迁移路径与期待自洽：按钮选对了、型号与固件的期待与"
                   "官方一致、迁移后也记得重设时钟信号与滤波。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G1 到 G2 迁移里的高速计数器（HSC）")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-09-30")
    L.append("  《HSC移植》 materialaggregation_5590")
    L.append("  《PID移植》 materialaggregation_5486（同一批迁移前提）")
    L.append("")
    L.append("一句话定位：")
    L.append("  两条路 × 三种 CPU，结果不一样；经济型 CR 是硬失败。")
    L.append("")
    L.append("六个格子（打开 / 迁移 × 40·60 / 20·30 / 经济型）：")
    L.append("  打开 + ST/SR40、60   型号不变，订货号变，固件 V3.0，程序不必调整")
    L.append("  打开 + ST/SR20、30   型号变 ST32，订货号变，固件 V3.2，向导保持原状")
    L.append("  打开 + 经济型 CR     提示打开失败，要先把 CPU 换成标准型")
    L.append("  迁移 + 标准型        一律迁成 ST32，向导/滤波/程序调用保持原状")
    L.append("  迁移 + 经济型 CR     提示迁移失败，要先把 CPU 换成标准型")
    L.append("")
    L.append("两条路后面都写了一遍必做：")
    L.append("  打开：「需要打开高速计数器向导，选择时钟信号，并设置对应的滤波")
    L.append("        时间。」")
    L.append("  迁移：「迁移后，需要打开高速计数器向导，选择时钟信号，并设置对应")
    L.append("        的滤波时间。」")
    L.append("")
    L.append("九条码（同一个问题只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只读：不读工程、不连设备、不改组态。")
    L.append("HSC 组态本身（模式、输入点、滤波数值、地址、中断、倍频）归")
    L.append("hsc_check.py，这一篇不重复。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("两条路 × 三种 CPU：HSC 的六种结果")
    L.append("")
    L.append("【打开】File -> Open（源工程是 V2.8 建的）")
    L.append("  ST/SR40、ST/SR60")
    L.append("    型号      保持不变")
    L.append("    订货号    发生变化")
    L.append("    固件      调整为 V3.0")
    L.append("    程序调用  保持原状，不必调整")
    L.append("  ST/SR20、ST/SR30")
    L.append("    型号      变更为 ST32")
    L.append("    订货号    发生变化")
    L.append("    固件      调整为 V3.2")
    L.append("    向导/滤波/程序调用  保持原状，不必调整")
    L.append("  经济型 CR20s/CR30s/CR40s/CR60s、CR40/CR60")
    L.append("    结果      提示打开失败")
    L.append("    办法      在 2.8 版里把 CPU 换成标准型，再打开")
    L.append("")
    L.append("【迁移】File -> Operations -> Migrate（或 Ctrl+M）")
    L.append("  标准型 CPU")
    L.append("    结果      系统将原 CPU 迁移为 ST32")
    L.append("    向导/滤波/程序调用  保持原状")
    L.append("  经济型 CR")
    L.append("    结果      提示迁移失败")
    L.append("    办法      在 2.8 版里把 CPU 换成标准型，再迁移")
    L.append("")
    L.append("两条路共同的必做：")
    L.append("  重开高速计数器向导 -> 选择时钟信号 -> 设置对应滤波时间")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "src": "V2.8", "cpu": "ST40/SR40", "method": "打开",
        "hashsc": "有", "still": "继续用", "wantmodel": "保持原型号",
        "wantfw": "V3.0", "order": "变", "reset": "设了", "verdict": "正常",
        "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                        # 干净：打开 + 40/60
    mk(2, cpu="ST20/SR20", wantmodel="ST32", wantfw="V3.2")   # 干净：打开 + 20/30
    mk(3, cpu="ST40/SR60", method="迁移", wantmodel="ST32",
       wantfw="V3.2")                            # 干净：迁移 + 标准型
    mk(4, hashsc="无", still="", reset="")       # 干净：没用 HSC
    mk(5, src="V2.7 及更早")                      # HS1 源版本太老
    mk(6, src="更早的版本")                        # HS1 另一条分支
    mk(7, cpu="CR40s", method="打开")              # HS2 经济型用打开
    mk(8, cpu="CR20s", method="打开")              # HS2 另一档
    mk(9, cpu="CR40", method="迁移")               # HS3 经济型用迁移
    mk(10, cpu="CR60s", method="迁移")             # HS3 另一档
    mk(11, method="迁移", wantmodel="保持原型号")    # HS4 迁移却期望型号不变
    mk(12, wantfw="V3.2")                         # HS5 打开 40/60 期望 V3.2
    mk(13, cpu="ST30/SR30", wantmodel="ST32",
       wantfw="V3.0")                             # HS6 打开 20/30 期望 V3.0
    mk(14, cpu="ST20/SR20", wantmodel="保持原型号",
       wantfw="V3.2")                             # HS6 另一条：期望型号不变
    mk(15, reset="没设")                           # HS7 没重设向导
    mk(16, order="不变")                           # HS8 期望订货号不变
    mk(17, src="")                                # 盲区：没填源版本
    mk(18, cpu="")                                # 盲区：没填 CPU
    mk(19, method="")                             # 盲区：没填方式
    mk(20, hashsc="")                             # 盲区：没填有没有 HSC
    mk(21, still="")                              # 盲区：没填还用不用
    mk(22, wantmodel="")                          # 盲区：没填期望型号
    mk(23, wantfw="")                             # 盲区：没填期望固件
    mk(24, order="")                              # 盲区：没填订货号
    mk(25, reset="")                              # 盲区：没填重设
    mk(26, verdict="")                            # 盲区：没填结论
    mk(27, src="V3.0")                            # 盲区：V3.0 工程官方没写
    mk(28, hashsc="无", still="继续用")            # 盲区：两处对不上
    mk(29, method="拖进去")                        # HS0 方式认不出
    mk(30, cpu="S7-1200")                         # HS0 CPU 认不出
    mk(31, reset="随便")                          # HS0 重设写法认不出
    return rows


def _demo_csv() -> str:
    order = ["seg", "src", "cpu", "method", "hashsc", "still", "wantmodel",
             "wantfw", "order", "reset", "verdict", "note"]
    head = ["段号", "工程创建版本", "源 CPU 型号", "迁移方式",
            "源工程有没有 HSC 向导", "迁移后还用不用 HSC", "期望迁移后 CPU 型号",
            "期望迁移后固件", "期望订货号变不变", "迁移后重设时钟信号与滤波",
            "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G1 到 G2 迁移里高速计数器的后果核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="六个格子、两条路必做、九条码")
    sub.add_parser("paths", help="两条路 × 三种 CPU 的六种结果")
    sub.add_parser("demo", help="输出三十一行样本 CSV")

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
