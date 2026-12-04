#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_table_check.py —— 表格指令核对的回归（纯离线）。

钉九类事：

1. **官方硬数字**：一个表格最多 **100** 个数据条目；`FILL` 的 `N` 是 **1~255**；
   TL 与 EC 各占一个字。
2. **两个上限不是一个数**：`N` 可以到 255，表格只有 100 条。
3. **`INDX` 是条目编号、从 0 起**：起点等于当前条目就报 TBL7，`EC−1` 不报。
4. **表满置 SM1.4**：`EC ≥ TL` 还 `ATT` 报 TBL4；`EC = TL−1` 不报。
5. **空表读**：`EC = 0` 做 FIFO/LIFO 报 TBL5。
6. **沿触发是硬要求**：常通报 TBL6，`SM0.1` 与「上升沿」都不报；`FILL` 不管。
7. **`FILL` 从 `VW0` 起填会清掉 TL**：覆盖表格首址报 TBL9，从 EC 起填不报。
8. **干净表退 0**：永远成立的边界说明不算盲区。
9. **不接受经典 S7-200 的 `CMD`**：`FND=1` 这类写法认不出。

跑法：python tests/test_table_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import table_check as tc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "table-instructions.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "table_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="tblchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["程序", "指令", "TBL", "DATA", "PTN", "INDX", "N",
        "INDX初值", "触发", "最大条目", "当前条目", "说明"]
HEADER = ",".join(COLS)
ORDER = ["pou", "instr", "tbl", "data", "ptn", "indx", "n",
         "istart", "edge", "tl", "ec", "note"]


def q(v: str) -> str:
    if '"' in v or "," in v:
        return '"' + v.replace('"', '""') + '"'
    return v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m["pou"] = "主程序"
    m["edge"] = "上升沿"
    m.update(kw)
    return ",".join(q(m[k]) for k in ORDER)


def table(*rows: str) -> str:
    return HEADER + "\n" + "\n".join(rows) + "\n"


def run(text: str, *extra: str) -> tuple[int, str]:
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = tc.main(["check", str(p), *extra])
    return rc, out.getvalue() + err.getvalue()


def codes(text: str, *extra: str) -> tuple[int, set[str], str]:
    rc, out = run(text, *extra)
    got = set(re.findall(r"\[\s*(TBL\d+)\]", out))
    SEEN.update(got)
    return rc, got, out


def one(r: str) -> tuple[int, set[str], str]:
    return codes(table(r))


# ---------------------------------------------------------------- 1. 常量与码表
print("\n== 1. 常量与码表 ==")
check("最多 100 个数据条目", tc.MAX_ENTRIES == 100)
check("FILL 下限 1", tc.FILL_MIN == 1)
check("FILL 上限 255", tc.FILL_MAX == 255)
check("头字占 2 个字", tc.HEAD_WORDS == 2)
check("TL 至少 1", tc.TL_MIN == 1)
check("N 上限与条目上限不是一个数", tc.FILL_MAX != tc.MAX_ENTRIES)
check("12 个检查码", len(tc.CHECK_CODES) == 12, str(len(tc.CHECK_CODES)))
check("码表从 TBL0 到 TBL11",
      list(tc.CHECK_CODES) == [f"TBL{i}" for i in range(12)])
check("每条码都有标题", all(c in tc.CODE_TITLE for c in tc.CHECK_CODES))
check("每条码都有级别", all(c in tc.SEVERITY for c in tc.CHECK_CODES))
check("四条查表写法", len(tc.FND_FORMS) == 4)
check("需要沿触发的是四条（不含 FILL）",
      set(tc.EDGE_REQUIRED) == {tc.ATT, tc.FND, tc.FIFO, tc.LIFO})

# ---------------------------------------------------------------- 2. 地址
print("\n== 2. 地址解析 ==")
a = tc.parse_addr("VW0")
check("VW0 是 V 区字", a and a["area"] == "V" and a["width"] == "W" and a["addr"] == 0)
a = tc.parse_addr("V100")
check("V100 不给宽度", a and a["width"] is None)
check("V100 算字地址", tc.is_word_addr(a))
check("VW200 算字地址", tc.is_word_addr(tc.parse_addr("VW200")))
check("VB200 不是字地址", not tc.is_word_addr(tc.parse_addr("VB200")))
check("VD200 不是字地址", not tc.is_word_addr(tc.parse_addr("VD200")))
check("MW10 是字地址", tc.is_word_addr(tc.parse_addr("MW10")))
check("小写 vw0 也认", tc.parse_addr("vw0") is not None)
check("乱写返回 None", tc.parse_addr("ABC") is None)
check("空串返回 None", tc.parse_addr("") is None)

# ---------------------------------------------------------------- 3. 指令名
print("\n== 3. 指令名 ==")
check("FILL", tc.parse_instr("FILL")[0] == tc.FILL)
check("FILL_N", tc.parse_instr("FILL_N")[0] == tc.FILL)
check("存储器填充", tc.parse_instr("存储器填充")[0] == tc.FILL)
check("ATT", tc.parse_instr("ATT")[0] == tc.ATT)
check("AD_T_TBL 是 ATT 的别名", tc.parse_instr("AD_T_TBL")[0] == tc.ATT)
check("填表", tc.parse_instr("填表")[0] == tc.ATT)
check("FIFO", tc.parse_instr("FIFO")[0] == tc.FIFO)
check("LIFO", tc.parse_instr("LIFO")[0] == tc.LIFO)
check("先入先出", tc.parse_instr("先入先出")[0] == tc.FIFO)
check("FND=", tc.parse_instr("FND=")[0] == tc.FND)
check("FND<>", tc.parse_instr("FND<>")[0] == tc.FND)
check("FND>", tc.parse_instr("FND>")[0] == tc.FND)
check("FND<", tc.parse_instr("FND<")[0] == tc.FND)
check("FND >= 带空格也认", tc.parse_instr("FND >=")[0] == tc.FND)
check("TBL_FIND 是别名", tc.parse_instr("TBL_FIND")[0] == tc.FND)
check("查表", tc.parse_instr("查表")[0] == tc.FND)
check("光写 FND 也认", tc.parse_instr("FND")[0] == tc.FND)
check("FND=1 这种带 CMD 的不认", tc.parse_instr("FND=1")[0] is None)
check("TABLE_XYZ 不认", tc.parse_instr("TABLE_XYZ")[0] is None)

# ---------------------------------------------------------------- 4. 触发
print("\n== 4. 触发方式 ==")
check("上升沿 → edge", tc.parse_edge("上升沿") == "edge")
check("下降沿 → edge", tc.parse_edge("下降沿") == "edge")
check("SM0.1 → edge", tc.parse_edge("SM0.1") == "edge")
check("脉冲 → edge", tc.parse_edge("脉冲") == "edge")
check("SM0.0 → always", tc.parse_edge("SM0.0") == "always")
check("常通 → always", tc.parse_edge("常通") == "always")
check("空 → none", tc.parse_edge("") == "none")
check("乱写 → unknown", tc.parse_edge("随便") == "unknown")

# ---------------------------------------------------------------- 5. TBL0
print("\n== 5. TBL0 ==")
rc, got, out = one(row(instr="TABLE_XYZ", tbl="VW0", tl="20", ec="5"))
check("认不出指令报 TBL0", "TBL0" in got, out[:200])
check("TBL0 退 1", rc == 1)
check("TBL0 文案列出八种写法", "FND<>" in out)
rc, got, out = one(row(pou="", instr="ATT", tbl="VW0", data="VW100", tl="20", ec="5"))
check("程序名空报 TBL0", "TBL0" in got)
check("只缺程序名不报别的", got == {"TBL0"}, str(got))

# ---------------------------------------------------------------- 6. TBL1
print("\n== 6. TBL1 地址 ==")
rc, got, out = one(row(instr="ATT", tbl="MW0", data="VW100", tl="20", ec="5"))
check("ATT 的 TBL 在 M 区报 TBL1", "TBL1" in got, out[:300])
check("TBL1 文案点出 VW", "VW" in out)
rc, got, out = one(row(instr="ATT", tbl="VB0", data="VW100", tl="20", ec="5"))
check("ATT 的 TBL 给字节地址报 TBL1", "TBL1" in got)
rc, got, out = one(row(instr="FILL_N", tbl="MW400", data="0", n="10"))
check("FILL 的 OUT 用 MW 合法", "TBL1" not in got, out[:300])
rc, got, out = one(row(instr="FILL_N", tbl="MB400", data="0", n="10"))
check("FILL 的 OUT 给字节报 TBL1", "TBL1" in got)
rc, got, out = one(row(instr="ATT", tbl="VW1", data="VW100", tl="20", ec="5"))
check("VW1 是奇数地址但仍是字地址、不报 TBL1", "TBL1" not in got, out[:300])
rc, got, out = one(row(instr="ATT", tbl="XX9", data="VW100", tl="20", ec="5"))
check("认不出地址报 TBL1", "TBL1" in got)

# ---------------------------------------------------------------- 7. TBL2/TBL3
print("\n== 7. TBL2 / TBL3 最大条目 ==")
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="150", ec="5"))
check("150 报 TBL2", "TBL2" in got, out[:300])
check("TBL2 文案给出 100", "100" in out)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="101", ec="5"))
check("101 也报", "TBL2" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="100", ec="5"))
check("100 是上限、不报", "TBL2" not in got, out[:300])
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="0", ec=""))
check("0 报 TBL3", "TBL3" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="1", ec="0"))
check("1 是下限、不报 TBL3", "TBL3" not in got, out[:300])

# ---------------------------------------------------------------- 8. TBL4
print("\n== 8. TBL4 表满 ==")
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="20"))
check("EC=TL 报 TBL4", "TBL4" in got, out[:300])
check("TBL4 文案提 SM1.4", "SM1.4" in out)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="21"))
check("EC>TL 也报", "TBL4" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="19"))
check("EC=TL-1 不报", "TBL4" not in got, out[:300])
rc, got, out = one(row(instr="FIFO", tbl="VW0", data="VW200", tl="20", ec="20"))
check("FIFO 不看表满（那是取不是填）", "TBL4" not in got, out[:300])

# ---------------------------------------------------------------- 9. TBL5
print("\n== 9. TBL5 空表 ==")
rc, got, out = one(row(instr="FIFO", tbl="VW0", data="VW200", tl="20", ec="0"))
check("FIFO 空表报 TBL5", "TBL5" in got, out[:300])
rc, got, out = one(row(instr="LIFO", tbl="VW0", data="VW200", tl="20", ec="0"))
check("LIFO 空表也报", "TBL5" in got)
rc, got, out = one(row(instr="FIFO", tbl="VW0", data="VW200", tl="20", ec="1"))
check("EC=1 不报", "TBL5" not in got, out[:300])
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="0"))
check("ATT 空表不报 TBL5", "TBL5" not in got, out[:300])

# ---------------------------------------------------------------- 10. TBL6
print("\n== 10. TBL6 沿触发 ==")
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", edge="常通",
                       tl="20", ec="5"))
check("常通报 TBL6", "TBL6" in got, out[:300])
check("TBL6 文案说每扫描一次", "每个扫描周期" in out)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", edge="",
                       tl="20", ec="5"))
check("没写触发也报", "TBL6" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", edge="上升沿",
                       tl="20", ec="5"))
check("上升沿不报", "TBL6" not in got, out[:300])
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="0", edge="SM0.1", tl="20", ec="5"))
check("SM0.1 不报", "TBL6" not in got, out[:300])
rc, got, out = one(row(instr="FILL_N", tbl="VW400", data="0", n="10", edge="SM0.0"))
check("FILL 常通不报（建表不在那一句里）", "TBL6" not in got, out[:300])

# ---------------------------------------------------------------- 11. TBL7
print("\n== 11. TBL7 查表起点 ==")
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="10", tl="20", ec="10"))
check("起点=EC 报 TBL7", "TBL7" in got, out[:300])
check("TBL7 文案说编号从 0 开始", "从 0 开始" in out)
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="9", tl="20", ec="10"))
check("起点=EC-1 不报", "TBL7" not in got, out[:300])
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="0", tl="20", ec="10"))
check("起点 0 不报（要扫全表就得设 0）", "TBL7" not in got, out[:300])
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="-1", tl="20", ec="10"))
check("负起点报 TBL7", "TBL7" in got)
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VB300",
                       istart="0", tl="20", ec="10"))
check("INDX 给字节地址报 TBL7", "TBL7" in got)
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="1", tl="20", ec="1"))
check("只有 1 条时起点 1 也报（空表边界）", "TBL7" in got, out[:300])
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", istart="99",
                       tl="20", ec="5"))
check("ATT 不看 INDX", "TBL7" not in got, out[:300])

# ---------------------------------------------------------------- 12. TBL8
print("\n== 12. TBL8 FILL 的 N ==")
rc, got, out = one(row(instr="FILL_N", tbl="VW400", data="0", n="300"))
check("300 报 TBL8", "TBL8" in got, out[:300])
check("TBL8 文案给出 1~255", "255" in out)
rc, got, out = one(row(instr="FILL_N", tbl="VW400", data="0", n="255"))
check("255 是上限、不报", "TBL8" not in got, out[:300])
rc, got, out = one(row(instr="FILL_N", tbl="VW400", data="0", n="0"))
check("0 报 TBL8", "TBL8" in got)
rc, got, out = one(row(instr="FILL_N", tbl="VW400", data="0", n="1"))
check("1 是下限、不报", "TBL8" not in got, out[:300])

# ---------------------------------------------------------------- 13. TBL9
print("\n== 13. TBL9 覆盖 TL ==")
att = row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="5")
fill0 = row(instr="FILL_N", tbl="VW0", data="0", n="5")
rc, got, out = codes(table(att, fill0))
check("FILL 从 VW0 起填报 TBL9", "TBL9" in got, out[:400])
check("TBL9 文案点出表格首址", "表格首址" in out)
fill2 = row(instr="FILL_N", tbl="VW2", data="0", n="21")
rc, got, out = codes(table(att, fill2))
check("FILL 从 EC（VW2）起填不报", "TBL9" not in got, out[:400])
fill400 = row(instr="FILL_N", tbl="VW400", data="0", n="10")
rc, got, out = codes(table(att, fill400))
check("FILL 在别处填不报", "TBL9" not in got, out[:400])
fill_end = row(instr="FILL_N", tbl="VW0", data="0", n="1")
rc, got, out = codes(table(att, fill_end))
check("N=1 只覆盖 VW0 也报", "TBL9" in got)
rc, got, out = codes(table(row(instr="FILL_N", tbl="VW0", data="0", n="5")))
check("表里没有表格首址时不报（无从比）", "TBL9" not in got, out[:300])
fnd = row(instr="FND=", tbl="VW0", ptn="10", indx="VW300", istart="0",
          tl="20", ec="5")
rc, got, out = codes(table(fnd, fill0))
check("首址只被查表引用也认得出", "TBL9" in got, out[:400])
fifo = row(instr="FIFO", tbl="VW0", data="VW200", tl="20", ec="5")
rc, got, out = codes(table(fifo, fill0))
check("首址只被 FIFO 引用也认得出", "TBL9" in got, out[:400])

# ---------------------------------------------------------------- 14. TBL10
print("\n== 14. TBL10 写回 ==")
rc, got, out = one(row(instr="FIFO", tbl="VW0", data="5", tl="20", ec="3"))
check("FIFO 的 DATA 填常量报 TBL10", "TBL10" in got, out[:300])
check("TBL10 文案说结果要写进去", "写进去" in out)
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="0",
                       istart="0", tl="20", ec="3"))
check("查表的 INDX 填常量报 TBL10", "TBL10" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="100", tl="20", ec="3"))
check("ATT 的 DATA 可以是常量", "TBL10" not in got, out[:300])
rc, got, out = one(row(instr="LIFO", tbl="VW0", data="VW200", tl="20", ec="3"))
check("LIFO 的 DATA 给地址不报", "TBL10" not in got, out[:300])

# ---------------------------------------------------------------- 15. TBL11
print("\n== 15. TBL11 宽度 ==")
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VD100", tl="20", ec="5"))
check("DATA 给双字报 TBL11", "TBL11" in got, out[:300])
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="VD100", indx="VW300",
                       istart="0", tl="20", ec="5"))
check("PTN 给双字报 TBL11", "TBL11" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VB100", tl="20", ec="5"))
check("DATA 给字节报 TBL11", "TBL11" in got)
rc, got, out = one(row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="5"))
check("DATA 给字不报", "TBL11" not in got, out[:300])
rc, got, out = one(row(instr="FND=", tbl="VW0", ptn="10", indx="VW300",
                       istart="0", tl="20", ec="5"))
check("PTN 给常量不报", "TBL11" not in got, out[:300])

# ---------------------------------------------------------------- 16. demo
print("\n== 16. demo 全覆盖 ==")
p = TMP / "demo.csv"
p.write_text(tc.DEMO, encoding="utf-8")
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = tc.main(["check", str(p)])
txt = out.getvalue()
got = set(re.findall(r"\[\s*(TBL\d+)\]", txt))
SEEN.update(got)
check("demo 能读进来", "表格指令核对" in txt, txt[:200])
check("demo 触发 12 个码", len(got) == 12, f"只有 {sorted(got)}")
check("demo 退 1", rc == 1, f"rc={rc}")
check("demo 十二行", "12 行" in txt, txt[:120])

# ---------------------------------------------------------------- 17. 干净表
print("\n== 17. 干净表退 0 ==")
clean = table(
    row(instr="FILL_N", tbl="VW2", data="0", n="21", tl="20"),
    row(instr="ATT", tbl="VW0", data="VW100", tl="20", ec="5"),
    row(instr="FND=", tbl="VW0", ptn="10", indx="VW300", istart="0", tl="20", ec="5"),
    row(instr="FIFO", tbl="VW0", data="VW200", tl="20", ec="5"),
    row(instr="LIFO", tbl="VW0", data="VW202", tl="20", ec="5"),
    row(instr="FILL_N", tbl="VW400", data="0", n="255"),
)
rc, got, txt = codes(clean)
check("干净表没有码", not got, str(got))
check("干净表退 0", rc == 0, f"rc={rc}")
check("干净表不出盲区段", "盲区" not in txt.split("边界")[0], txt[:400])
check("干净表仍有边界段", "边界（永远成立，不算盲区）" in txt)
check("干净表说没查出问题", "没查出问题" in txt)

# ---------------------------------------------------------------- 18. 盲区
print("\n== 18. 盲区退 2 ==")
rc, got, txt = codes(table(row(instr="ATT", tbl="VW0", data="VW100")))
check("缺条目数 → 退 2", rc == 2, f"rc={rc}")
check("盲区文案提最大条目", "最大条目" in txt)
check("盲区不是通过", "不是通过" in txt)
rc, got, txt = codes(table(row(instr="ATT", tbl="VW0", data="VW100",
                               tl="20", ec="5", edge="随便")))
check("触发认不出 → 退 2", rc == 2, f"rc={rc}")

# ---------------------------------------------------------------- 19. 输入错
print("\n== 19. 输入错退 3 ==")
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = tc.main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", rc == 3, f"rc={rc}")
check("提示找不到文件", "找不到文件" in err.getvalue())
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = tc.main(["check", str(TMP)])
check("给目录退 3", rc == 3)
rc, got, txt = codes("")
check("空文件退 3", rc == 3)
rc, got, txt = codes("程序,类型\n主程序,填表\n")
check("缺指令列退 3", rc == 3)
check("提示缺哪一列", "指令" in txt)
rc, got, txt = codes("程序,指令\n")
check("只有表头退 3", rc == 3)

# ---------------------------------------------------------------- 20. layout
print("\n== 20. layout ==")
lo = tc.render_layout("VW0", 20)
check("layout 有 TL", "最大条目 TL" in lo, lo[:300])
check("layout 有 EC", "实际条目 EC" in lo)
check("layout 算出 VW4~VW42", "VW4 ~ VW42" in lo)
check("layout 算出 44 字节", "44 字节" in lo)
check("layout 给出 INDX 范围 0~19", "0 ~ 19" in lo)
lo = tc.render_layout("VW100", 5)
check("换个首址也算对", "VW104 ~ VW112" in lo, lo[:300])
lo = tc.render_layout("ABC", 20)
check("首址认不出给提示", "认不出表格首址" in lo)
lo = tc.render_layout("VW0", None)
check("没给条目数给提示", "--entries" in lo)
lo = tc.render_layout("VW0", 200)
check("超 100 也照算但点出来", "超出" in lo)

# ---------------------------------------------------------------- 21. map
print("\n== 21. map ==")
m = tc.render_map()
check("map 有 100", "100" in m)
check("map 有 255", "255" in m)
check("map 有五种指令", all(k in m for k in ("FILL", "ATT", "FND", "FIFO", "LIFO")))
check("map 说 INDX 从 0", "从 0 开始" in m)
check("map 说未找到等于条目数", "等于当前条目数" in m)
check("map 说 SM1.4", "SM1.4" in m)
check("map 说 CMD 不要跨代搬", "CMD" in m)
check("map 说表格式不要跨代搬", "高一个字" in m)
check("map 没有 markdown 粗体", "**" not in m)

# ---------------------------------------------------------------- 22. 纪律
print("\n== 22. 边界纪律 ==")
check("BOUNDARY 里没有裸「盲区」", all("盲区" not in b for b in tc.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体", all("**" not in b for b in tc.BOUNDARY))
check("BOUNDARY 至少 8 条", len(tc.BOUNDARY) >= 8, str(len(tc.BOUNDARY)))
check("BOUNDARY 说清不读工程", any("不读工程" in b for b in tc.BOUNDARY))
check("BOUNDARY 说清 CMD 不接", any("CMD" in b for b in tc.BOUNDARY))
check("源码不判指针步长", "步长" not in SRC)

# ---------------------------------------------------------------- 23. JSON
print("\n== 23. JSON ==")
rc, out = run(clean, "--json")
data = json.loads(out)
check("JSON 有 rows", len(data["rows"]) == 6)
check("JSON 有 codes 12 条", len(data["codes"]) == 12)
check("JSON 有 boundary", len(data["boundary"]) >= 8)
check("JSON findings 为空", data["findings"] == [])
rc, out = run(table(row(instr="ATT", tbl="MW0", data="VW100", tl="20", ec="5")), "--json")
data = json.loads(out)
check("JSON findings 带 code", data["findings"][0]["code"] == "TBL1")

# ---------------------------------------------------------------- 24. 编码
print("\n== 24. GBK 读入 ==")
p = TMP / "gbk.csv"
p.write_bytes(table(row(instr="填表", tbl="VW0", data="VW100", tl="150", ec="5")).encode("gbk"))
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = tc.main(["check", str(p)])
check("GBK 表能读", rc == 1, f"rc={rc}")
check("GBK 表认出中文指令名", "填表" in out.getvalue())

# ---------------------------------------------------------------- 25. 覆盖率
print("\n== 25. 覆盖率 ==")
missing = [c for c in tc.CHECK_CODES if c not in SEEN]
check("每个 TBL 代码都被至少一个用例触发过", not missing, f"缺 {missing}")
for c in tc.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 12 条码", DOC.count("| TBL") >= 12, str(DOC.count("| TBL")))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
