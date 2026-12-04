#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""freeport_check.py — 自由口通信（Freeport）组态核对（纯离线）。

为什么值得单做一个：包内讲「串口通信」的地方只有 `modbus_map.py`（Modbus 点表映射）
与 `conn_budget.py`（以太网连接资源），**自由口这一层一直是空白**。而现场关于串口的问题
几乎全是「收不到」和「收到半截」：

  「RCV 写了就是不进中断」
  「收到第一条就再也收不到了」
  「两条报文粘在一起，长度一会儿 8 一会儿 16」
  「XMT 发了没反应，示波器上一点波形都没有」
  「字符中断里存下来的数据对不上」

这类问题八成不是接线，是**起始/结束条件没配成对**。官方把两张控制字节表、
六种起始条件、六种结束条件全写明了（本轮逐页核实）：

  | 项 | 官方值 |
  |---|---|
  | 字符格式 | 1 起始位 + **7 或 8 位**字符 + 1 奇/偶校验位**或没有** + **1 停止位** |
  | 波特率 | **1200 / 2400 / 4800 / 9600 / 19200 / 38400 / 57600 / 115200**（8 档） |
  | 端口 | 端口 0 = SMB30/SMB87/SMB86；端口 1 = SMB130/SMB187/SMB186 |
  | 缓冲区 | 首字节 = 字符个数，随后是数据字节；**最多 255 个字符** |
  | 起始/结束字符 | **都计入数据字节**（"如果接收的消息中包括了起始或结束字符，则它们也算数据字节"） |
  | 最大字符数 SMB94 | **即使不当作结束条件，也必须指定**（1~255） |
  | 起始条件 | **6 种**，可组合，**必须全部满足**才开始接收 |
  | 结束条件 | **6 种**，可组合，**只要一个满足**就结束 |
  | 半双工 | **XMT 与 RCV 不能同时有效** |
  | 中断事件 | 发送完成 **9 / 26**、接收完成 **23 / 24**、字符接收 **8 / 25**（端口 0 / 端口 1） |

四条最容易判反的：

  1. **SMB94 不是「可选」的。** 官方原话：「即使最大字符计数不被专门用作接收结束条件，
     也必须指定最大字符个数。」不指定时 **SM86.6 会置位**（输入参数错误），
     而且缓冲区之后的数据会被覆盖。这是「RCV 写了不进中断」的第一大原因。
  2. **起始条件要全满足，结束条件只要一个。** 两个方向相反，记反了就会配出
     「永远等不到起始」或者「第一帧就结束」的组态。
  3. **空闲线时间填 0 就不再是「空闲线检测」，而变成了「任意字符」。**
     官方把「任意字符」明确定义成「空闲线检测的特例（SMW90 = 0）」——
     所以 `il=1 且 SMW90=0` 时，RCV 一执行就立刻开始收，不再等总线空闲。
  4. **`en=0` 单独置位不会立刻停。** 官方要求「设置 SM87.7 = 0，**同时**再调用 RCV 指令」
     才立即终止——只写 `SMB87 = 0` 而不再调用一次，接收状态会一直挂着，
     接着执行 XMT 就发不出去（半双工被占着）。

它查这些（F 系列）：

  F0   端口 / 模式 / 校验 / 起始条件 / 结束条件 / 控制字节认不出
  F1   波特率不在官方 8 档里
  F2   数据位不是 7 或 8 / 停止位不是 1
  F3   控制字节的字节值与声明的波特率、数据位、校验、模式不符
  F4   接收控制字节与声明的起始条件不符（6 种组合逐位对）
  F5   起始条件一个都没设（il=0、sc=0、bk=0）
  F6   最大字符数没指定或不在 1~255
  F7   结束条件只靠最大字符数（没结束字符也没定时器）
  F8   用起始字符但 SMB88 没设 / 用结束字符但 SMB89 没设
  F9   用定时器但 SMW92 = 0 / 声明空闲线检测但 SMW90 = 0（其实是任意字符）
  F10  XMT 与 RCV 同时有效（半双工冲突）
  F11  中断事件号与端口、用途不符
  F12  缓冲区重叠 / 缓冲区装不下最大字符数

用法：
  python freeport_check.py demo
  python freeport_check.py map
  python freeport_check.py calc --baud 9600 --data 8 --parity 无 --port 0
  python freeport_check.py calc --start 空闲线 --end 字符间定时器 --idle 5 --timeout 5
  python freeport_check.py check 串口组态.csv [--json]

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只核对组态表，不读工程、不连串口、不发任何字节**。SMB86/SMB186 状态字节
每一位的**位号**官方页上是一张图片，正文只给了字母（n/r/e/t/c/P）与两个能确认的点
（**b6 = r**、例程里 **b2 当「字符间超时」用**），其余位号**不猜**——所以本包不按
「SM86.x = 1」判错，只按字母含义提示。校验位 pp 的 `01 / 11` 哪个是偶哪个是奇，
官方页文字没给，只有 `00 = 无校验` 有官方例程佐证，所以 `01 / 11` 标 `inferred`。
实际波形、终端电阻、屏蔽接地、对方设备的协议时序，离线一律看不到。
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

MAX_CHARS = 255                 # 官方：缓冲区最多 255 个字符
MAX_IDLE_MS = 65535             # SMW90 是字
PORTS = (0, 1)

# 官方：1200、2400、4800、9600、19200、38400、57600、115200
BAUD_CODES = {38400: 0b000, 19200: 0b001, 9600: 0b010, 4800: 0b011,
              2400: 0b100, 1200: 0b101, 115200: 0b110, 57600: 0b111}
BAUDS = tuple(sorted(BAUD_CODES))

# 官方例程佐证：SMB30 = 2#00001001 就是「自由口 + 9600 + 8 位 + 无校验」
# 位布局：pp(7-6) d(5) bbb(4-2) mm(1-0)
MODE_PPI_SLAVE = "PPI从站"
MODE_FREEPORT = "自由口"
MODE_PPI_MASTER = "PPI主站"
MODE_CODES = {MODE_PPI_SLAVE: 0b00, MODE_FREEPORT: 0b01, MODE_PPI_MASTER: 0b10}
MODE_ALIAS = {
    "自由口": MODE_FREEPORT, "自由端口": MODE_FREEPORT, "freeport": MODE_FREEPORT,
    "ppp": MODE_FREEPORT, "1": MODE_FREEPORT,
    "ppi从站": MODE_PPI_SLAVE, "从站": MODE_PPI_SLAVE, "ppislave": MODE_PPI_SLAVE,
    "0": MODE_PPI_SLAVE,
    "ppi主站": MODE_PPI_MASTER, "主站": MODE_PPI_MASTER, "ppimaster": MODE_PPI_MASTER,
    "2": MODE_PPI_MASTER,
}

PARITY_NONE = "无"
PARITY_EVEN = "偶"
PARITY_ODD = "奇"
# 官方例程只佐证了 00 = 无校验；01/11 的对应关系来自经典 S7-200 口径，标 inferred
PARITY_CODES = {PARITY_NONE: 0b00, PARITY_EVEN: 0b01, PARITY_ODD: 0b11}
PARITY_ALIAS = {
    "无": PARITY_NONE, "无校验": PARITY_NONE, "none": PARITY_NONE, "n": PARITY_NONE,
    "偶": PARITY_EVEN, "偶校验": PARITY_EVEN, "even": PARITY_EVEN, "e": PARITY_EVEN,
    "奇": PARITY_ODD, "奇校验": PARITY_ODD, "odd": PARITY_ODD, "o": PARITY_ODD,
}

# 六种起始条件（官方原文的组合）
START_IDLE = "空闲线"
START_CHAR = "起始字符"
START_IDLE_CHAR = "空闲线+起始字符"
START_BREAK = "断开"
START_BREAK_CHAR = "断开+起始字符"
START_ANY = "任意字符"
START_MODES = (START_IDLE, START_CHAR, START_IDLE_CHAR,
               START_BREAK, START_BREAK_CHAR, START_ANY)
START_BITS = {                       # (il, sc, bk)
    START_IDLE: (1, 0, 0),
    START_CHAR: (0, 1, 0),
    START_IDLE_CHAR: (1, 1, 0),
    START_BREAK: (0, 0, 1),
    START_BREAK_CHAR: (0, 1, 1),
    START_ANY: (1, 0, 0),            # 与空闲线同三位，差别在 SMW90 = 0
}
START_ALIAS = {
    "空闲线": START_IDLE, "空闲线检测": START_IDLE, "idle": START_IDLE,
    "起始字符": START_CHAR, "起始字符检测": START_CHAR, "startchar": START_CHAR,
    "空闲线+起始字符": START_IDLE_CHAR, "空闲线和起始字符": START_IDLE_CHAR,
    "断开": START_BREAK, "断开检测": START_BREAK, "break": START_BREAK,
    "断开+起始字符": START_BREAK_CHAR, "断开和起始字符": START_BREAK_CHAR,
    "任意字符": START_ANY, "任意": START_ANY, "any": START_ANY,
}

# 六种结束条件（可组合）
END_CHAR = "结束字符"
END_CHAR_GAP = "字符间定时器"
END_MSG_TIMER = "消息定时器"
END_MAX = "最大字符数"
END_PARITY = "校验错误"
END_USER = "用户终止"
END_MODES = (END_CHAR, END_CHAR_GAP, END_MSG_TIMER, END_MAX, END_PARITY, END_USER)
END_ALIAS = {
    "结束字符": END_CHAR, "结束字符检测": END_CHAR, "endchar": END_CHAR,
    "字符间定时器": END_CHAR_GAP, "字符间超时": END_CHAR_GAP,
    "字符间隔定时器": END_CHAR_GAP, "chargap": END_CHAR_GAP,
    "消息定时器": END_MSG_TIMER, "消息超时": END_MSG_TIMER,
    "信息定时器": END_MSG_TIMER, "msgtimer": END_MSG_TIMER,
    "最大字符数": END_MAX, "最大字符计数": END_MAX, "maxchars": END_MAX,
    "校验错误": END_PARITY, "奇偶校验错误": END_PARITY, "parity": END_PARITY,
    "用户终止": END_USER, "用户结束": END_USER, "user": END_USER,
}

# 官方：端口 0 / 端口 1 的六种事件号
EVENTS = {
    ("发送完成", 0): 9, ("发送完成", 1): 26,
    ("接收完成", 0): 23, ("接收完成", 1): 24,
    ("字符接收", 0): 8, ("字符接收", 1): 25,
}
EVENT_BY_NO = {v: k for k, v in EVENTS.items()}
EVENT_USE_ALIAS = {
    "发送完成": "发送完成", "发送": "发送完成", "xmt": "发送完成",
    "接收完成": "接收完成", "接收": "接收完成", "rcv": "接收完成",
    "字符接收": "字符接收", "字符": "字符接收", "char": "字符接收",
}

CHECK_CODES = ("F0", "F1", "F2", "F3", "F4", "F5",
               "F6", "F7", "F8", "F9", "F10", "F11", "F12")

CTRL_REG = {0: "SMB30", 1: "SMB130"}
RCTRL_REG = {0: "SMB87", 1: "SMB187"}
STATUS_REG = {0: "SMB86", 1: "SMB186"}
STARTCHAR_REG = {0: "SMB88", 1: "SMB188"}
ENDCHAR_REG = {0: "SMB89", 1: "SMB189"}
IDLE_REG = {0: "SMW90", 1: "SMW190"}
TIMEOUT_REG = {0: "SMW92", 1: "SMW192"}
MAXCHR_REG = {0: "SMB94", 1: "SMB194"}

COL_ALIAS = {
    "port": ("port", "端口", "口", "端口号"),
    "name": ("name", "名称", "说明", "设备"),
    "mode": ("mode", "模式", "协议", "工作模式"),
    "baud": ("baud", "波特率", "速率"),
    "data": ("data", "数据位", "字符位数"),
    "parity": ("parity", "校验", "校验位", "奇偶校验"),
    "stop": ("stop", "停止位"),
    "ctrl": ("ctrl", "控制字节", "smb30", "smb130"),
    "rctrl": ("rctrl", "接收控制字节", "smb87", "smb187"),
    "start_mode": ("start_mode", "起始条件", "起始方式"),
    "end_mode": ("end_mode", "结束条件", "结束方式"),
    "start_char": ("start_char", "起始字符", "smb88", "smb188"),
    "end_char": ("end_char", "结束字符", "smb89", "smb189"),
    "idle": ("idle", "空闲线", "空闲线时间", "smw90", "smw190"),
    "timeout": ("timeout", "超时", "超时时间", "smw92", "smw192"),
    "max_chars": ("max_chars", "最大字符数", "最大字符", "smb94", "smb194"),
    "tx_buf": ("tx_buf", "发送缓冲", "发送缓冲区", "xmt缓冲"),
    "rx_buf": ("rx_buf", "接收缓冲", "接收缓冲区", "rcv缓冲"),
    "buf_size": ("buf_size", "缓冲区大小", "缓冲大小"),
    "tx_active": ("tx_active", "xmt执行中", "发送中", "xmt有效"),
    "rx_active": ("rx_active", "rcv执行中", "接收中", "rcv有效"),
    "int_event": ("int_event", "中断事件号", "事件号"),
    "int_use": ("int_use", "中断用途", "用途", "中断类型"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).lower().replace(" ", "").replace(",", "")
    if not s:
        return None
    if s.startswith("16#"):
        try:
            return int(s[3:], 16)
        except ValueError:
            return None
    if s.startswith("2#"):
        try:
            return int(s[2:], 2)
        except ValueError:
            return None
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_baud(v) -> int | None:
    s = _s(v).lower().replace(" ", "")
    for junk in ("bps", "波特", "hz"):
        s = s.replace(junk, "")
    if not s:
        return None
    try:
        b = int(float(s))
    except ValueError:
        return None
    return b if b in BAUD_CODES else None


def parse_port(v) -> int | None:
    s = _s(v).lower().replace(" ", "")
    for pre in ("port", "端口", "p"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    if not s:
        return None
    try:
        n = int(float(s))
    except ValueError:
        return None
    return n if n in PORTS else None


def parse_mode(v) -> str | None:
    return MODE_ALIAS.get(_s(v).lower().replace(" ", ""))


def parse_parity(v) -> str | None:
    return PARITY_ALIAS.get(_s(v).lower().replace(" ", ""))


def parse_start(v) -> str | None:
    return START_ALIAS.get(_s(v).lower().replace(" ", "").replace("／", "/"))


def parse_end_list(v) -> list[str]:
    """结束条件可以写多个，用 / 、 , + 空格分隔。"""
    out: list[str] = []
    for chunk in re.split(r"[/、,，+＋\s]+", _s(v)):
        if not chunk:
            continue
        k = END_ALIAS.get(chunk.lower().replace(" ", ""))
        if k and k not in out:
            out.append(k)
    return out


def parse_bool(v) -> bool | None:
    s = _s(v).lower().replace(" ", "")
    if not s:
        return None                      # 空 = 没填，不当成「空闲」
    if s in ("是", "y", "yes", "true", "1", "有效", "执行中", "进行中", "开", "√", "t", "有"):
        return True
    if s in ("否", "n", "no", "false", "0", "无效", "关", "空闲", "×", "-", "无", "f"):
        return False
    return None


def parse_event(v) -> int | None:
    return parse_int(v)


def parse_use(v) -> str | None:
    return EVENT_USE_ALIAS.get(_s(v).lower().replace(" ", ""))


def parse_vb(v) -> int | None:
    s = _s(v).upper().replace(" ", "")
    for pre in ("VB", "VW", "VD", "V"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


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
    if "port" not in mapping.values():
        return [], ("表头里至少要有「端口」一列（0 或 1，别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "port": parse_port(g.get("port")),
            "port_raw": _s(g.get("port")),
            "name": _s(g.get("name")),
            "mode": parse_mode(g.get("mode")),
            "mode_raw": _s(g.get("mode")),
            "baud": parse_baud(g.get("baud")),
            "baud_raw": _s(g.get("baud")),
            "data": parse_int(g.get("data")),
            "parity": parse_parity(g.get("parity")),
            "parity_raw": _s(g.get("parity")),
            "stop": parse_int(g.get("stop")),
            "ctrl": parse_int(g.get("ctrl")),
            "ctrl_raw": _s(g.get("ctrl")),
            "rctrl": parse_int(g.get("rctrl")),
            "rctrl_raw": _s(g.get("rctrl")),
            "start_mode": parse_start(g.get("start_mode")),
            "start_raw": _s(g.get("start_mode")),
            "end_modes": parse_end_list(g.get("end_mode")),
            "end_raw": _s(g.get("end_mode")),
            "start_char": parse_int(g.get("start_char")),
            "end_char": parse_int(g.get("end_char")),
            "idle": parse_int(g.get("idle")),
            "timeout": parse_int(g.get("timeout")),
            "max_chars": parse_int(g.get("max_chars")),
            "tx_buf": parse_vb(g.get("tx_buf")),
            "rx_buf": parse_vb(g.get("rx_buf")),
            "buf_size": parse_int(g.get("buf_size")),
            "tx_active": parse_bool(g.get("tx_active")),
            "rx_active": parse_bool(g.get("rx_active")),
            "int_event": parse_event(g.get("int_event")),
            "int_use": parse_use(g.get("int_use")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 位运算
def build_ctrl(mode: str, baud: int, data: int, parity: str) -> int:
    """按官方位布局拼 SMB30/SMB130。"""
    return ((PARITY_CODES[parity] << 6) | ((0 if data == 8 else 1) << 5)
            | (BAUD_CODES[baud] << 2) | MODE_CODES[mode])


def decode_ctrl(v: int) -> dict:
    pp = (v >> 6) & 0b11
    d = (v >> 5) & 0b1
    bbb = (v >> 2) & 0b111
    mm = v & 0b11
    baud = next((b for b, c in BAUD_CODES.items() if c == bbb), None)
    parity = next((p for p, c in PARITY_CODES.items() if c == pp), None)
    mode = next((m for m, c in MODE_CODES.items() if c == mm), None)
    return {"pp": pp, "d": d, "bbb": bbb, "mm": mm,
            "baud": baud, "data": 8 if d == 0 else 7,
            "parity": parity, "mode": mode}


def build_rctrl(start_mode: str, idle: int | None, end_modes: list[str]) -> int:
    il, sc, bk = START_BITS[start_mode]
    ec = 1 if END_CHAR in end_modes else 0
    if END_MSG_TIMER in end_modes:
        cm, tmr = 1, 1
    elif END_CHAR_GAP in end_modes:
        cm, tmr = 0, 1
    else:
        cm, tmr = 0, 0
    return (1 << 7) | (sc << 6) | (ec << 5) | (il << 4) | (cm << 3) | (tmr << 2) | (bk << 1)


def decode_rctrl(v: int) -> dict:
    return {"en": (v >> 7) & 1, "sc": (v >> 6) & 1, "ec": (v >> 5) & 1,
            "il": (v >> 4) & 1, "cm": (v >> 3) & 1, "tmr": (v >> 2) & 1,
            "bk": (v >> 1) & 1}


def start_of_bits(il: int, sc: int, bk: int, idle: int | None) -> str | None:
    """从三位反推起始条件；il=1 且 idle=0 时是「任意字符」。"""
    if (il, sc, bk) == (1, 0, 0):
        return START_ANY if idle == 0 else START_IDLE
    for name, bits in START_BITS.items():
        if bits == (il, sc, bk) and name != START_ANY:
            return name
    return None


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["name"]:
        return r["name"]
    if r["port"] is not None:
        return f"端口{r['port']}"
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def check(rows: list[dict]) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- F0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["port"] is None:
            _add(findings, "F0", "ERROR", w,
                 f"端口「{r['port_raw']}」认不出——只有端口 0（本体 RS485）与端口 1（信号板）")
        if r["mode_raw"] and r["mode"] is None:
            _add(findings, "F0", "ERROR", w,
                 f"模式「{r['mode_raw']}」认不出——写「自由口」「PPI从站」或「PPI主站」")
        if r["parity_raw"] and r["parity"] is None:
            _add(findings, "F0", "ERROR", w,
                 f"校验「{r['parity_raw']}」认不出——写「无」「偶」或「奇」")
        if r["start_raw"] and r["start_mode"] is None:
            _add(findings, "F0", "ERROR", w,
                 f"起始条件「{r['start_raw']}」认不出——官方只有 6 种："
                 "空闲线 / 起始字符 / 空闲线+起始字符 / 断开 / 断开+起始字符 / 任意字符")
        if r["end_raw"] and not r["end_modes"]:
            _add(findings, "F0", "ERROR", w,
                 f"结束条件「{r['end_raw']}」认不出——写「结束字符」「字符间定时器」"
                 "「消息定时器」「最大字符数」，多个用 / 分隔")
        for key, raw in (("ctrl", r["ctrl_raw"]), ("rctrl", r["rctrl_raw"])):
            if raw and r[key] is None:
                _add(findings, "F0", "ERROR", w,
                     f"控制字节「{raw}」认不出——写 16#09 / 2#00001001 / 9 都行")

    # ---- F1/F2：串口参数 ------------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["baud_raw"] and r["baud"] is None:
            _add(findings, "F1", "ERROR", w,
                 f"波特率「{r['baud_raw']}」不在官方 8 档里——只能是 "
                 "1200 / 2400 / 4800 / 9600 / 19200 / 38400 / 57600 / 115200")
        if r["data"] is not None and r["data"] not in (7, 8):
            _add(findings, "F2", "ERROR", w,
                 f"数据位填了 {r['data']}——官方字符格式只有 **7 或 8 位**")
        if r["stop"] is not None and r["stop"] != 1:
            _add(findings, "F2", "ERROR", w,
                 f"停止位填了 {r['stop']}——官方字符格式是「**一个**停止位」，没有 1.5/2 的选项")

    # ---- F3：控制字节与声明参数是否一致 ---------------------------------- #
    for r in rows:
        if r["ctrl"] is None:
            continue
        w = _label(r)
        d = decode_ctrl(r["ctrl"])
        reg = CTRL_REG.get(r["port"], "SMB30")
        if r["mode"] is not None and d["mode"] is not None and d["mode"] != r["mode"]:
            _add(findings, "F3", "ERROR", w,
                 f"{reg} = 16#{r['ctrl']:02X} 解出来是「{d['mode']}」，"
                 f"可表里写的是「{r['mode']}」——自由口的模式位 mm 是 **01**，"
                 "写成 00 就是 PPI 从站，串口会被 PPI 占着，自由口指令一个都不执行")
        if r["baud"] is not None and d["baud"] is not None and d["baud"] != r["baud"]:
            _add(findings, "F3", "ERROR", w,
                 f"{reg} = 16#{r['ctrl']:02X} 解出来的波特率是 {d['baud']}，"
                 f"可表里写的是 {r['baud']}——bbb 三位是 "
                 "000=38400 / 001=19200 / 010=9600 / 011=4800 / "
                 "100=2400 / 101=1200 / 110=115200 / 111=57600")
        if r["data"] is not None and d["data"] != r["data"]:
            _add(findings, "F3", "ERROR", w,
                 f"{reg} = 16#{r['ctrl']:02X} 的数据位是 {d['data']} 位，"
                 f"可表里写的是 {r['data']} 位——d 位是 **0 = 8 位、1 = 7 位**，方向别记反")
        if r["parity"] is not None and d["parity"] is not None and d["parity"] != r["parity"]:
            _add(findings, "F3", "ERROR", w,
                 f"{reg} = 16#{r['ctrl']:02X} 的校验是「{d['parity']}」，"
                 f"可表里写的是「{r['parity']}」——pp 两位：00 与 10 都是无校验、"
                 "01 偶、11 奇（01/11 的对应关系标 inferred，00 = 无校验有官方例程佐证）")

    # ---- F4/F5：接收控制字节与起始条件 ---------------------------------- #
    for r in rows:
        w = _label(r)
        reg = RCTRL_REG.get(r["port"], "SMB87")
        if r["rctrl"] is None:
            continue
        d = decode_rctrl(r["rctrl"])
        if d["en"] == 0 and r["rx_active"]:
            _add(findings, "F5", "ERROR", w,
                 f"{reg} = 16#{r['rctrl']:02X} 的 en 位（**b7**）是 0，"
                 "可表里写的是「RCV 执行中 = 是」——en=0 就是禁用接收，"
                 "这时调用 RCV 也不会收任何字节；要恢复得把 b7 置 1 再调一次 RCV")
        if (d["il"], d["sc"], d["bk"]) == (0, 0, 0):
            _add(findings, "F5", "ERROR", w,
                 f"{reg} = 16#{r['rctrl']:02X} 的 il / sc / bk 三位全是 0——"
                 "官方要求「必须为接收信息功能操作定义一个起始条件」，"
                 "没有起始条件 RCV 就一直等，表现是「写了 RCV 但中断永远不进」")
            continue
        if r["start_mode"] is None:
            continue
        want = START_BITS[r["start_mode"]]
        if (d["il"], d["sc"], d["bk"]) != want:
            got = start_of_bits(d["il"], d["sc"], d["bk"], r["idle"])
            _add(findings, "F4", "ERROR", w,
                 f"{reg} = 16#{r['rctrl']:02X} 解出来的起始条件是"
                 f"「{got or '认不出'}」，可表里写的是「{r['start_mode']}」——"
                 "il / sc / bk 三位决定起始方式："
                 "空闲线 il=1 sc=0 bk=0、起始字符 il=0 sc=1 bk=0、"
                 "两者都要 il=1 sc=1 bk=0、断开 bk=1")

    # ---- F6/F7：结束条件与最大字符数 ------------------------------------ #
    for r in rows:
        w = _label(r)
        reg_max = MAXCHR_REG.get(r["port"], "SMB94")
        if r["max_chars"] is None:
            _add(findings, "F6", "ERROR", w,
                 f"最大字符数（{reg_max}）没指定——官方原话："
                 "「即使最大字符计数不被专门用作接收结束条件，也必须指定最大字符个数」。"
                 "不指定时状态字节的 r 位（**b6**）会置位（输入参数错误），"
                 "而且接收缓冲区之后的数据会被覆盖")
        elif r["max_chars"] < 1 or r["max_chars"] > MAX_CHARS:
            _add(findings, "F6", "ERROR", w,
                 f"最大字符数 = {r['max_chars']}——官方范围是 **1~255**，"
                 "超出后 RCV 直接报参数错误")
        if r["end_modes"] and r["end_modes"] == [END_MAX]:
            _add(findings, "F7", "WARN", w,
                 "结束条件只靠「最大字符数」——报文短于这个数时 RCV 不会结束，"
                 "要等下一帧把长度凑满，于是两帧粘成一条、长度一会儿 8 一会儿 16。"
                 "建议再加一个「结束字符」或「字符间定时器」")
        if not r["end_modes"] and r["max_chars"] is not None:
            _add(findings, "F7", "WARN", w,
                 "结束条件一个都没写——那就只能靠最大字符数兜底，"
                 "报文长度不固定时一定会粘帧")

    # ---- F8/F9：字符与定时器 -------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["start_mode"] in (START_CHAR, START_IDLE_CHAR, START_BREAK_CHAR) \
                and r["start_char"] is None:
            _add(findings, "F8", "ERROR", w,
                 f"起始条件用了「{r['start_mode']}」，但起始字符"
                 f"（{STARTCHAR_REG.get(r['port'], 'SMB88')}）没填——"
                 "sc=1 时 RCV 会拿这个字节去比对，填 0 就等于只认 0x00 这一个字节")
        if END_CHAR in r["end_modes"] and r["end_char"] is None:
            _add(findings, "F8", "ERROR", w,
                 f"结束条件用了「结束字符」，但结束字符"
                 f"（{ENDCHAR_REG.get(r['port'], 'SMB89')}）没填——"
                 "ec=1 时收到这个字节就结束，填 0 就是「收到 0x00 就断」")
        if (END_CHAR_GAP in r["end_modes"] or END_MSG_TIMER in r["end_modes"]) \
                and not r["timeout"]:
            _add(findings, "F9", "ERROR", w,
                 f"结束条件用了定时器，但超时时间（{TIMEOUT_REG.get(r['port'], 'SMW92')}）"
                 "是 0 或没填——0 ms 等于「一启动就超时」，"
                 "表现是 RCV 进去马上就出来、缓冲区里一个字符都没有")
        if r["start_mode"] == START_IDLE and not r["idle"]:
            _add(findings, "F9", "ERROR", w,
                 f"起始条件写的是「空闲线」，但空闲线时间"
                 f"（{IDLE_REG.get(r['port'], 'SMW90')}）是 0 或没填——"
                 "官方把 SMW90 = 0 明确定义成「任意字符」这个特例："
                 "RCV 一执行就立刻开始收，不再等总线空闲，"
                 "于是前一帧的尾巴会被当成新帧的开头")

    # ---- F10：半双工冲突 ------------------------------------------------ #
    for r in rows:
        if r["tx_active"] and r["rx_active"]:
            _add(findings, "F10", "ERROR", _label(r),
                 "XMT 与 RCV 同时有效——官方：端口是**半双工** RS-485 芯片，"
                 "「XMT 指令和 RCV 指令不能同时有效」。"
                 "RCV 一启动就一直占着口，这时候发 XMT 什么都不会发出去。"
                 "做法是在发送完成中断里启动 RCV、在接收完成中断里启动 XMT，"
                 "发之前先 SM87.7 = 0 再调一次 RCV 把接收停掉")

    # ---- F11：中断事件号 ------------------------------------------------ #
    for r in rows:
        if r["int_event"] is None:
            continue
        w = _label(r)
        want = EVENTS.get((r["int_use"], r["port"])) if r["int_use"] else None
        got = EVENT_BY_NO.get(r["int_event"])
        if want is not None and r["int_event"] != want:
            _add(findings, "F11", "ERROR", w,
                 f"端口 {r['port']} 的「{r['int_use']}」事件号是 **{want}**，"
                 f"表里写的是 {r['int_event']}"
                 + (f"（{got[0]}，端口 {got[1]}）" if got else "（这个号不是自由口的）")
                 + "——发送完成 9/26、接收完成 23/24、字符接收 8/25（端口 0/端口 1）")
        elif want is None and got is not None:
            port_txt = f"端口 {r['port']}" if r["port"] is not None else "一个认不出的端口"
            _add(findings, "F11", "ERROR", w,
                 f"事件号 {r['int_event']} 是端口 {got[1]} 的「{got[0]}」，"
                 f"可表里写的是{port_txt}——两个口的号不通用")

    # ---- F12：缓冲区 ---------------------------------------------------- #
    spans = []
    for r in rows:
        for key, kind in (("tx_buf", "发送"), ("rx_buf", "接收")):
            start = r[key]
            if start is None:
                continue
            size = r["buf_size"] or (r["max_chars"] or 0) + 1
            spans.append((start, start + size - 1, _label(r), kind))
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            a, b = spans[i], spans[j]
            if a[0] <= b[1] and b[0] <= a[1]:
                where = a[2] if a[2] != b[2] else a[2]
                who = (f"{a[2]} 的{a[3]}缓冲" if a[2] != b[2]
                       else f"{a[2]} 的{a[3]}与{b[3]}缓冲")
                other = "" if a[2] == b[2] else f" 与 {b[2]} 的{b[3]}缓冲"
                _add(findings, "F12", "ERROR", where,
                     f"{who} VB{a[0]}~VB{a[1]}{other} VB{b[0]}~VB{b[1]} 重叠——"
                     "发送缓冲被 RCV 写掉、或接收缓冲被 XMT 覆盖，"
                     "现象是「发出去的内容自己变了」或者「收到的数据一半是旧的」")
    for r in rows:
        if r["rx_buf"] is None or r["max_chars"] is None:
            continue
        # 首字节放长度，所以至少要 max_chars + 1
        need = r["max_chars"] + 1
        if r["buf_size"] is not None and r["buf_size"] < need:
            _add(findings, "F12", "ERROR", _label(r),
                 f"接收缓冲区只给了 {r['buf_size']} 字节，可最大字符数是 "
                 f"{r['max_chars']}——缓冲区首字节放的是字符个数，"
                 f"所以至少要 {need} 字节，少了就会写穿到后面的变量")

    # ---- 盲区 ------------------------------------------------------------ #
    if not any(r["rctrl"] is not None for r in rows):
        blind.append("表里没有接收控制字节（SMB87 / SMB187）——"
                     "起始与结束条件的组合对不对，只能靠这一字节判；"
                     "没给它就只能查声明出来的文字条件")
    if not any(r["ctrl"] is not None for r in rows):
        blind.append("表里没有通信控制字节（SMB30 / SMB130）——"
                     "波特率、数据位、校验、模式是否与字节值一致，没它就查不了")
    if not any(r["tx_buf"] is not None or r["rx_buf"] is not None for r in rows):
        blind.append("表里没有缓冲区地址——发送与接收缓冲是否压在一起查不了")
    if not any(r["int_event"] is not None for r in rows):
        blind.append("表里没有中断事件号——事件号与端口、用途是否对得上查不了")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对组态表，不读工程文件、不连串口、不发任何字节",
    "SMB86 / SMB186 状态字节的位号官方页上是一张图片，正文只给了字母（n/r/e/t/c/P）"
    "与两个能确认的点（b6 = r、例程里 b2 当「字符间超时」用），其余位号不猜，"
    "所以不按「SM86.x = 1」判错",
    "校验位 pp 的 01 / 11 哪个是偶哪个是奇，官方页文字没给，只有 00 = 无校验有例程佐证，"
    "所以 01 / 11 标 inferred",
    "起始字符与结束字符都计入数据字节（官方原文），所以缓冲区里看到的长度包含它们",
    "六种起始条件、六种结束条件、8 档波特率、255 字符上限都是官方硬数字",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    """按显示宽度补空格（中文算两格）。"""
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"自由口通信组态核对 —— {len(rows)} 个端口配置", "=" * 56, ""]
    lines.append("配置一览：")
    for r in rows:
        p = f"端口{r['port']}" if r["port"] is not None else "?"
        baud = f"{r['baud']}" if r["baud"] else "?"
        par = r["parity"] or "?"
        st = r["start_mode"] or "?"
        en = " / ".join(r["end_modes"]) or "?"
        lines.append(f"  {_pad(_label(r), 14)}{_pad(p, 8)}"
                     f"{_pad(baud + ' ' + str(r['data'] or '?') + par, 14)}"
                     f"{_pad(st, 18)}{en}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>3}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 14)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（**不是通过**）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 自由口通信 —— 官方硬数据与 F 系列", "=" * 56, "",
             "一、官方硬数据", ""]
    for label, val in (
        ("字符格式", "1 起始位 + **7 或 8 位**字符 + 1 奇/偶校验位**或没有** + **1 停止位**"),
        ("波特率", "**1200 / 2400 / 4800 / 9600 / 19200 / 38400 / 57600 / 115200**（8 档）"),
        ("端口 0", "本体 RS-485 半双工；**SMB30 / SMB87 / SMB86**"),
        ("端口 1", "信号板（RS485 或 RS232）；**SMB130 / SMB187 / SMB186**"),
        ("缓冲区", "首字节 = 字符个数，随后是数据字节；**最多 255 个字符**"),
        ("起始/结束字符", "**都计入数据字节**（官方原文）"),
        ("最大字符数", "**1~255，即使不当作结束条件也必须指定**"),
        ("起始条件", "**6 种**，可组合，**必须全部满足**才开始接收"),
        ("结束条件", "**6 种**，可组合，**只要一个满足**就结束"),
        ("半双工", "**XMT 与 RCV 不能同时有效**"),
        ("字符缓冲", "收到的单个字符暂存 **SMB2**、校验状态 **SM3.0**，两个口共用"),
        ("发送空闲", "端口 0 → **SM4.5 = 1**；端口 1 → **SM4.6 = 1**"),
    ):
        lines.append("  " + _pad(label, 16) + val)

    lines += ["", "二、SMB30 / SMB130 位布局（官方例程 2#00001001 = 自由口+9600+8位+无校验）", ""]
    lines += [
        "  " + _pad("mm（b1-b0）", 16) + "**01 = 自由口**、00 = PPI 从站、10 = PPI 主站、11 = 保留",
        "  " + _pad("bbb（b4-b2）", 16) + "000=38400  001=19200  **010=9600**  011=4800",
        "  " + _pad("", 16) + "100=2400  101=1200  110=115200  111=57600",
        "  " + _pad("d（b5）", 16) + "**0 = 8 位**、1 = 7 位",
        "  " + _pad("pp（b7-b6）", 16) + "**00 = 无校验**（官方例程佐证）、10 也是无校验、"
                                        "01 偶、11 奇（后两者 inferred）",
    ]

    lines += ["", "三、SMB87 / SMB187 位布局（官方例程 2#10010100 与 2#10111100 交叉确认）", ""]
    lines += [
        "  " + _pad("b7 en", 12) + "0 = 禁用接收、1 = 允许接收",
        "  " + _pad("b6 sc", 12) + "1 = 用 SMB88 检测起始字符",
        "  " + _pad("b5 ec", 12) + "1 = 用 SMB89 检测结束字符",
        "  " + _pad("b4 il", 12) + "1 = 用 SMW90 检测空闲线",
        "  " + _pad("b3 c/m", 12) + "0 = 字符间定时器、1 = 消息定时器",
        "  " + _pad("b2 tmr", 12) + "1 = 超时就终止接收",
        "  " + _pad("b1 bk", 12) + "1 = 用 BREAK 状态作为消息开始",
        "  " + _pad("b0", 12) + "未定义，填 0",
        "",
        "  " + _pad("SMB88", 10) + "起始字符      " + _pad("SMB89", 10) + "结束字符",
        "  " + _pad("SMW90", 10) + "空闲线时间 ms " + _pad("SMW92", 10) + "字符间/消息定时器 ms",
        "  " + _pad("SMB94", 10) + "最大字符数 1~255",
    ]

    lines += ["", "四、六种起始条件（可组合，**必须全部满足**）", ""]
    for name, bits in (
        (START_IDLE, "il=1 sc=0 bk=0，SMW90 > 0"),
        (START_CHAR, "il=0 sc=1 bk=0，忽略 SMW90，SMB88 = 起始字符"),
        (START_IDLE_CHAR, "il=1 sc=1 bk=0，SMW90 > 0，SMB88 = 起始字符"),
        (START_BREAK, "il=0 sc=0 bk=1，忽略 SMW90 与 SMB88"),
        (START_BREAK_CHAR, "il=0 sc=1 bk=1，SMB88 = 起始字符"),
        (START_ANY, "il=1 sc=0 bk=0，**SMW90 = 0**（空闲线检测的特例）"),
    ):
        lines.append("  " + _pad(name, 18) + bits)

    lines += ["", "五、六种结束条件（可组合，**只要一个满足**就结束）", ""]
    for name, how in (
        (END_CHAR, "ec=1，SMB89 = 结束字符（**结束字符会存进缓冲区**）"),
        (END_CHAR_GAP, "c/m=0 tmr=1，SMW92 = 字符间超时"),
        (END_MSG_TIMER, "c/m=1 tmr=1，SMW92 = 消息超时"),
        (END_MAX, "SMB94 达到或超过最大字符数"),
        (END_PARITY, "检测到奇偶校验错误 / 组帧错误 / 超限错误时**自动终止**"),
        (END_USER, "**en=0 并且再调用一次 RCV**（只置位不调用没用）"),
    ):
        lines.append("  " + _pad(name, 18) + how)

    lines += ["", "六、中断事件号（端口 0 / 端口 1）", ""]
    for use, p0, p1 in (("字符接收", 8, 25), ("发送完成", 9, 26), ("接收完成", 23, 24)):
        lines.append("  " + _pad(use, 12) + f"**{p0}** / **{p1}**")

    lines += ["", "七、F 系列 13 条", ""]
    for code, what, sev in (
        ("F0", "端口 / 模式 / 校验 / 起始条件 / 结束条件 / 控制字节认不出", "ERROR"),
        ("F1", "波特率不在官方 8 档里", "ERROR"),
        ("F2", "数据位不是 7 或 8 / 停止位不是 1", "ERROR"),
        ("F3", "控制字节与声明的波特率、数据位、校验、模式不符", "ERROR"),
        ("F4", "接收控制字节与声明的起始条件不符", "ERROR"),
        ("F5", "起始条件一个都没设（il=sc=bk=0）", "ERROR"),
        ("F6", "最大字符数没指定或不在 1~255", "ERROR"),
        ("F7", "结束条件只靠最大字符数（会粘帧）", "WARN"),
        ("F8", "用起始/结束字符但 SMB88 / SMB89 没设", "ERROR"),
        ("F9", "用定时器但 SMW92 = 0 / 空闲线检测但 SMW90 = 0", "ERROR"),
        ("F10", "XMT 与 RCV 同时有效（半双工冲突）", "ERROR"),
        ("F11", "中断事件号与端口、用途不符", "ERROR"),
        ("F12", "缓冲区重叠 / 缓冲区装不下最大字符数", "ERROR"),
    ):
        lines.append("  " + _pad(code, 6) + _pad(sev, 7) + what)

    lines += ["", "八、四个最容易判反的点", "",
              "  · **SMB94 不是可选的**：官方原话「即使最大字符计数不被专门用作接收结束条件，"
              "也必须指定最大字符个数」；不指定时状态字节 **b6（r 位）** 置位，"
              "而且缓冲区之后的数据会被覆盖",
              "  · **起始条件要全满足，结束条件只要一个**——两个方向相反，记反就配出"
              "「永远等不到起始」或「第一帧就结束」",
              "  · **SMW90 填 0 就不再是空闲线检测**，官方把「任意字符」定义成它的特例："
              "RCV 一执行立刻开始收，前一帧的尾巴会被当成新帧开头",
              "  · **en=0 单独置位不会立刻停**：官方要求「SM87.7 = 0，**同时**再调用 RCV」；"
              "只写字节不再调用，接收状态一直挂着，接着 XMT 就发不出去",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_calc(args) -> str:
    if args.baud is not None or args.parity is not None or args.data is not None:
        mode = parse_mode(args.mode or "自由口")
        baud = parse_baud(str(args.baud)) if args.baud else None
        parity = parse_parity(args.parity or "无")
        data = args.data or 8
        port = parse_port(str(args.port)) if args.port is not None else 0
        lines = ["SMB30 / SMB130 反算", "=" * 56, ""]
        if mode is None or baud is None or parity is None or data not in (7, 8) or port is None:
            return "\n".join(lines + ["参数认不出：--baud 要在 8 档里、--data 是 7/8、"
                                      "--parity 是 无/偶/奇、--mode 是 自由口/PPI从站/PPI主站。"])
        v = build_ctrl(mode, baud, data, parity)
        reg = CTRL_REG[port]
        lines.append(f"  模式 {mode}、波特率 {baud}、{data} 位数据、{parity}校验 → 端口 {port}")
        lines.append(f"  **{reg} = 16#{v:02X} = 2#{v:08b} = {v}**")
        lines.append("")
        lines.append("  逐位：")
        lines.append(f"    pp (b7-b6) = {PARITY_CODES[parity]:02b}  ← {parity}校验")
        lines.append(f"    d  (b5)    = {0 if data == 8 else 1}     ← {data} 位数据")
        lines.append(f"    bbb(b4-b2) = {BAUD_CODES[baud]:03b}   ← {baud}")
        lines.append(f"    mm (b1-b0) = {MODE_CODES[mode]:02b}   ← {mode}")
        if mode != MODE_FREEPORT:
            lines.append("")
            lines.append("  **注意**：mm 不是 01 就不是自由口——XMT / RCV 一个都不会执行。")
        return "\n".join(lines)

    start = parse_start(args.start or "空闲线")
    ends = parse_end_list(args.end or "")
    idle = args.idle if args.idle is not None else 0
    port = parse_port(str(args.port)) if args.port is not None else 0
    lines = ["SMB87 / SMB187 反算", "=" * 56, ""]
    if start is None or not ends or port is None:
        return "\n".join(lines + ["参数认不出：--start 用 6 种起始条件之一，"
                                  "--end 用 / 分隔多个结束条件。"])
    v = build_rctrl(start, idle, ends)
    reg = RCTRL_REG[port]
    d = decode_rctrl(v)
    lines.append(f"  起始「{start}」、结束「{' / '.join(ends)}」→ 端口 {port}")
    lines.append(f"  **{reg} = 16#{v:02X} = 2#{v:08b} = {v}**")
    lines.append("")
    lines.append("  逐位：")
    for bit, name, note in ((7, "en", "允许接收"), (6, "sc", "用 SMB88 检测起始字符"),
                            (5, "ec", "用 SMB89 检测结束字符"), (4, "il", "用 SMW90 检测空闲线"),
                            (3, "c/m", "0 字符间 / 1 消息定时器"), (2, "tmr", "超时终止"),
                            (1, "bk", "用 BREAK 开始")):
        val = d[name.replace("/", "")]
        lines.append(f"    b{bit} {name:<4} = {val}   ← {note}")
    lines.append("")
    if start == START_IDLE and idle == 0:
        lines.append("  **注意**：起始条件选了「空闲线」但空闲线时间是 0——"
                     "官方把这个组合定义成「任意字符」，RCV 一执行就开始收。")
    if start == START_ANY and idle:
        lines.append(f"  **注意**：「任意字符」要求空闲线时间为 0，你给了 {idle} ms——"
                     "那样就变成空闲线检测了。")
    if END_MAX not in ends:
        lines.append("  提醒：最大字符数（SMB94）**无论用不用作结束条件都必须指定** 1~255。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 样例
_DEMO_COLS = ["端口", "名称", "模式", "波特率", "数据位", "校验", "停止位",
              "控制字节", "接收控制字节", "起始条件", "结束条件",
              "起始字符", "结束字符", "空闲线", "超时", "最大字符数",
              "发送缓冲", "接收缓冲", "缓冲区大小", "XMT执行中", "RCV执行中",
              "中断事件号", "中断用途"]
_DEMO_ROWS = [
    ["0", "扫码枪", "自由口", "9600", "8", "无", "1", "16#09", "16#94",
     "空闲线", "字符间定时器", "", "", "5", "5", "50",
     "VB100", "VB200", "60", "否", "是", "23", "接收完成"],
    ["0", "称重仪", "自由口", "19200", "8", "偶", "1", "16#49", "16#B4",
     "任意字符", "消息定时器/结束字符", "", "16#0A", "0", "100", "10",
     "VB300", "VB320", "40", "是", "是", "9", "发送完成"],
    ["1", "变频器", "自由口", "9600", "8", "无", "2", "16#09", "16#34",
     "起始字符", "结束字符", "16#02", "", "", "", "0",
     "VB400", "VB410", "40", "否", "否", "24", "接收完成"],
    ["0", "老仪表", "PPI从站", "4800", "7", "奇", "1", "16#0D", "16#14",
     "空闲线", "最大字符数", "", "", "0", "0", "300",
     "VB500", "VB500", "20", "否", "是", "8", "字符接收"],
    ["5", "备用口", "自由口", "7200", "8", "无", "1", "", "",
     "任意字符", "结束字符", "", "16#0A", "0", "50", "10",
     "", "", "", "否", "否", "26", "接收完成"],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="自由口通信组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例串口组态表 CSV")
    sub.add_parser("map", help="打印官方硬数据、两个控制字节的位布局与 F 系列")

    c = sub.add_parser("calc", help="反算 SMB30 或 SMB87 的字节值")
    c.add_argument("--port", type=int, default=0, help="端口 0 或 1")
    c.add_argument("--baud", type=int, help="波特率，给了就按 SMB30 反算")
    c.add_argument("--data", type=int, help="数据位 7 或 8")
    c.add_argument("--parity", help="校验：无 / 偶 / 奇")
    c.add_argument("--mode", help="模式：自由口 / PPI从站 / PPI主站")
    c.add_argument("--start", help="起始条件，给了就按 SMB87 反算")
    c.add_argument("--end", help="结束条件，多个用 / 分隔")
    c.add_argument("--idle", type=int, help="空闲线时间 ms")
    c.add_argument("--timeout", type=int, help="超时时间 ms")

    k = sub.add_parser("check", help="核对串口组态表 CSV")
    k.add_argument("path", help="串口组态表 CSV")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        print(render_calc(args))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows))
        if args.map:
            print()
            print(render_map())

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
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
