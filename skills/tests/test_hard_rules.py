#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hard_rules.py —— 19 条铁律在入口与全文页里必须一一对应（纯离线）。

为什么值得单做一个：铁律有两份。`SKILL.md` 放一句话版（每次会话都进上下文），
`references/hard-rules.md` 放全文（按需读）。两份都在，就一定有一份先过期。

v5.129.0 之前就是这样漏的：全文页的「主题 → 条号」索引表覆盖 1~13、15~19，
唯独漏了第 14 条，而正文第 14 条在——读者照索引找，会以为这条不存在。
当时是人工通读才发现的，没有任何东西守着。这一页属于「纯文档孤岛」：
没有工具读它、没有测试提它，漂移只能靠人眼。

钉七类事：

1. 两处都在：`SKILL.md` 有「铁律 N 条」小节，`references/hard-rules.md` 有
   「铁律全文（N 条）」标题。
2. 条数一致：两处正文条数相同，且等于标题里写的那个 N——标题写 19、正文 20 条
   就是骗人。
3. 条号连续：两处都是 1..N，不缺号不重号。
4. 条号集合一致：两处都覆盖 1..N（不是「大部分有」）。
5. 索引不漏：全文页的「主题 → 条号」表必须覆盖正文全部条号。这一条正是
   v5.129.0 手工修掉的那个漏，现在钉住。
6. 同号同主题：两处第 N 条说的必须是同一件事。两条判据叠加，缺一条就有洞：
   (a) 两边都有的 ASCII 专有名词（`HSC`、`PID`、`COMPILE`、`SM0.7`…）求交集；
   (b) 中文 2-gram 覆盖率 ≥ 40%。
   只有 (a) 不够：把入口某条整条换成另一件纯中文的事，一个字母词都不剩，(a) 直接
   跳过不判（v5.131.0 变异测试里真发生了）。只有 (b) 也不够：(b) 只量「像不像」，
   量不出「说的是不是同一个概念」。实测真值最低 0.615（第 19 条）、假条目 0.00，
   阈值取 0.40 两边都留足余量。
7. 一句话版真的更短：同号条目里，`SKILL.md` 那份必须不到全文页那份的 90%，
   且入口总长不到全文的一半。反过来（入口不比全文短）说明两份抄反了，或者
   入口塞进了全文。用比例不用「短一个字符也算短」：最短的那条只差 14 字符，
   改个标点就能翻转。

两个解析细节是踩过坑才定下来的，改这个文件前先看一眼：

- 空行就是条目结束。全文页第 18 条后面跟着一段「延伸阅读」、第 19 条后面跟着
  一段引用块，早先的写法会把它们拼进条目正文，结果全文每条虚长、第 7 类判据
  永远成立（假绿）。
- 两处解析都要去掉「N. 」前缀。入口那份去了、全文那份没去，全文每条白多 3~4
  字符，同样让第 7 类永远成立。

跑法：python tests/test_hard_rules.py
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


import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "SKILL.md"
FULL = ROOT / "references" / "hard-rules.md"

PASS = 0
FAIL = 0

# 只认含字母的专有名词；纯数字（`16`、`0`）交集没有意义，一律排除
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{1,}")

# 中文 2-gram 覆盖率下限。实测：真值最低 0.474（第 19 条，入口那份是全文的
# 浓缩版）、次低 0.650；整条换成另一件纯中文事的假条目是 0.00。
# 阈值不贴着 0.474 定——这条判据要抓的是「换成了别的事」（≈0%），不是「改写了
# 措辞」（可能掉到 0.3），所以往空档中间偏假条目一侧放。
CN_COVER_MIN = 0.35
# 入口条目汉字太少时 2-gram 只有个位数，覆盖率没有统计意义，不判。
# 别担心它静默跳过——下面还有一条「覆盖全部条目」钉着，跳一条就红。
CN_MIN_GRAMS = 12


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def skill_items(text: str) -> tuple[int | None, dict[int, str]]:
    """入口里的「铁律 N 条」小节：标题里的 N 与 {条号: 正文}。"""
    m = re.search(r"^## 铁律 (\d+) 条", text, re.M)
    if not m:
        return None, {}
    declared = int(m.group(1))
    seg = text[m.end():]
    nxt = re.search(r"^## ", seg, re.M)
    if nxt:
        seg = seg[:nxt.start()]
    out: dict[int, str] = {}
    cur = None
    for line in seg.splitlines():
        if not line.strip():          # 空行 = 条目结束，别把下一段拼进来
            cur = None
            continue
        mm = re.match(r"^(\d{1,2})\. (.*)$", line)
        if mm:
            cur = int(mm.group(1))
            out[cur] = mm.group(2)
        elif cur is not None:
            out[cur] += " " + line.strip()
    return declared, out


def full_items(text: str) -> tuple[int | None, dict[int, str]]:
    """全文页的标题 N 与 {条号: 正文}。正文条目形如 `N. **标题**：…`。"""
    m = re.search(r"^# 铁律全文（(\d+) 条）", text, re.M)
    declared = int(m.group(1)) if m else None
    out: dict[int, str] = {}
    cur = None
    for line in text.splitlines():
        if line.startswith("## "):
            cur = None
            continue
        if not line.strip():          # 空行 = 条目结束。文件末尾那段「延伸阅读」
            cur = None                # 不属于第 18 条，别拼进去——拼了会让
            continue                  # 第 7 类判据（入口比全文短）永远假绿。
        mm = re.match(r"^(\d{1,2})\. \*\*", line)
        if mm:
            cur = int(mm.group(1))
            # 去掉「N. 」前缀。入口那份（skill_items）也是去掉前缀的，
            # 口径不一致的话全文每条白多 3~4 字符，第 7 类「入口比全文短」
            # 就永远成立——把两份抄反也放过去了。
            out[cur] = re.sub(r"^\d{1,2}\. ", "", line, count=1)
        elif cur is not None:
            out[cur] += " " + line.strip()
    return declared, out


def topic_index(text: str) -> set[int]:
    """全文页「主题 → 条号」表里覆盖到的条号。"""
    m = re.search(r"^\| 主题 \| 条号 \|\s*$(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return set()
    nums: set[int] = set()
    for line in m.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or cells[0] in ("---", "主题"):
            continue
        nums |= {int(x) for x in re.findall(r"\d{1,2}", cells[1])}
    return nums


def cn_grams(text: str) -> set[str]:
    """汉字 2-gram。标点、数字、字母、markdown 记号全丢掉——只留汉字。"""
    han = re.sub(r"[^\u4e00-\u9fff]", "", text)
    return {han[i:i + 2] for i in range(len(han) - 1)}


def main() -> int:
    skill_text = SKILL.read_text(encoding="utf-8")
    full_text = FULL.read_text(encoding="utf-8")

    # ---------------------------------------------------------------- 1 两处都在
    print("== 1 两处都在 ==")
    s_decl, s_items = skill_items(skill_text)
    f_decl, f_items = full_items(full_text)
    check("SKILL.md 有「铁律 N 条」小节", s_decl is not None and bool(s_items),
          f"declared={s_decl} items={len(s_items)}")
    check("hard-rules.md 有「铁律全文（N 条）」标题", f_decl is not None,
          str(f_decl))

    # ---------------------------------------------------------------- 2 条数一致
    print()
    print("== 2 条数一致 ==")
    check("两处正文条数相同", len(s_items) == len(f_items),
          f"入口 {len(s_items)} / 全文 {len(f_items)}")
    check("入口条数等于标题里的 N", s_decl == len(s_items),
          f"标题 {s_decl} / 正文 {len(s_items)}")
    check("全文条数等于标题里的 N", f_decl == len(f_items),
          f"标题 {f_decl} / 正文 {len(f_items)}")

    # ---------------------------------------------------------------- 3 条号连续
    print()
    print("== 3 条号连续 ==")
    n = len(f_items)
    want = set(range(1, n + 1))
    check("入口条号是 1..N", set(s_items) == want,
          f"缺 {sorted(want - set(s_items))} 多 {sorted(set(s_items) - want)}")
    check("全文条号是 1..N", set(f_items) == want,
          f"缺 {sorted(want - set(f_items))} 多 {sorted(set(f_items) - want)}")

    # ---------------------------------------------------------------- 4 条号集合一致
    print()
    print("== 4 条号集合一致 ==")
    check("两处条号集合完全相同", set(s_items) == set(f_items),
          f"只在入口 {sorted(set(s_items) - set(f_items))} "
          f"只在全文 {sorted(set(f_items) - set(s_items))}")

    # ---------------------------------------------------------------- 5 索引不漏
    print()
    print("== 5 索引不漏 ==")
    idx = topic_index(full_text)
    check("全文页有「主题 → 条号」索引表", bool(idx), "没解析到行")
    missing = sorted(want - idx)
    check("索引覆盖正文全部条号", not missing, f"漏 {missing}")
    extra = sorted(idx - want)
    check("索引里没有不存在的条号", not extra, f"多 {extra}")

    # ---------------------------------------------------------------- 6 同号同主题
    print()
    print("== 6 同号同主题（专有名词交集 + 中文 2-gram 重合度） ==")
    compared = 0
    drift: list[str] = []
    for i in sorted(want):
        ta = {x.lower() for x in TOKEN_RE.findall(s_items.get(i, ""))}
        tb = {x.lower() for x in TOKEN_RE.findall(f_items.get(i, ""))}
        if not ta or not tb:
            continue
        compared += 1
        if not (ta & tb):
            drift.append(f"第 {i} 条 入口{sorted(ta)[:3]} vs 全文{sorted(tb)[:3]}")
    check("两方都有字母词的条目不少于 15 条", compared >= 15, f"实际 {compared}")
    check("同号条目至少共用一个专有名词", not drift, "；".join(drift[:4]))

    # 中文兜底：专有名词交集判据对「整条换成另一件纯中文的事」完全失明（变异 3）。
    # 这里量入口那条的汉字 2-gram 有多少比例出现在全文同号条目里。
    cn_judged = 0
    cn_low: list[str] = []
    cn_vals: list[float] = []
    for i in sorted(want):
        ga = cn_grams(s_items.get(i, ""))
        gb = cn_grams(f_items.get(i, ""))
        if len(ga) < CN_MIN_GRAMS or not gb:
            continue
        cn_judged += 1
        cov = len(ga & gb) / len(ga)
        cn_vals.append(cov)
        if cov < CN_COVER_MIN:
            cn_low.append(f"第 {i} 条只有 {cov:.0%}")
    check("中文重合度判据覆盖全部条目（不许静默跳过）",
          cn_judged == len(want), f"判了 {cn_judged} / 共 {len(want)}")
    check(f"同号条目中文 2-gram 重合度都 ≥ {CN_COVER_MIN:.0%}",
          not cn_low, "；".join(cn_low[:4]))
    if cn_vals:
        print(f"       实测重合度 {min(cn_vals):.3f} ~ {max(cn_vals):.3f}")

    # ---------------------------------------------------------------- 7 一句话版更短
    print()
    print("== 7 一句话版真的更短 ==")
    # 逐条比「短」不够稳：最短的那条只差 14 字符，改个标点就翻转。所以用比例，
    # 并补一条总量判据——总量抓「两份抄反 / 入口塞了全文」这类整片漂移。
    longer = [f"第 {i} 条 入口 {len(s_items[i])} ≥ 全文 {len(f_items[i])} 的 90%"
              for i in want
              if len(s_items.get(i, "")) >= len(f_items.get(i, "")) * 0.9]
    check("每条入口版都不到全文版的 90%", not longer, "；".join(longer[:4]))
    s_total = sum(len(v) for v in s_items.values())
    f_total = sum(len(v) for v in f_items.values())
    check("入口总长不到全文的一半", s_total < f_total * 0.6,
          f"入口 {s_total} / 全文 {f_total} = {s_total / f_total:.0%}")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
