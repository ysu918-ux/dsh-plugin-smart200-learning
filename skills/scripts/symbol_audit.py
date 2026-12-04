#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""symbol_audit.py — 符号表离线体检（V2 `.smart` / V3 `.smartV3` 通用，零引擎、零软件）。

为什么值得单做一个：现场最烧时间的一类故障是"程序编译过了、跑起来却不对"。
上游实测结论是——**未定义的符号名不会让编译报错，而是让整个网络变成无效程序段，
`COMPILE ret=0` 照样返回成功**。也就是说"编译通过"根本不能证明程序是好的。
符号表这一层能纯离线抓到的，正好是这类坑的上游：

  S1 名称重复（同名不同址 / 同名同址）
  S2 地址重叠（同一存储位被两个符号占用，或字地址压住了别人用的位）
  S3 类型与地址形式矛盾（BOOL 给了 VW100，或 WORD 给了 V100.3）
  S4 有名无地址 / 有地址无名（编辑残留）
  S5 V3 工程自己标的问题位（`sFlags`：地址重叠、初值非法、地址格式错、名非法…）
  S6 V2 工程自己标的问题位（重复条目 / 无效常量 / 地址列问题）

这些都不需要开 MicroWIN，也不需要引擎导出 AWL，两种工程格式都吃。

用法：
  python symbol_audit.py map                              # 能做什么、到哪儿为止
  python symbol_audit.py codes                            # S1–S6 逐条含义
  python symbol_audit.py "工程.smart"                     # 老写法，等价于 check
  python symbol_audit.py check "工程.smartV3" --json
  python symbol_audit.py "工程.smart" --include-system    # 连系统符号表一起查
  python symbol_audit.py "工程.smart" --only S2,S3        # 只看指定规则

边界：**只看符号表，不看程序逻辑**。S2 的重叠判定基于"该地址被这个符号占用"，
       不是真实读写分析；`T/C/HC/AC` 各自独立编号空间，不参与重叠判定。
       所有结论都是**复核候选**，不是官方编译结论，也不是真机结论。
       系统符号表（V3「系统变量表」/ V2「系统符号」）默认排除——它自带 279 条以上
       预置项，混进来只会淹没真问题。

退出码：0 无发现或只有 INFO；1 有 WARN 及以上；2 判不了（工程里没有符号表）；
        3 输入错（文件不存在、不是 V2/V3 工程、口令保护、参数打错）。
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
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_unpack as v2  # noqa: E402
import v3_unpack as v3  # noqa: E402

SYSTEM_TABLES = {"系统变量表", "系统符号"}


class NoSymbolTable(ValueError):
    """工程能读，但里面没有符号表这一层。

    为什么单独立一个异常：按本包的退出码契约，判定类的 2 只能是「判不了」，
    输入错一律 3。「文件根本不是工程」是输入错，「工程是对的但没有符号表」是判不了——
    两件事以前都 `return 2`，调用方分不出来。"""


# 地址解析：区域前缀（长前缀优先）+ 尺寸字母 + 主号 + 可选的位号
ADDR_RE = re.compile(r"^(SM|AI|AQ|HC|AC|S|I|Q|M|V|T|C)([BWD]?)(\d+)(?:\.(\d+))?$")
# 位/字节/字/双字各占多少位
WIDTH = {"": 1, "B": 8, "W": 16, "D": 32}
# 这些区域是独立编号空间，不参与位级重叠判定
NO_OVERLAP = {"T", "C", "HC", "AC"}
# 需要按位地址表达的符号类型
BIT_TYPES = {"BOOL"}
# 需要按字/字节地址表达的符号类型
WORD_TYPES = {"BYTE", "WORD", "DWORD", "STRING"}

# V3 sFlags 位 → (规则号, 严重度, 说明)。b14（注释被改）是正常编辑行为，不报。
V3_FLAGS = [
    (11, "S5", "WARN", "地址重叠（工程自己标记）"),
    (9, "S5", "INFO", "初值格式错误（如字符串没引号）"),
    (8, "S5", "WARN", "数据类型认识但初值非法（BOOL 给了整数等）"),
    (6, "S5", "WARN", "地址格式错误"),
    (5, "S5", "WARN", "地址值非法（无意义值）"),
    (4, "S5", "INFO", "标记为手动绑定但地址为空"),
    (3, "S5", "INFO", "变量名为空"),
    (2, "S5", "WARN", "变量名非法"),
]
# V2 条目标志字 → (规则号, 严重度, 说明)
V2_FLAGS = {
    0x0010: ("S6", "WARN", "无效或重复条目（地址列有问题）"),
    0x0030: ("S6", "WARN", "无效常量条目（值非法）"),
    0x0020: ("S6", "INFO", "只有名字，地址缺失或无效"),
    0x0008: ("S6", "INFO", "名称为空"),
}

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 `codes` 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("S1", "S2", "S3", "S4", "S5", "S6")

# 码 → (主严重级, 一句人话)。`codes` 子命令读这一份。
# 主严重级只表示「这个码最常见的落点」：S3/S4 在具体分支上会降到 INFO，
# 别把它当成硬承诺——真实级别看 `check` 每条输出里的 `[WARN]`/`[INFO]`。
CODE_DESC = {
    "S1": ("WARN", "名称重复：同名不同址（编辑残留或两张表合并过）、同名同址"),
    "S2": ("WARN", "地址重叠：同一个位被两个符号占，或字地址压住了别人用的位"),
    "S3": ("WARN", "类型与地址形式矛盾：BOOL 给了 VW100，或 WORD 给了 V100.3"),
    "S4": ("INFO", "有名无地址 / 有地址无名（编辑残留，编译时会自动分配或整段失效）"),
    "S5": ("INFO", "V3 工程自己标的问题位（sFlags：地址重叠、初值非法、地址格式错、名非法）"),
    "S6": ("INFO", "V2 工程自己标的问题位（重复条目、无效常量、地址列问题）"),
}

# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自本文件头部那段 `边界：` 与 `references/symbol-table.md` 第六节——
# 页是给人读的，`--json` 是给下游读的，只写页不写 JSON 时，agent 会把
# 「findings 为空」直接当结论。
BOUNDARY = [
    "只看符号表，不看程序逻辑：S2 的「重叠」是「这个地址被这个符号占了」，不是真实读写分析",
    "T / C / HC / AC 各自独立编号空间，不参与重叠判定",
    "所有结论都是复核候选，不是官方编译结论，也不是真机结论",
    "系统符号表默认排除（自带 279 条以上预置项，混进来只会淹没真问题），要连查得显式给 --include-system",
    "口令保护的工程读不了，工具直接报错退出，不猜也不去猜口令",
    "只读离线：不开 MicroWIN、不启动引擎、不联网、不写任何文件",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


def load_symbols(project: Path) -> tuple[list[dict[str, str]], str]:
    """按魔数判别 V2/V3，返回 (符号行, 格式标记)。"""
    head = project.read_bytes()[:4]
    if head in v2.MAGIC:
        _, body = v2.load(project)
        return v2.parse_symbols(body), "V2"
    _, _, zf = v3.load(project)
    target = next((i for i in zf.infolist() if i.filename.endswith("m_mGlbVarTables.xml")), None)
    if target is None:
        raise NoSymbolTable("工程内没有符号表（V3 缺 m_mGlbVarTables.xml）")
    return v3.parse_symbols(zf, target), "V3"


def parse_addr(addr: str) -> tuple[str, int, int] | None:
    """地址 → (区域, 起始位序号, 位宽)。不是合法地址返回 None。"""
    m = ADDR_RE.match((addr or "").upper().strip())
    if not m:
        return None
    area, size, major, minor = m.group(1), m.group(2), int(m.group(3)), m.group(4)
    if minor is not None:
        if size:                       # V100.3 这种带尺寸字母又带位号，本身就矛盾
            return None
        return area, major * 8 + int(minor), 1
    if size == "":
        return area, major * 8, 1      # 无尺寸字母按位算
    return area, major * 8, WIDTH[size]


def _flags_int(raw: str, fmt: str) -> int:
    """V3 的 sFlags 是十进制字符串；V2 的 flags 是本模块按 %04x 输出的十六进制串。"""
    text = str(raw or "").strip()
    if not text:
        return 0
    try:
        return int(text) if fmt == "V3" else int(text, 16)
    except ValueError:
        return 0


def audit(symbols: list[dict[str, str]], fmt: str, include_system: bool = False) -> list[dict]:
    """对符号行做体检，返回发现列表（按严重度、规则号排序）。"""
    findings: list[dict] = []

    def add(rule: str, sev: str, name: str, addr: str, msg: str, table: str = "") -> None:
        findings.append({"id": rule, "severity": sev, "table": table,
                         "name": name, "addr": addr, "msg": msg})

    rows = [s for s in symbols if include_system or s.get("table", "") not in SYSTEM_TABLES]

    # S1 名称重复
    by_name: dict[str, list[dict[str, str]]] = defaultdict(list)
    for s in rows:
        if s.get("name"):
            by_name[s["name"]].append(s)
    for name, group in by_name.items():
        if len(group) < 2:
            continue
        addrs = sorted({g.get("addr", "") for g in group})
        if len(addrs) == 1:
            add("S1", "WARN", name, addrs[0], f"同名同址重复 {len(group)} 次（编辑残留）",
                group[0].get("table", ""))
        else:
            add("S1", "WARN", name, ", ".join(addrs),
                f"同名但地址不同（{' / '.join(addrs)}），引用会指向哪一处不确定",
                group[0].get("table", ""))

    # S2 地址重叠
    occupied: dict[tuple[str, int], list[tuple[int, str, str]]] = defaultdict(list)
    for s in rows:
        if not s.get("name"):
            continue
        parsed = parse_addr(s.get("addr", ""))
        if parsed is None:
            continue
        area, start, width = parsed
        if area in NO_OVERLAP:
            continue
        for bit in range(start, start + width):
            occupied[(area, bit)].append((width, s["name"], s.get("addr", "")))
    reported: set[tuple[str, str]] = set()
    for (area, bit), holders in occupied.items():
        names = {h[1] for h in holders}
        if len(names) < 2:
            continue
        pair = tuple(sorted(names))[:2]
        if pair in reported:
            continue
        reported.add(pair)
        detail = "、".join(f"{n}({a})" for _, n, a in holders)
        add("S2", "WARN", pair[0], f"{area}{bit // 8}.{bit % 8}",
            f"同一存储位被多个符号占用：{detail}")

    # S3 类型与地址形式矛盾
    for s in rows:
        name, addr, typ = s.get("name", ""), s.get("addr", ""), (s.get("type") or "").upper()
        if not name or not addr or addr.startswith("常量"):
            continue
        parsed = parse_addr(addr)
        if parsed is None:
            continue
        _area, _start, width = parsed
        has_bit = "." in addr
        if typ in BIT_TYPES and not has_bit:
            add("S3", "WARN", name, addr, f"类型 {typ} 却用了字/字节地址（应带 .位号）", s.get("table", ""))
        elif typ in WORD_TYPES and has_bit:
            add("S3", "WARN", name, addr, f"类型 {typ} 却用了位地址", s.get("table", ""))
        elif typ in WORD_TYPES and width == 1 and not has_bit:
            add("S3", "INFO", name, addr, f"类型 {typ} 但地址没有尺寸字母", s.get("table", ""))

    # S4 有名无地址 / 有地址无名 / 地址本身非法
    # FB 实例表里的名字本来就没有地址（编译器自动分配），报出来全是噪音
    no_addr_ok = ("FB", "实例")
    unnamed: dict[str, list[str]] = defaultdict(list)
    for s in rows:
        name, addr, table = s.get("name", ""), s.get("addr", ""), s.get("table", "")
        if addr == "(无效地址)":
            sev = "WARN" if name else "INFO"
            add("S4", sev, name, addr,
                "地址无效（工程里存的就是非法地址，用它的网络会整段失效）", table)
            continue
        if addr == "(未知地址)":
            add("S4", "INFO", name, addr,
                "地址无法识别（区域/尺寸组合未覆盖，可能是新版本格式）", table)
            continue
        if name and not addr:
            if any(k in table for k in no_addr_ok):
                continue
            add("S4", "INFO", name, "", "有名字但没有地址（编译时会自动分配或整段失效）", table)
        elif addr and not name:
            unnamed[table].append(addr)
    for table, addrs in unnamed.items():
        shown = "、".join(sorted(addrs)[:8]) + ("…" if len(addrs) > 8 else "")
        add("S4", "INFO", "", "",
            f"{len(addrs)} 个点有地址但没命名（点表里看不到，容易漏接线）：{shown}", table)

    # S5/S6 工程自己标的标志位
    for s in rows:
        raw = _flags_int(s.get("flags", ""), fmt)
        if not raw:
            continue
        if fmt == "V3":
            for bit, rule, sev, desc in V3_FLAGS:
                if not (raw >> bit) & 1:
                    continue
                # 空行（名与地址都空）是正常占位：b2/b3 会同时置位，都不能当问题报
                if bit in (2, 3) and not s.get("name"):
                    continue
                add(rule, sev, s.get("name", ""), s.get("addr", ""), desc, s.get("table", ""))
        else:
            hit = V2_FLAGS.get(raw)
            if hit is None:
                continue
            rule, sev, desc = hit
            if raw == 0x0008 and not s.get("name") and not s.get("addr"):
                continue
            add(rule, sev, s.get("name", ""), s.get("addr", ""), desc, s.get("table", ""))

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["id"], f["name"], f["addr"]))
    return findings


def summarize(findings: list[dict]) -> dict:
    by_id: dict[str, int] = defaultdict(int)
    by_sev: dict[str, int] = defaultdict(int)
    for f in findings:
        by_id[f["id"]] += 1
        by_sev[f["severity"]] += 1
    return {"total": len(findings), "by_id": dict(sorted(by_id.items())),
            "by_severity": dict(sorted(by_sev.items()))}


def render_codes(as_json: bool = False) -> str:
    """把 6 个判定码摊开：码 / 主严重级 / 一句人话。

    为什么要有这个子命令：`check` 的每条输出都以 `[S2]` 这样的码开头，而码的含义
    只活在源码里。参考页是有意不抄码表的（抄了就会与源码脱钩），所以得给一个现查的入口。
    """
    if as_json:
        return json.dumps(
            {c: {"severity": CODE_DESC[c][0], "meaning": CODE_DESC[c][1]}
             for c in CHECK_CODES}, ensure_ascii=False, indent=2)
    lines = [f"本工具会发出 {len(CHECK_CODES)} 个判定码：", ""]
    for c in CHECK_CODES:
        sev, desc = CODE_DESC[c]
        lines.append(f"  {c:<4} {sev:<6} {desc}")
    lines += ["",
              "退出码：0 无发现或只有 INFO / 1 有 WARN 及以上 / 2 判不了 / 3 输入错",
              "参考页 `references/symbol-table.md` 有意不抄这张表——两处早晚对不上，以这里为准。"]
    return "\n".join(lines)


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["符号表离线体检 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：一个工程文件里符号表的地址一致性——名称重复、位级地址重叠、",
              "    类型与地址形式矛盾、有名无地址或有地址无名、工程自己标的问题位。",
              "    两种格式都吃：V2 的 .smart 与 V3 的 .smartV3，都不需要开 MicroWIN，",
              "    也不需要引擎导出 AWL。", ""]
    lines += [f"判据码 {len(CHECK_CODES)} 个（S1–S6），逐条含义跑 "
              f"`python scripts/symbol_audit.py codes`。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 无发现或只有 INFO / 1 有 WARN 及以上 / 2 判不了 / 3 输入错"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    # 老用法 `symbol_audit.py 工程.smart` 继续有效：第一个词不是子命令就按 check 走。
    # 不这么做的话，加 `map` 就成了破坏性变更，而文档里 20 多处都写着老写法。
    #
    # `-h` / `--help` 必须放行（HP4）：补默认子命令的这一支原先把 `--help` 也吞了，
    # 于是 `python scripts/symbol_audit.py --help` 印的是 `check` 的帮助，
    # 顶层的 `{map,codes,check}` 一次都看不见——`map` 与 `codes` 就成了
    # 「文档里有、命令行里摸不到」的子命令。见 `help_check.py` 的 HP4。
    if not raw or (raw[0] not in ("map", "codes", "check")
                   and raw[0] not in ("-h", "--help")):
        raw = ["check"] + raw

    ap = argparse.ArgumentParser(prog="symbol_audit.py",
                                 description="符号表离线体检（V2/V3 通用）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")
    p_codes = sub.add_parser("codes", help="S1–S6 逐条含义（码 / 主严重级 / 一句人话）")
    p_codes.add_argument("--json", action="store_true", help="输出 JSON")
    p = sub.add_parser("check", help="体检一个工程文件的符号表")
    p.add_argument("project", type=Path, help="工程文件或目录（.smart 或目录）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.add_argument("--include-system", action="store_true", help="连系统符号表一起查（默认排除）")
    p.add_argument("--only", help="只看指定规则，逗号分隔，如 S2,S3")
    args = ap.parse_args(raw)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "codes":
        print(render_codes(args.json))
        return 0

    if not args.project.is_file():
        print(f"工程不存在：{args.project}", file=sys.stderr)
        return 3
    try:
        symbols, fmt = load_symbols(args.project)
    except SystemExit as exc:
        # 解包层对「不是 V2/V3 工程」「口令保护」「解密失败」一律 SystemExit(3)：
        # 那都是输入错，原样带出去。
        return int(exc.code or 3)
    except NoSymbolTable as exc:
        print(f"判不了：{exc}", file=sys.stderr)
        return 2
    except (v2.FormatError, ValueError) as exc:
        print(f"格式错误：{exc}", file=sys.stderr)
        return 3

    findings = audit(symbols, fmt, args.include_system)
    if args.only:
        want = {x.strip().upper() for x in args.only.split(",") if x.strip()}
        findings = [f for f in findings if f["id"] in want]

    summary = summarize(findings)
    named = sum(1 for s in symbols if s.get("name"))
    if args.json:
        print(json.dumps({"project": args.project.name, "format": fmt, "named_symbols": named,
                          "summary": summary, "findings": findings,
                          "boundary": list(BOUNDARY)}, ensure_ascii=False, indent=2))
    else:
        print(f"工程：{args.project.name}（{fmt}，命名变量 {named} 个）")
        if not findings:
            print("  未发现符号表层面的问题。")
        for f in findings:
            head = f"[{f['severity']:<5}] {f['id']}  {f['name'] or '(无名)'}"
            if f["addr"]:
                head += f"  {f['addr']}"
            print(f"  {head}\n         {f['msg']}" + (f"  〔{f['table']}〕" if f["table"] else ""))
        print(f"\n合计 {summary['total']} 条"
              + (f"：{summary['by_severity']}" if summary["total"] else "")
              + (f"  规则分布 {summary['by_id']}" if summary["by_id"] else ""))
        for b in BOUNDARY:
            print(f"边界：{b}")

    return 1 if summary["by_severity"].get("ERROR", 0) or summary["by_severity"].get("WARN", 0) else 0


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
