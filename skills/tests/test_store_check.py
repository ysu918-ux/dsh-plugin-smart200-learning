#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_store_check.py —— 存储区范围核对的回归（纯离线）。

钉十类事：

1. **三张表不是一个表改数字**：V3.0 只有 SR40/ST40 与 SR60/ST60（没有 20/30 点），
   V2.8 的表里没有 CR，V2.0~2.7 才有 CR。
2. **L 区 64 → 1024**：V2 档 `LB0~LB63`，V3.0 是 `LB0~LB1023`。
3. **M 区 256 → 512 位**：V2 到 `M31.7`，V3.0 到 `M63.7`。
4. **V 区按型号与固件两维**：SR40 在 V2.7/2.8/3.0 分别是 16384/20480/81920。
5. **过程映像与模拟量三档一致**：`I0.0~I31.7`、`AIW0~AIW110`。
6. **DB2 只有 V3.0 起有**。
7. **宽度要匹配区**：HC 只能双字、AI/AQ 只能字、T/C 不带宽度。
8. **宽度跨尾也算越界**：`VD24574` 在 V2.8 的 SR60 上占到 VB24577。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **本工具不碰 V 区总账**：源码里不出现 SMW / 滤波 / 保持区判据。

跑法：python tests/test_store_check.py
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

import store_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "store-range.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "store_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="storechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["程序", "地址", "说明"]
HEADER = ",".join(COLS)
ORDER = ["pou", "addr", "note"]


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
        rc = sc.main(["check", str(p), *extra])
    return rc, out.getvalue() + err.getvalue()


def codes(text: str, *extra: str) -> tuple[int, set[str], str]:
    rc, out = run(text, *extra)
    got = set(re.findall(r"\[\s*(MEM\d+)\]", out))
    SEEN.update(got)
    return rc, got, out


def one(r: str, *extra: str) -> tuple[int, set[str], str]:
    return codes(table(r), *extra)


V2 = ("--cpu", "SR60", "--fw", "V2.8")
V3 = ("--cpu", "SR40", "--fw", "V3.0")

# ---------------------------------------------------------------- 1. 常量与码表
print("\n== 1. 常量与码表 ==")
check("9 个检查码", len(sc.CHECK_CODES) == 9, str(len(sc.CHECK_CODES)))
check("码表从 MEM0 到 MEM8",
      list(sc.CHECK_CODES) == [f"MEM{i}" for i in range(9)])
check("每条码都有标题", all(c in sc.CODE_TITLE for c in sc.CHECK_CODES))
check("每条码都是 ERROR",
      all(sc.SEVERITY[c] == "ERROR" for c in sc.CHECK_CODES))
check("L 区 V2 上限 63", sc.L_MAX_V2 == 63)
check("L 区 V3 上限 1023", sc.L_MAX_V30 == 1023)
check("L 区两代不是同一个数", sc.L_MAX_V2 != sc.L_MAX_V30)
check("M 区 V2 上限 31", sc.M_BYTE_V2 == 31)
check("M 区 V3 上限 63", sc.M_BYTE_V30 == 63)
check("M 区两代不是同一个数", sc.M_BYTE_V2 != sc.M_BYTE_V30)
check("过程映像上限 31", sc.IO_BYTE_MAX == 31)
check("模拟量通道上限 110", sc.ANA_WORD_MAX == 110)
check("累加器上限 3", sc.AC_MAX == 3)
check("三档固件常量不同",
      len({sc.FW_V2_OLD, sc.FW_V28, sc.FW_V30, sc.FW_V31}) == 4)

# ---------------------------------------------------------------- 2. CPU 型号
print("\n== 2. CPU 型号 ==")
check("SR40", sc.parse_cpu("SR40") == "SR40")
check("ST40", sc.parse_cpu("ST40") == "ST40")
check("CR20s 保留 s（CR20 不是型号）", sc.parse_cpu("CR20s") == "CR20s")
check("小写 sr40", sc.parse_cpu("sr40") == "SR40")
check("带空格", sc.parse_cpu(" SR60 ") == "SR60")
check("SR401 认不出", sc.parse_cpu("SR401") is None)
check("S7400 认不出", sc.parse_cpu("S7400") is None)
check("空串认不出", sc.parse_cpu("") is None)

# ---------------------------------------------------------------- 3. 固件分档
print("\n== 3. 固件分档 ==")
check("V2.5 归 V2.0~2.7", sc.parse_fw("V2.5") == sc.FW_V2_OLD)
check("V2.0 归 V2.0~2.7", sc.parse_fw("V2.0") == sc.FW_V2_OLD)
check("V2.7 归 V2.0~2.7", sc.parse_fw("V2.7") == sc.FW_V2_OLD)
check("V2.8 归 V2.8", sc.parse_fw("V2.8") == sc.FW_V28)
check("V3.0 归 V3.0", sc.parse_fw("V3.0") == sc.FW_V30)
check("V3.1 归 V3.1+", sc.parse_fw("V3.1") == sc.FW_V31)
check("V3.3 归 V3.1+", sc.parse_fw("V3.3") == sc.FW_V31)
check("不带 V 也认", sc.parse_fw("2.8") == sc.FW_V28)
check("V2 只给大版本认不出", sc.parse_fw("V2") is None)
check("V1.0 认不出", sc.parse_fw("V1.0") is None)
check("空串认不出", sc.parse_fw("") is None)

# ---------------------------------------------------------------- 4. 地址解析
print("\n== 4. 地址解析 ==")
a = sc.parse_addr("VW100")
check("VW100", a and a["area"] == "V" and a["width"] == "W" and a["num"] == 100)
a = sc.parse_addr("M0.0")
check("M0.0 带位号", a and a["area"] == "M" and a["bit"] == 0)
a = sc.parse_addr("AIW16")
check("AIW16", a and a["area"] == "AI" and a["width"] == "W")
a = sc.parse_addr("DB2W0")
check("DB2W0", a and a["area"] == "DB2" and a["num"] == 0)
check("小写 vw100", sc.parse_addr("vw100") is not None)
check("M0.8 认不出（位只到 7）", sc.parse_addr("M0.8") is None)
check("X0.0 认不出", sc.parse_addr("X0.0") is None)
check("空串认不出", sc.parse_addr("") is None)
check("DB2.DBW0 这种写法认不出", sc.parse_addr("DB2.DBW0") is None)

# ---------------------------------------------------------------- 5. 宽度
print("\n== 5. 访问宽度 ==")
check("VB 宽度 B", sc.effective_width(sc.parse_addr("VB0")) == "B")
check("VW 宽度 W", sc.effective_width(sc.parse_addr("VW0")) == "W")
check("VD 宽度 D", sc.effective_width(sc.parse_addr("VD0")) == "D")
check("不给宽度默认字节", sc.effective_width(sc.parse_addr("V0")) == "B")
check("位访问没有宽度", sc.effective_width(sc.parse_addr("M0.0")) is None)
check("AI 归一成字", sc.effective_width(sc.parse_addr("AIW16")) == "W")
check("AQ 归一成字", sc.effective_width(sc.parse_addr("AQW16")) == "W")
check("HC 归一成双字", sc.effective_width(sc.parse_addr("HC0")) == "D")
check("T 归一成字", sc.effective_width(sc.parse_addr("T37")) == "W")
check("HC0 不带宽度是合法的", sc.width_ok(sc.parse_addr("HC0")))
check("HCW0 不合法", not sc.width_ok(sc.parse_addr("HCW0")))
check("AIW16 合法", sc.width_ok(sc.parse_addr("AIW16")))
check("AIB16 不合法", not sc.width_ok(sc.parse_addr("AIB16")))
check("AQD16 不合法", not sc.width_ok(sc.parse_addr("AQD16")))
check("T37 不带宽度合法", sc.width_ok(sc.parse_addr("T37")))
check("T37W 这种写法根本认不出", sc.parse_addr("T37W") is None)
check("VW100 合法", sc.width_ok(sc.parse_addr("VW100")))
check("M0.0 位访问合法", sc.width_ok(sc.parse_addr("M0.0")))

# ---------------------------------------------------------------- 6. 上限表
print("\n== 6. 上限表 ==")
lim = sc.limits_for("SR40", sc.FW_V2_OLD)
check("V2.7 SR40 的 V 区 16384", lim and lim["v"] == 16384, str(lim))
lim = sc.limits_for("SR40", sc.FW_V28)
check("V2.8 SR40 的 V 区 20480", lim and lim["v"] == 20480)
lim = sc.limits_for("SR40", sc.FW_V30)
check("V3.0 SR40 的 V 区 81920", lim and lim["v"] == 81920)
check("SR40 三代 V 区互不相同",
      sc.limits_for("SR40", sc.FW_V2_OLD)["v"]
      != sc.limits_for("SR40", sc.FW_V28)["v"]
      != sc.limits_for("SR40", sc.FW_V30)["v"])
lim = sc.limits_for("SR60", sc.FW_V30)
check("V3.0 SR60 的 V 区 102400", lim and lim["v"] == 102400)
check("V3.0 SR60 的程序 102400", lim and lim["prog"] == 102400)
lim = sc.limits_for("CR20s", sc.FW_V2_OLD)
check("V2.7 CR20s 的 V 区 8192", lim and lim["v"] == 8192)

# 紧凑型六个型号（官方《通过软件更新固件》materialaggregation_134）：
# CR20s / CR30s / CR40s / CR60s（无卡槽）+ CR40 / CR60（有卡槽，固件只到 V2.2）。
# 六个都要查得到 8 KB，而且 CR40 与 CR40s 不许被合成同一个键。
for _m in ("CR20s", "CR30s", "CR40s", "CR60s", "CR40", "CR60"):
    _lim = sc.limits_for(_m, sc.FW_V2_OLD)
    check(f"V2.7 {_m} 有档案且 V 区 8192", _lim is not None and _lim["v"] == 8192,
          str(_lim))
check("CR40 与 CR40s 是两个键", "CR40" in sc.VBYTES_V2_OLD and "CR40s" in sc.VBYTES_V2_OLD)
check("表里没有 CR20（只有 CR20s）", "CR20" not in sc.VBYTES_V2_OLD)
check("表里没有 CR30（只有 CR30s）", "CR30" not in sc.VBYTES_V2_OLD)
check("CR20 认不出型号（不是 CR20s 的别名）", sc.parse_cpu("CR20") is None)
check("CR40s 认得出且保留 s", sc.parse_cpu("CR40s") == "CR40s")
check("V2.8 没有 CR20s", sc.limits_for("CR20s", sc.FW_V28) is None)
check("V3.0 没有 SR20", sc.limits_for("SR20", sc.FW_V30) is None)
check("V3.0 没有 SR30", sc.limits_for("SR30", sc.FW_V30) is None)
check("V2.7 有 SR20", sc.limits_for("SR20", sc.FW_V2_OLD) is not None)
check("V2.8 L 区 63", sc.limits_for("SR20", sc.FW_V28)["l_max"] == 63)
check("V3.0 L 区 1023", sc.limits_for("SR40", sc.FW_V30)["l_max"] == 1023)
check("V2.8 M 区 31", sc.limits_for("SR20", sc.FW_V28)["m_max"] == 31)
check("V3.0 M 区 63", sc.limits_for("SR40", sc.FW_V30)["m_max"] == 63)
check("V2.8 没有 DB2", sc.limits_for("SR20", sc.FW_V28)["db2"] is False)
check("V3.0 有 DB2", sc.limits_for("SR40", sc.FW_V30)["db2"] is True)
check("V2.8 程序大小按型号分档",
      sc.limits_for("SR20", sc.FW_V28)["prog"] != sc.limits_for("SR60", sc.FW_V28)["prog"])

# ---------------------------------------------------------------- 7. MEM0
print("\n== 7. MEM0 认不出 ==")
rc, got, out = one(row(addr="X0.0"), *V2)
check("X0.0 报 MEM0", "MEM0" in got, out)
rc, got, out = one(row(addr="M0.8"), *V2)
check("位号 8 报 MEM0", "MEM0" in got, out)
rc, got, out = one(row(addr="AC5"), *V2)
check("AC5 报 MEM0（累加器只有 4 个）", "MEM0" in got, out)
rc, got, out = one(row(addr="AC3"), *V2)
check("AC3 不报", "MEM0" not in got, out)
rc, got, out = one(row(addr="VW100"), *V2)
check("正常地址不报 MEM0", "MEM0" not in got, out)

# ---------------------------------------------------------------- 8. MEM1
print("\n== 8. MEM1 型号与固件组合 ==")
rc, got, out = one(row(addr="VW100"), "--cpu", "SR20", "--fw", "V3.0")
check("SR20 + V3.0 报 MEM1", "MEM1" in got, out)
check("MEM1 定位写「整个型号」", "整个型号" in out, out)
check("MEM1 文案点出 V3.0 只有 40/60 点", "SR40 / ST40" in out, out)
rc, got, out = one(row(addr="VW100"), "--cpu", "CR20s", "--fw", "V2.8")
check("CR20s + V2.8 报 MEM1", "MEM1" in got, out)
check("MEM1 文案点出 V2.8 没有 CR", "没有 CR" in out, out)
rc, got, out = one(row(addr="VW100"), "--cpu", "CR20s", "--fw", "V2.5")
check("CR20s + V2.5 不报 MEM1", "MEM1" not in got, out)
rc, got, out = one(row(addr="VW100"), "--cpu", "SR20", "--fw", "V3.1")
check("SR20 + V3.1 也报 MEM1（按 V3.0 表）", "MEM1" in got, out)

# ---------------------------------------------------------------- 9. MEM2
print("\n== 9. MEM2 M 区越界 ==")
rc, got, out = one(row(addr="M40.0"), *V2)
check("V2 的 M40.0 报 MEM2", "MEM2" in got, out)
rc, got, out = one(row(addr="M31.7"), *V2)
check("V2 的 M31.7 不报", "MEM2" not in got, out)
rc, got, out = one(row(addr="M32.0"), *V2)
check("V2 的 M32.0 报 MEM2", "MEM2" in got, out)
rc, got, out = one(row(addr="M40.0"), *V3)
check("V3.0 的 M40.0 不报", "MEM2" not in got, out)
rc, got, out = one(row(addr="M63.7"), *V3)
check("V3.0 的 M63.7 不报", "MEM2" not in got, out)
rc, got, out = one(row(addr="M64.0"), *V3)
check("V3.0 的 M64.0 报 MEM2", "MEM2" in got, out)

# ---------------------------------------------------------------- 10. MEM3
print("\n== 10. MEM3 L 区越界 ==")
rc, got, out = one(row(addr="LB64"), *V2)
check("V2 的 LB64 报 MEM3", "MEM3" in got, out)
rc, got, out = one(row(addr="LB63"), *V2)
check("V2 的 LB63 不报", "MEM3" not in got, out)
rc, got, out = one(row(addr="LB100"), *V3)
check("V3.0 的 LB100 不报", "MEM3" not in got, out)
rc, got, out = one(row(addr="LB1023"), *V3)
check("V3.0 的 LB1023 不报", "MEM3" not in got, out)
rc, got, out = one(row(addr="LB1024"), *V3)
check("V3.0 的 LB1024 报 MEM3", "MEM3" in got, out)
check("MEM3 文案写出字节数", "1024 字节" in out, out)

# ---------------------------------------------------------------- 11. MEM4
print("\n== 11. MEM4 模拟量通道 ==")
rc, got, out = one(row(addr="AIW111"), *V2)
check("AIW111 报 MEM4", "MEM4" in got, out)
rc, got, out = one(row(addr="AIW110"), *V2)
check("AIW110 不报", "MEM4" not in got, out)
rc, got, out = one(row(addr="AQW111"), *V2)
check("AQW111 报 MEM4", "MEM4" in got, out)
rc, got, out = one(row(addr="AIW111"), *V3)
check("V3.0 的 AIW111 也报 MEM4（三档一致）", "MEM4" in got, out)

# ---------------------------------------------------------------- 12. MEM5
print("\n== 12. MEM5 过程映像 ==")
rc, got, out = one(row(addr="I32.0"), *V2)
check("I32.0 报 MEM5", "MEM5" in got, out)
rc, got, out = one(row(addr="I31.7"), *V2)
check("I31.7 不报", "MEM5" not in got, out)
rc, got, out = one(row(addr="Q32.0"), *V2)
check("Q32.0 报 MEM5", "MEM5" in got, out)
rc, got, out = one(row(addr="Q31.7"), *V3)
check("V3.0 的 Q31.7 不报", "MEM5" not in got, out)

# ---------------------------------------------------------------- 13. MEM6
print("\n== 13. MEM6 DB2 ==")
rc, got, out = one(row(addr="DB2W0"), *V2)
check("V2 用 DB2 报 MEM6", "MEM6" in got, out)
check("MEM6 引用官方括注", "仅 3.0 或以上版本" in out, out)
rc, got, out = one(row(addr="DB2W0"), *V3)
check("V3.0 用 DB2 不报", "MEM6" not in got, out)

# ---------------------------------------------------------------- 14. MEM7
print("\n== 14. MEM7 V 区越界 ==")
rc, got, out = one(row(addr="VD24574"), *V2)
check("V2.8 SR60 的 VD24574 报 MEM7", "MEM7" in got, out)
rc, got, out = one(row(addr="VD24572"), *V2)
check("VD24572 刚好放得下不报", "MEM7" not in got, out)
rc, got, out = one(row(addr="VB24575"), *V2)
check("最后一个字节 VB24575 不报", "MEM7" not in got, out)
rc, got, out = one(row(addr="VB24576"), *V2)
check("VB24576 报 MEM7", "MEM7" in got, out)
rc, got, out = one(row(addr="VW24575"), *V2)
check("VW24575 跨尾也报", "MEM7" in got, out)
rc, got, out = one(row(addr="VD81918"), *V3)
check("V3.0 SR40 的 VD81918 跨尾报", "MEM7" in got, out)
rc, got, out = one(row(addr="VD81916"), *V3)
check("V3.0 SR40 的 VD81916 刚好放得下", "MEM7" not in got, out)

# ---------------------------------------------------------------- 15. MEM8
print("\n== 15. MEM8 宽度与区 ==")
rc, got, out = one(row(addr="HCW0"), *V2)
check("HCW0 报 MEM8", "MEM8" in got, out)
rc, got, out = one(row(addr="HC0"), *V2)
check("HC0 不报", "MEM8" not in got, out)
rc, got, out = one(row(addr="AIB16"), *V2)
check("AIB16 报 MEM8", "MEM8" in got, out)
rc, got, out = one(row(addr="AIW16"), *V2)
check("AIW16 不报", "MEM8" not in got, out)
rc, got, out = one(row(addr="T37W"), *V2)
check("T37W 报 MEM0（写法认不出，不是宽度错）", "MEM0" in got, out)
_, _, out8 = one(row(addr="HCW0"), *V2)
check("MEM8 文案引用「仅可作为双字」", "仅可作为双字" in out8, out8)

# ---------------------------------------------------------------- 16. 退出码
print("\n== 16. 退出码 ==")
rc, got, out = one(row(addr="VW100"), *V2)
check("干净表退 0", rc == 0, f"rc={rc} got={got}")
check("干净表写「没查出问题」", "没查出问题" in out, out)
rc, got, out = one(row(addr="VW100"))
check("没给型号与固件落盲区退 2", rc == 2, f"rc={rc}")
check("盲区里点名范围跳过", "范围那几条全跳过" in out, out)
rc, got, out = one(row(addr="VW100"), "--cpu", "SR40", "--fw", "V3.1")
check("G2 固件退 2 并说明按 V3.0 表", rc == 2 and "按 V3.0 表判" in out, out)
rc, got, out = one(row(addr="S0.0"), *V2)
check("表里有 S 区落盲区退 2", rc == 2, f"rc={rc}")
check("盲区里点名 S 区与 SM 区", "S 区或 SM 区" in out, out)
err2 = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = sc.main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在报错到 stderr", "找不到文件" in err2.getvalue(), err2.getvalue())
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = sc.main(["check", str(p)])
check("空文件退 3", rc == 3)
p = TMP / "nohdr.csv"
p.write_text("甲,乙\n1,2\n", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = sc.main(["check", str(p)])
check("没有「地址」列退 3", rc == 3)
check("报错里点名缺哪一列", "地址" in err2.getvalue(), err2.getvalue())
p = TMP / "onlyhdr.csv"
p.write_text(HEADER + "\n", encoding="utf-8")
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
    rc = sc.main(["check", str(p)])
check("只有表头退 3", rc == 3, f"rc={rc}")
check("报错里点名只有表头", "只有表头" in err2.getvalue(), err2.getvalue())

# ---------------------------------------------------------------- 17. demo
print("\n== 17. demo 覆盖九个码 ==")
check("demo 有表头", sc.DEMO.splitlines()[0] == HEADER)
check("demo 行数与常量一致",
      len(sc.DEMO.strip().splitlines()) == 1 + len(sc._DEMO_ROWS))
rc, got, out = codes(sc.DEMO, *V2)
check("demo 退 1", rc == 1, f"rc={rc}")
check("demo 覆盖 8 个行级码（MEM1 是型号级的，另有专门用例）",
      got == set(sc.CHECK_CODES) - {"MEM1"}, f"got={sorted(got)}")
check("demo 里 MEM0 报两次（X0.0 与 M0.8）", out.count("[MEM0]") == 2, out)

# ---------------------------------------------------------------- 18. JSON
print("\n== 18. JSON ==")
_n[0] += 1
p = TMP / f"j{_n[0]}.csv"
p.write_text(table(row(addr="M40.0")), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = sc.main(["check", str(p), *V2, "--json"])
d = json.loads(buf.getvalue())
check("JSON 能解析", isinstance(d, dict))
check("JSON 里有 findings", bool(d.get("findings")))
check("JSON 里有 codes", d.get("codes") == list(sc.CHECK_CODES))
check("JSON 里有 boundary", d.get("boundary") == sc.BOUNDARY)
check("JSON 里有 cpu 与 fw", d.get("cpu") == "SR60" and d.get("fw") == sc.FW_V28)
check("JSON 模式下退出码照旧", rc == 1, f"rc={rc}")

# ---------------------------------------------------------------- 19. limits
print("\n== 19. limits 子命令 ==")


def runlimits(*args: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        sc.main(["limits", *args])
    return buf.getvalue()


o = runlimits("--cpu", "SR40", "--fw", "V3.0")
check("limits 写出 81920", "81920" in o, o)
check("limits 写出 LB1023", "LB1023" in o, o)
check("limits 写出 M63.7", "M63.7" in o, o)
check("limits 写出 DB2 支持", "DB2 区            支持" in o, o)
o = runlimits("--cpu", "SR40", "--fw", "V2.8")
check("V2.8 limits 写出 LB63", "LB63" in o, o)
check("V2.8 limits 写出 M31.7", "M31.7" in o, o)
check("V2.8 limits 说 DB2 不支持", "不支持" in o, o)
o = runlimits("--cpu", "SR20", "--fw", "V3.0")
check("不存在的组合说明白", "在 V3.0 上不存在" in o, o)
check("并列出三档型号", "V2.8" in o and "V3.0" in o, o)
o = runlimits("--cpu", "XX40", "--fw", "V3.0")
check("型号认不出时提示", "认不出 CPU 型号" in o, o)
o = runlimits("--cpu", "SR40", "--fw", "V9.0")
check("固件认不出时提示", "认不出固件档" in o, o)
o = runlimits("--cpu", "SR40", "--fw", "V3.1")
check("G2 会提示按 V3.0 表", "G2（V3.1 起）" in o, o)

# ---------------------------------------------------------------- 20. map
print("\n== 20. map ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sc.main(["map"])
m = buf.getvalue()
check("map 里没有 markdown 粗体", "**" not in m,
      [l for l in m.splitlines() if "**" in l])
check("map 写出三档 L 区", "LB0~LB1023" in m and "LB0~LB63" in m)
check("map 写出 M 区两档", "M31.7" in m and "M63.7" in m)
check("map 写出 I31.7", "I31.7" in m)
check("map 写出 AIW110", "AIW110" in m)
check("map 写出 DB2 只 3.0 有", "DB2 区只有 3.0 或以上版本才有" in m)
check("map 写出高低字节序", "高地址，低字节" in m)
check("map 写出交叠", "VD100 包括 VW100 与 VW102" in m)
check("map 写出实数范围", "1.175495E-38" in m and "3.402823E+38" in m)
check("map 写出双字无符号上限", "4294967295" in m)
check("map 写出有符号下限", "-2147483648" in m)
check("map 说明不判 S 区与 SM 区", "S 区与 SM 区的上限" in m)

# ---------------------------------------------------------------- 21. 编码
print("\n== 21. 编码 ==")
p = TMP / "gbk.csv"
p.write_bytes(table(row(addr="M40.0", note="中文备注")).encode("gbk"))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = sc.main(["check", str(p), *V2])
check("GBK 表能读", rc == 1, f"rc={rc}")
check("GBK 表里的中文备注出来了", "中文备注" in buf.getvalue())

# ---------------------------------------------------------------- 22. 不重叠
print("\n== 22. 与其他工具不重叠 ==")
_BODY = SRC.split("def check(")[1].split("def render(")[0]
for tok in ("SMW", "SMD", "SMB", "保持区", "滤波"):
    check(f"检查逻辑里不出现「{tok}」", tok not in _BODY)
check("BOUNDARY 里不出现「盲区」二字",
      all("盲区" not in b for b in sc.BOUNDARY))
check("BOUNDARY 至少 8 条", len(sc.BOUNDARY) >= 8, str(len(sc.BOUNDARY)))
check("BOUNDARY 说明 AI/AQ 两个数对不上",
      any("266" in b for b in sc.BOUNDARY))

# ---------------------------------------------------------------- 23. 覆盖率
print("\n== 23. 覆盖率 ==")
missing = [c for c in sc.CHECK_CODES if c not in SEEN]
check("每个 MEM 代码都被至少一个用例触发过", not missing, f"缺 {missing}")
for c in sc.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 9 条码", DOC.count("| MEM") >= 9, str(DOC.count("| MEM")))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
