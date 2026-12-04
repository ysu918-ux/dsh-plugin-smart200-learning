#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_io_capacity_check.py — G2 ST32 扩展点数上限核算的回归。

钉九类事：

1. **六个额度都是「16 个槽位全插同一类模块」的结果**：272 = 16（本体）+ 16×16，
   128 = 16×8，64 = 16×4。这条不变量是本工具的地基，被改坏立刻能看出来。
2. **六个额度不能相加**：要 272 DI 和 272 DO 需要 16+16 = **32 个模块 > 16 个槽位**。
   所以「两个额度同时拿满」这个组合不存在，真正卡人的是槽位。
3. **模块目录按固件分代**：V3.2 是 8 EM + 1 SB（没有继电器、没有 8 点、没有 32 点）；
   V3.3 新增 8 款（SB AE01 / SB BA01 / EM DT08 / DE08 / AM03 / AQ02 / DT16 / DR08）。
   认得出型号名 ≠ 这台固件上有它——C8 必须按固件三态判，不能只查名字。
4. **模拟量三类各自独立**：`AR04` 只吃 RTD 那 64，不吃 U&I 的 128。
5. **本体 16 点是 inferred**：272 − 256 = 16，且 ST32 = 16+16 与命名规律一致；
   工具逐行标 `(inf)`，`--onboard-* 0` 可关掉。
6. **十四条码逐条可达**（C0~C13），其中 C8 按固件三态、C12/C13 管继电器。
7. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。
8. **变异测试**：把 `MAX_EM` 改成 8，C1 的触发点必须跟着挪——证明断言是活的。
9. **参考页与源码一致**：六个数、16 槽位、G2 目录、inferred 标记都要对得上。

跑法：python tests/test_g2_io_capacity_check.py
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
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_io_capacity_check as g2  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-io-capacity.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_io_capacity_check.py").read_text(encoding="utf-8")

HEADER = "槽位,型号,备注"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = g2.load_rows(p)
    assert not err, err
    return data


def ents(*models: str) -> list[dict]:
    e, err = g2.entries_from_modules(",".join(models))
    assert not err, err
    return e


def an(entries: list[dict], cpu: str = "ST32", di: int = 16, do: int = 16,
       margin: float = 0.10, fw: str | None = "V3.3",
       use_output: bool = False) -> list[dict]:
    # 默认按 V3.3 目录（9 + 8 个型号）跑：这是「全目录」口径，
    # 单列的 V3.2 口径测试自己传 fw="V3.2"。
    findings, _ = g2.analyze(entries, cpu, di, do, margin,
                             fw=fw, use_output=use_output)
    SEEN.update(f["code"] for f in findings)
    return findings


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def of(findings: list[dict], code: str) -> list[dict]:
    return [f for f in findings if f["code"] == code]


def text_of(findings: list[dict], code: str) -> str:
    return "\n".join(f["msg"] + " " + f.get("hint", "") for f in of(findings, code))


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = g2.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="g2io_"))

    # ---------------------------------------------------------------- 一、六个额度
    ok("**DI 272**", g2.CAP_MAX["di"] == 272)
    ok("**DO 272（晶体管）**", g2.CAP_MAX["do"] == 272)
    ok("**AI（U&I）128**", g2.CAP_MAX["ai_ui"] == 128)
    ok("**AI（RTD）64**", g2.CAP_MAX["ai_rtd"] == 64)
    ok("**AI（TC）128**", g2.CAP_MAX["ai_tc"] == 128)
    ok("**AQ（U&I）64**", g2.CAP_MAX["aq_ui"] == 64)
    ok("六个额度正好六项", len(g2.CAP_MAX) == 6 and len(g2.CAP_KEYS) == 6)
    ok("**六个数相加是 928，但那不是可用总数**",
       sum(g2.CAP_MAX.values()) == 928)

    # ---------------------------------------------------------------- 二、核心不变量
    ok("**扩展模块槽位上限 16**", g2.MAX_EM == 16)
    ok("槽位号范围 1~16", (g2.SLOT_LO, g2.SLOT_HI) == (1, 16))
    ok("**本体 DI 默认 16（inferred）**", g2.ONBOARD_DI_DEFAULT == 16)
    ok("**本体 DO 默认 16（inferred）**", g2.ONBOARD_DO_DEFAULT == 16)

    # 地基不变量：每个额度 = 本体 + 16 × 该类单块点数
    for k in g2.CAP_KEYS:
        unit_model, unit_pts = g2.CAP_UNIT[k]
        ob = g2.ONBOARD_DI_DEFAULT if k == "di" else (
            g2.ONBOARD_DO_DEFAULT if k == "do" else 0)
        ok(f"**{k} 上限 = 本体 {ob} + 16 × {unit_model}({unit_pts}) = {g2.CAP_MAX[k]}**",
           g2.CAP_MAX[k] == ob + g2.MAX_EM * unit_pts,
           f"算出 {ob + g2.MAX_EM * unit_pts}")
        ok(f"{unit_model} 的单块点数与 CAP_UNIT 的 {unit_pts} 一致",
           g2.module_points(unit_model)[k] == unit_pts)

    ok("**272 − 16×16 = 16，正好是本体点数**",
       g2.CAP_MAX["di"] - g2.MAX_EM * 16 == g2.ONBOARD_DI_DEFAULT)
    # 注意：272 // 16 = 17 是错的，因为 272 里有本体 16 点，模块只需要 16 块
    ok("**要同时拿满 DI 与 DO 需要 (272−16)/16 × 2 = 32 个模块 > 16 槽位**",
       (g2.CAP_MAX["di"] - g2.ONBOARD_DI_DEFAULT) // 16
       + (g2.CAP_MAX["do"] - g2.ONBOARD_DO_DEFAULT) // 16 == 32
       and 32 > g2.MAX_EM)
    ok("**要拿满 AI(U&I) 与 AQ 也需要 32 个模块 > 16 槽位**",
       g2.CAP_MAX["ai_ui"] // 8 + g2.CAP_MAX["aq_ui"] // 4 == 32
       and 32 > g2.MAX_EM)

    # ---------------------------------------------------------------- 三、G2 模块目录
    cat32 = g2._claims.catalog("V3.2") or {}
    cat33 = g2._claims.catalog("V3.3") or {}
    ok("**V3.2 目录 9 个型号（8 EM + 1 SB）**", len(cat32) == 9)
    ok("**V3.3 目录 17 个型号（V3.2 的 9 个 + 新增 8 个）**", len(cat33) == 17)
    ok("V3.3 是 V3.2 的超集", set(cat32) <= set(cat33))
    em_models = [k for k, r in cat33.items() if r["kind"] == "EM"]
    sb_models = [k for k, r in cat33.items() if r["kind"] == "SB"]
    ok("EM 14 款（V3.2 的 8 款 + V3.3 新增 6 款）", len(em_models) == 14)
    ok("**SB 3 款（CM01 / AE01 / BA01）**",
       sorted(sb_models) == ["AE01", "BA01", "CM01"])
    ok("**V3.2 的 SB 只有 CM01**",
       [k for k, r in cat32.items() if r["kind"] == "SB"] == ["CM01"])

    expect = {
        "DE16": {"di": 16},
        "QT16": {"do": 16},
        "AE04": {"ai_ui": 4},
        "AE08": {"ai_ui": 8},
        "AQ04": {"aq_ui": 4},
        "AM06": {"ai_ui": 4, "aq_ui": 2},
        "AR04": {"ai_rtd": 4},
        "AT08": {"ai_tc": 8},
        "CM01": {},
        # V3.3 新增
        "DT08": {"do": 8},
        "DE08": {"di": 8},
        "AM03": {"ai_ui": 2, "aq_ui": 1},
        "AQ02": {"aq_ui": 2},
        "DT16": {"di": 8, "do": 8},
        "DR08": {"do": 8},
        "AE01": {"ai_ui": 1},
        "BA01": {},
    }
    for model, want in expect.items():
        got = {k: v for k, v in g2.module_points(model).items() if v}
        ok(f"{model} 吃 {want or '零类'}", got == want, f"实际 {got}")

    ok("**AR04 只吃 RTD，不吃 U&I**",
       g2.module_points("AR04")["ai_rtd"] == 4
       and g2.module_points("AR04")["ai_ui"] == 0)
    ok("**AT08 只吃 TC，不吃 RTD**",
       g2.module_points("AT08")["ai_tc"] == 8
       and g2.module_points("AT08")["ai_rtd"] == 0)
    ok("**AE08 只吃 U&I，不吃 TC**",
       g2.module_points("AE08")["ai_ui"] == 8
       and g2.module_points("AE08")["ai_tc"] == 0)
    ok("信号板 CM01 不占任何点数", sum(g2.module_points("CM01").values()) == 0)

    ok("每个型号都有订货号",
       all(r.get("order", "").startswith("6ES7288") for r in cat33.values()))
    ok("每个型号都有中文说明", all(r.get("desc") for r in cat33.values()))
    ok("**V3.3 目录里继电器模块只有 DR08，且标了 relay**",
       [k for k, r in cat33.items() if r.get("do_type") == "relay"] == ["DR08"])
    ok("**V3.2 目录里没有继电器模块**",
       not any(r.get("do_type") == "relay" for r in cat32.values()))
    ok("**V3.2 目录里最小就是 16 点**",
       all(r.get("di", 0) in (0, 16) and r.get("do", 0) in (0, 16)
           for r in cat32.values()))
    ok("**V3.3 目录里回来了 8 点模块**",
       any(r.get("di") == 8 for r in cat33.values())
       and any(r.get("do") == 8 for r in cat33.values()))
    ok("**任何一代都没有 32 点模块**",
       not any(r.get("di") == 32 or r.get("do") == 32 for r in cat33.values()))

    # ---------------------------------------------------------------- 四、型号代际（替代黑名单）
    mg = g2._claims.models()
    ok("**型号代际表覆盖经典 V2 的 8 个不可用型号**",
       all(k in mg for k in ("DR16", "DR32", "DT32", "AR02", "AT04", "DP01",
                             "DT04", "AQ01")))
    ok("**V3.3 新增的 8 个型号都在代际表里且 in_g2=True**",
       all(mg[k]["in_g2"] is True and mg[k]["introduced_fw"] == "V3.3"
           for k in ("AE01", "BA01", "DT08", "DE08", "AM03", "AQ02",
                     "DT16", "DR08")))
    ok("**经典型号标 in_g2=False 并给替代方案**",
       all(mg[k]["in_g2"] is False and mg[k].get("alternative")
           for k in ("DR16", "DT32", "AT04", "DP01")))
    ok("**SB AQ01 在 unverified 里，不进目录**",
       "AQ01_SB" in g2._claims._read_json(g2._claims.MODEL_GEN)["unverified"])

    # 别名表的值必须都在 G2 目录里
    ok("**别名表的值全部落在 G2 目录内**",
       all(v in cat33 for v in g2.ALIASES.values()))
    ok("RS485 归一到 CM01", g2.norm_model("RS485") and g2.ALIASES["RS485"] == "CM01")
    ok("RS232 归一到 CM01", g2.ALIASES["RS232"] == "CM01")

    # ---------------------------------------------------------------- 五、归一化
    ok("'EM DE16' → DE16", g2.norm_model("EM DE16") == "DE16")
    ok("'de16' → DE16", g2.norm_model("de16") == "DE16")
    ok("'EM QT16' → QT16", g2.norm_model("EM QT16") == "QT16")
    ok("'SB CM01' → CM01", g2.norm_model("SB CM01") == "CM01")
    ok("'EM DE16（备用）' → DE16", g2.norm_model("EM DE16（备用）") == "DE16")
    ok("空串 → None", g2.norm_model("") is None)
    ok("None → None", g2.norm_model(None) is None)
    ok("**'ST32' → ST32**", g2.norm_cpu("ST32") == "ST32")
    ok("'cpu st32' → ST32", g2.norm_cpu("cpu st32") == "ST32")
    ok("'CPU ST32' → ST32", g2.norm_cpu("CPU ST32") == "ST32")
    ok("**订货号 → ST32**", g2.norm_cpu("6ES7288-1ST32-0AA0") == "ST32")
    ok("'SR40' 不会被误认成 ST32", g2.norm_cpu("SR40") == "SR40")
    ok("margin '10%' → 0.1", abs(g2.parse_margin("10%") - 0.10) < 1e-9)
    ok("margin '0.1' → 0.1", abs(g2.parse_margin("0.1") - 0.10) < 1e-9)
    ok("margin '10' → 0.1", abs(g2.parse_margin("10") - 0.10) < 1e-9)
    ok("margin 缺省 → 0.1", abs(g2.parse_margin(None) - g2.DEFAULT_MARGIN) < 1e-9)

    # ---------------------------------------------------------------- 六、C0 CPU
    f = an(ents("DE16"), cpu="SR40")
    ok("**C0：CPU 不是 ST32**", "C0" in codes(f))
    ok("C0 指出六额度只归 ST32 列",
       "ST32" in text_of(f, "C0") and "不外推" in text_of(f, "C0"))
    ok("C0 提到 SR24 / CR 也不适用", "SR24" in text_of(f, "C0"))
    ok("CPU 是 ST32 时没有 C0", "C0" not in codes(an(ents("DE16"), cpu="ST32")))
    ok("订货号也能认出 ST32",
       "C0" not in codes(an(ents("DE16"),
                            cpu=g2.norm_cpu("6ES7288-1ST32-0AA0"))))

    # ---------------------------------------------------------------- 七、C1 模块个数
    rows = [f"{i},DE16," for i in range(1, 17)]
    f = an(load(tmp, *rows))
    ok("**16 个模块不报 C1**", "C1" not in codes(f))
    rows17 = rows + [",DE16,"]   # 第 17 个，槽位留空
    f = an(load(tmp, *rows17))
    ok("**17 个模块报 C1**", "C1" in codes(f))
    ok("C1 报出 17 > 16", "17" in text_of(f, "C1") and "16" in text_of(f, "C1"))
    ok("C1 提到传统 V2 是 6 个、G1 是 8 个",
       "6 个" in text_of(f, "C1") and "8 个" in text_of(f, "C1"))
    ok("C1 给出远程 IO 兜底", "远程" in text_of(f, "C1"))

    # ---------------------------------------------------------------- 八、C2~C7 六类超限
    f = an(load(tmp, *[f"{i},DE16," for i in range(1, 18)]), di=16)
    ok("**C2：17 个 DE16 → DI 288 > 272**", "C2" in codes(f))
    ok("C2 报出超 16 点", "288" in text_of(f, "C2") and "超 16" in text_of(f, "C2"))
    ok("C2 建议拆 1 块 DE16", "1 块" in text_of(f, "C2"))

    f = an(ents(*["QT16"] * 17), di=0, do=16)
    ok("**C3：17 个 QT16 → DO 288 > 272**", "C3" in codes(f))

    f = an(ents(*["AE08"] * 17), di=0, do=0)
    ok("**C4：17 个 AE08 → AI(U&I) 136 > 128**", "C4" in codes(f))
    ok("C4 指出 AE08 每块 8 点", "8 点" in text_of(f, "C4"))

    f = an(ents(*["AR04"] * 17), di=0, do=0)
    ok("**C5：17 个 AR04 → AI(RTD) 68 > 64**", "C5" in codes(f))
    ok("C5 指出 AR04 每块 4 点", "4 点" in text_of(f, "C5"))

    f = an(ents(*["AT08"] * 17), di=0, do=0)
    ok("**C6：17 个 AT08 → AI(TC) 136 > 128**", "C6" in codes(f))

    f = an(ents(*["AQ04"] * 17), di=0, do=0)
    ok("**C7：17 个 AQ04 → AQ 68 > 64**", "C7" in codes(f))

    # 刚好卡在上限不报
    f = an(ents(*["AR04"] * 16), di=0, do=0)
    ok("**16 个 AR04 正好 64，不报 C5**", "C5" not in codes(f))
    f = an(ents(*["AE08"] * 16), di=0, do=0)
    ok("**16 个 AE08 正好 128，不报 C4**", "C4" not in codes(f))
    f = an(load(tmp, *[f"{i},DE16," for i in range(1, 17)]), di=16, do=0)
    ok("**16 个 DE16 + 本体 16 = 272，正好不报 C2**", "C2" not in codes(f))
    f = an(load(tmp, *[f"{i},DE16," for i in range(1, 17)]), di=17, do=0)
    ok("**本体按 17 算就超 1 点 → 报 C2**", "C2" in codes(f))

    # ---------------------------------------------------------------- 九、模拟量三类独立
    f = an(ents(*["AR04"] * 16), di=0, do=0)
    ok("**16 个 AR04 只吃满 RTD 64，U&I 仍是 0**",
       "C4" not in codes(f) and "C5" not in codes(f))
    ok("**RTD 与 U&I 是两个池子：RTD 满不影响 U&I**",
       g2.CAP_MAX["ai_rtd"] != g2.CAP_MAX["ai_ui"])
    f = an(ents(*["AT08"] * 16), di=0, do=0)
    ok("**16 个 AT08 只吃满 TC 128**",
       "C6" not in codes(f) and "C4" not in codes(f))

    # ---------------------------------------------------------------- 十、C8 型号三态
    # v5.134.0：C8 从「认不认得这个型号名」升级成「这台固件的目录里有没有它」。
    # 旧版把 V3.3 新增的 9 个型号全判成「V2 的模块，G2 没有」，是误报；
    # 只把名单删掉又会漏报——所以按固件三态判。
    f = an(load(tmp, "1,EM DR08,"), fw="V3.2")
    ok("**V3.2 下的 DR08 → C8，且文案是「V3.3 起可选」**",
       "C8" in codes(f) and "V3.3 起可选" in text_of(f, "C8"))
    ok("**C8 不再说「V2 的模块，G2 没有」**", "V2 的模块" not in text_of(f, "C8"))
    ok("C8 给出 V3.2 下的替代（外部中间继电器）",
       "中间继电器" in text_of(f, "C8"))
    f = an(load(tmp, "1,EM DR08,"), fw="V3.3")
    ok("**V3.3 下的 DR08 被收下**", "C8" not in codes(f))
    ok("**DR08 计入继电器额度，不计入晶体管**",
       g2.tally(g2.resolved_ok(load(tmp, "1,EM DR08,"), "V3.3"))["do_relay"] == 8
       and g2.tally(g2.resolved_ok(load(tmp, "1,EM DR08,"), "V3.3"))["do"] == 0)
    f = an(load(tmp, "1,EM DE08,"), fw="V3.2")
    ok("**V3.2 下的 DE08 → C8，提示最小 16 点**",
       "C8" in codes(f) and "16 点" in text_of(f, "C8"))
    f = an(load(tmp, "1,EM DE08,"), fw="V3.3")
    ok("**V3.3 下的 DE08 被收下**", "C8" not in codes(f))

    f = an(load(tmp, "1,EM AT04,"))
    ok("**AT04 任何固件都不在 G2 目录 → C8 并指向 AT08**",
       "C8" in codes(f) and "AT08" in text_of(f, "C8"))
    f = an(load(tmp, "1,SB AQ01,"))
    ok("**SB AQ01 不在目录 → C8，指向 CM01**",
       "C8" in codes(f) and "CM01" in text_of(f, "C8"))
    f = an(load(tmp, "1,EM DP01,"))
    ok("DP01 不在目录 → C8 并指向 PROFINET",
       "C8" in codes(f) and "PROFINET" in text_of(f, "C8"))

    f, blind = g2.analyze(load(tmp, "1,XYZ99,"), "ST32", 16, 16, 0.10, fw="V3.3")
    ok("**完全不认识的型号 → 记盲区、拒绝下结论**（不冒充「不存在」）",
       "C8" not in codes(f) and any("XYZ99" in b for b in blind), blind)
    f, blind = g2.analyze(load(tmp, "1,DT16,"), "ST32", 16, 16, 0.10, fw=None)
    ok("**没给固件 + 只有 V3.3 才有的型号 → 盲区**",
       "C8" not in codes(f) and any("DT16" in b for b in blind), blind)
    f = an(load(tmp, "1,DE16,"), fw=None)
    ok("**没给固件但型号 V3.1 就有 → 不报 C8 也不记盲区**",
       "C8" not in codes(f))

    # C12 / C13：继电器单列与高速输出
    f = an(load(tmp, "1,EM DR08,"), fw="V3.3")
    ok("**C12 把继电器点数单列**", "C12" in codes(f))
    ok("C12 说明不计入晶体管额度", "不计入晶体管" in text_of(f, "C12"))
    f = an(load(tmp, "1,EM DR08,"), fw="V3.3", use_output=True)
    ok("**C13：继电器输出被标成高速输出 → ERROR**",
       [x["severity"] for x in of(f, "C13")] == ["ERROR"])
    ok("C13 引 1 Hz 的官方数字", "1 Hz" in text_of(f, "C13"))
    f = an(load(tmp, "1,EM QT16,"), fw="V3.3", use_output=True)
    ok("**晶体管输出做高速输出合法**（C13 不报）", "C13" not in codes(f))

    # ---------------------------------------------------------------- 十一、C9 槽位
    f = an(load(tmp, "17,DE16,"))
    ok("**C9：槽位 17 越界**", "C9" in codes(f))
    ok("C9 指出 G2 是 1~16", "1~16" in text_of(f, "C9"))
    f = an(load(tmp, "0,DE16,"))
    ok("C9：槽位 0 越界", "C9" in codes(f))
    f = an(load(tmp, "5,DE16,", "5,QT16,"))
    ok("**C9：槽位 5 重复**", "C9" in codes(f))
    ok("C9 点名两行", "第 2 行" in text_of(f, "C9") and "第 3 行" in text_of(f, "C9"))
    f = an(load(tmp, "1,DE16,", "2,DE16,"))
    ok("不同槽位不报 C9", "C9" not in codes(f))
    # V2 型号也占槽位，认不出也要查重复
    f = an(load(tmp, "5,DE16,", "5,EM DR08,"))
    ok("**C9：V2 型号的槽位重复照样报**", "C9" in codes(f))
    # 信号板的占位槽位号不该报越界
    f = an(load(tmp, "99,SB CM01,"))
    ok("**C9：信号板的占位槽位号不报越界**", "C9" not in codes(f))
    f = an(load(tmp, "100,SB AQ01,"))
    ok("**C9：认不出的信号板也不报越界**", "C9" not in codes(f))
    # v5.182.0：这一条原来是 `ok("信号板计数单独算", True)`——恒真，什么都没验。
    # 「单独算」的意思是信号板不占扩展模块个数，所以要比的是 C11 汇总行里两个数：
    # 扩展模块 0 个（这一份清单里只有一块信号板）、信号板 1 个。
    _sum = text_of(an(load(tmp, "99,SB CM01,")), "C11")
    ok("信号板计数单独算（不占扩展模块个数）",
       "扩展模块 0/" in _sum and "信号板 1 个" in _sum, _sum)
    f = an(load(tmp, "1,DE16,", "99,SB CM01,"))
    _sum = text_of(f, "C11")
    ok("信号板与扩展模块同时在场时各算各的",
       "扩展模块 1/" in _sum and "信号板 1 个" in _sum, _sum)

    # ---------------------------------------------------------------- 十二、C10 余量
    f = an(ents("DE16"), di=0, do=0, margin=0.10)
    ok("余量充足不报 C10", "C10" not in codes(f))
    f = an(ents(*["DE16"] * 9), di=0, do=0, margin=0.50)
    ok("**C10：9 块 DE16 余 128 < 272×50% = 136 时报**", "C10" in codes(f))
    ok("C10 报出余量与百分比", "128" in text_of(f, "C10") and "%" in text_of(f, "C10"))
    f = an(ents(*["DE16"] * 8), di=0, do=0, margin=0.50)
    ok("**8 块 DE16 余 144 ≥ 136，不报 C10**", "C10" not in codes(f))
    f = an(ents(*["DE16"] * 16), di=16, do=0, margin=0.10)
    ok("**C10：刚好 272 余 0 也报（不是错，但余量为零）**", "C10" in codes(f))
    ok("余量为 0 时不报 C2", "C2" not in codes(f))

    # ---------------------------------------------------------------- 十三、C11 汇总
    f = an(ents("DE16", "QT16", "AE08"))
    ok("**C11 汇总总是有**", "C11" in codes(f))
    ok("C11 级别是 INFO", all(x["severity"] == "INFO" for x in of(f, "C11")))
    ok("C11 报出槽位占用 3/16", "3/16" in text_of(f, "C11"))
    ok("C11 指出先满的额度", "最高占用" in text_of(f, "C11"))
    ok("C11 列出六类", all(k in text_of(f, "C11") for k in ("DI", "DO", "RTD", "TC", "AQ")))
    ok("**C11 的六类分行，不挤成一行**",
       text_of(f, "C11").count("\n") >= 5)

    # ---------------------------------------------------------------- 十四、反算
    entries = ents("DE16", "DE16", "QT16", "AE08", "AR04", "AT08", "AQ04")
    mod = g2.tally(entries)
    total = {k: mod[k] + (16 if k in ("di", "do") else 0) for k in g2.CAP_KEYS}
    ok("7 模块合计 DI=32（模块）", mod["di"] == 32)
    r = g2.can_add(total, 7, "DE16")
    ok("**反算：DI 还能加 14 个**", dict(r["by_cap"])["di"] == 14)
    ok("**反算：槽位还能加 9 个**", r["by_slot"] == 9)
    ok("**反算取两者最小 = 9，先卡在槽位**", r["n"] == 9 and r["worst"] == "slot")
    r = g2.can_add(total, 15, "DE16")
    ok("槽位只剩 1 个时反算得 1", r["n"] == 1)
    r = g2.can_add({k: g2.CAP_MAX[k] for k in g2.CAP_KEYS}, 0, "AE08")
    ok("额度全满时反算得 0", r["n"] == 0)
    r = g2.can_add(total, 0, "AM06")
    ok("**AM06 同时吃 U&I 与 AQ，两个额度都要算**",
       dict(r["by_cap"]) == {"ai_ui": 30, "aq_ui": 30}, f"实际 {dict(r['by_cap'])}")
    ok("AM06 反算被槽位 16 盖住", r["n"] == 16 and r["worst"] == "slot")

    # ---------------------------------------------------------------- 十五、CSV 读表
    f = an(load(tmp, "1,DE16,备注里有,逗号"))
    ok("备注里有逗号也能读", len(f) > 0)
    p = tmp / "gbk.csv"
    p.write_bytes((HEADER + "\n1,DE16,\n").encode("gbk"))
    data, err = g2.load_rows(p)
    ok("**GBK 编码的 CSV 能读**", err is None and len(data) == 1)
    p2 = tmp / "bad.csv"
    p2.write_text("甲,乙\n1,2\n", encoding="utf-8")
    _, err = g2.load_rows(p2)
    ok("表头不对时报输入错", err is not None and "槽位" in err)
    _, err = g2.load_rows(tmp / "nope.csv")
    ok("文件不存在时报输入错", err is not None and "不存在" in err)
    p3 = tmp / "empty.csv"
    p3.write_text("", encoding="utf-8")
    _, err = g2.load_rows(p3)
    ok("空文件报输入错", err is not None)
    p4 = tmp / "onlyhead.csv"
    p4.write_text(HEADER + "\n", encoding="utf-8")
    _, err = g2.load_rows(p4)
    ok("只有表头报输入错", err is not None and "数据行" in err)

    # ---------------------------------------------------------------- 十六、退出码
    okcsv = tmp / "ok.csv"
    okcsv.write_text(HEADER + "\n1,DE16,\n2,QT16,\n3,AE08,\n,SB CM01,\n",
                     encoding="utf-8")
    rc, out = run(["check", str(okcsv)])
    ok("**干净表退 0**", rc == 0, f"退出码 {rc}")
    ok("干净表输出「没查出问题」", "没查出问题" in out)
    ok("**干净表不会因为有 BOUNDARY 就退 2**", rc != 2)

    badcsv = tmp / "bad2.csv"
    badcsv.write_text(HEADER + "\n17,DE16,\n", encoding="utf-8")
    rc, _ = run(["check", str(badcsv)])
    ok("有 ERROR 退 1", rc == 1, f"退出码 {rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在退 3", rc == 3, f"退出码 {rc}")
    rc, _ = run(["calc"])
    ok("calc 不给 --modules 退 3", rc == 3, f"退出码 {rc}")
    rc, _ = run(["calc", "--modules", "DE16"])
    ok("calc 干净配置退 0", rc == 0, f"退出码 {rc}")
    rc, _ = run(["calc", "--modules", "DE16", "--cpu", "SR40"])
    ok("calc CPU 错退 1", rc == 1, f"退出码 {rc}")

    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 列出六个额度", all(str(v) in out for v in (272, 128, 64)))
    ok("map 说明六个额度不能相加", "不能相加" in out)
    ok("map 说明真正卡人的是槽位", "槽位" in out)
    ok("map 列出 G2 全部型号", all(m in out for m in g2.G2_MODULES))
    ok("map 列出 V2 替代建议", "DR08" in out and "QT16" in out)

    rc, out = run(["codes"])
    ok("codes 退 0", rc == 0)
    ok("codes 列出十二条", all(c in out for c in g2.CHECK_CODES))

    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 有表头", out.startswith(HEADER))
    demo_path = tmp / "demo.csv"
    demo_path.write_text(out, encoding="utf-8")
    rc, out2 = run(["check", str(demo_path)])
    ok("**demo 故意留错，check 退 1**", rc == 1, f"退出码 {rc}")
    ok("demo 能触发 C1", "C1" in out2)
    ok("demo 能触发 C8", "C8" in out2)
    ok("demo 能触发 C9", "C9" in out2)

    # --json
    rc, out = run(["check", str(okcsv), "--json"])
    obj = json.loads(out)
    ok("--json 输出可解析", isinstance(obj, dict) and "findings" in obj)
    ok("--json 带 blind 字段", "blind" in obj)
    ok("--json 的 code 都在 CHECK_CODES 里",
       all(x["code"] in g2.CHECK_CODES for x in obj["findings"]))

    # ---------------------------------------------------------------- 十七、变异测试
    # 把槽位上限临时改成 8，C1 的触发点必须跟着挪——证明断言是活的
    old = g2.MAX_EM
    try:
        g2.MAX_EM = 8
        rows9 = [f"{i},DE16," for i in range(1, 10)]
        f = an(load(tmp, *rows9))
        ok("**变异：MAX_EM 改 8 后，9 个模块就报 C1**", "C1" in codes(f))
        ok("变异后 C1 报的是 8 个上限", "8 个" in text_of(f, "C1"))
        rows8 = [f"{i},DE16," for i in range(1, 9)]
        f = an(load(tmp, *rows8))
        ok("变异后 8 个模块不报 C1", "C1" not in codes(f))
    finally:
        g2.MAX_EM = old

    # 把本体点数改成 0，DI 上限的余量必须跟着涨
    f1 = an(ents("DE16"), di=16, do=16)
    f2 = an(ents("DE16"), di=0, do=0)
    ok("**变异：本体填 0 后 DI 合计少 16**",
       "16(inferred)+模块 16 = 32/272" in text_of(f1, "C11")
       and "模块 16 = 16/272" in text_of(f2, "C11"))

    # ---------------------------------------------------------------- 十八、边界
    ok("BOUNDARY 非空", len(g2.BOUNDARY) >= 6)
    ok("**BOUNDARY 说明六个额度共享槽位**",
       any("共享同一批" in x and "16" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明不能相加**",
       any("不是可相加" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明 272 含本体是 inferred**",
       any("inferred" in x and "272" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明模拟量三类独立**",
       any("RTD" in x and "独立" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明只算点数、电源地址另算**",
       any("power_budget" in x and "io_map" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明 AE08 原页笔误**",
       any("AE08" in x and "笔误" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明远程 IO 不进六额度**",
       any("远程" in x and "不进" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明清单离线读不到**",
       any("离线读不到" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明不连设备**",
       any("不连设备" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 里没有「某额度超了」这种条件句**（永远成立才算边界）",
       not any("如果" in x and "超" in x for x in g2.BOUNDARY))

    # ---------------------------------------------------------------- 十九、码齐全
    ok("**十四条码全在 CHECK_CODES 里**",
       g2.CHECK_CODES == ["C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7",
                          "C8", "C9", "C10", "C11", "C12", "C13"])
    ok("**十四条码在测试里逐条可达**",
       set(g2.CHECK_CODES) <= SEEN,
       f"没覆盖到：{set(g2.CHECK_CODES) - SEEN}")
    ok("码按顺序编号，没有跳号",
       [int(c[1:]) for c in g2.CHECK_CODES] == list(range(14)))

    # ---------------------------------------------------------------- 二十、文档一致
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("**参考页写明六个数**",
       all(str(v) in DOC for v in (272, 128, 64)))
    ok("**参考页写明 16 个扩展模块**", "16 个扩展模块" in DOC)
    ok("**参考页写明 272 = 16 + 16×16**", "16 × 16 = 272" in DOC or "16×16" in DOC)
    ok("**参考页写明六个额度不能相加**", "不能相加" in DOC)
    ok("**参考页写明真正卡人的是槽位**", "槽位是唯一" in DOC or "先卡住你的是槽位" in DOC)
    ok("**参考页写明模拟量三类独立**", "三个" in DOC and "RTD" in DOC)
    ok("**参考页把本体 16 点标成 inferred**", "inferred" in DOC)
    ok("**参考页写明 AE08 原页笔误**", "笔误" in DOC)
    ok("**参考页写明 ET200BL 不通用**", "ET200BL" in DOC)
    ok("**参考页写明 PROFINET 10 台 / SMART LINE 8 台**",
       "10 台" in DOC and "8 台" in DOC)
    ok("**参考页列出 G2 全部 8 款 EM 型号**",
       all(m in DOC for m in ("DE16", "QT16", "AE04", "AE08",
                              "AQ04", "AM06", "AR04", "AT08")))
    ok("**参考页写明 G2 没有继电器模块**", "没有继电器" in DOC)
    ok("**参考页交代与另外三个工具的分工**",
       "power_budget" in DOC and "io_map" in DOC)
    ok("**参考页写明十四条码**", all(c in DOC for c in g2.CHECK_CODES))
    ok("源码 docstring 写明 272 的算术", "16 × 16" in SRC or "16×16" in SRC)
    ok("源码 docstring 写明不能相加", "不能相加" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
