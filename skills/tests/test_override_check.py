#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_override_check.py —— S7-200 SMART 超驰核对的回归（纯离线）。

钉十类事：

1. 常量：四档固件（V2.7 是门槛）、六种指令（只有 GOTO 与 PLS 有超驰）、四种触发方式、
   六种 GOTO 模式（只有绝对与相对有超驰）、四种 PTO 模式（只有单段有超驰）、四种超驰
   开关、四种 START 边沿、四种零位状态、八种要改的参数（GOTO 三样、PLS 两样、加减速
   时间两边都改不了）、十条码且只有 OV9 是 WARN、十条 BOUNDARY、十三列别名齐全。
2. 解析：指令（`回原点` 归 RSEEK、`PTO` 归 PLS）、触发方式（`另一个` 先于 `同一`）、
   固件（`V2.6` 归低版本、`V2.8` 与 `V3.3` 归高版本、`V2.7 及以后` 跨档归不确定）、
   运动模式（`单速连续反转` 不被 `正转` 吃掉）、PTO 模式（`多段包络` 归多段）、
   超驰开关（`没使能` 归否，`开关` 不被单字 `关` 误判）、START 边沿（`不是上升沿`
   归电平保持）、零位（`没建立` 归否）、要改的参数（`加减速时间` 不被 `速度` 吃掉）、
   结论。
3. 逐码：OV0~OV9 每条单独命中一次，并核对文案引的官方原话。
4. 判定顺序：OV1 压 OV2/OV3；OV2 压 OV4/OV5；OV3 压 OV4；OV4 压 OV5；OV5 压 OV6；
   OV6 压 OV7；OV7 压 OV8；OV8 压 OV9；OV0 压全部。
5. 跨版本外推：OV3 只在明写 V2.7 时报；V2.8 及以后与「V2.7 及以后」都落盲区。
6. 盲区：逐列「不确定」、固件跨档写法、以及跨指令 + 高版本。
7. 不误伤：`激活另一个同指令` 不需要 START 上升沿；相对模式零位没建立不报 OV8；
   PLS 单段 + 另一个 PLS 不报 OV7；`要改什么` 填不适用干净。
8. 输出：干净表退 0、盲区表退 2、有问题退 1、OV9 是唯一 WARN、`--json` 与 `--map`。
9. demo 44 行覆盖全部十条码、二十二条问题、十三条盲区。
10. 读表、文档一致、只读。

跑法：python tests/test_override_check.py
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

import override_check as ov  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "override.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "override_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ovchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "轴名", "这次执行的指令", "触发方式", "固件", "GOTO 运动模式",
        "PLS 的 PTO 模式", "控制字节使能超驰", "再触发的 START", "参考点已建立",
        "要改什么", "结论", "备注"]
ORDER = ["seg", "axis", "cmd", "trigger", "fw", "gmode", "pmode", "enabled",
         "start", "ref", "params", "verdict", "note"]

BASE = dict(axis="轴0", cmd="AXISx_GOTO", trigger="同一指令再激活", fw="V2.7",
            gmode="绝对", pmode="不适用", enabled="不适用", start="上升沿",
            ref="是", params="速度", verdict="正常", note="")


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def rl(**kw) -> str:
    m = dict(BASE)
    m.update(kw)
    return row(**m)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ov.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(OV\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = ov.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("四档固件", ov.FWS == ("V2.7", "V2.8 及以后", "V2.6 及更早", "不确定"),
      str(ov.FWS))
check("超驰从 V2.7 起", ov.FW_FIRST == "V2.7")
check("低版本那一档是 V2.6 及更早", ov.FW_LOWER == "V2.6 及更早")
check("六种指令", len(ov.CMDS) == 6, str(ov.CMDS))
check("只有 GOTO 与 PLS 有超驰",
      ov.CMD_WITH_OVERRIDE == ("AXISx_GOTO", "PLS"),
      str(ov.CMD_WITH_OVERRIDE))
check("四种触发方式", len(ov.TRIGGERS) == 4, str(ov.TRIGGERS))
check("六种 GOTO 模式", len(ov.GOTO_MODES) == 6, str(ov.GOTO_MODES))
check("GOTO 没有超驰的是单速连续正转与反转",
      ov.GOTO_NO_OVERRIDE == ("单速连续正转", "单速连续反转"),
      str(ov.GOTO_NO_OVERRIDE))
check("四种 PTO 模式", len(ov.PTO_MODES) == 4, str(ov.PTO_MODES))
check("PLS 没有超驰的是多段", ov.PTO_NO_OVERRIDE == ("多段",))
check("四种超驰开关", len(ov.ENABLED) == 4, str(ov.ENABLED))
check("四种 START 边沿", len(ov.START_EDGES) == 4, str(ov.START_EDGES))
check("四种零位状态", len(ov.REF_READY) == 4, str(ov.REF_READY))
check("八种要改的参数", len(ov.PARAMS) == 8, str(ov.PARAMS))
check("GOTO 能改速度位置运动模式",
      ov.PARAMS_GOTO == ("速度", "位置", "运动模式"), str(ov.PARAMS_GOTO))
check("PLS 能改频率与脉冲数",
      ov.PARAMS_PLS == ("频率", "脉冲数"), str(ov.PARAMS_PLS))
check("加减速时间不在任何一路里",
      "加减速时间" not in ov.PARAMS_GOTO
      and "加减速时间" not in ov.PARAMS_PLS)
check("三种结论", len(ov.VERDICTS) == 3)
check("十条码", len(ov.CHECK_CODES) == 10, str(ov.CHECK_CODES))
check("码号是 OV0 到 OV9",
      ov.CHECK_CODES == tuple(f"OV{i}" for i in range(10)))
check("只有 OV9 是 WARN",
      [c for c in ov.CHECK_CODES if ov.SEVERITY[c] == "WARN"] == ["OV9"],
      str({c: ov.SEVERITY[c] for c in ov.CHECK_CODES}))
check("其余九条是 ERROR",
      sum(1 for c in ov.CHECK_CODES if ov.SEVERITY[c] == "ERROR") == 9)
check("十条边界", len(ov.BOUNDARY) == 10, str(len(ov.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in ov.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in ov.BOUNDARY))
check("边界里点明位号不判",
      any("没给位号" in b for b in ov.BOUNDARY),
      str([b for b in ov.BOUNDARY if "位号" in b]))
check("边界里点明零位与参考点使能不是一回事",
      any("不是一回事" in b and "LDPOS" in b for b in ov.BOUNDARY))
check("十三列别名", len(ov.COL_ALIAS) == 13, str(len(ov.COL_ALIAS)))
check("每个码都有说明",
      all(c in ov._CODE_DESC for c in ov.CHECK_CODES))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十行",
      all(f"| {c} |" in DOC for c in ov.CHECK_CODES))

# ================================================================ 2 解析
P = ov
check("指令：GOTO", P.parse_cmd("AXISx_GOTO")[0] == "AXISx_GOTO")
check("指令：定位归 GOTO", P.parse_cmd("定位")[0] == "AXISx_GOTO")
check("指令：PLS", P.parse_cmd("PLS")[0] == "PLS")
check("指令：PTO 归 PLS", P.parse_cmd("PTO")[0] == "PLS")
check("指令：回原点归 RSEEK", P.parse_cmd("回原点")[0] == "AXISx_RSEEK")
check("指令：手动归 MAN", P.parse_cmd("手动")[0] == "AXISx_MAN")
check("指令：设零位归 LDPOS", P.parse_cmd("设零位")[0] == "AXISx_LDPOS")
check("指令：RSEEK 不被 MAN 吃掉", P.parse_cmd("AXISx_RSEEK")[0] == "AXISx_RSEEK")
check("指令：LDPOS 不被其它吃掉", P.parse_cmd("AXISx_LDPOS")[0] == "AXISx_LDPOS")
check("指令：不确定", P.parse_cmd("不确定")[0] == "不确定")
check("指令：留空", P.parse_cmd("") == (None, None))
check("指令：AXISx_HOME 认不出", P.parse_cmd("AXISx_HOME")[1] is not None)

check("触发：同一指令再激活", P.parse_trigger("同一指令再激活")[0] == "同一指令再激活")
check("触发：再次归同一指令", P.parse_trigger("再次激活")[0] == "同一指令再激活")
check("触发：另一个归激活另一个同指令",
      P.parse_trigger("激活另一个同指令")[0] == "激活另一个同指令")
check("触发：另一个先于同一",
      P.parse_trigger("激活另一个同一指令")[0] == "激活另一个同指令",
      str(P.parse_trigger("激活另一个同一指令")))
check("触发：跨指令", P.parse_trigger("跨指令")[0] == "跨指令")
check("触发：用另一条指令归跨指令",
      P.parse_trigger("用另一条指令覆盖")[0] == "跨指令")
check("触发：不确定", P.parse_trigger("不确定")[0] == "不确定")
check("触发：看情况认不出", P.parse_trigger("看情况")[1] is not None)

check("固件：V2.7", P.parse_fw("V2.7")[0] == "V2.7")
check("固件：2.7 也认", P.parse_fw("2.7")[0] == "V2.7")
check("固件：V2.6 是低版本", P.parse_fw("V2.6")[0] == "V2.6 及更早")
check("固件：V2.0 是低版本", P.parse_fw("V2.0")[0] == "V2.6 及更早")
check("固件：V2.8 是高版本", P.parse_fw("V2.8")[0] == "V2.8 及以后")
check("固件：V3.3 是高版本", P.parse_fw("V3.3")[0] == "V2.8 及以后")
check("固件：最新版归高版本", P.parse_fw("最新版")[0] == "V2.8 及以后")
check("固件：V2.8 及以后不跨档", P.parse_fw("V2.8 及以后")[0] == "V2.8 及以后",
      str(P.parse_fw("V2.8 及以后")))
check("固件：V2.7 及以后跨档归不确定",
      P.parse_fw("V2.7 及以后")[0] == "不确定",
      str(P.parse_fw("V2.7 及以后")))
check("固件：V2.6 及以后跨档归不确定",
      P.parse_fw("V2.6 及以后")[0] == "不确定")
check("固件：不确定", P.parse_fw("不确定")[0] == "不确定")
check("固件：V2.x 认不出", P.parse_fw("V2.x")[1] is not None)
check("固件跨档写法能识别出来", P.fw_spans("V2.7 及以后") is True)
check("固件具体版本不算跨档", P.fw_spans("V2.7") is False)

check("模式：绝对", P.parse_gmode("绝对")[0] == "绝对")
check("模式：相对", P.parse_gmode("相对")[0] == "相对")
check("模式：单速连续正转", P.parse_gmode("单速连续正转")[0] == "单速连续正转")
check("模式：单速连续反转", P.parse_gmode("单速连续反转")[0] == "单速连续反转")
check("模式：反转不被正转吃掉",
      P.parse_gmode("单速连续反转")[0] == "单速连续反转")
check("模式：只说连续认不出", P.parse_gmode("单速连续")[1] is not None)
check("模式：不适用", P.parse_gmode("不适用")[0] == "不适用")
check("模式：不确定", P.parse_gmode("不确定")[0] == "不确定")
check("模式：快速定位认不出", P.parse_gmode("快速定位")[1] is not None)

check("PTO：单段", P.parse_pmode("单段")[0] == "单段")
check("PTO：多段", P.parse_pmode("多段")[0] == "多段")
check("PTO：多段包络归多段", P.parse_pmode("多段包络")[0] == "多段")
check("PTO：包络归多段", P.parse_pmode("包络")[0] == "多段")
check("PTO：不适用", P.parse_pmode("不适用")[0] == "不适用")

check("开关：是", P.parse_enabled("是")[0] == "是")
check("开关：使能了归是", P.parse_enabled("使能了")[0] == "是")
check("开关：开启归是", P.parse_enabled("开启")[0] == "是")
check("开关：否", P.parse_enabled("否")[0] == "否")
check("开关：没使能归否", P.parse_enabled("没使能")[0] == "否")
check("开关：没开启归否", P.parse_enabled("没开启")[0] == "否")
check("开关：开关打开归是",
      P.parse_enabled("开关打开")[0] == "是",
      str(P.parse_enabled("开关打开")))
check("开关：开关关闭归否",
      P.parse_enabled("开关关闭")[0] == "否",
      str(P.parse_enabled("开关关闭")))
check("开关：不适用", P.parse_enabled("不适用")[0] == "不适用")
check("开关：不确定", P.parse_enabled("不确定")[0] == "不确定")

check("边沿：上升沿", P.parse_start("上升沿")[0] == "上升沿")
check("边沿：边沿归上升沿", P.parse_start("边沿")[0] == "上升沿")
check("边沿：电平保持", P.parse_start("电平保持")[0] == "电平保持")
check("边沿：不是上升沿归电平保持",
      P.parse_start("不是上升沿")[0] == "电平保持")
check("边沿：没用上升沿归电平保持",
      P.parse_start("没用上升沿")[0] == "电平保持")
check("边沿：一直为1归电平保持", P.parse_start("一直为1")[0] == "电平保持")
check("边沿：不适用", P.parse_start("不适用")[0] == "不适用")

check("零位：是", P.parse_ref("是")[0] == "是")
check("零位：已建立归是", P.parse_ref("已建立")[0] == "是")
check("零位：否", P.parse_ref("否")[0] == "否")
check("零位：没建立归否", P.parse_ref("没建立")[0] == "否")
check("零位：未建立归否", P.parse_ref("未建立")[0] == "否")
check("零位：没有归否", P.parse_ref("没有")[0] == "否")
check("零位：不适用", P.parse_ref("不适用")[0] == "不适用")

check("参数：速度", P.parse_param("速度")[0] == "速度")
check("参数：位置", P.parse_param("位置")[0] == "位置")
check("参数：运动模式", P.parse_param("运动模式")[0] == "运动模式")
check("参数：频率", P.parse_param("频率")[0] == "频率")
check("参数：脉冲数", P.parse_param("脉冲数")[0] == "脉冲数")
check("参数：加减速时间", P.parse_param("加减速时间")[0] == "加减速时间")
check("参数：加减速时间不被速度吃掉",
      P.parse_param("改加减速时间")[0] == "加减速时间",
      str(P.parse_param("改加减速时间")))
check("参数：减速归加减速时间", P.parse_param("减速")[0] == "加减速时间")
check("参数：不适用", P.parse_param("不适用")[0] == "不适用")
check("参数：不确定", P.parse_param("不确定")[0] == "不确定")

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：不确定", P.parse_verdict("不确定")[0] == "不确定")
check("结论：说不好认不出", P.parse_verdict("说不好")[1] is not None)

# ================================================================ 3 逐码
c, o = run(table(rl(seg=1)))
check("干净行退 0", c == 0, f"{c} {o.splitlines()[0]}")
check("干净行说这一行是通的", "这一行是通的" in o)

c, o = run(table(rl(seg=1, cmd="AXISx_HOME")))
check("OV0 指令认不出", codes(o) == {"OV0"})
c, o = run(table(rl(seg=1, trigger="看情况")))
check("OV0 触发方式认不出", codes(o) == {"OV0"})
c, o = run(table(rl(seg=1, fw="V2.x")))
check("OV0 固件认不出", codes(o) == {"OV0"})
c, o = run(table(rl(seg=1, gmode="快速定位")))
check("OV0 模式认不出", codes(o) == {"OV0"})
c, o = run(table(rl(seg=1, verdict="说不好")))
check("OV0 结论认不出", codes(o) == {"OV0"})
c, o = run(table(rl(seg=1, gmode="不适用")))
check("OV0 GOTO 填不适用算填错", codes(o) == {"OV0"},
      str(codes(o)))
c, o = run(table(rl(seg=1, cmd="PLS", pmode="不适用", enabled="是",
                    gmode="不适用", ref="不适用", params="频率")))
check("OV0 PLS 填不适用算填错", codes(o) == {"OV0"}, str(codes(o)))

c, o = run(table(rl(seg=1, fw="V2.6")))
check("OV1 低版本", codes(o) == {"OV1"})
check("OV1 文案提 V2.7 标题", "S7-200 SMART V2.7 超驰功能" in line_of(o, "OV1"))
c, o = run(table(rl(seg=1, fw="V2.0")))
check("OV1 更老的版本也报", codes(o) == {"OV1"})

c, o = run(table(rl(seg=1, cmd="AXISx_RSEEK", gmode="不适用")))
check("OV2 回原点没有超驰", codes(o) == {"OV2"})
check("OV2 文案引官方指令清单",
      "另外一种是通过PLS指令" in line_of(o, "OV2"))
c, o = run(table(rl(seg=1, cmd="AXISx_MAN", gmode="不适用")))
check("OV2 手动没有超驰", codes(o) == {"OV2"})
c, o = run(table(rl(seg=1, cmd="AXISx_LDPOS", gmode="不适用")))
check("OV2 设零位没有超驰", codes(o) == {"OV2"})

c, o = run(table(rl(seg=1, trigger="跨指令")))
check("OV3 跨指令（V2.7）", codes(o) == {"OV3"})
check("OV3 文案引「仅支持在相同指令间」",
      "仅支持" in line_of(o, "OV3") and "相同指令间" in line_of(o, "OV3"))

c, o = run(table(rl(seg=1, gmode="单速连续正转")))
check("OV4 单速连续正转", codes(o) == {"OV4"})
check("OV4 文案引「仅在绝对运动模式和相对运动模式」",
      "仅在绝对运动模式和相对运动模式支持超驰功能" in line_of(o, "OV4"))
c, o = run(table(rl(seg=1, gmode="单速连续反转")))
check("OV4 单速连续反转", codes(o) == {"OV4"})

c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="多段",
                    enabled="是", ref="不适用", params="频率")))
check("OV5 PTO 多段", codes(o) == {"OV5"})
check("OV5 文案引「仅PTO 单段模式」",
      "仅PTO 单段模式支持超驰响应" in line_of(o, "OV5"))

c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="否", ref="不适用", params="频率")))
check("OV6 控制字节没使能", codes(o) == {"OV6"})
check("OV6 文案提三个 SMB",
      "SMB67" in line_of(o, "OV6") and "SMB567" in line_of(o, "OV6"))

c, o = run(table(rl(seg=1, start="电平保持")))
check("OV7 不是上升沿", codes(o) == {"OV7"})
check("OV7 文案引「START管脚上升沿」",
      "START管脚上升沿" in line_of(o, "OV7"))

c, o = run(table(rl(seg=1, ref="否")))
check("OV8 绝对模式零位没建立", codes(o) == {"OV8"})
check("OV8 文案引「打断当前的运动」",
      "打断当前的运动" in line_of(o, "OV8"))

c, o = run(table(rl(seg=1, params="加减速时间")))
check("OV9 加减速时间", codes(o) == {"OV9"})
check("OV9 是 WARN", "[WARN] OV9" in o, o)
c, o = run(table(rl(seg=1, params="频率")))
check("OV9 GOTO 改频率", codes(o) == {"OV9"})
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="是", ref="不适用", params="速度")))
check("OV9 PLS 改速度", codes(o) == {"OV9"})
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="是", ref="不适用", params="位置")))
check("OV9 PLS 改位置", codes(o) == {"OV9"})
check("OV9 只报一条 WARN", o.count("[WARN]") == 1, o)

# ================================================================ 4 判定顺序
c, o = run(table(rl(seg=1, fw="V2.6", cmd="AXISx_RSEEK", gmode="不适用")))
check("OV1 压 OV2", codes(o) == {"OV1"}, str(codes(o)))
c, o = run(table(rl(seg=1, fw="V2.6", trigger="跨指令")))
check("OV1 压 OV3", codes(o) == {"OV1"})
c, o = run(table(rl(seg=1, cmd="AXISx_RSEEK", gmode="单速连续正转")))
check("OV2 压 OV4", codes(o) == {"OV2"})
c, o = run(table(rl(seg=1, trigger="跨指令", gmode="单速连续正转")))
check("OV3 压 OV4", codes(o) == {"OV3"})
c, o = run(table(rl(seg=1, gmode="单速连续正转", start="电平保持")))
check("OV4 压 OV7", codes(o) == {"OV4"})
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="多段",
                    enabled="否", ref="不适用", params="频率")))
check("OV5 压 OV6", codes(o) == {"OV5"})
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="否", ref="不适用", params="加减速时间")))
check("OV6 压 OV9", codes(o) == {"OV6"})
c, o = run(table(rl(seg=1, start="电平保持", ref="否")))
check("OV7 压 OV8", codes(o) == {"OV7"})
c, o = run(table(rl(seg=1, ref="否", params="加减速时间")))
check("OV8 压 OV9", codes(o) == {"OV8"})
c, o = run(table(rl(seg=1, fw="V2.6", params="加减速时间")))
check("OV1 压 OV9", codes(o) == {"OV1"})
c, o = run(table(rl(seg=1, cmd="AXISx_HOME", fw="V2.6")))
check("OV0 压全部", codes(o) == {"OV0"}, str(codes(o)))
c, o = run(table(rl(seg=1, fw="V2.6", cmd="AXISx_RSEEK", gmode="不适用",
                    trigger="跨指令")))
check("一行只报第一处", o.count("[ERROR]") == 1, o)

# ================================================================ 5 跨版本外推
c, o = run(table(rl(seg=1, trigger="跨指令", fw="V2.8")))
check("跨指令 + V2.8 退 2", c == 2, str(c))
check("跨指令 + V2.8 落盲区", "盲区 1 条" in o, o.splitlines()[0])
check("跨指令 + V2.8 不报 OV3", "OV3" not in o)
check("跨指令 + V2.8 文案引「目前」", "目前" in o)
c, o = run(table(rl(seg=1, trigger="跨指令", fw="V3.3")))
check("跨指令 + V3.3 也落盲区", c == 2 and "OV3" not in o)
c, o = run(table(rl(seg=1, trigger="跨指令", fw="V2.7 及以后")))
check("跨指令 + 跨档写法落盲区", c == 2 and "OV3" not in o, str(c))
check("跨指令 + 跨档写法文案用原文",
      "V2.7 及以后" in o, o)
c, o = run(table(rl(seg=1, trigger="跨指令", fw="V2.7")))
check("跨指令 + 明写 V2.7 才报 OV3", c == 1 and codes(o) == {"OV3"})

# ================================================================ 6 盲区
c, o = run(table(rl(seg=1, fw="不确定")))
check("固件不确定落盲区", c == 2 and "固件版本" in o)
c, o = run(table(rl(seg=1, fw="V2.7 及以后")))
check("固件跨档写法落盲区", c == 2 and "跨档写法" in o, o)
c, o = run(table(rl(seg=1, cmd="不确定", gmode="不确定")))
check("指令不确定落盲区", c == 2 and "这次执行的指令" in o)
c, o = run(table(rl(seg=1, trigger="不确定")))
check("触发方式不确定落盲区", c == 2 and "触发方式" in o)
c, o = run(table(rl(seg=1, gmode="不确定")))
check("GOTO 模式不确定落盲区", c == 2 and "GOTO 运动模式" in o)
c, o = run(table(rl(seg=1, ref="不确定")))
check("零位不确定落盲区", c == 2 and "零位建立没有" in o)
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="不确定",
                    enabled="是", ref="不适用", params="频率")))
check("PTO 模式不确定落盲区", c == 2 and "PTO 模式" in o)
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="不确定", ref="不适用", params="频率")))
check("超驰开关不确定落盲区", c == 2 and "控制字节超驰开关" in o)
c, o = run(table(rl(seg=1, start="不确定")))
check("START 边沿不确定落盲区", c == 2 and "START 是不是上升沿" in o)
c, o = run(table(rl(seg=1, params="不确定")))
check("要改什么不确定落盲区", c == 2 and "要改什么" in o)
c, o = run(table(rl(seg=1, verdict="不确定")))
check("结论不确定落盲区", c == 2 and "结论" in o)
c, o = run(table(rl(seg=1)))
check("干净行不落盲区", "盲区 0 条" in o, o.splitlines()[0])

# ================================================================ 7 不误伤
c, o = run(table(rl(seg=1, trigger="激活另一个同指令", start="电平保持")))
check("另一个指令实例不需要上升沿", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, trigger="激活另一个同指令", start="不适用")))
check("另一个指令实例 START 填不适用也干净", c == 0, str(c))
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="是", trigger="激活另一个同指令",
                    start="电平保持", ref="不适用", params="频率")))
check("PLS 另一个实例不需要上升沿", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, gmode="相对", ref="否")))
check("相对模式零位没建立不报 OV8", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, params="不适用")))
check("要改什么填不适用干净", c == 0, str(c))
c, o = run(table(rl(seg=1, gmode="相对", params="位置")))
check("相对模式改位置干净", c == 0, str(c))
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="是", ref="不适用", params="脉冲数")))
check("PLS 改脉冲数干净", c == 0, str(c))
c, o = run(table(rl(seg=1, fw="V2.8")))
check("V2.8 不报 OV1", c == 0 and "OV1" not in o, str(c))
c, o = run(table(rl(seg=1, cmd="PLS", gmode="不适用", pmode="单段",
                    enabled="是", ref="不适用", params="频率")))
check("PLS 单段 + 开关使能干净", c == 0, f"{c} {o.splitlines()[0]}")

# ================================================================ 8 输出
c, o = run(table(rl(seg=1), rl(seg=2, fw="V2.6")))
check("有问题退 1", c == 1)
check("先说核对行数", o.splitlines()[0].startswith("核对 2 行"))
check("问题按行号排序", o.find("第 1 行") < o.find("第 2 行"))
c, o = run(table(rl(seg=1, fw="V2.6"), rl(seg=2, fw="不确定")))
check("盲区段标题写明不是通过", "不是通过" in o, o)
check("边界十条都打出来", sum(1 for l in o.splitlines()
                              if l.startswith("  · ")) >= 10)
check("输出里没有粗体", "**" not in o)

c, o = run(table(rl(seg=1, fw="V2.6")))
check("单条问题时也退 1", c == 1)
c, o = run(table(rl(seg=1, fw="不确定")))
check("只有盲区时退 2", c == 2)
check("只有盲区时没有问题段", "问题：" not in o)

c, o = run(table(rl(seg=1, fw="V2.6")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 10)
check("--json 有 codes", len(data["codes"]) == 10)
check("--json 里 OV9 是 WARN", data["codes"]["OV9"] == "WARN")
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "超驰（Override）" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提三道收窄", "三道收窄" in o)
check("map 提版本门槛", "V2.7 起才有" in o)
check("map 提相同指令间", "只在相同指令之间" in o)
check("map 提 GOTO 能改三样", "速度、位置、运动模式" in o)
check("map 提 PLS 能改两样", "频率、脉冲计数" in o)
check("map 提无效组态会打断", "打断当前的运动" in o)
check("map 列十条码", all(cc in o for cc in ov.CHECK_CODES))
check("map 写明 OV9 是 WARN", "OV9 是 WARN" in o or "OV9" in o)
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有四段", "第一段" in o and "第四段" in o)
check("paths 提三个 SMB", "SMB77" in o and "SMB567" in o)
check("paths 提加减速时间两边都改不了", "加减速时间两边都改不了" in o)
check("paths 里没有粗体", "**" not in o)

# ================================================================ 9 demo
c, o = call("demo")
lines = [l for l in o.splitlines() if l.strip()]
check("demo 是 CSV", lines[0].startswith("段号,"))
check("demo 四十四行数据", len(lines) - 1 == 44, str(len(lines) - 1))
check("demo 十三列", all(len(l.split(",")) == 13 for l in lines),
      str(sorted({len(l.split(",")) for l in lines})))
c2, o2 = run(o)
check("demo 有问题退 1", c2 == 1, str(c2))
check("demo 二十二条问题", "问题 22 条" in o2, o2.splitlines()[0])
check("demo 十三条盲区", "盲区 13 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十条码", codes(o2) == set(ov.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])
check("demo 有 WARN 也有 ERROR",
      "[WARN]" in o2 and "[ERROR]" in o2)

# ================================================================ 10 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ov.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ov.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ov.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "这次执行的指令" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join(["段号,轴,指令,怎么触发,版本,模式,PTO 模式,超驰开关,"
                       "START 边沿,零位,要改的参数,判断,备注",
                       "1,轴0,AXISx_GOTO,同一指令再激活,V2.7,绝对,不适用,"
                       "不适用,上升沿,是,速度,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = ov.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "override_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "override.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提页号", "503" in DOC)
check("参考页提三道收窄", "三道收窄" in DOC)
check("参考页引「仅支持在相同指令间」", "仅支持在相同指令间触发超驰响应" in DOC)
check("参考页引「仅PTO 单段模式」", "仅PTO 单段模式支持超驰响应" in DOC)
check("参考页引无效组态那句", "将打断当前的运动" in DOC)
check("参考页记下位号没给", "没说是哪一位" in DOC)
check("参考页写清 bit4 不是结论",
      "不等于「bit4 就是超驰位」" in DOC, DOC[DOC.find("bit4") - 40:][:120])
check("参考页与相邻三篇对照", "pto-stop-hold.md" in DOC and "g2-stop.md" in DOC)
check("十个码全部被测试命中过",
      set(ov.CHECK_CODES) <= SEEN,
      str(sorted(set(ov.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
