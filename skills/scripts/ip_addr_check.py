#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ip_addr_check.py —— 用程序读写 IP：SIP_ADDR 三项必须一起设，系统块里那个勾要先取消。

离线只读。读一张现场表（CSV），判「程序里改了 IP 但读回来还是旧的 / 指令一直是红的 /
改完软件立刻掉线」这条链断在哪一环。

唯一依据：官方《获取IP地址和设置IP地址指令》materialaggregation_431.html（2026-01-16）。

用法：
  python scripts/ip_addr_check.py map
  python scripts/ip_addr_check.py paths
  python scripts/ip_addr_check.py demo
  python scripts/ip_addr_check.py check 改IP表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

# 官方：固件 V2.0 及以上、软件 V2.0 及以上才有这两条指令
FW_OK = "V2.0及以上"
FW_OLD = "V1.x"
FW_UNK = "不确定"
FWS = (FW_OK, FW_OLD, FW_UNK)

SW_OK = "V2.0及以上"
SW_OLD = "V1.x"
SW_UNK = "不确定"
SWS = (SW_OK, SW_OLD, SW_UNK)

# 系统块 → 通信 → 以太网：「IP地址数据固定为下面的值，不能通过其它方式更改」
FIX_ON = "勾着"
FIX_OFF = "已取消"
FIX_UNK = "不确定"
FIXES = (FIX_ON, FIX_OFF, FIX_UNK)

CMD_GIP = "GIP"
CMD_SIP = "SIP"
CMD_BOTH = "两条都用"
CMD_NONE = "没用"
CMD_UNK = "不确定"
CMDS = (CMD_GIP, CMD_SIP, CMD_BOTH, CMD_NONE, CMD_UNK)
CMD_USES_SIP = (CMD_SIP, CMD_BOTH)

TRI_ALL = "三项都设了"
TRI_NO_IP = "缺IP"
TRI_NO_MASK = "缺掩码"
TRI_NO_GATE = "缺网关"
TRI_NONE = "三项都没设"
TRI_UNK = "不确定"
TRIS = (TRI_ALL, TRI_NO_IP, TRI_NO_MASK, TRI_NO_GATE, TRI_NONE, TRI_UNK)

EN_CONTACT = "触点"
EN_EDGE = "上升沿"
EN_UNK = "不确定"
ENS = (EN_CONTACT, EN_EDGE, EN_UNK)

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

CHECK_CODES = tuple(f"IP{i}" for i in range(7))
# IP4 官方只说「建议」；IP5 是配置可能完全正确、只是结论下错了
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["IP4"] = "WARN"
SEVERITY["IP5"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "IP0": "认不出 / 填错（设备空、版本或选项认不出）",
    "IP1": "固件或软件低于 V2.0，这两条指令根本不存在",
    "IP2": "用 SIP_ADDR，但系统块里「IP 地址数据固定」还勾着",
    "IP3": "用 SIP_ADDR，IP / 掩码 / 网关没设全",
    "IP4": "用 SIP_ADDR，使能用的是触点而不是沿",
    "IP5": "改完 IP 后连接中断，却被当成故障",
    "IP6": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不连接 CPU、不读工程、不改系统块、不下发指令",
    "指令的 STL 形式与 EN/ENO 行为官方这一页没写，不判",
    "非法地址值（0.0.0.0、255.255.255.255、掩码不连续）会不会被接受，官方这一页没写，不判",
    "网关能不能填 0.0.0.0 官方这一页没写，不判",
    "改 IP 会不会打断正在跑的 Modbus / PUT-GET，官方只说「通常需要重新建立连接」，不细判",
    "系统块里的勾取消后有没有下载下去归 download-upload.md，本页只判勾有没有取消",
    "新 IP 与电脑同不同网段、子网怎么算，归 cannot-seek-cpu.md 的 calc",
    "IP 冲突（新 IP 与网络里别的设备重复）离线看不到，不判",
    "同一个网段里还有没有别的 SMART，离线看不到，不判",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "fw": ("固件版本", "固件", "CPU固件"),
    "sw": ("软件版本", "软件"),
    "fix": ("系统块IP固定", "IP地址固定", "IP固定"),
    "cmd": ("用的指令", "指令"),
    "tri": ("三项设全", "三项", "IP掩码网关"),
    "en": ("使能方式", "使能"),
    "symptom": ("现象",),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "fw", "sw", "fix", "cmd")
REQUIRED_CN = {"obj": "设备", "fw": "固件版本", "sw": "软件版本",
               "fix": "系统块IP固定", "cmd": "用的指令"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/")


# ---------------------------------------------------------------- 解析
def parse_ver(raw: str, label: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, f"{label}空着"
    if _unk(t):
        return FW_UNK, None
    if "V1" in t.upper() or "1." in t:
        return FW_OLD, None
    if "V2" in t.upper() or "V3" in t.upper() or "2." in t or "3." in t:
        return FW_OK, None
    return None, f"{label}「{t}」认不出（V1.x / V2.0及以上 / 不确定）"


def parse_fix(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「系统块IP固定」空着（勾着 / 已取消 / 不确定）"
    if _unk(t):
        return FIX_UNK, None
    # 否定先判：「没勾」与「勾着」都含「勾」
    if "取消" in t or "没勾" in t or "未勾" in t or "不固定" in t:
        return FIX_OFF, None
    if "勾" in t or "固定" in t:
        return FIX_ON, None
    return None, f"「系统块IP固定」填的「{t}」认不出（勾着 / 已取消 / 不确定）"


def parse_cmd(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「用的指令」空着（GIP / SIP / 两条都用 / 没用）"
    if _unk(t):
        return CMD_UNK, None
    up = t.upper()
    if "GIP" in up and "SIP" in up:
        return CMD_BOTH, None
    if "SIP" in up:
        return CMD_SIP, None
    if "GIP" in up:
        return CMD_GIP, None
    if "没" in t or "不用" in t or "无" in t:
        return CMD_NONE, None
    return None, f"「用的指令」填的「{t}」认不出（GIP / SIP / 两条都用 / 没用）"


def parse_tri(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return TRI_UNK, None
    if _unk(t):
        return TRI_UNK, None
    if t in TRIS:
        return t, None
    if "都设" in t or "全设" in t or "三个都" in t:
        return TRI_ALL, None
    if "都没" in t or "全没" in t or "一个都没" in t:
        return TRI_NONE, None
    if "掩码" in t:
        return TRI_NO_MASK, None
    if "网关" in t:
        return TRI_NO_GATE, None
    if "IP" in t.upper():
        return TRI_NO_IP, None
    return None, f"「三项设全」填的「{t}」认不出"


def parse_en(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return EN_UNK, None
    if _unk(t):
        return EN_UNK, None
    if "沿" in t:
        return EN_EDGE, None
    if "触点" in t or "常通" in t or "常开" in t or "SM0.0" in t.upper():
        return EN_CONTACT, None
    return None, f"「使能方式」填的「{t}」认不出（触点 / 上升沿 / 不确定）"


def parse_verdict(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, None
    if _unk(t):
        return VD_UNK, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t or "有风险" in t or "异常" in t:
        return VD_BAD, None
    if "正常" in t:
        return VD_OK, None
    return None, f"结论「{t}」认不出（正常 / 有问题 / 不确定）"


def parse_symptom(raw: str) -> dict:
    t = _s(raw)
    drop = ("掉线" in t or "断开" in t or "断线" in t or "连接中断" in t
            or "连不上" in t)
    old_ip = ("还是旧" in t or "没变" in t or "旧IP" in t.upper()
              or "旧 IP" in t or "还是原来" in t)
    red = ("红" in t)
    return {"drop": drop, "old_ip": old_ip, "red": red, "raw": t}


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    idx: dict[str, int] = {}
    norm = [_s(h).replace(" ", "") for h in header]
    for key, aliases in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {a.replace(" ", "") for a in aliases}:
                idx[key] = i
                break
    return idx


def load_rows(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    if not data:
        return [], "文件里没有内容"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "CSV 读不出编码（试过 utf-8 与 gbk）"
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], "文件里没有内容"
    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    if len(reader) < 2:
        return [], "只有表头，没有数据行"
    pos = _pick(reader[0])
    miss = [k for k in REQUIRED if k not in pos]
    if miss:
        return [], ("表头缺列：" + "、".join(REQUIRED_CN[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = _s(raw[i]) if i < len(raw) else ""
        r["_obj"] = r.get("obj") or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _add(findings: list, code: str, row: int, label: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "row": row, "where": f"第 {row} 行（{label}）",
                     "text": text, "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    findings: list[dict] = []
    blind: list[str] = []
    stats: list[dict] = []

    for r in rows:
        row = r["_row"]
        obj = r.get("obj", "")
        label = obj or "?"
        n_before = len(findings)

        # ---- IP0 设备与各列认得出来吗
        if not obj:
            _add(findings, "IP0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "skip": True})
            continue
        fw, fw_err = parse_ver(r.get("fw", ""), "固件版本")
        sw, sw_err = parse_ver(r.get("sw", ""), "软件版本")
        fix, fix_err = parse_fix(r.get("fix", ""))
        cmd, cmd_err = parse_cmd(r.get("cmd", ""))
        errs = [e for e in (fw_err, sw_err, fix_err, cmd_err) if e]
        if errs:
            _add(findings, "IP0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "skip": True})
            continue

        # ---- IP1 版本门槛：V2.0 起才有这两条指令
        if fw == FW_OLD or sw == FW_OLD:
            who = "固件" if fw == FW_OLD else "软件"
            _add(findings, "IP1", row, label,
                 f"{who}是 V1.x。官方：「S7-200 SMART 固件版本 V2.0 及以上，"
                 f"STEP7-MicroWin SMART 软件 V2.0 及以上提供指令 GIP_ADDR……"
                 f"指令 SIP_ADDR 在线设置PLC的IP地址」——V2.0 之前这两条指令不存在，"
                 f"后面查勾选、查三项都没有意义")
            stats.append({"row": row, "obj": obj, "skip": True})
            continue

        if fw == FW_UNK or sw == FW_UNK:
            who = "固件" if fw == FW_UNK else "软件"
            blind.append(f"第 {row} 行：{who}版本填的是不确定。"
                         f"这两条指令是 V2.0 才有的，版本不知道就不知道有没有，判不了")
        if cmd == CMD_UNK:
            blind.append(f"第 {row} 行：「用的指令」填的是不确定。"
                         f"GIP 只管读、SIP 才写，两者的前提条件完全不同，判不了")

        tri, tri_err = parse_tri(r.get("tri", ""))
        en, en_err = parse_en(r.get("en", ""))
        if tri_err:
            _add(findings, "IP0", row, label, tri_err)
        if en_err:
            _add(findings, "IP0", row, label, en_err)
        sym = parse_symptom(r.get("symptom", ""))
        uses_sip = cmd in CMD_USES_SIP

        # ---- IP2 系统块里那个勾
        if uses_sip:
            if fix == FIX_ON:
                _add(findings, "IP2", row, label,
                     "系统块 → 通信 → 以太网 里「IP地址数据固定为下面的值，不能通过其它方式更改」"
                     "还勾着。官方：「若要使用 SIP_ADDR 指令，必须取消选中」这个复选框——"
                     "勾着的时候程序能编译、指令不报错、IP 就是不改。取消之后要把系统块下载下去")
            elif fix == FIX_UNK:
                blind.append(f"第 {row} 行：用 SIP_ADDR，但「系统块IP固定」填的是不确定。"
                             f"这个勾没取消的话 SIP 不会生效，判不了")

        # ---- IP3 三项必须一起设
        if uses_sip:
            if tri is None:
                pass          # 认不出的已经报过 IP0，不再当成「缺三项」
            elif tri == TRI_ALL:
                pass
            elif tri == TRI_UNK:
                blind.append(f"第 {row} 行：用 SIP_ADDR，但「三项设全」填的是不确定。"
                             f"官方「必须完整设置IP地址、子网掩码和网关，否则，无法正确执行」，"
                             f"缺哪一项判不了")
            else:
                lack = {"缺IP": "IP 地址", "缺掩码": "子网掩码", "缺网关": "网关",
                        "三项都没设": "三项全都没设"}.get(tri, tri)
                _add(findings, "IP3", row, label,
                     f"{lack}。官方：「必须完整设置IP地址、子网掩码和网关，否则，"
                     f"无法正确执行该程序」——页面里的反例正是只设 IP 不设掩码："
                     f"上升沿后多次读取，读回来仍是以前的 IP；换成触点接通，指令在监控里变红")

        # ---- IP4 使能方式
        if uses_sip:
            if en == EN_CONTACT:
                _add(findings, "IP4", row, label,
                     "SIP_ADDR 的使能用的是触点。官方结论：「对于设置IP地址的使能沿指令触发，"
                     "获取IP地址的使能条件可以是触点或者沿指令」——设置要用沿，"
                     "触点会让它每个扫描周期都去写一次永久性存储器")
            elif en == EN_UNK and sym["old_ip"]:
                blind.append(f"第 {row} 行：用 SIP_ADDR、IP 又没改，但「使能方式」填的是不确定。"
                             f"触点与沿的区别是「每个扫描都写」与「只写一次」，判不了")

        # ---- IP5 改完掉线被当成故障
        if uses_sip and sym["drop"] and parse_verdict(r.get("verdict", ""))[0] == VD_BAD:
            _add(findings, "IP5", row, label,
                 "现象是连接断了、结论写成有问题。官方结论：「使用 SIP_ADDR 后，"
                 "新IP地址即刻生效，SMART CPU无需重新启动或者断电上电」「重新设置IP地址后，"
                 "STEP 7-MicroWin SMART 通常需要重新建立连接」——地址变了，原来那条连接当然断，"
                 "这是必然结果、不是故障。接着该做的是把电脑改到新网段再查找 CPU")

        # ---- IP6 结论与事实
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        if verdict is None and v_err:
            _add(findings, "IP0", row, label, v_err)
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "IP6", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")

        stats.append({"row": row, "obj": obj, "skip": False, "cmd": cmd,
                      "uses_sip": uses_sip})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_sip = sum(1 for s in stats if s.get("uses_sip"))
    n_gip = sum(1 for s in stats if s.get("cmd") == CMD_GIP)
    n_x = len(rows) - n_sip - n_gip
    tail = f" / 前提不成立或没能分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（走 SIP 写入 {n_sip} 行 / 只走 GIP 读取 {n_gip} 行{tail}），"
               f"问题 {len(findings)} 条，没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["row"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这几行是通的：")
        out.append("  固件与软件都在 V2.0 及以上；用 SIP_ADDR 的行，系统块里那个「IP 数据固定」"
                   "已经取消；")
        out.append("  IP / 掩码 / 网关三项都设全了；使能用的是沿；改完掉线没有被当成故障。")
        out.append("  注意这只是说这张表填的值自不自洽：指令执行没执行、新 IP 有没有冲突、"
                   "网段对不对，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("用程序读写 IP：SIP_ADDR 三项必须一起设，系统块里那个勾要先取消，七条码")
    L.append("")
    L.append("依据：官方《获取IP地址和设置IP地址指令》materialaggregation_431.html（2026-01-16）")
    L.append("")
    L.append("一、两条指令与版本门槛")
    L.append("  GIP_ADDR  在线获取 PLC 的 IP 地址")
    L.append("  SIP_ADDR  在线设置 PLC 的 IP 地址")
    L.append("  固件 V2.0 及以上、软件 V2.0 及以上才有；IP / 掩码 / 网关写入永久性存储器")
    L.append("")
    L.append("二、系统块里那个勾要先取消（最隐蔽的一步）")
    L.append("  系统块 → 通信 → 以太网：「IP地址数据固定为下面的值，不能通过其它方式更改」")
    L.append("  勾着的时候：程序能编译、指令不报错、IP 就是不改")
    L.append("  取消之后要把系统块下载下去才生效（那一步归 download-upload.md）")
    L.append("")
    L.append("三、三项必须一起设")
    L.append("  官方：必须完整设置IP地址、子网掩码和网关，否则无法正确执行该程序")
    L.append("  只设 IP 不设掩码 → 读回来仍是旧 IP；换成触点接通 → 指令在监控里变红")
    L.append("  ADDR / MASK / GATE 都是 DWORD，官方建议按 BYTE 分别设")
    L.append("")
    L.append("四、使能方式")
    L.append("  SIP_ADDR 用上升沿（官方「建议」，不是「必须」）")
    L.append("  GIP_ADDR 触点或沿都行")
    L.append("")
    L.append("五、改完即刻生效，但连接必断")
    L.append("  新 IP 即刻生效，无需重启或断电上电")
    L.append("  软件通常需要重新建立连接——地址变了，原来那条连接当然断，不是故障")
    L.append("  触摸屏上改 IP 后，可能要重新设置触摸屏的连接组态")
    L.append("")
    L.append("六、七条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("七、判定先后")
    L.append("  IP0 → IP1 → IP2 → IP3 → IP4 → IP5 → IP6")
    L.append("  IP0 与 IP1 命中后这一行不再往下判（含 IP6）：前提不成立，后面无从谈起")
    L.append("  IP2 与 IP3 分开报：现象一样（IP 不改），修法完全不同")
    L.append("  IP4 与 IP5 是 WARN：一个是官方只说「建议」，一个是配置可能对、结论下错了")
    L.append("")
    L.append("八、不判什么")
    L.append("  STL 形式与 EN/ENO 行为：官方这一页没写")
    L.append("  非法地址值（0.0.0.0、掩码不连续）会不会被接受：没写")
    L.append("  网关能不能填 0.0.0.0：没写")
    L.append("  改 IP 会不会打断 Modbus / PUT-GET：官方只说「通常需要重新建立连接」")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("用指令改 IP 这五步，按「这一版有没有这条指令 → 那个勾取消没有 →")
    L.append("三项设全没有 → 使能方式对不对 → 现象是不是必然的」排。")
    L.append("")
    L.append("第 1 步：这一版有没有这条指令")
    L.append("  固件 V2.0 及以上、软件 V2.0 及以上。V1.x 上 GIP_ADDR / SIP_ADDR 不存在。")
    L.append("  能排除：指令树里找不到、写了也编不过。→ IP1")
    L.append("")
    L.append("第 2 步：系统块里那个勾取消没有")
    L.append("  系统块 → 通信 → 以太网 →「IP地址数据固定为下面的值，不能通过其它方式更改」")
    L.append("  勾着的时候一切看着正常，IP 就是不改。→ IP2")
    L.append("")
    L.append("第 3 步：IP / 掩码 / 网关三项设全没有")
    L.append("  官方「必须完整设置」，缺一项就不执行。缺掩码的典型表现是读回来仍是旧 IP。→ IP3")
    L.append("")
    L.append("第 4 步：使能方式对不对")
    L.append("  SIP 用沿，GIP 触点或沿都行。触点会让 SIP 每个扫描都写一次永久性存储器。→ IP4")
    L.append("")
    L.append("第 5 步：现象是不是必然的")
    L.append("  改完 IP 立刻掉线是必然的——地址变了，原来那条连接当然断。")
    L.append("  把它当成故障，就会去查一个不存在的问题。→ IP5")
    L.append("")
    L.append("五步都对、现象还在时：只报判不了。指令有没有真的执行、新 IP 有没有冲突、")
    L.append("网段对不对，离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = "设备,固件版本,软件版本,系统块IP固定,用的指令,三项设全,使能方式,现象,结论,备注"

_DEMO = """1号机,V2.0及以上,V2.0及以上,已取消,SIP,三项都设了,上升沿,IP改成功,正常,
2号机,V2.0及以上,V2.0及以上,勾着,SIP,三项都设了,上升沿,读回来还是旧IP,有问题,IP2 勾没取消
3号机,V2.0及以上,V2.0及以上,已取消,SIP,缺掩码,上升沿,读回来还是旧IP,有问题,IP3 缺掩码
4号机,V2.0及以上,V2.0及以上,已取消,SIP,缺网关,上升沿,指令变红,有问题,IP3 缺网关
5号机,V1.x,V2.0及以上,已取消,SIP,三项都设了,上升沿,,正常,IP1 固件太旧
6号机,V2.0及以上,V1.x,已取消,GIP,三项都设了,上升沿,,正常,IP1 软件太旧
7号机,V2.0及以上,V2.0及以上,已取消,SIP,三项都设了,触点,IP改成功,正常,IP4 用了触点
8号机,V2.0及以上,V2.0及以上,已取消,SIP,三项都设了,上升沿,改完软件掉线了,有问题,IP5 掉线不是故障
9号机,V2.0及以上,V2.0及以上,已取消,GIP,三项都设了,触点,读到IP,正常,
10号机,V2.0及以上,V2.0及以上,不确定,SIP,三项都设了,上升沿,读回来还是旧IP,有问题,判不了：勾没勾不知道
11号机,不确定,V2.0及以上,已取消,SIP,三项都设了,上升沿,,不确定,判不了：固件版本不知道
12号机,V2.0及以上,V2.0及以上,已取消,不确定,三项都设了,上升沿,,不确定,判不了：不知道走的是哪条
13号机,V2.0及以上,V2.0及以上,已取消,SIP,不确定,上升沿,读回来还是旧IP,有问题,判不了：三项缺哪项不知道
,V2.0及以上,V2.0及以上,已取消,SIP,三项都设了,上升沿,,正常,IP0 设备名空着
15号机,V2.0及以上,V2.0及以上,已取消,SIP,三项都没设,触点,读回来还是旧IP,正常,IP3+IP4+IP6
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="用程序读写 IP 的前置条件核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条指令、那个勾、三项、使能、掉线、七条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本改 IP 表 CSV")

    p_chk = sub.add_parser("check", help="核对一张改 IP 表 CSV")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "paths":
        print(_paths_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_text())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind, stats = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "stats": stats,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, stats, rows))

    if findings:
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
