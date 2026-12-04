#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_analog_cfg_check.py —— 模拟量输入通道组态核对回归（纯离线）。

钉六类事：

1. **AE 模块两通道一组**：偶数通道的类型与量程同样适用于奇数通道
   （官方原文）。同组不可能"一个是电压一个是电流"。
2. **电流量程只有 0-20mA 一档**，官方没有 4-20mA 可选。
   4~20mA 传感器照样选 0-20mA，靠程序里 5530 的起点换算。
3. **RTD 与 AE 的组态粒度相反**：RTD 逐通道，AE 成组。
   拿成组规则去套 RTD 会全是假报错——分组时必须把纯 RTD 组排除。
4. **G1 必须可达**：分组时若先按 kind 过滤，同组混合类型永远凑不出来，
   G1 就是死代码。所以分组不过滤 kind。
5. **电阻型 2/3/4 线制无法组态温度标定**（官方明注），
   所以"电阻型 + 摄氏度"这个组合本身就是矛盾。
6. **没填就不判**：抑制/平滑/标定缺了就进盲区，不拿默认值猜。

跑法：python tests/test_analog_cfg_check.py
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

import analog_cfg_check as ac  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "analog-cfg.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "analog_cfg_check.py").read_text(encoding="utf-8")

HEADER = "模块,通道,信号类型,量程,RTD类型,标定,抑制,平滑,传感器制式,程序原始下限,最短脉冲,报警"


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


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = ac.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmpfile(tmp, "t.csv", HEADER + "\n" + "\n".join(rows) + "\n")
    data, err = ac.load_rows(p)
    assert err is None, err
    return data


def main() -> int:
    # ---- 1. 类型归一 -------------------------------------------------- #
    check("电压电流 → ae", ac.norm_kind("电压电流") == "ae")
    check("电压 → ae", ac.norm_kind("电压") == "ae")
    check("ae（英文）→ ae", ac.norm_kind("ae") == "ae")
    check("热电阻 → rtd", ac.norm_kind("热电阻") == "rtd")
    check("电阻 → rtd", ac.norm_kind("电阻") == "rtd")
    check("热电偶 → tc", ac.norm_kind("热电偶") == "tc")
    check("乱写 → None", ac.norm_kind("混合") is None)
    check("没填但型号是 AE08 → ae", ac.norm_kind("", "em0 AE08") == "ae")
    check("没填但型号是 AR02 → rtd", ac.norm_kind("", "em1 AR02") == "rtd")
    check("没填但型号是 AT04 → tc", ac.norm_kind("", "em2 AT04") == "tc")
    check("没填也没型号 → None", ac.norm_kind("", "em3") is None)

    # ---- 2. 量程归一 -------------------------------------------------- #
    check("±10V → 10", ac.norm_range("±10V") == "10")
    check("+/-2.5v → 2.5", ac.norm_range("+/-2.5v") == "2.5")
    check("±5V → 5", ac.norm_range("±5V") == "5")
    check("0-20mA → 0-20", ac.norm_range("0-20mA") == "0-20")
    check("0~20mA → 0-20", ac.norm_range("0~20mA") == "0-20")
    check("4-20mA 也归到 0-20（G5 再报）", ac.norm_range("4-20mA") == "0-20")
    check("±12V 认得出但不在清单里", ac.norm_range("±12V") == "?12")
    check("乱写 → None", ac.norm_range("随便") is None)
    check("空 → None", ac.norm_range("") is None)

    # ---- 3. RTD 类型 -------------------------------------------------- #
    check("电阻3线 → (电阻, 3)", ac.norm_rtd("电阻3线") == ("电阻", "3"))
    check("电阻，4 线制 → (电阻, 4)", ac.norm_rtd("电阻，4 线制") == ("电阻", "4"))
    check("热敏电阻2线 → (热敏电阻, 2)", ac.norm_rtd("热敏电阻2线") == ("热敏电阻", "2"))
    check("没有线制 → None", ac.norm_rtd("电阻") is None)
    check("空 → None", ac.norm_rtd("") is None)

    # ---- 4. 抑制 / 平滑 ----------------------------------------------- #
    check("50 → 50", ac.norm_rejection("50") == "50")
    check("50Hz → 50", ac.norm_rejection("50Hz") == "50")
    check("100 → ?100", ac.norm_rejection("100") == "?100")
    check("空 → None", ac.norm_rejection("") is None)
    check("强 → 强", ac.norm_smoothing("强") == "强")
    check("strong → 强", ac.norm_smoothing("strong") == "强")
    check("无 → 无", ac.norm_smoothing("无") == "无")
    check("乱写 → None", ac.norm_smoothing("超强") is None)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- 5. G0 ---------------------------------------------------- #
        f, _ = ac.check(load(tmp, "em0,abc,电压电流,±10V,,,50,中,,,"))
        check("G0 通道号认不出报 ERROR", "G0" in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,混合,±10V,,,50,中,,,"))
        check("G0 信号类型认不出报 ERROR", "G0" in codes(f))

        # ---- 6. G1 / G2 通道成组 -------------------------------------- #
        f, _ = ac.check(load(tmp,
                             "em0,0,电压电流,±10V,,,50,中,,,",
                             "em0,1,电压电流,0-20mA,,,50,中,,,"))
        r2 = [x for x in f if x["code"] == "G2"]
        check("G2 同组量程不一致报 ERROR", bool(r2))
        check("G2 标签写出通道组 0/1", r2 and "0/1" in r2[0]["subject"], str(r2))
        f, _ = ac.check(load(tmp,
                             "em0,0,电压电流,±10V,,,50,中,,,",
                             "em0,1,热电阻,,电阻3线,,50,中,,,"))
        check("G1 同组类型不一致报 ERROR", "G1" in codes(f))
        f, _ = ac.check(load(tmp,
                             "em0,0,电压电流,±10V,,,50,中,,,",
                             "em0,2,电压电流,0-20mA,,,50,中,,,"))
        check("G2 不同组量程不同不报（边界）", "G2" not in codes(f))
        f, _ = ac.check(load(tmp,
                             "em0,0,电压电流,±10V,,,50,中,,,",
                             "em0,1,电压电流,±10V,,,50,中,,,"))
        check("G2 同组量程一致不报", "G2" not in codes(f))

        # ---- 7. G3 / G4 类型与模块不符 -------------------------------- #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,电阻3线,,50,中,,,"))
        check("G3 AE 模块填了 RTD 类型报 ERROR", "G3" in codes(f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,±10V,,,50,中,,,"))
        check("G4 RTD 模块填了电压量程报 ERROR", "G4" in codes(f))

        # ---- 8. G5 电流只有 0-20mA ------------------------------------ #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,4-20mA,,,50,中,,,"))
        r5 = [x for x in f if x["code"] == "G5"]
        check("G5 量程写 4-20mA 报 WARN", bool(r5))
        check("G5 文案点出官方只有 0-20mA",
              r5 and "0-20mA" in r5[0]["msg"], str(r5))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,0-20mA,,,50,中,,,"))
        check("G5 写 0-20mA 不报", "G5" not in codes(f))

        # ---- 9. G6 电压量程不在清单 ---------------------------------- #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±12V,,,50,中,,,"))
        check("G6 ±12V 报 ERROR", "G6" in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,50,中,,,"))
        check("G6 ±10V 不报", "G6" not in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±2.5V,,,50,中,,,"))
        check("G6 ±2.5V 不报（边界）", "G6" not in codes(f))

        # ---- 10. G7 4~20mA 的 5530 起点 ------------------------------- #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,0-20mA,,,50,中,4-20mA,0,"))
        check("G7 4~20mA 却按 0 起点报 ERROR", "G7" in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,0-20mA,,,50,中,4-20mA,5530,"))
        check("G7 起点 5530 不报", "G7" not in codes(f))
        f, blind = ac.check(load(tmp, "em0,0,电压电流,0-20mA,,,50,中,4-20mA,,"))
        check("G7 没给起点时进盲区",
              any("G7 未判" in b for b in blind), str(blind))

        # ---- 11. G8 抑制频率 ------------------------------------------ #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,60,中,,,"))
        r8 = [x for x in f if x["code"] == "G8"]
        check("G8 抑制 60Hz 报 WARN", bool(r8))
        check("G8 标为推断（不是官方硬性规定）",
              r8 and r8[0]["basis"] == "inferred", str(r8))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,50,中,,,"))
        check("G8 抑制 50Hz 不报", "G8" not in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,100,中,,,"))
        check("G8 100Hz 不在清单报 WARN", "G8" in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,,中,,,"))
        check("G8 没填抑制不判", "G8" not in codes(f))

        # ---- 12. G9 平滑 + 短脉冲 ------------------------------------- #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,50,强,,,200"))
        check("G9 强平滑 + 200ms 脉冲报 WARN", "G9" in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,50,强,,,"))
        check("G9 没给脉冲不判", "G9" not in codes(f))
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,,50,弱,,,200"))
        check("G9 弱平滑不报", "G9" not in codes(f))

        # ---- 13. G10 / G11 RTD ---------------------------------------- #
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,电阻3线,摄氏度,50,中,,,"))
        check("G10 电阻型 + 温度标定报 WARN", "G10" in codes(f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,热敏电阻3线,摄氏度,50,中,,,"))
        check("G10 热敏电阻 + 温度标定不报", "G10" not in codes(f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,电阻2线,,50,中,,,"))
        r11 = [x for x in f if x["code"] == "G11"]
        check("G11 两线制报 INFO", r11 and r11[0]["severity"] == "INFO")
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,电阻3线,,50,中,,,"))
        check("G11 三线制不报", "G11" not in codes(f))

        # ---- 14. RTD 逐通道：不套成组规则（回归） --------------------- #
        f, _ = ac.check(load(tmp,
                             "em1,0,热电阻,,电阻3线,,50,中,,,",
                             "em1,1,热电阻,,电阻2线,,50,中,,,"))
        check("RTD 两条通道线制不同不报 G1/G2（逐通道）",
              "G1" not in codes(f) and "G2" not in codes(f), str(codes(f)))

        # ---- 15. 热电偶只报盲区 --------------------------------------- #
        f, blind = ac.check(load(tmp, "em2,0,热电偶,,K型,,50,中,,,"))
        check("热电偶模块进盲区不瞎判",
              any("热电偶" in b for b in blind), str(blind))
        check("热电偶模块不报任何 G 代码",
              not {c for c in codes(f) if c.startswith("G")}, str(codes(f)))

        # ---- 15b. G12 / G13 标定适用性（v5.38.0 补） -------------------- #
        f, _ = ac.check(load(tmp, "em0,0,电压电流,±10V,,摄氏度,50,中,,,,"))
        check("G12 AE 填了温度标定", "G12" in codes(f), str(codes(f)))
        check("G12 是 ERROR",
              any(x["code"] == "G12" and x["severity"] == "ERROR" for x in f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,热敏电阻3线,,50,中,,,,"))
        check("G13 热敏电阻没填标定", "G13" in codes(f), str(codes(f)))
        check("G13 是 WARN",
              any(x["code"] == "G13" and x["severity"] == "WARN" for x in f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,热敏电阻3线,摄氏度,50,中,,,,"))
        check("热敏电阻填了标定就不报 G13", "G13" not in codes(f))
        f, _ = ac.check(load(tmp, "em1,0,热电阻,,电阻3线,,50,中,,,,"))
        check("电阻型没填标定也不报 G13（电阻型本来就不能选）",
              "G13" not in codes(f))

        # ---- 15c. 报警项解析（v5.38.0） -------------------------------- #
        check("空 → None（没填）", ac.norm_alarm("") is None)
        check("「无」→ 空集合（明确禁用）", ac.norm_alarm("无") == (set(), ""))
        check("「禁用」→ 空集合", ac.norm_alarm("禁用") == (set(), ""))
        check("超上限 → {超上限}",
              ac.norm_alarm("超上限") == ({"超上限"}, ""))
        check("「超出上限」归到超上限",
              ac.norm_alarm("超出上限") == ({"超上限"}, ""))
        check("「上溢」归到超上限",
              ac.norm_alarm("上溢") == ({"超上限"}, ""))
        check("「断线」归到断路",
              ac.norm_alarm("断线") == ({"断路"}, ""))
        check("分号分隔多项",
              ac.norm_alarm("超上限;超下限") == ({"超上限", "超下限"}, ""))
        check("顿号分隔多项",
              ac.norm_alarm("超上限、超下限") == ({"超上限", "超下限"}, ""))
        check("斜杠分隔多项",
              ac.norm_alarm("断路/超上限") == ({"断路", "超上限"}, ""))
        check("认不出的项留在第二返回值",
              ac.norm_alarm("超压") == (set(), "超压"))
        check("部分认得也要报出认不出的那部分",
              ac.norm_alarm("超上限;超压") == ({"超上限"}, "超压"))

        # ---- 15d. H 系列（报警与断线诊断） ----------------------------- #
        def al(**kw):
            """一行带报警列的组态。kw 用 alarm= 传报警字符串。"""
            base = dict(module="em0", channel="0", kind="电压电流", rng="±10V",
                        rtd="", unit="", rej="50", smooth="中", sensor="",
                        low="", pulse="", alarm="")
            base.update(kw)
            return ",".join([base["module"], str(base["channel"]), base["kind"],
                             base["rng"], base["rtd"], base["unit"], base["rej"],
                             base["smooth"], base["sensor"], str(base["low"]),
                             str(base["pulse"]), base["alarm"]])

        f, _ = ac.check(load(tmp, al(alarm="超上限;超下限")))
        check("AE 填超上限/超下限合法，不报 H 代码",
              not {c for c in codes(f) if c.startswith("H")}, str(codes(f)))

        f, _ = ac.check(load(tmp, al(alarm="断路")))
        check("H1 AE 填了断路", "H1" in codes(f), str(codes(f)))
        check("H1 是 ERROR",
              any(x["code"] == "H1" and x["severity"] == "ERROR" for x in f))
        check("H1 文案点出「没有断路」",
              any("没有断路" in (x["msg"] + x.get("action", ""))
                  for x in f if x["code"] == "H1"))
        check("H1 不重复报成 H0（断路已单独归因）",
              not any(x["code"] == "H0" and "断路" in x["msg"] for x in f))

        f, _ = ac.check(load(tmp, al(module="em1", kind="热电阻", rng="",
                                     rtd="热敏电阻3线", unit="摄氏度",
                                     alarm="断路;超上限")))
        check("RTD 填断路是合法的，不报 H1", "H1" not in codes(f), str(codes(f)))
        check("RTD 填了断路就不报 H6", "H6" not in codes(f))

        f, _ = ac.check(load(tmp, al(module="em1", kind="热电阻", rng="",
                                     rtd="热敏电阻3线", unit="摄氏度",
                                     alarm="超上限")))
        check("H6 RTD 没开断路报警", "H6" in codes(f), str(codes(f)))
        check("H6 是 INFO",
              any(x["code"] == "H6" and x["severity"] == "INFO" for x in f))

        f, _ = ac.check(load(tmp, al(alarm="用户电源")))
        check("H2 用户电源写在通道节点", "H2" in codes(f), str(codes(f)))
        check("H2 是 ERROR",
              any(x["code"] == "H2" and x["severity"] == "ERROR" for x in f))
        check("H2 文案点出「模块参数」",
              any("模块参数" in x["msg"] + x.get("action", "") for x in f
                  if x["code"] == "H2"))

        f, _ = ac.check(load(tmp, al(alarm="无")))
        check("H3 报警全禁用", "H3" in codes(f), str(codes(f)))
        check("H3 是 WARN",
              any(x["code"] == "H3" and x["severity"] == "WARN" for x in f))

        f, _ = ac.check(load(tmp, al(smooth="强", alarm="超上限")))
        check("H4 强平滑 + 超限报警", "H4" in codes(f), str(codes(f)))
        check("H4 标 inferred",
              any(x["code"] == "H4" and x["basis"] == "inferred" for x in f))
        f, _ = ac.check(load(tmp, al(smooth="强", alarm="断路")))
        check("H4 只开了断路就不报（断路不受平滑影响）",
              "H4" not in codes(f))

        f, _ = ac.check(load(tmp, al(rng="0-20mA", sensor="4-20mA", low="5530",
                                     alarm="超上限")))
        check("H5 4~20mA 没开超下限", "H5" in codes(f), str(codes(f)))
        check("H5 标 inferred",
              any(x["code"] == "H5" and x["basis"] == "inferred" for x in f))
        f, _ = ac.check(load(tmp, al(rng="0-20mA", sensor="4-20mA", low="5530",
                                     alarm="超上限;超下限")))
        check("H5 开了超下限就不报", "H5" not in codes(f))

        f, _ = ac.check(load(tmp, al(alarm="超压")))
        check("H0 报警项认不出", "H0" in codes(f), str(codes(f)))
        f, _ = ac.check(load(tmp, al(alarm="超上限;超压")))
        check("H0 部分认不出也要报", "H0" in codes(f))

        f, blind = ac.check(load(tmp, al(alarm="")))
        check("报警单元格空着 → 进盲区",
              any("报警组态" in b for b in blind), str(blind))
        check("报警单元格空着不报 H3（不是「禁用」）", "H3" not in codes(f))

        # 表里根本没有报警列 → H7（INFO），不是盲区、也不影响退出码
        noalarm = tmpfile(tmp, "noalarm.csv",
                          "模块,通道,信号类型,量程,RTD类型,标定,抑制,平滑,"
                          "传感器制式,程序原始下限,最短脉冲\n"
                          "em0,0,电压电流,±10V,,,50,中,,,\n")
        data, err = ac.load_rows(noalarm)
        check("没有报警列时 alarm_col 为 False",
              err is None and data and data[0]["alarm_col"] is False,
              f"err={err}")
        f, blind = ac.check(data)
        check("没有报警列时报 H7", "H7" in codes(f), str(codes(f)))
        check("H7 是 INFO",
              any(x["code"] == "H7" and x["severity"] == "INFO" for x in f))
        check("没有报警列不进盲区", not any("报警" in b for b in blind), str(blind))

        # ---- 16. 退出码 ----------------------------------------------- #
        clean = tmpfile(tmp, "clean.csv",
                        "模块,通道,信号类型,量程,抑制,平滑\n"
                        "em0,0,电压电流,±10V,50,中\n"
                        "em0,1,电压电流,±10V,50,中\n")
        rc, _ = run(["check", str(clean)])
        check("干净组态退出码 0", rc == 0, str(rc))

        warn = tmpfile(tmp, "warn.csv",
                       "模块,通道,信号类型,量程,抑制,平滑\n"
                       "em0,0,电压电流,±10V,60,中\n")
        rc, _ = run(["check", str(warn)])
        check("有 WARN 退出码 1", rc == 1, str(rc))

        blind = tmpfile(tmp, "blind.csv",
                        "模块,通道,信号类型,量程,RTD类型,标定,抑制,平滑\n"
                        "em2,0,热电偶,,K型,,50,中\n")
        rc, out = run(["check", str(blind)])
        check("只有盲区时退出码 2", rc == 2, str(rc))
        check("盲区在输出里写明", "没查到" in out, out[:200])

        rc, _ = run(["check", str(tmp / "不存在.csv")])
        check("文件不存在退出码 3", rc == 3, str(rc))

        # ---- 17. demo ------------------------------------------------- #
        demo = tmpfile(Path(td), "demo.csv", ac.DEMO)
        data, err = ac.load_rows(demo)
        check("demo 能解析（25 个通道）", err is None and len(data) == 25,
              f"err={err} n={len(data)}")
        rc, out = run(["check", str(demo)])
        check("demo 跑出 G2（组内量程不一致）", "G2" in out, out[:300])
        check("demo 跑出 G8（抑制 60Hz）", "G8" in out, out[:300])
        check("demo 跑出 G9（强平滑 + 短脉冲）", "G9" in out, out[:300])
        check("demo 跑出 G10（电阻型 + 标定）", "G10" in out, out[:300])
        check("demo 跑出 G11（两线制）", "G11" in out, out[:300])
        check("demo 跑出 G12（AE 填了标定）", "G12" in out, out[:300])
        check("demo 跑出 G13（热敏电阻没填标定）", "G13" in out, out[:300])
        check("demo 跑出 G1（同组类型不一致）", "G1 " in out, out[:300])
        for h in ("H0", "H1", "H2", "H3", "H4", "H5", "H6"):
            check(f"demo 跑出 {h}", f"{h} " in out, out[:400])
        check("demo 覆盖 G0-G13 与 H0-H6 全部",
              all(f"G{i} " in out for i in range(14))
              and all(f"H{i} " in out for i in range(7)),
              [f"G{i}" for i in range(14) if f"G{i} " not in out]
              + [f"H{i}" for i in range(7) if f"H{i} " not in out])
        check("demo 里 RTD 行量程显示为 —（不是 ±—V）", "±—V" not in out, out[:600])

    # ---- 17b. map 子命令 ------------------------------------------------ #
    with tempfile.TemporaryDirectory() as td:
        rc, out = run(["map"])
        check("map 退 0", rc == 0)
        check("map 写「断路」只有 RTD 有", "只有 RTD 有" in out)
        check("map 写 AE 报警是三项", "三项" in out)
        check("map 写用户电源在模块参数节点", "模块参数" in out)
        check("map 写电阻型不能选标定", "不能" in out)
        check("map 写标定只有摄氏度/华氏", "摄氏度" in out and "华氏" in out)
        check("map 写 AQ 页面串了", "页面串了" in out)
        check("map 写 AT 页面不存在", "网页不存在" in out)

    # ---- 18. 文档与实现口径一致 ---------------------------------------- #
    doc_codes = set(re.findall(r"^\| (G\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(G\d+)"', SRC))
    check("文档里的 G 代码与实现完全一致",
          doc_codes == impl_codes,
          f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明两通道一组", "两个通道一组" in DOC)
    check("文档写明偶数通道决定奇数通道", "偶数编号通道" in DOC)
    check("文档写明电流只有 0-20mA", "0-20mA" in DOC and "没有 4-20mA" in DOC)
    check("文档写明电压三档量程", "±2.5" in DOC and "±10V" in DOC)
    check("文档写明 RTD 逐通道", "逐通道" in DOC)
    check("文档写明电阻型无法组态温度标定", "无法组态温度系数" in DOC)
    check("文档写明 RTD 有断路报警", "断路" in DOC)
    check("文档写明 100 m 屏蔽双绞线", "100 m" in DOC)
    doc_h = set(re.findall(r"^\| (H\d+) \|", DOC, re.M))
    impl_h = set(re.findall(r'add\("(H\d+)"', SRC))
    check("文档里的 H 代码与实现完全一致",
          doc_h == impl_h, f"doc={sorted(doc_h)} impl={sorted(impl_h)}")
    check("文档写明「断路」只有 RTD 有", "只有 RTD 有" in DOC)
    check("文档写明 AE 报警三项", "三项" in DOC)
    check("文档写明用户电源在模块参数节点", "模块参数" in DOC)
    check("文档写明 AQ 页面串了", "串了" in DOC or "页面串" in DOC)
    check("文档写明 AT 三个地址都不存在", "TC.html" in DOC)
    check("文档写明 H7 是整表级提示", "H7" in DOC and "没有「报警」列" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
