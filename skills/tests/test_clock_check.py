#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_clock_check.py —— 时间戳链路核对回归（纯离线）。

钉六类事：

1. **±120 秒/月能算成"多久必须校一次"**：容差 60 秒 → 15 天。
2. **保持时间 7 天 / 最少 6 天**，超过就归零；官方只点了 CR40 没有 RTC，
   其余紧凑型（CR60 与四个带 s 的）本包判不了，进盲区。
3. **星期是 1 = 星期日**，不是星期一（写错了不报错，只是报表错一天）。
4. **读回来是 BCD**，当整数用 10 月会变 16。
5. **差值要分"漂移"和"不同源"**：≤ 一年漂移上限（1440 秒）算漂移，
   超过就是两台的钟不同源，不能再用"几天没校时"解释。
6. **已经是 2000-01-01 的行不参与两两比较**——否则会算出 1.4e7 分钟这种没意义的数。

跑法：python tests/test_clock_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import clock_check as cc  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "clock-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "clock_check.py").read_text(encoding="utf-8")

COLS = ["设备", "类型", "时钟源", "主站", "当前读数", "备份方式", "断电时长",
        "上次设置", "星期约定", "BCD直读", "读周期", "时间标签", "区域指针周期"]
HEADER = ",".join(COLS)
KEY = {"dev": "设备", "kind": "类型", "src": "时钟源", "master": "主站",
       "reading": "当前读数", "backup": "备份方式", "offline": "断电时长",
       "last_set": "上次设置", "weekday": "星期约定", "bcd": "BCD直读",
       "poll": "读周期", "tag": "时间标签", "refpoll": "区域指针周期"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    return {f["code"] for f in findings}


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = cc.load_rows(p)
    assert err is None, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    # ---- 1. 归一化 ---------------------------------------------------- #
    check("cpu → cpu", cc.norm_kind("CPU") == "cpu")
    check("PLC → cpu", cc.norm_kind("plc") == "cpu")
    check("触摸屏 → hmi", cc.norm_kind("触摸屏") == "hmi")
    check("上位机 → pc", cc.norm_kind("上位机") == "pc")
    check("日志 → logger", cc.norm_kind("日志") == "logger")
    check("乱写 → None", cc.norm_kind("继电器") is None)
    check("内部 → internal", cc.norm_source("内部") == "internal")
    check("跟随PLC → follow", cc.norm_source("跟随PLC") == "follow")
    check("手动 → manual", cc.norm_source("手动") == "manual")
    check("超级电容 → supercap", cc.norm_backup("超级电容") == "supercap")
    check("SB BA01 → battery", cc.norm_backup("SB BA01") == "battery")
    check("无 → none", cc.norm_backup("无") == "none")
    check("是 → True", cc.norm_yes("是") is True)
    check("否 → False", cc.norm_yes("否") is False)

    # ---- 2. 星期约定 -------------------------------------------------- #
    check("1=星期日 认", cc.norm_weekday("1=星期日") == "1=星期日")
    check("1=星期天 也归到星期日", cc.norm_weekday("1 = 星期天") == "1=星期日")
    check("1=周一 → 1=星期一（要报错）", cc.norm_weekday("1=周一") == "1=星期一")
    check("1=星期一 → 1=星期一", cc.norm_weekday("1＝星期一") == "1=星期一")
    check("空 → None", cc.norm_weekday("") is None)

    # ---- 3. 时间解析 -------------------------------------------------- #
    check("完整日期时间", cc.parse_dt("2026-11-27 20:56:48") is not None)
    check("斜杠也认", cc.parse_dt("2026/11/27 20:56") is not None)
    check("只有日期", cc.parse_dt("2026-11-27") is not None)
    check("T 分隔也认", cc.parse_dt("2026-11-27T20:56:48") is not None)
    check("缺省值解析出年份 2000", cc.parse_dt("2000-01-01 00:00:00").year == 2000)
    check("乱写 → None", cc.parse_dt("昨天") is None)

    # ---- 4. 时长 / 周期 ----------------------------------------------- #
    check("10d → 10 天", cc.parse_duration("10d") == 10.0)
    check("10天 → 10 天", cc.parse_duration("10天") == 10.0)
    check("8h → 1/3 天", abs((cc.parse_duration("8h") or 0) - 8 / 24) < 1e-9)
    check("30m → 1/48 天", abs((cc.parse_duration("30m") or 0) - 30 / 1440) < 1e-9)
    check("0 → 0 天", cc.parse_duration("0") == 0.0)
    check("乱写 → None", cc.parse_duration("一会儿") is None)
    check("1s → 1 秒", cc.parse_poll("1s") == 1.0)
    check("100ms → 0.1 秒", abs((cc.parse_poll("100ms") or 0) - 0.1) < 1e-9)
    check("每扫描 → 0", cc.parse_poll("每扫描") == 0.0)
    check("60s → 60 秒", cc.parse_poll("60s") == 60.0)

    # ---- 5. 漂移算账 -------------------------------------------------- #
    check("30 天 → 120 秒", abs(cc.drift_seconds(30) - 120) < 1e-9)
    check("每天约 4 秒", abs(cc.drift_seconds(1) - 4) < 1e-9)
    check("一年 → 1440 秒（24 分钟）", abs(cc.drift_seconds(365) - 1460) < 1e-9)
    check("容差 60 秒 → 15 天", abs(cc.max_interval_days(60) - 15) < 1e-9)
    check("容差 30 秒 → 7.5 天", abs(cc.max_interval_days(30) - 7.5) < 1e-9)
    check("容差 120 秒 → 30 天", abs(cc.max_interval_days(120) - 30) < 1e-9)
    check("超级电容 → (7, 6)", cc.hold_days("supercap") == (7, 6))
    check("无备份 → (0, 0)", cc.hold_days("none") == (0.0, 0.0))
    check("电池板 → 官方没给数字（None, None）", cc.hold_days("battery") == (None, None))
    check("fmt_days 小时", cc.fmt_days(8 / 24).endswith("小时"))

    tmpdir = Path(tempfile.mkdtemp())

    # ---- 6. K0 类型 / 时钟源 ------------------------------------------ #
    rows = load(tmpdir, line(dev="X", kind="继电器"))
    f, _ = cc.check(rows)
    check("K0 类型认不出报 WARN", "K0" in codes(f))
    rows = load(tmpdir, line(dev="X", kind="cpu", src="靠感觉"))
    f, _ = cc.check(rows)
    check("K0 时钟源认不出报 WARN", "K0" in codes(f))

    # ---- 7. K1 断电 vs 保持时间 --------------------------------------- #
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部", backup="超级电容",
                             offline="10d", reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K1 断电 10 天超过 7 天 → ERROR", "K1" in codes(f))
    check("K1 文案给出 7 天/6 天",
          any("7 天" in x["msg"] and "6 天" in x["msg"]
              for x in f if x["code"] == "K1"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部", backup="超级电容",
                             offline="5d", reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K1 断电 5 天在保持时间内不报", "K1" not in codes(f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部", backup="超级电容",
                             offline="6.5d", reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K1 断电 6.5 天贴近下限 → WARN",
          any(x["code"] == "K1" and x["severity"] == "WARN" for x in f))
    rows = load(tmpdir, line(dev="CPU CR40", kind="cpu", src="内部", backup="超级电容",
                             offline="1h", reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K1 CR40 没有 RTC → ERROR", "K1" in codes(f))
    check("K1 CR40 文案说清是没芯片",
          any("没有内置 RTC" in x["msg"] for x in f if x["code"] == "K1"))

    # 官方《实时时钟与精度》表 2 与正文**只点了 CR40**：表 2 列的是
    # SR20 / SR40 / ST40 / CR40 / ST60 / SR60 六个型号，正文那句是
    # 「紧凑型 S7-200 SMART CPU 型号 CR40 没有 RTC 或超级电容」。
    # 所以 CR60 与四个带 s 的紧凑型都判不了——以前 CR60 被直接算进
    # NO_RTC_MODELS，把只对 CR40 说过的话扩到了另一台机器。
    for _m in ("CR60", "CR20s", "CR30s", "CR40s", "CR60s"):
        rows = load(tmpdir, line(dev=f"CPU {_m}", kind="cpu", src="内部",
                                 backup="超级电容", offline="1h",
                                 reading="2026-11-27 10:00:00"))
        f, blind = cc.check(rows)
        check(f"K1 {_m} 不套用 CR40 的结论（不报 K1）", "K1" not in codes(f),
              str(codes(f)))
        check(f"K1 {_m} 进盲区点名「官方 RTC 页」",
              any("官方 RTC 页" in b for b in blind))
        check(f"K1 {_m} 的盲区里出现这个型号", any(_m in b for b in blind))
        check(f"K1 {_m} 的盲区说「别把 CR40 的结论套上去」",
              any("别把 CR40 的结论套上去" in b for b in blind))
    # CR40 与 CR40s 是两台机器：前者有官方结论，后者没有
    check("NO_RTC_MODELS 只收 CR40", cc.NO_RTC_MODELS == {"CR40"},
          str(cc.NO_RTC_MODELS))
    check("CR40 与 CR40s 不合并", cc.norm_model("CR40") != cc.norm_model("CR40s"))
    check("CR20 不是型号（官方只有 CR20s）", cc.norm_model("CR20") is None)
    check("ST40s 不是型号", cc.norm_model("ST40s") is None)
    check("CR40s 保留 s", cc.norm_model("cr40S") == "CR40s")
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部", backup="无",
                             offline="1h", reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K1 没有备份电源 + 有断电 → ERROR", "K1" in codes(f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部", backup="SB BA01",
                             offline="30d", reading="2026-11-27 10:00:00"))
    f, blind = cc.check(rows)
    check("K1 SB BA01 官方没给续航 → 进盲区", any("BA01" in b for b in blind))
    check("K1 SB BA01 不瞎判", "K1" not in codes(f))

    # ---- 8. K10 缺省值 / 年份 ----------------------------------------- #
    rows = load(tmpdir, line(dev="日志", kind="logger", src="跟随PLC",
                             reading="2000-01-01 00:00:00", tag="有"))
    f, _ = cc.check(rows)
    check("K10 读数就是 2000-01-01 → ERROR", "K10" in codes(f))
    check("K10 文案说清「不开始走动」",
          any("不开始走动" in x["action"] for x in f if x["code"] == "K10"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2015-06-01 08:00:00"))
    f, _ = cc.check(rows)
    check("K10 年份明显偏小 → WARN",
          any(x["code"] == "K10" and x["severity"] == "WARN" for x in f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K10 正常时间不报", "K10" not in codes(f))

    # ---- 9. K4 精度算账 ----------------------------------------------- #
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", last_set="2026-09-28"))
    f, _ = cc.check(rows, 60)
    check("K4 60 天没校时 → WARN", "K4" in codes(f))
    check("K4 算出约 4 分钟",
          any("分钟" in x["msg"] and "已偏" in x["msg"] for x in f if x["code"] == "K4"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", last_set="2026-11-26"))
    f, _ = cc.check(rows, 60)
    check("K4 昨天刚校过不报", "K4" not in codes(f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", last_set="2026-09-28"))
    f, _ = cc.check(rows, 600)
    check("K4 容差放大到 600 秒就不报了", "K4" not in codes(f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", last_set="2027-01-01"))
    f, _ = cc.check(rows)
    check("K4 上次设置晚于读数 → WARN（抄反了）", "K4" in codes(f))

    # ---- 10. K5 星期 -------------------------------------------------- #
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", weekday="1=星期一"))
    f, _ = cc.check(rows)
    check("K5 写成 1=星期一 → ERROR", "K5" in codes(f))
    check("K5 文案点出官方是星期日",
          any("1 = 星期日" in x["action"] for x in f if x["code"] == "K5"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", weekday="1=星期日"))
    f, _ = cc.check(rows)
    check("K5 写对了不报", "K5" not in codes(f))

    # ---- 11. K6 BCD --------------------------------------------------- #
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", bcd="是"))
    f, _ = cc.check(rows)
    check("K6 BCD 直读 → ERROR", "K6" in codes(f))
    check("K6 文案举了 10 月变 16 的例子",
          any("16" in x["action"] for x in f if x["code"] == "K6"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", bcd="否"))
    f, _ = cc.check(rows)
    check("K6 转过了就不报", "K6" not in codes(f))

    # ---- 12. K7 / K8 读周期 ------------------------------------------- #
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", poll="每扫描"))
    f, _ = cc.check(rows)
    check("K7 每扫描读写 → WARN", "K7" in codes(f))
    check("K7 文案点出 SET_RTC 要沿触发",
          any("沿" in x["action"] for x in f if x["code"] == "K7"))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", poll="100ms"))
    f, _ = cc.check(rows)
    check("K8 读周期 100ms → WARN", "K8" in codes(f))
    rows = load(tmpdir, line(dev="CPU SR20", kind="cpu", src="内部",
                             reading="2026-11-27 10:00:00", poll="1s"))
    f, _ = cc.check(rows)
    check("K8 1 秒读一次不报", "K8" not in codes(f))

    # ---- 13. K9 屏的区域指针 ------------------------------------------ #
    rows = load(tmpdir,
                line(dev="CPU SR20", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 10:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 10:00:00", refpoll="60s"))
    f, _ = cc.check(rows)
    check("K9 区域指针 60s → INFO",
          any(x["code"] == "K9" and x["severity"] == "INFO" for x in f))
    rows = load(tmpdir,
                line(dev="CPU SR20", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 10:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 10:00:00", refpoll="1s"))
    f, _ = cc.check(rows)
    check("K9 区域指针 1s 不报", "K9" not in codes(f))
    rows = load(tmpdir,
                line(dev="CPU SR20", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 10:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 10:00:00"))
    f, blind = cc.check(rows)
    check("K9 没给区域指针周期 → 盲区", any("区域指针" in b for b in blind))

    # ---- 14. K2 / K3 主站 --------------------------------------------- #
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 10:00:00"),
                line(dev="上位机", kind="pc", src="PC", master="是",
                     reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K2 两个主站 → ERROR", "K2" in codes(f))
    check("K2 文案点名两台", any("CPU" in x["msg"] and "上位机" in x["msg"]
                                 for x in f if x["code"] == "K2"))
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="否",
                     reading="2026-11-27 10:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 10:00:00", refpoll="60s"))
    f, _ = cc.check(rows)
    check("K3 没有主站 → WARN", "K3" in codes(f))
    rows = load(tmpdir, line(dev="CPU", kind="cpu", src="内部", master="是",
                             reading="2026-11-27 10:00:00"))
    f, _ = cc.check(rows)
    check("K3 有主站就不报", "K3" not in codes(f))

    # ---- 15. K11 / K12 读数差 ----------------------------------------- #
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 20:00:00"),
                line(dev="上位机", kind="pc", src="PC", master="否",
                     reading="2026-11-27 12:00:00"))
    f, _ = cc.check(rows)
    check("K11 差整 8 小时 → ERROR", "K11" in codes(f))
    check("K11 标成推断（PLC 没有时区字段）",
          any(x["code"] == "K11" and x["confidence"] == "高度可能" for x in f))
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 20:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 20:00:02", refpoll="1s"))
    f, _ = cc.check(rows)
    check("K12 差 2 秒 → WARN",
          any(x["code"] == "K12" and x["severity"] == "WARN" for x in f))
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 20:00:00"),
                line(dev="屏", kind="hmi", src="跟随PLC", master="否",
                     reading="2026-11-27 17:30:00", refpoll="1s"))
    f, _ = cc.check(rows)
    check("K12 差 2.5 小时（超过一年漂移上限）→ ERROR",
          any(x["code"] == "K12" and x["severity"] == "ERROR" for x in f))
    check("K12 超过上限时不再用「几天没校时」解释",
          any("不是同源" in x["action"] for x in f if x["code"] == "K12"))
    rows = load(tmpdir,
                line(dev="CPU", kind="cpu", src="内部", master="是",
                     reading="2026-11-27 20:00:00"),
                line(dev="日志", kind="logger", src="跟随PLC", master="否",
                     reading="2000-01-01 00:00:00", tag="有"))
    f, _ = cc.check(rows)
    check("K12 不拿 2000-01-01 那行做两两比较", "K12" not in codes(f))
    check("K12 但那行本身还是报 K10", "K10" in codes(f))

    # ---- 16. 退出码 --------------------------------------------------- #
    good = tmpdir / "good.csv"
    good.write_text(HEADER + "\n" + line(dev="CPU SR20", kind="cpu", src="内部",
                                         master="是", reading="2026-11-27 10:00:00",
                                         backup="超级电容", offline="1h",
                                         last_set="2026-11-26", weekday="1=星期日",
                                         bcd="否", poll="1s") + "\n",
                    encoding="utf-8-sig")
    rc, out = run(["check", str(good)])
    check("干净链路退出码 0", rc == 0, f"rc={rc}")
    bad = tmpdir / "bad.csv"
    bad.write_text(HEADER + "\n" + line(dev="CPU SR20", kind="cpu", src="内部",
                                        master="是", reading="2000-01-01 00:00:00") + "\n",
                   encoding="utf-8-sig")
    rc, out = run(["check", str(bad)])
    check("有 ERROR 退出码 1", rc == 1, f"rc={rc}")
    blindonly = tmpdir / "blind.csv"
    blindonly.write_text(HEADER + "\n" + line(dev="CPU SR20", kind="cpu", src="内部",
                                              master="是", reading="2026-11-27 10:00:00",
                                              backup="SB BA01", offline="3d",
                                              tag="有") + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(blindonly)])
    check("只有盲区时退出码 2", rc == 2, f"rc={rc}")
    rc, out = run(["check", str(tmpdir / "nope.csv")])
    check("文件不存在退出码 3", rc == 3, f"rc={rc}")
    rc, out = run(["check", str(good), "--tolerance", "胡说"])
    check("容差认不出退出码 3", rc == 3, f"rc={rc}")

    # ---- 17. calc / map / demo ---------------------------------------- #
    rc, out = run(["calc", "--tolerance", "60s"])
    check("calc 容差 60s → 15 天", "15 天" in out)
    rc, out = run(["calc", "--tolerance", "2m"])
    check("calc 容差 2m → 30 天", "30 天" in out)
    rc, out = run(["calc", "--offline", "10d", "--backup", "supercap"])
    check("calc 断电 10 天 → 超了", "超了" in out)
    rc, out = run(["calc", "--offline", "3d", "--backup", "supercap"])
    check("calc 断电 3 天 → 在保持时间内", "在保持时间内" in out)
    rc, out = run(["calc", "--offline", "3d", "--backup", "battery"])
    check("calc 电池板 → 判不了", "判不了" in out)
    rc, out = run(["map"])
    check("map 里有 T+7 星期字节", "T+7" in out)
    check("map 里有 1=星期日", "1=星期日" in out)
    check("map 里有 120 s/月", "120 s/月" in out)
    check("map 里有 CR40/CR60 无 RTC", "CR40/CR60" in out)
    rc, out = run(["demo"])
    check("demo 是 13 列", out.strip().splitlines()[0].count(",") == 12)

    p = tmpdir / "demo.csv"
    p.write_text(cc.DEMO, encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("demo 跑出 K1（断电 10 天）", "K1" in out)
    check("demo 跑出 K2（两个主站）", "K2" in out)
    check("demo 跑出 K5（星期写成星期一）", "K5" in out)
    check("demo 跑出 K6（BCD 直读）", "K6" in out)
    check("demo 跑出 K7（每扫描）", "K7" in out)
    check("demo 跑出 K10（2000-01-01）", "K10" in out)
    check("demo 跑出 K11（差整 8 小时）", "K11" in out)
    check("demo 退出码 1", rc == 1)

    # ---- 18. 文档与实现一致 ------------------------------------------- #
    impl_codes = set(re.findall(r'add\("(K\d+)"', SRC))
    doc_codes = set(re.findall(r"\| (K\d+) \|", DOC))
    check("文档里的 K 代码与实现完全一致", impl_codes == doc_codes,
          f"实现{len(impl_codes)}条 文档{len(doc_codes)}条 差={impl_codes ^ doc_codes}")
    check("文档写明 ±120 秒/月", "±120 秒/月" in DOC)
    check("文档写明 7 天 / 6 天", "7 天" in DOC and "6 天" in DOC)
    check("文档写明「并不开始走动」", "并不开始走动" in DOC)
    check("文档写明星期 1 = 星期日", "1 = 星期日" in DOC)
    check("文档写明 BCD", "BCD" in DOC)
    check("文档写明 CR40/CR60 没有 RTC", "没有 RTC" in DOC or "CR40/CR60" in DOC)
    check("文档写明 SET_RTC 要沿触发", "沿触发" in DOC)
    check("文档写明 SM4.3 二重访问", "SM4.3" in DOC)
    check("文档写明屏跟随 PLC 是单向", "PLC → 屏" in DOC)
    check("文档写明 SB BA01 续航官方未给", "未给" in DOC)

    # ---- 20. 「没有 RTC」这句话的型号范围，三处必须一致 -------------- #
    # 这条断言被写错过两次：clock_check.NO_RTC_MODELS 里塞过 CR60，
    # clock-check.md 与 acceptance-checklist.md 都写成过「CR40/CR60」。
    # 官方原文只点 CR40，所以三处都只能出现 CR40。
    print("\n== 20. 「没有 RTC」的型号范围三处一致 ==")
    CHECKLIST = (ROOT / "references" / "acceptance-checklist.md").read_text(encoding="utf-8")
    RTC_PHRASES = ("没有 RTC", "没有RTC", "无 RTC")
    # 判法：只看**紧挨着**「没有 RTC」的那个型号。整句扫不行——写错的句子
    # 往往后半句就在纠错（「CR40/CR60 没有 RTC……官方只点了 CR40」），
    # 整句跳过等于放过了要抓的那一处。
    for page_name, text in (("clock-check.md", DOC),
                            ("acceptance-checklist.md", CHECKLIST)):
        bad: list[str] = []
        for ph in RTC_PHRASES:
            for m in re.finditer(re.escape(ph), text):
                # 「它们有没有 RTC」里含「没有 RTC」，那是提问不是断言。不跳过的话
                # 这句话前后提到的五个紧凑型全会被当成「多出来的型号」。
                if m.start() > 0 and text[m.start() - 1] == "有":
                    continue
                # 距离也收紧：30 字窗口连「另外五个（…CR60s）」都能捞进来，
                # 真正要抓的写法是「CR60 没有 RTC」这种紧贴的。
                window = text[max(0, m.start() - 15):m.start()]
                near = re.findall(r"CR\d{2}s?", window)
                if near and near[-1] not in cc.NO_RTC_MODELS:
                    bad.append(near[-1])
        check(f"{page_name} 里「没有 RTC」只点 CR40", not bad,
              f"紧挨着这句的型号多出了 {sorted(set(bad))}")
    # 反向：说明句本身要留着（不能靠删句子过测试）
    check("clock-check.md 保留了「只有 CR40 有这句话」的解释", "只有 CR40" in DOC)
    check("acceptance-checklist.md 写了「官方只点了 CR40」",
          "官方只点了 CR40" in CHECKLIST)
    # 反向：判据不能是空跑——两页必须真有命中，否则「没抓到」等于什么都没查。
    hits = sum(len(re.findall(re.escape(ph), DOC)) for ph in RTC_PHRASES)
    check("clock-check.md 里「没有 RTC」真被扫到 ≥3 处（判据非空跑）",
          hits >= 3, f"只扫到 {hits} 处")
    check("clock-check.md 里有「有没有 RTC」这句提问（提问过滤器确实被踩到）",
          "有没有 RTC" in DOC)
    # 反向：真写错时判据必须响。拿一份假文档验一次，避免「永远为真」。
    fake = DOC.replace("型号 **CR40** 没有 RTC", "型号 **CR60** 没有 RTC", 1)
    fake_bad = []
    for ph in RTC_PHRASES:
        for m in re.finditer(re.escape(ph), fake):
            if m.start() > 0 and fake[m.start() - 1] == "有":
                continue
            w = fake[max(0, m.start() - 15):m.start()]
            n = re.findall(r"CR\d{2}s?", w)
            if n and n[-1] not in cc.NO_RTC_MODELS:
                fake_bad.append(n[-1])
    check("把文档里的 CR40 换成 CR60 判据会响（反向测试）", bool(fake_bad),
          "判据对「CR60 没有 RTC」没反应，等于永远为真")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
