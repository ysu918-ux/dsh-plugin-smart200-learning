#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sweep_projects.py — 包内真实工程批量只读扫描（导出 AWL → lint → 跨块候选 → 汇总）。

与 scan_projects.py 的分工：
  * scan_projects.py  只按文件名分类，回答"有没有 XX 的例子"，不解析工程。
  * sweep_projects.py 用引擎逐个导出 AWL 再跑 lint，回答"规则在真实工程里命中什么"。
  * 0.2.0 起额外汇总跨块候选：含 EU/ED 的子程序被 CALL 多次（官方 FAQ 第3问），
    只报人工复核候选，不是 lint 规则、不是官方编译、不是真机结论。
  * 0.3.0 起候选报告带 scan_stats（AWL 文件数/CALL 调用点/含沿块数/多次调用子程序数），
    让"0 候选"可审计：是没扫到，还是这批工程确实没有。
  * 0.4.0 起 `--audit` 追加跨块体检：逐工程取 xref + overview，跑 xref_audit 的
    X1 双线圈 / X4 未调用块 / X5 引用缺失块，汇总成全批清单。**默认关闭**——
    每个工程多约 18 秒引擎时间。

安全红线：
  · 只操作工程【副本】；不改原工程、不连 PLC、不下载、不保存。
  · 复用 smart200ctl 的隐藏启动补丁：只注入本工具自己启动的 PID，跑完即关。
  · 缺引擎/模板时以退出码 3 明确降级，不输出 PASS。

用法：
  python scripts/sweep_projects.py --limit 5 --root D:/PLC --json report.json
  python scripts/sweep_projects.py --limit 25 --offset 0 --version v2 --cpu sr_st

退出码：0 扫描完成（即使检出诊断）；2 参数/路径错误；3 依赖缺失或无工程。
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
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import lint as mylint  # noqa: E402
import smart200ctl as ctl  # noqa: E402
import xref_audit  # noqa: E402

VERSION = "0.4.0"

# 沿指令两族：经典 STL 的 EU/ED，与 G2 V3.2 新增的 R_TRIG/F_TRIG
# （官方《G2 V3.2 新功能概述》2026-08-26 列出）。两者都各自隐含边沿存储资源，
# 子程序被多次 CALL 时同样会失效，所以跨块候选必须一起统计。
EDGE_MNEMONICS = {"EU", "ED", "R_TRIG", "F_TRIG"}
DEFAULT_ROOT = Path("D:/PLC")


def collect_projects(root: Path, limit: int, offset: int) -> list[Path]:
    projects = sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() == ".smart"
    )
    return projects[offset:offset + limit]


def find_edge_multicall(
    report: dict[str, Any],
    out_dir: Path,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """跨块候选：含 EU/ED 的子程序被 CALL 多次。

    官方《子程序调用的常问问题》2026-01-16 第 3 问说明：每条上升/下降沿指令
    隐含一个布尔存储位，子程序被多次调用时该存储位被共享，上升沿逻辑会失效。
    本函数只读已经导出的 AWL 明文，按块名把 CALL 次数与 EU/ED 出现位置对上，
    产出"待人工确认"候选，**不是 lint 规则、不是官方编译、不是报错**。

    传入 `stats` 时顺带累加可审计计数（AWL 文件数、CALL 调用点、含沿指令的块数、
    被多次调用的子程序数），用来解释"0 候选"到底是没扫到还是确实没有。
    """
    blocks = (report.get("export") or {}).get("blocks") or []
    calls: Counter[str] = Counter()
    edges: dict[str, Counter[str]] = {}
    for path in sorted(out_dir.glob("*.awl")):
        try:
            entries = mylint.parse_source(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        hit = Counter(e["mnemonic"] for e in entries if e["mnemonic"] in EDGE_MNEMONICS)
        if hit:
            edges[path.name] = hit
        for entry in entries:
            if entry["mnemonic"] == "CALL" and entry["ops"]:
                calls[entry["ops"][0].upper()] += 1

    if stats is not None:
        stats["awl_files"] = stats.get("awl_files", 0) + len(list(out_dir.glob("*.awl")))
        stats["call_sites"] = stats.get("call_sites", 0) + sum(calls.values())
        stats["blocks_with_edge"] = stats.get("blocks_with_edge", 0) + len(edges)

    out: list[dict[str, Any]] = []
    for block in blocks:
        name = str(block.get("block") or "")
        file_name = Path(str(block.get("file") or "")).name
        count = calls.get(name.upper(), 0)
        if count > 1 and stats is not None:
            stats["subprograms_called_multiple"] = stats.get("subprograms_called_multiple", 0) + 1
        if name and file_name in edges and count > 1:
            out.append({
                "block": name,
                "file": file_name,
                "call_count": count,
                "edge_instructions": dict(sorted(edges[file_name].items())),
            })
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="工程根目录（默认 D:/PLC，可用 --root 覆盖）")
    ap.add_argument("--limit", type=int, default=10, help="本次扫描工程数")
    ap.add_argument("--offset", type=int, default=0, help="从第几个工程开始")
    ap.add_argument("--version", choices=["v2", "v3"], default="v2", help="目标 STL 版本：v2 / v3")
    ap.add_argument("--cpu", choices=["sr_st", "cr40"], default="sr_st", help="CPU 类别：sr_st / cr40")
    ap.add_argument("--json", type=Path, help="另存 JSON 报告")
    ap.add_argument("--visible", action="store_true", help="调试时显示窗口（默认隐藏）")
    ap.add_argument("--audit", action="store_true",
                    help="追加跨块体检（X1 双线圈/X4 未调用块/X5 引用缺失块），每工程多约 18 秒")
    args = ap.parse_args(argv)

    root = Path(args.root)
    if not root.exists():
        print(f"根目录不存在：{root}", file=sys.stderr)
        return 2

    # 依赖闸：先确认引擎、DLL、模板齐全，缺件明确降级。
    try:
        autoflow, enginelog, engine, paths = ctl._load_engine()
        missing = paths.check(require_injector=True)
    except Exception as exc:  # noqa: BLE001
        print(f"降级：引擎不可用：{type(exc).__name__}: {exc}", file=sys.stderr)
        print("请用装有 smart200_mcp 的解释器运行，可先执行 scripts/check_smart_mcp.py。", file=sys.stderr)
        return 3
    if missing:
        print("降级：引擎环境自检失败：\n" + "\n".join(missing), file=sys.stderr)
        return 3

    projects = collect_projects(root, args.limit, args.offset)
    if not projects:
        print(f"没有可扫描的 .smart 工程：{root}", file=sys.stderr)
        return 3

    rules = mylint.load_rules(ROOT / "rules.json")
    base = Path(tempfile.mkdtemp(prefix="s200_sweep_"))
    by_rule: Counter[str] = Counter()
    by_sev: Counter[str] = Counter()
    unknown: Counter[str] = Counter()
    per_project: list[dict[str, Any]] = []
    edge_candidates: list[dict[str, Any]] = []
    edge_stats: dict[str, int] = {}
    audit_results: list[dict[str, Any]] = []
    api = None
    engines_ok = 0
    engines_fail: list[str] = []
    visible_total = 0

    try:
        for idx, src in enumerate(projects, 1):
            out_dir = base / f"awl{idx}"
            try:
                report = ctl.analyze_project(
                    src, out_dir,
                    validate=False, run_lint=True,
                    version=args.version, cpu=args.cpu,
                    visible=args.visible,
                )
                engines_ok += 1
                visible_total += report["ui"].get("visible_windows_detected", 0)
            except Exception as exc:  # noqa: BLE001
                engines_fail.append(f"{src.name}: {type(exc).__name__}: {str(exc)[:160]}")
                print(f"[{idx}/{len(projects)}] {src.name}: 导出失败", file=sys.stderr)
                continue

            lint_report = report.get("lint") or {"files": [], "summary": {}}
            proj_rules: Counter[str] = Counter()
            proj_sev: Counter[str] = Counter()
            blocks = 0
            for f in lint_report.get("files", []):
                blocks += 1
                for d in f.get("diagnostics", []):
                    by_rule[d["id"]] += 1
                    by_sev[d["severity"]] += 1
                    proj_rules[d["id"]] += 1
                    proj_sev[d["severity"]] += 1
                    if d["id"] == "G002":
                        token = d["message"].split("'")[1] if "'" in d["message"] else d["message"]
                        unknown[token] += 1
            try:
                edge_hits = find_edge_multicall(report, out_dir, edge_stats)
            except Exception as exc:  # noqa: BLE001
                edge_hits = []
                print(f"[{idx}/{len(projects)}] 跨块候选分析失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            for hit in edge_hits:
                edge_candidates.append({"project": src.name, **hit})

            if args.audit:
                # 跨块体检要 xref + overview，都是引擎侧调用；失败只降级，不中断整批。
                try:
                    if api is None:
                        from smart200_mcp import server as api  # noqa: F811
                    xref = api.smart_xref(str(src))
                    overview = api.smart_overview(str(src))
                    res = xref_audit.audit(xref, overview)
                    audit_results.append({"project": src.name, **res})
                    print(
                        f"[{idx}/{len(projects)}] {src.name}: 体检 {res['total']} 条 "
                        f"{res['summary']}",
                        file=sys.stderr,
                    )
                except Exception as exc:  # noqa: BLE001
                    print(
                        f"[{idx}/{len(projects)}] 跨块体检失败：{type(exc).__name__}: {str(exc)[:120]}",
                        file=sys.stderr,
                    )

            per_project.append({
                "project": src.name,
                "blocks": blocks,
                "diagnostics": dict(sorted(proj_rules.items())),
                "severity": dict(sorted(proj_sev.items())),
                "edge_multicall_candidates": edge_hits,
            })
            print(
                f"[{idx}/{len(projects)}] {src.name}: {blocks} 块, "
                f"诊断 {dict(sorted(proj_rules.items()))}",
                file=sys.stderr,
            )

        summary: dict[str, Any] = {
            "tool": "sweep_projects",
            "version": VERSION,
            "ui": {
                "pure_cli": False,
                "kernel": "isolated MWSmart.exe process + injected engine script",
                "visible_windows_detected": visible_total,
                "requested": "visible" if args.visible else "hidden",
            },
            "meta": {
                "root": str(root),
                "projects_requested": len(projects),
                "engines_ok": engines_ok,
                "engines_fail": engines_fail,
                "target_version": args.version,
                "cpu": args.cpu,
                "rules_version": rules["meta"]["version"],
                "ctl_version": ctl.VERSION,
            },
            "totals": {
                "projects_scanned": len(per_project),
                "by_rule": dict(sorted(by_rule.items())),
                "by_severity": dict(sorted(by_sev.items())),
                "unknown_mnemonics_top": unknown.most_common(30),
                "edge_multicall_candidates": len(edge_candidates),
            },
            "cross_block_candidates": {
                "kind": "edge_multicall",
                "note": "含 EU/ED 的子程序被 CALL 多次；依据官方《子程序调用的常问问题》2026-01-16 第3问。只作人工复核候选，不是 lint 规则/官方编译/真机结论。",
                "scan_stats": dict(sorted(edge_stats.items())),
                "items": edge_candidates,
            },
            "cross_block_audit": xref_audit.aggregate_audit(audit_results) if args.audit else None,
            "per_project": per_project,
        }
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        print(text)
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(text, encoding="utf-8")
        return 0
    finally:
        shutil.rmtree(base, ignore_errors=True)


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
