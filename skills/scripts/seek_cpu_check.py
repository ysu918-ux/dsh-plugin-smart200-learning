#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""seek_cpu_check.py —— 下载时搜索不到 CPU：以太网口六道闸门、RS485 口四个前提。

离线只读。读一张现场排查表（CSV），判「昨天还能下，今天搜不到了」这条链断在哪一环。

唯一依据：官方《搜索不到CPU怎么办》
Microwin/Getting_started/Cannot_seek_plc.html（2024-01-10）。

用法：
  python scripts/seek_cpu_check.py map
  python scripts/seek_cpu_check.py paths
  python scripts/seek_cpu_check.py calc --pc 192.168.0.10 --cpu 192.168.2.1
  python scripts/seek_cpu_check.py demo
  python scripts/seek_cpu_check.py check 排查表.csv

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
import ipaddress
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

LINK_ETH = "以太网"
LINK_485 = "RS485"
LINK_UNK = "不确定"
LINKS = (LINK_ETH, LINK_485, LINK_UNK)

VER_OK = "V2.3及以上"
VER_OLD = "V2.3以下"
VER_UNK = "不确定"
VERS = (VER_OK, VER_OLD, VER_UNK)

CABLE_USB = "USB-PPI"
CABLE_OTHER = "非USB-PPI"
CABLE_UNK = "不确定"
CABLES = (CABLE_USB, CABLE_OTHER, CABLE_UNK)

LED_ON = "常亮"
LED_OFF = "不亮"
LED_UNK = "不确定"
LEDS = (LED_ON, LED_OFF, LED_UNK)

SUB_YES = "是"
SUB_NO = "否"
SUB_UNK = "不确定"
SUBS = (SUB_YES, SUB_NO, SUB_UNK)

PING_OK = "通"
PING_FAIL = "不通"
PING_NONE = "没试"
PING_UNK = "不确定"
PINGS = (PING_OK, PING_FAIL, PING_NONE, PING_UNK)

ACC_OK = "已选对网卡"
ACC_BAD = "未选或选错"
ACC_NONE = "没查"
ACC_UNK = "不确定"
ACCS = (ACC_OK, ACC_BAD, ACC_NONE, ACC_UNK)

PROC_RUN = "运行中"
PROC_OFF = "被禁用"
PROC_NONE = "没查"
PROC_UNK = "不确定"
PROCS = (PROC_RUN, PROC_OFF, PROC_NONE, PROC_UNK)

SVC_OK = "已启动"
SVC_OFF = "未启动"
SVC_NONE = "没查"
SVC_UNK = "不确定"
SVCS = (SVC_OK, SVC_OFF, SVC_NONE, SVC_UNK)

RST_YES = "是"
RST_NO = "否"
RST_NA = "不适用"
RST_UNK = "不确定"
RSTS = (RST_YES, RST_NO, RST_NA, RST_UNK)

AV_OFF = "已关"
AV_ON = "未关"
AV_NONE = "没装"
AV_UNK = "不确定"
AVS = (AV_OFF, AV_ON, AV_NONE, AV_UNK)

VERDICTS = ("正常", "有风险", "不确定")

# 官方：CPU 预置 IP
DEFAULT_CPU_IP = "192.168.2.1"
# 官方：RS485 口用 USB-PPI 下载要求的最低版本
MIN_VER = (2, 3)

CHECK_CODES = tuple(f"SK{i}" for i in range(12))
# SK10 判的是 485 链的两个环境准备项，改完不影响「连得上」的判定链，降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["SK10"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "SK0": "认不出 / 填错（连接方式、版本、电缆、LINK 灯、网段、ping、访问点、进程、服务、是否、杀毒）",
    "SK1": "以太网 LINK 灯不亮（物理层没通）",
    "SK2": "编程设备与 CPU 不在同一网段",
    "SK3": "LINK 亮、网段对，但 ping 不通（网线 / 网卡 / CPU 网口）",
    "SK4": "ping 通，但 PG/PC 访问点没选当前网卡（端口无法打开）",
    "SK5": "访问点对，但 PNIOMGR 进程被禁用",
    "SK6": "PNIOMGR 运行中，但 S7DOS HELP SERVICE 没启动",
    "SK7": "485 链编程软件低于 V2.3",
    "SK8": "485 链 CPU 固件低于 V2.3",
    "SK9": "485 链用的不是 USB-PPI 电缆",
    "SK10": "485 链环境项没做（首次安装没重启 / 杀毒软件没关）",
    "SK11": "结论写正常但推出来的原因不是正常",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不连 CPU、不 ping、不读工程、不改电脑设置",
    "交换机、VLAN、跨网段路由导致的搜不到，官方这一页没写，本包不判",
    "官方型号支持表 ST/SR/CR/CRs 四列与订货号对不上，本包不按型号名推端口，只按实际有无以太网口走链",
    "首次安装未重启对以太网口的影响，官方只列在 485 一节，本包不跨节外推",
    "CPU 是否被别的软件占用归 online-troubleshooting.md，本包不判",
    "固件怎么升到 V2.3 归 memcard.md，本包只说「要 V2.3 及以上」",
    "六道闸门都过了仍搜不到，本包没有更细的依据；官方下一步是直接添加 IP，再不行换系统或电脑",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "CPU", "机器"),
    "link": ("link", "连接方式", "端口", "下载口", "通道"),
    "sw": ("sw", "软件版本", "编程软件版本", "软件"),
    "fw": ("fw", "固件版本", "CPU固件", "固件"),
    "cable": ("cable", "编程电缆", "电缆", "电缆型号", "下载线"),
    "led": ("led", "LINK灯", "LINK", "网口灯", "指示灯"),
    "subnet": ("subnet", "同网段", "网段", "同一网段", "同网段吗"),
    "ping": ("ping", "ping结果", "PING", "能否ping通"),
    "access": ("access", "访问点", "PG/PC访问点", "PGPC", "应用程序访问点"),
    "proc": ("proc", "PNIOMGR", "进程", "PNIOMGR进程"),
    "svc": ("svc", "S7DOS服务", "S7DOS", "服务", "S7DOS_HELP_SERVICE"),
    "restart": ("restart", "首次安装已重启", "已重启", "装完重启", "重启"),
    "av": ("av", "杀毒软件", "杀毒", "安全软件"),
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
def parse_link(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "连接方式为空"
    if _unk(t):
        return LINK_UNK, None
    # 485 先判：以太网口那一串词里不会出现 485 / PPI
    if "485" in t or "PPI" in t or "串口" in t or "RS232" in t or "232" in t:
        return LINK_485, None
    if "以太" in t or "ETH" in t or "网口" in t or "网线" in t or "RJ45" in t:
        return LINK_ETH, None
    return None, f"连接方式「{raw}」认不出（以太网 / RS485）"


def parse_ver(text: str | None, label: str) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, f"{label}为空"
    if _unk(t):
        return VER_UNK, None
    # 「以下」先判：「V2.3以下」里也含 2.3，先按数字读会读反
    if "以下" in t or "低于" in t or "不到" in t or "小于" in t or "旧" in t:
        return VER_OLD, None
    if "及以上" in t or "以上" in t or "满足" in t or "够" in t:
        return VER_OK, None
    m = re.search(r"(\d+)[._](\d+)", t)
    if m:
        got = (int(m.group(1)), int(m.group(2)))
        return (VER_OK if got >= MIN_VER else VER_OLD), None
    return None, f"{label}「{raw}」认不出（V2.3及以上 / V2.3以下）"


def parse_cable(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "编程电缆为空"
    if _unk(t):
        return CABLE_UNK, None
    # 否定先判：「非USB-PPI」里含着「USB-PPI」
    if t.startswith("非") or "不支持" in t or "3CB30" in t or "RS232" in t or "232" in t:
        return CABLE_OTHER, None
    if "USB-PPI" in t or "USBP" in t or "3DB30" in t or "USB" in t:
        return CABLE_USB, None
    return None, f"编程电缆「{raw}」认不出（USB-PPI / 非USB-PPI）"


def parse_led(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "LINK 灯为空"
    if _unk(t):
        return LED_UNK, None
    # 否定先判：「不亮」里含着「亮」
    if "不亮" in t or "灭" in t or "OFF" in t or "没亮" in t:
        return LED_OFF, None
    if "常亮" in t or "亮" in t or "ON" in t:
        return LED_ON, None
    return None, f"LINK 灯「{raw}」认不出（常亮 / 不亮）"


def parse_subnet(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "同网段为空"
    if _unk(t):
        return SUB_UNK, None
    # 否定先判：「不同网段」里含着「同网段」
    if "不同" in t or t == "否" or "不在" in t or "NO" in t:
        return SUB_NO, None
    if "同" in t or t == "是" or "在" in t or "YES" in t:
        return SUB_YES, None
    return None, f"同网段「{raw}」认不出（是 / 否）"


def parse_ping(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "ping 结果为空"
    if _unk(t):
        return PING_UNK, None
    if "没试" in t or "没测" in t or "未试" in t or "没PING" in t or "未测" in t:
        return PING_NONE, None
    # 否定先判：「不通」里含着「通」
    if "不通" in t or "失败" in t or "超时" in t or "NO" in t:
        return PING_FAIL, None
    if "通" in t or "OK" in t or "YES" in t:
        return PING_OK, None
    return None, f"ping 结果「{raw}」认不出（通 / 不通 / 没试）"


def parse_access(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "访问点为空"
    if _unk(t):
        return ACC_UNK, None
    if "没查" in t or "未查" in t or "没看" in t or "未看" in t:
        return ACC_NONE, None
    # 否定先判：三种说法里都含「选」
    if "未选" in t or "没选" in t or "选错" in t or "不对" in t or "错了" in t:
        return ACC_BAD, None
    if "选对" in t or "已选" in t or "正确" in t or "对的" in t:
        return ACC_OK, None
    return None, f"访问点「{raw}」认不出（已选对网卡 / 未选或选错 / 没查）"


def parse_proc(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "PNIOMGR 为空"
    if _unk(t):
        return PROC_UNK, None
    if "没查" in t or "未查" in t or "没看" in t or "未看" in t:
        return PROC_NONE, None
    # 否定先判：「被禁用」里含着「用」
    if "禁用" in t or "停用" in t or "没运行" in t or "未运行" in t or "关" in t:
        return PROC_OFF, None
    if "运行" in t or "启动" in t or "正常" in t or "在跑" in t:
        return PROC_RUN, None
    return None, f"PNIOMGR「{raw}」认不出（运行中 / 被禁用 / 没查）"


def parse_svc(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "S7DOS 服务为空"
    if _unk(t):
        return SVC_UNK, None
    if "没查" in t or "未查" in t or "没看" in t or "未看" in t:
        return SVC_NONE, None
    # 否定先判：「未启动」里含着「启动」
    if "未启动" in t or "没启动" in t or "停止" in t or "禁用" in t or "手动" in t:
        return SVC_OFF, None
    if "已启动" in t or "启动" in t or "运行" in t or "自动" in t:
        return SVC_OK, None
    return None, f"S7DOS 服务「{raw}」认不出（已启动 / 未启动 / 没查）"


def parse_yn(text: str | None, label: str) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, f"{label}为空"
    if _unk(t):
        return "不确定", None
    if "不适用" in t or "无关" in t or "没有" in t or "NA" in t:
        return "不适用", None
    if t in ("否", "NO", "N") or "没" in t or "未" in t or "不" in t:
        return "否", None
    if t in ("是", "YES", "Y") or "有" in t or "已" in t:
        return "是", None
    return None, f"{label}「{raw}」认不出（是 / 否）"


def parse_av(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "杀毒软件为空"
    if _unk(t):
        return AV_UNK, None
    if "没装" in t or "未装" in t or "没有" in t:
        return AV_NONE, None
    # 否定先判：「未关」里含着「关」
    if "未关" in t or "没关" in t or "开" in t or "运行" in t:
        return AV_ON, None
    if "已关" in t or "关" in t or "退出" in t:
        return AV_OFF, None
    return None, f"杀毒软件「{raw}」认不出（已关 / 未关 / 没装）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if t in ("正常", "OK", "没问题", "已解决"):
        return "正常", None
    if "不确定" in t or "判不了" in t or _unk(t):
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
    need = ("obj", "link", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "link": "连接方式", "verdict": "结论"}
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


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        link, link_err = parse_link(r.get("link"))
        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- SK0 认不出：连接方式与结论是必需的，空着也算
        if link is None or verdict is None:
            _add(findings, "SK0", where,
                 link_err or verdict_err or "认不出")
            continue

        sw, sw_err = parse_ver(r.get("sw"), "软件版本")
        fw, fw_err = parse_ver(r.get("fw"), "固件版本")
        cable, cable_err = parse_cable(r.get("cable"))
        led, led_err = parse_led(r.get("led"))
        subnet, subnet_err = parse_subnet(r.get("subnet"))
        ping, ping_err = parse_ping(r.get("ping"))
        access, access_err = parse_access(r.get("access"))
        proc, proc_err = parse_proc(r.get("proc"))
        svc, svc_err = parse_svc(r.get("svc"))
        restart, restart_err = parse_yn(r.get("restart"), "首次安装已重启")
        av, av_err = parse_av(r.get("av"))

        # 列里填了认不出的词也归 SK0；空着不算填错（这一条链用不上这一列）
        bad = None
        for msg in (sw_err, fw_err, cable_err, led_err, subnet_err, ping_err,
                    access_err, proc_err, svc_err, restart_err, av_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # SK0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "SK0", where, bad)
            continue

        before = len(findings)

        # ================================================ 以太网链：六道闸门
        if link == LINK_ETH:
            # ---- SK1 LINK 灯
            if led is None or led == LED_UNK:
                blind.append(f"{where}：LINK 灯填的是「不确定」或没填，"
                             f"判不出物理层通没通")
            elif led == LED_OFF:
                _add(findings, "SK1", where,
                     "LINK 灯不亮。官方：以太网接口处的「以太网状态」指示灯 LINK "
                     "常亮表示以太网连接成功。灯不亮就是物理层没通——"
                     "先换网线、换交换机口、换电脑网口，这一步不通，"
                     "后面改 IP、查进程、查服务全是白做")

            # ---- SK2 同网段
            if subnet is None or subnet == SUB_UNK:
                blind.append(f"{where}：同网段填的是「不确定」或没填，"
                             f"判不出是不是网段对不上")
            elif subnet == SUB_NO:
                _add(findings, "SK2", where,
                     "编程设备与 CPU 不在同一网段。官方：编程设备必须与 CPU 在同一网段中，"
                     "S7-200 SMART CPU 预置的 IP 地址为 192.168.2.1。"
                     "新 CPU 出厂就是 192.168.2.1，而工控机网卡常常是 192.168.0.x 或 "
                     "192.168.1.x——第一次连不上八成是这里。同不同网段要用掩码算，"
                     "只看前三段会错（calc 子命令就是算这个的）")

            # ---- SK3 ping 不通（LINK 亮才判，灯不亮时 SK1 已经说了）
            if led == LED_ON:
                if ping is None or ping == PING_UNK:
                    blind.append(f"{where}：ping 结果填的是「不确定」或没填，"
                                 f"判不出物理 + IP 两层通没通")
                elif ping == PING_NONE:
                    blind.append(f"{where}：还没 ping。官方把 ping 放在访问点之前，"
                                 f"就是先用它把「物理 + IP」和「软件配置」切开——"
                                 f"没 ping 过，后面几道闸门查了也分不清是哪一层的问题")
                elif ping == PING_FAIL:
                    if subnet != SUB_NO:
                        _add(findings, "SK3", where,
                             "LINK 灯亮、网段也对，但 ping 不通。物理层到了，IP 层没通："
                             "查网线是否只是灯亮但线序不对、换交换机口、"
                             "确认电脑网卡没被虚拟网卡抢了路由、"
                             "确认 CPU 的 IP 没被改过（预置是 192.168.2.1）")

            # ---- SK4 访问点（ping 通才判）
            if ping == PING_OK:
                if access is None or access in (ACC_NONE, ACC_UNK):
                    blind.append(f"{where}：访问点填的是「没查」或「不确定」，"
                                 f"判不出「端口无法打开」是不是这一项")
                elif access == ACC_BAD:
                    _add(findings, "SK4", where,
                         "PG/PC 访问点没选当前网卡。官方给的报错是「端口无法打开」："
                         "控制面板 → 设置 PG/PC 接口 → 确保 MWSMART 应用程序访问点"
                         "选择的是当前 PC 机使用的以太网卡。注意这一项坏了也可能"
                         "「能搜到 CPU」——列表出来了、点确定打不开端口。"
                         "多网卡机器（有线 + 无线 + 虚拟网卡 + VPN）是高发区")

            # ---- SK5 PNIOMGR（访问点对才判）
            if access == ACC_OK:
                if proc is None or proc in (PROC_NONE, PROC_UNK):
                    blind.append(f"{where}：PNIOMGR 填的是「没查」或「不确定」，"
                                 f"判不出进程有没有被安全软件优化掉")
                elif proc == PROC_OFF:
                    _add(findings, "SK5", where,
                         "PNIOMGR 进程被禁用。官方：360 安全卫士、金山卫士、QQ 管家等"
                         "软件对启动进程做了优化设置、禁用了西门子所需进程时，"
                         "会导致搜索不到 S7-200 SMART CPU。要恢复启动并重启再试。"
                         "默认路径在系统盘的 Program Files\\Common Files\\Siemens\\SimNetCom（XP）"
                         "与 Program Files\\Common Files\\Siemens\\Automation\\Simatic OAM\\bin（Win7）。"
                         "这一条最阴的地方是杀毒软件没卸载也没报错，只是被「一键优化」过一次")

            # ---- SK6 S7DOS 服务（PNIOMGR 运行中才判）
            if proc == PROC_RUN:
                if svc is None or svc in (SVC_NONE, SVC_UNK):
                    blind.append(f"{where}：S7DOS 服务填的是「没查」或「不确定」，"
                                 f"判不出服务起没起来")
                elif svc == SVC_OFF:
                    _add(findings, "SK6", where,
                         "S7DOS HELP SERVICE 没启动。官方：在计算机管理的服务中，"
                         "找到 SIMATIC S7DOS HELP SERVICE 或者 S7DOS HELP SERVICE，"
                         "需要确保该服务为自动状态并且已经启动。"
                         "两个名字是同一件事的两种叫法，装了不同版本软件会不一样，"
                         "找不到第一个就找第二个")

        # ================================================ RS485 链：四个前提
        elif link == LINK_485:
            # ---- SK7 软件版本
            if sw is None or sw == VER_UNK:
                blind.append(f"{where}：软件版本填的是「不确定」或没填，"
                             f"判不出这个版本的软件支不支持 485 口下载")
            elif sw == VER_OLD:
                _add(findings, "SK7", where,
                     "编程软件低于 V2.3。官方：S7-200 SMART 编程软件及 CPU 固件，"
                     "从 V2.3 开始支持通过 RS485 端口使用 USB-PPI 编程电缆下载程序。"
                     "软件版本不够时，这个口根本不被当成编程口，搜不到也不报错")

            # ---- SK8 固件版本
            if fw is None or fw == VER_UNK:
                blind.append(f"{where}：固件版本填的是「不确定」或没填，"
                             f"判不出 CPU 这一侧支不支持 USB-PPI 下载")
            elif fw == VER_OLD:
                _add(findings, "SK8", where,
                     "CPU 固件低于 V2.3。官方：软件与固件两个都要 V2.3 及以上。"
                     "固件不够时的专属表现是——标准型 CPU 用 USB-PPI 能搜到 CPU，"
                     "一点下载就报「CPU 不支持该功能」。看到这个报错不要怀疑电缆，"
                     "也不要怀疑软件版本；解法是用存储卡把固件升到 V2.3 及以上")

            # ---- SK9 编程电缆
            if cable is None or cable == CABLE_UNK:
                blind.append(f"{where}：编程电缆填的是「不确定」或没填，"
                             f"判不出用的是不是 USB-PPI")
            elif cable == CABLE_OTHER:
                _add(findings, "SK9", where,
                     "用的不是 USB-PPI 电缆。官方：编程电缆需要使用 USB-PPI 电缆，"
                     "订货号 6ES7 901-3DB30-0XA0；不支持使用 RS232 / RS485 编程电缆，"
                     "订货号 6ES7 901-3CB30-0XA0。两个型号只差中间一位"
                     "（3DB30 与 3CB30），这是现场买错最多的一处。"
                     "官方另有一句：使用第三方编程电缆无法保证通信效果")

            # ---- SK10 两个环境项
            env: list[str] = []
            if restart == RST_NO:
                env.append("首次安装后没重启电脑（官方：V2.3 编程软件首次安装完成后，"
                           "必须要重启电脑，然后再使用软件操作）")
            if av == AV_ON:
                env.append("杀毒软件没关（官方把「关闭杀毒软件」列在 485 排查第二步）")
            if env:
                tail = "这两项" if len(env) == 2 else "这一项"
                _add(findings, "SK10", where,
                     "485 链的环境项没做：" + "；".join(env) +
                     f"。{tail}不影响别的判断，但任何一项没做都可能让「搜不到」"
                     "一直存在，而查表看不出来",
                     sev="WARN")

        # ================================================ SK11 对账
        if verdict == "正常" and len(findings) > before:
            _add(findings, "SK11", where,
                 "结论写的是「正常」，但这一行至少有一条上面列出的原因。"
                 "搜不到 CPU 不是正常状态，先把结论改成有风险再往下查")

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
        out.append("  以太网：LINK 灯常亮、与 CPU 同网段、ping 通、"
                   "MWSMART 访问点选对网卡、PNIOMGR 运行中、S7DOS 服务已启动。")
        out.append("  RS485：软件 V2.3 及以上、固件 V2.3 及以上、USB-PPI 电缆、"
                   "首次安装已重启、杀毒软件已关。")
        out.append("  注意这只说明表里填的没问题，不等于一定搜得到："
                   "六道闸门都过了仍搜不到，官方下一步是直接添加 CPU 的 IP，"
                   "再不行换系统或电脑测试。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("搜索不到 CPU：以太网口六道闸门、RS485 口四个前提，十二条码")
    L.append("")
    L.append("依据：官方《搜索不到CPU怎么办》"
             "Microwin/Getting_started/Cannot_seek_plc.html（2024-01-10）")
    L.append("")
    L.append("一、先分两条链：按端口，不按型号名")
    L.append("  有以太网口（本体左上角有 RJ45 与 LINK 灯）-> 以太网链")
    L.append("  只有 RS485 口                                  -> 485 链")
    L.append("  官方那张 ST/SR/CR/CRs 四列表与订货号对不上，本包不从型号名推端口。")
    L.append("")
    L.append("二、以太网链六道闸门（顺序不能跳）")
    L.append("  1 LINK 灯常亮            官方：常亮表示以太网连接成功")
    L.append("  2 与 CPU 同网段          CPU 预置 IP 192.168.2.1，要用掩码算")
    L.append("  3 ping 通                先切开「物理+IP」与「软件配置」")
    L.append("  4 PG/PC 访问点 MWSMART   要选当前 PC 的以太网卡")
    L.append("  5 PNIOMGR 没被禁用       360/金山/QQ管家 会把它「优化」掉")
    L.append("  6 S7DOS HELP SERVICE     要为自动且已启动")
    L.append("  兜底：直接添加 CPU 的 IP；再不行换系统或电脑")
    L.append("")
    L.append("三、485 链四个前提（任一不满足，表现都是搜不到，不报错）")
    L.append("  软件 V2.3 及以上 / 固件 V2.3 及以上 / USB-PPI 电缆 6ES7 901-3DB30-0XA0")
    L.append("  首次安装后必须重启电脑 + 关闭杀毒软件")
    L.append("  不支持 RS232/485 电缆 6ES7 901-3CB30-0XA0")
    L.append("")
    L.append("四、三个报错")
    L.append("  端口无法打开      -> 访问点没选当前网卡")
    L.append("  未找到指定的访问点 -> 访问点里没有 MWSMART，手动添加")
    L.append("  CPU 不支持该功能   -> 固件不到 V2.3 却用 USB-PPI 下载")
    L.append("")
    L.append("五、十二条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后与闸门串接")
    L.append("  SK0 -> SK1 -> SK2 -> SK3 -> SK4 -> SK5 -> SK6 -> SK7 -> SK8 -> SK9"
             " -> SK10 -> SK11")
    L.append("  SK5 只在「访问点已选对」时判，SK6 只在「PNIOMGR 运行中」时判。")
    L.append("  理由不是省事：访问点没选对时 PNIOMGR 好坏都不影响结论，")
    L.append("  同时报两条只会让人改两处、然后分不清是哪一处修好的。")
    L.append("")
    L.append("七、表要哪些列")
    L.append("  设备、连接方式、软件版本、固件版本、编程电缆、LINK灯、同网段、ping、")
    L.append("  访问点、PNIOMGR、S7DOS服务、首次安装已重启、杀毒软件、结论、备注")
    L.append("  必需：设备、连接方式、结论。")
    L.append("  以太网行填：LINK灯 / 同网段 / ping / 访问点 / PNIOMGR / S7DOS服务")
    L.append("  485 行填：软件版本 / 固件版本 / 编程电缆 / 首次安装已重启 / 杀毒软件")
    L.append("  用不上的列留空即可，空着不算填错。")
    L.append("  连接方式写「以太网 / RS485」；版本写「V2.3及以上 / V2.3以下」；")
    L.append("  电缆写「USB-PPI / 非USB-PPI」；LINK 灯写「常亮 / 不亮」；")
    L.append("  访问点写「已选对网卡 / 未选或选错 / 没查」；")
    L.append("  PNIOMGR 写「运行中 / 被禁用 / 没查」；服务写「已启动 / 未启动 / 没查」；")
    L.append("  ping 写「通 / 不通 / 没试」；杀毒写「已关 / 未关 / 没装」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("搜不到 CPU 的两条排查链，以及每一步能排除什么")
    L.append("")
    L.append("零、先看灯，别先改 IP")
    L.append("  本体左上角 RJ45 旁的 LINK 灯不亮 -> 物理层没通，换线换口。")
    L.append("  能排除：网线、水晶头、交换机口、电脑网口这一整类。")
    L.append("  为什么放第一位：后面五项全是软件侧，物理层没通时查了也分不清。")
    L.append("")
    L.append("一、再算网段，不要只看前三段")
    L.append("  CPU 预置 192.168.2.1。PC 是不是同网段要用掩码按位与，")
    L.append("  掩码不是 /24 的时候看前三段会算错。")
    L.append("  能排除：新 CPU 第一次连不上最常见的那一类。")
    L.append("")
    L.append("二、ping 一下，把问题切成两半")
    L.append("  ping 通 -> 物理 + IP 都好，问题在软件，往下走四、五、六。")
    L.append("  ping 不通 -> 别再动软件设置。")
    L.append("  能排除：分不清「网络问题」还是「软件问题」这个最常见的僵局。")
    L.append("")
    L.append("三、ping 通了还搜不到，先看访问点")
    L.append("  控制面板 -> 设置 PG/PC 接口 -> MWSMART 选当前以太网卡。")
    L.append("  两个报错都在这：端口无法打开、未找到指定的访问点。")
    L.append("  能排除：多网卡、虚拟网卡、VPN 抢走默认路由这一类。")
    L.append("")
    L.append("四、访问点对了还搜不到，看进程")
    L.append("  任务管理器里找 PNIOMGR。没有就是被安全软件「优化」掉了。")
    L.append("  能排除：杀毒软件没卸载、也没报错，只是关了一个开机启动项这一类。")
    L.append("")
    L.append("五、进程在跑还搜不到，看服务")
    L.append("  services.msc 里找 SIMATIC S7DOS HELP SERVICE 或 S7DOS HELP SERVICE，")
    L.append("  要「自动」且「已启动」。")
    L.append("  能排除：服务被改成手动、或者被某个清理工具停掉这一类。")
    L.append("")
    L.append("六、六项都过了还搜不到")
    L.append("  已知 IP 就直接添加 CPU 的 IP 建连接，绕过广播搜索。")
    L.append("  再不行换一台电脑试——这一步是分清「PLC 的问题」和「这台电脑的问题」")
    L.append("  最干脆的办法，官方原话就是「可以考虑更换操作系统或者电脑测试」。")
    L.append("")
    L.append("七、只有 RS485 口时，四条硬条件逐条对")
    L.append("  软件 V2.3 及以上、固件 V2.3 及以上、USB-PPI 电缆、装完重启且关了杀毒。")
    L.append("  这四条不满足时的表现全都一样：搜不到，不报错。")
    L.append("  唯一有专属报错的是固件不够——能搜到、点下载报「CPU 不支持该功能」。")
    L.append("")
    L.append("顺序为什么不能反：第一条到第二条判的是「物理层与 IP 层」，")
    L.append("第三条判的是「软件配置」，第四条到第五条判的是「后台进程与服务」。")
    L.append("前面不通的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- calc
def _parse_ip(text: str, label: str) -> tuple[str, str]:
    t = _s(text)
    if not t:
        return "", f"{label}为空"
    try:
        ipaddress.IPv4Address(t)
    except ValueError:
        return "", f"{label}「{t}」不是合法 IPv4 地址"
    return t, ""


def _calc_text(pc: str, cpu: str, mask: str) -> tuple[str, int]:
    pc, e1 = _parse_ip(pc, "PC 地址")
    if e1:
        return e1, 3
    cpu, e2 = _parse_ip(cpu, "CPU 地址")
    if e2:
        return e2, 3
    mask = _s(mask) or "255.255.255.0"
    m, e3 = _parse_ip(mask, "子网掩码")
    if e3:
        return e3, 3
    try:
        net = ipaddress.IPv4Network(f"{pc}/{m}", strict=False)
    except ValueError as exc:
        return f"子网掩码「{m}」用不了：{exc}", 3

    cpu_net = ipaddress.IPv4Network(f"{cpu}/{m}", strict=False)
    same = net.network_address == cpu_net.network_address

    L: list[str] = []
    L.append(f"PC  {pc}/{m}")
    L.append(f"CPU {cpu}/{m}    （官方：S7-200 SMART CPU 预置 IP 为 {DEFAULT_CPU_IP}）")
    L.append(f"CPU 所在子网 {cpu_net.network_address}/{cpu_net.prefixlen}，"
             f"广播 {cpu_net.broadcast_address}")
    L.append("")

    # /31 与 /32 下没有第三个可用地址，改 PC 也腾不出位置
    if cpu_net.prefixlen >= 31:
        L.append(f"结论：掩码是 /{cpu_net.prefixlen}，这个子网里只有 "
                 f"{2 ** (32 - cpu_net.prefixlen)} 个地址，改 PC 也腾不出第三个位置。")
        L.append("  先把掩码改回 255.255.255.0 再连 CPU。")
        return "\n".join(L), 0

    hosts = list(cpu_net.hosts())

    if same:
        L.append("结论：同网段。")
        if pc == cpu:
            L.append("  注意：PC 与 CPU 填的是同一个地址，这样会 IP 冲突，"
                     "搜不到也可能就是这个原因。")
        L.append(f"  可用主机地址 {hosts[0]} ~ {hosts[-1]}（共 {len(hosts)} 个），"
                 f"网络地址 {cpu_net.network_address} 与广播地址 "
                 f"{cpu_net.broadcast_address} 不能用。")
        L.append("  同网段的话，网段不是搜不到的原因：往下查访问点、PNIOMGR、S7DOS 服务。")
        return "\n".join(L), 0

    L.append("结论：不同网段。")
    L.append(f"  PC 在 {net.network_address}/{net.prefixlen}，"
             f"CPU 在 {cpu_net.network_address}/{cpu_net.prefixlen}，"
             f"两边按位与的结果不一样。")
    L.append("  官方：编程设备必须与 CPU 在同一网段中。改 PC 的地址，别改 CPU 的。")
    suggest = None
    for h in hosts:
        if str(h) not in (pc, cpu):
            suggest = str(h)
            break
    if suggest is None:
        suggest = str(hosts[0])
    L.append(f"  把 PC 改成 {suggest} / {m}，然后重新 ping {cpu}。")
    L.append(f"  该子网可用范围 {hosts[0]} ~ {hosts[-1]}（共 {len(hosts)} 个），"
             f"网络地址与广播地址不能用。")
    return "\n".join(L), 0


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,连接方式,软件版本,固件版本,编程电缆,LINK灯,同网段,ping,"
                "访问点,PNIOMGR,S7DOS服务,首次安装已重启,杀毒软件,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []

    def add(obj, link, sw, fw, cable, led, subnet, ping, access, proc, svc,
            restart, av, verdict, note):
        R.append([obj, link, sw, fw, cable, led, subnet, ping, access, proc, svc,
                  restart, av, verdict, note])

    # ---- 干净行（三行）
    add("设备A", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "已启动", "", "", "正常", "六道闸门都过")
    add("设备B", "RS485", "V2.3及以上", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "正常", "四个前提都满足")
    add("设备C", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "已启动", "", "", "正常", "多网卡机器选对了网卡")

    # ---- SK0 认不出（三行）
    add("设备D", "无线", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "已启动", "", "", "有风险", "SK0：连接方式认不出")
    add("设备E", "以太网", "新版本", "", "", "常亮", "是", "通", "已选对网卡",
        "运行中", "已启动", "", "", "有风险", "SK0：软件版本认不出")
    add("设备F", "以太网", "", "", "", "常亮", "是", "偶尔", "已选对网卡", "运行中",
        "已启动", "", "", "有风险", "SK0：ping 结果认不出")

    # ---- SK1 LINK 灯不亮（两行）
    add("设备G", "以太网", "", "", "", "不亮", "是", "不通", "没查", "没查",
        "没查", "", "", "有风险", "SK1：灯不亮，物理层没通")
    add("设备H", "以太网", "", "", "", "不亮", "否", "不通", "没查", "没查",
        "没查", "", "", "有风险", "SK1+SK2：灯不亮且不同网段")

    # ---- SK2 不同网段（两行）
    add("设备I", "以太网", "", "", "", "常亮", "否", "不通", "没查", "没查",
        "没查", "", "", "有风险", "SK2：工控机在 192.168.0.x")
    add("设备J", "以太网", "", "", "", "常亮", "否", "不通", "未选或选错", "没查",
        "没查", "", "", "有风险", "SK2：网段错，访问点也错")

    # ---- SK3 ping 不通（两行）
    add("设备K", "以太网", "", "", "", "常亮", "是", "不通", "没查", "没查",
        "没查", "", "", "有风险", "SK3：网线或网卡")
    add("设备L", "以太网", "", "", "", "常亮", "不确定", "不通", "没查", "没查",
        "没查", "", "", "有风险", "SK3：网段不确定但 ping 不通")

    # ---- SK4 访问点（两行）
    add("设备M", "以太网", "", "", "", "常亮", "是", "通", "未选或选错", "没查",
        "没查", "", "", "有风险", "SK4：报端口无法打开")
    add("设备N", "以太网", "", "", "", "常亮", "是", "通", "选错了网卡", "没查",
        "没查", "", "", "有风险", "SK4：多网卡选错")

    # ---- SK5 PNIOMGR（两行）
    add("设备O", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "被禁用",
        "没查", "", "", "有风险", "SK5：360 优化过启动项")
    add("设备P", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "被禁用",
        "已启动", "", "", "有风险", "SK5：PNIOMGR 没起来")

    # ---- SK6 S7DOS 服务（两行）
    add("设备Q", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "未启动", "", "", "有风险", "SK6：服务被停")
    add("设备R", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "未启动", "", "", "有风险", "SK6：服务被改成手动")

    # ---- SK7 软件版本（两行）
    add("设备S", "RS485", "V2.2", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK7：软件 V2.2")
    add("设备T", "RS485", "V2.0以下", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK7：软件太旧")

    # ---- SK8 固件版本（两行）
    add("设备U", "RS485", "V2.3及以上", "V2.2", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK8：报 CPU 不支持该功能")
    add("设备V", "RS485", "V2.3及以上", "V2.3以下", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK8：固件没升")

    # ---- SK9 电缆（两行）
    add("设备W", "RS485", "V2.3及以上", "V2.3及以上", "非USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK9：买了 3CB30")
    add("设备X", "RS485", "V2.3及以上", "V2.3及以上", "RS232", "", "", "", "", "",
        "", "是", "已关", "有风险", "SK9：用了 RS232 电缆")

    # ---- SK10 环境项（两行：一行两项都没做，一行只差杀毒）
    add("设备Y", "RS485", "V2.3及以上", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "否", "未关", "有风险", "SK10：装完没重启，杀毒也没关")
    add("设备Z", "RS485", "V2.3及以上", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "未关", "有风险", "SK10：360 没关")

    # ---- SK11 结论与原因不符（两行）
    add("设备AA", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "被禁用",
        "已启动", "", "", "正常", "SK11：明明 PNIOMGR 被禁用却写正常")
    add("设备AB", "RS485", "V2.2", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "正常", "SK11：明明软件太旧却写正常")

    # ---- 判不了的行（五行）
    add("设备AC", "以太网", "", "", "", "常亮", "是", "没试", "没查", "没查",
        "没查", "", "", "有风险", "还没 ping，判不了")
    add("设备AD", "以太网", "", "", "", "常亮", "是", "通", "没查", "没查",
        "没查", "", "", "有风险", "访问点还没看")
    add("设备AE", "RS485", "不确定", "V2.3及以上", "USB-PPI", "", "", "", "", "",
        "", "是", "已关", "有风险", "软件版本不确定")
    add("设备AF", "RS485", "V2.3及以上", "V2.3及以上", "不确定", "", "", "", "", "",
        "", "是", "已关", "有风险", "电缆型号不确定")
    add("设备AG", "以太网", "", "", "", "常亮", "是", "通", "已选对网卡", "运行中",
        "已启动", "", "", "有风险", "六道闸门都过还是搜不到")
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
        description="下载时搜索不到 CPU：以太网六道闸门、RS485 四个前提的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="两条链、十个闸门、十二条码与判定先后")
    sub.add_parser("paths", help="两条排查链与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_calc = sub.add_parser("calc", help="按掩码算 PC 与 CPU 是否同网段")
    p_calc.add_argument("--pc", required=True, help="编程设备 IP")
    p_calc.add_argument("--cpu", default=DEFAULT_CPU_IP,
                        help=f"CPU 的 IP，缺省 {DEFAULT_CPU_IP}")
    p_calc.add_argument("--mask", default="255.255.255.0",
                        help="子网掩码，缺省 255.255.255.0")

    p_chk = sub.add_parser("check", help="核对现场排查表")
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
    if a.sub == "calc":
        text, code = _calc_text(a.pc, a.cpu, a.mask)
        print(text)
        return code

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
