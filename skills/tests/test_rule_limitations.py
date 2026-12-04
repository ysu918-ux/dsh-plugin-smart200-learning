#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_rule_limitations.py —— 规则限制清单必须跟着 lint 规则表走（纯离线）。

为什么值得单做一个：`references/rule-limitations.md` 是铁律第 14 条
（「规则不报警不等于程序没问题」）的落地页——每条 lint 规则「抓什么 / 不抓什么」
都写在这里。它和 `scripts/rules.json` 是两份独立的清单，`rules.json` 加一条规则、
这一页没加，用户就会以为新规则没有盲区，而工具的输出一个字都不会提。

这一页同样是「纯文档孤岛」：没有工具读它。v5.131.0 给 `hard-rules.md` 补了看守
（`tests/test_hard_rules.py`），这一版按同一套路补第二页。

写这个测试时立刻抓到两处过期数字：`evidence-ledger.md` 与
`static-check-prototype.md` 都写着「16 条规则」，而 `rules.json` 早已是 18 条。
本版修了前者（台账页该反映当前状态），后者是 4.4.0 的原型记录、保留历史说法
并注明现状。

钉九类事：

1. 页面在，标题带版本号，且那个版本号在 `CHANGELOG.md` 里真实存在——手写一个
   不存在的版本号，等于把「什么时候核过」这件事说成假的。
   v5.137.0 起判定方式改了：标题写的是 4.8.0，而 4.8.0 已经归档到包外，
   包里不再有 `## [4.8.0]` 这个标题。CHANGELOG 末尾因此留了一份**归档版本号
   清单**，这条改成「版本号在本文件里出现过（带边界，不能是 14.8.0 的一部分）」。
   这样校验不依赖包外文件，编一个 9.9.9 仍然过不去。
2. 「逐条限制」表在，行数等于 `rules.json` 的规则数。
3. 两边的规则号集合双向相同：`rules.json` 有而表里没有 → 新规则没有边界说明；
   表里有而 `rules.json` 没有 → 写了条已删的规则。
4. 规则号不许重复。
5. 「抓什么」「不抓什么」两栏都不许空、不许敷衍（各 ≥ 8 字符）。
6. 「不抓什么」不许整列雷同——18 行抄同一句「见官方手册」就满足了 5，但等于没写。
7. 全局限制五条齐全（无流分析 / 逐块检查 / 只看文本 / 不是官方编译 / 未知不等于安全）。
   这五条是这一页的骨架，少一条用户就会高估工具。
8. 待验证候选一节点到的规则号必须真实存在（不许写一条不存在的规则当候选）。
9. 别处文档指向本页时说的「N 条规则」必须等于当前规则数——这是最容易过期的一类数字。

另钉三条：

10. 本页必须被 `SKILL.md` 与 `references/hard-rules.md` 引用——铁律第 14 条把读者
    指到这里，指不到就是断的。
11. 本页「符号表体检」一节写的码集必须等于 `symbol_audit.py` 的 `CHECK_CODES`。
12. `rules.json` 每条规则都有 `source` 字段——本页「确定性属性」里声称「可审计」，
    声称的东西得真的有。

跑法：python tests/test_rule_limitations.py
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


import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "references" / "rule-limitations.md"
RULES = ROOT / "scripts" / "rules.json"
SKILL = ROOT / "SKILL.md"
FULL = ROOT / "references" / "hard-rules.md"
CHANGELOG = ROOT / "CHANGELOG.md"
LEDGER = ROOT / "references" / "evidence-ledger.md"
SYMBOL = ROOT / "scripts" / "symbol_audit.py"

PASS = 0
FAIL = 0

# 全局限制五条的关键词。只认关键词不认整句——措辞可以改，这五件事不能少。
GLOBAL_KEYS = ("无流分析", "逐块", "只看文本", "不是官方编译", "未知不等于安全")
# 两栏的最小长度。实测最短 11 字符（G002 的「抓什么」、I002 的「不抓什么」），
# 阈值取 8 留余量，同时挡住「无」「—」「略」这类敷衍。
CELL_MIN = 8
# 「不抓什么」去重后的行数下限比例。18 行抄同一句会掉到 1。
DISTINCT_MIN = 0.9


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def read(p: Path) -> str:
    return p.read_bytes().decode("utf-8")


def limitation_rows(text: str) -> list[list[str]]:
    """「逐条限制」那张三列表：[规则, 抓什么, 不抓什么]。"""
    m = re.search(r"^\| 规则 \| 抓什么 \| 不抓什么 \|\s*$(.*?)(?=^## |\Z)",
                  text, re.S | re.M)
    if not m:
        return []
    rows: list[list[str]] = []
    for line in m.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("---", "规则"):
            continue
        rows.append(cells)
    return rows


def section(text: str, head: str) -> str:
    """取某个二级标题下的一节正文（到下一个二级标题为止）。"""
    m = re.search(rf"^## {re.escape(head)}.*?$(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def known_versions(text: str) -> set:
    """CHANGELOG 里「算数的」版本号：段落标题，加上末尾那份归档版本号清单。

    不全文搜 `\\d+\\.\\d+\\.\\d+`：本文件正文里出现过 9.9.9（那是 5.131.0 记的一条
    变异测试，故意把标题版本号编成 9.9.9 看能不能杀掉），全文搜会让编造的版本号
    直接蒙过去。只认标题与清单两处，编一个 9.9.9 仍然过不去。
    """
    out = set(re.findall(r"^## \[(\d+\.\d+\.\d+)\]", text, re.M))
    m = re.search(r"^已归档的 \d+ 个版本[^\r\n]*?：([^\r\n]*)", text, re.M)
    if m:
        out |= set(re.findall(r"\d+\.\d+\.\d+", m.group(1)))
    return out


def main() -> int:
    page = read(PAGE)
    skill = read(SKILL)
    full = read(FULL)
    changelog = read(CHANGELOG)
    ledger = read(LEDGER)

    data = json.loads(read(RULES))
    rules = data["rules"]
    ids = [r["id"] for r in rules]
    n = len(rules)

    # ---------------------------------------------------------------- 1 标题版本
    print("== 1 标题版本号是真的 ==")
    m = re.search(r"^# .*?（(\d+\.\d+\.\d+)）", page, re.M)
    ver = m.group(1) if m else None
    check("标题带版本号", ver is not None, "标题里没找到（x.y.z）")
    # 不锚 `## [{ver}]`：5.117.0 及更早的段落已归档到包外，4.8.0 只在 CHANGELOG
    # 末尾的归档清单里出现。清单留在包内，校验就不依赖包外文件。
    check("版本号在 CHANGELOG 里存在", bool(ver) and ver in known_versions(changelog),
          f"{ver} 不在 CHANGELOG（当前段与归档清单里都没有）")

    # ---------------------------------------------------------------- 2 表在、行数对
    print()
    print("== 2 逐条限制表的行数 ==")
    rows = limitation_rows(page)
    check("有「逐条限制」表", bool(rows), "没解析到行")
    check("行数等于 rules.json 的规则数", len(rows) == n, f"表 {len(rows)} / json {n}")

    # ---------------------------------------------------------------- 3 集合双向相同
    print()
    print("== 3 规则号集合双向相同 ==")
    table_ids = [r[0] for r in rows]
    check("rules.json 的规则都在表里（新规则必须有边界说明）",
          not (set(ids) - set(table_ids)), f"表里缺 {sorted(set(ids) - set(table_ids))}")
    check("表里的规则都在 rules.json 里（没有已删规则的残留）",
          not (set(table_ids) - set(ids)), f"json 里缺 {sorted(set(table_ids) - set(ids))}")

    # ---------------------------------------------------------------- 4 不重号
    print()
    print("== 4 规则号不重复 ==")
    dup = sorted({x for x in table_ids if table_ids.count(x) > 1})
    check("表里没有重复规则号", not dup, f"重复 {dup}")

    # ---------------------------------------------------------------- 5 两栏都不空
    print()
    print("== 5 两栏都不许空、不许敷衍 ==")
    short_catch = [f"{r[0]}「{r[1]}」" for r in rows if len(r[1]) < CELL_MIN]
    short_miss = [f"{r[0]}「{r[2]}」" for r in rows if len(r[2]) < CELL_MIN]
    check(f"每条「抓什么」≥ {CELL_MIN} 字符", not short_catch, "；".join(short_catch[:4]))
    check(f"每条「不抓什么」≥ {CELL_MIN} 字符", not short_miss, "；".join(short_miss[:4]))

    # ---------------------------------------------------------------- 6 不抓栏不许雷同
    print()
    print("== 6 「不抓什么」不许整列雷同 ==")
    distinct = len({r[2] for r in rows})
    need = int(len(rows) * DISTINCT_MIN)
    check(f"「不抓什么」去重后不少于 {need} 行", distinct >= need,
          f"只有 {distinct} 种写法 / {len(rows)} 行")

    # ---------------------------------------------------------------- 7 全局限制五条
    print()
    print("== 7 全局限制五条齐全 ==")
    glob = section(page, "一、全局限制")
    missing = [k for k in GLOBAL_KEYS if k not in glob]
    check("全局限制五条都在", not missing, f"缺 {missing}")

    # ---------------------------------------------------------------- 8 待验证候选
    print()
    print("== 8 待验证候选里点到的规则号都真实存在 ==")
    cand = section(page, "四、待验证候选")
    check("有「待验证候选」一节", bool(cand.strip()), "没解析到")
    ghost = sorted({x for x in re.findall(r"[TCIGM]\d{3}", cand)} - set(ids))
    check("候选里没有不存在的规则号", not ghost, f"不存在的 {ghost}")

    # ---------------------------------------------------------------- 9 指向本页的数字
    print()
    print("== 9 指向本页的「N 条规则」等于当前数 ==")
    # 只判「当前值」的两种写法：紧跟文件名的「（N 条规则」与「现为 N 条」。
    # 「当时 N 条」「本版 N 条」是历史叙述，不判——把历史改成今天的数才是造假。
    stale: list[str] = []
    for name, text in (("evidence-ledger.md", ledger), ("SKILL.md", skill)):
        for mm in re.finditer(r"rule-limitations\.md[^\n]{0,60}", text):
            seg = mm.group(0)
            for pat in (r"（(\d+) 条规则", r"现为 (\d+) 条"):
                for num in re.findall(pat, seg):
                    if int(num) != n:
                        stale.append(f"{name} 写 {num} 条")
    check(f"指向本页的当前规则数都是 {n}", not stale, "；".join(stale[:4]))

    # ---------------------------------------------------------------- 10 被引用
    print()
    print("== 10 本页找得到 ==")
    check("SKILL.md 引用本页", "rule-limitations.md" in skill, "入口没指过来")
    check("hard-rules.md 第 14 条引用本页", "rule-limitations.md" in full, "铁律页没指过来")

    # ---------------------------------------------------------------- 11 S1–S6
    print()
    print("== 11 符号表体检的码集与工具一致 ==")
    spec = importlib.util.spec_from_file_location("symbol_audit", SYMBOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    codes = set(mod.CHECK_CODES)
    # 页面上的码集有两种写法：逐个带反引号（`S2`）或整段区间（S1–S6）。两种都收，
    # 不收区间就得逼着页面把 6 个码逐个列一遍，那是为判据改文档。
    sym = section(page, "符号表体检")
    page_codes = {f"S{i}" for i in range(1, 10) if f"`S{i}`" in sym}
    for a, b in re.findall(r"S(\d)\s*[–\-]\s*S(\d)", sym):
        page_codes |= {f"S{i}" for i in range(int(a), int(b) + 1)}
    check("本页点到的 S 码都在工具里", page_codes <= codes,
          f"多出 {sorted(page_codes - codes)}")
    check("工具发的 S 码都在本页覆盖到", codes <= page_codes,
          f"本页没提 {sorted(codes - page_codes)}")

    # ---------------------------------------------------------------- 12 每条有 source
    print()
    print("== 12 rules.json 每条规则都有 source ==")
    no_src = [r["id"] for r in rules if not str(r.get("source", "")).strip()]
    check("每条规则都有 source 字段", not no_src, f"缺 {no_src}")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
