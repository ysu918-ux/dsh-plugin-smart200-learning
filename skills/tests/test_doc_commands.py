#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_doc_commands.py —— 文档里的命令行示例，必须真的指得到那个脚本与那个参数。

为什么值得单做一个：`references/` 与 `SKILL.md` 里四百多条
`python scripts/xxx.py ...` 示例，是用户照着敲的唯一入口。参数改名（`--hz` → `--freq`）、
子命令合并、脚本重命名，文档这边**一个字都不会自己更新**：`doc_number_check` 只比数字，
`doc_xref_check` 只比页与页，`help_check` 只看脚本自己的 help，没人比
「文档里的命令」与「脚本真的认什么」对不对得上。

钉六件事：

1. **片段数有下限**（≥ 350）。这条最重要——正则写歪了、匹配到 0 条，后面全是空转的绿。
   一个什么都没检查的绿，比红更危险。
2. 示例里的脚本必须存在。
3. 有子命令的脚本（源码里有 `add_subparsers`）：第一个 token 必须是源码里出现过的子命令名。
   位置参数型的脚本（`online_diag <IP>`）不按子命令判，否则全成误报。
4. 示例里的 `--参数` 必须在脚本源码里出现过。
5. `tool-catalog.md` 用「`；` + `... calc --hz 20000`」这种续写，`...` 要沿用上一段的脚本名，
   否则这些片段会被当成「没有脚本」跳过——等于少查一半。
6. **反引号包住、不带 `python` 的短命令**（v5.183.0）：形如「与离线符号表对照（`scripts/xxx.py export`
   的产物）」的写法上面那条正则整段跳过，于是页里写了一个根本不存在的子命令 `export`，
   五道门禁全绿。实测 68 条散在 37 页。这一条只判子命令，不判 `--参数`——
   `--help` 是 argparse 自己加的、散文里「讲判据自己」的句子会把它喂饱。

已知边界：判据分不出「一条真命令」与「散文里点名一个假命令」。所以讲这件事的句子要把
脚本名与子命令分开写（`symbol_import.py` 的 `export`），别写成能直接敲的样子——
这不是绕措辞，是因为两者在文本上**确实一模一样**，判据没有别的信息可用。

为什么用「源码里出现过」而不是解析 argparse：`modbus_map` / `symbol_import` / `plc_read`
的子命令是在 `for name, help_text in (...)` 里注册的，静态解析要追循环；跑 `-h` 又要
128 次子进程（实测 25 秒，太慢）。「字符串在源码里出现过」弱一点，但抓得住真正会发生的
漂移（改名、删参数、拼错），也不会误报。

跑法：python tests/test_doc_commands.py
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
SCRIPTS = ROOT / "scripts"

PASS = 0
FAIL = 0

# 一条命令行示例里，脚本名之后的部分到反引号或竖线为止（文档里用这两种符号包住命令）
CMD = re.compile(r"python\s+(?:scripts/)?([a-z0-9_]+)\.py\s+([^\n`|]*)")
# v5.183.0：还有第二种写法——整条命令用反引号包住、**不带 `python`**：
#   「与离线符号表对照（`scripts/symbol_import.py export` 的产物）」
# 上面那条正则要求 `python ` 前缀，这种写法就整段跳过；于是页里写了一个
# 根本不存在的子命令 `export`，五道门禁全绿。实测 68 条这样的片段散在 37 页。
# 只认「脚本名后面紧跟一个小写 ASCII 单词」的形式：后面接中文的（`xxx.py 的参数`）
# 不是命令，是散文。
CMD_BT = re.compile(r"`(?:scripts/)?([a-z0-9_]+)\.py\s+([a-z][a-z0-9_\-]*)([^`|]*)`")
CONT = re.compile(r"^[\s`]*\.\.\.\s*([^\n`|]*)")
FLAG = re.compile(r"(--[a-z0-9][a-z0-9-]*)")


def bt_commands(text: str) -> list[str]:
    """把反引号包住的短命令还原成 `python scripts/x.py …`，好复用同一套判据。"""
    return [f"python scripts/{m.group(1)}.py {m.group(2)}{m.group(3)}"
            for m in CMD_BT.finditer(text)]


def bt_issues(text: str, src: dict[str, str], has_sub: dict[str, bool]) -> list[str]:
    """反引号形式**只判子命令**，不判 `--参数`。

    两处不判，都是前提而不是例外：
    · **脚本不存在的直接跳过**——散文里 `xxx.py map`、`tool.py check x.csv` 是模板占位名，
      不是命令；
    · **不判 `--参数`**——`--help` 是 argparse 自己加的，源码里永远没有这个字符串；
      而且散文里「这一版抓到 `ouc_check.py ports --port 80` 而脚本没有 `--port`」
      这种**讲判据自己的话**会把判据喂饱（同族病：判据的输入里不许有关于判据的讨论）。
      `python ...` 那条形式已经把参数判住了，这里不重复。
    """
    out: list[str] = []
    for m in CMD_BT.finditer(text):
        script, sub = m.group(1), m.group(2)
        if script not in src or not has_sub.get(script):
            continue
        body = src[script]
        for part in re.split(r"[/、,，]", sub):
            part = part.strip("()（）`'\"，。、")
            if part and f'"{part}"' not in body and f"'{part}'" not in body:
                out.append(f"子命令不认识：{script}.py {part}")
    return out


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def commands_in(text: str) -> list[tuple[str, str]]:
    """从一段文档里抽出 (脚本名, 参数串)；`；` 分段，`...` 续写沿用上一段。"""
    out: list[tuple[str, str]] = []
    for line in text.splitlines():
        cur: str | None = None
        for seg in re.split(r"[；;]", line):
            m = CMD.search(seg)
            if m:
                cur = m.group(1)
                out.append((cur, m.group(2)))
                continue
            m2 = CONT.search(seg)
            if m2 and cur:
                out.append((cur, m2.group(1)))
    return out


def scan_text(text: str, src: dict[str, str], has_sub: dict[str, bool]) -> list[str]:
    """把一段文档扫一遍，返回问题清单。抽出来是为了让反向用例能直接喂坏样本。"""
    issues: list[str] = []
    for script, rest in commands_in(text):
        if script not in src:
            issues.append(f"脚本不存在：{script}.py")
            continue
        toks = rest.split()
        if has_sub.get(script) and toks and not toks[0].startswith("-"):
            # 子命令可能写成 `overview/xref/validate`（几个同类子命令并列），
            # 也可能被标点粘住（`... check）`）——先拆再判，否则全是误报。
            body = src[script]
            for sub in re.split(r"[/、,，]", toks[0]):
                sub = sub.strip("()（）`'\"，。、")
                if not sub:
                    continue
                if f'"{sub}"' not in body and f"'{sub}'" not in body:
                    issues.append(f"子命令不认识：{script}.py {sub}")
        for flag in FLAG.findall(rest):
            body = src[script]
            if f'"{flag}"' not in body and f"'{flag}'" not in body:
                issues.append(f"参数不认识：{script}.py {flag}")
    return issues


def main() -> int:
    src = {p.stem: p.read_text(encoding="utf-8") for p in SCRIPTS.glob("*.py")}
    has_sub = {k: ("add_subparsers" in v) for k, v in src.items()}

    pages = sorted((ROOT / "references").glob("*.md")) + [ROOT / "SKILL.md"]
    total = 0
    with_flag = 0
    issues: list[str] = []
    per_page: dict[str, int] = {}
    for page in pages:
        text = page.read_text(encoding="utf-8")
        got = commands_in(text)
        per_page[page.name] = len(got)
        total += len(got)
        with_flag += sum(1 for _s, rest in got if FLAG.search(rest))
        for item in scan_text(text, src, has_sub):
            issues.append(f"{page.name}: {item}")

    # ---- 1. 下限：正则失效会让后面全部假绿 -------------------------------
    ok("扫到的命令行示例不少于 350 条（正则失效会让下面全成空转的绿）",
       total >= 350, f"只有 {total} 条")
    ok("其中带 --参数的不少于 150 条（否则第 4 类判据等于没判）",
       with_flag >= 150, f"只有 {with_flag} 条")
    # 不是每一页都该有命令：概念页（`pitfalls.md`、`learning-path.md`）本来就没有。
    # 但「有命令的页」太少，说明正则只认到少数几种写法，等于只查了一角。
    with_cmd = {k: v for k, v in per_page.items() if v}
    ok("有命令的页面不少于 50 页（太少 = 只认到少数写法，查了一角）",
       len(with_cmd) >= 50, f"只有 {len(with_cmd)} 页")
    ok("tool-catalog.md 单页不少于 100 条（它是全部工具的入口清单）",
       per_page.get("tool-catalog.md", 0) >= 100, str(per_page.get("tool-catalog.md")))
    ok("覆盖的页面数不少于 120（references 下有 130+ 页）",
       len(pages) >= 120, str(len(pages)))

    # ---- 2~4. 脚本存在 / 子命令认识 / 参数认识 ---------------------------
    ok("示例里的脚本全部存在", not [i for i in issues if i.startswith("脚本不存在")],
       "；".join(i for i in issues if "脚本不存在" in i)[:200])
    ok("示例里的子命令都在脚本源码里出现过",
       not [i for i in issues if "子命令不认识" in i],
       "；".join(i for i in issues if "子命令不认识" in i)[:200])
    ok("示例里的 --参数都在脚本源码里出现过",
       not [i for i in issues if "参数不认识" in i],
       "；".join(i for i in issues if "参数不认识" in i)[:200])
    ok("三段判据合起来没有遗留问题", not issues, "；".join(issues)[:200])

    # ---- 5. `...` 续写必须真的被认成同一个脚本 ---------------------------
    sample = ("| `x.py` | `python x.py map`；`... paths`；`... calc --hz 20000` |")
    got = commands_in(sample)
    ok("tool-catalog 的「；`... 子命令`」续写沿用上一段的脚本名",
       [s for s, _ in got] == ["x", "x", "x"], str(got))
    ok("续写段里的参数也被抽出来了",
       any("--hz" in rest for _s, rest in got), str(got))

    # ---- 6. 反引号包住、不带 `python` 的短命令 ---------------------------
    bt_total = 0
    bt_bad: list[str] = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        bt_total += len(bt_commands(text))
        bt_bad += [f"{page.name}: {i}" for i in bt_issues(text, src, has_sub)]
    ok("反引号形式的短命令不少于 60 条（太少 = 正则只认到一种写法）",
       bt_total >= 60, f"只有 {bt_total} 条")
    ok("反引号形式的短命令，子命令也都认识", not bt_bad, "；".join(bt_bad)[:300])
    ok("反向：`scripts/symbol_import.py export`（不存在的子命令）会被抓出来",
       any("子命令不认识" in i for i in
           bt_issues("（`scripts/symbol_import.py export` 的产物）", src, has_sub)),
       str(bt_issues("（`scripts/symbol_import.py export` 的产物）", src, has_sub)))
    ok("不冤枉：脚本名后面接中文的散文不算命令",
       bt_commands("见 `io_map.py 的参数说明`") == [],
       str(bt_commands("见 `io_map.py 的参数说明`")))
    ok("不冤枉：模板占位名（`xxx.py map`）不算命令",
       bt_issues("跑完 `xxx.py map` 就断了", src, has_sub) == [],
       str(bt_issues("跑完 `xxx.py map` 就断了", src, has_sub)))

    # ---- 反向用例：改错一个字必须红 --------------------------------------
    bad_cases = {
        "脚本名写错": ("python scripts/no_such_tool_xyz.py map", "脚本不存在"),
        "子命令写错": ("python scripts/version_check.py frobnicate", "子命令不认识"),
        "参数写错": ("python scripts/version_check.py query --freq V3.2",
                     "参数不认识"),
    }
    for name, (snippet, want) in bad_cases.items():
        got = scan_text(snippet, src, has_sub)
        ok(f"反向：{name} 会被抓出来",
           any(want in i for i in got), str(got))

    # 位置参数型脚本不按子命令判（否则 `工具 <IP>` 这类写法全成误报）。
    # 这里用**合成源码**，不再拿某个真实脚本当样本：v5.169.0 给 online_diag 加了
    # `map` / `probe` 之后它不再是位置参数型，这条反向测试当场失效——反向测试的
    # 前提本身也会过期，别把「某个工具恰好缺什么」当夹具。
    _pos_src = {"online_diag": "ap.add_argument('host')"}
    _pos_sub = {"online_diag": False}
    ok("位置参数型脚本（没有 add_subparsers）不按子命令判",
       not scan_text("python scripts/online_diag.py 192.168.2.1", _pos_src, _pos_sub),
       str(scan_text("python scripts/online_diag.py 192.168.2.1", _pos_src, _pos_sub)))

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
