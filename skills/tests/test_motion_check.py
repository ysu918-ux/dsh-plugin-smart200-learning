#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_motion_check.py —— 运动控制（向导轴）组态核对回归（纯离线）。

钉八类事：

1. **官方硬数字**：3 个轴、2 Hz~100 kHz、32 组 × 16 步、Profile 0~31、点动 0.5 秒分界。
2. **三轴 I/O 固定分配**：P0/P1/DIS 逐轴钉住；**Axis1 用 Q0.3 则 Axis2 不能用**。
3. **输入点规则**：只能 I0.0-I0.7 / I1.0-I1.3；**同一输入点不能重复定义，跨轴也算**；
   ZP 只能 I0.0~I0.3。
4. **2 Hz~100 kHz 是脉冲口径**：工程单位下**不套**这个数（钉住这条最容易判反的）。
5. **绝对定位 + 参考点未使能只报 INFO**：AXISx_LDPOS 也能建零位，报 ERROR 就是教反。
6. **点动 0.5 秒分界**：JOG_INCREMENT=0 要报错（短按不走）。
7. **干净表退 0**：永远成立的边界说明**不算盲区**（第七次钉这条）。
8. **calc 的梯形与三角形两条分支**都要对，且三角形要指出 MAX_SPEED 没用到。
9. **官方错误代码 0~42 一条不漏**（v5.55.0）：0~42 全覆盖、保留码单独归 EC1、
   每个非保留码都归了类；`C_ErrorID` 非零时**要指回组态表那一格**，
   且「表里确实非法」报 EC2 / 「表里看着合法」报 EC7 这两条分支必须分得开。

跑法：python tests/test_motion_check.py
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

import motion_check as mc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "motion-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "motion_check.py").read_text(encoding="utf-8")

COLS = ["轴", "名称", "测量系统", "脉冲输出", "每转脉冲", "MAX_SPEED",
        "SS_SPEED", "JOG_SPEED", "JOG_INCREMENT", "加速时间", "减速时间",
        "反冲补偿", "RP_FAST", "RP_SLOW", "初始寻找方向", "接近方向",
        "参考点偏移量", "RP模式", "ZP数", "参考点使能", "正限位点", "负限位点",
        "参考点输入", "零脉冲输入", "停止点", "包络数", "每包络步数", "曲线号",
        "存储区起始", "存储区大小", "绝对定位", "输出点P0", "输出点P1",
        "输出点DIS", "错误代码"]
HEADER = ",".join(COLS)
KEY = {"axis": "轴", "name": "名称", "unit": "测量系统", "pulse": "脉冲输出",
       "ppr": "每转脉冲", "max_speed": "MAX_SPEED", "ss_speed": "SS_SPEED",
       "jog_speed": "JOG_SPEED", "jog_inc": "JOG_INCREMENT",
       "accel": "加速时间", "decel": "减速时间", "backlash": "反冲补偿",
       "rp_fast": "RP_FAST", "rp_slow": "RP_SLOW", "seek_dir": "初始寻找方向",
       "appr_dir": "接近方向", "rp_offset": "参考点偏移量", "rp_mode": "RP模式",
       "zp_count": "ZP数", "rp_enable": "参考点使能", "lmt_plus": "正限位点",
       "lmt_minus": "负限位点", "rps": "参考点输入", "zp": "零脉冲输入",
       "stp": "停止点", "profiles": "包络数", "steps": "每包络步数",
       "profile_no": "曲线号",
       "vb": "存储区起始", "vb_size": "存储区大小", "absolute": "绝对定位",
       "p0": "输出点P0", "p1": "输出点P1", "dis": "输出点DIS",
       "error": "错误代码"}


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


def _nq(s: str) -> str:
    """去掉各种引号再比——文档里用「」，源码里用直引号，内容该一样。"""
    for ch in '"\'「」“”':
        s = s.replace(ch, "")
    return s


def msgs(findings: list[dict], code: str) -> str:
    return " / ".join(f["text"] for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = mc.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mc.main(argv)
    return rc, buf.getvalue()


def run_both(argv: list[str]) -> tuple[int, str, str]:
    """连 stderr 一起收——报错文案走的是 stderr，别让它直接泼到测试输出里。"""
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = mc.main(argv)
    return rc, o.getvalue(), e.getvalue()


# 一个完全合法的轴：所有必填列齐、输入点不撞、存储区不压、参数合理、没报错
GOOD = dict(axis=0, name="送料轴", unit="脉冲", pulse="单相", ppr=10000,
            max_speed=50000, ss_speed=500, jog_speed=2000, jog_inc=100,
            accel=0.2, decel=0.2, backlash=0, rp_fast=30000, rp_slow=500,
            seek_dir="反向", appr_dir="正向", rp_offset=0, rp_mode=1,
            rp_enable="是", lmt_plus="I0.5", lmt_minus="I0.6", rps="I0.2",
            zp="I0.3", stp="I1.0", profiles=8, steps=6,
            vb="VB1000", vb_size=200, absolute="是",
            p0="Q0.0", p1="", dis="Q0.4", error=0)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="motiontest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_num 50000", mc.parse_num("50000") == 50000.0)
    check("parse_num 50000Hz", mc.parse_num("50000Hz") == 50000.0)
    check("parse_num 脉冲/秒", mc.parse_num("50000 脉冲/秒") == 50000.0)
    check("parse_num mm/s", mc.parse_num("200mm/s") == 200.0)
    check("parse_num 逗号", mc.parse_num("1,000") == 1000.0)
    check("parse_num 负数", mc.parse_num("-5") == -5.0)
    check("parse_num 空", mc.parse_num("") is None)
    check("parse_num 字母", mc.parse_num("abc") is None)

    check("parse_axis 0", mc.parse_axis("0") == 0)
    check("parse_axis Axis1", mc.parse_axis("Axis1") == 1)
    check("parse_axis 轴2", mc.parse_axis("轴2") == 2)
    check("parse_axis 空", mc.parse_axis("") is None)
    check("parse_axis 字母", mc.parse_axis("x") is None)

    check("parse_unit 脉冲", mc.parse_unit("脉冲") == mc.UNIT_PULSE)
    check("parse_unit 脉冲数", mc.parse_unit("脉冲数") == mc.UNIT_PULSE)
    check("parse_unit pulse", mc.parse_unit("pulse") == mc.UNIT_PULSE)
    check("parse_unit 工程单位", mc.parse_unit("工程单位") == mc.UNIT_EU)
    check("parse_unit mm", mc.parse_unit("mm") == mc.UNIT_EU)
    check("parse_unit 认不出", mc.parse_unit("圈") is None)

    check("parse_pulse 单相", mc.parse_pulse("单相") == "单相")
    check("parse_pulse 双向", mc.parse_pulse("双向") == "双向")
    check("parse_pulse 正交", mc.parse_pulse("正交") == "正交")
    check("parse_pulse A/B", mc.parse_pulse("A/B") == "正交")
    check("parse_pulse 脉冲加方向 独立于双向",
          mc.parse_pulse("脉冲加方向") == mc.PULSE_DIR)
    check("parse_pulse 脉冲+方向", mc.parse_pulse("脉冲+方向") == mc.PULSE_DIR)
    check("parse_pulse 双向不是脉冲加方向",
          mc.parse_pulse("双向") != mc.parse_pulse("脉冲加方向"))
    check("parse_pulse 认不出", mc.parse_pulse("三路") is None)

    check("parse_bool 是", mc.parse_bool("是") is True)
    check("parse_bool 否", mc.parse_bool("否") is False)
    check("parse_bool 空 = 没填，不是否", mc.parse_bool("") is None)
    check("parse_bool 开", mc.parse_bool("开") is True)
    check("parse_bool √", mc.parse_bool("√") is True)
    check("parse_bool 认不出", mc.parse_bool("也许") is None)

    check("parse_point i0.1", mc.parse_point("i0.1") == "I0.1")
    check("parse_point I 0.1", mc.parse_point("I 0.1") == "I0.1")
    check("parse_point 非法原样返回", mc.parse_point("Q0.0") == "Q0.0")

    check("parse_vb VB1000", mc.parse_vb("VB1000") == 1000.0)
    check("parse_vb VW1000", mc.parse_vb("VW1000") == 1000.0)
    check("parse_vb 裸数字", mc.parse_vb("1000") == 1000.0)
    check("parse_vb 空", mc.parse_vb("") is None)

    check("parse_used 单段", mc.parse_used("VB1000-1200") == [(1000, 1200)])
    check("parse_used 两段", mc.parse_used("VB1000-1200,VB2000-2048")
          == [(1000, 1200), (2000, 2048)])
    check("parse_used 单点", mc.parse_used("VB500") == [(500, 500)])
    check("parse_used 空", mc.parse_used("") == [])

    check("_field 认「轴」", mc._field("轴") == "axis")
    check("_field 认 MAX_SPEED", mc._field("MAX_SPEED") == "max_speed")
    check("_field 认「反冲补偿」", mc._field("反冲补偿") == "backlash")
    check("_field 认「零脉冲输入」", mc._field("零脉冲输入") == "zp")
    check("_field 认 LMT+", mc._field("LMT+") == "lmt_plus")
    check("_field 认不出", mc._field("备注") is None)

    # ---- 2. 官方常量 -------------------------------------------------- #
    print("\n== 2. 官方常量 ==")
    check("轴数上限 2（共 3 个轴）", mc.MAX_AXIS == 2)
    check("速度下限 2 Hz", mc.MIN_HZ == 2.0)
    check("速度上限 100 kHz", mc.MAX_HZ == 100000.0)
    check("移动曲线 32 组", mc.MAX_PROFILES == 32)
    check("Profile 号上限 31", mc.MAX_PROFILE_NO == 31)
    check("每组最多 16 步", mc.MAX_STEPS == 16)
    check("点动分界 0.5 秒", mc.JOG_HOLD_S == 0.5)
    check("11 条指令", len(mc.CHECK_CODES) == 11)
    check("指令字节 1700", mc.MAX_INSTR_BYTES == 1700)
    check("Axis0 P0 = Q0.0", mc.AXIS_IO[0]["P0"] == "Q0.0")
    check("Axis0 P1 = Q0.1", mc.AXIS_IO[0]["P1"] == ["Q0.1"])
    check("Axis0 DIS = Q0.4", mc.AXIS_IO[0]["DIS"] == "Q0.4")
    check("Axis1 P0 = Q0.2", mc.AXIS_IO[1]["P0"] == "Q0.2")
    check("Axis1 P1 有两个候选", sorted(mc.AXIS_IO[1]["P1"]) == ["Q0.3", "Q0.7"])
    check("Axis1 DIS = Q0.5", mc.AXIS_IO[1]["DIS"] == "Q0.5")
    check("Axis2 P0 = Q0.3", mc.AXIS_IO[2]["P0"] == "Q0.3")
    check("Axis2 P1 = Q1.0", mc.AXIS_IO[2]["P1"] == ["Q1.0"])
    check("Axis2 DIS = Q0.6", mc.AXIS_IO[2]["DIS"] == "Q0.6")
    check("CPU 输入含 I0.7", "I0.7" in mc.CPU_INPUTS)
    check("CPU 输入含 I1.3", "I1.3" in mc.CPU_INPUTS)
    check("CPU 输入不含 I1.4", "I1.4" not in mc.CPU_INPUTS)
    check("CPU 输入不含信号板 I7.0", "I7.0" not in mc.CPU_INPUTS)
    check("ZP 输入是 I0.0~I0.3", mc.ZP_INPUTS == {"I0.0", "I0.1", "I0.2", "I0.3"})

    # ---- 3. 加载 ------------------------------------------------------ #
    print("\n== 3. 加载 ==")
    rows = load(tmp, line(**GOOD))
    check("一行读成一条", len(rows) == 1)
    check("轴号解析", rows[0]["axis"] == 0)
    check("测量系统解析", rows[0]["unit"] == mc.UNIT_PULSE)
    check("MAX_SPEED 解析", rows[0]["max_speed"] == 50000.0)
    check("存储区解析成数字", rows[0]["vb"] == 1000.0)
    check("输入点归一化", rows[0]["zp"] == "I0.3")

    p2 = tmp / "alias.csv"
    p2.write_text("轴号,测量系统,最大速度,反冲补偿\n0,脉冲,50000,0\n",
                  encoding="utf-8")
    rows2, err2 = mc.load_rows(p2)
    check("别名表能读", not err2 and len(rows2) == 1)
    check("别名 MAX_SPEED", rows2[0]["max_speed"] == 50000.0)

    p3 = tmp / "noaxis.csv"
    p3.write_text("名称,最大速度\nA,1000\n", encoding="utf-8")
    _, err3 = mc.load_rows(p3)
    check("缺「轴」列报错", "轴" in err3)

    p4 = tmp / "empty.csv"
    p4.write_text("", encoding="utf-8")
    _, err4 = mc.load_rows(p4)
    check("空文件报错", "空" in err4)

    p5 = tmp / "onlyheader.csv"
    p5.write_text(HEADER + "\n", encoding="utf-8")
    _, err5 = mc.load_rows(p5)
    check("只有表头报错", "一行数据都没有" in err5)

    p6 = tmp / "gbk.csv"
    p6.write_bytes((HEADER + "\n" + line(**GOOD) + "\n").encode("gbk"))
    rows6, err6 = mc.load_rows(p6)
    check("GBK 能读", not err6 and len(rows6) == 1)

    _, err7 = mc.load_rows(tmp / "nope.csv")
    check("文件不存在报错", "找不到" in err7)
    _, err8 = mc.load_rows(tmp)
    check("目录报错", "目录" in err8)

    # ---- 4. M0 -------------------------------------------------------- #
    print("\n== 4. M0 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "axis": 5})))
    check("轴号 5 报 M0", "M0" in codes(f))
    check("M0 文案说 3 个轴", "3 个轴" in msgs(f, "M0"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "axis": "x"})))
    check("轴号认不出报 M0", "M0" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "unit": "圈"})))
    check("测量系统认不出报 M0", "M0" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": "很快"})))
    check("MAX_SPEED 认不出报 M0", "M0" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "pulse": "三路"})))
    check("脉冲方式认不出报 M0", "M0" in codes(f))
    f, _ = mc.check(load(tmp, line(**GOOD)))
    check("合法轴不报 M0", "M0" not in codes(f))

    # ---- 5. M1 -------------------------------------------------------- #
    print("\n== 5. M1 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "p0": "Q0.1"})))
    check("Axis0 的 P0 写 Q0.1 报 M1", "M1" in codes(f))
    check("M1 文案提「固定」", "固定的" in msgs(f, "M1"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "dis": "Q0.5"})))
    check("Axis0 的 DIS 写 Q0.5 报 M1", "M1" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "axis": 1, "pulse": "单相",
                                       "p0": "Q0.2", "dis": "Q0.5"})))
    check("Axis1 单相 + 正确输出点不报 M1", "M1" not in codes(f))
    A1 = dict(GOOD, axis=1, pulse="脉冲加方向", p0="Q0.2", p1="Q0.7", dis="Q0.5")
    f, _ = mc.check(load(tmp, line(**A1)))
    check("Axis1 脉冲加方向用 Q0.7 合法", "M1" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**A1, "pulse": "双向", "p1": "Q0.3"})))
    check("Axis1 双向用 Q0.3 合法", "M1" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**A1, "pulse": "双向"})))
    check("Axis1 双向却写 Q0.7 报 M1（方式决定落点）", "M1" in codes(f))
    check("M1 文案提「方向信号」", "方向信号" in msgs(f, "M1"))
    f, _ = mc.check(load(tmp, line(**{**A1, "p1": "Q0.3"})))
    check("Axis1 脉冲加方向却写 Q0.3 报 M1", "M1" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**A1, "pulse": "正交", "p1": "Q0.3"})))
    check("Axis1 正交用 Q0.3 合法", "M1" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "axis": 1, "pulse": "单相",
                                       "p1": "Q0.1"})))
    check("Axis1 的 P1 写 Q0.1 报 M1", "M1" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "axis": 2, "p0": "Q0.3",
                                       "p1": "Q1.0", "dis": "Q0.6",
                                       "lmt_plus": "I1.1", "lmt_minus": "I1.2",
                                       "rps": "I0.6", "zp": "I0.1",
                                       "stp": "I1.3"})))
    check("Axis2 正确输出点不报 M1", "M1" not in codes(f))

    # ---- 6. M2：Axis1 吃 Axis2 ---------------------------------------- #
    print("\n== 6. M2 ==")
    a1 = dict(GOOD, axis=1, pulse="正交", p0="Q0.2", p1="Q0.3", dis="Q0.5",
              lmt_plus="I1.1", lmt_minus="I1.2", rps="I0.6", zp="I0.1",
              stp="I1.3", vb="VB1200")
    a2 = dict(GOOD, axis=2, pulse="单相", p0="Q0.3", p1="Q1.0", dis="Q0.6",
              lmt_plus="I0.4", lmt_minus="I0.7", rps="I0.0", zp="I0.2",
              stp="I1.0", vb="VB1400")
    f, _ = mc.check(load(tmp, line(**a1), line(**a2)))
    check("Axis1 正交 + 有 Axis2 报 M2", "M2" in codes(f))
    check("M2 文案说「不能使用」", "不能使用" in msgs(f, "M2"))
    check("M2 文案提 Q0.3", "Q0.3" in msgs(f, "M2"))
    f, _ = mc.check(load(tmp, line(**{**a1, "pulse": "双向"})))
    check("只有 Axis1 双向、没有 Axis2 不报 M2", "M2" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**a1, "pulse": "单相", "p1": ""}),
                         line(**a2)))
    check("Axis1 单相 + 有 Axis2 不报 M2", "M2" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**a1, "pulse": "脉冲加方向", "p1": "Q0.7"}),
                         line(**a2)))
    check("Axis1 脉冲加方向 + 有 Axis2 不报 M2", "M2" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**a1, "pulse": "双向", "p1": "Q0.7"}),
                         line(**a2)))
    check("Axis1 双向却写 Q0.7 时 M2 里点出矛盾", "方式决定落点" in msgs(f, "M2"))

    # ---- 7. M3/M4/M5：输入点 ------------------------------------------ #
    print("\n== 7. M3/M4/M5 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "lmt_plus": "I0.3"})))
    check("同轴内正限位与 ZP 撞点报 M3", "M3" in codes(f))
    check("M3 文案提「重复定义」", "重复定义" in msgs(f, "M3"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "stp": "I1.1"}),
                         line(**{**GOOD, "axis": 1, "name": "进给轴",
                                 "pulse": "单相", "p0": "Q0.2", "dis": "Q0.5",
                                 "vb": "VB1200", "lmt_plus": "I1.2",
                                 "lmt_minus": "I1.3", "rps": "I0.0",
                                 "zp": "I0.1", "stp": "I1.1"})))
    check("跨轴同点报 M3", "M3" in codes(f))
    check("跨轴文案标「跨轴」", "跨轴" in msgs(f, "M3"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "zp": "I0.4"})))
    check("ZP 用 I0.4 报 M4", "M4" in codes(f))
    check("M4 文案提 HSC0", "HSC0" in msgs(f, "M4"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "zp": "I0.3"})))
    check("ZP 用 I0.3 不报 M4", "M4" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "stp": "I7.0"})))
    check("信号板 I7.0 报 M5", "M5" in codes(f))
    check("M5 文案提信号板", "信号板" in msgs(f, "M5"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "stp": "I1.3"})))
    check("I1.3 是合法 CPU 输入", "M5" not in codes(f))

    # ---- 8. M6：速度 -------------------------------------------------- #
    print("\n== 8. M6 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 1})))
    check("脉冲 1 Hz 低于下限报 M6", "M6" in codes(f))
    check("M6 文案提 2 个脉冲", "2 个脉冲" in msgs(f, "M6"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 200000})))
    check("脉冲 200 kHz 超上限报 M6", "M6" in codes(f))
    check("M6 文案提 100,000", "100,000" in msgs(f, "M6"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 100000})))
    check("脉冲正好 100 kHz 不报", "M6" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 2, "ss_speed": 1,
                                       "jog_speed": 2, "rp_slow": 1})))
    check("脉冲正好 2 Hz 不报", "M6" not in codes(f))
    # 工程单位下 200 不该被 100 kHz 卡
    f, _ = mc.check(load(tmp, line(**{**GOOD, "unit": "工程单位", "max_speed": 200,
                                       "ss_speed": 10, "jog_speed": 50,
                                       "rp_fast": 100, "rp_slow": 10})))
    check("工程单位 200 不报 M6（不套脉冲口径）", "M6" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "unit": "工程单位", "max_speed": 1,
                                       "ss_speed": 0.5, "jog_speed": 1,
                                       "rp_slow": 0.5, "rp_fast": 1})))
    check("工程单位 1 也不报 M6", "M6" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 500, "ss_speed": 500})))
    check("SS = MAX 报 M6", "M6" in codes(f))
    check("M6 文案提 SS_SPEED", "SS_SPEED" in msgs(f, "M6"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 500, "ss_speed": 600})))
    check("SS > MAX 报 M6", "M6" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "jog_speed": 60000})))
    check("JOG_SPEED > MAX 报 M6", "M6" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "jog_inc": 0})))
    check("JOG_INCREMENT = 0 报 M6", "M6" in codes(f))
    check("M6 文案提 0.5 秒", "0.5 秒" in msgs(f, "M6"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "max_speed": 0})))
    check("MAX_SPEED = 0 报 M6", "M6" in codes(f))

    # ---- 9. M7：反冲 -------------------------------------------------- #
    print("\n== 9. M7 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "backlash": -5})))
    check("反冲 -5 报 M7", "M7" in codes(f))
    check("M7 文案提「总是正值」", "总是正值" in msgs(f, "M7"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "backlash": 0})))
    check("反冲 0 不报", "M7" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "backlash": 5})))
    check("反冲 5 不报", "M7" not in codes(f))

    # ---- 10. M8：寻参考点 --------------------------------------------- #
    print("\n== 10. M8 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_fast": 500, "rp_slow": 500})))
    check("RP_FAST = RP_SLOW 报 M8", "M8" in codes(f))
    check("M8 是 WARN 不是 ERROR",
          all(x["severity"] == "WARN" for x in f if x["code"] == "M8"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_fast": 100, "rp_slow": 500})))
    check("RP_FAST < RP_SLOW 报 M8", "M8" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_slow": 5000})))
    check("RP_SLOW 远快于 SS 报 M8", "M8" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_slow": 500})))
    check("RP_SLOW = SS 不报 M8", "M8" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_mode": 3, "zp_count": ""})))
    check("模式 3 缺 ZP 数报 M8", "M8" in codes(f))
    check("缺 ZP 数报 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "M8"))
    check("M8 文案提模式 3", "模式 3" in msgs(f, "M8"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_mode": 4, "zp_count": ""})))
    check("模式 4 缺 ZP 数报 M8", "M8" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_mode": 3, "zp_count": 2})))
    check("模式 3 给了 ZP 数不报", "M8" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_mode": 1, "zp_count": ""})))
    check("模式 1 不需要 ZP 数", "M8" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_mode": 7})))
    check("模式 7 报 M8", "M8" in codes(f))
    check("M8 文案提 4 种模式", "4 种模式" in msgs(f, "M8"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "rp_offset": 50, "rp_enable": "否"})))
    check("RP_OFFSET 非零却没使能参考点报 M8", "M8" in codes(f))
    # 绝对定位 + 参考点未使能 → 只 INFO
    f, _ = mc.check(load(tmp, line(**{**GOOD, "absolute": "是", "rp_enable": "否"})))
    info = [x for x in f if x["code"] == "M8"]
    check("绝对定位 + 未使能参考点只报 INFO",
          bool(info) and all(x["severity"] == "INFO" for x in info))
    check("INFO 文案提 LDPOS", any("LDPOS" in x["text"] for x in info))
    check("INFO 文案说「不算错」", any("不算错" in x["text"] for x in info))

    # ---- 11. M9：包络 ------------------------------------------------- #
    print("\n== 11. M9 ==")
    f, _ = mc.check(load(tmp, line(**{**GOOD, "profiles": 33})))
    check("包络 33 报 M9", "M9" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "profiles": 32})))
    check("包络 32 不报", "M9" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "steps": 17})))
    check("步数 17 报 M9", "M9" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "steps": 16})))
    check("步数 16 不报", "M9" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "profile_no": 32})))
    check("Profile 32 报 M9", "M9" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "profile_no": 31})))
    check("Profile 31 不报", "M9" not in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "profile_no": -1})))
    check("Profile -1 报 M9", "M9" in codes(f))

    # ---- 12. M10：存储区 ---------------------------------------------- #
    print("\n== 12. M10 ==")
    f, _ = mc.check(load(tmp, line(**GOOD),
                         line(**{**GOOD, "axis": 1, "pulse": "单相",
                                 "p0": "Q0.2", "dis": "Q0.5", "vb": "VB1100",
                                 "lmt_plus": "I1.1", "lmt_minus": "I1.2",
                                 "rps": "I0.0", "zp": "I0.1", "stp": "I1.3"})))
    check("两轴存储区重叠报 M10", "M10" in codes(f))
    check("M10 文案提「重叠」", "重叠" in msgs(f, "M10"))
    f, _ = mc.check(load(tmp, line(**GOOD),
                         line(**{**GOOD, "axis": 1, "pulse": "单相",
                                 "p0": "Q0.2", "dis": "Q0.5", "vb": "VB1200",
                                 "lmt_plus": "I1.1", "lmt_minus": "I1.2",
                                 "rps": "I0.0", "zp": "I0.1", "stp": "I1.3"})))
    check("VB1000-1199 与 VB1200-1399 不重叠", "M10" not in codes(f))
    f, _ = mc.check(load(tmp, line(**GOOD)), [(1100, 1200)])
    check("与 --used 重叠报 M10", "M10" in codes(f))
    check("M10 文案提「已用变量」", "已用变量" in msgs(f, "M10"))
    f, _ = mc.check(load(tmp, line(**GOOD)), [(2000, 2100)])
    check("与 --used 不重叠不报", "M10" not in codes(f))
    f, _ = mc.check(load(tmp, line(**GOOD)), [])
    check("没给 --used 不报 M10", "M10" not in codes(f))

    # ---- 13. 干净表与盲区 --------------------------------------------- #
    print("\n== 13. 干净表与盲区 ==")
    f, b = mc.check(load(tmp, line(**GOOD)))
    check("完全合法的轴没问题", f == [])
    check("完全合法的轴没盲区", b == [])
    f, b = mc.check(load(tmp, line(**{**GOOD, "accel": "", "decel": ""})))
    check("缺加减速进盲区", any("加减速" in x for x in b))
    f, b = mc.check(load(tmp, line(**{**GOOD, "ppr": ""})))
    check("缺每转脉冲进盲区", any("每转脉冲" in x for x in b))
    f, b = mc.check(load(tmp, line(**{**GOOD, "vb": "", "vb_size": ""})))
    check("缺存储区进盲区", any("存储区" in x for x in b))
    f, b = mc.check(load(tmp, line(**{**GOOD, "vb": "", "vb_size": ""})), [(0, 10)])
    check("给了 --used 但没存储区进盲区", any("--used" in x for x in b))
    f, b = mc.check(load(tmp, line(**{**GOOD, "error": ""})))
    check("缺错误代码进盲区", any("错误代码" in x for x in b))
    # 边界永远成立，绝不能出现在 blind 里
    check("BOUNDARY 写错误代码已内置 0~42",
          any("0~42" in x and "内置" in x for x in mc.BOUNDARY))
    check("BOUNDARY 不再说不内置错误码",
          not any("不内置" in x for x in mc.BOUNDARY))
    check("BOUNDARY 说映射是本包推的",
          any("按字段名推的" in x for x in mc.BOUNDARY))
    check("BOUNDARY 提软限位不判", any("软限位" in x for x in mc.BOUNDARY))
    check("BOUNDARY 提指令层看不到", any("指令层" in x for x in mc.BOUNDARY))
    check("BOUNDARY 有 10 条", len(mc.BOUNDARY) == 10)
    f, b = mc.check(load(tmp, line(**GOOD)))
    check("blind 里没有「错误代码」", not any("错误代码" in x for x in b))
    check("blind 里没有「软限位」", not any("软限位" in x for x in b))
    check("blind 里没有「指令层」", not any("指令层" in x for x in b))

    # ---- 14. 退出码 --------------------------------------------------- #
    print("\n== 14. 退出码 ==")
    good_csv = tmp / "good.csv"
    good_csv.write_text(HEADER + "\n" + line(**GOOD) + "\n", encoding="utf-8")
    rc, out = run(["check", str(good_csv)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表不出现「盲区 N 条」段", "盲区 " not in out)
    check("干净表有边界段", "边界" in out)

    bad_csv = tmp / "bad.csv"
    bad_csv.write_text(HEADER + "\n" + line(**{**GOOD, "backlash": -5}) + "\n",
                       encoding="utf-8")
    rc, out = run(["check", str(bad_csv)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")
    check("输出里有 M7", "M7" in out)

    warn_csv = tmp / "warn.csv"
    warn_csv.write_text(HEADER + "\n"
                        + line(**{**GOOD, "rp_fast": 100, "rp_slow": 500}) + "\n",
                        encoding="utf-8")
    rc, out = run(["check", str(warn_csv)])
    check("只有 WARN 也退 1", rc == 1, f"rc={rc}")

    blind_csv = tmp / "blind.csv"
    blind_csv.write_text(HEADER + "\n" + line(**{**GOOD, "accel": "", "decel": ""})
                         + "\n", encoding="utf-8")
    rc, out = run(["check", str(blind_csv)])
    check("有盲区退 2", rc == 2, f"rc={rc}")
    check("盲区段写明「不是通过」", "不是通过" in out)

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3)
    rc, _ = run(["check", str(tmp)])
    check("目录退 3", rc == 3)
    rc, _ = run(["check", str(good_csv), "--used", "乱写"])
    check("--used 解析不出退 3", rc == 3)

    # ---- 15. JSON ----------------------------------------------------- #
    print("\n== 15. JSON ==")
    rc, out = run(["check", str(bad_csv), "--json"])
    try:
        data = json.loads(out)
        ok = True
    except json.JSONDecodeError:
        data, ok = {}, False
    check("--json 能解析", ok)
    check("--json 有 rows/findings/blind", {"rows", "findings", "blind"} <= set(data))
    check("--json 带 boundary", "boundary" in data)
    check("--json 带 codes", "codes" in data)
    check("--json 的 rows 保留 axis", "axis" in data.get("rows", [{}])[0])
    check("--json 的 findings 有 severity",
          "severity" in data.get("findings", [{}])[0])

    # ---- 16. calc ----------------------------------------------------- #
    print("\n== 16. calc ==")
    rc, out = run(["calc", "--dist", "200", "--max-speed", "500",
                   "--ss-speed", "20", "--accel", "0.2", "--decel", "0.2"])
    check("calc 退 0", rc == 0)
    check("calc 算出梯形", "梯形" in out)
    check("calc 加速段 52", "= 52" in out)
    check("calc 总时间 0.592", "0.592" in out)

    rc, out = run(["calc", "--dist", "60", "--max-speed", "500",
                   "--ss-speed", "20", "--accel", "0.2", "--decel", "0.2"])
    check("短距离算成三角形", "三角形" in out)
    check("三角形峰值 380", "380" in out)
    check("三角形总时间 0.3", "0.3" in out)
    check("三角形提醒 MAX_SPEED 没用到", "根本没用到" in out)

    rc, out = run(["calc", "--dist", "200", "--max-speed", "500",
                   "--ss-speed", "20", "--accel", "0.2"])
    check("不给 --decel 时按 accel 算", rc == 0 and "0.592" in out)

    rc, out = run(["calc", "--dist", "0", "--max-speed", "500", "--accel", "0.2"])
    check("距离 0 报错文案", "距离必须大于 0" in out)
    rc, out = run(["calc", "--dist", "100", "--max-speed", "0", "--accel", "0.2"])
    check("MAX 0 报错文案", "MAX_SPEED 必须大于 0" in out)
    rc, out = run(["calc", "--dist", "100", "--max-speed", "100",
                   "--ss-speed", "100", "--accel", "0.2"])
    check("SS = MAX 报错文案", "小于 MAX_SPEED" in out)
    rc, out = run(["calc", "--dist", "100", "--max-speed", "100",
                   "--accel", "0"])
    check("ACCEL 0 报错文案", "必须大于 0" in out)

    # 对称性：距离翻倍，梯形段总时间应该变长但不到两倍
    rc1, o1 = run(["calc", "--dist", "400", "--max-speed", "500",
                   "--ss-speed", "0", "--accel", "0.2"])
    rc2, o2 = run(["calc", "--dist", "800", "--max-speed", "500",
                   "--ss-speed", "0", "--accel", "0.2"])
    m1 = re.search(r"总时间 ≈ ([\d.]+)", o1)
    m2 = re.search(r"总时间 ≈ ([\d.]+)", o2)
    check("两段都是梯形", "梯形" in o1 and "梯形" in o2)
    check("距离翻倍时间变长但小于两倍",
          bool(m1 and m2) and float(m1.group(1)) < float(m2.group(1)) < 2 * float(m1.group(1)))

    # ---- 17. map ------------------------------------------------------ #
    print("\n== 17. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 3 个轴", "3 个" in out)
    check("map 写 2 Hz~100 kHz", "100,000" in out)
    check("map 写 32 组", "32 组" in out)
    check("map 写 16 步", "16 步" in out)
    check("map 写 0~31", "0~31" in out)
    check("map 写 0.5 秒", "0.5 秒" in out)
    check("map 写三轴输出点", all(k in out for k in ("Q0.0", "Q0.2", "Q1.0")))
    check("map 写 Axis1 吃 Axis2", "不能使用" in out)
    check("map 写四种输出方式", "脉冲加方向" in out and "四种" in out)
    check("map 写 ZP 只能 I0.0~I0.3", "HSC0(I0.0)" in out)
    check("map 有 11 条规则", all(c in out for c in mc.CHECK_CODES))
    check("map 写四个易判反点", "四个最容易判反" in out)
    check("map 写点动不是按时长", "按多久走多远" in out)
    check("map 写 CTRL 用 SM0.0", "SM0.0" in out)
    check("map 写 GOTO 的 Mode 0~3", "单速连续反转" in out)
    check("map 写 C_Dir 0 正向", "0 = 正向" in out)
    check("map 写三种块都要下载", "三种都要下载" in out)

    # ---- 18. demo ----------------------------------------------------- #
    print("\n== 18. demo ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    check("demo 表头含「轴」", "轴" in out.splitlines()[0])
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(out, encoding="utf-8")
    rc2, out2 = run(["check", str(demo_csv)])
    check("demo 能被 check 吃下", rc2 == 1, f"rc={rc2}")
    check("demo 报出 M0", "M0" in out2)
    check("demo 报出 M2", "M2" in out2)
    check("demo 报出 M4", "M4" in out2)
    check("demo 报出 M6", "M6" in out2)
    check("demo 报出 M9", "M9" in out2)
    f, _ = mc.check(mc.load_rows(demo_csv)[0])
    check("demo 覆盖全部 11 个 M 代码", set(mc.CHECK_CODES) <= codes(f),
          f"只覆盖 {sorted(codes(f))}")
    check("demo 同时演示 EC2（表里确实非法）", "EC2" in codes(f))
    check("demo 同时演示 EC7（表里看着合法）", "EC7" in codes(f))

    # ---- 19. 错误代码（EC 系列） --------------------------------------- #
    print("\n== 19. 错误代码（EC 系列） ==")
    check("官方表正好 0~42 共 43 条",
          set(mc.ERROR_CODES) == set(range(43)),
          f"缺 {sorted(set(range(43)) - set(mc.ERROR_CODES))}，"
          f"多 {sorted(set(mc.ERROR_CODES) - set(range(43)))}")
    check("0 = 无错误", mc.ERROR_CODES[0] == "无错误")
    check("2 = 组态块不存在", mc.ERROR_CODES[2] == "组态块不存在")
    check("6 = 指定的曲线过多", mc.ERROR_CODES[6] == "指定的曲线过多")
    check("17 = MAX_SPEED 值非法", mc.ERROR_CODES[17] == "MAX_SPEED 值非法")
    check("26 = 轴不可用", mc.ERROR_CODES[26] == "轴不可用")
    check("33 说 RPS 未定义", "未定义 RPS 输入" in mc.ERROR_CODES[33])
    check("36 说 ZP 未定义", "未定义 ZP 输入" in mc.ERROR_CODES[36])
    check("37 说相位 A 输出冲突", "相位 A (P0)" in mc.ERROR_CODES[37])
    check("42 = SDB0 格式非法", mc.ERROR_CODES[42] == "SDB0 格式非法")
    check("保留码是 1 / 35 / 40", mc.ERR_RESERVED == (1, 35, 40))
    check("43~127 也保留", mc.ERR_RESERVED_FROM == 43 and mc.ERR_MAX == 127)
    check("2~42 里每个非保留码都归了类",
          all(e in mc.ERR_FIELD or e in mc.ERR_POS or e in mc.ERR_BLOCK
              or e in mc.ERR_CONFLICT or e in mc.ERR_UNDEF
              for e in range(2, 43) if e not in mc.ERR_RESERVED),
          f"漏了 {[e for e in range(2, 43) if e not in mc.ERR_RESERVED and e not in mc.ERR_FIELD and e not in mc.ERR_POS and e not in mc.ERR_BLOCK and e not in mc.ERR_CONFLICT and e not in mc.ERR_UNDEF]}")
    check("「值非法」正好 20 条", len(mc.ERR_FIELD) == 20, str(len(mc.ERR_FIELD)))
    check("「位置无效」正好 6 条", len(mc.ERR_POS) == 6, str(len(mc.ERR_POS)))

    check("parse_error 19", mc.parse_error("19") == 19)
    check("parse_error C_ErrorID=19", mc.parse_error("C_ErrorID=19") == 19)
    check("parse_error 错误19", mc.parse_error("错误19") == 19)
    check("parse_error #19", mc.parse_error("#19") == 19)
    check("parse_error 0", mc.parse_error("0") == 0)
    check("parse_error 空", mc.parse_error("") is None)
    check("parse_error 无", mc.parse_error("无") is None)
    check("parse_error 认不出", mc.parse_error("abc") is None)

    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "abc"})))
    check("EC0 码认不出", "EC0" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "200"})))
    check("EC0 码超 127", "EC0" in codes(f))
    check("EC0 文案提 0~127", "0~127" in msgs(f, "EC0"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "-1"})))
    check("EC0 负数也报", "EC0" in codes(f))

    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "35"})))
    check("EC1 保留码 35", "EC1" in codes(f))
    check("EC1 说保留码", "保留码" in msgs(f, "EC1"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "100"})))
    check("EC1 43~127 也报保留", "EC1" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "0"})))
    check("0 不报任何 EC", not any(c.startswith("EC") for c in codes(f)))

    # EC2：码说「值非法」，表里那一格确实非法
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "17", "max_speed": "0"})))
    check("EC2 报值非法", "EC2" in codes(f))
    check("EC2 指回 MAX_SPEED", "MAX_SPEED" in msgs(f, "EC2"))
    check("EC2 说表里就对不上", "表里就对不上" in msgs(f, "EC2"))
    check("EC2 是 ERROR", any(x["severity"] == "ERROR" for x in f if x["code"] == "EC2"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "25", "backlash": "-5"})))
    check("EC2 反冲补偿为负也对上", "EC2" in codes(f) and "正值" in msgs(f, "EC2"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "24"})))
    check("EC2 表里没有 JERK_TIME 这一列也照报", "EC2" in codes(f))
    check("EC2 说本表没有这一列", "本表没有" in msgs(f, "EC2"))

    # EC7：码说「值非法」，表里那一格看着合法 → 怀疑块不一致
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "17"})))
    check("EC7 表里合法时报不一致", "EC7" in codes(f))
    check("EC7 说重下组态块", "重下一次" in msgs(f, "EC7"))
    check("EC7 是 WARN", any(x["severity"] == "WARN" for x in f if x["code"] == "EC7"))

    # EC3：位置值不是输入点
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "27"})))
    check("EC3 位置无效", "EC3" in codes(f))
    check("EC3 说位置值不是输入点", "位置值" in msgs(f, "EC3"))

    # EC4：组态块层
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "2"})))
    check("EC4 组态块不存在", "EC4" in codes(f))
    check("EC4 说没下载", "没下载" in msgs(f, "EC4"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "4"})))
    check("EC4 组态块超 V 区", "EC4" in codes(f))

    # EC5：冲突与不可用
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "26"})))
    check("EC5 轴不可用", "EC5" in codes(f))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "38"}),
                         line(**{**GOOD, "axis": 1, "pulse": "双向", "p0": "Q0.2",
                                 "p1": "Q0.3", "dis": "Q0.5", "vb": "VB1200",
                                 "lmt_plus": "I1.1", "lmt_minus": "I1.2",
                                 "rps": "I0.0", "zp": "I0.1", "stp": "I1.3"}),
                         line(**{**GOOD, "axis": 2, "p0": "Q0.3", "p1": "Q1.0",
                                 "dis": "Q0.6", "vb": "VB1400", "stp": "",
                                 "lmt_plus": "", "lmt_minus": "",
                                 "rps": "I0.7", "zp": "I0.4"})))
    check("EC5 联动提 Axis1 吃 Axis2", "同一件事" in msgs(f, "EC5"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "38"})))
    check("没有 Axis1 时不硬扯联动", "同一件事" not in msgs(f, "EC5"))

    # EC6：输入未定义
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "33", "rps": ""})))
    check("EC6 RPS 未定义", "EC6" in codes(f))
    check("EC6 说这一格现在是空的", "（空）" in msgs(f, "EC6"))
    f, _ = mc.check(load(tmp, line(**{**GOOD, "error": "36", "zp": ""})))
    check("EC6 ZP 未定义", "EC6" in codes(f))

    # codes 子命令
    rc, out = run(["codes"])
    check("codes 退 0", rc == 0)
    check("codes 打 0 与 42", "无错误" in out and "SDB0 格式非法" in out)
    check("codes 打 43~127 保留", "43~127" in out)
    check("codes 全表 43 行",
          sum(1 for ln in out.splitlines() if re.match(r"\s+\d+  ", ln)) >= 43)
    check("codes 带回查表", "回查组态表哪一格" in out)

    rc, out = run(["codes", "19"])
    check("codes 19 退 0", rc == 0)
    check("codes 19 说 RP_FAST 值非法", "RP_FAST 值非法" in out)
    check("codes 19 指回 rp_fast 列", "rp_fast" in out)

    rc, out = run(["codes", "17", "18"])
    check("codes 多个码一起查", "MAX_SPEED 值非法" in out and "SS_SPD 值非法" in out)

    rc, _o, err = run_both(["codes", "200"])
    check("codes 200 退 3", rc == 3)
    check("codes 200 的报错走 stderr", "超出 0~127" in err)

    rc, out = run(["codes", "--field", "max_speed"])
    check("codes --field 反查退 0", rc == 0)
    check("反查 max_speed 找到 17", "17" in out and "MAX_SPEED 值非法" in out)
    rc, out = run(["codes", "--field", "zzz"])
    check("反查不存在的格不崩", rc == 0 and "没有哪个码" in out)
    rc, _o, err = run_both(["codes", "19", "--field", "max_speed"])
    check("反查与单查同时给退 3", rc == 3)

    # ---- 20. 文档与源码一致 ------------------------------------------- #
    print("\n== 19. 文档与源码一致 ==")
    doc_codes = set(re.findall(r"\*\*(M\d+)\*\*", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == set(mc.CHECK_CODES),
          f"文档多 {sorted(doc_codes - set(mc.CHECK_CODES))}，"
          f"源码多 {sorted(set(mc.CHECK_CODES) - doc_codes)}")
    check("每个代码都被跑到过", SEEN == set(mc.ALL_CODES),
          f"没跑到 {sorted(set(mc.ALL_CODES) - SEEN)}")
    check("文档写 3 个轴", "3 个" in DOC)
    check("文档写 2 Hz~100 kHz", "100,000" in DOC)
    check("文档写 32 组 × 16 步", "32 组" in DOC and "16 步" in DOC)
    check("文档写点动 0.5 秒", "0.5 秒" in DOC)
    check("文档写反冲补偿总是正值", "总是正值" in DOC)
    check("文档写 Axis1 吃 Axis2", "不能使用" in DOC)
    check("文档写 ZP 只能 I0.0~I0.3", "HSC0(I0.0)" in DOC)
    check("文档写输入点范围", "I1.0-I1.3" in DOC)
    check("文档写绝对定位只报 INFO", "INFO" in DOC)
    check("文档写错误代码是图片", "图片" in DOC)
    check("文档写软限位不判", "软限位" in DOC)
    check("文档有来源分级表", "来源分级" in DOC)
    check("文档写四种输出方式", "四种" in DOC and "脉冲加方向" in DOC)
    check("文档写方式决定落点", "方式决定落点" in DOC)
    check("文档写 Q0.7 与 Q0.3 的区别", "Q0.7" in DOC and "Q0.3" in DOC)
    check("文档写 calc 的公式", "a_acc = (MAX − SS) / ACCEL_TIME" in DOC)
    check("源码 docstring 列了 M0-M10", all(c in SRC for c in mc.CHECK_CODES))
    check("源码 docstring 列了 EC0-EC7", all(c in SRC for c in mc.ERR_CODES))
    check("源码 docstring 写明退出码约定", "2 没查出问题但有盲区" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          not any("表里没有" in x for x in mc.BOUNDARY))

    doc_ec = set(re.findall(r"\*\*(EC\d)\*\*", DOC))
    check("文档里的 EC 代码与 ERR_CODES 完全一致", doc_ec == set(mc.ERR_CODES),
          f"文档多 {sorted(doc_ec - set(mc.ERR_CODES))}，"
          f"源码多 {sorted(set(mc.ERR_CODES) - doc_ec)}")
    check("文档写 0~42", "0~42" in DOC)
    check("文档写 43~127 保留", "43~127" in DOC)
    check("文档说来源是两张 JPEG 图", "两张 JPEG" in DOC)
    check("文档说映射是本包推的", "按字段名推" in DOC)
    check("文档写 EC7 的诊断意义", "不是这张表对应的组态块" in DOC)
    check("文档提醒位置值不是输入点", "位置值" in DOC and "输入点地址" in DOC)
    check("文档全表 43 行都在",
          all(f"| {e} |" in DOC for e in range(43)),
          f"缺 {[e for e in range(43) if f'| {e} |' not in DOC]}")
    check("文档里每个码的说明与源码一致",
          all(_nq(mc.ERROR_CODES[e]) in _nq(DOC) for e in range(43)),
          f"对不上 {[e for e in range(43) if _nq(mc.ERROR_CODES[e]) not in _nq(DOC)]}")
    check("文档写 codes 的三种用法",
          "codes --field" in DOC and "codes 19" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
