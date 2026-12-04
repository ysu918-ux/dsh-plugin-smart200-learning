#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_engine_pick.py —— 钉住"按工程格式选对软件"这条（纯离线，不启动引擎）。

为什么专门测这个：本机同时装了 V2.8 和 V3，而 `smart200_mcp.paths._scan_install()`
**优先返回 V2.8 的 MWSmart.exe**。V2.8 打不开 `.smartV3`，表现是弹出一个空窗口、
标题只有 "STEP 7-Micro/WIN SMART"（不带工程名），引擎等标题等到超时，报
"工程可能没打开成功"——看着像工程文件坏了，实际是开错了软件。
`smart200ctl check` 曾在 V3 工程上 100% 假失败，根因就是这条。

同时钉住第二件事：临时副本**必须沿用原文件名**。V3 的主窗口标题取工程内部设备名
（= 文件名主干），改名成 work.smartV3 之后标题永远等不到 "work"。

可移植性（5.17.0 修）
--------------------
旧版直接 `_find_exe(False)` 取本机真实安装路径，再用 `Path(v2).exists()` 断言。
在**没装 MicroWIN 的机器**上 `v2`/`v3` 都是 None，跑到 `os.environ["SMART200_EXE"] = v3`
就抛 `TypeError: str expected, not NoneType`——整组测试红掉，但被测逻辑其实没问题。
现在分两层：

  * **核心层**（永远跑）：把安装路径 glob 换成临时目录里的假 exe，
    选软件、钉环境变量、覆盖留证这些逻辑全部可在任何机器上验证；
  * **集成层**（有真安装才跑）：真的去找 `MWSmart.exe` / `MWSmartV3.exe`，
    找不到就打印 `[SKIP]`，不算失败。

这样"没装软件"不会再伪装成"选软件逻辑坏了"。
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import smart200ctl as ctl  # noqa: E402

PASS = 0
FAIL = 0
SKIP = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def skip(name: str, why: str) -> None:
    global SKIP
    SKIP += 1
    print(f"[SKIP] {name}  → {why}")


def make_fake_install(root: Path) -> list[str]:
    """造一套假安装：两个不同目录、两个不同 exe 文件。

    目录名带空格、带版本号，是为了贴近真实路径（`Siemens/MicroWIN SMART V3/`），
    顺便验证 glob 里的 `*` 能跨过空格。
    """
    v2_dir = root / "Siemens" / "MicroWIN SMART V2.8"
    v3_dir = root / "Siemens" / "MicroWIN SMART V3"
    v2_dir.mkdir(parents=True)
    v3_dir.mkdir(parents=True)
    (v2_dir / "MWSmart.exe").write_bytes(b"fake v2.8")
    (v3_dir / "MWSmartV3.exe").write_bytes(b"fake v3")
    # 干扰项：同名但大小写不同 / 不相干的可执行文件，都不该被选中
    (v3_dir / "MWSmart.exe.bak").write_bytes(b"not an exe")
    return [os.path.join(str(root), "Siemens", "*", "MWSmart*.exe")]


def main() -> int:
    # ---- 1. 核心层：用假安装验证选软件逻辑（任何机器都能跑）--------------- #
    with tempfile.TemporaryDirectory() as td:
        pats = make_fake_install(Path(td))
        orig_globs = ctl._install_globs
        ctl._install_globs = lambda: pats
        try:
            v2 = ctl._find_exe(False)
            v3 = ctl._find_exe(True)

            check("按格式找到 V2.8 的 MWSmart.exe", bool(v2), str(v2))
            check("V2 可执行名就是 mwsmart.exe",
                  bool(v2) and os.path.basename(v2).lower() == "mwsmart.exe", str(v2))
            check("按格式找到 V3 的 MWSmartV3.exe", bool(v3), str(v3))
            check("V3 可执行名就是 mwsmartv3.exe",
                  bool(v3) and os.path.basename(v3).lower() == "mwsmartv3.exe", str(v3))
            check("两个软件不是同一个文件（所以选错必炸）",
                  bool(v2 and v3) and os.path.normcase(v2) != os.path.normcase(v3),
                  f"{v2} vs {v3}")
            check("两个软件都真实存在", bool(v2 and v3)
                  and Path(v2).exists() and Path(v3).exists())
            check("不会把 MWSmart.exe.bak 之类当成候选",
                  bool(v2) and not v2.endswith(".bak"), str(v2))
            check("找不到时返回 None 而不是瞎猜",
                  ctl._find_exe(True, [os.path.join(td, "nope", "*.exe")]) is None)

            # ---- 2. pin_exe_for：按扩展名钉软件 --------------------------- #
            old = os.environ.get("SMART200_EXE")
            try:
                os.environ.pop("SMART200_EXE", None)

                info = ctl.pin_exe_for(Path("某工程.smartV3"), None)
                check("V3 工程 → 格式判为 V3", info["project_format"] == "V3", str(info))
                check("V3 工程 → 环境变量被钉到 MWSmartV3.exe",
                      os.environ.get("SMART200_EXE") == v3,
                      str(os.environ.get("SMART200_EXE")))

                info2 = ctl.pin_exe_for(Path("某工程.smart"), None)
                check("V2 工程 → 格式判为 V2", info2["project_format"] == "V2", str(info2))
                check("V2 工程 → 环境变量被钉到 MWSmart.exe",
                      os.environ.get("SMART200_EXE") == v2,
                      str(os.environ.get("SMART200_EXE")))

                # --target-version v3 应能压过扩展名（.smart 但按 V3 处理）
                info3 = ctl.pin_exe_for(Path("某工程.smart"), "v3")
                check("--target-version v3 压过 .smart 扩展名",
                      info3["project_format"] == "V3"
                      and os.environ.get("SMART200_EXE") == v3, str(info3))

                # 环境变量原本指错 → 必须覆盖并留证
                os.environ["SMART200_EXE"] = v2 or "C:/nope/MWSmart.exe"
                info4 = ctl.pin_exe_for(Path("某工程.smartV3"), None)
                check("环境变量指错时被覆盖", os.environ.get("SMART200_EXE") == v3,
                      str(os.environ.get("SMART200_EXE")))
                check("覆盖行为被记录进 overrode_env", info4.get("overrode_env") is True,
                      str(info4))
                check("覆盖时保留原值供报告展示",
                      info4.get("prev_env") == (v2 or "C:/nope/MWSmart.exe"), str(info4))

                # 环境变量本来就对 → 不该记 overrode_env
                os.environ["SMART200_EXE"] = v3
                info5 = ctl.pin_exe_for(Path("某工程.smartV3"), None)
                check("环境变量本来就对时不报覆盖", not info5.get("overrode_env"), str(info5))
            finally:
                if old is None:
                    os.environ.pop("SMART200_EXE", None)
                else:
                    os.environ["SMART200_EXE"] = old
        finally:
            ctl._install_globs = orig_globs

    # ---- 3. 集成层：真安装探测（没有就跳过，不算失败）--------------------- #
    real_v2 = ctl._find_exe(False)
    real_v3 = ctl._find_exe(True)
    if real_v2 and real_v3:
        check("本机真实安装：V2 与 V3 都能找到且不是同一文件",
              os.path.normcase(real_v2) != os.path.normcase(real_v3),
              f"{real_v2} vs {real_v3}")
        check("本机真实安装：两个 exe 都存在",
              Path(real_v2).exists() and Path(real_v3).exists())
    else:
        skip("本机真实安装探测",
             f"没找到 MicroWIN（V2={real_v2} / V3={real_v3}）；"
             "选软件逻辑已由假安装覆盖，这条只验证本机环境")

    # ---- 4. 临时副本命名：不许改成 work.* -------------------------------- #
    check("副本名沿用原文件名（.smartV3）",
          ctl._work_copy_name(Path("项目 1.smartV3")) == "项目 1.smartV3")
    check("副本名沿用原文件名（.smart）",
          ctl._work_copy_name(Path("2s循环闪烁.smart")) == "2s循环闪烁.smart")
    check("副本名不再被改成 work.*",
          not ctl._work_copy_name(Path("任意.smartV3")).startswith("work"))
    src = (ROOT / "scripts" / "smart200ctl.py").read_text(encoding="utf-8")
    check("代码里不再出现 work+后缀 的旧写法",
          'work / ("work" + project.suffix)' not in src)
    check("_find_exe 支持注入候选路径（测试可移植的前提）",
          "patterns: list[str] | None = None" in src)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}（跳过 {SKIP} 项）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
