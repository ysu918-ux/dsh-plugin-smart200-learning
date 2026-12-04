#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""download_upload_check.py —— 下载与上传：块是分开勾的、系统块不下不生效。

离线只读。读一张现场表（CSV），判「离线编译没红叉、一点下载就报编译错误 /
IP 改了下载完还是原来的 / 上传上来只剩一个主程序」这条链断在哪一环。

唯一依据：官方《以太网口下载程序》
productportal/.../Microwin/Getting_started/Download_program.html（2026-01-30）。

用法：
  python scripts/download_upload_check.py map
  python scripts/download_upload_check.py paths
  python scripts/download_upload_check.py demo
  python scripts/download_upload_check.py check 下载表.csv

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
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

SW_V2 = "V2.8及以下"
SW_V3 = "V3.0及以上"
SW_UNK = "不确定"
SWS = (SW_V2, SW_V3, SW_UNK)

FW_V2 = "V2.x及以下"
FW_V3 = "V3.0及以上"
FW_UNK = "不确定"
FWS = (FW_V2, FW_V3, FW_UNK)

CT_OK = "与实际一致"
CT_BAD = "与实际不符"
CT_UNK = "不确定"
CTS = (CT_OK, CT_BAD, CT_UNK)

BLK_ALL = "三个块都下"
BLK_PROG = "只下程序块"
BLK_PDB = "程序块加数据块"
BLK_SYS = "只下系统块"
BLK_UNK = "不确定"
BLKS = (BLK_ALL, BLK_PROG, BLK_PDB, BLK_SYS, BLK_UNK)

CH_YES = "改了"
CH_NO = "没改"
CH_UNK = "不确定"
CHS = (CH_YES, CH_NO, CH_UNK)

LK_OK = "常亮"
LK_BAD = "不亮或闪"
LK_UNK = "不确定"
LKS = (LK_OK, LK_BAD, LK_UNK)

RS_RUN = "RUN"
RS_STOP = "STOP"
RS_UNK = "不确定"
RSS = (RS_RUN, RS_STOP, RS_UNK)

SRC_OWN = "自己编的工程"
SRC_UP = "从CPU上传的"
SRC_UNK = "不确定"
SRCS = (SRC_OWN, SRC_UP, SRC_UNK)

RES_OK = "下载成功"
RES_COMP = "编译错误"
RES_CONN = "连接失败"
RES_TYPE = "CPU类型不符"
RES_NOTYET = "还没试"
RES_UNK = "不确定"
RESULTS = (RES_OK, RES_COMP, RES_CONN, RES_TYPE, RES_NOTYET, RES_UNK)

VERDICTS = ("正常", "有风险", "不确定")

MAX_EDGES = 1024          # P 与 N 合计的指令资源
DEFAULT_IP = "192.168.2.1"  # 官方：CPU 预置 IP

CHECK_CODES = tuple(f"DN{i}" for i in range(10))
# DN7 判的是「这一下会停机」，官方本来就会提示切 STOP，是提醒不是缺陷，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["DN7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "DN0": "认不出 / 填错（软件、固件、CPU 类型、块、改动、IP、灯、P/N 个数、CPU 状态、程序来源、结果、结论）",
    "DN1": "软件代次与 CPU 固件配不上（V2.8 软件连不上 V3.0 CPU，V3 软件连不上 V2.x）",
    "DN2": "系统块里选的 CPU 类型与实际不符，且这次要下系统块",
    "DN3": "改了系统块里的设置，却没勾系统块",
    "DN4": "编程设备与 CPU 不在同一网段，或编程设备 IP 最后一段是 0 / 255",
    "DN5": "LINK 灯不常亮（以太网没连上）",
    "DN6": "P/N 指令数超过 1024（编译通过但下载报错）",
    "DN7": "下载时 CPU 在 RUN（会被切到 STOP，现场会停）",
    "DN8": "用从 CPU 上传的程序继续开发（官方明确不推荐）",
    "DN9": "结论写正常，但这一行有原因、或结果不是「下载成功」",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不启动 Micro/WIN SMART、不读工程、不连 CPU、不下载",
    "1024 之外的资源上限官方这一页只举了 P/N 一例，不判别的资源",
    "只下程序块时数据块初值会怎样官方这一页未写，不判",
    "上传到底缺了哪些内容官方只给定性，不列清单",
    "CPU 侧 IP 最后一段是否合法官方这一页没单独说，不判",
    "IP 是否与网络里其它设备重复离线看不到，不判",
    "网线、交换机、防火墙、网卡驱动不判",
    "三查都对、结果却不对时不出结论，只报判不了",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "工程", "工程名"),
    "sw": ("sw", "软件版本", "编程软件版本", "软件", "版本"),
    "fw": ("fw", "CPU固件", "固件版本", "固件", "CPU版本"),
    "cputype": ("cputype", "系统块CPU类型", "CPU类型", "系统块里的CPU", "选的CPU"),
    "blocks": ("blocks", "要下载的块", "下载的块", "勾了哪些块", "下载范围"),
    "changed": ("changed", "改了系统块设置", "改了系统块", "系统块改动", "改没改"),
    "devip": ("devip", "编程设备IP", "电脑IP", "本机IP", "编程设备地址"),
    "cpuip": ("cpuip", "CPU的IP", "CPU IP", "PLC的IP", "CPU地址"),
    "link": ("link", "LINK灯", "LINK", "以太网灯", "灯"),
    "edges": ("edges", "P/N指令数", "PN指令数", "上升沿下降沿个数", "边沿个数"),
    "runstate": ("runstate", "下载时CPU状态", "CPU状态", "下载时状态", "运行状态"),
    "src": ("src", "程序来源", "程序哪来的", "来源"),
    "result": ("result", "结果", "实际结果", "现象"),
    "verdict": ("verdict", "结论", "判断", "诊断结论"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper()


def _unk(t: str) -> bool:
    return t in ("不确定", "未知", "不知道", "?", "？")


# ---------------------------------------------------------------- 解析
def parse_sw(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "软件版本为空"
    if _unk(t):
        return SW_UNK, None
    # 「以下」先判：「V3.0以下」里也含 3.0
    if "以下" in t or "低于" in t or "不到" in t or "小于" in t or "旧" in t:
        return SW_V2, None
    if "及以上" in t or "以上" in t or "满足" in t:
        return SW_V3, None
    if "V3" in t or "3.0" in t or "3.1" in t or "3.2" in t or "3.3" in t:
        return SW_V3, None
    if "V2" in t or "2." in t:
        return SW_V2, None
    return None, f"软件版本「{raw}」认不出（V2.8及以下 / V3.0及以上）"


def parse_fw(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "CPU固件为空"
    if _unk(t):
        return FW_UNK, None
    if "以下" in t or "低于" in t or "不到" in t or "小于" in t or "旧" in t:
        return FW_V2, None
    if "及以上" in t or "以上" in t or "满足" in t:
        return FW_V3, None
    if "V3" in t or "3.0" in t or "3.1" in t or "3.2" in t or "3.3" in t:
        return FW_V3, None
    if "V2" in t or "2." in t:
        return FW_V2, None
    return None, f"CPU固件「{raw}」认不出（V2.x及以下 / V3.0及以上）"


def parse_cputype(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "系统块CPU类型为空"
    if _unk(t):
        return CT_UNK, None
    # 否定先判：「与实际不符」里含「一致」吗？不含，但「不一致」含
    if "不符" in t or "不一致" in t or "不一样" in t or "错" in t:
        return CT_BAD, None
    if "一致" in t or "一样" in t or "对得上" in t:
        return CT_OK, None
    return None, f"系统块CPU类型「{raw}」认不出（与实际一致 / 与实际不符）"


def parse_blocks(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "要下载的块为空"
    if _unk(t):
        return BLK_UNK, None
    if "都下" in t or "三个" in t or "全下" in t or "全都" in t:
        return BLK_ALL, None
    # 数据块先于程序块：「程序块加数据块」两个词都有
    if "数据块" in t:
        return BLK_PDB, None
    if "程序块" in t or "只下程序" in t:
        return BLK_PROG, None
    if "系统块" in t:
        return BLK_SYS, None
    return None, (f"要下载的块「{raw}」认不出（三个块都下 / 只下程序块 / "
                  f"程序块加数据块 / 只下系统块）")


def parse_changed(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "改了系统块设置为空"
    if _unk(t):
        return CH_UNK, None
    if "没改" in t or "没有改" in t or "未改" in t or "没动" in t:
        return CH_NO, None
    if "改了" in t or "改过" in t or "动过" in t or "有改" in t:
        return CH_YES, None
    return None, f"改了系统块设置「{raw}」认不出（改了 / 没改）"


def parse_ip(text: str | None) -> tuple[list[int] | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "IP为空"
    if _unk(t):
        return None, "IP为空"
    parts = t.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return None, f"IP「{raw}」不是四段点分地址"
    nums = [int(p) for p in parts]
    if any(n > 255 for n in nums):
        return None, f"IP「{raw}」里有超过 255 的段"
    return nums, None


def parse_link(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "LINK灯为空"
    if _unk(t):
        return LK_UNK, None
    # 不亮先判：「不亮或闪」里含「亮」
    if "不亮" in t or "闪" in t or "灭" in t or "不常亮" in t:
        return LK_BAD, None
    if "常亮" in t or "亮" in t:
        return LK_OK, None
    return None, f"LINK灯「{raw}」认不出（常亮 / 不亮或闪）"


def parse_edges(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "").replace(",", "")
    if not t:
        return None, "P/N指令数为空"
    if _unk(t) or "不涉及" in t or "没数" in t or "没数过" in t:
        return None, "P/N指令数为空"
    m = re.search(r"\d+", t)
    if not m:
        return None, f"P/N指令数「{raw}」里没有数字"
    return int(m.group(0)), None


def parse_runstate(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "下载时CPU状态为空"
    if _unk(t):
        return RS_UNK, None
    # STOP 先判：它不含 RUN 子串，但「RUN/STOP」这种写法两个都有
    if "STOP" in t or "停机" in t or "停止" in t or "停下" in t:
        return RS_STOP, None
    if "RUN" in t or "运行" in t or "在跑" in t:
        return RS_RUN, None
    return None, f"下载时CPU状态「{raw}」认不出（RUN / STOP）"


def parse_src(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "程序来源为空"
    if _unk(t):
        return SRC_UNK, None
    if "上传" in t or "从CPU" in t or "从PLC" in t or "读回来" in t:
        return SRC_UP, None
    if "自己" in t or "自编" in t or "新编" in t or "我写" in t or "原工程" in t:
        return SRC_OWN, None
    return None, f"程序来源「{raw}」认不出（自己编的工程 / 从CPU上传的）"


def parse_result(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结果为空"
    if _unk(t):
        return RES_UNK, None
    if "还没试" in t or "没试" in t or "没做过" in t or "还没做" in t:
        return RES_NOTYET, None
    # CPU类型不符先判：「不符」与「连接失败」都可能出现
    if "类型不符" in t or "CPU类型" in t or "型号不符" in t:
        return RES_TYPE, None
    if "编译" in t and ("错" in t or "报错" in t):
        return RES_COMP, None
    if "连接失败" in t or "连不上" in t or "通信失败" in t or "连不通" in t:
        return RES_CONN, None
    if "下载成功" in t or "成功" in t or "下进去了" in t or "正常" in t:
        return RES_OK, None
    if "报错" in t or "错误" in t:
        return RES_COMP, None
    return None, (f"结果「{raw}」认不出（下载成功 / 编译错误 / 连接失败 / "
                  f"CPU类型不符 / 还没试）")


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if t in ("正常", "OK", "没问题", "已解决"):
        return "正常", None
    if "判不了" in t or _unk(t):
        return "不确定", None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有风险" in t or "有问题" in t or "异常" in t:
        return "有风险", None
    if "正常" in t:
        return "正常", None
    return None, f"结论「{raw}」认不出（正常 / 有风险 / 不确定）"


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
    header = reader[0]
    pos = _pick(header)
    need = ("obj", "sw", "blocks", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "sw": "软件版本", "blocks": "要下载的块",
              "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_obj"] = _s(r.get("obj")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    return f"第 {r['_row']} 行（{r.get('_obj') or '?'}）"


def _add(findings: list, code: str, where: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": sev or SEVERITY[code]})


def _has_sys(blocks: str) -> bool:
    return blocks in (BLK_ALL, BLK_SYS)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- DN0 认不出：结论是必需的，空着也算
        if verdict is None:
            _add(findings, "DN0", where, verdict_err or "认不出")
            continue

        sw, sw_err = parse_sw(r.get("sw"))
        fw, fw_err = parse_fw(r.get("fw"))
        cputype, ct_err = parse_cputype(r.get("cputype"))
        blocks, blk_err = parse_blocks(r.get("blocks"))
        changed, ch_err = parse_changed(r.get("changed"))
        devip, dev_err = parse_ip(r.get("devip"))
        cpuip, cpu_err = parse_ip(r.get("cpuip"))
        link, lk_err = parse_link(r.get("link"))
        edges, ed_err = parse_edges(r.get("edges"))
        runstate, rs_err = parse_runstate(r.get("runstate"))
        src, src_err = parse_src(r.get("src"))
        result, result_err = parse_result(r.get("result"))

        # 列里填了认不出的词也归 DN0；空着不算填错
        bad = None
        for msg in (sw_err, fw_err, ct_err, blk_err, ch_err, dev_err, cpu_err,
                    lk_err, ed_err, rs_err, src_err, result_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # DN0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "DN0", where, bad)
            continue

        before = len(findings)
        blind_before = len(blind)

        # ---- DN1 软件代次与固件
        dn1 = False
        if sw is None or sw == SW_UNK or fw is None or fw == FW_UNK:
            blind.append(f"{where}：软件版本或 CPU 固件填的是「不确定」或没填，"
                         f"判不出这两者能不能连上")
        elif sw == SW_V2 and fw == FW_V3:
            dn1 = True
            _add(findings, "DN1", where,
                 "装的是 V2.8 及以下的软件，现场是 V3.0 及以上的 CPU。官方原话："
                 "「STEP7-Micro/WIN SMART V2.8 能够连接到 2.8 及更早版本的 CPU，"
                 "STEP7-Micro/WIN SMART V3 只能连接到 3.0 及其以上版本的 CPU。」"
                 "这不是配置问题，换 V3 软件，没有第二个办法——"
                 "后面的网段、灯、防火墙都不用查了")
        elif sw == SW_V3 and fw == FW_V2:
            dn1 = True
            _add(findings, "DN1", where,
                 "装的是 V3 的软件，现场是 V2.x 的 CPU。官方原话：「STEP7-Micro/WIN "
                 "SMART V2.8 能够连接到 2.8 及更早版本的 CPU，STEP7-Micro/WIN SMART "
                 "V3 只能连接到 3.0 及其以上版本的 CPU。」V3 软件连不上 V2.x，"
                 "要么换 V2.8 软件，要么先升 CPU 固件")

        if not dn1:
            # ---- DN2 系统块里的 CPU 类型
            if cputype is None or cputype == CT_UNK:
                blind.append(f"{where}：系统块里的 CPU 类型填的是「不确定」或没填，"
                             f"判不出与现场这台是否一致")
            elif cputype == CT_BAD and blocks is not None and _has_sys(blocks):
                _add(findings, "DN2", where,
                     "系统块里选的 CPU 类型与现场这台不一致，而这次要下系统块。"
                     "官方原话：「若下载系统块，注意用户项目系统块中的 CPU 类型是否与"
                     "实际 CPU 类型相符合，若不符合则会报错。」"
                     "先改成实际型号再下，否则系统块下不进去")

            # ---- DN3 改了系统块却没勾
            if changed is None or changed == CH_UNK:
                blind.append(f"{where}：改没改系统块里的设置填的是「不确定」或没填，"
                             f"判不出这次有没有需要系统块带下去的东西")
            elif blocks is None or blocks == BLK_UNK:
                blind.append(f"{where}：要下载的块填的是「不确定」或没填，"
                             f"判不出这次勾没勾系统块")
            elif changed == CH_YES and not _has_sys(blocks):
                _add(findings, "DN3", where,
                     "系统块里的设置改了（IP / 保持范围 / 安全 / 通信写入限制都算），"
                     "但这次没勾系统块。官方原话：「由于系统块是用户创建的项目的一部分，"
                     "所以只有将系统块下载至 CPU 时，IP 地址修改才能够生效。」"
                     "只下程序块，这些设置一个都不会变——"
                     "想只改设置的话，单勾系统块就够了，不必重下程序")

            # ---- DN4 网段
            if devip is None or cpuip is None:
                blind.append(f"{where}：编程设备或 CPU 的 IP 没填或填了「不确定」，"
                             f"判不出两者在不在同一网段")
            elif devip[:3] != cpuip[:3]:
                _add(findings, "DN4", where,
                     f"编程设备 {'.'.join(map(str, devip))} 与 CPU "
                     f"{'.'.join(map(str, cpuip))} 不在同一网段。官方口径："
                     f"「网络 ID 为 IP 地址的前三个八位字节」「IP 地址的前三个字节必须"
                     f"同 CPU 的 IP 地址一致」——前三个八位字节不同就是不同网段，"
                     f"两边 ping 都不通，看着像设备坏了。CPU 预置 IP 是 {DEFAULT_IP}")
            elif devip[3] in (0, 255):
                _add(findings, "DN4", where,
                     f"编程设备 IP 的最后一段是 {devip[3]}。官方原话：「后一个字节应在"
                     f" \"1-254\" 之间（避免 0 和 255）」——0 是网络号、255 是广播地址，"
                     f"这两个地址不能给网卡用")

            # ---- DN5 LINK 灯
            if link is None or link == LK_UNK:
                blind.append(f"{where}：LINK 灯的状态填的是「不确定」或没填，"
                             f"判不出以太网到底连上没有")
            elif link == LK_BAD:
                _add(findings, "DN5", where,
                     "LINK 灯不常亮。官方原话：「在 CPU 本体左上角以太网接口处有"
                     "『以太网状态』指示灯 『LINK』，此灯常亮表示以太网连接成功。」"
                     "灯不常亮就是物理层没通，先查线与口，别查 IP。"
                     "如果这一行的结果写的是下载成功，说明灯的状态记错了，先核对再往下查")

            # ---- DN6 P/N 指令数
            if edges is None:
                blind.append(f"{where}：P/N 指令数填的是「不确定」或没填，"
                             f"判不出有没有超过 1024")
            elif edges > MAX_EDGES:
                _add(findings, "DN6", where,
                     f"P/N 指令数 {edges} 超过 1024。官方原话：「S7-200 SMART CPU 只有"
                     f"1024个上升沿P或下降沿捕捉N指令资源，如果用户在程序中使用了超过"
                     f"1024个，就会遇到该错误提示。」——注意是 P 与 N 合起来 1024，"
                     f"不是各 1024；而且离线编译不查这一项，所以「编译没红叉、下载报"
                     f"编译错误」就是它。减掉用不上的边沿触点，或把边沿改成程序里的"
                     f"上升沿检测（如 SM0.0 与上一周期状态比较）")

            # ---- DN7 下载时 CPU 在 RUN
            if runstate is None or runstate == RS_UNK:
                blind.append(f"{where}：下载时 CPU 的状态填的是「不确定」或没填，"
                             f"判不出这一下会不会停机")
            elif runstate == RS_RUN:
                _add(findings, "DN7", where,
                     "下载时 CPU 在 RUN。官方原话：「如果 CPU 在运行状态，Micro/WIN "
                     "SMART 会弹出提示对话框，提示将 CPU 切换到 STOP 模式，点击"
                     "『YES』。」——这不是配错了，是下载本来就会停机。"
                     "现场先确认这一下停得起，再点 YES",
                     sev="WARN")

            # ---- DN8 用上传的程序
            if src is None or src == SRC_UNK:
                blind.append(f"{where}：程序来源填的是「不确定」或没填，"
                             f"判不出这套程序是自己编的还是从 CPU 上传的")
            elif src == SRC_UP:
                _add(findings, "DN8", where,
                     "这套程序是从 CPU 上传的，而且打算接着用。官方原话："
                     "「为了保证程序的完整有效，建议备份源程序，因为即使可以上传程序，"
                     "也有程序上传不完整的的风险，如非特殊情况，不推荐使用上传的程序。」"
                     "——上传会成功，但可能不完整，所以「能编译、能下载」不等于"
                     "「这就是原来的程序」。拿它当基线继续改，风险在这一步埋下、"
                     "很久以后才发作")

        # ---- 结果本身
        bad_result = result in (RES_COMP, RES_CONN, RES_TYPE, RES_NOTYET)
        if result is None or result == RES_UNK:
            blind.append(f"{where}：结果填的是「不确定」或没填，判不出这件事到底成没成")
        elif result == RES_NOTYET:
            blind.append(f"{where}：结果填的是「还没试」，前面的条件能核对，"
                         f"但成不成还没验证过")
        elif result == RES_TYPE and cputype == CT_OK:
            blind.append(f"{where}：结果写的是「CPU类型不符」，可系统块里的类型写的是"
                         f"「与实际一致」——表里这两处对不上，先核对哪一处记错了")
        elif bad_result and len(findings) == before and len(blind) == blind_before:
            blind.append(f"{where}：结果是「{result}」，但表里填的条件都对——"
                         f"说明断在表没问到的环节（1024 之外的资源上限、工程里的库与"
                         f"向导分配、CPU 侧的运行状态、防火墙与网卡驱动），"
                         f"这些表里没有列，判不了")

        # ---- DN9 对账
        if verdict == "正常" and (len(findings) > before or bad_result):
            _add(findings, "DN9", where,
                 "结论写的是「正常」，但这一行要么有上面列出的原因，"
                 "要么结果不是「下载成功」。先把结论改成有风险再往下查")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这张表填的这一条链是通的：")
        out.append("  软件与 CPU 固件代次对得上；系统块里的 CPU 类型与实际一致；"
                   "改了设置就勾了系统块；")
        out.append("  编程设备与 CPU 同网段、LINK 灯常亮；P/N 指令数不超过 1024；"
                   "程序是自己编的。")
        out.append("  注意这只是说表里填的对得上：1024 之外的资源上限、"
                   "上传具体缺什么，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("下载与上传：三个块分开勾、系统块不下不生效、编译过了下载也可能报错，十条码")
    L.append("")
    L.append("依据：官方《以太网口下载程序》"
             "productportal/.../Microwin/Getting_started/Download_program.html（2026-01-30）")
    L.append("")
    L.append("一、这条链上的三个块")
    L.append("  程序块：主程序 / 子程序 / 中断程序；不勾还是老的")
    L.append("  数据块：数据块里的初值；不勾初值不更新")
    L.append("  系统块：CPU 类型、IP、保持范围、安全、通信写入限制；不勾全都不生效")
    L.append("  只改设置时单勾系统块就够，不必重下程序")
    L.append("")
    L.append("二、软件代次是硬边界")
    L.append("  官方：V2.8 软件连 2.8 及更早的 CPU，V3 软件只连 3.0 及其以上")
    L.append("  两个版本可以装在同一台电脑上，但连谁由代次定，不由新旧定")
    L.append("  同时只能有一个 Micro/WIN SMART 连一台 CPU")
    L.append("")
    L.append("三、系统块不下载就不生效")
    L.append("  官方：只有将系统块下载至 CPU 时，IP 地址修改才能够生效")
    L.append("  同理适用于保持范围、安全级别、通信写入限制、系统块里的 CPU 类型")
    L.append("")
    L.append("四、下载不成功的三查")
    L.append("  1 LINK 灯常亮 = 以太网连接成功")
    L.append("  2 编程设备与 CPU 同网段：网络 ID 是 IP 前三个八位字节")
    L.append("    最后一段 1-254，避免 0 与 255；CPU 预置 IP 192.168.2.1")
    L.append("  3 系统块里的 CPU 类型与实际相符，否则下载系统块会报错")
    L.append("")
    L.append("五、编译通过但下载报错：超出 CPU 资源")
    L.append("  官方：CPU 只有 1024 个上升沿 P 或下降沿捕捉 N 指令资源")
    L.append("  是 P 与 N 合起来 1024，不是各 1024")
    L.append("  离线编译不查这一项，所以「编译没红叉、下载报编译错误」就是它")
    L.append("  官方只举了这一例，别的资源上限本包不判")
    L.append("")
    L.append("六、上传可能不完整")
    L.append("  「只看到主程序」多半是别的块没打开，双击程序块文件夹即可")
    L.append("  官方：即使可以上传程序，也有程序上传不完整的风险，不推荐使用上传的程序")
    L.append("")
    L.append("七、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("八、判定先后")
    L.append("  DN0 -> DN1 -> DN2 -> DN3 -> DN4 -> DN5 -> DN6 -> DN7 -> DN8 -> DN9")
    L.append("  DN1 命中后后面的码不再判：连都连不上，谈勾哪个块没有意义。")
    L.append("  DN2 只在要下系统块时判；DN2 与 DN3 互斥（一个要求勾了，一个要求没勾）。")
    L.append("")
    L.append("九、表要哪些列")
    L.append("  设备、软件版本、CPU固件、系统块CPU类型、要下载的块、改了系统块设置、")
    L.append("  编程设备IP、CPU的IP、LINK灯、P/N指令数、下载时CPU状态、程序来源、结果、结论、备注")
    L.append("  必需：设备、软件版本、要下载的块、结论。其余按情况填，填了才判。")
    L.append("  软件版本写「V2.8及以下 / V3.0及以上」；CPU固件写「V2.x及以下 / V3.0及以上」；")
    L.append("  系统块CPU类型写「与实际一致 / 与实际不符」；")
    L.append("  要下载的块写「三个块都下 / 只下程序块 / 程序块加数据块 / 只下系统块」；")
    L.append("  改了系统块设置写「改了 / 没改」；LINK灯写「常亮 / 不亮或闪」；")
    L.append("  下载时CPU状态写「RUN / STOP」；程序来源写「自己编的工程 / 从CPU上传的」；")
    L.append("  结果写「下载成功 / 编译错误 / 连接失败 / CPU类型不符 / 还没试」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("下载不成功的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先确认软件代次")
    L.append("  V2.8 软件连不上 3.0 的 CPU，V3 软件连不上 2.x 的 CPU。")
    L.append("  能排除：版本装错这一类，以及后面所有「查网段查灯」的无效劳动。")
    L.append("")
    L.append("二、再确认 LINK 灯与同网段")
    L.append("  灯常亮才是物理层通了；前三个八位字节相同才是同一网段。")
    L.append("  能排除：网线、口、IP 配错这一类。")
    L.append("")
    L.append("三、确认系统块里的 CPU 类型")
    L.append("  类型与实际不符时，下载系统块会直接报错。")
    L.append("  能排除：下系统块时那句「CPU 类型不符」。")
    L.append("")
    L.append("四、确认这次勾了哪几个块")
    L.append("  改过的设置都在系统块里，不勾就不生效。")
    L.append("  能排除：IP 改了没变、保持范围改了没变这一类。")
    L.append("")
    L.append("五、编译没红叉却报编译错误，就数 P/N")
    L.append("  官方：P 与 N 合计 1024 个，超了下载就终止。")
    L.append("  能排除：资源超限这一类。")
    L.append("")
    L.append("顺序为什么不能反：第一步判「这两台能不能说话」，第二步到第三步判「线通不通、"
             "类型对不对」，")
    L.append("第四步判「该带的东西带没带下去」，第五步才轮到资源。")
    L.append("前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,软件版本,CPU固件,系统块CPU类型,要下载的块,改了系统块设置,"
                "编程设备IP,CPU的IP,LINK灯,P/N指令数,下载时CPU状态,程序来源,"
                "结果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    S2, S3 = "V2.8及以下", "V3.0及以上"
    F2, F3 = "V2.x及以下", "V3.0及以上"
    C_OK, C_BAD = "与实际一致", "与实际不符"
    B_ALL, B_PROG, B_PDB, B_SYS = "三个块都下", "只下程序块", "程序块加数据块", "只下系统块"
    K_YES, K_NO = "改了", "没改"
    L_OK, L_BAD = "常亮", "不亮或闪"
    R_RUN, R_STOP = "RUN", "STOP"
    P_OWN, P_UP = "自己编的工程", "从CPU上传的"
    E_OK, E_COMP, E_CONN = "下载成功", "编译错误", "连接失败"
    E_NY = "还没试"

    def add(obj, sw, fw, ct, blk, ch, dev, cpu, lk, edges, rs, src,
            result, verdict, note):
        R.append([obj, sw, fw, ct, blk, ch, dev, cpu, lk, edges, rs, src,
                  result, verdict, note])

    # ---- 干净行（三行）
    add("设备A", S3, F3, C_OK, B_ALL, K_YES, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_OK, "正常", "改了 IP，三个块都下")
    add("设备B", S2, F2, C_OK, B_PROG, K_NO, "192.168.2.50", "192.168.2.1",
        L_OK, "200", R_STOP, P_OWN, E_OK, "正常", "V2.8 软件配 V2.x CPU")
    add("设备C", S3, F3, C_OK, B_PDB, K_NO, "192.168.2.10", "192.168.2.1",
        L_OK, "1024", R_STOP, P_OWN, E_OK, "正常", "P/N 正好 1024，不超")

    # ---- DN0 认不出（三行）
    add("设备D", "新版本", F3, C_OK, B_ALL, K_YES, "192.168.2.100",
        "192.168.2.1", L_OK, "300", R_STOP, P_OWN, E_OK, "有风险",
        "DN0：软件版本认不出")
    add("设备E", S3, F3, C_OK, "随便下", K_YES, "192.168.2.100",
        "192.168.2.1", L_OK, "300", R_STOP, P_OWN, E_OK, "有风险",
        "DN0：要下载的块认不出")
    add("设备F", S3, F3, C_OK, B_ALL, K_YES, "192.168.2.100",
        "192.168.2.1", L_OK, "很多", R_STOP, P_OWN, E_OK, "有风险",
        "DN0：P/N 指令数里没有数字")

    # ---- DN1 代次配不上（两行）
    add("设备G", S2, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_CONN, "有风险", "DN1：V2.8 软件连 3.0 CPU")
    add("设备H", S3, F2, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_CONN, "有风险", "DN1：V3 软件连 2.x CPU")

    # ---- DN2 系统块 CPU 类型不符（两行）
    add("设备I", S3, F3, C_BAD, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, "CPU类型不符", "有风险", "DN2：三个块都下")
    add("设备J", S3, F3, C_BAD, B_SYS, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, "CPU类型不符", "有风险", "DN2：只下系统块也算")

    # ---- DN3 改了却没勾系统块（两行）
    add("设备K", S3, F3, C_OK, B_PROG, K_YES, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_OK, "有风险", "DN3：改了 IP 只下程序块")
    add("设备L", S3, F3, C_OK, B_PDB, K_YES, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_OK, "有风险", "DN3：加了数据块也不行")

    # ---- DN4 网段（两行）
    add("设备M", S3, F3, C_OK, B_ALL, K_NO, "192.168.3.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_CONN, "有风险", "DN4：第三段不同")
    add("设备N", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.255", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_CONN, "有风险", "DN4：最后一段 255")

    # ---- DN5 LINK 灯（两行）
    add("设备O", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_BAD, "300", R_STOP, P_OWN, E_CONN, "有风险", "DN5：灯不亮还查 IP")
    add("设备P", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_BAD, "300", R_STOP, P_OWN, E_OK, "有风险", "DN5：灯不亮却写下载成功")

    # ---- DN6 P/N 超 1024（两行）
    add("设备Q", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "1500", R_STOP, P_OWN, E_COMP, "有风险", "DN6：编译没红叉下载报错")
    add("设备R", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "1025", R_STOP, P_OWN, E_COMP, "有风险", "DN6：只超一个也不行")

    # ---- DN7 下载时 RUN（两行）
    add("设备S", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_RUN, P_OWN, E_OK, "有风险", "DN7：会停机，现场要知道")
    add("设备T", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_RUN, P_OWN, E_OK, "正常", "DN7+DN9：会停机还说正常")

    # ---- DN8 用上传的程序（两行）
    add("设备U", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_UP, E_OK, "有风险", "DN8：上传上来当基线")
    add("设备V", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_UP, E_COMP, "有风险", "DN8：上传的改完编译错")

    # ---- DN9 结论写正常但有原因（两行）
    add("设备W", S3, F3, C_BAD, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, "CPU类型不符", "正常", "DN2+DN9：类型不符还说正常")
    add("设备X", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "1500", R_STOP, P_OWN, E_COMP, "正常", "DN6+DN9：报编译错还说正常")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", F3, C_OK, B_ALL, K_NO, "192.168.2.100",
        "192.168.2.1", L_OK, "300", R_STOP, P_OWN, E_OK, "有风险", "软件版本不确定")
    add("设备Z", S3, F3, C_OK, B_ALL, K_NO, "", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_OK, "有风险", "编程设备 IP 没填")
    add("设备AA", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        "不确定", "300", R_STOP, P_OWN, E_OK, "有风险", "LINK 灯不确定")
    add("设备AB", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "不确定", R_STOP, P_OWN, E_OK, "有风险", "P/N 个数不确定")
    add("设备AC", S3, F3, C_OK, B_ALL, K_NO, "192.168.2.100", "192.168.2.1",
        L_OK, "300", R_STOP, P_OWN, E_NY, "有风险", "还没试")
    return R


def _demo_csv() -> str:
    buf = io.StringIO()
    buf.write(_DEMO_HEADER + "\n")
    for row in _demo_rows():
        buf.write(",".join(row) + "\n")
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="下载与上传：块是分开勾的、系统块不下不生效的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三个块、代次边界、三查、1024 个 P/N、十条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场下载表")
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
        sys.stdout.write(_demo_csv())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, rows))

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
