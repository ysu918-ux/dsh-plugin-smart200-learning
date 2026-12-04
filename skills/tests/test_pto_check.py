#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pto_check.py —— PTO / PWM 脉冲输出组态回归（纯离线）。

钉七类事：

1. **三路输出点是 Q0.0 / Q0.1 / Q0.3**——第三个通道跳过 Q0.2，这一条错得最多。
2. **同一个 SMW68，PTO 里是频率、PWM 里是周期**；控制字节 bit6 是 0=PWM / 1=PTO。
3. **更新位不置，写进去的值不生效**（bit0 频率、bit1 脉宽、bit2 脉冲数）。
4. **频率上限单段 65,535 / 多段 100,000**——多段比单段高，方向不能反。
5. **中断事件号 19 / 20 / 34**，21 不存在（PLS2 是 34）。
6. **SM66.7 是「空闲」不是「正在输出」**；单段只能排队一个脉冲串。
7. **干净表能退 0**：永远成立的边界说明不算盲区，否则退出码里就永远没有 0。

跑法：python tests/test_pto_check.py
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

import pto_check as pt  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "pto-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "pto_check.py").read_text(encoding="utf-8")

COLS = ["通道名", "通道", "输出点", "型号", "固件", "模式", "控制字节",
        "频率", "周期", "时基", "脉宽", "脉冲数", "段数", "每段字节",
        "每段耗时", "排队串数", "事件号", "状态位",
        "更新频率", "更新脉冲数", "更新脉宽"]
HEADER = ",".join(COLS)
KEY = {"name": "通道名", "ch": "通道", "point": "输出点", "cpu": "型号",
       "fw": "固件", "mode": "模式", "ctrl": "控制字节", "hz": "频率",
       "cycle": "周期", "tb": "时基", "width": "脉宽", "pulses": "脉冲数",
       "segs": "段数", "seg_bytes": "每段字节", "seg_ts_us": "每段耗时",
       "queue": "排队串数", "event": "事件号", "read": "状态位",
       "want_freq": "更新频率", "want_pulses": "更新脉冲数",
       "want_width": "更新脉宽"}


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
    data, err = pt.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = pt.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ptotest_"))

    # ---- 1. 解析与归一化 ---------------------------------------------- #
    print("== 1. 解析与归一化 ==")
    check("parse_hex 16#C0", pt.parse_hex("16#C0") == 0xC0)
    check("parse_hex 16#c1 小写", pt.parse_hex("16#c1") == 0xC1)
    check("parse_hex 0xE0", pt.parse_hex("0xE0") == 0xE0)
    check("parse_hex 裸 C5", pt.parse_hex("C5") == 0xC5)
    check("parse_hex 十进制 192", pt.parse_hex("192") == 192)
    check("parse_hex 空", pt.parse_hex("") is None)
    check("parse_hex 乱码", pt.parse_hex("16#ZZ") is None)
    check("parse_hex 超 255", pt.parse_hex("1FF") is None)

    check("parse_cpu ST40", pt.parse_cpu("ST40") == "ST40")
    check("parse_cpu st 20（带空格）", pt.parse_cpu("st 20") == "ST20")
    check("parse_cpu SR30", pt.parse_cpu("SR30") == "SR30")
    check("parse_cpu CR40", pt.parse_cpu("CR40") == "CR40")
    check("parse_cpu 认不出", pt.parse_cpu("FX3U") is None)
    # 官方型号里只有经济型 CR20s / CR30s 带这个 s；别的带 s 写法不是型号
    check("parse_cpu CR20s", pt.parse_cpu("CR20s") == "CR20s")
    check("parse_cpu cr30S 大小写混写", pt.parse_cpu("cr30S") == "CR30s")
    check("parse_cpu CR40s 是型号（与 CR40 不同机）", pt.parse_cpu("CR40s") == "CR40s")
    check("parse_cpu ST40s 不是型号", pt.parse_cpu("ST40s") is None)

    check("parse_fw V2.5", pt.parse_fw("V2.5") == (2, 5))
    check("parse_fw 2.8（无 V）", pt.parse_fw("2.8") == (2, 8))
    check("parse_fw 认不出", pt.parse_fw("最新") is None)

    check("parse_mode PTO单段", pt.parse_mode("PTO单段") == pt.MODE_SINGLE)
    check("parse_mode 单段", pt.parse_mode("单段") == pt.MODE_SINGLE)
    check("parse_mode 多段", pt.parse_mode("多段") == pt.MODE_MULTI)
    check("parse_mode 包络", pt.parse_mode("包络") == pt.MODE_MULTI)
    check("parse_mode pwm 小写", pt.parse_mode("pwm") == pt.MODE_PWM)
    check("parse_mode 脉宽调制", pt.parse_mode("脉宽调制") == pt.MODE_PWM)
    check("parse_mode 认不出", pt.parse_mode("脉冲") is None)

    check("parse_yes 是", pt.parse_yes("是") is True)
    check("parse_yes 否", pt.parse_yes("否") is False)
    check("parse_yes 空", pt.parse_yes("") is None)

    check("parse_tb us", pt.parse_tb("us") == "us")
    check("parse_tb μs", pt.parse_tb("μs") == "us")
    check("parse_tb 毫秒", pt.parse_tb("毫秒") == "ms")
    check("parse_tb 认不出", pt.parse_tb("秒") is None)

    check("parse_sm SMB66.7", pt.parse_sm("SMB66.7") == ("SMB66", 7))
    check("parse_sm SM66.7 归一成 SMB66", pt.parse_sm("SM66.7") == ("SMB66", 7))
    check("parse_sm smb566.6 小写", pt.parse_sm("smb566.6") == ("SMB566", 6))
    check("parse_sm 位号超 7", pt.parse_sm("SM66.8") is None)
    check("parse_sm 没位号", pt.parse_sm("SMW68") is None)

    check("parse_int 20000", pt.parse_int("20000") == 20000)
    check("parse_int 带千分位", pt.parse_int("2,147,483,647") == 2147483647)
    check("parse_int 空", pt.parse_int("") is None)

    # ---- 2. 官方表 ---------------------------------------------------- #
    print("\n== 2. 官方表 ==")
    check("通道 0 是 Q0.0", pt.PTO_POINTS[0] == "Q0.0")
    check("通道 1 是 Q0.1", pt.PTO_POINTS[1] == "Q0.1")
    check("通道 2 是 Q0.3（不是 Q0.2）", pt.PTO_POINTS[2] == "Q0.3")
    check("通道 3 才是 Q0.2", pt.PTO_POINTS[3] == "Q0.2")
    check("控制字节 SMB67/77/567",
          (pt.CTRL_SM[0], pt.CTRL_SM[1], pt.CTRL_SM[2]) == ("SMB67", "SMB77", "SMB567"))
    check("频率 SMW68/78/568",
          (pt.FREQ_SM[0], pt.FREQ_SM[1], pt.FREQ_SM[2]) == ("SMW68", "SMW78", "SMW568"))
    check("脉冲数 SMD72/82/572",
          (pt.PULSE_SM[0], pt.PULSE_SM[1], pt.PULSE_SM[2])
          == ("SMD72", "SMD82", "SMD572"))
    check("包络起址 SMW168/178/578",
          (pt.ENV_SM[0], pt.ENV_SM[1], pt.ENV_SM[2])
          == ("SMW168", "SMW178", "SMW578"))
    check("状态字节 SMB66/76/566",
          (pt.STATUS_SM[0], pt.STATUS_SM[1], pt.STATUS_SM[2])
          == ("SMB66", "SMB76", "SMB566"))
    check("包络当前段 SMB166/176/576",
          (pt.SEGNO_SM[0], pt.SEGNO_SM[1], pt.SEGNO_SM[2])
          == ("SMB166", "SMB176", "SMB576"))
    check("事件号 19/20/34",
          (pt.EVENTS[0], pt.EVENTS[1], pt.EVENTS[2]) == (19, 20, 34))
    check("事件号里没有 21", 21 not in pt.EVENTS.values())
    check("单段上限 65535", pt.MAX_HZ_SINGLE == 65535)
    check("多段上限 100000", pt.MAX_HZ_MULTI == 100000)
    check("多段上限比单段高", pt.MAX_HZ_MULTI > pt.MAX_HZ_SINGLE)
    check("脉冲数上限 2147483647", pt.MAX_PULSE == 2147483647)
    check("每段 12 字节", pt.SEG_BYTES == 12)
    check("最多 255 段", pt.MAX_SEGMENTS == 255)
    check("Ts 下限 500 μs", pt.TS_MIN_US == 500)
    check("PWM 脉宽最低 4 μs", pt.PWM_WIDTH_MIN_US == 4)
    check("PWM 周期 us 档 10~65535", pt.PWM_CYCLE_US == (10, 65535))
    check("PWM 周期 ms 档 2~65535", pt.PWM_CYCLE_MS == (2, 65535))
    check("ST20 两路", pt.CPU_CHANNELS["ST20"] == 2)
    check("ST40 三路", pt.CPU_CHANNELS["ST40"] == 3)
    check("ST60 默认三路", pt.CPU_CHANNELS["ST60"] == 3)
    check("ST60 + V2.8 四路", pt.CPU_CHANNELS_V28["ST60"] == 4)
    check("V2.8 门槛", pt.FW_V28 == (2, 8))

    check("控制字节 16#C0 位序 11000000", pt.bits_of(0xC0) == "11000000")
    check("控制字节 16#C1 位序 11000001", pt.bits_of(0xC1) == "11000001")
    check("控制字节 16#C5 位序 11000101", pt.bits_of(0xC5) == "11000101")
    check("控制字节 16#E0 位序 11100000", pt.bits_of(0xE0) == "11100000")
    check("16#C0 是单段 PTO（bit6=1, bit5=0）",
          (0xC0 >> 6) & 1 == 1 and (0xC0 >> 5) & 1 == 0)
    check("16#E0 是多段（bit5=1）", (0xE0 >> 5) & 1 == 1)
    check("16#C1 置了更新频率（bit0=1）", (0xC1 >> 0) & 1 == 1)
    check("16#C4 置了更新脉冲数（bit2=1）", (0xC4 >> 2) & 1 == 1)
    check("16#C5 同时置了 bit0 与 bit2",
          (0xC5 >> 0) & 1 == 1 and (0xC5 >> 2) & 1 == 1)
    check("CTRL_BYTES 有五个常用值", len(pt.CTRL_BYTES) == 5)
    check("16#82 是 PWM（bit6=0）", (0x82 >> 6) & 1 == 0)
    check("16#82 置了更新脉宽（bit1=1）", (0x82 >> 1) & 1 == 1)
    check("16#82 的 bit3=0 即 1 μs 时基", pt.tb_from_ctrl(0x82) == "us")
    check("16#88 的 bit3=1 即 1 ms 时基", pt.tb_from_ctrl(0x88) == "ms")

    check("pw_hz 1000 μs → 1 kHz", abs(pt.pw_hz(1000, "us") - 1000.0) < 1e-9)
    check("pw_hz 1000 ms → 1 Hz", abs(pt.pw_hz(1000, "ms") - 1.0) < 1e-9)
    check("cpu_cap ST20 = 2", pt.cpu_cap("ST20", None) == 2)
    check("cpu_cap ST60 V2.5 = 3", pt.cpu_cap("ST60", (2, 5)) == 3)
    check("cpu_cap ST60 V2.8 = 4", pt.cpu_cap("ST60", (2, 8)) == 4)
    check("cpu_cap SR40 = 0", pt.cpu_cap("SR40", None) == 0)

    # ---- 3. P0 认不出 ------------------------------------------------- #
    print("\n== 3. P0 认不出 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="脉冲")))
    check("P0 模式认不出", "P0" in codes(f))
    check("P0 提示里带模式原文", "脉冲" in msgs(f, "P0"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#ZZ")))
    check("P0 控制字节认不出", "P0" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", read="是")))
    check("P0 状态位认不出", "P0" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=9, mode="PTO单段")))
    check("P0 通道号不存在", "P0" in codes(f))
    check("P0 通道号越界文案", "通道号 9" in msgs(f, "P0"))

    # ---- 4. P1 输出点 ------------------------------------------------- #
    print("\n== 4. P1 输出点 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", point="Q0.3")))
    check("P1 通道 0 写 Q0.3", "P1" in codes(f))
    check("P1 指出应为 Q0.0", "Q0.0" in msgs(f, "P1"))

    f, _ = pt.check(load(tmp, line(ch=2, mode="PTO单段", point="Q0.2")))
    check("P1 通道 2 写 Q0.2 触发", "P1" in codes(f))
    check("P1 Q0.2 专项文案提到 Q0.3", "Q0.3" in msgs(f, "P1"))
    check("P1 Q0.2 文案提到第 4 路", "第 4 路" in msgs(f, "P1"))

    f, _ = pt.check(load(tmp, line(ch=1, mode="PTO单段", point="Q0.1")))
    check("P1 通道 1 写 Q0.1 不报", "P1" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段")))
    check("P1 不填输出点不判", "P1" not in codes(f))

    # ---- 5. P2 通道数 / P3 继电器 ------------------------------------- #
    print("\n== 5. P2 通道数 / P3 继电器 ==")
    f, _ = pt.check(load(tmp, line(ch=2, mode="PTO单段", cpu="ST20")))
    check("P2 ST20 上写通道 2", "P2" in codes(f))
    check("P2 文案给出 2 路", "只有 2 路" in msgs(f, "P2"))

    f, _ = pt.check(load(tmp, line(ch=2, mode="PTO单段", cpu="ST40")))
    check("P2 ST40 上写通道 2 不报", "P2" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=3, mode="PTO单段", cpu="ST60", fw="V2.5")))
    check("P2 ST60 V2.5 写第 4 路", "P2" in codes(f))
    check("P2 提示要 V2.8", "V2.8" in msgs(f, "P2"))

    f, _ = pt.check(load(tmp, line(ch=3, mode="PTO单段", cpu="ST60", fw="V2.8",
                                   point="Q0.2")))
    check("P2 ST60 V2.8 写第 4 路不报", "P2" not in codes(f))

    f, blind = pt.check(load(tmp, line(ch=3, mode="PTO单段", cpu="ST60", fw="V2.8",
                                        point="Q0.2")))
    check("第 4 路报 SM 地址盲区", any("第 4 路" in b for b in blind))
    check("盲区里明说不猜", any("不猜" in b for b in blind))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="SR40")))
    check("P3 SR40 报继电器不支持", "P3" in codes(f))
    check("P3 文案要晶体管", "晶体管" in msgs(f, "P3"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="CR40")))
    check("P3 CR40 也报", "P3" in codes(f))

    f, blind = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="SR40")))
    check("P3 同时记 SR 与官方表的冲突", any("冲突" in b for b in blind))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="ST40")))
    check("P3 ST40 不报", "P3" not in codes(f))

    # 继电器判据按型号前缀，不按白名单。以前是一张
    # `CPU_RELAY = {"SR20","SR30","SR40","SR60","CR40","CR60"}` 的集合，
    # **SR24 不在里面**——G2 唯一的继电器机型，配 PTO 通道退 0 不报。
    check("判据是型号前缀：SR24 算继电器", pt.is_relay_cpu("SR24") is True)
    check("判据是型号前缀：经济型 CR20s 算继电器", pt.is_relay_cpu("CR20") is True)
    check("判据是型号前缀：ST32 不算继电器", pt.is_relay_cpu("ST32") is False)
    check("判据是型号前缀：空型号不算继电器", pt.is_relay_cpu("") is False)

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="SR24")))
    check("P3 SR24 也报（以前漏了，退 0）", "P3" in codes(f), str(codes(f)))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="ST32")))
    check("P3 ST32 不报（G2 晶体管机型）", "P3" not in codes(f), str(codes(f)))

    # 经济型带 s 的写法要能认出型号——认不出会落 P0「认不出 CPU 型号」，
    # 而它其实是合法的继电器机型。
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="CR20s")))
    check("CR20s 认得出型号（不再 P0 认不出）", "P0" not in codes(f), str(codes(f)))
    check("CR20s 报 P3 继电器", "P3" in codes(f), str(codes(f)))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", cpu="CR30s")))
    check("CR30s 认得出型号且报 P3",
          "P0" not in codes(f) and "P3" in codes(f), str(codes(f)))

    # ---- 6. P4 / P6 / P7 控制字节位 ----------------------------------- #
    print("\n== 6. P4 / P6 / P7 控制字节位 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#C0")))
    check("P4 PWM 却用 bit6=1", "P4" in codes(f))
    check("P4 文案写 0=PWM", "0 = PWM" in msgs(f, "P4"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#82")))
    check("P4 PTO 却用 bit6=0", "P4" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#C0")))
    check("P6 多段却 bit5=0", "P6" in codes(f))
    check("P6 推荐 16#E0", "16#E0" in msgs(f, "P6"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0")))
    check("P6 多段配 16#E0 不报", "P6" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#E0")))
    check("P6 单段却 bit5=1", "P6" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#40")))
    check("P7 bit7=0 报未使能", "P7" in codes(f))
    check("P7 是 WARN 不是 ERROR",
          all(x["severity"] == "WARN" for x in f if x["code"] == "P7"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C0")))
    check("P7 bit7=1 不报", "P7" not in codes(f))

    # ---- 7. P5 更新位 ------------------------------------------------- #
    print("\n== 7. P5 更新位 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C0",
                                   want_freq="是")))
    check("P5 16#C0 要改频率", "P5" in codes(f))
    check("P5 指出 SMW68", "SMW68" in msgs(f, "P5"))
    check("P5 指出 bit0", "bit0" in msgs(f, "P5"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C1",
                                   want_freq="是")))
    check("P5 16#C1 要改频率不报", "P5" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=1, mode="PTO单段", ctrl="16#C0",
                                   want_freq="是")))
    check("P5 通道 1 指出 SMW78", "SMW78" in msgs(f, "P5"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C0",
                                   want_pulses="是")))
    check("P5 要改脉冲数 bit2=0", "P5" in codes(f))
    check("P5 指出 SMD72", "SMD72" in msgs(f, "P5"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C4",
                                   want_pulses="是")))
    check("P5 16#C4 要改脉冲数不报", "P5" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#80",
                                   cycle=1000, width=200, want_width="是")))
    check("P5 PWM 要改脉宽 bit1=0", "P5" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82",
                                   cycle=1000, width=200, want_width="是")))
    check("P5 PWM 16#82 要改脉宽不报", "P5" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", ctrl="16#C0")))
    check("P5 没声明要更新就不判", "P5" not in codes(f))

    # ---- 8. P8 频率上限 ----------------------------------------------- #
    print("\n== 8. P8 频率上限 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", hz=70000)))
    check("P8 单段 70 kHz 超限", "P8" in codes(f))
    check("P8 文案给 65,535", "65,535" in msgs(f, "P8"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", hz=65535)))
    check("P8 单段正好 65535 不报", "P8" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", hz=80000, ctrl="16#E0")))
    check("P8 多段 80 kHz 合法（比单段高）", "P8" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", hz=120000, ctrl="16#E0")))
    check("P8 多段 120 kHz 超限", "P8" in codes(f))
    check("P8 多段文案提醒别记反", "记反" in msgs(f, "P8"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=5)))
    check("P8 PWM 5 μs → 200 kHz 超限", "P8" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000)))
    check("P8 PWM 1 kHz 不报", "P8" not in codes(f))

    # ---- 9. P9 PWM 周期 ----------------------------------------------- #
    print("\n== 9. P9 PWM 周期 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=5)))
    check("P9 周期 5 μs 低于 10", "P9" in codes(f))
    check("P9 文案给 10~65535", "10~65535" in msgs(f, "P9"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=70000)))
    check("P9 周期 70000 超 65535", "P9" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1)))
    check("P9 周期 1 报错（不是安静地按 2 跑）", "P9" in codes(f))
    check("P9 文案提到「按 2 个时间单位」", "按 2 个时间单位" in msgs(f, "P9"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=10)))
    check("P9 周期 10 μs 边界不报", "P9" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#88", cycle=2,
                                   tb="ms")))
    check("P9 ms 档周期 2 不报", "P9" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#80", cycle=1000,
                                   tb="ms")))
    check("P9 时基写 ms 但 bit3=0", "P9" in codes(f))
    check("P9 时基文案提 1000 倍", "1000 倍" in msgs(f, "P9"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#88", cycle=1000,
                                   tb="ms")))
    check("P9 时基与 bit3 一致不报", "P9" not in codes(f))

    # ---- 10. P10 PWM 脉宽 --------------------------------------------- #
    print("\n== 10. P10 PWM 脉宽 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=0)))
    check("P10 脉宽 0 报提示", "P10" in codes(f))
    check("P10 脉宽 0 是 INFO",
          all(x["severity"] == "INFO" for x in f if x["code"] == "P10"))
    check("P10 脉宽 0 文案说禁止输出", "禁止输出" in msgs(f, "P10"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=3)))
    check("P10 脉宽 3 μs 低于 4", "P10" in codes(f))
    check("P10 脉宽 3 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "P10"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=4)))
    check("P10 脉宽 4 μs 边界不报", "P10" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=70000)))
    check("P10 脉宽 70000 超 65535", "P10" in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=1200)))
    check("P10 脉宽大于周期", "P10" in codes(f))
    check("P10 文案说 100%", "100%" in msgs(f, "P10"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PWM", ctrl="16#82", cycle=1000,
                                   width=200)))
    check("P10 脉宽 200 正常不报", "P10" not in codes(f))

    # ---- 11. P11 脉冲数 ----------------------------------------------- #
    print("\n== 11. P11 脉冲数 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", pulses=0)))
    check("P11 脉冲数 0", "P11" in codes(f))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", pulses=-5)))
    check("P11 脉冲数负数", "P11" in codes(f))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", pulses=3000000000)))
    check("P11 脉冲数超 2^31-1", "P11" in codes(f))
    check("P11 文案给 2,147,483,647", "2,147,483,647" in msgs(f, "P11"))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", pulses=1)))
    check("P11 脉冲数 1 边界不报", "P11" not in codes(f))

    # ---- 12. P12 单段排队 --------------------------------------------- #
    print("\n== 12. P12 单段排队 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", queue=2)))
    check("P12 单段排队 2 个", "P12" in codes(f))
    check("P12 文案提 SM66.6", "SM66.6" in msgs(f, "P12"))
    check("P12 文案提只能手动复位", "手动复位" in msgs(f, "P12"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", queue=1)))
    check("P12 排队 1 个不报", "P12" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0", queue=3)))
    check("P12 多段排队 3 个不报（多段本来就是排队）", "P12" not in codes(f))

    # ---- 13. P13 多段参数 --------------------------------------------- #
    print("\n== 13. P13 多段参数 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0", segs=300)))
    check("P13 段数 300 超 255", "P13" in codes(f))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0", segs=0)))
    check("P13 段数 0", "P13" in codes(f))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0", segs=255)))
    check("P13 段数 255 边界不报", "P13" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0",
                                   seg_bytes=10)))
    check("P13 每段 10 字节", "P13" in codes(f))
    check("P13 文案说 12 字节", "12 字节" in msgs(f, "P13"))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0",
                                   seg_bytes=12)))
    check("P13 每段 12 字节不报", "P13" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0",
                                   seg_ts_us=300)))
    check("P13 Ts 300 μs 报下溢", "P13" in codes(f))
    check("P13 Ts 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "P13"
              and "耗时" in x["msg"]))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO多段", ctrl="16#E0",
                                   seg_ts_us=500)))
    check("P13 Ts 500 μs 边界不报", "P13" not in codes(f))

    # ---- 14. P14 事件号 ----------------------------------------------- #
    print("\n== 14. P14 事件号 ==")
    f, _ = pt.check(load(tmp, line(ch=2, mode="PTO单段", event=21)))
    check("P14 通道 2 写 21", "P14" in codes(f))
    check("P14 文案说 21 不存在", "21 不是 PLS 的事件号" in msgs(f, "P14"))
    check("P14 文案给出 34", "34" in msgs(f, "P14"))

    f, _ = pt.check(load(tmp, line(ch=2, mode="PTO单段", event=34)))
    check("P14 通道 2 写 34 不报", "P14" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", event=20)))
    check("P14 通道 0 写 20", "P14" in codes(f))
    f, _ = pt.check(load(tmp, line(ch=1, mode="PTO单段", event=20)))
    check("P14 通道 1 写 20 不报", "P14" not in codes(f))
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", event=19)))
    check("P14 通道 0 写 19 不报", "P14" not in codes(f))

    # ---- 15. P15 状态位 ----------------------------------------------- #
    print("\n== 15. P15 状态位 ==")
    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", read="SMB76.7")))
    check("P15 通道 0 读 SMB76", "P15" in codes(f))
    check("P15 文案给 SMB66", "SMB66" in msgs(f, "P15"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", read="SMB66.0")))
    check("P15 读 bit0 报未定义位", "P15" in codes(f))
    check("P15 文案列 4~7", "bit4~bit7" in msgs(f, "P15"))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", read="SM66.6")))
    check("P15 SM66.6 归一后合法不报", "P15" not in codes(f))

    f, _ = pt.check(load(tmp, line(ch=0, mode="PTO单段", read="SMB66.7")))
    check("P15 bit7 只给提示不给错误", "P15" in codes(f))
    check("P15 bit7 是 INFO",
          all(x["severity"] == "INFO" for x in f if x["code"] == "P15"))
    check("P15 bit7 文案说「空闲」", "空闲" in msgs(f, "P15"))

    rows = load(tmp,
                line(ch=0, mode="PTO单段", read="SMB66.7"),
                line(ch=1, mode="PTO单段", read="SMB76.7"),
                line(ch=2, mode="PTO单段", read="SMB566.7"))
    f, _ = pt.check(rows)
    n15 = sum(1 for x in f if x["code"] == "P15")
    check("P15 的 bit7 提示全表只报一次（不刷屏）", n15 == 1, f"报了 {n15} 次")

    # ---- 16. 覆盖率与聚合 --------------------------------------------- #
    print("\n== 16. 覆盖率与聚合 ==")
    all_codes = set(pt.CHECK_CODES)
    check("CHECK_CODES 是 P0~P15 共 16 条",
          all_codes == {f"P{i}" for i in range(16)}, str(sorted(all_codes)))
    check("每个 P 代码都被触发过（覆盖率）",
          SEEN == all_codes, f"没触发的：{sorted(all_codes - SEEN)}")

    rows = load(tmp,
                line(ch=0, mode="PTO单段", hz=70000),
                line(ch=1, mode="PTO单段", hz=80000),
                line(ch=2, mode="PTO单段", hz=90000))
    f, _ = pt.check(rows)
    check("三个通道都超频 → 3 条 P8（逐行报，不聚合）",
          sum(1 for x in f if x["code"] == "P8") == 3)

    # ---- 17. 退出码 --------------------------------------------------- #
    print("\n== 17. 退出码 ==")
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + line(ch=0, mode="PTO单段", point="Q0.0",
                                      cpu="ST40", fw="V2.5", ctrl="16#C1",
                                      hz=20000, pulses=10000, event=19,
                                      read="SM66.6", want_freq="是") + "\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("干净表退 0（边界说明不算盲区）", rc == 0, f"rc={rc}")
    check("干净表文案说没有 ERROR/WARN", "没有 ERROR / WARN" in out)

    p2 = tmp / "blind.csv"
    p2.write_text("通道,模式\n0,PTO单段\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    check("只有盲区退 2", rc == 2, f"rc={rc}")
    check("缺列时提示固件未判", "固件" in out)

    p3 = tmp / "bad.csv"
    p3.write_text("名字,模式\n0,PTO单段\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p3)])
    check("缺必需列退 3", rc == 3, f"rc={rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    p4 = tmp / "err.csv"
    p4.write_text(HEADER + "\n" + line(ch=0, mode="PTO单段", point="Q0.3") + "\n",
                  encoding="utf-8-sig")
    rc, _ = run(["check", str(p4)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    check("demo 表头 21 列", out.splitlines()[0].count(",") == 20)
    check("demo 每行都是 21 列",
          all(len(r.split(",")) == 21 for r in out.strip().splitlines()),
          str([len(r.split(",")) for r in out.strip().splitlines()]))

    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 Q0.3", "Q0.3" in out)
    check("map 写 65,535", "65,535" in out)
    check("map 写 100,000", "100,000" in out)
    check("map 写 34", "34" in out)
    check("map 写 12 字节", "12 字节" in out)
    check("map 写 255 段", "255 段" in out)
    check("map 写 4 μs", "4 μs" in out)
    check("map 说 21 不是事件号", "21 不是 PLS 的事件号" in out)
    check("map 没有列粘连 SMD572/SMW570SMW578",
          "SMW570SMW578" not in out)

    # ---- 18. calc ----------------------------------------------------- #
    print("\n== 18. calc ==")
    rc, out = run(["calc", "--hz", "20000"])
    check("calc --hz 退 0", rc == 0)
    check("calc 20000 Hz → 50 μs", "50 μs" in out)
    check("calc 20000 Hz 单段 OK", "PTO 单段：OK" in out)

    rc, out = run(["calc", "--hz", "80000"])
    check("calc 80000 Hz 单段超限", "**超上限**" in out)
    check("calc 80000 Hz 多段 OK", out.count("OK") == 1)

    rc, out = run(["calc", "--cycle", "1000", "--tb", "us", "--width", "200"])
    check("calc 1000 μs → 1 kHz", "1 kHz" in out)
    check("calc 占空比 20%", "20.00%" in out)
    check("calc 高电平 200 μs", "高电平 200 μs" in out)
    check("calc 低电平 800 μs", "低电平 800 μs" in out)

    rc, out = run(["calc", "--cycle", "1000", "--width", "1200"])
    check("calc 脉宽超周期提示 100%", "100%" in out)
    check("calc 脉宽超周期按周期算占空比", "100.00%" in out)

    rc, out = run(["calc", "--cycle", "1"])
    check("calc 周期 1 提示按 2 处理", "按 2 处理" in out)

    rc, out = run(["calc", "--seg-pulses", "10000", "--fstart", "500",
                   "--fend", "2000"])
    check("calc 多段 Ts = 8 s", "8 s" in out)
    check("calc 多段平均频率 1.25 kHz", "1.25 kHz" in out)
    check("calc 多段加速度 187.5 Hz/s", "187.5" in out)
    check("calc 多段说 Ts 安全", "安全" in out)

    # Ts = PC / (Fmin + |ΔF|/2)：1 个脉冲、10→20 kHz → 1/15000 s = 66.7 μs，太短
    rc, out = run(["calc", "--seg-pulses", "1", "--fstart", "10000",
                   "--fend", "20000"])
    check("calc Ts 太短报下溢", "管道下溢" in out)

    rc, out = run(["calc"])
    check("calc 无参数给用法", "--seg-pulses" in out)

    # ---- 19. 文档与源码一致 ------------------------------------------- #
    print("\n== 19. 文档与源码一致 ==")
    doc_codes = set(re.findall(r"\| (P\d+) \|", DOC))
    check("文档里的 P 代码与 CHECK_CODES 完全一致",
          doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("文档写明 Q0.3 不是 Q0.2", "Q0.3，不是 Q0.2" in DOC)
    check("文档写明多段比单段高", "多段的上限比单段高" in DOC)
    check("文档写明 19/20/34", "**34**" in DOC)
    check("文档写明 21 不存在", "21 不是 PLS 的事件号" in DOC)
    check("文档写明 SM66.7 是空闲", "**空闲**" in DOC)
    check("文档写明第 4 路是盲区", "第 4 路（Q0.2）的盲区" in DOC)
    check("文档写明脉宽寄存器是 inferred", "inferred" in DOC)
    check("文档写明 SR 冲突", "冲突" in DOC)
    check("文档写明 Ts 公式", "Ts = PC / (Fmin + |ΔF| / 2)" in DOC)
    check("文档写明 500 μs 下溢", "500 μs 会管道下溢" in DOC)
    check("文档有来源分级表", "| 结论 | 来源 | 分级 |" in DOC)
    check("源码 docstring 列了 P0~P15",
          all(f"P{i}" in SRC for i in range(16)))
    check("源码 docstring 写明退出码约定", "退出码：0 查了且干净" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
