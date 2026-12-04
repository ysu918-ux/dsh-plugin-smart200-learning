#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""help_check.py —— 参数的帮助文本齐不齐（离线只读，静态扫 AST）。

`--help` 是用户唯一能看的东西：他不知道你的 CSV 有几列、`--v-size` 填字节还是
KB、`--fw` 能填哪几代。这一层天然测不到——回归里每个用例都走对的形态，参数写错
是「用户的事」，而用户只能看 `--help`。实测本包大多数参数有 help，但每一版新加
的参数都可能是光着的：`vspace_check.py check --help` 曾经只印出 `--v-size V_SIZE`
一行字，用户只能靠猜。

比「参数没写说明」更靠前一步的是「子命令根本没印出来」（HP4）：工具为了兼容老用法，
常有一个「第一个词不是子命令就补一个默认子命令」的分支，而 `--help` 正好「不是
子命令」，于是被补成 `check --help`——顶层 `{map,codes,check}` 一次都看不见。
`symbol_audit` / `xref_audit` / `online_diag` 三个都栽在这上面（v5.186.0 修）。

用法：
  python scripts/help_check.py map
  python scripts/help_check.py paths
  python scripts/help_check.py demo
  python scripts/help_check.py scan [--dir scripts] [--json]
  python scripts/help_check.py check 台账.csv [--json]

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
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

HERE = Path(__file__).resolve().parent

CHECK_CODES = tuple(f"HP{i}" for i in range(5))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只判 help 有没有、够不够长、看不看得见：说得对不对（「--v-size 填字节」是不是真的）归各工具自己的回归",
    "参数该不该存在不判；用 *args 与关键字展开写的 add_argument，AST 认不出、整条跳过、不报缺陷",
    "中文的字符数：「固件」2 个字符会被判 HP3——阈值是字符数，不是信息量",
    "HP4 只认「补默认子命令」这一种吞法：用 metavar 遮住、把子命令藏进自定义 parser_class，静态看不出来",
]

_CODE_DESC = {
    "HP0": "认不出或填错（脚本读不了、语法错、台账缺列、形态不在两类里）",
    "HP1": "位置参数没有 help（用户看不出该传什么格式）",
    "HP2": "选项没有 help（用户看不出取值范围）",
    "HP3": "help 太短，等于没说（少于 4 个字符）",
    "HP4": "顶层 --help 看不见子命令（被「补默认子命令」的分支吞了）",
}

# 全包统一语义，不必逐个写 help：--json 就是「输出 JSON」，-h 是 argparse 自带，
# --version 走 action="version" 由 argparse 自己印版本号
EXEMPT = ("--json", "-h", "--help")
MIN_HELP = 4

CSV_HEADER = "工具,参数,形态,说明,结论,备注"

_DEMO = """pwm_check.py,--period,选项,周期，如 1000us / 2ms,对得上,
pwm_check.py,csv,位置,CSV 文件路径,对得上,
clock_check.py,--json,选项,,对得上,豁免：全包统一语义
vspace_check.py,--v-size,选项,V 区总字节数，可写 12288 或 12K,对得上,原先是 HP2，v5.121.0 补齐了
foo.py,--x,第三类,随便,对不上,HP0 形态只有「位置/选项」两种
nope.py,--x,选项,有说明,对不上,HP0 scripts/ 下没有这个工具
"""


class _InputError(Exception):
    """表头缺列、一行数据都没有、编码读不出来——都是「你给的文件不对」，退 3。

    这三种以前是当「判不了」退 2 的，可它们不是「我没依据」，是「你给错了文件」。
    更要紧的是：`stats` 少一个键时 `_check_text` 会抛 KeyError，而 KeyError 在
    输入类白名单里，于是崩出来的退出码正好是 3——看退出码全对，看文案全是胡话。
    """


# ---------------------------------------------------------------- 参数识别


def _help_text(node: ast.Call) -> str:
    """取 help 的文本。f-string 也算——`help=f"默认 {X}"` 是有内容的。

    第一版只认 `ast.Constant`，于是把 8 处 f-string help 全报成「没有」——
    照那份清单去补，会把写好的文案覆盖掉。判据的假阳性比漏报更贵：
    漏报只是少管一处，误报会让人去改本来就对的东西。
    """
    kw = next((k.value for k in node.keywords if k.arg == "help"), None)
    if kw is None:
        return ""
    if isinstance(kw, ast.Constant) and isinstance(kw.value, str):
        return kw.value
    if isinstance(kw, ast.JoinedStr):
        # 纯字面量的 f-string 能算出长度；含占位符的视为「有内容」
        lits = [v.value for v in kw.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)]
        has_slot = any(isinstance(v, ast.FormattedValue) for v in kw.values)
        return "".join(lits) if not has_slot else "".join(lits) + "X" * MIN_HELP
    return ""


def _is_version_action(node: ast.Call) -> bool:
    """`add_argument("--version", action="version", ...)` 是 argparse 标准用法。"""
    kw = next((k.value for k in node.keywords if k.arg == "action"), None)
    return isinstance(kw, ast.Constant) and kw.value == "version"


def _arg_names(node: ast.Call) -> list[str]:
    return [a.value for a in node.args
            if isinstance(a, ast.Constant) and isinstance(a.value, str)]


def _is_exempt(node: ast.Call, flag: str) -> bool:
    return flag in EXEMPT or _is_version_action(node)


def _exempt_flags(path: Path) -> set[str]:
    """这个脚本里哪些参数是全包豁免的。

    台账里登记一个豁免参数不该报「这个参数不存在」——它存在，只是不用写 help。
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            names = _arg_names(node)
            if names and _is_exempt(node, names[0]):
                out.update(names)
    return out


# ---------------------------------------------------------------- 文本


def _map_text() -> str:
    out = ["参数的帮助文本：谁能看见、缺了会怎样", ""]
    out.append("两类参数，都要写 help")
    out.append("  ① 位置参数（`file` / `csv` / `project`）")
    out.append("     → 用户不知道要传 CSV 还是工程目录、表头有几列")
    out.append("  ② 选项（`--v-size` / `--fw` / `--cpu`）")
    out.append("     → 用户不知道单位（字节还是 KB）、取值范围（哪几代固件）")
    out.append("")
    out.append("三条豁免（不写也不算错）")
    out.append("  · `--json`：全包统一语义，就是「输出 JSON」")
    out.append("  · `-h` / `--help`：argparse 自带")
    out.append('  · `--version`：走 `action="version"`，argparse 自己印版本号')
    out.append("")
    out.append("为什么要管这一层")
    out.append("  · 参数的形态错误天然测不到：正常用例全走对的形态，能瞒很久")
    out.append("  · 名字与形态不一致时（flag 叫 `--csv`、参数却是目录），")
    out.append("    `--help` 是唯一能拦住用户的地方")
    out.append("")
    out.append("五条码 HP0–HP4：HP0 认不出、HP1 位置参数没 help、")
    out.append("  HP2 选项没 help、HP3 help 太短（少于 4 个字符）、")
    out.append("  HP4 顶层 --help 看不见子命令（被「补默认子命令」的分支吞了）")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _paths_text() -> str:
    out = ["用户是怎么被坑的", ""]
    out.append("  ① 用户跑 `tool.py check --help`，只看到 `csv` 一个词")
    out.append("     → 他猜是「随便一个 csv」，于是把点表当轨迹表传进去")
    out.append("  ② 工具报「表头缺列」，用户以为工具坏了")
    out.append("     → 其实是他在猜格式，而格式从来没写给他看")
    out.append("  ③ 这一层没有测试能抓到：回归里每个用例都用对的格式")
    out.append("     → 只有 `--help` 与文档能救")
    out.append("")
    out.append("  修法两条：给参数补 help；再让本工具守着，防止新参数又光着。")
    return "\n".join(out)


def _demo_text() -> str:
    return CSV_HEADER + "\n" + _DEMO


# ---------------------------------------------------------------- 静态扫描


# 顶层 --help 被「补默认子命令」吞掉（HP4）。
# 形状：`if not raw or raw[0] not in (子命令...): raw = ["check"] + raw`——
# 这一支把 `--help` 也算成「第一个词不是子命令」，于是补成 `check --help`，
# 顶层 `{map,codes,check}` 一次都印不出来。子命令在文档里写着、在 `--help` 里
# 摸不到，用户只能靠读文档知道 `map` 存在。
# 实测三个：`symbol_audit` / `xref_audit` / `online_diag`（v5.186.0 修）。
_HELP_FLAGS = ("-h", "--help")


def _subparser_guard(tree: ast.AST) -> ast.If | None:
    """找「第一个词不是子命令就补一个默认子命令」的那个 if。"""
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        for stmt in node.body:
            if not isinstance(stmt, ast.Assign):
                continue
            v = stmt.value
            if not (isinstance(v, ast.BinOp) and isinstance(v.op, ast.Add)
                    and isinstance(v.left, ast.List) and isinstance(v.right, ast.Name)):
                continue
            if any(isinstance(e, ast.Constant) and isinstance(e.value, str)
                   for e in v.left.elts):
                return node
    return None


def _lets_help_through(test: ast.expr) -> bool:
    """这个 guard 有没有把 `-h` / `--help` 放过去。

    判不准时一律算「放行了」：`startswith("-")` 这类写法认不出具体是哪几个
    flag，但显然是在按「是不是选项」分流。假阳性会让人去改本来就对的代码，
    比漏报贵得多。
    """
    for n in ast.walk(test):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) \
                and n.value in _HELP_FLAGS:
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr == "startswith":
            return True
    return False


def _hp4(path: Path, tree: ast.AST) -> list[dict]:
    """有子命令、又有补默认子命令的分支、而这一支不放行 help → HP4。"""
    has_sub = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "add_subparsers" for n in ast.walk(tree))
    if not has_sub:
        return []
    guard = _subparser_guard(tree)
    if guard is None or _lets_help_through(guard.test):
        return []
    return [{"tool": path.stem, "flag": "", "form": "", "help": "", "code": "HP4",
             "msg": "顶层 --help 被「补默认子命令」的分支吞了——`-h` / `--help` "
                    "要放行，否则子命令在 --help 里一个都看不见"}]


def scan_script(path: Path) -> list[dict]:
    """返回这个脚本里所有参数（含有没有 help）。豁免参数不在里面。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError as exc:
        return [{"tool": path.stem, "flag": "", "form": "", "help": "",
                 "code": "HP0", "msg": f"语法错，解析不了：{exc.msg}"}]
    out: list[dict] = _hp4(path, tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_argument":
            continue
        names = _arg_names(node)
        if not names:
            continue
        flag = names[0]
        if _is_exempt(node, flag):
            continue
        text = _help_text(node)
        form = "位置" if not flag.startswith("-") else "选项"
        code = ""
        msg = ""
        if not text.strip():
            code = "HP1" if form == "位置" else "HP2"
            msg = (f"{flag}：位置参数没有 help，用户看不出该传什么格式"
                   if form == "位置" else f"{flag}：选项没有 help，用户看不出取值范围")
        elif len(text.strip()) < MIN_HELP:
            code = "HP3"
            msg = f"{flag}：help 只有「{text.strip()}」，等于没说"
        out.append({"tool": path.stem, "flag": flag, "form": form,
                    "help": text.strip(), "code": code, "msg": msg})
    return out


def scan_dir(root: Path) -> tuple[dict, list[dict]]:
    stats = {"files": 0, "args": 0, "pos": 0, "opt": 0, "findings": 0}
    rows: list[dict] = []
    for p in sorted(root.glob("*.py")):
        stats["files"] += 1
        items = scan_script(p)
        bad = [x for x in items if x["code"]]
        for x in items:
            # HP4 是「脚本级」的，没有参数可数——把它算进参数数会把
            # 「参数 N 个」这条普查数字带偏
            if not x["form"]:
                continue
            stats["args"] += 1
            stats["pos" if x["form"] == "位置" else "opt"] += 1
        stats["findings"] += len(bad)
        if bad:
            rows.append({"script": p.name, "args": items, "findings": bad})
    return stats, rows


# ---------------------------------------------------------------- 表核对

# 备注以这三条码开头 = 台账在断言「这个缺陷还在」；实际早补好了就得报出来，
# 否则一份过期台账会一直躺在那里，谁看都以为问题还在
_CLAIM_CODES = ("HP1", "HP2", "HP3")


def _judge(row: dict[str, str], idx: int) -> list[tuple[str, str]]:
    tool = (row.get("工具") or "").strip()
    flag = (row.get("参数") or "").strip()
    form = (row.get("形态") or "").strip()
    said = (row.get("说明") or "").strip()
    verdict = (row.get("结论") or "").strip()
    note = (row.get("备注") or "").strip()
    tag = f"{tool} {flag}".strip() or "（都空着）"
    out: list[tuple[str, str]] = []

    if not tool or not flag:
        out.append(("HP0", f"第 {idx} 行：工具或参数空着"))
    if form not in ("位置", "选项"):
        out.append(("HP0", f"第 {idx} 行（{tag}）：形态写的是「{form or '空'}」，只有「位置/选项」两种"))
    if out:
        return out

    path = HERE / f"{tool}"
    if not path.is_file():
        return [("HP0", f"第 {idx} 行（{tag}）：scripts/ 下没有 {tool}")]
    real = {x["flag"]: x for x in scan_script(path)}
    if flag not in real:
        if flag in _exempt_flags(path):
            return []      # 豁免参数：登记它不算错，也不必写说明
        return [("HP0", f"第 {idx} 行（{tag}）：{tool} 里没有这个参数")]
    got = real[flag]
    claimed = next((c for c in _CLAIM_CODES if note.startswith(c)), "")
    if got["code"]:
        out.append((got["code"], f"第 {idx} 行（{tag}）：{got['msg']}"))
    elif claimed and verdict == "对不上":
        out.append(("HP0", f"第 {idx} 行（{tag}）：台账说 {claimed}，实际写清了"
                           f"（说明是「{got['help']}」），这份台账过期了"))
    elif verdict == "对得上" and not said:
        out.append(("HP0", f"第 {idx} 行（{tag}）：结论写「对得上」但说明那一列空着"))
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
        raise _InputError("这个文件既不是 UTF-8 也不是 GBK，读不出来")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise _InputError("表里一行有效数据都没有")
    need = ("工具", "参数", "形态")
    missing = [c for c in need if c not in rows[0]]
    if missing:
        raise _InputError(f"表头缺列：{'、'.join(missing)}")
    stats = {"rows": len(rows), "pos": 0, "opt": 0}
    for i, row in enumerate(rows, start=1):
        if (row.get("形态") or "").strip() == "位置":
            stats["pos"] += 1
        elif (row.get("形态") or "").strip() == "选项":
            stats["opt"] += 1
        for code, msg in _judge(row, i):
            findings.append({"code": code, "severity": SEVERITY[code], "msg": msg})
        if (row.get("结论") or "").strip() == "不确定":
            blind.append(f"第 {i} 行：结论写的是不确定，这条没判")
    return stats, findings, blind


# ---------------------------------------------------------------- 渲染


def _hard(rows: list[dict]) -> int:
    return sum(1 for r in rows for f in r["findings"])


def _render(findings: list[dict], blind: list[str], head: str) -> str:
    out = [head]
    if findings:
        out.append("")
        out.append("问题：")
        for f in sorted(findings, key=lambda x: SEVERITY_ORDER[SEVERITY[x["code"]]]):
            out.append(f"  [{SEVERITY[f['code']]}] {f['code']} {f['msg']}")
    if blind:
        out.append("")
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
    if not findings and not blind:
        out.append("")
        out.append("没发现问题：每个参数的 help 都写清了。")
    return "\n".join(out)


def _scan_text(stats: dict, rows: list[dict]) -> str:
    findings = [{"code": x["code"], "severity": SEVERITY[x["code"]],
                 "msg": f"{r['script']}：{x['msg']}"}
                for r in rows for x in r["findings"]]
    by = {c: sum(1 for x in findings if x["code"] == c) for c in CHECK_CODES}
    head = (f"扫 {stats['files']} 个脚本（{stats['args']} 个参数：位置 {stats['pos']} / "
            f"选项 {stats['opt']}），问题 {len(findings)} 条"
            f"（位置参数 {by['HP1']} / 选项 {by['HP2']} / 太短 {by['HP3']}"
            f" / 顶层 help 吞子命令 {by['HP4']}）")
    if by["HP0"]:
        head += f"，另有认不出 {by['HP0']} 条"
    return _render(findings, [], head)


def _check_text(stats: dict, findings: list[dict], blind: list[str]) -> str:
    head = (f"核对 {stats['rows']} 行（位置 {stats['pos']} 行 / "
            f"选项 {stats['opt']} 行），问题 {len(findings)} 条")
    if blind:
        head += f"，没查出问题但判不了 {len(blind)} 条"
    return _render(findings, blind, head)


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="参数的帮助文本齐不齐（离线只读）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="印两类参数、三条豁免、五条码")
    sub.add_parser("paths", help="印用户是怎么被坑的")
    sub.add_parser("demo", help="输出样本台账 CSV")

    p_scan = sub.add_parser("scan", help="静态扫 scripts/*.py 的参数 help")
    p_scan.add_argument("--dir", default=str(HERE), help="脚本目录，默认本工具所在目录")
    p_scan.add_argument("--json", action="store_true", help="输出 JSON")

    p_chk = sub.add_parser("check", help="核对一张手工填的台账")
    p_chk.add_argument("csv", help="台账 CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")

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

    path = Path(a.csv)
    if not path.is_file():
        print(f"不是文件：{path}（这个子命令要的是 .csv，不是目录）", file=sys.stderr)
        return 3
    try:
        stats, findings, blind = check_csv(path)
    except _InputError as exc:
        print(f"{exc}（这个子命令要的是这六列：{CSV_HEADER}）", file=sys.stderr)
        return 3
    if a.json:
        print(json.dumps({"stats": stats, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2))
    else:
        print(_check_text(stats, findings, blind))
    if any(f["severity"] != "INFO" for f in findings):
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
