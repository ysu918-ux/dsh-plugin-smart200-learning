#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_acq_reconcile.py —— 采集侧对账回归（纯离线）。

钉六类事：

1. **4~20 mA 的零点在 5530，不在 0**。官方原话，也是"高端挺准、低端差一大截"
   这个经典形态的唯一解释。换算公式 `Ov=(Osh-Osl)*(Iv-Isl)/(Ish-Isl)+Osl` 不变，
   差别全在 `Isl`。
2. **温度模块读数是实际温度的 10 倍**。官方例子：AIW16 里 520 = 52.0 ℃。
   "触摸屏 52.3、数据日志 520"就是一处除了一处没除。
3. **偏差探针取量程交集**。取并集会在量程外算出负数，看着像程序错了；
   取交集才落在"4 mA 处本该是 0"这个能说明问题的点上。
4. **采样定理的三段判据**：周期 > 脉冲 → 一定漏；脉冲/2 ~ 脉冲 → 时漏时不漏；
   ≤ 脉冲/2 → 稳。漏采比例 = 1 − Tp/Ta。
5. **BOOL 没有量程**。位信号不该被要求填原始上下限——试跑 demo 时抓出来的假报错。
6. **不知道就不查**：没给周期/脉冲就进盲区，退出码 2 而不是 0。

跑法：python tests/test_acq_reconcile.py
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

import acq_reconcile as ac  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "acq-reconcile.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "acq_reconcile.py").read_text(encoding="utf-8")

HEADER = ("信号,路径,信号类型,数据类型,原始下限,原始上限,"
          "工程下限,工程上限,周期,最短脉冲,时间基准")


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
    with contextlib.redirect_stdout(buf):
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


def row(**kw) -> dict:
    base = {"line": 2, "signal": "s", "path": "hmi", "path_raw": "hmi",
            "mode": None, "mode_raw": "", "type": "REAL", "type_raw": "REAL",
            "raw_low": 0.0, "raw_high": 27648.0, "eng_low": 0.0, "eng_high": 100.0,
            "period": None, "pulse": None, "time_base": None}
    base.update(kw)
    return base


def main() -> int:
    # ---- 1. 归一 ------------------------------------------------------ #
    check("轨迹 → trace", ac.norm_path("轨迹") == "trace")
    check("Trace（大小写混写）→ trace", ac.norm_path("Trace") == "trace")
    check("触摸屏 → hmi", ac.norm_path("触摸屏") == "hmi")
    check("数据日志 → log", ac.norm_path("数据日志") == "log")
    check("报警 → alarm", ac.norm_path("报警") == "alarm")
    check("乱写返回 None", ac.norm_path("串口") is None)
    check("空返回 None", ac.norm_path("") is None)

    check("0~20ma → 0-20ma", ac.norm_mode("0~20ma") == "0-20ma")
    check("4-20ma → 4-20ma", ac.norm_mode("4-20ma") == "4-20ma")
    check("4~20 → 4-20ma", ac.norm_mode("4~20") == "4-20ma")
    check("热电阻 → rtd", ac.norm_mode("热电阻") == "rtd")
    check("热电偶 → tc", ac.norm_mode("热电偶") == "tc")
    check("乱写返回 None", ac.norm_mode("电压") is None)

    check("REAL 认", ac.norm_type("REAL") == "REAL")
    check("浮点 → REAL", ac.norm_type("浮点") == "REAL")
    check("整数 → INT", ac.norm_type("整数") == "INT")
    check("乱写返回 None", ac.norm_type("BCD") is None)

    check("PLC → cpu", ac.norm_base("PLC") == "cpu")
    check("上位机 → pc", ac.norm_base("上位机") == "pc")
    check("无 → none", ac.norm_base("无") == "none")
    check("乱写返回 None", ac.norm_base("本地") is None)

    check("_num 去掉千分位逗号", ac._num("27,648") == 27648.0)
    check("_num 空返回 None", ac._num("") is None)
    check("_num 非数字返回 None", ac._num("abc") is None)

    # ---- 2. 换算公式 -------------------------------------------------- #
    # 0~20 mA：0~27648 → 0~100
    r0 = row(mode="0-20ma")
    check("0~20mA 满量程 → 100", ac.to_eng(r0, 27648) == 100.0)
    check("0~20mA 中点 → 50", ac.to_eng(r0, 13824) == 50.0)
    check("0~20mA 零点 → 0", ac.to_eng(r0, 0) == 0.0)

    # 4~20 mA：5530~27648 → 0~100
    r4 = row(mode="4-20ma", raw_low=5530.0)
    check("4~20mA 4mA 处（5530）→ 0", ac.to_eng(r4, 5530) == 0.0)
    check("4~20mA 满量程 → 100", ac.to_eng(r4, 27648) == 100.0)
    check("4~20mA 中点 → 50",
          abs(ac.to_eng(r4, (5530 + 27648) / 2) - 50.0) < 1e-9)

    # 温度模块：原始 0~1000（10 倍）→ 工程 0~100
    rtd = row(mode="rtd", raw_low=0.0, raw_high=1000.0, eng_low=0.0, eng_high=100.0)
    check("温度模块 520 → 52.0（官方例子）", ac.to_eng(rtd, 520) == 52.0)
    check("温度模块 1000 → 100.0", ac.to_eng(rtd, 1000) == 100.0)

    check("量程为 0 时返回 None", ac.to_eng(row(raw_low=5.0, raw_high=5.0), 5) is None)
    check("量程缺失时返回 None", ac.to_eng(row(raw_low=None), 5) is None)

    # ---- 3. 偏差探针取交集 -------------------------------------------- #
    a = row(path="hmi", mode="4-20ma", raw_low=0.0)          # 错：0 起点
    b = row(path="log", mode="4-20ma", raw_low=5530.0)       # 对：5530 起点
    d = ac.deviation(a, b)
    check("偏差探针落在 5530（交集端点）", d and d["raw"] == 5530.0, str(d))
    # 5530 是 4/20×27648 = 5529.6 的取整值，所以按 0 起点算出来是 20.0014% 而不是整整 20%
    check("5530 处按 0 起点算出约满量程的 20%",
          d and abs(d["a"] - 20.0) < 0.01, str(d))
    check("5530 处按 5530 起点算出 0", d and d["b"] == 0.0, str(d))
    check("偏差 ≈ 20 个百分点", d and abs(d["diff"] - 20.0) < 0.01, str(d))
    check("同量程两条路径偏差为 0",
          ac.deviation(row(), row(path="log"))["diff"] == 0.0)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- 4. R0 ---------------------------------------------------- #
        f, _ = ac.check(load(tmp, "t,串口,,,,,,,,,"))
        check("R0 路径认不出报 ERROR", "R0" in codes(f))
        f, _ = ac.check(load(tmp, "t,触摸屏,电压,,,,,,,,"))
        check("R0 信号类型认不出报 ERROR", "R0" in codes(f))

        # ---- 5. R1 量程不一致 + 偏差数字 ------------------------------ #
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,4-20ma,REAL,0,27648,0,1.6,,,",
                             "P,数据日志,4-20ma,REAL,5530,27648,0,1.6,,,"))
        r1 = [x for x in f if x["code"] == "R1"]
        check("R1 量程不一致报 ERROR", bool(r1))
        check("R1 把偏差算出来并写进消息", r1 and "5530" in r1[0]["msg"], str(r1))
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,4-20ma,REAL,5530,27648,0,1.6,,,",
                             "P,数据日志,4-20ma,REAL,5530,27648,0,1.6,,,"))
        check("R1 量程一致时不报", "R1" not in codes(f))

        # ---- 6. R2 类型宽度 ------------------------------------------- #
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,,,",
                             "P,数据日志,,WORD,0,27648,0,100,,,"))
        check("R2 REAL vs WORD 报 ERROR", "R2" in codes(f))
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,,,",
                             "P,数据日志,,REAL,0,27648,0,100,,,"))
        check("R2 同类型不报", "R2" not in codes(f))

        # ---- 7. R3 周期差 10 倍（边界） -------------------------------- #
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,1000,,",
                             "P,数据日志,,REAL,0,27648,0,100,10000,,"))
        check("R3 周期正好差 10 倍要报", "R3" in codes(f))
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,1000,,",
                             "P,数据日志,,REAL,0,27648,0,100,9000,,"))
        check("R3 差 9 倍不报（边界）", "R3" not in codes(f))

        # ---- 8. R4 / R5 采样定理三段 ---------------------------------- #
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,0,100,1000,200,"))
        r4 = [x for x in f if x["code"] == "R4"]
        check("R4 周期 > 脉冲要报", bool(r4))
        check("R4 漏采比例算对（1000/200 → 80%）",
              r4 and "80%" in r4[0]["msg"], str(r4))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,0,100,150,200,"))
        check("R5 周期落在 脉冲/2~脉冲 之间要报", "R5" in codes(f))
        check("R5 同时不报 R4", "R4" not in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,0,100,100,200,"))
        check("周期 = 脉冲/2 时 R4/R5 都不报（边界）",
              "R4" not in codes(f) and "R5" not in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,0,100,50,200,"))
        check("周期远小于脉冲时不报", "R4" not in codes(f) and "R5" not in codes(f))

        # ---- 9. R6 事件 vs 轮询 --------------------------------------- #
        f, _ = ac.check(load(tmp,
                             "Q,触摸屏,,BOOL,,,0,1,1000,200,",
                             "Q,报警,,BOOL,,,0,1,,200,"))
        check("R6 报警有、画面没要报", "R6" in codes(f))
        f, _ = ac.check(load(tmp,
                             "Q,触摸屏,,BOOL,,,0,1,100,200,",
                             "Q,报警,,BOOL,,,0,1,,200,"))
        check("R6 脉冲长于轮询周期时不报", "R6" not in codes(f))

        # ---- 10. R7 时间基准 ------------------------------------------ #
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,,,pc",
                             "P,数据日志,,REAL,0,27648,0,100,,,cpu"))
        check("R7 时间基准不同要报", "R7" in codes(f))
        f, _ = ac.check(load(tmp,
                             "P,触摸屏,,REAL,0,27648,0,100,,,cpu",
                             "P,数据日志,,REAL,0,27648,0,100,,,cpu"))
        check("R7 基准相同不报", "R7" not in codes(f))

        # ---- 11. R8 单路径 -------------------------------------------- #
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,0,100,,,"))
        r8 = [x for x in f if x["code"] == "R8"]
        check("R8 只有一条路径只报 INFO", r8 and r8[0]["severity"] == "INFO")
        check("R8 不进退出码 1（不算问题）",
              all(x["severity"] == "INFO" for x in f), str(codes(f)))

        # ---- 12. R9 4~20mA 用 0 起点 ---------------------------------- #
        f, _ = ac.check(load(tmp, "P,触摸屏,4-20ma,REAL,0,27648,0,1.6,,,"))
        check("R9 4~20mA 原始下限写 0 要报", "R9" in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,4-20ma,REAL,5530,27648,0,1.6,,,"))
        check("R9 原始下限 5530 不报", "R9" not in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,0-20ma,REAL,0,27648,0,1.6,,,"))
        check("R9 0~20mA 用 0 起点不报（本来就该是 0）", "R9" not in codes(f))

        # ---- 13. R10 温度模块 10 倍 ----------------------------------- #
        f, _ = ac.check(load(tmp, "T,触摸屏,rtd,REAL,0,1000,0,100,,,"))
        check("R10 温度模块原始跨度 = 10×工程跨度不报", "R10" not in codes(f))
        f, _ = ac.check(load(tmp, "T,触摸屏,rtd,REAL,0,100,0,100,,,"))
        r10 = [x for x in f if x["code"] == "R10"]
        check("R10 原始跨度没按 10 倍要报", bool(r10))
        check("R10 把该填的原始量程算出来",
              r10 and "0~1000" in r10[0]["action"], str(r10))
        f, _ = ac.check(load(tmp, "T,触摸屏,tc,REAL,0,1000,0,100,,,"))
        check("R10 热电偶同样按 10 倍判", "R10" not in codes(f))

        # ---- 14. R11 量程缺失 / 填反（BOOL 豁免） --------------------- #
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,,,0,100,,,"))
        check("R11 原始量程没填报 ERROR", "R11" in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,5,5,0,100,,,"))
        check("R11 原始上下限相等报 ERROR", "R11" in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,100,0,0,100,,,"))
        check("R11 原始上下限填反报 ERROR", "R11" in codes(f))
        f, _ = ac.check(load(tmp, "P,触摸屏,,REAL,0,27648,,,,"))
        check("R11 工程量程没填报 ERROR", "R11" in codes(f))
        f, _ = ac.check(load(tmp, "Q,触摸屏,,BOOL,,,0,1,,,"))
        check("R11 BOOL 不要求填原始量程（回归：曾是假报错）",
              "R11" not in codes(f))

        # ---- 15. 最短脉冲是信号级属性 --------------------------------- #
        data = load(tmp,
                    "P,触摸屏,,REAL,0,27648,0,100,1000,200,",
                    "P,数据日志,,REAL,0,27648,0,100,5000,,")
        check("同一信号只在一行填脉冲，另一行也补上",
              all(r["pulse"] == 200.0 for r in data),
              str([r["pulse"] for r in data]))

        # ---- 16. 退出码 ----------------------------------------------- #
        clean = tmpfile(tmp, "clean.csv",
                        "信号,路径,信号类型,数据类型,原始下限,原始上限,"
                        "工程下限,工程上限,周期,最短脉冲\n"
                        "P,触摸屏,4-20ma,REAL,5530,27648,0,1.6,100,200\n"
                        "P,数据日志,4-20ma,REAL,5530,27648,0,1.6,100,200\n")
        rc, _ = run(["check", str(clean)])
        check("干净配置退出码 0", rc == 0, str(rc))

        warn = tmpfile(tmp, "warn.csv",
                       "信号,路径,信号类型,数据类型,原始下限,原始上限,"
                       "工程下限,工程上限,周期,最短脉冲\n"
                       "P,触摸屏,4-20ma,REAL,0,27648,0,1.6,100,200\n")
        rc, _ = run(["check", str(warn)])
        check("有 WARN 退出码 1", rc == 1, str(rc))

        blind = tmpfile(tmp, "blind.csv",
                        "信号,路径,信号类型,数据类型,原始下限,原始上限,"
                        "工程下限,工程上限,周期\n"
                        "P,触摸屏,0-20ma,REAL,0,27648,0,100,\n"
                        "P,数据日志,0-20ma,REAL,0,27648,0,100,\n")
        rc, out = run(["check", str(blind)])
        check("没查出问题但有盲区时退出码 2", rc == 2, str(rc))
        check("盲区在输出里写明", "没查到" in out, out[:200])

        rc, _ = run(["check", str(tmp / "不存在.csv")])
        check("文件不存在退出码 3", rc == 3, str(rc))

        # ---- 17. demo 能解析 ------------------------------------------ #
        p = tmpfile(Path(td), "demo.csv", ac.DEMO)
        data, err = ac.load_rows(p)
        check("demo 能正常解析（3 个信号 / 7 条路径）",
              err is None and len(data) == 7, f"err={err} n={len(data)}")
        rc, out = run(["check", str(p)])
        check("demo 跑出 R1/R3/R4/R6/R7/R9",
              all(c in out for c in ("R1", "R3", "R4", "R6", "R7", "R9")), out[:400])

    # ---- 18. scale 子命令 --------------------------------------------- #
    rc, out = run(["scale", "--mode", "4-20ma", "--eng", "0,1.6", "--raw", "5530"])
    check("scale 4~20mA 在 5530 处按 0 起点给出 0.320023",
          "0.320023" in out, out)
    check("scale 4~20mA 在 5530 处按正解给出 0", "→ 0" in out, out)
    check("scale 说明为什么低端差得最多", "高端挺准、低端差一大截" in out, out)
    rc, out = run(["scale", "--mode", "rtd", "--eng", "0,100", "--raw", "520"])
    check("scale 温度模块 520 → 52（官方例子）", "→ 52" in out, out)
    check("scale 说明原始上限该按 10 倍填", "0~1000" in out or "1000" in out, out)
    rc, out = run(["scale", "--mode", "0-20ma", "--eng", "0,100", "--raw", "13824"])
    check("scale 0~20mA 无零点偏移提示", "没有零点偏移" in out, out)
    rc, _ = run(["scale", "--mode", "电压", "--raw", "1"])
    check("scale 类型认不出退出码 3", rc == 3, str(rc))
    rc, _ = run(["scale", "--mode", "4-20ma", "--eng", "0", "--raw", "1"])
    check("scale --eng 格式错退出码 3", rc == 3, str(rc))
    rc, _ = run(["scale", "--mode", "4-20ma", "--eng", "5,5", "--raw", "1"])
    check("scale --eng 上下限相等退出码 3", rc == 3, str(rc))

    # ---- 19. 文档与实现口径一致 ---------------------------------------- #
    doc_codes = set(re.findall(r"^\| (R\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(R\d+)"', SRC))
    check("文档里的 R 代码与实现完全一致",
          doc_codes == impl_codes,
          f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明 4~20mA 是 5530 起点", "5530" in DOC)
    check("文档写明 0~20mA 是 0~27648", "27648" in DOC)
    check("文档写明温度模块是 10 倍", "10 倍" in DOC)
    check("文档写明换算公式", "Osh-Osl" in DOC or "Osh−Osl" in DOC)
    check("文档写明采样定理三段判据", "奈奎斯特" in DOC)
    check("文档写明「高端准低端差」是零点偏移的指纹", "高端准" in DOC or "高端挺准" in DOC)
    check("文档写明时间没对时比数值没意义", "伪问题" in DOC or "先对时" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
