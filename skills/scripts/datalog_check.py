#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""datalog_check.py — S7-200 SMART 数据日志配置核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：现场问"数据日志不对"时，说的往往是四句完全不同的话——

  「存了半天只有 3 条」      记录条数设小了，循环覆盖一直在吃老记录
  「CSV 里没有时间列」       向导里没勾时间/日期标签
  「数据是有了，但不知道几点」CPU 时钟没设，勾了标签也是错的
  「PLC 用了两年就坏了」     每扫描调一次 DATx_WRITE，把 EEPROM 写穿了

前三句纯离线可查，第四句能算出年化写入次数。官方口径很明确：
**最多 4 个数据日志、每个文件最大 2 MB、存 CPU 永久存储器、循环覆盖、
EEPROM 有擦写次数限制所以必须沿触发调用 DATx_WRITE**。
这些数字没有一个在向导界面上被强制拦住。

它查这些（D 系列）：
  D0 日志编号认不出（DL0~DL3 之外还带序号）
  D1 日志个数超过 4（官方硬限）
  D2 字段类型认不出
  D3 字段名为空
  D4 记录条数缺失或 ≤ 0
  D5 记录条数超过 65535（SMW 是 WORD，装不下）
  D6 触发方式不是沿触发（EEPROM 擦写寿命，官方明确要求沿触发）
  D7 定时触发却没给周期（留存时长与写入压力都算不出来）
  D8 时间标签和日期标签都没勾（上传的 CSV 没有时间列）
  D9 留存时长不足 24 小时（records × 周期）
  D10 同一日志内字段名重复
  D11 估算总量超过 2 MB（估算，不含时间戳与文件结构开销）
  D12 向导 V 区与库指令数据区 / MBUS 保持区 / 符号表变量重叠
  D13 勾了"上载时清除 CPU 数据"（每次上载都会清空）
  D14 日志里一个字段都没有

用法：
  python datalog_check.py demo                       # 打印示例配置 CSV
  python datalog_check.py status                     # 打印 SMB480~SMW514 状态字
  python datalog_check.py budget --fields REAL,INT,BOOL --records 5000
  python datalog_check.py check 数据日志.csv
  python datalog_check.py check 数据日志.csv --v-start 2000 --v-size 500 \
         --library 1000 --hold-start 0 --max-hold 1000 --symbols "工程.smartV3" --json

配置 CSV 列（表头可用中文别名，顺序随意；一行一个字段）：
  log / 日志 / 日志名        必填：DL0~DL3，或向导里自定义的名字
  records / 记录条数 / 条数   必填（日志级，同一日志填一次即可）
  field / 字段 / 字段名      必填
  type / 类型 / 数据类型      必填：BOOL/BYTE/WORD/INT/DWORD/DINT/REAL
  trigger / 触发方式          选填：沿 / 上升沿 / 下降沿 / 定时 / 周期
  cycle / 周期 / 周期ms       选填（定时触发时必填，单位 ms）
  time_tag / 时间标签         选填：是/否
  date_tag / 日期标签         选填：是/否
  clear_on_upload / 上载清除  选填：是/否
  v_start / V起始            选填：向导分配的 V 区起始字节（日志级）
  v_size / V区长度           选填：向导分配的 V 区字节数（日志级）

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区（没给周期或没给 V 区，
        D7/D9/D12 未做）；3 输入错。

边界：**只算配置，不算程序**。DATx_WRITE 到底在哪个网络里被调用、沿从哪来、
      有没有被条件跳过，都看不到。D11 的字节数是**按字段宽度估的**，
      不含时间戳与文件结构开销，只能当量级参考——真正的硬限是 2 MB 与 SMW 的 WORD。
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
CHECK_CODES = ("D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9",
                "D10", "D11", "D12", "D13", "D14")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 官方口径（西门子下载中心「数据日志」专题）
MAX_LOGS = 4
MAX_FILE_BYTES = 2 * 1024 * 1024      # 每个数据日志文件最大 2 MB
LIBRARY_BYTES = 781                    # 库指令数据区（与 MBUS 保持区共用这一块）
# SMW500/504/508/512（DLx_Maximum）是 WORD，记录条数装不下 65536 以上
RECORDS_WORD_MAX = 65535
MS_PER_YEAR = 365 * 24 * 3600 * 1000

# 字段类型 → 存储字节数。数据日志只接受数值型；STRING 等按未知处理。
TYPE_WIDTH = {
    "BOOL": 1, "BYTE": 1, "WORD": 2, "INT": 2,
    "DWORD": 4, "DINT": 4, "REAL": 4,
}
TYPE_ALIAS = {
    "位": "BOOL", "开关量": "BOOL", "bool": "BOOL",
    "字节": "BYTE", "无符号字节": "BYTE",
    "字": "WORD", "无符号字": "WORD",
    "整数": "INT", "有符号整数": "INT", "int16": "INT",
    "双字": "DWORD", "无符号双字": "DWORD",
    "双整数": "DINT", "长整数": "DINT", "int32": "DINT",
    "浮点": "REAL", "实数": "REAL", "float": "REAL", "浮点数": "REAL",
}
TRIGGER_ALIAS = {
    "沿": "edge", "边沿": "edge", "上升沿": "edge", "下降沿": "edge",
    "edge": "edge", "rising": "edge", "falling": "edge",
    "定时": "timer", "周期": "timer", "循环": "timer", "定时触发": "timer",
    "timer": "timer", "cycle": "timer", "periodic": "timer",
}
YES = {"是", "有", "y", "yes", "true", "1", "√", "勾选"}

# 数据日志状态字（来自工程内置系统符号表，非抄手册）
DL_STATUS = [
    (0, "SMB480", "DL0_InitResult", "SMW500", "DL0_Maximum", "SMW502", "DL0_Current"),
    (1, "SMB481", "DL1_InitResult", "SMW504", "DL1_Maximum", "SMW506", "DL1_Current"),
    (2, "SMB482", "DL2_InitResult", "SMW508", "DL2_Maximum", "SMW510", "DL2_Current"),
    (3, "SMB483", "DL3_InitResult", "SMW512", "DL3_Maximum", "SMW514", "DL3_Current"),
]

FIELDS = {
    "log": ("log", "日志", "日志名", "数据日志", "数据日志名", "名称"),
    "records": ("records", "记录条数", "条数", "最大记录数", "记录数"),
    "field": ("field", "字段", "字段名", "符号名", "变量名"),
    "type": ("type", "类型", "数据类型", "datatype"),
    "trigger": ("trigger", "触发", "触发方式", "触发类型"),
    "cycle": ("cycle", "周期", "周期ms", "调用周期", "记录周期"),
    "time_tag": ("time_tag", "时间标签", "时间", "含时间"),
    "date_tag": ("date_tag", "日期标签", "日期", "含日期"),
    "clear": ("clear_on_upload", "上载清除", "上传清除", "清除"),
    "v_start": ("v_start", "V起始", "V区起始", "向导V区起始", "起始地址"),
    "v_size": ("v_size", "V区长度", "V区大小", "向导V区长度", "长度"),
}


def _pick(row: dict, key: str) -> str:
    """按别名取列。比较时两边都转小写——别名里有 `V起始` 这种带大写字母的写法，
    只把小写化表头去比会永远比不上。"""
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def norm_type(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    up = s.upper()
    if up in TYPE_WIDTH:
        return up
    return TYPE_ALIAS.get(s.lower()) or TYPE_ALIAS.get(s)


def norm_trigger(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    return TRIGGER_ALIAS.get(s.lower()) or TRIGGER_ALIAS.get(s)


def log_index(key: str) -> int | None:
    """日志标识 → 序号 0~3；自定义名或越界序号返回 None。

    官方允许在向导里给数据日志改名，所以自定义名是**合法**的，不能当错误。
    但一旦改过名，就无法自动对上 SMB480/SMW500 这组状态字——这是盲区，不是错误。
    """
    m = re.match(r"^(?:DL|dl|Dl)?\s*([0-9]+)$", (key or "").strip())
    if not m:
        return None
    n = int(m.group(1))
    return n if 0 <= n <= 3 else None


def load_config(path: Path) -> tuple[dict[str, dict], str | None]:
    if not path.exists():
        return {}, f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return {}, "配置表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return {}, "配置表没有数据行（只有表头？）"

    logs: dict[str, dict] = {}
    for i, row in enumerate(rows, start=2):
        key = _pick(row, "log")
        if not key:
            continue
        log = logs.setdefault(key, {
            "key": key, "index": log_index(key),
            "records": None, "records_raw": "",
            "trigger": None, "trigger_raw": "",
            "cycle_ms": None, "cycle_raw": "",
            "time_tag": None, "date_tag": None, "clear": None,
            "v_start": None, "v_size": None, "fields": [], "lines": [],
        })
        log["lines"].append(i)

        # 日志级属性：取第一个填了的，后续行不再覆盖（避免同一日志前后矛盾）
        rec = _pick(row, "records")
        if rec and log["records"] is None:
            log["records_raw"] = rec
            log["records"] = int(rec) if rec.lstrip("-").isdigit() else None
        trg = _pick(row, "trigger")
        if trg and log["trigger"] is None:
            log["trigger_raw"] = trg
            log["trigger"] = norm_trigger(trg)
        cyc = _pick(row, "cycle")
        if cyc and log["cycle_ms"] is None:
            log["cycle_raw"] = cyc
            log["cycle_ms"] = int(cyc) if cyc.isdigit() else None
        for key_name, flag in (("time_tag", "time_tag"), ("date_tag", "date_tag"),
                               ("clear", "clear")):
            raw = _pick(row, key_name)
            if raw and log[flag] is None:
                log[flag] = raw.lower() in YES
        for key_name in ("v_start", "v_size"):
            raw = _pick(row, key_name)
            if raw and log[key_name] is None:
                digits = re.sub(r"^(VB|vb)", "", raw)
                log[key_name] = int(digits) if digits.isdigit() else None

        fname = _pick(row, "field")
        ftype = _pick(row, "type")
        # 只填了类型没填名字也算一行字段——否则 D3（字段名为空）永远触发不了，
        # 而"类型填了、名字忘了"正是手工录表最常漏的一列。
        if fname or ftype:
            log["fields"].append({
                "line": i, "name": fname,
                "type": norm_type(ftype),
                "type_raw": ftype,
            })
    if not logs:
        return {}, "配置表里没有一行填了日志名"
    return logs, None


def record_bytes(fields: list[dict]) -> tuple[int, list[str]]:
    """每条记录的估算字节数，以及认不出类型的字段名。"""
    total = 0
    unknown = []
    for f in fields:
        w = TYPE_WIDTH.get(f["type"] or "")
        if w is None:
            unknown.append(f"{f['name']}({f['type_raw'] or '空'})")
        else:
            total += w
    return total, unknown


def _span(start: int, size: int) -> tuple[int, int]:
    return start, start + size


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int] | None:
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return (lo, hi) if lo < hi else None


def load_symbols(path: Path) -> tuple[list[dict], str | None]:
    """PLC 符号表里的 V 区变量（系统符号表排除）。

    只关心 V 区：向导分配的也是 V 区，两者撞上就是官方那句
    「分配的存储器地址不能与其他程序存在地址重叠」。
    """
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
        parsed = sa.parse_addr(addr)
        if parsed is None or parsed[0] != "V":
            continue
        _, bit_start, width = parsed
        out.append({"name": s.get("name") or addr, "addr": addr,
                    "span": (bit_start // 8, (bit_start + width + 7) // 8)})
    return out, None


def check(logs: dict[str, dict], *, library: int | None = None,
          hold_start: int | None = None, max_hold: int | None = None,
          symbols: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    if len(logs) > MAX_LOGS:
        add("D1", "ERROR", f"配了 {len(logs)} 个数据日志",
            f"官方上限 {MAX_LOGS} 个（向导里只能选一到四个）",
            "多出来的日志向导根本建不出来；把次要的量合并进同一个日志的字段里")

    for log in logs.values():
        idx = log["index"]
        subj = f"{log['key']}（第 {'、'.join(str(n) for n in log['lines'][:3])} 行）"

        # D0 编号认不出（自定义名合法，只是对不上状态字）
        if idx is None:
            if re.search(r"[0-9]", log["key"]):
                add("D0", "ERROR", subj,
                    f"日志标识认不出：{log['key']}",
                    "写 DL0~DL3（或 0~3）；只有 4 个数据日志")
            else:
                add("D0", "INFO", subj,
                    f"日志用了自定义名「{log['key']}」，对不上状态字",
                    "自定义名合法，但 SMB480/SMW500 那组状态字按向导序号排，"
                    "需自己记住它在向导里排第几",
                    basis="observed")

        # D4 / D5 记录条数
        if log["records"] is None:
            add("D4", "ERROR", subj,
                f"记录条数缺失或不是整数：{log['records_raw'] or '(空)'}",
                "条数决定循环覆盖前能存多久；不填就等于不知道能存几天")
        elif log["records"] <= 0:
            add("D4", "ERROR", subj, f"记录条数 {log['records']} 不是正数",
                "填 0 等于一条也存不下")
        elif log["records"] > RECORDS_WORD_MAX:
            add("D5", "ERROR", subj,
                f"记录条数 {log['records']} 超过 {RECORDS_WORD_MAX}",
                "组态的最大记录数放在 SMW（WORD）里，装不下更大的值；"
                "真需要更多就拆成多个日志")

        # D14 没有字段
        if not log["fields"]:
            add("D14", "ERROR", subj, "这个日志一个字段都没有",
                "没有字段就没有记录内容；到向导第 5 步补符号名和数据类型")

        # D2 / D3 / D10 字段层
        nbytes, unknown = record_bytes(log["fields"])
        for f in log["fields"]:
            if not f["name"]:
                add("D3", "ERROR", f"{log['key']} 第 {f['line']} 行", "字段名为空",
                    "字段名是 CSV 的表头，空字段上传后分不清是哪一列")
            if f["type"] is None:
                add("D2", "ERROR", f"{log['key']}·{f['name'] or '(空)'}（第 {f['line']} 行）",
                    f"字段类型认不出：{f['type_raw'] or '(空)'}",
                    "填 BOOL/BYTE/WORD/INT/DWORD/DINT/REAL；数据日志只存数值")
        seen: dict[str, list[int]] = {}
        for f in log["fields"]:
            if f["name"]:
                seen.setdefault(f["name"], []).append(f["line"])
        for fname, lines in seen.items():
            if len(lines) > 1:
                add("D10", "WARN", f"{log['key']}·{fname}",
                    f"同名字段重复 {len(lines)} 次（第 {'、'.join(str(n) for n in lines)} 行）",
                    "CSV 里会出现两列同名，Excel 打开后看不出哪个是哪个",
                    basis="observed")

        # D6 / D7 触发方式
        if log["trigger"] is None:
            if log["trigger_raw"]:
                add("D6", "WARN", subj, f"触发方式认不出：{log['trigger_raw']}",
                    "写「沿」（上升沿/下降沿）或「定时」；定时触发要同时给周期",
                    basis="observed")
            else:
                blind.append(f"{log['key']} 没填触发方式，D6/D7/D9 未做")
        elif log["trigger"] == "timer":
            if log["cycle_ms"] is None:
                add("D7", "WARN", subj,
                    f"定时触发，但周期没给或不是整数：{log['cycle_raw'] or '(空)'}",
                    "没有周期就算不出留存时长和年化写入次数；补 cycle 列（单位 ms）")
                blind.append(f"{log['key']} 缺周期，D9 未做")
            else:
                cyc = log["cycle_ms"]
                per_year = MS_PER_YEAR // cyc if cyc > 0 else 0
                add("D6", "WARN", subj,
                    f"定时触发，周期 {cyc} ms → 年化写入约 {per_year:,} 次",
                    "官方明确：CPU 的 EEPROM 有擦写次数限制，必须用**沿触发**调用 "
                    "DATx_WRITE。改成事件沿（状态变化、批次结束）再写，"
                    "或用 M 位做沿检测只放行一次")
                if cyc > 0 and log["records"]:
                    cover_ms = log["records"] * cyc
                    if cover_ms < 24 * 3600 * 1000:
                        add("D9", "WARN", subj,
                            f"留存时长 {cover_ms / 3600000:.1f} 小时"
                            f"（{log['records']} 条 × {cyc} ms）",
                            "不到一天就被循环覆盖了，事后翻不到上周的数据；"
                            "要么加大条数，要么放宽周期",
                            basis="inferred", conf="高度可能")

        # D8 时间/日期标签
        if log["time_tag"] is False and log["date_tag"] is False:
            add("D8", "WARN", subj, "时间标签和日期标签都没勾",
                "上传的 CSV 就没有时间列，几千行数据无法定位到某一时刻；"
                "至少勾一个（前提是 CPU 时钟已经设对）")
        elif (log["time_tag"] is False) != (log["date_tag"] is False):
            add("D8", "INFO", subj, "时间标签和日期标签只勾了一个",
                "只有时间没有日期时，跨天的数据排不出先后；两个都勾更稳",
                basis="official", conf="高度可能")

        # D13 上载清除
        if log["clear"]:
            add("D13", "INFO", subj, "勾了「上载时清除 CPU 中的数据」",
                "每次上载都会把 CPU 里的记录清空；调试时连着上载两次，"
                "第二次就是空表——先确认这是你要的行为",
                basis="official")

        # D11 2 MB 估算
        if log["records"] and nbytes:
            total = nbytes * log["records"]
            if total > MAX_FILE_BYTES:
                tail = (f"（另有 {len(unknown)} 个字段类型认不出，估算未计入，实际更大）"
                        if unknown else "")
                add("D11", "WARN", subj,
                    f"估算 {nbytes} B/条 × {log['records']} 条 = "
                    f"{total / 1024 / 1024:.2f} MB，超过 2 MB{tail}",
                    "文件上限是 2 MB，实际存不到你设的条数，循环覆盖会提前开始；"
                    "减字段、减条数，或拆成两个日志",
                    basis="inferred", conf="待确认")

        # D12 向导 V 区冲突
        if log["v_start"] is not None and log["v_size"]:
            span = _span(log["v_start"], log["v_size"])
            if library is not None:
                lib = _span(library, LIBRARY_BYTES)
                hit = _overlap(span, lib)
                if hit:
                    add("D12", "ERROR", subj,
                        f"向导 V 区 VB{span[0]}~VB{span[1] - 1} 与库指令数据区 "
                        f"VB{lib[0]}~VB{lib[1] - 1} 重叠于 VB{hit[0]}~VB{hit[1] - 1}",
                        "库指令数据区不能被别的数据占用，重叠会运行时出错；"
                        "把数据日志的 V 区挪开")
            if hold_start is not None and max_hold:
                hold = _span(hold_start, max_hold * 2)
                hit = _overlap(span, hold)
                if hit:
                    add("D12", "ERROR", subj,
                        f"向导 V 区 VB{span[0]}~VB{span[1] - 1} 与 MBUS 保持寄存器区 "
                        f"VB{hold[0]}~VB{hold[1] - 1} 重叠于 VB{hit[0]}~VB{hit[1] - 1}",
                        "Modbus 主站会读到日志的元数据、写保持寄存器会改坏日志；"
                        "两块必须错开")
            if symbols:
                hits = [s for s in symbols if _overlap(span, s["span"])]
                if hits:
                    names = "、".join(f"{s['name']}({s['addr']})" for s in hits[:5])
                    add("D12", "ERROR", subj,
                        f"向导 V 区 VB{span[0]}~VB{span[1] - 1} 压住了 "
                        f"{len(hits)} 个程序变量：{names}" + ("…" if len(hits) > 5 else ""),
                        "官方原话：分配的存储器地址不能与其他程序存在地址重叠。"
                        "把数据日志的 V 区挪到空白段",
                        basis="observed")
        elif log["v_start"] is None and log["v_size"] is None:
            blind.append(f"{log['key']} 没给向导 V 区，D12 未做")

    return findings, blind


def plan(logs: dict[str, dict]) -> list[dict]:
    """每个日志的算账结果，给表格用。"""
    out = []
    for log in logs.values():
        nbytes, _ = record_bytes(log["fields"])
        rec = log["records"] or 0
        cyc = log["cycle_ms"]
        cover_ms = rec * cyc if (rec and cyc) else None
        out.append({
            "key": log["key"], "index": log["index"],
            "records": log["records"], "fields": len(log["fields"]),
            "bytes": nbytes,
            "total": nbytes * rec,
            "trigger": log["trigger"],
            "cycle_ms": cyc,
            "cover_ms": cover_ms,
            "per_year": (MS_PER_YEAR // cyc) if cyc else None,
            "time_tag": log["time_tag"], "date_tag": log["date_tag"],
        })
    return out


def _dwidth(s: str) -> int:
    """显示宽度：CJK 按 2 列算，否则 f-string 的对齐会被中文撑歪。"""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["S7-200 SMART 数据日志配置核对（离线）", "=" * 44,
             f"日志 {len(rows)} 个；发现 {len(findings)} 条"]
    if rows:
        head = [("日志", 6, False), ("条数", 8, True), ("字段", 5, True),
                ("B/条", 6, True), ("估算总量", 10, True), ("触发", 5, True),
                ("留存", 9, True), ("年化写入", 11, True)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            cover = f"{r['cover_ms'] / 3600000:.1f}h" if r["cover_ms"] else "—"
            per_year = f"{r['per_year']:,}" if r["per_year"] else "—"
            if not r["total"]:
                total = "—"
            elif r["total"] < 1024 * 1024:
                total = f"{r['total'] / 1024:.1f}KB"
            else:
                total = f"{r['total'] / 1024 / 1024:.2f}MB"
            trg = {"edge": "沿", "timer": "定时"}.get(r["trigger"] or "", "—")
            recs = str(r["records"]) if r["records"] is not None else "—"
            cells = [(r["key"], 6, False), (recs, 8, True), (str(r["fields"]), 5, True),
                     (str(r["bytes"]), 6, True), (total, 10, True), (trg, 5, True),
                     (cover, 9, True), (per_year, 11, True)]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "上线先看这几个地址（只读，来自工程内置系统符号表）："]
    lines.append("  SMB480~483  DL0~DL3 初始化结果（非 0 就是初始化失败）")
    lines.append("  SMW502/506/510/514  DL0~DL3 当前记录数（一直不动 = DATx_WRITE 没被调用）")
    lines.append("  SMW500/504/508/512  DL0~DL3 组态的最大记录数")
    lines += ["", "边界："]
    for _b in BOUNDARY:
        lines.append(f"  · {_b}")
    return "\n".join(lines)


DEMO = """日志,记录条数,字段,类型,触发方式,周期ms,时间标签,日期标签,上载清除,V起始,V区长度
DL0,1000,温度,REAL,沿,,,,是,2000,200
DL0,1000,压力,REAL,沿,,,,是,,
DL0,1000,运行状态,BOOL,沿,,,,是,,
DL1,500,累计产量,DINT,定时,1000,是,是,否,2200,120
DL1,500,当班产量,DINT,定时,1000,是,是,否,,
DL2,3000,电流,INT,定时,100,,,,,,
"""


def render_status() -> str:
    lines = ["数据日志状态字（只读，SMB480~SMW514）", "=" * 44]
    for idx, b, bn, wmax, wmaxn, wcur, wcurn in DL_STATUS:
        lines.append(f"DL{idx}  初始化 {b}（{bn}）"
                     f"　最大 {wmax}（{wmaxn}）　当前 {wcur}（{wcurn}）")
    lines += ["", "怎么用：",
              "  · 初始化结果非 0 → 这个日志根本没建起来，先查向导有没有下载进去",
              "  · 当前记录数一直是 0 或一直不动 → DATx_WRITE 没被调用（沿没来 / 条件没通）",
              "  · 当前记录数停在最大值不动 → 已进入循环覆盖，最早的记录正在被吃掉",
              "",
              "注意：工程内置符号表里 SMW508/SMW510 的**中文说明**写的是「数据日志 3」，",
              "      但符号名是 DL2_Maximum / DL2_Current——这是西门子内置表自身的笔误，",
              "      按**符号名**认（DL2 就是第 3 个日志）。工具照原文保留，不做篡改。"]
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自 `references/datalog-check.md` 第八节——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "只算配置，不算程序：DATx_WRITE 在哪个网络里被调用、沿从哪来、有没有被条件跳过，全都看不到",
    "当前记录数不动时，只能提示去查程序，不判断是哪里没触发",
    "字段宽度是估算：数据日志的内部存储格式没有公开，2 MB 的换算只能到量级",
    "不知道就不查：没给周期时相关几条不做，没给 V 区时相关那条也不做",
    "有几项没做时退出码是 2，表示没查出问题但有没做的，不是通过",
    "EEPROM 具体擦写次数官方未给可引用数字，工具只算次数、不判寿命",
    "口令保护的 V3 工程读不了，--symbols 会直接报错退出，不猜",
]


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["数据日志核对 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：配置表的条数与 2 MB 预算、字段宽度、V 区重叠、时间与日期标签、",
              "    上载清除、沿触发、SMB480~SMW514 状态字。", ""]
    lines += ["判据码见 `references/datalog-check.md` 的表（D 系列）。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有几项没做（不是通过）/ 3 输入错",
              "只读离线：不连 PLC、不读真实组态、不写任何文件。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S7-200 SMART 数据日志配置核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="能做什么、到哪儿为止（边界与退出码）")
    sub.add_parser("demo", help="打印示例配置 CSV")
    sub.add_parser("status", help="打印 SMB480~SMW514 状态字")

    b = sub.add_parser("budget", help="按字段算每条记录字节数与 2 MB 能放多少条")
    b.add_argument("--fields", required=True, help="逗号分隔的类型，如 REAL,INT,BOOL")
    b.add_argument("--records", type=int, help="要存的条数（给了就算总量）")

    p = sub.add_parser("check", help="核对数据日志配置")
    p.add_argument("config", help="配置 CSV")
    p.add_argument("--library", type=int, help="库指令数据区起始字节（默认不查）")
    p.add_argument("--hold-start", type=int, help="MBUS 保持寄存器区起始字节")
    p.add_argument("--max-hold", type=int, help="MBUS 保持寄存器区字数")
    p.add_argument("--symbols", help="PLC 工程（.smart/.smartV3），查向导 V 区是否压住程序变量")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "status":
        print(render_status())
        return 0

    if args.cmd == "budget":
        types = [t.strip() for t in args.fields.split(",") if t.strip()]
        norm = [norm_type(t) for t in types]
        bad = [t for t, n in zip(types, norm) if n is None]
        if bad:
            print(f"类型认不出：{'、'.join(bad)}；可用 "
                  f"{'/'.join(sorted(TYPE_WIDTH))}", file=sys.stderr)
            return 3
        per = sum(TYPE_WIDTH[t] for t in norm)
        cap = MAX_FILE_BYTES // per if per else 0
        print(f"字段 {len(norm)} 个：{'、'.join(norm)}")
        print(f"每条记录估算 {per} B（不含时间戳与文件结构开销）")
        print(f"2 MB 上限下最多约 {cap:,} 条")
        if args.records:
            if args.records <= 0:
                print(f"--records 必须为正数，收到 {args.records}", file=sys.stderr)
                return 3
            total = per * args.records
            print(f"{args.records:,} 条 → 估算 {total:,} B（{total / 1024 / 1024:.2f} MB）"
                  + ("，超过 2 MB 上限" if total > MAX_FILE_BYTES else "，在 2 MB 以内"))
        if cap > RECORDS_WORD_MAX:
            print(f"注意：{cap:,} 条超过了 SMW 能装的 {RECORDS_WORD_MAX}——"
                  f"真正的瓶颈是 SMW 的 WORD，不是 2 MB")
        return 0

    logs, err = load_config(Path(args.config))
    if err:
        print(err, file=sys.stderr)
        return 3
    for name, val in (("--library", args.library), ("--hold-start", args.hold_start),
                      ("--max-hold", args.max_hold)):
        if val is not None and val < 0:
            print(f"{name} 不能为负数，收到 {val}", file=sys.stderr)
            return 3
    if (args.hold_start is None) != (args.max_hold is None):
        print("--hold-start 与 --max-hold 要一起给", file=sys.stderr)
        return 3

    blind: list[str] = []
    symbols: list[dict] = []
    if args.symbols:
        symbols, serr = load_symbols(Path(args.symbols))
        if serr:
            print(serr, file=sys.stderr)
            return 3
        if not symbols:
            blind.append("符号表里没有 V 区变量，D12 的符号比对未做")

    findings, blind2 = check(logs, library=args.library,
                             hold_start=args.hold_start, max_hold=args.max_hold,
                             symbols=symbols)
    blind += blind2
    rows = plan(logs)

    if args.json:
        print(json.dumps({"logs": rows, "findings": findings, "blind": blind,
                          "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(render(findings, rows, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if blind:
        return 2          # 没查出问题，但 D6/D7/D9/D12 有没做到的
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
