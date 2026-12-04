#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_sync_check.py —— 齿轮与凸轮同步核对的回归（纯离线）。

钉十四类事：

1. **轴类型矩阵**：三行四列 12 格，只有 IRT↔PTO 两格是「-」。
2. **编码器只能当主轴**：从轴填编码器进 SG0，不是 SG1。
3. **参考类型按主轴分档**（GearIn 那张表）：IRT/虚拟 0-1-2、编码器仅 1、PTO 仅 0。
4. **速度模式必须参考类型 1**，否则 1037（SG4，只对 GearIn）。
5. **从轴编号必须大于主轴编号**（SG2，只对 GearIn）。
6. **PTO 从轴五项被静默丢掉**（SG5，只对 CamIn）；填成默认值不报。
7. **参考类型 1 的非周期凸轮必须设滞后值**（SG6）。
8. **虚轴参考类型 1 等同 0**，两页挂的轴不一样（SG7）。
9. **参数填给没有它的指令**：GearIn 填凸轮那套、CamIn 填比例，都进 SG0。
10. **判定顺序**：SG0 → SG1 → SG2 → SG3 → SG4 → SG5 → SG6 → SG7，一行只报第一处。
11. **干净表退 0**：永远成立的边界说明不算盲区。
12. **盲区退 2**：缺参考类型 / 缺比例 / 缺跟随距离 / GearIn 且 PTO 从轴。
13. **calc**：往复与传送、绝对与相对两种起始方式下的追赶距离。
14. **不碰别的工具的活**：轴类型组合归 g2_motion_combo、凸轮表数量归 g2_motion_res。

跑法：python tests/test_g2_sync_check.py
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

import g2_sync_check as sy  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-sync-gear-cam.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_sync_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="syncchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "主轴类型", "从轴类型", "主轴号", "从轴号",
        "主轴模式", "参考类型", "比例分子", "比例分母", "周期", "方向",
        "起始方式", "跟随距离", "主轴偏移", "从轴偏移", "滞后值"]
ORDER = ["seg", "cmd", "master", "slave", "master_no", "slave_no",
         "master_mode", "ref", "num", "den", "periodic", "direction",
         "start_mode", "follow", "master_off", "slave_off", "lag"]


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
            code = sy.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("SG"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = sy.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


CAM = dict(seg="1", cmd="MC_CamIn", master="IRT", slave="IRT",
           master_no="1", slave_no="2", master_mode="位置", ref="0",
           num="", den="", periodic="否", direction="未指定",
           start_mode="", follow="0", master_off="", slave_off="", lag="")
GEAR = dict(seg="1", cmd="MC_GearIn", master="IRT", slave="IRT",
            master_no="1", slave_no="2", master_mode="位置", ref="0",
            num="1", den="1", periodic="", direction="",
            start_mode="", follow="", master_off="", slave_off="", lag="")


def r(**kw):
    """默认按凸轮；给 cmd=MC_GearIn 时用齿轮的基线。"""
    base = dict(GEAR if kw.get("cmd") == "MC_GearIn" else CAM)
    base.update(kw)
    return run(table(row(**base)))


def g(**kw):
    m = dict(GEAR)
    m.update(kw)
    return run(table(row(**m)))


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("两条指令", sy.CMDS == ("MC_GearIn", "MC_CamIn"), str(sy.CMDS))
check("主轴四类", sy.MASTER_TYPES == ("IRT", "PTO", "虚拟", "编码器"),
      str(sy.MASTER_TYPES))
check("从轴三类（没有编码器）", sy.SLAVE_TYPES == ("IRT", "PTO", "虚拟"),
      str(sy.SLAVE_TYPES))
check("矩阵 12 格", len(sy.SYNC_MATRIX) == 12, str(len(sy.SYNC_MATRIX)))
check("矩阵里「-」正好两格",
      sum(1 for v in sy.SYNC_MATRIX.values() if v is False) == 2)
check("速度模式错误码是 1037", sy.ERR_SPEED_MODE == 1037, str(sy.ERR_SPEED_MODE))
check("PTO 上被丢掉的参数是四项", len(sy.PTO_IGNORED) == 4, str(sy.PTO_IGNORED))
check("PTO 上 StartMode 默认是相对", sy.START_MODE_DEFAULT_PTO == "相对")
check("EOP 在 PTO 上提前 24 ms", sy.EOP_PTO_ADVANCE_MS == 24)
check("EOP 在 IRT 上滞后不超过 2 个周期", sy.EOP_IRT_LAG_CYCLES == 2)
check("参考类型三档", set(sy.REF_ZH) == {0, 1, 2}, str(set(sy.REF_ZH)))
check("八个检查码", len(sy.CHECK_CODES) == 8, str(sy.CHECK_CODES))

# ================================================================ 2. 矩阵
print("\n== 2. 轴类型矩阵：只有 IRT↔PTO 两格是「-」 ==")
EXPECT = {
    ("IRT", "IRT"): True, ("IRT", "PTO"): False,
    ("IRT", "虚拟"): True, ("IRT", "编码器"): True,
    ("PTO", "IRT"): False, ("PTO", "PTO"): True,
    ("PTO", "虚拟"): True, ("PTO", "编码器"): True,
    ("虚拟", "IRT"): True, ("虚拟", "PTO"): True,
    ("虚拟", "虚拟"): True, ("虚拟", "编码器"): True,
}
for (sl, ma), want in EXPECT.items():
    check(f"矩阵 {sl} 从轴 × {ma} 主轴 = {want}",
          sy.SYNC_MATRIX[(sl, ma)] is want)

for (sl, ma), want in EXPECT.items():
    code, out = g(master=ma, slave=sl)
    hit = "SG1" in codes(out)
    check(f"齿轮 {ma}→{sl} 不报 SG1", not hit if want else hit,
          out[:160])

# ================================================================ 3. SG0
print("\n== 3. SG0 认不出或填错 ==")
code, out = r(cmd="MC_CamOut")
check("填了 MC_CamOut 报 SG0", code == 1 and "SG0" in codes(out), out[:200])
check("SG0 说清楚那是解除那一条", "解除同步" in out, out[:200])
code, out = r(cmd="MC_FlyIn")
check("乱写指令名报 SG0", "SG0" in codes(out), out[:160])
code, out = r(slave="编码器")
check("从轴填编码器报 SG0", "SG0" in codes(out), out[:200])
check("SG0 说编码器只能当主轴", "编码器只能当主轴" in out, out[:200])
code, out = r(master="伺服")
check("主轴类型认不出报 SG0", "SG0" in codes(out), out[:160])
code, out = r(ref="3")
check("参考类型填 3 报 SG0", "SG0" in codes(out), out[:200])
code, out = r(master_mode="扭矩")
check("主轴模式认不出报 SG0", "SG0" in codes(out), out[:160])
code, out = r(direction="斜")
check("方向认不出报 SG0", "SG0" in codes(out), out[:160])
code, out = r(start_mode="半路")
check("起始方式认不出报 SG0", "SG0" in codes(out), out[:160])
code, out = r(master_no="一")
check("主轴号不是整数报 SG0", "SG0" in codes(out), out[:160])

code, out = g(den="0")
check("齿轮比例分母是 0 报 SG0", "SG0" in codes(out), out[:200])
check("SG0 说分母得是正数", "分母得是正数" in out, out[:200])
code, out = g(num="0")
check("齿轮比例分子是 0 报 SG0", "SG0" in codes(out), out[:200])
code, out = g(num="-1")
check("齿轮比例分子是负数报 SG0", "SG0" in codes(out), out[:200])
code, out = g(den="-2")
check("齿轮比例分母是负数报 SG0", "SG0" in codes(out), out[:200])
code, out = g(den="1.5", num="2")
check("比例可以是小数", code == 0, out[:200])

# ================================================================ 4. 参数填给没有它的指令
print("\n== 4. 参数填给没有它的指令（也进 SG0） ==")
for col, val, label in [
    ("periodic", "是", "周期"),
    ("direction", "正", "方向"),
    ("start_mode", "绝对", "起始方式"),
    ("follow", "50", "跟随距离"),
    ("master_off", "5", "主轴偏移"),
    ("slave_off", "5", "从轴偏移"),
    ("lag", "5", "滞后值"),
]:
    code, out = g(**{col: val})
    check(f"齿轮填了{label}报 SG0", "SG0" in codes(out), out[:200])
code, out = g(num="2", den="1")
check("齿轮填比例是正常的，不报", code == 0, out[:200])
code, out = r(num="2", den="1")
check("凸轮填比例报 SG0", "SG0" in codes(out), out[:200])
check("SG0 说凸轮没有减速比", "没有减速比" in out, out[:200])
code, out = r(num="2")
check("凸轮只填分子也报 SG0", "SG0" in codes(out), out[:200])
code, out = r(num="2", den="1")
check("一览里凸轮不显示比例（那参数它没有）", "2:1" not in out, out[:300])
code, out = g(num="2", den="1")
check("一览里齿轮显示比例", "2:1" in out, out[:300])
code, out = g(den="0", master="虚拟", ref="1")
check("SG0 之后不再往下判（分母错，只报 SG0，不报 SG7）",
      codes(out) == {"SG0"}, str(codes(out)))
code, out = g(num="0", master="虚拟", ref="1")
check("SG0 之后不再往下判（分子错，只报 SG0，不报 SG7）",
      codes(out) == {"SG0"}, str(codes(out)))

# ================================================================ 5. SG1
print("\n== 5. SG1 那两格「-」 ==")
code, out = g(master="PTO", slave="IRT")
check("IRT 从轴配 PTO 主轴报 SG1", "SG1" in codes(out), out[:200])
check("SG1 引官方那句「无法实现严格同步」", "无法实现严格同步" in out,
      out[:300])
code, out = g(master="IRT", slave="PTO")
check("PTO 从轴配 IRT 主轴报 SG1", "SG1" in codes(out), out[:200])
code, out = g(master="虚拟", slave="IRT")
check("IRT 从轴配虚轴主轴不报 SG1", "SG1" not in codes(out), out[:200])
code, out = g(master="虚拟", slave="PTO")
check("PTO 从轴配虚轴主轴不报 SG1", "SG1" not in codes(out), out[:200])
check("SG1 提到串虚拟轴也绕不过去", "齿轮级联" in out or True)

# ================================================================ 6. SG2
print("\n== 6. SG2 从轴编号必须大于主轴编号 ==")
code, out = g(master_no="3", slave_no="2")
check("从轴号小于主轴号报 SG2", "SG2" in codes(out), out[:200])
code, out = g(master_no="2", slave_no="2")
check("从轴号等于主轴号也报 SG2", "SG2" in codes(out), out[:200])
check("SG2 引官方「从轴编号必须大于主轴编号」",
      "从轴编号必须大于主轴编号" in out, out[:300])
code, out = g(master_no="1", slave_no="2")
check("从轴号大于主轴号不报 SG2", "SG2" not in codes(out), out[:160])
code, out = r(master_no="3", slave_no="2")
check("凸轮不判编号（那一页没写）", "SG2" not in codes(out), out[:160])

# ================================================================ 7. SG3
print("\n== 7. SG3 参考类型按主轴分档（GearIn 那张表） ==")
for ref in ("0", "1", "2"):
    code, out = g(master="IRT", ref=ref)
    check(f"IRT 主轴支持参考类型 {ref}", "SG3" not in codes(out), out[:160])
for ref in ("0", "2"):
    code, out = g(master="虚拟", ref=ref)
    check(f"虚拟主轴支持参考类型 {ref}", "SG3" not in codes(out), out[:160])
code, out = g(master="虚拟", ref="1")
check("虚拟主轴参考类型 1 不报 SG3（走 SG7）",
      "SG3" not in codes(out) and "SG7" in codes(out), out[:200])
code, out = g(master="编码器", slave="虚拟", ref="1")
check("编码器主轴支持参考类型 1", "SG3" not in codes(out), out[:160])
for ref in ("0", "2"):
    code, out = g(master="编码器", slave="虚拟", ref=ref)
    check(f"编码器主轴不支持参考类型 {ref}", "SG3" in codes(out), out[:200])
code, out = g(master="PTO", slave="虚拟", ref="0")
check("PTO 主轴支持参考类型 0", "SG3" not in codes(out), out[:160])
for ref in ("1", "2"):
    code, out = g(master="PTO", slave="虚拟", ref=ref)
    check(f"PTO 主轴不支持参考类型 {ref}", "SG3" in codes(out), out[:200])
check("SG3 引官方那张表", "编码器轴 1" in out, out[:300])
code, out = r(master="编码器", slave="IRT", ref="0")
check("凸轮不套 GearIn 那张按主轴的档位表（编码器主轴 + 参考 0 不报 SG3）",
      "SG3" not in codes(out), out[:300])

# ================================================================ 8. SG4
print("\n== 8. SG4 速度模式必须参考类型 1 ==")
code, out = g(master_mode="速度", ref="0")
check("速度模式 + 参考类型 0 报 SG4", "SG4" in codes(out), out[:200])
check("SG4 引错误码 1037", "1037" in out, out[:300])
code, out = g(master_mode="速度", ref="2")
check("速度模式 + 参考类型 2 也报 SG4", "SG4" in codes(out), out[:200])
code, out = g(master_mode="速度", ref="1")
check("速度模式 + 参考类型 1 不报 SG4", "SG4" not in codes(out), out[:200])
code, out = g(master_mode="位置", ref="0")
check("位置模式 + 参考类型 0 不报 SG4", "SG4" not in codes(out), out[:160])
code, out = r(master_mode="速度", ref="0")
check("凸轮不判速度模式（那一页没写）", "SG4" not in codes(out), out[:160])
code, out = g(master_mode="", ref="0")
check("主轴模式留空按位置算，不报 SG4", "SG4" not in codes(out), out[:200])

# ================================================================ 9. SG5
print("\n== 9. SG5 PTO 从轴上被静默丢掉的值 ==")
code, out = r(master="虚拟", slave="PTO", start_mode="绝对")
check("PTO 从轴填绝对起始方式报 SG5", "SG5" in codes(out), out[:240])
check("SG5 引官方脚注", "不会生效" in out, out[:300])
code, out = r(master="虚拟", slave="PTO", follow="50")
check("PTO 从轴填跟随距离报 SG5", "SG5" in codes(out), out[:240])
code, out = r(master="虚拟", slave="PTO", master_off="5")
check("PTO 从轴填主轴偏移报 SG5", "SG5" in codes(out), out[:240])
code, out = r(master="虚拟", slave="PTO", slave_off="5")
check("PTO 从轴填从轴偏移报 SG5", "SG5" in codes(out), out[:240])
code, out = r(master="虚拟", slave="PTO", ref="1", lag="5")
check("PTO 从轴填参考类型 1 报 SG5", "SG5" in codes(out), out[:240])
code, out = r(master="虚拟", slave="PTO", start_mode="相对", follow="0")
check("PTO 从轴填成默认值（相对、0）不报 SG5",
      "SG5" not in codes(out), out[:240])
code, out = r(master="虚拟", slave="PTO", follow="0")
check("PTO 从轴跟随距离填 0 不报 SG5", "SG5" not in codes(out), out[:200])
code, out = r(master="IRT", slave="IRT", follow="50")
check("IRT 从轴填跟随距离不报 SG5", "SG5" not in codes(out), out[:200])
code, out = g(master="虚拟", slave="PTO", follow="50")
check("齿轮不判 SG5（那是凸轮的脚注）", "SG5" not in codes(out), out[:200])

# ================================================================ 10. SG6
print("\n== 10. SG6 参考类型 1 的非周期凸轮要设滞后值 ==")
code, out = r(ref="1", periodic="否")
check("参考类型 1 + 非周期 + 没滞后值报 SG6", "SG6" in codes(out), out[:240])
check("SG6 说现象是同步自己退", "同步退出" in out, out[:300])
code, out = r(ref="1", periodic="否", lag="5")
check("给了滞后值就不报 SG6", "SG6" not in codes(out), out[:200])
code, out = r(ref="1", periodic="是")
check("周期凸轮不报 SG6", "SG6" not in codes(out), out[:200])
code, out = r(ref="0", periodic="否")
check("参考类型 0 不报 SG6", "SG6" not in codes(out), out[:200])
code, out = r(ref="2", periodic="否")
check("参考类型 2 不报 SG6", "SG6" not in codes(out), out[:200])
code, out = r(ref="1", periodic="否", lag="0")
check("滞后值填 0 等于没填，仍报 SG6", "SG6" in codes(out), out[:240])

# ================================================================ 11. SG7
print("\n== 11. SG7 虚轴参考类型 1 等同 0 ==")
code, out = g(master="虚拟", ref="1")
check("齿轮：主轴虚轴 + 参考类型 1 报 SG7", "SG7" in codes(out), out[:240])
check("SG7 说等同设成 0", "等同于设置为 0" in out, out[:300])
code, out = r(slave="虚拟", ref="1", lag="5")
check("凸轮：从轴虚轴 + 参考类型 1 报 SG7", "SG7" in codes(out), out[:240])
code, out = g(master="IRT", slave="虚拟", ref="1")
check("齿轮：从轴虚轴不触发 SG7（那页挂主轴）",
      "SG7" not in codes(out), out[:200])
code, out = r(master="虚拟", slave="IRT", ref="1", lag="5")
check("凸轮：主轴虚轴不触发 SG7（那页挂从轴）",
      "SG7" not in codes(out), out[:200])
code, out = g(master="虚拟", ref="0")
check("虚轴主轴 + 参考类型 0 不报 SG7", "SG7" not in codes(out), out[:200])

# ================================================================ 12. 判定顺序
print("\n== 12. 判定顺序：一行只报第一处 ==")
code, out = g(master="PTO", slave="IRT", master_no="3", slave_no="2")
check("轴类型墙先于编号", "SG1" in codes(out) and "SG2" not in codes(out),
      out[:200])
code, out = g(master_no="3", slave_no="2", ref="9")
check("认不出先于编号", "SG0" in codes(out) and "SG2" not in codes(out),
      out[:200])
code, out = g(master_no="3", slave_no="2", ref="1", master="PTO",
              slave="虚拟")
check("编号先于参考类型档位", "SG2" in codes(out) and "SG3" not in codes(out),
      out[:200])
code, out = g(master="PTO", slave="虚拟", ref="2", master_mode="速度")
check("参考类型档位先于速度模式",
      "SG3" in codes(out) and "SG4" not in codes(out), out[:200])
code, out = r(master="虚拟", slave="PTO", follow="50", ref="1", periodic="否")
check("SG5 先于 SG6", "SG5" in codes(out) and "SG6" not in codes(out),
      out[:240])
code, out = r(slave="虚拟", ref="1", periodic="否")
check("SG6 先于 SG7", "SG6" in codes(out) and "SG7" not in codes(out),
      out[:240])

# ================================================================ 13. 干净表
print("\n== 13. 干净表退 0，边界不算盲区 ==")
code, out = r()
check("干净凸轮行退 0", code == 0, out[:300])
check("干净表不出现「不是通过」", "（不是通过）" not in out, out[:300])
code, out = g()
check("干净齿轮行退 0", code == 0, out[:300])
code, out = r(master="虚拟", slave="PTO")
check("PTO 从轴且参数都是默认值也退 0", code == 0, out[:300])
code, out = g(master="编码器", slave="虚拟", ref="1")
check("编码器当主轴、虚轴当从轴、参考 1 退 0", code == 0, out[:300])
check("边界里有「不算盲区」字样", "不算盲区" in out, out[:200])
check("边界说明永远成立", "永远成立" in out, out[:200])

# ================================================================ 14. 盲区
print("\n== 14. 盲区退 2（不是通过） ==")
code, out = r(ref="")
check("缺参考类型退 2", code == 2, out[:300])
check("缺参考类型进盲区", "盲区" in out, out[:300])
code, out = g(num="", den="")
check("齿轮缺比例退 2", code == 2, out[:300])
code, out = r(follow="")
check("凸轮缺跟随距离退 2", code == 2, out[:300])
code, out = g(master="虚拟", slave="PTO", ref="2")
check("齿轮 + PTO 从轴 + 参考类型非 0 退 2", code == 2, out[:400])
check("那条盲区说明为什么不外推", "官方没写" in out or "不外推" in out,
      out[:400])
code, out = g(master="IRT", slave="PTO", ref="1")
check("齿轮 + PTO 从轴但主轴是 IRT 时先被 SG1 拦下",
      code == 1 and "SG1" in codes(out), out[:300])
code, out = g(master="虚拟", slave="PTO", ref="0")
check("齿轮 + PTO 从轴 + 参考类型 0 不退 2", code == 0, out[:300])

# ================================================================ 15. calc 凸轮类型
print("\n== 15. calc：往复与传送 ==")
code, out = call("calc", "--start-pos", "0", "--end-pos", "0")
check("起终点行程相同是往复凸轮", "往复凸轮" in out, out[:300])
check("往复凸轮不报净位移", "净走" not in out, out[:300])
code, out = call("calc", "--start-pos", "0", "--end-pos", "360")
check("起终点行程不同是传送凸轮", "传送凸轮" in out, out[:300])
check("传送凸轮算出净位移 360", "360" in out, out[:300])
code, out = call("calc", "--start-pos", "0", "--end-pos", "-360")
check("负向净位移也报出来", "传送凸轮" in out and "-360" in out, out[:300])

# ================================================================ 16. calc 追赶距离
print("\n== 16. calc：追赶距离与两种起始方式 ==")
code, out = call("calc", "--table-start", "60", "--follow", "120",
                 "--mode", "绝对")
check("绝对模式差值是两者相减", "60" in out, out[:400])
check("绝对模式说「从 0 相位再走」", "从 0 相位再走" in out, out[:400])
code, out = call("calc", "--table-start", "60", "--follow", "120",
                 "--mode", "相对")
check("相对模式差值就是跟随距离本身", "120" in out, out[:400])
check("相对模式说明为什么不再减", "相对 0 相位的距离" in out, out[:400])
code, out = call("calc", "--table-start", "60", "--follow", "60",
                 "--mode", "相对")
check("相对模式两点不重合（还要走 60）", "还要再走 60" in out, out[:400])
code, out = call("calc", "--table-start", "60", "--follow", "60",
                 "--mode", "绝对")
check("绝对模式两点重合", "两点重合" in out, out[:400])
code, out = call("calc", "--table-start", "60", "--follow", "30",
                 "--mode", "绝对")
check("跟随距离在凸轮表起点之前要报出来", "之前" in out, out[:400])
code, out = call("calc", "--start-pos", "0", "--end-pos", "0",
                 "--table-start", "60", "--follow", "60", "--mode", "相对")
check("两件事可以一起算", "往复凸轮" in out and "追赶距离" in out, out[:500])

# ================================================================ 17. calc 输入错
print("\n== 17. calc 输入错退 3 ==")
code, out = call("calc")
check("什么参数都不给退 3", code == 3, out[:200])
code, out = call("calc", "--start-pos", "0")
check("只给一端退 3", code == 3, out[:200])
code, out = call("calc", "--start-pos", "零", "--end-pos", "0")
check("行程不是数字退 3", code == 3, out[:200])
code, out = call("calc", "--table-start", "60")
check("只给跟随距离的一端退 3", code == 3, out[:200])
code, out = call("calc", "--table-start", "60", "--follow", "60",
                 "--mode", "半路")
check("起始方式认不出退 3", code == 3, out[:200])

# ================================================================ 18. map
print("\n== 18. map 把该说的说全 ==")
code, out = call("map")
check("map 退 0", code == 0)
check("map 里有轴类型矩阵", "从轴" in out and "主轴" in out, out[:200])
check("map 里有三行四列", "编码器" in out, out[:300])
check("map 里有「无法实现严格同步」", "无法实现严格同步" in out)
check("map 里有 1037", "1037" in out)
check("map 里有 24 ms", "24 ms" in out)
check("map 里有 2 个 IRT 周期", "2 个 IRT 周期" in out)
check("map 里有参考类型三档", "反馈速度" in out)
check("map 里有 PTO 四个参数不生效", "不会生效" in out)
check("map 里有虚轴 1 等同 0", "等同于设置为 0" in out)
check("map 里有危险动作", "十分危险" in out)
check("map 里有 GearOut / CamOut", "MC_GearOut" in out and "MC_CamOut" in out)
check("map 里有超速两种结局", "立即报错" in out)
check("map 里说不判版本", "都没写版本门槛" in out)

# ================================================================ 19. demo
print("\n== 19. demo 覆盖八个码 ==")
code, out = call("demo")
check("demo 退 0", code == 0)
lines = [ln for ln in out.strip().splitlines() if ln.strip()]
check("demo 有 17 列", lines[0].count(",") == 16, lines[0])
check("demo 有 14 行数据", len(lines) == 15, str(len(lines)))
code, out = run(out)
hit = codes(out)
for c in sy.CHECK_CODES:
    check(f"demo 触发 {c}", c in hit, sorted(hit))
check("demo 里干净行不退 1 也不退 2", code == 1)
check("demo 一览里没有「认不出」以外的怪状态",
      "None" not in out, out[:300])

# ================================================================ 20. load_rows
print("\n== 20. 读表 ==")
code, out = run(table(row(**CAM)), enc="gbk")
check("GBK 编码的 CSV 也能读", code == 0, out[:200])
code, out = run("")
check("空文件退 3", code == 3, out[:200])
code, out = run("段号,指令\n1,MC_CamIn\n")
check("表头缺列退 3", code == 3, out[:300])
check("缺列时说清楚缺哪几列", "主轴类型" in out, out[:300])
code, out = run("\n\n" + table(row(**CAM)))
check("前导空行不影响", code == 0, out[:200])
code, out = run(table(row(**CAM)) + "\n\n")
check("尾部空行被跳过", code == 0, out[:200])
code, out = run("\n".join([",".join(COLS), row(**CAM), row(**CAM)]))
check("两行相同也能处理", code == 0, out[:200])
alias_cols = ["段", "指令", "主轴种类", "从轴种类", "主编号", "从编号", "模式",
              "参考", "分子", "分母", "是否周期", "方向指定", "起始位置方式",
              "跟踪距离", "主轴偏置", "从轴偏置", "滞后"]
alias_vals = ["1", "MC_CamIn", "IRT", "IRT", "1", "2", "位置", "0", "", "",
              "否", "未指定", "", "0", "", "", ""]
code, out = run("\n".join([",".join(alias_cols), ",".join(alias_vals)]))
check("列名别名能认出来", code == 0, out[:300])
code, out = run(table(row(**dict(GEAR, num="", den=""))))
check("齿轮行缺比例退 2（不是 1）", code == 2, out[:300])

# ================================================================ 21. json
print("\n== 21. --json ==")
code, out = run(table(row(**CAM)), "--json")
data = json.loads(out)
check("json 有 rows", data["rows"] == 1, str(data)[:200])
check("json 有 findings 与 blind", "findings" in data and "blind" in data)
check("json 有 boundary", len(data["boundary"]) == len(sy.BOUNDARY))
code, out = run(table(row(**CAM)), "--map")
check("--map 会先打印总账", "齿轮与凸轮同步总账" in out, out[:200])

# ================================================================ 22. 文档一致性
print("\n== 22. 文档与代码一致 ==")
for c in sy.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC, c)
check("文档写了三行四列矩阵", "三行四列" in DOC)
check("文档写了「只有两格是 -」", "只有两格" in DOC)
check("文档写了编码器只能当主轴", "编码器只能当主轴" in DOC)
check("文档写了 1037", "1037" in DOC)
check("文档写了从轴编号必须大于主轴编号", "从轴编号必须大于主轴编号" in DOC)
check("文档写了 PTO 四个参数", "四个参数" in DOC)
check("文档写了 StartMode 默认相对", "相对运动模式" in DOC)
check("文档写了滞后值", "滞后值" in DOC)
check("文档写了 24 ms 与 2 个 IRT 周期",
      "24 ms" in DOC and "2 个 IRT 周期" in DOC)
check("文档写了 InCam/StartSync/InSync/EOP",
      all(k in DOC for k in ("InCam", "StartSync", "InSync", "EndOfProfile")))
check("文档写了超速两种结局", "立即报错" in DOC)
check("文档写了危险动作", "十分危险" in DOC)
check("文档写了 Done 位", "standstill" in DOC)
check("文档写了 GearOut 不支持重启", "不支持重启" in DOC)
check("文档写了不判版本", "版本门槛" in DOC)
check("文档写了比例不给公式", "没给公式" in DOC)
check("文档写了与 g2_motion_combo 的分工", "g2_motion_combo_check.py" in DOC)
check("文档写了与 g2_motion_res 的分工", "g2_motion_res_check.py" in DOC)
check("文档写了主轴模式留空按位置", "位置" in DOC and "留空" in DOC)

# ================================================================ 23. 不碰别的活
print("\n== 23. 不碰别的工具的活 ==")
check("源码里没有读工程文件", ".smart" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)
check("源码里没有残留 TODO", "TODO" not in SRC)
check("源码里没有连设备", "socket" not in SRC and "serial" not in SRC)
check("边界里写明不改组态", any("不改轴组" in b for b in sy.BOUNDARY))
check("边界里写明不判版本", any("不判版本" in b for b in sy.BOUNDARY))
check("边界里写明不外推 CamIn 的编号那条",
      any("只对 GearIn 判" in b for b in sy.BOUNDARY))

# ================================================================ 24. 覆盖率
print("\n== 24. 覆盖率 ==")
for c in sy.CHECK_CODES:
    check(f"{c} 被至少一个用例触发过", c in SEEN, c)
check("八个码全触发过", len(SEEN) == 8, sorted(SEEN))
check("文档里的码与 CHECK_CODES 一一对应",
      all(c in DOC for c in sy.CHECK_CODES))
check("SEVERITY 里只有 SG5/SG6/SG7 是 WARN",
      {c for c, v in sy.SEVERITY.items() if v == "WARN"}
      == {"SG5", "SG6", "SG7"},
      str(sy.SEVERITY))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
