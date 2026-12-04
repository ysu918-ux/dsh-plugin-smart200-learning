#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_build_index.py — 工程索引自动生成块的回归（自造小库，不碰真实资料库）。

`build_index.py` 解决的是"手写索引一定过期"：原来索引写 140 个工程，实际已经 149 个，
连文件头都写错。所以它的正确性标准不是"排得好看"，而是：

  1. 数字必须来自实际扫描，不能有第二处硬编码；
  2. 两个 GEN 区块能被**原地替换**，且重复刷新是幂等的（不会越刷越长）；
  3. `--check` 必须能发现"库变了但索引没刷"（退出码 1），这是它的核心价值；
  4. 主题判不出来时用**块名兜底**（`MC_Power` → 运动），别一股脑塞"未归类"。

用法：python tests/test_build_index.py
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
import build_index as bi          # noqa: E402
import test_project_diff as pdiff  # noqa: E402  # v3_project
import test_v2_unpack as fx       # noqa: E402


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if not cond else ""))
        if not cond:
            failures += 1

    lib = Path(tempfile.mkdtemp(prefix="idxfx-"))
    fx.build_project(lib / "点动+连动.smart")                       # 基础逻辑 → 阶段1
    fx.build_project(lib / "modbus 主站.smart")                     # 通信 → 阶段5
    pdiff.v3_project(lib / "工程B.smartV3", blocks=("MAIN", "MC_Power"))  # 块名兜底 → 运动
    (lib / "截图1.png").write_bytes(b"\x89PNG")
    (lib / "说明.docx").write_bytes(b"PK")
    (lib / "~$锁.smart").write_bytes(b"x")                          # 锁文件必须跳过

    projects, kinds = bi.collect(lib)
    names = sorted(p["name"] for p in projects)
    check("只收工程文件（锁文件跳过）", names == ["modbus 主站.smart", "工程B.smartV3", "点动+连动.smart"],
          str(names))
    check("图片与笔记单独计数", kinds.get("截图") == 1 and kinds.get("笔记") == 1, str(dict(kinds)))

    by = {p["name"]: p for p in projects}
    check("按文件名分到基础逻辑", by["点动+连动.smart"]["stage"] == "阶段1 开关量逻辑",
          by["点动+连动.smart"]["stage"])
    check("按文件名分到通信", by["modbus 主站.smart"]["stage"] == "阶段5 通信（成对核对）",
          by["modbus 主站.smart"]["stage"])
    check("文件名判不出时用块名兜底（MC_Power → 运动）",
          by["工程B.smartV3"]["stage"] == "阶段4 高速脉冲与运动控制",
          f"{by['工程B.smartV3']['topic']} / {by['工程B.smartV3']['stage']}")
    check("结构指标带上了块数", by["点动+连动.smart"]["blocks"] == 2,
          str(by["点动+连动.smart"]["blocks"]))
    check("用户变量排除系统符号表", by["点动+连动.smart"]["vars"] == 4,
          str(by["点动+连动.smart"]["vars"]))
    check("V3 夹具取到 CPU 型号", by["工程B.smartV3"]["cpu"] == "CPU ST40",
          by["工程B.smartV3"]["cpu"])

    stats = bi.render_stats(lib, projects, kinds)
    check("统计里的工程合计正确", "| 工程合计 | **3** |" in stats, stats[:200])
    check("统计按格式分开数", "| V2 `.smart` 工程 | **2** |" in stats, stats[:300])
    check("统计带 CPU 分布", "CPU ST40" in stats, stats[-200:])

    listing = bi.render_list(projects)
    check("清单按阶段分组", "### 阶段1 开关量逻辑（1 个）" in listing, listing[:200])
    check("清单含表头", "| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |" in listing)
    check("清单里每个工程都出现", all(p["name"] in listing for p in projects))

    # ---------- 区块替换 ----------
    doc = lib / "index.md"
    doc.write_text("# 手写正文\n\n<!-- GEN:stats -->\n<!-- /GEN:stats -->\n\n"
                   "<!-- GEN:list -->\n<!-- /GEN:list -->\n", encoding="utf-8")

    def run(argv):
        buf, err = io.StringIO(), io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = buf, err
        try:
            return bi.main(argv), buf.getvalue(), err.getvalue()
        finally:
            sys.stdout, sys.stderr = old_out, old_err

    code, _, _ = run(["--root", str(lib), "--update", str(doc)])
    check("--update 退出码 0", code == 0, str(code))
    text = doc.read_text(encoding="utf-8")
    check("手写正文保留", text.startswith("# 手写正文"), text[:20])
    check("统计块被填充", "| 工程合计 | **3** |" in text)
    check("清单块被填充", "### 阶段1 开关量逻辑（1 个）" in text)
    check("标记各只剩一份", text.count("<!-- GEN:stats -->") == 1 and text.count("<!-- GEN:list -->") == 1,
          str((text.count("<!-- GEN:stats -->"), text.count("<!-- GEN:list -->"))))

    # 幂等：再刷一次内容不变
    code, _, _ = run(["--root", str(lib), "--update", str(doc)])
    check("重复刷新幂等", doc.read_text(encoding="utf-8") == text)

    # ---------- --check ----------
    code, out, _ = run(["--root", str(lib), "--check", str(doc)])
    check("--check 未过期退出码 0", code == 0, out)
    fx.build_project(lib / "新加的.smart")            # 库里多了一个工程
    code, _, err = run(["--root", str(lib), "--check", str(doc)])
    check("--check 发现过期退出码 1", code == 1, str(code))
    check("--check 提示用 --update", "--update" in err, err[:120])
    code, _, _ = run(["--root", str(lib), "--update", str(doc)])
    code, _, _ = run(["--root", str(lib), "--check", str(doc)])
    check("刷新后又回到未过期", code == 0, str(code))

    # ---------- 没有标记的文件 ----------
    bare = lib / "bare.md"
    bare.write_text("# 什么都没有\n", encoding="utf-8")
    code, _, _ = run(["--root", str(lib), "--update", str(bare)])
    body = bare.read_text(encoding="utf-8")
    check("没有标记时追加区块", code == 0 and "<!-- GEN:stats -->" in body and "<!-- GEN:list -->" in body,
          body[:80])

    # ---------- 错误路径 ----------
    code, _, _ = run(["--root", str(lib / "没有这个目录")])
    check("目录不存在退出码 2", code == 2, str(code))
    code, _, _ = run(["--root", str(lib), "--update", str(lib / "没有这个文件.md")])
    check("目标文件不存在退出码 2", code == 2, str(code))

    print(f"合计 27 项：PASS {27 - failures} / FAIL {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
