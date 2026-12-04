#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pid_autotune_check.py —— PID 自整定核对的回归（纯离线）。

钉十类事：

1. 常量：三种来源、三种模式、三种状态、四种位置、五种响应档、三种期望、
   四种落地、十条码且只有 AU8 是 WARN、十条 BOUNDARY、十三列别名、8 路与 1:4。
2. 解析：来源（`向导生成的子程序` 要认成向导）、模式、状态（`不稳定` 不能判成稳定）、
   位置（`接近上限` 不能判成中心）、响应（`非常慢` 不能判成慢）、完成位（`未完成` 归 0）、
   是/否（`没有改` 与 `未改` 都归否）、落地（`只更新未下载` 不能归「都没做」）、
   期望（`不允许超调` 不能归「允许少量超调」）、回路号。
3. 逐码：AU0~AU9 每条单独命中一次，并核对文案引的官方原话。
4. 判定先后：AU0 压全部；AU3 与 AU7 互斥（完成位=1 就不判落地）；
   AU8 是唯一 WARN；AU9 是对账、必须最后。
5. 不误伤：干净的四种档位组合都退 0；`还没整定` 不报 AU7；
   `中` 配「允许少量超调」不报 AU8；`慢` 配「不允许超调」不报 AU8。
6. 盲区：来源、状态、位置、完成位、改设定值、落地、期望七处不确定。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、`calc` 四个分支。
8. demo 二十八行、二十三条问题、四条判不了、十条码全覆盖。
9. 读表：别名表头、gbk、BOM、空对象名兜底。
10. 文档一致、只读。

跑法：python tests/test_pid_autotune_check.py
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

import pid_autotune_check as au  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "pid-autotune.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "pid_autotune_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="auchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "回路号", "PID来源", "回路模式", "整定前状态", "输出位置",
        "动态响应", "完成位ARES", "整定中改过设定值", "整定后做了什么",
        "期望效果", "结论", "备注"]
ORDER = ["obj", "loop", "src", "mode", "state", "pos", "resp", "ares",
         "spchg", "applied", "want", "verdict", "note"]

BASE = dict(obj="设备A", loop="1", src="向导", mode="自动", state="稳定",
            pos="中心附近", resp="中", ares="0", spchg="否",
            applied="已更新并下载", want="允许少量超调",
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
    rs, err = au.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = au.check(rs)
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
        code = au.main(args)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("== 1 常量 ==")
check("来源四种", au.SRCS == ("向导", "指令块", "手写", "不确定"), str(au.SRCS))
check("模式三种", au.MODES == ("自动", "手动", "不确定"), str(au.MODES))
check("状态三种", au.STATES == ("稳定", "不稳定", "不确定"), str(au.STATES))
check("位置四种",
      au.POSITIONS == ("中心附近", "接近上限", "接近下限", "不确定"),
      str(au.POSITIONS))
check("响应五档",
      au.RESPS == ("快", "中", "慢", "非常慢", "不确定"), str(au.RESPS))
check("期望三种加不确定",
      au.WANTS == ("越快越好", "允许少量超调", "不允许超调", "不确定"),
      str(au.WANTS))
check("落地四种加不确定",
      au.APPLIED == ("已更新并下载", "只更新未下载", "都没做", "还没整定", "不确定"),
      str(au.APPLIED))
check("结论三种", au.VERDICTS == ("正常", "有风险", "不确定"), str(au.VERDICTS))
check("十个码", len(au.CHECK_CODES) == 10, str(len(au.CHECK_CODES)))
check("码名是 AU0~AU9", au.CHECK_CODES == tuple(f"AU{i}" for i in range(10)),
      str(au.CHECK_CODES))
check("只有 AU8 是 WARN",
      [c for c in au.CHECK_CODES if au.SEVERITY[c] == "WARN"] == ["AU8"],
      str({c: au.SEVERITY[c] for c in au.CHECK_CODES}))
check("其余九条是 ERROR",
      all(au.SEVERITY[c] == "ERROR" for c in au.CHECK_CODES if c != "AU8"))
check("十条 BOUNDARY", len(au.BOUNDARY) == 10, str(len(au.BOUNDARY)))
check("BOUNDARY 不含 markdown 粗体", not any("**" in b for b in au.BOUNDARY))
check("BOUNDARY 不含裸「盲区」", not any("盲区" in b for b in au.BOUNDARY))
check("BOUNDARY 末条是「永远成立」", "永远成立" in au.BOUNDARY[-1])
check("8 路同时上限", au.BATCH_MAX == 8, str(au.BATCH_MAX))
check("滞后与偏差 1:4", au.BIAS_RATIO == 4.0, str(au.BIAS_RATIO))
check("自动缺省滞后 2%", au.LAG_DEFAULT == 2.0, str(au.LAG_DEFAULT))
check("码描述齐全", set(au._CODE_DESC) == set(au.CHECK_CODES))
check("码描述非空", all(au._CODE_DESC[c].strip() for c in au.CHECK_CODES))
check("AU1 描述讲向导", "向导" in au._CODE_DESC["AU1"])
check("AU3 描述讲清 0", "清 0" in au._CODE_DESC["AU3"])
check("AU8 描述讲档位", "档位" in au._CODE_DESC["AU8"])
check("列别名含 13 列", set(au.COL_ALIAS) == set(ORDER), str(sorted(au.COL_ALIAS)))
check("obj 别名含设备", "设备" in au.COL_ALIAS["obj"])
check("loop 别名含回路号", "回路号" in au.COL_ALIAS["loop"])
check("ares 别名含完成位", "完成位" in au.COL_ALIAS["ares"])
check("applied 别名含落地", "落地" in au.COL_ALIAS["applied"])
check("want 别名含期望", "期望" in au.COL_ALIAS["want"])
check("严重度顺序表有三种", set(au.SEVERITY_ORDER) == {"ERROR", "WARN", "INFO"})

# ================================================================ 2 解析
print("== 2 解析：PID 来源 ==")
for t, want in [("向导", "向导"), ("PID向导", "向导"), ("向导生成", "向导"),
                ("指令块", "指令块"), ("PID指令", "指令块"),
                ("手写", "手写"), ("自己写", "手写"), ("梯形图", "手写"),
                ("不确定", "不确定")]:
    got, err = au.parse_src(t)
    check(f"来源「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_src("向导生成的子程序")
check("「向导生成的子程序」不会被判成指令块", got == "向导", str(got))
got, err = au.parse_src("")
check("来源空要报错", got is None and "为空" in err, str(err))
got, err = au.parse_src("买的")
check("来源认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：回路模式 ==")
for t, want in [("自动", "自动"), ("AUTO", "自动"), ("手动", "手动"),
                ("MAN", "手动"), ("不确定", "不确定")]:
    got, err = au.parse_mode(t)
    check(f"模式「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, err = au.parse_mode("")
check("模式空要报错", got is None and "为空" in err, str(err))
got, err = au.parse_mode("遥控")
check("模式认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：整定前状态 ==")
for t, want in [("稳定", "稳定"), ("STABLE", "稳定"), ("不稳定", "不稳定"),
                ("未稳", "不稳定"), ("没稳定", "不稳定"), ("不确定", "不确定")]:
    got, err = au.parse_state(t)
    check(f"状态「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_state("不稳定")
check("「不稳定」不会被判成稳定", got == "不稳定", str(got))
got, err = au.parse_state("")
check("状态空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：输出位置 ==")
for t, want in [("中心附近", "中心附近"), ("中心", "中心附近"), ("中间", "中心附近"),
                ("接近上限", "接近上限"), ("上限", "接近上限"),
                ("接近下限", "接近下限"), ("下限", "接近下限"),
                ("不确定", "不确定")]:
    got, err = au.parse_pos(t)
    check(f"位置「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_pos("接近上限")
check("「接近上限」不会被判成中心附近", got == "接近上限", str(got))
got, err = au.parse_pos("")
check("位置空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：动态响应 ==")
for t, want in [("快", "快"), ("快速", "快"), ("中", "中"), ("中速", "中"),
                ("慢", "慢"), ("慢速", "慢"), ("非常慢", "非常慢"),
                ("极慢", "非常慢"), ("不确定", "不确定")]:
    got, err = au.parse_resp(t)
    check(f"响应「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_resp("非常慢")
check("「非常慢」不会被判成慢", got == "非常慢", str(got))
got, err = au.parse_resp("")
check("响应空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：完成位 ==")
for t, want in [("1", 1), ("0", 0), ("是", 1), ("否", 0), ("已完成", 1),
                ("未完成", 0), ("没完成", 0)]:
    got, err = au.parse_bit(t)
    check(f"完成位「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_bit("未完成")
check("「未完成」不会被判成 1", got == 0, str(got))
got, err = au.parse_bit("不确定")
check("完成位可以是不确定", got is None and err is None, f"{got} / {err}")
got, err = au.parse_bit("")
check("完成位空要报错", got is None and "为空" in err, str(err))
got, err = au.parse_bit("一半")
check("完成位认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：是 / 否 ==")
for t, want in [("是", "是"), ("否", "否"), ("Y", "是"), ("N", "否"),
                ("改过", "是"), ("没有改", "否"), ("未改", "否"),
                ("不是", "否"), ("不确定", "不确定")]:
    got, err = au.parse_yn(t, "某列")
    check(f"是否「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_yn("没有改", "某列")
check("「没有改」不会被判成是", got == "否", str(got))
got, err = au.parse_yn("", "整定中改过设定值")
check("是/否 空要报错", got is None and "为空" in err, str(err))
check("是/否 空的文案带列名", "整定中改过设定值" in err, str(err))

print("== 2 解析：整定后做了什么 ==")
for t, want in [("已更新并下载", "已更新并下载"), ("只更新未下载", "只更新未下载"),
                ("都没做", "都没做"), ("还没整定", "还没整定"),
                ("不确定", "不确定")]:
    got, err = au.parse_applied(t)
    check(f"落地「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_applied("只更新未下载")
check("「只更新未下载」不会被判成都没做", got == "只更新未下载", str(got))
got, _ = au.parse_applied("还没整定")
check("「还没整定」不会被判成都没做", got == "还没整定", str(got))
got, _ = au.parse_applied("只更新了PLC")
check("「只更新了PLC」归只更新未下载", got == "只更新未下载", str(got))
got, _ = au.parse_applied("什么都没动")
check("「什么都没动」归都没做", got == "都没做", str(got))
got, err = au.parse_applied("")
check("落地空要报错", got is None and "为空" in err, str(err))
got, err = au.parse_applied("看情况")
check("落地认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：期望效果 ==")
for t, want in [("越快越好", "越快越好"), ("快", "越快越好"),
                ("允许少量超调", "允许少量超调"), ("允许", "允许少量超调"),
                ("不允许超调", "不允许超调"), ("无超调", "不允许超调"),
                ("不确定", "不确定")]:
    got, err = au.parse_want(t)
    check(f"期望「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_want("不允许超调")
check("「不允许超调」不会被判成允许少量超调", got == "不允许超调", str(got))
got, err = au.parse_want("")
check("期望空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：结论 ==")
for t, want in [("正常", "正常"), ("有风险", "有风险"), ("不正常", "有风险"),
                ("有问题", "有风险"), ("不确定", "不确定")]:
    got, err = au.parse_verdict(t)
    check(f"结论「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = au.parse_verdict("不正常")
check("「不正常」不会被判成正常", got == "有风险", str(got))

print("== 2 解析：回路号 ==")
got, _ = au.parse_loop("1")
check("1 → 1", got == 1)
got, _ = au.parse_loop("16")
check("16 → 16", got == 16)
got, _ = au.parse_loop("#3")
check("带井号也认", got == 3, str(got))
got, _ = au.parse_loop("7号")
check("带「号」也认", got == 7, str(got))
got, err = au.parse_loop("0")
check("0 认不出（回路号从 1 开始）", got is None and err is not None, str(got))
got, err = au.parse_loop("x")
check("字母认不出", got is None and err is not None, str(got))
got, err = au.parse_loop("")
check("回路号空要报错", got is None and "为空" in err, str(err))

# ================================================================ 3 逐码
print("== 3 逐码 ==")
# 逐码测试一律写 verdict="有风险"：BASE 里是「正常」，任一码命中都会连带触发 AU9
c = codes([row(loop="x", verdict="有风险")])
check("AU0 回路号认不出", c == ["AU0"], str(c))
c = codes([row(pos="中段", verdict="有风险")])
check("AU0 位置认不出", c == ["AU0"], str(c))
c = codes([row(want="差不多", verdict="有风险")])
check("AU0 期望认不出", c == ["AU0"], str(c))
c = codes([row(src="指令块", verdict="有风险")])
check("AU1 指令块不能自整定", c == ["AU1"], str(c))
c = codes([row(src="手写", verdict="有风险")])
check("AU1 手写不能自整定", c == ["AU1"], str(c))
c = codes([row(mode="手动", verdict="有风险")])
check("AU2 手动模式", c == ["AU2"], str(c))
c = codes([row(ares="1", verdict="有风险")])
check("AU3 完成位还是 1", c == ["AU3"], str(c))
c = codes([row(state="不稳定", verdict="有风险")])
check("AU4 整定前未稳定", c == ["AU4"], str(c))
c = codes([row(pos="接近上限", verdict="有风险")])
check("AU5 起点接近上限", c == ["AU5"], str(c))
c = codes([row(pos="接近下限", verdict="有风险")])
check("AU5 起点接近下限", c == ["AU5"], str(c))
c = codes([row(spchg="是", verdict="有风险")])
check("AU6 整定中改了设定值", c == ["AU6"], str(c))
c = codes([row(applied="都没做", verdict="有风险")])
check("AU7 都没做", c == ["AU7"], str(c))
c = codes([row(applied="只更新未下载", verdict="有风险")])
check("AU7 只更新未下载", c == ["AU7"], str(c))
c = codes([row(resp="快", want="不允许超调", verdict="有风险")])
check("AU8 快配无超调", c == ["AU8"], str(c))
c = codes([row(resp="中", want="不允许超调", verdict="有风险")])
check("AU8 中配无超调", c == ["AU8"], str(c))
c = codes([row(resp="非常慢", want="越快越好", verdict="有风险")])
check("AU8 非常慢配越快越好", c == ["AU8"], str(c))
c = codes([row(ares="1", verdict="正常")])
check("AU9 完成位没清却写正常", c == ["AU3", "AU9"], str(c))
c = codes([row(mode="手动", verdict="正常")])
check("AU9 手动却写正常", c == ["AU2", "AU9"], str(c))

print("== 3 逐码文案 ==")
t = texts([row(src="指令块", verdict="有风险")])
check("AU1 文案引「PID编程必须使用PID向导完成」",
      "PID编程必须使用PID向导完成" in t, t)
check("AU1 文案讲「按钮按下去不会有任何反应」",
      "不会有任何反应" in t, t)
t = texts([row(mode="手动", verdict="有风险")])
check("AU2 文案引「必须处于自动模式」", "必须处于自动模式" in t, t)
t = texts([row(ares="1", verdict="有风险")])
check("AU3 文案引「自整定完成位必须为 0」", "自整定完成位必须为 0" in t, t)
t = texts([row(state="不稳定", verdict="有风险")])
check("AU4 文案引稳定的定义", "过程变量接近设定值" in t, t)
check("AU4 文案讲看门狗超时", "看门狗超时" in t, t)
t = texts([row(pos="接近上限", verdict="有风险")])
check("AU5 文案讲「推荐值并非最优化」", "推荐值并非最优化" in t, t)
check("AU5 文案讲两条路", "初始输出步长调小" in t, t)
t = texts([row(spchg="是", verdict="有风险")])
check("AU6 文案引「给定值不能再改变」", "给定值不能再改变" in t, t)
t = texts([row(applied="只更新未下载", verdict="有风险")])
check("AU7 文案引「最好下载一次整个项目」", "最好下载一次整个项目" in t, t)
check("AU7 文案讲 EEPROM", "EEPROM" in t, t)
t = texts([row(applied="都没做", verdict="有风险")])
check("AU7「都没做」文案讲「等于白做」", "这次整定等于白做" in t, t)
check("AU7「都没做」文案讲回路跑的还是旧参数", "仍是旧参数" in t, t)
t = texts([row(resp="快", want="不允许超调", verdict="有风险")])
check("AU8 文案引「可能产生超调，属于欠阻尼响应」",
      "可能产生超调，属于欠阻尼响应" in t, t)
check("AU8 文案讲默认值就是快", "默认值" in t, t)
check("AU8 文案引「而不是对系统本身响应快慢的判断」",
      "而不是对系统本身响应快慢的判断" in t, t)
check("AU8 文案引「用户在这里指定需要达到的系统控制效果」",
      "用户在这里指定需要达到的系统控制效果" in t, t)
t = texts([row(resp="非常慢", want="越快越好", verdict="有风险")])
check("AU8 文案引「严重过阻尼」", "严重过阻尼" in t, t)
t = texts([row(ares="1", verdict="正常")])
check("AU9 文案讲结论与原因不符", "结论写的是「正常」" in t, t)

# ================================================================ 4 判定先后
print("== 4 判定先后 ==")
c = codes([row(loop="x", src="手写", mode="手动", ares="1", state="不稳定",
               verdict="正常")])
check("AU0 压全部", c == ["AU0"], str(c))
c = codes([row(src="手写", mode="手动", ares="1", verdict="有风险")])
check("AU1 与 AU2 与 AU3 都报且按号序", c == ["AU1", "AU2", "AU3"], str(c))
c = codes([row(ares="1", applied="都没做", verdict="有风险")])
check("AU3 与 AU7 互斥（完成位=1 就不判落地）", c == ["AU3"], str(c))
c = codes([row(applied="都没做", state="不稳定", verdict="有风险")])
check("AU4 在 AU7 之前", c == ["AU4", "AU7"], str(c))
c = codes([row(resp="快", want="不允许超调", state="不稳定", verdict="正常")])
check("AU9 排在 AU8 之后", c == ["AU4", "AU8", "AU9"], str(c))
f, b, err = run([row(resp="快", want="不允许超调", verdict="有风险")])
check("AU8 的严重度是 WARN",
      [x["severity"] for x in f if x["code"] == "AU8"] == ["WARN"],
      str([(x["code"], x["severity"]) for x in f]))
f, b, err = run([row(applied="只更新未下载", verdict="有风险")])
check("AU7 的「只更新未下载」是 WARN",
      [x["severity"] for x in f if x["code"] == "AU7"] == ["WARN"],
      str([(x["code"], x["severity"]) for x in f]))
f, b, err = run([row(applied="都没做", verdict="有风险")])
check("AU7 的「都没做」是 ERROR",
      [x["severity"] for x in f if x["code"] == "AU7"] == ["ERROR"],
      str([(x["code"], x["severity"]) for x in f]))

# ================================================================ 5 不误伤
print("== 5 不误伤 ==")
clean = [
    row(),
    row(obj="设备B", resp="快", want="越快越好"),
    row(obj="设备C", resp="慢", want="不允许超调"),
    row(obj="设备D", resp="非常慢", want="不允许超调"),
    row(obj="设备E", applied="还没整定"),
    row(obj="设备F", loop="16", src="PID向导", mode="AUTO", pos="中心"),
]
f, b, err = run(clean)
check("六行干净的都没问题", f == [], str(f))
check("六行干净的都没判不了", b == [], str(b))
c = codes([row(resp="中", want="允许少量超调")])
check("中配允许少量超调不报 AU8", c == [], str(c))
c = codes([row(resp="慢", want="允许少量超调")])
check("慢配允许少量超调不报 AU8", c == [], str(c))
c = codes([row(applied="还没整定")])
check("还没整定不报 AU7", c == [], str(c))
c = codes([row(ares="1", verdict="有风险")])
check("完成位 1 只报 AU3、不报 AU7", c == ["AU3"], str(c))
c = codes([row(state="稳定", pos="中心附近")])
check("稳定且居中不报 AU4 与 AU5", c == [], str(c))
c = codes([row(verdict="有风险")])
check("结论有风险但没原因，不报任何码", c == [], str(c))

# ================================================================ 6 盲区
print("== 6 盲区 ==")
b = blinds([row(src="不确定")])
check("来源不确定进判不了", len(b) == 1 and "不确定" in b[0], str(b))
b = blinds([row(state="不确定")])
check("状态不确定进判不了", len(b) == 1 and "稳没稳" in b[0], str(b))
b = blinds([row(pos="不确定")])
check("位置不确定进判不了", len(b) == 1 and "碰限值" in b[0], str(b))
b = blinds([row(ares="不确定")])
check("完成位不确定进判不了", len(b) == 1 and "完成位" in b[0], str(b))
b = blinds([row(spchg="")])
check("改设定值空进判不了", len(b) == 1 and "整定中改过设定值" in b[0], str(b))
b = blinds([row(applied="")])
check("落地空进判不了", len(b) == 1 and "整定后做了什么" in b[0], str(b))
b = blinds([row(want="不确定")])
check("期望不确定进判不了", len(b) == 1 and "期望效果" in b[0], str(b))
b = blinds([row(resp="不确定")])
check("响应不确定进判不了", len(b) == 1 and "动态响应" in b[0], str(b))
b = blinds([row()])
check("干净行没有判不了", b == [], str(b))
c = codes([row(pos="中段", state="不确定", verdict="有风险")])
check("认不出压住盲区（只报 AU0）", c == ["AU0"], str(c))

# ================================================================ 7 输出
print("== 7 输出与退出码 ==")
p = write([row()])
code, out = run_main(["check", str(p)])
check("干净表退 0", code == 0, str(code))
check("干净表给出「这条链是通的」", "这条链是通的" in out, out[-80:])
p = write([row(src="不确定")])
code, out = run_main(["check", str(p)])
check("只有判不了的退 2", code == 2, str(code))
check("判不了时文案说「不是通过」", "不是通过" in out, out[-120:])
p = write([row(ares="1", verdict="有风险")])
code, out = run_main(["check", str(p)])
check("有问题退 1", code == 1, str(code))
code, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", code == 3, str(code))
check("文件不存在有提示", "不存在" in out, out)
p = write([["设备A", "1"]], header=["设备", "回路号"])
code, out = run_main(["check", str(p)])
check("表头缺列退 3", code == 3, str(code))
check("表头缺列点名「结论」", "结论" in out, out)
p = write([], raw="")
code, out = run_main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
p = write([], raw="设备,回路号,结论\n")
code, out = run_main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
p = write([row(ares="1", verdict="有风险")])
code, out = run_main(["check", str(p), "--json"])
data = json.loads(out)
check("--json 可解析", isinstance(data, dict))
check("--json 带 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 带 findings", len(data["findings"]) == 1, str(data["findings"]))
check("--json 带 blind", data["blind"] == [])
check("--json 带 boundary", len(data["boundary"]) == 10)
check("--json 带 codes", set(data["codes"]) == set(au.CHECK_CODES))
check("--json 的 finding 有四个键",
      set(data["findings"][0]) == {"code", "where", "text", "severity"},
      str(data["findings"][0]))
p = write([row(ares="1", verdict="有风险")])
code, out = run_main(["check", str(p), "--map"])
check("--map 前置说明", "十条码" in out, out[:120])
check("--map 之后还有核对结果", "核对 1 行" in out, out[-200:])

print("== 7 map 与 paths ==")
code, out = run_main(["map"])
check("map 子命令退 0", code == 0)
check("map 首行写十条码", "十条码" in out.splitlines()[0], out.splitlines()[0])
check("map 讲三个前提", "缺一条就到此为止" in out, out[:300])
check("map 讲「点了没反应」先查四处", "先查四处" in out, out)
check("map 列出十条码", all(f"{c} [" in out for c in au.CHECK_CODES))
check("map 给出判定先后", "AU0 -> AU1 -> AU2 -> AU3" in out, out[-600:])
check("map 讲默认是「快」", "（默认值）" in out, out)
check("map 讲四档阻尼", all(x in out for x in ("欠阻尼", "临界阻尼", "过阻尼")))
check("map 讲 8 路上限", "同一时间最多 8 个回路" in out, out)
code, out = run_main(["paths"])
check("paths 子命令退 0", code == 0)
check("paths 首行就写五步", "五步" in out.splitlines()[0], out.splitlines()[0])
check("paths 讲最后一步是看落地与档位", "五、看结果有没有落地、档位对不对" in out, out)
check("paths 讲顺序不能反", "顺序为什么不能反" in out, out)

print("== 7 calc ==")
code, out = run_main(["calc", "--lag", "2"])
check("calc --lag 2 退 0", code == 0, str(code))
check("calc --lag 2 给偏差 8%", "偏差 8%" in out, out)
code, out = run_main(["calc", "--lag", "1.5"])
check("calc --lag 1.5 给偏差 6%", "偏差 6%" in out, out)
code, out = run_main(["calc", "--bias", "12"])
check("calc --bias 12 给滞后 3%", "滞后 3%" in out, out)
code, out = run_main(["calc", "--lag", "2", "--bias", "8"])
check("calc 两个都给退 3", code == 3, str(code))
code, out = run_main(["calc"])
check("calc 都不给退 3", code == 3, str(code))
code, out = run_main(["calc", "--lag", "0"])
check("calc 滞后 0 退 3", code == 3, str(code))
code, out = run_main(["calc", "--bias", "-1"])
check("calc 偏差负数退 3", code == 3, str(code))
code, out = run_main(["calc", "--lag", "2"])
check("calc 给出自动缺省值", "滞后 2%、偏差 8%" in out, out)

# ================================================================ 8 demo
print("== 8 demo ==")
code, out = run_main(["demo"])
check("demo 退 0", code == 0)
lines = [l for l in out.strip().splitlines() if l.strip()]
check("demo 有表头加 28 行", len(lines) == 29, str(len(lines)))
check("demo 表头与 COLS 一致", lines[0] == ",".join(COLS), lines[0])
p = write([], raw=out)
rs, err = au.load_rows(p)
check("demo 能被自己读回", err == "" and len(rs) == 28, f"{err} / {len(rs)}")
f, b = au.check(rs)
check("demo 二十三条问题", len(f) == 23, str(len(f)))
check("demo 四条判不了", len(b) == 4, str(len(b)))
check("demo 覆盖全部十个码", {x["code"] for x in f} == set(au.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, str(code))
check("demo 首行汇总对得上",
      "核对 28 行，问题 23 条，没查出问题但判不了 4 条" in out,
      out.splitlines()[0])
for c in au.CHECK_CODES:
    check(f"demo 里 {c} 至少一条", any(x["code"] == c for x in f))
check("demo 每行都有备注", all(r.get("note") for r in rs), "")
check("demo 前三行是干净行，结论写正常",
      all(au.parse_verdict(r.get("verdict"))[0] == "正常" for r in rs[:3]),
      str([r.get("verdict") for r in rs[:3]]))
check("demo 只有 AU8 是 WARN",
      {x["code"] for x in f if x["severity"] == "WARN"} == {"AU8", "AU7"},
      str({x["code"] for x in f if x["severity"] == "WARN"}))
check("demo 每行都是十三列",
      all(len([k for k in r if not k.startswith("_")]) == 13 for r in rs), "")

# ================================================================ 9 读表
print("== 9 读表 ==")
p = write([row()], header=["设备", "回路", "来源", "模式", "整定前", "位置",
                           "响应档", "完成位", "改设定值", "落地", "期望",
                           "判断", ""])
rs, err = au.load_rows(p)
check("别名表头也能读", err == "" and len(rs) == 1, err)
p = TMP / "gbk.csv"
p.write_bytes("设备,回路号,结论\n设备A,1,正常\n".encode("gbk"))
rs, err = au.load_rows(p)
check("GBK 编码也能读", err == "" and len(rs) == 1, err)
p = TMP / "bom.csv"
p.write_bytes("\ufeff设备,回路号,结论\n设备A,1,正常\n".encode("utf-8"))
rs, err = au.load_rows(p)
check("带 BOM 也能读", err == "" and len(rs) == 1, err)
p = write([["", "1", "正常"]], header=["设备", "回路号", "结论"])
rs, _ = au.load_rows(p)
check("设备名为空时用行号兜底", rs[0]["_obj"] == "1", rs[0]["_obj"])

# ================================================================ 10 文档 / 只读
print("== 10 文档一致、只读 ==")
check("文档提官方页 469", "materialaggregation_469" in DOC)
check("文档引「PID编程必须使用PID向导完成」",
      "PID编程必须使用PID向导完成" in DOC)
check("文档引「必须处于自动模式」", "必须处于自动模式" in DOC)
check("文档引「自整定完成位必须为 0」", "自整定完成位必须为 0" in DOC)
check("文档引「给定值不能再改变」", "给定值不能再改变" in DOC)
check("文档引「同一时间最多可以有8个PID回路」",
      "同一时间最多可以有8个PID回路" in DOC)
check("文档引「而不是对系统本身响应快慢的判断」",
      "而不是对系统本身响应快慢的判断" in DOC)
check("文档引「可能产生超调」并标出欠阻尼",
      "可能产生超调" in DOC and "欠阻尼" in DOC)
check("文档引「推荐值并非最优化」", "推荐值并非最优化" in DOC)
check("文档引「最好下载一次整个项目」", "最好下载一次整个项目" in DOC)
check("文档引「面板也可以用来手动调试老版本」",
      "面板也可以用来手动调试老版本" in DOC)
check("文档列十条码", all(f"| {c} |" in DOC for c in au.CHECK_CODES))
check("文档写判定先后", "AU0 → AU1 → AU2 → AU3" in DOC)
check("文档明写只有 AU8 是 WARN", "只有 AU8 是 WARN" in DOC)
check("文档与 pid-check 划界", "pid-check.md" in DOC)
check("文档与 g2-pid-port 划界", "g2-pid-port.md" in DOC)
check("文档与 analog-cfg 划界", "analog-cfg.md" in DOC)
check("文档与 acq-reconcile 划界", "acq-reconcile.md" in DOC)
check("文档写不判什么", "不判什么" in DOC)
check("文档标出 inferred 的一处", "inferred" in DOC)
check("文档十节以上", DOC.count("\n## ") >= 10, str(DOC.count("\n## ")))
check("文档没有裸 TODO", "TODO" not in DOC)

check("源码不启动进程", "subprocess" not in SRC)
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC)
check("源码不联网", "urllib" not in SRC and "requests" not in SRC)
src_bytes = (ROOT / "scripts" / "pid_autotune_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
doc_bytes = (ROOT / "references" / "pid-autotune.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("十个码全部被测试命中过", set(au.CHECK_CODES) <= SEEN,
      str(sorted(set(au.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
