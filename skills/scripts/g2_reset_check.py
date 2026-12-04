#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_reset_check.py — G2 单轴错误复位（MC_Reset）的用法与期待核对（离线只读）。

一句话：`MC_Reset` 只有七个引脚、一页说明，但现场三个期待几乎全错——**以为复位
等于使能**、**以为复位能把错误清干净**、**以为复位能把别人的输出一起清掉**。官方
这一页把三件事都写死了：

> 「该指令通过复位所有内部轴相关错误，从 ErrorStop 状态转换为 Standstill 或
> Disabled - 它不会影响功能块实例的输出。」

> 「注意：即使完成重启，如果错误没能消除，会重新进入error stop 状态。（如网络连
> 接问题，servo/电机连接问题）」

包内只在 `g2-power.md` 里引过一句「要清除 MC_Power 中的错误状态并使轴能够重新进入
使能状态，需要使用 MC_Reset 指令」——**没有一处讲这条指令自己怎么用**：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_power_check.py` | 使能前提、单实例、Enable 电平 | 只用「已做 MC_Reset」当一个列，不讲怎么写 |
| `g2_group_enable_check.py` | 轴组三条管理指令 | 讲的是 `MC_GroupReset`，与单轴复位是两条 |
| `g2_move_cmd_check.py` | 绝对定位与点动 | 只在「ErrorStop 不生效」处提一句要 `MC_Reset` |
| `g2_stop_check.py` | 停止与暂停语义 | 与复位无关 |

改动前 `grep` 确认：`确认故障`、`清除轴的错误状态`、`不会影响功能块实例的输出`、
`无法被其他任何运动控制指令中止或缓冲` 在包里**零命中**；`g2_reset_check` 与
`g2-reset` 也**零命中**。

官方页（西门子下载中心，2026-11-11）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 基本指令-MC_Reset | materialaggregation_5636 | 功能、三个输入端、四个输出端、两句超驰、一条注意 |

这一页给的是六样东西：

1. **它是「确认故障」**：「指令名称：确认故障。功能：清除轴的错误状态。」；
2. **复位之后去哪**：从 `ErrorStop` 转为 `Standstill` 或 `Disabled`，两个都可能；
3. **不碰别人的输出**：「它不会影响功能块实例的输出」；
4. **错误没消除会回来**：「即使完成重启，如果错误没能消除，会重新进入error stop
   状态。（如网络连接问题，servo/电机连接问题）」；
5. **EN 要一直导通、Execute 要沿**：「EN：MC_Reset指令的使能端，需要一直导通。」
   「Execute: MC_Reset指令的启动位，沿触发。」；
6. **它不参与缓冲**：「MC_Reset 指令无法被其他任何运动控制指令中止或缓冲。」
   「新的 MC_Reset 指令不会中止或缓冲任何其他激活的运动控制指令。」

用法
----
    python g2_reset_check.py map
    python g2_reset_check.py states
    python g2_reset_check.py demo
    python g2_reset_check.py check 复位表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、轴状态或指令或轴角色或期望结果
或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 当前轴状态, Error 输出, ErrorID, EN 写法, Execute 写法,
    上一条运动指令还在跑, 用哪条指令, 这条轴是, 复位后期望状态,
    MC_Power 的 Enable, 错误源头消除没有, 复位后没等 Done 就下指令,
    期望结果, 结论, 备注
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
STATES = ("ErrorStop", "Standstill", "Disabled", "Stopping", "不确定")

# official：「从 ErrorStop 状态转换为 Standstill 或 Disabled」
RESET_FROM = "ErrorStop"
RESET_TO = ("Standstill", "Disabled")

CMDS = ("MC_Reset", "MC_GroupReset")

# 认得是管理类指令但不在本工具范围
ROUTED = {
    "MC_Power": "使能前提与单实例归 g2_power_check.py",
    "MC_GroupEnable": "轴组使能归 g2_group_enable_check.py",
    "MC_GroupDisable": "轴组禁用归 g2_group_enable_check.py",
    "MC_Home": "回零与回零状态丢失归 g2_home_check.py",
}

ROLES = ("独立轴", "轴组成员", "不确定")
WANTS = ("Standstill", "Disabled", "不确定")
EN_STYLES = ("常ON", "脉冲", "不确定")
EXEC_STYLES = ("沿", "电平", "不确定")
EXPECTS = ("能重新使能", "复位完就能跑", "顺手清掉 MC_Power 的 Error",
           "错误自动消失", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"RE{i}" for i in range(10))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["RE6"] = "WARN"
SEVERITY["RE8"] = "WARN"
SEVERITY["RE9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "RE0": "认不出与填错（轴状态、指令、轴角色、EN 与 Execute 写法、期望结果、"
           "结论）",
    "RE1": "复位指令用错（独立轴用 MC_GroupReset；轴组成员用 MC_Reset）",
    "RE2": "EN 给了脉冲（官方：需要一直导通）",
    "RE3": "Execute 用电平（官方：沿触发）",
    "RE4": "把复位当使能（复位只清错误，轴回到 Standstill 或 Disabled）",
    "RE5": "错误源头没消除却期望复位成功（会重新进入 error stop）",
    "RE6": "期望 MC_Reset 顺手清掉 MC_Power 的 Error 输出（它不影响实例输出）",
    "RE7": "想用 MC_Reset 中止正在跑的运动（它不中止也不缓冲任何指令）",
    "RE8": "期望复位到 Standstill 但 MC_Power 的 Enable 是 FALSE",
    "RE9": "复位还没 Done 就下运动指令（Busy 期间指令未结束）",
}

BOUNDARY = [
    "只判这一行填的用法与期待自不自洽，不读工程、不连设备、不改组态",
    "官方这一页没给 ErrorID 码表，本包不解释任何具体错误码，只判「填没填」",
    "轴的实际状态、Error 是真是假、复位有没有成功，离线看不到，要在线看 Done 与 "
    "Error",
    "「Standstill 或 Disabled」官方只写了两个状态名，本包按 Enable 推它落到哪个，"
    "这一条是 inferred 不是 official",
    "错误源头（网络、伺服、电机连接）在设备侧，离线判不了，只能按填进来的结果判",
    "轴组层的 MC_GroupReset 只在本工具里做「用错指令」的对照，语义归 "
    "g2_group_enable_check.py",
    "运动指令自己怎么用（状态前提、参数、缓冲）归 g2_move_cmd_check.py 与 "
    "g2_stop_check.py",
    "使能前提、单实例与 Enable 电平归 g2_power_check.py",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "state": ("state", "当前轴状态", "轴状态", "状态"),
    "err": ("err", "Error 输出", "Error", "有没有错误", "Error 位"),
    "errorid": ("errorid", "ErrorID", "错误码", "错误编号", "错误信息"),
    "en": ("en", "EN 写法", "EN", "使能端写法", "EN 怎么给"),
    "exec": ("exec", "Execute 写法", "Execute", "启动位写法", "触发方式"),
    "running": ("running", "上一条运动指令还在跑", "还在跑", "有指令在跑",
                "运动指令在跑"),
    "cmd": ("cmd", "用哪条指令", "指令", "复位指令", "用哪个复位"),
    "role": ("role", "这条轴是", "轴角色", "轴的身份", "独立还是组里"),
    "want": ("want", "复位后期望状态", "期望状态", "复位后到哪"),
    "enable": ("enable", "MC_Power 的 Enable", "Enable", "使能位", "Enable 当前"),
    "source": ("source", "错误源头消除没有", "源头消除", "根因消除没有",
               "原因消除了吗"),
    "early": ("early", "复位后没等 Done 就下指令", "没等 Done", "等没等 Done",
              "提前下指令"),
    "expect": ("expect", "期望结果", "期待", "指望它做什么", "想要的结果"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "ON", "高电平", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "OFF", "低电平", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查")


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ERRORSTOP" in u or "错误停止" in u or "故障" in u:
        return "ErrorStop", None
    if "STANDSTILL" in u or "静止" in u:
        return "Standstill", None
    if "DISABLED" in u or "禁用" in u:
        return "Disabled", None
    if "STOPPING" in u or "停止中" in u:
        return "Stopping", None
    return None, (f"轴状态「{s}」认不出——只认 ErrorStop / Standstill / "
                  "Disabled / Stopping / 不确定")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    for c in CMDS + tuple(ROUTED):
        if u == c.replace("_", "").upper():
            return c, None
    return None, (f"指令「{s}」认不出——只认 MC_Reset / MC_GroupReset")


def parse_role(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "组" in u or "成员" in u:
        return "轴组成员", None
    if "独立" in u or "单轴" in u or "单独的" in u:
        return "独立轴", None
    return None, f"轴角色「{s}」认不出——只认 独立轴 / 轴组成员 / 不确定"


def parse_want(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "STANDSTILL" in u or "静止" in u:
        return "Standstill", None
    if "DISABLED" in u or "禁用" in u:
        return "Disabled", None
    return None, f"期望状态「{s}」认不出——只认 Standstill / Disabled / 不确定"


def parse_en(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "脉冲" in u or "沿" in u or "点一下" in u:
        return "脉冲", None
    if "常ON" in u.upper() or "常on" in u or "一直" in u or "常通" in u \
            or "SM0.0" in u.upper() or "持续" in u or "电平" in u:
        return "常ON", None
    return None, f"EN 写法「{s}」认不出——只认 常ON / 脉冲 / 不确定"


def parse_exec(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "沿" in u or "脉冲" in u or "上升" in u:
        return "沿", None
    if "电平" in u or "常ON" in u.upper() or "一直" in u or "保持" in u:
        return "电平", None
    return None, f"Execute 写法「{s}」认不出——只认 沿 / 电平 / 不确定"


def parse_expect(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "清" in u and "ERROR" in u.upper():
        return "顺手清掉 MC_Power 的 Error", None
    if "重新使能" in u or "能再使能" in u or "恢复使能" in u:
        return "能重新使能", None
    if "跑" in u or "能动" in u or "干活" in u:
        return "复位完就能跑", None
    if "自动消失" in u or "自己消失" in u or "不再出现" in u:
        return "错误自动消失", None
    return None, (f"期望结果「{s}」认不出——只认 能重新使能 / 复位完就能跑 / "
                  "顺手清掉 MC_Power 的 Error / 错误自动消失 / 不确定")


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
    need = ("seg", "state", "cmd", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "state": "当前轴状态", "cmd": "用哪条指令",
              "verdict": "结论"}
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

        state, e_st = parse_state(r.get("state"))
        cmd, e_cmd = parse_cmd(r.get("cmd"))
        role, e_role = parse_role(r.get("role"))
        want, e_want = parse_want(r.get("want"))
        en, e_en = parse_en(r.get("en"))
        execv, e_exec = parse_exec(r.get("exec"))
        expect, e_exp = parse_expect(r.get("expect"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        err = parse_bool(r.get("err"))
        running = parse_bool(r.get("running"))
        enable = parse_bool(r.get("enable"))
        source = parse_bool(r.get("source"))
        early = parse_bool(r.get("early"))

        # ---- RE0 认不出与填错
        errs = [e for e in (e_st, e_cmd, e_role, e_want, e_en, e_exec, e_exp,
                            e_vd) if e]
        if errs:
            _add(findings, "RE0", where, errs[0])
            continue

        # ---- RE1 复位指令用错
        if cmd == "MC_GroupReset" and role == "独立轴":
            _add(findings, "RE1", where,
                 "独立轴却用 MC_GroupReset——官方：「MC_GroupReset 指令用于复位"
                 "处于错误状态的轴组及其所有成员轴」，独立轴没有轴组，这条指令够"
                 "不着它；单轴的错误要用 MC_Reset")
            continue
        if cmd == "MC_Reset" and role == "轴组成员":
            _add(findings, "RE1", where,
                 "轴组成员却单独用 MC_Reset——轴组使能后「轴组内的各单轴仅允许执行 "
                 "MC_Power 指令和探针指令，不再支持其它单轴运动指令」，MC_Reset 下"
                 "不去；成员轴的错误由 MC_GroupReset 一并复位")
            continue

        # ---- RE7 想用复位中止运动
        if cmd == "MC_Reset" and running is True:
            _add(findings, "RE7", where,
                 "还有运动指令在跑就下 MC_Reset，并指望它把轴停下来——官方两句："
                 "「MC_Reset 指令无法被其他任何运动控制指令中止或缓冲」「新的 "
                 "MC_Reset 指令不会中止或缓冲任何其他激活的运动控制指令」；要停先"
                 "走 MC_Stop 或 MC_Halt")
            continue

        # ---- RE2 EN 给脉冲
        if en == "脉冲":
            _add(findings, "RE2", where,
                 "EN 给了脉冲——官方：「EN：MC_Reset指令的使能端，需要一直导通」，"
                 "脉冲只通一个周期，块下一个周期就不跑了，Done 也就不会来")
            continue

        # ---- RE3 Execute 用电平
        if execv == "电平":
            _add(findings, "RE3", where,
                 "Execute 用了电平——官方：「Execute: MC_Reset指令的启动位，沿触"
                 "发」，电平只在上升沿那一次算数，一直保持不会重复触发，也不会因为"
                 "「一直给着」而多复位几次")
            continue

        # ---- RE5 源头没消除却期望成功
        if source is False and expect in ("能重新使能", "错误自动消失"):
            _add(findings, "RE5", where,
                 "错误源头没消除却期望复位后就好了——官方：「即使完成重启，如果错"
                 "误没能消除，会重新进入error stop 状态。（如网络连接问题，servo/"
                 "电机连接问题）」，复位只是把状态带出来，源头不解决还会回去")
            continue

        # ---- RE4 把复位当使能
        if expect == "复位完就能跑":
            _add(findings, "RE4", where,
                 "期望复位完就能跑运动指令——复位只把状态从 ErrorStop 带到 "
                 "Standstill 或 Disabled，官方这一页没有「复位即使能」这回事；要跑"
                 "运动还得 MC_Power 的 Enable 在、Status 为 TRUE")
            continue

        # ---- RE8 期望 Standstill 但 Enable 是 FALSE
        if want == "Standstill" and enable is False:
            _add(findings, "RE8", where,
                 "期望复位后到 Standstill，但 MC_Power 的 Enable 现在是 FALSE——官"
                 "方只写「从 ErrorStop 状态转换为 Standstill 或 Disabled」，Enable "
                 "没给上多半落到 Disabled；要 Standstill 得先把使能给上")
            continue

        # ---- RE6 期望清掉别人的输出
        if expect == "顺手清掉 MC_Power 的 Error":
            _add(findings, "RE6", where,
                 "期望 MC_Reset 顺手把 MC_Power 的 Error 输出也清掉——官方：「它不"
                 "会影响功能块实例的输出」，MC_Power 那个 Error 是它自己算出来的，"
                 "得让它自己重新判一遍")
            continue

        # ---- RE9 没等 Done
        if early is True:
            _add(findings, "RE9", where,
                 "复位还没 Done 就下运动指令——官方对 Busy 只写「指令未结束」，"
                 "复位跨周期，Done 之前轴还没到 Standstill 或 Disabled，这时候下运"
                 "动指令要么被拒要么白下")
            continue

        # ---- 盲区
        if state is None:
            blind.append(f"{where}：没填当前轴状态（判不了该不该复位）")
        elif state == "不确定":
            blind.append(f"{where}：轴状态填了不确定（判不了该不该复位）")
        if err is None:
            blind.append(f"{where}：没填 Error 输出（判不了有没有错要清）")
        if cmd is None:
            blind.append(f"{where}：没填用哪条指令（判不了是单轴复位还是轴组复位）")
        elif cmd in ROUTED:
            blind.append(f"{where}：{cmd} 不在本工具范围——{ROUTED[cmd]}")
        if role is None:
            blind.append(f"{where}：没填这条轴是独立轴还是轴组成员"
                         "（判不了该用哪条复位）")
        elif role == "不确定":
            blind.append(f"{where}：轴角色填了不确定（判不了该用哪条复位）")
        if expect is None:
            blind.append(f"{where}：没填期望结果（判不了这个期待对不对）")
        elif expect == "不确定":
            blind.append(f"{where}：期望结果填了不确定（判不了这个期待对不对）")
        if expect in ("能重新使能", "错误自动消失") and source is None:
            blind.append(f"{where}：没填错误源头消除没有"
                         "（判不了复位后会不会又回到 ErrorStop）")
        if want == "Standstill" and enable is None:
            blind.append(f"{where}：没填 MC_Power 的 Enable 现在是什么"
                         "（判不了复位后会到 Standstill 还是 Disabled）")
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
        out.append("这一张表里的复位用法与期待自洽：指令选对了、EN 一直导通、"
                   "Execute 是沿、没指望它当使能、也没指望它清掉别人的输出。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 单轴错误复位（MC_Reset）的用法与期待")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 基本指令-MC_Reset》 materialaggregation_5636")
    L.append("")
    L.append("一句话定位：")
    L.append("  复位是「确认故障」，不是「使能」也不是「万能清」。")
    L.append("")
    L.append("指令名称：确认故障。")
    L.append("功能：清除轴的错误状态。")
    L.append("「该指令通过复位所有内部轴相关错误，从 ErrorStop 状态转换为 "
             "Standstill 或")
    L.append("Disabled - 它不会影响功能块实例的输出。」")
    L.append("")
    L.append("注意：「即使完成重启，如果错误没能消除，会重新进入error stop 状态。")
    L.append("（如网络连接问题，servo/电机连接问题）」")
    L.append("")
    L.append("输入端：")
    L.append("  EN       使能端，需要一直导通")
    L.append("  Axis     轴名称（右键选变量，或用键盘输入轴名称）")
    L.append("  Execute  启动位，沿触发")
    L.append("")
    L.append("输出端：")
    L.append("  Done     轴已复位，轴状态切换为 Standstill 或 Disabled")
    L.append("  Busy     指令未结束")
    L.append("  Error    指令发生错误")
    L.append("  ErrorID  当 Error=1 时，使用 ErrorID 表示错误信息")
    L.append("")
    L.append("超驰响应（两边都不参与）：")
    L.append("  「MC_Reset 指令无法被其他任何运动控制指令中止或缓冲。」")
    L.append("  「新的 MC_Reset 指令不会中止或缓冲任何其他激活的运动控制指令。」")
    L.append("")
    L.append("与 MC_GroupReset 的差别：")
    L.append("  MC_Reset        单轴，ErrorStop -> Standstill 或 Disabled")
    L.append("  MC_GroupReset   轴组，GroupErrorStop -> GroupStandby，顺带复位成员轴")
    L.append("  组使能后成员轴只许跑 MC_Power 与探针指令，所以 MC_Reset 下不去。")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方这一页没给 ErrorID 码表，本工具不解释任何具体错误码，")
    L.append("只判「填没填」，并提示去查指令帮助或系统手册。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _states_text() -> str:
    L: list[str] = []
    L.append("轴状态（复位只看这几个）")
    L.append("")
    L.append("  ErrorStop   唯一需要复位的状态")
    L.append("  Standstill  复位之后可能到这里（使能还在）")
    L.append("  Disabled    复位之后可能到这里（使能没了）")
    L.append("  Stopping    正在减速停，不是错误，复位对它没意义")
    L.append("")
    L.append("官方原话：「从 ErrorStop 状态转换为 Standstill 或 Disabled」——")
    L.append("两个都写了，落到哪个看 MC_Power 的 Enable 还在不在。")
    L.append("")
    L.append("三条容易混的地方：")
    L.append("  · 复位不是使能：复位只清错误，能不能跑还得看 MC_Power")
    L.append("  · 复位不清别人的输出：它「不会影响功能块实例的输出」")
    L.append("  · 复位不保证成功：源头没消除会重新进入 error stop")
    L.append("")
    L.append("两条指令的差别：")
    L.append("  单轴   MC_Reset      ErrorStop -> Standstill / Disabled")
    L.append("  轴组   MC_GroupReset GroupErrorStop -> GroupStandby，成员轴一并复位")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "state": "ErrorStop", "err": "是", "errorid": "16#2001",
        "en": "常ON", "exec": "沿", "running": "否", "cmd": "MC_Reset",
        "role": "独立轴", "want": "Standstill", "enable": "是", "source": "是",
        "early": "否", "expect": "能重新使能", "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                              # 干净：标准用法
    mk(2, state="Standstill", err="否", errorid="",
       expect="能重新使能")                             # 干净：没错也复位一次
    mk(3, cmd="MC_Reset 一下")                          # RE0 指令认不出
    mk(4, state="停好了")                               # RE0 轴状态认不出
    mk(5, role="半个")                                  # RE0 轴角色认不出
    mk(6, cmd="MC_GroupReset", role="独立轴")           # RE1 独立轴用组复位
    mk(7, role="轴组成员")                              # RE1 组成员用单轴复位
    mk(8, running="是")                                 # RE7 想中止运动
    mk(9, en="脉冲")                                    # RE2 EN 给脉冲
    mk(10, exec="电平")                                 # RE3 Execute 用电平
    mk(11, source="否")                                 # RE5 源头没消除
    mk(12, expect="复位完就能跑")                        # RE4 当使能
    mk(13, enable="否")                                 # RE8 Enable 是 FALSE
    mk(14, expect="顺手清掉 MC_Power 的 Error")          # RE6 清别人输出
    mk(15, early="是")                                  # RE9 没等 Done
    mk(16, source="否", expect="错误自动消失")           # RE5 另一条分支
    mk(17, cmd="MC_Power")                              # 盲区：不在本工具范围
    mk(18, state="")                                    # 盲区：没填轴状态
    mk(19, err="")                                      # 盲区：没填 Error
    mk(20, expect="")                                   # 盲区：没填期望结果
    mk(21, verdict="")                                  # 盲区：没填结论
    mk(22, role="不确定")                                # 盲区：轴角色不确定
    mk(23, want="", enable="")                          # 干净：不留期望状态
    mk(24, cmd="MC_GroupReset", role="轴组成员",
       state="ErrorStop")                               # 干净：组复位对组
    mk(25, source="")                                   # 盲区：没填源头
    return rows


def _demo_csv() -> str:
    order = ["seg", "state", "err", "errorid", "en", "exec", "running", "cmd",
             "role", "want", "enable", "source", "early", "expect", "verdict",
             "note"]
    head = ["段号", "当前轴状态", "Error 输出", "ErrorID", "EN 写法",
            "Execute 写法", "上一条运动指令还在跑", "用哪条指令", "这条轴是",
            "复位后期望状态", "MC_Power 的 Enable", "错误源头消除没有",
            "复位后没等 Done 就下指令", "期望结果", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 单轴错误复位的用法与期待核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="引脚、超驰、与 MC_GroupReset 的差别与十条码")
    sub.add_parser("states", help="轴状态与复位能去哪")
    sub.add_parser("demo", help="输出二十五行样本 CSV")

    p_chk = sub.add_parser("check", help="核对复位表")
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
