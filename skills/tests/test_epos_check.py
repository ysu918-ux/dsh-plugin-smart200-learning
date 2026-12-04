#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_epos_check.py —— EPOS 指令库（SINA_POS）参数核对的回归（纯离线）。

钉九类事：

1. **官方硬数字**：软件 V2.4 / CPU 家族 V2.7 / 库 **188** 字节 / **111** 报文 /
   Control_table **12** 字节 / Status_table **8** 字节 / ModePos **1~8** /
   段号 **0~15** / OverV **199%** / OverAcc 与 OverDec **100%**。
2. **官方注意 2**：`ConfigEpos.%X0` 与 `%X1` 必须**始终**为 1，缺一个报 ERROR。
3. **官方注意 4**：`ModePos` 不能为 0，且点名「特别是初次上电启动时」。
4. **ModePos 与 Position 的语义会变**：模式 1/2 是位置、模式 6 是**段号**（0~15）。
5. **官方注意 3**：指针必须带 `&`，少了是 WARN；落错区是 ERROR。
6. **两张表与库区的重叠按地址去重**：十行同址只报一次，不刷屏。
7. **`%X8` 只在模式 2/3、`%X7` 只在模式 6**：别处置了只是不起作用（WARN）。
8. **干净表退 0**：永远成立的边界说明**不算盲区**（第二十次钉这条）。
9. **`%X4` 与 `%X5` 官方没定义**：`bits` 子命令必须说「官方表里没有定义」，不猜。

跑法：python tests/test_epos_check.py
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
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))

import epos_check as ep  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "epos.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "epos_check.py").read_text(encoding="utf-8")

COLS = ["名称", "ModePos", "Position", "Velocity", "EnableAxis",
        "CancelTraversing", "IntermediateStop", "Execute",
        "St_I_add", "St_Q_add", "Control_table", "Status_table",
        "库存储区", "OverV", "OverAcc", "OverDec", "ConfigEpos",
        "软件版本", "CPU家族", "报文", "V90固件", "V-ASSISTANT",
        "触发间隔", "通信周期", "限位接PLC"]
HEADER = ",".join(COLS)
KEY = {"name": "名称", "mode_pos": "ModePos", "position": "Position",
       "velocity": "Velocity", "enable_axis": "EnableAxis",
       "cancel_trav": "CancelTraversing", "inter_stop": "IntermediateStop",
       "execute": "Execute", "st_i": "St_I_add", "st_q": "St_Q_add",
       "ctrl": "Control_table", "stat": "Status_table", "lib_vb": "库存储区",
       "over_v": "OverV", "over_acc": "OverAcc", "over_dec": "OverDec",
       "config": "ConfigEpos", "sw": "软件版本", "cpu_fw": "CPU家族",
       "telegram": "报文", "v90_fw": "V90固件", "vas": "V-ASSISTANT",
       "trig_ms": "触发间隔", "comm_ms": "通信周期", "limit_plc": "限位接PLC"}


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
    return " / ".join(f["text"] for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = ep.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ep.main(argv)
    return rc, buf.getvalue()


def run_both(argv: list[str]) -> tuple[int, str, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = ep.main(argv)
    return rc, o.getvalue(), e.getvalue()


# 一条完全合法的调用（模式 2 绝对定位）
GOOD = dict(name="轴1", mode_pos=2, position=100000, velocity=1000,
            enable_axis="是", cancel_trav="是", inter_stop="是", execute="是",
            st_i="&IB128", st_q="&QB128", ctrl="&VB8000", stat="&VB7500",
            lib_vb="VB0", over_v=100, over_acc=100, over_dec=100,
            config="16#0103", sw="V2.7", cpu_fw="V2.7", telegram=111,
            v90_fw="V1.05.01", vas="V1.08", trig_ms=10, comm_ms=4,
            limit_plc="否")


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="eptest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 100", ep.parse_int("100") == 100)
    check("parse_int 100000", ep.parse_int("100000") == 100000)
    check("parse_int ModePos=2", ep.parse_int("ModePos=2") == 2)
    check("parse_int #3", ep.parse_int("#3") == 3)
    check("parse_int 空", ep.parse_int("") is None)
    check("parse_int 字母", ep.parse_int("abc") is None)

    check("parse_dword 16#0103", ep.parse_dword("16#0103") == 259)
    check("parse_dword 0x0103", ep.parse_dword("0x0103") == 259)
    check("parse_dword 十进制 259", ep.parse_dword("259") == 259)
    check("parse_dword 16# 空值", ep.parse_dword("16#") is None)
    check("parse_dword 0x 非法", ep.parse_dword("0xZZ") is None)
    check("parse_dword 空", ep.parse_dword("") is None)

    check("parse_bool 是", ep.parse_bool("是") is True)
    check("parse_bool 否", ep.parse_bool("否") is False)
    check("parse_bool 1", ep.parse_bool("1") is True)
    check("parse_bool 0", ep.parse_bool("0") is False)
    check("parse_bool 空", ep.parse_bool("") is None)
    check("parse_bool 也许", ep.parse_bool("也许") is None)

    check("parse_ptr &VB8000", ep.parse_ptr("&VB8000") == (("V", 8000), True))
    check("parse_ptr VB8000 无 &", ep.parse_ptr("VB8000") == (("V", 8000), False))
    check("parse_ptr &IB128", ep.parse_ptr("&IB128") == (("I", 128), True))
    check("parse_ptr QB128", ep.parse_ptr("QB128") == (("Q", 128), False))
    check("parse_ptr &VW100", ep.parse_ptr("&VW100") == (("V", 100), True))
    check("parse_ptr 空", ep.parse_ptr("") == (None, False))
    check("parse_ptr 字母", ep.parse_ptr("abc") == (None, False))
    check("parse_ptr 带小数点不认", ep.parse_ptr("&VB8000.1") == (None, True))

    check("parse_vb VB0", ep.parse_vb("VB0") == 0)
    check("parse_vb &VB100", ep.parse_vb("&VB100") == 100)
    check("parse_vb 纯数字", ep.parse_vb("500") == 500)
    check("parse_vb 空", ep.parse_vb("") is None)
    check("parse_vb 字母", ep.parse_vb("abc") is None)

    check("parse_ver V2.7", ep.parse_ver("V2.7") == (2, 7))
    check("parse_ver V1.05.01", ep.parse_ver("V1.05.01") == (1, 5, 1))
    check("parse_ver 1.05.01", ep.parse_ver("1.05.01") == (1, 5, 1))
    check("parse_ver 空", ep.parse_ver("") is None)
    check("parse_ver 字母", ep.parse_ver("abc") is None)
    check("V1.05.01 不低于门槛", not (ep.parse_ver("V1.05.01") < ep.LIMIT_FW_MIN))
    check("V1.03.00 低于门槛", ep.parse_ver("V1.03.00") < ep.LIMIT_FW_MIN)

    check("parse_used VB0-200", ep.parse_used("VB0-200") == [(0, 200)])
    check("parse_used 单点", ep.parse_used("VB100") == [(100, 100)])
    check("parse_used 两段", len(ep.parse_used("VB0-200,VB300")) == 2)
    check("parse_used 空", ep.parse_used("") == [])
    check("parse_used 垃圾", ep.parse_used("xyz") == [])

    check("_field 名称", ep._field("名称") == "name")
    check("_field ModePos", ep._field("ModePos") == "mode_pos")
    check("_field 库存储区", ep._field("库存储区") == "lib_vb")
    check("_field ConfigEpos", ep._field("ConfigEpos") == "config")
    check("_field 不存在", ep._field("不存在") is None)

    # ---- 2. 位解码 ---------------------------------------------------- #
    print("\n== 2. 位解码 ==")
    check("bits_of 259", ep.bits_of(259) == [0, 1, 8])
    check("bits_of 0", ep.bits_of(0) == [])
    check("config_bit_name 0", ep.config_bit_name(0) == "OFF2 停止")
    check("config_bit_name 1", ep.config_bit_name(1) == "OFF3 停止")
    check("config_bit_name 3", ep.config_bit_name(3) == "激活硬件限位")
    check("config_bit_name 4 说官方没定义",
          "官方表里没有定义" in ep.config_bit_name(4))
    check("config_bit_name 5 说官方没定义",
          "官方表里没有定义" in ep.config_bit_name(5))
    check("config_bit_name 9 说官方没定义",
          "官方表里没有定义" in ep.config_bit_name(9))

    # ---- 3. EP0 认不出 ------------------------------------------------- #
    print("\n== 3. EP0 认不出 ==")
    f, _b = ep.check(load(tmp, line(name="模式乱", mode_pos="abc")))
    check("EP0 ModePos 认不出", "EP0" in codes(f))
    check("EP0 ModePos 文案", "ModePos" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="表乱", mode_pos=2, ctrl="8000x")))
    check("EP0 Control_table 认不出", "Control_table" in msgs(f, "EP0"))
    check("EP0 引官方注意 3", "&VB8000" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="状态乱", mode_pos=2, stat="abc")))
    check("EP0 Status_table 认不出", "Status_table" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="I 区错", mode_pos=2, st_i="&VB128")))
    check("EP0 St_I_add 必须在 I 区", "必须是 I 区" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="Q 区错", mode_pos=2, st_q="&VB128")))
    check("EP0 St_Q_add 必须在 Q 区", "必须是 Q 区" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="表落 Q", mode_pos=2, ctrl="&QB8000")))
    check("EP0 Control_table 落错区", "落在 Q 区" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="少 &", mode_pos=2, ctrl="VB8000")))
    check("EP0 少 & 是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "EP0"))
    check("EP0 少 & 文案", "没写 & 前缀" in msgs(f, "EP0"))

    f, _b = ep.check(load(tmp, line(name="配置字乱", mode_pos=2, config="0xZZ")))
    check("EP0 ConfigEpos 认不出", "ConfigEpos" in msgs(f, "EP0"))

    # ---- 4. EP1 ModePos 范围 ------------------------------------------- #
    print("\n== 4. EP1 ModePos ==")
    for bad in (0, 9, -1):
        f, _b = ep.check(load(tmp, line(name=f"模式{bad}", mode_pos=bad)))
        check(f"EP1 ModePos={bad} 报错", "EP1" in codes(f))
    f, _b = ep.check(load(tmp, line(name="模式0", mode_pos=0)))
    check("EP1 说「不能为 0」", "不能为 0" in msgs(f, "EP1"))
    check("EP1 点名「初次上电启动」", "初次上电启动" in msgs(f, "EP1"))
    check("EP1 是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "EP1"))
    for ok in (1, 8):
        f, _b = ep.check(load(tmp, line(name=f"模式{ok}", mode_pos=ok,
                                       position=0, velocity=1000)))
        check(f"EP1 ModePos={ok} 不报", "EP1" not in codes(f))

    # ---- 5. EP2 %X0 / %X1 ---------------------------------------------- #
    print("\n== 5. EP2 %X0/%X1 必须为 1 ==")
    f, _b = ep.check(load(tmp, line(name="缺 X0", mode_pos=2, position=1,
                                    velocity=1, config="16#0002")))
    check("EP2 缺 %X0 报错", "EP2" in codes(f))
    check("EP2 文案带 %X0", "%X0" in msgs(f, "EP2"))

    f, _b = ep.check(load(tmp, line(name="缺 X1", mode_pos=2, position=1,
                                    velocity=1, config="16#0001")))
    check("EP2 缺 %X1 报错", "EP2" in codes(f))
    check("EP2 文案带 %X1", "%X1" in msgs(f, "EP2"))

    f, _b = ep.check(load(tmp, line(name="两位都缺", mode_pos=2, position=1,
                                    velocity=1, config="16#0000")))
    check("EP2 两位都缺报两条", len([x for x in f if x["code"] == "EP2"]) == 2)
    check("EP2 引官方注意 2", "始终为 1" in msgs(f, "EP2"))

    f, _b = ep.check(load(tmp, line(name="都置了", mode_pos=2, position=1,
                                    velocity=1, config="16#0003")))
    check("EP2 两位都置不报", "EP2" not in codes(f))

    # ---- 6. EP3 ModePos 与 Position / Velocity -------------------------- #
    print("\n== 6. EP3 参数配对 ==")
    f, _b = ep.check(load(tmp, line(name="模式1缺位置", mode_pos=1,
                                    velocity=1000)))
    check("EP3 模式 1 缺 Position", "EP3" in codes(f))
    check("EP3 文案引官方参数表", "位置设定值" in msgs(f, "EP3"))

    f, _b = ep.check(load(tmp, line(name="模式2缺速度", mode_pos=2,
                                    position=1000)))
    check("EP3 模式 2 缺 Velocity 是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "EP3"))

    f, _b = ep.check(load(tmp, line(name="速度0", mode_pos=2, position=1000,
                                    velocity=0)))
    check("EP3 模式 2 Velocity=0 报警", "EP3" in codes(f))

    f, _b = ep.check(load(tmp, line(name="模式3缺速度", mode_pos=3)))
    check("EP3 模式 3 缺 Velocity 是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "EP3"))

    f, _b = ep.check(load(tmp, line(name="模式3速度0", mode_pos=3, velocity=0)))
    check("EP3 模式 3 Velocity=0 报错", "EP3" in codes(f))

    f, _b = ep.check(load(tmp, line(name="模式3填位置", mode_pos=3,
                                    velocity=1000, position=5000)))
    check("EP3 模式 3 填 Position 是 INFO",
          any(x["severity"] == "INFO" for x in f if x["code"] == "EP3"))

    for seg in (0, 15):
        f, _b = ep.check(load(tmp, line(name=f"段{seg}", mode_pos=6,
                                       position=seg)))
        check(f"EP3 段号 {seg} 合法", "EP3" not in codes(f))
    for seg in (16, -1):
        f, _b = ep.check(load(tmp, line(name=f"段{seg}", mode_pos=6,
                                       position=seg)))
        check(f"EP3 段号 {seg} 越界", "EP3" in codes(f))

    f, _b = ep.check(load(tmp, line(name="模式6缺段号", mode_pos=6)))
    check("EP3 模式 6 缺段号报错", "EP3" in codes(f))
    check("EP3 说「是程序段号，不是位置」",
          "不是位置" in msgs(f, "EP3"))

    f, _b = ep.check(load(tmp, line(name="模式6填速度", mode_pos=6, position=0,
                                    velocity=500)))
    check("EP3 模式 6 填 Velocity 是 INFO",
          any(x["severity"] == "INFO" for x in f if x["code"] == "EP3"))

    for m in (4, 5, 7, 8):
        f, _b = ep.check(load(tmp, line(name=f"模式{m}填位置", mode_pos=m,
                                       position=5000)))
        check(f"EP3 模式 {m} 填 Position 是 INFO",
              any(x["severity"] == "INFO" for x in f if x["code"] == "EP3"))

    # ---- 7. EP4 库存储区 ----------------------------------------------- #
    print("\n== 7. EP4 库存储区 ==")
    f, _b = ep.check(load(tmp, line(name="库超 V", mode_pos=2, position=1,
                                    velocity=1, lib_vb="VB8100")), v_size=8192)
    check("EP4 库区超出 V 区", "EP4" in codes(f))
    check("EP4 文案给 188", "188" in msgs(f, "EP4"))
    check("EP4 引对话框原文", "全局 V 存储器" in msgs(f, "EP4"))

    f, _b = ep.check(load(tmp, line(name="库刚好", mode_pos=2, position=1,
                                    velocity=1, lib_vb="VB8004")), v_size=8192)
    check("EP4 库区刚好放满不报", "EP4" not in codes(f))

    f, _b = ep.check(load(tmp, line(name="库被占", mode_pos=2, position=1,
                                    velocity=1, lib_vb="VB0")),
                     used=ep.parse_used("VB100-200"))
    check("EP4 与程序占用重叠", "EP4" in codes(f))
    check("EP4 引官方注意 1", "程序中其他地方不能占用" in msgs(f, "EP4"))

    f, _b = ep.check(load(tmp, line(name="库没重叠", mode_pos=2, position=1,
                                    velocity=1, lib_vb="VB0")),
                     used=ep.parse_used("VB500-600"))
    check("EP4 不重叠不报", "EP4" not in codes(f))

    f, _b = ep.check(load(
        tmp,
        line(name="A", mode_pos=2, position=1, velocity=1, lib_vb="VB0"),
        line(name="B", mode_pos=2, position=1, velocity=1, lib_vb="VB0")),
        used=ep.parse_used("VB100-200"))
    hits = [x for x in f if x["code"] == "EP4" and "落在程序已占用" in x["text"]]
    check("EP4 同址多行只报一次（去重）", len(hits) == 1, f"实际 {len(hits)}")

    f, _b = ep.check(load(
        tmp,
        line(name="A", mode_pos=2, position=1, velocity=1, lib_vb="VB8100"),
        line(name="B", mode_pos=2, position=1, velocity=1, lib_vb="VB8100")),
        v_size=8192)
    hits = [x for x in f if x["code"] == "EP4" and "全局 V 存储器" in x["text"]]
    check("EP4 库区超 V 区同址多行只报一次（去重）",
          len(hits) == 1, f"实际 {len(hits)}")

    # ---- 8. EP5 两张表 ------------------------------------------------- #
    print("\n== 8. EP5 两张表 ==")
    f, _b = ep.check(load(tmp, line(name="表重叠", mode_pos=2, position=1,
                                    velocity=1, ctrl="&VB8000",
                                    stat="&VB8006")))
    check("EP5 两张表重叠", "EP5" in codes(f))
    check("EP5 文案给 12 字节", "12 字节" in msgs(f, "EP5"))

    f, _b = ep.check(load(tmp, line(name="表相邻", mode_pos=2, position=1,
                                    velocity=1, ctrl="&VB8000",
                                    stat="&VB8012")))
    check("EP5 相邻不算重叠", "EP5" not in codes(f))

    f, _b = ep.check(load(tmp, line(name="表 8 字节", mode_pos=2, position=1,
                                    velocity=1, ctrl="&VB8008",
                                    stat="&VB8000")))
    check("EP5 状态表 8 字节刚好不碰控制表", "EP5" not in codes(f))

    f, _b = ep.check(load(tmp, line(name="表超 V", mode_pos=2, position=1,
                                    velocity=1, ctrl="&VB8190")), v_size=8192)
    check("EP5 Control_table 超 V 区", "EP5" in codes(f))

    f, _b = ep.check(load(tmp, line(name="状态表超 V", mode_pos=2, position=1,
                                    velocity=1, stat="&VB8190")), v_size=8192)
    check("EP5 Status_table 超 V 区", "EP5" in codes(f))

    f, _b = ep.check(load(tmp, line(name="表压库区", mode_pos=2, position=1,
                                    velocity=1, lib_vb="VB0",
                                    ctrl="&VB100")))
    check("EP5 表压在库区里", "EP5" in codes(f))
    check("EP5 说明这条是推的", "inferred" in msgs(f, "EP5"))

    # ---- 9. EP6 OverV / OverAcc / OverDec ------------------------------- #
    print("\n== 9. EP6 百分比越界 ==")
    f, _b = ep.check(load(tmp, line(name="OverV 200", mode_pos=2, position=1,
                                    velocity=1, over_v=200)))
    check("EP6 OverV=200 报错", "EP6" in codes(f))
    f, _b = ep.check(load(tmp, line(name="OverV 199", mode_pos=2, position=1,
                                    velocity=1, over_v=199)))
    check("EP6 OverV=199 不报", "EP6" not in codes(f))
    f, _b = ep.check(load(tmp, line(name="OverAcc 101", mode_pos=2, position=1,
                                    velocity=1, over_acc=101)))
    check("EP6 OverAcc=101 报错", "EP6" in codes(f))
    f, _b = ep.check(load(tmp, line(name="OverDec 101", mode_pos=2, position=1,
                                    velocity=1, over_dec=101)))
    check("EP6 OverDec=101 报错", "EP6" in codes(f))
    f, _b = ep.check(load(tmp, line(name="OverV 负数", mode_pos=2, position=1,
                                    velocity=1, over_v=-1)))
    check("EP6 OverV 负数报错", "EP6" in codes(f))

    # ---- 10. EP7 %X8 只在模式 2/3 --------------------------------------- #
    print("\n== 10. EP7 %X8 ==")
    f, _b = ep.check(load(tmp, line(name="X8 模式1", mode_pos=1, position=1000,
                                    velocity=1000, config="16#0103")))
    check("EP7 %X8 用在模式 1 报警", "EP7" in codes(f))
    check("EP7 说「仅在模式 2 和模式 3 下有效」",
          "模式 2" in msgs(f, "EP7") and "模式 3" in msgs(f, "EP7"))
    check("EP7 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "EP7"))
    for m in (2, 3):
        kw = dict(name=f"X8 模式{m}", mode_pos=m, config="16#0103",
                  position=1000, velocity=1000)
        f, _b = ep.check(load(tmp, line(**kw)))
        check(f"EP7 %X8 用在模式 {m} 不报", "EP7" not in codes(f))

    # ---- 11. EP8 %X7 只在模式 6 ----------------------------------------- #
    print("\n== 11. EP8 %X7 ==")
    f, _b = ep.check(load(tmp, line(name="X7 模式2", mode_pos=2, position=1000,
                                    velocity=1000, config="16#0083")))
    check("EP8 %X7 用在模式 2 报警", "EP8" in codes(f))
    check("EP8 提 STW1.13", "STW1.13" in msgs(f, "EP8"))
    f, _b = ep.check(load(tmp, line(name="X7 模式6", mode_pos=6, position=0,
                                    config="16#0083")))
    check("EP8 %X7 用在模式 6 不报", "EP8" not in codes(f))

    # ---- 12. EP9 限位接 PLC -------------------------------------------- #
    print("\n== 12. EP9 限位接 PLC ==")
    f, _b = ep.check(load(tmp, line(name="X3 但没接", mode_pos=2, position=1,
                                    velocity=1, config="16#000B",
                                    limit_plc="否")))
    check("EP9 %X3 置了但限位不接 PLC", "EP9" in codes(f))

    f, _b = ep.check(load(tmp, line(name="X3 老固件", mode_pos=2, position=1,
                                    velocity=1, config="16#000B",
                                    limit_plc="是", v90_fw="V1.03.00",
                                    vas="V1.08")))
    check("EP9 V90 固件不够报错", "EP9" in codes(f))
    check("EP9 提 P29150=4", "P29150=4" in msgs(f, "EP9"))
    check("EP9 用原始版本串", "V1.03.00" in msgs(f, "EP9"))

    f, _b = ep.check(load(tmp, line(name="X3 老调试软件", mode_pos=2, position=1,
                                    velocity=1, config="16#000B",
                                    limit_plc="是", v90_fw="V1.05.01",
                                    vas="V1.06")))
    check("EP9 V-ASSISTANT 不够是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "EP9"))
    check("EP9 提 V1.08", "V1.08" in msgs(f, "EP9"))

    f, _b = ep.check(load(tmp, line(name="X3 全达标", mode_pos=2, position=1,
                                    velocity=1, config="16#000B",
                                    limit_plc="是", v90_fw="V1.05.01",
                                    vas="V1.08")))
    check("EP9 条件全达标不报", "EP9" not in codes(f))

    f, _b = ep.check(load(tmp, line(name="没置 X3", mode_pos=2, position=1,
                                    velocity=1, config="16#0003",
                                    limit_plc="否")))
    check("EP9 没置 %X3 不报", "EP9" not in codes(f))

    # ---- 13. EP10 报文号 ----------------------------------------------- #
    print("\n== 13. EP10 报文 ==")
    f, _b = ep.check(load(tmp, line(name="报文 1", mode_pos=2, position=1,
                                    velocity=1, telegram=1)))
    check("EP10 报文不是 111 报错", "EP10" in codes(f))
    check("EP10 说必须 111", "111" in msgs(f, "EP10"))
    f, _b = ep.check(load(tmp, line(name="报文 111", mode_pos=2, position=1,
                                    velocity=1, telegram=111)))
    check("EP10 报文 111 不报", "EP10" not in codes(f))
    f, _b = ep.check(load(tmp, line(name="报文 3", mode_pos=2, position=1,
                                    velocity=1, telegram=3)))
    check("EP10 报文 3 也报错", "EP10" in codes(f))

    # ---- 14. EP11 触发间隔 --------------------------------------------- #
    print("\n== 14. EP11 触发间隔 ==")
    f, _b = ep.check(load(tmp, line(name="4/4", mode_pos=2, position=1,
                                    velocity=1, trig_ms=4, comm_ms=4)))
    check("EP11 间隔 1 个周期报警", "EP11" in codes(f))
    check("EP11 说 2 个周期", "2 个周期" in msgs(f, "EP11"))
    f, _b = ep.check(load(tmp, line(name="7/4", mode_pos=2, position=1,
                                    velocity=1, trig_ms=7, comm_ms=4)))
    check("EP11 间隔 7ms/周期 4ms 报警", "EP11" in codes(f))
    for t in (8, 10):
        f, _b = ep.check(load(tmp, line(name=f"{t}/4", mode_pos=2, position=1,
                                        velocity=1, trig_ms=t, comm_ms=4)))
        check(f"EP11 间隔 {t}ms/周期 4ms 不报", "EP11" not in codes(f))
    f, _b = ep.check(load(tmp, line(name="7/4", mode_pos=2, position=1,
                                    velocity=1, trig_ms=7, comm_ms=4)))
    check("EP11 引官方 4ms→10ms 例子", "建议 10ms" in msgs(f, "EP11"))

    # ---- 15. EP12 版本门槛 --------------------------------------------- #
    print("\n== 15. EP12 版本 ==")
    f, _b = ep.check(load(tmp, line(name="软件 V2.3", mode_pos=2, position=1,
                                    velocity=1, sw="V2.3")))
    check("EP12 软件 V2.3 报错", "EP12" in codes(f))
    check("EP12 提两种安装方法", "库更新工具" in msgs(f, "EP12"))
    f, _b = ep.check(load(tmp, line(name="软件 V2.4", mode_pos=2, position=1,
                                    velocity=1, sw="V2.4")))
    check("EP12 软件 V2.4 不报", "EP12" not in codes(f))
    f, _b = ep.check(load(tmp, line(name="家族 V2.6", mode_pos=2, position=1,
                                    velocity=1, cpu_fw="V2.6")))
    check("EP12 CPU 家族 V2.6 是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "EP12"))
    f, _b = ep.check(load(tmp, line(name="家族 V2.7", mode_pos=2, position=1,
                                    velocity=1, cpu_fw="V2.7")))
    check("EP12 CPU 家族 V2.7 不报", "EP12" not in codes(f))

    # ---- 16. 盲区 ------------------------------------------------------- #
    print("\n== 16. 盲区 ==")
    f, b = ep.check(load(tmp, line(name="只填模式", mode_pos=2)))
    check("没填库存储区算盲区", any("库存储区" in x for x in b))
    check("没填 ConfigEpos 算盲区", any("ConfigEpos" in x for x in b))
    check("没填两张表算盲区", any("Control_table" in x for x in b))
    check("没填百分比算盲区", any("OverV" in x for x in b))
    check("没填报文号算盲区", any("报文号" in x for x in b))
    check("没填触发间隔算盲区", any("触发间隔" in x for x in b))
    check("没填软件版本算盲区", any("软件版本" in x for x in b))
    check("没填 V90 固件算盲区", any("V90 固件" in x for x in b))
    f, b = ep.check(load(tmp, line(name="有库区没 V 大小", mode_pos=2,
                                   lib_vb="VB0")))
    check("给了库区但没给 --v-size 算盲区", any("V 区大小" in x for x in b))

    # ---- 17. BOUNDARY --------------------------------------------------- #
    print("\n== 17. BOUNDARY ==")
    check("BOUNDARY 有 10 条以上", len(ep.BOUNDARY) >= 10)
    check("BOUNDARY 里没有裸「盲区」二字",
          all("盲区" not in x for x in ep.BOUNDARY))
    check("BOUNDARY 里没有 markdown 粗体",
          all("**" not in x for x in ep.BOUNDARY))
    joined = "\n".join(ep.BOUNDARY)
    check("BOUNDARY 说三条路径分工", "开环" in joined and "闭环" in joined)
    check("BOUNDARY 说 188 字节", "188" in joined)
    check("BOUNDARY 说 %X4/%X5 没定义", "%X4" in joined)
    check("BOUNDARY 说 Error ID5 无码表", "Error ID5" in joined)
    check("BOUNDARY 说 Warn/Fault 无码表", "Fault_code" in joined)
    check("BOUNDARY 说官方例程不能直接用", "不能直接用于实际项目" in joined)
    check("BOUNDARY 说 V2.4 与 V2.7 不是一回事", "不是一回事" in joined)

    # ---- 18. 干净表退 0 -------------------------------------------------- #
    print("\n== 18. 干净表退 0 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n" + line(**GOOD) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(clean), "--v-size", "8KB",
                   "--used", "VB300-400"])
    check("干净表退 0", rc == 0, f"实际 {rc}")
    check("干净表说没查出问题", "没查出问题" in out)
    check("干净表不出现盲区小节", "不是通过" not in out)
    check("干净表仍渲染边界", "边界（永远成立，不算盲区）" in out)
    check("干净表不因 BOUNDARY 退 2", rc != 2)

    rc, out = run(["check", str(clean)])
    check("干净表不给 --v-size 退 2", rc == 2, f"实际 {rc}")

    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + line(**{**GOOD, "mode_pos": 0}) + "\n",
                   encoding="utf-8-sig")
    rc, out = run(["check", str(bad), "--v-size", "8KB"])
    check("有 ERROR 退 1", rc == 1, f"实际 {rc}")
    check("退 1 时打印问题", "问题" in out)

    # ---- 19. 退出码 3 ---------------------------------------------------- #
    print("\n== 19. 退出码 3 ==")
    rc, _o, err = run_both(["check", str(tmp / "nope.csv")])
    check("找不到文件退 3", rc == 3)
    check("找不到文件有提示", "找不到文件" in err)
    rc, _o, err = run_both(["check", str(clean), "--v-size", "abc"])
    check("--v-size 解析不了退 3", rc == 3)
    check("--v-size 提示写法", "8KB" in err)
    rc, _o, err = run_both(["check", str(clean), "--used", "xyz"])
    check("--used 解析不了退 3", rc == 3)
    check("--used 提示写法", "VB0-200" in err)
    empty = tmp / "empty.csv"
    empty.write_text("", encoding="utf-8")
    rc, _o, err = run_both(["check", str(empty)])
    check("空 CSV 退 3", rc == 3)
    check("空 CSV 说没有表头", "表头" in err)
    nomode = tmp / "nomode.csv"
    nomode.write_text("名称,位置\n甲,1\n", encoding="utf-8-sig")
    rc, _o, err = run_both(["check", str(nomode)])
    check("缺 ModePos 列退 3", rc == 3)
    check("缺 ModePos 列有提示", "ModePos" in err)

    # ---- 20. demo ------------------------------------------------------- #
    print("\n== 20. demo ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    rows = [x for x in out.strip().split("\n") if x]
    check("demo 有 16 行（表头 + 15 条）", len(rows) == 16, f"实际 {len(rows)}")
    check("demo 表头有 ModePos", "ModePos" in rows[0])
    check("demo 表头有 ConfigEpos", "ConfigEpos" in rows[0])
    demo_path = tmp / "demo.csv"
    demo_path.write_text(out, encoding="utf-8-sig")
    drows, derr = ep.load_rows(demo_path)
    check("demo 能被 load_rows 读回", not derr and len(drows) == 15,
          f"err={derr} n={len(drows)}")

    rc, out = run(["check", str(demo_path), "--v-size", "8KB",
                   "--used", "VB100-200", "--json"])
    data = json.loads(out)
    dcodes = {x["code"] for x in data["findings"]}
    SEEN.update(dcodes)
    missing = [c for c in ep.CHECK_CODES if c not in dcodes]
    check(f"demo 覆盖 EP0–EP12 全部 13 个码（缺 {missing}）", not missing)
    check("demo 的 JSON 带 boundary", "boundary" in data)
    check("demo 的 JSON 带 codes", len(data["codes"]) == 13)

    # ---- 21. bits ------------------------------------------------------- #
    print("\n== 21. bits ==")
    rc, out = run(["bits", "--config", "0x0103"])
    check("bits 退 0", rc == 0)
    check("bits 解出 %X0", "%X0" in out)
    check("bits 解出 %X8", "%X8" in out)
    check("bits 给十进制", "259" in out)
    check("bits 说 %X4/%X5 官方没定义", "官方表里没有定义" in out)

    rc, out = run(["bits", "--config", "0"])
    check("bits 0 提示 %X0 必须为 1", "%X0 必须始终为 1" in out)
    check("bits 0 提示 %X1 必须为 1", "%X1 必须始终为 1" in out)

    rc, out = run(["bits", "--config", "0x0010"])
    check("bits 只置 %X4 时说官方没定义", "官方表里没有定义" in out)

    rc, out = run(["bits"])
    check("bits 无参数给用法", "没给值" in out)

    # ---- 22. map -------------------------------------------------------- #
    print("\n== 22. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    for kw in ("188", "111", "12 字节", "8 字节", "V2.4", "V2.7",
               "ModePos", "1~8", "0~15", "199", "100",
               "SINA_POS", "Control_table", "Status_table", "ConfigEpos",
               "EP0", "EP12", "official", "inferred", "工具分工",
               "P29150=4", "V1.08", "开环", "闭环"):
        check(f"map 含「{kw}」", kw in out)
    check("map 列了 13 条 EP", all(f"EP{i}" in out for i in range(13)))
    check("map 有盲区小节", "盲区" in out)
    check("map 说 %X4/%X5 不猜", "%X4 与 %X5 官方表里没有定义" in out)
    check("map 有任务模式表", "固定挡块" in out and "急动" in out)

    # ---- 23. 文档与代码一致 ---------------------------------------------- #
    print("\n== 23. 文档与代码一致 ==")
    for c in ep.CHECK_CODES:
        check(f"文档里有 {c}", c in DOC)
        check(f"源码里有 {c}", c in SRC)
    for num in ("188", "111", "12", "8", "199", "100", "2.4", "2.7"):
        check(f"文档写明 {num}", num in DOC)
    check("文档写明 ModePos 1~8", "1~8" in DOC)
    check("文档写明段号 0~15", "0~15" in DOC)
    check("文档写明 %X4/%X5 没定义", "%X4" in DOC and "%X5" in DOC)
    check("文档写明 Error ID5 无码表", "Error ID5" in DOC)
    check("文档写明 P29150=4", "P29150" in DOC)
    check("文档写明三种路径", "开环" in DOC and "闭环" in DOC)
    check("文档有来源分级", "official" in DOC and "inferred" in DOC)
    check("文档有盲区小节", "盲区" in DOC)
    check("文档有工具分工", "工具分工" in DOC)
    check("文档写退出码 2 不是通过", "不是通过" in DOC)
    check("文档长度像话", len(DOC) > 6000, f"{len(DOC)} 字符")

    # ---- 汇总 ----------------------------------------------------------- #
    missing = [c for c in ep.CHECK_CODES if c not in SEEN]
    check(f"每个 EP 代码都被至少一个用例触发过（缺 {missing}）", not missing)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
