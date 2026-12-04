#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""conn_budget.py — 以太网连接资源与 PUT/GET 预算核对（纯离线）。

为什么值得单做一个：包内 `online_diag.py` 只能回答「**这一条**连接为什么不通」，
但现场更常见的是另一类问题——**单看每一条都该通，一起上就不通**：

  「三个屏 + 两台上位机 + 我拿笔记本一插，谁的数值都不刷新了」
  「上午还好好的，下午加了一台仪表就开始报错」
  「PUT 指令报 3，换了网线换了交换机还是 3」

这类问题的根因是**连接资源是分池计数的，池子满了就是满了**，而官方把每个池子
的数字都写明了：

  | 池 | 数量 |
  |---|---|
  | 编程（STEP 7-Micro/WIN SMART） | **1** |
  | HMI（触摸屏 / 组态软件） | **8** |
  | S7 主动（PUT/GET，调指令的那台） | **8** |
  | S7 被动（PUT/GET，被读的那台） | **8** |
  | 开放式用户通信 主动（TCP / ISO-on-TCP / UDP / **Modbus TCP 客户端**） | **8** |
  | 开放式用户通信 被动（同上，服务端） | **8** |

三条最容易踩的推论：

  1. **同一台远程设备只占一条连接**。对同一个 IP 调 10 条 PUT/GET，只占本地 1 条
     主动 + 远程 1 条被动，10 条指令在那条通道上**顺序执行**。所以「想快就多加几条
     指令」没用，反而把 16 条同时激活的额度用掉了。
  2. **想连第 9 台，只能让它来读你**。主动池 8 个 IP 满了，第 9 台的 PUT/GET 一定
     报错 3——不是网线问题，也不是对方没使能。
  3. **Modbus TCP 和 TCP 自由口抢的是同一个池**。5 台仪表做 Modbus TCP 客户端
     + 3 条 TCP 客户端 = 8 条，正好满；再加一条就报错。

它查这些（N 系列）：
  N0  角色 / 指令类型 / IP 认不出
  N1  编程连接超过 1 个
  N2  HMI 连接超过 8 个
  N3  S7 主动连接超过 8 个不同 IP
  N4  S7 被动连接超过 8 个不同 IP
  N5  开放式用户通信主动超过 8 个（含 Modbus TCP 客户端）
  N6  开放式用户通信被动超过 8 个（含 Modbus TCP 服务端）
  N7  同一远程 IP 占用了多条同类连接（浪费，应合并）
  N8  同时激活的 PUT/GET 指令超过 16 条
  N9  单条 PUT 超过 212 字节 / GET 超过 222 字节
  N10 被动端是 V3.0+ 却没勾「启用 Put/Get 服务」
  N11 远程 IP 非法（0.0.0.0 / 广播 / 组播 / 与本机相同）
  N12 远程 IP 不在同一网段（按 /24 估）
  N13 UDP 被算成了主动连接（官方：UDP 只能算被动，只占被动池）

用法：
  python conn_budget.py demo
  python conn_budget.py map
  python conn_budget.py code            # 列全部 PUT/GET 错误码
  python conn_budget.py code 3          # 只查 3 号
  python conn_budget.py check 连接表.csv --local 192.168.2.100 [--json]

CSV 列（一行一个「通信对端」，表头可用中文别名，顺序随意，缺列即不判）：
  peer / 对端          必填：设备名
  ip / IP              选填：192.168.2.101
  role / 角色          选填：编程 / HMI / S7主动 / S7被动 / OpenIE主动 / OpenIE被动
  kind / 指令          选填：PUT / GET / MBUS_CLIENT / MBUS_SERVER / TCP / ISO / UDP
  cmds / 指令数        选填：这条通道上同时激活的指令条数
  length / 长度        选填：单条读写字节数
  fw / 固件            选填：V2.5 / V3.0
  srv / 启用PutGet     选填：是 / 否（被动端 V3.0+ 必须勾）
  local / 本机IP       选填：本机地址，用于判同网段与「跟自己连」

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。六个池子的数量是官方给的；「PROFINET 另有 1 条连接」
     只在官方论坛口径里出现，本包**不做预算**、只提示。网段判断按 /24 估
      （CSV 里没有掩码），标 `inferred`。实际连接表、交换机 ACL、防火墙、
      对方设备的连接上限，离线都看不到。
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

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只算池子够不够：TABLE 偏移 1 的确切用途官方页排版与错误码描述混在一起，无法确定，不判",
    "「1 个连接用于 CPU 与其它 IO 控制器的 PROFINET 连接」只在论坛口径出现：不做预算，只提示",
    "网段是否相同：CSV 里没有掩码，按 /24 估、标 inferred；单条连接为什么不通归 online_diag.py",
    "实际连接表、ACL、防火墙、对方连接上限离线看不到",
]

# ---- 官方连接资源表（S7-200 SMART 以太网端口）----------------------- #
PG_MAX = 1
HMI_MAX = 8
S7_ACT_MAX = 8
S7_PAS_MAX = 8
OIE_ACT_MAX = 8
OIE_PAS_MAX = 8

# 官方：同一时刻处于激活状态的 PUT/GET 指令仅允许 16 个（错误码 2）
PUTGET_ACTIVE_MAX = 16
# 官方：PUT 最多 212 字节、GET 最多 222 字节
PUT_MAX_BYTES = 212
GET_MAX_BYTES = 222

# 官方：V3.0 及以后固件的被动端必须勾「启用 Put/Get 服务」
FW_PUTGET_SRV = (3, 0)

# 本工具会报出的全部代码（回归测试用它跟文档表对齐，并做覆盖检查）
CHECK_CODES = ("N0", "N1", "N2", "N3", "N4", "N5", "N6",
               "N7", "N8", "N9", "N10", "N11", "N12", "N13")

POOLS = {
    "pg": ("编程连接", PG_MAX),
    "hmi": ("HMI 连接", HMI_MAX),
    "s7_act": ("S7 主动（PUT/GET）", S7_ACT_MAX),
    "s7_pas": ("S7 被动（PUT/GET）", S7_PAS_MAX),
    "oie_act": ("开放式用户通信 主动", OIE_ACT_MAX),
    "oie_pas": ("开放式用户通信 被动", OIE_PAS_MAX),
}

def eff_role(r: dict) -> str | None:
    """这一行**实际**占哪个池子。

    官方原话：「由于 UDP 通讯只能算作被动连接，所以 UDP 连接只有 8 个被动连接。」
    所以 UDP 不占主动池。用户把 UDP 填成「OpenIE主动」时，按被动重新归类——
    否则两个池子同时算错：主动池虚高、被动池虚低。
    """
    if r.get("role") == "oie_act" and r.get("kind") == "udp":
        return "oie_pas"
    return r.get("role")


ROLE_ALIAS = {
    "编程": "pg", "pg": "pg", "编程器": "pg", "micro-win": "pg", "microwin": "pg", "micro/win": "pg", "编程软件": "pg",
    "hmi": "hmi", "屏": "hmi", "触摸屏": "hmi", "面板": "hmi", "上位机": "hmi",
    "组态软件": "hmi", "wincc": "hmi",
    "s7主动": "s7_act", "put/get主动": "s7_act", "主动": "s7_act",
    "s7act": "s7_act", "put主动": "s7_act", "get主动": "s7_act",
    "s7被动": "s7_pas", "put/get被动": "s7_pas", "被动": "s7_pas",
    "s7pas": "s7_pas", "put被动": "s7_pas", "get被动": "s7_pas",
    "openie主动": "oie_act", "oie主动": "oie_act", "开放式主动": "oie_act",
    "tcp客户端": "oie_act", "tcpclient": "oie_act",
    "modbus客户端": "oie_act", "modbustcp客户端": "oie_act",
    "mbus_client": "oie_act",
    "openie被动": "oie_pas", "oie被动": "oie_pas", "开放式被动": "oie_pas",
    "tcp服务端": "oie_pas", "tcpserver": "oie_pas",
    "modbus服务端": "oie_pas", "modbustcp服务端": "oie_pas",
    "mbus_server": "oie_pas",
}

KIND_LABEL = {
    "put": "PUT", "get": "GET",
    "mbus_client": "MBUS_CLIENT", "mbus_server": "MBUS_SERVER",
    "tcp": "TCP", "iso": "ISO-on-TCP", "udp": "UDP",
}

KIND_ALIAS = {
    "put": "put", "get": "get",
    "mbus_client": "mbus_client", "mbusclient": "mbus_client",
    "modbus客户端": "mbus_client",
    "mbus_server": "mbus_server", "mbusserver": "mbus_server",
    "modbus服务端": "mbus_server",
    "tcp": "tcp", "iso": "iso", "iso-on-tcp": "iso", "isoon tcp": "iso",
    "udp": "udp",
}

FIELDS = {
    "peer": ("peer", "对端", "设备", "名称", "设备名"),
    "ip": ("ip", "地址", "ip地址", "对端ip"),
    "role": ("role", "角色", "连接类型", "类型"),
    "kind": ("kind", "指令", "指令类型", "协议"),
    "cmds": ("cmds", "指令数", "条数", "激活数"),
    "length": ("length", "长度", "字节数", "读写长度"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "srv": ("srv", "启用putget", "启用put/get", "启用putget服务", "服务器"),
    "local": ("local", "本机ip", "本机地址", "本地ip"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


# ---------------------------------------------------------------- 归一化
def norm_role(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "").replace("/", "/")
    if s in ROLE_ALIAS:
        return ROLE_ALIAS[s]
    # 含关键片段的兜底
    if "编程" in s or "microwin" in s:
        return "pg"
    if "modbus" in s and ("客户端" in s or "client" in s):
        return "oie_act"
    if "modbus" in s and ("服务端" in s or "server" in s):
        return "oie_pas"
    if "hmi" in s or "屏" in s:
        return "hmi"
    if "主动" in s:
        return "s7_act" if "s7" in s else "oie_act"
    if "被动" in s:
        return "s7_pas" if "s7" in s else "oie_pas"
    return None


def norm_kind(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    return KIND_ALIAS.get(s)


def norm_yes(text: str) -> bool | None:
    s = (text or "").strip().lower().replace(" ", "")
    if s in ("是", "y", "yes", "true", "1", "有", "√", "✓"):
        return True
    if s in ("否", "n", "no", "false", "0", "无", "×", "x"):
        return False
    return None


def parse_ip(text: str) -> ipaddress.IPv4Address | None:
    s = (text or "").strip()
    if not s:
        return None
    try:
        return ipaddress.IPv4Address(s)
    except ValueError:
        return None


def parse_fw(text: str) -> tuple[int, int] | None:
    m = re.search(r"(\d+)\s*[.．]\s*(\d+)", (text or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def parse_int(text: str) -> int | None:
    s = (text or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def ip_problem(ip: ipaddress.IPv4Address | None, local: ipaddress.IPv4Address | None) -> str | None:
    """官方 TABLE 错误码 1 里点名的几种非法 IP。"""
    if ip is None:
        return None
    if ip == ipaddress.IPv4Address("0.0.0.0"):
        return "0.0.0.0（官方：非法 IP）"
    if ip.is_multicast:
        return f"{ip} 是组播地址（官方：非法 IP）"
    if ip.is_unspecified:
        return f"{ip} 是未指定地址（官方：非法 IP）"
    if str(ip).endswith(".255"):
        return f"{ip} 像是广播地址（官方：非法 IP）"
    if local is not None and ip == local:
        return f"{ip} 与本机 IP 相同（官方：非法 IP）"
    return None


def same_slash24(a: ipaddress.IPv4Address, b: ipaddress.IPv4Address) -> bool:
    return str(a).rsplit(".", 1)[0] == str(b).rsplit(".", 1)[0]


# ---------------------------------------------------------------- 读表
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "连接表是空的"
    raw = list(csv.DictReader(text.splitlines()))
    if not raw:
        return [], "连接表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(raw, start=2):
        peer = _pick(row, "peer")
        if not peer:
            continue
        out.append({
            "line": i,
            "peer": peer,
            "ip": parse_ip(_pick(row, "ip")),
            "ip_raw": _pick(row, "ip"),
            "role": norm_role(_pick(row, "role")),
            "role_raw": _pick(row, "role"),
            "kind": norm_kind(_pick(row, "kind")),
            "kind_raw": _pick(row, "kind"),
            "cmds": parse_int(_pick(row, "cmds")),
            "length": parse_int(_pick(row, "length")),
            "fw": parse_fw(_pick(row, "fw")),
            "fw_raw": _pick(row, "fw"),
            "srv": norm_yes(_pick(row, "srv")),
            "local": parse_ip(_pick(row, "local")),
        })
    if not out:
        return [], "连接表里没有一行填了对端名"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], local: ipaddress.IPv4Address | None = None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    # 本机 IP：命令行优先，其次表里某一行填的
    if local is None:
        for r in rows:
            if r["local"] is not None:
                local = r["local"]
                break
    if local is None:
        blind.append("没给本机 IP：同网段判断（N12）与「跟自己连」未判")

    # 每个池子按「不同 IP」计数（同一 IP 只占一条连接，官方明确）
    pool_ips: dict[str, dict[str, list[dict]]] = {k: {} for k in POOLS}
    subnet_issues: dict[str, list[dict]] = {}

    for r in rows:
        subj = f"{r['peer']}（第 {r['line']} 行）"

        # ---- N0 认不出 ----
        if r["role"] is None:
            if r["role_raw"]:
                add("N0", "WARN", subj, f"角色认不出：{r['role_raw']}",
                    "写 编程 / HMI / S7主动 / S7被动 / OpenIE主动 / OpenIE被动。"
                    "角色决定它占哪个池子，认不出就没法做预算")
            else:
                blind.append(f"{subj} 没给角色，资源池占用未计入")
        if r["kind"] is None and r["kind_raw"]:
            add("N0", "WARN", subj, f"指令类型认不出：{r['kind_raw']}",
                "写 PUT / GET / MBUS_CLIENT / MBUS_SERVER / TCP / ISO / UDP")
        if r["ip"] is None and r["ip_raw"]:
            add("N0", "ERROR", subj, f"IP 认不出：{r['ip_raw']}",
                "写点分十进制，如 192.168.2.101")

        # ---- N11 / N12 IP 合法性 ----
        if r["ip"] is not None:
            prob = ip_problem(r["ip"], local)
            if prob:
                add("N11", "ERROR", subj, f"远程 IP 非法：{prob}",
                    "官方 TABLE 错误码 1 里点名了这一类：远程 CPU 的 IP 是非法的"
                    "（0.0.0.0）、是广播/组播地址、与本机相同，都会直接报参数错误")
            elif local is not None and not same_slash24(r["ip"], local):
                prefix = str(r["ip"]).rsplit(".", 1)[0] + ".0/24"
                subnet_issues.setdefault(prefix, []).append(r)

        # ---- N13 UDP 只能算被动（官方原话）----
        if r["kind"] == "udp" and r["role"] == "oie_act":
            add("N13", "WARN", subj, "UDP 被算成了主动连接",
                "官方原话：「由于 UDP 通讯只能算作被动连接，所以 UDP 连接只有 8 个"
                "被动连接」。UDP 不占主动池、只占被动池——填成主动会让两个池子同时"
                "算错：主动池虚高（以为满了）、被动池虚低（以为还有余量）。"
                "本工具已按被动重新计数；UDP 参数层的问题见 ouc_check.py 的 OC9")

        # ---- 池子计数（IP 非法的行不占资源：连都连不上）----
        ip_bad = r["ip"] is not None and ip_problem(r["ip"], local) is not None
        if r["role"] is not None and not ip_bad:
            pool = eff_role(r)
            key = str(r["ip"]) if r["ip"] is not None else f"#{r['line']}"
            pool_ips[pool].setdefault(key, []).append(r)

        # ---- N9 单条长度 ----
        if r["kind"] == "put" and r["length"] is not None and r["length"] > PUT_MAX_BYTES:
            add("N9", "ERROR", subj,
                f"PUT 长度 {r['length']} 字节，超过 {PUT_MAX_BYTES}",
                f"官方：PUT 最多写 {PUT_MAX_BYTES} 字节、GET 最多读 {GET_MAX_BYTES} 字节。"
                "超了会走错误码 1（TABLE 参数非法）。要传更多就拆成两条，"
                "注意拆开之后仍受「同时激活 16 条」的限制")
        if r["kind"] == "get" and r["length"] is not None and r["length"] > GET_MAX_BYTES:
            add("N9", "ERROR", subj,
                f"GET 长度 {r['length']} 字节，超过 {GET_MAX_BYTES}",
                f"官方：GET 最多读 {GET_MAX_BYTES} 字节（PUT 是 {PUT_MAX_BYTES}）。"
                "超了会走错误码 1")
        if r["length"] == 0 and r["kind"] in ("put", "get"):
            add("N12", "ERROR", subj, "通信数据长度填 0",
                "官方错误码 1：GET 数据长度为零或大于 222 字节、PUT 大于 212 字节，"
                "都算 TABLE 参数非法")

        # ---- N10 被动端没勾 Put/Get 服务 ----
        if r["role"] == "s7_pas":
            if r["fw"] is not None and r["fw"] >= FW_PUTGET_SRV:
                if r["srv"] is False:
                    add("N10", "ERROR", subj,
                        f"被动端是 V{r['fw'][0]}.{r['fw'][1]} 固件，但没勾「启用 Put/Get 服务」",
                        "官方：CPU V3.0 及以后的固件版本，做 S7 通信服务器时需要勾选"
                        "「启用 Put/Get 服务」，否则无法建立通信。位置在 "
                        "工具 → 安全 → PLC 安全设置 → 通信设置，勾完要**下载系统块**")
                elif r["srv"] is None:
                    blind.append(f"{subj} 是 V3.0+ 的被动端，但没填是否勾了"
                                 "「启用 Put/Get 服务」（N10 未判）")

    # ---- N12 按网段聚合（一个网段报一条，不逐台刷屏）----
    for prefix, rs in sorted(subnet_issues.items()):
        names = [r["peer"] for r in rs]
        shown = "、".join(names[:4]) + (f" 等 {len(names)} 台" if len(names) > 4 else "")
        add("N12", "WARN", f"网段 {prefix}",
            f"{len(names)} 个对端与本机 {local} 不在同一 /24（{shown}）",
            "官方错误码 1 里有「远程 CPU 的 IP 位于不同的子网」。"
            "表里没给掩码，这里按 /24 估——如果实际掩码更宽（如 /16）则同网段，"
            "需要人工确认。跨网段要靠路由器，而且 PUT/GET 不做路由发现",
            basis="inferred", conf="高度可能")

    # ---- 各池子超限 ----
    checks = [
        ("pg", "N1", "ERROR", "编程连接", PG_MAX,
         "官方：以太网只有 **1 个**连接用于与 STEP 7-Micro/WIN SMART 通信。"
         "两台电脑同时在线，后连的那台会把先连的挤掉，表现是「我这台一直好好的，"
         "同事一插我就掉线」"),
        ("hmi", "N2", "ERROR", "HMI 连接", HMI_MAX,
         "官方：**8 个**连接用于 CPU 与 HMI 之间。触摸屏、组态软件（WinCC / 组态王 / "
         "昆仑通态等）都算在这里。加第 9 块屏时，先撤一块或者改走 Modbus TCP"
         "（走的是开放式用户通信那个池子）"),
        ("s7_act", "N3", "ERROR", "S7 主动连接", S7_ACT_MAX,
         "官方：**8 个** PUT/GET 主动连接，指的是 **8 个不同 IP**。第 9 台远程 CPU 的 "
         "PUT/GET 一定报**错误码 3**（无可以连接资源）。想让第 9 台也通，只能反过来"
         "让它来读你（它占主动、你占被动），或者把数据先汇总到中间一台"),
        ("s7_pas", "N4", "ERROR", "S7 被动连接", S7_PAS_MAX,
         "官方：**8 个** PUT/GET 被动连接，同样按**不同 IP** 计。被 9 台同时读会报"
         "**错误码 5**（与远程 CPU 之间无可用连接）"),
        ("oie_act", "N5", "ERROR", "开放式用户通信 主动", OIE_ACT_MAX,
         "官方：TCP / ISO-on-TCP / UDP / **Modbus TCP 客户端**用的是**同一批** 8 个"
         "主动资源。所以「5 台仪表做 Modbus TCP 客户端 + 3 条 TCP 自由口」正好满，"
         "再加一条就报错"),
        ("oie_pas", "N6", "ERROR", "开放式用户通信 被动", OIE_PAS_MAX,
         "官方：服务端同样只有 **8 个**被动资源，而且**一个服务器连接只对一个客户端**"
         "——8 个连接分别对 8 个客户端，不是「8 条通道复用给任意多个客户端」"),
    ]
    for pool, code, sev, label, limit, action in checks:
        used = len(pool_ips[pool])
        if used > limit:
            names = "、".join(sorted(pool_ips[pool].keys()))
            add(code, sev, f"{label}池",
                f"占用了 {used} 个，上限 {limit}（{names}）",
                action)

    # ---- N7 同一 IP 多条同类连接（浪费）----
    for pool, code in (("s7_act", "N7"), ("s7_pas", "N7"),
                       ("oie_act", "N7"), ("oie_pas", "N7")):
        for key, rs in pool_ips[pool].items():
            if len(rs) > 1:
                names = "、".join(r["peer"] for r in rs)
                add(code, "WARN", f"{POOLS[pool][0]}池 {key}",
                    f"同一个 IP 被写了 {len(rs)} 行（{names}）",
                    "官方：同一时刻对**同一个远程 CPU** 的多个 PUT/GET 调用，"
                    "只占本地 1 个主动资源和远程 1 个被动资源——两者之间只建立"
                    "**一条**连接通道，多个指令在这条通道上**顺序执行**。"
                    "所以同一个 IP 拆成多行不会更快，只会把「同时激活 16 条」"
                    "的额度用掉。要提速应该合并成一条大长度传输")

    # ---- N8 同时激活的指令条数 ----
    act = sum(r["cmds"] or 0 for r in rows
              if r["kind"] in ("put", "get") or r["role"] in ("s7_act", "s7_pas"))
    if act > PUTGET_ACTIVE_MAX:
        add("N8", "ERROR", "PUT/GET 指令总数",
            f"同时激活 {act} 条，超过 {PUTGET_ACTIVE_MAX}",
            "官方 TABLE 错误码 2 的原文：「同一时刻处于激活状态的 PUT/GET 指令过多"
            f"（仅允许 {PUTGET_ACTIVE_MAX} 个）」。注意这条和「8 条连接」是两回事："
            "连接按不同 IP 算，指令按条数算——8 条连接上挂 16 条以上指令就会报 2")

    # ---- 盲区 ----
    if not any(r["cmds"] is not None for r in rows):
        blind.append("没有任何一行填了「指令数」，N8（同时激活 16 条）未判")
    if not any(r["fw"] is not None for r in rows):
        blind.append("没有固件版本，N10（V3.0+ 被动端要勾 Put/Get 服务）未判")
    blind.append("「PROFINET 另有 1 条连接」只在官方论坛口径里出现，本包不做预算、只提示")
    blind.append("实际连接表、交换机 ACL、防火墙、对方设备的连接上限，离线看不到")

    return findings, blind


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], rows: list[dict], blind: list[str],
           local: ipaddress.IPv4Address | None = None) -> str:
    lines = ["以太网连接资源预算（离线）", "=" * 44,
             f"{len(rows)} 个通信对端；发现 {len(findings)} 条"
             + (f"；本机 {local}" if local else "")]
    if rows:
        head = [("对端", 14, False), ("IP", 16, False), ("角色", 20, False),
                ("指令", 12, False), ("条数", 5, True), ("长度", 6, True)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            role = POOLS[eff_role(r)][0] if eff_role(r) else "—"
            cells = [(r["peer"], 14, False),
                     (str(r["ip"]) if r["ip"] else (r["ip_raw"] or "—"), 16, False),
                     (role, 20, False),
                     (KIND_LABEL.get(r["kind"] or "", r["kind_raw"] or "—"), 12, False),
                     (str(r["cmds"]) if r["cmds"] is not None else "—", 5, True),
                     (str(r["length"]) if r["length"] is not None else "—", 6, True)]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))

        # 池子用量表
        used: dict[str, set[str]] = {k: set() for k in POOLS}
        for r in rows:
            if eff_role(r):
                used[eff_role(r)].add(str(r["ip"]) if r["ip"] else f"#{r['line']}")
        lines += ["", "资源池用量（按不同 IP 计）", ""]
        lines.append("  " + _pad("池", 24) + _pad("已用", 6) + _pad("上限", 6) + "余量")
        for k, (label, limit) in POOLS.items():
            n = len(used[k])
            lines.append("  " + _pad(label, 24) + _pad(str(n), 6)
                         + _pad(str(limit), 6)
                         + (f"{limit - n}" if n <= limit else f"超 {n - limit}"))
    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 以太网连接资源）：",
              f"  · 编程 {PG_MAX} ／ HMI {HMI_MAX} ／ S7 主动 {S7_ACT_MAX} ／ "
              f"S7 被动 {S7_PAS_MAX}",
              f"  · 开放式用户通信（TCP / ISO-on-TCP / UDP / Modbus TCP）"
              f"主动 {OIE_ACT_MAX} ／ 被动 {OIE_PAS_MAX}",
              "  · 主动/被动**都按不同 IP 计**：同一台远程设备只占一条连接，"
              "多条指令在通道上顺序执行",
              f"  · 同时激活的 PUT/GET 指令上限 {PUTGET_ACTIVE_MAX} 条（错误码 2）",
              f"  · PUT 最多 {PUT_MAX_BYTES} 字节、GET 最多 {GET_MAX_BYTES} 字节",
              "  · V3.0+ 的被动端必须勾「启用 Put/Get 服务」，否则无法建立通信",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 以太网连接资源 —— 官方表速查", "=" * 50,
             "", "一、六个池子（各自独立计数，不互相借用）", ""]
    lines.append("  " + _pad("池", 26) + _pad("数量", 6) + "谁占")
    rows = [
        ("编程（PG）", PG_MAX, "STEP 7-Micro/WIN SMART"),
        ("HMI", HMI_MAX, "触摸屏 / 组态软件（WinCC、组态王、昆仑通态…）"),
        ("S7 主动（PUT/GET）", S7_ACT_MAX, "调 PUT/GET 指令的那台"),
        ("S7 被动（PUT/GET）", S7_PAS_MAX, "被读的那台"),
        ("开放式主动", OIE_ACT_MAX, "TCP / ISO-on-TCP / UDP / Modbus TCP **客户端**"),
        ("开放式被动", OIE_PAS_MAX, "同上，**服务端**"),
    ]
    for label, n, who in rows:
        lines.append("  " + _pad(label, 26) + _pad(str(n), 6) + who)
    lines += ["",
              "  · **主动/被动都按「不同 IP」计**，不是按指令条数",
              "  · 同一台远程设备只占一条连接，多条指令在那条通道上**顺序执行**",
              "  · 连接一旦建立会保持，直到对方断电或物理断开",
              "",
              "二、PUT/GET 的四个数字", "",
              f"  · PUT 最多写 **{PUT_MAX_BYTES} 字节**、GET 最多读 **{GET_MAX_BYTES} 字节**",
              f"  · 同时激活的 PUT/GET 指令上限 **{PUTGET_ACTIVE_MAX} 条**（错误码 2）",
              f"  · 主动连接 **{S7_ACT_MAX} 个不同 IP**、被动 **{S7_PAS_MAX} 个不同 IP**",
              "  · TABLE 参数表共 **16 字节**：偏移 0 是状态字节（D 完成 / A 激活 / "
              "E 错误 + 错误代码），偏移 2~5 是远程 IP",
              "",
              "三、PUT/GET 错误码（现场最有用的一张表）", ""]
    for code, desc in PUTGET_CODES:
        lines.append(f"  {code}　{desc}")
    lines += ["",
              "四、七条最容易错的", "",
              "  · **「8 条连接」和「16 条指令」是两回事**：连接按不同 IP 算，"
              "指令按条数算",
              "  · 同一个 IP 拆成 10 行 PUT/GET，只占 1 条连接，**不会更快**",
              "  · 想连第 9 台，只能**让它来读你**（它占主动、你占被动），"
              "或把数据汇总到中间一台",
              "  · **Modbus TCP 与 TCP 自由口抢同一个池**——5 台仪表 + 3 条 TCP 就满了",
              "  · 一个服务器连接**只对一个客户端**，8 个连接 = 8 个客户端，不能复用",
              "  · 编程连接只有 **1 个**：两台电脑同时在线会互相挤掉",
              "  · V3.0+ 的被动端要勾「启用 Put/Get 服务」（工具 → 安全 → "
              "PLC 安全设置 → 通信设置），勾完**要下载系统块**",
              "",
              "五、报错先看哪一条", "",
              "  报 1 → 先看 TABLE（区域是不是 I/Q/M/V、长度是不是超了、IP 合不合法）",
              "  报 2 → 指令条数超 16，减少同时激活的条数",
              "  报 3 → 主动连接用完了（8 个不同 IP），**不是网线问题**",
              "  报 5 → 对方被动连接用完了（8 个不同 IP），或对方断电/断线",
              ]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    lines = [x.replace("**", "") for x in lines]
    return "\n".join(lines)


PUTGET_CODES = [
    ("0", "通信无错误"),
    ("1", "TABLE 参数非法：本地/远程区域不是 I、Q、M、V；本地数据区不够长；"
          "GET 长度 0 或 >222、PUT >212；远程 IP 非法（0.0.0.0 / 广播 / 组播 / "
          "与本机相同 / 不同子网）"),
    ("2", "同一时刻处于激活状态的 PUT/GET 指令过多（**仅允许 16 个**）"),
    ("3", "无可以连接资源，当前所有连接都在处理未完成的数据请求"
          "（**主动连接资源 8 个**）"),
    ("4", "从远程 CPU 返回的错误：请求或发送的数据过多；STOP 模式下不允许对 Q 写入；"
          "存储区处于写保护状态"),
    ("5", "与远程 CPU 之间无可用连接：**远程 CPU 无可用的被动连接资源（8 个）**；"
          "或与远程 CPU 之间的连接丢失（对方断电 / 物理断开）"),
]


def render_code(arg: str | None) -> str:
    lines = ["PUT/GET 错误码（TABLE 偏移 0 的低位）", "=" * 44, ""]
    if arg is None:
        for code, desc in PUTGET_CODES:
            lines.append(f"  {code}　{desc}")
        lines += ["", "查单条：python conn_budget.py code 3"]
        return "\n".join(lines)
    s = (arg or "").strip()
    hit = [x for x in PUTGET_CODES if x[0] == s]
    if not hit:
        return "\n".join(lines + [f"没有 {s} 号错误码（官方表里只有 0~5）"])
    code, desc = hit[0]
    lines += [f"  {code}　{desc}", "", "怎么查："]
    hint = {
        "0": ["通信正常，不用查。"],
        "1": ["**先看 TABLE 本身，别查网线**：",
              "  · 本地/远程区域是不是 I、Q、M、V 之一（DB、T、C 不行）",
              "  · 本地数据区够不够长（长度 > 本地剩余空间也算非法）",
              f"  · 长度是不是 0、GET 是不是 > {GET_MAX_BYTES}、PUT 是不是 > {PUT_MAX_BYTES}",
              "  · 远程 IP 是不是 0.0.0.0 / 广播 / 组播 / 与本机相同 / 不同子网",
              "  这一条全是「参数写错了」，和通信链路无关。"],
        "2": [f"同时激活的指令超过 {PUTGET_ACTIVE_MAX} 条。",
              "  注意这不是「连接数」——连接按不同 IP 算（8 个），",
              "  指令按条数算（16 条）。8 条连接上挂 17 条指令就报 2。",
              "  做法：错开触发、或把同一台的多个请求合并成一条大长度传输。"],
        "3": [f"主动连接资源用完了（{S7_ACT_MAX} 个不同 IP）。",
              "  **不是网线问题，也不是对方没使能**——是本地这台已经连了 8 个不同 IP。",
              "  做法：① 让第 9 台反过来读你（它占主动、你占被动）；",
              "        ② 把数据先汇总到中间一台；③ 撤掉不用的连接（连接会保持到对方断电）。"],
        "4": ["对方 CPU 明确拒绝了这次请求，原因在对方那边：",
              "  · 请求的数据过多 → 减小长度",
              "  · 对方在 STOP 模式下不允许写 Q → 先把对方切到 RUN",
              "  · 对方存储区写保护 → 检查对方的保持区/写保护设置"],
        "5": [f"对方（远程 CPU）的被动连接资源用完了（{S7_PAS_MAX} 个不同 IP），",
              "  或者连接已经丢了（对方断电 / 物理断开）。",
              "  先 ping 一下确认通不通；通了就是对方被 8 台读满了，",
              "  做法同报 3：减少读它的设备数，或改成它来读你。"],
    }.get(code, [])
    lines += [f"  {h}" for h in hint]
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """对端,IP,角色,指令,指令数,长度,固件,启用PutGet,本机IP
编程笔记本,192.168.2.10,编程,,,,,
1号触摸屏,192.168.2.21,HMI,,,,,
2号触摸屏,192.168.2.22,HMI,,,,,
3号触摸屏,192.168.2.23,HMI,,,,,
组态王上位机,192.168.2.30,HMI,,,,,
1号变频器,192.168.2.41,ModbusTCP客户端,MBUS_CLIENT,1,,,
2号变频器,192.168.2.42,ModbusTCP客户端,MBUS_CLIENT,1,,,
3号变频器,192.168.2.43,ModbusTCP客户端,MBUS_CLIENT,1,,,
4号变频器,192.168.2.44,ModbusTCP客户端,MBUS_CLIENT,1,,,
5号变频器,192.168.2.45,ModbusTCP客户端,MBUS_CLIENT,1,,,
6号变频器,192.168.2.46,ModbusTCP客户端,MBUS_CLIENT,1,,,
7号变频器,192.168.2.47,ModbusTCP客户端,MBUS_CLIENT,1,,,
视觉相机,192.168.2.50,TCP客户端,TCP,1,,,
扫码枪,192.168.2.51,TCP客户端,TCP,1,,,
A线PLC,192.168.2.101,S7主动,PUT,2,300,V2.5,,
B线PLC,192.168.2.102,S7主动,GET,3,200,V3.0,,
B线PLC,192.168.2.102,S7主动,GET,1,100,V3.0,,
C线PLC,192.168.2.103,S7被动,GET,1,,V3.0,否,192.168.2.100
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="以太网连接资源与 PUT/GET 预算核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例连接表 CSV")
    sub.add_parser("map", help="打印官方资源表与错误码速查")
    c = sub.add_parser("code", help="查 PUT/GET 错误码")
    c.add_argument("n", nargs="?", help="错误码，如 3")

    p = sub.add_parser("check", help="核对连接资源预算")
    p.add_argument("table", help="连接表 CSV")
    p.add_argument("--local", help="本机 IP，如 192.168.2.100")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "code":
        print(render_code(args.n))
        return 0

    local = parse_ip(args.local) if args.local else None
    if args.local and local is None:
        print(f"本机 IP 认不出：{args.local}", file=sys.stderr)
        return 3
    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows, local)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind,
                          "local": str(local) if local else None, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, rows, blind, local))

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
