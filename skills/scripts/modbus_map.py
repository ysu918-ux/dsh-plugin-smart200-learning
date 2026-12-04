#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""modbus_map.py — Modbus 点表 ↔ S7-200 SMART 地址映射核对（纯离线）。

为什么值得单做一个：Modbus 现场最费时间的三件事是**地址对不上、字数算错、区重叠**，
而且三件都不报错——主站读回来是 0 或者一个不像话的数，你去查接线查了两天。
这个工具把「点表」按官方映射公式算成 PLC 地址，再和符号表、库数据区、
各区的数量上限逐条对一遍，全程离线。

官方映射（`references/modbus-mapping.md` §一）：
  00001~00256  → Q0.0~Q31.7
  10001~10256  → I0.0~I31.7
  30001~30056  → AIW0~AIW110
  40001~4xxxx  → T ~ T + 2*(xxxx-1)，T = HoldStart（字节地址）

用法：
  python modbus_map.py demo                                    # 打印示例点表
  python modbus_map.py map 点表.csv --hold-start 1000           # 只出映射表
  python modbus_map.py check 点表.csv --hold-start 1000 --max-hold 1000 \\
         --symbols "工程.smartV3" --v-size 16 --library 0 --station 3
  python modbus_map.py check 点表.csv --hold-start 1000 --json

点表 CSV 列（表头可用中文别名，顺序随意）：
  name / 名称 / 变量名      选填，缺了用地址当名字
  address / 地址            必填：`40001` 或 `4:1` 或 `400001`（三种写法都认）
  type / 数据类型           选填：Bool/Int16/UInt16/Int32/UInt32/Float32/String
  order / 字节序            选填：ABCD / CDAB / BADC / DCBA（32 位类型才需要）
  function / 功能码         选填：1/2/3/4/5/6/15/16；给了才查「功能码与区是否匹配」

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区（V 区大小未给）；3 输入错。

边界：**不连 PLC、不读真实组态、不算库数据区实际占用**。库数据区起始地址要你给
      （`--library`，Micro/WIN SMART 里「库存储器」对话框能看到）；不给就不查 M4。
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
CHECK_CODES = ("M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9",
                "M10", "M11", "M12", "M13")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 区定义：上限是官方给出的地址范围；funcs 是该区合法的功能码
AREA = {
    "0": {"name": "线圈（Q 区）", "max": 256, "funcs": {1, 5, 15}, "target": "Q"},
    "1": {"name": "离散输入（I 区）", "max": 256, "funcs": {2}, "target": "I"},
    "3": {"name": "输入寄存器（AI 区）", "max": 56, "funcs": {4}, "target": "AIW"},
    "4": {"name": "保持寄存器（V 区）", "max": None, "funcs": {3, 6, 16}, "target": "VW"},
}
# 官方：库指令数据区占 781 字节；功能 3/16 单次最多 120 字
LIBRARY_BYTES = 781
MAX_WORDS_PER_REQUEST = 120
STATION_MIN, STATION_MAX = 1, 247
# Modbus 点表类型 → 规范类型名（宽度用 symbol_audit.WIDTH 那套口径）
MODBUS_TYPE = {
    "BOOL": "BOOL", "BIT": "BOOL", "COIL": "BOOL", "位": "BOOL",
    "INT16": "INT", "INT": "INT", "SHORT": "INT", "整数": "INT",
    "UINT16": "WORD", "UINT": "WORD", "WORD": "WORD", "无符号整数": "WORD",
    "INT32": "DINT", "DINT": "DINT", "LONG": "DINT", "双整数": "DINT",
    "UINT32": "DWORD", "UDINT": "DWORD", "DWORD": "DWORD",
    "FLOAT32": "REAL", "FLOAT": "REAL", "REAL": "REAL", "浮点数": "REAL",
    "STRING": "STRING", "字符串": "STRING",
}
# 32 位类型跨两个寄存器，必须声明字节序（协议不规定跨寄存器顺序）
WIDE_TYPES = {"DINT", "DWORD", "REAL"}
BYTE_ORDERS = {"ABCD", "CDAB", "BADC", "DCBA"}

FIELDS = {
    "name": ("name", "名称", "变量名", "点名", "tag"),
    "address": ("address", "地址", "modbus地址", "寄存器地址"),
    "type": ("type", "数据类型", "类型", "datatype"),
    "order": ("order", "字节序", "字序", "byteorder"),
    "function": ("function", "功能码", "func", "fc"),
}


# ---------------------------------------------------------------- 解析
def parse_modbus(text: str) -> tuple[str, int] | None:
    """Modbus 地址 → (区, 0 基序号)。三种写法都认，裸数字拒绝。

    `40001` / `400001`（4xxxx 与 4xxxxx 两种约定）/ `4:1` 都指向同一寄存器。
    **裸数字（如 `1`）一律拒绝**：它可能是报文偏移，也可能是 00001，
    分不清就猜错，和只读工具拒绝 `V100` 是同一个理由。
    """
    s = (text or "").strip()
    if not s:
        return None
    m = re.match(r"^([0134])\s*[:：]\s*(\d{1,5})$", s)
    if m:
        idx = int(m.group(2)) - 1
        return (m.group(1), idx) if idx >= 0 else None
    m = re.match(r"^([0134])(\d{4,5})$", s)
    if m:
        idx = int(m.group(2)) - 1
        return (m.group(1), idx) if idx >= 0 else None
    return None


def to_plc(area: str, idx: int, hold_start: int) -> str:
    """(区, 0 基序号) → PLC 地址字符串。"""
    if area in ("0", "1"):
        return f"{AREA[area]['target']}{idx // 8}.{idx % 8}"
    if area == "3":
        return f"AIW{idx * 2}"
    return f"VW{hold_start + idx * 2}"


def modbus_of(area: str, idx: int) -> str:
    """(区, 0 基序号) → 规范写法的 Modbus 地址（区 + 5 位序号）。"""
    return f"{area}{idx + 1:04d}"


def norm_type(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    key = re.sub(r"[\s_\-]", "", s).upper()
    if key in MODBUS_TYPE:
        return MODBUS_TYPE[key]
    return MODBUS_TYPE.get(s.strip())


def type_bits(type_name: str) -> int | None:
    """规范类型 → 位宽。String 返回 None（长度由内容定）。"""
    return {"BOOL": 1, "BYTE": 8, "WORD": 16, "INT": 16,
            "DWORD": 32, "DINT": 32, "REAL": 32}.get(type_name)


def registers_of(type_name: str) -> int:
    """该类型在保持寄存器区占几个字（16 位）。Bool 按 1 个位算，不占寄存器。"""
    bits = type_bits(type_name)
    if bits is None:
        return 1
    return max(1, (bits + 15) // 16)


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias:
                return (v or "").strip()
    return ""


def load_points(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "点表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "点表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        addr = _pick(row, "address")
        if not addr:
            continue
        fc_raw = _pick(row, "function")
        fc = int(fc_raw) if fc_raw.isdigit() else None
        out.append({"line": i, "name": _pick(row, "name") or addr,
                    "address": addr, "raw_type": _pick(row, "type"),
                    "type": norm_type(_pick(row, "type")),
                    "order": _pick(row, "order").upper(),
                    "function": fc})
    if not out:
        return [], "点表里没有一行有地址"
    return out, None


def load_symbols(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    if path.suffix.lower() == ".csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        out = []
        for r in csv.DictReader(text.splitlines()):
            addr = _pick(r, "address")
            if addr:
                out.append({"name": _pick(r, "name") or addr, "addr": addr,
                            "type": norm_type(_pick(r, "type")) or (_pick(r, "type")).upper()})
        return out, None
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
        if addr:
            out.append({"name": s.get("name") or addr, "addr": addr,
                        "type": norm_type(s.get("type")) or (s.get("type") or "").upper()})
    return out, None


# ---------------------------------------------------------------- 核对
def check(points: list[dict], *, hold_start: int = 0, max_hold: int | None = None,
          station: int | None = None, v_size_kb: int | None = None,
          library: int | None = None, max_iq: int = 188,
          symbols: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """返回 (发现列表, 映射表)。"""
    findings: list[dict] = []
    mapping: list[dict] = []
    v_used: list[tuple[int, int]] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    if station is not None and not (STATION_MIN <= station <= STATION_MAX):
        add("M11", "ERROR", f"从站地址 {station}",
            f"超出 1~247 的范围（官方：Modbus 从站地址取值 1~247）",
            "改成 1~247；0 是广播、248~255 保留，都不能作从站地址")

    for p in points:
        subj = f"{p['name']}（第 {p['line']} 行）"
        parsed = parse_modbus(p["address"])
        if parsed is None:
            add("M0", "ERROR", subj, f"地址解析不了：{p['address']}",
                "写 40001（4xxxx）、4:1 或 400001 都行；**裸数字不认**——"
                "它可能是报文偏移也可能是 00001，猜错比报错更害人")
            continue
        area, idx = parsed
        info = AREA[area]

        # M1 功能码与区不匹配
        if p["function"] is not None and p["function"] not in info["funcs"]:
            add("M1", "ERROR", subj,
                f"功能码 {p['function']} 不能访问{info['name']}（合法："
                + "/".join(str(x) for x in sorted(info["funcs"])) + "）",
                "换功能码或换区；1/5/15 只动 Q，2 只读 I，3/6/16 动 V，4 读 AI")

        # M2 地址超出该区上限
        if info["max"] is not None and idx + 1 > info["max"]:
            add("M2", "ERROR", subj,
                f"{info['name']} 只到 {area}{info['max']:04d}，"
                f"点表写的是 {modbus_of(area, idx)}",
                f"改到 {area}0001~{area}{info['max']:04d} 之内"
                + ("；AI 只有 56 个字" if area == "3" else ""))
            continue

        # M12 I/Q 点超过 MaxIQ（库参数）
        if area in ("0", "1") and idx + 1 > max_iq:
            add("M12", "WARN", subj,
                f"第 {idx + 1} 个点超过 MaxIQ={max_iq}，主站读不到",
                "改 MBUS_INIT 的 MaxIQ 或调整点表；映像区 256 但实际受扩展模块数限制")

        # M10 超出 MaxHold
        if area == "4" and max_hold is not None:
            need = registers_of(p["type"] or "WORD")
            if idx + need > max_hold:
                add("M10", "ERROR", subj,
                    f"用到第 {idx + need} 个保持寄存器，超过 MaxHold={max_hold}",
                    "改 MaxHold 或把点挪进范围内；MaxHold 数的是 VW 不是 VB")

        plc_addr = to_plc(area, idx, hold_start)
        mapping.append({"line": p["line"], "name": p["name"],
                        "modbus": modbus_of(area, idx), "raw": p["address"],
                        "area": area, "plc": plc_addr,
                        "type": p["type"] or "", "order": p["order"],
                        "function": p["function"]})

        # M3 映射后 V 区越界
        if area == "4" and v_size_kb:
            byte_addr = hold_start + idx * 2
            need = registers_of(p["type"] or "WORD") * 2
            limit = v_size_kb * 1024
            if byte_addr + need > limit:
                add("M3", "ERROR", subj,
                    f"映射到 {plc_addr}（VB{byte_addr}~VB{byte_addr + need - 1}），"
                    f"超出 V 区 {v_size_kb} KB（到 VB{limit - 1}）",
                    "改 HoldStart 或换更大 V 区的型号；越界读回来是 0，不会报错")

        # M4 与库指令数据区重叠：区间先记下来，循环外汇总成一条（否则逐点刷屏）
        if area == "4" and library is not None:
            byte_addr = hold_start + idx * 2
            need = registers_of(p["type"] or "WORD") * 2
            v_used.append((byte_addr, byte_addr + need))

        # M6 32 位类型必须声明字节序
        if p["type"] in WIDE_TYPES and not p["order"]:
            add("M6", "WARN", subj,
                f"{p['type']} 占两个寄存器，但没写字节序",
                "Modbus 只规定单个寄存器是 16 位大端，**跨两个寄存器怎么排协议没规定**。"
                "ABCD/CDAB/BADC/DCBA 各家不同，必须在点表里写清，否则读出来是个不像话的数")
        elif p["order"] and p["order"] not in BYTE_ORDERS:
            add("M6", "WARN", subj, f"字节序写法认不出：{p['order']}",
                "只认 ABCD / CDAB / BADC / DCBA 四种")

        # M7 与 PLC 符号表类型宽度不符
        if symbols and p["type"]:
            hit = next((s for s in symbols
                        if s["addr"].upper().replace(" ", "") == plc_addr.upper()), None)
            if hit is None:
                add("M13", "INFO", subj, f"PLC 符号表里没有 {plc_addr}",
                    "可能是未命名地址（不算错）；若 PLC 侧确有名字，说明点表没导出全",
                    basis="observed")
            else:
                w1, w2 = type_bits(hit["type"]), type_bits(p["type"])
                if w1 is not None and w2 is not None and w1 != w2:
                    add("M7", "ERROR", subj,
                        f"点表按 {p['type']}（{w2} 位）读 {plc_addr}，"
                        f"而 PLC 符号「{hit['name']}」是 {hit['type']}（{w1} 位）",
                        "按 PLC 侧类型改点表；宽度不对读出来一定是错的")

    # M4 与库指令数据区重叠（官方明确：重叠会在运行时出错）——汇总成一条，不逐点刷屏
    if library is not None and v_used:
        lo = min(s for s, _ in v_used)
        hi = max(e for _, e in v_used)
        lib_end = library + LIBRARY_BYTES
        if lo < lib_end and library < hi:
            add("M4", "ERROR", f"保持寄存器区 VB{lo}~VB{hi - 1}",
                f"与库指令数据区 VB{library}~VB{lib_end - 1}"
                f"（{LIBRARY_BYTES} 字节）重叠于 VB{max(lo, library)}~VB{min(hi, lib_end) - 1}",
                "官方原文：这两块不能有任何重叠，否则运行时出错、通信不正常。"
                "改 HoldStart 或改「库存储器」起始地址")

    # M5 点表内部寄存器重叠（含 32 位跨两个寄存器）
    occupied: dict[tuple[str, int], dict] = {}
    for p in points:
        parsed = parse_modbus(p["address"])
        if parsed is None:
            continue
        area, idx = parsed
        need = registers_of(p["type"] or "WORD") if area in ("3", "4") else 1
        for k in range(idx, idx + need):
            key = (area, k)
            if key in occupied:
                a, b = occupied[key], p
                add("M5", "ERROR", f"{a['name']} / {b['name']}",
                    f"寄存器 {modbus_of(area, k)} 被两个点占用"
                    f"（{a['name']} 第 {a['line']} 行、{b['name']} 第 {b['line']} 行）",
                    "32 位类型占两个字，最容易压到下一个点；把后面的点往后挪",
                    basis="observed")
                break
            occupied[key] = p

    # M8 功能 15 的官方限制：字节边界起始 + 点数为 8 的整数倍
    fc15 = [p for p in points
            if p["function"] == 15 and (parse_modbus(p["address"]) or ("", -1))[0] == "0"]
    if fc15:
        runs: list[list[dict]] = []
        for p in sorted(fc15, key=lambda x: parse_modbus(x["address"])[1]):
            idx = parse_modbus(p["address"])[1]
            if runs and idx == parse_modbus(runs[-1][-1]["address"])[1] + 1:
                runs[-1].append(p)
            else:
                runs.append([p])
        for run in runs:
            start = parse_modbus(run[0]["address"])[1]
            if start % 8 != 0:
                add("M8", "ERROR", f"{run[0]['name']} 起的连续段",
                    f"功能 15 写多个线圈要求**字节边界起始**，这段从 "
                    f"{modbus_of('0', start)} 开始（位 {start}，不是 8 的倍数）",
                    "从 00001/00009/00017… 这种位置开始；这是从站指令库的限制")
            if len(run) % 8 != 0:
                add("M8", "WARN", f"{run[0]['name']} 起的连续段",
                    f"功能 15 的点数是 {len(run)} 个，不是 8 的整数倍",
                    "官方限制：写多个线圈的点数必须是 8 的整数倍，补齐或拆段")

    # M9 单次请求超过 120 字
    for area in ("3", "4"):
        idxs = sorted({parse_modbus(p["address"])[1] for p in points
                       if (parse_modbus(p["address"]) or ("", -1))[0] == area})
        run = 1
        for prev, cur in zip(idxs, idxs[1:]):
            run = run + 1 if cur == prev + 1 else 1
            if run == MAX_WORDS_PER_REQUEST + 1:
                add("M9", "WARN", f"{AREA[area]['name']} 连续块",
                    f"从 {modbus_of(area, cur - MAX_WORDS_PER_REQUEST)} 起连续超过 "
                    f"{MAX_WORDS_PER_REQUEST} 个字",
                    "功能 3/16 单次最多 120 字，主站必须分段读；"
                    "点表按「一次读完」设计会失败")

    return findings, mapping


def blind_of(v_size_kb, library) -> list[str]:
    """判不了的项。终端和 `--json` 都从这里取，免得两边说的不是一回事。"""
    out: list[str] = []
    if v_size_kb is None:
        out.append("没给 V 区大小（--v-size），M3 越界没查")
    if library is None:
        out.append("没给库数据区起始地址（--library），M4 库区重叠没查")
    return out


def summarize(findings: list[dict], points: list[dict], mapping: list[dict],
              bounds_checked: bool) -> dict:
    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    areas: dict[str, int] = {}
    for m in mapping:
        areas[m["area"]] = areas.get(m["area"], 0) + 1
    return {"points": len(points), "mapped": len(mapping),
            "findings": counts, "areas": areas, "bounds_checked": bounds_checked}


def render(findings: list[dict], mapping: list[dict], stats: dict,
           blind: list[str] | None = None) -> str:
    lines = ["Modbus 点表 ↔ S7-200 SMART 地址核对（离线）", "=" * 52,
             f"点表 {stats['points']} 行，成功映射 {stats['mapped']} 行；"
             f"发现 {len(findings)} 条"]
    if stats["areas"]:
        lines.append("按区：" + "、".join(
            f"{AREA[a]['name']} {n} 点" for a, n in sorted(stats["areas"].items())))
    for b in (blind or []):
        lines.append(f"（判不了：{b}）")
    if mapping:
        lines += ["", "映射表（Modbus → PLC）："]
        for m in mapping:
            extra = f"  {m['type']}" if m["type"] else ""
            if m["order"]:
                extra += f" / {m['order']}"
            lines.append(f"  {m['modbus']:>6s} → {m['plc']:<9s} {m['name']}{extra}")
    if findings:
        lines += ["", f"发现 {len(findings)} 条："]
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    else:
        lines += ["", "没有发现问题。"]
    lines += ["", "边界："]
    for _b in BOUNDARY:
        lines.append(f"  · {_b}")
    return "\n".join(lines)


DEMO = """名称,地址,数据类型,字节序,功能码
启动按钮,00001,Bool,,1
运行指示,00002,Bool,,1
急停反馈,10001,Bool,,2
温度设定,40001,Int16,,3
温度实际,40002,Int16,,3
累计产量,40003,Int32,CDAB,3
压力,40005,Float32,ABCD,3
配方号,40007,UInt16,,3
"""


# ---------------------------------------------------------------- CLI
# 边界：`map` 与 `check` 共用 `render()`，末尾都印一遍；`check --json` 里也带一份
# （键名 `boundary`）。内容来自 `references/modbus-mapping.md` 第八节——页是给人读的，
# `--json` 是给下游读的，只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "不连 PLC、不读真实组态：HoldStart / MaxHold / 库数据区起始地址都要你从软件里读出来传进来",
    "工具不会去猜这些地址，也读不到——不给就不查对应那几条",
    "不算库数据区实际占用：只按官方给的 781 字节算重叠，不分析你实际用了多少",
    "字节序只查「有没有声明」，对错必须上设备验证",
    "只看点表这一层：不看主站轮询逻辑、不看 MBUS_MSG 的 Done/Error 处理",
    "也不看从站程序有没有覆盖写入值",
]

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Modbus 点表与 S7-200 SMART 地址映射核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例点表 CSV")

    for name, help_text in (("map", "只出映射表"), ("check", "映射 + 核对")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("points", help="Modbus 点表 CSV")
        p.add_argument("--hold-start", type=int, default=0,
                       help="保持寄存器区起始字节地址（HoldStart 的 VBx），默认 0")
        p.add_argument("--max-hold", type=int, help="MaxHold（保持寄存器字数）")
        p.add_argument("--station", type=int, help="从站地址（1~247）")
        p.add_argument("--v-size", type=int, help="V 区大小（KB），给了才查越界")
        p.add_argument("--library", type=int,
                       help=f"库指令数据区起始 VBx（占 {LIBRARY_BYTES} 字节），给了才查重叠")
        p.add_argument("--max-iq", type=int, default=188, help="MaxIQ，默认 188")
        p.add_argument("--symbols", help="PLC 工程（.smart/.smartV3）或点表 CSV")
        p.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0

    points, err = load_points(Path(args.points))
    if err:
        print(err, file=sys.stderr)
        return 3
    if args.hold_start < 0 or args.hold_start % 2 != 0:
        print(f"--hold-start 必须是非负偶数（字节地址，字对齐），收到 {args.hold_start}",
              file=sys.stderr)
        return 3
    if args.max_hold is not None and args.max_hold <= 0:
        print(f"--max-hold 必须为正数，收到 {args.max_hold}", file=sys.stderr)
        return 3
    if args.v_size is not None and args.v_size <= 0:
        print(f"--v-size 必须为正数，收到 {args.v_size}", file=sys.stderr)
        return 3
    if args.library is not None and args.library < 0:
        print(f"--library 必须是非负数，收到 {args.library}", file=sys.stderr)
        return 3
    if args.max_iq <= 0:
        print(f"--max-iq 必须为正数，收到 {args.max_iq}", file=sys.stderr)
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

    findings, mapping = check(
        points, hold_start=args.hold_start, max_hold=args.max_hold,
        station=args.station, v_size_kb=args.v_size, library=args.library,
        max_iq=args.max_iq, symbols=symbols)
    stats = summarize(findings, points, mapping, bounds_checked=args.v_size is not None)
    blind = blind_of(args.v_size, args.library)

    if args.json:
        print(json.dumps({"points": points, "mapping": mapping,
                          "findings": findings, "blind": blind, "stats": stats,
                          "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(render(findings, mapping, stats, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if args.v_size is None:
        return 2          # 没查出问题，但越界这一项没查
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
