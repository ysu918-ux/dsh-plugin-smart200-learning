#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""modbus_master_check.py — Modbus RTU 主站轮询时序与资源核对（纯离线，不连设备、不开软件）。

为什么值得单做一个：`modbus_map.py` 管的是**从站侧**——点表里的 `40001` 到底映射到哪个
VW、字数算错、库数据区重叠。而**主站侧**是另一套东西，包内一条都没写：

  1. **一圈要多久，是可以算死的**。一次事务 = 请求帧 + 3.5 字符静默 + 响应帧 + 静默，
     全按位算：9600 无校验时一个字符 10 位、1.042 ms，读 40 个保持寄存器就是
     请求 8 字节 + 响应 85 字节 ≈ 104 ms；8 站一圈 **833 ms**——看起来还行。
     但同一件事放到 **1200 bps** 就是 833 ms × 8 ≈ **6.7 秒**，现场那句「最后一台
     数据好几秒才变一次」不是故障，是算术。而只要有一台掉线，它还要把 **Timeout
     全额等满**才轮到下一台，一圈立刻多出一秒。
  2. **同时使能两条就报 6 号错误**。官方原话「同一时刻只能有一个读写功能
     （即 MBUS_MSG）使能」，所以 N 条指令必须靠「上一条的 Done 触发下一条」串起来；
     链条断了后面永不执行，而屏幕上什么都不会说。
  3. **Timeout 设小了必然报 3 号错误**。官方：「这个值必须设置足够大以保证从站有时间
     响应」。读 120 个字在 9600 下光传输就 260 ms 以上，Timeout 填 200 就是自找 3 号。
  4. **主站库的 V 区是 286 字节，不是从站那个 781**。两个数经常被混成一个。

它查这些（L 系列，共 16 条）：
  L0  ERROR  行认不出（站号 / 地址 / 字数）
  L1  ERROR  波特率不在官方 8 档里
  L2  ERROR  校验方式不在 0/1/2
  L3  ERROR  端口不在 0/1（端口 1 是 CM01 信号板）
  L4  ERROR  超时不在 1~32767
  L5  ERROR  超时小于该条事务的实际传输时间（必然报 3 号错误）
  L6  ERROR  从站地址不在 1~247
  L7  ERROR  单条指令超过 120 字 / 1920 位（同一个上限：240 字节）
  L8  ERROR  区段与读写方向不符（1xxxx / 3xxxx 只能读）
  L9  WARN   非首条不是「上一条 Done」触发（无法保证串行）；
             首条就填「上一条 Done」时整链没有起点
  L10 ERROR  多条同时使能（会报 6 号错误）
  L11 INFO/WARN 主站库 V 区 286 字节（与从站 781 不是一回事；给了范围就查重叠）
  L12 WARN   程序里有 DISI（库用了用户中断，禁止中断会让库失效）
  L13 INFO   轮询一圈时间预算（最好 / 单台掉线 / 全部掉线）
  L14 WARN   一圈时间超过你给的刷新要求
  L15 ERROR  First 用常 ON（每扫描重复发请求，应改脉冲或 Done）

用法：
  python modbus_master_check.py map
  python modbus_master_check.py demo
  python modbus_master_check.py calc --baud 9600 --parity none --func 3 --count 40 \\
         --slaves 8 --timeout 1000 [--require 2s] [--turnaround 20ms]
  python modbus_master_check.py check 轮询表.csv --baud 9600 --parity none \\
         [--timeout 1000] [--turnaround 20ms] [--require 2s] [--library 0 --v-size 12] \\
         [--awl 程序.awl] [--json]

轮询表 CSV 列（一行一条 MBUS_MSG，表头可用中文别名，顺序随意）：
  slave / 站号 / 从站地址     必填，1~247
  rw / 读写                   选填：读 / 写（也认 0 / 1）
  func / 功能码               选填：1/2/3/4/5/6/15/16；不给就按地址与读写推
  addr / 地址 / 起始地址       必填：40001 / 400001 / 4:1 三种写法都认
  count / 字数 / 个数          必填
  first / 请求触发 / 触发      选填：上一条Done / 脉冲 / 常ON / 并行
  name / 名称 / 备注           选填

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区；3 输入错。

边界：**轮询时序是理论下限**——按 Modbus RTU 帧长 + 字符位数 + 3.5 字符静默算出来的，
      不含从站实际处理时间、总线冲突重试、485 转换器延时、线长带来的边沿畸变。
      所以它是「不可能比这更快」，不是「实际就这么快」；真实值要拿示波器或串口抓包量。
      从站实际周转时间用 `--turnaround` 补，不给就按 0 算并在报告里明说。
      库存储区是否真的重叠要看你的实际变量占用，本工具只按你给的区间比。
      「错误码里哪个是组态错、哪个是现场问题」是推断，必须回原文复核。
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
import json
import re
import sys
from pathlib import Path

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# ---- 官方口径（西门子下载中心《Modbus RTU 主站》2024-01-11） ----
BAUD_TIERS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
PARITY = {0: "无校验", 1: "奇校验", 2: "偶校验"}
PORTS = (0, 1)                  # 0 = CPU 集成 RS485，1 = CM01 信号板
TIMEOUT_MIN, TIMEOUT_MAX = 1, 32767
TIMEOUT_TYPICAL = 1000
SLAVE_MIN, SLAVE_MAX = 1, 247
MAX_WORDS = 120                 # 官方：一条 MBUS_MSG 最多读/写 120 个字
MAX_BITS = 1920                 # 官方：最多读/写 1920 个位
MAX_BYTES = 240                 # 上面两个是同一个上限：240 字节的数据
MASTER_LIB_BYTES = 286          # 主站库的全局 V 存储区
SLAVE_LIB_BYTES = 781           # 从站库，与主站那个不是一回事（本工具只用来做对比提示）
SILENT_CHARS = 3.5              # Modbus RTU 帧间静默（协议规范，不是西门子页面）

# 区段：前缀 → (中文名, 是否可写, 位/字)
AREAS = {
    "coil": ("数字量输出 0xxxx", True, "bit"),
    "discrete": ("数字量输入 1xxxx", False, "bit"),
    "input_reg": ("模拟量输入 3xxxx", False, "word"),
    "holding": ("保持寄存器 4xxxx", True, "word"),
}
AREA_PREFIX = {"0": "coil", "1": "discrete", "3": "input_reg", "4": "holding"}

# 功能码 → (名称, 方向, 作用区)
FUNCS = {
    1: ("读线圈", "读", "coil"),
    2: ("读离散输入", "读", "discrete"),
    3: ("读保持寄存器", "读", "holding"),
    4: ("读输入寄存器", "读", "input_reg"),
    5: ("写单线圈", "写", "coil"),
    6: ("写单寄存器", "写", "holding"),
    15: ("写多线圈", "写", "coil"),
    16: ("写多寄存器", "写", "holding"),
}

def count_limit(area: str) -> tuple[int, str]:
    """单条 MBUS_MSG 的 Count 上限，按区段是位还是字分开算。

    官方：「MBUS_MSG 指令最多读取或写入 120 个字或 1920 个位（240 个字节的
    数据）」。**这两个数是同一个上限**——1920 位 = 240 字节 = 120 个字。所以
    「120」只对字成立，对位来说是 1920；把 120 套到位上，一条合法的读 256 个
    线圈就会被判成超限。
    """
    if AREAS[area][2] == "bit":
        return MAX_BITS, "位"
    return MAX_WORDS, "字"


CTRL_ERRORS = {
    0: ("无错误", "组态"),
    1: ("校验选择非法", "组态"),
    2: ("波特率选择非法", "组态"),
    3: ("超时无效", "组态"),
    4: ("模式选择非法", "组态"),
    9: ("端口无效", "组态"),
    10: ("信号板端口 1 缺失或未组态", "组态"),
}
MSG_ERRORS = {
    0: ("无错误", "—"),
    1: ("响应校验错误", "现场"),
    3: ("接收超时（从站无响应）", "现场"),
    4: ("请求参数错误（站号 / Modbus 地址 / 字数 / 读写）", "组态"),
    5: ("Modbus / 自由口未使能", "组态"),
    6: ("Modbus 正在忙于其它请求", "组态"),
    7: ("响应错误（响应不是请求的操作）", "现场"),
    8: ("响应 CRC 校验和错误", "现场"),
    -101: ("从站不支持请求的功能", "从站"),
    102: ("从站不支持数据地址", "从站"),
    103: ("从站不支持此种数据类型", "从站"),
    104: ("从站设备故障", "从站"),
    105: ("从站接受了信息，但是响应被延迟", "从站"),
    106: ("从站忙，拒绝了该信息", "从站"),
    107: ("从站拒绝了信息", "从站"),
    108: ("从站存储器奇偶错误", "从站"),
}

FIELDS = {
    "slave": ("slave", "站号", "从站地址", "从站", "地址号"),
    "rw": ("rw", "读写", "方向"),
    "func": ("func", "功能码", "功能"),
    "addr": ("addr", "地址", "起始地址", "数据地址"),
    "count": ("count", "字数", "个数", "长度", "数据个数"),
    "first": ("first", "请求触发", "触发", "使能触发", "触发方式"),
    "name": ("name", "名称", "备注", "说明"),
}

TRIG_DONE = ("上一条done", "done", "上一条", "上条done", "上一条完成")
TRIG_PULSE = ("脉冲", "first", "边沿", "上升沿", "沿")
TRIG_ALWAYS = ("常on", "sm0.0", "sm00", "常通", "一直on")
TRIG_PARALLEL = ("并行", "独立", "同时", "一起")

RE_NUM = re.compile(r"(\d+(?:\.\d+)?)")


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def parse_addr(text: str) -> tuple[str, int] | None:
    """Modbus 地址 → (区, 从 0 起的偏移)。认 40001 / 400001 / 4:1 三种写法。"""
    s = (text or "").strip().replace(" ", "").replace("，", ",")
    if not s:
        return None
    if ":" in s:
        a, b = s.split(":", 1)
        if not (a.isdigit() and b.isdigit()):
            return None
        area = AREA_PREFIX.get(a[-1] if len(a) == 1 else a[0])
        if area is None or int(b) < 1:
            return None
        return area, int(b) - 1
    if not s.isdigit():
        return None
    n = int(s)
    # 六位写法优先（400001 是「4 字头 + 偏移 0」）
    if n >= 400001:
        return "holding", n - 400001
    if n >= 300001:
        return "input_reg", n - 300001
    if n >= 100001:
        return "discrete", n - 100001
    if n >= 1:
        if n >= 40001:
            return "holding", n - 40001
        if n >= 30001:
            return "input_reg", n - 30001
        if n >= 10001:
            return "discrete", n - 10001
        return "coil", n - 1
    return None


def parse_int(text: str) -> int | None:
    s = (text or "").strip().replace(",", "")
    if not s:
        return None
    m = RE_NUM.search(s)
    if not m:
        return None
    v = float(m.group(1))
    if v != int(v):
        return None
    return int(v)


def parse_time_ms(text: str) -> int | None:
    """1s / 1000ms / 1000 → 毫秒。不带单位按毫秒。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ms|毫秒|s|秒)?", s)
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2) or "ms"
    if unit in ("s", "秒"):
        v *= 1000.0
    return int(round(v))


def norm_parity(text: str) -> int | None:
    """认「无/奇/偶」与 0/1/2。**纯数字一律原样返回**（包括 3、7 这种非法值），
    好让 L2 能报出来——如果这里把 3 变成 None，main() 会当成「解析失败」提前退 3，
    L2 就永远触发不了，等于白写一条检查。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in ("无", "无校验", "none", "n"):
        return 0
    if s in ("奇", "奇校验", "odd", "o"):
        return 1
    if s in ("偶", "偶校验", "even", "e"):
        return 2
    return None


def norm_trigger(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "").replace("（", "").replace("）", "")
    if not s:
        return None
    if any(t in s for t in TRIG_DONE):
        return "done"
    if any(t in s for t in TRIG_PARALLEL):
        return "parallel"
    if any(t in s for t in TRIG_ALWAYS):
        return "always"
    if any(t in s for t in TRIG_PULSE):
        return "pulse"
    return None


def infer_func(area: str, rw: str, count: int) -> int:
    """按区段与读写推功能码——官方那张「需要从站支持的功能」表就是这个对应关系。"""
    if rw == "读":
        return {"coil": 1, "discrete": 2, "holding": 3, "input_reg": 4}[area]
    if area == "coil":
        return 5 if count == 1 else 15
    return 6 if count == 1 else 16


# ---------------------------------------------------------------- 时序
def char_bits(parity: int) -> int:
    """一个字符占多少位：1 起始 + 8 数据 + 校验位(0 或 1) + 1 停止。"""
    return 10 if parity == 0 else 11


def frame_bytes(func: int, count: int) -> tuple[int, int]:
    """返回 (请求帧字节数, 响应帧字节数)。全部按 Modbus 应用协议逐字节数出来。"""
    if func in (1, 2):                       # 读位：请求 8，响应 5 + ceil(N/8)
        return 8, 5 + (count + 7) // 8
    if func in (3, 4):                       # 读字：请求 8，响应 5 + 2N
        return 8, 5 + 2 * count
    if func in (5, 6):                       # 写单个：请求 8，响应回显 8
        return 8, 8
    if func == 15:                           # 写多位：请求 9 + ceil(N/8)，响应 8
        return 9 + (count + 7) // 8, 8
    if func == 16:                           # 写多字：请求 9 + 2N，响应 8
        return 9 + 2 * count, 8
    return 8, 8


def tx_ms(func: int, count: int, baud: int, parity: int, turnaround_ms: float = 0.0) -> dict:
    """一次事务（一问一答）的耗时拆解，单位毫秒。"""
    req, resp = frame_bytes(func, count)
    bits = char_bits(parity)
    char_ms = bits * 1000.0 / baud
    gap_ms = SILENT_CHARS * char_ms * 2        # 请求前 + 响应后各一段静默
    t_req = req * char_ms
    t_resp = resp * char_ms
    return {"req": req, "resp": resp, "bits": bits, "char_ms": char_ms,
            "t_req": t_req, "t_resp": t_resp, "gap_ms": gap_ms,
            "total": t_req + gap_ms + t_resp + turnaround_ms}


def parity_txt(p) -> str:
    """校验方式的显示文本。非法值也要能显示出来——L2 报的就是非法值，
    这里再 KeyError 一次等于把「已经查出来的问题」变成一次崩溃。"""
    return PARITY.get(p, f"非法({p})")


def fmt_ms(ms: float) -> str:
    if ms is None:
        return "—"
    if ms < 1:
        return f"{ms * 1000:.0f} μs"
    if ms < 1000:
        return f"{ms:.0f} ms"
    return f"{ms / 1000:.2f} s"


# ---------------------------------------------------------------- 读入
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "轮询表是空的"
    raw = list(csv.DictReader(text.splitlines()))
    if not raw:
        return [], "轮询表没有数据行（只有表头？）"
    out: list[dict] = []
    for i, row in enumerate(raw, start=2):
        addr_raw = _pick(row, "addr")
        slave_raw = _pick(row, "slave")
        if not addr_raw and not slave_raw:
            continue
        rw_raw = _pick(row, "rw").lower()
        rw = None
        if rw_raw:
            if rw_raw in ("读", "r", "read", "0"):
                rw = "读"
            elif rw_raw in ("写", "w", "write", "1"):
                rw = "写"
        out.append({
            "line": i,
            "slave": parse_int(slave_raw),
            "slave_raw": slave_raw,
            "rw": rw,
            "func": parse_int(_pick(row, "func")),
            "func_raw": _pick(row, "func"),
            "addr": parse_addr(addr_raw),
            "addr_raw": addr_raw,
            "count": parse_int(_pick(row, "count")),
            "count_raw": _pick(row, "count"),
            "first": norm_trigger(_pick(row, "first")),
            "first_raw": _pick(row, "first"),
            "name": _pick(row, "name"),
        })
    if not out:
        return [], "轮询表里没有一行填了站号或地址"
    return out, None


# ---------------------------------------------------------------- 核对
BOUNDARY = [
    "轮询时序是理论下限：按 Modbus RTU 帧长 + 字符位数 + 3.5 字符静默算出来的，"
    "不含从站实际处理时间、总线冲突重试、485 转换器延时、线长带来的边沿畸变。"
    "它回答「不可能比这更快」，不回答「实际就这么快」",
    "从站周转时间用 --turnaround 补；不给就按 0 算，报告里会明说",
    "库存储区是否真的重叠，取决于你的实际变量占用；本工具只按你给的区间比",
    "本工具不连 PLC、不读真实组态、不抓包，只看你给的这张轮询表",
    "「哪个错误码是组态错、哪个是现场问题」是推断，必须回原文复核",
]

CHECK_CODES = ["L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7",
               "L8", "L9", "L10", "L11", "L12", "L13", "L14", "L15"]


def check(rows: list[dict], cfg: dict) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    baud = cfg.get("baud")
    parity = cfg.get("parity")
    port = cfg.get("port")
    timeout = cfg.get("timeout")
    turnaround = cfg.get("turnaround") or 0.0

    # ---------------- 全局参数（MBUS_CTRL） ----------------
    if baud is None:
        blind.append("没给波特率，L1 与全部时序计算未判（可用 --baud 给）")
    elif baud not in BAUD_TIERS:
        add("L1", "ERROR", "波特率",
            f"{baud} 不在官方支持的 8 档里",
            "官方：支持的通讯波特率为 1200、2400、4800、9600、19200、38400、"
            "57600、115200。填别的值，MBUS_CTRL 会报 **2 号错误（波特率选择非法）**，"
            "而且这个错误只在 Done 置 1 时才有效，容易被当成「初始化好了」",
            basis="official", conf="确定")

    if parity is None:
        blind.append("没给校验方式，L2 未判（可用 --parity 无/奇/偶 给）")
    elif parity not in PARITY:
        add("L2", "ERROR", "校验方式",
            f"{parity} 不是合法取值", "官方：0 = 无校验、1 = 奇校验、2 = 偶校验",
            basis="official", conf="确定")

    if port is None:
        blind.append("没给端口号，L3 未判（0 = CPU 集成 RS485，1 = CM01 信号板）")
    elif port not in PORTS:
        add("L3", "ERROR", "端口号",
            f"{port} 不是合法端口",
            "官方：0 = CPU 集成的 RS485 通讯口、1 = 可选 CM01 信号板。"
            "填其它值报 **9 号错误（端口无效）**",
            basis="official", conf="确定")
    elif port == 1 and not cfg.get("cm01"):
        add("L3", "WARN", "端口号",
            "端口用了 1（CM01 信号板），但没声明信号板已组态",
            "官方：端口 1 缺失或未组态时报 **10 号错误**。"
            "确认信号板装了、并且在系统块里组态了；用 --cm01 可以消掉这条",
            basis="official", conf="高度可能")

    if timeout is None:
        blind.append("没给超时时间，L4/L5 未判（可用 --timeout 1000 给）")
    elif not (TIMEOUT_MIN <= timeout <= TIMEOUT_MAX):
        add("L4", "ERROR", "超时",
            f"{timeout} ms 超出官方范围 {TIMEOUT_MIN}~{TIMEOUT_MAX} ms",
            f"官方：主站等待从站响应的时间，以毫秒为单位，典型设置值 {TIMEOUT_TYPICAL}，"
            f"允许范围 {TIMEOUT_MIN} - {TIMEOUT_MAX}。超范围报 **3 号错误（超时无效）**",
            basis="official", conf="确定")

    # ---------------- 逐条 MBUS_MSG ----------------
    usable: list[dict] = []
    for r in rows:
        subj = f"第 {r['line']} 行" + (f"（{r['name']}）" if r["name"] else "")
        bad = False
        if r["slave"] is None:
            add("L0", "ERROR", subj, f"站号认不出：{r['slave_raw'] or '(空)'}",
                "写 1~247 的整数")
            bad = True
        if r["addr"] is None:
            add("L0", "ERROR", subj, f"地址认不出：{r['addr_raw'] or '(空)'}",
                "写 40001 / 400001 / 4:1 这类；裸数字会被当线圈地址")
            bad = True
        if r["count"] is None:
            add("L0", "ERROR", subj, f"字数认不出：{r['count_raw'] or '(空)'}",
                "写正整数，如 40")
            bad = True
        if not bad:
            usable.append(r)

    for r in usable:
        subj = f"第 {r['line']} 行" + (f"（{r['name']}）" if r["name"] else "")
        area, offset = r["addr"]
        rw = r["rw"] or ("读" if not AREAS[area][1] else "读")
        func = r["func"] if r["func"] in FUNCS else None
        if r["func"] is not None and func is None:
            add("L0", "ERROR", subj, f"功能码 {r['func_raw']} 不是 1/2/3/4/5/6/15/16",
                "官方库只支持这八个功能码")
        if func is None:
            func = infer_func(area, rw, r["count"])
            if r["rw"] is None and AREAS[area][1]:
                blind.append(f"{subj} 没给读写方向，按「读」推成功能码 {func}"
                             f"（写要显式写「写」）")
        r["_area"] = area
        r["_func"] = func
        r["_rw"] = FUNCS[func][1]

        # L6 站号范围
        if not (SLAVE_MIN <= r["slave"] <= SLAVE_MAX):
            add("L6", "ERROR", subj,
                f"从站地址 {r['slave']} 超出官方范围 {SLAVE_MIN}~{SLAVE_MAX}",
                "官方：从站地址可选择的范围 1 - 247。0 是广播、248~255 保留，"
                "填了库会报 **4 号错误（请求参数错误）**",
                basis="official", conf="确定")

        # L7 单条上限
        limit, unit = count_limit(area)
        if r["count"] > limit:
            add("L7", "ERROR", subj,
                f"一条指令要读写 {r['count']} 个{unit}，超过官方上限 {limit} 个{unit}",
                "官方：MBUS_MSG 指令最多读取或写入 **120 个字或 1920 个位**"
                "（240 个字节的数据）——这是**同一个上限**，1920 位 = 240 字节 "
                "= 120 个字。**每一个** MBUS_MSG 只有这么多，超了要拆成多条、"
                "用 Done 串起来",
                basis="official", conf="确定")

        # L8 区段与方向
        if r["rw"] is not None and r["rw"] != FUNCS[func][1]:
            add("L8", "ERROR", subj,
                f"写「{r['rw']}」但功能码 {func} 是「{FUNCS[func][1]}」",
                "读写方向与功能码对不上，库里会报 **4 号错误**")
        if not AREAS[area][1] and FUNCS[func][1] == "写":
            add("L8", "ERROR", subj,
                f"{AREAS[area][0]} 区不支持写",
                "官方：数字量输出和保持寄存器支持读和写功能；"
                "**数字量输入和模拟量输入只支持读功能**。对着 1xxxx / 3xxxx 发写请求，"
                "从站会回 **-101 或 103**",
                basis="official", conf="确定")

        # L5 超时是否够用
        if baud and timeout is not None and parity is not None:
            t = tx_ms(func, r["count"], baud, parity, turnaround)
            r["_tx"] = t
            if timeout < t["total"]:
                add("L5", "ERROR", subj,
                    f"超时 {timeout} ms 小于这条事务的实际传输时间 {fmt_ms(t['total'])}",
                    f"拆开看：请求 {t['req']} 字节 + 响应 {t['resp']} 字节，"
                    f"{t['bits']} 位/字符、{baud} bps，光传输就 "
                    f"{fmt_ms(t['t_req'] + t['t_resp'])}，加帧间静默 "
                    f"{fmt_ms(t['gap_ms'])}。官方原话「这个值必须设置足够大以保证从站有"
                    f"时间响应」——设小了每次都会报 **3 号错误（接收超时）**，"
                    f"而现象看起来像「从站不响应」",
                    basis="inferred", conf="高度可能")
            elif timeout < t["total"] * 1.5:
                add("L5", "WARN", subj,
                    f"超时 {timeout} ms 只比理论传输时间 {fmt_ms(t['total'])} 多一点点",
                    "从站还要处理请求、485 转换器还有延时，留 1.5 倍以上余量才稳。"
                    "余量不足的典型现象是「大部分时候通、偶尔报 3 号」",
                    basis="inferred", conf="高度可能")
        else:
            r["_tx"] = None

    # ---------------- 轮询链 ----------------
    if usable:
        always = [r for r in usable if r["first"] == "always"]
        for r in always:
            add("L15", "ERROR", f"第 {r['line']} 行",
                "First 用了常 ON",
                "官方：每一个新的读写请求必须使用**脉冲**触发。First 常 ON 时每个扫描周期"
                "都发一次请求，从站来不及响应就撞上「忙」，报 **6 号错误**。"
                "改成沿脉冲，或者用上一条的 Done",
                basis="official", conf="确定")

        parallel = [r for r in usable if r["first"] == "parallel"]
        if parallel or len(always) > 1:
            add("L10", "ERROR", "轮询链",
                f"{len(parallel) + len(always)} 条指令被声明为可同时触发",
                "官方：**同一时刻只能有一个读写功能（即 MBUS_MSG）使能**，"
                "多个同时使能会造成 **6 号错误（Modbus 正在忙于其它请求）**。"
                "N 条指令必须串成一条链：上一条的 Done 触发下一条的 First",
                basis="official", conf="确定")

        for r in usable[1:]:
            if r["first"] != "done":
                add("L9", "WARN", f"第 {r['line']} 行",
                    f"不是首条，但触发方式填的是"
                    f"「{r['first_raw'] or '没填'}」",
                    "官方建议「每一个读写功能都用上一个 MBUS_MSG 指令的 Done 完成位"
                    "来激活，以保证所有读写指令循环进行」。"
                    "非 Done 触发无法保证串行——链条断了后面永不执行，"
                    "而屏幕上什么都不会说",
                    basis="official", conf="高度可能")

        # 首条单独判：它前面没有别的 MBUS_MSG。等「上一条 Done」等于等一个永远
        # 不会出现的信号，整条链没有起点——只有一条指令时也一样，所以不能塞进
        # 上面的循环里（v5.40.0 踩过：len(usable) > 1 把这个判断一起跳掉了）。
        head = usable[0]
        if head["first"] == "done":
            add("L9", "WARN", "第 1 条",
                f"首条触发方式填的是「{head['first_raw'] or '没填'}」",
                "首条前面没有别的 MBUS_MSG，等「上一条 Done」就是等一个永远不会"
                "出现的信号，整条链没有起点。首条应由 MBUS_CTRL 的 Done 或 SM0.1 "
                "起一次，用**脉冲**触发",
                basis="inferred", conf="待确认")
        elif head["first"] not in ("pulse", "always", "parallel"):
            add("L9", "WARN", "第 1 条",
                f"首条触发方式「{head['first_raw'] or '没填'}」认不出来",
                "认不出就不知道谁在起这条链。填「脉冲」/「常ON」/「并行」/"
                "「上一条Done」之一，或者直接写触发它的那个位",
                basis="inferred", conf="待确认")

    # ---------------- L11 库存储区 ----------------
    lib = cfg.get("library")
    if lib is None:
        # 不给起始地址就不出这条：286 字节这个事实已经写在报告末尾的「官方口径」里，
        # 每次运行都刷一遍 INFO 只是噪音，还会让「干净表零发现」变得不成立。
        pass
    else:
        vsize = cfg.get("v_size")
        lib_bad = False
        if vsize is None:
            blind.append("给了库起始地址但没给 V 区总大小，L11 的重叠检查未判"
                         "（可用 --v-size 给，单位 KB）")
        else:
            lib_end = lib + MASTER_LIB_BYTES - 1
            v_end = vsize * 1024 - 1
            if lib + MASTER_LIB_BYTES > vsize * 1024:
                add("L11", "ERROR", "库存储区",
                    f"库区 VB{lib}~VB{lib_end} 超出 V 区末尾 VB{v_end}",
                    f"主站库要 {MASTER_LIB_BYTES} 字节连续空间，放不下就得挪起始地址",
                    basis="official", conf="确定")
                lib_bad = True
        hold = cfg.get("hold_start")
        maxhold = cfg.get("max_hold")
        if hold is not None and maxhold:
            h_end = hold + 2 * maxhold - 1
            if lib <= h_end and hold <= lib + MASTER_LIB_BYTES - 1:
                add("L11", "ERROR", "库存储区",
                    f"库区 VB{lib}~VB{lib + MASTER_LIB_BYTES - 1} 与保持寄存器区 "
                    f"VB{hold}~VB{h_end} 重叠",
                    "这是唯一会**直接导致通信不上**的硬冲突：库的中间变量被当寄存器读写，"
                    "两边一起坏。挪库区或挪 HoldStart",
                    basis="official", conf="确定")
                lib_bad = True
        # 已经报了 ERROR 就不再补一条「落在范围内」的 INFO——同一个对象说两句
        if not lib_bad and vsize is not None:
            add("L11", "INFO", "库存储区",
                f"库区 VB{lib}~VB{lib + MASTER_LIB_BYTES - 1}（{MASTER_LIB_BYTES} 字节）"
                f"落在 V 区（{vsize} KB）内，且与保持寄存器区不重叠",
                "还要确认这段没被符号表里的变量、数据日志向导区占用；"
                "符号重叠请跑 symbol_audit.py",
                basis="observed")

    # ---------------- L12 DISI ----------------
    awl = cfg.get("awl")
    if awl is None:
        blind.append("没给 STL 导出文件，L12（程序里有没有 DISI）未判（可用 --awl 给）")
    else:
        try:
            src = Path(awl).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return findings, blind + [f"读不了 {awl}：{exc}"]
        if re.search(r"(?im)^\s*DISI\b", src):
            add("L12", "WARN", Path(awl).name,
                "程序里有 DISI（禁止中断）",
                "官方：Modbus RTU 主站指令库**使用了一些用户中断功能，编其他程序时"
                "不能在用户程序中禁止中断**。DISI 之后库收发不出去，"
                "表现是「指令一直 Done 不来、Error 也不动」",
                basis="official", conf="高度可能")

    # ---------------- L13 / L14 一圈时间 ----------------
    timed = [r for r in usable if r.get("_tx")]
    if timed and baud and timeout is not None:
        total = sum(r["_tx"]["total"] for r in timed)
        add("L13", "INFO", "轮询一圈",
            f"{len(timed)} 条指令，全部正常时 {fmt_ms(total)}"
            f"（{baud} bps、{parity_txt(parity)}、周转 {fmt_ms(turnaround)}）",
            "最坏情况是有一台掉线：它要把 Timeout 全额等满才轮到下一台。"
            "看下面的明细。注意这是**理论下限**，真实值要用串口抓包或示波器量",
            basis="inferred", conf="高度可能")
        worst_i = max(range(len(timed)), key=lambda i: timed[i]["_tx"]["total"])
        w = timed[worst_i]["_tx"]["total"]
        add("L13", "INFO", "单台掉线",
            f"单台掉线时，一圈变成 {fmt_ms(total - w + timeout)}"
            f"（该条由 {fmt_ms(w)} 变成等满 {fmt_ms(timeout)}）",
            "所以「某台从站断电」不只是它自己的数据没了，还会把**整圈**拖慢一个 Timeout。"
            "想减少影响就把 Timeout 压到刚好够用（见 L5 的余量建议）",
            basis="inferred", conf="高度可能")
        if len(timed) > 1:
            add("L13", "INFO", "全部掉线",
                f"最坏最坏（全部掉线）一圈 {fmt_ms(len(timed) * timeout)}",
                "这就是「从站全断电时 PLC 看起来卡住了」的来历——不是 PLC 卡，"
                "是主站在挨个等超时",
                basis="inferred", conf="高度可能")

        req = cfg.get("require")
        if req is not None:
            if total > req:
                add("L14", "WARN", "刷新要求",
                    f"一圈 {fmt_ms(total)} 超过你要求的 {fmt_ms(req)}",
                    "三个方向：① 提高波特率（8 档里往上选，注意从站支不支持）；"
                    "② 减少每条的 Count（只读真正用到的字）；"
                    "③ 拆到两个端口（CPU 集成口 + CM01 各跑一套，见 map 的第五节）",
                    basis="observed", conf="确定")
            else:
                add("L14", "INFO", "刷新要求",
                    f"一圈 {fmt_ms(total)} 满足 {fmt_ms(req)} 的要求"
                    f"（余量 {fmt_ms(req - total)}）",
                    "别忘了掉线时还要加一个 Timeout",
                    basis="observed")
        else:
            blind.append("没给刷新要求，L14 未判（可用 --require 2s 给）")

    return findings, blind


# ---------------------------------------------------------------- 报告
def render(rows: list[dict], findings: list[dict], blind: list[str], cfg: dict) -> str:
    # 表头只报「问题」数，INFO 单列成提示——否则干净表会出现
    # 「发现 2 条」配「没有发现问题」的自相矛盾（v5.40.0 踩过）。
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head_n = f"{len(rows)} 条 MBUS_MSG；"
    head_n += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"
    if soft:
        head_n += f"，另有 {len(soft)} 条提示"
    L = ["Modbus RTU 主站轮询核对（离线）", "=" * 46, head_n]
    if cfg.get("baud"):
        L.append(f"通讯参数：{cfg['baud']} bps / "
                 f"{parity_txt(cfg.get('parity')) if cfg.get('parity') is not None else '未给'} / "
                 f"端口 {cfg.get('port') if cfg.get('port') is not None else '未给'} / "
                 f"超时 {cfg.get('timeout') if cfg.get('timeout') is not None else '未给'} ms")
    if rows:
        L += ["", "轮询表"]
        head = [("行", 4, True), ("站", 4, True), ("功能", 14, False),
                ("地址", 8, False), ("数量", 5, True), ("触发", 10, False),
                ("事务耗时", 10, True)]
        L.append("  " + " ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            f = r.get("_func")
            ftxt = f"{f} {FUNCS[f][0]}" if f in FUNCS else (r["func_raw"] or "—")
            t = r.get("_tx")
            L.append("  " + " ".join(_pad(t2, w, rt) for t2, w, rt in [
                (str(r["line"]), 4, True),
                (str(r["slave"]) if r["slave"] is not None else "?", 4, True),
                (ftxt, 14, False),
                (r["addr_raw"], 8, False),
                (str(r["count"]) if r["count"] is not None else "?", 5, True),
                ({None: "—", "done": "上一条Done", "pulse": "脉冲",
                  "always": "常ON", "parallel": "并行"}[r["first"]], 10, False),
                (fmt_ms(t["total"]) if t else "—", 10, True)]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
        if soft:
            L.append(f"（另有 {len(soft)} 条提示，不是问题）")
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in sorted(soft, key=lambda x: x["code"]):
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [INFO ] {f['code']} {subj}{f['msg']}")
            if f.get("action"):
                L.append(f"          → {f['action']}")

    L += ["", "官方口径（西门子下载中心《Modbus RTU 主站》）：",
          "  · 同一时刻只能有一个 MBUS_MSG 使能；每个新请求必须脉冲触发；"
          "建议用上一条的 Done 触发下一条",
          f"  · Timeout {TIMEOUT_MIN}~{TIMEOUT_MAX} ms（典型 {TIMEOUT_TYPICAL}）；"
          f"从站地址 {SLAVE_MIN}~{SLAVE_MAX}；单条最多 {MAX_WORDS} 字 / {MAX_BITS} 位"
          f"（同一个上限 {MAX_BYTES} 字节）",
          "  · 数字量输入与模拟量输入**只支持读**；数字量输出与保持寄存器可读可写",
          f"  · 主站库要 **{MASTER_LIB_BYTES} 字节**全局 V 区，不能与其他数据区重叠",
          "  · 库用了用户中断，程序里不能禁止中断（DISI）",
          "  · 端口 0 = CPU 集成 RS485、端口 1 = CM01 信号板；两个都用要分别调 "
          "Modbus RTU Master 与 Master2",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_map() -> str:
    L = ["Modbus RTU 主站速查", "=" * 42, ""]
    L += ["一、MBUS_CTRL（初始化，用 SM0.0 每扫描调用）", ""]
    for name, desc in (
        ("EN", "使能：必须保证每一扫描周期都被使能（用 SM0.0）"),
        ("Mode", "1 = 使能 Modbus 协议功能；0 = 恢复为系统 PPI 协议"),
        ("Baud", "波特率：" + "、".join(str(b) for b in BAUD_TIERS) + "（共 8 档）"),
        ("Parity", "0 = 无校验、1 = 奇校验、2 = 偶校验"),
        ("Port", "0 = CPU 集成 RS485 通讯口；1 = 可选 CM01 信号板"),
        ("Timeout", f"主站等待从站响应的时间，ms，典型 {TIMEOUT_TYPICAL}，"
                    f"范围 {TIMEOUT_MIN} - {TIMEOUT_MAX}"),
        ("Done", "初始化完成，此位会自动置 1"),
        ("Error", "初始化错误代码（只在 Done 为 1 时有效）"),
    ):
        L.append(f"  {_pad(name, 9)}{desc}")
    L += ["", "  初始化错误码："]
    for code, (msg, kind) in CTRL_ERRORS.items():
        L.append(f"    {code:>3}  {_pad(msg, 26)}{kind}")
    L += ["", "二、MBUS_MSG（读写，一条一次事务）", ""]
    for name, desc in (
        ("EN", "使能：**同一时刻只能有一个 MBUS_MSG 使能**"),
        ("First", "读写请求位：每一个新的请求必须用**脉冲**触发"),
        ("Slave", f"从站地址：{SLAVE_MIN} - {SLAVE_MAX}"),
        ("RW", "0 = 读，1 = 写"),
        ("Addr", "00001~0xxxx 数字量输出 / 10001~1xxxx 数字量输入 / "
                 "30001~3xxxx 模拟量输入 / 40001~4xxxx 保持寄存器"),
        ("Count", f"数据个数（位或字）：单条最多 **{MAX_WORDS} 字 / {MAX_BITS} 位**"
                  f"（同一个上限：{MAX_BYTES} 字节）"),
        ("DataPtr", "读回的数据放这里；或要写出的数据从这里取"),
        ("Done", "读写完成位"),
        ("Error", "错误代码（只在 Done 为 1 时有效）"),
    ):
        L.append(f"  {_pad(name, 9)}{desc}")
    L += ["", "  读写错误码（按「先查哪边」分组）："]
    for kind in ("组态", "现场", "从站"):
        L.append(f"    [{kind}]")
        for code, (msg, k) in MSG_ERRORS.items():
            if k == kind:
                L.append(f"      {code:>4}  {msg}")
    L += ["", "三、一圈要多久（本工具的核心算式）", "",
          "  一个字符 = 1 起始 + 8 数据 + 校验位(0 或 1) + 1 停止 = 10 或 11 位",
          "  字符时间 = 位数 ÷ 波特率",
          "  请求帧 8 字节（读）；响应帧 = 5 + 2N 字节（读 N 个寄存器）",
          "  帧间静默 3.5 字符，一问一答之间算两段",
          "",
          "  一次事务 = 请求 + 静默 + 响应 + 静默 + 从站周转时间",
          "  一圈最好 = Σ 每次事务",
          "  一圈最坏 = Σ 每次事务 + 掉线站数 × Timeout",
          "",
          "  → 所以「8 台变频器、9600、每台读 40 字」一圈约 8 秒是算出来的，不是坏了。", ""]
    L += ["四、六个最容易判反的点",
          "  1. **Done 置 1 不等于成功**。Error 只在 Done 为 1 时才有效——"
          "先看 Done 再看 Error，反过来会读到上一次的残留值。",
          "  2. **6 号错误是组态错，3 号错误是现场问题**。看到 6 号去查程序里"
          "是不是两条 MBUS_MSG 同时使能了；看到 3 号才去查线、查从站、查 Timeout。",
          "  3. **1xxxx 和 3xxxx 不能写**。对着数字量输入或模拟量输入发写请求，"
          "从站回 -101 或 103，现象像「从站不支持」，其实是请求本身非法。",
          "  4. **Count 数的是位或字，不是字节**。读 40 个字是 80 字节；"
          "而 120 是**每条指令**的上限，不是一圈的总量。",
          "  5. **主站库 286 字节，从站库 781 字节**。两个数经常被混成一个；"
          "同一台 PLC 既做主站又做从站时，两段库区都要留。",
          "  6. **库用了用户中断**，所以程序里不能 DISI；"
          "「指令一直 Done 不来、Error 也不动」先查有没有禁止中断。", ""]
    L += ["五、两个端口可以同时跑主站",
          "  · 端口 0（CPU 集成 RS485）用指令库 **Modbus RTU Master (v2.0)**",
          "  · 端口 1（CM01 信号板）用指令库 **Modbus RTU Master2 (v2.0)**",
          "  · 只有一个主站时不做区分；两个都用时**必须分别用不同的库**，",
          "    否则两套 MBUS_CTRL / MBUS_MSG 会互相踩。", ""]
    L += ["六、边界"]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


class _BadInput(Exception):
    """`calc` 算不出来（参数认不出、不在官方档位、超过官方上限）。
    以前这些分支 `return` 一句错误文本、`main` 照样退 0——调用方看到的是「算成功了」，
    而同一个脚本的 `check` 路径对同一个坏值退 3。不变式：**`calc` 退 0 ⟺ 真的算出了东西**。"""


def render_calc(args) -> str:
    if not args.baud:
        return ("用法：--baud 9600 --parity none --func 3 --count 40 --slaves 8 "
                "--timeout 1000\n"
                "  例：python modbus_master_check.py calc --baud 9600 --parity none "
                "--func 3 --count 40 --slaves 8 --timeout 1000")
    baud = args.baud
    if baud not in BAUD_TIERS:
        raise _BadInput(f"波特率 {baud} 不在官方 8 档里："
                        f"{', '.join(str(b) for b in BAUD_TIERS)}")
    parity = norm_parity(args.parity or "无")
    if parity is None:
        raise _BadInput(f"校验方式认不出：{args.parity}（写 无 / 奇 / 偶）")
    func = args.func or 3
    if func not in FUNCS:
        raise _BadInput(f"功能码 {func} 不是 1/2/3/4/5/6/15/16")
    # `args.count or 1` 会把 0 悄悄变成 1，于是下面那条「数量必须是正整数」永远走不到——
    # 声明了却发不出的判据比没有判据更坏，所以这里显式判 None。
    count = args.count if args.count is not None else 1
    if count <= 0:
        raise _BadInput("数量必须是正整数")
    limit, unit = count_limit(FUNCS[func][2])
    if count > limit:
        raise _BadInput(f"数量 {count} 个{unit}超过官方单条上限 {limit} 个{unit}"
                        f"（这是每条指令的上限，不是一圈的总量）")
    slaves = args.slaves or 1
    timeout = args.timeout if args.timeout is not None else TIMEOUT_TYPICAL
    turnaround = 0.0
    if args.turnaround:
        turnaround = parse_time_ms(args.turnaround) or 0.0

    t = tx_ms(func, count, baud, parity, turnaround)
    L = ["Modbus RTU 主站时序反算", "=" * 40,
         f"参数：{baud} bps / {parity_txt(parity)} / 功能码 {func} "
         f"（{FUNCS[func][0]}）/ {count} 个 / {slaves} 站 / 超时 {timeout} ms", ""]
    L += [f"一个字符 = {t['bits']} 位 → {t['char_ms']:.3f} ms",
          f"请求帧 {t['req']} 字节 → {fmt_ms(t['t_req'])}",
          f"响应帧 {t['resp']} 字节 → {fmt_ms(t['t_resp'])}",
          f"帧间静默 {SILENT_CHARS} 字符 × 2 → {fmt_ms(t['gap_ms'])}"]
    if turnaround:
        L.append(f"从站周转 {fmt_ms(turnaround)}")
    L += [f"**一次事务 ≈ {fmt_ms(t['total'])}**", ""]
    L.append(f"一圈（{slaves} 站全部正常）≈ {fmt_ms(t['total'] * slaves)}")
    if slaves > 1:
        L.append(f"一圈（其中 1 站掉线）≈ "
                 f"{fmt_ms(t['total'] * (slaves - 1) + timeout)}")
        L.append(f"一圈（全部掉线）≈ {fmt_ms(timeout * slaves)}")
    if timeout < t["total"]:
        L += ["", f"**警告**：超时 {timeout} ms 小于一次事务的 {fmt_ms(t['total'])}，"
                  "每条都会报 3 号错误（接收超时）。"
                  f"建议至少设到 {int(t['total'] * 1.5)} ms"]
    elif timeout < t["total"] * 1.5:
        L += ["", f"提示：超时只比事务时间多一点点，建议设到 "
                  f"{int(t['total'] * 1.5)} ms 以上留余量"]
    if args.require:
        req = parse_time_ms(args.require)
        if req:
            tot = t["total"] * slaves
            if tot > req:
                L += ["", f"**不达标**：一圈 {fmt_ms(tot)} 超过要求的 {fmt_ms(req)}"]
                need = req / slaves
                L.append(f"  要达到 {fmt_ms(req)} 一圈，单站事务必须 ≤ {fmt_ms(need)}；")
                best = None
                for b in BAUD_TIERS:
                    if b <= baud:
                        continue
                    tt = tx_ms(func, count, b, parity, turnaround)
                    if tt["total"] * slaves <= req:
                        best = (b, tt["total"])
                        break
                if best:
                    L.append(f"  在现有 Count 下，波特率提到 **{best[0]}** 就够"
                             f"（单站 {fmt_ms(best[1])}）")
                else:
                    L.append("  提高波特率也不够，必须减少每条的 Count 或拆到两个端口")
            else:
                L.append("")
                L.append(f"满足要求：一圈 {fmt_ms(tot)} ≤ {fmt_ms(req)}")
    return "\n".join(L)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """站号,读写,功能码,地址,字数,请求触发,名称
5,读,3,40001,40,脉冲,1号泵 频率与状态
5,读,3,40041,20,上一条Done,1号泵 报警字
6,读,3,40001,40,上一条Done,2号泵 频率与状态
6,读,3,40041,20,上一条Done,2号泵 报警字
7,读,3,40001,40,上一条Done,3号泵 频率与状态
7,读,3,40041,20,上一条Done,3号泵 报警字
8,读,3,40001,40,上一条Done,4号泵 频率与状态
8,读,3,40041,20,上一条Done,4号泵 报警字
9,读,4,30001,8,上一条Done,温度模块 8 路
9,写,6,40010,1,上一条Done,温度模块 设定值
10,读,3,40001,130,上一条Done,超长块（故意）
11,读,1,00001,16,常ON,启动按钮组（故意）
0,读,3,40001,4,并行,广播地址（故意）
12,读,2,10001,8,并行,开关量输入（故意）
13,写,16,10001,4,上一条Done,写输入区（故意）
14,读,3,4x001,,上一条Done,地址乱写（故意）
"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Modbus RTU 主站轮询时序与资源核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="打印 MBUS_CTRL / MBUS_MSG 管脚、错误码与时序算式")
    sub.add_parser("demo", help="打印示例轮询表")

    c = sub.add_parser("calc", help="按波特率/功能码/数量反算一圈时间")
    c.add_argument("--baud", type=int, help="波特率，如 9600")
    c.add_argument("--parity", help="校验：无 / 奇 / 偶")
    c.add_argument("--func", type=int, help="功能码 1/2/3/4/5/6/15/16，默认 3")
    c.add_argument("--count", type=int, help="数量（位或字）")
    c.add_argument("--slaves", type=int, help="轮询几站")
    c.add_argument("--timeout", type=int, help="超时 ms，默认 1000")
    c.add_argument("--turnaround", help="从站周转时间，如 20ms")
    c.add_argument("--require", help="刷新要求，如 2s")

    p = sub.add_parser("check", help="核对轮询表")
    p.add_argument("table", help="轮询表 CSV")
    p.add_argument("--baud", type=int, help="波特率，如 9600 / 19200 / 38400")
    p.add_argument("--parity", help="校验：无 / 奇 / 偶")
    p.add_argument("--port", type=int, help="端口 0/1")
    p.add_argument("--timeout", type=int, help="超时 ms")
    p.add_argument("--turnaround", help="从站周转时间，如 20ms")
    p.add_argument("--require", help="刷新要求，如 2s")
    p.add_argument("--cm01", action="store_true", help="端口 1 的 CM01 信号板已组态")
    p.add_argument("--library", type=int, help="主站库 V 区起始字节地址")
    p.add_argument("--v-size", dest="v_size", type=int, help="V 区总大小，单位 KB")
    p.add_argument("--hold-start", dest="hold_start", type=int,
                   help="保持寄存器区起始字节地址（查与库区重叠）")
    p.add_argument("--max-hold", dest="max_hold", type=int,
                   help="保持寄存器区字数（查与库区重叠）")
    p.add_argument("--awl", help="STL 导出文件，用于查 DISI")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "calc":
        try:
            print(render_calc(args))
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        return 0

    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    parity = norm_parity(args.parity) if args.parity else None
    if args.parity and parity is None:
        print(f"校验方式认不出：{args.parity}（写 无 / 奇 / 偶 或 0/1/2）",
              file=sys.stderr)
        return 3
    # 端口**不在这里**挡越界值：3 要让 L3 报出来，提前退 3 会把 L3 变成死代码

    cfg = {
        "baud": args.baud, "parity": parity, "port": args.port,
        "timeout": args.timeout, "cm01": args.cm01,
        "turnaround": parse_time_ms(args.turnaround) if args.turnaround else 0.0,
        "require": parse_time_ms(args.require) if args.require else None,
        "library": args.library, "v_size": args.v_size,
        "hold_start": args.hold_start, "max_hold": args.max_hold,
        "awl": args.awl,
    }
    for key, raw in (("turnaround", args.turnaround), ("require", args.require)):
        if raw and cfg[key] is None:
            print(f"时间认不出：{raw}（写 20ms / 2s 这种）", file=sys.stderr)
            return 3

    findings, blind = check(rows, cfg)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind,
                          "config": {k: v for k, v in cfg.items() if k != "awl"}, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(rows, findings, blind, cfg))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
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
