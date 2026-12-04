#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_boundary_decl.py —— 每个工具的边界声明都得存在、说人话、还得真带出来（纯离线）。

为什么值得单做一个：用户在终端跑工具时，「只读吗 / 不联网吗 / 哪一层不判」全靠
工具自己说。参考页里写着的边界，工具输出里一个字都没有——那就等于没写。
v5.126.0 之前 95 个带 `map` 的脚本里有 24 个根本没有 `BOUNDARY`，跑完就断在半空。

钉七类事：

1. 覆盖：有 `map` 子命令的脚本必须有 `BOUNDARY`，反之亦然（1:1，不是「大部分有」）。
2. 形状：至少 2 条、无 markdown 粗体、无裸「盲区」、每条 8~300 字符、同工具不重复。
3. 接线：`BOUNDARY` 定义了就得被引用，且引用它的函数得是输出函数（名字含
   map / render / check / text / out）——否则等于写在注释里。另外**一个工具只许有一套
   边界措辞**：`"边界：` 不许出现在没引用 `BOUNDARY` 的函数里。v5.126.0 给 `pid_check`
   补 `map` 的边界段时，`render()` 里原来那三行自写的还留着，同一个工具两个子命令
   各说一套——过两个月必然有一处过期而另一处没人改。
4. 不许带一半：`map` 输出里出现的条目数只能是 0 或全部。带 3 条漏 5 条比一条
   不带更坏，因为读者会以为那就是全部。
5. 不编造：点到的 `.py` 工具名必须真实存在，判据码必须在 references 全库里找得到。
6. 机器可读路径不缩水：`--json` 输出若是结论对象，必须带 `boundary`——文本说「我到哪儿为止」、
   JSON 不说的那种工具，下游（尤其 agent）会把「没报问题」直接当结论。
7. 页里也得有：`SKILL.md` 索引把工具指向哪一页，那一页就得有「边界 / 不判」小节，且不是空壳。
   工具输出说完就断、页里查不到，模型读页时照样拿不到范围。

取条目走**运行时**的 `mod.BOUNDARY` 而不是 AST：有一批工具的条目是 f-string
（`f"指令库占约 {LIB_EPOS_BYTES} 字节…"`），`ast.literal_eval` 直接抛
`ValueError: malformed node`——用 AST 就只能把这些工具整条跳过，而跳过恰恰
是「看起来全过」的那种假绿。

跑法：python tests/test_boundary_decl.py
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
import contextlib
import importlib
import inspect
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
REFS = ROOT / "references"
sys.path.insert(0, str(SCRIPTS))

PASS = 0
FAIL = 0

# 两种注册形态都算：`sub.add_parser("map")`，以及 `for name, _ in (("map", …), …)`
# 这种循环注册。**只认第一种会漏掉 `modbus_map`**——它的 map 是在
# `for name, help_text in (("map", "只出映射表"), ("check", "映射 + 核对"))` 里注册的，
# 静态正则看不见，于是它「有 map 却没 BOUNDARY」这件事一直没被查出来（v5.168.0 咬到）。
MAP_PARSER_RE = re.compile(r'add_parser\(\s*"map"|\(\s*"map"\s*,')
CODE_RE = re.compile(r"\b([A-Z]{1,3}\d{1,2})\b")
PY_RE = re.compile(r"\b([a-z0-9_]+\.py)\b")
OUT_FN_RE = re.compile(r"(map|render|check|text|out)", re.I)

# v5.126.0 逐个补上 BOUNDARY 的 11 个工具。它们把边界段放在 `map` 末尾，
# 其余工具放在 `check` 的 render 里——两种都合法，但这一批必须在 map 里看得到。
V1260 = ("analog_cfg_check", "clock_check", "conn_budget", "doc_number_check",
         "exit_contract_check", "help_check", "hsc_freq_check", "hsc_check",
         "io_map", "json_contract_check", "pid_check")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def render_fn(mod):
    return getattr(mod, "render_map", None) or getattr(mod, "_map_text", None)


def render_out(mod) -> str | None:
    """无参调 map 渲染函数拿输出；需要参数的工具返回 None（只做静态检查）。"""
    fn = render_fn(mod)
    if fn is None:
        return None
    need = [p for p in inspect.signature(fn).parameters.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    if need:
        return None
    return quiet(fn)


def dumps_dicts(src: str) -> list[tuple[int, bool]]:
    """所有「第一参数是 dict 字面量」的 json.dumps 调用 → (行号, 是否带 boundary)。

    只认 dict：`--json` 输出是数组的那些子命令（如 `json_contract_check scan --json`
    直接 dump 一个行列表）加 boundary 就得改形状，那是破坏性变更，不在此列。
    """
    out = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if not (isinstance(f, ast.Attribute) and f.attr == "dumps" and node.args):
            continue
        d = node.args[0]
        if not isinstance(d, ast.Dict):
            continue
        out.append((node.lineno,
                    any(isinstance(k, ast.Constant) and k.value == "boundary" for k in d.keys)))
    return out


def fn_segments(src: str) -> list[tuple[str, str]]:
    """(函数名, 函数体源码) 列表；用来找「同一个工具里第二套边界」。"""
    lines = src.split("\n")
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, "\n".join(lines[node.lineno - 1:node.end_lineno])))
    return out


def fns_with_bd(src: str) -> list[str]:
    """源码里哪些函数体内引用了 BOUNDARY（赋值那一处不算）。"""
    tree = ast.parse(src)
    lines = src.split("\n")
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = "\n".join(lines[node.lineno - 1:node.end_lineno])
        if "BOUNDARY" in seg:
            out.append(node.name)
    return out


def main() -> int:
    srcs = {p.name: p.read_text(encoding="utf-8") for p in sorted(SCRIPTS.glob("*.py"))}
    map_names = {n for n, s in srcs.items() if MAP_PARSER_RE.search(s)}
    mods = {n: quiet(importlib.import_module, n[:-3]) for n in srcs}
    bd = {n: list(m.BOUNDARY) for n, m in mods.items()
          if isinstance(getattr(m, "BOUNDARY", None), (list, tuple))}

    # ---------------------------------------------------------------- 1 覆盖
    print("== 1 覆盖：有 map 就得有 BOUNDARY ==")
    check("有 map 子命令的脚本数 ≥ 90（正则没失效）", len(map_names) >= 90, str(len(map_names)))
    check("有 map 但没 BOUNDARY 的一个都没有",
          not (map_names - set(bd)), f"缺：{sorted(map_names - set(bd))}")
    check("有 BOUNDARY 但没 map 的一个都没有",
          not (set(bd) - map_names), f"多：{sorted(set(bd) - map_names)}")
    check("两个集合完全相等", set(bd) == map_names,
          f"{len(bd)} 个 BOUNDARY vs {len(map_names)} 个 map")
    # 页里那个「N 个工具 1:1」是子集口径，doc_number_check 不判（判子集必然误报），
    # 所以由管这个集合的测试自己钉住——不然它会像 95 那样一直躺着。
    _ac = (ROOT / "references" / "acceptance-checklist.md").read_text(encoding="utf-8")
    check("验收清单里「N 个工具 1:1」的 N == 现算",
          f"，{len(map_names)} 个工具 1:1" in _ac,
          f"页里找不到「，{len(map_names)} 个工具 1:1」")

    # ------------------------------------------- 1b dict 输出就得带 boundary
    # 第 144 条验收清单讲的坑：文本末尾那段「到哪儿为止」是给人看的，`--json` 是给
    # 下游读的——JSON 里不说的那种工具，agent 会把「findings 为空」直接当结论。
    #
    # 上面第 1 节只管「有 `BOUNDARY` 就得带」，管不了「有 findings 却根本没有
    # `BOUNDARY`」。后者是更大的口子：全包 17 个工具既没 `map` 也没 `BOUNDARY`，
    # 其中一批照样 `json.dumps({...})` 输出 findings。
    print()
    print("== 1b 覆盖：dict 形状的 --json 必须带 boundary ==")
    # 已知欠账。v5.167.0 开张时 12 条，v5.169.0 清零——**口子现在关着**：
    # 这个字典必须为空。以后再有「输出 dict 却没边界」的工具，直接红，不许再挂账。
    #
    # 为什么当初允许欠着：每条边界都得从官方页或源码约定里抽，写错比不写更坏，
    # 所以一批一批补、不为了清零硬凑。为什么现在必须清零：挂账清单本身就是
    # 「以后再说」的许可证，攒到十几条就没人看了（12 条时已经没人看）。
    PENDING_BOUNDARY: dict[str, str] = {}
    _dict_out = {n for n, s in srcs.items() if "json.dumps({" in s}
    _no_bd = sorted(_dict_out - set(bd) - set(PENDING_BOUNDARY))
    check("dict 形状的 --json 输出都带 boundary（欠账之外一个不剩）",
          not _no_bd, f"没带也没登记：{_no_bd}")
    check("欠账清单里的工具确实还没带（补完了要从清单里删）",
          all(n in srcs and "boundary" not in srcs[n].lower()
              for n in PENDING_BOUNDARY),
          str([n for n in PENDING_BOUNDARY
               if n in srcs and "boundary" in srcs[n].lower()]))
    check("欠账清单每个都写了理由（不是光列名字）",
          all(isinstance(v, str) and len(v) >= 6 for v in PENDING_BOUNDARY.values()))
    check("欠账清单已经清零（口子关着，不再挂账）",
          not PENDING_BOUNDARY, str(sorted(PENDING_BOUNDARY)))

    # ---------------------------------------------------------------- 2 形状
    print()
    print("== 2 形状：说人话、不带排版 ==")
    thin = [(n, len(it)) for n, it in bd.items() if len(it) < 2]
    check("每个工具的 BOUNDARY 至少 2 条", not thin, str(thin))
    bad_bold = [(n, x[:24]) for n, it in bd.items() for x in it if "**" in x]
    check("BOUNDARY 里没有 markdown 粗体", not bad_bold, str(bad_bold[:3]))
    bad_blind = [(n, x[:24]) for n, it in bd.items() for x in it if "盲区" in x]
    check("BOUNDARY 里没有裸「盲区」二字", not bad_blind, str(bad_blind[:3]))
    bad_len = [(n, len(x)) for n, it in bd.items() for x in it if not 8 <= len(x) <= 300]
    check("每条 8~300 字符（终端一行放得下）", not bad_len, str(bad_len[:5]))
    dup = [n for n, it in bd.items() if len(set(it)) != len(it)]
    check("同一工具里没有重复条目", not dup, str(dup[:5]))
    empty = [(n, i) for n, it in bd.items() for i, x in enumerate(it) if not x.strip()]
    check("没有空条目", not empty, str(empty[:5]))

    # ---------------------------------------------------------------- 3 接线
    print()
    print("== 3 接线：定义了就得被输出函数用上 ==")
    unused = [n for n, s in srcs.items() if s.count("BOUNDARY") < 2 and n in bd]
    check("BOUNDARY 出现了就至少被引用一次", not unused, str(unused[:5]))
    nowhere = [n for n in bd if not any(OUT_FN_RE.search(f) for f in fns_with_bd(srcs[n]))]
    check("引用它的函数里至少有一个是输出函数（map/render/check/text）",
          not nowhere, str(nowhere[:5]))

    # 一个工具里不许有两套边界措辞：v5.126.0 给 pid_check 补 map 边界段时，
    # render() 里原来那三行自写的边界还留着——同一个工具两个子命令各说一套，
    # 过两个月必然有一处过期而另一处没人改。
    two = []
    for n in bd:
        for fname, seg in fn_segments(srcs[n]):
            if '"边界：' in seg and "BOUNDARY" not in seg:
                two.append((n, fname))
    check("没有工具同时用 BOUNDARY 和自写边界（一个工具只留一套措辞）",
          not two, str(two[:5]))

    # ---------------------------------------------------------------- 4 不许带一半
    print()
    print("== 4 不许带一半：map 里要么全带要么不带 ==")
    outs, skipped = {}, []
    for n in sorted(bd):
        o = render_out(mods[n])
        if o is None:
            skipped.append(n)
        else:
            outs[n] = o
    check("无参能跑的 map 渲染函数 ≥ 85 个（动态检查没空转）", len(outs) >= 85,
          f"{len(outs)} 个，跳过 {skipped}")
    half = []
    for n, o in outs.items():
        k = sum(1 for x in bd[n] if x in o)
        if k not in (0, len(bd[n])):
            half.append((n, k, len(bd[n])))
    check("map 输出里没有「带一半」的边界段", not half, str(half[:5]))
    carry = sorted(n for n, o in outs.items() if all(x in o for x in bd[n]))
    check("map 真带出全部条目的工具 ≥ 20 个", len(carry) >= 20, str(len(carry)))
    miss = sorted(n for n in V1260 if n != "io_map" and n + ".py" not in carry)
    check("v5.126.0 补的 10 个无参工具都在 map 里带出了全部条目", not miss, str(miss))

    # io_map 的 map 要一张组态表才跑得动：给最小表实跑一遍，别让它靠静态检查混过去
    cfg = Path(tempfile.mkdtemp()) / "io.csv"
    cfg.write_text("位置,类型,型号,数字量输入,数字量输出,模拟量输入,模拟量输出,"
                   "起始I,起始Q,起始AI,起始AQ\n"
                   "cpu,CPU,ST20,12,8,,,I0.0,Q0.0,,\n", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        mods["io_map.py"].main(["map", str(cfg)])
    o = buf.getvalue()
    check("io_map 的 map（要组态表）也带出了全部条目",
          all(x in o for x in bd["io_map.py"]),
          str([x[:24] for x in bd["io_map.py"] if x not in o]))
    check("io_map 的边界段在输出末尾",
          o.rstrip("\n").endswith("  · " + bd["io_map.py"][-1]))
    tail = [n for n in V1260 if n + ".py" in outs
            and not outs[n + ".py"].rstrip("\n").endswith("  · " + bd[n + ".py"][-1])]
    check("这 11 个的边界段在输出末尾（不是埋在中段）", not tail, str(tail))

    # ---------------------------------------------------------------- 4b JSON 也带
    print()
    print("== 4b 机器可读路径不许比人读路径少信息 ==")
    miss_json = [(n, ln) for n in bd for ln, ok in dumps_dicts(srcs[n]) if not ok]
    check("dict 形状的 `--json` 输出都带 boundary", not miss_json, str(miss_json[:5]))
    n_json = sum(len(dumps_dicts(srcs[n])) for n in bd)
    check("dict 形状的 `--json` 调用点 ≥ 100（判据没空转）", n_json >= 100, str(n_json))
    # v5.190.0：验收清单第 144 条原来写「静态核 42 个调用点」，实测早就是 125。
    # 这个数 `doc_number_check` 管不到——它只认「N 个脚本/回归/判定类/工具类」，
    # 「N 个调用点」是子集口径，没有门禁看着，于是从 42 一路涨到 125 没人报。
    # 数就在这儿现算，页里那个必须跟着走。
    check("验收清单里「静态核 N 个调用点」的 N == 现算",
          f"静态核 {n_json} 个调用点" in _ac,
          f"页里找不到「静态核 {n_json} 个调用点」")

    cfg2 = Path(tempfile.mkdtemp()) / "pid.csv"
    cfg2.write_text("loop,ts,ti,td,kc,pv,sp,out,enable\n"
                    "0,1.0s,10,0,1.0,0~27648,0~100,0~27648,SM0.0\n", encoding="utf-8")
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        mods["pid_check.py"].main(["check", str(cfg2), "--json"])
    j = json.loads(buf2.getvalue())
    check("pid_check 的 `--json` 真的带出 boundary 且等于 BOUNDARY",
          j.get("boundary") == bd["pid_check.py"], str(list(j))[:80])

    # ---------------------------------------------------------------- 4c 页里也得有
    print()
    print("== 4c 页里也得说清到哪儿为止 ==")
    # v5.139.0 起工具索引在 references/tool-index.md（SKILL.md 只留处方与铁律）
    skill = (ROOT / "references" / "tool-index.md").read_text(encoding="utf-8")
    idx = re.findall(r"^\| `([a-z0-9_]+\.py)` \|[^|]*\| `references/([a-z0-9\-]+\.md)` \|$",
                     skill, re.M)
    refs_txt = {q.name: q.read_text(encoding="utf-8") for q in REFS.glob("*.md")}
    pairs = [(t, pg) for t, pg in idx if t in bd]
    check("工具索引里能映射到页的工具 ≥ 90（表没解析失效）",
          len(pairs) >= 90, str(len(pairs)))

    def section_body(text: str) -> str | None:
        """二级标题里带「边界 / 不判 / 盲区 / 局限」的那一节正文。

        只认 `## `（两级）：`### 第 4 路（Q0.2）的盲区` 这种讲某一个通道的小标题
        不是「这一页到哪儿为止」的声明——pto-check.md 就靠这种小标题骗过了一轮扫描。
        """
        m = re.search(r"^## [^\n]*(?:边界|不判|盲区|局限)[^\n]*\n(.*?)(?=^## |\Z)",
                      text, re.S | re.M)
        return m.group(1) if m else None

    no_sec = sorted({pg for _, pg in pairs if section_body(refs_txt.get(pg, "")) is None})
    check("有 BOUNDARY 的工具，其索引页都有「边界 / 不判」小节", not no_sec, str(no_sec))

    # 那一节不能是空壳：至少 2 条（列表项或表格行都算）
    thin = []
    for pg in sorted({pg for _, pg in pairs}):
        body = section_body(refs_txt.get(pg, ""))
        if body is None:
            continue
        # 条目形态三种都算：`- ` / `* ` 列表、`| ` 表格、`1. ` 编号列表；
        # 剩下的按「非空行」兜底，免得把写成段落的边界判成空壳
        n = sum(1 for l in body.split("\n")
                if l.startswith(("- ", "* ", "| ")) or re.match(r"^\d+\. ", l))
        n = max(n, sum(1 for l in body.split("\n") if l.strip()))
        if n < 3:
            thin.append((pg, n))
    check("那一节至少有 3 行内容（不是只写一句「详见工具」）", not thin, str(thin[:5]))

    # ---------------------------------------------------------------- 5 不编造
    print()
    print("== 5 不编造：工具名与判据码都有出处 ==")
    all_ref = "\n".join(p.read_text(encoding="utf-8") for p in REFS.glob("*.md"))
    real_py = {p.name for p in SCRIPTS.glob("*.py")} | {p.name for p in (ROOT / "tests").glob("*.py")}
    named_py = {t for it in bd.values() for x in it for t in PY_RE.findall(x)}
    check("BOUNDARY 点到的 .py 都真实存在（scripts/ 或 tests/ 下）", named_py <= real_py,
          f"不存在：{sorted(named_py - real_py)}")
    codes = {c for it in bd.values() for x in it for c in CODE_RE.findall(x)}
    check("BOUNDARY 至少点到 8 个判据码（不是全写成散文）", len(codes) >= 8, str(sorted(codes)))
    ghost = sorted(c for c in codes if c not in all_ref)
    check("点到的判据码在 references 全库里都找得到", not ghost, f"找不到：{ghost}")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
