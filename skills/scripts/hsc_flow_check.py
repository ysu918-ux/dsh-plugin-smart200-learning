#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hsc_flow_check.py — 用高速脉冲测瞬时流量的核对（离线只读）。

一句话：流量计吐脉冲，PLC 没有算频率的指令，所以要用「HSC 计数 + 定时中断取差值 +
一次除法」自己搭出来。搭错的时候数字照样出来，只是不对——没有报警、没有错误码。

> 「由于PLC内部没有相应的算法来计算频率，因此，测定脉冲输出信号的流量计的瞬时流量
> 就需要在STEP 7 Micro/WIN SMART中 通过以下三部分编程来实现：(１) 定义高速计数器计数
> 流量计输出脉冲；(２) 采用定时中断采集周期时间内高速脉冲输入；(３) 计算高速输入脉冲
> 频率并通过流量换算公式：瞬时流量(ml/s)=脉冲频率（pulse/s）÷脉冲当量（pulse/ml）
> 计算瞬时流量。」

> 「脉冲输出信号的流量计适用于单相计数，因此在主程序中定义高速计数器模式0，将HSC0 的
> 控制字节SMB37赋值16#C8，启用高速计数器﹑ 更新初始值﹑设定计数方向为增计数，并使用
> SM0.1初始化高速计数器」

> 「示例中采用定时中断0每隔250ms更新高速输入脉冲值HC0，并在中断程序中应用该数值运算
> 得到高速输入脉冲频率」

> 「为采集250ms时间间隔的脉冲值，在频率计算的同时，需要更新高速计数器。由于只是更新
> 初始值，因此初始化高速计数器时设定的控制字SMB37 不用再做更改，调用HSC指令即可。」

> 「在程序中要使用初次扫描存储器位SM0.1来调用HDEF指令，而且只能调用一次。如果用SM0.0
> 调用或者第二次执行HDEF指令会引起运行错误」（高速计数器常见问题第 6 条）

> 「可以直接用HC0；HC1；…对不同的高速计数器进行寻址读取当前值…SMDx不存储当前值…
> 高速计数器的计数值是一个32位的有符号整数。」（同页第 7 条）

包内 `hsc-check.md` 讲 HSC 的模式、输入点、滤波与地址表，`hsc_retain_check.py` 讲当前值
跨断电，`int-check.md` 讲定时中断本身。这一篇只讲**从脉冲到流量这一条算式链**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `hsc_check.py` | HSC 编号、模式、输入点、滤波上限、地址表 | 管组态，不管「拿差值算流量」 |
| `int_check.py` | 定时中断的事件号与 SMB34/SMB35 周期 | 管中断本身，不管中断里算什么 |
| `hsc_retain_check.py` | 当前值跨断电 | 那是保持，不是换算 |
| `resp_check.py` | 输入滤波对响应时间的影响 | 那是响应时间，不是频率上限 |

官方页（西门子下载中心，2024-01-10）：
《用高速输入脉冲测定瞬时流量》`materialaggregation_460`，正文把实现步骤指向
《如何用高速输入脉冲测定瞬时流量》文档号 79684513（2013-09-16）。

用法
----
    python hsc_flow_check.py map
    python hsc_flow_check.py paths
    python hsc_flow_check.py calc --period 250 --delta 2500 --ppu 100
    python hsc_flow_check.py demo
    python hsc_flow_check.py check 流量表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、模式或控制字或初始化或周期或
更新或差值或当量或期望流量或滤波或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 流量计, HSC 模式, 控制字 SMB37, 初始化方式, 中断周期 ms,
    SMB34 写入值 ms, 每周期更新初始值, 计数差值, 脉冲当量, 期望流量,
    输入滤波, 结论, 备注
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
# official：HSC 的模式号 0~12（462 第 2 条：模式 12 不支持，但那是 hsc_check 的事）
HSC_MODES = tuple(range(13))
MODE_SINGLE = 0

# official：16#C8 = 1100 1000，三个 1 正好对上原文那三个描述
CW_ENABLE = 0x80       # bit7 启用高速计数器
CW_UPDATE_CV = 0x40    # bit6 更新初始值（新当前值）
CW_DIR_UP = 0x08       # bit3 计数方向，1 = 增
CW_MODE_MASK = 0x07    # bit2~bit0 模式号

# official：初始化「只能调用一次」「使用 SM0.1」
INITS = ("SM0.1 一次", "SM0.0", "调了两次", "不确定")

# official（int-check.md）：SMB34/SMB35 是一个字节，1~255 ms
PERIOD_MIN, PERIOD_MAX = 1.0, 255.0

# official（hsc-check.md 表 8 的公式）：可检测最大频率 = min(1/(2×滤波), 型号上限)
FILTER_CAP_HZ = 200000.0

# 本包工程判断（不是官方给的数）：算出来的流量与表里填的期望值差多少算对不上
TOL = 0.01

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"HF{i}" for i in range(10))
# 这一页给的每一条都是「算出来就不对」的硬条件，没有「提醒一下」这一档
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "HF0": "认不出与填错（模式、控制字、初始化、周期、更新、差值、当量、"
           "期望流量、滤波、结论）",
    "HF1": "HSC 模式不是单相计数（差值不再等于脉冲数）",
    "HF2": "控制字与这一行对不上（缺更新初始值位，或模式位与模式列不符）",
    "HF3": "中断周期与 SMB34 写入值不一致，或周期超出 1~255 装不进字节",
    "HF4": "中断里没有每周期更新初始值（差值变成累计值）",
    "HF5": "计数差值为负（增计数模式下不可能）",
    "HF6": "初始化方式不对（用 SM0.0 调用或调了不止一次 HDEF）",
    "HF7": "脉冲当量不可用（为 0、为负，或单位是 pulse/L）",
    "HF8": "算出的瞬时流量与表里填的期望值对不上",
    "HF9": "算出的脉冲频率高于这个滤波时间允许的上限",
}

BOUNDARY = [
    "只判这一行填的数与算式自不自洽，不读工程、不连设备、不改程序",
    "HSC 的编号、模式与输入点的对应、计数范围、新当前值地址表、以及模式 12 不支持"
    "归 hsc_check.py；这一篇只判「差值能不能当脉冲数用」",
    "定时中断的事件号、SMB34 与 SMB35 谁对应哪个中断、以及 PID 向导占用 SMB34 这件事"
    "归 int_check.py",
    "滤波时间与可检测最大频率的整张表、型号频率上限、以及方向与复位那两路也要单独设"
    "归 hsc_check.md；这一篇只用它的公式判「算出来的频率超没超」",
    "HC 是 32 位有符号整数这一条决定了差值怎么算，但「上电到现在累计了多少」不判——"
    "计数器中途被外部复位或清零，算出来的差值就是错的，这一篇看不出来",
    "流量计本身的脉冲当量、线性度、量程与标定，是仪表的事，不判",
    "模拟量流量计（4~20 mA）不走这条链，归 analog-cfg.md 与 aq-check.md",
    "累计流量（把瞬时流量对时间积分）原文没有给算法，不判",
    "多路流量计共用一个定时中断时，各路差值是否互相覆盖，要看程序，不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "tag": ("tag", "流量计", "位号", "名称", "tag名", "仪表"),
    "mode": ("mode", "HSC 模式", "模式", "HSC模式", "计数模式"),
    "cw": ("cw", "控制字 SMB37", "控制字", "SMB37", "CW"),
    "init": ("init", "初始化方式", "初始化", "HDEF", "调用方式"),
    "period": ("period", "中断周期 ms", "中断周期", "周期", "采样周期"),
    "smb": ("smb", "SMB34 写入值 ms", "SMB34", "写入值", "SMB34值"),
    "upd": ("upd", "每周期更新初始值", "更新初始值", "更新", "调HSC"),
    "delta": ("delta", "计数差值", "差值", "本周期脉冲数", "脉冲数"),
    "ppu": ("ppu", "脉冲当量", "当量", "pulse/ml", "每毫升脉冲"),
    "expect": ("expect", "期望流量", "期望值", "应为", "实测流量"),
    "filt": ("filt", "输入滤波", "滤波", "滤波时间", "输入滤波时间"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚", "不详")


def parse_mode(text: str | None) -> tuple[int | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "单相" in u:
        return MODE_SINGLE, None
    m = re.fullmatch(r"(?:模式)?(\d{1,2})", u)
    if m:
        n = int(m.group(1))
        if n in HSC_MODES:
            return n, None
        return None, f"HSC 模式「{s}」认不出——只认 0 到 12"
    return None, f"HSC 模式「{s}」认不出——写成 0 或 模式0"


def parse_cw(text: str | None) -> tuple[int | str | None, str | None]:
    """控制字：只认十六进制写法，避免 200 到底是 200 还是 0xC8 的歧义。"""
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return "不确定", None
    pref = u.startswith("16#") or u.startswith("0X")
    body = u[3:] if u.startswith("16#") else (u[2:] if u.startswith("0X") else u)
    if re.fullmatch(r"[0-9A-F]{1,2}", body) and (pref or re.search(r"[A-F]", body)):
        return int(body, 16), None
    return None, (f"控制字「{s}」认不出——写成 16#C8 这种十六进制，"
                  "裸十进制 200 不认（分不清是 200 还是 0xC8）")


def parse_init(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return "不确定", None
    # 「不止一次」里含着「一次」，「调了两次」里也含着「一次」——先判多的那种
    if ("两次" in u or "2次" in u or "多次" in u or "不止一次" in u
            or "好几次" in u):
        return "调了两次", None
    if "SM0.1" in u or "SM01" in u or "初次扫描" in u or "首次扫描" in u:
        return "SM0.1 一次", None
    if ("SM0.0" in u or "SM00" in u or "常ON" in u or "常通" in u
            or "一直" in u or "每个周期" in u):
        return "SM0.0", None
    return None, (f"初始化方式「{s}」认不出——只认 SM0.1 一次 / SM0.0 / "
                  "调了两次 / 不确定")


def parse_ms(text: str | None, label: str) -> tuple[float | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "").lower()
    if _unknown(u):
        return "不确定", None
    m = re.search(r"(\d+(?:\.\d+)?)", u)
    if not m:
        return None, f"{label}「{s}」认不出——写成 250 这种毫秒数"
    v = float(m.group(1))
    if "s" in u and "ms" not in u and "μ" not in u and "微" not in u:
        v *= 1000.0
    return v, None


def parse_num(text: str | None, label: str) -> tuple[float | str | None, str | None]:
    """纯数值：不做 s→ms 那种换算，因为「ml/s」里也有 s。"""
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", u)
    if not m:
        return None, f"{label}「{s}」认不出——写成 100 这种数"
    return float(m.group(1)), None


def parse_delta(text: str | None) -> tuple[int | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if re.fullmatch(r"[+-]?\d+", u):
        return int(u), None
    return None, f"计数差值「{s}」认不出——写成 2500 这种整数"


def parse_ppu(text: str | None) -> tuple[dict | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return {"v": "不确定", "unit": "不确定"}, None
    ul = u.lower()
    # 「pulse/ml」里含着「/l」，所以先判 ml
    if "ml" in ul:
        unit = "pulse/ml"
    elif "/l" in ul or "pulse/l" in ul:
        unit = "pulse/L"
    else:
        unit = "pulse/ml"
    m = re.search(r"(\d+(?:\.\d+)?)", ul)
    if not m:
        return None, f"脉冲当量「{s}」认不出——写成 100 这种每毫升脉冲数"
    return {"v": float(m.group(1)), "unit": unit}, None


def parse_filter(text: str | None) -> tuple[dict | None, str | None]:
    """滤波时间：单位不能省，μs 与 ms 里同样的数字差 1000 倍。"""
    s = _s(text)
    if not s:
        return None, None
    ul = s.replace(" ", "").lower()
    if _unknown(ul):
        return {"us": "不确定", "ok": True}, None
    m = re.search(r"(\d+(?:\.\d+)?)", ul)
    if not m:
        return None, f"输入滤波「{s}」认不出——写成 6.4 μs 或 0.2 ms"
    v = float(m.group(1))
    if "μs" in ul or "µs" in ul or "us" in ul or "微秒" in ul:
        return {"us": v, "ok": True}, None
    if "ms" in ul or "毫秒" in ul:
        return {"us": v * 1000.0, "ok": True}, None
    return {"us": v, "ok": False}, None


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if ("正常" in u or "没问题" in u or "无风险" in u or "没有风险" in u
            or "不危险" in u):
        return "正常", None
    if "风险" in u or "有问题" in u or "异常" in u:
        return "有风险", None
    return None, f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定"


# ---------------------------------------------------------------- 算式
def freq_hz(delta: float, period_ms: float) -> float:
    """脉冲频率 = 本周期脉冲数 / 周期（秒）。"""
    return delta / (period_ms / 1000.0)


def flow_ml_s(delta: float, period_ms: float, ppu: float) -> float:
    """瞬时流量(ml/s) = 脉冲频率(pulse/s) / 脉冲当量(pulse/ml)。"""
    return freq_hz(delta, period_ms) / ppu


def filter_max_hz(us: float) -> float:
    """可检测最大频率 = min(1/(2×滤波), 型号上限)。"""
    if us <= 0:
        return 0.0
    return min(1.0 / (2.0 * us / 1e6), FILTER_CAP_HZ)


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
    need = ("seg", "mode", "delta", "ppu", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "mode": "HSC 模式", "delta": "计数差值",
              "ppu": "脉冲当量", "verdict": "结论"}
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
    tag = _s(r.get("tag"))
    return f"第 {seg} 行" + (f"（{tag}）" if tag else "")


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _fmt(v: float, n: int = 3) -> str:
    s = f"{v:.{n}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        mode, e_mode = parse_mode(r.get("mode"))
        cw, e_cw = parse_cw(r.get("cw"))
        ini, e_ini = parse_init(r.get("init"))
        per, e_per = parse_ms(r.get("period"), "中断周期")
        smb, e_smb = parse_ms(r.get("smb"), "SMB34 写入值")
        upd, e_upd = parse_yesno_like(r.get("upd"))
        dlt, e_dlt = parse_delta(r.get("delta"))
        ppu, e_ppu = parse_ppu(r.get("ppu"))
        exp, e_exp = parse_num(r.get("expect"), "期望流量")
        flt, e_flt = parse_filter(r.get("filt"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- HF0 认不出与填错
        errs = [e for e in (e_mode, e_cw, e_ini, e_per, e_smb, e_upd, e_dlt,
                            e_ppu, e_exp, e_flt, e_vd) if e]
        if errs:
            _add(findings, "HF0", where, errs[0])
            continue

        # ---- HF7 脉冲当量不可用
        if ppu and ppu["v"] != "不确定":
            if ppu["unit"] == "pulse/L":
                _add(findings, "HF7", where,
                     "脉冲当量的单位是 pulse/L——官方公式是「瞬时流量(ml/s)=脉冲频率"
                     "（pulse/s）÷脉冲当量（pulse/ml）」，分母要的是每毫升脉冲数。"
                     "填成每升脉冲数，算出来的流量会差 1000 倍")
                continue
            if ppu["v"] <= 0:
                _add(findings, "HF7", where,
                     f"脉冲当量是 {_fmt(ppu['v'])}——公式里它是除数，为 0 时除不了，"
                     "为负时流量会变号。这一列填的是「每毫升多少脉冲」")
                continue

        # ---- HF6 初始化方式不对
        if ini == "SM0.0":
            _add(findings, "HF6", where,
                 "初始化用的是 SM0.0——官方「在程序中要使用初次扫描存储器位SM0.1来调用"
                 "HDEF指令，而且只能调用一次。如果用SM0.0调用或者第二次执行HDEF指令会"
                 "引起运行错误」。SM0.0 每个周期都真，等于每扫描调一次 HDEF")
            continue
        if ini == "调了两次":
            _add(findings, "HF6", where,
                 "HDEF 调了不止一次——官方「只能调用一次…第二次执行HDEF指令会引起运行"
                 "错误，而且不能改变第一次执行HDEF 指令时对计数器的设定」。想在运行中"
                 "改设置，改的是控制字与 SMD 值再执行 HSC 指令，不是再调 HDEF")
            continue

        # ---- HF1 模式不是单相
        if isinstance(mode, int) and mode != MODE_SINGLE:
            _add(findings, "HF1", where,
                 f"HSC 模式填的是 {mode}——官方对流量计直接给了模式 0：「脉冲输出信号的"
                 "流量计适用于单相计数，因此在主程序中定义高速计数器模式0」。换成正交"
                 "（9/10）后四个边沿都算，换成带方向的（3/4/5）后计数会随方向增减，"
                 "这时「本周期的计数差值」不再等于「本周期来了多少个脉冲」")
            continue

        # ---- HF2 控制字与这一行对不上
        if isinstance(cw, int):
            if not cw & CW_UPDATE_CV:
                _add(findings, "HF2", where,
                     f"控制字是 16#{cw:02X}，第 6 位（更新初始值）是 0——官方示例给的是"
                     "16#C8，「启用高速计数器﹑ 更新初始值﹑设定计数方向为增计数」三件事"
                     "各占一位。不置这一位，中断里往新当前值写数不生效，差值会变成"
                     "从上电到现在的累计值")
                continue
            if isinstance(mode, int) and (cw & CW_MODE_MASK) != mode:
                _add(findings, "HF2", where,
                     f"控制字是 16#{cw:02X}，低三位是 {(cw & CW_MODE_MASK)}，但模式那一列"
                     f"填的是 {mode}——16#C8 的低三位 000 正好对应模式 0。两处不一致时"
                     "以控制字为准，模式列只是人对了一遍")
                continue
            if not cw & CW_DIR_UP:
                _add(findings, "HF2", where,
                     f"控制字是 16#{cw:02X}，第 3 位（计数方向）是 0——官方示例 16#C8 "
                     "「设定计数方向为增计数」。减计数下差值为负，算出来的流量也是负的")
                continue

        # ---- HF4 中断里没有每周期更新初始值
        if upd == "否":
            _add(findings, "HF4", where,
                 "中断里没有每周期更新初始值——官方「为采集250ms时间间隔的脉冲值，在频率"
                 "计算的同时，需要更新高速计数器。由于只是更新初始值，因此初始化高速计数器"
                 "时设定的控制字SMB37 不用再做更改，调用HSC指令即可」。不更新的话 HC 一直"
                 "累加，两次读数的差就是「从第一次读到现在的总数」，不是「这一周期有多少"
                 "个脉冲」")
            continue

        # ---- HF5 差值为负
        if isinstance(dlt, int) and dlt < 0:
            _add(findings, "HF5", where,
                 f"计数差值是 {dlt}——模式 0 配增计数（16#C8 第 3 位为 1）时 HC 只增不减，"
                 "两次读数的差不可能为负。负值通常来自三个地方：上一周期的读数没更新、"
                 "计数器中途被外部复位或清零、或者两次读的其实不是同一个计数器")
            continue

        # ---- HF3 周期与 SMB34 不一致，或装不进字节
        if isinstance(per, float):
            if per < PERIOD_MIN or per > PERIOD_MAX:
                _add(findings, "HF3", where,
                     f"中断周期是 {_fmt(per)} ms——SMB34/SMB35 是一个字节，只能 1~255 ms"
                     "（归 int_check.py 的 E 系列判）。装不进去时实际周期不是这个数，"
                     "而算式里的分母用的正是这个数，频率与流量会一起错")
                continue
            if isinstance(smb, float) and abs(smb - per) > 1e-9:
                _add(findings, "HF3", where,
                     f"中断周期按 {_fmt(per)} ms 算，但 SMB34 写入值是 "
                     f"{_fmt(smb)} ms——官方示例「采用定时中断0每隔250ms更新高速输入"
                     "脉冲值HC0」，周期既决定中断多久来一次，也决定算式里的分母。两处不"
                     "一致时，算出来的频率按错的周期除，流量整体偏一个比例")
                continue

        # ---- HF9 频率高于滤波允许的上限
        if (flt and flt["ok"] and flt["us"] != "不确定"
                and isinstance(per, float) and per > 0
                and isinstance(dlt, int) and ppu and ppu["v"] != "不确定"):
            f = freq_hz(dlt, per)
            fmax = filter_max_hz(flt["us"])
            if f > fmax:
                _add(findings, "HF9", where,
                     f"算出来的频率是 {_fmt(f, 1)} Hz，但滤波 {_fmt(flt['us'])} μs 只允许 "
                     f"{_fmt(fmax, 1)} Hz（可检测最大频率 = 1/(2×滤波时间)，见 "
                     "hsc-check.md 表 8）——超出的脉冲在进计数器之前就被滤掉了，差值"
                     "偏小，流量也偏小，而且偏得没有规律")
                continue

        # ---- HF8 与期望流量对不上
        if (isinstance(exp, float) and isinstance(per, float) and per > 0
                and isinstance(dlt, int) and ppu and ppu["v"] != "不确定"
                and ppu["v"] > 0):
            q = flow_ml_s(dlt, per, ppu["v"])
            if abs(exp) < 1e-9:
                bad = abs(q) > 1e-9
            else:
                bad = abs(q - exp) / abs(exp) > TOL
            if bad:
                _add(findings, "HF8", where,
                     f"按这一行算出来是 {_fmt(q)} ml/s（{dlt} 个脉冲 ÷ "
                     f"{_fmt(per)} ms = {_fmt(freq_hz(dlt, per), 1)} Hz，再 ÷ 当量 "
                     f"{_fmt(ppu['v'])}），表里填的期望是 {_fmt(exp)} ml/s——"
                     f"差 {_fmt(abs(q - exp) / abs(exp) * 100 if exp else 100, 2)}%。"
                     f"容差 {TOL * 100:.0f}% 是本包给的工程判断，不是官方给的数")
                continue

        # ---- 判不了：滤波没写单位
        if flt and not flt["ok"]:
            blind.append(
                f"{where}：输入滤波填的是「{_s(r.get('filt'))}」，没写单位——官方的候选值"
                "0.2 / 0.4 / 0.8 / 1.6 / 3.2 / 6.4 / 12.8 在 μs 与 ms 里各出现一遍，"
                "同一个数字差 1000 倍，猜错方向比不判更害人")
            continue

        # ---- 判不了：没填期望流量
        if not _s(r.get("expect")):
            blind.append(
                f"{where}：没填期望流量——前面那些配置项都过得去，但最后那一步对账要拿"
                "算出来的值与一个独立的数比，没填就判不了")
            continue

        # ---- 判不了：各列填了「不确定」
        unsure = []
        if mode == "不确定":
            unsure.append("HSC 模式")
        if cw == "不确定":
            unsure.append("控制字 SMB37")
        if ini == "不确定":
            unsure.append("初始化方式")
        if per == "不确定":
            unsure.append("中断周期")
        if smb == "不确定":
            unsure.append("SMB34 写入值")
        if upd == "不确定":
            unsure.append("每周期更新初始值")
        if dlt == "不确定":
            unsure.append("计数差值")
        if ppu and ppu["v"] == "不确定":
            unsure.append("脉冲当量")
        if flt and flt["us"] == "不确定":
            unsure.append("输入滤波")
        if exp == "不确定":
            unsure.append("期望流量")
        if vd == "不确定":
            unsure.append("结论")
        if unsure:
            blind.append(f"{where}：" + "、".join(unsure)
                         + "——这几项没落到能判的那几档里，对应的判据没法定")
            continue

    return findings, blind


def parse_yesno_like(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「没调」里含着「调」
    if ("否" in u or "没" in u or "未" in u or "不" in u or "没有" in u):
        return "否", None
    if "是" in u or "调了" in u or "更新了" in u or "有" in u:
        return "是", None
    return None, (f"每周期更新初始值「{s}」认不出——只认 是 / 否 / 不确定")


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
        out.append("这条链是通的：单相模式 0、控制字 16#C8 那一组位、SM0.1 只调一次 "
                   "HDEF、中断里每周期更新初始值、周期与 SMB34 一致、差值不为负、"
                   "频率没超滤波上限，算出来的流量与期望值对得上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("用高速输入脉冲测定瞬时流量")
    L.append("")
    L.append("官方来源：西门子下载中心 2024-01-10")
    L.append("  《用高速输入脉冲测定瞬时流量》 materialaggregation_460")
    L.append("  实现步骤指向《如何用高速输入脉冲测定瞬时流量》文档号 79684513")
    L.append("")
    L.append("一句话定位：PLC 没有算频率的指令，所以这条链要自己搭三段。")
    L.append("  官方：「由于PLC内部没有相应的算法来计算频率，因此，测定脉冲输出信号的")
    L.append("        流量计的瞬时流量就需要…通过以下三部分编程来实现」")
    L.append("")
    L.append("三段：")
    L.append("  1 定义 HSC   模式 0（单相计数），控制字 SMB37 = 16#C8，SM0.1 初始化")
    L.append("  2 定时中断   每隔固定时间读 HC 的当前值，与上一次相减得到本周期脉冲数")
    L.append("               同时在中断里更新初始值（调 HSC 指令），让下一个周期从 0 数起")
    L.append("  3 一次除法   频率 = 脉冲数 ÷ 周期(秒)")
    L.append("               瞬时流量(ml/s) = 频率 ÷ 脉冲当量(pulse/ml)")
    L.append("")
    L.append("16#C8 不用查表，按原文那三个描述拆：")
    L.append("  16#C8 = 1100 1000")
    L.append("  bit7 = 1   启用高速计数器")
    L.append("  bit6 = 1   更新初始值")
    L.append("  bit3 = 1   计数方向为增计数")
    L.append("  bit2~0 = 000  模式 0")
    L.append("  三个 1 与原文「启用高速计数器﹑ 更新初始值﹑设定计数方向为增计数」")
    L.append("  一一对应，剩下的低三位正好是模式 0。")
    L.append("")
    L.append("最容易错的四处：")
    L.append("  1 脉冲当量填成 pulse/L：公式分母要 pulse/ml，差 1000 倍")
    L.append("  2 中断里忘了调 HSC 更新初始值：差值变成累计值，频率越算越大")
    L.append("  3 周期按 250 算、SMB34 里写 100：分母与实际不一致，流量整体偏比例")
    L.append("  4 滤波太长：超出的脉冲在进计数器之前就被滤掉，流量偏小且没规律")
    L.append("")
    L.append("十条码（全部 ERROR）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：HF0 -> HF7 -> HF6 -> HF1 -> HF2 -> HF4 -> HF5 -> HF3 -> "
             "HF9 -> HF8")
    L.append("  认不出最先；然后按「当量能不能用 -> 初始化让整机报错 -> 模式决定差值")
    L.append("  的含义 -> 控制字决定更新生不生效 -> 每周期更不更新 -> 差值符号 ->")
    L.append("  周期一致 -> 滤波够不够 -> 最后才是对账」排。")
    L.append("  前面都对、数还对不上，才是 HF8——这也是为什么它排最后。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("从脉冲到流量，三段串起来")
    L.append("")
    L.append("第一段：数脉冲（HF1 / HF2 / HF6）")
    L.append("  模式   0（单相计数）")
    L.append("  控制字 16#C8：启用 + 更新初始值 + 增计数 + 模式 0")
    L.append("  初始化 SM0.1 调一次 HDEF")
    L.append("  卡点   模式换成正交后四个边沿都算，差值不再是脉冲数；")
    L.append("         控制字缺 bit6，写新当前值不生效；")
    L.append("         HDEF 用 SM0.0 或调两次，运行直接报错。")
    L.append("")
    L.append("第二段：取差值（HF4 / HF5 / HF3）")
    L.append("  每周期  读 HC → 与上次相减 → 差值就是这一周期的脉冲数")
    L.append("  同时    把初始值写成 0，调 HSC 指令让计数器从 0 重新数")
    L.append("  周期    中断周期 = SMB34 里的值，1~255 ms")
    L.append("  卡点   不更新初始值 → 差值变成累计值；")
    L.append("         差值为负 → 读数没更新 / 中途被复位 / 读的不是同一个计数器；")
    L.append("         周期与 SMB34 不一致 → 分母错，流量整体偏比例。")
    L.append("")
    L.append("第三段：算（HF7 / HF9 / HF8）")
    L.append("  频率    f = 差值 ÷ (周期/1000)       单位 pulse/s")
    L.append("  流量    q = f ÷ 脉冲当量              单位 ml/s")
    L.append("  滤波    可检测最大频率 = 1/(2×滤波时间)，f 超了必丢脉冲")
    L.append("  对账    算出来的 q 与表里填的期望值比，容差 1%（本包工程判断）")
    L.append("  卡点   当量为 0 除不了；单位填 pulse/L 差 1000 倍；")
    L.append("         滤波 6.4 ms 只允许 78 Hz，配 20 kHz 的脉冲源等于白数。")
    L.append("")
    L.append("三段是串联的：第一段错，第二段拿到的差值就没意义；第二段错，")
    L.append("第三段算得再准也是错的数。典型误判是「流量偏小」就去查当量，")
    L.append("而实际是滤波太长把脉冲滤掉了——差值本身就偏小。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "tag": "FT101", "mode": "0", "cw": "16#C8",
             "init": "SM0.1 一次", "period": "250", "smb": "250",
             "upd": "是", "delta": "2500", "ppu": "100", "expect": "100",
             "filt": "6.4 μs", "verdict": "正常", "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    # ---- 干净行（十行）：f = 差值/周期，q = f/当量
    mk(1)
    mk(2, delta="1000", expect="40")
    mk(3, delta="500", expect="20")
    mk(4, period="100", smb="100", delta="1000", ppu="50", expect="200")
    mk(5, period="200", smb="200", delta="400", ppu="200", expect="10")
    mk(6, period="50", smb="50", delta="500", ppu="20", expect="500")
    mk(7, delta="0", expect="0")
    mk(8, delta="400", ppu="16", filt="200 μs")
    mk(9, filt="3.2 μs")
    mk(10, delta="100", ppu="4", filt="0.8 ms")

    # ---- HF0 四种认不出
    mk(11, mode="看情况")
    mk(12, cw="200")
    mk(13, delta="五万")
    mk(14, ppu="很多")
    # ---- HF7 当量不可用
    mk(15, ppu="0")
    mk(16, ppu="100 pulse/L")
    # ---- HF6 初始化方式
    mk(17, init="SM0.0")
    mk(18, init="调了两次")
    # ---- HF1 模式不是单相
    mk(19, mode="9")
    mk(20, mode="10")
    # ---- HF2 控制字
    mk(21, cw="16#88")
    mk(22, cw="16#C9")
    # ---- HF4 每周期没更新
    mk(23, upd="否")
    mk(24, upd="没调")
    # ---- HF5 差值为负
    mk(25, delta="-100")
    # ---- HF3 周期
    mk(26, period="250", smb="100")
    mk(27, period="500", smb="500")
    # ---- HF9 滤波不够
    mk(28, filt="6.4 ms")
    mk(29, period="200", smb="200", delta="400", ppu="200", expect="10",
       filt="1.6 ms")
    # ---- HF8 对不上
    mk(30, expect="999")
    mk(31, ppu="110", expect="100")

    # ---- 盲区：逐列不确定
    mk(32, mode="不确定")
    mk(33, cw="不确定")
    mk(34, init="不确定")
    mk(35, period="不确定")
    mk(36, smb="不确定")
    mk(37, upd="不确定")
    mk(38, delta="不确定")
    mk(39, ppu="不确定")
    mk(40, filt="不确定")
    mk(41, verdict="不确定")
    # ---- 盲区：没填期望流量
    mk(42, expect="")
    # ---- 盲区：滤波没写单位
    mk(43, filt="6.4")
    # ---- HF0 第五种（放在最后，不影响前面的编号）
    mk(44, init="看情况")

    return D


def _demo_csv() -> str:
    cols = ["seg", "tag", "mode", "cw", "init", "period", "smb", "upd",
            "delta", "ppu", "expect", "filt", "verdict", "note"]
    cn = ["段号", "流量计", "HSC 模式", "控制字 SMB37", "初始化方式",
          "中断周期 ms", "SMB34 写入值 ms", "每周期更新初始值", "计数差值",
          "脉冲当量", "期望流量", "输入滤波", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def _calc_text(period: float, delta: float, ppu: float) -> str:
    L: list[str] = []
    f = freq_hz(delta, period)
    L.append(f"周期 {_fmt(period)} ms，差值 {_fmt(delta)} 个脉冲，当量 {_fmt(ppu)} "
             "pulse/ml")
    L.append(f"  频率       = {_fmt(delta)} ÷ ({_fmt(period)}/1000) = "
             f"{_fmt(f, 1)} pulse/s")
    L.append(f"  瞬时流量   = {_fmt(f, 1)} ÷ {_fmt(ppu)} = "
             f"{_fmt(f / ppu)} ml/s")
    L.append(f"             = {_fmt(f / ppu / 1000)} L/s = "
             f"{_fmt(f / ppu * 0.06)} L/min")
    L.append("")
    L.append("滤波上限（可检测最大频率 = 1/(2×滤波时间)）：")
    for v in (0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8):
        for unit, us in (("μs", v), ("ms", v * 1000.0)):
            fmax = filter_max_hz(us)
            mark = "  ← 够" if f <= fmax else "  ← 不够，必丢"
            L.append(f"  {_fmt(v)} {unit:<3s} ->  {_fmt(fmax, 1)} Hz{mark}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="用高速脉冲测瞬时流量的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三段、16#C8 拆位、十条码与判定先后")
    sub.add_parser("paths", help="从脉冲到流量的三段与各自卡点")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_calc = sub.add_parser("calc", help="算一次：频率、流量与各档滤波的上限")
    p_calc.add_argument("--period", type=float, required=True,
                        help="中断周期，毫秒")
    p_calc.add_argument("--delta", type=float, required=True,
                        help="本周期计数差值")
    p_calc.add_argument("--ppu", type=float, required=True,
                        help="脉冲当量，pulse/ml")

    p_chk = sub.add_parser("check", help="核对流量表")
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
        if a.period <= 0 or a.ppu <= 0:
            print("周期与脉冲当量都要大于 0")
            return 3
        print(_calc_text(a.period, a.delta, a.ppu))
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
