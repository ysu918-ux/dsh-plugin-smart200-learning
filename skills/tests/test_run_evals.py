#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_run_evals.py —— 技能触发粗筛的两轴回归（纯离线，不调模型）。

钉六类事：

1. 切词：英文取小写、停用词剔掉、中文按二字组切、单字也留（不做分词）。
2. 领域词表：现算自 references/，规模够大、含术语二字组、删页会少词。
3. 判据：正例看领域词命中、负例看 description 命中；两轴互不干扰。
4. 本包现状：405 条正例掉 0、168 条负例误命中 0、退出码 0。
5. description 的体量：单行、短于 package_check 的上限。
6. 坏描述能被抓出来：把「文档」「表格」这种泛词塞进去，负例会误命中、退 1。

跑法：python tests/test_run_evals.py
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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "evals"))

import package_check as pc  # noqa: E402
import run_evals as ev  # noqa: E402

PASS = 0
FAIL = 0
CASES = json.loads((ROOT / "evals" / "triggers.json").read_text(encoding="utf-8"))["cases"]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            rc = ev.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue()


# ---------------------------------------------------------------- 1 切词
print("== 1 切词 ==")
_k = ev.keys_of("梯形图 HSC 的 The 值")
check("中文按二字组切", {"梯形", "形图"} <= _k, str(sorted(_k)))
check("英文转小写", "hsc" in _k and "HSC" not in _k)
check("停用词剔掉", "the" not in _k)
check("单字也留", "的" in _k)
check("单个字母不留", "a" not in ev.keys_of("a b cd"))
check("标点不参与", "，" not in ev.keys_of("梯形图，HSC"))
check("空串不炸", ev.keys_of("") == set())

# ---------------------------------------------------------------- 2 领域词表
print("== 2 领域词表 ==")
_dom = ev.domain_keys()
check("领域词表规模上千", len(_dom) > 1000, str(len(_dom)))
check("含术语二字组（报警 / 扫描 / 指针）", {"报警", "扫描", "指针"} <= _dom)
check("含英文术语（modbus）", "modbus" in _dom)
check("含页名切出来的词（高速计数）", "高速" in _dom and "速计" in _dom)
check("领域词表不含空串", "" not in _dom)

# ---------------------------------------------------------------- 3 判据
print("== 3 判据 ==")
_desc = "西门子 S7-200 SMART PLC 梯形图与 Modbus 通信"
_cases = [
    {"prompt": "梯形图怎么写", "should_trigger": True},
    {"prompt": "Word 文档怎么设置页眉", "should_trigger": False},
]
_res, _lost, _wrong = ev.judge(_cases, _desc)
check("正例命中领域词算过", _lost == 0, str(_res[0]))
check("负例不撞 description 算过", _wrong == 0, str(_res[1]))
_res2, _lost2, _wrong2 = ev.judge(
    [{"prompt": "Word 文档怎么设置页眉页脚", "should_trigger": False}],
    "文档 页眉 页脚 表格")
check("负例撞上泛词算误命中", _wrong2 == 1, str(_res2))
_res3, _lost3, _ = ev.judge(
    [{"prompt": "量子退相干实验", "should_trigger": True}], _desc)
check("正例一个领域词都不沾算掉召回", _lost3 == 1, str(_res3))
check("两轴互不干扰：负例只看 description",
      ev.judge([{"prompt": "Modbus 怎么接", "should_trigger": False}], "梯形图")[2] == 0)
check("阈值常量没被改", ev.MIN_DESC_HITS == 2 and ev.MIN_DOMAIN_HITS == 1,
      f"{ev.MIN_DESC_HITS}/{ev.MIN_DOMAIN_HITS}")

# ---------------------------------------------------------------- 4 本包现状
print("== 4 本包现状 ==")
_rc, _out = run_main([])
_core = [c for c in CASES if c.get("group", "core") == "core"]
_adv = [c for c in CASES if c.get("group") == "adversarial"]
_pos = sum(1 for c in _core if c["should_trigger"])
_neg = len(_core) - _pos
check("本包 573 条核心用例", len(_core) == 573, str(len(_core)))
check("另有 30 条对抗集", len(_adv) == 30, str(len(_adv)))
check("对抗集全是正例（问的都是本领域的问题，只是问法刁）",
      all(c["should_trigger"] for c in _adv))
check("对抗集覆盖三类混问",
      sum(1 for c in _adv if "模糊" in c["why"]) >= 8
      and sum(1 for c in _adv if "混问" in c["why"]) >= 18,
      str([c["why"] for c in _adv][:3]))
check("本包两轴全过（退 0）", _rc == 0, _out[-200:])
check("召回一行说清条数", f"正例 {_pos} 条，掉 0 条" in _out, _out[:200])
check("精度一行说清条数", f"负例 {_neg} 条，误命中 0 条" in _out, _out[:200])

# 入口页 `scripts/README.md` 也在说这件事。它原先写「573 正例 + 30 对抗例」——
# 573 是**核心用例数**（405 正例 + 168 负例），把 168 条负例一起说成了正例，
# 于是「这个评测还有精度那一轴」在入口页上消失了。v5.189.0 修。
_readme = (ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
check("README 写了正例数", f"{_pos} 正例" in _readme, str(_pos))
check("README 写了负例数", f"{_neg} 负例" in _readme, str(_neg))
check("README 没把核心用例数说成正例数",
      f"{len(_core)} 正例" not in _readme, f"不该出现「{len(_core)} 正例」")
check("README 写了对抗例数", f"{len(_adv)} 条对抗例" in _readme, str(len(_adv)))
check("没有 FAIL 行", "[FAIL]" not in _out, _out[:200])
_rcj, _outj = run_main(["--json"])
_d = json.loads(_outj)
check("--json 带两轴计数", _d["lost"] == 0 and _d["wrong"] == 0, str(_d)[:120])
check("--json 带 description 长度", _d["description_chars"] == len(ev.load_desc()))
check("--json 逐条带 domain_hits 与 desc_hits",
      all("domain_hits" in c and "desc_hits" in c for c in _d["cases"]))
check("--json 带对抗集计数", _d["adversarial"]["positives"] == 30,
      str(_d.get("adversarial")))
check("--json 逐条带 group", all("group" in c for c in _d["cases"]))
check("对抗集掉召回不挡门禁（退 0 但照实报）",
      _rc == 0 and "对抗集：30 条" in _out, _out[-300:])

# ---------------------------------------------------------------- 5 description 体量
print("== 5 description 体量 ==")
_desc_now = ev.load_desc()
check("description 非空", bool(_desc_now))
check("description 单行（没有换行）", "\n" not in _desc_now and "\r" not in _desc_now)
check("description 短于 package_check 上限",
      len(_desc_now) <= pc.DESC_MAX, f"{len(_desc_now)} > {pc.DESC_MAX}")
check("description 没有 markdown 粗体", "**" not in _desc_now)
check("description 点名了 references/", "references/" in _desc_now)
for _w in ("S7-200 SMART", "梯形图", "Modbus", "PROFINET", "HSC", "运动控制", "报警"):
    check(f"description 点名 {_w}", _w in _desc_now, _desc_now[:80])

# ---------------------------------------------------------------- 6 坏描述能被抓
print("== 6 坏描述能被抓 ==")
_bad = "文档 表格 单元格 页眉 页脚 路由器 洗衣机 轴承 格式化 压缩包"
_rcb, _outb = run_main(["--desc", _bad])
check("泛词描述退 1", _rcb == 1, str(_rcb))
check("泛词描述报误命中", "误命中" in _outb, _outb[:200])
check("泛词描述把命中的词点出来", "文档" in _outb or "表格" in _outb, _outb[:200])

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
