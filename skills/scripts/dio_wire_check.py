#!/usr/bin/env python3
"""数字量 I/O 接线核对（S7-200 SMART，离线只读）

判什么
------
一张「数字量接线表」接得通不通：同一个模块的 DI 是不是混接了 NPN 与 PNP、
同一个公共端组里的输入是不是漏型源型混着接、5V 输入的通道在该型号与固件上
到底支不支持、DO 是不是接成了漏型、晶体管输出有没有接交流负载、
继电器同一组里的电压是不是一致、继电器组电压有没有超 220V、
继电器有没有去带小于 5V 的弱小信号、组名与通道类型对不对得上。

不判什么
--------
不读工程文件、不连设备、不量电压；不判「NPN 到底对应漏型还是源型」
（官方这一页没明说，见 map 里的说明）；不判额定电流与每组总电流上限
（官方样本给的是技术规范，本包不硬编码）；点占用与跨功能抢点归
`io_conflict_check.py`，输入滤波与脉冲捕捉归 `dio_cfg_check.py`。

四个子命令
----------
    python dio_wire_check.py map
    python dio_wire_check.py points --cpu ST30 --fw V2.8
    python dio_wire_check.py demo > 接线表.csv
    python dio_wire_check.py check 接线表.csv [--cpu ST40 --fw V3.0] [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    程序, 通道, 类型, 组, 信号制式, 电压, 输出类型, 负载类型, 负载电压, 说明

「组」填公共端名：DI 是 1M / 2M，DO 是 1L / 2L。留空表示不分组，
不分组时「同组一致」那两条只按模块整体判。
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
# official：《数字量IO接线》页 2026-04-10 版原文
RELAY_MAX_V = 220        # 《数字量IO接线》页「电压等级最高到220V」
RELAY_MAX_V_SPEC = 250   # S5620 的 SR24 规格表「5 到 250 V AC」（claim spec.sr24.onboard_io）
WEAK_SIGNAL_V = 5        # 「如小于 5V 的信号，需要自己验证其输出的可靠性」
FIVE_V = 5

SINK, SOURCE = "漏型", "源型"
NPN, PNP = "NPN", "PNP"
DRY = "干节点"
TRANSISTOR, RELAY = "晶体管", "继电器"

DC, AC = "直流", "交流"

# 5V 输入的支持范围（official，同一页）
#   V2：「ST CPU 的 I0.0-I0.3 支持 5V 或者 24V 输入，另外 ST20/30 的
#        I0.6、I0.7 也支持 5V 或者 24V 输入」
#   V3：「ST CPU 的 I0.0-I0.7 支持 5V 或者 24V 输入，其他输入点仅支持 24V 输入」
FIVE_V_V2_BITS = (0, 1, 2, 3)
FIVE_V_V2_EXTRA_CPU = ("ST20", "ST30")
FIVE_V_V2_EXTRA_BITS = (6, 7)
FIVE_V_V3_BITS = (0, 1, 2, 3, 4, 5, 6, 7)

CHECK_CODES = tuple(f"WIR{i}" for i in range(10))

CODE_TITLE = {
    "WIR0": "通道 / 类型 / 制式 / 电压 / 输出类型认不出",
    "WIR1": "同一模块的 DI 同时接了 NPN 与 PNP",
    "WIR2": "同一公共端组内漏型与源型混接",
    "WIR3": "5V 输入通道在该型号/固件上不支持",
    "WIR4": "DO 接成漏型或接漏型负载",
    "WIR5": "晶体管输出接交流负载",
    "WIR6": "继电器输出同组电压不一致",
    "WIR7": "继电器输出超过耐压上限（接线页 220V / SR24 规格表 250V）",
    "WIR8": "继电器输出接小于 5V 的弱小信号",
    "WIR9": "组名与通道类型不匹配",
}

SEVERITY = {
    "WIR0": "ERROR", "WIR1": "ERROR", "WIR2": "ERROR", "WIR3": "ERROR",
    "WIR4": "ERROR", "WIR5": "ERROR", "WIR6": "ERROR", "WIR7": "ERROR",
    "WIR8": "WARN", "WIR9": "ERROR",
}

BOUNDARY = [
    "只核对表里的通道与制式，不读工程文件、不连设备、不量电压",
    "DI 点内部是双向二极管，官方明确「可以接成漏型或源型，只要每一组接成一样就行」",
    "「NPN 与 PNP 分别对应漏型还是源型」这一页没有明说，本包不判对应关系，只判一致性",
    "晶体管输出官方明确「只能接成源型输出，不能接成漏型，即输出为 24V」",
    "继电器输出是一组共用一个公共端的干节点，交直流通用；接线页写「电压等级最高 220V」，"
    "S5620 的 SR24 规格表写「5 到 250 V AC」——两页两个数，本包按型号取",
    "继电器输出接直流电源时，公共端接正或负都可以",
    "额定电流与每组总电流上限见官方样本的技术规范，本包不硬编码，表里不填电流",
    "小于 5V 的弱小信号接继电器要自己验证可靠性，官方只说到这里，本包只提示不判死",
    "输入滤波与脉冲捕捉归 dio_cfg_check.py，点占用与抢点归 io_conflict_check.py",
    "扩展模块 DIAG 红灯闪多半是缺 24V 直流供电，那是现场灯态，离线判不了",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "pou": ("pou", "程序", "程序名", "块名", "名称", "name"),
    "point": ("point", "通道", "点", "地址", "点位", "通道号", "io"),
    "kind": ("kind", "类型", "通道类型", "io类型", "di/do"),
    "group": ("group", "组", "公共端", "公共端子", "分组", "com"),
    "mode": ("mode", "信号制式", "制式", "接法", "输入类型", "输出制式", "信号类型"),
    "volt": ("volt", "电压", "输入电压", "信号电压"),
    "outtype": ("outtype", "输出类型", "输出型式", "do类型", "晶体管/继电器"),
    "load": ("load", "负载类型", "负载", "负载性质"),
    "loadv": ("loadv", "负载电压", "负载电源", "负载电源电压"),
    "note": ("note", "说明", "备注"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_point(v) -> dict | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(I|Q)(\d)\.([0-7])", s)
    if not m:
        return None
    return {"area": m.group(1), "byte": int(m.group(2)), "bit": int(m.group(3)),
            "raw": s}


def parse_kind(v, point: dict | None) -> str | None:
    """返回 DI / DO；没填就按通道前缀推。"""
    s = _s(v).upper().replace(" ", "")
    if s in ("DI", "数字量输入", "输入", "I"):
        return "DI"
    if s in ("DO", "数字量输出", "输出", "Q"):
        return "DO"
    if not s and point:
        return "DI" if point["area"] == "I" else "DO"
    return None


def parse_mode(v) -> str | None:
    """返回 漏型 / 源型 / NPN / PNP / 干节点 / None。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if "干" in s or "dry" in s.lower():
        return DRY
    if s in ("漏型", "漏", "SINK"):
        return SINK
    if s in ("源型", "源", "SOURCE"):
        return SOURCE
    if s == NPN:
        return NPN
    if s == PNP:
        return PNP
    return None


def parse_volt(v) -> int | None:
    """24V / 24VDC / AC220V / 3V → 24 / 24 / 220 / 3。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    s = s.replace("AC", "").replace("DC", "").replace("V", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        f = float(m.group(1))
    except ValueError:
        return None
    return int(f) if f == int(f) else None


def parse_outtype(v) -> str | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if "继电" in s or s in ("RELAY", "R"):
        return RELAY
    if "晶体" in s or s in ("TRANSISTOR", "T", "MOS"):
        return TRANSISTOR
    return None


def parse_load(v) -> str | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if "弱" in s or "小信号" in s:
        return "弱小信号"
    if "交" in s or s in ("AC",):
        return AC
    if "直" in s or s in ("DC",):
        return DC
    if "阻" in s or "R" == s:
        return "电阻"
    if "感" in s or "L" == s:
        return "感性"
    return None


# 紧凑型的 s 有两层意思，别当噪声处理：
#   只有带 s 才是型号 → CR20 / CR30
#   带 s 与不带 s 是两台不同机器 → CR40 / CR40s、CR60 / CR60s
# 官方《通过软件更新固件》materialaggregation_134（2026-01-04）逐字：
#   「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、CPU CR40s 和 CPU CR60s，
#     V2.3 版本不适用于 CR40 和 CR 60 CPU」
#   「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」
CR_S_ONLY = ("CR20", "CR30")


def relay_ceiling(cpu: str | None) -> int:
    """继电器触点耐压上限：两页官方数字不一致，按型号取。

    《数字量IO接线》页写「电压等级最高到 220V」，不分型号；S5620 的 SR24
    规格表写「5 到 250 V AC」。所以 220~250 这一档对 SR24 是**允许的**，
    对别的型号本包没有规格页依据，仍按接线页的 220 判。

    **不把 220 当所有型号的天花板，也不把 250 扩到没有依据的型号上。**
    """
    if cpu == "SR24":
        return RELAY_MAX_V_SPEC
    return RELAY_MAX_V


def parse_cpu(v) -> str | None:
    """型号写法全包统一：`(ST|SR|CR)` + 两位数字，紧凑型另带可选 s。

    紧凑型是**六个**型号，s 在两组上的意义不一样（官方《通过软件更新固件》
    materialaggregation_134 逐字：「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、
    CPU CR40s 和 CPU CR60s，V2.3 版本不适用于 CR40 和 CR 60 CPU」；
    「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」）：

    - `CR20s` / `CR30s`：**s 是名字的一部分**，`CR20` / `CR30` 不是型号。
    - `CR40` / `CR40s`、`CR60` / `CR60s`：**两台不同的机器**。CR40/CR60 有
      卡槽、固件只到 V2.2；CR40s/CR60s 没有卡槽，只能软件 + RS485。差一个 s，
      更新方式正好相反——所以 s 不能归一掉，也不能当成噪声吞掉。
    - `ST` / `SR` 不带 s，`ST40s` / `SR24s` 不是型号。

    以前这里两种错法都出现过：吞掉 s（`CR40s` 被当成 `CR40` 给答案）和
    一律要求带 s（`CR40s` 被判「认不出」）。两种都是拿命名当噪声。
    """
    s = _s(v).upper().replace(" ", "").replace("-", "")
    if not s:
        return None
    m = re.fullmatch(r"(ST|SR|CR)(\d{2})(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in CR_S_ONLY and not suf:
            return None          # CR20 / CR30 不是型号
        return key + ("s" if suf else "")
    if suf:
        return None              # ST40s / SR24s 不是型号
    return key

def parse_fw(v) -> int | None:
    """返回主版本号 2 或 3；认不出给 None。"""
    s = _s(v).upper().replace(" ", "")
    m = re.fullmatch(r"V?(\d)(?:\.\d+)*", s)
    if not m:
        return None
    n = int(m.group(1))
    return n if n in (2, 3) else None


def five_v_bits(cpu: str | None, fw: int | None) -> tuple[int, ...] | None:
    """该 CPU 在该固件档上支持 5V 输入的 I0.x 位号；不适用给 None。"""
    if not cpu or fw not in (2, 3):
        return None
    if not cpu.startswith("ST"):
        return ()          # 官方只给 ST 的 5V 范围，SR / CR 按 24V 输入
    if fw == 2:
        bits = list(FIVE_V_V2_BITS)
        if cpu in FIVE_V_V2_EXTRA_CPU:
            bits += list(FIVE_V_V2_EXTRA_BITS)
        return tuple(sorted(bits))
    return FIVE_V_V3_BITS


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
    if "point" not in mapping.values():
        return [], ("表头里至少要有「通道」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        pt = parse_point(g.get("point"))
        rows.append({
            "line": i,
            "pou": _s(g.get("pou")),
            "point_raw": _s(g.get("point")),
            "point": pt,
            "kind": parse_kind(g.get("kind"), pt),
            "kind_raw": _s(g.get("kind")),
            "group": _s(g.get("group")),
            "mode": parse_mode(g.get("mode")),
            "mode_raw": _s(g.get("mode")),
            "volt": parse_volt(g.get("volt")),
            "volt_raw": _s(g.get("volt")),
            "outtype": parse_outtype(g.get("outtype")),
            "outtype_raw": _s(g.get("outtype")),
            "load": parse_load(g.get("load")),
            "load_raw": _s(g.get("load")),
            "loadv": parse_volt(g.get("loadv")),
            "loadv_raw": _s(g.get("loadv")),
            "note": _s(g.get("note")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _label(r: dict) -> str:
    """定位到「程序 + 点」——只给程序名的话，同一个程序里的十几行分不开。"""
    head = r["pou"] or f"第 {r['line']} 行"
    if r["point_raw"]:
        return f"{head} {r['point_raw']}"
    return head


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _is_di(r: dict) -> bool:
    return r["kind"] == "DI"


def _is_do(r: dict) -> bool:
    return r["kind"] == "DO"


# ---------------------------------------------------------------- 检查
def check(rows: list[dict], cpu: str | None = None,
          fw: int | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- WIR0 ---------------------------------------------------------- #
    for r in rows:
        if r["point"] is None:
            _add(findings, "WIR0", f"第 {r['line']} 行",
                 f"认不出通道「{r['point_raw']}」——给 I0.0 / Q0.0 这种位地址")
            continue
        if r["kind"] is None:
            _add(findings, "WIR0", _label(r),
                 f"认不出类型「{r['kind_raw']}」——填 DI 或 DO，"
                 f"或者干脆不填，按通道前缀推")
        if r["mode_raw"] and r["mode"] is None:
            _add(findings, "WIR0", _label(r),
                 f"认不出信号制式「{r['mode_raw']}」——"
                 f"填 漏型 / 源型 / NPN / PNP / 干节点")
        if r["volt_raw"] and r["volt"] is None:
            _add(findings, "WIR0", _label(r),
                 f"认不出电压「{r['volt_raw']}」——写成 24V / 5V 这种")
        if r["outtype_raw"] and r["outtype"] is None:
            _add(findings, "WIR0", _label(r),
                 f"认不出输出类型「{r['outtype_raw']}」——填 晶体管 或 继电器")

    live = [r for r in rows if r["point"] is not None]

    # ---- WIR1：同一模块 DI 混 NPN / PNP -------------------------------- #
    di_sensor = [r for r in live if _is_di(r) and r["mode"] in (NPN, PNP)]
    kinds = {r["mode"] for r in di_sensor}
    if NPN in kinds and PNP in kinds:
        _add(findings, "WIR1", "整个模块",
             "DI 端同时接了 NPN 与 PNP——官方：两种信号在 DI 端形成的回路中"
             "对 DI 点的电流方向相反，M 点的电流方向也相反，接在同一个 M 端"
             "会有两种电流流向，「不能在同一个模块的 DI 输入端同时接 NPN 和 "
             "PNP 两种信号的设备」")

    # ---- WIR2：同一组内漏型 / 源型混接 --------------------------------- #
    groups: dict[str, list[dict]] = {}
    for r in live:
        if not _is_di(r) or r["mode"] not in (SINK, SOURCE):
            continue
        groups.setdefault(r["group"] or "（未填组）", []).append(r)
    for g, rs in groups.items():
        ms = {r["mode"] for r in rs}
        if SINK in ms and SOURCE in ms:
            _add(findings, "WIR2", f"组 {g}",
                 "同一公共端组里漏型与源型混着接——官方：输入点内部是双向"
                 "二极管，漏型源型都能接，「只要每一组接成一样就行」")

    # ---- WIR3：5V 输入支持范围 ----------------------------------------- #
    bits = five_v_bits(cpu, fw)
    for r in live:
        if not _is_di(r) or r["volt"] != FIVE_V:
            continue
        if bits is None:
            continue
        pt = r["point"]
        ok = pt["byte"] == 0 and pt["bit"] in bits
        if ok:
            continue
        if not cpu.startswith("ST"):
            why = (f"{cpu} 是继电器输出型，官方这一页只给了 ST 的 5V 支持范围，"
                   f"「其他输入点仅支持 24V 输入」")
        elif fw == 2:
            why = (f"V2 只有 ST 的 I0.0~I0.3 支持 5V，"
                   f"ST20 / ST30 另加 I0.6、I0.7；{cpu} 的 {pt['raw']} 不在其中")
        else:
            why = f"V3 只有 ST 的 I0.0~I0.7 支持 5V，{pt['raw']} 不在其中"
        _add(findings, "WIR3", _label(r), f"填了 5V 输入——{why}")

    # ---- WIR4：DO 只能源型 --------------------------------------------- #
    for r in live:
        if not _is_do(r) or r["outtype"] != TRANSISTOR:
            continue
        if r["mode"] in (SINK, NPN):
            _add(findings, "WIR4", _label(r),
                 f"DO 接成了 {r['mode']}——官方：晶体管输出「只能接成源型输出，"
                 f"不能接成漏型，即输出为 24V」；DO 端「都只能接源型 24V 类型的"
                 f"设备，即集电极开路的 PNP 设备」")

    # ---- WIR5：晶体管接交流 -------------------------------------------- #
    for r in live:
        if not _is_do(r) or r["outtype"] != TRANSISTOR:
            continue
        if r["load"] == AC:
            _add(findings, "WIR5", _label(r),
                 "晶体管输出接了交流负载——官方：晶体管输出「输出为 24V」，"
                 "只能带直流负载；要带交流负载得用继电器输出型")

    # ---- WIR6 / WIR7 / WIR8：继电器 ------------------------------------ #
    relay_groups: dict[str, list[dict]] = {}
    for r in live:
        if not _is_do(r) or r["outtype"] != RELAY:
            continue
        if r["loadv"] is not None:
            relay_groups.setdefault(r["group"] or "（未填组）", []).append(r)
        if r["loadv"] is not None and r["loadv"] > relay_ceiling(cpu):
            ceil = relay_ceiling(cpu)
            src = ("S5620 的 SR24 规格表「电压范围 5 到 250 V AC」"
                   if ceil == RELAY_MAX_V_SPEC else
                   "《数字量IO接线》页「电压等级最高到 220V」")
            _add(findings, "WIR7", _label(r),
                 f"继电器输出接 {r['loadv']}V——官方：继电器输出是干节点，{src}")
        if r["loadv"] is not None and r["loadv"] < WEAK_SIGNAL_V:
            _add(findings, "WIR8", _label(r),
                 f"继电器输出接 {r['loadv']}V 的弱小信号——官方：「如小于 "
                 f"{WEAK_SIGNAL_V}V 的信号，需要自己验证其输出的可靠性」，"
                 f"干节点在小信号上不一定可靠")
    for g, rs in relay_groups.items():
        vs = {r["loadv"] for r in rs}
        if len(vs) > 1:
            shown = "、".join(f"{v}V" for v in sorted(vs))
            _add(findings, "WIR6", f"组 {g}",
                 f"同一组继电器输出接了 {shown}——官方：「要保证一组输出接"
                 f"同样的电压」（一组共用一个公共端，如 1L、2L）")

    # ---- WIR9：组名与通道类型 ------------------------------------------ #
    for r in live:
        g = r["group"].upper().replace(" ", "")
        if not g:
            continue
        is_m = bool(re.fullmatch(r"\d+M", g))
        is_l = bool(re.fullmatch(r"\d+L", g))
        if not (is_m or is_l):
            continue
        if _is_di(r) and is_l:
            _add(findings, "WIR9", _label(r),
                 f"DI 的公共端写成了 {r['group']}——DI 的公共端是 M 点"
                 f"（1M、2M），L 端（1L、2L）是继电器输出组的负载电源公共端")
        elif _is_do(r) and is_m:
            _add(findings, "WIR9", _label(r),
                 f"DO 的公共端写成了 {r['group']}——DO 的组公共端是 L 端"
                 f"（1L、2L），M 点是 DI 的公共端")

    # ---- 盲区 ---------------------------------------------------------- #
    if any(_is_di(r) and r["mode"] is None for r in live):
        blind.append("有 DI 行没填信号制式——NPN/PNP 混接与漏型源型混接两条跳过")
    if bits is None and any(_is_di(r) and r["volt"] == FIVE_V for r in live):
        blind.append("没给 --cpu 与 --fw（或版本认不出）——5V 输入那一条跳过")
    if any(_is_do(r) and r["outtype"] is None for r in live):
        blind.append("有 DO 行没填输出类型——晶体管与继电器分不开，那几条跳过")
    if any(_is_do(r) and r["outtype"] == RELAY and r["loadv"] is None for r in live):
        blind.append("有继电器行没填负载电压——同组一致与 220V 上限两条跳过")

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["code"], f["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def _mode_zh(m: str | None) -> str:
    return m or "-"


def render(findings: list[dict], blind: list[str], rows: list[dict],
           cpu: str | None, fw: int | None) -> str:
    head = f"数字量 I/O 接线核对 —— {len(rows)} 行"
    if cpu or fw:
        head += f"（CPU {cpu or '-'} / 固件 {('V%d' % fw) if fw else '-'}）"
    lines = [head, "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        tail = _pad(r["point_raw"] or "?", 8)
        tail += _pad(r["kind"] or "?", 4)
        tail += _pad(r["group"] or "-", 6)
        tail += _pad(_mode_zh(r["mode"]), 8)
        if r["volt"] is not None:
            tail += f"{r['volt']}V "
        if r["outtype"]:
            tail += _pad(r["outtype"], 8)
        if r["load"]:
            tail += f"{r['load']} "
        if r["loadv"] is not None:
            tail += f"{r['loadv']}V"
        who = r["pou"] or f"第 {r['line']} 行"
        lines.append(f"  {_pad(who, 16)}{tail.rstrip()}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 16)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_points(cpu: str | None, fw: int | None) -> str:
    L = ["5V 输入支持范围", "=" * 56, ""]
    c = parse_cpu(cpu or "")
    f = parse_fw(fw if isinstance(fw, str) else (f"V{fw}" if fw else ""))
    if c is None:
        L.append("  认不出 CPU 型号——给 --cpu ST30 这种（ST / SR / CR 加两位数字）")
        return "\n".join(L)
    if f is None:
        L.append("  认不出固件档——给 --fw V2.8 或 --fw V3.0（本包只分 V2 与 V3）")
        return "\n".join(L)

    bits = five_v_bits(c, f)
    L.append(f"  CPU {c} / 固件 V{f}")
    L.append("")
    if not bits:
        L.append(f"  {c} 不支持 5V 输入。官方这一页只给了 ST 的 5V 支持范围，")
        L.append("  「其他输入点仅支持 24V 输入」，SR / CR 按 24V 输入处理。")
        return "\n".join(L)

    L.append(f"  支持 5V 或 24V 的输入点：")
    for b in bits:
        L.append(f"    I0.{b}")
    L.append("")
    if f == 2:
        L.append("  V2 的官方原话：ST CPU 的 I0.0~I0.3 支持 5V 或者 24V 输入，")
        L.append("  另外 ST20 / ST30 的 I0.6、I0.7 也支持 5V 或者 24V 输入。")
        if c in FIVE_V_V2_EXTRA_CPU:
            L.append(f"  {c} 属于 ST20 / ST30 那一档，所以多了 I0.6 与 I0.7。")
        else:
            L.append(f"  {c} 不在 ST20 / ST30 里，所以只有 I0.0~I0.3 四个点。")
    else:
        L.append("  V3 的官方原话：ST CPU 的 I0.0~I0.7 支持 5V 或者 24V 输入，")
        L.append("  其他输入点仅支持 24V 输入。")
    L.append("")
    L.append("  其余输入点一律 24V。5V 信号接到 24V 输入点上会怎样，")
    L.append("  官方这一页没有写——本包不判，也不替你猜。")
    return "\n".join(L)


def render_map() -> str:
    L = ["数字量 I/O 接线速查（S7-200 SMART，官方页 2026-04-10）", "=" * 56, ""]
    L.append("端子命名：")
    L.append("  1M / 2M   DI 的公共端（每组一个 M 点）")
    L.append("  1L / 2L   DO 的组公共端，继电器输出是干节点，接负载电源")
    L.append("")
    L.append("数字量输入：")
    L.append("  · 输入点内部是双向二极管，可以接成漏型或源型")
    L.append("  · 官方：「只要每一组接成一样就行」——组内不许混")
    L.append("  · 官方：「输入点可以分组接不同的电源，这些电源之间没有联系也可以」")
    L.append("  · 官方：「不能在同一个模块的 DI 输入端同时接 NPN 和 PNP 两种信号的设备」")
    L.append("    原因是两种信号在 DI 端与 M 点的电流方向相反")
    L.append("")
    L.append("5V 输入支持范围（只有 ST 系列有）：")
    L.append("  V2   I0.0~I0.3，另外 ST20 / ST30 的 I0.6、I0.7")
    L.append("  V3   I0.0~I0.7，其他输入点仅 24V")
    L.append("")
    L.append("数字量输出：")
    L.append("  · 晶体管输出只能接成源型，不能接成漏型，即输出为 24V")
    L.append("  · DO 端只能接源型 24V 设备，即集电极开路的 PNP 设备")
    L.append("  · 继电器输出是一组共用一个公共端的干节点，可接交流或直流")
    L.append(f"  · 继电器电压等级最高到 {RELAY_MAX_V}V（接线页），"
             f"SR24 的规格表写 5 到 {RELAY_MAX_V_SPEC}V AC；一组要接同样的电压")
    L.append("  · 继电器接直流电源时，公共端接正或负都可以")
    L.append(f"  · 小于 {WEAK_SIGNAL_V}V 的弱小信号接继电器，要自己验证可靠性")
    L.append("")
    L.append("两种输出的取舍：")
    L.append("  继电器  电流大、频率受限、有机械寿命，不能做高速脉冲")
    L.append("  晶体管  电流小、频率快、无机械寿命，能做 PTO / PWM")
    L.append("")
    L.append("一个常见现场：")
    L.append("  扩展模块 DIAG 灯红色闪烁、所有通道灯也红闪，多数是缺 24V 直流供电；")
    L.append("  模块供电端有两排端子的（如 EM DR32）先核对供电接线。")
    L.append("")
    L.append("本包不判的两件事：")
    L.append("  · NPN 与 PNP 分别对应漏型还是源型——官方这一页没有明说")
    L.append("  · 额定电流与每组总电流上限——在官方样本的技术规范里，不硬编码")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["程序", "通道", "类型", "组", "信号制式", "电压", "输出类型",
              "负载类型", "负载电压", "说明"]

_DEMO_ROWS = [
    ["主程序", "X0.0", "DI", "1M", "NPN", "24V", "", "", "", "WIR0 通道认不出"],
    ["主程序", "I0.1", "DI", "1M", "NPN", "24V", "", "", "", "WIR1 同模块混 NPN/PNP"],
    ["主程序", "I0.2", "DI", "1M", "PNP", "24V", "", "", "", "WIR1 同上"],
    ["主程序", "I0.3", "DI", "2M", "源型", "24V", "", "", "", "WIR2 组内混漏型源型"],
    ["主程序", "I0.4", "DI", "2M", "漏型", "24V", "", "", "", "WIR2 同上"],
    ["主程序", "I0.5", "DI", "1M", "PNP", "5V", "", "", "", "WIR3 5V 点不支持"],
    ["主程序", "Q0.0", "DO", "1L", "漏型", "", "晶体管", "直流", "24V",
     "WIR4 DO 接成漏型"],
    ["主程序", "Q0.1", "DO", "1L", "源型", "", "晶体管", "交流", "220V",
     "WIR5 晶体管接交流"],
    ["主程序", "Q0.2", "DO", "1L", "源型", "", "继电器", "电阻", "24V",
     "WIR6 同组电压不一致"],
    ["主程序", "Q0.3", "DO", "1L", "源型", "", "继电器", "电阻", "220V",
     "WIR6 同上"],
    ["主程序", "Q0.4", "DO", "2L", "源型", "", "继电器", "电阻", "380V",
     "WIR7 超 220V"],
    ["主程序", "Q0.5", "DO", "3L", "源型", "", "继电器", "弱小信号", "3V",
     "WIR8 弱小信号"],
    ["主程序", "I0.6", "DI", "1L", "PNP", "24V", "", "", "", "WIR9 DI 用了 L 端"],
]


def _csv() -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(_DEMO_COLS)
    for r in _DEMO_ROWS:
        wr.writerow(r)
    return buf.getvalue()


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="数字量 I/O 接线核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例接线表 CSV")
    sub.add_parser("map", help="打印端子命名、输入输出接法与两条不判的说明")

    p = sub.add_parser("points", help="查某型号/固件上哪些输入点支持 5V")
    p.add_argument("--cpu", default="", help="CPU 型号，如 ST30")
    p.add_argument("--fw", default="", help="固件版本，如 V2.8 / V3.0")

    k = sub.add_parser("check", help="核对接线表 CSV")
    k.add_argument("path", help="接线表 CSV")
    k.add_argument("--cpu", default="", help="CPU 型号，如 ST40（判 5V 输入要用）")
    k.add_argument("--fw", default="", help="固件版本，如 V3.0（判 5V 输入要用）")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "points":
        print(render_points(args.cpu, args.fw))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    cpu = parse_cpu(args.cpu) if args.cpu else None
    fw = parse_fw(args.fw) if args.fw else None

    findings, blind = check(rows, cpu, fw)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "cpu": cpu,
            "fw": fw,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows, cpu, fw))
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
