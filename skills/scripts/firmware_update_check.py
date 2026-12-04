#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""firmware_update_check.py —— 用软件更新固件：哪种 CPU 能走、有什么前提、要多久。

离线只读。读一张现场表（CSV），判「固件更新按钮是灰的 / 更新完版本还是旧的 /
RS485 升了一个多小时」这条链断在哪一环。

唯一依据：官方《通过软件更新固件》materialaggregation_134.html（2026-01-04）；
CRs「没有网口、没有读卡器、只有一个 RS485 编程口」另见
《清除CPU密码》materialaggregation_138.html（2026-01-16）。

用法：
  python scripts/firmware_update_check.py map
  python scripts/firmware_update_check.py paths
  python scripts/firmware_update_check.py demo
  python scripts/firmware_update_check.py check 固件更新表.csv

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

# 官方表一：哪种 CPU 能用哪种方式
FAM_STD = "标准型"
FAM_CR = "CR"
FAM_CRS = "CRs"
FAM_UNK = "不确定"
FAMS = (FAM_STD, FAM_CR, FAM_CRS, FAM_UNK)

MODELS = {
    "ST20": FAM_STD, "ST30": FAM_STD, "ST40": FAM_STD, "ST60": FAM_STD,
    "SR20": FAM_STD, "SR30": FAM_STD, "SR40": FAM_STD, "SR60": FAM_STD,
    "CR40": FAM_CR, "CR60": FAM_CR,
    "CR20S": FAM_CRS, "CR30S": FAM_CRS, "CR40S": FAM_CRS, "CR60S": FAM_CRS,
}

# (能用存储卡, 能用软件)
SUPPORT = {
    FAM_STD: (True, True),
    FAM_CR: (True, False),
    FAM_CRS: (False, True),
}

MODE_SD = "存储卡"
MODE_ETH = "软件-以太网"
MODE_485 = "软件-RS485"
MODE_UNK = "不确定"
MODES = (MODE_SD, MODE_ETH, MODE_485, MODE_UNK)
MODE_SOFT = (MODE_ETH, MODE_485)

SW_OK = "V2.3及以上"
SW_OLD = "低于V2.3"
SW_UNK = "不确定"
SWS = (SW_OK, SW_OLD, SW_UNK)

CABLE_USB = "USB-PPI(3DB30)"
CABLE_RS = "RS232/RS485电缆(3CB30)"
CABLE_NA = "不用电缆"
CABLE_UNK = "不确定"
CABLES = (CABLE_USB, CABLE_RS, CABLE_NA, CABLE_UNK)

# 官方表三：RS485 三档波特率对应的时间（分钟）
BAUD_MIN = {9.6: 55, 19.2: 25, 187.5: 5}
ETH_MIN = 2
# 本包的提醒线，不是官方规定：官方表里 25 / 55 分钟与 5 分钟差一个数量级
SLOW_MIN = 25

VD_OK = "正常"
VD_BAD = "有问题"
VD_UNK = "不确定"

UNK = "不确定"

CHECK_CODES = tuple(f"FW{i}" for i in range(8))
# FW5 是「这条路很久」的提醒，FW6 是「断电当成变砖」的误解
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["FW5"] = "WARN"
SEVERITY["FW6"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "FW0": "认不出 / 填错（设备空、型号或方式或版本认不出）",
    "FW1": "这个型号不支持这条更新方式",
    "FW2": "当前固件低于 V2.3，用软件更新做不了",
    "FW3": "编程电缆型号不对（用了 3CB30 那根）",
    "FW4": "编程软件低于 V2.3",
    "FW5": "这条路按官方数字要 25 分钟以上",
    "FW6": "更新中断电被当成变砖",
    "FW7": "结论写正常但这一行有原因",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不连 CPU、不读工程、不刷固件",
    "存储卡那条路（FWUPDATE.S7S、文件命名、插卡时机、LED 含义）归 memcard.md",
    "目标固件版本是多少、能不能降级，官方这一页只讲怎么升，不判",
    "升级后程序、数据块、IP 会不会保留，官方这一页没写，不判",
    "扩展模块与信号板的固件文件怎么与型号对应，官方只说「找到对应的 .upd」，不判",
    "RS485 除 9.6 / 19.2 / 187.5 之外的波特率要多久，官方只给这三档，算不出来",
    "更新失败的具体原因码，官方只给四条排查项、没有码表，不判",
    "有密码时更新要验证密码，密码本身归 security.md",
]

COL_ALIAS = {
    "obj": ("设备", "CPU", "机台"),
    "model": ("CPU型号", "型号", "CPU"),
    "fw": ("当前固件", "固件版本", "固件"),
    "mode": ("更新方式", "方式"),
    "sw": ("编程软件版本", "软件版本", "软件"),
    "cable": ("编程电缆", "电缆"),
    "baud": ("端口波特率", "波特率", "RS485波特率"),
    "symptom": ("现象",),
    "verdict": ("结论",),
    "note": ("备注",),
}

REQUIRED = ("obj", "model", "fw", "mode")
REQUIRED_CN = {"obj": "设备", "model": "CPU型号", "fw": "当前固件", "mode": "更新方式"}


def _s(v) -> str:
    return (v or "").strip()


def _unk(t: str) -> bool:
    t = t.strip()
    return t in ("不确定", "不知道", "不清楚", "没看", "?", "？", "-", "/")


# ---------------------------------------------------------------- 解析
def parse_model(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw).upper().replace(" ", "")
    if not t:
        return None, "「CPU型号」空着（如 ST60 / SR40 / CR40 / CR40s）"
    if _unk(t):
        return FAM_UNK, None
    for pre in ("CPU", "S7-200SMART", "S7-200"):
        if t.startswith(pre):
            t = t[len(pre):]
    if t in MODELS:
        return MODELS[t], None
    # 两档用 fullmatch 分开：CR40s 与 CR40 只差一个 s，用 in 判会互相误伤
    if re.fullmatch(r"CR\d+0S", t):
        return FAM_CRS, None
    if re.fullmatch(r"CR\d+0", t):
        return FAM_CR, None
    if re.fullmatch(r"(ST|SR)\d+", t):
        return FAM_STD, None
    return None, f"「CPU型号」填的「{raw.strip()}」认不出（ST/SR/CR40/CR60/CRxxxs）"


_VER_RE = re.compile(r"(\d+)\s*[.．]\s*(\d+)")


def parse_ver23(raw: str, label: str) -> tuple[str | None, str | None]:
    """只看「到不到 V2.3」这一件事。"""
    t = _s(raw)
    if not t:
        return None, f"「{label}」空着"
    if _unk(t):
        return UNK, None
    if "低于" in t or "不够" in t or "没到" in t:
        return SW_OLD, None
    # 「V1.x」「V1.0」这种带 x 的写法也要认：它一定到不了 V2.3
    if re.search(r"V1|1\.X", t.upper()):
        return SW_OLD, None
    m = _VER_RE.search(t)
    if not m:
        return None, f"「{label}」填的「{t}」认不出（如 V2.3及以上 / 低于V2.3）"
    major, minor = int(m.group(1)), int(m.group(2))
    if major >= 3:
        return SW_OK, None
    if major == 2 and minor >= 3:
        return SW_OK, None
    return SW_OLD, None


def parse_mode(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return None, "「更新方式」空着（存储卡 / 软件-以太网 / 软件-RS485）"
    if _unk(t):
        return MODE_UNK, None
    up = t.upper()
    if "卡" in t or "SD" in up:
        return MODE_SD, None
    if "以太" in t or "网线" in t or "ETH" in up:
        return MODE_ETH, None
    if "485" in t or "PPI" in up or "串口" in t:
        return MODE_485, None
    return None, f"「更新方式」填的「{t}」认不出（存储卡 / 软件-以太网 / 软件-RS485）"


def parse_cable(raw: str) -> tuple[str | None, str | None]:
    t = _s(raw)
    if not t:
        return CABLE_UNK, None
    if _unk(t):
        return CABLE_UNK, None
    up = t.upper().replace(" ", "")
    if "3DB30" in up or "USBP" in up or "USB-PPI" in up:
        return CABLE_USB, None
    if "3CB30" in up or "RS232" in up or "RS485" in up:
        return CABLE_RS, None
    if "不用" in t or "不适用" in t or "无" in t or "网线" in t:
        return CABLE_NA, None
    return None, f"「编程电缆」填的「{t}」认不出（USB-PPI(3DB30) / RS232/RS485电缆(3CB30) / 不用电缆）"


def parse_baud(raw: str) -> tuple[float | str | None, str | None]:
    t = _s(raw)
    if not t:
        return UNK, None
    if _unk(t):
        return UNK, None
    m = re.search(r"\d+(?:\.\d+)?", t)
    if not m:
        return None, f"「端口波特率」填的「{t}」不是数"
    return float(m.group(0)), None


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
    power = ("断电" in t or "掉电" in t or "停电" in t)
    brick = ("变砖" in t or "砖" in t or "坏了" in t or "废了" in t)
    unchanged = ("还是旧" in t or "没变" in t or "版本没" in t or "版本还是" in t)
    return {"power": power, "brick": brick, "unchanged": unchanged, "raw": t}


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

        # ---- FW0 设备与各列认得出来吗
        if not obj:
            _add(findings, "FW0", row, label, "设备这一列空着，不知道这一行是哪台机器")
            stats.append({"row": row, "obj": "", "mode": ""})
            continue
        model, m_err = parse_model(r.get("model", ""))
        fw, f_err = parse_ver23(r.get("fw", ""), "当前固件")
        mode, md_err = parse_mode(r.get("mode", ""))
        sw, s_err = parse_ver23(r.get("sw", ""), "编程软件版本")
        cable, c_err = parse_cable(r.get("cable", ""))
        baud, b_err = parse_baud(r.get("baud", ""))
        errs = [e for e in (m_err, f_err, md_err, s_err, c_err, b_err) if e]
        if errs:
            _add(findings, "FW0", row, label, "；".join(errs))
            stats.append({"row": row, "obj": obj, "mode": ""})
            continue

        if mode == MODE_UNK:
            blind.append(f"第 {row} 行：「更新方式」填的是不确定。"
                         f"存储卡与软件是两条完全不同的路，不知道走哪条就判不了")
            stats.append({"row": row, "obj": obj, "mode": mode})
            continue
        if model == FAM_UNK:
            blind.append(f"第 {row} 行：「CPU型号」填的是不确定。"
                         f"CR40 只能用卡、CR40s 只能用软件，型号不知道就判不了")
            stats.append({"row": row, "obj": obj, "mode": mode})
            continue

        sd_ok, soft_ok = SUPPORT[model]

        # ---- FW1 型号 × 方式：官方表一
        if mode == MODE_SD and not sd_ok:
            _add(findings, "FW1", row, label,
                 "CR20s / CR30s / CR40s / CR60s 这几款紧凑型没有 microSD 读卡器，"
                 "也不支持任何与 microSD 卡相关的功能。官方原话：「CPU CR20s、CR30s、"
                 "CR40s 和 CR60s 紧凑型 CPU 没有 microSD 读卡器或任何与使用 microSD 卡"
                 "相关的功能，不支持使用 microSD 卡」——这一款只能走 RS485 + 软件更新")
            stats.append({"row": row, "obj": obj, "mode": mode})
            continue
        if mode in MODE_SOFT and not soft_ok:
            _add(findings, "FW1", row, label,
                 "CR40 / CR60 不能用软件更新固件。官方原话：「V2.3 版本不适用于 CR40 和 "
                 "CR60 CPU，即 CR40 和 CR60 的 CPU 固件版本只到 V2.2 版本」——它们的固件"
                 "根本到不了 V2.3，所以「升到 V2.3 就能用软件升」这条路不存在，"
                 "这两款只能用 Micro SD 卡更新")
            stats.append({"row": row, "obj": obj, "mode": mode})
            continue
        if mode == MODE_ETH and model == FAM_CRS:
            _add(findings, "FW1", row, label,
                 "CR20s / CR30s / CR40s / CR60s 没有以太网端口。官方原话：「紧凑型 CPU "
                 "无以太网端口，仅 CPU 本体集成一个 RS485 端口，此端口作为 CPU 的唯一"
                 "编程端口」——要走软件更新只能用 RS485 + USB-PPI 电缆")
            stats.append({"row": row, "obj": obj, "mode": mode})
            continue

        # ---- 软件这条路的三道前提
        est: int | None = None
        if mode in MODE_SOFT:
            if fw == UNK:
                blind.append(f"第 {row} 行：「当前固件」填的是不确定。"
                             f"用软件更新要求固件已在 V2.3 及以上，不知道就判不了")
            elif fw == SW_OLD:
                _add(findings, "FW2", row, label,
                     "当前固件低于 V2.3，用软件更新做不了。官方前提：「要更新固件的硬件，"
                     "固件版本为 V2.3 或更高版本的模块的固件」——先想办法把固件弄到 V2.3"
                     "（标准型可以先用 Micro SD 卡升到 V2.3），软件里的「固件更新」按钮"
                     "才会从灰变亮")
            if mode == MODE_485:
                if cable == CABLE_UNK:
                    blind.append(f"第 {row} 行：走 RS485 更新，但「编程电缆」填的是不确定。"
                                 f"官方只认 USB-PPI 那根，认错了升不了，判不了")
                elif cable == CABLE_RS:
                    _add(findings, "FW3", row, label,
                         "编程电缆不对。官方：「如果使用编程电缆需要使用 USB-PPI 电缆，"
                         "订货号 6ES7 901-3DB30-0XA0；不支持使用 RS232 / RS485 编程电缆"
                         "更新固件，订货号 6ES7 901-3CB30-0XA0」——两根线订货号只差中间"
                         "三位（3DB30 与 3CB30），长得几乎一样，拿错了照样能连、能下载，"
                         "就是升不了固件")
            if sw == UNK:
                blind.append(f"第 {row} 行：「编程软件版本」填的是不确定。"
                             f"官方要求软件 V2.3 及以上才有固件更新功能，判不了")
            elif sw == SW_OLD:
                _add(findings, "FW4", row, label,
                     "编程软件低于 V2.3。官方：「S7-200 SMART 编程软件，从 V2.3 开始具有"
                     "固件更新的功能」——软件版本不够时，PLC 菜单里那个「固件更新」"
                     "根本不会出现或不可点")

            if mode == MODE_485:
                if baud == UNK:
                    blind.append(f"第 {row} 行：走 RS485 更新，但「端口波特率」填的是不确定。"
                                 f"官方只给了 9.6 / 19.2 / 187.5 三档的时间，判不了要多久")
                elif baud is None:
                    pass          # 认不出的已经报过 FW0
                elif baud not in BAUD_MIN:
                    blind.append(f"第 {row} 行：端口波特率 {baud:g} Kbps 不在官方给的三档"
                                 f"（9.6 / 19.2 / 187.5）里，官方没给这档要多久，判不了")
                else:
                    est = BAUD_MIN[baud]
            else:
                est = ETH_MIN

            if est is not None and est >= SLOW_MIN:
                _add(findings, "FW5", row, label,
                     f"这条路按官方数字要 {est} 分钟（RS485 的这一档）。"
                     f"官方给的四档：以太网约 2 分钟、187.5 Kbps 约 5 分钟、"
                     f"19.2 Kbps 约 25 分钟、9.6 Kbps 约 55 分钟；而 RS485 的波特率取自"
                     f"下载到 CPU 里的系统块，出厂默认是 9.6 Kbps——所以第一次用 RS485 "
                     f"升固件等一个小时是正常的。想把时间压下来：优先用 Micro SD 卡，"
                     f"其次用以太网；只能用 RS485 时先把系统块里的端口波特率调高。"
                     f"（{SLOW_MIN} 分钟这条线是本包的提醒阈值，不是官方规定）")

        # ---- FW6 更新中断电：官方说会退回原版本，不是变砖
        sym = parse_symptom(r.get("symptom", ""))
        verdict, v_err = parse_verdict(r.get("verdict", ""))
        if sym["power"] and (sym["brick"] or verdict == VD_BAD):
            _add(findings, "FW6", row, label,
                 "现象是更新期间断电、结论当成「CPU 变砖 / 坏了」。官方原话：「如果在固件"
                 "更新期间 CPU 电源掉电，CPU 会恢复为您启动更新之前的固件版本。如果在固件"
                 "更新期间模块电源掉电，该模块会恢复为上一个固件版本。模块也可能显示为"
                 "失败，具体视掉电时间而定。在所有情况下，均会再次执行固件更新」——"
                 "所以断电的后果是「退回原版本、可以再升一次」，不是变砖。"
                 "接下去该做的是重新上电、确认版本、再升一遍")

        # ---- FW7 结论与事实
        if verdict is None and v_err:
            _add(findings, "FW0", row, label, v_err)
        if verdict == VD_OK and len(findings) > n_before:
            _add(findings, "FW7", row, label,
                 "结论填的是「正常」，可这一行上面已经判出了问题——"
                 "结论要么改成「有问题」，要么把原因查清再填")
        if sym["unchanged"] and mode in MODE_SOFT:
            blind.append(f"第 {row} 行：现象说更新完版本没变。官方要求更新完必须断电上电"
                         f"再去「PLC 信息」里看版本，少了这一步看到的还是旧版本；"
                         f"也可能本来就失败了。两件事离线分不开，判不了")

        stats.append({"row": row, "obj": obj, "mode": mode})

    return findings, blind, stats


# ---------------------------------------------------------------- 渲染
def render(findings: list[dict], blind: list[str], stats: list[dict],
           rows: list[dict]) -> str:
    out: list[str] = []
    n_soft = sum(1 for s in stats if s.get("mode") in MODE_SOFT)
    n_sd = sum(1 for s in stats if s.get("mode") == MODE_SD)
    n_x = len(rows) - n_soft - n_sd
    tail = f" / 前提不成立或没能分类 {n_x} 行" if n_x else ""
    out.append(f"核对 {len(rows)} 行（走软件更新 {n_soft} 行 / 走存储卡 {n_sd} 行{tail}），"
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
        out.append("  型号与更新方式对得上；软件那条路的固件与软件都在 V2.3 及以上；")
        out.append("  RS485 用的是 USB-PPI 电缆、波特率不在最慢那两档；")
        out.append("  更新中断电没有被当成变砖。")
        out.append("  注意这只是说这张表填的值自不自洽：真升没升上去、升完程序还在不在，")
        out.append("  都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("用软件更新固件：哪种 CPU 能走、有什么前提、要多久，八条码")
    L.append("")
    L.append("依据：官方《通过软件更新固件》materialaggregation_134.html（2026-01-04）")
    L.append("")
    L.append("一、型号 × 方式（官方表一）")
    L.append("  标准型 ST/SR      存储卡 支持 / 软件 支持（要 V2.3 及以上）")
    L.append("  CR40、CR60        存储卡 支持 / 软件 不支持")
    L.append("  CR20s~CR60s       存储卡 不支持 / 软件 支持（要 V2.3 及以上）")
    L.append("  差一个 s 就换一条路：CR40 只能用卡，CR40s 只能用软件")
    L.append("")
    L.append("二、软件那条路的三个前提")
    L.append("  1 编程软件 V2.3 及以上")
    L.append("  2 要更新的硬件，固件版本在 V2.3 或更高")
    L.append("  3 用编程电缆时必须是 USB-PPI（6ES7 901-3DB30-0XA0）；")
    L.append("    不支持 RS232/RS485 编程电缆（6ES7 901-3CB30-0XA0）")
    L.append("")
    L.append("三、要多久（官方表三）")
    L.append("  以太网 约 2 分钟")
    L.append("  RS485 187.5 Kbps 约 5 分钟 / 19.2 Kbps 约 25 分钟 / 9.6 Kbps 约 55 分钟")
    L.append("  波特率取自下载到 CPU 里的系统块，出厂默认 9.6 Kbps")
    L.append("")
    L.append("四、更新期间")
    L.append("  更新 CPU 时禁用 CPU 输出；更新模块或信号板时禁用那一个")
    L.append("  不要循环上电：断电会让 CPU 退回更新前的版本、模块可能显示失败，")
    L.append("  但官方明确「均会再次执行固件更新」——不是变砖")
    L.append("  更新完必须断电上电，再去 PLC 信息里看版本")
    L.append("")
    L.append("五、八条码")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:<5} {_CODE_DESC[c]}")
    L.append("")
    L.append("六、判定先后")
    L.append("  FW0 → FW1 → FW2 → FW3 → FW4 → FW5 → FW6 → FW7")
    L.append("  FW0 与 FW1 命中后这一行不再往下判（含 FW7）：型号根本不支持这条路")
    L.append("  FW5 与 FW6 是 WARN：一个是提醒很久，一个是把断电误解成变砖")
    L.append("")
    L.append("七、不判什么")
    L.append("  存储卡那条路怎么操作：归 memcard.md")
    L.append("  能不能降级、升级后程序与 IP 保不保：官方这一页没写")
    L.append("  RS485 除三档之外的波特率要多久：官方没给")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("固件升不上去，按「这个型号能不能走这条路 → 三个前提满足没有 →")
    L.append("要等多久 → 断电算不算坏事」四步排。")
    L.append("")
    L.append("第 1 步：型号 × 方式对不对")
    L.append("  CR40/CR60 只能卡；CRxxxs 只能软件 + RS485；标准型两条都行。→ FW1")
    L.append("")
    L.append("第 2 步：三个前提")
    L.append("  软件 V2.3+；硬件固件 V2.3+；电缆是 USB-PPI 3DB30 那根。")
    L.append("  按钮是灰的、或者能连能下载就是升不了，先看这三条。→ FW2 / FW3 / FW4")
    L.append("")
    L.append("第 3 步：要多久")
    L.append("  以太网 2 分钟；RS485 看波特率，9.6 K 是 55 分钟。")
    L.append("  默认 9.6 K 等一小时不是卡住。→ FW5")
    L.append("")
    L.append("第 4 步：更新中断电了怎么办")
    L.append("  官方：CPU 退回更新前的版本、模块可能显示失败，均会再次执行。")
    L.append("  不是变砖。重新上电、确认版本、再升一遍。→ FW6")
    L.append("")
    L.append("四步都对、现象还在时：只报判不了。真升没升上去、升完程序还在不在，")
    L.append("离线都看不到，不替人猜一个码。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,CPU型号,当前固件,更新方式,编程软件版本,编程电缆,端口波特率,"
                "现象,结论,备注")

_DEMO = """1号机,ST60,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,更新成功版本已变,正常,
2号机,CR40s,V2.3及以上,存储卡,V2.3及以上,不用电缆,不确定,更新成功,正常,FW1+FW7 CRs 没有读卡器
3号机,CR40,V2.2,软件-以太网,V2.3及以上,不用电缆,不确定,,有问题,FW1 CR40 只能用卡
4号机,ST30,V2.2,软件-RS485,低于V2.3,RS232/RS485电缆(3CB30),9.6,按钮是灰的,有问题,FW2+FW3+FW4+FW5
5号机,ST30,V2.3及以上,软件-RS485,低于V2.3,USB-PPI(3DB30),187.5,升成功了,正常,FW4+FW7 软件太旧但结论写正常
6号机,SR40,V2.3及以上,软件-RS485,V2.3及以上,RS232/RS485电缆(3CB30),187.5,能连能下载就是升不了,有问题,FW3 电缆拿错
7号机,ST20,V2.3及以上,软件-RS485,V2.3及以上,USB-PPI(3DB30),9.6,等了一小时,有问题,FW5 默认 9.6K
8号机,ST40,V2.3及以上,软件-RS485,V2.3及以上,USB-PPI(3DB30),187.5,升好了,正常,
9号机,SR20,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,,正常,
10号机,不确定,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,,不确定,判不了：型号不知道
11号机,ST60,不确定,软件-以太网,V2.3及以上,不用电缆,不确定,,不确定,判不了：固件不知道
12号机,ST60,V2.3及以上,软件-RS485,V2.3及以上,不确定,187.5,,不确定,判不了：电缆不知道
13号机,ST60,V2.3及以上,软件-RS485,V2.3及以上,USB-PPI(3DB30),38.4,,不确定,判不了：官方没给这档
,ST60,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,,正常,FW0 设备名空着
15号机,SR60,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,更新中断电了 CPU 变砖了,有问题,FW6 断电不是变砖
"""


def _demo_text() -> str:
    return _DEMO_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="用软件更新固件的型号、前提与耗时核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="型号矩阵、三个前提、四档时间、八条码与判定先后")
    sub.add_parser("paths", help="四步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本固件更新表 CSV")

    p_chk = sub.add_parser("check", help="核对一张固件更新表 CSV")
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
