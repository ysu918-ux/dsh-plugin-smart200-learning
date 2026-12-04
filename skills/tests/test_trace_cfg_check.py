#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_trace_cfg_check.py — G2 Trace 组态核算的回归。

钉九类事：

1. **容量是三层**：128 个轨迹 / 4 个任务 / 32 个信号。同时记录上限是
   4 × 32 = **128 个信号**，不是 128 × 32 = 4096。混一层就差 32 倍。
2. **官方三个数字必须复现**：32768 点 @ 1 ms = **32.768 s**、@ 10 ms 扫描 = **5.46 min**、
   预触发 20 点/预触发 5 点/过 2 点触发 = **17 点**。这三处是官方原文的算术，
   算错就是读错。
3. **预触发让记录变短不是 bug**：`min(预触发, 已采点数) + (记录长度 − 预触发)`，
   过 50 点触发得满 20，只过 2 点得 17。
4. **版本阶梯是三级不是两级**：V2.x 与 V3.0 **没有 Trace**、V3.1/V3.2 有、
   **V3.3 才加 1 ms / 2D / 存储卡 / 自动重复激活**。在 V3.2 上配 1 ms 是
   「这个选项不存在」，不是「采不准」。
5. **存储卡轨迹是另一套规则**：只任务 0/1、测量 1~999、必须条件触发。
6. **2D 合成两条硬限制**：BOOL 不能作 X 轴、不能跨轨迹。
7. **地址形状决定可选类型**：V0.0 只能 BOOL、VB0 只能 BYTE、VW0 是 WORD/INT、
   VD0 是 DWORD/DINT/REAL、T/C 是 BOOL/WORD、HC 是 DWORD。
8. **十一条码逐条可达**（T0~T10）。
9. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十七次钉这条）。

跑法：python tests/test_trace_cfg_check.py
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

import trace_cfg_check as tc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "trace-cfg.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "trace_cfg_check.py").read_text(encoding="utf-8")

HEADER = ("轨迹,任务号,信号数,记录长度,预触发,采样模式,记录频率,IRT组态,"
          "触发方式,固件,存储卡,测量数量,2D合成,X轴类型,信号明细")


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = tc.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def of(findings: list[dict], code: str) -> list[dict]:
    return [f for f in findings if f["code"] == code]


def text_of(findings: list[dict], code: str) -> str:
    return "\n".join(f["msg"] + " " + f.get("action", "") for f in of(findings, code))


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = tc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="tracecfg_"))

    # ---------------------------------------------------------------- 一、整数与布尔
    ok("1000 → 1000", tc.parse_int("1000") == (1000, None))
    ok("带空格也能解析", tc.parse_int(" 32 ") == (32, None))
    ok("空值返回 (None, None)（不是错误）", tc.parse_int("") == (None, None))
    v, e = tc.parse_int("abc")
    ok("认不出要报错", v is None and e and "认不出" in e)
    v, e = tc.parse_int("40", 0, 32, "信号数")
    ok("超上限要报错", v is None and e and "大于上限 32" in e)
    ok("「是」→ True", tc.parse_bool("是") is True)
    ok("「否」→ False", tc.parse_bool("否") is False)
    ok("Y/N 也认", tc.parse_bool("Y") is True and tc.parse_bool("n") is False)
    ok("空值 → None", tc.parse_bool("") is None)

    # ---------------------------------------------------------------- 二、模式与固件
    ok("「MAIN 周期」→ main", tc.norm_mode("MAIN 周期") == "main")
    ok("「1 ms 周期」→ 1ms", tc.norm_mode("1 ms 周期") == "1ms")
    ok("「IRT周期」→ irt", tc.norm_mode("IRT周期") == "irt")
    ok("乱写模式 → None", tc.norm_mode("随便采") is None)
    ok("V3.3 → (3,3)", tc.fw_key("V3.3") == (3, 3))
    ok("3.3 不带 V 也认", tc.fw_key("3.3") == (3, 3))
    ok("V3.3.1 → (3,3)（次版本号不参与比较）", tc.fw_key("V3.3.1") == (3, 3))
    ok("V2.8 → (2,8)", tc.fw_key("V2.8") == (2, 8))
    ok("**V2.8 没有 Trace**", tc.fw_has_trace((2, 8)) is False)
    ok("**V3.0（G1）也没有 Trace**", tc.fw_has_trace((3, 0)) is False)
    ok("**V3.1 才有 Trace**", tc.fw_has_trace((3, 1)) is True)
    ok("**V3.2 有 Trace 但没有 V3.3 增强**",
       tc.fw_has_trace((3, 2)) is True and tc.fw_has_v33((3, 2)) is False)
    ok("**V3.3 才有四项增强**", tc.fw_has_v33((3, 3)) is True)

    # ---------------------------------------------------------------- 三、地址形状
    ok("V0.0 → 位地址", tc.addr_shape("V0.0") == "bit")
    ok("VB0 → 字节地址", tc.addr_shape("VB0") == "byte")
    ok("VW0 → 字地址", tc.addr_shape("VW0") == "word")
    ok("VD0 → 双字地址", tc.addr_shape("VD0") == "dword")
    ok("T1 → 定时器", tc.addr_shape("T1") == "timer")
    ok("C1 → 计数器", tc.addr_shape("C1") == "counter")
    ok("HC1 → 高速计数器", tc.addr_shape("HC1") == "hsc")
    ok("AIW16 → 字地址", tc.addr_shape("AIW16") == "word")
    ok("SM0.0 → 位地址", tc.addr_shape("SM0.0") == "bit")
    ok("**V0.0 只能 BOOL**", tc.SHAPE_TYPES["bit"] == {"BOOL"})
    ok("**VB0 只能 BYTE**", tc.SHAPE_TYPES["byte"] == {"BYTE"})
    ok("**VW0 可选 WORD / INT**", tc.SHAPE_TYPES["word"] == {"WORD", "INT"})
    ok("**VD0 可选 DWORD / DINT / REAL**",
       tc.SHAPE_TYPES["dword"] == {"DWORD", "DINT", "REAL"})
    ok("**T/C 可选 BOOL / WORD**",
       tc.SHAPE_TYPES["timer"] == {"BOOL", "WORD"}
       and tc.SHAPE_TYPES["counter"] == {"BOOL", "WORD"})
    ok("**HC 只能 DWORD**", tc.SHAPE_TYPES["hsc"] == {"DWORD"})

    # ---------------------------------------------------------------- 四、信号明细
    sig, e = tc.parse_signals("V0.0:BOOL;VW10:INT;VD20:REAL")
    ok("三条信号解析出三条", len(sig) == 3 and e is None, sig)
    ok("第一条是 V0.0:BOOL", sig[0] == ("V0.0", "BOOL"))
    ok("**全角分号也认**", len(tc.parse_signals("VW0:INT；VD0:REAL")[0]) == 2)
    ok("**全角冒号也认**", tc.parse_signals("VW0：INT")[0] == [("VW0", "INT")])
    ok("类型自动转大写", tc.parse_signals("vw0:int")[0] == [("vw0", "INT")])
    sig, e = tc.parse_signals("VW0")
    ok("缺数据类型要报错", sig == [] and e and "缺少数据类型" in e)
    ok("空明细返回空列表", tc.parse_signals("") == ([], None))

    # ---------------------------------------------------------------- 五、时长（官方三数）
    d = tc.duration_sec("1ms", 32768, 1, None, None)
    ok("**32768 点 @ 1 ms = 32.768 s**", abs(d - 32.768) < 1e-9, d)
    ok("32.768 s 的显示是「32.768 s」", tc.fmt_dur(d) == "32.768 s", tc.fmt_dur(d))
    d = tc.duration_sec("main", 32768, 1, 10, None)
    ok("**32768 点 @ 10 ms 扫描 = 327.68 s**", abs(d - 327.68) < 1e-9, d)
    ok("**显示成 5.46 min**（官方说「约 5.5 min」）",
       tc.fmt_dur(d).startswith("5.46 min"), tc.fmt_dur(d))
    d = tc.duration_sec("main", 2000, 5, 10, None)
    ok("2000 点 × 频率 5 × 10 ms = 100 s", abs(d - 100) < 1e-9, d)
    d = tc.duration_sec("irt", 1000, 1, None, 2)
    ok("1000 点 × 1 × IRT 2 ms = 2 s", abs(d - 2) < 1e-9, d)
    ok("**MAIN 模式不给扫描周期就算不出**",
       tc.duration_sec("main", 100, 1, None, None) is None)
    ok("**IRT 模式不给 IRT 周期就算不出**",
       tc.duration_sec("irt", 100, 1, None, None) is None)
    ok("**0 点没有标称时长**", tc.duration_sec("1ms", 0, 1, None, None) is None)
    ok("小于 1 s 显示成 ms", tc.fmt_dur(0.2) == "200.000 ms", tc.fmt_dur(0.2))

    # ---------------------------------------------------------------- 六、预触发（官方两例）
    ok("**官方例 1：记录 20、预触发 5、过 50 点触发 → 20 点**",
       tc.pre_actual(20, 5, 50) == 20, tc.pre_actual(20, 5, 50))
    ok("**官方例 2：记录 20、预触发 5、只过 2 点触发 → 17 点**",
       tc.pre_actual(20, 5, 2) == 17, tc.pre_actual(20, 5, 2))
    ok("预触发 0 时实得 = 记录长度 − 0（触发后全记）",
       tc.pre_actual(20, 0, 0) == 20)
    ok("刚激活就触发（at=0）→ 只剩触发后那一段",
       tc.pre_actual(20, 5, 0) == 15)
    ok("预触发等于记录长度、过很多点 → 还是满",
       tc.pre_actual(100, 100, 999) == 100)

    # ---------------------------------------------------------------- 七、容量三层
    ok("**轨迹上限 128**", tc.MAX_TRACES == 128)
    ok("**任务号只有 0~3**", tc.TASK_IDS == (0, 1, 2, 3))
    ok("**每轨迹 32 个信号**", tc.MAX_SIGNALS == 32)
    ok("**同时记录上限 = 4 × 32 = 128 个信号**",
       tc.MAX_SIGNALS * len(tc.TASK_IDS) == 128)
    ok("**128 是轨迹数、128 是信号数，两个 128 不是一回事**",
       tc.MAX_TRACES == tc.MAX_SIGNALS * len(tc.TASK_IDS))
    ok("记录长度上限 32768", tc.MAX_POINTS == 32768)
    ok("记录长度下限 1", tc.MIN_POINTS == 1)

    # ---------------------------------------------------------------- 八、T0 数值认不出
    rows = load(tmp, "A,,abc,100,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("信号数写 abc → T0", "T0" in codes(f))
    ok("T0 的说明里带「认不出」", "认不出" in text_of(f, "T0"))

    rows = load(tmp, "A,,5,100,0,随便采,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("采样模式乱写 → T0", "T0" in codes(f))
    ok("T0 列出三种合法模式",
       "MAIN 周期" in text_of(f, "T0") and "1 ms 周期" in text_of(f, "T0"))

    rows = load(tmp, "A,,5,100,0,main,1,否,立即,V9.9,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("固件乱写 V9.9 不报 T0（只是版本高）", "T0" not in codes(f))

    # ---------------------------------------------------------------- 九、T1 轨迹总数
    rows = load(tmp, *[f"T{i},,1,100,0,main,1,否,立即,V3.3,否,,否,时间," for i in range(129)])
    f, _ = tc.check(rows, {"scan": 10})
    ok("**129 个轨迹 → T1**", "T1" in codes(f))
    ok("T1 说明里带 128", "128" in text_of(f, "T1"))

    rows = load(tmp, *[f"T{i},,1,100,0,main,1,否,立即,V3.3,否,,否,时间," for i in range(128)])
    f, _ = tc.check(rows, {"scan": 10})
    ok("**正好 128 个不报 T1**（边界不越界）", "T1" not in codes(f))

    # ---------------------------------------------------------------- 十、T2 任务号
    rows = load(tmp, "A,4,1,100,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**任务号 4 → T2**", "T2" in codes(f))
    ok("T2 说明里带 0~3", "0~3" in text_of(f, "T2"))

    rows = load(tmp,
                "A,0,1,100,0,main,1,否,立即,V3.3,否,,否,时间,",
                "B,0,1,100,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**同一任务两条 → T2**", "T2" in codes(f))
    ok("T2 点名先占的那一条", "A" in text_of(f, "T2"))
    ok("**任务号留空不算下载，不报 T2**",
       "T2" not in codes(tc.check(load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十一、T3 信号数
    rows = load(tmp, "A,,40,100,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**40 个信号 → T3**", "T3" in codes(f))
    ok("T3 说明里带 32", "32" in text_of(f, "T3"))
    ok("**32 个信号不报**",
       "T3" not in codes(tc.check(load(tmp, "A,,32,100,0,main,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))

    rows = load(tmp, "A,,9,100,0,main,1,否,立即,V3.3,否,,否,时间,VW0:INT")
    f, _ = tc.check(rows, {"scan": 10})
    sev = [x["severity"] for x in of(f, "T3")]
    ok("**信号数 9 与明细 1 条不一致 → T3 WARN**（不是 ERROR）", sev == ["WARN"], sev)

    # ---------------------------------------------------------------- 十二、T4 已下载信号总数
    rows = load(tmp, *[f"T{i},0,32,100,0,main,1,否,立即,V3.3,否,,否,时间," for i in range(4)])
    f, _ = tc.check(rows, {"scan": 10})
    ok("**4 条 × 32 = 128 不报 T4**（正好到顶）", "T4" not in codes(f))
    rows = load(tmp, *[f"T{i},0,32,100,0,main,1,否,立即,V3.3,否,,否,时间," for i in range(5)])
    f, _ = tc.check(rows, {"scan": 10})
    ok("**5 条 × 32 = 160 → T4**", "T4" in codes(f))
    ok("T4 说明里点出「4 × 32」", "4 × 32" in text_of(f, "T4") or "4 个任务" in text_of(f, "T4"))
    ok("**未下载的轨迹不占同时记录资源**",
       "T4" not in codes(tc.check(
           load(tmp, *[f"T{i},,32,100,0,main,1,否,立即,V3.3,否,,否,时间," for i in range(8)]),
           {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十三、T5 记录长度
    rows = load(tmp, "A,,1,0,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**记录长度 0 → T5**", "T5" in codes(f))
    ok("T5 说明里带 1~32768", "1~32768" in text_of(f, "T5"))

    rows = load(tmp, "A,,1,40000,0,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**记录长度 40000 → T5**", "T5" in codes(f))
    ok("**32768 正好合法**",
       "T5" not in codes(tc.check(load(tmp, "A,,1,32768,0,1ms,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十四、T6 预触发
    rows = load(tmp, "A,,5,200,300,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**预触发 300 > 记录 200 → T6 ERROR**",
       [x["severity"] for x in of(f, "T6")] == ["ERROR"])
    ok("**T6 不写负数「= -100」**", "-100" not in text_of(f, "T6"),
       text_of(f, "T6"))
    ok("T6 说「比记录长度还多 100 点」", "还多 100 点" in text_of(f, "T6"))

    rows = load(tmp, "A,,5,20,20,main,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**预触发 = 记录长度 → T6 WARN**（配得上但触发后 0 点）",
       [x["severity"] for x in of(f, "T6")] == ["WARN"])

    ok("**预触发 19 < 记录 20 不报 T6**",
       "T6" not in codes(tc.check(load(tmp, "A,,5,20,19,main,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十五、T7 版本前提
    rows = load(tmp, "A,,5,100,0,main,1,否,立即,V2.8,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**V2.8 上配轨迹 → T7**", "T7" in codes(f))
    ok("T7 说「没有 Trace 功能」", "没有 Trace" in text_of(f, "T7"))

    rows = load(tmp, "A,,5,100,0,main,1,否,立即,V3.0,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**V3.0（G1）上配轨迹 → T7**", "T7" in codes(f))

    rows = load(tmp, "A,,5,100,0,1ms,1,否,立即,V3.2,否,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**V3.2 配 1 ms 采样 → T7**", "T7" in codes(f))
    ok("T7 说「这个选项不存在」而不是「采不准」",
       "不存在" in text_of(f, "T7"))

    rows = load(tmp, "A,,5,100,0,main,1,否,立即,V3.2,否,,是,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**V3.2 配 2D 合成 → T7**", "2D 合成" in text_of(f, "T7"))

    rows = load(tmp, "A,,5,100,0,main,1,否,条件触发,V3.2,是,100,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**V3.2 配存储卡轨迹 → T7**", "存储卡" in text_of(f, "T7"))

    rows = load(tmp, "A,,5,100,0,irt,1,否,立即,V3.3,否,,否,时间,")
    f, _ = tc.check(rows, {"irt": 2})
    ok("**IRT 模式但没组态 IRT 轴 → T7**", "IRT" in text_of(f, "T7"))
    ok("T7 提到「必须先在工程中添加并正确组态 IRT 轴」",
       "组态 IRT 轴" in text_of(f, "T7"))

    ok("**V3.3 配 1 ms 不报 T7**",
       "T7" not in codes(tc.check(load(tmp, "A,,5,100,0,1ms,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))
    ok("**IRT 已组态不报 T7**",
       "T7" not in codes(tc.check(
           load(tmp, "A,,5,100,0,irt,1,是,立即,V3.3,否,,否,时间,"), {"irt": 2})[0]))

    # ---------------------------------------------------------------- 十六、T8 存储卡
    rows = load(tmp, "A,2,5,100,0,main,1,否,条件触发,V3.3,是,500,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**存储卡轨迹下到任务 2 → T8**", "T8" in codes(f))
    ok("T8 说「只能任务 0 或任务 1」", "任务 0 或任务 1" in text_of(f, "T8"))
    ok("**存储卡轨迹下到任务 0 合法**",
       "T8" not in codes(tc.check(
           load(tmp, "A,0,5,100,0,main,1,否,条件触发,V3.3,是,500,否,时间,"), {"scan": 10})[0]))

    rows = load(tmp, "A,,5,100,0,main,1,否,立即,V3.3,是,100,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**非条件触发却启用存储卡 → T8**", "T8" in codes(f))
    ok("T8 说「只有条件触发时才能配卡」", "条件触发" in text_of(f, "T8"))

    rows = load(tmp, "A,,5,100,0,main,1,否,条件触发,V3.3,是,1000,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**测量数量 1000 → T8**", "1~999" in text_of(f, "T8"))
    rows = load(tmp, "A,,5,100,0,main,1,否,条件触发,V3.3,是,0,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**测量数量 0 → T8**", "1~999" in text_of(f, "T8"))
    ok("**测量数量 999 合法**",
       "T8" not in codes(tc.check(
           load(tmp, "A,,5,100,0,main,1,否,条件触发,V3.3,是,999,否,时间,"), {"scan": 10})[0]))

    rows = load(tmp, "A,,5,100,0,main,1,否,条件触发,V3.3,是,,否,时间,")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**启用存储卡却没填测量数量 → T8 WARN**",
       [x["severity"] for x in of(f, "T8")] == ["WARN"])

    ok("**没启用存储卡就不查 T8**",
       "T8" not in codes(tc.check(load(tmp, "A,,5,100,0,main,1,否,立即,V3.3,否,,否,时间,"),
                                 {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十七、T9 2D 合成
    rows = load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,是,BOOL,VB0:BYTE")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**BOOL 作 X 轴 → T9**", "T9" in codes(f))
    ok("T9 引官方原文「Bool 类型变量不得作为 X 轴」",
       "不得作为 X 轴" in text_of(f, "T9"))

    rows = load(tmp,
                "A,,1,100,0,main,1,否,立即,V3.3,否,,是,时间,VW0:INT",
                "B,,1,100,0,main,1,否,立即,V3.3,否,,是,A.VW0,VW0:INT")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**跨轨迹合成（X 轴取自 A）→ T9**", "T9" in codes(f))
    ok("T9 说「只支持同一轨迹内的变量」", "同一轨迹" in text_of(f, "T9"))

    ok("**同一轨迹内的 X 轴不报 T9**",
       "T9" not in codes(tc.check(
           load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,是,A.VW0,VW0:INT"),
           {"scan": 10})[0]))

    rows = load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,是,,VB0:BYTE")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**开了 2D 却没写 X 轴 → T9 WARN**",
       [x["severity"] for x in of(f, "T9")] == ["WARN"])

    ok("**没开 2D 就不查 T9**",
       "T9" not in codes(tc.check(load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,VB0:BYTE"),
                                 {"scan": 10})[0]))

    # ---------------------------------------------------------------- 十八、T10 类型
    rows = load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,VB0:REAL")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**VB0 选 REAL → T10**", "T10" in codes(f))
    ok("T10 说「字节地址只能选 BYTE」", "字节地址只能选 BYTE" in text_of(f, "T10"))

    for addr, typ, why in (("V0.0", "WORD", "位地址只能选 BOOL"),
                           ("VW0", "REAL", "字地址只能选 INT / WORD"),
                           ("HC1", "INT", "高速计数器只能选 DWORD"),
                           ("T1", "REAL", "定时器只能选 BOOL / WORD")):
        rows = load(tmp, f"A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,{addr}:{typ}")
        f, _ = tc.check(rows, {"scan": 10})
        ok(f"**{addr} 选 {typ} → T10**", "T10" in codes(f))

    ok("**VD0 选 REAL 合法**",
       "T10" not in codes(tc.check(
           load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,VD0:REAL"),
           {"scan": 10})[0]))
    ok("**VW0 选 INT 合法**",
       "T10" not in codes(tc.check(
           load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,VW0:INT"),
           {"scan": 10})[0]))
    ok("**T1 选 WORD 合法**",
       "T10" not in codes(tc.check(
           load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,T1:WORD"),
           {"scan": 10})[0]))

    rows = load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,DB1.DBW0:INT")
    f, _ = tc.check(rows, {"scan": 10})
    ok("**认不出的地址形状 → T10**", "T10" in codes(f))
    ok("T10 提醒「不支持 struct / array / string」",
       "struct" in text_of(f, "T10"))

    # ---------------------------------------------------------------- 十九、盲区
    f, blind = tc.check(load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,V0.0:BOOL"), {})
    ok("**MAIN 模式没给扫描周期 → 盲区**",
       any("扫描周期" in b for b in blind), blind)
    f, blind = tc.check(load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,V0.0:BOOL"),
                        {"scan": 10})
    ok("**给了扫描周期就没有这条盲区**",
       not any("扫描周期" in b for b in blind), blind)
    f, blind = tc.check(load(tmp, "A,,1,100,0,irt,1,是,立即,V3.3,否,,否,时间,V0.0:BOOL"), {})
    ok("**IRT 模式没给 IRT 周期 → 盲区**",
       any("IRT 周期" in b for b in blind), blind)
    f, blind = tc.check(load(tmp, "A,,1,100,0,1ms,1,否,立即,,否,,否,时间,V0.0:BOOL"), {})
    ok("**用了 1 ms 但没填固件 → 盲区**",
       any("固件" in b for b in blind), blind)
    f, blind = tc.check(load(tmp, "A,,1,100,0,main,1,否,立即,V3.3,否,,否,时间,"), {"scan": 10})
    ok("**没填任务号 → 盲区（T4 无从算）**",
       any("T4" in b for b in blind), blind)
    ok("**没填信号明细 → 盲区（T10 无从判）**",
       any("T10" in b for b in blind), blind)

    # ---------------------------------------------------------------- 二十、demo 与退出码
    demo_rows, err = tc.load_rows(_write(tmp / "demo.csv", tc.DEMO))
    ok("**demo 表能读进来**", err is None, err)
    f, _ = tc.check(demo_rows, {"scan": 10, "irt": 2})
    got = codes(f)
    ok("**demo 覆盖 T0/T2/T3/T4/T5/T6/T7/T8/T9/T10**（T1 需 129 行，另测）",
       {"T0", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10"} <= got,
       sorted(got))

    p = tmp / "clean.csv"
    p.write_text(HEADER + "\nA,0,1,1000,10,main,1,否,条件触发,V3.3,否,,否,时间,V0.0:BOOL\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p), "--scan", "10"])
    ok("**干净表退 0**（不因 BOUNDARY 退 2，第十七次钉这条）", rc == 0, rc)
    ok("干净表输出里有「没有发现问题」", "没有发现问题" in out)
    ok("干净表输出里有「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)

    p2 = tmp / "blind.csv"
    p2.write_text(HEADER + "\nA,0,1,1000,10,main,1,否,条件触发,V3.3,否,,否,时间,V0.0:BOOL\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    ok("**有盲区退 2**（不是通过）", rc == 2, rc)
    ok("退 2 时输出写明「没查到（盲区）」", "没查到（盲区）" in out)

    p3 = tmp / "bad.csv"
    p3.write_text(HEADER + "\nA,,1,0,0,main,1,否,立即,V3.3,否,,否,时间,\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p3), "--scan", "10"])
    ok("**有问题退 1**", rc == 1, rc)

    p4 = tmp / "head.csv"
    p4.write_text("名字,值\nA,1\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p4)])
    ok("**表头缺列退 3**", rc == 3, rc)
    ok("退 3 说清缺哪两列", "轨迹" in out and "记录长度" in out)

    rc, out = run(["calc", "--mode", "1ms", "--points", "32768"])
    ok("calc 1ms 退出 0 并打出 32.768 s", rc == 0 and "32.768 s" in out)
    rc, out = run(["calc", "--mode", "main", "--points", "32768", "--scan", "10"])
    ok("calc main 打出 5.46 min", rc == 0 and "5.46 min" in out)
    rc, out = run(["calc", "--mode", "main", "--points", "100"])
    ok("**calc 缺扫描周期退 3**", rc == 3, rc)
    rc, out = run(["calc", "--mode", "1ms", "--points", "40000"])
    ok("**calc 点数越界退 3**", rc == 3, rc)
    rc, out = run(["pre", "--points", "20", "--pre", "5", "--at", "2"])
    ok("pre 打出 17 点", rc == 0 and "17 点" in out)
    rc, out = run(["pre", "--points", "20", "--pre", "5", "--at", "50"])
    ok("pre 过 50 点打出 20 点", rc == 0 and "20 点" in out)
    rc, out = run(["pre", "--points", "20", "--pre", "30", "--at", "0"])
    ok("**pre 预触发大于记录退 3**", rc == 3, rc)

    rc, out = run(["map"])
    ok("map 退出 0", rc == 0)
    for kw in ("128", "32768", "预触发", "TRACE.S7S", "0.5%", "999", "5 秒",
               "BOOL", "V3.3"):
        ok(f"map 里出现「{kw}」", kw in out)

    rc, out = run(["demo"])
    ok("demo 退出 0 且是 CSV", rc == 0 and out.startswith("轨迹,"))

    # ---------------------------------------------------------------- 二十一、源码与文档
    ok("**CHECK_CODES 是 11 条**",
       tc.CHECK_CODES == ["T0", "T1", "T2", "T3", "T4", "T5",
                          "T6", "T7", "T8", "T9", "T10"])
    ok("源码里 BOUNDARY 是常量",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(tc.BOUNDARY) >= 5, len(tc.BOUNDARY))
    ok("BOUNDARY 注明组态离线读不到",
       any("离线读不到" in x for x in tc.BOUNDARY))
    ok("**BOUNDARY 注明「需要的内存」不估**（官方没给公式）",
       any("需要的内存" in x and "没给公式" in x for x in tc.BOUNDARY))
    ok("**BOUNDARY 注明 MAIN 时长是推算**",
       any("推算" in x and "MAIN" in x for x in tc.BOUNDARY))
    ok("BOUNDARY 注明不自动启停/不下载上传",
       any("不自动启停" in x for x in tc.BOUNDARY))

    ok("参考页有来源表", "2026-11-03" in DOC or "来源" in DOC)
    ok("参考页把推断标成 inferred", "inferred" in DOC)
    ok("**参考页交代了 128/4/32 三层**",
       "128" in DOC and "32" in DOC and "4" in DOC)
    ok("参考页写明预触发公式", "min(" in DOC or "预触发" in DOC)
    ok("参考页写了 0.5% 预留", "0.5%" in DOC)
    ok("参考页写了 V3.3 四项增强", "1 ms" in DOC and "2D" in DOC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


def _write(p: Path, text: str) -> Path:
    p.write_text(text.rstrip() + "\n", encoding="utf-8-sig")
    return p


if __name__ == "__main__":
    sys.exit(main())
