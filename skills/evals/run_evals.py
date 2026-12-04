#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_evals.py — 技能触发用例的离线粗筛（不调模型、不花钱）。两轴分开判。

1. 召回（正例）：这个包有没有覆盖这个主题。词表不写死，拿 `references/` 的页名
   与一二级标题现算「领域词表」，prompt 命中 ≥1 个词即算覆盖。删掉一页参考页，
   相关正例就会掉召回。
2. 精度（负例）：`description` 这个路由信号会不会误命中无关问题。拿 description
   的二字组与英文词判，命中 ≥2 个即算「看着像本技能」，负例出现这种情况就是误判。

为什么拆成两轴：原先只判「description 里有没有这些词」，等价于要求把关键词表
塞进 description。历史上一版一版往里加词（CHANGELOG 里写着「新增词先拿 168 条
负例试算，剔掉会顶线的『用软』『张表』」），最后加到 28,109 字符、1,395 个数字——
而 description 是每次会话都进上下文的字段（官方 skill 规范：metadata 约 100 words）。
拆开之后覆盖由 references 自动维护，description 只回答「什么时候用它」。

这是粗筛，不是真评测：它不调模型，「模型会不会加载技能」必须真跑。
召回这一轴也偏松——词表四千多个词，中文提问几乎都能命中，它的价值是「删页会掉」
这种回归，不是精度证明。真正有牙的是精度那一轴。

跑法：python evals/run_evals.py [--desc "试验用描述"] [--json]
退出码：0 两轴都过 / 1 有正例掉召回或有负例误命中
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
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
SKILL_MD = PKG / "SKILL.md"
EVALS = HERE / "triggers.json"
REFS = PKG / "references"

# 正例：命中几个领域词算覆盖。1 就够——领域词表来自参考页标题，命中一个已经说明
# 这个主题在包里有页。
MIN_DOMAIN_HITS = 1
# 负例：命中几个 description 词算「看着像本技能」。2 是历史阈值，留着不动：
# 单个词（「指令」「数据」）太容易撞，两个词才勉强算信号。
MIN_DESC_HITS = 2

RE_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9]{1,}")
RE_CJK = re.compile(r"[\u4e00-\u9fff]+")
STOP = {"the", "and", "for", "with", "use", "not", "but", "of", "to", "in", "on", "a", "an"}


def load_desc() -> str:
    s = SKILL_MD.read_text(encoding="utf-8")
    m = re.search(r"^description:\s*(.+)$", s, re.M)
    return m.group(1).strip() if m else ""


def keys_of(text: str) -> set[str]:
    """英文词取小写、中文按二字组切。二字组是为了让「梯形图」「高速计数」这种
    术语能被「梯形」「形图」「高速」「速计」命中——不做分词，因为分词器一换结论就变。"""
    ks: set[str] = set()
    for w in RE_LATIN.findall(text):
        w = w.lower()
        if w not in STOP and len(w) > 1:
            ks.add(w)
    for run in RE_CJK.findall(text):
        if len(run) == 1:
            ks.add(run)
        for i in range(len(run) - 1):
            ks.add(run[i:i + 2])
    return ks


def domain_keys() -> set[str]:
    """技能承诺覆盖的领域：references/ 的页名 + 每个页的一二级标题。

    现算而不写死：加一页参考页就自动多一批领域词，删一页就自动少一批，
    不需要有人记得同步维护第二份清单。
    """
    ks: set[str] = set()
    for p in sorted(REFS.glob("*.md")):
        t = p.read_text(encoding="utf-8", errors="replace")
        ks |= keys_of(p.stem.replace("-", " "))
        for m in re.finditer(r"^#{1,2}\s+(.+)$", t, re.M):
            ks |= keys_of(m.group(1))
    return ks


def judge(cases: list[dict], desc: str) -> tuple[list[dict], int, int]:
    """返回 (逐条结果, 掉召回的正例数, 误命中的负例数)。

    计数只按**传进来的这批**算——调用方把核心集与对抗集分开喂进来，
    这样「对抗集掉了几条」不会冒充「核心回归掉了」。
    """
    dk = keys_of(desc)
    dom = domain_keys()
    results: list[dict] = []
    lost = 0
    wrong = 0
    for c in cases:
        pk = keys_of(c["prompt"])
        dom_hit = sorted(pk & dom)
        desc_hit = sorted(pk & dk)
        if c["should_trigger"]:
            ok = len(dom_hit) >= MIN_DOMAIN_HITS
            if not ok:
                lost += 1
        else:
            ok = len(desc_hit) < MIN_DESC_HITS
            if not ok:
                wrong += 1
        results.append({
            "prompt": c["prompt"],
            "should_trigger": c["should_trigger"],
            "group": c.get("group", "core"),
            "domain_hits": dom_hit[:6],
            "desc_hits": desc_hit[:6],
            "ok": ok,
        })
    return results, lost, wrong


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="技能触发用例的离线粗筛（两轴：召回 / 精度）")
    ap.add_argument("--desc", help="覆盖 SKILL.md 里的 description，用于试验新描述")
    ap.add_argument("--json", action="store_true", help="逐条输出 JSON")
    args = ap.parse_args(argv)

    desc = args.desc or load_desc()
    cases = json.loads(EVALS.read_text(encoding="utf-8"))["cases"]
    # 两组分开判：核心集是回归（掉了就红），对抗集是**体检**（掉了照实报，不挡门禁）。
    # 为什么对抗集不挡：它刻意用模糊问法，而这一轴靠「命中领域词」判覆盖——
    # 「刚接好的线，一送电就跳」这种句子本来就没有领域词，要求它过等于要求
    # 把「跳闸」「送电」塞进参考页标题，那是在为工具改内容。精度那一轴仍然挡：
    # 对抗集里若有负例被误命中，说明 description 真的在乱吸。
    core = [c for c in cases if c.get("group", "core") == "core"]
    adv = [c for c in cases if c.get("group") == "adversarial"]
    results, lost, wrong = judge(core, desc)
    adv_results, adv_lost, adv_wrong = judge(adv, desc)
    pos = sum(1 for c in core if c["should_trigger"])
    neg = len(core) - pos
    adv_pos = sum(1 for c in adv if c["should_trigger"])

    if args.json:
        print(json.dumps({"description": desc, "description_chars": len(desc),
                          "domain_keys": len(domain_keys()),
                          "positives": pos, "negatives": neg,
                          "lost": lost, "wrong": wrong,
                          "adversarial": {"positives": adv_pos,
                                          "negatives": len(adv) - adv_pos,
                                          "lost": adv_lost, "wrong": adv_wrong},
                          "cases": results + adv_results},
                         ensure_ascii=False, indent=2))
    else:
        print(f"description {len(desc)} 字符，关键词 {len(keys_of(desc))} 个")
        print(f"召回：正例 {pos} 条，掉 {lost} 条（词表 {len(domain_keys())} 个领域词）")
        print(f"精度：负例 {neg} 条，误命中 {wrong} 条（阈值 ≥{MIN_DESC_HITS} 个词算像）")
        for r in results:
            if not r["ok"]:
                flag = "掉召回" if r["should_trigger"] else "误命中"
                hits = r["domain_hits"] if r["should_trigger"] else r["desc_hits"]
                print(f"[FAIL] {flag} {r['prompt'][:40]}  命中={hits}")
        if adv:
            print(f"对抗集：{len(adv)} 条（模糊问法 / G2 与经典混问 / V3.2 与 V3.3 混问），"
                  f"粗筛抓到 {adv_pos - adv_lost} / {adv_pos} 条，"
                  f"误命中 {adv_wrong} 条")
            for r in adv_results:
                if not r["ok"] and not r["should_trigger"]:
                    print(f"[FAIL] 误命中 {r['prompt'][:40]}  命中={r['desc_hits']}")
            if adv_lost:
                print(f"  粗筛抓不到的 {adv_lost} 条（预期：模糊问法没有领域词，"
                      "这组只能人读，不能靠词表）：")
                for r in adv_results:
                    if not r["ok"] and r["should_trigger"]:
                        print(f"    · {r['prompt'][:48]}")
        print("\n注意：这是关键词覆盖粗筛，不能代替模型实跑。")
    return 1 if (lost or wrong or adv_wrong) else 0


if __name__ == "__main__":
    raise SystemExit(main())
