#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_task_mech_check.py —— 任务机制与超时门槛核对的回归（纯离线）。

钉十四类事：

1. **五层任务与优先级排序**：Servo > IPO > MC_USER_TASK > 用户中断 > Main Scan。
2. **只有两档有门槛**：运动控制、MC_USER_TASK。
3. **两个门槛的公式**：运动控制 = IRT × 占比；MC_USER_TASK = 上一档 × 占比。
4. **未配置 IRT 退到 PTO 的 4 ms**，不是按 IRT 周期算（TK3）。
5. **「连续三次」是硬条件**，一到两次不算（TK9）。
6. **门槛算错要报**（TK4），不是只比大小。
7. **已到门槛却说正常**（TK5），**没到却说超时**（TK6）。
8. **占比必须在 0 到 100 之间**（TK7）。
9. **没有门槛的层填了门槛**（TK8），**把组织块当任务层**（TK1）。
10. **判定顺序** TK0 → ... → TK9，一行只报第一处。
11. **calc 能算出两个门槛并代入实测**。
12. **不碰别的工具的活**：上限归 res、统计量归 scan_stat、诊断归 res_diag。
13. **BOUNDARY 不算盲区**，干净表能退 0。
14. **源码只读不写**，不联网、不碰设备。

跑法：python tests/test_g2_task_mech_check.py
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
import csv
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_task_mech_check as tk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-task-mech.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_task_mech_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="taskmech_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "任务", "是否配置IRT", "IRT周期", "运动控制占CPU",
        "MC_USER_TASK占比", "实测时间", "每50次平均", "连续超时次数",
        "填的门槛", "优先级", "结论", "备注"]
ORDER = ["seg", "task", "irt_on", "irt", "pct", "mcu", "actual", "avg",
         "cnt", "limit", "prio", "verdict", "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = tk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(TK\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = tk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", task="MC_USER_TASK", irt_on="是", irt="4", pct="50",
            mcu="60", actual="1.0", avg="0.9", cnt="0", limit="1.2",
            prio="3", verdict="正常", note="")


def r(*args: str, **kw):
    """一条任务行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("五层任务", tk.TASKS == ("Servo", "IPO", "MC_USER_TASK", "用户中断",
                              "Main Scan"), str(tk.TASKS))
check("优先级 Servo 是 1", tk.PRIORITY["Servo"] == 1)
check("优先级 IPO 是 2", tk.PRIORITY["IPO"] == 2)
check("优先级 MC_USER_TASK 是 3", tk.PRIORITY["MC_USER_TASK"] == 3)
check("优先级 用户中断 是 4", tk.PRIORITY["用户中断"] == 4)
check("优先级 Main Scan 是 5", tk.PRIORITY["Main Scan"] == 5)
check("优先级共五层", len(tk.PRIORITY) == 5)
check("优先级值互不相同", len(set(tk.PRIORITY.values())) == 5)
check("只有两档有门槛", tk.JUDGEABLE == ("运动控制", "MC_USER_TASK"),
      str(tk.JUDGEABLE))
check("PTO 基础时钟是 4 ms", tk.PTO_CLOCK == 4.0)
check("判据是连续三次", tk.TIMEOUT_N == 3)
check("平均口径是每 50 次", tk.AVG_N == 50)
check("三种结论", tk.VERDICTS == ("正常", "超时", "不确定"))
check("十条码", len(tk.CHECK_CODES) == 10, str(tk.CHECK_CODES))
check("码是 TK0 到 TK9", tk.CHECK_CODES == tuple(f"TK{i}" for i in range(10)))
check("TK5 是 ERROR", tk.SEVERITY["TK5"] == "ERROR")
check("TK4 是 ERROR", tk.SEVERITY["TK4"] == "ERROR")
check("TK3 是 ERROR", tk.SEVERITY["TK3"] == "ERROR")
check("TK6 是 WARN", tk.SEVERITY["TK6"] == "WARN")
check("TK7 是 WARN", tk.SEVERITY["TK7"] == "WARN")
check("TK8 是 WARN", tk.SEVERITY["TK8"] == "WARN")
check("TK9 是 WARN", tk.SEVERITY["TK9"] == "WARN")
check("六条 ERROR 四条 WARN",
      sum(1 for c in tk.CHECK_CODES if tk.SEVERITY[c] == "ERROR") == 6)
check("BOUNDARY 九条", len(tk.BOUNDARY) == 9, str(len(tk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in tk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in tk.BOUNDARY))
check("BOUNDARY 点明不编四层门槛",
      any("没给超时门槛" in b for b in tk.BOUNDARY))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("任务：Servo", tk.parse_task("Servo") == ("Servo", None))
check("任务：伺服也认", tk.parse_task("伺服") == ("Servo", None))
check("任务：IPO", tk.parse_task("IPO") == ("IPO", None))
check("任务：插补也认", tk.parse_task("插补") == ("IPO", None))
check("任务：MC_USER_TASK",
      tk.parse_task("MC_USER_TASK") == ("MC_USER_TASK", None))
check("任务：MCU 也认", tk.parse_task("MCU") == ("MC_USER_TASK", None))
check("任务：用户中断", tk.parse_task("用户中断") == ("用户中断", None))
check("任务：Main Scan", tk.parse_task("Main Scan") == ("Main Scan", None))
check("任务：主循环也认", tk.parse_task("主循环") == ("Main Scan", None))
check("任务：运动控制整体口径", tk.parse_task("运动控制") == ("运动控制", None))
check("任务：OB1 认得但不是任务层", tk.parse_task("OB1") == ("OB1", None))
check("任务：循环中断认得但不是任务层",
      tk.parse_task("循环中断") == ("循环中断", None))
check("任务：留空不报", tk.parse_task("") == (None, None))
check("任务：认不出报错", tk.parse_task("前端")[1] is not None)
check("结论：正常", tk.parse_verdict("正常") == ("正常", None))
check("结论：没超也认", tk.parse_verdict("没超") == ("正常", None))
check("结论：超时", tk.parse_verdict("超时") == ("超时", None))
check("结论：已超也认", tk.parse_verdict("已超") == ("超时", None))
check("结论：不确定", tk.parse_verdict("不确定") == ("不确定", None))
check("结论：认不出报错", tk.parse_verdict("大概")[1] is not None)
check("数字：整数", tk.parse_num("4") == (4.0, None))
check("数字：小数", tk.parse_num("1.2") == (1.2, None))
check("数字：带单位也认", tk.parse_num("4ms") == (4.0, None))
check("数字：留空不报", tk.parse_num("") == (None, None))
check("数字：非数字报错", tk.parse_num("很快")[1] is not None)
check("布尔：是", tk.parse_bool("是") is True)
check("布尔：否", tk.parse_bool("否") is False)
check("布尔：已配置", tk.parse_bool("已配置") is True)
check("布尔：未配置", tk.parse_bool("未配置") is False)
check("布尔：留空", tk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 公式
print("--- 3. 公式 ---")
lim = tk.limits(4, 50, 60)
check("运动控制门槛 = 4 × 50% = 2", abs(lim["运动控制"] - 2.0) < 1e-9,
      str(lim))
check("MC_USER_TASK 门槛 = 2 × 60% = 1.2",
      abs(lim["MC_USER_TASK"] - 1.2) < 1e-9, str(lim))
lim2 = tk.limits(1, 50, None)
check("没给 MCU 占比时第二档是 None", lim2["MC_USER_TASK"] is None)
check("1 ms 与 50% 得 0.5", abs(lim2["运动控制"] - 0.5) < 1e-9, str(lim2))
lim3 = tk.limits(4, 75, 100)
check("4 ms 与 75% 得 3", abs(lim3["运动控制"] - 3.0) < 1e-9)
check("MCU 100% 时两档相等", abs(lim3["MC_USER_TASK"] - 3.0) < 1e-9)

# ---------------------------------------------------------------- 4. 干净行
print("--- 4. 干净行退 0 ---")
c, o = r()
check("基准行干净退 0", c == 0, f"rc={c} {o[:200]}")
check("基准行无问题", codes(o) == set(), str(codes(o)))
c, o = r(task="运动控制", prio="", limit="2", actual="1.9", avg="1.8",
         cnt="0", mcu="")
check("运动控制档干净退 0", c == 0, f"rc={c} {o[:200]}")
c, o = r(irt_on="否", irt="", pct="50", mcu="60", limit="1.2", actual="1.5",
         avg="1.4", cnt="3", verdict="超时")
check("未配 IRT 按 4 ms 算得对 -> 干净", c == 0, f"rc={c} {o[:200]}")
c, o = r(actual="1.2", verdict="超时")
check("实测正好等于门槛算已到 -> 干净", c == 0, f"rc={c} {o[:200]}")
c, o = r(cnt="3", verdict="超时")
check("连续三次判超时 -> 干净", c == 0, f"rc={c}")
c, o = r(avg="1.3", verdict="超时")
check("平均到门槛判超时 -> 干净", c == 0, f"rc={c}")
c, o = r(actual="1.1", avg="1.1", cnt="2", verdict="正常")
check("连续两次还没到三次 -> 干净", c == 0, f"rc={c} {o[:200]}")

# ---------------------------------------------------------------- 5. TK0
print("--- 5. TK0 认不出与填错 ---")
c, o = r(task="前端")
check("TK0 任务认不出", c == 1 and "TK0" in codes(o), f"rc={c} {codes(o)}")
check("TK0 任务提示列五层", "Servo" in o and "Main Scan" in o)
c, o = r(actual="很快")
check("TK0 实测非数字", "TK0" in codes(o))
c, o = r(irt="四毫秒")
check("TK0 IRT 周期非数字", "TK0" in codes(o))
c, o = r(pct="一半")
check("TK0 占比非数字", "TK0" in codes(o))
c, o = r(verdict="大概")
check("TK0 结论认不出", "TK0" in codes(o))
c, o = r(prio="最高")
check("TK0 优先级非数字", "TK0" in codes(o))
c, o = r(task="前端", actual="很快")
check("TK0 多处错只报第一处", o.count("[ERROR] TK0") == 1)
c, o = r(task="前端")
check("TK0 行不再判后面的码", "TK8" not in codes(o))

# ---------------------------------------------------------------- 6. TK1
print("--- 6. TK1 把组织块当任务层 ---")
c, o = r(task="OB1", prio="")
check("TK1 OB1 不是任务层", "TK1" in codes(o), str(codes(o)))
check("TK1 说清组织块不是层级", "组织块" in o)
check("TK1 说清运动指令在 MC_USER_TASK", "MC_USER_TASK" in o)
c, o = r(task="循环中断", prio="")
check("TK1 循环中断也报", "TK1" in codes(o))
c, o = r(task="Servo", prio="1", limit="", actual="", avg="", cnt="")
check("TK1 Servo 不报（是五层之一）", "TK1" not in codes(o))

# ---------------------------------------------------------------- 7. TK2
print("--- 7. TK2 优先级错 ---")
c, o = r(prio="1")
check("TK2 MC_USER_TASK 填 1 报错", "TK2" in codes(o), str(codes(o)))
check("TK2 引官方排序原句", "Servo > IPO > MC_USER_TASK" in o)
c, o = r(prio="3")
check("TK2 填对不报", "TK2" not in codes(o))
c, o = r(task="Servo", prio="2", limit="", actual="", avg="", cnt="")
check("TK2 Servo 填 2 报错", "TK2" in codes(o))
c, o = r(task="Main Scan", prio="5", limit="", actual="", avg="", cnt="")
check("TK2 Main Scan 填 5 不报", "TK2" not in codes(o))
c, o = r(task="IPO", prio="2", limit="", actual="", avg="", cnt="")
check("TK2 IPO 填 2 不报", "TK2" not in codes(o))
c, o = r(prio="")
check("TK2 没填优先级不报", "TK2" not in codes(o))

# ---------------------------------------------------------------- 8. TK3
print("--- 8. TK3 没配 IRT 却按 IRT 算 ---")
c, o = r(irt_on="否", irt="4")
check("TK3 没配 IRT 却填了 IRT 周期", "TK3" in codes(o), str(codes(o)))
check("TK3 引 PTO 4 毫秒原句", "4 毫秒时钟周期同步运行" in o)
c, o = r(irt_on="否", irt="", limit="1.2")
check("TK3 没配 IRT 且不填周期 -> 不报", "TK3" not in codes(o))
c, o = r(irt_on="是", irt="4")
check("TK3 配了 IRT 不报", "TK3" not in codes(o))
c, o = r(irt_on="否", irt="2", limit="1")
check("TK3 没配 IRT 填 2 ms 也报", "TK3" in codes(o))

# ---------------------------------------------------------------- 9. TK4
print("--- 9. TK4 门槛算错 ---")
c, o = r(limit="2.4")
check("TK4 门槛填错", "TK4" in codes(o), str(codes(o)))
check("TK4 给出两个数", "2.4" in o and "1.2" in o)
check("TK4 给公式三项", "×" in o and "60" in o)
c, o = r(limit="1.2")
check("TK4 填对不报", "TK4" not in codes(o))
c, o = r(task="运动控制", prio="", limit="2", actual="1", avg="1", cnt="0")
check("TK4 运动控制档门槛 2 不报", "TK4" not in codes(o))
c, o = r(task="运动控制", prio="", limit="1.2", actual="1", avg="1", cnt="0")
check("TK4 运动控制档填 1.2 报错（少乘一次）", "TK4" in codes(o))
check("TK4 运动控制档给公式两项", "IRT 周期" in o and "运动控制占比" in o)
c, o = r(limit="")
check("TK4 没填门槛不报", "TK4" not in codes(o))

# ---------------------------------------------------------------- 10. TK5
print("--- 10. TK5 超了却写正常 ---")
c, o = r(actual="1.5", verdict="正常")
check("TK5 实测超了写正常", "TK5" in codes(o), str(codes(o)))
check("TK5 给出实测与门槛", "1.5" in o and "1.2" in o)
c, o = r(avg="1.3", verdict="正常")
check("TK5 平均超了写正常", "TK5" in codes(o))
check("TK5 点明每 50 次", "50" in o)
c, o = r(cnt="3", verdict="正常")
check("TK5 连续三次写正常", "TK5" in codes(o))
c, o = r(actual="1.1", verdict="正常")
check("TK5 没超不报", "TK5" not in codes(o))
c, o = r(actual="1.5", verdict="超时")
check("TK5 超了写超时不报（转 TK6 也不报）", codes(o) == set(), str(codes(o)))

# ---------------------------------------------------------------- 11. TK6
print("--- 11. TK6 没超却写超时 ---")
c, o = r(verdict="超时")
check("TK6 都没到却写超时", "TK6" in codes(o), str(codes(o)))
check("TK6 说清两个判据", "连续3次" in o.replace(" ", ""))
c, o = r(actual="0.5", avg="0.6", cnt="0", verdict="超时")
check("TK6 三项都低也报", "TK6" in codes(o))
c, o = r(actual="1.5", verdict="超时")
check("TK6 实测超了不报", "TK6" not in codes(o))
c, o = r(verdict="正常")
check("TK6 写正常不报", "TK6" not in codes(o))

# ---------------------------------------------------------------- 12. TK7
print("--- 12. TK7 占比不合理 ---")
c, o = r(pct="150")
check("TK7 占比超 100", "TK7" in codes(o), str(codes(o)))
check("TK7 说清填 50 不是 0.5", "0.5" in o)
c, o = r(pct="0")
check("TK7 占比为 0", "TK7" in codes(o))
c, o = r(mcu="120")
check("TK7 MCU 占比超 100", "TK7" in codes(o))
c, o = r(mcu="-5")
check("TK7 MCU 占比为负", "TK7" in codes(o))
c, o = r(pct="100", mcu="100", limit="4", actual="1", avg="1", cnt="0")
check("TK7 都填 100 不报", "TK7" not in codes(o))

# ---------------------------------------------------------------- 13. TK8
print("--- 13. TK8 没门槛的层填了门槛 ---")
c, o = r(task="Main Scan", prio="5", limit="2")
check("TK8 Main 填门槛", "TK8" in codes(o), str(codes(o)))
check("TK8 说清 Main 与用户任务异步", "异步" in o)
c, o = r(task="Servo", prio="1", limit="2")
check("TK8 Servo 填门槛", "TK8" in codes(o))
c, o = r(task="IPO", prio="2", limit="2")
check("TK8 IPO 填门槛", "TK8" in codes(o))
c, o = r(task="用户中断", prio="4", limit="2")
check("TK8 用户中断填门槛", "TK8" in codes(o))
c, o = r(task="Servo", prio="1", limit="", actual="", avg="", cnt="")
check("TK8 Servo 不填门槛不报（落盲区）", "TK8" not in codes(o))

# ---------------------------------------------------------------- 14. TK9
print("--- 14. TK9 次数不够就判超时 ---")
c, o = r(cnt="1", verdict="超时", actual="0.5", avg="0.5")
check("TK9 一次就判超时", "TK9" in codes(o), str(codes(o)))
check("TK9 说清官方要连续三次", "连续3次" in o.replace(" ", ""))
c, o = r(cnt="2", verdict="超时", actual="0.5", avg="0.5")
check("TK9 两次也报", "TK9" in codes(o))
c, o = r(cnt="3", verdict="超时")
check("TK9 三次不报", "TK9" not in codes(o))
c, o = r(cnt="1", verdict="正常", actual="0.5", avg="0.5")
check("TK9 判正常不套 TK9", "TK9" not in codes(o))
c, o = r(cnt="1", verdict="超时", actual="1.5")
check("TK9 实测已超时走 TK5 前不套 TK9", codes(o) == set(), str(codes(o)))

# ---------------------------------------------------------------- 15. 顺序
print("--- 15. 判定顺序 ---")
c, o = r(task="OB1", prio="1")
check("顺序：TK1 先于 TK2", codes(o) == {"TK1"}, str(codes(o)))
c, o = r(prio="1", pct="150")
check("顺序：TK2 先于 TK7", codes(o) == {"TK2"}, str(codes(o)))
c, o = r(pct="150", irt_on="否", irt="4")
check("顺序：TK7 先于 TK3", codes(o) == {"TK7"}, str(codes(o)))
c, o = r(pct="150", limit="9")
check("顺序：TK7 先于 TK4", codes(o) == {"TK7"}, str(codes(o)))
c, o = r(limit="9", actual="20", verdict="正常")
check("顺序：TK4 先于 TK5", codes(o) == {"TK4"}, str(codes(o)))
c, o = r(cnt="3", verdict="正常")
check("顺序：TK5 先于 TK6", codes(o) == {"TK5"}, str(codes(o)))
c, o = r(task="Main Scan", prio="5", limit="2", verdict="超时")
check("顺序：TK8 先于 TK6", codes(o) == {"TK8"}, str(codes(o)))

# ---------------------------------------------------------------- 16. 盲区
print("--- 16. 盲区退 2 ---")
c, o = r(task="")
check("缺任务退 2", c == 2, f"rc={c}")
check("缺任务说清判不了门槛", "哪一层" in o)
c, o = r(irt_on="")
check("缺是否配 IRT 退 2", c == 2)
check("缺 IRT 说清差一个量级", "量级" in o)
c, o = r(irt="")
check("缺 IRT 周期退 2", c == 2)
c, o = r(pct="")
check("缺运动控制占比退 2", c == 2)
c, o = r(mcu="")
check("缺 MCU 占比退 2", c == 2)
check("缺 MCU 占比说清要乘两次", "相乘" in o)
c, o = r(task="Servo", prio="1", limit="", actual="", avg="", cnt="")
check("Servo 这层没门槛退 2", c == 2)
check("Servo 说清只有执行特征", "执行特征" in o)
c, o = r(task="IPO", prio="2", limit="", actual="", avg="", cnt="")
check("IPO 这层没门槛退 2", c == 2)
c, o = r(actual="", avg="", cnt="")
check("没有实测数据退 2", c == 2)
check("没实测说清算出门槛也判不了", "判不了超没超" in o)
c, o = r(task="", irt_on="")
check("多处缺时条数对得上", c == 2 and o.count("·") >= 3, o[:200])
c, o = run(table())
check("只有表头退 3", c == 3)
check("只有表头给提示", "只有表头" in o)
c, o = run("")
check("空文件退 3", c == 3)
check("空文件给提示", "没有内容" in o)

# ---------------------------------------------------------------- 17. map
print("--- 17. map ---")
c, o = call("map")
check("map 退 0", c == 0)
check("map 有官方编号", "materialaggregation_4072" in o)
check("map 引优先级原句", "Servo > IPO > MC_USER_TASK > 用户中断 > Main Scan" in o)
check("map 列五层", all(x in o for x in tk.TASKS))
check("map 引 PTO 4 毫秒", "4 毫秒时钟周期同步运行" in o)
check("map 给两个公式", "运动控制门槛 =" in o and "MC_USER_TASK 门槛 =" in o)
check("map 说清连续三次", "连续 3 次" in o or "连续3次" in o)
check("map 列十条码", all(x in o for x in tk.CHECK_CODES))
check("map 说清只有两档有门槛", "只有「运动控制」与「MC_USER_TASK」" in o)
check("map 指向四个相邻工具",
      all(x in o for x in ("g2_motion_res_check.py", "g2_scan_stat_check.py",
                           "g2_res_diag_check.py", "scan_check.py")))
check("map 里没有 markdown 粗体", "**" not in o)
check("map 说清 Servo 不可中断", "不可中断" in o)
check("map 说清 IPO 按轴号由小到大", "轴号由小到大" in o)
check("map 声明实际判定顺序",
      "TK0 → TK1 → TK2 → TK7 → TK3 → TK8 → TK4 → TK5 → TK9 → TK6" in o,
      "顺序声明缺失或与实现不一致")

# ---------------------------------------------------------------- 18. calc
print("--- 18. calc ---")
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "60")
check("calc 退 0", c == 0)
check("calc 给运动控制门槛 2", "= 2 ms" in o, o[:300])
check("calc 给 MCU 门槛 1.2", "= 1.2 ms" in o)
check("calc 说清连续三次", "连续 3 次" in o)
c, o = call("calc", "--irt", "1", "--pct", "50", "--mcu", "100")
check("calc 1 ms 得 0.5", "= 0.5 ms" in o, o[:300])
check("calc MCU 100% 两档相等", o.count("= 0.5 ms") == 2, o[:300])
c, o = call("calc", "--irt", "4", "--pct", "50")
check("calc 不给 mcu 也能算第一档", "= 2 ms" in o)
check("calc 不给 mcu 说清算不出第二档", "算不出" in o)
c, o = call("calc", "--irt", "4")
check("calc 缺 pct 退 3", c == 3)
c, o = call("calc", "--pct", "50")
check("calc 缺 irt 退 3", c == 3)
c, o = call("calc", "--irt", "4", "--pct", "150")
check("calc 占比超 100 退 3", c == 3)
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "0")
check("calc mcu 为 0 退 3", c == 3)
c, o = call("calc", "--irt", "四", "--pct", "50")
check("calc 非数字退 3", c == 3)
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "60",
            "--actual", "2.4", "--avg", "1.5", "--cnt", "3")
check("calc 代入实测给出已超时", "已超时" in o, o[-400:])
check("calc 代入实测给结论行", "结论：" in o)
check("calc 指向 res_diag", "g2_res_diag_check.py" in o)
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "60",
            "--actual", "1.0", "--avg", "0.9", "--cnt", "0")
check("calc 未超给未超时", "未超时" in o)
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "60", "--cnt", "1")
check("calc 一次不判超时", "还没到 3 次" in o)
c, o = call("calc", "--irt", "4", "--pct", "50", "--mcu", "60")
check("calc 说清是门槛不是分级", "不是「多少算慢」的分级" in o)

# ---------------------------------------------------------------- 19. demo
print("--- 19. demo ---")
c, o = call("demo")
check("demo 退 0", c == 0)
demo_rows = list(csv.reader(io.StringIO(o)))
check("demo 有表头加二十一行", len(demo_rows) == 22, str(len(demo_rows)))
check("demo 十三列", len(demo_rows[0]) == 13, str(len(demo_rows[0])))
c, o = run(o)
check("demo 本身退 1", c == 1, f"rc={c}")
dc = codes(o)
check("demo 覆盖全部十个码", dc == set(tk.CHECK_CODES), str(dc))
check("demo 里没有裸 None", not re.search(r"(?<![A-Za-z])None", o))
check("demo 盲区非空", "没查出问题但有盲区" in o)

# ---------------------------------------------------------------- 20. 读表
print("--- 20. 读表 ---")
_n[0] += 1
p = TMP / f"g{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = tk.main(["check", str(p)])
check("GBK 文件读得出", rc == 0, f"rc={rc}")
c, o = run("\n\n\n")
check("只有空行退 3", c == 3)
c, o = run("段号,任务\n1,Servo\n")
check("表头缺列退 3", c == 3)
check("表头缺列点出缺哪些", "缺列" in o)
c, o = run("\n" + table(row(**BASE)) + "\n")
check("前后空行不影响", c == 0, f"rc={c}")
alias = ["序号", "任务名", "配置IRT", "等时周期", "运动控制占比",
         "用户任务占比", "实测", "50次平均", "连续次数", "门槛", "排序",
         "判断", "说明"]
m = dict(BASE)
buf = io.StringIO()
csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
c, o = run("\n".join([",".join(alias), buf.getvalue()]) + "\n")
check("列名别名都认", c == 0, f"rc={c} {o[:200]}")
c, o = run(table(row(**{**BASE, "seg": ""})))
check("段号留空用行号", c == 0, f"rc={c}")
c, o = run(table(row(**{**BASE, "note": "带,逗号的备注"})))
check("备注带逗号不错列", c == 0, f"rc={c} {o[:200]}")
c, o = run(table(row(**BASE), row(**{**BASE, "seg": "2", "actual": "1.1",
                                     "avg": "1.1", "cnt": "0"})))
check("多行各自独立判", c == 0, f"rc={c}")
c, o = run(table(row(**{**BASE, "task": "OB1", "prio": ""}),
                 row(**{**BASE, "seg": "2", "pct": "150"})))
check("多行两处错报两条", o.count("[ERROR] TK1") == 1
      and o.count("[WARN] TK7") == 1, o[:300])

# ---------------------------------------------------------------- 21. --json
print("--- 21. --json ---")
c, o = r("--json", task="OB1", prio="")
try:
    j = json.loads(o)
    ok_json = True
except Exception as e:  # noqa: BLE001
    j = {}
    ok_json = False
    check("JSON 能解析", False, str(e))
if ok_json:
    check("JSON 能解析", True)
    check("JSON 有 rows", j.get("rows") == 1)
    check("JSON 有 findings", isinstance(j.get("findings"), list)
          and len(j["findings"]) == 1)
    check("JSON 有 blind", "blind" in j)
    check("JSON 有 boundary", isinstance(j.get("boundary"), list)
          and len(j["boundary"]) == 9)
    check("JSON 有 codes", isinstance(j.get("codes"), dict)
          and len(j["codes"]) == 10)
    check("JSON 里码带严重度", j["codes"].get("TK5") == "ERROR")
c, o = r("--json")
check("干净行 JSON findings 为空", json.loads(o)["findings"] == [])
c, o = r("--json", task="")
check("盲区行 JSON blind 非空", len(json.loads(o)["blind"]) >= 1)

# ---------------------------------------------------------------- 22. 源码
print("--- 22. 源码安全 ---")
check("源码不读 .smart", ".smart" not in SRC)
check("源码没有 socket", "import socket" not in SRC)
check("源码没有 serial", "import serial" not in SRC)
check("源码没有 subprocess", "import subprocess" not in SRC)
check("源码没有 TODO", "TODO" not in SRC)
check("源码不写文件", ".write_text(" not in SRC and ".write_bytes(" not in SRC)
check("源码只读本地 CSV", "read_bytes()" in SRC)
check("源码有 __main__ 保护", 'if __name__ == "__main__":' in SRC)
check("源码 argparse 子命令 dest 是 sub", 'dest="sub"' in SRC)
check("源码用 csv.writer 输出 demo", "csv.writer" in SRC)
check("源码里公式只在一处定义", SRC.count("irt * pct / 100.0") == 1)

# ---------------------------------------------------------------- 23. 文档
print("--- 23. 文档 ---")
check("文档引官方编号", "materialaggregation_4072" in DOC)
check("文档引优先级原句",
      "Servo > IPO > MC_USER_TASK > 用户中断 > Main Scan" in DOC)
check("文档引 PTO 4 毫秒原句", "4 毫秒时钟周期同步运行" in DOC)
check("文档引不可中断", "不可中断" in DOC)
check("文档引按轴号由小到大", "按轴号由小到大的顺序" in DOC)
check("文档引连续三次", "连续三次" in DOC)
check("文档引每 50 次", "每 50 次的平均时间" in DOC)
check("文档引两个公式", "运动控制门槛" in DOC and "MC_USER_TASK 门槛" in DOC)
check("文档说清第二个门槛乘两次", "乘两次" in DOC)
check("文档说清只有两档有门槛", "两档" in DOC)
check("文档把建议表指给 res", "g2_motion_res_check.py" in DOC)
check("文档说清 PTO 也在 MC_USER_TASK 里解析", "不分 IRT 还是 PTO" in DOC)
check("文档说清中断低于运动任务", "用户中断也低于运动控制任务" in DOC)
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_motion_res_check.py", "g2_scan_stat_check.py",
                             "g2_res_diag_check.py", "scan_check.py")))
check("文档有 TK 表十行", all(f"| {c} |" in DOC for c in tk.CHECK_CODES))
check("文档里的码与 CHECK_CODES 一致",
      set(re.findall(r"\| (TK\d) \|", DOC)) == set(tk.CHECK_CODES))
check("文档九个二级标题", DOC.count("\n## ") == 9, str(DOC.count("\n## ")))
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档说清 >= 口径", "统一按 `>=` 判" in DOC)
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-task-mech.md").read_bytes().count(b"\r\n") > 100)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(tk.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
