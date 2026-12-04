#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_torque_check.py —— 扭矩三条指令核对的回归（纯离线）。

钉十三类事：

1. **三条各干一件事**：Control 切模式 / Limiting 限值加固定停止 / Range 上下限。
2. **报文分工**：Control 与 Range 走 750，Limiting 走 105。
3. **单位分工**：Control 用 Nm，另两条用百分比。
4. **三条都要 IRT 轴**（TQ1）。
5. **Limiting 与另两条互斥**（TQ3）。
6. **固定停止检测要位置环**，扭矩模式下不生效（TQ4）。
7. **Range 的上下限带方向**：上限不能为负、下限不能为正（TQ5）。
8. **Range 超范围静默按 2 倍基准**（TQ7）；**Limiting 超范围报参数非法**（TQ6）。
9. **TorqueRamp=0 是没有斜坡**，不是慢慢加（TQ7）。
10. **参数填给没有它的指令**：Control 没有下限、Range 没有 Mode 与斜坡。
11. **判定顺序**：TQ0 → TQ1 → TQ2 → TQ3 → TQ4 → TQ5 → TQ6 → TQ7。
12. **calc 能对上官方那个例子**：0.13 Nm ↔ 16#0ECA。
13. **不碰别的工具的活**：轴类型组合归 g2_motion_combo、同步归 g2_sync。

跑法：python tests/test_g2_torque_check.py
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

import g2_torque_check as tq  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-torque.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_torque_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="torquechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "轴类型", "报文", "Mode", "单位", "设定值",
        "下限值", "斜坡", "驱动器就绪", "位置环生效", "同时执行的扭矩指令"]
ORDER = ["seg", "cmd", "axis", "msg", "mode", "unit", "value", "lower",
         "ramp", "drive", "pos_loop", "others"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(m[k] for k in ORDER)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = tq.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("TQ"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = tq.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


CTRL = dict(seg="1", cmd="MC_TorqueControl", axis="IRT", msg="750", mode="0",
            unit="Nm", value="1.2", lower="", ramp="0.5", drive="是",
            pos_loop="", others="")
LIM = dict(seg="1", cmd="MC_TorqueLimiting", axis="IRT", msg="105", mode="0",
           unit="%", value="60", lower="", ramp="", drive="是",
           pos_loop="是", others="")
RANGE = dict(seg="1", cmd="MC_TorqueRange", axis="IRT", msg="750", mode="",
             unit="%", value="150", lower="-150", ramp="", drive="是",
             pos_loop="", others="")


def c(**kw):
    m = dict(CTRL)
    m.update(kw)
    return run(table(row(**m)))


def l(**kw):
    m = dict(LIM)
    m.update(kw)
    return run(table(row(**m)))


def g(**kw):
    m = dict(RANGE)
    m.update(kw)
    return run(table(row(**m)))


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("三条指令", tq.CMDS == ("MC_TorqueControl", "MC_TorqueLimiting",
                          "MC_TorqueRange"), str(tq.CMDS))
check("Control 走 750", tq.MSG_FOR["MC_TorqueControl"] == "750")
check("Limiting 走 105", tq.MSG_FOR["MC_TorqueLimiting"] == "105")
check("Range 走 750", tq.MSG_FOR["MC_TorqueRange"] == "750")
check("Control 用 Nm", tq.UNIT_FOR["MC_TorqueControl"] == "Nm")
check("Limiting 用百分比", tq.UNIT_FOR["MC_TorqueLimiting"] == "%")
check("Range 用百分比", tq.UNIT_FOR["MC_TorqueRange"] == "%")
check("三条都要 IRT", tq.AXIS_OK == "IRT", tq.AXIS_OK)
check("扭矩有效范围 ±200%", tq.TORQUE_MAX_PCT == 200, str(tq.TORQUE_MAX_PCT))
check("Limit 范围 [0,100]", (tq.LIMIT_MIN, tq.LIMIT_MAX) == (0, 100))
check("Range 上限 [0,200]",
      (tq.RANGE_UPPER_MIN, tq.RANGE_UPPER_MAX) == (0, 200))
check("Range 下限 [-200,0]",
      (tq.RANGE_LOWER_MIN, tq.RANGE_LOWER_MAX) == (-200, 0))
check("超范围生效倍数是 2", tq.RANGE_OVER_FACTOR == 2)
check("报文满量程是 16384", tq.RAW_FULL == 16384, hex(tq.RAW_FULL))
check("STW1.14 与 Mode 一一对应",
      tq.STW1_14 == {0: 0, 1: 1}, str(tq.STW1_14))
check("八个检查码", len(tq.CHECK_CODES) == 8, str(tq.CHECK_CODES))

# ================================================================ 2. 干净三行
print("\n== 2. 三条各自的干净行 ==")
code, out = c()
check("干净 Control 行退 0", code == 0, out[:300])
code, out = l()
check("干净 Limiting 行退 0", code == 0, out[:300])
code, out = g()
check("干净 Range 行退 0", code == 0, out[:300])
check("干净表不出现「不是通过」", "（不是通过）" not in out, out[:300])
code, out = l(mode="1", pos_loop="是")
check("固定停止 + 位置环生效退 0", code == 0, out[:300])

# ================================================================ 3. TQ0
print("\n== 3. TQ0 认不出或填错 ==")
code, out = c(cmd="MC_Torque")
check("指令认不出报 TQ0", "TQ0" in codes(out), out[:200])
code, out = c(axis="伺服")
check("轴类型认不出报 TQ0", "TQ0" in codes(out), out[:200])
code, out = c(msg="111")
check("报文认不出报 TQ0", "TQ0" in codes(out), out[:200])
code, out = c(unit="N")
check("单位认不出报 TQ0", "TQ0" in codes(out), out[:200])
code, out = c(mode="2")
check("Mode 填 2 报 TQ0", "TQ0" in codes(out), out[:200])
code, out = c(value="一牛米")
check("设定值不是数字报 TQ0", "TQ0" in codes(out), out[:200])
code, out = g(lower="负一百")
check("下限值不是数字报 TQ0", "TQ0" in codes(out), out[:200])

# ================================================================ 4. 参数填给没有它的指令
print("\n== 4. 参数填给没有它的指令（也进 TQ0） ==")
code, out = c(lower="-50")
check("Control 填了下限值报 TQ0", "TQ0" in codes(out), out[:240])
check("TQ0 说那是 Range 的引脚", "LowerLimit" in out, out[:240])
code, out = g(mode="0")
check("Range 填了 Mode 报 TQ0", "TQ0" in codes(out), out[:240])
check("TQ0 说 Range 没有 Mode", "没有这个引脚" in out, out[:240])
check("一览里 Range 不显示「限值 / 固定停止」（那不是它的概念）",
      "扭矩上下限 限值" not in out and "扭矩上下限 固定停止" not in out,
      out[:400])
code, out = g(ramp="1")
check("Range 填了斜坡报 TQ0", "TQ0" in codes(out), out[:240])
code, out = l(ramp="1")
check("Limiting 填了斜坡报 TQ0", "TQ0" in codes(out), out[:240])
code, out = l(lower="-50")
check("Limiting 填了下限值报 TQ0", "TQ0" in codes(out), out[:240])

# ================================================================ 5. 单位
print("\n== 5. 单位与指令不匹配（TQ0） ==")
code, out = l(unit="Nm")
check("Limiting 填 Nm 报 TQ0", "TQ0" in codes(out), out[:240])
check("TQ0 引「以百分比形式」", "百分比" in out, out[:240])
code, out = c(unit="%")
check("Control 填百分比报 TQ0", "TQ0" in codes(out), out[:240])
check("TQ0 引「单位：Nm」", "单位：Nm" in out, out[:240])
code, out = g(unit="Nm")
check("Range 填 Nm 报 TQ0", "TQ0" in codes(out), out[:240])
code, out = l(unit="%")
check("Limiting 填百分比不报", code == 0, out[:200])

# ================================================================ 6. TQ1
print("\n== 6. TQ1 轴类型必须 IRT ==")
for ax in ("PTO", "虚拟", "编码器"):
    code, out = c(axis=ax)
    check(f"Control 用 {ax} 轴报 TQ1", "TQ1" in codes(out), out[:240])
code, out = l(axis="PTO")
check("Limiting 用 PTO 轴报 TQ1", "TQ1" in codes(out), out[:240])
code, out = g(axis="虚拟")
check("Range 用虚轴报 TQ1", "TQ1" in codes(out), out[:240])
check("TQ1 引「IRT 轴对应的驱动器」", "IRT 轴对应的驱动器" in out, out[:300])
code, out = c(axis="IRT")
check("IRT 轴不报 TQ1", "TQ1" not in codes(out), out[:200])

# ================================================================ 7. TQ2
print("\n== 7. TQ2 报文分工 ==")
code, out = c(msg="105")
check("Control 配 105 报 TQ2", "TQ2" in codes(out), out[:240])
code, out = g(msg="105")
check("Range 配 105 报 TQ2", "TQ2" in codes(out), out[:240])
code, out = l(msg="750")
check("Limiting 配 750 报 TQ2", "TQ2" in codes(out), out[:240])
check("TQ2 引官方 FAQ 那句", "750 报文实现" in out, out[:400])
code, out = l(msg="105")
check("Limiting 配 105 不报", code == 0, out[:200])
code, out = c(msg="750")
check("Control 配 750 不报", code == 0, out[:200])

# ================================================================ 8. TQ3
print("\n== 8. TQ3 Limiting 与另两条互斥 ==")
code, out = l(others="MC_TorqueControl")
check("Limiting 与 Control 同时跑报 TQ3", "TQ3" in codes(out), out[:300])
check("TQ3 引「不允许调用该指令」", "不允许调用该指令" in out, out[:400])
code, out = l(others="MC_TorqueRange")
check("Limiting 与 Range 同时跑报 TQ3", "TQ3" in codes(out), out[:300])
code, out = l(others="MC_TorqueControl,MC_TorqueRange")
check("两条都在时报一条 TQ3", list(codes(out)).count("TQ3") == 1, str(codes(out)))
code, out = l(others="")
check("没别的扭矩指令不报 TQ3", "TQ3" not in codes(out), out[:200])
code, out = c(others="MC_TorqueRange")
check("Control 行不判这条互斥（官方那句挂在 Limiting 上）",
      "TQ3" not in codes(out), out[:240])

# ================================================================ 9. TQ4
print("\n== 9. TQ4 固定停止检测要位置环 ==")
code, out = l(mode="1", pos_loop="否")
check("固定停止 + 位置环不生效报 TQ4", "TQ4" in codes(out), out[:300])
check("TQ4 引「该模式需要在电机位置环生效」", "位置环生效" in out, out[:400])
code, out = l(mode="0", pos_loop="否")
check("限值模式不看位置环", "TQ4" not in codes(out), out[:200])
code, out = l(mode="1", pos_loop="是")
check("固定停止 + 位置环生效不报 TQ4", "TQ4" not in codes(out), out[:200])

# ================================================================ 10. TQ5
print("\n== 10. TQ5 Range 的上下限符号 ==")
code, out = g(value="-50")
check("上限填负数报 TQ5", "TQ5" in codes(out), out[:240])
check("TQ5 引「上限值不能为负数」", "不能为负数" in out, out[:300])
code, out = g(lower="50")
check("下限填正数报 TQ5", "TQ5" in codes(out), out[:240])
check("TQ5 引「下限值不能为正数」", "不能为正数" in out, out[:300])
code, out = g(value="0", lower="0")
check("上下限都填 0 不报 TQ5（0 在两侧范围里）",
      "TQ5" not in codes(out), out[:200])
code, out = g(value="200", lower="-200")
check("上下限取到边界不报 TQ5", "TQ5" not in codes(out), out[:200])

# ================================================================ 11. TQ6
print("\n== 11. TQ6 Limiting 的 Limit 超出 [0,100] ==")
code, out = l(value="120")
check("Limit 填 120 报 TQ6", "TQ6" in codes(out), out[:240])
check("TQ6 引「参数非法」", "参数非法" in out, out[:300])
code, out = l(value="-1")
check("Limit 填 -1 报 TQ6", "TQ6" in codes(out), out[:240])
code, out = l(value="0")
check("Limit 填 0 不报 TQ6", "TQ6" not in codes(out), out[:200])
code, out = l(value="100")
check("Limit 填 100 不报 TQ6", "TQ6" not in codes(out), out[:200])

# ================================================================ 12. TQ7
print("\n== 12. TQ7 静默改行为的两处 ==")
code, out = g(value="250")
check("Range 上限 250 报 TQ7", "TQ7" in codes(out), out[:300])
check("TQ7 引「2 × 扭矩基准值」", "扭矩基准值" in out, out[:400])
code, out = g(lower="-250")
check("Range 下限 -250 报 TQ7", "TQ7" in codes(out), out[:300])
code, out = g(value="250", lower="-250")
check("两侧都超时一条 TQ7 说两件事", "；" in out, out[:400])
code, out = c(ramp="0")
check("TorqueRamp 填 0 报 TQ7", "TQ7" in codes(out), out[:300])
check("TQ7 引「直接发送给驱动器」", "直接发送给驱动器" in out, out[:400])
code, out = c(ramp="0.5")
check("TorqueRamp 填 0.5 不报", "TQ7" not in codes(out), out[:200])
code, out = l(value="60")
check("Limiting 不判 Range 那两条超范围", "TQ7" not in codes(out), out[:200])

# ================================================================ 13. 判定顺序
print("\n== 13. 判定顺序：一行只报第一处 ==")
code, out = c(cmd="MC_Torque", axis="PTO", msg="105")
check("认不出先于轴类型", "TQ0" in codes(out) and "TQ1" not in codes(out),
      out[:200])
code, out = c(axis="PTO", msg="105")
check("轴类型墙先于报文", "TQ1" in codes(out) and "TQ2" not in codes(out),
      out[:240])
code, out = l(msg="750", others="MC_TorqueControl")
check("报文先于互斥", "TQ2" in codes(out) and "TQ3" not in codes(out),
      out[:240])
code, out = l(mode="1", pos_loop="否", value="120")
check("位置环先于 Limit 范围", "TQ4" in codes(out) and "TQ6" not in codes(out),
      out[:300])
code, out = g(value="-250")
check("符号先于超范围", "TQ5" in codes(out) and "TQ7" not in codes(out),
      out[:300])
code, out = g(unit="Nm", value="250")
check("单位错先于超范围", "TQ0" in codes(out) and "TQ7" not in codes(out),
      out[:300])

# ================================================================ 14. 盲区
print("\n== 14. 盲区退 2（不是通过） ==")
code, out = c(value="")
check("Control 缺设定值退 2", code == 2, out[:300])
code, out = c(mode="")
check("Control 缺 Mode 退 2", code == 2, out[:300])
code, out = l(pos_loop="")
check("Limiting 缺位置环退 2", code == 2, out[:300])
code, out = c(drive="")
check("缺驱动器就绪退 2", code == 2, out[:300])
code, out = c(unit="")
check("缺单位退 2", code == 2, out[:300])
check("盲区里说清缺的是什么", "盲区" in out, out[:400])
code, out = c(value="1e9")
check("Torque 数值大得不像 Nm 退 2", code == 2, out[:400])

# ================================================================ 15. calc
print("\n== 15. calc：扭矩与报文原始值 ==")
code, out = call("calc", "--ref", "0.5625", "--torque", "0.13")
check("0.13 Nm 算成 16#0ECA（对得上官方例子）", "16#0ECA" in out, out[:400])
raw_line = next((ln for ln in out.splitlines() if "报文原始值" in ln), "")
check("报文原始值那一行就是 3786 = 16#0ECA",
      "3786" in raw_line and "0ECA" in raw_line, raw_line)
check("同时给出百分比 23.11%", "23.11" in out, out[:400])
check("说明取整方式", "截断" in out, out[:500])
code, out = call("calc", "--ref", "0.5625", "--raw", "0x0ECA")
check("16#0ECA 反算出 0.13 Nm", "0.129982" in out or "0.13" in out, out[:400])
code, out = call("calc", "--ref", "0.5625", "--raw", "3786")
check("原始值可以写十进制", "16#0ECA" in out, out[:400])
code, out = call("calc", "--ref", "1", "--torque", "3")
check("超出 ±200% 退 1", code == 1, out[:400])
check("超出时说官方没说后果", "官方没说超了会怎样" in out, out[:400])
code, out = call("calc", "--ref", "1", "--torque", "1")
check("正好 100% 退 0", code == 0, out[:400])
code, out = call("calc", "--ref", "1", "--torque", "2")
check("正好 200% 退 0", code == 0, out[:400])

# ================================================================ 16. calc 输入错
print("\n== 16. calc 输入错退 3 ==")
code, out = call("calc")
check("什么参数都不给退 3", code == 3, out[:200])
code, out = call("calc", "--ref", "0.5")
check("只给参考扭矩退 3", code == 3, out[:200])
code, out = call("calc", "--ref", "abc", "--torque", "1")
check("参考扭矩不是数字退 3", code == 3, out[:200])
code, out = call("calc", "--ref", "0", "--torque", "1")
check("参考扭矩为 0 退 3", code == 3, out[:200])
code, out = call("calc", "--ref", "0.5", "--raw", "0xZZ")
check("原始值认不出退 3", code == 3, out[:200])

# ================================================================ 17. map
print("\n== 17. map 把该说的说全 ==")
code, out = call("map")
check("map 退 0", code == 0)
check("map 里有三条的名字", all(k in out for k in tq.CMDS), out[:200])
check("map 里有报文分工", "750" in out and "105" in out)
check("map 里有 STW1.14", "STW1.14" in out)
check("map 里有 16#4000 与 P2003", "16#4000" in out and "P2003" in out)
check("map 里有 0.008 显示成 0.01", "0.008" in out and "0.01" in out)
check("map 里有固定停止三条路径", "异常脱离" in out)
check("map 里有飞车", "飞车" in out)
check("map 里有互斥那句", "不允许调用该指令" in out)
check("map 里有基准值四种情况", "使用离线值" in out)
check("map 里有 Config_Warning", "Config_Warning" in out)

# ================================================================ 18. demo
print("\n== 18. demo 覆盖八个码 ==")
code, out = call("demo")
check("demo 退 0", code == 0)
lines = [ln for ln in out.strip().splitlines() if ln.strip()]
check("demo 有 12 列", lines[0].count(",") == 11, lines[0])
check("demo 有 15 行数据", len(lines) == 16, str(len(lines)))
code, out = run(out)
hit = codes(out)
for c_ in tq.CHECK_CODES:
    check(f"demo 触发 {c_}", c_ in hit, sorted(hit))
check("demo 里有干净行也有问题行", code == 1, str(code))
check("一览里没有 None", "None" not in out, out[:300])

# ================================================================ 19. load_rows
print("\n== 19. 读表 ==")
code, out = run(table(row(**CTRL)), enc="gbk")
check("GBK 编码的 CSV 也能读", code == 0, out[:200])
code, out = run("")
check("空文件退 3", code == 3, out[:200])
code, out = run("段号,指令\n1,MC_TorqueControl\n")
check("表头缺列退 3", code == 3, out[:300])
check("缺列时说清楚缺哪几列", "轴类型" in out, out[:300])
code, out = run("\n\n" + table(row(**CTRL)))
check("前导空行不影响", code == 0, out[:200])
code, out = run(table(row(**CTRL)) + "\n\n")
check("尾部空行被跳过", code == 0, out[:200])
alias_cols = ["段", "指令", "轴种类", "报文号", "模式", "量纲", "扭矩值",
              "下限", "扭矩斜坡", "就绪", "位置环", "并存指令"]
alias_vals = ["1", "MC_TorqueControl", "IRT", "750", "0", "Nm", "1.2",
              "", "0.5", "是", "", ""]
code, out = run("\n".join([",".join(alias_cols), ",".join(alias_vals)]))
check("列名别名能认出来", code == 0, out[:300])

# ================================================================ 20. json
print("\n== 20. --json ==")
code, out = run(table(row(**CTRL)), "--json")
data = json.loads(out)
check("json 有 rows", data["rows"] == 1, str(data)[:200])
check("json 有 findings 与 blind", "findings" in data and "blind" in data)
check("json 有 boundary", len(data["boundary"]) == len(tq.BOUNDARY))
code, out = run(table(row(**CTRL)), "--map")
check("--map 会先打印总账", "扭矩三条指令总账" in out, out[:200])

# ================================================================ 21. 文档一致性
print("\n== 21. 文档与代码一致 ==")
for c_ in tq.CHECK_CODES:
    check(f"文档里有 {c_}", c_ in DOC, c_)
check("文档写了报文分工", "750" in DOC and "105" in DOC)
check("文档写了 STW1.14", "STW1.14" in DOC)
check("文档写了 16#4000 与 P2003", "16#4000" in DOC and "P2003" in DOC)
check("文档写了截断取整", "截断" in DOC)
check("文档写了 0.008 显示成 0.01", "0.008" in DOC)
check("文档写了固定停止三条路径", "异常脱离" in DOC)
check("文档写了夹紧时报错但不进 ErrorStop", "ErrorStop" in DOC)
check("文档写了飞车", "飞车" in DOC)
check("文档写了互斥", "不允许调用该指令" in DOC)
check("文档写了基准值四种情况", "使用离线值" in DOC)
check("文档写了超范围 2 倍基准", "2 × 扭矩基准值" in DOC)
check("文档写了「参数非法」", "参数非法" in DOC)
check("文档写了 Enable 是电平不是上升沿", "电平" in DOC)
check("文档写了与 g2_motion_combo 的分工", "g2_motion_combo_check.py" in DOC)
check("文档写了与 g2_sync 的分工", "g2_sync_check.py" in DOC)
check("文档写了不判 PZD 长度", "PZD" in DOC)

# ================================================================ 22. 不碰别的活
print("\n== 22. 不碰别的工具的活 ==")
check("源码里没有读工程文件", ".smart" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)
check("源码里没有残留 TODO", "TODO" not in SRC)
check("源码里没有连设备", "socket" not in SRC and "serial" not in SRC)
check("边界里写明不改组态", any("不改轴组" in b for b in tq.BOUNDARY))
check("边界里写明不判 Torque 是否超 200%",
      any("正负 200%" in b for b in tq.BOUNDARY))

# ================================================================ 23. 覆盖率
print("\n== 23. 覆盖率 ==")
for c_ in tq.CHECK_CODES:
    check(f"{c_} 被至少一个用例触发过", c_ in SEEN, c_)
check("八个码全触发过", len(SEEN) == 8, sorted(SEEN))
check("文档里的码与 CHECK_CODES 一一对应",
      all(c_ in DOC for c_ in tq.CHECK_CODES))
check("SEVERITY 里只有 TQ7 是 WARN",
      {k for k, v in tq.SEVERITY.items() if v == "WARN"} == {"TQ7"},
      str(tq.SEVERITY))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
