#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""online_diag —— 在线层连通性判据：把「观测事实」映射成「结论」，不靠猜。

为什么单独做这个东西
--------------------
S7-200 SMART 连不上时，现场最容易踩的三个误判：

  1. **把 ping 当唯一判据**。ping 不通就断定"网络断了"，于是反复换网线；
     实际更该看的是 TCP 102 能不能建连。
  2. **扫到本机自己的 102 监听**。Windows 上西门子的 `s7oiehsx64.exe`
     （S7 通信服务）默认在 `0.0.0.0:102` 监听，扫本机网段会扫出一个"假 PLC"。
  3. **抓到 `WinError 10054` 就归因"Micro/WIN 占用了连接"**。关掉 Micro/WIN
     依然 10054，因为真正原因是**协议层拒绝**：V3.0+ 固件没启用 Put/Get 服务器
     （默认禁用）。

5.17.0 起每条结论都带 `basis`（观测 / 官方口径 / 推断）与 `confidence`
（确定 / 高度可能 / 待确认）。这不是措辞洁癖：**「COTP 通了但 S7 被 RST」是看到的，
「所以是没勾 Put/Get」是推出来的**，两者混成一句话会让用户以为已经证实，
于是跳过同一面板里另外三项（使用安全通信 / 通信写入限制 / 访问控制）直接下结论。

用法：
  python online_diag.py map                       # 能做什么、到哪儿为止
  python online_diag.py probe 192.168.2.1         # 真去连一次
  python online_diag.py 192.168.2.1               # 老写法，等价于 probe
  python online_diag.py probe 192.168.2.1 --json

退出码：0 没找到根因（连得上或现象对不上已知判据）；1 找到根因（有问题）；
        3 输入错；4 工具自身出错。

本模块把排错拆成两层：
  * `diagnose(facts)`：纯函数，输入观测事实、输出结论，**不联网**，可离线测试。
  * `probe(host)`：真去采事实（ARP / TCP 102 / ping / COTP CR / S7 Setup），只建连不读写。

安全边界：`probe` 只发 COTP 连接请求和 S7 Setup Communication（协商 PDU），
**不读、不写、不启停、不下载**。对 PLC 无副作用，可随时中断。

实测修正（2026-11-27，本机 V3 固件，MAC 10-D6-57-AA-87-87）
------------------------------------------------------------
`ping` **是通的**（TTL=255，1–2 ms）。所以「S7-200 SMART 不回 ICMP」这个流传很广的
说法在本机被推翻：**ping 通可以作为链路证据**。但反过来仍然成立——
ping 不通**不能**断定连不上（可能被 PC 防火墙、交换机 ACL、CPU 的 IP 过滤拦掉），
所以 ping 失败只降级为「注意」，不作为根因。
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
import json
import re
import socket
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

VERSION = "0.2.0"

PORT = 102
# S7-200 SMART 的 PG 连接 TSAP；0x0201 = 连接类型 PG/OP、机架 0 槽位 1。
TSAP_PG = 0x0201
# 少数固件/组态只认 0x0100 这种写法，一起试。
TSAP_ALT = 0x0100

# 边界：`map` 末尾印一遍，`check`（`probe`）的文本末尾与 `--json` 里也各带一份。
# 内容来自本文件头部那段「安全边界」与实测修正——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「没找到根因」直接当结论。
BOUNDARY = [
    "只发 COTP 连接请求与 S7 Setup Communication（协商 PDU），不读、不写、不启停、不下载，对 PLC 无副作用",
    "ping 只作旁证：本机实测 V3 固件 ping 是通的，但 ping 失败不能定故障（ICMP 可被防火墙或交换机 ACL 单独拦）",
    "扫到本机 102 监听时可能是西门子的 S7 通信服务（s7oiehsx64.exe）在监听，那不是一个假 PLC",
    "连接被重置不等于 MicroWIN 占了连接：判据是 COTP 有没有拿到 CC、S7 Setup 有没有应答",
    "「CPU 主动拒绝 S7 服务」是观测到的；「V3.0+ 没启用 Put/Get 服务器」是官方必要条件与最可能原因，不是已证实根因",
    "结论分观测 / 官方口径 / 推断三档，推断那一档不能当结论用",
    "只看能不能连，不判程序对不对、也不看 PLC 里的值（读值归 plc_read.py）",
]


# --------------------------------------------------------------------------- #
# 结论模型
# --------------------------------------------------------------------------- #
@dataclass
class Verdict:
    """一条结论。level 决定它是「故障」还是「纠正误判」。

    `basis` / `confidence` 是 5.17.0 加的，因为「COTP 通了但 S7 被 RST」和
    「所以是没勾 Put/Get」**不是同一类断言**：前者是直接观测到的，后者是归因。
    以前的文案把两者写成一句话，读者会以为已经证实；现在分开标注。
    """

    level: str          # fault | warn | info | ok
    code: str           # 稳定标识，给测试与脚本判等用
    title: str          # 一句话结论
    detail: str = ""    # 为什么这么判
    action: str = ""    # 下一步让人做什么
    basis: str = "observed"    # observed（直接观测）| official（官方口径）| inferred（推断）
    confidence: str = "确定"    # 确定 | 高度可能 | 待确认

    def as_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "title": self.title,
                "detail": self.detail, "action": self.action,
                "basis": self.basis, "confidence": self.confidence}


BASIS_ZH = {"observed": "观测", "official": "官方口径", "inferred": "推断"}


@dataclass
class Facts:
    """一次探测采到的全部观测事实。None = 没测（**不要当成 False**）。"""

    target: str = ""
    arp_mac: str | None = None
    tcp102: bool | None = None
    ping: bool | None = None
    ping_ttl: int | None = None
    cotp: str | None = None          # cc | rst | timeout
    s7setup: str | None = None       # ok | rst | timeout
    pdu: int | None = None
    tsap: int | None = None
    pg_busy: bool | None = None      # 已证实 PG 资源被占（目前没有可靠探测手段）
    pg_app: bool | None = None       # Micro/WIN 进程是否在跑（只是线索，不是占用证据）
    local_listener: bool | None = None
    target_is_local: bool | None = None
    mac_is_local: bool | None = None
    elapsed_ms: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


LEVEL_ORDER = {"fault": 0, "warn": 1, "ok": 2, "info": 3}


# --------------------------------------------------------------------------- #
# 判据（纯函数，不联网）
# --------------------------------------------------------------------------- #
def diagnose(facts: Facts) -> list[Verdict]:
    """按证据链顺序给结论。第一条 `fault` 就是根因。

    设计原则：
      * 先把「连的是不是本机」排掉，否则后面所有现象都是自证。
      * `ping=False` **不单独构成故障**——只能说明 ICMP 这条路不通。
      * 只有「TCP 通了但被协议层拒绝」才叫协议问题，别和「TCP 都连不上」混谈。
      * 每层都给「已排除什么」，免得现场反复重试同一件事。
    """
    v: list[Verdict] = []

    # --- 0. 先排掉「连的是自己」------------------------------------------- #
    if facts.target_is_local or facts.mac_is_local:
        v.append(Verdict(
            "fault", "self_target",
            "目标是本机自己：这是「假 PLC」，不是真 CPU",
            "本机西门子 S7 通信服务（s7oiehsx64.exe）在 0.0.0.0:102 监听，"
            "扫本机网段时会解析出一个不存在的 PLC。判据：目标 IP 属于本机网卡，"
            "或目标 MAC 与本机网卡 MAC 相同。",
            "换目标 IP；用 `arp -a <IP>` 核对 MAC 与本机网卡是否相同。",
        ))
        return _sorted(v)
    if facts.local_listener:
        v.append(Verdict(
            "info", "local_listener_note",
            "本机 102 端口有监听（西门子 S7 通信服务），本次目标不是本机，不影响判断",
            "这个监听会让「扫网段」的结果混进一个假 PLC；直连已知 IP 时无影响。",
        ))

    # --- 1. 二层：ARP ------------------------------------------------------ #
    if facts.arp_mac is None and facts.tcp102 is False:
        v.append(Verdict(
            "fault", "no_link",
            "二层没解析出 MAC：网线 / 网段 / 交换机问题",
            "ARP 解析不到 MAC，说明请求根本没到达设备，或者不在同一广播域。",
            "查 LINK 灯是否常亮、PC 与 PLC 是否同网段（连子网掩码一起看）、"
            "中间交换机是否划分了 VLAN。",
        ))
        return _sorted(v)
    if facts.arp_mac:
        v.append(Verdict(
            "info", "arp_ok",
            f"二层正常：ARP 解析到 {facts.arp_mac}",
            "拿到真实 MAC 且不是本机网卡 → 对面是外部设备，不是本机服务伪装的。",
        ))

    # --- 2. ping 的正确解读（有证据，但不是判据）--------------------------- #
    if facts.ping is True:
        v.append(Verdict(
            "info", "ping_ok",
            "ping 通" + (f"（TTL={facts.ping_ttl}）" if facts.ping_ttl else ""),
            "实测 S7-200 SMART 的以太网口会回 ICMP（TTL=255），所以 ping 通是有效的"
            "链路证据；但 ping 通只说明 IP 栈活着，不代表 S7 服务开着。",
        ))
    elif facts.ping is False:
        v.append(Verdict(
            "warn", "ping_fail_weak",
            "ping 不通：**不能**据此断定连不上",
            "ICMP 可能被 PC 防火墙、交换机 ACL 或 CPU 的 IP 过滤拦掉，而 TCP 102 仍可通。"
            "判定必须看 TCP 102。",
            "继续测 TCP 102；别在 ping 上耗时间。",
        ))

    # --- 3. 传输层：TCP 102 ------------------------------------------------ #
    if facts.tcp102 is False:
        v.append(Verdict(
            "fault", "tcp102_closed",
            "TCP 102 建不起来：端口 / 防火墙 / 设备未就绪",
            "ARP 可能正常，但 102 不接受连接。常见：目标 IP 不是这台 CPU、"
            "PC 侧防火墙拦出站、CPU 刚上电通信栈还没起。",
            "先确认 IP 是否就是这台 CPU 的；临时关 PC 防火墙复测；"
            "断电重启 CPU 后等 30 s 再试。",
        ))
        return _sorted(v)
    if facts.tcp102:
        v.append(Verdict(
            "info", "tcp102_ok",
            "传输层正常：TCP 102 已建立"
            + (f"（{facts.elapsed_ms:.0f} ms）" if facts.elapsed_ms else ""),
            "到这一步，网线、IP、子网、路由、防火墙都可以排除。",
        ))

    # --- 4. COTP：TSAP ----------------------------------------------------- #
    if facts.cotp is None:
        v.append(Verdict(
            "info", "cotp_not_probed",
            "还没做 COTP 探测，无法区分「TSAP 不对」和「协议被拒」",
            "TCP 通了只是传输层，ISO-on-TCP 的连接请求还没发。",
            "跑完整档（默认就会做 COTP + S7 Setup）。",
        ))
        return _sorted(v)

    if facts.cotp == "timeout":
        v.append(Verdict(
            "fault", "cotp_timeout",
            "COTP 连接请求无应答：对面可能不是 S7 设备",
            "TCP 能连，但 ISO-on-TCP 层既不回 CC 也不 RST。典型是 102 端口被别的服务占着"
            "（本机那个 102 监听就是这种），或设备只做端口转发。",
            "核对 IP 是否指向真 CPU；`netstat -ano | findstr :102` 看本机有没有抢端口。",
        ))
        return _sorted(v)

    if facts.cotp == "rst":
        if facts.pg_busy:
            v.append(Verdict(
                "fault", "pg_resource_busy",
                "唯一的 PG 连接资源被 Micro/WIN 占着",
                "CPU 有 25 个连接资源，但只有 1 个（PG 资源）留给 Micro/WIN SMART。"
                "Micro/WIN 在线时占满它，第三方库此时连不进去。",
                "关掉 Micro/WIN SMART（或断开其在线连接）后立刻重试。",
                basis="inferred", confidence="确定",
            ))
        elif facts.pg_app:
            # 进程在跑 ≠ 它占着在线连接。只凭进程名就下结论，是本轮要纠正的那类误判。
            v.append(Verdict(
                "fault", "pg_resource_busy",
                "Micro/WIN 正在运行，可能占用了唯一 PG 资源（推断）",
                "CPU 只有 1 个 PG 连接资源给 Micro/WIN。检测到 MWSmart 进程在跑，"
                "但**进程存在不等于它占着在线连接**——它可能只开着工程没上线。"
                "另一头还有两种可能没排除：TSAP 写法不被接受、访问控制拒绝该连接。",
                "① 彻底退出 Micro/WIN（不是最小化）后重试；② 仍 RST 就换 TSAP"
                "（0x0201 / 0x0100 / 0x0301）；③ 再不行按 S7 服务被拒处理。",
                basis="inferred", confidence="高度可能",
            ))
        else:
            v.append(Verdict(
                "fault", "cotp_tsap_rejected",
                "COTP 被拒：TSAP 不被接受",
                f"用 TSAP 0x{facts.tsap or TSAP_PG:04x} 发连接请求，对面直接 RST。"
                "常见于 TSAP 写错（连接类型 / 机架槽位不对），或该固件只接受特定写法。"
                "注意这是**连接层**被拒，和「COTP 通了但 S7 服务被拒」是两回事。",
                "换 TSAP 重试（0x0201 / 0x0100 / 0x0301）；仍全 RST 则看协议层。",
                basis="observed", confidence="高度可能",
            ))
        return _sorted(v)

    # --- 5. S7 层：Setup Communication ------------------------------------- #
    if facts.cotp == "cc":
        v.append(Verdict(
            "info", "cotp_cc",
            f"COTP 已确认（TSAP 0x{facts.tsap or TSAP_PG:04x} 拿到 CC）",
            "ISO-on-TCP 连接建立成功 → TSAP、机架槽位、连接资源都没问题。",
        ))

    if facts.s7setup is None:
        v.append(Verdict(
            "info", "s7_not_probed",
            "COTP 通了但没发 S7 Setup，还差最后一步",
            "发 Setup Communication 才能知道 PLC 接不接受 S7 服务。",
        ))
        return _sorted(v)

    if facts.s7setup == "ok":
        v.append(Verdict(
            "ok", "online",
            "在线层已通，可以开始只读访问"
            + (f"（协商 PDU={facts.pdu}）" if facts.pdu else ""),
            "COTP + S7 Setup 都成功。",
            "按只读优先：先读 CPU 信息 → 再读 V/M/I/Q → 写操作需显式授权。",
        ))
    elif facts.s7setup == "rst":
        # 观测与归因分开写：RST 是**看到**的；"没勾 Put/Get"是**最可能**的解释，
        # 不是已经证实的根因（同一面板的「使用安全通信」「通信写入限制」也能造成拒绝）。
        v.append(Verdict(
            "fault", "s7_service_refused",
            "PLC 在协议层拒绝 S7 服务",
            "COTP 能拿到 CC，但任何以 0x32（S7 协议头）开头的报文都在几毫秒内"
            "被 RST；反过来发空帧 / 垃圾字节不会被拒（只是无应答）。说明既不是网络问题、"
            "也不是连接占用，而是 CPU 主动不提供 S7 服务器功能。",
            "按顺序核对（每步只改一件事，改完重测）：① 工具 → 安全 → PLC 安全设置 → "
            "通信设置，确认「Put/Get 服务器」已勾选；② 同一面板确认「使用安全通信」"
            "没勾（勾着时第三方 S7 库连不上）；③ 确认「通信写入限制」没把目标区挡掉；"
            "④ 确认访问控制没禁用这条连接。改动都要下载系统块，下载期间 CPU 停机、"
            "需管理员权限（预置管理员 Admin）。",
            basis="observed", confidence="确定",
        ))
        v.append(Verdict(
            "warn", "putget_prerequisite",
            "最可能的原因：V3.0+ 固件没启用「Put/Get 服务器」（官方：默认禁用）",
            "S7-200 SMART 作为服务器做 S7 通信，CPU V3.0 及以后固件需要启用"
            "「Put/Get 服务器」，否则无法建立通信。这是**必要条件**，不是本次拒绝的"
            "唯一可能原因——所以放在「注意」而不是「根因」。",
            "位置不在系统块：Micro/WIN SMART → 工具 → 安全 → 「PLC 安全设置」"
            "（或项目树「安全」→ 双击）→ 通信设置 → 勾选「Put/Get 服务器」→ 下载系统块"
            "→ 重测。勾上后任何能连 102 端口的设备都能读写，安全边界要一起评估。",
            basis="official", confidence="高度可能",
        ))
    elif facts.s7setup == "timeout":
        v.append(Verdict(
            "fault", "s7_setup_timeout",
            "S7 Setup 无应答：PDU 协商没谈成",
            "COTP 通了但 Setup Communication 不回。常见是请求的 PDU 超出 CPU 支持范围，"
            "或 AmQ 数量与固件不匹配。",
            "把 PDU 降到 240 再试；仍无应答则核对 CPU 固件版本与所用库的支持矩阵。",
        ))

    return _sorted(v)


def _sorted(v: list[Verdict]) -> list[Verdict]:
    """fault 在前、info 在后，同级别保持原顺序（稳定输出便于测试）。"""
    return sorted(v, key=lambda x: LEVEL_ORDER.get(x.level, 9))


def root_cause(verdicts: list[Verdict]) -> Verdict | None:
    """取第一条 fault 作为根因；没有 fault 返回 None。"""
    for v in verdicts:
        if v.level == "fault":
            return v
    return None


# --------------------------------------------------------------------------- #
# 报文构造（与现场实测一致的字节）
# --------------------------------------------------------------------------- #
def cotp_cr(dst_tsap: int = TSAP_PG, src_tsap: int = 0x0100) -> bytes:
    """COTP Connection Request。LI 必须等于其后字节数，写错必被 RST。"""
    params = bytes([0xC1, 0x02, (src_tsap >> 8) & 0xFF, src_tsap & 0xFF,
                    0xC2, 0x02, (dst_tsap >> 8) & 0xFF, dst_tsap & 0xFF,
                    0xC0, 0x01, 0x0A])          # TPDU size = 1024
    body = bytes([0xE0, 0x00, 0x00, 0x00, 0x01, 0x00]) + params
    cotp = bytes([len(body)]) + body
    return b"\x03\x00" + (len(cotp) + 4).to_bytes(2, "big") + cotp


def s7_setup(pdu: int = 480, amq: int = 1) -> bytes:
    """S7 Setup Communication（协商 PDU 长度），不读不写任何数据。"""
    params = bytes([0xF0, 0x00, 0x00, amq, 0x00, amq,
                    (pdu >> 8) & 0xFF, pdu & 0xFF])
    s7 = bytes([0x32, 0x01, 0x00, 0x00, 0x00, 0x01,
                0x00, len(params), 0x00, 0x00]) + params
    cotp = bytes([0x02, 0xF0, 0x80]) + s7
    return b"\x03\x00" + (len(cotp) + 4).to_bytes(2, "big") + cotp


# --------------------------------------------------------------------------- #
# 采集事实（真联网；只建连不读写）
# --------------------------------------------------------------------------- #
def _recv_tpdu(sock: socket.socket, timeout: float) -> tuple[str, bytes]:
    """收一个 TPKT 报文。返回 (状态, 原始字节)。状态：data / closed / timeout。"""
    sock.settimeout(timeout)
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            chunk = sock.recv(512)
        except socket.timeout:
            return "timeout", buf
        except ConnectionResetError:
            return "closed", buf
        except OSError:
            return "closed", buf
        if not chunk:
            return "closed", buf
        buf += chunk
        if len(buf) >= 4:
            need = int.from_bytes(buf[2:4], "big")
            if len(buf) >= need:
                return "data", buf
    return "timeout", buf


def local_ips() -> set[str]:
    """本机全部 IPv4 地址。用来判断「目标是不是自己」。"""
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except Exception:
        pass
    try:                                      # 路由探测：不发包，只问内核选哪个源 IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 53))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    ips.discard("127.0.0.1")
    return ips


def local_mac() -> str | None:
    """本机主网卡 MAC（uuid.getnode 的近似值）。取不到或明显是随机值返回 None。"""
    try:
        n = uuid.getnode()
        if (n >> 40) & 1:                     # 组播位置 1 = 随机生成的假 MAC
            return None
        return "-".join(f"{(n >> (8 * i)) & 0xFF:02X}" for i in range(5, -1, -1))
    except Exception:
        return None


def _arp_mac(host: str) -> str | None:
    """取目标 MAC。优先 Win32 SendARP，失败退回解析 `arp -a`。"""
    try:                                      # Windows：最准，不依赖本地化输出
        import ctypes

        ip = int.from_bytes(socket.inet_aton(host), "little")
        mac = (ctypes.c_ubyte * 8)()
        length = ctypes.c_ulong(6)
        rc = ctypes.windll.iphlpapi.SendARP(ip, 0, mac, ctypes.byref(length))
        if rc == 0 and length.value == 6:
            return "-".join(f"{mac[i]:02X}" for i in range(6))
    except Exception:
        pass
    try:
        out = subprocess.run(["arp", "-a", host], capture_output=True,
                             text=True, encoding="utf-8", timeout=5, errors="replace").stdout
        m = re.search(r"([0-9A-Fa-f]{2}(?:[-:][0-9A-Fa-f]{2}){5})", out)
        if m:
            return m.group(1).upper().replace(":", "-")
    except Exception:
        pass
    return None


def _ping(host: str, timeout_ms: int = 1000) -> tuple[bool | None, int | None]:
    """ping 一下，返回 (是否通, TTL)。**只是记录事实**，失败不作根因。"""
    if sys.platform.startswith("win"):
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), host]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           timeout=timeout_ms / 1000 + 4, errors="replace")
    except Exception:
        return None, None
    if r.returncode != 0:
        return False, None
    m = re.search(r"TTL[=＝](\d+)", r.stdout, re.I)
    return True, (int(m.group(1)) if m else None)


def _local_listener() -> bool | None:
    """本机是否有进程在 102 监听（西门子 S7 通信服务 = 「假 PLC」来源）。"""
    try:
        r = subprocess.run(["netstat", "-ano"], capture_output=True,
                           text=True, encoding="utf-8", timeout=8, errors="replace")
        return bool(re.search(r":102\s+\S+\s+LISTENING", r.stdout, re.I))
    except Exception:
        return None


def _pg_app_running() -> bool | None:
    """Micro/WIN 进程是否在跑。

    **只是线索**：进程开着不代表它占着在线连接（可能只开了工程没上线）。
    所以这个事实只能支撑「推断」，不能支撑「根因」。取不到就返回 None。
    """
    if not sys.platform.startswith("win"):
        return None
    try:
        r = subprocess.run(["tasklist", "/NH"], capture_output=True,
                           text=True, encoding="utf-8", timeout=8, errors="replace")
        return bool(re.search(r"\bMWSmart(?:V3)?\.exe\b", r.stdout, re.I))
    except Exception:
        return None


def probe(host: str, *, do_ping: bool = True, do_cotp: bool = True,
          pdu: int = 480, tsap: int = TSAP_PG,
          timeout: float = 2.0) -> Facts:
    """采一遍事实。只建连 + 协商，不读不写不启停。"""
    f = Facts(target=host, tsap=tsap)
    f.arp_mac = _arp_mac(host)
    f.local_listener = _local_listener()
    f.pg_app = _pg_app_running()
    try:
        f.target_is_local = host in local_ips()
    except Exception:
        f.target_is_local = None
    my_mac = local_mac()
    if my_mac and f.arp_mac:
        f.mac_is_local = my_mac.upper() == f.arp_mac.upper()
    if do_ping:
        f.ping, f.ping_ttl = _ping(host)

    t0 = time.time()
    try:
        s = socket.create_connection((host, PORT), timeout=timeout)
    except OSError:
        f.tcp102 = False
        f.elapsed_ms = (time.time() - t0) * 1000
        return f
    f.tcp102 = True
    f.elapsed_ms = (time.time() - t0) * 1000

    if not do_cotp:
        s.close()
        return f

    try:
        s.sendall(cotp_cr(tsap))
        state, data = _recv_tpdu(s, timeout)
        if state == "timeout":
            f.cotp = "timeout"
        elif state == "closed" or not data:
            f.cotp = "rst"
        elif len(data) > 5 and data[5] == 0xD0:
            f.cotp = "cc"
        else:
            f.cotp = "rst"
            f.extra["cotp_raw"] = data.hex(" ")

        if f.cotp == "cc":
            s.sendall(s7_setup(pdu))
            state, data = _recv_tpdu(s, timeout)
            if state == "timeout":
                f.s7setup = "timeout"
            elif state == "closed" or not data:
                f.s7setup = "rst"
            elif len(data) >= 25 and data[7] == 0x32:
                # 应答布局：7=0x32 8=ROSCTR 13..14=参数长度 17=错误类 18=错误码
                #           23..24=协商到的 PDU 长度。别用 10/17，那是请求侧的偏移。
                result = data[17]
                if result == 0:
                    f.s7setup = "ok"
                    f.pdu = int.from_bytes(data[23:25], "big")
                else:
                    f.s7setup = "rst"
                    f.extra["s7_result"] = f"0x{result:02x}/0x{data[18]:02x}"
            else:
                f.s7setup = "rst"
                f.extra["s7_raw"] = data.hex(" ")
    except ConnectionResetError:
        if f.cotp is None:
            f.cotp = "rst"
        elif f.cotp == "cc":
            f.s7setup = "rst"
    except OSError:
        if f.cotp is None:
            f.cotp = "timeout"
    finally:
        s.close()
    return f


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #
ICON = {"fault": "[故障]", "warn": "[注意]", "ok": "[通过]", "info": "[排除]"}


def render(facts: Facts, verdicts: list[Verdict]) -> str:
    lines = [f"目标 {facts.target}:{PORT}   TSAP=0x{facts.tsap or TSAP_PG:04x}", ""]
    for v in verdicts:
        # 依据与把握度直接写在标题行尾：读者一眼能分清"看到的"和"推出来的"。
        tag = BASIS_ZH.get(v.basis, v.basis)
        if v.confidence and v.confidence != "确定":
            tag += f"·{v.confidence}"
        lines.append(f"{ICON.get(v.level, '[信息]')} {v.title}〔{tag}〕")
        if v.detail:
            lines.append(f"        原因：{v.detail}")
        if v.action:
            lines.append(f"        下一步：{v.action}")
    rc = root_cause(verdicts)
    lines.append("")
    if rc:
        lines.append(f"==> 根因：{rc.title}")
        if rc.action:
            lines.append(f"==> 处理：{rc.action}")
    elif any(v.level == "ok" for v in verdicts):
        lines.append("==> 在线层已通。")
    else:
        lines.append("==> 证据不足，请按上面「下一步」补测。")
    return "\n".join(lines)


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["在线层连通性判据 —— 能做什么、到哪儿为止", "=" * 46, ""]
    lines += ["能：把「观测事实」映射成「结论」——ARP / TCP 102 / ping / COTP 连接 / S7 Setup，",
              "    每条结论标依据（观测 / 官方口径 / 推断）与把握度（确定 / 高度可能 / 待确认）。",
              "    它专门治三种误判：把 ping 当唯一判据、把本机 102 监听当成 PLC、",
              "    把连接被重置归因成 MicroWIN 占了连接。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 没找到根因 / 1 找到根因（有问题）/ 3 输入错 / 4 工具自身出错",
              "不联网也能跑 `map`；`probe` 才真去连。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    # 老用法 `online_diag.py 192.168.2.1` 继续有效：第一个词不是子命令就按 probe 走。
    # 子命令特意不叫 `check`——本工具不产出「判不了」，按 `check` 命名会被
    # exit_contract_check 归成判定类，而判定类的 2 只能是「判不了」，语义反而变糊。
    # `-h` / `--help` 放行（HP4）：不放行的话顶层 help 永远看不见，`map` 摸不到。
    if not raw or (raw[0] not in ("map", "probe")
                   and raw[0] not in ("-h", "--help")):
        raw = ["probe"] + raw

    ap = argparse.ArgumentParser(
        prog="online_diag",
        description="S7-200 SMART 在线层连通性判据（只建连不读写）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")
    p = sub.add_parser("probe", help="真去连一次并给结论")
    p.add_argument("host", help="CPU 的 IP")
    p.add_argument("--tsap", default=f"0x{TSAP_PG:04x}",
                   help=f"COTP 目标 TSAP，默认 0x{TSAP_PG:04x}")
    p.add_argument("--pdu", type=int, default=480, help="请求的 PDU 长度，默认 480")
    p.add_argument("--timeout", type=float, default=2.0, help="单步超时秒，默认 2.0")
    p.add_argument("--no-ping", action="store_true", help="跳过 ping（反正不作根因）")
    p.add_argument("--tcp-only", action="store_true",
                   help="只测 TCP 102，不发任何 S7 报文")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(raw)

    if args.cmd == "map":
        print(render_map())
        return 0

    facts = probe(args.host, do_ping=not args.no_ping,
                  do_cotp=not args.tcp_only, pdu=args.pdu,
                  tsap=int(args.tsap, 16), timeout=args.timeout)
    verdicts = diagnose(facts)
    rc = root_cause(verdicts)
    if args.json:
        print(json.dumps({
            "version": VERSION,
            "facts": dict(vars(facts)),
            "verdicts": [v.as_dict() for v in verdicts],
            "root_cause": rc.as_dict() if rc else None,
            "boundary": list(BOUNDARY),
        }, ensure_ascii=False, indent=2))
    else:
        print(render(facts, verdicts))
        for b in BOUNDARY:
            print(f"边界：{b}")
    # 找到根因是「查出问题」，不是「判不了」：2 全包只留一个意思
    return 0 if rc is None else 1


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
