#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_dio_wire_check.py —— 数字量 I/O 接线核对的回归（纯离线）。

钉十类事：

1. **官方硬数字**：继电器电压等级最高 **220V**；小于 **5V** 的弱小信号要自己
   验证可靠性；5V 输入只有 ST 有，V2 是 I0.0~I0.3（ST20/ST30 另加 I0.6、I0.7），
   V3 是 I0.0~I0.7。
2. **一致性两条不是一条**：同模块混 NPN/PNP 报 WIR1（官方五问①），
   同组混漏型/源型报 WIR2（官方正文「只要每一组接成一样就行」）。
3. **NPN/PNP 与漏型/源型的对应关系不判**——官方这一页没明说。
4. **DO 只能源型**：漏型报 WIR4，NPN 也报 WIR4。
5. **晶体管只带直流**：交流报 WIR5，继电器带交流不报。
6. **继电器一组同压**：同组 24V 与 220V 报 WIR6，不同组不报。
7. **继电器耐压按型号取**：接线页 220V（220 不报、221 报）、SR24 规格页 250V（250 不报、251 报）。
8. **组名分 M 与 L**：DI 用 1L 报 WIR9，DO 用 1M 报 WIR9。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **本工具不碰寄存器**：源码里不出现 SMW / SMD / SMB 这类地址。

跑法：python tests/test_dio_wire_check.py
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

import dio_wire_check as dw  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "dio-wiring.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "dio_wire_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="diochk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["程序", "通道", "类型", "组", "信号制式", "电压", "输出类型",
        "负载类型", "负载电压", "说明"]
HEADER = ",".join(COLS)
ORDER = ["pou", "point", "kind", "group", "mode", "volt", "outtype",
         "load", "loadv", "note"]


def q(v: str) -> str:
    if '"' in v or "," in v:
        return '"' + v.replace('"', '""') + '"'
    return v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m["pou"] = "主程序"
    m.update(kw)
    return ",".join(q(m[k]) for k in ORDER)


def table(*rows: str) -> str:
    return HEADER + "\n" + "\n".join(rows) + "\n"


def run(text: str, *extra: str) -> tuple[int, str]:
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = dw.main(["check", str(p), *extra])
    return rc, out.getvalue() + err.getvalue()


def codes(text: str, *extra: str) -> tuple[int, set[str], str]:
    rc, out = run(text, *extra)
    got = set(re.findall(r"\[\s*(WIR\d+)\]", out))
    SEEN.update(got)
    return rc, got, out


def one(r: str, *extra: str) -> tuple[int, set[str], str]:
    return codes(table(r), *extra)


# ---------------------------------------------------------------- 1. 常量与码表
print("\n== 1. 常量与码表 ==")
check("继电器电压上限 220V（接线页）", dw.RELAY_MAX_V == 220)
check("SR24 规格页的耐压 250V 也钉住", dw.RELAY_MAX_V_SPEC == 250)
check("弱小信号阈值 5V", dw.WEAK_SIGNAL_V == 5)
check("5V 常量就是 5", dw.FIVE_V == 5)
check("10 个检查码", len(dw.CHECK_CODES) == 10, str(len(dw.CHECK_CODES)))
check("码表从 WIR0 到 WIR9",
      list(dw.CHECK_CODES) == [f"WIR{i}" for i in range(10)])
check("每条码都有标题", all(c in dw.CODE_TITLE for c in dw.CHECK_CODES))
check("每条码都有级别", all(c in dw.SEVERITY for c in dw.CHECK_CODES))
check("只有 WIR8 是 WARN",
      [c for c in dw.CHECK_CODES if dw.SEVERITY[c] == "WARN"] == ["WIR8"])
check("其余九条都是 ERROR",
      sum(1 for c in dw.CHECK_CODES if dw.SEVERITY[c] == "ERROR") == 9)
check("漏型源型是两个不同的串", dw.SINK != dw.SOURCE)
check("NPN 与 PNP 是两个不同的串", dw.NPN != dw.PNP)
check("晶体管与继电器是两个不同的串", dw.TRANSISTOR != dw.RELAY)
check("V2 的 5V 基础位是 0~3", dw.FIVE_V_V2_BITS == (0, 1, 2, 3))
check("V2 额外两位是 6 与 7", dw.FIVE_V_V2_EXTRA_BITS == (6, 7))
check("V2 额外两位的型号是 ST20 与 ST30",
      dw.FIVE_V_V2_EXTRA_CPU == ("ST20", "ST30"))
check("V3 是 0~7 八位", dw.FIVE_V_V3_BITS == (0, 1, 2, 3, 4, 5, 6, 7))

# ---------------------------------------------------------------- 2. 通道解析
print("\n== 2. 通道解析 ==")
p = dw.parse_point("I0.0")
check("I0.0 认得出", p and p["area"] == "I" and p["byte"] == 0 and p["bit"] == 0)
p = dw.parse_point("Q1.7")
check("Q1.7 认得出", p and p["area"] == "Q" and p["byte"] == 1 and p["bit"] == 7)
check("小写 i0.2 也认", dw.parse_point("i0.2") is not None)
check("带空格也认", dw.parse_point(" I0.3 ") is not None)
check("X0.0 认不出", dw.parse_point("X0.0") is None)
check("I0.8 认不出（位只到 7）", dw.parse_point("I0.8") is None)
check("I0 认不出（没有位号）", dw.parse_point("I0") is None)
check("VW0 认不出（不是位地址）", dw.parse_point("VW0") is None)
check("空串返回 None", dw.parse_point("") is None)
check("I 前缀推成 DI", dw.parse_kind("", dw.parse_point("I0.0")) == "DI")
check("Q 前缀推成 DO", dw.parse_kind("", dw.parse_point("Q0.0")) == "DO")
check("显式 DI 覆盖前缀", dw.parse_kind("DI", dw.parse_point("Q0.0")) == "DI")
check("显式 DO 覆盖前缀", dw.parse_kind("DO", dw.parse_point("I0.0")) == "DO")
check("中文「输入」认", dw.parse_kind("输入", None) == "DI")
check("中文「输出」认", dw.parse_kind("输出", None) == "DO")
check("既没类型也没通道给 None", dw.parse_kind("", None) is None)

# ---------------------------------------------------------------- 3. 制式
print("\n== 3. 信号制式 ==")
check("漏型", dw.parse_mode("漏型") == dw.SINK)
check("源型", dw.parse_mode("源型") == dw.SOURCE)
check("sink 认", dw.parse_mode("SINK") == dw.SINK)
check("source 认", dw.parse_mode("SOURCE") == dw.SOURCE)
check("NPN", dw.parse_mode("NPN") == dw.NPN)
check("小写 npn 也认", dw.parse_mode("npn") == dw.NPN)
check("PNP", dw.parse_mode("PNP") == dw.PNP)
check("干节点", dw.parse_mode("干节点") == dw.DRY)
check("干接点也认成干节点", dw.parse_mode("干接点") == dw.DRY)
check("空串给 None", dw.parse_mode("") is None)
check("乱写给 None", dw.parse_mode("推挽") is None)
check("漏型与源型不是同一个值", dw.parse_mode("漏型") != dw.parse_mode("源型"))

# ---------------------------------------------------------------- 4. 电压
print("\n== 4. 电压 ==")
check("24V", dw.parse_volt("24V") == 24)
check("24VDC", dw.parse_volt("24VDC") == 24)
check("AC220V", dw.parse_volt("AC220V") == 220)
check("220v 小写", dw.parse_volt("220v") == 220)
check("3V", dw.parse_volt("3V") == 3)
check("光写数字 24", dw.parse_volt("24") == 24)
check("空串给 None", dw.parse_volt("") is None)
check("乱写给 None", dw.parse_volt("高压") is None)
check("小数给 None（电压按整数伏判）", dw.parse_volt("2.5V") is None)

# ---------------------------------------------------------------- 5. 输出类型与负载
print("\n== 5. 输出类型与负载 ==")
check("晶体管", dw.parse_outtype("晶体管") == dw.TRANSISTOR)
check("继电器", dw.parse_outtype("继电器") == dw.RELAY)
check("RELAY 认", dw.parse_outtype("RELAY") == dw.RELAY)
check("TRANSISTOR 认", dw.parse_outtype("TRANSISTOR") == dw.TRANSISTOR)
check("空串给 None", dw.parse_outtype("") is None)
check("乱写给 None", dw.parse_outtype("可控硅") is None)
check("直流", dw.parse_load("直流") == dw.DC)
check("交流", dw.parse_load("交流") == dw.AC)
check("AC 认", dw.parse_load("AC") == dw.AC)
check("DC 认", dw.parse_load("DC") == dw.DC)
check("弱小信号", dw.parse_load("弱小信号") == "弱小信号")
check("小信号也归弱小信号", dw.parse_load("小信号") == "弱小信号")
check("电阻", dw.parse_load("电阻") == "电阻")
check("感性", dw.parse_load("感性") == "感性")
check("空串给 None", dw.parse_load("") is None)
check("交流与直流不是同一个值", dw.parse_load("交流") != dw.parse_load("直流"))

# ---------------------------------------------------------------- 6. CPU 与固件
print("\n== 6. CPU 与固件 ==")
check("ST40", dw.parse_cpu("ST40") == "ST40")
check("小写 st30", dw.parse_cpu("st30") == "ST30")
check("SR20", dw.parse_cpu("SR20") == "SR20")
check("CR40", dw.parse_cpu("CR40") == "CR40")
check("ST401 认不出", dw.parse_cpu("ST401") is None)
check("S7400 认不出", dw.parse_cpu("S7400") is None)
check("空串认不出", dw.parse_cpu("") is None)
check("V2.8 认成 2", dw.parse_fw("V2.8") == 2)
check("2.8 不带 V 也认", dw.parse_fw("2.8") == 2)
check("V3.0 认成 3", dw.parse_fw("V3.0") == 3)
check("V3.3 认成 3", dw.parse_fw("V3.3") == 3)
check("V1.0 不认（本包只分 V2 与 V3）", dw.parse_fw("V1.0") is None)
check("空串不认", dw.parse_fw("") is None)

# ---------------------------------------------------------------- 7. 5V 支持表
print("\n== 7. 5V 支持表 ==")
check("V2 ST40 只有 0~3", dw.five_v_bits("ST40", 2) == (0, 1, 2, 3))
check("V2 ST30 多了 6 与 7",
      dw.five_v_bits("ST30", 2) == (0, 1, 2, 3, 6, 7))
check("V2 ST20 也多了 6 与 7",
      dw.five_v_bits("ST20", 2) == (0, 1, 2, 3, 6, 7))
check("V2 ST60 没有 6 与 7", dw.five_v_bits("ST60", 2) == (0, 1, 2, 3))
check("V2 SR40 是空元组（不支持 5V）", dw.five_v_bits("SR40", 2) == ())
check("V2 CR40 是空元组", dw.five_v_bits("CR40", 2) == ())
check("V3 ST40 是 0~7",
      dw.five_v_bits("ST40", 3) == (0, 1, 2, 3, 4, 5, 6, 7))
check("V3 ST30 也是 0~7（V3 不再按型号加）",
      dw.five_v_bits("ST30", 3) == (0, 1, 2, 3, 4, 5, 6, 7))
check("V3 SR40 是空元组", dw.five_v_bits("SR40", 3) == ())
check("没给 CPU 给 None", dw.five_v_bits(None, 2) is None)
check("没给固件给 None", dw.five_v_bits("ST40", None) is None)
check("V2 与 V3 的位集合不同", dw.five_v_bits("ST40", 2) != dw.five_v_bits("ST40", 3))

# ---------------------------------------------------------------- 8. WIR0
print("\n== 8. WIR0 认不出 ==")
rc, got, out = one(row(point="X0.0", kind="DI", mode="NPN"))
check("通道乱写报 WIR0", "WIR0" in got, out)
check("通道乱写退 1", rc == 1)
rc, got, out = one(row(point="I0.0", kind="开关", mode="NPN"))
check("类型乱写报 WIR0", "WIR0" in got, out)
rc, got, out = one(row(point="I0.0", kind="DI", mode="推挽"))
check("制式乱写报 WIR0", "WIR0" in got, out)
rc, got, out = one(row(point="I0.0", kind="DI", mode="NPN", volt="高压"))
check("电压乱写报 WIR0", "WIR0" in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", outtype="可控硅"))
check("输出类型乱写报 WIR0", "WIR0" in got, out)
rc, got, out = one(row(point="I0.0", kind="DI", mode="NPN", volt="24V"))
check("正常行不报 WIR0", "WIR0" not in got, out)

# ---------------------------------------------------------------- 9. WIR1
print("\n== 9. WIR1 同模块混 NPN/PNP ==")
rc, got, out = one(row(point="I0.0", mode="NPN") + "\n" + row(point="I0.1", mode="PNP"))
check("同模块 NPN 与 PNP 报 WIR1", "WIR1" in got, out)
check("WIR1 定位写「整个模块」", "整个模块" in out, out)
rc, got, out = one(row(point="I0.0", mode="NPN") + "\n" + row(point="I0.1", mode="NPN"))
check("只有 NPN 不报 WIR1", "WIR1" not in got, out)
rc, got, out = one(row(point="I0.0", mode="NPN") + "\n" + row(point="I0.1", mode="漏型"))
check("NPN 配漏型不报 WIR1（不判对应关系）", "WIR1" not in got, out)
rc, got, out = one(row(point="I0.0", mode="NPN", group="1M")
                   + "\n" + row(point="I0.1", mode="PNP", group="2M"))
check("跨组也报 WIR1（官方说的是同一模块）", "WIR1" in got, out)
rc, got, out = one(row(point="I0.0", mode="NPN", kind="DI")
                   + "\n" + row(point="Q0.0", mode="PNP", kind="DO", outtype="晶体管"))
check("DO 上的 PNP 不参与 WIR1", "WIR1" not in got, out)
_, _, out1 = one(row(point="I0.0", mode="NPN") + "\n" + row(point="I0.1", mode="PNP"))
check("WIR1 文案引用官方原话", "不能在同一个模块的 DI 输入端同时接 NPN 和 PNP" in out1, out1)

# ---------------------------------------------------------------- 10. WIR2
print("\n== 10. WIR2 组内混漏型/源型 ==")
rc, got, out = one(row(point="I0.0", mode="漏型", group="1M")
                   + "\n" + row(point="I0.1", mode="源型", group="1M"))
check("同组混漏型源型报 WIR2", "WIR2" in got, out)
check("WIR2 定位写组名", "组 1M" in out, out)
rc, got, out = one(row(point="I0.0", mode="漏型", group="1M")
                   + "\n" + row(point="I0.1", mode="源型", group="2M"))
check("不同组不报 WIR2", "WIR2" not in got, out)
rc, got, out = one(row(point="I0.0", mode="漏型", group="1M")
                   + "\n" + row(point="I0.1", mode="漏型", group="1M"))
check("同组同制式不报 WIR2", "WIR2" not in got, out)
rc, got, out = one(row(point="I0.0", mode="漏型") + "\n" + row(point="I0.1", mode="源型"))
check("都没填组时按同一组判、报 WIR2", "WIR2" in got, out)
check("未填组的定位写「（未填组）」", "（未填组）" in out, out)
rc, got, out = one(row(point="I0.0", mode="NPN", group="1M")
                   + "\n" + row(point="I0.1", mode="PNP", group="1M"))
check("NPN/PNP 混不报 WIR2（那是 WIR1 的事）", "WIR2" not in got, out)
check("WIR2 文案引用「只要每一组接成一样就行」", "只要每一组接成一样就行" in out)

# ---------------------------------------------------------------- 11. WIR3
print("\n== 11. WIR3 5V 输入支持范围 ==")
rc, got, out = one(row(point="I0.5", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V2.8")
check("V2 ST40 的 I0.5 填 5V 报 WIR3", "WIR3" in got, out)
rc, got, out = one(row(point="I0.3", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V2.8")
check("V2 ST40 的 I0.3 填 5V 不报", "WIR3" not in got, out)
rc, got, out = one(row(point="I0.6", mode="PNP", volt="5V"), "--cpu", "ST30", "--fw", "V2.8")
check("V2 ST30 的 I0.6 填 5V 不报", "WIR3" not in got, out)
rc, got, out = one(row(point="I0.6", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V2.8")
check("V2 ST40 的 I0.6 填 5V 报 WIR3", "WIR3" in got, out)
rc, got, out = one(row(point="I0.7", mode="PNP", volt="5V"), "--cpu", "ST30", "--fw", "V3.0")
check("V3 ST30 的 I0.7 填 5V 不报", "WIR3" not in got, out)
rc, got, out = one(row(point="I0.5", mode="PNP", volt="5V"), "--cpu", "ST30", "--fw", "V3.0")
check("V3 ST30 的 I0.5 填 5V 不报（V3 是 0~7）", "WIR3" not in got, out)
rc, got, out = one(row(point="I0.0", mode="PNP", volt="5V"), "--cpu", "SR40", "--fw", "V2.8")
check("SR40 填 5V 报 WIR3", "WIR3" in got, out)
check("SR40 的文案说继电器输出型", "继电器输出型" in out, out)
rc, got, out = one(row(point="I0.5", mode="PNP", volt="24V"), "--cpu", "ST40", "--fw", "V2.8")
check("填 24V 不报 WIR3", "WIR3" not in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", volt="5V", outtype="晶体管"),
                   "--cpu", "ST40", "--fw", "V2.8")
check("DO 上的 5V 不报 WIR3（只管输入点）", "WIR3" not in got, out)
rc, got, out = one(row(point="I0.5", mode="PNP", volt="5V"))
check("没给 CPU 固件时不报 WIR3", "WIR3" not in got, out)
check("没给 CPU 固件时落盲区退 2", rc == 2, f"rc={rc}")
check("盲区里点名 5V 那一条", "5V 输入那一条跳过" in out, out)
rc, got, out = one(row(point="I0.5", mode="PNP", volt="5V"), "--cpu", "ST40")
check("只给 CPU 不给固件也不报 WIR3", "WIR3" not in got, out)
check("只给 CPU 不给固件落盲区退 2", rc == 2, f"rc={rc}")
rc, got, out = one(row(point="I0.2", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V2.8")
check("I0.2 在 V2 的 0~3 里，不报", "WIR3" not in got, out)
_, _, outv2 = one(row(point="I0.5", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V2.8")
check("V2 的 WIR3 文案写 I0.0~I0.3", "I0.0~I0.3" in outv2, outv2)
_, _, outv3 = one(row(point="I1.0", mode="PNP", volt="5V"), "--cpu", "ST40", "--fw", "V3.0")
check("V3 的 WIR3 文案写 I0.0~I0.7", "I0.0~I0.7" in outv3, outv3)
check("V3 文案里不出现 V2 那句", "I0.0~I0.3" not in outv3, outv3)

# ---------------------------------------------------------------- 12. WIR4
print("\n== 12. WIR4 DO 只能源型 ==")
rc, got, out = one(row(point="Q0.0", kind="DO", mode="漏型", outtype="晶体管"))
check("DO 填漏型报 WIR4", "WIR4" in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="NPN", outtype="晶体管"))
check("DO 填 NPN 也报 WIR4", "WIR4" in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="源型", outtype="晶体管"))
check("DO 填源型不报 WIR4", "WIR4" not in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="PNP", outtype="晶体管"))
check("DO 填 PNP 不报 WIR4", "WIR4" not in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="漏型", outtype="继电器"))
check("继电器上填漏型不报 WIR4（干节点没有源漏之分）", "WIR4" not in got, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="干节点", outtype="继电器"))
check("干节点不报 WIR4", "WIR4" not in got, out)
check("WIR4 文案引用「只能接成源型输出」", "只能接成源型输出" in out)

# ---------------------------------------------------------------- 13. WIR5
print("\n== 13. WIR5 晶体管接交流 ==")
rc, got, out = one(row(point="Q0.1", kind="DO", mode="源型",
                       outtype="晶体管", load="交流", loadv="220V"))
check("晶体管接交流报 WIR5", "WIR5" in got, out)
rc, got, out = one(row(point="Q0.1", kind="DO", mode="源型",
                       outtype="晶体管", load="直流", loadv="24V"))
check("晶体管接直流不报 WIR5", "WIR5" not in got, out)
rc, got, out = one(row(point="Q0.1", kind="DO", mode="源型",
                       outtype="继电器", load="交流", loadv="220V"))
check("继电器接交流不报 WIR5", "WIR5" not in got, out)
rc, got, out = one(row(point="Q0.1", kind="DO", mode="源型",
                       outtype="晶体管", load="电阻", loadv="24V"))
check("晶体管接电阻不报 WIR5", "WIR5" not in got, out)

# ---------------------------------------------------------------- 14. WIR6
print("\n== 14. WIR6 继电器同组同压 ==")
rc, got, out = one(row(point="Q0.2", kind="DO", outtype="继电器",
                       load="电阻", loadv="24V", group="1L")
                   + "\n" + row(point="Q0.3", kind="DO", outtype="继电器",
                                load="电阻", loadv="220V", group="1L"))
check("同组 24V 与 220V 报 WIR6", "WIR6" in got, out)
check("WIR6 定位写组名", "组 1L" in out, out)
rc, got, out = one(row(point="Q0.2", kind="DO", outtype="继电器",
                       load="电阻", loadv="24V", group="1L")
                   + "\n" + row(point="Q0.3", kind="DO", outtype="继电器",
                                load="电阻", loadv="220V", group="2L"))
check("不同组不报 WIR6", "WIR6" not in got, out)
rc, got, out = one(row(point="Q0.2", kind="DO", outtype="继电器",
                       load="电阻", loadv="220V", group="1L")
                   + "\n" + row(point="Q0.3", kind="DO", outtype="继电器",
                                load="电阻", loadv="220V", group="1L"))
check("同组同压不报 WIR6", "WIR6" not in got, out)
rc, got, out = one(row(point="Q0.2", kind="DO", outtype="晶体管",
                       load="直流", loadv="24V", group="1L")
                   + "\n" + row(point="Q0.3", kind="DO", outtype="晶体管",
                                load="直流", loadv="5V", group="1L"))
check("晶体管不参与 WIR6", "WIR6" not in got, out)
rc, got, out = one(row(point="Q0.2", kind="DO", outtype="继电器",
                       load="电阻", group="1L"))
check("继电器没填负载电压时落盲区", rc == 2, f"rc={rc}")
check("盲区里点名负载电压", "负载电压" in out, out)
_, _, out6 = one(row(point="Q0.2", kind="DO", outtype="继电器",
                     load="电阻", loadv="24V", group="1L")
                 + "\n" + row(point="Q0.3", kind="DO", outtype="继电器",
                              load="电阻", loadv="220V", group="1L"))
check("WIR6 文案引用「要保证一组输出接同样的电压」",
      "要保证一组输出接同样的电压" in out6, out6)

# ---------------------------------------------------------------- 15. WIR7
print("\n== 15. WIR7 继电器 220V 上限 ==")
rc, got, out = one(row(point="Q0.4", kind="DO", outtype="继电器",
                       load="电阻", loadv="380V"))
check("380V 报 WIR7", "WIR7" in got, out)
rc, got, out = one(row(point="Q0.4", kind="DO", outtype="继电器",
                       load="电阻", loadv="220V"))
check("刚好 220V 不报 WIR7", "WIR7" not in got, out)
rc, got, out = one(row(point="Q0.4", kind="DO", outtype="继电器",
                       load="电阻", loadv="221V"))
check("221V 报 WIR7（220 是上限不是下限）", "WIR7" in got, out)
rc, got, out = one(row(point="Q0.4", kind="DO", outtype="晶体管",
                       load="直流", loadv="380V"))
check("晶体管不看 220V 上限（那是继电器的事）", "WIR7" not in got, out)
_, _, out7 = one(row(point="Q0.4", kind="DO", outtype="继电器",
                      load="电阻", loadv="380V"))
check("WIR7 文案写「电压等级最高到 220V」", "电压等级最高到 220V" in out7, out7)

# 耐压上限按型号取（v5.160.0）：接线页写「电压等级最高到 220V」不分型号，
# S5620 的 SR24 规格表写「继电器触点 5 到 250 V AC」。以前一律按 220 判，
# SR24 接 230~240V（国内市电标称 220、实测常在这个位置）被报成 ERROR。
check("耐压上限 SR24 取 250V（规格页）", dw.relay_ceiling("SR24") == 250)
check("耐压上限其它型号取 220V（接线页）",
      dw.relay_ceiling("SR40") == 220 and dw.relay_ceiling(None) == 220)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="240V"), "--cpu", "SR24")
check("SR24 接 240V 不报 WIR7（规格页给到 250V AC）", "WIR7" not in got, out)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="250V"), "--cpu", "SR24")
check("SR24 正好 250V 不报（边界）", "WIR7" not in got, out)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="251V"), "--cpu", "SR24")
check("SR24 接 251V 报 WIR7", "WIR7" in got, out)
check("SR24 的 WIR7 文案引 S5620 的 250V",
      "S5620" in out and "250" in out, out)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="240V"), "--cpu", "SR40")
check("SR40 接 240V 仍报 WIR7（接线页 220V 管到它）", "WIR7" in got, out)
check("SR40 的 WIR7 文案引接线页的 220V",
      "电压等级最高到 220V" in out, out)
check("反向测试：SR24 的 240V 在 ceiling=220 时必须报（判据不是空跑）",
      dw.RELAY_MAX_V < 240 < dw.RELAY_MAX_V_SPEC)

# ---------------------------------------------------------------- 16. WIR8
print("\n== 16. WIR8 弱小信号 ==")
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="弱小信号", loadv="3V"))
check("继电器接 3V 报 WIR8", "WIR8" in got, out)
check("WIR8 是 WARN", dw.SEVERITY["WIR8"] == "WARN")
check("WIR8 也退 1", rc == 1, f"rc={rc}")
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="5V"))
check("刚好 5V 不报 WIR8", "WIR8" not in got, out)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="继电器",
                       load="电阻", loadv="24V"))
check("24V 不报 WIR8", "WIR8" not in got, out)
rc, got, out = one(row(point="Q0.5", kind="DO", outtype="晶体管",
                       load="直流", loadv="3V"))
check("晶体管不看弱小信号那一条", "WIR8" not in got, out)
_, _, out8 = one(row(point="Q0.5", kind="DO", outtype="继电器",
                      load="弱小信号", loadv="3V"))
check("WIR8 文案引用「需要自己验证其输出的可靠性」",
      "需要自己验证其输出的可靠性" in out8, out8)

# ---------------------------------------------------------------- 17. WIR9
print("\n== 17. WIR9 组名与通道类型 ==")
rc, got, out = one(row(point="I0.6", mode="PNP", group="1L"))
check("DI 用 1L 报 WIR9", "WIR9" in got, out)
rc, got, out = one(row(point="I0.6", mode="PNP", group="1M"))
check("DI 用 1M 不报 WIR9", "WIR9" not in got, out)
rc, got, out = one(row(point="Q0.6", kind="DO", outtype="晶体管",
                       mode="源型", group="1M"))
check("DO 用 1M 报 WIR9", "WIR9" in got, out)
rc, got, out = one(row(point="Q0.6", kind="DO", outtype="晶体管",
                       mode="源型", group="2L"))
check("DO 用 2L 不报 WIR9", "WIR9" not in got, out)
rc, got, out = one(row(point="I0.6", mode="PNP", group="A组"))
check("组名不是 nM/nL 形式时不报 WIR9", "WIR9" not in got, out)
rc, got, out = one(row(point="I0.6", mode="PNP"))
check("没填组不报 WIR9", "WIR9" not in got, out)

# ---------------------------------------------------------------- 18. 退出码
print("\n== 18. 退出码 ==")
rc, got, out = one(row(point="I0.0", mode="NPN", group="1M", volt="24V"))
check("干净表退 0", rc == 0, f"rc={rc} got={got}")
check("干净表不因 BOUNDARY 退 2", rc == 0)
rc, got, out = one(row(point="I0.0", mode="NPN", group="1M", volt="24V"))
check("干净表里写「没查出问题」", "没查出问题" in out, out)
rc, got, out = one(row(point="I0.0", group="1M"))
check("DI 没填制式落盲区退 2", rc == 2, f"rc={rc}")
check("盲区里点名信号制式", "信号制式" in out, out)
rc, got, out = one(row(point="Q0.0", kind="DO", mode="源型"))
check("DO 没填输出类型落盲区退 2", rc == 2, f"rc={rc}")
check("盲区里点名输出类型", "输出类型" in out, out)
rc, out = run(table(row(point="Q0.0", kind="DO", mode="漏型", outtype="晶体管")))
check("有 ERROR 退 1", rc == 1, f"rc={rc}")
out2, err2 = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
    rc = dw.main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在报错到 stderr", "找不到文件" in err2.getvalue(), err2.getvalue())
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = dw.main(["check", str(p)])
check("空文件退 3", rc == 3)
p = TMP / "nohdr.csv"
p.write_text("甲,乙\n1,2\n", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = dw.main(["check", str(p)])
check("没有「通道」列退 3", rc == 3)
check("报错里点名缺哪一列", "通道" in err2.getvalue(), err2.getvalue())
p = TMP / "onlyhdr.csv"
p.write_text(HEADER + "\n", encoding="utf-8")
err2 = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = dw.main(["check", str(p)])
check("只有表头没有数据行退 3", rc == 3, f"rc={rc}")
check("报错里点名只有表头", "只有表头" in err2.getvalue(), err2.getvalue())

# ---------------------------------------------------------------- 19. demo
print("\n== 19. demo 覆盖十个码 ==")
demo = dw.DEMO
check("demo 有表头", demo.splitlines()[0] == HEADER)
check("demo 行数与常量一致", len(demo.strip().splitlines()) == 1 + len(dw._DEMO_ROWS))
rc, got, out = codes(demo, "--cpu", "ST40", "--fw", "V2.8")
check("demo 退 1", rc == 1, f"rc={rc}")
check("demo 覆盖全部 10 个码", got == set(dw.CHECK_CODES), f"got={sorted(got)}")
check("demo 里 WIR1 只报一次", out.count("[WIR1]") == 1, out)
check("demo 里 WIR6 只报一次", out.count("[WIR6]") == 1, out)

# ---------------------------------------------------------------- 20. JSON
print("\n== 20. JSON ==")
_n[0] += 1
p = TMP / f"j{_n[0]}.csv"
p.write_text(table(row(point="Q0.0", kind="DO", mode="漏型", outtype="晶体管")),
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = dw.main(["check", str(p), "--json"])
d = json.loads(buf.getvalue())
check("JSON 能解析", isinstance(d, dict))
check("JSON 里有 findings", "findings" in d and d["findings"])
check("JSON 里有 codes", d.get("codes") == list(dw.CHECK_CODES))
check("JSON 里有 boundary", d.get("boundary") == dw.BOUNDARY)
check("JSON 里 findings 带 severity",
      all("severity" in f for f in d["findings"]))
check("JSON 模式下退出码照旧", rc == 1, f"rc={rc}")

# ---------------------------------------------------------------- 21. points
print("\n== 21. points 子命令 ==")


def runpoints(*args: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        dw.main(["points", *args])
    return buf.getvalue()


o = runpoints("--cpu", "ST30", "--fw", "V2.8")
check("ST30 V2 列出 I0.6", "I0.6" in o, o)
check("ST30 V2 列出 I0.7", "I0.7" in o, o)
check("ST30 V2 列出 I0.0", "I0.0" in o, o)
check("ST30 V2 引用官方原话", "I0.0~I0.3" in o, o)
o = runpoints("--cpu", "ST40", "--fw", "V2.8")
check("ST40 V2 不把 I0.6 列成支持点", "    I0.6" not in o, o)
check("ST40 V2 说明不在 ST20/ST30 那一档", "不在 ST20 / ST30 里" in o, o)
o = runpoints("--cpu", "ST40", "--fw", "V3.0")
check("ST40 V3 列出 I0.7", "I0.7" in o, o)
check("ST40 V3 引用 V3 原话", "I0.0~I0.7" in o, o)
o = runpoints("--cpu", "SR40", "--fw", "V2.8")
check("SR40 说支持 5V 的点为空", "不支持 5V" in o, o)
o = runpoints("--cpu", "XX40", "--fw", "V2.8")
check("型号认不出时提示", "认不出 CPU 型号" in o, o)
o = runpoints("--cpu", "ST40", "--fw", "V1.0")
check("固件认不出时提示", "认不出固件档" in o, o)
check("固件提示里说明只分 V2 与 V3", "只分 V2 与 V3" in o, o)

# ---------------------------------------------------------------- 22. map
print("\n== 22. map ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dw.main(["map"])
m = buf.getvalue()
check("map 提到 1M", "1M" in m)
check("map 提到 1L", "1L" in m)
check("map 提到 220V", "220V" in m)
check("map 提到 5V 支持范围", "I0.0~I0.7" in m)
check("map 说明不判 NPN 对应关系", "没有明说" in m)
check("map 说明不判额定电流", "不硬编码" in m)
check("map 里没有 markdown 粗体", "**" not in m, [l for l in m.splitlines() if "**" in l])
check("map 里有「继电器」与「晶体管」的取舍", "机械寿命" in m)

# ---------------------------------------------------------------- 23. 编码
print("\n== 23. 编码 ==")
p = TMP / "gbk.csv"
p.write_bytes(table(row(point="Q0.0", kind="DO", mode="漏型", outtype="晶体管"))
              .encode("gbk"))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = dw.main(["check", str(p)])
check("GBK 表能读", rc == 1, f"rc={rc}")
check("GBK 表认出中文制式", "漏型" in buf.getvalue())

# ---------------------------------------------------------------- 24. 不重叠
print("\n== 24. 与其他工具不重叠 ==")
for tok in ("SMW", "SMD", "SMB", "SM0."):
    check(f"源码里不出现 {tok}（不碰寄存器）", tok not in SRC)
_BODY = SRC.split("def check(")[1].split("def render(")[0]
for tok in ("滤波", "脉冲捕捉", "SMW22", "6.4"):
    check(f"检查逻辑里不出现「{tok}」（归 dio_cfg_check.py）", tok not in _BODY)
check("源码里不出现「PTO」判据（归 pto_check.py）", "PTO" not in SRC.split("def render_map")[0])
check("BOUNDARY 里不出现「盲区」二字",
      all("盲区" not in b for b in dw.BOUNDARY))
check("BOUNDARY 至少 8 条", len(dw.BOUNDARY) >= 8, str(len(dw.BOUNDARY)))

# ---------------------------------------------------------------- 25. 覆盖率
print("\n== 25. 覆盖率 ==")
missing = [c for c in dw.CHECK_CODES if c not in SEEN]
check("每个 WIR 代码都被至少一个用例触发过", not missing, f"缺 {missing}")
for c in dw.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 10 条码", DOC.count("| WIR") >= 10, str(DOC.count("| WIR")))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
