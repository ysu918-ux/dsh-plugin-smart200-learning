#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_arc_geom_check.py —— 圆弧插补几何核对的回归（纯离线）。

钉十二类事：

1. **两堵墙**：固件要 V3.3 起；IRT 与虚轴轴组能跑、PTO 轴组不能跑。
2. **三种定义方式**：经过点 / 圆心 / 半径，各自的无解条件不一样。
3. **圆心法**：|d1−d2| 要落在 T=R/200 以内；圆心落在垂直平分线上时天然成立。
4. **半径法**：半径不小于半弦长；必须给 PathChoice（4 条路径）。
5. **经过点法**：三点共线则无解。
6. **绝对 vs 相对的前置条件**：只有绝对定位要求 Homed=1。
7. **加速度填 0 会被调成最大加速度**（CI7，WARN）。
8. **一行只报第一处堵点**：CI0 → CI1 → 几何 → CI6 → CI7。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **缺固件 / 缺轴组 / 缺回零 / 整圆退 2**（不是通过）。
11. **map 里给全三种定义方式、T=R/200、三种超限处理、不支持重启**。
12. **不碰别的工具的活**：过渡归 g2_group_blend、轴类型归 g2_motion_combo。

跑法：python tests/test_g2_arc_geom_check.py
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
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_arc_geom_check as ag  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-arc-geom.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_arc_geom_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="arcchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "指令", "定义方式", "起点", "终点", "圆心", "半径",
        "经过点", "PathChoice", "轴组类型", "固件", "已回零", "加速度"]
ORDER = ["seg", "cmd", "mode", "start", "end", "center", "radius",
         "via", "path_choice", "group", "fw", "homed", "acc"]


def _q(v: str) -> str:
    return f'"{v}"' if "," in v else v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(_q(m[k]) for k in ORDER)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ag.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("CI"):
                got.add(tag)
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ag.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", cmd="MC_MoveCircularRelative", mode="圆心",
            start="0,0", end="100,0", center="50,0", radius="", via="",
            path_choice="", group="IRT", fw="V3.3", homed="", acc="100")


def r(**kw):
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)))


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("圆弧要 V3.3 起", ag.ARC_MIN_FW == (3, 3), str(ag.ARC_MIN_FW))
check("两条指令", ag.CMDS == ("MC_MoveCircularAbsolute",
                          "MC_MoveCircularRelative"), str(ag.CMDS))
check("轴组三档", ag.GROUPS == ("IRT", "虚拟", "PTO"), str(ag.GROUPS))
check("支持 IRT 与虚轴", ag.GROUP_OK == ("IRT", "虚拟"), str(ag.GROUP_OK))
check("PTO 不在支持里", "PTO" not in ag.GROUP_OK)
check("三种定义方式", ag.MODES == ("经过点", "圆心", "半径"), str(ag.MODES))
check("PathChoice 有 4 条路径", ag.PATH_CHOICES == 4, str(ag.PATH_CHOICES))
check("容差是 R/200", ag.TOL_DIVISOR == 200, str(ag.TOL_DIVISOR))
check("加速度下限 1e-5", ag.ACC_MIN == 1e-5, str(ag.ACC_MIN))
check("jerk 下限 1e-4", ag.JERK_MIN == 1e-4, str(ag.JERK_MIN))
check("CI 码一共 8 条", len(ag.CHECK_CODES) == 8, str(ag.CHECK_CODES))
check("CI6 是 ERROR", ag.SEVERITY["CI6"] == "ERROR")
check("CI7 是 WARN", ag.SEVERITY["CI7"] == "WARN")
check("只有一条 WARN",
      sum(1 for c in ag.CHECK_CODES if ag.SEVERITY[c] == "WARN") == 1)
check("BOUNDARY 至少 9 条", len(ag.BOUNDARY) >= 9, str(len(ag.BOUNDARY)))
check("共线阈值 1e-6", ag.COLLINEAR_SIN == 1e-6, str(ag.COLLINEAR_SIN))

# ================================================================ 2. 定义方式
print("\n== 2. 定义方式认得出 ==")
for m in ag.MODES:
    got, err = ag.parse_mode(m)
    check(f"{m} 认得出", got == m and err is None, str(err))
check("通过圆心也认", ag.parse_mode("通过圆心")[0] == ag.MODE_CENTER)
check("三点也认", ag.parse_mode("三点")[0] == ag.MODE_VIA)
check("VIA 也认", ag.parse_mode("VIA")[0] == ag.MODE_VIA)
check("RADIUS 也认", ag.parse_mode("RADIUS")[0] == ag.MODE_RADIUS)
check("空值报错", ag.parse_mode("")[1] is not None)
check("乱写报错", ag.parse_mode("四点")[1] is not None)
check("报错文案列出三种", "经过点" in ag.parse_mode("XX")[1])

# ================================================================ 3. 轴组类型
print("\n== 3. 轴组类型认得出 ==")
check("IRT 认", ag.parse_group("IRT")[0] == ag.GROUP_IRT)
check("虚轴认", ag.parse_group("虚轴")[0] == ag.GROUP_VIRT)
check("虚拟轴组认", ag.parse_group("虚拟轴组")[0] == ag.GROUP_VIRT)
check("PTO 认", ag.parse_group("PTO")[0] == ag.GROUP_PTO)
check("脉冲轴组认", ag.parse_group("脉冲轴组")[0] == ag.GROUP_PTO)
check("等时也认", ag.parse_group("等时")[0] == ag.GROUP_IRT)
check("空值返回 None 不报错", ag.parse_group("") == (None, None))
check("乱写报错", ag.parse_group("S120")[1] is not None)

# ================================================================ 4. 坐标
print("\n== 4. 坐标与数值 ==")
check("两维坐标", ag.parse_point("0,0")[0] == (0.0, 0.0))
check("三维坐标", ag.parse_point("0,0,5")[0] == (0.0, 0.0, 5.0))
check("负数", ag.parse_point("-10.5,2")[0] == (-10.5, 2.0))
check("全角逗号也认", ag.parse_point("0，100")[0] == (0.0, 100.0))
check("空格分隔也认", ag.parse_point("0 100")[0] == (0.0, 100.0))
check("一个数报错", ag.parse_point("100")[1] is not None)
check("四个数报错", ag.parse_point("1,2,3,4")[1] is not None)
check("非数字报错", ag.parse_point("0,零")[1] is not None)
check("空值报错", ag.parse_point("")[1] is not None)
check("可选坐标留空不报错", ag.parse_point_opt("") == (None, None))
check("可选坐标填了就校验", ag.parse_point_opt("x,y")[1] is not None)
check("数字认", ag.parse_num("60")[0] == 60.0)
check("科学计数认", ag.parse_num("1e-6")[0] == 1e-6)
check("数字空值 None", ag.parse_num("") == (None, None))
check("数字乱写报错", ag.parse_num("六十")[1] is not None)
check("整数认", ag.parse_int("3")[0] == 3)
check("整数空值 None", ag.parse_int("") == (None, None))
check("整数乱写报错", ag.parse_int("1.5")[1] is not None)
check("V3.3 解析", ag.parse_fw("V3.3") == (3, 3))
check("V3.2 不够", (ag.parse_fw("V3.2") or (0, 0)) < ag.ARC_MIN_FW)
check("绝对指令认", ag.parse_cmd("MC_MoveCircularAbsolute")[0] == ag.CMD_ABS)
check("相对指令认", ag.parse_cmd("圆弧相对")[0] == ag.CMD_REL)
check("指令乱写报错", ag.parse_cmd("MC_MoveLinear")[1] is not None)
check("指令空值 None", ag.parse_cmd("") == (None, None))
check("是认", ag.parse_bool("是") is True)
check("否认", ag.parse_bool("否") is False)
check("空值 None", ag.parse_bool("") is None)

# ================================================================ 5. 几何函数
print("\n== 5. 几何函数 ==")
check("距离 3-4-5", ag.dist((0, 0), (3, 4)) == 5.0)
check("距离含三维", abs(ag.dist((0, 0, 0), (1, 1, 1)) - math.sqrt(3)) < 1e-12)
check("共线 sin 为 0", ag.cross_sin((0, 0), (50, 0), (100, 0)) == 0.0)
check("垂直 sin 为 1",
      abs(ag.cross_sin((0, 0), (0, 1), (1, 0)) - 1.0) < 1e-12)
check("45 度 sin", abs(ag.cross_sin((0, 0), (50, 50), (100, 0))
                       - math.sqrt(0.5)) < 1e-12)
check("重合点 sin 为 0", ag.cross_sin((0, 0), (0, 0), (1, 1)) == 0.0)
check("外接圆半径 50", abs(ag.circum_radius((0, 0), (50, 50), (100, 0))
                          - 50.0) < 1e-9)
check("共线外接圆无解", ag.circum_radius((0, 0), (50, 0), (100, 0)) is None)

g = ag.center_geometry((0, 0), (100, 0), (50, 0))
check("d1 = 50", abs(g["d1"] - 50) < 1e-12, str(g["d1"]))
check("d2 = 50", abs(g["d2"] - 50) < 1e-12, str(g["d2"]))
check("T = 0.25", abs(g["tol"] - 0.25) < 1e-12, str(g["tol"]))
check("圆心法成立", g["ok"] is True)
check("弦长 100", abs(g["chord"] - 100) < 1e-12)
check("R 取 d1", g["R"] == g["d1"])

g = ag.center_geometry((0, 0), (100, 0), (30, 0))
check("偏心圆心 d1 = 30", abs(g["d1"] - 30) < 1e-12)
check("偏心圆心 d2 = 70", abs(g["d2"] - 70) < 1e-12)
check("偏心圆心差 40", abs(g["diff"] - 40) < 1e-12)
check("偏心圆心不成立", g["ok"] is False)

g = ag.center_geometry((0, 0), (100, 0), (50, 10))
check("垂直平分线上的圆心 d1 == d2", abs(g["d1"] - g["d2"]) < 1e-12)
check("垂直平分线上的圆心成立", g["ok"] is True)

g = ag.center_geometry((0, 0), (100, 0), (0, 0))
check("圆心与起点重合判退化", g["degenerate"] is True)
check("退化时不成立", g["ok"] is False)

g = ag.radius_geometry((0, 0), (100, 0), 60)
check("半径够", g["ok"] is True)
check("半弦长 50", abs(g["need"] - 50) < 1e-12)
check("半径法给 4 条路径", g["paths"] == 4)
check("半径 40 不够", ag.radius_geometry((0, 0), (100, 0), 40)["ok"] is False)
check("半径正好等于半弦长算够",
      ag.radius_geometry((0, 0), (100, 0), 50)["ok"] is True)

g = ag.via_geometry((0, 0), (50, 50), (100, 0))
check("三点定圆成立", g["ok"] is True)
check("经过点法半径 50", abs(g["R"] - 50) < 1e-9)
check("三点共线不成立",
      ag.via_geometry((0, 0), (50, 0), (100, 0))["ok"] is False)
check("共线时半径 None",
      ag.via_geometry((0, 0), (50, 0), (100, 0))["R"] is None)

# ================================================================ 6. CI0
print("\n== 6. CI0 行认不出或填错 ==")
code, out = r(start="0,零")
check("坐标不是数字报 CI0", "CI0" in codes(out) and code == 1, out[-200:])
code, out = r(mode="四点")
check("定义方式认不出报 CI0", "CI0" in codes(out))
code, out = r(group="S120")
check("轴组类型认不出报 CI0", "CI0" in codes(out))
code, out = r(cmd="MC_MoveLinear")
check("指令认不出报 CI0", "CI0" in codes(out))
code, out = r(center="")
check("圆心法缺圆心报 CI0", "CI0" in codes(out))
code, out = r(mode="半径", radius="")
check("半径法缺半径报 CI0", "CI0" in codes(out))
code, out = r(mode="经过点", via="")
check("经过点法缺经过点报 CI0", "CI0" in codes(out))
code, out = r(end="100,0,0")
check("维数不一致报 CI0", "CI0" in codes(out))
check("维数文案说清两维三维", "两维" in out, out[-300:])
code, out = r(mode="半径", radius="60", path_choice="7")
check("PathChoice 越界报 CI0", "CI0" in codes(out))
check("越界文案给范围", "0~3" in out, out[-300:])
code, out = r(mode="半径", radius="60", path_choice="3")
check("PathChoice 3 不报 CI0", "CI0" not in codes(out), out[-200:])

# ================================================================ 7. CI1
print("\n== 7. CI1 版本墙与轴组墙 ==")
code, out = r(fw="V3.2")
check("V3.2 报 CI1", "CI1" in codes(out), out[-300:])
check("V3.2 退 1", code == 1)
check("版本文案引官方原话", "V3.3 版本新增了轴组运动指令" in out, out[-600:])
code, out = r(fw="V3.3")
check("V3.3 不报 CI1", "CI1" not in codes(out))
code, out = r(group="PTO")
check("PTO 报 CI1", "CI1" in codes(out))
check("PTO 文案引官方原话", "不支持PTO轴组" in out, out[-600:])
code, out = r(group="虚拟")
check("虚轴不报 CI1", "CI1" not in codes(out))
code, out = r(group="IRT")
check("IRT 不报 CI1", "IRT" not in codes(out))
code, out = r(fw="V3.2", group="PTO")
check("版本与轴组都不行时一条里说两件事",
      out.count("[CI1]") == 1 and "PTO" in out and "V3.3" in out, out[-600:])
check("CI1 说「这一条跑不起来」", "跑不起来" in out, out[-600:])

# ================================================================ 8. CI2
print("\n== 8. CI2 圆心法 ==")
code, out = r(center="30,0")
check("d1≠d2 报 CI2", "CI2" in codes(out), out[-300:])
check("CI2 退 1", code == 1)
check("CI2 给出 d1 d2 与差", "d1=30" in out and "d2=70" in out and "差 40" in out,
      out[-500:])
check("CI2 引 T=R/200", "T=R/200" in out, out[-500:])
code, out = r(center="50,0")
check("等距圆心不报 CI2", "CI2" not in codes(out))
code, out = r(center="50,10")
check("垂直平分线上的圆心不报 CI2", "CI2" not in codes(out), out[-300:])
code, out = r(center="0,0")
check("圆心与起点重合报 CI2", "CI2" in codes(out))
check("退化文案说半径 0", "半径是 0" in out, out[-400:])

# ================================================================ 9. CI3
print("\n== 9. CI3 半径不够 ==")
code, out = r(mode="半径", radius="40", path_choice="0")
check("半径 40 报 CI3", "CI3" in codes(out), out[-300:])
check("CI3 给出半弦长", "半弦长是 50" in out, out[-400:])
check("CI3 退 1", code == 1)
code, out = r(mode="半径", radius="60", path_choice="0")
check("半径 60 不报 CI3", "CI3" not in codes(out))
code, out = r(mode="半径", radius="50", path_choice="0")
check("半径正好等于半弦长不报 CI3", "CI3" not in codes(out))

# ================================================================ 10. CI4
print("\n== 10. CI4 三点共线 ==")
code, out = r(mode="经过点", via="50,0")
check("共线报 CI4", "CI4" in codes(out), out[-300:])
check("CI4 退 1", code == 1)
check("CI4 文案说半径趋向无穷", "无穷" in out, out[-400:])
code, out = r(mode="经过点", via="50,50")
check("不共线不报 CI4", "CI4" not in codes(out))
code, out = r(mode="经过点", via="50,0.001")
check("几乎共线（sin 2e-5）不报 CI4", "CI4" not in codes(out), out[-300:])
code, out = r(mode="经过点", via="50,0.00001")
check("更接近共线（sin 2e-7）报 CI4", "CI4" in codes(out), out[-300:])

# ================================================================ 11. CI5
print("\n== 11. CI5 半径法缺 PathChoice ==")
code, out = r(mode="半径", radius="60", path_choice="")
check("缺 PathChoice 报 CI5", "CI5" in codes(out), out[-300:])
check("CI5 退 1", code == 1)
check("CI5 引官方原话", "存在 4 条可能的圆弧路径" in out, out[-500:])
code, out = r(mode="半径", radius="60", path_choice="0")
check("给了 PathChoice 不报 CI5", "CI5" not in codes(out))
code, out = r(mode="圆心", center="50,0", path_choice="")
check("圆心法不需要 PathChoice", "CI5" not in codes(out))
code, out = r(mode="经过点", via="50,50", path_choice="")
check("经过点法不需要 PathChoice", "CI5" not in codes(out))

# ================================================================ 12. CI6
print("\n== 12. CI6 绝对定位要回零 ==")
code, out = r(cmd="MC_MoveCircularAbsolute", homed="否")
check("绝对定位没回零报 CI6", "CI6" in codes(out), out[-300:])
check("CI6 退 1", code == 1)
check("CI6 引 Homed=1", "Homed=1" in out, out[-500:])
code, out = r(cmd="MC_MoveCircularAbsolute", homed="是")
check("绝对定位已回零不报 CI6", "CI6" not in codes(out))
code, out = r(cmd="MC_MoveCircularRelative", homed="否")
check("相对定位不要求回零", "CI6" not in codes(out), out[-300:])
code, out = r(cmd="MC_MoveCircularAbsolute", homed="")
check("绝对定位没写回零不报 CI6 但进盲区", "CI6" not in codes(out) and code == 2,
      str(code))

# ================================================================ 13. CI7
print("\n== 13. CI7 加速度填 0 ==")
code, out = r(acc="0")
check("加速度 0 报 CI7", "CI7" in codes(out), out[-300:])
check("CI7 是 WARN", "WARN" in out)
check("CI7 退 1", code == 1)
check("CI7 引 1×10−5", "1×10−5" in out, out[-500:])
check("CI7 说填 0 不是不动", "不是「不动」" in out, out[-500:])
code, out = r(acc="0.000001")
check("加速度 1e-6 报 CI7", "CI7" in codes(out))
code, out = r(acc="0.0001")
check("加速度 1e-4 不报 CI7", "CI7" not in codes(out))
code, out = r(acc="100")
check("正常加速度不报 CI7", "CI7" not in codes(out))
code, out = r(acc="")
check("加速度留空不报 CI7", "CI7" not in codes(out))

# ================================================================ 14. 判定顺序
print("\n== 14. 一行只报第一处 ==")
code, out = r(fw="V3.2", center="30,0", acc="0")
got = codes(out)
check("V3.2 + 偏心 + 加速度 0 只报 CI1", got == {"CI1"}, str(got))
code, out = r(center="30,0", acc="0")
got = codes(out)
check("偏心 + 加速度 0 只报 CI2", got == {"CI2"}, str(got))
code, out = r(mode="半径", radius="40", path_choice="")
got = codes(out)
check("半径不够 + 缺 PathChoice 只报 CI3", got == {"CI3"}, str(got))
code, out = r(cmd="MC_MoveCircularAbsolute", homed="否", acc="0")
got = codes(out)
check("没回零 + 加速度 0 只报 CI6", got == {"CI6"}, str(got))
code, out = r(start="0,零", fw="V3.2")
got = codes(out)
check("填错时不报 CI1", got == {"CI0"}, str(got))
code, out = run(table(
    row(**{**BASE, "seg": "1", "center": "30,0"}),
    row(**{**BASE, "seg": "2", "center": "40,0"}),
    row(**{**BASE, "seg": "3", "center": "0,0"})))
check("三行各报一次 CI2", out.count("[CI2]") == 3, str(out.count("[CI2]")))

# ================================================================ 15. 盲区与退出码
print("\n== 15. 盲区与退出码 ==")
code, out = run(table(row(**{**BASE, "center": "50,0"})))
check("干净表退 0", code == 0, str(code))
check("干净表说没查出问题", "没查出问题" in out, out[-200:])
check("干净表不因 BOUNDARY 退 2", "条（不是通过）" not in out, out[-400:])
code, out = r(fw="")
check("缺固件退 2", code == 2, str(code))
check("缺固件进盲区", "盲区 1 条" in out, out[-600:])
code, out = r(group="")
check("缺轴组退 2", code == 2, str(code))
code, out = r(start="0,0", end="0,0")
check("起点终点重合退 2", code == 2, str(code))
check("整圆进盲区并说明官方没写", "整圆" in out and "没写" in out, out[-700:])
code, out = r(center="30,0")
check("有错退 1 不退 2", code == 1)
code, out = call("check", str(TMP / "nope.csv"))
check("文件不存在退 3", code == 3, str(code))
code, out = call("check", str(TMP))
check("传目录退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text("", encoding="utf-8")
code, out = call("check", str(p))
check("空文件退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text("段号,指令\n1,A\n", encoding="utf-8")
code, out = call("check", str(p))
check("缺三列退 3", code == 3, str(code))
_n[0] += 1
p = TMP / f"e{_n[0]}.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
code, out = call("check", str(p))
check("只有表头退 3", code == 3, str(code))

# ================================================================ 16. 别名与编码
print("\n== 16. 列别名与编码 ==")
code, out = run("段,方式,起始点,目标位置,圆心,固件,轴组\n"
                "1,圆心,\"0,0\",\"100,0\",\"30,0\",V3.3,IRT\n")
check("别名表头也认", "CI2" in codes(out), out[-300:])
code, out = run("SEG,MODE,START,END,CENTER,FW,GROUP\n"
                "1,圆心,\"0,0\",\"100,0\",\"30,0\",V3.3,IRT\n")
check("英文表头也认", "CI2" in codes(out), out[-300:])
code, out = run(table(row(**{**BASE, "center": "30,0"})), enc="gbk")
check("GBK 表能读", "CI2" in codes(out), out[-300:])
code, out = run("\n\n" + table(row(**BASE)))
check("前导空行跳过", code == 0, str(code))

# ================================================================ 17. JSON
print("\n== 17. JSON 输出 ==")
code, out = run(table(row(**{**BASE, "center": "30,0"})), "--json")
data = json.loads(out)
check("JSON 有 rows", data["rows"] == 1)
check("JSON 有 findings", len(data["findings"]) == 1)
check("JSON 带 code", data["findings"][0]["code"] == "CI2")
check("JSON 带 severity", data["findings"][0]["severity"] == "ERROR")
check("JSON 带 where", "第1段" in data["findings"][0]["where"])
check("JSON 带 boundary", len(data["boundary"]) == len(ag.BOUNDARY))

# ================================================================ 18. calc
print("\n== 18. calc 子命令 ==")
code, out = call("calc", "--mode", "圆心", "--start", "0,0", "--end", "100,0",
                 "--center", "50,0")
check("圆心法成立退 0", code == 0, str(code))
check("calc 给出 d1", "d1 起点到圆心   50" in out, out[:400])
check("calc 给出 T", "T=R/200" in out, out[:500])
check("calc 结论成立", "圆心法成立" in out, out[:700])
code, out = call("calc", "--mode", "圆心", "--start", "0,0", "--end", "100,0",
                 "--center", "30,0")
check("圆心法不成立退 1", code == 1, str(code))
check("calc 说终点不在圆上", "终点不在这个圆上" in out, out[:700])
code, out = call("calc", "--mode", "半径", "--start", "0,0", "--end", "100,0",
                 "--radius", "60", "--path-choice", "2")
check("半径法成立退 0", code == 0, str(code))
check("calc 给出半弦长", "半弦长" in out, out[:500])
check("calc 说 4 条路径", "4 条可能的路径" in out, out[:700])
code, out = call("calc", "--mode", "半径", "--start", "0,0", "--end", "100,0",
                 "--radius", "40")
check("半径不够退 1", code == 1, str(code))
code, out = call("calc", "--mode", "半径", "--start", "0,0", "--end", "100,0",
                 "--radius", "60")
check("半径法没给 PathChoice 退 1", code == 1, str(code))
check("calc 提示系统自己挑", "系统自己挑" in out, out[:800])
code, out = call("calc", "--mode", "半径", "--start", "0,0", "--end", "100,0",
                 "--radius", "60", "--path-choice", "9")
check("PathChoice 越界退 3", code == 3, str(code))
code, out = call("calc", "--mode", "经过点", "--start", "0,0",
                 "--via", "50,50", "--end", "100,0")
check("经过点法成立退 0", code == 0, str(code))
check("calc 给出外接圆半径", "外接圆半径      50" in out, out[:600])
code, out = call("calc", "--mode", "经过点", "--start", "0,0",
                 "--via", "50,0", "--end", "100,0")
check("三点共线退 1", code == 1, str(code))
check("calc 说没有唯一的圆", "没有唯一的圆" in out, out[:700])
code, out = call("calc", "--mode", "四点", "--start", "0,0", "--end", "1,1")
check("定义方式错退 3", code == 3, str(code))
code, out = call("calc", "--mode", "圆心", "--start", "0,0", "--end", "1,1")
check("圆心法缺 --center 退 3", code == 3, str(code))
code, out = call("calc", "--mode", "圆心", "--start", "0,0", "--end", "100,0,0",
                 "--center", "50,0")
check("维数不一致退 3", code == 3, str(code))
code, out = call("calc", "--mode", "圆心", "--start", "0,0", "--end", "100,0",
                 "--center", "0,0")
check("圆心与起点重合退 1", code == 1, str(code))
code, out = call("calc", "--mode", "圆心", "--start", "0,0,0", "--end",
                 "100,0,0", "--center", "50,0,10")
check("3D 也能算退 0", code == 0, str(code))

# ================================================================ 19. demo
print("\n== 19. demo 样本 ==")
code, out = call("demo")
check("demo 退 0", code == 0)
lines = [x for x in out.strip().splitlines() if x.strip()]
check("demo 有表头", lines[0].startswith("段号,指令,定义方式,起点"), lines[0])
check("demo 有 12 行数据", len(lines) - 1 == 12, str(len(lines) - 1))
_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(out, encoding="utf-8")
code, dout = call("check", str(p))
got = codes(dout)
check("demo 退 1（有问题）", code == 1, str(code))
for c in ag.CHECK_CODES:
    check(f"demo 覆盖 {c}", c in got, str(sorted(got)))
check("demo 里前 3 段是干净的",
      dout.count("[CI0]") == 1 and dout.count("[CI1]") == 2,
      f"CI0={dout.count('[CI0]')} CI1={dout.count('[CI1]')}")

# ================================================================ 20. map
print("\n== 20. map 总账 ==")
code, out = call("map")
check("map 退 0", code == 0)
check("map 没有 markdown 粗体", "**" not in out, "有 **")
check("map 列出两条指令", all(c in out for c in ag.CMDS))
check("map 给出版本 V3.3", "V3.3" in out)
check("map 说 PTO 不支持", "不支持PTO轴组" in out)
check("map 列出三种定义方式", "通过经过点和目标位置定义" in out
      and "通过圆心和目标位置定义" in out and "通过半径和目标位置定义" in out)
check("map 给出 T=R/200", "T=R/200" in out)
check("map 给出 4 条路径", "4 条可能的圆弧路径" in out)
check("map 说方向在正视图判", "正视图" in out)
check("map 说逆时针为正向", "逆时针为正向" in out)
check("map 给出三种超限处理", "立即报错" in out and "不报错" in out
      and "1×10−5" in out)
check("map 说填 0 会冲得最猛", "冲得最猛" in out)
check("map 说不支持指令重启", "不支持指令重启" in out)
check("map 说绝对要多一条回零", "Homed=1" in out)
check("map 提辅助轴 ARRAY", "ARRAY[0..3]" in out)
check("map 指向 g2_group_blend_check.py", "g2_group_blend_check.py" in out)
check("map 指向 g2_motion_combo_check.py", "g2_motion_combo_check.py" in out)
code, out = run(table(row(**{**BASE, "center": "30,0"})), "--map")
check("--map 先打总账", "圆弧插补几何总账" in out, out[:200])
check("--map 之后还有问题", "CI2" in codes(out))

# ================================================================ 21. 不重叠
print("\n== 21. 不碰别的工具的活 ==")
code, out = call("map")
check("map 不列 BufferMode 取值", "BlendingLow" not in out)
check("map 不列资源上限", "凸轮" not in out)
code, out = r(center="30,0")
check("问题行不出现 BlendingLow", "BlendingLow" not in out)
check("问题行不出现 TransitionMode",
      all("TransitionMode" not in x for x in out.splitlines()
          if x.strip().startswith("[CI")))
check("BOUNDARY 里没有裸「盲区」二字",
      all("盲区" not in b for b in ag.BOUNDARY),
      str([b for b in ag.BOUNDARY if "盲区" in b]))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in ag.BOUNDARY))
check("渲染的边界段带「不算盲区」", "不算盲区" in out, out[-300:])

# ================================================================ 22. 文档一致
print("\n== 22. 文档与代码对得上 ==")
check("文档存在十五个小节", DOC.count("\n## ") == 15, str(DOC.count("\n## ")))
for c in ag.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写明 V3.3", "V3.3" in DOC)
check("文档写明不支持 PTO 轴组", "不支持PTO轴组" in DOC)
check("文档写明 T=R/200", "T=R/200" in DOC)
check("文档写明 4 条路径", "4 条可能的圆弧路径" in DOC)
check("文档写明正视图", "正视图" in DOC)
check("文档写明三种超限", "立即报错" in DOC and "1×10−5" in DOC)
check("文档写明 Homed=1", "Homed=1" in DOC)
check("文档写明不支持重启", "不支持指令重启" in DOC)
check("文档写明与 g2_group_blend 的分工", "g2_group_blend_check.py" in DOC)
check("文档写明与 g2_motion_combo 的分工", "g2_motion_combo_check.py" in DOC)
check("文档写明整圆不判", "整圆" in DOC)
check("文档写明共线阈值是工程判断", "inferred" in DOC)
check("文档写明 PathChoice 不解释每一档", "不替官方解释" in DOC)

# ================================================================ 23. 覆盖率
print("\n== 23. 覆盖率 ==")
for c in ag.CHECK_CODES:
    check(f"{c} 被至少一个用例触发过", c in SEEN, c)
check("文档里的码与 CHECK_CODES 一一对应",
      all(c in DOC for c in ag.CHECK_CODES))
check("源码里没有残留 TODO", "TODO" not in SRC)
check("源码里没有写文件的调用", ".write_text(" not in SRC)

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
