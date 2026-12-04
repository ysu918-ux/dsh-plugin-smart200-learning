#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""putget_check.py — S7 通信 GET/PUT 的 TABLE 参数与资源核对（纯离线）。

为什么值得单做一个：包内 `conn_budget.py` 会告诉你「PUT 最多 212 字节、GET 最多
222 字节、同时激活 16 条、报 3 是本地主动池满而报 5 是对方被动池满」——它算的是
**资源池**。但现场关于 GET/PUT 的问题，绝大多数不在池子上：

  「PUT 报错误代码 1，到底是哪个参数错了」
  「明明只填了 5 个操作，为什么说连接资源不够」
  「同一个远程 CPU 我写了 3 条 PUT，是不是占 3 条连接」
  「PUT 的 Done 位在哪，指令上怎么只有 TABLE 一个管脚」
  「向导点了『建议』自动分配了存储区，跑起来数据就乱了」
  「V3.0 的 CPU 做被动端，对方怎么都读不上来」

这些全是**单条操作的 TABLE 对不对**，跟池子没关系。

**本版最要紧的一条对照：GET/PUT 与 OUC 的指令形态根本不同。**

  | | GET / PUT（S7 通信） | TCP_CONNECT 等（OUC） |
  |---|---|---|
  | 管脚 | **只有一个 `TABLE`** | `EN` / `Req` / `ConnID` / … 一堆 |
  | 状态在哪 | **TABLE 的字节 0** | `Status` 输出管脚 |
  | 错误码在哪 | **TABLE 的字节 0 低四位** | `Status` 管脚 |
  | 每条操作占一块存储 | **是，每条 17 字节** | **不是**，整个库只有一份 50 字节 |

最后一行是最容易搬错的：`ouc_check.py` 里专门写了「多行填同一个库区是**正常的**，
不能按两两重叠判」；而 GET/PUT **正好相反**——每条操作有自己的 TABLE，
**必须按两两重叠判**。两处语义相反，各自都写了注释。

官方硬数据（本轮逐页核实：PUT/GET 指令页 2026-04-10、PUT/GET 向导页 2026-04-10）：

  | 项 | 官方值 |
  |---|---|
  | 版本门槛 | 固件 **V2.0** 及以上（V1.0 需先升级固件） |
  | 向导操作数 | 最多组态 **16 项独立 PUT/GET 操作** |
  | 单次数据量 | **PUT ≤ 212 字节**、**GET ≤ 222 字节** |
  | 同时激活 | **仅允许 16 个** |
  | 主动资源 | **8 个**（按不同 IP 计） |
  | 被动资源 | **8 个**（按不同 IP 计） |
  | 同 IP 多条 | **只占一条连接，顺序执行** |
  | 允许的数据区 | **I、Q、M、V**（本地与远程都是这四种） |
  | 被动端（V3.0+） | **必须勾选「启用 Put/Get 服务」**，否则无法建立通信 |
  | TABLE 预留字节 | **必须设置为 0** |

它查这些（PG 系列）：

  PG0   操作类型 / 区域 / 长度 / IP 认不出
  PG1   数据长度越界（PUT > 212、GET > 222）或为零
  PG2   本地或远程数据区不在 I / Q / M / V 之内，或本地区不足以提供该长度
  PG3   远程 IP 非法（0.0.0.0 / 广播 / 组播 / 与本机相同 / 不同子网）
  PG4   同一远程 IP 出现多行（**不是错**，只是提示只占一条连接）
  PG5   不同远程 IP 超过 8 个（第 9 个会报错误代码 3）
  PG6   同时激活的操作超过 16 个（错误代码 2）
  PG7   固件 V3.0+ 做被动端却没勾「启用 Put/Get 服务」
  PG8   固件低于 V2.0，根本没有 GET/PUT
  PG9   两条操作的 TABLE 存储区重叠
  PG10  TABLE 存储区与表内某条操作声明的通信区域重叠

用法：
  python putget_check.py demo
  python putget_check.py map
  python putget_check.py codes              # 错误码 0~5 与错误码 1 的八条子原因
  python putget_check.py codes 1
  python putget_check.py check 操作表.csv [--local 192.168.2.100] [--v-size 8192]
                                          [--used "VB0-200"] [--passive-putget no]
                                          [--json]

CSV 列（**一行一条 PUT/GET 操作**，表头可用中文别名，顺序随意）：
  op / 操作类型         必填：PUT / GET
  name / 操作名          可选：向导里给这条操作起的名字
  rem_ip / 远程IP        必填：远程 CPU 的 IP
  rem_area / 远程区域    I / Q / M / V
  rem_off / 远程起始     起始字节偏移
  loc_area / 本地区域    I / Q / M / V
  loc_off / 本地起始     起始字节偏移
  len / 数据长度         字节数
  table_vb / TABLE地址   这条操作的 TABLE 起始地址，如 VB2000（每条占 17 字节）
  active_now / 同时激活  是 / 否（是否与其他操作同时激活）
  fw / 固件              如 V2.8、V3.0

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只核对操作表与 TABLE 参数，不读工程、不连设备、不发一帧数据**。
`PUT/GET` 指令本身在梯形图里只有 `TABLE` 一个管脚，**没有 `EN` / `Done` / `Error`
这些管脚**——状态位 `D`（完成）、`A`（激活）、`E`（错误）与错误代码**全在
TABLE 的字节 0 里**，所以「指令上的 Done 位」这个问法本身就是把 OUC 的印象搬过来了。
**TABLE 的字节偏移 0~16 是按官方表 2 的行数推的**（官方表 2 的 HTML 抓取后
行列被压平，字段名与字节数确定、偏移量的对应关系属本包推断，标 `inferred`）。
**子网判断按 /24 估算**（掩码未给）。**远程 CPU 的存储区上限看不到**，所以
「远程区够不够」只判区名不判长度——那属于错误代码 4「请求或发送的数据过多」。
**表里看不到程序里是否真的调用了这条操作**，只判表本身。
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
PUT_MAX = 212                 # 官方：PUT 指令可向远程设备写入最多 212 个字节
GET_MAX = 222                 # 官方：GET 指令可从远程设备读取最多 222 个字节
OP_MAX = 16                   # 官方：该向导最多允许组态 16 项独立 PUT/GET 操作
ACTIVE_MAX = 16               # 官方：同一时刻处于激活状态的 PUT/GET 指令仅允许 16 个
IP_MAX = 8                    # 官方：同一时刻最多能对 8 个不同 IP 地址的远程 CPU 调用
TABLE_BYTES = 17              # 官方表 2：偏移 0~16，共 17 字节
FW_MIN = (2, 0)               # 官方：固件版本 V2.0 及以上版本的 CPU 可实现 PUT/GET
FW_PASSIVE_SVC = (3, 0)       # 官方：V3.0 及以后做服务器需勾选「启用Put/Get服务」

OP_PUT = "put"
OP_GET = "get"
OP_TEXT = {OP_PUT: "PUT", OP_GET: "GET"}
OP_ALIAS = {
    "put": OP_PUT, "写": OP_PUT, "写入": OP_PUT, "发送": OP_PUT,
    "get": OP_GET, "读": OP_GET, "读取": OP_GET, "接收": OP_GET,
}

AREAS = ("I", "Q", "M", "V")   # 官方：允许的数据区域包括 I、Q、M、V

CHECK_CODES = ("PG0", "PG1", "PG2", "PG3", "PG4",
               "PG5", "PG6", "PG7", "PG8", "PG9", "PG10")

# ---------------------------------------------------------------- 官方表 2
# 字段名与字节数来自官方表 2；偏移量按该表的行数推（inferred）。
TABLE_LAYOUT = [
    (0, 1, "状态字节：bit7 D（通信完成）/ bit6 A（已激活）/ bit5 E（发生错误）"
           "/ bit4 固定 0 / bit3~0 错误代码"),
    (1, 4, "远程 CPU 的 IP 地址"),
    (5, 2, "预留（必须设置为 0）"),
    (7, 4, "指向远程 CPU 通信数据区域的地址指针（允许 I、Q、M、V）"),
    (11, 2, "通信数据长度（PUT ≤ 212、GET ≤ 222）"),
    (13, 4, "指向本地 CPU 通信数据区域的地址指针（允许 I、Q、M、V）"),
]

STATUS_BITS = [
    ("D", 7, "通信完成标志位，通信已经成功完成或者通信发生错误"),
    ("A", 6, "通信已经激活标志位"),
    ("E", 5, "通信发生错误，错误原因需要查询错误代码"),
    ("0", 4, "固定为 0"),
    ("错误代码", "3~0", "见表 3，0~5 有含义，6~9 预留"),
]

# ---------------------------------------------------------------- 官方表 3
ERROR_CODES = {
    0: ("通信无错误", []),
    1: ("PUT/GET TABLE 参数表中存在非法参数", [
        "本地 CPU 通信区域不包括 I、Q、M 或 V",
        "本地 CPU 不足以提供请求的数据长度",
        "对于 GET 指令数据长度为零或大于 222 字节；对于 PUT 指令数据长度大于 212 字节",
        "远程 CPU 通信区域不包括 I、Q、M 或 V",
        "远程 CPU 的 IP 地址是非法的 (0.0.0.0)",
        "远程 CPU 的 IP 地址为广播地址或组播地址",
        "远程 CPU 的 IP 地址与本地 CPU 的 IP 地址相同",
        "远程 CPU 的 IP 地址位于不同的子网",
    ]),
    2: ("同一时刻处于激活状态的 PUT/GET 指令过多（仅允许 16 个）", []),
    3: ("无可以连接资源，当前所有的连接都在处理未完成的数据请求"
        "（S7-200 SMART CPU 主动连接资源数为 8 个）", []),
    4: ("从远程 CPU 返回的错误", [
        "请求或发送的数据过多",
        "STOP 模式下不允许对 Q 存储器执行写入操作",
        "存储区处于写保护状态",
    ]),
    5: ("与远程 CPU 之间无可用连接", [
        "远程 CPU 无可用的被动连接资源（S7-200 SMART CPU 被动连接资源数为 8 个）",
        "与远程 CPU 之间的连接丢失（远程 CPU 断电或者物理断开）",
    ]),
}
ERR_RESERVED_FROM = 6         # 官方：6-9 预留

COL_ALIAS = {
    "op": ("op", "operation", "操作", "操作类型", "指令", "类型"),
    "name": ("name", "操作名", "名称", "步骤名称", "注释"),
    "rem_ip": ("rem_ip", "remip", "远程ip", "远程cpu的ip", "对端ip", "ip", "ip地址"),
    "rem_area": ("rem_area", "remarea", "远程区域", "远程区", "远程通信区域"),
    "rem_off": ("rem_off", "remoff", "远程起始", "远程地址", "远程偏移"),
    "loc_area": ("loc_area", "locarea", "本地区域", "本地区", "本地通信区域"),
    "loc_off": ("loc_off", "locoff", "本地起始", "本地地址", "本地偏移"),
    "len": ("len", "length", "数据长度", "通信数据长度", "字节数", "长度"),
    "table_vb": ("table_vb", "tablevb", "table地址", "table", "表地址",
                 "table起始", "table存储区"),
    "active_now": ("active_now", "activenow", "同时激活", "是否激活", "激活"),
    "fw": ("fw", "固件", "固件版本", "cpu固件"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    """认 100 / 100.0 / #100 / 长度=100。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    for pre in ("LEN=", "LENGTH=", "长度=", "#"):
        if s.startswith(pre):
            s = s[len(pre):]
            break
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_op(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    return OP_ALIAS.get(s)


def parse_area(v) -> str | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    s = s.rstrip("区")
    if s in AREAS:
        return s
    # 认 VB / VW / VD / IB 这种带宽度的写法，只取区名
    m = re.fullmatch(r"([IQMV])[BWD]?", s)
    if m:
        return m.group(1)
    return None


def parse_off(v) -> int | None:
    """起始偏移：认 100 / VB100 / VW100 / V100 / &VB100。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    s = s.lstrip("&")
    m = re.fullmatch(r"[IQMVT]?[BWD]?(\d+)", s)
    if m:
        return int(m.group(1))
    return parse_int(s)


def parse_ip(v) -> ipaddress.IPv4Address | None:
    s = _s(v)
    if not s:
        return None
    try:
        return ipaddress.IPv4Address(s)
    except ValueError:
        return None


def parse_vb(v) -> int | None:
    """TABLE 起始地址：认 VB2000 / VW2000 / V2000 / 2000。"""
    s = _s(v).upper().replace(" ", "").lstrip("&")
    if not s:
        return None
    m = re.fullmatch(r"V[BWD]?(\d+)", s)
    if m:
        return int(m.group(1))
    return parse_int(s)


def parse_bool(v) -> bool | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "true", "1", "√", "有", "开", "t"):
        return True
    if s in ("否", "n", "no", "false", "0", "×", "无", "关", "-", "f"):
        return False
    return None


def parse_fw(v) -> tuple[int, int] | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"V?(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def parse_used(text: str) -> list[tuple[int, int]]:
    """--used "VB0-200,VB1000-1100" → [(0,200),(1000,1100)]。"""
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
    if "op" not in mapping.values():
        return [], ("表头里至少要有「操作类型」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "op": parse_op(g.get("op")),
            "op_raw": _s(g.get("op")),
            "name": _s(g.get("name")),
            "rem_ip": parse_ip(g.get("rem_ip")),
            "rem_ip_raw": _s(g.get("rem_ip")),
            "rem_area": parse_area(g.get("rem_area")),
            "rem_area_raw": _s(g.get("rem_area")),
            "rem_off": parse_off(g.get("rem_off")),
            "loc_area": parse_area(g.get("loc_area")),
            "loc_area_raw": _s(g.get("loc_area")),
            "loc_off": parse_off(g.get("loc_off")),
            "len": parse_int(g.get("len")),
            "len_raw": _s(g.get("len")),
            "table_vb": parse_vb(g.get("table_vb")),
            "table_raw": _s(g.get("table_vb")),
            "active_now": parse_bool(g.get("active_now")),
            "active_raw": _s(g.get("active_now")),
            "fw": parse_fw(g.get("fw")),
            "fw_raw": _s(g.get("fw")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["name"]:
        return r["name"]
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def _ip_problem(ip, local) -> str:
    """远程 IP 的问题，对应官方错误代码 1 的第 5~8 条子原因。"""
    if ip is None:
        return ""
    if ip.is_unspecified:
        return ("0.0.0.0 是非法地址——官方错误代码 1 第 5 条就是"
                "「远程 CPU 的 IP 地址是非法的 (0.0.0.0)」")
    if ip.is_multicast:
        return (f"{ip} 是组播地址（224.0.0.0/4）——官方错误代码 1 第 6 条："
                "「远程 CPU 的 IP 地址为广播地址或组播地址」。PUT/GET 是点对点，"
                "组播地址收不到任何应答")
    if ip == ipaddress.IPv4Address("255.255.255.255"):
        return ("255.255.255.255 是受限广播地址——官方错误代码 1 第 6 条："
                "「远程 CPU 的 IP 地址为广播地址或组播地址」")
    if local is not None and ip == local:
        return (f"{ip} 与本机 IP 相同——官方错误代码 1 第 7 条："
                "「远程 CPU 的 IP 地址与本地 CPU 的 IP 地址相同」。"
                "自己读自己要走本地存储区，不用 PUT/GET")
    if local is not None:
        # 掩码未给，按 /24 估（与 conn_budget.py 同一口径，标 inferred）
        if str(ip).rsplit(".", 1)[0] != str(local).rsplit(".", 1)[0]:
            return (f"{ip} 与本机 {local} 不在同一网段（按 /24 估，掩码未给）——"
                    "官方错误代码 1 第 8 条：「远程 CPU 的 IP 地址位于不同的子网」。"
                    "PUT/GET 走二层直连，跨网段要先确认有路由且不是经 NAT")
        if ip.packed[-1] == 255:
            return (f"{ip} 按 /24 估是网段的定向广播地址——官方错误代码 1 第 6 条："
                    "「远程 CPU 的 IP 地址为广播地址或组播地址」。"
                    "（按 /24 推的，掩码不是 255.255.255.0 时这条不成立）")
    return ""


def check(rows: list[dict], local=None,
          used: list[tuple[int, int]] | None = None,
          v_size: int | None = None,
          passive_putget: bool | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []

    # ---- PG0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["op"] is None:
            _add(findings, "PG0", "ERROR", w,
                 f"操作类型「{r['op_raw']}」认不出——只写 PUT 或 GET"
                 "（PUT 是本地写到远程，GET 是从远程读到本地）")
        if r["rem_area"] is None:
            _add(findings, "PG0", "ERROR", w,
                 f"远程区域「{r['rem_area_raw']}」认不出——只允许 I、Q、M、V")
        if r["loc_area"] is None:
            _add(findings, "PG0", "ERROR", w,
                 f"本地区域「{r['loc_area_raw']}」认不出——只允许 I、Q、M、V")
        if r["len"] is None:
            _add(findings, "PG0", "ERROR", w,
                 f"数据长度「{r['len_raw']}」认不出——写字节数，"
                 f"PUT ≤ {PUT_MAX}、GET ≤ {GET_MAX}")
        if r["rem_ip"] is None and r["rem_ip_raw"]:
            _add(findings, "PG0", "ERROR", w,
                 f"远程 IP「{r['rem_ip_raw']}」不是合法的 IPv4 地址")

    # ---- PG1：数据长度 -------------------------------------------------- #
    for r in rows:
        if r["op"] is None or r["len"] is None:
            continue
        w = _label(r)
        lim = PUT_MAX if r["op"] == OP_PUT else GET_MAX
        if r["len"] > lim:
            _add(findings, "PG1", "ERROR", w,
                 f"{OP_TEXT[r['op']]} 长度 {r['len']} 字节超过官方上限 {lim}——"
                 "官方错误代码 1 第 3 条点名的就是这个；"
                 f"拆成 {r['len'] // lim + 1} 条以上，或改用 OUC 的 TCP 收发"
                 f"（那边单次 {1024} 字节）")
        elif r["len"] < 0:
            _add(findings, "PG1", "ERROR", w, f"数据长度 {r['len']} 是负数")
        elif r["len"] == 0:
            if r["op"] == OP_GET:
                _add(findings, "PG1", "ERROR", w,
                     "GET 长度为零——官方错误代码 1 第 3 条原文："
                     "「对于 GET 指令数据长度为零或大于 222 字节」")
            else:
                _add(findings, "PG1", "WARN", w,
                     "PUT 长度为零——官方只对 GET 明写「零非法」，PUT 这一句没写；"
                     "但零字节的 PUT 没有意义，按无意义处理（inferred）")

    # ---- PG2：数据区 ---------------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["rem_area"] is None or r["loc_area"] is None:
            continue
        # 区名已由 PG0 拦过，这里判长度与越界
        if r["loc_off"] is None:
            _add(findings, "PG2", "ERROR", w,
                 "本地起始地址认不出——写 VB100 / IB0 / QB0 / MB0 这种形式")
            continue
        if r["rem_off"] is None:
            _add(findings, "PG2", "ERROR", w,
                 "远程起始地址认不出——写 VB0 / IB0 / QB0 / MB0 这种形式")
            continue
        if r["len"] is None or r["len"] <= 0:
            continue
        # 本地区够不够：官方错误代码 1 第 2 条「本地CPU不足以提供请求的数据长度」
        if r["loc_area"] == "V" and v_size is not None:
            # V 区 v_size 字节 = VB0 ~ VB(v_size-1)，所以终点算最后一个字节
            end = r["loc_off"] + r["len"] - 1
            if end >= v_size:
                _add(findings, "PG2", "ERROR", w,
                     f"本地 V 区只有 {v_size} 字节（VB0~VB{v_size - 1}），"
                     f"但这条操作要读到 V{r['loc_off']} 起 {r['len']} 字节"
                     f"（终点 VB{end}）——官方错误代码 1 第 2 条："
                     "「本地CPU不足以提供请求的数据长度」")
        elif r["loc_area"] != "V" and r["loc_area"] in ("I", "Q") and v_size is None:
            blind.append(f"「{w}」的本地区是 {r['loc_area']} 区，"
                         "表里没给该区上限，判不了长度够不够")

    # ---- PG3：远程 IP --------------------------------------------------- #
    for r in rows:
        if r["rem_ip"] is None:
            continue
        msg = _ip_problem(r["rem_ip"], local)
        if msg:
            _add(findings, "PG3", "ERROR", _label(r), msg)

    # ---- PG4：同一远程 IP 多行（不是错） -------------------------------- #
    by_ip: dict[str, list[dict]] = {}
    for r in rows:
        if r["rem_ip"] is None:
            continue
        by_ip.setdefault(str(r["rem_ip"]), []).append(r)
    for ip, group in by_ip.items():
        if len(group) > 1:
            names = "、".join(_label(x) for x in group)
            _add(findings, "PG4", "INFO", ip,
                 f"{len(group)} 条操作指向同一个远程 IP（{names}）——"
                 "官方原话：「同一时刻对同一个远程 CPU 的多个 PUT/GET 指令的调用，"
                 "只会占用本地 CPU 的一个主动连接资源和远程 CPU 的一个被动连接资源。"
                 "同一时刻触发的多个 PUT/GET 指令将会在这条连接通道上顺序执行。」"
                 "所以这不是错，但也**不会更快**——想提速只能换 IP 或减数据量")

    # ---- PG5：不同 IP 超过 8 个 ----------------------------------------- #
    if len(by_ip) > IP_MAX:
        _add(findings, "PG5", "ERROR", f"{len(by_ip)} 个不同 IP",
             f"指向 {len(by_ip)} 个不同远程 IP，超过主动连接资源 {IP_MAX} 个——"
             f"官方原话：「第 9 个远程 CPU 的 PUT/GET 指令调用将报错，无可用连接资源」，"
             "报的是错误代码 3。要么把数据汇总到中间一台，要么让多出来的那几台"
             "反过来读你（它们占主动、你占被动，被动池还有 8 个）")

    # ---- PG6：同时激活超过 16 个 ---------------------------------------- #
    active = [r for r in rows if r["active_now"] is True]
    if len(active) > ACTIVE_MAX:
        _add(findings, "PG6", "ERROR", f"{len(active)} 条同时激活",
             f"同时激活 {len(active)} 条，超过官方上限 {ACTIVE_MAX}——"
             "官方错误代码 2：「同一时刻处于激活状态的 PUT/GET 指令过多（仅允许 16 个）」。"
             "注意这与「8 个不同 IP」是**两把不同的尺**：8 是连接数、16 是同时激活的指令数，"
             "同一个 IP 上挂 20 条也算超 16")

    # ---- PG7：V3.0+ 被动端要勾「启用 Put/Get 服务」 --------------------- #
    fws = [r["fw"] for r in rows if r["fw"] is not None]
    if fws:
        max_fw = max(fws)
        if max_fw >= FW_PASSIVE_SVC:
            if passive_putget is False:
                _add(findings, "PG7", "ERROR", f"固件 V{max_fw[0]}.{max_fw[1]}",
                     "本机固件 V3.0 及以上且要做被动端，但没勾「启用 Put/Get 服务」——"
                     "官方原话：「对于 CPU V3.0 及以后的固件版本，需要勾选"
                     "『启用Put/Get服务』，否则，无法建立通信」。"
                     "这一勾在系统块里，不在程序里，所以查程序永远查不出来")
            elif passive_putget is None:
                blind.append("固件到了 V3.0 及以上，但没说明被动端有没有勾"
                             "「启用 Put/Get 服务」——V3.0+ 不勾就完全连不上（PG7）")
    elif not any(r["fw"] is not None for r in rows):
        blind.append("表里没有固件版本——V2.0 是 GET/PUT 的硬门槛、"
                     "V3.0 是被动端「启用 Put/Get 服务」的分界，没给就判不了 PG7/PG8")

    # ---- PG8：固件低于 V2.0 --------------------------------------------- #
    for r in rows:
        if r["fw"] is not None and r["fw"] < FW_MIN:
            _add(findings, "PG8", "ERROR", _label(r),
                 f"固件 V{r['fw'][0]}.{r['fw'][1]} 低于 V{FW_MIN[0]}.{FW_MIN[1]}——"
                 "官方原话：「S7-200 SMART CPU 固件版本 V2.0 及以上版本的 CPU 可实现"
                 "……PUT/GET 通信」。V1.0 的 CPU 要先升级固件，指令本身就不存在")

    # ---- PG9：两条操作的 TABLE 重叠 ------------------------------------- #
    # 注意：这与 ouc_check.py 的 OC6 语义**相反**。OUC 库整个 CPU 只有一份，
    # 多条连接引用同一个库区是正常的；而 GET/PUT 是**每条操作一个 TABLE**，
    # 每条占 17 字节，所以这里必须按两两重叠判。
    spans: list[tuple[int, int, str]] = []
    for r in rows:
        if r["table_vb"] is None:
            continue
        spans.append((r["table_vb"], r["table_vb"] + TABLE_BYTES - 1, _label(r)))
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            a, b = spans[i], spans[j]
            if a[0] <= b[1] and b[0] <= a[1]:
                _add(findings, "PG9", "ERROR", f"{a[2]} / {b[2]}",
                     f"两条操作的 TABLE 存储区重叠：VB{a[0]}~VB{a[1]} 与 "
                     f"VB{b[0]}~VB{b[1]}（每条占 {TABLE_BYTES} 字节）。"
                     "GET/PUT 是**每条操作一个 TABLE**，与 OUC 那个「整个库只有一份」"
                     "正好相反——重叠后两条操作会互相改对方的状态字节与 IP 字段，"
                     "现象是「单独调都正常、一起调就报错误代码 1」")

    # ---- PG10：TABLE 与通信区域 / 程序占用重叠 -------------------------- #
    for r in rows:
        if r["table_vb"] is None or r["loc_area"] != "V" or r["loc_off"] is None:
            continue
        if r["len"] is None or r["len"] <= 0:
            continue
        t0, t1 = r["table_vb"], r["table_vb"] + TABLE_BYTES - 1
        d0, d1 = r["loc_off"], r["loc_off"] + r["len"] - 1
        if t0 <= d1 and d0 <= t1:
            _add(findings, "PG10", "ERROR", _label(r),
                 f"TABLE 存储区 VB{t0}~VB{t1} 压住了这条操作自己的本地通信区域 "
                 f"VB{d0}~VB{d1}——官方原话：「需要确保程序中已经占用的地址、"
                 "PUT/GET 向导中使用的通信区域不能与存储器分配的地址重复，"
                 "否则将导致程序不能正常工作」。通信数据会直接改写状态字节，"
                 "于是 D/A/E 位与错误代码全变成数据里的随机值")
    for r in rows:
        if r["table_vb"] is None or not used:
            continue
        t0, t1 = r["table_vb"], r["table_vb"] + TABLE_BYTES - 1
        for u0, u1 in used:
            if t0 <= u1 and u0 <= t1:
                _add(findings, "PG10", "ERROR", _label(r),
                     f"TABLE 存储区 VB{t0}~VB{t1} 落在程序已占用的 VB{u0}~VB{u1} 里——"
                     "同一条官方原话。向导点「建议」自动分配时**不会**检查程序占用，"
                     "所以这一条必须人工对一遍")

    # ---- 盲区 ----------------------------------------------------------- #
    if not any(r["table_vb"] is not None for r in rows):
        blind.append("表里没有 TABLE 存储区地址——每条操作占 17 字节，"
                     "没有它就判不了 PG9（操作之间重叠）与 PG10（压住通信区域）")
    if local is None:
        blind.append("没给本机 IP——「与本机相同」「不同子网」这两条"
                     "（官方错误代码 1 的第 7、8 条）判不了")
    if v_size is None and any(r["loc_area"] == "V" for r in rows):
        blind.append("没给 V 区大小——判不了「本地 CPU 不足以提供请求的数据长度」"
                     "（官方错误代码 1 第 2 条）。V 区大小按型号×固件定，见 vspace_check.py")
    if not any(r["active_now"] is not None for r in rows):
        blind.append("表里没有「同时激活」列——按全部行都算激活判 PG6，"
                     "实际可能更少；要精确就补这一列")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对操作表与 TABLE 参数，不读工程文件、不连设备、不发一帧数据",
    "GET/PUT 指令在梯形图里只有 TABLE 一个管脚，没有 EN / Done / Error——"
    "状态位 D/A/E 与错误代码全在 TABLE 的字节 0 里",
    "连接资源池（8 主动 + 8 被动）归 conn_budget.py 判，本工具只管单条操作与 TABLE",
    "每条操作占 17 字节 TABLE，所以按两两重叠判；OUC 的库只有一份，语义相反",
    "远程 CPU 的存储区上限看不到，所以「远程区够不够」只判区名不判长度"
    "（那属于错误代码 4「请求或发送的数据过多」）",
    "子网判断按 /24 估算，掩码未给",
    "PUT/GET 只在主动端调用；被动端不需要编程，但 V3.0+ 要在系统块里勾"
    "「启用 Put/Get 服务」",
    "212 / 222 / 16 项操作 / 16 条同时激活 / 8 个不同 IP 都是官方原文，不是经验值",
    "表里看不到程序是否真的调用了这条操作，也看不到「建议」按钮分配时跳过了哪些指针",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict],
           local=None) -> str:
    lines = [f"GET/PUT 操作表核对 —— {len(rows)} 条操作", "=" * 56, ""]
    if local is not None:
        lines.append(f"本机 IP：{local}（按 /24 估同网段）")
        lines.append("")

    lines.append("操作一览：")
    for r in rows:
        op = OP_TEXT.get(r["op"], r["op_raw"] or "?")
        loc = (f"{r['loc_area'] or '?'}{r['loc_off'] if r['loc_off'] is not None else '?'}"
               if r["loc_area"] else "?")
        rem = (f"{r['rem_area'] or '?'}{r['rem_off'] if r['rem_off'] is not None else '?'}"
               if r["rem_area"] else "?")
        n = f"{r['len']}B" if r["len"] is not None else "?B"
        tb = f"TABLE VB{r['table_vb']}" if r["table_vb"] is not None else "TABLE ?"
        lines.append(f"  {_pad(_label(r), 16)}{_pad(op, 6)}{_pad(loc, 8)}"
                     f"{_pad('→' if r['op'] == OP_PUT else '←', 4)}{_pad(rem, 8)}"
                     f"{_pad(n, 7)}{_pad(str(r['rem_ip'] or '?'), 17)}{tb}")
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


def render_codes(only: int | None = None) -> str:
    L = ["GET/PUT 的 TABLE 错误代码（官方表 3，逐行转写）", "=" * 56, ""]
    items = [only] if only is not None else sorted(ERROR_CODES)
    for c in items:
        if c not in ERROR_CODES:
            if c < 0 or c > 9:
                L.append(f"  {c}  官方表里没有这个码——有含义的是 0~5，"
                         f"{ERR_RESERVED_FROM}~9 预留，再往上官方没定义")
            else:
                L.append(f"  {c}  预留——官方只标「{ERR_RESERVED_FROM}-9 预留」，"
                         "没有含义，本包不猜")
            L.append("")
            continue
        desc, subs = ERROR_CODES[c]
        L.append(f"  {c}  {desc}")
        for i, s in enumerate(subs, 1):
            L.append(f"       {i}. {s}")
        L.append("")
    if only is None:
        L += [f"  {ERR_RESERVED_FROM}-9  预留（官方只标「预留」，本包不猜）", ""]
        L += ["  " + "-" * 52,
              "  错误代码存在 TABLE 的**字节 0 低四位**里，不是指令的输出管脚。",
              "  bit7 D 完成 / bit6 A 激活 / bit5 E 错误 / bit4 固定 0 / bit3~0 错误代码。",
              "  E 置位才有意义；D 置位可能是成功完成，也可能是出错后置位（看 E）。", ""]
        L += ["  错误代码 1 的八条子原因里，**七条能纯离线判**：",
              "    第 1、4 条 → PG2（区名不是 I/Q/M/V）",
              "    第 2 条   → PG2（本地区长度不够，需 --v-size）",
              "    第 3 条   → PG1（长度为零或越界）",
              "    第 5~8 条 → PG3（IP 为 0.0.0.0 / 广播组播 / 与本机相同 / 不同子网）",
              "  所以「报 1 了，到底是哪个参数」这个问题，本工具能直接指到具体那一条。", ""]
    return "\n".join(L)


def render_map() -> str:
    L = ["S7-200 SMART GET/PUT（S7 通信）—— 官方硬数据与 PG 系列", "=" * 56, "",
         "一、官方硬数据", ""]
    for label, val in (
        ("版本门槛", f"固件 **V{FW_MIN[0]}.{FW_MIN[1]}** 及以上；V1.0 要先升级固件"),
        ("向导操作数", f"最多组态 **{OP_MAX} 项**独立 PUT/GET 操作"),
        ("单次数据量", f"**PUT ≤ {PUT_MAX} 字节**、**GET ≤ {GET_MAX} 字节**"),
        ("同时激活", f"**仅允许 {ACTIVE_MAX} 个**"),
        ("主动资源", f"**{IP_MAX} 个**（按不同 IP 计）"),
        ("被动资源", f"**{IP_MAX} 个**（按不同 IP 计）"),
        ("允许的数据区", "**I、Q、M、V**（本地与远程都是这四种）"),
        ("被动端 V3.0+", "**必须勾选「启用 Put/Get 服务」**，否则无法建立通信"),
        ("TABLE 预留字节", "**必须设置为 0**"),
    ):
        L.append(f"  {_pad(label, 16)}{val}")
    L.append("")

    L += ["二、与 OUC 的三处根本不同（照搬必错）", "",
          f"  {_pad('', 16)}{_pad('GET / PUT', 32)}{'TCP_CONNECT 等（OUC）'}",
          f"  {_pad('管脚', 16)}{_pad('只有 TABLE 一个', 32)}"
          "EN / Req / ConnID / LocPort … 一堆",
          f"  {_pad('状态在哪', 16)}{_pad('TABLE 的字节 0', 32)}Status 输出管脚",
          f"  {_pad('错误码在哪', 16)}{_pad('TABLE 字节 0 低四位', 32)}Status 输出管脚",
          f"  {_pad('存储区', 16)}{_pad('每条操作 17 字节，各自一份', 32)}"
          "整个库只有一份 50 字节",
          "",
          "  最后一行最容易搬错：`ouc_check.py` 的 OC6 专门写了「多行填同一个库区是",
          "  **正常的**，不能按两两重叠判」；GET/PUT **正好相反**，每条操作一个 TABLE，",
          "  **必须**按两两重叠判（PG9）。两处语义相反，各自都写了注释。", ""]

    L += ["三、TABLE 的字节布局（共 17 字节，偏移 0~16）", ""]
    L.append(f"  {_pad('偏移', 8)}{_pad('字节数', 8)}内容")
    for off, n, desc in TABLE_LAYOUT:
        L.append(f"  {_pad(str(off), 8)}{_pad(str(n), 8)}{desc}")
    L += ["",
          "  字段名与字节数取自官方表 2；**偏移量的对应关系是按该表的行数推的**",
          "  （官方表 2 的 HTML 抓取后行列被压平），所以标 `inferred`。",
          "  字段本身（状态字节 / IP / 预留 / 远程指针 / 长度 / 本地指针）是官方原文。", ""]

    L += ["四、状态字节（偏移 0）", ""]
    L.append(f"  {_pad('位', 12)}{_pad('位置', 8)}说明")
    for bit, pos, desc in STATUS_BITS:
        L.append(f"  {_pad(str(bit), 12)}{_pad(str(pos), 8)}{desc}")
    L += ["",
          "  **E 置位才有错误码**；D 置位可能是成功，也可能是出错后置位——",
          "  所以判断成败要连 E 一起看，只看 D 会把失败当成成功。", ""]

    L += ["五、错误代码（官方表 3）", ""]
    for c in sorted(ERROR_CODES):
        desc, subs = ERROR_CODES[c]
        L.append(f"  {c}  {desc}")
        for i, s in enumerate(subs, 1):
            L.append(f"       {i}. {s}")
    L.append(f"  {ERR_RESERVED_FROM}-9  预留（官方只标「预留」，本包不猜）")
    L += ["",
          "  错误代码 1 的八条子原因里**七条能纯离线判**：第 1、4 条→PG2，",
          "  第 2 条→PG2（需 --v-size），第 3 条→PG1，第 5~8 条→PG3。", ""]

    L += ["六、资源的三条官方原话", "",
          "  1. 8 个主动 + 8 个被动，「同一时刻最多能对 **8 个不同 IP 地址**的远程 CPU",
          "     进行 PUT/GET 指令的调用，第 9 个……将报错，无可用连接资源」。",
          "  2. 「同一时刻对同一个远程 CPU 的多个 PUT/GET 指令的调用，只会占用本地",
          "     CPU 的一个主动连接资源和远程 CPU 的一个被动连接资源……**顺序执行**。」",
          "     → 同一个 IP 拆成 10 条**不会更快**（PG4 只提示不报错）。",
          "  3. 「同一时刻处于激活状态的 PUT/GET 指令过多（**仅允许 16 个**）」。",
          "     → 8 与 16 是**两把不同的尺**：8 是连接数、16 是同时激活的指令数。", ""]

    L += ["七、PG 系列（本工具查的 11 条）", ""]
    for code, desc in (
        ("PG0", "操作类型 / 区域 / 长度 / IP 认不出"),
        ("PG1", f"数据长度越界（PUT > {PUT_MAX}、GET > {GET_MAX}）或为零"),
        ("PG2", "数据区不在 I/Q/M/V 之内，或本地区不足以提供该长度"),
        ("PG3", "远程 IP 非法（0.0.0.0 / 广播 / 组播 / 与本机相同 / 不同子网）"),
        ("PG4", "同一远程 IP 出现多行（**不是错**，只占一条连接）"),
        ("PG5", f"不同远程 IP 超过 {IP_MAX} 个（第 9 个报错误代码 3）"),
        ("PG6", f"同时激活的操作超过 {ACTIVE_MAX} 个（错误代码 2）"),
        ("PG7", "固件 V3.0+ 做被动端却没勾「启用 Put/Get 服务」"),
        ("PG8", "固件低于 V2.0，根本没有 GET/PUT"),
        ("PG9", f"两条操作的 TABLE 存储区重叠（每条 {TABLE_BYTES} 字节）"),
        ("PG10", "TABLE 存储区与表内某条操作声明的通信区域重叠"),
    ):
        L.append(f"  {code:>4}  {desc}")
    L.append("")

    L += ["八、来源分级", "",
          "  official   212 / 222 / 16 项操作 / 16 条同时激活 / 8 个不同 IP /",
          "             V2.0 门槛 / V3.0 被动端勾选 / I-Q-M-V 四个区 / 预留字节必须为 0 /",
          "             错误代码 0~5 与错误码 1 的八条子原因（官方表 3 逐行转写）",
          "  inferred   TABLE 的字节偏移 0~16 对应关系（按官方表 2 行数推）、",
          "             子网按 /24 估、PUT 长度为零按无意义处理",
          "  observed   无（本工具不读工程、不连设备）", ""]

    L += ["九、盲区（不判的部分）", "",
          "  · 远程 CPU 的存储区上限看不到 → 「远程区够不够」只判区名不判长度",
          "  · 掩码未给 → 子网按 /24 估",
          "  · 表里看不到程序是否真的调用了这条操作",
          "  · 表里看不到「建议」按钮分配时跳过了哪些指针地址",
          "  · 错误代码 6~9 官方标「预留」→ 不猜", ""]

    L += ["十、工具分工", "",
          f"  {_pad('conn_budget.py', 20)}连接资源池（8+8 按不同 IP 计）、错误码 0~5 的一句话根因",
          f"  {_pad('putget_check.py', 20)}单条操作的 TABLE 参数、长度、区域、IP、TABLE 重叠（本工具）",
          f"  {_pad('ouc_check.py', 20)}开放式用户通信（TCP / ISO / UDP）的管脚参数",
          f"  {_pad('vspace_check.py', 20)}V 区大小与占用总账（PG2 的 --v-size 从那里取）",
          f"  {_pad('online_diag.py', 20)}在线判「这一条为什么连不上」", ""]
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_COLS = ["操作类型", "操作名", "远程IP", "远程区域", "远程起始",
              "本地区域", "本地起始", "数据长度", "TABLE地址", "同时激活", "固件"]
# 17 行：覆盖 PG0~PG6、PG8、PG9、PG10（PG7 要 --passive-putget no）
_DEMO_ROWS = [
    ["PUT", "写配方", "192.168.2.101", "V", "0", "V", "100", "100",
     "VB2000", "是", "V2.8"],
    ["GET", "读状态", "192.168.2.102", "V", "100", "V", "300", "100",
     "VB2017", "是", "V2.8"],
    ["PUT", "写参数", "192.168.2.103", "V", "200", "V", "500", "300",
     "VB2034", "是", "V2.8"],
    ["GET", "读空", "192.168.2.104", "V", "300", "V", "700", "0",
     "VB2051", "是", "V2.8"],
    ["GET", "读超", "192.168.2.105", "V", "400", "V", "900", "250",
     "VB2068", "是", "V2.8"],
    ["PUT", "写定时器", "192.168.2.106", "T", "0", "V", "1100", "50",
     "VB2085", "是", "V2.8"],
    ["PUT", "写全零IP", "0.0.0.0", "V", "0", "V", "1200", "50",
     "VB2102", "是", "V2.8"],
    ["PUT", "写组播", "224.0.0.1", "V", "0", "V", "1300", "50",
     "VB2119", "是", "V2.8"],
    ["PUT", "写自己", "192.168.2.100", "V", "0", "V", "1400", "50",
     "VB2136", "是", "V2.8"],
    ["PUT", "跨网段", "10.0.0.5", "V", "0", "V", "1500", "50",
     "VB2153", "是", "V2.8"],
    ["GET", "读老固件", "192.168.2.101", "V", "0", "V", "1600", "50",
     "VB2170", "是", "V1.0"],
    ["GET", "读重叠", "192.168.2.101", "V", "0", "V", "1700", "50",
     "VB2160", "是", "V2.8"],
    ["PUT", "写压区", "192.168.2.101", "V", "0", "V", "2200", "100",
     "VB2200", "是", "V2.8"],
    ["SEND", "写错类型", "192.168.2.102", "V", "0", "V", "1800", "50",
     "VB2400", "是", "V2.8"],
    ["PUT", "补一", "192.168.2.102", "V", "0", "V", "1900", "50",
     "VB2417", "是", "V3.0"],
    ["PUT", "补二", "192.168.2.103", "V", "0", "V", "1950", "50",
     "VB2434", "是", "V3.0"],
    ["PUT", "补三", "192.168.2.104", "V", "0", "V", "8100", "200",
     "VB2451", "是", "V2.8"],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S7 通信 GET/PUT 的 TABLE 参数核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例操作表 CSV")
    sub.add_parser("map", help="打印官方硬数据、TABLE 布局、错误码与 PG 系列")

    c = sub.add_parser("codes", help="打印错误代码 0~5 与错误码 1 的子原因")
    c.add_argument("code", nargs="?", type=int, default=None, help="只查一个码")

    k = sub.add_parser("check", help="核对操作表 CSV")
    k.add_argument("path", help="操作表 CSV")
    k.add_argument("--local", default="", help="本机 IP，如 192.168.2.100")
    k.add_argument("--v-size", default="", help="V 区字节数，如 8192 或 8KB")
    k.add_argument("--used", default="", help='程序已占用的 V 区，如 "VB0-200,VB1000-1100"')
    k.add_argument("--passive-putget", choices=("yes", "no"), default=None,
                   help="本机做被动端时有没有勾「启用 Put/Get 服务」")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方硬数据表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "codes":
        print(render_codes(args.code))
        return 0

    local = None
    if args.local:
        local = parse_ip(args.local)
        if local is None:
            print(f"错误：--local「{args.local}」不是合法的 IPv4 地址", file=sys.stderr)
            return 3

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

    passive = None
    if args.passive_putget == "yes":
        passive = True
    elif args.passive_putget == "no":
        passive = False

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows, local, used, v_size, passive)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
            "local": str(local) if local else None,
            "v_size": v_size,
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows, local))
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
