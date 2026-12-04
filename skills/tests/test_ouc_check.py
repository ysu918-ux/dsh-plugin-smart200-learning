#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_ouc_check.py —— 开放式用户通信（OUC）参数核对回归（纯离线）。

钉八类事：

1. **官方硬数字**：库 50 字节、单次 1024 字节、ConnID 0~65534、端口 1~49151、
   保留端口九个 + 34962~34964、TSAP 不少于 3 个字符、固件 V2.2 门槛。
2. **三种协议参数不一样**：`UDP_CONNECT` 只有 EN/Req/ConnID/LocPort，
   **没有 Active、没有 RemPort、没有 TSAP**——照抄 TCP 必多出两个不存在的参数。
3. **主动被动是参数互斥**：主动 `RemPort` 不能为 0、被动 `RemPort` 必须为 0。
4. **1024 是单次上限**：DataLen / MaxLen 越界要报，`MaxLen < DataLen` 只报 WARN。
5. **指针必须是「& + I/Q/M/V + 宽度 + 偏移」**：`VB5000` 缺 &、`&LB0` 区不对。
6. **库区只有一份**：多行填同一地址是**正常的**（不能按两两重叠报），
   填多个不同地址才是错——这条最容易照搬 `motion_check` 的语义搞错。
7. **主程序与中断例程不可同时调用**（官方原话）。
8. **干净表退 0**：永远成立的边界说明**不算盲区**（第八次钉这条）。

跑法：python tests/test_ouc_check.py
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
import ipaddress
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ouc_check as oc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "ouc-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "ouc_check.py").read_text(encoding="utf-8")

COLS = ["连接ID", "协议", "主动", "伙伴IP", "远程端口", "本地端口",
        "远程TSAP", "本地TSAP", "接收最大字节", "发送字节", "数据指针",
        "调用位置", "库存储区", "库存储区大小", "固件"]
HEADER = ",".join(COLS)
KEY = {"conn_id": "连接ID", "proto": "协议", "active": "主动", "ip": "伙伴IP",
       "rem_port": "远程端口", "loc_port": "本地端口", "rem_tsap": "远程TSAP",
       "loc_tsap": "本地TSAP", "max_len": "接收最大字节", "data_len": "发送字节",
       "ptr": "数据指针", "call_site": "调用位置", "lib_vb": "库存储区",
       "lib_size": "库存储区大小", "fw": "固件"}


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
    data, err = oc.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = oc.main(argv)
    return rc, buf.getvalue()


def run_both(argv: list[str]) -> tuple[int, str, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = oc.main(argv)
    return rc, o.getvalue(), e.getvalue()


# 一条完全合法的主动 TCP 连接
GOOD = dict(conn_id=1, proto="TCP", active="是", ip="192.168.0.101",
            rem_port=2000, loc_port=2001, max_len=100, data_len=100,
            ptr="&VB100", call_site="主程序", lib_vb="VB3000", lib_size=50,
            fw="V2.2")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ouctest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 1", oc.parse_int("1") == 1)
    check("parse_int ConnID=1", oc.parse_int("ConnID=1") == 1)
    check("parse_int #1", oc.parse_int("#1") == 1)
    check("parse_int 1.0", oc.parse_int("1.0") == 1)
    check("parse_int 空", oc.parse_int("") is None)
    check("parse_int 字母", oc.parse_int("abc") is None)

    check("parse_proto TCP", oc.parse_proto("TCP") == oc.PROTO_TCP)
    check("parse_proto tcp 小写", oc.parse_proto("tcp") == oc.PROTO_TCP)
    check("parse_proto ISO-on-TCP", oc.parse_proto("ISO-on-TCP") == oc.PROTO_ISO)
    check("parse_proto ISO_ON_TCP", oc.parse_proto("ISO_ON_TCP") == oc.PROTO_ISO)
    check("parse_proto UDP", oc.parse_proto("UDP") == oc.PROTO_UDP)
    check("parse_proto 认不出", oc.parse_proto("MODBUS") is None)

    check("parse_active 是", oc.parse_active("是") is True)
    check("parse_active 主动", oc.parse_active("主动") is True)
    check("parse_active 客户端", oc.parse_active("客户端") is True)
    check("parse_active 否", oc.parse_active("否") is False)
    check("parse_active 服务端", oc.parse_active("服务端") is False)
    check("parse_active 认不出", oc.parse_active("也许") is None)

    check("parse_call 主程序", oc.parse_call("主程序") == oc.CALL_MAIN)
    check("parse_call 中断", oc.parse_call("中断") == oc.CALL_INT)
    check("parse_call 两者", oc.parse_call("两者") == oc.CALL_BOTH)
    check("parse_call 认不出", oc.parse_call("别处") is None)

    check("parse_ip 正常", oc.parse_ip("192.168.0.101") == ipaddress.IPv4Address("192.168.0.101"))
    check("parse_ip 写 0 当 0.0.0.0", oc.parse_ip("0") == ipaddress.IPv4Address("0.0.0.0"))
    check("parse_ip 0.0.0.0", oc.parse_ip("0.0.0.0") == ipaddress.IPv4Address("0.0.0.0"))
    check("parse_ip 非法", oc.parse_ip("192.168.0") is None)
    check("parse_ip 空", oc.parse_ip("") is None)

    check("parse_vb VB3000", oc.parse_vb("VB3000") == 3000)
    check("parse_vb 3000", oc.parse_vb("3000") == 3000)
    check("parse_vb 空", oc.parse_vb("") is None)

    check("parse_fw V2.2", oc.parse_fw("V2.2") == (2, 2))
    check("parse_fw 2.2", oc.parse_fw("2.2") == (2, 2))
    check("parse_fw V3", oc.parse_fw("V3") == (3, 0))
    check("parse_fw 空", oc.parse_fw("") is None)

    check("parse_used VB0-100", oc.parse_used("VB0-100") == [(0, 100)])
    check("parse_used 多个", oc.parse_used("VB0-100,VB200-300") == [(0, 100), (200, 300)])
    check("parse_used 空", oc.parse_used("") == [])

    # ---- 2. 指针 ------------------------------------------------------ #
    print("\n== 2. 指针 ==")
    check("&VB100 合法", oc.ptr_problem("&VB100") == "")
    check("&IB0 合法", oc.ptr_problem("&IB0") == "")
    check("&QB0 合法", oc.ptr_problem("&QB0") == "")
    check("&MB0 合法", oc.ptr_problem("&MB0") == "")
    check("&VW100 也放行（宽度不限）", oc.ptr_problem("&VW100") == "")
    check("空不报", oc.ptr_problem("") == "")
    check("VB100 缺 & 要报", "没带 &" in oc.ptr_problem("VB100"))
    check("&LB0 区不对要报", "L 区" in oc.ptr_problem("&LB0"))
    check("&AC1 不合法", oc.ptr_problem("&AC1") != "")
    check("&V100 缺宽度要报", "宽度字母" in oc.ptr_problem("&V100"))

    # ---- 3. 端口 ------------------------------------------------------ #
    print("\n== 3. 端口 ==")
    check("1 号端口合法", oc._port_problem(1) == "")
    check("49151 合法", oc._port_problem(49151) == "")
    check("0 越界", "超出" in oc._port_problem(0))
    check("49152 越界", "超出" in oc._port_problem(49152))
    check("102 是保留端口", "点名不能用" in oc._port_problem(102))
    check("80 是保留端口", "点名不能用" in oc._port_problem(80))
    check("34962 是保留端口", "点名不能用" in oc._port_problem(34962))
    check("34964 是保留端口", "点名不能用" in oc._port_problem(34964))
    check("34965 不是保留端口", oc._port_problem(34965) == "")
    check("2000 不保留", oc._port_problem(2000) == "")

    # ---- 4. OC0 认不出 ------------------------------------------------- #
    print("\n== 4. OC0 认不出 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "proto": "MODBUS"})))
    check("OC0 协议认不出", "OC0" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "active": "也许"})))
    check("OC0 主动被动认不出", "OC0" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "conn_id": "abc"})))
    check("OC0 连接ID认不出", "OC0" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ip": "192.168.0"})))
    check("OC0 IP 认不出", "OC0" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "data_len": "一百"})))
    check("OC0 发送字节认不出", "OC0" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "call_site": "别处"})))
    check("OC0 调用位置认不出（WARN）", "OC0" in codes(f))

    # ---- 5. OC1 连接 ID ----------------------------------------------- #
    print("\n== 5. OC1 连接 ID ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "conn_id": 65535})))
    check("OC1 65535 越界", "OC1" in codes(f))
    check("OC1 文案写 0~65534", "0~65534" in msgs(f, "OC1"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "conn_id": 65534})))
    check("OC1 65534 合法", "OC1" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "conn_id": 0})))
    check("OC1 0 合法", "OC1" not in codes(f))
    f, _b = oc.check(load(tmp, line(**GOOD),
                         line(**{**GOOD, "ip": "192.168.0.102", "loc_port": 2002})))
    check("OC1 同一 ID 两行要报", "OC1" in codes(f))
    check("OC1 文案说后建顶掉先建", "顶掉" in msgs(f, "OC1"))

    # ---- 6. OC2 端口 -------------------------------------------------- #
    print("\n== 6. OC2 端口 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "loc_port": 102})))
    check("OC2 本地端口命中保留", "OC2" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "rem_port": 80})))
    check("OC2 远程端口命中保留", "OC2" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "loc_port": 70000})))
    check("OC2 本地端口越界", "OC2" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "loc_port": 1200})))
    check("OC2 不在建议区间只报 WARN", "OC2" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "loc_port": 2500})))
    check("OC2 2000~5000 内不报", "OC2" not in codes(f))

    # 被动连接的本地端口必须唯一
    pas = {**GOOD, "active": "否", "ip": "0", "rem_port": 0, "loc_port": 2000}
    f, _b = oc.check(load(tmp, line(**pas),
                          line(**{**pas, "conn_id": 2})))
    check("OC2 两条被动连接同一本地端口要报", "OC2" in codes(f))
    check("OC2 引官方原话「必须唯一」", "必须唯一" in msgs(f, "OC2"))
    f, _b = oc.check(load(tmp, line(**pas),
                          line(**{**pas, "conn_id": 2, "loc_port": 2001})))
    check("OC2 两条被动连接不同端口不报", "OC2" not in codes(f))

    # ---- 7. OC3 TSAP -------------------------------------------------- #
    print("\n== 7. OC3 TSAP ==")
    iso = {**GOOD, "proto": "ISO", "rem_port": "", "rem_tsap": "03.02",
           "loc_tsap": "03.01"}
    f, _b = oc.check(load(tmp, line(**iso)))
    check("OC3 正常 ISO 不报", "OC3" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**iso, "rem_tsap": "10"})))
    check("OC3 TSAP 只有两字符要报", "OC3" in codes(f))
    check("OC3 文案写不少于 3 个字符", "不能少于 3 个字符" in msgs(f, "OC3"))
    f, _b = oc.check(load(tmp, line(**{**iso, "rem_tsap": "100"})))
    check("OC3 三字符刚好合法", "OC3" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**iso, "loc_tsap": ""})))
    check("OC3 缺本地 TSAP 只报 WARN", "OC3" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "rem_tsap": "03.02"})))
    check("OC3 TCP 填了 TSAP 要报", "OC3" in codes(f))
    check("OC3 文案说 TSAP 是 ISO 专用", "ISO-on-TCP 专用" in msgs(f, "OC3"))

    # ---- 8. OC4 长度 -------------------------------------------------- #
    print("\n== 8. OC4 长度 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "data_len": 1025})))
    check("OC4 DataLen 1025 越界", "OC4" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "data_len": 1024, "max_len": 1024})))
    check("OC4 1024 刚好合法", "OC4" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "data_len": 0})))
    check("OC4 DataLen 0 越界", "OC4" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "max_len": 2000})))
    check("OC4 MaxLen 2000 越界", "OC4" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "max_len": 50, "data_len": 100})))
    check("OC4 MaxLen < DataLen 只报 WARN", "OC4" in codes(f))
    check("OC4 截短文案提「截短」", "截短" in msgs(f, "OC4"))
    check("OC4 截短那条是 WARN",
          all(x["severity"] == "WARN" for x in f if x["code"] == "OC4"))
    f2, _b = oc.check(load(tmp, line(**{**GOOD, "max_len": 2000})))
    check("OC4 越界那条是 ERROR",
          all(x["severity"] == "ERROR" for x in f2 if x["code"] == "OC4"))

    # ---- 9. OC5 指针 -------------------------------------------------- #
    print("\n== 9. OC5 指针 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ptr": "VB100"})))
    check("OC5 缺 & 要报", "OC5" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ptr": "&LB0"})))
    check("OC5 指向 L 区要报", "OC5" in codes(f))
    check("OC5 文案说 L 区存得下但指不到", "指不到 L 区" in msgs(f, "OC5"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ptr": "&IB0"})))
    check("OC5 &IB0 合法", "OC5" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ptr": ""})))
    check("OC5 不给指针不报", "OC5" not in codes(f))

    # ---- 10. OC6 库存储区 --------------------------------------------- #
    print("\n== 10. OC6 库存储区 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "lib_size": 20})))
    check("OC6 只给 20 字节要报", "OC6" in codes(f))
    check("OC6 文案写 50 个字节", "50 个字节" in msgs(f, "OC6"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "lib_size": 50})))
    check("OC6 给 50 字节合法", "OC6" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "lib_size": ""})))
    check("OC6 不给大小按 50 算", "OC6" not in codes(f))

    # 关键：多行填同一个库区是正常的
    f, _b = oc.check(load(tmp, line(**GOOD),
                          line(**{**GOOD, "conn_id": 2, "ip": "192.168.0.102",
                                  "loc_port": 2002}),
                          line(**{**GOOD, "conn_id": 3, "ip": "192.168.0.103",
                                  "loc_port": 2003})))
    check("OC6 三行填同一库区**不报**（库只有一份）", "OC6" not in codes(f),
          msgs(f, "OC6"))
    f, _b = oc.check(load(tmp, line(**GOOD),
                          line(**{**GOOD, "conn_id": 2, "ip": "192.168.0.102",
                                  "loc_port": 2002, "lib_vb": "VB4000"})))
    check("OC6 填两个不同库区要报", "OC6" in codes(f))
    check("OC6 文案说库只有一份", "只有**一份**" in msgs(f, "OC6"))

    f, _b = oc.check(load(tmp, line(**GOOD)), [(3000, 3100)])
    check("OC6 与 --used 重叠要报", "OC6" in codes(f))
    f, _b = oc.check(load(tmp, line(**GOOD)), [(4000, 4100)])
    check("OC6 与 --used 不重叠不报", "OC6" not in codes(f))

    # ---- 11. OC7 调用位置 --------------------------------------------- #
    print("\n== 11. OC7 调用位置 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "call_site": "主程序"}),
                          line(**{**GOOD, "conn_id": 2, "ip": "192.168.0.102",
                                  "loc_port": 2002, "call_site": "中断"})))
    check("OC7 主程序 + 中断同时调要报", "OC7" in codes(f))
    check("OC7 引官方原话「不可同时」", "不可同时" in msgs(f, "OC7"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "call_site": "两者"})))
    check("OC7 直接写「两者」也报", "OC7" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "call_site": "主程序"}),
                          line(**{**GOOD, "conn_id": 2, "ip": "192.168.0.102",
                                  "loc_port": 2002, "call_site": "主程序"})))
    check("OC7 都在主程序不报", "OC7" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "call_site": "中断"})))
    check("OC7 只在中断调不报", "OC7" not in codes(f))

    # ---- 12. OC8 版本门槛 --------------------------------------------- #
    print("\n== 12. OC8 版本门槛 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "fw": "V2.1"})))
    check("OC8 V2.1 要报", "OC8" in codes(f))
    check("OC8 文案写 V2.2", "V2.2" in msgs(f, "OC8"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "fw": "V2.2"})))
    check("OC8 V2.2 合法", "OC8" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "fw": "V3.0"})))
    check("OC8 V3.0 合法", "OC8" not in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "fw": "V1.0"})))
    check("OC8 V1.0 要报", "OC8" in codes(f))

    # ---- 13. OC9 UDP 填了它没有的参数 --------------------------------- #
    print("\n== 13. OC9 UDP ==")
    udp = {**GOOD, "proto": "UDP", "active": "", "rem_port": "", "rem_tsap": "",
           "loc_tsap": "", "ip": "192.168.0.103"}
    f, _b = oc.check(load(tmp, line(**udp)))
    check("OC9 干净 UDP 不报", "OC9" not in codes(f), msgs(f, "OC9"))
    f, _b = oc.check(load(tmp, line(**{**udp, "active": "是"})))
    check("OC9 UDP 填主动要报", "OC9" in codes(f))
    check("OC9 文案列 UDP_CONNECT 的四个参数",
          all(p in msgs(f, "OC9") for p in ("EN", "Req", "ConnID", "LocPort")))
    f, _b = oc.check(load(tmp, line(**{**udp, "rem_port": 2001})))
    check("OC9 UDP 填远程端口要报", "OC9" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**udp, "rem_tsap": "03.02"})))
    check("OC9 UDP 填 TSAP 要报", "OC9" in codes(f))
    check("OC9 文案说 UDP 没有 Active", "没有 Active" in msgs(f, "OC9"))

    # UDP 连接数超 8
    rows = [line(**{**udp, "conn_id": i, "loc_port": 3000 + i}) for i in range(9)]
    f, _b = oc.check(load(tmp, *rows))
    check("OC9 UDP 连接 9 条要报", "OC9" in codes(f))
    check("OC9 文案引「UDP 只能算作被动连接」",
          "只能算作被动连接" in msgs(f, "OC9"))
    rows = [line(**{**udp, "conn_id": i, "loc_port": 3000 + i}) for i in range(8)]
    f, _b = oc.check(load(tmp, *rows))
    check("OC9 UDP 连接 8 条合法", "OC9" not in codes(f))

    # ---- 14. OC10 主动被动互斥 ---------------------------------------- #
    print("\n== 14. OC10 主动被动互斥 ==")
    f, _b = oc.check(load(tmp, line(**{**GOOD, "rem_port": 0})))
    check("OC10 主动远程端口填 0 要报", "OC10" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "ip": "0"})))
    check("OC10 主动伙伴 IP 填 0 要报", "OC10" in codes(f))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "active": "否", "ip": "0",
                                       "rem_port": 502, "loc_port": 2000})))
    check("OC10 被动远程端口非 0 要报", "OC10" in codes(f))
    check("OC10 文案引「对于被动连接，使用零」",
          "使用零" in msgs(f, "OC10"))
    f, _b = oc.check(load(tmp, line(**{**GOOD, "active": "否", "ip": "0",
                                       "rem_port": 0, "loc_port": 2000})))
    check("OC10 被动端 IP 写 0 只报 INFO", "OC10" in codes(f))
    check("OC10 那条 INFO 说「接收所有请求」",
          "接收所有请求" in msgs(f, "OC10"))
    check("OC10 的 INFO 不影响退出码",
          all(x["severity"] != "ERROR" for x in f if x["code"] == "OC10"))

    # ---- 15. 干净表与盲区 --------------------------------------------- #
    print("\n== 15. 干净表与盲区 ==")
    clean = load(tmp, line(**GOOD))
    f, b = oc.check(clean)
    check("干净表只有 INFO 或没有 ERROR/WARN",
          not any(x["severity"] in ("ERROR", "WARN") for x in f), str(f))
    check("干净表没有盲区", b == [], str(b))

    f, b = oc.check(load(tmp, line(**{**GOOD, "lib_vb": ""})))
    check("缺库存储区进盲区", any("库存储区" in x for x in b))
    f, b = oc.check(load(tmp, line(**{**GOOD, "fw": ""})))
    check("缺固件进盲区", any("固件" in x for x in b))
    f, b = oc.check(load(tmp, line(**{**GOOD, "call_site": ""})))
    check("缺调用位置进盲区", any("调用位置" in x for x in b))
    f, b = oc.check(load(tmp, line(**{**GOOD, "proto": "ISO",
                                       "rem_port": "", "rem_tsap": "03.02"})))
    check("ISO 只给一端 TSAP 进盲区", any("交叉对应" in x for x in b))

    # 边界永远成立，绝不能出现在 blind 里
    check("BOUNDARY 写库区 50 字节", any("50 字节" in x for x in oc.BOUNDARY)
          or any("1~49151" in x for x in oc.BOUNDARY))
    check("BOUNDARY 写 UDP 只能被动",
          any("UDP 只能算被动" in x for x in oc.BOUNDARY))
    check("BOUNDARY 写 Status 不内置",
          any("Status" in x and "不内置" in x for x in oc.BOUNDARY))
    check("BOUNDARY 写网络侧看不到",
          any("防火墙" in x for x in oc.BOUNDARY))
    check("BOUNDARY 有 9 条", len(oc.BOUNDARY) == 9, str(len(oc.BOUNDARY)))
    check("BOUNDARY 里没有「表里没有」类盲区",
          not any("表里没有" in x for x in oc.BOUNDARY))
    f, b = oc.check(load(tmp, line(**GOOD)))
    check("blind 里没有「Status」", not any("Status" in x for x in b))
    check("blind 里没有「防火墙」", not any("防火墙" in x for x in b))

    # ---- 16. 退出码 --------------------------------------------------- #
    print("\n== 16. 退出码 ==")
    good_csv = tmp / "good.csv"
    good_csv.write_text(HEADER + "\n" + line(**GOOD) + "\n", encoding="utf-8")
    rc, out = run(["check", str(good_csv)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表不出现「盲区 N 条」段", "盲区 " not in out)
    check("干净表有边界段", "边界" in out)

    bad_csv = tmp / "bad.csv"
    bad_csv.write_text(HEADER + "\n" + line(**{**GOOD, "data_len": 2000}) + "\n",
                       encoding="utf-8")
    rc, out = run(["check", str(bad_csv)])
    check("有 ERROR 退 1", rc == 1)
    check("输出里有 OC4", "OC4" in out)

    blind_csv = tmp / "blind.csv"
    blind_csv.write_text(HEADER + "\n" + line(**{**GOOD, "fw": ""}) + "\n",
                         encoding="utf-8")
    rc, out = run(["check", str(blind_csv)])
    check("只有盲区退 2（不是通过）", rc == 2, f"rc={rc}")
    check("退 2 时输出有「不是通过」", "不是通过" in out)

    rc, _o, err = run_both(["check", str(tmp / "nope.csv")])
    check("文件不存在退 3", rc == 3)
    check("文件不存在的报错走 stderr", "找不到文件" in err)
    rc, _o, err = run_both(["check", str(tmp)])
    check("传目录退 3", rc == 3)
    rc, _o, err = run_both(["check", str(good_csv), "--used", "乱写"])
    check("--used 乱写退 3", rc == 3)
    check("--used 报错文案提 VB0-100", "VB0-100" in err)

    # ---- 17. JSON ----------------------------------------------------- #
    print("\n== 17. JSON ==")
    rc, out = run(["check", str(bad_csv), "--json"])
    try:
        data = json.loads(out)
        ok = True
    except json.JSONDecodeError as exc:
        ok = False
        data = {}
        print("   ", exc)
    check("--json 能解析", ok)
    check("--json 有 rows/findings/blind", {"rows", "findings", "blind"} <= set(data))
    check("--json 带 boundary", "boundary" in data)
    check("--json 带 codes", "codes" in data)
    check("--json 的 codes 与 CHECK_CODES 一致",
          data.get("codes") == list(oc.CHECK_CODES))
    check("--json 的 rows 保留 conn_id", "conn_id" in data.get("rows", [{}])[0])
    check("--json 的 findings 有 severity",
          "severity" in data.get("findings", [{}])[0])

    # ---- 18. map / ports / demo --------------------------------------- #
    print("\n== 18. map / ports / demo ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 50 个字节", "50 个字节" in out)
    check("map 写 1024", "1024" in out)
    check("map 写 0 ~ 65534", "0 ~ 65534" in out)
    check("map 写 1 ~ 49151", "1 ~ 49151" in out)
    check("map 写 8 主动 + 8 被动", "8 个主动 + 8 个被动" in out)
    check("map 写 UDP 只能被动", "UDP 只能算被动" in out)
    check("map 写 TSAP 三字符", "3 个字符" in out)
    check("map 写先被动后主动", "先触发服务器端" in out)
    check("map 有 11 条 OC 规则", all(c in out for c in oc.CHECK_CODES))
    check("map 写四种易判反", "四条最容易判反" in out)
    check("map 写与 conn_budget 分工", "conn_budget.py" in out)
    check("map 写 UDP_CONNECT 只有四个参数", "没有" in out and "Active" in out)

    rc, out = run(["ports"])
    check("ports 退 0", rc == 0)
    check("ports 写 1 ~ 49151", "1 ~ 49151" in out)
    check("ports 写建议 2000 ~ 5000", "2000 ~ 5000" in out)
    check("ports 列九个保留端口",
          all(str(p) in out for p in (20, 21, 25, 80, 102, 135, 161, 162, 443)))
    check("ports 写 34962~34964", "34962~34964" in out)
    check("ports 写被动本地端口唯一", "必须唯一" in out)
    check("ports 提 102 与 ISO-on-TCP 撞", "ISO-on-TCP 自己就要用 102" in out)

    rc, out = run(["demo"])
    check("demo 退 0", rc == 0)
    check("demo 表头含「连接ID」", "连接ID" in out.splitlines()[0])
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(out, encoding="utf-8")
    rc2, out2 = run(["check", str(demo_csv)])
    check("demo 能被 check 吃下", rc2 == 1, f"rc={rc2}")
    f, _b = oc.check(oc.load_rows(demo_csv)[0])
    check("demo 覆盖全部 11 个代码", codes(f) == set(oc.CHECK_CODES),
          f"只覆盖 {sorted(codes(f))}")

    # ---- 19. 文档与源码一致 ------------------------------------------- #
    print("\n== 19. 文档与源码一致 ==")
    doc_codes = set(re.findall(r"\*\*(OC\d+)\*\*", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == set(oc.CHECK_CODES),
          f"文档多 {sorted(doc_codes - set(oc.CHECK_CODES))}，"
          f"源码多 {sorted(set(oc.CHECK_CODES) - doc_codes)}")
    check("每个代码都被跑到过", SEEN == set(oc.CHECK_CODES),
          f"没跑到 {sorted(set(oc.CHECK_CODES) - SEEN)}")
    check("源码 docstring 列了 OC0-OC10", all(c in SRC for c in oc.CHECK_CODES))
    check("源码 docstring 写明退出码约定", "2 没查出问题但有盲区" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)

    check("文档写 50 个字节", "50 个字节" in DOC)
    check("文档写 1024 字节", "1024 字节" in DOC)
    check("文档写 0 ~ 65534", "0 ~ 65534" in DOC)
    check("文档写 1 ~ 49151", "1 ~ 49151" in DOC)
    check("文档写保留端口清单", "34962~34964" in DOC)
    check("文档写 UDP 只能算被动", "只能算作被动连接" in DOC)
    check("文档写 UDP 没收到不会报错", "不会报错" in DOC)
    check("文档写不可同时调用", "不可同时" in DOC)
    check("文档写 TSAP 三个字符", "三个字符" in DOC)
    check("文档写先被动后主动", "先触发服务器端" in DOC)
    check("文档写 102 与 ISO 撞", "ISO-on-TCP 自己就要用 102" in DOC)
    check("文档写库只有一份", "库只有一份" in DOC)
    check("文档有来源分级表", "来源分级" in DOC)
    check("文档写 Status 不内置", "不内置" in DOC)
    check("文档写与 conn_budget 分工", "conn_budget.py" in DOC)
    check("文档里的 OC 代码表 11 行",
          all(f"**{c}**" in DOC for c in oc.CHECK_CODES))

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
