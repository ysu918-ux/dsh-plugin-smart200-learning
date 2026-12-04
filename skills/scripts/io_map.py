#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""io_map.py — 硬件组态地址分配 + 与程序用点比对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：**S7-200 SMART 的 I/O 地址是"预留"的，不是"存在"的。**

官方映射惯例（见 references/io-map.md）：数字量按**字节**递增预留、
模拟量按**两点**递增预留；模块没提供的位/通道**不能被后续模块使用**，
而且**输入模块未使用的位在每个更新周期被清零**。

后果就是那个最典型的现场故障：

    模块 0 插的是 8 点输入模块（占 I8.0~I11.7 整 4 字节预留区），
    程序里写了 I9.0 —— **编译不报、下载不报、读回来永远是 0**。

因为 I9.0 落在预留区里、地址合法，但**硬件上根本没有这一位**。
这类问题用"看程序"是查不出来的，只能把组态和用点摆在一起对。

它查这些（H 系列）：
  H0 模块类型/位置认不出
  H1 模块点数超过该位置的预留区（数字量 >32 点、模拟量 >8 通道）
  H2 扩展模块超过 6 个
  H3 抄来的起始地址与官方惯例算出来的不一致
  H4 程序用的数字量地址落在预留区里、但超出该模块实际点数（恒为 0）
  H5 程序用的地址在所有模块覆盖之外（根本没配这个区）
  H6 模拟量地址号是奇数（官方按两点递增，不存在 AIW17）
  H7 程序用的模拟量通道在预留区内、但超出该模块实际通道数
  H8 硬件提供了、程序没用（INFO，只提示浪费）

用法：
  python io_map.py demo
  python io_map.py map   组态.csv
  python io_map.py check 组态.csv --symbols "工程.smartV3"
  python io_map.py check 组态.csv --used 使用点.csv --json

组态 CSV 列（一行一个模块，按 I/O 链顺序）：
  slot / 位置        必填：cpu / sb / em0~em5（或 0~5）
  kind / 类型        选填：cpu / sb / em（能从 slot 推出来时可省）
  model / 型号       选填，只做展示
  di / do / ai / aq  点数（该模块实际提供的物理点）
  start_i / start_q / start_ai / start_aq  从系统块概览表抄来的起始地址（选填）

使用点 CSV 列：
  name / 名称（选填）、address / 地址（必填）

退出码：0 查了且干净；1 有 ERROR/WARN；2 只做了分配、没做比对（没给 --symbols/--used）；
       3 输入错。

边界：**只算地址，不猜型号规格**。每个模块到底几个点，要你从软件"系统块"上方的
      概览表抄过来——官方那页也是这么建议的。工具不内置机型点数表，
      因为"某型号几个点"这件事跨代、跨订货号都可能不同，猜错比不猜更害人。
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
CHECK_CODES = ("H0", "H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只算地址，不内置机型点数表：「某型号几个点」跨代、跨订货号都可能不同，猜错比不猜更害人",
    "只做地址层：不读程序逻辑、不看模块的电气规格（电压/电流/隔离）、不判断模块是否支持某个功能",
    "模块 4~5 是按官方示例表的惯例递推的（+4 字节 / +8 通道），标 inferred，请到系统块概览表核对",
]

# 官方固定映射惯例（西门子下载中心「数据寻址」表 2）
#   CPU    : I0.0 / Q0.0，占 0~6 字节（56 点），无本体模拟量
#   信号板 : I7.0 / Q7.0，AQ12，无 AI
#   模块 n : I(8+4n).0 / Q(8+4n).0，AIW(16+16n) / AQW(16+16n)
CPU_I_BYTES = 7          # I0.0~I6.7
CPU_Q_BYTES = 7          # Q0.0~Q6.7
SB_I_BYTE = 7
SB_Q_BYTE = 7
SB_AQ_CH = 12
EM0_I_BYTE = 8
EM_I_STEP = 4            # 数字量每模块 4 字节
EM0_AI_CH = 16
EM_AI_STEP = 16          # 模拟量每模块 8 通道，通道号步进 16
EM_MAX_DI = 32           # 4 字节
EM_MAX_DO = 32
EM_MAX_AI = 8
EM_MAX_AQ = 8
SB_MAX_DI = 8
SB_MAX_DO = 8
SB_MAX_AQ = 1
MAX_EM = 6               # 官方示例表列到模块 3；4~5 按同一惯例递推，标 inferred

FIELDS = {
    "slot": ("slot", "位置", "槽位", "序号", "位置号"),
    "kind": ("kind", "类型", "模块类型"),
    "model": ("model", "型号", "模块型号", "订货号"),
    "di": ("di", "数字量输入", "输入点数", "di点数"),
    "do": ("do", "数字量输出", "输出点数", "do点数"),
    "ai": ("ai", "模拟量输入", "模拟量输入通道", "ai通道"),
    "aq": ("aq", "模拟量输出", "模拟量输出通道", "aq通道"),
    "start_i": ("start_i", "起始I", "I起始", "输入起始地址"),
    "start_q": ("start_q", "起始Q", "Q起始", "输出起始地址"),
    "start_ai": ("start_ai", "起始AI", "AI起始", "模拟量输入起始"),
    "start_aq": ("start_aq", "起始AQ", "AQ起始", "模拟量输出起始"),
}
USED_FIELDS = {
    "name": ("name", "名称", "符号名", "变量名"),
    "address": ("address", "地址", "addr"),
}


def _pick(row: dict, key: str, table: dict | None = None) -> str:
    aliases = (table or FIELDS)[key]
    for alias in aliases:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def _int(text: str) -> int | None:
    s = (text or "").strip()
    return int(s) if s.lstrip("-").isdigit() else None


def norm_slot(text: str) -> tuple[str, int | None] | None:
    """位置 → (类型, 序号)。cpu→('cpu',None)、sb→('sb',None)、em3→('em',3)。"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s in ("cpu", "本体", "plc", "主机"):
        return "cpu", None
    if s in ("sb", "信号板", "board"):
        return "sb", None
    # 位置号不设上限：写成 em7 也认，交给 H2 去报"超过 6 个"，
    # 而不是在这里报"位置认不出"——后者会让人以为格式写错了。
    m = re.match(r"^(?:em|模块|m)?(\d+)$", s)
    if m:
        return "em", int(m.group(1))
    return None


def _addr_num(text: str) -> int | None:
    """从 `I8.0` / `AIW16` / `Q12` 里取出主号（字节号或通道号）。"""
    m = re.match(r"^(?:SM|AI|AQ|I|Q)(?:[BWD])?(\d+)", (text or "").upper().strip())
    return int(m.group(1)) if m else None


def _csv_lines(text: str) -> list[str]:
    """剔掉以 `#` 开头的行，再交给 `csv.DictReader`。

    `demo` 用 `# 组态.csv` / `# 使用点.csv` 这样的标题给输出分段，用户
    `demo > t.csv` 之后直接 `check t.csv`，第一个标题就被当成表头 → 每一列读成空
    → 报「组态表里没有一行填了位置」并退 3。**样本自己跑不起来**。
    """
    return [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]


def load_config(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "组态表是空的"
    rows = list(csv.DictReader(_csv_lines(text)))
    if not rows:
        return [], "组态表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        slot_raw = _pick(row, "slot")
        if not slot_raw:
            continue
        slot = norm_slot(slot_raw)
        out.append({
            "line": i,
            "slot": slot,
            "slot_raw": slot_raw,
            "kind_raw": _pick(row, "kind"),
            "model": _pick(row, "model"),
            "di": _int(_pick(row, "di")) or 0,
            "do": _int(_pick(row, "do")) or 0,
            "ai": _int(_pick(row, "ai")) or 0,
            "aq": _int(_pick(row, "aq")) or 0,
            "start_i": _addr_num(_pick(row, "start_i")),
            "start_q": _addr_num(_pick(row, "start_q")),
            "start_ai": _addr_num(_pick(row, "start_ai")),
            "start_aq": _addr_num(_pick(row, "start_aq")),
        })
    if not out:
        return [], "组态表里没有一行填了位置"
    return out, None


def load_used(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    out = []
    for r in csv.DictReader(_csv_lines(text)):
        addr = _pick(r, "address", USED_FIELDS)
        if not addr:
            continue
        out.append({"name": _pick(r, "name", USED_FIELDS) or addr, "addr": addr})
    return out, (None if out else "使用点表里没有一行有地址")


def load_symbols(path: Path) -> tuple[list[dict], str | None]:
    """工程符号表里的 I/Q/AI/AQ 点（系统符号表排除）。"""
    if not path.exists():
        return [], f"文件不存在：{path}"
    try:
        symbols, _ = sa.load_symbols(path)
    except SystemExit:
        return [], f"读不了这个工程（口令保护或格式不支持）：{path.name}"
    except Exception as exc:                       # noqa: BLE001
        return [], f"读工程失败：{exc}"
    out = []
    for s in symbols:
        if s.get("table", "") in sa.SYSTEM_TABLES:
            continue
        addr = (s.get("addr") or "").strip()
        if not addr:
            continue
        m = re.match(r"^(SM|AI|AQ|I|Q|M|V|S|T|C|HC|AC)", addr.upper())
        if not m or m.group(1) not in ("I", "Q", "AI", "AQ"):
            continue
        out.append({"name": s.get("name") or addr, "addr": addr})
    return out, (None if out else "工程符号表里没有 I/Q/AI/AQ 点")


def alloc(modules: list[dict]) -> list[dict]:
    """按官方惯例给每个模块算出四段地址区。

    返回每项：slot/kind/index/model/di/do/ai/aq 与 i_lo..i_hi（位）、
    ai_lo..ai_hi（通道号，含端点）等。
    """
    out = []
    for m in modules:
        if m["slot"] is None:
            out.append({**m, "kind": None, "index": None})
            continue
        kind, idx = m["slot"]
        if kind == "cpu":
            i_lo, i_hi = 0, CPU_I_BYTES * 8 - 1
            q_lo, q_hi = 0, CPU_Q_BYTES * 8 - 1
            ai_lo = ai_hi = aq_lo = aq_hi = None
        elif kind == "sb":
            i_lo, i_hi = SB_I_BYTE * 8, SB_I_BYTE * 8 + 7
            q_lo, q_hi = SB_Q_BYTE * 8, SB_Q_BYTE * 8 + 7
            ai_lo = ai_hi = None
            aq_lo, aq_hi = SB_AQ_CH, SB_AQ_CH
        else:
            base = EM0_I_BYTE + EM_I_STEP * (idx or 0)
            i_lo, i_hi = base * 8, base * 8 + EM_I_STEP * 8 - 1
            q_lo, q_hi = i_lo, i_hi
            abase = EM0_AI_CH + EM_AI_STEP * (idx or 0)
            ai_lo, ai_hi = abase, abase + EM_AI_STEP - 2
            aq_lo, aq_hi = ai_lo, ai_hi
        out.append({**m, "kind": kind, "index": idx,
                    "i_lo": i_lo, "i_hi": i_hi, "q_lo": q_lo, "q_hi": q_hi,
                    "ai_lo": ai_lo, "ai_hi": ai_hi, "aq_lo": aq_lo, "aq_hi": aq_hi})
    return out


def parse_io(addr: str) -> tuple[str, int, int | None] | None:
    """地址 → (区域, 主号, 位号)。主号对 I/Q 是字节号，对 AI/AQ 是通道号。"""
    m = re.match(r"^(SM|AI|AQ|I|Q)([BWD]?)(\d+)(?:\.(\d+))?$", (addr or "").upper().strip())
    if not m:
        return None
    area, _size, major, minor = m.group(1), m.group(2), int(m.group(3)), m.group(4)
    return area, major, (int(minor) if minor is not None else None)


def check(allocd: list[dict], used: list[dict] | None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    em_count = 0
    for m in allocd:
        subj = f"{m['slot_raw']}" + (f" {m['model']}" if m["model"] else "")
        subj += f"（第 {m['line']} 行）"

        # H0 位置认不出
        if m["kind"] is None:
            add("H0", "ERROR", subj, f"模块位置认不出：{m['slot_raw']}",
                "写 cpu / sb / em0~em5（或 0~5）；位置决定地址，认不出就没法算")
            continue

        if m["kind"] == "em":
            em_count += 1

        # H1 点数超过预留区
        if m["kind"] == "cpu":
            if m["di"] > CPU_I_BYTES * 8:
                add("H1", "ERROR", subj,
                    f"本体数字量输入 {m['di']} 点，超过 I0.0~I6.7 的 "
                    f"{CPU_I_BYTES * 8} 点",
                    "本体预留区只到 I6.7，信号板从 I7.0 开始；点数抄错了")
            if m["do"] > CPU_Q_BYTES * 8:
                add("H1", "ERROR", subj,
                    f"本体数字量输出 {m['do']} 点，超过 Q0.0~Q6.7 的 "
                    f"{CPU_Q_BYTES * 8} 点", "同上")
            if m["ai"] or m["aq"]:
                add("H1", "WARN", subj,
                    f"本体填了模拟量（AI {m['ai']} / AQ {m['aq']}）",
                    "官方映射表里 CPU 本体是「无 AI」，模拟量走扩展模块或信号板；"
                    "若你这台确实带本体模拟量，请核对系统块里的实际起始地址",
                    basis="official", conf="高度可能")
        elif m["kind"] == "sb":
            if m["di"] > SB_MAX_DI or m["do"] > SB_MAX_DO:
                add("H1", "ERROR", subj,
                    f"信号板数字量 {m['di']} 入 / {m['do']} 出，超过 I7.0/Q7.0 的 8 点",
                    "信号板只占第 7 字节")
            if m["ai"]:
                add("H1", "ERROR", subj, f"信号板填了 AI {m['ai']} 路",
                    "官方映射表里信号板是「无 AI」，只有 AQ12 一路输出")
            if m["aq"] > SB_MAX_AQ:
                add("H1", "ERROR", subj, f"信号板 AQ {m['aq']} 路，只有 AQ12 一路",
                    "信号板最多 1 路模拟量输出，地址固定 AQW12")
        else:
            if m["di"] > EM_MAX_DI or m["do"] > EM_MAX_DO:
                add("H1", "ERROR", subj,
                    f"扩展模块数字量 {m['di']} 入 / {m['do']} 出，超过 4 字节预留区"
                    f"（各 {EM_MAX_DI} 点）",
                    "数字量按字节递增预留，每个模块固定占 4 字节；"
                    "装不下的点必须换模块或挪到下一个位置")
            if m["ai"] > EM_MAX_AI or m["aq"] > EM_MAX_AQ:
                add("H1", "ERROR", subj,
                    f"扩展模块模拟量 AI {m['ai']} / AQ {m['aq']}，超过 8 通道预留",
                    "模拟量按两点递增预留，每个模块固定占 8 通道")
            if (m["index"] or 0) >= 4:
                add("H1", "INFO", subj,
                    f"模块位置 {m['index']} 超出官方示例表（列到模块 3）",
                    "地址按同一惯例递推（+4 字节 / +8 通道），但请到系统块概览表核对",
                    basis="inferred", conf="高度可能")

        # H3 起始地址与惯例不符
        # 注意单位：I/Q 比的是**字节号**，AI/AQ 比的是**通道号**；
        # 内部存的是位序号，直接比会把 I7.0 的 7 和 56 判成不一致。
        for key, lo, hi, label in (
                ("start_i", m["i_lo"], m["i_hi"], "I"),
                ("start_q", m["q_lo"], m["q_hi"], "Q"),
                ("start_ai", m["ai_lo"], m["ai_hi"], "AI"),
                ("start_aq", m["aq_lo"], m["aq_hi"], "AQ")):
            got = m[key]
            if got is None or lo is None:
                continue
            expect = lo if label in ("AI", "AQ") else lo // 8
            if got != expect:
                add("H3", "ERROR", subj,
                    f"{label} 起始地址抄的是 {got}，官方惯例算出来是 {expect}",
                    "起始地址由模块在 I/O 链里的位置决定、用户改不了；"
                    "对不上说明模块顺序或型号抄错了",
                    basis="official", conf="确定")

    if em_count > MAX_EM:
        add("H2", "ERROR", f"扩展模块 {em_count} 个",
            f"超过 {MAX_EM} 个",
            "S7-200 SMART 的扩展模块数量有上限；超出的模块地址会撞到已用区",
            basis="inferred", conf="待确认")

    if used is None:
        blind.append("没给 --symbols / --used，H4/H5/H6/H7/H8 未做")
        return findings, blind

    # 覆盖表：位区间 → (模块, 提供的点数)
    def find_digital(area: str, bit: int) -> dict | None:
        for m in allocd:
            if m["kind"] is None:
                continue
            lo = m["i_lo"] if area == "I" else m["q_lo"]
            hi = m["i_hi"] if area == "I" else m["q_hi"]
            if lo is None:
                continue
            if lo <= bit <= hi:
                return m
        return None

    def find_analog(area: str, ch: int) -> dict | None:
        for m in allocd:
            if m["kind"] is None:
                continue
            lo = m["ai_lo"] if area == "AI" else m["aq_lo"]
            hi = m["ai_hi"] if area == "AQ" else m["aq_hi"]
            if lo is None:
                continue
            if lo <= ch <= hi:
                return m
        return None

    used_bits: set[tuple[str, int]] = set()
    for u in used:
        parsed = parse_io(u["addr"])
        if parsed is None:
            continue
        area, major, minor = parsed
        if area in ("I", "Q"):
            bit = major * 8 + (minor or 0)
            used_bits.add((area, bit))
            m = find_digital(area, bit)
            if m is None:
                add("H5", "ERROR", f"{u['name']}（{u['addr']}）",
                    f"{area}{major} 不在任何模块的地址区内",
                    "程序用了组态里不存在的地址；先核对模块顺序与型号",
                    basis="observed")
                continue
            provided = m["di"] if area == "I" else m["do"]
            lo_bit = m["i_lo"] if area == "I" else m["q_lo"]
            offset = bit - lo_bit
            if offset >= provided:
                last = lo_bit + provided - 1 if provided else None
                tail = (f"实际只到 {area}{last // 8}.{last % 8}" if last is not None
                        else "该模块一个点都没配")
                add("H4", "ERROR", f"{u['name']}（{u['addr']}）",
                    f"落在 {m['slot_raw']} 的预留区，但该模块只提供 {provided} 点"
                    f"（{tail}），{area}{bit // 8}.{bit % 8} 硬件上不存在",
                    "官方原话：模块没提供的位不能分配给后续模块，"
                    "而且输入模块未使用的位在每个更新周期被清零——"
                    "所以这一位读回来永远是 0。编译不报、下载也不报",
                    basis="official", conf="确定")
        else:
            if major % 2:
                add("H6", "ERROR", f"{u['name']}（{u['addr']}）",
                    f"模拟量地址 {major} 是奇数",
                    "官方：模拟量按两点递增分配，只有偶数号（AIW16/18/20…）；"
                    "奇数号不存在",
                    basis="official", conf="确定")
                continue
            m = find_analog(area, major)
            if m is None:
                add("H5", "ERROR", f"{u['name']}（{u['addr']}）",
                    f"{area}W{major} 不在任何模块的通道区内",
                    "程序用了组态里不存在的模拟量通道", basis="observed")
                continue
            lo = m["ai_lo"] if area == "AI" else m["aq_lo"]
            provided = m["ai"] if area == "AI" else m["aq"]
            offset = (major - lo) // 2
            if offset >= provided:
                tail = (f"实际只到 {area}W{lo + 2 * (provided - 1)}"
                        if provided else "该模块一个通道都没配")
                add("H7", "ERROR", f"{u['name']}（{u['addr']}）",
                    f"落在 {m['slot_raw']} 的通道预留区，但该模块只有 "
                    f"{provided} 路（{tail}），{area}W{major} 硬件上不存在",
                    "模拟量同样按固定预留分配：没配的通道丢失、不能给后续模块用；"
                    "读回来是 0 或满量程",
                    basis="official", conf="确定")

    # H8 硬件有、程序没用（按模块汇总成一条，别 I/Q 各报一遍）
    for m in allocd:
        if m["kind"] is None:
            continue
        idle = []
        for area, lo, provided in (("I", m["i_lo"], m["di"]),
                                   ("Q", m["q_lo"], m["do"])):
            if lo is None or not provided:
                continue
            miss = [b for b in range(lo, lo + provided) if (area, b) not in used_bits]
            if len(miss) == provided:
                idle.append(f"{provided} 点 {area}")
        if idle:
            add("H8", "INFO", f"{m['slot_raw']}"
                + (f" {m['model']}" if m["model"] else ""),
                "、".join(idle) + " 一个都没用到",
                "硬件配了但程序里没有对应符号；要么是预留，要么是配错了模块",
                basis="observed")

    return findings, blind


def render_map(allocd: list[dict]) -> str:
    lines = ["硬件组态地址分配（按官方固定映射惯例）", "=" * 52]

    def rng(lo, hi, unit=""):
        if lo is None:
            return "—"
        if unit == "ch":
            return f"AIW{lo}~AIW{hi}" if lo != hi else f"AQW{lo}"
        return f"{lo // 8}.{lo % 8}~{hi // 8}.{hi % 8}"

    for m in allocd:
        if m["kind"] is None:
            lines.append(f"{m['slot_raw']:<8} 位置认不出")
            continue
        name = m["slot_raw"] + (f" {m['model']}" if m["model"] else "")
        lines.append("")
        lines.append(f"{name}　（第 {m['line']} 行）")
        if m["kind"] == "cpu":
            lines.append(f"  I  {rng(m['i_lo'], m['i_hi'])}　实际 {m['di']} 点")
            lines.append(f"  Q  {rng(m['q_lo'], m['q_hi'])}　实际 {m['do']} 点")
            lines.append("  AI/AQ  —（官方映射表：CPU 本体无模拟量）")
        elif m["kind"] == "sb":
            lines.append(f"  I  {rng(m['i_lo'], m['i_hi'])}　实际 {m['di']} 点")
            lines.append(f"  Q  {rng(m['q_lo'], m['q_hi'])}　实际 {m['do']} 点")
            lines.append(f"  AQ  AQW{SB_AQ_CH}　实际 {m['aq']} 路　（信号板无 AI）")
        else:
            lines.append(f"  I  {rng(m['i_lo'], m['i_hi'])}　实际 {m['di']} 点"
                         f"（预留 {EM_MAX_DI}）")
            lines.append(f"  Q  {rng(m['q_lo'], m['q_hi'])}　实际 {m['do']} 点"
                         f"（预留 {EM_MAX_DO}）")
            lines.append(f"  AI AIW{m['ai_lo']}~AIW{m['ai_hi']}　实际 {m['ai']} 路"
                         f"（预留 {EM_MAX_AI}）")
            lines.append(f"  AQ AQW{m['aq_lo']}~AQW{m['aq_hi']}　实际 {m['aq']} 路"
                         f"（预留 {EM_MAX_AQ}）")
    lines += ["", "读法：区间是**预留区**，不是「都可用」。",
              "      预留区内超出「实际点数」的部分，硬件上不存在——",
              "      写进去不报错，读回来恒为 0（输入模块未用位每周期被清零）。"]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render(findings: list[dict], allocd: list[dict], blind: list[str]) -> str:
    lines = [render_map(allocd), ""]
    if blind:
        lines.append("没查到（盲区）：")
        lines += [f"  · {b}" for b in blind]
        lines.append("")
    if not findings:
        lines.append("没有发现问题。")
    else:
        lines.append(f"发现 {len(findings)} 条：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    return "\n".join(lines)


DEMO = """位置,类型,型号,数字量输入,数字量输出,模拟量输入,模拟量输出,起始I,起始Q,起始AI,起始AQ
cpu,CPU,CPU ST20,12,8,,,I0.0,Q0.0,,
sb,信号板,SB DT04,2,2,,,I7.0,Q7.0,,
em0,扩展模块,EM DT08,8,8,,,I8.0,Q8.0,,
em1,扩展模块,EM AR02,,,2,,I12.0,Q12.0,AIW32,
"""

USED_DEMO = """名称,地址
启动按钮,I0.0
停止按钮,I0.1
电机运行,Q0.0
报警灯,Q0.7
第9点备用,I9.0
温度1,AIW16
温度2,AIW18
温度3,AIW20
"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硬件组态地址分配与用点比对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例组态 CSV 与使用点 CSV")

    pm = sub.add_parser("map", help="只打印地址分配表")
    pm.add_argument("config", help="组态 CSV")

    p = sub.add_parser("check", help="分配 + 与用点比对")
    p.add_argument("config", help="组态 CSV")
    p.add_argument("--symbols", help="PLC 工程（.smart/.smartV3）")
    p.add_argument("--used", help="使用点 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print("# 组态.csv")
        print(DEMO, end="")
        print("\n# 使用点.csv")
        print(USED_DEMO, end="")
        return 0

    modules, err = load_config(Path(args.config))
    if err:
        print(err, file=sys.stderr)
        return 3
    allocd = alloc(modules)

    if args.cmd == "map":
        print(render_map(allocd))
        return 0

    used = None
    if args.symbols:
        used, uerr = load_symbols(Path(args.symbols))
        if uerr:
            print(uerr, file=sys.stderr)
            return 3
    elif args.used:
        used, uerr = load_used(Path(args.used))
        if uerr:
            print(uerr, file=sys.stderr)
            return 3

    findings, blind = check(allocd, used)
    if args.json:
        print(json.dumps({"modules": [
            {k: v for k, v in m.items() if k != "slot"} for m in allocd],
            "findings": findings, "blind": blind, "boundary": BOUNDARY}, ensure_ascii=False, indent=2))
    else:
        print(render(findings, allocd, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if used is None:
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
