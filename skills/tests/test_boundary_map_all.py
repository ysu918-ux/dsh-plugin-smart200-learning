#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_boundary_map_all.py —— 每个工具的 `map` 都得真跑得起来，且不许只印一半边界。

为什么单做一个：`test_boundary_decl.py` 的第 4 节是**静态**判的——它数 `render_map`
里出现了几条，判「带 3 条漏 5 条」。静态判得再好，也可能栽在三件事上：

  1. `map` 分支根本没接上（注册了子命令，但 `args.cmd == "map"` 没写，掉进别的分支）；
  2. 接到了需要输入的路径上（`map` 掉进「缺必填参数」以外的错误，直接退 1/2/4）；
  3. 印的时候只印了 `BOUNDARY[:3]` 或者拼错了变量。

这三种静态都看不出来，真跑一次全暴露。**用户只有 `map` 这一个不喂输入的入口**。

本包 `map` 有**两种含义**，测试必须都认（这是踩出来的，不是设计）：
  * 「这个工具能做什么、到哪儿为止」——不带参数，退 0；
  * 「按这份输入打印映射表」——`io_map` / `modbus_map` 的 `map` 要一个必填的表文件，
    缺参数时退 3 并说「required」。**那不是 bug，是另一个意思**。

钉四件事：
  1. 有 `BOUNDARY` 的脚本，`map` 只允许两种结局：退 0，或退 3 且明说缺必填参数；
     退 1 / 2 / 4 一律算 bug（1 会被当成「查出问题」，2 会被当成「判不了」）。
  2. **必须印全**：退 0 的 `map`，`BOUNDARY` 的每一条都得出现。带 3 条漏 5 条比一条
     不带更坏——读者会以为那就是全部。v5.170.0 之前 68 个工具的 `map` 一条边界都不印，
     这一版统一补上，判据随之从「不许带一半」收紧成「必须全带」。
  3. **不许有 markdown 粗体**：终端不渲染，`**` 会原样露出来。同一版扫掉了 89 个
     工具里的 `**`（`map` 是给人看的终端输出，不是 markdown 页）。
  4. 反向：坏样本（只印一半 / 退 1 / 退 4 / 退 3 却不说缺什么）都得被抓出来。
  5. 空转防护：扫到的工具数、真跑出来的输出长度都得有下限。

跑法：python tests/test_boundary_map_all.py
退出码：0 全通过 / 1 有失败。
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


import contextlib
import importlib
import io
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

# 与 test_boundary_decl.py 同一套：`add_parser("map")` 与循环注册 `("map", …)` 都算
MAP_RE = re.compile(r'add_parser\(\s*"map"|\(\s*"map"\s*,')
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")
REQUIRED_RE = re.compile(r"required", re.I)

PASS = 0
FAIL = 0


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


def judge_map(rc: int, out: str, boundary: list[str]) -> list[str]:
    """判一次 `map` 的运行结果。抽出来是为了让反向用例能直接喂坏样本。

    `out` 是 stdout + stderr 拼起来的（缺参数的提示在 stderr 上）。
    """
    problems: list[str] = []
    if rc not in (0, 3):
        problems.append(f"退出码 {rc}（只允许 0，或「缺必填参数」的 3）")
    elif rc == 3 and not REQUIRED_RE.search(out):
        problems.append("退 3 但没说缺什么参数（那就不是「需要输入」的 map）")

    if rc == 0:
        shown = [b for b in boundary if b in out]
        if len(shown) != len(boundary):
            problems.append(f"只印了 {len(shown)}/{len(boundary)} 条边界")
        m = BOLD_RE.search(out)
        if m:
            problems.append(f"有 markdown 粗体：{m.group(0)}")
    return problems


def main() -> int:
    srcs = {p.stem: p for p in sorted(SCRIPTS.glob("*.py"))}
    texts = {k: p.read_text(encoding="utf-8") for k, p in srcs.items()}

    mods = {n: quiet(importlib.import_module, n) for n in texts}
    bd = {n: list(m.BOUNDARY) for n, m in mods.items()
          if isinstance(getattr(m, "BOUNDARY", None), (list, tuple))}
    with_map = {n for n, s in texts.items() if MAP_RE.search(s)}

    print("== 1 覆盖 ==")
    check("带 BOUNDARY 的工具不少于 90（没解析到就是假绿）", len(bd) >= 90, str(len(bd)))
    check("有 BOUNDARY 却没注册 map 的一个都没有", not (set(bd) - with_map),
          str(sorted(set(bd) - with_map)))
    check("每个 BOUNDARY 都至少 2 条", all(len(v) >= 2 for v in bd.values()),
          str({k: len(v) for k, v in bd.items() if len(v) < 2}))

    print()
    print("== 2 真跑 map：只许退 0，或「缺必填参数」的 3 ==")
    problems: dict[str, list[str]] = {}
    lens: list[int] = []
    needs_input: list[str] = []
    for name in sorted(bd):
        proc = subprocess.run([sys.executable, str(srcs[name]), "map"],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 3:
            needs_input.append(name)
        else:
            lens.append(len(out))
        found = judge_map(proc.returncode, out, bd[name])
        if found:
            problems[name] = found
    check("每个 map 都只有允许的两种结局", not problems,
          str({k: v for k, v in list(problems.items())[:6]}))
    check("需要输入的 map 是少数（≤5 个，多了说明命名撞车变严重了）",
          len(needs_input) <= 5, str(needs_input))

    print()
    print("== 3 反向：坏样本都得被抓出来 ==")
    sample = bd[sorted(bd)[0]]
    good = "边界：\n" + "\n".join(f"  · {b}" for b in sample)
    check("合格样本本身没问题", not judge_map(0, good, sample), str(judge_map(0, good, sample)))
    check("只印一半会被抓出来",
          bool(judge_map(0, "\n".join(f"  · {b}" for b in sample[:-1]), sample)))
    check("退 1 会被抓出来", bool(judge_map(1, good, sample)))
    check("退 4 会被抓出来", bool(judge_map(4, good, sample)))
    check("退 3 却不说缺什么会被抓出来", bool(judge_map(3, "随便一句", sample)))
    check("退 3 且说 required 是合法的（io_map / modbus_map 那种）",
          not judge_map(3, "the following arguments are required: config", sample))
    check("一条边界都不印会被抓出来", bool(judge_map(0, "只有标题", sample)))
    check("塞个 markdown 粗体会被抓出来",
          bool(judge_map(0, good + "\n  · **加粗的一句**", sample)))

    print()
    print("== 4 空转防护 ==")
    check("真的跑出输出来的工具不少于 90", len(lens) >= 90, str(len(lens)))
    lens.sort()
    check("输出长度中位数不少于 200 字符（map 不是只打一行标题）",
          bool(lens) and lens[len(lens) // 2] >= 200,
          str(lens[len(lens) // 2] if lens else 0))
    check("最短的那份也不少于 100 字符", bool(lens) and lens[0] >= 100, str(lens[:3]))


    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
