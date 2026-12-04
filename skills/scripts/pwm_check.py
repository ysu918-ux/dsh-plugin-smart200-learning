#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pwm_check.py —— 脉宽调制 PWM：周期、脉宽、占空比与三个输出点。

离线只读。读一张手抄的 PWM 组态表，判「周期设 1ms 为什么不行 / 占空比 100%
怎么不发了 / 脉宽填 2μs 为什么不对 / 运行中改时基为什么没反应」这几件事断在哪一步。

唯一依据：官方《PWM》
https://www.ad.siemens.com.cn/productportal/prods/s7-200-smart-portal/200smarttop/function/motion_control/PWM.html
第 4 路 PWM3 在 Q0.2（ST60 + V2.8 起）来自 io-conflict.md。

用法：
  python scripts/pwm_check.py map
  python scripts/pwm_check.py paths
  python scripts/pwm_check.py demo
  python scripts/pwm_check.py calc --period 1000us --duty 30
  python scripts/pwm_check.py calc --period 1000us --pulse 3us
  python scripts/pwm_check.py calc --timebase 1ms
  python scripts/pwm_check.py calc --selfcheck
  python scripts/pwm_check.py check PWM表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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

# 官方：周期 10μs 到 65535μs 或者 2ms 到 65535ms
PERIOD_US = (10, 65535)
PERIOD_MS = (2, 65535)
# 官方：脉宽 0μs 到 65535μs 或者 0ms 到 65535ms（最低 4μs）
PULSE_US = (0, 65535)
PULSE_MS = (0, 65535)
PULSE_MIN_US = 4

US = "μs"
MS = "ms"

OUT_OK = ("Q0.0", "Q0.1", "Q0.3")      # 官方列的三个
OUT_Q02 = "Q0.2"                        # 第 4 路，ST60 + V2.8 起

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

CHECK_CODES = tuple(f"PL{i}" for i in range(8))
# PL5（运行中改时基）与 PL6（脉宽 0）都是「不报错、只是不按你想的走」，只到 WARN
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["PL5"] = "WARN"
SEVERITY["PL6"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "PL0": "认不出或填错（设备空、周期或脉宽或输出点或占空比认不出）",
    "PL1": "周期超出所选时基的范围（μs 档 10~65535、ms 档 2~65535）",
    "PL2": "脉宽大于周期（占空比超过 100%）",
    "PL3": "脉宽在 1~3 μs（低于最低 4 μs）",
    "PL4": "输出点不在 Q0.0 / Q0.1 / Q0.3",
    "PL5": "运行中改时基（会被忽略并报 0x001B）",
    "PL6": "脉宽填 0（等于禁止输出，不是「0% 占空比」）",
    "PL7": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表里的周期、脉宽、占空比、输出点与官方那一页对不对得上，不打开工程、不连 CPU",
    "PWM2 的周期/脉宽/脉冲计数地址官方这一页没给，不猜",
    "低于 4 μs 的脉宽到底被静默改成多少，官方没说，不判",
    "同步更新具体延迟几个扫描周期，官方只说「周期交界处」，不判",
    "PWM 与 PTO 能不能同时用在同一通道归 io-conflict.md，本页不重复",
    "第 4 路 PWM3 的控制字节官方这一页没给，不判",
    "实际波形对不对要示波器，离线判不了",
    "不同型号/固件的通道数差异，除 Q0.2 那一条外不外推",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "out": ("输出点", "点", "通道"),
    "period": ("周期", "周期时间"),
    "pulse": ("脉宽", "脉冲宽度"),
    "duty": ("占空比",),
    "tb": ("时基改动", "改时基", "时基"),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "out", "period")
REQUIRED_CN = {"obj": "设备", "out": "输出点", "period": "周期"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/", "空")


# ---------------------------------------------------------------- 时间
# 认 1000us / 1000 μs / 1ms / 1 ms / 0.5ms / 2s
_TIME_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s*(μs|us|µs|微秒|ms|毫秒|s|秒)", re.I)


def parse_time(raw: str) -> tuple[tuple[float, str] | None, str | None]:
    """返回 (数值, 单位)，单位统一成 μs 或 ms。"""
    t = _s(raw)
    if not t:
        return None, "空着"
    if _unk(t):
        return ("UNK", ""), None          # type: ignore[return-value]
    s = t.replace(" ", "")
    m = _TIME_RE.fullmatch(s)
    if not m:
        return None, f"「{t}」不是一个时间（认 1000us / 1ms / 2s）"
    v = float(m.group(1))
    u = m.group(2).lower()
    if u in ("s", "秒"):
        return (v * 1000.0, MS), None
    if u in ("ms", "毫秒"):
        return (v, MS), None
    return (v, US), None


def to_us(tv: tuple[float, str]) -> float:
    v, u = tv
    return v * 1000.0 if u == MS else v


def fmt_us(v: float) -> str:
    if v >= 1000:
        return f"{v / 1000:g}ms（{v:g}μs）"
    return f"{v:g}μs"


# ---------------------------------------------------------------- 输出点
_OUT_RE = re.compile(r"Q\s*([0-7])\s*\.\s*([0-7])", re.I)


def parse_out(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「输出点」空着（Q0.0 / Q0.1 / Q0.3）"
    if _unk(t):
        return None, "「输出点」填的是不确定，判不了"
    m = _OUT_RE.search(t)
    if not m:
        return None, f"「输出点」填的「{t}」认不出（写成 Q0.0 这样）"
    return f"Q{int(m.group(1))}.{int(m.group(2))}", None


# ---------------------------------------------------------------- 占空比
def parse_duty(raw: str) -> tuple[float | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None                  # 空着 → 从脉宽算
    if _unk(t):
        return None, None
    s = t.replace(" ", "").replace("％", "%")
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)%?", s)
    if not m:
        return None, f"「占空比」填的「{t}」不是一个百分数（写 30% 或 30）"
    v = float(m.group(1))
    if v < 0 or v > 100:
        return None, (f"占空比填的是 {v:g}%，官方给的范围是 0% 到 100%"
                      f"（100% 是始终为高电平，没有更高这一档）")
    return v, None


def parse_tb(raw: str) -> tuple[str | None, str | None]:
    """时基改动：没改 / 运行中改 / 停机改。"""
    t = _s(raw)
    if not t:
        return "没改", None
    if _unk(t):
        return None, None
    if "没" in t or t in ("否", "不改", "无"):
        return "没改", None
    if "停" in t or "禁止" in t or "关" in t:
        return "停机改", None
    if "运行" in t or "在线" in t or "改" in t:
        return "运行中改", None
    return None, f"「时基改动」填的「{t}」认不出（没改 / 停机改 / 运行中改）"


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t or "不对" in t:
        return VD_BAD, None
    if "正常" in t or t == "对":
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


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
    pos = _pick(reader[0])
    miss = [k for k in REQUIRED if k not in pos]
    if miss:
        return [], ("表头缺列：" + "、".join(REQUIRED_CN[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = _s(raw[i]) if i < len(raw) else ""
        r["_obj"] = r.get("obj") or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _add(findings: list, code: str, row: int, label: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "row": row, "where": f"第 {row} 行（{label}）",
                     "text": text, "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    findings: list[dict] = []
    blind: list[str] = []
    stats: list[dict] = []

    for r in rows:
        row = r["_row"]
        obj = r.get("obj", "")
        label = obj or "?"
        n_before = len(findings)

        # ---- PL0 设备与各列认得出来吗
        if not obj:
            _add(findings, "PL0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "unit": ""})
            continue

        out, o_err = parse_out(r.get("out", ""))
        per, p_err = parse_time(r.get("period", ""))
        raw_pulse = _s(r.get("pulse", ""))
        pulse, u_err = parse_time(raw_pulse)
        if not raw_pulse:
            pulse, u_err = None, None      # 脉宽空着 = 只判周期，不是填错
        duty, d_err = parse_duty(r.get("duty", ""))
        tb, t_err = parse_tb(r.get("tb", ""))
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        errs = [e for e in (o_err, p_err, u_err, d_err, t_err) if e]
        if errs:
            _add(findings, "PL0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "unit": ""})
            continue
        # 结论认不出也是 PL0，但只占这一条、不挡后面的判定。
        # 放在这里而不是行尾，是为了让同一行的码号始终从小到大排。
        if v_err:
            _add(findings, "PL0", row, label, v_err)

        # 周期认不出 → 后面全靠它，只能判不了
        if per == ("UNK", ""):
            blind.append(f"第 {row} 行：「周期」填的是不确定，判不了范围与占空比")
            stats.append({"row": row, "obj": obj, "unit": ""})
            continue

        pv, pu = per                      # 周期的数值与单位
        p_us = to_us(per)

        # ---- PL1 周期超出所选时基的范围
        if pu == US and not (PERIOD_US[0] <= pv <= PERIOD_US[1]):
            if pv < PERIOD_US[0]:
                hint = f"μs 档下限是 {PERIOD_US[0]}μs（官方：周期 10μs 到 65535μs）"
            elif pv > PERIOD_US[1]:
                hint = (f"μs 档上限是 {PERIOD_US[1]}μs（= 65.535ms）；"
                        f"再长要换 ms 档，ms 档是 2ms 到 65535ms")
            else:
                hint = ""
            _add(findings, "PL1", row, label,
                 f"周期填的是 {pv:g}{pu}，{hint}")
        elif pu == MS and not (PERIOD_MS[0] <= pv <= PERIOD_MS[1]):
            if pv < PERIOD_MS[0]:
                hint = (f"ms 档下限是 {PERIOD_MS[0]}ms，不是 1ms——"
                        f"官方：周期 2ms 到 65535ms。想设 1ms 只能走 μs 档写 1000μs")
            else:
                hint = f"ms 档上限是 {PERIOD_MS[1]}ms（= 65.535s）"
            _add(findings, "PL1", row, label,
                 f"周期填的是 {pv:g}{pu}，{hint}")

        # ---- 脉宽相关（脉宽空着就只判周期）
        u_us = None
        uv = uu = None
        if pulse == ("UNK", ""):
            blind.append(f"第 {row} 行：「脉宽」填的是不确定，判不了占空比与最低 4μs")
        elif pulse is not None:
            uv, uu = pulse
            u_us = to_us(pulse)

        # ---- PL2 脉宽 > 周期
        if u_us is not None and u_us > p_us:
            _add(findings, "PL2", row, label,
                 f"脉宽{fmt_us(u_us)}比周期{fmt_us(p_us)}还长，"
                 f"占空比 {u_us / p_us * 100:.1f}% 超过 100%。"
                 f"官方给的上界是 100%（始终为高电平），没有超过 100% 这一档")

        # ---- PL3 1~3μs
        if u_us is not None and 0 < u_us < PULSE_MIN_US:
            shown = f"{uv:g}{uu}" if uu == US else f"{uv:g}{uu}（= {u_us:g}μs）"
            _add(findings, "PL3", row, label,
                 f"脉宽填的是 {shown}，低于最低 {PULSE_MIN_US}μs。"
                 f"官方：脉宽 0μs 到 65535μs，最低 4μs。"
                 f"它到底被静默改成 4μs 还是被拒，官方没写，"
                 f"但填这么小肯定不是你要的那个脉宽")

        # ---- 占空比与脉宽/周期对不对得上
        if duty is not None and u_us is not None and p_us > 0:
            real = u_us / p_us * 100
            if abs(real - duty) > 0.5:
                blind.append(f"第 {row} 行：填的占空比是 {duty:g}%，"
                             f"可按周期 {fmt_us(p_us)}、脉宽 {fmt_us(u_us)} 算出来是 "
                             f"{real:.2f}%——两个数对不上，判不了哪个是你真要的")

        # ---- PL4 输出点
        if out is not None:
            if out == OUT_Q02:
                blind.append(f"第 {row} 行：输出点填的是 Q0.2——官方这一页只列了 "
                             f"Q0.0 / Q0.1 / Q0.3 三个；Q0.2 是第 4 路 PWM3，"
                             f"只有 ST60 + V2.8 起才有（见 io-conflict.md），"
                             f"而且它同时是 Axis1 的 P0。要看型号固件才能判")
            elif out not in OUT_OK:
                _add(findings, "PL4", row, label,
                     f"输出点填的是 {out}。官方原话：「S7-200 SMART CPU 提供三个数字量"
                     f"输出（Q0.0、Q0.1 和 Q0.3），这三个数字量输出可以通过 PWM 向导"
                     f"组态为 PWM 输出」——{out} 不在其中")

        # ---- PL5 运行中改时基
        if tb == "运行中改":
            _add(findings, "PL5", row, label,
                 "运行中改时基。官方原话：「如果在 PWM 正在执行时尝试更改 PWM 的时基，"
                 "则该请求将被忽略，并会出现非致命错误 (0x001B - ILLEGAL PWM TIMEBASE CHG)」"
                 "——波形不会变，只会多一条非致命错误。要改 μs↔ms，先停通道")

        # ---- PL6 脉宽 0（放在 PL5 后面，保证同一行的码号从小到大）
        if u_us == 0:
            _add(findings, "PL6", row, label,
                 "脉宽填的是 0，官方原话是「设置为 0μs 等于禁止输出」——"
                 "通道被关掉，不是「占空比 0% 的一直在发波」。"
                 "想要输出常低，写 0% 占空比与写 0μs 看起来一样，"
                 "但通道状态不同，后面再启用时的行为也不同")

        # ---- PL7 结论与事实
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "PL7", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        stats.append({"row": row, "obj": obj, "unit": pu})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_us = sum(1 for s in stats if s.get("unit") == US)
    n_ms = sum(1 for s in stats if s.get("unit") == MS)
    tail = f" / 没判出时基 {len(rows) - n_us - n_ms} 行" if (len(rows) - n_us - n_ms) else ""
    out.append(f"核对 {len(rows)} 行（μs 档 {n_us} 行 / ms 档 {n_ms} 行{tail}），"
               f"问题 {len(findings)} 条，没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["row"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这几行是通的：")
        out.append("  周期落在所选时基的范围里（μs 档 10~65535、ms 档 2~65535）；")
        out.append("  脉宽不比周期长，也不在 1~3μs 这个无效区、不是 0；")
        out.append("  输出点在 Q0.0 / Q0.1 / Q0.3 里；没有在运行中改时基。")
        out.append("  注意这只是说这张表里的数跟官方那一页对得上：")
        out.append("  实际波形、同步更新的延迟，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- calc
def _range_text(pv: float, pu: str) -> str:
    lo, hi = PERIOD_US if pu == US else PERIOD_MS
    ok = lo <= pv <= hi
    return (f"  周期 {pv:g}{pu}：{'在' if ok else '不在'} {pu} 档范围内"
            f"（{lo}~{hi}{pu}）")


def _calc_text(period: tuple[float, str] | None, pulse: tuple[float, str] | None,
               duty: float | None) -> str:
    L: list[str] = []
    if period is None and pulse is None:
        L.append("calc 至少给 --period 或 --pulse 之一")
        return "\n".join(L)

    if period is not None:
        pv, pu = period
        L.append(_range_text(pv, pu))
        p_us = to_us(period)
        if pu == MS and pv < PERIOD_MS[0]:
            L.append(f"  ms 档下限是 2ms 不是 1ms：想设 {pv:g}ms，走 μs 档写 "
                     f"{p_us:g}μs")
        if p_us > 0:
            L.append(f"  对应频率：{1e6 / p_us:.4g} Hz（官方说最高 100kHz = 10μs）")
    if pulse is not None:
        uv, uu = pulse
        u_us = to_us(pulse)
        L.append(f"  脉宽 {uv:g}{uu}：")
        if u_us == 0:
            L.append("    官方：设置为 0μs 等于禁止输出——不是「占空比 0%」")
        elif u_us < PULSE_MIN_US:
            L.append(f"    低于最低 {PULSE_MIN_US}μs，是无效区；"
                     f"官方没写越界时被改成多少")
        else:
            L.append(f"    在 4~65535μs 的正常范围内")
    if period is not None and pulse is not None:
        p_us = to_us(period)
        u_us = to_us(pulse)
        if p_us > 0:
            L.append("")
            L.append(f"  占空比 = 脉宽 ÷ 周期 = {u_us:g} ÷ {p_us:g} = "
                     f"{u_us / p_us * 100:.4g}%")
            if u_us > p_us:
                L.append("  超过 100%：官方上界就是 100%（始终为高电平），没有更高这一档")
            elif abs(u_us / p_us - 1.0) < 1e-9:
                L.append("  100% 不是「一直在发脉冲」，是输出常高——等于把这一点当普通输出点用")
    if duty is not None:
        L.append("")
        if period is not None:
            p_us = to_us(period)
            L.append(f"  按占空比 {duty:g}% 反算脉宽：{p_us * duty / 100:g}μs")
        elif pulse is not None:
            u_us = to_us(pulse)
            if duty > 0:
                L.append(f"  按占空比 {duty:g}% 反算周期：{u_us / (duty / 100):g}μs")
    return "\n".join(L)


_SELF_CHECK = [
    # (周期, 期望是否合法, 说明)
    ("10us", True, "μs 档下限"),
    ("65535us", True, "μs 档上限"),
    ("65536us", False, "超过 μs 档上限"),
    ("9us", False, "低于 μs 档下限"),
    ("2ms", True, "ms 档下限"),
    ("1ms", False, "ms 档下限是 2ms"),
    ("65535ms", True, "ms 档上限"),
    ("1s", True, "1s = 1000ms，在 ms 档里"),
]


def _selfcheck_text() -> str:
    L: list[str] = ["用官方给的四个边界自校验（周期 10μs~65535μs、2ms~65535ms）：", ""]
    ok = 0
    for raw, want, note in _SELF_CHECK:
        tv, err = parse_time(raw)
        if err:
            L.append(f"  [FAIL] {raw}：{err}")
            continue
        pv, pu = tv                                    # type: ignore[misc]
        lo, hi = PERIOD_US if pu == US else PERIOD_MS
        got = lo <= pv <= hi
        hit = got == want
        ok += 1 if hit else 0
        L.append(f"  [{'OK  ' if hit else 'FAIL'}] 周期 {raw:<10} → "
                 f"{'合法' if got else '越界'}（期望{'合法' if want else '越界'}）"
                 f"  {note}")
    L.append("")
    L.append(f"{len(_SELF_CHECK)} 组对上 {ok} 组。")
    return "\n".join(L)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("脉宽调制 PWM：周期、脉宽、占空比与三个输出点，八条码")
    L.append("")
    L.append("依据：官方《PWM》productportal …/function/motion_control/PWM.html")
    L.append("      第 4 路 PWM3 在 Q0.2（ST60 + V2.8 起）来自 io-conflict.md")
    L.append("")
    L.append("一、三个输出点")
    L.append("  Q0.0、Q0.1、Q0.3（官方列的三个，注意跳过了 Q0.2）")
    L.append("  Q0.2 是第 4 路 PWM3，ST60 + V2.8 起才有，且与 Axis1 的 P0 抢点")
    L.append("")
    L.append("二、周期：两档，中间不连续")
    L.append("  μs 档 10~65535μs（100kHz~15.26Hz）")
    L.append("  ms 档 2~65535ms（500Hz~0.0153Hz）")
    L.append("  ms 档下限是 2ms 不是 1ms；想设 1ms 只能走 μs 档写 1000μs")
    L.append("")
    L.append("三、脉宽：0~65535，最低 4μs")
    L.append("  0μs 等于禁止输出（不是「占空比 0%」）")
    L.append("  1~3μs 是无效区，官方没写越界被改成多少")
    L.append("")
    L.append("四、占空比：0% 与 100% 都不是「脉冲」")
    L.append("  0%  = 无脉冲，始终为低电平")
    L.append("  100% = 无脉冲，始终为高电平（等于当普通输出点用）")
    L.append("")
    L.append("五、八条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  PL0 → PL1 → PL2 → PL3 → PL4 → PL5 → PL6 → PL7")
    L.append("  PL0 命中后这一行不再往下判（含 PL7）")
    L.append("  PL5 / PL6 是 WARN：不报错、只是不按你想的走")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("PWM 不对，按「周期在不在时基范围 → 脉宽跟周期谁长 →")
    L.append("脉宽是不是太小或为 0 → 输出点对不对 → 有没有运行中改时基」五步排。")
    L.append("")
    L.append("第 1 步：周期落在所选时基里吗")
    L.append("  μs 档 10~65535、ms 档 2~65535。ms 档填 1 会被拒——走 μs 档写 1000。→ PL1")
    L.append("")
    L.append("第 2 步：脉宽比周期长吗")
    L.append("  占空比超过 100% 没有这一档，官方上界就是 100%（常高）。→ PL2")
    L.append("")
    L.append("第 3 步：脉宽太小吗")
    L.append("  1~3μs 是无效区（最低 4μs）；0μs 是禁止输出，不是 0% 占空比。→ PL3 / PL6")
    L.append("")
    L.append("第 4 步：输出点对吗")
    L.append("  只有 Q0.0 / Q0.1 / Q0.3 三个；Q0.2 是第 4 路，要看型号固件。→ PL4")
    L.append("")
    L.append("第 5 步：时基是不是运行中改的")
    L.append("  运行中改会被忽略并报 0x001B（非致命）。先停通道再改。→ PL5")
    L.append("")
    L.append("五步都对、波形还不对时：只报判不了。实际波形、同步更新延迟、")
    L.append("PWM2 的地址，离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = "设备,输出点,周期,脉宽,占空比,时基改动,结论,备注"

_DEMO = """1号机,Q0.0,1000us,300us,30%,没改,正常,标准写法：1ms 周期走 μs 档
2号机,Q0.1,1ms,300us,30%,没改,有问题,PL1 ms 档下限是 2ms
3号机,Q0.3,50ms,25ms,50%,没改,正常,ms 档的标准写法
4号机,Q0.0,1000us,1200us,,没改,有问题,PL2 脉宽比周期还长
5号机,Q0.1,1000us,2us,,没改,有问题,PL3 低于最低 4μs
6号机,Q0.3,10ms,0us,0%,没改,有问题,PL6 0μs 等于禁止输出
7号机,Q0.2,1000us,500us,50%,没改,不确定,判不了：Q0.2 是第 4 路，要看型号固件
8号机,Q0.4,1000us,500us,50%,没改,有问题,PL4 输出点不在三个里
9号机,Q0.0,1000us,500us,50%,运行中改,有问题,PL5 改时基会被忽略并报 0x001B
10号机,Q0.1,65535us,30000us,46%,没改,正常,μs 档上限
11号机,Q0.3,65536us,30000us,,没改,有问题,PL1 超过 μs 档上限，要换 ms 档
12号机,Q0.0,9us,5us,,没改,有问题,PL1 低于 μs 档下限 10μs
13号机,Q0.1,2ms,1ms,50%,没改,正常,ms 档下限 2ms
14号机,Q0.3,1000us,1000us,100%,没改,正常,100% 是常高，官方上界
15号机,Q0.0,1000us,300us,80%,没改,不确定,判不了：占空比 80% 与 300/1000 对不上
16号机,Q0.1,1000us,2us,,没改,正常,PL3+PL7 有原因却写正常
17号机,Q0.3,1000us,300us,30%,停机改,正常,停机改时基是对的
,Q0.0,1000us,300us,30%,没改,正常,PL0 设备空着
18号机,Q0.0,很快,,,没改,不确定,PL0 周期认不出
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="PWM 组态核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三个输出点、周期两档、脉宽下限、八条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 PWM 表 CSV")

    p_calc = sub.add_parser("calc", help="算占空比 / 反算脉宽 / 查时基边界")
    p_calc.add_argument("--period", help="周期，如 1000us / 2ms / 1s")
    p_calc.add_argument("--pulse", help="脉宽，如 300us / 0us")
    p_calc.add_argument("--duty", type=float, help="占空比百分数，如 30")
    p_calc.add_argument("--timebase", help="只查一个时间是否落在某一档里")
    p_calc.add_argument("--selfcheck", action="store_true", help="用官方边界自校验")

    p_chk = sub.add_parser("check", help="核对一张 PWM 表 CSV")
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
        sys.stdout.write(_demo_text())
        return 0
    if a.sub == "calc":
        if a.selfcheck:
            print(_selfcheck_text())
            return 0
        if a.timebase:
            tv, err = parse_time(a.timebase)
            if err:
                print(err)
                return 3
            if tv == ("UNK", ""):
                print("「不确定」判不了")
                return 3
            pv, pu = tv                                  # type: ignore[misc]
            print(_range_text(pv, pu))
            if pu == MS and pv < PERIOD_MS[0]:
                print(f"  ms 档下限是 2ms 不是 1ms：走 μs 档写 {pv * 1000:g}μs")
            return 0
        if not a.period and not a.pulse:
            print("calc 至少给 --period 或 --pulse 之一")
            return 3
        per = None
        if a.period:
            per, err = parse_time(a.period)
            if err:
                print(err)
                return 3
            if per == ("UNK", ""):
                print("「周期」填的是不确定，判不了")
                return 3
        pul = None
        if a.pulse:
            pul, err = parse_time(a.pulse)
            if err:
                print(err)
                return 3
            if pul == ("UNK", ""):
                print("「脉宽」填的是不确定，判不了")
                return 3
        print(_calc_text(per, pul, a.duty))
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind, stats = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "stats": stats,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, stats, rows))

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
