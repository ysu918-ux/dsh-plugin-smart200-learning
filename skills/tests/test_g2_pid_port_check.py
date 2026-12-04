#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_pid_port_check.py —— G1 到 G2 迁移里 PID 后果核对的回归（纯离线）。

钉十二类事：

1. **常量**：四个源版本、两个可迁版本、三种迁移方式、五种 2.8 处理方式、三种改不改
   向导、四种点没点、三种 ErrorCode、十六与八两个回路上限、七条码与六 ERROR 一 WARN
   的分布、十条 BOUNDARY、十一列别名齐全。
2. **解析**：源版本（`2.8` 先于 `2.7` 判）、迁移方式（`Ctrl+M` 算迁移、`先打开再迁移`
   算迁移）、回路数（`16 路` / `16路PID` / `0` 都认）、2.8 处理方式（`没保存过` 不被
   `保存过` 吃掉、`保存过没改` 不被 `改过` 吃掉、`保存过且改过` 认得出）、改不改向导
   （`不改` / `不需要修改` 不被 `改` 吃掉）、点没点（`点了否` 不被 `点了` 吃掉、
   `没遇到提示` 单独一支）、ErrorCode（`没补` 不被 `补了` 吃掉、`不需要` 算没补）、
   结论、布尔与留空。
3. **逐码**：PD0~PD6 每条单独命中一次，并核对文案引的官方原话。
4. **PD2 与 PD3 分开**：低于 V2.8 超 8 路报 PD2；超 16 路报 PD3（源与期望两侧各一次）。
5. **PD4 与 PD5 按操作顺序**：要改向导没点「是」报 PD4；点了「是」没补地址报 PD5；
   三步都做了干净；官方只写了低版本那一条，V2.8 建的同样操作只落盲区。
6. **判定顺序** PD0 → PD1 → PD2 → PD3 → PD4 → PD5 → PD6，一行只报第一处
   （PD1 压 PD4、PD2 压 PD3、PD3 压 PD4、PD4 压 PD5、PD5 压 PD6、PD6 压盲区）。
7. **盲区**：没填源版本 / 方式 / 回路数 / 期望回路数 / 改不改向导 / 点没点 / ErrorCode /
   结论，填「不确定」，V3.0 工程（官方没写），「打开」这条路（官方没写），2.8 里改过
   向导（官方只写未改过），以及四种自相矛盾（V2.7 却填不适用、要改却说没遇到提示、
   不改却点了「是」、没点却补了地址）。
8. **没有 PID 不追问**：回路数与期望都是 0 时，不问改不改向导、不问点没点、不问
   ErrorCode，干净表退 0。
9. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前（WARN 行放前面验）、
   行号按数字排、`--json` 与 `--map` 可用。
10. **demo 34 行**覆盖全部七个码并有十九条盲区；`paths` 打出四条分支与三步操作。
11. **读表**、**文档一致**、**只读**。

跑法：python tests/test_g2_pid_port_check.py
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

import g2_pid_port_check as pd_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-pid-port.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_pid_port_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="pdchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "工程创建版本", "迁移方式", "源工程 PID 回路数",
        "低版本工程在 2.8 里怎么处理过", "迁移后要不要改 PID 向导",
        "迁移后点没点「是」更新引脚", "ErrorCode 补没补一个字节的地址",
        "期望迁移后 PID 回路数", "结论", "备注"]
ORDER = ["seg", "src", "method", "loops", "handled", "reedit", "clicked",
         "errcode", "wantloops", "verdict", "note"]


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
            code = pd_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(PD\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = pd_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", src="V2.8", method="迁移", loops="4", handled="不适用",
            reedit="不改", clicked="", errcode="", wantloops="4",
            verdict="正常", note="")

# 官方唯一写了后果的那一支：V2.7 及更早 + 在 2.8 保存过 + 没改过向导
LOW = dict(src="V2.7 及更早", handled="保存过没改")


def r(*args: str, **kw):
    """一条移植行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


def rl(*args: str, **kw):
    """低版本那一支的移植行（V2.7 及更早 + 在 2.8 保存过没改）。"""
    m = dict(BASE)
    m.update(LOW)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四个源版本加不确定",
      pd_chk.SRC_VERSIONS == ("V2.7 及更早", "V2.8", "V3.0", "不确定"),
      str(pd_chk.SRC_VERSIONS))
check("可迁版本是 V2.8 与 V3.0",
      pd_chk.MIGRATABLE_FROM == ("V2.8", "V3.0"), str(pd_chk.MIGRATABLE_FROM))
check("官方只写了 V2.8 这一档",
      pd_chk.PID_DOCUMENTED_SRC == "V2.8", pd_chk.PID_DOCUMENTED_SRC)
check("三种迁移方式", pd_chk.METHODS == ("迁移", "打开", "不确定"),
      str(pd_chk.METHODS))
check("2.8 处理方式五档",
      pd_chk.HANDLED28 == ("保存过没改", "保存过且改过", "没保存过", "不适用",
                           "不确定"), str(pd_chk.HANDLED28))
check("改不改向导三档", pd_chk.REEDITS == ("要改", "不改", "不确定"),
      str(pd_chk.REEDITS))
check("点没点四档",
      pd_chk.CLICKEDS == ("点了", "没点", "没遇到提示", "不确定"),
      str(pd_chk.CLICKEDS))
check("ErrorCode 三档", pd_chk.ERRCODES == ("补了", "没补", "不知道"),
      str(pd_chk.ERRCODES))
check("目标上限是 16", pd_chk.MAX_LOOPS == 16, str(pd_chk.MAX_LOOPS))
check("老版本上限是 8", pd_chk.OLD_MAX_LOOPS == 8, str(pd_chk.OLD_MAX_LOOPS))
check("七条码", len(pd_chk.CHECK_CODES) == 7, str(pd_chk.CHECK_CODES))
check("码是 PD0 到 PD6",
      pd_chk.CHECK_CODES == tuple(f"PD{i}" for i in range(7)))
check("PD0 到 PD5 是 ERROR",
      all(pd_chk.SEVERITY[f"PD{i}"] == "ERROR" for i in range(6)))
check("PD6 是 WARN", pd_chk.SEVERITY["PD6"] == "WARN")
check("六条 ERROR 一条 WARN",
      sum(1 for c in pd_chk.CHECK_CODES if pd_chk.SEVERITY[c] == "ERROR") == 6,
      str({c: pd_chk.SEVERITY[c] for c in pd_chk.CHECK_CODES}))
check("每个码都有说明",
      all(c in pd_chk._CODE_DESC for c in pd_chk.CHECK_CODES))
check("说明里没有 markdown 粗体",
      all("**" not in pd_chk._CODE_DESC[c] for c in pd_chk.CHECK_CODES))
check("说明里没有裸「盲区」",
      all("盲区" not in pd_chk._CODE_DESC[c] for c in pd_chk.CHECK_CODES))
check("BOUNDARY 十条", len(pd_chk.BOUNDARY) == 10, str(len(pd_chk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      all("盲区" not in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 说清组态归 pid_check",
      any("pid_check.py" in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 说清 HSC 分工",
      any("g2_hsc_port_check.py" in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 说清「打开」没写",
      any("打开" in b and "没写" in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 说清读不到图",
      any("读不到图" in b for b in pd_chk.BOUNDARY))
check("BOUNDARY 说清干净表退 0",
      any("干净表能退 0" in b for b in pd_chk.BOUNDARY))
check("十一列别名齐全", len(pd_chk.COL_ALIAS) == 11,
      str(len(pd_chk.COL_ALIAS)))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("源版本 V2.8", pd_chk.parse_src("V2.8")[0] == "V2.8")
check("源版本 2.8 不带 V 也认", pd_chk.parse_src("2.8")[0] == "V2.8")
check("源版本 V3.0", pd_chk.parse_src("V3.0")[0] == "V3.0")
check("源版本 V3 单独写算 V3.0", pd_chk.parse_src("V3")[0] == "V3.0")
check("源版本 2.7 算更早", pd_chk.parse_src("V2.7")[0] == "V2.7 及更早")
check("源版本 2.4 算更早", pd_chk.parse_src("2.4")[0] == "V2.7 及更早")
check("源版本「低版本」也算更早", pd_chk.parse_src("低版本")[0] == "V2.7 及更早")
check("源版本不确定", pd_chk.parse_src("不确定")[0] == "不确定")
check("源版本认不出报错", pd_chk.parse_src("XP 时代")[1] is not None)
check("源版本留空返回空", pd_chk.parse_src("") == (None, None))

check("方式「迁移」", pd_chk.parse_method("迁移")[0] == "迁移")
check("方式「打开」", pd_chk.parse_method("打开")[0] == "打开")
check("方式 Ctrl+M 算迁移", pd_chk.parse_method("Ctrl+M")[0] == "迁移")
check("方式 Migrate 算迁移", pd_chk.parse_method("Migrate")[0] == "迁移")
check("先打开再迁移算迁移",
      pd_chk.parse_method("先打开再迁移")[0] == "迁移")
check("方式认不出报错", pd_chk.parse_method("拖进去")[1] is not None)

check("回路数 4", pd_chk.parse_loops("4")[0] == 4)
check("回路数 16 路带单位", pd_chk.parse_loops("16 路")[0] == 16)
check("回路数 16路PID", pd_chk.parse_loops("16路PID")[0] == 16)
check("回路数 4 个回路", pd_chk.parse_loops("4 个回路")[0] == 4)
check("回路数 0 是合法值", pd_chk.parse_loops("0")[0] == 0)
check("回路数「4 个半」认不出", pd_chk.parse_loops("4 个半")[1] is not None)
check("回路数不确定", pd_chk.parse_loops("不确定")[0] == "不确定")
check("回路数「几路」认不出", pd_chk.parse_loops("几路")[1] is not None)
check("回路数留空返回空", pd_chk.parse_loops("") == (None, None))

check("2.8 处理「没保存过」",
      pd_chk.parse_handled28("没保存过")[0] == "没保存过")
check("「没保存过」不被「保存过」吃掉",
      pd_chk.parse_handled28("没保存过")[0] != "保存过没改")
check("2.8 处理「保存过没改」",
      pd_chk.parse_handled28("保存过没改")[0] == "保存过没改")
check("「保存过没改」不被「改过」吃掉",
      pd_chk.parse_handled28("保存过没改")[0] != "保存过且改过")
check("「没改过」算保存过没改",
      pd_chk.parse_handled28("没改过")[0] == "保存过没改")
check("2.8 处理「保存过且改过」",
      pd_chk.parse_handled28("保存过且改过")[0] == "保存过且改过")
check("2.8 处理「没在 2.8 里打开保存」",
      pd_chk.parse_handled28("没在 2.8 里打开保存")[0] == "没保存过")
check("2.8 处理「不适用」",
      pd_chk.parse_handled28("不适用")[0] == "不适用")
check("2.8 处理认不出报错",
      pd_chk.parse_handled28("随便")[1] is not None)

check("改不改「要改」", pd_chk.parse_reedit("要改")[0] == "要改")
check("改不改「不改」不被「改」吃掉",
      pd_chk.parse_reedit("不改")[0] == "不改")
check("「不需要修改」算不改", pd_chk.parse_reedit("不需要修改")[0] == "不改")
check("「要改一下」算要改", pd_chk.parse_reedit("要改一下")[0] == "要改")
check("改不改认不出报错", pd_chk.parse_reedit("看情况")[1] is not None)

check("点没点「点了」", pd_chk.parse_clicked("点了")[0] == "点了")
check("点没点「没点」", pd_chk.parse_clicked("没点")[0] == "没点")
check("「点了否」算没点", pd_chk.parse_clicked("点了否")[0] == "没点")
check("「点了是」算点了", pd_chk.parse_clicked("点了是")[0] == "点了")
check("「没遇到提示」单独一支",
      pd_chk.parse_clicked("没遇到提示")[0] == "没遇到提示")
check("点没点认不出报错", pd_chk.parse_clicked("记不清")[1] is not None)

check("ErrorCode「补了」", pd_chk.parse_errcode("补了")[0] == "补了")
check("ErrorCode「没补」不被「补了」吃掉",
      pd_chk.parse_errcode("没补")[0] == "没补")
check("ErrorCode「不需要」算没补",
      pd_chk.parse_errcode("不需要")[0] == "没补")
check("「没补上」不被「补上」吃掉",
      pd_chk.parse_errcode("没补上")[0] == "没补")
check("ErrorCode「不知道」", pd_chk.parse_errcode("不知道")[0] == "不知道")
check("ErrorCode「不确定」也算不知道",
      pd_chk.parse_errcode("不确定")[0] == "不知道")
check("ErrorCode 认不出报错", pd_chk.parse_errcode("忘了")[1] is not None)

check("结论正常", pd_chk.parse_verdict("正常")[0] == "正常")
check("结论有风险", pd_chk.parse_verdict("有风险")[0] == "有风险")
check("结论认不出报错", pd_chk.parse_verdict("再看看")[1] is not None)
check("布尔「是」", pd_chk.parse_bool("是") is True)
check("布尔「没有」", pd_chk.parse_bool("没有") is False)
check("布尔留空返回 None", pd_chk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r(method="拖进去")
check("PD0 方式认不出", codes(out) == {"PD0"}, out)
check("PD0 指出是哪一列", "迁移方式" in out, out)
code, out = r(loops="几路")
check("PD0 回路数认不出", codes(out) == {"PD0"}, out)
code, out = r(handled="随便")
check("PD0 2.8 处理认不出", codes(out) == {"PD0"}, out)
code, out = r(reedit="看情况")
check("PD0 改不改向导认不出", codes(out) == {"PD0"}, out)
code, out = r(clicked="记不清")
check("PD0 点没点认不出", codes(out) == {"PD0"}, out)
code, out = r(errcode="忘了")
check("PD0 ErrorCode 认不出", codes(out) == {"PD0"}, out)

code, out = rl(handled="没保存过")
check("PD1 源版本太老没保存", codes(out) == {"PD1"}, out)
check("PD1 引官方原话", "需要在 2.8 版 中打开并保存" in out, out)
check("PD1 说清只有两档能迁", "只有使用 STEP 7-Micro/WIN SMART（2.8 版）" in out,
      out)
code, out = r(src="更早的版本", handled="没在 2.8 里打开保存")
check("PD1 另一条写法", codes(out) == {"PD1"}, out)
code, out = rl(handled="保存过没改")
check("PD1 保存过就不报", codes(out) == set(), out)

code, out = rl(loops="12", wantloops="12")
check("PD2 老版本 12 路", codes(out) == {"PD2"}, out)
check("PD2 说清那一代只有 8 路", "只有 8 个回路" in out, out)
check("PD2 给出两种可能", "工程创建版本填错" in out and "回路数填错" in out, out)
code, out = rl(loops="9", wantloops="9")
check("PD2 9 路也报", codes(out) == {"PD2"}, out)
code, out = rl(loops="8", wantloops="8")
check("PD2 8 路不报", codes(out) == set(), out)

code, out = r(wantloops="20")
check("PD3 期望 20 路", codes(out) == {"PD3"}, out)
check("PD3 引官方原话", "支持16路PID控制" in out, out)
code, out = r(loops="20", wantloops="16")
check("PD3 源 20 路也报", codes(out) == {"PD3"}, out)
check("PD3 源那一侧文案不同", "源工程填了 20 路" in out, out)
code, out = r(loops="16", wantloops="16")
check("PD3 正好 16 路不报", codes(out) == set(), out)
code, out = r(method="打开", wantloops="20")
check("PD3 打开这条路也判期望回路数", codes(out) == {"PD3"}, out)
code, out = r(method="打开", loops="20", wantloops="16")
check("PD3 打开这条路也判源回路数", codes(out) == {"PD3"}, out)
code, out = r(method="打开", loops="16", wantloops="16")
check("PD3 打开这条路正好 16 路不报", codes(out) == set(), out)
code, out = r(method="打开", loops="4", wantloops="2")
check("PD6 打开这条路也判", codes(out) == {"PD6"}, out)
code, out = r(method="打开", loops="4", wantloops="4")
check("PD6 打开这条路一致不报", codes(out) == set(), out)

code, out = rl(reedit="要改", clicked="没点")
check("PD4 要改没点", codes(out) == {"PD4"}, out)
check("PD4 引官方提示框原文",
      "该POU包含一个或多个对参数化子例程的无效引用" in out, out)
check("PD4 说清后果", "引脚参数就还是旧的" in out, out)
code, out = rl(reedit="要改", clicked="点了", errcode="补了")
check("PD4 三步都做了不报", codes(out) == set(), out)

code, out = rl(reedit="要改", clicked="点了", errcode="没补")
check("PD5 点了没补地址", codes(out) == {"PD5"}, out)
_pd5 = next((l for l in out.splitlines() if "[ERROR] PD5" in l), "")
check("PD5 引官方原话", "ErrorCode处需要添加一个字节的地址" in _pd5, _pd5)
check("PD5 说清现象", "PID 就是不动作" in out, out)
code, out = rl(reedit="要改", clicked="点了", errcode="不需要")
check("PD5「不需要」也算没补", codes(out) == {"PD5"}, out)

code, out = r(loops="4", wantloops="2")
check("PD6 回路数变少", codes(out) == {"PD6"}, out)
check("PD6 引「功能一样」", "迁移后和之前功能一样" in out, out)
check("PD6 是 WARN", "[WARN] PD6" in out, out)
code, out = r(loops="4", wantloops="6")
check("PD6 回路数变多也报", codes(out) == {"PD6"}, out)
code, out = r(loops="4", wantloops="4")
check("PD6 回路数一致不报", codes(out) == set(), out)

# ---------------------------------------------------------------- 4. 判定顺序
print("--- 4. 判定顺序 ---")
code, out = rl(handled="没保存过", reedit="要改", clicked="没点")
check("PD1 压在 PD4 前面", codes(out) == {"PD1"}, out)
code, out = rl(loops="12", wantloops="20")
check("PD2 压在 PD3 前面", codes(out) == {"PD2"}, out)
code, out = rl(wantloops="20", reedit="要改", clicked="没点")
check("PD3 压在 PD4 前面", codes(out) == {"PD3"}, out)
code, out = rl(reedit="要改", clicked="没点", errcode="没补")
check("PD4 压在 PD5 前面", codes(out) == {"PD4"}, out)
code, out = rl(reedit="要改", clicked="点了", errcode="没补",
              wantloops="2")
check("PD5 压在 PD6 前面", codes(out) == {"PD5"}, out)
code, out = r(loops="4", wantloops="2", verdict="")
check("PD6 压在盲区前面", codes(out) == {"PD6"}, out)
check("PD6 命中时不再落盲区", "盲区（不是通过，是判不了）" not in out, out)
code, out = rl(method="拖进去", handled="没保存过")
check("PD0 压在所有码前面", codes(out) == {"PD0"}, out)

# ---------------------------------------------------------------- 5. 盲区
print("--- 5. 盲区 ---")
code, out = r(src="")
check("没填源版本落盲区", "没填工程创建版本" in out, out)
code, out = r(method="")
check("没填方式落盲区", "没填迁移方式" in out, out)
code, out = r(loops="")
check("没填回路数落盲区", "没填源工程 PID 回路数" in out, out)
code, out = r(wantloops="")
check("没填期望回路数落盲区", "没填期望迁移后回路数" in out, out)
code, out = r(reedit="")
check("没填改不改向导落盲区", "没填迁移后要不要改 PID 向导" in out, out)
code, out = rl(reedit="要改", clicked="")
check("没填点没点落盲区", "没填点没点「是」" in out, out)
code, out = rl(reedit="要改", clicked="点了", errcode="不知道")
check("ErrorCode 填不知道落盲区", "ErrorCode 补没补填了不知道" in out, out)
code, out = r(verdict="")
check("没填结论落盲区", "没填结论" in out, out)
code, out = r(src="V3.0")
check("V3.0 工程落盲区", "官方这一页只写了 V2.8 与 V2.7 及以下两档" in out, out)
check("V3.0 工程不报错", codes(out) == set(), out)
code, out = r(method="打开")
check("「打开」落盲区", "用「打开」迁过去 PID 会变成什么样没写" in out, out)
check("「打开」不报错", codes(out) == set(), out)
code, out = rl(handled="保存过且改过")
check("2.8 里改过向导落盲区",
      "官方只写了「未在 V2.8 版本软件中修改过PID向导」这一条" in out, out)
check("这一支仍把提示框原文带上",
      "该POU包含一个或多个对参数化子例程的无效引用" in out, out)
code, out = rl(handled="保存过且改过", reedit="要改", clicked="没点")
check("2.8 里改过向导的不报 PD4", codes(out) == set(), out)
check("这一支落盲区", "官方只写了「未在 V2.8 版本软件中修改过PID向导」" in out, out)
code, out = rl(handled="不确定")
check("2.8 处理填不确定落盲区", "2.8 里的处理方式填了不确定" in out, out)
code, out = rl(handled="不适用")
check("V2.7 却填不适用落盲区", "两处对不上" in out, out)
code, out = rl(reedit="要改", clicked="没遇到提示")
check("要改却说没遇到提示落盲区", "两处对不上" in out, out)
code, out = r(reedit="不改", clicked="点了")
check("不改却点了是落盲区", "填了不改向导却又点了「是」" in out, out)
code, out = r(src="V2.8", reedit="要改", clicked="没点", errcode="补了")
check("没点却补了地址落盲区", "引脚还没更新就补地址" in out, out)
code, out = r(src="V2.8", reedit="要改")
check("V2.8 建的又要改落盲区",
      "改向导会不会弹「该POU包含一个或多个对参数化子例程的无效引用」" in out, out)
check("V2.8 要改时不报 PD4", codes(out) == set(), out)
code, out = r(src="不确定", method="不确定", loops="不确定",
              wantloops="不确定", reedit="不确定", verdict="不确定")
check("多个不确定都落盲区",
      len([l for l in out.splitlines() if l.strip().startswith("·")]) >= 5, out)
check("盲区时退 2", code == 2, str(code))

# ---------------------------------------------------------------- 6. 没有 PID
print("--- 6. 没有 PID ---")
code, out = r(loops="0", wantloops="0", reedit="", clicked="", errcode="")
check("没有 PID 不追问改不改向导", "没填迁移后要不要改 PID 向导" not in out, out)
check("没有 PID 不追问点没点", "没填点没点「是」" not in out, out)
check("没有 PID 不追问 ErrorCode", "没填 ErrorCode" not in out, out)
check("没有 PID 干净退 0", code == 0, str(code))
code, out = r(loops="0", wantloops="3", reedit="")
check("没有 PID 却期望 3 路报 PD6", codes(out) == {"PD6"}, out)
code, out = r(loops="0", wantloops="0", src="V2.7 及更早", handled="没保存过")
check("没有 PID 也要过版本门槛", codes(out) == {"PD1"}, out)
code, out = r()
check("全填齐不落盲区", "盲区（不是通过，是判不了）" not in out, out)
check("全填齐退 0", code == 0, str(code))

# ---------------------------------------------------------------- 7. 输出
print("--- 7. 输出 ---")
code, out = r()
check("干净表首行说三档计数", "核对 1 行，问题 0 条" in out, out.splitlines()[0])
check("干净表给一句结论", "迁移路径与期待自洽" in out, out)
check("干净表带边界段", "边界：" in out, out)
check("边界段逐条列出", all(b in out for b in pd_chk.BOUNDARY), out)

_mix = table(row(**{**BASE, "seg": "1", "loops": "4", "wantloops": "2"}),
             row(**{**BASE, "seg": "2", "src": "V2.7 及更早",
                    "handled": "没保存过"}))
code, out = run(_mix)
lines = out.splitlines()
first_err = next((i for i, l in enumerate(lines) if "[ERROR]" in l), -1)
first_warn = next((i for i, l in enumerate(lines) if "[WARN]" in l), -1)
check("ERROR 排在 WARN 前面", 0 <= first_err < first_warn,
      f"{first_err} / {first_warn}")

_many = [row(**{**BASE, "seg": str(i), "src": "V2.7 及更早",
                "handled": "没保存过"}) for i in (10, 2, 1)]
code, out = run(table(*_many))
nums = [int(x) for x in re.findall(r"第 (\d+) 行", out)]
check("行号按数字排", nums == sorted(nums), str(nums))

code, out = r("--json", src="V2.7 及更早", handled="没保存过")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", len(data["findings"]) == 1,
      str(len(data["findings"])))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == pd_chk.BOUNDARY)
check("--json 的严重度与常量一致",
      data["codes"] == {c: pd_chk.SEVERITY[c] for c in pd_chk.CHECK_CODES})
check("--json 的码名对得上",
      data["findings"][0]["code"] == "PD1", str(data["findings"][0]))

code, out = r("--map", src="V2.7 及更早", handled="没保存过")
check("--map 先打说明", "四个格子" in out, out[:80])
check("--map 之后仍打结果", "PD1" in out, out)

# ---------------------------------------------------------------- 8. demo 与 map
print("--- 8. demo 与 map ---")
code, out = call("demo")
rows = list(csv.DictReader(io.StringIO(out)))
check("demo 退 0", code == 0, str(code))
check("demo 三十四行", len(rows) == 34, str(len(rows)))
check("demo 十一列", len(rows[0]) == 11, str(len(rows[0])))
check("demo 列名与表头一致", list(rows[0]) == COLS, str(list(rows[0])))

_demo = TMP / "demo.csv"
_demo.write_text(call("demo")[1], encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = pd_chk.main(["check", str(_demo)])
dout = buf.getvalue()
dcodes = codes(dout)
check("demo 覆盖全部七个码",
      dcodes == {f"PD{i}" for i in range(7)}, str(sorted(dcodes)))
check("demo 首行说 34 行", "核对 34 行" in dout, dout.splitlines()[0])
check("demo 有盲区十九条", "盲区 19 条" in dout, dout.splitlines()[0])
check("demo 有问题退 1", dcode == 1, str(dcode))

code, out = call("paths")
check("paths 退 0", code == 0, str(code))
check("paths 说四条分支", "四条分支" in out, out)
check("paths 说 V2.8 建的", "V2.8" in out, out)
check("paths 说老版本没保存迁不了", "迁不了" in out, out)
check("paths 说三步操作", all(k in out for k in
                          ("自动更新引脚参数", "ErrorCode 处需要添加一个字节的地址",
                           "是否更新所有块调用参数")))
check("paths 说 V3.0 没写", "官方这一页没写 V3.0 工程的 PID 后果" in out, out)
check("paths 说 16 路", "16 路" in out, out)
check("paths 说两种输出", "模拟量输出、PWM 输出" in out, out)

code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 列出七条码", all(c in out for c in pd_chk.CHECK_CODES))
check("map 说清四个格子", "四个格子" in out, out)
check("map 说清判定先后",
      "PD0 -> PD1 -> PD2 -> PD3 -> PD4 -> PD5 -> PD6" in out, out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out, out)
check("map 写清只读", "不读工程、不连设备、不改组态" in out, out)
check("map 说清分工", "pid_check.py" in out, out)
check("map 里没有 markdown 粗体", "**" not in out,
      [ln for ln in out.splitlines() if "**" in ln][:3])

# ---------------------------------------------------------------- 9. 读表
print("--- 9. 读表 ---")
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pd_chk.main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
check("空文件说清原因", "没有内容" in buf.getvalue(), buf.getvalue())

p = TMP / "head.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pd_chk.main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
check("只有表头说清原因", "没有数据行" in buf.getvalue(), buf.getvalue())

p = TMP / "miss.csv"
p.write_text("段号,备注\n1,x\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pd_chk.main(["check", str(p)])
check("缺列退 3", code == 3, str(code))
check("缺列点名中文列名", "源工程 PID 回路数" in buf.getvalue(), buf.getvalue())
check("缺列指路 map", "map" in buf.getvalue(), buf.getvalue())

code, out = run(table(row(**BASE)), enc="gbk")
check("gbk 也能读", code == 0, out)
code, out = run("\ufeff" + table(row(**BASE)))
check("BOM 也能读", code == 0, out)

_alt = ["1", "2.8", "迁移", "4", "不适用", "不改", "", "", "4", "正常", ""]
p = TMP / "alt.csv"
p.write_text("序号,源版本,怎么迁,回路数,2.8 处理,改不改向导,点了吗,"
             "ErrorCode,期望回路数,判断,补充\n" + ",".join(_alt) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pd_chk.main(["check", str(p)])
check("别名列名也认", code == 0, buf.getvalue())

code, out = run(table(row(**{**BASE, "seg": ""})))
check("段号留空按行号算", code == 0, out)

p = TMP / "nofile.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pd_chk.main(["check", str(p)])
check("文件不存在退 3", code == 3, str(code))

# ---------------------------------------------------------------- 10. 文档
print("--- 10. 文档 ---")
heads = re.findall(r"^## (.+)$", DOC, re.M)
check("十个二级标题", len(heads) == 10, str(heads))
check("第一节是这一层管什么", "这一层管什么" in heads[0], heads[0])
check("有一节讲四个格子", any("四个格子" in h for h in heads), str(heads))
check("有一节讲版本门槛", any("版本门槛" in h for h in heads), str(heads))
check("有一节讲改向导", any("改向导" in h for h in heads), str(heads))
check("有一节讲为什么判不了", any("判不了" in h for h in heads), str(heads))
check("有一节讲能力上限", any("能力上限" in h for h in heads), str(heads))
check("有一节讲与 HSC 的分工", any("HSC" in h for h in heads), str(heads))
check("有一节列七条码", any("PD 七条" in h for h in heads), str(heads))
check("有一节讲判定先后", any("判定先后" in h for h in heads), str(heads))
check("最后一节讲不判什么", "不判什么" in heads[-1], heads[-1])

check("文档里的码表七行",
      len(re.findall(r"^\| PD\d \|", DOC, re.M)) == 7,
      str(re.findall(r"^\| (PD\d) \|", DOC, re.M)))
for c in pd_chk.CHECK_CODES:
    m = re.search(rf"^\| {c} \| (\w+) \|", DOC, re.M)
    check(f"文档里 {c} 的级别与常量一致",
          m is not None and m.group(1) == pd_chk.SEVERITY[c],
          m.group(1) if m else "缺行")

for quote in ("支持16路PID控制", "模拟量输出及PWM输出",
              "只有使用 STEP 7-Micro/WIN SMART（2.8 版）",
              "需要在 2.8 版 中打开并保存",
              "该POU包含一个或多个对参数化子例程的无效引用",
              "是否更新所有块调用参数？",
              "点击『是』会自动更新引脚参数",
              "ErrorCode处需要添加一个字节的地址",
              "迁移后PID功能和V2.8版本一样，下载后可以直接使用",
              "未在V2.8版本软件中修改过PID向导",
              "只有「迁移」这一条路"):
    check(f"文档引了官方原话：{quote[:12]}", quote in DOC, quote)

check("文档写清判定顺序",
      "PD0 → PD1 → PD2 → PD3 → PD4 → PD5 → PD6" in DOC)
check("文档写清退出码 2 不是通过", "退出码 2 不是通过" in DOC)
check("文档写清 PID 页编号", "materialaggregation_5486" in DOC)
check("文档写清老版本 8 路上限的出处", "materialaggregation_465" in DOC)
check("文档写清与 HSC 的分工", "g2_hsc_port_check.py" in DOC)
check("文档写清 PD 与 P 前缀不冲突", "PD3` 不会被当成 `P3" in DOC, DOC[:200])
check("文档记下原文订正", "是狗" in DOC and "订正" in DOC)
check("文档是 CRLF",
      (ROOT / "references" / "g2-pid-port.md").read_bytes().count(b"\r\n") > 100)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-pid-port.md").read_bytes().count(b"\n")
      - (ROOT / "references" / "g2-pid-port.md").read_bytes().count(b"\r\n")
      == 0)

# ---------------------------------------------------------------- 11. 只读
print("--- 11. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "subprocess" not in SRC and "os.system" not in SRC)
check("不读工程文件", ".smart" not in SRC.replace(".smart200", ""))
check("源码是纯 LF",
      (ROOT / "scripts" / "g2_pid_port_check.py").read_bytes().count(b"\r\n")
      == 0)
check("没有第三方依赖",
      all(x not in SRC for x in ("import pandas", "import numpy",
                                 "import openpyxl")))

# ---------------------------------------------------------------- 汇总
print()
check("七个码全部被测试命中过",
      SEEN == {f"PD{i}" for i in range(7)}, str(sorted(SEEN)))
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
