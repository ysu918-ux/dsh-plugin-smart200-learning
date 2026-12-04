#!/usr/bin/env python3
"""型号写法一致性门禁：五个 `parse_cpu` 必须给出同一个答案。

为什么需要这个文件
------------------
包里有五份独立的 `parse_cpu`（`int_check` / `pto_check` / `dio_wire_check` /
`store_check` / `web_check`），因为每个脚本都只依赖标准库、互相不 import。
它们各自演化，于是同一个输入给出四种答案：

    CR20s   → int: CR20s   pto: CR20s   dio: None（认不出）  store: CR20   web: CR20
    CR40s   → int: None    pto: None    dio: None           store: CR40   web: CR40
    SR-60   → int: SR60    pto: SR60    dio: None           store: None   web: None

三种毛病，第三条最要命：

1. **合法型号被拒**：`CR20s` / `CR40s` 都是官方型号，`dio_wire_check` 回
   「认不出 CPU 型号」。用户照着铭牌抄，反而被判错。
2. **同一个输入有的认有的不认**：`SR-60` 只有两个脚本去连字符。
3. **两台机器被合成一台**：`store_check` / `web_check` 把 s 吞掉，`CR40s` 被
   当成 `CR40`。而官方《通过软件更新固件》materialaggregation_134 明确写着
   **「V2.3 版本不适用于 CR40 和 CR 60 CPU」**、**「CPU CR40 和 CPU CR60
   紧凑型 CPU 有 Micro SD 卡槽」**——差一个 s，固件更新方式正好相反：
   CR40 只能用卡，CR40s 只能用软件 + RS485。按名字猜必错。

所以规则收成一条（紧凑型的 s 有两层意思，别当噪声处理）：

    规范名 = (ST|SR|CR) + 两位数字，空格与连字符先去掉。
    ST / SR 不带 s。
    CR20s / CR30s：s 是名字的一部分，CR20 / CR30 不是型号。
    CR40 / CR40s、CR60 / CR60s：两台不同的机器，都收，s 保留。

紧凑型一共六个型号。这条规则写进五处 docstring，由本文件卡住。

跑法：`python tests/test_cpu_model_parse.py`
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


import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import dio_wire_check  # noqa: E402
import firmware_update_check  # noqa: E402
import int_check  # noqa: E402
import pto_check  # noqa: E402
import store_check  # noqa: E402
import web_check  # noqa: E402

PASS = 0
FAIL = 0

# 五份实现，按包内出现顺序；名字只用于报错时点出来是谁不一致
IMPLS = [
    ("int_check", int_check),
    ("pto_check", pto_check),
    ("dio_wire_check", dio_wire_check),
    ("store_check", store_check),
    ("web_check", web_check),
]

VM_DOC = (ROOT / "references" / "version-matrix.md").read_text(encoding="utf-8")
CATALOG = (ROOT / "references" / "tool-catalog.md").read_text(encoding="utf-8")

# 标准型八款 + G2 两款
STD = ["ST20", "ST30", "ST40", "ST60", "SR20", "SR30", "SR40", "SR60", "ST32", "SR24"]
# 紧凑型六款：四个带 s 的（无卡槽）+ 两个不带的（有卡槽，固件只到 V2.2）
CR_S = ["CR20s", "CR30s", "CR40s", "CR60s"]
CR_NO_S = ["CR40", "CR60"]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def all_parse(v):
    """五份实现各自的结果，按 IMPLS 顺序。"""
    return [m.parse_cpu(v) for _, m in IMPLS]


def main() -> int:
    # ---- 1. 五份实现口径一致 ------------------------------------------ #
    print("== 1. 五份实现口径一致 ==")
    check("正好五份 parse_cpu", len(IMPLS) == 5, f"{len(IMPLS)}")
    for name, mod in IMPLS:
        check(f"{name} 有 parse_cpu", hasattr(mod, "parse_cpu"))

    LEGAL = {m: m for m in STD + CR_S + CR_NO_S}
    LEGAL.update({
        # 大小写、空格、连字符都不该影响；s 的大小写归一成小写
        "st40": "ST40", " sr24 ": "SR24", "SR-60": "SR60", "st 20": "ST20",
        "cr30S": "CR30s", "CR-40S": "CR40s", "cr60S": "CR60s", "CR-20s": "CR20s",
    })
    for raw, want in LEGAL.items():
        got = all_parse(raw)
        check(f"「{raw}」五份一致 = {want}", got == [want] * 5, f"{got}")

    # 非型号：五份都要拒，一个都不许「猜一个最像的」
    ILLEGAL = [
        # CR20 / CR30 不带 s 不是型号（官方只有 CR20s / CR30s）
        "CR20", "CR30",
        # 标准型不带 s
        "ST40s", "ST20s", "SR24s", "SR60s",
        "", "   ", "S7-200", "FX3U", "CPU", "ST4", "ST400", "ST", "CR",
        "6ES7288-1ST40-0AA0", "ST40-0AA0",
    ]
    for raw in ILLEGAL:
        got = all_parse(raw)
        check(f"「{raw}」五份一致认不出", got == [None] * 5, f"{got}")

    # ---- 2. 紧凑型六个型号，一个都不能少 ------------------------------ #
    # 这条是本次的核心：以前 dio 认不出 CR20s/CR40s，store/web 把 CR40s 合成 CR40。
    print("\n== 2. 紧凑型六个型号一个都不能少 ==")
    check("带 s 的四个都在", len(CR_S) == 4, str(CR_S))
    check("不带 s 的两个都在", len(CR_NO_S) == 2, str(CR_NO_S))
    for m in CR_S + CR_NO_S:
        got = all_parse(m)
        check(f"{m} 五份都认得出且不改名", got == [m] * 5, str(got))
    for m in ("CR20", "CR30"):
        got = all_parse(m)
        check(f"{m} 不是型号（官方只有 {m}s）", got == [None] * 5, str(got))

    # ---- 3. CR40 与 CR40s 不许合并 ------------------------------------ #
    # 这两台机器的固件更新方式正好相反：CR40 只能用卡，CR40s 只能用软件 + RS485。
    # 谁把 s 当噪声吞掉，谁就在这一步红。
    print("\n== 3. CR40 与 CR40s 不许合并 ==")
    for base in ("CR40", "CR60"):
        a = all_parse(base)
        b = all_parse(base + "s")
        check(f"{base} 与 {base}s 都是型号", a[0] is not None and b[0] is not None,
              f"{a[0]} / {b[0]}")
        check(f"{base} 与 {base}s 答案不同", a[0] != b[0], f"都是 {a[0]}")
        check(f"{base}s 保留了 s", b[0].endswith("s"), str(b[0]))

    # ---- 4. 与 firmware_update_check 的型号表同源 --------------------- #
    # 那个脚本是「紧凑型六个」这条事实的落地实现（它的 docstring 与报错文案
    # 都逐字引了官方页）。两边型号集合对不上，说明有一边在单独演化。
    print("\n== 4. 与 firmware_update_check 的型号表同源 ==")
    fw_keys = set(firmware_update_check.MODELS)
    fw_cr = {k for k in fw_keys if k.startswith("CR")}
    fw_cr_lower = {k.replace("S", "s") for k in fw_cr}
    check("固件页的紧凑型正好六个", len(fw_cr) == 6, str(sorted(fw_cr)))
    check("固件页的紧凑型集合 == 本门禁的六个",
          fw_cr_lower == set(CR_S + CR_NO_S),
          f"{sorted(fw_cr_lower)} vs {sorted(CR_S + CR_NO_S)}")
    for m in CR_S + CR_NO_S:
        check(f"parse_cpu 认得的 {m} 在固件页表里", m in fw_cr_lower)
    for m in ("CR20", "CR30"):
        check(f"固件页也不收 {m}", m.upper() not in fw_cr)

    # ---- 5. 五份 docstring 都声明了这条规则 --------------------------- #
    # 防的是「以后只改一处」：任何一份单独改回旧写法，这里和上面都会红。
    print("\n== 5. 五份 docstring 都声明了统一规则 ==")
    for name, mod in IMPLS:
        doc = mod.parse_cpu.__doc__ or ""
        check(f"{name} docstring 提「全包统一」", "全包统一" in doc,
              doc[:40].replace("\n", " "))
        check(f"{name} docstring 提 CR20s 与 CR40s",
              "CR20s" in doc and "CR40s" in doc, doc[:40].replace("\n", " "))
        check(f"{name} docstring 点明「两台不同的机器」", "两台不同的机器" in doc,
              doc[:40].replace("\n", " "))
    heads = {m.parse_cpu.__doc__.strip().splitlines()[0] for _, m in IMPLS}
    check("五份 docstring 首句完全相同", len(heads) == 1, str(heads))

    # ---- 6. 文档里写了这条规则，并且引了官方原文 ---------------------- #
    print("\n== 6. 文档里写了这条规则 ==")
    check("version-matrix.md 写「型号写法只有一条规则」",
          "型号写法只有一条规则" in VM_DOC)
    check("version-matrix.md 写 CR20/CR30 不是型号",
          "`CR20` / `CR30` 不是型号" in VM_DOC)
    check("version-matrix.md 写 CR40 与 CR40s 是两台机器",
          "两台不同的机器" in VM_DOC)
    check("version-matrix.md 引了官方原文「V2.3 版本不适用于 CR40」",
          "V2.3 版本" in VM_DOC and "不适用于 CR40" in VM_DOC)
    check("version-matrix.md 引了官方原文「有 Micro SD 卡槽」",
          "Micro SD 卡槽" in VM_DOC)
    check("version-matrix.md 写了连字符与空格先去掉", "连字符" in VM_DOC)
    check("version-matrix.md 指名本门禁文件", "test_cpu_model_parse.py" in VM_DOC)
    check("version-matrix.md 点明紧凑型一共六个", "六个" in VM_DOC)
    check("tool-catalog.md 收录本门禁", "test_cpu_model_parse.py" in CATALOG)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
