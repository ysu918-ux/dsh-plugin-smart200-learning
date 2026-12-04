#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_res_diag_check.py —— 运动控制资源不足诊断核对的回归（纯离线）。

钉十四类事：

1. **这一页不给任何阈值**，所以十条判定全是证据链自洽性。
2. **两类非致命错误是文字名不是码**（`Motion 资源不足` / `MC_USER_TASK 运行超时`）。
3. **三类任务 Main / Motion / MC_USER_TASK**，只看 Main 判不了（RD9）。
4. **两个资源占比层级不同**，只填一个判不了（RD6）。
5. **判「是」要有证据**（RD1），**判「不是」也要有证据**（盲区）。
6. **CPU STOP 却说没有非致命错误**（RD2）。
7. **有反证却判「不是」**（RD5）。
8. **真因是同周期大量 MC 指令**，措施只写加占比治标（RD7）。
9. **措施写移出 MC_USER_TASK 却没扫它**（RD8）。
10. **判定顺序** RD0 → ... → RD9，一行只报第一处。
11. **`steps` 给五条诊断路径与四条措施**。
12. **不碰别的工具的活**：上限归 res、统计量归 scan_stat、错误码归 motion_check。
13. **BOUNDARY 不算盲区**，干净表能退 0。
14. **源码只读不写**，不联网、不碰设备。

跑法：python tests/test_g2_res_diag_check.py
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

import g2_res_diag_check as rd  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-res-diag.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_res_diag_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="resdiag_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "现象", "CPU 状态", "非致命错误", "扫描速率任务", "实际周期",
        "配置周期", "超时次数", "日志关键字", "运动控制占 CPU",
        "MC_USER_TASK 占比", "同周期 MC 指令数", "每周期持续触发", "结论", "措施"]
ORDER = ["seg", "symptom", "cpu", "err", "scan_task", "scan_actual",
         "scan_config", "timeout", "log_kw", "res_pct_cpu", "res_pct_mc",
         "mc_count", "every", "verdict", "action"]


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
            code = rd.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(RD\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = rd.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", symptom="轴全停", cpu="STOP", err="Motion 资源不足",
            scan_task="三个都有", scan_actual="4800", scan_config="2000",
            timeout="12", log_kw="资源不足", res_pct_cpu="75",
            res_pct_mc="60", mc_count="3", every="否", verdict="是",
            action="加占比")


def r(*args: str, **kw):
    """一条诊断行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四种现象", rd.SYMPTOMS == ("轴全停", "变慢", "报超时", "不确定"),
      str(rd.SYMPTOMS))
check("CPU 两态", rd.CPU_STATES == ("RUN", "STOP"), str(rd.CPU_STATES))
check("两类非致命错误名对", rd.ERR_RES == "Motion 资源不足"
      and rd.ERR_TMO == "MC_USER_TASK 运行超时")
check("三类任务", rd.TASKS == ("Main", "Motion", "MC_USER_TASK"), str(rd.TASKS))
check("日志两种关键字", "资源不足" in rd.LOGS and "超时" in rd.LOGS)
check("三种结论", rd.VERDICTS == ("是", "不是", "不确定"), str(rd.VERDICTS))
check("五类措施", set(rd.ACTIONS) == {"加占比", "优化程序", "移出 MC_USER_TASK",
                                      "序列化", "拆机", "没定"}, str(rd.ACTIONS))
check("十条码", len(rd.CHECK_CODES) == 10, str(rd.CHECK_CODES))
check("码是 RD0 到 RD9",
      rd.CHECK_CODES == tuple(f"RD{i}" for i in range(10)))
check("RD5 是 ERROR", rd.SEVERITY["RD5"] == "ERROR")
check("RD1 是 ERROR", rd.SEVERITY["RD1"] == "ERROR")
check("RD2 是 ERROR", rd.SEVERITY["RD2"] == "ERROR")
check("RD3 是 WARN", rd.SEVERITY["RD3"] == "WARN")
check("RD4 是 WARN", rd.SEVERITY["RD4"] == "WARN")
check("RD6 是 WARN", rd.SEVERITY["RD6"] == "WARN")
check("RD7 是 WARN", rd.SEVERITY["RD7"] == "WARN")
check("RD8 是 WARN", rd.SEVERITY["RD8"] == "WARN")
check("RD9 是 WARN", rd.SEVERITY["RD9"] == "WARN")
check("四条 ERROR 六条 WARN",
      sum(1 for c in rd.CHECK_CODES if rd.SEVERITY[c] == "ERROR") == 4)
check("BOUNDARY 九条", len(rd.BOUNDARY) == 9, str(len(rd.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      not any("盲区" in b for b in rd.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in rd.BOUNDARY))
check("BOUNDARY 点明官方不给阈值",
      any("不给任何阈值" in b for b in rd.BOUNDARY))
_c, _o = r()
check("输出里打出边界段", "边界：" in _o, _o[-200:])
check("输出里边界条数对得上", _o.count("  · ") >= 9, str(_o.count("  · ")))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("现象：轴全停", rd.parse_symptom("轴全停") == ("轴全停", None))
check("现象：都停了也认", rd.parse_symptom("都停了") == ("轴全停", None))
check("现象：不动了也认", rd.parse_symptom("不动了") == ("轴全停", None))
check("现象：变慢", rd.parse_symptom("变慢") == ("变慢", None))
check("现象：报超时", rd.parse_symptom("报超时") == ("报超时", None))
check("现象：不确定", rd.parse_symptom("不确定") == ("不确定", None))
check("现象：留空不报", rd.parse_symptom("") == (None, None))
check("现象：认不出报错", rd.parse_symptom("卡住了")[1] is not None)
check("CPU：RUN", rd.parse_cpu("RUN") == ("RUN", None))
check("CPU：运行也认", rd.parse_cpu("运行") == ("RUN", None))
check("CPU：STOP", rd.parse_cpu("STOP") == ("STOP", None))
check("CPU：停机也认", rd.parse_cpu("停机") == ("STOP", None))
check("CPU：没看", rd.parse_cpu("没看") == ("没看", None))
check("CPU：认不出报错", rd.parse_cpu("绿灯")[1] is not None)
check("错误：资源不足", rd.parse_err("Motion 资源不足") == (rd.ERR_RES, None))
check("错误：只写资源不足也认", rd.parse_err("资源不足") == (rd.ERR_RES, None))
check("错误：超时", rd.parse_err("MC_USER_TASK 运行超时") == (rd.ERR_TMO, None))
check("错误：只写超时也认", rd.parse_err("超时") == (rd.ERR_TMO, None))
check("错误：两个都有", rd.parse_err("两个都有") == ("两个都有", None))
check("错误：无", rd.parse_err("无") == ("无", None))
check("错误：没看", rd.parse_err("没看") == ("没看", None))
check("错误：认不出报错", rd.parse_err("轴报警")[1] is not None)
check("日志：资源不足", rd.parse_log("资源不足") == ("资源不足", None))
check("日志：超时", rd.parse_log("超时") == ("超时", None))
check("日志：两个都有", rd.parse_log("两个都有") == ("两个都有", None))
check("日志：无", rd.parse_log("无") == ("无", None))
check("日志：认不出报错", rd.parse_log("掉电")[1] is not None)
check("任务：Main", rd.parse_tasks("Main") == ({"Main"}, None))
check("任务：Motion", rd.parse_tasks("Motion") == ({"Motion"}, None))
check("任务：MC_USER_TASK",
      rd.parse_tasks("MC_USER_TASK") == ({"MC_USER_TASK"}, None))
check("任务：三个都有", rd.parse_tasks("三个都有") == (set(rd.TASKS), None))
check("任务：两个逗号隔开",
      rd.parse_tasks("Main,Motion") == ({"Main", "Motion"}, None))
check("任务：主循环也认", rd.parse_tasks("主循环") == ({"Main"}, None))
check("任务：认不出报错", rd.parse_tasks("OB1")[1] is not None)
check("结论：是", rd.parse_verdict("是") == ("是", None))
check("结论：不是", rd.parse_verdict("不是") == ("不是", None))
check("结论：排除也认", rd.parse_verdict("排除") == ("不是", None))
check("结论：认不出报错", rd.parse_verdict("大概")[1] is not None)
check("措施：加占比", rd.parse_action("加占比") == ({"加占比"}, None))
check("措施：移出", rd.parse_action("移出 MC_USER_TASK")
      == ({"移出 MC_USER_TASK"}, None))
check("措施：优化程序", rd.parse_action("优化程序") == ({"优化程序"}, None))
check("措施：序列化", rd.parse_action("序列化") == ({"序列化"}, None))
check("措施：拆机", rd.parse_action("拆机") == ({"拆机"}, None))
check("措施：没定", rd.parse_action("没定") == ({"没定"}, None))
check("措施：两个组合",
      rd.parse_action("优化程序,序列化") == ({"优化程序", "序列化"}, None))
check("措施：认不出报错", rd.parse_action("升级 CPU")[1] is not None)
check("数字：整数", rd.parse_num("4800") == (4800.0, None))
check("数字：小数", rd.parse_num("75.5") == (75.5, None))
check("数字：带单位也认", rd.parse_num("4800us") == (4800.0, None))
check("数字：留空不报", rd.parse_num("") == (None, None))
check("数字：非数字报错", rd.parse_num("很快")[1] is not None)
check("布尔：是", rd.parse_bool("是") is True)
check("布尔：否", rd.parse_bool("否") is False)
check("布尔：每周期", rd.parse_bool("每周期") is True)
check("布尔：留空", rd.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 干净行退 0
print("--- 3. 干净行退 0 ---")
c, o = r()
check("基准行干净退 0", c == 0, f"rc={c} {o[:200]}")
check("基准行无问题", codes(o) == set(), str(codes(o)))
c, o = r(err="两个都有", scan_task="Motion,MC_USER_TASK",
         res_pct_cpu="80", res_pct_mc="40", action="优化程序,序列化")
check("两个错误都填了且两个占比都有 -> 干净", c == 0, f"rc={c} {o[:200]}")
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="", res_pct_mc="",
         verdict="不是", scan_actual="1800", scan_config="2000", timeout="0")
check("判「不是」且有排除证据 -> 干净", c == 0, f"rc={c} {o[:200]}")
c, o = r(err=rd.ERR_TMO, scan_task="三个都有", action="移出 MC_USER_TASK",
         res_pct_cpu="70", res_pct_mc="90")
check("超时错误且扫了 MC_USER_TASK -> 干净", c == 0, f"rc={c} {o[:200]}")
c, o = r(scan_task="Main,Motion", action="优化程序")
check("扫了 Main 与 Motion -> 不报 RD9", "RD9" not in codes(o))
c, o = r(mc_count="", every="是", action="加占比")
check("没填指令条数就不判 RD7", "RD7" not in codes(o))
c, o = r(mc_count="3", every="否", action="加占比")
check("每周期触发填否就不判 RD7", "RD7" not in codes(o))
c, o = r(timeout="0", scan_actual="2000", scan_config="2000")
check("实际等于配置不算长于", c == 0, f"rc={c}")

# ---------------------------------------------------------------- 4. RD0
print("--- 4. RD0 认不出与填错 ---")
c, o = r(symptom="卡住了")
check("RD0 现象认不出", c == 1 and "RD0" in codes(o), f"rc={c} {codes(o)}")
check("RD0 现象提示列四种", "轴全停" in o and "不确定" in o)
c, o = r(cpu="绿灯")
check("RD0 CPU 状态认不出", "RD0" in codes(o))
c, o = r(err="轴报警")
check("RD0 错误名认不出", "RD0" in codes(o))
check("RD0 错误提示点两个官方名", "Motion 资源不足" in o and "运行超时" in o)
c, o = r(scan_task="OB1")
check("RD0 任务认不出", "RD0" in codes(o))
check("RD0 任务提示列三类", "Main" in o and "MC_USER_TASK" in o)
c, o = r(action="升级 CPU")
check("RD0 措施认不出", "RD0" in codes(o))
check("RD0 措施提示列五类", "加占比" in o and "拆机" in o)
c, o = r(verdict="大概")
check("RD0 结论认不出", "RD0" in codes(o))
c, o = r(log_kw="掉电")
check("RD0 日志关键字认不出", "RD0" in codes(o))
c, o = r(scan_actual="很快")
check("RD0 实际周期非数字", "RD0" in codes(o))
c, o = r(res_pct_cpu="很高")
check("RD0 占比非数字", "RD0" in codes(o))
c, o = r(mc_count="一堆")
check("RD0 指令条数非数字", "RD0" in codes(o))
c, o = r(timeout="几次")
check("RD0 超时次数非数字", "RD0" in codes(o))
c, o = r(symptom="卡住了", err="轴报警")
check("RD0 多处错只报第一处", o.count("[ERROR] RD0") == 1)
c, o = r(symptom="卡住了")
check("RD0 行不再判后面的码", "RD2" not in codes(o))

# ---------------------------------------------------------------- 5. RD1
print("--- 5. RD1 判是没有证据 ---")
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="", res_pct_mc="",
         verdict="是")
check("RD1 判是但三条证据全无", c == 1 and "RD1" in codes(o), f"rc={c}")
check("RD1 说清三条路径", "非致命错误" in o and "日志" in o and "资源占比" in o)
c, o = r(cpu="RUN", err="没看", log_kw="没看", res_pct_cpu="",
         res_pct_mc="", verdict="是")
check("RD1 三格都填没看也报", "RD1" in codes(o))
c, o = r(cpu="RUN", err="无", log_kw="资源不足", res_pct_cpu="",
         res_pct_mc="", verdict="是")
check("RD1 有日志就不报", "RD1" not in codes(o))
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="50",
         res_pct_mc="", verdict="是")
check("RD1 有占比就不报", "RD1" not in codes(o))
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="",
         res_pct_mc="50", verdict="是")
check("RD1 只有第二个占比也不报", "RD1" not in codes(o))
c, o = r(cpu="RUN", err=rd.ERR_RES, log_kw="无", res_pct_cpu="",
         res_pct_mc="", verdict="是")
check("RD1 有错误名就不报（转 RD3）", "RD1" not in codes(o)
      and "RD3" in codes(o))

# ---------------------------------------------------------------- 6. RD2
print("--- 6. RD2 CPU STOP 却说没有非致命错误 ---")
c, o = r(err="无")
check("RD2 CPU STOP 且错误填无", c == 1 and "RD2" in codes(o), f"rc={c}")
check("RD2 引官方第一步原句", "PLC -> 系统 -> CPU" in o)
check("RD2 点明「没去看，不是没有」", "没去看" in o)
c, o = r(err="没看")
check("RD2 CPU STOP 且错误填没看", "RD2" in codes(o))
c, o = r(cpu="RUN", err="无")
check("RD2 CPU 是 RUN 就不报", "RD2" not in codes(o))
c, o = r(err=rd.ERR_TMO)
check("RD2 有错误名就不报", "RD2" not in codes(o))

# ---------------------------------------------------------------- 7. RD3
print("--- 7. RD3 有资源不足却没占比 ---")
c, o = r(res_pct_cpu="", res_pct_mc="")
check("RD3 两个占比都没填", "RD3" in codes(o), str(codes(o)))
check("RD3 引系统块路径原句", "系统块 -> 运动控制" in o)
check("RD3 说清「知道不够不知道差多少」", "差多少" in o)
c, o = r(res_pct_cpu="75", res_pct_mc="")
check("RD3 填了一个就不报（转 RD6）", "RD3" not in codes(o)
      and "RD6" in codes(o))
c, o = r(err=rd.ERR_TMO, res_pct_cpu="", res_pct_mc="")
check("RD3 超时错误不套 RD3", "RD3" not in codes(o))

# ---------------------------------------------------------------- 8. RD4
print("--- 8. RD4 有超时却没扫 MC_USER_TASK ---")
c, o = r(err=rd.ERR_TMO, scan_task="Main")
check("RD4 超时错误但只扫 Main", "RD4" in codes(o), str(codes(o)))
check("RD4 说清「超时是结果」", "结果" in o)
c, o = r(err=rd.ERR_TMO, scan_task="Main,Motion")
check("RD4 扫了 Main 与 Motion 仍不报", "RD4" in codes(o))
c, o = r(err=rd.ERR_TMO, scan_task="MC_USER_TASK")
check("RD4 扫了 MC_USER_TASK 就不报", "RD4" not in codes(o))
c, o = r(err=rd.ERR_RES, scan_task="Main")
check("RD4 资源不足不套 RD4", "RD4" not in codes(o))

# ---------------------------------------------------------------- 9. RD5
print("--- 9. RD5 有反证却判不是 ---")
c, o = r(verdict="不是", scan_actual="4800", scan_config="2000", timeout="0")
check("RD5 实际长于配置却判不是", c == 1 and "RD5" in codes(o), f"rc={c}")
check("RD5 给出两个数字", "4800" in o and "2000" in o)
check("RD5 引官方原句", "显著长于配置的周期" in o)
c, o = r(verdict="不是", scan_actual="1800", scan_config="2000", timeout="12")
check("RD5 超时次数大于 0 也报", "RD5" in codes(o))
check("RD5 点明超时次数", "超时次数" in o)
c, o = r(verdict="不是", scan_actual="1800", scan_config="2000", timeout="0")
check("RD5 实际短且无超时不报", "RD5" not in codes(o))
c, o = r(verdict="是", scan_actual="4800", scan_config="2000")
check("RD5 判是不套 RD5", "RD5" not in codes(o))

# ---------------------------------------------------------------- 10. RD6
print("--- 10. RD6 只填一个占比 ---")
c, o = r(res_pct_mc="")
check("RD6 只有运动控制占 CPU", "RD6" in codes(o), str(codes(o)))
check("RD6 说清两个层级", "两个层级" in o)
c, o = r(res_pct_cpu="")
check("RD6 只有 MC_USER_TASK 占比", "RD6" in codes(o))
check("RD6 点明缺的是哪个", "MC_USER_TASK 占比" in o)
c, o = r(res_pct_cpu="", res_pct_mc="", err="无", log_kw="无", cpu="RUN")
check("RD6 两个都空不套 RD6", "RD6" not in codes(o))

# ---------------------------------------------------------------- 11. RD7
print("--- 11. RD7 只加占比 ---")
c, o = r(mc_count="3", every="是", action="加占比")
check("RD7 每周期触发且只加占比", "RD7" in codes(o), str(codes(o)))
check("RD7 引官方第 5 条诊断", "每个扫描周期都会触发大量 MC 指令" in o)
check("RD7 说清「阈值推高」", "阈值" in o)
c, o = r(mc_count="3", every="是", action="加占比,优化程序")
check("RD7 措施里带优化就不报", "RD7" not in codes(o))
c, o = r(mc_count="3", every="否", action="加占比")
check("RD7 不是每周期触发就不报", "RD7" not in codes(o))
c, o = r(mc_count="", every="是", action="加占比")
check("RD7 没填条数就不报", "RD7" not in codes(o))
c, o = r(mc_count="0", every="是", action="加占比")
check("RD7 条数为 0 就不报", "RD7" not in codes(o))

# ---------------------------------------------------------------- 12. RD8
print("--- 12. RD8 移出却没扫 ---")
c, o = r(scan_task="Main", action="移出 MC_USER_TASK")
check("RD8 措施写移出但没扫", "RD8" in codes(o), str(codes(o)))
check("RD8 说清「判不了移出多少」", "移出多少" in o)
c, o = r(scan_task="Main,Motion", action="移出 MC_USER_TASK")
check("RD8 没扫 MC_USER_TASK 仍报", "RD8" in codes(o))
c, o = r(scan_task="三个都有", action="移出 MC_USER_TASK")
check("RD8 扫了就不报", "RD8" not in codes(o))
c, o = r(scan_task="Main", action="优化程序")
check("RD8 措施不含移出不报", "RD8" not in codes(o))

# ---------------------------------------------------------------- 13. RD9
print("--- 13. RD9 只扫 Main ---")
c, o = r(scan_task="Main", action="优化程序")
check("RD9 只扫 Main", "RD9" in codes(o), str(codes(o)))
check("RD9 引官方三类任务原句", "Main, Motion, MC_USER_TASK" in o)
c, o = r(scan_task="Main,Motion", action="优化程序")
check("RD9 扫了 Motion 就不报", "RD9" not in codes(o))
c, o = r(scan_task="MC_USER_TASK", action="优化程序")
check("RD9 扫了 MC_USER_TASK 就不报", "RD9" not in codes(o))
c, o = r(scan_task="三个都有")
check("RD9 三个都有不报", "RD9" not in codes(o))
c, o = r(scan_task="没看", action="优化程序")
check("RD9 没看不报（落盲区口径）", "RD9" not in codes(o))

# ---------------------------------------------------------------- 14. 顺序
print("--- 14. 判定顺序 ---")
c, o = r(cpu="STOP", err="无", res_pct_cpu="", res_pct_mc="")
check("顺序：RD2 先于 RD3", codes(o) == {"RD2"}, str(codes(o)))
c, o = r(err=rd.ERR_RES, res_pct_cpu="", res_pct_mc="", verdict="不是",
         scan_actual="4800")
check("顺序：RD3 先于 RD5", codes(o) == {"RD3"}, str(codes(o)))
c, o = r(err=rd.ERR_TMO, scan_task="Main", res_pct_cpu="", res_pct_mc="")
check("顺序：RD3 不套超时，落到 RD4", codes(o) == {"RD4"}, str(codes(o)))
c, o = r(res_pct_mc="", verdict="不是", scan_actual="4800")
check("顺序：RD5 先于 RD6", codes(o) == {"RD5"}, str(codes(o)))
c, o = r(res_pct_mc="", mc_count="3", every="是", action="加占比")
check("顺序：RD6 先于 RD7", codes(o) == {"RD6"}, str(codes(o)))
c, o = r(scan_task="Main", action="移出 MC_USER_TASK")
check("顺序：RD8 先于 RD9", codes(o) == {"RD8"}, str(codes(o)))
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="",
         res_pct_mc="", verdict="是")
check("顺序：RD1 先于 RD3", codes(o) == {"RD1"}, str(codes(o)))
c, o = r(cpu="STOP", err="无", log_kw="无", res_pct_cpu="",
         res_pct_mc="", verdict="是")
check("顺序：RD1 先于 RD2 且只报一条", codes(o) == {"RD1"}, str(codes(o)))

# ---------------------------------------------------------------- 15. 盲区
print("--- 15. 盲区退 2 ---")
c, o = r(symptom="")
check("缺现象退 2", c == 2, f"rc={c}")
check("缺现象说清原因", "没填现象" in o)
c, o = r(cpu="")
check("缺 CPU 状态退 2", c == 2)
check("缺 CPU 说清官方第一步", "官方第一步" in o)
c, o = r(err="")
check("缺非致命错误退 2", c == 2)
check("缺错误说清是诊断入口", "诊断入口" in o)
c, o = r(verdict="")
check("缺结论退 2", c == 2)
c, o = r(action="")
check("缺措施退 2", c == 2)
c, o = r(symptom="", cpu="", err="")
check("多处缺时条数对得上", c == 2 and o.count("·") >= 3, o[:200])
c, o = r(cpu="RUN", err="没看", log_kw="没看", res_pct_cpu="",
         res_pct_mc="", verdict="不是", scan_actual="1500", scan_config="2000",
         timeout="0")
check("判不是却没查退 2", c == 2, f"rc={c}")
check("判不是没证据说清「排除也要证据」", "排除也要证据" in o)
c, o = r(cpu="RUN", err="无", log_kw="无", res_pct_cpu="", res_pct_mc="",
         verdict="不是", scan_actual="1500", scan_config="2000", timeout="0")
check("判不是但查了（填无）不落盲区", c == 0, f"rc={c} {o[:200]}")
c, o = run(table())
check("只有表头退 3", c == 3)
check("只有表头给提示", "只有表头" in o)

# ---------------------------------------------------------------- 16. map / steps / demo
print("--- 16. map / steps / demo ---")
c, o = call("map")
check("map 退 0", c == 0)
check("map 有官方编号", "materialaggregation_5681" in o)
check("map 引后果原句", "会导致 CPU STOP，轴停止运动" in o)
check("map 列两类错误", "Motion 资源不足" in o and "MC_USER_TASK 运行超时" in o)
check("map 列三类任务", "Main" in o and "Motion" in o and "MC_USER_TASK" in o)
check("map 列两个占比", "运动控制任务所占用的 CPU 资源比例" in o)
check("map 点明不是错误码", "不是错误码" in o)
check("map 列十条码", all(x in o for x in rd.CHECK_CODES))
check("map 说清不给阈值", "不给任何阈值" in o)
check("map 指向四个相邻工具",
      all(x in o for x in ("g2_motion_res_check.py", "g2_scan_stat_check.py",
                           "scan_check.py", "motion_check.py")))
check("map 里没有 markdown 粗体", "**" not in o)
c, o = call("steps")
check("steps 退 0", c == 0)
check("steps 列五条诊断", o.count("   在哪看：") >= 5, str(o.count("在哪看")))
check("steps 第一条是 CPU 非致命错误", "1. CPU 非致命错误" in o)
check("steps 第五条是 POU 触发密度", "5. POU 里的 MC 指令触发密度" in o)
check("steps 列四条措施", "A. 增加运动控制任务的资源占比" in o
      and "D. 分阶段实施" in o)
check("steps 优化程序五个子项", o.count("   · ") >= 5)
check("steps 引官方代价原句", "增加硬件成本和系统复杂性" in o)
check("steps 里没有 markdown 粗体", "**" not in o)
c, o = call("demo")
check("demo 退 0", c == 0)
demo_rows = list(csv.reader(io.StringIO(o)))
check("demo 有表头加二十行", len(demo_rows) == 21, str(len(demo_rows)))
check("demo 十五列", len(demo_rows[0]) == 15, str(len(demo_rows[0])))
c, o = run(o)
check("demo 本身退 1", c == 1, f"rc={c}")
dc = codes(o)
check("demo 覆盖全部十个码", dc == set(rd.CHECK_CODES), str(dc))
check("demo 里没有裸 None", not re.search(r"(?<![A-Za-z])None", o))
check("demo 盲区非空", "没查出问题但有盲区" in o)

# ---------------------------------------------------------------- 17. 读表
print("--- 17. 读表 ---")
_n[0] += 1
p = TMP / f"g{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = rd.main(["check", str(p)])
check("GBK 文件读得出", rc == 0, f"rc={rc}")
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text("", encoding="utf-8")
c, o = run("")
check("空文件退 3", c == 3)
check("空文件给提示", "没有内容" in o)
c, o = run("\n\n\n")
check("只有空行退 3", c == 3)
c, o = run("段号,现象\n1,轴全停\n")
check("表头缺列退 3", c == 3)
check("表头缺列点出缺哪些", "缺列" in o)
c, o = run("\n" + table(row(**BASE)) + "\n")
check("前后空行不影响", c == 0, f"rc={c}")
alias = ["序号", "表现", "CPU状态", "错误", "任务", "实际执行时间", "配置的周期",
         "超时计数", "日志关键词", "运动控制占比", "MC_USER_TASK 占运动控制",
         "指令条数", "每周期触发", "判断", "处理"]
m = dict(BASE)
vals = [m[k] for k in ORDER]
buf = io.StringIO()
csv.writer(buf, lineterminator="").writerow(vals)
c, o = run("\n".join([",".join(alias), buf.getvalue()]) + "\n")
check("列名别名都认", c == 0, f"rc={c} {o[:200]}")
segl = row(**{**BASE, "seg": ""})
c, o = run(table(segl))
check("段号留空用行号", c == 0, f"rc={c}")
check("段号留空时报第 1 行", "第 1 行" in o or c == 0)
c, o = run(table(row(**{**BASE, "action": "优化程序,序列化"})))
check("措施带逗号不错列", c == 0, f"rc={c} {o[:200]}")
c, o = run(table(row(**{**BASE, "scan_task": "Main,Motion"}),
                 row(**{**BASE, "seg": "2", "scan_task": "MC_USER_TASK",
                        "action": "优化程序"})))
check("多行各自独立判", c == 0, f"rc={c}")
c, o = run(table(row(**{**BASE, "verdict": "大概"}),
                 row(**{**BASE, "seg": "2", "symptom": "卡住了"})))
check("多行两处错报两条", o.count("[ERROR] RD0") == 2, str(o.count("RD0")))

# ---------------------------------------------------------------- 18. --json
print("--- 18. --json ---")
c, o = r("--json", symptom="卡住了")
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
    check("JSON 里码带严重度", j["codes"].get("RD5") == "ERROR")
c, o = r("--json")
check("干净行 JSON findings 为空", json.loads(o)["findings"] == [])
c, o = r("--json", cpu="")
check("盲区行 JSON blind 非空", len(json.loads(o)["blind"]) >= 1)

# ---------------------------------------------------------------- 19. 源码安全
print("--- 19. 源码安全 ---")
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

# ---------------------------------------------------------------- 20. 文档
print("--- 20. 文档 ---")
check("文档引官方编号", "materialaggregation_5681" in DOC)
check("文档引后果原句", "会导致 CPU STOP，轴停止运动" in DOC)
check("文档引两个错误名", "Motion 资源不足" in DOC
      and "MC_USER_TASK 运行超时" in DOC)
check("文档引三类任务原句", "运动控制任务（Main, Motion, MC_USER_TASK）" in DOC)
check("文档引两个占比原句",
      "运动控制任务所占用的 CPU 资源比例" in DOC
      and "MC_USER_TASK 占用运动控制的资源比例" in DOC)
check("文档引第 5 条诊断原句", "持续同时触发" in DOC)
check("文档引「之一」限定", "最直接且通常最有效的解决方案之一" in DOC)
check("文档引拆机代价原句", "增加硬件成本" in DOC)
check("文档引「直接访问数据块」原句", "直接访问数据块（DB）" in DOC)
check("文档说清不给阈值", "没有" in DOC and "资源占比多少算不足" in DOC)
check("文档点明文字名不是码", "文字名，不是错误码" in DOC)
check("文档说清「没看」与「无」不同", "「没看」与「无」" in DOC)
check("文档说清 RD1 与盲区对称", "对称" in DOC)
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_motion_res_check.py", "g2_scan_stat_check.py",
                             "scan_check.py", "motion_check.py")))
check("文档有 RD 表十行", all(f"| {c} |" in DOC for c in rd.CHECK_CODES))
check("文档里的码与 CHECK_CODES 一致",
      set(re.findall(r"\| (RD\d) \|", DOC)) == set(rd.CHECK_CODES))
check("文档说清 RD5 与 U4 同口径", "U4" in DOC)
check("文档十一个二级标题", DOC.count("\n## ") == 11, str(DOC.count("\n## ")))
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-res-diag.md").read_bytes().count(b"\r\n") > 100)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(rd.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
