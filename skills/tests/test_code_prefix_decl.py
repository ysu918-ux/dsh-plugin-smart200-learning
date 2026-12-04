#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_code_prefix_decl.py —— 判定码前缀得先声明，撞车得在文档里有账（纯离线）。

为什么值得单做一个：`doc_xref_check.py` 的 DX3 专门查「两个以上工具用同一个前缀」，
但它只读脚本自己声明的 `CHECK_CODES`，而且只扫 `*check.py`。v5.129.0 之前两头都在漏，
合起来 14 个工具对它不可见：12 个压根不声明 `CHECK_CODES`（`io_map.py`、
`modbus_map.py`、`profinet_map.py`、`symbol_audit.py`、`acq_reconcile.py`、
`alarm_check.py`、`analog_cfg_check.py`、`clock_check.py`、`datalog_check.py`、
`hmi_tag_check.py`、`hsc_check.py`、`pid_check.py`），另 2 个（`power_budget.py`、
`conn_budget.py`）声明了却被文件名挡住。于是 DX3 眼里只有 `D` 和 `T` 两处撞车，
实际有 10 处。门禁全绿，判据却什么也没看见——这正是「判据写窄比没写更糟」。

钉五类事：

1. 有码就得声明：脚本里凡是发出形似判定码的字面量，模块级必须有 `CHECK_CODES`。
   四种发射风格都算——`add("X0", …)`、`_add(rows, "X0", …)`、`{"code": "X0", …}`、
   `(11, "X0", "WARN", …)`。少认一种，那批工具就又回到「看不见」的状态。
2. 声明得合法：每个码都能被 `doc_xref_check.CODE_RE` 解析出「前缀 + 数字」，
   不许带前导零（`T001` 是 lint 的规则号，不是判定码，混进来会平白多出撞车）。
3. 白名单不多不少：`KNOWN_PREFIX_CLASHES` 里的每一条，`references/doc-xref.md`
   的「前缀占用表」都得有一模一样的几行；反过来表里的每一行也得能在白名单里找到。
   往白名单塞一条不写文档，红；文档写一行不塞白名单，DX3 自己会红。
4. 白名单不空转：白名单里的每个工具必须真的声明了那个前缀的码。工具改名或改码之后
   白名单残留，会让 DX3 对着一个已经不存在的撞车永远闭嘴。
5. 真撞车不许漏：除了白名单里的那些，`scripts/` 下不许再有同前缀。

跑法：python tests/test_code_prefix_decl.py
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


import ast
import importlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
REFS = ROOT / "references"
sys.path.insert(0, str(SCRIPTS))

import doc_xref_check as dx  # noqa: E402

PASS = 0
FAIL = 0

# 形似判定码：字母前缀 + 数字，且不许前导零（`T001` 那种三位是规则号，不是判定码）
# 允许一个小写字母后缀（R8a~R8f）：子码与母码同属一个前缀，仍算合法判定码。
CODE_LIT = re.compile(r"^[A-Z]{1,4}(?:0|[1-9]\d{0,2})[a-z]?$")
SEVERITIES = {"ERROR", "WARN", "INFO", "ERROR/WARN"}
EMITTERS = {"add", "_add", "diag", "_findings_add"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def declared_codes(name: str) -> tuple[str, ...] | None:
    """运行时取模块级 CHECK_CODES；没有就返回 None。

    走运行时而不是 AST：`doc_xref_check.py` 自己写的是
    `tuple(f"DX{i}" for i in range(8))`，推导式和 f-string 都过不了
    `ast.literal_eval`——只认字面量会把这一批工具误判成「没声明」，
    而误判的方向刚好是「多报」。DX3 用的也是运行时取，两边口径必须一致。
    """
    try:
        mod = importlib.import_module(name)
    except Exception:                                        # noqa: BLE001
        return None
    val = getattr(mod, "CHECK_CODES", None)
    if not val:
        return None
    return tuple(str(x) for x in val)


def emitted_codes(tree: ast.Module) -> set[str]:
    """四种发射风格下，这个脚本真正发出的判定码字面量。"""
    out: set[str] = set()
    for nd in ast.walk(tree):
        if isinstance(nd, ast.Call):
            fn = nd.func
            nm = (fn.id if isinstance(fn, ast.Name)
                  else fn.attr if isinstance(fn, ast.Attribute) else None)
            if nm in EMITTERS:
                for a in nd.args:
                    if (isinstance(a, ast.Constant) and isinstance(a.value, str)
                            and CODE_LIT.match(a.value)):
                        out.add(a.value)
        elif isinstance(nd, ast.Dict):
            keys = [k.value if isinstance(k, ast.Constant) else None
                    for k in nd.keys]
            if "code" in keys:
                v = nd.values[keys.index("code")]
                if (isinstance(v, ast.Constant) and isinstance(v.value, str)
                        and CODE_LIT.match(v.value)):
                    out.add(v.value)
        elif isinstance(nd, ast.Tuple) and len(nd.elts) >= 3:
            # (序号, "码", "WARN", 说明) 这种表驱动写法
            head = [x.value if isinstance(x, ast.Constant) else None
                    for x in nd.elts[:3]]
            if (isinstance(head[1], str) and CODE_LIT.match(head[1])
                    and head[2] in SEVERITIES):
                out.add(head[1])
    return out


def doc_table() -> list[tuple[str, str, str]]:
    """references/doc-xref.md「前缀占用表」里的 (前缀, 工具, 码范围)。"""
    text = (REFS / "doc-xref.md").read_text(encoding="utf-8")
    m = re.search(r"^### 前缀占用表\s*$(.*?)(?=^### |\Z)", text, re.S | re.M)
    if not m:
        return []
    rows: list[tuple[str, str, str]] = []
    for line in m.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or not cells[0].startswith("`"):
            continue
        prefix = cells[0].strip("`")
        tool = cells[1].strip("`")
        rows.append((prefix, tool, cells[2]))
    return rows


def main() -> int:
    # ---------------------------------------------------------------- 1 有码就得声明
    print("== 1 有码就得声明 ==")
    no_decl: list[str] = []
    per_tool: dict[str, tuple[str, ...]] = {}
    for p in sorted(SCRIPTS.glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        emitted = emitted_codes(tree)
        decl = declared_codes(p.stem)
        if decl is not None:
            per_tool[p.name] = decl
        if emitted and decl is None:
            no_decl.append(f"{p.name}（发了 {len(emitted)} 个码）")
    check("发判定码的脚本都声明了 CHECK_CODES", not no_decl, "；".join(no_decl))
    # 基线 102 个（v5.129.0 给 12 个工具补声明后）。留 7 个余量：这条不是精确计数，
    # 是防「有人把声明整批删回去」——删掉那 12 个会掉到 90，必然红。
    check("声明了 CHECK_CODES 的脚本不少于 95 个", len(per_tool) >= 95,
          f"实际 {len(per_tool)}")

    # DX3 的扫描范围必须盖住上面每一个脚本。只查「脚本自己声明了没有」不够：
    # `collect_codes()` 里那句 `glob("*check.py")` 一改回去，DX3 立刻对
    # `io_map` / `modbus_map` / `profinet_map` / `symbol_audit` / `acq_reconcile`
    # 这五类重新瞎掉，而前一条判据照样全绿——回归要钉在「DX3 看得见」这一层。
    own, failed = dx.collect_codes()
    seen = {f for users in own.values() for f in users}
    blind = sorted(set(per_tool) - seen)
    check("DX3 的扫描范围覆盖所有声明了 CHECK_CODES 的脚本", not blind,
          f"DX3 看不见：{blind[:6]}")

    # ---------------------------------------------------------------- 2 声明得合法
    print()
    print("== 2 声明得合法 ==")
    bad_fmt: list[str] = []
    for name, codes in per_tool.items():
        for c in codes:
            if not dx.CODE_RE.match(c):
                bad_fmt.append(f"{name}:{c}")
    check("每个码都能解析出「前缀 + 数字」", not bad_fmt, str(bad_fmt[:6]))
    lead0 = [f"{n}:{c}" for n, cs in per_tool.items() for c in cs
             if not CODE_LIT.match(c)]
    check("声明里没有前导零的三位编号（那是规则号不是判定码）", not lead0,
          str(lead0[:6]))
    dup = [f"{n}:{c}" for n, cs in per_tool.items()
           if len(set(cs)) != len(cs) for c in ["<重复>"]]
    check("同一个脚本的 CHECK_CODES 里没有重复码", not dup, str(dup[:6]))

    # ---------------------------------------------------------------- 3 白名单不多不少
    print()
    print("== 3 白名单与文档表一一对应 ==")
    rows = doc_table()
    check("references/doc-xref.md 里有「前缀占用表」且不少于 20 行",
          len(rows) >= 20, f"实际 {len(rows)} 行")

    doc_pairs = {(prefix, tool) for prefix, tool, _ in rows}
    wl_pairs = {(k[0], t) for k in dx.KNOWN_PREFIX_CLASHES for t in k[1:]}
    check("白名单里的每个（前缀, 工具）都在文档表里", wl_pairs <= doc_pairs,
          f"文档缺：{sorted(wl_pairs - doc_pairs)}")
    check("文档表里的每个（前缀, 工具）都在白名单里", doc_pairs <= wl_pairs,
          f"白名单缺：{sorted(doc_pairs - wl_pairs)}")

    # ---------------------------------------------------------------- 4 白名单不空转
    print()
    print("== 4 白名单不空转 ==")
    stale: list[str] = []
    for key in dx.KNOWN_PREFIX_CLASHES:
        prefix, tools = key[0], key[1:]
        for t in tools:
            codes = per_tool.get(t)
            if codes is None:
                stale.append(f"{t} 不存在或没声明 CHECK_CODES")
                continue
            if not any(dx.CODE_RE.match(c) and dx.CODE_RE.match(c).group(1) == prefix
                       for c in codes):
                stale.append(f"{t} 不声明 {prefix} 前缀的码")
    check("白名单里的工具都还在、还声明着那个前缀", not stale, "；".join(stale[:6]))

    # ---------------------------------------------------------------- 5 真撞车不许漏
    print()
    print("== 5 真撞车不许漏 ==")
    own: dict[str, set[str]] = {}
    for name, codes in per_tool.items():
        for c in codes:
            m = dx.CODE_RE.match(c)
            if m:
                own.setdefault(m.group(1), set()).add(name)
    unknown: list[str] = []
    for prefix, users in sorted(own.items()):
        if len(users) < 2:
            continue
        pair = tuple(sorted(users))
        if any(prefix == k[0] and pair == tuple(sorted(k[1:]))
               for k in dx.KNOWN_PREFIX_CLASHES):
            continue
        unknown.append(f"{prefix}: {' / '.join(pair)}")
    check("除白名单外没有别的同前缀", not unknown, "；".join(unknown[:6]))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
