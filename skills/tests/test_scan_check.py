#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_scan_check.py —— 扫描周期与看门狗预算回归（纯离线）。

钉七类事：

1. **官方硬数据**：SMW22/24/26 = 上次/最小/最大扫描时间、看门狗 500 ms。
2. **三条超时原因**：程序过长、死循环、**定时中断执行时间大于定时间隔**。
3. **合计只算主程序侧**：中断不进「主程序合计」，它单独与定时间隔比。
4. **FOR 循环是一个扫描周期内跑完的**：所以「次数 × 单次」直接加进合计。
5. **抖动必须按峰值算**：SMW26 到 80% 就要提示，不能只看平均值。
6. **看门狗不等于 500 只报 INFO**（官方没给可设置范围，不判合法性）。
7. **干净表退 0**：永远成立的边界说明不算盲区（第五次钉这条）。

跑法：python tests/test_scan_check.py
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

import scan_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "scan-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "scan_check.py").read_text(encoding="utf-8")

COLS = ["位置", "类型", "耗时", "次数", "定时间隔", "看门狗",
        "上次扫描", "最小扫描", "最大扫描"]
HEADER = ",".join(COLS)
KEY = {"name": "位置", "kind": "类型", "ms": "耗时", "count": "次数",
       "period": "定时间隔", "watchdog": "看门狗", "last": "上次扫描",
       "min": "最小扫描", "max": "最大扫描"}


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
    data, err = sc.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = sc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="scantest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_num 120", sc.parse_num("120") == 120.0)
    check("parse_num 120ms", sc.parse_num("120ms") == 120.0)
    check("parse_num 120 毫秒", sc.parse_num("120 毫秒") == 120.0)
    check("parse_num 0.02", sc.parse_num("0.02") == 0.02)
    check("parse_num 负数", sc.parse_num("-5") == -5.0)
    check("parse_num 空", sc.parse_num("") is None)
    check("parse_num 字母", sc.parse_num("abc") is None)

    check("parse_kind main", sc.parse_kind("main") == sc.KIND_MAIN)
    check("parse_kind 主程序", sc.parse_kind("主程序") == sc.KIND_MAIN)
    check("parse_kind int", sc.parse_kind("int") == sc.KIND_INT)
    check("parse_kind 中断", sc.parse_kind("中断") == sc.KIND_INT)
    check("parse_kind 定时中断", sc.parse_kind("定时中断") == sc.KIND_INT)
    check("parse_kind loop", sc.parse_kind("loop") == sc.KIND_LOOP)
    check("parse_kind 循环", sc.parse_kind("循环") == sc.KIND_LOOP)
    check("parse_kind comm", sc.parse_kind("comm") == sc.KIND_COMM)
    check("parse_kind 通信", sc.parse_kind("通信") == sc.KIND_COMM)
    check("parse_kind other", sc.parse_kind("other") == sc.KIND_OTHER)
    check("parse_kind 认不出", sc.parse_kind("不知道") is None)

    check("_field 认「耗时」", sc._field("耗时") == "ms")
    check("_field 认「看门狗」", sc._field("看门狗") == "watchdog")
    check("_field 认 SMW22", sc._field("SMW22") == "last")
    check("_field 认「定时间隔」", sc._field("定时间隔") == "period")
    check("_field 认不出", sc._field("备注") is None)

    # ---- 2. 官方常量 -------------------------------------------------- #
    print("\n== 2. 官方常量 ==")
    check("看门狗默认 500", sc.WATCHDOG_DEFAULT == 500)
    check("SMW22 是上次扫描", sc.SCAN_SM["last"] == "SMW22")
    check("SMW24 是最小扫描", sc.SCAN_SM["min"] == "SMW24")
    check("SMW26 是最大扫描", sc.SCAN_SM["max"] == "SMW26")
    check("NEAR_PCT = 80", sc.NEAR_PCT == 80)
    check("INT_BUSY_PCT = 50", sc.INT_BUSY_PCT == 50)
    check("CHECK_CODES 正好 11 条", len(sc.CHECK_CODES) == 11)

    # ---- 3. 汇总口径 -------------------------------------------------- #
    print("\n== 3. 汇总口径 ==")
    rows = load(tmp, line(name="A", kind="main", ms=18),
                line(name="B", kind="loop", ms=0.03, count=4000),
                line(name="C", kind="comm", ms=6),
                line(name="D", kind="int", ms=95, period=100))
    check("没给看门狗时按 500", sc.watchdog_of(rows) == (500.0, False))
    check("loop 的耗时是 次数×单次", sc.item_ms(rows[1]) == 0.03 * 4000)
    check("main_total 只算主程序侧", abs(sc.main_total(rows) - (18 + 120 + 6)) < 1e-9,
          str(sc.main_total(rows)))
    check("main_total 不含中断", sc.main_total(rows) < 200)
    check("int_rows 只取中断", [r["name"] for r in sc.int_rows(rows)] == ["D"])
    rows2 = load(tmp, line(name="A", kind="main", ms=1, watchdog=600))
    check("用户给的看门狗优先", sc.watchdog_of(rows2) == (600.0, True))
    check("pct 120/500 = 24%", abs(sc.pct(120, 500) - 24.0) < 1e-9)
    check("pct 除零安全", sc.pct(10, 0) == 0.0)
    check("fmt_ms 小于 1 秒用 ms", sc.fmt_ms(18) == "18 ms")
    check("fmt_ms 大于等于 1 秒用 s", "s" in sc.fmt_ms(1500) and "ms" not in sc.fmt_ms(1500))

    # ---- 4. W0 认不出 -------------------------------------------------- #
    print("\n== 4. W0 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="不知道", ms=10)))
    check("类型认不出报 W0", "W0" in codes(f))
    check("W0 文案点名类型", "不知道" in msgs(f, "W0"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms="很久")))
    check("耗时认不出报 W0", "W0" in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10)))
    check("都认得出不报 W0", "W0" not in codes(f))

    # ---- 5. W1 主程序合计超看门狗 -------------------------------------- #
    print("\n== 5. W1 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=600, watchdog=500)))
    check("600 > 500 报 W1", "W1" in codes(f))
    check("W1 文案说必然停机", "必然" in msgs(f, "W1"))
    check("W1 文案引官方第 1 条", "程序过长" in msgs(f, "W1"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=480, watchdog=500)))
    check("480 < 500 不报 W1", "W1" not in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="loop", ms=0.05, count=12000,
                                   watchdog=500)))
    check("循环累加到 600 也报 W1", "W1" in codes(f))

    # ---- 6. W2 / W3 实测扫描 ------------------------------------------- #
    print("\n== 6. W2 / W3 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   max=700)))
    check("SMW26 超看门狗报 W2", "W2" in codes(f))
    check("W2 文案说「曾经撞过」", "峰值" in msgs(f, "W2") or "历史" in msgs(f, "W2"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   max=400)))
    check("SMW26 没超不报 W2", "W2" not in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   last=620)))
    check("SMW22 超看门狗报 W3", "W3" in codes(f))
    check("W3 文案说「不是偶发」", "偶发" in msgs(f, "W3"))

    # ---- 7. W4 余量不足 ------------------------------------------------ #
    print("\n== 7. W4 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=420, watchdog=500)))
    check("合计 84% 报 W4", "W4" in codes(f))
    check("W4 标了 inferred", "inferred" in msgs(f, "W4"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=300, watchdog=500)))
    check("合计 60% 不报 W4", "W4" not in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   max=480)))
    check("SMW26 到 96% 也报 W4", "W4" in codes(f))
    check("W4 针对 SMW26 时文案提峰值", "峰值" in msgs(f, "W4"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   max=700)))
    check("SMW26 超了走 W2 不再报 W4", "W4" not in codes(f))

    # ---- 8. W5 / W6 定时中断 ------------------------------------------- #
    print("\n== 8. W5 / W6 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=150, period=100)))
    check("中断 150 ≥ 间隔 100 报 W5", "W5" in codes(f))
    check("W5 文案引官方第 3 条", "第三条原因" in msgs(f, "W5") or "定时间隔" in msgs(f, "W5"))
    check("W5 文案说事件会排队", "排队" in msgs(f, "W5"))
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=100, period=100)))
    check("中断 = 间隔也报 W5（不小于）", "W5" in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=95, period=100)))
    check("中断 95% 不报 W5 但报 W6", "W5" not in codes(f) and "W6" in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=4, period=20)))
    check("中断 20% 不报 W6", "W6" not in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=10, period=20)))
    check("中断 50% 报 W6（含等号）", "W6" in codes(f))

    # ---- 9. W7 抖动 ---------------------------------------------------- #
    print("\n== 9. W7 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   min=12, max=400)))
    check("抖动 388 > 250 报 W7", "W7" in codes(f))
    check("W7 文案提条件分支", "分支" in msgs(f, "W7"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   min=12, max=100)))
    check("抖动 88 < 250 不报 W7", "W7" not in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=500,
                                   max=400)))
    check("只给 SMW26 没给 SMW24 不报 W7", "W7" not in codes(f))
    check("只给 max 时进盲区", any("SMW24" in b for b in _))

    # ---- 10. W8 看门狗不是 500 ----------------------------------------- #
    print("\n== 10. W8 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=600)))
    check("看门狗 600 报 W8", "W8" in codes(f))
    check("W8 是 INFO", any(x["severity"] == "INFO" for x in f if x["code"] == "W8"))
    check("W8 文案说官方没给范围", "没有给可设置范围" in msgs(f, "W8"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10)))
    check("没给看门狗不报 W8", "W8" not in codes(f))

    # ---- 11. W9 估算与实测对不上 --------------------------------------- #
    print("\n== 11. W9 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=20, watchdog=500,
                                   last=200)))
    check("实测 200 估算 20 报 W9", "W9" in codes(f))
    check("W9 文案列漏项", "通信轮询" in msgs(f, "W9"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=190, watchdog=500,
                                   last=200)))
    check("估算接近实测不报 W9", "W9" not in codes(f))

    # ---- 12. W10 数值可疑 ---------------------------------------------- #
    print("\n== 12. W10 ==")
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=-5)))
    check("负耗时报 W10", "W10" in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=90000)))
    check("90000 ms 报 W10", "W10" in codes(f))
    check("W10 文案提单位", "单位" in msgs(f, "W10"))
    f, _ = sc.check(load(tmp, line(name="A", kind="main", ms=10, watchdog=0)))
    check("看门狗填 0 报 W10", "W10" in codes(f))
    f, _ = sc.check(load(tmp, line(name="A", kind="int", ms=5, period=0)))
    check("定时间隔填 0 报 W10", "W10" in codes(f))
    check("W10 文案提 SMB34/SMB35", "SMB34" in msgs(f, "W10"))

    # ---- 13. 退出码 ---------------------------------------------------- #
    print("\n== 13. 退出码 ==")
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + "\n".join([
        line(name="主程序", kind="main", ms=18, watchdog=500, last=30, min=12, max=40),
        line(name="通信", kind="comm", ms=6),
        line(name="20ms 中断", kind="int", ms=4, period=20),
    ]) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表不出现盲区段", "没查到（盲区）" not in out)
    check("干净表仍打印边界说明", "边界（永远存在" in out)

    p2 = tmp / "bad.csv"
    p2.write_text(HEADER + "\n" + line(name="A", kind="main", ms=600) + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p2)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    p3 = tmp / "blind.csv"
    p3.write_text(HEADER + "\n" + line(name="A", kind="main", ms=10) + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p3)])
    check("没给 SMW 值退 2（有盲区）", rc == 2, f"rc={rc}")
    check("盲区里说明要读 SMW22/24/26", "SMW22" in out)

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")
    p4 = tmp / "nokind.csv"
    p4.write_text("位置,耗时\nA,10\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p4)])
    check("缺类型列退 3", rc == 3, f"rc={rc}")
    p5 = tmp / "empty.csv"
    p5.write_text(HEADER + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p5)])
    check("只有表头退 3", rc == 3, f"rc={rc}")

    # ---- 14. --json ---------------------------------------------------- #
    print("\n== 14. --json ==")
    rc, out = run(["check", str(p), "--json"])
    try:
        data = json.loads(out)
        ok = True
    except json.JSONDecodeError:
        data, ok = {}, False
    check("--json 能解析", ok)
    check("--json 有 rows/findings/blind",
          {"rows", "findings", "blind"} <= set(data))
    check("--json 的 rows 保留 kind", "kind" in data.get("rows", [{}])[0])

    # ---- 15. 渲染 ------------------------------------------------------ #
    print("\n== 15. 渲染 ==")
    rc, out = run(["check", str(p2)])
    check("表头有位置/类型/耗时", "位置" in out and "类型" in out and "耗时" in out)
    check("有预算段", "预算：" in out)
    check("预算段列主程序合计", "主程序侧合计" in out)
    check("预算段列余量", "余量" in out)
    check("问题行带代码与严重度", "W1" in out and "ERROR" in out)

    # ---- 16. map ------------------------------------------------------- #
    print("\n== 16. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 SMW22/24/26", all(k in out for k in ("SMW22", "SMW24", "SMW26")))
    check("map 写看门狗 500 ms", "500 ms" in out)
    check("map 写三条超时原因", "程序过长" in out and "死循环" in out
          and "定时间隔" in out)
    check("map 写红灯常亮", "红灯常亮" in out)
    check("map 写两种查看方法", "PLC 信息" in out)
    check("map 有 11 条规则", all(c in out for c in sc.CHECK_CODES))
    check("map 提醒「调大看门狗不解决」", "看门狗调大不解决问题" in out)
    check("map 提醒「不是中断太多」", "不是「中断太多」" in out)
    check("map 提醒「FOR 不分周期」", "分几个周期做完" in out)

    # ---- 17. budget ---------------------------------------------------- #
    print("\n== 17. budget ==")
    rc, out = run(["budget", "--main", "120", "--loop", "5000", "--loop-time", "0.02"])
    check("budget 退 0", rc == 0)
    check("budget 算出 220 ms", "220 ms" in out)
    check("budget 给余量 280 ms", "280 ms" in out)
    check("budget 给可加循环次数", "14000" in out)

    rc, out = run(["budget", "--main", "120", "--loop", "20000", "--loop-time", "0.02"])
    check("budget 超限时说超了多少", "超了" in out and "20 ms" in out)
    check("budget 超限时引官方第 1 条", "程序过长" in out)
    check("budget 超限时给出可用的循环上限", "19000" in out)

    rc, out = run(["budget", "--main", "100", "--int-ms", "150", "--int-period", "100"])
    check("budget 中断 ≥ 间隔时点出来", "≥ 100%" in out)
    rc, out = run(["budget", "--main", "100", "--int-ms", "40", "--int-period", "100"])
    check("budget 中断 40% 正常", "40%" in out)

    rc, _ = run(["budget"])
    check("budget 没参数退 3", rc == 3, f"rc={rc}")

    # ---- 18. demo ------------------------------------------------------ #
    print("\n== 18. demo ==")
    rc, out = run(["demo"])
    check("demo 是 CSV 且含表头", out.startswith("位置,"))
    check("demo 有 loop 行", ",loop," in out)
    check("demo 有 int 行", ",int," in out)
    p6 = tmp / "demo.csv"
    p6.write_text(out, encoding="utf-8-sig")
    rc, out2 = run(["check", str(p6)])
    check("demo 能被 check 吃下且退 1", rc == 1, f"rc={rc}")
    for c in ("W4", "W6", "W7"):
        check(f"demo 覆盖 {c}", c in out2)

    # ---- 19. 文档与源码一致 -------------------------------------------- #
    print("\n== 19. 文档与源码一致 ==")
    all_codes = set(sc.CHECK_CODES)
    doc_codes = set(re.findall(r"\| (W\d+) \|", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("每个代码都被跑到过", all_codes <= SEEN, f"没跑到的={all_codes - SEEN}")

    check("文档写 SMW22/24/26", all(k in DOC for k in ("SMW22", "SMW24", "SMW26")))
    check("文档写看门狗 500 ms", "**500 ms**" in DOC)
    check("文档写三条超时原因", "程序过长" in DOC and "死循环" in DOC)
    check("文档写中断执行时间大于间隔", "定时中断的执行时间大于所设定的定时间隔" in DOC)
    check("文档写红灯常亮", "SF/DIAG 红灯常亮" in DOC)
    check("文档写 FOR 在一个扫描周期内跑完", "一个扫描周期内跑完" in DOC)
    check("文档写两个阈值是 inferred", "标 `inferred`" in DOC)
    check("文档写看门狗范围未给", "可设置范围官方这一页没给" in DOC)
    check("文档有来源分级表", "| 结论 | 来源 | 分级 |" in DOC)

    check("源码 docstring 列了 W0-W10", all(f"W{i}" in SRC for i in range(11)))
    check("源码 docstring 写明退出码约定", "退出码：0 查了且干净" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          all("没给 SMW22" not in b for b in sc.BOUNDARY))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
