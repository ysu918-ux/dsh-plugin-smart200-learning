#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_migrate_check.py — G1 到 G2 工程迁移的方式与期待核对（离线只读）。

一句话：迁移这件事的坑不在「能不能迁」，而在**用哪个按钮、哪些模块会被丢掉、
哪些期待本身不成立**。官方把规则写得很细，但散在两页里：

> 「使用Mico/WIN SMART V3.1软件平台对源项目移植之前，需要明确移植之后是继续使用
> V3.0固件版本CPU（ST/SR 40、ST/SR60），还是使用V3.1固件版本CPU(ST32)。若为前者，
> 则使用菜单"打开"源项目，若为后者，则使用菜单"迁移"源项目。」

> 「注意：对于V2.8版本使用ST20/30、SR20/30的工程，可以使用"打开"按钮方式完成迁移，
> 但是不会弹出迁移窗口且会直接清空系统块的信号板/扩展模块配置。不建议使用这种
> 方式！」

包内此前没有任何一页讲迁移：`grep` 确认 `迁移` 只在 `project-diff.md` 与
`version-matrix.md` 里作为「工程迁移」四个字出现过，没有一条规则、没有一个判据。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `project_diff.py` | 两工程离线对比（块清单、符号、地址占用） | 比的是结果，不讲迁移怎么做、哪些模块会丢 |
| `version_matrix.json` | 订货号 × 固件支持什么功能 | 讲的是能力矩阵，不是迁移规则 |
| `g2_motion_res_check.py` | 运动控制资源够不够 | 只管资源，不管老向导能不能与新运动控制共存 |
| `dio_cfg_check.py` | 数字量组态 | 只管组态本身，不管迁移时会不会被清空 |

官方页（西门子下载中心）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 迁移 | materialaggregation_5484 | 两条迁移路径、迁移窗口、模块/信号板/扩展模块/I-O 变量/系统块五套迁移规则 |
| S7-200 SMART G1 与 G2 硬件对比 | materialaggregation_5485 | 参数对比表、扩展模块型号对照、安装尺寸、接线差异 |
| S7-200 SMART V2.X 迁移 | materialaggregation_3636 | 迁移前提、步骤、运动控制迁移、安全设置迁移 |

这一页给的是七样东西：

1. **两条路**：迁到 V3.0 固件 CPU（ST/SR40、ST/SR60）用「打开」；迁到 G2 ST32
   用「迁移」；
2. **源版本门槛**：V2.8 之前创建的项目，要先在 2.8 里打开并保存；
3. **ST20/30、SR20/30 是个坑**：用「打开」也能迁，但不弹迁移窗口，而且会直接清空
   系统块的信号板与扩展模块配置；
4. **模块自动替换**：CPU、信号板、扩展模块自动换成 G2 对应型号，I/O 点数不足会
   自动补模块；
5. **DP01 断点**：当前版本不再支持 DP01，只迁 DP01 之前的模块，DP01 及其后不迁移、
   配置清除、对应 I/O 变量删除，用到这些变量会编译错误；
6. **信号板只迁 CM01**：其他信号板的配置在迁移后被清除；
7. **迁完要复核**：「完成工程迁移后，请在新工程内检查系统块配置。」

用法
----
    python g2_migrate_check.py map
    python g2_migrate_check.py paths
    python g2_migrate_check.py demo
    python g2_migrate_check.py check 迁移表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、源版本或 CPU 或迁移方式或目标
或信号板或运动控制打算或期望结果或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 源工程创建版本, 源 CPU 型号, 迁移方式, 目标 CPU 系列,
    迁移后 CPU 点数, 源工程信号板, 源工程有 DP01, DP01 后面还挂了模块,
    用了 DP01 之后的 I/O 变量, 用过老运动控制向导, 迁移后运动控制打算,
    迁移后复核系统块, 期望结果, 结论, 备注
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

# official：V3.1 允许把 V2.8 或 V3.0 的工程迁到 G2
MIGRATABLE_FROM = ("V2.8", "V3.0")

CPUS = ("ST20/SR20", "ST30/SR30", "ST40/SR40", "ST60/SR60", "ST32", "不确定")

# official：ST20/30、SR20/30 用「打开」也能迁，但清空信号板与扩展模块配置
SMALL_CPUS = ("ST20/SR20", "ST30/SR30")

METHODS = ("打开", "迁移", "不确定")

# official：前者（V3.0 固件 CPU）用「打开」，后者（G2 ST32）用「迁移」
TARGETS = ("V3.0 固件 CPU", "G2 V3.1 ST32", "G2 V3.2", "不确定")
OPEN_TARGET = "V3.0 固件 CPU"

POINTS = ("不少于原来的", "少于原来的", "不确定")

SB_KINDS = ("CM01", "其他信号板", "无", "不确定")

MC_USED = ("用过", "没用过", "不确定")
MC_PLAN = ("继续用老向导", "换成新运动控制", "两个都要", "不确定")

REVIEW = ("复核了", "没复核", "不确定")

EXPECTS = ("迁完就能直接用", "DP01 也一起迁过去", "信号板配置都保留",
           "扩展模块数量不变", "安装尺寸和接线不变", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"MG{i}" for i in range(10))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["MG7"] = "WARN"
SEVERITY["MG8"] = "WARN"
SEVERITY["MG9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "MG0": "认不出与填错（源版本、CPU 型号、迁移方式、目标系列、信号板、"
           "运动控制打算、期望结果、结论）",
    "MG1": "源工程创建于 V2.8 之前（要先在 2.8 里打开并保存，再迁到 V3.1）",
    "MG2": "用「打开」迁 V2.8 的 ST20/30、SR20/30（不弹迁移窗口，且直接清空"
           "信号板与扩展模块配置）",
    "MG3": "目标是 V3.0 固件 CPU 却按「迁移」走（这一路应该用「打开」）",
    "MG4": "期望 DP01 一起迁过去（当前版本不再支持 DP01，只迁它之前的模块）",
    "MG5": "用了 DP01 之后的 I/O 变量却期望迁完直接用（这些变量会被删，"
           "会编译错误）",
    "MG6": "老运动控制向导与新的运动控制两个都要（官方：不能同时使用）",
    "MG7": "非 CM01 的信号板却期望配置都保留（只有 CM01 能迁）",
    "MG8": "点数少于原来却期望扩展模块数量不变（系统会自动补模块）",
    "MG9": "期望安装尺寸和接线不变（端子改直插式，尺寸也变了）",
}

BOUNDARY = [
    "只判这一行填的迁移方式与期待自不自洽，不读工程、不连设备、不改组态",
    "迁移窗口里实际会补几个模块、补到哪个槽位，由软件按 I/O 点数算，离线看不到",
    "迁移后系统块里哪些项同步了、哪些没同步，官方要求「完成工程迁移后，请在新工程"
    "内检查系统块配置」，这一项只能人工看",
    "老运动控制向导迁过去之后指令与参数还在不在，本包不判；只判它能不能与新的运动"
    "控制同时用",
    "PROFINET 通信移植、PID 移植、HSC 移植各有一页，本包没有取到那三页的正文，"
    "不判",
    "安装尺寸与接线只给官方给的对比（约省 30%、端子改直插式），柜内怎么重排本包"
    "算不了",
    "点数够不够按 CPU 型号档位判，信号板与扩展模块的具体组合本包不重算",
    "迁移后编译能不能过，取决于有没有用到被删的 I/O 变量，本包只按填的「用没用」判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "src": ("src", "源工程创建版本", "源版本", "原工程版本", "工程版本",
            "创建版本"),
    "cpu": ("cpu", "源 CPU 型号", "源 CPU", "CPU 型号", "原 CPU", "CPU"),
    "method": ("method", "迁移方式", "怎么迁", "用哪个按钮", "迁移按钮",
               "打开还是迁移"),
    "target": ("target", "目标 CPU 系列", "目标系列", "迁到哪", "目标 CPU",
               "目标"),
    "points": ("points", "迁移后 CPU 点数", "点数", "I/O 点数", "点数够不够"),
    "sb": ("sb", "源工程信号板", "信号板", "SB", "信号板型号"),
    "dp01": ("dp01", "源工程有 DP01", "有 DP01", "DP01", "有没有 DP01"),
    "dp01after": ("dp01after", "DP01 后面还挂了模块", "DP01 之后的模块",
                  "DP01 后面", "DP01 后面的模块"),
    "dp01vars": ("dp01vars", "用了 DP01 之后的 I/O 变量", "DP01 之后的变量",
                 "用了被删的变量", "用到 DP01 后面的点"),
    "mcused": ("mcused", "用过老运动控制向导", "老运动控制向导", "用过向导",
               "老向导"),
    "mcplan": ("mcplan", "迁移后运动控制打算", "运动控制打算", "运动控制怎么办",
               "新的运动控制"),
    "review": ("review", "迁移后复核系统块", "复核系统块", "复核", "查系统块"),
    "expect": ("expect", "期望结果", "期待", "指望它做什么", "想要的结果"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "高电平",
       "挂了", "用了", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "低电平", "没挂", "没用", "没有", "关")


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
    if "3.0" in u or "V3" == u:
        return "V3.0", None
    for old in ("2.7", "2.6", "2.5", "2.4", "2.3", "2.2", "2.1", "2.0"):
        if old in u:
            return "V2.7 及更早", None
    if "更早" in u or "以前" in u or "老版本" in u or "早期" in u:
        return "V2.7 及更早", None
    return None, (f"源版本「{s}」认不出——只认 V2.7 及更早 / V2.8 / V3.0 / "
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
    for n in ("20", "30", "40", "60"):
        if f"ST{n}" in u or f"SR{n}" in u:
            return f"ST{n}/SR{n}", None
    return None, (f"CPU 型号「{s}」认不出——只认 ST20/SR20 / ST30/SR30 / "
                  "ST40/SR40 / ST60/SR60 / ST32 / 不确定")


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


def parse_target(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "3.2" in u:
        return "G2 V3.2", None
    if "ST32" in u or "3.1" in u:
        return "G2 V3.1 ST32", None
    if "3.0" in u or "40" in u or "60" in u or "固件" in u:
        return "V3.0 固件 CPU", None
    return None, (f"目标系列「{s}」认不出——只认 V3.0 固件 CPU / "
                  "G2 V3.1 ST32 / G2 V3.2 / 不确定")


def parse_points(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不少于" in u or "大于" in u or "≥" in u or "等于" in u:
        return "不少于原来的", None
    if "不够" in u or "不足" in u or "少" in u or "<" in u:
        return "少于原来的", None
    if "够" in u:
        return "不少于原来的", None
    return None, (f"点数「{s}」认不出——只认 不少于原来的 / 少于原来的 / "
                  "不确定")


def parse_sb(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "CM01" in u:
        return "CM01", None
    if u in ("无", "没有", "NONE", "0", "-", "未配"):
        return "无", None
    for other in ("DT04", "AQ01", "AE01", "BA01", "电池板"):
        if other.upper() in u:
            return "其他信号板", None
    if "其他" in u or "别的" in u:
        return "其他信号板", None
    return None, (f"信号板「{s}」认不出——只认 CM01 / 其他信号板 / 无 / 不确定")


def parse_mc_used(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没用" in u or "未用" in u or "没有" in u or "无" in u:
        return "没用过", None
    if "用过" in u or "用了" in u or "有" in u:
        return "用过", None
    return None, (f"老运动控制向导「{s}」认不出——只认 用过 / 没用过 / 不确定")


def parse_mc_plan(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "两个" in u or "都" in u or "同时" in u:
        return "两个都要", None
    if "新" in u or "换" in u or "MC_Power" in u:
        return "换成新运动控制", None
    if "老" in u or "继续" in u or "沿用" in u:
        return "继续用老向导", None
    return None, (f"运动控制打算「{s}」认不出——只认 继续用老向导 / "
                  "换成新运动控制 / 两个都要 / 不确定")


def parse_review(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "没" in u or "未" in u or "没有" in u:
        return "没复核", None
    if "复核" in u or "查了" in u or "检查" in u or "看过" in u:
        return "复核了", None
    return None, f"复核系统块「{s}」认不出——只认 复核了 / 没复核 / 不确定"


def parse_expect(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if "DP01" in u:
        return "DP01 也一起迁过去", None
    if "信号板" in u:
        return "信号板配置都保留", None
    if "模块" in u and ("数量" in u or "个数" in u or "几个" in u):
        return "扩展模块数量不变", None
    if "尺寸" in u or "接线" in u or "端子" in u or "柜" in u:
        return "安装尺寸和接线不变", None
    if "直接" in u or "就能用" in u or "就能跑" in u or "开箱" in u:
        return "迁完就能直接用", None
    return None, ("期望结果「" + s + "」认不出——只认 迁完就能直接用 / "
                  "DP01 也一起迁过去 / 信号板配置都保留 / 扩展模块数量不变 / "
                  "安装尺寸和接线不变 / 不确定")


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
        cn = {"seg": "段号", "src": "源工程创建版本", "cpu": "源 CPU 型号",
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
        target, e_target = parse_target(r.get("target"))
        points, e_points = parse_points(r.get("points"))
        sb, e_sb = parse_sb(r.get("sb"))
        mcused, e_mcu = parse_mc_used(r.get("mcused"))
        mcplan, e_mcp = parse_mc_plan(r.get("mcplan"))
        review, e_rev = parse_review(r.get("review"))
        expect, e_exp = parse_expect(r.get("expect"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        dp01 = parse_bool(r.get("dp01"))
        dp01after = parse_bool(r.get("dp01after"))
        dp01vars = parse_bool(r.get("dp01vars"))

        # ---- MG0 认不出与填错
        errs = [e for e in (e_src, e_cpu, e_method, e_target, e_points, e_sb,
                            e_mcu, e_mcp, e_rev, e_exp, e_vd) if e]
        if errs:
            _add(findings, "MG0", where, errs[0])
            continue

        # ---- MG1 源版本早于 V2.8
        if src == "V2.7 及更早":
            _add(findings, "MG1", where,
                 "源工程创建于 V2.8 之前——官方：「对于在 STEP 7-Micro/WIN SMART"
                 "（2.8 版）之前版本中创建的项目，需要在 2.8 版中打开并保存，然后"
                 "将其迁移到 STEP 7-Micro/WIN SMART V3（3.1 版）」，不能拿老工程"
                 "直接迁")
            continue

        # ---- MG2 用「打开」迁小点数 CPU
        if method == "打开" and src == "V2.8" and cpu in SMALL_CPUS:
            _add(findings, "MG2", where,
                 f"用「打开」迁 V2.8 的 {cpu} 工程——官方：「对于V2.8版本使用"
                 "ST20/30、SR20/30的工程，可以使用\"打开\"按钮方式完成迁移，但是"
                 "不会弹出迁移窗口且会直接清空系统块的信号板/扩展模块配置。"
                 "不建议使用这种方式！」；这类工程要用「迁移」按钮走迁移窗口")
            continue

        # ---- MG3 目标 V3.0 固件 CPU 却按「迁移」走
        if method == "迁移" and target == OPEN_TARGET:
            _add(findings, "MG3", where,
                 "目标是 V3.0 固件版本 CPU（ST/SR40、ST/SR60）却按「迁移」走——"
                 "官方：「若为前者，则使用菜单\"打开\"源项目，若为后者，则使用菜单"
                 "\"迁移\"源项目」，前者指继续用 V3.0 固件 CPU，这一路用「打开」")
            continue

        # ---- MG4 期望 DP01 一起迁
        if dp01 is True and expect == "DP01 也一起迁过去":
            extra = ""
            if dp01after is True:
                extra = ("；而且 DP01 后面挂的模块也不迁，它们的配置会被清除，"
                         "对应的 I/O 变量也会被删")
            _add(findings, "MG4", where,
                 "期望 DP01 一起迁过去——官方：「DP01 模块：仅迁移 DP01 之前的"
                 "模块。DP01 及其后模块不迁移，其配置将被清除，对应的 I/O 变量也"
                 "将被删除」，且「当前版本不再支持 DP01」" + extra)
            continue

        # ---- MG5 用了被删的变量却期望直接用
        if dp01vars is True and expect == "迁完就能直接用" and dp01 is not False:
            _add(findings, "MG5", where,
                 "用了 DP01 之后的 I/O 变量却期望迁完直接用——官方：「如果工程"
                 "使用了这些已删除的 I/O 变量，将导致编译错误」，这些变量在迁移时"
                 "会被删掉，程序里引用它们的地方要先改")
            continue

        # ---- MG6 老向导与新运动控制两个都要
        if mcused == "用过" and mcplan == "两个都要":
            _add(findings, "MG6", where,
                 "老运动控制向导与新的运动控制两个都要——官方：「运动控制向导和"
                 "新的运动控制不能同时使用」，一个工程只能选一条路：要么继续用老"
                 "向导的指令，要么整体换成新的运动控制")
            continue

        # ---- MG7 非 CM01 信号板却期望保留
        if sb == "其他信号板" and expect == "信号板配置都保留":
            _add(findings, "MG7", where,
                 "非 CM01 的信号板却期望配置都保留——官方：「当前版本仅支持 CM01 "
                 "模块的迁移；对于其他类型的信号板，其配置在迁移后将被清除」，"
                 "迁完要重新配")
            continue

        # ---- MG8 点数变少却期望模块数不变
        if points == "少于原来的" and expect == "扩展模块数量不变":
            _add(findings, "MG8", where,
                 "迁移后 CPU 的 I/O 点数少于原来却期望扩展模块数量不变——官方："
                 "「当迁移后的 CPU 的 I/O 点数小于迁移前的 CPU 时：系统将根据特定"
                 "规则自动添加足够的扩展模块，以补足与迁移前 CPU 相同的 I/O 点数」，"
                 "模块数会变多，不是不变")
            continue

        # ---- MG9 期望尺寸与接线不变
        if expect == "安装尺寸和接线不变":
            _add(findings, "MG9", where,
                 "期望安装尺寸和接线不变——官方：G2「采用直插式快速连接端子接线。"
                 "接线端子安装方式、安装位置和端子排列方式均有所变化，因此需要提前"
                 "做好规划」，尺寸也变了（示例：G1 的 ST30+DE16+QT16 是 200 mm，"
                 "G2 的 ST32+DE16+QT16 是 140 mm，约省 30%）")
            continue

        # ---- 盲区
        if src is None:
            blind.append(f"{where}：没填源工程创建版本（判不了能不能直接迁）")
        elif src == "不确定":
            blind.append(f"{where}：源版本填了不确定（判不了能不能直接迁）")
        if cpu is None:
            blind.append(f"{where}：没填源 CPU 型号（判不了走哪条路）")
        elif cpu == "不确定":
            blind.append(f"{where}：CPU 型号填了不确定（判不了走哪条路）")
        if method is None:
            blind.append(f"{where}：没填迁移方式（判不了是「打开」还是「迁移」）")
        elif method == "不确定":
            blind.append(f"{where}：迁移方式填了不确定（判不了用哪个按钮）")
        if target is None:
            blind.append(f"{where}：没填目标 CPU 系列（判不了该用哪个按钮）")
        elif target == "不确定":
            blind.append(f"{where}：目标系列填了不确定（判不了该用哪个按钮）")
        if expect is None:
            blind.append(f"{where}：没填期望结果（判不了这个期待对不对）")
        elif expect == "不确定":
            blind.append(f"{where}：期望结果填了不确定（判不了这个期待对不对）")
        if expect == "扩展模块数量不变" and points is None:
            blind.append(f"{where}：没填迁移后 CPU 点数"
                         "（判不了模块数会不会变）")
        if dp01 is None:
            blind.append(f"{where}：没填源工程有没有 DP01"
                         "（判不了模块会不会被丢）")
        if dp01 is True and dp01after is None:
            blind.append(f"{where}：没填 DP01 后面还挂了模块没有"
                         "（判不了会丢几个模块）")
        if dp01 is True and dp01vars is None:
            blind.append(f"{where}：没填用没用 DP01 之后的 I/O 变量"
                         "（判不了迁移后会不会编译错误）")
        if dp01vars is True and dp01 is False:
            blind.append(f"{where}：填了「用了 DP01 之后的变量」却说「没有 "
                         "DP01」，两处对不上，判不了")
        if expect == "信号板配置都保留" and sb is None:
            blind.append(f"{where}：没填源工程信号板型号"
                         "（判不了信号板配置保不保得住）")
        if mcused is None:
            blind.append(f"{where}：没填用没用过老运动控制向导"
                         "（判不了运动控制怎么处理）")
        elif mcused == "不确定":
            blind.append(f"{where}：老向导填了不确定（判不了运动控制怎么处理）")
        if mcused == "用过" and mcplan is None:
            blind.append(f"{where}：没填迁移后运动控制打算"
                         "（判不了两条路会不会打架）")
        if review is None:
            blind.append(f"{where}：没填迁移后复核系统块没有"
                         "（官方要求迁移后在新工程内检查系统块配置）")
        elif review == "没复核":
            blind.append(f"{where}：迁移后没复核系统块——官方：「完成工程迁移后，"
                         "请在新工程内检查系统块配置」，不查就判不了配置有没有同步"
                         "对")
        elif review == "不确定":
            blind.append(f"{where}：复核系统块填了不确定（判不了配置同步对没对）")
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
        out.append("这一张表里的迁移方式与期待自洽：按钮选对了、源版本够格、"
                   "被丢掉的模块与变量都认了、也没指望尺寸和接线不变。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G1 到 G2 工程迁移的方式与期待")
    L.append("")
    L.append("官方来源：西门子下载中心")
    L.append("  《S7-200 SMART G2 迁移》        materialaggregation_5484")
    L.append("  《S7-200 SMART G1 与 G2 硬件对比》 materialaggregation_5485")
    L.append("  《S7-200 SMART V2.X 迁移》      materialaggregation_3636")
    L.append("")
    L.append("一句话定位：")
    L.append("  迁移的坑不在「能不能迁」，在「用哪个按钮」和「哪些东西会被丢掉」。")
    L.append("")
    L.append("两条路（先想清楚迁到哪，再决定按哪个按钮）：")
    L.append("  迁到 V3.0 固件 CPU（ST/SR40、ST/SR60）  用「打开」")
    L.append("  迁到 G2 ST32（V3.1 固件）              用「迁移」")
    L.append("  官方：「若为前者，则使用菜单\"打开\"源项目，若为后者，则使用菜单")
    L.append("  \"迁移\"源项目。」")
    L.append("")
    L.append("源版本门槛：")
    L.append("  V2.8 与 V3.0 创建的工程可以迁")
    L.append("  V2.8 之前的要先在 2.8 里打开并保存")
    L.append("")
    L.append("最大的一个坑：")
    L.append("  V2.8 的 ST20/30、SR20/30 用「打开」也能迁，但不弹迁移窗口，")
    L.append("  而且会直接清空系统块的信号板/扩展模块配置。官方明写「不建议使用")
    L.append("  这种方式！」")
    L.append("")
    L.append("会丢东西的地方：")
    L.append("  DP01        当前版本不再支持；只迁它之前的模块，它和它后面的都不迁")
    L.append("  信号板      只支持 CM01；其他信号板的配置迁移后被清除")
    L.append("  I/O 变量    DP01 之后的变量被删，程序里用到就编译错误")
    L.append("  模块数量    点数不够时系统自动补模块，数量会变多")
    L.append("  安装与接线  端子改直插式，安装方式/位置/排列都变，尺寸约省 30%")
    L.append("")
    L.append("运动控制：")
    L.append("  迁完可以继续用老的运动控制向导和指令，也可以整体换成新的运动控制，")
    L.append("  但「运动控制向导和新的运动控制不能同时使用」。")
    L.append("")
    L.append("十条码（同一个问题只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只读：不读工程、不连设备、不改组态。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("两条迁移路径（先定目标，再定按钮）")
    L.append("")
    L.append("  目标 V3.0 固件 CPU（ST/SR40、ST/SR60）")
    L.append("    按钮：打开")
    L.append("    结果：系统配置信息与 CPU 型号均保持不变")
    L.append("    适用：源工程本来就是 V3.0 建的，只是换到 V3.1 软件")
    L.append("")
    L.append("  目标 G2 ST32（V3.1 固件）")
    L.append("    按钮：迁移（File -> Operations -> Migrate，或 Ctrl+M）")
    L.append("    结果：CPU/信号板/扩展模块自动换成 G2 对应型号，弹迁移窗口")
    L.append("    适用：V2.8 或 V3.0 的工程要上 G2 硬件")
    L.append("")
    L.append("迁移窗口里六个操作：")
    L.append("  迁移后模块  下拉，只列当前软件支持的 G2 CPU 型号")
    L.append("  删除        只能删「迁移」列标 + 的补足模块；标 -> 的不许删")
    L.append("  插入        在选中模块下方加空插槽，不预设型号")
    L.append("  重置所有    回到刚打开迁移窗口时的推荐配置")
    L.append("  迁移        按当前配置执行")
    L.append("  取消        清掉配置")
    L.append("")
    L.append("模块迁移三条规则：")
    L.append("  CPU   点数 >= 原来的 -> 不加模块；< 原来的 -> 自动补足")
    L.append("  SB    只有原工程配了信号板才显示；只有 CM01 能迁")
    L.append("  EM    优先同名模块；没有同名的选点数浪费最少的")
    L.append("")
    L.append("迁完必做：在新工程内检查系统块配置。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "src": "V2.8", "cpu": "ST40/SR40", "method": "迁移",
        "target": "G2 V3.1 ST32", "points": "不少于原来的",
        "sb": "无", "dp01": "否", "dp01after": "否", "dp01vars": "否",
        "mcused": "没用过", "mcplan": "换成新运动控制", "review": "复核了",
        "expect": "迁完就能直接用", "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                               # 干净：标准迁移
    mk(2, method="打开", target="V3.0 固件 CPU")          # 干净：V3.0 固件用打开
    mk(3, src="V3.0", method="打开", target="V3.0 固件 CPU")  # 干净：V3.0 直接打开
    mk(4, src="V2.7 及更早")                             # MG1 源版本太老
    mk(5, src="更早的版本")                              # MG1 另一条分支
    mk(6, cpu="ST20/SR20", method="打开")                # MG2 小点数 CPU 用打开
    mk(7, cpu="SR30", method="打开")                     # MG2 另一条分支
    mk(8, target="V3.0 固件 CPU", method="迁移")          # MG3 目标与按钮对不上
    mk(9, dp01="是", expect="DP01 也一起迁过去")          # MG4 DP01 不再支持
    mk(10, dp01="是", dp01after="是", dp01vars="是",
       expect="DP01 也一起迁过去")                       # MG4 带后面模块
    mk(11, dp01="是", dp01after="是", dp01vars="是",
       expect="迁完就能直接用")                          # MG5 用到被删变量
    mk(12, mcused="用过", mcplan="两个都要")              # MG6 两条路都要
    mk(13, sb="其他信号板", expect="信号板配置都保留")     # MG7 非 CM01
    mk(14, points="少于原来的", expect="扩展模块数量不变")  # MG8 点数变少
    mk(15, expect="安装尺寸和接线不变")                   # MG9 尺寸接线
    mk(16, cpu="ST20")                                  # MG2（ST20 归一）
    mk(17, sb="CM01", expect="信号板配置都保留")          # 干净：CM01 能迁
    mk(18, dp01="是", dp01after="是", dp01vars="否",
       expect="迁完就能直接用")                          # 干净：没用到被删变量
    mk(19, mcused="用过", mcplan="继续用老向导")          # 干净：只走老向导
    mk(20, src="")                                      # 盲区：没填源版本
    mk(21, cpu="")                                      # 盲区：没填 CPU
    mk(22, method="")                                   # 盲区：没填方式
    mk(23, target="")                                   # 盲区：没填目标
    mk(24, expect="")                                   # 盲区：没填期望
    mk(25, review="没复核")                              # 盲区：没复核系统块
    mk(26, dp01="是", dp01after="", dp01vars="")         # 盲区：DP01 后面没填
    mk(27, dp01vars="是", dp01="否")                     # 盲区：两处对不上
    mk(28, points="")                                   # 盲区：没填点数
    mk(29, mcused="用过", mcplan="")                     # 盲区：没填打算
    mk(30, verdict="")                                  # 盲区：没填结论
    mk(31, method="拖进去")                              # MG0 迁移方式认不出
    mk(32, src="XP 那会儿建的")                          # MG0 源版本认不出
    mk(33, expect="别丢东西就行")                        # MG0 期望结果认不出
    return rows


def _demo_csv() -> str:
    order = ["seg", "src", "cpu", "method", "target", "points", "sb", "dp01",
             "dp01after", "dp01vars", "mcused", "mcplan", "review", "expect",
             "verdict", "note"]
    head = ["段号", "源工程创建版本", "源 CPU 型号", "迁移方式", "目标 CPU 系列",
            "迁移后 CPU 点数", "源工程信号板", "源工程有 DP01",
            "DP01 后面还挂了模块", "用了 DP01 之后的 I/O 变量",
            "用过老运动控制向导", "迁移后运动控制打算", "迁移后复核系统块",
            "期望结果", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G1 到 G2 工程迁移的方式与期待核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条路、会丢什么、十条码")
    sub.add_parser("paths", help="两条迁移路径与迁移窗口的操作")
    sub.add_parser("demo", help="输出三十三行样本 CSV")

    p_chk = sub.add_parser("check", help="核对迁移表")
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
