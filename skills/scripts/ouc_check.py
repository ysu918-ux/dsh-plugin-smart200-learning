#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ouc_check.py — 开放式用户通信（OUC）指令参数核对（纯离线）。

为什么值得单做一个：包内 `conn_budget.py` 算的是**连接资源池**（8 主动 + 8 被动，
按不同 IP 计），它回答「池子满没满」。但现场关于 OUC 的问题**绝大多数不在池子上**：

  「TCP_CONNECT 一直报错，连接建不起来」
  「主动端和被动端到底谁连谁，两边都要调指令吗」
  「一次能发多少字节，我发 2000 字节对方只收到 1024」
  「发送 Done 置位了，可对方说没收到」
  「两个连接填了同一个 ConnID，先建的那个就不动了」
  「库存储区随便给了 100 个字节，跑一会儿就乱」
  「TCP 和 ISO-on-TCP 参数怎么不一样，TSAP 是什么」

这些全是**单条连接的参数对不对**，跟池子没关系。官方把三种协议、五条指令的参数
写得很细（本轮逐页核实：TCP 页 2024-01-12、ISO-on-TCP 页、UDP 页）：

  | 项 | 官方值 |
  |---|---|
  | 版本门槛 | 软件 **STEP 7-Micro/WIN SMART V2.2** + 固件 **V2.2**，两者都要 |
  | 库存储区 | **50 个字节的 V 存储器**，需**手动分配** |
  | 连接资源 | **8 个主动 + 8 个被动**；**UDP 只能算被动，所以 UDP 只有 8 个被动** |
  | 单次数据量 | **1024 字节** |
  | ConnID | **0 ~ 65534** |
  | 端口 | **1 ~ 49151**；**不能用 20、21、25、80、102、135、161、162、443、34962~34964**；建议 **2000~5000**；**被动连接的本地端口必须唯一** |
  | 调用位置 | **只可从主程序或中断例程中调用，但不可同时从这两个程序中调用** |
  | ISO 的 TSAP | **不能少于三个字符**；本地与远端要**交叉对应** |
  | 建连顺序 | **先触发服务器端（被动端），再触发客户端** |

三种协议不是换一个下拉框，**参数本身就不一样**：

  | | TCP_CONNECT | ISO_CONNECT | UDP_CONNECT |
  |---|---|---|---|
  | 有没有 Active | **有** | **有** | **没有**（只能被动） |
  | 远程怎么指定 | `RemPort` 端口 | `RemTsap` 字符串 | **没有**（在 UDP_SEND 里给 IP + RemPort） |
  | 本地怎么指定 | `LocPort` 端口 | `LocTsap` 字符串 | `LocPort` 端口 |
  | 被动端伙伴 IP | 写 **0** 表示接收所有请求 | 同左 | 没有 IP 参数 |

所以「把 TCP 的填法照抄到 UDP 上」必然多出两个不存在的参数——这是最典型的一类。

四条最容易判反的：

  1. **UDP 只能算被动连接。** 官方原话：「由于 UDP 通讯只能算作被动连接，
     所以 UDP 连接只有 8 个被动连接。」把 UDP 当主动填，两个池子同时算错：
     主动池虚高、被动池虚低。
  2. **UDP 发送成功不等于对方收到。** 官方原话：「如果远程设备未接收到发送的信息，
     不会报错。」Done 置位只代表**本机发出去了**。要可靠就得自己做应答。
  3. **被动端要先建连。** 官方在 ISO 页的例程注意里写明「在建立连接时需先触发
     服务器端的建立连接指令，再触发客户端」。顺序反了，主动端会先报连不上。
  4. **1024 是单次收发上限，不是连接带宽。** 发 2000 字节要拆两次，而拆开之后
     `MaxLen` 小于对端一次发的 `DataLen` 时，官方明说「消息超出缓冲区大小并被截短」
     ——**截短了只在 Error 时才看得出来**，正常 Done 也可能是半条。

它查这些（OC 系列）：

  OC0  协议 / 主动被动 / 连接 ID / IP / 调用位置 / 字节数认不出
  OC1  连接 ID 越界（0~65534）或同一 CPU 内重复
  OC2  端口越界（1~49151）/ 命中保留端口 / 被动连接的本地端口重复
  OC3  ISO 的 TSAP 少于 3 个字符 / 非 ISO 协议却填了 TSAP
  OC4  DataLen 或 MaxLen 不在 1~1024
  OC5  数据指针不是「& + I/Q/M/V + 宽度 + 偏移」这种形式
  OC6  库存储区不足 50 字节 / 与已用 V 区重叠
  OC7  主程序与中断例程同时调用 OUC 库（官方禁止）
  OC8  固件低于 V2.2，根本没有这个库
  OC9  UDP 行填了它没有的参数（Active / RemPort / TSAP）
  OC10 主动被动参数互斥（主动的 RemPort 不能为 0；被动的 RemPort 必须为 0）

用法：
  python ouc_check.py demo
  python ouc_check.py map
  python ouc_check.py ports                  # 端口规则与保留清单
  python ouc_check.py check 连接表.csv [--used "VB0-100"] [--json]

CSV 列（**一行一条连接**，表头可用中文别名，顺序随意；列名清单见 `demo` 输出）：
  conn_id / 连接ID       必填：0 ~ 65534
  proto / 协议           必填：TCP / ISO / UDP（也认 ISO-on-TCP、ISO_ON_TCP）
  active / 主动          必填：是 / 否（UDP 不用填，填了也报 OC9）
  ip / 伙伴IP            主动连接必填；被动可写 0（表示接收所有请求）
  rem_port / 远程端口     TCP 主动必填 1~49151；被动必须 0
  loc_port / 本地端口     1~49151；被动连接的本地端口不能重复
  rem_tsap / 远程TSAP     仅 ISO：不能少于三个字符
  loc_tsap / 本地TSAP     仅 ISO：不能少于三个字符，且要与对端交叉对应
  max_len / 接收最大字节  TCP_RECV / UDP_RECV 的 MaxLen，1~1024
  data_len / 发送字节     TCP_SEND / UDP_SEND 的 DataLen，1~1024
  ptr / 数据指针          如 &VB100（必须带 &，区只能是 I/Q/M/V）
  call_site / 调用位置    主程序 / 中断 / 两者
  lib_vb / 库存储区       如 VB0，库要占 50 个字节
  lib_size / 库存储区大小 缺省按 50 算
  fw / 固件              如 V2.2、V3.0

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只核对参数表，不读工程、不连设备、不发一帧数据**。实际端口占用、
防火墙、交换机 ACL、对方设备的连接上限，离线一律看不到。**建连先后顺序**
（先被动后主动）与「Req 要用上升沿」属于程序写法，组态表里看不到，只写进
`map` 的准则里。**TSAP 是否交叉对应需要两端两张表**，只给一端时只判长度、
不判交叉（进盲区）。**错误码（Status）含义**官方只说「详见手册」，本轮没有
拿到可引用的码表，所以本包**不内置 Status 含义、不猜**——报 Status 去查手册。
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
LIB_VB_BYTES = 50                 # 官方：开放式用户通信库需要使用 50 个字节的 V 存储器
CONN_ID_MIN, CONN_ID_MAX = 0, 65534   # 官方：可能的 ConnID 范围为 0 到 65534
PORT_MIN, PORT_MAX = 1, 49151     # 官方：有效端口号范围为 1 到 49151
DATA_MIN, DATA_MAX = 1, 1024      # 官方：DataLen / MaxLen 为 1 到 1024
TSAP_MIN_CHARS = 3                # 官方：TSAP 不能少于三个字符
ACTIVE_MAX, PASSIVE_MAX = 8, 8    # 官方：8 个主动连接 + 8 个被动连接
FW_MIN = (2, 2)                   # 官方：软件 V2.2 + 固件 V2.2 起才有 OUC 库

# 官方原话：「不能使用端口号 20、21、25、80、102、135、161、162、443 以及
# 34962 至 34964。这些端口具有特定用途。」
RESERVED_PORTS = (20, 21, 25, 80, 102, 135, 161, 162, 443,
                  34962, 34963, 34964)
PORT_SUGGEST = (2000, 5000)       # 官方：建议采用的端口号范围为 2000 到 5000

PROTO_TCP = "tcp"
PROTO_ISO = "iso"
PROTO_UDP = "udp"
PROTO_TEXT = {PROTO_TCP: "TCP", PROTO_ISO: "ISO-on-TCP", PROTO_UDP: "UDP"}
PROTO_ALIAS = {
    "tcp": PROTO_TCP, "tcp/ip": PROTO_TCP, "tcpip": PROTO_TCP,
    "iso": PROTO_ISO, "iso-on-tcp": PROTO_ISO, "isoon-tcp": PROTO_ISO,
    "iso_on_tcp": PROTO_ISO, "isoon tcp": PROTO_ISO, "iso on tcp": PROTO_ISO,
    "rfc1006": PROTO_ISO, "rfc-1006": PROTO_ISO,
    "udp": PROTO_UDP, "udp/ip": PROTO_UDP, "udpip": PROTO_UDP,
}
# 官方 UDP 页：UDP_CONNECT 的参数只有 EN / Req / ConnID / LocPort
# —— 没有 Active、没有 RemPort、没有 TSAP。
UDP_CONNECT_PARAMS = ("EN", "Req", "ConnID", "LocPort")

CALL_MAIN = "main"
CALL_INT = "int"
CALL_BOTH = "both"
CALL_TEXT = {CALL_MAIN: "主程序", CALL_INT: "中断例程", CALL_BOTH: "两处都调"}
CALL_ALIAS = {
    "主程序": CALL_MAIN, "main": CALL_MAIN, "main程序": CALL_MAIN,
    "ob1": CALL_MAIN, "主程序块": CALL_MAIN,
    "中断": CALL_INT, "中断例程": CALL_INT, "int": CALL_INT,
    "int0": CALL_INT, "中断程序": CALL_INT,
    "两者": CALL_BOTH, "两处": CALL_BOTH, "both": CALL_BOTH,
    "主程序和中断": CALL_BOTH, "both sites": CALL_BOTH,
}

CHECK_CODES = ("OC0", "OC1", "OC2", "OC3", "OC4",
               "OC5", "OC6", "OC7", "OC8", "OC9", "OC10")

# 指针：官方只说「指向 I、Q、M 或 V 存储器的 S7-200 SMART 指针（例如 &VB100）」
PTR_AREAS = ("I", "Q", "M", "V")
PTR_WIDTHS = ("B", "W", "D")

COL_ALIAS = {
    "conn_id": ("conn_id", "connid", "连接id", "连接标识", "id", "连接号"),
    "proto": ("proto", "protocol", "协议", "协议类型", "通信协议"),
    "active": ("active", "主动", "主动连接", "角色", "主被动"),
    "ip": ("ip", "伙伴ip", "ip地址", "对端ip", "远程ip", "addr"),
    "rem_port": ("rem_port", "remport", "远程端口", "远端端口"),
    "loc_port": ("loc_port", "locport", "本地端口"),
    "rem_tsap": ("rem_tsap", "remtsap", "远程tsap", "远端tsap"),
    "loc_tsap": ("loc_tsap", "loctsap", "本地tsap"),
    "max_len": ("max_len", "maxlen", "接收最大字节", "接收长度", "最大接收"),
    "data_len": ("data_len", "datalen", "发送字节", "发送长度", "数据长度"),
    "ptr": ("ptr", "dataptr", "数据指针", "指针", "缓冲区"),
    "call_site": ("call_site", "callsite", "调用位置", "调用处", "在哪个程序调用"),
    "lib_vb": ("lib_vb", "libvb", "库存储区", "库存储器", "库区"),
    "lib_size": ("lib_size", "libsize", "库存储区大小", "库区大小"),
    "fw": ("fw", "固件", "固件版本", "cpu固件"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    """认 1 / 1.0 / #1 / ConnID=1。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    for pre in ("CONNID=", "CONNID", "ID=", "ID", "#"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_proto(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    return PROTO_ALIAS.get(s)


def parse_active(v) -> bool | None:
    s = _s(v).lower().replace(" ", "")
    if s in ("是", "y", "yes", "true", "1", "主动", "客户端", "client", "主"):
        return True
    if s in ("否", "n", "no", "false", "0", "被动", "服务端", "server", "从"):
        return False
    return None


def parse_call(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    if not s:
        return None
    return CALL_ALIAS.get(s)


def parse_ip(v) -> ipaddress.IPv4Address | None:
    """认 192.168.0.101 / 0 / 0.0.0.0。"""
    s = _s(v).replace(" ", "")
    if not s:
        return None
    if s in ("0", "0.0.0.0"):
        return ipaddress.IPv4Address("0.0.0.0")
    try:
        return ipaddress.IPv4Address(s)
    except ipaddress.AddressValueError:
        return None


def parse_tsap(v) -> str:
    """TSAP 原样保留（去空格），只用来数长度与比对。"""
    return _s(v).replace(" ", "")


def parse_ptr(v) -> str:
    s = _s(v).upper().replace(" ", "")
    return s


def parse_vb(v) -> int | None:
    """认 VB3000 / VW3000 / 3000（库存储区起始）。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    for pre in ("VB", "VW", "VD", "V"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_used(text: str) -> list[tuple[int, int]]:
    """把 "VB0-100,VB2000-2100" 解析成 [(0,100),(2000,2100)]（含两端）。"""
    out: list[tuple[int, int]] = []
    for chunk in re.split(r"[,;，；\s]+", _s(text)):
        if not chunk:
            continue
        m = re.fullmatch(r"V?B?(\d+)\s*(?:[-~到]\s*V?B?(\d+))?", chunk, re.I)
        if not m:
            continue
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        out.append((min(a, b), max(a, b)))
    return out


def parse_fw(v) -> tuple[int, int] | None:
    """认 V2.2 / 2.2 / V3.0。"""
    s = _s(v).upper().replace(" ", "").lstrip("V")
    if not s:
        return None
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def ptr_problem(p: str) -> str:
    """检查数据指针。返回空串表示没问题。"""
    if not p:
        return ""
    if not p.startswith("&"):
        return (f"「{p}」没带 & ——官方示例是 &VB100 这种「指针」形式；"
                "写 VB100 只是把 100 当数值传进去，指令会去读一个莫名其妙的地址")
    body = p[1:]
    # 少了宽度字母：&V100 / &I0
    m0 = re.fullmatch(r"([A-Z]{1,2})(\d+)", body)
    if m0 and m0.group(1) in PTR_AREAS:
        return f"「{p}」少了宽度字母，写成 &{m0.group(1)}B{m0.group(2)}"
    m = re.fullmatch(r"([A-Z])([BWD])(\d+)", body)
    if not m:
        return f"「{p}」不是合法的指针形式，写成 &VB100 / &IB0 / &QB0 / &MB0"
    area = m.group(1)
    if area not in PTR_AREAS:
        return (f"「{p}」指向 {area} 区——官方只允许指向 I、Q、M 或 V；"
                "L 区存得下指针，但指针指不到 L 区")
    return ""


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
    if "conn_id" not in mapping.values():
        return [], ("表头里至少要有「连接ID」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "conn_id": parse_int(g.get("conn_id")),
            "conn_raw": _s(g.get("conn_id")),
            "proto": parse_proto(g.get("proto")),
            "proto_raw": _s(g.get("proto")),
            "active": parse_active(g.get("active")),
            "active_raw": _s(g.get("active")),
            "ip": parse_ip(g.get("ip")),
            "ip_raw": _s(g.get("ip")),
            "rem_port": parse_int(g.get("rem_port")),
            "rem_port_raw": _s(g.get("rem_port")),
            "loc_port": parse_int(g.get("loc_port")),
            "loc_port_raw": _s(g.get("loc_port")),
            "rem_tsap": parse_tsap(g.get("rem_tsap")),
            "loc_tsap": parse_tsap(g.get("loc_tsap")),
            "max_len": parse_int(g.get("max_len")),
            "max_raw": _s(g.get("max_len")),
            "data_len": parse_int(g.get("data_len")),
            "data_raw": _s(g.get("data_len")),
            "ptr": parse_ptr(g.get("ptr")),
            "call_site": parse_call(g.get("call_site")),
            "call_raw": _s(g.get("call_site")),
            "lib_vb": parse_vb(g.get("lib_vb")),
            "lib_vb_raw": _s(g.get("lib_vb")),
            "lib_size": parse_int(g.get("lib_size")),
            "fw": parse_fw(g.get("fw")),
            "fw_raw": _s(g.get("fw")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["conn_id"] is not None:
        return f"ConnID {r['conn_id']}"
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def _port_problem(p: int) -> str:
    """端口号本身的问题。返回空串表示没问题。"""
    if p < PORT_MIN or p > PORT_MAX:
        return (f"{p} 超出 {PORT_MIN}~{PORT_MAX}——官方给的有效范围就是这一段，"
                "再大的是系统保留段")
    if p in RESERVED_PORTS:
        return (f"{p} 是官方点名不能用的端口——20/21/25/80/102/135/161/162/443 "
                "以及 34962~34964 都有特定用途（FTP、SMTP、HTTP、SNMP、HTTPS 等），"
                "占用了会和系统服务撞")
    return ""


def check(rows: list[dict], used: list[tuple[int, int]] | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []

    # ---- OC0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["conn_id"] is None:
            _add(findings, "OC0", "ERROR", w,
                 f"连接 ID「{r['conn_raw']}」认不出——写 0~{CONN_ID_MAX} 的十进制数")
        if r["proto"] is None:
            _add(findings, "OC0", "ERROR", w,
                 f"协议「{r['proto_raw']}」认不出——写 TCP / ISO / UDP"
                 "（ISO 也认 ISO-on-TCP）")
        if r["proto"] is not None and r["proto"] != PROTO_UDP and r["active"] is None:
            _add(findings, "OC0", "ERROR", w,
                 f"主动/被动「{r['active_raw']}」认不出——写「是」（主动、客户端）"
                 "或「否」（被动、服务端）。UDP 不用填，它只能是被动")
        if r["ip_raw"] and r["ip"] is None:
            _add(findings, "OC0", "ERROR", w,
                 f"伙伴 IP「{r['ip_raw']}」认不出——写点分十进制，如 192.168.0.101；"
                 "被动端也可以写 0")
        if r["call_raw"] and r["call_site"] is None:
            _add(findings, "OC0", "WARN", w,
                 f"调用位置「{r['call_raw']}」认不出——写「主程序」「中断」或「两者」")
        for raw_key, key, nm in (("rem_port_raw", "rem_port", "远程端口"),
                                 ("loc_port_raw", "loc_port", "本地端口"),
                                 ("max_raw", "max_len", "接收最大字节"),
                                 ("data_raw", "data_len", "发送字节"),
                                 ("lib_vb_raw", "lib_vb", "库存储区")):
            if r[raw_key] and r[key] is None:
                _add(findings, "OC0", "ERROR", w,
                     f"{nm}「{r[raw_key]}」认不出——必须是数字")

    # ---- OC1：连接 ID ---------------------------------------------------- #
    seen: dict[int, list[str]] = {}
    for r in rows:
        if r["conn_id"] is None:
            continue
        if r["conn_id"] < CONN_ID_MIN or r["conn_id"] > CONN_ID_MAX:
            _add(findings, "OC1", "ERROR", _label(r),
                 f"连接 ID {r['conn_id']} 超出 {CONN_ID_MIN}~{CONN_ID_MAX}——"
                 "官方给的范围就是这一段")
        seen.setdefault(r["conn_id"], []).append(f"第 {r['line']} 行")
    for cid, where in seen.items():
        if len(where) > 1:
            _add(findings, "OC1", "ERROR", f"ConnID {cid}",
                 f"连接 ID {cid} 被写了 {len(where)} 次（{'、'.join(where)}）——"
                 "官方：CPU 用 ConnID 给后续指令标识该连接，"
                 "TCP_SEND / TCP_RECV / DISCONNECT 都靠它找连接。"
                 "两条连接共用一个 ID，后建的那条会顶掉先建的，"
                 "现象是「一条好好的，另一条时通时不通」")

    # ---- OC2：端口 ------------------------------------------------------- #
    passive_ports: dict[int, list[str]] = {}
    for r in rows:
        w = _label(r)
        is_passive = r["active"] is False or r["proto"] == PROTO_UDP
        if r["loc_port"] is not None:
            prob = _port_problem(r["loc_port"])
            if prob:
                _add(findings, "OC2", "ERROR", w, f"本地端口：{prob}")
            elif is_passive:
                passive_ports.setdefault(r["loc_port"], []).append(
                    f"{w}（第 {r['line']} 行）")
            elif not (PORT_SUGGEST[0] <= r["loc_port"] <= PORT_SUGGEST[1]):
                _add(findings, "OC2", "WARN", w,
                     f"本地端口 {r['loc_port']} 不在建议区间 "
                     f"{PORT_SUGGEST[0]}~{PORT_SUGGEST[1]} 内",
                     )
        if r["rem_port"] is not None and r["proto"] != PROTO_UDP:
            prob = _port_problem(r["rem_port"])
            if prob and r["rem_port"] != 0:
                _add(findings, "OC2", "ERROR", w, f"远程端口：{prob}")
    for port, where in passive_ports.items():
        if len(where) > 1:
            _add(findings, "OC2", "ERROR", f"本地端口 {port}",
                 f"本地端口 {port} 被 {len(where)} 条被动连接同时使用"
                 f"（{'、'.join(where)}）——官方原话："
                 "「对于所有被动连接，本地端口号必须唯一」")

    # ---- OC3：ISO 的 TSAP ------------------------------------------------ #
    for r in rows:
        w = _label(r)
        if r["proto"] == PROTO_ISO:
            for key, nm in (("loc_tsap", "本地 TSAP"), ("rem_tsap", "远程 TSAP")):
                v = r[key]
                if not v:
                    _add(findings, "OC3", "WARN", w,
                         f"ISO-on-TCP 没给{nm}——官方：TSAP 不能少于三个字符，"
                         "本地与远端要交叉对应")
                elif len(v) < TSAP_MIN_CHARS:
                    _add(findings, "OC3", "ERROR", w,
                         f"{nm}「{v}」只有 {len(v)} 个字符——官方要求不能少于 "
                         f"{TSAP_MIN_CHARS} 个字符")
        elif r["proto"] in (PROTO_TCP, PROTO_UDP):
            if r["loc_tsap"] or r["rem_tsap"]:
                _add(findings, "OC3", "ERROR", w,
                     f"{PROTO_TEXT[r['proto']]} 协议却填了 TSAP"
                     f"（本地「{r['loc_tsap']}」/ 远程「{r['rem_tsap']}」）——"
                     "TSAP 是 ISO-on-TCP 专用的，TCP 与 UDP 用端口号寻址，"
                     "填了也不生效，只是把「以为配了」的错觉留给自己")

    # ---- OC4：数据长度 --------------------------------------------------- #
    for r in rows:
        w = _label(r)
        for key, nm in (("data_len", "发送字节 DataLen"),
                        ("max_len", "接收最大字节 MaxLen")):
            v = r[key]
            if v is None:
                continue
            if v < DATA_MIN or v > DATA_MAX:
                _add(findings, "OC4", "ERROR", w,
                     f"{nm} = {v}，不在 {DATA_MIN}~{DATA_MAX} ——官方给的单次"
                     "收发上限就是 1024 字节。要发更多就拆成多次，"
                     "但注意每次都要 Req 给一个上升沿")
        if (r["data_len"] is not None and r["max_len"] is not None
                and r["max_len"] < r["data_len"]):
            _add(findings, "OC4", "WARN", w,
                 f"接收最大字节 {r['max_len']} 小于发送字节 {r['data_len']}——"
                 "如果是同一条连接上自己发、自己收，对端一次发过来的整条消息会超出"
                 "本机缓冲区；官方原话：「如果指令置位 Error 输出，则消息超出缓冲区"
                 "大小（MaxLen）并被截短」，也就是说截短只在 Error 时才看得见")

    # ---- OC5：数据指针 --------------------------------------------------- #
    for r in rows:
        prob = ptr_problem(r["ptr"])
        if prob:
            _add(findings, "OC5", "ERROR", _label(r), f"数据指针：{prob}")

    # ---- OC6：库存储区 --------------------------------------------------- #
    # 注意：OUC 库只有**一份**，一个 CPU 只能给它分配一段 V 区。
    # 所以「多行填同一个库区起始地址」是**正常的**（每条连接都引用同一个库区），
    # 不能按「两两重叠」去判——那是 motion_check 里「每轴一份组态块」的语义，
    # 搬过来会误报一大片。
    lib_sizes: dict[int, set[int]] = {}
    for r in rows:
        if r["lib_vb"] is None:
            continue
        size = r["lib_size"] if r["lib_size"] else LIB_VB_BYTES
        if size < LIB_VB_BYTES:
            _add(findings, "OC6", "ERROR", _label(r),
                 f"库存储区只给了 {size} 个字节——官方：开放式用户通信库需要"
                 f" {LIB_VB_BYTES} 个字节的 V 存储器，而且要手动分配。"
                 "给少了库会踩到别的变量上，现象是「跑一会儿数值全乱」")
        lib_sizes.setdefault(r["lib_vb"], set()).add(size)
    if len(lib_sizes) > 1:
        spots = "、".join(f"VB{k}" for k in sorted(lib_sizes))
        _add(findings, "OC6", "ERROR", "库存储区",
             f"表里出现了 {len(lib_sizes)} 个不同的库区起始地址（{spots}）——"
             "OUC 库只有**一份**，一个 CPU 只能给它分配一段 V 区。"
             "填多个不同地址，说明把「每条连接一个库区」当成了规则；"
             "实际上多出来的那几段要么白占，要么与真正的库区互相踩")
    for start, sizes in lib_sizes.items():
        size = max(max(sizes), LIB_VB_BYTES)
        end = start + size - 1
        for ua, ub in used:
            if start <= ub and ua <= end:
                _add(findings, "OC6", "ERROR", f"库存储区 VB{start}",
                     f"库存储区 VB{start}~VB{end} 与已用变量 VB{ua}~VB{ub} 重叠——"
                     "官方在这句上加了感叹号："
                     "「一定不能与程序中使用的其他 V 区地址重叠！！」"
                     "叠上去不会报错，只会让两边互相改数")

    # ---- OC7：调用位置 --------------------------------------------------- #
    sites = {r["call_site"] for r in rows if r["call_site"]}
    if CALL_BOTH in sites or (CALL_MAIN in sites and CALL_INT in sites):
        _add(findings, "OC7", "ERROR", "调用位置",
             "主程序与中断例程都在调 OUC 库——官方原话："
             "「只可从主程序或中断例程中调用库函数，但不可同时从这两个程序中调用」。"
             "两边同时调，库内部的静态状态会被两个上下文交替改写，"
             "现象是「偶发 Status 乱跳」「连接自己断了」")

    # ---- OC8：版本门槛 --------------------------------------------------- #
    for r in rows:
        if r["fw"] is None:
            continue
        if r["fw"] < FW_MIN:
            _add(findings, "OC8", "ERROR", _label(r),
                 f"固件 {r['fw_raw']} 低于 V{FW_MIN[0]}.{FW_MIN[1]}——官方："
                 "「S7-200 SMART 在 CPU 硬件固件及编程软件版本均升级到 V2.2 之后"
                 "才开始支持开放式通信」。低于 V2.2 的硬件**不支持**这个协议，"
                 "不是「配置麻烦」；软件低于 V2.2 时指令树里根本没有这个库")

    # ---- OC9：UDP 填了它没有的参数 --------------------------------------- #
    for r in rows:
        if r["proto"] != PROTO_UDP:
            continue
        w = _label(r)
        extras = []
        if r["active_raw"]:
            extras.append(f"主动/被动「{r['active_raw']}」")
        if r["rem_port_raw"]:
            extras.append(f"远程端口「{r['rem_port_raw']}」")
        if r["rem_tsap"] or r["loc_tsap"]:
            extras.append("TSAP")
        if extras:
            _add(findings, "OC9", "ERROR", w,
                 f"UDP 行填了它没有的参数：{'、'.join(extras)}——"
                 "官方 UDP 页里 UDP_CONNECT 的参数只有 "
                 f"{'、'.join(UDP_CONNECT_PARAMS)}。UDP 没有 Active（它只能是被动）、"
                 "没有 RemPort（远程 IP 与端口在 UDP_SEND 里给）、也没有 TSAP。"
                 "填了不会生效，但会让人以为「已经配成主动了」")
    # UDP 只占被动资源——这条与 conn_budget 的 N13 是同一件事的两面
    udp_n = sum(1 for r in rows if r["proto"] == PROTO_UDP)
    if udp_n > PASSIVE_MAX:
        _add(findings, "OC9", "ERROR", "UDP 连接数",
             f"UDP 连接 {udp_n} 条，超过 {PASSIVE_MAX} 条——官方原话："
             "「由于 UDP 通讯只能算作被动连接，所以 UDP 连接只有 8 个被动连接」。"
             "注意 UDP **不占主动池**，所以别拿 8+8 去算 UDP 的上限")

    # ---- OC10：主动被动的参数互斥 ---------------------------------------- #
    for r in rows:
        if r["proto"] == PROTO_UDP:
            continue
        w = _label(r)
        if r["active"] is True:
            if r["rem_port"] == 0:
                _add(findings, "OC10", "ERROR", w,
                     "主动连接把远程端口填了 0——官方：远程端口号范围为 "
                     f"{PORT_MIN} 到 {PORT_MAX}，只有**被动连接**才用零。"
                     "主动连接填 0 等于「连到对方 0 号端口」，永远连不上")
            if r["ip"] is not None and r["ip"] == ipaddress.IPv4Address("0.0.0.0"):
                _add(findings, "OC10", "ERROR", w,
                     "主动连接的伙伴 IP 填了 0——官方那句「服务器侧 IP 地址写 0，"
                     "表示接收所有请求」说的是**被动端**。主动端写 0 是没有目标的，"
                     "连接建不起来")
        elif r["active"] is False:
            if r["rem_port"] is not None and r["rem_port"] != 0:
                _add(findings, "OC10", "ERROR", w,
                     f"被动连接的远程端口填了 {r['rem_port']}——官方："
                     "「对于被动连接，使用零」。被动端不知道谁会连进来，"
                     "远程端口对它没有意义；填了非零值不会让它「只听这个端口」")
            if r["ip"] is not None and r["ip"] == ipaddress.IPv4Address("0.0.0.0"):
                _add(findings, "OC10", "INFO", w,
                     "被动端伙伴 IP 写 0——这是官方推荐写法，表示接收所有请求。"
                     "想只让某台设备连进来，才填具体 IP")

    # ---- 盲区（永远成立的话不写在这里） -------------------------------- #
    if not any(r["lib_vb"] is not None for r in rows):
        blind.append("表里没有库存储区——官方要求开放式用户通信库占 50 个字节的 V 存储器"
                     "且必须手动分配，没给起始地址就查不了「与程序变量重叠」")
    if not any(r["fw"] is not None for r in rows):
        blind.append("表里没有固件版本——V2.2 是 OUC 的硬门槛，没给就判不了 OC8")
    if not any(r["call_site"] for r in rows):
        blind.append("表里没有调用位置——官方禁止主程序与中断例程同时调用 OUC 库，"
                     "没给就没法判 OC7")
    if any(r["proto"] == PROTO_ISO for r in rows) and not any(
            r["rem_tsap"] and r["loc_tsap"] for r in rows):
        blind.append("ISO 连接没有同时给本地与远程 TSAP——「交叉对应」要两端两张表才能对，"
                     "只给一端只能判长度（OC3）")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对参数表，不读工程文件、不连设备、不发一帧数据",
    "连接资源池（8 主动 + 8 被动）归 conn_budget.py 判，本工具只管单条连接的参数",
    "TSAP 的「交叉对应」需要两端两张表；只给一端时只判长度，不判交叉",
    "建连先后顺序（先被动后主动）与「Req 用上升沿」属于程序写法，组态表里看不到",
    "1024 字节是单次收发上限，不是连接带宽；拆成多次发仍受每条一次 Req 的限制",
    "UDP 只能算被动连接，所以 UDP 不占主动池——这一条同时写进 conn_budget 的 N13",
    "Status 错误码含义官方只说「详见手册」，本包不内置、不猜",
    "端口 1~49151 与保留清单（20/21/25/80/102/135/161/162/443、34962~34964）"
    "都是官方原文，不是本包经验值",
    "实际端口占用、防火墙、交换机 ACL、对方设备的连接上限，离线看不到",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    """按显示宽度补空格（中文算两格）。"""
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"开放式用户通信（OUC）参数核对 —— {len(rows)} 条连接", "=" * 56, ""]

    lines.append("连接一览：")
    for r in rows:
        proto = PROTO_TEXT.get(r["proto"], r["proto_raw"] or "?")
        if r["proto"] == PROTO_UDP:
            role = "被动（UDP 只能被动）"
        elif r["active"] is True:
            role = "主动"
        elif r["active"] is False:
            role = "被动"
        else:
            role = "?"
        tail = []
        if r["proto"] == PROTO_ISO:
            tail.append(f"TSAP {r['loc_tsap'] or '?'}→{r['rem_tsap'] or '?'}")
        else:
            tail.append(f"端口 {r['loc_port'] if r['loc_port'] is not None else '?'}"
                        f"→{r['rem_port'] if r['rem_port'] is not None else '?'}")
        if r["data_len"] is not None:
            tail.append(f"发 {r['data_len']}B")
        if r["max_len"] is not None:
            tail.append(f"收 {r['max_len']}B")
        lines.append(f"  {_pad(_label(r), 13)}{_pad(proto, 13)}{_pad(role, 20)}"
                     f"{'  '.join(tail)}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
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


def render_ports() -> str:
    L = ["OUC 端口规则（官方原文）", "=" * 56, "",
         f"  有效范围        {PORT_MIN} ~ {PORT_MAX}",
         f"  建议区间        {PORT_SUGGEST[0]} ~ {PORT_SUGGEST[1]}",
         "  被动连接        本地端口必须唯一（不能两条被动连接用同一个端口）",
         "  TCP 被动        远程端口用 0",
         "  UDP             只有被动；远程端口不在 CONNECT 里给，在 UDP_SEND 里给",
         "",
         "官方点名不能用的端口：", ""]
    why = {20: "FTP 数据", 21: "FTP 控制", 25: "SMTP", 80: "HTTP", 102: "ISO-TSAP",
           135: "RPC", 161: "SNMP", 162: "SNMP Trap", 443: "HTTPS"}
    for p in (20, 21, 25, 80, 102, 135, 161, 162, 443):
        L.append(f"  {p:>6}  {why.get(p, '特定用途')}")
    L.append("  34962~34964  PROFINET 相关（RT / IRT 端口）")
    L += ["",
          "官方原话：「不能使用端口号 20、21、25、80、102、135、161、162、443",
          "以及 34962 至 34964。这些端口具有特定用途。」", "",
          "所以拿 102 端口做自由口 TCP 是最常见的一脚——ISO-on-TCP 自己就要用 102。"]
    return "\n".join(L)


def render_map() -> str:
    lines = ["S7-200 SMART 开放式用户通信（OUC）—— 官方硬数据与 OC 系列", "=" * 56, "",
             "一、官方硬数据", ""]
    for label, val in (
        ("版本门槛", f"软件 **V{FW_MIN[0]}.{FW_MIN[1]}** + 固件 **V{FW_MIN[0]}.{FW_MIN[1]}**，"
                     "两者都要；低于 V2.2 硬件不支持、软件无此库"),
        ("库存储区", f"**{LIB_VB_BYTES} 个字节的 V 存储器**，需**手动分配**，"
                     "**一定不能与程序中其他 V 区地址重叠**"),
        ("连接资源", f"**{ACTIVE_MAX} 个主动 + {PASSIVE_MAX} 个被动**；"
                     "**UDP 只能算被动，所以 UDP 只有 8 个被动**"),
        ("单次数据量", f"**{DATA_MAX} 字节**"),
        ("ConnID", f"**{CONN_ID_MIN} ~ {CONN_ID_MAX}**"),
        ("端口", f"**{PORT_MIN} ~ {PORT_MAX}**；建议 {PORT_SUGGEST[0]}~{PORT_SUGGEST[1]}"),
        ("调用位置", "**只可从主程序或中断例程中调用，但不可同时从这两个程序中调用**"),
        ("ISO 的 TSAP", f"**不能少于 {TSAP_MIN_CHARS} 个字符**；本地与远端要**交叉对应**"),
        ("建连顺序", "**先触发服务器端（被动端），再触发客户端**"),
    ):
        lines.append(f"  {_pad(label, 12)}{val}")
    lines += ["", "二、三种协议参数不一样（照抄必错）", ""]
    lines.append("  " + _pad("", 14) + _pad("TCP_CONNECT", 18)
                 + _pad("ISO_CONNECT", 18) + "UDP_CONNECT")
    for a, b, c, d in (
        ("有 Active", "有", "有", "**没有**（只能被动）"),
        ("远程怎么给", "RemPort 端口", "RemTsap 字符串", "**没有**，在 UDP_SEND 里给"),
        ("本地怎么给", "LocPort 端口", "LocTsap 字符串", "LocPort 端口"),
        ("被动端 IP 写 0", "接收所有请求", "接收所有请求", "没有 IP 参数"),
    ):
        lines.append("  " + _pad(a, 14) + _pad(b, 18) + _pad(c, 18) + d)
    lines += ["", "三、五条指令的参数", "",
              "  · **CONNECT（TCP_CONNECT / ISO_CONNECT / UDP_CONNECT）**："
              "EN、Req（**上升沿触发**）、ConnID、LocPort 或 LocTsap、"
              "主动时还要 IPaddr1~4 与 RemPort 或 RemTsap",
              "  · **TCP_SEND / UDP_SEND**：EN、Req（**上升沿**）、ConnID、"
              "DataLen（1~1024）、DataPtr（**&VB100 这种指针**）；"
              "UDP_SEND 还要 IPaddr1~4 与 RemPort",
              "  · **TCP_RECV / UDP_RECV**：EN（**建议常 1**）、ConnID、"
              "MaxLen（1~1024）、DataPtr；输出多一个 **Length = 实际收到的字节数**",
              "  · **DISCONNECT**：EN、Req（**上升沿**）、ConnID",
              "  · 输出统一是 **Done / Busy / Error / Status**；"
              "**Busy 或 Done 时 Status 为 0**，只有 Error 时 Status 才有意义",
              "",
              "四、四条最容易判反的", "",
              "  · **UDP 只能算被动连接**：官方原话「由于 UDP 通讯只能算作被动连接，"
              "所以 UDP 连接只有 8 个被动连接」。当主动填，两个池子同时算错",
              "  · **UDP 发送成功不等于对方收到**：官方原话「如果远程设备未接收到发送的"
              "信息，不会报错」。Done 只代表本机发出去了",
              "  · **被动端要先建连**：官方在例程注意里写「需先触发服务器端的建立连接"
              "指令，再触发客户端」。反了，主动端先报连不上",
              "  · **1024 是单次上限不是带宽**：MaxLen 小于对端一次发的 DataLen 时，"
              "官方说「消息超出缓冲区大小并被截短」——截短只在 Error 时看得见",
              "",
              "五、OC 系列 11 条", ""]
    for code, sev, what in (
        ("OC0", "ERROR", "协议 / 主动被动 / 连接 ID / IP / 调用位置 / 数字认不出"),
        ("OC1", "ERROR", f"连接 ID 越界（{CONN_ID_MIN}~{CONN_ID_MAX}）或同一 CPU 内重复"),
        ("OC2", "ERROR", f"端口越界（{PORT_MIN}~{PORT_MAX}）/ 命中保留端口 / "
                         "被动连接的本地端口重复"),
        ("OC3", "ERROR", f"ISO 的 TSAP 少于 {TSAP_MIN_CHARS} 个字符 / "
                         "非 ISO 协议却填了 TSAP"),
        ("OC4", "ERROR", f"DataLen 或 MaxLen 不在 {DATA_MIN}~{DATA_MAX}"),
        ("OC5", "ERROR", "数据指针不是「& + I/Q/M/V + 宽度 + 偏移」"),
        ("OC6", "ERROR", f"库存储区不足 {LIB_VB_BYTES} 字节 / 与已用 V 区重叠"),
        ("OC7", "ERROR", "主程序与中断例程同时调用 OUC 库（官方禁止）"),
        ("OC8", "ERROR", f"固件低于 V{FW_MIN[0]}.{FW_MIN[1]}，根本没有这个库"),
        ("OC9", "ERROR", "UDP 行填了它没有的参数（Active / RemPort / TSAP）"),
        ("OC10", "ERROR/INFO", "主动被动参数互斥：主动 RemPort 不能为 0、"
                               "被动 RemPort 必须为 0"),
    ):
        lines.append("  " + _pad(code, 7) + _pad(sev, 12) + what)
    lines += ["", "六、和 conn_budget.py 的分工", "",
              "  · `conn_budget.py`（N 系列）：**池子满没满**——8 主动 + 8 被动按不同 IP 计",
              "  · 本工具（OC 系列）：**这一条连接的参数对不对**——ID、端口、TSAP、"
              "长度、指针、库区、调用位置、版本",
              "  · 两边唯一的重叠是 UDP 归属：本工具报 OC9，"
              "`conn_budget.py` 报 N13，说的是同一件事的两面"]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


# ---------------------------------------------------------------- 样例
_DEMO_COLS = ["连接ID", "协议", "主动", "伙伴IP", "远程端口", "本地端口",
              "远程TSAP", "本地TSAP", "接收最大字节", "发送字节", "数据指针",
              "调用位置", "库存储区", "库存储区大小", "固件"]
# 每一行都故意踩一个坑：
#   1  TCP 主动，102 端口（保留） + 远程端口 0（被动才用 0）
#   2  TCP 被动，远程端口填了 502（被动必须为 0），本地端口与 3 号撞
#   3  TCP 被动，本地端口与 2 号撞
#   4  ISO 主动，TSAP 只有两个字符
#   5  UDP 填了主动 + 远程端口 + TSAP（三个它都没有的参数）
#   6  长度 2048 超 1024，指针没带 &
#   6  固件 V2.1，库区只给 20 字节；7 库区又换了一个 VB4000（库只有一份）
_DEMO_ROWS = [
    ["1", "TCP", "是", "192.168.0.101", "0", "102", "", "", "100", "100",
     "&VB0", "主程序", "VB3000", "50", "V2.2"],
    ["2", "TCP", "否", "0", "502", "2000", "", "", "200", "200",
     "&VB1000", "主程序", "VB3000", "50", "V2.2"],
    ["3", "TCP", "否", "0", "0", "2000", "", "", "200", "200",
     "&VB2000", "中断", "VB3000", "50", "V2.2"],
    ["4", "ISO", "是", "192.168.0.102", "", "2001", "10", "03.01", "100", "100",
     "&VB3000", "主程序", "VB3000", "50", "V2.2"],
    ["5", "UDP", "是", "192.168.0.103", "2001", "2002", "10.00", "03.01",
     "100", "100", "&VB4000", "主程序", "VB3000", "50", "V2.2"],
    ["6", "TCP", "是", "192.168.0.104", "502", "2003", "", "", "2048", "2048",
     "VB5000", "主程序", "VB3000", "20", "V2.1"],
    ["7", "TCP", "是", "192.168.0.105", "502", "2004", "", "", "100", "100",
     "&LB0", "主程序", "VB4000", "50", "V2.2"],
    ["1", "TCP", "是", "192.168.0.106", "502", "2005", "", "", "100", "100",
     "&VB6000", "主程序", "VB3000", "50", "V2.2"],
    ["9", "S7", "", "", "", "", "", "", "", "", "", "", "", "", ""],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="开放式用户通信（OUC）参数核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例连接表 CSV")
    sub.add_parser("map", help="打印官方硬数据、三种协议差异、指令参数与 OC 系列")
    sub.add_parser("ports", help="打印端口规则与官方保留端口清单")

    k = sub.add_parser("check", help="核对连接表 CSV")
    k.add_argument("path", help="连接表 CSV")
    k.add_argument("--used", default="", help='已用变量区间，如 "VB0-100,VB2000-2100"')
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "ports":
        print(render_ports())
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3
    used = parse_used(args.used)
    if args.used and not used:
        print(f"错误：--used「{args.used}」解析不出区间，写成 VB0-100 这种形式",
              file=sys.stderr)
        return 3

    findings, blind = check(rows, used)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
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
