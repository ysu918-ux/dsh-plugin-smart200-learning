#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_simulators.py —— 教学仿真器页的「硬边界」必须覆盖表里每个项目（纯离线）。

为什么值得单做一个：这一页是用户最容易踩坑的地方——仿真器打不开 `.smart`、
跑不了真工程，可它自己不会说。用户按页里写的「能吃 AWL 子集」去试，
一试就废在「打不开工程」上。页里的「硬边界」那段就是干这个的：
① 通用教学仿真器不是 SMART 仿真器；② `SIM7-200` 是唯一吃导出 AWL 的，
但只覆盖指令子集。**表里多一个项目而硬边界没归类，用户就会自己去猜它属于哪类。**

写这个测试时立刻抓到一处结构缺陷：页里有两个「## 七、」——「七、工具入口」
与「七、唯一吃真实 AWL 导出的开源模拟器」。按 §七 找会撞两处，页内两处
「（见 §七）」也指不清。本版改成 §八 并同步那两处引用。

这一页同样是「纯文档孤岛」，没有工具读它。

钉八类事：

1. 标题带核实日期，页内所有日期都合法且不晚于今天——写个未来日期，等于把
   「什么时候核过」说成假的。
2. 小节序号连续不重（一、二、三…），中文数字与出现顺序对得上。
3. 页内「（见 §N）」指向的小节真实存在——改号时漏掉引用，读者按 §N 找不到。
4. 能力表在、项目名唯一。
5. 每个项目的「与 Smart200 关系」非空且带限定词（不/非/只/仅/无/概念/子集）——
   这一列是用户判断「能不能拿它练 SMART」的唯一依据，写个 ✅ 等于没写。
6. 表里每个项目都在「硬边界」段里被归过类——这是本页存在的理由。
7. 硬边界里点到的项目都在表里（反向，防止写了项目但表里没有）。
8. 「不认 `.smart`」这句边界必须出现——用户最常踩的坑就是拿仿真器开真工程。

另钉三条：

9. `SIM7-200` 的指令清单非空、每条都是合法助记符、不少于 10 条（清单是
   「子集」这个说法的唯一依据，空着就成了一面之词）。
10. 表格与 §八 对 `SIM7-200` 的定性一致（两边都说「子集」）。
11. 每个项目的 `owner/repo` 至少出现两次（表格一次 + 链接或正文一次）——
    只在表格里点个名字、不给仓库地址，用户找不到。

跑法：python tests/test_simulators.py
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


import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "references" / "simulators.md"

PASS = 0
FAIL = 0

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
# 「与 Smart200 关系」这一列必须带的限定词。只要求有一个，不要求是哪个——
# 措辞可以改，但「不兼容 / 只写 1200 / 概念教学 / 子集」这层意思不能丢。
QUALIFIERS = ("不", "非", "只", "仅", "无", "概念", "子集")
MIN_INSTR = 10


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def cn2int(s: str) -> int | None:
    if s in CN_NUM:
        return CN_NUM[s]
    if len(s) == 2 and s[0] == "十" and s[1] in CN_NUM:
        return 10 + CN_NUM[s[1]]
    if len(s) == 2 and s[0] in CN_NUM and s[1] == "十":
        return CN_NUM[s[0]] * 10
    return None


def table_rows(text: str) -> list[list[str]]:
    """能力表：以 `| \\`owner/repo\\` ` 开头的行。"""
    rows: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("| `"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def main() -> int:
    page = PAGE.read_bytes().decode("utf-8")

    # ---------------------------------------------------------------- 1 日期
    print("== 1 日期都合法、不晚于今天 ==")
    m = re.search(r"^# .*?（(\d{4}-\d{2}-\d{2})", page, re.M)
    check("标题带核实日期", m is not None, "标题里没找到 YYYY-MM-DD")
    today = dt.date.today()
    bad_date: list[str] = []
    for s in re.findall(r"\d{4}-\d{2}-\d{2}", page):
        try:
            d = dt.date.fromisoformat(s)
        except ValueError:
            bad_date.append(f"{s} 不是合法日期")
            continue
        if d > today:
            bad_date.append(f"{s} 晚于今天 {today}")
    check("页内日期都合法且不晚于今天", not bad_date, "；".join(bad_date[:4]))

    # ---------------------------------------------------------------- 2 小节序号
    print()
    print("== 2 小节序号连续不重 ==")
    heads = re.findall(r"^## ([一二三四五六七八九十]+)、", page, re.M)
    nums = [cn2int(h) for h in heads]
    check("每个小节都以中文序号开头", all(x is not None for x in nums),
          f"认不出 {[h for h, x in zip(heads, nums) if x is None]}")
    want = list(range(1, len(nums) + 1))
    check(f"序号是 1..{len(nums)} 且不重", nums == want,
          f"实际 {nums}")

    # ---------------------------------------------------------------- 3 页内 §N
    print()
    print("== 3 页内「见 §N」指得到 ==")
    refs = re.findall(r"（见 §([一二三四五六七八九十]+)）", page)
    ghost = [r for r in refs if cn2int(r) not in set(nums)]
    check("「见 §N」都指向存在的小节", not ghost, f"指不到 {ghost}")

    # ---------------------------------------------------------------- 4 表格
    print()
    print("== 4 能力表在、项目名唯一 ==")
    rows = table_rows(page)
    check("有能力对照表", bool(rows), "没解析到行")
    names = [r[0].strip("`") for r in rows]
    dup = sorted({x for x in names if names.count(x) > 1})
    check("项目名不重复", not dup, f"重复 {dup}")

    # ---------------------------------------------------------------- 5 关系列表态
    print()
    print("== 5 「与 Smart200 关系」必须表态 ==")
    vague = [r[0] for r in rows
             if len(r[-1]) < 6 or not any(q in r[-1] for q in QUALIFIERS)]
    check("每行都带了限定词（不 / 非 / 只 / 仅 / 无 / 概念 / 子集）",
          not vague, f"含糊 {vague}")

    # ---------------------------------------------------------------- 6 硬边界归类
    print()
    print("== 6 表里每个项目都在硬边界里归过类 ==")
    m = re.search(r"硬边界.*?(?=^## )", page, re.S | re.M)
    hb = m.group(0) if m else ""
    check("有「硬边界」段", bool(hb), "没找到")
    unclassified = []
    for n in names:
        repo = n.split("/")[-1].lower()
        if repo not in hb.lower():
            unclassified.append(n)
    check("硬边界覆盖表里全部项目", not unclassified,
          f"没归类 {unclassified}")

    # ---------------------------------------------------------------- 7 反向
    print()
    print("== 7 硬边界点到的项目都在表里 ==")
    lowered = [n.lower() for n in names]
    orphan = [k for k in ("ladderlab", "open-industry-project", "protoforge", "sim7-200")
              if k in hb.lower() and not any(k in n for n in lowered)]
    check("硬边界没有点了但表里没有的项目", not orphan, f"表里缺 {orphan}")

    # ---------------------------------------------------------------- 8 不认 .smart
    print()
    print("== 8 「不认 .smart」这句必须在 ==")
    # 必须同一行里既有「不认」又有 `.smart`。早先写成「全页有这两个词」，
    # 结果删掉那条边界照样绿——「不打开 .smart 工程」和「不认」分散在两行，
    # 凑一起也算过。判据要落在同一句话上。
    same_line = [ln for ln in page.splitlines() if "不认" in ln and ".smart" in ln]
    check("有一句明确说「不认 .smart」", bool(same_line),
          "页里没有同一行同时出现「不认」和 `.smart`")

    # ---------------------------------------------------------------- 9 指令清单
    print()
    print("== 9 SIM7-200 的指令清单 ==")
    m = re.search(r"\*\*支持的指令子集\*\*.*?\n`([^`]+)`", page, re.S)
    instr = m.group(1).split("/") if m else []
    check("有指令清单", bool(instr), "没找到")
    check(f"指令不少于 {MIN_INSTR} 条", len(instr) >= MIN_INSTR, f"只有 {len(instr)}")
    illegal = [x for x in instr if not re.fullmatch(r"[A-Z=][A-Z0-9=]*", x)]
    check("每条都是合法助记符（大写字母 / 数字 / =）", not illegal, f"认不出 {illegal}")

    # ---------------------------------------------------------------- 10 定性一致
    print()
    print("== 10 表格与 §八 对 SIM7-200 的定性一致 ==")
    sim_rows = [r for r in rows if "SIM7-200" in r[0]]
    check("表里有 SIM7-200", len(sim_rows) == 1, f"命中 {len(sim_rows)} 行")
    if sim_rows:
        body = page[page.index("## 八、"):] if "## 八、" in page else ""
        check("两边都说是「子集」", "子集" in sim_rows[0][-1] and "子集" in body,
              f"表里{'有' if '子集' in sim_rows[0][-1] else '没有'}"
              f" / 正文{'有' if '子集' in body else '没有'}")

    # ---------------------------------------------------------------- 11 owner/repo
    print()
    print("== 11 每个项目都给得到仓库地址 ==")
    thin = [n for n in names if page.lower().count(n.lower()) < 2]
    check("每个 owner/repo 至少出现两次（表格 + 链接或正文）", not thin,
          f"只出现一次 {thin}")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
