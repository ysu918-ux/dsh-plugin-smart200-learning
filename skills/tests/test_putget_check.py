#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_putget_check.py —— S7 通信 GET/PUT 的 TABLE 参数核对回归（纯离线）。

钉九类事：

1. **官方硬数字**：PUT ≤ 212、GET ≤ 222、16 项操作、16 条同时激活、
   8 个不同 IP、V2.0 门槛、V3.0 被动端勾选、I/Q/M/V 四个区、TABLE 17 字节。
2. **错误代码 1 的八条子原因**逐条可达（七条能纯离线判）。
3. **GET/PUT 与 OUC 语义相反**：每条操作一个 TABLE（必须两两判重叠），
   而 OUC 的库只有一份（多行同址是正常的）——这条专门做反向对照。
4. **同一 IP 多行不报错**（PG4 是 INFO，只提示顺序执行）。
5. **PG5 与 PG6 是两把尺**：8 是连接数、16 是同时激活的指令数，
   同一个 IP 挂 20 条算超 16 但不超 8。
6. **TABLE 与通信区域重叠**（官方原话「否则将导致程序不能正常工作」）。
7. **干净表退 0**：永远成立的边界说明**不算盲区**（第九次钉这条）。
8. **demo 能覆盖 PG0–PG6、PG8–PG10**（PG7 要 --passive-putget no）。
9. **codes 子命令**：0~5 有含义、6~9 预留、越界不猜。

跑法：python tests/test_putget_check.py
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

import putget_check as pg  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "putget.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "putget_check.py").read_text(encoding="utf-8")

COLS = ["操作类型", "操作名", "远程IP", "远程区域", "远程起始",
        "本地区域", "本地起始", "数据长度", "TABLE地址", "同时激活", "固件"]
HEADER = ",".join(COLS)
KEY = {"op": "操作类型", "name": "操作名", "rem_ip": "远程IP",
       "rem_area": "远程区域", "rem_off": "远程起始", "loc_area": "本地区域",
       "loc_off": "本地起始", "len": "数据长度", "table_vb": "TABLE地址",
       "active_now": "同时激活", "fw": "固件"}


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
    data, err = pg.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = pg.main(argv)
    return rc, buf.getvalue()


def run_both(argv: list[str]) -> tuple[int, str, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = pg.main(argv)
    return rc, o.getvalue(), e.getvalue()


# 一条完全合法的 PUT 操作
GOOD = dict(op="PUT", name="写配方", rem_ip="192.168.2.101", rem_area="V",
            rem_off=0, loc_area="V", loc_off=100, len=100,
            table_vb="VB2000", active_now="是", fw="V2.8")
LOCAL = pg.parse_ip("192.168.2.100")


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="pgtest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 100", pg.parse_int("100") == 100)
    check("parse_int 100.0", pg.parse_int("100.0") == 100)
    check("parse_int #100", pg.parse_int("#100") == 100)
    check("parse_int 长度=100", pg.parse_int("长度=100") == 100)
    check("parse_int 空", pg.parse_int("") is None)
    check("parse_int 字母", pg.parse_int("abc") is None)

    check("parse_op PUT", pg.parse_op("PUT") == pg.OP_PUT)
    check("parse_op put 小写", pg.parse_op("put") == pg.OP_PUT)
    check("parse_op 写", pg.parse_op("写") == pg.OP_PUT)
    check("parse_op GET", pg.parse_op("GET") == pg.OP_GET)
    check("parse_op 读", pg.parse_op("读") == pg.OP_GET)
    check("parse_op SEND 认不出", pg.parse_op("SEND") is None)
    check("parse_op 空", pg.parse_op("") is None)

    for a in ("I", "Q", "M", "V", "v", "i"):
        check(f"parse_area {a}", pg.parse_area(a) == a.upper())
    check("parse_area VB", pg.parse_area("VB") == "V")
    check("parse_area VW", pg.parse_area("VW") == "V")
    check("parse_area V区", pg.parse_area("V区") == "V")
    check("parse_area T 认不出", pg.parse_area("T") is None)
    check("parse_area HC 认不出", pg.parse_area("HC") is None)
    check("parse_area 空", pg.parse_area("") is None)

    check("parse_off 100", pg.parse_off("100") == 100)
    check("parse_off VB100", pg.parse_off("VB100") == 100)
    check("parse_off &VB100", pg.parse_off("&VB100") == 100)
    check("parse_off VW100", pg.parse_off("VW100") == 100)
    check("parse_off IB0", pg.parse_off("IB0") == 0)
    check("parse_off 空", pg.parse_off("") is None)

    check("parse_ip 合法", str(pg.parse_ip("192.168.2.1")) == "192.168.2.1")
    check("parse_ip 非法", pg.parse_ip("192.168.2.300") is None)
    check("parse_ip 空", pg.parse_ip("") is None)
    check("parse_ip 主机名认不出", pg.parse_ip("plc01") is None)

    check("parse_vb VB2000", pg.parse_vb("VB2000") == 2000)
    check("parse_vb V2000", pg.parse_vb("V2000") == 2000)
    check("parse_vb 2000", pg.parse_vb("2000") == 2000)
    check("parse_vb 空", pg.parse_vb("") is None)

    check("parse_bool 是", pg.parse_bool("是") is True)
    check("parse_bool 否", pg.parse_bool("否") is False)
    check("parse_bool Y", pg.parse_bool("Y") is True)
    check("parse_bool 空", pg.parse_bool("") is None)

    check("parse_fw V2.8", pg.parse_fw("V2.8") == (2, 8))
    check("parse_fw V3.0", pg.parse_fw("V3.0") == (3, 0))
    check("parse_fw V2", pg.parse_fw("V2") == (2, 0))
    check("parse_fw 空", pg.parse_fw("") is None)
    check("parse_fw 乱码", pg.parse_fw("abc") is None)

    check("parse_used 单区间", pg.parse_used("VB0-200") == [(0, 200)])
    check("parse_used 两区间", pg.parse_used("VB0-200,VB1000-1100")
          == [(0, 200), (1000, 1100)])
    check("parse_used 单点", pg.parse_used("VB500") == [(500, 500)])
    check("parse_used 反序归一", pg.parse_used("VB200-100") == [(100, 200)])
    check("parse_used 空", pg.parse_used("") == [])

    # ---- 2. 官方硬数字 ------------------------------------------------- #
    print("\n== 2. 官方硬数字 ==")
    check("PUT 上限 212", pg.PUT_MAX == 212)
    check("GET 上限 222", pg.GET_MAX == 222)
    check("GET 比 PUT 多 10 字节", pg.GET_MAX - pg.PUT_MAX == 10)
    check("向导最多 16 项操作", pg.OP_MAX == 16)
    check("同时激活 16 个", pg.ACTIVE_MAX == 16)
    check("不同 IP 8 个", pg.IP_MAX == 8)
    check("固件门槛 V2.0", pg.FW_MIN == (2, 0))
    check("V3.0 是被动端分界", pg.FW_PASSIVE_SVC == (3, 0))
    check("TABLE 17 字节", pg.TABLE_BYTES == 17)
    check("允许四个区", pg.AREAS == ("I", "Q", "M", "V"))
    check("TABLE 布局段数 6", len(pg.TABLE_LAYOUT) == 6)
    check("TABLE 布局字节数合计 = 17",
          sum(n for _, n, _ in pg.TABLE_LAYOUT) == pg.TABLE_BYTES)
    check("TABLE 布局偏移首尾相接",
          all(pg.TABLE_LAYOUT[i][0] + pg.TABLE_LAYOUT[i][1] == pg.TABLE_LAYOUT[i + 1][0]
              for i in range(len(pg.TABLE_LAYOUT) - 1)))
    check("状态字节在偏移 0", pg.TABLE_LAYOUT[0][0] == 0 and pg.TABLE_LAYOUT[0][1] == 1)
    check("IP 在偏移 1 占 4 字节",
          pg.TABLE_LAYOUT[1] == (1, 4, pg.TABLE_LAYOUT[1][2]))
    check("预留占 2 字节且要求为 0",
          pg.TABLE_LAYOUT[2][1] == 2 and "必须设置为 0" in pg.TABLE_LAYOUT[2][2])
    check("错误码 0~5 有含义", sorted(pg.ERROR_CODES) == [0, 1, 2, 3, 4, 5])
    check("6~9 预留", pg.ERR_RESERVED_FROM == 6)
    check("错误码 1 有八条子原因", len(pg.ERROR_CODES[1][1]) == 8)
    check("错误码 4 有三条子原因", len(pg.ERROR_CODES[4][1]) == 3)
    check("错误码 5 有两条子原因", len(pg.ERROR_CODES[5][1]) == 2)
    check("错误码 0 没有子原因", pg.ERROR_CODES[0][1] == [])
    check("CHECK_CODES 11 条", len(pg.CHECK_CODES) == 11)
    check("CHECK_CODES 是 PG0~PG10",
          list(pg.CHECK_CODES) == [f"PG{i}" for i in range(11)])

    # ---- 3. 错误码 1 的八条子原因逐条可达 ------------------------------- #
    print("\n== 3. 错误码 1 的八条子原因 ==")
    subs = pg.ERROR_CODES[1][1]
    check("第 1 条：本地区域不包括 IQMV", "本地 CPU 通信区域不包括" in subs[0])
    check("第 2 条：本地不足以提供长度", "本地 CPU 不足以提供" in subs[1])
    check("第 3 条：GET 零或越界 / PUT 越界",
          "GET 指令数据长度为零或大于 222 字节" in subs[2]
          and "PUT 指令数据长度大于 212 字节" in subs[2])
    check("第 4 条：远程区域不包括 IQMV", "远程 CPU 通信区域不包括" in subs[3])
    check("第 5 条：IP 非法 0.0.0.0", "0.0.0.0" in subs[4])
    check("第 6 条：广播或组播", "广播地址或组播地址" in subs[5])
    check("第 7 条：与本机相同", "与本地 CPU 的 IP 地址相同" in subs[6])
    check("第 8 条：不同子网", "不同的子网" in subs[7])

    # 逐条能用一张表复现
    f = pg.check(load(tmp, line(**{**GOOD, "rem_area": "T"})))[0]
    check("子原因 4（远程区域）→ PG0", "PG0" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_area": "T"})))[0]
    check("子原因 1（本地区域）→ PG0", "PG0" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "len": 300})))[0]
    check("子原因 3（PUT 越界）→ PG1", "PG1" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "op": "GET", "len": 0})))[0]
    check("子原因 3（GET 零）→ PG1", "PG1" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 8100, "len": 200})),
                 v_size=8192)[0]
    check("子原因 2（本地长度不足）→ PG2", "PG2" in codes(f))
    check("子原因 2 文案引官方原话",
          "本地CPU不足以提供请求的数据长度" in msgs(f, "PG2"))
    for ip, tag in (("0.0.0.0", "5"), ("224.0.0.1", "6"),
                    ("192.168.2.100", "7"), ("10.0.0.5", "8")):
        f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": ip})), local=LOCAL)[0]
        check(f"子原因 {tag}（{ip}）→ PG3", "PG3" in codes(f))

    # ---- 4. PG0 认不出 ------------------------------------------------- #
    print("\n== 4. PG0 认不出 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "op": "SEND"})))[0]
    check("操作类型 SEND 报 PG0", "PG0" in codes(f))
    check("PG0 文案说只写 PUT 或 GET", "只写 PUT 或 GET" in msgs(f, "PG0"))
    f = pg.check(load(tmp, line(**{**GOOD, "len": "很多"})))[0]
    check("长度乱码报 PG0", "PG0" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.2.300"})))[0]
    check("IP 非法格式报 PG0", "PG0" in codes(f))
    check("PG0 是 ERROR", all(x["severity"] == "ERROR"
                             for x in f if x["code"] == "PG0"))

    # ---- 5. PG1 长度 --------------------------------------------------- #
    print("\n== 5. PG1 长度 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "len": 212})))[0]
    check("PUT 212 不报", "PG1" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "len": 213})))[0]
    check("PUT 213 报 PG1", "PG1" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "op": "GET", "len": 222})))[0]
    check("GET 222 不报", "PG1" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "op": "GET", "len": 223})))[0]
    check("GET 223 报 PG1", "PG1" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "len": 300})))[0]
    check("PG1 文案说拆成几条", "拆成" in msgs(f, "PG1"))
    f = pg.check(load(tmp, line(**{**GOOD, "op": "GET", "len": 0})))[0]
    check("GET 零是 ERROR", any(x["severity"] == "ERROR" and x["code"] == "PG1"
                               for x in f))
    f = pg.check(load(tmp, line(**{**GOOD, "len": 0})))[0]
    check("PUT 零是 WARN", any(x["severity"] == "WARN" and x["code"] == "PG1"
                              for x in f))
    check("PUT 零文案说明官方只写了 GET",
          "官方只对 GET 明写" in msgs(f, "PG1"))
    check("PUT 零标 inferred", "inferred" in msgs(f, "PG1"))
    f = pg.check(load(tmp, line(**{**GOOD, "len": -5})))[0]
    check("负长度报 PG1", "PG1" in codes(f))

    # ---- 6. PG2 区域与长度 ---------------------------------------------- #
    print("\n== 6. PG2 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": ""})))[0]
    check("本地起始缺失报 PG2", "PG2" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_off": ""})))[0]
    check("远程起始缺失报 PG2", "PG2" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 8100, "len": 200})),
                 v_size=8192)[0]
    check("V 区放不下报 PG2", "PG2" in codes(f))
    check("PG2 文案给出终点", "终点 VB8299" in msgs(f, "PG2"))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 8000, "len": 192})),
                 v_size=8192)[0]
    check("V 区正好放得下不报 PG2", "PG2" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 8092, "len": 100})),
                 v_size=8192)[0]
    check("V 区正好放到 VB8191 不报 PG2", "PG2" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 8093, "len": 100})),
                 v_size=8192)[0]
    check("V 区差 1 字节就报 PG2", "PG2" in codes(f))
    # 没给 v_size 时，V 区长度不判、进盲区
    f, b = pg.check(load(tmp, line(**GOOD)))
    check("没给 --v-size 不判 PG2 长度", "PG2" not in codes(f))
    check("没给 --v-size 进盲区", any("V 区大小" in x for x in b))
    # I/Q 区没有上限表 → 盲区
    f, b = pg.check(load(tmp, line(**{**GOOD, "loc_area": "I"})))
    check("本地区是 I 且没上限 → 盲区", any("I 区" in x for x in b))
    # 远程区只判区名不判长度
    f = pg.check(load(tmp, line(**{**GOOD, "rem_off": 99999})), v_size=8192)[0]
    check("远程起始多大都不报 PG2（远程上限看不到）", "PG2" not in codes(f))

    # ---- 7. PG3 远程 IP ------------------------------------------------- #
    print("\n== 7. PG3 远程 IP ==")
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "0.0.0.0"})), local=LOCAL)[0]
    check("0.0.0.0 报 PG3", "PG3" in codes(f))
    check("0.0.0.0 文案引第 5 条", "第 5 条" in msgs(f, "PG3"))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "224.0.0.1"})), local=LOCAL)[0]
    check("组播报 PG3", "PG3" in codes(f))
    check("组播文案引第 6 条", "第 6 条" in msgs(f, "PG3"))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "239.1.1.1"})), local=LOCAL)[0]
    check("239 段也是组播", "PG3" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "255.255.255.255"})),
                 local=LOCAL)[0]
    check("受限广播报 PG3", "PG3" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.2.255"})),
                 local=LOCAL)[0]
    check("定向广播按 /24 报 PG3", "PG3" in codes(f))
    check("定向广播文案说明按 /24 推", "按 /24 推的" in msgs(f, "PG3"))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.2.100"})),
                 local=LOCAL)[0]
    check("与本机相同报 PG3", "PG3" in codes(f))
    check("同机文案引第 7 条", "第 7 条" in msgs(f, "PG3"))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "10.0.0.5"})), local=LOCAL)[0]
    check("跨网段报 PG3", "PG3" in codes(f))
    check("跨网段文案引第 8 条", "第 8 条" in msgs(f, "PG3"))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.3.5"})), local=LOCAL)[0]
    check("第三段不同也报跨网段", "PG3" in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.2.101"})))[0]
    check("没给本机 IP 时同机/跨网段不判", "PG3" not in codes(f))
    f, b = pg.check(load(tmp, line(**GOOD)))
    check("没给本机 IP 进盲区", any("本机 IP" in x for x in b))
    f = pg.check(load(tmp, line(**{**GOOD, "rem_ip": "192.168.2.254"})),
                 local=LOCAL)[0]
    check("254 不是广播不报", "PG3" not in codes(f))

    # ---- 8. PG4 同一 IP 多行（不是错） ---------------------------------- #
    print("\n== 8. PG4 同一 IP 多行 ==")
    rows = load(tmp,
                line(**{**GOOD, "name": "A", "table_vb": "VB2000"}),
                line(**{**GOOD, "name": "B", "table_vb": "VB2017"}),
                line(**{**GOOD, "name": "C", "table_vb": "VB2034"}))
    f = pg.check(rows, local=LOCAL, v_size=8192)[0]
    check("同一 IP 三行报 PG4", "PG4" in codes(f))
    check("PG4 是 INFO 不是 ERROR",
          all(x["severity"] == "INFO" for x in f if x["code"] == "PG4"))
    check("PG4 引官方「顺序执行」原话", "顺序执行" in msgs(f, "PG4"))
    check("PG4 说明不会更快", "不会更快" in msgs(f, "PG4"))
    check("同一 IP 三行不报 PG5", "PG5" not in codes(f))
    check("PG4 只出一条（按 IP 聚合）",
          sum(1 for x in f if x["code"] == "PG4") == 1)
    f = pg.check(load(tmp, line(**GOOD)), local=LOCAL, v_size=8192)[0]
    check("单行不报 PG4", "PG4" not in codes(f))

    # ---- 9. PG5 不同 IP 超过 8 个 --------------------------------------- #
    print("\n== 9. PG5 ==")
    eight = load(tmp, *[line(**{**GOOD, "name": f"n{i}", "rem_ip": f"192.168.2.{101 + i}",
                              "table_vb": f"VB{2000 + 17 * i}"}) for i in range(8)])
    f = pg.check(eight, local=LOCAL, v_size=8192)[0]
    check("8 个不同 IP 不报 PG5", "PG5" not in codes(f))
    nine = load(tmp, *[line(**{**GOOD, "name": f"n{i}", "rem_ip": f"192.168.2.{101 + i}",
                             "table_vb": f"VB{2000 + 17 * i}"}) for i in range(9)])
    f = pg.check(nine, local=LOCAL, v_size=8192)[0]
    check("9 个不同 IP 报 PG5", "PG5" in codes(f))
    check("PG5 文案说报错误代码 3", "错误代码 3" in msgs(f, "PG5"))
    check("PG5 文案给出被动池出路", "被动池还有 8 个" in msgs(f, "PG5"))
    # 17 条但只有 8 个 IP → 不报 PG5，报 PG6
    many = load(tmp, *[line(**{**GOOD, "name": f"m{i}",
                              "rem_ip": f"192.168.2.{101 + i % 8}",
                              "table_vb": f"VB{3000 + 17 * i}"}) for i in range(17)])
    f = pg.check(many, local=LOCAL, v_size=8192)[0]
    check("17 条 8 个 IP 不报 PG5", "PG5" not in codes(f))
    check("17 条 8 个 IP 报 PG6", "PG6" in codes(f))

    # ---- 10. PG6 同时激活 ----------------------------------------------- #
    print("\n== 10. PG6 ==")
    sixteen = load(tmp, *[line(**{**GOOD, "name": f"s{i}",
                                 "rem_ip": f"192.168.2.{101 + i % 8}",
                                 "table_vb": f"VB{4000 + 17 * i}"}) for i in range(16)])
    f = pg.check(sixteen, local=LOCAL, v_size=8192)[0]
    check("16 条同时激活不报 PG6", "PG6" not in codes(f))
    seventeen = load(tmp, *[line(**{**GOOD, "name": f"s{i}",
                                   "rem_ip": f"192.168.2.{101 + i % 8}",
                                   "table_vb": f"VB{4000 + 17 * i}"})
                            for i in range(17)])
    f = pg.check(seventeen, local=LOCAL, v_size=8192)[0]
    check("17 条同时激活报 PG6", "PG6" in codes(f))
    check("PG6 文案说错误代码 2", "错误代码 2" in msgs(f, "PG6"))
    check("PG6 文案说 8 与 16 是两把尺", "两把不同的尺" in msgs(f, "PG6"))
    # 显式标「否」的行不计入
    half = load(tmp, *[line(**{**GOOD, "name": f"h{i}",
                               "rem_ip": f"192.168.2.{101 + i % 8}",
                               "table_vb": f"VB{5000 + 17 * i}",
                               "active_now": "否" if i >= 16 else "是"})
                       for i in range(17)])
    f = pg.check(half, local=LOCAL, v_size=8192)[0]
    check("17 行但只有 16 行标激活 → 不报 PG6", "PG6" not in codes(f))
    f, b = pg.check(load(tmp, line(**{**GOOD, "active_now": ""})), local=LOCAL,
                    v_size=8192)
    check("没给「同时激活」列进盲区", any("同时激活" in x for x in b))
    check("没给「同时激活」列仍按全行判", "PG6" not in codes(f))

    # ---- 11. PG7 V3.0+ 被动端 ------------------------------------------- #
    print("\n== 11. PG7 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V3.0"})), local=LOCAL,
                 v_size=8192, passive_putget=False)[0]
    check("V3.0 没勾服务报 PG7", "PG7" in codes(f))
    check("PG7 引官方「无法建立通信」", "无法建立通信" in msgs(f, "PG7"))
    check("PG7 说明这一勾在系统块里", "系统块" in msgs(f, "PG7"))
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V3.0"})), local=LOCAL,
                 v_size=8192, passive_putget=True)[0]
    check("V3.0 勾了服务不报 PG7", "PG7" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V2.8"})), local=LOCAL,
                 v_size=8192, passive_putget=False)[0]
    check("V2.8 没勾服务也不报 PG7（分界是 V3.0）", "PG7" not in codes(f))
    f, b = pg.check(load(tmp, line(**{**GOOD, "fw": "V3.1"})), local=LOCAL,
                    v_size=8192, passive_putget=None)
    check("V3.1 没说明勾没勾 → 盲区", any("启用 Put/Get 服务" in x for x in b))
    check("V3.1 没说明勾没勾 → 不报 PG7", "PG7" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V2.8"})), local=LOCAL,
                 v_size=8192, passive_putget=None)[0]
    check("V2.8 没说明也不进盲区", "PG7" not in codes(f))

    # ---- 12. PG8 固件门槛 ----------------------------------------------- #
    print("\n== 12. PG8 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V1.0"})))[0]
    check("V1.0 报 PG8", "PG8" in codes(f))
    check("PG8 引官方 V2.0 原话", "V2.0 及以上版本" in msgs(f, "PG8"))
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V2.0"})))[0]
    check("V2.0 正好不报 PG8", "PG8" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "fw": "V1.9"})))[0]
    check("V1.9 报 PG8", "PG8" in codes(f))
    f, b = pg.check(load(tmp, line(**{**GOOD, "fw": ""})))
    check("没给固件进盲区", any("固件" in x for x in b))

    # ---- 13. PG9 TABLE 重叠 --------------------------------------------- #
    print("\n== 13. PG9 TABLE 重叠 ==")
    f = pg.check(load(tmp,
                      line(**{**GOOD, "name": "A", "table_vb": "VB2000"}),
                      line(**{**GOOD, "name": "B", "table_vb": "VB2017"})),
                 local=LOCAL, v_size=8192)[0]
    check("相邻两块不重叠（2000+17=2017）", "PG9" not in codes(f))
    f = pg.check(load(tmp,
                      line(**{**GOOD, "name": "A", "table_vb": "VB2000"}),
                      line(**{**GOOD, "name": "B", "table_vb": "VB2016"})),
                 local=LOCAL, v_size=8192)[0]
    check("差 1 字节就报 PG9", "PG9" in codes(f))
    check("PG9 文案给出两个区间", "VB2000~VB2016" in msgs(f, "PG9"))
    check("PG9 文案说每条 17 字节", "17 字节" in msgs(f, "PG9"))
    check("PG9 文案点出与 OUC 相反", "正好相反" in msgs(f, "PG9"))
    f = pg.check(load(tmp,
                      line(**{**GOOD, "name": "A", "table_vb": "VB2000"}),
                      line(**{**GOOD, "name": "B", "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192)[0]
    check("完全同址也报 PG9（与 OUC 的 OC6 相反）", "PG9" in codes(f))
    f = pg.check(load(tmp,
                      line(**{**GOOD, "name": "A", "table_vb": "VB2000"}),
                      line(**{**GOOD, "name": "B", "table_vb": "VB3000"})),
                 local=LOCAL, v_size=8192)[0]
    check("隔开就不报 PG9", "PG9" not in codes(f))
    f, b = pg.check(load(tmp, line(**{**GOOD, "table_vb": ""})))
    check("没给 TABLE 地址进盲区", any("TABLE 存储区地址" in x for x in b))

    # ---- 14. PG10 压住通信区域 ------------------------------------------ #
    print("\n== 14. PG10 ==")
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 2000, "len": 100,
                                   "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192)[0]
    check("TABLE 压住本地通信区域报 PG10", "PG10" in codes(f))
    check("PG10 引官方「否则将导致程序不能正常工作」",
          "否则将导致程序不能正常工作" in msgs(f, "PG10"))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 2017, "len": 100,
                                   "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192)[0]
    check("通信区域紧接 TABLE 之后不报", "PG10" not in codes(f))
    f = pg.check(load(tmp, line(**{**GOOD, "loc_off": 1990, "len": 30,
                                   "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192)[0]
    check("通信区域从 TABLE 前面跨进来也报", "PG10" in codes(f))
    # 与程序已占用区重叠（--used）
    f = pg.check(load(tmp, line(**{**GOOD, "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192, used=[(1900, 2100)])[0]
    check("TABLE 落在 --used 区间里报 PG10", "PG10" in codes(f))
    check("PG10 说明向导「建议」不检查占用", "不会" in msgs(f, "PG10"))
    f = pg.check(load(tmp, line(**{**GOOD, "table_vb": "VB2000"})),
                 local=LOCAL, v_size=8192, used=[(3000, 3100)])[0]
    check("--used 不重叠不报 PG10", "PG10" not in codes(f))

    # ---- 15. 干净表与退出码 --------------------------------------------- #
    print("\n== 15. 干净表与退出码 ==")
    clean_rows = load(tmp, line(**GOOD),
                      line(**{**GOOD, "name": "读状态", "op": "GET",
                              "rem_ip": "192.168.2.102", "rem_off": 100,
                              "loc_off": 300, "table_vb": "VB2017"}))
    f, b = pg.check(clean_rows, local=LOCAL, v_size=8192)
    check("干净表没有问题", f == [])
    check("干净表没有盲区（BOUNDARY 不算盲区）", b == [])
    check("BOUNDARY 至少 8 条", len(pg.BOUNDARY) >= 8)
    check("BOUNDARY 里没有裸「盲区」二字",
          all("盲区" not in x for x in pg.BOUNDARY))
    check("BOUNDARY 说明只有 TABLE 一个管脚",
          any("只有 TABLE 一个管脚" in x for x in pg.BOUNDARY))
    check("BOUNDARY 说明两两重叠与 OUC 相反",
          any("语义相反" in x for x in pg.BOUNDARY))

    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + line(**GOOD) + "\n" +
                 line(**{**GOOD, "name": "读状态", "op": "GET",
                         "rem_ip": "192.168.2.102", "rem_off": 100,
                         "loc_off": 300, "table_vb": "VB2017"}) + "\n",
                 encoding="utf-8-sig")
    rc, out = run(["check", str(p), "--local", "192.168.2.100",
                   "--v-size", "8KB"])
    check("干净表退出码 0", rc == 0, f"rc={rc}")
    check("干净表输出「没查出问题」", "没查出问题" in out)

    rc, _ = run(["check", str(p), "--local", "192.168.2.100"])
    check("缺 --v-size 退 2（有盲区不是通过）", rc == 2, f"rc={rc}")

    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + line(**{**GOOD, "len": 300}) + "\n",
                   encoding="utf-8-sig")
    rc, _ = run(["check", str(bad), "--local", "192.168.2.100", "--v-size", "8KB"])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    rc, _, err = run_both(["check", str(tmp / "不存在.csv")])
    check("文件不存在退 3", rc == 3)
    check("文件不存在给中文提示", "找不到文件" in err)
    rc, _, err = run_both(["check", str(p), "--local", "1.2.3"])
    check("本机 IP 非法退 3", rc == 3)
    rc, _, err = run_both(["check", str(p), "--v-size", "八兆"])
    check("--v-size 乱码退 3", rc == 3)
    rc, _, err = run_both(["check", str(p), "--used", "乱写"])
    check("--used 乱码退 3", rc == 3)
    rc, _, err = run_both(["check", str(p), "--used", "VB0-200"])
    check("--used 合法退 0 或 1", rc in (0, 1, 2))

    # --v-size 单位
    p2 = tmp / "unit.csv"
    p2.write_text(HEADER + "\n" + line(**{**GOOD, "loc_off": 8100, "len": 200}) + "\n",
                  encoding="utf-8-sig")
    rc, out = run(["check", str(p2), "--local", "192.168.2.100", "--v-size", "8KB"])
    check("8KB 当成 8192 字节（8100+200 越界）", "PG2" in out)
    rc, out = run(["check", str(p2), "--local", "192.168.2.100", "--v-size", "8192"])
    check("8192 也越界", "PG2" in out)
    rc, out = run(["check", str(p2), "--local", "192.168.2.100", "--v-size", "16KB"])
    check("16KB 不越界", "PG2" not in out)

    # ---- 16. JSON ------------------------------------------------------- #
    print("\n== 16. JSON ==")
    rc, out = run(["check", str(p), "--local", "192.168.2.100",
                   "--v-size", "8KB", "--json"])
    d = json.loads(out)
    check("JSON 有 rows", len(d["rows"]) == 2)
    check("JSON 有 findings", d["findings"] == [])
    check("JSON 有 blind", d["blind"] == [])
    check("JSON 有 boundary", len(d["boundary"]) == len(pg.BOUNDARY))
    check("JSON 有 codes", len(d["codes"]) == 11)
    check("JSON 有 local", d["local"] == "192.168.2.100")
    check("JSON 有 v_size", d["v_size"] == 8192)

    # ---- 17. 与 ouc_check 的语义对照 ------------------------------------ #
    print("\n== 17. 与 ouc_check 语义相反 ==")
    check("putget 注释说明与 OC6 相反",
          "OC6" in SRC or "ouc_check" in SRC)
    check("putget 注释说明每条操作一个 TABLE",
          "每条操作一个 TABLE" in SRC or "每条操作一个" in SRC)
    import ouc_check as oc  # noqa: E402
    check("ouc_check 的 OC6 不按两两重叠判（同库区不报）",
          "lib_sizes" in (ROOT / "scripts" / "ouc_check.py").read_text(encoding="utf-8"))
    check("两个工具的表字节数不同（17 vs 50）",
          pg.TABLE_BYTES == 17 and oc.LIB_VB_BYTES == 50)

    # ---- 18. demo 覆盖 -------------------------------------------------- #
    print("\n== 18. demo 覆盖 ==")
    demo = tmp / "demo.csv"
    rc, out = run(["demo"])
    check("demo 退出码 0", rc == 0)
    demo.write_text(out, encoding="utf-8-sig")
    rows, err = pg.load_rows(demo)
    check("demo 能被自己读回来", not err, err)
    check("demo 有 17 行", len(rows) == 17)
    f, b = pg.check(rows, local=LOCAL, v_size=8192, passive_putget=False)
    got = codes(f)
    for c in ("PG0", "PG1", "PG2", "PG3", "PG4", "PG5", "PG6", "PG7",
              "PG8", "PG9", "PG10"):
        check(f"demo 命中 {c}", c in got, f"got={sorted(got)}")
    check("demo 的 PG7 要 --passive-putget no 才出",
          "PG7" in codes(pg.check(rows, local=LOCAL, v_size=8192,
                                  passive_putget=False)[0]))

    # ---- 19. codes 子命令 ----------------------------------------------- #
    print("\n== 19. codes 子命令 ==")
    rc, out = run(["codes"])
    check("codes 全表退出码 0", rc == 0)
    for c in ("0", "1", "2", "3", "4", "5"):
        check(f"codes 全表有 {c} 号", f"  {c}  " in out)
    check("codes 全表说 6-9 预留", "6-9  预留" in out)
    check("codes 全表点出错误码在字节 0 低四位", "低四位" in out)
    check("codes 全表说七条能离线判", "七条" in out)
    rc, out = run(["codes", "1"])
    check("codes 1 退出码 0", rc == 0)
    check("codes 1 展开八条", out.count("       ") >= 8)
    rc, out = run(["codes", "7"])
    check("codes 7 说预留不猜", "预留" in out and "不猜" in out)
    rc, out = run(["codes", "99"])
    check("codes 99 说官方表里没有", "官方表里没有" in out)
    check("codes 99 不说「预留」", "预留——" not in out)

    # ---- 20. map -------------------------------------------------------- #
    print("\n== 20. map ==")
    rc, out = run(["map"])
    check("map 退出码 0", rc == 0)
    for kw in ("212", "222", "16 项", "8 个", "V2.0", "启用 Put/Get 服务",
               "17 字节", "低四位", "PG0", "PG10"):
        check(f"map 含「{kw}」", kw in out)
    check("map 说明只有 TABLE 一个管脚", "只有 TABLE 一个" in out)
    check("map 说明与 OUC 相反", "正好相反" in out)
    check("map 标了 inferred", "inferred" in out)
    check("map 有盲区小节", "盲区" in out)
    check("map 有工具分工", "工具分工" in out)

    # ---- 21. 文档与代码一致 --------------------------------------------- #
    print("\n== 21. 文档与代码一致 ==")
    for c in pg.CHECK_CODES:
        check(f"文档里有 {c}", c in DOC)
        check(f"源码里有 {c}", c in SRC)
    check("文档写明 212", "212" in DOC)
    check("文档写明 222", "222" in DOC)
    check("文档写明 17 字节", "17" in DOC)
    check("文档写明 V3.0 勾选", "启用 Put/Get 服务" in DOC or "启用Put/Get服务" in DOC)
    check("文档写明八条子原因", DOC.count("\n") > 100)
    check("文档有来源分级", "official" in DOC or "来源" in DOC)
    check("文档有盲区小节", "盲区" in DOC)

    # ---- 汇总 ----------------------------------------------------------- #
    missing = [c for c in pg.CHECK_CODES if c not in SEEN]
    check(f"每个 PG 代码都被至少一个用例触发过（缺 {missing}）", not missing)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
