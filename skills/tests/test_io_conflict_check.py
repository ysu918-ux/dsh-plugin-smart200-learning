#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_io_conflict_check.py — I/O 点占用总账与跨功能冲突的回归。

钉八类事：

1. **第三个脉冲通道是 Q0.3 不是 Q0.2**，第 4 路（ST60 + V2.8）才是 Q0.2。
2. **轴号与脉冲通道号不是顺着排的**：Axis1 的 P0 落在 Q0.2（通道 3 的点），
   Axis2 的 P0 才是 Q0.3（通道 2 的点）。所以「轴 N 就用通道 N」是错的。
3. **Axis1 组态为双向/正交时 P1 落 Q0.3，撞 Axis2 的 P0**（此时 Axis2 不能用）。
4. **PTO_n 与 Axis_n 编号相同、落同一点是同层映射，不算冲突**；
   编号不同才是真抢点（`same_channel` 只认编号）。
5. **I0.1 双占**（HSC0 方向 / HSC1 唯一时钟）、**I0.0~I0.3 既是 HSC 时钟
   又是轴限位可选点**；HSC1/HSC3 只有一个点，所以只能模式 0。
6. **X3 / X4 是叠加用途，一个点只报一次**（v5.44.0 修：早先按占用者个数重复报）；
   X1 / X2 是互斥占用，每对都报。
7. **点写错要先拦**：输出功能给 I 点、输入功能给 Q 点、PTO 的点写成别的点、
   HSC 的点超出该模式、轴的点不在 P0/P1/DIS 里——都归 X0。
8. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十五次钉这条）。

跑法：python tests/test_io_conflict_check.py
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

import io_conflict_check as ic  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "io-conflict.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "io_conflict_check.py").read_text(encoding="utf-8")

HEADER = "功能,参数,点,说明"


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
    data, err = ic.load_rows(p)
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
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = ic.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="iocc_"))

    # ---------------------------------------------------------------- 一、常量表
    ok("PTO0 是 Q0.0", ic.PULSE_POINT["PTO0"] == "Q0.0")
    ok("PTO1 是 Q0.1", ic.PULSE_POINT["PTO1"] == "Q0.1")
    ok("**PTO2 是 Q0.3 不是 Q0.2**", ic.PULSE_POINT["PTO2"] == "Q0.3",
       ic.PULSE_POINT["PTO2"])
    ok("PTO3（第 4 路）才是 Q0.2", ic.PULSE_POINT["PTO3"] == "Q0.2")
    ok("PWM 与 PTO 同点：PWM0 = Q0.0", ic.PULSE_POINT["PWM0"] == "Q0.0")
    ok("PWM 与 PTO 同点：PWM2 = Q0.3", ic.PULSE_POINT["PWM2"] == "Q0.3")
    ok("PWM 与 PTO 同点：PWM3 = Q0.2", ic.PULSE_POINT["PWM3"] == "Q0.2")
    ok("脉冲点表共 8 个键", len(ic.PULSE_POINT) == 8)

    ok("Axis0 P0 = Q0.0", ic.AXIS["AXIS0"]["P0"] == "Q0.0")
    ok("Axis0 P1 = Q0.1（两种方式同点）",
       ic.AXIS["AXIS0"]["P1_PD"] == ic.AXIS["AXIS0"]["P1_DUAL"] == "Q0.1")
    ok("Axis0 DIS = Q0.4", ic.AXIS["AXIS0"]["DIS"] == "Q0.4")
    ok("**Axis1 P0 = Q0.2**（通道 3 的点）", ic.AXIS["AXIS1"]["P0"] == "Q0.2")
    ok("Axis1 P1（脉冲加方向）= Q0.7", ic.AXIS["AXIS1"]["P1_PD"] == "Q0.7")
    ok("**Axis1 P1（双向/正交）= Q0.3**", ic.AXIS["AXIS1"]["P1_DUAL"] == "Q0.3")
    ok("Axis1 DIS = Q0.5", ic.AXIS["AXIS1"]["DIS"] == "Q0.5")
    ok("**Axis2 P0 = Q0.3**（与 Axis1 双向的 P1 同点）",
       ic.AXIS["AXIS2"]["P0"] == "Q0.3")
    ok("Axis2 P1 = Q1.0", ic.AXIS["AXIS2"]["P1_PD"] == "Q1.0")
    ok("Axis2 DIS = Q0.6", ic.AXIS["AXIS2"]["DIS"] == "Q0.6")
    ok("三个轴、P0 两两不同",
       len({ic.AXIS[k]["P0"] for k in ic.AXIS}) == 3)

    ok("HSC0 时钟 I0.0", ic.HSC_BASE["HSC0"] == "I0.0")
    ok("HSC1 时钟 I0.1", ic.HSC_BASE["HSC1"] == "I0.1")
    ok("HSC2 时钟 I0.2", ic.HSC_BASE["HSC2"] == "I0.2")
    ok("HSC3 时钟 I0.3", ic.HSC_BASE["HSC3"] == "I0.3")
    ok("HSC4 时钟 I0.6", ic.HSC_BASE["HSC4"] == "I0.6")
    ok("HSC5 时钟 I1.0", ic.HSC_BASE["HSC5"] == "I1.0")
    ok("**HSC0 方向是 I0.1 = HSC1 的时钟**", ic.HSC_DIR["HSC0"] == "I0.1")
    ok("**HSC2 方向是 I0.3 = HSC3 的时钟**", ic.HSC_DIR["HSC2"] == "I0.3")
    ok("HSC4 方向 I0.7", ic.HSC_DIR["HSC4"] == "I0.7")
    ok("HSC5 方向 I1.1", ic.HSC_DIR["HSC5"] == "I1.1")
    ok("HSC0 复位 I0.4", ic.HSC_RST["HSC0"] == "I0.4")
    ok("HSC2 复位 I0.5", ic.HSC_RST["HSC2"] == "I0.5")
    ok("HSC4 复位 I1.2", ic.HSC_RST["HSC4"] == "I1.2")
    ok("HSC5 复位 I1.3", ic.HSC_RST["HSC5"] == "I1.3")
    ok("**HSC1 与 HSC3 没有方向/复位点**（只能模式 0）",
       "HSC1" not in ic.HSC_DIR and "HSC3" not in ic.HSC_DIR
       and "HSC1" not in ic.HSC_RST and "HSC3" not in ic.HSC_RST)
    ok("模式只有 8 种", ic.HSC_MODES == {0, 1, 3, 4, 6, 7, 9, 10})
    ok("带方向的模式 3/4/6/7/9/10", ic.MODES_WITH_DIR == {3, 4, 6, 7, 9, 10})
    ok("带复位的模式 1/4/7/10", ic.MODES_WITH_RST == {1, 4, 7, 10})

    # ---------------------------------------------------------------- 二、归一化
    ok("norm_point('q0.0')", ic.norm_point("q0.0") == "Q0.0")
    ok("norm_point('Q 1.3')", ic.norm_point("Q 1.3") == "Q1.3")
    ok("norm_point('Q01.5') 去掉前导零", ic.norm_point("Q01.5") == "Q1.5")
    ok("norm_point('X0.0') 不是 I/Q", ic.norm_point("X0.0") is None)
    ok("norm_point('Q0.8') 位号越界", ic.norm_point("Q0.8") is None)
    ok("norm_point(None)", ic.norm_point(None) is None)
    ok("split_points 空格分隔", ic.split_points("I0.0 I0.1") == ["I0.0", "I0.1"])
    ok("split_points 分号", ic.split_points("I0.0;I0.1") == ["I0.0", "I0.1"])
    ok("split_points 中文顿号", ic.split_points("I0.0、I0.1") == ["I0.0", "I0.1"])
    ok("split_points 逗号", ic.split_points("I0.0,I0.1") == ["I0.0", "I0.1"])
    ok("split_points 丢掉认不出的", ic.split_points("I0.0,乱写") == ["I0.0"])
    ok("split_points(None) 空", ic.split_points(None) == [])

    ok("norm_func('PTO0')", ic.norm_func("PTO0") == (ic.CAT_PULSE, "PTO0"))
    ok("norm_func('pwm2')", ic.norm_func("pwm2") == (ic.CAT_PULSE, "PWM2"))
    ok("norm_func('Axis1')", ic.norm_func("Axis1") == (ic.CAT_AXIS, "AXIS1"))
    ok("norm_func('HSC5')", ic.norm_func("HSC5") == (ic.CAT_HSC, "HSC5"))
    ok("norm_func('DO')", ic.norm_func("DO") == (ic.CAT_DO, "DO"))
    ok("norm_func('输出')", ic.norm_func("输出") == (ic.CAT_DO, "DO"))
    ok("norm_func('DI')", ic.norm_func("DI") == (ic.CAT_DI, "DI"))
    ok("norm_func('限位')", ic.norm_func("限位") == (ic.CAT_AXISIN, "LIMIT"))
    ok("norm_func('STP')", ic.norm_func("STP") == (ic.CAT_AXISIN, "LIMIT"))
    ok("norm_func('参考点') 是 HOME 不是 LIMIT",
       ic.norm_func("参考点") == (ic.CAT_AXISIN, "HOME"))
    ok("norm_func('零脉冲')", ic.norm_func("零脉冲") == (ic.CAT_AXISIN, "ZP"))
    ok("norm_func('乱写') 认不出", ic.norm_func("乱写") is None)
    ok("norm_func(None)", ic.norm_func(None) is None)
    ok("LIMIT 与 HOME 是两个名字（同点才判冲突）",
       ic.norm_func("LIMIT")[1] != ic.norm_func("HOME")[1])

    ok("norm_axis_mode 空 → 脉冲加方向", ic.norm_axis_mode("") == "PD")
    ok("norm_axis_mode('单相')", ic.norm_axis_mode("单相") == "SINGLE")
    ok("norm_axis_mode('脉冲加方向')", ic.norm_axis_mode("脉冲加方向") == "PD")
    ok("norm_axis_mode('双向')", ic.norm_axis_mode("双向") == "DUAL")
    ok("norm_axis_mode('正交')", ic.norm_axis_mode("正交") == "DUAL")
    ok("norm_axis_mode('A/B相')", ic.norm_axis_mode("A/B相") == "DUAL")
    ok("norm_axis_mode('乱写') 认不出", ic.norm_axis_mode("乱写") is None)

    ok("norm_hsc_mode 空 → 模式 0", ic.norm_hsc_mode("") == 0)
    ok("norm_hsc_mode('4')", ic.norm_hsc_mode("4") == 4)
    ok("norm_hsc_mode('10')", ic.norm_hsc_mode("10") == 10)
    ok("norm_hsc_mode('2') 不存在", ic.norm_hsc_mode("2") is None)
    ok("norm_hsc_mode('12') 不存在", ic.norm_hsc_mode("12") is None)
    ok("norm_hsc_mode('十一') 不是数字", ic.norm_hsc_mode("十一") is None)

    # ---------------------------------------------------------------- 三、展开
    pts, err = ic.expand("PTO2", ic.CAT_PULSE, "", [])
    ok("expand PTO2 → Q0.3", pts == ["Q0.3"] and err is None)
    pts, err = ic.expand("AXIS1", ic.CAT_AXIS, "单相", [])
    ok("Axis1 单相 → P0 + DIS", pts == ["Q0.2", "Q0.5"], pts)
    pts, err = ic.expand("AXIS1", ic.CAT_AXIS, "脉冲加方向", [])
    ok("Axis1 脉冲加方向 → P1 落 Q0.7", pts == ["Q0.2", "Q0.5", "Q0.7"], pts)
    pts, err = ic.expand("AXIS1", ic.CAT_AXIS, "双向", [])
    ok("**Axis1 双向 → P1 落 Q0.3**", pts == ["Q0.2", "Q0.5", "Q0.3"], pts)
    pts, err = ic.expand("AXIS1", ic.CAT_AXIS, "正交", [])
    ok("Axis1 正交与双向落点相同", pts == ["Q0.2", "Q0.5", "Q0.3"], pts)
    pts, err = ic.expand("AXIS0", ic.CAT_AXIS, "", [])
    ok("Axis0 不写方式按脉冲加方向", pts == ["Q0.0", "Q0.4", "Q0.1"], pts)
    pts, err = ic.expand("AXIS2", ic.CAT_AXIS, "双向", [])
    ok("Axis2 双向 P1 = Q1.0", pts == ["Q0.3", "Q0.6", "Q1.0"], pts)
    pts, err = ic.expand("AXIS0", ic.CAT_AXIS, "乱写", [])
    ok("Axis 方式认不出要报错", pts == [] and err and "认不出" in err)

    pts, err = ic.expand("HSC0", ic.CAT_HSC, "0", [])
    ok("HSC0 模式 0 只有时钟", pts == ["I0.0"], pts)
    pts, err = ic.expand("HSC0", ic.CAT_HSC, "1", [])
    ok("HSC0 模式 1 加复位", pts == ["I0.0", "I0.4"], pts)
    pts, err = ic.expand("HSC0", ic.CAT_HSC, "4", [])
    ok("HSC0 模式 4 加方向与复位", pts == ["I0.0", "I0.1", "I0.4"], pts)
    pts, err = ic.expand("HSC1", ic.CAT_HSC, "4", [])
    ok("**HSC1 模式 4 也只有 I0.1**（没有方向/复位点）", pts == ["I0.1"], pts)
    pts, err = ic.expand("HSC3", ic.CAT_HSC, "10", [])
    ok("**HSC3 模式 10 也只有 I0.3**", pts == ["I0.3"], pts)
    pts, err = ic.expand("HSC5", ic.CAT_HSC, "7", [])
    ok("HSC5 模式 7 → I1.0 I1.1 I1.3", pts == ["I1.0", "I1.1", "I1.3"], pts)
    pts, err = ic.expand("HSC0", ic.CAT_HSC, "2", [])
    ok("HSC 模式 2 要报错", pts == [] and err and "只有" in err)
    pts, err = ic.expand("DO", ic.CAT_DO, "", [])
    ok("DO 不给点要报错", pts == [] and err and "必须" in err)
    pts, err = ic.expand("DO", ic.CAT_DO, "", ["Q0.5"])
    ok("DO 给了点就用它", pts == ["Q0.5"] and err is None)

    # ---------------------------------------------------------------- 四、点写错
    ok("PTO1 写成 Q0.2 要拦",
       ic.validate_points("PTO1", ic.CAT_PULSE, "", ["Q0.2"]) is not None)
    ok("PTO1 写成 Q0.1 放行",
       ic.validate_points("PTO1", ic.CAT_PULSE, "", ["Q0.1"]) is None)
    ok("PTO2 写成 Q0.2 要拦（第三个通道不是 Q0.2）",
       ic.validate_points("PTO2", ic.CAT_PULSE, "", ["Q0.2"]) is not None)
    ok("DO 写 I 点要拦",
       ic.validate_points("DO", ic.CAT_DO, "", ["I0.5"]) is not None)
    ok("DI 写 Q 点要拦",
       ic.validate_points("DI", ic.CAT_DI, "", ["Q0.5"]) is not None)
    ok("DO 写 Q 点放行",
       ic.validate_points("DO", ic.CAT_DO, "", ["Q0.5"]) is None)
    ok("HSC0 模式 0 写 I0.4 要拦（模式 0 没有复位）",
       ic.validate_points("HSC0", ic.CAT_HSC, "0", ["I0.4"]) is not None)
    ok("HSC0 模式 1 写 I0.4 放行",
       ic.validate_points("HSC0", ic.CAT_HSC, "1", ["I0.4"]) is None)
    ok("Axis0 写 Q0.6 要拦（那是 Axis2 的 DIS）",
       ic.validate_points("AXIS0", ic.CAT_AXIS, "双向", ["Q0.6"]) is not None)
    ok("Axis0 写 Q0.4 放行",
       ic.validate_points("AXIS0", ic.CAT_AXIS, "双向", ["Q0.4"]) is None)
    ok("LIMIT 写 Q 点要拦",
       ic.validate_points("LIMIT", ic.CAT_AXISIN, "", ["Q0.5"]) is not None)
    ok("不给点时 validate 直接放行（交给 expand 管）",
       ic.validate_points("DO", ic.CAT_DO, "", []) is None)

    # ---------------------------------------------------------------- 五、同层映射
    def u(cat, func, param=""):
        return {"cat": cat, "func": func, "param": param, "raw": func}

    ok("**PTO0 与 Axis0 同层映射**",
       ic.same_channel(u(ic.CAT_PULSE, "PTO0"), u(ic.CAT_AXIS, "AXIS0")))
    ok("**PTO2 与 Axis2 同层映射**",
       ic.same_channel(u(ic.CAT_PULSE, "PTO2"), u(ic.CAT_AXIS, "AXIS2")))
    ok("**PTO2 与 Axis1 不是同层**（Axis1 的 P0 是 Q0.2）",
       not ic.same_channel(u(ic.CAT_PULSE, "PTO2"), u(ic.CAT_AXIS, "AXIS1")))
    ok("**PTO3 与 Axis1 不是同层**（编号 3 vs 1）",
       not ic.same_channel(u(ic.CAT_PULSE, "PTO3"), u(ic.CAT_AXIS, "AXIS1")))
    ok("PTO1 与 Axis0 不是同层",
       not ic.same_channel(u(ic.CAT_PULSE, "PTO1"), u(ic.CAT_AXIS, "AXIS0")))
    ok("PTO0 与 PWM0 不是同层（同一路不能既 PTO 又 PWM）",
       not ic.same_channel(u(ic.CAT_PULSE, "PTO0"), u(ic.CAT_PULSE, "PWM0")))
    ok("顺序无关（Axis0 在前也一样）",
       ic.same_channel(u(ic.CAT_AXIS, "AXIS0"), u(ic.CAT_PULSE, "PTO0")))

    # ---------------------------------------------------------------- 六、check
    rows = load(tmp, "PTO0,,,", "Axis0,脉冲加方向,,", "HSC2,0,,",
                "DO,,Q0.5,", "DI,,I0.3,")
    f, b = ic.check(rows)
    hard = [x for x in f if x["severity"] in ("ERROR", "WARN")]
    ok("干净表没有 ERROR/WARN", not hard, hard)
    ok("干净表没有盲区", not b, b)
    ok("干净表仍有 X6 汇总", "X6" in codes(f))
    ok("PTO0 与 Axis0 撞 Q0.0 但不算冲突",
       not of(f, "X1"), text_of(f, "X1"))

    rows = load(tmp, "Axis1,双向,,", "Axis2,脉冲加方向,,")
    f, b = ic.check(rows)
    ok("**Axis1 双向 + Axis2 → X1 在 Q0.3**",
       any(x["subject"] == "Q0.3" for x in of(f, "X1")),
       [(x["subject"], x["msg"]) for x in of(f, "X1")])
    ok("Axis1/Axis2 冲突的说明提到 Axis2 不能用",
       "Axis2 不能使用" in text_of(f, "X1"))
    ok("Axis1/Axis2 冲突给出改法（脉冲加方向）",
       "脉冲加方向" in text_of(f, "X1"))

    rows = load(tmp, "Axis1,脉冲加方向,,", "Axis2,脉冲加方向,,")
    f, b = ic.check(rows)
    ok("Axis1 改成脉冲加方向后 Q0.3 不再冲突",
       not any(x["subject"] == "Q0.3" for x in of(f, "X1")),
       [(x["subject"], x["msg"]) for x in of(f, "X1")])

    rows = load(tmp, "PTO3,,,", "Axis1,脉冲加方向,,")
    f, b = ic.check(rows)
    ok("**PTO3 + Axis1 → X1 在 Q0.2**",
       any(x["subject"] == "Q0.2" for x in of(f, "X1")))
    ok("PTO3/Axis1 冲突说明提到轴号与通道号不是顺着排",
       "不是顺着排" in text_of(f, "X1"))

    rows = load(tmp, "PTO2,,,", "Axis1,双向,,")
    f, b = ic.check(rows)
    ok("**PTO2 + Axis1 双向 → X1 在 Q0.3**",
       any(x["subject"] == "Q0.3" for x in of(f, "X1")))
    ok("PTO2/Axis1 冲突说清轴把它当 P1 不是 P0",
       "P1" in text_of(f, "X1") and "第二路脉冲" in text_of(f, "X1"))

    rows = load(tmp, "PTO0,,,", "PWM0,,,")
    f, b = ic.check(rows)
    ok("**PTO0 + PWM0 → X1**（同一路不能既 PTO 又 PWM）",
       any(x["subject"] == "Q0.0" for x in of(f, "X1")))
    ok("PTO/PWM 冲突说明提到 bit6", "bit6" in text_of(f, "X1"))

    rows = load(tmp, "HSC0,4,,", "HSC1,0,,")
    f, b = ic.check(rows)
    ok("**HSC0 模式 4 + HSC1 → X2 在 I0.1**",
       any(x["subject"] == "I0.1" for x in of(f, "X2")))
    ok("HSC0/HSC1 冲突说清 HSC1 只有这一个点",
       "唯一的时钟输入" in text_of(f, "X2"))
    ok("HSC0/HSC1 冲突给出改法（HSC0 改模式 0/1）",
       "模式 0 / 1" in text_of(f, "X2"))

    rows = load(tmp, "HSC2,4,,", "HSC3,0,,")
    f, b = ic.check(rows)
    ok("**HSC2 模式 4 + HSC3 → X2 在 I0.3**",
       any(x["subject"] == "I0.3" for x in of(f, "X2")))
    ok("HSC2/HSC3 冲突说清 HSC3 只有这一个点",
       "HSC3 只有这一个点" in text_of(f, "X2"))

    rows = load(tmp, "HSC0,4,,", "HSC1,4,,")
    f, b = ic.check(rows)
    ok("HSC0 与 HSC1 都做模式 4 只报一次 I0.1",
       len([x for x in of(f, "X2") if x["subject"] == "I0.1"]) == 1)

    rows = load(tmp, "HSC0,0,,", "LIMIT,,I0.0,")
    f, b = ic.check(rows)
    ok("**HSC 时钟被当轴限位 → X2 在 I0.0**",
       any(x["subject"] == "I0.0" for x in of(f, "X2")))
    ok("HSC/轴输入冲突说清 I0.0~I0.3 双重身份",
       "既是 HSC0~HSC3 的时钟输入" in text_of(f, "X2"))
    ok("HSC/轴输入冲突提醒 ZP 例外",
       "ZP" in text_of(f, "X2"))

    rows = load(tmp, "LIMIT,,I0.5,", "HOME,,I0.5,")
    f, b = ic.check(rows)
    ok("**限位与参考点同点 → X2**",
       any(x["subject"] == "I0.5" for x in of(f, "X2")))
    ok("同点两种轴输入冲突说清同一输入点不能重复定义",
       "不能被重复定义" in text_of(f, "X2"))

    rows = load(tmp, "PTO0,,,", "Axis0,脉冲加方向,,", "DO,,Q0.0,")
    f, b = ic.check(rows)
    ok("**脉冲点被当普通线圈 → X3**", "X3" in codes(f))
    ok("**X3 一个点只报一次**（不按占用者个数重复）",
       len([x for x in of(f, "X3") if x["subject"] == "Q0.0"]) == 1,
       [x["msg"] for x in of(f, "X3")])
    ok("X3 说明提到走走停停", "走走停停" in text_of(f, "X3"))
    ok("X3 是 WARN", all(x["severity"] == "WARN" for x in of(f, "X3")))
    ok("X3 的说明列出占用的功能",
       "PTO0" in text_of(f, "X3") and "Axis0" in text_of(f, "X3"))

    rows = load(tmp, "HSC0,4,,", "HSC1,0,,", "DI,,I0.1,")
    f, b = ic.check(rows)
    ok("**HSC 点被当普通输入读 → X4**", "X4" in codes(f))
    ok("**X4 一个点只报一次**",
       len([x for x in of(f, "X4") if x["subject"] == "I0.1"]) == 1,
       [x["msg"] for x in of(f, "X4")])
    ok("X4 说清这是允许的（同一路电平）",
       "是允许的" in text_of(f, "X4"))
    ok("X4 是 WARN", all(x["severity"] == "WARN" for x in of(f, "X4")))

    rows = load(tmp, "PTO0,,,", "PTO0,,,")
    f, b = ic.check(rows)
    ok("**同一通道登记两次 → X5**", "X5" in codes(f))
    ok("X5 指出与第几行重复", "第 2 行" in text_of(f, "X5"))

    rows = load(tmp, "Axis0,单相,,", "Axis0,双向,,")
    f, b = ic.check(rows)
    ok("**同一个轴写两行（方式不同也算）→ X5**", "X5" in codes(f))

    rows = load(tmp, "DO,,Q0.5,", "DO,,Q0.6,")
    f, b = ic.check(rows)
    ok("**两个 DO 在不同点不算重复**（v5.44.0 修的假阳性）",
       "X5" not in codes(f), text_of(f, "X5"))
    ok("两个 DO 不同点也不报 X1", "X1" not in codes(f))

    rows = load(tmp, "DO,,Q0.5,", "DO,,Q0.5,")
    f, b = ic.check(rows)
    ok("两个 DO 在同一个点算重复（双线圈）", "X5" in codes(f))

    rows = load(tmp, "坏行,,,")
    f, b = ic.check(rows)
    ok("功能认不出 → X0", "X0" in codes(f))
    ok("X0 提示可写哪些功能", "PTO0~PTO3" in text_of(f, "X0"))

    rows = load(tmp, "Axis0,乱写,,")
    f, b = ic.check(rows)
    ok("Axis 方式认不出 → X0", "X0" in codes(f))
    ok("X0 说清方式决定 P1 落点",
       "P1 落在哪个点" in text_of(f, "X0"))

    rows = load(tmp, "PTO1,,Q0.2,")
    f, b = ic.check(rows)
    ok("脉冲点写错 → X0", "X0" in codes(f))
    ok("X0 指出 PTO1 的固定点是 Q0.1",
       "固定的 Q0.1" in text_of(f, "X0"))
    ok("点写错的行不进占用表（不产生假冲突）",
       not of(f, "X1") and not of(f, "X2"))

    rows = load(tmp, "DO,,I0.5,")
    f, b = ic.check(rows)
    ok("输出功能给 I 点 → X0", "X0" in codes(f))
    ok("X0 说清 I 是输入区", "I 是输入区" in text_of(f, "X0"))

    rows = load(tmp, "DI,,Q0.5,")
    f, b = ic.check(rows)
    ok("输入功能给 Q 点 → X0", "X0" in codes(f))
    ok("X0 说清 Q 是输出区", "Q 是输出区" in text_of(f, "X0"))

    rows = load(tmp, "HSC0,0,,", "HSC0,0,,")
    f, b = ic.check(rows)
    ok("HSC 通道登记两次 → X5", "X5" in codes(f))

    # ---------------------------------------------------------------- 七、汇总
    rows = load(tmp, "PTO0,,,", "Axis0,脉冲加方向,,")
    f, b = ic.check(rows)
    x6 = of(f, "X6")
    ok("X6 是 INFO", all(x["severity"] == "INFO" for x in x6))
    ok("X6 覆盖每个被占的点", {x["subject"] for x in x6}
       == {"Q0.0", "Q0.1", "Q0.4"}, {x["subject"] for x in x6})
    ok("X6 数出 Q0.0 有 2 个声明",
       any(x["subject"] == "Q0.0" and "2 个功能" in x["msg"] for x in x6))
    ok("X6 按点号排序（I 在前、Q 在后）",
       [x["subject"] for x in x6] == sorted(
           [x["subject"] for x in x6], key=ic._point_key))

    ok("_point_key 把 I 排前面", ic._point_key("I1.3") < ic._point_key("Q0.0"))
    ok("_point_key 按字节再按位",
       ic._point_key("Q0.2") < ic._point_key("Q0.7"))
    ok("_point_key 先比字节号再比位号",
       ic._point_key("I1.0") > ic._point_key("I0.7"))

    # ---------------------------------------------------------------- 八、盲区
    rows = load(tmp, "DO,,Q0.5,", "DI,,I0.3,")
    f, b = ic.check(rows)
    ok("只有普通 I/O → 有盲区", bool(b), b)
    ok("盲区说清跨功能冲突查不了",
       any("跨功能冲突" in x for x in b))
    ok("只有普通 I/O 时不报问题",
       not [x for x in f if x["severity"] in ("ERROR", "WARN")])

    rows = load(tmp, "HSC2,0,,")
    f, b = ic.check(rows)
    ok("有 HSC 行就不报那条盲区", not b, b)

    # ---------------------------------------------------------------- 九、退出码
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\nPTO0,,,\nAxis0,脉冲加方向,,\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    ok("**干净表退 0（边界说明不算盲区，第十五次钉这条）**", rc == 0, rc)
    ok("干净表打印「没有发现问题」", "没有发现问题" in out)
    ok("干净表仍渲染边界一节", "边界（永远成立，不算盲区）" in out)

    p = tmp / "bad.csv"
    p.write_text(HEADER + "\nAxis1,双向,,\nAxis2,脉冲加方向,,\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    ok("有 ERROR 退 1", rc == 1, rc)
    ok("有问题时打印条数", "发现 1 条问题" in out or "发现 " in out)

    p = tmp / "blind.csv"
    p.write_text(HEADER + "\nDO,,Q0.5,\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    ok("**有盲区退 2（不是通过）**", rc == 2, rc)
    ok("盲区在输出里单列", "没查到（盲区）" in out)

    rc, out = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在退 3", rc == 3, rc)
    ok("文件不存在给出原因", "文件不存在" in out)

    p = tmp / "empty.csv"
    p.write_text("", encoding="utf-8")
    rc, out = run(["check", str(p)])
    ok("空文件退 3", rc == 3, rc)

    p = tmp / "headonly.csv"
    p.write_text(HEADER + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    ok("只有表头退 3", rc == 3, rc)

    rc, out = run([])
    ok("无子命令退 3", rc == 3, rc)

    rc, out = run(["check", str(tmp / "bad.csv"), "--json"])
    ok("--json 退 1", rc == 1, rc)
    data = json.loads(out)
    ok("--json 有 findings / blind / boundary",
       {"findings", "blind", "boundary"} <= set(data), set(data))
    ok("--json 的 boundary 就是模块里那份", data["boundary"] == ic.BOUNDARY)
    ok("--json 的 finding 带 basis 与 confidence",
       all({"code", "severity", "subject", "msg", "action", "basis",
            "confidence"} <= set(x) for x in data["findings"]))

    # ---------------------------------------------------------------- 十、其它子命令
    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 写清第三个通道是 Q0.3",
       "第三个脉冲通道是 Q0.3，不是 Q0.2" in out)
    ok("map 写清第 4 路是 Q0.2", "第 4 路" in out and "Q0.2" in out)
    ok("map 写清轴号与通道号不是顺着排",
       "轴号与通道号不是顺着排的" in out)
    ok("map 列出五条跨工具冲突", "五条跨工具冲突" in out)
    ok("map 列出两种不算冲突", "两种「不算冲突」" in out)
    ok("map 写清 V3.0 的 HSC 点可任选",
       "V3.0 起脉冲/方向/复位可在 I0.0~I1.7 范围内任选" in out)
    ok("map 有边界一节", "边界（永远成立，不算盲区）" in out)

    rc, out = run(["points"])
    ok("points 退 0", rc == 0)
    ok("points 列出 8 个脉冲通道",
       all(k in out for k in ic.PULSE_POINT))
    ok("points 列出三个轴的三种方式", out.count("脉冲加方向") == 3)
    ok("points 列出 6 路 HSC × 8 模式 = 48 行",
       out.count("模式 ") == 48, out.count("模式 "))
    ok("points 里 PTO2 那行是 Q0.3",
       "PTO2      —            Q0.3" in out)

    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 是合法 CSV（表头对）", out.splitlines()[0] == HEADER)
    p = tmp / "demo.csv"
    p.write_text(out + "\n", encoding="utf-8-sig")
    rc, out2 = run(["check", str(p)])
    ok("demo 跑出来有问题（退 1）", rc == 1, rc)
    rows, err = ic.load_rows(p)
    f, b = ic.check(rows)
    ok("**demo 覆盖全部 7 个检查码**",
       codes(f) == set(ic.CHECK_CODES), sorted(codes(f)))

    # ---------------------------------------------------------------- 十一、渲染
    rows = load(tmp, "Axis1,双向,,", "Axis2,脉冲加方向,,")
    f, b = ic.check(rows)
    out = ic.render(rows, f, b)
    ok("渲染含标题", "I/O 点占用总账" in out)
    ok("渲染含占用表", "占用表" in out)
    ok("渲染按严重度排（ERROR 在 WARN 前）",
       out.index("[ERROR]") < out.index("[WARN ]") if "[WARN ]" in out else True)
    ok("渲染含官方口径一节", "官方口径" in out)
    ok("渲染含边界一节", "边界（永远成立，不算盲区）" in out)
    ok("渲染写清 Axis1 双向落 Q0.3",
       "Axis1 组态为双向或 A/B 相时 P1 落到 Q0.3" in out)
    ok("渲染写清 I0.0~I0.3 双重身份",
       "既是 HSC0~HSC3 的时钟输入" in out)
    ok("渲染不给空行编号（没有 \\n\\n\\n）", "\n\n\n" not in out)
    ok("渲染每条问题只占一行（action 另起一行缩进）",
       all(not m["msg"].endswith("\n") for m in f))

    rows = load(tmp, "PTO0,,,", "Axis0,脉冲加方向,,")
    f, b = ic.check(rows)
    out = ic.render(rows, f, b)
    ok("干净表渲染写「没有发现问题」", "没有发现问题。" in out)
    ok("干净表渲染提示条数与退出码无关", "不是问题" in out)

    # ---------------------------------------------------------------- 十二、文档与源码
    ok("参考页存在且提到工具名", "io_conflict_check.py" in DOC)
    ok("参考页写清第三个通道是 Q0.3", "第三个脉冲通道是 `Q0.3`" in DOC)
    ok("参考页写清轴号与通道号不对应", "轴号与通道号不是顺着排的" in DOC)
    ok("参考页写清 Axis1 双向的代价", "Axis2 不能用" in DOC)
    ok("参考页写清 PTO_n/Axis_n 同层映射", "同层映射" in DOC)
    ok("参考页写清 HSC1/HSC3 只有一个点", "只有一个点" in DOC)
    ok("参考页写清零脉冲只能 I0.0~I0.3", "零脉冲（ZP）只能接" in DOC)
    ok("参考页列出全部 7 个检查码",
       all(f"**{c}**" in DOC for c in ic.CHECK_CODES))
    ok("参考页列出四种退出码",
       all(f"**{n}**" in DOC for n in (0, 1, 2, 3)))
    ok("参考页有边界与盲区一节", "边界与盲区" in DOC)
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页把推断标成 inferred", "inferred" in DOC)
    ok("参考页写清占用表怎么填", "占用表怎么填" in DOC)
    ok("参考页交代了 pto-check.md 那句没兑现的话",
       "这句话没人兑现" in DOC)

    ok("源码里 BOUNDARY 是常量",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 6 条", len(ic.BOUNDARY) >= 6, len(ic.BOUNDARY))
    ok("BOUNDARY 注明 V2 固定点表口径",
       any("V2 的固定点表" in x for x in ic.BOUNDARY))
    ok("BOUNDARY 注明不按型号判输出点数",
       any("不按型号判输出点范围" in x for x in ic.BOUNDARY))
    ok("CHECK_CODES 是 7 条",
       ic.CHECK_CODES == ["X0", "X1", "X2", "X3", "X4", "X5", "X6"])

    pto_doc = (ROOT / "references" / "pto-check.md").read_text(encoding="utf-8")
    ok("pto-check.md 的分工表已指向本工具（v5.44.0 修的过期分工）",
       "io_conflict_check.py" in pto_doc)
    ok("pto-check.md 不再把「点有没有被重复用」推给 io_map.py",
       "| `io_map.py` | Q0.0 这个点有没有被别的地方重复用 |" not in pto_doc)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
