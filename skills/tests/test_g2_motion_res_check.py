#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_motion_res_check.py — G2 V3.2 运动控制资源预算的回归。

钉九类事：

1. **六个数不是可相加的配额**：总轴 16 / 物理 8 / PTO 5 / 虚拟 16 / 编码器轴 2 /
   IRT 8。5+8+16+2 = 31 是错的。官方极端例 3 IRT + 5 PTO + 8 虚拟 = **16**，正好顶到上限。
2. **物理可动轴是 PTO + IRT 的合计**：5 根 PTO + 8 根 IRT 各自没超，**合计 13 超 8**。
   这是最容易漏的一道门，两个单列检查都会放过它。
3. **HSC6/HSC7 与编码器轴共享**：都不启用 2 个、启用 1 个剩 1 个、启用 2 个剩 0 个。
4. **IRT 轴在 V3.0/V3.1 上是 0**：不是「超配」，是**这个对象不存在**。
5. **凸轮两个「点数」不能混**：关键点 361、表中最大点数 65535、合计 1444。
6. **不要用「合计 < 表数 × 单表」推「有表没填满」**：1444 ÷ 361 = 4，
   8 张满表本来就不成立——第一版就是在这里报了假警报。
7. **R6 与 R7 分工**：R6 管硬上限 2，R7 只管共享把上限压低，不重复报。
8. **十一条码逐条可达**（R0~R10）。
9. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。

跑法：python tests/test_g2_motion_res_check.py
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

import g2_motion_res_check as g2  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-motion-res.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_motion_res_check.py").read_text(encoding="utf-8")

HEADER = ("机型,固件,总轴,PTO轴,IRT轴,虚拟轴,编码器轴,HSC6,HSC7,"
          "轴组数,每组轴数,轴组含IRT,凸轮表数,单表关键点,凸轮合计关键点,IRT周期")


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
    data, err = g2.load_rows(p)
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
        rc = g2.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="g2res_"))

    # ---------------------------------------------------------------- 一、常量
    ok("**总轴 16**", g2.MAX_TOTAL_AXIS == 16)
    ok("**物理可动轴 8**", g2.MAX_PHYS_AXIS == 8)
    ok("**PTO 5**", g2.MAX_PTO == 5)
    ok("**虚拟轴 16**", g2.MAX_VIRT == 16)
    ok("**本地编码器轴 2**", g2.MAX_ENC == 2)
    ok("**PN IRT 8**", g2.MAX_IRT == 8)
    ok("**六个数相加是 31，但那不是可用总数**",
       g2.MAX_PTO + g2.MAX_IRT + g2.MAX_VIRT + g2.MAX_ENC == 31)
    ok("**官方极端例 3 + 5 + 8 = 16，正好顶到总轴上限**",
       3 + 5 + 8 == g2.MAX_TOTAL_AXIS)
    ok("轴组单组 3 轴", g2.MAX_AXES_PER_GROUP == 3)
    ok("轴组最多 2 组", g2.MAX_GROUPS == 2)
    # v5.134.0：旧断言 `IRT_IN_GROUP_OK is False` 把 V3.2 的口径冻结成了永久结论。
    # 现在按固件求值：V3.2 及以前不许，V3.3 起允许（S5619）。
    ok("**V3.2 的 IRT 轴不得配进轴组**", g2.irt_in_group_ok((3, 2)) is False)
    ok("**V3.1 的 IRT 轴不得配进轴组**", g2.irt_in_group_ok((3, 1)) is False)
    ok("**V3.3 起 IRT 轴可以配进轴组**", g2.irt_in_group_ok((3, 3)) is True)
    ok("**固件没给就判不了 IRT 轴组**（不按新版猜）",
       g2.irt_in_group_ok(None) is None)
    ok("IRT 轴组门槛是 V3.3", g2.IRT_IN_GROUP_FROM == (3, 3))
    ok("凸轮 8 表 / 361 关键点 / 1444 合计 / 65535 最大点数",
       (g2.MAX_CAM_TABLES, g2.MAX_CAM_KEYPOINTS,
        g2.MAX_CAM_KEYPOINTS_ALL, g2.MAX_CAM_POINTS) == (8, 361, 1444, 65535))
    ok("**65535 与 361 是不同计数**", g2.MAX_CAM_POINTS != g2.MAX_CAM_KEYPOINTS)
    ok("**1444 ÷ 361 = 4，最多 4 张满表**", g2.MAX_CAM_KEYPOINTS_ALL // g2.MAX_CAM_KEYPOINTS == 4)
    ok("PTO 同步插补时钟 4 ms", g2.PTO_SYNC_CLOCK_MS == 4)
    ok("5 根 PTO 约占 35%", g2.PTO_5_SHARE_PCT == 35)

    # ---------------------------------------------------------------- 二、解析
    ok("32 → 32", g2.parse_int("32") == (32, None))
    ok("空值 → (None, None)", g2.parse_int("") == (None, None))
    v, e = g2.parse_int("abc")
    ok("认不出要报错", v is None and e and "认不出" in e)
    ok("「3+3」→ [3, 3]", g2.parse_group_sizes("3+3") == ([3, 3], None))
    ok("「3、3」也认", g2.parse_group_sizes("3、3") == ([3, 3], None))
    ok("「3/3」也认", g2.parse_group_sizes("3/3") == ([3, 3], None))
    ok("空 → 空列表", g2.parse_group_sizes("") == ([], None))
    v, e = g2.parse_group_sizes("3+abc")
    ok("组内非数字要报错", e is not None)
    ok("「1ms」→ 1.0", g2.parse_irt_ms("1ms") == (1.0, None))
    ok("「4 ms」→ 4.0", g2.parse_irt_ms("4 ms") == (4.0, None))
    ok("「2」→ 2.0", g2.parse_irt_ms("2") == (2.0, None))
    v, e = g2.parse_irt_ms("快")
    ok("周期认不出要报错", v is None and e and "认不出" in e)
    v, e = g2.parse_irt_ms("0")
    ok("周期 0 要报错", v is None and e and "大于 0" in e)

    # ---------------------------------------------------------------- 三、HSC 共享
    ok("**都不启用 → 编码器轴上限 2**", g2.enc_max_with_hsc(False, False) == 2)
    ok("**只启用 HSC6 → 1**", g2.enc_max_with_hsc(True, False) == 1)
    ok("**只启用 HSC7 → 1**", g2.enc_max_with_hsc(False, True) == 1)
    ok("**两个都启用 → 0**", g2.enc_max_with_hsc(True, True) == 0)
    ok("都没填（None）按没启用算", g2.enc_max_with_hsc(None, None) == 2)

    # ---------------------------------------------------------------- 四、IRT 建议
    ok("**1 ms → 建议 ≤2 根**", g2.suggest_irt_axes(1.0) == 2)
    ok("**2 ms → 建议 ≤4 根**", g2.suggest_irt_axes(2.0) == 4)
    ok("**4 ms → 建议 ≤8 根**", g2.suggest_irt_axes(4.0) == 8)
    ok("0.5 ms 不在建议表里", g2.suggest_irt_axes(0.5) is None)
    ok("**V3.2 才有 IRT 轴**", g2.irt_available((3, 2)) is True)
    ok("**V3.1 没有 IRT 轴**", g2.irt_available((3, 1)) is False)
    ok("**V3.0 没有 IRT 轴**", g2.irt_available((3, 0)) is False)
    ok("**PTO 5 根 ≈ 35%**", g2.pto_share_pct(5) == 35)
    ok("**单根 PTO ≈ 7%（inferred 线性折算）**", g2.pto_share_pct(1) == 7)

    # ---------------------------------------------------------------- 五、R0
    f, _ = g2.check(load(tmp, "A,V3.2,,abc,0,0,0,否,否,,,,,,,4ms"), {})
    ok("PTO 写 abc → R0", "R0" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,,,,很快"), {})
    ok("IRT 周期写「很快」→ R0", "R0" in codes(f))
    f, _ = g2.check(load(tmp, "A,V9.9,,0,0,0,0,否,否,,,,,,,4ms"), {})
    ok("固件写 V9.9 不报 R0（只是版本高）", "R0" not in codes(f))

    # ---------------------------------------------------------------- 六、R1 总轴
    f, _ = g2.check(load(tmp, "A,V3.2,17,5,3,8,0,否,否,,,,,,,4ms"), {})
    ok("**总轴 17 → R1**", "R1" in codes(f))
    ok("R1 说明里带 16", "16" in text_of(f, "R1"))
    f, _ = g2.check(load(tmp, "A,V3.2,,5,3,9,0,否,否,,,,,,,4ms"), {})
    ok("**没填总轴时按 PTO+IRT+虚拟 之和判**（5+3+9=17）", "R1" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,16,5,3,8,0,否,否,,,,,,,4ms"), {})
    ok("**5+3+8=16 不报 R1**（正好到顶）", "R1" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,20,0,0,4,0,否,否,,,,,,,4ms"), {})
    sev = [x["severity"] for x in of(f, "R1")]
    ok("**登记的总轴与各类之和不等 → R1 WARN**", "WARN" in sev, sev)

    # ---------------------------------------------------------------- 七、R2 物理可动轴
    f, _ = g2.check(load(tmp, "A,V3.2,,5,8,0,0,否,否,,,,,,,4ms"), {})
    ok("**5 PTO + 8 IRT = 13 → R2**（各自都没超）", "R2" in codes(f))
    ok("**R2 是唯一能抓这个组合的码**", "R3" not in codes(f) and "R4" not in codes(f))
    ok("R2 说明里写「合计」或「= 13」",
       "13" in text_of(f, "R2"))
    f, _ = g2.check(load(tmp, "A,V3.2,,5,3,0,0,否,否,,,,,,,4ms"), {})
    ok("**5 + 3 = 8 不报 R2**（正好到顶）", "R2" not in codes(f))

    # ---------------------------------------------------------------- 八、R3/R4/R5/R6
    f, _ = g2.check(load(tmp, "A,V3.2,,6,0,0,0,否,否,,,,,,,4ms"), {})
    ok("**PTO 6 → R3**", "R3" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,5,0,0,0,否,否,,,,,,,4ms"), {})
    ok("PTO 5 不报 R3", "R3" not in codes(f))

    f, _ = g2.check(load(tmp, "A,V3.2,,0,9,0,0,否,否,,,,,,,4ms"), {})
    ok("**IRT 9 → R4**", "R4" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.1,,0,4,0,0,否,否,,,,,,,4ms"), {})
    ok("**V3.1 上填 IRT 轴 → R4**", "R4" in codes(f))
    ok("**R4 说「上限是 0」而不是「超配」**", "上限是 0" in text_of(f, "R4"))
    f, _ = g2.check(load(tmp, "A,V3.0,,0,2,0,0,否,否,,,,,,,4ms"), {})
    ok("**V3.0 上填 IRT 轴也报 R4**", "R4" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,8,0,0,否,否,,,,,,,4ms"), {})
    ok("IRT 8 不报 R4", "R4" not in codes(f))

    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,17,0,否,否,,,,,,,4ms"), {})
    ok("**虚拟轴 17 → R5**", "R5" in codes(f))

    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,3,否,否,,,,,,,4ms"), {})
    ok("**编码器轴 3 → R6**", "R6" in codes(f))
    ok("**R6 管硬上限，此时不报 R7**",
       "R6" in codes(f) and "R7" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,2,否,否,,,,,,,4ms"), {})
    ok("编码器轴 2 不报 R6", "R6" not in codes(f))

    # ---------------------------------------------------------------- 九、R7 共享
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,2,是,否,,,,,,,4ms"), {})
    ok("**启用 HSC6 + 编码器轴 2 → R7**", "R7" in codes(f))
    ok("R7 说「最多 1 个」", "最多 1 个" in text_of(f, "R7"))
    ok("**R7 与 R6 不重复报**", "R6" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,1,是,是,,,,,,,4ms"), {})
    ok("**HSC6 与 HSC7 都启用 + 编码器轴 1 → R7**", "R7" in codes(f))
    ok("R7 说「最多 0 个」", "最多 0 个" in text_of(f, "R7"))
    ok("**R7 说「同时启用」**", "同时启用" in text_of(f, "R7"))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,1,是,否,,,,,,,4ms"), {})
    ok("**启用 HSC6 + 编码器轴 1 合法**", "R7" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,是,是,,,,,,,4ms"), {})
    ok("**两个都启用 + 编码器轴 0 合法**", "R7" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,2,否,否,,,,,,,4ms"), {})
    ok("**都没启用时 R7 不误报**（第一版在这里说成「启用 HSC7」）",
       "R7" not in codes(f))

    # ---------------------------------------------------------------- 十、R8a~R8f 轴组
    H = "机型,固件,总轴,PTO轴,IRT轴,虚拟轴,编码器轴,HSC6,HSC7,轴组数,每组轴数,轴组含IRT,凸轮表数,单表关键点,凸轮合计关键点,IRT周期,轴组轴类型,轴组辅助轴"

    def load2(tmp: Path, *rows: str) -> list[dict]:
        p = tmp / "t2.csv"
        p.write_text(H + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
        data, err = g2.load_rows(p)
        assert not err, err
        return data

    # R8a：按固件求值
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,4,0,0,否,否,1,3,是,,,,4ms,PTO/PTO/IRT,否"), {})
    ok("**V3.2 + IRT 进轴组 → R8a**", "R8a" in codes(f))
    ok("R8a 说「V3.3 起才有」", "V3.3" in text_of(f, "R8a"))
    f, _ = g2.check(load2(tmp, "A,V3.3,,0,0,4,0,否,否,1,3,是,,,,4ms,IRT/IRT/VIRT,否"), {})
    ok("**V3.3 + IRT 进轴组 → 不报 R8a**（V3.3 合法）", "R8a" not in codes(f))
    ok("V3.3 纯 IRT 轴组不报 R8b/R8c", "R8b" not in codes(f) and "R8c" not in codes(f))
    f, blind = g2.check(load2(tmp, "A,,,0,4,0,0,否,否,1,3,是,,,,4ms,,"), {})
    ok("**没给固件 + IRT 进轴组 → 盲区，不报 R8a**",
       "R8a" not in codes(f) and any("R8a" in b for b in blind), blind)

    # R8b：混装，任何固件都红
    f, _ = g2.check(load2(tmp, "A,V3.3,,0,2,2,0,否,否,1,3,是,,,,4ms,PTO/PTO/IRT,否"), {})
    ok("**V3.3 + PTO/IRT 同组 → R8b**", "R8b" in codes(f))
    ok("R8b 引「不能同时配置到同一个轴组」",
       "不能同时配置到同一个轴组" in text_of(f, "R8b"))
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,2,2,0,否,否,1,3,是,,,,4ms,PTO/PTO/IRT,否"), {})
    ok("**V3.2 + 同组混装 → R8a 与 R8b 都报**（两个判据都要红）",
       "R8a" in codes(f) and "R8b" in codes(f))
    f, _ = g2.check(load2(tmp, "A,V3.3,,0,2,2,0,否,否,2,3+3,是,,,,4ms,PTO/PTO/PTO+IRT/IRT/VIRT,否"), {})
    ok("**分成两个轴组就不算混装**（R8b 不报）", "R8b" not in codes(f))

    # R8c：PTO 组带辅助轴
    f, _ = g2.check(load2(tmp, "A,V3.3,,0,3,0,0,否,否,1,3,否,,,,4ms,PTO/PTO/PTO,是"), {})
    ok("**PTO 轴组带辅助轴 → R8c**", "R8c" in codes(f))
    ok("R8c 引「PTO 轴组：不支持辅助轴」", "不支持辅助轴" in text_of(f, "R8c"))
    f, _ = g2.check(load2(tmp, "A,V3.3,,0,0,3,0,否,否,1,3,否,,,,4ms,IRT/IRT/VIRT,是"), {})
    ok("**IRT/虚轴轴组带辅助轴合法**（R8c 不报）", "R8c" not in codes(f))

    # R8d：轴组数 > 2
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,0,0,0,否,否,3,3+3+3,否,,,,4ms,,"), {})
    ok("**轴组 3 个 → R8d**", "R8d" in codes(f))
    ok("R8d 说「最多 2 个轴组」", "最多 2 个轴组" in text_of(f, "R8d"))
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,0,0,0,否,否,2,3+3,否,,,,4ms,,"), {})
    ok("**两组各 3 轴合法**", "R8d" not in codes(f) and "R8e" not in codes(f))

    # R8e：单组 > 3 轴
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,0,0,0,否,否,1,4,否,,,,4ms,,"), {})
    ok("**单组 4 轴 → R8e**", "R8e" in codes(f))
    ok("R8e 说「单组上限 3」", "单组上限 3" in text_of(f, "R8e"))
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,0,0,0,否,否,1,4,否,,,,4ms,PTO/PTO/PTO/PTO,否"), {})
    ok("**R8e 不因「每组轴数」和「轴组轴类型」重复报两次**",
       len(of(f, "R8e")) == 1, len(of(f, "R8e")))

    # R8f：列间不一致
    f, _ = g2.check(load2(tmp, "A,V3.2,,0,0,0,0,否,否,1,3+3,否,,,,4ms,,"), {})
    ok("**轴组数与每组轴数不一致 → R8f WARN**",
       [x["severity"] for x in of(f, "R8f")] == ["WARN"])

    # 旧列仍可用：轴组含IRT=是 且没有 PTO 轴 → 不因缺列降级
    f, blind = g2.check(load(tmp, "A,V3.3,,0,0,4,0,否,否,1,3,是,,,,4ms"), {})
    ok("**没有 PTO 轴时不因缺「轴组轴类型」记盲区**（R8b/R8c 不可能成立）",
       not any("R8b" in b for b in blind), blind)

    # ---------------------------------------------------------------- 十一、R9 凸轮
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,9,100,900,4ms"), {})
    ok("**凸轮 9 表 → R9**", "R9" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,1,362,362,4ms"), {})
    ok("**单表关键点 362 → R9**", "R9" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,4,300,1445,4ms"), {})
    ok("**合计关键点 1445 → R9**", "R9" in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,1,65535,65535,4ms"), {})
    ok("**填 65535 当关键点 → R9**", "R9" in codes(f))
    ok("**R9 指出 65535 是「最大点数」不是关键点**",
       "最大点数" in text_of(f, "R9"))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,4,361,1444,4ms"), {})
    ok("**4 张满表 361、合计 1444 合法**", "R9" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,0,0,0,否,否,,,,8,361,1444,4ms"), {})
    ok("**8 张表各 361 但合计写 1444 不报 R9**（第一版在这里报「有表没填满」的假警报）",
       "R9" not in codes(f))

    # ---------------------------------------------------------------- 十二、R10 周期建议
    f, _ = g2.check(load(tmp, "A,V3.2,,0,8,0,0,否,否,,,,,,,1ms"), {})
    ok("**1 ms 配 8 根 IRT → R10 WARN**",
       [x["severity"] for x in of(f, "R10")] == ["WARN"])
    ok("R10 说「建议不超过 2 根」", "不超过 2 根" in text_of(f, "R10"))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,2,0,0,否,否,,,,,,,1ms"), {})
    ok("**1 ms 配 2 根合法**", "R10" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,8,0,0,否,否,,,,,,,4ms"), {})
    ok("**4 ms 配 8 根合法**", "R10" not in codes(f))
    f, _ = g2.check(load(tmp, "A,V3.2,,0,2,0,0,否,否,,,,,,,0.5ms"), {})
    ok("**0.5 ms 不在建议表里 → R10 WARN**", "R10" in codes(f))
    ok("**R10 是 WARN 不是 ERROR**（官方写「建议」）",
       all(x["severity"] == "WARN" for x in of(f, "R10")))

    # ---------------------------------------------------------------- 十三、盲区
    f, blind = g2.check(load(tmp, "A,,,0,4,0,0,否,否,,,,,,,4ms"), {})
    ok("**填了 IRT 轴但没给固件 → 盲区**",
       any("固件" in b for b in blind), blind)
    f, blind = g2.check(load(tmp, "A,,,0,0,0,0,否,否,,,,,,,4ms"), {})
    ok("**固件全空 → 盲区**", any("固件" in b for b in blind), blind)
    ok("**轴组全空 → 盲区（R8 无从核对）**",
       any("R8" in b for b in blind), blind)
    ok("**凸轮全空 → 盲区（R9 无从核对）**",
       any("R9" in b for b in blind), blind)

    # ---------------------------------------------------------------- 十四、demo 与退出码
    demo_path = tmp / "demo.csv"
    demo_path.write_text(g2.DEMO.rstrip() + "\n", encoding="utf-8-sig")
    demo_rows, err = g2.load_rows(demo_path)
    ok("**demo 表能读进来**", err is None, err)
    f, _ = g2.check(demo_rows, {})
    got = codes(f)
    ok("**demo 覆盖 R0~R10 与 R8a~R8f 全部十六条**",
       ({f"R{i}" for i in range(8)} | {"R9", "R10"}
        | {"R8a", "R8b", "R8c", "R8d", "R8e", "R8f"}) <= got, sorted(got))

    p = tmp / "clean.csv"
    p.write_text(HEADER + "\nSR40,V3.2,16,5,3,8,2,否,否,2,3+3,否,4,300,1200,4ms\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    ok("**干净表退 0**（不因 BOUNDARY 退 2，第十八次钉这条）", rc == 0, rc)
    ok("干净表输出里有「没有发现问题」", "没有发现问题" in out)
    ok("干净表输出里有「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)

    p2 = tmp / "blind.csv"
    p2.write_text(HEADER + "\nSR40,V3.2,16,5,3,8,2,否,否,,,,,,,\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    ok("**有盲区退 2**（不是通过）", rc == 2, rc)
    ok("退 2 时输出写明「没查到（盲区）」", "没查到（盲区）" in out)

    p3 = tmp / "bad.csv"
    p3.write_text(HEADER + "\nA,V3.2,,5,8,0,0,否,否,,,,,,,4ms\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p3)])
    ok("**有问题退 1**", rc == 1, rc)

    p4 = tmp / "head.csv"
    p4.write_text("名字,值\nA,1\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p4)])
    ok("**表头缺列退 3**", rc == 3, rc)
    ok("退 3 说清要「固件」或「机型」", "固件" in out)

    rc, out = run(["calc", "--irt", "4", "--irt-axes", "8", "--virt", "8"])
    ok("calc 4ms + 8 IRT 退 0", rc == 0, rc)
    ok("calc 打出「不超过 8 根」", "不超过 8 根" in out)
    rc, out = run(["calc", "--pto", "5", "--irt-axes", "8"])
    ok("**calc 5 PTO + 8 IRT → 退 1（物理超限）**", rc == 1, rc)
    ok("calc 打出「物理可动轴」", "物理可动轴" in out)
    rc, out = run(["calc", "--pto", "5"])
    ok("**calc 打出 PTO 35% 并标 inferred**",
       rc == 0 and "35%" in out and "inferred" in out)
    rc, out = run(["calc", "--enc", "2", "--hsc6"])
    ok("**calc 编码器轴 2 + HSC6 → 退 1**", rc == 1, rc)
    ok("calc 打出「上限 1」", "上限 1" in out)
    rc, _ = run(["calc"])
    ok("**calc 不给参数退 3**", rc == 3, rc)

    rc, out = run(["map"])
    ok("map 退出 0", rc == 0)
    for kw in ("16", "8", "361", "1444", "65535", "HSC6", "75%", "4 ms", "35%"):
        ok(f"map 里出现「{kw}」", kw in out)

    rc, out = run(["demo"])
    ok("demo 退出 0 且是 CSV", rc == 0 and out.startswith("机型,"))

    # ---------------------------------------------------------------- 十五、源码与文档
    ok("**CHECK_CODES 是 16 条（R8 拆成六条）**",
       g2.CHECK_CODES == ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7",
                          "R8a", "R8b", "R8c", "R8d", "R8e", "R8f", "R9", "R10"])
    ok("**带字母后缀的码能排序**", g2.code_key("R8a") == (8, "a"))
    ok("**代码里不再有把 V3.2 口径写死的常量**",
       not hasattr(g2, "IRT_IN_GROUP_OK"))
    ok("源码里 BOUNDARY 是常量",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(g2.BOUNDARY) >= 5, len(g2.BOUNDARY))
    ok("**BOUNDARY 注明「不是可相加的配额」**",
       any("可相加" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 注明百分比不能跨表相加**",
       any("跨表相加" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 注明 50% 的前提与扫描周期最多延长一倍**",
       any("延长一倍" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 注明 PTO 单根占比是推算**",
       any("inferred" in x and "PTO" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 注明资源表离线读不到**",
       any("离线读不到" in x for x in g2.BOUNDARY))
    ok("**源码交代了 hsc_check.py 那句「不做资源预算」**",
       "不做资源预算" in SRC)

    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页把推断标成 inferred", "inferred" in DOC)
    ok("**参考页写明六个上限**",
       all(str(x) in DOC for x in (16, 8, 5, 2)))
    ok("**参考页写明极端例 3+5+8=16**", "3 + 5 + 8" in DOC or "3 根 IRT" in DOC)
    ok("**参考页写明 1444 ÷ 361 = 4**", "1444 ÷ 361" in DOC or "4 张满表" in DOC)
    ok("**参考页写明不要用「合计 < 表数 × 单表」推没填满**",
       "不要用" in DOC and "没填满" in DOC)
    ok("参考页写明扫描周期最多延长一倍", "延长一倍" in DOC)
    ok("参考页写了 V3.0/V3.1 的 IRT 是 0", "V3.0/V3.1 是 0" in DOC or "是 0" in DOC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=g2.code_key))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
