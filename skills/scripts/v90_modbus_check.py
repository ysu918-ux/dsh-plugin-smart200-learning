#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v90_modbus_check.py — S7-200 SMART 的 V90 Modbus Library 接口核对（离线只读）。

一句话：这套库不用写位控程序，也不用查 V90 的参数号——但「把子程序拷进项目」这件事
本身有四道坎：拷几份、缓冲区放哪、怎么触发、给什么控制字。四道坎都写错了才报错，
只写错一道时现象一律是「轴不动」，看不出是哪一道。

> 「S7-200 SMART V90 Modbus Library 可以支持速度及内部位置控制，所有的功能块都编写
> 成了子程序，使用时只需将相应的子程序拷贝到项目中即可， 但要注意避免使用与子程序中
> 重复的地址。」

> 「CTW：WORD V90 驱动MBUS通讯控制字（40100），第0位SON_OFF1必须需要0-->1才能伺服
> 使能；输入：16#41E-16#41F与V90中的40100一致」

> 「位置模式给出 16#40E 到 16#40F，驱动使能，第0位SON_OFF1必须需要0-->1才能伺服使能；
> 然后再给出16#41F，使得STEP_ACC有一个触发上升沿」

> 「然后再给出16#240F，寻找参考点；用REFOK来判断寻参成功后，再给出16#46F，执行绝对
> 定位操作。」

> 「一定要在寻参成功后，即"REFOK"为1后，才可执行绝对定位。」

> 「COM_EN：Bool MBUS通讯触发信号， 上升沿有效，触发一次COM_EN信号，子程序中通讯操作
> 轮询一次」

> 「程序里面不能多个轴使用一个子程序，如要增加新的轴可通过拷贝增加新的子程序，每一个
> 轴对应一个子程序」

包内 `modbus-master.md` 讲 MBUS_MSG 的轮询时序与资源，`modbus-mapping.md` 判点表地址，
`v90-abs.md` 讲 PTI 加 USS 读绝对值，`epos.md` 讲 V90 PN 的报文控制。这一篇只讲
**这套 Modbus 子程序的接口自不自洽**。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `modbus_map.py` | 点表地址、区上限、库数据区重叠 | 那是从站库的映射，不是 V90 子程序 |
| `modbus-master.md` | MBUS_MSG 的 Timeout、轮询、错误码 | 管指令怎么调，不管 V90 侧的接口 |
| `v90_abs_check.py` | PTI 加 USS 读绝对值编码器 | 那条链走 USS，不走 Modbus RTU |
| `epos_check.py` | V90 PN 的 EPOS 报文控制 | 那是 PROFINET 闭环，不是串口 |

官方页（西门子下载中心，2024-01-05）：
《V90 Modbus Library》`materialaggregation_140`。

用法
----
    python v90_modbus_check.py map
    python v90_modbus_check.py paths
    python v90_modbus_check.py demo
    python v90_modbus_check.py check 接口表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、控制模式或控制字序列或速度给定类型
或子程序或缓冲区或间隔或触发或寻参或通信速率或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 轴号, 控制模式, 控制字序列, 速度给定类型, 子程序, 缓冲区,
    缓冲区间隔, COM_EN 触发, 寻参完成 REFOK, 通信速率一致, 结论, 备注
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
# official：三种控制，两处「速度/内部位置」的说法在原文里是并列的两节
MODES = ("速度", "相对定位", "绝对定位", "不确定")
MODE_SPEED = "速度"
MODE_REL = "相对定位"
MODE_ABS = "绝对定位"
POS_MODES = (MODE_REL, MODE_ABS)

# official：每种模式的控制字序列，第 0 位 SON_OFF1 要 0 -> 1
#   速度     「16#41E-16#41F与V90中的40100一致」
#   相对定位 「位置模式给出 16#40E 到 16#40F…然后再给出16#41F」
#   绝对定位 「16#40E 到 16#40F…然后再给出16#240F…再给出16#46F」
SEQ = {
    MODE_SPEED: ("41E", "41F"),
    MODE_REL: ("40E", "40F", "41F"),
    MODE_ABS: ("40E", "40F", "240F", "46F"),
}

# 文案里点模式时用的说法，与原文的节名对齐
DISP = {MODE_SPEED: "速度控制", MODE_REL: "相对定位", MODE_ABS: "绝对定位"}

# official：每一步在原文里干什么——缺了哪一步就照这一步说
ROLE = {
    MODE_SPEED: {
        "41E": "第 0 位 SON_OFF1 还是 0 的那一步",
        "41F": "第 0 位翻成 1、伺服使能的那一步",
    },
    MODE_REL: {
        "40E": "驱动使能之前 SON_OFF1 还是 0 的那一步",
        "40F": "驱动使能、SON_OFF1 翻成 1 的那一步",
        "41F": "触发 STEP_ACC 上升沿的那一步",
    },
    MODE_ABS: {
        "40E": "驱动使能之前 SON_OFF1 还是 0 的那一步",
        "40F": "驱动使能、SON_OFF1 翻成 1 的那一步",
        "240F": "寻找参考点的那一步",
        "46F": "执行绝对定位的那一步",
    },
}

# 次序为什么不能反，也按模式说
ORDER_WHY = {
    MODE_SPEED: "先 16#41E 再 16#41F，第 0 位才有那个 0 -> 1",
    MODE_REL: "先 16#40E 到 16#40F 让驱动使能，再给 16#41F 触发 STEP_ACC",
    MODE_ABS: "先 16#40E 到 16#40F 让驱动使能，再给 16#240F 找参考点，"
              "等 REFOK 之后才给 16#46F",
}

# official：速度模式 SpeedSet 是 Real 百分比，位置模式是 Dint 的 LU/MIN
SPD_TYPES = ("实数百分比", "双字LU每分", "不确定")
SPD_EXPECT = {MODE_SPEED: "实数百分比", MODE_REL: "双字LU每分",
              MODE_ABS: "双字LU每分"}

# official：「每一个轴对应一个子程序」
SUBS = ("每轴一份", "多轴共用", "不确定")

# official：「格式必须为 &VB」
BUF_KINDS = ("指针", "缺&", "不是VB指针", "不确定")

# official：速度模式「建议每个周间隔50 Bytes」，位置模式「建议每个间隔100 Bytes」
GAP_SUGGEST = {MODE_SPEED: 50, MODE_REL: 100, MODE_ABS: 100}

# official：「COM_EN…上升沿有效」
TRIGS = ("上升沿", "电平保持", "不确定")

# official：绝对定位「一定要在寻参成功后，即"REFOK"为1后」
REFOK = ("是", "否", "不适用", "不确定")

# official：「Modbus 初始化，设置的通信速率要与V90中的设置一致」
YESNO = ("是", "否", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"VM{i}" for i in range(10))
# VM7 判的是原文里的「建议」，不是硬约束，所以只有它是 WARN
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["VM7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "VM0": "认不出与填错（控制模式、控制字序列、速度给定类型、子程序、缓冲区、"
           "间隔、触发、寻参、通信速率、结论）",
    "VM1": "控制字序列与模式不符（缺步或次序不对）",
    "VM2": "绝对定位没等 REFOK=1 就发 16#46F",
    "VM3": "速度给定类型与模式不符（速度要 Real 百分比，位置要 Dint 的 LU/MIN）",
    "VM4": "控制字序列里出现该模式不该有的码",
    "VM5": "多轴共用一个子程序",
    "VM6": "缓冲区不是 &VB 指针",
    "VM7": "缓冲区间隔小于官方建议（速度 50、位置 100 字节）",
    "VM8": "COM_EN 不是上升沿触发",
    "VM9": "通信速率与 V90 的设置不一致",
}

BOUNDARY = [
    "只判这一行填的接口与序列自不自洽，不读工程、不连设备、不改驱动器参数",
    "从站地址、MBUS_MSG 的 Timeout 与轮询时序、库数据区那 781 字节归 "
    "modbus-master.md 与 modbus_map.py；这一篇只判「通信速率有没有和 V90 对上」这一句",
    "V90 PN 走 PROFINET 的 EPOS 报文控制归 epos.md，USS 指令本身归 uss.md，"
    "PTI 脉冲加 ABSPOS 读绝对值归 v90-abs.md——这三条都不走这个库",
    "子程序内部占用了哪些地址、库文件里到底占多少字节，要打开 MBUS_GMC_CN_V2_0_Sample.7z "
    "才知道，这一篇只按官方给的建议间隔比",
    "控制字 40100 每一位的含义原文是图片，这一篇只按原文点名的六个码判，"
    "不判其它位，也不判 40101 的位域",
    "速度给定的百分比换算（额定 3000 时给 20 就是 600）是原文举的例子，"
    "实际额定转速按电机铭牌，这一篇不判换算结果",
    "V90 上的参数号（P29004 等）设没设、改完有没有重启生效，不判",
    "轴实际走没走到位、定位精度、有没有丢步，要在设备上量，不判",
    "多轴同时动作时的实时性（原文「由于Modbus RTU 是串口通信，实时响应与直接脉冲控制"
    "相比要慢，特别是控制多轴时」）没有给数值，不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "axis": ("axis", "轴号", "轴", "轴名", "子程序名"),
    "mode": ("mode", "控制模式", "模式", "控制方式", "运动模式"),
    "ctw": ("ctw", "控制字序列", "控制字", "40100", "序列", "CTW"),
    "spd": ("spd", "速度给定类型", "速度给定", "SpeedSet", "给定类型"),
    "sub": ("sub", "子程序", "子程序份数", "拷贝份数", "子程序复用"),
    "buf": ("buf", "缓冲区", "COM_Buf", "通讯缓冲区", "缓冲"),
    "gap": ("gap", "缓冲区间隔", "间隔", "间隔字节", "每轴间隔"),
    "trig": ("trig", "COM_EN 触发", "COM_EN", "触发方式", "触发"),
    "refok": ("refok", "寻参完成 REFOK", "REFOK", "寻参完成", "寻参"),
    "baud": ("baud", "通信速率一致", "通信速率", "波特率一致", "速率一致"),
    "verdict": ("verdict", "结论", "判断", "诊断结论", "有没有风险"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def _unknown(u: str) -> bool:
    return u in ("不确定", "不知道", "说不清", "待查", "不清楚", "不详")


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "相对" in u:
        return MODE_REL, None
    if "绝对" in u:
        return MODE_ABS, None
    if "速度" in u:
        return MODE_SPEED, None
    if "位置" in u or "定位" in u:
        return None, (f"控制模式「{s}」认不出——原文把内部位置控制分成相对定位与"
                      "绝对定位两节，要写清是哪一种")
    return None, (f"控制模式「{s}」认不出——只认 速度 / 相对定位 / 绝对定位 / 不确定")


_SEP = re.compile(r"(?:→|->|＞|>|—|－|-|~|～|到|，|,|、|；|;|\s)+")


def parse_ctw(text: str | None) -> tuple[list[str] | None, str | None]:
    """控制字序列：只认 16#41E 这种码，按给定顺序返回。"""
    s = _s(text)
    if not s:
        return [], None
    if _unknown(s.replace(" ", "")):
        return ["不确定"], None
    # 空格本身也是分隔符，所以先去 16# 再按分隔符切，不能先把空格吃掉
    body = s.upper().replace("16#", "")
    toks = [t for t in _SEP.split(body) if t]
    if not toks:
        return None, f"控制字序列「{s}」认不出——写成 16#41E→16#41F 这种"
    for t in toks:
        if not re.fullmatch(r"[0-9A-F]{3,4}", t):
            return None, (f"控制字序列里的「{t}」认不出——只认 16#41E 这种三个十六进制"
                          "位、或 16#240F 这种四个十六进制位的码")
    return toks, None


def parse_spd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "实数" in u or "REAL" in u.upper() or "百分比" in u or "%" in u:
        return "实数百分比", None
    if ("双字" in u or "DINT" in u.upper() or "LU" in u.upper()
            or "每分" in u or "MIN" in u.upper()):
        return "双字LU每分", None
    return None, (f"速度给定类型「{s}」认不出——只认 实数百分比 / 双字LU每分 / 不确定")


def parse_sub(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 「共用」先判：「每个轴一份」里没有「共用」，但「多轴共用一个」里含着「一个」
    if ("共用" in u or "公用" in u or "共享" in u or "同一个子程序" in u
            or "一份调" in u):
        return "多轴共用", None
    if ("每轴" in u or "每个轴" in u or "各一份" in u or "独立" in u
            or "一份" in u):
        return "每轴一份", None
    return None, f"子程序「{s}」认不出——只认 每轴一份 / 多轴共用 / 不确定"


def parse_buf(text: str | None) -> tuple[dict | None, str | None]:
    """缓冲区：必须是 &VB 指针。"""
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return {"kind": "不确定", "addr": "不确定"}, None
    if u.startswith("&"):
        rest = u[1:]
        if re.fullmatch(r"VB\d+", rest):
            return {"kind": "指针", "addr": rest}, None
        if re.fullmatch(r"[VML]?[BWD]?\d+", rest):
            return {"kind": "不是VB指针", "addr": rest}, None
        return None, f"缓冲区「{s}」认不出——写成 &VB6000 这种"
    if re.fullmatch(r"[VML]?[BWD]?\d+", u):
        return {"kind": "缺&", "addr": u}, None
    return None, f"缓冲区「{s}」认不出——写成 &VB6000 这种"


def parse_gap(text: str | None) -> tuple[int | str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    m = re.search(r"\d+", u)
    if not m:
        return None, f"缓冲区间隔「{s}」认不出——写成 50 这种字节数"
    return int(m.group(0)), None


def parse_trig(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定与「常 ON」先判：「上升沿」里没有这些词
    if ("电平" in u or "常ON" in u.upper() or "常1" in u or "常通" in u
            or "一直" in u or "保持" in u or "持续" in u):
        return "电平保持", None
    if "上升沿" in u or "脉冲" in u or "沿触发" in u or "边沿" in u:
        return "上升沿", None
    return None, f"COM_EN 触发「{s}」认不出——只认 上升沿 / 电平保持 / 不确定"


def parse_refok(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if "不适用" in u or "无关" in u or "没有这项" in u:
        return "不适用", None
    # 布尔先判否：「没等」里含着「等」
    if ("否" in u or "没" in u or "未" in u or "不" in u):
        return "否", None
    if "是" in u or "等" in u or "有" in u or "成功" in u:
        return "是", None
    return None, f"寻参完成 REFOK「{s}」认不出——只认 是 / 否 / 不适用 / 不确定"


def parse_yesno(text: str | None, label: str) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「不一致」里含着「一致」
    if "否" in u or "没" in u or "未" in u or "不" in u:
        return "否", None
    if "是" in u or "一致" in u or "对得上" in u or "有" in u:
        return "是", None
    return None, f"{label}「{s}」认不出——只认 是 / 否 / 不确定"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    if ("正常" in u or "没问题" in u or "无风险" in u or "没有风险" in u
            or "不危险" in u):
        return "正常", None
    if "风险" in u or "有问题" in u or "异常" in u:
        return "有风险", None
    return None, f"结论「{s}」认不出——只认 正常 / 有风险 / 不确定"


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
    need = ("seg", "mode", "ctw", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "mode": "控制模式", "ctw": "控制字序列",
              "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_seg"] = _s(r.get("seg")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    seg = r.get("_seg") or r.get("seg") or "?"
    return f"第 {seg} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _seq_text(mode: str) -> str:
    return " -> ".join("16#" + c for c in SEQ[mode])


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        mode, e_mode = parse_mode(r.get("mode"))
        ctw, e_ctw = parse_ctw(r.get("ctw"))
        spd, e_spd = parse_spd(r.get("spd"))
        sub, e_sub = parse_sub(r.get("sub"))
        buf, e_buf = parse_buf(r.get("buf"))
        gap, e_gap = parse_gap(r.get("gap"))
        trg, e_trg = parse_trig(r.get("trig"))
        ref, e_ref = parse_refok(r.get("refok"))
        baud, e_baud = parse_yesno(r.get("baud"), "通信速率一致")
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- VM0 认不出与填错
        errs = [e for e in (e_mode, e_ctw, e_spd, e_sub, e_buf, e_gap,
                            e_trg, e_ref, e_baud, e_vd) if e]
        if errs:
            _add(findings, "VM0", where, errs[0])
            continue

        ctw_unknown = ctw == ["不确定"]
        buf_kind = buf["kind"] if buf else None

        # ---- VM9 通信速率不一致（通不上，后面全白搭）
        if baud == "否":
            _add(findings, "VM9", where,
                 "通信速率与 V90 的设置不一致——官方「Modbus 初始化，设置的通信速率"
                 "要与V90中的设置一致」。速率对不上时子程序轮询拿不到回包，Done 永远"
                 "不置位，现象是轴完全不动，而控制字写得再对也没机会生效")
            continue

        # ---- VM8 COM_EN 不是上升沿
        if trg == "电平保持":
            _add(findings, "VM8", where,
                 "COM_EN 是电平保持——官方「COM_EN：Bool MBUS通讯触发信号， 上升沿"
                 "有效，触发一次COM_EN信号，子程序中通讯操作轮询一次」。常 ON 就是"
                 "每个扫描触发一次轮询，通讯队列越堆越长，Done 也就失去意义了")
            continue

        # ---- VM5 多轴共用一个子程序
        if sub == "多轴共用":
            _add(findings, "VM5", where,
                 "多轴共用一个子程序——官方「程序里面不能多个轴使用一个子程序，如要"
                 "增加新的轴可通过拷贝增加新的子程序，每一个轴对应一个子程序」。一份"
                 "调三次时，两个轴的轮询状态与缓冲区会互相覆盖，现象是轴偶发乱走")
            continue

        # ---- VM6 缓冲区不是 &VB 指针
        if buf_kind == "缺&":
            _add(findings, "VM6", where,
                 f"缓冲区写的是 {buf['addr']}（缺 &）——官方「COM_Buf：DWORD MBUS读写"
                 "操作缓冲区，指针变量 格式必须为 &VB」。少了 & 传进去的是一个数值，"
                 "不是地址，子程序会往那个数值当地址去写")
            continue
        if buf_kind == "不是VB指针":
            _add(findings, "VM6", where,
                 f"缓冲区写的是 &{buf['addr']}，不是 &VB——官方「格式必须为 &VB」。"
                 "&VW 是字地址、&VD 是双字地址，按字节累加的轮询会错位；&M 与 &L 也"
                 "不是原文给的那一种")
            continue

        # ---- VM1 控制字序列缺步或次序不对
        if mode in SEQ and not ctw_unknown:
            want = SEQ[mode]
            missing = [c for c in want if c not in ctw]
            if missing:
                lost = "；".join(f"16#{c} 是{ROLE[mode][c]}"
                                 for c in missing)
                _add(findings, "VM1", where,
                     f"控制字序列缺了 {', '.join('16#' + c for c in missing)}——"
                     f"官方{DISP[mode]}这一节给的是 {_seq_text(mode)}。{lost}。"
                     "少一步就走不到那个状态")
                continue
            order = [want.index(c) for c in ctw if c in want]
            if order != sorted(order):
                _add(findings, "VM1", where,
                     f"控制字序列的次序不对——官方{DISP[mode]}这一节给的是 "
                     f"{_seq_text(mode)}，次序本身是语义：{ORDER_WHY[mode]}。"
                     "反着写等于跳过了前一个状态，控制字看着都给了，轴就是不动")
                continue

        # ---- VM4 序列里出现该模式不该有的码
        if mode in SEQ and not ctw_unknown:
            extra = [c for c in ctw if c not in SEQ[mode]]
            if extra:
                _add(findings, "VM4", where,
                     f"控制字序列里出现了 {', '.join('16#' + c for c in extra)}，"
                     f"官方{DISP[mode]}这一节只给到 {_seq_text(mode)}。这些码来自"
                     "另一套序列，写进去等于把 40100 换成了另一组位组合（每一位的"
                     "含义原文是图片，这一篇只按原文点名的码判）")
                continue

        # ---- VM2 绝对定位没等 REFOK
        if mode == MODE_ABS and ref in ("否", "不适用"):
            _add(findings, "VM2", where,
                 "绝对定位没等 REFOK=1 就发 16#46F——官方「一定要在寻参成功后，"
                 "即\"REFOK\"为1后，才可执行绝对定位」。原文给的顺序是 16#240F 找"
                 "参考点，用 REFOK 判断寻参成功，再给 16#46F；没寻参就没有零点，"
                 "走出来的位置是随机的")
            continue

        # ---- VM3 速度给定类型与模式不符
        if mode in SPD_EXPECT and spd in SPD_TYPES and spd != "不确定":
            want_spd = SPD_EXPECT[mode]
            if spd != want_spd:
                _add(findings, "VM3", where,
                     f"速度给定类型填的是 {spd}，但{DISP[mode]}要的是 {want_spd}"
                     "——官方速度那一节「SpeedSet：Real 速度给定（40101），范围 "
                     "0.0 % --100.0%额定转速」，位置那一节「SpeedSet：Dint 速度给定，"
                     "对应于 SpeedSet * 1000 LU/MIN」。同一个参数名，两种模式的类型"
                     "与单位都不是一回事，按错的那种填会差出三个数量级")
                continue

        # ---- VM7 间隔小于建议值
        if (mode in GAP_SUGGEST and isinstance(gap, int)
                and gap < GAP_SUGGEST[mode]):
            _add(findings, "VM7", where,
                 f"缓冲区间隔 {gap} 字节小于{DISP[mode]}建议的 "
                 f"{GAP_SUGGEST[mode]} 字节——官方速度模式「建议每个周间隔50 Bytes，"
                 "例如Axis_1----&VB6000; Axis_2----&VB6050; Axis_3----&VB6100」，"
                 "位置模式「建议每个间隔100 Bytes，例如Axis_1----&VB7000; "
                 "Axis_2----&VB7100」。这是建议值不是硬约束，所以只报 WARN；实际"
                 "占用取决于子程序内部用了多少字节，要打开库文件才知道")
            continue

        # ---- 判不了：速度与相对定位两节原文没有 REFOK 这一项
        if mode in (MODE_SPEED, MODE_REL) and ref == "是":
            blind.append(
                f"{where}：填了 REFOK=是，但官方速度控制与相对定位两节都没有这一项"
                "（只有绝对定位那一节写「用REFOK来判断寻参成功后」）——多填的这一栏"
                "既不算错也不算对，判不了")
            continue

        # ---- 判不了：各列填了「不确定」
        unsure = []
        if mode == "不确定":
            unsure.append("控制模式")
        if ctw_unknown:
            unsure.append("控制字序列")
        if spd == "不确定":
            unsure.append("速度给定类型")
        if sub == "不确定":
            unsure.append("子程序")
        if buf_kind == "不确定":
            unsure.append("缓冲区")
        if gap == "不确定":
            unsure.append("缓冲区间隔")
        if trg == "不确定":
            unsure.append("COM_EN 触发")
        if ref == "不确定":
            unsure.append("寻参完成 REFOK")
        if baud == "不确定":
            unsure.append("通信速率一致")
        if vd == "不确定":
            unsure.append("结论")
        if unsure:
            blind.append(f"{where}：" + "、".join(unsure)
                         + "——这几项没落到能判的那几档里，对应的判据没法定")
            continue

    return findings, blind


# ---------------------------------------------------------------- 输出
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但有盲区 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("盲区（不是通过，是判不了）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这条链是通的：每轴一份子程序、缓冲区是 &VB 指针且间隔够、COM_EN 用"
                   "上升沿、控制字序列与该模式对得上、绝对定位等到了 REFOK=1、速度给定"
                   "的类型与模式一致。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("S7-200 SMART 的 V90 Modbus Library：一套子程序，三种控制")
    L.append("")
    L.append("官方来源：西门子下载中心 2024-01-05")
    L.append("  《V90 Modbus Library》 materialaggregation_140")
    L.append("")
    L.append("一句话定位：不用写位控程序，也不用查 V90 的参数号，把子程序拷进项目、")
    L.append("  按轴给一个缓冲区和一段控制字序列就行。但「拷进去」本身有四道坎：")
    L.append("  拷几份、缓冲区放哪、怎么触发、给什么码。")
    L.append("")
    L.append("三种控制与它们的控制字序列（40100）：")
    L.append("  速度      16#41E -> 16#41F")
    L.append("  相对定位  16#40E -> 16#40F -> 16#41F")
    L.append("  绝对定位  16#40E -> 16#40F -> 16#240F -> （REFOK=1 之后）16#46F")
    L.append("")
    L.append("  第 0 位是 SON_OFF1，必须 0 -> 1 才伺服使能。41E 与 41F、40E 与 40F")
    L.append("  的差别就在这一位——所以这两步都不能省，直接给 41F / 40F 等于从来没")
    L.append("  给过那个上升沿。")
    L.append("")
    L.append("绝对定位那一步是整页唯一一句「一定要」：")
    L.append("  「一定要在寻参成功后，即\"REFOK\"为1后，才可执行绝对定位。」")
    L.append("  240F 是找参考点，46F 是执行绝对定位，中间必须等 REFOK。")
    L.append("")
    L.append("接口参数里最容易看错的：")
    L.append("  SpeedSet 在速度模式是 Real，0.0~100.0 百分比（额定 3000 时给 20 就是")
    L.append("  600）；在位置模式是 Dint，单位 LU/MIN，写的是 SpeedSet * 1000。")
    L.append("  同一个名字，类型和单位都不是一回事。")
    L.append("")
    L.append("缓冲区：")
    L.append("  必须是 &VB 指针，不能是 VB 也不是 VW。")
    L.append("  速度模式建议每轴间隔 50 字节（&VB6000 / &VB6050 / &VB6100），")
    L.append("  位置模式建议 100 字节（&VB7000 / &VB7100 / &VB7200）。")
    L.append("  这是「建议」，实际占用取决于子程序内部用了多少——所以这条只报 WARN。")
    L.append("")
    L.append("子程序：")
    L.append("  「程序里面不能多个轴使用一个子程序，如要增加新的轴可通过拷贝增加新的")
    L.append("   子程序，每一个轴对应一个子程序」。多轴共用一个 = 两个轴的轮询与缓冲区")
    L.append("  互相踩。")
    L.append("")
    L.append("触发：")
    L.append("  COM_EN 上升沿有效，触发一次轮询一次；Done 可以接下一个子程序的")
    L.append("  COM_EN，但必须在下一个子程序扫描完成之后复位。常 ON 就是每扫描发一次。")
    L.append("")
    L.append("十条码（VM7 是 WARN，其余九条 ERROR）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：VM0 -> VM9 -> VM8 -> VM5 -> VM6 -> VM1 -> VM4 -> VM2 -> "
             "VM3 -> VM7")
    L.append("  认不出最先；然后按「通不上 -> 轮询乱 -> 多轴互毁 -> 数据落点错 ->")
    L.append("  动作序列错 -> 数值错 -> 建议值不够」排。前一条成立时，后一条的现象")
    L.append("  会看起来像它。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("从「拷进去」到「轴动起来」，四段")
    L.append("")
    L.append("第一段：拷几份（VM5）")
    L.append("  官方：「程序里面不能多个轴使用一个子程序，如要增加新的轴可通过拷贝")
    L.append("        增加新的子程序，每一个轴对应一个子程序」")
    L.append("  所以三轴速度控制就是三份子程序，不是一份调三次。")
    L.append("  一份调三次的现象：轴号改了但缓冲区还是同一段，两个轴的通讯数据互相")
    L.append("  覆盖，表现出来是轴偶发乱走。")
    L.append("")
    L.append("第二段：数据放哪（VM6 / VM7）")
    L.append("  格式   &VB 指针，不能写 VB 也不能写 VW")
    L.append("  间隔   速度 50 字节、位置 100 字节")
    L.append("         （官方举例 &VB6000/6050/6100 与 &VB7000/7100）")
    L.append("  性质   建议值。子程序内部实际用多少字节，要打开 7z 才知道，")
    L.append("         所以这一条只报 WARN。")
    L.append("  卡点   写成 VB6000（缺 &）传进去的是一个数值不是地址；")
    L.append("         &VW6000 是字地址，按字节累加的轮询会错位。")
    L.append("")
    L.append("第三段：怎么触发（VM8）")
    L.append("  官方：「COM_EN：Bool MBUS通讯触发信号， 上升沿有效，触发一次COM_EN")
    L.append("        信号，子程序中通讯操作轮询一次」")
    L.append("  所以 COM_EN 必须脉冲。常 ON 的话每个扫描都触发一次轮询，通讯队列越")
    L.append("  堆越长。Done 可以接下一个子程序的 COM_EN，但要在下一个子程序扫描完成")
    L.append("  之后再复位。")
    L.append("")
    L.append("第四段：给什么码（VM1 / VM4 / VM2 / VM3）")
    L.append("  速度      16#41E -> 16#41F")
    L.append("  相对定位  16#40E -> 16#40F -> 16#41F")
    L.append("  绝对定位  16#40E -> 16#40F -> 16#240F -> 等 REFOK=1 -> 16#46F")
    L.append("  第 0 位 SON_OFF1 要 0 -> 1，这一步就是 41E -> 41F / 40E -> 40F。")
    L.append("  绝对定位中间那一步不能跳：「一定要在寻参成功后，即\"REFOK\"为1后，")
    L.append("  才可执行绝对定位。」")
    L.append("  速度给定：速度模式 Real 百分比，位置模式 Dint 的 LU/MIN。")
    L.append("")
    L.append("四段是串联的：通不上就看不出触发乱，触发乱了看不出序列错。")
    L.append("典型误判是「轴不动」就去改控制字，而实际是 COM_EN 常 ON 把通讯堵住了，")
    L.append("或者三个轴共用一份子程序在互相覆盖缓冲区。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "axis": "Axis_1", "mode": MODE_SPEED,
             "ctw": "16#41E→16#41F", "spd": "实数百分比", "sub": "每轴一份",
             "buf": "&VB6000", "gap": "50", "trig": "上升沿",
             "refok": "不适用", "baud": "是", "verdict": "正常", "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    REL = "16#40E→16#40F→16#41F"
    ABS = "16#40E→16#40F→16#240F→16#46F"

    # ---- 干净行（十行）
    mk(1)
    mk(2, axis="Axis_2", buf="&VB6050")
    mk(3, axis="Axis_3", buf="&VB6100")
    mk(4, mode=MODE_REL, ctw=REL, spd="双字LU每分", buf="&VB7000", gap="100")
    mk(5, mode=MODE_REL, ctw=REL, spd="双字LU每分", axis="Axis_2",
       buf="&VB7100", gap="100")
    mk(6, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", buf="&VB7000", gap="100",
       refok="是")
    mk(7, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", axis="Axis_2",
       buf="&VB7100", gap="100", refok="是")
    mk(8, gap="200")
    mk(9, mode=MODE_REL, ctw=REL, spd="双字LU每分", axis="Axis_3",
       buf="&VB7200", gap="128")
    mk(10, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", axis="Axis_3",
       buf="&VB7200", gap="100", refok="是")

    # ---- VM0 四种认不出
    mk(11, mode="内部位置")
    mk(12, ctw="16#41X→16#41F")
    mk(13, buf="缓冲区1")
    mk(14, verdict="说不好")

    # ---- VM1 缺步与次序
    mk(15, mode=MODE_ABS, ctw="16#40E→16#40F→16#46F", spd="双字LU每分",
       buf="&VB7000", gap="100", refok="是")
    mk(16, mode=MODE_REL, ctw="16#40E→16#40F", spd="双字LU每分",
       buf="&VB7000", gap="100")
    mk(17, mode=MODE_ABS, ctw="16#40E→16#40F→16#46F→16#240F",
       spd="双字LU每分", buf="&VB7000", gap="100", refok="是")
    # ---- VM4 多余码
    mk(18, ctw="16#41E→16#41F→16#240F")
    mk(19, mode=MODE_ABS, ctw="16#40E→16#40F→16#41F→16#240F→16#46F",
       spd="双字LU每分", buf="&VB7000", gap="100", refok="是")
    # ---- VM2 没等 REFOK
    mk(20, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", buf="&VB7000", gap="100",
       refok="否")
    mk(21, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", buf="&VB7000", gap="100",
       refok="不适用")
    # ---- VM3 速度给定类型不符
    mk(22, spd="双字LU每分")
    mk(23, mode=MODE_REL, ctw=REL, spd="实数百分比", buf="&VB7000", gap="100")
    # ---- VM5 多轴共用
    mk(24, sub="多轴共用")
    mk(25, mode=MODE_ABS, ctw=ABS, spd="双字LU每分", buf="&VB7000", gap="100",
       refok="是", sub="多轴共用")
    # ---- VM6 缓冲区写法
    mk(26, buf="VB6000")
    mk(27, buf="&VW6000")
    # ---- VM7 间隔不够（WARN）
    mk(28, gap="20")
    mk(29, mode=MODE_REL, ctw=REL, spd="双字LU每分", buf="&VB7000", gap="50")
    # ---- VM8 触发方式
    mk(30, trig="电平保持")
    mk(31, trig="常ON")
    # ---- VM9 速率不一致
    mk(32, baud="否")

    # ---- 盲区：逐列不确定（十行）
    mk(33, mode="不确定")
    mk(34, ctw="不确定")
    mk(35, spd="不确定")
    mk(36, sub="不确定")
    mk(37, buf="不确定")
    mk(38, gap="不确定")
    mk(39, trig="不确定")
    mk(40, refok="不确定")
    mk(41, baud="不确定")
    mk(42, verdict="不确定")
    # ---- 盲区：速度与相对定位填了 REFOK
    mk(43, refok="是")
    mk(44, mode=MODE_REL, ctw=REL, spd="双字LU每分", buf="&VB7000", gap="100",
       refok="是")

    return D


def _demo_csv() -> str:
    cols = ["seg", "axis", "mode", "ctw", "spd", "sub", "buf", "gap",
            "trig", "refok", "baud", "verdict", "note"]
    cn = ["段号", "轴号", "控制模式", "控制字序列", "速度给定类型", "子程序",
          "缓冲区", "缓冲区间隔", "COM_EN 触发", "寻参完成 REFOK",
          "通信速率一致", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 的 V90 Modbus Library 接口核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三种控制、控制字序列、十条码与判定先后")
    sub.add_parser("paths", help="从拷进去到轴动起来的四段与各自卡点")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对接口表")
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
