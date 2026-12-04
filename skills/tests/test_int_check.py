#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_int_check.py —— 中断事件号总账与中断程序回归（纯离线）。

钉七类事：

1. **官方硬数字**：38 个中断源（9 个预留）、INT 0~127、两套 EVNT 范围逐段复现。
2. **逐号归属**：10/11 是定时中断、19/20/34 是 PLS、21/22 是 T32/T96、
   12/13/16-18/27/28/32 是 HSC、35-38 是信号板。
3. **34 号是跨代陷阱**：经典 S7-200 是 HSC4 外部复位、SMART 是 PLS2，文案必须说出来。
4. **E10 必须排在 E2 前面**：CR40 的 EVNT 范围本来就不含 35-38，先判 E2 会把这一行
   吃掉，E10 永远不触发（v5.32.0 第一版就是这么错的）。
5. **未知号不猜**：0-9 与 23-26 共 14 个号，用户填了归属也只报盲区、不报 E4。
6. **干净表能退 0**：永远成立的边界说明不算盲区（pto/timer 各踩过一次，这是第三次）。
7. **越界号不渲染成「未取得归属」**：40 号是「不存在」，不是「查不到」。

跑法：python tests/test_int_check.py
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

import int_check as ic  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "int-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "int_check.py").read_text(encoding="utf-8")

COLS = ["位置", "事件号", "中断程序号", "归属", "型号", "固件",
        "周期", "周期寄存器", "全局允许中断", "已分离"]
HEADER = ",".join(COLS)
KEY = {"name": "位置", "event": "事件号", "int": "中断程序号", "owner": "归属",
       "cpu": "型号", "fw": "固件", "period": "周期", "reg": "周期寄存器",
       "eni": "全局允许中断", "dtch": "已分离"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    return " / ".join(f["msg"] + " " + f.get("action", "")
                      for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = ic.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = ic.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="inttest_"))

    # ---- 1. 解析与归一化 ---------------------------------------------- #
    print("== 1. 解析与归一化 ==")
    check("parse_event 裸数字 19", ic.parse_event("19") == 19)
    check("parse_event EV19", ic.parse_event("EV19") == 19)
    check("parse_event evnt19 小写", ic.parse_event("evnt19") == 19)
    check("parse_event 事件19", ic.parse_event("事件19") == 19)
    check("parse_event 19号", ic.parse_event("19号") == 19)
    check("parse_event 前后空格", ic.parse_event("  19 ") == 19)
    check("parse_event 空", ic.parse_event("") is None)
    check("parse_event 字母", ic.parse_event("abc") is None)
    check("parse_event 四位数认不出", ic.parse_event("1234") is None)

    check("parse_int_no INT0", ic.parse_int_no("INT0") == 0)
    check("parse_int_no int7 小写", ic.parse_int_no("int7") == 7)
    check("parse_int_no 裸 0", ic.parse_int_no("0") == 0)
    check("parse_int_no 中断3", ic.parse_int_no("中断3") == 3)
    check("parse_int_no INT_5", ic.parse_int_no("INT_5") == 5)
    check("parse_int_no 只有 INT", ic.parse_int_no("INT") is None)

    check("parse_cpu ST40", ic.parse_cpu("ST40") == "ST40")
    check("parse_cpu cr40 小写", ic.parse_cpu("cr40") == "CR40")
    check("parse_cpu SR-60 带横线", ic.parse_cpu("SR-60") == "SR60")
    check("parse_cpu 空", ic.parse_cpu("") is None)
    check("parse_cpu 认不出", ic.parse_cpu("S7-200") is None)
    # 经济型带 s 后缀的写法（CR20s / CR30s）以前被整条判成「认不出型号」，
    # 于是 E2 / E10 一路静默跳过
    check("parse_cpu CR20s 认得出且保留 s", ic.parse_cpu("CR20s") == "CR20s")
    check("parse_cpu cr30S 大小写混写", ic.parse_cpu("cr30S") == "CR30s")
    # 只有 CR20s / CR30s 带这个 s。别的带 s 写法不是型号，放行就等于
    # 凭空造一台机器，盲区会挂到一个不存在的型号头上。
    check("parse_cpu CR40s 是型号（与 CR40 不同机）", ic.parse_cpu("CR40s") == "CR40s")
    check("parse_cpu ST40s 不是型号", ic.parse_cpu("ST40s") is None)

    check("parse_yes 是", ic.parse_yes("是") is True)
    check("parse_yes 否", ic.parse_yes("否") is False)
    check("parse_yes 空", ic.parse_yes("") is None)
    check("parse_yes 认不出", ic.parse_yes("也许") is None)

    check("_field 认「中断事件」", ic._field("中断事件") == "event")
    check("_field 认「evnt」", ic._field("EVNT") == "event")
    check("_field 认「已分离」", ic._field("已分离") == "dtch")
    check("_field 认不出", ic._field("备注") is None)

    # ---- 2. 官方硬数字 ------------------------------------------------ #
    print("\n== 2. 官方硬数字 ==")
    check("MAX_EVENT = 38", ic.MAX_EVENT == 38)
    check("MAX_INT = 127", ic.MAX_INT == 127)
    check("RESERVED = 9", ic.RESERVED == 9)
    check("SMB_PERIOD_MAX = 255", ic.SMB_PERIOD_MAX == 255)
    check("CR40 的 EVNT 五段",
          ic.EVNT_RANGE["cr40"] == [(0, 13), (16, 18), (21, 23), (27, 28), (32, 32)])
    check("标准型的 EVNT 五段",
          ic.EVNT_RANGE["std"] == [(0, 13), (16, 18), (21, 28), (32, 32), (35, 38)])

    check("24 号 CR40 不在范围", ic.in_range(24, "CR40") is False)
    check("24 号 ST40 在范围", ic.in_range(24, "ST40") is True)
    check("35 号 CR40 不在范围", ic.in_range(35, "CR40") is False)
    check("35 号 SR60 在范围", ic.in_range(35, "SR60") is True)
    check("38 号 ST40 在范围", ic.in_range(38, "ST40") is True)
    check("39 号 ST40 不在范围", ic.in_range(39, "ST40") is False)
    check("型号未知返回 None", ic.in_range(12, None) is None)
    check("12 号两个型号都在",
          ic.in_range(12, "CR40") and ic.in_range(12, "ST40"))
    check("13 号两个型号都在",
          ic.in_range(13, "CR40") and ic.in_range(13, "ST40"))
    check("27/28 号 CR40 在", ic.in_range(27, "CR40") and ic.in_range(28, "CR40"))
    check("32 号 CR40 在", ic.in_range(32, "CR40") is True)

    # ---- 3. 逐号归属 -------------------------------------------------- #
    print("\n== 3. 逐号归属 ==")
    check("10 号是定时中断 0", ic.EVENT_OWNER[10][0] == "定时中断 0")
    check("11 号是定时中断 1", ic.EVENT_OWNER[11][0] == "定时中断 1")
    check("11 号标 inferred", ic.EVENT_OWNER[11][2] == "inferred")
    check("10 号标 official", ic.EVENT_OWNER[10][2] == "official")
    check("12 号是 HSC0", ic.EVENT_OWNER[12][0] == "HSC0")
    check("13 号是 HSC1", ic.EVENT_OWNER[13][0] == "HSC1")
    check("16 号是 HSC2", ic.EVENT_OWNER[16][0] == "HSC2")
    check("17 号 HSC2 方向改变",
          ic.EVENT_OWNER[17][:2] == ("HSC2", "方向改变"))
    check("18 号 HSC2 外部复位",
          ic.EVENT_OWNER[18][:2] == ("HSC2", "外部复位"))
    check("27 号 HSC0 方向改变",
          ic.EVENT_OWNER[27][:2] == ("HSC0", "方向改变"))
    check("28 号 HSC0 外部复位",
          ic.EVENT_OWNER[28][:2] == ("HSC0", "外部复位"))
    check("32 号是 HSC3", ic.EVENT_OWNER[32][0] == "HSC3")
    check("19 号是 PLS0", ic.EVENT_OWNER[19][0] == "PLS0")
    check("20 号是 PLS1", ic.EVENT_OWNER[20][0] == "PLS1")
    check("34 号是 PLS2", ic.EVENT_OWNER[34][0] == "PLS2")
    check("34 号备注提到 HSC4", "HSC4" in ic.EVENT_OWNER[34][3])
    check("21 号是 T32", ic.EVENT_OWNER[21][0] == "T32")
    check("22 号是 T96", ic.EVENT_OWNER[22][0] == "T96")
    check("21/22 都写 1~32767 ms",
          "32767" in ic.EVENT_OWNER[21][3] and "32767" in ic.EVENT_OWNER[22][3])
    check("35/36 是信号板输入 0",
          ic.EVENT_OWNER[35][:2] == ("信号板输入 0", "上升沿")
          and ic.EVENT_OWNER[36][:2] == ("信号板输入 0", "下降沿"))
    check("37/38 是信号板输入 1",
          ic.EVENT_OWNER[37][:2] == ("信号板输入 1", "上升沿")
          and ic.EVENT_OWNER[38][:2] == ("信号板输入 1", "下降沿"))
    check("35-38 都标 CR40 不支持",
          all("CR40" in ic.EVENT_OWNER[n][3] for n in (35, 36, 37, 38)))

    check("EVENT_DEAD 正好六个",
          set(ic.EVENT_DEAD) == {14, 15, 29, 30, 31, 33})
    check("14/15 是 HSC1 的",
          "HSC1" in ic.EVENT_DEAD[14] and "HSC1" in ic.EVENT_DEAD[15])
    check("29-31 是 HSC4 的",
          all("HSC4" in ic.EVENT_DEAD[n] for n in (29, 30, 31)))
    check("33 是 HSC5 的", "HSC5" in ic.EVENT_DEAD[33])

    check("未知号正好 8 个（v5.36.0 把自由口 6 个号落地后）",
          len(ic.EVENT_UNKNOWN) == 8)
    check("N_UNKNOWN 与集合一致", ic.N_UNKNOWN == len(ic.EVENT_UNKNOWN))
    check("0-7 全在未知里", all(n in ic.EVENT_UNKNOWN for n in range(8)))
    check("8/9 不再算未知（字符接收/发送完成）",
          8 not in ic.EVENT_UNKNOWN and 9 not in ic.EVENT_UNKNOWN)
    check("23-26 不再算未知（自由口接收完成与端口1）",
          all(n not in ic.EVENT_UNKNOWN for n in range(23, 27)))
    check("10/11 不在未知里（它们是定时中断）",
          10 not in ic.EVENT_UNKNOWN and 11 not in ic.EVENT_UNKNOWN)

    check("定时中断寄存器 10→SMB34", ic.TIMER_INT_REG[10] == "SMB34")
    check("定时中断寄存器 11→SMB35", ic.TIMER_INT_REG[11] == "SMB35")

    check("_owner_match 同号", ic._owner_match("HSC2", "HSC2"))
    check("_owner_match 中文写法", ic._owner_match("高速计数器2", "HSC2"))
    check("_owner_match 定时中断0", ic._owner_match("定时中断0", "定时中断 0"))
    check("_owner_match 信号板输入0", ic._owner_match("信号板输入0", "信号板输入 0"))
    check("_owner_match HSC1≠HSC0", not ic._owner_match("HSC1", "HSC0"))
    check("_owner_match T32≠定时中断0", not ic._owner_match("T32", "定时中断 0"))

    # ---- 3b. E0 认不出 -------------------------------------------------- #
    print("\n== 3b. E0 认不出 ==")
    f, _ = ic.check(load(tmp, line(name="A", event="abc", int="INT0",
                                   cpu="ST40", eni="是")))
    check("事件号认不出报 E0", "E0" in codes(f))
    check("E0 文案点名事件号", "事件号「abc」" in msgs(f, "E0"))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INTx",
                                   cpu="ST40", eni="是")))
    check("中断程序号认不出报 E0", "E0" in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0",
                                   cpu="S7-200", eni="是")))
    check("型号认不出报 E0", "E0" in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0",
                                   cpu="ST40", eni="是")))
    check("都认得出来不报 E0", "E0" not in codes(f))

    # ---- 4. E1 越界 ---------------------------------------------------- #
    print("\n== 4. E1 越界 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=40, int="INT0", cpu="ST40", eni="是")))
    check("40 号报 E1", "E1" in codes(f))
    check("40 号文案说不存在", "不存在" in msgs(f, "E1"))
    check("40 号文案提 38 个源", "38 个" in msgs(f, "E1"))
    f, _ = ic.check(load(tmp, line(name="A", event=38, int="INT0", cpu="ST40", eni="是")))
    check("38 号不报 E1", "E1" not in codes(f))

    # ---- 5. E2 EVNT 范围 ---------------------------------------------- #
    print("\n== 5. E2 EVNT 范围 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=24, int="INT0", cpu="CR40", eni="是")))
    check("CR40 用 24 号报 E2", "E2" in codes(f))
    check("E2 文案给 CR40 范围", "21-23" in msgs(f, "E2"))
    f, _ = ic.check(load(tmp, line(name="A", event=24, int="INT0", cpu="ST40", eni="是")))
    check("标准型用 24 号不报 E2", "E2" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0", eni="是")))
    check("没给型号不报 E2", "E2" not in codes(f))

    # ---- 5b. E2 三态：表里没有的型号不猜 ------------------------------ #
    # 官方表 2 只有「标准型」「CR40」两列。以前 in_range 是「不是 CR40 就当
    # 标准型」，于是 ST32 / SR24 / CR60 拿到标准型的范围：答得又具体又错，
    # 而且盲区里一个字都不提。
    print("\n== 5b. E2 三态：表里没有的型号不猜 ==")
    check("in_range ST40 24 号 True", ic.in_range(24, "ST40") is True)
    check("in_range CR40 24 号 False", ic.in_range(24, "CR40") is False)
    check("in_range ST32 24 号 None（判不了）", ic.in_range(24, "ST32") is None)
    check("in_range SR24 24 号 None", ic.in_range(24, "SR24") is None)
    check("in_range CR60 24 号 None", ic.in_range(24, "CR60") is None)
    check("in_range 没型号 None", ic.in_range(24, None) is None)

    def _e2_rc(cpu: str, ev: int, owner: str) -> tuple[int, str]:
        p = tmp / f"e2_{cpu}_{ev}.csv"
        p.write_text(HEADER + "\n" + line(name="A", event=ev, int="INT0",
                                          owner=owner, cpu=cpu, eni="是") + "\n",
                     encoding="utf-8-sig")
        return run(["check", str(p)])

    # 24 号（端口 1 接收完成）落在标准型的 21-28，但不在 CR40 的 21-23/27/28
    rc, out = _e2_rc("ST40", 24, "端口 1 接收完成")
    check("标准型 24 号退 0", rc == 0, f"rc={rc}")
    check("标准型 24 号不报盲区", "官方 EVNT 范围本包没读到" not in out)

    rc, out = _e2_rc("CR40", 24, "端口 1 接收完成")
    check("CR40 24 号退 1", rc == 1, f"rc={rc}")
    check("CR40 24 号文案给 CR40 的范围", "21-23" in out)

    for cpu in ("ST32", "SR24", "CR60"):
        rc, out = _e2_rc(cpu, 24, "端口 1 接收完成")
        check(f"{cpu} 24 号退 2（不是通过）", rc == 2, f"rc={rc}")
        check(f"{cpu} 的盲区点名「官方 EVNT 范围本包没读到」",
              "官方 EVNT 范围本包没读到" in out)
        check(f"{cpu} 的盲区里出现了这个型号", cpu in out)
        check(f"{cpu} 不硬套标准型判 E2", "[ERROR] E2" not in out)

    # 35 号在标准型范围里、在 CR40 里没有：ST32 也不能因为「落在标准型」就退 0
    rc, out = _e2_rc("ST32", 35, "信号板输入 0")
    check("ST32 用 35 号仍退 2", rc == 2, f"rc={rc}")
    check("ST32 用 35 号不报 E2", "[ERROR] E2" not in out)

    # 经济型带 s 的写法以前连型号都认不出，现在要能走到 E2 的三态
    rc, out = _e2_rc("CR20s", 24, "端口 1 接收完成")
    check("CR20s 认得出型号（不报 E0）", "认不出" not in out)
    check("CR20s 24 号退 2", rc == 2, f"rc={rc}")

    # ---- 6. E3 经典表里有但 SMART 不支持 ------------------------------- #
    print("\n== 6. E3 SMART 不支持 ==")
    for n in (14, 15, 29, 30, 31, 33):
        f, _ = ic.check(load(tmp, line(name=f"E{n}", event=n, int="INT0",
                                       cpu="ST40", eni="是")))
        check(f"{n} 号报 E3", "E3" in codes(f))
        check(f"{n} 号不重复报 E2", "E2" not in codes(f))
    check("E3 文案提「重排过」", "重排过" in msgs(f, "E3"))

    # ---- 7. E4 归属写错 ------------------------------------------------ #
    print("\n== 7. E4 归属 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0", owner="HSC1",
                                   cpu="ST40", eni="是")))
    check("12 号写 HSC1 报 E4", "E4" in codes(f))
    check("E4 文案说实际是 HSC0", "HSC0" in msgs(f, "E4"))
    check("E4 文案以句号收尾（不是孤句号）", msgs(f, "E4").rstrip().endswith("。"))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0", owner="HSC0",
                                   cpu="ST40", eni="是")))
    check("12 号写 HSC0 不报 E4", "E4" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=34, int="INT0",
                                   owner="HSC4外部复位", cpu="ST40", eni="是")))
    check("34 号写 HSC4 外部复位报 E4", "E4" in codes(f))
    check("34 号 E4 文案提跨代陷阱", "跨代陷阱" in msgs(f, "E4"))
    check("34 号 E4 文案提 PLS2", "PLS2" in msgs(f, "E4"))
    check("34 号 E4 文案提经典 S7-200", "S7-200" in msgs(f, "E4"))
    f, _ = ic.check(load(tmp, line(name="A", event=23, int="INT0",
                                   owner="端口 0 接收完成", cpu="ST40", eni="是")))
    check("23 号填对归属不报 E4", "E4" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=23, int="INT0", owner="HSC1",
                                   cpu="ST40", eni="是")))
    check("23 号填错归属报 E4（现在它有归属了）", "E4" in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=3, int="INT0", owner="I0.0 上升沿",
                                   cpu="ST40", eni="是")))
    check("未知号 3 填归属不报 E4", "E4" not in codes(f))
    check("未知号 3 只进盲区", any("逐号归属" in b for b in _))
    f, _ = ic.check(load(tmp, line(name="A", event=17, int="INT0", owner="HSC2",
                                   cpu="ST40", eni="是")))
    check("17 号写 HSC2 不报 E4", "E4" not in codes(f))

    # ---- 8. E5 中断程序号 ---------------------------------------------- #
    print("\n== 8. E5 中断程序号 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT128",
                                   cpu="ST40", eni="是")))
    check("INT128 报 E5", "E5" in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT127",
                                   cpu="ST40", eni="是")))
    check("INT127 不报 E5", "E5" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0",
                                   cpu="ST40", eni="是")))
    check("INT0 不报 E5", "E5" not in codes(f))

    # ---- 9. E6 一个事件连两个程序 -------------------------------------- #
    print("\n== 9. E6 一个事件两个程序 ==")
    f, _ = ic.check(load(tmp,
                         line(name="A", event=10, int="INT2", cpu="ST40", eni="是"),
                         line(name="B", event=10, int="INT3", cpu="ST40", eni="是")))
    check("同一事件两个 INT 报 E6", "E6" in codes(f))
    check("E6 文案点出覆盖", "覆盖" in msgs(f, "E6"))
    check("E6 文案说没有任何报错", "没有任何报错" in msgs(f, "E6"))
    check("E6 文案引官方「一个事件只能连一个程序」",
          "一个中断事件只能连接一个中断服务程序" in msgs(f, "E6"))
    check("E6 文案说明「多个事件连同一程序」是允许的",
          "多个中断事件可以连接同一个中断服务程序" in msgs(f, "E6"))
    f, _ = ic.check(load(tmp,
                         line(name="A", event=10, int="INT2", cpu="ST40", eni="是"),
                         line(name="B", event=10, int="INT2", cpu="ST40", eni="是")))
    check("同一事件同一个 INT 两次不报 E6", "E6" not in codes(f))

    # ---- 10. E7 没有 ENI ---------------------------------------------- #
    print("\n== 10. E7 没有 ENI ==")
    f, _ = ic.check(load(tmp,
                         line(name="A", event=12, int="INT0", cpu="ST40", eni="否"),
                         line(name="B", event=13, int="INT1", cpu="ST40", eni="否")))
    check("全是「否」报 E7", "E7" in codes(f))
    check("E7 文案说一个都不执行", "一个中断都不会执行" in msgs(f, "E7"))
    f, _ = ic.check(load(tmp,
                         line(name="A", event=12, int="INT0", cpu="ST40", eni="否"),
                         line(name="B", event=13, int="INT1", cpu="ST40", eni="是")))
    check("有一行是「是」不报 E7", "E7" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0", cpu="ST40")))
    check("没有 ENI 列不报 E7", "E7" not in codes(f))

    # ---- 11. E8 / E9 定时中断 ------------------------------------------ #
    print("\n== 11. E8 / E9 定时中断 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=10, int="INT0", cpu="ST40",
                                   period=500, reg="SMB34", eni="是")))
    check("500 ms 报 E8", "E8" in codes(f))
    check("E8 文案给 1~255", "1~255" in msgs(f, "E8"))
    check("E8 文案指向 21/22", "21/22" in msgs(f, "E8"))
    f, _ = ic.check(load(tmp, line(name="A", event=10, int="INT0", cpu="ST40",
                                   period=255, reg="SMB34", eni="是")))
    check("255 ms 不报 E8", "E8" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=10, int="INT0", cpu="ST40",
                                   period=0, reg="SMB34", eni="是")))
    check("0 ms 报 E8", "E8" in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=10, int="INT0", cpu="ST40",
                                   period=100, reg="SMB35", eni="是")))
    check("事件 10 配 SMB35 报 E9", "E9" in codes(f))
    check("E9 文案说该用 SMB34", "SMB34" in msgs(f, "E9"))
    f, _ = ic.check(load(tmp, line(name="A", event=11, int="INT0", cpu="ST40",
                                   period=100, reg="SMB34", eni="是")))
    check("事件 11 配 SMB34 报 E9", "E9" in codes(f))
    check("E9 文案说该用 SMB35", "SMB35" in msgs(f, "E9"))
    f, _ = ic.check(load(tmp, line(name="A", event=10, int="INT0", cpu="ST40",
                                   period=100, reg="SMB34", eni="是")))
    check("事件 10 配 SMB34 不报 E9", "E9" not in codes(f))

    # ---- 12. E10 CR40 不支持信号板 ------------------------------------- #
    print("\n== 12. E10 CR40 信号板 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=35, int="INT0",
                                   owner="信号板输入0", cpu="CR40", eni="是")))
    check("CR40 用 35 号报 E10", "E10" in codes(f))
    check("E10 与 E2 不重复报（E10 必须先判）", "E2" not in codes(f))
    check("E10 文案提没有信号板插槽", "插槽" in msgs(f, "E10"))
    for n in (36, 37, 38):
        f, _ = ic.check(load(tmp, line(name=f"E{n}", event=n, int="INT0",
                                       cpu="CR40", eni="是")))
        check(f"CR40 用 {n} 号报 E10", "E10" in codes(f))
        check(f"CR40 用 {n} 号不报 E2", "E2" not in codes(f))
    f, _ = ic.check(load(tmp, line(name="A", event=35, int="INT0",
                                   cpu="ST40", eni="是")))
    check("标准型用 35 号不报 E10", "E10" not in codes(f))

    # ---- 13. E11 既 ATCH 又 DTCH --------------------------------------- #
    print("\n== 13. E11 既连又断 ==")
    f, _ = ic.check(load(tmp, line(name="A", event=12, int="INT0", cpu="ST40",
                                   eni="是", dtch="是")))
    check("dtch=是 报 E11", "E11" in codes(f))
    check("E11 是 WARN", any(x["severity"] == "WARN" for x in f if x["code"] == "E11"))
    check("E11 文案提「并禁止」", "禁止" in msgs(f, "E11"))

    # ---- 14. 退出码 ---------------------------------------------------- #
    print("\n== 14. 退出码 ==")
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + line(name="A", event=12, int="INT0", owner="HSC0",
                                      cpu="ST40", eni="是") + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表不出现「盲区」段", "没查到（盲区）" not in out)
    check("干净表仍打印边界说明", "边界（永远存在" in out)

    p2 = tmp / "bad.csv"
    p2.write_text(HEADER + "\n" + line(name="A", event=40, int="INT0",
                                       cpu="ST40", eni="是") + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p2)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    p3 = tmp / "blind.csv"
    p3.write_text(HEADER + "\n" + line(name="A", event=3, int="INT0",
                                       owner="I0.0 上升沿",
                                       cpu="ST40", eni="是") + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p3)])
    check("没查出问题但有盲区退 2", rc == 2, f"rc={rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    p4 = tmp / "noevent.csv"
    p4.write_text("位置,型号\nA,ST40\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p4)])
    check("缺事件号列退 3", rc == 3, f"rc={rc}")

    p5 = tmp / "empty.csv"
    p5.write_text(HEADER + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p5)])
    check("只有表头退 3", rc == 3, f"rc={rc}")

    # ---- 15. 渲染 ------------------------------------------------------ #
    print("\n== 15. 渲染 ==")
    rc, out = run(["check", str(p2)])
    check("越界号渲染成「不存在」", "不存在" in out)
    check("越界号不渲染成「未取得归属」", "未取得归属" not in out)

    p6 = tmp / "dead.csv"
    p6.write_text(HEADER + "\n" + line(name="A", event=29, int="INT0",
                                       cpu="ST40", eni="是") + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p6)])
    check("不支持号渲染成「**不支持**」", "**不支持**" in out)

    p7 = tmp / "pls.csv"
    p7.write_text(HEADER + "\n" + line(name="A", event=19, int="INT0",
                                       cpu="ST40", eni="是") + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p7)])
    check("19 号不判错（两页不一致）", rc == 2, f"rc={rc}")
    check("19 号的盲区提两页不一致", "两页不一致" in out)

    rc, out = run(["demo"])
    check("demo 是 CSV 且含表头", out.startswith("位置,"))
    check("demo 能直接被 check 吃下", out.count("\n") >= 10)

    # ---- 16. map 与 event ---------------------------------------------- #
    print("\n== 16. map 与 event ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 有 38 个中断源", "38 个" in out)
    check("map 有 9 个预留", "9 个预留" in out)
    check("map 有 INT 0~127", "0 ~ 127" in out)
    check("map 两套 EVNT 范围都在",
          "0-13、16-18、21-23、27、28、32" in out
          and "0-13、16-18、21-28、32、35-38" in out)
    check("map 有 ★ 标记", "★" in out)
    check("map 的 0 号标未取得归属", "0　·　（本包未取得逐号归属）" in out)
    check("map 的 10 号带 ★", "10　★" in out)
    check("map 的 11 号标 inferred", "11　·" in out and "[inferred]" in out)
    check("map 的 34 号是 PLS2", "34　★　PLS2" in out)
    check("map 的 14 号标不支持", "14　·　HSC1 方向改变　（SMART 不支持）" in out)
    check("map 里 38 行号都在", all(f"\n  {n:>2}　" in out for n in range(39)))
    check("map 有 34 号跨代陷阱专节", "三、34 号是跨代陷阱" in out)
    check("map 有经典 S7-200 那行", "| 经典 S7-200 | HSC4 外部复位 |" in out)
    check("map 有两套定时中断对照", "四、两套定时中断，别搞混" in out)
    check("map 说 SMB34 最大 255", "1~255 ms" in out)
    check("map 提 PID 向导占 SMB34", "PID 向导占的就是 SMB34" in out)
    check("map 有四条指令", "五、四条指令" in out and "CLR_EVNT" in out)
    check("map 说 DTCH 并禁止", "并禁止该中断事件" in out)
    check("map 说 DISI 事件仍排队", "事件仍然排队" in out)
    check("map 不再有「21~33 被别的资源占用」的含糊说法",
          "21~33" not in out)
    check("map 的六条易错点", "六、五个最容易错的" in out)

    rc, out = run(["event", "34"])
    check("event 34 退 0", rc == 0)
    check("event 34 是 PLS2", "**PLS2**" in out)
    check("event 34 提跨代陷阱", "跨代陷阱" in out)
    check("event 34 提经典 S7-200", "经典 S7-200" in out)
    check("event 34 说两个 EVNT 范围都不在", "两个范围里都没有它" in out)
    check("event 34 依据写「官方页面已核实」", "官方页面已核实" in out)

    rc, out = run(["event", "21"])
    check("event 21 是 T32", "**T32**" in out)
    check("event 21 提 1~32767", "32767" in out)
    check("event 21 不说是 PLS2", "PLS2" not in out)

    rc, out = run(["event", "11"])
    check("event 11 标推断", "由同类事件推断" in out)
    check("event 11 提 SMB35", "SMB35" in out)

    rc, out = run(["event", "35"])
    check("event 35 提 CR40 不支持", "CR40 不支持" in out)
    check("event 35 范围行显示标准型在", "标准型 在" in out)

    rc, out = run(["event", "23"])
    check("event 23 说端口 0 接收完成", "端口 0 接收完成" in out)
    check("event 23 标官方已核实", "已核实" in out)
    rc, out = run(["event", "9"])
    check("event 9 说端口 0 发送完成", "端口 0 发送完成" in out)
    check("event 9 提 SM4.5", "SM4.5" in out)
    rc, out = run(["event", "26"])
    check("event 26 说端口 1 发送完成", "端口 1 发送完成" in out)
    check("event 26 标推断", "推断" in out)
    rc, out = run(["event", "8"])
    check("event 8 说字符接收", "字符接收" in out)
    check("event 8 提 SMB2", "SMB2" in out)

    rc, out = run(["event", "99"])
    check("event 99 说不存在", "**不存在**" in out)
    check("event 99 提 38", "38 个" in out)

    rc, out = run(["event", "abc"])
    check("event abc 说认不出", "认不出" in out)

    # ---- 17. 文档与源码一致 -------------------------------------------- #
    print("\n== 17. 文档与源码一致 ==")
    all_codes = set(ic.CHECK_CODES)
    doc_codes = set(re.findall(r"\| (E\d+) \|", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("CHECK_CODES 正好 12 条", len(ic.CHECK_CODES) == 12)
    check("每个代码都被跑到过", all_codes <= SEEN, f"没跑到的={all_codes - SEEN}")

    check("文档写 38 个中断源", "最多 38 个" in DOC)
    check("文档写 9 个预留", "9 个预留" in DOC)
    check("文档写 INT 0~127", "0 ~ 127" in DOC)
    check("文档写两套 EVNT 范围", "0-13、16-18、21-23、27、28、32" in DOC)
    check("文档写 34 号跨代陷阱", "HSC4 外部复位" in DOC and "PLS2" in DOC)
    check("文档写自由口六个号已落地", "8 / 9 / 23 / 24 / 25 / 26" in DOC)
    check("文档写 0-7 仍未取得", "0-7 这 8 个号" in DOC)
    check("文档写跨版本纠正", "跨版本纠正" in DOC)
    check("文档写字符接收暂存 SMB2", "SMB2" in DOC)
    check("文档写 E10 必须排在 E2 前面", "E10 更具体，必须排在 E2 前面" in DOC)
    check("文档写 SMB34 最大 255", "1~255 ms" in DOC)
    check("文档写 21 不是 PLS2", "21 不是 PLS2" in DOC)
    check("文档写「ATCH 了但没 ENI」", "没有 ENI，ATCH 了也一个都不执行" in DOC)
    check("文档写 DTCH 并禁止", "切断关联，**并禁止该中断事件**" in DOC)
    check("文档有来源分级表", "| 结论 | 来源 | 分级 |" in DOC)
    check("文档把 9 个预留的具体号列为不猜", "9 个预留具体是哪 9 个号" in DOC)

    check("源码 docstring 列了 E0-E11",
          all(f"E{i}" in SRC for i in range(12)))
    check("源码 docstring 写明退出码约定", "退出码：0 查了且干净" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          all("没给 CPU" not in b and "没有「全局允许中断」列" not in b
              for b in ic.BOUNDARY))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
