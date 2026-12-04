#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_scan_stat_check.py — G2 多任务扫描时间统计核对的回归。

钉十类事：

1. **地址表与 `references/system-symbols.md` 逐条对得上**（不只是「写着对」）：
   测试直接解析那张表的 `| SMW450 | OB2_Last_Scan | WORD | ...` 行，
   反过来校验脚本里的 `TASKS`——符号名、类型、单位、属于哪个任务，
   四处都要一致。地址抄错一个字，这里就红。
2. **12 个检查码逐条可达**（U0~U11），且 DEMO 表能把它们全触发。
3. **四条硬约束**（最小≤上次≤最大、最小≤平均≤最大）在边界上正确：
   相等不报，差 1 就报。
4. **U5 的 80% 阈值是边界包含**：正好 80% 报，79% 不报；改阈值后行为跟着变（变异测试）。
5. **U8 两个方向都抓**，且边界是 `>=1000`（毫秒档）/ `<100`（微秒档）。
6. **U9 的 25% 容差**：3 ms vs 3400 us 不报（截断取整），3 ms vs 25000 us 报。
7. **U11 的位宽上限**：WORD 65535 放行、65536 报错；MAIN 微秒档是 DWORD，大数放行。
8. **同一任务填多行时每一行都判**——这是修过的一个真 bug：早先按任务名去重，
   第二行被静默吞掉，现在钉死。
9. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。
10. **参考页与源码一致**：地址、12 码、inferred 标记、与 `scan_check.py` 的分工。

跑法：python tests/test_g2_scan_stat_check.py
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

import g2_scan_stat_check as g2  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-scan-stat.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_scan_stat_check.py").read_text(encoding="utf-8")
SYMS = (ROOT / "references" / "system-symbols.md").read_text(encoding="utf-8")

HEADER = "任务,上次,最小,最大,平均,超出次数,运行周期,存在"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def entry(task: str, last: str = "", mn: str = "", mx: str = "",
          avg: str = "", exceed: str = "", cycle: str = "",
          exist: str = "", line: int = 1) -> dict:
    return g2.build_entry(line, task, last, mn, mx, avg, exceed, cycle, exist)


def codes(entries: list[dict], busy: float = g2.BUSY_PCT) -> list[str]:
    fs, _ = g2.analyze(entries, busy)
    out = [f["code"] for f in fs]
    for c in out:
        SEEN.add(c)
    return out


def run(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = g2.main(list(argv))
    return code, buf.getvalue()


def write_tmp(text: str) -> Path:
    d = Path(tempfile.mkdtemp())
    p = d / "scan.csv"
    p.write_text(text, encoding="utf-8")
    return p


# ---------------------------------------------------------------- 1 地址表
def test_address_table() -> None:
    print("\n--- 1. 地址表与 system-symbols.md 逐条对得上 ---")
    rows: dict[str, tuple[str, str]] = {}
    for ln in SYMS.splitlines():
        m = re.match(r"\|\s*(SM[BWDL]?\d+(?:\.\d+)?)\s*\|\s*([A-Za-z0-9_]+)\s*\|"
                     r"\s*([A-Z]+)\s*\|\s*([^|]+?)\s*\|", ln)
        if m:
            rows[m.group(1)] = (m.group(3), m.group(4))
    ok("解析出 system-symbols.md 的符号行", len(rows) > 100, f"只解析出 {len(rows)} 行")

    want = {
        g2.T_MAIN_MS: ("ms", "WORD", "MAIN", "V2（V2.8）"),
        g2.T_MAIN_US: ("us", "DWORD", "MAIN", "V3 G2（V3.2）"),
        g2.T_OB2: ("us", "WORD", "OB2", "V3 G2（V3.2）"),
        g2.T_MOTION: ("us", "WORD", "Motion", "V3 G2（V3.2）"),
    }
    for task, meta in g2.TASKS.items():
        unit, typ, key, fw = want[task]
        ok(f"**{meta['label']} 的引入版本是 {fw}**", meta["fw"] == fw, meta["fw"])
        ok(f"**{meta['label']} 的单位是 {unit}**", meta["unit"] == unit, meta["unit"])
        for field, addr in meta["addr"].items():
            ok(f"{meta['label']} {field} 地址 {addr} 在符号表里",
               addr in rows, "符号表里没有这一行")
            if addr not in rows:
                continue
            t, desc = rows[addr]
            if field == "exist":
                ok(f"{addr} 的类型是 BYTE", t == "BYTE", t)
                ok(f"{addr} 的说明含「{key}是否存在」", "是否存在" in desc, desc)
                continue
            ok(f"{addr} 的类型是 {typ}", t == typ, f"表里是 {t}")
            # **MAIN 毫秒档的说明里没写单位**（只写「扫描时间」），
            # 毫秒这个单位来自 references/scan-check.md，不是符号表——别假装有
            if task == g2.T_MAIN_MS:
                ok(f"{addr} 的说明含「扫描时间」", "扫描时间" in desc, desc)
                ok(f"{addr} 的说明不含单位（单位另有出处）", "单位" not in desc, desc)
                continue
            ok(f"{addr} 的说明含「{key}」", key in desc, desc)
            if field == "exceed":
                ok(f"{addr} 是次数不是时间", "次数" in desc and "单位" not in desc, desc)
                continue
            ok(f"{addr} 的说明含「单位{unit}」", f"单位{unit}" in desc, desc)
            if field == "cycle":
                ok(f"{addr} 的说明含「运行周期」", "运行周期" in desc, desc)

    # 反查：OB2 与 Motion 各七个字，MAIN 微秒档四个字，毫秒档三个字
    ok("MAIN 毫秒档只有三项", set(g2.TASKS[g2.T_MAIN_MS]["addr"]) == {"last", "min", "max"})
    ok("MAIN 微秒档有四项（多了平均）",
       set(g2.TASKS[g2.T_MAIN_US]["addr"]) == {"last", "min", "max", "avg"})
    for t in (g2.T_OB2, g2.T_MOTION):
        ok(f"{g2.TASKS[t]['label']} 有七个字",
           len(g2.TASKS[t]["addr"]) == 7, str(len(g2.TASKS[t]["addr"])))
    ok("**平均不是 SMW456**（456 是超出次数）",
       g2.TASKS[g2.T_OB2]["addr"]["avg"] == "SMW458"
       and g2.TASKS[g2.T_OB2]["addr"]["exceed"] == "SMW456")
    ok("**位宽上限 OB2/Motion 是 WORD**",
       g2.TASK_LIMIT[g2.T_OB2] == 65535 and g2.TASK_LIMIT[g2.T_MOTION] == 65535)
    ok("**位宽上限 MAIN 微秒档是 DWORD**", g2.TASK_LIMIT[g2.T_MAIN_US] == 4294967295)
    ok("位宽上限 MAIN 毫秒档是 WORD", g2.TASK_LIMIT[g2.T_MAIN_MS] == 65535)

    sc = (ROOT / "references" / "scan-check.md").read_text(encoding="utf-8")
    ok("**MAIN 毫秒档的「毫秒」单位在 scan-check.md 里有出处**",
       "SMW22" in sc and "毫秒" in sc)
    ok("scan-check.md 交代与本文的分工", "SMW22" in sc)


# ---------------------------------------------------------------- 2 十二条码
def test_all_codes() -> None:
    print("\n--- 2. 十二个码逐条可达 ---")
    ok("CHECK_CODES 有 12 条", len(g2.CHECK_CODES) == 12, str(g2.CHECK_CODES))
    ok("码是 U0~U11 连续",
       g2.CHECK_CODES == [f"U{i}" for i in range(12)], str(g2.CHECK_CODES))

    p = write_tmp(g2.DEMO)
    code, out = run("check", str(p))
    got = set(re.findall(r"^\s+(U\d+)\s+(?:ERROR|WARN|INFO)", out, re.M))
    SEEN.update(got)
    ok("**DEMO 表触发全部 12 个码**", got == set(g2.CHECK_CODES),
       f"缺 {sorted(set(g2.CHECK_CODES) - got)}")
    ok("DEMO 表退出码是 1（有 ERROR）", code == 1, str(code))
    ok("DEMO 表能跑 demo 子命令", run("demo")[0] == 0)
    ok("demo 子命令输出与 DEMO 一致", run("demo")[1].strip() == g2.DEMO.strip())
    ok("codes 子命令列出 12 条",
       all(c in run("codes")[1] for c in g2.CHECK_CODES))
    ok("map 子命令列出全部地址",
       all(a in run("map")[1] for m in g2.TASKS.values() for a in m["addr"].values()))


# ---------------------------------------------------------------- 3 硬约束
def test_hard_constraints() -> None:
    print("\n--- 3. 四条硬约束（含相等边界） ---")
    ok("最小 == 最大 不报 U1", "U1" not in codes([entry("OB2", "500", "500", "500")]))
    ok("最小 = 最大 + 1 报 U1",
       "U1" in codes([entry("OB2", "500", "501", "500")]))
    ok("上次 == 最大 不报 U2", "U2" not in codes([entry("OB2", "500", "100", "500")]))
    ok("上次 = 最大 + 1 报 U2",
       "U2" in codes([entry("OB2", "501", "100", "500")]))
    ok("上次 == 最小 不报 U2", "U2" not in codes([entry("OB2", "100", "100", "500")]))
    ok("平均 == 最小 不报 U3",
       "U3" not in codes([entry("OB2", "300", "100", "500", "100")]))
    ok("平均 == 最大 不报 U3",
       "U3" not in codes([entry("OB2", "300", "100", "500", "500")]))
    ok("平均 = 最大 + 1 报 U3",
       "U3" in codes([entry("OB2", "300", "100", "500", "501")]))
    ok("平均 = 最小 − 1 报 U3",
       "U3" in codes([entry("OB2", "300", "100", "500", "99")]))
    ok("不填平均就不判 U3", "U3" not in codes([entry("OB2", "300", "100", "500")]))

    fs, _ = g2.analyze([entry("OB2", "300", "100", "500", "900")])
    msg = [f["msg"] for f in fs if f["code"] == "U3"][0]
    ok("U3 的报文写出区间", "[100, 500]" in msg, msg)
    ok("U3 的报文写出实际值", "900" in msg, msg)


# ---------------------------------------------------------------- 4 U4/U5/U6
def test_cycle_ratio() -> None:
    print("\n--- 4. 占用率与超出次数 ---")
    ok("最大 > 周期 报 U4",
       "U4" in codes([entry("OB2", "", "", "2500", "", "0", "2000")]))
    ok("最大 == 周期 不报 U4",
       "U4" not in codes([entry("OB2", "", "", "2000", "", "0", "2000")]))
    ok("周期填 0 报 U4", "U4" in codes([entry("OB2", "", "", "100", "", "0", "0")]))

    fs, _ = g2.analyze([entry("OB2", "", "", "2500", "", "0", "2000")])
    msg = [f["msg"] for f in fs if f["code"] == "U4"][0]
    ok("U4 报出超出量", "超出 500" in msg, msg)
    ok("U4 报出占用率", "125%" in msg, msg)
    ok("U4 指出超出次数为 0 对不上", "超出次数是 0" in msg, msg)

    fs, _ = g2.analyze([entry("OB2", "", "", "2500", "", "3", "2000")])
    msg = [f["msg"] for f in fs if f["code"] == "U4"][0]
    ok("U4 记了次数时只陈述不自相矛盾", "超出次数是 3" in msg, msg)

    # U5 阈值边界
    ok("**正好 80% 报 U5**",
       "U5" in codes([entry("Motion", "", "", "3200", "", "0", "4000")]))
    ok("79% 不报 U5",
       "U5" not in codes([entry("Motion", "", "", "3160", "", "0", "4000")]))
    ok("100%（不超）报 U5 不报 U4",
       "U5" in codes([entry("Motion", "", "", "4000", "", "0", "4000")])
       and "U4" not in codes([entry("Motion", "", "", "4000", "", "0", "4000")]))
    ok("改阈值到 95% 后 80% 不再报（变异）",
       "U5" not in codes([entry("Motion", "", "", "3200", "", "0", "4000")], 95.0))
    ok("阈值 50% 时 80% 报（变异）",
       "U5" in codes([entry("Motion", "", "", "3200", "", "0", "4000")], 50.0))

    fs, _ = g2.analyze([entry("Motion", "", "", "3200", "900", "0", "4000")])
    hint = [f["hint"] for f in fs if f["code"] == "U5"][0]
    ok("U5 的 hint 标出 inferred", "inferred" in hint, hint)
    ok("U5 的 hint 带上平均占用", "22%" in hint, hint)
    fs, _ = g2.analyze([entry("Motion", "", "", "3200", "", "0", "4000")])
    hint = [f["hint"] for f in fs if f["code"] == "U5"][0]
    ok("没填平均时 U5 的 hint 说明看不出常态", "没填平均值" in hint, hint)

    # U6
    ok("次数 > 0 但没超周期 报 U6",
       "U6" in codes([entry("Motion", "", "", "1500", "", "3", "4000")]))
    ok("次数 > 0 且超了周期 不报 U6（U4 已经报了）",
       "U6" not in codes([entry("Motion", "", "", "4500", "", "3", "4000")]))
    ok("次数 == 0 且没超 不报 U6",
       "U6" not in codes([entry("Motion", "", "", "1500", "", "0", "4000")]))
    ok("不填次数不判 U6",
       "U6" not in codes([entry("Motion", "", "", "1500", "", "", "4000")]))

    # 没填周期 → 盲区
    fs, blind = g2.analyze([entry("OB2", "", "", "1500", "", "3", "")])
    ok("OB2 没填周期时进盲区", any("没填运行周期" in b for b in blind), str(blind))
    ok("OB2 没填周期时不报 U4/U5/U6",
       not ({"U4", "U5", "U6"} & {f["code"] for f in fs}))
    fs, blind = g2.analyze([entry("MAIN-ms", "3", "2", "15")])
    ok("MAIN 毫秒档没有周期也不进盲区", not blind, str(blind))


# ---------------------------------------------------------------- 5 U7/U8
def test_exist_and_unit() -> None:
    print("\n--- 5. 存在位与单位混填 ---")
    ok("存在位「否」但有值 报 U7",
       "U7" in codes([entry("OB2", "100", "50", "200", "", "0", "2000", "否")]))
    ok("存在位「否」且全空 不报 U7",
       "U7" not in codes([entry("OB2", "", "", "", "", "", "", "否")]))
    ok("存在位「是」有值 不报 U7",
       "U7" not in codes([entry("OB2", "100", "50", "200", "", "0", "2000", "是")]))
    ok("存在位不填 不报 U7",
       "U7" not in codes([entry("OB2", "100", "50", "200", "", "0", "2000")]))
    fs, _ = g2.analyze([entry("OB2", "100", "50", "200", "", "0", "2000", "否")])
    hint = [f["hint"] for f in fs if f["code"] == "U7"][0]
    ok("U7 的 hint 指向存在位地址", "SMB474" in hint, hint)
    ok("U7 的 hint 说先去核对而不是解释", "核对" in hint, hint)

    ok("**毫秒档 3200 报 U8**",
       "U8" in codes([entry("MAIN-ms", "3", "2", "3200")]))
    ok("毫秒档 999 不报 U8",
       "U8" not in codes([entry("MAIN-ms", "3", "2", "999")]))
    ok("毫秒档正好 1000 报 U8（边界包含）",
       "U8" in codes([entry("MAIN-ms", "3", "2", "1000")]))
    ok("**微秒档 80 报 U8**",
       "U8" in codes([entry("MAIN-us", "50", "40", "80", "60")]))
    ok("微秒档正好 100 不报 U8（边界不含）",
       "U8" not in codes([entry("MAIN-us", "50", "40", "100", "60")]))
    ok("微秒档 99 报 U8",
       "U8" in codes([entry("MAIN-us", "50", "40", "99", "60")]))
    ok("MAIN 毫秒档正常值不报 U8",
       "U8" not in codes([entry("MAIN-ms", "3", "2", "15")]))


# ---------------------------------------------------------------- 6 U9
def test_cross_check() -> None:
    print("\n--- 6. MAIN 两档交叉校验（25% 容差） ---")
    ok("3 ms vs 3000 us 一致", "U9" not in codes([entry("MAIN-ms", "3", "2", "15"),
                                                  entry("MAIN-us", "3000", "2000", "15000")]))
    ok("**3 ms vs 3400 us 一致（截断取整）**",
       "U9" not in codes([entry("MAIN-ms", "3", "2", "15"),
                          entry("MAIN-us", "3400", "2200", "15800")]))
    ok("3 ms vs 25000 us 报 U9（差 1000 倍量级）",
       "U9" in codes([entry("MAIN-ms", "3", "2", "15"),
                      entry("MAIN-us", "3000", "2000", "25000")]))
    ok("3 ms vs 5000 us 报 U9（超 25%）",
       "U9" in codes([entry("MAIN-ms", "3", "2", "15"),
                      entry("MAIN-us", "5000", "2000", "15000")]))
    ok("15 ms vs 15000 us 一致",
       "U9" not in codes([entry("MAIN-ms", "3", "2", "15"),
                          entry("MAIN-us", "3000", "2000", "15000")]))
    ok("**只填一档不判 U9**", "U9" not in codes([entry("MAIN-us", "3000", "2000", "15000")]))
    ok("毫秒档缺项时不判该项", "U9" not in codes([entry("MAIN-ms", "3"),
                                                  entry("MAIN-us", "3000")]))
    fs, _ = g2.analyze([entry("MAIN-ms", "3", "2", "15", line=2),
                        entry("MAIN-us", "3000", "2000", "25000", line=3)])
    msg = [f["msg"] for f in fs if f["code"] == "U9"][0]
    ok("U9 报文带上两行行号", "第 2 行" in msg and "第 3 行" in msg, msg)
    ok("U9 报文给出换算结果", "15000" in msg, msg)


# ---------------------------------------------------------------- 7 U11
def test_width() -> None:
    print("\n--- 7. 位宽上限 ---")
    ok("**OB2 65535 放行**", "U11" not in codes([entry("OB2", "", "", "65535")]))
    ok("**OB2 65536 报 U11**", "U11" in codes([entry("OB2", "", "", "65536")]))
    ok("Motion 65536 报 U11", "U11" in codes([entry("Motion", "", "", "65536")]))
    ok("**MAIN 微秒档 70000 放行（DWORD）**",
       "U11" not in codes([entry("MAIN-us", "", "", "70000")]))
    ok("MAIN 毫秒档 70000 报 U11（WORD）",
       "U11" in codes([entry("MAIN-ms", "", "", "70000")]))
    ok("运行周期超位宽也报 U11",
       "U11" in codes([entry("OB2", "", "", "1480", "", "0", "70000")]))
    ok("超出次数超位宽也报 U11",
       "U11" in codes([entry("OB2", "", "", "1480", "", "70000", "60000")]))
    fs, _ = g2.analyze([entry("OB2", "", "", "65536")])
    msg = [f["msg"] for f in fs if f["code"] == "U11"][0]
    ok("U11 报文写出位宽", "WORD" in msg, msg)
    ok("U11 报文写出上限", "65535" in msg, msg)
    hint = [f["hint"] for f in fs if f["code"] == "U11"][0]
    ok("U11 的 hint 给出毫秒换算", "65.535" in hint, hint)
    ok("U11 的 hint 点出「不是从 SM 区读出来的」", "SM 区" in hint, hint)


# ---------------------------------------------------------------- 8 多行
def test_multi_row() -> None:
    print("\n--- 8. 同一任务多行时每一行都判（修过的 bug） ---")
    es = [entry("OB2", "100", "900", "500", "", "0", "2000", "是", line=2),
           entry("OB2", "900", "100", "500", "300", "0", "2000", "是", line=3)]
    cs = codes(es)
    ok("**两行 OB2 都判了**", cs.count("U1") == 1 and cs.count("U2") == 1, str(cs))
    fs, _ = g2.analyze(es)
    lines = {f["msg"].split(" 行")[0] for f in fs if f["code"] in ("U1", "U2")}
    ok("报文分别指向第 2、3 行", lines == {"第 2", "第 3"}, str(lines))

    es = [entry("OB2", "", "", "65536", line=2),
          entry("OB2", "", "", "65537", line=3)]
    fs, _ = g2.analyze(es)
    ok("两行的 U11 各报一条", len([f for f in fs if f["code"] == "U11"]) == 2)

    fs, _ = g2.analyze([entry("OB2", "", "", "1480", "", "0", "2000", line=2),
                        entry("OB2", "", "", "1490", "", "0", "2000", line=3)])
    info = [f for f in fs if f["code"] == "U10"][0]
    ok("U10 说明组数与行数不同", "4 组" not in info["msg"] and "1 组" in info["msg"],
       info["msg"])
    ok("U10 报出行数", "2 行" in info["msg"], info["msg"])


# ---------------------------------------------------------------- 9 输入/退出码
def test_io_and_exit() -> None:
    print("\n--- 9. 输入校验与四种退出码 ---")
    code, out = run("check", "不存在的文件.csv")
    ok("文件不存在 → 3", code == 3, str(code))
    ok("文件不存在时给出路径", "不存在" in out, out)

    ok("空文件 → 3", run("check", str(write_tmp("")))[0] == 3)
    ok("只有表头 → 3", run("check", str(write_tmp(HEADER + "\n")))[0] == 3)
    ok("没有「任务」列 → 3",
       run("check", str(write_tmp("轴,最大\nOB2,100\n")))[0] == 3)

    clean = (HEADER + "\n"
             "MAIN-ms,3,2,15,,,,\n"
             "MAIN-us,3400,2200,15800,4100,,,\n"
             "OB2,1200,900,1480,1100,0,2000,是\n"
             "Motion,800,700,1500,900,0,4000,是\n")
    code, out = run("check", str(write_tmp(clean)))
    ok("**干净表退 0**", code == 0, f"{code}\n{out[-400:]}")
    ok("干净表不出现「盲区」段", "盲区（没查出问题" not in out)
    ok("干净表仍列出边界段", "边界（永远成立，不算盲区）" in out)
    ok("干净表仍有 U10 汇总", "U10" in out)

    blind = HEADER + "\nOB2,1200,900,1480\n"
    code, out = run("check", str(write_tmp(blind)))
    ok("**有盲区退 2（不是通过）**", code == 2, str(code))
    ok("盲区段写明缺什么", "没填运行周期" in out, out)

    bad = HEADER + "\nOB2,900,100,500,300,0,2000,是\n"
    code, _ = run("check", str(write_tmp(bad)))
    ok("有 ERROR 退 1", code == 1, str(code))

    # 编码
    d = Path(tempfile.mkdtemp())
    p = d / "gbk.csv"
    p.write_bytes((HEADER + "\nOB2,1200,900,1480,1100,0,2000,是\n").encode("gbk"))
    ok("GBK 文件也能读", run("check", str(p))[0] in (0, 2))

    # JSON
    p = write_tmp(bad)
    code, out = run("check", str(p), "--json")
    try:
        data = json.loads(out)
        ok("--json 输出可解析", isinstance(data.get("findings"), list))
        ok("--json 的每条 finding 有 code/severity/msg",
           all({"code", "severity", "msg"} <= set(f) for f in data["findings"]))
        ok("--json 带 blind 字段", "blind" in data)
    except json.JSONDecodeError:
        ok("--json 输出可解析", False, out[:200])

    # calc
    ok("calc 缺 --task → 3", run("calc")[0] == 3)
    ok("calc 任务名认不出 → 3", run("calc", "--task", "OB9")[0] == 3)
    ok("calc 一个数都不给 → 3", run("calc", "--task", "OB2")[0] == 3)
    ok("calc 干净 → 0",
       run("calc", "--task", "OB2", "--last", "1200", "--min", "900",
           "--max", "1480", "--avg", "1100", "--exceed", "0",
           "--cycle", "2000", "--exist", "是")[0] == 0)
    code, out = run("calc", "--task", "OB2", "--max", "4800", "--cycle", "2000")
    ok("calc 有错 → 1", code == 1, str(code))
    ok("calc 输出带地址", "SMW454" in out, out)
    code, out = run("calc", "--task", "OB2", "--max", "1480", "--exceed", "12",
                    "--cycle", "2000", "--exist", "是")
    ok("calc 里超出次数的单位写「次」", re.search(r"12\s+次", out) is not None, out)
    ok("calc 里时间字段的单位写「us」", re.search(r"1480\s+us", out) is not None, out)
    ok("calc 里存在位不对齐成时间", re.search(r"存在位\s+是", out) is not None, out)

    # 无子命令
    ok("无子命令打帮助并退 3", run()[0] == 3)


# ---------------------------------------------------------------- 10 归一化
def test_parse() -> None:
    print("\n--- 10. 任务名别名与数值解析 ---")
    for alias, want in (("MAIN-ms", g2.T_MAIN_MS), ("main ms", g2.T_MAIN_MS),
                        ("MAIN_us", g2.T_MAIN_US), ("主循环毫秒", g2.T_MAIN_MS),
                        ("主循环微秒", g2.T_MAIN_US), ("OB2", g2.T_OB2),
                        ("Motion", g2.T_MOTION), ("运动任务", g2.T_MOTION),
                        ("MC", g2.T_MOTION)):
        ok(f"任务名「{alias}」→ {want}", g2.norm_task(alias) == want,
           str(g2.norm_task(alias)))
    ok("任务名「Bad」认不出", g2.norm_task("Bad") is None)
    ok("空任务名认不出", g2.norm_task("") is None)

    ok("负数报错", g2.parse_num("-1", "最大")[1] is not None)
    ok("小数报错", g2.parse_num("1.5", "最大")[1] is not None)
    ok("空串不报错也不给值", g2.parse_num("", "最大") == (None, None))
    ok("带空格能解析", g2.parse_num(" 1200 ", "最大") == (1200, None))
    ok("是/否 能解析", g2.parse_bool("是")[0] is True
       and g2.parse_bool("否")[0] is False)
    ok("1/0 能解析", g2.parse_bool("1")[0] is True
       and g2.parse_bool("0")[0] is False)
    ok("存在位乱填报错", g2.parse_bool("也许")[1] is not None)

    e = entry("Bad", "1", "2", "3")
    ok("任务名认不出时 errs 为空（U0 走另一条路）", e["task"] is None)
    e = entry("OB2", "1.5")
    ok("数值认不出时记进 bad", "last" in e["bad"], str(e["bad"]))
    fs, blind = g2.analyze([e])
    ok("**解析失败的字段不再重复算盲区**",
       not any("缺上次扫描" in b for b in blind), str(blind))
    ok("解析失败报 U0", "U0" in {f["code"] for f in fs})

    e = entry("OB2", "", "", "1480")
    fs, blind = g2.analyze([e])
    ok("真空着的字段才算盲区", any("缺上次扫描" in b for b in blind), str(blind))


# ---------------------------------------------------------------- 11 渲染
def test_render() -> None:
    print("\n--- 11. 渲染与宽度 ---")
    ok("_w 中文按 2 算", g2._w("中文") == 4)
    ok("_w 混排正确", g2._w("a中") == 3)
    ok("_pad 右对齐补空格", g2._pad("中", 6, right=True) == "    中")
    ok("_pad 左对齐补空格", g2._pad("中", 6) == "中    ")

    out = g2.render_map()
    ok("map 写出两套 MAIN 地址", "SMW22" in out and "SMD520" in out)
    ok("map 点明 1000 倍", "1000" in out)
    ok("map 写明 WORD/DWORD", "WORD" in out and "DWORD" in out)
    ok("map 写明 65.535 ms 上限", "65.535" in out)
    ok("map 交代不判的两处", "不判的两处" in out)
    ok("map 无行尾空白", not any(ln != ln.rstrip() for ln in out.splitlines()))

    out = g2.render_codes()
    ok("codes 写出 12 条", all(c in out for c in g2.CHECK_CODES))
    ok("codes 写出退出码", "退出码" in out)
    ok("codes 带上边界", "边界" in out)

    fs, blind = g2.analyze([entry("OB2", "900", "100", "500")])
    out = g2.render([entry("OB2", "900", "100", "500")], fs, blind)
    ok("render 带排序后的码", out.index("U2") < out.index("U10"))
    ok("render 有边界段", "边界（永远成立，不算盲区）" in out)
    ok("_emit 的 hint 用箭头起头", "        → " in out)
    ok("hint 换行时用缩进续行",
       all(not ln.startswith("→") for ln in out.splitlines()))


# ---------------------------------------------------------------- 12 文档一致
def test_docs() -> None:
    print("\n--- 12. 参考页与源码一致 ---")
    ok("**参考页列出 12 个码**", all(c in DOC for c in g2.CHECK_CODES))
    ok("参考页有地址表", "SMW450" in DOC and "SMD520" in DOC)
    ok("参考页写明 OB2 与 Motion 的地址不挨着", "458" in DOC and "456" in DOC)
    ok("参考页写明 1000 倍的坑", "1000 倍" in DOC or "1000" in DOC)
    ok("参考页写明 25% 容差", "25%" in DOC)
    ok("参考页写明 80% 是 inferred", "80%" in DOC and "inferred" in DOC)
    ok("参考页写明 WORD 存微秒只能到 65.535 ms", "65.535" in DOC)
    ok("参考页写明溢出行为不判", "溢出" in DOC)
    ok("参考页写明存在位是前置条件", "前置条件" in DOC)
    ok("参考页交代与 scan_check.py 的分工",
       "scan_check.py" in DOC and "SMW22" in DOC)
    ok("参考页写明 MC_USER_TASK 不判", "MC_USER_TASK" in DOC)
    ok("参考页写明多行各自判", "多行" in DOC)
    ok("参考页把占用率判据标成 inferred", "inferred" in DOC)
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页标出 observed", "observed" in DOC)
    ok("源码 docstring 写明两套地址差 1000 倍", "1000 倍" in SRC)
    ok("源码 docstring 写明位宽不一样", "位宽" in SRC)
    ok("源码 docstring 写明 12 条", "共 12 条" in SRC)
    ok("边界里写明不连设备", any("不连设备" in b for b in g2.BOUNDARY))
    ok("边界里写明占用率阈值是 inferred",
       any("inferred" in b and "80" in b for b in g2.BOUNDARY))
    ok("BOUNDARY 不含「盲区」二字（避免被当成盲区）",
       all("盲区" not in b or "不算盲区" in b for b in g2.BOUNDARY))


# ---------------------------------------------------------------- 13 变异
def test_mutation() -> None:
    print("\n--- 13. 变异测试 ---")
    saved = dict(g2.TASK_LIMIT)
    try:
        g2.TASK_LIMIT[g2.T_OB2] = g2.DWORD_MAX
        ok("**把 OB2 位宽改成 DWORD 后 U11 消失**",
           "U11" not in codes([entry("OB2", "", "", "70000")]))
    finally:
        g2.TASK_LIMIT.clear()
        g2.TASK_LIMIT.update(saved)
    ok("还原后 U11 回来", "U11" in codes([entry("OB2", "", "", "70000")]))

    saved_us = g2.US_SUSPECT
    try:
        g2.US_SUSPECT = 10
        ok("把 US_SUSPECT 调到 10 后 80 us 不再报 U8",
           "U8" not in codes([entry("MAIN-us", "50", "40", "80", "60")]))
    finally:
        g2.US_SUSPECT = saved_us
    ok("还原后 U8 回来", "U8" in codes([entry("MAIN-us", "50", "40", "80", "60")]))


def main() -> int:
    test_address_table()
    test_all_codes()
    test_hard_constraints()
    test_cycle_ratio()
    test_exist_and_unit()
    test_cross_check()
    test_width()
    test_multi_row()
    test_io_and_exit()
    test_parse()
    test_render()
    test_docs()
    test_mutation()

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
