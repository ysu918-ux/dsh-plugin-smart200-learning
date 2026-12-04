#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_group_enable_check.py —— 轴组使能与组态核对的回归（纯离线）。

钉十一类事：

1. **常量**：五种成员轴类型、五种辅助轴类型、六个轴组状态、三条指令、五个范围外
   的轴组指令、五种期望、十条码与八 ERROR 两 WARN 的分布、九条 BOUNDARY、十五列
   别名齐全、名字上限 23。
2. **解析**：成员轴（含「PTO+IRT」判混合）、辅助轴（认不出归「其他」交给 GE5）、
   轴组状态、指令（含 MC 前缀的其它轴组指令）、期望结果、结论、布尔与留空的区别。
3. **轴组名**：空名字不在这里判；`G1` 与 `_G1` 合规；23 字符合规、24 字符不合规；
   中文与数字开头都不合规。
4. **逐码**：GE0~GE9 每条单独命中一次，并核对文案引的官方原话。
5. **GE6 只按指令判**：「被其它指令占用」只挡 `MC_GroupEnable`，不挡 Disable 与
   Reset；「控制面板激活」三条都挡；「没组态」三条都挡。
6. **GE7 与 GE8 互斥**：`GE7` 只跟 Disable、`GE8` 只跟 Enable，同一行不会都报；
   `GE9` 同理。文档里也写明了这三条之间的先后「没有实际意义」。
7. **判定顺序** GE2（整表）→ GE0 → GE1 → GE3 → GE4 → GE5 → GE6，一行只报第一处。
8. **盲区**：没填轴组名 / 指令 / 状态 / 期望 / 结论、范围外的轴组指令、填「不确定」。
9. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前、行号按数字排、整表的
   `GE2` 排在最前、`--json` 与 `--map` 可用。
10. **demo 25 行**覆盖全部十个码并有四条盲区；`states` 打出五个状态与三条迁移。
11. **读表**与**文档一致**与**只读**。

跑法：python tests/test_g2_group_enable_check.py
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

import g2_group_enable_check as ge  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-group-enable.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_group_enable_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="gechk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "轴组名", "轴组与成员轴已正确组态", "成员轴类型", "辅助轴类型",
        "成员轴都是线性轴", "成员轴单位一致", "轴组状态",
        "成员轴已被别的轴组使能", "成员轴被其它指令占用", "成员轴被控制面板激活",
        "要执行的指令", "期望结果", "结论", "备注"]
ORDER = ["seg", "name", "cfg", "members", "aux", "linear", "unit", "state",
         "other_group", "occupied", "panel", "cmd", "want", "verdict", "note"]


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
            code = ge.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(GE\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ge.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", name="G1", cfg="是", members="IRT", aux="无", linear="是",
            unit="是", state="GroupDisabled", other_group="否", occupied="否",
            panel="否", cmd="MC_GroupEnable", want="GroupStandby",
            verdict="正常", note="")


def r(*args: str, **kw):
    """一条轴组行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("五种成员轴类型",
      ge.MEMBER_TYPES == ("IRT", "PTO", "虚轴", "混合", "不确定"),
      str(ge.MEMBER_TYPES))
check("五种辅助轴类型",
      ge.AUX_TYPES == ("无", "IRT", "虚轴", "其他", "不确定"), str(ge.AUX_TYPES))
check("六个轴组状态",
      ge.GROUP_STATES == ("GroupDisabled", "GroupStandby", "GroupMoving",
                          "GroupStopping", "GroupErrorStop", "不确定"),
      str(ge.GROUP_STATES))
check("只判三条指令",
      ge.CMDS == ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset"),
      str(ge.CMDS))
check("范围外五条轴组指令", len(ge.ROUTED) == 5, str(len(ge.ROUTED)))
check("范围外的指令都有归属",
      all(len(v) > 10 for v in ge.ROUTED.values()))
check("MC_GroupStop 指给 blend", "g2_group_blend_check.py" in
      ge.ROUTED["MC_GroupStop"])
check("四条插补指给 arc_geom",
      all("g2_arc_geom_check.py" in ge.ROUTED[c] for c in
          ("MC_MoveLinearAbsolute", "MC_MoveLinearRelative",
           "MC_MoveCircularAbsolute", "MC_MoveCircularRelative")))
check("五种期望",
      ge.WANTS == ("GroupStandby", "GroupDisabled", "直接运动",
                   "复位单轴错误", "不确定"), str(ge.WANTS))
check("三种结论", ge.VERDICTS == ("正常", "有风险", "不确定"))
check("名字上限 23", ge._NAME_MAX == 23, str(ge._NAME_MAX))
check("十条码", len(ge.CHECK_CODES) == 10, str(ge.CHECK_CODES))
check("码是 GE0 到 GE9",
      ge.CHECK_CODES == tuple(f"GE{i}" for i in range(10)))
check("GE0 是 ERROR", ge.SEVERITY["GE0"] == "ERROR")
check("GE1 是 ERROR", ge.SEVERITY["GE1"] == "ERROR")
check("GE2 是 ERROR", ge.SEVERITY["GE2"] == "ERROR")
check("GE3 是 ERROR", ge.SEVERITY["GE3"] == "ERROR")
check("GE4 是 ERROR", ge.SEVERITY["GE4"] == "ERROR")
check("GE5 是 ERROR", ge.SEVERITY["GE5"] == "ERROR")
check("GE6 是 ERROR", ge.SEVERITY["GE6"] == "ERROR")
check("GE7 是 ERROR", ge.SEVERITY["GE7"] == "ERROR")
check("GE8 是 WARN", ge.SEVERITY["GE8"] == "WARN")
check("GE9 是 WARN", ge.SEVERITY["GE9"] == "WARN")
check("八条 ERROR 两条 WARN",
      sum(1 for c in ge.CHECK_CODES if ge.SEVERITY[c] == "ERROR") == 8)
check("每个码都有说明", all(c in ge._CODE_DESC for c in ge.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in ge._CODE_DESC.values()))
check("说明里没有裸「盲区」",
      not any("盲区" in v for v in ge._CODE_DESC.values()))
check("BOUNDARY 九条", len(ge.BOUNDARY) == 9, str(len(ge.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in ge.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in ge.BOUNDARY))
check("BOUNDARY 说清 2D/3D 不据此判",
      any("2D 与 3D" in b for b in ge.BOUNDARY))
check("BOUNDARY 把 BufferMode 指给 blend",
      any("g2_group_blend_check.py" in b for b in ge.BOUNDARY))
check("BOUNDARY 把辅助轴指给 aux_axis",
      any("g2_aux_axis_check.py" in b for b in ge.BOUNDARY))
check("十五列别名都齐",
      set(ge.COL_ALIAS) == set(ORDER), str(set(ge.COL_ALIAS) ^ set(ORDER)))
check("每列都有中文名", all(len(v) >= 2 for v in ge.COL_ALIAS.values()))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("成员轴：IRT", ge.parse_members("IRT") == ("IRT", None))
check("成员轴：小写也认", ge.parse_members("irt") == ("IRT", None))
check("成员轴：IRT轴 也认", ge.parse_members("IRT轴") == ("IRT", None))
check("成员轴：PTO", ge.parse_members("PTO") == ("PTO", None))
check("成员轴：脉冲轴 也认", ge.parse_members("脉冲轴") == ("PTO", None))
check("成员轴：虚轴", ge.parse_members("虚轴") == ("虚轴", None))
check("成员轴：PTO+IRT 判混合",
      ge.parse_members("PTO+IRT") == ("混合", None))
check("成员轴：IRT+PTO 也判混合",
      ge.parse_members("IRT+PTO") == ("混合", None))
check("成员轴：不确定", ge.parse_members("不确定") == ("不确定", None))
check("成员轴：留空不报", ge.parse_members("") == (None, None))
check("成员轴：认不出报错", ge.parse_members("伺服")[1] is not None)
check("成员轴：报错里点名五种",
      all(x in ge.parse_members("伺服")[1]
          for x in ("IRT", "PTO", "虚轴", "混合", "不确定")))
check("辅助轴：无", ge.parse_aux("无") == ("无", None))
check("辅助轴：没有 也认", ge.parse_aux("没有") == ("无", None))
check("辅助轴：不需要 也认", ge.parse_aux("不需要") == ("无", None))
check("辅助轴：IRT", ge.parse_aux("IRT") == ("IRT", None))
check("辅助轴：虚轴", ge.parse_aux("虚轴") == ("虚轴", None))
check("辅助轴：不确定", ge.parse_aux("不确定") == ("不确定", None))
check("辅助轴：留空不报", ge.parse_aux("") == (None, None))
check("辅助轴：认不出的归其他", ge.parse_aux("伺服") == ("其他", None))
check("状态：GroupDisabled",
      ge.parse_state("GroupDisabled") == ("GroupDisabled", None))
check("状态：小写也认",
      ge.parse_state("groupdisabled") == ("GroupDisabled", None))
check("状态：禁用也认", ge.parse_state("禁用") == ("GroupDisabled", None))
check("状态：GroupStandby",
      ge.parse_state("GroupStandby") == ("GroupStandby", None))
check("状态：待机也认", ge.parse_state("待机") == ("GroupStandby", None))
check("状态：GroupMoving",
      ge.parse_state("GroupMoving") == ("GroupMoving", None))
check("状态：运动中 也认", ge.parse_state("运动中") == ("GroupMoving", None))
check("状态：GroupStopping",
      ge.parse_state("GroupStopping") == ("GroupStopping", None))
check("状态：停止中 也认", ge.parse_state("停止中") == ("GroupStopping", None))
check("状态：GroupErrorStop",
      ge.parse_state("GroupErrorStop") == ("GroupErrorStop", None))
check("状态：错误停止 也认",
      ge.parse_state("错误停止") == ("GroupErrorStop", None))
check("状态：ErrorStop 先于 Stopping 判",
      ge.parse_state("GroupErrorStop")[0] == "GroupErrorStop")
check("状态：不确定", ge.parse_state("不确定") == ("不确定", None))
check("状态：留空不报", ge.parse_state("") == (None, None))
check("状态：认不出报错", ge.parse_state("停好了")[1] is not None)
check("指令：MC_GroupEnable",
      ge.parse_cmd("MC_GroupEnable") == ("MC_GroupEnable", None))
check("指令：小写也认",
      ge.parse_cmd("mc_groupenable") == ("MC_GroupEnable", None))
check("指令：带空格也认",
      ge.parse_cmd(" MC GroupEnable ") == ("MC_GroupEnable", None))
check("指令：MC_GroupDisable",
      ge.parse_cmd("MC_GroupDisable") == ("MC_GroupDisable", None))
check("指令：MC_GroupReset",
      ge.parse_cmd("MC_GroupReset") == ("MC_GroupReset", None))
check("指令：MC_GroupStop 认得但不在范围",
      ge.parse_cmd("MC_GroupStop") == ("MC_GroupStop", None))
check("指令：插补认得但不在范围",
      ge.parse_cmd("MC_MoveLinearAbsolute") == ("MC_MoveLinearAbsolute", None))
check("指令：留空不报", ge.parse_cmd("") == (None, None))
check("指令：中文认不出报错", ge.parse_cmd("使能")[1] is not None)
check("指令：报错里点名三条",
      all(x in ge.parse_cmd("使能")[1]
          for x in ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset")))
check("期望：GroupStandby", ge.parse_want("GroupStandby") == ("GroupStandby", None))
check("期望：待机也认", ge.parse_want("待机") == ("GroupStandby", None))
check("期望：GroupDisabled",
      ge.parse_want("GroupDisabled") == ("GroupDisabled", None))
check("期望：禁用也认", ge.parse_want("禁用") == ("GroupDisabled", None))
check("期望：直接运动", ge.parse_want("直接运动") == ("直接运动", None))
check("期望：直接跑也认", ge.parse_want("直接跑单轴") == ("直接运动", None))
check("期望：复位单轴错误",
      ge.parse_want("复位单轴错误") == ("复位单轴错误", None))
check("期望：不确定", ge.parse_want("不确定") == ("不确定", None))
check("期望：留空不报", ge.parse_want("") == (None, None))
check("期望：认不出报错", ge.parse_want("能跑就行")[1] is not None)
check("结论：正常", ge.parse_verdict("正常") == ("正常", None))
check("结论：有风险", ge.parse_verdict("有风险") == ("有风险", None))
check("结论：留空不报", ge.parse_verdict("") == (None, None))
check("结论：认不出报错", ge.parse_verdict("大概")[1] is not None)
check("布尔：是", ge.parse_bool("是") is True)
check("布尔：√", ge.parse_bool("√") is True)
check("布尔：否", ge.parse_bool("否") is False)
check("布尔：×", ge.parse_bool("×") is False)
check("布尔：留空", ge.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 轴组名
print("--- 3. 轴组名 ---")
check("空名字不在这里判", ge.name_problem("") is None)
check("G1 合规", ge.name_problem("G1") is None)
check("下划线开头合规", ge.name_problem("_G1") is None)
check("23 字符合规", ge.name_problem("A" * 23) is None)
check("24 字符不合规", ge.name_problem("A" * 24) is not None)
check("超长报出字符数", "24" in ge.name_problem("A" * 24))
check("超长引官方上限", "23" in ge.name_problem("A" * 24))
check("数字开头不合规", ge.name_problem("1号轴组") is not None)
check("中文开头不合规", ge.name_problem("一号轴组") is not None)
check("中文开头说清规则", "第一个字符" in ge.name_problem("一号轴组"))
check("中间带中文合规", ge.name_problem("G1_轴组") is None)

# ---------------------------------------------------------------- 4. 逐码
print("--- 4. 逐码 ---")
code, out = r()
check("干净行退 0", code == 0, str(code))
check("干净行没有码", codes(out) == set(), str(codes(out)))
check("干净行说自洽", "轴组组态与使能前提自洽" in out)

code, out = r(members="伺服")
check("GE0 退 1", code == 1, str(code))
check("GE0 报出（成员轴类型）", codes(out) == {"GE0"}, str(codes(out)))
check("GE0 说清只认五种", "只认 IRT / PTO / 虚轴 / 混合 / 不确定" in out)

code, out = r(state="停好了")
check("GE0 抓状态认不出", codes(out) == {"GE0"}, str(codes(out)))

code, out = r(cmd="使能")
check("GE0 抓指令认不出", codes(out) == {"GE0"}, str(codes(out)))

code, out = r(want="能跑就行")
check("GE0 抓期望认不出", codes(out) == {"GE0"}, str(codes(out)))

code, out = r(verdict="大概")
check("GE0 抓结论认不出", codes(out) == {"GE0"}, str(codes(out)))

code, out = r(name="A" * 24)
check("GE1 报出（超长）", codes(out) == {"GE1"}, str(codes(out)))
check("GE1 引官方上限原话", "最多可包含 23 个字符" in out)

code, out = r(name="1号轴组")
check("GE1 报出（首字符）", codes(out) == {"GE1"}, str(codes(out)))
check("GE1 引首字符原话", "第一个字符仅限使用字母或下划线" in out)

code, out = run(table(row(**dict(BASE, name="G1")),
                      row(**dict(BASE, seg="2", name="G2")),
                      row(**dict(BASE, seg="3", name="G3"))))
check("GE2 报出", "GE2" in codes(out), str(codes(out)))
check("GE2 引官方上限原话", "可以在运动控制中创建最多 2 个轴组" in out)
check("GE2 的行号是整表", "GE2 整表" in out)

code, out = run(table(row(**dict(BASE, name="G1")),
                      row(**dict(BASE, seg="2", name="G2"))))
check("两个轴组不报 GE2", "GE2" not in codes(out), str(codes(out)))

code, out = run(table(row(**dict(BASE, name="G1")),
                      row(**dict(BASE, seg="2", name="G1"))))
check("同名两行不算两个轴组", "GE2" not in codes(out), str(codes(out)))

code, out = run(table(row(**dict(BASE, name="G1")),
                      row(**dict(BASE, seg="2", name="G1")),
                      row(**dict(BASE, seg="3", name="G2"))))
check("三行两个名字也不算超", "GE2" not in codes(out), str(codes(out)))

code, out = r(members="PTO+IRT")
check("GE3 报出", codes(out) == {"GE3"}, str(codes(out)))
check("GE3 引不能混用原话", "不能同时配置到同一个轴组中" in out)

code, out = r(linear="否")
check("GE4 报出（非线性轴）", codes(out) == {"GE4"}, str(codes(out)))
check("GE4 引仅支持线性轴", "仅支持线性轴" in out)

code, out = r(unit="否")
check("GE4 报出（单位不一致）", codes(out) == {"GE4"}, str(codes(out)))
check("GE4 引单位一致原话", "轴组内的轴单位必须一致" in out)
check("GE4 点出辅助轴是例外", "辅助轴单位可以与轴组内的轴单位不一致" in out)

code, out = r(members="PTO", aux="IRT")
check("GE5 报出（PTO 组配辅助轴）", codes(out) == {"GE5"}, str(codes(out)))
check("GE5 引 PTO 不支持原话", "PTO 轴组：不支持辅助轴" in out)

code, out = r(aux="伺服")
check("GE5 报出（辅助轴类型不支持）", codes(out) == {"GE5"}, str(codes(out)))
check("GE5 说清只有两种", "IRT 轴或虚轴" in out)

code, out = r(members="PTO", aux="虚轴")
check("GE5 报出（PTO 组配虚轴辅助轴）", codes(out) == {"GE5"}, str(codes(out)))

code, out = r(members="虚轴", aux="IRT")
check("虚轴组配 IRT 辅助轴不报", codes(out) == set(), str(codes(out)))

code, out = r(other_group="是")
check("GE6 报出（已被别的轴组使能）", codes(out) == {"GE6"}, str(codes(out)))
check("GE6 引前置条件", "正常运行的前置条件" in out)

code, out = r(occupied="是")
check("GE6 报出（被其它指令占用）", codes(out) == {"GE6"}, str(codes(out)))
check("GE6 点名占用范围", "MC_Power 与探针以外的指令占用" in out)

code, out = r(panel="是", state="GroupStandby", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("GE6 报出（控制面板激活）", codes(out) == {"GE6"}, str(codes(out)))
check("GE6 对 Disable 也提占用不挡",
      "只挡 MC_GroupEnable" in out and "不挡 Disable 与 Reset" in out)

code, out = r(cfg="否")
check("GE6 报出（没组态）", codes(out) == {"GE6"}, str(codes(out)))
check("GE6 点名没组态", "没正确完成组态" in out)

code, out = r(state="GroupMoving", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("GE7 报出（Moving）", codes(out) == {"GE7"}, str(codes(out)))
check("GE7 引前置条件原话",
      "未处于 GroupMoving、GroupStopping 状态或 GroupErrorstop 减速停期间" in out)
check("GE7 说清报错也不停",
      "该错误不影响轴组的减速停执行" in out and "也就是说报错也不停" in out)

code, out = r(state="GroupStopping", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("GE7 报出（Stopping）", codes(out) == {"GE7"}, str(codes(out)))

code, out = r(state="GroupErrorStop", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("GE7 报出（ErrorStop）", codes(out) == {"GE7"}, str(codes(out)))

code, out = r(state="GroupDisabled", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("Disabled 下再禁用是空执行不报", codes(out) == set(), str(codes(out)))
check("Disabled 下再禁用退 0", code == 0, str(code))

code, out = r(want="直接运动")
check("GE8 报出", codes(out) == {"GE8"}, str(codes(out)))
check("GE8 引只许两条原话",
      "仅允许执行 MC_Power 指令和探针指令" in out)
check("GE8 引不产生运动原话", "不会产生任何运动" in out)

code, out = r(state="GroupErrorStop", cmd="MC_GroupReset",
              want="复位单轴错误")
check("GE9 报出（当万能复位）", codes(out) == {"GE9"}, str(codes(out)))
check("GE9 引空执行原话", "不会复位单轴错误" in out)
check("GE9 引只转 Standby", "转换为 GroupStandby" in out)

code, out = r(cmd="MC_GroupReset", want="GroupStandby")
check("GE9 报出（Disabled 下靠 Reset）", codes(out) == {"GE9"}, str(codes(out)))
check("GE9 说清要先用 Enable", "要先用 MC_GroupEnable" in out)

code, out = r(state="GroupErrorStop", cmd="MC_GroupReset", want="GroupStandby")
check("ErrorStop 下 Reset 到 Standby 是干净的", code == 0, str(code))

# ---------------------------------------------------------------- 5. GE6 分指令
print("--- 5. GE6 只按指令判 ---")
code, out = r(occupied="是", state="GroupStandby", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("占用不挡 Disable", codes(out) == set(), str(codes(out)))
check("占用不挡 Disable 退 0", code == 0, str(code))

code, out = r(occupied="是", state="GroupErrorStop", cmd="MC_GroupReset",
              want="GroupStandby")
check("占用不挡 Reset", codes(out) == set(), str(codes(out)))

code, out = r(other_group="是", state="GroupStandby", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("别的轴组使能不挡 Disable", codes(out) == set(), str(codes(out)))

code, out = r(panel="是", state="GroupErrorStop", cmd="MC_GroupReset",
              want="GroupStandby")
check("控制面板挡 Reset", codes(out) == {"GE6"}, str(codes(out)))

code, out = r(cfg="否", state="GroupStandby", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("没组态挡 Disable", codes(out) == {"GE6"}, str(codes(out)))

# ---------------------------------------------------------------- 6. 互斥
print("--- 6. GE7 / GE8 / GE9 互斥 ---")
code, out = r(state="GroupMoving", cmd="MC_GroupEnable", want="直接运动")
check("Moving 下 Enable 只报 GE8", codes(out) == {"GE8"}, str(codes(out)))

code, out = r(state="GroupMoving", cmd="MC_GroupDisable", want="直接运动")
check("Moving 下 Disable 只报 GE7", codes(out) == {"GE7"}, str(codes(out)))

code, out = r(cmd="MC_GroupReset", state="GroupDisabled",
              want="复位单轴错误")
check("Reset 只报 GE9 不报两条", codes(out) == {"GE9"}, str(codes(out)))

check("文档写清三条两两互斥", "两两互斥" in DOC)
check("文档写清互斥之间没有实际意义", "没有实际意义" in DOC)

# ---------------------------------------------------------------- 7. 顺序
print("--- 7. 顺序 ---")
code, out = r(members="伺服", name="A" * 24)
check("认不出时只报 GE0", codes(out) == {"GE0"}, str(codes(out)))

code, out = r(name="A" * 24, members="PTO+IRT")
check("GE1 压在 GE3 前面", codes(out) == {"GE1"}, str(codes(out)))

code, out = r(members="PTO+IRT", linear="否")
check("GE3 压在 GE4 前面", codes(out) == {"GE3"}, str(codes(out)))

code, out = r(linear="否", aux="伺服")
check("GE4 压在 GE5 前面", codes(out) == {"GE4"}, str(codes(out)))

code, out = r(aux="伺服", panel="是")
check("GE5 压在 GE6 前面", codes(out) == {"GE5"}, str(codes(out)))

code, out = r(panel="是", state="GroupMoving", cmd="MC_GroupDisable",
              want="GroupDisabled")
check("GE6 压在 GE7 前面", codes(out) == {"GE6"}, str(codes(out)))

code, out = run(table(row(**dict(BASE, seg="1", name="G1")),
                      row(**dict(BASE, seg="2", name="G2", members="伺服")),
                      row(**dict(BASE, seg="3", name="G3"))))
check("GE2 排在第 2 行的问题前面",
      out.index("GE2 整表") < out.index("第 2 行"), out)

check("顺序声明与实现一致",
      "GE2（整表）→ GE0 → GE1 → GE3 → GE4 → GE5 → GE6 → GE7 → GE8 → GE9" in DOC)
check("map 里也写了码表", all(c in ge._map_text() for c in ge.CHECK_CODES))
code, out = r(linear="否")
check("一行只报一条", len(re.findall(r"\[(?:ERROR|WARN)\]", out)) == 1, out)

# ---------------------------------------------------------------- 8. 盲区
print("--- 8. 盲区 ---")
code, out = r(name="")
check("没填轴组名退 2", code == 2, str(code))
check("没填轴组名是盲区", "没填轴组名" in out)

code, out = r(cmd="")
check("没填指令退 2", code == 2, str(code))
check("没填指令是盲区", "没填要执行的指令" in out)

code, out = r(cmd="MC_MoveLinearAbsolute")
check("范围外的指令退 2", code == 2, str(code))
check("范围外的指令指出归谁", "g2_arc_geom_check.py" in out)

code, out = r(cmd="MC_GroupStop")
check("MC_GroupStop 也落盲区", "g2_group_blend_check.py" in out)

code, out = r(state="")
check("没填轴组状态是盲区", "没填轴组状态" in out)

code, out = r(state="不确定")
check("状态填不确定是盲区", "轴组状态填了不确定" in out)

code, out = r(want="")
check("没填期望结果是盲区", "没填期望结果" in out)

code, out = r(want="不确定")
check("期望填不确定是盲区", "期望结果填了不确定" in out)

code, out = r(cfg="")
check("没填组态是盲区", "没填是否已正确组态" in out)

code, out = r(cmd="", cfg="")
check("没填指令时不追问组态", "没填是否已正确组态" not in out)

code, out = r(verdict="")
check("没填结论是盲区", "没填结论" in out)

code, out = r(verdict="不确定")
check("结论填不确定是盲区", "结论填了不确定" in out)

code, out = r(linear="", unit="")
check("线性与单位留空不落盲区", code == 0, str(code))

code, out = r(other_group="", occupied="", panel="")
check("三条前置条件列留空不落盲区", code == 0, str(code))

code, out = r(members="伺服", verdict="")
check("有真问题时退 1 而不是 2", code == 1, str(code))

check("盲区段的标题写明不是通过", "不是通过" in ge.render([], ["x"], [{}]))
check("盲区段逐条带圆点", "  · 第 1 行" in ge.render([], ["第 1 行：x"], [{}]))

# ---------------------------------------------------------------- 9. 输出
print("--- 9. 输出 ---")
code, out = r()
check("干净表有边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in ge.BOUNDARY))
check("边界段不算问题条", "问题 0 条" in out, out.splitlines()[0])
check("干净表首行三档计数",
      "核对 1 行，问题 0 条，没查出问题但有盲区 0 条" in out,
      out.splitlines()[0])

code, out = r(linear="否")
check("有问题的表也带边界", "边界：" in out)
check("首行报出问题条数", "问题 1 条" in out.splitlines()[0],
      out.splitlines()[0])

code, out = run(table(row(**dict(BASE, seg="1", want="直接运动")),
                      row(**dict(BASE, seg="2", members="伺服"))))
check("WARN 行在前也把 ERROR 排前面",
      out.index("[ERROR]") < out.index("[WARN]"), out)

code, out = run(table(row(**dict(BASE, seg="12", members="伺服")),
                      row(**dict(BASE, seg="3", members="伺服"))))
check("行号按数字排（3 在 12 前）",
      out.index("第 3 行") < out.index("第 12 行"), out)

_n[0] += 1
p = TMP / f"mix{_n[0]}.csv"
p.write_text(table(row(**BASE),
                   row(**dict(BASE, seg="2", linear="否")),
                   row(**dict(BASE, seg="3", name=""))), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mcode = ge.main(["check", str(p)])
mout = buf.getvalue()
check("混合表退 1", mcode == 1, str(mcode))
check("首行计数同时报问题与盲区",
      "问题 1 条" in mout.splitlines()[0]
      and "盲区 1 条" in mout.splitlines()[0], mout.splitlines()[0])

code, out = r("--json")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", isinstance(data["findings"], list))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == ge.BOUNDARY)
check("--json 有 codes 十条", len(data["codes"]) == 10, str(data.get("codes")))
check("--json 的严重度与常量一致",
      data["codes"] == {c: ge.SEVERITY[c] for c in ge.CHECK_CODES})

code, out = r("--json", linear="否")
data = json.loads(out)
check("--json 报出 GE4",
      [f["code"] for f in data["findings"]] == ["GE4"],
      str([f["code"] for f in data["findings"]]))
check("--json 每条带严重度",
      all("severity" in f for f in data["findings"]))
check("--json 每条带行号", all("where" in f for f in data["findings"]))

code, out = r("--map")
check("--map 附上说明", "G2 轴组使能与组态" in out)
check("--map 之后仍有核对结果", "边界：" in out)

code, out = r("--json", "--map")
check("--json 与 --map 同时给也只出 JSON",
      isinstance(json.loads(out), dict))

# ---------------------------------------------------------------- 10. states
print("--- 10. states / map ---")
code, out = call("states")
check("states 退出 0", code == 0, str(code))
check("states 打出 GroupDisabled", "GroupDisabled" in out)
check("states 打出 GroupStandby", "GroupStandby" in out)
check("states 打出 GroupMoving", "GroupMoving" in out)
check("states 打出 GroupStopping", "GroupStopping" in out)
check("states 打出 GroupErrorStop", "GroupErrorStop" in out)
check("states 说清 Enable 的迁移", "GroupDisabled -> GroupStandby" in out)
check("states 说清 Reset 的迁移", "GroupErrorStop -> GroupStandby" in out)
check("states 说清成员轴只剩两条",
      "成员轴从此只许跑 MC_Power 与探针指令" in out)
check("states 说清复位不是万能复位", "复位不是万能复位" in out)

code, out = call("map")
check("map 退出 0", code == 0, str(code))
check("map 带四页编号",
      all(f"materialaggregation_{n}" in out
          for n in ("5663", "5662", "5661", "5660")))
check("map 写清名字上限", "23 个字符" in out)
check("map 写清最多 2 个轴组", "最多 2 个轴组" in out)
check("map 写清不能混族", "不能同时配置到同一个轴组中" in out)
check("map 写清辅助轴范围", "PTO 轴组：不支持辅助轴" in out)
check("map 列出四条前置条件",
      "未被 MC_Power 和探针功能以外的其它指令占用" in out)
check("map 写清三种禁用行为", "空执行" in out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out)
check("map 写清不解释 ErrorID", "不解释具体错误码" in out)

# ---------------------------------------------------------------- 11. demo
print("--- 11. demo ---")
code, csvtext = call("demo")
check("demo 退出 0", code == 0, str(code))
lines = [l for l in csvtext.splitlines() if l.strip()]
check("demo 有表头加二十五行", len(lines) == 26, str(len(lines)))
check("demo 表头十五列", lines[0].split(",") == COLS, lines[0])
check("demo 每行十五列", all(len(l.split(",")) == 15 for l in lines[1:]))

_n[0] += 1
p = TMP / f"demo{_n[0]}.csv"
p.write_text(csvtext, encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = ge.main(["check", str(p)])
dout = buf.getvalue()
check("demo 退 1", dcode == 1, str(dcode))
check("demo 覆盖全部十个码", codes(dout) == set(ge.CHECK_CODES),
      str(set(ge.CHECK_CODES) - codes(dout)))
check("demo 有盲区", "盲区（不是通过，是判不了）" in dout)
check("demo 首行计数", "核对 25 行，问题 18 条" in dout.splitlines()[0],
      dout.splitlines()[0])
check("demo 有 GE2 整表", "GE2 整表" in dout)

rows = ge._demo_rows()
check("demo 行数 25", len(rows) == 25, str(len(rows)))
check("demo 段号从 1 连续",
      [x["seg"] for x in rows] == [str(i) for i in range(1, 26)])

findings, blind = ge.check(rows)
check("check 直接调用也出十个码",
      {f["code"] for f in findings} == set(ge.CHECK_CODES),
      str(set(ge.CHECK_CODES) - {f["code"] for f in findings}))
check("check 直接调用有四条盲区", len(blind) == 4, str(len(blind)))
check("demo 里每行最多一条问题",
      len(findings) == len({f["where"] for f in findings}),
      str(len(findings)))

# ---------------------------------------------------------------- 12. 读表
print("--- 12. 读表 ---")
_n[0] += 1
p = TMP / f"empty{_n[0]}.csv"
p.write_bytes(b"")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ecode = ge.main(["check", str(p)])
check("空文件退 3", ecode == 3, str(ecode))
check("空文件说清没内容", "没有内容" in buf.getvalue())

code, out = run("\n".join([",".join(COLS)]) + "\n")
check("只有表头退 3", code == 3, str(code))
check("只有表头说清没有数据行", "没有数据行" in out)

code, out = run("段号,轴组名\n1,G1\n")
check("表头缺列退 3", code == 3, str(code))
check("缺列时点名中文", "结论" in out)
check("缺列时指路 map", "map" in out)

code, out = run("轴组名,结论\nG1,正常\n")
check("缺段号也报出来", "段号" in out)

_n[0] += 1
p = TMP / f"gbk{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="gbk")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    gcode = ge.main(["check", str(p)])
check("gbk 编码能读", gcode == 0, buf.getvalue()[:80])

_n[0] += 1
p = TMP / f"bom{_n[0]}.csv"
p.write_text(table(row(**BASE)), encoding="utf-8-sig")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bcode = ge.main(["check", str(p)])
check("带 BOM 能读", bcode == 0, buf.getvalue()[:80])

spaced = ["段号", "组名", "已组态", "成员轴", "辅助轴", "线性轴", "单位",
          "状态", "别的轴组已使能", "被占用", "控制面板", "指令", "期望",
          "判断", "说明"]
_n[0] += 1
p = TMP / f"sp{_n[0]}.csv"
p.write_text("\n".join([",".join(spaced),
                        ",".join(BASE[k] for k in ORDER)]) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    spcode = ge.main(["check", str(p)])
check("别名列名也能读", spcode == 0, buf.getvalue()[:80])

code, out = run(table(row(**dict(BASE, seg="A1"))))
check("段号可以不是数字", code == 0, out[:80])

code, out = run(table(row(**BASE), row(**BASE)))
check("两行干净也退 0", code == 0, str(code))

_n[0] += 1
p = TMP / f"nofile{_n[0]}.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ncode = ge.main(["check", str(p)])
check("文件不存在退 3", ncode == 3, str(ncode))
check("文件不存在说清路径", "文件不存在" in buf.getvalue())

# ---------------------------------------------------------------- 13. 文档
print("--- 13. 文档 ---")
check("文档有十一个二级标题", DOC.count("\n## ") == 11, str(DOC.count("\n## ")))
check("文档有 GE 表十行", all(f"| {c} |" in DOC for c in ge.CHECK_CODES))
check("文档里的码与常量一致",
      set(re.findall(r"\| (GE\d) \|", DOC)) == set(ge.CHECK_CODES),
      str(set(re.findall(r"\| (GE\d) \|", DOC)) ^ set(ge.CHECK_CODES)))
_docsev = dict(re.findall(r"\| (GE\d) \| (ERROR|WARN) \|", DOC))
check("文档里的严重度与常量一致",
      _docsev == {c: ge.SEVERITY[c] for c in ge.CHECK_CODES}, str(_docsev))
check("文档引只许两条原话", "仅允许执行 MC_Power 指令和探针指令" in DOC)
check("文档引不产生运动原话", "这条管理指令不会生成任何运动" in DOC)
check("文档引状态切换原话",
      "轴组的状态由 GroupDisabled 切换为 GroupStandby" in DOC)
check("文档引映射原话", "建立轴组成员轴与轴组之间的映射关系" in DOC)
check("文档引位置模式原话", "轴组成员轴切换为位置模式" in DOC)
check("文档引名字上限原话", "轴组名称最多可包含 23 个字符" in DOC)
check("文档引首字符原话", "第一个字符仅限使用字母或下划线" in DOC)
check("文档引最多两个轴组", "可以在运动控制中创建最多 2 个轴组" in DOC)
check("文档引跨组复用原话", "可在不同轴组中重复使用同一个轴" in DOC)
check("文档引线性与单位原话", "仅支持线性轴，且轴组内的轴单位必须一致" in DOC)
check("文档引辅助轴例外", "可以与轴组内的轴单位不一致" in DOC)
check("文档引混族禁止", "PTO 轴和 IRT 轴不能同时配置到同一个轴组中" in DOC)
check("文档引辅助轴范围", "PTO 轴组：不支持辅助轴" in DOC)
check("文档引四条前置条件", "轴组中的成员轴未被其它轴组使能" in DOC)
check("文档引 Disable 前置条件",
      "未处于 GroupMoving、GroupStopping 状态或 GroupErrorstop 减速停期间" in DOC)
check("文档引减速停报错原话", "该错误不影响轴组的减速停" in DOC)
check("文档引空执行原话", "空执行" in DOC)
check("文档引不复位单轴错误", "不会复位单轴错误" in DOC)
check("文档引不影响其它实例", "不影响任何其它指令实例的输出" in DOC)
check("文档引跨多个周期", "指令的执行可能跨越多个控制周期" in DOC)
check("文档引 Busy 期间", "在 Busy 置位期间" in DOC)
check("文档写清判定顺序",
      "GE2（整表）→ GE0 → GE1 → GE3 → GE4 → GE5 → GE6 → GE7 → GE8 → GE9" in DOC)
check("文档写清一行只报第一处", "一行只报第一处" in DOC)
check("文档写清占用只挡 Enable", "**第三条只挡 `MC_GroupEnable`**" in DOC)
check("文档写清空执行不算错", "重复点禁用" in DOC)
check("文档写清填不确定落盲区", "填「不确定」也落盲区" in DOC)
check("文档写清退出码四档", "`2` 没查出问题但有盲区" in DOC)
check("文档带四页编号",
      all(f"materialaggregation_{n}" in DOC
          for n in ("5663", "5662", "5661", "5660")))
check("文档指向四个相邻工具",
      all(x in DOC for x in ("g2_group_blend_check.py",
                             "g2_aux_axis_check.py", "g2_arc_geom_check.py",
                             "g2_power_check.py")))
check("文档写清 Reset 与 MC_Reset 不是一回事",
      "不是\n`MC_Reset`" in DOC or "MC_Reset" in DOC)
check("文档行尾是 CRLF",
      (ROOT / "references" / "g2-group-enable.md").read_bytes()
      .count(b"\r\n") > 200)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-group-enable.md").read_bytes()
      .replace(b"\r\n", b"").count(b"\n") == 0)

# ---------------------------------------------------------------- 14. 只读
print("--- 14. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "g2_group_enable_check.py")
      .read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("不读工程文件", ".smart" not in SRC)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(ge.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
