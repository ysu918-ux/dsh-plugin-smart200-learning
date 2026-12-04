#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_bool_words.py —— 37 个工具的「是/否」词表得说同一种话（纯离线）。

为什么值得单做一个：37 个脚本各有一份 `parse_bool`，全是复制粘贴出来的。
v5.130.0 之前它们分成 11 组行为，同一张表的同一列，两个工具给出相反的判断：

    '开' -> None（27 个工具，进盲区）      '开' -> True（5 个工具，当成「是」）
    '√'  -> None（4 个工具）               '√'  -> True（32 个工具）
    ''   -> None（34 个工具，没填）        ''   -> False（2 个工具，当成「否」）

最要命的是最后一条：`motion_check` 把空串当「否」，于是「参考点偏移填了、参考点使能
这一列没填」会被判成「填了偏移却没使能」——用户只是没填，工具却在报错。

钉六类事：

1. 核心词表统一：23 个通用写法（19 个基本写法：是/否、y/n、true/false、t/f、1/0、
   有/无、√/×、开/关、-，加 `Y` `T` `N` `F` 四个全大写变体）在所有工具里给出同一个
   判断。少一个就红。
2. 空串只有一个含义：没填 → `None`。不许有工具把空当成「否」或「是」。
3. 不瞎猜：认不出的词返回 `None`，不许默认成 True 或 False。
4. 判断稳定：同一输入两次调用结果一致。词表内部有没有把同一个词同时放进真表和假表，
   运行时看不出来（源码里词表有三种写法：模块常量 `YES`/`NO`、函数体内的元组、
   以及 `.upper()` 之后的大写形式），所以这条不假装能查矛盾，只查稳定。
5. 二元组工具的报错文案要点到空串（`security_check`、`g2_scan_stat_check` 返回
   `(bool|None, reason|None)`，文案里那句「填 是 或 否」在补了开/关/√/× 之后
   已经不完整，读者照着填会被拒）。
6. 覆盖不许倒退：有 `parse_bool` 的脚本不少于 36 个（v5.130.0 的基线；现在实际
   37 个，`bool-words.md` 里那处「37 个工具」由第 7 节现算钉住，不靠这个下限）。

第 7 节钉的是另一类事：页里那些「N 个工具」是**子集口径**，`doc_number_check` 不敢
机械判（子集判错就是误报），于是从来没人核过——`bool-words.md` 就这么把 36 写成
37 之前的数活了几个版本。谁管这个集合，谁就得钉住它。

词表来自各脚本运行时导出的 `parse_bool`，不读源码文本——源码里词表可能在模块常量
（`YES`/`NO`）里，也可能在函数体内，还可能是 `.upper()` 之后的写法，文本匹配一律不可靠。

跑法：python tests/test_bool_words.py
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


import glob
import importlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

PASS = 0
FAIL = 0

# 22 个通用写法。左右两边必须落在相反的判断上，不许「这个工具认、那个不认」。
TRUE_WORDS = ("是", "y", "yes", "true", "t", "1", "有", "√", "开", "Y", "T")
FALSE_WORDS = ("否", "n", "no", "false", "f", "0", "无", "×", "关", "-", "N", "F")
NONSENSE = ("也许", "大概", "不知道", "abc", "?", "？？")

# 返回 (bool|None, reason|None) 二元组而不是裸布尔的两个工具
TUPLE_TOOLS = ("security_check", "g2_scan_stat_check")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def unwrap(v):
    """二元组取第一个；裸值原样返回。"""
    return v[0] if isinstance(v, tuple) else v


def load():
    """{工具名: parse_bool}。跳过需要额外参数的同名函数。"""
    out: dict[str, object] = {}
    for p in sorted(SCRIPTS.glob("*.py")):
        src = p.read_text(encoding="utf-8")
        if "def parse_bool" not in src:
            continue
        try:
            mod = importlib.import_module(p.stem)
        except Exception:                                    # noqa: BLE001
            continue
        fn = getattr(mod, "parse_bool", None)
        if callable(fn):
            out[p.stem] = fn
    return out


def call(fn, word):
    """调一次；签名不匹配返回 <skip>。"""
    try:
        return unwrap(fn(word))
    except TypeError:
        return "<skip>"


def main() -> int:
    fns = load()

    # ---------------------------------------------------------------- 0 覆盖
    # 编号 0 是前置断言：排在 1..6 之前，但编号不占 1..6 的位置。
    # v5.192.0 之前这里也编 6，和末尾「6 页面里的数」撞号——终端里出现两个「6」，
    # 而 docstring 里「第 6 节钉的是另一类事」指不清是哪一节。
    print("== 0 覆盖 ==")
    check("有 parse_bool 的脚本不少于 36 个", len(fns) >= 36, f"实际 {len(fns)}")
    check("二元组工具都在名单里", set(TUPLE_TOOLS) <= set(fns),
          str(sorted(set(TUPLE_TOOLS) - set(fns))))

    # ---------------------------------------------------------------- 1 核心词表
    print()
    print("== 1 核心词表统一 ==")
    wrong_true: list[str] = []
    wrong_false: list[str] = []
    for name, fn in fns.items():
        for w in TRUE_WORDS:
            v = call(fn, w)
            if v == "<skip>":
                continue
            if v is not True:
                wrong_true.append(f"{name}:{w!r}->{v!r}")
        for w in FALSE_WORDS:
            v = call(fn, w)
            if v == "<skip>":
                continue
            if v is not False:
                wrong_false.append(f"{name}:{w!r}->{v!r}")
    check(f"真词 {len(TRUE_WORDS)} 个在全部工具里都给 True", not wrong_true,
          "；".join(wrong_true[:8]))
    check(f"假词 {len(FALSE_WORDS)} 个在全部工具里都给 False", not wrong_false,
          "；".join(wrong_false[:8]))

    # ---------------------------------------------------------------- 2 空串
    print()
    print("== 2 空串只有一个含义：没填 ==")
    empty_bad: list[str] = []
    for name, fn in fns.items():
        for w in ("", "   ", "\t"):
            v = call(fn, w)
            if v == "<skip>":
                continue
            if v is not None:
                empty_bad.append(f"{name}:{w!r}->{v!r}")
    check("空串与纯空白在全部工具里都给 None（不是 False）", not empty_bad,
          "；".join(empty_bad[:8]))
    check("None 输入也给 None", not [n for n, f in fns.items()
                                   if call(f, None) not in (None, "<skip>")],
          str([n for n, f in fns.items() if call(f, None) not in (None, "<skip>")]))

    # ---------------------------------------------------------------- 3 不瞎猜
    print()
    print("== 3 认不出就不猜 ==")
    guess: list[str] = []
    for name, fn in fns.items():
        for w in NONSENSE:
            v = call(fn, w)
            if v == "<skip>":
                continue
            if v is not None:
                guess.append(f"{name}:{w!r}->{v!r}")
    check("认不出的词一律 None", not guess, "；".join(guess[:8]))

    # ---------------------------------------------------------------- 4 不自相矛盾
    print()
    print("== 4 判断稳定 ==")
    # 词表边界在运行时看不到，所以不假装能查「同一个词进了两个集合」，只查结果稳定。
    unstable: list[str] = []
    for name, fn in fns.items():
        for w in TRUE_WORDS + FALSE_WORDS:
            a, b = call(fn, w), call(fn, w)
            if a != b:
                unstable.append(f"{name}:{w!r} {a!r} != {b!r}")
    check("同一输入两次调用结果一致", not unstable, "；".join(unstable[:8]))
    overlap = set(TRUE_WORDS) & set(FALSE_WORDS)
    check("测试自己的真表与假表不重叠", not overlap, str(sorted(overlap)))

    # ---------------------------------------------------------------- 5 二元组文案
    print()
    print("== 5 二元组工具的报错文案点到空串 ==")
    for name in TUPLE_TOOLS:
        fn = fns.get(name)
        if fn is None:
            check(f"{name} 可导入", False, "取不到 parse_bool")
            continue
        got = fn("也许")
        ok = (isinstance(got, tuple) and len(got) == 2
              and got[0] is None and isinstance(got[1], str))
        check(f"{name} 认不出时返回 (None, 说明)", ok, repr(got))
        msg = got[1] if ok else ""
        check(f"{name} 文案里说清空着算什么", "空" in msg, msg[:60])

    # ---------------------------------------------------------------- 6 页面里的数
    # 这一节补的是另一类缺陷：页里那些「N 个工具」是子集口径，doc_number_check
    # 不敢机械判（子集判错就是误报），于是从来没人核。谁管这个集合，谁就得钉住它。
    print()
    print("== 6 页面里的数 == 实测 ==")
    doc = (ROOT / "references" / "bool-words.md").read_text(encoding="utf-8")
    n_true = len({w.lower() for w in TRUE_WORDS})     # 表里写法数，去大小写重复
    n_false = len({w.lower() for w in FALSE_WORDS})
    n_word = len(TRUE_WORDS) + len(FALSE_WORDS)       # 测试真跑的词数（含大写变体）

    m = re.search(r"（(\d+) 个工具共用一套词）", doc)
    check("页标题的工具数 == 实际有 parse_bool 的脚本数",
          bool(m) and int(m.group(1)) == len(fns),
          f"页里 {m.group(1) if m else '找不到'} / 实际 {len(fns)}")
    m = re.search(r"其余 (\d+) 个工具返回裸布尔", doc)
    check("页里「其余 N 个工具返回裸布尔」== 实际减去二元组工具",
          bool(m) and int(m.group(1)) == len(fns) - len(TUPLE_TOOLS),
          f"页里 {m.group(1) if m else '找不到'} / 实际 {len(fns) - len(TUPLE_TOOLS)}")
    m = re.search(r"表里 (\d+) 个写法（真 (\d+) / 假 (\d+)）", doc)
    check("页里的表内写法数与真/假拆分 == 去重后的词表",
          bool(m) and (int(m.group(1)), int(m.group(2)), int(m.group(3)))
          == (n_true + n_false, n_true, n_false),
          f"页里 {m.groups() if m else '找不到'} / 实际 {(n_true + n_false, n_true, n_false)}")
    m = re.search(r"(\d+) 个词在 (\d+) 个工具里逐个实测过", doc)
    check("页里「N 个词 × M 个工具」== 测试实际跑的规模",
          bool(m) and (int(m.group(1)), int(m.group(2))) == (n_word, len(fns)),
          f"页里 {m.groups() if m else '找不到'} / 实际 {(n_word, len(fns))}")

    # ---- 本文件自己的 docstring 与节编号也得跟现算走 ---------------------- #
    # v5.192.0：docstring 首行一直写「36 个工具」，实际早就是 37。`doc_number_check`
    # 只扫 SKILL.md / scripts/README.md / references/*.md——`tests/*.py` 的 docstring
    # 也是文档，却不在任何判据的扫描面里。谁管这个集合，谁就得连自己的说明一起钉。
    _doc = __doc__ or ""
    _m = re.search(r"(\d+) 个工具的「是/否」词表", _doc)
    check("docstring 首行的「N 个工具」== 实际有 parse_bool 的脚本数",
          bool(_m) and int(_m.group(1)) == len(fns),
          f"docstring 写 {_m.group(1) if _m else '找不到'} / 实际 {len(fns)}")
    _m = re.search(r"(\d+) 个脚本各有一份 `parse_bool`", _doc)
    check("docstring 里「N 个脚本各有一份 parse_bool」== 实际",
          bool(_m) and int(_m.group(1)) == len(fns),
          f"docstring 写 {_m.group(1) if _m else '找不到'} / 实际 {len(fns)}")
    _m = re.search(r"(\d+) 个通用写法", _doc)
    check("docstring 里「N 个通用写法」== 实际词表规模",
          bool(_m) and int(_m.group(1)) == n_word,
          f"docstring 写 {_m.group(1) if _m else '找不到'} / 实际 {n_word}")

    _src = Path(__file__).read_text(encoding="utf-8")
    _nums = [int(x) for x in re.findall(r'print\("== (\d+) ', _src)]
    check("节编号 0..N 连续不重（终端里不出现两个同号节）",
          _nums == list(range(len(_nums))), str(_nums))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
