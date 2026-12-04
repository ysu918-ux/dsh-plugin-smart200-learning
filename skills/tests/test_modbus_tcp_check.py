#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_modbus_tcp_check.py —— Modbus TCP 客户端/服务器参数核对的回归（纯离线）。

钉九类事：

1. **官方硬数字**：软件 V2.4 门槛、638 / 445 字节库、2849 / 2969 字节程序空间、
   8 主动 / 8 被动、1920 位 / 120 字、MaxIQ 0~256、MaxAI 0~56。
2. **功能码是算出来的，不是填的**：RW + Addr + Count 三者组合决定 01/02/03/04/
   05/06/15/16，且 `Count=1` 会把 05/06 换成 15/16、写 1xxxx 与 3xxxx 无码。
3. **三种库存储区语义**：OUC 一份库不判 / GET-PUT 每条一个 TABLE 组内判 /
   Modbus TCP 按角色各一份、**组内不判、跨组判**——这条专门做正反双向对照。
4. **`MaxIQ=0` 是禁用不是省资源**（ERROR），`MaxAI=0` 是 WARN。
5. **`Connect=0` 忽略 Req**，所以「Req 给 1、数据不动」先查 Connect。
6. **`MaxHold` 单位是字**：占用终点 = HoldStart + MaxHold×2 - 1，末字节正好是
   VB(v_size-1) 时**不算越界**。
7. **干净表退 0**：永远成立的边界说明**不算盲区**（第十九次钉这条）。
8. **demo 覆盖 MT0–MT11 全部 12 个码**。
9. **`BOUNDARY` 里不出现裸「盲区」二字**，也不出现 markdown 粗体标记。

跑法：python tests/test_modbus_tcp_check.py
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

import modbus_tcp_check as mt  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "modbus-tcp.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "modbus_tcp_check.py").read_text(encoding="utf-8")

COLS = ["角色", "名称", "服务器IP", "端口", "Req", "Connect", "RW",
        "Modbus地址", "数量", "数据指针", "MaxIQ", "MaxAI", "MaxHold",
        "HoldStart", "软件版本", "库存储区"]
HEADER = ",".join(COLS)
KEY = {"role": "角色", "name": "名称", "ip": "服务器IP", "port": "端口",
       "req": "Req", "connect": "Connect", "rw": "RW", "addr": "Modbus地址",
       "count": "数量", "data_ptr": "数据指针", "max_iq": "MaxIQ",
       "max_ai": "MaxAI", "max_hold": "MaxHold", "hold_start": "HoldStart",
       "sw": "软件版本", "lib_vb": "库存储区"}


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
    data, err = mt.load_rows(p)
    assert not err, err
    return data


def segname(a: int) -> str | None:
    s = mt.seg_of(a)
    return s[0] if s else None


def segkind(a: int) -> str | None:
    s = mt.seg_of(a)
    return s[1] if s else None


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mt.main(argv)
    return rc, buf.getvalue()


def run_both(argv: list[str]) -> tuple[int, str, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = mt.main(argv)
    return rc, o.getvalue(), e.getvalue()


# 一条完全合法的客户端 + 一条完全合法的服务器
CLIENT = dict(role="client", name="读寄存器", ip="192.168.0.20", port=502,
              req="是", connect="是", rw=0, addr=40001, count=10,
              data_ptr="&VB100", sw="V2.4", lib_vb="VB5000")
SERVER = dict(role="server", name="服务器", port=502, connect="是",
              max_iq=256, max_ai=56, max_hold=10, hold_start="VB4000",
              sw="V2.4", lib_vb="VB6000")


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="mttest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 100", mt.parse_int("100") == 100)
    check("parse_int 带空格", mt.parse_int(" 100 ") == 100)
    check("parse_int 100.0", mt.parse_int("100.0") == 100)
    check("parse_int #100", mt.parse_int("#100") == 100)
    check("parse_int ADDR=100", mt.parse_int("ADDR=100") == 100)
    check("parse_int COUNT=100", mt.parse_int("COUNT=100") == 100)
    check("parse_int 负数", mt.parse_int("-1") == -1)
    check("parse_int 空", mt.parse_int("") is None)
    check("parse_int 字母", mt.parse_int("abc") is None)

    check("parse_role client", mt.parse_role("client") == mt.ROLE_CLIENT)
    check("parse_role CLIENT 大写", mt.parse_role("CLIENT") == mt.ROLE_CLIENT)
    check("parse_role 客户端", mt.parse_role("客户端") == mt.ROLE_CLIENT)
    check("parse_role 主站", mt.parse_role("主站") == mt.ROLE_CLIENT)
    check("parse_role master", mt.parse_role("master") == mt.ROLE_CLIENT)
    check("parse_role MBUS_CLIENT", mt.parse_role("MBUS_CLIENT") == mt.ROLE_CLIENT)
    check("parse_role server", mt.parse_role("server") == mt.ROLE_SERVER)
    check("parse_role 服务器", mt.parse_role("服务器") == mt.ROLE_SERVER)
    check("parse_role 从站", mt.parse_role("从站") == mt.ROLE_SERVER)
    check("parse_role slave", mt.parse_role("slave") == mt.ROLE_SERVER)
    check("parse_role SEND 认不出", mt.parse_role("SEND") is None)
    check("parse_role 空", mt.parse_role("") is None)

    check("parse_bool 是", mt.parse_bool("是") is True)
    check("parse_bool y", mt.parse_bool("y") is True)
    check("parse_bool 1", mt.parse_bool("1") is True)
    check("parse_bool √", mt.parse_bool("√") is True)
    check("parse_bool 否", mt.parse_bool("否") is False)
    check("parse_bool n", mt.parse_bool("n") is False)
    check("parse_bool 0", mt.parse_bool("0") is False)
    check("parse_bool ×", mt.parse_bool("×") is False)
    check("parse_bool 空", mt.parse_bool("") is None)
    check("parse_bool 也许 认不出", mt.parse_bool("也许") is None)

    check("parse_ip 正常", str(mt.parse_ip("192.168.0.1")) == "192.168.0.1")
    check("parse_ip 0.0.0.0", str(mt.parse_ip("0.0.0.0")) == "0.0.0.0")
    check("parse_ip 999.1.1.1 非法", mt.parse_ip("999.1.1.1") is None)
    check("parse_ip 1.2.3 不完整", mt.parse_ip("1.2.3") is None)
    check("parse_ip 空", mt.parse_ip("") is None)

    check("parse_ptr 保留 &", mt.parse_ptr("&VB100") == "&VB100")
    check("parse_ptr 去空格", mt.parse_ptr(" VB100 ") == "VB100")
    check("parse_ptr 空", mt.parse_ptr("") == "")

    check("parse_vb VB5000", mt.parse_vb("VB5000") == 5000)
    check("parse_vb &VB100", mt.parse_vb("&VB100") == 100)
    check("parse_vb VW100", mt.parse_vb("VW100") == 100)
    check("parse_vb VD100", mt.parse_vb("VD100") == 100)
    check("parse_vb 纯数字", mt.parse_vb("5000") == 5000)
    check("parse_vb 空", mt.parse_vb("") is None)
    check("parse_vb 字母", mt.parse_vb("abc") is None)

    check("parse_sw V2.4", mt.parse_sw("V2.4") == (2, 4))
    check("parse_sw 2.4", mt.parse_sw("2.4") == (2, 4))
    check("parse_sw V2", mt.parse_sw("V2") == (2, 0))
    check("parse_sw 空", mt.parse_sw("") is None)
    check("parse_sw 字母", mt.parse_sw("abc") is None)

    check("parse_used VB0-200", mt.parse_used("VB0-200") == [(0, 200)])
    check("parse_used 波浪号", mt.parse_used("VB0~200") == [(0, 200)])
    check("parse_used 中文到", mt.parse_used("VB0到200") == [(0, 200)])
    check("parse_used 单点", mt.parse_used("VB100") == [(100, 100)])
    check("parse_used 两段", len(mt.parse_used("VB0-200,VB300")) == 2)
    check("parse_used 分号", len(mt.parse_used("VB0-200;VB300")) == 2)
    check("parse_used 倒着写也认", mt.parse_used("VB200-VB100") == [(100, 200)])
    check("parse_used 空", mt.parse_used("") == [])
    check("parse_used 垃圾", mt.parse_used("xyz") == [])

    check("_field 角色", mt._field("角色") == "role")
    check("_field role", mt._field("role") == "role")
    check("_field ROLE 大写", mt._field("ROLE") == "role")
    check("_field 库存储区", mt._field("库存储区") == "lib_vb")
    check("_field MaxIQ", mt._field("MaxIQ") == "max_iq")
    check("_field HoldStart", mt._field("HoldStart") == "hold_start")
    check("_field 不存在", mt._field("不存在") is None)

    # ---- 2. 地址段与功能码 ---------------------------------------------- #
    print("\n== 2. 地址段与功能码 ==")
    check("seg 1 数字量输出", segname(1) == "数字量输出")
    check("seg 9999 数字量输出", segname(9999) == "数字量输出")
    check("seg 10000 无", mt.seg_of(10000) is None)
    check("seg 10001 数字量输入", segname(10001) == "数字量输入")
    check("seg 19999 数字量输入", segname(19999) == "数字量输入")
    check("seg 20000 无", mt.seg_of(20000) is None)
    check("seg 30001 模拟量输入", segname(30001) == "模拟量输入")
    check("seg 39999 模拟量输入", segname(39999) == "模拟量输入")
    check("seg 40000 无", mt.seg_of(40000) is None)
    check("seg 40001 保持 5 位", segname(40001) == "保持寄存器 5 位写法")
    check("seg 49999 保持 5 位", segname(49999) == "保持寄存器 5 位写法")
    check("seg 50000 无", mt.seg_of(50000) is None)
    check("seg 400001 保持 6 位", segname(400001) == "保持寄存器 6 位写法")
    check("seg 465535 保持 6 位", segname(465535) == "保持寄存器 6 位写法")
    check("seg 465536 无", mt.seg_of(465536) is None)
    check("seg 0 无", mt.seg_of(0) is None)
    check("seg 位段类型是 bit", segkind(1) == "bit")
    check("seg 字段类型是 word", segkind(40001) == "word")

    check("fc 读 Q 段 → 01", mt.derive_fc(0, 1, 5)[0] == 1)
    check("fc 读 I 段 → 02", mt.derive_fc(0, 10001, 5)[0] == 2)
    check("fc 读 V 段 → 03", mt.derive_fc(0, 40001, 10)[0] == 3)
    check("fc 读 AI 段 → 04", mt.derive_fc(0, 30001, 5)[0] == 4)
    check("fc 写 Q 段 Count=1 → 05", mt.derive_fc(1, 1, 1)[0] == 5)
    check("fc 写 Q 段 Count=8 → 15", mt.derive_fc(1, 1, 8)[0] == 15)
    check("fc 写 V 段 Count=1 → 06", mt.derive_fc(1, 40001, 1)[0] == 6)
    check("fc 写 V 段 Count=8 → 16", mt.derive_fc(1, 40001, 8)[0] == 16)
    check("fc 读 Q 段是 bit", mt.derive_fc(0, 1, 5)[1] == "bit")
    check("fc 读 V 段是 word", mt.derive_fc(0, 40001, 5)[1] == "word")
    check("fc 写 I 段推不出", mt.derive_fc(1, 10001, 1)[0] is None)
    check("fc 写 I 段说 02 只读", "只读" in mt.derive_fc(1, 10001, 1)[2])
    check("fc 写 AI 段推不出", mt.derive_fc(1, 30001, 1)[0] is None)
    check("fc 写 AI 段说 04 只读", "只读" in mt.derive_fc(1, 30001, 1)[2])
    check("fc RW=2 推不出", mt.derive_fc(2, 40001, 1)[0] is None)
    check("fc RW=2 说官方没定义", "没有定义" in mt.derive_fc(2, 40001, 1)[2])
    check("fc 参数不全推不出", mt.derive_fc(0, 40001, None)[0] is None)
    check("fc 参数不全有说明", "参数不全" in mt.derive_fc(0, 40001, None)[2])
    check("fc 地址不合法推不出", mt.derive_fc(0, 20000, 1)[0] is None)
    check("fc 地址不合法说「不落在」", "不落在" in mt.derive_fc(0, 20000, 1)[2])
    check("fc 6 位写法也读 03", mt.derive_fc(0, 400001, 10)[0] == 3)
    check("fc 6 位写法也写 16", mt.derive_fc(1, 400001, 10)[0] == 16)

    check("fc_area 03 是 V 区", mt.fc_area(3) == "V 区")
    check("fc_area 01 是 Q", "Q0.0" in mt.fc_area(1))
    check("fc_area 04 是 AIW", mt.fc_area(4) == "AIW")
    check("fc_area 99 空", mt.fc_area(99) == "")
    check("fc_desc 03", mt.fc_desc(3) == "读寄存器 字")
    check("fc_desc 16", mt.fc_desc(16) == "写寄存器 多个字")
    check("fc_desc 99 空", mt.fc_desc(99) == "")

    # ---- 3. MT0 认不出的东西 -------------------------------------------- #
    print("\n== 3. MT0 认不出 ==")
    f, _b = mt.check(load(tmp, line(role="SEND", name="角色写错", ip="1.1.1.1")))
    check("MT0 角色认不出", "MT0" in codes(f))
    check("MT0 角色报 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "MT0"))
    check("MT0 角色文案带原值", "SEND" in msgs(f, "MT0"))

    f, _b = mt.check(load(tmp, line(role="client", name="RW 错", ip="1.1.1.1",
                                   rw="x", addr=40001, count=1)))
    check("MT0 RW 认不出", "RW" in msgs(f, "MT0"))
    check("MT0 RW 认不出说「=0 读、=1 写」", "=0 读" in msgs(f, "MT0"))

    f, _b = mt.check(load(tmp, line(role="client", name="地址错", ip="1.1.1.1",
                                   rw=0, addr="abc", count=1)))
    check("MT0 地址认不出", "Modbus 地址" in msgs(f, "MT0"))

    f, _b = mt.check(load(tmp, line(role="client", name="数量错", ip="1.1.1.1",
                                   rw=0, addr=40001, count="")))
    check("MT0 Count 认不出", "Count" in msgs(f, "MT0"))

    f, _b = mt.check(load(tmp, line(role="client", name="IP 错", ip="999.1.1.1",
                                   rw=0, addr=40001, count=1)))
    check("MT0 IP 非法", "不是合法的 IPv4" in msgs(f, "MT0"))
    check("MT0 IP 非法是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "MT0"))

    f, _b = mt.check(load(tmp, line(role="client", name="没填 IP", ip="",
                                   rw=0, addr=40001, count=1)))
    check("MT0 没填 IP 是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "MT0"))
    check("MT0 没填 IP 文案", "没填服务器 IP" in msgs(f, "MT0"))

    # ---- 4. MT1 软件版本 ------------------------------------------------ #
    print("\n== 4. MT1 软件版本 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="老软件", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1, sw="V2.2")))
    check("MT1 V2.2 报错", "MT1" in codes(f))
    check("MT1 文案带 V2.2", "V2.2" in msgs(f, "MT1"))
    check("MT1 文案说 V2.4", "V2.4" in msgs(f, "MT1"))
    check("MT1 说「不是配置问题」", "不是配置问题" in msgs(f, "MT1"))

    f, _b = mt.check(load(tmp, line(role="client", name="2.3", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1, sw="2.3")))
    check("MT1 2.3 也报错", "MT1" in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="刚好 V2.4", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1, sw="V2.4")))
    check("MT1 V2.4 不报错", "MT1" not in codes(f))

    f, b = mt.check(load(tmp, line(role="client", name="无版本", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1)))
    check("没给版本算盲区", any("软件版本" in x for x in b))
    check("盲区里点明是软件版本", any("软件" in x and "不是一回事" in x for x in b))

    # ---- 5. MT2 Count 越界 ---------------------------------------------- #
    print("\n== 5. MT2 Count 越界 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="读超长", ip="1.1.1.1",
                                   rw=0, addr=40001, count=200)))
    check("MT2 200 字超 120", "MT2" in codes(f))
    check("MT2 文案带上限 120", "120 字" in msgs(f, "MT2"))
    check("MT2 文案给拆法", "拆成 2 次" in msgs(f, "MT2"))

    f, _b = mt.check(load(tmp, line(role="client", name="位超长", ip="1.1.1.1",
                                   rw=0, addr=1, count=2000)))
    check("MT2 2000 位超 1920", "MT2" in codes(f))
    check("MT2 位文案带上限 1920", "1920 位" in msgs(f, "MT2"))

    f, _b = mt.check(load(tmp, line(role="client", name="零", ip="1.1.1.1",
                                   rw=0, addr=40001, count=0)))
    check("MT2 Count=0 报错", "MT2" in codes(f))
    check("MT2 Count=0 说「没有意义」", "没有意义" in msgs(f, "MT2"))

    f, _b = mt.check(load(tmp, line(role="client", name="刚好 120", ip="1.1.1.1",
                                   rw=0, addr=40001, count=120)))
    check("MT2 120 字不报错", "MT2" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="刚好 1920", ip="1.1.1.1",
                                   rw=0, addr=1, count=1920)))
    check("MT2 1920 位不报错", "MT2" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="121 字", ip="1.1.1.1",
                                   rw=0, addr=40001, count=121)))
    check("MT2 121 字就报错", "MT2" in codes(f))

    # ---- 6. MT3 地址段 -------------------------------------------------- #
    print("\n== 6. MT3 地址段 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="地址错", ip="1.1.1.1",
                                   rw=0, addr=20000, count=5)))
    check("MT3 20000 不合法", "MT3" in codes(f))
    check("MT3 文案列四段", "000001-09999" in msgs(f, "MT3"))
    check("MT3 文案提醒两套写法", "5 位和 6 位" in msgs(f, "MT3"))

    f, _b = mt.check(load(tmp, line(role="client", name="50000", ip="1.1.1.1",
                                   rw=0, addr=50000, count=1)))
    check("MT3 50000 不合法", "MT3" in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="465536", ip="1.1.1.1",
                                   rw=0, addr=465536, count=1)))
    check("MT3 465536 超出 6 位上限", "MT3" in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="合法", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1)))
    check("MT3 40001 合法不报", "MT3" not in codes(f))

    # ---- 7. MT4 RW 与地址组合 ------------------------------------------- #
    print("\n== 7. MT4 组合推不出功能码 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="写输入段", ip="1.1.1.1",
                                   rw=1, addr=10001, count=1)))
    check("MT4 写 1xxxx 报错", "MT4" in codes(f))
    check("MT4 文案说只有四个写码", "05 / 06 / 15 / 16" in msgs(f, "MT4"))

    f, _b = mt.check(load(tmp, line(role="client", name="写模拟量", ip="1.1.1.1",
                                   rw=1, addr=30001, count=1)))
    check("MT4 写 3xxxx 报错", "MT4" in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="读输入段", ip="1.1.1.1",
                                   rw=0, addr=10001, count=1)))
    check("MT4 读 1xxxx 不报", "MT4" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="写输出段", ip="1.1.1.1",
                                   rw=1, addr=1, count=4)))
    check("MT4 写 0xxxx 不报", "MT4" not in codes(f))

    # ---- 8. MT5 Count=1 退化 -------------------------------------------- #
    print("\n== 8. MT5 Count=1 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="写一个字", ip="1.1.1.1",
                                   rw=1, addr=40001, count=1)))
    check("MT5 Count=1 写 06 提示", "MT5" in codes(f))
    check("MT5 是 INFO",
          all(x["severity"] == "INFO" for x in f if x["code"] == "MT5"))
    check("MT5 文案说会变 16", "变成 16" in msgs(f, "MT5"))

    f, _b = mt.check(load(tmp, line(role="client", name="写一个位", ip="1.1.1.1",
                                   rw=1, addr=1, count=1)))
    check("MT5 Count=1 写 05 提示", "MT5" in codes(f))
    check("MT5 文案说会变 15", "变成 15" in msgs(f, "MT5"))

    f, _b = mt.check(load(tmp, line(role="client", name="写多个", ip="1.1.1.1",
                                   rw=1, addr=40001, count=8)))
    check("MT5 Count>1 不提示", "MT5" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="读一个", ip="1.1.1.1",
                                   rw=0, addr=40001, count=1)))
    check("MT5 读 Count=1 不提示", "MT5" not in codes(f))

    # ---- 9. MT6 连接数 -------------------------------------------------- #
    print("\n== 9. MT6 连接数 ==")
    nine = [line(role="client", name=f"站{i}", ip=f"192.168.0.{i}", port=502,
                 rw=0, addr=40001, count=1, sw="V2.4", lib_vb="VB5000",
                 connect="是") for i in range(1, 10)]
    f, _b = mt.check(load(tmp, *nine))
    check("MT6 9 个 IP 报错", "MT6" in codes(f))
    check("MT6 文案说 8 个主动资源", "8 个主动连接资源" in msgs(f, "MT6"))
    check("MT6 文案提 IPAddr 或 IP_Port", "IPAddr" in msgs(f, "MT6"))

    eight = nine[:8]
    f, _b = mt.check(load(tmp, *eight))
    check("MT6 8 个 IP 不报错", "MT6" not in codes(f))

    same = [line(role="client", name=f"同站{i}", ip="192.168.0.9", port=502,
                 rw=0, addr=40001, count=1, sw="V2.4", lib_vb="VB5000",
                 connect="是") for i in range(20)]
    f, _b = mt.check(load(tmp, *same))
    check("MT6 同一 IP 20 条只算 1 个资源", "MT6" not in codes(f))

    twoport = [line(role="client", name=f"同 IP 双端口{i}", ip="192.168.0.9",
                    port=502 if i % 2 == 0 else 503, rw=0, addr=40001,
                    count=1, sw="V2.4", lib_vb="VB5000", connect="是")
               for i in range(18)]
    f, _b = mt.check(load(tmp, *twoport))
    check("MT6 同 IP 两个端口不超 8", "MT6" not in codes(f))

    # ---- 10. MT7 服务器上限与端口 --------------------------------------- #
    print("\n== 10. MT7 服务器上限与端口 ==")
    f, _b = mt.check(load(tmp, line(role="server", name="MaxIQ 越界", port=502,
                                   connect="是", max_iq=300, max_ai=56,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT7 MaxIQ 300 报错", "MT7" in codes(f))
    check("MT7 MaxIQ 文案给 0~256", "0~256" in msgs(f, "MT7"))

    f, _b = mt.check(load(tmp, line(role="server", name="MaxAI 越界", port=502,
                                   connect="是", max_iq=256, max_ai=60,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT7 MaxAI 60 报错", "MT7" in codes(f))
    check("MT7 MaxAI 文案给 0~56", "0~56" in msgs(f, "MT7"))

    f, _b = mt.check(load(tmp, line(role="server", name="MaxHold 负", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=-1, sw="V2.4", lib_vb="VB6000")))
    check("MT7 MaxHold 负数报错", "MT7" in codes(f))
    check("MT7 MaxHold 文案说「字数」", "字数" in msgs(f, "MT7"))

    f, _b = mt.check(load(tmp, line(role="server", name="端口 0", port=0,
                                   connect="是", max_iq=256, max_ai=56,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT7 端口 0 报错", "MT7" in codes(f))
    check("MT7 端口文案给 1~49151", "1~49151" in msgs(f, "MT7"))

    f, _b = mt.check(load(tmp, line(role="server", name="端口超", port=50000,
                                   connect="是", max_iq=256, max_ai=56,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT7 端口 50000 报错", "MT7" in codes(f))

    f, _b = mt.check(load(
        tmp,
        line(role="server", name="服务器A", port=502, connect="是",
             max_iq=256, max_ai=56, sw="V2.4", lib_vb="VB6000"),
        line(role="server", name="服务器B", port=502, connect="是",
             max_iq=256, max_ai=56, sw="V2.4", lib_vb="VB6000")))
    check("MT7 两个服务器同端口报错", "MT7" in codes(f))
    check("MT7 同端口文案点出两条", "服务器A" in msgs(f, "MT7"))

    f, _b = mt.check(load(
        tmp,
        line(role="server", name="服务器A", port=502, connect="是",
             max_iq=256, max_ai=56, sw="V2.4", lib_vb="VB6000"),
        line(role="server", name="服务器B", port=503, connect="是",
             max_iq=256, max_ai=56, sw="V2.4", lib_vb="VB6000")))
    check("MT7 不同端口不报", "MT7" not in codes(f))

    # ---- 11. MT8 =0 是禁用 ---------------------------------------------- #
    print("\n== 11. MT8 =0 是禁用 ==")
    f, _b = mt.check(load(tmp, line(role="server", name="MaxIQ=0", port=502,
                                   connect="是", max_iq=0, max_ai=56,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT8 MaxIQ=0 报错", "MT8" in codes(f))
    check("MT8 MaxIQ=0 是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "MT8"))
    check("MT8 文案说「禁用」", "禁用" in msgs(f, "MT8"))
    check("MT8 文案带官方原话", "所有读取和写入" in msgs(f, "MT8"))
    check("MT8 MaxIQ=0 不算 MT7 越界", "MT7" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="server", name="MaxAI=0", port=502,
                                   connect="是", max_iq=256, max_ai=0,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT8 MaxAI=0 报", "MT8" in codes(f))
    check("MT8 MaxAI=0 是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "MT8"))
    check("MT8 MaxAI=0 提 CR40/CR60", "CR40" in msgs(f, "MT8"))

    f, _b = mt.check(load(tmp, line(role="server", name="正常", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT8 正常值不报", "MT8" not in codes(f))

    # ---- 12. MT9 HoldStart + MaxHold×2 ---------------------------------- #
    print("\n== 12. MT9 V 区终点 ==")
    f, _b = mt.check(load(tmp, line(role="server", name="超 V 区", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=100, hold_start="VB8100",
                                   sw="V2.4", lib_vb="VB6000")), v_size=8192)
    check("MT9 超 V 区报错", "MT9" in codes(f))
    check("MT9 文案给终点 VB8299", "VB8299" in msgs(f, "MT9"))
    check("MT9 文案给 VB0~VB8191", "VB0~VB8191" in msgs(f, "MT9"))

    f, _b = mt.check(load(tmp, line(role="server", name="正好放满", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=50, hold_start="VB8092",
                                   sw="V2.4", lib_vb="VB6000")), v_size=8192)
    check("MT9 终点正好 VB8191 不报", "MT9" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="server", name="终点正好 8192", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=50, hold_start="VB8093",
                                   sw="V2.4", lib_vb="VB6000")), v_size=8192)
    check("MT9 终点正好 VB8192 报错（差一不能漏）", "MT9" in codes(f))

    f, _b = mt.check(load(tmp, line(role="server", name="多一字节", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=50, hold_start="VB8094",
                                   sw="V2.4", lib_vb="VB6000")), v_size=8192)
    check("MT9 终点 VB8193 报错", "MT9" in codes(f))

    f, b = mt.check(load(tmp, line(role="server", name="没给 V 区", port=502,
                                   connect="是", max_iq=256, max_ai=56,
                                   max_hold=10, hold_start="VB4000",
                                   sw="V2.4", lib_vb="VB6000")))
    check("MT9 没给 --v-size 算盲区", any("V 区大小" in x for x in b))
    check("MT9 没给 --v-size 不误报", "MT9" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="server", name="MaxHold=0", port=502,
                                    connect="是", max_iq=256, max_ai=56,
                                    max_hold=0, hold_start="VB8100",
                                    sw="V2.4", lib_vb="VB6000")), v_size=8192)
    check("MT9 MaxHold=0 不判", "MT9" not in codes(f))

    # ---- 13. MT10 库存储区（三种语义） ---------------------------------- #
    print("\n== 13. MT10 库存储区 ==")
    f, _b = mt.check(load(
        tmp,
        line(role="client", name="客户端A", ip="1.1.1.1", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000"),
        line(role="client", name="客户端B", ip="1.1.1.2", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB6000")))
    check("MT10 同角色两个起始地址报错", "MT10" in codes(f))
    check("MT10 文案说「只有一份」", "只有一份" in msgs(f, "MT10"))
    check("MT10 文案给 638", "638" in msgs(f, "MT10"))

    f, _b = mt.check(load(
        tmp,
        line(role="client", name="客户端", ip="1.1.1.1", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000"),
        line(role="server", name="服务器", port=502, connect="是", max_iq=256,
             max_ai=56, sw="V2.4", lib_vb="VB5600")))
    check("MT10 客户端段与服务器段重叠报错", "MT10" in codes(f))
    check("MT10 重叠文案给两段", "VB5000~VB5637" in msgs(f, "MT10"))
    check("MT10 重叠文案给 1083", "1083" in msgs(f, "MT10"))
    check("MT10 重叠文案点出三种语义", "三种语义" in msgs(f, "MT10"))

    f, _b = mt.check(load(
        tmp,
        line(role="client", name="客户端", ip="1.1.1.1", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000"),
        line(role="server", name="服务器", port=502, connect="是", max_iq=256,
             max_ai=56, sw="V2.4", lib_vb="VB6000")))
    check("MT10 两段不重叠不报", "MT10" not in codes(f))

    f, _b = mt.check(load(
        tmp,
        line(role="client", name="客户端A", ip="1.1.1.1", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000"),
        line(role="client", name="客户端B", ip="1.1.1.2", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000")))
    check("MT10 同角色同起始地址不报（组内不判）", "MT10" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="客户端", ip="1.1.1.1",
                                    port=502, rw=0, addr=40001, count=1,
                                    sw="V2.4", connect="是",
                                    lib_vb="VB5000")),
                     used=mt.parse_used("VB5500-5600"))
    check("MT10 与已用 V 区重叠报错", "MT10" in codes(f))
    check("MT10 文案引官方原话", "推荐手动输入" in msgs(f, "MT10"))

    f, _b = mt.check(load(
        tmp,
        line(role="client", name="客户端A", ip="1.1.1.1", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000"),
        line(role="client", name="客户端B", ip="1.1.1.2", port=502, rw=0,
             addr=40001, count=1, sw="V2.4", connect="是", lib_vb="VB5000")),
        used=mt.parse_used("VB5500-5600"))
    hits = [x for x in f if x["code"] == "MT10" and "落在程序已占用" in x["text"]]
    check("MT10 同址多行只报一次（去重）", len(hits) == 1, f"实际 {len(hits)}")

    f, _b = mt.check(load(tmp, line(role="client", name="客户端", ip="1.1.1.1",
                                    port=502, rw=0, addr=40001, count=1,
                                    sw="V2.4", connect="是",
                                    lib_vb="VB5000")),
                     used=mt.parse_used("VB100-200"))
    check("MT10 与已用 V 区不重叠不报", "MT10" not in codes(f))

    f, b = mt.check(load(tmp, line(role="client", name="没填库区", ip="1.1.1.1",
                                   port=502, rw=0, addr=40001, count=1,
                                   sw="V2.4", connect="是")))
    check("没填库存储区算盲区", any("库存储区" in x for x in b))
    check("盲区里点明 638 与 445",
          any("638" in x and "445" in x for x in b))

    # ---- 14. MT11 Connect=0 --------------------------------------------- #
    print("\n== 14. MT11 Connect=0 ==")
    f, _b = mt.check(load(tmp, line(role="client", name="断开连接",
                                    ip="1.1.1.1", port=502, req="是",
                                    connect="否", rw=0, addr=40001, count=1,
                                    sw="V2.4", lib_vb="VB5000")))
    check("MT11 Connect=0 且 Req=1 报警", "MT11" in codes(f))
    check("MT11 是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "MT11"))
    check("MT11 引官方原话", "忽略 Req 的任何请求" in msgs(f, "MT11"))
    check("MT11 说不是网络问题", "不是网络问题" in msgs(f, "MT11"))

    f, _b = mt.check(load(tmp, line(role="client", name="正常连接",
                                    ip="1.1.1.1", port=502, req="是",
                                    connect="是", rw=0, addr=40001, count=1,
                                    sw="V2.4", lib_vb="VB5000")))
    check("MT11 Connect=1 不报", "MT11" not in codes(f))

    f, _b = mt.check(load(tmp, line(role="client", name="断开且不请求",
                                    ip="1.1.1.1", port=502, req="否",
                                    connect="否", rw=0, addr=40001, count=1,
                                    sw="V2.4", lib_vb="VB5000")))
    check("MT11 Connect=0 但 Req=0 不报", "MT11" not in codes(f))

    f, b = mt.check(load(tmp, line(role="client", name="没填 Connect",
                                   ip="1.1.1.1", port=502, rw=0, addr=40001,
                                   count=1, sw="V2.4", lib_vb="VB5000")))
    check("没填 Connect 算盲区", any("Connect" in x for x in b))

    # ---- 15. 盲区 ------------------------------------------------------- #
    print("\n== 15. 盲区 ==")
    f, b = mt.check(load(tmp, line(role="server", name="服务器没上限",
                                   port=502, connect="是", sw="V2.4",
                                   lib_vb="VB6000")))
    check("服务器没填三个上限算盲区",
          any("MaxIQ / MaxAI / MaxHold" in x for x in b))

    # ---- 16. BOUNDARY --------------------------------------------------- #
    print("\n== 16. BOUNDARY ==")
    check("BOUNDARY 有 11 条以上", len(mt.BOUNDARY) >= 11)
    check("BOUNDARY 里没有裸「盲区」二字",
          all("盲区" not in x for x in mt.BOUNDARY))
    check("BOUNDARY 里没有 markdown 粗体",
          all("**" not in x for x in mt.BOUNDARY))
    joined = "\n".join(mt.BOUNDARY)
    check("BOUNDARY 说明不连设备", "不连设备" in joined)
    check("BOUNDARY 说明没有功能码参数", "没有功能码参数" in joined)
    check("BOUNDARY 说明三种语义", "三种语义" in joined)
    check("BOUNDARY 说明 Error 无码表", "没有给错误码表" in joined)
    check("BOUNDARY 说明 IP_Port 标 BYTE 矛盾", "IP_Port" in joined)
    check("BOUNDARY 说明 AIW0-AIW1100 矛盾", "AIW0-AIW1100" in joined)
    check("BOUNDARY 说明 V2.4 是软件版本", "软件版本" in joined)
    check("BOUNDARY 说明 DataPtr 不判", "DataPtr" in joined)
    check("BOUNDARY 说明连接池归 conn_budget", "conn_budget" in joined)

    # ---- 17. 干净表退 0 -------------------------------------------------- #
    print("\n== 17. 干净表退 0 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n" + line(**CLIENT) + "\n"
                     + line(**SERVER) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(clean), "--v-size", "8KB",
                   "--used", "VB100-200"])
    check("干净表退 0", rc == 0, f"实际 {rc}")
    check("干净表说没查出问题", "没查出问题" in out)
    check("干净表不出现盲区小节", "不是通过" not in out)
    check("干净表仍渲染边界", "边界（永远成立，不算盲区）" in out)
    check("干净表给出功能码 03", "FC 03" in out)
    check("干净表不因 BOUNDARY 退 2", rc != 2)

    rc, out = run(["check", str(clean)])
    check("干净表但不给 --v-size 退 2", rc == 2, f"实际 {rc}")
    check("不给 --v-size 时列出盲区", "盲区 1 条" in out)

    rc, out = run(["check", str(clean), "--v-size", "8192"])
    check("--v-size 纯数字也认", rc == 0, f"实际 {rc}")

    # 只有客户端、没有服务器时不该被服务器盲区拖成 2
    only_client = tmp / "only_client.csv"
    only_client.write_text(HEADER + "\n" + line(**CLIENT) + "\n",
                           encoding="utf-8-sig")
    rc, out = run(["check", str(only_client)])
    check("只有客户端时退 0", rc == 0, f"实际 {rc}")

    # 有 ERROR 就退 1
    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n"
                   + line(**{**CLIENT, "count": 200}) + "\n",
                   encoding="utf-8-sig")
    rc, out = run(["check", str(bad)])
    check("有 ERROR 退 1", rc == 1, f"实际 {rc}")
    check("退 1 时仍打印问题", "问题 1 条" in out or "问题 2 条" in out)

    # ---- 18. 退出码 3 ---------------------------------------------------- #
    print("\n== 18. 退出码 3 ==")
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
    check("空 CSV 说连表头都没有", "表头" in err)

    norole = tmp / "norole.csv"
    norole.write_text("名称,数量\n甲,1\n", encoding="utf-8-sig")
    rc, _o, err = run_both(["check", str(norole)])
    check("缺角色列退 3", rc == 3)
    check("缺角色列说要有「角色」", "角色" in err)

    # ---- 19. demo ------------------------------------------------------- #
    print("\n== 19. demo ==")
    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    rows = [x for x in out.strip().split("\n") if x]
    check("demo 有 20 行（表头 + 19 条）", len(rows) == 20, f"实际 {len(rows)}")
    check("demo 表头有「角色」", rows[0].startswith("角色"))
    check("demo 表头有「库存储区」", "库存储区" in rows[0])
    demo_path = tmp / "demo.csv"
    demo_path.write_text(out, encoding="utf-8-sig")
    drows, derr = mt.load_rows(demo_path)
    check("demo 能被 load_rows 读回", not derr and len(drows) == 19,
          f"err={derr} n={len(drows)}")

    rc, out = run(["check", str(demo_path), "--v-size", "8KB",
                   "--used", "VB100-200"])
    check("demo 表退 1（有错才正常）", rc == 1, f"实际 {rc}")

    rc, out = run(["check", str(demo_path), "--v-size", "8KB",
                   "--used", "VB100-200", "--json"])
    data = json.loads(out)
    dcodes = {x["code"] for x in data["findings"]}
    SEEN.update(dcodes)
    missing = [c for c in mt.CHECK_CODES if c not in dcodes]
    check(f"demo 覆盖 MT0–MT11 全部 12 个码（缺 {missing}）", not missing)
    check("demo 的 JSON 带 boundary", "boundary" in data)
    check("demo 的 JSON 带 codes", len(data["codes"]) == 12)

    # ---- 20. fc 子命令 --------------------------------------------------- #
    print("\n== 20. fc 子命令 ==")
    rc, out = run(["fc", "--rw", "0", "--addr", "40001", "--count", "10"])
    check("fc 退 0", rc == 0)
    check("fc 算出 03", "功能码 03" in out)
    check("fc 给出数据类型字", "字" in out)
    check("fc 给出 CPU 地址 V 区", "V 区" in out)
    check("fc 给出 Count 上限 120", "120 字" in out)

    rc, out = run(["fc", "--rw", "1", "--addr", "1", "--count", "1"])
    check("fc 算出 05", "功能码 05" in out)
    check("fc Count=1 提示会变 15", "会变成 15" in out)

    rc, out = run(["fc", "--rw", "1", "--addr", "1", "--count", "8"])
    check("fc 算出 15", "功能码 15" in out)
    check("fc 15 不再提示换码", "会变成" not in out)

    rc, out = run(["fc", "--rw", "1", "--addr", "10001", "--count", "1"])
    check("fc 写 1xxxx 推不出", "推不出功能码" in out)
    check("fc 写 1xxxx 说只读", "只读" in out)

    rc, out = run(["fc", "--rw", "1", "--addr", "40001", "--count", "200"])
    check("fc 200 字超上限", "超上限" in out)
    check("fc 200 字给拆法", "拆成 2 次" in out)

    rc, out = run(["fc"])
    check("fc 无参数推不出", "参数不全" in out)

    # ---- 21. map 子命令 -------------------------------------------------- #
    print("\n== 21. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    for kw in ("638", "445", "2849", "2969", "1920", "120", "256", "56",
               "V2.4", "MBUS_CLIENT", "MBUS_SERVER", "MT0", "MT11",
               "在通信指令填写参数中没有直接填写功能码",
               "忽略 Req 的任何请求", "禁用对输入和输出的",
               "三种语义", "组内不判、跨组判", "official", "inferred",
               "工具分工", "IP_Port", "AIW0-AIW1100"):
        check(f"map 含「{kw}」", kw in out)
    check("map 有盲区小节", "盲区" in out)
    check("map 列了 12 条 MT", all(f"MT{i}" in out for i in range(12)))
    check("map 说观察项为空", "observed   无" in out or "observed" in out)

    # ---- 22. 文档与代码一致 ---------------------------------------------- #
    print("\n== 22. 文档与代码一致 ==")
    for c in mt.CHECK_CODES:
        check(f"文档里有 {c}", c in DOC)
        check(f"源码里有 {c}", c in SRC)
    for num in ("638", "445", "2849", "2969", "1920", "120", "256", "56"):
        check(f"文档写明 {num}", num in DOC)
    check("文档写明 V2.4", "V2.4" in DOC)
    check("文档写明三种语义", "三种语义" in DOC)
    check("文档写明 1083", "1083" in DOC)
    check("文档写明「推荐手动输入」", "推荐手动输入" in DOC)
    check("文档写明 AIW0-AIW1100", "AIW0-AIW1100" in DOC)
    check("文档写明 IP_Port 矛盾", "IP_Port" in DOC)
    check("文档有来源分级", "official" in DOC and "inferred" in DOC)
    check("文档有盲区小节", "盲区" in DOC)
    check("文档有工具分工", "工具分工" in DOC)
    check("文档写了退出码 2 不是通过", "不是通过" in DOC)
    check("文档长度像话", len(DOC) > 6000, f"{len(DOC)} 字符")

    # ---- 汇总 ----------------------------------------------------------- #
    missing = [c for c in mt.CHECK_CODES if c not in SEEN]
    check(f"每个 MT 代码都被至少一个用例触发过（缺 {missing}）", not missing)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
