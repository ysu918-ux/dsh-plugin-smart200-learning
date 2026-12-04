#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_xref_check.py — 包内交叉引用与自检覆盖的离线核对（只读，不碰设备）。

一句话：这个包的参考页、脚本、回归之间互相点名上百次。点错了名字不会报错，只会
让人按图索骥找不到东西——`g2-stop.md` 里就写过 `g2_restart.md`（真名是
`g2-restart.md`，只差一个下划线），而 `package_check.py` 的 C2 只查 `.md` 点名的
`.py`，裸 `.md` 名字没人管。

这一版把三类「账」做成可重复执行的门禁：

1. 引用能不能落地：带路径的 `references/x.md`、`scripts/x.py`、`tests/x.py`、
   `evals/x.py`、`scripts/x.json`、`scripts/x.jsonl` 必须真的在包里；裸名字 `x.md` 只查「像不像打错」——去掉 `-`/`_` 之后与某个参考页
   同名，但字面不同，就是打错了。完全不像的（`API.md`、`LICENSE.md`）当外部引用，
   不判；
2. 检查码前缀会不会撞车：两个以上工具用同一个前缀（都叫 `ST0`），现场拿着码去查
   文档会对不上号；
3. 自检覆盖有没有漏：参考页没人引用（孤儿页）、有判据的工具没有回归、回归没进
   `references/tool-catalog.md` 的测试表。

为什么排除 `CHANGELOG.md`：它是历史文本，里面写的 `io_map.md`、
`openness-patterns.md` 是当年级别的外部仓库结构，拿今天的包去对账必然误报。历史靠
CHANGELOG 追溯，门禁只管当下还在用的页与工具。

用法
----
    python doc_xref_check.py map
    python doc_xref_check.py refs
    python doc_xref_check.py codes
    python doc_xref_check.py scan [--json] [--verbose]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（包根目录结构不对，缺 SKILL.md 或 references / scripts / tests）。

判据
----
    DX0  ERROR  包根目录结构不对（缺 SKILL.md / references / scripts / tests）
    DX1  ERROR  带路径的引用断链（references/ scripts/ tests/ evals/ 下的 md/py/json/jsonl 不存在）
    DX2  ERROR  裸名字像打错（去掉 -/_ 后与某个参考页同名，但字面不同）
    DX3  ERROR  检查码前缀撞车（两个以上工具用同一个前缀）
    DX4  WARN   孤儿参考页（入口三页一次都没提到）
    DX5  WARN   有判据的工具没有回归（没有任何测试引用它）
    DX6  WARN   回归没进 references/tool-catalog.md 的测试表
    DX8  ERROR  目录与章节对不上（写了「## 目录」的页，条目要与 `## ` 章节一一对应）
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
import importlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF_DIR = ROOT / "references"
SCRIPT_DIR = ROOT / "scripts"
TEST_DIR = ROOT / "tests"

CHECK_CODES = tuple(f"DX{i}" for i in range(9))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}

# 超过这么多行的参考页必须有目录（官方 skill 规范给的是 300 行）
LONG_PAGE = 300
SEVERITY["DX4"] = "WARN"
SEVERITY["DX5"] = "WARN"
SEVERITY["DX6"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "DX0": "包根目录结构不对（缺 SKILL.md / references / scripts / tests）",
    "DX1": "带路径的引用断链（references/ scripts/ tests/ evals/ 下的 md/py/json/jsonl 不存在）",
    "DX2": "裸名字像打错（去掉 -/_ 后与某个参考页同名，但字面不同）",
    "DX3": "检查码前缀撞车（两个以上工具用同一个前缀）",
    "DX4": "孤儿参考页（入口三页一次都没提到）",
    "DX5": "有判据的工具没有回归（没有任何测试引用它）",
    "DX6": "回归没进 references/tool-catalog.md 的测试表",
    "DX7": f"长页没有目录（超过 {LONG_PAGE} 行的参考页要先能扫一眼章节）",
    "DX8": "目录与章节对不上（写了目录的页，条目要与 `## ` 章节一一对应）",
}

# 扫哪些文件：当下还在用的页。CHANGELOG 是历史文本，排除（见文件头）。
SCAN_FILES = ("SKILL.md", "scripts/README.md")
# 入口三页：DX4 判「这一页用户能不能从入口走到」。SKILL.md 在 v5.139.0 瘦身后
# 只剩处方与铁律，按场景找页、按用途找工具各有一页索引，三页合起来才是入口。
ENTRY_DOCS = ("SKILL.md", "references/routing-index.md", "references/tool-index.md")

# 台账与原型页：记的是当时的做法与一次性脚本（用完即删），拿今天对账必然误报。
# 这几页的引用不判 DX1/DX2，但仍参与 DX4（孤儿页）与全文扫描。
HISTORICAL_DOCS = {"evidence-ledger.md", "static-check-prototype.md",
                   "headless-cli.md"}

# 已知的前缀撞车：改码号会打断 CHANGELOG 与用户手里的旧结论，只白名单不改。
# 键是（前缀, 工具名...），值是这个前缀在各工具里各自判什么——这句话会印在 `map` 里，
# 也是 references/doc-xref.md「前缀占用表」那一节的机器可读副本。
# 为什么现在有 10 条：v5.129.0 之前这张表只认 import 得到 CHECK_CODES 的脚本，
# 12 个工具（io_map、modbus_map、profinet_map、symbol_audit、acq_reconcile 等）
# 根本不声明 CHECK_CODES，撞车对 DX3 不可见，于是「只有 D 和 T 两处」是假的。
KNOWN_PREFIX_CLASHES = {
    ("C", "g2_io_capacity_check.py", "hsc_check.py"):
        "G2 ST32 扩展点数上限 / 高速计数器组态",
    ("D", "datalog_check.py", "dio_cfg_check.py", "hw_diag_check.py"):
        "数据日志配置 / 数字量 I/O 组态 / 模块 ID 与报警字解码",
    ("G", "analog_cfg_check.py", "security_check.py"):
        "模拟量通道组态 / 系统块「安全」",
    ("H", "analog_cfg_check.py", "hmi_tag_check.py", "io_map.py"):
        "模拟量报警项与参数节点 / HMI 变量表类型地址 / 硬件组态地址分配",
    ("K", "clock_check.py", "g2_motion_combo_check.py"):
        "时间戳链路 / G2 运动控制组态合法性",
    ("M", "modbus_map.py", "motion_check.py"):
        "Modbus 点表映射 / 运动控制向导轴组态",
    ("P", "pid_check.py", "profinet_map.py", "pto_check.py"):
        "PID 回路 / PROFINET 站身份与诊断归属 / PTO-PWM 脉冲输出",
    ("R", "acq_reconcile.py", "g2_motion_res_check.py"):
        "同一信号四条采集路径对账 / G2 V3.2 运动资源预算",
    ("S", "struct_check.py", "symbol_audit.py"):
        "程序结构嵌套跳转循环 / 符号表体检",
    ("T", "timer_check.py", "trace_cfg_check.py"):
        "定时器计数器资源与分辨率 / G2 Trace 组态",
}

# package_check.py 是门禁自身（十一项自检），不靠回归守。
NO_TEST_EXEMPT = {"package_check.py"}

# 哪些脚本算「有判据」：*_check.py 与版本查询。一次性脚本与 MCP 桥不在此列。
def _is_judging_tool(name: str) -> bool:
    return name.endswith("_check.py") or name == "version_check.py"


# 四个目录 × 四种后缀。`evals/` 与 `.json`/`.jsonl` 是 v5.189.0 补的：
# `evals/run_evals.py`、`evals/triggers.json`、`scripts/rules.json`、
# `scripts/claims.jsonl` 这些引用一直在页里，而旧正则一个都不认——
# 改名或删文件，页里那几行不会有人报。
# 末尾 `jsonl?` 与 `\b` 一起用：`\.json` 会匹配到 `claims.jsonl` 的前缀，
# `\b` 让 `json` 在 `jsonl` 里不成立，回溯到 `jsonl` 才成功。
PATH_REF_RE = re.compile(
    r"(?:references|scripts|tests|evals)/[A-Za-z0-9_.\-]+\.(?:md|py|jsonl?)\b")
BARE_MD_RE = re.compile(r"(?<![\w/\-])([A-Za-z0-9_\-]+\.md)")
# 末尾允许一个小写字母后缀：R8 拆成 R8a~R8f 时，六个子码仍属同一个前缀 R，
# 撞车判据（按 group(1) 归并）与「不许前导零」两条都不受影响。
CODE_RE = re.compile(r"([A-Z]{1,4})(\d{1,2})([a-z]?)$")

BOUNDARY = [
    "只读包内文件，不联网、不连设备、不读工程",
    "只查「引用能不能落地」与「账对不对得上」，不判内容对不对——内容归各页自己的"
    "回归",
    "裸 `.md` 名字只查「像不像打错」，完全不像的当外部引用（`API.md`、`LICENSE.md`）"
    "不判，所以外部引用写错名字这里查不出来",
    "CHANGELOG.md 是历史文本，不扫——里面的旧文件名是当年的真实情况，拿今天对账"
    "必然误报",
    "`evidence-ledger.md`、`static-check-prototype.md`、`headless-cli.md` 三页是台账与"
    "原型记录，提到的一次性脚本用完即删，这几页的引用不判（仍参与孤儿页检查）",
    "前缀撞车共 10 个（`C` `D` `G` `H` `K` `M` `P` `R` `S` `T`）在白名单里，只登记"
    "不改号：改号会打断 CHANGELOG 与用户手里的旧结论。逐个前缀各自判什么见 "
    "`references/doc-xref.md` 的「前缀占用表」",
    "只认脚本自己声明的 `CHECK_CODES`，不猜文档表格——猜错方向比不查更害人；"
    "声明了却不发出的码、发出了却没声明的码，DX3 都看不出来",
    "`package_check.py` 是门禁自身，不要求有回归",
    f"超过 {LONG_PAGE} 行的页必须有「## 目录」（DX7）；写了目录的页，条目要与 `## ` "
    f"章节一一对应（DX8）。只认一级章节：`###` 子节不进目录，条目文字要抄得一字不差"
    f"（只忽略反引号、星号与空白，少一个标点也算对不上）",
    "一次性脚本（`build_index.py`、`scan_projects.py`、`symbol_import.py` 等）与 "
    "MCP 桥不产出判据，不要求有回归",
    "永远成立的边界说明不算问题条，干净包能退 0",
]


# ---------------------------------------------------------------- 小工具
def _norm_stem(stem: str) -> str:
    return stem.replace("_", "-").lower()


_TOC_BULLET = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")


def _norm_head(s: str) -> str:
    """比目录项与章节标题用的归一：去反引号、星号、所有空白。

    不去标点也不去下划线——`Put/Get`、`COMPILE ret=-1` 这类名字里的符号是内容的一部分，
    抹掉之后「目录抄错一个符号」就查不出来了。
    """
    return re.sub(r"[`*\s]+", "", s)


def toc_mismatch(text: str) -> tuple[list[str], list[str]]:
    """比「## 目录」里的条目与正文的 `## ` 章节。

    返回 (章节没进目录, 目录里找不到对应章节)。没有目录的页返回两个空表。
    只认 `## ` 一级章节：`###` 子节本来就不该进目录。
    """
    lines = text.splitlines()
    start = next((k for k, l in enumerate(lines) if l.strip() == "## 目录"), None)
    if start is None:
        return [], []
    toc: list[str] = []
    for l in lines[start + 1:]:
        if l.startswith("## "):
            break
        m = _TOC_BULLET.match(l)
        if m:
            toc.append(m.group(1))
    heads = [l[3:].strip() for l in lines
             if l.startswith("## ") and l[3:].strip() != "目录"]
    toc_set = {_norm_head(x) for x in toc}
    head_set = {_norm_head(h) for h in heads}
    return ([h for h in heads if _norm_head(h) not in toc_set],
            [x for x in toc if _norm_head(x) not in head_set])


def _findings_add(store: list, code: str, where: str, text: str) -> None:
    store.append({"code": code, "where": where, "text": text,
                  "severity": SEVERITY[code]})


def _scan_targets() -> list[Path]:
    out: list[Path] = []
    for rel in SCAN_FILES:
        p = ROOT / rel
        if p.exists():
            out.append(p)
    if REF_DIR.is_dir():
        out.extend(sorted(REF_DIR.glob("*.md")))
    return out


def _read(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def _pages() -> dict[str, Path]:
    if not REF_DIR.is_dir():
        return {}
    return {p.name: p for p in sorted(REF_DIR.glob("*.md"))}


def collect_refs() -> list[dict]:
    """扫出所有引用，逐条给出判定：ok / missing / near / external。"""
    pages = _pages()
    norm_pages: dict[str, str] = {}
    for name in pages:
        norm_pages.setdefault(_norm_stem(name[:-3]), name)
    rows: list[dict] = []
    for p in _scan_targets():
        text = _read(p)
        if text is None:
            continue
        rel = p.relative_to(ROOT).as_posix()
        hist = p.name in HISTORICAL_DOCS
        seen: set[str] = set()
        for m in PATH_REF_RE.finditer(text):
            ref = m.group(0)
            if ref in seen:
                continue
            seen.add(ref)
            target = ROOT / ref
            if target.exists():
                verdict = "ok"
            else:
                verdict = "historical" if hist else "missing"
            rows.append({"from": rel, "ref": ref, "kind": "path",
                         "verdict": verdict})
        for m in BARE_MD_RE.finditer(text):
            name = m.group(1)
            if name in seen:
                continue
            seen.add(name)
            if name in pages:
                rows.append({"from": rel, "ref": name, "kind": "bare",
                             "verdict": "ok"})
                continue
            hit = norm_pages.get(_norm_stem(name[:-3]))
            if not hit:
                verdict = "external"
            elif hist:
                verdict = "historical"
            else:
                verdict = "near"
            rows.append({"from": rel, "ref": name, "kind": "bare",
                         "verdict": verdict, "near": hit or ""})
    return rows


def collect_codes() -> tuple[dict[str, list[str]], list[str]]:
    """前缀 -> 用到它的脚本列表；第二个返回值是导入失败/取不到码的脚本。"""
    own: dict[str, list[str]] = {}
    failed: list[str] = []
    if not SCRIPT_DIR.is_dir():
        return own, failed
    sys.path.insert(0, str(SCRIPT_DIR))
    for p in sorted(SCRIPT_DIR.glob("*.py")):
        try:
            mod = importlib.import_module(p.stem)
        except Exception:                                    # noqa: BLE001
            failed.append(p.name)
            continue
        codes = getattr(mod, "CHECK_CODES", None)
        if not codes or not all(isinstance(c, str) for c in codes):
            continue
        for c in codes:
            m = CODE_RE.match(c)
            if not m:
                continue
            lst = own.setdefault(m.group(1), [])
            if p.name not in lst:
                lst.append(p.name)
    return own, failed


def _test_text() -> str:
    if not TEST_DIR.is_dir():
        return ""
    return "\n".join(t for t in (_read(p) for p in sorted(TEST_DIR.glob("*.py")))
                     if t)


# ---------------------------------------------------------------- 判定
def scan() -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- DX0 结构
    missing = [n for n in ("SKILL.md", "references", "scripts", "tests")
               if not (ROOT / n).exists()]
    if missing:
        _findings_add(findings, "DX0", "包根目录",
                      "缺 " + "、".join(missing) + "——这个目录不像一个完整的包")
        return findings, blind

    # ---- DX1 / DX2 引用
    for r in collect_refs():
        if r["verdict"] == "missing":
            _findings_add(findings, "DX1", r["from"],
                          f"写的是 `{r['ref']}`，包里没有这个文件")
        elif r["verdict"] == "near":
            _findings_add(findings, "DX2", r["from"],
                          f"写的是 `{r['ref']}`，包里没有这一页，但有 "
                          f"`{r['near']}`（去掉 -/_ 之后同名）——多半是打错了")

    # ---- DX3 前缀撞车
    own, failed = collect_codes()
    for name in failed:
        blind.append(f"scripts/{name}：导入失败，判不了它用了哪个码前缀")
    for prefix, users in sorted(own.items()):
        if len(users) < 2:
            continue
        pair = tuple(sorted(users))
        if any(prefix == k[0] and pair == tuple(sorted(k[1:]))
               for k in KNOWN_PREFIX_CLASHES):
            continue
        _findings_add(findings, "DX3", "scripts/",
                      f"前缀 {prefix} 被 {' 与 '.join(sorted(users))} 同时使用——"
                      f"现场拿着 {prefix}3 去查文档会对不上号")

    # ---- DX4 孤儿页
    # v5.139.0 起「入口」是三页：SKILL.md 只留处方与铁律，两张索引表搬到了
    # routing-index / tool-index。三页合起来点名一切，判据从「SKILL.md 提没提」
    # 变成「入口三页提没提」——保证没放松，只是换了承载者。
    entry = "\n".join(_read(ROOT / rel) or "" for rel in ENTRY_DOCS)
    for name, p in _pages().items():
        if name not in entry:
            _findings_add(findings, "DX4", p.relative_to(ROOT).as_posix(),
                          f"`{name}` 在入口三页（{'、'.join(ENTRY_DOCS)}）里一次都没提到"
                          f"——用户找不到它")

    # ---- DX5 工具没有回归
    ttext = _test_text()
    if not ttext:
        blind.append("tests/：读不到任何测试文件，判不了工具有没有回归")
    else:
        for p in sorted(SCRIPT_DIR.glob("*.py")):
            if not _is_judging_tool(p.name) or p.name in NO_TEST_EXEMPT:
                continue
            if p.stem in ttext or p.name in ttext:
                continue
            _findings_add(findings, "DX5", p.relative_to(ROOT).as_posix(),
                          f"`{p.name}` 没有任何测试引用它——判据没人守")

    # ---- DX6 回归没进清单页
    # v5.138.0 之前这里读 `scripts/README.md`。明细迁到 `references/tool-catalog.md`
    # 后跟着搬——判的还是「每个回归都有一行」，只是那一行换了文件。
    catalog = _read(ROOT / "references" / "tool-catalog.md")
    if catalog is None:
        blind.append("references/tool-catalog.md：读不到，判不了测试表收没收")
    else:
        for p in sorted(TEST_DIR.glob("test_*.py")):
            if p.name not in catalog:
                _findings_add(findings, "DX6", p.relative_to(ROOT).as_posix(),
                              f"`{p.name}` 没进 references/tool-catalog.md 的测试表")

    # ---- DX7 长页没目录
    # 官方 skill 规范：「For large reference files (>300 lines), include a table of
    # contents」。1830 行的台账、506 行的系统符号表，没有目录就只能整篇翻。
    for name, p in _pages().items():
        text = _read(p) or ""
        lines = text.count("\n") + 1
        if lines <= LONG_PAGE:
            continue
        if "## 目录" in text:
            continue
        _findings_add(findings, "DX7", p.relative_to(ROOT).as_posix(),
                      f"{lines} 行没有「## 目录」——超过 {LONG_PAGE} 行的页要先能扫一眼章节")

    # ---- DX8 目录与章节对不上
    # DX7 只判「有没有那一行」。真咬到过：`evidence-ledger.md` 的目录停在三十六（5.11.0），
    # 正文已经写到四十一（5.16.0）——**读目录的人以为台账就记到 5.11.0**，
    # 而实际上后面还有五节实测结论。目录烂掉比没有目录更坏：没有目录时人会往下翻，
    # 目录错的时候人以为已经看全了。
    #
    # 只对「写了目录的页」判，不限于长页：写了就得对。短页没目录归 DX7 管不着，也不该管。
    for p in _scan_targets():
        text = _read(p) or ""
        missing, extra = toc_mismatch(text)
        if not missing and not extra:
            continue
        rel = p.relative_to(ROOT).as_posix()
        if missing:
            shown = "、".join(missing[:3]) + ("……" if len(missing) > 3 else "")
            _findings_add(findings, "DX8", rel,
                          f"目录里少了 {len(missing)} 个章节：{shown}"
                          f"（正文有这一节就要进目录，否则读的人以为到这儿就完了）")
        if extra:
            shown = "、".join(extra[:3]) + ("……" if len(extra) > 3 else "")
            _findings_add(findings, "DX8", rel,
                          f"目录里有 {len(extra)} 项在正文找不到对应的 `## ` 章节：{shown}")

    return findings, blind


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], blind: list[str]) -> str:
    out: list[str] = []
    out.append(f"自检 {len(SCAN_FILES) + len(_pages())} 个文件，"
               f"问题 {len(findings)} 条，没查出问题但有盲区 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 x["code"], x["where"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("盲区（不是通过，是判不了）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这个包的账对得上：引用都能落地、码前缀不撞车、参考页都有人引用、"
                   "有判据的工具都有回归、回归都进了工具清单页。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


def _map_text() -> str:
    L: list[str] = []
    L.append("包内交叉引用与自检覆盖")
    L.append("")
    L.append("一句话：点错了名字不会报错，只会让人按图索骥找不到东西。")
    L.append("")
    L.append("扫哪些文件：")
    L.append("  SKILL.md、scripts/README.md、references/*.md")
    L.append("  不扫 CHANGELOG.md——它是历史文本，旧文件名是当年的真实情况")
    L.append("  台账与原型三页（evidence-ledger / static-check-prototype / "
             "headless-cli）")
    L.append("  提到的一次性脚本用完即删，这几页的引用不判，但仍查孤儿页")
    L.append("")
    L.append("三类账：")
    L.append("  1 引用能不能落地   带路径的严格查；裸名字只查「像不像打错」")
    L.append("  2 码前缀会不会撞车 两个以上工具用同一个前缀，现场拿码查文档会对不上号")
    L.append("  3 自检覆盖有没有漏 孤儿页、工具没回归、回归没进清单页")
    L.append("")
    L.append("裸名字怎么判：")
    L.append("  去掉 -/_ 之后与某个参考页同名但字面不同 -> 打错了（DX2）")
    L.append("  完全不像（API.md、LICENSE.md）              -> 当外部引用，不判")
    L.append("")
    L.append("九条码（同一个文件里同一条引用只报一次；一个文件可以有多条）：")
    for c in CHECK_CODES:
        L.append(f"  {c}  {SEVERITY[c]:5s}  {_CODE_DESC[c]}")
    L.append("")
    L.append("白名单（不改，只记账）：")
    for k in sorted(KNOWN_PREFIX_CLASHES):
        L.append(f"  前缀 {k[0]}：{' / '.join(k[1:])}")
        L.append(f"      各自判的是：{KNOWN_PREFIX_CLASHES[k]}")
    L.append("  改号会打断 CHANGELOG 与用户手里的旧结论，所以只在 "
             "references/doc-xref.md 的「前缀占用表」里登记，不重编号。")
    L.append(f"  不要求回归：{'、'.join(sorted(NO_TEST_EXEMPT))}（门禁自身）")
    L.append("")
    L.append("退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("        2 没查出问题但有盲区（不是通过）/ 3 输入错")
    L.append("")
    L.append("只读：不联网、不连设备、不改任何文件。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _refs_text() -> str:
    rows = collect_refs()
    L: list[str] = []
    n_ok = sum(1 for r in rows if r["verdict"] == "ok")
    n_ext = sum(1 for r in rows if r["verdict"] == "external")
    n_hist = sum(1 for r in rows if r["verdict"] == "historical")
    n_bad = len(rows) - n_ok - n_ext - n_hist
    L.append(f"扫到引用 {len(rows)} 条：落地 {n_ok} / 外部 {n_ext} / "
             f"历史页 {n_hist} / 有问题 {n_bad}")
    L.append("")
    cur = ""
    for r in sorted(rows, key=lambda x: (x["from"], x["ref"])):
        if r["from"] != cur:
            cur = r["from"]
            L.append(f"[{cur}]")
        if r["verdict"] == "ok":
            L.append(f"  ok        {r['ref']}")
        elif r["verdict"] == "external":
            L.append(f"  外部      {r['ref']}")
        elif r["verdict"] == "historical":
            L.append(f"  历史页    {r['ref']}（台账/原型页，不判）")
        elif r["verdict"] == "near":
            L.append(f"  像打错    {r['ref']}  ->  {r['near']}")
        else:
            L.append(f"  断链      {r['ref']}")
    return "\n".join(L)


def _codes_text() -> str:
    own, failed = collect_codes()
    L: list[str] = []
    L.append(f"检查码前缀 {len(own)} 个（scripts/ 下每个声明了 CHECK_CODES 的脚本都算）")
    L.append("")
    for prefix in sorted(own):
        users = own[prefix]
        mark = ""
        if len(users) > 1:
            pair = tuple(sorted(users))
            known = any(prefix == k[0] and pair == tuple(sorted(k[1:]))
                        for k in KNOWN_PREFIX_CLASHES)
            mark = "  <- 撞车（白名单）" if known else "  <- 撞车"
        L.append(f"  {prefix:4s} {', '.join(sorted(users))}{mark}")
    if failed:
        L.append("")
        L.append("导入失败（判不了前缀）：" + "、".join(failed))
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="包内交叉引用与自检覆盖的离线核对（只读）")
    sub = ap.add_subparsers(dest="sub", required=True)
    sub.add_parser("map", help="判据、白名单与为什么排除 CHANGELOG")
    sub.add_parser("refs", help="列出扫到的全部引用与逐条判定")
    sub.add_parser("codes", help="列出检查码前缀占用表")
    p_scan = sub.add_parser("scan", help="全包扫一遍")
    p_scan.add_argument("--json", action="store_true", help="输出 JSON")
    p_scan.add_argument("--verbose", action="store_true", help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "refs":
        print(_refs_text())
        return 0
    if a.sub == "codes":
        print(_codes_text())
        return 0

    findings, blind = scan()
    if a.json:
        print(json.dumps({
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
            "refs": len(collect_refs()),
        }, ensure_ascii=False, indent=2))
    else:
        if a.verbose:
            print(_map_text())
            print()
        print(render(findings, blind))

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
