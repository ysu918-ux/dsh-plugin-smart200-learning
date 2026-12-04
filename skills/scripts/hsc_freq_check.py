#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hsc_freq_check.py —— 高速计数器频率模式：窗口、型号×模式、方向中断。

离线只读。读一张手抄的 HSC 频率组态表，判「频率一直读 0 / 数值跳得没法看 /
HSC1 选不到模式 3 / 配了中断却不进」这几件事断在哪一步。

唯一依据：官方《S7-200 SMART V2.8 版本高速计数器测量频率》
https://www.ad.siemens.com.cn/download/materialaggregation_5445.html
滤波与 V2.8 门槛归 hsc-check.md（C6 / C11），本页不重复判。

用法：
  python scripts/hsc_freq_check.py map
  python scripts/hsc_freq_check.py paths
  python scripts/hsc_freq_check.py demo
  python scripts/hsc_freq_check.py calc --freq 250
  python scripts/hsc_freq_check.py calc --window 10ms
  python scripts/hsc_freq_check.py calc --freq 100 --window 10ms
  python scripts/hsc_freq_check.py calc --selfcheck
  python scripts/hsc_freq_check.py check 频率表.csv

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

# 官方：三档频率测量时间。分辨率就是 1/T。
WINDOWS = {"10ms": 0.01, "100ms": 0.1, "1s": 1.0}
WINDOW_ORDER = ("10ms", "100ms", "1s")
WINDOW_CN = {"10ms": "10 ms", "100ms": "100 ms", "1s": "1 s"}

# 官方：HSC0/2/4/5 支持模式 0、3、6、9；HSC1/3 仅支持模式 0
HSC_WIDE = (0, 2, 4, 5)
HSC_ONLY0 = (1, 3)
MODES_WIDE = (0, 3, 6, 9)
MODES_ONLY0 = (0,)
HSC_RANGE = (0, 7)

# 官方：「频率模式只提供方向输入更改后的中断」
INTR_OK = ("方向", "方向更改", "方向输入更改")
INTR_BAD = ("计数", "预置", "复位", "外部复位", "计数到预置值", "中断")

CHECK_CODES = tuple(f"FR{i}" for i in range(6))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
# FR4 是边界值（f 正好等于分辨率）：能凑合跑，但数值会在 0 与两倍之间跳
SEVERITY["FR4"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "频率值存在哪个地址不猜：官方这一页全文要登录，系统符号表里只有 SMB195~SMB210 的 TYPE 与 FREQ_PERIOD",
    "测量精度、误差、4X 倍频对频率值的影响官方都没给，不判；实际波形要对示波器，离线判不了",
    "频率上限归 hsc_check.py 的表 1/2/3，滤波时间归 C6、固件门槛归 C11，本页不重复",
]

_CODE_DESC = {
    "FR0": "认不出或填错（设备空、HSC 号不是 0~7、窗口不是 1s/100ms/10ms、模式不是数字、目标频率不是正数）",
    "FR1": "窗口与目标频率不匹配（f < 1/T，窗口里平均不到一个脉冲）",
    "FR2": "这个 HSC 号不支持这个频率模式（HSC1/HSC3 只有模式 0）",
    "FR3": "频率模式配了非「方向输入更改」的中断",
    "FR4": "目标频率正好等于分辨率（f = 1/T，官方要求「大于」）",
    "FR5": "结论写正常但这一行有原因",
}

CSV_HEADER = "设备,HSC号,类型,窗口,模式,中断,目标频率,结论,备注"

_DEMO = """1号机,HSC0,频率,10ms,0,方向更改,250,正常,标准写法：250 Hz 走 10 ms
2号机,HSC0,频率,10ms,0,方向更改,80,有问题,FR1 80 Hz 配 10 ms 读到 0
3号机,HSC1,频率,100ms,0,方向更改,25,正常,HSC1 只有模式 0，选对了
4号机,HSC1,频率,100ms,3,方向更改,25,有问题,FR2 HSC1 不支持模式 3
5号机,HSC0,频率,100ms,0,计数到预置值,25,有问题,FR3 频率模式没有计数中断
6号机,HSC3,频率,1s,0,方向,3,正常,1 s 窗口测 3 Hz
7号机,HSC4,频率,10ms,0,方向更改,100,有问题,FR4 正好卡在分辨率上
8号机,HSC2,频率,10ms,9,方向更改,500,正常,模式 9 配 1X/4X
9号机,HSC5,频率,100ms,6,方向更改,120,正常,模式 6
10号机,HSC0,频率,20ms,0,方向更改,300,有问题,FR0 窗口只有三档
11号机,HSC0,频率,1s,0,方向更改,0.5,正常,FR5 结论写正常但 0.5 Hz 配 1 s 会读 0
12号机,HSC0,计数,10ms,0,方向更改,300,不确定,判不了：计数模式归 hsc-check
13号机,HSC6,频率,10ms,0,方向更改,300,不确定,判不了：HSC6 是 V3.0 起的 8 路
, HSC0,频率,10ms,0,方向更改,300,正常,FR0 设备空着
14号机,HSC0,频率,10ms,0,方向更改,很快,正常,FR0 目标频率不是数
"""

# ---------------------------------------------------------------- 解析


def parse_hsc(text: str) -> int | None:
    """HSC0 / hsc3 / 0 / 5 → 0~7；认不出返回 None。"""
    t = (text or "").strip().upper().replace(" ", "")
    if not t:
        return None
    m = re.fullmatch(r"(?:HSC)?(\d{1,2})", t)
    if not m:
        return None
    n = int(m.group(1))
    return n if HSC_RANGE[0] <= n <= HSC_RANGE[1] else None


def parse_window(text: str) -> str | None:
    """10ms / 10 ms / 10毫秒 / 0.01s / 1s / 1秒 → 档位键；认不出返回 None。"""
    t = (text or "").strip().lower().replace(" ", "")
    if not t:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|毫秒|s|秒|us|微秒)", t)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit in ("ms", "毫秒"):
        sec = val / 1000.0
    elif unit in ("us", "微秒"):
        sec = val / 1_000_000.0
    else:
        sec = val
    for key, w in WINDOWS.items():
        if abs(sec - w) < 1e-12:
            return key
    return None


def parse_mode(text: str) -> int | None:
    t = (text or "").strip().upper().replace(" ", "")
    if not t:
        return None
    m = re.fullmatch(r"(?:模式)?(\d{1,2})", t)
    return int(m.group(1)) if m else None


def parse_freq(text: str) -> float | None:
    """250 / 250Hz / 0.25kHz / 250 赫兹 → Hz；认不出或非正数返回 None。"""
    t = (text or "").strip().lower().replace(" ", "")
    if not t:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(hz|khz|赫兹|千赫)?", t)
    if not m:
        return None
    val = float(m.group(1))
    if m.group(2) == "khz" or m.group(2) == "千赫":
        val *= 1000.0
    return val if val > 0 else None


def parse_intr(text: str) -> str:
    """方向类 → ok；计数/预置/复位类 → bad；空 → 空；其它 → 认不出。"""
    t = (text or "").strip()
    if not t:
        return "空"
    if any(k in t for k in INTR_OK):
        return "ok"
    if any(k in t for k in INTR_BAD):
        return "bad"
    return "认不出"


def modes_of(hsc: int) -> tuple[int, ...]:
    return MODES_WIDE if hsc in HSC_WIDE else MODES_ONLY0


def resolution(window: str) -> float:
    return 1.0 / WINDOWS[window]


# ---------------------------------------------------------------- 判据


def judge(row: dict[str, str]) -> tuple[list[tuple[str, str]], str | None]:
    """返回 (findings, blind)。findings 按码号从小到大。"""
    dev = (row.get("设备") or "").strip()
    hsc = parse_hsc(row.get("HSC号", ""))
    kind = (row.get("类型") or "").strip()
    win = parse_window(row.get("窗口", ""))
    mode = parse_mode(row.get("模式", ""))
    intr = parse_intr(row.get("中断", ""))
    freq_raw = (row.get("目标频率") or "").strip()
    freq = parse_freq(freq_raw)
    verdict = (row.get("结论") or "").strip()

    out: list[tuple[str, str]] = []
    tag = f"（{dev}）" if dev else ""

    # FR0：认不出的一律先报，整行不再往下判
    if not dev:
        out.append(("FR0", "设备空着，这一行不知道该算谁的"))
    if hsc is None:
        out.append(("FR0", f"第 {row.get('_row', '?')} 行{tag}：HSC 号填的是「{row.get('HSC号') or '空'}」，只有 0~7"))
    if win is None:
        out.append(("FR0", f"第 {row.get('_row', '?')} 行{tag}：窗口填的是「{row.get('窗口') or '空'}」，官方只有 10ms / 100ms / 1s 三档"))
    if mode is None:
        out.append(("FR0", f"第 {row.get('_row', '?')} 行{tag}：模式填的是「{row.get('模式') or '空'}」，不是数字"))
    if intr == "认不出":
        out.append(("FR0", f"第 {row.get('_row', '?')} 行{tag}：中断填的是「{row.get('中断')}」，既不是方向类也不是计数类"))
    if freq_raw and freq is None:
        out.append(("FR0", f"第 {row.get('_row', '?')} 行{tag}：目标频率填的是「{freq_raw}」，不是一个正数"))
    if out:
        return out, None

    # 计数模式不归本页
    if kind and "频率" not in kind:
        return [], f"第 {row.get('_row', '?')} 行{tag}：类型写的是「{kind}」，计数模式归 hsc-check.md"

    # HSC6/7 是 V3.0 起的 8 路，V2.8 只有 6 路
    if hsc in (6, 7):
        return [], f"第 {row.get('_row', '?')} 行{tag}：HSC{hsc} 是 V3.0 起的 8 路，V2.8 只有 HSC0~HSC5，路数归 hsc-check.md 的表"

    # 以下按码号从小到大追加
    if freq is not None and win is not None:
        res = resolution(win)
        if freq < res:
            out.append(("FR1", f"第 {row.get('_row', '?')} 行{tag}：窗口 {WINDOW_CN[win]} 的分辨率是 {fmt_hz(res)}，"
                                f"目标 {fmt_hz(freq)} 比它还低——窗口里平均不到一个脉冲，多半读到 0 Hz"))
        elif abs(freq - res) < 1e-9:
            out.append(("FR4", f"第 {row.get('_row', '?')} 行{tag}：目标 {fmt_hz(freq)} 正好等于 {WINDOW_CN[win]} 的分辨率，"
                                f"官方要求「大于」不是「大于等于」——抖动一格就是 0 或两倍"))

    if mode is not None and mode not in modes_of(hsc):
        allow = "/".join(str(m) for m in modes_of(hsc))
        out.append(("FR2", f"第 {row.get('_row', '?')} 行{tag}：HSC{hsc} 的频率模式只有 {allow}，没有模式 {mode}"))

    if intr == "bad":
        out.append(("FR3", f"第 {row.get('_row', '?')} 行{tag}：中断填的是「{row.get('中断')}」，"
                            f"频率模式只提供「方向输入更改」的中断，这一类不会来"))

    if verdict == "正常" and out:
        out.append(("FR5", f"第 {row.get('_row', '?')} 行{tag}：结论写「正常」但这一行有原因"))

    return out, None


def fmt_hz(v: float) -> str:
    if v >= 1000:
        return f"{v / 1000:g} kHz"
    if v >= 1:
        return f"{v:g} Hz"
    return f"{v:g} Hz"


def fmt_sec(t: float) -> str:
    if t >= 1:
        return f"{t:g} s"
    return f"{t * 1000:g} ms"


# ---------------------------------------------------------------- 文本


def _map_text() -> str:
    out = ["HSC 频率模式：三档窗口、型号×模式、方向中断", ""]
    out.append("窗口与分辨率（官方：窗口内没数到脉冲就读 0 Hz）")
    for key in WINDOW_ORDER:
        out.append(f"  {WINDOW_CN[key]:<8}分辨率 {fmt_hz(resolution(key)):<10}官方建议：理论频率应大于 {fmt_hz(resolution(key))}")
    out.append("")
    out.append("型号 × 模式（官方：HSC0、HSC2、HSC4、HSC5 支持 0/3/6/9；HSC1、HSC3 只有 0）")
    for hsc in range(6):
        allow = "/".join(str(m) for m in modes_of(hsc))
        out.append(f"  HSC{hsc}  模式 {allow}")
    out.append("  HSC6 / HSC7 是 V3.0 起的 8 路，V2.8 只有 6 路")
    out.append("")
    out.append("中断：频率模式只提供「方向输入更改」后的中断")
    out.append("")
    out.append("六条码 FR0–FR5：FR0 认不出、FR1 频率低于分辨率、FR2 型号不支持该模式、")
    out.append("  FR3 配了非方向中断、FR4 正好等于分辨率（WARN）、FR5 结论写正常却有原因")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _paths_text() -> str:
    out = ["频率读不出来，断在哪一步", ""]
    out.append("  ① 先看窗口：目标频率比 1/窗口 还低？")
    out.append("     → 窗口里平均不到一个脉冲，读数会在 0 与两倍之间跳，先换短窗口（10 ms 分辨率 100 Hz）")
    out.append("  ② 再看模式：这个 HSC 号支持这个模式吗？")
    out.append("     → HSC1/HSC3 只有模式 0；想用 3/6/9 只能换到 HSC0/2/4/5")
    out.append("  ③ 再看中断：配的是不是「方向输入更改」？")
    out.append("     → 频率模式不提供计数/预置中断，配了也不会来")
    out.append("  ④ 还读 0，看滤波（归 hsc-check.md 的 C6）")
    out.append("     → 可检测最大频率 = min(1/(2×滤波), 型号上限)，滤波太大脉冲进不来")
    out.append("  ⑤ 还是不对，看固件（归 hsc-check.md 的 C11）")
    out.append("     → 频率模式 V2.8 起才有")
    out.append("")
    out.append("  本工具只判 ①②③；④⑤ 明确交给 hsc-check.md，不在这里重复。")
    return "\n".join(out)


def _demo_text() -> str:
    return CSV_HEADER + "\n" + _DEMO


def _calc_text(freq: float | None, win: str | None) -> str:
    out = []
    if freq is not None and win is None:
        out.append(f"目标 {fmt_hz(freq)}：按官方「理论频率应大于 1/窗口」挑窗口")
        out.append("")
        pick = None
        for key in WINDOW_ORDER:
            res = resolution(key)
            ok = freq > res
            out.append(f"  {WINDOW_CN[key]:<8}分辨率 {fmt_hz(res):<10}{'够' if ok else '不够（读数会跳）'}")
            if ok and pick is None:
                pick = key
        out.append("")
        if pick is None:
            out.append("  三档都不够：1 s 窗口的分辨率是 1 Hz，目标低于 1 Hz 时频率模式测不了——")
            out.append("  改用「计数 + 定时算」，见 acq-reconcile.md 的采样定理。")
        else:
            out.append(f"  建议窗口：{WINDOW_CN[pick]}（分辨率 {fmt_hz(resolution(pick))}，比目标低一档就够）")
            out.append(f"  注意分辨率是 {fmt_hz(resolution(pick))}，读数只会是它的整数倍。")
        return "\n".join(out)

    if freq is None and win is not None:
        res = resolution(win)
        out.append(f"窗口 {WINDOW_CN[win]}：分辨率 {fmt_hz(res)}，即读数只会是 {fmt_hz(res)} 的整数倍")
        out.append(f"  官方建议：理论频率应大于 {fmt_hz(res)}")
        out.append(f"  更新率：每 {fmt_sec(WINDOWS[win])} 出一个新值")
        out.append("")
        out.append("  低于这个频率别用这一档：窗口里平均不到一个脉冲，读数会在 0 与两倍之间跳。")
        return "\n".join(out)

    if freq is not None and win is not None:
        res = resolution(win)
        out.append(f"目标 {fmt_hz(freq)} 配窗口 {WINDOW_CN[win]}（分辨率 {fmt_hz(res)}）")
        out.append("")
        if freq < res:
            out.append(f"  判：不够。目标比分辨率还低，窗口里平均不到一个脉冲，多半读到 0 Hz（FR1）。")
            for key in WINDOW_ORDER:
                if freq > resolution(key):
                    out.append(f"  改到 {WINDOW_CN[key]}（分辨率 {fmt_hz(resolution(key))}）就够。")
                    break
        elif abs(freq - res) < 1e-9:
            out.append("  判：正好卡在线上（FR4）。官方要求「大于」不是「大于等于」，")
            out.append(f"  抖动一格就是 0 或 {fmt_hz(freq * 2)}。要么把目标抬一点，要么换短一档窗口。")
        else:
            out.append(f"  判：够。余量 {freq / res:.2f} 倍分辨率（每窗口平均 {freq / res:.2f} 个脉冲）。")
            out.append(f"  读数分辨率仍是 {fmt_hz(res)}，只是不再出现 0。")
        return "\n".join(out)

    return "要么给 --freq，要么给 --window，两个都给就一起算。"


def _selfcheck() -> tuple[int, int]:
    """返回 (过, 总)。八组固定值。"""
    cases = [
        ("10ms 分辨率", resolution("10ms") == 100.0),
        ("100ms 分辨率", resolution("100ms") == 10.0),
        ("1s 分辨率", resolution("1s") == 1.0),
        ("250 Hz 走 10ms 够", 250.0 > resolution("10ms")),
        ("80 Hz 走 10ms 不够", 80.0 < resolution("10ms")),
        ("100 Hz 走 10ms 卡线", abs(100.0 - resolution("10ms")) < 1e-9),
        ("HSC1 只有模式 0", modes_of(1) == (0,)),
        ("HSC4 支持 0/3/6/9", modes_of(4) == (0, 3, 6, 9)),
    ]
    ok = sum(1 for _, c in cases if c)
    for name, c in cases:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    return ok, len(cases)


def _render(findings: list[dict], blind: list[str], stats: dict) -> str:
    head = (
        f"核对 {stats['rows']} 行（频率 {stats['freq']} 行 / 计数或其它 {stats['other']} 行），"
        f"问题 {len(findings)} 条"
    )
    if blind:
        head += f"，没查出问题但判不了 {len(blind)} 条"
    out = [head]
    if findings:
        out.append("")
        out.append("问题：")
        for f in sorted(findings, key=lambda x: SEVERITY_ORDER[SEVERITY[x["code"]]]):
            out.append(f"  [{SEVERITY[f['code']]}] {f['code']} {f['msg']}")
    if blind:
        out.append("")
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
    if not findings and not blind:
        out.append("")
        out.append("没发现问题。")
    return "\n".join(out)


# ---------------------------------------------------------------- 主流程


def run_check(path: Path) -> tuple[dict, list[dict], list[str]]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return {"rows": 0, "freq": 0, "other": 0}, [], ["这个文件既不是 UTF-8 也不是 GBK，读不出来"]

    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return {"rows": 0, "freq": 0, "other": 0}, [], ["表里一行有效数据都没有（至少要有「设备」「HSC号」「窗口」三列）"]

    stats = {"rows": len(rows), "freq": 0, "other": 0}
    findings: list[dict] = []
    blind: list[str] = []
    for i, row in enumerate(rows, start=1):
        row["_row"] = str(i)
        kind = (row.get("类型") or "").strip()
        if kind and "频率" not in kind:
            stats["other"] += 1
        else:
            stats["freq"] += 1
        found, why = judge(row)
        for code, msg in found:
            findings.append({"code": code, "severity": SEVERITY[code], "msg": msg})
        if why:
            blind.append(why)
    return stats, findings, blind


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="HSC 频率模式核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="印窗口三档、型号×模式、中断")
    sub.add_parser("paths", help="印频率读不出来断在哪一步")
    sub.add_parser("demo", help="输出样本频率组态表 CSV")

    p_calc = sub.add_parser("calc", help="窗口与目标频率互算")
    p_calc.add_argument("--freq", help="目标频率，如 250 / 0.25kHz")
    p_calc.add_argument("--window", help="窗口，如 10ms / 100ms / 1s")
    p_calc.add_argument("--selfcheck", action="store_true", help="用固定几组值自校验")

    p_chk = sub.add_parser("check", help="逐行核对频率组态表")
    p_chk.add_argument("csv", help="HSC 频率表 CSV（HSC 号、模式、窗口、目标频率）")
    p_chk.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "map":
        print(_map_text())
        return 0
    if a.cmd == "paths":
        print(_paths_text())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(_demo_text())
        return 0

    if a.cmd == "calc":
        if a.selfcheck:
            ok, total = _selfcheck()
            print(f"\n自校验 {ok} / {total}")
            return 0 if ok == total else 1
        freq = None
        win = None
        if a.freq:
            freq = parse_freq(a.freq)
            if freq is None:
                print(f"目标频率认不出：{a.freq}（要正数，可带 Hz/kHz）", file=sys.stderr)
                return 3
        if a.window:
            win = parse_window(a.window)
            if win is None:
                print(f"窗口认不出：{a.window}（只有 10ms / 100ms / 1s 三档）", file=sys.stderr)
                return 3
        print(_calc_text(freq, win))
        return 0

    path = Path(a.csv)
    if not path.is_file():
        print(f"不是文件：{path}（这个子命令要的是 .csv，不是目录）", file=sys.stderr)
        return 3
    stats, findings, blind = run_check(path)
    if a.json:
        print(json.dumps(
            {"stats": stats, "findings": findings, "blind": blind, "boundary": BOUNDARY},
            ensure_ascii=False, indent=2))
    else:
        print(_render(findings, blind, stats))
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
