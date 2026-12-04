#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_s7_200_migrate_check.py —— S7-200 到 SMART 移植核对的回归（纯离线）。

钉十类事：

1. 常量：五种来源、bit6 两个极性、16#E0、65,535 / 100,000 / 500us 三个阈值、
   十条码且全是 ERROR、十条 BOUNDARY、十三列别名齐全。
2. 解析：来源（`PLS` 裸写要认不出、`MAP库` 要认成 MAP、`多段` 先于裸 PLS）、
   控制字（`16#88` 是十六进制、`197` 是十进制、`C5` 不带前缀也认）、
   周期或频率（必须带单位、`500ms` 不能被当成 500 秒、`μs` 与 `us` 等价）、
   纯数值、方向（`0=反向` 认成 0）、测量系统、指令名归一（去括号里的模式）。
3. 逐码：PM0~PM9 每条单独命中一次，并核对文案引的官方原话。
4. 判定先后：PM9 压 PM3；PM1 压 PM4（同一个 16#A0 两处都错，两条都报）；PM6 压 PM7；
   PM0 压全部；来源不确定时整行不判。
5. 不误伤：干净的 PLS 单段 / 多段 / PWM / EM253 / MAP 五行都退 0；
   `65535Hz` 不报、`100000Hz` 只报单段上限不报硬件上限；`AXISx_GOTO（模式1）` 认得出。
6. 盲区：来源不确定、控制字空、频率没单位、段终频空、方向空、位置为 0、
   测量系统空（MAP 与 EM253 各一条）。
7. 输出：干净退 0、只有盲区退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 会前置说明。
8. calc：周期换频率、Ts 与加速度、Ts 太短时的判定、缺参数退 3、频率为 0 退 3。
9. demo 三十一行覆盖全部十条码、十九条问题、八条判不了。
10. 读表、文档一致、只读。

跑法：python tests/test_s7_200_migrate_check.py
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

import s7_200_migrate_check as mg  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "s7-200-motion-migrate.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "s7_200_migrate_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="mgchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["轴或通道", "来源", "移植后指令", "控制字", "周期或频率", "段数",
        "段起频", "段终频", "段脉冲", "方向", "目标位置", "测量系统", "备注"]
ORDER = ["obj", "src", "ins", "cw", "rate", "segs", "f0", "f1", "pc",
         "dir", "pos", "eu", "note"]

BASE = dict(obj="Q0.0", src="PLS单段", ins="", cw="16#C5", rate="2Hz",
            segs="1", f0="", f1="", pc="", dir="", pos="", eu="", note="")

MULTI = dict(src="PLS多段", segs="2", cw="16#E0", rate="",
             f0="1000", f1="5000", pc="2000")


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
    rs, err = mg.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = mg.check(rs)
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
        code = mg.main(args)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("== 1 常量 ==")
check("六种来源", mg.SRCS == ("EM253", "MAP", "PLS单段", "PLS多段", "PWM", "不确定"),
      str(mg.SRCS))
check("PTO 来源两种", mg.PTO_SRCS == ("PLS单段", "PLS多段"), str(mg.PTO_SRCS))
check("向导来源两种", mg.GUIDE_SRCS == ("EM253", "MAP"), str(mg.GUIDE_SRCS))
check("SMART 里 PWM 是 0", mg.MODE_PWM == 0)
check("SMART 里 PTO 是 1", mg.MODE_PTO == 1)
check("模式位是 bit6", mg.BIT_MODE == 6)
check("多段控制字是 16#E0", mg.CW_MULTI == 0xE0, hex(mg.CW_MULTI))
check("单段上限 65,535", mg.SINGLE_MAX_HZ == 65535.0)
check("硬件上限 100 kHz", mg.HW_MAX_HZ == 100000.0)
check("Ts 下限 500 us", mg.TS_MIN_US == 500.0)
check("十条码", len(mg.CHECK_CODES) == 10, str(len(mg.CHECK_CODES)))
check("码名是 PM0~PM9", mg.CHECK_CODES == tuple(f"PM{i}" for i in range(10)),
      str(mg.CHECK_CODES))
check("十条全是 ERROR", all(mg.SEVERITY[c] == "ERROR" for c in mg.CHECK_CODES),
      str({c: mg.SEVERITY[c] for c in mg.CHECK_CODES}))
check("没有 WARN", "WARN" not in mg.SEVERITY.values())
check("十条 BOUNDARY", len(mg.BOUNDARY) == 10, str(len(mg.BOUNDARY)))
check("BOUNDARY 不含 markdown 粗体", not any("**" in b for b in mg.BOUNDARY))
check("BOUNDARY 不含裸「盲区」", not any("盲区" in b for b in mg.BOUNDARY))
check("BOUNDARY 末条是「永远成立」", "永远成立" in mg.BOUNDARY[-1])
check("码描述齐全", set(mg._CODE_DESC) == set(mg.CHECK_CODES))
check("码描述非空", all(mg._CODE_DESC[c].strip() for c in mg.CHECK_CODES))
check("严重度顺序表有三种", set(mg.SEVERITY_ORDER) == {"ERROR", "WARN", "INFO"})
check("列别名含 13 列", set(mg.COL_ALIAS) == set(ORDER), str(sorted(mg.COL_ALIAS)))
check("obj 别名含轴或通道", "轴或通道" in mg.COL_ALIAS["obj"])
check("src 别名含来源", "来源" in mg.COL_ALIAS["src"])
check("rate 别名含 SMW68", "SMW68" in mg.COL_ALIAS["rate"])
check("dir 别名含 Direction", "Direction" in mg.COL_ALIAS["dir"])
check("eu 别名含测量系统", "测量系统" in mg.COL_ALIAS["eu"])
check("PM0 描述讲五种来源", "EM253" in mg._CODE_DESC["PM0"])
check("PM1 描述讲 PTO 要 1", "PTO 要 1" in mg._CODE_DESC["PM1"])
check("PM2 描述讲周期不是频率", "周期不是频率" in mg._CODE_DESC["PM2"])
check("PM9 描述讲 100 kHz", "100 kHz" in mg._CODE_DESC["PM9"])
check("PM5 描述讲 500 us", "500 μs" in mg._CODE_DESC["PM5"])
check("PM7 描述讲 POSx_CLR", "POSx_CLR" in mg._CODE_DESC["PM7"])
check("PM8 描述讲方向翻转", "方向翻转" in mg._CODE_DESC["PM8"])

# ================================================================ 2 解析
print("== 2 解析：来源 ==")
for t, want in [("EM253", "EM253"), ("EM 253", "EM253"), ("em253", "EM253"),
                ("MAP", "MAP"), ("MAP库", "MAP"), ("MAP SERV", "MAP"),
                ("map库", "MAP"), ("PWM", "PWM"), ("pwm", "PWM"),
                ("PLS单段", "PLS单段"), ("PLS 单段", "PLS单段"),
                ("单段", "PLS单段"), ("PLS-单段", "PLS单段"),
                ("PLS多段", "PLS多段"), ("PLS 多段", "PLS多段"),
                ("多段", "PLS多段"), ("包络", "PLS多段"),
                ("不确定", "不确定"), ("不知道", "不确定"), ("?", "不确定")]:
    got, err = mg.parse_src(t)
    check(f"来源「{t}」→ {want}", got == want and err is None, f"{got} / {err}")

for t in ("PLS", "pls", "位置控制", "运动控制", "自由口"):
    got, err = mg.parse_src(t)
    check(f"来源「{t}」认不出", got is None and err is not None, f"{got}")
got, err = mg.parse_src("")
check("来源空要报错", got is None and "为空" in err, str(err))
got, err = mg.parse_src("  EM253  ")
check("来源去首尾空格", got == "EM253")

print("== 2 解析：控制字 ==")
for t, want in [("16#C5", 0xC5), ("C5", 0xC5), ("c5", 0xC5),
                ("16#05", 0x05), ("16#E0", 0xE0), ("0xC5", 0xC5),
                ("197", 197), ("88", 88), ("16#88", 0x88),
                ("16#8D", 0x8D), ("16#A0", 0xA0), ("16#A8", 0xA8),
                ("16#F0", 0xF0), ("255", 255), ("0", 0)]:
    got, err = mg.parse_cw(t)
    check(f"控制字「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, _ = mg.parse_cw("16#88")
check("16#88 是十六进制 136", got == 136, str(got))
got, _ = mg.parse_cw("88")
check("裸 88 是十进制 88", got == 88, str(got))
for t in ("16#", "GG", "256", "16#100", "-1", "1.5"):
    got, err = mg.parse_cw(t)
    check(f"控制字「{t}」认不出", got is None and err is not None, f"{got}")
got, err = mg.parse_cw("")
check("控制字空要报错", got is None and "为空" in err, str(err))

print("== 2 解析：周期或频率 ==")
got, err = mg.parse_rate("2Hz")
check("2Hz → 2", got["hz"] == 2.0 and got["unit"] == "HZ", str(got))
got, _ = mg.parse_rate("500ms")
check("500ms → 2 Hz", abs(got["hz"] - 2.0) < 1e-9, str(got["hz"]))
check("500ms → 500000 us", abs(got["per_us"] - 500000.0) < 1e-9,
      str(got["per_us"]))
check("500ms 不会被当成 500 秒", got["unit"] == "MS", got["unit"])
got, _ = mg.parse_rate("1000us")
check("1000us → 1000 Hz", abs(got["hz"] - 1000.0) < 1e-9, str(got["hz"]))
got, _ = mg.parse_rate("1ms")
check("1ms → 1000 Hz", abs(got["hz"] - 1000.0) < 1e-9, str(got["hz"]))
got, _ = mg.parse_rate("1s")
check("1s → 1 Hz", abs(got["hz"] - 1.0) < 1e-9, str(got["hz"]))
got, _ = mg.parse_rate("10kHz")
check("10kHz → 10000 Hz", abs(got["hz"] - 10000.0) < 1e-9, str(got["hz"]))
got, _ = mg.parse_rate("1.6ms")
check("1.6ms → 625 Hz", abs(got["hz"] - 625.0) < 1e-9, str(got["hz"]))
check("1.6ms → 1600 us", abs(got["per_us"] - 1600.0) < 1e-9, str(got["per_us"]))
got, _ = mg.parse_rate("200μs")
check("μs 与 us 等价", abs(got["hz"] - 5000.0) < 1e-9, str(got["hz"]))
got, _ = mg.parse_rate("2赫兹")
check("赫兹 当 Hz", abs(got["hz"] - 2.0) < 1e-9, str(got["hz"]))
got, err = mg.parse_rate("5000")
check("没写单位要报错", got is None and "单位" in err, str(err))
got, err = mg.parse_rate("0Hz")
check("0 Hz 要报错", got is None and "大于 0" in err, str(err))
got, err = mg.parse_rate("abc")
check("非数值要报错", got is None and err is not None, str(err))
got, err = mg.parse_rate("")
check("周期或频率空要报错", got is None and "为空" in err, str(err))
got, err = mg.parse_rate("ml/s")
check("ml/s 这种非频率写法认不出", got is None, str(got))

print("== 2 解析：纯数值 ==")
got, err = mg.parse_num("2000", "段脉冲")
check("2000 → 2000.0", got == 2000.0 and err is None, str(got))
got, _ = mg.parse_num("2,000", "段脉冲")
check("带千分位也认", got == 2000.0, str(got))
got, _ = mg.parse_num("1.5", "段脉冲")
check("小数也认", got == 1.5, str(got))
got, err = mg.parse_num("-500", "目标位置", allow_neg=True)
check("目标位置允许负数", got == -500.0 and err is None, str(got))
got, err = mg.parse_num("-500", "段脉冲")
check("段脉冲不允许负数", got is None and err is not None, str(got))
got, err = mg.parse_num("", "段脉冲")
check("纯数值空要报错", got is None and "为空" in err, str(err))
got, err = mg.parse_num("2Hz", "段脉冲")
check("纯数值带单位要报错", got is None and "纯数值" in err, str(err))

print("== 2 解析：方向 ==")
for t, want in [("0", 0), ("1", 1), ("反向", 0), ("正向", 1),
                ("0=反向", 0), ("1=正向", 1), ("负向", 0), ("正转", 1)]:
    got, err = mg.parse_dir(t)
    check(f"方向「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, err = mg.parse_dir("")
check("方向空要报错", got is None and "为空" in err, str(err))
got, err = mg.parse_dir("随便")
check("方向认不出要报错", got is None and err is not None, str(got))

print("== 2 解析：测量系统 ==")
for t, want in [("相对脉冲", "相对脉冲"), ("工程单位", "工程单位"),
                ("脉冲", "相对脉冲"), ("EU", "工程单位"),
                ("不确定", "不确定")]:
    got, err = mg.parse_eu(t)
    check(f"测量系统「{t}」→ {want}", got == want and err is None, f"{got} / {err}")
got, err = mg.parse_eu("")
check("测量系统空要报错", got is None and "为空" in err, str(err))
got, err = mg.parse_eu("不是工程单位")
check("测量系统带否定要报错", got is None and "否定" in err, str(err))

print("== 2 解析：指令名归一 ==")
check("POSx_GOTO → POSX_GOTO", mg._ins_key("POSx_GOTO") == "POSX_GOTO",
      mg._ins_key("POSx_GOTO"))
check("AXISx_GOTO（模式1）去括号",
      mg._ins_key("AXISx_GOTO（模式1）") == "AXISX_GOTO",
      mg._ins_key("AXISx_GOTO（模式1）"))
check("AXISx_GOTO(模式1) 半角括号也去",
      mg._ins_key("AXISx_GOTO(模式1)") == "AXISX_GOTO",
      mg._ins_key("AXISx_GOTO(模式1)"))
check("空格被去掉", mg._ins_key("AXISx_ GOTO") == "AXISX_GOTO",
      mg._ins_key("AXISx_ GOTO"))

# ================================================================ 3 逐码
print("== 3 逐码 ==")
c = codes([row(src="位置控制")])
check("PM0 来源认不出", c == ["PM0"], str(c))
c = codes([row(cw="16#05")])
check("PM1 PTO 却 bit6=0", c == ["PM1"], str(c))
c = codes([row(src="PWM", ins="PWMx_RUN", cw="16#C5", rate="10000us", segs="")])
check("PM1 PWM 却 bit6=1", c == ["PM1"], str(c))
c = codes([row(rate="500ms")])
check("PM2 周期当频率", c == ["PM2"], str(c))
c = codes([row(rate="70000Hz")])
check("PM3 单段超 65,535", c == ["PM3"], str(c))
c = codes([row(**{**MULTI, "cw": "16#F0"})])
check("PM4 多段控制字不是 E0", c == ["PM4"], str(c))
c = codes([row(src="PLS多段", segs="2", cw="16#E0", rate="",
               f0="100000", f1="100000", pc="40")])
check("PM5 Ts 太短", c == ["PM5"], str(c))
c = codes([row(src="EM253", ins="POSx_GOTO", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM6 POSx_ 残留", c == ["PM6"], str(c))
c = codes([row(src="MAP", ins="Q0_X_MoveRelative", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM6 Q0_X_ 残留", c == ["PM6"], str(c))
c = codes([row(src="EM253", ins="AXISx_CLR", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM7 AXISx_CLR 不存在", c == ["PM7"], str(c))
c = codes([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
               dir="0", pos="1000", eu="相对脉冲")])
check("PM8 方向 0 反向但位置为正", c == ["PM8"], str(c))
c = codes([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
               dir="1", pos="-500", eu="相对脉冲")])
check("PM8 方向 1 正向但位置为负", c == ["PM8"], str(c))
c = codes([row(**{**MULTI, "rate": "150000Hz", "f0": "100000",
                  "f1": "200000", "pc": "5000"})])
check("PM9 超 100 kHz", c == ["PM9"], str(c))

print("== 3 逐码文案 ==")
t = texts([row(src="位置控制")])
check("PM0 文案列出五种来源",
      "EM253" in t and "PLS单段" in t and "PWM" in t, t)
t = texts([row(cw="16#05")])
check("PM1 文案给出实际控制字", "16#05" in t, t)
check("PM1 文案讲「一直转、不停」", "一直转、不停" in t, t)
check("PM1 文案讲 SMART 的 PTO 要 bit6=1", "bit6=1" in t, t)
t = texts([row(src="PWM", ins="PWMx_RUN", cw="16#C5", rate="10000us", segs="")])
check("PM1 PWM 文案讲「动一下」", "动一下" in t, t)
check("PM1 PWM 文案要 bit6=0", "bit6=0" in t, t)
t = texts([row(rate="500ms")])
check("PM2 文案给出 2 Hz", "2 Hz" in t, t)
check("PM2 文案讲不报错不报警", "不报错" in t and "不报警" in t, t)
t = texts([row(rate="70000Hz")])
check("PM3 文案引官方 65,535", "65,535" in t, t)
check("PM3 文案引官方 100,000", "100,000" in t, t)
check("PM3 文案引「必须使用多段」", "必须使用多段" in t, t)
t = texts([row(**{**MULTI, "cw": "16#A0"})])
check("PM4 文案引 16#A0", "16#A0" in t, t)
check("PM4 文案引 16#A8", "16#A8" in t, t)
check("PM4 文案引 16#E0", "16#E0" in t, t)
t = texts([row(src="PLS多段", segs="2", cw="16#E0", rate="",
               f0="100000", f1="100000", pc="40")])
check("PM5 文案算出 400 us", "400 us" in t, t)
check("PM5 文案讲管道下溢", "管道下溢" in t, t)
check("PM5 文案讲操作终止", "操作终止" in t, t)
t = texts([row(src="EM253", ins="POSx_GOTO", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM6 文案引 POSx_", "POSx_" in t, t)
check("PM6 文案引 Q0_X_", "Q0_X_" in t, t)
t = texts([row(src="EM253", ins="AXISx_CLR", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM7 文案引「无相关指令」", "无相关指令" in t, t)
check("PM7 文案引 50ms 脉冲", "50ms 脉冲" in t, t)
t = texts([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
               dir="0", pos="1000", eu="相对脉冲")])
check("PM8 文案引 Direction 0=反向", "0=反向" in t, t)
check("PM8 文案引 1=正向", "1=正向" in t, t)
check("PM8 文案讲往反方向走", "反方向走" in t, t)
t = texts([row(**{**MULTI, "rate": "150000Hz", "f0": "100000",
                  "f1": "200000", "pc": "5000"})])
check("PM9 文案引 200 kHz", "200 kHz" in t, t)
check("PM9 文案讲不是改多段能救", "不是改多段能救" in t, t)

# ================================================================ 4 判定先后
print("== 4 判定先后 ==")
c = codes([row(**{**MULTI, "rate": "150000Hz"})])
check("PM9 压 PM3：只报 PM9", c == ["PM9"], str(c))
c = codes([row(**{**MULTI, "cw": "16#A0"})])
check("PM1 与 PM4 同时报，PM1 在前", c == ["PM1", "PM4"], str(c))
c = codes([row(**{**MULTI, "cw": "16#A8"})])
check("16#A8 也同时报 PM1 与 PM4", c == ["PM1", "PM4"], str(c))
c = codes([row(src="EM253", ins="POSx_CLR", cw="", rate="", segs="",
               eu="相对脉冲")])
check("PM6 压 PM7：POSx_CLR 只报 PM6", c == ["PM6"], str(c))
c = codes([row(src="")])
check("PM0 压全部：来源空只报 PM0", c == ["PM0"], str(c))
c = codes([row(src="位置控制", cw="16#05", rate="500ms")])
check("PM0 压 PM1 与 PM2", c == ["PM0"], str(c))
c = codes([row(src="不确定", cw="16#05", rate="500ms")])
check("来源不确定时一条码都不报", c == [], str(c))
f, b, err = run([row(src="不确定", cw="16#05", rate="500ms")])
check("来源不确定时进判不了", len(b) == 1, str(b))
c = codes([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
               dir="0", pos="1000", eu="相对脉冲"),
           row(rate="500ms")])
check("多行各自独立", c == ["PM8", "PM2"], str(c))

# ================================================================ 5 不误伤
print("== 5 不误伤 ==")
clean_rows = [
    row(),
    row(**MULTI),
    row(src="PWM", ins="PWMx_RUN", cw="16#85", rate="10000us", segs=""),
    row(src="EM253", ins="AXISx_GOTO", cw="", rate="", segs="", eu="相对脉冲"),
    row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="", dir="1",
        pos="1000", eu="相对脉冲"),
    row(src="MAP", ins="AXISx_RSEEK", cw="", rate="", segs="", eu="工程单位"),
]
f, b, err = run(clean_rows)
check("六行干净的都没问题", f == [], str(f))
check("六行干净的都没判不了", b == [], str(b))
c = codes([row(rate="65535Hz")])
check("65535 Hz 正好在上限，不报", c == [], str(c))
c = codes([row(rate="65536Hz")])
check("65536 Hz 超一位就报 PM3", c == ["PM3"], str(c))
c = codes([row(rate="100000Hz")])
check("100000 Hz 只报单段上限，不报硬件上限", c == ["PM3"], str(c))
c = codes([row(rate="100001Hz")])
check("100001 Hz 报硬件上限", c == ["PM9"], str(c))
c = codes([row(src="PWM", ins="PWMx_RUN", cw="16#85", rate="150000Hz", segs="")])
check("PWM 超 100 kHz 也报 PM9", c == ["PM9"], str(c))
c = codes([row(cw="C5")])
check("控制字不带 16# 也认", c == [], str(c))
c = codes([row(cw="197")])
check("控制字写十进制 197 也认", c == [], str(c))
c = codes([row(src="MAP", ins="AXISx_GOTO（模式 1）", cw="", rate="", segs="",
               dir="1", pos="1000", eu="相对脉冲")])
check("指令带括号模式说明也认", c == [], str(c))
c = codes([row(src="EM253", ins="AXIS0_GOTO", cw="", rate="", segs="",
               eu="相对脉冲")])
check("AXIS0_GOTO 这种带轴号的不是残留", c == [], str(c))
c = codes([row(src="MAP", ins="AXISx_MAN", cw="", rate="", segs="",
               eu="相对脉冲")])
check("AXISx_MAN 不做方向检查", c == [], str(c))
c = codes([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
               dir="1", pos="0", eu="相对脉冲")])
check("位置为 0 不报 PM8", c == [], str(c))
c = codes([row(src="PLS多段", segs="2", cw="16#E0", rate="1000us",
               f0="1000", f1="5000", pc="2000")])
check("多段填了时间单位不报 PM2", c == [], str(c))
c = codes([row(src="PLS多段", segs="2", cw="16#E0", rate="",
               f0="1000", f1="1000", pc="0.5")])
check("Ts 正好 500 us 不报（下限是「少于」不是「少于等于」）", c == [], str(c))
c = codes([row(src="PLS多段", segs="2", cw="16#E0", rate="",
               f0="1000", f1="1000", pc="0.4")])
check("Ts 480 us 就报 PM5", c == ["PM5"], str(c))
c = codes([row(src="PLS多段", segs="3", cw="16#E0", rate="",
               f0="0", f1="0", pc="2000")])
check("起频与终频都是 0 报 PM5 而不是崩", c == ["PM5"], str(c))
t = texts([row(src="PLS多段", segs="3", cw="16#E0", rate="",
               f0="0", f1="0", pc="2000")])
check("起终频为 0 的文案讲必须大于 0", "大于 0" in t, t)
c = codes([row(src="PLS多段", segs="3", cw="16#E0", rate="",
               f0="0", f1="5000", pc="2000")])
check("起频 0、终频非 0 不报（从静止起步是合法的）", c == [], str(c))
c = codes([row(src="PWM", ins="PWMx_RUN", cw="16#85", rate="500ms", segs="")])
check("PWM 用 ms 是正常的（周期）", c == [], str(c))

# ================================================================ 6 盲区
print("== 6 盲区 ==")
b = blinds([row(src="不确定")])
check("来源不确定进判不了", len(b) == 1 and "不确定" in b[0], str(b))
b = blinds([row(cw="")])
check("控制字空进判不了", len(b) == 1 and "控制字为空" in b[0], str(b))
b = blinds([row(rate="5000")])
check("频率没单位进判不了", len(b) == 1 and "单位" in b[0], str(b))
b = blinds([row(src="PLS多段", segs="2", cw="16#E0", rate="",
                f0="1000", f1="", pc="2000")])
check("段终频空进判不了", len(b) == 1 and "段终频" in b[0], str(b))
b = blinds([row(src="PLS多段", segs="2", cw="", rate="",
                f0="1000", f1="5000", pc="2000")])
check("多段控制字空时报两条判不了（bit6 与 16#E0 各一条）", len(b) == 2, str(b))
check("多段控制字空的第一条讲 bit6", "bit6" in b[0], str(b))
check("多段控制字空的第二条讲 16#E0", "16#E0" in b[1], str(b))
b = blinds([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
                dir="", pos="1000", eu="相对脉冲")])
check("方向空进判不了", len(b) == 1 and "方向" in b[0], str(b))
b = blinds([row(src="MAP", ins="AXISx_GOTO", cw="", rate="", segs="",
                dir="0", pos="0", eu="相对脉冲")])
check("位置为 0 进判不了", len(b) == 1 and "没有符号" in b[0], str(b))
b = blinds([row(src="MAP", ins="AXISx_RSEEK", cw="", rate="", segs="", eu="")])
check("MAP 测量系统空进判不了", len(b) == 1 and "测量系统" in b[0], str(b))
b = blinds([row(src="EM253", ins="AXISx_GOTO", cw="", rate="", segs="", eu="")])
check("EM253 测量系统空进判不了", len(b) == 1 and "测量系统" in b[0], str(b))
b = blinds([row(src="MAP", ins="AXISx_RSEEK", cw="", rate="", segs="",
                eu="不确定")])
check("测量系统填不确定也进判不了", len(b) == 1, str(b))
b = blinds([row(src="PWM", ins="PWMx_RUN", cw="16#85", rate="", segs="")])
check("PWM 没填周期不额外报盲区", b == [], str(b))
b = blinds([row(src="PLS多段", segs="2", cw="16#E0", rate="",
                f0="1000", f1="5000", pc="")])
check("段脉冲空进判不了", len(b) == 1 and "段脉冲" in b[0], str(b))
f, b, err = run([row(cw=""), row(rate="5000")])
check("两行各一条判不了", len(b) == 2, str(b))

# ================================================================ 7 输出
print("== 7 输出与退出码 ==")
p = write([row()])
code, out = run_main(["check", str(p)])
check("干净表退 0", code == 0, str(code))
check("干净表给出「这条链是通的」", "这条链是通的" in out, out[-80:])
p = write([row(cw="")])
code, out = run_main(["check", str(p)])
check("只有判不了的退 2", code == 2, str(code))
check("判不了时文案说「不是通过」", "不是通过" in out, out[-120:])
p = write([row(rate="500ms")])
code, out = run_main(["check", str(p)])
check("有问题退 1", code == 1, str(code))
code, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", code == 3, str(code))
check("文件不存在有提示", "不存在" in out, out)
p = write([["Q0.0", "PLS单段"]], header=["轴或通道"])
code, out = run_main(["check", str(p)])
check("表头缺列退 3", code == 3, str(code))
check("表头缺列点名「来源」", "来源" in out, out)
p = write([], raw="")
code, out = run_main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
p = write([], raw="轴或通道,来源\n")
code, out = run_main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
p = write([row(rate="500ms")])
code, out = run_main(["check", str(p), "--json"])
data = json.loads(out)
check("--json 可解析", isinstance(data, dict))
check("--json 带 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 带 findings", len(data["findings"]) == 1, str(data["findings"]))
check("--json 带 blind", data["blind"] == [])
check("--json 带 boundary", len(data["boundary"]) == 10)
check("--json 带 codes", set(data["codes"]) == set(mg.CHECK_CODES))
check("--json 的 finding 有 code/where/text/severity",
      set(data["findings"][0]) == {"code", "where", "text", "severity"},
      str(data["findings"][0]))
p = write([row(rate="500ms")])
code, out = run_main(["check", str(p), "--map"])
check("--map 前置说明", "十条码与判定先后" in out, out[:80])
check("--map 之后还有核对结果", "核对 1 行" in out, out[-200:])
code, out = run_main(["map"])
check("map 子命令退 0", code == 0)
check("map 讲 SM67.6 相反", "0 = PWM，1 = PTO" in out, out[:400])
check("map 列出十条码", all(f"{c} [ERROR]" in out for c in mg.CHECK_CODES))
check("map 给出判定先后", "PM0 -> PM1 -> PM2 -> PM9" in out, out[-400:])
code, out = run_main(["paths"])
check("paths 子命令退 0", code == 0)
check("paths 讲五步", "五步" in out, out[:60])
check("paths 讲 POSx_CLR 没有对应", "POSx_CLR 没有对应指令" in out, out)

# ================================================================ 8 calc
print("== 8 calc ==")
code, out = run_main(["calc", "--period", "500ms"])
check("calc 周期退 0", code == 0, str(code))
check("calc 给出 2 Hz", "2 Hz" in out, out)
check("calc 给出 PTO 填 2", "SMW68 填 2" in out, out)
check("calc 提醒 PWM 仍填周期", "不要换算" in out, out)
code, out = run_main(["calc", "--period", "70000Hz"])
check("calc 超单段上限有提醒", "65,535" in out, out)
code, out = run_main(["calc", "--period", "150000Hz"])
check("calc 超硬件上限有提醒", "100 kHz" in out, out)
code, out = run_main(["calc", "--f0", "1000", "--f1", "5000", "--pc", "2000"])
check("calc Ts 退 0", code == 0, str(code))
check("calc 算出 666.667 ms", "666.667 ms" in out, out)
check("calc 算出加速度 6000", "6000 Hz/s" in out, out)
check("calc 判定不小于 500 us", "不小于 500 us" in out, out)
code, out = run_main(["calc", "--f0", "100000", "--f1", "100000", "--pc", "40"])
check("calc Ts 太短仍退 0（只算不判）", code == 0, str(code))
check("calc Ts 太短给出 400 us", "400 us" in out, out)
check("calc Ts 太短点名 PM5", "PM5" in out, out)
code, out = run_main(["calc", "--f0", "1000"])
check("calc 缺参数退 3", code == 3, str(code))
code, out = run_main(["calc"])
check("calc 什么都不给退 3", code == 3, str(code))
code, out = run_main(["calc", "--period", "5000"])
check("calc 没单位退 3", code == 3, str(code))
code, out = run_main(["calc", "--f0", "0", "--f1", "0", "--pc", "10"])
check("calc 频率为 0 退 3", code == 3, str(code))
code, out = run_main(["calc", "--period", "1s"])
check("calc 1s → 1 Hz", "1 Hz" in out, out)

# ================================================================ 9 demo
print("== 9 demo ==")
code, out = run_main(["demo"])
check("demo 退 0", code == 0)
lines = [l for l in out.strip().splitlines() if l.strip()]
check("demo 有表头加 31 行", len(lines) == 32, str(len(lines)))
check("demo 表头与 COLS 一致", lines[0] == ",".join(COLS), lines[0])
p = write([], raw=out)
rs, err = mg.load_rows(p)
check("demo 能被自己读回", err == "" and len(rs) == 31, f"{err} / {len(rs)}")
f, b = mg.check(rs)
check("demo 十九条问题", len(f) == 19, str(len(f)))
check("demo 八条判不了", len(b) == 8, str(len(b)))
check("demo 覆盖全部十条码", {x["code"] for x in f} == set(mg.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, str(code))
check("demo 首行汇总对得上",
      "核对 31 行，问题 19 条，没查出问题但有判不了的行 8 条" in out,
      out.splitlines()[0])
for c in mg.CHECK_CODES:
    check(f"demo 里 {c} 至少一条", any(x["code"] == c for x in f))
check("demo 每行都有备注", all(r.get("note") for r in rs), "")
check("demo 有十个不同轴名",
      len({r["_obj"] for r in rs if r["_obj"].startswith("轴")}) == 10,
      str(len({r["_obj"] for r in rs if r["_obj"].startswith("轴")})))
check("demo 有四个不同通道名",
      len({r["_obj"] for r in rs if r["_obj"].startswith("Q0.")}) == 4,
      str(len({r["_obj"] for r in rs if r["_obj"].startswith("Q0.")})))
check("demo 每行都是十三列", all(len([k for k in r if not k.startswith("_")]) == 13
                                for r in rs), "")

# ================================================================ 10 读表 / 文档 / 只读
print("== 10 读表、文档一致、只读 ==")
p = write([row()], header=["轴", "来源", "指令", "控制字", "频率", "段数",
                           "起频", "终频", "段脉冲", "方向", "位置", "测量", ""])
rs, err = mg.load_rows(p)
check("别名表头也能读", err == "" and len(rs) == 1, err)
p = TMP / "gbk.csv"
p.write_bytes("轴或通道,来源\nQ0.0,PLS单段\n".encode("gbk"))
rs, err = mg.load_rows(p)
check("GBK 编码也能读", err == "" and len(rs) == 1, err)
p = TMP / "bom.csv"
p.write_bytes("\ufeff轴或通道,来源\nQ0.0,PLS单段\n".encode("utf-8"))
rs, err = mg.load_rows(p)
check("带 BOM 也能读", err == "" and len(rs) == 1, err)
p = write([["", "PLS单段"]])
rs, _ = mg.load_rows(p)
check("对象名为空时用行号兜底", rs[0]["_obj"] == "1", rs[0]["_obj"])

check("文档提官方页 808", "materialaggregation_808" in DOC)
check("文档提官方页 806", "materialaggregation_806" in DOC)
check("文档提官方页 810", "materialaggregation_810" in DOC)
check("文档提官方页 809", "materialaggregation_809" in DOC)
check("文档讲 SM67.6 极性相反", "0 = PWM，1 = PTO" in DOC)
check("文档引官方换算例 16#8D", "16#8D" in DOC)
check("文档引官方换算例 16#C5", "16#C5" in DOC)
check("文档引 16#E0", "16#E0" in DOC)
check("文档引 16#A0", "16#A0" in DOC)
check("文档引 16#A8", "16#A8" in DOC)
check("文档引 500 微秒下溢", "500 微秒" in DOC)
check("文档引 CTFinal 公式", "CTFinal" in DOC)
check("文档引 Ts 公式", "Ts = PC / (Fmin" in DOC)
check("文档引「无相关指令」", "无相关指令" in DOC)
check("文档引「50ms 脉冲」", "50ms 脉冲" in DOC)
check("文档引 Direction 0=反向", "0=反向、1=正向" in DOC)
check("文档引「正数为正向、负数为反向」", "正数为正向、负数为反向" in DOC)
check("文档引「重新运行向导编程」", "重新运行向导编程" in DOC)
check("文档引模式 12 不存在", "模式 12" in DOC)
check("文档引 200 kHz", "200 kHz" in DOC)
check("文档引 100 kHz", "100 kHz" in DOC)
check("文档列十条码", all(f"| {c} |" in DOC for c in mg.CHECK_CODES))
check("文档写判定先后", "PM0 → PM1 → PM2 → PM9" in DOC)
check("文档与 pto-check 划界", "pto-check.md" in DOC)
check("文档与 g2-migrate 划界", "g2-migrate.md" in DOC)
check("文档与 hsc-check 划界", "hsc-check.md" in DOC)
check("文档与 motion-check 划界", "motion-check.md" in DOC)
check("文档与 override 划界", "override.md" in DOC)
check("文档写不判什么", "不判什么" in DOC)
check("文档标出 inferred 的一处", "inferred" in DOC)
check("文档十节以上", DOC.count("\n## ") >= 12, str(DOC.count("\n## ")))
check("文档没有裸 TODO", "TODO" not in DOC)
check("文档没有裸 FIXME", "FIXME" not in DOC)

check("源码不启动进程", "subprocess" not in SRC)
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC)
check("源码不联网", "urllib" not in SRC and "requests" not in SRC)
src_bytes = (ROOT / "scripts" / "s7_200_migrate_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
doc_bytes = (ROOT / "references" / "s7-200-motion-migrate.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("十个码全部被测试命中过", set(mg.CHECK_CODES) <= SEEN,
      str(sorted(set(mg.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
