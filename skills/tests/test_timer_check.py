#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_timer_check.py —— 定时器 / 计数器资源与分辨率回归（纯离线）。

钉七类事：

1. **官方表 1 的六行逐行复现**：T0/T64 是 1 ms TONR、T1-T4/T65-T68 是 10 ms TONR、
   T5-T31/T69-T95 是 100 ms TONR、T32/T96 是 1 ms TON/TOF、T33-T36/T97-T100 是
   10 ms TON/TOF、T37-T63/T101-T255 是 100 ms TON/TOF。
2. **最大定时值 = 32767 × 分辨率**：32.767 s / 327.67 s / 3276.7 s，一个都不能差。
3. **PT 是「分辨率个数」不是毫秒**：T37 写 20 是 2 秒、T33 写 20 是 0.2 秒。
4. **选档不够时不能给出装不下的 PT**（第一版就犯了这个错：1 小时建议 PT=36000，
   而 36000 > 32767）。
5. **建议档位按「最省扫描时间」给**（能装下就用最粗的档），不是最细的档。
6. **事件号 21/22 是 T32/T96 的定时中断**——顺手钉住「21 不是 PLS2」。
7. **干净表能退 0**：永远成立的边界说明不算盲区。

跑法：python tests/test_timer_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import timer_check as tc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "timer-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "timer_check.py").read_text(encoding="utf-8")

COLS = ["位置", "类型", "编号", "预设值", "以为的分辨率", "期望延时",
        "所在子程序", "每周期调用次数", "事件号", "依赖位保持"]
HEADER = ",".join(COLS)
KEY = {"name": "位置", "kind": "类型", "no": "编号", "pt": "预设值",
       "unit": "以为的分辨率", "delay": "期望延时", "sub": "所在子程序",
       "calls": "每周期调用次数", "event": "事件号", "keep": "依赖位保持"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    return " / ".join(f["msg"] + " " + f.get("action", "")
                      for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = tc.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = tc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="timertest_"))

    # ---- 1. 解析与归一化 ---------------------------------------------- #
    print("== 1. 解析与归一化 ==")
    check("parse_kind TON", tc.parse_kind("TON") == "ton")
    check("parse_kind tonr 小写", tc.parse_kind("tonr") == "tonr")
    check("parse_kind 保持型", tc.parse_kind("保持型") == "tonr")
    check("parse_kind 断开延时", tc.parse_kind("断开延时") == "tof")
    check("parse_kind 增计数", tc.parse_kind("增计数") == "ctu")
    check("parse_kind 加减计数", tc.parse_kind("加减计数") == "ctud")
    check("parse_kind 认不出", tc.parse_kind("定时") is None)

    check("parse_no T37", tc.parse_no("T37") == ("T", 37))
    check("parse_no t37 小写", tc.parse_no("t37") == ("T", 37))
    check("parse_no C12", tc.parse_no("C12") == ("C", 12))
    check("parse_no 裸 37", tc.parse_no("37") == ("", 37))
    check("parse_no 带空格", tc.parse_no(" T 37 ") == ("T", 37))
    check("parse_no 认不出", tc.parse_no("X37") is None)

    check("parse_unit 100ms", tc.parse_unit("100ms") == 100)
    check("parse_unit 1ms", tc.parse_unit("1ms") == 1)
    check("parse_unit 10 毫秒", tc.parse_unit("10 毫秒") == 10)
    check("parse_unit 0.1s", tc.parse_unit("0.1s") == 100)
    check("parse_unit 2ms 不是合法档", tc.parse_unit("2ms") is None)
    check("parse_unit 空", tc.parse_unit("") is None)

    check("parse_delay 2s", tc.parse_delay("2s") == 2.0)
    check("parse_delay 500ms", tc.parse_delay("500ms") == 0.5)
    check("parse_delay 10min", tc.parse_delay("10min") == 600.0)
    check("parse_delay 1h", tc.parse_delay("1h") == 3600.0)
    check("parse_delay 1.5s", tc.parse_delay("1.5s") == 1.5)
    check("parse_delay 2 秒", tc.parse_delay("2 秒") == 2.0)
    check("parse_delay 半小时认不出", tc.parse_delay("半小时") is None)

    check("parse_yes 是", tc.parse_yes("是") is True)
    check("parse_yes 否", tc.parse_yes("否") is False)

    check("fmt_sec 32.767 不丢精度", tc.fmt_sec(32.767) == "32.767 秒")
    check("fmt_sec 327.67", tc.fmt_sec(327.67) == "327.67 秒")
    check("fmt_sec 3276.7", tc.fmt_sec(3276.7) == "3276.7 秒")
    check("fmt_sec 0.2 → 毫秒", tc.fmt_sec(0.2) == "200 毫秒")
    check("ratio_text 缩到 1/10", "1/10" in tc.ratio_text(10, 100))
    check("ratio_text 放大 2 倍", "2 倍" in tc.ratio_text(4, 2))

    # ---- 2. 官方表 1 逐行 --------------------------------------------- #
    print("\n== 2. 官方表 1 ==")
    check("T0 是 1 ms TONR", tc.timer_slot(0) == ("tonr", 1))
    check("T64 是 1 ms TONR", tc.timer_slot(64) == ("tonr", 1))
    check("T1-T4 是 10 ms TONR",
          all(tc.timer_slot(n) == ("tonr", 10) for n in range(1, 5)))
    check("T65-T68 是 10 ms TONR",
          all(tc.timer_slot(n) == ("tonr", 10) for n in range(65, 69)))
    check("T5-T31 是 100 ms TONR",
          all(tc.timer_slot(n) == ("tonr", 100) for n in range(5, 32)))
    check("T69-T95 是 100 ms TONR",
          all(tc.timer_slot(n) == ("tonr", 100) for n in range(69, 96)))
    check("T32 是 1 ms TON/TOF", tc.timer_slot(32) == ("tontof", 1))
    check("T96 是 1 ms TON/TOF", tc.timer_slot(96) == ("tontof", 1))
    check("T33-T36 是 10 ms TON/TOF",
          all(tc.timer_slot(n) == ("tontof", 10) for n in range(33, 37)))
    check("T97-T100 是 10 ms TON/TOF",
          all(tc.timer_slot(n) == ("tontof", 10) for n in range(97, 101)))
    check("T37-T63 是 100 ms TON/TOF",
          all(tc.timer_slot(n) == ("tontof", 100) for n in range(37, 64)))
    check("T101-T255 是 100 ms TON/TOF",
          all(tc.timer_slot(n) == ("tontof", 100) for n in range(101, 256)))
    check("T256 越界", tc.timer_slot(256) is None)
    check("表里 256 个编号全覆盖",
          sum(1 for n in range(256) if tc.timer_slot(n) is not None) == 256)

    check("1 ms 档上限 32.767 s", tc.max_delay_s(1) == 32.767)
    check("10 ms 档上限 327.67 s", tc.max_delay_s(10) == 327.67)
    check("100 ms 档上限 3276.7 s", tc.max_delay_s(100) == 3276.7)
    check("最大定时值 = 32767 × 分辨率",
          all(abs(tc.max_delay_s(r) - 32767 * r / 1000.0) < 1e-9
              for r in (1, 10, 100)))
    check("定时中断 T32 → 21", tc.TIMER_INT_EVENT[32] == 21)
    check("定时中断 T96 → 22", tc.TIMER_INT_EVENT[96] == 22)
    check("只有两个定时器能做定时中断", len(tc.TIMER_INT_EVENT) == 2)
    check("MAX_PT 是 32767", tc.MAX_PT == 32767)
    check("MAX_NO 是 255", tc.MAX_NO == 255)
    check("MAX_COUNT 是 32767", tc.MAX_COUNT == 32767)

    # ---- 3. 建议档位（最省扫描时间） ---------------------------------- #
    print("\n== 3. 建议档位 ==")
    check("2 秒 → 100 ms 档 PT=20", tc.best_slot_for(2.0) == (100, 20))
    check("0.5 秒 → 100 ms 档 PT=5", tc.best_slot_for(0.5) == (100, 5))
    check("50 ms → 10 ms 档 PT=5（100 ms 档出不来整数）",
          tc.best_slot_for(0.05) == (10, 5))
    check("5 分钟 → 100 ms 档 PT=3000", tc.best_slot_for(300.0) == (100, 3000))
    check("30 分钟 → 100 ms 档 PT=18000", tc.best_slot_for(1800.0) == (100, 18000))
    check("1 小时 → 做不到", tc.best_slot_for(3600.0) is None)
    check("32.767 秒只能用 1 ms 档（100 ms 档要 327.67 个，不是整数）",
          tc.best_slot_for(32.767) == (1, 32767))
    check("3276.7 秒刚好能装", tc.best_slot_for(3276.7) == (100, 32767))
    check("3276.8 秒超一点点就做不到", tc.best_slot_for(3276.8) is None)
    check("**不再建议 1 ms 档做秒级延时**",
          tc.best_slot_for(2.0)[0] != 1)

    # ---- 4. T0 / T1 / T2 ---------------------------------------------- #
    print("\n== 4. T0 / T1 / T2 ==")
    f, _ = tc.check(load(tmp, line(kind="定时", no="T37")))
    check("T0 类型认不出", "T0" in codes(f))
    check("T0 提示带原文", "定时" in msgs(f, "T0"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", unit="2ms")))
    check("T0 分辨率认不出", "T0" in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", delay="半小时")))
    check("T0 期望延时认不出", "T0" in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T300")))
    check("T1 T300 越界", "T1" in codes(f))
    check("T1 文案给 T0-T255", "T0-T255" in msgs(f, "T1"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="C12")))
    check("类型是定时器却写 C12 → T0", "T0" in codes(f))
    check("T0 文案说定时器用 T", "定时器用 T" in msgs(f, "T0"))

    f, _ = tc.check(load(tmp, line(kind="TONR", no="T37")))
    check("T2 T37 用 TONR", "T2" in codes(f))
    check("T2 引官方原话 T7", "如 T7 只能用作 TONR" in msgs(f, "T2"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T7")))
    check("T2 T7 用 TON", "T2" in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TONR", no="T7")))
    check("T2 T7 用 TONR 不报", "T2" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37")))
    check("T2 T37 用 TON 不报", "T2" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TOF", no="T96")))
    check("T2 T96 用 TOF 不报", "T2" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TONR", no="T96")))
    check("T2 T96 用 TONR 报", "T2" in codes(f))

    # ---- 5. T3 / T4 / T5 / T6 ----------------------------------------- #
    print("\n== 5. T3 / T4 / T5 / T6 ==")
    f, _ = tc.check(load(tmp, line(kind="TON", no="T33", unit="100ms")))
    check("T3 T33 以为 100 ms", "T3" in codes(f))
    check("T3 文案算出 1/10", "1/10" in msgs(f, "T3"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T33", unit="10ms")))
    check("T3 T33 写 10 ms 不报", "T3" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T33", pt=20, delay="2s")))
    check("T4 T33 PT=20 只有 0.2 秒", "T4" in codes(f))
    check("T4 说 PT 该写 200", "**200**" in msgs(f, "T4"))
    check("T4 文案说 PT 不是毫秒", "不是毫秒" in msgs(f, "T4"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=20, delay="2s")))
    check("T4 T37 PT=20 正好 2 秒不报", "T4" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=25, delay="2s")))
    check("T4 2.5 秒对 2 秒报差 1.25 倍", "1.25" in msgs(f, "T4"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T40", pt=1000, delay="1h")))
    check("T5 1 小时超 100 ms 档", "T5" in codes(f))
    check("T5 说最大档也不够", "也不够" in msgs(f, "T5"))
    check("**T5 触发时不再报 T4**（不给装不下的 PT）", "T4" not in codes(f))
    check("**T5 文案里不出现 PT=36000 这种错建议**", "36000" not in msgs(f, "T5"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T33", delay="10min")))
    check("T5 10 分钟超 10 ms 档", "T5" in codes(f))
    check("T5 建议 100 ms 档", "100 ms 档" in msgs(f, "T5"))
    check("T5 建议 PT=6000", "6000" in msgs(f, "T5"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", delay="30min")))
    check("T5 30 分钟在 100 ms 档内不报", "T5" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=40000)))
    check("T6 PT 40000 超范围", "T6" in codes(f))
    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=32767)))
    check("T6 PT 32767 边界不报", "T6" not in codes(f))
    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=0)))
    check("T6 PT 0 报错", "T6" in codes(f))

    # ---- 6. T7 重复编号 ----------------------------------------------- #
    print("\n== 6. T7 重复编号 ==")
    f, _ = tc.check(load(tmp,
                         line(kind="TON", no="T37"),
                         line(kind="TOF", no="T37")))
    check("T7 同一 T37 既 TON 又 TOF", "T7" in codes(f))
    check("T7 文案引官方原话", "不能将同一个定时器号同时用作 TOF 和 TON" in msgs(f, "T7"))
    check("T7 这条是 ERROR",
          all(x["severity"] == "ERROR" for x in f if x["code"] == "T7"))

    f, _ = tc.check(load(tmp,
                         line(kind="TON", no="T37"),
                         line(kind="TON", no="T37")))
    check("T7 重复当 TON 只报 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "T7"))
    check("T7 重复当 TON 文案说互相覆盖", "互相覆盖" in msgs(f, "T7"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37")))
    check("T7 只用一个不报", "T7" not in codes(f))

    # ---- 7. T8 子程序多次调用 ----------------------------------------- #
    print("\n== 7. T8 子程序多次调用 ==")
    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", sub="SBR0", calls=2)))
    check("T8 SBR0 调两次里用 T37", "T8" in codes(f))
    check("T8 文案引官方原话", "不能使用上升沿" in msgs(f, "T8"))
    check("T8 说计数翻倍", "计数翻倍" in msgs(f, "T8"))

    f, _ = tc.check(load(tmp, line(kind="CTU", no="C12", sub="SBR1", calls=3)))
    check("T8 对计数器同样报", "T8" in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", sub="SBR0", calls=1)))
    check("T8 只调一次不报", "T8" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37")))
    check("T8 在主程序里不报", "T8" not in codes(f))

    # ---- 8. T9 1 ms 档 ------------------------------------------------ #
    print("\n== 8. T9 1 ms 档 ==")
    f, _ = tc.check(load(tmp, line(kind="TON", no="T32", pt=2000)))
    check("T9 T32 报 1 ms 档提醒", "T9" in codes(f))
    check("T9 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "T9"))
    check("T9 引官方「不与扫描周期同步」", "不与扫描周期同步" in msgs(f, "T9"))
    check("T9 明说官方没有「只能中断里用」", "只能用在中断里" in msgs(f, "T9"))

    f, _ = tc.check(load(tmp,
                         line(kind="TON", no="T32", pt=2000),
                         line(kind="TON", no="T96", pt=3000)))
    n9 = sum(1 for x in f if x["code"] == "T9")
    check("T9 全表只报一次（不刷屏）", n9 == 1, f"报了 {n9} 次")

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", pt=20)))
    check("T9 100 ms 档不报", "T9" not in codes(f))

    # ---- 9. T10 定时中断事件号 ---------------------------------------- #
    print("\n== 9. T10 定时中断 ==")
    f, _ = tc.check(load(tmp, line(kind="TON", no="T32", event=21)))
    check("T10 T32 写 21 不报", "T10" not in codes(f))
    f, _ = tc.check(load(tmp, line(kind="TON", no="T96", event=22)))
    check("T10 T96 写 22 不报", "T10" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T32", event=34)))
    check("T10 T32 写 34 报错", "T10" in codes(f))
    check("T10 顺带纠正「21 是 PLS2」", "PLS2 是 34" in msgs(f, "T10"))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", event=21)))
    check("T10 T37 没有定时中断", "T10" in codes(f))
    check("T10 说只有 T32/T96", "只有 T32 与 T96" in msgs(f, "T10"))

    # ---- 10. T11 TONR 位不保持 ---------------------------------------- #
    print("\n== 10. T11 TONR 位不保持 ==")
    f, _ = tc.check(load(tmp, line(kind="TONR", no="T7", keep="是")))
    check("T11 TONR 依赖位保持", "T11" in codes(f))
    check("T11 是 INFO",
          all(x["severity"] == "INFO" for x in f if x["code"] == "T11"))
    check("T11 说只有当前值保持", "仅对当前值有效" in msgs(f, "T11"))

    f, _ = tc.check(load(tmp, line(kind="TONR", no="T7", keep="否")))
    check("T11 不依赖位保持不报", "T11" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="TON", no="T37", keep="是")))
    check("T11 TON 填保持不报（TON 本来就不保持）", "T11" not in codes(f))

    # ---- 11. Z 系列 --------------------------------------------------- #
    print("\n== 11. Z 系列 ==")
    f, _ = tc.check(load(tmp, line(kind="CTU", no="C300")))
    check("Z0 C300 越界", "Z0" in codes(f))
    check("Z0 文案说三种共用编号", "共用这一批编号" in msgs(f, "Z0"))

    f, _ = tc.check(load(tmp, line(kind="CTU", no="T37")))
    check("Z0 计数器却写 T37 → T0", "T0" in codes(f))
    check("T0 文案说计数器用 C", "计数器用 C" in msgs(f, "T0"))

    f, _ = tc.check(load(tmp,
                         line(kind="CTU", no="C12", pt=500),
                         line(kind="CTD", no="C12", pt=300)))
    check("Z1 同一 C12 两个计数器", "Z1" in codes(f))
    check("Z1 引官方原话", "会访问相同的当前值" in msgs(f, "Z1"))

    f, _ = tc.check(load(tmp,
                         line(kind="CTU", no="C12"),
                         line(kind="CTU", no="C13")))
    check("Z1 不同编号不报", "Z1" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="CTU", no="C12", pt=40000)))
    check("Z2 PV 40000 超范围", "Z2" in codes(f))
    check("Z2 文案说 0~32767", "0~32767" in msgs(f, "Z2"))
    f, _ = tc.check(load(tmp, line(kind="CTU", no="C12", pt=32767)))
    check("Z2 PV 32767 边界不报", "Z2" not in codes(f))

    f, _ = tc.check(load(tmp, line(kind="CTU", no="C12", delay="2s")))
    check("Z3 计数器行填期望延时", "Z3" in codes(f))
    check("Z3 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "Z3"))

    # ---- 12. 覆盖率与聚合 --------------------------------------------- #
    print("\n== 12. 覆盖率 ==")
    all_codes = set(tc.CHECK_CODES)
    check("CHECK_CODES 是 T0-T11 + Z0-Z3",
          all_codes == {f"T{i}" for i in range(12)} | {f"Z{i}" for i in range(4)},
          str(sorted(all_codes)))
    check("每个代码都被触发过（覆盖率）",
          SEEN == all_codes, f"没触发的：{sorted(all_codes - SEEN)}")

    # ---- 13. 退出码 --------------------------------------------------- #
    print("\n== 13. 退出码 ==")
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + line(kind="TON", no="T37", pt=20,
                                      delay="2s", unit="100ms") + "\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("干净表退 0（边界说明不算盲区）", rc == 0, f"rc={rc}")
    check("干净表文案说没有 ERROR/WARN", "没有 ERROR / WARN" in out)

    p2 = tmp / "blind.csv"
    p2.write_text(HEADER + "\n" + line(kind="TON", no="T37", sub="SBR0") + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p2)])
    check("有子程序但没调用次数退 2", rc == 2, f"rc={rc}")

    p3 = tmp / "bad.csv"
    p3.write_text("名字,编号\nTON,T37\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p3)])
    check("缺必需列退 3", rc == 3, f"rc={rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    p4 = tmp / "err.csv"
    p4.write_text(HEADER + "\n" + line(kind="TONR", no="T37") + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p4)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    # ---- 14. 渲染 ----------------------------------------------------- #
    print("\n== 14. 渲染 ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    check("demo 表头 10 列", out.splitlines()[0].count(",") == 9)
    check("demo 每行都是 10 列",
          all(len(r.split(",")) == 10 for r in out.strip().splitlines()),
          str([len(r.split(",")) for r in out.strip().splitlines()]))

    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 32.767 s", "32.767 s" in out)
    check("map 写 327.67 s", "327.67 s" in out)
    check("map 写 3276.7 s", "3276.7 s" in out)
    check("map 写 T0、T64", "T0、T64" in out)
    check("map 写 T32、T96", "T32、T96" in out)
    check("map 写 T37-T63、T101-T255", "T37-T63、T101-T255" in out)
    check("map 写事件号 21/22", "T32 → 21、T96 → 22" in out)
    check("map 写计数器 0~32767", "0~32767" in out)
    check("map 写 C0-C255", "C0-C255" in out)
    check("map 说 1 小时做不到", "单个定时器做不到" in out)
    check("**map 里不再有 PT=36000 这种错建议**", "36000" not in out)
    check("map 建议 2 秒用 100 ms 档", "2 秒            100 ms 档" in out)
    check("map 没有列粘连（指令族不贴分辨率）",
          "（不保持）1 ms" not in out)

    rc, out = run(["calc", "--no", "T37"])
    check("calc --no T37 退 0", rc == 0)
    check("calc T37 只能 TON/TOF", "TON / TOF" in out)
    check("calc T37 是 100 ms", "100 ms" in out)
    check("calc T37 最大 3276.7 秒", "3276.7 秒" in out)
    check("calc T37 可选编号 T37-T63", "T37-T63" in out)

    rc, out = run(["calc", "--no", "T32"])
    check("calc T32 提定时中断 21", "21" in out and "定时中断" in out)

    rc, out = run(["calc", "--timer", "T37", "--pt", "20"])
    check("calc T37 PT=20 → 2 秒", "2 秒" in out)

    rc, out = run(["calc", "--timer", "T33", "--delay", "2s"])
    check("calc T33 想 2 秒 → PT 200", "**200**" in out)

    rc, out = run(["calc", "--timer", "T40", "--delay", "1h"])
    check("calc T40 想 1 小时 → 超过所有档", "超过所有档的上限" in out)
    check("calc T40 想 1 小时 → 所有档都做不到", "单定时器做不到" in out)

    rc, out = run(["calc", "--delay", "1h"])
    check("calc --delay 1h 结论做不到", "单个定时器做不到" in out)
    check("calc --delay 1h 三档都不够", out.count("**不够**") == 3)

    rc, out = run(["calc", "--delay", "10min"])
    check("calc --delay 10min 用 100 ms 档", "100 ms 档" in out)
    check("calc --delay 10min PT=6000", "6000" in out)

    rc, out = run(["calc", "--delay", "50ms"])
    check("calc --delay 50ms 用 10 ms 档", "10 ms 档" in out)
    check("calc --delay 50ms 指出 100 ms 档非整数", "不是整数" in out)

    rc, out = run(["calc"])
    check("calc 无参数给用法", "--timer" in out)

    # ---- 15. 文档与源码一致 ------------------------------------------- #
    print("\n== 15. 文档与源码一致 ==")
    doc_codes = set(re.findall(r"\| (T\d+|Z\d+) \|", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致",
          doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("文档写明 PT 不是毫秒", "PT 填的是「多少个分辨率」" in DOC)
    check("文档写明 T0-T31/T64-T95 只能 TONR", "T0-T31 与 T64-T95 只能做 TONR" in DOC)
    check("文档写明 32.767/327.67/3276.7", "32.767 s" in DOC and "3276.7 s" in DOC)
    check("文档写明 1 小时做不到", "单个定时器做不到" in DOC)
    check("文档写明 21/22 是定时中断", "对应中断事件号 21、22" in DOC)
    check("文档写明 PLS2 是 34", "PLS2 是 34" in DOC)
    check("文档写明 TONR 只保持当前值", "仅对当前值有效" in DOC)
    check("文档写明子程序多次调用不能定时器", "不能使用上升沿" in DOC)
    check("文档写明 Z 系列为什么不用 C", "Z 取自德语" in DOC)
    check("文档有来源分级表", "| 结论 | 来源 | 分级 |" in DOC)
    check("文档明说 1 ms 只能中断里用是盲区", "官方定时器页没有这句" in DOC)
    check("源码 docstring 列了 T0-T11 与 Z0-Z3",
          all(f"T{i}" in SRC for i in range(12)) and all(f"Z{i}" in SRC for i in range(4)))
    check("源码 docstring 写明退出码约定", "退出码：0 查了且干净" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
