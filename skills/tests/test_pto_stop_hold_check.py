#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pto_stop_hold_check.py —— PTO 停止、再启动与断电保持核对的回归（纯离线）。

钉十二类事：

1. 常量：两档固件、四种期望停止、三条停止方式（STP 与 PLS 互斥）、四种 STP 响应、
   五种滤波（含最小值 0.2 μs）、四种断电、五种间隔、五种延迟做法（含 16#05）、
   三种期望保持、五种保持区数量、四种是否在范围、四种首周期、四种装载、三种结论、
   十一条码与十 ERROR 一 WARN 的分布、十一条 BOUNDARY、十六列别名齐全。
2. 解析：固件（`2.1.3` 读成 V2.1 不是 2.13、`V3.0` 归 V2.2 及以后）、期望停止
   （`不立即` 不被 `立即` 吃掉）、停止方式（`没配 STP` 归没配、同时填两个认不出）、
   STP 响应（布尔先判否）、滤波（`没改` 不被 `改成` 吃掉）、断电（`没重启` 归没断）、
   间隔（`不到一个周期` 不被 `一个周期` 吃掉）、延迟做法（`没用定时中断` 归没用）、
   期望保持（`不要` 不被 `要` 吃掉）、保持区（`没设两个` 归没设）、范围（`不在` 不被
   `在` 吃掉）、首周期（`没有` 不被 `有` 吃掉）、装载（`没用 DONE` 归上电就装）、结论。
3. 逐码：PH0~PH10 每条单独命中一次，并核对文案引的官方原话。
4. 三条前提串联：响应对了滤波没改照样报 PH3；滤波改了没断电报 PH4；三个都做对才干净。
5. 版本门槛两档：V2.1 及更早 + 立即报 PH5、+ 不到一个周期报 PH6；V2.2 及以后同样
   填法都不报。
6. 判定顺序 PH0 → PH1 → … → PH10，一行只报第一处。
7. 盲区：逐列「不确定」、版本门槛判不了、三种自相矛盾（PLS 路径却填 STP 的两项、
   没配却填了间隔、要保位置却填不适用）。
8. 不适用不误报：PLS 路径把 STP 两项填不适用、不要保位置把保持四项填不适用，
   都退 0。
9. 输出：干净表退 0、盲区表退 2、有问题退 1、ERROR 排在 WARN 前（WARN 行放前面验）、
   `--json` 与 `--map` 可用。
10. demo 44 行覆盖全部十一个码、十六条问题、二十条盲区。
11. 读表、文档一致、只读。

跑法：python tests/test_pto_stop_hold_check.py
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

import pto_stop_hold_check as ph_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "pto-stop-hold.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "pto_stop_hold_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="phchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "CPU 固件版本", "期望停止效果", "实际停止方式",
        "STP 响应设成立即停止没有", "STP 输入滤波时间", "改滤波后断过电没有",
        "停止到再启动的间隔", "再启动的延迟做法", "期望断电后保持位置",
        "设了几个断电保持区", "保持区在系统块保持范围内",
        "第一扫描周期传了当前位置没有", "装载用什么触发", "结论", "备注"]
ORDER = ["seg", "fw", "wantstop", "stopway", "stpresp", "filter", "powercycle",
         "gap", "delaymethod", "wanthold", "zones", "inrange", "firstscan",
         "load", "verdict", "note"]

BASE = dict(fw="V2.2 及以后", wantstop="立即停止", stopway="STP 定位",
            stpresp="是", filter="0.2 微秒", powercycle="断过", gap="立即",
            delaymethod="不适用", wanthold="不要", zones="不适用",
            inrange="不适用", firstscan="不适用", load="不适用",
            verdict="正常", note="")


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def rl(**kw) -> str:
    """干净基线 + 覆盖，避免 **BASE 与关键字重复。"""
    m = dict(BASE)
    m.update(kw)
    return row(**m)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ph_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(PH\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ph_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("两个固件档", ph_chk.FWS == ("V2.1 及更早", "V2.2 及以后", "不确定"),
      str(ph_chk.FWS))
check("需要延迟的是 V2.1 及更早", ph_chk.FW_NEEDS_DELAY == "V2.1 及更早")
check("需要延迟的档在 FWS 里", ph_chk.FW_NEEDS_DELAY in ph_chk.FWS)
check("四种期望停止", len(ph_chk.WANT_STOPS) == 4, str(ph_chk.WANT_STOPS))
check("三条停止方式", len(ph_chk.STOP_WAYS) == 4, str(ph_chk.STOP_WAYS))
check("STP 与 PLS 是两条互斥的路",
      "STP 定位" in ph_chk.STOP_WAYS and "PLS 禁止 PTO" in ph_chk.STOP_WAYS
      and "没配" in ph_chk.STOP_WAYS)
check("四种 STP 响应", len(ph_chk.STP_RESPONSES) == 4)
check("五种滤波", len(ph_chk.FILTERS) == 5, str(ph_chk.FILTERS))
check("滤波最小值是 0.2", ph_chk.MIN_FILTER_US == 0.2)
check("过渡期是 12.8 ms", ph_chk.FILTER_SETTLE_MS == 12.8)
check("四种断电", len(ph_chk.POWERCYCLES) == 4)
check("五种间隔", len(ph_chk.GAPS) == 5, str(ph_chk.GAPS))
check("五种延迟做法", len(ph_chk.DELAY_METHODS) == 5, str(ph_chk.DELAY_METHODS))
check("非致命错误码是 16#05", ph_chk.ERROR_CODE_NONFATAL == "16#05")
check("三种期望保持", len(ph_chk.WANT_HOLDS) == 3)
check("五种保持区数量", len(ph_chk.ZONES) == 5, str(ph_chk.ZONES))
check("四种是否在范围", len(ph_chk.IN_RANGES) == 4)
check("四种首周期", len(ph_chk.FIRST_SCANS) == 4)
check("四种装载", len(ph_chk.LOADS) == 4)
check("三种结论", len(ph_chk.VERDICTS) == 3)
check("十一条码", len(ph_chk.CHECK_CODES) == 11, str(ph_chk.CHECK_CODES))
check("码号是 PH0 到 PH10",
      ph_chk.CHECK_CODES == tuple(f"PH{i}" for i in range(11)))
check("一条 WARN", [c for c in ph_chk.CHECK_CODES
                    if ph_chk.SEVERITY[c] == "WARN"] == ["PH4"],
      str({c: ph_chk.SEVERITY[c] for c in ph_chk.CHECK_CODES}))
check("十条 ERROR", sum(1 for c in ph_chk.CHECK_CODES
                        if ph_chk.SEVERITY[c] == "ERROR") == 10)
check("严重度排序 ERROR 在前",
      ph_chk.SEVERITY_ORDER["ERROR"] < ph_chk.SEVERITY_ORDER["WARN"])
check("十一条边界", len(ph_chk.BOUNDARY) == 11, str(len(ph_chk.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in ph_chk.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in ph_chk.BOUNDARY))
check("十六列别名", len(ph_chk.COL_ALIAS) == 16, str(len(ph_chk.COL_ALIAS)))
check("每个码都有说明",
      all(c in ph_chk._CODE_DESC for c in ph_chk.CHECK_CODES))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十一行",
      all(f"| {c} |" in DOC for c in ph_chk.CHECK_CODES))

# ================================================================ 2 解析
P = ph_chk
check("固件：V2.1 及更早", P.parse_fw("V2.1 及更早")[0] == "V2.1 及更早")
check("固件：V2.1", P.parse_fw("V2.1")[0] == "V2.1 及更早")
check("固件：2.0", P.parse_fw("2.0")[0] == "V2.1 及更早")
check("固件：2.1.3 读成 V2.1 不是 2.13",
      P.parse_fw("2.1.3 测试版")[0] == "V2.1 及更早")
check("固件：V2.2 及以后", P.parse_fw("V2.2 及以后")[0] == "V2.2 及以后")
check("固件：V2.2", P.parse_fw("V2.2")[0] == "V2.2 及以后")
check("固件：V2.7", P.parse_fw("V2.7")[0] == "V2.2 及以后")
check("固件：2.3", P.parse_fw("2.3")[0] == "V2.2 及以后")
check("固件：V3.0 归 V2.2 及以后", P.parse_fw("V3.0")[0] == "V2.2 及以后")
check("固件：V3.3 归 V2.2 及以后", P.parse_fw("V3.3")[0] == "V2.2 及以后")
check("固件：不确定", P.parse_fw("不确定")[0] == "不确定")
check("固件：留空", P.parse_fw("") == (None, None))
check("固件：最新版认不出", P.parse_fw("最新版")[1] is not None)

check("期望停止：立即停止", P.parse_wantstop("立即停止")[0] == "立即停止")
check("期望停止：减速停止", P.parse_wantstop("减速停止")[0] == "减速停止")
check("期望停止：不关心", P.parse_wantstop("不关心")[0] == "不关心")
check("期望停止：无所谓", P.parse_wantstop("无所谓")[0] == "不关心")
check("期望停止：不立即不被立即吃掉",
      P.parse_wantstop("不立即，慢慢停")[0] == "减速停止")
check("期望停止：不减速归立即", P.parse_wantstop("不减速，立即停")[0] == "立即停止")
check("期望停止：不确定", P.parse_wantstop("不确定")[0] == "不确定")
check("期望停止：乱写认不出", P.parse_wantstop("看情况")[1] is not None)

check("停止方式：STP 定位", P.parse_stopway("STP 定位")[0] == "STP 定位")
check("停止方式：PLS 禁止 PTO",
      P.parse_stopway("PLS 禁止 PTO")[0] == "PLS 禁止 PTO")
check("停止方式：没配", P.parse_stopway("没配")[0] == "没配")
check("停止方式：配了 STP 归 STP 定位",
      P.parse_stopway("配了 STP")[0] == "STP 定位")
check("停止方式：没配 STP 归没配",
      P.parse_stopway("没配 STP，也没用 PLS")[0] == "没配")
check("停止方式：同时填两个认不出", P.parse_stopway("STP 和 PLS 都用了")[1]
      is not None)
check("停止方式：不确定", P.parse_stopway("不确定")[0] == "不确定")

check("STP 响应：是", P.parse_stpresp("是")[0] == "是")
check("STP 响应：设了立即停止", P.parse_stpresp("设了立即停止")[0] == "是")
check("STP 响应：否", P.parse_stpresp("否")[0] == "否")
check("STP 响应：没设归否", P.parse_stpresp("没设")[0] == "否")
check("STP 响应：不是立即归否", P.parse_stpresp("不是立即")[0] == "否")
check("STP 响应：不适用", P.parse_stpresp("不适用")[0] == "不适用")
check("STP 响应：不确定", P.parse_stpresp("不确定")[0] == "不确定")

check("滤波：0.2 微秒", P.parse_filter("0.2 微秒")[0] == "0.2 微秒")
check("滤波：0.2", P.parse_filter("0.2")[0] == "0.2 微秒")
check("滤波：没改", P.parse_filter("没改")[0] == "没改")
check("滤波：默认归没改", P.parse_filter("默认 6.4 ms")[0] == "没改")
check("滤波：改成了 0.1 归其它值",
      P.parse_filter("改成了 0.1 微秒")[0] == "其它值")
check("滤波：其它值", P.parse_filter("其它值")[0] == "其它值")
check("滤波：不适用", P.parse_filter("不适用")[0] == "不适用")
check("滤波：不确定", P.parse_filter("不确定")[0] == "不确定")

check("断电：断过", P.parse_powercycle("断过")[0] == "断过")
check("断电：没断", P.parse_powercycle("没断")[0] == "没断")
check("断电：没重启归没断", P.parse_powercycle("没重启")[0] == "没断")
check("断电：没重新上电归没断", P.parse_powercycle("没重新上电")[0] == "没断")
check("断电：重新上电归断过", P.parse_powercycle("重新上电了")[0] == "断过")
check("断电：不确定", P.parse_powercycle("不确定")[0] == "不确定")

check("间隔：立即", P.parse_gap("立即")[0] == "立即")
check("间隔：够一个周期", P.parse_gap("够一个周期")[0] == "够一个周期")
check("间隔：不到一个周期",
      P.parse_gap("不到一个周期")[0] == "不到一个周期")
check("间隔：没等够不被够吃掉", P.parse_gap("没等够")[0] == "不到一个周期")
check("间隔：不适用", P.parse_gap("不适用")[0] == "不适用")
check("间隔：不确定", P.parse_gap("不确定")[0] == "不确定")

check("延迟做法：定时中断", P.parse_delaymethod("定时中断")[0] == "定时中断")
check("延迟做法：SMB34 归定时中断",
      P.parse_delaymethod("SMB34 = 10")[0] == "定时中断")
check("延迟做法：空闲位法", P.parse_delaymethod("空闲位法")[0] == "空闲位法")
check("延迟做法：SM66.7 归空闲位法",
      P.parse_delaymethod("看 SM66.7")[0] == "空闲位法")
check("延迟做法：SM4.3 归空闲位法",
      P.parse_delaymethod("SM4.3 与 16#05")[0] == "空闲位法")
check("延迟做法：没用", P.parse_delaymethod("没用")[0] == "没用")
check("延迟做法：没用定时中断归没用",
      P.parse_delaymethod("没用定时中断")[0] == "没用")
check("延迟做法：不确定", P.parse_delaymethod("不确定")[0] == "不确定")

check("期望保持：要", P.parse_wanthold("要")[0] == "要")
check("期望保持：不要", P.parse_wanthold("不要")[0] == "不要")
check("期望保持：不保持归不要", P.parse_wanthold("不保持")[0] == "不要")
check("期望保持：不需要归不要", P.parse_wanthold("不需要")[0] == "不要")
check("期望保持：不确定", P.parse_wanthold("不确定")[0] == "不确定")

check("保持区：两个", P.parse_zones("两个")[0] == "两个")
check("保持区：一个", P.parse_zones("一个")[0] == "一个")
check("保持区：没设", P.parse_zones("没设")[0] == "没设")
check("保持区：没设两个归没设", P.parse_zones("没设两个")[0] == "没设")
check("保持区：不适用", P.parse_zones("不适用")[0] == "不适用")
check("保持区：不确定", P.parse_zones("不确定")[0] == "不确定")

check("范围：是", P.parse_inrange("是")[0] == "是")
check("范围：否", P.parse_inrange("否")[0] == "否")
check("范围：不在归否", P.parse_inrange("不在范围内")[0] == "否")
check("范围：覆盖归是", P.parse_inrange("覆盖到了")[0] == "是")
check("范围：不确定", P.parse_inrange("不确定")[0] == "不确定")

check("首周期：有", P.parse_firstscan("有")[0] == "有")
check("首周期：没", P.parse_firstscan("没")[0] == "没")
check("首周期：没有归没", P.parse_firstscan("没有")[0] == "没")
check("首周期：传了归有", P.parse_firstscan("传了")[0] == "有")
check("首周期：不适用", P.parse_firstscan("不适用")[0] == "不适用")

check("装载：初始化 DONE", P.parse_load("初始化 DONE")[0] == "初始化 DONE")
check("装载：DONE 归初始化", P.parse_load("DONE 位")[0] == "初始化 DONE")
check("装载：上电就装", P.parse_load("上电就装")[0] == "上电就装")
check("装载：没用 DONE 归上电就装", P.parse_load("没用 DONE")[0] == "上电就装")
check("装载：不确定", P.parse_load("不确定")[0] == "不确定")

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：无风险归正常", P.parse_verdict("无风险")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：异常归有风险", P.parse_verdict("异常")[0] == "有风险")
check("结论：不确定", P.parse_verdict("不确定")[0] == "不确定")

# ================================================================ 3 逐码
c, o = run(table(rl(seg=1, stopway="没配", stpresp="不适用", filter="不适用",
                    powercycle="不适用", gap="不适用")))
check("PH1 命中", codes(o) == {"PH1"}, str(codes(o)))
check("PH1 是 ERROR", "[ERROR] PH1" in o)
check("PH1 引两条路的原话",
      "可启用 STP 定位，立即停止脉冲串输出" in line_of(o, "PH1")
      and "禁止 PTO 操作，可立即停止脉冲串输出" in line_of(o, "PH1"))

c, o = run(table(rl(seg=1, stpresp="否")))
check("PH2 命中", codes(o) == {"PH2"}, str(codes(o)))
check("PH2 引官方原话",
      "选择响应为『立即停止』" in line_of(o, "PH2"))

c, o = run(table(rl(seg=1, filter="没改", powercycle="不适用")))
check("PH3 命中（没改）", codes(o) == {"PH3"}, str(codes(o)))
check("PH3 引 0.2 μs 原话",
      "输入滤波时间为最小值 0.2 μs" in line_of(o, "PH3"))
c, o = run(table(rl(seg=1, filter="其它值", powercycle="不适用")))
check("PH3 命中（其它值）", codes(o) == {"PH3"}, str(codes(o)))

c, o = run(table(rl(seg=1, powercycle="没断")))
check("PH4 命中", codes(o) == {"PH4"}, str(codes(o)))
check("PH4 是 WARN", "[WARN] PH4" in o)
check("PH4 引断电重启原话",
      "必须关闭 CPU 电源后再开启" in line_of(o, "PH4"))
check("PH4 带上 12.8 ms 的风险",
      "12.8 ms" in line_of(o, "PH4"))

c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="立即")))
check("PH5 命中", codes(o) == {"PH5"}, str(codes(o)))
check("PH5 引 V2.2 原话",
      "V2.2固件的CPU PTO停止后可以立即再次启动" in line_of(o, "PH5"))
check("PH5 也引 V2.1 的必须延迟",
      "必须要有时间延迟" in line_of(o, "PH5"))

c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="不到一个周期")))
check("PH6 命中", codes(o) == {"PH6"}, str(codes(o)))
check("PH6 引 Tdelay",
      "Tdelay = 1 / Fmax" in line_of(o, "PH6"))
check("PH6 带上低频那句",
      "PTO 频率越小" in line_of(o, "PH6"))

c, o = run(table(rl(seg=1, wanthold="要", zones="没设")))
check("PH7 命中（没设）", codes(o) == {"PH7"}, str(codes(o)))
check("PH7 引两个区的原话",
      "设置两个个断电保持区域：VD1000、VD1004" in line_of(o, "PH7"))
c, o = run(table(rl(seg=1, wanthold="要", zones="一个")))
check("PH7 命中（一个）", codes(o) == {"PH7"}, str(codes(o)))

c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="否")))
check("PH8 命中", codes(o) == {"PH8"}, str(codes(o)))

c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="没")))
check("PH9 命中", codes(o) == {"PH9"}, str(codes(o)))
check("PH9 引第一个扫描周期原话",
      "在第一个扫面周期内传送到保持位置" in line_of(o, "PH9"))
check("PH9 也引复位为 0 那句",
      "当前位置会复位为0" in line_of(o, "PH9"))

c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="有", load="上电就装")))
check("PH10 命中", codes(o) == {"PH10"}, str(codes(o)))
check("PH10 引 DONE 位原话",
      "DONE位来触发修改位置指令" in line_of(o, "PH10"))

c, o = run(table(rl(seg=1, fw="最新版")))
check("PH0 命中（固件）", codes(o) == {"PH0"}, str(codes(o)))
c, o = run(table(rl(seg=1, stopway="两种都用了")))
check("PH0 命中（停止方式）", codes(o) == {"PH0"}, str(codes(o)))
c, o = run(table(rl(seg=1, verdict="看情况")))
check("PH0 命中（结论）", codes(o) == {"PH0"}, str(codes(o)))
c, o = run(table(rl(seg=1, filter="很长")))
check("PH0 命中（滤波）", codes(o) == {"PH0"}, str(codes(o)))
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="有", load="不知道放哪")))
check("PH0 命中（装载）", codes(o) == {"PH0"}, str(codes(o)))

# ================================================================ 4 三条前提串联
c, o = run(table(rl(seg=1, wantstop="减速停止", stpresp="否")))
check("减速停止不判 STP 响应", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, wantstop="减速停止", filter="没改",
                    powercycle="不适用")))
check("减速停止不判滤波", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, wantstop="不关心", stopway="PLS 禁止 PTO",
                    stpresp="不适用", filter="不适用",
                    powercycle="不适用", gap="不适用")))
check("不关心停止效果时 PLS 路径干净", c == 0 and codes(o) == set(),
      f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, stopway="PLS 禁止 PTO", stpresp="不适用",
                    filter="不适用", powercycle="不适用", gap="不适用")))
check("PLS 路径要立即停也干净", c == 0, f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="有", load="初始化 DONE")))
check("保持三步都做对就干净", c == 0 and codes(o) == set(),
      f"{c} {codes(o)}")
c, o = run(table(rl(seg=1, wanthold="不要", zones="两个", inrange="否")))
check("不要保持时多设了区不报", codes(o) == set(), str(codes(o)))

# ================================================================ 5 版本门槛
c, o = run(table(rl(seg=1, fw="V2.2 及以后", gap="立即")))
check("V2.2 立即再启动不报", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, fw="V2.7", gap="不到一个周期",
                    delaymethod="定时中断")))
check("V2.7 等得不够也不报", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, fw="V3.0", gap="立即")))
check("V3.0 立即再启动不报", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="够一个周期",
                    delaymethod="定时中断")))
check("V2.1 等够了不报", codes(o) == set(), str(codes(o)))
c, o = run(table(rl(seg=1, fw="2.1.3 测试版", gap="够一个周期",
                    delaymethod="定时中断")))
check("2.1.3 按 V2.1 判但等够了不报", codes(o) == set(), str(codes(o)))

# ================================================================ 6 判定顺序
c, o = run(table(rl(seg=1, stopway="没配", stpresp="否", filter="没改")))
check("PH1 压 PH2 / PH3", codes(o) == {"PH1"}, str(codes(o)))
c, o = run(table(rl(seg=1, stpresp="否", filter="没改")))
check("PH2 压 PH3", codes(o) == {"PH2"}, str(codes(o)))
c, o = run(table(rl(seg=1, filter="没改", powercycle="没断")))
check("PH3 压 PH4", codes(o) == {"PH3"}, str(codes(o)))
c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="立即", wanthold="要",
                    zones="没设")))
check("PH5 压 PH7", codes(o) == {"PH5"}, str(codes(o)))
c, o = run(table(rl(seg=1, wanthold="要", zones="没设", inrange="否",
                    firstscan="没")))
check("PH7 压 PH8 / PH9", codes(o) == {"PH7"}, str(codes(o)))
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="否",
                    firstscan="没")))
check("PH8 压 PH9", codes(o) == {"PH8"}, str(codes(o)))
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="没", load="上电就装")))
check("PH9 压 PH10", codes(o) == {"PH9"}, str(codes(o)))
c, o = run(table(rl(seg=1, fw="最新版", stopway="没配")))
check("PH0 压全部", codes(o) == {"PH0"}, str(codes(o)))

# ================================================================ 7 盲区
c, o = run(table(rl(seg=1, fw="不确定", wantstop="不关心",
                    stopway="PLS 禁止 PTO", stpresp="不适用",
                    filter="不适用", powercycle="不适用", gap="不适用")))
check("固件不确定退 2", c == 2, str(c))
check("固件不确定落盲区", "盲区" in o and "固件版本" in o)
c, o = run(table(rl(seg=1, wantstop="不确定")))
check("期望停止不确定退 2", c == 2)
c, o = run(table(rl(seg=1, stopway="不确定", stpresp="不适用",
                    filter="不适用", powercycle="不适用")))
check("停止方式不确定退 2", c == 2)
c, o = run(table(rl(seg=1, stpresp="不确定")))
check("STP 响应不确定退 2", c == 2)
c, o = run(table(rl(seg=1, filter="不确定", powercycle="不适用")))
check("滤波不确定退 2", c == 2)
c, o = run(table(rl(seg=1, powercycle="不确定")))
check("断电不确定退 2", c == 2)
c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="不确定",
                    delaymethod="不适用")))
check("间隔不确定退 2", c == 2)
c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="够一个周期",
                    delaymethod="不确定")))
check("延迟做法不确定退 2", c == 2)
c, o = run(table(rl(seg=1, wanthold="要", zones="不确定")))
check("保持区不确定退 2", c == 2)
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="不确定")))
check("范围不确定退 2", c == 2)
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="不确定")))
check("首周期不确定退 2", c == 2)
c, o = run(table(rl(seg=1, wanthold="要", zones="两个", inrange="是",
                    firstscan="有", load="不确定")))
check("装载不确定退 2", c == 2)
c, o = run(table(rl(seg=1, verdict="不确定")))
check("结论不确定退 2", c == 2)

c, o = run(table(rl(seg=1, fw="不确定", gap="立即", delaymethod="没用",
                    wantstop="不关心", stopway="PLS 禁止 PTO",
                    stpresp="不适用", filter="不适用",
                    powercycle="不适用")))
check("版本不知道时再启动落盲区", c == 2 and "能不能不等就再启动" in o, str(c))
c, o = run(table(rl(seg=1, fw="不确定", gap="不到一个周期",
                    delaymethod="定时中断", wantstop="不关心",
                    stopway="PLS 禁止 PTO", stpresp="不适用",
                    filter="不适用", powercycle="不适用")))
check("版本不知道时等不够也落盲区", c == 2 and "能不能不等就再启动" in o, str(c))

c, o = run(table(rl(seg=1, wantstop="不关心", stopway="PLS 禁止 PTO",
                    stpresp="是", filter="不适用", powercycle="不适用",
                    gap="不适用")))
check("PLS 路径填了 STP 响应落矛盾盲区",
      c == 2 and "却填了 STP 的响应与滤波" in o, str(c))
c, o = run(table(rl(seg=1, wantstop="不关心", stopway="PLS 禁止 PTO",
                    stpresp="不适用", filter="0.2 微秒", powercycle="断过",
                    gap="不适用")))
check("PLS 路径填了滤波落矛盾盲区",
      c == 2 and "却填了 STP 的响应与滤波" in o, str(c))
c, o = run(table(rl(seg=1, wantstop="不关心", stopway="没配",
                    stpresp="不适用", filter="不适用", powercycle="不适用",
                    gap="够一个周期")))
check("没配却填了间隔落矛盾盲区",
      c == 2 and "却填了再启动的间隔" in o, str(c))
c, o = run(table(rl(seg=1, wanthold="要", zones="不适用")))
check("要保位置却填不适用落矛盾盲区",
      c == 2 and "却填了「不适用」" in o, str(c))

# ================================================================ 8 不适用不误报
c, o = run(table(
    rl(seg=1, fw="V2.1 及更早", stopway="PLS 禁止 PTO", stpresp="不适用",
       filter="不适用", powercycle="不适用", gap="够一个周期",
       delaymethod="空闲位法", wanthold="不要", zones="不适用",
       inrange="不适用", firstscan="不适用", load="不适用")))
check("PLS 路径全填不适用退 0", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, wanthold="不要", zones="不适用", inrange="不适用",
                    firstscan="不适用", load="不适用")))
check("不要保位置时保持四项不适用退 0", c == 0)

# ================================================================ 9 输出
c, o = run(table(rl(seg=1)))
check("干净表退 0", c == 0, str(c))
check("干净表有一句结论", "这一张表里的停止与保持是自洽的" in o)
check("干净表仍然列边界", "边界：" in o)
c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="立即")))
check("有问题退 1", c == 1, str(c))
c, o = run(table(rl(seg=1, verdict="不确定")))
check("只有盲区退 2", c == 2, str(c))
check("盲区段写明不是通过", "不是通过" in o)

c, o = run(table(rl(seg=1, powercycle="没断"), rl(seg=2, stopway="没配",
                                                   stpresp="不适用",
                                                   filter="不适用",
                                                   powercycle="不适用",
                                                   gap="不适用")))
idx_w = o.find("PH4")
idx_e = o.find("PH1")
check("ERROR 排在 WARN 前面", 0 <= idx_e < idx_w, f"{idx_e} {idx_w}")
check("WARN 行确实在前一行", "第 1 行" in line_of(o, "PH4"))

c, o = run(table(rl(seg=1, fw="V2.1 及更早", gap="立即")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 11)
check("--json 有 codes", len(data["codes"]) == 11)
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "PTO 轴的停止、再启动与断电保持位置" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提两条路", "STP 定位" in o and "PLS 禁止 PTO" in o)
check("map 提版本门槛", "V2.2 及以后" in o and "V2.1 及更早" in o)
check("map 提 Tdelay", "Tdelay = 1 / Fmax" in o)
check("map 提三步", "第 1 步" in o and "第 3 步" in o)
check("map 提原文不一致", "VD1000" in o and "不替它统一" in o)
check("map 列十一条码", all(cc in o for cc in ph_chk.CHECK_CODES))
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有路径 A", "路径 A" in o)
check("paths 有路径 B", "路径 B" in o)
check("paths 有路径 C", "路径 C" in o)
check("paths 提 STP 自复位", "Q1.0" in o and "I0.1" in o)
check("paths 提看门狗", "看门狗" in o)
check("paths 里没有粗体", "**" not in o)

# ================================================================ 10 demo
c, o = call("demo")
lines = [l for l in o.splitlines() if l.strip()]
check("demo 是 CSV", lines[0].startswith("段号,"))
check("demo 四十四行数据", len(lines) - 1 == 44, str(len(lines) - 1))
check("demo 十六列", all(len(l.split(",")) == 16 for l in lines))
_demo_path = TMP / "demo.csv"
_demo_path.write_text(o, encoding="utf-8")
c2, o2 = run(o)
check("demo 有问题退 1", c2 == 1, str(c2))
check("demo 十六条问题", "问题 16 条" in o2, o2.splitlines()[0])
check("demo 二十条盲区", "盲区 20 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十一个码", codes(o2) == set(ph_chk.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])

# ================================================================ 11 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ph_chk.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ph_chk.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ph_chk.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "CPU 固件版本" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join(["段号,固件,期望停止,停止方式,STP响应,滤波,断电,间隔,"
                       "延迟做法,位置保持,保持区,在范围内,首周期,装载触发,"
                       "判断,备注",
                       "1,V2.7,立即停止,STP 定位,是,0.2 微秒,断过,立即,"
                       "不适用,不要,不适用,不适用,不适用,不适用,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ph_chk.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "pto_stop_hold_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "pto-stop-hold.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提三篇页号",
      "3393" in DOC and "3392" in DOC and "3396" in DOC)
check("参考页提 16#05", "16#05" in DOC)
check("参考页记下原文不一致", "不替原文统一" in DOC)
check("参考页记下 GET_EEROR 订正", "GET_EEROR" in DOC)
check("十一个码全部被测试命中过",
      set(ph_chk.CHECK_CODES) <= SEEN, str(sorted(set(ph_chk.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
