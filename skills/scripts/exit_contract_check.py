#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""exit_contract_check.py —— 全包退出码口径审计（离线只读）。

本包每个工具各自写「退出码：0/1/2/3」，但一直没人核对过它们是不是真的
按这个契约退。实测过的两处：参数打错时 argparse 默认退 2（本包 2 是「判不了」），
把目录当 csv 传时抛异常、解释器默认退 1（本包 1 是「查出问题」）。这一篇把契约
写死、把每个脚本扫一遍，并把「传目录 / 打错参数」真的跑一遍。

用法：
  python scripts/exit_contract_check.py map
  python scripts/exit_contract_check.py paths
  python scripts/exit_contract_check.py demo
  python scripts/exit_contract_check.py scan
  python scripts/exit_contract_check.py run --sample 12
  python scripts/exit_contract_check.py check 审计表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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
import ast
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------- 常量

HERE = Path(__file__).resolve().parent

# 契约本身：码 -> 含义。顺序即打印顺序。
CODES = (
    (0, "查了或做完了，没发现问题"),
    (1, "查出问题（ERROR 或 WARN）"),
    (2, "没查出问题但判不了（盲区），不是通过"),
    (3, "输入错（参数写法、路径形态、文件读不了、表头缺列、缺依赖）"),
    (4, "工具自身出错（未捕获异常），不是你的数据有问题"),
)

# 两个族按「2 有没有判不了的意思」分：判定类的 2 只能是判不了，工具类不用 2 表示判不了
FAMILY_CHECK = "判定类"
FAMILY_TOOL = "工具类"
FAMILIES = (FAMILY_CHECK, FAMILY_TOOL)

CHECK_CODES = tuple(f"EC{i}" for i in range(9))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
# EC3 是文档债（脚本头里没写退出码说明），行为可能完全正确，单列 INFO 不挡门禁
SEVERITY["EC3"] = "INFO"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件（只读源码 + 起子进程）",
    "只判「退出码有没有说实话」：不判工具算得对不对，结论对不对归各工具自己的参考页",
    "不判 main() 内部的 return 2 是不是真的「判不了」：EC2 只看文档里 2 那一槽的措辞",
    "没有 ArgumentParser 的辅助模块（lint / online_diag / smart200ctl / quiet_engine）不对外承诺退出码，跳过",
    "动态抽测单个脚本 60 秒超时，超时记一条 EC4/EC5，不重试",
]

_CODE_DESC = {
    "EC0": "认不出或填错（工具名空、类型不在两类里、退出码不是整数）",
    "EC1": "尾部没有兜底（崩了会冒充「查出问题」）",
    "EC2": "判定类的 2 写成了输入错（2 只表示判不了）",
    "EC3": "没有退出码说明（脚本头里找不到「退出码」）",
    "EC4": "参数打错不是 3",
    "EC5": "传目录退 1 或喷 Traceback",
    "EC6": "结论写「合规」但这一行有原因",
    "EC7": "2 的普查表与 scripts/ 对不上（漏登记、多登记，或它已经有 check 了）",
    "EC8": "头里声明的退出码与代码里 return 的对不上（声明「从不用 2」却 return 2，"
           "或 return 了没声明的码）",
}

# 兜底标记：与 scripts/*.py 尾部逐字对应，改一处就得改这里
GUARD_MAIN = "_rc = main()"
GUARD_SYSEXIT = "except SystemExit as _exc"
GUARD_EXC = "except Exception as _exc"

# 「2 是判不了」的判据词
BLIND_WORDS = ("判不了", "盲区", "待确认", "不确定", "没做比对", "只做")

CSV_HEADER = "工具,类型,尾部兜底,参数错退出码,传目录退出码,结论,备注"

_DEMO = """bit_count_check.py,判定类,有,3,3,合规,标准写法
pwm_check.py,判定类,有,3,3,合规,标准写法
resp_check.py,判定类,有,3,3,合规,标准写法
alarm_check.py,判定类,有,2,3,有问题,EC4 参数打错还是 2
pid_check.py,判定类,有,3,1,有问题,EC5 传目录退 1，被当成查出问题
epos_check.py,判定类,有,3,2,有问题,EC2 判定类不该把 2 用在输入上
v2_unpack.py,工具类,有,3,3,合规,工具类 2 可以用作输入错
build_index.py,工具类,有,3,3,合规,工具类标准写法
quiet_engine.py,工具类,无,3,,不确定,判不了：没有 argparse，也不退码
,判定类,有,3,3,有问题,EC0 工具名空着
trace_analyze.py,判定类,无,3,3,合规,EC6 有原因却写合规
symbol_import.py,判定类,有,3,3,合规,标准写法
unknown_tool.py,第三类,有,3,3,有问题,EC0 类型不在两类里
trace_cfg_check.py,判定类,有,四,3,有问题,EC0 退出码不是整数
"""

# ---------------------------------------------------------------- 契约与路径


def _map_text() -> str:
    # 个数现算：写死过一次（119），脚本加到 123 之后就没人再对过
    n = len(list(HERE.glob("*.py")))
    out = [f"退出码契约（本目录 {n} 个脚本共用）", ""]
    out.append(f"  {'码':<4}{'含义':<48}")
    for code, desc in CODES:
        out.append(f"  {code:<4}{desc:<48}")
    out.append("")
    out.append("两个族，2 的含义分开：")
    out.append(f"  {FAMILY_CHECK}（有 check，或普查表说 2 是判不了）：2 只能是「判不了」")
    out.append(f"  {FAMILY_TOOL}（其余）：不产出「判不了」，2 可以拿来当输入错")
    out.append("")
    out.append("  族不看「有没有 check」：doc_xref_check / version_check / project_diff /")
    out.append("  sys_symbols 都没有 check，但 2 是判不了——按 check 分会把它们算成工具类，")
    out.append("  于是「工具类不产出判不了」这句话对它们是假的。")
    out.append("")
    out.append("  同一个工具里 2 只能有一个意思：输入错一律 3，判不了才留 2。")
    out.append("")
    out.append("  头里声明的码要与代码里 return 的对得上（EC8）：")
    out.append("    声明「本工具从不用 2」却 return 2，或 return 了头里没声明的码。")
    out.append("    只判「代码多出声明」——`return 1 if x else 0` 是表达式，抓不到。")
    out.append("")
    out.append("为什么 4 不并进 1 或 2：")
    out.append("  并进 1 → 崩溃被当成「查出问题」，CI 会误报；")
    out.append("  并进 2 → 「判不了」是个正经结论，崩溃不是结论。")
    out.append("  4 只表示「工具自己坏了」，与你的数据无关。")
    out.append("")
    out.append("为什么参数错必须是 3：argparse 的用法错默认退 2，")
    out.append("  而 2 在本包是「判不了」——不重映射就等于「你打错参数」被报成「判不了」。")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _paths_text() -> str:
    out = ["口径断在哪一层（三层，先看断在哪）", ""]
    out.append("  ① 参数层：flag 打错、必填项没给、类型不对")
    out.append("     → argparse 自己就退了，退出码必须是 3")
    out.append("  ② 读文件层：路径不存在、给的是目录、编码不对、表头缺列")
    out.append("     → 必须在读之前或读的时候判出来，退出码 3，不许喷 Traceback")
    out.append("  ③ 处理层：读到了、格式也对，判出来的结论")
    out.append("     → 0 干净 / 1 有问题 / 2 判不了，这三档由工具自己决定")
    out.append("")
    out.append("  ①② 归 3 是兜底做的，③ 归工具自己。")
    out.append("  兜底只接住「没人接的异常」：输入类异常（OSError/UnicodeError/")
    out.append("  KeyError/IndexError/csv.Error）算 3，其余算 4。")
    out.append("")
    out.append("  注意 4 不等于「输入错」：如果你的参数没问题还退 4，")
    out.append("  那是工具的 bug，把 Traceback 反馈出去。")
    return "\n".join(out)


def _demo_text() -> str:
    return CSV_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- 静态扫描


# 没有 check 子命令的脚本，退出码 2 到底什么意思。逐个看过代码与说明才填的，
# 不是猜的：写「判不了」的，2 是「看了但看不出来」；写「输入错」的，2 是你给的东西不对；
# 写「不用」的，代码里根本没有 2 这个出口。
#
# **这张表不许写行数**：注释里曾经写「22 个」而实际 24 条（`claims` 与 `gen_deliverables`
# 后来补进来的），对不上一直没人发现。个数由 `test_exit_contract_check.py` 现算，
# 表里只留条目。v5.168.0 `symbol_audit` 与 `xref_audit` 加了 `check`，两条随之删掉。
TWO_CENSUS = {
    "build_index": "输入错",
    "check_smart_mcp": "不用",
    "claims": "不用",
    "gen_deliverables": "不用",
    "deploy_awl": "输入错",
    "doc_xref_check": "判不了",
    "io_table": "输入错",
    "lint": "输入错",
    "online_diag": "不用",
    "package_check": "不用",
    "plc_read": "输入错",
    "project_diff": "判不了",
    "project_inventory": "输入错",
    "quiet_engine": "不用",
    "scan_projects": "输入错",
    "smart_mcp_cli": "不用",
    "sweep_projects": "输入错",
    "sys_symbols": "判不了",
    "trace_analyze": "输入错",
    "v2_unpack": "输入错",
    "v3_unpack": "不用",
    "version_check": "判不了",
}


def subcommands(path: Path) -> set[str]:
    """静态找出一个脚本注册了哪些子命令。

    不能只搜 `add_parser("check"` 这个字面量：`modbus_map.py` 是
    `for name, help_text in (("map", …), ("check", …)):` 循环注册的，
    字面量一个都搜不到，于是它被当成「没有 check 的工具」漏掉了整版。
    这里解析 AST：常量参数直接收，变量参数去同文件的 for 元组里找。
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    loops: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        if not isinstance(node.target, (ast.Tuple, ast.List)) or not node.target.elts:
            continue
        var = node.target.elts[0]
        if not isinstance(var, ast.Name) or not isinstance(node.iter, (ast.Tuple, ast.List)):
            continue
        vals: set[str] = set()
        for el in node.iter.elts:
            if isinstance(el, (ast.Tuple, ast.List)) and el.elts:
                first = el.elts[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    vals.add(first.value)
        if vals:
            loops[var.id] = vals
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_parser" or not node.args:
            continue
        a = node.args[0]
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            names.add(a.value)
        elif isinstance(a, ast.Name):
            names |= loops.get(a.id, set())
    return names


def _family(path: Path, src: str) -> str:
    """族不看「有没有 check」，看「2 有没有判不了的意思」。

    `doc_xref_check` / `version_check` / `project_diff` / `sys_symbols` 都没有
    check 子命令，但它们的 2 是「判不了」——按有没有 check 分会把它们算成工具类，
    于是文档里「工具类不产出判不了」这句话对四个脚本是假的。
    """
    if "check" in subcommands(path):
        return FAMILY_CHECK
    return FAMILY_CHECK if TWO_CENSUS.get(path.stem) == "判不了" else FAMILY_TOOL


def _exit_doc(src: str) -> str | None:
    """取退出码说明：行内式「退出码：…」或块式「退出码」单独一行。"""
    m = re.search(r"^退出码[：:](.*)$", src, re.M)
    if m:
        return m.group(1)
    i = src.find("\n退出码")
    if i < 0:
        return None
    blk = src[i: i + 400]
    return " ".join(line.strip() for line in blk.splitlines()[:6])


def _exit_block(src: str) -> str | None:
    """整段退出码说明。多行声明要连起来看——`_exit_doc` 只取 `^退出码：` 那一行，
    `smart200ctl` 的「3 输入错；4 工具自身出错」在下一行，只看一行会漏掉两个码。"""
    m = re.search(r"^退出码[：:]", src, re.M)
    if not m:
        return None
    out: list[str] = []
    for line in src[m.start(): m.start() + 600].splitlines():
        if not line.strip():
            break
        out.append(line.strip())
        if line.rstrip().endswith('"""'):
            break
    return " ".join(out).split('"""')[0]


def _slot2(doc: str) -> str:
    m = re.search(r"(?<![\d.])2\s*([^；;/|]*)", doc)
    return m.group(1).strip() if m else ""


# 「声明不用 2」的几种写法。注意要 2 紧跟其后：「V2 其实根本不用开软件」
# 里那个 2 是在说软件版本，不是在说退出码，不能算声明
NEG2_RE = re.compile(r"(?:从|都|一律|根本)?不(?:会)?(?:用|使用|返回|出现)\s*2\b"
                     r"|没有\s*2\b|无\s*2\b")
CODE_DIGIT_RE = re.compile(r"(?<![\d.])([0-4])(?![\d.])")


def _declared_codes(src: str) -> tuple[set[str], bool] | None:
    """头部「退出码」段里声明的码集合，以及有没有「不用 2」这种否定式声明。

    先把否定式声明整段抹掉再抽数字，否则「本工具从不用 2」里的 2 会被当成
    「声明了 2」——那样就永远查不出「声明不用 2 却 return 2」。
    """
    doc = _exit_block(src)
    if doc is None:
        return None
    neg = bool(NEG2_RE.search(doc))
    return set(CODE_DIGIT_RE.findall(NEG2_RE.sub(" ", doc))), neg


def _returned_codes(src: str) -> set[str]:
    """代码里真的会退的码：`return N` 与 `sys.exit(N)` 的字面量。

    `return 1 if 有ERROR else 0` 这种表达式抓不到（那是 ast.IfExp 不是 Constant），
    所以 EC8 只判「代码多出声明」，不判「声明多出代码」——反过来判会满屏假阳性。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return set()
    out: set[str] = set()

    def _int(node: ast.expr) -> int | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, int) \
                and not isinstance(node.value, bool) and 0 <= node.value <= 4:
            return node.value
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and node.value is not None:
            v = _int(node.value)
            if v is not None:
                out.add(str(v))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "exit" and node.args):
            v = _int(node.args[0])
            if v is not None:
                out.add(str(v))
    return out


def _ec8(src: str) -> list[tuple[str, str]]:
    """头里说的码，与代码里 return 的码，对不上就报。

    两个方向都栽过：`lint` / `plc_read` / `smart200ctl` 头里写着「本工具从不用 2」，
    代码里却有 return 2；`v3_unpack` 头里只写 0/3，代码里却有 return 2。
    这两种都是「文档声称的比代码做的多」的反面——**代码做的比文档说的多**，
    调用方按头里的说明写分支，就漏了一个出口。
    """
    decl = _declared_codes(src)
    if decl is None:
        return []
    said, neg = decl
    real = _returned_codes(src)
    out: list[tuple[str, str]] = []
    if neg and "2" in real:
        out.append(("EC8", "头里写「本工具从不用 2」，代码里却有 return 2"))
        real = real - {"2"}
    extra = sorted(real - said)
    if extra:
        out.append(("EC8", f"代码里 return 了头里没声明的码 {'、'.join(extra)}"
                           f"（头里写的是 {'/'.join(sorted(said)) or '空'}）"))
    return out


def scan_script(path: Path) -> tuple[str, list[tuple[str, str]]]:
    """返回 (族, [(码, 说明)])。"""
    try:
        src = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return FAMILY_TOOL, [("EC0", f"读不了：{type(exc).__name__}: {exc}")]

    kind = _family(path, src)
    out: list[tuple[str, str]] = []

    # 没有 argparse 的是辅助模块（lint/online_diag/quiet_engine 之类），
    # 它们不对外承诺退出码，不按契约审
    if "ArgumentParser(" not in src:
        return kind, out

    if GUARD_MAIN not in src:
        out.append(("EC1", "尾部没有兜底：崩了会退 1（= 查出问题）"))
    elif GUARD_SYSEXIT not in src or GUARD_EXC not in src:
        out.append(("EC1", "兜底不完整：SystemExit 与 Exception 两条都要接"))

    doc = _exit_doc(src)
    if doc is None:
        out.append(("EC3", "脚本头里找不到「退出码」说明"))
    else:
        if kind == FAMILY_CHECK:
            slot = _slot2(doc)
            if slot and not any(w in slot for w in BLIND_WORDS):
                out.append(("EC2", f"判定类的 2 写成了「{slot}」，2 只表示判不了"))
        out.extend(_ec8(src))

    return kind, out


def scan_dir(root: Path) -> tuple[dict, list[dict]]:
    stats = {"files": 0, "check": 0, "tool": 0, "findings": 0}
    rows: list[dict] = []
    for p in sorted(root.glob("*.py")):
        stats["files"] += 1
        kind, found = scan_script(p)
        if kind == FAMILY_CHECK:
            stats["check"] += 1
        else:
            stats["tool"] += 1
        stats["findings"] += len(found)
        rows.append({"script": p.name, "family": kind, "findings": found})

    # 普查表要与 scripts/ 对得上：漏登记的脚本没人定夺过它的 2
    no_check = {q.stem for q in sorted(root.glob("*.py"))
                if "check" not in subcommands(q)}
    for stem in sorted(no_check - set(TWO_CENSUS)):
        stats["findings"] += 1
        rows.append({"script": f"{stem}.py", "family": FAMILY_TOOL,
                     "findings": [("EC7", "没有 check 子命令，但没进 2 的普查表")]})
    for stem in sorted(set(TWO_CENSUS) - no_check):
        stats["findings"] += 1
        rows.append({"script": f"{stem}.py", "family": FAMILY_TOOL,
                     "findings": [("EC7", "普查表里有它，但 scripts/ 下没有它"
                                          "（或它已经有 check 了，该从表里删掉）")]})
    return stats, rows


# ---------------------------------------------------------------- 动态抽测


def _probe(script: Path, kind: str, src: str, bad_dir: Path, timeout: int) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    py = sys.executable

    if "ArgumentParser(" in src:
        try:
            r = subprocess.run(
                [py, str(script), "--nope"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
            if r.returncode != 3:
                out.append(("EC4", f"参数打错退 {r.returncode}，应当是 3"))
        except subprocess.TimeoutExpired:
            out.append(("EC4", f"参数打错这一跑超时（{timeout}s）"))

    if kind == FAMILY_CHECK:
        try:
            r = subprocess.run(
                [py, str(script), "check", str(bad_dir)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
            if r.returncode == 1:
                out.append(("EC5", "传目录退 1：崩溃被当成「查出问题」"))
            elif "Traceback" in (r.stderr or ""):
                out.append(("EC5", f"传目录退 {r.returncode} 但喷了 Traceback"))
            elif r.returncode == 2:
                out.append(("EC2", "传目录退 2：判定类把 2 用在输入上"))
            elif r.returncode not in (0, 3):
                out.append(("EC5", f"传目录退 {r.returncode}，应当是 3"))
        except subprocess.TimeoutExpired:
            out.append(("EC5", f"传目录这一跑超时（{timeout}s）"))
    return out


def run_dir(root: Path, sample: int | None, timeout: int) -> tuple[dict, list[dict]]:
    scripts = sorted(root.glob("*.py"))
    if sample is not None and sample < len(scripts):
        scripts = scripts[:sample]
    stats = {"ran": 0, "total": len(list(root.glob("*.py"))), "findings": 0}
    rows: list[dict] = []
    with tempfile.TemporaryDirectory() as td:
        bad_dir = Path(td) / "x.csv"
        bad_dir.mkdir()
        for p in scripts:
            try:
                src = p.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            kind = _family(p, src)
            found = _probe(p, kind, src, bad_dir, timeout)
            stats["ran"] += 1
            stats["findings"] += len(found)
            rows.append({"script": p.name, "family": kind, "findings": found})
    return stats, rows


# ---------------------------------------------------------------- 表核对


def _int_or_none(text: str) -> int | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _judge(row: dict[str, str], idx: int) -> list[tuple[str, str]]:
    name = (row.get("工具") or "").strip()
    fam = (row.get("类型") or "").strip()
    guard = (row.get("尾部兜底") or "").strip()
    arg = _int_or_none(row.get("参数错退出码", ""))
    dirt = _int_or_none(row.get("传目录退出码", ""))
    verdict = (row.get("结论") or "").strip()
    out: list[tuple[str, str]] = []

    if not name:
        out.append(("EC0", f"第 {idx} 行：工具名空着"))
    if fam not in FAMILIES:
        out.append(("EC0", f"第 {idx} 行（{name}）：类型填的是「{fam or '空'}」，只有 {'/'.join(FAMILIES)}"))
    if guard not in ("有", "无"):
        out.append(("EC0", f"第 {idx} 行（{name}）：尾部兜底填的是「{guard or '空'}」，只有 有/无"))
    if (row.get("参数错退出码") or "").strip() and arg is None:
        out.append(("EC0", f"第 {idx} 行（{name}）：参数错退出码「{row.get('参数错退出码')}」不是一个整数"))
    if (row.get("传目录退出码") or "").strip() and dirt is None:
        out.append(("EC0", f"第 {idx} 行（{name}）：传目录退出码「{row.get('传目录退出码')}」不是一个整数"))
    if out:
        return out

    if guard == "无":
        out.append(("EC1", f"第 {idx} 行（{name}）：尾部没有兜底，崩了会退 1"))
    if arg != 3:
        out.append(("EC4", f"第 {idx} 行（{name}）：参数打错退 {arg}，应当是 3"))
    if dirt is not None:
        if dirt == 1:
            out.append(("EC5", f"第 {idx} 行（{name}）：传目录退 1，崩溃被当成「查出问题」"))
        elif dirt == 2 and fam == FAMILY_CHECK:
            out.append(("EC2", f"第 {idx} 行（{name}）：判定类传目录退 2，2 只表示判不了"))
        elif dirt not in (2, 3):
            out.append(("EC5", f"第 {idx} 行（{name}）：传目录退 {dirt}，应当是 3"))
    elif fam == FAMILY_CHECK:
        out.append(("EC0", f"第 {idx} 行（{name}）：判定类必须填传目录退出码"))

    # 整行认不出（EC0）时不追 EC6：那是这行本身无效，不是结论写错了
    if verdict == "合规" and out and not any(c == "EC0" for c, _ in out):
        out.append(("EC6", f"第 {idx} 行（{name}）：结论写「合规」但这一行有原因"))
    return out


def check_csv(path: Path) -> tuple[dict, list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return {"rows": 0}, [], ["这个文件既不是 UTF-8 也不是 GBK，读不出来"]
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return {"rows": 0}, [], ["表里一行有效数据都没有（至少要有「工具」和「类型」两列）"]
    stats = {"rows": len(rows), "check": 0, "tool": 0}
    for i, row in enumerate(rows, start=1):
        fam = (row.get("类型") or "").strip()
        if fam == FAMILY_CHECK:
            stats["check"] += 1
        elif fam == FAMILY_TOOL:
            stats["tool"] += 1
        for code, msg in _judge(row, i):
            findings.append({"code": code, "severity": SEVERITY[code], "msg": msg})
        if (row.get("结论") or "").strip() == "不确定":
            blind.append(f"第 {i} 行：结论写的是不确定，这条没判")
    return stats, findings, blind


# ---------------------------------------------------------------- 渲染


def _hard(rows: list[dict] | list[dict]) -> int:
    """只有 ERROR / WARN 挡门禁；INFO 是文档债，照报但不影响退出码。"""
    n = 0
    for r in rows:
        for item in r["findings"]:
            code = item[0] if isinstance(item, tuple) else item["code"]
            if SEVERITY[code] != "INFO":
                n += 1
    return n


def _render(findings: list[dict], blind: list[str], head: str) -> str:
    hard = [f for f in findings if SEVERITY[f["code"]] != "INFO"]
    soft = [f for f in findings if SEVERITY[f["code"]] == "INFO"]
    out = [head]
    if hard:
        out.append("")
        out.append("问题：")
        for f in sorted(hard, key=lambda x: SEVERITY_ORDER[SEVERITY[x["code"]]]):
            out.append(f"  [{SEVERITY[f['code']]}] {f['code']} {f['msg']}")
    if soft:
        out.append("")
        out.append("文档债（INFO，不影响退出码）：")
        for f in soft:
            out.append(f"  [INFO] {f['code']} {f['msg']}")
    if blind:
        out.append("")
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
    if not findings and not blind:
        out.append("")
        out.append("没发现问题。")
    elif not hard and not blind:
        out.append("")
        out.append("没有 ERROR / WARN，口径是对的。")
    return "\n".join(out)


def _tally(findings: list[dict]) -> tuple[int, int]:
    hard = sum(1 for f in findings if SEVERITY[f["code"]] != "INFO")
    return hard, len(findings) - hard


def _scan_text(stats: dict, rows: list[dict]) -> str:
    findings = []
    for r in rows:
        for code, msg in r["findings"]:
            findings.append({"code": code, "severity": SEVERITY[code],
                                 "msg": f"{r['script']}：{msg}"})
    hard, soft = _tally(findings)
    head = (
        f"扫 {stats['files']} 个脚本（判定类 {stats['check']} / 工具类 {stats['tool']}），"
        f"问题 {hard} 条"
    )
    if soft:
        head += f"，文档债 {soft} 条"
    return _render(findings, [], head)


def _run_text(stats: dict, rows: list[dict], sample: int | None) -> str:
    findings = []
    for r in rows:
        for code, msg in r["findings"]:
            findings.append({"code": code, "severity": SEVERITY[code],
                                 "msg": f"{r['script']}：{msg}"})
    hard, soft = _tally(findings)
    tail = f"，抽样 {stats['ran']} 个" if sample is not None and stats["ran"] < stats["total"] else ""
    head = f"实跑 {stats['ran']} 个脚本{tail}，问题 {hard} 条"
    if soft:
        head += f"，文档债 {soft} 条"
    return _render(findings, [], head)


def _check_text(stats: dict, findings: list[dict], blind: list[str]) -> str:
    hard, soft = _tally(findings)
    head = (
        f"核对 {stats['rows']} 行（判定类 {stats['check']} 行 / 工具类 {stats['tool']} 行），"
        f"问题 {hard} 条"
    )
    if soft:
        head += f"，文档债 {soft} 条"
    if blind:
        head += f"，没查出问题但判不了 {len(blind)} 条"
    return _render(findings, blind, head)


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="全包退出码口径审计（离线只读）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="印退出码契约与两个族")
    sub.add_parser("paths", help="印口径断在哪一层")
    sub.add_parser("demo", help="输出样本审计表 CSV")

    p_scan = sub.add_parser("scan", help="静态扫 scripts/*.py 的兜底与说明")
    p_scan.add_argument("--dir", default=str(HERE), help="脚本目录，默认本工具所在目录")
    p_scan.add_argument("--json", action="store_true")

    p_run = sub.add_parser("run", help="实跑：参数打错、传目录")
    p_run.add_argument("--dir", default=str(HERE), help="脚本目录，默认本工具所在目录")
    p_run.add_argument("--sample", type=int, default=None, help="只跑前 N 个（抽样时不算查全）")
    p_run.add_argument("--timeout", type=int, default=60, help="单个脚本超时秒数，默认 60")
    p_run.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check", help="核对一张手工填的审计表")
    p_chk.add_argument("csv", help="审计表 CSV（工具、类型、尾部兜底、退出码）")
    p_chk.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "map":
        print(_map_text())
        return 0
    if a.cmd == "paths":
        print(_paths_text())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(_demo_text())
        return 0

    if a.cmd == "scan":
        root = Path(a.dir)
        if not root.is_dir():
            print(f"不是目录：{root}", file=sys.stderr)
            return 3
        stats, rows = scan_dir(root)
        if a.json:
            print(json.dumps({"stats": stats, "rows": rows, "boundary": BOUNDARY}, ensure_ascii=False, indent=2))
        else:
            print(_scan_text(stats, rows))
        return 1 if _hard(rows) else 0

    if a.cmd == "run":
        root = Path(a.dir)
        if not root.is_dir():
            print(f"不是目录：{root}", file=sys.stderr)
            return 3
        stats, rows = run_dir(root, a.sample, a.timeout)
        if a.json:
            print(json.dumps({"stats": stats, "rows": rows, "boundary": BOUNDARY}, ensure_ascii=False, indent=2))
        else:
            print(_run_text(stats, rows, a.sample))
        if _hard(rows):
            return 1
        if a.sample is not None and stats["ran"] < stats["total"]:
            return 2
        return 0

    path = Path(a.csv)
    if not path.is_file():
        print(f"不是文件：{path}（这个子命令要的是 .csv，不是目录）", file=sys.stderr)
        return 3
    stats, findings, blind = check_csv(path)
    if a.json:
        print(json.dumps(
            {"stats": stats, "findings": findings, "blind": blind, "boundary": BOUNDARY},
            ensure_ascii=False, indent=2))
    else:
        print(_check_text(stats, findings, blind))
    if _hard([{"findings": findings}]):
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
