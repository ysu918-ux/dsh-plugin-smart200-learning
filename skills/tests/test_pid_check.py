#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pid_check.py —— PID 回路组态体检回归（纯离线）。

钉七类事：

1. **36 / 80 / 120 是三个不同的东西**：指令块 36、经典完整表 80、SMART 向导 120。
   按 36 给向导留地方，后面的回路一定压上来。
2. **回路数分代**：V2.8 及以上 16 个、低于 V2.8 8 个；向导与指令块共用名额。
3. **采样节拍可以算**：中断周期 × 分频 跟 Ts 一比就是倍率；SMB34 最大 255 ms。
4. **归一化两个数不能照抄经典 S7-200**：跨度 27648（不是 32000）、
   4~20 mA 零点 5530（不是 6400）。
5. **Ti / Td 单位是分钟，Ts 是秒**；想关积分要把 Ti 设很大，不是设 0。
6. **Kc = 0 本身合法**（纯积分），只有三项全灭才是不动作。
7. **双向 PID 是 V2.8 的新功能**，负向输出会走到 -1.0。

跑法：python tests/test_pid_check.py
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


import argparse
import contextlib
import io
import math
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import pid_check as pc  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "pid-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "pid_check.py").read_text(encoding="utf-8")

COLS = ["回路", "固件", "方式", "表起址", "表长", "采样时间", "积分时间", "微分时间",
        "增益", "中断周期", "分频", "过程值量程", "设定值范围", "输出量程",
        "占用SMB34", "使能", "手动", "手动输出", "手动写输出", "符号冲突",
        "归一化除数", "双向"]
HEADER = ",".join(COLS)
KEY = {"loop": "回路", "fw": "固件", "mode": "方式", "table": "表起址",
       "tsize": "表长", "ts": "采样时间", "ti": "积分时间", "td": "微分时间",
       "kc": "增益", "itv": "中断周期", "div": "分频", "pv": "过程值量程",
       "sp": "设定值范围", "out": "输出量程", "smb34": "占用SMB34",
       "enable": "使能", "manual": "手动", "man": "手动输出",
       "aqw": "手动写输出", "sym": "符号冲突", "span": "归一化除数",
       "bi": "双向"}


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
    data, err = pc.load_rows(p)
    assert err is None, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = pc.main(argv)
    return rc, buf.getvalue()


def calc(**kw) -> str:
    base = dict(ts=None, itv=None, div=None, raw=None, span=None,
                bipolar=False, offset20=False, ti=None, td=None)
    base.update(kw)
    return pc.render_calc(argparse.Namespace(**base))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pidtest_"))

    # ---- 1. 解析与归一化 ---------------------------------------------- #
    print("== 1. 解析与归一化 ==")
    check("parse_ms 250ms", pc.parse_ms("250ms") == 250.0)
    check("parse_ms 0.25s", pc.parse_ms("0.25s") == 250.0)
    check("parse_ms 1s", pc.parse_ms("1s") == 1000.0)
    check("parse_ms 1 秒", pc.parse_ms("1 秒") == 1000.0)
    check("parse_ms 无单位按秒", pc.parse_ms("1.0") == 1000.0)
    check("parse_ms 认不出", pc.parse_ms("abc") is None)
    check("parse_ms 空", pc.parse_ms("") is None)

    check("parse_ts 1.0s → 1.0", pc.parse_ts("1.0s") == 1.0)
    check("parse_ts 250ms → 0.25", pc.parse_ts("250ms") == 0.25)
    check("parse_ts 1 → 1.0", pc.parse_ts("1") == 1.0)
    check("parse_ts 认不出", pc.parse_ts("x") is None)

    check("parse_addr VB100", pc.parse_addr("VB100") == 100)
    check("parse_addr VW200", pc.parse_addr("VW200") == 200)
    check("parse_addr VD300", pc.parse_addr("VD300") == 300)
    check("parse_addr V400", pc.parse_addr("V400") == 400)
    check("parse_addr 纯数字", pc.parse_addr("500") == 500)
    check("parse_addr 小写也认", pc.parse_addr("vb100") == 100)
    check("parse_addr 只有前缀", pc.parse_addr("VB") is None)
    check("parse_addr 空", pc.parse_addr("") is None)

    check("parse_range 0~27648", pc.parse_range("0~27648") == (0.0, 27648.0))
    check("parse_range -27648~27648",
          pc.parse_range("-27648~27648") == (-27648.0, 27648.0))
    check("parse_range ±27648", pc.parse_range("±27648") == (-27648.0, 27648.0))
    check("parse_range 5530~27648", pc.parse_range("5530~27648") == (5530.0, 27648.0))
    check("parse_range 0-27648 用连字符", pc.parse_range("0-27648") == (0.0, 27648.0))
    check("parse_range 数字量", pc.parse_range("数字量") is None)
    check("parse_range 空", pc.parse_range("") is None)

    check("parse_fw V2.8", pc.parse_fw("V2.8") == (2, 8))
    check("parse_fw 2.5", pc.parse_fw("2.5") == (2, 5))
    check("parse_fw v3.2", pc.parse_fw("v3.2") == (3, 2))
    check("parse_fw 认不出", pc.parse_fw("abc") is None)

    check("norm_mode 向导", pc.norm_mode("向导") == "wizard")
    check("norm_mode PID指令块", pc.norm_mode("PID指令块") == "instr")
    check("norm_mode 自编程", pc.norm_mode("自编程") == "calc")
    check("norm_mode 认不出", pc.norm_mode("?") is None)

    check("norm_yes 是", pc.norm_yes("是") is True)
    check("norm_yes 否", pc.norm_yes("否") is False)
    check("norm_yes Y", pc.norm_yes("Y") is True)
    check("norm_yes 认不出", pc.norm_yes("?") is None)

    check("fmt_ms 250 → 250 ms", pc.fmt_ms(250) == "250 ms")
    check("fmt_ms 1000 → 1 s", pc.fmt_ms(1000) == "1 s")
    check("fmt_ms 2000 → 2 s", pc.fmt_ms(2000) == "2 s")
    check("fmt_ms 500 → 500 ms", pc.fmt_ms(500) == "500 ms")

    check("is_offset20 单极不算", pc.is_offset20((0.0, 27648.0)) is False)
    check("is_offset20 5530 起算", pc.is_offset20((5530.0, 27648.0)) is True)
    check("is_offset20 None", pc.is_offset20(None) is False)

    # ---- 2. 回路数上限与表长 ------------------------------------------ #
    print("\n== 2. 回路数上限与表长 ==")
    check("loop_limit 固件未知 → 8", pc.loop_limit(None) == 8)
    check("loop_limit V2.5 → 8", pc.loop_limit((2, 5)) == 8)
    check("loop_limit V2.7 → 8", pc.loop_limit((2, 7)) == 8)
    check("loop_limit V2.8 → 16", pc.loop_limit((2, 8)) == 16)
    check("loop_limit V3.1 → 16", pc.loop_limit((3, 1)) == 16)

    check("table_bytes 向导 120", pc.table_bytes("wizard") == 120)
    check("table_bytes 指令块 36", pc.table_bytes("instr") == 36)
    check("table_bytes 自编程不判", pc.table_bytes("calc") is None)
    check("table_bytes None", pc.table_bytes(None) is None)

    check("三个长度常数是 36 / 80 / 120",
          (pc.TABLE_ACTIVE, pc.TABLE_CLASSIC, pc.TABLE_WIZARD) == (36, 80, 120))

    # ---- 3. P0 回路号 ------------------------------------------------ #
    print("\n== 3. P0 回路号 ==")
    f, _ = pc.check(load(tmp, line(loop=8, fw="V2.5", mode="向导")))
    check("P0 V2.5 用 8 号回路报错", "P0" in codes(f))
    check("P0 文案提到 V2.8 起才是 16", "V2.8" in msgs(f, "P0"))
    f, _ = pc.check(load(tmp, line(loop=8, fw="V2.8", mode="向导")))
    check("P0 V2.8 用 8 号回路不报", "P0" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=15, fw="V2.8", mode="向导")))
    check("P0 V2.8 用 15 号回路不报", "P0" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop="abc", mode="向导")))
    check("P0 回路号认不出", "P0" in codes(f))
    f, _ = pc.check(load(tmp, line(loop=-1, mode="向导")))
    check("P0 负数回路号", "P0" in codes(f))

    # ---- 4. P1 重复与总数 -------------------------------------------- #
    print("\n== 4. P1 重复与总数 ==")
    f, _ = pc.check(load(tmp,
                         line(loop=1, mode="向导", table="VB100", tsize=120),
                         line(loop=1, mode="向导", table="VB300", tsize=120)))
    check("P1 回路号重复", "P1" in codes(f))
    check("P1 文案提到共用名额", "共用" in msgs(f, "P1"))
    rows = [line(loop=i, fw="V2.5", mode="向导",
                 table=f"VB{100 + i * 130}", tsize=120) for i in range(10)]
    f, _ = pc.check(load(tmp, *rows))
    check("P1 整表超过 8 个（V2.5）", "P1" in codes(f))
    check("P1 整表文案带上限 8", "上限 8" in msgs(f, "P1"))
    rows = [line(loop=i, fw="V2.8", mode="向导",
                 table=f"VB{100 + i * 130}", tsize=120) for i in range(16)]
    f, _ = pc.check(load(tmp, *rows))
    check("P1 16 个在 V2.8 上不报总数", "上限" not in msgs(f, "P1"))

    # ---- 5. P2 地址与预留 -------------------------------------------- #
    print("\n== 5. P2 地址与预留 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", table="VB100", tsize=36)))
    check("P2 向导只留 36 字节报错", "P2" in codes(f))
    check("P2 解释 36 是活动表", "活动表" in msgs(f, "P2"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", table="VB100", tsize=80)))
    check("P2 向导只留 80 字节也报错", "P2" in codes(f))
    check("P2 解释 80 是经典 S7-200", "经典 S7-200" in msgs(f, "P2"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", table="VB100", tsize=120)))
    check("P2 向导留 120 字节不报", "P2" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", table="VB100", tsize=36)))
    check("P2 指令块留 36 字节不报", "P2" not in codes(f))
    f, _ = pc.check(load(tmp,
                         line(loop=0, mode="向导", table="VB100", tsize=120),
                         line(loop=1, mode="指令块", table="VB150", tsize=36)))
    check("P2 地址重叠", "P2" in codes(f))
    check("P2 重叠文案带区间", "VB100~VB219" in msgs(f, "P2"))
    f, _ = pc.check(load(tmp,
                         line(loop=0, mode="指令块", table="VB100", tsize=36),
                         line(loop=1, mode="指令块", table="VB136", tsize=36)))
    check("P2 紧邻不重叠不报", "P2" not in codes(f))

    # ---- 6. P3 / P4 / P5 采样节拍 ------------------------------------ #
    print("\n== 6. P3 / P4 / P5 采样节拍 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s")))
    check("P3 没有中断周期", "P3" in codes(f))
    check("P3 文案提到不推荐主程序", "不推荐" in msgs(f, "P3"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s", div=4)))
    check("P3 只给分频也算没有基准", "P3" in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s", itv="250ms")))
    check("P3 有中断周期就不报", "P3" not in codes(f))

    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s",
                                   itv="250ms", div=4)))
    check("P4 1s = 250ms×4 不报", "P4" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="0.5s",
                                   itv="100ms", div=1)))
    check("P4 500ms vs 100ms 报错", "P4" in codes(f))
    check("P4 算出 5 倍", "5 倍" in msgs(f, "P4"))
    check("P4 说积分放大", "放大到原来的 5 倍" in msgs(f, "P4"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s",
                                   itv="250ms", div=1)))
    check("P4 1s vs 250ms 报错", "P4" in codes(f))
    check("P4 算出 4 倍", "4 倍" in msgs(f, "P4"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="2s",
                                   itv="250ms", div=1)))
    check("P4 Ts 超 255ms 给出 250ms×8", "250 ms 中断 × 8 次" in msgs(f, "P4"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="250ms",
                                   itv="250ms", div=4)))
    check("P4 慢 4 倍也报", "P4" in codes(f))
    check("P4 慢的时候说削弱", "削弱到原来的 1/4" in msgs(f, "P4"))

    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="1s",
                                   itv="300ms", div=1)))
    check("P5 中断周期 300ms 超上限", "P5" in codes(f))
    check("P5 文案提到 255", "255" in msgs(f, "P5"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ts="250ms",
                                   itv="250ms", div=1)))
    check("P5 正好 255ms 以内不报", "P5" not in codes(f))

    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", ts="1s",
                                   itv="250ms", div=4)))
    check("P4 向导按 SMB34 自己排，一致不报", "P4" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", ts="1s",
                                   itv="100ms", div=1)))
    check("P4 向导里填了别的中断 → WARN", "P4" in codes(f))
    check("P4 向导那条是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "P4"))

    # ---- 7. P6 SMB34 ------------------------------------------------ #
    print("\n== 7. P6 SMB34 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", smb34="是")))
    check("P6 占用 SMB34 报错", "P6" in codes(f))
    check("P6 文案提到 PID 将停止工作", "停止工作" in msgs(f, "P6"))

    # ---- 8. P7 使能 -------------------------------------------------- #
    print("\n== 8. P7 使能 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", enable="I0.0")))
    check("P7 向导用 I0.0 使能报错", "P7" in codes(f))
    check("P7 文案提到不能串条件", "不能串联" in msgs(f, "P7"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", enable="SM0.0")))
    check("P7 向导用 SM0.0 不报", "P7" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", enable="条件")))
    check("P7 指令块用条件使能不报（EN=0 就是手动）", "P7" not in codes(f))

    # ---- 9. P8 / P9 归一化与零点 ------------------------------------- #
    print("\n== 9. P8 / P9 归一化与零点 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", span=32000)))
    check("P8 除数 32000 报错", "P8" in codes(f))
    check("P8 算出 0.864", "0.864" in msgs(f, "P8"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", pv="0~32000")))
    check("P8 过程值量程 32000 报错", "P8" in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", out="0~32000")))
    check("P8 输出量程 32000 报错", "P8" in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", span=27648,
                                   pv="0~27648", out="0~27648")))
    check("P8 全用 27648 不报", "P8" not in codes(f))

    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", out="6400~32000")))
    check("P9 零点 6400 报错", "P9" in codes(f))
    check("P9 文案提到 5530", "5530" in msgs(f, "P9"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", pv="6000~27648")))
    check("P9 零点不是 5530 也提示", "P9" in codes(f))
    check("P9 那条是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "P9"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", pv="5530~27648")))
    check("P9 5530~27648 不报", "P9" not in codes(f))

    # ---- 10. P10 时间单位 -------------------------------------------- #
    print("\n== 10. P10 时间单位 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ti=0)))
    check("P10 Ti=0 报错", "P10" in codes(f))
    check("P10 文案说要设很大", "10000.0" in msgs(f, "P10"))
    check("P10 Ti=0 是 ERROR",
          all(x["severity"] == "ERROR" for x in f if x["code"] == "P10"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ti=0.5)))
    check("P10 Ti=0.5 提示 30 秒", "30 秒" in msgs(f, "P10"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ti=10)))
    check("P10 Ti=10 不报", "P10" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", td=0.05)))
    check("P10 Td=0.05 提示 3 秒", "3 秒" in msgs(f, "P10"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", td=0)))
    check("P10 Td=0 就是不用微分，不报", "P10" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", ti="inf")))
    check("P10 Ti=inf 是关积分，不报", "P10" not in codes(f))

    # ---- 11. P11 符号 ------------------------------------------------ #
    print("\n== 11. P11 符号 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", kc=0,
                                   ti="inf", td=0)))
    check("P11 三项全灭报错", "P11" in codes(f))
    check("P11 文案提到 Mx", "Mx" in msgs(f, "P11"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", kc=0, ti=10, td=0)))
    check("P11 Kc=0 纯积分合法，不报", "P11" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", kc=-1, ti=-5)))
    check("P11 Kc 与 Ti 双负提示", "P11" in codes(f))
    check("P11 双负文案说变回正作用", "变回正作用" in msgs(f, "P11"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="指令块", kc=-1, ti=5)))
    check("P11 只 Kc 取负是正常反作用", "P11" not in codes(f))

    # ---- 12. P12 手动 ------------------------------------------------ #
    print("\n== 12. P12 手动 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", manual="是", man=1.5)))
    check("P12 手动输出 1.5 报错", "P12" in codes(f))
    check("P12 文案提到 0.5 与 13824", "13824" in msgs(f, "P12"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", manual="是", man=0.5)))
    check("P12 手动输出 0.5 不报", "P12" not in codes(f))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", manual="是",
                                   man=0.5, aqw="是")))
    check("P12 手动时还给 AQW 赋值报错", "P12" in codes(f))
    check("P12 文案说两处写同一个输出", "两处写同一个输出" in msgs(f, "P12"))
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", manual="否", aqw="是")))
    check("P12 不是手动模式就不管 AQW", "P12" not in codes(f))

    # ---- 13. P13 符号冲突 -------------------------------------------- #
    print("\n== 13. P13 符号冲突 ==")
    f, _ = pc.check(load(tmp, line(loop=0, mode="向导", sym="是")))
    check("P13 重新分配符号名报错", "P13" in codes(f))
    check("P13 文案说 PID 不执行", "不执行" in msgs(f, "P13"))

    # ---- 14. P14 双向 PID -------------------------------------------- #
    print("\n== 14. P14 双向 PID ==")
    f, _ = pc.check(load(tmp, line(loop=0, fw="V2.5", mode="向导", bi="是")))
    check("P14 V2.5 上用双向报错", "P14" in codes(f))
    check("P14 文案说 V2.8 新功能", "V2.8" in msgs(f, "P14"))
    f, _ = pc.check(load(tmp, line(loop=0, fw="V2.8", mode="向导", bi="是",
                                   out="0~27648")))
    check("P14 V2.8 上不报固件错", "P14" in codes(f))
    check("P14 单极性输出给 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "P14"))
    check("P14 文案提到 -1.0", "-1.0" in msgs(f, "P14"))
    f, _ = pc.check(load(tmp, line(loop=0, fw="V2.8", mode="向导", bi="是",
                                   out="-27648~27648")))
    check("P14 双向配双极性不报", "P14" not in codes(f))

    # ---- 15. 退出码 -------------------------------------------------- #
    print("\n== 15. 退出码 ==")
    ok = tmp / "ok.csv"
    ok.write_text(HEADER + "\n" + line(loop=0, fw="V2.8", mode="向导",
                                       table="VB100", tsize=120, ts="1s",
                                       ti=10, td=0, kc=1, pv="0~27648",
                                       out="0~27648", enable="SM0.0",
                                       span=27648) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(ok)])
    check("干净但有盲区 → 退出码 2", rc == 2, f"rc={rc}")
    check("干净表输出「没有发现问题」", "没有发现问题" in out)

    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + line(loop=0, mode="向导", enable="I0.0")
                   + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(bad)])
    check("有 ERROR → 退出码 1", rc == 1, f"rc={rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在 → 退出码 3", rc == 3, f"rc={rc}")

    empty = tmp / "empty.csv"
    empty.write_text("x\n", encoding="utf-8")
    rc, _ = run(["check", str(empty)])
    check("只有表头 → 退出码 3", rc == 3, f"rc={rc}")

    # ---- 16. calc ---------------------------------------------------- #
    print("\n== 16. calc ==")
    s = calc(ts="1s", itv="250ms", div=4)
    check("calc 1s = 250ms×4 判一致", "一致" in s)
    check("calc 打印实际值", "实际 1 s" in s)
    s = calc(ts="1s", itv="100ms", div=1)
    check("calc 1s vs 100ms 说 10 倍", "10 倍" in s)
    check("calc 说放大到原来的 10 倍", "放大到原来的 10 倍" in s)
    check("calc 给 250ms×4 的做法", "250 ms 中断 × 4 次" in s)
    check("calc 不出现「原10」这种粘连", "原10" not in s)
    s = calc(ts="1s", itv="300ms", div=1)
    check("calc 中断超 255 提示", "超过 SMB34 上限" in s)
    s = calc(raw=13824, span=27648)
    check("calc 13824/27648 = 0.5", "0.5" in s)
    check("calc 打出算式", "13824 / 27648" in s)
    s = calc(raw=5530, offset20=True)
    check("calc 5530 在 20% 偏移下是 0", "归一化 0" in s)
    check("calc 20% 偏移算式带减 5530", "(5530 - 5530)" in s)
    s = calc(raw=-13824, bipolar=True)
    check("calc 双极 -13824 → 0.25", "0.25" in s)
    s = calc(raw=40000)
    check("calc 超 1.0 给提示", "超出 0.0~1.0" in s)
    s = calc(raw=13824, span=32000)
    check("calc 32000 提醒是经典 S7-200", "经典 S7-200" in s)
    s = calc(ti="10")
    check("calc Ti 10 分钟 = 600 秒", "600 秒" in s)
    s = calc(ti="0")
    check("calc Ti=0 说错", "错" in s)
    s = calc(ti="inf")
    check("calc Ti=inf 说没有积分", "没有积分" in s)
    s = calc(td="0")
    check("calc Td=0 说作 PI", "PI" in s)
    s = calc()
    check("calc 无参数给用法", "给一组参数" in s)

    # ---- 17. map ----------------------------------------------------- #
    print("\n== 17. map ==")
    m = pc.render_map()
    check("map 有偏移 0/4/8/12/16/20/24/28/32",
          all(f"  {o}" in m for o in ("0", "4", "8", "12", "16", "20", "24", "28", "32")))
    check("map 写 36 字节活动表", "36 字节" in m)
    check("map 写 80 字节经典表", "80 字节" in m)
    check("map 写 120 字节向导", "120 字节" in m)
    check("map 写 16 与 8 回路", "16" in m and "8" in m)
    check("map 写 5530", "5530" in m)
    check("map 写 27648", "27648" in m)
    check("map 写 32000 是经典", "32000" in m)
    check("map 写 255 ms", "255 ms" in m)
    check("map 写 SM0.0", "SM0.0" in m)
    check("map 写 Ti 分钟", "分钟" in m)
    check("map 写无扰三动作", "Mx ← 当前 Mn" in m)
    check("map 写 Kc=0 按 1.0 算", "按 1.0 算" in m)

    # ---- 18. demo ---------------------------------------------------- #
    print("\n== 18. demo ==")
    rc, out = run(["demo"])
    check("demo 退出码 0", rc == 0)
    check("demo 是 CSV 表头", out.startswith("回路,"))
    p = tmp / "demo.csv"
    p.write_text(out, encoding="utf-8")
    data, err = pc.load_rows(p)
    check("demo 能被自己读回来", err is None and len(data) == 6, str(err))
    rc, out2 = run(["check", str(p)])
    check("demo 跑 check 退出码 1", rc == 1)
    f, _ = pc.check(data)
    check("demo 至少命中 8 个不同代码", len(codes(f)) >= 8, str(sorted(codes(f))))
    check("demo 命中 P4", "P4" in codes(f))
    check("demo 命中 P6", "P6" in codes(f))
    check("demo 命中 P8", "P8" in codes(f))
    check("demo 命中 P12", "P12" in codes(f))

    # ---- 19. 文档与实现一致 ------------------------------------------ #
    print("\n== 19. 文档与实现一致 ==")
    impl_codes = set(re.findall(r'add\("(P\d+)"', SRC))
    doc_codes = set(re.findall(r"\| (P\d+) \|", DOC))
    check("文档里的 P 代码与实现完全一致", impl_codes == doc_codes,
          f"实现{len(impl_codes)}条 文档{len(doc_codes)}条 差={impl_codes ^ doc_codes}")
    check("文档写明三个长度 36 / 80 / 120",
          "36" in DOC and "80" in DOC and "120" in DOC)
    check("文档写明 V2.8 分界", "V2.8" in DOC)
    check("文档写明 16 与 8", "16" in DOC and "8" in DOC)
    check("文档写明 27648", "27648" in DOC)
    check("文档写明 5530", "5530" in DOC)
    check("文档写明 32000 是经典", "32000" in DOC)
    check("文档写明 6400 是经典", "6400" in DOC)
    check("文档写明 255 ms", "255 ms" in DOC)
    check("文档写明 SM0.0", "SM0.0" in DOC)
    check("文档写明 Ti/Td 单位分钟", "分钟" in DOC)
    check("文档写明 Ti 设很大不是设 0", "10000.0" in DOC)
    check("文档写明 Kc=0 按 1.0 算", "1.0" in DOC)
    check("文档写明没有经验参数", "经验参数" in DOC)
    check("文档写明 36 之后不逐字段判", "不逐字段判" in DOC)
    check("源码里 Ti/Td 单位说明与文档一致",
          "分钟" in SRC and "秒" in SRC)
    check("源码 docstring 列了 P0~P14",
          all(f"P{i}" in SRC for i in range(15)))
    check("源码没有把 32000 当 SMART 的跨度",
          "SPAN_SMART = 27648" in SRC and "SPAN_CLASSIC = 32000" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
