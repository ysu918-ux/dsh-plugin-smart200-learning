#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_conn_budget.py —— 以太网连接资源预算回归（纯离线）。

钉六类事：

1. **六个池子的数字**：编程 1、HMI 8、S7 主动 8、S7 被动 8、Open IE 主动 8、Open IE 被动 8。
2. **连接按「不同 IP」计，指令按「条数」计**——这是最反直觉的一条：
   同一个 IP 写 10 行只占 1 条连接，但会把「同时激活 16 条」的额度用掉。
3. **Modbus TCP 与 TCP 自由口抢同一个池**。
4. **PUT ≤ 212 / GET ≤ 222 字节**；**报 3 是本地主动池满、报 5 是对方被动池满**。
5. **IP 非法的行不占资源池**（否则一个手误的 0.0.0.0 会把池子撑爆，掩盖真正的超限）。
6. **N12 按网段聚合**，一个网段只报一条，不逐台刷屏。
7. **N13 UDP 只能算被动**（官方原话）：UDP 填成主动时要重新归到被动池，
   否则主动池虚高、被动池虚低——8 条 TCP 主动 + 1 条 UDP 主动**不该**报 N5。

跑法：python tests/test_conn_budget.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import conn_budget as cb  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "conn-budget.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "conn_budget.py").read_text(encoding="utf-8")

COLS = ["对端", "IP", "角色", "指令", "指令数", "长度", "固件", "启用PutGet", "本机IP"]
HEADER = ",".join(COLS)
KEY = {"peer": "对端", "ip": "IP", "role": "角色", "kind": "指令",
       "cmds": "指令数", "length": "长度", "fw": "固件", "srv": "启用PutGet",
       "local": "本机IP"}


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
    data, err = cb.load_rows(p)
    assert err is None, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cb.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="conntest_"))

    # ---- 1. 解析与归一化 ---------------------------------------------- #
    print("== 1. 解析与归一化 ==")
    check("norm_role 编程", cb.norm_role("编程") == "pg")
    check("norm_role HMI", cb.norm_role("HMI") == "hmi")
    check("norm_role 触摸屏", cb.norm_role("触摸屏") == "hmi")
    check("norm_role 组态软件", cb.norm_role("组态软件") == "hmi")
    check("norm_role S7主动", cb.norm_role("S7主动") == "s7_act")
    check("norm_role S7被动", cb.norm_role("S7被动") == "s7_pas")
    check("norm_role ModbusTCP客户端", cb.norm_role("ModbusTCP客户端") == "oie_act")
    check("norm_role ModbusTCP服务端", cb.norm_role("ModbusTCP服务端") == "oie_pas")
    check("norm_role TCP客户端", cb.norm_role("TCP客户端") == "oie_act")
    check("norm_role OpenIE被动", cb.norm_role("OpenIE被动") == "oie_pas")
    check("norm_role 认不出", cb.norm_role("?") is None)

    check("norm_kind PUT", cb.norm_kind("PUT") == "put")
    check("norm_kind GET", cb.norm_kind("get") == "get")
    check("norm_kind MBUS_CLIENT", cb.norm_kind("MBUS_CLIENT") == "mbus_client")
    check("norm_kind 认不出", cb.norm_kind("?") is None)
    check("KIND_LABEL 有 PUT", cb.KIND_LABEL["put"] == "PUT")
    check("KIND_LABEL 有 MBUS_CLIENT", cb.KIND_LABEL["mbus_client"] == "MBUS_CLIENT")

    check("parse_ip 正常", cb.parse_ip("192.168.2.101") == ipaddress.IPv4Address("192.168.2.101"))
    check("parse_ip 空", cb.parse_ip("") is None)
    check("parse_ip 越界", cb.parse_ip("999.1.1.1") is None)
    check("parse_fw V3.0", cb.parse_fw("V3.0") == (3, 0))
    check("parse_int 5", cb.parse_int("5") == 5)
    check("parse_int 空", cb.parse_int("") is None)

    check("六个池子的数字",
          (cb.PG_MAX, cb.HMI_MAX, cb.S7_ACT_MAX, cb.S7_PAS_MAX,
           cb.OIE_ACT_MAX, cb.OIE_PAS_MAX) == (1, 8, 8, 8, 8, 8))
    check("PUT 上限 212", cb.PUT_MAX_BYTES == 212)
    check("GET 上限 222", cb.GET_MAX_BYTES == 222)
    check("同时激活指令上限 16", cb.PUTGET_ACTIVE_MAX == 16)
    check("V3.0 是 Put/Get 服务门槛", cb.FW_PUTGET_SRV == (3, 0))

    # ---- 2. IP 合法性 -------------------------------------------------- #
    print("\n== 2. IP 合法性 ==")
    local = ipaddress.IPv4Address("192.168.2.100")
    check("ip_problem 0.0.0.0",
          cb.ip_problem(ipaddress.IPv4Address("0.0.0.0"), local) is not None)
    check("ip_problem 组播",
          cb.ip_problem(ipaddress.IPv4Address("224.0.0.1"), local) is not None)
    check("ip_problem 广播 .255",
          cb.ip_problem(ipaddress.IPv4Address("192.168.2.255"), local) is not None)
    check("ip_problem 与本机相同",
          cb.ip_problem(ipaddress.IPv4Address("192.168.2.100"), local) is not None)
    check("ip_problem 正常地址返回 None",
          cb.ip_problem(ipaddress.IPv4Address("192.168.2.101"), local) is None)
    check("same_slash24 同段",
          cb.same_slash24(ipaddress.IPv4Address("192.168.2.1"),
                          ipaddress.IPv4Address("192.168.2.200")) is True)
    check("same_slash24 不同段",
          cb.same_slash24(ipaddress.IPv4Address("192.168.3.1"),
                          ipaddress.IPv4Address("192.168.2.200")) is False)

    # ---- 3. N0 认不出 -------------------------------------------------- #
    print("\n== 3. N0 认不出 ==")
    f, _ = cb.check(load(tmp, line(peer="某设备", role="???", ip="192.168.2.9")))
    check("N0 角色认不出", "N0" in codes(f))
    check("N0 角色文案列出六种角色", "S7主动" in msgs(f, "N0"))
    f, _ = cb.check(load(tmp, line(peer="某设备", role="HMI", kind="???")))
    check("N0 指令类型认不出", "N0" in codes(f))
    f, _ = cb.check(load(tmp, line(peer="某设备", role="HMI", ip="999.1.1.1")))
    check("N0 IP 认不出是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "N0"))
    f, _ = cb.check(load(tmp, line(peer="某设备", role="HMI", ip="192.168.2.9")))
    check("N0 正常行不报", "N0" not in codes(f))

    # ---- 4. N1 编程连接只有 1 个 --------------------------------------- #
    print("\n== 4. N1 编程连接 ==")
    f, _ = cb.check(load(tmp,
                         line(peer="笔记本A", role="编程", ip="192.168.2.10"),
                         line(peer="笔记本B", role="编程", ip="192.168.2.11")))
    check("N1 两个编程连接报错", "N1" in codes(f))
    check("N1 文案说会互相挤掉", "挤掉" in msgs(f, "N1"))
    f, _ = cb.check(load(tmp, line(peer="笔记本A", role="编程", ip="192.168.2.10")))
    check("N1 一个编程连接不报", "N1" not in codes(f))

    # ---- 5. N2 HMI 8 个 ------------------------------------------------ #
    print("\n== 5. N2 HMI ==")
    rows = [line(peer=f"屏{i}", role="HMI", ip=f"192.168.2.{30 + i}") for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N2 九个 HMI 报错", "N2" in codes(f))
    check("N2 文案说 8 个", "8" in msgs(f, "N2"))
    rows = [line(peer=f"屏{i}", role="HMI", ip=f"192.168.2.{30 + i}") for i in range(8)]
    f, _ = cb.check(load(tmp, *rows))
    check("N2 正好 8 个不报", "N2" not in codes(f))

    # ---- 6. N3 / N4 S7 主动与被动 -------------------------------------- #
    print("\n== 6. N3 / N4 S7 连接 ==")
    rows = [line(peer=f"从站{i}", role="S7主动", kind="GET", ip=f"192.168.3.{i + 1}")
            for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N3 九个主动 IP 报错", "N3" in codes(f))
    check("N3 文案说第 9 台报错误码 3", "错误码 3" in msgs(f, "N3"))
    rows = [line(peer=f"从站{i}", role="S7主动", kind="GET", ip=f"192.168.3.{i + 1}")
            for i in range(8)]
    f, _ = cb.check(load(tmp, *rows))
    check("N3 正好 8 个不报", "N3" not in codes(f))

    rows = [line(peer=f"主站{i}", role="S7被动", kind="GET", ip=f"192.168.4.{i + 1}")
            for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N4 九个被动 IP 报错", "N4" in codes(f))
    check("N4 文案说错误码 5", "错误码 5" in msgs(f, "N4"))
    rows = [line(peer=f"主站{i}", role="S7被动", kind="GET", ip=f"192.168.4.{i + 1}")
            for i in range(8)]
    f, _ = cb.check(load(tmp, *rows))
    check("N4 正好 8 个不报", "N4" not in codes(f))

    # ---- 7. N5 / N6 开放式用户通信 ------------------------------------ #
    print("\n== 7. N5 / N6 Open IE ==")
    rows = [line(peer=f"仪表{i}", role="ModbusTCP客户端", kind="MBUS_CLIENT",
                 ip=f"192.168.5.{i + 1}") for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N5 九台 Modbus TCP 客户端报错", "N5" in codes(f))
    check("N5 文案说与 TCP 抢同一个池", "同一批" in msgs(f, "N5"))
    rows = [line(peer=f"仪表{i}", role="ModbusTCP客户端", kind="MBUS_CLIENT",
                 ip=f"192.168.5.{i + 1}") for i in range(5)]
    rows += [line(peer=f"相机{i}", role="TCP客户端", kind="TCP",
                  ip=f"192.168.6.{i + 1}") for i in range(3)]
    f, _ = cb.check(load(tmp, *rows))
    check("N5 5 台 Modbus + 3 条 TCP = 8 条不报", "N5" not in codes(f))
    rows += [line(peer="扫码枪", role="TCP客户端", kind="TCP", ip="192.168.6.9")]
    f, _ = cb.check(load(tmp, *rows))
    check("N5 再加一条就报（Modbus 与 TCP 同池）", "N5" in codes(f))

    rows = [line(peer=f"客户端{i}", role="OpenIE被动", kind="MBUS_SERVER",
                 ip=f"192.168.7.{i + 1}") for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N6 九个服务端连接报错", "N6" in codes(f))
    check("N6 文案说一个连接只对一个客户端", "一个服务器连接只对一个客户端" in msgs(f, "N6"))
    rows = [line(peer=f"客户端{i}", role="OpenIE被动", kind="MBUS_SERVER",
                 ip=f"192.168.7.{i + 1}") for i in range(8)]
    f, _ = cb.check(load(tmp, *rows))
    check("N6 正好 8 个不报", "N6" not in codes(f))

    # ---- 8. N7 同一 IP 多行 -------------------------------------------- #
    print("\n== 8. N7 同一 IP 多行 ==")
    f, _ = cb.check(load(tmp,
                         line(peer="A线PLC", role="S7主动", kind="PUT",
                              ip="192.168.2.101", cmds=2),
                         line(peer="A线PLC", role="S7主动", kind="GET",
                              ip="192.168.2.101", cmds=3)))
    check("N7 同一 IP 两行报 WARN", "N7" in codes(f))
    check("N7 是 WARN 不是 ERROR",
          all(x["severity"] == "WARN" for x in f if x["code"] == "N7"))
    check("N7 文案说顺序执行", "顺序执行" in msgs(f, "N7"))
    check("N7 文案说不会更快", "不会更快" in msgs(f, "N7"))
    f, _ = cb.check(load(tmp,
                         line(peer="A线PLC", role="S7主动", kind="PUT", ip="192.168.2.101"),
                         line(peer="B线PLC", role="S7主动", kind="PUT", ip="192.168.2.102")))
    check("N7 不同 IP 两行不报", "N7" not in codes(f))

    # ---- 9. N8 同时激活 16 条 ------------------------------------------ #
    print("\n== 9. N8 指令条数 ==")
    rows = [line(peer=f"从站{i}", role="S7主动", kind="GET",
                 ip=f"192.168.8.{i + 1}", cmds=2) for i in range(9)]
    f, _ = cb.check(load(tmp, *rows))
    check("N8 18 条指令报错", "N8" in codes(f))
    check("N8 文案说只允许 16 个", "16" in msgs(f, "N8"))
    rows = [line(peer=f"从站{i}", role="S7主动", kind="GET",
                 ip=f"192.168.8.{i + 1}", cmds=2) for i in range(8)]
    f, _ = cb.check(load(tmp, *rows))
    check("N8 正好 16 条不报", "N8" not in codes(f))

    # ---- 10. N9 长度 --------------------------------------------------- #
    print("\n== 10. N9 长度 ==")
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", kind="PUT",
                                   ip="192.168.2.101", length=300)))
    check("N9 PUT 300 字节报错", "N9" in codes(f))
    check("N9 文案说 212", "212" in msgs(f, "N9"))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", kind="PUT",
                                   ip="192.168.2.101", length=212)))
    check("N9 PUT 正好 212 不报", "N9" not in codes(f))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", kind="GET",
                                   ip="192.168.2.101", length=230)))
    check("N9 GET 230 字节报错", "N9" in codes(f))
    check("N9 GET 文案说 222", "222" in msgs(f, "N9"))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", kind="GET",
                                   ip="192.168.2.101", length=222)))
    check("N9 GET 正好 222 不报", "N9" not in codes(f))

    # ---- 11. N10 被动端 Put/Get 服务 ----------------------------------- #
    print("\n== 11. N10 被动端服务 ==")
    f, _ = cb.check(load(tmp, line(peer="C线PLC", role="S7被动", fw="V3.0", srv="否")))
    check("N10 V3.0 没勾服务报错", "N10" in codes(f))
    check("N10 文案说下载系统块", "下载系统块" in msgs(f, "N10"))
    f, _ = cb.check(load(tmp, line(peer="C线PLC", role="S7被动", fw="V3.0", srv="是")))
    check("N10 V3.0 勾了服务不报", "N10" not in codes(f))
    f, _ = cb.check(load(tmp, line(peer="C线PLC", role="S7被动", fw="V2.5", srv="否")))
    check("N10 V2.5 不需要这个勾，不报", "N10" not in codes(f))

    # ---- 12. N11 / N12 IP --------------------------------------------- #
    print("\n== 12. N11 / N12 IP ==")
    local = ipaddress.IPv4Address("192.168.2.100")
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", ip="0.0.0.0")), local)
    check("N11 0.0.0.0 报错", "N11" in codes(f))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", ip="192.168.2.255")), local)
    check("N11 广播地址报错", "N11" in codes(f))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", ip="192.168.2.100")), local)
    check("N11 与本机相同报错", "N11" in codes(f))
    check("N11 文案点名官方错误码 1", "错误码 1" in msgs(f, "N11"))

    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", ip="10.0.0.5")), local)
    check("N12 跨网段报 WARN", "N12" in codes(f))
    check("N12 标 inferred",
          all(x["basis"] == "inferred" for x in f if x["code"] == "N12"))
    f, _ = cb.check(load(tmp, line(peer="A", role="S7主动", ip="192.168.2.101")), local)
    check("N12 同网段不报", "N12" not in codes(f))

    # 聚合：17 台跨网段只报一条
    rows = [line(peer=f"从站{i}", role="S7主动", ip=f"172.16.0.{i + 1}")
            for i in range(17)]
    f, _ = cb.check(load(tmp, *rows), local)
    n12 = [x for x in f if x["code"] == "N12"]
    check("N12 同网段聚合为一条", len(n12) == 1, f"实际 {len(n12)} 条")
    check("N12 聚合文案带台数", "17 个对端" in n12[0]["msg"] if n12 else False)
    check("N12 聚合文案带网段", "172.16.0.0/24" in n12[0]["subject"] if n12 else False)

    # 非法 IP 不占资源池
    rows = [line(peer=f"坏{i}", role="S7主动", kind="PUT", ip="0.0.0.0") for i in range(9)]
    f, _ = cb.check(load(tmp, *rows), local)
    check("N11 九行非法 IP 都报", len([x for x in f if x["code"] == "N11"]) == 9)
    check("非法 IP 不占池，所以不报 N3", "N3" not in codes(f))

    # ---- 13. 盲区 ------------------------------------------------------ #
    print("\n== 13. 盲区 ==")
    f, b = cb.check(load(tmp, line(peer="屏1", role="HMI", ip="192.168.2.21")))
    check("没给本机 IP 进盲区", any("本机 IP" in x for x in b))
    check("没给指令数进盲区", any("指令数" in x for x in b))
    check("没给固件进盲区", any("固件" in x for x in b))
    check("PROFINET 那条只提示", any("PROFINET" in x for x in b))

    # ---- 14. 退出码 ---------------------------------------------------- #
    print("\n== 14. 退出码 ==")
    ok = tmp / "ok.csv"
    ok.write_text(HEADER + "\n" + line(peer="1号屏", role="HMI", ip="192.168.2.21")
                  + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(ok)])
    check("干净但有盲区 → 退出码 2", rc == 2, f"rc={rc}")
    check("干净表输出「没有发现问题」", "没有发现问题" in out)

    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + line(peer="A", role="S7主动", ip="0.0.0.0")
                   + "\n", encoding="utf-8-sig")
    rc, _ = run(["check", str(bad)])
    check("有 ERROR → 退出码 1", rc == 1, f"rc={rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    check("文件不存在 → 退出码 3", rc == 3, f"rc={rc}")
    rc, _ = run(["check", str(ok), "--local", "999.1.1.1"])
    check("本机 IP 非法 → 退出码 3", rc == 3, f"rc={rc}")

    # ---- 15. code 子命令 ----------------------------------------------- #
    print("\n== 15. code 子命令 ==")
    rc, out = run(["code"])
    check("code 无参数退出码 0", rc == 0)
    check("code 列全 0~5", all(f"  {i}　" in out for i in range(6)))
    rc, out = run(["code", "3"])
    check("code 3 说主动池", "主动连接资源" in out)
    check("code 3 说不是网线问题", "不是网线问题" in out)
    rc, out = run(["code", "5"])
    check("code 5 说对方被动池", "被动连接资源" in out)
    rc, out = run(["code", "2"])
    check("code 2 说 16 条", "16" in out)
    rc, out = run(["code", "1"])
    check("code 1 说参数写错", "参数写错" in out)
    rc, out = run(["code", "9"])
    check("code 9 说没有这个码", "0~5" in out)

    # ---- 16. map ------------------------------------------------------- #
    print("\n== 16. map ==")
    m = cb.render_map()
    check("map 有六个池子的名字", all(k in m for k in ("编程（PG）", "HMI", "S7 主动", "S7 被动", "开放式主动", "开放式被动")))
    check("map 写 212", "212" in m)
    check("map 写 222", "222" in m)
    check("map 写 16 条指令", "16 条" in m)
    check("map 写六个池子的数字", "1" in m and "8" in m)
    check("map 有错误码 0~5", all(f"  {i}　" in m for i in range(6)))
    check("map 说 8 条连接与 16 条指令是两回事", "两回事" in m)
    check("map 说 Modbus 与 TCP 抢同一个池", "抢同一个池" in m)
    check("map 说 V3.0 要下载系统块", "下载系统块" in m)

    # ---- 17. demo ------------------------------------------------------ #
    print("\n== 17. demo ==")
    rc, out = run(["demo"])
    check("demo 退出码 0", rc == 0)
    check("demo 是 CSV 表头", out.startswith("对端,"))
    p = tmp / "demo.csv"
    p.write_text(out, encoding="utf-8")
    data, err = cb.load_rows(p)
    check("demo 能被自己读回来", err is None and len(data) >= 15, str(err))
    rc, out2 = run(["check", str(p)])
    check("demo 跑 check 退出码 1", rc == 1)
    f, _ = cb.check(data)
    check("demo 命中 N5（Open IE 主动超 8）", "N5" in codes(f))
    check("demo 命中 N7（同一 IP 两行）", "N7" in codes(f))
    check("demo 命中 N9（PUT 300 字节）", "N9" in codes(f))
    check("demo 命中 N10（V3.0 没勾服务）", "N10" in codes(f))
    check("demo 的输出里有池子用量表", "资源池用量" in out2)

    # ---- 17b. N13 UDP 只能算被动 --------------------------------------- #
    print("\n== 17b. N13 UDP 只能算被动 ==")
    f, _b = cb.check(load(tmp, line(peer="U1", ip="192.168.2.201",
                                    role="OpenIE主动", kind="UDP")))
    check("UDP 填成主动报 N13", "N13" in codes(f))
    check("N13 是 WARN 不是 ERROR",
          all(x["severity"] == "WARN" for x in f if x["code"] == "N13"))
    check("N13 引官方原话「只能算作被动连接」",
          "只能算作被动连接" in msgs(f, "N13"))
    check("N13 指路 ouc_check 的 OC9", "OC9" in msgs(f, "N13"))

    f, _b = cb.check(load(tmp, line(peer="U2", ip="192.168.2.202",
                                    role="OpenIE被动", kind="UDP")))
    check("UDP 填成被动不报 N13", "N13" not in codes(f))
    f, _b = cb.check(load(tmp, line(peer="U3", ip="192.168.2.203",
                                    role="OpenIE主动", kind="TCP")))
    check("TCP 填成主动不报 N13", "N13" not in codes(f))

    # 关键一条：8 条 TCP 主动 + 1 条 UDP 主动，主动池**不该**超
    rows = load(tmp,
                *[line(peer=f"T{i}", ip=f"192.168.2.{10 + i}",
                       role="OpenIE主动", kind="TCP") for i in range(8)],
                line(peer="U9", ip="192.168.2.99", role="OpenIE主动", kind="UDP"))
    f, _b = cb.check(rows)
    check("8 条 TCP 主动 + 1 条 UDP 主动 → 主动池不超（N5 不报）",
          "N5" not in codes(f), sorted(codes(f)))
    check("但仍然报 N13 提醒 UDP 被算成主动", "N13" in codes(f))

    check("eff_role 把 UDP 主动归到被动池",
          cb.eff_role({"role": "oie_act", "kind": "udp"}) == "oie_pas")
    check("eff_role 不动 TCP 主动",
          cb.eff_role({"role": "oie_act", "kind": "tcp"}) == "oie_act")
    check("eff_role 不动被动",
          cb.eff_role({"role": "oie_pas", "kind": "udp"}) == "oie_pas")

    # ---- 18. 代码覆盖 -------------------------------------------------- #
    print("\n== 18. 代码覆盖 ==")
    all_codes = set(cb.CHECK_CODES)
    missing = all_codes - SEEN
    check("每个 N 代码都被至少一个用例触发过", not missing,
          f"没触发：{sorted(missing)}")
    check("CHECK_CODES 是 14 条", len(cb.CHECK_CODES) == 14)

    # ---- 19. 文档与实现一致 -------------------------------------------- #
    print("\n== 19. 文档与实现一致 ==")
    doc_codes = set(__import__("re").findall(r"\| (N\d+) \|", DOC))
    check("文档里的 N 代码与 CHECK_CODES 完全一致",
          doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("文档写明编程连接 1 个", "**1**" in DOC)
    check("文档写明 8 个 HMI", "**8**" in DOC)
    check("文档写明 212 字节", "212 字节" in DOC)
    check("文档写明 222 字节", "222 字节" in DOC)
    check("文档写明 16 条指令", "16 条" in DOC)
    check("文档写明报 3 是本地池满", "本地" in DOC and "报 3" in DOC)
    check("文档写明报 5 是对方池满", "报 5" in DOC)
    check("文档写明 Modbus TCP 占 Open IE 资源", "Modbus TCP 客户端" in DOC)
    check("文档写明偏移 1 不判", "不判" in DOC)
    check("文档写明网段按 /24 估", "/24" in DOC)
    check("文档写明 PROFINET 不做预算", "不做预算" in DOC)
    check("源码 docstring 列了 N0~N13",
          all(f"N{i}" in SRC for i in range(14)))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
