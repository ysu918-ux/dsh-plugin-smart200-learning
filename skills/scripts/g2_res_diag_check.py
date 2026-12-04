#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_res_diag_check.py — G2 运动控制资源不足的诊断路径核对（离线只读）。

一句话：包内已经有两个工具碰过「资源」，但都碰不到「轴全停、CPU 红灯时
第一件事查哪」：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_motion_res_check.py` | 资源**上限**（16 轴 / 8 物理轴 / 凸轮 361 点） | 只算「配得下配不下」，不管「超了会怎样」 |
| `g2_scan_stat_check.py` | 扫描**统计量内部一致**（最小 ≤ 上次 ≤ 最大） | 只查算术，不管「这个现象是不是资源不足」 |
| `motion_check.py` | 错误码**含义** | 那两个非致命错误是文字名，不是码 |
| `scan_check.py` | 主循环**预算与看门狗** | 只看 `SMW22/24/26` 三个毫秒字 |

改动前 `grep` 确认：`Motion 资源不足`、`MC_USER_TASK 运行超时`、
`资源占比`、`等时任务`、`序列化` 在包里**零命中**；`CPU STOP` 只在
`g2_home_check.py` 的保持表里作为「CPU STOP -> RUN」事件出现过一次，
跟「资源不足导致 CPU STOP」是两回事。

官方这一页（西门子下载中心，2026-10-29）：

  《S7-200 SMART G2 运动控制资源不足时的故障排除与优化》
                                              materialaggregation_5681

这一页没有给任何数字——没写资源占比多少算不足、没写同周期几条 MC 指令
算「大量」、没写实际周期超过配置多少算「显著」。它给的是**因果链**与
**诊断顺序**：

  后果：「会导致 CPU STOP，轴停止运动」；
  入口：「在 PLC -> 系统 -> CPU 中，检查是否存在以下非致命错误：
         Motion 资源不足 / MC_USER_TASK 运行超时」；
  真因：「检查 POU 中是否存在多个运动控制（MC）指令在同一扫描周期内
         持续同时触发的情况……系统可能出现运动控制资源不足，从而导致
         PLC 进入 STOP 状态」。

所以这一档的判定全是**证据链自洽性**，不需要任何阈值：

- 你说「是资源不足」，证据在哪？
- 你说「CPU STOP 了」，非致命错误里该有那两条之一；
- 你说「不是资源问题」，那实际周期凭什么不长于配置？
- 你的措施是「加占比」，但同周期大量 MC 指令每周期都在触发，加占比
  只是把阈值推高，官方第 5 条诊断说的真因没动。

用法
----
    python g2_res_diag_check.py map
    python g2_res_diag_check.py steps
    python g2_res_diag_check.py demo
    python g2_res_diag_check.py check 资源诊断表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字、
枚举值认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 现象, CPU 状态, 非致命错误, 扫描速率任务, 实际周期, 配置周期,
    超时次数, 日志关键字, 运动控制占 CPU, MC_USER_TASK 占比, 同周期 MC 指令数,
    每周期持续触发, 结论, 措施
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
# official：后果与诊断入口都取自 materialaggregation_5681
SYMPTOMS = ("轴全停", "变慢", "报超时", "不确定")
CPU_STATES = ("RUN", "STOP")
ERRS = ("Motion 资源不足", "MC_USER_TASK 运行超时", "两个都有", "无", "没看")
TASKS = ("Main", "Motion", "MC_USER_TASK")
LOGS = ("资源不足", "超时", "两个都有", "无", "没看")
VERDICTS = ("是", "不是", "不确定")
ACTIONS = ("加占比", "优化程序", "移出 MC_USER_TASK", "序列化", "拆机", "没定")

ERR_RES = "Motion 资源不足"
ERR_TMO = "MC_USER_TASK 运行超时"

# official：官方原文列出的三类任务，缺一类就判不了是哪一层挤
TASK_MAIN = "Main"
TASK_MOTION = "Motion"
TASK_MCUSER = "MC_USER_TASK"

CHECK_CODES = ("RD0", "RD1", "RD2", "RD3", "RD4", "RD5", "RD6", "RD7",
               "RD8", "RD9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["RD3"] = "WARN"
SEVERITY["RD4"] = "WARN"
SEVERITY["RD6"] = "WARN"
SEVERITY["RD7"] = "WARN"
SEVERITY["RD8"] = "WARN"
SEVERITY["RD9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

BOUNDARY = [
    "只判这一行填的证据链自不自洽，不读工程、不连设备、不改系统块",
    "官方这一页不给任何阈值（没写资源占比多少算不足、没写同周期几条 MC 指令算大量、"
    "没写实际周期超过配置多少算显著），本包不编数字",
    "运动控制任务与 MC_USER_TASK 的实际执行时间离线看不到，"
    "必须从 PLC 信息页或在线监控抄",
    "扫描速率的地址与位宽归 g2_scan_stat_check.py，本工具只比大小、不查地址",
    "资源上限的数字（16 轴、8 物理可动轴、凸轮 361 点、1444 点合计）归 "
    "g2_motion_res_check.py",
    "错误码含义归 motion_check.py，本工具只认那两个非致命错误的文字名",
    "拆机与加硬件属方案设计，本工具只核对措施与证据对不对得上，不判方案好坏",
    "官方写的是「显著长于配置的周期」，本包不量化，只判大于",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "symptom": ("symptom", "现象", "表现", "故障现象", "现场现象"),
    "cpu": ("cpu", "CPU 状态", "CPU状态", "CPU", "控制器状态", "PLC 状态"),
    "err": ("err", "非致命错误", "非致命故障", "错误", "诊断缓冲", "CPU 错误"),
    "scan_task": ("scan_task", "扫描速率任务", "任务", "扫了哪几个任务",
                  "扫描任务", "速率任务"),
    "scan_actual": ("scan_actual", "实际周期", "实际执行时间", "实测周期",
                    "实际扫描时间"),
    "scan_config": ("scan_config", "配置周期", "配置的周期", "设定周期",
                    "组态周期"),
    "timeout": ("timeout", "超时次数", "超时计数", "超时", "超时数"),
    "log_kw": ("log_kw", "日志关键字", "PLC 日志", "日志", "日志关键词"),
    "res_pct_cpu": ("res_pct_cpu", "运动控制占 CPU", "运动控制任务占 CPU",
                    "运动控制占比", "MC 占 CPU"),
    "res_pct_mc": ("res_pct_mc", "MC_USER_TASK 占比",
                   "MC_USER_TASK 占运动控制", "用户任务占比", "MCU 占比"),
    "mc_count": ("mc_count", "同周期 MC 指令数", "MC 指令数", "同周期指令数",
                 "指令条数"),
    "every": ("every", "每周期持续触发", "每周期触发", "持续触发",
              "每个扫描周期都触发"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "是不是资源不足"),
    "action": ("action", "措施", "已采取措施", "处理", "方案", "做法"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "会", "每周期", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "不会", "关")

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


def parse_symptom(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "没看", "说不清", "不清楚"):
        return "不确定", None
    if "全停" in u or "都停" in u or "不动" in u or "停了" in u:
        return "轴全停", None
    if "超时" in u:
        return "报超时", None
    if "变慢" in u or "慢" in u or "周期变长" in u or "变长" in u:
        return "变慢", None
    return None, (f"现象「{s}」认不出——只认 轴全停 / 变慢 / 报超时 / 不确定"
                  "（官方这一页的后果是「会导致 CPU STOP，轴停止运动」）")


def parse_cpu(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in ("RUN", "运行", "运行中"):
        return "RUN", None
    if u in ("STOP", "停止", "停机", "已停机", "STOPPED"):
        return "STOP", None
    if u in ("没看", "不知道", "不确定", "未查"):
        return "没看", None
    return None, f"CPU 状态「{s}」认不出——只认 RUN / STOP / 没看"


def parse_err(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("没看", "不知道", "未查", "不确定"):
        return "没看", None
    if u in ("无", "没有", "没", "空", "全无", "干净", "NONE", "0"):
        return "无", None
    if u in ("两个都有", "都有", "两条都有", "两个", "全部"):
        return "两个都有", None
    has_res = "资源不足" in u
    has_tmo = "超时" in u
    if has_res and has_tmo:
        return "两个都有", None
    if has_res:
        return ERR_RES, None
    if has_tmo:
        return ERR_TMO, None
    return None, (f"非致命错误「{s}」认不出——官方这一页只点了两个名字："
                  f"「Motion 资源不足」「MC_USER_TASK 运行超时」"
                  "（两个都有 / 无 / 没看 也认）")


def parse_log(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("没看", "不知道", "未查", "不确定"):
        return "没看", None
    if u in ("无", "没有", "没", "空", "干净", "NONE", "0"):
        return "无", None
    if u in ("两个都有", "都有", "两条都有", "两个", "全部"):
        return "两个都有", None
    has_res = "资源不足" in u
    has_tmo = "超时" in u
    if has_res and has_tmo:
        return "两个都有", None
    if has_res:
        return "资源不足", None
    if has_tmo:
        return "超时", None
    return None, (f"日志关键字「{s}」认不出——官方原文举的是「超时」「资源不足」"
                  "（两个都有 / 无 / 没看 也认）")


def parse_tasks(text: str | None) -> tuple[set[str] | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("没看", "不知道", "未查", "不确定", "无"):
        return None, None
    if u in ("三个都有", "三个", "全都有", "全部", "三类"):
        return set(TASKS), None
    got: set[str] = set()
    low = u.upper()
    if "MC_USER_TASK" in low or "MCUSERTASK" in low or "MCU" in low:
        got.add(TASK_MCUSER)
    if "MOTION" in low:
        got.add(TASK_MOTION)
    if "MAIN" in low or "主循环" in u or "主扫描" in u or "主程序" in u:
        got.add(TASK_MAIN)
    if not got:
        return None, (f"扫描速率任务「{s}」认不出——官方原文列的是 Main、Motion、"
                      "MC_USER_TASK 三类（写「三个都有」也行）")
    return got, None


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("是", "是资源不足", "资源不足", "是的", "确认", "确认是", "Y"):
        return "是", None
    if u in ("不是", "不是资源不足", "排除", "否", "N"):
        return "不是", None
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    return None, (f"结论「{s}」认不出——只认 是 / 不是 / 不确定")


def parse_action(text: str | None) -> tuple[set[str] | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("没定", "未定", "没做", "还没", "待定", "无"):
        return {"没定"}, None
    got: set[str] = set()
    if "占比" in u or "资源比例" in u or "分配更多" in u or "加时间" in u:
        got.add("加占比")
    if "移出" in u or "挪出" in u or "搬到主" in u:
        got.add("移出 MC_USER_TASK")
    if "优化程序" in u or "精简" in u or "删掉" in u or "减少计算" in u:
        got.add("优化程序")
    if "序列化" in u or "串行" in u or "分批" in u:
        got.add("序列化")
    if "拆" in u or "分机" in u or "多台" in u or "独立控制器" in u:
        got.add("拆机")
    if not got:
        return None, (f"措施「{s}」认不出——官方这一页给的是 加占比 / 优化程序 / "
                      "移出 MC_USER_TASK / 序列化 / 拆机 五类")
    return got, None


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
    need = ("seg", "symptom", "cpu", "err", "verdict", "action")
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

        # ---- 解析
        sym, e_sym = parse_symptom(r.get("symptom"))
        cpu, e_cpu = parse_cpu(r.get("cpu"))
        err, e_err = parse_err(r.get("err"))
        tasks, e_task = parse_tasks(r.get("scan_task"))
        act, e_act = parse_action(r.get("action"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        log, e_log = parse_log(r.get("log_kw"))
        actual, e_a1 = parse_num(r.get("scan_actual"))
        config, e_a2 = parse_num(r.get("scan_config"))
        tmo, e_a3 = parse_num(r.get("timeout"))
        pct_cpu, e_a4 = parse_num(r.get("res_pct_cpu"))
        pct_mc, e_a5 = parse_num(r.get("res_pct_mc"))
        mc_n, e_a6 = parse_num(r.get("mc_count"))
        every = parse_bool(r.get("every"))

        # ---- RD0 认不出与填错
        errs = [e for e in (e_sym, e_cpu, e_err, e_task, e_act, e_vd, e_log,
                            e_a1, e_a2, e_a3, e_a4, e_a5, e_a6) if e]
        if errs:
            _add(findings, "RD0", where, errs[0])
            continue

        # 缺关键列 -> 盲区（先记，后面照常判能判的）
        if not _s(r.get("symptom")):
            blind.append(f"{where}：没填现象（判不了这是不是「轴全停」这一档）")
        if not _s(r.get("cpu")):
            blind.append(f"{where}：没填 CPU 状态（官方第一步就是看 CPU 有没有进 STOP）")
        if not _s(r.get("err")):
            blind.append(f"{where}：没填非致命错误（官方第一条诊断入口）")
        if not _s(r.get("verdict")):
            blind.append(f"{where}：没填结论（判不了证据链要往哪边收）")
        if not _s(r.get("action")):
            blind.append(f"{where}：没填措施（判不了措施与证据对不对得上）")

        err_set: set[str] = set()
        if err == "两个都有":
            err_set = {ERR_RES, ERR_TMO}
        elif err in (ERR_RES, ERR_TMO):
            err_set = {err}

        # ---- RD1 判「是」但三条证据全无
        no_err = err in ("无", "没看", None)
        no_log = log in ("无", "没看", None)
        no_pct = pct_cpu is None and pct_mc is None
        if vd == "是" and no_err and no_log and no_pct:
            _add(findings, "RD1", where,
                 "结论写「是资源不足」，但非致命错误、PLC 日志、资源占比三条证据"
                 "一条都没有——官方这一页给的五条诊断路径一条都没走，"
                 "这个结论是猜的")
            continue

        # ---- RD2 CPU 已 STOP 但非致命错误填「无」
        if cpu == "STOP" and err in ("无", "没看"):
            _add(findings, "RD2", where,
                 "CPU 已经进 STOP，非致命错误却填「"
                 + ("无" if err == "无" else "没看")
                 + "」——官方第一步就是「在 PLC -> 系统 -> CPU 中，检查是否存在"
                 "以下非致命错误：Motion 资源不足 / MC_USER_TASK 运行超时」，"
                 "这一格是空的说明没去看，不是没有")
            continue

        # ---- RD3 有「Motion 资源不足」却没填任一资源占比
        if ERR_RES in err_set and pct_cpu is None and pct_mc is None:
            _add(findings, "RD3", where,
                 "非致命错误里有「Motion 资源不足」，但两个资源占比都没填——"
                 "知道不够、不知道差多少，加多少没有依据。官方：「在系统块 -> "
                 "运动控制中，可以查看到运动控制任务所占用的 CPU 资源比例和 "
                 "MC_USER_TASK 占用运动控制的资源比例」")
            continue

        # ---- RD4 有「MC_USER_TASK 运行超时」却没扫这个任务
        if ERR_TMO in err_set and (tasks is None or TASK_MCUSER not in tasks):
            _add(findings, "RD4", where,
                 "非致命错误里有「MC_USER_TASK 运行超时」，但扫描速率没扫 "
                 "MC_USER_TASK——超时是结果，要看的是那个任务的「实际执行时间"
                 "与配置周期」，只看主循环看不到它")
            continue

        # ---- RD5 有反证却判「不是」
        over = (actual is not None and config is not None and actual > config)
        tmo_over = (tmo is not None and tmo > 0)
        if vd == "不是" and (over or tmo_over):
            why = []
            if over:
                why.append(f"实际周期 {_fmt(actual)} 长于配置周期 {_fmt(config)}")
            if tmo_over:
                why.append(f"超时次数 {_fmt(tmo)} 大于 0")
            _add(findings, "RD5", where,
                 "结论写「不是资源问题」，但" + "、".join(why)
                 + "——官方：「如果实际周期显著长于配置的周期，或者周期波动较大，"
                 "超时次数超限，则表明任务可能无法按时完成，导致资源不足」")
            continue

        # ---- RD6 只填了一个资源占比
        if (pct_cpu is None) != (pct_mc is None):
            got = "运动控制占 CPU" if pct_cpu is not None else "MC_USER_TASK 占比"
            _add(findings, "RD6", where,
                 f"资源占比只填了「{got}」一个——官方给的是两个层级："
                 "运动控制任务占用的 CPU 资源比例、以及 MC_USER_TASK 占用运动控制"
                 "的资源比例。只填一个判不了是 CPU 整体挤还是运动控制内部挤")
            continue

        # ---- RD7 同周期大量 MC 指令 + 每周期触发，措施只有加占比
        if (mc_n is not None and mc_n > 0 and every is True
                and act is not None and act == {"加占比"}):
            _add(findings, "RD7", where,
                 f"同周期填了 {_fmt(mc_n)} 条 MC 指令、且每周期持续触发，"
                 "措施却只有「加占比」——官方第 5 条诊断说的是「如果每个扫描周期"
                 "都会触发大量 MC 指令，则运动控制资源的实际需求可能超过系统"
                 "已分配的资源容量」，加占比只是把阈值推高，真因没动")
            continue

        # ---- RD8 措施写移出 MC_USER_TASK，但没扫这个任务
        if (act is not None and "移出 MC_USER_TASK" in act
                and (tasks is None or TASK_MCUSER not in tasks)):
            _add(findings, "RD8", where,
                 "措施写「把非时间关键的代码移出 MC_USER_TASK」，但扫描速率里"
                 "没有 MC_USER_TASK——不知道这个任务占了多久，就判不了移出多少、"
                 "移出后够不够")
            continue

        # ---- RD9 扫描速率只填了 Main
        if (tasks is not None
                and TASK_MOTION not in tasks and TASK_MCUSER not in tasks):
            _add(findings, "RD9", where,
                 "扫描速率只填了 Main——官方原文要看的是「运动控制任务（Main, "
                 "Motion, MC_USER_TASK）的实际执行时间」三类，只看主循环看不到"
                 "运动任务那一层")
            continue

        # ---- 盲区：判「不是」却没查非致命错误与日志
        # 「无」是查过了没有，算证据；只有「没看」与留空才是没查
        if (vd == "不是" and err in ("没看", None) and log in ("没看", None)):
            blind.append(f"{where}：结论填「不是资源不足」，但既没查非致命错误"
                         "也没看 PLC 日志——排除也要证据")

    return findings, blind


# ---------------------------------------------------------------- 输出
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 127 else 1 for c in text)
    return text + " " * max(0, width - w)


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
        out.append("这一张表里的证据链自洽：结论有证据、措施对得上现象。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 运动控制资源不足 —— 诊断路径核对")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-10-29")
    L.append("  《S7-200 SMART G2 运动控制资源不足时的故障排除与优化》")
    L.append("  materialaggregation_5681")
    L.append("")
    L.append("后果（官方原句）：")
    L.append("  「当系统出现运动控制资源不足的情况时，会导致 CPU STOP，轴停止运动。」")
    L.append("")
    L.append("两类非致命错误（官方原句，在 PLC -> 系统 -> CPU 里看）：")
    L.append(f"  · {ERR_RES}")
    L.append(f"  · {ERR_TMO}")
    L.append("  注意这两个是文字名，不是错误码——所以 motion_check.py 查不到它们。")
    L.append("")
    L.append("三类任务（官方原句「运动控制任务（Main, Motion, MC_USER_TASK）」）：")
    L.append("  · Main          主循环")
    L.append("  · Motion        运动控制任务")
    L.append("  · MC_USER_TASK  用户运动任务")
    L.append("  只看 Main 判不了运动任务那一层挤不挤。")
    L.append("")
    L.append("两个资源占比（官方原句，在系统块 -> 运动控制里看）：")
    L.append("  · 运动控制任务所占用的 CPU 资源比例")
    L.append("  · MC_USER_TASK 占用运动控制的资源比例")
    L.append("  两个层级不同：一个问「运动控制吃了多少 CPU」，")
    L.append("  一个问「用户任务吃了多少运动控制资源」。只填一个判不了是哪一层挤。")
    L.append("")
    L.append("真因（官方第 5 条诊断，最容易被跳过的一条）：")
    L.append("  「检查 POU 中是否存在多个运动控制（MC）指令在同一扫描周期内")
    L.append("   持续同时触发的情况。如果每个扫描周期都会触发大量 MC 指令，")
    L.append("   则运动控制资源的实际需求可能超过系统已分配的资源容量。」")
    L.append("  所以「加占比」不是万能药：真因是每周期触发太多，加占比只是推高阈值。")
    L.append("")
    L.append("与相邻工具的分工：")
    L.append("  · g2_motion_res_check.py   资源上限（16 轴 / 8 物理轴 / 凸轮 361 点）")
    L.append("  · g2_scan_stat_check.py    扫描统计量内部一致（最小 ≤ 上次 ≤ 最大）")
    L.append("  · scan_check.py            主循环预算与看门狗（SMW22/24/26）")
    L.append("  · motion_check.py          错误码含义（这两个不是码）")
    L.append("  · 本工具                   证据链自洽：结论有没有证据、措施对不对得上现象")
    L.append("")
    L.append("十条码（RD0 到 RD9，一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("这一页不给任何阈值——没写资源占比多少算不足、没写同周期几条算多、")
    L.append("没写实际周期超过配置多少算「显著」。所以本工具不编数字，")
    L.append("只判你填的证据之间自不自洽。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


_CODE_DESC = {
    "RD0": "认不出与填错（现象、CPU 状态、非致命错误、任务、措施、结论、数字）",
    "RD1": "结论写「是资源不足」，但三条证据全无（非致命错误、日志、资源占比）",
    "RD2": "CPU 已 STOP，非致命错误却填「无」或「没看」",
    "RD3": "有「Motion 资源不足」却两个资源占比都没填",
    "RD4": "有「MC_USER_TASK 运行超时」却没扫 MC_USER_TASK",
    "RD5": "实际周期长于配置或超时次数大于 0，结论却写「不是资源问题」",
    "RD6": "资源占比只填了一个（官方给的是两个层级）",
    "RD7": "同周期大量 MC 指令且每周期触发，措施只有「加占比」",
    "RD8": "措施写「移出 MC_USER_TASK」，但没扫这个任务",
    "RD9": "扫描速率只填了 Main，没扫 Motion 与 MC_USER_TASK",
}


def _steps_text() -> str:
    L: list[str] = []
    L.append("五条诊断路径（官方原文顺序，一条都别跳）：")
    L.append("")
    L.append("1. CPU 非致命错误")
    L.append("   在哪看：PLC -> 系统 -> CPU")
    L.append("   找什么：Motion 资源不足 / MC_USER_TASK 运行超时")
    L.append("   算数：出现任一 = 这条路径有证据（RD2 抓「CPU STOP 却填无」）")
    L.append("")
    L.append("2. 扫描速率")
    L.append("   在哪看：运动控制任务（Main, Motion, MC_USER_TASK）的实际执行时间")
    L.append("   找什么：实际周期显著长于配置周期 / 周期波动较大 / 超时次数超限")
    L.append("   算数：实际 > 配置 = 这一次没跑完（RD5 抓「有反证却判不是」，")
    L.append("         RD9 抓「只看了 Main」）")
    L.append("")
    L.append("3. PLC 日志")
    L.append("   在哪看：PLC 日志里与程序退出或停止相关的事件")
    L.append("   找什么：出现「超时」「资源不足」等关键字")
    L.append("   算数：有 = 这条路径有证据（RD1 的第三条）")
    L.append("")
    L.append("4. 运动控制资源占比")
    L.append("   在哪看：系统块 -> 运动控制")
    L.append("   找什么：运动控制任务占用的 CPU 资源比例")
    L.append("           MC_USER_TASK 占用运动控制的资源比例")
    L.append("   算数：两个都要有（RD3 抓「有资源不足却没占比」，")
    L.append("         RD6 抓「只填一个」）")
    L.append("")
    L.append("5. POU 里的 MC 指令触发密度")
    L.append("   在哪看：程序里每个扫描周期都在触发的 MC 指令")
    L.append("   找什么：多个 MC 指令在同一扫描周期内持续同时触发")
    L.append("   算数：有 = 真因在这里，不是「资源配少了」（RD7 抓「只加占比」）")
    L.append("")
    L.append("四条措施（官方原文，可以组合，但要对得上现象）：")
    L.append("")
    L.append("A. 增加运动控制任务的资源占比")
    L.append("   在系统块 -> 运动控制里为运动控制任务分配更多的 CPU 时间。")
    L.append("   官方：「这是最直接且通常最有效的解决方案之一。」")
    L.append("   但要先走完第 5 条路径——真因是每周期触发太多时，加占比只是推高阈值。")
    L.append("")
    L.append("B. 优化运动控制程序（官方五条子项）")
    L.append("   · 审查程序代码，移除不必要的计算、逻辑判断或数据处理；")
    L.append("   · 避免在等时任务中执行耗时较长的操作（复杂浮点运算、字符串处理、")
    L.append("     大量数据块的读写）；")
    L.append("   · 将非时间关键的代码移出 MC_USER_TASK，放入主扫描中执行；")
    L.append("   · 尽量使用优化的数据类型和数据访问方式（直接访问 DB，")
    L.append("     而不是复杂的指针或间接寻址）；")
    L.append("   · 避免在等时任务中频繁调用需要大量系统资源的函数块（FB）。")
    L.append("")
    L.append("C. 重新评估系统需求")
    L.append("   · 是否所有轴都必须同时进行高速、高精度运动；")
    L.append("   · 是否可以把某些轴的运动序列化，而不是并行执行；")
    L.append("   · 是否可以简化某些轴的运动轨迹或控制策略。")
    L.append("")
    L.append("D. 分阶段实施")
    L.append("   把大型多轴系统拆成多个独立、轴数量较少的运动控制单元，")
    L.append("   每个单元由独立的 PLC 或运动控制器控制。")
    L.append("   官方明写代价：「这会增加硬件成本和系统复杂性，")
    L.append("   但可以有效分散 CPU 负载。」")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "symptom": "轴全停", "cpu": "STOP", "err": ERR_RES,
        "scan_task": "三个都有", "scan_actual": "4800", "scan_config": "2000",
        "timeout": "12", "log_kw": "资源不足", "res_pct_cpu": "75",
        "res_pct_mc": "60", "mc_count": "3", "every": "否",
        "verdict": "是", "action": "加占比",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                                  # 干净
    mk(2, err="", verdict="", action="")                   # 盲区：缺三格
    mk(3, symptom="卡住了")                                 # RD0 现象认不出
    mk(4, err=ERR_RES, verdict="是", log_kw="无",
       res_pct_cpu="", res_pct_mc="")                      # RD1 证据全无
    mk(5, cpu="STOP", err="无")                            # RD2
    mk(6, err=ERR_RES, res_pct_cpu="", res_pct_mc="")      # RD3
    mk(7, err=ERR_TMO, scan_task="Main")                   # RD4
    mk(8, verdict="不是")                                  # RD5
    mk(9, res_pct_mc="")                                   # RD6
    mk(10, every="是", action="加占比")                     # RD7
    mk(11, scan_task="Main", action="移出 MC_USER_TASK")   # RD8
    mk(12, scan_task="Main", action="优化程序")             # RD9
    mk(13, symptom="变慢", cpu="RUN", err="没看", log_kw="没看",
       res_pct_cpu="", res_pct_mc="", scan_actual="1500", scan_config="2000",
       timeout="0", verdict="不是", action="没定")  # 盲区：判不是没证据
    mk(14, err="两个都有", scan_task="Motion,MC_USER_TASK",
       res_pct_cpu="80", res_pct_mc="40", verdict="是",
       action="优化程序,序列化")                            # 干净
    mk(15, cpu="RUN", err="无", log_kw="无", res_pct_cpu="", res_pct_mc="",
       verdict="是", action="加占比")                       # RD1 三条证据全无
    mk(16, cpu="RUN", timeout="0", verdict="不是", scan_actual="1800",
       scan_config="2000", err="无", log_kw="无")          # 干净（排除有证据）
    mk(17, action="升级 CPU")                               # RD0 措施认不出
    mk(18, err=ERR_TMO, scan_task="三个都有", action="移出 MC_USER_TASK",
       res_pct_cpu="70", res_pct_mc="90", verdict="是")     # 干净
    mk(19, cpu="STOP", err="没看", verdict="是")            # RD2
    mk(20, scan_task="Main,Motion", action="优化程序")      # 干净（RD9 不报，含 Motion）
    return rows


def _demo_csv() -> str:
    order = ["seg", "symptom", "cpu", "err", "scan_task", "scan_actual",
             "scan_config", "timeout", "log_kw", "res_pct_cpu", "res_pct_mc",
             "mc_count", "every", "verdict", "action"]
    head = ["段号", "现象", "CPU 状态", "非致命错误", "扫描速率任务", "实际周期",
            "配置周期", "超时次数", "日志关键字", "运动控制占 CPU",
            "MC_USER_TASK 占比", "同周期 MC 指令数", "每周期持续触发", "结论", "措施"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 运动控制资源不足的诊断路径核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="这一档的全貌与十条码")
    sub.add_parser("steps", help="五条诊断路径与四条措施")
    sub.add_parser("demo", help="输出二十行样本 CSV")

    p_chk = sub.add_parser("check", help="核对资源诊断表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "steps":
        print(_steps_text())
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
