#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""json_contract_check.py —— 100 个工具的 `--json` 输出有没有共同的最小字段。

开工前实测：99 个带 `check` 的脚本全都支持 `--json`，但输出结构各长各的——顶层键
21 种组合、findings 条目 6 种形状；`analog_cfg_check.py` 的 `--json` 直接崩
（解析出的行里有 set，`json.dumps` 认不出，退 4）；最新写的三个工具
（`doc_number_check` / `exit_contract_check` / `hsc_freq_check`）的条目里
连 `severity` 都没有。本工具加进来后自己也是第 100 个（顶层键因此多出一种组合）。

这一页只管一件事：每条 findings 至少要有 code、severity、一句人话。
其余字段（where / row / subject / hint / action …）各工具按需带，不判。

用法：
  python scripts/json_contract_check.py map
  python scripts/json_contract_check.py paths
  python scripts/json_contract_check.py demo
  python scripts/json_contract_check.py scan [--only 名字 ...] [--jobs N] [--json]
  python scripts/json_contract_check.py normalize 文件.json ... [--json]
  python scripts/json_contract_check.py check 台账.csv [--json]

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
import concurrent.futures
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------- 常量

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

# 并发跑几个子进程。scan 要跑 102 个工具的 demo + check，串行 33.7 秒；
# 这些都是「等子进程」，不是算活，线程池就够。默认取 8，理由与 doc_number_check 同。
DEFAULT_JOBS = min(8, os.cpu_count() or 1)

# 最小公共字段：码、级别、一句人话（人话允许叫 msg 或 text 或 hint）
MIN_TEXT_KEYS = ("msg", "text", "hint")
LEVELS = ("ERROR", "WARN", "INFO")

CHECK_CODES = tuple(f"JC{i}" for i in range(7))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只判「退 2 时有没有说清为什么」：where / row / subject、hint / action / basis / confidence 这些字段各工具按需带，不给不算错",
    "顶层键的组合各工具各长各的，不要求收敛；条目的顺序也不要求稳定排序",
    "退出码归 exit-contract.md、输出用中文还是英文归 SKILL.md 的写作约定，本页不碰",
]

_CODE_DESC = {
    "JC0": "认不出或填错（台账缺列、工具不存在、文件读不了、JSON 不是对象）",
    "JC1": "顶层没有 findings 数组（或 findings 不是列表）",
    "JC2": "findings 条目不是对象，或没有 code",
    "JC3": "条目缺 severity，或 severity 不是 ERROR/WARN/INFO",
    "JC4": "条目没有可读文本（msg / text / hint 三个都没有或都空）",
    "JC5": "`--json` 的输出不是合法 JSON（混了非 JSON 行，或工具自己崩了）",
    "JC6": "退 2（判不了）但 JSON 里读不出为什么——没有 blind、blind 是空的，或里面有空白条目",
}

CSV_HEADER = "工具,顶层键,条目键,结论,备注"
KEY_SEP = ";"

# 「没有 demo」的原因不止一种，别拿一句话糊住所有：
#   · 只有真工程 / 真表才能跑 —— smart200ctl、symbol_audit、symbol_import、xref_audit
#   · 它的 check 跑的是门禁本身 —— gate_run，扫到这里再去跑一次就是递归（v5.172.0）
NO_DEMO_REASON = {
    "gate_run": "它的 check 跑的是七道门禁本身，扫它就会递归，所以固定算判不了"
                "（JSON 契约由 tests/test_gate_run.py 钉）",
}
DEFAULT_NO_DEMO = "没有 demo 子命令，只有真文件才能跑"

# demo 输出多段 CSV 的工具：第 1 段是位置参数，后面每段配一个 flag
# （`io_map.py demo` 先印组态表再印使用点表，`check` 只吃第一个位置参数）
_FEED = {"io_map": ["--used"]}

_DEMO = """pwm_check.py,blind;boundary;codes;findings;rows,code;severity;text;where,对得上,多数形状
hsc_check.py,blind;findings,action;basis;code;confidence;msg;severity;subject,对得上,字段最多的一种
diag_reg_check.py,blind;findings;rows,code;hint;msg;severity,对得上,用 hint 也算有人话
hsc_freq_check.py,blind;findings,code;severity;msg,对得上,本版补上 severity
示例_缺severity.py,blind;findings,code;msg,对不上,JC3 条目没有 severity
示例_没人话.py,blind;findings,code;severity,对不上,JC4 既没有 msg 也没有 text 也没有 hint
示例_没code.py,blind;findings,severity;msg,对不上,JC2 条目没有 code
示例_没findings.py,blind;rows,code;severity;msg,对不上,JC1 顶层没有 findings
nope_check.py,blind;findings,code;severity;msg,对不上,JC0 包里没有这个工具
io_map.py,blind;findings,code;row;severity;text;where,对得上,两段 CSV 也能出 JSON
"""

# ---------------------------------------------------------------- 判据


def judge_output(name: str, out: str, rc: int | None = None) -> list[dict]:
    """拿一次 `check --json` 的真实输出判 JC1–JC6。"""
    text = (out or "").strip()
    if not text.startswith(("{", "[")):
        head = text.split("\n")[0][:80] if text else "（一个字都没输出）"
        why = f"退 {rc}" if rc is not None else "输出不是 JSON"
        return [{"code": "JC5", "severity": SEVERITY["JC5"], "tool": name,
                 "msg": f"{name}：`--json` 没给出 JSON（{why}），开头是「{head}」"}]
    try:
        d = json.loads(text)
    except ValueError as exc:
        return [{"code": "JC5", "severity": SEVERITY["JC5"], "tool": name,
                 "msg": f"{name}：`--json` 的输出不是合法 JSON（{exc}）"}]
    if not isinstance(d, dict):
        return [{"code": "JC0", "severity": SEVERITY["JC0"], "tool": name,
                 "msg": f"{name}：`--json` 的顶层是 {type(d).__name__}，不是对象"}]
    if "findings" not in d:
        return [{"code": "JC1", "severity": SEVERITY["JC1"], "tool": name,
                 "msg": f"{name}：顶层没有 findings（只有 {'、'.join(sorted(d)) or '空'}）"}]
    fs = d["findings"]
    if not isinstance(fs, list):
        return [{"code": "JC1", "severity": SEVERITY["JC1"], "tool": name,
                 "msg": f"{name}：findings 是 {type(fs).__name__}，不是列表"}]

    out_list: list[dict] = []
    bad_code, bad_sev, bad_text = 0, set(), 0
    for item in fs:
        if not isinstance(item, dict):
            bad_code += 1
            continue
        if not item.get("code"):
            bad_code += 1
        sev = item.get("severity")
        if sev not in LEVELS:
            bad_sev.add(str(sev))
        if not any(str(item.get(k) or "").strip() for k in MIN_TEXT_KEYS):
            bad_text += 1
    if bad_code:
        out_list.append({"code": "JC2", "severity": SEVERITY["JC2"], "tool": name,
                         "msg": f"{name}：{bad_code} 条 findings 没有 code"})
    if bad_sev:
        shown = "、".join(sorted(bad_sev))
        out_list.append({"code": "JC3", "severity": SEVERITY["JC3"], "tool": name,
                         "msg": f"{name}：{len(bad_sev)} 种 severity 不在 "
                                f"ERROR/WARN/INFO 里（{shown}）"})
    if bad_text:
        out_list.append({"code": "JC4", "severity": SEVERITY["JC4"], "tool": name,
                         "msg": f"{name}：{bad_text} 条 findings 既没有 msg 也没有 "
                                f"text 也没有 hint"})
    if rc == 2:
        # 退 2 是「判不了」：终端里总会印一句为什么，JSON 里也得能读出来
        bl = d.get("blind")
        if not isinstance(bl, list):
            out_list.append({"code": "JC6", "severity": SEVERITY["JC6"], "tool": name,
                             "msg": f"{name}：退 2（判不了）但 JSON 里"
                                    f"{'没有 blind' if 'blind' not in d else 'blind 不是列表'}"})
        elif not bl:
            out_list.append({"code": "JC6", "severity": SEVERITY["JC6"], "tool": name,
                             "msg": f"{name}：退 2（判不了）但 blind 是空的，"
                                    f"机器读不出是哪一点判不了"})
        else:
            blank = sum(1 for x in bl if not str(x).strip())
            if blank:
                out_list.append({"code": "JC6", "severity": SEVERITY["JC6"], "tool": name,
                                 "msg": f"{name}：blind 里有 {blank} 条空白条目，"
                                        f"退 2 的理由等于没写"})
    return out_list


def judge_row(row: dict[str, str]) -> list[tuple[str, str]]:
    """核对一行形状台账。返回 [(码, 说明)]。"""
    tool = (row.get("工具") or "").strip()
    top = [x.strip() for x in (row.get("顶层键") or "").split(KEY_SEP) if x.strip()]
    item = [x.strip() for x in (row.get("条目键") or "").split(KEY_SEP) if x.strip()]
    tag = tool or "（工具空着）"

    if not tool:
        return [("JC0", "工具这一列空着，这一行不知道该核谁")]
    # 示例_ 开头的是演示行：只演示判据，不核文件在不在
    if not tool.startswith("示例_") and not (SCRIPTS / tool).is_file():
        return [("JC0", f"{tag}：scripts/ 下没有这个工具")]
    if "findings" not in top:
        return [("JC1", f"{tag}：顶层键里没有 findings（写的是 {'、'.join(top) or '空'}）")]
    if not item:
        return []          # findings 是空列表的样本，不判条目
    out: list[tuple[str, str]] = []
    if "code" not in item:
        out.append(("JC2", f"{tag}：条目里没有 code（写的是 {'、'.join(item)}）"))
    if "severity" not in item:
        out.append(("JC3", f"{tag}：条目里没有 severity（写的是 {'、'.join(item)}）"))
    if not any(k in item for k in MIN_TEXT_KEYS):
        out.append(("JC4", f"{tag}：条目里既没有 msg 也没有 text 也没有 hint"))
    return out


def normalize(item: dict, tool: str = "") -> list[dict]:
    """把一条 findings 归一成统一的行，缺的字段留空。"""
    where = item.get("where") or item.get("row") or item.get("subject") or ""
    text = ""
    for k in MIN_TEXT_KEYS:
        v = str(item.get(k) or "").strip()
        if v:
            text = v
            break
    return [{"工具": tool or str(item.get("tool") or ""),
             "码": str(item.get("code") or ""),
             "级别": str(item.get("severity") or ""),
             "位置": str(where),
             "说明": text}]


def normalize_doc(doc: dict, tool: str = "") -> list[dict]:
    rows: list[dict] = []
    for item in doc.get("findings") or []:
        if isinstance(item, dict):
            rows.extend(normalize(item, tool))
    return rows


def _split_sections(text: str) -> list[str]:
    """按 `# 名字.csv` 分段；没有分段标记就整块算一段。"""
    blocks: list[list[str]] = [[]]
    for line in text.splitlines():
        if line.startswith("# ") and ".csv" in line:
            if any(x.strip() for x in blocks[-1]):
                blocks.append([])
            continue
        blocks[-1].append(line)
    return ["\n".join(b).strip() + "\n" for b in blocks if any(x.strip() for x in b)]


def feed_args(stem: str, text: str, tmp: Path) -> tuple[list[str], str | None]:
    """把 demo 的输出切成几段写成文件，返回（附加参数, 判不了的理由）。

    第一段是位置参数，后面每段按 `_FEED` 登记的 flag 追加。返回的参数不含
    解释器与脚本路径，由调用方拼在前面。
    """
    parts = _split_sections(text)
    flags = _FEED.get(stem) or []
    if len(parts) > 1 and not flags:
        return [], f"{stem}：demo 分了 {len(parts)} 段，不知道该拿哪段喂 check"
    if len(parts) < len(flags) + 1:
        return [], f"{stem}：demo 只分了 {len(parts)} 段，喂不进 {len(flags)} 个附加表"
    main = tmp / f"{stem}.csv"
    main.write_text(parts[0], encoding="utf-8")
    argv = [str(main)]
    for flag, body in zip(flags, parts[1:]):
        extra = tmp / f"{stem}_{flag.strip('-')}.csv"
        extra.write_text(body, encoding="utf-8")
        argv.extend([flag, str(extra)])
    return argv, None


def subcommands(path: Path) -> set[str]:
    """静态找出一个脚本注册了哪些子命令。

    不能只搜 `add_parser("check"` 这个字面量：`modbus_map.py` 是用
    `for name, help_text in (("map", …), ("check", …)):` 循环注册的，
    字面量匹配一个都搜不到，于是它被当成「没有 check 的工具」漏扫了整版。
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


def _one_tool(p: Path, tmp: Path, timeout: float) -> tuple[list[dict], str | None, bool]:
    """跑一个工具的 demo → check --json。返回 (findings, 判不了的理由, 是否合规)。"""
    r = subprocess.run([sys.executable, str(p), "demo"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    if r.returncode != 0:
        return [], f"{p.stem}：demo 退 {r.returncode}，没有可核的样本", False
    args, why = feed_args(p.stem, r.stdout, tmp)
    if why:
        return [], why, False
    argv = [sys.executable, str(p), "check", *args, "--json"]
    r2 = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=timeout)
    got = judge_output(p.stem, (r2.stdout or "") + (r2.stderr or ""), r2.returncode)
    return got, None, not got


def _run_all(paths: list[Path], fn, jobs: int) -> list[tuple]:
    """按 paths 的原顺序返回结果。

    并发只改「谁先跑」，不改「谁先报」——`Executor.map` 按输入顺序返回，
    报出来的问题与判不了的顺序跟串行逐字节一致。jobs <= 1 时纯串行，用来对拍。
    """
    if jobs <= 1 or len(paths) <= 1:
        return [fn(p) for p in paths]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(jobs, len(paths))) as ex:
        return list(ex.map(fn, paths))


def scan(only: list[str] | None = None, timeout: float = 120.0,
         jobs: int = 0) -> tuple[list[dict], list[str], dict]:
    """真跑每个工具的 demo → check --json，判 JC1–JC6。"""
    findings: list[dict] = []
    blind: list[str] = []
    stats = {"tools": 0, "ok": 0}
    only_set = {x[:-3] if x.endswith(".py") else x for x in (only or [])}
    jobs = jobs if jobs > 0 else DEFAULT_JOBS
    tmp = Path(tempfile.mkdtemp(prefix="jc_"))
    try:
        # 先按原顺序排好「要跑谁、谁不用跑」，跑完再按这个顺序出结论：
        # 判不了的顺序是给人看的，不能因为并发而变
        slots: list[tuple[str, object]] = []
        for p in sorted(SCRIPTS.glob("*.py")):
            if only_set and p.stem not in only_set:
                continue
            t = p.read_text(encoding="utf-8", errors="replace")
            subs = subcommands(p)
            if "check" not in subs or '"--json"' not in t:
                continue
            stats["tools"] += 1
            if "demo" not in subs:
                slots.append(("blind", f"{p.stem}："
                                       f"{NO_DEMO_REASON.get(p.stem, DEFAULT_NO_DEMO)}"))
                continue
            slots.append(("run", p))
        todo = [s[1] for s in slots if s[0] == "run"]
        done = dict(zip([str(p) for p in todo],
                        _run_all(todo, lambda q: _one_tool(q, tmp, timeout), jobs)))
        for kind, val in slots:
            if kind == "blind":
                blind.append(val)
                continue
            got, why, ok = done[str(val)]
            if why:
                blind.append(why)
                continue
            if got:
                findings.extend(got)
            elif ok:
                stats["ok"] += 1
    finally:
        for f in sorted(tmp.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
        tmp.rmdir()
    return findings, blind, stats


# ---------------------------------------------------------------- 文本


def _map_text() -> str:
    out = ["`--json` 的最小契约：码、级别、一句人话", ""]
    out.append("三条必须有（缺一条就没法自动汇总）")
    out.append("  code      检查码，如 PL1 / HF3 / NU2")
    out.append("  severity  只能是 ERROR / WARN / INFO")
    out.append("  人话       msg 或 text 或 hint，三者有一个且不为空")
    out.append("")
    out.append("顶层必须有 findings 数组（空数组也算有）")
    out.append("退出码是 2（判不了）时，blind 必须非空——终端说的理由，JSON 里也得能读到")
    out.append("")
    out.append("不判的（各工具按需带）")
    out.append("  where / row / subject   出问题的那一行或那个对象")
    out.append("  hint / action / basis   建议、处置、依据")
    out.append("  confidence / codes / boundary / stats / rows …")
    out.append("")
    out.append("七条码 JC0–JC6：JC0 认不出、JC1 没有 findings、JC2 没有 code、")
    out.append("  JC3 没有 severity、JC4 没有人话、JC5 输出不是合法 JSON、JC6 退 2 却没说为什么")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _paths_text() -> str:
    out = ["为什么 99 个工具的 JSON 各长各的", ""]
    out.append("  ① 每个工具都是独立脚本，没有共享模块（这是本包刻意的：拷一个就能跑）")
    out.append("     → 谁也没规定 findings 条目长什么样")
    out.append("  ② 早期的工具写 text + where，中期的写 msg + subject + action")
    out.append("     → 越晚写的越花，字段越加越多")
    out.append("  ③ 最近三个（doc_number / exit_contract / hsc_freq）连 severity 都没写")
    out.append("     → 只带 code + msg，因为它们的渲染函数自己查表拿级别")
    out.append("  ④ 判定类到底有几个，原先靠搜源码里的 add_parser(\"check\" 字面量")
    out.append("     → modbus_map 用 for 循环注册子命令，一个字面量都搜不到，整版漏扫")
    out.append("")
    out.append("  后果不是「不好看」，是没法自动汇总：写一个看板要按工具名写 6 套取值逻辑。")
    out.append("  本页只钉最小的三条，其余字段继续各带各的——统一到「够用」为止。")
    return "\n".join(out)


def _demo_text() -> str:
    return CSV_HEADER + "\n" + _DEMO


def _render(findings: list[dict], blind: list[str], stats: dict) -> str:
    head = f"核对 {stats.get('tools', stats.get('rows', 0))} 个工具，问题 {len(findings)} 条"
    if "ok" in stats:
        head += f"，合规 {stats['ok']} 个"
    if blind:
        head += f"，没查出问题但判不了 {len(blind)} 条"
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
        out.append("没发现问题：所有工具的 findings 都带 code、severity 和一句人话。")
    return "\n".join(out)


# ---------------------------------------------------------------- 主流程


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return [], "这个文件既不是 UTF-8 也不是 GBK，读不出来"
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return [], "表里一行数据都没有"
    need = ("工具", "顶层键", "条目键")
    missing = [c for c in need if c not in rows[0]]
    if missing:
        return [], f"表头缺列：{'、'.join(missing)}（要有 {CSV_HEADER}）"
    return rows, None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="`--json` 最小契约核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="印最小契约与不判的字段")
    sub.add_parser("paths", help="印 99 个工具为什么各长各的")
    sub.add_parser("demo", help="输出样本形状台账 CSV")

    p_scan = sub.add_parser("scan", help="真跑每个工具的 demo → check --json")
    p_scan.add_argument("--only", nargs="*", default=None, help="只核这几个工具名（可带 .py）")
    p_scan.add_argument("--jobs", type=int, default=0, metavar="N",
                        help="并发跑几个子进程（0=按 CPU 自动，1=串行；结果顺序不受影响）")
    p_scan.add_argument("--json", action="store_true")

    p_norm = sub.add_parser("normalize", help="把若干份 JSON 归一成一张表")
    p_norm.add_argument("files", nargs="+", help="要并成一张表的 JSON 文件（可给多个）")
    p_norm.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check", help="核对一张形状台账")
    p_chk.add_argument("csv", help="形状台账 CSV（工具、顶层键、条目键）")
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
        if a.jobs < 0:
            print(f"[输入错] --jobs 要 ≥0（0 表示按 CPU 自动），收到 {a.jobs}",
                  file=sys.stderr)
            return 3
        findings, blind, stats = scan(a.only, jobs=a.jobs)
        if a.json:
            print(json.dumps({"stats": stats, "findings": findings,
                              "blind": blind,
                              "codes": {c: SEVERITY[c] for c in CHECK_CODES}, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(_render(findings, blind, stats))
        if findings:
            return 1
        if blind:
            return 2
        return 0

    if a.cmd == "normalize":
        rows: list[dict] = []
        bad: list[str] = []
        for name in a.files:
            p = Path(name)
            if not p.is_file():
                bad.append(f"{name}：不是文件")
                continue
            try:
                d = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            except ValueError as exc:
                bad.append(f"{name}：不是合法 JSON（{exc}）")
                continue
            if not isinstance(d, dict):
                bad.append(f"{name}：顶层不是对象")
                continue
            rows.extend(normalize_doc(d, p.stem))
        if bad:
            print("[输入错] " + "；".join(bad), file=sys.stderr)
            return 3
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print("工具,码,级别,位置,说明")
            for r in rows:
                print(f"{r['工具']},{r['码']},{r['级别']},{r['位置']},{r['说明']}")
        return 0

    path = Path(a.csv)
    if not path.is_file():
        print(f"不是文件：{path}（这个子命令要的是 .csv，不是目录）", file=sys.stderr)
        return 3
    rows, err = load_rows(path)
    if err:
        print(f"[输入错] {err}", file=sys.stderr)
        return 3
    findings: list[dict] = []
    for i, row in enumerate(rows, start=1):
        for code, msg in judge_row(row):
            findings.append({"code": code, "severity": SEVERITY[code],
                             "msg": f"第 {i} 行 {msg}"})
    stats = {"rows": len(rows)}
    if a.json:
        print(json.dumps({"stats": stats, "findings": findings, "blind": [], "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2))
    else:
        print(_render(findings, [], stats))
    return 1 if findings else 0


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
