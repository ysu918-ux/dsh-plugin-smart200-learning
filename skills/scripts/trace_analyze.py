#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace_analyze —— Trace 导出 CSV 的离线分析（不连 PLC、不开软件）。

为什么要单独做
--------------
Trace 的界面能看波形，但**看波形不等于能回答"这段数据可不可信"**。现场真正要判的是：

  * 采样间隔是不是均匀？中间有没有掉一大段（缓冲溢出 / 通讯中断 / CPU 被中断抢占）？
  * 时间戳有没有倒退或重复（拼接两次记录、导出时排序错）？
  * 某个通道是不是整列空、或者一直是常数（探针没接、变量没赋值）？
  * 数字量翻转了多少次、有没有"抖"（一个采样周期内来回跳）？

这些都能离线算，而且**算出来是证据、看波形只是印象**。本工具只做这一步：
把 CSV 变成"发现 + 依据"，不画图、不猜工艺。

三条边界（先说清楚，别指望它做不到的事）
----------------------------------------
1. **没有真实导出文件可对**：本机没有 Trace 导出样本，列名/编码/分隔符按常见形态兼容
   （UTF-8/GBK/UTF-16、逗号/分号/制表符、带 BOM）。所以先用 `probe` 看它认出了什么，
   认错了就用 `--time-col` / `--value-cols` 手工指定。**别跳过 probe 直接下结论。**
2. **不做工艺判断**：它不会说"这个压力波动是故障"。它只说"这一列在 3.412 s 处缺了 12 个点"。
3. **不替代 Trace 本身**：1 ms 周期、存储卡轨迹这些能力边界见 `references/official-techniques.md` §6，
   本工具只分析**已经导出到手**的数据。

用法
----
    python scripts/trace_analyze.py probe  trace.csv
    python scripts/trace_analyze.py analyze trace.csv --json
    python scripts/trace_analyze.py analyze trace.csv --time-col 时间 --value-cols 启动,电机 --time-unit ms
    python scripts/trace_analyze.py demo --out 样例.csv          # 造一份带缺陷的样例练手

退出码：0 数据没有 error 级问题 / 1 有 error（缺值、时间倒退、通道全空）/ 2 参数或格式问题。
`--strict` 时 warn 也算 1。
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
import statistics
import sys
from datetime import datetime
from pathlib import Path

VERSION = "1.0.0"

# 时间列的候选表头（小写比较，含中文与英文常见写法）
TIME_HINTS = ("时间", "时刻", "时间戳", "time", "timestamp", "t ", "date")
# 时间单位换算到秒
UNIT_FACTOR = {"s": 1.0, "ms": 1e-3, "us": 1e-6, "µs": 1e-6, "ns": 1e-9}

DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S.%f",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%H:%M:%S.%f",
    "%H:%M:%S",
)


# --------------------------------------------------------------------------- #
# 读表：编码 / 分隔符 / 表头都要先认出来，认错就全错
# --------------------------------------------------------------------------- #
def _decode(raw: bytes) -> tuple[str, str]:
    """按 BOM → UTF-8 → GBK 的顺序试。返回 (文本, 编码名)。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def _sniff_delimiter(text: str) -> str:
    """取表头行里出现次数最多的分隔符。都不出现就按单列处理。"""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    counts = {d: first.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def read_table(path: Path, delimiter: str | None = None) -> dict:
    """读成 {text, encoding, delimiter, header, rows}。rows 是 list[list[str]]。"""
    raw = path.read_bytes()
    if not raw.strip():
        raise ValueError("文件是空的")
    text, encoding = _decode(raw)
    delim = delimiter or _sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in reader if any((c or "").strip() for c in r)]
    if not rows:
        raise ValueError("没有可读的行")
    header = [(c or "").strip() for c in rows[0]]
    return {"text": text, "encoding": encoding, "delimiter": delim,
            "header": header, "rows": rows[1:]}


def pick_time_col(header: list[str], explicit: str | None) -> tuple[int | None, str]:
    """返回 (列号, 依据)。依据要写进报告，否则用户不知道凭什么这么选。"""
    if explicit:
        for i, h in enumerate(header):
            if h == explicit or h.lower() == explicit.lower():
                return i, f"按 --time-col 指定（{explicit}）"
        # 允许给列号，按「第几列」数（人从 1 数），不是从 0 数
        if explicit.isdigit():
            i = int(explicit) - 1
            if 0 <= i < len(header):
                return i, f"按 --time-col 列号指定（第 {i + 1} 列「{header[i]}」）"
            return None, f"--time-col 列号 {explicit} 超出范围（共 {len(header)} 列）"
        return None, f"--time-col 给的 {explicit!r} 不在表头里"
    for i, h in enumerate(header):
        low = h.lower()
        if any(k in low for k in TIME_HINTS):
            return i, f"按表头关键词认出「{h}」"
    if header:
        return 0, "没有时间列关键词，默认用第 1 列（请用 --time-col 确认）"
    return None, "没有表头"


# --------------------------------------------------------------------------- #
# 时间解析：绝对时间与相对计数都要吃，但要如实报告"我是怎么理解的"
# --------------------------------------------------------------------------- #
def parse_time(cell: str, unit: str) -> tuple[float | None, str]:
    """返回 (秒, 类型)。类型是 datetime / numeric / bad。"""
    s = (cell or "").strip()
    if not s:
        return None, "bad"
    for fmt in DATETIME_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.timestamp(), "datetime"
        except ValueError:
            continue
    try:
        num = float(s.replace(",", "."))
    except ValueError:
        return None, "bad"
    return num * UNIT_FACTOR.get(unit, 1e-3), "numeric"


def _num(cell: str) -> float | None:
    s = (cell or "").strip()
    if not s:
        return None
    for cand in (s, s.replace(",", ".")):
        try:
            return float(cand)
        except ValueError:
            continue
    low = s.lower()
    if low in ("true", "on", "是"):
        return 1.0
    if low in ("false", "off", "否"):
        return 0.0
    return None


# --------------------------------------------------------------------------- #
# 采样模式：MAIN 周期本来就不固定，这决定了"缺口"该不该报警
# --------------------------------------------------------------------------- #
FIXED_PERIODS_S = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0)


def infer_mode(median: float, jitter_ratio: float | None) -> tuple[str, str]:
    """从数据形态猜采样模式。返回 (mode, 依据)。

    **猜错后果很实在**：把 MAIN 周期采的数据当固定周期，扫描周期一波动就会满屏
    "采样缺口"；反过来把固定周期当 MAIN，真丢数据也会被放过。所以猜完要写在报告里，
    并且允许 `--mode` 覆盖。
    """
    if median <= 0:
        return "unknown", "中位间隔为 0，判不了"
    for want in FIXED_PERIODS_S:
        if abs(median - want) / want <= 0.02:
            j = jitter_ratio or 0.0
            if j <= 0.3:
                return "fixed", (f"中位间隔 {median * 1000:.3f} ms 落在常见固定周期上，"
                                 f"抖动 {j * 100:.1f}%")
            return "main", (f"中位间隔接近 {want * 1000:.0f} ms，但抖动达 {j * 100:.1f}%，"
                            "更像 MAIN 周期")
    return "main", f"中位间隔 {median * 1000:.3f} ms 不是常见固定周期，按 MAIN 周期处理"


# --------------------------------------------------------------------------- #
# 分析
# --------------------------------------------------------------------------- #
def analyze(path: Path, *, time_col: str | None = None,
            value_cols: list[str] | None = None, unit: str = "ms",
            gap_factor: float = 2.0, max_edges: int = 20,
            max_listed: int = 5, mode: str = "auto") -> dict:
    table = read_table(path)
    header, rows = table["header"], table["rows"]
    findings: list[dict] = []

    def add(level: str, code: str, title: str, detail: str = "",
            basis: str = "observed") -> None:
        findings.append({"level": level, "code": code, "title": title,
                         "detail": detail, "basis": basis})

    ti, why = pick_time_col(header, time_col)
    if ti is None:
        add("error", "no_time_col", "找不到时间列", why)
        return {"tool_version": VERSION, "file": str(path), "header": header,
                "rows": len(rows), "findings": findings, "channels": [],
                "time": {}, "status": "failed"}

    # ---- 时间轴 ---------------------------------------------------------- #
    times: list[float] = []
    kinds: dict[str, int] = {}
    bad_time = 0
    bad_rows: list[int] = []
    for idx, r in enumerate(rows, start=2):       # 第 1 行是表头
        cell = r[ti] if ti < len(r) else ""
        t, kind = parse_time(cell, unit)
        kinds[kind] = kinds.get(kind, 0) + 1
        if t is None:
            bad_time += 1
            if len(bad_rows) < max_listed:
                bad_rows.append(idx)
            continue
        times.append(t)

    if bad_time:
        add("error", "time_bad", f"{bad_time} 行的时间无法解析",
            f"行号示例：{bad_rows}；表头「{header[ti]}」的值形如 "
            f"{rows[0][ti] if rows and ti < len(rows[0]) else '?'!r}。"
            "若是相对计数，用 --time-unit 指定 ms/s/us。")
    if len(times) < 2:
        add("error", "too_few", "有效时间点少于 2 个，算不出采样间隔",
            f"解析成功 {len(times)} 行")
        return {"tool_version": VERSION, "file": str(path), "header": header,
                "rows": len(rows), "findings": findings, "channels": [],
                "time": {"parsed": len(times)}, "status": "failed"}

    kind = max(kinds, key=lambda k: kinds[k])
    deltas = [b - a for a, b in zip(times, times[1:])]
    backwards = [(i + 2, d) for i, d in enumerate(deltas) if d < 0]
    dup = sum(1 for d in deltas if d == 0)
    positive = [d for d in deltas if d > 0]
    median = statistics.median(positive) if positive else 0.0
    span = times[-1] - times[0]

    time_info = {
        "column": header[ti], "column_index": ti, "why": why,
        "kind": kind, "unit": unit if kind == "numeric" else "datetime",
        "parsed": len(times), "span_s": round(span, 6),
        "dt_min_s": round(min(positive), 9) if positive else None,
        "dt_median_s": round(median, 9) if positive else None,
        "dt_max_s": round(max(positive), 9) if positive else None,
        "dt_mean_s": round(statistics.fmean(positive), 9) if positive else None,
        "backwards": len(backwards), "duplicates": dup,
    }

    if kind == "numeric":
        add("info", "time_unit_assumed",
            f"时间列按相对计数理解，单位 {unit}（中位间隔 {median * 1000:.3f} ms）",
            "如果是绝对时间或别的单位，用 --time-unit s/ms/us 重跑。",
            basis="inferred")
    if backwards:
        add("error", "time_backwards",
            f"时间戳倒退 {len(backwards)} 处",
            "首次出现在第 " + str(backwards[0][0]) + " 行，Δ="
            + f"{backwards[0][1]:.6f} s。常见原因：两次记录拼接、导出排序错、CPU 时钟被改。")
    if dup:
        add("warn", "time_duplicate", f"时间戳重复 {dup} 处",
            "同一时刻多个采样：可能是多通道分批写入，也可能是导出把重复行带进来了。")

    # ---- 采样间隔 -------------------------------------------------------- #
    if median > 0:
        threshold = median * gap_factor
        gaps = [(i + 2, d) for i, d in enumerate(deltas) if d > threshold]
        in_band = [d for d in positive if d <= threshold]
        spread = (max(abs((d - median) / median) for d in in_band)
                  if in_band else 0.0)

        # 先判模式：MAIN 周期采的样本本来就不等间隔，"缺口"可能只是扫描变长。
        if mode == "auto":
            guessed, mode_why = infer_mode(median, spread)
            mode_used = guessed
        else:
            mode_used, mode_why = mode, "按 --mode 指定"
        time_info.update({"gap_threshold_s": round(threshold, 9),
                          "gaps": len(gaps), "mode": mode_used,
                          "mode_why": mode_why,
                          "jitter_max_ratio": round(spread, 4)})

        if mode_used == "main":
            add("info", "sampling_mode_main",
                "按 MAIN 周期采样理解：间隔本来就不固定",
                f"{mode_why}。所以下面的间隔波动与缺口**不能直接当丢数据**——"
                "扫描周期会被中断、通信、指令数影响。要确认是否真丢，"
                "得看缺口是否与 CPU 诊断缓冲里的中断/通信事件对得上。",
                basis="inferred")
        elif mode_used == "fixed":
            add("info", "sampling_mode_fixed",
                "按固定周期采样理解（1 ms 或 IRT 周期）",
                f"{mode_why}。这种模式下间隔应该稳定，出现大缺口更可能是真丢了数据。",
                basis="inferred")

        if gaps:
            worst = max(gaps, key=lambda x: x[1])
            level = "info" if mode_used == "main" else "warn"
            add(level, "sampling_gap",
                f"采样间隔超阈值 {len(gaps)} 处（阈值 {threshold * 1000:.3f} ms）",
                f"最大一处 Δ={worst[1] * 1000:.3f} ms，约 {worst[1] / median:.1f} 个周期，"
                f"出现在第 {worst[0]} 行。前 {min(max_listed, len(gaps))} 处行号："
                f"{[g[0] for g in gaps[:max_listed]]}。"
                + ("MAIN 周期模式下这多半是扫描周期变长，不是丢数据；"
                   if mode_used == "main" else
                   "固定周期模式下这更像真的丢了采样，常见于 Trace 缓冲溢出、"
                   "通讯中断或 CPU 被高优先级中断长时间占用——")
                + "具体原因本工具判不了，要结合 CPU 诊断缓冲与程序里的中断配置看。",
                basis="observed")

        if spread > 0.2 and mode_used != "main":
            add("warn", "sampling_jitter",
                f"采样周期抖动最大 {spread * 100:.1f}%（未到缺口阈值）",
                "周期本身在变。做微分、算速度、算流量之前先确认这是不是允许的，"
                "这类算法对周期抖动很敏感。")

    # ---- 通道 ------------------------------------------------------------ #
    picked = value_cols or [h for i, h in enumerate(header) if i != ti]
    channels: list[dict] = []
    for name in picked:
        if name not in header:
            add("warn", "channel_missing", f"表里没有通道「{name}」",
                f"实际表头：{header}")
            continue
        ci = header.index(name)
        raw_cells = [(r[ci] if ci < len(r) else "") for r in rows]
        values: list[float | None] = []
        non_numeric = 0
        for cell in raw_cells:
            v = _num(cell)
            if v is None and (cell or "").strip():
                non_numeric += 1
            values.append(v)

        empty = sum(1 for c in raw_cells if not (c or "").strip())
        valid = [v for v in values if v is not None]
        ch = {"name": name, "samples": len(raw_cells), "empty": empty,
              "non_numeric": non_numeric, "valid": len(valid)}
        if not valid:
            add("error", "channel_all_empty", f"通道「{name}」整列没有有效值",
                f"空单元格 {empty} 个、非数字 {non_numeric} 个。"
                "常见于探针没接、变量没赋值、或导出的列对错了。")
            ch["kind"] = "empty"
            channels.append(ch)
            continue
        if empty:
            add("warn", "channel_partial_empty", f"通道「{name}」缺 {empty} 个采样",
                f"占 {empty / len(raw_cells) * 100:.1f}%。缺值不能当 0，画趋势时要断线。")
        if non_numeric:
            add("warn", "channel_non_numeric", f"通道「{name}」有 {non_numeric} 个非数字单元格",
                "已被跳过；如果是布尔写法（TRUE/FALSE、是/否）本工具能认，其余要人工看。")

        distinct = sorted(set(valid))
        ch.update({"min": min(valid), "max": max(valid),
                   "mean": round(statistics.fmean(valid), 6),
                   "distinct": len(distinct),
                   "first": valid[0], "last": valid[-1]})
        is_binary = set(distinct) <= {0.0, 1.0} and len(distinct) <= 2
        ch["kind"] = "binary" if is_binary else "analog"

        if len(distinct) == 1:
            add("info", "channel_constant", f"通道「{name}」全程恒为 {distinct[0]}",
                "要么工况本来没变，要么变量没被写过——结合程序看，别直接当「正常」。")

        if is_binary:
            edges = []
            prev = None
            for (t, v) in zip(times, [x for x in values if x is not None]):
                if prev is not None and v != prev:
                    edges.append({"t_s": round(t, 6), "to": int(v),
                                  "dir": "↑" if v > prev else "↓"})
                prev = v
            ch["edges"] = len(edges)
            ch["edge_list"] = edges[:max_edges]
            if edges and median > 0:
                quick = [b["t_s"] - a["t_s"] for a, b in zip(edges, edges[1:])
                         if b["t_s"] - a["t_s"] < median * 1.5]
                ch["chatter"] = len(quick)
                if quick:
                    add("warn", "edge_chatter",
                        f"通道「{name}」有 {len(quick)} 处翻转间隔小于 1.5 个采样周期",
                        "可能是信号抖动/接触不良，也可能是采样周期太粗导致边沿被「压缩」。"
                        "做计数（如产量、脉冲）前先确认不是抖动。")
        channels.append(ch)

    errors = sum(1 for f in findings if f["level"] == "error")
    warns = sum(1 for f in findings if f["level"] == "warn")
    return {
        "tool_version": VERSION, "file": str(path), "header": header,
        "encoding": table["encoding"], "delimiter": table["delimiter"],
        "rows": len(rows), "time": time_info, "channels": channels,
        "findings": findings,
        "status": "failed" if errors and not channels else
                  ("error" if errors else ("warn" if warns else "ok")),
        "counts": {"error": errors, "warn": warns,
                   "info": sum(1 for f in findings if f["level"] == "info")},
    }


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #
ICON = {"error": "[错误]", "warn": "[注意]", "info": "[信息]"}
BASIS = {"observed": "观测", "inferred": "推断"}


def render(rep: dict) -> str:
    t = rep.get("time") or {}
    lines = [f"文件：{rep['file']}",
             f"编码 {rep.get('encoding', '?')} / 分隔符 {rep.get('delimiter', '?')!r} / "
             f"数据行 {rep['rows']}"]
    if t:
        lines.append(f"时间列：{t.get('column')}（{t.get('why')}）")
        if t.get("kind") == "numeric":
            lines.append(f"        按相对计数，单位 {t.get('unit')}；"
                         f"中位间隔 {(t.get('dt_median_s') or 0) * 1000:.3f} ms，"
                         f"跨度 {t.get('span_s')} s")
        else:
            lines.append(f"        绝对时间；跨度 {t.get('span_s')} s，"
                         f"中位间隔 {(t.get('dt_median_s') or 0) * 1000:.3f} ms")
        if t.get("mode"):
            lines.append(f"        采样模式：{t['mode']}（{t.get('mode_why')}）")
        lines.append(f"        间隔 min/median/max = "
                     f"{(t.get('dt_min_s') or 0) * 1000:.3f} / "
                     f"{(t.get('dt_median_s') or 0) * 1000:.3f} / "
                     f"{(t.get('dt_max_s') or 0) * 1000:.3f} ms")
    lines.append("")
    if rep.get("findings"):
        for f in rep["findings"]:
            tag = BASIS.get(f["basis"], f["basis"])
            lines.append(f"{ICON.get(f['level'], '[信息]')} {f['title']}〔{tag}〕")
            if f["detail"]:
                lines.append(f"        {f['detail']}")
    else:
        lines.append("没有发现异常（这只说明数据形态正常，不代表工况正常）。")
    if rep.get("channels"):
        lines.append("")
        lines.append("通道：")
        for c in rep["channels"]:
            if c["kind"] == "empty":
                lines.append(f"  {c['name']:<16} 整列无有效值")
                continue
            extra = (f"翻转 {c['edges']} 次" + (f"（抖 {c['chatter']}）" if c.get("chatter") else "")
                     if c["kind"] == "binary" else
                     f"min {c['min']} / max {c['max']} / mean {c['mean']}")
            lines.append(f"  {c['name']:<16} {c['kind']:<6} {extra}")
    lines.append("")
    c = rep.get("counts") or {}
    lines.append(f"==> 错误 {c.get('error', 0)} / 注意 {c.get('warn', 0)} / "
                 f"信息 {c.get('info', 0)}")
    # 这条提醒不能省：Trace 里选错数据类型，导出的数就是错的，而"错的数"看起来很正常。
    lines.append("提示：数值明显偏大且全是整数时，先回 Trace 核对数据类型"
                 "（VD 可能被当 DWORD 导出、VW 可能被当 WORD 导出）。")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 样例：造一份"有缺陷"的 CSV，让用户先拿它试手，也给测试用
# --------------------------------------------------------------------------- #
def demo_csv() -> str:
    """故意做出四类缺陷：缺值、缺口、时间重复、数字量抖动。"""
    lines = ["时间(ms),启动,电机,温度"]
    t = 0
    for i in range(200):
        t += 1
        if i == 60:            # 缺口：跳过 40 个周期
            t += 40
        start = 1 if 20 <= i < 150 else 0
        if 100 <= i <= 104:    # 抖动：电机在 5 个周期内来回跳
            motor = i % 2
        else:
            motor = 1 if i >= 20 else 0
        temp = "" if i in (30, 31, 32) else f"{25 + i * 0.01:.2f}"
        if i == 120:           # 时间重复
            t -= 1
        lines.append(f"{t},{start},{motor},{temp}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="trace_analyze",
        description="Trace 导出 CSV 的离线分析（缺值/缺口/时间异常/翻转与抖动）")
    ap.add_argument("--version", action="version", version=f"trace_analyze {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("probe", help="先看它认出了哪些列（认错就手工指定）")
    p1.add_argument("csv", help="Trace 导出的 CSV（时间戳 + 变量列）")
    p1.add_argument("--delimiter", help="CSV 分隔符，默认逗号")
    p1.add_argument("--json", action="store_true")

    p2 = sub.add_parser("analyze", help="完整分析")
    p2.add_argument("csv", help="Trace 导出的 CSV（时间戳 + 变量列）")
    p2.add_argument("--time-col", help="时间列名或列号（默认按表头关键词猜）")
    p2.add_argument("--value-cols", help="只看这些通道，逗号分隔")
    p2.add_argument("--time-unit", default="ms", choices=list(UNIT_FACTOR),
                    help="时间列是相对计数时的单位，默认 ms")
    p2.add_argument("--gap-factor", type=float, default=2.0,
                    help="间隔超过中位数的多少倍算缺口，默认 2.0")
    p2.add_argument("--mode", default="auto", choices=("auto", "main", "fixed"),
                    help="采样模式：main（扫描周期，间隔本来不固定）/ fixed（1 ms 或 IRT）/ auto")
    p2.add_argument("--max-edges", type=int, default=20, help="最多输出多少条边，默认 20")
    p2.add_argument("--delimiter", help="CSV 分隔符，默认逗号")
    p2.add_argument("--strict", action="store_true", help="warn 也算失败（退出码 1）")
    p2.add_argument("--json", action="store_true")

    p3 = sub.add_parser("demo", help="生成一份带缺陷的样例 CSV")
    p3.add_argument("--out", required=True, help="输出文件路径")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(demo_csv(), encoding="utf-8-sig")
        print(f"已生成 {out}（含缺口、缺值、时间重复、数字量抖动四类缺陷）")
        return 0

    path = Path(args.csv)
    if not path.exists():
        print(f"文件不存在：{path}", file=sys.stderr)
        return 2

    if args.cmd == "probe":
        try:
            table = read_table(path, getattr(args, "delimiter", None))
        except (ValueError, OSError) as exc:
            print(f"读不了：{exc}", file=sys.stderr)
            return 2
        ti, why = pick_time_col(table["header"], None)
        info = {"file": str(path), "encoding": table["encoding"],
                "delimiter": table["delimiter"], "columns": table["header"],
                "rows": len(table["rows"]),
                "time_col": table["header"][ti] if ti is not None else None,
                "time_col_why": why,
                "first_row": table["rows"][0] if table["rows"] else [],
                "last_row": table["rows"][-1] if table["rows"] else []}
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(f"文件：{path}")
            print(f"编码 {table['encoding']} / 分隔符 {table['delimiter']!r} / "
                  f"数据行 {len(table['rows'])}")
            print(f"列（{len(table['header'])}）：{table['header']}")
            print(f"时间列：{info['time_col']}（{why}）")
            print(f"首行：{info['first_row']}")
            print(f"末行：{info['last_row']}")
            print("\n列认错了就重跑 analyze，加 --time-col / --value-cols 指定。")
        return 0

    try:
        rep = analyze(path, time_col=args.time_col,
                      value_cols=[c.strip() for c in args.value_cols.split(",")] if args.value_cols else None,
                      unit=args.time_unit, gap_factor=args.gap_factor,
                      max_edges=args.max_edges, mode=args.mode)
    except (ValueError, OSError) as exc:
        print(f"读不了：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))

    counts = rep.get("counts") or {}
    if counts.get("error"):
        return 1
    if args.strict and counts.get("warn"):
        return 1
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
