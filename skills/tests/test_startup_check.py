#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_startup_check.py —— 上电不运行核对的回归（纯离线）。

钉十类事：

1. 常量：三种模式、两种实际模式、三种期望、三种是否、八条码且只有 SU6 是 WARN、
   九条 BOUNDARY、十二列别名、官方列的四个 STOP 来源。
2. 解析：启动模式（`上一次运行模式` 要认成 LAST 而不是 RUN、`STOP（默认没改）` 认成
   STOP）、上电后实际模式（不认 LAST）、是/否（`没有勾` 与 `未勾` 都归否）、期望
   （`不需要运行` 归停着）、结论（`不正常` 归有风险）、模块数。
3. 逐码：SU0~SU7 每条单独命中一次，并核对文案引的官方原话。
4. 判定先后：SU0 压全部；SU1 压 SU7；SU3 与 SU4 互不压制但都排在 SU5 之前；
   SU6 是唯一 WARN；结论写正常且有原因才报 SU7。
5. 不误伤：干净的 RUN / STOP / LAST 三种都退 0；`STOP（默认没改）` 干净；
   数量相等不报 SU3；`一致` 填是 不报 SU4；LAST 不做 SU5。
6. 盲区：模式不确定、期望空、历史空、允许缺少硬件空、允许配置错误空。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明。
8. demo 二十五行、二十条问题、五条判不了、八条码全覆盖。
9. 读表：别名表头、gbk、BOM、空对象名兜底。
10. 文档一致、只读。

跑法：python tests/test_startup_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import startup_check as su  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "startup-mode.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "startup_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="suchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "启动模式", "允许缺少硬件", "允许硬件配置错误", "组态模块数",
        "实际模块数", "组态与实际一致", "上电后实际模式", "历史上进过 STOP",
        "期望", "结论", "备注"]
ORDER = ["obj", "mode", "miss", "err", "cfgn", "actn", "match", "actual",
         "hist", "want", "verdict", "note"]

BASE = dict(obj="设备A", mode="RUN", miss="否", err="否", cfgn="3", actn="3",
            match="是", actual="RUN", hist="否", want="上电就运行",
            verdict="正常", note="")


def row(**kw) -> list[str]:
    m = {k: "" for k in ORDER}
    m.update(BASE)
    m.update(kw)
    return [m[k] for k in ORDER]


def csv_text(rows: list[list[str]], header: list[str] | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header if header is not None else COLS)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def write(rows: list[list[str]], header: list[str] | None = None,
          raw: str | None = None) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_text(raw if raw is not None else csv_text(rows, header),
                 encoding="utf-8")
    return p


def run(rows: list[list[str]], header: list[str] | None = None):
    rs, err = su.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = su.check(rs)
    return f, b, ""


def codes(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [f"<load error: {err}>"]
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows: list[list[str]]) -> str:
    f, b, err = run(rows)
    if err:
        return err
    return " | ".join(x["text"] for x in f)


def blinds(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [f"<load error: {err}>"]
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = su.main(args)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("== 1 常量 ==")
check("三种模式加不确定", su.MODES == ("STOP", "RUN", "LAST", "不确定"),
      str(su.MODES))
check("实际模式只有 STOP/RUN/不确定", su.ACTUALS == ("STOP", "RUN", "不确定"),
      str(su.ACTUALS))
check("期望三种", su.WANTS == ("上电就运行", "上电停着", "不确定"), str(su.WANTS))
check("是否三种", su.YN == ("是", "否", "不确定"))
check("结论三种", su.VERDICTS == ("正常", "有风险", "不确定"), str(su.VERDICTS))
check("八个码", len(su.CHECK_CODES) == 8, str(len(su.CHECK_CODES)))
check("码名是 SU0~SU7", su.CHECK_CODES == tuple(f"SU{i}" for i in range(8)),
      str(su.CHECK_CODES))
check("只有 SU6 是 WARN",
      [c for c in su.CHECK_CODES if su.SEVERITY[c] == "WARN"] == ["SU6"],
      str({c: su.SEVERITY[c] for c in su.CHECK_CODES}))
check("其余七条是 ERROR",
      all(su.SEVERITY[c] == "ERROR" for c in su.CHECK_CODES if c != "SU6"))
check("九条 BOUNDARY", len(su.BOUNDARY) == 9, str(len(su.BOUNDARY)))
check("BOUNDARY 不含 markdown 粗体", not any("**" in b for b in su.BOUNDARY))
check("BOUNDARY 不含裸「盲区」", not any("盲区" in b for b in su.BOUNDARY))
check("BOUNDARY 末条是「永远成立」", "永远成立" in su.BOUNDARY[-1])
check("四个 STOP 来源齐全",
      su.STOP_CAUSES == ("信号模块故障", "扫描看门狗超时", "存储卡插入",
                         "上电不稳定事件"), str(su.STOP_CAUSES))
check("码描述齐全", set(su._CODE_DESC) == set(su.CHECK_CODES))
check("码描述非空", all(su._CODE_DESC[c].strip() for c in su.CHECK_CODES))
check("SU1 描述讲默认值", "默认值" in su._CODE_DESC["SU1"])
check("SU2 描述讲不会自恢复", "不会自恢复" in su._CODE_DESC["SU2"])
check("SU6 描述讲带病运行", "带病运行" in su._CODE_DESC["SU6"])
check("列别名含 12 列", set(su.COL_ALIAS) == set(ORDER), str(sorted(su.COL_ALIAS)))
check("obj 别名含设备", "设备" in su.COL_ALIAS["obj"])
check("mode 别名含启动模式", "启动模式" in su.COL_ALIAS["mode"])
check("miss 别名含允许缺少硬件", "允许缺少硬件" in su.COL_ALIAS["miss"])
check("err 别名含允许硬件配置错误",
      "允许硬件配置错误" in su.COL_ALIAS["err"])
check("hist 别名含进过 STOP", "进过 STOP" in su.COL_ALIAS["hist"])
check("严重度顺序表有三种", set(su.SEVERITY_ORDER) == {"ERROR", "WARN", "INFO"})

# ================================================================ 2 解析
print("== 2 解析：启动模式 ==")
for t, want in [("STOP", "STOP"), ("stop", "STOP"), ("停止", "STOP"),
                ("RUN", "RUN"), ("run", "RUN"), ("运行", "RUN"),
                ("LAST", "LAST"), ("last", "LAST"), ("上次", "LAST"),
                ("上一次运行模式", "LAST"), ("不确定", "不确定")]:
    got, err = su.parse_mode(t)
    check(f"启动模式「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = su.parse_mode("上一次运行模式")
check("「上一次运行模式」不会被判成 RUN", got == "LAST", str(got))
got, _ = su.parse_mode("STOP（默认没改）")
check("带括号说明也认 STOP", got == "STOP", str(got))
for t in ("自动", "手动", "MODE", ""):
    got, err = su.parse_mode(t)
    check(f"启动模式「{t}」认不出", got is None and err is not None, f"{got}")
got, err = su.parse_mode("")
check("启动模式空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：上电后实际模式 ==")
got, _ = su.parse_actual("STOP")
check("实际 STOP", got == "STOP")
got, _ = su.parse_actual("停止")
check("实际模式认「停止」", got == "STOP", str(got))
got, _ = su.parse_actual("RUN")
check("实际 RUN", got == "RUN")
got, _ = su.parse_actual("运行")
check("实际模式认「运行」", got == "RUN", str(got))
got, err = su.parse_actual("LAST")
check("实际模式不认 LAST", got is None and "只能是 STOP 或 RUN" in err, str(err))
got, err = su.parse_actual("上一次运行模式")
check("实际模式不认「上一次」（不能被 RUN 吃掉）",
      got is None and err is not None, str(got))
got, err = su.parse_actual("上次")
check("实际模式不认「上次」", got is None and err is not None, str(got))
got, err = su.parse_actual("")
check("实际模式空要报错", got is None and "为空" in err, str(err))
got, _ = su.parse_actual("不确定")
check("实际模式可以是「不确定」", got == "不确定")

print("== 2 解析：是 / 否 ==")
for t, want in [("是", "是"), ("否", "否"), ("Y", "是"), ("N", "否"),
                ("没有勾", "否"), ("未勾", "否"), ("不是", "否"),
                ("勾了", "是"), ("有", "是"), ("不确定", "不确定")]:
    got, err = su.parse_yn(t, "某列")
    check(f"是否「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = su.parse_yn("没有勾", "某列")
check("「没有勾」不会被判成是", got == "否", str(got))
got, _ = su.parse_yn("不是", "某列")
check("「不是」不会被判成是", got == "否", str(got))
got, err = su.parse_yn("", "允许缺少硬件")
check("是/否 空要报错", got is None and "为空" in err, str(err))
check("是/否 空的文案带列名", "允许缺少硬件" in err, str(err))
got, err = su.parse_yn("大概", "某列")
check("是/否 认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：期望 ==")
for t, want in [("上电就运行", "上电就运行"), ("运行", "上电就运行"),
                ("上电停着", "上电停着"), ("停着", "上电停着"),
                ("不需要运行", "上电停着"), ("不确定", "不确定")]:
    got, err = su.parse_want(t)
    check(f"期望「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = su.parse_want("不需要运行")
check("「不需要运行」归停着而不是运行", got == "上电停着", str(got))
got, err = su.parse_want("")
check("期望空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：结论 ==")
for t, want in [("正常", "正常"), ("有风险", "有风险"), ("不正常", "有风险"),
                ("有问题", "有风险"), ("异常", "有风险"), ("不确定", "不确定")]:
    got, err = su.parse_verdict(t)
    check(f"结论「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = su.parse_verdict("不正常")
check("「不正常」不会被判成正常", got == "有风险", str(got))
got, _ = su.parse_verdict("不可用")
check("「不可用」这类否定前缀归有风险", got == "有风险", str(got))
got, err = su.parse_verdict("")
check("结论空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：模块数 ==")
got, _ = su.parse_count("3", "组态模块数")
check("3 → 3", got == 3)
got, _ = su.parse_count("0", "组态模块数")
check("0 也认", got == 0)
got, err = su.parse_count("-1", "组态模块数")
check("负数认不出", got is None and err is not None, str(got))
got, err = su.parse_count("三个", "组态模块数")
check("中文数字认不出", got is None and err is not None, str(got))
got, err = su.parse_count("", "组态模块数")
check("模块数空要报错", got is None and "为空" in err, str(err))
check("模块数空文案带列名", "组态模块数" in err, str(err))

# ================================================================ 3 逐码
print("== 3 逐码 ==")
c = codes([row(mode="自动")])
check("SU0 模式认不出", c == ["SU0"], str(c))
c = codes([row(verdict="大概吧")])
check("SU0 结论认不出", c == ["SU0"], str(c))
c = codes([row(mode="")])
check("SU0 模式为空", c == ["SU0"], str(c))
# 逐码测试一律写 verdict="有风险"：BASE 里是「正常」，任一码命中都会连带触发 SU7
c = codes([row(mode="STOP", actual="STOP", want="上电就运行", verdict="有风险")])
check("SU1 STOP 却期望运行", c == ["SU1"], str(c))
c = codes([row(mode="LAST", actual="STOP", hist="是", want="上电就运行",
               verdict="有风险")])
check("SU2 LAST 且历史进过 STOP", c == ["SU2"], str(c))
c = codes([row(mode="STOP", actual="STOP", cfgn="4", actn="3",
               match="不确定", want="上电停着", verdict="有风险")])
check("SU3 数量不符且未允许", c == ["SU3"], str(c))
c = codes([row(mode="STOP", actual="STOP", match="否", err="否",
               want="上电停着", verdict="有风险")])
check("SU4 内容不一致且未允许", c == ["SU4"], str(c))
c = codes([row(mode="RUN", actual="STOP", verdict="有风险")])
check("SU5 实际与设置不符", c == ["SU5"], str(c))
c = codes([row(mode="STOP", actual="RUN", want="上电停着", verdict="有风险")])
check("SU5 反向：设 STOP 却跑起来", c == ["SU5"], str(c))
c = codes([row(mode="RUN", actual="RUN", miss="是", cfgn="4", actn="3",
               match="不确定", verdict="有风险")])
check("SU6 允许缺件带病运行", c == ["SU6"], str(c))
c = codes([row(mode="RUN", actual="RUN", err="是", match="否",
               verdict="有风险")])
check("SU6 允许错配带病运行", c == ["SU6"], str(c))
c = codes([row(mode="STOP", actual="STOP", want="上电就运行", verdict="正常")])
check("SU7 结论正常但有原因", c == ["SU1", "SU7"], str(c))

print("== 3 逐码文案 ==")
t = texts([row(mode="STOP", actual="STOP", want="上电就运行")])
check("SU1 文案讲「默认选项」", "默认选项" in t, t)
check("SU1 文案讲「不是坏了，是没设」", "不是坏了，是没设" in t, t)
t = texts([row(mode="LAST", actual="STOP", hist="是", want="上电就运行")])
check("SU2 文案引「每次上电时 CPU 都会继续进入 STOP 模式」",
      "每次上电时 CPU 都会继续进入 STOP 模式" in t, t)
check("SU2 文案引「必须通过 STEP 7-Micro/WIN SMART 将 CPU 恢复到 RUN 模式」",
      "必须通过 STEP 7-Micro/WIN SMART 将 CPU 恢复到 RUN 模式" in t, t)
check("SU2 文案列出四个来源",
      all(x in t for x in su.STOP_CAUSES), t)
t = texts([row(mode="STOP", actual="STOP", cfgn="4", actn="3",
               match="不确定", want="上电停着")])
check("SU3 文案给出两个数", "4 个" in t and "3 个" in t, t)
check("SU3 文案引「允许缺少硬件」", "允许缺少硬件" in t, t)
t = texts([row(mode="STOP", actual="STOP", match="否", err="否",
               want="上电停着")])
check("SU4 文案引「离散输入模块取代了组态的离散输出模块」",
      "离散输入模块取代了组态的离散输出模块" in t, t)
t = texts([row(mode="RUN", actual="STOP")])
check("SU5 文案讲系统块没进 CPU", "系统块没进 CPU" in t, t)
check("SU5 文案讲被存储卡盖掉", "存储卡" in t, t)
t = texts([row(mode="RUN", actual="RUN", miss="是", cfgn="4", actn="3",
               match="不确定", verdict="有风险")])
check("SU6 文案讲带病运行", "带病运行" in t, t)
check("SU6 文案讲官方没写通道行为", "没说缺失的通道读什么" in t, t)
t = texts([row(mode="STOP", actual="STOP", want="上电就运行", verdict="正常")])
check("SU7 文案讲结论与原因不符", "结论写的是「正常」" in t, t)

print("== 3 模式设 RUN 但硬件不满足时补一句 ==")
t = texts([row(mode="RUN", actual="STOP", cfgn="4", actn="3",
               match="不确定")])
check("SU3 在 RUN 模式下补「即使设 RUN 仍会进 STOP」",
      "即使启动模式设的是 RUN" in t, t)
t = texts([row(mode="STOP", actual="STOP", cfgn="4", actn="3",
               match="不确定", want="上电停着")])
check("STOP 模式下不补那句话", "即使启动模式设的是 RUN" not in t, t)

# ================================================================ 4 判定先后
print("== 4 判定先后 ==")
c = codes([row(mode="自动", verdict="正常")])
check("SU0 压全部", c == ["SU0"], str(c))
c = codes([row(mode="STOP", actual="STOP", want="上电就运行", verdict="正常")])
check("SU1 在 SU7 之前", c == ["SU1", "SU7"], str(c))
c = codes([row(mode="LAST", actual="STOP", hist="是", want="上电就运行",
               verdict="正常")])
check("SU2 在 SU7 之前", c == ["SU2", "SU7"], str(c))
c = codes([row(mode="RUN", actual="STOP", cfgn="4", actn="3", match="否",
               verdict="有风险")])
check("SU3 与 SU4 都报且 SU3 在前", c == ["SU3", "SU4", "SU5"], str(c))
# SU4 要 err="否" 才触发（err="是" 就是允许了，SU4 不报）；SU6 用 miss="是" 走缺件分支
c = codes([row(mode="RUN", actual="RUN", miss="是", cfgn="4", actn="3",
               match="否", err="否", verdict="有风险")])
check("SU6 排在 SU4 之后", c == ["SU4", "SU6"], str(c))
c = codes([row(mode="RUN", actual="RUN", miss="是", cfgn="4", actn="3",
               match="不确定", verdict="正常")])
check("SU6 是 WARN，SU7 仍会因它触发", c == ["SU6", "SU7"], str(c))
f, b, err = run([row(mode="RUN", actual="RUN", miss="是", cfgn="4", actn="3",
                     match="不确定", verdict="正常")])
check("SU6 的严重度是 WARN",
      [x["severity"] for x in f if x["code"] == "SU6"] == ["WARN"],
      str([(x["code"], x["severity"]) for x in f]))

# ================================================================ 5 不误伤
print("== 5 不误伤 ==")
clean = [
    row(),
    row(obj="设备B", mode="STOP", actual="STOP", want="上电停着"),
    row(obj="设备C", mode="LAST", actual="RUN", hist="否"),
    row(obj="设备D", mode="STOP（默认没改）", actual="STOP", want="上电停着"),
    row(obj="设备E", mode="RUN", actual="RUN", cfgn="0", actn="0"),
    row(obj="设备F", mode="RUN", actual="RUN", miss="是", err="是"),
]
f, b, err = run(clean)
check("六行干净的都没问题", f == [], str(f))
check("六行干净的都没判不了", b == [], str(b))
c = codes([row(mode="STOP", actual="STOP", cfgn="3", actn="3",
               want="上电停着")])
check("数量相等不报 SU3", c == [], str(c))
c = codes([row(mode="STOP", actual="STOP", match="是", err="否",
               want="上电停着")])
check("一致填是不报 SU4", c == [], str(c))
c = codes([row(mode="LAST", actual="STOP", hist="否")])
check("LAST 不做 SU5", c == [], str(c))
c = codes([row(mode="LAST", actual="RUN", hist="否")])
check("LAST 实际是 RUN 也不报 SU5", c == [], str(c))
c = codes([row(mode="RUN", actual="不确定")])
check("实际模式填不确定不报 SU5", c == [], str(c))
c = codes([row(mode="RUN", actual="RUN", cfgn="3", actn="4", match="否",
               err="否", verdict="有风险")])
check("实际模块比组态多不报 SU3（只判多出组态的情况）", c == ["SU4"], str(c))
c = codes([row(mode="RUN", actual="RUN", verdict="有风险")])
check("结论有风险但没原因，不报任何码", c == [], str(c))
c = codes([row(mode="STOP", actual="STOP", want="不确定")])
check("期望填不确定不报 SU1", c == [], str(c))

# ================================================================ 6 盲区
print("== 6 盲区 ==")
b = blinds([row(mode="不确定")])
check("模式不确定进判不了", len(b) == 1 and "不确定" in b[0], str(b))
b = blinds([row(mode="STOP", actual="STOP", want="")])
check("期望空进判不了", len(b) == 1 and "期望为空" in b[0], str(b))
b = blinds([row(mode="LAST", actual="STOP", hist="")])
check("历史空进判不了", len(b) == 1 and "历史上进过 STOP" in b[0], str(b))
b = blinds([row(mode="STOP", actual="STOP", cfgn="4", actn="3",
                match="不确定", want="上电停着", miss="")])
check("允许缺少硬件空进判不了", len(b) == 1 and "允许缺少硬件" in b[0], str(b))
b = blinds([row(mode="STOP", actual="STOP", match="否", err="",
                want="上电停着")])
check("允许配置错误空进判不了", len(b) == 1 and "允许硬件配置错误" in b[0], str(b))
b = blinds([row(mode="RUN", actual="LAST")])
check("实际模式填 LAST 进判不了", len(b) == 1 and "只能是 STOP 或 RUN" in b[0],
      str(b))
b = blinds([row(mode="RUN", actual="RUN", cfgn="", actn="3")])
check("组态模块数空不进判不了（不涉及比较）", b == [], str(b))
b = blinds([row(mode="STOP", actual="STOP", want="上电停着")])
check("干净行没有判不了", b == [], str(b))

# ================================================================ 7 输出
print("== 7 输出与退出码 ==")
p = write([row()])
code, out = run_main(["check", str(p)])
check("干净表退 0", code == 0, str(code))
check("干净表给出「这条链是通的」", "这条链是通的" in out, out[-80:])
p = write([row(mode="不确定")])
code, out = run_main(["check", str(p)])
check("只有判不了的退 2", code == 2, str(code))
check("判不了时文案说「不是通过」", "不是通过" in out, out[-120:])
p = write([row(mode="STOP", actual="STOP", want="上电就运行")])
code, out = run_main(["check", str(p)])
check("有问题退 1", code == 1, str(code))
code, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", code == 3, str(code))
check("文件不存在有提示", "不存在" in out, out)
p = write([["设备A", "RUN"]], header=["设备", "启动模式"])
code, out = run_main(["check", str(p)])
check("表头缺列退 3", code == 3, str(code))
check("表头缺列点名「结论」", "结论" in out, out)
p = write([], raw="")
code, out = run_main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
p = write([], raw="设备,启动模式,结论\n")
code, out = run_main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
p = write([row(mode="STOP", actual="STOP", want="上电就运行")])
code, out = run_main(["check", str(p), "--json"])
data = json.loads(out)
check("--json 可解析", isinstance(data, dict))
check("--json 带 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 带 findings", len(data["findings"]) == 2, str(data["findings"]))
check("--json 带 blind", data["blind"] == [])
check("--json 带 boundary", len(data["boundary"]) == 9)
check("--json 带 codes", set(data["codes"]) == set(su.CHECK_CODES))
check("--json 的 finding 有四个键",
      set(data["findings"][0]) == {"code", "where", "text", "severity"},
      str(data["findings"][0]))
p = write([row(mode="STOP", actual="STOP", want="上电就运行")])
code, out = run_main(["check", str(p), "--map"])
check("--map 前置说明", "八条码" in out, out[:120])
check("--map 之后还有核对结果", "核对 1 行" in out, out[-200:])
code, out = run_main(["map"])
check("map 子命令退 0", code == 0)
check("map 讲默认是 STOP", "默认选项" in out, out[:600])
check("map 列出四个 STOP 来源", all(x in out for x in su.STOP_CAUSES))
check("map 列出八条码", all(f"{c} [" in out for c in su.CHECK_CODES))
check("map 给出判定先后", "SU0 -> SU1 -> SU2 -> SU3" in out, out[-500:])
code, out = run_main(["paths"])
check("paths 子命令退 0", code == 0)
check("paths 首行就写五步", "五步" in out.splitlines()[0], out.splitlines()[0])
check("paths 讲最后一步是看实际", "五、看实际" in out, out)
check("paths 末步落到「系统块没进 CPU」",
      "说明这份系统块没进 CPU" in out, out)

# ================================================================ 8 demo
print("== 8 demo ==")
code, out = run_main(["demo"])
check("demo 退 0", code == 0)
lines = [l for l in out.strip().splitlines() if l.strip()]
check("demo 有表头加 25 行", len(lines) == 26, str(len(lines)))
check("demo 表头与 COLS 一致", lines[0] == ",".join(COLS), lines[0])
p = write([], raw=out)
rs, err = su.load_rows(p)
check("demo 能被自己读回", err == "" and len(rs) == 25, f"{err} / {len(rs)}")
f, b = su.check(rs)
check("demo 二十条问题", len(f) == 20, str(len(f)))
check("demo 五条判不了", len(b) == 5, str(len(b)))
check("demo 覆盖全部八个码", {x["code"] for x in f} == set(su.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, str(code))
check("demo 首行汇总对得上",
      "核对 25 行，问题 20 条，没查出问题但判不了 5 条" in out,
      out.splitlines()[0])
for c in su.CHECK_CODES:
    check(f"demo 里 {c} 至少一条", any(x["code"] == c for x in f))
check("demo 每行都有备注", all(r.get("note") for r in rs), "")
check("demo 前三行是干净行，结论写正常",
      all(su.parse_verdict(r.get("verdict"))[0] == "正常" for r in rs[:3]),
      str([r.get("verdict") for r in rs[:3]]))
check("demo 每行都是十二列",
      all(len([k for k in r if not k.startswith("_")]) == 12 for r in rs), "")
check("demo 只有 SU6 是 WARN",
      {x["code"] for x in f if x["severity"] == "WARN"} == {"SU6"},
      str({x["code"] for x in f if x["severity"] == "WARN"}))

# ================================================================ 9 读表
print("== 9 读表 ==")
p = write([row()], header=["设备", "模式", "缺少硬件", "硬件配置错误", "组态数",
                           "实际数", "是否一致", "实际模式", "进过 STOP",
                           "现场期望", "判断", ""])
rs, err = su.load_rows(p)
check("别名表头也能读", err == "" and len(rs) == 1, err)
p = TMP / "gbk.csv"
p.write_bytes("设备,启动模式,结论\n设备A,RUN,正常\n".encode("gbk"))
rs, err = su.load_rows(p)
check("GBK 编码也能读", err == "" and len(rs) == 1, err)
p = TMP / "bom.csv"
p.write_bytes("\ufeff设备,启动模式,结论\n设备A,RUN,正常\n".encode("utf-8"))
rs, err = su.load_rows(p)
check("带 BOM 也能读", err == "" and len(rs) == 1, err)
p = write([["", "RUN", "正常"]], header=["设备", "启动模式", "结论"])
rs, _ = su.load_rows(p)
check("设备名为空时用行号兜底", rs[0]["_obj"] == "1", rs[0]["_obj"])

# ================================================================ 10 文档 / 只读
print("== 10 文档一致、只读 ==")
check("文档提官方页 403", "materialaggregation_403" in DOC)
check("文档引「默认选项」", "默认选项" in DOC)
check("文档引 RUN 的正确选择", "RUN 启动模式选项是正确选择" in DOC)
check("文档引四个 STOP 来源", all(x in DOC for x in su.STOP_CAUSES))
check("文档引「每次上电时 CPU 都会继续进入 STOP 模式」",
      "每次上电时 CPU 都会继续进入 STOP 模式" in DOC)
check("文档引「必须通过 STEP 7-Micro/WIN SMART 将 CPU 恢复到 RUN 模式」",
      "必须通过 STEP 7-Micro/WIN SMART 将 CPU 恢复到 RUN 模式" in DOC)
check("文档引「允许缺少硬件」", "允许缺少硬件" in DOC)
check("文档引「允许硬件配置错误」", "允许硬件配置错误" in DOC)
check("文档引 DI 取代 DO 的例子", "离散输入模块取代了组态的离散输出模块" in DOC)
check("文档引「任一禁止条件为真」", "任一禁止条件为真" in DOC)
check("文档列八条码", all(f"| {c} |" in DOC for c in su.CHECK_CODES))
check("文档写判定先后", "SU0 → SU1 → SU2 → SU3" in DOC)
check("文档明写只有 SU6 是 WARN", "只有 SU6 是 WARN" in DOC)
check("文档与 dio-cfg 划界", "dio-cfg.md" in DOC)
check("文档与 memcard 划界", "memcard.md" in DOC)
check("文档与 scan-check 划界", "scan-check.md" in DOC)
check("文档与 hw-diag 划界", "hw-diag.md" in DOC)
check("文档写不判什么", "不判什么" in DOC)
check("文档标出 inferred 的一处", "inferred" in DOC)
check("文档九节以上", DOC.count("\n## ") >= 9, str(DOC.count("\n## ")))
check("文档没有裸 TODO", "TODO" not in DOC)

check("源码不启动进程", "subprocess" not in SRC)
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC)
check("源码不联网", "urllib" not in SRC and "requests" not in SRC)
src_bytes = (ROOT / "scripts" / "startup_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
doc_bytes = (ROOT / "references" / "startup-mode.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("八个码全部被测试命中过", set(su.CHECK_CODES) <= SEEN,
      str(sorted(set(su.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
