#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_power_check.py — G2 轴使能与 MC_Power 使用要求核对（离线只读）。

一句话：`MC_Power` 是「所有轴运动操作的必要前提」，但它自己的坑全是**反直觉**的
——`Enable` 是电平，给脉冲下一周期就回 Disable；可**常 ON 也不行**，CPU 重启后
会报 `16#2001`（轴使能失败：驱动器未就绪），因为使能检查只发生在 FALSE→TRUE
那一刻；一个轴只许一个实例使能；出错之后 `Status` 立刻落 FALSE，要 `MC_Reset`
才能再使能。包内没有任何一处讲过这一层：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_home_check.py` | 回零与回零状态丢失 | 只提 `Status` 与轴状态机，不讲使能前提 |
| `g2_motion_combo_check.py` | 一根轴能配哪些功能 | 只说 RT 组态报错，不给判据 |
| `g2_stop_check.py` | 停止与暂停语义 | 只说「停止不改使能」，不讲怎么使能 |
| `motion_check.py` | 指令写法与错误码 | 不判使能前提与输出关系 |

改动前 `grep` 确认：`16#2001` 在包里**零命中**；`MC_Power` 只在别人的上下文里
出现过（回零状态表、轴类型表、停止指令的超驰列表），**没有一处讲它的前置条件、
单实例、Enable 电平与输出顺序**。

官方两页（西门子下载中心，2026-11-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 基本指令-MC_Power | materialaggregation_5643 | 引脚含义、Enable 电平、输出含义、16#2001 的常见原因 |
| S7-200 SMART G2 IRT轴MC_Power 的使用要求 | materialaggregation_5642 | 前置条件、单实例、超驰、启用与禁用时序 |

这一页给的是四样东西：

1. **两条前置条件**：控制器与驱动器之间已建立通信；轴必须已正确组态，轴状态处于
   `Drive Ready`；
2. **单实例控制**：每个轴仅允许由一个 `MC_Power` 实例使能；
3. **Enable 是电平**，而且使能检查只在 FALSE→TRUE 那一刻做——所以「常 ON」会在
   CPU 重启后翻车；
4. **输出顺序**：先 `Valid`（实例已成功绑定到轴），再 `Status`（轴已使能）；
   一旦出错 `Status` 立即落 FALSE、`Error` 立即 TRUE。

用法
----
    python g2_power_check.py map
    python g2_power_check.py states
    python g2_power_check.py demo
    python g2_power_check.py check 使能表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字、轴类型或
用途认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 轴类型, 是否已组态, 通信已建立, 已到 Drive Ready, 使能实例数,
    Enable 写法, Valid, Status, Error, 已做 MC_Reset, 有运动指令在跑,
    用它做什么, 结论, 备注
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
# official：前置条件那两条只写在「IRT 轴 MC_Power 的使用要求」页上
AXIS_TYPES = ("IRT", "PTO", "虚轴", "不确定")

# official：Enable 是电平；但使能检查只在 FALSE→TRUE 那一刻做
ENABLE_STYLES = ("电平保持", "常ON", "脉冲")

# official：用它做什么决定判据方向
USES = ("使能轴", "停轴", "只是禁用")

# official：五个驱动器状态（只在 map 与参考页里解释，不参与判定）
DRIVE_STATES = (
    ("S1", "禁止上电", "驱动器关闭，必要时制动器闭合"),
    ("S2", "准备上电", "驱动器已准备好接收电源"),
    ("S3", "已上电", "驱动器已上电，必要时制动器释放"),
    ("S4", "运行中", "驱动器已释放，制动器已释放"),
    ("S5", "正在关断", "驱动器按照预定义斜坡进行制动"),
)

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = ("PW0", "PW1", "PW2", "PW3", "PW4", "PW5", "PW6", "PW7",
               "PW8", "PW9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PW7"] = "WARN"
SEVERITY["PW8"] = "WARN"
SEVERITY["PW9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PW0": "认不出与填错（轴类型、数字、用途、结论）",
    "PW1": "前置条件不满足（没组态 / 通信没建立）却期望使能成功",
    "PW2": "轴状态没到 Drive Ready 却期望使能成功",
    "PW3": "一个轴用了不止一个 MC_Power 实例（官方：单实例控制）",
    "PW4": "Enable 用脉冲（Enable=0 就切回 Disable，下一周期就禁用了）",
    "PW5": "有 Error 却没做 MC_Reset 就期望重新使能",
    "PW6": "没使能（Status=FALSE）却让运动指令在跑",
    "PW7": "Enable 常 ON（如 SM0.0 一直导通）——CPU 重启后会报 16#2001",
    "PW8": "输出自相矛盾（Valid 先于 Status；出错时 Status 立即落 FALSE）",
    "PW9": "用 Enable=FALSE 当减速停（官方：立即中止所有运动指令，没有减速）",
}

BOUNDARY = [
    "只判这一行填的使能前提与输出关系自不自洽，不读工程、不连设备、不改组态",
    "官方没给 ErrorID 的码表，本包不解释具体错误码，只按 Error 与 ErrorID 的有无判",
    "五个驱动器状态（S1~S5）只在 map 与参考页里解释，不参与判定——"
    "官方没说它们与那句 Drive Ready 怎么一一对应",
    "使能用了多久、Status 什么时候变 TRUE，离线看不到，必须在线看时序",
    "驱动器侧的就绪信号与通信质量离线看不到",
    "PTO 轴与虚轴没有驱动器通信，那两条前置条件官方只写了 PN IRT 轴，对它们不判",
    "回零状态会不会因 MC_Power 掉电而丢，归 g2_home_check.py",
    "用哪条指令停轴归 g2_stop_check.py，本工具只说 Enable=FALSE 不是减速停",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "axis": ("axis", "轴类型", "轴", "轴种类"),
    "cfg": ("cfg", "是否已组态", "已组态", "组态完成", "轴已组态"),
    "comm": ("comm", "通信已建立", "通信", "与驱动器通信", "通信正常"),
    "ready": ("ready", "已到 Drive Ready", "Drive Ready", "驱动器就绪",
              "轴状态", "已就绪"),
    "inst": ("inst", "使能实例数", "MC_Power 实例数", "实例数", "几个实例"),
    "style": ("style", "Enable 写法", "Enable写法", "Enable", "使能写法",
              "怎么给使能"),
    "valid": ("valid", "Valid", "Valid输出", "实例已绑定"),
    "status": ("status", "Status", "Status输出", "使能状态", "轴已使能"),
    "error": ("error", "Error", "Error输出", "有错", "报错"),
    "reset": ("reset", "已做 MC_Reset", "已复位", "MC_Reset", "做过复位"),
    "running": ("running", "有运动指令在跑", "运动指令在跑", "有指令在跑",
                "正在运动"),
    "use": ("use", "用它做什么", "用途", "拿它干什么", "使用目的"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "就绪", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "没就绪", "关")

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    m = NUM_RE.search(s)
    if not m:
        return None, f"「{s}」不是数字"
    rest = s[m.end():]
    if re.search(r"\d", rest):
        return None, f"「{s}」里不止一个数字，认不出填的是哪个"
    return float(m.group(0)), None


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    if "IRT" in u.upper():
        return "IRT", None
    if "虚" in u:
        return "虚轴", None
    if "PTO" in u.upper() or "脉冲" in u:
        return "PTO", None
    return None, (f"轴类型「{s}」认不出——只认 IRT / PTO / 虚轴 / 不确定")


def parse_style(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if u in ("SM0.0", "SM00", "常ON", "一直ON", "一直导通", "常通"):
        return "常ON", None
    if u in ("电平保持", "电平", "保持", "TRUE"):
        return "电平保持", None
    if u in ("脉冲", "上升沿", "一个扫描周期", "单次"):
        return "脉冲", None
    return None, (f"Enable 写法「{s}」认不出——只认 电平保持 / 常ON / 脉冲")


def parse_use(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    if "停" in u:
        return "停轴", None
    if "禁用" in u and "使能" not in u:
        return "只是禁用", None
    if "使能" in u or "正常" in u or "用" in u:
        return "使能轴", None
    return None, (f"用途「{s}」认不出——只认 使能轴 / 停轴 / 只是禁用")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("正常", "没问题", "OK", "好", "无风险"):
        return "正常", None
    if u in ("有风险", "风险", "有问题", "要改", "不通过"):
        return "有风险", None
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    return None, f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定"


def parse_bool(text: str | None) -> bool | None:
    s = _s(text)
    if not s:
        return None
    u = _up(s)
    if u in (x.upper() for x in YES):
        return True
    if u in (x.upper() for x in NO):
        return False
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
    need = ("seg", "axis", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "axis": "轴类型", "verdict": "结论"}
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


def _fmt(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:g}"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        axis, e_ax = parse_axis(r.get("axis"))
        style, e_st = parse_style(r.get("style"))
        use, e_use = parse_use(r.get("use"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        inst, e_inst = parse_num(r.get("inst"))
        cfg = parse_bool(r.get("cfg"))
        comm = parse_bool(r.get("comm"))
        ready = parse_bool(r.get("ready"))
        valid = parse_bool(r.get("valid"))
        status = parse_bool(r.get("status"))
        error = parse_bool(r.get("error"))
        reset = parse_bool(r.get("reset"))
        running = parse_bool(r.get("running"))

        # ---- PW0 认不出与填错
        errs = [e for e in (e_ax, e_st, e_use, e_vd, e_inst) if e]
        if errs:
            _add(findings, "PW0", where, errs[0])
            continue

        if axis is None:
            blind.append(f"{where}：没填轴类型（判不了那两条前置条件适不适用）")
            continue

        # ---- PW1 前置条件：没组态 / 通信没建立
        if axis == "IRT" and (cfg is False or comm is False):
            miss = []
            if cfg is False:
                miss.append("轴没正确组态")
            if comm is False:
                miss.append("控制器与驱动器之间通信没建立")
            _add(findings, "PW1", where,
                 "IRT 轴使能的两条前置条件不满足：" + "、".join(miss)
                 + "——官方：「PN IRT 轴须满足以下条件：控制器与驱动器之间已建立"
                 "通信；轴必须已正确组态，轴状态处于 Drive Ready」")
            continue

        # ---- PW2 没到 Drive Ready
        if axis == "IRT" and ready is False:
            _add(findings, "PW2", where,
                 "轴状态没到 Drive Ready——官方把「轴状态处于 Drive Ready」"
                 "写进了前置条件；没到位就使能，会卡在「验证驱动器状态和通信状态」"
                 "那一步内部检查上")
            continue

        # ---- PW3 单实例
        if inst is not None and inst > 1:
            _add(findings, "PW3", where,
                 f"这个轴用了 {_fmt(inst)} 个 MC_Power 实例——官方：「每个轴仅允许"
                 "由一个 MC_Power FB 实例使能。如果一个轴已被某个 MC_Power FB "
                 "实例成功使能，则无法使用另一个 MC_Power FB 实例来使能该轴」")
            continue

        # ---- PW4 Enable 用脉冲
        if style == "脉冲":
            _add(findings, "PW4", where,
                 "Enable 用脉冲给——官方：「Enable 为电平触发。Enable=0:将轴切换为"
                 "禁用（Disable）状态。Enable=1:将轴切换为工作 (Standstill) 状态」，"
                 "脉冲之后下一周期就回 0，轴又变回 Disable 了")
            continue

        # ---- PW5 有错没复位（留空不算「没做」，那会落盲区）
        if error is True and reset is False:
            _add(findings, "PW5", where,
                 "Error 已经为 TRUE 却没做 MC_Reset 就期望重新使能——官方：「要清除"
                 " MC_Power 中的错误状态并使轴能够重新进入使能状态，需要使用 "
                 "MC_Reset 指令」")
            continue

        # ---- PW8 输出自相矛盾
        if valid is False and status is True:
            _add(findings, "PW8", where,
                 "Valid 是 FALSE 而 Status 是 TRUE——官方时序是「此时，Valid 输出会"
                 "变为 TRUE，在轴成功使能后，Status 输出将变为 TRUE」，Valid 是"
                 "「MC_Power FB 实例已成功绑定到轴」，它不可能比 Status 晚")
            continue
        if error is True and status is True:
            _add(findings, "PW8", where,
                 "Error 是 TRUE 而 Status 还是 TRUE——官方：「一旦检测到轴对象发生"
                 "错误，MC_Power FB 实例会立即更新其输出：Status 输出将变为 FALSE，"
                 "Error 输出将变为 TRUE」，两个同时为 TRUE 说明表抄错了")
            continue

        # ---- PW6 没使能就发运动指令
        if status is False and running is True:
            _add(findings, "PW6", where,
                 "Status 是 FALSE（轴没使能）却有运动指令在跑——官方：「只有在 "
                 "MC_Power 成功使能轴后，其他运动控制指令……才能正常工作」，"
                 "而且「应根据 MC_Power 的状态来触发后续运动指令」")
            continue

        # ---- PW7 Enable 常 ON
        if style == "常ON":
            _add(findings, "PW7", where,
                 "Enable 用 SM0.0 一直导通——官方 FAQ 把「IRT 轴 MC_POWER 指令使能"
                 "管脚 Enable 处于闭合状态，如使用 SM0.0 一直导通」列为「CPU 重启后 "
                 "MC_POWER 报错 16#2001（轴使能失败：驱动器未就绪）」的可能原因；"
                 "使能检查发生在 FALSE→TRUE 那一刻，常 ON 就没有那一刻")
            continue

        # ---- PW9 把 Enable=FALSE 当减速停
        if use == "停轴":
            _add(findings, "PW9", where,
                 "想用 Enable=FALSE 把轴停下来——官方：「禁用轴（输入参数 Enable="
                 "FALSE）会立即中止关联轴的所有运动控制指令」，是立即中止、没有"
                 "减速过程；要按减速度停用 MC_Stop 或 MC_Halt")
            continue

        # ---- 盲区
        if axis == "IRT":
            miss = [n for n, v in (("是否已组态", cfg), ("通信已建立", comm),
                                   ("已到 Drive Ready", ready)) if v is None]
            if miss:
                blind.append(f"{where}：没填" + "、".join(miss)
                             + "（IRT 轴那两条前置条件判不了）")
        elif axis == "不确定":
            blind.append(f"{where}：轴类型填了不确定（判不了那两条前置条件"
                         "适不适用）")
        elif cfg is None:
            blind.append(f"{where}：没填是否已组态（判不了使能前提）")
        if status is None:
            blind.append(f"{where}：没填 Status（判不了轴到底使能没有）")
        if use is None:
            blind.append(f"{where}：没填用它做什么（判不了这个用法对不对）")
        elif use == "不确定":
            blind.append(f"{where}：用途填了不确定（判不了这个用法对不对）")
        if error is True and reset is None:
            blind.append(f"{where}：Error 为 TRUE 但没填有没有做 MC_Reset"
                         "（判不了能不能再使能）")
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
        out.append("这一张表里的使能前提与输出关系自洽：前置条件到位、只用一个实例、"
                   "Enable 是电平、没使能时没有指令在跑。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 轴使能与 MC_Power 使用要求")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 基本指令-MC_Power》 materialaggregation_5643")
    L.append("  《S7-200 SMART G2 IRT轴MC_Power 的使用要求》 "
             "materialaggregation_5642")
    L.append("")
    L.append("一句话定位：")
    L.append("  「MC_Power 指令主要用于控制轴的使能与禁用。它是所有轴运动操作的")
    L.append("   必要前提，只有在 MC_Power 成功使能轴后，其他运动控制指令……")
    L.append("   才能正常工作。」「应根据 MC_Power 的状态来触发后续运动指令。」")
    L.append("")
    L.append("引脚：")
    L.append("  EN      使能端，「需要一直导通」")
    L.append("  Axis    轴名称")
    L.append("  Enable  轴使能端，电平触发")
    L.append("          0 -> 切换为禁用（Disable）状态")
    L.append("          1 -> 切换为工作（Standstill）状态")
    L.append("  Status  轴的使能状态")
    L.append("  Valid   MC_Power FB 实例已成功绑定到轴")
    L.append("  Error   指令发生错误；ErrorID 表示错误信息")
    L.append("")
    L.append("两条前置条件（只针对 PN IRT 轴）：")
    L.append("  · 控制器与驱动器之间已建立通信")
    L.append("  · 轴必须已正确组态，轴状态处于 Drive Ready")
    L.append("")
    L.append("驱动器五个状态（官方列在这里，本包不据此判定）：")
    for code, name, desc in DRIVE_STATES:
        L.append(f"  {code}  {name}：{desc}")
    L.append("  官方没说这五个状态与那句 Drive Ready 怎么一一对应，本包不猜。")
    L.append("")
    L.append("三条反直觉的规定：")
    L.append("  1. 单实例控制：每个轴仅允许由一个 MC_Power 实例使能；")
    L.append("     一个轴已被某实例使能后，无法用另一个实例使能它。")
    L.append("  2. Enable 是电平，但使能检查只在 FALSE→TRUE 那一刻做——")
    L.append("     所以「SM0.0 一直导通」会在 CPU 重启后报 16#2001")
    L.append("     （轴使能失败：驱动器未就绪）。官方 FAQ 原文把「Enable 处于")
    L.append("     闭合状态，如使用 SM0.0 一直导通」列为可能原因之一。")
    L.append("  3. 运动控制指令无法中止 MC_Power 的执行（包括启用和禁用）；")
    L.append("     反过来「禁用轴（Enable=FALSE）会立即中止关联轴的所有运动控制")
    L.append("     指令」——所以它不是减速停。")
    L.append("")
    L.append("输出顺序与出错：")
    L.append("  Enable 从 FALSE 切 TRUE -> 内部检查（驱动器状态、通信状态）->")
    L.append("  发使能信号 -> Valid 变 TRUE -> 使能成功后 Status 变 TRUE")
    L.append("  一旦检测到轴对象错误：Status 立即 FALSE、Error 立即 TRUE；")
    L.append("  要清除错误并使轴能重新使能，需要使用 MC_Reset。")
    L.append("")
    L.append("与相邻工具的分工：")
    L.append("  · g2_home_check.py            回零与回零状态丢失")
    L.append("  · g2_motion_combo_check.py    一根轴能配哪些功能")
    L.append("  · g2_stop_check.py            停止与暂停语义")
    L.append("  · motion_check.py             指令写法与错误码")
    L.append("  · 本工具                      使能前提、单实例、Enable 写法、输出关系")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方没给 ErrorID 的码表，本工具不解释具体错误码，")
    L.append("只判使能前提、Enable 写法与输出关系对不对得上。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _states_text() -> str:
    L: list[str] = []
    L.append("驱动器五个状态（官方原文）")
    L.append("")
    for code, name, desc in DRIVE_STATES:
        L.append(f"  {code}  {name}")
        L.append(f"      {desc}")
    L.append("")
    L.append("轴使能侧的状态（本包口径）：")
    L.append("  Disabled      Enable=0 时「将轴切换为禁用（Disable）状态」")
    L.append("  Standstill    Enable=1 时「将轴切换为工作 (Standstill) 状态」")
    L.append("  Stopping      只出现在停止指令里，不是使能状态")
    L.append("")
    L.append("三个容易混的输出：")
    L.append("  Valid   MC_Power FB 实例已成功绑定到轴（先亮）")
    L.append("  Status  轴的使能状态（后亮）")
    L.append("  Error   指令发生错误（一有错，Status 立即落 FALSE）")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "axis": "IRT", "cfg": "是", "comm": "是", "ready": "是", "inst": "1",
        "style": "电平保持", "valid": "是", "status": "是", "error": "否",
        "reset": "否", "running": "否", "use": "使能轴", "verdict": "正常",
        "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                          # 干净：IRT 电平使能
    mk(2, axis="PTO")                              # 干净：PTO 不受那两条约束
    mk(3, axis="伺服")                              # PW0 轴类型认不出
    mk(4, inst="两个")                              # PW0 实例数认不出
    mk(5, cfg="否")                                 # PW1 没组态
    mk(6, comm="否")                                # PW1 通信没建立
    mk(7, ready="否")                               # PW2 没到 Drive Ready
    mk(8, inst="2")                                 # PW3 两个实例
    mk(9, style="脉冲")                             # PW4 Enable 用脉冲
    mk(10, error="是", reset="否")                   # PW5 有错没复位
    mk(11, status="否", running="是")                # PW6 没使能就发指令
    mk(12, style="常ON")                            # PW7 SM0.0 常导通
    mk(13, valid="否", status="是")                  # PW8 Valid 比 Status 晚
    mk(14, error="是", status="是", reset="是")       # PW8 Error 与 Status 同真
    mk(15, use="停轴")                              # PW9 用 Enable=FALSE 停轴
    mk(16, error="是", reset="是", status="否",
       running="否")                                # 干净：复位过、还没使能
    mk(17, status="否", running="否")                # 干净：没使能也没发指令
    mk(18, axis="")                                 # 盲区：没填轴类型
    mk(19, cfg="")                                  # 盲区：没填是否组态
    mk(20, ready="")                                # 盲区：没填 Drive Ready
    mk(21, status="")                               # 盲区：没填 Status
    mk(22, error="是", status="否", reset="")         # 盲区：有错但没填复位
    mk(23, use="")                                  # 盲区：没填用途
    return rows


def _demo_csv() -> str:
    order = ["seg", "axis", "cfg", "comm", "ready", "inst", "style", "valid",
             "status", "error", "reset", "running", "use", "verdict", "note"]
    head = ["段号", "轴类型", "是否已组态", "通信已建立", "已到 Drive Ready",
            "使能实例数", "Enable 写法", "Valid", "Status", "Error",
            "已做 MC_Reset", "有运动指令在跑", "用它做什么", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 轴使能与 MC_Power 使用要求核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="引脚、两条前置条件、三条反直觉规定与十条码")
    sub.add_parser("states", help="驱动器五个状态与三个输出的先后")
    sub.add_parser("demo", help="输出二十三行样本 CSV")

    p_chk = sub.add_parser("check", help="核对使能表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "states":
        print(_states_text())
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
