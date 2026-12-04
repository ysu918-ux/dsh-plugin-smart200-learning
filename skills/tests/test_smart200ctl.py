#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_smart200ctl.py —— `smart200ctl.py` 的契约回归（不启动 MicroWIN）。

为什么单做一个：这个工具是全包唯一会**启动 MWSmart.exe 并注入引擎脚本**的，
以前一条专门的回归都没有——它只被 `exit_contract_check` 的「参数打错退 3」和
「传目录退 3」两个动态探针扫到，剩下的全靠手跑。

开工时撞到一处真错：本机没装 MicroWIN 时 `selftest` 退 **1**。按它自己头里的
声明，`1` 是「查出问题（lint 有 ERROR / check 没 PASS / export 出错）」，
而 `BOUNDARY` 里写着「缺件直接报输入错」——**同一个文件里两句话互相打脸**。
调用方拿到 1 会以为「我的程序有毛病」，实际上是他本机缺件。这一版改成 3。

钉七类事：

1. 契约自洽：`BOUNDARY` 里有「缺件直接报输入错」，头里声明的四档与代码里 return 的码对得上。
2. `selftest` 缺件必须退 3，不许退 1——两种缺件都测（`_load_engine` 抛异常、`paths.check` 报缺）。
3. `selftest` 全好退 0。
4. `selftest --json` 顶层带 `boundary`（下游不能把「没报错」当结论）。
5. 真跑本机：`selftest` 的 rc 只能是 0 或 3，**绝不能是 1**（这条与本机装没装无关）。
6. `map` 退 0，且四档退出码都印全（`map` 是给人看的「我到哪儿为止」）。
7. 输入错退 3：参数打错、传目录。

跑法：python tests/test_smart200ctl.py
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
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import smart200ctl as sc  # noqa: E402

PASS = 0
FAIL = 0
SRC = (ROOT / "scripts" / "smart200ctl.py").read_text(encoding="utf-8")


def ok(name: str, cond: bool, detail: object = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def run(argv: list[str]) -> tuple[int, str, str]:
    """跑 main()，把两个流分开收——selftest 的错误走 stderr，结论走 stdout。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = sc.main(argv)
    return rc, out.getvalue(), err.getvalue()


class _FakePaths:
    """够 selftest 用的假 paths：只回答它问的那几个。"""

    def __init__(self, missing: str | None) -> None:
        self._missing = missing

    def mwsmart(self) -> str:
        return "fake/MWSmart.exe"

    def blank_template(self) -> str:
        return "fake/blank.mwp"

    def engine_dll(self) -> str:
        return "fake/engine.dll"

    def injector(self) -> str:
        return "fake/inject.py"

    def check(self, require_injector: bool = False) -> str | None:
        return self._missing


class _FakeEngine:
    _OWN_PIDS: set[int] = set()


def main() -> int:
    # ---------------------------------------------------------------- 1 契约自洽
    print("== 1 契约自洽 ==")
    ok("BOUNDARY 非空", bool(sc.BOUNDARY), len(sc.BOUNDARY))
    ok("BOUNDARY 写明「缺件直接报输入错」",
       any("缺件直接报输入错" in b for b in sc.BOUNDARY), sc.BOUNDARY)
    ok("头里声明「本工具从不用 2」", "本工具从不用 2" in SRC)
    ok("头里声明 3 含 selftest 缺件", "selftest 发现本机缺件" in SRC)
    ok("头里 1 的含义里没有 selftest", "1 查出问题（lint 有 ERROR" in SRC)

    # ---------------------------------------------------------------- 2 缺件退 3
    print()
    print("== 2 selftest 缺件必须退 3，不许退 1 ==")
    _saved = sc._load_engine
    try:
        def _boom():
            raise FileNotFoundError("找不到 MicroWIN SMART 可执行文件")

        sc._load_engine = _boom
        rc, out, _ = run(["selftest"])
        ok("引擎找不到退 3", rc == 3, rc)
        ok("引擎找不到时不是 1", rc != 1, rc)
        ok("说明里带异常类型", "error:" in out and "FileNotFoundError" in out, out[:120])

        sc._load_engine = lambda: (None, None, _FakeEngine(), _FakePaths("缺 DLL"))
        rc, out, _ = run(["selftest"])
        ok("组件缺件退 3", rc == 3, rc)
        ok("组件缺件时不是 1", rc != 1, rc)
        ok("说明里带 engine_missing", "engine_missing: 缺 DLL" in out, out[:120])

        # ------------------------------------------------------------ 3 全好退 0
        sc._load_engine = lambda: (None, None, _FakeEngine(), _FakePaths(None))
        rc, out, _ = run(["selftest"])
        ok("全好退 0", rc == 0, rc)
        ok("全好时 engine_missing 是 None", "engine_missing: None" in out, out[:160])

        # ------------------------------------------------------------ 4 --json
        sc._load_engine = lambda: (None, None, _FakeEngine(), _FakePaths("缺模板"))
        rc, out, _ = run(["selftest", "--json"])
        d = json.loads(out)
        ok("--json 顶层是对象", isinstance(d, dict))
        ok("--json 带 boundary", d.get("boundary") == list(sc.BOUNDARY))
        ok("--json 缺件也退 3", rc == 3, rc)
        ok("--json 里读得到 engine_missing", d.get("engine_missing") == "缺模板")
    finally:
        sc._load_engine = _saved

    # ---------------------------------------------------------------- 5 真跑本机
    print()
    print("== 5 真跑本机：rc 只能是 0 或 3 ==")
    rc, out, _ = run(["selftest"])
    ok("本机 selftest 的 rc 在 {0, 3} 里", rc in (0, 3), rc)
    ok("本机 selftest 绝不退 1", rc != 1, rc)

    # ---------------------------------------------------------------- 6 map
    print()
    print("== 6 map 印全四档 ==")
    rc, out, _ = run(["map"])
    ok("map 退 0", rc == 0, rc)
    for word in ("0 通过", "1 查出问题", "3 输入错", "4 工具自身出错"):
        ok(f"map 印到「{word}」", word in out, out[:200])

    # ---------------------------------------------------------------- 7 输入错
    print()
    print("== 7 输入错退 3 ==")
    py = sys.executable
    src = str(ROOT / "scripts" / "smart200ctl.py")
    r = subprocess.run([py, src, "--nope"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    ok("参数打错退 3", r.returncode == 3, r.returncode)
    ok("参数打错不喷 Traceback", "Traceback" not in (r.stderr or ""))
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "x.csv"
        d.mkdir()
        r = subprocess.run([py, src, "lint", str(d)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        ok("传目录退 3", r.returncode == 3, r.returncode)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
