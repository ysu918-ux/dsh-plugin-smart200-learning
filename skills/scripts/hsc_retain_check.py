#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hsc_retain_check.py — S7-200 SMART 高速计数器当前值跨断电保持的核对（离线只读）。

一句话：断电保持区管不到 HSC。官方明说「S7-200 SMART的断电数据保持不支持高速计数器的
范围设置」，所以当前值每次断电都归零。要保住它，得自己写三步——而这三步里有两处
扫描周期条件刚好相反，搞反了就是「保住了个零」。

> 「S7-200 SMART的断电数据保持不支持高速计数器的范围设置，因此高速计数器的当前值在
> CPU每次断电后都会复位为数值0。」

> 「首先，在除了第一个扫描周期之外的其它周期，需要将高速计数器0的当前值HC0传送到
> 寄存器VD1000中」

> 「其次，在上电的第一周期将寄存器VD1000存储的数值传送到高速计数器的当前值SMD38，
> 保证高速计数器以VD1000为初始值开始计数，并初始化高速计数器0。」

> 「最后，在系统块的断电数据保持处设置寄存器VD1000为断电保持区域」

> 「S7-200 SMART V存储区默认设置为断电数据不保持，如果将其设置为断电保持，则V区数据
> 即为永久保持，无需增加使用电池卡来实现数据的永久保持。」

包内 `hsc-check.md` 讲 HSC 的模式、输入点与计数范围，`store-range.md` 判单个地址在不在
范围内，`vspace-check.md` 判 V 区的总账与保持区规则。这一篇只讲**HSC 当前值怎么跨过
一次断电**这一条链。

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `hsc_check.py` | HSC 编号、模式、输入点、计数范围、新当前值/新预置值地址 | 管组态，不管当前值怎么跨断电 |
| `store_check.py` | 单个地址在不在这个型号与固件的范围内 | 不管保持 |
| `vspace_check.py` | V 区占用总账、保持区上限、上电顺序 | 管「保持区本身」，不管「HSC 那三步」 |
| `pto_stop_hold_check.py` | PTO 轴的停止、再启动与断电保持位置 | 那是 PTO，三步的细节与 HSC 不同 |

官方页（西门子下载中心，2024-01-10）：

| 页 | 编号 | 内容 |
|---|---|---|
| 高速计数器断电保持及例程 | materialaggregation_461 | 断电数据保持不支持 HSC 范围、三步法（非首周期存 V 区 / 首周期装回 SMD / V 区设保持）、V 区默认不保持、不需要电池卡、例程条件 |

用法
----
    python hsc_retain_check.py map
    python hsc_retain_check.py paths
    python hsc_retain_check.py demo
    python hsc_retain_check.py check 保持表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、HSC 编号或第一步或第一步周期或
第二步或第二步周期或初始化或保持区或中间寄存器或装回地址或 HC 编号或结论认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, HSC 编号, 第一步做了没有, 第一步放在哪个周期, 第二步做了没有,
    第二步放在哪个周期, 首周期执行 HSC 指令了没有, 中间寄存器,
    中间寄存器在保持区里没有, 第二步装回的地址, 第一步传的 HC, 结论, 备注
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
# 官方这一页的例程只给了 HSC0；其余编号的地址来自包内 hsc-check.md 的官方表
HSCS = (0, 1, 2, 3, 4, 5)

# official：「新当前值」——HC 的初始值从这里装回
NEW_CV = {0: "SMD38", 1: "SMD48", 2: "SMD58", 3: "SMD138", 4: "SMD148",
          5: "SMD158"}
# official：「新预置值」——装到这里不会让计数器从该值开始
NEW_PV = {0: "SMD42", 1: "SMD52", 2: "SMD62", 3: "SMD142", 4: "SMD152",
          5: "SMD162"}

# official：「在除了第一个扫描周期之外的其它周期」
STEP_DONE = ("做了", "没做", "不确定")
# official：第一步「除了第一个扫描周期之外」，第二步「在上电的第一周期」——两处相反
CYCLES = ("首周期", "非首周期", "不确定")
# official：「并初始化高速计数器0」
HSC_INIT = ("是", "否", "不确定")
# official：「在系统块的断电数据保持处设置寄存器VD1000为断电保持区域」
RETAINED = ("是", "否", "不确定")

# 中间寄存器的宽度：HC 是 32 位计数器，只能用双字存
REG_WIDTHS = ("双字", "字", "字节", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

CHECK_CODES = tuple(f"HR{i}" for i in range(10))
# 这一页给的每一条都是「少一步就保不住」的硬条件，没有「提醒一下」这一档
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "HR0": "认不出与填错（HSC 编号、两步做没做、两步的周期、首周期初始化、"
           "保持区、中间寄存器、装回地址、HC 编号、结论）",
    "HR1": "第一步没做（从不把当前值存进 V 区，保持区里永远是初值）",
    "HR2": "第一步放在了首周期（那时计数器还没初始化，存进去的是 0 或残值）",
    "HR3": "第二步没做（从不把保持值装回新当前值，计数器从 0 开始）",
    "HR4": "第二步不在首周期（装回时机错，计数器已经先按 0 走了一段）",
    "HR5": "首周期没执行 HSC 指令（计数器不按装回的值开始计数）",
    "HR6": "中间寄存器不在断电保持区（断电后 V 区清零，等于没存）",
    "HR7": "第二步装回的是新预置值地址而不是新当前值（计数器不会从该值开始）",
    "HR8": "第一步传的 HC 编号与本行的 HSC 编号不符（保的是另一个计数器）",
    "HR9": "中间寄存器按字或字节访问（HC 是 32 位，只能按双字存）",
}

BOUNDARY = [
    "只判这一行填的三步与落点自不自洽，不读工程、不连设备、不改系统块",
    "HSC 的编号、模式、输入点、计数范围、新当前值与新预置值的地址表归 "
    "hsc_check.py；这一篇只判「三步走了没有、落点对不对」，不重复判组态",
    "单个地址在不在这个型号与固件的范围内归 store_check.py，这一篇不判地址越界",
    "V 区占用总账、保持区上限按固件分档、以及「上电先清零再填初值最后盖保持值」"
    "那个顺序归 vspace_check.py，这一篇只判「这个中间寄存器有没有被声明为保持」",
    "PTO 轴的停止、再启动与断电保持位置归 pto_stop_hold_check.py；"
    "同样是三步法，但 PTO 要设两个保持区、用 DONE 位触发装回，与 HSC 不是一回事",
    "M 区与 L 区能不能当这个中间寄存器，官方这一页只讲了 V 区，判不了",
    "超级电容与电池卡能撑多久、断电多久以内还保得住，官方这一页没给数值，不判",
    "实际计数值、断电瞬间有没有脉冲丢失，要在线上看或用示波器量，不判",
    "同一个中间寄存器被两处程序同时当保持用、谁最后写谁生效，属于程序逻辑，不判",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "行号", "案例"),
    "hsc": ("hsc", "HSC 编号", "HSC", "计数器", "HSC号", "计数器编号"),
    "s1": ("s1", "第一步做了没有", "第一步", "存V区", "HC传V区"),
    "s1cyc": ("s1cyc", "第一步放在哪个周期", "第一步周期", "存的时候是哪个周期"),
    "s2": ("s2", "第二步做了没有", "第二步", "装回SMD", "V区传SMD"),
    "s2cyc": ("s2cyc", "第二步放在哪个周期", "第二步周期", "装回的时候是哪个周期"),
    "init": ("init", "首周期执行 HSC 指令了没有", "首周期初始化", "HSC 指令",
             "初始化了没有"),
    "reg": ("reg", "中间寄存器", "寄存器", "保持寄存器", "中间变量"),
    "retained": ("retained", "中间寄存器在保持区里没有", "在保持区里",
                 "设为保持", "保持区"),
    "addr": ("addr", "第二步装回的地址", "装回地址", "目标地址", "SMD地址"),
    "hc": ("hc", "第一步传的 HC", "传的HC", "源HC", "HC源"),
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


def parse_hsc(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return None, None
    m = re.search(r"\d+", u)
    if m:
        n = int(m.group(0))
        if n in HSCS:
            return n, None
        return None, (f"HSC 编号「{s}」认不出——只认 0 到 5")
    return None, (f"HSC 编号「{s}」认不出——只认 0 到 5")


def parse_done(text: str | None, label: str) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 否定先判：「没做」里含着「做」
    if ("没做" in u or "未做" in u or "没有做" in u or "没传" in u
            or "未传" in u or "不做" in u or "没写" in u):
        return "没做", None
    if "做了" in u or "传了" in u or "写了" in u or "有做" in u or u in ("是", "有"):
        return "做了", None
    return None, f"{label}「{s}」认不出——只认 做了 / 没做 / 不确定"


def parse_cycle(text: str | None, label: str) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 「非首周期」里含着「首周期」，「第一扫描周期之外」里含着「第一扫描周期」
    if ("非首周期" in u or "除首" in u or "之外" in u or "其它周期" in u
            or "其他周期" in u or "不是首" in u or "非第一" in u):
        return "非首周期", None
    if ("首周期" in u or "第一扫描周期" in u or "第一个扫描周期" in u
            or "首次扫描" in u or "上电第一" in u):
        return "首周期", None
    return None, f"{label}「{s}」认不出——只认 首周期 / 非首周期 / 不确定"


def parse_init(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「没执行」里含着「执行」
    if ("否" in u or "没" in u or "未" in u or "不" in u or "没有" in u):
        return "否", None
    if "是" in u or "执行" in u or "调用" in u or "有" in u:
        return "是", None
    return None, f"首周期执行 HSC 指令没有「{s}」认不出——只认 是 / 否 / 不确定"


def parse_retained(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = s.replace(" ", "")
    if _unknown(u):
        return "不确定", None
    # 布尔先判否：「不在」里含着「在」
    if ("否" in u or "没" in u or "未" in u or "不" in u or "没有" in u):
        return "否", None
    if "是" in u or "在" in u or "设了" in u or "勾了" in u or "有" in u:
        return "是", None
    return None, f"中间寄存器在保持区里没有「{s}」认不出——只认 是 / 否 / 不确定"


def parse_reg(text: str | None) -> tuple[dict | None, str | None]:
    """中间寄存器：只认 V 区，并给出宽度。"""
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return {"addr": "不确定", "area": "不确定", "width": "不确定"}, None
    m = re.fullmatch(r"(V|M|L|SM|AC)?(B|W|D)?(\d+)", u)
    if not m:
        return None, (f"中间寄存器「{s}」认不出——写成 VD1000 / VW1000 这种")
    area = m.group(1) or "V"
    size = m.group(2) or "D"
    width = {"B": "字节", "W": "字", "D": "双字"}[size]
    return {"addr": u, "area": area, "width": width}, None


def parse_addr(text: str | None) -> tuple[str | None, str | None]:
    """第二步装回的地址：归类成 新当前值 / 新预置值 / 其它。"""
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return "不确定", None
    # 地址是长串，先做精确匹配再做前缀兜底——SMD138 里含着 38，不能按子串比
    if u in NEW_CV.values():
        return "新当前值", None
    if u in NEW_PV.values():
        return "新预置值", None
    if re.fullmatch(r"HC\d", u):
        return "HC", None
    if re.fullmatch(r"S?M?D?\d+", u) or u.startswith("SMD"):
        return "其它", None
    return None, (f"第二步装回的地址「{s}」认不出——写成 SMD38 这种")


def parse_hc(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if _unknown(u):
        return "不确定", None
    m = re.fullmatch(r"HC([0-5])", u)
    if m:
        return f"HC{m.group(1)}", None
    if re.fullmatch(r"[0-5]", u):
        return f"HC{u}", None
    return None, (f"第一步传的 HC「{s}」认不出——写成 HC0 这种")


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
    need = ("seg", "hsc", "s1", "s2", "retained", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"seg": "段号", "hsc": "HSC 编号", "s1": "第一步做了没有",
              "s2": "第二步做了没有", "retained": "中间寄存器在保持区里没有",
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


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        hsc, e_hsc = parse_hsc(r.get("hsc"))
        s1, e_s1 = parse_done(r.get("s1"), "第一步")
        s1c, e_s1c = parse_cycle(r.get("s1cyc"), "第一步周期")
        s2, e_s2 = parse_done(r.get("s2"), "第二步")
        s2c, e_s2c = parse_cycle(r.get("s2cyc"), "第二步周期")
        ini, e_ini = parse_init(r.get("init"))
        reg, e_reg = parse_reg(r.get("reg"))
        ret, e_ret = parse_retained(r.get("retained"))
        adr, e_adr = parse_addr(r.get("addr"))
        hc, e_hc = parse_hc(r.get("hc"))
        vd, e_vd = parse_verdict(r.get("verdict"))

        # ---- HR0 认不出与填错
        # 只把「这一行用得到的列」算进认不出：第一步没做就不必填它的周期
        errs = [e for e in (e_hsc, e_s1, e_s2, e_ret, e_reg, e_vd) if e]
        if s1 == "做了":
            errs += [e for e in (e_s1c, e_hc) if e]
        if s2 == "做了":
            errs += [e for e in (e_s2c, e_adr) if e]
        if errs:
            _add(findings, "HR0", where, errs[0])
            continue

        # ---- HR1 第一步没做
        if s1 == "没做":
            _add(findings, "HR1", where,
                 "第一步没做——官方那三步的第一步是「在除了第一个扫描周期之外的其它"
                 "周期，需要将高速计数器0的当前值HC0传送到寄存器VD1000中」。不做这一步，"
                 "保持区里从头到尾是数据块给的初值，断电后装回去的就是那个初值，"
                 "不是断电那一刻的计数")
            continue

        # ---- HR2 第一步放在了首周期
        if s1 == "做了" and s1c == "首周期":
            _add(findings, "HR2", where,
                 "第一步放在了首周期——官方写的是「在除了第一个扫描周期之外的其它"
                 "周期」。首周期那一刻计数器还没初始化，HC 里是 0 或残值，先存进保持区"
                 "就把真值盖掉了，紧接着第二步又把这个 0 装回去，结果就是「保住了个零」")
            continue

        # ---- HR3 第二步没做
        if s2 == "没做":
            _add(findings, "HR3", where,
                 "第二步没做——官方：「在上电的第一周期将寄存器VD1000存储的数值传送到"
                 "高速计数器的当前值SMD38，保证高速计数器以VD1000为初始值开始计数」。"
                 "不装回去，计数器从 0 开始，前面存得再对也没用")
            continue

        # ---- HR4 第二步不在首周期
        if s2 == "做了" and s2c == "非首周期":
            _add(findings, "HR4", where,
                 "第二步不在首周期——官方要求「在上电的第一周期」。放在别的周期，"
                 "计数器已经先按 0 走了一段，再把旧值盖上去，这一段行程就丢了；"
                 "而且新预置值比较也可能在装回之前就触发过一次")
            continue

        # ---- HR5 首周期没执行 HSC 指令
        if ini == "否":
            _add(findings, "HR5", where,
                 "首周期没执行 HSC 指令——官方那句是「传送到…SMD38，保证高速计数器以"
                 "VD1000为初始值开始计数，并初始化高速计数器0」。只写 SMD38 不执行 "
                 "HSC 指令，计数器不会按这个值重新开始，SMD38 要等下一条 HSC 指令才生效")
            continue

        # ---- HR6 中间寄存器不在保持区
        if ret == "否":
            _add(findings, "HR6", where,
                 "中间寄存器不在断电保持区——官方：「S7-200 SMART V存储区默认设置为"
                 "断电数据不保持」，所以要在系统块的断电数据保持处把它设进去。"
                 "不设的话断电后这片 V 区清零，第一步存的值白存，第二步装回的是 0")
            continue

        # ---- HR7 装回的是新预置值
        if adr == "新预置值":
            _add(findings, "HR7", where,
                 f"第二步装回的是 {_up(r.get('addr'))}——那是「新预置值」，不是「新当前"
                 f"值」。官方要求装到「高速计数器的当前值SMD38」。装到新预置值只会改"
                 f"比较的基准，计数器本身还是从 0 开始走")
            continue

        # ---- HR8 传的 HC 编号不符
        if s1 == "做了" and hc != "不确定" and hsc is not None:
            if hc != f"HC{hsc}":
                _add(findings, "HR8", where,
                     f"第一步传的是 {hc}，但这一行的计数器是 HSC{hsc}——"
                     f"两个编号对不上，保的是另一个计数器的当前值。"
                     f"HSC{hsc} 的新当前值是 {NEW_CV[hsc]}")
                continue

        # ---- HR9 中间寄存器按字或字节
        if reg and reg["width"] in ("字", "字节"):
            _add(findings, "HR9", where,
                 f"中间寄存器是 {reg['addr']}（{reg['width']}）——高速计数器的当前值是 "
                 "32 位，只能按双字存。用 VW 会截掉高 16 位，计数一旦超过 65535 就"
                 "对不上；包内 store_check.py 的 MEM8 就是这一条：「HC 只能按双字访问」")
            continue

        # ---- 判不了：中间寄存器不在 V 区
        if reg and reg["area"] not in ("V", "不确定"):
            blind.append(
                f"{where}：中间寄存器填的是 {reg['addr']}，不在 V 区——官方这一页只讲了"
                "「在系统块的断电数据保持处设置寄存器VD1000为断电保持区域」，"
                "M 区与 L 区能不能担这个角色，原文没说，判不了")
            continue

        # ---- 判不了：各列填了「不确定」
        unsure = []
        if hsc is None:
            unsure.append("HSC 编号")
        if s1 == "不确定":
            unsure.append("第一步做了没有")
        if s1 == "做了" and s1c == "不确定":
            unsure.append("第一步放在哪个周期")
        if s2 == "不确定":
            unsure.append("第二步做了没有")
        if s2 == "做了" and s2c == "不确定":
            unsure.append("第二步放在哪个周期")
        if ini == "不确定":
            unsure.append("首周期执行 HSC 指令没有")
        if reg and reg["width"] == "不确定":
            unsure.append("中间寄存器")
        if ret == "不确定":
            unsure.append("中间寄存器在保持区里没有")
        if s2 == "做了" and adr == "不确定":
            unsure.append("第二步装回的地址")
        if s1 == "做了" and hc == "不确定":
            unsure.append("第一步传的 HC")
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
        out.append("这三步是通的：非首周期把 HC 存进 V 区的双字寄存器、这个寄存器在系统块"
                   "里设了断电保持、首周期把保持值装回该编号的新当前值并执行 HSC 指令。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("S7-200 SMART 高速计数器断电保持")
    L.append("")
    L.append("官方来源：西门子下载中心 2024-01-10")
    L.append("  《高速计数器断电保持及例程》 materialaggregation_461")
    L.append("")
    L.append("一句话定位：断电保持区管不到 HSC，得自己写三步。")
    L.append("  官方：「S7-200 SMART的断电数据保持不支持高速计数器的范围设置，")
    L.append("        因此高速计数器的当前值在CPU每次断电后都会复位为数值0。」")
    L.append("")
    L.append("三步（顺序不能换，两处周期条件刚好相反）：")
    L.append("  1 存     在除了第一个扫描周期之外的其它周期，把 HC 的当前值传到 V 区")
    L.append("  2 装回   在上电的第一周期，把 V 区的值传到该编号的新当前值，")
    L.append("           并执行 HSC 指令初始化")
    L.append("  3 设保持 在系统块的断电数据保持处把这个 V 区寄存器设为保持")
    L.append("")
    L.append("最容易搞反的一处：")
    L.append("  第一步是「除了首周期之外」，第二步是「在首周期」。")
    L.append("  两步都写成首周期，或者都写成非首周期，都保不住——")
    L.append("  前者会把还没初始化的 0 存进保持区，后者装回时计数器已经走了一段。")
    L.append("")
    L.append("V 区默认不保持：")
    L.append("  「S7-200 SMART V存储区默认设置为断电数据不保持，如果将其设置为断电")
    L.append("   保持，则V区数据即为永久保持，无需增加使用电池卡来实现数据的永久")
    L.append("   保持。」——所以第三步不是可选项。")
    L.append("")
    L.append("新当前值地址（装回要装到这里）：")
    for n in HSCS:
        L.append(f"  HSC{n}  {NEW_CV[n]:<7s}（新预置值是 {NEW_PV[n]}，别装错）")
    L.append("")
    L.append("中间寄存器只能用双字：HC 是 32 位，VW 会截掉高 16 位。")
    L.append("")
    L.append("十条码（同一个问题只报第一处，全部是 ERROR）：")
    for c in CHECK_CODES:
        L.append(f"  {c:<5s}{SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("判定先后：HR0 -> HR1 -> HR2 -> HR3 -> HR4 -> HR5 -> HR6 -> HR7 -> "
             "HR8 -> HR9")
    L.append("  认不出最先；然后按三步的执行顺序：第一步做没做、第一步的周期、")
    L.append("  第二步做没做、第二步的周期、首周期初始化、保持区、装回地址、")
    L.append("  HC 编号、寄存器宽度。前五条是「三步本身有问题」，后四条是「落点不对」。")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（这一点在本包所有工具里都一样：")
    L.append("        退出码 2 不是通过）/ 3 输入错")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _paths_text() -> str:
    L: list[str] = []
    L.append("这条链上的四段，各有各的卡点")
    L.append("")
    L.append("第一段：为什么保不住（前提）")
    L.append("  断电保持区只能按 V 区地址设，管不到 HC 这个只读的计数值。")
    L.append("  官方：「断电数据保持不支持高速计数器的范围设置」。")
    L.append("  所以「我在系统块里设了保持，HC 应该还在吧」是错的。")
    L.append("")
    L.append("第二段：存（HR1 / HR2 / HR8）")
    L.append("  条件   除了第一个扫描周期之外的其它周期")
    L.append("  源     HC0~HC5 里对应这一路的那个")
    L.append("  目标   V 区的双字寄存器（VD1000 只是例程里的例子，用哪个都行）")
    L.append("  卡点   放进首周期 = 存了个 0；源编号写错 = 保的是别人")
    L.append("")
    L.append("第三段：装回（HR3 / HR4 / HR5 / HR7）")
    L.append("  条件   上电的第一周期")
    L.append("  目标   该编号的新当前值（SMD38/48/58/138/148/158），不是新预置值")
    L.append("  配套   同一周期还要执行 HSC 指令，否则新值要等下一条指令才生效")
    L.append("  卡点   放进别的周期 = 计数器先走了一段；装到新预置值 = 基准改了但计数没动")
    L.append("")
    L.append("第四段：让它留得住（HR6 / HR9）")
    L.append("  保持   系统块的断电数据保持处要覆盖到这个寄存器（默认一个都不保持）")
    L.append("  宽度   HC 是 32 位，只能用 VD 不能用 VW")
    L.append("")
    L.append("四段是串联的：前一段不成立，后一段的现象会看起来像前一段的问题。")
    L.append("典型误判是「断电后计数归零」就去查第二步，而实际是第四段没设保持区——")
    L.append("第一步存进去的值在断电那一刻就没了，第二步装回的是 0。")
    return "\n".join(L)


def _demo_rows() -> list[dict]:
    D: list[dict] = []

    def mk(seg, **kw):
        r = {"seg": str(seg), "hsc": "0", "s1": "做了", "s1cyc": "非首周期",
             "s2": "做了", "s2cyc": "首周期", "init": "是", "reg": "VD1000",
             "retained": "是", "addr": "SMD38", "hc": "HC0",
             "verdict": "正常", "note": ""}
        r.update({k: str(v) for k, v in kw.items()})
        r["seg"] = str(seg)
        D.append(r)

    # ---- 干净行（退 0）
    mk(1)
    mk(2, hsc="1", addr="SMD48", hc="HC1", reg="VD2000")
    mk(3, hsc="2", addr="SMD58", hc="HC2")
    mk(4, hsc="3", addr="SMD138", hc="HC3")
    mk(5, hsc="4", addr="SMD148", hc="HC4")
    mk(6, hsc="5", addr="SMD158", hc="HC5")

    # ---- HR1 第一步没做
    mk(7, s1="没做", s1cyc="", hc="")
    # ---- HR2 第一步放在首周期
    mk(8, s1cyc="首周期")
    mk(9, s1cyc="第一扫描周期")
    # ---- HR3 第二步没做
    mk(10, s2="没做", s2cyc="", addr="")
    # ---- HR4 第二步不在首周期
    mk(11, s2cyc="非首周期")
    mk(12, s2cyc="其它周期")
    # ---- HR5 首周期没执行 HSC 指令
    mk(13, init="否")
    # ---- HR6 中间寄存器不在保持区
    mk(14, retained="否")
    # ---- HR7 装回新预置值
    mk(15, addr="SMD42")
    mk(16, addr="SMD52", hsc="1", hc="HC1")
    mk(17, addr="SMD142", hsc="3", hc="HC3")
    # ---- HR8 HC 编号不符
    mk(18, hc="HC1")
    mk(19, hsc="2", addr="SMD58", hc="HC0")
    # ---- HR9 中间寄存器按字
    mk(20, reg="VW1000")
    mk(21, reg="VB1000")

    # ---- HR0 五种
    mk(22, hsc="7")
    mk(23, s1="看情况")
    mk(24, s2cyc="偶尔")
    mk(25, reg="保持变量")
    mk(26, verdict="说不好")
    mk(27, addr="不知道哪个")

    # ---- 盲区：中间寄存器不在 V 区
    mk(28, reg="MD100")
    mk(29, reg="LD100")
    # ---- 盲区：逐列不确定
    mk(30, hsc="不确定")
    mk(31, s1="不确定")
    mk(32, s1cyc="不确定")
    mk(33, s2="不确定")
    mk(34, s2cyc="不确定")
    mk(35, init="不确定")
    mk(36, reg="不确定")
    mk(37, retained="不确定")
    mk(38, addr="不确定")
    mk(39, hc="不确定")
    mk(40, verdict="不确定")

    # ---- 钉住不误伤：SMD138 不被 SMD38 前缀吃掉
    mk(41, hsc="3", addr="SMD138", hc="HC3")
    # ---- 钉住不误伤：装回 HC0 不算「新预置值」
    mk(42, addr="HC0")
    # ---- 钉住不误伤：第一步没做时，周期列留空不该报 HR0
    mk(43, s1="没做", s1cyc="", hc="")
    # ---- 钉住不误伤：非首周期写法多样都认
    mk(44, s1cyc="除了第一扫描周期之外的其它周期")

    return D


def _demo_csv() -> str:
    cols = ["seg", "hsc", "s1", "s1cyc", "s2", "s2cyc", "init", "reg",
            "retained", "addr", "hc", "verdict", "note"]
    cn = ["段号", "HSC 编号", "第一步做了没有", "第一步放在哪个周期",
          "第二步做了没有", "第二步放在哪个周期", "首周期执行 HSC 指令了没有",
          "中间寄存器", "中间寄存器在保持区里没有", "第二步装回的地址",
          "第一步传的 HC", "结论", "备注"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cn)
    for r in _demo_rows():
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 高速计数器断电保持的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三步、两处相反的周期条件、十条码与判定先后")
    sub.add_parser("paths", help="这条链的四段与各自卡点")
    sub.add_parser("demo", help="输出四十四行样本 CSV")

    p_chk = sub.add_parser("check", help="核对保持表")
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
