#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s7_200_migrate_check.py —— S7-200 到 S7-200 SMART 的脉冲与运动控制移植核对。

离线只读。读一张移植对照表（CSV），逐行判十个「搬过来不报错但不对」的地方。

四个官方页是这一版的全部依据：
  PLS 指令移植   materialaggregation_808
  PWM 移植       materialaggregation_806
  EM253 移植     materialaggregation_810
  MAP 库移植     materialaggregation_809

用法：
  python scripts/s7_200_migrate_check.py map
  python scripts/s7_200_migrate_check.py paths
  python scripts/s7_200_migrate_check.py calc --period 500ms
  python scripts/s7_200_migrate_check.py calc --f0 1000 --f1 5000 --pc 2000
  python scripts/s7_200_migrate_check.py demo
  python scripts/s7_200_migrate_check.py check 移植对照表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有判不了的行 / 3 输入错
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

SRC_EM253 = "EM253"
SRC_MAP = "MAP"
SRC_PLS1 = "PLS单段"
SRC_PLSM = "PLS多段"
SRC_PWM = "PWM"
SRC_UNK = "不确定"
SRCS = (SRC_EM253, SRC_MAP, SRC_PLS1, SRC_PLSM, SRC_PWM, SRC_UNK)
PTO_SRCS = (SRC_PLS1, SRC_PLSM)
GUIDE_SRCS = (SRC_EM253, SRC_MAP)

# SM67.6 在两个平台上极性相反：S7-200 是 0=PTO/1=PWM，SMART 是 0=PWM/1=PTO
MODE_PWM = 0
MODE_PTO = 1
BIT_MODE = 6

CW_MULTI = 0xE0          # 多段 PTO 控制字，官方：16#A0 与 16#A8 都改 16#E0
SINGLE_MAX_HZ = 65535.0  # 单段 PTO 频率上限
HW_MAX_HZ = 100000.0     # SMART 脉冲输出硬件上限
TS_MIN_US = 500.0        # 段持续时间下限，低于它 PTO 管道下溢、操作终止

EUS = ("相对脉冲", "工程单位", "不确定")

CHECK_CODES = tuple(f"PM{i}" for i in range(10))
# 这一版没有「建议值」性质的条款，十条全是官方「必须」，所以全 ERROR
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PM0": "来源认不出（不是 EM253 / MAP / PLS单段 / PLS多段 / PWM 之一）",
    "PM1": "控制字 bit6 与来源模式不符（SMART 里 PTO 要 1、PWM 要 0）",
    "PM2": "单段 PTO 填的是周期不是频率（SMW68 在 SMART 的 PTO 里是频率）",
    "PM9": "频率超过 100 kHz（SMART 硬件上限，EM253 时代可到 200 kHz）",
    "PM3": "单段频率超过 65,535 Hz 却仍在用单段",
    "PM4": "多段控制字不是 16#E0",
    "PM5": "段持续时间 Ts 小于 500 μs（PTO 管道下溢、操作终止）",
    "PM6": "移植后指令仍带 POSx_ 或 Q0_X_ 前缀",
    "PM7": "写成 AXISx_CLR（官方表里 POSx_CLR 无对应指令）",
    "PM8": "MAP 相对定位的方向参数被直接当 Pos 填（方向翻转）",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不读工程、不连设备、不改向导、不改伺服参数",
    "向导里的限位、加减速、回零方向、测量系统只在表里填了才判，没填报判不了，不去猜",
    "伺服接线的极性（漏型变源型、差分没了）要在现场改，改没改不判",
    "多段包络在 V 区里落在哪个地址、占几个字节，不判；只比起频、终频、段脉冲三个数",
    "PTO 管道下溢位 SM66.6 / SM76.6 / SM566.6 有没有真的置 1，要在线看，不判",
    "轴实际走的距离、方向、定位精度，要在设备上量，不判",
    "S7-200 的 PTO 向导（不是 PLS 指令）搬过来归官方 PTO向导移植 那一页，本工具不覆盖",
    "各固件版本在这条路上有没有差异，官方四页没有分代说明，不跨代外推",
    "HSC 模式 12 的替代接线（输出接哪个输入、用哪个 HSC 模式）不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "轴或通道", "轴", "通道", "对象", "轴名", "通道名"),
    "src": ("src", "来源", "来源库", "原库", "移植来源", "S7-200 用什么"),
    "ins": ("ins", "移植后指令", "指令", "新指令", "移植后"),
    "cw": ("cw", "控制字", "控制字节", "SMB67", "SM67"),
    "rate": ("rate", "周期或频率", "周期", "频率", "SMW68"),
    "segs": ("segs", "段数", "包络段数", "段"),
    "f0": ("f0", "段起频", "起始频率", "起频"),
    "f1": ("f1", "段终频", "结束频率", "终频"),
    "pc": ("pc", "段脉冲", "段内脉冲", "每段脉冲"),
    "dir": ("dir", "方向", "Direction", "方向参数"),
    "pos": ("pos", "目标位置", "位置", "Pos"),
    "eu": ("eu", "测量系统", "单位制", "测量单位"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper()


def _fmt(v: float) -> str:
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return f"{v:.6g}"


def _hex(v: int) -> str:
    return f"16#{v:02X}"


def _dur(us: float) -> str:
    """时长按量级选单位：1000 us 以上同时给 ms。"""
    if us >= 1000.0:
        return f"{_fmt(us / 1000.0)} ms（{_fmt(us)} us）"
    return f"{_fmt(us)} us"


# ---------------------------------------------------------------- 解析
def parse_src(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, ("来源为空，判不出原来那一类是 EM253 / MAP / PLS单段 / "
                      "PLS多段 / PWM 里的哪一种")
    if t in ("不确定", "未知", "不知道", "?", "？"):
        return SRC_UNK, None
    # 长型号与带「库」的先判，避免被后面的短词吃掉
    if "EM253" in t or t.startswith("EM"):
        return SRC_EM253, None
    if t.startswith("MAP") or "MAPSERV" in t or "MAP库" in t:
        return SRC_MAP, None
    if "PWM" in t:
        return SRC_PWM, None
    # 单段/多段必须先于裸 PLS：两者都含 PLS，而「多段」里没有「单段」
    if "多段" in t or "包络" in t:
        return SRC_PLSM, None
    if "单段" in t:
        return SRC_PLS1, None
    return None, (f"「{raw}」认不出是 EM253 / MAP / PLS单段 / PLS多段 / PWM "
                  f"里的哪一类")


def parse_cw(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    if not raw:
        return None, "控制字为空"
    t = _up(raw).replace(" ", "")
    hexed = False
    for p in ("16#", "0X", "16H"):
        if t.startswith(p):
            t = t[len(p):]
            hexed = True
            break
    if not re.fullmatch(r"[0-9A-F]{1,4}", t):
        return None, f"控制字「{raw}」不是 8 位以内的十六进制或十进制数"
    try:
        if hexed or re.search(r"[A-F]", t):
            v = int(t, 16)
        else:
            v = int(t, 10)
    except ValueError:
        return None, f"控制字「{raw}」读不出数值"
    if not 0 <= v <= 255:
        return None, f"控制字「{raw}」超出 8 位（0~255）"
    return v, None


_RATE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)(KHZ|HZ|MS|US|S)?$")


def parse_rate(text: str | None) -> tuple[dict | None, str | None]:
    """周期或频率，必须带单位。

    单位顺序 KHZ / HZ / MS / US / S：MS 与 US 都含 S，所以短单位放最后，
    否则「500ms」会被当成 500 秒。
    """
    raw = _s(text)
    if not raw:
        return None, "周期或频率为空"
    # 单位归一必须在转大写之前：μ 的 upper() 是希腊大写 Μ，不是 ASCII M
    t = raw.replace(" ", "").replace("μ", "u").replace("µ", "u")
    t = t.replace("赫兹", "hz").replace("毫秒", "ms").replace("微秒", "us")
    t = t.upper()
    m = _RATE_RE.match(t)
    if not m:
        return None, (f"「{raw}」不是「数值 + 单位」的写法"
                      f"（单位可写 Hz / kHz / ms / us / s）")
    v = float(m.group(1))
    unit = m.group(2)
    if not unit:
        return None, f"「{raw}」没写单位，判不出填的是周期还是频率"
    if v <= 0:
        return None, f"「{raw}」的数值必须大于 0"
    if unit == "KHZ":
        hz = v * 1000.0
        per_us = 1e6 / hz
    elif unit == "HZ":
        hz = v
        per_us = 1e6 / v
    elif unit == "MS":
        per_us = v * 1000.0
        hz = 1e6 / per_us
    elif unit == "US":
        per_us = v
        hz = 1e6 / v
    else:  # S
        per_us = v * 1e6
        hz = 1e6 / per_us
    return {"value": v, "unit": unit, "hz": hz, "per_us": per_us}, None


def parse_num(text: str | None, label: str,
              allow_neg: bool = False) -> tuple[float | None, str | None]:
    """纯数值，不做任何单位换算。"""
    raw = _s(text)
    if not raw:
        return None, f"{label}为空"
    t = raw.replace(",", "").replace("，", "").strip()
    pat = r"^[+-]?[0-9]+(?:\.[0-9]+)?$" if allow_neg else r"^[0-9]+(?:\.[0-9]+)?$"
    if not re.fullmatch(pat, t):
        return None, f"{label}「{raw}」不是纯数值"
    return float(t), None


def parse_dir(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    if not raw:
        return None, "方向为空"
    t = _up(raw).replace(" ", "")
    # 带否定的整词先判，再判裸数字
    if "反向" in t or "负向" in t:
        return 0, None
    if "正向" in t or "正转" in t:
        return 1, None
    if t in ("0", "0.0"):
        return 0, None
    if t in ("1", "1.0"):
        return 1, None
    return None, f"方向「{raw}」认不出（写 0 或 反向，1 或 正向）"


def parse_eu(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    if not raw:
        return None, "测量系统为空"
    t = _up(raw).replace(" ", "")
    if t in ("不确定", "未知", "不知道", "?", "？"):
        return "不确定", None
    if t.startswith("不") or t.startswith("非"):
        return None, f"测量系统「{raw}」带否定，认不出选的是哪一种"
    if "相对" in t or "脉冲" in t:
        return "相对脉冲", None
    if "工程" in t or "EU" in t:
        return "工程单位", None
    return None, f"测量系统「{raw}」认不出（相对脉冲 / 工程单位）"


def _ins_key(text: str | None) -> str:
    """指令名归一：大写、去空格、去掉括号里的模式说明。"""
    t = _up(text).replace(" ", "")
    for sep in ("（", "("):
        i = t.find(sep)
        if i > 0:
            t = t[:i]
    return t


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
    need = ("obj", "src")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "轴或通道", "src": "来源"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_obj"] = _s(r.get("obj")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    obj = r.get("_obj") or r.get("obj") or "?"
    return f"第 {r['_row']} 行（{obj}）"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _src_disp(src: str) -> str:
    return {SRC_PLS1: "PLS 单段 PTO", SRC_PLSM: "PLS 多段 PTO",
            SRC_PWM: "PWM", SRC_EM253: "EM253", SRC_MAP: "MAP 库"}.get(src, src)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)
        src, src_err = parse_src(r.get("src"))
        if src is None:
            _add(findings, "PM0", where, src_err or "来源认不出")
            continue
        if src == SRC_UNK:
            blind.append(f"{where}：来源填的是「不确定」，判不出原来那一类是 "
                         f"PLS 还是 EM253/MAP，模式位、周期与指令都没法对")
            continue

        cw, cw_err = parse_cw(r.get("cw"))
        rate, rate_err = parse_rate(r.get("rate"))
        segs_raw = _s(r.get("segs"))
        segs, segs_err = parse_num(segs_raw, "段数") if segs_raw else (None, None)
        ins_key = _ins_key(r.get("ins"))

        # ---- PM1 控制字 bit6 的极性与来源不符
        if src in PTO_SRCS or src == SRC_PWM:
            if cw is None:
                blind.append(f"{where}：{cw_err}，判不出 bit6 有没有按 "
                             f"{_src_disp(src)} 改过来")
            else:
                bit = (cw >> BIT_MODE) & 1
                want = MODE_PTO if src in PTO_SRCS else MODE_PWM
                if bit != want:
                    if src in PTO_SRCS:
                        msg = (f"控制字 {_hex(cw)} 的 bit6 是 0，而 SMART 里 0 是 PWM。"
                               f"来源是 {_src_disp(src)}，搬过来会发成连续方波而不是脉冲串，"
                               f"现象是「一直转、不停」。SMART 的 PTO 要 bit6=1")
                    else:
                        msg = (f"控制字 {_hex(cw)} 的 bit6 是 1，而 SMART 里 1 是 PTO。"
                               f"来源是 PWM，搬过来会只发设定脉冲数就停，"
                               f"现象是「调功/调压只动一下」。SMART 的 PWM 要 bit6=0")
                    _add(findings, "PM1", where, msg)

        # ---- PM2 单段 PTO 把周期当频率填
        single = segs is None or segs <= 1
        if src in PTO_SRCS and single:
            if rate is None:
                if rate_err:
                    blind.append(f"{where}：{rate_err}")
            elif rate["unit"] in ("MS", "US", "S"):
                _add(findings, "PM2", where,
                     f"SMW68 在 SMART 的 PTO 里是频率不是周期，"
                     f"{_s(r.get('rate'))} 应填 {_fmt(rate['hz'])} Hz。"
                     f"照抄周期值不报错、不报警，只是轴的速度完全不对")

        # ---- PM9 超过硬件上限（比单段上限更根本，压住 PM3）
        over_hw = False
        if rate is not None and rate["hz"] > HW_MAX_HZ:
            over_hw = True
            _add(findings, "PM9", where,
                 f"{_fmt(rate['hz'])} Hz 超过 SMART 的 100 kHz 脉冲输出上限"
                 f"（EM253 时代可到 200 kHz）。这不是改多段能救的，"
                 f"要先降频或换输出方式")

        # ---- PM3 单段频率超过 65,535
        if single and rate is not None and not over_hw and rate["hz"] > SINGLE_MAX_HZ:
            _add(findings, "PM3", where,
                 f"单段 PTO 的频率上限是 65,535 Hz，这一行是 {_fmt(rate['hz'])} Hz。"
                 f"官方：如果需要更高的频率（最高为 100,000 Hz），必须使用多段管道化")

        # ---- PM4 / PM5 多段
        if segs is not None and segs >= 2:
            if cw is None:
                blind.append(f"{where}：{cw_err}，判不出多段有没有改成 16#E0")
            elif cw != CW_MULTI:
                _add(findings, "PM4", where,
                     f"多段控制字是 {_hex(cw)}，官方：无论 S7-200 里是 16#A0（1μs）"
                     f"还是 16#A8（1ms），SMART 里都要改成 16#E0")

            f0, e0 = parse_num(r.get("f0"), "段起频")
            f1, e1 = parse_num(r.get("f1"), "段终频")
            pc, e2 = parse_num(r.get("pc"), "段脉冲")
            if f0 is None or f1 is None or pc is None:
                bad = e0 or e1 or e2 or "段参数缺失"
                blind.append(f"{where}：{bad}，算不出段持续时间 Ts")
            else:
                fmin = min(f0, f1)
                df = abs(f1 - f0)
                denom = fmin + df / 2.0
                if denom <= 0:
                    _add(findings, "PM5", where,
                         "段频率是 0，Ts 算不出来；多段包络的起频与终频都必须大于 0")
                else:
                    ts_us = (pc / denom) * 1e6
                    if ts_us < TS_MIN_US:
                        _add(findings, "PM5", where,
                             f"段持续时间 Ts = {pc:g} / ({_fmt(fmin)} + "
                             f"{_fmt(df / 2)}) = {_dur(ts_us)}，小于 500 us。"
                             f"官方：CPU 没有足够的时间来计算 PTO 段值，"
                             f"PTO 管道下溢位置 1、PTO 操作终止")

        # ---- PM6 指令名前缀残留
        if re.match(r"^(POS\d+_|POSX_|Q0_\d+_|Q0_X_)", ins_key):
            _add(findings, "PM6", where,
                 f"移植后指令还是 {_s(r.get('ins'))}，带的是原平台前缀。"
                 f"EM253 的 POSx_ 要换成 AXISx_，MAP 库的 Q0_X_ 要换成向导指令，"
                 f"否则编不过")

        # ---- PM7 AXISx_CLR 不存在
        if re.match(r"^AXIS[0-9X]*_CLR$", ins_key):
            _add(findings, "PM7", where,
                 f"官方表里 POSx_CLR 没有对应指令，写的是「无相关指令，使用 Q 点编程 "
                 f"50ms 脉冲实现」。SMART 没有 {_s(r.get('ins'))} 这条指令")

        # ---- PM8 MAP 相对定位的方向语义翻转
        if src == SRC_MAP and ins_key.startswith("AXIS") and "GOTO" in ins_key:
            d, derr = parse_dir(r.get("dir"))
            p, perr = parse_num(r.get("pos"), "目标位置", allow_neg=True)
            if d is None or p is None:
                bad = derr or perr or "方向或位置缺失"
                blind.append(f"{where}：{bad}，判不出 Direction 有没有被直接当 Pos 填")
            elif p == 0:
                blind.append(f"{where}：目标位置填的是 0，没有符号，"
                             f"判不出方向有没有翻转")
            elif (d == 1 and p < 0) or (d == 0 and p > 0):
                _add(findings, "PM8", where,
                     f"Direction 是 {d}（{'正向' if d == 1 else '反向'}），"
                     f"而 AXISx_GOTO 的 Pos 填了 {_fmt(p)}。"
                     f"官方：Direction 0=反向、1=正向；Pos 正数为正向、负数为反向。"
                     f"把方向值直接当位置填，轴会往反方向走")

        # ---- 向导类来源的测量系统
        if src in GUIDE_SRCS:
            eu, eu_err = parse_eu(r.get("eu"))
            if eu is None or eu == "不确定":
                blind.append(f"{where}：{eu_err or '测量系统填的是不确定'}，"
                             f"MAP 的 Scale_EU_Pulse 与 EM253 的当量都要在向导里定，"
                             f"离线判不了")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但有判不了的行 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这条链是通的：模式位按 SMART 的极性翻过来了、单段填的是频率不是周期、"
                   "多段控制字是 16#E0 且每段 Ts 够长、指令前缀都换掉了、"
                   "MAP 的相对定位把方向换成了位置符号、测量系统也交代了。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("S7-200 到 S7-200 SMART 的脉冲与运动控制移植：十条码与判定先后")
    L.append("")
    L.append("依据四个官方页：PLS 指令移植 808 / PWM 移植 806 / "
             "EM253 移植 810 / MAP 库移植 809")
    L.append("")
    L.append("一、SM67.6 同一位、相反含义")
    L.append("  S7-200 ：0 = PTO，1 = PWM")
    L.append("  SMART  ：0 = PWM，1 = PTO")
    L.append("  照抄的后果：原来发脉冲串的变成连续方波（一直转不停）；")
    L.append("              原来发 PWM 的变成只发设定脉冲数就停（动一下就没）")
    L.append("")
    L.append("二、Q0.0 的 SM 位对照（PTO 侧）")
    L.append("  位       S7-200                    SMART")
    L.append("  SM67.0   PTO 更新周期              PTO 更新频率")
    L.append("  SM67.1   未使用                    未使用")
    L.append("  SM67.2   PTO 更新脉冲计数值        PTO 更新脉冲计数值")
    L.append("  SM67.3   PTO 时间基准 0=1us/1=1ms  未使用")
    L.append("  SM67.4   未使用                    未使用")
    L.append("  SM67.5   PTO 操作 0=单段/1=多段    PTO 操作 0=单段/1=多段")
    L.append("  SM67.6   0=PTO 1=PWM               0=PWM 1=PTO")
    L.append("  SM67.7   PTO 启用 0=禁止/1=启用    PTO 启用 0=禁止/1=启用")
    L.append("  SMW68    PTO 周期                  PTO 频率")
    L.append("")
    L.append("三、Q0.0 的 SM 位对照（PWM 侧）")
    L.append("  SM67.3   PWM 时间基准 0=1us/1=1ms  PWM 时间基准（保留）")
    L.append("  SM67.4   PWM 更新 0=异步/1=同步    未使用")
    L.append("  SM67.6   0=PTO 1=PWM               0=PWM 1=PTO")
    L.append("  SMW68    PWM 周期                 PWM 周期（没变，不要换算成频率）")
    L.append("")
    L.append("四、官方换算例")
    L.append("  S7-200：SMB67=16#8D，SMW68=500ms")
    L.append("  SMART ：SMB67=16#C5，SMW68=2Hz")
    L.append("  变的两位：bit6 从 0 到 1（PTO 极性翻），bit3 从 1 到 0（时基不用）")
    L.append("")
    L.append("五、多段包络")
    L.append("  控制字：S7-200 的 16#A0（1us）与 16#A8（1ms）在 SMART 里都改 16#E0")
    L.append("  包络表：S7-200 存周期增量，SMART 存起频、终频、段脉冲数——要重写")
    L.append("  换算：CTFinal = CTInitial + dCT * PC；FInitial = 1/CTInitial；")
    L.append("        FFinal = 1/CTFinal")
    L.append("  Ts   ：Ts = PC / (Fmin + |dF|/2)；As = dF / Ts")
    L.append("  硬下限：Ts < 500us 时 CPU 来不及算段值，PTO 管道下溢位（SM66.6 /")
    L.append("          SM76.6 / SM566.6）置 1，PTO 操作终止")
    L.append("")
    L.append("六、EM253 十一条指令对照")
    L.append("  POSx_CTRL  -> AXISx_CTRL      POSx_LDPOS -> AXISx_LDPOS")
    L.append("  POSx_MAN   -> AXISx_MAN       POSx_SRATE -> AXISx_SRATE")
    L.append("  POSx_GOTO  -> AXISx_GOTO      POSx_DIS   -> AXISx_DIS")
    L.append("  POSx_RUN   -> AXISx_RUN       POSx_CFG   -> AXISx_CFG")
    L.append("  POSx_RSEEK -> AXISx_RSEEK     POSx_CLR   -> 无相关指令，")
    L.append("                                             用 Q 点编程 50ms 脉冲实现")
    L.append("  POSx_LDOFF -> AXISx_LDOFF")
    L.append("  硬件三处差异：电压 5V/12V/24V/差分 -> 24V；")
    L.append("                频率 200kHz -> 100kHz；")
    L.append("                输出 漏型+差分 -> 源型")
    L.append("")
    L.append("七、MAP 库六条指令对照")
    L.append("  Q0_X_CTRL         -> AXISx_CTRL")
    L.append("  Q0_X_MoveVelocity -> AXISx_MAN（运动中改速度）；")
    L.append("                       AXISx_MAN 或 AXISx_GOTO（不改速度，模式2正/3反）")
    L.append("  Q0_X_MoveAbsolute -> AXISx_GOTO（模式 0）")
    L.append("  Q0_X_MoveRelative -> AXISx_GOTO（模式 1）")
    L.append("  Q0_X_Home         -> AXISx_RSEEK")
    L.append("  Q0_X_LoadPos      -> AXISx_LDPOS")
    L.append("  Scale_EU_Pulse    -> 向导里选工程单位")
    L.append("  方向语义：Direction 0=反向、1=正向；Pos 正数为正向、负数为反向。")
    L.append("            把 Direction 的值直接填进 Pos，轴会往反方向走，且不报错")
    L.append("  回零：Start_Dir / Final_Dir / Homing_Slow_Spd / Homing_Fast_Spd 与")
    L.append("        Position（变参考点偏移量）、搜索顺序 1 都要搬进向导")
    L.append("")
    L.append("八、HSC 模式 12")
    L.append("  SMART 没有 S7-200 的模式 12（用 HSC 数 PTO 自己发了多少脉冲）。")
    L.append("  替代：把脉冲输出接到输入，配 HSC 向导并调用 HSC 子程序")
    L.append("")
    L.append("九、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("十、判定先后")
    L.append("  PM0 -> PM1 -> PM2 -> PM9 -> PM3 -> PM4 -> PM5 -> PM6 -> PM7 -> PM8")
    L.append("  越早决定成败的越先报：先认不出就没法判；模式位反了是波形根本不对；")
    L.append("  周期当频率是数值差几个数量级；超硬件上限比超单段上限更根本；")
    L.append("  再往下才是段结构与指令层面。PM9 压住 PM3。")
    L.append("")
    L.append("十一、表要哪些列")
    L.append("  轴或通道、来源、移植后指令、控制字、周期或频率、段数、段起频、")
    L.append("  段终频、段脉冲、方向、目标位置、测量系统、备注")
    L.append("  必需：轴或通道、来源。其余按来源填，填了才判。")
    L.append("  来源写：EM253 / MAP / PLS单段 / PLS多段 / PWM / 不确定")
    L.append("  周期或频率必须带单位：2Hz / 500ms / 1000us / 10kHz")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("从 S7-200 到 SMART 的五步，以及每步卡在哪")
    L.append("")
    L.append("一、先认清搬的是哪一类")
    L.append("  PLS 单段 / PLS 多段 / PWM / EM253 / MAP 库，五类判据完全不同。")
    L.append("  分不清就先分：程序里有没有 POSx_ 或 Q0_X_ 前缀？有就是 EM253 或 MAP。")
    L.append("  没有前缀、直接在程序里写 SMB67/SMW68 的，是 PLS 或 PWM。")
    L.append("  卡点：写「PLS」两个字分不出单段还是多段，工具会退 PM0。")
    L.append("")
    L.append("二、控制字先把 bit6 翻过来")
    L.append("  S7-200 的 0=PTO/1=PWM，到 SMART 要变成 0=PWM/1=PTO。")
    L.append("  卡点：这一步不做，程序能编译、能下载、能跑，只是波形不对。")
    L.append("        「一直转不停」和「动一下就没」是同一处错误的两个方向。")
    L.append("")
    L.append("三、PTO 的 SMW68 从周期换成频率")
    L.append("  500ms 填 2。PWM 不换——PWM 的 SMW68 在两个平台上都是周期。")
    L.append("  卡点：把 PTO 的换算习惯套到 PWM 上，是二次错误。")
    L.append("")
    L.append("四、多段包络重写，不是改数")
    L.append("  控制字 16#A0 / 16#A8 都改 16#E0；包络表从「周期增量」改成")
    L.append("  「起频、终频、段脉冲数」。")
    L.append("  卡点：Ts 小于 500us 时不是变慢，是整条包络终止（管道下溢）。")
    L.append("")
    L.append("五、指令改名，然后单独处理 POSx_CLR 与方向")
    L.append("  EM253 十条纯改名，POSx_CLR 没有对应指令。")
    L.append("  MAP 的 MoveRelative 要把 Direction 换成 Pos 的正负。")
    L.append("  卡点：批量替换前缀能过十条、留下一条编不过；")
    L.append("        方向值直接当位置填，编得过、跑得动、方向反。")
    L.append("")
    L.append("顺序为什么不能反：第 1 步决定后面用哪张表；第 2 步决定波形对不对；")
    L.append("第 3 步决定速度量级；第 4 步决定多段能不能跑完；第 5 步是编译与方向。")
    L.append("前四步错了都不报错，第五步一半会报错。所以先做不报错的那四步。")
    return "\n".join(L)


# ---------------------------------------------------------------- calc
def _calc_text(a) -> tuple[str, int]:
    out: list[str] = []
    if a.period:
        r, err = parse_rate(a.period)
        if err:
            return err, 3
        out.append(f"周期 {_s(a.period)}：")
        out.append(f"  频率 {_fmt(r['hz'])} Hz")
        out.append(f"  周期 {_dur(r['per_us'])}")
        out.append(f"  SMART 的 PTO 里 SMW68 填 {_fmt(r['hz'])}")
        out.append(f"  SMART 的 PWM 里 SMW68 仍填周期 {_dur(r['per_us'])}，不要换算")
        if r["hz"] > SINGLE_MAX_HZ:
            out.append(f"  注意：{_fmt(r['hz'])} Hz 超过单段上限 65,535 Hz，"
                       f"必须用多段管道化")
        if r["hz"] > HW_MAX_HZ:
            out.append(f"  注意：{_fmt(r['hz'])} Hz 超过 SMART 的 100 kHz 硬件上限")
    if a.f0 is not None or a.f1 is not None or a.pc is not None:
        if a.f0 is None or a.f1 is None or a.pc is None:
            return "算 Ts 要同时给 --f0 --f1 --pc", 3
        f0, f1, pc = float(a.f0), float(a.f1), float(a.pc)
        df = f1 - f0
        fmin = min(f0, f1)
        denom = fmin + abs(df) / 2.0
        if denom <= 0:
            return "段频率不能为 0，Ts 算不出来", 3
        ts = pc / denom
        ts_us = ts * 1e6
        acc = df / ts if ts else 0.0
        if out:
            out.append("")
        out.append(f"段：起频 {_fmt(f0)} Hz，终频 {_fmt(f1)} Hz，段脉冲 {pc:g}")
        out.append(f"  dF = {_fmt(df)} Hz，Fmin = {_fmt(fmin)} Hz")
        out.append(f"  Ts = {pc:g} / ({_fmt(fmin)} + {_fmt(abs(df) / 2)}) "
                   f"= {_dur(ts_us)}")
        out.append(f"  As = dF / Ts = {_fmt(acc)} Hz/s")
        if ts_us < TS_MIN_US:
            out.append(f"  判定：Ts {_dur(ts_us)} 小于 500 us，CPU 来不及算段值，")
            out.append(f"        PTO 管道下溢、操作终止（PM5）")
        else:
            out.append(f"  判定：Ts {_dur(ts_us)} 不小于 500 us，不会因 Ts 太短终止")
    if not out:
        return "给 --period，或给 --f0 --f1 --pc", 3
    return "\n".join(out), 0


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("轴或通道,来源,移植后指令,控制字,周期或频率,段数,"
                "段起频,段终频,段脉冲,方向,目标位置,测量系统,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    # ---- 干净行（六行）
    R.append(["Q0.0", "PLS单段", "", "16#C5", "2Hz", "1", "", "", "", "", "", "",
              "官方例：500ms 换成 2Hz，bit6 已置 1"])
    R.append(["Q0.1", "PLS多段", "", "16#E0", "", "3", "1000", "5000", "2000", "", "",
              "", "多段控制字已是 16#E0，Ts 够长"])
    R.append(["Q0.0", "PWM", "PWMx_RUN", "16#85", "10000us", "", "", "", "", "", "",
              "", "PWM 的 SMW68 还是周期，不换算"])
    R.append(["轴1", "EM253", "AXISx_GOTO", "", "", "", "", "", "", "", "", "相对脉冲",
              "纯改名，十条里的一条"])
    R.append(["轴2", "MAP", "AXISx_GOTO", "", "", "", "", "", "", "1", "1000", "相对脉冲",
              "Direction=1 正向，Pos 也是正的"])
    R.append(["轴3", "MAP", "AXISx_RSEEK", "", "", "", "", "", "", "", "", "工程单位",
              "回零，测量系统选工程单位"])

    # ---- PM0 来源认不出（三行）
    R.append(["轴4", "位置控制", "", "", "", "", "", "", "", "", "", "",
              "PM0：不是五种来源之一"])
    R.append(["轴5", "PLS", "", "", "", "", "", "", "", "", "", "",
              "PM0：裸 PLS 分不出单段还是多段"])
    R.append(["轴6", "", "", "", "", "", "", "", "", "", "", "",
              "PM0：来源为空"])

    # ---- PM1 控制字 bit6 与来源不符（两行）
    R.append(["Q0.0", "PLS单段", "", "16#05", "2Hz", "1", "", "", "", "", "", "",
              "PM1：PTO 却 bit6=0，SMART 会当 PWM"])
    R.append(["Q0.1", "PWM", "PWMx_RUN", "16#C5", "10000us", "", "", "", "", "", "",
              "", "PM1：PWM 却 bit6=1，SMART 会当 PTO"])

    # ---- PM2 单段把周期当频率（两行）
    R.append(["Q0.0", "PLS单段", "", "16#C5", "500ms", "1", "", "", "", "", "", "",
              "PM2：照抄 500ms，应填 2Hz"])
    R.append(["Q0.1", "PLS单段", "", "16#C5", "1000us", "1", "", "", "", "", "", "",
              "PM2：微秒当频率填"])

    # ---- PM9 超硬件上限（一行）
    R.append(["Q0.0", "PLS多段", "", "16#E0", "150000Hz", "2", "100000", "200000",
              "5000", "", "", "", "PM9：超过 SMART 的 100 kHz"])

    # ---- PM3 单段超 65,535（一行）
    R.append(["Q0.1", "PLS单段", "", "16#C5", "70000Hz", "1", "", "", "", "", "", "",
              "PM3：单段上限 65,535"])

    # ---- PM4 多段控制字没改 16#E0（两行）
    R.append(["Q0.1", "PLS多段", "", "16#A0", "", "2", "1000", "5000", "2000", "", "",
              "", "PM4：16#A0 没改"])
    R.append(["Q0.2", "PLS多段", "", "16#A8", "", "3", "1000", "3000", "1000", "", "",
              "", "PM4：16#A8 没改"])

    # ---- PM5 Ts 太短（一行）
    R.append(["Q0.3", "PLS多段", "", "16#E0", "", "2", "100000", "100000", "40", "", "",
              "", "PM5：Ts=400us，管道下溢"])

    # ---- PM6 指令前缀残留（两行）
    R.append(["轴1", "EM253", "POSx_GOTO", "", "", "", "", "", "", "", "", "相对脉冲",
              "PM6：POSx_ 没换成 AXISx_"])
    R.append(["轴2", "MAP", "Q0_X_MoveRelative", "", "", "", "", "", "", "", "",
              "相对脉冲", "PM6：Q0_X_ 没换成向导指令"])

    # ---- PM7 AXISx_CLR 不存在（一行）
    R.append(["轴3", "EM253", "AXISx_CLR", "", "", "", "", "", "", "", "", "相对脉冲",
              "PM7：官方说 POSx_CLR 无对应指令"])

    # ---- PM8 方向翻转（两行）
    R.append(["轴4", "MAP", "AXISx_GOTO", "", "", "", "", "", "", "0", "1000",
              "相对脉冲", "PM8：Direction=0 反向，Pos 却填正"])
    R.append(["轴5", "MAP", "AXISx_GOTO", "", "", "", "", "", "", "1", "-500",
              "相对脉冲", "PM8：Direction=1 正向，Pos 却填负"])

    # ---- 判不了的行（八行）
    R.append(["轴6", "不确定", "AXISx_GOTO", "", "", "", "", "", "", "", "", "相对脉冲",
              "来源不确定，整行判不了"])
    R.append(["Q0.0", "PLS单段", "", "", "2Hz", "1", "", "", "", "", "", "",
              "控制字空，判不出 bit6"])
    R.append(["Q0.0", "PLS单段", "", "16#C5", "5000", "1", "", "", "", "", "", "",
              "频率没写单位"])
    R.append(["Q0.1", "PLS多段", "", "16#E0", "", "2", "1000", "", "2000", "", "", "",
              "段终频空，算不出 Ts"])
    R.append(["轴7", "MAP", "AXISx_GOTO", "", "", "", "", "", "", "", "1000", "相对脉冲",
              "方向空，判不出有没有翻转"])
    R.append(["轴8", "MAP", "AXISx_GOTO", "", "", "", "", "", "", "0", "0", "相对脉冲",
              "位置是 0，没有符号"])
    R.append(["轴9", "MAP", "AXISx_RSEEK", "", "", "", "", "", "", "", "", "",
              "测量系统空"])
    R.append(["轴10", "EM253", "AXISx_GOTO", "", "", "", "", "", "", "", "", "",
              "测量系统空"])
    return R


def _demo_csv() -> str:
    buf = io.StringIO()
    buf.write(_DEMO_HEADER + "\n")
    for row in _demo_rows():
        buf.write(",".join(row) + "\n")
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 到 S7-200 SMART 的脉冲与运动控制移植核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="SM 位对照、两张指令对照表、十条码与判定先后")
    sub.add_parser("paths", help="五步流程与每步卡点")
    sub.add_parser("demo", help="输出三十一行样本 CSV")

    p_calc = sub.add_parser("calc", help="周期换频率，或算段的 Ts 与加速度")
    p_calc.add_argument("--period", help="周期，带单位，如 500ms / 1000us")
    p_calc.add_argument("--f0", type=float, help="段起频 Hz")
    p_calc.add_argument("--f1", type=float, help="段终频 Hz")
    p_calc.add_argument("--pc", type=float, help="段内脉冲数")

    p_chk = sub.add_parser("check", help="核对移植对照表")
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
    if a.sub == "calc":
        text, code = _calc_text(a)
        print(text)
        return code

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
