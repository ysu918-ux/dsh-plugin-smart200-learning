#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hw_diag_check.py — 模块 ID 与报警字解码的回归。

钉八类事：

1. **`0008H` 不是「08 号通道」**：d=0、s=0、c=0、a=08H —— 第 0 个输入通道超出下限。
   字段位置错了，整条排错方向就错了。
2. **报警码有 12 个有含义值，其余是官方「保留」**。包内 `official-advanced.md` 早先
   只记了 8 个，漏了 20H/21H/25H/2BH 与整段保留区间——本测试逐码钉住。
3. **保留 ≠ 没定义**：02~05 / 09~0F / 12~1F / 22 / 24 / 26~2A / 2C~FF 只能说
   「官方保留」，不能猜成断路。
4. **ID 字节的 ii/qq 有两种读法**：模拟量模块上是 AI/AO 路数，数字量模块上是 DI/DO
   点数，靠 `a` 位区分。`16#19` 在模拟量口径下是 4AI+2AO（AM06）。
5. **错误字节的 c/d/b/m 是四个不同的问题**，`SMB9 ≠ 0` 不等于模块坏了。
6. **槽位算术只在 0~5 号槽成立**：ID=`SMB(8+2n)`、错误=`SMB(9+2n)`、报警=`SMW(104+2n)`；
   6/7 号槽只有 `SMB132/134`，照 8+2n 外推会算出**不存在的 SMB20**。
7. **九条码逐条可达**（D0~D8），且 D2/D3 是同一件事的两面、D4/D5 靠 ID 与报警字互证。
8. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十六次钉这条）。

跑法：python tests/test_hw_diag_check.py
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

import hw_diag_check as hw  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "hw-diag.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "hw_diag_check.py").read_text(encoding="utf-8")

HEADER = "槽位,ID字节,错误字节,报警字,型号,说明"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = hw.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def of(findings: list[dict], code: str) -> list[dict]:
    return [f for f in findings if f["code"] == code]


def text_of(findings: list[dict], code: str) -> str:
    return "\n".join(f["msg"] + " " + f.get("action", "") for f in of(findings, code))


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = hw.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="hwdiag_"))

    # ---------------------------------------------------------------- 一、数值解析
    ok("16#19 → 25", hw.parse_val("16#19", 8) == (25, None))
    ok("0x19 → 25", hw.parse_val("0x19", 8) == (25, None))
    ok("2#0001_1001 → 25", hw.parse_val("2#0001_1001", 8) == (25, None))
    ok("19H → 25", hw.parse_val("19H", 8) == (25, None))
    ok("25（裸十进制）→ 25", hw.parse_val("25", 8) == (25, None))
    ok("16#0008 → 8", hw.parse_val("16#0008", 16) == (8, None))
    ok("2#0100_0000 → 64", hw.parse_val("2#0100_0000", 8) == (64, None))
    v, e = hw.parse_val("16#1FF", 8)
    ok("16#1FF 超 8 位要报错", v is None and e and "超出 8 位" in e)
    v, e = hw.parse_val("16#1FFFF", 16)
    ok("16#1FFFF 超 16 位要报错", v is None and e and "超出 16 位" in e)
    v, e = hw.parse_val("乱写", 8)
    ok("认不出要报错", v is None and e and "认不出" in e)
    ok("空值返回 (None, None)（不是错误）", hw.parse_val("", 8) == (None, None))
    ok("带空格也能解析", hw.parse_val(" 16#19 ", 8) == (25, None))

    # ---------------------------------------------------------------- 二、报警字
    f = hw.decode_alarm(0x0008)
    ok("**0008H：d=0 输入**", f["d"] == 0)
    ok("**0008H：s=0 单通道**", f["s"] == 0)
    ok("**0008H：c=0 第 0 个通道**", f["c"] == 0)
    ok("**0008H：a=08H 超出下限**", f["a"] == 0x08)
    ok("0008H 的人话是「第 0 个输入通道：超出下限」",
       hw.alarm_text(0x0008) == "第 0 个输入通道：超出下限（a = 08H）",
       hw.alarm_text(0x0008))

    f = hw.decode_alarm(0x4007)
    ok("4007H：s=1 整个范围", f["s"] == 1)
    ok("4007H：c=0（s=1 时按 0）", f["c"] == 0)
    ok("4007H：a=07H 超出上限", f["a"] == 0x07)
    ok("4007H 的人话是「整个通道范围：超出上限」",
       hw.alarm_text(0x4007) == "整个通道范围：超出上限（a = 07H）",
       hw.alarm_text(0x4007))

    f = hw.decode_alarm(0x8006)
    ok("8006H：d=1 输出通道", f["d"] == 1)
    ok("8006H：a=06H 断路", f["a"] == 0x06)
    ok("8006H 的人话里带「输出通道」", "输出通道" in hw.alarm_text(0x8006))

    f = hw.decode_alarm(0x0323)
    ok("**通道号在 bit13~8**：0323H → c=3", f["c"] == 3, f["c"])
    ok("0323H：a=23H 组态错误", f["a"] == 0x23)
    ok("**2303H 是反例**：c=0x23=35、a=03H 保留码",
       hw.decode_alarm(0x2303)["c"] == 35
       and hw.is_reserved(hw.decode_alarm(0x2303)["a"]))

    f = hw.decode_alarm(0x3F01)
    ok("通道号是 6 位，最大 63", f["c"] == 0x3F, f["c"])

    ok("0000H 是「无报警」", hw.alarm_text(0x0000) == "无报警（a = 00H）")
    ok("保留码的人话写「官方保留码，不可解释」",
       "官方保留码" in hw.alarm_text(0x0005))

    # ---------------------------------------------------------------- 三、报警码表
    ok("**报警码共 12 个有含义值**", len(hw.ALARM_CODES) == 12,
       len(hw.ALARM_CODES))
    for code, name in ((0x00, "无报警"), (0x01, "短路"), (0x06, "断路"),
                       (0x07, "超出上限"), (0x08, "超出下限"),
                       (0x10, "参数化错误"), (0x11, "传感器或负载电压缺失"),
                       (0x20, "内部错误（MID 问题）"), (0x21, "内部错误（IID 问题）"),
                       (0x23, "组态错误"), (0x25, "固件损坏或缺失"),
                       (0x2B, "电池电压低")):
        ok(f"报警码 {code:02X}H = {name}", hw.ALARM_CODES.get(code) == name)
    ok("**包内早先漏掉的 20H 已补上**", 0x20 in hw.ALARM_CODES)
    ok("**包内早先漏掉的 21H 已补上**", 0x21 in hw.ALARM_CODES)
    ok("**包内早先漏掉的 25H 已补上**", 0x25 in hw.ALARM_CODES)
    ok("**包内早先漏掉的 2BH 已补上**", 0x2B in hw.ALARM_CODES)
    ok("02H 是保留", hw.is_reserved(0x02))
    ok("05H 是保留", hw.is_reserved(0x05))
    ok("06H 不是保留", not hw.is_reserved(0x06))
    ok("09H 是保留", hw.is_reserved(0x09))
    ok("0FH 是保留", hw.is_reserved(0x0F))
    ok("10H 不是保留", not hw.is_reserved(0x10))
    ok("12H 是保留", hw.is_reserved(0x12))
    ok("1FH 是保留", hw.is_reserved(0x1F))
    ok("20H 不是保留", not hw.is_reserved(0x20))
    ok("22H 是保留", hw.is_reserved(0x22))
    ok("24H 是保留", hw.is_reserved(0x24))
    ok("26H 是保留", hw.is_reserved(0x26))
    ok("2BH 不是保留", not hw.is_reserved(0x2B))
    ok("2CH 是保留", hw.is_reserved(0x2C))
    ok("FFH 是保留", hw.is_reserved(0xFF))
    ok("有含义的 12 个码都不在保留区间",
       not any(hw.is_reserved(c) for c in hw.ALARM_CODES))

    # ---------------------------------------------------------------- 四、ID 字节
    f = hw.decode_id(0x19)
    ok("**16#19：m=0 模块存在**", f["exists"])
    ok("**16#19：a=1 模拟量模块**", f["analog"])
    ok("**16#19：ii=10 → 4 路 AI**", f["in_n"] == 4, f["in_n"])
    ok("**16#19：qq=01 → 2 路 AO**", f["out_n"] == 2, f["out_n"])
    ok("16#19 的人话是「模拟量 4AI+2AO」", hw.id_brief(0x19) == "模拟量 4AI+2AO",
       hw.id_brief(0x19))
    ok("16#19 完整描述提到 4 路 AI",
       "4 路 AI" in hw.id_text(0x19), hw.id_text(0x19))

    f = hw.decode_id(0x00)
    ok("16#00：m=0 存在但无任何通道", f["exists"] and f["in_n"] == 0
       and f["out_n"] == 0)
    ok("16#00 是数字量（a=0）", not f["analog"])

    f = hw.decode_id(0x80)
    ok("**16#80：m=1 模块不存在**", not f["exists"])
    ok("16#80 的人话是「不存在（m=1）」", hw.id_brief(0x80) == "不存在（m=1）")

    f = hw.decode_id(0x0D)
    ok("**数字量模块上 ii=11 是 32DI 不是 8AI**",
       f["in_n"] == 32 and not f["analog"], f["in_n"])
    ok("同一个 ii=11 在模拟量口径下是 8", f["in_n_analog"] == 8)
    f = hw.decode_id(0x1D)
    ok("**模拟量模块上 ii=11 是 8AI**", f["in_n"] == 8 and f["analog"])
    ok("0x1D 的 qq=01 → 2AO", f["out_n"] == 2)

    ok("ii=00 是「无输入」文本", hw.ID_IN[0b00] == "无输入")
    ok("qq=11 文本含 8AO 或 32DO", "8AO" in hw.ID_OUT[0b11]
       and "32DO" in hw.ID_OUT[0b11])

    # ---------------------------------------------------------------- 五、错误字节
    f = hw.decode_err(0x40)
    ok("**16#40：d=1 诊断报警**", f["diag"])
    ok("16#40 没有组态错", not f["cfg_err"])
    ok("16#40 没有总线错", not f["bus_err"])
    ok("16#40 没有模块缺失", not f["missing"])
    ok("16#40 的人话是「诊断报警」", hw.err_brief(0x40) == "诊断报警")

    ok("16#80 是组态/参数化错误", hw.decode_err(0x80)["cfg_err"])
    ok("16#10 是总线访问错误", hw.decode_err(0x10)["bus_err"])
    ok("16#01 是缺失已组态模块", hw.decode_err(0x01)["missing"])
    ok("16#00 是无错误", hw.err_brief(0x00) == "无错误")
    f = hw.decode_err(0xC1)
    ok("16#C1 同时是组态错 + 诊断报警 + 模块缺失",
       f["cfg_err"] and f["diag"] and f["missing"])
    ok("16#C1 的简述三项都在", hw.err_brief(0xC1) == "组态错+诊断报警+模块缺失",
       hw.err_brief(0xC1))
    ok("16#40 的完整描述带位号", "d = 1" in hw.err_text(0x40), hw.err_text(0x40))
    ok("16#00 的完整描述是「无错误」", hw.err_text(0x00) == "无错误")

    # ---------------------------------------------------------------- 六、槽位算术
    a = hw.slot_addr("0")
    ok("**EM0：SMB8 / SMB9 / SMW104**",
       (a["id"], a["err"], a["alarm"]) == ("SMB8", "SMB9", "SMW104"))
    a = hw.slot_addr("5")
    ok("**EM5：SMB18 / SMB19 / SMW114**",
       (a["id"], a["err"], a["alarm"]) == ("SMB18", "SMB19", "SMW114"))
    a = hw.slot_addr("3")
    ok("EM3：SMB14 / SMB15 / SMW110",
       (a["id"], a["err"], a["alarm"]) == ("SMB14", "SMB15", "SMW110"))
    a = hw.slot_addr("6")
    ok("**EM6：ID 与报警字官方未给，只有 SMB132**",
       a["id"] is None and a["err"] == "SMB132" and a["alarm"] is None)
    a = hw.slot_addr("7")
    ok("**EM7：只有 SMB134**",
       a["id"] is None and a["err"] == "SMB134" and a["alarm"] is None)
    a = hw.slot_addr("sb0")
    ok("SB0：SMB28 / SMB29 / SMW102",
       (a["id"], a["err"], a["alarm"]) == ("SMB28", "SMB29", "SMW102"))
    a = hw.slot_addr("sb1")
    ok("**SB1：ID 是 SMB32、错误是 SMB33、报警字官方未给**",
       (a["id"], a["err"], a["alarm"]) == ("SMB32", "SMB33", None),
       str(a))
    a = hw.slot_addr("cpu")
    ok("CPU：只有 SMW100", a["alarm"] == "SMW100" and a["id"] is None)
    ok("em0 这种写法也认", hw.slot_addr("em0")["id"] == "SMB8")
    ok("EM5 大写也认", hw.slot_addr("EM5")["alarm"] == "SMW114")
    a = hw.slot_addr("9")
    ok("9 号槽不存在，三个地址都是 None",
       a["id"] is None and a["err"] is None and a["alarm"] is None)
    ok("乱写的槽位三个地址都是 None",
       hw.slot_addr("乱写")["alarm"] is None)
    ok("**照 8+2n 外推 6 号槽会得到 SMB20（不存在的地址）**",
       f"SMB{8 + 2 * 6}" == "SMB20" and hw.slot_addr("6")["id"] != "SMB20")

    # ---------------------------------------------------------------- 七、check 逐码
    rows = load(tmp, "0,16#19,16#40,16#0008,AM06,", "1,16#19,16#40,16#4007,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    hard = [x for x in f if x["severity"] in ("ERROR", "WARN")]
    ok("干净表没有 ERROR/WARN", not hard, hard)
    ok("干净表没有盲区（给了 --fw）", not b, b)
    ok("干净表也不报 D8（不同槽位）", "D8" not in codes(f))

    rows = load(tmp, "7,16#1FF,16#00,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D0：ID 字节超 8 位**", "D0" in codes(f))
    ok("D0 说明提到 8 位范围", "超出 8 位" in text_of(f, "D0"))

    rows = load(tmp, "0,乱写,16#40,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("D0：ID 字节认不出", "D0" in codes(f))

    rows = load(tmp, "6,16#19,16#00,,,")
    f, b = hw.check(rows, {"fw": "V3.0"})
    ok("**D1：EM6 没有 ID 字节地址**", "D1" in codes(f))
    ok("D1 说明提到会算出不存在的地址",
       "不存在的地址" in text_of(f, "D1"))
    ok("D1 给出正确的错误字节 SMB132", "SMB132" in text_of(f, "D1"))

    rows = load(tmp, "6,16#00,16#00,16#0008,,")
    f, b = hw.check(rows, {"fw": "V3.0"})
    ok("D1：EM6 也没有报警字地址", "D1" in codes(f))
    ok("D1 报警字那条提到 SMW104~SMW114",
       "SMW104~SMW114" in text_of(f, "D1"))

    rows = load(tmp, "sb1,16#19,16#00,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**SB1 有 ID 字节地址后不再报 D1**", "D1" not in codes(f), str(codes(f)))

    rows = load(tmp, "sb1,,,16#4007,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D1：SB1 仍然没有报警字地址**", "D1" in codes(f), str(codes(f)))

    rows = load(tmp, "2,16#80,16#40,16#0008,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D2：ID 说不存在、错误字节说诊断报警**", "D2" in codes(f))
    ok("D2 是 ERROR", all(x["severity"] == "ERROR" for x in of(f, "D2")))

    rows = load(tmp, "2,16#80,16#80,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("D2 也覆盖「组态错误」那种", "D2" in codes(f))

    rows = load(tmp, "3,16#19,16#01,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D3：错误字节说缺失、ID 却说存在**", "D3" in codes(f))
    ok("D3 提醒以系统块组态为准", "组态了哪些槽" in text_of(f, "D3"))

    rows = load(tmp, "4,16#00,16#00,16#0007,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D4：ID 无输入却报输入通道报警**", "D4" in codes(f))
    ok("D4 说明提到「无输入」", "无输入" in text_of(f, "D4"))

    rows = load(tmp, "4,16#0C,16#00,16#8006,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D4：ID 无输出却报输出通道报警**", "D4" in codes(f))
    ok("D4 输出侧说明提到「无输出」", "无输出" in text_of(f, "D4"))

    rows = load(tmp, "0,16#19,16#40,16#0507,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D5：通道号 5 超出 4 路 AI**", "D5" in codes(f))
    ok("D5 是 WARN", all(x["severity"] == "WARN" for x in of(f, "D5")))
    ok("D5 说明给出通道号从 0 开始数", "从 0 开始数" in text_of(f, "D5"))

    rows = load(tmp, "0,16#19,16#40,16#0307,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("通道 3 在 4 路以内不报 D5", "D5" not in codes(f))

    rows = load(tmp, "1,16#19,16#40,16#8006,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**输出通道号越界不判 D5**（官方没给输出起点）", "D5" not in codes(f))

    rows = load(tmp, "5,16#19,16#40,16#0005,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D6：保留码 05H**", "D6" in codes(f))
    ok("D6 说明列出 12 个有含义的码", "20/21/23/25/2B" in text_of(f, "D6"))
    ok("D6 说明提醒别猜成断路", "不要猜成断路" in text_of(f, "D6"))

    rows = load(tmp, "5,16#19,16#40,16#0008,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("有含义的码不报 D6", "D6" not in codes(f))

    rows = load(tmp, "0,16#19,16#00,16#0000,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D7：报警字 00H 却当故障行**", "D7" in codes(f))
    ok("D7 说明提到 a = 00H 就是无报警", "就是「无报警」" in text_of(f, "D7"))

    rows = load(tmp, "0,16#19,16#40,16#0000,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D7：错误字节说诊断报警、报警字却说 00H**", "D7" in codes(f))
    ok("D7 打架那条列出三种原因", "读晚了" in text_of(f, "D7"))

    rows = load(tmp, "0,16#19,16#40,16#0008,AM06,",
                "0,16#19,16#40,16#0007,AM06,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**D8：同一槽位两行**", "D8" in codes(f))
    ok("D8 指出与第几行重复", "第 2 行" in text_of(f, "D8"))
    ok("D8 提醒一个字只留最后一次", "只留最后一次" in text_of(f, "D8"))

    # ---------------------------------------------------------------- 八、盲区
    rows = load(tmp, "0,,16#40,16#0008,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("全都没给 ID 字节 → 盲区", any("ID 字节" in x for x in b), b)
    ok("没给 ID 时 D4/D5 查不了", "D4" not in codes(f) and "D5" not in codes(f))

    rows = load(tmp, "0,16#19,16#40,,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("全都没给报警字 → 盲区", any("报警字" in x for x in b), b)

    rows = load(tmp, "0,16#19,16#40,16#0008,,")
    f, b = hw.check(rows, {})
    ok("没给固件 → 盲区", any("固件" in x for x in b), b)
    ok("盲区说明分代槽数", "4 槽" in " ".join(b))

    # ---------------------------------------------------------------- 九、退出码
    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n0,16#19,16#40,16#0008,AM06,\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p), "--fw", "V2.8"])
    ok("**干净表退 0（边界说明不算盲区，第十六次钉这条）**", rc == 0, rc)
    ok("干净表打印「没有发现问题」", "没有发现问题" in out)
    ok("干净表仍渲染边界一节", "边界（永远成立，不算盲区）" in out)
    ok("渲染含官方口径一节", "官方口径" in out)

    rc, out = run(["check", str(p)])
    ok("**没给固件退 2（不是通过）**", rc == 2, rc)
    ok("盲区在输出里单列", "没查到（盲区）" in out)

    p2 = tmp / "bad.csv"
    p2.write_text(HEADER + "\n2,16#80,16#40,16#0008,,\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p2), "--fw", "V2.8"])
    ok("有 ERROR 退 1", rc == 1, rc)
    ok("有问题时打印条数", "发现 1 条问题" in out)

    rc, out = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在退 3", rc == 3, rc)
    ok("文件不存在给出原因", "文件不存在" in out)

    p3 = tmp / "empty.csv"
    p3.write_text("", encoding="utf-8")
    rc, _ = run(["check", str(p3)])
    ok("空文件退 3", rc == 3)

    p4 = tmp / "head.csv"
    p4.write_text(HEADER + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(p4)])
    ok("只有表头退 3", rc == 3)

    rc, _ = run([])
    ok("无子命令退 3", rc == 3)

    rc, out = run(["check", str(p2), "--fw", "V2.8", "--json"])
    ok("--json 退 1", rc == 1, rc)
    data = json.loads(out)
    ok("--json 有 findings / blind / boundary",
       {"findings", "blind", "boundary"} <= set(data), set(data))
    ok("--json 的 boundary 就是模块里那份", data["boundary"] == hw.BOUNDARY)
    ok("--json 的 finding 带 basis 与 confidence",
       all({"code", "severity", "subject", "msg", "action", "basis",
            "confidence"} <= set(x) for x in data["findings"]))

    # ---------------------------------------------------------------- 十、子命令
    rc, out = run(["alarm", "0008"])
    ok("alarm 退 0", rc == 0)
    ok("alarm 输出逐位", all(k in out for k in ("d =", "s =", "c =", "a =")))
    ok("alarm 输出人话", "第 0 个输入通道" in out)

    rc, out = run(["alarm", "16#4007"])
    ok("alarm 接受 16# 写法", rc == 0 and "整个通道范围" in out)

    rc, out = run(["alarm", "2#0100_0000_0000_0111"])
    ok("alarm 接受 2# 二进制写法", rc == 0 and "整个通道范围" in out)

    rc, out = run(["alarm", "4007"])
    ok("裸数字按十进制读并给出提示", "十进制" in out and "16#4007" in out)

    rc, out = run(["alarm", "乱写"])
    ok("alarm 认不出退 3", rc == 3)

    rc, out = run(["id", "16#19", "16#40"])
    ok("id 退 0", rc == 0)
    ok("id 输出 m/a/ii/qq 四项",
       all(k in out for k in ("m  =", "a  =", "ii =", "qq =")))
    ok("id 同时解错误字节", "错误字节" in out and "诊断报警" in out)
    ok("id 给出 4 路 AI", "4AI" in out)

    rc, out = run(["id", "16#80"])
    ok("id 只给一个字节也行", rc == 0 and "模块不存在" in out)

    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 写清槽位算术", "SMB(8+2n)" in out and "SMW(104+2n)" in out)
    ok("map 写清 6/7 号槽规律断了", "规律断了" in out or "SMB20" in out)
    ok("map 写清 0008H 不是 08 号通道", "不是「08 号通道」" in out)
    ok("map 列出保留区间", "保留区间" in out)
    ok("map 有 DIAG 灯一节", "DIAG 灯怎么对上号" in out)
    ok("map 写清指示灯只提示不独立定因", "不独立定因" in out)
    ok("map 有边界一节", "边界（永远成立，不算盲区）" in out)

    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 是合法 CSV（表头对）", out.splitlines()[0] == HEADER)
    p5 = tmp / "demo.csv"
    p5.write_text(out + "\n", encoding="utf-8-sig")
    rows, err = hw.load_rows(p5)
    f, b = hw.check(rows, {"fw": "V2.8"})
    ok("**demo 覆盖全部 9 个检查码**",
       codes(f) == set(hw.CHECK_CODES), sorted(codes(f)))

    # ---------------------------------------------------------------- 十一、渲染
    rows = load(tmp, "0,16#19,16#40,16#0008,AM06,",
                "2,16#80,16#40,16#0008,,")
    f, b = hw.check(rows, {"fw": "V2.8"})
    out = hw.render(rows, f, b)
    ok("渲染含标题", "模块 ID 与报警字解码" in out)
    ok("渲染含解码结果表", "解码结果" in out)
    ok("渲染表头四列", all(k in out for k in ("ID 字节", "错误字节", "报警字")))
    ok("渲染不给空行编号", "\n\n\n" not in out)
    ok("渲染按严重度排（ERROR 在 WARN 前）",
       ("[ERROR]" not in out or "[WARN ]" not in out
        or out.index("[ERROR]") < out.index("[WARN ]")))
    ok("每条 finding 的 msg 不带换行",
       all("\n" not in x["msg"] for x in f))

    # ---------------------------------------------------------------- 十二、文档与源码
    ok("参考页存在且提到工具名", "hw_diag_check.py" in DOC)
    ok("参考页写清 online_diag 只管连不上", "连不上" in DOC)
    ok("参考页写清 0008H 不是 08 号通道", "不是「08 号通道」" in DOC)
    ok("参考页写清槽位算术", "SMB(8 + 2n)" in DOC)
    ok("参考页写清 6 号槽外推会得到 SMB20", "SMB20" in DOC)
    ok("参考页列全 12 个报警码", all(f"`{c:02X}H`" in DOC for c in hw.ALARM_CODES))
    ok("参考页写清保留区间", "保留区间" in DOC)
    ok("参考页写清 ID 字节位定义", "bit3~2" in DOC and "bit1~0" in DOC)
    ok("参考页写清错误字节四位", "bit7" in DOC and "bit0" in DOC)
    ok("参考页列出全部 9 个检查码",
       all(f"**{c}**" in DOC for c in hw.CHECK_CODES))
    ok("参考页列出四种退出码", all(f"**{n}**" in DOC for n in (0, 1, 2, 3)))
    ok("参考页有边界与盲区一节", "边界与盲区" in DOC)
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("参考页把推断标成 inferred", "inferred" in DOC)
    ok("参考页交代了早先只记 8 个码", "只记了 8 个码" in DOC)

    ok("源码里 BOUNDARY 是常量",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(hw.BOUNDARY) >= 5, len(hw.BOUNDARY))
    ok("BOUNDARY 注明 6/7 号槽地址未给",
       any("6/7 号槽" in x for x in hw.BOUNDARY))
    ok("BOUNDARY 注明输出通道编号起点未给",
       any("输出通道号" in x for x in hw.BOUNDARY))
    ok("CHECK_CODES 是 9 条",
       hw.CHECK_CODES == ["D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"])
    ok("源码没有把保留码猜成含义",
       "保留" in SRC and "不可解释" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
