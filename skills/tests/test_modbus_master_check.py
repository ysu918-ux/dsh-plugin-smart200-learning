#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_modbus_master_check.py —— Modbus RTU 主站轮询核对回归（纯离线）。

钉九类事：

1. **官方硬数字**：波特率 8 档、校验 0/1/2、端口 0/1、超时 1~32767、
   从站 1~247、单条最多 120 字、主站库 **286 字节**（从站库是 781，两个不是一回事）。
2. **区段与方向**：`1xxxx` / `3xxxx` 只能读；`0xxxx` / `4xxxx` 可读可写。
   对着输入区发写请求，从站回 -101 或 103。
3. **时序算式**：一个字符 10 位（无校验）或 11 位（有校验）；
   读 N 个寄存器响应帧是 `5+2N` 字节；9600 读 40 字一次事务 ≈ 104 ms。
   这几个数字是本工具的全部价值所在，必须逐个钉住。
4. **一圈时间**：8 站 9600 读 40 字 ≈ 833 ms；同样的事放到 1200 bps 就是 6.67 秒。
   「最后一台数据好几秒才变」不是故障，是算术。
5. **掉线代价**：一台掉线要把 Timeout **全额等满**，一圈立刻多出一秒；
   全部掉线时一圈 = N × Timeout（这就是「从站全断电时 PLC 像卡住」的来历）。
6. **轮询链**：同一时刻只能一条 MBUS_MSG 使能；First 必须脉冲；
   非 Done 触发无法保证串行；并行或常 ON 都会报 6 号错误。
7. **L2/L3 必须可达**：`main()` 如果在校验阶段就把越界的 `--parity 3` / `--port 5`
   挡回去并退 3，那 L2/L3 就永远是死代码。所以纯数字一律原样透传，交给检查报。
8. **demo 覆盖 L0 + L5~L11 + L13~L15**（L1~L4 来自命令行全局参数、L12 来自 STL 文件，
   不在 CSV 里，单独测）。
9. **干净表退 0**：永远成立的边界说明不算盲区（第十一次钉这条）。

跑法：python tests/test_modbus_master_check.py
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

import modbus_master_check as mc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "modbus-master.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "modbus_master_check.py").read_text(encoding="utf-8")

COLS = ["站号", "读写", "功能码", "地址", "字数", "请求触发", "名称"]
HEADER = ",".join(COLS)


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def row(slave="", rw="", func="", addr="", count="", first="", name="") -> str:
    return ",".join([str(slave), rw, str(func), addr, str(count), first, name])


def cfg(**kw) -> dict:
    base = {"baud": None, "parity": None, "port": None, "timeout": None,
            "cm01": False, "turnaround": 0.0, "require": None,
            "library": None, "v_size": None, "hold_start": None,
            "max_hold": None, "awl": None}
    base.update(kw)
    return base


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = mc.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    """把 msg 与 action 拼起来查——结论在 msg、怎么改在 action，
    只查 msg 会漏掉一半文案（v5.37.0 踩过）。顺手把码记进覆盖率，
    否则只查文案的码（如 L14）在末尾汇总里会显得没覆盖。"""
    hit = [f for f in findings if f["code"] == code]
    if hit:
        SEEN.add(code)
    return " / ".join(f["msg"] + " " + (f.get("action") or "") for f in hit)


def run(argv: list[str]) -> tuple[int, str]:
    # 两路都收：`calc` 的输入错按约定印到 stderr（与 `check` 一致），只收 stdout 会把
    # 「说了什么」和「退了几」两件事一起看漏。
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = mc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mbmtest_"))

    # ---- 1. Modbus 地址解析 ------------------------------------------- #
    print("== 1. Modbus 地址解析 ==")
    ok("40001 → (holding, 0)", mc.parse_addr("40001") == ("holding", 0))
    ok("40041 → (holding, 40)", mc.parse_addr("40041") == ("holding", 40))
    ok("400001 六位写法 → (holding, 0)", mc.parse_addr("400001") == ("holding", 0))
    ok("4:1 → (holding, 0)", mc.parse_addr("4:1") == ("holding", 0))
    ok("4:40 → (holding, 39)", mc.parse_addr("4:40") == ("holding", 39))
    ok("00001 → (coil, 0)", mc.parse_addr("00001") == ("coil", 0))
    ok("1 → (coil, 0)", mc.parse_addr("1") == ("coil", 0))
    ok("9999 → (coil, 9998)", mc.parse_addr("9999") == ("coil", 9998))
    ok("10001 → (discrete, 0)", mc.parse_addr("10001") == ("discrete", 0))
    ok("30001 → (input_reg, 0)", mc.parse_addr("30001") == ("input_reg", 0))
    ok("30008 → (input_reg, 7)", mc.parse_addr("30008") == ("input_reg", 7))
    ok("300001 六位 → (input_reg, 0)", mc.parse_addr("300001") == ("input_reg", 0))
    ok("4x001 认不出", mc.parse_addr("4x001") is None)
    ok("空串认不出", mc.parse_addr("") is None)
    ok("非数字认不出", mc.parse_addr("保持寄存器") is None)
    ok("4:0 认不出（偏移从 1 起）", mc.parse_addr("4:0") is None)

    # ---- 2. 数值 / 时间 / 校验 / 触发 --------------------------------- #
    print("== 2. 数值 / 时间 / 校验 / 触发 ==")
    ok("parse_int('40') → 40", mc.parse_int("40") == 40)
    ok("parse_int('') → None", mc.parse_int("") is None)
    ok("parse_int('2.5') → None", mc.parse_int("2.5") is None)
    ok("1000 ms", mc.parse_time_ms("1000") == 1000)
    ok("1s → 1000 ms", mc.parse_time_ms("1s") == 1000)
    ok("2s → 2000 ms", mc.parse_time_ms("2s") == 2000)
    ok("20ms → 20", mc.parse_time_ms("20ms") == 20)
    ok("1.5s → 1500", mc.parse_time_ms("1.5s") == 1500)
    ok("空串 → None", mc.parse_time_ms("") is None)
    ok("乱写 → None", mc.parse_time_ms("很快") is None)
    ok("无 → 0", mc.norm_parity("无") == 0)
    ok("奇 → 1", mc.norm_parity("奇") == 1)
    ok("偶 → 2", mc.norm_parity("偶") == 2)
    ok("'2' → 2", mc.norm_parity("2") == 2)
    ok("**'3' → 3 而不是 None**（否则 L2 永远触发不了）", mc.norm_parity("3") == 3)
    ok("乱写 → None", mc.norm_parity("随便") is None)
    ok("上一条Done → done", mc.norm_trigger("上一条Done") == "done")
    ok("done → done", mc.norm_trigger("done") == "done")
    ok("脉冲 → pulse", mc.norm_trigger("脉冲") == "pulse")
    ok("常ON → always", mc.norm_trigger("常ON") == "always")
    ok("并行 → parallel", mc.norm_trigger("并行") == "parallel")
    ok("空串 → None", mc.norm_trigger("") is None)
    ok("乱写 → None", mc.norm_trigger("不知道") is None)

    # ---- 3. 功能码推断 ------------------------------------------------ #
    print("== 3. 功能码推断 ==")
    ok("holding 读 → 3", mc.infer_func("holding", "读", 40) == 3)
    ok("holding 写 1 个 → 6", mc.infer_func("holding", "写", 1) == 6)
    ok("holding 写 4 个 → 16", mc.infer_func("holding", "写", 4) == 16)
    ok("coil 读 → 1", mc.infer_func("coil", "读", 16) == 1)
    ok("coil 写 1 个 → 5", mc.infer_func("coil", "写", 1) == 5)
    ok("coil 写 8 个 → 15", mc.infer_func("coil", "写", 8) == 15)
    ok("discrete 读 → 2", mc.infer_func("discrete", "读", 8) == 2)
    ok("input_reg 读 → 4", mc.infer_func("input_reg", "读", 8) == 4)
    ok("只有 coil 与 holding 能被推断成写",
       all(mc.infer_func(a, "写", 1) in (5, 6) for a in ("coil", "holding")))

    # ---- 4. 字符位数与帧长 -------------------------------------------- #
    print("== 4. 字符位数与帧长 ==")
    ok("无校验 10 位", mc.char_bits(0) == 10)
    ok("奇校验 11 位", mc.char_bits(1) == 11)
    ok("偶校验 11 位", mc.char_bits(2) == 11)
    ok("读 40 字 → 请求 8 / 响应 85", mc.frame_bytes(3, 40) == (8, 85))
    ok("读 1 字 → 响应 7", mc.frame_bytes(3, 1) == (8, 7))
    ok("读 120 字 → 响应 245", mc.frame_bytes(3, 120) == (8, 245))
    ok("读 8 路输入寄存器 → 响应 21", mc.frame_bytes(4, 8) == (8, 21))
    ok("读 16 个线圈 → 响应 7（2 字节数据）", mc.frame_bytes(1, 16) == (8, 7))
    ok("读 8 个离散输入 → 响应 6（1 字节数据）", mc.frame_bytes(2, 8) == (8, 6))
    ok("写单寄存器 → 8/8", mc.frame_bytes(6, 1) == (8, 8))
    ok("写单线圈 → 8/8", mc.frame_bytes(5, 1) == (8, 8))
    ok("写 4 个寄存器 → 请求 17", mc.frame_bytes(16, 4) == (17, 8))
    ok("写 16 个线圈 → 请求 11", mc.frame_bytes(15, 16) == (11, 8))
    ok("写 8 个线圈 → 请求 10", mc.frame_bytes(15, 8) == (10, 8))

    # ---- 5. 事务耗时（本工具的核心算式） ------------------------------ #
    print("== 5. 事务耗时 ==")
    t = mc.tx_ms(3, 40, 9600, 0)
    ok("9600 无校验：一个字符 ≈ 1.0417 ms", abs(t["char_ms"] - 1.0416667) < 1e-4)
    ok("9600 读 40 字：请求 8.33 ms", abs(t["t_req"] - 8.3333) < 1e-3)
    ok("9600 读 40 字：响应 88.54 ms", abs(t["t_resp"] - 88.5417) < 1e-3)
    ok("9600 读 40 字：静默 7.29 ms", abs(t["gap_ms"] - 7.2917) < 1e-3)
    ok("**9600 读 40 字：一次事务 ≈ 104.17 ms**", abs(t["total"] - 104.1667) < 1e-2)
    t12 = mc.tx_ms(3, 40, 1200, 0)
    ok("**1200 读 40 字：一次事务 ≈ 833.33 ms**", abs(t12["total"] - 833.3333) < 1e-1)
    ok("波特率降 8 倍，事务时间也涨 8 倍",
       abs(t12["total"] / t["total"] - 8.0) < 1e-6)
    t19 = mc.tx_ms(3, 40, 19200, 0)
    ok("19200 读 40 字 ≈ 52.08 ms", abs(t19["total"] - 52.0833) < 1e-2)
    tp = mc.tx_ms(3, 40, 9600, 1)
    ok("有校验比无校验慢 10%（10 位 → 11 位）",
       abs(tp["total"] / t["total"] - 1.1) < 1e-6)
    ok("周转时间原样加进去", abs(mc.tx_ms(3, 40, 9600, 0, 20.0)["total"]
                              - t["total"] - 20.0) < 1e-9)
    ok("写单寄存器比读 40 字快得多",
       mc.tx_ms(6, 1, 9600, 0)["total"] < t["total"] / 3)
    ok("fmt_ms(104.17) 写 ms", mc.fmt_ms(104.1667) == "104 ms")
    ok("fmt_ms(833.3) 不足 1 秒写毫秒", mc.fmt_ms(833.3333) == "833 ms")
    ok("fmt_ms(1730) 超过 1 秒写秒（两位小数）", mc.fmt_ms(1730.0) == "1.73 s")
    ok("fmt_ms(0.5) 写 μs", mc.fmt_ms(0.5) == "500 μs")
    ok("fmt_ms(None) → —", mc.fmt_ms(None) == "—")
    ok("parity_txt 非法值也能显示", mc.parity_txt(3) == "非法(3)")
    ok("parity_txt 正常值", mc.parity_txt(0) == "无校验")

    # ---- 6. L0 行认不出 ----------------------------------------------- #
    print("== 6. L0 行认不出 ==")
    f, _ = mc.check(load(tmp, row(5, "读", 3, "4x001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("地址乱写 → L0", "L0" in codes(f))
    ok("L0 文案点出「地址」", "地址" in msgs(f, "L0"))
    f, _ = mc.check(load(tmp, row("", "读", 3, "40001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("站号空 → L0", "L0" in codes(f))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", "", "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("字数空 → L0", "L0" in codes(f))
    ok("认不出时不再往下算（不报 L6）", "L6" not in codes(f))

    # ---- 7. L1~L4 全局参数 -------------------------------------------- #
    print("== 7. L1~L4 全局参数 ==")
    # 干净基线：只有一条指令时，首条必须是脉冲（等「上一条 Done」等于等一个
    # 永远不出现的信号，L9 会报）。所以基线用「脉冲」而不是「上一条Done」。
    good = load(tmp, row(5, "读", 3, "40001", 4, "脉冲"))
    for b in mc.BAUD_TIERS:
        f, _ = mc.check(good, cfg(baud=b, parity=0, port=0, timeout=1000))
        ok(f"{b} 是合法档位", "L1" not in codes(f))
    f, _ = mc.check(good, cfg(baud=7200, parity=0, port=0, timeout=1000))
    ok("7200 → L1", "L1" in codes(f))
    ok("L1 文案列出 8 档", "115200" in msgs(f, "L1"))
    ok("L1 文案点出 2 号错误", "2 号错误" in msgs(f, "L1"))
    for p, name in ((0, "无"), (1, "奇"), (2, "偶")):
        f, _ = mc.check(good, cfg(baud=9600, parity=p, port=0, timeout=1000))
        ok(f"校验 {name} 合法", "L2" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=3, port=0, timeout=1000))
    ok("校验 3 → L2", "L2" in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("端口 0 合法", "L3" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=1, timeout=1000))
    ok("端口 1 未声明 CM01 → L3 WARN", "L3" in codes(f))
    ok("端口 1 的 L3 是 WARN",
       all(x["severity"] == "WARN" for x in f if x["code"] == "L3"))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=1, timeout=1000, cm01=True))
    ok("端口 1 且声明了 CM01 → 不报 L3", "L3" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=5, timeout=1000))
    ok("端口 5 → L3 ERROR", "L3" in codes(f))
    ok("端口 5 的 L3 是 ERROR",
       all(x["severity"] == "ERROR" for x in f if x["code"] == "L3"))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1))
    ok("超时 1 ms 合法（边界）", "L4" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=32767))
    ok("超时 32767 ms 合法（边界）", "L4" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=0))
    ok("超时 0 → L4", "L4" in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=40000))
    ok("超时 40000 → L4", "L4" in codes(f))
    ok("L4 文案点出 1 - 32767", "32767" in msgs(f, "L4"))

    # ---- 8. L5 超时够不够 --------------------------------------------- #
    print("== 8. L5 超时够不够 ==")
    r40 = load(tmp, row(5, "读", 3, "40001", 40, "上一条Done"))
    f, _ = mc.check(r40, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("超时 1000 对 104 ms 的事务够用", "L5" not in codes(f))
    f, _ = mc.check(r40, cfg(baud=9600, parity=0, port=0, timeout=50))
    ok("超时 50 ms 小于 104 ms → L5 ERROR", "L5" in codes(f))
    ok("L5 文案拆出请求与响应字节数", "请求 8 字节" in msgs(f, "L5"))
    ok("L5 文案点出 3 号错误", "3 号错误" in msgs(f, "L5"))
    f, _ = mc.check(r40, cfg(baud=9600, parity=0, port=0, timeout=120))
    ok("超时 120 ms 只比 104 多一点 → L5 WARN", "L5" in codes(f))
    ok("余量不足时是 WARN 不是 ERROR",
       all(x["severity"] == "WARN" for x in f if x["code"] == "L5"))
    r120 = load(tmp, row(5, "读", 3, "40001", 120, "上一条Done"))
    f, _ = mc.check(r120, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("读 120 字 271 ms 配超时 1000 够用", "L5" not in codes(f))
    f, _ = mc.check(r120, cfg(baud=1200, parity=0, port=0, timeout=1000))
    ok("同样 120 字降到 1200 bps 后超时 1000 不够 → L5", "L5" in codes(f))

    # ---- 9. L6 / L7 --------------------------------------------------- #
    print("== 9. L6 / L7 ==")
    for s in (1, 247):
        f, _ = mc.check(load(tmp, row(s, "读", 3, "40001", 4, "上一条Done")),
                        cfg(baud=9600, parity=0, port=0, timeout=1000))
        ok(f"从站 {s} 合法（边界）", "L6" not in codes(f))
    for s in (0, 248):
        f, _ = mc.check(load(tmp, row(s, "读", 3, "40001", 4, "上一条Done")),
                        cfg(baud=9600, parity=0, port=0, timeout=1000))
        ok(f"从站 {s} → L6", "L6" in codes(f))
    ok("L6 文案点出 1 - 247", "1 - 247" in msgs(f, "L6"))
    ok("L6 文案点出 4 号错误", "4 号错误" in msgs(f, "L6"))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", 120, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("正好 120 字不报 L7", "L7" not in codes(f))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", 121, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("121 字 → L7", "L7" in codes(f))
    ok("L7 文案强调「每一个」", "每一个" in msgs(f, "L7"))
    # 位与字是两个上限，不是同一个 120（v5.158.0 咬到的）：
    # 官方「最多读取或写入 120 个字或 1920 个位（240 个字节的数据）」，
    # 以前 L7 把 120 套到位上，一条合法的「读 200 个线圈」被判成超限。
    for n, why in ((200, "200 个线圈（合法，以前误报）"),
                   (1920, "正好 1920 位（边界）")):
        f, _ = mc.check(load(tmp, row(5, "读", 1, "00001", n, "上一条Done")),
                        cfg(baud=9600, parity=0, port=0, timeout=1000))
        ok(f"{why}不报 L7", "L7" not in codes(f))
    f, _ = mc.check(load(tmp, row(5, "读", 1, "00001", 1921, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("1921 位 → L7", "L7" in codes(f))
    ok("1921 位的 L7 文案按「位」算上限", "1920 个位" in msgs(f, "L7"))
    ok("L7 文案把 120 与 1920 说成同一个上限", "同一个上限" in msgs(f, "L7"))
    # 离散输入（1xxxx）同样按位算
    f, _ = mc.check(load(tmp, row(5, "读", 2, "10001", 200, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("读 200 个离散输入也不报 L7", "L7" not in codes(f))
    # 写线圈（功能码 15）同样按位算
    f, _ = mc.check(load(tmp, row(5, "写", 15, "00001", 200, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("写 200 个线圈（功能码 15）不报 L7", "L7" not in codes(f))

    # ---- 10. L8 区段与方向 -------------------------------------------- #
    print("== 10. L8 区段与方向 ==")
    f, _ = mc.check(load(tmp, row(5, "写", 16, "10001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("对 1xxxx 发写 → L8", "L8" in codes(f))
    ok("L8 文案点出「只支持读」", "只支持读" in msgs(f, "L8"))
    f, _ = mc.check(load(tmp, row(5, "写", 16, "30001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("对 3xxxx 发写 → L8", "L8" in codes(f))
    f, _ = mc.check(load(tmp, row(5, "写", 16, "40001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("对 4xxxx 写 → 合法", "L8" not in codes(f))
    f, _ = mc.check(load(tmp, row(5, "写", 3, "40001", 4, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("写却填了读的功能码 3 → L8", "L8" in codes(f))
    ok("L8 文案点出方向与功能码对不上", "功能码 3" in msgs(f, "L8"))

    # ---- 11. L9 / L10 / L15 轮询链 ------------------------------------ #
    print("== 11. L9 / L10 / L15 轮询链 ==")
    chain = load(tmp,
                 row(5, "读", 3, "40001", 10, "脉冲"),
                 row(5, "读", 3, "40011", 10, "上一条Done"),
                 row(6, "读", 3, "40001", 10, "上一条Done"))
    f, _ = mc.check(chain, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("标准 Done 链不报 L9/L10/L15",
       not ({"L9", "L10", "L15"} & codes(f)))
    par = load(tmp,
               row(5, "读", 3, "40001", 10, "脉冲"),
               row(6, "读", 3, "40001", 10, "并行"),
               row(7, "读", 3, "40001", 10, "并行"))
    f, _ = mc.check(par, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("两条并行 → L10", "L10" in codes(f))
    ok("L10 文案点出 6 号错误", "6 号错误" in msgs(f, "L10"))
    ok("L10 文案说清「同一时刻只能有一个」",
       "同一时刻只能有一个" in msgs(f, "L10"))
    f, _ = mc.check(par, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("并行的非首条也报 L9", len([x for x in f if x["code"] == "L9"]) == 2)
    alw = load(tmp,
               row(5, "读", 3, "40001", 10, "脉冲"),
               row(6, "读", 3, "40001", 10, "常ON"))
    f, _ = mc.check(alw, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("First 常 ON → L15", "L15" in codes(f))
    ok("L15 文案点出「必须使用脉冲」", "脉冲" in msgs(f, "L15"))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", 10, "上一条Done")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("只有一条时首条不是 Done 也报 L9（整链没有起点）", "L9" in codes(f))
    ok("L9 头条文案点出「没有起点」", "没有起点" in msgs(f, "L9"))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", 10, "脉冲")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("单条用脉冲触发是合法的（不报 L9）", "L9" not in codes(f))
    f, _ = mc.check(load(tmp, row(5, "读", 3, "40001", 10, "随便")),
                    cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("首条触发方式认不出 → L9（不知道谁在起链）", "L9" in codes(f))
    ok("L9 认不出时文案给出四个可填值", "并行" in msgs(f, "L9"))

    # ---- 12. L11 库存储区 --------------------------------------------- #
    print("== 12. L11 库存储区 ==")
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("不给 --library 时不刷 L11（避免每次运行都出一条 INFO）", "L11" not in codes(f))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              library=1000, v_size=12))
    ok("库区在 V 区内 → L11 INFO", "L11" in codes(f))
    ok("L11 是 INFO",
       all(x["severity"] == "INFO" for x in f if x["code"] == "L11"))
    ok("L11 文案写出 286 字节", "286" in msgs(f, "L11"))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              library=12200, v_size=12))
    ok("库区超出 V 区末尾 → L11 ERROR", "L11" in codes(f))
    ok("越界时不重复出 INFO",
       len([x for x in f if x["code"] == "L11"]) == 1)
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              library=1000, v_size=12, hold_start=900, max_hold=200))
    ok("库区与保持寄存器区重叠 → L11 ERROR", "L11" in codes(f))
    ok("重叠时文案点出「直接导致通信不上」",
       "直接导致通信不上" in msgs(f, "L11"))
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              library=1000, v_size=12, hold_start=2000, max_hold=200))
    ok("不重叠时不报 ERROR",
       all(x["severity"] != "ERROR" for x in f if x["code"] == "L11"))
    f, blind = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                                  library=1000))
    ok("给了库地址没给 V 区大小 → 报盲区",
       any("V 区总大小" in b for b in blind))

    # ---- 13. L12 DISI -------------------------------------------------- #
    print("== 13. L12 DISI ==")
    awl = tmp / "prog.awl"
    awl.write_text("NETWORK 1\nLD SM0.0\nCALL SBR_0\n", encoding="utf-8")
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              awl=str(awl)))
    ok("程序里没有 DISI → 不报 L12", "L12" not in codes(f))
    awl.write_text("NETWORK 1\nLD SM0.0\nDISI\n", encoding="utf-8")
    f, _ = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000,
                              awl=str(awl)))
    ok("程序里有 DISI → L12", "L12" in codes(f))
    ok("L12 是 WARN", all(x["severity"] == "WARN" for x in f if x["code"] == "L12"))
    ok("L12 文案点出「不能禁止中断」", "禁止中断" in msgs(f, "L12"))
    f, blind = mc.check(good, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("没给 --awl 时报盲区", any("DISI" in b for b in blind))

    # ---- 14. L13 / L14 一圈时间 --------------------------------------- #
    print("== 14. L13 / L14 一圈时间 ==")
    eight = load(tmp, *[row(s, "读", 3, "40001", 40, "上一条Done")
                        for s in (5, 6, 7, 8)])
    f, _ = mc.check(eight, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("L13 报一圈时间", "L13" in codes(f))
    ok("4 站 × 104 ms ≈ 417 ms 出现在文案里", "417 ms" in msgs(f, "L13"))
    ok("L13 报「单台掉线」", "单台掉线" in msgs(f, "L13"))
    ok("L13 单台掉线 = 417-104+1000 ≈ 1.31 s", "1.31 s" in msgs(f, "L13"))
    ok("L13 报「全部掉线」", "全部掉线" in msgs(f, "L13"))
    ok("4 站全掉线 = 4 × 1000 = 4.00 s", "4.00 s" in msgs(f, "L13"))
    f, _ = mc.check(eight, cfg(baud=9600, parity=0, port=0, timeout=1000,
                               require=2000))
    ok("要求 2s、实际 417ms → 满足", "满足" in msgs(f, "L14"))
    f, _ = mc.check(eight, cfg(baud=9600, parity=0, port=0, timeout=1000,
                               require=200))
    ok("要求 200ms、实际 417ms → 超了", "超过" in msgs(f, "L14"))
    ok("超要求时是 WARN", all(x["severity"] == "WARN" for x in f if x["code"] == "L14"))
    f, blind = mc.check(eight, cfg(baud=9600, parity=0, port=0, timeout=1000))
    ok("没给刷新要求时报盲区", any("刷新要求" in b for b in blind))

    # ---- 15. 退出码 ---------------------------------------------------- #
    print("== 15. 退出码 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n" + row(5, "读", 3, "40001", 20, "脉冲",
                                         "状态") + "\n", encoding="utf-8-sig")
    noaw = tmp / "ok.awl"
    noaw.write_text("NETWORK 1\nLD SM0.0\nCALL SBR_0\n", encoding="utf-8")
    base = ["check", str(clean), "--baud", "9600", "--parity", "无",
            "--port", "0", "--timeout", "1000", "--require", "2s",
            "--library", "1000", "--v-size", "12", "--awl", str(noaw)]
    rc, out = run(base)
    ok("干净表退 0", rc == 0, f"rc={rc}")
    ok("干净表输出「没有发现问题」", "没有发现问题" in out)
    ok("表头不把 INFO 算成问题（不出现「发现 N 条」配「没有问题」）",
       "没有发现问题，另有" in out and "发现 1 条问题" not in out)
    ok("干净表不因 BOUNDARY 退 2（第十一次钉这条）", "没查到（盲区）" not in out)
    ok("BOUNDARY 单独渲染成「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)
    ok("全 INFO 时单独列成「提示」，不混进「问题」", "提示" in out)
    rc, _ = run(["check", str(clean)])
    ok("什么都不给 → 退 2（有盲区，不是通过）", rc == 2, f"rc={rc}")
    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在 → 退 3", rc == 3, f"rc={rc}")
    rc, _ = run(["check", str(clean), "--parity", "随便"])
    ok("校验认不出 → 退 3", rc == 3, f"rc={rc}")
    rc, _ = run(["check", str(clean), "--turnaround", "很久"])
    ok("周转时间认不出 → 退 3", rc == 3, f"rc={rc}")
    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + row(0, "读", 3, "40001", 4, "上一条Done") + "\n",
                   encoding="utf-8-sig")
    rc, _ = run(["check", str(bad), "--baud", "9600", "--parity", "无",
                 "--port", "0", "--timeout", "1000", "--awl", str(noaw)])
    ok("有 ERROR → 退 1", rc == 1, f"rc={rc}")
    rc, _ = run(["check", str(clean), "--baud", "7200", "--parity", "3",
                 "--port", "5", "--timeout", "40000"])
    ok("**L1~L4 能真的报出来**（越界值不在 CLI 被提前挡掉）", rc == 1, f"rc={rc}")

    # ---- 16. JSON 输出 ------------------------------------------------- #
    print("== 16. JSON 输出 ==")
    rc, out = run(base + ["--json"])
    payload = json.loads(out)
    ok("JSON 含 rows", "rows" in payload and len(payload["rows"]) == 1)
    ok("JSON 含 findings", isinstance(payload["findings"], list))
    ok("JSON 含 blind", payload["blind"] == [])
    ok("JSON 里地址已解析", payload["rows"][0]["addr"] == ["holding", 0])
    ok("JSON 里功能码已推断", payload["rows"][0]["_func"] == 3)
    ok("JSON 不含 awl 路径", "awl" not in payload["config"])

    # ---- 17. map / calc / demo ---------------------------------------- #
    print("== 17. map / calc / demo ==")
    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    for token in ("MBUS_CTRL", "MBUS_MSG", "32767", "1 - 247", "120 字",
                  "286", "781", "3.5 字符", "6 号错误", "DISI",
                  "Modbus RTU Master2"):
        ok(f"map 里有「{token}」", token in out)
    ok("map 列出 8 档波特率", all(str(b) in out for b in mc.BAUD_TIERS))
    ok("map 列全读写错误码", all(str(c) in out for c in (-101, 102, 108)))
    rc, out = run(["calc", "--baud", "9600", "--parity", "无",
                   "--func", "3", "--count", "40", "--slaves", "8"])
    ok("calc 退 0", rc == 0)
    ok("calc 给出一次事务 104 ms", "104 ms" in out)
    ok("calc 给出 8 站一圈 833 ms", "833 ms" in out)
    ok("calc 给出掉线与全掉线两种情形", "掉线" in out and "全部掉线" in out)
    rc, out = run(["calc", "--baud", "9600", "--parity", "无",
                   "--func", "3", "--count", "40", "--slaves", "8",
                   "--timeout", "50"])
    ok("calc 超时不够时明确警告", "3 号错误" in out)
    rc, out = run(["calc", "--baud", "9600", "--parity", "无",
                   "--func", "3", "--count", "40", "--slaves", "8",
                   "--require", "200ms"])
    ok("calc 不达标时给出「提高波特率」的建议", "波特率提到" in out)
    rc, out = run(["calc", "--baud", "7200", "--parity", "无", "--count", "4"])
    ok("calc 波特率非法时列出合法档位", "不在官方 8 档" in out)
    ok("calc 波特率非法 → 退 3（算不出来就不是成功）", rc == 3, f"rc={rc}")
    rc, out = run(["calc", "--baud", "9600", "--parity", "无", "--count", "121"])
    ok("calc 数量超 120 时说明是「每条指令」的上限", "每条指令" in out)
    ok("calc 数量超上限 → 退 3", rc == 3, f"rc={rc}")
    rc, out = run(["calc", "--baud", "9600", "--parity", "无", "--count", "0"])
    ok("calc 数量 0 → 退 3（不许悄悄当成 1）", rc == 3, f"rc={rc}")
    rc, out = run(["calc"])
    ok("calc 不带参数时给用法", "用法" in out)
    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 第一行是表头", out.startswith("站号,"))

    # ---- 18. demo 覆盖 ------------------------------------------------- #
    print("== 18. demo 覆盖 ==")
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(mc.DEMO, encoding="utf-8")
    rc, out = run(["check", str(demo_csv), "--baud", "1200", "--parity", "无",
                   "--port", "0", "--timeout", "500", "--require", "2s",
                   "--library", "0", "--v-size", "12", "--awl", str(noaw)])
    covered = set(re.findall(r"\] (L\d+) ", out))
    want = {"L0", "L5", "L6", "L7", "L8", "L9", "L10", "L11", "L13", "L14", "L15"}
    ok("demo 覆盖 L0 + L5~L11 + L13~L15（L1~L4 来自命令行、L12 来自 STL）",
       want <= covered, f"缺 {sorted(want - covered)}")
    ok("demo 退 1", rc == 1)
    ok("CHECK_CODES 与源码里实际用到的码一致",
       set(mc.CHECK_CODES) == set(re.findall(r'add\("(L\d+)"', SRC)))
    ok("CHECK_CODES 无重复", len(mc.CHECK_CODES) == len(set(mc.CHECK_CODES)))
    ok("检查码前缀 L 未被其他脚本占用",
       all(not re.search(r'"L\d+"', (ROOT / "scripts" / f).read_text(encoding="utf-8"))
           for f in ("modbus_map.py", "profinet_idev_check.py",
                     "dio_cfg_check.py", "freeport_check.py")))

    # ---- 19. 文档与源码同步 -------------------------------------------- #
    print("== 19. 文档与源码同步 ==")
    ok("文档存在且提到工具名", "modbus_master_check.py" in DOC)
    ok("文档写清主站库 286 字节", "286" in DOC)
    ok("文档写清从站库 781 字节（并强调不是一回事）",
       "781" in DOC and "不是一回事" in DOC)
    ok("文档写清超时 1~32767", "32767" in DOC)
    ok("文档写清从站 1~247", "1 ~ 247" in DOC or "1~247" in DOC)
    ok("文档写清单条 120 字", "120" in DOC)
    ok("文档写清 8 档波特率", all(str(b) in DOC for b in mc.BAUD_TIERS))
    ok("文档写清 6 号是组态错、3 号是现场问题",
       "6 号是组态错" in DOC and "3 号是现场问题" in DOC)
    ok("文档列出全部 16 个检查码", all(f"| {c} |" in DOC for c in mc.CHECK_CODES))
    ok("文档有时序算式一节", "一圈要多久" in DOC)
    ok("文档有边界与盲区一节", "边界与盲区" in DOC)
    ok("文档把 3.5 字符标成规范而非西门子页面", "3.5 字符" in DOC and "规范" in DOC)
    ok("源码常量与文档一致：MASTER_LIB_BYTES=286",
       "MASTER_LIB_BYTES = 286" in SRC and "286" in DOC)
    ok("源码常量与文档一致：MAX_WORDS=120 / MAX_BITS=1920 / MAX_BYTES=240",
       "MAX_WORDS = 120" in SRC and "MAX_BITS = 1920" in SRC
       and "MAX_BYTES = 240" in SRC
       and "1920" in DOC and "120 个字" in DOC)
    ok("count_limit 按区段给上限（位 1920 / 字 120）",
       mc.count_limit("coil") == (1920, "位")
       and mc.count_limit("discrete") == (1920, "位")
       and mc.count_limit("holding") == (120, "字")
       and mc.count_limit("input_reg") == (120, "字"))
    ok("1920 位与 120 字折成同一个字节数（240）",
       mc.MAX_BITS // 8 == mc.MAX_BYTES and mc.MAX_WORDS * 2 == mc.MAX_BYTES)
    ok("源码常量与文档一致：SILENT_CHARS=3.5",
       "SILENT_CHARS = 3.5" in SRC)
    ok("BOUNDARY 是常量且单独渲染（不是盲区）",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(mc.BOUNDARY) >= 5)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
