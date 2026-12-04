#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_run.py —— 一条命令跑完本包的发布门禁，给一个总判决。

为什么要有这一个：本包有七道门禁，各自一个脚本、各自的退出码语义、各自的输出格式。
发版时手敲七条命令，忘一条就是「全绿」里少看一块——而**忘掉的那条不会自己说话**。
更糟的是忘的那条往往正是会红的那条（`doc_number` 要跑二十几秒，最容易跳过）。

这个工具不新增任何判据，只做两件事：按固定顺序跑那七条、把各自的退出码翻译成一句人话。
判据还在各自的门禁里，它坏了这里一定红——所以**它自己永远不会比七个门禁更松**。

用法：
  python scripts/gate_run.py map                  # 七道门禁各管什么、结果表长什么样
  python scripts/gate_run.py check [--only 名字 ...] [--json] [--verbose] [--timeout 秒]
  python scripts/gate_run.py                      # 等同 check

为什么没有 demo：本包其余工具的 `demo` 是「造一张样本表喂给 check」，而这里的 check
跑的是七道门禁本身——造不出「假门禁」来喂它，真喂就变成递归（json_contract 扫到这里
又会去跑 json_contract）。所以结果表长什么样写在 `map` 里，用真跑一次看。

退出码：0 七道全干净 / 1 有门禁报问题或跑不起来 / 2 有门禁判不了（不是通过）/
3 输入错 / 4 内部错误（本工具自己崩了，不是门禁崩）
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
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- 常量

CHECK_CODES = ("GT0", "GT1")
SEVERITY = {"GT0": "ERROR", "GT1": "ERROR"}
_CODE_DESC = {
    "GT0": "门禁报了问题（它自己退 1）",
    "GT1": "门禁跑不起来（起不来、超时、内部错误）",
}

# 七道门禁：(名字, 命令行, 一句说明)。**顺序是给人读的**，不是依赖关系——
# 七道互不依赖，谁先谁后不影响结论，只影响你什么时候看到红。
GATES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("package", ("scripts/package_check.py",),
     "十一项发布自检：zip 顶层、点名文件、绝对路径、版本一致、资产清单、行尾与 BOM"),
    ("doc_xref", ("scripts/doc_xref_check.py", "scan"),
     "引用能不能落地、码前缀撞不撞车、孤儿页、回归有没有登记"),
    ("doc_number", ("scripts/doc_number_check.py", "verify"),
     "文档写的数与实跑的数对不对得上（会真跑全部回归，最慢的一道）"),
    ("help", ("scripts/help_check.py", "scan"),
     "每个参数有没有 help、说清没说清"),
    ("exit_contract", ("scripts/exit_contract_check.py", "scan"),
     "退出码有没有说实话（2 是不是真的「判不了」）"),
    ("json_contract", ("scripts/json_contract_check.py", "scan"),
     "每条 findings 有没有码、级别、一句人话"),
    ("evals", ("evals/run_evals.py",),
     "技能触发的召回与精度粗筛（不调模型，只算词表覆盖）"),
)

# 门禁的退出码语义是统一的（0/1/2/3/4），所以这里能直接翻译。
RC_TEXT = {0: "干净", 1: "有问题", 2: "判不了", 3: "跑不起来", 4: "内部错误"}

DEFAULT_TIMEOUT = 900.0

BOUNDARY = [
    "不新增判据：只跑七道门禁、翻译退出码；判据还在各自的门禁里，这里坏了不会比它们更松",
    "只跑「发版要跑的那七道」：全部回归由 doc_number 那道带跑（它要跑全部测试才能对数），"
    "所以这里没有再单列一道 tests——两处都跑会白等一倍时间",
    "串行跑，不并发：这些门禁自己内部就有并发（doc_number 八路、json_contract 八路），"
    "再在外面套一层只会互相抢 CPU，而抢 CPU 会让偶发的不稳定变成常态",
    "摘录只取一行（含「问题」与「条」的汇总行，找不到才取最后一行）：某个门禁红在哪一条、"
    "怎么改，得进那一道自己的输出里看（--verbose 全打）",
    "不判「七道够不够」：够不够是一个设计问题，不是能现算的东西",
    "不替代发版流程：build_zip 与干净解包复验不在这里，那两步会写文件、要人看着",
]


# ---------------------------------------------------------------- 判据


def judge_rc(rc: int) -> str:
    """退出码 → 一句人话。认不出的码原样报出来，不猜。"""
    return RC_TEXT.get(rc, f"退出码 {rc}")


def make_findings(results: list[dict]) -> list[dict]:
    """把每一道的结果翻成 findings。干净的与判不了的不进 findings。"""
    out = []
    for r in results:
        if r["rc"] == 0:
            continue
        if r["rc"] == 2:
            continue
        code = "GT0" if r["rc"] == 1 else "GT1"
        out.append({"code": code, "severity": SEVERITY[code],
                    "gate": r["name"], "rc": r["rc"],
                    "msg": f"{r['name']} 这道门禁{judge_rc(r['rc'])}"
                           f"（退 {r['rc']}）：{r['line'] or '没有输出'}"})
    return out


def make_blind(results: list[dict]) -> list[str]:
    """判不了单独记：它不是通过，也不是「有问题」。"""
    return [f"{r['name']}：{r['line'] or '没查出问题但有盲区'}"
            for r in results if r["rc"] == 2]


def overall(rcs: list[int]) -> int:
    """总判决：有红就是 1，没有红但有判不了是 2，否则 0。"""
    if any(rc in (1, 3, 4) or rc not in RC_TEXT for rc in rcs):
        return 1
    if any(rc == 2 for rc in rcs):
        return 2
    return 0


# ---------------------------------------------------------------- 跑


def verdict_line(out: str) -> str:
    """从一道门禁的输出里挑「最像结论」的一行。

    不能一律取最后一行：`json_contract` 与 `doc_xref` 的最后一行往往是**边界说明**
    或某一条判不了的细节，读者看到的会是「· xref_audit：没有 demo…」而不是
    「核对 107 个工具，问题 0 条……判不了 5 条」。所以先找含「问题」与「条」的那一行
    （那是这些门禁的汇总行），找不到才退到最后一个非空行。
    """
    lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
    for line in lines:
        if "问题" in line and "条" in line:
            return line
    return lines[-1] if lines else ""


def run_gate(name: str, argv: tuple[str, ...], timeout: float) -> dict:
    """跑一道门禁，返回 {name, argv, rc, line, seconds}。起不来按 3 记。"""
    started = time.time()
    try:
        r = subprocess.run([sys.executable, *argv], cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        rc, out = r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        rc, out = 3, f"跑超时（>{timeout:g} 秒）"
    except OSError as exc:
        rc, out = 3, f"起不来：{type(exc).__name__}: {exc}"
    return {"name": name, "argv": list(argv), "rc": rc, "line": verdict_line(out),
            "seconds": round(time.time() - started, 1), "output": out}


def run_gates(only: list[str], timeout: float) -> tuple[list[dict], list[str]]:
    """按表里的顺序跑。返回 (结果, 不认识的 --only 名字)。"""
    want = set(only)
    known = {g[0] for g in GATES}
    unknown = sorted(want - known)
    picked = [g for g in GATES if not want or g[0] in want]
    return [run_gate(n, a, timeout) for n, a, _ in picked], unknown


# ---------------------------------------------------------------- 文本


def render(results: list[dict], findings: list[dict], blind: list[str],
           total: int) -> str:
    out: list[str] = []
    head = f"跑了 {len(results)}/{total} 道门禁"
    if findings:
        head += f"，问题 {len(findings)} 条"
    if blind:
        head += f"，判不了 {len(blind)} 条"
    if not findings and not blind:
        head += "，全干净"
    out.append(head)
    out.append("")
    out.append(f"  {'门禁':<16}{'结论':<10}{'用时':>8}   摘录")
    for r in results:
        out.append(f"  {r['name']:<16}{judge_rc(r['rc']):<10}{r['seconds']:>7.1f}s   {r['line'][:70]}")
    out.append("")
    if findings:
        out.append("问题：")
        for f in findings:
            out.append(f"  [{f['severity']}] {f['code']} {f['msg']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("七道门禁全过：引用、数字、help、退出码、JSON、发布自检、触发粗筛都对得上。")
        out.append("")
    out += ["边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _map_text() -> str:
    out = ["一条命令跑完七道门禁", ""]
    out.append("为什么要有一个总入口")
    out.append("  · 七道门禁各自一个脚本、各自退出码，发版时手敲七条，忘一条就少看一块")
    out.append("  · 忘掉的那条不会自己说话，而最容易忘的正是最慢的 doc_number（二十几秒）")
    out.append("  · 这里不新增判据，只跑 + 翻译退出码，所以它永远不比七道更松")
    out.append("")
    out.append("七道门禁各管什么")
    for name, argv, desc in GATES:
        out.append(f"  {name:<16}{desc}")
        out.append(f"  {'':<16}`python {' '.join(argv)}`")
    out.append("")
    out.append("怎么读这张表")
    out.append("  干净    退出码 0：查了且没问题")
    out.append("  有问题  退出码 1：查到问题，进那一道自己的输出里看哪一条")
    out.append("  判不了  退出码 2：没查出问题，但也没依据说干净——不是通过")
    out.append("")
    out.append("摘录取哪一行")
    out.append("  取「含『问题』与『条』」的那一行（各道门禁的汇总行）；找不到才取最后一个非空行")
    out.append("  不一律取最后一行：doc_xref 与 json_contract 的最后一行往往是边界说明或某一条细节")
    out.append("  跑不起来 退出码 3 / 内部错误 4：门禁自己坏了，先修门禁")
    out.append("")
    out.append("结果表长这样（下面是示意，不是真跑的数）")
    out.append("  门禁              结论              用时   摘录")
    out.append("  package         干净            2.1s   PASS：十一项合规自检全部通过")
    out.append("  doc_xref        有问题           3.4s   自检 134 个文件，问题 2 条")
    out.append("  doc_number      判不了          24.0s   问题 0 条，没查出问题但判不了 1 条")
    out.append("")
    out.append("总判决怎么算")
    out.append("  有任何一道红（1/3/4）→ 1；没有红但有判不了 → 2；七道全 0 → 0")
    out.append("")
    out.append("为什么没有 demo")
    out.append("  其余工具的 demo 是「造一张样本表喂给 check」，而这里的 check 跑的是七道门禁本身")
    out.append("  造不出「假门禁」来喂它；真喂就变成递归（json_contract 扫到这里又会去跑 json_contract）")
    out.append("  所以结果表长什么样写在上头，要真数就真跑一次")
    out.append("")
    out.append("回归在哪")
    out.append("  doc_number 那道会真跑全部回归（要对「合计几项」的数就必须跑），")
    out.append("  所以这里没有单列 tests——两处都跑只是白等一倍时间。")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


# ---------------------------------------------------------------- 入口


def _add_run_opts(p: argparse.ArgumentParser) -> None:
    """--only / --json / --verbose / --timeout 四个选项，主解析器与 check 各挂一份。"""
    p.add_argument("--only", nargs="*", default=argparse.SUPPRESS, metavar="名字",
                   help="只跑这几道（名字见 map），不给就全跑")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="按 JSON 输出")
    p.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS,
                   help="把每道门禁的完整输出也打出来")
    p.add_argument("--timeout", type=float, default=argparse.SUPPRESS,
                   help=f"单道超时秒数，默认 {DEFAULT_TIMEOUT:g}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="一条命令跑完七道发布门禁（不新增判据，只跑 + 翻译退出码）")
    _add_run_opts(ap)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("map", help="七道门禁各管什么、怎么读")
    p = sub.add_parser("check", help="真跑一遍")
    # 选项在主解析器与 check 上都挂一份：`gate_run.py --json` 与
    # `gate_run.py check --json` 都得能用（下游 json_contract_check 走的是前一种）。
    # 子命令那份用 SUPPRESS 当默认值，否则它会用 False 盖掉主解析器已经读到的 True。
    _add_run_opts(p)
    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    only = getattr(a, "only", [])
    as_json = getattr(a, "json", False)
    verbose = getattr(a, "verbose", False)
    timeout = getattr(a, "timeout", DEFAULT_TIMEOUT)

    if timeout <= 0:
        print(f"[输入错] --timeout 要 >0（收到 {timeout:g}）", file=sys.stderr)
        return 3
    results, unknown = run_gates(only, timeout)
    if unknown:
        print(f"[输入错] 没有这几道门禁：{'、'.join(unknown)}"
              f"（可选：{'、'.join(g[0] for g in GATES)}）", file=sys.stderr)
        return 3

    findings, blind = make_findings(results), make_blind(results)
    rc = overall([r["rc"] for r in results])

    if as_json:
        print(json.dumps({"gates": [{k: r[k] for k in
                                     ("name", "argv", "rc", "line", "seconds")}
                                    for r in results],
                          "verdict": judge_rc(rc), "rc": rc,
                          "findings": findings, "blind": blind,
                          "codes": {c: SEVERITY[c] for c in CHECK_CODES},
                          "boundary": BOUNDARY}, ensure_ascii=False, indent=2))
    else:
        if verbose:
            for r in results:
                print(f"===== {r['name']} =====")
                print(r["output"].rstrip())
                print()
        print(render(results, findings, blind, len(GATES)))
    return rc




if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except KeyboardInterrupt:
        _rc = 3
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _tb.print_exc()
        print("[内部错误] 工具自身出错，不是你的数据有问题（退出码 4）。"
              "请把上面的 Traceback 反馈。", file=sys.stderr)
        _rc = 4
    sys.exit(_rc)
