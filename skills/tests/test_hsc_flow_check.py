#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hsc_flow_check.py —— 用高速脉冲测瞬时流量核对的回归（纯离线）。

钉十类事：

1. 常量：模式 0~12 与单相、16#C8 的四个位位置（bit7/bit6/bit3/bit2~0）、三种初始化、
   SMB34 的 1~255、滤波上限公式的 200 kHz 封顶、十条码全部 ERROR、十条 BOUNDARY、
   十四列别名齐全。
2. 解析：模式（`单相` 归 0、13 认不出）、控制字（`16#C8` / `C8` / `0xC8` 都认，
   裸十进制 `200` 拒绝）、初始化（`不止一次` 归调了两次、`SM0.0` 归错）、周期
   （`0.25s` 归 250 ms）、期望流量（`100 ml/s` 里的 s 不该被当成秒）、差值（负号）、
   当量（`pulse/L` 与 `pulse/ml` 要分开）、滤波（μs 与 ms 差 1000 倍、没单位要标出来）、
   结论。
3. 算式：f = Δ/(T/1000)、q = f/当量、f_max = 1/(2×滤波) 且封顶 200 kHz。
4. 逐码：HF0~HF9 每条单独命中一次（HF2 三种、HF3 两种），并核对文案引的官方原话。
5. 判定顺序：HF7 压 HF6；HF6 压 HF1；HF1 压 HF2；HF2 压 HF4；HF4 压 HF5；
   HF5 压 HF3；HF3 压 HF9；HF9 压 HF8；HF0 压全部。
6. 盲区：逐列「不确定」十种、没填期望流量、滤波没写单位。
7. 不误伤：`单相` / `C8` / `0.25s` / `100 ml/s` / 差值为 0 / 滤波 3.2 μs 都干净。
8. 输出：干净表退 0、盲区表退 2、有问题退 1、没有 WARN 这一档、`--json` 与 `--map`、
   `calc` 子命令。
9. demo 44 行覆盖全部十条码、二十二条问题、十二条盲区。
10. 读表、文档一致、只读。

跑法：python tests/test_hsc_flow_check.py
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

import hsc_flow_check as hf  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "hsc-flow.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "hsc_flow_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="hfchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "流量计", "HSC 模式", "控制字 SMB37", "初始化方式", "中断周期 ms",
        "SMB34 写入值 ms", "每周期更新初始值", "计数差值", "脉冲当量", "期望流量",
        "输入滤波", "结论", "备注"]
ORDER = ["seg", "tag", "mode", "cw", "init", "period", "smb", "upd",
         "delta", "ppu", "expect", "filt", "verdict", "note"]

BASE = dict(tag="FT101", mode="0", cw="16#C8", init="SM0.1 一次", period="250",
            smb="250", upd="是", delta="2500", ppu="100", expect="100",
            filt="6.4 μs", verdict="正常", note="")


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
            code = hf.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(HF\d+)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hf.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def line_of(out: str, code: str) -> str:
    for line in out.splitlines():
        if re.match(rf"\s*\[(?:ERROR|WARN)\]\s+{code}\b", line):
            return line
    return ""


# ================================================================ 1 常量
check("模式号 0 到 12", hf.HSC_MODES == tuple(range(13)), str(hf.HSC_MODES))
check("单相就是模式 0", hf.MODE_SINGLE == 0)
check("bit7 是启用", hf.CW_ENABLE == 0x80)
check("bit6 是更新初始值", hf.CW_UPDATE_CV == 0x40)
check("bit3 是增计数", hf.CW_DIR_UP == 0x08)
check("bit2~0 是模式号", hf.CW_MODE_MASK == 0x07)
check("16#C8 三个位都置了",
      0xC8 & hf.CW_ENABLE and 0xC8 & hf.CW_UPDATE_CV
      and 0xC8 & hf.CW_DIR_UP)
check("16#C8 的模式位是 0", (0xC8 & hf.CW_MODE_MASK) == 0)
check("16#C8 与原文三个描述一一对应",
      [bool(0xC8 & hf.CW_ENABLE), bool(0xC8 & hf.CW_UPDATE_CV),
       bool(0xC8 & hf.CW_DIR_UP)] == [True, True, True])
check("三种初始化加一档", len(hf.INITS) == 4, str(hf.INITS))
check("SMB34 下限 1", hf.PERIOD_MIN == 1.0)
check("SMB34 上限 255", hf.PERIOD_MAX == 255.0)
check("滤波上限封顶 200 kHz", hf.FILTER_CAP_HZ == 200000.0)
check("容差是本包给的 1%", hf.TOL == 0.01)
check("三种结论", len(hf.VERDICTS) == 3)
check("十条码", len(hf.CHECK_CODES) == 10, str(hf.CHECK_CODES))
check("码号是 HF0 到 HF9",
      hf.CHECK_CODES == tuple(f"HF{i}" for i in range(10)))
check("十条码全是 ERROR",
      all(hf.SEVERITY[c] == "ERROR" for c in hf.CHECK_CODES),
      str({c: hf.SEVERITY[c] for c in hf.CHECK_CODES}))
check("一条 WARN 都没有",
      not any(hf.SEVERITY[c] == "WARN" for c in hf.CHECK_CODES))
check("十条边界", len(hf.BOUNDARY) == 10, str(len(hf.BOUNDARY)))
check("边界里没有粗体", all("**" not in b for b in hf.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in hf.BOUNDARY))
check("边界里点明 hsc_check 的分工",
      any("hsc_check.py" in b for b in hf.BOUNDARY))
check("边界里点明 int_check 的分工",
      any("int_check.py" in b for b in hf.BOUNDARY))
check("边界里点明模拟量流量计不走这条链",
      any("analog-cfg.md" in b for b in hf.BOUNDARY))
check("十四列别名", len(hf.COL_ALIAS) == 14, str(len(hf.COL_ALIAS)))
check("每个码都有说明", all(c in hf._CODE_DESC for c in hf.CHECK_CODES))
check("文档十个二级标题", len(re.findall(r"^## ", DOC, re.M)) == 10,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档码表十行", all(f"| {c} |" in DOC for c in hf.CHECK_CODES))

# ================================================================ 2 解析
P = hf
check("模式：0", P.parse_mode("0")[0] == 0)
check("模式：模式0", P.parse_mode("模式0")[0] == 0)
check("模式：单相归 0", P.parse_mode("单相")[0] == 0)
check("模式：单相计数归 0", P.parse_mode("单相计数")[0] == 0)
check("模式：9", P.parse_mode("9")[0] == 9)
check("模式：10", P.parse_mode("10")[0] == 10)
check("模式：12 认得出", P.parse_mode("12")[0] == 12)
check("模式：13 认不出", P.parse_mode("13")[1] is not None)
check("模式：看情况认不出", P.parse_mode("看情况")[1] is not None)
check("模式：不确定", P.parse_mode("不确定")[0] == "不确定")
check("模式：留空", P.parse_mode("") == (None, None))

check("控制字：16#C8", P.parse_cw("16#C8")[0] == 0xC8)
check("控制字：C8", P.parse_cw("C8")[0] == 0xC8)
check("控制字：0xC8", P.parse_cw("0xC8")[0] == 0xC8)
check("控制字：小写也认", P.parse_cw("16#c8")[0] == 0xC8)
check("控制字：16#88", P.parse_cw("16#88")[0] == 0x88)
check("控制字：16#C9", P.parse_cw("16#C9")[0] == 0xC9)
check("控制字：裸十进制 200 拒绝", P.parse_cw("200")[1] is not None)
check("控制字：两位裸十进制 88 也拒绝", P.parse_cw("88")[1] is not None,
      str(P.parse_cw("88")))
check("控制字：裸十进制那句说清为什么",
      "分不清" in (P.parse_cw("200")[1] or ""))
check("控制字：16# 后面空认不出", P.parse_cw("16#")[1] is not None)
check("控制字：不确定", P.parse_cw("不确定")[0] == "不确定")
check("控制字：留空", P.parse_cw("") == (None, None))

check("初始化：SM0.1 一次", P.parse_init("SM0.1 一次")[0] == "SM0.1 一次")
check("初始化：只写 SM0.1", P.parse_init("SM0.1")[0] == "SM0.1 一次")
check("初始化：初次扫描归 SM0.1", P.parse_init("初次扫描")[0] == "SM0.1 一次")
check("初始化：SM0.0", P.parse_init("SM0.0")[0] == "SM0.0")
check("初始化：常ON 归 SM0.0", P.parse_init("常ON")[0] == "SM0.0")
check("初始化：调了两次", P.parse_init("调了两次")[0] == "调了两次")
check("初始化：不止一次归两次", P.parse_init("不止一次")[0] == "调了两次")
check("初始化：不止一次不被「一次」吃掉",
      P.parse_init("不止一次")[0] == "调了两次",
      str(P.parse_init("不止一次")))
check("初始化：不确定", P.parse_init("不确定")[0] == "不确定")
check("初始化：看情况认不出", P.parse_init("看情况")[1] is not None)

check("周期：250", P.parse_ms("250", "x")[0] == 250.0)
check("周期：250ms", P.parse_ms("250ms", "x")[0] == 250.0)
check("周期：0.25s 归 250", P.parse_ms("0.25s", "x")[0] == 250.0)
check("周期：不确定", P.parse_ms("不确定", "x")[0] == "不确定")
check("周期：很快认不出", P.parse_ms("很快", "x")[1] is not None)

check("期望：100", P.parse_num("100", "x")[0] == 100.0)
check("期望：100 ml/s 里的 s 不当秒",
      P.parse_num("100 ml/s", "x")[0] == 100.0,
      str(P.parse_num("100 ml/s", "x")))
check("期望：不确定", P.parse_num("不确定", "x")[0] == "不确定")
check("期望：很多认不出", P.parse_num("很多", "x")[1] is not None)

check("差值：2500", P.parse_delta("2500")[0] == 2500)
check("差值：负号认", P.parse_delta("-100")[0] == -100)
check("差值：正号认", P.parse_delta("+50")[0] == 50)
check("差值：五万认不出", P.parse_delta("五万")[1] is not None)
check("差值：不确定", P.parse_delta("不确定")[0] == "不确定")

check("当量：100 默认 pulse/ml", P.parse_ppu("100")[0]["unit"] == "pulse/ml")
check("当量：100 的值", P.parse_ppu("100")[0]["v"] == 100.0)
check("当量：pulse/L 认得出", P.parse_ppu("100 pulse/L")[0]["unit"] == "pulse/L")
check("当量：pulse/ml 认得出",
      P.parse_ppu("1 pulse/ml")[0]["unit"] == "pulse/ml")
check("当量：pulse/ml 不被 /l 抢走",
      P.parse_ppu("1 pulse/ml")[0]["unit"] == "pulse/ml")
check("当量：很多认不出", P.parse_ppu("很多")[1] is not None)
check("当量：不确定", P.parse_ppu("不确定")[0]["v"] == "不确定")

check("滤波：6.4 μs", P.parse_filter("6.4 μs")[0]["us"] == 6.4)
check("滤波：200us", P.parse_filter("200us")[0]["us"] == 200.0)
check("滤波：200us 认得出单位", P.parse_filter("200us")[0]["ok"] is True)
check("滤波：1.6ms 归 1600 μs",
      P.parse_filter("1.6ms")[0]["us"] == 1600.0,
      str(P.parse_filter("1.6ms")))
check("滤波：毫秒中文", P.parse_filter("0.2 毫秒")[0]["us"] == 200.0)
check("滤波：没写单位要标出来", P.parse_filter("6.4")[0]["ok"] is False)
check("滤波：没写单位仍给数", P.parse_filter("6.4")[0]["us"] == 6.4)
check("滤波：不确定", P.parse_filter("不确定")[0]["us"] == "不确定")
check("滤波：长一点认不出", P.parse_filter("长一点")[1] is not None)

check("更新：是", P.parse_yesno_like("是")[0] == "是")
check("更新：调了归是", P.parse_yesno_like("调了")[0] == "是")
check("更新：否", P.parse_yesno_like("否")[0] == "否")
check("更新：没调归否", P.parse_yesno_like("没调")[0] == "否")
check("更新：不确定", P.parse_yesno_like("不确定")[0] == "不确定")
check("更新：看情况认不出", P.parse_yesno_like("看情况")[1] is not None)

check("结论：正常", P.parse_verdict("正常")[0] == "正常")
check("结论：有风险", P.parse_verdict("有风险")[0] == "有风险")
check("结论：说不好认不出", P.parse_verdict("说不好")[1] is not None)

# ================================================================ 3 算式
check("频率：2500 个 / 250 ms = 10000 Hz",
      abs(hf.freq_hz(2500, 250) - 10000.0) < 1e-9, str(hf.freq_hz(2500, 250)))
check("频率：分子为 0", hf.freq_hz(0, 250) == 0.0)
check("流量：10000 / 100 = 100 ml/s",
      abs(hf.flow_ml_s(2500, 250, 100) - 100.0) < 1e-9)
check("流量：当量翻倍流量减半",
      abs(hf.flow_ml_s(2500, 250, 200) - 50.0) < 1e-9)
check("流量：周期翻倍流量减半",
      abs(hf.flow_ml_s(2500, 500, 100) - 50.0) < 1e-9)
check("滤波上限：6.4 μs 是 78.125 kHz",
      abs(hf.filter_max_hz(6.4) - 78125.0) < 1e-6,
      str(hf.filter_max_hz(6.4)))
check("滤波上限：6.4 ms 是 78.125 Hz",
      abs(hf.filter_max_hz(6400) - 78.125) < 1e-9)
check("滤波上限：0.2 μs 被 200 kHz 压住",
      hf.filter_max_hz(0.2) == 200000.0, str(hf.filter_max_hz(0.2)))
check("滤波上限：0 返回 0", hf.filter_max_hz(0) == 0.0)
check("滤波上限：负值返回 0", hf.filter_max_hz(-1) == 0.0)

# ================================================================ 4 逐码
c, o = run(table(rl(seg=1)))
check("干净行退 0", c == 0, f"{c} {o.splitlines()[0]}")
check("干净行说这条链是通的", "这条链是通的" in o)

c, o = run(table(rl(seg=1, mode="看情况")))
check("HF0 模式认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, cw="200")))
check("HF0 控制字认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, init="看情况")))
check("HF0 初始化认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, delta="五万")))
check("HF0 差值认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, ppu="很多")))
check("HF0 当量认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, filt="长一点")))
check("HF0 滤波认不出", codes(o) == {"HF0"})
c, o = run(table(rl(seg=1, verdict="说不好")))
check("HF0 结论认不出", codes(o) == {"HF0"})

c, o = run(table(rl(seg=1, ppu="0")))
check("HF7 当量为 0", codes(o) == {"HF7"})
check("HF7 文案说是除数", "除数" in line_of(o, "HF7"))
c, o = run(table(rl(seg=1, ppu="100 pulse/L")))
check("HF7 当量单位是 pulse/L", codes(o) == {"HF7"})
check("HF7 文案引公式里的 pulse/ml",
      "pulse/ml" in line_of(o, "HF7"))
check("HF7 文案说差 1000 倍", "1000 倍" in line_of(o, "HF7"))

c, o = run(table(rl(seg=1, init="SM0.0")))
check("HF6 用 SM0.0 调用", codes(o) == {"HF6"})
check("HF6 文案引「SM0.1」", "SM0.1" in line_of(o, "HF6"))
check("HF6 文案引「引起运行错误」",
      "引起运行错误" in line_of(o, "HF6"))
c, o = run(table(rl(seg=1, init="调了两次")))
check("HF6 调了两次", codes(o) == {"HF6"})

c, o = run(table(rl(seg=1, mode="9")))
check("HF1 模式 9", codes(o) == {"HF1"})
check("HF1 文案引「流量计适用于单相计数」",
      "流量计适用于单相计数" in line_of(o, "HF1"))
c, o = run(table(rl(seg=1, mode="3")))
check("HF1 模式 3", codes(o) == {"HF1"})

c, o = run(table(rl(seg=1, cw="16#88")))
check("HF2 缺更新初始值位", codes(o) == {"HF2"})
check("HF2 文案引「更新初始值」", "更新初始值" in line_of(o, "HF2"))
c, o = run(table(rl(seg=1, cw="16#C9")))
check("HF2 模式位与模式列不符", codes(o) == {"HF2"})
check("HF2 文案点名低三位", "低三位" in line_of(o, "HF2"))
c, o = run(table(rl(seg=1, cw="16#C0")))
check("HF2 缺增计数位", codes(o) == {"HF2"})
check("HF2 文案引「设定计数方向为增计数」",
      "设定计数方向为增计数" in line_of(o, "HF2"))

c, o = run(table(rl(seg=1, upd="否")))
check("HF4 没更新初始值", codes(o) == {"HF4"})
check("HF4 文案引「需要更新高速计数器」",
      "需要更新高速计数器" in line_of(o, "HF4"))
c, o = run(table(rl(seg=1, upd="没调")))
check("HF4 没调也报", codes(o) == {"HF4"})

c, o = run(table(rl(seg=1, delta="-100")))
check("HF5 差值为负", codes(o) == {"HF5"})
check("HF5 文案给出三种来历", "三种" in line_of(o, "HF5")
      or "三个地方" in line_of(o, "HF5"))

c, o = run(table(rl(seg=1, period="250", smb="100")))
check("HF3 周期与 SMB34 不一致", codes(o) == {"HF3"})
check("HF3 文案引「每隔250ms」", "每隔250ms" in line_of(o, "HF3"))
c, o = run(table(rl(seg=1, period="500", smb="500")))
check("HF3 周期超出 255", codes(o) == {"HF3"})
check("HF3 文案说 SMB34 是字节",
      "字节" in line_of(o, "HF3"))

c, o = run(table(rl(seg=1, filt="6.4 ms")))
check("HF9 滤波不够", codes(o) == {"HF9"})
check("HF9 文案给出上限值", "78.1" in line_of(o, "HF9"),
      line_of(o, "HF9"))
check("HF9 文案引公式", "1/(2×滤波时间)" in line_of(o, "HF9"))
c, o = run(table(rl(seg=1, period="200", smb="200", delta="400", ppu="200",
                    expect="10", filt="1.6 ms")))
check("HF9 换一组数也报", codes(o) == {"HF9"})

c, o = run(table(rl(seg=1, expect="999")))
check("HF8 与期望值对不上", codes(o) == {"HF8"})
check("HF8 文案把算式写出来", "÷ 当量" in line_of(o, "HF8"))
check("HF8 文案声明容差是本包给的",
      "本包给的工程判断" in line_of(o, "HF8"))
c, o = run(table(rl(seg=1, ppu="110", expect="100")))
check("HF8 当量偏一点也报", codes(o) == {"HF8"})

# ================================================================ 5 判定顺序
c, o = run(table(rl(seg=1, ppu="0", init="SM0.0")))
check("HF7 压 HF6", codes(o) == {"HF7"}, str(codes(o)))
c, o = run(table(rl(seg=1, init="SM0.0", mode="9")))
check("HF6 压 HF1", codes(o) == {"HF6"})
c, o = run(table(rl(seg=1, mode="9", cw="16#88")))
check("HF1 压 HF2", codes(o) == {"HF1"})
c, o = run(table(rl(seg=1, cw="16#88", upd="否")))
check("HF2 压 HF4", codes(o) == {"HF2"})
c, o = run(table(rl(seg=1, upd="否", delta="-100")))
check("HF4 压 HF5", codes(o) == {"HF4"})
c, o = run(table(rl(seg=1, delta="-100", period="250", smb="100")))
check("HF5 压 HF3", codes(o) == {"HF5"})
c, o = run(table(rl(seg=1, period="500", smb="500", filt="6.4 ms")))
check("HF3 压 HF9", codes(o) == {"HF3"})
c, o = run(table(rl(seg=1, filt="6.4 ms", expect="999")))
check("HF9 压 HF8", codes(o) == {"HF9"})
c, o = run(table(rl(seg=1, mode="看情况", ppu="0", init="SM0.0")))
check("HF0 压全部", codes(o) == {"HF0"}, str(codes(o)))
c, o = run(table(rl(seg=1, ppu="0", init="SM0.0", mode="9", cw="16#88",
                    upd="否", delta="-100", period="500", smb="100",
                    filt="6.4 ms", expect="999")))
check("一行只报第一处",
      o.count("[ERROR]") + o.count("[WARN]") == 1, o)

# ================================================================ 6 盲区
c, o = run(table(rl(seg=1, mode="不确定")))
check("模式不确定落盲区", c == 2 and "HSC 模式" in o, str(c))
c, o = run(table(rl(seg=1, cw="不确定")))
check("控制字不确定落盲区", c == 2 and "控制字 SMB37" in o, str(c))
c, o = run(table(rl(seg=1, init="不确定")))
check("初始化不确定落盲区", c == 2 and "初始化方式" in o, str(c))
c, o = run(table(rl(seg=1, period="不确定")))
check("周期不确定落盲区", c == 2 and "中断周期" in o, str(c))
c, o = run(table(rl(seg=1, smb="不确定")))
check("SMB34 不确定落盲区", c == 2 and "SMB34 写入值" in o, str(c))
c, o = run(table(rl(seg=1, upd="不确定")))
check("更新不确定落盲区", c == 2 and "每周期更新初始值" in o, str(c))
c, o = run(table(rl(seg=1, delta="不确定")))
check("差值不确定落盲区", c == 2 and "计数差值" in o, str(c))
c, o = run(table(rl(seg=1, ppu="不确定")))
check("当量不确定落盲区", c == 2 and "脉冲当量" in o, str(c))
c, o = run(table(rl(seg=1, filt="不确定")))
check("滤波不确定落盲区", c == 2 and "输入滤波" in o, str(c))
c, o = run(table(rl(seg=1, verdict="不确定")))
check("结论不确定落盲区", c == 2 and "结论" in o, str(c))
c, o = run(table(rl(seg=1, expect="不确定")))
check("期望流量不确定落盲区", c == 2 and "期望流量" in o, str(c))
c, o = run(table(rl(seg=1, expect="")))
check("没填期望流量落盲区", c == 2 and "没填期望流量" in o, str(c))
c, o = run(table(rl(seg=1, filt="6.4")))
check("滤波没写单位落盲区", c == 2 and "没写单位" in o, str(c))
check("滤波没单位那句说清差 1000 倍", "1000 倍" in o)
c, o = run(table(rl(seg=1)))
check("干净行不落盲区", "盲区 0 条" in o, o.splitlines()[0])

# ================================================================ 7 不误伤
c, o = run(table(rl(seg=1, mode="单相")))
check("模式写单相干净", c == 0, str(c))
c, o = run(table(rl(seg=1, cw="C8")))
check("控制字写 C8 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, cw="0xC8")))
check("控制字写 0xC8 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, period="0.25s", smb="250")))
check("周期写 0.25s 干净", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, expect="100 ml/s")))
check("期望带单位干净", c == 0, str(c))
c, o = run(table(rl(seg=1, delta="0", expect="0")))
check("差值为 0 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, ppu="1 pulse/ml", expect="10000")))
check("当量写 1 pulse/ml 干净", c == 0, f"{c} {o.splitlines()[0]}")
c, o = run(table(rl(seg=1, filt="3.2 μs")))
check("滤波 3.2 μs 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, delta="100", ppu="4", filt="0.8 ms")))
check("滤波 0.8 ms 配低频干净", c == 0, str(c))
c, o = run(table(rl(seg=1, init="SM0.1")))
check("初始化只写 SM0.1 干净", c == 0, str(c))
c, o = run(table(rl(seg=1, period="100", smb="100", delta="1000", ppu="50",
                    expect="200")))
check("换一套周期与当量干净", c == 0, str(c))

# ================================================================ 8 输出
c, o = run(table(rl(seg=1, upd="否"), rl(seg=2, delta="-100")))
check("有问题退 1", c == 1)
check("先说核对行数", o.splitlines()[0].startswith("核对 2 行"))
check("问题按行号排序", o.find("第 1 行") < o.find("第 2 行"))
check("输出里没有 WARN", "[WARN]" not in o)
check("输出里没有粗体", "**" not in o)
c, o = run(table(rl(seg=1, upd="否"), rl(seg=2, mode="不确定")))
check("盲区段标题写明不是通过", "不是通过" in o, o.splitlines()[:3])
c, o = run(table(rl(seg=1, mode="不确定")))
check("只有盲区时退 2", c == 2)
check("只有盲区时没有问题段", "问题：" not in o)
c, o = run(table(rl(seg=1, upd="否"), rl(seg=2, mode="不确定")))
check("有问题又有盲区时两段都打", "问题：" in o and "盲区（不是通过" in o)

c, o = run(table(rl(seg=1, upd="否")), "--json")
data = json.loads(o)
check("--json 有 rows", data["rows"] == 1)
check("--json 有 findings", len(data["findings"]) == 1)
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 10)
check("--json 有 codes", len(data["codes"]) == 10)
check("--json 里没有 WARN",
      all(v != "WARN" for v in data["codes"].values()))
c, o = run(table(rl(seg=1)), "--map")
check("--map 先打说明", "用高速输入脉冲测定瞬时流量" in o)
check("--map 之后再打核对", "核对 1 行" in o)

c, o = call("map")
check("map 退 0", c == 0)
check("map 提三段", "三段" in o)
check("map 提 16#C8", "16#C8" in o)
check("map 拆位到 bit7/bit6/bit3",
      "bit7" in o and "bit6" in o and "bit3" in o)
check("map 提脉冲当量单位", "pulse/ml" in o and "pulse/L" in o)
check("map 列十条码", all(cc in o for cc in hf.CHECK_CODES))
check("map 写明退出码 2 不是通过", "退出码 2 不是通过" in o)
check("map 里没有粗体", "**" not in o)
c, o = call("paths")
check("paths 退 0", c == 0)
check("paths 有三段", "第一段" in o and "第三段" in o)
check("paths 提典型误判", "典型误判" in o)
check("paths 里有算式", "÷" in o)
check("paths 里没有粗体", "**" not in o)

c, o = call("calc", "--period", "250", "--delta", "2500", "--ppu", "100")
check("calc 退 0", c == 0)
check("calc 给出频率", "10000 pulse/s" in o, o)
check("calc 给出流量", "100 ml/s" in o)
check("calc 给出 L/min", "6 L/min" in o, o)
check("calc 列出滤波各档", "6.4 μs" in o and "6.4 ms" in o)
c, o = call("calc", "--period", "0", "--delta", "100", "--ppu", "100")
check("calc 周期为 0 退 3", c == 3)

# ================================================================ 9 demo
c, o = call("demo")
lines = [l for l in o.splitlines() if l.strip()]
check("demo 是 CSV", lines[0].startswith("段号,"))
check("demo 四十四行数据", len(lines) - 1 == 44, str(len(lines) - 1))
check("demo 十四列", all(len(l.split(",")) == 14 for l in lines),
      str(sorted({len(l.split(",")) for l in lines})))
c2, o2 = run(o)
check("demo 有问题退 1", c2 == 1, str(c2))
check("demo 二十二条问题", "问题 22 条" in o2, o2.splitlines()[0])
check("demo 十二条盲区", "盲区 12 条" in o2, o2.splitlines()[0])
check("demo 覆盖全部十条码", codes(o2) == set(hf.CHECK_CODES),
      str(sorted(codes(o2))))
check("demo 四十四行都被核对", "核对 44 行" in o2, o2.splitlines()[0])

# ================================================================ 10 读表与只读
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hf.main(["check", str(p_empty)])
check("空文件退 3", rc == 3, str(rc))
check("空文件说没内容", "没有内容" in buf.getvalue())

p_hdr = TMP / "hdr.csv"
p_hdr.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hf.main(["check", str(p_hdr)])
check("只有表头退 3", rc == 3)
check("只有表头说没有数据行", "没有数据行" in buf.getvalue())

p_miss = TMP / "miss.csv"
p_miss.write_text("段号,结论\n1,正常\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hf.main(["check", str(p_miss)])
check("缺列退 3", rc == 3)
check("缺列点名中文", "HSC 模式" in buf.getvalue(), buf.getvalue())
check("缺列提到 COL_ALIAS", "COL_ALIAS" in buf.getvalue())

buf_alias = "\n".join([
    "段号,位号,模式,控制字,HDEF,周期,SMB34,更新,脉冲数,当量,应为,滤波,判断,备注",
    "1,FT101,0,16#C8,SM0.1 一次,250,250,是,2500,100,100,6.4 μs,正常,"]) + "\n"
c, o = run(buf_alias)
check("别名列名能读", c == 0, f"{c} {o.splitlines()[0]}")

c, o = run(table(rl(seg=1)), enc="gbk")
check("gbk 能读", c == 0, str(c))
c, o = run(table(rl(seg=1)), enc="utf-8-sig")
check("带 BOM 能读", c == 0, str(c))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = hf.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3)
check("文件不存在点名路径", "文件不存在" in buf.getvalue())

src_bytes = (ROOT / "scripts" / "hsc_flow_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
check("源码不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("源码不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("源码不读 .smart", ".smart" not in SRC)
check("源码不启动进程", "subprocess" not in SRC)
doc_bytes = (ROOT / "references" / "hsc-flow.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("参考页提页号", "materialaggregation_460" in DOC)
check("参考页提文档号 79684513", "79684513" in DOC)
check("参考页引公式", "瞬时流量(ml/s)=脉冲频率（pulse/s）÷脉冲当量（pulse/ml）" in DOC)
check("参考页引「流量计适用于单相计数」",
      "流量计适用于单相计数" in DOC)
check("参考页引「需要更新高速计数器」", "需要更新高速计数器" in DOC)
check("参考页引「HDEF」那句", "只能调用一次" in DOC)
check("参考页记下 16#C8 是 1100 1000", "1100 1000" in DOC)
check("参考页记下 bit6 是更新初始值", "bit6" in DOC)
check("参考页明写跨代那条",
      "HSC 没有旁路输入滤波" in DOC)
check("参考页与 hsc-check 对照", "hsc-check.md" in DOC)
check("参考页与 int-check 对照", "int-check.md" in DOC)
check("参考页明写容差是工程判断", "不是官方给的数" in DOC)
check("十个码全部被测试命中过",
      set(hf.CHECK_CODES) <= SEEN,
      str(sorted(set(hf.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
