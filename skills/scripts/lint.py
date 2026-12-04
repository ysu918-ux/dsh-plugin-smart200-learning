#!/usr/bin/env python3
"""S7-200 SMART STL/AWL 纯文本确定性静态检查原型。

只执行 rules.json 中带一手来源的规则；不解析 .smart 二进制、不连接 PLC、
不替代 Micro/WIN SMART 编译器。相同输入与参数必然产生相同输出。

退出码：0 没查出 ERROR（可能有 WARN/INFO）；1 有 ERROR；3 输入错（源码或规则文件读不了、
        JSON 坏了、参数打错）；4 工具自身出错。本工具从不用 2。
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
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_RULES = HERE / "rules.json"

KNOWN_MNEMONICS = {
    "LD", "LDN", "A", "AN", "O", "ON", "=", "=I", "S", "R",
    "TON", "TOF", "TONR",
    "CTU", "CTD", "CTUD",
    "ATCH", "ENI", "DISI", "DTCH", "RETI", "CLR_EVNT",
    "CALL",
    # 边沿检测 / 逻辑栈 / 电路块 / 取反：S7-200 SMART 基础位逻辑指令。
    # 依据：smart200_mcp/stlcheck.py 的 _LOGIC_ONLY 集合（经引擎实测的合法助记符），
    # 真实工程规模扫描（real_project_sweep.py）证实它们在导出 AWL 中高频出现，
    # 此前被误报 G002「未纳入规则集」。G002 应只留给真正未知的词。
    "EU", "ED", "LPS", "LRD", "LPP", "OLD", "ALD", "NOT",
    "AI", "OI", "ANI", "ONI",
    # 独立指令段（stlcheck.py 的 _STANDALONE）
    "NEXT", "LBL", "MEND", "END", "LSCR", "SCRE",
    # 真实工程规模扫描（25 个 .smart，见 tests/real_project_sweep.py）在导出 AWL
    # 中实际出现的官方基础指令。观测证据：这些词出现在 D:/PLC 真实工程里，
    # 0.3.0 把它们误报为 G002「未知」。此处只纳入「已知、不立规则」，
    # 不声称已对它们做语义校验——未立规则的指令仍不在本原型检查范围。
    "MOVB", "MOVW", "MOVD", "MOVR", "AENO",
    "RLB", "RRB", "SLB", "SRB", "INCB", "INCW", "INCD", "DECB", "DECW", "DECD",
    "FILL", "HSC", "HDEF", "JMP", "ORB",
    # G2 V3.2 新增指令（官方《S7-200 SMART G2 V3.2 新功能概述》2026-08-26 明确列出）：
    # R_TRIG / F_TRIG 为沿指令，CTU_DINT / CTD_DINT / CTUD_DINT 为 32 位计数器，
    # IEC_TON / IEC_TOF / IEC_TONR 为 IEC 定时器。本版**只做已知性识别，不立操作数规则**：
    # 它们的操作数形式尚未经引擎逐条核实，凭猜测立规则会制造误报。
    "R_TRIG", "F_TRIG", "CTU_DINT", "CTD_DINT", "CTUD_DINT",
    "IEC_TON", "IEC_TOF", "IEC_TONR",
}
# 比较/装载/算术助记符族：本版不对其语义立规则，但它们属官方标准指令，
# 解析到即视为「已知」，不产生 G002「未纳入规则集」提示；G002 只留给真正未知的词。
# 族模式依据 smart200_mcp/stlcheck.py 的 _LD_RE/_CMP_RE（其收录经引擎实测），
# 此处只用于已知性判定，不引入该模块的任何有效性结论。
COMPARE_RE = re.compile(
    r"^(?:LDN|LD[BWDR][=<>]{1,2}|LD|LDI|[AO][BWDRI][=<>]{1,2}|[+\-*/][IWDR])$"
)


def is_known(mnem: str) -> bool:
    return mnem in KNOWN_MNEMONICS or bool(COMPARE_RE.match(mnem))


TIMERS = {"TON", "TOF", "TONR"}
COUNTERS = {"CTU", "CTD", "CTUD"}

RANGE_RE = re.compile(r"^T(\d+)$", re.IGNORECASE)
COUNTER_RE = re.compile(r"^C(\d+)$", re.IGNORECASE)
# 助记符可含比较运算符后缀（LDW>= / AW< / OW> / +I / -D / *R / /D / =I 等），
# 且运算符本身可作首字符（= 线圈、+I/-D 算术）。跨验证 c1 曾把 LDW>= 截成 LDW
# 误报 G002，故字符集纳入 = < > + - * /，并要求其后是空白或行尾。
LINE_RE = re.compile(r"^([A-Za-z_=+\-*/][A-Za-z0-9_=<>+\-*/]*)(?=\s|$)\s*(.*)$")
NETWORK_RE = re.compile(r"^Network\s+\d+\b", re.IGNORECASE)
# Micro/WIN SMART「文件→导出→程序块」产出的 AWL 块结构行。
# 这些行不是指令，必须排除，否则 ORGANIZATION_BLOCK / BEGIN 会被误报为 G002。
# 格式依据：smart200_mcp/awl.py 的 _BLOCK_HEAD / _BLOCK_END / BEGIN 解析约定。
BLOCK_HEAD_RE = re.compile(
    r"^(?:ORGANIZATION_BLOCK|PROGRAM_BLOCK|SUBROUTINE_BLOCK|INTERRUPT_BLOCK|DATA_BLOCK)\s+\S+\s*:\s*\w+\s*$",
    re.IGNORECASE,
)
BLOCK_END_RE = re.compile(
    r"^END_(?:ORGANIZATION_BLOCK|PROGRAM_BLOCK|SUBROUTINE_BLOCK|INTERRUPT_BLOCK|DATA_BLOCK)\s*$",
    re.IGNORECASE,
)
BEGIN_RE = re.compile(r"^BEGIN\s*$", re.IGNORECASE)
# 变量声明段（数据块 / 符号表导出里出现），是声明语法不是指令。
# 真实工程扫描（25 工程）中 VAR/VAR_INPUT/VAR_OUTPUT/END_VAR 贡献 118 条 G002 误报。
DECL_RE = re.compile(
    r"^(?:VAR|VAR_INPUT|VAR_OUTPUT|VAR_IN_OUT|END_VAR|VAR_TEMP)\s*$",
    re.IGNORECASE,
)


def parse_range(spec: str) -> set[int]:
    """把 '0-13,16-18,32' 解析为整数集合。"""
    result: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            result.update(range(int(lo), int(hi) + 1))
        else:
            result.add(int(part))
    return result


def load_rules(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def parse_source(text: str) -> list[dict]:
    """逐行解析 STL/AWL 文本，忽略空行、注释、Network 标题与 AWL 块结构行。

    同时接受两种输入（这是相对 0.2.0 的兼容扩展）：
      1. 纯 STL 片段（0.2.0 既有行为，向后兼容）；
      2. Micro/WIN SMART 导出的完整 AWL 块：BLOCK_HEAD/TITLE/BEGIN/Network/END_BLOCK。
    块结构行按 smart200_mcp/awl.py 的解析约定排除，不作为指令参与 G002。
    """
    entries: list[dict] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//") or NETWORK_RE.match(line):
            continue
        if line.upper().startswith("TITLE"):
            continue
        if BLOCK_HEAD_RE.match(line) or BLOCK_END_RE.match(line) or BEGIN_RE.match(line):
            continue
        if DECL_RE.match(line):
            continue
        match = LINE_RE.match(line)
        if match is None:
            entries.append({"line": lineno, "raw": line, "mnemonic": None, "ops": []})
            continue
        rest = match.group(2).strip()
        ops = [op.strip() for op in rest.split(",")] if rest else []
        entries.append(
            {"line": lineno, "raw": line, "mnemonic": match.group(1).upper(), "ops": ops}
        )
    return entries


def timer_number(entry: dict) -> int | None:
    if not entry["ops"]:
        return None
    match = RANGE_RE.match(entry["ops"][0])
    return int(match.group(1)) if match else None


def counter_number(entry: dict) -> int | None:
    if not entry["ops"]:
        return None
    match = COUNTER_RE.match(entry["ops"][0])
    return int(match.group(1)) if match else None


def severity_of(rules: dict, rule_id: str) -> str:
    for rule in rules["rules"]:
        if rule["id"] == rule_id:
            return rule["severity"]
    raise KeyError(f"unknown rule id: {rule_id}")


def diag(rules: dict, rule_id: str, line: int, message: str, evidence: str = "") -> dict:
    item = {
        "id": rule_id,
        "severity": severity_of(rules, rule_id),
        "line": line,
        "message": message,
    }
    if evidence:
        item["evidence"] = evidence
    return item


def check(entries: list[dict], rules: dict, version: str, cpu: str) -> list[dict]:
    out: list[dict] = []
    tr = rules["timer_ranges"][version]
    tonr_ok = parse_range(tr["tonr"])
    ton_tof_ok = parse_range(tr["ton_tof"])
    ms100 = parse_range(tr["ms100_ton_tof"])
    evnt_ok = parse_range(rules["event_ranges"][cpu])
    counter_ok = parse_range(rules["counter_range"])
    counter_max = int(rules["counter_pv_max_constant"])
    pt_re = re.compile(rules["pt_pattern"], re.IGNORECASE)

    timer_hits: list[tuple[int, str, int | None, list[str]]] = []
    for entry in entries:
        if entry["mnemonic"] in TIMERS:
            timer_hits.append(
                (entry["line"], entry["mnemonic"], timer_number(entry), entry["ops"])
            )

    # T001 T002 T003 T004
    for line, mnem, number, ops in timer_hits:
        allowed = tonr_ok if mnem == "TONR" else ton_tof_ok
        label = "TONR" if mnem == "TONR" else "TON/TOF"
        if number is None:
            out.append(diag(rules, "T001", line, f"{mnem} 的定时器编号无法解析：{ops[0] if ops else '(空)'}"))
        elif number not in allowed:
            out.append(
                diag(
                    rules,
                    "T001",
                    line,
                    f"目标版本 {version} 下 T{number} 不能用作 {label}（官方表1）",
                    f"允许集合：{tr['tonr'] if mnem == 'TONR' else tr['ton_tof']}",
                )
            )
        if len(ops) < 2 or not pt_re.fullmatch(ops[1]):
            out.append(
                diag(
                    rules,
                    "T004",
                    line,
                    f"{mnem} 的 PT 操作数 '{ops[1] if len(ops) > 1 else '(缺失)'}' 不在官方表2允许形式内",
                    "PT: IW/QW/VW/MW/SMW/SW/T/C/LW/AC/AIW/*VD/*LD/*AC/常数",
                )
            )
        # T005：PT 常数 0 语法合法，但官方"当前值>=预设值即置位"与"最小间隔把 PV 加 1"
        # 意味着零预设会立即/首时基满足。只做人工确认提示，不判错、不冒充真机结论。
        if len(ops) > 1 and re.fullmatch(r"-?0+", ops[1]):
            out.append(
                diag(
                    rules,
                    "T005",
                    line,
                    f"{mnem} 的 PT 常数为 0：按官方语义当前值>=预设值时定时器位置通，且官方建议为最小间隔把 PV 加 1；请确认零预设是否本意（未做真机验证）",
                    "SRC-TIMER：当前值等于或大于预设时间时定时器位接通；要确保最小时间间隔请将预设值增大1",
                )
            )

    by_t: dict[int, set[str]] = defaultdict(set)
    by_t_line: dict[int, int] = {}
    for line, mnem, number, _ in timer_hits:
        if number is None:
            continue
        by_t[number].add(mnem)
        by_t_line.setdefault(number, line)
    for number, kinds in sorted(by_t.items()):
        if "TON" in kinds and "TOF" in kinds:
            out.append(
                diag(
                    rules,
                    "T002",
                    by_t_line[number],
                    f"同一定时器号 T{number} 同时用于 TON 与 TOF",
                    "同一个定时器编号不能同时用于 TON 和 TOF 定时器",
                )
            )

    # 100ms 单次执行要求只适用于该编号确实可作为 TON/TOF 的情况；
    # 类型误用（如把 TONR 专用的 T7 用作 TON）已由 T001 报告，不重复计入 T003。
    repeated = Counter(
        number
        for _, mnem, number, _ in timer_hits
        if mnem != "TONR" and number in ms100 and number in ton_tof_ok
    )
    for number, count in sorted(repeated.items()):
        if count > 1:
            lines = [line for line, mnem, n, _ in timer_hits if mnem != "TONR" and n == number]
            out.append(
                diag(
                    rules,
                    "T003",
                    lines[0],
                    f"100ms 定时器 T{number} 出现 {count} 次（行 {', '.join(map(str, lines))}），需人工确认每扫描只执行一次",
                    "要确保在一个程序扫描周期中，只执行一次100ms定时器指令",
                )
            )

    # C001 C002 C003 C004
    counter_hits: list[tuple[int, str, int | None, list[str]]] = []
    for entry in entries:
        if entry["mnemonic"] in COUNTERS:
            counter_hits.append(
                (entry["line"], entry["mnemonic"], counter_number(entry), entry["ops"])
            )
    c_by_number: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for line, mnem, number, ops in counter_hits:
        if number is None:
            out.append(
                diag(rules, "C001", line, f"{mnem} 的计数器编号无法解析：{ops[0] if ops else '(空)'}")
            )
        elif number not in counter_ok:
            out.append(
                diag(
                    rules,
                    "C001",
                    line,
                    f"C{number} 超出 C0-C255 范围",
                    "Cxx WORD；常数（C0 到 C255）",
                )
            )
        else:
            c_by_number[number].append((line, mnem))
        pv = ops[1] if len(ops) > 1 else ""
        if not pt_re.fullmatch(pv or ""):
            out.append(
                diag(
                    rules,
                    "C003",
                    line,
                    f"{mnem} 的 PV 操作数 '{pv or '(缺失)'}' 不在官方允许形式内",
                    "PV INT：IW、QW、VW、MW、SMW、SW、LW、T、C、AC、AIW、*VD、*LD、*AC、常数",
                )
            )
        elif re.fullmatch(r"-?\d+", pv):
            value = int(pv)
            if not 0 <= value <= counter_max:
                out.append(
                    diag(
                        rules,
                        "C004",
                        line,
                        f"PV 常数 {value} 超出 0-{counter_max}",
                        "计数器计数范围为0～32767",
                    )
                )
        # C005：CTU/CTUD 以"当前值>=PV"置位计数器位，PV=0 时初始即满足；
        # CTD 的 PV 是装载值、且以"当前值=0"置位，语义不同，本规则不覆盖 CTD。
        if mnem in {"CTU", "CTUD"} and re.fullmatch(r"-?0+", pv or ""):
            out.append(
                diag(
                    rules,
                    "C005",
                    line,
                    f"{mnem} 的 PV 常数为 0：官方表中 CTU/CTUD 当前值>=预设值时计数器位接通，PV=0 时该条件初始即成立；请确认是否本意（未做真机验证）",
                    "SRC-CT：当前值>=预设值时计数器位接通；计数器计数范围0～32767",
                )
            )
    for number, hits in sorted(c_by_number.items()):
        if len(hits) > 1:
            lines = [item[0] for item in hits]
            kinds = sorted({item[1] for item in hits})
            out.append(
                diag(
                    rules,
                    "C002",
                    lines[0],
                    f"计数器号 C{number} 被分配 {len(hits)} 次（行 {', '.join(map(str, lines))}，类型 {', '.join(kinds)}）",
                    "请勿将同一计数器编号分配给多个计数器",
                )
            )

    # I001 I002 I003 I004
    atch_entries = [e for e in entries if e["mnemonic"] == "ATCH"]
    init_entries = [e for e in entries if e["mnemonic"] in {"ATCH", "ENI"}]
    has_sm01 = any("SM0.1" in e["raw"].upper() for e in entries)
    for entry in atch_entries:
        ops = entry["ops"]
        event = ops[1] if len(ops) > 1 else ""
        if not re.fullmatch(r"\d+", event or ""):
            out.append(
                diag(
                    rules,
                    "I001",
                    entry["line"],
                    f"ATCH 的事件号 '{event or '(缺失)'}' 不是数字常数，无法核对范围",
                    "EVNT: BYTE；常数：中断事件编号",
                )
            )
        else:
            number = int(event)
            if number not in evnt_ok:
                out.append(
                    diag(
                        rules,
                        "I001",
                        entry["line"],
                        f"中断事件号 {number} 不在 {cpu} 的允许范围内",
                        f"允许集合：{rules['event_ranges'][cpu]}",
                    )
                )
        routine = ops[0] if ops else ""
        match = re.fullmatch(r"(?:INT_)?(\d+)", routine or "", re.IGNORECASE)
        if match and not 0 <= int(match.group(1)) <= 127:
            out.append(
                diag(
                    rules,
                    "I002",
                    entry["line"],
                    f"中断例程编号 {match.group(1)} 超出 0-127",
                    "INT: BYTE；常数：中断例程编号（0 到 127）",
                )
            )
    if init_entries and not has_sm01:
        out.append(
            diag(
                rules,
                "I003",
                init_entries[0]["line"],
                "出现 ATCH/ENI 但全文未见 SM0.1 初始化条件，需人工确认是否只初始化一次",
                "初始化中断程序只需调用一次，因此用SM0.1作为条件",
            )
        )
    for entry in entries:
        if entry["mnemonic"] == "DISI":
            out.append(
                diag(
                    rules,
                    "I004",
                    entry["line"],
                    "DISI 只禁止处理中断，事件仍会排队；清空队列需 CLR_EVNT",
                    "DISI：禁止处理中断服务程序，但中断事件仍然会排队等候；CLR_EVNT：清空中断队列",
                )
            )

    # M001：经典 S7-200 有、SMART 没有的助记符（NETR/NETW）。
    # 依据引擎实测集合 stlcheck.py::_NOT_IN_SMART；这类词在 SMART 上会让
    # 整个网络变无效程序段。来源为二手实测，须以 POU_IsValidNet 复核。
    classic_only = rules.get("classic_only_mnemonics", {})
    for entry in entries:
        if entry["mnemonic"] in classic_only:
            out.append(
                diag(
                    rules,
                    "M001",
                    entry["line"],
                    f"{entry['mnemonic']} 是经典 S7-200 指令，S7-200 SMART 不支持：{classic_only[entry['mnemonic']]}",
                    "引擎实测 stlcheck.py::_NOT_IN_SMART；请以 POU_IsValidNet 复核",
                )
            )

    # G001 G002
    calls = [e for e in entries if e["mnemonic"] == "CALL"]
    grouped: dict[str, list[int]] = defaultdict(list)
    for entry in calls:
        target = entry["ops"][0].upper() if entry["ops"] else "(未命名)"
        grouped[target].append(entry["line"])
    for target, lines in sorted(grouped.items()):
        if len(lines) > 1:
            out.append(
                diag(
                    rules,
                    "G001",
                    lines[0],
                    f"SBR {target} 被 CALL {len(lines)} 次（行 {', '.join(map(str, lines))}），需人工确认是否同一扫描重叠",
                    "同一扫描周期多次调用含定时器/计数器的子程序会造成资源重叠",
                )
            )
    multi_call = {name: lines for name, lines in grouped.items() if len(lines) > 1}
    if multi_call and any(e["mnemonic"] in TIMERS | COUNTERS for e in entries):
        first_call_line = min(line for lines in multi_call.values() for line in lines)
        out.append(
            diag(
                rules,
                "G003",
                first_call_line,
                "同一子程序多次调用，且全文仍有定时器/计数器；对位信号计时可考虑 BGN_ITIME/CAL_ITIME",
                "S7-200 SMART 子程序多次调用时不能使用定时器；用户也可以使用BGN_ITIME和CAL_ITIME指令",
            )
        )

    for entry in entries:
        # M001 已对经典 S7-200 专属助记符报错，此处不重复以 G002 提示
        if entry["mnemonic"] and not is_known(entry["mnemonic"]) and entry["mnemonic"] not in classic_only:
            label = entry["mnemonic"] or "无法解析的行"
            out.append(
                diag(
                    rules,
                    "G002",
                    entry["line"],
                    f"'{label}' 未纳入本版规则集，只提示不判错",
                    "本原型仅覆盖已核实的一手来源，未知助记符不做错误判定",
                )
            )

    out.sort(key=lambda d: (d["line"], d["id"]))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="STL/AWL 纯文本文件（UTF-8）")
    parser.add_argument("--version", choices=["v2", "v3"], default="v2", help="目标 STL 版本：v2 / v3")
    parser.add_argument("--cpu", choices=["sr_st", "cr40"], default="sr_st", help="CPU 类别：sr_st / cr40")
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES, help="规则文件 JSON，默认 scripts/rules.json")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    args = parser.parse_args(argv)

    try:
        rules = load_rules(args.rules)
        text = args.source.read_text(encoding="utf-8")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"输入或规则文件错误：{exc}", file=sys.stderr)
        return 3

    entries = parse_source(text)
    diagnostics = check(entries, rules, args.version, args.cpu)
    counts = {
        "ERROR": sum(d["severity"] == "ERROR" for d in diagnostics),
        "WARN": sum(d["severity"] == "WARN" for d in diagnostics),
        "INFO": sum(d["severity"] == "INFO" for d in diagnostics),
    }
    if args.json:
        print(
            json.dumps(
                {
                    "meta": {
                        "file": str(args.source),
                        "target_version": args.version,
                        "cpu": args.cpu,
                        "rules_version": rules["meta"]["version"],
                        "sources": [s["id"] for s in rules["sources"]],
                    },
                    "summary": counts,
                    "diagnostics": diagnostics,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        if not diagnostics:
            print("无诊断：本版规则集内未发现问题（不代表官方编译通过）")
        for item in diagnostics:
            print(f"[{item['severity']}] {item['id']} L{item['line']}: {item['message']}")
        print(f"合计 ERROR={counts['ERROR']} WARN={counts['WARN']} INFO={counts['INFO']}")
    return 1 if counts["ERROR"] else 0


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
