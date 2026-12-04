#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""modbus_tcp_check.py — Modbus TCP 客户端/服务器指令参数核对（纯离线）。

为什么值得单做一个：包内关于 Modbus 已有两个工具，但都不管这一层。

  | 工具 | 管什么 |
  |---|---|
  | `modbus_master_check.py` | Modbus **RTU 主站**（`MBUS_CTRL` / `MBUS_MSG`）的轮询时序与资源 |
  | `modbus_map.py` | **点表映射**（40001 ↔ VW、HoldStart、字节序） |
  | `conn_budget.py` | 连接**条数**（Modbus TCP 与 TCP 自由口抢同一组 Open IE 资源） |

`MBUS_CLIENT` / `MBUS_SERVER` 这两个名字在包内只在 `conn_budget.py` 里出现过
（数连接用），**参数层是完整空白**。而现场问题恰恰都在参数上：

  「我想读 200 个字，怎么只回来 120 个」
  「RW 填 0、Addr 填 40001，读回来的是 0」
  「只想写 5 个字，结果只写了 1 个」
  「Req 一直给 1，可数据一直不动」
  「服务器 MaxIQ 设成 0 想省点资源，结果整台 PLC 都读不到了」
  「客户端和服务器同时做，库存储区怎么分配」
  「Error 位一闪就没了，抓不到」

**本版最要紧的一条：指令里没有功能码参数。**
官方原话：「在通信指令填写参数中没有直接填写功能码，而是通过多个参数填写共同
确定功能码的。」所以 `RW` + `Addr` + `Count` 三个参数一组合，实际发出的功能码
就定了——**填错任何一个，功能码就悄悄变成另一个，而指令不会报错**。
`fc` 子命令就是干这件事的：给三个参数，反推功能码。

官方硬数据（本轮逐页核实：Modbus TCP 概述页 2024-01-11、客户端配置页 2024-01-11、
服务器配置页 2024-01-11）：

  | 项 | 客户端 MBUS_CLIENT | 服务器 MBUS_SERVER |
  |---|---|---|
  | 版本门槛 | 软件 **STEP7-Micro/WIN SMART V2.4** 起集成 | 同左 |
  | 指令版本 | V1.0 | V1.0 |
  | 连接资源 | **主动 8 个** | **被动 8 个** |
  | 程序空间 | **2849 字节** | **2969 字节** |
  | 库 V 存储器 | **638 字节** | **445 字节** |
  | 位数上限 | 数字量 **1920 位** | MaxIQ **0~256** |
  | 字数上限 | 寄存器 **120 字** | MaxAI **0~56** |

功能码由参数推导（官方功能码表逐行转写）：

  | 功能码 | 功能 | RW | Addr 段 | Count | CPU 地址 |
  |---|---|---|---|---|---|
  | 01 | 读数字量输出 位 | 0 | 000001-09999 | 1~1920 位 | Q0.0-Q1151.7 |
  | 02 | 读数字量输入 位 | 0 | 010001-19999 | 1~1920 位 | I0.0-I1151.7 |
  | 03 | 读寄存器 字 | 0 | 4xxxx / 4yyyyy | 1~120 字 | V 区 |
  | 04 | 读模拟量输入 字 | 0 | 030001-39999 | 1~120 字 | AIW |
  | 05 | 写数字量输出 单个位 | 1 | 000001-09999 | **=1 位** | Q0.0-Q1151.7 |
  | 06 | 写寄存器 单个字 | 1 | 4xxxx / 4yyyyy | **=1 个字** | V 区 |
  | 15 | 写数字量输出 多个位 | 1 | 000001-09999 | 1~1920 位 | Q0.0-Q1151.7 |
  | 16 | 写寄存器 多个字 | 1 | 4xxxx / 4yyyyy | 1~120 字 | V 区 |

所以 **`Count=1` 与 `Count>1` 会把功能码从 05/06 变成 15/16**——想写 5 个字却
只写了 1 个，指令不报错，这是最典型的静默失败。

它查这些（MT 系列）：

  MT0   角色 / RW / 数字 / IP 认不出
  MT1   软件版本低于 V2.4，库里没有这两条指令
  MT2   Count 越界或为零（按数据类型分档：位 1920、字 120）
  MT3   Addr 不在任何合法地址段
  MT4   RW 与 Addr 组合推不出功能码（RW=1 配 1xxxx 或 3xxxx）
  MT5   Count=1 会把功能码退化成 05 / 06，想批量就变了
  MT6   客户端连接数超过 8 个主动资源（按 IP+端口 去重）
  MT7   服务器 MaxIQ / MaxAI / MaxHold 越界
  MT8   服务器 MaxIQ=0 或 MaxAI=0 是「禁用」，与想访问矛盾
  MT9   服务器 HoldStart + MaxHold×2 超出 V 区
  MT10  库存储区不足（客户端 638 / 服务器 445）或与已用 V 区重叠
  MT11  Connect=0 但 Req 给 1（官方：忽略 Req 的任何请求）

用法：
  python modbus_tcp_check.py demo
  python modbus_tcp_check.py map
  python modbus_tcp_check.py fc --rw 0 --addr 40001 --count 5
  python modbus_tcp_check.py check 通信表.csv [--v-size 8192]
                                            [--used "VB0-200"] [--json]

CSV 列（**一行一个客户端调用或一个服务器组态**，表头可用中文别名）：
  role / 角色           必填：client / server
  name / 名称            可选
  ip / 服务器IP          客户端必填
  port / 端口            客户端=服务器端口；服务器=本地端口
  req / Req             客户端：是否给 1
  connect / Connect     客户端与服务器：是否给 1
  rw / 读写              客户端：0 读 / 1 写
  addr / Modbus地址      客户端：起始地址
  count / 数量           客户端：位或字的个数
  data_ptr / 数据指针     客户端：如 &VB100
  max_iq / MaxIQ        服务器：0~256
  max_ai / MaxAI        服务器：0~56
  max_hold / MaxHold    服务器：保持寄存器字数
  hold_start / HoldStart 服务器：如 &VB1000
  sw / 软件版本          如 V2.4、V2.8
  lib_vb / 库存储区       如 VB5000

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只核对参数表，不读工程、不连设备、不发一帧报文**。**指令里的 `Error`
只是一个 BOOL 且「仅一个周期有效」**，官方**没有给错误码表**，所以本包不内置
错误码、不猜——要看具体原因只能在程序里锁存 `Error` 再配状态图表实测。
**客户端参数表把 `IP_Port` 标成 `BYTE`，而 Modbus TCP 默认端口 502 装不进一个
字节**（0~255），这是官方表自身的一处矛盾，本包按「实际要填 502」处理并标为
官方不一致。**功能码 04 的 CPU 地址官方写 `AIW0-AIW1100`，而 `MaxAI` 上限是
56 字（即 AIW0~AIW110）**，两处对不上，本包按 56 字那一侧判、标为官方不一致。
**服务器侧的功能码支持范围官方这一页没有逐条列**，只列了客户端的 7 个功能码，
所以服务器侧只判参数范围、不判功能码。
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
import ipaddress
import json
import re
import sys
from pathlib import Path

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# ---------------------------------------------------------------- 官方硬数字
SW_MIN = (2, 4)                 # 官方：STEP7-Micro/WIN SMART 从 V2.4 起集成库指令
LIB_CLIENT_BYTES = 638          # 官方：V 存储器的 638 字节模块（客户端）
LIB_SERVER_BYTES = 445          # 官方：V 存储器的 445 字节模块（服务器）
PROG_CLIENT_BYTES = 2849        # 官方：2849 个字节的程序空间（客户端）
PROG_SERVER_BYTES = 2969        # 官方：2969 个字节的程序空间（服务器）
ACTIVE_MAX = 8                  # 官方：最多有 8 个主动连接资源
PASSIVE_MAX = 8                 # 官方：最多有 8 个被动连接资源
COUNT_BITS_MAX = 1920           # 官方：数字量 Count 最大 1920 位
COUNT_WORDS_MAX = 120           # 官方：模拟量与保持寄存器最大 Count 120 字
MAX_IQ_MAX = 256                # 官方：MaxIQ 可设置范围 0-256
MAX_AI_MAX = 56                 # 官方：MaxAI 可设置范围 0-56
MAX_IQ_SUGGEST = 256            # 官方：建议将 MaxIQ 值设置为 256
MAX_AI_SUGGEST = 56             # 官方：除 CR40/CR60 外建议 56
MAX_AI_SUGGEST_CR = 0           # 官方：CR40 与 CR60 建议 0

ROLE_CLIENT = "client"
ROLE_SERVER = "server"
ROLE_TEXT = {ROLE_CLIENT: "客户端 MBUS_CLIENT", ROLE_SERVER: "服务器 MBUS_SERVER"}
ROLE_ALIAS = {
    "client": ROLE_CLIENT, "客户端": ROLE_CLIENT, "主站": ROLE_CLIENT,
    "master": ROLE_CLIENT, "mbus_client": ROLE_CLIENT, "mb_client": ROLE_CLIENT,
    "server": ROLE_SERVER, "服务器": ROLE_SERVER, "从站": ROLE_SERVER,
    "slave": ROLE_SERVER, "mbus_server": ROLE_SERVER, "mb_server": ROLE_SERVER,
}

# 官方功能码表：地址段 → (段名, 数据类型)
SEG_DO = (1, 9999)              # 000001-09999 数字量输出
SEG_DI = (10001, 19999)         # 010001-19999 数字量输入
SEG_AI = (30001, 39999)         # 030001-39999 模拟量输入
SEG_HR5 = (40001, 49999)        # 4xxxx
SEG_HR6 = (400001, 465535)      # 4yyyyy
SEG_NAMES = [
    (SEG_DO, "数字量输出", "bit"),
    (SEG_DI, "数字量输入", "bit"),
    (SEG_AI, "模拟量输入", "word"),
    (SEG_HR5, "保持寄存器 5 位写法", "word"),
    (SEG_HR6, "保持寄存器 6 位写法", "word"),
]

# 功能码表（官方逐行转写）
FC_TABLE = [
    (1, "读数字量输出 位", 0, "000001-09999", "1~1920 位", "Q0.0-Q1151.7"),
    (2, "读数字量输入 位", 0, "010001-19999", "1~1920 位", "I0.0-I1151.7"),
    (3, "读寄存器 字", 0, "40001-49999 / 400001-465535", "1~120 字", "V 区"),
    (4, "读模拟量输入 字", 0, "030001-39999", "1~120 字", "AIW"),
    (5, "写数字量输出 单个位", 1, "000001-09999", "=1 位", "Q0.0-Q1151.7"),
    (6, "写寄存器 单个字", 1, "40001-49999 / 400001-465535", "=1 个字", "V 区"),
    (15, "写数字量输出 多个位", 1, "000001-09999", "1~1920 位", "Q0.0-Q1151.7"),
    (16, "写寄存器 多个字", 1, "40001-49999 / 400001-465535", "1~120 字", "V 区"),
]

CHECK_CODES = ("MT0", "MT1", "MT2", "MT3", "MT4",
               "MT5", "MT6", "MT7", "MT8", "MT9", "MT10", "MT11")

COL_ALIAS = {
    "role": ("role", "角色", "类型", "指令", "指令类型"),
    "name": ("name", "名称", "操作名", "注释"),
    "ip": ("ip", "服务器ip", "客户端ip", "ip地址", "对端ip"),
    "port": ("port", "端口", "端口号", "ip_port"),
    "req": ("req", "请求", "req位"),
    "connect": ("connect", "连接", "connect位"),
    "rw": ("rw", "读写", "操作模式"),
    "addr": ("addr", "modbus地址", "地址", "起始地址", "modbus起始地址"),
    "count": ("count", "数量", "长度", "数据长度", "个数"),
    "data_ptr": ("data_ptr", "datapTR", "数据指针", "数据区指针", "指针"),
    "max_iq": ("max_iq", "maxiq", "数字量点数", "数字量"),
    "max_ai": ("max_ai", "maxai", "模拟量点数", "模拟量"),
    "max_hold": ("max_hold", "maxhold", "保持寄存器数", "保持寄存器"),
    "hold_start": ("hold_start", "holdstart", "保持寄存器起始", "保持起始"),
    "sw": ("sw", "软件版本", "软件", "版本"),
    "lib_vb": ("lib_vb", "libvb", "库存储区", "库区", "库存储器"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    for pre in ("ADDR=", "COUNT=", "#"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_role(v) -> str | None:
    return ROLE_ALIAS.get(_s(v).lower().replace(" ", ""))


def parse_bool(v) -> bool | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "true", "1", "√", "有", "on", "开", "t"):
        return True
    if s in ("否", "n", "no", "false", "0", "×", "无", "off", "关", "-", "f"):
        return False
    return None


def parse_ip(v) -> ipaddress.IPv4Address | None:
    s = _s(v)
    if not s:
        return None
    try:
        return ipaddress.IPv4Address(s)
    except ValueError:
        return None


def parse_ptr(v) -> str:
    return _s(v)


def parse_vb(v) -> int | None:
    s = _s(v).upper().replace(" ", "").lstrip("&")
    if not s:
        return None
    m = re.fullmatch(r"V[BWD]?(\d+)", s)
    if m:
        return int(m.group(1))
    return parse_int(s)


def parse_sw(v) -> tuple[int, int] | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"V?(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def parse_used(text: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for part in re.split(r"[,;；，]", text or ""):
        p = part.strip().upper().replace(" ", "")
        if not p:
            continue
        m = re.fullmatch(r"V?[BWD]?(\d+)\s*[-~到]\s*V?[BWD]?(\d+)", p)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.append((min(a, b), max(a, b)))
        elif re.fullmatch(r"V?[BWD]?(\d+)", p):
            v = int(re.sub(r"[^\d]", "", p))
            out.append((v, v))
    return out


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
    if "role" not in mapping.values():
        return [], ("表头里至少要有「角色」一列（client / server，别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "role": parse_role(g.get("role")),
            "role_raw": _s(g.get("role")),
            "name": _s(g.get("name")),
            "ip": parse_ip(g.get("ip")),
            "ip_raw": _s(g.get("ip")),
            "port": parse_int(g.get("port")),
            "port_raw": _s(g.get("port")),
            "req": parse_bool(g.get("req")),
            "req_raw": _s(g.get("req")),
            "connect": parse_bool(g.get("connect")),
            "connect_raw": _s(g.get("connect")),
            "rw": parse_int(g.get("rw")),
            "rw_raw": _s(g.get("rw")),
            "addr": parse_int(g.get("addr")),
            "addr_raw": _s(g.get("addr")),
            "count": parse_int(g.get("count")),
            "count_raw": _s(g.get("count")),
            "data_ptr": parse_ptr(g.get("data_ptr")),
            "max_iq": parse_int(g.get("max_iq")),
            "max_ai": parse_int(g.get("max_ai")),
            "max_hold": parse_int(g.get("max_hold")),
            "hold_start": parse_vb(g.get("hold_start")),
            "hold_start_raw": _s(g.get("hold_start")),
            "sw": parse_sw(g.get("sw")),
            "sw_raw": _s(g.get("sw")),
            "lib_vb": parse_vb(g.get("lib_vb")),
            "lib_raw": _s(g.get("lib_vb")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 功能码推导
def seg_of(addr: int) -> tuple[str, str] | None:
    """地址落在哪一段。返回 (段名, 数据类型) 或 None。"""
    for (lo, hi), name, kind in SEG_NAMES:
        if lo <= addr <= hi:
            return name, kind
    return None


def derive_fc(rw: int | None, addr: int | None,
              count: int | None) -> tuple[int | None, str, str]:
    """由 RW + Addr + Count 反推功能码。

    返回 (功能码 或 None, 数据类型 bit/word/空, 说明)。
    官方原话：「在通信指令填写参数中没有直接填写功能码，而是通过多个参数
    填写共同确定功能码的。」
    """
    if rw is None or addr is None or count is None:
        return None, "", "参数不全，推不出功能码"
    if rw not in (0, 1):
        return None, "", (f"RW={rw} 不是官方给的值——官方只定义 =0 读、=1 写，"
                          "其他值没有定义")
    seg = seg_of(addr)
    if seg is None:
        return None, "", f"地址 {addr} 不落在任何合法段"
    name, kind = seg

    if rw == 0:                       # 读
        if name == "数字量输出":
            return 1, "bit", "读数字量输出（位）"
        if name == "数字量输入":
            return 2, "bit", "读数字量输入（位）"
        if name == "模拟量输入":
            return 4, "word", "读模拟量输入（字）"
        return 3, "word", "读保持寄存器（字）"
    # rw == 1 写
    if name == "数字量输入":
        return None, "", ("写 + 数字量输入段（1xxxx）没有对应功能码——"
                          "02 是只读的，输入点本来就写不进去")
    if name == "模拟量输入":
        return None, "", ("写 + 模拟量输入段（3xxxx）没有对应功能码——"
                          "04 是只读的，模拟量输入通道写不进去")
    if name == "数字量输出":
        return (5 if count == 1 else 15), "bit", (
            "写数字量输出（单个位）" if count == 1 else "写数字量输出（多个位）")
    return (6 if count == 1 else 16), "word", (
        "写保持寄存器（单个字）" if count == 1 else "写保持寄存器（多个字）")


def fc_area(fc: int | None) -> str:
    for code, _desc, _rw, _addr, _cnt, area in FC_TABLE:
        if code == fc:
            return area
    return ""


def fc_desc(fc: int | None) -> str:
    for code, desc, _rw, _addr, _cnt, _area in FC_TABLE:
        if code == fc:
            return desc
    return ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["name"]:
        return r["name"]
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def check(rows: list[dict], v_size: int | None = None,
          used: list[tuple[int, int]] | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []

    # ---- MT0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["role"] is None:
            _add(findings, "MT0", "ERROR", w,
                 f"角色「{r['role_raw']}」认不出——写 client（客户端）或 server（服务器）")
        if r["role"] == ROLE_CLIENT:
            if r["rw"] is None:
                _add(findings, "MT0", "ERROR", w,
                     f"RW「{r['rw_raw']}」认不出——官方只定义 =0 读、=1 写")
            if r["addr"] is None:
                _add(findings, "MT0", "ERROR", w,
                     f"Modbus 地址「{r['addr_raw']}」认不出——写 000001~465535 的十进制数")
            if r["count"] is None:
                _add(findings, "MT0", "ERROR", w,
                     f"Count「{r['count_raw']}」认不出——写位或字的个数")
            if r["ip"] is None and r["ip_raw"]:
                _add(findings, "MT0", "ERROR", w,
                     f"服务器 IP「{r['ip_raw']}」不是合法的 IPv4 地址")
            if r["ip"] is None and not r["ip_raw"]:
                _add(findings, "MT0", "WARN", w,
                     "客户端没填服务器 IP——IPAddr1-4 是必填的四字节，"
                     "缺了就连不上")

    # ---- MT1：软件版本 -------------------------------------------------- #
    for r in rows:
        if r["sw"] is not None and r["sw"] < SW_MIN:
            _add(findings, "MT1", "ERROR", _label(r),
                 f"软件 V{r['sw'][0]}.{r['sw'][1]} 低于 V{SW_MIN[0]}.{SW_MIN[1]}——"
                 "官方原话：「STEP7-Micro/WIN SMART 从 V2.4 版本开始，软件中"
                 "直接集成 Modbus TCP 库指令」。低于 V2.4 在库文件夹里根本找不到"
                 "这两条指令，不是配置问题")
    if not any(r["sw"] is not None for r in rows):
        blind.append("表里没有软件版本——V2.4 是 Modbus TCP 库的硬门槛（注意这是"
                     "**软件**版本，与 GET/PUT 的固件 V2.0、OUC 的固件 V2.2 不是一回事）")

    # ---- 客户端：MT2~MT6、MT11 ------------------------------------------ #
    clients = [r for r in rows if r["role"] == ROLE_CLIENT]

    for r in clients:
        w = _label(r)
        fc, kind, why = derive_fc(r["rw"], r["addr"], r["count"])

        # ---- MT3：地址段 ----
        if r["addr"] is not None and seg_of(r["addr"]) is None:
            _add(findings, "MT3", "ERROR", w,
                 f"Modbus 地址 {r['addr']} 不落在任何合法段——官方功能码表里的段只有"
                 " 000001-09999（数字量输出）、010001-19999（数字量输入）、"
                 "030001-39999（模拟量输入）、40001-49999 与 400001-465535"
                 "（保持寄存器）。注意保持寄存器有 **5 位和 6 位两套写法**，"
                 "40001 与 400001 都是 VW0，但**同一张表里不能混用**，"
                 "混了偏移基准就错位")

        # ---- MT4：RW 与 Addr 组合推不出功能码 ----
        if (r["rw"] in (0, 1) and r["addr"] is not None
                and seg_of(r["addr"]) is not None and fc is None):
            _add(findings, "MT4", "ERROR", w,
                 f"RW={r['rw']} 配地址 {r['addr']} 推不出功能码：{why}。"
                 "官方功能码表里 RW=1（写）只有 05 / 06 / 15 / 16 四个，"
                 "全部落在数字量输出段或保持寄存器段")

        # ---- MT2：Count 越界 ----
        if r["count"] is not None and kind:
            lim = COUNT_BITS_MAX if kind == "bit" else COUNT_WORDS_MAX
            unit = "位" if kind == "bit" else "字"
            if r["count"] <= 0:
                _add(findings, "MT2", "ERROR", w,
                     f"Count={r['count']} 没有意义——要读写的个数至少是 1")
            elif r["count"] > lim:
                _add(findings, "MT2", "ERROR", w,
                     f"Count={r['count']} {unit}超过上限 {lim} {unit}——"
                     f"官方按数据类型分档：数字量最多 {COUNT_BITS_MAX} 位、"
                     f"模拟量与保持寄存器最多 {COUNT_WORDS_MAX} 字。"
                     f"「我想读 200 个字只回来 120 个」就是这一条，"
                     f"拆成 {r['count'] // lim + 1} 次请求")

        # ---- MT5：Count=1 会退化功能码 ----
        if (fc in (5, 6) and r["count"] == 1
                and r["count"] is not None and r["rw"] == 1):
            _add(findings, "MT5", "INFO", w,
                 f"Count=1 时功能码是 {fc}（写**单个**"
                 f"{'位' if fc == 5 else '字'}）。想写多个就必须让 Count>1，"
                 f"那时功能码会自动变成 {15 if fc == 5 else 16}——"
                 "**同一套 RW 与 Addr，只改 Count 就会换功能码**，"
                 "而指令不会提示。只想改 1 个字时填 06 是对的，"
                 "但要确认程序里另一侧确实只准备了 1 个字")

        # ---- MT11：Connect=0 但 Req 给 1 ----
        if r["connect"] is False and r["req"] is True:
            _add(findings, "MT11", "WARN", w,
                 "Connect=0 而 Req 给 1——官方原话：「=0：尝试断开已经建立的连接，"
                 "**忽略 Req 的任何请求**」。所以「Req 一直给 1、数据一直不动」"
                 "最常见的原因就是 Connect 没给 1，而不是网络问题")


    # ---- MT6：客户端连接数 ---------------------------------------------- #
    seen: dict[tuple[str, int | None], list[dict]] = {}
    for r in clients:
        if r["ip"] is None:
            continue
        seen.setdefault((str(r["ip"]), r["port"]), []).append(r)
    if len(seen) > ACTIVE_MAX:
        _add(findings, "MT6", "ERROR", f"{len(seen)} 个连接",
             f"客户端指向 {len(seen)} 个不同的「IP + 端口」组合，超过主动连接资源 "
             f"{ACTIVE_MAX} 个——官方：「占用主动连接资源。最多有 8 个主动连接资源」，"
             "而且「多个客户端连接必须具有不同的 IPAddr 或 IP_Port 输入参数」。"
             "想连更多设备只能让它们反过来做客户端读你（你占被动那 8 个）")

    # ---- 服务器：MT7~MT10 ----------------------------------------------- #
    servers = [r for r in rows if r["role"] == ROLE_SERVER]

    for r in servers:
        w = _label(r)

        # ---- MT7：三个上限 ----
        if r["max_iq"] is not None:
            if r["max_iq"] < 0 or r["max_iq"] > MAX_IQ_MAX:
                _add(findings, "MT7", "ERROR", w,
                     f"MaxIQ={r['max_iq']} 越界——官方范围 0~{MAX_IQ_MAX}，"
                     f"建议设 {MAX_IQ_SUGGEST}")
        if r["max_ai"] is not None:
            if r["max_ai"] < 0 or r["max_ai"] > MAX_AI_MAX:
                _add(findings, "MT7", "ERROR", w,
                     f"MaxAI={r['max_ai']} 越界——官方范围 0~{MAX_AI_MAX}"
                     "（对应 Modbus 3xxxx 段，56 个字即 AIW0~AIW110）")
        if r["max_hold"] is not None and r["max_hold"] < 0:
            _add(findings, "MT7", "ERROR", w,
                 f"MaxHold={r['max_hold']} 是负数——它是保持寄存器的**字数**")

        # ---- MT8：=0 是禁用 ----
        if r["max_iq"] == 0:
            _add(findings, "MT8", "ERROR", w,
                 "MaxIQ=0 不是「不占用」而是**禁用**——官方原话：「=0 表示禁用对"
                 "输入和输出的所有读取和写入」。想省资源把 MaxIQ 设成 0，"
                 "结果是整台 PLC 的数字量读写全都没了")
        if r["max_ai"] == 0:
            _add(findings, "MT8", "WARN", w,
                 "MaxAI=0 表示**禁用**对模拟量输入的读取——官方原话。"
                 f"只有 CR40 与 CR60 建议填 0（它们没有扩展模拟量），"
                 f"其他型号建议 {MAX_AI_SUGGEST}；填 0 之后 3xxxx 段整段读不到")

        # ---- MT9：HoldStart + MaxHold×2 超出 V 区 ----
        if (r["hold_start"] is not None and r["max_hold"] is not None
                and r["max_hold"] > 0 and v_size is not None):
            end = r["hold_start"] + r["max_hold"] * 2 - 1
            if end >= v_size:
                _add(findings, "MT9", "ERROR", w,
                     f"HoldStart 从 VB{r['hold_start']} 起、MaxHold={r['max_hold']} 字，"
                     f"要占到 VB{end}，而 V 区只有 {v_size} 字节"
                     f"（VB0~VB{v_size - 1}）——超出的那部分客户端读到的是别的变量，"
                     "或者读回来是 0")

        # ---- 服务器本地端口 ----
        if r["port"] is not None and (r["port"] < 1 or r["port"] > 49151):
            _add(findings, "MT7", "ERROR", w,
                 f"本地端口 {r['port']} 越界——有效范围 1~49151，"
                 "Modbus TCP 的默认端口是 502")

    # 服务器本地端口必须唯一
    sport: dict[int, list[dict]] = {}
    for r in servers:
        if r["port"] is not None:
            sport.setdefault(r["port"], []).append(r)
    for p, group in sport.items():
        if len(group) > 1:
            _add(findings, "MT7", "ERROR", f"端口 {p}",
                 "同一个 CPU 上两个服务器组态用了同一个本地端口（"
                 + "、".join(_label(x) for x in group)
                 + "）——一个端口只能有一个监听者")

    # ---- MT10：库存储区 ------------------------------------------------ #
    # 这一层的语义是**第三种**，与前面两个工具都不一样：
    #   OUC      整个 CPU 只有一份库（50 字节）      → 多行同址正常，不判
    #   GET/PUT  每条操作一个 TABLE（17 字节）        → 组内两两判
    #   Modbus TCP 按**角色**各一份（638 / 445 字节） → 组内不判、跨组判
    # 因为 MBUS_CLIENT 的库整个 CPU 只有一份，MBUS_SERVER 的库也只有一份，
    # 所以「多个客户端行填同一个起始地址」是**正常的**（就像 OUC）。
    by_role: dict[str, set[tuple[int, int]]] = {ROLE_CLIENT: set(), ROLE_SERVER: set()}
    for r in rows:
        if r["lib_vb"] is None or r["role"] is None:
            continue
        n = LIB_CLIENT_BYTES if r["role"] == ROLE_CLIENT else LIB_SERVER_BYTES
        by_role[r["role"]].add((r["lib_vb"], r["lib_vb"] + n - 1))
    for role, spans in by_role.items():
        if len(spans) > 1:
            n = LIB_CLIENT_BYTES if role == ROLE_CLIENT else LIB_SERVER_BYTES
            _add(findings, "MT10", "ERROR",
                 "客户端库" if role == ROLE_CLIENT else "服务器库",
                 f"同一角色填了 {len(spans)} 个不同的库存储区起始地址"
                 f"（{'、'.join(f'VB{a}' for a, _ in sorted(spans))}）——"
                 f"{ROLE_TEXT[role]} 的库整个 CPU **只有一份**（{n} 字节），"
                 "只能分配一段；多行应当引用同一个起始地址")
    for a0, a1 in sorted(by_role[ROLE_CLIENT]):
        for b0, b1 in sorted(by_role[ROLE_SERVER]):
            if a0 <= b1 and b0 <= a1:
                _add(findings, "MT10", "ERROR", "客户端段 / 服务器段",
                     f"客户端库 VB{a0}~VB{a1} 与服务器库 VB{b0}~VB{b1} 重叠——"
                     f"客户端要 {LIB_CLIENT_BYTES} 字节、服务器要 {LIB_SERVER_BYTES} 字节，"
                     "**两条指令各占一段**，同时做就要两段共 "
                     f"{LIB_CLIENT_BYTES + LIB_SERVER_BYTES} 字节，不能叠。"
                     "（三种语义：OUC 一份库不判 / GET-PUT 每条操作一个 TABLE 组内判 / "
                     "Modbus TCP 按角色各一份、组内不判、跨组判）")
    # 与程序已占用 V 区重叠：按「角色 + 起始」去重，避免同址多行刷屏
    checked: set[tuple[str, int]] = set()
    for r in rows:
        if r["lib_vb"] is None or r["role"] is None:
            continue
        key = (r["role"], r["lib_vb"])
        if key in checked:
            continue
        checked.add(key)
        n = LIB_CLIENT_BYTES if r["role"] == ROLE_CLIENT else LIB_SERVER_BYTES
        t0, t1 = r["lib_vb"], r["lib_vb"] + n - 1
        for u0, u1 in used:
            if t0 <= u1 and u0 <= t1:
                _add(findings, "MT10", "ERROR",
                     "客户端库" if r["role"] == ROLE_CLIENT else "服务器库",
                     f"库存储区 VB{t0}~VB{t1} 落在程序已占用的 VB{u0}~VB{u1} 里——"
                     "官方原话：「确保库存储区与程序中其他已使用的地址不冲突。"
                     "**使用建议地址无法确定是否有地址重叠，所以推荐手动输入**"
                     "正确的库存储区首地址」")

    # ---- 盲区 ----------------------------------------------------------- #
    if not any(r["lib_vb"] is not None for r in rows):
        blind.append("表里没有库存储区——客户端要 638 字节、服务器要 445 字节，"
                     "没有起始地址就判不了 MT10")
    if v_size is None and any(r["max_hold"] is not None for r in rows):
        blind.append("没给 V 区大小——判不了服务器的 HoldStart + MaxHold×2 会不会"
                     "超出 V 区（MT9）")
    if not any(r["connect"] is not None for r in rows):
        blind.append("表里没有 Connect——官方明写 Connect=0 会「忽略 Req 的任何请求」，"
                     "没给就判不了 MT11")
    if any(r["role"] == ROLE_SERVER for r in rows) and not any(
            r["max_iq"] is not None or r["max_ai"] is not None
            or r["max_hold"] is not None for r in rows):
        blind.append("服务器行里没有 MaxIQ / MaxAI / MaxHold——"
                     "这三个上限与「=0 即禁用」都判不了（MT7 / MT8）")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对参数表，不读工程文件、不连设备、不发一帧报文",
    "指令里没有功能码参数，功能码由 RW + Addr + Count 三个参数共同决定",
    "Count=1 与 Count>1 会把功能码从 05/06 变成 15/16，指令不会提示",
    "连接资源池归 conn_budget.py 判，本工具只管单条调用的参数",
    "客户端库占 638 字节、服务器库占 445 字节，按角色各一份："
    "同角色多行同址正常，客户端段与服务器段不能叠"
    "（OUC 是一份库不判、GET/PUT 是每条操作一个 TABLE 组内判，三种语义都不同）",
    "Error 仅一个周期有效，官方没有给错误码表，本包不内置、不猜",
    "客户端参数表把 IP_Port 标成 BYTE，而默认端口 502 装不进一个字节"
    "——官方表自身的矛盾，本包按「实际要填 502」处理",
    "功能码 04 的 CPU 地址官方写 AIW0-AIW1100，而 MaxAI 上限是 56 字"
    "（AIW0~AIW110）——两处对不上，本包按 56 字那一侧判",
    "服务器侧的功能码支持范围官方这一页没有逐条列，只判参数范围、不判功能码",
    "V2.4 是软件版本门槛，与 GET/PUT 的固件 V2.0、OUC 的固件 V2.2 不是一回事",
    "DataPtr 的形式（是否 & 开头、指向哪个区）官方这一页没规定，本包不判",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"Modbus TCP 参数核对 —— {len(rows)} 条", "=" * 56, ""]

    lines.append("一览：")
    for r in rows:
        role = "客户端" if r["role"] == ROLE_CLIENT else (
            "服务器" if r["role"] == ROLE_SERVER else "?")
        if r["role"] == ROLE_CLIENT:
            fc, _kind, _why = derive_fc(r["rw"], r["addr"], r["count"])
            p_ = r["port"] if r["port"] is not None else "?"
            tail = (f"IP {r['ip'] or '?'}:{p_}"
                    f"  RW={r['rw'] if r['rw'] is not None else '?'}"
                    f"  Addr={r['addr'] if r['addr'] is not None else '?'}"
                    f"  Count={r['count'] if r['count'] is not None else '?'}"
                    f"  → FC {fc:02d}" if fc is not None else
                    f"IP {r['ip'] or '?'}:{p_}"
                    f"  RW={r['rw'] if r['rw'] is not None else '?'}"
                    f"  Addr={r['addr'] if r['addr'] is not None else '?'}"
                    f"  Count={r['count'] if r['count'] is not None else '?'}"
                    f"  → FC ?")
        else:
            tail = (f"端口 {r['port'] if r['port'] is not None else '?'}"
                    f"  MaxIQ={r['max_iq'] if r['max_iq'] is not None else '?'}"
                    f"  MaxAI={r['max_ai'] if r['max_ai'] is not None else '?'}"
                    f"  MaxHold={r['max_hold'] if r['max_hold'] is not None else '?'}")
        lines.append(f"  {_pad(_label(r), 16)}{_pad(role, 8)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 20)}{f['text']}")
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


def render_fc(rw: int | None, addr: int | None, count: int | None) -> str:
    fc, kind, why = derive_fc(rw, addr, count)
    L = ["功能码反推（RW + Addr + Count → 功能码）", "=" * 56, "",
         f"  RW      {rw if rw is not None else '?'}",
         f"  Addr    {addr if addr is not None else '?'}",
         f"  Count   {count if count is not None else '?'}",
         ""]
    if fc is None:
        L.append(f"  → 推不出功能码：{why}")
        return "\n".join(L)
    seg = seg_of(addr) if addr is not None else None
    L += [f"  → 功能码 {fc:02d}  {fc_desc(fc)}",
          f"     数据类型  {'位' if kind == 'bit' else '字'}",
          f"     CPU 地址  {fc_area(fc)}",
          f"     地址段    {seg[0] if seg else '?'}", ""]
    lim = COUNT_BITS_MAX if kind == "bit" else COUNT_WORDS_MAX
    unit = "位" if kind == "bit" else "字"
    L.append(f"  Count 上限：{lim} {unit}（当前 {count}）")
    if count is not None and count > lim:
        L.append(f"  ** 超上限，拆成 {count // lim + 1} 次请求 **")
    if fc in (5, 6):
        L.append(f"  注意：Count=1 才是 {fc}；Count>1 会变成 "
                 f"{15 if fc == 5 else 16}")
    return "\n".join(L)


def render_map() -> str:
    L = ["S7-200 SMART Modbus TCP —— 官方硬数据与 MT 系列", "=" * 56, "",
         "一、官方硬数据", ""]
    L.append(f"  {_pad('', 16)}{_pad('客户端 MBUS_CLIENT', 26)}服务器 MBUS_SERVER")
    for label, c, s in (
        ("版本门槛", f"软件 V{SW_MIN[0]}.{SW_MIN[1]} 起", "同左"),
        ("指令版本", "V1.0", "V1.0"),
        ("连接资源", f"主动 {ACTIVE_MAX} 个", f"被动 {PASSIVE_MAX} 个"),
        ("程序空间", f"{PROG_CLIENT_BYTES} 字节", f"{PROG_SERVER_BYTES} 字节"),
        ("库 V 存储器", f"{LIB_CLIENT_BYTES} 字节", f"{LIB_SERVER_BYTES} 字节"),
        ("位数上限", f"数字量 {COUNT_BITS_MAX} 位", f"MaxIQ 0~{MAX_IQ_MAX}"),
        ("字数上限", f"寄存器 {COUNT_WORDS_MAX} 字", f"MaxAI 0~{MAX_AI_MAX}"),
    ):
        L.append(f"  {_pad(label, 16)}{_pad(c, 26)}{s}")
    L.append("")

    L += ["二、最要紧的一条：指令里没有功能码参数", "",
          "  官方原话：「在通信指令填写参数中没有直接填写功能码，而是通过多个参数",
          "  填写共同确定功能码的。」所以 RW + Addr + Count 三个参数一组合，",
          "  实际发出的功能码就定了——**填错任何一个，功能码就悄悄变成另一个，",
          "  而指令不会报错**。`fc` 子命令就是干这件事的。", ""]
    L.append(f"  {_pad('功能码', 8)}{_pad('功能', 24)}{_pad('RW', 5)}"
             f"{_pad('Addr 段', 30)}{_pad('Count', 12)}CPU 地址")
    for code, desc, rw, addr, cnt, area in FC_TABLE:
        L.append(f"  {_pad(f'{code:02d}', 8)}{_pad(desc, 24)}{_pad(str(rw), 5)}"
                 f"{_pad(addr, 30)}{_pad(cnt, 12)}{area}")
    L += ["",
          "  **Count=1 与 Count>1 会把功能码从 05/06 变成 15/16**——",
          "  想写 5 个字却只写了 1 个，指令不报错，这是最典型的静默失败。",
          "  RW=1（写）只有 05 / 06 / 15 / 16 四个功能码，全部落在数字量输出段",
          "  或保持寄存器段；**写 1xxxx 与写 3xxxx 没有对应功能码**（02 与 04 只读）。", ""]

    L += ["三、参数表", "", "  客户端 MBUS_CLIENT（10 个）：", ""]
    for name, typ, desc in (
        ("Req", "IN BOOL", "=1：表示向服务器发送 Modbus 请求"),
        ("Connect", "IN BOOL", "=1：尝试与分配的 IP 地址及端口号建立连接；"
                               "=0：尝试断开已经建立的连接，**忽略 Req 的任何请求**"),
        ("IPAddr1-4", "IN BYTE", "服务器的 IP 地址，IPAddr1-4 为**高到低字节**"),
        ("IP_Port", "IN BYTE", "服务器的端口号（官方表标 BYTE，但 502 装不进一个字节"
                               "——官方表自身矛盾，按实际填 502 处理）"),
        ("RW", "IN BYTE", "=0：读；=1：写"),
        ("Addr", "IN DWORD", "要读写的参数的 Modbus 起始地址"),
        ("Count", "IN INT", f"要读写的数据长度；数字量 Count=1 表示 1 bit，"
                            f"最大 {COUNT_BITS_MAX} 位；模拟量与保持寄存器最大 "
                            f"{COUNT_WORDS_MAX} 字"),
        ("DataPtr", "IN_OUT DWORD", "数据寄存器地址指针，指向本地用于读写的数据区域首地址"),
        ("Done", "OUT BOOL", "以下任一条件时为真：已与服务器建立连接；已与服务器断开连接；"
                             "已接收 Modbus 响应；**发生错误**"),
        ("Error", "OUT BOOL", "出现错误，**仅一个周期有效**"),
    ):
        L.append(f"  {_pad(name, 14)}{_pad(typ, 14)}{desc}")
    L += ["", "  服务器 MBUS_SERVER（8 个，官方表未列 EN）：", ""]
    for name, typ, desc in (
        ("Connect", "IN BOOL", "=1：服务器接受来自客户端的请求；"
                               "=0：服务器可以断开已经建立的连接"),
        ("IP_Port", "IN WORD", "服务器本地端口号"),
        ("MaxIQ", "IN WORD", f"数字量输入/输出点数（Modbus 0xxxx 或 1xxxx），"
                             f"范围 0~{MAX_IQ_MAX}，=0 表示**禁用**对输入和输出的所有"
                             f"读取和写入，建议设 {MAX_IQ_SUGGEST}"),
        ("MaxAI", "IN WORD", f"模拟量输入点数（Modbus 3xxxx），范围 0~{MAX_AI_MAX}，"
                             f"=0 表示**禁用**模拟量输入的读取；CR40 与 CR60 建议 0，"
                             f"其他型号建议 {MAX_AI_SUGGEST}"),
        ("MaxHold", "IN WORD", "Modbus 4xxxx 或 4yyyyy 的 V 存储器中的**字**保持寄存器数"),
        ("HoldStart", "IN DWORD", "指向 V 存储器中保持寄存器**起始位置**的指针"),
        ("Done", "OUT BOOL", "同客户端"),
        ("Error", "OUT BOOL", "出现错误，仅一个周期有效"),
    ):
        L.append(f"  {_pad(name, 14)}{_pad(typ, 14)}{desc}")
    L.append("")

    L += ["四、三处最容易判反的", "",
          "  1. **Connect=0 会忽略 Req**。官方原话「=0：尝试断开已经建立的连接，",
          "     忽略 Req 的任何请求」。所以「Req 一直给 1、数据一直不动」最常见的",
          "     原因是 Connect 没给 1，不是网络问题（MT11）。",
          "  2. **MaxIQ=0 不是省资源，是禁用**。官方原话「=0 表示禁用对输入和输出的",
          "     所有读取和写入」。设成 0 想省点资源，结果是整台 PLC 的数字量读写全没了（MT8）。",
          "  3. **Count=1 会换功能码**。05/06 是「单个」，15/16 是「多个」，",
          "     只改 Count 就换，指令不提示（MT5）。", ""]

    L += ["五、库存储区：三种语义要分清", "",
          f"  {_pad('工具', 24)}{_pad('占多少', 30)}怎么判重叠",
          f"  {_pad('OUC（ouc_check）', 24)}{_pad('整个库一份 50 字节', 28)}"
          "**多行同址正常**，不判",
          f"  {_pad('GET/PUT（putget）', 24)}{_pad('每条操作一个 17 字节 TABLE', 28)}"
          "**组内两两判**",
          f"  {_pad('Modbus TCP（本工具）', 24)}"
          f"{_pad(f'客户端 {LIB_CLIENT_BYTES} + 服务器 {LIB_SERVER_BYTES}，按角色各一份', 28)}"
          "**组内不判、跨组判**",
          "",
          "  为什么不一样：OUC 库整个 CPU 只有一份，所以多行填同一地址是正常的；",
          "  GET/PUT 是每条操作一个 TABLE，所以组内必须两两判；",
          "  Modbus TCP 是**客户端一份、服务器一份**——同角色多行填同一地址正常，",
          "  但客户端段与服务器段不能叠。",
          "",
          "  同时做客户端和服务器要 "
          f"{LIB_CLIENT_BYTES + LIB_SERVER_BYTES} 字节两段，不能叠。",
          "  官方还补了一句：「使用建议地址无法确定是否有地址重叠，所以推荐手动输入",
          "  正确的库存储区首地址」——点「建议」是不安全的。", ""]

    L += ["六、MT 系列（本工具查的 12 条）", ""]
    for code, desc in (
        ("MT0", "角色 / RW / 数字 / IP 认不出"),
        ("MT1", f"软件版本低于 V{SW_MIN[0]}.{SW_MIN[1]}，库里没有这两条指令"),
        ("MT2", f"Count 越界或为零（位 {COUNT_BITS_MAX}、字 {COUNT_WORDS_MAX}）"),
        ("MT3", "Addr 不在任何合法地址段（含 5 位与 6 位两套写法混用）"),
        ("MT4", "RW 与 Addr 组合推不出功能码（写 1xxxx 或 3xxxx）"),
        ("MT5", "Count=1 会把功能码退化成 05 / 06，想批量就变了"),
        ("MT6", f"客户端连接数超过 {ACTIVE_MAX} 个主动资源（按 IP+端口 去重）"),
        ("MT7", f"服务器 MaxIQ / MaxAI / MaxHold 越界，或本地端口重复"),
        ("MT8", "服务器 MaxIQ=0 或 MaxAI=0 是「禁用」，与想访问矛盾"),
        ("MT9", "服务器 HoldStart + MaxHold×2 超出 V 区"),
        ("MT10", f"库存储区：同角色填了多个起始地址、客户端段与服务器段重叠、"
                 f"或与已用 V 区重叠（客户端 {LIB_CLIENT_BYTES} / 服务器 "
                 f"{LIB_SERVER_BYTES}）"),
        ("MT11", "Connect=0 但 Req 给 1（官方：忽略 Req 的任何请求）"),
    ):
        L.append(f"  {code:>4}  {desc}")
    L.append("")

    L += ["七、来源分级", "",
          "  official   V2.4 软件门槛 / 638 与 445 字节 / 2849 与 2969 字节程序空间 /",
          "             8 主动与 8 被动 / 1920 位与 120 字 / MaxIQ 0~256 与 MaxAI 0~56 /",
          "             7 个功能码与地址段 / 客户端 10 个参数与服务器 8 个参数 /",
          "             「Connect=0 忽略 Req」「MaxIQ=0 禁用」两句原话",
          "  inferred   「Count=1 与 Count>1 换功能码」是从功能码表推的（表里写",
          "             「=1 位」「=1 个字」与「1~1920 位」「1~120 字」，组合起来即得）",
          "  observed   无（本工具不读工程、不连设备）", ""]

    L += ["八、盲区（不判的部分）", "",
          "  · Error 只有一个 BOOL 且仅一个周期有效，官方没给错误码表 → 不内置、不猜",
          "  · 客户端参数表把 IP_Port 标成 BYTE，而 502 装不进一个字节 → 官方表矛盾",
          "  · 功能码 04 的 CPU 地址写 AIW0-AIW1100，而 MaxAI 上限 56 字 → 官方不一致",
          "  · 服务器侧的功能码支持范围官方这一页没逐条列 → 只判参数、不判功能码",
          "  · 表里看不到程序是否真的调用了这条指令", ""]

    L += ["九、工具分工", "",
          f"  {_pad('modbus_master_check.py', 26)}Modbus **RTU** 主站（MBUS_CTRL / MBUS_MSG）"
          "的轮询时序与资源",
          f"  {_pad('modbus_tcp_check.py', 26)}Modbus **TCP** 客户端/服务器的参数与功能码"
          "（本工具）",
          f"  {_pad('modbus_map.py', 26)}点表映射（40001 ↔ VW、HoldStart、字节序）",
          f"  {_pad('conn_budget.py', 26)}连接资源池（Modbus TCP 与 TCP 自由口抢同一组）",
          f"  {_pad('vspace_check.py', 26)}V 区大小与占用总账（--v-size 从那里取）", ""]
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_COLS = ["角色", "名称", "服务器IP", "端口", "Req", "Connect", "RW",
              "Modbus地址", "数量", "数据指针", "MaxIQ", "MaxAI", "MaxHold",
              "HoldStart", "软件版本", "库存储区"]
# 12 行：覆盖 MT0~MT11（MT9 要 --v-size、MT10 要 --used 才全出）
_DEMO_ROWS = [
    ["client", "读寄存器", "192.168.0.20", "502", "是", "是", "0",
     "40001", "10", "&VB100", "", "", "", "", "V2.4", "VB5000"],
    ["client", "读超长", "192.168.0.20", "502", "是", "是", "0",
     "40001", "200", "&VB100", "", "", "", "", "V2.4", "VB5000"],
    ["client", "写多位", "192.168.0.21", "502", "是", "是", "1",
     "000001", "8", "&QB0", "", "", "", "", "V2.4", "VB5638"],
    ["client", "写一个字", "192.168.0.21", "502", "是", "是", "1",
     "40001", "1", "&VB200", "", "", "", "", "V2.4", "VB5638"],
    ["client", "写输入段", "192.168.0.22", "502", "是", "是", "1",
     "10001", "1", "&VB300", "", "", "", "", "V2.4", "VB5638"],
    ["client", "地址错", "192.168.0.22", "502", "是", "是", "0",
     "20000", "5", "&VB300", "", "", "", "", "V2.4", "VB5638"],
    ["client", "断开连接", "192.168.0.23", "502", "是", "否", "0",
     "40001", "5", "&VB400", "", "", "", "", "V2.4", "VB5638"],
    ["client", "老软件", "192.168.0.23", "502", "是", "是", "0",
     "40001", "5", "&VB400", "", "", "", "", "V2.2", "VB5638"],
    ["SEND", "角色写错", "192.168.0.24", "502", "是", "是", "0",
     "40001", "5", "&VB500", "", "", "", "", "V2.4", "VB5638"],
    ["server", "服务器", "", "502", "", "是", "",
     "", "", "", "0", "0", "0", "&VB0", "V2.4", "VB5000"],
    ["server", "服务器2", "", "502", "", "是", "",
     "", "", "", "300", "60", "20000", "&VB1000", "V2.4", "VB5000"],
    ["server", "服务器3", "", "502", "", "是", "",
     "", "", "", "256", "56", "10", "&VB1000", "V2.4", "VB5000"],
]
# 再加 7 个客户端把主动连接数顶到 9 个（MT6）
for _i in range(7):
    _DEMO_ROWS.append(["client", f"多站{_i + 1}", f"192.168.0.{30 + _i}", "502",
                       "是", "是", "0", "40001", "5", "&VB600", "", "", "", "",
                       "V2.4", "VB5638"])
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Modbus TCP 客户端/服务器参数核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例通信表 CSV")
    sub.add_parser("map", help="打印官方硬数据、功能码表、参数表与 MT 系列")

    f = sub.add_parser("fc", help="由 RW + Addr + Count 反推功能码")
    f.add_argument("--rw", type=int, default=None, help="0 读 / 1 写")
    f.add_argument("--addr", type=int, default=None, help="Modbus 起始地址")
    f.add_argument("--count", type=int, default=None, help="位或字的个数")

    k = sub.add_parser("check", help="核对通信表 CSV")
    k.add_argument("path", help="通信表 CSV")
    k.add_argument("--v-size", default="", help="V 区字节数，如 8192 或 8KB")
    k.add_argument("--used", default="", help='程序已占用的 V 区，如 "VB0-200"')
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "fc":
        print(render_fc(args.rw, args.addr, args.count))
        return 0

    v_size = None
    if args.v_size:
        s = args.v_size.strip().upper().replace(" ", "")
        m = re.fullmatch(r"(\d+)\s*(KB|K)?", s)
        if not m:
            print(f"错误：--v-size「{args.v_size}」解析不出字节数，写成 8192 或 8KB",
                  file=sys.stderr)
            return 3
        v_size = int(m.group(1)) * (1024 if m.group(2) else 1)

    used = parse_used(args.used)
    if args.used and not used:
        print(f"错误：--used「{args.used}」解析不出区间，写成 VB0-200 这种形式",
              file=sys.stderr)
        return 3

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows, v_size, used)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
            "v_size": v_size,
        }, ensure_ascii=False, indent=2, default=str))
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
