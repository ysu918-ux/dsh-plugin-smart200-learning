#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_index.py — 生成/刷新 `references/project-index.md` 里的统计与全量清单。

为什么做：手写的索引一定会过期。这个库的索引原来写"140 个 .smart 工程"，
实际已经是 147 个 V2 + 2 个 V3；连文件头都写错了（`R02.40.00.00`，实际是 `R02.04.00.00`）。
数字写死在正文里，加几个工程就变成假话。

于是把"会变的部分"做成**自动生成块**：正文手写（目录职责、主题分组、检索用法），
两个带标记的区块由本工具刷新：

    <!-- GEN:stats -->  …统计（工程数/图片数/笔记数/格式分布）
    <!-- /GEN:stats -->
    <!-- GEN:list  -->  …全量清单（按六阶段分组，逐工程给格式/CPU/块数/用户变量/路径）
    <!-- /GEN:list  -->

用法：
  python build_index.py --root D:/PLC/smart200 --update ../references/project-index.md
  python build_index.py --root D:/PLC/smart200 --check  ../references/project-index.md

退出码：0 成功/未过期；1 索引已过期（--check）；2 参数或目录错误。

边界：只按**文件名**分类主题（`.smart` 内容用 project_inventory 取结构指标），
不做逻辑分析；"阶段"是按主题映射的学习顺序建议，不是官方课程分级。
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
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_inventory as pinv  # noqa: E402
import scan_projects as sp       # noqa: E402  复用主题关键词规则，保持两处一致
import symbol_audit as sa        # noqa: E402

SYSTEM_TABLES = set(sa.SYSTEM_TABLES)

STATS_OPEN, STATS_CLOSE = "<!-- GEN:stats -->", "<!-- /GEN:stats -->"
LIST_OPEN, LIST_CLOSE = "<!-- GEN:list -->", "<!-- /GEN:list -->"

# 主题 → 学习阶段。顺序与 references/learning-path.md 的六阶段一致。
STAGE_OF = {
    "基础逻辑": "阶段1 开关量逻辑",
    "定时器顺序": "阶段1 开关量逻辑",
    "数据运算": "阶段2 比较、运算与数据搬运",
    "高速计数与中断": "阶段3 中断与高速计数",
    "运动与脉冲": "阶段4 高速脉冲与运动控制",
    "通信": "阶段5 通信（成对核对）",
    "模拟量与PID": "阶段6 模拟量、PID 与综合",
    "其他": "未归类（先看文件名再定）",
}
STAGE_ORDER = [
    "阶段1 开关量逻辑",
    "阶段2 比较、运算与数据搬运",
    "阶段3 中断与高速计数",
    "阶段4 高速脉冲与运动控制",
    "阶段5 通信（成对核对）",
    "阶段6 模拟量、PID 与综合",
    "未归类（先看文件名再定）",
]

EXT_KIND = {
    ".smart": "V2 工程", ".smartv3": "V3 工程", ".smartlib": "指令库",
    ".png": "截图", ".jpg": "截图", ".jpeg": "截图",
    ".docx": "笔记", ".pdf": "笔记", ".xlsx": "笔记", ".md": "笔记",
}

# 文件名判不出主题时的**块名兜底**。练习工程块名多是 MAIN/SBR_0/INT_0，没有信息量；
# 但 V3 工程与带库的工程块名是 `MC_MoveAbsolute`、`MBUS_CTRL`、`X轴` 这种，能说明问题。
BLOCK_HINTS = [
    ("运动与脉冲", ("mc_", "pto", "pwm", "轴", "笔", "插补", "步进")),
    ("通信", ("mbus", "net_", "eth", "get", "put", "tcp", "profinet")),
    ("数据运算", ("shr", "table", "mov")),
]


def classify_blocks(blocks: list[str]) -> str | None:
    low = " ".join(blocks).lower()
    for topic, kws in BLOCK_HINTS:
        if any(k in low for k in kws):
            return topic
    return None


def collect(root: Path) -> tuple[list[dict], Counter]:
    """扫描库 → (工程行, 文件类型计数)。工程行带结构指标，读不了就留空不抛异常。"""
    kinds: Counter = Counter()
    projects: list[dict] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith("~$"):
            continue
        suffix = p.suffix.lower()
        kinds[EXT_KIND.get(suffix, "其他")] += 1
        if suffix not in (".smart", ".smartv3"):
            continue
        blocks: list[str] = []
        row = {
            "name": p.name,
            "rel": p.relative_to(root).as_posix(),
            "dir": p.parent.relative_to(root).as_posix() or ".",
            "format": "V3" if suffix == ".smartv3" else "V2",
            "cpu": "", "blocks": "", "vars": "", "note": "",
        }
        try:
            pr = pinv.profile(p)
            user = sum(1 for s in pr["symbols"]
                       if s.get("name") and s.get("table", "") not in SYSTEM_TABLES)
            blocks = pr["blocks"]
            row.update({"cpu": pr["cpu"], "blocks": len(blocks), "vars": user})
        except SystemExit as exc:
            row["note"] = f"读不了（exit {exc.code}）"
        except Exception as exc:  # noqa: BLE001
            row["note"] = f"读不了（{type(exc).__name__}）"
        row["topic"] = sp.classify(p.name)
        if row["topic"] == "其他" and blocks:
            # 文件名判不出来时用块名兜底（`MC_*`/`MBUS_*`/`X轴` 这类块名有信息量）
            row["topic"] = classify_blocks(blocks) or "其他"
        row["stage"] = STAGE_OF.get(row["topic"], STAGE_OF["其他"])
        projects.append(row)
    return projects, kinds


def render_stats(root: Path, projects: list[dict], kinds: Counter) -> str:
    v2 = sum(1 for p in projects if p["format"] == "V2")
    v3 = sum(1 for p in projects if p["format"] == "V3")
    cpus = Counter(p["cpu"] for p in projects if p["cpu"])
    dirs = Counter(p["dir"] for p in projects)
    lines = [
        f"根目录：`{root.as_posix()}`",
        "",
        "| 项 | 数量 |",
        "|---|---|",
        f"| V2 `.smart` 工程 | **{v2}** |",
        f"| V3 `.smartV3` 工程 | **{v3}** |",
        f"| 工程合计 | **{len(projects)}** |",
        f"| 指令库 `.smartlib` | {kinds.get('指令库', 0)} |",
        f"| 笔记（docx/pdf/xlsx/md） | {kinds.get('笔记', 0)} |",
        f"| 截图（png/jpg） | {kinds.get('截图', 0)} |",
        "",
        "CPU 型号分布（取自工程里配的型号，**不是从 PLC 读回的**）："
        + "、".join(f"`{k}` ×{v}" for k, v in cpus.most_common()) if cpus else "（未取到型号）",
        "",
        "工程分布目录：" + "、".join(f"`{k}` {v} 个" for k, v in dirs.most_common()),
    ]
    return "\n".join(lines)


def render_list(projects: list[dict]) -> str:
    groups: dict[str, list[dict]] = defaultdict(list)
    for p in projects:
        groups[p["stage"]].append(p)
    lines: list[str] = []
    for stage in STAGE_ORDER:
        rows = groups.get(stage) or []
        if not rows:
            continue
        # 同一阶段内按复杂度升序：先块数、再用户变量，简单的排前面
        rows.sort(key=lambda r: (r["blocks"] if isinstance(r["blocks"], int) else 999,
                                 r["vars"] if isinstance(r["vars"], int) else 999,
                                 r["name"]))
        lines.append(f"### {stage}（{len(rows)} 个）")
        lines.append("")
        lines.append("| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |")
        lines.append("|---|---|---|---|---|---|")
        for r in rows:
            name = r["name"].replace("|", "\\|")
            if r["note"]:
                cells = [name, r["format"], r["note"], "", "", r["dir"]]
            else:
                cells = [name, r["format"], r["cpu"] or "—",
                         str(r["blocks"]), str(r["vars"]), r["dir"]]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines).rstrip()


def _replace_block(text: str, open_m: str, close_m: str, body: str) -> str:
    pattern = re.compile(re.escape(open_m) + r".*?" + re.escape(close_m), re.S)
    new = f"{open_m}\n{body}\n{close_m}"
    if pattern.search(text):
        return pattern.sub(lambda _m: new, text, count=1)
    return text.rstrip() + "\n\n" + new + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成/刷新工程索引的自动区块（零引擎）")
    ap.add_argument("--root", type=Path, default=Path("D:/PLC/smart200"), help="要建索引的工程根目录，默认 D:/PLC/smart200")
    ap.add_argument("--update", type=Path, help="原地刷新该 markdown 的两个生成区块")
    ap.add_argument("--check", type=Path, help="只校验该 markdown 是否已过期")
    args = ap.parse_args(argv)

    if not args.root.is_dir():
        print(f"目录不存在：{args.root}", file=sys.stderr)
        return 2

    projects, kinds = collect(args.root)
    if not projects:
        print(f"目录里没有 .smart / .smartV3：{args.root}", file=sys.stderr)
        return 2
    stats = render_stats(args.root, projects, kinds)
    listing = render_list(projects)

    if not args.update and not args.check:
        print(stats)
        print()
        print(listing)
        return 0

    target = args.update or args.check
    if not target.is_file():
        print(f"目标文件不存在：{target}", file=sys.stderr)
        return 2
    old = target.read_text(encoding="utf-8")
    new = _replace_block(old, STATS_OPEN, STATS_CLOSE, stats)
    new = _replace_block(new, LIST_OPEN, LIST_CLOSE, listing)

    if args.check:
        if new == old:
            print(f"索引是最新的：{target}（{len(projects)} 个工程）")
            return 0
        print(f"索引已过期：{target} 与库里的 {len(projects)} 个工程对不上。"
              f"用 --update 刷新。", file=sys.stderr)
        return 1

    target.write_text(new, encoding="utf-8")
    print(f"已刷新 {target}：{len(projects)} 个工程，{len(listing.splitlines())} 行清单")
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
