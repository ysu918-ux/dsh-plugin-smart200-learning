#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace_cfg_check.py — G2 Trace 组态核算（离线）。

一句话：`trace_analyze.py` 管**导出之后的数据**，这一版管**采集之前的组态**。

`references/trace-analysis.md` §5 边界里写着：「1 ms 周期、存储卡轨迹、预触发
这些能力边界仍在官方那一侧」——而 `official-techniques.md` §6 其实已经把全部
数字记下来了（128 / 4 / 32、32768、0.5%、999、1000 次、5 秒、SMB929~SMB936）。
**散文齐了、工具零个**：`grep -rln "32768|预触发|TRACE.S7S" scripts/` 在
v5.45.0 上是空的。这一版补的就是这层算术。

钉六类事：

1. **容量是三层，不是一个数**。工程里能加 **128** 个轨迹、能下载到 PLC 的
   只有 **4** 个（任务 0~3）、每轨迹 **32** 个信号。所以「同时记录多少变量」
   = 4 × 32 = **128 个信号**，**不是** 128 × 32 = 4096。三层混着说，
   回答就会差 32 倍。
2. **预触发会让记录变短，这不是 bug**。官方例子：记录长度 20、预触发 5。
   激活后过 50 个点才触发 → 实得 20；只过 2 个点就触发 → 实得 **17**。
   公式是 `min(预触发, 已采点数) + (记录长度 − 预触发)`。
   排偶发故障时预触发留不够，最想看的那段反而没采到。
3. **时长能自己算，但三种模式的公式不同**：1 ms 周期 = 点数 × 1 ms；
   MAIN 周期 = 点数 × 记录频率 × 扫描周期；IRT = 点数 × 记录频率 × IRT 周期。
   所以「1 ms 采满 32768 点」是 **32.768 s**，「10 ms 采满」才 **5.46 min**。
   想记更久只能降采样率或改存储卡。
4. **版本阶梯是三级，不是两级**：**V2.x 与 V3.0 根本没有 Trace**（G2 V3.1 才新增）、
   **V3.1/V3.2 有 Trace**、**V3.3 才加 1 ms 采样 / 2D 合成 / 存储卡轨迹 /
   自动重复激活**。在 V3.2 上配 1 ms 采样不是「采不准」，是**这个功能不存在**。
5. **存储卡轨迹是另一套规则**：只在**条件触发**时可配、**只能下到任务 0 或 1**、
   测量数量 **1~999**、卡总容量留 **0.5%** 安全区、文件在 `TRACE.S7S\\`、
   建议不超过 **1000** 次激活、停止后**等 5 秒**再拔卡。
   「工程里能存卡里的数据」是错的——**工程只存配置，数据在卡上**。
6. **地址形状决定可选类型**，选错图上的数就是错的：`V0.0`→BOOL、`VB0`→BYTE、
   `VW0`→WORD/INT、`VD0`→DWORD/DINT/REAL、`T`/`C`→BOOL/WORD、`HC`→DWORD。
   把 REAL 当 DWORD 看会得到一个巨大的整数。

它查这些（T 系列，共 11 条）：
  T0  ERROR  数值认不出（点数/信号数/测量数写了非数字）
  T1  ERROR  工程里的轨迹数超过 128
  T2  ERROR  任务号不在 0~3，或同一个任务下挂了多个轨迹
  T3  ERROR  单个轨迹的信号数超过 32（或登记的信号数与明细条数不一致）
  T4  ERROR  已下载轨迹的信号总数超过 128（4 任务 × 32 信号）
  T5  ERROR  记录长度不在 1~32768
  T6  ERROR  预触发大于记录长度；WARN 预触发等于记录长度（触发后一个点都不剩）
  T7  ERROR  版本前提不满足（V2.x/V3.0 没有 Trace；1 ms/2D/存储卡要 V3.3；IRT 要已组态）
  T8  ERROR  存储卡轨迹规则（只能任务 0/1、测量数 1~999、必须条件触发）
  T9  ERROR  2D 合成规则（BOOL 不能作 X 轴、不能跨轨迹合成）
  T10 ERROR  数据类型与地址形状不符（V0.0 选了 WORD、VB0 选了 REAL 之类）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python trace_cfg_check.py map
  python trace_cfg_check.py calc --mode 1ms --points 32768
  python trace_cfg_check.py calc --mode main --points 2000 --freq 5 --scan 10
  python trace_cfg_check.py pre  --points 20 --pre 5 --at 2
  python trace_cfg_check.py demo
  python trace_cfg_check.py check 轨迹表.csv [--scan 10] [--irt 2] [--json]

轨迹表 CSV 列（一行一个轨迹）：
  轨迹,任务号,信号数,记录长度,预触发,采样模式,记录频率,IRT组态,触发方式,固件,存储卡,测量数量,2D合成,X轴类型,信号明细

  任务号    0~3，留空表示还没下载到 PLC
  采样模式  main / irt / 1ms（也认「MAIN 周期」「1 ms 周期」）
  记录频率  每隔多少个 MAIN 周期（或 IRT 周期）采一次，留空按 1
  IRT组态   是/否（IRT 模式必须先组态 IRT 轴）
  触发方式  条件触发 / 立即
  固件      V2.8 / V3.0 / V3.1 / V3.2 / V3.3
  测量数量  存储卡轨迹每次触发算一次测量，1~999
  X轴类型   时间 / BOOL / WORD / ... 或「别的轨迹名.地址」
  信号明细  V0.0:BOOL;VW10:INT;VD20:REAL（分号分隔）

来源：容量三层（128/4/32）、最大记录长度 32768、三种采样周期与 IRT 采样时间公式、
预触发的两个官方例子、存储卡轨迹全部限制（任务 0/1、1~999、0.5%、TRACE.S7S、
1000 次、5 秒）、2D 合成限制、数据类型与地址形状对照表，全部取自官方
《S7-200 SMART G2 轨迹（Trace）》（2026-11-03 更新）；
「V3.3 才增强 1 ms / 2D / 存储卡 / 自动重复激活」与「V3.1 新增 Trace」取自同页
正文与包内 `official-techniques.md` §6。**本工具只做算术与一致性核对，不引入新数字。**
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
MAX_TRACES = 128        # 一个工程里能添加的轨迹数
TASK_IDS = (0, 1, 2, 3)  # 可下载的任务号
MAX_SIGNALS = 32        # 每个轨迹能组态的信号数
MAX_POINTS = 32768      # 最大记录长度（一个信号一次采样算一个点）
MIN_POINTS = 1

# 存储卡轨迹
CARD_TASKS = (0, 1)     # 只能下载至任务 0 或任务 1
CARD_MEAS_MIN, CARD_MEAS_MAX = 1, 999
CARD_RESERVE_PCT = 0.5  # 卡总容量的安全预留
CARD_SUBDIR = "TRACE.S7S"
CARD_MAX_ACTIVATIONS = 1000
PULL_WAIT_S = 5

# 版本阶梯：Trace 是 G2 V3.1 新增；V3.3 才加四项增强
FW_TRACE_MIN = (3, 1)
FW_V33 = (3, 3)
V33_FEATURES = ["1 ms 采样周期", "2D 合成模式", "存储卡中的轨迹", "自动重复激活"]

# 地址形状 → 可选数据类型（官方 2.2.1 对照表）
SHAPE_TYPES = {
    "bit": {"BOOL"},
    "byte": {"BYTE"},
    "word": {"WORD", "INT"},
    "dword": {"DWORD", "DINT", "REAL"},
    "timer": {"BOOL", "WORD"},
    "counter": {"BOOL", "WORD"},
    "hsc": {"DWORD"},
}
SHAPE_NAME = {
    "bit": "位地址", "byte": "字节地址", "word": "字地址",
    "dword": "双字地址", "timer": "定时器", "counter": "计数器",
    "hsc": "高速计数器",
}

BOUNDARY = [
    "算的是组态算术：按你抄进来的点数、预触发、周期算出「应该记多久、"
    "实际能得几个点」，不判断现场是否真按这个周期采到——扫描变长、通信占 CPU、"
    "中断优先级都会让实际记录比算出来的差",
    "轨迹组态离线读不到（`.smart` 的 zlib 明文里没有轨迹这一层），"
    "表必须人工从「轨迹 → 采样&触发」抄过来，工具不猜",
    "「需要的内存」本包不估：官方原文是「由系统根据变量类型、数量、"
    "最大记录长度和测量次数计算」，没给公式，所以以软件显示的数值为准",
    "MAIN 周期下的时长是推算不是官方公式：官方只说「记录频率 = 每隔多少个 "
    "MAIN 周期执行一次」，点数 × 频率 × 扫描周期 这个乘法是照着这句话推的；"
    "扫描周期本身在波动，所以算出来的是标称值",
    "IRT 周期的值来自 IRT 组态，本包不解析 IRT 轴，只按你给的值算；"
    "官方原文的用词是「采样时间 = IRT 周期 × 采样频率 × 采样点数」，"
    "这里的「采样频率」是倍率（每隔几个 IRT 周期采一次），不是 Hz",
    "不自动启停、不下载上传、不格式化或清卡：轨迹的激活/停止本包只给地址"
    "（`SMB929~SMB936`），实际操作由人在软件里做",
]

CHECK_CODES = ["T0", "T1", "T2", "T3", "T4", "T5",
               "T6", "T7", "T8", "T9", "T10"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


# ---------------------------------------------------------------- 解析
RE_INT = re.compile(r"^[+-]?\d+$")


def parse_int(text: str | None, lo: int | None = None,
              hi: int | None = None, label: str = "数值") -> tuple[int | None, str | None]:
    """解析十进制整数。空值返回 (None, None)。"""
    if text is None:
        return None, None
    s = str(text).strip().replace(" ", "").replace("\u3000", "")
    if s == "":
        return None, None
    if not RE_INT.match(s):
        return None, f"{label}「{text}」认不出——这里要写十进制整数"
    v = int(s)
    if lo is not None and v < lo:
        return None, f"{label}「{text}」小于下限 {lo}"
    if hi is not None and v > hi:
        return None, f"{label}「{text}」大于上限 {hi}"
    return v, None


def parse_bool(text: str | None) -> bool | None:
    """是/否 类字段。空值返回 None。"""
    if text is None:
        return None
    s = str(text).strip().lower().replace(" ", "")
    if s == "":
        return None
    if s in ("是", "y", "yes", "1", "true", "t", "有", "开", "√"):
        return True
    if s in ("否", "n", "no", "0", "false", "f", "无", "关", "×", "-"):
        return False
    return None


def norm_mode(text: str | None) -> str | None:
    """采样模式归一：main / irt / 1ms。"""
    if text is None:
        return None
    s = str(text).strip().lower().replace(" ", "").replace("_", "")
    if s == "":
        return None
    if s in ("main", "main周期", "扫描", "扫描周期", "主周期"):
        return "main"
    if s in ("irt", "irt周期", "等时"):
        return "irt"
    if s in ("1ms", "1ms周期", "1毫秒", "1毫秒周期", "1m"):
        return "1ms"
    return None


def norm_trig(text: str | None) -> str | None:
    """触发方式归一：cond（条件触发）/ imm（立即）/ other。"""
    if text is None:
        return None
    s = str(text).strip().lower().replace(" ", "")
    if s == "":
        return None
    if s in ("条件触发", "条件", "cond", "conditional", "变量触发"):
        return "cond"
    if s in ("立即", "立即触发", "imm", "immediate", "激活即采"):
        return "imm"
    return "other"


def fw_key(text: str | None) -> tuple[int, int] | None:
    """把 V2.8 / V3.3 / V3.3.1 / 3.3 解析成 (主, 次)。认不出返回 None。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "")
    if s == "":
        return None
    m = re.match(r"^V?(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def fw_text(k: tuple[int, int] | None) -> str:
    return "—" if k is None else f"V{k[0]}.{k[1]}"


def fw_has_trace(k: tuple[int, int] | None) -> bool | None:
    if k is None:
        return None
    return k >= FW_TRACE_MIN


def fw_has_v33(k: tuple[int, int] | None) -> bool | None:
    if k is None:
        return None
    return k >= FW_V33


def addr_shape(addr: str) -> str | None:
    """地址 → 形状。认不出返回 None。"""
    s = str(addr).strip().upper().replace(" ", "")
    if s == "":
        return None
    # 高速计数器：HC0~HC5
    if re.match(r"^HC\d{1,2}$", s):
        return "hsc"
    # 定时器 / 计数器：T1 / C1（不带 . 位）
    if re.match(r"^T\d{1,3}$", s):
        return "timer"
    if re.match(r"^C\d{1,3}$", s):
        return "counter"
    # 带 . 位 的地址：V0.0 / I0.0 / Q0.0 / M0.0 / SM0.0
    if re.match(r"^(V|I|Q|M|SM|S|AI|AQ)\d+\.\d$", s):
        return "bit"
    # 字节：VB / IB / QB / MB / SMB / SB
    if re.match(r"^(VB|IB|QB|MB|SMB|SB)\d+$", s):
        return "byte"
    # 字：VW / IW / QW / MW / SMW / AIW / AQW / SW
    if re.match(r"^(VW|IW|QW|MW|SMW|AIW|AQW|SW)\d+$", s):
        return "word"
    # 双字：VD / ID / QD / MD / SMD / AID / AQD / SD
    if re.match(r"^(VD|ID|QD|MD|SMD|AID|AQD|SD)\d+$", s):
        return "dword"
    return None


def parse_signals(text: str | None) -> tuple[list[tuple[str, str]], str | None]:
    """解析「V0.0:BOOL;VW10:INT」形式的信号明细。"""
    if text is None:
        return [], None
    s = str(text).strip()
    if s == "":
        return [], None
    out: list[tuple[str, str]] = []
    for piece in re.split(r"[;；]", s):
        p = piece.strip()
        if not p:
            continue
        if ":" in p:
            addr, typ = p.split(":", 1)
        elif "：" in p:
            addr, typ = p.split("：", 1)
        else:
            return [], (f"信号明细「{p}」缺少数据类型——写成 `VW10:INT` 这样")
        out.append((addr.strip(), typ.strip().upper()))
    return out, None


# ---------------------------------------------------------------- 时长与预触发
def duration_sec(mode: str | None, points: int | None, freq: int | None,
                 scan_ms: float | None, irt_ms: float | None) -> float | None:
    """按三种模式算标称记录时长（秒）。算不出返回 None。"""
    if mode is None or points is None or points < MIN_POINTS:
        return None
    f = freq if freq else 1
    if mode == "1ms":
        return points * 0.001
    if mode == "main":
        if scan_ms is None:
            return None
        return points * f * scan_ms / 1000.0
    if mode == "irt":
        if irt_ms is None:
            return None
        return points * f * irt_ms / 1000.0
    return None


def pre_actual(points: int, pre: int, at: int) -> int:
    """预触发实得点数。

    at = 激活记录后经过多少个测量点才发生触发。
    官方例子：points=20、pre=5、at=50 → 20；at=2 → 17。
    """
    after = max(0, points - pre)
    return min(pre, max(0, at)) + after


def fmt_dur(sec: float | None) -> str:
    if sec is None:
        return "—"
    if sec < 1:
        return f"{sec * 1000:.3f} ms"
    if sec < 60:
        return f"{sec:.3f} s"
    if sec < 3600:
        return f"{sec / 60:.2f} min（{sec:.1f} s）"
    return f"{sec / 3600:.2f} h（{sec / 60:.1f} min）"


# ---------------------------------------------------------------- 读表
COLUMNS = ["轨迹", "任务号", "信号数", "记录长度", "预触发", "采样模式",
           "记录频率", "IRT组态", "触发方式", "固件", "存储卡", "测量数量",
           "2D合成", "X轴类型", "信号明细"]

ALIASES = {
    "轨迹": ["轨迹", "轨迹名", "名称", "trace", "name"],
    "任务号": ["任务号", "任务", "task", "taskid"],
    "信号数": ["信号数", "变量数", "信号数量", "nsig", "signals"],
    "记录长度": ["记录长度", "点数", "最大记录长度", "points", "length"],
    "预触发": ["预触发", "预触发点数", "pretrigger", "pre"],
    "采样模式": ["采样模式", "采样周期", "模式", "mode"],
    "记录频率": ["记录频率", "采样频率", "频率", "freq", "rate"],
    "IRT组态": ["IRT组态", "IRT已组态", "irt", "irtcfg"],
    "触发方式": ["触发方式", "触发", "trigger"],
    "固件": ["固件", "固件版本", "版本", "fw", "firmware"],
    "存储卡": ["存储卡", "存储卡轨迹", "卡", "card", "sdcard"],
    "测量数量": ["测量数量", "测量数", "测量次数", "meas", "measurements"],
    "2D合成": ["2D合成", "2D", "合成", "synth", "xy"],
    "X轴类型": ["X轴类型", "X轴", "xaxis", "x"],
    "信号明细": ["信号明细", "信号", "明细", "signals_detail", "detail"],
}


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "编码认不出——存成 UTF-8 或 GBK"

    sample = text[:4096]
    delim = ","
    for cand in (",", ";", "\t", "|"):
        if sample.count(cand) >= sample.count(delim):
            delim = cand
    if delim == ";":
        return [], ("分隔符是分号，但信号明细也用分号分隔，会串行——"
                    "请把表存成逗号分隔的 CSV")

    rdr = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not rdr.fieldnames:
        return [], "表里没有表头"

    lower = {(f or "").strip().lower(): (f or "").strip() for f in rdr.fieldnames}
    mapping: dict[str, str] = {}
    for key, names in ALIASES.items():
        for n in names:
            if n.lower() in lower:
                mapping[key] = lower[n.lower()]
                break
    missing = [c for c in ("轨迹", "记录长度") if c not in mapping]
    if missing:
        return [], f"缺必需列：{'、'.join(missing)}（表头要有「轨迹」与「记录长度」）"

    rows = []
    for i, r in enumerate(rdr, start=2):
        if not any((v or "").strip() for v in r.values()):
            continue
        rows.append({
            "line": i,
            "trace": (r.get(mapping.get("轨迹", ""), "") or "").strip(),
            "task_raw": (r.get(mapping.get("任务号", ""), "") or "").strip(),
            "nsig_raw": (r.get(mapping.get("信号数", ""), "") or "").strip(),
            "points_raw": (r.get(mapping.get("记录长度", ""), "") or "").strip(),
            "pre_raw": (r.get(mapping.get("预触发", ""), "") or "").strip(),
            "mode_raw": (r.get(mapping.get("采样模式", ""), "") or "").strip(),
            "freq_raw": (r.get(mapping.get("记录频率", ""), "") or "").strip(),
            "irt_raw": (r.get(mapping.get("IRT组态", ""), "") or "").strip(),
            "trig_raw": (r.get(mapping.get("触发方式", ""), "") or "").strip(),
            "fw_raw": (r.get(mapping.get("固件", ""), "") or "").strip(),
            "card_raw": (r.get(mapping.get("存储卡", ""), "") or "").strip(),
            "meas_raw": (r.get(mapping.get("测量数量", ""), "") or "").strip(),
            "synth_raw": (r.get(mapping.get("2D合成", ""), "") or "").strip(),
            "xaxis_raw": (r.get(mapping.get("X轴类型", ""), "") or "").strip(),
            "signals_raw": (r.get(mapping.get("信号明细", ""), "") or "").strip(),
        })
    if not rows:
        return [], "表里一行数据都没有"
    return rows, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], cfg: dict | None = None) -> tuple[list[dict], list[str]]:
    cfg = cfg or {}
    scan_ms = cfg.get("scan")
    irt_ms = cfg.get("irt")
    findings: list[dict] = []
    blind: list[str] = []

    def add(code: str, sev: str, subject: str, msg: str, action: str = ""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    traces = [r["trace"] or f"第{r['line']}行" for r in rows]
    trace_names = set(traces)
    downloaded_nsig = 0
    downloaded_cnt = 0
    used_task: dict[int, list[str]] = {}
    need_scan = False
    need_irt = False
    need_fw = False
    saw_irt_mode = False
    saw_downloaded = False
    saw_signals = False

    for r in rows:
        subj = r["trace"] or f"第{r['line']}行"
        # ---- T0 数值认不出
        nsig, e1 = parse_int(r["nsig_raw"], 0, None, "信号数")
        points, e2 = parse_int(r["points_raw"], None, None, "记录长度")
        pre, e3 = parse_int(r["pre_raw"], 0, None, "预触发")
        freq, e4 = parse_int(r["freq_raw"], 1, None, "记录频率")
        meas, e5 = parse_int(r["meas_raw"], None, None, "测量数量")
        task, e6 = parse_int(r["task_raw"], None, None, "任务号")
        for e in (e1, e2, e3, e4, e5, e6):
            if e:
                add("T0", "ERROR", subj, e, "改成十进制整数；留空表示没填")
        mode = norm_mode(r["mode_raw"])
        trig = norm_trig(r["trig_raw"])
        fw = fw_key(r["fw_raw"])
        card = parse_bool(r["card_raw"])
        synth = parse_bool(r["synth_raw"])
        irt_cfg = parse_bool(r["irt_raw"])
        signals, es = parse_signals(r["signals_raw"])
        if es:
            add("T0", "ERROR", subj, es, "写成 `VW10:INT;VD20:REAL`")

        if r["mode_raw"] and mode is None:
            add("T0", "ERROR", subj,
                f"采样模式「{r['mode_raw']}」认不出——只有 MAIN 周期 / IRT 周期 / 1 ms 周期 三种",
                "写 main / irt / 1ms")
        if r["trig_raw"] and trig is None:
            add("T0", "ERROR", subj,
                f"触发方式「{r['trig_raw']}」认不出", "写「条件触发」或「立即」")
        if r["fw_raw"] and fw is None:
            add("T0", "ERROR", subj, f"固件版本「{r['fw_raw']}」认不出",
                "写 V2.8 / V3.1 / V3.3 这样")

        # ---- T5 记录长度
        if points is not None and not (MIN_POINTS <= points <= MAX_POINTS):
            add("T5", "ERROR", subj,
                f"记录长度 {points} 点超出官方范围 {MIN_POINTS}~{MAX_POINTS}",
                "一个信号一次采样算一个点，官方上限 32768 点")

        # ---- T6 预触发
        if points is not None and pre is not None and 1 <= points <= MAX_POINTS:
            if pre > points:
                add("T6", "ERROR", subj,
                    f"预触发 {pre} 点大于记录长度 {points} 点——"
                    f"预触发比记录长度还多 {pre - points} 点，"
                    f"这个组态在软件里根本配不上",
                    "预触发必须小于记录长度；留 1 点以上给触发后")
            elif pre == points:
                add("T6", "WARN", subj,
                    f"预触发 {pre} 点等于记录长度 {points} 点——触发后 0 个点，"
                    f"采到的全是触发前的数据",
                    "想看到触发之后发生了什么，预触发要留出余量")

        # ---- T3 信号数
        if nsig is not None and nsig > MAX_SIGNALS:
            add("T3", "ERROR", subj,
                f"信号数 {nsig} 超过单轨迹上限 {MAX_SIGNALS}",
                "一个轨迹最多组态 32 个信号，多的拆到别的轨迹")
        if nsig is not None and signals and nsig != len(signals):
            add("T3", "WARN", subj,
                f"登记的信号数是 {nsig}，但明细里只有 {len(signals)} 条——"
                f"两者不一致，明细为准还是登记为准要人工确认",
                "把明细补全，或把信号数改成 " + str(len(signals)))
        if signals:
            saw_signals = True

        # ---- T2 任务号
        if task is not None:
            if task not in TASK_IDS:
                add("T2", "ERROR", subj,
                    f"任务号 {task} 不在 0~3——PLC 最多同时运行 4 个轨迹任务",
                    "改成 0~3 之一；留空表示还没下载")
            else:
                saw_downloaded = True
                if task in used_task:
                    prev = list(used_task[task])
                    shown = "、".join(prev[:2]) + (f" 等 {len(prev)} 个" if len(prev) > 2 else "")
                    used_task[task].append(subj)
                    add("T2", "ERROR", subj,
                        f"任务 {task} 已经挂了 {len(prev)} 个轨迹（{shown}）——"
                        f"一个任务只能放一个轨迹",
                        "换一个空任务号；官方要求先删原有轨迹再下载新的")
                else:
                    used_task[task] = [subj]
                if nsig is not None:
                    downloaded_nsig += nsig
                    downloaded_cnt += 1

        # ---- T7 版本前提
        if fw is not None:
            has_trace = fw_has_trace(fw)
            has_v33 = fw_has_v33(fw)
            if not has_trace:
                add("T7", "ERROR", subj,
                    f"固件 {fw_text(fw)} 上**没有 Trace 功能**——"
                    f"轨迹是 G2 V3.1 才新增的",
                    "V2.x 与 V3.0（G1）都没有轨迹，换 G2 V3.1 及以上的 CPU")
            else:
                if mode == "1ms" and not has_v33:
                    add("T7", "ERROR", subj,
                        f"1 ms 采样周期要 V3.3——{fw_text(fw)} 上这个选项不存在",
                        "改 MAIN 或 IRT 周期；要 1 ms 必须升到 V3.3")
                if synth and not has_v33:
                    add("T7", "ERROR", subj,
                        f"2D 合成模式要 V3.3——{fw_text(fw)} 上这个功能不存在",
                        "V3.1/V3.2 只能按时间轴看")
                if card and not has_v33:
                    add("T7", "ERROR", subj,
                        f"存储卡中的轨迹要 V3.3——{fw_text(fw)} 上这个功能不存在",
                        "V3.1/V3.2 只能在 PLC 内部 RAM 里记，靠上传导出")
        else:
            if mode == "1ms" or synth or card:
                need_fw = True

        if mode == "irt":
            saw_irt_mode = True
            if irt_cfg is False:
                add("T7", "ERROR", subj,
                    "采样模式选了 IRT 周期，但工程里没有已组态的 IRT 轴",
                    "官方前提：要选用 IRT 周期，必须先在工程中添加并正确组态 IRT 轴")
            elif irt_cfg is None:
                need_irt = True
        if mode == "main":
            need_scan = True

        # ---- T8 存储卡轨迹
        if card is True:
            if task is not None and task not in CARD_TASKS:
                add("T8", "ERROR", subj,
                    f"启用了存储卡功能的轨迹只能下载至任务 0 或任务 1，"
                    f"现在写的是任务 {task}",
                    "改到任务 0 或 1；其余任务不能带卡记录")
            if trig is not None and trig != "cond":
                add("T8", "ERROR", subj,
                    f"存储卡配置页面默认不可设置——只有触发方式为「条件触发」时才能配卡，"
                    f"现在是「{r['trig_raw']}」",
                    "把触发方式改成条件触发")
            if meas is not None and not (CARD_MEAS_MIN <= meas <= CARD_MEAS_MAX):
                add("T8", "ERROR", subj,
                    f"测量数量 {meas} 超出范围 {CARD_MEAS_MIN}~{CARD_MEAS_MAX}",
                    "每次触发算一次测量，官方范围 1~999")
            elif meas is None:
                add("T8", "WARN", subj,
                    "启用了存储卡但没填测量数量——这一项必填（1~999）",
                    "填 1~999；到达上限后要选「停止轨迹」或「覆盖最早记录」")
            if points is not None and 1 <= points <= MAX_POINTS and meas and \
                    CARD_MEAS_MIN <= meas <= CARD_MEAS_MAX:
                total = points * meas
                if total > MAX_POINTS * 1000:
                    add("T8", "INFO", subj,
                        f"卡上共要存 {points} 点 × {meas} 次 = {total} 个点，"
                        f"「需要的内存」由软件计算，本工具不估")

        # ---- T9 2D 合成
        if synth is True:
            xt = r["xaxis_raw"].strip()
            if xt and xt.upper() in ("BOOL", "位", "BIT", "开关量"):
                add("T9", "ERROR", subj,
                    "X 轴类型写成了 BOOL——官方明确「Bool 类型变量不得作为 X 轴」",
                    "换一个数值型变量作 X 轴，或退回时间轴")
            if "." in xt and not xt.upper().startswith(("时间", "TIME")):
                prefix = xt.rsplit(".", 1)[0].strip()
                if prefix in trace_names and prefix != (r["trace"] or ""):
                    add("T9", "ERROR", subj,
                        f"X 轴取自轨迹「{prefix}」——2D 合成只支持同一轨迹内的变量",
                        "官方原文：不支持选择来自不同轨迹的变量")
            if not xt:
                add("T9", "WARN", subj,
                    "开了 2D 合成但没写 X 轴——默认仍是时间轴，等于没合成",
                    "填 X 轴变量；注意 X 轴非时间轴时原始值/X偏移/Y偏移/单位设置都会失效")

        # ---- T10 数据类型与地址形状
        for addr, typ in signals:
            shape = addr_shape(addr)
            if shape is None:
                add("T10", "ERROR", subj,
                    f"信号「{addr}」的地址形状认不出——只支持基础类型地址"
                    f"（V/I/Q/M/SM 的位/字节/字/双字、T、C、HC）",
                    "官方不支持 struct / array / string")
                continue
            allowed = SHAPE_TYPES[shape]
            if typ not in allowed:
                add("T10", "ERROR", subj,
                    f"信号「{addr}:{typ}」类型不符——{SHAPE_NAME[shape]}只能选 "
                    f"{' / '.join(sorted(allowed))}",
                    "手动输入地址时软件会自动填类型，别手改；"
                    "把 REAL 当 DWORD 看会得到一个巨大的整数")

    # ---- T1 轨迹总数
    if len(traces) > MAX_TRACES:
        add("T1", "ERROR", "",
            f"工程里有 {len(traces)} 个轨迹，超过上限 {MAX_TRACES}",
            "一个工程最多添加 128 个轨迹")

    # ---- T4 已下载信号总数
    if downloaded_cnt and downloaded_nsig > MAX_SIGNALS * len(TASK_IDS):
        add("T4", "ERROR", "",
            f"已下载的 {downloaded_cnt} 个轨迹共 {downloaded_nsig} 个信号，"
            f"超过同时记录上限 {MAX_SIGNALS * len(TASK_IDS)}"
            f"（4 个任务 × 每任务 32 个信号）",
            "这是「同时记录多少变量」的真上限；128 是轨迹总数，两者别混")

    # ---- 盲区
    if need_scan and scan_ms is None:
        blind.append("表里有 MAIN 周期采样的轨迹，但没给扫描周期（`--scan 10`，单位 ms），"
                     "**算不出时长**——MAIN 模式是扫描周期结束时记一次，"
                     "扫描周期在波动，这个乘法本身就是推算")
    if need_irt:
        blind.append("表里有 IRT 周期采样的轨迹，但「IRT组态」列没填，"
                     "判不了前提是否满足（官方要求先添加并正确组态 IRT 轴）")
    if need_fw:
        blind.append("表里用了 1 ms 采样 / 2D 合成 / 存储卡轨迹，但没填固件版本，"
                     "**判不了版本前提**——这三项都是 V3.3 才有的")
    if irt_ms is None and saw_irt_mode:
        blind.append("没给 IRT 周期（`--irt 2`，单位 ms），IRT 模式的时长算不出来")
    if not saw_downloaded:
        blind.append("表里没有任何轨迹填了任务号 0~3，所以 T4（已下载信号总数）无从核对")
    if not saw_signals:
        blind.append("「信号明细」一列是空的，所以 T10（数据类型与地址形状）无从核对")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int, right: bool = False) -> str:
    def w(s: str) -> int:
        return sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    s = str(text)
    pad = max(0, width - w(s))
    return (" " * pad + s) if right else (s + " " * pad)


def _row(cells: list[tuple[str, int, bool]]) -> str:
    out = []
    for i, (t, w, r) in enumerate(cells):
        out.append(str(t) if i == len(cells) - 1 else _pad(t, w, r))
    return "  " + " ".join(out)


def render(rows: list[dict], findings: list[dict], blind: list[str],
           cfg: dict | None = None) -> str:
    cfg = cfg or {}
    scan_ms = cfg.get("scan")
    irt_ms = cfg.get("irt")
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head = f"{len(rows)} 个轨迹；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"

    L = ["S7-200 SMART G2 Trace 组态核算（离线）", "=" * 46, head]

    L += ["", "组态与标称时长"]
    L.append(_row([("轨迹", 12, False), ("任务", 4, True), ("信号", 4, True),
                   ("点数", 6, True), ("预触发", 6, True), ("模式", 6, False),
                   ("固件", 6, False), ("标称时长", 0, False)]))
    for r in rows:
        pts, _ = parse_int(r["points_raw"], None, None)
        pre, _ = parse_int(r["pre_raw"], 0, None)
        freq, _ = parse_int(r["freq_raw"], 1, None)
        mode = norm_mode(r["mode_raw"])
        dur = duration_sec(mode, pts, freq, scan_ms, irt_ms)
        L.append(_row([
            (r["trace"] or f"第{r['line']}行", 12, False),
            (r["task_raw"] or "—", 4, True),
            (r["nsig_raw"] or "—", 4, True),
            (str(pts) if pts is not None else "?", 6, True),
            (str(pre) if pre is not None else "—", 6, True),
            (mode or "?", 6, False),
            (r["fw_raw"] or "—", 6, False),
            (fmt_dur(dur), 0, False),
        ]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                         int(x["code"][1:]))):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in soft:
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [INFO ] {f['code']} {subj}{f['msg']}")

    L += ["", "官方口径（《S7-200 SMART G2 轨迹》2026-11-03）：",
          "  · **容量三层**：工程最多 128 个轨迹、能下载 4 个（任务 0~3）、"
          "每轨迹 32 个信号 → **同时记录上限 = 4 × 32 = 128 个信号**",
          "  · **记录长度**：一个信号一次采样算一个点，最少 1 个、最多 **32768** 个",
          "  · **三种采样周期**：MAIN（扫描周期结束时记一次，间隔不固定）/"
          "IRT（需先组态 IRT 轴）/ 1 ms（V3.3，用 1 ms 定时器）",
          "  · **预触发**：官方例 记录 20 点、预触发 5 点 → 过 50 点才触发得 20 点，"
          "只过 2 点就触发得 **17** 点",
          "  · **存储卡轨迹**（V3.3）：仅条件触发可配、仅任务 0/1、测量数 1~999、"
          "卡留 0.5%、`TRACE.S7S\\`、建议 ≤1000 次激活、停止后等 5 秒再拔卡",
          "  · **2D 合成**（V3.3）：仅同轨迹内变量、**BOOL 不能作 X 轴**；"
          "X 轴非时间轴时原始值/X偏移/Y偏移/单位设置失效",
          "  · **激活/停止**：界面按钮或特殊寄存器 `SMB929~SMB936`",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_map() -> str:
    L = ["S7-200 SMART G2 Trace 组态速查", "=" * 48, ""]

    L += ["一、容量是三层，不是一个数", ""]
    L.append(_row([("层", 18, False), ("数值", 8, True), ("常见误读", 0, False)]))
    L.append(_row([("工程里能加的轨迹", 18, False), (str(MAX_TRACES), 8, True),
                   ("说成「同时采 128 个」", 0, False)]))
    L.append(_row([("能下载到 PLC 的任务", 18, False), ("4（0~3）", 8, True),
                   ("说成「128 个任务」", 0, False)]))
    L.append(_row([("每个轨迹的信号", 18, False), (str(MAX_SIGNALS), 8, True),
                   ("说成「32 个变量同时 1 ms」", 0, False)]))
    L += ["",
          "  所以「同时记录多少变量」= 4 × 32 = **128 个信号**，"
          "不是 128 × 32 = 4096。",
          ""]

    L += ["二、版本阶梯是三级", ""]
    L.append(_row([("固件", 10, False), ("Trace", 8, False), ("V3.3 四项增强", 0, False)]))
    for fw, tr, ex in (
        ("V2.x", "无", "—"),
        ("V3.0（G1）", "无", "—"),
        ("V3.1", "有", "—"),
        ("V3.2", "有", "—"),
        ("V3.3", "有", "全有"),
    ):
        L.append(_row([(fw, 10, False), (tr, 8, False), (ex, 0, False)]))
    L += ["",
          "  V3.3 的四项增强：" + " / ".join(V33_FEATURES),
          "  在 V3.2 上配 1 ms 采样不是「采不准」，是**这个选项不存在**。",
          ""]

    L += ["三、三种采样周期与标称时长", ""]
    L.append(_row([("模式", 10, False), ("怎么采", 26, False), ("时长公式", 0, False)]))
    L.append(_row([("MAIN 周期", 10, False), ("扫描周期结束时记一次", 26, False),
                   ("点数 × 记录频率 × 扫描周期", 0, False)]))
    L.append(_row([("IRT 周期", 10, False), ("按 IRT 周期采（需先组态）", 26, False),
                   ("点数 × 记录频率 × IRT 周期", 0, False)]))
    L.append(_row([("1 ms 周期", 10, False), ("用 1 ms 定时器采（V3.3）", 26, False),
                   ("点数 × 1 ms", 0, False)]))
    L += [""]
    for pts, mode, note in ((32768, "1ms", "官方典型值"), (32768, "main", "10 ms 扫描、频率 1")):
        dur = duration_sec(mode, pts, 1, 10, None)
        L.append(f"  · {pts} 点 @ {mode:4s} → {fmt_dur(dur)}（{note}）")
    L += ["  · 想记更久：降采样率（记录频率）、降点数，或改用存储卡连续记录。",
          ""]

    L += ["四、预触发：记录会变短，这不是 bug", ""]
    L += ["  官方例子：记录长度 20 点、预触发 5 点（= 预触发 5 + 触发后 15）", ""]
    L.append(_row([("激活后经过", 12, True), ("实得点数", 10, True), ("说明", 0, False)]))
    for at, note in ((50, "预触发采满了 5 点"), (2, "预触发只来得及采 2 点")):
        L.append(_row([(f"{at} 点", 12, True), (f"{pre_actual(20, 5, at)} 点", 10, True),
                       (note, 0, False)]))
    L += ["",
          "  公式：min(预触发, 已采点数) + (记录长度 − 预触发)",
          "  所以「我设了 20 点，为什么只有 17 点」——触发来早了。",
          "  排偶发故障时预触发要留够故障前的铺垫，否则最想看的那段没采到。",
          ""]

    L += ["五、存储卡轨迹（V3.3）", ""]
    L.append(_row([("项", 22, False), ("限制", 0, False)]))
    for k, v in (
        ("触发方式", "只有「条件触发」时可配置"),
        ("可下载到哪些任务", "仅任务 0 或任务 1"),
        ("测量数量", f"{CARD_MEAS_MIN}~{CARD_MEAS_MAX}（每次触发算一次）"),
        ("卡容量安全预留", f"总容量的 {CARD_RESERVE_PCT}%，剩余 ≤ 它就停写并报错"),
        ("文件位置", f"卡根目录 `{CARD_SUBDIR}\\`，每次激活建一个子文件夹"),
        ("建议激活次数", f"`{CARD_SUBDIR}` 里不超过 {CARD_MAX_ACTIVATIONS} 次"),
        ("测量到上限后", "二选一：停止轨迹 / 覆盖最早记录（环形）"),
        ("拔卡前等待", f"停止轨迹或进 STOP 后至少等 {PULL_WAIT_S} 秒"),
        ("空白卡定义", "卡里没有 `S7_JOB.S7S`，或该文件指定的 JOB 类型当前 PLC 不支持"),
        ("工程里存什么", "**只存卡相关配置，不存卡里的数据**——要看图必须先导入"),
    ):
        L.append(_row([(k, 22, False), (v, 0, False)]))
    L += [""]

    L += ["六、2D 合成模式（V3.3）", ""]
    L += ["  · 仅支持**同一轨迹内**的变量，不能跨轨迹合成",
          "  · **BOOL 类型变量不能作 X 轴**；默认 X 轴是时间轴",
          "  · X 轴不是时间轴时，以下失效：「显示曲线」复选框置灰、"
          "原始值 / X 偏移 / Y 偏移不可用、单位设置隐藏、"
          "「显示所有变量 / 隐藏所有变量」不生效",
          "  · 标尺仍只吸附在采样点上；布尔变量不支持 Y 轴缩放",
          ""]

    L += ["七、数据类型由地址形状决定", ""]
    L.append(_row([("地址写法", 12, False), ("自动识别为", 12, False), ("可选类型", 0, False)]))
    for addr, auto, opt in (
        ("V0.0", "BOOL", "—"),
        ("VB0", "BYTE", "—"),
        ("VW0", "WORD", "WORD / INT"),
        ("VD0", "DWORD", "DWORD / DINT / REAL"),
        ("T1", "BOOL", "BOOL / WORD"),
        ("C1", "BOOL", "BOOL / WORD"),
        ("HC1", "DWORD", "—"),
    ):
        L.append(_row([(addr, 12, False), (auto, 12, False), (opt, 0, False)]))
    L += ["",
          "  选错类型，图上的数就是错的：把 REAL 当 DWORD 看会得到一个巨大的整数。",
          "  只支持基础类型（bit/byte/word/dword/dint/real），不支持 struct/array/string。",
          ""]

    L += ["八、T 系列检查码", ""]
    for code, sev, msg in (
        ("T0", "ERROR", "数值认不出（点数/信号数/测量数写了非数字）"),
        ("T1", "ERROR", "工程里的轨迹数超过 128"),
        ("T2", "ERROR", "任务号不在 0~3，或同一任务挂了多个轨迹"),
        ("T3", "ERROR", "单轨迹信号数超过 32（或登记数与明细条数不一致）"),
        ("T4", "ERROR", "已下载轨迹的信号总数超过 128"),
        ("T5", "ERROR", "记录长度不在 1~32768"),
        ("T6", "ERROR/WARN", "预触发大于记录长度 / 等于记录长度"),
        ("T7", "ERROR", "版本前提不满足（V2.x、V3.0 无 Trace；1 ms/2D/存储卡要 V3.3）"),
        ("T8", "ERROR", "存储卡规则（只能任务 0/1、测量 1~999、必须条件触发）"),
        ("T9", "ERROR", "2D 合成规则（BOOL 不能作 X 轴、不能跨轨迹）"),
        ("T10", "ERROR", "数据类型与地址形状不符"),
    ):
        L.append(f"  {code:4s} {sev:11s} {msg}")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


DEMO = """轨迹,任务号,信号数,记录长度,预触发,采样模式,记录频率,IRT组态,触发方式,固件,存储卡,测量数量,2D合成,X轴类型,信号明细
启动时序,,2,32768,5,1ms,1,否,条件触发,V3.3,否,,否,时间,V0.0:BOOL;VW10:INT
信号太多,,40,100,0,main,1,否,立即,V3.3,否,,否,时间,
记录长度为零,,10,0,0,main,1,否,立即,V3.3,否,,否,时间,
预触发等于记录,,5,20,20,main,1,否,立即,V3.3,否,,否,时间,
预触发大于记录,,5,200,300,main,1,否,立即,V3.3,否,,否,时间,
IRT没组态,,5,100,0,irt,1,否,立即,V3.3,否,,否,时间,
V3.2配1ms,,5,100,0,1ms,1,否,立即,V3.2,否,,否,时间,
V2.8上配轨迹,,5,100,0,main,1,否,立即,V2.8,否,,否,时间,
2D用BOOL作X,,1,100,0,main,1,否,立即,V3.3,否,,是,BOOL,VB0:BYTE
类型写错,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,VB0:REAL
信号数写错,,abc,100,0,main,1,否,立即,V3.3,否,,否,时间,
位地址选了字,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,V0.0:WORD
信号数不一致,,9,100,0,main,1,否,立即,V3.3,否,,否,时间,VW0:INT
任务号越界,4,5,100,0,main,1,否,立即,V3.3,否,,否,时间,
卡轨迹任务2,2,5,100,0,main,1,否,条件触发,V3.3,是,500,否,时间,
卡轨迹非条件,1,5,100,0,main,1,否,立即,V3.3,是,100,否,时间,
测量数超限,,5,100,0,main,1,否,条件触发,V3.3,是,1000,否,时间,
跨轨迹合成,,1,100,0,main,1,否,立即,V3.3,否,,是,启动时序.VW0,VB0:BYTE
任务0第1条,0,32,100,0,main,1,否,立即,V3.3,否,,否,时间,
任务0第2条,0,32,100,0,main,1,否,立即,V3.3,否,,否,时间,
任务0第3条,0,32,100,0,main,1,否,立即,V3.3,否,,否,时间,
任务0第4条,0,32,100,0,main,1,否,立即,V3.3,否,,否,时间,
任务0第5条,0,32,100,0,main,1,否,立即,V3.3,否,,否,时间,
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="trace_cfg_check.py",
        description="S7-200 SMART G2 Trace 组态核算（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：容量三层、版本阶梯、采样周期、存储卡、2D、数据类型")
    sub.add_parser("demo", help="输出一份故意留错的轨迹表 CSV")

    pc = sub.add_parser("calc", help="算标称记录时长")
    pc.add_argument("--mode", default="main", help="main / irt / 1ms")
    pc.add_argument("--points", type=int, required=True, help="记录长度（点数）")
    pc.add_argument("--freq", type=int, default=1, help="记录频率（每隔几个周期采一次）")
    pc.add_argument("--scan", type=float, help="MAIN 模式下的扫描周期（ms）")
    pc.add_argument("--irt", type=float, help="IRT 模式下的 IRT 周期（ms）")

    pp = sub.add_parser("pre", help="算预触发实得点数")
    pp.add_argument("--points", type=int, required=True, help="记录长度（点数）")
    pp.add_argument("--pre", type=int, required=True, help="预触发（点数）")
    pp.add_argument("--at", type=int, required=True, help="激活后经过多少个点才触发")

    pk = sub.add_parser("check", help="核对轨迹表 CSV")
    pk.add_argument("file", help="轨迹组态表 CSV（采样、触发、点数、信号）")
    pk.add_argument("--scan", type=float, help="MAIN 模式的扫描周期（ms），用于算时长")
    pk.add_argument("--irt", type=float, help="IRT 周期（ms），用于算时长")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0

    if args.cmd == "calc":
        mode = norm_mode(args.mode)
        if mode is None:
            print(f"输入有问题：采样模式「{args.mode}」认不出——只有 main / irt / 1ms 三种")
            return 3
        if not (MIN_POINTS <= args.points <= MAX_POINTS):
            print(f"输入有问题：记录长度 {args.points} 超出官方范围 "
                  f"{MIN_POINTS}~{MAX_POINTS}")
            return 3
        if args.freq < 1:
            print("输入有问题：记录频率最小是 1（每隔 1 个周期采一次）")
            return 3
        dur = duration_sec(mode, args.points, args.freq, args.scan, args.irt)
        if dur is None:
            need = "扫描周期（--scan）" if mode == "main" else "IRT 周期（--irt）"
            print(f"算不出：{mode} 模式要{need}，单位 ms")
            return 3
        print(f"标称记录时长：{fmt_dur(dur)}")
        print()
        if mode == "1ms":
            print(f"  {args.points} 点 × 1 ms = {dur * 1000:.3f} ms")
        elif mode == "main":
            print(f"  {args.points} 点 × 记录频率 {args.freq} × 扫描周期 "
                  f"{args.scan} ms = {dur * 1000:.3f} ms")
            print("  （MAIN 模式是扫描周期结束时记一次；扫描周期在波动，"
                  "所以这是标称值，实际会偏长）")
        else:
            print(f"  {args.points} 点 × 记录频率 {args.freq} × IRT 周期 "
                  f"{args.irt} ms = {dur * 1000:.3f} ms")
            print("  （官方原文「采样时间 = IRT 周期 × 采样频率 × 采样点数」，"
                  "这里的「采样频率」是倍率不是 Hz）")
        print()
        print(f"  官方上限 {MAX_POINTS} 点，本组态用掉 {args.points} 点"
              f"（{args.points / MAX_POINTS * 100:.1f}%）")
        return 0

    if args.cmd == "pre":
        if not (MIN_POINTS <= args.points <= MAX_POINTS):
            print(f"输入有问题：记录长度 {args.points} 超出范围 {MIN_POINTS}~{MAX_POINTS}")
            return 3
        if args.pre < 0:
            print("输入有问题：预触发不能是负数")
            return 3
        if args.pre > args.points:
            print(f"输入有问题：预触发 {args.pre} 点大于记录长度 {args.points} 点——"
                  f"这个组态在软件里就配不上")
            return 3
        got = pre_actual(args.points, args.pre, args.at)
        after = args.points - args.pre
        print(f"记录长度 {args.points} 点、预触发 {args.pre} 点"
              f"（触发后 {after} 点）")
        print(f"激活后经过 {args.at} 个点才触发 → 实得 {got} 点")
        print()
        if args.at >= args.pre:
            print(f"  预触发采满了 {args.pre} 点：{args.pre} + {after} = {got}")
        else:
            print(f"  预触发只来得及采 {args.at} 点：{args.at} + {after} = {got}")
            print(f"  比设定的 {args.points} 点少了 {args.points - got} 点——"
                  f"触发来得太快，不是 bug")
        print()
        print("  官方例子：记录 20 点、预触发 5 点 → 过 50 点触发得 20 点，"
              "只过 2 点触发得 17 点")
        return 0

    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        cfg = {"scan": args.scan, "irt": args.irt}
        findings, blind = check(rows, cfg)
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rows, findings, blind, cfg))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        if hard:
            return 1
        if blind:
            return 2
        return 0

    ap.print_help()
    return 3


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
