#!/usr/bin/env python3
"""数字量响应时间预算与输出抑制回路核对（S7-200 SMART，离线只读）

判什么
------
一个数字量信号从现场变化到输出真正动作，一共要过三段：

    A 输入硬件延时（就是该点的输入滤波时间，缺省 6.4 ms）
  + B CPU 内部处理（读输入、跑程序、写输出，合起来约等于一个扫描周期）
  + C 输出硬件延时（晶体管微秒级，继电器最长 10 ms）

官方《数字量响应时间》页把这三段逐条给了。这张表能算出「要求 5 ms 内响应，
这套组态到底够不够」，也能指出「不够」卡在哪一段、该换硬件还是该改程序。

另外判一件事：驱动感性负载时抑制电路配没配。官方明写晶体管输出内部已含
抑制电路、继电器输出没有内部保护。

不判什么
--------
不读工程文件、不连设备、不量波形。输入滤波档位能不能选归 `dio_cfg_check.py`，
扫描周期与看门狗归 `scan_check.py`，本工具只把它们当输入。模拟量输出的
响应时间不判——官方那页的阶跃响应、采样时间、热电偶与热电阻更新时间都是图，
只有 AQ 稳定时间那两张是文字。

四个子命令
----------
    python resp_check.py map
    python resp_check.py calc --filter 6.4 --scan 10 --out 晶体管 --point Q0.0
    python resp_check.py demo > 响应表.csv
    python resp_check.py check 响应表.csv --scan 10 [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    信号, 输入滤波, 输出类型, 输出点, 要求ms, 负载, 抑制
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
# official：《数字量响应时间》2024-01-05（materialaggregation_116）三张表
# 表1 CPU 输出硬件延时（单位 μs）
CPU_FAST_ON = 1.0        # Qa.0~Qa.3，OFF→ON
CPU_FAST_OFF = 3.0       # Qa.0~Qa.3，ON→OFF
CPU_SLOW_ON = 50.0       # 其他点，OFF→ON
CPU_SLOW_OFF = 200.0     # 其他点，ON→OFF
# 表2 扩展模块
EXT_ON = 50.0
EXT_OFF = 200.0
# 表3 数字量信号板 DT04
SB_ON = 2.0
SB_OFF = 10.0
# 继电器：官方只给「开关 最长 10 ms」，两个方向同一个数
RELAY_MS = 10.0

# 有 1.0/3.0 μs 那两档的只有这四个点（官方写 Qa.0 到 Qa.3）
FAST_POINTS = ("Q0.0", "Q0.1", "Q0.2", "Q0.3")

# 输入滤波缺省值（系统块，官方同页）
DEFAULT_FILTER_MS = 6.4

# official：《模拟量响应时间》2024-01-05（materialaggregation_112）表3 / 表4
# 两张表的数值完全一样，单位 μs
AQ_STABLE = {
    ("电压", "R"): 300.0,
    ("电压", "1μF"): 750.0,
    ("电流", "1mH"): 600.0,
    ("电流", "10mH"): 2000.0,
}

# official：《数字量输出抑制回路》2024-01-05（materialaggregation_117）
INHIBIT_RULES = [
    "驱动感性负载时需要配备抑制电路，用来限制输出断开时的感应电压升高",
    "抑制电路要从电路上跨接在负载两端，并且位置上尽量靠近负载",
    "晶体管输出的内部回路已经包括抑制电路，足以满足大多数应用",
    "继电器输出触点由于可用于直流或交流负载，所以未提供内部保护",
    "抑制电路的有效性取决于具体应用，必须自行验证",
]

FAST_METHODS = [
    ("高速计数器", "处理序列脉冲信号，不占扫描周期"),
    ("硬件中断", "在中断服务程序里处理，进入中断的延时可以忽略"),
    ("立即输入与立即输出", "越过程序扫描周期的时间限制"),
    ("脉冲捕捉", "捕捉短暂的脉冲，避免被滤波抹掉"),
]

CHECK_CODES = tuple(f"RSP{i}" for i in range(9))

CODE_TITLE = {
    "RSP0": "行认不出（输出类型、输出点或数值认不出）",
    "RSP1": "要求的响应时间比输入滤波还短",
    "RSP2": "要求的响应时间比扫描周期还短",
    "RSP3": "总响应时间超过要求",
    "RSP4": "继电器输出却要求 10 ms 以内",
    "RSP5": "要求 0.2 ms 以内却没用 Q0.0 到 Q0.3",
    "RSP6": "继电器驱动感性负载却没有抑制电路",
    "RSP7": "晶体管驱动感性负载却没有抑制电路",
    "RSP8": "要求落在扫描量级，硬件改不动，得改程序",
}

SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["RSP7"] = "WARN"     # 内部已有抑制电路，多数场合够用
SEVERITY["RSP8"] = "WARN"     # 不是错，是给方向

BOUNDARY = [
    "只算官方的三段（输入硬件延时 + CPU 内部处理 + 输出硬件延时），"
    "不含外部器件——官方明写「输出点外接的中间继电器动作时间等，不在这里讨论」",
    "输入滤波档位能不能选归 dio_cfg_check.py，本工具只把它当输入",
    "扫描周期怎么算、看门狗怎么设归 scan_check.py，本工具只把它当输入",
    "输出延时取 ON→OFF（断开方向更慢），不取 OFF→ON，算的是最坏值",
    "官方原文写的是「Qa.0 到 Qa.3」，本包只按 Q0.0 到 Q0.3 认那四个快点——"
    "其他输出字节的 0~3 位没有官方数据支撑，不往外推",
    "继电器那个 10 ms 是官方写的「最长」，不是典型值，本工具按最坏值算",
    "抑制电路的具体元件参数官方只给了图，本包不给数值，只判配没配",
    "抑制电路的有效性官方明写「必须进行验证」，本包不判效果",
    "模拟量输出的响应时间本包不判：官方那页的阶跃响应、采样时间、"
    "热电偶与热电阻更新时间都是图，只有 AQ 稳定时间两张是文字",
    "四种快速对策（高速计数、中断、立即输入输出、脉冲捕捉）本包只列，"
    "不判该用哪一个",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "sig": ("sig", "信号", "信号名", "名称", "点", "回路"),
    "filter": ("filter", "输入滤波", "滤波", "滤波时间", "输入延时"),
    "otype": ("otype", "输出类型", "输出型式", "类型"),
    "point": ("point", "输出点", "输出地址", "地址", "点地址"),
    "need": ("need", "要求ms", "要求", "要求时间", "响应要求", "要求响应"),
    "load": ("load", "负载", "负载类型", "负载性质"),
    "inhibit": ("inhibit", "抑制", "抑制电路", "有无抑制", "吸收"),
}

INHIBIT_YES = ("有", "是", "配了", "已配", "yes", "y", "true", "1")
INHIBIT_NO = ("无", "否", "没配", "未配", "no", "n", "false", "0")

OTYPE_ALIAS = {
    "cpu_t": ("晶体管", "cpu晶体管", "内置晶体管", "晶体管cpu", "t", "transistor"),
    "cpu_r": ("继电器", "cpu继电器", "内置继电器", "继电器cpu", "r", "relay"),
    "ext_t": ("扩展晶体管", "扩展模块晶体管", "模块晶体管", "ext", "extt"),
    "ext_r": ("扩展继电器", "扩展模块继电器", "模块继电器", "extr"),
    "sb_t": ("信号板", "dt04", "信号板晶体管", "sb", "sbt"),
}

LOAD_ALIAS = {
    "inductive": ("感性", "感性负载", "电感", "线圈", "ind"),
    "resistive": ("阻性", "阻性负载", "电阻", "res"),
}

OTYPE_ZH = {
    "cpu_t": "CPU 晶体管", "cpu_r": "CPU 继电器",
    "ext_t": "扩展模块晶体管", "ext_r": "扩展模块继电器",
    "sb_t": "信号板 DT04",
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_otype(v) -> str | None:
    key = _s(v).lower().replace(" ", "").replace("_", "")
    for k, names in OTYPE_ALIAS.items():
        if key in names:
            return k
    return None


def parse_load(v) -> str | None:
    key = _s(v).lower().replace(" ", "")
    if not key:
        return None
    for k, names in LOAD_ALIAS.items():
        if key in names:
            return k
    return None


NUM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(ms|毫秒|us|μs|µs|微秒)?$", re.I)


def parse_ms(v) -> float | None:
    """把 6.4 / 6.4ms / 200us 统一成毫秒。"""
    m = NUM_RE.match(_s(v).lower())
    if not m:
        return None
    x = float(m.group(1))
    unit = (m.group(2) or "ms").lower()
    if unit in ("us", "μs", "µs", "微秒"):
        return x / 1000.0
    return x


def parse_inhibit(v) -> bool | None:
    key = _s(v).lower().replace(" ", "")
    if not key:
        return None
    if key in INHIBIT_YES:
        return True
    if key in INHIBIT_NO:
        return False
    return None


def parse_point(v) -> str | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return ""
    if re.match(r"^Q\d\.\d$", s):
        return s
    return None


def out_delay_us(otype: str, point: str) -> float | None:
    """输出硬件延时（μs），取 ON→OFF 这个更慢的方向。继电器返回 None。"""
    if otype == "cpu_r":
        return None
    if otype == "ext_r":
        return None
    if otype == "sb_t":
        return SB_OFF
    if otype == "ext_t":
        return EXT_OFF
    if point in FAST_POINTS:
        return CPU_FAST_OFF
    return CPU_SLOW_OFF


def out_on_us(otype: str, point: str) -> float | None:
    if otype == "cpu_r" or otype == "ext_r":
        return None
    if otype == "sb_t":
        return SB_ON
    if otype == "ext_t":
        return EXT_ON
    if point in FAST_POINTS:
        return CPU_FAST_ON
    return CPU_SLOW_ON


def total_ms(filter_ms: float, scan_ms: float, otype: str,
             point: str) -> float:
    off = out_delay_us(otype, point)
    c = RELAY_MS if off is None else off / 1000.0
    return filter_ms + scan_ms + c


def _fmt_ms(x: float) -> str:
    if x >= 1:
        return f"{x:.2f} ms"
    return f"{x * 1000:.0f} μs"


# ---------------------------------------------------------------- 载入
def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            return [], f"读不出编码（试过 UTF-8 和 GBK）：{path}"

    rd = csv.DictReader(raw.splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    if "otype" not in mapping.values():
        return [], ("表头里至少要有「输出类型」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "sig": _s(g.get("sig")),
            "filter_raw": _s(g.get("filter")),
            "filter": parse_ms(g.get("filter")),
            "otype_raw": _s(g.get("otype")),
            "otype": parse_otype(g.get("otype")),
            "point_raw": _s(g.get("point")),
            "point": parse_point(g.get("point")),
            "need_raw": _s(g.get("need")),
            "need": parse_ms(g.get("need")),
            "load_raw": _s(g.get("load")),
            "load": parse_load(g.get("load")),
            "inhibit_raw": _s(g.get("inhibit")),
            "inhibit": parse_inhibit(g.get("inhibit")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    head = r["sig"] or f"第 {r['line']} 行"
    if r["point_raw"]:
        return f"{head}（{r['point_raw']}）"
    return head


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def check(rows: list[dict], scan_ms: float | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    no_load = 0

    for r in rows:
        if r["otype"] is None:
            _add(findings, "RSP0", f"第 {r['line']} 行",
                 f"认不出输出类型「{r['otype_raw']}」——数字量给 晶体管 / 继电器 / "
                 f"扩展晶体管 / 扩展继电器 / 信号板；模拟量输出不在本工具判")
            continue
        if r["point"] is None:
            _add(findings, "RSP0", f"第 {r['line']} 行",
                 f"认不出输出点「{r['point_raw']}」——给 Q0.0 这种写法")
            continue
        if r["filter_raw"] and r["filter"] is None:
            _add(findings, "RSP0", _label(r),
                 f"认不出滤波时间「{r['filter_raw']}」——给 6.4 或 6.4ms 或 200us")
            continue
        if r["need_raw"] and r["need"] is None:
            _add(findings, "RSP0", _label(r),
                 f"认不出要求时间「{r['need_raw']}」——给 5 或 5ms")
            continue

        f_ms = r["filter"] if r["filter"] is not None else DEFAULT_FILTER_MS
        need = r["need"]
        otype = r["otype"]
        point = r["point"]
        off_us = out_delay_us(otype, point)

        # ---- 抑制电路 -------------------------------------------------- #
        if r["load"] is None:
            no_load += 1
        elif r["load"] == "inductive":
            has_inhibit = r["inhibit"] is True
            tail = "" if r["inhibit"] is not None else "（表里没写，按没配算）"
            if otype in ("cpu_r", "ext_r") and not has_inhibit:
                _add(findings, "RSP6", _label(r),
                     "继电器输出驱动感性负载，但没有配抑制电路——官方："
                     "「继电器输出触点由于可用于直流或交流负载，所以未提供"
                     "内部保护」，抑制电路要跨接在负载两端、尽量靠近负载"
                     + tail)
            elif otype in ("cpu_t", "ext_t", "sb_t") and not has_inhibit:
                _add(findings, "RSP7", _label(r),
                     "晶体管输出驱动感性负载，没写抑制电路——官方：晶体管输出的"
                     "内部回路已经包括抑制电路、足以满足大多数应用，所以这条只是"
                     "提示；大电感负载仍建议外加" + tail)

        # ---- 卡在哪一段：一行只报第一处堵点 ------------------------------ #
        if need is None:
            continue

        off_ms = RELAY_MS if off_us is None else off_us / 1000.0

        # 1) 硬件墙：输出延时自己就超了，换滤波、改扫描都没用
        if otype in ("cpu_r", "ext_r") and need <= RELAY_MS:
            _add(findings, "RSP4", _label(r),
                 f"要求 {_fmt_ms(need)} 以内，但继电器输出开关最长就要 "
                 f"{RELAY_MS:g} ms——官方表里继电器没有微秒档，换晶体管")
        elif off_us is not None and need < off_ms:
            if otype == "cpu_t" and point not in FAST_POINTS:
                _add(findings, "RSP5", _label(r),
                     f"要求 {_fmt_ms(need)} 以内，但 {point} 不在 Q0.0 到 Q0.3 "
                     f"里，ON→OFF 是 {CPU_SLOW_OFF:g} μs——CPU 上只有 Qa.0 到 "
                     f"Qa.3 这四个点是 1.0/3.0 μs")
            else:
                _add(findings, "RSP5", _label(r),
                     f"要求 {_fmt_ms(need)} 以内，但 "
                     f"{OTYPE_ZH.get(otype, otype)} 的 ON→OFF 就要 "
                     f"{off_us:g} μs")

        # 2) 滤波：滤波在采样之前，比滤波短的脉冲一定抓不到
        elif need < f_ms:
            _add(findings, "RSP1", _label(r),
                 f"要求 {_fmt_ms(need)}，而该点的输入滤波就有 {_fmt_ms(f_ms)}"
                 f"——滤波在采样之前，脉冲比滤波短就一定抓不到，先把滤波调小"
                 f"（缺省是 {DEFAULT_FILTER_MS:g} ms）")

        # 3) 扫描：常规扫描模式下最快也要等一个周期
        elif scan_ms is not None and need < scan_ms:
            _add(findings, "RSP2", _label(r),
                 f"要求 {_fmt_ms(need)}，而扫描周期是 {_fmt_ms(scan_ms)}"
                 f"——常规扫描模式下最快也要等一个周期，改程序用立即输入输出或中断")

        # 4) 总账：三段加起来超了
        elif scan_ms is not None:
            tot = total_ms(f_ms, scan_ms, otype, point)
            if tot > need:
                parts = [f"滤波 {_fmt_ms(f_ms)}", f"扫描 {_fmt_ms(scan_ms)}"]
                if off_us is None:
                    parts.append(f"继电器 {RELAY_MS:g} ms")
                else:
                    parts.append(f"输出 {off_us:g} μs")
                _add(findings, "RSP3", _label(r),
                     f"总响应 {_fmt_ms(tot)}，超过要求的 {_fmt_ms(need)}——"
                     f"三段是 " + " + ".join(parts))
            elif need < scan_ms * 2:
                _add(findings, "RSP8", _label(r),
                     f"总响应 {_fmt_ms(tot)} 对要求 {_fmt_ms(need)} 只剩不到"
                     f"一个扫描周期的余量（扫描 {_fmt_ms(scan_ms)}）——扫描一抖就超，"
                     f"要么把滤波压到最小，要么用立即输入输出")

    # ---- 盲区 -------------------------------------------------------------- #
    if scan_ms is None:
        blind.append("没给扫描周期（--scan）——总响应那几条算不出来")
    if no_load:
        blind.append(f"有 {no_load} 行没给负载类型——抑制电路那两条跳过")

    findings.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                 int(x["code"][3:]), x["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def _row_line(r: dict, scan_ms: float | None) -> str:
    head = _pad(r["sig"] or f"第 {r['line']} 行", 14)
    tail = _pad(r["point_raw"] or "-", 8)
    tail += _pad(OTYPE_ZH.get(r["otype"] or "", r["otype_raw"] or "?"), 18)
    f_ms = r["filter"] if r["filter"] is not None else DEFAULT_FILTER_MS
    tail += _pad(_fmt_ms(f_ms), 10)
    if scan_ms is not None and r["otype"]:
        tot = total_ms(f_ms, scan_ms, r["otype"], r["point"] or "")
        tail += _pad(_fmt_ms(tot), 10)
    else:
        tail += _pad("-", 10)
    if r["need"] is not None:
        tail += "要求 " + _fmt_ms(r["need"])
    return f"  {head}{tail}".rstrip()


def render(findings: list[dict], blind: list[str], rows: list[dict],
           scan_ms: float | None) -> str:
    head = f"数字量响应时间预算 —— {len(rows)} 个信号"
    if scan_ms is not None:
        head += f"（扫描周期 {_fmt_ms(scan_ms)}）"
    lines = [head, "=" * 56, ""]
    lines.append("一览（输出延时取 ON→OFF 最坏方向）：")
    for r in rows:
        lines.append(_row_line(r, scan_ms))
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for x in findings:
            lines.append(f"  [{x['code']:>5}] {x['severity']:<6} "
                         f"{x['where']} —— {x['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_calc(filter_ms: float | None, scan_ms: float | None,
                otype: str | None, point: str | None) -> str:
    L = ["单个通道的响应时间", "=" * 56, ""]
    if otype is None:
        L.append("  认不出输出类型——给 晶体管 / 继电器 / 扩展晶体管 / "
                 "扩展继电器 / 信号板")
        return "\n".join(L)
    f_ms = DEFAULT_FILTER_MS if filter_ms is None else filter_ms
    s_ms = 0.0 if scan_ms is None else scan_ms
    off = out_delay_us(otype, point or "")
    on = out_on_us(otype, point or "")

    L.append(f"  输出类型  {OTYPE_ZH.get(otype, otype)}"
             + (f"，输出点 {point}" if point else ""))
    L.append("")
    L.append("  三段：")
    L.append(f"    A 输入硬件延时（滤波）  {_fmt_ms(f_ms)}")
    if scan_ms is None:
        L.append("    B CPU 内部处理          没给扫描周期，按 0 计")
    else:
        L.append(f"    B CPU 内部处理          {_fmt_ms(s_ms)}")
    if off is None:
        L.append(f"    C 输出硬件延时          最长 {RELAY_MS:g} ms（继电器，"
                 f"官方只给这一个数）")
    else:
        L.append(f"    C 输出硬件延时          {off:g} μs（ON→OFF）"
                 f" / {on:g} μs（OFF→ON）")
    L.append("")
    L.append(f"  合计（取 ON→OFF 最坏方向）  "
             f"{_fmt_ms(total_ms(f_ms, s_ms, otype, point or ''))}")
    L.append("")

    if otype == "cpu_t" and (point or "") not in FAST_POINTS:
        L.append(f"  注意：{point or '该点'} 不在 Q0.0 到 Q0.3 里，"
                 f"输出延时是 {CPU_SLOW_OFF:g} μs 而不是 {CPU_FAST_OFF:.1f} μs。")
        L.append("")
    L.append("  想再快，四条路（官方给的对策）：")
    for name, why in FAST_METHODS:
        L.append(f"    · {_pad(name, 24)}{why}")
    return "\n".join(L)


def render_map() -> str:
    L = ["数字量响应时间与抑制回路总账", "=" * 56, ""]

    L.append("响应时间由三段组成（官方原话的 A、B、C）：")
    L.append("  A 输入硬件延时——从信号变化到刷新输入映像区能识别到的时间，")
    L.append(f"    也就是该点的输入滤波时间，系统块里设，缺省 {DEFAULT_FILTER_MS:g} ms")
    L.append("  B CPU 内部处理——读输入、跑程序、写输出，约等于一个扫描周期")
    L.append("  C 输出硬件延时——从输出缓冲区变化到输出点真实电平变化")
    L.append("  外部器件（中间继电器动作时间等）官方明确不在这三段里")
    L.append("")

    L.append("表1 CPU 输出硬件延时：")
    L.append(f"  24V DC 晶体管  OFF→ON   {CPU_FAST_ON:g} μs（Qa.0~Qa.3）"
             f" / {CPU_SLOW_ON:g} μs（其他）")
    L.append(f"                ON→OFF   {CPU_FAST_OFF:g} μs（Qa.0~Qa.3）"
             f" / {CPU_SLOW_OFF:g} μs（其他）")
    L.append(f"  继电器         开关     最长 {RELAY_MS:g} ms（不分方向）")
    L.append("")

    L.append("表2 扩展模块输出硬件延时：")
    L.append(f"  24V DC 晶体管  OFF→ON   {EXT_ON:g} μs")
    L.append(f"                ON→OFF   {EXT_OFF:g} μs")
    L.append(f"  继电器         开关     最长 {RELAY_MS:g} ms")
    L.append("")

    L.append("表3 数字量信号板 DT04 输出硬件延时：")
    L.append(f"  24V DC 晶体管  OFF→ON   {SB_ON:g} μs")
    L.append(f"                ON→OFF   {SB_OFF:g} μs")
    L.append("")

    L.append("四条快速响应对策（官方给的）：")
    for name, why in FAST_METHODS:
        L.append(f"  · {_pad(name, 24)}{why}")
    L.append("  官方还有一句：为一个毫秒级响应的信号选 500 μs 输出延时的硬件，")
    L.append("  显然是不合理的——先看瓶颈在哪一段，别一上来就换 CPU")
    L.append("")

    L.append("输出抑制回路（驱动感性负载才用得上）：")
    for x in INHIBIT_RULES:
        L.append(f"  · {x}")
    L.append("  所以：晶体管一般不用外加，继电器基本都要外加")
    L.append("")

    L.append("模拟量输出的稳定时间（官方只给了这两张是文字的表，单位 μs）：")
    for (kind, cond), us in AQ_STABLE.items():
        L.append(f"  {_pad(kind, 5)}{_pad(cond, 6)}{us:g} μs（新值的 95%）")
    L.append("  适用模块：AQ02 / AQ04 / AM03 / AM06 与 AQ01 信号板，两表数值相同")
    L.append("")

    L.append("本包不判的三件事：")
    L.append("  · 模拟量输入的阶跃响应、采样时间、热电偶与热电阻更新时间"
             "——官方那几张是图")
    L.append("  · 抑制电路的具体元件参数——官方只给电路图，不给数值")
    L.append("  · 外部器件（中间继电器、传感器）的延时")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["信号", "输入滤波", "输出类型", "输出点", "要求ms", "负载", "抑制"]

_DEMO_ROWS = [
    ["启动按钮", "6.4", "晶体管", "Q0.0", "2", "阻性", ""],
    ["气缸到位", "6.4", "晶体管", "Q0.4", "0.1", "感性", "无"],
    ["报警灯", "6.4", "继电器", "Q0.5", "5", "阻性", ""],
    ["电磁阀", "6.4", "继电器", "Q0.6", "15", "感性", "无"],
    ["扫描受限", "0.2", "晶体管", "Q0.0", "5", "阻性", ""],
    ["余量不足", "1", "晶体管", "Q0.1", "15", "阻性", ""],
    ["计数脉冲", "6.4", "信号板", "Q0.7", "0.02", "阻性", ""],
    ["扩展输出", "12.8", "扩展晶体管", "Q1.0", "0.5", "感性", "无"],
    ["编码器", "6.4", "模拟量", "AQW0", "1", "", ""],
    ["备用", "6.4", "晶体管", "X0.0", "10", "", ""],
]


def _csv() -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(_DEMO_COLS)
    for r in _DEMO_ROWS:
        wr.writerow(r)
    return buf.getvalue()


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="数字量响应时间预算与抑制回路核对"
                                             "（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例响应表 CSV")
    sub.add_parser("map", help="打印三张延时表、快速对策与抑制回路规则")

    ca = sub.add_parser("calc", help="算单个通道的响应时间")
    ca.add_argument("--filter", default="", help="输入滤波，如 6.4 或 200us")
    ca.add_argument("--scan", default="", help="扫描周期，如 10")
    ca.add_argument("--out", default="", help="输出类型，如 晶体管")
    ca.add_argument("--point", default="", help="输出点，如 Q0.0")

    k = sub.add_parser("check", help="核对响应表 CSV")
    k.add_argument("path", help="响应表 CSV")
    k.add_argument("--scan", default="", help="扫描周期（毫秒），如 10")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上总账")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        print(render_calc(
            parse_ms(args.filter) if args.filter else None,
            parse_ms(args.scan) if args.scan else None,
            parse_otype(args.out) if args.out else None,
            parse_point(args.point) if args.point else "",
        ))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    scan_ms = parse_ms(args.scan) if args.scan else None

    findings, blind = check(rows, scan_ms)

    if args.json:
        print(json.dumps({
            "rows": rows, "scan_ms": scan_ms,
            "findings": findings, "blind": blind,
            "boundary": BOUNDARY, "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows, scan_ms))
        if args.map:
            print()
            print(render_map())

    if any(x["severity"] in ("ERROR", "WARN") for x in findings):
        return 1
    return 2 if blind else 0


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
