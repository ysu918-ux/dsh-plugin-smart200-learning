#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_aq_check.py — 模拟量输出换算与量程核对的回归。

钉八类事：

1. **输出码值刻度与输入侧同一把尺**：0~20 mA ↔ 0~27648、±10 V ↔ ±27648，
   而 **4 mA 落在 5530 不是 0**。按 0 起点算 4~20 mA 会整体低 20%。
2. **只有两档硬件量程**（±10 V、0~20 mA）；`4-20ma` 与 `0-10v` 是**软件子区间**，
   靠程序映射到 5530~27648 / 0~27648——工具必须把「性质」标出来。
3. **双向换算算得对**：工程量 → 码值、码值 → 工程量，逐点手算核对
   （4~20 mA 0~50 Hz 给 25 → 16589 → 12.00 mA → 60.0%）。
4. **11 位分辨率**：2048 档、**13.5 个码一档**，`quantize` 要落在档上；
   精度 ±0.5% FS = **±138 个码**。
5. **负载是硬指标**：电流 ≤500 Ω、电压 ≥1 kΩ，两个方向都要单独触发。
6. **八条码逐条可达**：O0/O1/O2/O3/O4/O5/O6/O7，其中 O1 有「写成 AIW」
   与「奇数字地址」两种形态；O3 不能被 O0 抢先吃掉（v5.43.0 修）。
7. **四种退出码**：0 干净 / 1 有问题 / 2 有盲区（不是通过）/ 3 输入错。
8. **干净表退 0**：永远成立的边界说明不算盲区（第十四次钉这条）。

跑法：python tests/test_aq_check.py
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
import inspect
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import aq_check as aq  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "aq-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "aq_check.py").read_text(encoding="utf-8")

HEADER = "通道,地址,量程,下限,上限,目标,单位,负载"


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
    data, err = aq.load_rows(p)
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
    """同时收 stdout 与 stderr。

    v5.180.0 起 `calc` 的输入错改成 `raise _BadInput` → main 印到 **stderr** 并退 3，
    而这里原先只 redirect stdout，错误文本就看不见了。两股流并成一份看。
    """
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = aq.main(argv)
    return rc, buf.getvalue()


def near(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="aqtest_"))

    # ---- 1. 常量 ------------------------------------------------------- #
    print("== 1. 常量 ==")
    ok("满量程 27648", aq.FULL == 27648)
    ok("**4 mA 零点 5530（不是 0）**", aq.ZERO_4MA == 5530)
    ok("分辨率 11 位", aq.BITS == 11)
    ok("2048 档", aq.STEPS == 2048)
    ok("**13.5 个码一档**", near(aq.STEP_CODES, 13.5))
    ok("精度 ±0.5% FS（25 ℃）", aq.ACC_25C == 0.005)
    ok("精度 ±1.0% FS（宽温）", aq.ACC_WIDE == 0.010)
    ok("**±0.5% FS = ±138 个码**", near(aq.acc_codes(), 138.24, 1e-9))
    ok("±1.0% FS = ±276 个码", near(aq.ACC_WIDE * aq.FULL, 276.48, 1e-9))
    ok("电压负载下限 1 kΩ", aq.LOAD_MIN_V == 1000)
    ok("**电流负载上限 500 Ω**", aq.LOAD_MAX_I == 500)

    # ---- 2. 量程归一化 ------------------------------------------------- #
    print("== 2. 量程归一化 ==")
    for raw, want in (("4-20ma", "4-20ma"), ("4~20mA", "4-20ma"),
                      ("4-20", "4-20ma"), ("420ma", "4-20ma"),
                      ("0-20ma", "0-20ma"), ("0~20mA", "0-20ma"),
                      ("20ma", "0-20ma"), ("±10v", "±10v"),
                      ("+-10v", "±10v"), ("-10-10v", "±10v"),
                      ("10-10v", "±10v"), ("0-10v", "0-10v"),
                      ("0~10V", "0-10v"), ("4毫安", None)):
        ok(f"{raw!r} → {want}", aq.norm_range(raw) == want,
           str(aq.norm_range(raw)))
    ok("写「电流」这种描述文字认不出", aq.norm_range("电流") is None)
    ok("空值认不出", aq.norm_range("") is None)
    ok("None 认不出", aq.norm_range(None) is None)

    # ---- 3. 地址与数字解析 --------------------------------------------- #
    print("== 3. 地址与数字解析 ==")
    for raw, want in (("AQW16", 16), ("AQ16", 16), ("16", 16),
                      ("aqw20", 20), ("AQW18", 18)):
        ok(f"{raw!r} → {want}", aq.parse_addr(raw) == want,
           str(aq.parse_addr(raw)))
    ok("**AIW22 → -22（标记成输入区）**", aq.parse_addr("AIW22") == -22)
    ok("地址乱写 ZZ 认不出", aq.parse_addr("ZZ") is None)
    ok("地址空值认不出", aq.parse_addr("") is None)
    for raw, want in (("0", 0.0), ("1.6", 1.6), ("-10", -10.0),
                      ("+50", 50.0), ("0.5", 0.5)):
        ok(f"{raw!r} → {want}", aq.parse_num(raw) == want,
           str(aq.parse_num(raw)))
    ok("数字乱写认不出", aq.parse_num("半死") is None)
    ok("数字空值认不出", aq.parse_num("") is None)

    # ---- 4. 四档量程的性质 --------------------------------------------- #
    print("== 4. 四档量程 ==")
    ok("±10v 是硬件量程", aq.RANGES["±10v"].hw is True)
    ok("0-20ma 是硬件量程", aq.RANGES["0-20ma"].hw is True)
    ok("**4-20ma 是软件子区间**", aq.RANGES["4-20ma"].hw is False)
    ok("**0-10v 是软件子区间**", aq.RANGES["0-10v"].hw is False)
    ok("±10v 码值区间 -27648~27648",
       (aq.RANGES["±10v"].lo, aq.RANGES["±10v"].hi) == (-27648, 27648))
    ok("0-20ma 码值区间 0~27648",
       (aq.RANGES["0-20ma"].lo, aq.RANGES["0-20ma"].hi) == (0, 27648))
    ok("**4-20ma 码值区间 5530~27648**",
       (aq.RANGES["4-20ma"].lo, aq.RANGES["4-20ma"].hi) == (5530, 27648))
    ok("0-10v 码值区间 0~27648",
       (aq.RANGES["0-10v"].lo, aq.RANGES["0-10v"].hi) == (0, 27648))

    # ---- 5. 码值 ↔ 物理量 ---------------------------------------------- #
    print("== 5. 码值 → 物理量 ==")
    ok("**5530 → 4.00 mA**", aq.RANGES["0-20ma"].fmt_phys(5530) == "4.00 mA",
       aq.RANGES["0-20ma"].fmt_phys(5530))
    ok("27648 → 20.00 mA", aq.RANGES["0-20ma"].fmt_phys(27648) == "20.00 mA")
    ok("0 → 0.00 mA", aq.RANGES["0-20ma"].fmt_phys(0) == "0.00 mA")
    ok("13824 → 10.00 mA", aq.RANGES["0-20ma"].fmt_phys(13824) == "10.00 mA")
    ok("**27648 → 10.00 V**", aq.RANGES["±10v"].fmt_phys(27648) == "10.00 V")
    ok("-27648 → -10.00 V", aq.RANGES["±10v"].fmt_phys(-27648) == "-10.00 V")
    ok("5530 → 2.00 V（±10 V 量程里）",
       aq.RANGES["±10v"].fmt_phys(5530) == "2.00 V")
    ok("占满量程：13824 是 50%", near(aq.pct_of_full(13824), 50.0))
    ok("占满量程：27648 是 100%", near(aq.pct_of_full(27648), 100.0))
    ok("占满量程：16589 约 60%", abs(aq.pct_of_full(16589) - 60.0) < 0.01,
       str(aq.pct_of_full(16589)))

    # ---- 6. 双向换算 --------------------------------------------------- #
    print("== 6. 双向换算 ==")
    r420 = aq.RANGES["4-20ma"]
    r020 = aq.RANGES["0-20ma"]
    rbip = aq.RANGES["±10v"]
    ok("**4~20 mA 0~50 给 25 → 16589**",
       near(aq.eng_to_raw(25, 0, 50, r420), 16589))
    ok("4~20 mA 0~50 给 0 → 5530", near(aq.eng_to_raw(0, 0, 50, r420), 5530))
    ok("4~20 mA 0~50 给 50 → 27648",
       near(aq.eng_to_raw(50, 0, 50, r420), 27648))
    ok("4~20 mA 0~1.6 给 0.8 → 16589（同一个 50%）",
       near(aq.eng_to_raw(0.8, 0, 1.6, r420), 16589))
    ok("**0~20 mA 0~50 给 25 → 13824**",
       near(aq.eng_to_raw(25, 0, 50, r020), 13824))
    ok("**同一个 25，4~20 比 0~20 高 2765 个码**",
       near(aq.eng_to_raw(25, 0, 50, r420) - aq.eng_to_raw(25, 0, 50, r020),
            2765))
    ok("±10 V -100~100 给 30 → 8294.4",
       near(aq.eng_to_raw(30, -100, 100, rbip), 8294.4, 1e-6))
    ok("±10 V -100~100 给 0 → 0", near(aq.eng_to_raw(0, -100, 100, rbip), 0))
    ok("反向：5530 → 工程量 0", near(aq.raw_to_eng(5530, 0, 50, r420), 0))
    ok("反向：27648 → 工程量 50", near(aq.raw_to_eng(27648, 0, 50, r420), 50))
    ok("反向：16589 → 工程量 25",
       near(aq.raw_to_eng(16589, 0, 50, r420), 25, 1e-6))
    ok("反向：0 → ±10 V 的工程量 0",
       near(aq.raw_to_eng(0, -100, 100, rbip), 0))
    ok("上下限相等会抛错",
       isinstance(_raises(lambda: aq.eng_to_raw(1, 0, 0, r420)),
                  ZeroDivisionError))

    # ---- 7. 量化与分辨率 ----------------------------------------------- #
    print("== 7. 量化 ==")
    ok("**quantize(13824) = 13824（正好在档上）**",
       near(aq.quantize(13824), 13824))
    ok("quantize(16589) = 16591.5", near(aq.quantize(16589), 16591.5),
       str(aq.quantize(16589)))
    ok("quantize 结果都是 13.5 的整数倍",
       all(near(aq.quantize(v) % 13.5, 0, 1e-6) or
           near(aq.quantize(v) % 13.5, 13.5, 1e-6)
           for v in (0, 1, 13824, 16589, 27648, -27648)))
    ok("相邻两个码差 13.5 落在同一档",
       near(aq.quantize(13824), aq.quantize(13830)))

    # ---- 8. 八条码逐条触发 --------------------------------------------- #
    print("== 8. 八条码 ==")
    f, _ = aq.check(load(tmp, "坏行,ZZ,4-20ma,0,100,50,%,250"), {})
    ok("O0 地址认不出", "O0" in codes(f))
    ok("O0 文案给出地址写法", "AQW16" in msgs(f, "O0"))

    f, _ = aq.check(load(tmp, "阀门,AQW16,4-20ma,0"), {})
    ok("O0 缺上限也算 O0", "O0" in codes(f), str(codes(f)))
    ok("O0 文案提到「工程量」", "工程量" in msgs(f, "O0"))

    f, _ = aq.check(load(tmp, "阀门,AIW22,4-20ma,0,100,50,%,250"), {})
    ok("**O1 写成 AIW**", "O1" in codes(f))
    ok("O1 文案点出「根本到不了端子」",
       "根本到不了端子" in msgs(f, "O1"))
    f, _ = aq.check(load(tmp, "阀门,AQW23,4-20ma,0,100,50,%,250"), {})
    ok("**O1 奇数字地址**", "O1" in codes(f))
    ok("O1 奇地址文案点出「互相覆盖」",
       "互相覆盖" in msgs(f, "O1"))
    f, _ = aq.check(load(tmp, "阀门,AQW24,4-20ma,0,100,50,%,250"), {})
    ok("偶数字地址不报 O1", "O1" not in codes(f))

    f, _ = aq.check(load(tmp, "A通道,AQW16,4-20ma,0,100,50,%,250",
                         "B通道,AQW16,±10v,-10,10,0,V,2000"), {})
    ok("O2 两通道同址", "O2" in codes(f))
    ok("O2 文案给出地址", "AQW16" in msgs(f, "O2"))

    f, _ = aq.check(load(tmp, "阀门,AQW16,半死,0,100,50,%,250"), {})
    ok("**O3 量程认不出（不能被 O0 吃掉）**", "O3" in codes(f),
       str(codes(f)))
    ok("O3 文案列出四档写法", "4-20ma" in msgs(f, "O3"))
    ok("O3 时不报 O0", "O0" not in codes(f))

    f, _ = aq.check(load(tmp, "阀门,AQW16,0-20ma,100,0,50,%,250"), {})
    ok("O4 上下限反了", "O4" in codes(f))
    ok("O4 文案说清「不是把上下限写反」",
       "不是把上下限写反" in msgs(f, "O4"))
    f, _ = aq.check(load(tmp, "阀门,AQW16,0-20ma,50,50,50,%,250"), {})
    ok("O4 上下限相等", "O4" in codes(f))

    f, _ = aq.check(load(tmp, "流量,AQW16,4-20ma,0,50,55,m3/h,250"), {})
    ok("**O5 目标超上限**", "O5" in codes(f))
    ok("O5 给出算出来的码 29860", "29860" in msgs(f, "O5"), msgs(f, "O5"))
    ok("O5 说「模块只会输出 20.00 mA」",
       "20.00 mA" in msgs(f, "O5"))
    f, _ = aq.check(load(tmp, "流量,AQW16,4-20ma,0,50,-5,m3/h,250"), {})
    ok("O5 目标低于下限也报", "O5" in codes(f))
    ok("O5 低于下限时饱和在 4.00 mA", "4.00 mA" in msgs(f, "O5"))
    f, _ = aq.check(load(tmp, "流量,AQW16,4-20ma,0,50,25,m3/h,250"), {})
    ok("目标在范围内不报 O5", "O5" not in codes(f))

    f, _ = aq.check(load(tmp, "频率,AQW16,0-20ma,0,50,25,Hz,600"), {})
    ok("**O6 电流负载 600 Ω 超 500**", "O6" in codes(f))
    ok("O6 算出 12.0 V", "12.0 V" in msgs(f, "O6"), msgs(f, "O6"))
    f, _ = aq.check(load(tmp, "频率,AQW16,0-20ma,0,50,25,Hz,400"), {})
    ok("电流负载 400 Ω 不报", "O6" not in codes(f))
    f, _ = aq.check(load(tmp, "电压,AQW16,±10v,-10,10,0,V,300"), {})
    ok("**O6 电压负载 300 Ω 低于 1 kΩ**", "O6" in codes(f))
    ok("O6 算出 33.3 mA", "33.3 mA" in msgs(f, "O6"), msgs(f, "O6"))
    f, _ = aq.check(load(tmp, "电压,AQW16,±10v,-10,10,0,V,2000"), {})
    ok("电压负载 2 kΩ 不报", "O6" not in codes(f))

    f, _ = aq.check(load(tmp, "压力,AQW16,4-20ma,0,1.6,0.8,MPa,250"), {})
    ok("O7 每路一条汇总", len([x for x in f if x["code"] == "O7"]) == 1)
    ok("O7 是 INFO", all(x["severity"] == "INFO" for x in f
                         if x["code"] == "O7"))
    ok("O7 给出码 16589", "16589" in msgs(f, "O7"), msgs(f, "O7"))
    ok("O7 给出 12.00 mA", "12.00 mA" in msgs(f, "O7"))
    ok("O7 给出占满量程 60.0%", "60.0%" in msgs(f, "O7"))

    # ---- 9. 退出码 ----------------------------------------------------- #
    print("== 9. 退出码 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n压力给定,AQW16,4-20ma,0,1.6,0.8,MPa,250\n"
                     "频率给定,AQW18,0-20ma,0,50,25,Hz,400\n",
                     encoding="utf-8-sig")
    rc, out = run(["check", str(clean)])
    ok("**干净点表退 0**", rc == 0, f"rc={rc}")
    ok("干净点表输出「没有发现问题」", "没有发现问题" in out)
    ok("**干净点表不因 BOUNDARY 退 2（第十四次钉这条）**",
       "没查到（盲区）" not in out, out[:400])
    ok("BOUNDARY 单独渲染成「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)
    ok("干净点表仍有 INFO 且标「不是问题」",
       "另有 2 条提示" in out and "不是问题" in out)

    blind = tmp / "blind.csv"
    blind.write_text("通道,地址,量程,下限,上限\n压力,AQW16,4-20ma,0,1.6\n",
                     encoding="utf-8-sig")
    rc, out = run(["check", str(blind)])
    ok("**没给负载与目标 → 退 2（有盲区，不是通过）**", rc == 2, f"rc={rc}")
    ok("退 2 时列出两条盲区", "负载" in out and "目标" in out)
    ok("退 2 时仍说「没有发现问题」", "没有发现问题" in out)

    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在 → 退 3", rc == 3)
    only_header = tmp / "h.csv"
    only_header.write_text(HEADER + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(only_header)])
    ok("只有表头 → 退 3", rc == 3)
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(aq.DEMO, encoding="utf-8")
    rc, _ = run(["check", str(demo_csv)])
    ok("demo 有 ERROR → 退 1", rc == 1)
    rc, out = run([])
    ok("不给子命令 → 打帮助并退 3", rc == 3 and "usage" in out.lower())

    # ---- 10. JSON ------------------------------------------------------ #
    print("== 10. JSON ==")
    rc, out = run(["check", str(demo_csv), "--json"])
    data = json.loads(out)
    ok("JSON 有 findings 与 blind", "findings" in data and "blind" in data)
    ok("JSON 里每条都有 basis 与 confidence",
       all("basis" in x and "confidence" in x for x in data["findings"]))
    ok("JSON 里 basis 只取 official / observed / inferred",
       all(x["basis"] in ("official", "observed", "inferred")
           for x in data["findings"]))
    ok("O6 的 basis 是 observed（二手教材）",
       all(x["basis"] == "observed" for x in data["findings"]
           if x["code"] == "O6"))

    # ---- 11. demo 与 map ----------------------------------------------- #
    print("== 11. demo 与 map ==")
    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 第一行是表头", out.startswith("通道,"))
    rc, out = run(["check", str(demo_csv)])
    covered = set(re.findall(r"\] (O\d+) ", out))
    SEEN.update(covered)
    ok("**demo 覆盖全部 8 个码**",
       covered == set(aq.CHECK_CODES), f"缺 {sorted(set(aq.CHECK_CODES) - covered)}")

    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 列出 AQ02/AQ04/SB AQ01",
       "AQ02" in out and "AQ04" in out and "AQ01" in out)
    ok("map 给出 5530 → 4.00 mA", "5530" in out and "4.00 mA" in out)
    ok("map 给出 27648 → 20.00 mA", "27648" in out and "20.00 mA" in out)
    ok("map 点出「4 mA 是 5530，不是 0」", "4 mA 是 5530" in out)
    ok("map 点出「没有 4~20 mA 这个硬件档」", "没有 4~20 mA 这个硬件档" in out)
    ok("map 给出 13.5 个码一档", "13.5" in out)
    ok("map 给出 ±138 个码", "±138" in out)
    ok("map 给出负载 ≥1 kΩ / ≤500 Ω",
       "1 kΩ" in out and "500 Ω" in out)
    ok("map 有边界一节", "边界（永远成立，不算盲区）" in out)
    ok("**map 的码值表里 -27648 不编造 mA**",
       "—（无负码）" in out)

    # ---- 12. calc ------------------------------------------------------ #
    print("== 12. calc ==")
    rc, out = run(["calc", "--range", "4-20ma", "--eng", "0,50",
                   "--value", "25", "--unit", "Hz"])
    ok("calc 正向退 0", rc == 0, f"rc={rc}")
    ok("calc 给出码 16589", "16589" in out)
    ok("calc 给出 12.00 mA", "12.00 mA" in out)
    ok("calc 给出占满量程 60.00%", "60.00%" in out)
    ok("calc 给出量化后的码", "16592" in out)
    ok("calc 提醒「工程量 0% 要写 5530」", "5530" in out and "不是 0" in out)
    ok("calc 提醒写 0 会被当成断线", "断线" in out)
    rc, out = run(["calc", "--range", "4-20ma", "--eng", "0,50",
                   "--raw", "5530"])
    ok("calc 反向退 0", rc == 0)
    ok("calc 反向给出 4.00 mA", "4.00 mA" in out)
    ok("calc 反向给出工程量 0", "对应工程量：0" in out)
    rc, out = run(["calc", "--range", "±10v", "--eng", "-100,100",
                   "--value", "30"])
    ok("**calc 支持负号工程量（--eng -100,100）**", rc == 0, f"rc={rc}")
    ok("calc 负号算得对（8294）", "8294" in out)
    ok("calc ±10 V 的精度只报 V 不混 mA", "±0.05 V" in out
       and "mA" not in out.split("精度")[1].split("\n")[0])
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "0,50",
                   "--value", "25"])
    ok("0~20 mA 给 25 → 13824", "13824" in out)
    ok("0~20 mA 不给 4~20 的提醒", "不是硬件量程" not in out)
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "0,50",
                   "--value", "60"])
    ok("超量程时给出饱和提示", "超出量程" in out)
    ok("超量程时按量程限幅", "27648" in out)

    rc, out = run(["calc"])
    ok("calc 不带参数 → 用法并退 3", rc == 3 and "用法" in out)
    rc, out = run(["calc", "--range", "半死", "--eng", "0,1", "--value", "0"])
    ok("calc 量程认不出 → 退 3", rc == 3)
    ok("calc 量程认不出时列出四档", "4-20ma" in out)
    rc, out = run(["calc", "--range", "0-20ma", "--value", "1"])
    ok("calc 缺 --eng → 退 3", rc == 3 and "工程量" in out)
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "5,5", "--value", "1"])
    ok("calc 上下限相等 → 退 3", rc == 3)
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "9,1", "--value", "1"])
    ok("calc 上下限反了 → 退 3", rc == 3)
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "0,9"])
    ok("calc 没给 value/raw → 退 3", rc == 3)
    # 以前这两条会喷 Traceback 并退 4（把「打错字」报成「工具坏了」）
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "0,50", "--value", "abc"])
    ok("calc --value 不是数 → 退 3 且不喷 Traceback",
       rc == 3 and "Traceback" not in out and "要给一个数" in out)
    rc, out = run(["calc", "--range", "0-20ma", "--eng", "0,50", "--raw", "xyz"])
    ok("calc --raw 不是数 → 退 3 且不喷 Traceback",
       rc == 3 and "Traceback" not in out and "要给一个数" in out)
    # 退出码不能挂在措辞上：`render_calc` 里不该再有「返回一句错误文本」的分支
    _rc_src = inspect.getsource(aq.render_calc)
    ok("render_calc 不再用 return 报错（全部改 raise）",
       not re.search(r"^\s+return\s+f?['\"].*认不出", _rc_src, re.M)
       and "raise _BadInput" in _rc_src)

    # ---- 13. _fixup ---------------------------------------------------- #
    print("== 13. 负号参数 ==")
    ok("--eng -100,100 被并成 --eng=-100,100",
       aq._fixup(["calc", "--eng", "-100,100"]) ==
       ["calc", "--eng=-100,100"])
    ok("正数不受影响", aq._fixup(["calc", "--eng", "0,50"]) ==
       ["calc", "--eng", "0,50"])
    ok("--value -5 也被处理",
       aq._fixup(["--value", "-5"]) == ["--value=-5"])
    ok("其他参数不动", aq._fixup(["check", "a.csv"]) == ["check", "a.csv"])

    # ---- 14. 码表与文档 ------------------------------------------------ #
    print("== 14. 码表与文档 ==")
    ok("**码号连续 O0~O7（8 条）**",
       aq.CHECK_CODES == [f"O{i}" for i in range(8)], str(aq.CHECK_CODES))
    ok("CHECK_CODES 与源码 add() 用到的码完全一致",
       set(aq.CHECK_CODES) == set(re.findall(r'add\("(O\d+)"', SRC)),
       str(set(aq.CHECK_CODES) ^ set(re.findall(r'add\("(O\d+)"', SRC))))
    ok("O 前缀没被其他脚本占用",
       all(not re.search(r'"O\d+"', (ROOT / "scripts" / f)
                         .read_text(encoding="utf-8"))
           for f in ("vspace_check.py", "power_budget.py", "io_map.py",
                     "analog_cfg_check.py", "modbus_master_check.py")))

    ok("文档存在且提到工具名", "aq_check.py" in DOC)
    ok("文档写清 5530 是 4 mA", "**4.00 mA**" in DOC)
    ok("文档写清两档硬件量程", "**硬件量程**" in DOC)
    ok("文档写清 4~20 mA 是软件子区间", "软件子区间" in DOC)
    ok("文档写清 11 位分辨率与 13.5 个码", "13.5 个码一档" in DOC)
    ok("文档写清 ±0.5% FS = ±138 码", "±138 个码" in DOC)
    ok("文档写清负载 ≥1 kΩ / ≤500 Ω", "≥ 1 kΩ" in DOC and "≤ 500 Ω" in DOC)
    ok("文档列出全部 8 个检查码",
       all(f"| {c} |" in DOC for c in aq.CHECK_CODES))
    ok("文档写清 O1 有两种形态", "O1 有两种形态" in DOC)
    ok("文档有边界与盲区一节", "边界与盲区" in DOC)
    ok("文档写清官方 AQ 页串了", "串" in DOC and "数字量输出" in DOC)
    ok("文档有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("文档把电气规范标成 observed", "**observed**" in DOC)
    ok("源码常量与文档一致：FULL / ZERO_4MA",
       "FULL = 27648" in SRC and "ZERO_4MA = 5530" in SRC)
    ok("源码常量与文档一致：负载 1000 / 500",
       "LOAD_MIN_V = 1000" in SRC and "LOAD_MAX_I = 500" in SRC)
    ok("BOUNDARY 是常量且单独渲染（不是盲区）",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(aq.BOUNDARY) >= 5)
    ok("BOUNDARY 里注明组态项不判",
       any("组态项一律不判" in b for b in aq.BOUNDARY))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


def _raises(fn):
    try:
        fn()
    except Exception as e:      # noqa: BLE001
        return e
    return None


if __name__ == "__main__":
    sys.exit(main())
