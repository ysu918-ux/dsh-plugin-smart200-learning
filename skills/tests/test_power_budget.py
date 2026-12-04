#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_power_budget.py — 扩展能力与电源预算核对的回归。

钉九类事：

1. **官方计算示例必须逐项复现**：CPU SR40（V1.0）+ 3×EM DR08 + 1×EM DE08
   → 5V 465/740 余 275、24V 392/300 差 92。这是全包最硬的一条自证——
   算不出这四个数，工具就是错的。
2. **两本账分开算**：5V 够推不出 24V 够，反过来也一样。
3. **供电能力分代**：V1.0 是 740 mA、V2.0 起是 1400 mA（差一倍），
   而 740 是硬件额定值——换固件版本不换硬件解决不了。
4. **个数上限分代**：V1.0 = 4、V2.x = 6+1、V3.0 = 8+2；CR40/CR60 与 CRs 是 0。
5. **个数没超不等于带得动**：官方注里那句「模块连接个数还需要受 CPU 5V 电源
   预算限制」，所以 B2 与 B4 是两道独立的门，必须都能单独触发。
6. **DT 与 DR 的 24V 不是一回事**：DT 输出 0、DR 每点线圈 11 mA。
7. **5V 与 24V 的处理方式不同**：5V 只能拆模块、24V 可以外挂（不能并联）——
   文案里必须说清，否则用户会去外挂 5V。
8. **B8/B9 与 B2/B3 不重复报**：没有扩展能力的型号报一条就够。
9. **干净表退 0**：永远成立的边界说明不算盲区（第十二次钉这条）。

跑法：python tests/test_power_budget.py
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

import power_budget as pb  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "power-budget.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "power_budget.py").read_text(encoding="utf-8")

HEADER = "槽位,型号,备注"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def cfg(**kw) -> dict:
    base = {"cpu": None, "cpu_raw": None, "fw": None, "inputs": None,
            "margin": None}
    base.update(kw)
    return base


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = pb.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    hit = [f for f in findings if f["code"] == code]
    if hit:
        SEEN.add(code)
    return " / ".join(f["msg"] + " " + (f.get("action") or "") for f in hit)


def run(argv: list[str]) -> tuple[int, str]:
    """同时收 stdout 与 stderr（`calc` 的输入错现在印到 stderr）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = pb.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pwrtest_"))

    # ---- 1. 型号归一化 ------------------------------------------------- #
    print("== 1. 型号归一化 ==")
    for raw, want in (("EM DE08", ("EM", "DE08")), ("de08", (None, "DE08")),
                      ("EMDT16", ("EM", "DT16")), ("SB AQ01", ("SB", "AQ01")),
                      ("SB RS485/RS232", ("SB", "RS485")),
                      ("EM DP01", ("EM", "DP01")),
                      ("EM AE08", ("EM", "AE08"))):
        ok(f"{raw!r} → {want}", pb.norm_model(raw) == want, str(pb.norm_model(raw)))
    ok("型号乱写认不出", pb.norm_model("EM ZZ99")[1] is None)
    ok("CPU 归一化 SR40", pb.norm_cpu("cpu sr40") == "SR40")
    ok("CPU 归一化 CR20S → CR20s", pb.norm_cpu("CR20S") == "CR20s")
    ok("CPU 归一化带横线", pb.norm_cpu("SR-40") == "SR40")
    ok("CPU 乱写认不出", pb.norm_cpu("XYZ") == "XYZ")  # 归一化不管认不认识

    # ---- 2. 固件归一化 ------------------------------------------------- #
    print("== 2. 固件归一化 ==")
    for raw, want in (("V1", "V1"), ("1.0", "V1"), ("v2", "V2"), ("2.6", "V2"),
                      ("V2.8", "V2"), ("3.0", "V3"), ("V3", "V3")):
        ok(f"{raw!r} → {want}", pb.norm_fw(raw) == want, str(pb.norm_fw(raw)))
    ok("固件 9 认不出", pb.norm_fw("V9") is None)
    ok("固件空值认不出", pb.norm_fw("") is None)

    # ---- 3. 官方计算示例（最硬的一条） -------------------------------- #
    print("== 3. 官方计算示例逐项复现 ==")
    ex = [{"key": k} for k in ("DR08", "DR08", "DR08", "DE08")]
    t = pb.total_load(ex, 24)
    ok("**5V 合计 465 mA**", t["p5"] == 465, str(t["p5"]))
    ok("**24V 合计 392 mA**", t["p24"] == 392, str(t["p24"]))
    ok("其中本体 24 点输入 = 96 mA", t["p24_in"] == 96, str(t["p24_in"]))
    p5, p24 = pb.supply("V1", "SR40")
    ok("SR40 + V1.0 的 5V 是 740 mA", p5 == 740, str(p5))
    ok("24V 传感器电源 300 mA", p24 == 300, str(p24))
    ok("**5V 余 275 mA**", p5 - t["p5"] == 275)
    ok("**24V 差 92 mA**", t["p24"] - p24 == 92, str(t["p24"] - p24))
    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V1",
                   "--modules", "DR08,DR08,DR08,DE08", "--inputs", "24"])
    ok("calc 复现官方示例的四个数",
       "465" in out and "740" in out and "392" in out and "300" in out, out[:200])
    ok("calc 明确指出 24V 差 92 mA", "差 92 mA" in out)
    ok("calc 提醒外部 24V 不能并联", "不能与传感器电源并联" in out)

    # ---- 4. 供电能力分代 ----------------------------------------------- #
    print("== 4. 供电能力分代 ==")
    ok("V1 SR40 = 740 mA", pb.supply("V1", "SR40")[0] == 740)
    ok("**V2 SR40 = 1400 mA（差一倍）**", pb.supply("V2", "SR40")[0] == 1400)
    ok("V2 ST30 也是 1400（官方表行标签笔误，补齐）",
       pb.supply("V2", "ST30")[0] == 1400)
    ok("V2 SR60 = 1400", pb.supply("V2", "SR60")[0] == 1400)
    ok("CR40 的 5V 是 0（不是 None）", pb.supply("V2", "CR40")[0] == 0)
    ok("CR40 仍有 300 mA 24V", pb.supply("V2", "CR40")[1] == 300)
    ok("CR20s 的 5V 是 None", pb.supply("V2", "CR20s")[0] is None)
    ok("**CR20s 连 24V 都没有**", pb.supply("V2", "CR20s")[1] is None)
    ok("V1 表里没有 ST20（返回 None）", pb.supply("V1", "ST20")[0] is None)

    # ---- 5. 个数上限分代 ----------------------------------------------- #
    print("== 5. 个数上限分代 ==")
    ok("V1 = 4 + 1", pb.limits_for("V1", "SR40") == (4, 1))
    ok("V2 = 6 + 1", pb.limits_for("V2", "SR40") == (6, 1))
    ok("**V3 = 8 + 2**", pb.limits_for("V3", "SR40") == (8, 2))
    ok("CR40 = 0 + 0", pb.limits_for("V2", "CR40") == (0, 0))
    ok("CR60s = 0 + 0", pb.limits_for("V2", "CR60s") == (0, 0))
    ok("没给固件时按 V2 算", pb.limits_for(None, "SR40") == (6, 1))

    # v5.147.0：个数按**硬件代**，不跟 5V 供电表的桶走。
    # 桶把 3.1/3.2 并进 V3（因为 G2 的供电数字只读到 V3.3），而模块个数 G2 从 V3.1
    # 就是 16——一个桶装两件事，G2 的 V3.1/V3.2 机器会被按 G1 V3.0 的 8 个判。
    ok("V3.0（G1）= 8 + 2", pb.limits_for("V3.0", "ST40") == (8, 2))
    ok("**V3.1（G2）= 16 + 2**", pb.limits_for("V3.1", "ST32") == (16, 2))
    ok("**V3.2（G2）= 16 + 2**", pb.limits_for("V3.2", "ST32") == (16, 2))
    ok("V3.3（G2）= 16 + 2", pb.limits_for("V3.3", "ST32") == (16, 2))
    ok("V2.8 = 6 + 1（V2 的尾巴不分小版本）", pb.limits_for("V2.8", "ST40") == (6, 1))
    ok("fw_family 把桶名与原文都认得",
       [pb.fw_family(x) for x in ("V1", "V2", "V3", "G2V33", "V3.1", "3.0", "V2.8")]
       == ["V1", "V2", "V3.0", "G2", "G2", "V3.0", "V2"])
    ok("报告回显用户写的固件，不回显桶名", pb.fw_display("V3.2", "V3") == "V3.2")
    ok("没写固件时回显桶名", pb.fw_display(None, "V3") == "V3.0")
    f, _ = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="SR99", fw="V2"))
    ok("CPU 型号认不出 → B1", "B1" in codes(f))
    ok("B1 文案列出标准型与经济型", "CR20s" in msgs(f, "B1"))
    _ten = tuple(f"{i},EM DE16" for i in range(1, 11))
    f, _ = pb.check(load(tmp, *_ten), cfg(cpu="ST32", fw="V3", fw_raw="V3.2", inputs=16))
    ok("**G2 的 V3.2 上 10 个模块不报 B2**（上限 16，不是 G1 的 8）",
       "B2" not in codes(f), str(sorted(codes(f))))
    f, _ = pb.check(load(tmp, *_ten), cfg(cpu="ST40", fw="V3", fw_raw="V3.0", inputs=24))
    ok("V3.0 上 10 个模块必报 B2（上限 8）", "B2" in codes(f), str(sorted(codes(f))))
    ok("B2 文案回显用户写的 V3.0，而不是桶名以外的版本",
       "V3.0 上限是 8 个" in msgs(f, "B2"), msgs(f, "B2"))
    f, _ = pb.check(load(tmp, "1,SB DT04", "2,SB AQ01"),
                    cfg(cpu="SR40", fw="V2", inputs=24))
    ok("**V2.x 上 2 个信号板 → B3**", "B3" in codes(f), str(codes(f)))
    ok("B3 文案点出 V3.0 才有 2 个", "V3.0 是 2 个" in msgs(f, "B3"))
    f, _ = pb.check(load(tmp, "1,SB DT04", "2,SB AQ01"),
                    cfg(cpu="SR40", fw="V3", inputs=24))
    ok("V3.0 上 2 个信号板是合法的", "B3" not in codes(f))

    # ---- 6. 模块消耗（DT 与 DR 不是一回事） ---------------------------- #
    print("== 6. 模块消耗 ==")
    ok("DE08 = 105 / 32（8 点输入）", pb.module_load("DE08") == (105, 32))
    ok("DT08 = 120 / 0（晶体管输出不占 24V）", pb.module_load("DT08") == (120, 0))
    ok("**DR08 = 120 / 88（8×11 线圈）**", pb.module_load("DR08") == (120, 88))
    ok("DT16 = 145 / 32（8 点输入）", pb.module_load("DT16") == (145, 32))
    ok("DR16 = 145 / 120（8×4 + 8×11）", pb.module_load("DR16") == (145, 120))
    ok("DT32 = 185 / 64（16×4）", pb.module_load("DT32") == (185, 64))
    ok("**DR32 = 180 / 240（16×4 + 16×11）**", pb.module_load("DR32") == (180, 240))
    ok("AE04 = 80 / 40", pb.module_load("AE04") == (80, 40))
    ok("AQ04 = 60 / 75", pb.module_load("AQ04") == (60, 75))
    ok("AM06 = 80 / 60", pb.module_load("AM06") == (80, 60))
    ok("AR04 = 80 / 40", pb.module_load("AR04") == (80, 40))
    ok("AT04 = 80 / 40", pb.module_load("AT04") == (80, 40))
    ok("DP01 = 150 / 30", pb.module_load("DP01") == (150, 30))
    ok("SB AQ01 = 15 / 40", pb.module_load("AQ01") == (15, 40))
    ok("SB DT04 = 50 / 8", pb.module_load("DT04") == (50, 8))
    ok("SB RS485 = 50 / 0", pb.module_load("RS485") == (50, 0))
    ok("SB BA01 = 0 / 0（表 7 未列）", pb.module_load("BA01") == (0, 0))
    ok("**DT 换 DR 会让 24V 多出 11 mA/点**",
       pb.module_load("DR32")[1] - pb.module_load("DT32")[1] == 176)

    # ---- 7. 本体输入点数 ----------------------------------------------- #
    print("== 7. 本体输入点数 ==")
    ok("SR20/ST20 = 12", pb.CPU_DI["SR20"] == 12 and pb.CPU_DI["ST20"] == 12)
    ok("SR30/ST30 = 18", pb.CPU_DI["SR30"] == 18 and pb.CPU_DI["ST30"] == 18)
    ok("**SR40/ST40 = 24（官方示例印证）**",
       pb.CPU_DI["SR40"] == 24 and pb.CPU_DI["ST40"] == 24)
    ok("SR60/ST60 = 36", pb.CPU_DI["SR60"] == 36 and pb.CPU_DI["ST60"] == 36)

    # ---- 8. 两本账：5V 够 ≠ 24V 够 ------------------------------------- #
    print("== 8. 两本账 ==")
    rows = load(tmp, "1,EM DE08", "2,EM DT16")
    f, _ = pb.check(rows, cfg(cpu="SR40", fw="V2", inputs=24))
    ok("干净清单不报 B4/B5/B6/B7",
       not ({"B4", "B5", "B6", "B7"} & codes(f)))
    ok("干净清单给 B13 汇总", "B13" in codes(f))
    ok("B13 用 mA 不用 A（避免 1.14 A 与 740 mA 混着比）",
       "mA / 给" in msgs(f, "B13"))

    # 5V 够但 24V 超：V2 的 SR40 带 3×DR32
    rows = load(tmp, "1,EM DR32", "2,EM DR32", "3,EM DR32")
    f, _ = pb.check(rows, cfg(cpu="SR40", fw="V2", inputs=24))
    ok("5V 够而 24V 超时只报 B6", "B6" in codes(f) and "B4" not in codes(f))
    ok("**B6 指出可加外部 24V**", "外部 24V" in msgs(f, "B6"))
    ok("**B6 指出不能并联**", "不能与 CPU 的传感器电源并联" in msgs(f, "B6"))

    # ---- 9. B2 与 B4 是两道独立的门 ------------------------------------ #
    print("== 9. 个数与预算两道门 ==")
    five = load(tmp, "1,EM DE08", "2,EM DE08", "3,EM DE08", "4,EM DE08",
                "5,EM DE08")
    f, _ = pb.check(five, cfg(cpu="SR40", fw="V1", inputs=24))
    ok("V1.0 上 5 个模块 → B2", "B2" in codes(f))
    ok("B2 文案点出「个数没超不等于带得动」",
       "个数没超不等于带得动" in msgs(f, "B2"))
    ok("B2 文案给出三代上限", "V3.0 最多 8 个" in msgs(f, "B2"))

    # 个数没超但 5V 超：V1.0 上 4 个 DT32（正好 740）+ 信号板 DT04
    tight = load(tmp, "1,EM DT32", "2,EM DT32", "3,EM DT32", "4,EM DT32",
                 "5,SB DT04")
    f, _ = pb.check(tight, cfg(cpu="SR40", fw="V1", inputs=24))
    ok("**个数没超但 5V 超 → B4（第二道门）**",
       "B4" in codes(f) and "B2" not in codes(f), str(codes(f)))
    ok("B4 文案说「只能拆模块」", "必须拆下一些模块" in msgs(f, "B4"))
    ok("B4 文案说外部加不了 5V", "外部加不了" in msgs(f, "B4"))

    # ---- 10. 余量阈值 -------------------------------------------------- #
    print("== 10. 余量阈值 ==")
    near = load(tmp, "1,EM DT32", "2,EM DT32", "3,EM DT32", "4,EM DT32",
                "5,EM DT32", "6,EM DT32", "7,SB DT04")
    f, _ = pb.check(near, cfg(cpu="SR40", fw="V2", inputs=24))
    ok("5V 用到 1160/1400 → 余 17% → B5", "B5" in codes(f), str(codes(f)))
    ok("B5 文案给出百分比", "17%" in msgs(f, "B5"))
    f, _ = pb.check(near, cfg(cpu="SR40", fw="V2", inputs=24, margin=0.10))
    ok("阈值放到 10% 时 B5 不再报", "B5" not in codes(f))
    ok("超预算时不再补报余量不足（B4 与 B5 不叠加）",
       "B5" not in codes(pb.check(tight, cfg(cpu="SR40", fw="V1",
                                             inputs=24))[0]))

    # ---- 11. 经济型与 CR40 --------------------------------------------- #
    print("== 11. 经济型与 CR40 ==")
    f, _ = pb.check(rows, cfg(cpu="CR20s", fw="V2"))
    ok("CR20s 挂模块 → B8", "B8" in codes(f))
    ok("B8 文案点出「连 24V 传感器电源都没有」",
       "连 24V 传感器电源都没有" in msgs(f, "B8"))
    ok("**B8 时不重复报 B2/B3**", not ({"B2", "B3"} & codes(f)))
    f, _ = pb.check(rows, cfg(cpu="CR40", fw="V2"))
    ok("CR40 挂模块 → B9", "B9" in codes(f))
    ok("B9 文案说清 5V 一栏是 --", "--" in msgs(f, "B9"))
    ok("B9 时不重复报 B2/B3", not ({"B2", "B3"} & codes(f)))

    # ---- 12. B0 型号与类型 --------------------------------------------- #
    print("== 12. B0 型号与类型 ==")
    f, _ = pb.check(load(tmp, "1,EM ZZ99"), cfg(cpu="SR40", fw="V2"))
    ok("型号认不出 → B0", "B0" in codes(f))
    ok("B0 文案列出可填型号", "DE08" in msgs(f, "B0"))
    f, _ = pb.check(load(tmp, "1,EM AQ01"), cfg(cpu="SR40", fw="V2"))
    ok("**把信号板写成扩展模块 → B0**", "B0" in codes(f))
    ok("B0 文案点出「是信号板，不是扩展模块」",
       "是信号板，不是扩展模块" in msgs(f, "B0"))
    f, _ = pb.check(load(tmp, "1,SB DE08"), cfg(cpu="SR40", fw="V2"))
    ok("把扩展模块写成信号板 → B0", "B0" in codes(f))

    # ---- 13. B10 槽位 -------------------------------------------------- #
    print("== 13. B10 槽位 ==")
    f, _ = pb.check(load(tmp, "1,EM DE08", "1,EM DT08"), cfg(cpu="SR40", fw="V2"))
    ok("槽位重复 → B10", "B10" in codes(f))
    ok("B10 文案指出与第几行重复", "与第 2 行重复" in msgs(f, "B10"))
    f, _ = pb.check(load(tmp, "9,EM DE08"), cfg(cpu="SR40", fw="V2"))
    ok("槽位 9 越界 → B10", "B10" in codes(f))
    f, _ = pb.check(load(tmp, "8,EM DE08"), cfg(cpu="SR40", fw="V3"))
    ok("槽位 8 在 V3.0 上是合法的", "B10" not in codes(f))

    # ---- 14. B11 / B12 / B14 ------------------------------------------- #
    print("== 14. B11 / B12 / B14 ==")
    f, _ = pb.check(load(tmp, "1,EM DP01"), cfg(cpu="SR40", fw="V2", inputs=0))
    ok("DP01 → B11", "B11" in codes(f))
    ok("B11 文案给出 180 mA 这个上限", "180 mA" in msgs(f, "B11"))
    f, _ = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="SR40", fw="V2", inputs=30))
    ok("输入点数超本体 → B12", "B12" in codes(f))
    ok("B12 文案提醒别把模块输入重复算",
       "重复计算" in msgs(f, "B12"))
    f, _ = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="ST20", fw="V1"))
    ok("ST20 + V1.0 → B14", "B14" in codes(f))
    ok("**B14 时不重复报 B9**", "B9" not in codes(f), str(codes(f)))
    f, _ = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="ST20", fw="V2"))
    ok("ST20 + V2.0 是合法的", "B14" not in codes(f))

    # ---- 15. 盲区 ------------------------------------------------------ #
    print("== 15. 盲区 ==")
    f, blind = pb.check(load(tmp, "1,EM DE08"), cfg())
    ok("没给 CPU 时报盲区", any("CPU" in b for b in blind))
    ok("没给 CPU 时不报 B1（没给不等于填错）", "B1" not in codes(f))
    f, blind = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="SR40"))
    ok("没给固件时报盲区并说明差一倍", any("740" in b for b in blind))
    f, blind = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="SR40", fw="V3"))
    ok("V3.0 报「5V 供电能力属推算」的盲区",
       any("推算" in b for b in blind))
    f, blind = pb.check(load(tmp, "1,EM DE08"), cfg(cpu="SR40", fw="V2"))
    ok("没给 --inputs 时说明按满配算", any("满配" in b for b in blind))

    # ---- 16. 退出码 ---------------------------------------------------- #
    print("== 16. 退出码 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n1,EM DE08\n2,EM DT16\n", encoding="utf-8-sig")
    rc, out = run(["check", str(clean), "--cpu", "SR40", "--fw", "V2",
                   "--inputs", "24"])
    ok("干净清单退 0", rc == 0, f"rc={rc}")
    ok("干净清单输出「没有发现问题」", "没有发现问题" in out)
    ok("干净清单不因 BOUNDARY 退 2（第十二次钉这条）",
       "没查到（盲区）" not in out)
    ok("BOUNDARY 单独渲染成「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)
    ok("全 INFO 时单独列成「提示」，不混进「问题」", "提示" in out)
    rc, _ = run(["check", str(clean)])
    ok("什么都不给 → 退 2（有盲区，不是通过）", rc == 2, f"rc={rc}")
    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--fw", "V9"])
    ok("固件认不出 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--margin", "很久"])
    ok("余量阈值认不出 → 退 3", rc == 3)
    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n1,EM ZZ99\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(bad), "--cpu", "SR40", "--fw", "V2"])
    ok("有 ERROR → 退 1", rc == 1)

    # ---- 17. JSON 输出 ------------------------------------------------- #
    print("== 17. JSON 输出 ==")
    rc, out = run(["check", str(bad), "--cpu", "SR40", "--fw", "V2", "--json"])
    data = json.loads(out)
    ok("JSON 有 findings 与 blind", "findings" in data and "blind" in data)
    ok("JSON 里的码与文本模式一致",
       any(f["code"] == "B0" for f in data["findings"]))
    ok("JSON 里每条都有 basis 与 confidence",
       all("basis" in f and "confidence" in f for f in data["findings"]))

    # ---- 18. demo 与 calc 的用法 --------------------------------------- #
    print("== 18. demo / calc / map ==")
    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 第一行是表头", out.startswith("槽位,"))
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(pb.DEMO, encoding="utf-8")
    rc, out = run(["check", str(demo_csv), "--cpu", "SR40", "--fw", "V1",
                   "--inputs", "24"])
    covered = set(re.findall(r"\] (B\d+) ", out))
    want = {"B0", "B2", "B3", "B4", "B6", "B10", "B13"}
    ok("demo 覆盖 B0 + B2/B3/B4/B6 + B10 + B13",
       want <= covered, f"缺 {sorted(want - covered)}")
    ok("demo 退 1", rc == 1)
    ok("CHECK_CODES 与源码里实际用到的码一致",
       set(pb.CHECK_CODES) == set(re.findall(r'add\("(B\d+)"', SRC)))
    ok("CHECK_CODES 无重复", len(pb.CHECK_CODES) == len(set(pb.CHECK_CODES)))
    ok("检查码前缀 B 未被其他脚本占用",
       all(not re.search(r'"B\d+"', (ROOT / "scripts" / f).read_text(encoding="utf-8"))
           for f in ("io_map.py", "modbus_master_check.py",
                     "profinet_idev_check.py", "analog_cfg_check.py")))

    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V2", "--modules", "AE04",
                   "--sb", "AQ01", "--inputs", "24"])
    ok("calc 支持 --sb 单独给信号板", "AQ01" in out)
    ok("calc 给出个数行", "个数：" in out)
    rc, out = run(["calc", "--cpu", "SR40", "--modules", "ZZ99"])
    ok("calc 型号认不出时退 3", rc == 3, f"rc={rc}")
    ok("calc 型号认不出时提示看 map", "map" in out)
    rc, out = run(["calc"])
    ok("calc 不带参数时给用法", "用法" in out)
    ok("calc 不带参数退 3（不是 0）", rc == 3, f"rc={rc}")
    rc, out = run(["calc", "--cpu", "SR99"])
    ok("calc CPU 认不出退 3", rc == 3, f"rc={rc}")
    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V9"])
    ok("calc 固件认不出时退 3", rc == 3)
    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 列出三代个数上限", "V3" in out and "8" in out)
    ok("map 写出官方示例的四个数",
       "465" in out and "392" in out and "275" in out and "92" in out)
    ok("map 写出 DT 与 DR 的区别", "DT 与 DR 的 24V 不是一回事" in out)

    # ---- 19. 文档与源码同步 -------------------------------------------- #
    print("== 19. 文档与源码同步 ==")
    ok("文档存在且提到工具名", "power_budget.py" in DOC)
    ok("文档写清 V1.0 是 740 mA", "740 mA" in DOC)
    ok("文档写清 V2.0 起是 1400 mA", "1400 mA" in DOC)
    ok("文档写清 V1.0 只 4 个、V2.x 6 个、V3.0 8 个",
       "**4**" in DOC and "**6**" in DOC and "**8**" in DOC)
    ok("文档写清 24V 是 300 mA", "300 mA" in DOC)
    ok("文档写清每点输入 4 mA、继电器线圈 11 mA",
       "4 mA / 点" in DOC and "11 mA / 点" in DOC)
    ok("文档写清 5V 只能拆模块", "必须拆下一些模块" in DOC)
    ok("文档写清 24V 可外挂但不能并联", "不能与 CPU 的传感器电源并联" in DOC)
    ok(f"文档列出全部 {len(pb.CHECK_CODES)} 个检查码",
       all(f"| {c} |" in DOC for c in pb.CHECK_CODES))
    ok("文档码表标题的条数与 CHECK_CODES 一致",
       f"B 系列码表（{len(pb.CHECK_CODES)} 条）" in DOC)
    ok("文档有边界与盲区一节", "边界与盲区" in DOC)
    ok("文档有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("源码常量与文档一致：P24_ALL=300", "P24_ALL = 300" in SRC)
    ok("源码常量与文档一致：DEFAULT_MARGIN=0.20",
       "DEFAULT_MARGIN = 0.20" in SRC)
    ok("BOUNDARY 是常量且单独渲染（不是盲区）",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(pb.BOUNDARY) >= 5)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
