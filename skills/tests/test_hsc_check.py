#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hsc_check.py —— 高速计数器（HSC）组态核对回归（纯离线）。

钉六类事：

1. **官方滤波表能被一个公式复现**：`max = min(1/(2T), 型号上限)` 必须同时对上
   官方表 8 的全部 13 行（含 3.2 μs → 156 kHz、1.6 ms → 312 Hz 这些取整边界）。
2. **HSC1 / HSC3 只有 1 个输入点 → 只能模式 0**，不是"也支持，只是点少"。
3. **I0.1 与 I0.3 是共用点**：HSC0 用了方向/时钟B 就不能同时用 HSC1。
4. **滤波没写单位一律不判**——官方候选值在 μs 与 ms 里各出现一遍，差 1000 倍。
5. **HSC3 的地址是 SMD138/142**，不是按 +10 递推的 68/72。
6. **倍频的 0 就是 4 倍频**（1 倍速必须显式写 1）。

跑法：python tests/test_hsc_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import hsc_check as hc  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "hsc-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "hsc_check.py").read_text(encoding="utf-8")

COLS = ["计数器", "模式", "型号", "固件", "目标频率", "输入滤波", "时钟点", "方向点",
        "复位点", "倍频", "中断事件", "新CV地址", "新PV地址", "编码器电平", "频率模式"]
HEADER = ",".join(COLS)
KEY = {"hsc": "计数器", "mode": "模式", "model": "型号", "fw": "固件", "freq": "目标频率",
       "filt": "输入滤波", "clock": "时钟点", "dir": "方向点", "reset": "复位点",
       "ratio": "倍频", "event": "中断事件", "cv": "新CV地址", "pv": "新PV地址",
       "level": "编码器电平", "freq_mode": "频率模式"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    return {f["code"] for f in findings}


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = hc.load_rows(p)
    assert err is None, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = hc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    # ---- 1. 计数器号 / 模式 / 输入点归一 ------------------------------ #
    check("HSC0 → 0", hc.norm_hsc("HSC0") == 0)
    check("hsc 3 → 3", hc.norm_hsc("hsc 3") == 3)
    check("HC5 → 5", hc.norm_hsc("HC5") == 5)
    check("裸数字 7 → 7", hc.norm_hsc("7") == 7)
    check("乱写 → None", hc.norm_hsc("一号") is None)
    check("模式 '模式9' → '9'", hc.norm_mode("模式9") == "9")
    check("模式 '10' → '10'", hc.norm_mode("10") == "10")
    check("模式 '02' → '2'", hc.norm_mode("02") == "2")
    check("I0.0 认得出", hc.norm_point("I0.0") == "I0.0")
    check("小写 i0.4 → I0.4", hc.norm_point("i0.4") == "I0.4")
    check("裸 0.1 → I0.1", hc.norm_point("0.1") == "I0.1")
    check("Q0.0 不是输入 → None", hc.norm_point("Q0.0") is None)
    check("I0.0 的字节号是 0", hc.point_byte("I0.0") == 0)
    check("I1.7 的字节号是 1", hc.point_byte("I1.7") == 1)

    # ---- 2. 滤波单位：没写就不猜 -------------------------------------- #
    check("0.2us → 2e-7 s", abs((hc.parse_filter("0.2us")[0] or 0) - 2e-7) < 1e-15)
    check("0.2μs（希腊字母）也认", abs((hc.parse_filter("0.2μs")[0] or 0) - 2e-7) < 1e-15)
    check("200us → 2e-4 s", abs((hc.parse_filter("200us")[0] or 0) - 2e-4) < 1e-15)
    check("0.2ms → 2e-4 s", abs((hc.parse_filter("0.2ms")[0] or 0) - 2e-4) < 1e-15)
    check("12.8ms → 1.28e-2 s", abs((hc.parse_filter("12.8ms")[0] or 0) - 1.28e-2) < 1e-15)
    check("微秒（中文）也认", abs((hc.parse_filter("6.4微秒")[0] or 0) - 6.4e-6) < 1e-15)
    sec, err = hc.parse_filter("1.6")
    check("裸 1.6 → 不猜，报 nounit", sec is None and err == "nounit", f"{sec},{err}")
    sec, err = hc.parse_filter("很快")
    check("乱写 → bad", sec is None and err == "bad")
    check("空 → (None, None)", hc.parse_filter("") == (None, None))

    # ---- 3. 频率解析 -------------------------------------------------- #
    check("100k → 1e5", hc.parse_freq("100k") == 1e5)
    check("100kHz → 1e5", hc.parse_freq("100kHz") == 1e5)
    check("200000 → 2e5", hc.parse_freq("200000") == 2e5)
    check("1.5M → 1.5e6", hc.parse_freq("1.5M") == 1.5e6)
    check("空 → None", hc.parse_freq("") is None)

    # ---- 4. 型号 / 固件 / 能力表 -------------------------------------- #
    check("ST40 归一", hc.norm_model("st40") == "ST40")
    check("CR40s 归一成 CR40", hc.norm_model("CR40s") == "CR40")
    check("带横线也认", hc.norm_model("CPU ST-40") == "ST40")
    check("ST40 是标准型", hc.model_family("ST40") == "std")
    check("CR40 是经济型", hc.model_family("CR40") == "compact")
    check("SR20 是标准型", hc.model_family("SR20") == "std")
    check("V2.3 → (2,3)", hc.parse_fw("V2.3") == (2, 3))
    check("v3.0 → (3,0)", hc.parse_fw("v3.0") == (3, 0))
    check("V2 → (2,0)", hc.parse_fw("V2") == (2, 0))
    check("乱写 → None", hc.parse_fw("最新") is None)

    cap = hc.capacity("ST40", (2, 3))
    check("V2.3 标准型 6 路", cap and cap["count"] == 6)
    check("V2.3 标准型单相 200 kHz", cap and cap["single"] == 200_000)
    check("V2.3 标准型 A/B 相 100 kHz", cap and cap["ab"] == 100_000)
    check("V2.3 标准型是混合能力（有低档路）", cap and cap["mixed"] is True)
    check("V2.3 标准型 A/B 相只有 4 路", cap and cap["ab_paths"] == 4)
    cap = hc.capacity("CR40", (2, 3))
    check("V2.3 经济型只有 4 路", cap and cap["count"] == 4)
    check("V2.3 经济型单相 100 kHz", cap and cap["single"] == 100_000)
    cap = hc.capacity("ST40", (2, 0))
    check("V2.0 标准型只有 4 路", cap and cap["count"] == 4)
    cap = hc.capacity("ST40", (1, 0))
    check("V1.0 标准型单相 60 kHz", cap and cap["single"] == 60_000)
    cap = hc.capacity("CR40", (1, 0))
    check("V1.0 经济型单相 30 kHz", cap and cap["single"] == 30_000)
    cap = hc.capacity("ST40", (3, 0))
    check("V3.0 有 8 路", cap and cap["count"] == 8)
    check("V3.0 A/B 相也是 200 kHz", cap and cap["ab"] == 200_000)
    check("没给型号 → None", hc.capacity(None, (2, 3)) is None)

    # ---- 5. 官方滤波表必须被公式完全复现 ------------------------------- #
    # 官方表 8 的 13 行。官方按 kHz/Hz 取整显示（156.25 kHz 写成 156 kHz），
    # 这里钉的是**精确值**（floor 到 Hz），另用 fmt_hz 钉显示口径。
    official = [
        ("0.2us", 200_000, 100_000, "200 kHz", "100 kHz"),
        ("0.4us", 200_000, 100_000, "200 kHz", "100 kHz"),
        ("0.8us", 200_000, 100_000, "200 kHz", "100 kHz"),
        ("1.6us", 200_000, 100_000, "200 kHz", "100 kHz"),
        ("3.2us", 156_250, 100_000, "156 kHz", "100 kHz"),
        ("6.4us", 78_125, 78_125, "78.1 kHz", "78.1 kHz"),
        ("12.8us", 39_062, 39_062, "39.1 kHz", "39.1 kHz"),
        ("0.2ms", 2_500, 2_500, "2.5 kHz", "2.5 kHz"),
        ("0.4ms", 1_250, 1_250, "1.25 kHz", "1.25 kHz"),
        ("0.8ms", 625, 625, "625 Hz", "625 Hz"),
        ("1.6ms", 312, 312, "312 Hz", "312 Hz"),
        ("3.2ms", 156, 156, "156 Hz", "156 Hz"),
        ("6.4ms", 78, 78, "78 Hz", "78 Hz"),
        ("12.8ms", 39, 39, "39 Hz", "39 Hz"),
    ]
    for text, want_std, want_compact, disp_std, disp_compact in official:
        sec, _ = hc.parse_filter(text)
        got = hc.max_hz_by_filter(sec, 200_000)
        got_c = hc.max_hz_by_filter(sec, 100_000)
        check(f"滤波 {text} → 标准型 {disp_std}", got == want_std, f"实际 {got}")
        check(f"滤波 {text} → 经济型 {disp_compact}", got_c == want_compact, f"实际 {got_c}")
        check(f"滤波 {text} 显示为 {disp_std}", hc.fmt_hz(got) == disp_std,
              f"实际 {hc.fmt_hz(got)}")

    check("建议档位：100 kHz 要 ≤5 μs，官方可选项最大是 3.2 μs",
          abs((hc.suggest_filter(1 / 200_000) or 0) - 3.2e-6) < 1e-15)
    check("建议档位：20 kHz 要 ≤25 μs，官方可选项最大是 12.8 μs",
          abs((hc.suggest_filter(1 / 40_000) or 0) - 12.8e-6) < 1e-15)
    check("建议档位：1 Hz 用最慢的 12.8 ms",
          abs((hc.suggest_filter(0.4) or 0) - 12.8e-3) < 1e-15)
    check("建议档位：3 MHz 没有够快的档 → None", hc.suggest_filter(1 / 6e6) is None)

    # ---- 6. 输入电平 -------------------------------------------------- #
    check("ST40 + V2 的低电平输入只有 I0.0~I0.3",
          hc.low_voltage_inputs("ST40", (2, 3)) == {f"I0.{i}" for i in range(4)})
    check("ST40 + V3 扩到 I0.0~I0.7",
          hc.low_voltage_inputs("ST40", (3, 0)) == {f"I0.{i}" for i in range(8)})
    check("ST20 多出 I0.6/I0.7",
          hc.low_voltage_inputs("ST20", (2, 3)) ==
          {f"I0.{i}" for i in range(4)} | {"I0.6", "I0.7"})
    # 官方表 9/10 只列 ST20/ST30/ST40/ST60 四个型号。表里没有的型号要返回 None
    # （判不了），不能返回空集——空集是个结论：「一个低电平输入都没有」。
    check("ST32 的低电平输入官方没列 → None",
          hc.low_voltage_inputs("ST32", (3, 2)) is None)
    check("没给型号 → None", hc.low_voltage_inputs(None, (3, 2)) is None)
    check("ST40 仍是八个点（没被 None 化）",
          hc.low_voltage_inputs("ST40", (3, 0)) == {f"I0.{i}" for i in range(8)})
    check("SR20 没有低电平输入", hc.low_voltage_inputs("SR20", (2, 3)) == set())
    check("CR40 没有低电平输入", hc.low_voltage_inputs("CR40", (2, 3)) == set())

    # ---- 7. 倍频 / 电平 / 是-否 --------------------------------------- #
    check("1x 归一", hc.norm_ratio("1 倍速") == "1x")
    check("4x 归一", hc.norm_ratio("4倍") == "4x")
    check("乱写 → None", hc.norm_ratio("两倍") is None)
    check("5V 归一", hc.norm_level("5v") == "5v")
    check("24V 归一", hc.norm_level("DC24V") == "24v")
    check("集电极开路归一", hc.norm_level("集电极开路") == "oc")
    check("NPN 归到集电极开路", hc.norm_level("NPN") == "oc")
    check("是 → True", hc.norm_yes("是") is True)
    check("否 → False", hc.norm_yes("否") is False)

    tmpdir = Path(tempfile.mkdtemp())

    # ---- 8. C0 编号与路数 --------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="SR20", fw="V2.3"))
    f, _ = hc.check(rows)
    check("C0 HSC0 在 SR20 上合法", "C0" not in codes(f))

    rows = load(tmpdir, line(hsc="HSC4", mode="0", model="CR40", fw="V2.3"))
    f, _ = hc.check(rows)
    check("C0 经济型只有 4 路，HSC4 报错", "C0" in codes(f))
    check("C0 文案说清只有 4 路",
          any("只有 4 路" in x["msg"] for x in f if x["code"] == "C0"))

    rows = load(tmpdir, line(hsc="HSC4", mode="0", model="ST40", fw="V2.0"))
    f, _ = hc.check(rows)
    check("C0 V2.0 也只有 4 路", "C0" in codes(f))

    rows = load(tmpdir, line(hsc="HSC6", mode="0", model="ST40", fw="V3.0"))
    f, _ = hc.check(rows)
    check("C0 V3.0 的 HSC6 合法（8 路）",
          not any(x["code"] == "C0" and x["severity"] == "ERROR" for x in f))
    check("C0 HSC6 提示与编码器轴共享资源",
          any(x["code"] == "C0" and x["severity"] == "INFO" for x in f))

    rows = load(tmpdir, line(hsc="一号", mode="0", model="ST40", fw="V2.3"))
    f, _ = hc.check(rows)
    check("C0 计数器号认不出报 ERROR", "C0" in codes(f))

    # ---- 9. C1 模式合法性 --------------------------------------------- #
    for bad_mode in ("2", "5", "8", "11", "12"):
        rows = load(tmpdir, line(hsc="HSC0", mode=bad_mode, model="ST40", fw="V2.3"))
        f, _ = hc.check(rows)
        check(f"C1 模式 {bad_mode} 报 ERROR", "C1" in codes(f))
    for ok_mode in ("0", "1", "3", "4", "6", "7", "9", "10"):
        rows = load(tmpdir, line(hsc="HSC0", mode=ok_mode, model="ST40", fw="V2.3",
                                 clock="I0.0", dir="I0.1", reset="I0.4"))
        f, _ = hc.check(rows)
        check(f"C1 模式 {ok_mode} 不报 C1", "C1" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="2", model="ST40", fw="V2.3"))
    f, _ = hc.check(rows)
    check("C1 文案点出「带外部启动端」",
          any("外部启动" in x["action"] for x in f if x["code"] == "C1"))

    # ---- 10. C2 HSC1/HSC3 只能模式 0 ---------------------------------- #
    rows = load(tmpdir, line(hsc="HSC1", mode="9", model="ST40", fw="V2.3",
                             clock="I0.1", dir="I0.2"))
    f, _ = hc.check(rows)
    check("C2 HSC1 做不了模式 9", "C2" in codes(f))
    rows = load(tmpdir, line(hsc="HSC1", mode="0", model="ST40", fw="V2.3", clock="I0.1"))
    f, _ = hc.check(rows)
    check("C2 HSC1 做模式 0 不报", "C2" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC3", mode="10", model="ST40", fw="V2.3", clock="I0.3"))
    f, _ = hc.check(rows)
    check("C2 HSC3 做不了模式 10", "C2" in codes(f))
    rows = load(tmpdir, line(hsc="HSC3", mode="9", model="ST40", fw="V3.0",
                             clock="I1.0", dir="I1.1"))
    f, _ = hc.check(rows)
    check("C2 V3 起 HSC3 也能做模式 9（点可选）", "C2" not in codes(f))

    # ---- 11. C3 输入点固定映射 ---------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                             clock="I0.0", dir="I0.1"))
    f, _ = hc.check(rows)
    check("C3 HSC0 模式 9 用 I0.0/I0.1 是对的", "C3" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                             clock="I0.6", dir="I0.7"))
    f, _ = hc.check(rows)
    check("C3 HSC0 填成 I0.6/I0.7 报错", "C3" in codes(f))
    rows = load(tmpdir, line(hsc="HSC1", mode="0", model="ST40", fw="V2.3",
                             clock="I0.1", dir="I0.4"))
    f, _ = hc.check(rows)
    check("C3 HSC1 没有方向输入却填了 → 报错", "C3" in codes(f))

    # ---- 12. C4 抢同一个输入点 ---------------------------------------- #
    rows = load(tmpdir,
                line(hsc="HSC0", mode="9", model="ST40", fw="V2.3", clock="I0.0", dir="I0.1"),
                line(hsc="HSC1", mode="0", model="ST40", fw="V2.3", clock="I0.1"))
    f, _ = hc.check(rows)
    check("C4 HSC0(模式9) 与 HSC1 抢 I0.1", "C4" in codes(f))
    check("C4 文案点名 I0.1", any("I0.1" in x["subject"] for x in f if x["code"] == "C4"))

    rows = load(tmpdir,
                line(hsc="HSC0", mode="1", model="ST40", fw="V2.3", clock="I0.0", reset="I0.4"),
                line(hsc="HSC1", mode="0", model="ST40", fw="V2.3", clock="I0.1"))
    f, _ = hc.check(rows)
    check("C4 HSC0(模式1) 不用 I0.1，不冲突", "C4" not in codes(f))

    rows = load(tmpdir,
                line(hsc="HSC2", mode="9", model="ST40", fw="V2.3", clock="I0.2", dir="I0.3"),
                line(hsc="HSC3", mode="0", model="ST40", fw="V2.3", clock="I0.3"))
    f, _ = hc.check(rows)
    check("C4 HSC2 与 HSC3 抢 I0.3", "C4" in codes(f))

    # ---- 13. C5 V3 跨字节 --------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V3.0",
                             clock="I0.0", dir="I0.1"))
    f, _ = hc.check(rows)
    check("C5 V3 同字节不报", "C5" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V3.0",
                             clock="I0.0", dir="I1.1"))
    f, _ = hc.check(rows)
    check("C5 V3 跨字节报错", "C5" in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V3.0",
                             clock="I0.0", dir="I2.1"))
    f, _ = hc.check(rows)
    check("C5 V3 超出 I1.7 报错", "C5" in codes(f))

    # ---- 14. C6 滤波 vs 频率 ------------------------------------------ #
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq="100k", filt="12.8us"))
    f, _ = hc.check(rows)
    check("C6 100 kHz 配 12.8 μs 报 ERROR", "C6" in codes(f))
    check("C6 给出建议档位 3.2 μs",
          any("3.2 μs" in x["action"] for x in f if x["code"] == "C6"))

    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq="39k", filt="12.8us"))
    f, _ = hc.check(rows)
    check("C6 39 kHz 配 12.8 μs 不算丢脉冲（上限 39.06 kHz）",
          not any(x["code"] == "C6" and x["severity"] == "ERROR" for x in f))

    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq="40k", filt="12.8us"))
    f, _ = hc.check(rows)
    check("C6 40 kHz 配 12.8 μs 就报了", "C6" in codes(f))

    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq="100", filt="6.4ms"))
    f, _ = hc.check(rows)
    check("C6 100 Hz 配 6.4 ms 报错（上限 78 Hz）", "C6" in codes(f))

    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq="50k", filt="1.6"))
    f, _ = hc.check(rows)
    check("C6 滤波没写单位 → WARN", "C6" in codes(f))
    check("C6 没单位时不拿默认值判",
          all(x["severity"] == "WARN" for x in f if x["code"] == "C6"))

    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                             clock="I0.0", dir="I0.1", freq="60k", filt="0.2us"))
    f, _ = hc.check(rows)
    check("C6 A/B 相 60 kHz 撞 20 kHz 低档 → WARN", "C6" in codes(f))
    check("C6 低档提示标成高度可能",
          any(x["confidence"] == "高度可能" for x in f if x["code"] == "C6"))

    # ---- 15. C7 方向/复位滤波 ----------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                             clock="I0.0", dir="I0.1", filt="0.2us"))
    f, blind = hc.check(rows)
    check("C7 没给方向滤波 → 进盲区", any("方向" in b for b in blind))
    hdr2 = HEADER.replace("复位点", "复位点,方向滤波")
    p2 = tmpdir / "t3.csv"
    p2.write_text(hdr2 + "\n" + "HSC0,9,ST40,V2.3,,0.2us,I0.0,I0.1,,12.8ms,,,,,24V\n",
                  encoding="utf-8-sig")
    rows2, err2 = hc.load_rows(p2)
    check("方向滤波列能读进来", err2 is None and rows2 and rows2[0]["dir_filter"] is not None)
    f2, _ = hc.check(rows2)
    check("C7 方向滤波比时钟慢 1000 倍 → WARN", "C7" in codes(f2))
    check("C7 文案引官方「包括方向和复位输入」",
          any("包括方向和复位输入" in x["action"] for x in f2 if x["code"] == "C7"))

    # ---- 16. C8 地址 -------------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC3", mode="0", model="ST40", fw="V2.3",
                             clock="I0.3", cv="SMD138", pv="SMD142"))
    f, _ = hc.check(rows)
    check("C8 HSC3 填 SMD138/142 是对的", "C8" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC3", mode="0", model="ST40", fw="V2.3",
                             clock="I0.3", cv="SMD68", pv="SMD72"))
    f, _ = hc.check(rows)
    check("C8 HSC3 按 +10 推成 68/72 → 报两条", len([x for x in f if x["code"] == "C8"]) == 2)
    check("C8 文案点出 HSC3 不是 +10 递推",
          any("+10" in x["msg"] for x in f if x["code"] == "C8"))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", cv="SMD38", pv="SMD42"))
    f, _ = hc.check(rows)
    check("C8 HSC0 填 38/42 不报", "C8" not in codes(f))

    # ---- 17. C9 中断事件 ---------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", event="12"))
    f, _ = hc.check(rows)
    check("C9 HSC0 绑事件 12 是对的", "C9" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", event="17"))
    f, _ = hc.check(rows)
    check("C9 事件 17 属于 HSC2，挂到 HSC0 报错", "C9" in codes(f))
    rows = load(tmpdir, line(hsc="HSC1", mode="0", model="ST40", fw="V2.3",
                             clock="I0.1", event="15"))
    f, _ = hc.check(rows)
    check("C9 事件 15（HSC1 外部复位）SMART 不支持", "C9" in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", event="28"))
    f, _ = hc.check(rows)
    check("C9 模式 0 没有复位端，绑外部复位事件报错", "C9" in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="1", model="ST40", fw="V2.3",
                             clock="I0.0", reset="I0.4", event="28"))
    f, _ = hc.check(rows)
    check("C9 模式 1 有复位端，绑事件 28 不报", "C9" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC4", mode="1", model="ST40", fw="V2.3",
                             clock="I0.6", reset="I1.2", event="29"))
    f, blind = hc.check(rows)
    check("C9 HSC4 的事件号进盲区不判", "C9" not in codes(f))
    check("C9 盲区里说明了原因", any("HSC4" in b and "事件" in b for b in blind))

    # ---- 18. C10 倍频 ------------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                             clock="I0.0", dir="I0.1", ratio="1x"))
    f, _ = hc.check(rows)
    check("C10 A/B 相 1 倍速给 INFO", any(x["code"] == "C10" and x["severity"] == "INFO" for x in f))
    check("C10 文案点出默认 0 就是 4 倍频",
          any("0=4" in x["action"] or "默认 0 就是 4 倍频" in x["action"]
              for x in f if x["code"] == "C10"))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", ratio="4x"))
    f, _ = hc.check(rows)
    check("C10 非 A/B 相填倍频 → WARN",
          any(x["code"] == "C10" and x["severity"] == "WARN" for x in f))

    # ---- 19. C11 频率模式 --------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", freq_mode="是"))
    f, _ = hc.check(rows)
    check("C11 V2.3 用频率模式报错", "C11" in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.8",
                             clock="I0.0", freq_mode="是"))
    f, _ = hc.check(rows)
    check("C11 V2.8 起不报错",
          not any(x["code"] == "C11" and x["severity"] == "ERROR" for x in f))
    check("C11 顺带给出 SMB195/196",
          any("SMB195" in x["action"] and "SMB196" in x["action"]
              for x in f if x["code"] == "C11"))

    # ---- 20. C12 输入电平 --------------------------------------------- #
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                             clock="I0.0", level="5V"))
    f, _ = hc.check(rows)
    check("C12 5V 接 ST40 的 I0.0（4V 逻辑）不报", "C12" not in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="1", model="ST40", fw="V2.3",
                             clock="I0.0", reset="I0.4", level="5V"))
    f, _ = hc.check(rows)
    check("C12 5V 接 I0.4（15V 逻辑）报错", "C12" in codes(f))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="SR20", fw="V2.3",
                             clock="I0.0", level="5V"))
    f, _ = hc.check(rows)
    check("C12 5V 接 SR 系列（全 15V 逻辑）报错", "C12" in codes(f))
    # ST32 不在官方表 9/10 里：不许报 C12（那是拿别的型号的结论套上去），
    # 也不许写出「官方表：ST32 的低电平逻辑输入只有（没有）」这种话。
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="ST32", fw="V3.2",
                             clock="I0.0", level="5V"))
    f, b = hc.check(rows)
    check("C12 对 ST32 不判（官方表没列）", "C12" not in codes(f), str(codes(f)))
    check("C12 的 ST32 进盲区", any("官方表 9" in x for x in b), str(b))
    check("C12 的 ST32 盲区点名型号", any("ST32" in x for x in b), str(b))
    check("C12 的 ST32 盲区说「别把别的型号的结论套上去」",
          any("别把别的型号的结论套上去" in x for x in b), str(b))
    rows = load(tmpdir, line(hsc="HSC0", mode="0", model="SR20", fw="V2.3",
                             clock="I0.0", level="集电极开路"))
    f, _ = hc.check(rows)
    check("C12 集电极开路给下拉电阻提示",
          any(x["code"] == "C12" and "100" in x["action"] for x in f))

    # ---- 21. C13 A/B 相路数 ------------------------------------------- #
    ab = [line(hsc=f"HSC{i}", mode="9", model="ST40", fw="V2.3",
               clock=["I0.0", "I0.1", "I0.2", "I0.3", "I0.6"][i],
               dir=["I0.1", "I0.4", "I0.3", "I0.5", "I0.7"][i]) for i in range(5)]
    rows = load(tmpdir, *ab)
    f, _ = hc.check(rows)
    check("C13 5 路 A/B 相超过 4 路 → WARN", "C13" in codes(f))
    check("C13 标成推断（官方没说哪 4 路）",
          any(x["confidence"] == "高度可能" for x in f if x["code"] == "C13"))

    # ---- 22. 退出码 --------------------------------------------------- #
    good = tmpdir / "good.csv"
    good.write_text(HEADER + "\n" + line(hsc="HSC0", mode="0", model="ST40", fw="V2.3",
                                         clock="I0.0") + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(good)])
    check("干净组态退出码 0", rc == 0, f"rc={rc}")
    bad = tmpdir / "bad.csv"
    bad.write_text(HEADER + "\n" + line(hsc="HSC0", mode="2", model="ST40", fw="V2.3",
                                        clock="I0.0") + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(bad)])
    check("有 ERROR 退出码 1", rc == 1, f"rc={rc}")
    blindonly = tmpdir / "blind.csv"
    blindonly.write_text(HEADER + "\n" + line(hsc="HSC0", mode="9", model="ST40", fw="V2.3",
                                              clock="I0.0", dir="I0.1", filt="0.2us") + "\n",
                         encoding="utf-8-sig")
    rc, out = run(["check", str(blindonly)])
    check("只有盲区时退出码 2", rc == 2, f"rc={rc}")
    rc, out = run(["check", str(tmpdir / "nope.csv")])
    check("文件不存在退出码 3", rc == 3, f"rc={rc}")

    # ---- 23. calc / map / demo ---------------------------------------- #
    rc, out = run(["calc", "--filter", "12.8us", "--model", "ST40", "--firmware", "V2.3"])
    check("calc 滤波 → 39.1 kHz", "39.1 kHz" in out)
    rc, out = run(["calc", "--filter", "3.2us", "--model", "ST40", "--firmware", "V2.3"])
    check("calc 3.2 μs → 156 kHz（与官方表一致）", "156 kHz" in out)
    rc, out = run(["calc", "--freq", "100k", "--model", "SR20", "--firmware", "V2.3"])
    check("calc 频率 → 建议 3.2 μs", "3.2 μs" in out)
    rc, out = run(["calc", "--filter", "1.6"])
    check("calc 没单位时不猜", "没写单位" in out)
    rc, out = run(["map"])
    check("map 里有 HSC3 的 SMD138", "SMD138" in out)
    check("map 里有滤波表 6.4 μs → 78 kHz", "6.4us" in out and "78 kHz" in out)
    rc, out = run(["demo"])
    check("demo 是 14 列（频率模式列可省）", out.strip().splitlines()[0].count(",") == 13)

    p = tmpdir / "demo.csv"
    p.write_text(hc.DEMO, encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("demo 跑出 C1（模式 2）", "C1" in out)
    check("demo 跑出 C2（HSC1 做不了模式 9）", "C2" in out)
    check("demo 跑出 C4（I0.1 冲突）", "C4" in out)
    check("demo 跑出 C6（滤波不够）", "C6" in out)
    check("demo 跑出 C8（SMD68）", "C8" in out)
    check("demo 跑出 C12（集电极开路）", "C12" in out)
    check("demo 退出码 1", rc == 1)

    # ---- 24. 文档与实现一致 ------------------------------------------- #
    impl_codes = set(__import__("re").findall(r'add\("(C\d+)"', SRC))
    doc_codes = set(__import__("re").findall(r"\| (C\d+) \|", DOC))
    check("文档里的 C 代码与实现完全一致", impl_codes == doc_codes,
          f"实现{len(impl_codes)}条 文档{len(doc_codes)}条 差={impl_codes ^ doc_codes}")
    check("文档写明 HSC1/HSC3 只有 1 个输入点", "只有 I0.1" in DOC and "只有 I0.3" in DOC)
    check("文档写明 8 种模式", "8 种模式" in DOC or "只有 8 个" in DOC)
    check("文档写明滤波公式", "1 / (2 × 滤波时间)" in DOC)
    check("文档写明单位不能省", "单位不能省" in DOC)
    check("文档写明 HSC3 是 SMD138", "SMD138" in DOC)
    check("文档写明倍频 0=4x", "0 = 4x" in DOC or "0=4x" in DOC)
    check("文档写明 100 Ω / 5 W 下拉电阻", "100 Ω / 5 W" in DOC)
    check("文档写明 V3 同字节限制", "同一个 IB" in DOC)
    check("文档写明 HSC4/HSC5 事件号不判", "不判" in DOC and "HSC4" in DOC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
