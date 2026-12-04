#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_task_mech_check.py — G2 运动控制任务机制与超时门槛核对（离线只读）。

一句话：包内已经知道「运动指令在 Motion 任务里跑」，但**没有任何一处写清
楚那几个任务谁先谁后、超时的门槛到底怎么算**：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_motion_res_check.py` | 资源**上限**（16 轴 / 8 物理可动轴 / 凸轮 361 点） | 只算配得下配不下，不算超时门槛 |
| `g2_scan_stat_check.py` | 扫描**统计量内部一致** | 只查算术，不判任务层级 |
| `g2_res_diag_check.py` | 资源不足的**诊断路径** | 只说「要扫 MC_USER_TASK」，不给公式 |
| `scan_check.py` | 主循环**预算与看门狗** | 只看 `SMW22/24/26` 三个毫秒字 |

改动前 `grep` 确认：`Servo`、`IPO`、`优先级排序`、`超时条件` 在包里
**零命中**；`IPO` 只在 `g2-probe.md` 里作为「下一个 IPO 周期」出现过，
讲的是探针时序，不是任务机制。

官方一页（西门子下载中心，2026-11-11）：

  《S7-200 SMART G2 运动控制任务机制》
                                              materialaggregation_4072

这一页给了三样别处拿不到的东西：

1. **五层任务与优先级排序**：`Servo > IPO > MC_USER_TASK > 用户中断 >
   Main Scan`；
2. **两个超时门槛的公式**（不是阈值，是算法）：
   - 运动控制门槛 = IRT 周期 × 运动控制在 CPU 资源中的占比
   - `MC_USER_TASK` 门槛 = 运动控制门槛 × `MC_USER_TASK` 在运动控制中的占比
   而且判据是**连续三次**，以及**每 50 次的平均时间连续三次**；
3. **未配置 IRT 时的退化**：`MC_USER_TASK`「与 PTO 的基础 4 毫秒时钟周期
   同步运行」，不是按 IRT 周期算。

用法
----
    python g2_task_mech_check.py map
    python g2_task_mech_check.py calc --irt 4 --pct 50 --mcu 60
    python g2_task_mech_check.py calc --irt 4 --pct 50 --mcu 60 \\
                                     --actual 2.4 --avg 1.5 --cnt 3
    python g2_task_mech_check.py demo
    python g2_task_mech_check.py check 任务表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字、
任务或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 任务, 是否配置IRT, IRT周期, 运动控制占CPU, MC_USER_TASK占比,
    实测时间, 每50次平均, 连续超时次数, 填的门槛, 优先级, 结论, 备注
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
# official：五层任务与优先级排序（4072 原文「优先级排序」一行）
TASKS = ("Servo", "IPO", "MC_USER_TASK", "用户中断", "Main Scan")
PRIORITY = {"Servo": 1, "IPO": 2, "MC_USER_TASK": 3,
            "用户中断": 4, "Main Scan": 5}

# 官方只给了这两档的超时门槛；「运动控制」是原文那一档的整体口径
JUDGEABLE = ("运动控制", "MC_USER_TASK")

# official：未配置 IRT 时「与 PTO 的基础 4 毫秒时钟周期同步运行」
PTO_CLOCK = 4.0

# official：「连续三次」与「每 50 次的平均时间」
TIMEOUT_N = 3
AVG_N = 50

VERDICTS = ("正常", "超时", "不确定")

CHECK_CODES = ("TK0", "TK1", "TK2", "TK3", "TK4", "TK5", "TK6", "TK7",
               "TK8", "TK9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["TK6"] = "WARN"
SEVERITY["TK7"] = "WARN"
SEVERITY["TK8"] = "WARN"
SEVERITY["TK9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "TK0": "认不出与填错（任务、是否配置 IRT、数字、优先级、结论）",
    "TK1": "任务名不在官方五层里",
    "TK2": "优先级与官方排序不一致（Servo > IPO > MC_USER_TASK > 用户中断 > Main Scan）",
    "TK3": "未配置 IRT 却按 IRT 周期算门槛（应退到 PTO 的 4 ms 基础时钟）",
    "TK4": "填的门槛与公式算出来的不一致",
    "TK5": "实测或平均或连续次数已到门槛，结论却写「正常」",
    "TK6": "结论写「超时」，但三项数据都没到门槛",
    "TK7": "占比不合理（大于 100 或不大于 0）",
    "TK8": "这一层没有门槛，却填了一个门槛",
    "TK9": "连续次数只到 1 或 2 就判「超时」（官方要求连续三次）",
}

BOUNDARY = [
    "只判这一行填的算术与优先级自不自洽，不读工程、不连设备、不改系统块",
    "官方给的是门槛算法而不是固定阈值，本包按原文公式算，不另设「多少算慢」的分级",
    "Servo 与 IPO 与用户中断与 Main Scan 这四层，官方没给超时门槛，本包不编",
    "实测时间与平均时间离线看不到，必须从 PLC 信息页的扫描速率或在线监控抄",
    "资源上限（16 轴、8 物理可动轴、凸轮 361 点）归 g2_motion_res_check.py",
    "扫描统计量的内部一致（最小 ≤ 上次 ≤ 最大）归 g2_scan_stat_check.py",
    "「轴全停、CPU 红灯时先查哪」的路径归 g2_res_diag_check.py",
    "IRT 周期与轴数量的建议表（1 ms 两根、4 ms 八根等）归 g2_motion_res_check.py，本工具只引用不重算",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "task": ("task", "任务", "任务名", "任务层", "哪一层", "超时对象"),
    "irt_on": ("irt_on", "是否配置IRT", "配置IRT", "是否配置 IRT", "有IRT",
               "IRT已配置", "是否启用IRT"),
    "irt": ("irt", "IRT周期", "IRT 周期", "等时周期", "IRT", "周期"),
    "pct": ("pct", "运动控制占CPU", "运动控制占 CPU", "运动控制占比",
            "运动控制在CPU中的占比", "MC占CPU"),
    "mcu": ("mcu", "MC_USER_TASK占比", "MC_USER_TASK 占比",
            "MC_USER_TASK在运动控制中的占比", "用户任务占比", "MCU占比"),
    "actual": ("actual", "实测时间", "实测", "扫描时间", "实际时间",
               "实测扫描时间"),
    "avg": ("avg", "每50次平均", "每 50 次平均", "50次平均", "平均时间",
            "平均"),
    "cnt": ("cnt", "连续超时次数", "连续次数", "超时次数", "连续超了几次",
            "次数"),
    "limit": ("limit", "填的门槛", "门槛", "门槛值", "限值", "超时门槛"),
    "prio": ("prio", "优先级", "优先次序", "排序"),
    "verdict": ("verdict", "结论", "判断", "超没超", "诊断结论"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已配置", "配置了", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "没配置", "未配置", "关")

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
    return float(m.group(0)), None


def parse_task(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "_")
    low = u.upper()
    if "MC_USER_TASK" in low or "MCUSERTASK" in low or low == "MCU":
        return "MC_USER_TASK", None
    if low in ("SERVO", "伺服", "伺服任务", "IRT伺服控制任务"):
        return "Servo", None
    if low in ("IPO", "插补", "插补任务"):
        return "IPO", None
    if "用户中断" in u or low in ("USERINTERRUPT", "中断"):
        return "用户中断", None
    if "MAIN" in low or "主循环" in u or "主扫描" in u or "主程序" in u:
        return "Main Scan", None
    if "运动控制" in u:
        return "运动控制", None
    # 认得是 PLC 的任务、但不是运动控制的五层：交给 TK1 说清楚
    if re.match(r"^OB\d+$", low) or low in ("循环中断", "时间中断", "硬件中断",
                                            "通信中断", "启动组织块",
                                            "STARTUP", "主程序块"):
        return s, None
    return None, (f"任务「{s}」认不出——官方五层是 Servo / IPO / MC_USER_TASK / "
                  "用户中断 / Main Scan（另可填「运动控制」表示那一档的整体口径）")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("正常", "没超", "未超", "正常范围", "OK", "好"):
        return "正常", None
    if u in ("超时", "超了", "已超", "超出", "超限"):
        return "超时", None
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    return None, f"结论「{s}」认不出——只认 正常 / 超时 / 不确定"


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


def limits(irt: float, pct: float, mcu: float | None) -> dict:
    """按官方公式算两个门槛。"""
    mc = irt * pct / 100.0
    out = {"运动控制": mc, "MC_USER_TASK": None}
    if mcu is not None:
        out["MC_USER_TASK"] = mc * mcu / 100.0
    return out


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
    need = ("seg", "task", "irt_on", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        return [], ("表头缺列：" + "、".join(miss)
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
    return f"第 {r['_seg']} 行"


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

        task, e_task = parse_task(r.get("task"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        irt_on = parse_bool(r.get("irt_on"))
        irt, e1 = parse_num(r.get("irt"))
        pct, e2 = parse_num(r.get("pct"))
        mcu, e3 = parse_num(r.get("mcu"))
        actual, e4 = parse_num(r.get("actual"))
        avg, e5 = parse_num(r.get("avg"))
        cnt, e6 = parse_num(r.get("cnt"))
        limit, e7 = parse_num(r.get("limit"))
        prio, e8 = parse_num(r.get("prio"))

        # ---- TK0 认不出与填错
        errs = [e for e in (e_task, e_vd, e1, e2, e3, e4, e5, e6, e7, e8) if e]
        if errs:
            _add(findings, "TK0", where, errs[0])
            continue
        if not _s(r.get("irt_on")):
            blind.append(f"{where}：没填是否配置 IRT（未配置时要退到 PTO 的 "
                         "4 ms 基础时钟，两种算法差一个量级）")

        # ---- TK1 任务名不在五层里
        if task is None:
            blind.append(f"{where}：没填任务（判不了这是哪一层，"
                         "也就判不了该用哪个门槛）")
            continue
        if task not in TASKS and task not in JUDGEABLE:
            _add(findings, "TK1", where,
                 f"任务「{_s(r.get('task'))}」不在运动控制的五层里——"
                 "Servo / IPO / MC_USER_TASK / 用户中断 / Main Scan。"
                 "组织块（OB1、循环中断等）是 PLC 的调度单位，不是运动控制的"
                 "任务层级；运动指令都在 MC_USER_TASK 里解析")
            continue

        # ---- TK2 优先级与官方排序不一致
        if prio is not None and task in PRIORITY:
            want = PRIORITY[task]
            if abs(prio - want) > 1e-9:
                _add(findings, "TK2", where,
                     f"优先级填了 {_fmt(prio)}，官方排序里 {task} 是第 {want} 位——"
                     "「优先级排序：Servo > IPO > MC_USER_TASK > 用户中断 > "
                     "Main Scan」")
                continue

        # ---- TK7 占比不合理
        bad_pct = []
        if pct is not None and not (0 < pct <= 100):
            bad_pct.append(f"运动控制占 CPU {_fmt(pct)}%")
        if mcu is not None and not (0 < mcu <= 100):
            bad_pct.append(f"MC_USER_TASK 占比 {_fmt(mcu)}%")
        if bad_pct:
            _add(findings, "TK7", where,
                 "、".join(bad_pct) + " 不在 0 到 100 之间——占比是百分数，"
                 "填 50 不是填 0.5")
            continue

        # ---- 算门槛：未配置 IRT 时退到 PTO 4 ms
        eff_irt = irt
        if irt_on is False:
            if irt is not None:
                _add(findings, "TK3", where,
                     f"没配置 IRT，却按 IRT 周期 {_fmt(irt)} ms 算门槛——"
                     "官方：「如果系统未配置 IRT 功能，运动用户任务将退而求其次，"
                     f"与 PTO 的基础 {_fmt(PTO_CLOCK)} 毫秒时钟周期同步运行」")
                continue
            eff_irt = PTO_CLOCK

        # ---- 这一层有没有门槛
        if task not in JUDGEABLE:
            if limit is not None:
                _add(findings, "TK8", where,
                     f"{task} 这一层没有超时门槛，却填了 {_fmt(limit)} ms——"
                     "官方只给了「运动控制」与「MC_USER_TASK」两档的公式；"
                     "Main Scan 与运动控制用户任务是异步执行、互不干扰")
                continue
            blind.append(f"{where}：{task} 这一层官方没给超时门槛，判不了"
                         "（只有「不可中断」「每个主时钟周期内执行」这类执行特征）")
            continue

        # 缺关键数字 -> 盲区
        if eff_irt is None:
            blind.append(f"{where}：没填 IRT 周期，算不出门槛")
            continue
        if pct is None:
            blind.append(f"{where}：没填运动控制占 CPU 的比例，算不出门槛")
            continue
        if task == "MC_USER_TASK" and mcu is None:
            blind.append(f"{where}：MC_USER_TASK 那一档要用两个占比相乘，"
                         "没填 MC_USER_TASK 占比就算不出")
            continue

        want = limits(eff_irt, pct, mcu)[task]

        # ---- TK4 门槛算错
        if limit is not None and want is not None and abs(limit - want) > 1e-6:
            if task == "MC_USER_TASK":
                f = (f"门槛填了 {_fmt(limit)} ms，按公式应是 {_fmt(want)} ms——"
                     f"IRT 周期 {_fmt(eff_irt)} × 运动控制占比 {_fmt(pct)}% × "
                     f"MC_USER_TASK 占比 {_fmt(mcu)}%")
            else:
                f = (f"门槛填了 {_fmt(limit)} ms，按公式应是 {_fmt(want)} ms——"
                     f"IRT 周期 {_fmt(eff_irt)} × 运动控制占比 {_fmt(pct)}%")
            _add(findings, "TK4", where, f)
            continue

        # ---- 三项数据与门槛比
        over = []
        if actual is not None and want is not None and actual >= want:
            over.append(f"实测 {_fmt(actual)} ms 已到门槛 {_fmt(want)} ms")
        if avg is not None and want is not None and avg >= want:
            over.append(f"每 {AVG_N} 次平均 {_fmt(avg)} ms 已到门槛 "
                        f"{_fmt(want)} ms")
        if cnt is not None and cnt >= TIMEOUT_N:
            over.append(f"连续超时 {_fmt(cnt)} 次已到 {TIMEOUT_N} 次")

        # ---- TK9 连续次数不够就判超时
        if (vd == "超时" and cnt is not None and 0 < cnt < TIMEOUT_N
                and not (actual is not None and want is not None
                         and actual >= want)
                and not (avg is not None and want is not None
                         and avg >= want)):
            _add(findings, "TK9", where,
                 f"连续超时只填了 {_fmt(cnt)} 次就判「超时」——官方判据是"
                 f"「连续{TIMEOUT_N}次」，一到两次还不算")
            continue

        # ---- TK5 已经超了却写正常
        if over and vd == "正常":
            _add(findings, "TK5", where,
                 "、".join(over) + "，结论却写「正常」")
            continue

        # ---- TK6 写超时但都没到
        if vd == "超时" and not over:
            detail = []
            if want is not None:
                detail.append(f"门槛 {_fmt(want)} ms")
            if actual is not None:
                detail.append(f"实测 {_fmt(actual)}")
            if avg is not None:
                detail.append(f"平均 {_fmt(avg)}")
            if cnt is not None:
                detail.append(f"连续 {_fmt(cnt)} 次")
            _add(findings, "TK6", where,
                 "结论写「超时」，但" + "、".join(detail)
                 + f" 三项都没到门槛——判据是「连续{TIMEOUT_N}次」与"
                 f"「每 {AVG_N} 次的平均时间连续{TIMEOUT_N}次」")
            continue

        # ---- 盲区：没有实测数据
        if actual is None and avg is None and cnt is None:
            blind.append(f"{where}：实测时间、平均时间、连续次数一个都没填，"
                         "算出门槛也判不了超没超")

    return findings, blind


# ---------------------------------------------------------------- 输出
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
        out.append("这一张表里的算术与优先级自洽：门槛算得对、结论与数据对得上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 运动控制任务机制与超时门槛")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 运动控制任务机制》")
    L.append("  materialaggregation_4072")
    L.append("")
    L.append("五层任务（官方「任务机制」一节）：")
    L.append("  1. Servo        IRT 伺服控制任务")
    L.append("                  最高优先级、周期性执行、不可中断、")
    L.append("                  直接响应 IPO 层的插补输出、在每个主时钟周期内执行")
    L.append("  2. IPO          插补任务")
    L.append("                  按轴号由小到大的顺序进行插补计算、")
    L.append("                  Post IPO 是插补完成后的后处理阶段、")
    L.append("                  在运动控制用户任务完成运动规划后接收新任务")
    L.append("  3. MC_USER_TASK 运动控制用户任务")
    L.append("                  在插补（IPO）任务完成后立即执行；")
    L.append("                  所有用户定义的运动控制指令（IRT 与 PTO 都在内）")
    L.append("                  都在此任务中统一解析和处理")
    L.append("  4. 用户中断")
    L.append("  5. Main Scan    与运动控制用户任务异步执行、互不干扰")
    L.append("")
    L.append("优先级排序（官方原句）：")
    L.append("  Servo > IPO > MC_USER_TASK > 用户中断 > Main Scan")
    L.append("")
    L.append("IRT 与不配 IRT 的差别（官方原句）：")
    L.append("  已配置 IRT 时：任务与 IRT 的等时周期同步运行，")
    L.append("                保证高精度和确定性的运动控制；")
    L.append("  未配置 IRT 时：运动用户任务将退而求其次，")
    L.append(f"                与 PTO 的基础 {_fmt(PTO_CLOCK)} 毫秒时钟周期同步运行。")
    L.append("  所以没配 IRT 的机器按 IRT 周期算门槛，是算错了一整档。")
    L.append("")
    L.append("两个超时门槛（官方给的是算法，不是阈值）：")
    L.append("  运动控制门槛 = IRT 周期 × 运动控制在 CPU 资源中的占比")
    L.append("  MC_USER_TASK 门槛 = 运动控制门槛 × MC_USER_TASK 在运动控制中的占比")
    L.append("")
    L.append("两个判据（官方原文）：")
    L.append(f"  · 运动控制连续{TIMEOUT_N}次超过 IRT 周期；")
    L.append(f"  · 运动控制每 {AVG_N} 次的平均时间连续{TIMEOUT_N}次 ≥ 运动控制门槛。")
    L.append(f"  MC_USER_TASK：扫描时间连续{TIMEOUT_N}次 ≥ MC_USER_TASK 门槛。")
    L.append("")
    L.append("注意「连续三次」是硬条件：一次两次不算超时，这一点最容易误读。")
    L.append("")
    L.append("与相邻工具的分工：")
    L.append("  · g2_motion_res_check.py  资源上限（16 轴 / 8 物理轴 / 凸轮 361 点）")
    L.append("                            以及 IRT 周期与轴数量的建议表")
    L.append("  · g2_scan_stat_check.py   扫描统计量内部一致（最小 ≤ 上次 ≤ 最大）")
    L.append("  · g2_res_diag_check.py    资源不足的诊断路径（先查哪、措施对不对）")
    L.append("  · scan_check.py           主循环预算与看门狗（SMW22/24/26）")
    L.append("  · 本工具                  五层任务的优先级与两个超时门槛的算术")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后（按先后排，不是按码号排——占比与 IRT 配置这两关要先过，")
    L.append("否则会把门槛算歪，后面的比大小全错）：")
    L.append("  TK0 → TK1 → TK2 → TK7 → TK3 → TK8 → TK4 → TK5 → TK9 → TK6")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只有「运动控制」与「MC_USER_TASK」两档有门槛；")
    L.append("Servo、IPO、用户中断、Main Scan 这四层官方没给门槛，本包不编。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _calc(a) -> int:
    irt, e1 = parse_num(a.irt)
    pct, e2 = parse_num(a.pct)
    mcu, e3 = parse_num(a.mcu)
    for e in (e1, e2, e3):
        if e:
            print(e)
            return 3
    if irt is None or pct is None:
        print("要给 --irt 与 --pct（IRT 周期与运动控制在 CPU 资源中的占比）")
        return 3
    if not (0 < pct <= 100):
        print(f"运动控制占比 {_fmt(pct)}% 不在 0 到 100 之间")
        return 3
    if mcu is not None and not (0 < mcu <= 100):
        print(f"MC_USER_TASK 占比 {_fmt(mcu)}% 不在 0 到 100 之间")
        return 3

    mc = limits(irt, pct, mcu)["运动控制"]
    L: list[str] = []
    L.append(f"IRT 周期 {_fmt(irt)} ms，运动控制占 CPU {_fmt(pct)}%")
    if mcu is not None:
        L.append(f"MC_USER_TASK 占运动控制 {_fmt(mcu)}%")
    L.append("")
    L.append(f"运动控制门槛 = {_fmt(irt)} × {_fmt(pct)}% = {_fmt(mc)} ms")
    if mcu is not None:
        mcu_lim = limits(irt, pct, mcu)["MC_USER_TASK"]
        L.append(f"MC_USER_TASK 门槛 = {_fmt(mc)} × {_fmt(mcu)}% = "
                 f"{_fmt(mcu_lim)} ms")
    else:
        mcu_lim = None
        L.append("MC_USER_TASK 门槛 = 运动控制门槛 × MC_USER_TASK 占比"
                 "（没给 --mcu，算不出）")
    L.append("")
    L.append(f"判据：连续 {TIMEOUT_N} 次到门槛才判超时；"
             f"另外看每 {AVG_N} 次的平均时间连续 {TIMEOUT_N} 次。")

    if a.actual is not None or a.avg is not None or a.cnt is not None:
        L.append("")
        L.append("代入实测：")
        ok = True
        if a.actual is not None:
            v = float(a.actual)
            flag = "已到门槛" if v >= mc else "未到门槛"
            if v >= mc:
                ok = False
            L.append(f"  · 实测 {_fmt(v)} ms 对运动控制门槛 {_fmt(mc)} ms：{flag}")
        if a.avg is not None:
            v = float(a.avg)
            flag = "已到门槛" if v >= mc else "未到门槛"
            if v >= mc:
                ok = False
            L.append(f"  · 每 {AVG_N} 次平均 {_fmt(v)} ms 对运动控制门槛 "
                     f"{_fmt(mc)} ms：{flag}")
        if a.cnt is not None:
            v = float(a.cnt)
            if v >= TIMEOUT_N:
                ok = False
                L.append(f"  · 连续超时 {_fmt(v)} 次：已到 {TIMEOUT_N} 次，判超时")
            else:
                L.append(f"  · 连续超时 {_fmt(v)} 次：还没到 {TIMEOUT_N} 次，"
                         "不算超时")
        L.append("")
        L.append("结论：" + ("已超时" if not ok else "未超时"))
        if not ok:
            L.append("下一步：走 g2_res_diag_check.py 的五条诊断路径，"
                     "别只加占比。")

    L.append("")
    L.append("注意：这是门槛，不是「多少算慢」的分级。官方没给分级，本包不编。")
    print("\n".join(L))
    return 0


def _demo_rows() -> list[dict]:
    base = {
        "task": "MC_USER_TASK", "irt_on": "是", "irt": "4", "pct": "50",
        "mcu": "60", "actual": "1.0", "avg": "0.9", "cnt": "0",
        "limit": "1.2", "prio": "3", "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                                   # 干净
    mk(2, task="")                                          # 盲区：缺任务
    mk(3, task="OB1")                                       # TK1 任务认不出
    mk(4, prio="1")                                         # TK2 优先级错
    mk(5, irt_on="否", irt="4")                             # TK3 没配 IRT 却按 IRT 算
    mk(6, limit="2.4")                                      # TK4 门槛算错
    mk(7, actual="1.5", verdict="正常")                      # TK5 超了写正常
    mk(8, verdict="超时")                                    # TK6 没超写超时
    mk(9, pct="150")                                        # TK7 占比不合理
    mk(10, task="Main Scan", prio="5", limit="2")            # TK8 Main 填门槛
    mk(11, cnt="1", verdict="超时")                          # TK9 一次就判超时
    mk(12, task="Servo", prio="1", limit="", actual="",
       avg="", cnt="")                                      # 盲区：这层没门槛
    mk(13, task="运动控制", prio="", limit="2", actual="2.5",
       avg="2.1", cnt="3", verdict="超时")                    # 干净
    mk(14, task="运动控制", prio="", limit="2", actual="1.9",
       avg="1.8", cnt="0", verdict="正常")                    # 干净
    mk(15, task="IPO", prio="2", limit="", actual="", avg="",
       cnt="")                                              # 盲区：IPO 没门槛
    mk(16, irt_on="否", irt="", pct="50", mcu="60", limit="1.2",
       actual="1.5", avg="1.4", cnt="3", verdict="超时")      # 干净（4ms 算）
    mk(17, irt_on="", prio="3")                              # 盲区：没填是否配 IRT
    mk(18, actual="", avg="", cnt="")                        # 盲区：没实测数据
    mk(19, task="用户中断", prio="4", limit="", actual="",
       avg="", cnt="")                                       # 盲区：用户中断没门槛
    mk(20, task="MC_USER_TASK", mcu="", limit="", actual="",
       avg="", cnt="")                                       # 盲区：缺 MCU 占比
    mk(21, actual="很快")                                    # TK0 数字不是数字
    return rows


def _demo_csv() -> str:
    order = ["seg", "task", "irt_on", "irt", "pct", "mcu", "actual", "avg",
             "cnt", "limit", "prio", "verdict", "note"]
    head = ["段号", "任务", "是否配置IRT", "IRT周期", "运动控制占CPU",
            "MC_USER_TASK占比", "实测时间", "每50次平均", "连续超时次数",
            "填的门槛", "优先级", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 运动控制任务机制与超时门槛核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="五层任务、优先级、两个门槛与十条码")
    sub.add_parser("demo", help="输出二十行样本 CSV")

    p_calc = sub.add_parser("calc", help="按官方公式算两个门槛")
    p_calc.add_argument("--irt", help="IRT 周期（ms）")
    p_calc.add_argument("--pct", help="运动控制在 CPU 资源中的占比（%%）")
    p_calc.add_argument("--mcu", help="MC_USER_TASK 在运动控制中的占比（%%）")
    p_calc.add_argument("--actual", type=float, default=None,
                        help="实测扫描时间（ms）")
    p_calc.add_argument("--avg", type=float, default=None,
                        help="每 50 次的平均时间（ms）")
    p_calc.add_argument("--cnt", type=float, default=None,
                        help="连续超时次数")

    p_chk = sub.add_parser("check", help="核对任务表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0
    if a.sub == "calc":
        return _calc(a)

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
