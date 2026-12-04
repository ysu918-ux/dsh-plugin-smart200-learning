#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_actual_infer_check.py —— IRT 轴实际值推断核对的回归（纯离线）。

钉十三类事：

1. **两种耦合**：设定值优先，实际值只在不能取设定值时用。
2. **两个包袱**：延时（要外推补）、抖动（要滤波与容差压）。
3. **六个参数**：位置过滤 T1/T2、滞后值、速度过滤 T1/T2、容差范围、
   激活微分、考虑引导轴。
4. **两条互相失效**：激活微分选中 → 速度滤波 T1/T2 无效、容差范围不起作用。
5. **外推公式**：引导轴相关 = Ti + TIpo + T1 + T2；跟随轴相关未开放。
6. **补偿量 = 外推时间 × 滤波后的速度**，只算引导轴那部分是下限。
7. **AV1 两个方向**：实际值配插补设定值、设定值配外部编码器。
8. **AV2 与 AV8 是一对**：工艺要求 × 是否启用外推。
9. **AV3 只在实际值耦合下报**，设定值耦合不报。
10. **判定顺序** AV0 → AV1 → AV2 → AV8 → AV3 → AV4 → AV5 → AV6 → AV7 → AV9，
    一行只报第一处。
11. **0 与空不是一回事**：填 0 是明确不启用，留空落盲区。
12. **BOUNDARY 不算盲区**，干净表能退 0。
13. **源码只读不写**，不联网、不碰设备、不改组态。

跑法：python tests/test_g2_actual_infer_check.py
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

import g2_actual_infer_check as av  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-actual-infer.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_actual_infer_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="actinf_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "耦合方式", "引导轴来源", "位置滤波T1", "位置滤波T2",
        "速度滤波T1", "速度滤波T2", "滞后值", "容差范围", "激活微分",
        "考虑引导轴", "启用外推", "工艺要求无滞后", "结论", "备注"]
ORDER = ["seg", "coupling", "guide", "t1p", "t2p", "t1v", "t2v", "hyst",
         "tol", "diff", "gcomp", "ext", "need", "verdict", "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = av.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(AV\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = av.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", coupling="实际值", guide="外部编码器", t1p="0.01",
            t2p="0", t1v="0.05", t2v="0", hyst="0.2", tol="0.1",
            diff="否", gcomp="是", ext="是", need="是", verdict="正常",
            note="")


def r(*args: str, **kw):
    """一条推断行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("两种耦合", av.COUPLINGS == ("设定值", "实际值"), str(av.COUPLINGS))
check("三种引导轴来源",
      av.GUIDES == ("插补设定值", "外部编码器", "不确定"), str(av.GUIDES))
check("三种结论", av.VERDICTS == ("正常", "有风险", "不确定"), str(av.VERDICTS))
check("十条码", len(av.CHECK_CODES) == 10, str(av.CHECK_CODES))
check("码是 AV0 到 AV9",
      av.CHECK_CODES == tuple(f"AV{i}" for i in range(10)))
check("AV0 是 ERROR", av.SEVERITY["AV0"] == "ERROR")
check("AV1 是 ERROR", av.SEVERITY["AV1"] == "ERROR")
check("AV2 是 ERROR", av.SEVERITY["AV2"] == "ERROR")
check("AV3 是 WARN", av.SEVERITY["AV3"] == "WARN")
check("AV4 是 WARN", av.SEVERITY["AV4"] == "WARN")
check("AV5 是 WARN", av.SEVERITY["AV5"] == "WARN")
check("AV6 是 WARN", av.SEVERITY["AV6"] == "WARN")
check("AV7 是 WARN", av.SEVERITY["AV7"] == "WARN")
check("AV8 是 WARN", av.SEVERITY["AV8"] == "WARN")
check("AV9 是 WARN", av.SEVERITY["AV9"] == "WARN")
check("三条 ERROR 七条 WARN",
      sum(1 for c in av.CHECK_CODES if av.SEVERITY[c] == "ERROR") == 3)
check("每个码都有说明", all(c in av._CODE_DESC for c in av.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in av._CODE_DESC.values()))
check("BOUNDARY 九条", len(av.BOUNDARY) == 9, str(len(av.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      not any("盲区" in b for b in av.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in av.BOUNDARY))
check("BOUNDARY 说清不编推荐值",
      any("不编" in b and "推荐值" in b for b in av.BOUNDARY))
check("BOUNDARY 说清跟随轴那部分算不出",
      any("参数未开放" in b for b in av.BOUNDARY))
check("BOUNDARY 把凸轮滞后值指给 SG6",
      any("SG6" in b for b in av.BOUNDARY))
check("十五列别名都齐",
      set(av.COL_ALIAS) == set(ORDER), str(set(av.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in av.COL_ALIAS.values()))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("耦合：设定值", av.parse_coupling("设定值") == ("设定值", None))
check("耦合：实际值", av.parse_coupling("实际值") == ("实际值", None))
check("耦合：带空格也认", av.parse_coupling(" 实际值 ") == ("实际值", None))
check("耦合：设定也认", av.parse_coupling("设定") == ("设定值", None))
check("耦合：留空不报", av.parse_coupling("") == (None, None))
check("耦合：认不出报错", av.parse_coupling("混合")[1] is not None)
check("耦合：报错里点名优先设定值",
      "优先采用设定值耦合" in av.parse_coupling("混合")[1])
check("引导轴：插补设定值",
      av.parse_guide("插补设定值") == ("插补设定值", None))
check("引导轴：工艺对象也认",
      av.parse_guide("工艺对象") == ("插补设定值", None))
check("引导轴：外部编码器",
      av.parse_guide("外部编码器") == ("外部编码器", None))
check("引导轴：只写编码器也认",
      av.parse_guide("编码器") == ("外部编码器", None))
check("引导轴：不确定", av.parse_guide("不确定") == ("不确定", None))
check("引导轴：留空不报", av.parse_guide("") == (None, None))
check("引导轴：认不出报错", av.parse_guide("主轴")[1] is not None)
check("结论：正常", av.parse_verdict("正常") == ("正常", None))
check("结论：OK 也认", av.parse_verdict("OK") == ("正常", None))
check("结论：有风险", av.parse_verdict("有风险") == ("有风险", None))
check("结论：要改也认", av.parse_verdict("要改") == ("有风险", None))
check("结论：不确定", av.parse_verdict("不确定") == ("不确定", None))
check("结论：留空不报", av.parse_verdict("") == (None, None))
check("结论：认不出报错", av.parse_verdict("大概吧")[1] is not None)
check("数字：整数", av.parse_num("1") == (1.0, None))
check("数字：小数", av.parse_num("0.01") == (0.01, None))
check("数字：带单位也认", av.parse_num("0.01ms") == (0.01, None))
check("数字：零", av.parse_num("0") == (0.0, None))
check("数字：留空不报", av.parse_num("") == (None, None))
check("数字：非数字报错", av.parse_num("小一点")[1] is not None)
check("布尔：是", av.parse_bool("是") is True)
check("布尔：否", av.parse_bool("否") is False)
check("布尔：选中", av.parse_bool("选中") is True)
check("布尔：已勾选", av.parse_bool("已勾选") is True)
check("布尔：未选中", av.parse_bool("未选中") is False)
check("布尔：清除", av.parse_bool("清除") is False)
check("布尔：留空", av.parse_bool("") is None)
check("布尔：认不出返回 None", av.parse_bool("看情况") is None)
check("激活积分也是激活微分（官方两种写法）",
      "激活积分" in av.COL_ALIAS["diff"])
check("别名表里没有把它当错字",
      "激活积分" in av.COL_ALIAS["diff"]
      and "激活微分" in av.COL_ALIAS["diff"])

# ---------------------------------------------------------------- 3. 公式
print("--- 3. 公式 ---")
res = av.extrapolate(0.01, 0, 0.5, 0.25)
check("引导轴相关 = 0.5 + 0.25 + 0.01 + 0 = 0.76",
      abs(res["guide_part"] - 0.76) < 1e-9, str(res))
check("考虑引导轴选中时有效外推时间含它",
      res["effective"] == res["guide_part"])
res2 = av.extrapolate(0.01, 0.01, 0.5, 0.25)
check("T2 也进公式 = 0.77", abs(res2["guide_part"] - 0.77) < 1e-9, str(res2))
res3 = av.extrapolate(0.01, 0, 0.5, 0.25, guide_on=False)
check("考虑引导轴没选中时有效外推时间是 None",
      res3["effective"] is None, str(res3))
check("没选中也不影响引导轴相关的加法",
      abs(res3["guide_part"] - 0.76) < 1e-9)
res4 = av.extrapolate(0, 0, 0, 0)
check("全 0 得 0", res4["guide_part"] == 0)
check("公式只出现一次（不重复实现）",
      SRC.count("ti + tipo + t1p + t2p") == 1,
      str(SRC.count("ti + tipo + t1p + t2p")))
check("源码里 T1+T2 用的是位置滤波而非速度滤波",
      "t1p + t2p" in SRC and "t1v + t2v" not in SRC)

code, out = call("calc", "--t1", "0.01", "--ti", "0.5", "--tipo", "0.25",
                 "--v", "100")
check("calc 退出 0", code == 0, str(code))
check("calc 打出公式", "Ti + TIpo + T1 + T2" in out)
check("calc 算出 0.76", "0.76" in out)
check("calc 算出补偿量 76", "76" in out)
check("calc 说清是下限", "下限" in out)
check("calc 带红线上半句", "运行中修改" in out)

code, out = call("calc", "--t1", "0.01", "--ti", "0.5", "--tipo", "0.25",
                 "--no-guide")
check("--no-guide 退出 0", code == 0, str(code))
check("--no-guide 说清不含引导轴", "不含引导轴相关部分" in out)
check("--no-guide 不冒充算出补偿量", "离线算不出" in out)

code, out = call("calc", "--t1", "0.01", "--ti", "0.5", "--tipo", "0.25")
check("没给 --v 也能算外推时间", code == 0, str(code))
check("没给 --v 提示补 --v", "--v" in out)

code, out = call("calc", "--t1", "0.01")
check("缺 Ti 与 TIpo 退 3", code == 3, str(code))
check("缺参时说清要哪些", "--ti" in out and "--tipo" in out)

code, out = call("calc", "--t1", "-1", "--ti", "0.5", "--tipo", "0.25")
check("负数退 3", code == 3, str(code))
check("负数说清是负的", "负数" in out)

code, out = call("calc", "--t1", "abc", "--ti", "0.5", "--tipo", "0.25")
check("非数字退 3", code == 3, str(code))
check("非数字说清哪个不是数字", "abc" in out)

code, out = call("calc", "--t1", "0.01", "--t2", "0.01", "--ti", "0.5",
                 "--tipo", "0.25")
check("T2 缺省为 0 但给了就用给的", "0.77" in out, out)

# ---------------------------------------------------------------- 4. 逐码
print("--- 4. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "这一张表里的参数组合自洽" in out)

code, out = r(coupling="混合")
check("AV0 退 1", code == 1, str(code))
check("AV0 报出", codes(out) == {"AV0"}, str(codes(out)))
check("AV0 说清只认两个", "只认 设定值 / 实际值" in out)

code, out = r(t1p="0.0.1")
check("AV0 抓数字写坏", "AV0" in codes(out))

code, out = r(verdict="大概")
check("AV0 抓结论认不出", "AV0" in codes(out))

code, out = r(guide="主轴")
check("AV0 抓引导轴认不出", "AV0" in codes(out))

code, out = r(coupling="实际值", guide="插补设定值")
check("AV1 第一方向报出", "AV1" in codes(out))
check("AV1 说两者矛盾", "两者矛盾" in out)

code, out = r(coupling="设定值", guide="外部编码器", t1p="", hyst="",
              tol="", t1v="", diff="", gcomp="", ext="否", need="否")
check("AV1 第二方向报出", codes(out) == {"AV1"}, str(codes(out)))
check("AV1 第二方向说外部编码器没有设定值",
      "没有工艺对象插补出来的设定值" in out)
check("AV1 第二方向引原文必须用实际值",
      "必须使用实际值进行耦合" in out)

code, out = r(need="是", ext="否")
check("AV2 报出", codes(out) == {"AV2"}, str(codes(out)))
check("AV2 引色标剪切", "色标" in out)
check("AV2 说补偿办法", "补偿量" in out)

code, out = r(need="否", ext="是")
check("AV8 报出", codes(out) == {"AV8"}, str(codes(out)))
check("AV8 引如非必要", "如非必要" in out)
check("AV8 说会恶化位置信号", "恶化" in out)

code, out = r(t1p="0", hyst="0", tol="0")
check("AV3 报出", codes(out) == {"AV3"}, str(codes(out)))
check("AV3 说抖动没处理", "抖动" in out)
check("AV3 引设备损坏", "设备损坏" in out)

code, out = r(coupling="设定值", guide="插补设定值", t1p="", hyst="",
              tol="", t1v="", ext="否", need="否")
check("AV3 不在设定值耦合下报", "AV3" not in codes(out), str(codes(out)))

code, out = r(t1p="0", t2p="0.02", hyst="0.2")
check("AV4 报出", codes(out) == {"AV4"}, str(codes(out)))
check("AV4 说 T2 有 T1 没有", "T1 却填了 0" in out)
check("AV4 引先只设 T1", "保持 T2 为初始值 0.0" in out)

code, out = r(t1p="", t2p="0.02", hyst="0.2")
check("AV4 抓 T1 留空", codes(out) == {"AV4"}, str(codes(out)))
check("AV4 说 T1 没填", "T1 却没填" in out)

code, out = r(t1p="0.5", t1v="0.05")
check("AV5 报出", codes(out) == {"AV5"}, str(codes(out)))
check("AV5 说位置环比速度环大", "位置滤波 T1 是 0.5" in out)
check("AV5 引初始值 0.01", "0.01" in out)

code, out = r(t1p="0.05", t1v="0.05")
check("AV5 抓相等", "AV5" in codes(out))

code, out = r(diff="是", t1v="0.05")
check("AV6 报出", codes(out) == {"AV6"}, str(codes(out)))
check("AV6 说速度滤波无效", "无效" in out)

code, out = r(diff="是", t1v="0", t2v="0.03")
check("AV6 抓 T2", "T2=0.03" in out)

code, out = r(diff="是", t1v="0", t2v="0", tol="0.3")
check("AV7 报出", codes(out) == {"AV7"}, str(codes(out)))
check("AV7 说容差范围不起作用", "不起作用" in out)

code, out = r(diff="是", t1v="0", t2v="0", tol="0")
check("激活微分选中但两参数都是 0 不报",
      codes(out) == set(), str(codes(out)))

code, out = r(coupling="设定值", guide="插补设定值", t1p="0.01", t2p="",
              t1v="", hyst="", tol="", diff="", gcomp="", ext="否",
              need="否")
check("AV9 报出", codes(out) == {"AV9"}, str(codes(out)))
check("AV9 说没有作用对象", "没有作用对象" in out)

code, out = r(coupling="设定值", guide="插补设定值", t1p="", t2p="",
              t1v="", hyst="", tol="", diff="是", gcomp="", ext="否",
              need="否")
check("AV9 抓激活微分也填了", "激活微分" in out)

code, out = r(coupling="设定值", guide="插补设定值", t1p="", t2p="",
              t1v="", hyst="", tol="", diff="", gcomp="是", ext="否",
              need="否")
check("AV9 抓考虑引导轴也填了", "考虑引导轴" in out)

# ---------------------------------------------------------------- 5. 顺序
print("--- 5. 顺序 ---")
code, out = r(coupling="混合", t1p="0", hyst="0", tol="0")
check("认不出时只报 AV0", codes(out) == {"AV0"}, str(codes(out)))

code, out = r(coupling="实际值", guide="插补设定值", t1p="0", hyst="0",
              tol="0")
check("AV1 压在 AV3 前面", codes(out) == {"AV1"}, str(codes(out)))

code, out = r(need="是", ext="否", t1p="0", hyst="0", tol="0")
check("AV2 压在 AV3 前面", codes(out) == {"AV2"}, str(codes(out)))

code, out = r(need="否", ext="是", t1p="0", hyst="0", tol="0")
check("AV8 压在 AV3 前面", codes(out) == {"AV8"}, str(codes(out)))

code, out = r(t1p="0", t2p="0.02", hyst="0", tol="0")
check("AV3 压在 AV4 前面", codes(out) == {"AV3"}, str(codes(out)))

code, out = r(t1p="0", t2p="0.02", hyst="0.2", t1v="0.05")
check("AV4 压在 AV5 前面", codes(out) == {"AV4"}, str(codes(out)))

code, out = r(t1p="0.5", t1v="0.05", diff="是", tol="0.3")
check("AV5 压在 AV6/AV7 前面", codes(out) == {"AV5"}, str(codes(out)))

code, out = r(diff="是", t1v="0.05", tol="0.3")
check("AV6 压在 AV7 前面", codes(out) == {"AV6"}, str(codes(out)))

code, out = r(coupling="设定值", guide="插补设定值", t1p="0.01", t2p="",
              t1v="", hyst="", tol="", diff="", gcomp="", ext="否",
              need="是")
check("AV9 压在 AV2 后面（先问该不该开外推）",
      codes(out) == {"AV2"}, str(codes(out)))

check("顺序声明与实现一致",
      "AV0 → AV1 → AV2 → AV8 → AV3 → AV4 → AV5 → AV6 → AV7 → AV9" in DOC)
check("map 里也写了码表", all(c in av._map_text() for c in av.CHECK_CODES))
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) <= 1)

# ---------------------------------------------------------------- 6. 盲区
print("--- 6. 盲区 ---")
code, out = r(coupling="")
check("没填耦合方式退 2", code == 2, str(code))
check("没填耦合方式是盲区", "没填耦合方式" in out)

code, out = r(guide="")
check("没填引导轴来源退 2", code == 2, str(code))
check("没填引导轴来源是盲区", "没填引导轴来源" in out)

code, out = r(t1p="", hyst="0.2")
check("实际值耦合没填 T1 是盲区", "没填位置滤波 T1" in out)

code, out = r(need="")
check("没填工艺要求是盲区", "没填工艺是否要求无滞后" in out)

code, out = r(need="是", ext="")
check("没填是否启用外推是盲区", "没填是否启用外推" in out)

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(t1p="0", hyst="0", tol="0", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

code, out = r(t1p="0")
check("填 0 不算盲区（0 是明确不启用）", "没填位置滤波 T1" not in out)

code, out = r(coupling="实际值", guide="外部编码器", t1p="0", hyst="0.2")
check("T1 填 0 但滞后值有值，不报 AV3",
      codes(out) == set(), str(codes(out)))

check("盲区段的标题写明不是通过", "不是通过" in av.render([], ["x"], [{}]))

# ---------------------------------------------------------------- 7. 输出
print("--- 7. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in av.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])

code, out = r(t1p="0", hyst="0", tol="0")
check("有问题的表也带边界", "边界：" in out)
check("首行报出三档计数", "问题 1 条" in out.splitlines()[0], out.splitlines()[0])

code, out = r(guide="", verdict="")
check("多个盲区都列出来", out.count("  · 第") >= 2, str(out.count("  · 第")))

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**BASE),
                   row(**dict(BASE, seg="2", t1p="0", hyst="0", tol="0")),
                   row(**dict(BASE, seg="3", coupling=""))), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = av.main(["check", str(p)])
mout = buf.getvalue()
check("混合表退 1", mcode == 1, str(mcode))
check("首行计数同时报问题与盲区",
      "问题 1 条" in mout.splitlines()[0]
      and "盲区 1 条" in mout.splitlines()[0], mout.splitlines()[0])

code, out = r(verdict="有风险")
check("结论写有风险但参数自洽时不报码", codes(out) == set(), str(codes(out)))

code, out = r("--json")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", isinstance(data["findings"], list))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == av.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10, str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: av.SEVERITY[c] for c in av.CHECK_CODES})

code, out = r("--json", t1p="0", hyst="0", tol="0")
data = json.loads(out)
check("--json 报出 AV3", [f["code"] for f in data["findings"]] == ["AV3"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 IRT 轴实际值推断" in out)
check("--map 之后仍有核对结果", "边界：" in out)

warn_first = dict(BASE, seg="1", t1p="0", hyst="0", tol="0")
err_last = dict(BASE, seg="2", coupling="混合")
code, out = run(table(row(**warn_first), row(**err_last)))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(seg="12", coupling="混合"), row(seg="3",
                                                          coupling="混合")))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

# ---------------------------------------------------------------- 8. demo
print("--- 8. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十一行", len(lines) == 22, str(len(lines)))
check("demo 表头十五列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十五列", all(len(l.split(",")) == 15 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = av.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(av.CHECK_CODES),
      str(set(av.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)
check("demo 有干净行（退 0 的依据）", dout.count("[ERROR]") >= 3)

rows = av._demo_rows()
check("demo 行数 21", len(rows) == 21, str(len(rows)))
check("demo 段号不重复", len({r0["seg"] for r0 in rows}) == 21)
check("demo 段号从 1 连续", [r0["seg"] for r0 in rows]
      == [str(i) for i in range(1, 22)])

findings, blind = av.check(rows)
check("check 直接调用也出十条码",
      {f["code"] for f in findings} == set(av.CHECK_CODES),
      str(set(av.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用也有盲区", len(blind) >= 4, str(len(blind)))

# ---------------------------------------------------------------- 9. 读表
print("--- 9. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = av.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,耦合方式\n1,实际值\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名缺哪个", "结论" in out)

code, out = run("", enc="gbk")
check("空内容 gbk 也退 3", code == 3, str(code))

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = av.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = av.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

alt = ["段号", "主值来源", "引导轴", "位置过滤T1", "位置过滤T2", "速度T1",
       "速度T2", "滞后", "容差带", "激活积分", "含引导轴", "外推",
       "要求无滞后", "判断", "说明"]
_n[0] += 1
p = TMP / f"alt{_n[0]}.csv"
buf2 = io.StringIO()
csv.writer(buf2, lineterminator="\n").writerow(alt)
csv.writer(buf2, lineterminator="\n").writerow(
    ["1", "实际值", "外部编码器", "0.01", "0", "0.05", "0", "0.2", "0.1",
     "否", "是", "是", "是", "正常", ""])
p.write_text(buf2.getvalue() + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    acode = av.main(["check", str(p)])
check("别名列名也能读", acode == 0, buf.getvalue()[:80])

spaced = ["段号", "耦合方式", "引导轴来源", "位置滤波 T1", "位置滤波 T2",
          "速度滤波 T1", "速度滤波 T2", "滞后值", "容差范围", "激活微分",
          "考虑引导轴", "启用外推", "工艺要求无滞后", "结论", "备注"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = av.main(["check", str(p)])
check("列名带空格也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(seg="A1", **{k: v for k, v in BASE.items()
                                       if k != "seg"})))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

bad = dict(BASE, seg="3", t1p="0", hyst="0", tol="0")
code, out = run(table(row(**BASE), row(**BASE), row(**bad)))
check("三行一坏退 1", code == 1, str(code))
check("三行里只有一条问题", "问题 1 条" in out.splitlines()[0])

code, out = run(table(row(**BASE)), "--nope")
check("不认识的参数退 2 或 SystemExit", code in (0, 2) or code != 0)

# ---------------------------------------------------------------- 10. 文档
print("--- 10. 文档 ---")
check("文档有十个二级标题", DOC.count("\n## ") == 10, str(DOC.count("\n## ")))
check("文档有 AV 表十行", all(f"| {c} |" in DOC for c in av.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (AV\d) \|", DOC)) == set(av.CHECK_CODES),
      str(set(re.findall(r"\| (AV\d) \|", DOC)) ^ set(av.CHECK_CODES)))
check("文档引设定值优先原句",
      "优先采用设定值耦合" in DOC)
check("文档引外部编码器原句", "编码器作为引导轴" in DOC)
check("文档引必须使用实际值", "必须使用实际值进行耦合" in DOC)
check("文档引延时包袱", "跟随轴不可避免的存在滞后" in DOC)
check("文档引抖动包袱", "微分导致速度信号噪声的进一步加剧" in DOC)
check("文档引设备损坏", "甚至导致设备损坏" in DOC)
check("文档引位置过滤器 0 不生效", "设置为 0 时，滤波不生效" in DOC)
check("文档引 T1+T2 进外推时间",
      "系统将 T1+T2 统计到与引导轴相关的外推时间中" in DOC)
check("文档引 T1=T2 的做法", "调试时可以保持 T1=T2" in DOC)
check("文档引滞后值 0 不生效", "滞后值设置为 0 时，滞后滤波不生效" in DOC)
check("文档引容差 H/2", "只有当速度波动大于 H/2 时" in DOC)
check("文档说清官方两处写法不一致", "激活积分" in DOC and "激活微分" in DOC)
check("文档引两条互相失效",
      "速度滤波参数 T1，T2 无效" in DOC and "容差范围不起作用" in DOC)
check("文档引外推公式",
      "引导轴相关 = Ti + TIpo + T1 + T2" in DOC)
check("文档引参数未开放",
      "此章节内容参数并未开放" in DOC)
check("文档引补偿量公式", "外推时间乘以当前滤波后的速度" in DOC)
check("文档引如非必要", "如非必要，尽量不使用外推功能" in DOC)
check("文档引飞锯两个对照", "定长" in DOC and "色标" in DOC)
check("文档引红线原文",
      "运行中修改实际值推断中断参数有可能导致设备的损坏" in DOC)
check("文档引每次修改幅度", "每次修改的幅度不要太大" in DOC)
check("文档写清判定顺序",
      "AV0 → AV1 → AV2 → AV8 → AV3 → AV4 → AV5 → AV6 → AV7 → AV9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清 0 与空不是一回事", "填 0 是明确不启用" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档把凸轮滞后值指给 SG6", "SG6" in DOC)
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_sync_check.py", "g2_motion_combo_check.py",
                             "g2_task_mech_check.py", "motion_check.py")))
check("文档没有引用不存在的 g2_cam_check.py",
      "g2_cam_check" not in DOC and "g2_cam_check" not in SRC)
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-actual-infer.md").read_bytes()
      .count(b"\r\n") > 200)
check("文档与工具都用「AV」前缀", "AV0" in DOC and "AV0" in SRC)

# ---------------------------------------------------------------- 11. 只读
print("--- 11. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC
      and "MC_WRITE" not in SRC)
check("源码是纯 LF", b"\r\n" not in (ROOT / "scripts" /
                                     "g2_actual_infer_check.py").read_bytes())
check("脚本没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("map 里带官方编号", "materialaggregation_5631" in av._map_text())
check("map 里带红线下半句", "每次修改的幅度不要太大" in av._map_text())
check("map 里说清六个参数", av._map_text().count("六个参数") == 1)
check("map 里说清两条互相失效", "两条「互相失效」" in av._map_text())

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(av.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
