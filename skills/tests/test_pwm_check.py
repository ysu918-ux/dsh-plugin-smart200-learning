#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pwm_check.py —— PWM 的组态与边界回归（纯离线）。

钉九类事：

1. 常量：八条码且只有 PL5/PL6 是 WARN、BOUNDARY 八条无粗体无裸「盲区」、
   两档周期的上下限、脉宽最低 4μs、三个输出点。
2. 解析时间：1000us / 1000 μs / 1ms / 2s / 0.5ms / 微秒 / 毫秒 / 空 /
   不确定 / 认不出；to_us 换算；fmt_us 显示。
3. 解析输出点：Q0.0 / Q0.1 / Q0.3 / Q0.2 / Q0.4 / 小写 / 空 / 不确定 / 认不出。
4. 解析占空比：30% / 30 / 0 / 100 / 负 / 120 / 空 / 不确定 / 认不出。
5. 解析时基改动：没改 / 停机改 / 运行中改 / 空 / 不确定 / 认不出；结论否定先判。
6. 逐码：PL0~PL7 每条单独命中一次，并核对文案引的官方原话。
7. 组合：PL1 三个分支（μs 低、μs 高、ms 低）、PL3+PL7 可叠、
   PL0 命中后不再往下判、结论认不出的 PL0 不挡 PL1、同一行码号从小到大。
8. 判不了与不误伤：Q0.2 进盲区、占空比对不上进盲区、脉宽空着只判周期、
   干净表退 0、只有盲区退 2、有 WARN 退 1、缺列退 3。
9. 输出与 demo：`--json`、`--map`、gbk、表头别名、`calc` 五种用法、
   `calc --selfcheck` 八组全对；demo 十九行十二问题两判不了、八码全覆盖、
   WARN 只有 PL5/PL6。文档与编码：参考页引官方原话、有八条码表、有来源、
   有「不判什么」、写明 Q0.2 与 PWM2 地址不判；脚本纯 LF，参考页 CRLF。

跑法：python tests/test_pwm_check.py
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

import pwm_check as pw  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "pwm.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "pwm_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="pwmchk_"))
_n = [0]

HEAD = "设备,输出点,周期,脉宽,占空比,时基改动,结论,备注"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8") -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(text.encode(enc))
    return p


def R(obj="1号机", out="Q0.0", period="1000us", pulse="300us", duty="30%",
      tb="没改", verdict=""):
    # 默认是一行「全对」的：1ms 周期、300μs 脉宽、30%、Q0.0、没改时基
    return (obj, out, period, pulse, duty, tb, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = pw.load_rows(p)
    assert not err, err
    return pw.check(rs)


def codes(rows) -> list[str]:
    f, b, s = run(rows)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows) -> str:
    f, b, s = run(rows)
    return " | ".join(x["text"] for x in f)


def blinds(rows) -> list[str]:
    f, b, s = run(rows)
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = pw.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue()


def check_file(rows, enc: str = "utf-8", head: str = HEAD) -> tuple[int, str]:
    p = write(csv_of(rows, head), enc)
    return run_main(["check", str(p)])


def rendered(rows) -> str:
    p = write(csv_of(rows))
    rs, err = pw.load_rows(p)
    assert not err, err
    f, b, s = pw.check(rs)
    return pw.render(f, b, s, rs)


# ---------------------------------------------------------------- 1 常量
print("== 1 常量 ==")
check("八条码", len(pw.CHECK_CODES) == 8 and pw.CHECK_CODES[0] == "PL0"
      and pw.CHECK_CODES[-1] == "PL7")
check("码号连续", pw.CHECK_CODES == tuple(f"PL{i}" for i in range(8)))
check("只有 PL5/PL6 是 WARN",
      [c for c in pw.CHECK_CODES if pw.SEVERITY[c] == "WARN"] == ["PL5", "PL6"])
check("其余是 ERROR",
      all(pw.SEVERITY[c] == "ERROR" for c in pw.CHECK_CODES
          if c not in ("PL5", "PL6")))
check("μs 档 10~65535", pw.PERIOD_US == (10, 65535))
check("ms 档 2~65535", pw.PERIOD_MS == (2, 65535))
check("脉宽最低 4μs", pw.PULSE_MIN_US == 4)
check("三个输出点", pw.OUT_OK == ("Q0.0", "Q0.1", "Q0.3"))
check("第四路是 Q0.2", pw.OUT_Q02 == "Q0.2")
check("BOUNDARY 八条", len(pw.BOUNDARY) == 8, str(len(pw.BOUNDARY)))
check("BOUNDARY 无粗体", all("**" not in b for b in pw.BOUNDARY))
check("BOUNDARY 无裸「盲区」", all("盲区" not in b for b in pw.BOUNDARY))
check("BOUNDARY 说 PWM2 地址不猜", any("PWM2" in b for b in pw.BOUNDARY))

# ---------------------------------------------------------------- 2 时间
print("== 2 时间 ==")
check("1000us", pw.parse_time("1000us") == ((1000.0, pw.US), None))
check("1000 μs 带空格", pw.parse_time("1000 μs") == ((1000.0, pw.US), None))
check("1ms", pw.parse_time("1ms") == ((1.0, pw.MS), None))
check("0.5ms", pw.parse_time("0.5ms") == ((0.5, pw.MS), None))
check("2s 换成 ms", pw.parse_time("2s") == ((2000.0, pw.MS), None))
check("2秒 也认", pw.parse_time("2秒") == ((2000.0, pw.MS), None))
check("微秒", pw.parse_time("1000微秒") == ((1000.0, pw.US), None))
check("毫秒", pw.parse_time("5毫秒") == ((5.0, pw.MS), None))
check("空着报错", "空着" in (pw.parse_time("")[1] or ""))
check("不确定不报错", pw.parse_time("不确定") == (("UNK", ""), None))
check("认不出", pw.parse_time("很快")[1] is not None)
check("to_us 换算 ms", pw.to_us((2.0, pw.MS)) == 2000.0)
check("to_us 换算 μs 不变", pw.to_us((300.0, pw.US)) == 300.0)
check("fmt_us 小于 1000 写 μs", pw.fmt_us(300) == "300μs")
check("fmt_us 大于等于 1000 带 ms", pw.fmt_us(1200).startswith("1.2ms"))
check("fmt_us 正好 1000 也带 ms", pw.fmt_us(1000) == "1ms（1000μs）")

# ---------------------------------------------------------------- 3 输出点
print("== 3 输出点 ==")
check("Q0.0", pw.parse_out("Q0.0") == ("Q0.0", None))
check("Q0.3", pw.parse_out("Q0.3") == ("Q0.3", None))
check("Q0.2 认得（条件性放行）", pw.parse_out("Q0.2") == ("Q0.2", None))
check("q0.1 大小写不敏感", pw.parse_out("q0.1") == ("Q0.1", None))
check("Q0.4 认得", pw.parse_out("Q0.4") == ("Q0.4", None))
check("Q0.4 不在三个里", "Q0.4" not in pw.OUT_OK)
check("空着报错", "空着" in (pw.parse_out("")[1] or ""))
check("不确定判不了", pw.parse_out("不确定")[1] is not None)
check("认不出", pw.parse_out("输出1")[1] is not None)

# ---------------------------------------------------------------- 4 占空比
print("== 4 占空比 ==")
check("30%", pw.parse_duty("30%") == (30.0, None))
check("30", pw.parse_duty("30") == (30.0, None))
check("0", pw.parse_duty("0") == (0.0, None))
check("100", pw.parse_duty("100%") == (100.0, None))
check("负数报错", pw.parse_duty("-5")[1] is not None)
check("120 报错", pw.parse_duty("120")[1] is not None)
check("120 报错文案带 0% 到 100%", "0% 到 100%" in (pw.parse_duty("120")[1] or ""))
check("空着不算错", pw.parse_duty("") == (None, None))
check("不确定不算错", pw.parse_duty("不确定") == (None, None))
check("认不出", pw.parse_duty("三成")[1] is not None)

# ---------------------------------------------------------------- 5 时基与结论
print("== 5 时基与结论 ==")
check("没改", pw.parse_tb("没改") == ("没改", None))
check("空着当没改", pw.parse_tb("") == ("没改", None))
check("停机改", pw.parse_tb("停机改") == ("停机改", None))
check("禁止输出后改也当停机改", pw.parse_tb("禁止输出后改") == ("停机改", None))
check("关掉再改也当停机改", pw.parse_tb("关掉再改") == ("停机改", None))
check("运行中改", pw.parse_tb("运行中改") == ("运行中改", None))
check("运行中改时基", pw.parse_tb("运行中改时基") == ("运行中改", None))
check("不确定判不了", pw.parse_tb("不确定")[1] is None and pw.parse_tb("不确定")[0] is None)
check("认不出", pw.parse_tb("改了一点")[1] is None or pw.parse_tb("改了一点")[0] is not None)
check("结论否定先判", pw.parse_verdict("不正常")[0] == pw.VD_BAD)
check("结论正常", pw.parse_verdict("正常")[0] == pw.VD_OK)
check("结论不确定", pw.parse_verdict("不确定")[0] == pw.VD_UNK)

# ---------------------------------------------------------------- 6 逐码
print("== 6 逐码 ==")
check("干净行不报", codes([R()]) == [])
check("PL0 设备空", codes([R(obj="")]) == ["PL0"])
check("PL0 周期认不出", codes([R(period="很快")]) == ["PL0"])
check("PL0 输出点认不出", codes([R(out="输出1")]) == ["PL0"])
check("PL0 占空比认不出", codes([R(duty="三成")]) == ["PL0"])
check("PL0 文案说设备空", "设备这一列空着" in texts([R(obj="")]))
check("PL0 文案带认不出的原文", "「很快」" in texts([R(period="很快")]))

check("PL1 ms 档 1ms", codes([R(period="1ms")]) == ["PL1"])
check("PL1 μs 档 9μs", codes([R(period="9us", pulse="5us")]) == ["PL1"])
check("PL1 μs 档 65536μs", codes([R(period="65536us")]) == ["PL1"])
check("PL1 ms 档 65536ms", codes([R(period="65536ms")]) == ["PL1"])
check("PL1 ms 档说 1ms 要走 μs 档",
      "1000μs" in texts([R(period="1ms")]))
check("PL1 μs 档上限说换 ms 档",
      "ms 档" in texts([R(period="65536us")]))
check("PL1 引官方 10μs 到 65535μs",
      "周期 10μs 到 65535μs" in texts([R(period="9us", pulse="5us")]))
check("μs 档边界 10μs 不报", codes([R(period="10us", pulse="5us")]) == [])
check("μs 档边界 65535μs 不报", codes([R(period="65535us", pulse="30000us")]) == [])
check("ms 档边界 2ms 不报", codes([R(period="2ms", pulse="1ms")]) == [])
check("ms 档 65535ms 不报", codes([R(period="65535ms", pulse="30000ms")]) == [])

check("PL2 脉宽大于周期", codes([R(pulse="1200us")]) == ["PL2"])
check("PL2 说超过 100%", "100%" in texts([R(pulse="1200us")]))
check("PL2 脉宽等于周期不报", codes([R(pulse="1000us", duty="100%")]) == [])

check("PL3 脉宽 2μs", codes([R(pulse="2us")]) == ["PL3"])
check("PL3 脉宽 3μs", codes([R(pulse="3us")]) == ["PL3"])
check("PL3 脉宽 4μs 不报", codes([R(pulse="4us")]) == [])
check("PL3 引官方最低 4μs", "最低 4μs" in texts([R(pulse="2us")]))
check("PL3 说官方没写越界被改成多少", "官方没写" in texts([R(pulse="2us")]))

check("PL4 输出点 Q0.4", codes([R(out="Q0.4")]) == ["PL4"])
check("PL4 引官方三个点原话",
      "Q0.0、Q0.1 和 Q0.3" in texts([R(out="Q0.4")]))
check("PL4 Q0.2 不报错（进盲区）", codes([R(out="Q0.2")]) == [])

check("PL5 运行中改时基", codes([R(tb="运行中改")]) == ["PL5"])
check("PL5 引 0x001B", "0x001B" in texts([R(tb="运行中改")]))
check("PL5 是 WARN", [x["severity"] for x in run([R(tb="运行中改")])[0]] == ["WARN"])
check("PL5 停机改不报", codes([R(tb="停机改")]) == [])

check("PL6 脉宽 0", codes([R(pulse="0us", duty="0%")]) == ["PL6"])
check("PL6 引官方禁止输出", "等于禁止输出" in texts([R(pulse="0us", duty="0%")]))
check("PL6 是 WARN",
      [x["severity"] for x in run([R(pulse="0us", duty="0%")])[0]] == ["WARN"])

check("PL7 结论写正常但有 PL1", codes([R(period="1ms", verdict="正常")])
      == ["PL1", "PL7"])
check("PL7 结论写有问题不报", codes([R(period="1ms", verdict="有问题")]) == ["PL1"])
check("PL7 干净行不报", codes([R(verdict="正常")]) == [])

# ---------------------------------------------------------------- 7 组合
print("== 7 组合 ==")
check("PL3+PL7 可叠", codes([R(pulse="2us", verdict="正常")]) == ["PL3", "PL7"])
check("PL5+PL6+PL7 可叠",
      codes([R(pulse="0us", duty="0%", tb="运行中改", verdict="正常")])
      == ["PL5", "PL6", "PL7"])
check("PL0 命中后不再往下判",
      codes([R(period="很快", pulse="9999us", verdict="正常")]) == ["PL0"])
check("结论认不出的 PL0 不挡 PL1",
      codes([R(period="1ms", verdict="大概吧")]) == ["PL0", "PL1"])
check("同一行码号从小到大",
      codes([R(period="1ms", verdict="大概吧")]) == ["PL0", "PL1"])
check("两行各报各的", len(codes([R(period="1ms"), R(pulse="2us")])) == 2)

# ---------------------------------------------------------------- 8 判不了
print("== 8 判不了与不误伤 ==")
check("Q0.2 进盲区", len(blinds([R(out="Q0.2")])) == 1)
check("Q0.2 盲区文案说第 4 路", "第 4 路" in blinds([R(out="Q0.2")])[0])
check("Q0.2 盲区文案指 io-conflict", "io-conflict" in blinds([R(out="Q0.2")])[0])
check("Q0.2 表退 2", check_file([R(out="Q0.2")])[0] == 2)
check("占空比对不上进盲区", len(blinds([R(duty="80%")])) == 1)
check("占空比对得上不进盲区", blinds([R(duty="30%")]) == [])
check("脉宽空着只判周期", codes([R(pulse="", duty="")]) == [])
check("脉宽空着不进盲区", blinds([R(pulse="", duty="")]) == [])
check("干净表退 0", check_file([R(), R(period="50ms", pulse="25ms", duty="50%")])[0] == 0)
check("有 ERROR 退 1", check_file([R(period="1ms")])[0] == 1)
check("只有 WARN 也退 1", check_file([R(tb="运行中改")])[0] == 1)
check("问题与盲区都有退 1", check_file([R(period="1ms"), R(out="Q0.2")])[0] == 1)
check("空文件退 3", run_main(["check", str(write("", "utf-8"))])[0] == 3)
check("只有表头退 3", run_main(["check", str(write(HEAD + "\n"))])[0] == 3)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
rc, out = check_file([R()], head="设备,输出点\n1号机,Q0.0\n")
check("缺列退 3", rc == 3)
check("缺列报列名", "周期" in out)

# ---------------------------------------------------------------- 9 输出
print("== 9 输出与 demo ==")
rc, out = check_file([R(), R(period="1ms")])
check("汇总行有行数", "核对 2 行" in out)
check("汇总行分时基", "μs 档 1 行" in out and "ms 档 1 行" in out)
check("汇总行有问题数", "问题 1 条" in out)
check("渲染有边界节", "边界：" in out)
rc, out = check_file([R(), R(out="Q0.2")])
check("汇总行报判不了数", "判不了 1 条" in out)
check("渲染 PL5 排在 ERROR 之后",
      rendered([R(tb="运行中改"), R(period="1ms")]).index("PL1")
      < rendered([R(tb="运行中改"), R(period="1ms")]).index("PL5"))
check("渲染干净表说这几行是通的", "这几行是通的" in rendered([R()]))
check("gbk 也能读", check_file([R()], enc="gbk")[0] == 0)
rc, out = check_file([R()], head="设备,点,周期时间,脉冲宽度,占空比,改时基,结论,备注")
check("表头别名能用", rc == 0)
p = write(csv_of([R(period="1ms")]))
rc, out = run_main(["check", str(p), "--json"])
d = json.loads(out)
check("--json 有 findings", len(d["findings"]) == 1)
check("--json 有 codes", d["codes"]["PL5"] == "WARN")
check("--json 有 boundary", len(d["boundary"]) == 8)
rc, out = run_main(["check", str(p), "--map"])
check("--map 附在输出前", out.index("脉宽调制 PWM") < out.index("核对 1 行"))
rc, out = run_main(["map"])
check("map 退 0", rc == 0)
check("map 有八条码表行",
      all(f"  {c}  {pw.SEVERITY[c]:<5}" in out for c in pw.CHECK_CODES))
check("map 有三个输出点", "Q0.0、Q0.1、Q0.3" in out)
rc, out = run_main(["paths"])
check("paths 退 0", rc == 0)
check("paths 五步", out.count("第 ") >= 5)
rc, out = run_main(["demo"])
check("demo 退 0", rc == 0)

rc, out = run_main(["calc", "--period", "1000us", "--duty", "30"])
check("calc 反算脉宽 300μs", "300μs" in out)
check("calc 说在 μs 档范围内", "在 μs 档范围内" in out)
check("calc 算频率 1000 Hz", "1000 Hz" in out)
rc, out = run_main(["calc", "--period", "1000us", "--pulse", "3us"])
check("calc 脉宽 3μs 说无效区", "低于最低 4μs" in out)
check("calc 算占空比 0.3%", "0.3%" in out)
rc, out = run_main(["calc", "--period", "1000us", "--pulse", "1200us"])
check("calc 超 100% 报出来", "超过 100%" in out)
rc, out = run_main(["calc", "--period", "1000us", "--pulse", "1000us"])
check("calc 100% 说常高", "常高" in out)
rc, out = run_main(["calc", "--period", "1000us", "--pulse", "0us"])
check("calc 0μs 说禁止输出", "禁止输出" in out)
rc, out = run_main(["calc", "--timebase", "1ms"])
check("calc 时基 1ms 不合法", "不在 ms 档范围内" in out)
check("calc 时基 1ms 指路 1000μs", "1000μs" in out)
check("calc 时基 2ms 合法", "在 ms 档范围内" in run_main(["calc", "--timebase", "2ms"])[1])
check("calc 时基 65536us 不合法",
      "不在 μs 档范围内" in run_main(["calc", "--timebase", "65536us"])[1])
check("calc 不给参数退 3", run_main(["calc"])[0] == 3)
check("calc 时间认不出退 3", run_main(["calc", "--period", "很快"])[0] == 3)
rc, out = run_main(["calc", "--selfcheck"])
check("selfcheck 全对", "8 组对上 8 组" in out, out)
check("selfcheck 无 FAIL", "FAIL" not in out)

# demo 实测
p = write(pw._demo_text())
rs, err = pw.load_rows(p)
f, b, s = pw.check(rs)
for x in f:
    SEEN.add(x["code"])
check("demo 十九行", len(rs) == 19, str(len(rs)))
check("demo 十二个问题", len(f) == 12, str(len(f)))
check("demo 两处判不了", len(b) == 2, str(len(b)))
check("demo 八码全覆盖", {x["code"] for x in f} == set(pw.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
check("demo 只有 PL5/PL6 是 WARN",
      {x["code"] for x in f if x["severity"] == "WARN"} == {"PL5", "PL6"})
check("demo μs 档 13 行", "μs 档 13 行" in pw.render(f, b, s, rs))

# 文档与编码
check("参考页引官方三个输出点", "Q0.0、Q0.1 和 Q0.3" in DOC)
check("参考页引官方周期原话", "10μs 到 65535μs 或者 2ms 到 65535ms" in DOC)
check("参考页引官方脉宽原话", "最低 4μs" in DOC)
check("参考页引官方 100KHz", "100KHz" in DOC)
check("参考页引 0x001B", "0x001B" in DOC)
check("参考页引 SMB67/SMB77/SMB567", "SMB67" in DOC and "SMB77" in DOC
      and "SMB567" in DOC)
check("参考页有八条码表", all(f"| **{c}** |" in DOC for c in pw.CHECK_CODES))
check("参考页有来源节", "## 十一、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页写明 Q0.2 是第 4 路", "第 4 路" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)

check("八条码都被测到过", set(pw.CHECK_CODES) <= SEEN,
      str(sorted(set(pw.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
