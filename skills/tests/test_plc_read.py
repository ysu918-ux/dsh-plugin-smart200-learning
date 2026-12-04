#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_plc_read.py —— 钉住只读客户端的离线层（不联网、不需要 snap7、不碰 PLC）。

只读工具最怕的不是"读不出来"，是**读出来了但解释错**。`VW100` 在符号表里可能是
INT 也可能是 WORD，`VD200` 可能是 DINT/DWORD/REAL——工具若替用户挑一种，
用户会把它当唯一答案。所以这里钉三件事：

  1. 地址写法**有歧义就拒绝**，不猜（`V100` 到底是 VB100 还是 VW100 的笔误？）；
  2. 值的解释**把说得通的读法全给出来**，不替人定类型；
  3. 分块规划正确（相邻合并、超限拆分、V 区走 DB1 而 I/Q/M 不走）。

另外钉一条结构性约束：**模块里不许存在任何写入入口**。
不是"默认不写"，是代码里根本没有——这条用 `hasattr` 直接断言，防止以后有人顺手加。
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


import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import plc_read as pr  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def rejects(text: str) -> bool:
    try:
        pr.parse_address(text)
        return False
    except pr.AddrError:
        return True


def main() -> int:
    # ---- 1. 地址解析：各区域与宽度 ---------------------------------------- #
    p = pr.parse_address("VW100")
    check("VW100 → V 区 / DB1 / 偏移 100 / 2 字节",
          (p.area, p.db, p.offset, p.width) == (pr.AREA_DB, 1, 100, 2), str(p))
    check("V 区固定走 DB1", p.db == 1)

    p = pr.parse_address("VB0")
    check("VB0 → 1 字节", (p.width, p.offset) == (1, 0), str(p))
    p = pr.parse_address("VD200")
    check("VD200 → 4 字节", (p.width, p.offset) == (4, 200), str(p))

    for addr, area in (("I0.0", pr.AREA_PE), ("Q0.1", pr.AREA_PA),
                       ("M10.2", pr.AREA_MK)):
        q = pr.parse_address(addr)
        check(f"{addr} → 区域码 0x{area:02x}", q.area == area, str(q))
        check(f"{addr} 不走 DB（db=0）", q.db == 0, str(q.db))

    p = pr.parse_address("V100.3")
    check("V100.3 → 位地址，width=1，bit=3",
          (p.width, p.bits) == (1, 3), str(p))
    check("位地址的 is_bit 为真", p.is_bit)

    # ---- 2. 定时器 / 计数器 ------------------------------------------------ #
    p = pr.parse_address("T37")
    check("T37 → TM 区 / 2 字节", (p.area, p.width) == (pr.AREA_TM, 2), str(p))
    p = pr.parse_address("C0")
    check("C0 → CT 区 / 2 字节", (p.area, p.width) == (pr.AREA_CT, 2), str(p))
    check("C0 的偏移是 0 不是 1", p.offset == 0, str(p.offset))

    # ---- 3. 有歧义就拒绝，不猜 -------------------------------------------- #
    check("拒绝 V100（缺尺寸字母）", rejects("V100"))
    check("拒绝 VW100.3（尺寸字母 + 位号混写）", rejects("VW100.3"))
    check("拒绝 T37.0（T 区没有位）", rejects("T37.0"))
    check("拒绝 X1（不存在的区域）", rejects("X1"))
    check("拒绝 VW100:FOO（不认识的类型）", rejects("VW100:FOO"))
    check("拒绝空串", rejects(""))
    check("拒绝 VW-1", rejects("VW-1"))
    check("拒绝 IB256.9（位号只到 7）", rejects("IB256.9"))

    p = pr.parse_address("VW100:WORD")
    check("类型后缀生效（VW100:WORD）", p.type_hint == "WORD", str(p.type_hint))
    check("小写地址也认（vw100）", pr.parse_address("vw100").width == 2)

    # ---- 4. 取值：符号位与字节序 ------------------------------------------ #
    check("INT 0xFFFF = -1（有符号）", pr.decode(b"\xff\xff", "INT") == -1)
    check("WORD 0xFFFF = 65535（无符号）", pr.decode(b"\xff\xff", "WORD") == 65535)
    check("DINT 0xFFFFFFFF = -1", pr.decode(b"\xff\xff\xff\xff", "DINT") == -1)
    check("DWORD 0xFFFFFFFF = 4294967295",
          pr.decode(b"\xff\xff\xff\xff", "DWORD") == 4294967295)
    check("大端：0x0102 读 INT 得 258", pr.decode(b"\x01\x02", "INT") == 258)
    check("REAL 0x41C80000 = 25.0",
          abs(pr.decode(bytes.fromhex("41C80000"), "REAL") - 25.0) < 1e-9)
    check("REAL 负数（0xC1C80000 = -25.0）",
          abs(pr.decode(bytes.fromhex("C1C80000"), "REAL") + 25.0) < 1e-9)
    check("BYTE 0xFF = 255", pr.decode(b"\xff", "BYTE") == 255)

    for bit in range(8):
        raw = bytes([1 << bit])
        check(f"BOOL 位 {bit} 从 0x{1 << bit:02x} 取出为真",
              pr.decode(raw, "BOOL", bit) is True)
    check("BOOL 位取错则为假（0x08 的 bit2）",
          pr.decode(b"\x08", "BOOL", 2) is False)

    # ---- 5. describe：不替用户定类型 -------------------------------------- #
    d = pr.describe(b"\x01\x02", 2)
    check("2 字节同时给 INT 和 WORD", "INT" in d and "WORD" in d, str(d))
    d = pr.describe(bytes.fromhex("41C80000"), 4)
    check("4 字节同时给 DINT / DWORD / REAL",
          {"DINT", "DWORD", "REAL"} <= set(d), str(d))
    check("REAL 在 describe 里保留 6 位", d["REAL"] == 25.0, str(d["REAL"]))
    d = pr.describe(b"\x08", 1, 3)
    check("位地址只给 BOOL", list(d) == ["hex", "BOOL"], str(list(d)))
    d = pr.describe(b"\x08", 1)
    check("字节地址只给 BYTE", list(d) == ["hex", "BYTE"], str(list(d)))
    check("hex 是大写带空格的原始字节",
          pr.describe(b"\xde\xad", 2)["hex"] == "DE AD",
          pr.describe(b"\xde\xad", 2)["hex"])

    # ---- 6. 分块规划 ------------------------------------------------------ #
    pts = [pr.parse_address(a) for a in ("VW0", "VW2", "VW4", "VW100")]
    spans = pr.plan_spans(pts)
    check("相邻的 VW0/VW2/VW4 合并成一次读", len(spans) == 2, str(len(spans)))
    check("合并后起始 0 长度 6",
          (spans[0].start, spans[0].size) == (0, 6), str(spans[0]))
    check("合并后含 3 个点", len(spans[0].points) == 3)
    check("远端的 VW100 单独一次",
          (spans[1].start, spans[1].size) == (100, 2), str(spans[1]))

    check("max_span 收紧后会拆开",
          len(pr.plan_spans(pts, max_span=4)) == 3,
          str(len(pr.plan_spans(pts, max_span=4))))

    far = [pr.parse_address("VW0"), pr.parse_address("VW100")]
    check("间隔超过 gap 不合并", len(pr.plan_spans(far, gap=8)) == 2)

    mixed = [pr.parse_address(a) for a in ("I0.0", "Q0.1", "M10.2", "VW0")]
    check("不同区域一定分开读", len(pr.plan_spans(mixed)) == 4,
          str([s.area_name for s in pr.plan_spans(mixed)]))
    check("V 区 span 带 db=1，其余 db=0",
          all((s.db == 1) == (s.area == pr.AREA_DB) for s in pr.plan_spans(mixed)))

    wide = [pr.parse_address("VD200")]
    try:
        pr.plan_spans(wide, max_span=2)
        check("点比 max_span 宽时报错", False, "没报错")
    except ValueError:
        check("点比 max_span 宽时报错", True)

    many = [pr.parse_address(f"VW{i * 2}") for i in range(100)]
    check("100 个连续点合并成 1 次读", len(pr.plan_spans(many)) == 1,
          str(len(pr.plan_spans(many))))
    check("合并后总长度 200 字节（正好等于上限）",
          pr.plan_spans(many)[0].size == 200, str(pr.plan_spans(many)[0].size))

    # ---- 7. 点表 CSV ------------------------------------------------------ #
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "points.csv"
        csv_path.write_text(
            "地址,名称,类型,注释\n"
            "VW100,温度,INT,车间\n"
            "VD200 压力,压力,REAL,带说明的单元格\n"
            "M10.2,运行标志,BOOL,\n"
            "常量(正数),无地址,,\n"
            "V999,缺尺寸,,应跳过\n"
            "T37,定时器,TIMER,\n",
            encoding="utf-8")
        pts, skipped = pr.points_from_csv(csv_path)
        raws = [p.raw for p in pts]
        check("点表读出 4 个可读地址", len(pts) == 4, str(raws))
        check("能从带说明的单元格里抠出地址",
              any(p.raw == "VD200" for p in pts), str(raws))
        check("「常量(正数)」被跳过", any("常量" in s["addr"] for s in skipped),
              str(skipped))
        check("缺尺寸字母的行被跳过并记原因",
              any(s["addr"] == "V999" and "缺尺寸" in s["why"] for s in skipped),
              str(skipped))
        check("T37 能读", any(p.raw == "T37" for p in pts), str(raws))

        csv_en = Path(td) / "en.csv"
        csv_en.write_text("Address,Name\nVW0,x\n", encoding="utf-8")
        pts_en, _ = pr.points_from_csv(csv_en)
        check("英文列名 Address 也认", len(pts_en) == 1, str(len(pts_en)))

        csv_bad = Path(td) / "bad.csv"
        csv_bad.write_text("名字,值\n温度,1\n", encoding="utf-8")
        pts_bad, skipped_bad = pr.points_from_csv(csv_bad)
        check("没有地址列时全部跳过", not pts_bad and len(skipped_bad) == 1,
              f"{pts_bad} / {skipped_bad}")

    # ---- 8. 结构性约束：模块里不许有写入入口 ------------------------------ #
    for forbidden in ("write", "write_area", "force", "plc_stop", "plc_start",
                      "download", "upload", "write_tag", "write_multi_vars"):
        check(f"模块没有 {forbidden} 入口", not hasattr(pr, forbidden))
    src = (ROOT / "scripts" / "plc_read.py").read_text(encoding="utf-8")
    for token in ("write_area(", "plc_stop(", "force_bit(", "download(",
                  "write_multi_vars("):
        check(f"源码里不出现 {token}", token not in src)

    # ---- 9. 自检失败就不硬试 ---------------------------------------------- #
    orig = pr.precheck
    try:
        pr.precheck = lambda host, timeout=2.0: {
            "ok": False, "code": "s7_service_refused",
            "title": "PLC 在协议层拒绝 S7 服务", "action": "去勾 Put/Get"}
        rc = pr._guard("192.0.2.1", skip=False)
        check("自检不过时 _guard 返回 3（缺依赖算输入错）", rc == 3, str(rc))
        check("--no-precheck 时跳过自检", pr._guard("192.0.2.1", skip=True) is None)
        pr.precheck = lambda host, timeout=2.0: {"ok": True, "pdu_hint": 480}
        check("自检通过时 _guard 放行", pr._guard("192.0.2.1", skip=False) is None)
    finally:
        pr.precheck = orig

    # ---- 10. CLI：地址写错不该去连设备 ------------------------------------ #
    rc = pr.main(["read", "192.0.2.1", "V100"])
    check("CLI 地址写错返回 3（没连设备）", rc == 3, str(rc))
    rc = pr.main(["read", "192.0.2.1", "VW100", "X1"])
    check("CLI 一坏一好也返回 3", rc == 3, str(rc))

    # ---- 11. 输入顺序：不合格的输入一律在联网前挡掉 ---------------------- #
    # 这一组是本轮修的 bug：以前 `points` 是先自检、先连接，然后才去解析 CSV，
    # 于是"点表里没有可读地址"这种纯格式问题也要碰一次 PLC 才能报出来。
    import contextlib
    import io
    import json

    calls: list[str] = []
    orig_pre, orig_conn, orig_csv = pr.precheck, pr.connect, pr.points_from_csv
    orig_area, orig_read = pr._area_const, pr.read_points

    class FakeCli:
        """假客户端：只实现只读接口，用来验证调用顺序与输出结构。"""

        def __init__(self, fail_at: int | None = None):
            self.fail_at = fail_at
            self.reads: list[tuple] = []

        def read_area(self, area, db, start, size):
            self.reads.append((area, db, start, size))
            if self.fail_at is not None and start == self.fail_at:
                raise RuntimeError("模拟分块读失败")
            return b"\x01" * size

        def disconnect(self):
            calls.append("disconnect")

    def wire(pts, skipped, cli):
        pr.precheck = lambda host, timeout=2.0: (calls.append("precheck")
                                                 or {"ok": True})
        pr.connect = lambda host, **kw: (calls.append("connect") or cli)
        pr.points_from_csv = lambda path: (pts, skipped)
        pr._area_const = lambda area: area

    try:
        # (a) 空点表：连预检都不该跑
        calls.clear()
        wire([], [{"row": 2, "addr": "", "why": "没有地址列"}], FakeCli())
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "empty.csv"
            csv_path.write_text("地址,名称\n,空\n", encoding="utf-8")
            rc = pr.main(["points", "192.0.2.1", str(csv_path), "--json"])
        check("空点表返回 3", rc == 3, str(rc))
        check("空点表时 0 次预检、0 次连接", calls == [], str(calls))

        # (b) max_span 非法：也是纯计算，不该连
        calls.clear()
        wire([pr.parse_address("VW0")], [], FakeCli())
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "ok.csv"
            csv_path.write_text("地址,名称\nVW0,x\n", encoding="utf-8")
            rc = pr.main(["points", "192.0.2.1", str(csv_path),
                          "--max-span", "0"])
        check("--max-span 0 返回 3", rc == 3, str(rc))
        check("--max-span 非法时 0 次连接", calls == [], str(calls))

        # (c) 点比单次上限宽：分块规划在联网前就会拒绝
        calls.clear()
        wire([pr.parse_address("VD200")], [], FakeCli())
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "wide.csv"
            csv_path.write_text("地址,名称\nVD200,x\n", encoding="utf-8")
            rc = pr.main(["points", "192.0.2.1", str(csv_path),
                          "--max-span", "2"])
        check("点宽于 --max-span 返回 3", rc == 3, str(rc))
        check("点宽于上限时 0 次连接", calls == [], str(calls))

        # (d) 部分失败：JSON 必须同时保留成功值、失败明细与跳过的行
        calls.clear()
        cli = FakeCli(fail_at=100)
        wire([pr.parse_address("VB1"), pr.parse_address("VB100")],
             [{"row": 9, "addr": "常量(正数)", "why": "不像绝对地址"}], cli)
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "mix.csv"
            csv_path.write_text("地址,名称\nVB1,a\nVB100,b\n", encoding="utf-8")
            with contextlib.redirect_stdout(buf):
                rc = pr.main(["points", "192.0.2.1", str(csv_path), "--json"])
        payload = json.loads(buf.getvalue())
        check("部分失败退出码 1", rc == 1, str(rc))
        check("部分失败 status=partial", payload.get("status") == "partial",
              str(payload.get("status")))
        check("成功值仍在 values 里", "VB1" in payload.get("values", {}),
              str(list(payload.get("values", {}))))
        check("失败明细保留在 errors 里（不再只剩成功值）",
              len(payload.get("errors", [])) == 1
              and payload["errors"][0]["addr"] == "VB100",
              str(payload.get("errors")))
        check("错误里带出错的分块，能定位是哪一段",
              payload["errors"][0].get("span", {}).get("start") == 100,
              str(payload["errors"][0].get("span")))
        check("跳过的行仍在 skipped 里",
              len(payload.get("skipped", [])) == 1,
              str(payload.get("skipped")))
        check("spans 与 points 计数都在",
              payload.get("spans") == 2 and payload.get("points") == 2,
              f"{payload.get('spans')} / {payload.get('points')}")

        # (e) 全成功：status=ok，且只连一次
        calls.clear()
        wire([pr.parse_address("VW0")], [], FakeCli())
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "one.csv"
            csv_path.write_text("地址,名称\nVW0,x\n", encoding="utf-8")
            with contextlib.redirect_stdout(buf):
                rc = pr.main(["points", "192.0.2.1", str(csv_path), "--json"])
        payload = json.loads(buf.getvalue())
        check("全部成功退出码 0 且 status=ok",
              rc == 0 and payload.get("status") == "ok",
              f"{rc} / {payload.get('status')}")
        check("正常路径只预检 1 次、连接 1 次",
              calls.count("precheck") == 1 and calls.count("connect") == 1,
              str(calls))
        check("正常路径读完会断开", calls.count("disconnect") == 1, str(calls))

        # (f) read 子命令的 JSON 同样带 errors
        calls.clear()
        wire([pr.parse_address("VB1"), pr.parse_address("VB100")], [],
             FakeCli(fail_at=100))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pr.main(["read", "192.0.2.1", "VB1", "VB100", "--json"])
        payload = json.loads(buf.getvalue())
        check("read --json 也带 status/errors",
              payload.get("status") == "partial" and payload.get("errors"),
              str(payload.get("status")))
        check("read 部分失败退出码 1", rc == 1, str(rc))
    finally:
        pr.precheck, pr.connect, pr.points_from_csv = orig_pre, orig_conn, orig_csv
        pr._area_const, pr.read_points = orig_area, orig_read

    # ---- 12. 三态口径本身 ------------------------------------------------ #
    check("无错误 → ok", pr._status({"VB1": {}}, []) == "ok")
    check("有错有值 → partial", pr._status({"VB1": {}}, [{"addr": "VB2"}]) == "partial")
    check("有错无值 → failed", pr._status({}, [{"addr": "VB2"}]) == "failed")

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
