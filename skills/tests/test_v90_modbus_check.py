#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_v90_modbus_check.py —— V90 Modbus Library 接口核对的回归（纯离线）。

钉十类事：

1. 常量：三种控制与三套控制字序列（速度两步、相对三步、绝对四步，三套并集六个码）、
   速度给定的两种类型、子程序两种、缓冲区四种、间隔建议值（速度 50、位置 100）、
   触发两种、寻参四种、是/否三种、十条码且只有 VM7 是 WARN、十条 BOUNDARY、
   十三列别名齐全、DISP 与 ROLE 覆盖每一套序列。
2. 解析：控制模式（`内部位置` 认不出要写清相对还是绝对）、控制字序列（`→` `-` `到`
   逗号空格都当分隔、`41X` 与两位十六进制认不出）、速度给定类型、子程序
   （`一份调三次` 归多轴共用）、缓冲区（`&VB` 指针 / 缺 & / 不是 VB）、间隔、触发
   （`常ON` 归电平保持）、寻参（`没等到` 归否、`不适用` 不被否吃掉）、是/否
   （`不一致` 归否）、结论。
3. 逐码：VM0~VM9 每条单独命中一次，并核对文案引的官方原话。
4. 判定顺序：VM9 压 VM8；VM8 压 VM5；VM5 压 VM6；VM6 压 VM1；VM1 压 VM4；
   VM1 压 VM2；VM4 压 VM2；VM2 压 VM3；VM3 压 VM7；VM0 压全部。
5. 三套序列互不套用：速度那套缺 41E 只报缺步；相对那套照抄到绝对只报缺步；
   绝对那套照抄到相对只报缺步；绝对那套把 240F 与 46F 写反只报次序。
6. 盲区：逐列「不确定」十种、速度与相对定位多填了 REFOK。
7. 不误伤：绝对定位填了 REFOK=是 是干净的；间隔大于建议值干净；`41E-41F` 不带 16#
   也认；`&VB6100` 干净。
8. 输出：干净表退 0、盲区表退 2、有问题退 1、VM7 是唯一 WARN、`--json` 与 `--map`。
9. demo 44 行覆盖全部十条码、二十二条问题、十二条盲区。
10. 读表、文档一致、只读。

跑法：python tests/test_v90_modbus_check.py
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

import v90_modbus_check as vm  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "v90-modbus-lib.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "v90_modbus_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="vmchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "轴号", "控制模式", "控制字序列", "速度给定类型", "子程序",
        "缓冲区", "缓冲区间隔", "COM_EN 触发", "寻参完成 REFOK",
        "通信速率一致", "结论", "备注"]
ORDER = ["seg", "axis", "mode", "ctw", "spd", "sub", "buf", "gap",
         "trig", "refok", "baud", "verdict", "note"]

BASE = dict(axis="Axis_1", mode="速度", ctw="16#41E→16#41F", spd="实数百分比",
            sub="每轴一份", buf="&VB6000", gap="50", trig="上升沿",
            refok="不适用", baud="是", verdict="正常", note="")

REL = "16#40E→16#40F→16#41F"
ABS = "16#40E→16#40F→16#240F→16#46F"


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
            code = vm.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(VM\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = vm.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("三种控制加一档不确定", len(vm.MODES) == 4, str(vm.MODES))
check("速度这个字面量", vm.MODE_SPEED == "速度")
check("相对定位这个字面量", vm.MODE_REL == "相对定位")
check("绝对定位这个字面量", vm.MODE_ABS == "绝对定位")
check("两种位置模式", vm.POS_MODES == ("相对定位", "绝对定位"),
      str(vm.POS_MODES))
check("三套控制字序列", len(vm.SEQ) == 3, str(sorted(vm.SEQ)))
check("速度序列两步", vm.SEQ["速度"] == ("41E", "41F"), str(vm.SEQ["速度"]))
check("相对定位序列三步", vm.SEQ["相对定位"] == ("40E", "40F", "41F"),
      str(vm.SEQ["相对定位"]))
check("绝对定位序列四步",
      vm.SEQ["绝对定位"] == ("40E", "40F", "240F", "46F"),
      str(vm.SEQ["绝对定位"]))
check("绝对定位含寻找参考点的 240F", "240F" in vm.SEQ["绝对定位"])
check("绝对定位含执行定位的 46F", "46F" in vm.SEQ["绝对定位"])
check("绝对定位不用 41F", "41F" not in vm.SEQ["绝对定位"])
check("相对定位要用 41F", "41F" in vm.SEQ["相对定位"])
check("速度序列不含 240F", "240F" not in vm.SEQ["速度"])
check("三套序列并集是六个码",
      sorted(set().union(*vm.SEQ.values()))
      == ["240F", "40E", "40F", "41E", "41F", "46F"],
      str(sorted(set().union(*vm.SEQ.values()))))
check("三套序列互不相同",
      len({tuple(v) for v in vm.SEQ.values()}) == 3)
check("速度给定两种类型加一档", len(vm.SPD_TYPES) == 3, str(vm.SPD_TYPES))
check("速度模式要 Real 百分比", vm.SPD_EXPECT["速度"] == "实数百分比")
check("相对定位要 Dint 的 LU/MIN", vm.SPD_EXPECT["相对定位"] == "双字LU每分")
check("绝对定位要 Dint 的 LU/MIN", vm.SPD_EXPECT["绝对定位"] == "双字LU每分")
check("子程序两种加一档", len(vm.SUBS) == 3, str(vm.SUBS))
check("缓冲区四种", len(vm.BUF_KINDS) == 4, str(vm.BUF_KINDS))
check("速度建议间隔 50", vm.GAP_SUGGEST["速度"] == 50)
check("相对定位建议间隔 100", vm.GAP_SUGGEST["相对定位"] == 100)
check("绝对定位建议间隔 100", vm.GAP_SUGGEST["绝对定位"] == 100)
check("触发两种加一档", len(vm.TRIGS) == 3, str(vm.TRIGS))
check("寻参四种", len(vm.REFOK) == 4, str(vm.REFOK))
check("是否三种", len(vm.YESNO) == 3, str(vm.YESNO))
check("结论三种", len(vm.VERDICTS) == 3, str(vm.VERDICTS))
check("十条码", len(vm.CHECK_CODES) == 10, str(vm.CHECK_CODES))
check("码号是 VM0 到 VM9",
      vm.CHECK_CODES == tuple(f"VM{i}" for i in range(10)))
check("九条 ERROR",
      sum(1 for c in vm.CHECK_CODES if vm.SEVERITY[c] == "ERROR") == 9,
      str({c: vm.SEVERITY[c] for c in vm.CHECK_CODES}))
check("只有 VM7 是 WARN",
      [c for c in vm.CHECK_CODES if vm.SEVERITY[c] == "WARN"] == ["VM7"],
      str([c for c in vm.CHECK_CODES if vm.SEVERITY[c] == "WARN"]))
check("十条边界", len(vm.BOUNDARY) == 10, str(len(vm.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in vm.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in vm.BOUNDARY))
check("边界里点明 modbus 那几篇的分工",
      any("modbus-master.md" in b for b in vm.BOUNDARY))
check("边界里点明 v90-abs 的分工",
      any("v90-abs.md" in b for b in vm.BOUNDARY))
check("边界里点明 7z 打不开就判不了占用",
      any("7z" in b for b in vm.BOUNDARY))
check("边界里点明 40100 每一位是图片",
      any("40100" in b for b in vm.BOUNDARY))
check("十三列别名", len(vm.COL_ALIAS) == 13, str(len(vm.COL_ALIAS)))
check("每个码都有说明", all(c in vm._CODE_DESC for c in vm.CHECK_CODES))
check("DISP 覆盖三套序列", set(vm.DISP) == set(vm.SEQ), str(sorted(vm.DISP)))
check("ROLE 覆盖每一套的每一步",
      all(set(vm.ROLE[m]) == set(vm.SEQ[m]) for m in vm.SEQ),
      str({m: sorted(vm.ROLE[m]) for m in vm.ROLE}))
check("ORDER_WHY 覆盖三套序列", set(vm.ORDER_WHY) == set(vm.SEQ))
check("序列文本速度", vm._seq_text("速度") == "16#41E -> 16#41F",
      vm._seq_text("速度"))
check("序列文本绝对定位",
      vm._seq_text("绝对定位") == "16#40E -> 16#40F -> 16#240F -> 16#46F",
      vm._seq_text("绝对定位"))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十行", all(f"| {c} |" in DOC for c in vm.CHECK_CODES))

# ================================================================ 2 解析
P = vm
check("模式：速度", P.parse_mode("速度")[0] == "速度")
check("模式：速度模式归速度", P.parse_mode("速度模式")[0] == "速度")
check("模式：相对定位", P.parse_mode("相对定位")[0] == "相对定位")
check("模式：绝对定位", P.parse_mode("绝对定位")[0] == "绝对定位")
check("模式：内部位置要写清哪一种",
      P.parse_mode("内部位置控制")[1] is not None,
      str(P.parse_mode("内部位置控制")))
check("模式：内部位置那句点名相对与绝对",
      "相对定位" in (P.parse_mode("内部位置")[1] or "")
      and "绝对定位" in (P.parse_mode("内部位置")[1] or ""))
check("模式：光写定位认不出", P.parse_mode("定位")[1] is not None)
check("模式：不确定", P.parse_mode("不确定")[0] == "不确定")
check("模式：留空", P.parse_mode("") == (None, None))
check("模式：看情况认不出", P.parse_mode("看情况")[1] is not None)

check("序列：箭头分隔", P.parse_ctw("16#41E→16#41F")[0] == ["41E", "41F"])
check("序列：短横分隔", P.parse_ctw("16#41E-16#41F")[0] == ["41E", "41F"])
check("序列：到字分隔", P.parse_ctw("16#40E 到 16#40F")[0] == ["40E", "40F"])
check("序列：逗号分隔", P.parse_ctw("16#41E，16#41F")[0] == ["41E", "41F"])
check("序列：空格分隔", P.parse_ctw("16#41E 16#41F")[0] == ["41E", "41F"])
check("序列：不带 16# 也认", P.parse_ctw("41E→41F")[0] == ["41E", "41F"])
check("序列：小写也认", P.parse_ctw("16#41e→16#41f")[0] == ["41E", "41F"])
check("序列：四位的 240F", P.parse_ctw("16#240F")[0] == ["240F"])
check("序列：三步全认",
      P.parse_ctw(REL)[0] == ["40E", "40F", "41F"],
      str(P.parse_ctw(REL)))
check("序列：四步全认",
      P.parse_ctw(ABS)[0] == ["40E", "40F", "240F", "46F"],
      str(P.parse_ctw(ABS)))
check("序列：尾部多一个箭头不报错",
      P.parse_ctw("16#41E→16#41F→")[0] == ["41E", "41F"])
check("序列：41X 认不出", P.parse_ctw("16#41X")[1] is not None)
check("序列：两位十六进制认不出", P.parse_ctw("16#41")[1] is not None)
check("序列：中文认不出", P.parse_ctw("先使能再定位")[1] is not None)
check("序列：不确定", P.parse_ctw("不确定")[0] == ["不确定"])
check("序列：留空", P.parse_ctw("")[0] == [])

check("给定：实数百分比", P.parse_spd("实数百分比")[0] == "实数百分比")
check("给定：Real 归实数百分比", P.parse_spd("Real 20.0")[0] == "实数百分比")
check("给定：百分号归实数百分比", P.parse_spd("20%")[0] == "实数百分比")
check("给定：双字LU每分", P.parse_spd("双字LU每分")[0] == "双字LU每分")
check("给定：Dint 归双字LU每分", P.parse_spd("Dint")[0] == "双字LU每分")
check("给定：LU/MIN 归双字LU每分", P.parse_spd("LU/MIN")[0] == "双字LU每分")
check("给定：不确定", P.parse_spd("不确定")[0] == "不确定")
check("给定：随便认不出", P.parse_spd("随便")[1] is not None)

check("子程序：多轴共用一个", P.parse_sub("多轴共用一个")[0] == "多轴共用")
check("子程序：共用", P.parse_sub("共用")[0] == "多轴共用")
check("子程序：一份调三次归共用", P.parse_sub("一份调三次")[0] == "多轴共用")
check("子程序：每个轴一份", P.parse_sub("每个轴一份")[0] == "每轴一份")
check("子程序：每轴一份", P.parse_sub("每轴一份")[0] == "每轴一份")
check("子程序：独立归每轴一份", P.parse_sub("独立")[0] == "每轴一份")
check("子程序：不确定", P.parse_sub("不确定")[0] == "不确定")
check("子程序：看情况认不出", P.parse_sub("看情况")[1] is not None)

check("缓冲区：&VB6000 是指针", P.parse_buf("&VB6000")[0]["kind"] == "指针")
check("缓冲区：地址规范化", P.parse_buf("&vb6000")[0]["addr"] == "VB6000")
check("缓冲区：VB6000 缺 &", P.parse_buf("VB6000")[0]["kind"] == "缺&")
check("缓冲区：&VW6000 不是 VB",
      P.parse_buf("&VW6000")[0]["kind"] == "不是VB指针")
check("缓冲区：&VD6000 不是 VB",
      P.parse_buf("&VD6000")[0]["kind"] == "不是VB指针")
check("缓冲区：&MD100 不是 VB",
      P.parse_buf("&MD100")[0]["kind"] == "不是VB指针")
check("缓冲区：&LD100 不是 VB",
      P.parse_buf("&LD100")[0]["kind"] == "不是VB指针")
check("缓冲区：缓冲区1 认不出", P.parse_buf("缓冲区1")[1] is not None)
check("缓冲区：不确定", P.parse_buf("不确定")[0]["kind"] == "不确定")

check("间隔：50", P.parse_gap("50")[0] == 50)
check("间隔：带单位也认", P.parse_gap("50 字节")[0] == 50)
check("间隔：100", P.parse_gap("100")[0] == 100)
check("间隔：看情况认不出", P.parse_gap("看情况")[1] is not None)
check("间隔：不确定", P.parse_gap("不确定")[0] == "不确定")
check("间隔：留空", P.parse_gap("") == (None, None))

check("触发：上升沿", P.parse_trig("上升沿")[0] == "上升沿")
check("触发：脉冲归上升沿", P.parse_trig("脉冲触发")[0] == "上升沿")
check("触发：边沿归上升沿", P.parse_trig("边沿")[0] == "上升沿")
check("触发：电平保持", P.parse_trig("电平保持")[0] == "电平保持")
check("触发：常ON 归电平保持", P.parse_trig("常ON")[0] == "电平保持")
check("触发：常1 归电平保持", P.parse_trig("常1")[0] == "电平保持")
check("触发：一直给归电平保持", P.parse_trig("一直给")[0] == "电平保持")
check("触发：看情况认不出", P.parse_trig("看情况")[1] is not None)

check("寻参：是", P.parse_refok("是")[0] == "是")
check("寻参：等到了归是", P.parse_refok("等到了")[0] == "是")
check("寻参：否", P.parse_refok("否")[0] == "否")
check("寻参：没等到归否", P.parse_refok("没等到")[0] == "否")
check("寻参：不适用", P.parse_refok("不适用")[0] == "不适用")
check("寻参：不适用不被否吃掉",
      P.parse_refok("不适用")[0] == "不适用")
check("寻参：不确定", P.parse_refok("不确定")[0] == "不确定")
check("寻参：说不清归不确定", P.parse_refok("说不清")[0] == "不确定")
check("寻参：随便认不出", P.parse_refok("随便")[1] is not None)

check("是否：是", P.parse_yesno("是", "x")[0] == "是")
check("是否：一致归是", P.parse_yesno("一致", "x")[0] == "是")
check("是否：对得上归是", P.parse_yesno("对得上", "x")[0] == "是")
check("是否：否", P.parse_yesno("否", "x")[0] == "否")
check("是否：不一致归否", P.parse_yesno("不一致", "x")[0] == "否")
check("是否：不知道归不确定", P.parse_yesno("不知道", "x")[0] == "不确定")
check("是否：还行认不出", P.parse_yesno("还行", "x")[1] is not None)

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：说不好认不出", P.parse_verdict("说不好")[1] is not None)
check("结论：不确定", P.parse_verdict("不确定")[0] == "不确定")

# ================================================================ 3 逐码
c, o = run(table(rl(seg=1)))
check("干净行退 0", c == 0, f"{c} {o.splitlines()[0]}")
check("干净行说这条链是通的", "这条链是通的" in o)

c, o = run(table(rl(seg=1, mode="内部位置")))
check("VM0 模式认不出", codes(o) == {"VM0"})
c, o = run(table(rl(seg=1, ctw="16#41X→16#41F")))
check("VM0 序列认不出", codes(o) == {"VM0"})
c, o = run(table(rl(seg=1, spd="随便")))
check("VM0 给定类型认不出", codes(o) == {"VM0"})
c, o = run(table(rl(seg=1, buf="缓冲区1")))
check("VM0 缓冲区认不出", codes(o) == {"VM0"})
c, o = run(table(rl(seg=1, gap="看情况")))
check("VM0 间隔认不出", codes(o) == {"VM0"})
c, o = run(table(rl(seg=1, verdict="说不好")))
check("VM0 结论认不出", codes(o) == {"VM0"})

c, o = run(table(rl(seg=1, ctw="16#41F")))
check("VM1 速度只给 41F 缺 41E", codes(o) == {"VM1"})
check("VM1 文案点出缺的那一步干什么",
      "第 0 位 SON_OFF1 还是 0" in line_of(o, "VM1"),
      line_of(o, "VM1"))
c, o = run(table(rl(seg=1, mode="相对定位", ctw="16#40E→16#40F",
                    spd="双字LU每分", gap="100")))
check("VM1 相对定位缺 41F", codes(o) == {"VM1"})
check("VM1 文案引「STEP_ACC」", "STEP_ACC" in line_of(o, "VM1"))
c, o = run(table(rl(seg=1, mode="绝对定位",
                    ctw="16#40E→16#40F→16#46F→16#240F", spd="双字LU每分",
                    gap="100", refok="是")))
check("VM1 绝对定位把 240F 与 46F 写反", codes(o) == {"VM1"})
check("VM1 次序文案点出 REFOK", "REFOK" in line_of(o, "VM1"))

c, o = run(table(rl(seg=1, mode="绝对定位", ctw=ABS, spd="双字LU每分",
                    gap="100", refok="否")))
check("VM2 没等 REFOK", codes(o) == {"VM2"})
check("VM2 文案引「一定要在寻参成功后」",
      "一定要在寻参成功后" in line_of(o, "VM2"))
check("VM2 文案引 REFOK 为1",
      "REFOK\"为1" in line_of(o, "VM2") or "REFOK" in line_of(o, "VM2"))

c, o = run(table(rl(seg=1, spd="双字LU每分")))
check("VM3 速度填了 LU/MIN", codes(o) == {"VM3"})
check("VM3 文案引 Real 那句",
      "Real 速度给定" in line_of(o, "VM3"))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="实数百分比",
                    gap="100")))
check("VM3 相对定位填了百分比", codes(o) == {"VM3"})
check("VM3 文案引 Dint 那句",
      "Dint 速度给定" in line_of(o, "VM3"))

c, o = run(table(rl(seg=1, ctw="16#41E→16#41F→16#240F")))
check("VM4 速度里混进 240F", codes(o) == {"VM4"})
check("VM4 文案点名多余的那个码",
      "16#240F" in line_of(o, "VM4"))
c, o = run(table(rl(seg=1, mode="绝对定位",
                    ctw="16#40E→16#40F→16#41F→16#240F→16#46F",
                    spd="双字LU每分", gap="100", refok="是")))
check("VM4 绝对定位里混进 41F", codes(o) == {"VM4"})

c, o = run(table(rl(seg=1, sub="多轴共用")))
check("VM5 多轴共用", codes(o) == {"VM5"})
check("VM5 文案引「不能多个轴使用一个子程序」",
      "不能多个轴使用一个子程序" in line_of(o, "VM5"))

c, o = run(table(rl(seg=1, buf="VB6000")))
check("VM6 缺 &", codes(o) == {"VM6"})
check("VM6 文案引「格式必须为 &VB」",
      "格式必须为 &VB" in line_of(o, "VM6"))
c, o = run(table(rl(seg=1, buf="&VW6000")))
check("VM6 写成 &VW", codes(o) == {"VM6"})
c, o = run(table(rl(seg=1, buf="&MD100")))
check("VM6 写成 &M", codes(o) == {"VM6"})

c, o = run(table(rl(seg=1, gap="20")))
check("VM7 间隔小于建议", codes(o) == {"VM7"})
check("VM7 是 WARN", "[WARN] VM7" in line_of(o, "VM7")
      or line_of(o, "VM7").startswith("  [WARN]"), line_of(o, "VM7"))
check("VM7 文案说是建议值",
      "建议值不是硬约束" in line_of(o, "VM7"))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="双字LU每分",
                    gap="50")))
check("VM7 位置模式按 100 判", codes(o) == {"VM7"})

c, o = run(table(rl(seg=1, trig="电平保持")))
check("VM8 电平保持", codes(o) == {"VM8"})
check("VM8 文案引「上升沿有效」",
      "上升沿" in line_of(o, "VM8"))
c, o = run(table(rl(seg=1, trig="常ON")))
check("VM8 常 ON", codes(o) == {"VM8"})

c, o = run(table(rl(seg=1, baud="否")))
check("VM9 速率不一致", codes(o) == {"VM9"})
check("VM9 文案引「要与V90中的设置一致」",
      "要与V90中的设置一致" in line_of(o, "VM9"))

# ================================================================ 4 判定顺序
c, o = run(table(rl(seg=1, baud="否", trig="电平保持")))
check("VM9 压 VM8", codes(o) == {"VM9"}, str(codes(o)))
c, o = run(table(rl(seg=1, trig="电平保持", sub="多轴共用")))
check("VM8 压 VM5", codes(o) == {"VM8"})
c, o = run(table(rl(seg=1, sub="多轴共用", buf="VB6000")))
check("VM5 压 VM6", codes(o) == {"VM5"})
c, o = run(table(rl(seg=1, buf="VB6000", ctw="16#41F")))
check("VM6 压 VM1", codes(o) == {"VM6"})
c, o = run(table(rl(seg=1, mode="相对定位", ctw="16#40E→16#40F→16#240F",
                    spd="双字LU每分", gap="100")))
check("VM1 压 VM4（缺 41F 又多了 240F）", codes(o) == {"VM1"},
      str(codes(o)))
c, o = run(table(rl(seg=1, mode="绝对定位", ctw="16#40E→16#40F→16#46F",
                    spd="双字LU每分", gap="100", refok="否")))
check("VM1 压 VM2", codes(o) == {"VM1"})
c, o = run(table(rl(seg=1, mode="绝对定位",
                    ctw="16#40E→16#40F→16#41F→16#240F→16#46F",
                    spd="双字LU每分", gap="100", refok="否")))
check("VM4 压 VM2", codes(o) == {"VM4"})
c, o = run(table(rl(seg=1, mode="绝对定位", ctw=ABS, spd="实数百分比",
                    gap="100", refok="否")))
check("VM2 压 VM3", codes(o) == {"VM2"})
c, o = run(table(rl(seg=1, spd="双字LU每分", gap="20")))
check("VM3 压 VM7", codes(o) == {"VM3"})
c, o = run(table(rl(seg=1, mode="内部位置", baud="否", trig="电平保持")))
check("VM0 压全部", codes(o) == {"VM0"}, str(codes(o)))
c, o = run(table(rl(seg=1, baud="否", trig="电平保持", sub="多轴共用",
                    buf="VB6000", ctw="16#41F", spd="双字LU每分", gap="20")))
check("一行只报第一处",
      o.count("[ERROR]") + o.count("[WARN]") == 1, o)

# ================================================================ 5 序列互不套用
c, o = run(table(rl(seg=1, ctw="16#41E→16#41F")))
check("速度那套是干净的", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="双字LU每分",
                    gap="100")))
check("相对那套是干净的", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, mode="绝对定位", ctw=ABS, spd="双字LU每分",
                    gap="100", refok="是")))
check("绝对那套是干净的", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, mode="绝对定位", ctw=REL, spd="双字LU每分",
                    gap="100", refok="是")))
check("绝对照抄相对那套报缺步", codes(o) == {"VM1"}, str(codes(o)))
check("绝对照抄相对那套缺的是 240F",
      "16#240F" in line_of(o, "VM1"))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=ABS, spd="双字LU每分",
                    gap="100")))
check("相对照抄绝对那套报缺步", codes(o) == {"VM1"}, str(codes(o)))
check("相对照抄绝对那套缺的是 41F",
      "16#41F" in line_of(o, "VM1"))
c, o = run(table(rl(seg=1, mode="速度", ctw=REL)))
check("速度照抄相对那套报缺步", codes(o) == {"VM1"}, str(codes(o)))

# ================================================================ 6 盲区
c, o = run(table(rl(seg=1, mode="不确定")))
check("模式不确定落盲区", c == 2 and "控制模式" in o, str(c))
c, o = run(table(rl(seg=1, ctw="不确定")))
check("序列不确定落盲区", c == 2 and "控制字序列" in o, str(c))
c, o = run(table(rl(seg=1, spd="不确定")))
check("给定类型不确定落盲区", c == 2 and "速度给定类型" in o, str(c))
c, o = run(table(rl(seg=1, sub="不确定")))
check("子程序不确定落盲区", c == 2 and "子程序" in o, str(c))
c, o = run(table(rl(seg=1, buf="不确定")))
check("缓冲区不确定落盲区", c == 2 and "缓冲区" in o, str(c))
c, o = run(table(rl(seg=1, gap="不确定")))
check("间隔不确定落盲区", c == 2 and "缓冲区间隔" in o, str(c))
c, o = run(table(rl(seg=1, trig="不确定")))
check("触发不确定落盲区", c == 2 and "COM_EN 触发" in o, str(c))
c, o = run(table(rl(seg=1, refok="不确定")))
check("寻参不确定落盲区", c == 2 and "寻参完成 REFOK" in o, str(c))
c, o = run(table(rl(seg=1, baud="不确定")))
check("速率不确定落盲区", c == 2 and "通信速率一致" in o, str(c))
c, o = run(table(rl(seg=1, verdict="不确定")))
check("结论不确定落盲区", c == 2 and "结论" in o, str(c))
c, o = run(table(rl(seg=1, refok="是")))
check("速度填了 REFOK 落盲区", c == 2 and "多填的这一栏" in o, str(c))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="双字LU每分",
                    gap="100", refok="是")))
check("相对定位填了 REFOK 落盲区", c == 2 and "多填的这一栏" in o, str(c))
c, o = run(table(rl(seg=1, mode="绝对定位", ctw=ABS, spd="双字LU每分",
                    gap="100", refok="是")))
check("绝对定位填了 REFOK 是干净的", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1)))
check("干净行不落盲区", "盲区 0 条" in o, o.splitlines()[0])

# ================================================================ 7 不误伤
c, o = run(table(rl(seg=1, refok="不适用")))
check("速度填不适用是干净的", c == 0, str(c))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="双字LU每分",
                    gap="100", refok="不适用")))
check("相对定位填不适用是干净的", c == 0, str(c))
c, o = run(table(rl(seg=1, gap="200")))
check("间隔大于建议值干净", c == 0, str(c))
c, o = run(table(rl(seg=1, gap="50")))
check("间隔正好 50 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, mode="相对定位", ctw=REL, spd="双字LU每分",
                    gap="100")))
check("间隔正好 100 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, buf="&VB6100")))
check("换个 V 区缓冲区干净", c == 0, str(c))
c, o = run(table(rl(seg=1, ctw="41E-41F")))
check("不带 16# 也干净", c == 0, str(c))
c, o = run(table(rl(seg=1, ctw="16#41E，16#41F")))
check("逗号分隔也干净", c == 0, str(c))
c, o = run(table(rl(seg=1, sub="每个轴一份")))
check("每个轴一份干净", c == 0, str(c))
c, o = run(table(rl(seg=1, trig="脉冲")))
check("脉冲触发干净", c == 0, str(c))
c, o = run(table(rl(seg=1, baud="一致")))
check("速率一致干净", c == 0, str(c))

# ================================================================ 8 输出
c, o = run(table(rl(seg=1, sub="多轴共用"), rl(seg=2, buf="VB6000")))
check("有问题退 1", c == 1)
check("先说核对行数", o.splitlines()[0].startswith("核对 2 行"))
check("问题按行号排序", o.find("第 1 行") < o.find("第 2 行"))
c, o = run(table(rl(seg=1, gap="20")))
check("输出里有 WARN", "[WARN]" in o)
check("输出里没有粗体", "**" not in o)
c, o = run(table(rl(seg=1, gap="20"), rl(seg=2, mode="不确定")))
check("盲区段标题写明不是通过", "不是通过" in o, o.splitlines()[:3])
c, o = run(table(rl(seg=1, mode="不确定")))
check("只有盲区时退 2", c == 2)
check("只有盲区时没有问题段", "问题：" not in o)
c, o = run(table(rl(seg=1, gap="20"), rl(seg=2, mode="不确定")))
check("有问题又有盲区时两段都打", "问题：" in o and "盲区（不是通过" in o)

c, o = run(table(rl(seg=1, gap="20")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 10)
check("--json 有 codes", len(data["codes"]) == 10)
check("--json 里 VM7 是 WARN", data["codes"]["VM7"] == "WARN",
      str(data["codes"]))
check("--json 里其余是 ERROR",
      all(v == "ERROR" for k, v in data["codes"].items() if k != "VM7"))
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "V90 Modbus Library" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提三种控制", "三种控制与它们的控制字序列" in o)
check("map 提四道坎", "四道坎" in o)
check("map 列三套序列",
      all("16#" + c0 in o for c0 in ("41E", "40E", "240F", "46F")))
check("map 提 SON_OFF1", "SON_OFF1" in o)
check("map 提 REFOK 那句", "一定要在寻参成功后" in o)
check("map 提 SpeedSet 两种类型", "Real" in o and "Dint" in o)
check("map 提建议间隔", "50 字节" in o and "100 字节" in o)
check("map 提不能多轴共用一个", "不能多个轴使用一个子程序" in o)
check("map 列十条码", all(cc in o for cc in vm.CHECK_CODES))
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有四段", "第一段" in o and "第四段" in o)
check("paths 提典型误判", "典型误判" in o)
check("paths 提 &VB6000 那一串", "&VB6000/6050/6100" in o)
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
check("demo 十二条盲区", "盲区 12 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十条码", codes(o2) == set(vm.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])

# ================================================================ 10 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = vm.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = vm.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = vm.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "控制模式" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join([
    "段号,轴名,控制方式,40100,SpeedSet,子程序份数,COM_Buf,间隔,COM_EN,"
    "REFOK,波特率一致,判断,备注",
    "1,Axis_1,速度,16#41E→16#41F,实数百分比,每轴一份,&VB6000,50,上升沿,"
    "不适用,是,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = vm.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "v90_modbus_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "v90-modbus-lib.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提页号", "materialaggregation_140" in DOC)
check("参考页引「不能多个轴使用一个子程序」",
      "不能多个轴使用一个子程序" in DOC)
check("参考页引「一定要在寻参成功后」",
      "一定要在寻参成功后" in DOC)
check("参考页引「格式必须为 &VB」", "格式必须为 &VB" in DOC)
check("参考页引「要与V90中的设置一致」",
      "要与V90中的设置一致" in DOC)
check("参考页记下速度模式 50 字节", "间隔50" in DOC)
check("参考页记下位置模式 100 字节", "间隔100" in DOC)
check("参考页与 v90-abs 对照", "v90-abs.md" in DOC)
check("参考页与 epos 对照", "epos.md" in DOC)
check("参考页明写只有 VM7 是 WARN", "只有 VM7 是 WARN" in DOC)
check("参考页记下 16#240F 是找参考点", "16#240F" in DOC)
check("参考页记下 SpeedSet 两种类型", "SpeedSet" in DOC)
check("十个码全部被测试命中过",
      set(vm.CHECK_CODES) <= SEEN,
      str(sorted(set(vm.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
