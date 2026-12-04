#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_resp_check.py —— 数字量响应时间预算的回归（纯离线）。

钉十二类事：

1. **三段不是一段**：滤波 + 扫描 + 输出延时，外部器件官方明确不算。
2. **三张延时表逐格**：CPU 1.0/3.0 与 50/200、扩展 50/200、信号板 2.0/10、继电器 10 ms。
3. **只有 Q0.0~Q0.3 是快点**：Q0.4 就是 200 μs，差 50 倍。
4. **继电器没有微秒档**：要求 10 ms 以内就报 RSP4。
5. **卡在哪一段**：一行只报第一处堵点，优先级是 硬件 → 滤波 → 扫描 → 总账 → 余量。
6. **抑制电路分两类**：继电器没有内部保护（ERROR），晶体管内部已有（WARN）。
7. **单位能混着写**：6.4 / 6.4ms / 200us 都认。
8. **干净表退 0**：永远成立的边界说明不算盲区。
9. **缺扫描周期退 2**（不是通过）。
10. **map 里的数跟官方三张表一致**，且不给抑制电路元件参数。
11. **calc 三段分开列**。
12. **不碰别的工具的活**：滤波档位、看门狗、端子接线都不在这。

跑法：python tests/test_resp_check.py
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

import resp_check as rc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "response-time.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "resp_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="respchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["信号", "输入滤波", "输出类型", "输出点", "要求ms", "负载", "抑制"]
ORDER = ["sig", "filter", "otype", "point", "need", "load", "inhibit"]


def q(v: str) -> str:
    if '"' in v or "," in v:
        return '"' + v.replace('"', '""') + '"'
    return v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(q(m[k]) for k in ORDER)


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = rc.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("RSP"):
                got.add(tag)
    SEEN.update(got)
    return got


RESP_CODES = ("RSP1", "RSP2", "RSP3", "RSP4", "RSP5", "RSP8")


def resp_codes(out: str) -> list[str]:
    return [c for c in codes(out) if c in RESP_CODES]


# ================================================================ 1. 常量
print("== 1. 三张表的官方数字 ==")
check("CPU 快点 OFF→ON 是 1.0 μs", rc.CPU_FAST_ON == 1.0, str(rc.CPU_FAST_ON))
check("CPU 快点 ON→OFF 是 3.0 μs", rc.CPU_FAST_OFF == 3.0, str(rc.CPU_FAST_OFF))
check("CPU 其他点 OFF→ON 是 50 μs", rc.CPU_SLOW_ON == 50.0, str(rc.CPU_SLOW_ON))
check("CPU 其他点 ON→OFF 是 200 μs", rc.CPU_SLOW_OFF == 200.0, str(rc.CPU_SLOW_OFF))
check("扩展模块 OFF→ON 是 50 μs", rc.EXT_ON == 50.0, str(rc.EXT_ON))
check("扩展模块 ON→OFF 是 200 μs", rc.EXT_OFF == 200.0, str(rc.EXT_OFF))
check("信号板 OFF→ON 是 2.0 μs", rc.SB_ON == 2.0, str(rc.SB_ON))
check("信号板 ON→OFF 是 10 μs", rc.SB_OFF == 10.0, str(rc.SB_OFF))
check("继电器是 10 ms", rc.RELAY_MS == 10.0, str(rc.RELAY_MS))
check("默认滤波是 6.4 ms", rc.DEFAULT_FILTER_MS == 6.4, str(rc.DEFAULT_FILTER_MS))
check("快点只有四个", rc.FAST_POINTS == ("Q0.0", "Q0.1", "Q0.2", "Q0.3"),
      str(rc.FAST_POINTS))
check("AQ 稳定时间四个数", len(rc.AQ_STABLE) == 4, str(len(rc.AQ_STABLE)))
check("AQ 电压阻性 300 μs", rc.AQ_STABLE[("电压", "R")] == 300.0)
check("AQ 电压 1μF 750 μs", rc.AQ_STABLE[("电压", "1μF")] == 750.0)
check("AQ 电流 1mH 600 μs", rc.AQ_STABLE[("电流", "1mH")] == 600.0)
check("AQ 电流 10mH 2000 μs", rc.AQ_STABLE[("电流", "10mH")] == 2000.0)

# ================================================================ 2. 延时取值
print("\n== 2. 输出延时怎么取 ==")
check("Q0.0 走快点 3.0 μs", rc.out_delay_us("cpu_t", "Q0.0") == 3.0)
check("Q0.3 走快点 3.0 μs", rc.out_delay_us("cpu_t", "Q0.3") == 3.0)
check("Q0.4 走慢档 200 μs", rc.out_delay_us("cpu_t", "Q0.4") == 200.0)
check("Q1.0 也走慢档（不外推 Qa.0~Qa.3）",
      rc.out_delay_us("cpu_t", "Q1.0") == 200.0)
check("没给输出点时按慢档算", rc.out_delay_us("cpu_t", "") == 200.0)
check("扩展模块就算 Q0.0 也是 200 μs",
      rc.out_delay_us("ext_t", "Q0.0") == 200.0)
check("信号板是 10 μs", rc.out_delay_us("sb_t", "Q0.0") == 10.0)
check("CPU 继电器返回 None", rc.out_delay_us("cpu_r", "Q0.0") is None)
check("扩展继电器返回 None", rc.out_delay_us("ext_r", "Q0.0") is None)
check("Q0.2 的 OFF→ON 是 1.0 μs", rc.out_on_us("cpu_t", "Q0.2") == 1.0)
check("Q0.5 的 OFF→ON 是 50 μs", rc.out_on_us("cpu_t", "Q0.5") == 50.0)
check("扩展模块 OFF→ON 是 50 μs", rc.out_on_us("ext_t", "Q0.0") == 50.0)
check("信号板 OFF→ON 是 2.0 μs", rc.out_on_us("sb_t", "Q0.0") == 2.0)

# ================================================================ 3. 总账
print("\n== 3. 三段相加 ==")
t = rc.total_ms(6.4, 10, "cpu_t", "Q0.0")
check("6.4 + 10 + 0.003 = 16.403 ms", abs(t - 16.403) < 1e-6, str(t))
t = rc.total_ms(6.4, 10, "cpu_r", "Q0.5")
check("继电器 6.4 + 10 + 10 = 26.4 ms", abs(t - 26.4) < 1e-6, str(t))
t = rc.total_ms(0.2, 10, "sb_t", "Q0.7")
check("信号板 0.2 + 10 + 0.01 = 10.21 ms", abs(t - 10.21) < 1e-6, str(t))
t = rc.total_ms(6.4, 10, "ext_t", "Q0.0")
check("扩展模块 6.4 + 10 + 0.2 = 16.6 ms", abs(t - 16.6) < 1e-6, str(t))
t = rc.total_ms(0, 0, "cpu_t", "Q0.0")
check("滤波与扫描都是 0 时只剩 3 μs", abs(t - 0.003) < 1e-9, str(t))

# ================================================================ 4. 单位解析
print("\n== 4. 单位能混着写 ==")
check("6.4 → 6.4 ms", rc.parse_ms("6.4") == 6.4)
check("6.4ms → 6.4 ms", rc.parse_ms("6.4ms") == 6.4)
check("200us → 0.2 ms", rc.parse_ms("200us") == 0.2)
check("200 μs → 0.2 ms", rc.parse_ms("200 μs") == 0.2)
check("1ms → 1.0", rc.parse_ms("1ms") == 1.0)
check("带空格也认", rc.parse_ms(" 12.8 ms ") == 12.8)
check("乱写认不出", rc.parse_ms("很慢") is None)
check("空串认不出", rc.parse_ms("") is None)

check("晶体管 → cpu_t", rc.parse_otype("晶体管") == "cpu_t")
check("继电器 → cpu_r", rc.parse_otype("继电器") == "cpu_r")
check("扩展晶体管 → ext_t", rc.parse_otype("扩展晶体管") == "ext_t")
check("扩展继电器 → ext_r", rc.parse_otype("扩展继电器") == "ext_r")
check("信号板 → sb_t", rc.parse_otype("信号板") == "sb_t")
check("DT04 → sb_t", rc.parse_otype("DT04") == "sb_t")
check("模拟量认不出（本工具不判）", rc.parse_otype("模拟量") is None)

check("感性 → inductive", rc.parse_load("感性") == "inductive")
check("阻性 → resistive", rc.parse_load("阻性") == "resistive")
check("负载留空返回 None", rc.parse_load("") is None)
check("抑制「有」→ True", rc.parse_inhibit("有") is True)
check("抑制「无」→ False", rc.parse_inhibit("无") is False)
check("抑制留空 → None", rc.parse_inhibit("") is None)
check("Q0.0 认得", rc.parse_point("Q0.0") == "Q0.0")
check("q0.0 大写后认得", rc.parse_point("q0.0") == "Q0.0")
check("X0.0 认不出", rc.parse_point("X0.0") is None)

# ================================================================ 5. RSP4 继电器
print("\n== 5. 继电器没有微秒档 ==")
code, o = run(table(row(sig="阀", filter="6.4", otype="继电器",
                        point="Q0.5", need="5")), "--scan", "10")
check("继电器要求 5 ms 报 RSP4", "RSP4" in codes(o), o[-200:])
check("RSP4 文案点出 10 ms", "10 ms" in o)
check("RSP4 文案建议换晶体管", "晶体管" in o)
check("问题行带上输出点", "（Q0.5）" in o, o[-200:])
check("RSP4 退 1", code == 1, f"rc={code}")

code, o = run(table(row(sig="阀", filter="6.4", otype="继电器",
                        point="Q0.5", need="10")), "--scan", "10")
check("要求正好 10 ms 也报 RSP4（最长就是这个数）", "RSP4" in codes(o))
code, o = run(table(row(sig="阀", filter="6.4", otype="继电器",
                        point="Q0.5", need="11")), "--scan", "10")
check("要求 11 ms 不报 RSP4", "RSP4" not in codes(o))
code, o = run(table(row(sig="阀", filter="6.4", otype="扩展继电器",
                        point="Q1.0", need="8")), "--scan", "10")
check("扩展继电器同样报 RSP4", "RSP4" in codes(o))

# ================================================================ 6. RSP5 快点
print("\n== 6. 只有 Q0.0~Q0.3 是快点 ==")
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.4", need="0.1")), "--scan", "10")
check("Q0.4 要求 0.1 ms 报 RSP5", "RSP5" in codes(o), o[-200:])
check("RSP5 文案点出 200 μs", "200 μs" in o)
check("RSP5 文案点出 Q0.0 到 Q0.3", "Q0.0 到 Q0.3" in o)
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.0", need="0.1")), "--scan", "10")
check("Q0.0 要求 0.1 ms 不报 RSP5", "RSP5" not in codes(o))
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.4", need="0.3")), "--scan", "10")
check("Q0.4 要求 0.3 ms 不报 RSP5（200 μs 够）", "RSP5" not in codes(o))
code, o = run(table(row(sig="a", filter="0.01", otype="扩展晶体管",
                        point="Q1.0", need="0.1")), "--scan", "0.1")
check("扩展模块要求 0.1 ms 报 RSP5", "RSP5" in codes(o))
code, o = run(table(row(sig="a", filter="0.01", otype="信号板",
                        point="Q0.7", need="0.005")), "--scan", "0.1")
check("信号板要求 5 μs 报 RSP5（ON→OFF 要 10 μs）", "RSP5" in codes(o))

# ================================================================ 7. RSP1 滤波
print("\n== 7. 滤波自己就超了 ==")
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="2")), "--scan", "10")
check("滤波 6.4 而要求 2 ms 报 RSP1", "RSP1" in codes(o), o[-200:])
check("RSP1 文案说脉冲比滤波短就抓不到", "抓不到" in o)
check("RSP1 文案提到缺省 6.4 ms", "6.4" in o)
code, o = run(table(row(sig="a", otype="晶体管", point="Q0.0", need="2")),
              "--scan", "10")
check("滤波留空按缺省 6.4 算，仍报 RSP1", "RSP1" in codes(o))
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.0", need="0.5")), "--scan", "10")
check("滤波 0.2 要求 0.5 不报 RSP1", "RSP1" not in codes(o))

# ================================================================ 8. RSP2 扫描
print("\n== 8. 扫描自己就超了 ==")
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.0", need="5")), "--scan", "10")
check("扫描 10 而要求 5 ms 报 RSP2", "RSP2" in codes(o), o[-200:])
check("RSP2 文案点出扫描周期", "扫描周期" in o)
check("RSP2 文案建议立即输出或中断", "中断" in o)
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.0", need="5")), "--scan", "2")
check("扫描 2 ms 时要求 5 ms 不报 RSP2", "RSP2" not in codes(o))

# ================================================================ 9. RSP3 总账
print("\n== 9. 三段加起来超了 ==")
code, o = run(table(row(sig="a", filter="3", otype="晶体管",
                        point="Q0.0", need="6")), "--scan", "4")
check("3 + 4 + 0.003 > 6 报 RSP3", "RSP3" in codes(o), o[-260:])
check("RSP3 文案报出三段各自的数", "滤波 3.00 ms" in o and "扫描 4.00 ms" in o)
check("RSP3 文案提到输出那一段", "输出" in o)
code, o = run(table(row(sig="a", filter="1", otype="晶体管",
                        point="Q0.0", need="50")), "--scan", "4")
check("1 + 4 + 0.003 < 50 不报 RSP3", "RSP3" not in codes(o))

# ================================================================ 10. RSP8 余量
print("\n== 10. 余量不到一个扫描周期 ==")
code, o = run(table(row(sig="a", filter="1", otype="晶体管",
                        point="Q0.1", need="15")), "--scan", "10")
check("总响应 11 ms 对要求 15 ms、扫描 10 ms 报 RSP8", "RSP8" in codes(o),
      o[-260:])
check("RSP8 是 WARN", any(x["code"] == "RSP8" and x["severity"] == "WARN"
                          for x in rc.check([{
                              "line": 2, "sig": "a", "filter_raw": "1",
                              "filter": 1.0, "otype_raw": "晶体管",
                              "otype": "cpu_t", "point_raw": "Q0.1",
                              "point": "Q0.1", "need_raw": "15",
                              "need": 15.0, "load_raw": "", "load": None,
                              "inhibit_raw": "", "inhibit": None}], 10.0)[0]))
code, o = run(table(row(sig="a", filter="1", otype="晶体管",
                        point="Q0.1", need="30")), "--scan", "10")
check("要求 30 ms 时余量够，不报 RSP8", "RSP8" not in codes(o))
code, o = run(table(row(sig="a", filter="1", otype="晶体管",
                        point="Q0.1", need="25")), "--scan", "10")
check("要求 25 ms（2 到 3 个扫描周期之间）不报 RSP8", "RSP8" not in codes(o))

# ================================================================ 11. 一处堵点
print("\n== 11. 一行只报第一处堵点 ==")
# 滤波、扫描、总账三条都会超，但硬件墙先卡住
code, o = run(table(row(sig="a", filter="6.4", otype="继电器",
                        point="Q0.5", need="5")), "--scan", "10")
got = resp_codes(o)
check("继电器那行只报 RSP4 一条响应码", got == ["RSP4"], str(got))
# 滤波与总账都会超，滤波优先
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="2")), "--scan", "10")
check("滤波优先于总账（只报 RSP1）", resp_codes(o) == ["RSP1"], str(resp_codes(o)))
# 扫描与总账都会超，扫描优先
code, o = run(table(row(sig="a", filter="0.2", otype="晶体管",
                        point="Q0.0", need="5")), "--scan", "10")
check("扫描优先于总账（只报 RSP2）", resp_codes(o) == ["RSP2"], str(resp_codes(o)))
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="0.05")), "--scan", "10")
check("要求 50 μs 而 Q0.0 是 3 μs、滤波 6.4 ms → 只报 RSP1",
      resp_codes(o) == ["RSP1"], str(resp_codes(o)))

# ================================================================ 12. 抑制电路
print("\n== 12. 抑制电路分两类 ==")
code, o = run(table(row(sig="a", filter="6.4", otype="继电器",
                        point="Q0.5", need="100", load="感性", inhibit="无")),
              "--scan", "10")
check("继电器 + 感性 + 无抑制 报 RSP6", "RSP6" in codes(o), o[-200:])
check("RSP6 文案引用「未提供内部保护」", "未提供" in o)
check("RSP6 文案说要跨接在负载两端", "负载两端" in o)
code, o = run(table(row(sig="a", filter="6.4", otype="继电器",
                        point="Q0.5", need="100", load="感性", inhibit="有")),
              "--scan", "10")
check("配了抑制就不报 RSP6", "RSP6" not in codes(o))
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="100", load="感性", inhibit="无")),
              "--scan", "10")
check("晶体管 + 感性 + 无抑制 报 RSP7", "RSP7" in codes(o))
check("RSP7 是 WARN 不是 ERROR", any(
    x["code"] == "RSP7" and x["severity"] == "WARN"
    for x in rc.check([{
        "line": 2, "sig": "a", "filter_raw": "6.4", "filter": 6.4,
        "otype_raw": "晶体管", "otype": "cpu_t", "point_raw": "Q0.0",
        "point": "Q0.0", "need_raw": "100", "need": 100.0,
        "load_raw": "感性", "load": "inductive",
        "inhibit_raw": "无", "inhibit": False}], 10.0)[0]))
check("RSP7 文案说内部已含抑制电路", "内部回路" in o)
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="100", load="阻性", inhibit="无")),
              "--scan", "10")
check("阻性负载不报 RSP6 / RSP7", not ({"RSP6", "RSP7"} & codes(o)))
code, o = run(table(row(sig="a", filter="6.4", otype="继电器",
                        point="Q0.5", need="100", load="感性")), "--scan", "10")
check("抑制留空按没配算，仍报 RSP6", "RSP6" in codes(o))
check("抑制留空的文案说明按没配算", "按没配算" in o)

# ================================================================ 13. RSP0
print("\n== 13. 行认不出 ==")
code, o = run(table(row(sig="a", otype="模拟量", point="AQW0", need="1")),
              "--scan", "10")
check("模拟量类型报 RSP0", "RSP0" in codes(o), o[-200:])
check("RSP0 文案说模拟量不在本工具判", "模拟量" in o)
code, o = run(table(row(sig="a", otype="晶体管", point="X0.0", need="10")),
              "--scan", "10")
check("输出点 X0.0 报 RSP0", "RSP0" in codes(o))
code, o = run(table(row(sig="a", otype="晶体管", point="Q0.0",
                        filter="很慢", need="10")), "--scan", "10")
check("滤波乱写报 RSP0", "RSP0" in codes(o))
check("滤波乱写的文案给出可用写法", "200us" in o)
code, o = run(table(row(sig="a", otype="晶体管", point="Q0.0",
                        need="很快")), "--scan", "10")
check("要求乱写报 RSP0", "RSP0" in codes(o))
code, o = run(table(row(sig="a", otype="乱七八糟", point="Q0.0", need="10")),
              "--scan", "10")
check("类型乱写报 RSP0", "RSP0" in codes(o))
check("类型乱写的文案列出五种", "扩展继电器" in o)

# ================================================================ 14. 干净表
print("\n== 14. 干净表退 0 ==")
CLEAN = table(
    row(sig="启动", filter="6.4", otype="晶体管", point="Q0.0",
        need="50", load="阻性"),
    row(sig="阀门", filter="6.4", otype="继电器", point="Q0.5",
        need="100", load="感性", inhibit="有"),
    row(sig="计数", filter="0.2", otype="信号板", point="Q0.7",
        need="50", load="阻性"),
)
code, o = run(CLEAN, "--scan", "10")
check("干净表退 0", code == 0, f"rc={code} {o[-300:]}")
check("干净表没查出问题", "没查出问题" in o)
check("干净表没有盲区", "条（不是通过）" not in o)
check("表头显示扫描周期", "10.00 ms" in o)
check("一览里有合计列", "16.40 ms" in o)

# ================================================================ 15. 盲区
print("\n== 15. 缺扫描周期退 2 ==")
code, o = run(CLEAN)
check("不给 --scan 退 2", code == 2, f"rc={code}")
check("盲区里说没给扫描周期", "没给扫描周期" in o)
check("盲区里说总响应算不出来", "算不出来" in o)
check("退 2 时写着「不是通过」", "不是通过" in o)
code, o = run(table(row(sig="a", filter="6.4", otype="晶体管",
                        point="Q0.0", need="50")), "--scan", "10")
check("负载留空落一条盲区", code == 2, f"rc={code}")
check("盲区里说有几行没给负载", "没给负载类型" in o)
code, o = run(CLEAN, "--scan", "10")
check("负载都给齐时不落盲区", code == 0, f"rc={code}")

# ================================================================ 16. 输入错
print("\n== 16. 输入错退 3 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    code = rc.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", code == 3, f"rc={code}")
check("文件不存在有提示", "找不到文件" in buf.getvalue())

p = TMP / "bad.csv"
p.write_text("a,b\n1,2\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    code = rc.main(["check", str(p)])
check("表头没有输出类型列退 3", code == 3, f"rc={code}")
check("表头缺列时提示要「输出类型」", "输出类型" in buf.getvalue())

p = TMP / "onlyheader.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    code = rc.main(["check", str(p)])
check("只有表头退 3", code == 3, f"rc={code}")
check("只有表头有提示", "没有数据行" in buf.getvalue())

p = TMP / "dir"
p.mkdir(exist_ok=True)
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    code = rc.main(["check", str(p)])
check("给目录退 3", code == 3, f"rc={code}")

# ================================================================ 17. 编码与 JSON
print("\n== 17. 编码与 JSON ==")
code, o = run(CLEAN, "--scan", "10", enc="gbk")
check("GBK 表能读", code == 0, f"rc={code}")
code, o = run(table(row(sig="中文信号", filter="6.4", otype="晶体管",
                        point="Q0.0", need="50")), "--scan", "10")
check("GBK 表里的中文信号名出来了", "中文信号" in o)

buf = io.StringIO()
p = TMP / "j.csv"
p.write_text(CLEAN, encoding="utf-8")
with contextlib.redirect_stdout(buf):
    code = rc.main(["check", str(p), "--scan", "10", "--json"])
check("--json 退 0", code == 0, f"rc={code}")
d = json.loads(buf.getvalue())
check("JSON 里有 rows", len(d["rows"]) == 3, str(len(d.get("rows", []))))
check("JSON 里有 findings", d["findings"] == [])
check("JSON 里有 codes 九项", len(d["codes"]) == 9, str(len(d["codes"])))
check("JSON 里有 boundary", len(d["boundary"]) >= 10, str(len(d["boundary"])))
check("JSON 里 scan_ms 是 10", d["scan_ms"] == 10.0, str(d["scan_ms"]))

# ================================================================ 18. map
print("\n== 18. map 总账 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = rc.main(["map"])
M = buf.getvalue()
check("map 退 0", code == 0, f"rc={code}")
check("map 有 1 μs", "1 μs" in M)
check("map 有 3 μs", "3 μs" in M)
check("map 有 50 μs", "50 μs" in M)
check("map 有 200 μs", "200 μs" in M)
check("map 有 2 μs", "2 μs" in M)
check("map 有 10 μs", "10 μs" in M)
check("map 有继电器 10 ms", "最长 10 ms" in M)
check("map 有缺省 6.4 ms", "6.4 ms" in M)
check("map 有三段 A/B/C", "A 输入硬件延时" in M and "C 输出硬件延时" in M)
check("map 说外部器件不算", "不在这三段里" in M)
check("map 有四种快速对策", M.count("  · ") >= 8, str(M.count("  · ")))
check("map 有脉冲捕捉", "脉冲捕捉" in M)
check("map 有「未提供内部保护」", "未提供内部保护" in M)
check("map 有「必须自行验证」", "必须自行验证" in M)
check("map 有 AQ 稳定时间 300", "300 μs" in M)
check("map 有 AQ 稳定时间 2000", "2000 μs" in M)
check("map 不给抑制电路元件参数", "不给数值" in M)
check("map 有官方那句 500 μs 的判断", "500 μs" in M)
check("map 说先看瓶颈在哪一段", "先看瓶颈" in M)
check("map 里没有 markdown 粗体", "**" not in M)
check("快速对策表四条", len(rc.FAST_METHODS) == 4, str(len(rc.FAST_METHODS)))
check("抑制规则五条", len(rc.INHIBIT_RULES) == 5, str(len(rc.INHIBIT_RULES)))

# ================================================================ 19. calc
print("\n== 19. calc 单点 ==")


def calc(*args: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc.main(["calc", *args])
    return buf.getvalue()


o = calc("--filter", "6.4", "--scan", "10", "--out", "晶体管", "--point", "Q0.4")
check("calc 列出三段", "A 输入硬件延时" in o and "B CPU 内部处理" in o
      and "C 输出硬件延时" in o)
check("calc 合计 16.60 ms", "16.60 ms" in o)
check("calc 对 Q0.4 给出快点提示", "Q0.0 到 Q0.3" in o)
o = calc("--filter", "6.4", "--scan", "10", "--out", "晶体管", "--point", "Q0.0")
check("calc 对 Q0.0 不再提示快点", "Q0.0 到 Q0.3" not in o)
o = calc("--out", "继电器", "--point", "Q0.5", "--scan", "10")
check("calc 继电器只说一个数", "官方只给这一个数" in o)
check("calc 继电器合计 26.40 ms", "26.40 ms" in o)
o = calc("--out", "信号板", "--point", "Q0.7", "--scan", "10", "--filter", "200us")
check("calc 认 200us 的滤波", "200 μs" in o)
o = calc("--out", "乱七八糟")
check("calc 类型认不出有提示", "认不出输出类型" in o)
o = calc("--out", "晶体管", "--point", "Q0.0")
check("calc 没给扫描周期时按 0 计", "按 0 计" in o)
check("calc 有四种对策", "脉冲捕捉" in o)

# ================================================================ 20. demo
print("\n== 20. 内置样本 ==")
code, o = run(rc.DEMO, "--scan", "10")
check("demo 退 1", code == 1, f"rc={code}")
check("demo 覆盖九个码", codes(o) >= set(rc.CHECK_CODES),
      str(set(rc.CHECK_CODES) - codes(o)))
check("demo 表头是七列", rc.DEMO.splitlines()[0] == ",".join(COLS),
      rc.DEMO.splitlines()[0])
check("demo 十行", len(rc.DEMO.strip().splitlines()) == 11,
      str(len(rc.DEMO.strip().splitlines())))

# ================================================================ 21. 不重叠
print("\n== 21. 与其他工具不重叠 ==")
_BODY = SRC.split("def check(")[1].split("def render(")[0]
for tok in ("脉冲捕捉点数", "看门狗", "滤波档", "0.2~12.8", "NPN", "漏型", "端子"):
    check(f"检查逻辑里不出现「{tok}」", tok not in _BODY)
check("BOUNDARY 里不出现「盲区」二字",
      all("盲区" not in b for b in rc.BOUNDARY))
check("BOUNDARY 至少 10 条", len(rc.BOUNDARY) >= 10, str(len(rc.BOUNDARY)))
check("BOUNDARY 说滤波档位归 dio_cfg_check",
      any("dio_cfg_check" in b for b in rc.BOUNDARY))
check("BOUNDARY 说扫描周期归 scan_check",
      any("scan_check" in b for b in rc.BOUNDARY))
check("BOUNDARY 说只按 Q0.0~Q0.3 认快点",
      any("Q0.0 到 Q0.3" in b for b in rc.BOUNDARY))
check("BOUNDARY 说模拟量不判",
      any("模拟量" in b for b in rc.BOUNDARY))

# ================================================================ 22. 文档
print("\n== 22. 文档与代码对得上 ==")
for c in rc.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 9 条码", DOC.count("| RSP") >= 9, str(DOC.count("| RSP")))
check("文档有 6.4 ms", "6.4 ms" in DOC)
check("文档有 1.0 μs", "1.0 μs" in DOC)
check("文档有 3.0 μs", "3.0 μs" in DOC)
check("文档有 200 μs", "200 μs" in DOC)
check("文档有最长 10 ms", "最长 10 ms" in DOC)
check("文档有信号板 2.0/10", "2.0 μs" in DOC and "10 μs" in DOC)
check("文档说外部器件不算", "外部器件" in DOC)
check("文档说继电器没有内部保护", "未提供内部保护" in DOC)
check("文档说必须自行验证", "必须进行验证" in DOC)
check("文档说 Qa 不往外推", "不往 Q1.0" in DOC)
check("文档说一行只报一处堵点", "一行只报" in DOC)

# ================================================================ 23. 覆盖率
print("\n== 23. 覆盖率 ==")
check("九个检查码", len(rc.CHECK_CODES) == 9, str(len(rc.CHECK_CODES)))
check("检查码从 RSP0 起", rc.CHECK_CODES[0] == "RSP0")
check("检查码到 RSP8 止", rc.CHECK_CODES[-1] == "RSP8")
check("两个 WARN",
      [c for c in rc.CHECK_CODES if rc.SEVERITY[c] == "WARN"] == ["RSP7", "RSP8"],
      str([c for c in rc.CHECK_CODES if rc.SEVERITY[c] != "ERROR"]))
check("每个码都有标题", all(c in rc.CODE_TITLE for c in rc.CHECK_CODES))
missing = [c for c in rc.CHECK_CODES if c not in SEEN]
check("每个 RSP 代码都被至少一个用例触发过", not missing, f"缺 {missing}")

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
