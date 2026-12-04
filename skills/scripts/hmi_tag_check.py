#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hmi_tag_check.py — SMART LINE 变量表与 PLC 符号表的类型/地址核对（纯离线）。

为什么值得单做一个：HMI 上「数字显示成乱码」「显示 1.7e+38」「读数跳变」，
十次里有七次不是通信问题，而是**变量表里类型选错了**——组态时选 Int 读一个 Real，
或者用 VW 读一个 VD。这类错误编译不报、下载不报，只在现场亮出来。
而且它纯离线可查：HMI 变量表能导出，PLC 符号表也能离线解（`io_table.py` 那套）。

它查七件事：
  H1 地址解析不了（拼写、区域不支持）
  H2 地址缺尺寸字母（写 `V100` 而不是 `VW100`）
  H3 类型宽度与地址尺寸矛盾（Real 配了 VW）
  H4 同宽但语义不同（Real 配 DInt、Int 配 Word）
  H5 HMI 变量之间地址区间重叠且类型不同
  H6 与 PLC 符号表类型不一致
  H9 越界（给了 V 区大小才查）
  H10/H11 采集周期异常

用法：
  python hmi_tag_check.py demo                                   # 打印示例 CSV
  python hmi_tag_check.py check hmi.csv --symbols "工程.smartV3"   # 对 PLC 工程
  python hmi_tag_check.py check hmi.csv --symbols 点表.csv         # 对导出的点表
  python hmi_tag_check.py check hmi.csv --symbols "工程.smart" --cpu ST40
  python hmi_tag_check.py check hmi.csv --v-size 16 --json

HMI 变量表 CSV 列（表头可用中文别名，顺序随意）：
  name / 变量名 / 名称     选填，缺了用地址当名字
  address / 地址           必填
  type / 数据类型          必填（支持中文类型名：布尔/字节/字/双字/整数/双整数/浮点数/字符串）
  connection / 连接        选填，只做展示
  cycle / 采集周期         选填，毫秒数或 `100ms` / `1s` 写法

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区（越界未查）；3 输入错。

边界：只看**变量表这一层**，不看画面里控件绑了谁、不看脚本、不看 PLC 程序逻辑。
      类型宽度按 S7-200 SMART 的数据类型表；V 区大小按型号，未知型号必须显式给 --v-size。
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
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import symbol_audit as sa  # noqa: E402

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("H0", "H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9",
                "H10", "H11", "H12", "H13", "H14")

# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自 `references/hmi-tag-check.md` 第七节——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "只看变量表这一层：不看画面里哪个控件绑了哪个变量、不看脚本/VBS、不看 PLC 程序逻辑",
    "类型宽度按 S7-200 SMART 的数据类型表；Date 与 Time_of_Day 的宽度未逐项核实，只提示不下结论",
    "采集周期的 100 ms 下限是常规值，不是每个面板型号的硬指标，以目标面板手册为准",
    "工具报的是「该确认一下」而不是「一定错」，这一区别在 H13 的严重级上体现",
    "口令保护的 V3 工程读不了，工具会直接报错退出，不会猜",
    "变量导入的 5 项前提（软件版本、面板型号、同 PC、先建连接、仅 SMART200）只做提示，不逐项验证",
    "V 区大小按型号，未知型号要显式给 --v-size，工具不猜一个默认值",
    "采集周期与记录周期是两个参数：HMI 的「采样」和「归档写盘」不是一回事，别混",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 类型 → (位宽, 语义类)。位宽 None 表示长度由内容决定（String）。
# 语义类用于「同宽但解释不同」的判断：unsigned / signed / float / bool / string / time。
TYPE_INFO: dict[str, tuple[int | None, str]] = {
    "BOOL": (1, "bool"),
    "BYTE": (8, "unsigned"),
    "CHAR": (8, "unsigned"),
    "WORD": (16, "unsigned"),
    "INT": (16, "signed"),
    "DWORD": (32, "unsigned"),
    "DINT": (32, "signed"),
    "REAL": (32, "float"),
    "STRING": (None, "string"),
    # 时间类：S7-200 SMART 有这些类型，但 HMI 侧宽度未逐项核实，只做提示不下结论
    "TIME": (32, "time"),
    "DATE": (None, "date"),
    "TIME_OF_DAY": (None, "tod"),
}
# 中文界面下 WinCC flexible SMART 显示的类型名
TYPE_ALIAS = {
    "布尔": "BOOL", "位": "BOOL",
    "字节": "BYTE", "字符": "CHAR",
    "字": "WORD", "无符号字": "WORD",
    "整数": "INT", "整型": "INT",
    "双字": "DWORD", "无符号双字": "DWORD",
    "双整数": "DINT", "长整数": "DINT",
    "浮点数": "REAL", "实数": "REAL", "浮点": "REAL",
    "字符串": "STRING",
    "时间": "TIME", "日期": "DATE", "时刻": "TIME_OF_DAY", "时间日期": "DATE",
}
# 只有这几种宽度能由地址尺寸字母唯一确定
SIZE_WIDTH = {"": 1, "B": 8, "W": 16, "D": 32}
SIZE_NAME = {"": "位", "B": "字节(B)", "W": "字(W)", "D": "双字(D)"}
# 型号 → V 区大小（KB）。**这是 V2.7 及以下口径**（v5.42.0 起明确标注）：
# 官方《数据保持设置》的表显示 V 区按「型号 × 固件」两个维度定——
# V2.8 起整体放大一档（8→12、12→16、16→20、20→24 KB），V3.0 是 80 KB（ST/SR40）
# 与 100 KB（ST/SR60）。所以固件更高时必须用 --v-size 显式给，
# 否则会把合法地址判成 H9 越界。逐代完整表见 references/vspace-check.md。
# G2 未核实，也必须用 --v-size。
V_AREA_KB = {
    "ST20": 8, "SR20": 8, "ST30": 12, "SR30": 12,
    "ST40": 16, "SR40": 16, "ST60": 20, "SR60": 20,
    "CR40": 8, "CR60": 8,
}
# 类型语义类两两相比：宽度相同但类不同时的严重度
CLASS_CONFLICT = {
    frozenset({"float", "signed"}): "ERROR",     # Real vs DInt：位模式完全不同
    frozenset({"float", "unsigned"}): "ERROR",   # Real vs DWord
    frozenset({"signed", "unsigned"}): "WARN",   # Int vs Word：只差符号解释
    frozenset({"time", "unsigned"}): "WARN",
    frozenset({"time", "signed"}): "WARN",
}
MIN_CYCLE_MS = 100        # SMART LINE 变量采集周期的常规下限
MAX_CYCLE_MS = 3600_000

FIELDS = {
    "name": ("name", "变量名", "名称", "变量", "tag"),
    "address": ("address", "地址", "addr"),
    "type": ("type", "数据类型", "类型", "datatype"),
    "connection": ("connection", "连接", "通讯连接", "连接名"),
    "cycle": ("cycle", "采集周期", "周期", "acquisition", "acquisitioncycle"),
}


# ---------------------------------------------------------------- 归一
def norm_type(text: str) -> str | None:
    """类型名归一。认不出的返回 None（不猜）。"""
    s = (text or "").strip()
    if not s:
        return None
    key = re.sub(r"[\s_\-]", "", s).upper()
    if key in TYPE_INFO:
        return key
    if s.strip() in TYPE_ALIAS:
        return TYPE_ALIAS[s.strip()]
    return TYPE_ALIAS.get(key)


def parse_cycle_ms(text: str) -> int | None:
    """采集周期 → 毫秒。支持 `100` / `100ms` / `1s` / `2 min`。认不出返回 None。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)(ms|s|min|h)?$", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "ms"
    factor = {"ms": 1, "s": 1000, "min": 60_000, "h": 3_600_000}[unit]
    return int(round(val * factor))


def parse_addr(addr: str) -> tuple[str, int, int] | None:
    """地址 → (区域, 起始字节, 位宽)。复用符号体检的解析器，保证口径一致。"""
    return sa.parse_addr(addr)


def addr_bit_span(addr: str, type_name: str) -> tuple[int, int] | None:
    """地址 + 类型 → (起始位, 结束位)，左闭右开。

    按**位**算而不是按字节算：同一个字节里的 V0.0 与 V0.1 是两块不同的地方，
    按字节算会把它们误判成重叠。String 长度未知时按地址本身的尺寸算。
    """
    parsed = parse_addr(addr)
    if parsed is None:
        return None
    _, bit_start, addr_width = parsed
    width = TYPE_INFO.get(type_name, (None, ""))[0]
    if width is None:
        width = addr_width
    return bit_start, bit_start + max(1, width)


# ---------------------------------------------------------------- 读入
def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias:
                return (v or "").strip()
    return ""


def load_hmi(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "HMI 变量表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "HMI 变量表没有数据行（只有表头？）"
    tags = []
    for i, row in enumerate(rows, start=2):
        addr = _pick(row, "address")
        raw_type = _pick(row, "type")
        if not addr and not raw_type:
            continue
        tags.append({"line": i, "name": _pick(row, "name") or addr,
                     "address": addr, "raw_type": raw_type,
                     "type": norm_type(raw_type),
                     "connection": _pick(row, "connection"),
                     "cycle_raw": _pick(row, "cycle")})
    if not tags:
        return [], "HMI 变量表里没有一行同时给出地址或类型"
    return tags, None


def load_symbols(path: Path) -> tuple[list[dict], str | None]:
    """PLC 侧符号。工程文件走 io_table 那套；CSV 点表按表头认列。"""
    if not path.exists():
        return [], f"文件不存在：{path}"
    if path.suffix.lower() == ".csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        rows = list(csv.DictReader(text.splitlines()))
        out = []
        for r in rows:
            addr = _pick(r, "address")
            typ = _pick(r, "type")
            if addr:
                out.append({"name": _pick(r, "name") or addr, "addr": addr,
                            "type": norm_type(typ) or (typ or "").upper()})
        return out, None
    try:
        symbols, fmt = sa.load_symbols(path)
    except SystemExit:
        return [], f"读不了这个工程（口令保护或格式不支持）：{path.name}"
    except Exception as exc:                       # noqa: BLE001 — 如实报错即可
        return [], f"读工程失败：{exc}"
    out = []
    for s in symbols:
        if s.get("table", "") in sa.SYSTEM_TABLES:
            continue
        addr = (s.get("addr") or "").strip()
        if not addr:
            continue
        out.append({"name": s.get("name") or addr, "addr": addr,
                    "type": norm_type(s.get("type")) or (s.get("type") or "").upper()})
    return out, None


# ---------------------------------------------------------------- 核对
def check(tags: list[dict], symbols: list[dict], *, v_size_kb: int | None = None,
          max_cycle_ms: int = MAX_CYCLE_MS) -> list[dict]:
    findings: list[dict] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    by_addr: dict[str, list[dict]] = {}
    for t in tags:
        subj = f"{t['name']}（第 {t['line']} 行）"
        parsed = parse_addr(t["address"]) if t["address"] else None

        # H1 地址解析不了
        if not t["address"]:
            add("H1", "ERROR", subj, "地址为空", "填地址，如 VW100 / VD200 / V0.0")
            continue
        if parsed is None:
            add("H1", "ERROR", subj, f"地址解析不了：{t['address']}",
                "写成 区域+尺寸字母+序号（VW100/VD200/V0.0）；SMART 没有 DB 块，V 区就是 DB1")
            continue

        # H2 缺尺寸字母（V100 这种）
        m = sa.ADDR_RE.match(t["address"].upper().strip())
        no_size = bool(m and m.group(2) == "" and m.group(4) is None)
        if no_size:
            add("H2", "ERROR", subj, f"地址缺尺寸字母：{t['address']}",
                "补 B/W/D 或写位号（VB100 / VW100 / V100.0）；缺字母时宽度无法判定")

        # 类型认不出
        if t["type"] is None:
            add("H0", "ERROR", subj, f"类型认不出：{t['raw_type'] or '(空)'}",
                "填 Bool/Byte/Word/DWord/Int/DInt/Real/String 或对应中文名")
            continue

        width, cls = TYPE_INFO[t["type"]]
        area, _, addr_width = parsed

        # H3 类型宽度与地址尺寸矛盾（缺尺寸字母已由 H2 报过，不重复归因）
        if width is not None and width != addr_width and not no_size:
            add("H3", "ERROR", subj,
                f"类型 {t['type']} 占 {width} 位，地址 {t['address']} 是"
                f"{SIZE_NAME.get(m.group(2) if m else '', '?')}（{addr_width} 位）",
                f"地址改成对应尺寸，或类型改成 { {1: 'Bool', 8: 'Byte', 16: 'Word/Int', 32: 'DWord/DInt/Real'}.get(addr_width, '匹配的类型') }")

        # H4 String 必须从字节地址起（VB）；用 W/D 或位号都会让长度字段错位
        if t["type"] == "STRING" and m and m.group(2) != "B":
            add("H4", "ERROR", subj,
                f"String 要从字节地址起（VB），{t['address']} 用的是"
                f"{SIZE_NAME.get(m.group(2), '位地址')}",
                "改成 VB 起址；String 首字节是最大长度、次字节是实际长度，起址错一位全错")

        # 时间类：宽度未核实，只提示
        if cls in ("date", "tod") and width is None:
            add("H13", "INFO", subj,
                f"{t['type']} 的宽度未在包内核实，本项跳过宽度比对",
                "到 WinCC flexible SMART 帮助的类型表确认；不要按 Real 的 4 字节推")

        # H9 越界（给了 V 区大小才查）
        if v_size_kb and area == "V":
            span = addr_bit_span(t["address"], t["type"])
            if span:
                _, end_bit = span
                limit = v_size_kb * 1024
                end_byte = (end_bit + 7) // 8
                if end_byte > limit:
                    add("H9", "ERROR", subj,
                        f"地址超出 V 区：{t['address']} 用到 VB{end_byte - 1}，"
                        f"而 V 区只到 VB{limit - 1}（{v_size_kb} KB）",
                        "改地址或换更大 V 区的型号；别靠「读不到就是 0」蒙过去")

        # H10 / H11 采集周期
        ms = parse_cycle_ms(t["cycle_raw"])
        if t["cycle_raw"] and ms is None:
            add("H11", "INFO", subj, f"采集周期写法认不出：{t['cycle_raw']}",
                "用毫秒数或 100ms / 1s 这种写法；本项跳过")
        elif ms is not None:
            if ms < MIN_CYCLE_MS:
                add("H10", "WARN", subj,
                    f"采集周期 {ms} ms 低于 SMART LINE 常规下限 {MIN_CYCLE_MS} ms",
                    "低于下限不会更快，只会加重通信负担；短脉冲本来就不该靠 HMI 抓")
            elif ms > max_cycle_ms:
                add("H10", "WARN", subj,
                    f"采集周期 {ms} ms 超过 {max_cycle_ms} ms",
                    "确认是有意为之（省带宽）；否则趋势会严重滞后")
        elif not t["cycle_raw"]:
            add("H11", "INFO", subj, "没写采集周期",
                "默认周期通常够用；要做趋势或报警就别用默认值")

        by_addr.setdefault(t["address"].upper().replace(" ", ""), []).append(t)

    # H5 HMI 变量之间区间重叠且类型不同（按位区间判，同字节的两个位不算重叠）
    spans = []
    for t in tags:
        if t["type"] is None or not t["address"]:
            continue
        span = addr_bit_span(t["address"], t["type"])
        if span:
            spans.append((span[0], span[1], t))
    spans.sort(key=lambda x: (x[0], x[1]))
    for i, (s1, e1, t1) in enumerate(spans):
        for s2, e2, t2 in spans[i + 1:]:
            if s2 >= e1:
                break
            if t1 is t2:
                continue
            if t1["type"] != t2["type"] or t1["address"] != t2["address"]:
                add("H5", "WARN", f"{t1['name']} / {t2['name']}",
                    f"地址区间重叠：{t1['address']}（{t1['type']}）与 "
                    f"{t2['address']}（{t2['type']}）",
                    "至少有一个类型或地址写错了；重叠读取会互相踩值",
                    basis="observed")

    # H6 / H7 / H8 与 PLC 符号表比对
    sym_by_addr: dict[str, dict] = {}
    for s in symbols:
        sym_by_addr.setdefault(s["addr"].upper().replace(" ", ""), s)
    if symbols:
        for t in tags:
            if t["type"] is None or not t["address"]:
                continue
            s = sym_by_addr.get(t["address"].upper().replace(" ", ""))
            if s is None:
                add("H8", "INFO", f"{t['name']}（第 {t['line']} 行）",
                    f"PLC 符号表里没有这个地址：{t['address']}",
                    "可能是未命名地址（不算错）；若 PLC 侧确实有名字，说明点表没导出全",
                    basis="observed")
                continue
            plc_type = s["type"]
            if plc_type not in TYPE_INFO:
                continue
            w1, c1 = TYPE_INFO[plc_type]
            w2, c2 = TYPE_INFO[t["type"]]
            if w1 is not None and w2 is not None and w1 != w2:
                add("H6", "ERROR", f"{t['name']}（第 {t['line']} 行）",
                    f"HMI 选 {t['type']}，PLC 符号「{s['name']}」是 {plc_type}，宽度不同",
                    "按 PLC 侧类型改 HMI 变量；宽度不对读出来一定是错的")
            elif c1 != c2:
                sev = CLASS_CONFLICT.get(frozenset({c1, c2}), "WARN")
                add("H7", sev, f"{t['name']}（第 {t['line']} 行）",
                    f"HMI 选 {t['type']}，PLC 符号「{s['name']}」是 {plc_type}（同宽不同语义）",
                    "Real 与 DInt 位模式完全不同，必须改；Int 与 Word 只差符号，确认后统一")
            elif t["type"] == "STRING":
                add("H12", "INFO", f"{t['name']}（第 {t['line']} 行）",
                    f"两侧都是 String（PLC 侧「{s['name']}」）",
                    "HMI 侧长度要 ≥ PLC 侧最大长度 + 2（首字节最大长度、次字节实际长度）")

    # H14 同一地址被多个变量以不同周期采集
    for addr, group in by_addr.items():
        cycles = {parse_cycle_ms(t["cycle_raw"]) for t in group}
        if len(group) > 1 and len(cycles) > 1:
            add("H14", "INFO", addr,
                f"同一地址被 {len(group)} 个变量以不同周期采集："
                + "、".join(str(c) + " ms" if c else "默认" for c in sorted(cycles, key=lambda x: x or 0)),
                "合并成一个变量；重复采集只是多占通信资源", basis="observed")

    return findings


def summarize(findings: list[dict], tags: list[dict], symbols: list[dict],
              bounds_checked: bool) -> dict:
    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"tags": len(tags), "symbols": len(symbols),
            "findings": counts, "bounds_checked": bounds_checked}


def render(findings: list[dict], stats: dict) -> str:
    lines = ["HMI 变量表 × PLC 符号表 核对（离线）", "=" * 46,
             f"HMI 变量 {stats['tags']} 个；PLC 符号 {stats['symbols']} 条；"
             f"发现 {len(findings)} 条"]
    if not stats["symbols"]:
        lines.append("（没有给 PLC 符号表，H6/H7/H8 三项未做）")
    if not stats["bounds_checked"]:
        lines.append("（没给 V 区大小，H9 越界检查未做——用 --cpu 或 --v-size 打开）")
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    # 边界只留一套措辞：引用 `BOUNDARY`，不在这儿另写一遍
    # （同一个工具两套边界，改一处漏一处，最后哪套算数都说不清）。
    lines += ["", "边界："]
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


DEMO = """变量名,地址,数据类型,连接,采集周期
启动按钮,V0.0,Bool,HMI_连接_1,100ms
运行指示,V0.1,Bool,HMI_连接_1,100ms
温度设定,VD100,Real,HMI_连接_1,200ms
温度实际,VW100,Real,HMI_连接_1,200ms
产量计数,VD200,DInt,HMI_连接_1,1s
配方号,VW300,Int,HMI_连接_1,1s
报警文本,VB400,String,HMI_连接_1,1s
"""


# ---------------------------------------------------------------- CLI
def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["HMI 变量类型核对 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：变量表的类型与地址宽度是否匹配、符号名重复、地址重叠、",
              "    采集与记录周期的量级、导入前那 5 项前提的提示。", ""]
    # 指向页里的码表，不指向 `codes` 子命令——本工具没有那个子命令，
    # 写了就是「承诺一个不存在的东西」（5.165.0 刚在 profinet_map 上修过一次）。
    lines += [f"判据码 {len(CHECK_CODES)} 个（H0–H14），逐条含义见 "
              f"`references/hmi-tag-check.md` 的码表。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有越界未查（不是通过）/ 3 输入错",
              "只读离线：不连面板、不开组态软件、不写任何文件。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HMI 变量表与 PLC 符号表类型核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="能做什么、到哪儿为止（边界与退出码）")
    sub.add_parser("demo", help="打印示例变量表 CSV")

    p = sub.add_parser("check", help="核对变量表")
    p.add_argument("tags", help="HMI 变量表 CSV")
    p.add_argument("--symbols", help="PLC 工程（.smart/.smartV3）或点表 CSV")
    p.add_argument("--cpu", help=f"CPU 型号，用内置 V 区大小：{', '.join(sorted(V_AREA_KB))}")
    p.add_argument("--v-size", type=int, help="V 区大小（KB），优先于 --cpu")
    p.add_argument("--max-cycle", type=int, default=MAX_CYCLE_MS,
                   help=f"采集周期上限（ms），默认 {MAX_CYCLE_MS}")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0

    tags, err = load_hmi(Path(args.tags))
    if err:
        print(err, file=sys.stderr)
        return 3

    symbols: list[dict] = []
    if args.symbols:
        symbols, serr = load_symbols(Path(args.symbols))
        if serr:
            print(serr, file=sys.stderr)
            return 3
        if not symbols:
            print("PLC 符号表里没有可用条目（可能全在系统符号表里）", file=sys.stderr)
            return 3

    v_size = args.v_size
    if v_size is None and args.cpu:
        v_size = V_AREA_KB.get(args.cpu.strip().upper())
        if v_size is None:
            print(f"不认识型号 {args.cpu}。内置：{', '.join(sorted(V_AREA_KB))}；"
                  "其他型号请用 --v-size 直接给 KB", file=sys.stderr)
            return 3
        # 内置表是 V2.7 及以下口径。固件更高时 V 区更大，用这张表会把合法地址
        # 判成越界——所以显式提醒一句（走 stderr，不干扰 stdout 解析）。
        print("  注：--cpu 的内置 V 区大小是 **V2.7 及以下** 口径（8/12/16/20 KB）。"
              "V2.8 起整体放大一档（SR40 是 20 KB）、V3.0 是 80/100 KB——"
              "固件更高时请用 --v-size 显式给，否则合法地址会被判成 H9 越界。",
              file=sys.stderr)
    if v_size is not None and v_size <= 0:
        print(f"--v-size 必须为正数，收到 {v_size}", file=sys.stderr)
        return 3
    if args.max_cycle <= 0:
        print(f"--max-cycle 必须为正数，收到 {args.max_cycle}", file=sys.stderr)
        return 3

    findings = check(tags, symbols, v_size_kb=v_size, max_cycle_ms=args.max_cycle)
    stats = summarize(findings, tags, symbols, bounds_checked=v_size is not None)

    if args.json:
        print(json.dumps({"tags": tags, "symbols": len(symbols),
                          "findings": findings, "stats": stats,
                          "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(render(findings, stats))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if v_size is None:
        return 2          # 没查出问题，但越界这一项没查，不能算「通过」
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
