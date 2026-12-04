#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_demo_feeds_check.py —— 每个工具的 `demo` 必须能被自己的 `check` 吃下。

为什么值得单做一个：`demo` 的用途就是「给你一份能直接跑的样本」——
`python xxx.py demo > t.csv` 再 `python xxx.py check t.csv`，是用户第一次
试用一个工具时最自然的动作。而它**从来没被端到端跑过**：
各工具自己的回归都是拿手写的夹具喂 `check`，没有一条走「demo → check」这条路。

v5.185.0 实测 102 个同时有 `demo` 与 `check` 的工具，**两个跑不通**：

- `io_map.py`：`demo` 用 `# 组态.csv` 给输出分段，`check` 把这个标题当成表头，
  每一列读成空，报「组态表里没有一行填了位置」退 3；
- `profinet_map.py`：同因，报「设备表里没有一行同时给出设备名或 IP」退 3。

修法是读 CSV 前剔掉 `#` 开头的行（`_csv_lines`）。判据两层：

1. **覆盖数有下限**（≥100 个工具）——子命令识别写歪、匹配到 0 个时后面全是空转的绿；
2. 每个工具 `demo` 退 0/1/2、`demo` 喂给 `check` 也退 0/1/2（**3 是输入错、4 是工具坏了**，
   都不该出现在「喂自己的样本」这条路上）。

反向用例用**合成脚本**：一个 demo 打 `# 标题` 而 check 不跳注释的小工具，
必须被同一条判据判红——否则这条判据只是「本包现在恰好都对」的记录，不是判据。

跑法：python tests/test_demo_feeds_check.py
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


import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

# 每个工具要起两次子进程（demo、check），102 个工具串行要近一分钟。
# 等子进程是 IO，8 路并发能压到十秒上下；结果按输入顺序收，输出与串行一致。
JOBS = 8

PASS = 0
FAIL = 0

# 判据要的退出码：0 干净 / 1 查出问题 / 2 判不了，都算「样本跑得通」。
# 3（输入错）与 4（工具自身出错）说明这条路断了。
OK_RC = (0, 1, 2)
SUBS_RE = re.compile(r"\{([a-z0-9_,\-]+)\}")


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


def subcommands(script: Path) -> set[str]:
    """从 `--help` 里读出子命令集合。

    不解析源码：`symbol_import` / `plc_read` 这类在 `for name in (...)` 里注册，
    静态解析要追循环；跑一次 `--help` 是唯一可靠的读法。
    """
    r = run_py(script, "--help", timeout=30)
    m = SUBS_RE.search(r.stdout or "")
    return set(m.group(1).split(",")) if m else set()


def feed_ok(script: Path) -> tuple[bool, str]:
    """把 `demo` 的输出喂给 `check`，返回 (是否跑得通, 说明)。

    抽成函数是为了让反向用例拿合成脚本走同一条判据——判据本身要能被证伪。
    """
    d = run_py(script, "demo")
    if d.returncode not in OK_RC:
        return False, f"demo 退 {d.returncode}：{(d.stderr or '').strip()[:80]}"
    fd, path = tempfile.mkstemp(prefix="demofeed_", suffix=".csv")
    os.close(fd)
    try:
        Path(path).write_text(d.stdout, encoding="utf-8")
        c = run_py(script, "check", path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if c.returncode not in OK_RC:
        return False, f"check 退 {c.returncode}：{(c.stderr or c.stdout or '').strip()[:90]}"
    return True, ""


# 合成脚本：demo 打 `# 标题`，check 直接 DictReader（不跳注释行）——正是修复前的形状。
_BAD_SAMPLE = '''import csv, sys
from pathlib import Path


def main(argv):
    if argv[:1] == ["demo"]:
        print("# 设备表.csv")
        print("name,ip")
        print("a,192.168.2.11")
        return 0
    if argv[:1] == ["check"]:
        rows = list(csv.DictReader(Path(argv[1]).read_text(encoding="utf-8").splitlines()))
        got = [r for r in rows if (r.get("name") or "").strip()]
        if not got:
            print("设备表里没有一行有名字", file=sys.stderr)
            return 3
        return 0
    return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
'''

# 修好之后：读 CSV 前剔掉 `#` 开头的行。
_GOOD_SAMPLE = _BAD_SAMPLE.replace(
    "Path(argv[1]).read_text(encoding=\"utf-8\").splitlines()",
    "[ln for ln in Path(argv[1]).read_text(encoding=\"utf-8\").splitlines()"
    " if not ln.lstrip().startswith(\"#\")]")


def main() -> int:
    scripts = sorted(SCRIPTS.glob("*.py"))
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        sub_map = dict(zip(scripts, pool.map(subcommands, scripts)))
    targets = [p for p in scripts if {"demo", "check"} <= sub_map[p]]

    # ---- 1. 下限：子命令识别失效会让下面全成空转的绿 ---------------------- #
    ok("同时有 demo 与 check 的工具不少于 100 个（太少 = 子命令没识别出来）",
       len(targets) >= 100, f"只有 {len(targets)} 个")

    # ---- 2. demo 自己能跑 ------------------------------------------------ #
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        demo_rcs = list(pool.map(lambda p: (p, run_py(p, "demo").returncode), targets))
    bad_demo = [f"{p.name}:{rc}" for p, rc in demo_rcs if rc not in OK_RC]
    ok("每个工具的 demo 都退 0/1/2（不是 3/4）", not bad_demo, str(bad_demo[:8]))

    # ---- 3. demo → check 这条路走得通 ------------------------------------ #
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        feeds = list(pool.map(feed_ok, targets))
    bad = [f"{p.name}: {why}" for p, (good, why) in zip(targets, feeds) if not good]
    ok("每个工具的 demo 都能被自己的 check 吃下", not bad, "；".join(bad[:5]))

    # ---- 4. 反向：判据能红 ----------------------------------------------- #
    with tempfile.TemporaryDirectory() as td:
        bad_script = Path(td) / "bad_demo.py"
        bad_script.write_text(_BAD_SAMPLE, encoding="utf-8")
        good_script = Path(td) / "good_demo.py"
        good_script.write_text(_GOOD_SAMPLE, encoding="utf-8")
        bad_ok, bad_why = feed_ok(bad_script)
        good_ok, good_why = feed_ok(good_script)
    ok("判据能红：demo 打 `#` 标题而 check 不跳注释 → 判不通",
       not bad_ok and "check 退 3" in bad_why, bad_why)
    ok("判据不冤枉：同样打 `#` 标题、但 check 跳了注释 → 判通",
       good_ok, good_why)

    # ---- 5. 两个已知工具真的修好了（钉住修复本身，别被改回去） ------------ #
    for name, marker in (("io_map.py", "组态表里没有一行填了位置"),
                         ("profinet_map.py", "设备表里没有一行同时给出设备名或 IP")):
        src = (SCRIPTS / name).read_text(encoding="utf-8")
        ok(f"{name} 读 CSV 前剔掉 `#` 开头的行",
           "def _csv_lines" in src and "csv.DictReader(_csv_lines(text))" in src,
           "没找到 _csv_lines 或 DictReader 没用它")
        ok(f"{name} 还认得那条错误（不是把检查删掉了）",
           marker in src, f"源码里找不到「{marker}」")

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
