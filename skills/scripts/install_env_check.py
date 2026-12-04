#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_env_check.py —— 装机这一层：装不进去、界面全是问号。

离线只读。读一张现场表（CSV），判「软件装到一半报 DLL 函数调用失败 /
卸载重装还是同一个错 / 软件打开了但菜单全是『？？？？』」这条链断在哪一环。

唯一依据：官方《编程软件的安装与卸载》materialaggregation_425.html（2024-01-10）
与《编程软件在打开时软件界面显示「？？？？」》materialaggregation_422.html（2024-01-10）。

用法：
  python scripts/install_env_check.py map
  python scripts/install_env_check.py paths
  python scripts/install_env_check.py demo
  python scripts/install_env_check.py check 装机表.csv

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

OS_W7_32 = "Windows 7 32位"
OS_W7_64 = "Windows 7 64位"
OS_W10_64 = "Windows 10 64位"
OS_W10_32 = "Windows 10 32位"
OS_W11 = "Windows 11"
OS_OLD = "XP及以下"
OS_UNK = "不确定"
OSS = (OS_W7_32, OS_W7_64, OS_W10_64, OS_W10_32, OS_W11, OS_OLD, OS_UNK)
# 官方要求清单：Windows 7（32 位和 64 位）、Windows 10（64 位）
OS_IN_LIST = (OS_W7_32, OS_W7_64, OS_W10_64)
# 被清单明确排除：清单写的是「Windows 10（支持64位）」，只支持 64 位
OS_EXCLUDED = (OS_W10_32,)
# 不在清单里，但官方也没说装不上：不断言
OS_UNLISTED = (OS_W11, OS_OLD)
# 官方「必须以管理员权限登录」这句只提到这两个
OS_NEED_ADMIN = (OS_W7_32, OS_W7_64, OS_OLD)

AD_YES = "是"
AD_NO = "否"
AD_UNK = "不确定"
ADS = (AD_YES, AD_NO, AD_UNK)

SV_22 = "V2.2"
SV_OTHER = "其它版本"
SV_UNK = "不确定"
SVS = (SV_22, SV_OTHER, SV_UNK)

PA_YES = "装了"
PA_NO = "没装"
PA_UNK = "不确定"
PAS = (PA_YES, PA_NO, PA_UNK)

OV_YES = "有残留"
OV_NO = "没有残留"
OV_UNK = "不确定"
OVS = (OV_YES, OV_NO, OV_UNK)

BU_YES = "备份了"
BU_NO = "没备份"
BU_UNK = "不确定"
BUS = (BU_YES, BU_NO, BU_UNK)

AR_ALL = "三处都设了"
AR_PART = "没设全"
AR_UNK = "不确定"
ARS = (AR_ALL, AR_PART, AR_UNK)

RT_YES = "重启了"
RT_NO = "没重启"
RT_UNK = "不确定"
RTS = (RT_YES, RT_NO, RT_UNK)

SY_OK = "正常"
SY_FAIL = "装不上"
SY_DLL = "DLL函数调用失败"
SY_Q = "界面问号"
SY_OPEN = "打不开"
SY_UNK = "不确定"
SYS = (SY_OK, SY_FAIL, SY_DLL, SY_Q, SY_OPEN, SY_UNK)
# 官方把「安装中止」与「报告 DLL 函数调用失败」放在同一张报错图下，修法同一条
SY_INSTALL = (SY_FAIL, SY_DLL)

VERDICTS = ("正常", "有风险", "不确定")

MIN_FREE_MB = 350        # 官方：至少 350M 字节的空闲硬盘空间

CHECK_CODES = tuple(f"IE{i}" for i in range(11))
# IE2 判的是「不在官方要求清单里」，不断言装不上；IE7 官方只是「建议」备份；
# IE9 是流程没走完，不是配错了
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["IE2"] = "WARN"
SEVERITY["IE7"] = "WARN"
SEVERITY["IE9"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "IE0": "认不出 / 填错（系统、硬盘、权限、版本、PC ACCESS、残留、备份、区域设置、重启、现象、结论）",
    "IE1": "操作系统被官方明确排除（Windows 10 只支持 64 位）",
    "IE2": "操作系统不在官方要求清单里（Win11 / XP 及以下）",
    "IE3": "空闲硬盘不足 350 M",
    "IE4": "Win7 / XP 上没用管理员权限安装（官方原文是「必须」）",
    "IE5": "旧版卸载不干净就重装（有残留）",
    "IE6": "装 V2.2 却没先卸 PC ACCESS SMART",
    "IE7": "要动注册表清残留，却没先备份",
    "IE8": "界面显示问号，但三处区域设置没设全",
    "IE9": "区域设置改对了，却没重启",
    "IE10": "结论写正常，但这一行有原因、或现象不是正常",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不启动 Micro/WIN SMART、不改注册表、不动本机任何设置",
    "打不开 / 软件停止工作官方这两页都没给修法，不判",
    "Win11 与 XP 及以下只报「不在官方要求清单」，不断言一定装不上",
    "350 M 之外的内存、CPU、显卡要求官方这一页没写，不判",
    "杀毒软件、防火墙、系统补丁的影响官方这两页都没提，不判",
    "安装包是否损坏、是不是原版，不判",
    "注册表里除官方列出的几项之外还有什么，不判",
    "卸载后残留哪些文件官方只说「确保安装目录已经被彻底删除」，不列清单",
    "软件版本与 CPU 固件代次配不配得上归 download-upload.md 的 DN1，本页不判",
    "界面问号是不是缺字体造成的，官方只给了区域设置这一条路，不另开分支",
    "表里填的条件都对、现象却还在时不出结论，只报判不了",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "工位", "电脑", "机器"),
    "os": ("os", "操作系统", "系统", "系统版本", "Windows版本"),
    "disk": ("disk", "空闲硬盘", "硬盘空间", "剩余空间", "C盘空间"),
    "admin": ("admin", "管理员权限安装", "管理员权限", "是否管理员", "管理员"),
    "softver": ("softver", "软件版本", "要装的版本", "版本", "安装版本"),
    "pcaccess": ("pcaccess", "PC ACCESS SMART", "PCACCESS", "PC Access", "PCACCESS SMART"),
    "oldver": ("oldver", "旧版残留", "卸载残留", "残留", "旧版清没清"),
    "backup": ("backup", "改注册表前备份", "注册表备份", "是否备份", "备份"),
    "area": ("area", "区域设置", "系统区域设置", "三处区域设置", "中文设置"),
    "restart": ("restart", "改完重启", "是否重启", "重启"),
    "symptom": ("symptom", "现象", "故障现象", "表现"),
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
def parse_os(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "").replace("_", "")
    if not t:
        return None, "操作系统为空"
    if _unk(t):
        return OS_UNK, None
    # 11 先于 10：「Windows 11」里没有 10，但顺序反了会把 1 当 10 的邻居
    if "11" in t:
        return OS_W11, None
    if "XP" in t or "2000" in t or "2003" in t:
        return OS_OLD, None
    if "10" in t:
        # 64 先判：写成「Windows 10 64位（原装32位）」时，那台机器是 64 位的
        if "64" in t:
            return OS_W10_64, None
        if "32" in t:
            return OS_W10_32, None
        return None, f"操作系统「{raw}」没写位数（Windows 10 要写清 32 位还是 64 位）"
    if "7" in t:
        if "64" in t:
            return OS_W7_64, None
        if "32" in t:
            return OS_W7_32, None
        return None, f"操作系统「{raw}」没写位数（Windows 7 要写清 32 位还是 64 位）"
    return None, (f"操作系统「{raw}」认不出（Windows 7 32位 / Windows 7 64位 / "
                  f"Windows 10 64位 / Windows 10 32位 / Windows 11 / XP及以下）")


def parse_disk(text: str | None) -> tuple[float | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "").replace(",", "").replace("字节", "")
    if not t:
        return None, "空闲硬盘为空"
    if _unk(t) or "没看" in t or "没查" in t:
        return None, "空闲硬盘为空"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|T|GB|G|MB|M)?", t)
    if not m:
        return None, f"空闲硬盘「{raw}」里没有数字"
    val = float(m.group(1))
    unit = (m.group(2) or "").upper()
    if unit in ("TB", "T"):
        mb = val * 1024 * 1024
    elif unit in ("GB", "G"):
        mb = val * 1024
    elif unit in ("MB", "M"):
        mb = val
    else:
        return None, f"空闲硬盘「{raw}」没写单位（写 MB 或 GB）"
    return mb, None


def parse_admin(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "管理员权限安装为空"
    if _unk(t):
        return AD_UNK, None
    # 否定先判：「不是管理员」里含着「是」
    if "不是" in t or "否" in t or "没" in t or "非" in t or "普通" in t:
        return AD_NO, None
    if "是" in t or "有" in t or "管理员" in t:
        return AD_YES, None
    return None, f"管理员权限安装「{raw}」认不出（是 / 否）"


def parse_softver(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "软件版本为空"
    if _unk(t):
        return SV_UNK, None
    # 只有 V2.2 有「先卸 PC ACCESS SMART」这条
    if "2.2" in t:
        return SV_22, None
    if "V2" in t or "V3" in t or "版本" in t or re.search(r"\d+\.\d+", t):
        return SV_OTHER, None
    return None, f"软件版本「{raw}」认不出（V2.2 / 其它版本）"


def parse_pcaccess(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "PC ACCESS SMART为空"
    if _unk(t):
        return PA_UNK, None
    if "没装" in t or "没有" in t or "未装" in t or "没" in t:
        return PA_NO, None
    if "装了" in t or "装过" in t or "有" in t:
        return PA_YES, None
    return None, f"PC ACCESS SMART「{raw}」认不出（装了 / 没装）"


def parse_oldver(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "旧版残留为空"
    if _unk(t):
        return OV_UNK, None
    # 「没有残留」先判：它含着「残留」
    if "没有残留" in t or "没残留" in t or "无残留" in t:
        return OV_NO, None
    # 「没删干净 / 没清干净」是「还有残留」，不能被「干净」两个字吃掉
    if "没删干净" in t or "没清干净" in t or "没卸干净" in t:
        return OV_YES, None
    if "清干净" in t or "干净" in t:
        return OV_NO, None
    if "残留" in t or "没删" in t or "没清" in t or "还在" in t or "留着" in t:
        return OV_YES, None
    return None, f"旧版残留「{raw}」认不出（有残留 / 没有残留）"


def parse_backup(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "改注册表前备份为空"
    if _unk(t):
        return BU_UNK, None
    # 「没备份」先判：它含着「备份」
    if "没备份" in t or "没有备份" in t or "未备份" in t or "没做" in t:
        return BU_NO, None
    if "备份了" in t or "备份过" in t or "备了" in t or "做了" in t:
        return BU_YES, None
    return None, f"改注册表前备份「{raw}」认不出（备份了 / 没备份）"


def parse_area(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "区域设置为空"
    if _unk(t):
        return AR_UNK, None
    # 「没设全」先判：它不含「都设了」，但「只改了格式」这类要归到没设全
    if ("没设全" in t or "没改全" in t or "只改" in t or "只设" in t
            or "一处" in t or "漏" in t):
        return AR_PART, None
    if "三处都设了" in t or "都设了" in t or "设全" in t or "全设" in t or "都改" in t:
        return AR_ALL, None
    return None, (f"区域设置「{raw}」认不出（三处都设了 / 没设全）"
                  f"——三处指格式、位置、管理里的系统区域设置")


def parse_restart(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "改完重启为空"
    if _unk(t):
        return RT_UNK, None
    # 「没重启」先判：它含着「重启」
    if "没重启" in t or "没有重启" in t or "未重启" in t or "没重起" in t:
        return RT_NO, None
    if "重启了" in t or "重启过" in t or "重起了" in t or "重启" in t:
        return RT_YES, None
    return None, f"改完重启「{raw}」认不出（重启了 / 没重启）"


def parse_symptom(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "现象为空"
    if _unk(t):
        return SY_UNK, None
    # DLL 先判：官方那句「报告DLL函数调用失败」里也含「失败」
    if "DLL" in t:
        return SY_DLL, None
    # 打不开先判：「打不开」里没有「装不上」，但「装不上、打不开」会同时出现
    if "打不开" in t or "停止工作" in t or "闪退" in t or "起不来" in t:
        return SY_OPEN, None
    if "问号" in t or "？？？？" in t or "????" in t or "乱码" in t:
        return SY_Q, None
    if "装不上" in t or "装不进去" in t or "装不了" in t or "中止" in t or "失败" in t:
        return SY_FAIL, None
    # 否定先判：「不正常」里含着「正常」
    if "不正常" in t or "有问题" in t:
        return None, f"现象「{raw}」认不出（正常 / 装不上 / DLL函数调用失败 / 界面问号 / 打不开）"
    if "正常" in t or "没问题" in t:
        return SY_OK, None
    return None, (f"现象「{raw}」认不出（正常 / 装不上 / DLL函数调用失败 / "
                  f"界面问号 / 打不开）")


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
    need = ("obj", "os", "symptom", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "os": "操作系统", "symptom": "现象", "verdict": "结论"}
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

        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- IE0 认不出：结论是必需的，空着也算
        if verdict is None:
            _add(findings, "IE0", where, verdict_err or "认不出")
            continue

        os_, os_err = parse_os(r.get("os"))
        disk, disk_err = parse_disk(r.get("disk"))
        admin, ad_err = parse_admin(r.get("admin"))
        softver, sv_err = parse_softver(r.get("softver"))
        pcaccess, pa_err = parse_pcaccess(r.get("pcaccess"))
        oldver, ov_err = parse_oldver(r.get("oldver"))
        backup, bu_err = parse_backup(r.get("backup"))
        area, ar_err = parse_area(r.get("area"))
        restart, rt_err = parse_restart(r.get("restart"))
        symptom, sy_err = parse_symptom(r.get("symptom"))

        # 列里填了认不出的词也归 IE0；空着不算填错
        bad = None
        for msg in (os_err, disk_err, ad_err, sv_err, pa_err, ov_err, bu_err,
                    ar_err, rt_err, sy_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # IE0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "IE0", where, bad)
            continue

        before = len(findings)
        blind_before = len(blind)

        # ---- IE1 / IE2 操作系统
        if os_ is None or os_ == OS_UNK:
            blind.append(f"{where}：操作系统填的是「不确定」或没填，"
                         f"判不出它在不在官方要求清单里")
        elif os_ in OS_EXCLUDED:
            _add(findings, "IE1", where,
                 "操作系统是 Windows 10 32 位。官方要求写的是「操作系统：Windows 7"
                 "（支持32位和64位）和Windows 10（支持64位）」——Windows 10 这一项"
                 "只列了 64 位，32 位是被明确排除的，不是没提。换 64 位系统，"
                 "没有第二个办法")
        elif os_ in OS_UNLISTED:
            _add(findings, "IE2", where,
                 f"操作系统是「{os_}」，不在官方要求清单里（清单只有 Windows 7 的 "
                 f"32/64 位与 Windows 10 的 64 位）。注意这里说的是「不在清单」，"
                 f"不是「一定装不上」——本包不替你外推。装之前先确认这台机器有人"
                 f"装成功过，别拿产线电脑试",
                 sev="WARN")

        # ---- IE3 空闲硬盘
        if disk is None:
            blind.append(f"{where}：空闲硬盘填的是「不确定」或没填，"
                         f"判不出够不够 350 M")
        elif disk < MIN_FREE_MB:
            _add(findings, "IE3", where,
                 f"空闲硬盘只有 {disk:.0f} M（按 1 G = 1024 M 折算）。官方要求"
                 f"「至少350M字节的空闲硬盘空间」——注意是「空闲」，不是总容量："
                 f"C 盘总共 500 G、只剩这么点，照样装不进去。先清空间再装")

        # ---- IE4 管理员权限
        if admin is None or admin == AD_UNK:
            if os_ in OS_NEED_ADMIN:
                blind.append(f"{where}：管理员权限装没装填的是「不确定」或没填，"
                             f"判不出这一步过没过")
        elif admin == AD_NO and os_ in OS_NEED_ADMIN:
            _add(findings, "IE4", where,
                 f"在 {os_} 上没用管理员权限安装。官方原话：「要在Windows XP或"
                 f"Windows 7操作系统上安装STEP 7-Micro/WIN SMART ，必须以管理员权限"
                 f"登录。」——是「必须」，不是「建议」。表现就是装到一半中止或报 "
                 f"DLL 函数调用失败，跟残留问题长得一样，但成因不同")

        # ---- 症状分支
        if symptom is None or symptom == SY_UNK:
            blind.append(f"{where}：现象填的是「不确定」或没填，判不出这一行在问哪一类")
        elif symptom in SY_INSTALL:
            # 官方把「安装中止」与「报告DLL函数调用失败」当同一条，修法一样
            if oldver is None or oldver == OV_UNK:
                blind.append(f"{where}：旧版残留填的是「不确定」或没填，"
                             f"判不出是「没清干净」还是「第一次装就失败」")
            elif oldver == OV_YES:
                _add(findings, "IE5", where,
                     "旧版卸载不干净就重装了。官方的修法不是再装一遍，是清安装信息："
                     "管理员登录 → regedit → 删 InstallShield_{GUID} 项下的 "
                     "UninstallString 指向的内容 → 「确保STEP 7-Micro/WIN SMART的"
                     "安装目录已经被彻底删除」。残留不清，装多少次都停在同一个地方")

            if softver is None or softver == SV_UNK:
                blind.append(f"{where}：软件版本填的是「不确定」或没填，"
                             f"判不出这条「先卸 PC ACCESS SMART」适不适用")
            elif softver == SV_22:
                if pcaccess is None or pcaccess == PA_UNK:
                    blind.append(f"{where}：装没装 PC ACCESS SMART 填的是「不确定」"
                                 f"或没填，判不出 V2.2 那条专有修法适不适用")
                elif pcaccess == PA_YES:
                    _add(findings, "IE6", where,
                         "装的是 V2.2，机器上还有 PC ACCESS SMART。官方为 V2.2 单独"
                         "给了这条：「卸载PC ACCESS SMART软件后重新安装STEP "
                         "7-MicroWIN SMART V2.2软件」。先卸它再装，别在这台机器上"
                         "反复重装")

            # IE7 排在 IE6 之后：码的顺序与 _CODE_DESC 一致，读输出时不用来回跳
            if oldver == OV_YES:
                if backup is None or backup == BU_UNK:
                    blind.append(f"{where}：改注册表前备没备份填的是「不确定」或没填，"
                                 f"判不出有没有留退路")
                elif backup == BU_NO:
                    _add(findings, "IE7", where,
                         "要动注册表清残留，却还没备份。官方自己的话是「我们对直接"
                         "修改注册表不做任何担保，因为这完全是用户自己的责任。建议"
                         "无论如何先对注册表进行备份」——不改代码不改配置，但删错了"
                         "项没有后悔药。先导出一份再动手",
                         sev="WARN")

        elif symptom == SY_Q:
            if area is None or area == AR_UNK:
                blind.append(f"{where}：区域设置填的是「不确定」或没填，"
                             f"判不出那三处改没改")
            elif area == AR_PART:
                _add(findings, "IE8", where,
                     "界面显示「？？？？」而区域设置没设全。官方给的是三处一起改："
                     "① 格式选项卡 → 中文（简体，中国）② 位置选项卡 → 中国 "
                     "③ 管理选项卡 → 更改系统区域设置 → 中文（简体，中国）。"
                     "只改「格式」不管用：管非 Unicode 程序取字符集的是第 ③ 处。"
                     "这是操作系统的事，不是软件装坏了，重装多少次都是问号")
            elif area == AR_ALL:
                if restart is None or restart == RT_UNK:
                    blind.append(f"{where}：改完重启填的是「不确定」或没填，"
                                 f"判不出生效了没有")
                elif restart == RT_NO:
                    _add(findings, "IE9", where,
                         "三处区域设置都改对了，但还没重启。官方原话是「按照相关提示，"
                         "重启电脑后，软件即可显示正常」——重启前打开看到的还是问号，"
                         "很容易被当成「方法无效」而放弃。先重启再看")

        elif symptom == SY_OPEN:
            pass  # 官方这两页都没给「打不开」的修法，不编一个出来

        # ---- 现象不是「正常」，可表里填的条件都对
        if (symptom in (SY_FAIL, SY_DLL, SY_Q, SY_OPEN)
                and len(findings) == before and len(blind) == blind_before):
            if symptom == SY_OPEN:
                blind.append(f"{where}：现象是「打不开 / 软件停止工作」。官方这两页"
                             f"都没给这一条的修法，本包不编一个出来——"
                             f"表里问到的条件都对，断在表没问到的环节")
            else:
                blind.append(f"{where}：现象是「{symptom}」，但表里填的条件都对——"
                             f"说明断在表没问到的环节（安装包损坏、系统补丁、"
                             f"组策略与权限、杀毒软件、注册表里的其它项），"
                             f"这些表里没有列，判不了")

        # ---- IE10 对账
        if verdict == "正常" and (len(findings) > before
                                  or symptom not in (None, SY_OK, SY_UNK)):
            _add(findings, "IE10", where,
                 "结论写的是「正常」，但这一行要么有上面列出的原因，"
                 "要么现象不是「正常」。先把结论改成有风险再往下查")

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
        out.append("  操作系统在官方要求清单里；空闲硬盘够 350 M；Win7 与 XP 上是管理员权限装的；")
        out.append("  旧版卸载干净了；装 V2.2 之前卸了 PC ACCESS SMART；三处区域设置都是中文（简体，中国）"
                   "且重启过。")
        out.append("  注意这只是说表里填的对得上：打不开、杀毒软件、安装包本身，都不在这里判。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("装机这一层：装不进去、界面全是问号、卸载卸不干净，十一条码")
    L.append("")
    L.append("依据：官方《编程软件的安装与卸载》materialaggregation_425.html（2024-01-10）、")
    L.append("      《编程软件在打开时软件界面显示「？？？？」》materialaggregation_422.html（2024-01-10）")
    L.append("")
    L.append("一、先分清三种「用不了」")
    L.append("  装不进去：安装中止，或弹 DLL 函数调用失败（官方当成同一条）")
    L.append("  装进去了但界面不对：菜单按钮全是「？？？？」（操作系统区域设置的事）")
    L.append("  装好了界面也对但连不上 CPU：不是这一层，去 cannot-seek-cpu.md")
    L.append("  第二条最容易被误判成「软件装坏了」，于是重装换包换电脑，全不管用")
    L.append("")
    L.append("二、官方硬数字")
    L.append("  操作系统：Windows 7（32 位和 64 位）、Windows 10（64 位）")
    L.append("  空闲硬盘：至少 350 M 字节")
    L.append("  Win XP / Win 7 上安装：必须以管理员权限登录（是「必须」）")
    L.append("  卸载完成后：一般需要重新启动 Windows")
    L.append("")
    L.append("三、操作系统清单怎么用")
    L.append("  Win7 32 位 / Win7 64 位 / Win10 64 位：在清单里")
    L.append("  Win10 32 位：被明确排除（清单写的是「Windows 10（支持64位）」）")
    L.append("  Win11 / XP 及以下：不在清单里，但不断言装不上（IE2 报 WARN）")
    L.append("  官方口径有一处不一致：要求清单里没有 XP，而安装那一节写「要在")
    L.append("  Windows XP 或 Windows 7 操作系统上安装…必须以管理员权限登录」")
    L.append("  本包按清单判，把这处矛盾标出来，不据此断言 XP 受支持")
    L.append("")
    L.append("四、350 M 是「空闲」不是「总共」")
    L.append("  C 盘总共 500 G、只剩 200 M，照样装不上")
    L.append("  350 M 是下限，贴着它装等于下一次编译就卡住")
    L.append("")
    L.append("五、装不上：官方的两条修法")
    L.append("  通用：清安装信息 —— 管理员登录 → regedit → 找 InstallShield_{GUID}")
    L.append("  项 → 双击 UninstallString → 复制数值数据 → 运行 → 确定 → 换下一条")
    L.append("  → 确保安装目录已经被彻底删除")
    L.append("  32 位路径下官方给了 2 个 GUID，Win7 64 位的 Wow6432Node 下给了 3 个")
    L.append("  注册表项不一定都有，只对能找到的操作，找不到不是失败")
    L.append("  V2.2 专有：先卸 PC ACCESS SMART 再装；或搜 202.0.174.1 删相关条目")
    L.append("  官方免责：不建议直接改注册表，建议先备份（本包据此把没备份报 WARN）")
    L.append("")
    L.append("六、界面问号：三处 + 重启")
    L.append("  ① 格式选项卡 → 中文（简体，中国）")
    L.append("  ② 位置选项卡 → 中国")
    L.append("  ③ 管理选项卡 → 更改系统区域设置 → 中文（简体，中国）")
    L.append("  ④ 重启电脑")
    L.append("  只改 ① 不管用：管非 Unicode 程序取字符集的是 ③")
    L.append("  改完不重启，打开看到的还是问号，会被当成「方法无效」")
    L.append("")
    L.append("七、十一条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("八、判定先后")
    L.append("  IE0 -> IE1/IE2 -> IE3 -> IE4 -> 症状分支 -> IE10")
    L.append("  IE0 命中后后面的码不再判：连填的是什么都不知道，后面的判据无从谈起。")
    L.append("  装不上这一类走 IE5/IE6/IE7；问号这一类走 IE8/IE9；打不开只报判不了。")
    L.append("")
    L.append("九、表要哪些列")
    L.append("  设备、操作系统、空闲硬盘、管理员权限安装、软件版本、PC ACCESS SMART、")
    L.append("  旧版残留、改注册表前备份、区域设置、改完重启、现象、结论、备注")
    L.append("  必需：设备、操作系统、现象、结论。其余按情况填，填了才判。")
    L.append("  操作系统写「Windows 7 32位 / Windows 7 64位 / Windows 10 64位 /")
    L.append("  Windows 10 32位 / Windows 11 / XP及以下」，必须写清位数；")
    L.append("  空闲硬盘写「350MB / 20GB」，要带单位；")
    L.append("  管理员权限安装写「是 / 否」；软件版本写「V2.2 / 其它版本」；")
    L.append("  PC ACCESS SMART 写「装了 / 没装」；旧版残留写「有残留 / 没有残留」；")
    L.append("  改注册表前备份写「备份了 / 没备份」；")
    L.append("  区域设置写「三处都设了 / 没设全」；改完重启写「重启了 / 没重启」；")
    L.append("  现象写「正常 / 装不上 / DLL函数调用失败 / 界面问号 / 打不开」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("软件用不了的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先问「卡在哪一层」")
    L.append("  装不进去 / 装进去了界面不对 / 装好了连不上 CPU，三件事的排查方向完全不同。")
    L.append("  能排除：把「区域设置」当成「软件装坏了」这一类误判。")
    L.append("")
    L.append("二、看操作系统在不在清单里")
    L.append("  清单只有 Win7 的 32/64 位与 Win10 的 64 位。Win10 32 位是明确排除的。")
    L.append("  能排除：系统本身不支持这一类，以及后面所有「重装试试」的无效劳动。")
    L.append("")
    L.append("三、看空闲硬盘够不够 350 M")
    L.append("  是「空闲」不是「总共」。")
    L.append("  能排除：空间不足导致的安装中止。")
    L.append("")
    L.append("四、看权限")
    L.append("  Win7 与 XP 上必须以管理员权限登录，这不是建议。")
    L.append("  能排除：权限不足导致的「装到一半中止 / DLL 函数调用失败」。")
    L.append("")
    L.append("五、看残留与 PC ACCESS SMART")
    L.append("  旧版没清干净，装多少次都停在同一个地方；V2.2 要先卸 PC ACCESS SMART。")
    L.append("  能排除：残留与版本冲突这两类。动注册表前先备份。")
    L.append("")
    L.append("顺序为什么不能反：第一步定「这是哪一类问题」，第二步到第四步判「环境够不够」，")
    L.append("第五步才轮到「上一个版本留下的东西」。前面不成立的时候，后面填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,操作系统,空闲硬盘,管理员权限安装,软件版本,PC ACCESS SMART,"
                "旧版残留,改注册表前备份,区域设置,改完重启,现象,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    W7_32, W7_64 = "Windows 7 32位", "Windows 7 64位"
    W10_64, W10_32 = "Windows 10 64位", "Windows 10 32位"
    W11, OLD = "Windows 11", "XP及以下"
    A_Y, A_N = "是", "否"
    V22, VOTHER = "V2.2", "其它版本"
    P_Y, P_N = "装了", "没装"
    O_Y, O_N = "有残留", "没有残留"
    B_Y, B_N = "备份了", "没备份"
    R_ALL, R_PART = "三处都设了", "没设全"
    T_Y, T_N = "重启了", "没重启"
    S_OK, S_FAIL, S_DLL = "正常", "装不上", "DLL函数调用失败"
    S_Q, S_OPEN = "界面问号", "打不开"

    def add(obj, os_, disk, admin, sv, pa, ov, bu, ar, rt, sy, verdict, note):
        R.append([obj, os_, disk, admin, sv, pa, ov, bu, ar, rt, sy, verdict, note])

    # ---- 干净行（三行）
    add("设备A", W10_64, "350MB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "正好 350 M，官方下限，不算不足")
    add("设备B", W7_32, "20GB", A_Y, V22, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "Win7 32 位 + 管理员，V2.2 但没装 PC ACCESS")
    add("设备C", W7_64, "0.5GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "0.5 G 折 512 M，够")

    # ---- IE0 认不出（三行）
    add("设备D", "新系统", "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE0：操作系统认不出")
    add("设备E", W10_64, "很大", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE0：空闲硬盘里没有数字")
    add("设备F", "Windows 7", "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE0：Win7 没写位数")

    # ---- IE1 被明确排除（两行）
    add("设备G", W10_32, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE1：Win10 32 位，清单只支持 64 位")
    add("设备H", W10_32, "20GB", A_N, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE1：Win10 上官方没要求管理员，所以不报 IE4")

    # ---- IE2 不在清单（两行）
    add("设备I", W11, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE2：Win11 不在清单，WARN 不是 ERROR")
    add("设备J", OLD, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE2：XP 不在清单，但同页另一处提过 XP")

    # ---- IE3 硬盘不足（两行）
    add("设备K", W10_64, "349MB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE3：差 1 M 也不够")
    add("设备L", W10_64, "0.3GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE3：0.3 G 折 307 M")

    # ---- IE4 权限（两行）
    add("设备M", W7_32, "20GB", A_N, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_FAIL, "有风险", "IE4：Win7 上不是管理员")
    add("设备N", OLD, "20GB", A_N, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_FAIL, "有风险", "IE2+IE4：XP 不在清单且没管理员")

    # ---- IE5 残留（两行）
    add("设备O", W10_64, "20GB", A_Y, VOTHER, P_N, O_Y, B_Y, R_ALL, T_Y,
        S_FAIL, "有风险", "IE5：有残留，备份过所以不报 IE7")
    add("设备P", W10_64, "20GB", A_Y, VOTHER, P_N, O_Y, B_N, R_ALL, T_Y,
        S_DLL, "有风险", "IE5+IE7：有残留且没备份")

    # ---- IE6 V2.2 与 PC ACCESS（两行）
    add("设备Q", W10_64, "20GB", A_Y, V22, P_Y, O_N, B_Y, R_ALL, T_Y,
        S_FAIL, "有风险", "IE6：V2.2 装过 PC ACCESS SMART")
    add("设备R", W7_64, "20GB", A_Y, V22, P_Y, O_Y, B_Y, R_ALL, T_Y,
        S_DLL, "有风险", "IE5+IE6：残留与 PC ACCESS 同时存在")

    # ---- IE8 区域设置没设全（两行）
    add("设备S", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_PART, T_Y,
        S_Q, "有风险", "IE8：只改了格式那一处")
    add("设备T", W7_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_PART, T_N,
        S_Q, "有风险", "IE8：没设全，重启与否都不影响判据")

    # ---- IE9 改对了没重启（两行）
    add("设备U", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_N,
        S_Q, "有风险", "IE9：三处都改了但没重启")
    add("设备V", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_N,
        S_Q, "正常", "IE9+IE10：没重启还说正常")

    # ---- IE10 对账（两行）
    add("设备W", W10_32, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "IE1+IE10：系统被排除还说正常")
    add("设备X", W10_64, "349MB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "IE3+IE10：空间不够还说正常")

    # ---- 一条行上叠好几个（三行）
    add("设备AD", W7_64, "349MB", A_Y, V22, P_Y, O_Y, B_N, R_ALL, T_Y,
        S_DLL, "有风险", "IE3+IE5+IE6+IE7：空间、残留、PC ACCESS、没备份")
    add("设备AE", W10_32, "0.3GB", A_N, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "正常", "IE1+IE3+IE10：系统被排除、空间不够、还说正常")
    add("设备AF", W7_32, "20GB", A_N, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "IE4 单独命中：Win7 没管理员，现象还没出来")

    # ---- 判不了的行（五行）
    add("设备Y", "不确定", "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "操作系统不确定")
    add("设备Z", W10_64, "", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OK, "有风险", "空闲硬盘没填")
    add("设备AA", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_OPEN, "有风险", "打不开：官方这两页都没给修法")
    add("设备AB", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_FAIL, "有风险", "装不上但条件都对，断在表没问到的环节")
    add("设备AC", W10_64, "20GB", A_Y, VOTHER, P_N, O_N, B_Y, R_ALL, T_Y,
        S_Q, "有风险", "问号但三处都改了也重启了，断在表没问到的环节")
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
        description="装机这一层：装不进去、界面全是问号的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三种用不了、官方硬数字、两条修法、十一条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出样本 CSV")

    p_chk = sub.add_parser("check", help="核对现场装机表")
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
