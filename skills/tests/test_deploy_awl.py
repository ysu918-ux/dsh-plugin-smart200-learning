#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_deploy_awl.py — AWL 部署工具的**离线部分**回归（不启动任何引擎）。

`deploy_awl.py` 的价值全在"三方交叉"上：引擎日志 / 独立 VALIDATE / 离线读回。
但门禁不能跑引擎——一跑就是 6～20 秒 ×2 次实例，还要清 `commL8Host.exe`。
所以这里只钉三件不需要引擎的事：

  1. `--symbols` 的解析口径（写错就该在**启动引擎之前**报错退出）；
  2. `_offline()` 对三种输入的反应：好工程、坏文件、不存在的文件；
     以及它必须**排除系统符号表**（否则每份工程都"多出 279 条"）；
  3. `main()` 的退出码：2=参数/文件错、3=缺依赖，且这两种情况都不能碰模板。

引擎那条路（`autoflow.deploy` + `validate_project`）由人工按需跑，
结论记在 `references/evidence-ledger.md` §三十五，不进自动门禁。

用法：python tests/test_deploy_awl.py
退出码：0 全通过；1 有失败。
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


import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import deploy_awl as da         # noqa: E402
import test_v2_unpack as fx     # noqa: E402  # build_project 造夹具


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    tmp = Path(tempfile.mkdtemp(prefix="deployawlfix-"))

    # ---------------- 1. 符号串解析 ----------------
    check("基本形式", da._parse_symbols("启动=I0.0,停止=I0.1")
          == {"启动": "I0.0", "停止": "I0.1"})
    check("两侧空格被吃掉", da._parse_symbols(" 启动 = I0.0 , 停止 =I0.1 ")
          == {"启动": "I0.0", "停止": "I0.1"}, str(da._parse_symbols(" 启动 = I0.0 , 停止 =I0.1 ")))
    check("空段被跳过", da._parse_symbols("启动=I0.0,,停止=I0.1,")
          == {"启动": "I0.0", "停止": "I0.1"})
    check("None → 空表", da._parse_symbols(None) == {})
    check("空串 → 空表", da._parse_symbols("") == {})
    check("值里再出现 = 只切第一刀",
          da._parse_symbols("奇怪=I0.0=1") == {"奇怪": "I0.0=1"},
          str(da._parse_symbols("奇怪=I0.0=1")))
    check("同名后者覆盖", da._parse_symbols("点=I0.0,点=I0.1") == {"点": "I0.1"})

    bad = None
    try:
        da._parse_symbols("启动I0.0")
    except ValueError as exc:
        bad = str(exc)
    check("缺 = 抛 ValueError", bad is not None and "名称=地址" in (bad or ""), str(bad))

    # ---------------- 2. _offline() ----------------
    good = fx.build_project(tmp / "夹具工程.smart")
    off = da._offline(good)
    check("好工程无 error", "error" not in off, str(off.get("error")))
    check("读回块清单", off.get("blocks") == ["MAIN", "SBR_0"], str(off.get("blocks")))
    check("读回尺寸", off.get("size") == good.stat().st_size, str(off.get("size")))

    users = off.get("user_symbols") or []
    check("用户符号带出来", {"启动", "急停", "计数", "上限"} <= set(users), str(users))
    check("系统符号表被排除（Always_On/T37 不出现）",
          "Always_On" not in users and "T37" not in users, str(users))
    check("用户符号已排序且无重复", users == sorted(set(users)), str(users))

    locked = fx.build_project(tmp / "带口令.smart", locked=True)
    off_lock = da._offline(locked)
    check("带口令工程仍可离线读（口令不挡解析）",
          "error" not in off_lock and off_lock.get("blocks") == ["MAIN", "SBR_0"],
          str(off_lock.get("error")))

    junk = tmp / "不是工程.smart"
    junk.write_bytes(b"\xde\xad\xbe\xef" + b"\x00" * 200)
    off_junk = da._offline(junk)
    check("坏文件返回 error 而不是抛异常", "error" in off_junk, str(off_junk))
    check("error 里有原因", "离线读取失败" in (off_junk.get("error") or ""), str(off_junk.get("error")))

    off_missing = da._offline(tmp / "没有这个文件.smart")
    check("不存在的文件也返回 error", "error" in off_missing, str(off_missing))

    # ---------------- 3. main() 退出码 ----------------
    awl = tmp / "main.awl"
    awl.write_text("Network 1\nLD SM0.0\n= Q0.0\n", encoding="utf-8")

    def run(argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        old_o, old_e = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            return da.main(argv), out.getvalue(), err.getvalue()
        finally:
            sys.stdout, sys.stderr = old_o, old_e

    code, _o, err = run([str(tmp / "不存在.awl"), "--project", str(good)])
    check("AWL 不存在 → 2", code == 2, str(code))
    check("报错说清是 AWL", "AWL 不存在" in err, err.strip())

    code, _o, err = run([str(awl), "--project", str(tmp / "不存在.smart")])
    check("模板不存在 → 2", code == 2, str(code))
    check("报错说清是模板工程", "模板工程不存在" in err, err.strip())

    code, _o, err = run([str(awl), "--project", str(good), "--symbols", "启动I0.0"])
    check("符号串写错 → 2", code == 2, str(code))
    check("符号错误在启动引擎前就拦下", "名称=地址" in err, err.strip())

    # 缺依赖：把 smart200_mcp 从 import 里"拔掉"（None 会让 import 直接失败）
    saved = sys.modules.get("smart200_mcp", "缺席")
    sys.modules["smart200_mcp"] = None       # type: ignore[assignment]
    before = (good.stat().st_size, good.stat().st_mtime_ns)
    try:
        code, _o, err = run([str(awl), "--project", str(good)])
    finally:
        if saved == "缺席":
            sys.modules.pop("smart200_mcp", None)
        else:
            sys.modules["smart200_mcp"] = saved
    check("缺 smart200_mcp → 3", code == 3, str(code))
    check("缺依赖提示指向 SMART200_PY", "SMART200_PY" in err, err.strip())
    check("退出前模板字节与 mtime 都没变",
          (good.stat().st_size, good.stat().st_mtime_ns) == before,
          f"{before} → {(good.stat().st_size, good.stat().st_mtime_ns)}")
    check("缺依赖时不留下输出文件", not (tmp / "夹具工程_生成.smart").exists())

    print(f"合计 28 项：PASS {28 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
