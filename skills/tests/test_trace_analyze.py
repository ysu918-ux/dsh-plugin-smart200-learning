#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_trace_analyze.py —— Trace CSV 离线分析的回归（纯离线，不联网、不开软件）。

**没有真实 Trace 导出文件可对**，所以这组测试不假装"格式已验证"，
而是钉两件事：

1. **能认出多种真实形态**：UTF-8-BOM / GBK / UTF-16、逗号/分号/制表符、
   绝对时间（含毫秒）与相对计数（ms/s/us）都要能读，且报告里写明它按哪种理解；
2. **该报的必须报，不该报的别乱报**：缺口、缺值、时间重复/倒退、整列空、
   数字量抖动，各自对应固定 code；正常数据不许凭空产生 error。

样例数据由 `demo_csv()` 现造（四类缺陷是故意埋的），所以断言可以写死数量。

用法：python tests/test_trace_analyze.py
退出码：0 全通过；1 有失败。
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


import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import trace_analyze as ta  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(rep: dict) -> list[str]:
    return [f["code"] for f in rep.get("findings", [])]


def write(tmp: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    p = tmp / name
    p.write_bytes(text.encode(encoding))
    return p


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- 1. 样例：四类缺陷都要抓到 --------------------------------- #
        demo = write(tmp, "demo.csv", ta.demo_csv(), "utf-8-sig")
        rep = ta.analyze(demo)
        cs = codes(rep)
        check("样例：200 行全部读入", rep["rows"] == 200, str(rep["rows"]))
        check("样例：认出时间列与相对单位",
              rep["time"]["column"] == "时间(ms)" and rep["time"]["kind"] == "numeric",
              str(rep["time"]))
        check("样例：中位间隔 1 ms",
              abs(rep["time"]["dt_median_s"] - 0.001) < 1e-9,
              str(rep["time"]["dt_median_s"]))
        check("样例：抓到采样缺口", "sampling_gap" in cs, str(cs))
        check("样例：缺口处 Δ≈41 ms",
              abs(rep["time"]["dt_max_s"] - 0.041) < 1e-9,
              str(rep["time"]["dt_max_s"]))
        check("样例：抓到时间戳重复", "time_duplicate" in cs, str(cs))
        check("样例：抓到缺值", "channel_partial_empty" in cs, str(cs))
        check("样例：抓到数字量抖动", "edge_chatter" in cs, str(cs))
        check("样例：启动通道翻转 2 次",
              next(c for c in rep["channels"] if c["name"] == "启动")["edges"] == 2,
              str([c.get("edges") for c in rep["channels"]]))
        check("样例：没有 error 级问题（缺陷都属注意级）",
              rep["counts"]["error"] == 0, str(rep["counts"]))
        check("样例：状态是 warn 不是 ok",
              rep["status"] == "warn", rep["status"])

        # ---- 2. 编码与分隔符 -------------------------------------------- #
        gbk_text = "时间,启动,温度\n0,0,25.0\n1,1,25.1\n2,1,25.2\n"
        gbk = write(tmp, "gbk.csv", gbk_text, "gbk")
        r2 = ta.analyze(gbk)
        check("GBK 编码能读且表头正确",
              r2["encoding"] == "gbk" and r2["header"][0] == "时间", str(r2["header"]))

        semi = write(tmp, "semi.csv", "Time;A;B\n0;0;1\n1;1;2\n2;0;3\n", "utf-8")
        r3 = ta.analyze(semi)
        check("分号分隔能自动识别",
              r3["delimiter"] == ";" and len(r3["channels"]) == 2, str(r3["delimiter"]))

        tab = write(tmp, "tab.csv", "Time\tA\n0\t1\n1\t2\n", "utf-8")
        check("制表符分隔能识别", ta.analyze(tab)["delimiter"] == "\t")

        u16 = write(tmp, "u16.csv", "时间,值\n0,1\n1,2\n", "utf-16")
        check("UTF-16 能读", ta.analyze(u16)["encoding"] == "utf-16")

        # ---- 3. 绝对时间 ------------------------------------------------ #
        dt = write(tmp, "dt.csv",
                   "时间,值\n2026-11-27 10:00:00.000,1\n"
                   "2026-11-27 10:00:00.001,2\n2026-11-27 10:00:00.002,3\n", "utf-8")
        r4 = ta.analyze(dt)
        check("绝对时间判为 datetime", r4["time"]["kind"] == "datetime",
              r4["time"]["kind"])
        check("绝对时间间隔算出 1 ms",
              abs(r4["time"]["dt_median_s"] - 0.001) < 1e-6,
              str(r4["time"]["dt_median_s"]))
        check("绝对时间不产生「单位是猜的」提示",
              "time_unit_assumed" not in codes(r4), str(codes(r4)))

        # ---- 4. 时间倒退 ------------------------------------------------ #
        back = write(tmp, "back.csv", "时间,值\n0,1\n1,2\n0.5,3\n1.5,4\n", "utf-8")
        r5 = ta.analyze(back)
        check("时间倒退报 error", "time_backwards" in codes(r5), str(codes(r5)))
        check("时间倒退计入 error 计数", r5["counts"]["error"] == 1, str(r5["counts"]))

        # ---- 5. 整列空 / 常量 / 非数字 ---------------------------------- #
        empty = write(tmp, "empty.csv", "时间,空列,常数列\n0,,5\n1,,5\n2,,5\n", "utf-8")
        r6 = ta.analyze(empty)
        check("整列空报 error", "channel_all_empty" in codes(r6), str(codes(r6)))
        check("常数列只提示不报错", "channel_constant" in codes(r6), str(codes(r6)))
        check("整列空时 status=failed（不是 ok）", r6["status"] in ("failed", "error"),
              r6["status"])

        boolish = write(tmp, "bool.csv",
                        "时间,启动\n0,FALSE\n1,TRUE\n2,TRUE\n", "utf-8")
        r7 = ta.analyze(boolish)
        check("TRUE/FALSE 能被识别为 1/0",
              next(c for c in r7["channels"])["kind"] == "binary",
              str([c.get("kind") for c in r7["channels"]]))
        check("布尔写法不算非数字告警",
              "channel_non_numeric" not in codes(r7), str(codes(r7)))

        # ---- 6. 参数：列指定 / 只看部分通道 / 缺口阈值 ------------------ #
        multi = write(tmp, "multi.csv",
                      "时间,A,B,C\n0,0,1,9\n1,1,2,9\n5,1,3,9\n", "utf-8")
        r8 = ta.analyze(multi, value_cols=["A"])
        check("--value-cols 只分析指定通道",
              [c["name"] for c in r8["channels"]] == ["A"],
              str([c["name"] for c in r8["channels"]]))
        r9 = ta.analyze(multi, gap_factor=1.1)
        check("gap-factor 收紧后缺口仍能报", "sampling_gap" in codes(r9), str(codes(r9)))
        r10 = ta.analyze(multi, gap_factor=100)
        check("gap-factor 放大后不再报缺口",
              "sampling_gap" not in codes(r10), str(codes(r10)))

        r11 = ta.analyze(multi, time_col="B")
        check("--time-col 可以按列名指定",
              r11["time"]["column"] == "B", str(r11["time"]["column"]))
        r12 = ta.analyze(multi, time_col="2")
        check("--time-col 列号按「第几列」数（2 → A）",
              r12["time"]["column"] == "A", str(r12["time"]["column"]))
        r12b = ta.analyze(multi, time_col="99")
        check("--time-col 列号越界时明确报错而不是瞎选",
              r12b["status"] == "failed" and "no_time_col" in codes(r12b),
              str(codes(r12b)))

        # ---- 7. 时间单位 ------------------------------------------------ #
        sec = write(tmp, "sec.csv", "时间,值\n0,1\n0.001,2\n0.002,3\n", "utf-8")
        r13 = ta.analyze(sec, unit="s")
        check("--time-unit s 时 0.001 被当成 1 ms",
              abs(r13["time"]["dt_median_s"] - 0.001) < 1e-9,
              str(r13["time"]["dt_median_s"]))

        # ---- 7b. 采样模式：MAIN 的缺口不能当丢数据 ---------------------- #
        irregular = write(tmp, "irregular.csv",
                          "时间,值\n0,1\n1,2\n3,3\n4,4\n9,5\n10,6\n", "utf-8")
        r14 = ta.analyze(irregular)
        check("间隔忽长忽短时判为 MAIN 模式",
              r14["time"]["mode"] == "main", str(r14["time"]["mode"]))
        check("MAIN 模式给出「间隔本来不固定」的说明",
              "sampling_mode_main" in codes(r14), str(codes(r14)))
        gap = next(f for f in r14["findings"] if f["code"] == "sampling_gap")
        check("MAIN 模式下缺口降级为 info（不硬说丢数据）",
              gap["level"] == "info", gap["level"])
        check("MAIN 模式下缺口文案点明要看诊断缓冲",
              "诊断缓冲" in gap["detail"], gap["detail"][:60])

        r15 = ta.analyze(demo, mode="main")
        g15 = next(f for f in r15["findings"] if f["code"] == "sampling_gap")
        check("--mode main 可强制把缺口降级", g15["level"] == "info", g15["level"])
        r16 = ta.analyze(demo, mode="fixed")
        g16 = next(f for f in r16["findings"] if f["code"] == "sampling_gap")
        check("--mode fixed 保持缺口为 warn", g16["level"] == "warn", g16["level"])
        check("固定周期且抖动为 0 时判为 fixed",
              ta.analyze(demo)["time"]["mode"] == "fixed",
              ta.analyze(demo)["time"]["mode"])

        # ---- 8. 渲染与 CLI ---------------------------------------------- #
        text = ta.render(rep)
        check("渲染标出依据（〔观测〕）", "〔观测〕" in text, text[:120])
        check("渲染给出错误/注意计数", "错误 0" in text, text[-80:])
        check("渲染里缺值不被当成 0（提示断线）", "缺值不能当 0" in text)
        check("渲染带采样模式与依据", "采样模式：" in text, text[:200])
        check("渲染末尾提醒核对数据类型（VD 当 DWORD 会得错数）",
              "核对数据类型" in text, text[-120:])

        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ta.main(["probe", str(demo)])
        check("CLI probe 退出码 0 且列出列名",
              rc == 0 and "时间(ms)" in buf.getvalue(), str(rc))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ta.main(["analyze", str(empty), "--json"])
        payload = json.loads(buf.getvalue())
        check("CLI analyze --json 可解析且退出码 1（有 error）",
              rc == 1 and payload["counts"]["error"] >= 1, str(rc))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ta.main(["analyze", str(demo), "--strict"])
        check("--strict 下 warn 也算失败（退出码 1）", rc == 1, str(rc))

        rc = ta.main(["analyze", str(tmp / "不存在.csv")])
        check("文件不存在退出码 2", rc == 2, str(rc))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ta.main(["demo", "--out", str(tmp / "样例.csv")])
        check("demo 能生成样例文件",
              rc == 0 and (tmp / "样例.csv").exists(), str(rc))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
