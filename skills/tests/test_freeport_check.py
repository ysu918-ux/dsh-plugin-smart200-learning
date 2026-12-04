#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_freeport_check.py —— 自由口通信组态核对回归（纯离线）。

钉八类事：

1. **官方硬数字**：8 档波特率、7/8 位数据、1 停止位、255 字符上限、6 种起始、6 种结束。
2. **两个控制字节的位布局**：`2#00001001` = 自由口+9600+8位+无校验；
   `2#10010100` / `2#10111100` 与官方两个例程逐位一致（**反算能原样复现**）。
3. **SMB94 必须指定**：没填要报 ERROR（官方：不指定时 SM86.6 置位）。
4. **起始条件要全满足、结束条件只要一个**：两方向相反，F4/F7 分别钉住。
5. **SMW90 = 0 就不是空闲线检测**：官方把「任意字符」定义成它的特例。
6. **半双工**：XMT 与 RCV 同时有效要报 F10。
7. **事件号 8/9/23/24/25/26 与端口绑定**：端口串了要报 F11。
8. **干净表退 0**：永远成立的边界说明不算盲区（第八次钉这条）。

跑法：python tests/test_freeport_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import freeport_check as fp  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "freeport-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "freeport_check.py").read_text(encoding="utf-8")

COLS = ["端口", "名称", "模式", "波特率", "数据位", "校验", "停止位",
        "控制字节", "接收控制字节", "起始条件", "结束条件",
        "起始字符", "结束字符", "空闲线", "超时", "最大字符数",
        "发送缓冲", "接收缓冲", "缓冲区大小", "XMT执行中", "RCV执行中",
        "中断事件号", "中断用途"]
HEADER = ",".join(COLS)
KEY = {"port": "端口", "name": "名称", "mode": "模式", "baud": "波特率",
       "data": "数据位", "parity": "校验", "stop": "停止位",
       "ctrl": "控制字节", "rctrl": "接收控制字节",
       "start_mode": "起始条件", "end_mode": "结束条件",
       "start_char": "起始字符", "end_char": "结束字符",
       "idle": "空闲线", "timeout": "超时", "max_chars": "最大字符数",
       "tx_buf": "发送缓冲", "rx_buf": "接收缓冲", "buf_size": "缓冲区大小",
       "tx_active": "XMT执行中", "rx_active": "RCV执行中",
       "int_event": "中断事件号", "int_use": "中断用途"}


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
    data, err = fp.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fp.main(argv)
    return rc, buf.getvalue()


# 一条完全合法的配置：官方例程 1 的扫码枪场景
GOOD = dict(port=0, name="扫码枪", mode="自由口", baud=9600, data=8, parity="无",
            stop=1, ctrl="16#09", rctrl="16#94", start_mode="空闲线",
            end_mode="字符间定时器", start_char="", end_char="", idle=5, timeout=5,
            max_chars=50, tx_buf="VB100", rx_buf="VB200", buf_size=60,
            tx_active="否", rx_active="是", int_event=23, int_use="接收完成")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="fptest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 9600", fp.parse_int("9600") == 9600)
    check("parse_int 16#09", fp.parse_int("16#09") == 9)
    check("parse_int 2#10010100", fp.parse_int("2#10010100") == 148)
    check("parse_int 空", fp.parse_int("") is None)
    check("parse_int 字母", fp.parse_int("abc") is None)

    check("parse_baud 9600", fp.parse_baud("9600") == 9600)
    check("parse_baud 9600bps", fp.parse_baud("9600bps") == 9600)
    check("parse_baud 115200", fp.parse_baud("115200") == 115200)
    check("parse_baud 7200 不在 8 档", fp.parse_baud("7200") is None)
    check("parse_baud 300 不在 8 档", fp.parse_baud("300") is None)

    check("parse_port 0", fp.parse_port("0") == 0)
    check("parse_port 1", fp.parse_port("1") == 1)
    check("parse_port 端口1", fp.parse_port("端口1") == 1)
    check("parse_port Port0", fp.parse_port("Port0") == 0)
    check("parse_port 2 越界", fp.parse_port("2") is None)
    check("parse_port 5 越界", fp.parse_port("5") is None)

    check("parse_mode 自由口", fp.parse_mode("自由口") == fp.MODE_FREEPORT)
    check("parse_mode freeport", fp.parse_mode("freeport") == fp.MODE_FREEPORT)
    check("parse_mode PPI从站", fp.parse_mode("PPI从站") == fp.MODE_PPI_SLAVE)
    check("parse_mode PPI主站", fp.parse_mode("PPI主站") == fp.MODE_PPI_MASTER)
    check("parse_mode 认不出", fp.parse_mode("Modbus") is None)

    check("parse_parity 无", fp.parse_parity("无") == fp.PARITY_NONE)
    check("parse_parity 无校验", fp.parse_parity("无校验") == fp.PARITY_NONE)
    check("parse_parity 偶", fp.parse_parity("偶") == fp.PARITY_EVEN)
    check("parse_parity odd", fp.parse_parity("odd") == fp.PARITY_ODD)
    check("parse_parity 认不出", fp.parse_parity("标记") is None)

    check("parse_start 空闲线", fp.parse_start("空闲线") == fp.START_IDLE)
    check("parse_start 起始字符", fp.parse_start("起始字符") == fp.START_CHAR)
    check("parse_start 空闲线+起始字符", fp.parse_start("空闲线+起始字符") == fp.START_IDLE_CHAR)
    check("parse_start 断开", fp.parse_start("断开") == fp.START_BREAK)
    check("parse_start 断开+起始字符", fp.parse_start("断开+起始字符") == fp.START_BREAK_CHAR)
    check("parse_start 任意字符", fp.parse_start("任意字符") == fp.START_ANY)
    check("parse_start 认不出", fp.parse_start("随便") is None)

    check("parse_end_list 单个", fp.parse_end_list("结束字符") == [fp.END_CHAR])
    check("parse_end_list 斜杠", fp.parse_end_list("消息定时器/结束字符")
          == [fp.END_MSG_TIMER, fp.END_CHAR])
    check("parse_end_list 顿号", fp.parse_end_list("结束字符、最大字符数")
          == [fp.END_CHAR, fp.END_MAX])
    check("parse_end_list 空", fp.parse_end_list("") == [])
    check("parse_end_list 去重", fp.parse_end_list("结束字符/结束字符") == [fp.END_CHAR])

    check("parse_vb VB100", fp.parse_vb("VB100") == 100)
    check("parse_vb 裸数字", fp.parse_vb("100") == 100)
    check("parse_bool 是", fp.parse_bool("是") is True)
    check("parse_bool 否", fp.parse_bool("否") is False)
    check("parse_use 接收完成", fp.parse_use("接收完成") == "接收完成")
    check("parse_use rcv", fp.parse_use("rcv") == "接收完成")

    check("_field 认「端口」", fp._field("端口") == "port")
    check("_field 认 SMB30", fp._field("SMB30") == "ctrl")
    check("_field 认 SMB87", fp._field("SMB87") == "rctrl")
    check("_field 认「最大字符数」", fp._field("最大字符数") == "max_chars")
    check("_field 认不出", fp._field("备注") is None)

    # ---- 2. 官方常量 -------------------------------------------------- #
    print("\n== 2. 官方常量 ==")
    check("波特率正好 8 档", len(fp.BAUDS) == 8)
    check("8 档都对", fp.BAUDS == (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200))
    check("最大字符数 255", fp.MAX_CHARS == 255)
    check("6 种起始条件", len(fp.START_MODES) == 6)
    check("6 种结束条件", len(fp.END_MODES) == 6)
    check("只有两个端口", fp.PORTS == (0, 1))
    check("13 个代码", len(fp.CHECK_CODES) == 13)
    check("端口 0 控制寄存器是 SMB30", fp.CTRL_REG[0] == "SMB30")
    check("端口 1 控制寄存器是 SMB130", fp.CTRL_REG[1] == "SMB130")
    check("端口 0 接收控制是 SMB87", fp.RCTRL_REG[0] == "SMB87")
    check("端口 1 接收控制是 SMB187", fp.RCTRL_REG[1] == "SMB187")
    check("端口 0 状态是 SMB86", fp.STATUS_REG[0] == "SMB86")
    check("端口 1 状态是 SMB186", fp.STATUS_REG[1] == "SMB186")
    check("端口 0 最大字符是 SMB94", fp.MAXCHR_REG[0] == "SMB94")
    check("端口 1 最大字符是 SMB194", fp.MAXCHR_REG[1] == "SMB194")

    # ---- 3. 事件号表 -------------------------------------------------- #
    print("\n== 3. 事件号表 ==")
    check("端口0 字符接收 8", fp.EVENTS[("字符接收", 0)] == 8)
    check("端口1 字符接收 25", fp.EVENTS[("字符接收", 1)] == 25)
    check("端口0 发送完成 9", fp.EVENTS[("发送完成", 0)] == 9)
    check("端口1 发送完成 26", fp.EVENTS[("发送完成", 1)] == 26)
    check("端口0 接收完成 23", fp.EVENTS[("接收完成", 0)] == 23)
    check("端口1 接收完成 24", fp.EVENTS[("接收完成", 1)] == 24)
    check("6 个事件号互不相同", len({v for v in fp.EVENTS.values()}) == 6)
    check("反查 23 是端口0 接收完成", fp.EVENT_BY_NO[23] == ("接收完成", 0))
    check("反查 26 是端口1 发送完成", fp.EVENT_BY_NO[26] == ("发送完成", 1))

    # ---- 4. 位运算 ---------------------------------------------------- #
    print("\n== 4. 位运算 ==")
    check("build_ctrl 自由口9600 8N1 = 16#09",
          fp.build_ctrl(fp.MODE_FREEPORT, 9600, 8, fp.PARITY_NONE) == 0x09)
    check("build_ctrl 与官方例程 2#00001001 一致",
          fp.build_ctrl(fp.MODE_FREEPORT, 9600, 8, fp.PARITY_NONE) == 0b00001001)
    check("build_ctrl 偶校验 = 16#49",
          fp.build_ctrl(fp.MODE_FREEPORT, 9600, 8, fp.PARITY_EVEN) == 0x49)
    check("build_ctrl 19200 变 bbb=001",
          fp.build_ctrl(fp.MODE_FREEPORT, 19200, 8, fp.PARITY_NONE) == 0b00000101)
    check("build_ctrl 7 位把 b5 置 1",
          fp.build_ctrl(fp.MODE_FREEPORT, 9600, 7, fp.PARITY_NONE) == 0b00101001)
    check("build_ctrl PPI 从站 mm=00",
          fp.build_ctrl(fp.MODE_PPI_SLAVE, 9600, 8, fp.PARITY_NONE) == 0b00001000)
    check("build_ctrl PPI 主站 mm=10",
          fp.build_ctrl(fp.MODE_PPI_MASTER, 9600, 8, fp.PARITY_NONE) == 0b00001010)

    d = fp.decode_ctrl(0x09)
    check("decode 16#09 波特率 9600", d["baud"] == 9600)
    check("decode 16#09 8 位", d["data"] == 8)
    check("decode 16#09 无校验", d["parity"] == fp.PARITY_NONE)
    check("decode 16#09 自由口", d["mode"] == fp.MODE_FREEPORT)
    d = fp.decode_ctrl(0x49)
    check("decode 16#49 偶校验", d["parity"] == fp.PARITY_EVEN)
    d = fp.decode_ctrl(0x0D)
    check("decode 16#0D 波特率 4800", d["baud"] == 4800)
    check("decode 16#0D 是自由口（mm=01）", d["mode"] == fp.MODE_FREEPORT)
    check("decode 16#0D 8 位", d["data"] == 8)
    d = fp.decode_ctrl(0x00)
    check("decode 16#00 是 PPI 从站", d["mode"] == fp.MODE_PPI_SLAVE)

    check("build_rctrl 空闲线+字符间 = 16#94",
          fp.build_rctrl(fp.START_IDLE, 5, [fp.END_CHAR_GAP]) == 0x94)
    check("build_rctrl 与官方例程 2#10010100 一致",
          fp.build_rctrl(fp.START_IDLE, 5, [fp.END_CHAR_GAP]) == 0b10010100)
    check("build_rctrl 任意字符+消息+结束 = 16#BC",
          fp.build_rctrl(fp.START_ANY, 0, [fp.END_MSG_TIMER, fp.END_CHAR]) == 0xBC)
    check("build_rctrl 与官方例程 2#10111100 一致",
          fp.build_rctrl(fp.START_ANY, 0, [fp.END_MSG_TIMER, fp.END_CHAR]) == 0b10111100)
    check("build_rctrl 起始字符+结束字符 = 16#E0",
          fp.build_rctrl(fp.START_CHAR, None, [fp.END_CHAR]) == 0xE0)

    r = fp.decode_rctrl(0x94)
    check("decode 16#94 en=1", r["en"] == 1)
    check("decode 16#94 sc=0", r["sc"] == 0)
    check("decode 16#94 ec=0", r["ec"] == 0)
    check("decode 16#94 il=1", r["il"] == 1)
    check("decode 16#94 c/m=0（字符间）", r["cm"] == 0)
    check("decode 16#94 tmr=1", r["tmr"] == 1)
    check("decode 16#94 bk=0", r["bk"] == 0)
    r = fp.decode_rctrl(0xBC)
    check("decode 16#BC c/m=1（消息）", r["cm"] == 1)
    check("decode 16#BC ec=1", r["ec"] == 1)

    check("start_of_bits 1/0/0 + idle>0 = 空闲线",
          fp.start_of_bits(1, 0, 0, 5) == fp.START_IDLE)
    check("start_of_bits 1/0/0 + idle=0 = 任意字符",
          fp.start_of_bits(1, 0, 0, 0) == fp.START_ANY)
    check("start_of_bits 0/1/0 = 起始字符",
          fp.start_of_bits(0, 1, 0, None) == fp.START_CHAR)
    check("start_of_bits 1/1/0 = 空闲线+起始字符",
          fp.start_of_bits(1, 1, 0, 5) == fp.START_IDLE_CHAR)
    check("start_of_bits 0/0/1 = 断开", fp.start_of_bits(0, 0, 1, None) == fp.START_BREAK)
    check("start_of_bits 0/0/0 = 没有起始条件", fp.start_of_bits(0, 0, 0, None) is None)

    # ---- 5. 加载 ------------------------------------------------------ #
    print("\n== 5. 加载 ==")
    rows = load(tmp, line(**GOOD))
    check("一行读成一条", len(rows) == 1)
    check("端口解析", rows[0]["port"] == 0)
    check("波特率解析", rows[0]["baud"] == 9600)
    check("控制字节解析", rows[0]["ctrl"] == 0x09)
    check("接收控制字节解析", rows[0]["rctrl"] == 0x94)
    check("起始条件解析", rows[0]["start_mode"] == fp.START_IDLE)
    check("结束条件解析成列表", rows[0]["end_modes"] == [fp.END_CHAR_GAP])
    check("缓冲区解析", rows[0]["rx_buf"] == 200)

    p2 = tmp / "alias.csv"
    p2.write_text("端口,波特率,数据位,校验\n0,9600,8,无\n", encoding="utf-8")
    rows2, err2 = fp.load_rows(p2)
    check("别名表能读", not err2 and len(rows2) == 1)
    check("别名波特率", rows2[0]["baud"] == 9600)

    p3 = tmp / "noport.csv"
    p3.write_text("名称,波特率\nA,9600\n", encoding="utf-8")
    _, err3 = fp.load_rows(p3)
    check("缺「端口」列报错", "端口" in err3)

    p4 = tmp / "empty.csv"
    p4.write_text("", encoding="utf-8")
    _, err4 = fp.load_rows(p4)
    check("空文件报错", "空" in err4)

    p5 = tmp / "onlyheader.csv"
    p5.write_text(HEADER + "\n", encoding="utf-8")
    _, err5 = fp.load_rows(p5)
    check("只有表头报错", "一行数据都没有" in err5)

    p6 = tmp / "gbk.csv"
    p6.write_bytes((HEADER + "\n" + line(**GOOD) + "\n").encode("gbk"))
    rows6, err6 = fp.load_rows(p6)
    check("GBK 能读", not err6 and len(rows6) == 1)

    _, err7 = fp.load_rows(tmp / "nope.csv")
    check("文件不存在报错", "找不到" in err7)
    _, err8 = fp.load_rows(tmp)
    check("目录报错", "目录" in err8)

    # ---- 6. F0 -------------------------------------------------------- #
    print("\n== 6. F0 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "port": 5})))
    check("端口 5 报 F0", "F0" in codes(f))
    check("F0 文案提两个端口", "端口 1" in msgs(f, "F0"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "mode": "Modbus"})))
    check("模式认不出报 F0", "F0" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "parity": "标记"})))
    check("校验认不出报 F0", "F0" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "start_mode": "随便"})))
    check("起始条件认不出报 F0", "F0" in codes(f))
    check("F0 文案列 6 种起始条件", "6 种" in msgs(f, "F0"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": "随便"})))
    check("结束条件认不出报 F0", "F0" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "乱写"})))
    check("控制字节认不出报 F0", "F0" in codes(f))
    f, _ = fp.check(load(tmp, line(**GOOD)))
    check("合法配置不报 F0", "F0" not in codes(f))

    # ---- 7. F1 / F2 --------------------------------------------------- #
    print("\n== 7. F1 / F2 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "baud": "7200"})))
    check("7200 报 F1", "F1" in codes(f))
    check("F1 文案列 8 档", "115200" in msgs(f, "F1"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "baud": "1200"})))
    check("1200 合法不报 F1", "F1" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "baud": "115200"})))
    check("115200 合法不报 F1", "F1" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "data": 6})))
    check("数据位 6 报 F2", "F2" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "data": 7})))
    check("数据位 7 合法", "F2" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "stop": 2})))
    check("停止位 2 报 F2", "F2" in codes(f))
    check("F2 文案提「一个停止位」", "一个" in msgs(f, "F2"))

    # ---- 8. F3：控制字节 ---------------------------------------------- #
    print("\n== 8. F3 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#49"})))
    check("16#49 与 9600 相符但表里写 19200 报 F3",
          "F3" in codes(load(tmp, line(**{**GOOD, "ctrl": "16#49", "baud": 19200}))
           and fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#49",
                                          "baud": 19200})))[0]))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#08"})))
    check("16#08 是 PPI 从站报 F3", "F3" in codes(f))
    check("F3 文案提 mm 是 01", "01" in msgs(f, "F3"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#29"})))
    check("16#29 数据位是 7 报 F3", "F3" in codes(f))
    check("F3 文案提 0=8位", "0 = 8 位" in msgs(f, "F3"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#49", "parity": "无"})))
    check("16#49 是偶校验报 F3", "F3" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#09"})))
    check("16#09 与 9600 8N1 自洽不报 F3", "F3" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "ctrl": "16#49", "parity": "偶"})))
    check("16#49 与偶校验自洽不报 F3", "F3" not in codes(f))

    # ---- 9. F4 / F5：起始条件 ----------------------------------------- #
    print("\n== 9. F4 / F5 ==")
    # rctrl=16#34 → il=1 sc=0 bk=0（空闲线），但表里写起始字符
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#34",
                                      "start_mode": "起始字符",
                                      "start_char": "16#02"})))
    check("起始条件与 rctrl 不符报 F4", "F4" in codes(f))
    check("F4 文案说解出来是空闲线", "空闲线" in msgs(f, "F4"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#34"})))
    check("rctrl 与起始条件相符不报 F4", "F4" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#00",
                                      "rx_active": "否"})))
    check("il=sc=bk=0 报 F5", "F5" in codes(f))
    check("F5 文案提「必须定义起始条件」", "起始条件" in msgs(f, "F5"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#14",
                                      "rx_active": "是"})))
    check("en=0 却声明 RCV 执行中报 F5", "F5" in codes(f))
    check("F5 文案提 b7", "b7" in msgs(f, "F5"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#14",
                                      "rx_active": "否"})))
    check("en=0 且没声明执行中不报 F5", "F5" not in codes(f))

    # ---- 10. F6 / F7：结束条件 ---------------------------------------- #
    print("\n== 10. F6 / F7 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "max_chars": ""})))
    check("最大字符数没填报 F6", "F6" in codes(f))
    check("F6 文案提「即使不作结束条件」", "即使最大字符计数" in msgs(f, "F6"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "max_chars": 300})))
    check("最大字符数 300 报 F6", "F6" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "max_chars": 0})))
    check("最大字符数 0 报 F6", "F6" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "max_chars": 255,
                                      "buf_size": 300})))
    check("最大字符数 255 合法", "F6" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": "最大字符数"})))
    check("结束条件只靠最大字符数报 F7", "F7" in codes(f))
    check("F7 是 WARN", any(x["severity"] == "WARN" for x in f if x["code"] == "F7"))
    check("F7 文案提粘帧", "粘" in msgs(f, "F7"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": ""})))
    check("结束条件空着报 F7", "F7" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": "字符间定时器"})))
    check("有字符间定时器不报 F7", "F7" not in codes(f))

    # ---- 11. F8 / F9 -------------------------------------------------- #
    print("\n== 11. F8 / F9 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "rctrl": "16#E0",
                                      "start_mode": "起始字符",
                                      "start_char": ""})))
    check("用起始字符但 SMB88 没填报 F8", "F8" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": "结束字符",
                                      "end_char": ""})))
    check("用结束字符但 SMB89 没填报 F8", "F8" in codes(f))
    check("F8 文案提 SMB89", "SMB89" in msgs(f, "F8"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "end_mode": "结束字符",
                                      "end_char": "16#0A"})))
    check("结束字符填了不报 F8", "F8" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "timeout": 0})))
    check("用定时器但 SMW92=0 报 F9", "F9" in codes(f))
    check("F9 文案提 SMW92", "SMW92" in msgs(f, "F9"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "idle": 0})))
    check("声明空闲线但 SMW90=0 报 F9", "F9" in codes(f))
    check("F9 文案提「任意字符」", "任意字符" in msgs(f, "F9"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "start_mode": "任意字符",
                                      "idle": 0})))
    check("任意字符 + idle=0 不报 F9", "F9" not in codes(f))

    # ---- 12. F10 ------------------------------------------------------ #
    print("\n== 12. F10 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "tx_active": "是",
                                      "rx_active": "是"})))
    check("XMT 与 RCV 同时有效报 F10", "F10" in codes(f))
    check("F10 文案提半双工", "半双工" in msgs(f, "F10"))
    check("F10 文案提不能同时有效", "不能同时有效" in msgs(f, "F10"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "tx_active": "是",
                                      "rx_active": "否"})))
    check("只有 XMT 不报 F10", "F10" not in codes(f))

    # ---- 13. F11 ------------------------------------------------------ #
    print("\n== 13. F11 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 9,
                                      "int_use": "接收完成"})))
    check("端口0 接收完成写 9 报 F11", "F11" in codes(f))
    check("F11 文案说应该是 23", "23" in msgs(f, "F11"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 24,
                                      "int_use": "接收完成"})))
    check("端口0 接收完成写 24（端口1的）报 F11", "F11" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 24,
                                      "int_use": "接收完成", "port": 1,
                                      "ctrl": "16#09", "rctrl": "16#94"})))
    check("端口1 接收完成写 24 合法", "F11" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 8,
                                      "int_use": "字符接收"})))
    check("端口0 字符接收写 8 合法", "F11" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 25,
                                      "int_use": "字符接收"})))
    check("端口0 字符接收写 25 报 F11", "F11" in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "int_event": 26,
                                      "int_use": "接收完成"})))
    check("用途与号都不对时也报 F11", "F11" in codes(f))

    # ---- 14. F12 ------------------------------------------------------ #
    print("\n== 14. F12 ==")
    f, _ = fp.check(load(tmp, line(**{**GOOD, "tx_buf": "VB100",
                                      "rx_buf": "VB120"})))
    check("发送与接收缓冲重叠报 F12", "F12" in codes(f))
    check("F12 文案提重叠", "重叠" in msgs(f, "F12"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "buf_size": 20,
                                      "max_chars": 50})))
    check("缓冲区装不下最大字符数报 F12", "F12" in codes(f))
    check("F12 文案提首字节", "首字节" in msgs(f, "F12"))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "tx_buf": "VB100",
                                      "rx_buf": "VB200"})))
    check("VB100-159 与 VB200-259 不重叠", "F12" not in codes(f))
    f, _ = fp.check(load(tmp, line(**{**GOOD, "buf_size": 51,
                                      "max_chars": 50})))
    check("缓冲区正好 51 字节（50+1）不报 F12", "F12" not in codes(f))

    # ---- 15. 干净表与盲区 --------------------------------------------- #
    print("\n== 15. 干净表与盲区 ==")
    f, b = fp.check(load(tmp, line(**GOOD)))
    check("完全合法的配置没问题", f == [])
    check("完全合法的配置没盲区", b == [])
    f, b = fp.check(load(tmp, line(**{**GOOD, "rctrl": ""})))
    check("缺接收控制字节进盲区", any("SMB87" in x for x in b))
    f, b = fp.check(load(tmp, line(**{**GOOD, "ctrl": ""})))
    check("缺通信控制字节进盲区", any("SMB30" in x for x in b))
    f, b = fp.check(load(tmp, line(**{**GOOD, "tx_buf": "", "rx_buf": ""})))
    check("缺缓冲区进盲区", any("缓冲区地址" in x for x in b))
    f, b = fp.check(load(tmp, line(**{**GOOD, "int_event": ""})))
    check("缺事件号进盲区", any("事件号" in x for x in b))

    check("BOUNDARY 提 SMB86 位号是图片", any("图片" in x for x in fp.BOUNDARY))
    check("BOUNDARY 提 pp 的 01/11 是 inferred", any("inferred" in x for x in fp.BOUNDARY))
    check("BOUNDARY 提起止字符计入数据字节", any("计入数据字节" in x for x in fp.BOUNDARY))
    check("BOUNDARY 有 5 条", len(fp.BOUNDARY) == 5)
    f, b = fp.check(load(tmp, line(**GOOD)))
    check("blind 里没有「图片」", not any("图片" in x for x in b))
    check("blind 里没有「inferred」", not any("inferred" in x for x in b))

    # ---- 16. 退出码 --------------------------------------------------- #
    print("\n== 16. 退出码 ==")
    good_csv = tmp / "good.csv"
    good_csv.write_text(HEADER + "\n" + line(**GOOD) + "\n", encoding="utf-8")
    rc, out = run(["check", str(good_csv)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表不出现「盲区 N 条」段", "盲区 " not in out)
    check("干净表有边界段", "边界" in out)

    bad_csv = tmp / "bad.csv"
    bad_csv.write_text(HEADER + "\n" + line(**{**GOOD, "max_chars": 300}) + "\n",
                       encoding="utf-8")
    rc, out = run(["check", str(bad_csv)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")
    check("输出里有 F6", "F6" in out)

    warn_csv = tmp / "warn.csv"
    warn_csv.write_text(HEADER + "\n"
                        + line(**{**GOOD, "end_mode": "最大字符数"}) + "\n",
                        encoding="utf-8")
    rc, out = run(["check", str(warn_csv)])
    check("只有 WARN 也退 1", rc == 1, f"rc={rc}")

    blind_csv = tmp / "blind.csv"
    blind_csv.write_text(HEADER + "\n" + line(**{**GOOD, "rctrl": ""}) + "\n",
                         encoding="utf-8")
    rc, out = run(["check", str(blind_csv)])
    check("有盲区退 2", rc == 2, f"rc={rc}")
    check("盲区段写明「不是通过」", "不是通过" in out)

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3)
    rc, _ = run(["check", str(tmp)])
    check("目录退 3", rc == 3)

    # ---- 17. JSON ----------------------------------------------------- #
    print("\n== 17. JSON ==")
    rc, out = run(["check", str(bad_csv), "--json"])
    try:
        data = json.loads(out)
        ok = True
    except json.JSONDecodeError:
        data, ok = {}, False
    check("--json 能解析", ok)
    check("--json 有 rows/findings/blind", {"rows", "findings", "blind"} <= set(data))
    check("--json 带 boundary", "boundary" in data)
    check("--json 带 codes", "codes" in data)
    check("--json 的 rows 保留 port", "port" in data.get("rows", [{}])[0])
    check("--json 的 findings 有 severity",
          "severity" in data.get("findings", [{}])[0])

    # ---- 18. calc ----------------------------------------------------- #
    print("\n== 18. calc ==")
    rc, out = run(["calc", "--baud", "9600", "--data", "8",
                   "--parity", "无", "--port", "0"])
    check("calc SMB30 退 0", rc == 0)
    check("calc 反算 16#09", "16#09" in out)
    check("calc 写出二进制", "2#00001001" in out)
    rc, out = run(["calc", "--baud", "19200", "--data", "8",
                   "--parity", "无", "--port", "1"])
    check("calc 端口1 写 SMB130", "SMB130" in out)
    rc, out = run(["calc", "--baud", "9600", "--data", "8",
                   "--parity", "无", "--mode", "PPI从站"])
    check("calc PPI 从站提醒不是自由口", "不是自由口" in out)
    rc, out = run(["calc", "--baud", "7200", "--data", "8", "--parity", "无"])
    check("calc 非法波特率给提示", "认不出" in out)

    rc, out = run(["calc", "--start", "空闲线", "--end", "字符间定时器",
                   "--idle", "5"])
    check("calc SMB87 退 0", rc == 0)
    check("calc 反算 16#94", "16#94" in out)
    check("calc 写出 2#10010100", "2#10010100" in out)
    rc, out = run(["calc", "--start", "任意字符", "--end",
                   "消息定时器/结束字符", "--idle", "0"])
    check("calc 反算 16#BC", "16#BC" in out)
    check("calc 写出 2#10111100", "2#10111100" in out)
    rc, out = run(["calc", "--start", "空闲线", "--end", "结束字符", "--idle", "0"])
    check("空闲线 + idle=0 提醒变成任意字符", "任意字符" in out)
    rc, out = run(["calc", "--start", "任意字符", "--end", "结束字符", "--idle", "9"])
    check("任意字符 + idle>0 提醒变成空闲线", "变成空闲线" in out)
    rc, out = run(["calc", "--start", "空闲线", "--end", "字符间定时器"])
    check("没给最大字符数时提醒 SMB94 必须指定", "SMB94" in out)

    # ---- 19. map ------------------------------------------------------ #
    print("\n== 19. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 8 档波特率", "115200" in out and "1200" in out)
    check("map 写 7 或 8 位", "7 或 8 位" in out)
    check("map 写 1 停止位", "1 停止位" in out)
    check("map 写 255 字符", "255" in out)
    check("map 写 SMB30 位布局", all(k in out for k in ("mm", "bbb", "d（b5）")))
    check("map 写 SMB87 七位", all(k in out for k in
                                   ("en", "sc", "ec", "il", "c/m", "tmr", "bk")))
    check("map 写 6 种起始条件", out.count("任意字符") >= 2)
    check("map 写 6 种结束条件", "用户终止" in out)
    check("map 写六个事件号", all(k in out for k in ("8", "9", "23", "24", "25", "26")))
    check("map 有 13 条规则", all(c in out for c in fp.CHECK_CODES))
    check("map 写四个易判反点", "四个最容易判反" in out)
    check("map 写 SMB94 不是可选", "不是可选的" in out)
    check("map 写起止全满足结束只要一个", "全满足" in out and "只要一个" in out)
    check("map 写 en=0 要再调用 RCV", "同时" in out and "再调用 RCV" in out)

    # ---- 20. demo ----------------------------------------------------- #
    print("\n== 20. demo ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    check("demo 表头含「端口」", "端口" in out.splitlines()[0])
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(out, encoding="utf-8")
    rc2, out2 = run(["check", str(demo_csv)])
    check("demo 能被 check 吃下", rc2 == 1, f"rc={rc2}")
    f, _ = fp.check(fp.load_rows(demo_csv)[0])
    check("demo 覆盖全部 13 个代码", codes(f) == set(fp.CHECK_CODES),
          f"只覆盖 {sorted(codes(f))}")

    # ---- 21. 文档与源码一致 ------------------------------------------- #
    print("\n== 21. 文档与源码一致 ==")
    doc_codes = set(re.findall(r"\*\*(F\d+)\*\*", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == set(fp.CHECK_CODES),
          f"文档多 {sorted(doc_codes - set(fp.CHECK_CODES))}，"
          f"源码多 {sorted(set(fp.CHECK_CODES) - doc_codes)}")
    check("每个代码都被跑到过", SEEN == set(fp.CHECK_CODES),
          f"没跑到 {sorted(set(fp.CHECK_CODES) - SEEN)}")
    check("文档写 8 档波特率", "115200" in DOC)
    check("文档写 7 或 8 位", "7 或 8 位" in DOC)
    check("文档写 SMB94 必须指定", "即使最大字符计数" in DOC)
    check("文档写 SM86.6 置位", "SM86.6" in DOC)
    check("文档写起始全满足结束只要一个", "所有条件都满足" in DOC)
    check("文档写 SMW90=0 是任意字符", "特例" in DOC)
    check("文档写 en=0 要再调用", "再调用" in DOC)
    check("文档写六个事件号", all(k in DOC for k in ("23", "24", "25", "26")))
    check("文档写跨版本纠正", "没查到" in DOC)
    check("文档有来源分级表", "来源分级" in DOC)
    check("文档写 SMB86 位号是图片", "图片" in DOC)
    check("源码 docstring 列了 F0-F12", all(c in SRC for c in fp.CHECK_CODES))
    check("源码 docstring 写明退出码约定", "2 没查出问题但有盲区" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          not any("表里没有" in x for x in fp.BOUNDARY))

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
