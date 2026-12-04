#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_group_enable_check.py — G2 轴组使能与组态核对（离线只读）。

一句话：单轴那一层有 `MC_Power`，轴组这一层有 `MC_GroupEnable` / `MC_GroupDisable` /
`MC_GroupReset` 三条管理指令，**但它们不是单轴使能的翻版**——使能成功后轴组内的
各单轴「仅允许执行 MC_Power 指令和探针指令」，也就是说**组一旦使能，成员轴就不能
再跑单轴运动指令了**；禁用则相反，解除映射、成员轴回到可以跑单轴指令的状态。
包内没有任何一处讲过这一层：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_group_blend_check.py` | 轴组指令的 BufferMode / TransitionMode | 只管「下发之后怎么接」，不管组建不建得起来 |
| `g2_aux_axis_check.py` | 辅助轴本身的配置 | 只说辅助轴，不说它在轴组里合不合法 |
| `g2_arc_geom_check.py` | 圆弧与直线的几何参数 | 假设组已经在跑，不判前提 |
| `g2_power_check.py` | 单轴 `MC_Power` 的使能前提 | 单轴层，与轴组层是两套状态机 |

改动前 `grep` 确认：`MC_GroupEnable`、`MC_GroupDisable`、`MC_GroupReset` 在包里
**零命中**；`GroupStandby`、`GroupErrorStop` 也**零命中**；`GroupDisabled` 只在
`g2-group-blend.md` 里作为字符串出现过一次，没有状态机。

官方四页（西门子下载中心，2026-10-28）：

| 页 | 编号 | 内容 |
|---|---|---|
| S7-200 SMART G2 运动控制轴组组态 | materialaggregation_5663 | 轴组名规则、最多 2 个轴组、2D/3D、成员轴限制、辅助轴支持范围 |
| …轴组指令 MC_GroupEnable | materialaggregation_5662 | 四个功能性结果、四条前置条件、超驰 |
| …轴组指令 MC_GroupDisable | materialaggregation_5661 | 三个功能性结果、三条前置条件、三种状态下的行为 |
| …轴组指令 MC_GroupReset | materialaggregation_5660 | 只把 GroupErrorStop 转 GroupStandby、五条注意 |

这一页给的是五样东西：

1. **组态四条硬规矩**：轴组名最多 23 个字符且首字符只能是字母或下划线；最多 2 个
   轴组；同一个轴可以在不同轴组里重复使用；成员轴只支持线性轴且单位必须一致，
   而 **PTO 与 IRT 不能配进同一个轴组**；
2. **辅助轴的支持范围**：IRT / 虚轴轴组支持 IRT 或虚轴的辅助轴，**PTO 轴组不支持
   辅助轴**；辅助轴单位可以与成员轴不一致；
3. **使能做四件事**：`GroupDisabled`→`GroupStandby`、**成员轴只许跑 `MC_Power` 与
   探针指令**、建立映射、成员轴切位置模式；
4. **禁用做三件事**：回到 `GroupDisabled`、成员轴恢复可跑单轴指令、解除映射；
5. **复位只做一件事**：`GroupErrorStop`→`GroupStandby`，并自动复位驱动器错误。

用法
----
    python g2_group_enable_check.py map
    python g2_group_enable_check.py states
    python g2_group_enable_check.py demo
    python g2_group_enable_check.py check 轴组表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、成员轴类型或状态或指令或
期望认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 轴组名, 轴组与成员轴已正确组态, 成员轴类型, 辅助轴类型,
    成员轴都是线性轴, 成员轴单位一致, 轴组状态, 成员轴已被别的轴组使能,
    成员轴被其它指令占用, 成员轴被控制面板激活, 要执行的指令, 期望结果,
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
# official：PTO 轴组与 IRT 轴组是两套，不能混
MEMBER_TYPES = ("IRT", "PTO", "虚轴", "混合", "不确定")

# official：IRT / 虚轴轴组支持 IRT 或虚轴辅助轴；PTO 轴组不支持辅助轴
AUX_TYPES = ("无", "IRT", "虚轴", "其他", "不确定")

# official：轴组状态机里出现过的五个状态
GROUP_STATES = ("GroupDisabled", "GroupStandby", "GroupMoving",
                "GroupStopping", "GroupErrorStop", "不确定")

# official：本工具只判这三条管理指令
CMDS = ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset")

# 认得是轴组指令但不在本工具范围（归相邻工具）
ROUTED = {
    "MC_GroupStop": "停止归 g2_group_blend_check.py（它的可缓冲与超驰表在那一页）",
    "MC_MoveLinearAbsolute": "直线插补归 g2_arc_geom_check.py",
    "MC_MoveLinearRelative": "直线插补归 g2_arc_geom_check.py",
    "MC_MoveCircularAbsolute": "圆弧插补归 g2_arc_geom_check.py",
    "MC_MoveCircularRelative": "圆弧插补归 g2_arc_geom_check.py",
}

WANTS = ("GroupStandby", "GroupDisabled", "直接运动", "复位单轴错误", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"GE{i}" for i in range(10))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["GE8"] = "WARN"
SEVERITY["GE9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_NAME_MAX = 23

_CODE_DESC = {
    "GE0": "认不出与填错（成员轴类型、轴组状态、指令、期望结果、结论）",
    "GE1": "轴组名不合规（超过 23 个字符，或首字符不是字母 / 下划线）",
    "GE2": "整表里的轴组超过 2 个（官方：最多 2 个轴组）",
    "GE3": "同一个轴组里混了 PTO 轴与 IRT 轴（官方：不能同时配到同一个轴组）",
    "GE4": "成员轴里有非线性轴，或成员轴单位不一致",
    "GE5": "辅助轴配置不合法（PTO 轴组不支持辅助轴；辅助轴只支持 IRT 或虚轴）",
    "GE6": "前置条件不满足却要执行（没组态 / 已被别的轴组使能 / 被其它指令占用 / "
           "被控制面板激活）",
    "GE7": "在 GroupMoving / GroupStopping / GroupErrorStop 期间执行 "
           "MC_GroupDisable",
    "GE8": "期望 MC_GroupEnable 后成员轴还能跑轴组运动指令以外的事（官方：只许 "
           "MC_Power 与探针）",
    "GE9": "把 MC_GroupReset 当万能复位用（它只把 GroupErrorStop 转 GroupStandby）",
}

BOUNDARY = [
    "只判这一行填的轴组组态与使能前提自不自洽，不读工程、不连设备、不改组态",
    "官方没给这三条指令的 ErrorID 码表，本包不解释具体错误码，只按 Error 与 "
    "ErrorID 的有无判",
    "轴组是否真的建成、成员轴与轴组的映射有没有建立，离线看不到，要在线看状态与诊断",
    "控制面板是否真的激活、成员轴是否真被其它指令占用，只能按填进来的结果判",
    "轴组内各轴的实际位置、坐标变换与插补轨迹离线看不到",
    "2D 与 3D 只是组态选项，官方没说它们与成员轴数怎么对应，本包不据此判",
    "轴组指令的 BufferMode 与 TransitionMode 归 g2_group_blend_check.py",
    "圆弧与直线的几何参数归 g2_arc_geom_check.py，辅助轴本身的配置归 "
    "g2_aux_axis_check.py",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "name": ("name", "轴组名", "组名", "轴组名称", "轴组"),
    "cfg": ("cfg", "轴组与成员轴已正确组态", "已正确组态", "组态完成", "已组态",
            "轴组已组态"),
    "members": ("members", "成员轴类型", "成员轴", "轴类型", "组内轴类型"),
    "aux": ("aux", "辅助轴类型", "辅助轴", "有没有辅助轴", "辅助轴种类"),
    "linear": ("linear", "成员轴都是线性轴", "都是线性轴", "线性轴", "是否线性轴"),
    "unit": ("unit", "成员轴单位一致", "单位一致", "单位是否一致", "单位"),
    "state": ("state", "轴组状态", "状态", "组状态", "当前状态"),
    "other_group": ("other_group", "成员轴已被别的轴组使能", "已被别的轴组使能",
                    "被别的轴组使能", "别的轴组已使能"),
    "occupied": ("occupied", "成员轴被其它指令占用", "被其它指令占用",
                 "其它指令占用", "被占用"),
    "panel": ("panel", "成员轴被控制面板激活", "被控制面板激活", "控制面板激活",
              "控制面板"),
    "cmd": ("cmd", "要执行的指令", "指令", "执行指令", "调用哪条"),
    "want": ("want", "期望结果", "期望", "期望状态", "期望达到什么"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "就绪", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭",
      "没就绪", "关")

# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查")


def parse_members(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    has_irt = "IRT" in u
    has_pto = "PTO" in u or "脉冲" in u
    if has_irt and has_pto:
        return "混合", None
    if has_irt:
        return "IRT", None
    if has_pto:
        return "PTO", None
    if "虚" in u:
        return "虚轴", None
    return None, (f"成员轴类型「{s}」认不出——只认 IRT / PTO / 虚轴 / 混合 / 不确定")


def parse_aux(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").upper()
    if _unknown(u):
        return "不确定", None
    if u in ("无", "没有", "不带", "不用", "不需要", "空"):
        return "无", None
    if "IRT" in u:
        return "IRT", None
    if "虚" in u:
        return "虚轴", None
    # 官方只支持 IRT 或虚轴，其余一律归「其他」，由 GE5 报出来
    return "其他", None


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "ERRORSTOP" in u or "错误停止" in u or "故障停止" in u:
        return "GroupErrorStop", None
    if "STOPPING" in u or "停止中" in u:
        return "GroupStopping", None
    if "MOVING" in u or "运动中" in u:
        return "GroupMoving", None
    if "STANDBY" in u or "待机" in u or "就绪" in u:
        return "GroupStandby", None
    if "DISABLED" in u or "禁用" in u or "未使能" in u:
        return "GroupDisabled", None
    return None, (f"轴组状态「{s}」认不出——只认 GroupDisabled / GroupStandby / "
                  "GroupMoving / GroupStopping / GroupErrorStop / 不确定")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    for c in CMDS + tuple(ROUTED):
        if u == c.replace("_", "").upper():
            return c, None
    return None, (f"指令「{s}」认不出——只认 MC_GroupEnable / MC_GroupDisable / "
                  "MC_GroupReset")


def parse_want(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").replace("_", "").upper()
    if _unknown(u):
        return "不确定", None
    if "复位单轴" in u or ("复位" in u and "单轴" in u):
        return "复位单轴错误", None
    if "直接运动" in u or "直接跑" in u or "直接执行" in u:
        return "直接运动", None
    if "STANDBY" in u or "待机" in u:
        return "GroupStandby", None
    if "DISABLED" in u or "禁用" in u or "未使能" in u:
        return "GroupDisabled", None
    return None, (f"期望结果「{s}」认不出——只认 GroupStandby / GroupDisabled / "
                  "直接运动 / 复位单轴错误 / 不确定")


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


def name_problem(name: str) -> str | None:
    """轴组名合规性（官方 5663）。空名字不在这里判。"""
    if not name:
        return None
    if len(name) > _NAME_MAX:
        return (f"轴组名「{name}」有 {len(name)} 个字符——官方：「轴组名称最多可包含 "
                f"{_NAME_MAX} 个字符」")
    c = name[0]
    if not (c.isascii() and (c.isalpha() or c == "_")):
        return (f"轴组名「{name}」的第一个字符是「{c}」——官方：「第一个字符仅限使用"
                "字母或下划线」")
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
    need = ("seg", "name", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "name": "轴组名", "verdict": "结论"}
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

    # ---- GE2 整表层：轴组最多 2 个
    names: list[str] = []
    for r in rows:
        n = _s(r.get("name"))
        if n and n not in names:
            names.append(n)
    if len(names) > 2:
        _add(findings, "GE2", "整表",
             f"这一张表里出现了 {len(names)} 个轴组（{'、'.join(names[:4])}"
             f"{'…' if len(names) > 4 else ''}）——官方：「可以在运动控制中创建最多 "
             "2 个轴组」")

    for r in rows:
        where = _label(r)

        members, e_mb = parse_members(r.get("members"))
        aux, _ = parse_aux(r.get("aux"))
        state, e_st = parse_state(r.get("state"))
        cmd, e_cmd = parse_cmd(r.get("cmd"))
        want, e_want = parse_want(r.get("want"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        name = _s(r.get("name"))
        cfg = parse_bool(r.get("cfg"))
        linear = parse_bool(r.get("linear"))
        unit = parse_bool(r.get("unit"))
        other_group = parse_bool(r.get("other_group"))
        occupied = parse_bool(r.get("occupied"))
        panel = parse_bool(r.get("panel"))

        # ---- GE0 认不出与填错
        errs = [e for e in (e_mb, e_st, e_cmd, e_want, e_vd) if e]
        if errs:
            _add(findings, "GE0", where, errs[0])
            continue

        # ---- GE1 轴组名
        np = name_problem(name)
        if np:
            _add(findings, "GE1", where, np)
            continue

        # ---- GE3 PTO 与 IRT 混用
        if members == "混合":
            _add(findings, "GE3", where,
                 "同一个轴组里混了 PTO 轴与 IRT 轴——官方：「PTO 轴和 IRT 轴不能"
                 "同时配置到同一个轴组中」，这两套是两套组态，只能分开建组")
            continue

        # ---- GE4 非线性轴 / 单位不一致
        if linear is False:
            _add(findings, "GE4", where,
                 "轴组里有非线性轴——官方：「选择要包含在轴组中的单轴，仅支持线性"
                 "轴」，旋转轴与模数轴都进不去")
            continue
        if unit is False:
            _add(findings, "GE4", where,
                 "成员轴单位不一致——官方：「轴组内的轴单位必须一致」。注意辅助轴是"
                 "例外：「辅助轴单位可以与轴组内的轴单位不一致」")
            continue

        # ---- GE5 辅助轴
        if members == "PTO" and aux in ("IRT", "虚轴"):
            _add(findings, "GE5", where,
                 "PTO 轴组配了辅助轴——官方把支持范围分开写：「IRT /虚轴轴组：辅助轴"
                 "类型支持 IRT 轴或虚轴。PTO 轴组：不支持辅助轴」")
            continue
        if aux == "其他":
            _add(findings, "GE5", where,
                 "辅助轴类型不在支持范围内——官方只列了「IRT 轴或虚轴」两种，别的"
                 "类型不能当辅助轴")
            continue

        # ---- GE6 前置条件
        if cmd is not None:
            miss: list[str] = []
            if cfg is False:
                miss.append("轴组与成员轴没正确完成组态")
            if cmd == "MC_GroupEnable":
                if other_group is True:
                    miss.append("成员轴已被其它轴组使能")
                if occupied is True:
                    miss.append("成员轴被 MC_Power 与探针以外的指令占用")
            if panel is True:
                miss.append("成员轴被控制面板激活")
            if miss:
                _add(findings, "GE6", where,
                     f"要执行 {cmd}，但前置条件不满足：" + "、".join(miss)
                     + "——官方把这几条逐条写进了「正常运行的前置条件」"
                     + ("；注意「被其它指令占用」这一条只挡 MC_GroupEnable，"
                        "不挡 Disable 与 Reset" if cmd != "MC_GroupEnable" else ""))
                continue

        # ---- GE7 Disable 的状态不对
        if cmd == "MC_GroupDisable" and state in ("GroupMoving", "GroupStopping",
                                                  "GroupErrorStop"):
            _add(findings, "GE7", where,
                 f"轴组当前是 {state}，却要执行 MC_GroupDisable——官方前置条件写"
                 "「轴组当前未处于 GroupMoving、GroupStopping 状态或 GroupErrorstop "
                 "减速停期间」；减速停过程中触发它，官方说「MC_GroupDisable 功能块将"
                 "报错，但该错误不影响轴组的减速停执行」，也就是说报错也不停")
            continue

        # ---- GE8 期望使能后直接跑运动指令
        if cmd == "MC_GroupEnable" and want == "直接运动":
            _add(findings, "GE8", where,
                 "期望 MC_GroupEnable 之后成员轴还能跑单轴运动指令——官方写的正好"
                 "相反：「轴组内的各单轴仅允许执行 MC_Power 指令和探针指令，不再支持"
                 "其它单轴运动指令」，而且这条指令「将轴组的状态从 GroupDisabled "
                 "更改为 GroupStandby」，不会产生任何运动")
            continue

        # ---- GE9 把 Reset 当万能复位
        if want == "复位单轴错误":
            _add(findings, "GE9", where,
                 "期望 MC_GroupReset 把单轴错误一起复位——官方：「当轴组尚未建立时，"
                 "调用 MC_GroupReset 指令将不执行任何操作（空执行），且不会复位单轴"
                 "错误」；它只「通过复位所有内部轴组相关错误将状态从 GroupErrorStop "
                 "转换为 GroupStandby」")
            continue
        if cmd == "MC_GroupReset" and state == "GroupDisabled" \
                and want == "GroupStandby":
            _add(findings, "GE9", where,
                 "轴组还没建立（GroupDisabled）就想用 MC_GroupReset 把它带到 "
                 "GroupStandby——官方：「当轴组尚未建立时，调用 MC_GroupReset 指令将"
                 "不执行任何操作（空执行）」，要先用 MC_GroupEnable")
            continue

        # ---- 盲区
        if not name:
            blind.append(f"{where}：没填轴组名（判不了整表轴组数，也判不了名字合规）")
        if cmd is None:
            blind.append(f"{where}：没填要执行的指令（判不了前置条件与状态对不对）")
        elif cmd in ROUTED:
            blind.append(f"{where}：{cmd} 不在本工具范围——{ROUTED[cmd]}")
        if state is None:
            blind.append(f"{where}：没填轴组状态（判不了 Disable 能不能执行、"
                         "Reset 有没有用）")
        elif state == "不确定":
            blind.append(f"{where}：轴组状态填了不确定（判不了 Disable 能不能执行）")
        if want is None:
            blind.append(f"{where}：没填期望结果（判不了这个期望对不对）")
        elif want == "不确定":
            blind.append(f"{where}：期望结果填了不确定（判不了这个期望对不对）")
        if cmd is not None and cmd in CMDS and cfg is None:
            blind.append(f"{where}：没填是否已正确组态（判不了前置条件）")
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
        out.append("这一张表里的轴组组态与使能前提自洽：名字合规、组数不超、成员轴"
                   "同族且线性同单位、前置条件到位、状态与指令对得上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 轴组使能与组态")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-10-28")
    L.append("  《S7-200 SMART G2 运动控制轴组组态》 materialaggregation_5663")
    L.append("  《…轴组指令 MC_GroupEnable》 materialaggregation_5662")
    L.append("  《…轴组指令 MC_GroupDisable》 materialaggregation_5661")
    L.append("  《…轴组指令 MC_GroupReset》 materialaggregation_5660")
    L.append("")
    L.append("一句话定位：")
    L.append("  单轴层有 MC_Power，轴组层有这三条管理指令——它们不是单轴使能的")
    L.append("  翻版：使能之后成员轴就只许跑 MC_Power 与探针指令了。")
    L.append("")
    L.append("组态四条硬规矩（5663）：")
    L.append(f"  · 轴组名最多 {_NAME_MAX} 个字符，第一个字符仅限字母或下划线")
    L.append("  · 可以在运动控制中创建最多 2 个轴组")
    L.append("  · 可在不同轴组中重复使用同一个轴")
    L.append("  · 成员轴仅支持线性轴，且轴组内的轴单位必须一致")
    L.append("  · PTO 轴和 IRT 轴不能同时配置到同一个轴组中")
    L.append("  · PTO 轴和虚轴都可以被选择到轴组中")
    L.append("")
    L.append("辅助轴支持范围（5663）：")
    L.append("  IRT /虚轴轴组：辅助轴类型支持 IRT 轴或虚轴")
    L.append("  PTO 轴组：不支持辅助轴")
    L.append("  辅助轴单位可以与轴组内的轴单位不一致")
    L.append("")
    L.append("MC_GroupEnable 成功后的四个功能性结果（5662）：")
    L.append("  1. 轴组的状态由 GroupDisabled 切换为 GroupStandby")
    L.append("  2. 轴组内的各单轴仅允许执行 MC_Power 指令和探针指令，")
    L.append("     不再支持其它单轴运动指令")
    L.append("  3. 建立轴组成员轴与轴组之间的映射关系")
    L.append("  4. 轴组成员轴切换为位置模式")
    L.append("  这条管理指令不会生成任何运动。")
    L.append("")
    L.append("MC_GroupEnable 的四条前置条件（5662）：")
    L.append("  · 轴组及其包含的各单轴已正确完成组态")
    L.append("  · 轴组中的成员轴未被其它轴组使能")
    L.append("  · 轴组中的成员轴未被 MC_Power 和探针功能以外的其它指令占用")
    L.append("  · 轴组中的成员轴未被控制面板激活")
    L.append("")
    L.append("MC_GroupDisable 成功后的三个功能性结果（5661）：")
    L.append("  1. 轴组的状态切换为 GroupDisabled")
    L.append("  2. 轴组内的各单轴可执行单轴运动指令")
    L.append("  3. 解除轴组成员轴与轴组之间的映射关系")
    L.append("  三种状态下的行为：")
    L.append("    GroupStandby  -> 执行成功")
    L.append("    GroupDisabled -> 空执行")
    L.append("    减速停过程中  -> 功能块报错，但不影响减速停执行")
    L.append("")
    L.append("MC_GroupReset 只做一件事（5660）：")
    L.append("  通过复位所有内部轴组相关错误，把状态从 GroupErrorStop 转换为")
    L.append("  GroupStandby；对检测到驱动器错误的成员轴，自动执行驱动器错误复位。")
    L.append("  它不影响任何其它指令实例的输出。")
    L.append("")
    L.append("十条码（一行只报第一处；GE2 是整表层）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方没给这三条指令的 ErrorID 码表，本工具不解释具体错误码，")
    L.append("只判组态规矩、前置条件与状态对不对得上。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _states_text() -> str:
    L: list[str] = []
    L.append("轴组状态（官方原文里出现过的五个）")
    L.append("")
    L.append("  GroupDisabled   组没建起来。MC_GroupEnable 成功后才离开这里")
    L.append("  GroupStandby    组已使能、成员轴已切位置模式，但没有任何运动")
    L.append("  GroupMoving     组正在执行运动（插补）")
    L.append("  GroupStopping   组正在减速停")
    L.append("  GroupErrorStop  组出错停了；只有 MC_GroupReset 能把它带回 Standby")
    L.append("")
    L.append("三条指令各做什么：")
    L.append("  MC_GroupEnable   GroupDisabled -> GroupStandby")
    L.append("                   成员轴从此只许跑 MC_Power 与探针指令")
    L.append("                   建立映射、成员轴切位置模式、不产生任何运动")
    L.append("  MC_GroupDisable  任意可执行状态 -> GroupDisabled")
    L.append("                   成员轴恢复可跑单轴运动指令、解除映射")
    L.append("                   Moving / Stopping / ErrorStop 减速停期间执行会报错")
    L.append("  MC_GroupReset    GroupErrorStop -> GroupStandby")
    L.append("                   顺带自动复位成员轴的驱动器错误")
    L.append("                   轴组没建立时空执行，也不复位单轴错误")
    L.append("")
    L.append("两条容易混的边界：")
    L.append("  · 使能之后不是「组和单轴都能动」，而是「单轴只剩 MC_Power 与探针」")
    L.append("  · 复位不是万能复位：它只管轴组内部错误，单轴错误要看单轴那条路")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    base = {
        "name": "G1", "cfg": "是", "members": "IRT", "aux": "无",
        "linear": "是", "unit": "是", "state": "GroupDisabled",
        "other_group": "否", "occupied": "否", "panel": "否",
        "cmd": "MC_GroupEnable", "want": "GroupStandby", "verdict": "正常",
        "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                              # 干净：Enable 到位
    mk(2, state="GroupStandby", cmd="MC_GroupDisable",
       want="GroupDisabled")                           # 干净：Disable 到位
    mk(3, name="G2", members="PTO", state="GroupErrorStop",
       cmd="MC_GroupReset", want="GroupStandby")        # 干净：Reset 到位
    mk(4, name="GroupNameTooLong_1234567890")          # GE1 名字超长
    mk(5, name="1号轴组")                               # GE1 首字符不是字母
    mk(6, members="伺服")                               # GE0 成员轴类型认不出
    mk(7, name="G2", members="PTO+IRT")                # GE3 两族混用
    mk(8, name="G3", members="虚轴", linear="否")        # GE4 非线性轴
    mk(9, name="G3", unit="否")                         # GE4 单位不一致
    mk(10, name="G2", members="PTO", aux="IRT")        # GE5 PTO 组配辅助轴
    mk(11, aux="其他")                                  # GE5 辅助轴类型不支持
    mk(12, other_group="是")                            # GE6 已被别的轴组使能
    mk(13, name="G2", occupied="是")                    # GE6 被其它指令占用
    mk(14, name="G3", panel="是", state="GroupStandby",
       cmd="MC_GroupDisable", want="GroupDisabled")    # GE6 控制面板激活
    mk(15, cfg="否")                                    # GE6 没组态
    mk(16, name="G2", occupied="是", state="GroupStandby",
       cmd="MC_GroupDisable", want="GroupDisabled")    # 干净：占用不挡禁用
    mk(17, state="GroupMoving", cmd="MC_GroupDisable",
       want="GroupDisabled")                           # GE7 Moving 下禁用
    mk(18, name="G2", state="GroupStopping", cmd="MC_GroupDisable",
       want="GroupDisabled")                           # GE7 Stopping 下禁用
    mk(19, name="G3", want="直接运动")                   # GE8 期望直接跑运动指令
    mk(20, state="GroupErrorStop", cmd="MC_GroupReset",
       want="复位单轴错误")                             # GE9 当万能复位
    mk(21, name="G2", cmd="MC_GroupReset",
       want="GroupStandby")                            # GE9 Disabled 下靠 Reset
    mk(22, name="")                                     # 盲区：没填轴组名
    mk(23, name="G2", cmd="MC_MoveLinearAbsolute")     # 盲区：不在本工具范围
    mk(24, name="G3", state="")                        # 盲区：没填轴组状态
    mk(25, verdict="")                                  # 盲区：没填结论
    return rows


def _demo_csv() -> str:
    order = ["seg", "name", "cfg", "members", "aux", "linear", "unit", "state",
             "other_group", "occupied", "panel", "cmd", "want", "verdict",
             "note"]
    head = ["段号", "轴组名", "轴组与成员轴已正确组态", "成员轴类型", "辅助轴类型",
            "成员轴都是线性轴", "成员轴单位一致", "轴组状态",
            "成员轴已被别的轴组使能", "成员轴被其它指令占用",
            "成员轴被控制面板激活", "要执行的指令", "期望结果", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 轴组使能与组态核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="组态四条硬规矩、三条指令各做什么与十条码")
    sub.add_parser("states", help="轴组五个状态与三条指令的状态迁移")
    sub.add_parser("demo", help="输出二十五行样本 CSV")

    p_chk = sub.add_parser("check", help="核对轴组表")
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
