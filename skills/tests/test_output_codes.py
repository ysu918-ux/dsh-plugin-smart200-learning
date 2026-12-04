#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_output_codes.py —— 工具印出来的码，必须与自己的码表对得上。

为什么值得单做一个：参考页有 `doc_xref_check` 管、`--help` 有 `help_check` 管、退出码有
`exit_contract_check` 管，而 `map` / `paths` 这两个子命令的**正文**谁都不管——
它们恰恰是用户最先看到的东西。于是同一类错在两天里出现两次：

- v5.187.0：`v90_abs_check.py` 的 `paths` 第四段写着 `（AB8 / AB9 / AB10）`，
  而它的 `CHECK_CODES` 是 `AB0`–`AB9`。`AB10` 从来没存在过——`codes` 里没有、
  参考页里没有、`check` 也永远不会发出它。同一句还留在演示数据的注释里。
- v5.188.0：`doc_xref_check.py` 的 `map` 表头写着「七条码」，**下面紧跟着列了九条**
  （`DX0`–`DX8`）。DX7/DX8 是后来加的，表头没跟着改。这是最难看的一种：
  错在它自己的同一段输出里，隔着三行就能看见。

两条判据，方向都只判「多」与「数不对」，不判「漏」：

1. **`paths` 里点名的码必须存在**。`paths` 是「这条链上的四段，各有各的卡点」，
   每一段后面用括号点名这一段归哪几条码管（`第四段：读出来之后（AB8 / AB9）`）。
   用户看到 `[ERROR] AB9` 就回去 `paths` 找它在哪一段、上游要满足什么——
   这个用法完全依赖括号里的码是真的。
2. **`map` 里「N 条码」必须等于 `len(CHECK_CODES)`**。这类句子是码表的表头，
   码表变了表头就得跟着变，而它没有任何判据读过。

为什么只判「多」不判「漏」：33 个工具的 `paths` 都没把全部码点完，而且**应该**这样——
`XX0` 一类是「认不出与填错」，不属于任何一段。判「漏」会得到三十多条假阳性。

**边界（写给以后改 `paths` / `map` 的人）**：

- 判据把「本工具前缀 + 数字」的一切 token 都当成判据码。所以 `paths` 里**只放判据码**，
  别把器件号抄进去——`timer_check` 的 `map` 里 `T31` 是定时器号，不是 `T31` 判据码。
- 「N 条码」按总码数核。要讲子集（「九条码里有七条是 ERROR」）就换个说法，
  别写成「七条码」——判据分不出「表头」与「子集说明」，两者在文本上一模一样。

钉七件事：

1. **覆盖数有下限**（`paths` ≥30、`map` ≥100）——模块导入或子命令识别写歪、
   匹配到 0 个时后面全是空转的绿；
2. 每个工具的 `paths` 输出里，本工具前缀的码必须在 `CHECK_CODES` 里；
3. 每个工具的 `map` 输出里，「N 条码」必须等于 `len(CHECK_CODES)`；
4. `v90_abs_check` 的 `AB10` 真的没了、`doc_xref_check` 的「九条码」还在
   （回归钉子：修过的东西别再回来）；
5. **反向用例**：合成脚本 `CHECK_CODES = XY0..XY3`、`paths` 打 `（XY1 / XY7）` 必须判红；
   只打存在的码必须**不**红；`map` 打「三条码」必须判红、打「四条码」必须不红；
6. 没有 `CHECK_CODES` 的工具不参与判定（没有前缀就无从说起）；
7. 判据本体（`phantom` / `count_claims`）直接喂文本也判得对——不依赖子进程。

跑法：python tests/test_output_codes.py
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
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

# 每个工具要起两三次子进程（--help、paths、map），一百多个工具串行要近十秒。
# 等子进程是 IO，8 路并发压到三秒上下；结果按输入顺序收，输出与串行一致。
JOBS = 8

PASS = 0
FAIL = 0

SUBS_RE = re.compile(r"\{([a-z0-9_,\-]+)\}")
# 「前缀 + 数字」的 token。`AB10`、`XY7` 都认；`ABSPOS` 这种全大写没数字的认不出（也不该认）
TOK_RE = re.compile(r"\b([A-Z]{1,4}\d{1,2})\b")
# 从码里剥掉数字，剩下的就是前缀：`AB9` -> `AB`
_PREFIX = re.compile(r"\d+$")

_CN = {c: i for i, c in enumerate("零一二三四五六七八九")}
# 「三条码」「九条判据」——中文数字与阿拉伯数字都认
_CNT_RE = re.compile(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*条(?:码|判据)")


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def run_py(script: Path, *args: str, timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def module_of(script: Path):
    """导入一次，拿到模块本身。缺依赖 / 语法错都返回 `None`（不归这些判据管）。"""
    spec = importlib.util.spec_from_file_location(f"_oc_{script.stem}", script)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod


def codes_of(script: Path) -> list[str]:
    """读脚本自己声明的 `CHECK_CODES`。

    不用 AST 抠字面量：`tuple(f"AB{i}" for i in range(10))` 这种写法 AST 里没有元组，
    照字面量抠会把这批工具整批漏掉（第一版就是这么漏的）。导入一次最可靠。
    """
    mod = module_of(script)
    if mod is None:
        return []
    return [str(c) for c in (getattr(mod, "CHECK_CODES", None) or [])]


def subcommands(script: Path) -> set[str]:
    m = SUBS_RE.search(run_py(script, "--help", timeout=30).stdout or "")
    return set(m.group(1).split(",")) if m else set()


def _num(text: str) -> int | None:
    """「三」「十二」「二十三」「3」都转成整数；转不了返回 None（那一处不判）。"""
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        hi, _, lo = text.partition("十")
        if hi and hi not in _CN or lo and lo not in _CN:
            return None
        return (int(_CN[hi]) if hi else 1) * 10 + (int(_CN[lo]) if lo else 0)
    return _CN.get(text)


def phantom(text: str, codes: list[str]) -> list[str]:
    """`text` 里带本工具前缀、却不在 `codes` 里的 token。

    抽成函数是为了让反向用例拿合成脚本走同一条判据——判据本身要能被证伪。
    """
    if not codes:
        return []
    known = set(codes)
    prefixes = {_PREFIX.sub("", c) for c in known}
    got = {t for t in TOK_RE.findall(text or "") if _PREFIX.sub("", t) in prefixes}
    return sorted(got - known)


def count_claims(text: str) -> list[tuple[str, int]]:
    """`text` 里所有「N 条码」的说法，返回 [(原文, 数字)]。"""
    out: list[tuple[str, int]] = []
    for m in _CNT_RE.finditer(text or ""):
        v = _num(m.group(1))
        if v is not None:
            out.append((m.group(0), v))
    return out


def phantom_of(script: Path, codes: list[str] | None = None) -> list[str]:
    if codes is None:
        codes = codes_of(script)
    r = run_py(script, "paths")
    if r.returncode != 0:
        return [f"<paths 退 {r.returncode}>"]
    return phantom(r.stdout, codes)


def count_bad_of(script: Path, codes: list[str] | None = None) -> list[str]:
    """`map` 里「N 条码」与实际码数对不上的那几处。

    `map` 有两种含义（见 `references/exit-contract.md`）：自述型退 0，
    以及「按输入打表」型（`io_map` / `modbus_map`）——后者要一个位置参数，
    不给就退 3 说 required。那一种**没有自述正文**，不判。
    """
    if codes is None:
        codes = codes_of(script)
    if not codes:                          # 没有码表就没有「几条码」可言
        return []
    r = run_py(script, "map")
    if r.returncode != 0:
        return []
    n = len(codes)
    return [f"「{raw}」写 {v}，实际 {n} 条"
            for raw, v in count_claims(r.stdout) if v != n]


# 合成脚本：`CHECK_CODES` 只有 XY0~XY3，paths 里却点名了不存在的 XY7
_BAD = '''import argparse

CHECK_CODES = tuple(f"XY{i}" for i in range(4))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("paths")
    sub.add_parser("map")
    a = ap.parse_args(argv)
    if a.cmd == "paths":
        print("第一段：只判 XY1 / XY7 这两条")
        return 0
    if a.cmd == "map":
        print("三条码（同一个文件里同一条引用只报一次）：")
        print("  XY0  ERROR  认不出")
        return 0
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
'''

# 同一个脚本，只点名存在的码、条数也对——必须不红
_GOOD = (_BAD.replace("XY1 / XY7", "XY1 / XY3")
             .replace("三条码（", "四条码（"))

# 没有 CHECK_CODES：没有前缀，无从判起
_NOCODE = _BAD.replace('CHECK_CODES = tuple(f"XY{i}" for i in range(4))\n', "")


def main() -> int:
    scripts = sorted(SCRIPTS.glob("*.py"))
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        sub_map = dict(zip(scripts, pool.map(subcommands, scripts)))
    paths_tools = [p for p in scripts if "paths" in sub_map[p]]
    map_tools = [p for p in scripts if "map" in sub_map[p]]

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        code_map = dict(zip(paths_tools, pool.map(codes_of, paths_tools)))
    judged = [p for p in paths_tools if code_map[p]]

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        map_codes = dict(zip(map_tools, pool.map(codes_of, map_tools)))
    map_judged = [p for p in map_tools if map_codes[p]]

    # ---- 1. 下限：导入或识别失效会让下面全成空转的绿 ---------------------- #

    ok("有 paths 的工具不少于 30 个", len(paths_tools) >= 30, str(len(paths_tools)))
    ok("其中带 CHECK_CODES 的不少于 30 个", len(judged) >= 30, str(len(judged)))
    ok("有 map 且带 CHECK_CODES 的工具不少于 100 个",
       len(map_judged) >= 100, str(len(map_judged)))
    ok("v90_abs_check 在 paths 判定范围内",
       any(p.name == "v90_abs_check.py" for p in judged),
       str([p.name for p in judged][:5]))
    ok("doc_xref_check 在 map 判定范围内",
       any(p.name == "doc_xref_check.py" for p in map_judged),
       str([p.name for p in map_judged][:5]))

    # ---- 2. paths 里不许有不存在的码 ------------------------------------- #

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        ph_map = dict(zip(judged, pool.map(phantom_of, judged)))
    bad = {p.name: v for p, v in ph_map.items() if v}
    ok("paths 里点名的码全都存在", not bad, str(bad))

    # ---- 3. map 里「N 条码」必须等于实际码数 ----------------------------- #

    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        cnt_map = dict(zip(map_judged, pool.map(count_bad_of, map_judged)))
    cnt_bad = {p.name: v for p, v in cnt_map.items() if v}
    ok("map 里「N 条码」与实际码数一致", not cnt_bad, str(cnt_bad))

    # ---- 4. 回归钉子：修过的两处别再回来 --------------------------------- #

    _abs = SCRIPTS / "v90_abs_check.py"
    _abs_codes = codes_of(_abs)
    _abs_paths = run_py(_abs, "paths").stdout or ""
    ok("v90_abs 的码表是 AB0–AB9",
       _abs_codes == [f"AB{i}" for i in range(10)], str(_abs_codes))
    ok("v90_abs 的 paths 不再出现 AB10", "AB10" not in _abs_paths, _abs_paths[-120:])
    ok("v90_abs 的 paths 第四段仍然点名 AB8 / AB9",
       "（AB8 / AB9）" in _abs_paths, _abs_paths[-160:])
    ok("v90_abs 源码里也没有 AB10（注释一起改）",
       "AB10" not in _abs.read_text(encoding="utf-8"))

    _dx = SCRIPTS / "doc_xref_check.py"
    _dx_map = run_py(_dx, "map").stdout or ""
    ok("doc_xref 的码表是 DX0–DX8（9 条）",
       codes_of(_dx) == [f"DX{i}" for i in range(9)], str(codes_of(_dx)))
    ok("doc_xref 的 map 表头说「九条码」", "九条码" in _dx_map, _dx_map[:200])
    ok("doc_xref 的 map 里不再有「七条码」", "七条码" not in _dx_map)

    # ---- 5. 反向用例：合成脚本必须被同一条判据判红 ----------------------- #

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        bad_py = tmp / "bad_out.py"
        bad_py.write_bytes(_BAD.encode("utf-8"))
        good_py = tmp / "good_out.py"
        good_py.write_bytes(_GOOD.encode("utf-8"))
        none_py = tmp / "no_codes.py"
        none_py.write_bytes(_NOCODE.encode("utf-8"))

        ok("合成脚本的码表读得出来",
           codes_of(bad_py) == ["XY0", "XY1", "XY2", "XY3"], str(codes_of(bad_py)))
        ok("反向用例：paths 里不存在的 XY7 判红", phantom_of(bad_py) == ["XY7"],
           str(phantom_of(bad_py)))
        ok("反向用例：paths 只点名存在的码不红", phantom_of(good_py) == [],
           str(phantom_of(good_py)))
        ok("反向用例：map 写「三条码」而实际四条，判红",
           len(count_bad_of(bad_py)) == 1, str(count_bad_of(bad_py)))
        ok("反向用例：map 写「四条码」不红", count_bad_of(good_py) == [],
           str(count_bad_of(good_py)))
        ok("没有 CHECK_CODES 的工具不参与判定",
           phantom_of(none_py) == [] and count_bad_of(none_py) == [],
           str(phantom_of(none_py)) + str(count_bad_of(none_py)))
        # 直接喂文本，钉住判据本体（不依赖子进程）
        ok("判据本体：前缀对不上就不算",
           phantom("（XY1 / T31）", ["XY0", "XY1"]) == [],
           str(phantom("（XY1 / T31）", ["XY0", "XY1"])))
        ok("判据本体：同前缀的别的码要报",
           phantom("（XY1 / XY7）", ["XY0", "XY1"]) == ["XY7"],
           str(phantom("（XY1 / XY7）", ["XY0", "XY1"])))
        ok("判据本体：中文数字与阿拉伯数字都认",
           count_claims("九条码 / 9 条判据 / 三条码") == [("九条码", 9), ("9 条判据", 9), ("三条码", 3)],
           str(count_claims("九条码 / 9 条判据 / 三条码")))
        ok("判据本体：认不出的数不硬判", count_claims("若干条码") == [],
           str(count_claims("若干条码")))

    # ---- 6. BOUNDARY 里那张前缀清单也得跟数据源走 ------------------------- #
    # v5.190.0 之后的同族：`doc_xref_check.BOUNDARY` 里硬写「前缀撞车共 10 个
    # （`C` `D` … `T`）」，而数据源是 `KNOWN_PREFIX_CLASHES`。往白名单加第 11 个
    # 前缀，这句会自相矛盾——它印在 `map` 里，是用户看得见的正文。
    print()
    print("== 6 BOUNDARY 里的前缀清单 ==")
    _dxm = module_of(_dx)
    _clashes = getattr(_dxm, "KNOWN_PREFIX_CLASHES", None) or {}
    _want = sorted({k[0] for k in _clashes})
    _lines = [b for b in (getattr(_dxm, "BOUNDARY", None) or []) if "前缀撞车共" in b]
    ok("BOUNDARY 里恰有一条讲前缀撞车", len(_lines) == 1, str(len(_lines)))
    _m = re.search(r"前缀撞车共 (\d+) 个（([^）]*)）", _lines[0] if _lines else "")
    ok("前缀撞车的个数 == 白名单条目数",
       bool(_m) and int(_m.group(1)) == len(_clashes),
       f"写的 {_m.group(1) if _m else '?'}，实际 {len(_clashes)}")
    _listed = sorted(re.findall(r"`([A-Z]{1,2})`", _m.group(2))) if _m else []
    ok("括号里列的前缀 == 白名单前缀集合", _listed == _want,
       f"列了 {_listed}，实际 {_want}")
    _page = (ROOT / "references" / "doc-xref.md").read_text(encoding="utf-8", errors="replace")
    ok("doc-xref.md 里「白名单里的 N 处」的 N == 白名单条目数",
       f"白名单里的 {len(_clashes)} 处" in _page,
       f"页里找不到「白名单里的 {len(_clashes)} 处」")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
