#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_actual_infer_check.py — G2 IRT 轴实际值推断核对（离线只读）。

一句话：齿轮与凸轮同步默认用**设定值**当主值，只有「外部编码器作引导轴」这类
场合才用**实际值**。而一旦换成实际值，就同时背上了两个包袱——**延时**与
**抖动**。包内没有任何一处讲过这两个包袱怎么处理：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `g2_sync_check.py` | 主轴与从轴的同步合法性 | 只管指令与偏移，不管主值从哪来 |
| `g2_motion_combo_check.py` | 一根轴能配哪些功能 | 不管主值质量 |
| `g2_task_mech_check.py` | 任务层级与超时门槛 | 不管滤波器 |
| `motion_check.py` | 运动指令的写法与参数 | 只看指令对不对，不看主值质量 |

改动前 `grep` 确认：`实际值推断`、`设定值耦合`、`实际值耦合`、`激活微分`、
`容差范围`、`外推`（这个字在包里只出现过「跨代外推」那个意思）在包里**零命中**。

官方一页（西门子下载中心，2026-11-11）：

  《S7-200 SMART G2 IRT 轴实际值推断》        materialaggregation_5631

这一页给的是三样东西：

1. **两个包袱**：延时（跟随轴不可避免滞后）、抖动（位置微分放大噪声，
   严重时导致设备损坏）；
2. **六个参数**与它们之间**互相失效**的关系——激活微分一选中，速度滤波的
   T1/T2 就无效、容差范围也不起作用；
3. **外推时间的组成**：引导轴相关 = `Ti + TIpo + T1 + T2`，跟随轴相关由系统
   自动算且**参数未开放**。

外加一条红线：**「运行中修改实际值推断中断参数有可能导致设备的损坏！」**

用法
----
    python g2_actual_infer_check.py map
    python g2_actual_infer_check.py calc --t1 0.01 --t2 0 --ti 0.5 --tipo 0.25
    python g2_actual_infer_check.py calc --t1 0.01 --t2 0.01 --ti 0.5 \\
                                        --tipo 0.25 --v 100
    python g2_actual_infer_check.py demo
    python g2_actual_infer_check.py check 推断表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字、
耦合方式或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 耦合方式, 引导轴来源, 位置滤波T1, 位置滤波T2, 速度滤波T1,
    速度滤波T2, 滞后值, 容差范围, 激活微分, 考虑引导轴, 启用外推,
    工艺要求无滞后, 结论, 备注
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
# official：两种耦合方式
COUPLINGS = ("设定值", "实际值")

# official：引导轴可以是插补设定值，也可以是外部编码器
GUIDES = ("插补设定值", "外部编码器", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = ("AV0", "AV1", "AV2", "AV3", "AV4", "AV5", "AV6", "AV7",
               "AV8", "AV9")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["AV3"] = "WARN"
SEVERITY["AV4"] = "WARN"
SEVERITY["AV5"] = "WARN"
SEVERITY["AV6"] = "WARN"
SEVERITY["AV7"] = "WARN"
SEVERITY["AV8"] = "WARN"
SEVERITY["AV9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "AV0": "认不出与填错（耦合方式、引导轴来源、数字、结论）",
    "AV1": "耦合方式与引导轴来源对不上（实际值配插补设定值 / 设定值配外部编码器）",
    "AV2": "工艺要求无滞后（如色标剪切）却没启用外推",
    "AV3": "实际值耦合，但位置滤波与滞后值与容差范围全为 0（抖动没处理）",
    "AV4": "位置滤波 T2 大于 0 而 T1 为 0（官方：先只设 T1，T2 保持 0.0）",
    "AV5": "位置滤波参数不小于速度滤波参数（官方：位置环比速度环小）",
    "AV6": "激活微分选中，但速度滤波 T1/T2 填了非 0（此时无效）",
    "AV7": "激活微分选中，但容差范围填了非 0（此时不起作用）",
    "AV8": "工艺不要求无滞后却启用外推（官方：如非必要尽量不用）",
    "AV9": "设定值耦合，却填了实际值耦合才用得上的参数",
}

BOUNDARY = [
    "只判这一行填的参数组合自不自洽，不读工程、不连设备、不改组态",
    "官方没给任何参数的推荐值（除了「位置环初始可以设 0.01」这个调试起点），"
    "本包不编「多少算合适」",
    "Ti（实际值采集时间）与 TIpo（插补器时间）由系统自动算，本工具只接受用户从"
    "组态页面抄来的数，不推算",
    "跟随轴相关的外推时间由系统自动算且参数未开放，本包不判也不猜",
    "Ti、TIpo、T1、T2 的时间单位官方未写，本包只做加法、不换算",
    "补偿量的量纲取决于速度单位，本包只做乘法、不裁决单位",
    "实际抖动幅度与跟随误差离线看不到，必须从 Trace 曲线读",
    "凸轮参考类型那个「滞后值」是另一件事（g2_sync_check.py 的 SG6），本工具不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "coupling": ("coupling", "耦合方式", "主值来源", "耦合", "用哪个主值"),
    "guide": ("guide", "引导轴来源", "引导轴", "主值来源轴", "引导轴类型"),
    "t1p": ("t1p", "位置滤波T1", "位置过滤器T1", "位置过滤T1",
            "位置滤波器T1", "位置T1", "T1位置"),
    "t2p": ("t2p", "位置滤波T2", "位置过滤器T2", "位置过滤T2",
            "位置滤波器T2", "位置T2", "T2位置"),
    "t1v": ("t1v", "速度滤波T1", "速度过滤器T1", "速度过滤T1",
            "速度滤波器T1", "速度T1", "T1速度"),
    "t2v": ("t2v", "速度滤波T2", "速度过滤器T2", "速度过滤T2",
            "速度滤波器T2", "速度T2", "T2速度"),
    "hyst": ("hyst", "滞后值", "滞后", "滞后功能值"),
    "tol": ("tol", "容差范围", "容差范围宽度", "容差带", "容差"),
    # 官方这一页自己写法不一致：小节标题写「5.激活积分」，正文两处写
    # 「当【激活微分】复选框选择时」。所以两个写法都认，别按错字处理。
    "diff": ("diff", "激活微分", "激活积分", "微分", "积分", "主值速度来源"),
    "gcomp": ("gcomp", "考虑引导轴", "含引导轴", "引导轴补偿"),
    "ext": ("ext", "启用外推", "外推", "实际值外推", "是否外推"),
    "need": ("need", "工艺要求无滞后", "要求无滞后", "需要补偿延时",
             "无滞后要求", "是否要求无滞后"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭", "关")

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
        # 「0.0.1」「0.01~0.02」这类：里面有不止一个数，取第一个等于猜
        return None, f"「{s}」里不止一个数字，认不出填的是哪个"
    return float(m.group(0)), None


def parse_coupling(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if "设定值" in u or "设定" in u:
        return "设定值", None
    if "实际值" in u or "实际" in u:
        return "实际值", None
    return None, (f"耦合方式「{s}」认不出——只认 设定值 / 实际值"
                  "（官方：「优先采用设定值耦合」）")


def parse_guide(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if u in ("不确定", "不知道", "说不清", "待查"):
        return "不确定", None
    if "编码器" in u or "外部" in u:
        return "外部编码器", None
    if "插补" in u or "设定值" in u or "工艺对象" in u:
        return "插补设定值", None
    return None, (f"引导轴来源「{s}」认不出——只认 插补设定值 / 外部编码器 / 不确定"
                  "（官方举的是「使用外部编码器作为引导轴」）")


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


def extrapolate(t1p: float, t2p: float, ti: float, tipo: float,
                guide_on: bool = True) -> dict:
    """按官方公式算引导轴相关的外推时间。"""
    guide_part = ti + tipo + t1p + t2p
    return {
        "guide_part": guide_part,
        "effective": guide_part if guide_on else None,
    }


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
    need = ("seg", "coupling", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "coupling": "耦合方式", "verdict": "结论"}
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


def _pos(v: float | None) -> bool:
    """填了且大于 0。"""
    return v is not None and v > 0


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        cp, e_cp = parse_coupling(r.get("coupling"))
        gd, e_gd = parse_guide(r.get("guide"))
        vd, e_vd = parse_verdict(r.get("verdict"))
        t1p, e1 = parse_num(r.get("t1p"))
        t2p, e2 = parse_num(r.get("t2p"))
        t1v, e3 = parse_num(r.get("t1v"))
        t2v, e4 = parse_num(r.get("t2v"))
        hyst, e5 = parse_num(r.get("hyst"))
        tol, e6 = parse_num(r.get("tol"))
        diff = parse_bool(r.get("diff"))
        gcomp = parse_bool(r.get("gcomp"))
        ext = parse_bool(r.get("ext"))
        need = parse_bool(r.get("need"))

        # ---- AV0 认不出与填错
        errs = [e for e in (e_cp, e_gd, e_vd, e1, e2, e3, e4, e5, e6) if e]
        if errs:
            _add(findings, "AV0", where, errs[0])
            continue

        if cp is None:
            blind.append(f"{where}：没填耦合方式（设定值还是实际值，"
                         "后面所有参数的意义都取决于它）")
            continue

        # ---- AV1 耦合方式与引导轴来源对不上（两个方向）
        if cp == "实际值" and gd == "插补设定值":
            _add(findings, "AV1", where,
                 "耦合方式填「实际值」，引导轴来源却是「插补设定值」——"
                 "两者矛盾。官方：「在大部分齿轮同步或凸轮同步应用的场合通常"
                 "使用引导轴的设定值作为主值耦合」，只有「不可以使用设定值作为"
                 "主值耦合的应用场合（例如使用外部编码器作为引导轴）」才用实际值")
            continue
        if cp == "设定值" and gd == "外部编码器":
            _add(findings, "AV1", where,
                 "耦合方式填「设定值」，引导轴来源却是「外部编码器」——"
                 "外部编码器没有工艺对象插补出来的设定值可耦合。官方把这一类"
                 "单独点了名：「不可以使用设定值作为主值耦合的应用场合"
                 "（例如使用外部编码器作为引导轴），必须使用实际值进行耦合」")
            continue

        # ---- AV2 要求无滞后却没启用外推
        if need is True and ext is False:
            _add(findings, "AV2", where,
                 "工艺要求无滞后（官方举的是「使用飞锯功能按色标进行剪切」），"
                 "却没启用外推——「对于某些不允许滞后的工艺应用场合……"
                 "必须对延时进行补偿」，补偿的办法就是「将外推时间乘以当前滤波后"
                 "的速度得到位置的补偿量」")
            continue

        # ---- AV8 不要求无滞后却启用外推
        if need is False and ext is True:
            _add(findings, "AV8", where,
                 "工艺不要求无滞后，却启用了外推——官方：「如非必要，尽量不使用"
                 "外推功能」「通常，外推会显著恶化已经过滤波的位置信号」")
            continue

        # ---- AV3 实际值耦合但三个抗抖参数全为 0
        if cp == "实际值" and not _pos(t1p) and not _pos(hyst) and not _pos(tol):
            _add(findings, "AV3", where,
                 "实际值耦合，但位置滤波 T1、滞后值、容差范围三个都是 0 或空——"
                 "抖动一点没处理。官方：「由实际位置微分得到实际速度，微分导致"
                 "速度信号噪声的进一步加剧……会导致跟随轴侧设备的振动，"
                 "严重的甚至导致设备损坏」")
            continue

        # ---- AV4 位置滤波 T2 大于 0 而 T1 为 0
        if _pos(t2p) and not _pos(t1p):
            t1_txt = "没填" if t1p is None else "填了 0"
            _add(findings, "AV4", where,
                 f"位置滤波 T2 填了 {_fmt(t2p)}，T1 却{t1_txt}——官方：「开始调试时"
                 "可以只设置 T1，保持 T2 为初始值 0.0，从小往大调试」；"
                 "只有「如仅采用 T1 进行滤波不理想，可以考虑投入 T2，"
                 "调试时可以保持 T1=T2」")
            continue

        # ---- AV5 位置滤波参数不小于速度滤波参数
        if (_pos(t1p) and _pos(t1v) and t1p >= t1v):
            _add(findings, "AV5", where,
                 f"位置滤波 T1 是 {_fmt(t1p)}，速度滤波 T1 是 {_fmt(t1v)}——"
                 "官方：「通常位置环滤波器参数比速度滤波器小，例如初始值可以"
                 "设置为 0.01」")
            continue

        # ---- AV6 激活微分选中，速度滤波却填了非 0
        if diff is True and (_pos(t1v) or _pos(t2v)):
            got = []
            if _pos(t1v):
                got.append(f"T1={_fmt(t1v)}")
            if _pos(t2v):
                got.append(f"T2={_fmt(t2v)}")
            _add(findings, "AV6", where,
                 "激活微分选中，速度滤波却填了 " + "、".join(got) + "——官方："
                 "「当【激活微分】复选框选择时，主值速度 V 来自于外推主值位置微分"
                 "得出的速度值，此时速度滤波参数 T1，T2 无效」")
            continue

        # ---- AV7 激活微分选中，容差范围却填了非 0
        if diff is True and _pos(tol):
            _add(findings, "AV7", where,
                 f"激活微分选中，容差范围却填了 {_fmt(tol)}——官方：「同样的，"
                 "当【激活微分】复选框选择时，主值速度 V 来自于外推主值位置微分"
                 "得出的速度值，此时容差范围不起作用」")
            continue

        # ---- AV9 设定值耦合却填了实际值耦合的参数
        if cp == "设定值":
            filled = []
            for name, v in (("位置滤波 T1", t1p), ("位置滤波 T2", t2p),
                            ("速度滤波 T1", t1v), ("速度滤波 T2", t2v),
                            ("滞后值", hyst), ("容差范围", tol)):
                if _pos(v):
                    filled.append(f"{name}={_fmt(v)}")
            if diff is True:
                filled.append("激活微分")
            if gcomp is True:
                filled.append("考虑引导轴")
            if filled:
                _add(findings, "AV9", where,
                     "耦合方式填「设定值」，却填了实际值耦合才用得上的参数："
                     + "、".join(filled)
                     + "——设定值由工艺对象插补产生，「能够提供平滑的速度和位置"
                     "设定曲线」，这些抗抖与补偿参数在设定值耦合下没有作用对象")
                continue

        # ---- 盲区
        if not _s(r.get("guide")):
            blind.append(f"{where}：没填引导轴来源（判不了这个耦合方式选得对不对）")
        if cp == "实际值" and t1p is None:
            blind.append(f"{where}：实际值耦合却没填位置滤波 T1"
                         "（填 0 是「明确不启用」，留空是「不知道」）")
        if need is None:
            blind.append(f"{where}：没填工艺是否要求无滞后"
                         "（判不了该不该启用外推）")
        if need is not None and ext is None:
            blind.append(f"{where}：没填是否启用外推"
                         "（工艺要求已经有了，就差这一个判不了）")
        if vd is None:
            blind.append(f"{where}：没填结论（判不了这一行要不要往下追）")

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
        out.append("这一张表里的参数组合自洽：耦合方式对得上、"
                   "互相失效的参数没有同时填、该补偿的开了外推。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("G2 IRT 轴实际值推断")
    L.append("")
    L.append("官方来源：西门子下载中心 2026-11-11")
    L.append("  《S7-200 SMART G2 IRT 轴实际值推断》")
    L.append("  materialaggregation_5631")
    L.append("")
    L.append("先选主值：")
    L.append("  设定值耦合（默认优先）")
    L.append("    引导轴的主值取工艺对象插补产生的设定值，")
    L.append("    「能够提供平滑的速度和位置设定曲线」。")
    L.append("  实际值耦合（只在不能取设定值时用）")
    L.append("    典型场合是「使用外部编码器作为引导轴」。")
    L.append("    代价是同时背上两个包袱：")
    L.append("      1. 存在延时——采集反馈经处理再传给跟随轴，跟随轴不可避免滞后；")
    L.append("      2. 实际值抖动——位置微分放大噪声，严重时「导致设备损坏」。")
    L.append("")
    L.append("六个参数（都在【实际值推断】组态页）：")
    L.append("  1. 位置过滤器  T1 / T2，二阶 PT2，越大越强，0 不生效")
    L.append("                 T1+T2 会被系统统计进「引导轴相关的外推时间」")
    L.append("                 调试先只设 T1、T2 保持 0.0，从小往大")
    L.append("                 位置环比速度环小，官方给的初始值是 0.01")
    L.append("                 仅 T1 不理想再投 T2，可保持 T1=T2")
    L.append("  2. 滞后值      作用于滤波后的位置实际值，防位置反向时主值意外反转")
    L.append("                 0 不生效，要靠 Trace 曲线定这个容差区间")
    L.append("  3. 速度过滤器  T1 / T2，二阶 PT2，同位置过滤器")
    L.append("                 实际速度是位置微分来的，没有速度传感器")
    L.append("  4. 容差范围宽度 作用于滤波后的实际速度，设为 H 时只有波动大于 H/2 才更新")
    L.append("                 0 不生效，要靠 Trace 曲线定")
    L.append("  5. 激活微分    选中则主值速度来自「外推主值位置微分」")
    L.append("                 清除则来自「实际位置微分再滤波」")
    L.append("                 官方这一页小节标题写「激活积分」、正文写「激活微分」，")
    L.append("                 同一个复选框，两个写法都认")
    L.append("  6. 考虑引导轴  选中则有效外推时间含引导轴相关部分")
    L.append("                 清除则不含")
    L.append("")
    L.append("两条「互相失效」（最容易白填的地方）：")
    L.append("  · 激活微分选中 -> 速度滤波 T1/T2 无效")
    L.append("  · 激活微分选中 -> 容差范围不起作用")
    L.append("")
    L.append("外推时间（补偿延时的办法）：")
    L.append("  引导轴相关 = Ti + TIpo + T1 + T2")
    L.append("    Ti    实际值采集时间")
    L.append("    TIpo  插补器时间")
    L.append("    T1 T2 位置过滤器参数")
    L.append("  跟随轴相关由系统自动算，「此章节内容参数并未开放，用户无需自行设置」")
    L.append("  有效外推时间 = 引导轴相关 + 跟随轴相关")
    L.append("  补偿量 = 外推时间 × 当前滤波后的速度")
    L.append("")
    L.append("两条基本原则（官方原话）：")
    L.append("  1. 尽可能设置较小的参数值，从较小的数值开始调试；")
    L.append("  2. 如非必要，尽量不使用外推功能——")
    L.append("     「通常，外推会显著恶化已经过滤波的位置信号」。")
    L.append("     飞锯定长剪切可以不用；飞锯色标剪切需要用。")
    L.append("")
    L.append("红线（官方原话）：")
    L.append("  「运行中修改实际值推断中断参数有可能导致设备的损坏！」")
    L.append("  「每次修改的幅度不要太大。」")
    L.append("")
    L.append("与相邻工具的分工：")
    L.append("  · g2_sync_check.py            主轴与从轴同步合法性")
    L.append("                                （含 SG6 凸轮参考类型那个「滞后值」）")
    L.append("  · g2_motion_combo_check.py    一根轴能配哪些功能")
    L.append("  · g2_task_mech_check.py       任务层级与超时门槛")
    L.append("  · 本工具                      主值从哪来、抗抖参数组合自不自洽")
    L.append("")
    L.append("十条码（一行只报第一处）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("官方没给任何参数的推荐值（除了位置环那个 0.01 的调试起点），")
    L.append("所以本工具不判「多少算合适」，只判参数之间自不自洽。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _calc(a) -> int:
    t1p, e1 = parse_num(a.t1)
    t2p, e2 = parse_num(a.t2)
    ti, e3 = parse_num(a.ti)
    tipo, e4 = parse_num(a.tipo)
    v, e5 = parse_num(a.v)
    for e in (e1, e2, e3, e4, e5):
        if e:
            print(e)
            return 3
    if t1p is None or ti is None or tipo is None:
        print("要给 --t1（位置滤波 T1）、--ti（实际值采集时间）、"
              "--tipo（插补器时间）")
        return 3
    if t2p is None:
        t2p = 0.0
    for name, val in (("T1", t1p), ("T2", t2p), ("Ti", ti), ("TIpo", tipo)):
        if val < 0:
            print(f"{name} 是负数（{_fmt(val)}），时间不能为负")
            return 3

    guide_on = not a.no_guide
    res = extrapolate(t1p, t2p, ti, tipo, guide_on)

    L: list[str] = []
    L.append(f"位置滤波 T1 = {_fmt(t1p)}，T2 = {_fmt(t2p)}")
    L.append(f"实际值采集时间 Ti = {_fmt(ti)}，插补器时间 TIpo = {_fmt(tipo)}")
    L.append("")
    L.append("引导轴相关外推时间 = Ti + TIpo + T1 + T2")
    L.append(f"                    = {_fmt(ti)} + {_fmt(tipo)} + {_fmt(t1p)}"
             f" + {_fmt(t2p)}")
    L.append(f"                    = {_fmt(res['guide_part'])}")
    L.append("")
    if guide_on:
        L.append("有效外推时间 = 引导轴相关 + 跟随轴相关")
        L.append("  跟随轴相关由系统自动算，官方写「此章节内容参数并未开放，"
                 "用户无需自行设置」")
        L.append(f"  所以有效外推时间 ≥ {_fmt(res['guide_part'])}，具体值离线算不出")
    else:
        L.append("考虑引导轴没选中 -> 有效外推时间里不含引导轴相关部分")
        L.append("  也就是说上面这个 "
                 f"{_fmt(res['guide_part'])} 不进补偿，只算跟随轴那一部分")
        L.append("  跟随轴相关由系统自动算且参数未开放，离线算不出")
    L.append("")
    if v is not None:
        if guide_on:
            comp = res["guide_part"] * v
            L.append("补偿量 = 外推时间 × 当前滤波后的速度")
            L.append(f"       = {_fmt(res['guide_part'])} × {_fmt(v)}"
                     f" = {_fmt(comp)}")
            L.append("")
            L.append("注意：这个补偿量只用引导轴那一部分算，是下限不是准确值。")
        else:
            L.append("补偿量要乘的是「有效外推时间」，它含跟随轴相关部分，"
                     "离线算不出具体数")
        L.append("")
    else:
        L.append("给了 --v 才能算补偿量（补偿量 = 外推时间 × 当前滤波后的速度）。")
    L.append("")
    L.append("提醒（官方原话）：")
    L.append("  「通常，外推会显著恶化已经过滤波的位置信号」——")
    L.append("  如非必要，尽量不使用外推功能。")
    L.append("  「运行中修改实际值推断中断参数有可能导致设备的损坏！」")
    print("\n".join(L))
    return 0


def _demo_rows() -> list[dict]:
    base = {
        "coupling": "实际值", "guide": "外部编码器", "t1p": "0.01", "t2p": "0",
        "t1v": "0.05", "t2v": "0", "hyst": "0.2", "tol": "0.1",
        "diff": "否", "gcomp": "是", "ext": "是", "need": "是",
        "verdict": "正常", "note": "",
    }
    rows: list[dict] = []

    def mk(seg, **kw):
        r = dict(base)
        r.update(kw)
        r["seg"] = str(seg)
        rows.append(r)

    mk(1)                                                    # 干净
    mk(2, coupling="")                                       # 盲区：缺耦合方式
    mk(3, coupling="混合")                                   # AV0 耦合方式认不出
    mk(4, guide="插补设定值")                                # AV1 实际值却用设定值
    mk(5, need="是", ext="否")                               # AV2 要补偿却没开外推
    mk(6, t1p="0", hyst="0", tol="0")                        # AV3 三个抗抖全 0
    mk(7, t1p="0", t2p="0.02")                               # AV4 T2 有 T1 无
    mk(8, t1p="0.5", t1v="0.05")                             # AV5 位置环比速度环大
    mk(9, diff="是", t1v="0.05")                             # AV6 微分选中还填速度滤波
    mk(10, diff="是", t1v="0", tol="0.3")                    # AV7 微分选中还填容差
    mk(11, need="否", ext="是")                              # AV8 不要求却开外推
    mk(12, coupling="设定值", guide="插补设定值", t1p="0.01",
       t2p="0", t1v="0", t2v="", hyst="", tol="", diff="否",
       gcomp="", ext="", need="否", verdict="正常")           # AV9 设定值却填抗抖
    mk(13, coupling="设定值", guide="插补设定值", t1p="", t2p="",
       t1v="", t2v="", hyst="", tol="", diff="", gcomp="", ext="否",
       need="否", verdict="正常")                             # 干净（设定值不填这些）
    mk(14, guide="", verdict="正常")                          # 盲区：缺引导轴来源
    mk(15, t1p="", hyst="0", tol="0")                        # 盲区：实际值没填 T1
    mk(16, need="")                                          # 盲区：缺工艺要求
    mk(17, verdict="")                                       # 盲区：缺结论
    mk(18, diff="是", t1v="0", t2v="0", tol="0", hyst="0.3",
       t1p="0.02")                                          # 干净（微分选中但两参数都是 0）
    mk(19, need="否", ext="否", verdict="正常")                # 干净（不要求也不开）
    mk(20, t1p="0.01", t2p="0.01", t1v="0.05", verdict="正常")  # 干净（T1=T2）
    mk(21, coupling="设定值", guide="外部编码器", t1p="", t2p="",
       t1v="", t2v="", hyst="", tol="", diff="", gcomp="", ext="否",
       need="否", verdict="正常")                 # AV1 反方向：设定值配外部编码器
    return rows


def _demo_csv() -> str:
    order = ["seg", "coupling", "guide", "t1p", "t2p", "t1v", "t2v", "hyst",
             "tol", "diff", "gcomp", "ext", "need", "verdict", "note"]
    head = ["段号", "耦合方式", "引导轴来源", "位置滤波T1", "位置滤波T2",
            "速度滤波T1", "速度滤波T2", "滞后值", "容差范围", "激活微分",
            "考虑引导轴", "启用外推", "工艺要求无滞后", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in order])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="G2 IRT 轴实际值推断核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两种耦合、六个参数、外推公式与十条码")
    sub.add_parser("demo", help="输出二十行样本 CSV")

    p_calc = sub.add_parser("calc", help="按官方公式算引导轴相关的外推时间")
    p_calc.add_argument("--t1", help="位置滤波 T1")
    p_calc.add_argument("--t2", help="位置滤波 T2（默认 0）")
    p_calc.add_argument("--ti", help="实际值采集时间 Ti")
    p_calc.add_argument("--tipo", help="插补器时间 TIpo")
    p_calc.add_argument("--v", help="当前滤波后的速度（给了才算补偿量）")
    p_calc.add_argument("--no-guide", action="store_true",
                        help="「考虑引导轴」没选中")

    p_chk = sub.add_parser("check", help="核对推断表")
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
