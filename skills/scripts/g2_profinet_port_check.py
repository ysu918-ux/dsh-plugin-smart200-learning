#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_profinet_port_check.py — G1 到 G2 迁移里 PROFINET 的后果核对（离线只读）。

一句话：这一页最要紧的不是型号怎么变（那套规则与 HSC 那页一字不差），而是
**旧版 PROFINET 向导在 V3.2 里没有了**——它不是在，是改由硬件网络拓扑组态；
而且原向导内容会自动搬进拓扑，不用一台一台重加。

> 「STEP7 Micro/WIN SMART从V3.2版本开始，不再提供旧版的PROFINET向导，改由硬件网络
> 拓扑来组态PROFINET 设备。」

> 「对于STEP7 Micro/WIN SMART(V2.8 版)组态的项目，若CPU为ST40/60 SR40/60，可以使用
> STEP7 Micro/WIN SMART(V3.2 版)打开原项目，软件会自动将原PROFINET向导内容迁移到
> 硬件网络拓扑当中，CPU硬件类型不变，产品订货号变更，固件版本替换为V3.0。」

> 「对于STEP7 Micro/WIN SMART(V2.8 版)组态的项目，若CPU为ST20/30、SR20/30，可以使用
> STEP7 Micro/WIN SMART(V3.2 版)打开原项目，软件会自动将原PROFINET向导内容迁移到
> 硬件网络拓扑当中，CPU硬件类型变更为ST32，产品订货号变更，固件版本替换为V3.2。」

> 「对于STEP7 Micro/WIN SMART(V2.8 版)组态的项目， CPU为标准型CPU，可以使用
> STEP7 Micro/WIN SMART(V3.2 版)迁移选项对原项目进行迁移操作，软件会自动将原
> PROFINET向导内容迁移到硬件网络拓扑当中，CPU硬件类型变更为ST32，产品订货号变更，
> 固件版本替换为V3.2。」

包内 `profinet-topology.md` 讲网络拓扑本身（设备名、端口、拓扑比较怎么用），
`profinet_map.py` 讲控制器视角的站身份与设备台数，这一篇只讲迁移：**迁完型号固件变
成什么、旧向导还能不能用、设备要不要重加、台数够不够**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `profinet_map.py` | 控制器视角的设备清单（设备名规则、重名重 IP、台数上限、诊断归属） | 按目标代查现有清单，不管迁移路径，也不管旧向导已取消 |
| `profinet_idev_check.py` | 把 SMART 配成 I-device 的传输区组态 | 与迁移无关 |
| `conn_budget.py` | 以太网连接资源池与 PUT/GET 预算 | 与迁移无关 |
| `g2_migrate_check.py` | 整个工程的迁移方式与模块得失 | 只看模块层，不看 PROFINET 这块 |
| `g2_hsc_port_check.py` | 同一批迁移里 HSC 的后果 | 与 PROFINET 无关 |

官方页（西门子下载中心，2026-09-30）：

| 页 | 编号 | 内容 |
|---|---|---|
| PROFINET通信移植 | materialaggregation_5589 | 旧向导取消、三种 CPU 三种结果、向导内容自动进拓扑、8 路 IRT 与 10 路 RT、三个视图 |

用法
----
    python g2_profinet_port_check.py map
    python g2_profinet_port_check.py paths
    python g2_profinet_port_check.py demo
    python g2_profinet_port_check.py check 移植表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、源版本或迁移方式或 CPU 或 2.8
保存或向导有无或台数或期望型号或期望固件或配网方式或设备预期或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 工程创建版本, 迁移方式, 源 CPU 型号,
    低版本工程在 2.8 里保存过没有, 原工程有没有用 PROFINET 向导,
    原工程 RT 设备台数, 原工程 IRT 伺服轴数, 期望迁移后 CPU 型号,
    期望迁移后固件, 迁移后打算怎么配 PROFINET, 迁移后设备打算怎么处理,
    结论, 备注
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

# official 这一页三个格子全部以「V2.8 版组态的项目」开头，V3.0 工程的 PROFINET 后果没写
PN_DOCUMENTED_SRC = "V2.8"

METHODS = ("打开", "迁移", "不确定")

SAVED28 = ("保存过", "没保存过", "不适用", "不确定")

CPUS = ("ST20/SR20", "ST30/SR30", "ST40/SR40", "ST60/SR60", "ST32",
        "经济型 CR", "不确定")
STD_20_30 = ("ST20/SR20", "ST30/SR30")
STD_40_60 = ("ST40/SR40", "ST60/SR60")
STD_ALL = STD_20_30 + STD_40_60 + ("ST32",)

USED = ("用了", "没用", "不确定")

WANT_MODELS = ("保持原型号", "ST32", "不确定")
WANT_FWS = ("V3.0", "V3.2", "不确定")

# official：「不再提供旧版的PROFINET向导，改由硬件网络拓扑来组态」
HOWCONFIGS = ("用硬件网络拓扑", "还想用旧向导", "不确定")

# official：「软件会自动将原PROFINET向导内容迁移到硬件网络拓扑当中」
DEVICES = ("自动带过来", "以为要重新加", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

# official：「支持最多8路IRT伺服轴」「支持最多10路RT设备」。两句是分开写的，
# 没说两者相加还是包含，本包按两条独立上限判，不推算合计。
MAX_RT = 10
MAX_IRT = 8

CHECK_CODES = tuple(f"PN{i}" for i in range(9))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PN8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PN0": "认不出与填错（源版本、迁移方式、CPU、2.8 保存、向导有无、台数、"
           "期望型号、期望固件、配网方式、设备预期、结论）",
    "PN1": "源工程创建于 V2.7 及更早，却没在 2.8 里打开并保存（官方：要先在 2.8 "
           "中打开并保存，然后迁移）",
    "PN2": "迁移后还想用旧版 PROFINET 向导（官方：V3.2 起不再提供旧版向导，改由"
           "硬件网络拓扑组态）",
    "PN3": "用「迁移」却期望 CPU 型号保持原样（官方：标准型迁移一律变 ST32）",
    "PN4": "「打开」迁 ST/SR40、60 却期望固件 V3.2（官方：固件版本替换为 V3.0）",
    "PN5": "「打开」迁 ST/SR20、30 却期望型号不变或固件 V3.0（官方：变 ST32、V3.2）",
    "PN6": "RT 设备台数超过 10（官方：G2 V3.2 支持最多 10 路 RT 设备）",
    "PN7": "IRT 伺服轴超过 8（官方：G2 V3.2 支持最多 8 路 IRT 伺服轴）",
    "PN8": "以为迁移后设备要一台一台重新加（官方：软件会自动将原向导内容迁移到"
           "硬件网络拓扑当中）",
}

BOUNDARY = [
    "只判这一行填的迁移路径与期待自不自洽，不读工程、不连设备、不改组态",
    "网络拓扑本身（设备名规则、端口、拓扑比较怎么用）归 profinet-topology.md 与 "
    "profinet_map.py，这一篇不重复判",
    "设备清单的一致性（重名、重 IP、子网、诊断归属）归 profinet_map.py 的 P 系列，"
    "本篇只拿迁移表上的台数对 G2 上限",
    "台数上限与 profinet_map.py 的 P16 是同一个官方数字的两种用法：那边按设备清单"
    "对目标代查，这边按迁移表对 G2 上限查，同一份数据不要两处都填",
    "官方这一页三个格子全部以「V2.8 版组态的项目」开头，V3.0 建的工程迁过去 "
    "PROFINET 怎么处理没写，判不了",
    "官方三档只列了标准型 ST/SR，经济型 CR 在 PROFINET 这一页一次都没提；HSC 移植"
    "页写的是经济型两条路都失败，但那是 HSC 层的结论，本篇不跨页套用",
    "「8 路 IRT 伺服轴」与「10 路 RT 设备」官方是分开写的，没说相加还是包含，"
    "本篇按两条独立上限判，不推算合计",
    "迁完拓扑里设备在不在、端口对不对，要在线做拓扑比较才看得见，离线判不了",
    "G2 的三视图（拓扑视图 / 设备视图 / 拓扑比较）与能力上限已在 "
    "official-techniques.md 与 profinet-topology.md 里讲过，本篇只在台数上引用",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "src": ("src", "工程创建版本", "源版本", "原工程版本", "创建版本"),
    "method": ("method", "迁移方式", "怎么迁", "用哪个按钮", "打开还是迁移"),
    "cpu": ("cpu", "源 CPU 型号", "源 CPU", "CPU 型号", "原 CPU", "CPU"),
    "saved": ("saved", "低版本工程在 2.8 里保存过没有", "2.8 保存过吗",
              "在 2.8 里保存过吗", "2.8 保存", "有没有在 2.8 保存"),
    "used": ("used", "原工程有没有用 PROFINET 向导", "有没有用向导",
             "用了 PROFINET 吗", "PROFINET 向导", "用过向导没有"),
    "rt": ("rt", "原工程 RT 设备台数", "RT 台数", "RT 设备", "几台 RT 设备",
           "RT 设备数量"),
    "irt": ("irt", "原工程 IRT 伺服轴数", "IRT 轴数", "IRT 伺服轴",
            "几路 IRT", "IRT 轴数量"),
    "wantmodel": ("wantmodel", "期望迁移后 CPU 型号", "期望型号", "型号期待",
                  "迁完是什么型号"),
    "wantfw": ("wantfw", "期望迁移后固件", "期望固件", "固件期待",
               "迁完是哪个固件"),
    "howconfig": ("howconfig", "迁移后打算怎么配 PROFINET", "怎么配网",
                  "配网方式", "用不用向导", "迁移后怎么组态"),
    "devices": ("devices", "迁移后设备打算怎么处理", "设备怎么办",
                "设备要重新加吗", "设备预期"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "没有", "关")

_COUNT_SUFFIX = "台路个条组套回数轴设备伺服"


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
    # 2.8 先于 2.7 判：低版本写法里也可能带上「2.8」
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
    # 迁移先判：「先打开再迁移」说的确实是迁移
    if "迁移" in u or "MIGRATE" in u or "CTRL+M" in u or "转换" in u:
        return "迁移", None
    if "打开" in u or "OPEN" in u or "直接开" in u:
        return "打开", None
    return None, f"迁移方式「{s}」认不出——只认 打开 / 迁移 / 不确定"


def parse_cpu(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").replace("/", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ST32" in u:
        return "ST32", None
    # 经济型 CR 一律归一档：这一页没写 CR，判不了，不必再细分 CR20s 与 CR40
    if "CR" in u:
        return "经济型 CR", None
    for n in ("20", "30", "40", "60"):
        if f"ST{n}" in u or f"SR{n}" in u:
            return f"ST{n}/SR{n}", None
    return None, (f"CPU 型号「{s}」认不出——只认 ST20/SR20 / ST30/SR30 / "
                  "ST40/SR40 / ST60/SR60 / ST32 / 经济型 CR / 不确定")


def parse_saved(text: str | None) -> tuple[str | None, str | None]:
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
    if "保存" in u:
        return "保存过", None
    return None, (f"在 2.8 里的保存情况「{s}」认不出——只认 保存过 / 没保存过 / "
                  "不适用 / 不确定")


def parse_used(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「没用过」里含着「用过」，「没有」里含着「有」
    if ("没用" in u or "没有" in u or "未用" in u or "无" in u or "不用" in u
            or "没配" in u or "未配" in u):
        return "没用", None
    if "有" in u or "用了" in u or "用过" in u or "配了" in u or "用着" in u:
        return "用了", None
    return None, f"有没有用 PROFINET 向导「{s}」认不出——只认 用了 / 没用 / 不确定"


def parse_count(text: str | None) -> tuple[int | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    m = re.search(r"\d+", u)
    if not m:
        return None, (f"台数「{s}」认不出——填数字（0 表示没有），或填不确定")
    rest = u[:m.start()] + u[m.end():]
    if rest.strip(_COUNT_SUFFIX):
        return None, (f"台数「{s}」认不出——只认数字加「台 / 路 / 个」这类写法，"
                      "或填不确定")
    return int(m.group(0)), None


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
    return None, (f"期望型号「{s}」认不出——只认 保持原型号 / ST32 / 不确定")


def parse_want_fw(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    # 3.2 先于 3.0 判，防止「3.2」里被「3.0」误伤（虽然字面不重叠，顺序仍固定）
    if "3.2" in u:
        return "V3.2", None
    if "3.0" in u:
        return "V3.0", None
    return None, f"期望固件「{s}」认不出——只认 V3.0 / V3.2 / 不确定"


def parse_howconfig(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    # 「不用旧向导」这种带否定的写法要先判成拓扑
    if "不用旧" in u or "不再用" in u or "不用向导" in u or "没有向导" in u:
        return "用硬件网络拓扑", None
    if "旧向导" in u or "老向导" in u or "PROFINET向导" in u or "向导" in u:
        return "还想用旧向导", None
    if "拓扑" in u or "硬件网络" in u:
        return "用硬件网络拓扑", None
    return None, (f"配网方式「{s}」认不出——只认 用硬件网络拓扑 / 还想用旧向导 / "
                  "不确定")


def parse_devices(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「不用重新加」里含着「重新加」
    if ("不用重新" in u or "不需要重新" in u or "不用再" in u or "不用管" in u
            or "自动" in u or "带过来" in u or "跟着" in u):
        return "自动带过来", None
    if ("重新加" in u or "重新配" in u or "重配" in u or "一个个" in u
            or "再加一遍" in u or "要再加" in u):
        return "以为要重新加", None
    return None, (f"设备预期「{s}」认不出——只认 自动带过来 / 以为要重新加 / "
                  "不确定")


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
    need = ("seg", "src", "method", "cpu", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "src": "工程创建版本", "method": "迁移方式",
              "cpu": "源 CPU 型号", "verdict": "结论"}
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
        cpu, e_cpu = parse_cpu(r.get("cpu"))
        saved, e_saved = parse_saved(r.get("saved"))
        used, e_used = parse_used(r.get("used"))
        rt, e_rt = parse_count(r.get("rt"))
        irt, e_irt = parse_count(r.get("irt"))
        want_model, e_wm = parse_want_model(r.get("wantmodel"))
        want_fw, e_wf = parse_want_fw(r.get("wantfw"))
        how, e_how = parse_howconfig(r.get("howconfig"))
        dev, e_dev = parse_devices(r.get("devices"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- PN0 认不出与填错
        errs = [e for e in (e_src, e_method, e_cpu, e_saved, e_used, e_rt,
                            e_irt, e_wm, e_wf, e_how, e_dev, e_vd) if e]
        if errs:
            _add(findings, "PN0", where, errs[0])
            continue

        no_pn = (used == "没用")

        # ---- PN1 版本门槛
        if src == "V2.7 及更早" and saved == "没保存过":
            _add(findings, "PN1", where,
                 "源工程创建于 V2.7 及更早，却没在 2.8 里打开并保存——官方："
                 "「只有使用 STEP 7-Micro/WIN SMART（2.8 版）或 STEP 7-Micro/WIN "
                 "SMART V3（3.0 版）创建的项目才能迁移到 3.2 版。对于在 "
                 "STEP 7-Micro/WIN SMART（2.8 版）之前版本中创建的项目，需要在 "
                 "2.8 版 中打开并保存，然后将其迁移到 STEP 7-Micro/WIN SMART V3"
                 "（3.2 版）」")
            continue

        # ---- 经济型 CR：这一页一次都没提，判不了
        if cpu == "经济型 CR":
            blind.append(
                f"{where}：源 CPU 是经济型 CR——官方这一页三档只列了标准型 ST/SR"
                "（打开两档、迁移一档），经济型 CR 一次都没提，PROFINET 迁过去会"
                "怎样判不了（HSC 移植页写的是经济型两条路都失败，但那是 HSC 层的"
                "结论，不往这一层套）")
            continue

        # ---- PN2 旧向导已取消
        if not no_pn and how == "还想用旧向导":
            _add(findings, "PN2", where,
                 "迁移后还想用旧版 PROFINET 向导——官方：「STEP7 Micro/WIN SMART"
                 "从V3.2版本开始，不再提供旧版的PROFINET向导，改由硬件网络拓扑来"
                 "组态PROFINET 设备」。这不是找不到入口的问题，是这条路没有了："
                 "新增设备、改设备参数都要在硬件网络拓扑里做")
            continue

        # ---- PN3 迁移却期望型号不变
        if method == "迁移" and want_model == "保持原型号":
            _add(findings, "PN3", where,
                 "用「迁移」却期望 CPU 型号保持原样——官方：「CPU为标准型CPU，可以"
                 "使用STEP7 Micro/WIN SMART(V3.2 版)迁移选项对原项目进行迁移操作，"
                 "…CPU硬件类型变更为ST32」，迁移这一路不保留原型号，一律变 ST32")
            continue

        # ---- PN4 打开 + 40/60 期望 V3.2
        if method == "打开" and cpu in STD_40_60 and want_fw == "V3.2":
            _add(findings, "PN4", where,
                 f"用「打开」迁 {cpu} 却期望固件 V3.2——官方：「CPU硬件类型不变，"
                 "产品订货号变更，固件版本替换为V3.0」，这一档固件是 V3.0，不是 "
                 "V3.2")
            continue

        # ---- PN5 打开 + 20/30 期望型号不变或固件 V3.0
        if method == "打开" and cpu in STD_20_30 and (
                want_fw == "V3.0" or want_model == "保持原型号"):
            _add(findings, "PN5", where,
                 f"用「打开」迁 {cpu} 却期望型号不变或固件 V3.0——官方：「CPU硬件"
                 "类型变更为ST32，产品订货号变更，固件版本替换为V3.2」，这一档型号"
                 "会变成 ST32、固件是 V3.2")
            continue

        # ---- PN6 RT 设备台数
        if _is_num(rt) and rt > MAX_RT:
            _add(findings, "PN6", where,
                 f"原工程 {rt} 台 RT 设备——官方：「支持最多10路RT设备」，10 是 "
                 "G2 V3.2 的上限，超出的设备迁过去接不上；要么减设备，要么拆到第二"
                 "台控制器上")
            continue

        # ---- PN7 IRT 伺服轴
        if _is_num(irt) and irt > MAX_IRT:
            _add(findings, "PN7", where,
                 f"原工程 {irt} 路 IRT 伺服轴——官方：「支持最多8路IRT伺服轴」，"
                 "8 是 G2 V3.2 的上限；IRT 与 RT 两句官方是分开写的，别拿 10 去套"
                 "伺服轴")
            continue

        # ---- PN8 以为要重新加设备
        if not no_pn and dev == "以为要重新加":
            _add(findings, "PN8", where,
                 "以为迁移后设备要一台一台重新加——官方在三种情况后面都写了"
                 "「软件会自动将原PROFINET向导内容迁移到硬件网络拓扑当中」，"
                 "不用重加；照旧习惯重配一遍，反而可能把已经搬过来的设备名与"
                 "传输区改坏")
            continue

        # ---- 盲区
        if src is None:
            blind.append(f"{where}：没填工程创建版本（判不了能不能直接迁）")
        elif src == "不确定":
            blind.append(f"{where}：工程创建版本填了不确定（判不了能不能直接迁）")
        elif src == "V3.0":
            blind.append(f"{where}：工程是 V3.0 建的——官方这一页三个格子全部以"
                         "「V2.8 版组态的项目」开头，V3.0 工程迁过去 PROFINET 怎么"
                         "处理没写，判不了")
        if src == "V2.7 及更早":
            if saved is None:
                blind.append(f"{where}：没填低版本工程在 2.8 里保存过没有"
                             "（判不了能不能直接迁）")
            elif saved == "不确定":
                blind.append(f"{where}：2.8 里的保存情况填了不确定"
                             "（判不了能不能直接迁）")
            elif saved == "不适用":
                blind.append(f"{where}：源工程是 V2.7 及更早，却又填「不适用」——"
                             "两处对不上，判不了")
        if method is None:
            blind.append(f"{where}：没填迁移方式（判不了是「打开」还是「迁移」）")
        elif method == "不确定":
            blind.append(f"{where}：迁移方式填了不确定（判不了用哪个按钮）")
        if cpu is None:
            blind.append(f"{where}：没填源 CPU 型号（判不了走哪条路、结果是什么）")
        elif cpu == "不确定":
            blind.append(f"{where}：CPU 型号填了不确定（判不了走哪条路）")
        if used is None:
            blind.append(f"{where}：没填原工程有没有用 PROFINET 向导"
                         "（判不了要不要管这一块）")
        elif used == "不确定":
            blind.append(f"{where}：有没有用向导填了不确定（判不了要不要管这一块）")
        if used == "用了":
            if rt is None:
                blind.append(f"{where}：没填 RT 设备台数（判不了够不够 10 台）")
            elif rt == "不确定":
                blind.append(f"{where}：RT 台数填了不确定（判不了够不够 10 台）")
            if irt is None:
                blind.append(f"{where}：没填 IRT 伺服轴数（判不了够不够 8 路）")
            elif irt == "不确定":
                blind.append(f"{where}：IRT 轴数填了不确定（判不了够不够 8 路）")
        if used == "没用" and ((_is_num(rt) and rt > 0)
                              or (_is_num(irt) and irt > 0)):
            blind.append(f"{where}：填了「没用 PROFINET 向导」却又填了设备台数——"
                         "两处对不上，判不了")
        if used == "没用" and (how == "还想用旧向导"
                              or dev == "以为要重新加"):
            blind.append(f"{where}：填了「没用 PROFINET 向导」，却又在说迁移后怎么配"
                         "网 / 怎么处理设备——两处对不上，判不了")
        if used == "用了" and _is_num(rt) and rt == 0 and _is_num(irt) and irt == 0:
            blind.append(f"{where}：填了「用了 PROFINET 向导」却又填 0 台设备、0 路 "
                         "IRT——两处对不上，判不了")
        if want_model is None:
            blind.append(f"{where}：没填期望迁移后 CPU 型号（判不了型号期待对不对）")
        elif want_model == "不确定":
            blind.append(f"{where}：期望型号填了不确定（判不了型号期待对不对）")
        if want_fw is None:
            blind.append(f"{where}：没填期望迁移后固件（判不了固件期待对不对）")
        elif want_fw == "不确定":
            blind.append(f"{where}：期望固件填了不确定（判不了固件期待对不对）")
        if not no_pn:
            if how is None:
                blind.append(f"{where}：没填迁移后打算怎么配 PROFINET"
                             "（判不了会不会还在找旧向导）")
            elif how == "不确定":
                blind.append(f"{where}：配网方式填了不确定"
                             "（判不了会不会还在找旧向导）")
            if dev is None:
                blind.append(f"{where}：没填迁移后设备打算怎么处理"
                             "（判不了会不会白重配一遍）")
            elif dev == "不确定":
                blind.append(f"{where}：设备预期填了不确定"
                             "（判不了会不会白重配一遍）")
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
                   "官方一致、知道旧向导已经改成硬件网络拓扑、台数没超上限、"
                   "设备也不用重加。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G1 到 G2 迁移里的 PROFINET")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-09-30")
    L.append("  《PROFINET通信移植》 materialaggregation_5589")
    L.append("")
    L.append("一句话定位：")
    L.append("  型号固件那套规则与 HSC 那页一字不差；真正变了的是配网方式——")
    L.append("  V3.2 起没有旧版 PROFINET 向导，改由硬件网络拓扑组态。")
    L.append("")
    L.append("三个格子（源工程是 V2.8 组态的）：")
    L.append("  打开 + ST/SR40、60   型号不变，订货号变，固件 V3.0")
    L.append("  打开 + ST/SR20、30   型号变 ST32，订货号变，固件 V3.2")
    L.append("  迁移 + 标准型        型号变 ST32，订货号变，固件 V3.2")
    L.append("  三种情况的共同点：原 PROFINET 向导内容会自动迁进硬件网络拓扑。")
    L.append("")
    L.append("两个不变：")
    L.append("  不用重加设备    「软件会自动将原PROFINET向导内容迁移到硬件网络")
    L.append("                  拓扑当中」")
    L.append("  不用再找向导    「不再提供旧版的PROFINET向导」")
    L.append("")
    L.append("能力上限（G2 V3.2）：")
    L.append("  硬件  最多 8 路 IRT 伺服轴、最多 10 路 RT 设备（两句分开写，")
    L.append("        没说相加还是包含）")
    L.append("  软件  硬件网络拓扑三视图：拓扑视图（组态网络拓扑）、设备视图")
    L.append("        （管理配置 RT 设备）、拓扑比较（在线网络与配置网络比对）")
    L.append("")
    L.append("九条码（同一个问题只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：PN0 -> PN1 -> PN2 -> PN3 -> PN4 -> PN5 -> PN6 -> PN7 -> PN8")
    L.append("  认不出最先、版本门槛是前提、配网方式是这一页的核心变化、型号规则")
    L.append("  迁移与打开相反、打开两档分开、能力上限、设备预期是最后的外围提醒。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只读：不读工程、不连设备、不改组态。")
    L.append("网络拓扑本身归 profinet-topology.md 与 profinet_map.py，这一篇不重复。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("三种 CPU 三种结果，三种情况都自动搬向导内容")
    L.append("")
    L.append("【打开】File -> Open（源工程是 V2.8 组态的）")
    L.append("  ST/SR40、ST/SR60")
    L.append("    型号      不变")
    L.append("    订货号    变更")
    L.append("    固件      替换为 V3.0")
    L.append("    PROFINET  原向导内容自动迁进硬件网络拓扑")
    L.append("  ST/SR20、ST/SR30")
    L.append("    型号      变更为 ST32")
    L.append("    订货号    变更")
    L.append("    固件      替换为 V3.2")
    L.append("    PROFINET  原向导内容自动迁进硬件网络拓扑")
    L.append("")
    L.append("【迁移】File -> Operations -> Migrate（或 Ctrl+M）")
    L.append("  标准型 CPU")
    L.append("    型号      变更为 ST32")
    L.append("    订货号    变更")
    L.append("    固件      替换为 V3.2")
    L.append("    PROFINET  原向导内容自动迁进硬件网络拓扑")
    L.append("")
    L.append("【配网方式变了】")
    L.append("  V3.2 起不再提供旧版 PROFINET 向导，改由硬件网络拓扑组态。")
    L.append("  三个视图：拓扑视图 / 设备视图 / 拓扑比较。")
    L.append("")
    L.append("【能力上限】G2 V3.2")
    L.append("  IRT 伺服轴   最多 8 路")
    L.append("  RT 设备      最多 10 台")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "src": "V2.8", "method": "打开", "cpu": "ST40/SR40", "saved": "不适用",
        "used": "用了", "rt": "4", "irt": "0", "wantmodel": "保持原型号",
        "wantfw": "V3.0", "howconfig": "用硬件网络拓扑",
        "devices": "自动带过来", "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    # 干净四行
    mk(1)                                                    # 打开 + 40/60
    mk(2, cpu="ST20/SR20", wantmodel="ST32", wantfw="V3.2")  # 打开 + 20/30
    mk(3, method="迁移", wantmodel="ST32", wantfw="V3.2")     # 迁移 + 标准型
    mk(4, used="没用", rt="0", irt="0", howconfig="", devices="")  # 没用 PROFINET
    # PN1
    mk(5, src="V2.7 及更早", saved="没保存过")
    mk(6, src="更早的版本", saved="没在 2.8 里打开保存")
    # PN2
    mk(7, howconfig="还想用旧向导")
    mk(8, howconfig="用 PROFINET 向导配")
    # PN3
    mk(9, method="迁移", wantmodel="保持原型号", wantfw="V3.2")
    # PN4
    mk(10, wantfw="V3.2")
    mk(11, cpu="ST60/SR60", wantfw="V3.2")
    # PN5
    mk(12, cpu="ST30/SR30", wantmodel="ST32", wantfw="V3.0")
    mk(13, cpu="ST20/SR20", wantmodel="保持原型号", wantfw="V3.2")
    # PN6 / PN7
    mk(14, rt="12")
    mk(15, rt="11", irt="0")
    mk(16, irt="9")
    mk(17, irt="10", rt="4")
    # PN8
    mk(18, devices="以为要重新加")
    mk(19, devices="要一台一台重新配")
    # 盲区
    mk(20, src="")
    mk(21, method="")
    mk(22, cpu="")
    mk(23, used="")
    mk(24, rt="")
    mk(25, irt="")
    mk(26, wantmodel="")
    mk(27, wantfw="")
    mk(28, howconfig="")
    mk(29, devices="")
    mk(30, verdict="")
    mk(31, src="V3.0")
    mk(32, cpu="CR40s")
    mk(33, src="V2.7 及更早", saved="不适用")
    mk(34, used="没用", rt="3", howconfig="", devices="")
    mk(35, used="用了", rt="0", irt="0")
    mk(40, used="没用", rt="0", irt="0", howconfig="还想用旧向导")
    # PN0
    mk(36, method="拖进去")
    mk(37, rt="几台")
    mk(38, howconfig="随便")
    mk(39, devices="看情况")
    return rows


def _demo_csv() -> str:
    order = ["seg", "src", "method", "cpu", "saved", "used", "rt", "irt",
             "wantmodel", "wantfw", "howconfig", "devices", "verdict", "note"]
    head = ["段号", "工程创建版本", "迁移方式", "源 CPU 型号",
            "低版本工程在 2.8 里保存过没有", "原工程有没有用 PROFINET 向导",
            "原工程 RT 设备台数", "原工程 IRT 伺服轴数", "期望迁移后 CPU 型号",
            "期望迁移后固件", "迁移后打算怎么配 PROFINET",
            "迁移后设备打算怎么处理", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G1 到 G2 迁移里 PROFINET 的后果核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三个格子、两个不变、九条码")
    sub.add_parser("paths", help="三种 CPU 三种结果与配网方式的变化")
    sub.add_parser("demo", help="输出四十行样本 CSV")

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
