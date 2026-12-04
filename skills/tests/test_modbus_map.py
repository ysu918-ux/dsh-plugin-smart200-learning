#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_modbus_map.py —— Modbus 点表映射与核对回归（纯离线）。

钉五类事：

1. **映射公式必须按官方口径**：`40001 ~ 4xxxx` → `T ~ T+2*(xxxx-1)`，T=HoldStart。
   换 HoldStart，同一张点表指向的 V 地址必须整体平移——这是最容易被「40001 就是 VW0」带错的地方。
2. **三种地址写法等价**（`40001` / `400001` / `4:1`），而**裸数字必须拒绝**
   （可能是报文偏移，也可能是 00001，猜错比报错更害人）。
3. **官方那几条硬限制要真报**：库数据区 781 字节不可重叠（且**汇总成一条**不刷屏）、
   功能 15 的字节边界与 8 的倍数、功能 3/16 单次 120 字、MaxHold 按字不按字节。
4. **32 位类型占两个寄存器**：会压到下一个点（M5），且没写字节序要提示（M6）。
5. **不知道就不查**：没给 V 区大小，越界不查，退出码必须是 2 而不是 0。

跑法：python tests/test_modbus_map.py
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
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import modbus_map as mb  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "modbus-mapping.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "modbus_map.py").read_text(encoding="utf-8")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    return {f["code"] for f in findings}


def pt(address: str, type_name: str = "", order: str = "", function=None,
       name: str = "t", line: int = 2) -> dict:
    return {"line": line, "name": name, "address": address, "raw_type": type_name,
            "type": mb.norm_type(type_name), "order": order, "function": function}


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = mb.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def main() -> int:
    # ---- 1. 地址解析：三种写法等价，裸数字拒绝 ---------------------- #
    check("40001 → (4 区, 第 0 个)", mb.parse_modbus("40001") == ("4", 0))
    check("400001 → (4 区, 第 0 个)（6 位约定）", mb.parse_modbus("400001") == ("4", 0))
    check("4:1 → (4 区, 第 0 个)", mb.parse_modbus("4:1") == ("4", 0))
    check("4:5 → (4 区, 第 4 个)", mb.parse_modbus("4:5") == ("4", 4))
    check("00001 → (0 区, 第 0 个)", mb.parse_modbus("00001") == ("0", 0))
    check("10001 → (1 区, 第 0 个)", mb.parse_modbus("10001") == ("1", 0))
    check("30056 → (3 区, 第 55 个)", mb.parse_modbus("30056") == ("3", 55))
    check("裸数字 1 拒绝", mb.parse_modbus("1") is None)
    check("裸数字 400 拒绝", mb.parse_modbus("400") is None)
    check("40000（序号 0）拒绝", mb.parse_modbus("40000") is None)
    check("5 区不存在，拒绝", mb.parse_modbus("50001") is None)
    check("空串拒绝", mb.parse_modbus("") is None)
    check("中文冒号也认（4：1）", mb.parse_modbus("4：1") == ("4", 0))

    # ---- 2. 映射到 PLC 地址 ----------------------------------------- #
    check("00001 → Q0.0", mb.to_plc("0", 0, 0) == "Q0.0")
    check("00009 → Q1.0", mb.to_plc("0", 8, 0) == "Q1.0")
    check("00010 → Q1.1", mb.to_plc("0", 9, 0) == "Q1.1")
    check("10001 → I0.0", mb.to_plc("1", 0, 0) == "I0.0")
    check("30001 → AIW0", mb.to_plc("3", 0, 0) == "AIW0")
    check("30002 → AIW2", mb.to_plc("3", 1, 0) == "AIW2")
    check("HoldStart=0 时 40001 → VW0", mb.to_plc("4", 0, 0) == "VW0")
    check("HoldStart=1000 时 40001 → VW1000", mb.to_plc("4", 0, 1000) == "VW1000")
    check("HoldStart=1000 时 40002 → VW1002", mb.to_plc("4", 1, 1000) == "VW1002")

    check("modbus_of 反向：(4,0) → 40001", mb.modbus_of("4", 0) == "40001")
    check("modbus_of 反向：(0,0) → 00001", mb.modbus_of("0", 0) == "00001")
    check("modbus_of 反向：(3,55) → 30056", mb.modbus_of("3", 55) == "30056")

    # ---- 3. 类型归一与寄存器数 -------------------------------------- #
    check("Int16 → INT", mb.norm_type("Int16") == "INT")
    check("UInt16 → WORD", mb.norm_type("UInt16") == "WORD")
    check("Int32 → DINT", mb.norm_type("Int32") == "DINT")
    check("Float32 → REAL", mb.norm_type("Float32") == "REAL")
    check("中文「浮点数」→ REAL", mb.norm_type("浮点数") == "REAL")
    check("认不出返回 None", mb.norm_type("Quantum") is None)
    check("INT 占 1 个寄存器", mb.registers_of("INT") == 1)
    check("DINT 占 2 个寄存器", mb.registers_of("DINT") == 2)
    check("REAL 占 2 个寄存器", mb.registers_of("REAL") == 2)
    check("BOOL 不占整寄存器（按 1 算）", mb.registers_of("BOOL") == 1)

    # ---- 4. 干净点表无发现 ------------------------------------------ #
    clean = [pt("00001", "Bool", function=1, name="启动"),
             pt("40001", "Int16", function=3, name="设定"),
             pt("40002", "Int16", function=3, name="实际"),
             pt("40003", "Int32", "CDAB", function=3, name="产量")]
    f, mapping = mb.check(clean, hold_start=1000, max_hold=100, station=3, v_size_kb=16)
    check("干净点表无发现", f == [], str(codes(f)))
    check("映射表条数与点表一致", len(mapping) == 4)
    check("40003 映射到 VW1004（不是 VW1006）",
          mapping[3]["plc"] == "VW1004", mapping[3]["plc"])

    # ---- 5. 各条规则逐个触发 ---------------------------------------- #
    f, _ = mb.check([pt("1", "Int16")])
    check("M0 裸数字报错", "M0" in codes(f))

    f, _ = mb.check([pt("00001", "Bool", function=3)])
    check("M1 用功能码 3 读线圈报错", "M1" in codes(f))

    f, _ = mb.check([pt("00001", "Bool", function=1)])
    check("M1 功能码 1 读线圈合法", "M1" not in codes(f))

    f, _ = mb.check([pt("00257", "Bool", function=1)])
    check("M2 线圈 257 越界报错", "M2" in codes(f))

    f, _ = mb.check([pt("30057", "Int16", function=4)])
    check("M2 AI 第 57 字越界报错", "M2" in codes(f))

    f, _ = mb.check([pt("30056", "Int16", function=4)])
    check("M2 AI 第 56 字合法（边界）", "M2" not in codes(f))

    f, _ = mb.check([pt("42000", "Int16", function=3)], hold_start=1000, v_size_kb=16)
    check("M3 映射到 VW4998 时 16 KB 内不报（边界）", "M3" not in codes(f), str(codes(f)))

    f, _ = mb.check([pt("48200", "Int16", function=3)], hold_start=0, v_size_kb=16)
    check("M3 映射到 VW16398 超出 16 KB 报错", "M3" in codes(f), str(codes(f)))

    f, _ = mb.check([pt("40001", "Int16", function=3)], hold_start=1000, library=1000)
    m4 = [x for x in f if x["code"] == "M4"]
    check("M4 与库数据区重叠报 ERROR", len(m4) == 1 and m4[0]["severity"] == "ERROR")

    many = [pt(f"4{i:04d}", "Int16", function=3, line=i + 2) for i in range(1, 6)]
    f, _ = mb.check(many, hold_start=1000, library=1000)
    check("M4 多个点重叠只汇总一条（不逐点刷屏）",
          len([x for x in f if x["code"] == "M4"]) == 1,
          str(len([x for x in f if x["code"] == "M4"])))

    f, _ = mb.check([pt("40001", "Int16", function=3)], hold_start=2000, library=1000)
    check("M4 不重叠时不报", "M4" not in codes(f))

    f, _ = mb.check([pt("40001", "Int32", "CDAB", function=3, name="双字"),
                     pt("40002", "Int16", function=3, name="被压", line=3)])
    check("M5 32 位压到下一个点报重叠", "M5" in codes(f))

    f, _ = mb.check([pt("40001", "Int32", "CDAB", function=3, name="双字"),
                     pt("40003", "Int16", function=3, name="紧邻", line=3)])
    check("M5 紧邻不重叠（40003 正好在双字之后）", "M5" not in codes(f), str(codes(f)))

    f, _ = mb.check([pt("40001", "Float32", function=3)])
    check("M6 32 位没写字节序报 WARN", any(x["code"] == "M6" and x["severity"] == "WARN" for x in f))

    f, _ = mb.check([pt("40001", "Float32", "XYZW", function=3)])
    check("M6 字节序写法认不出报 WARN", "M6" in codes(f))

    f, _ = mb.check([pt("40001", "Float32", "CDAB", function=3)])
    check("M6 写了合法字节序不报", "M6" not in codes(f))

    symbols = [{"name": "温度", "addr": "VW1000", "type": "REAL"}]
    f, _ = mb.check([pt("40001", "Int16", function=3)], hold_start=1000, symbols=symbols)
    check("M7 点表 Int16 读 VW1000 而 PLC 是 REAL 报 ERROR",
          any(x["code"] == "M7" and x["severity"] == "ERROR" for x in f))

    f, _ = mb.check([pt("40001", "Float32", "ABCD", function=3)],
                    hold_start=1000, symbols=symbols)
    check("M7 类型一致时不报", "M7" not in codes(f))

    f, _ = mb.check([pt("40009", "Int16", function=3)], hold_start=1000, symbols=symbols)
    check("M13 地址不在符号表只报 INFO",
          any(x["code"] == "M13" and x["severity"] == "INFO" for x in f))

    # 功能 15：起点非字节边界 + 点数非 8 的倍数
    f, _ = mb.check([pt("00003", "Bool", function=15)])
    check("M8 功能 15 起点非字节边界报 ERROR",
          any(x["code"] == "M8" and x["severity"] == "ERROR" for x in f))
    check("M8 功能 15 点数非 8 的倍数报 WARN",
          any(x["code"] == "M8" and x["severity"] == "WARN" for x in f))

    eight = [pt(f"0000{i}", "Bool", function=15, line=i + 1) for i in range(9, 17)]
    f, _ = mb.check(eight)
    check("M8 从 00009 起 8 个点合法（起点与点数都满足）", "M8" not in codes(f), str(codes(f)))

    nine = [pt(f"0000{i}", "Bool", function=15, line=i + 1) for i in range(9, 18)]
    f, _ = mb.check(nine)
    check("M8 9 个点报「不是 8 的倍数」", "M8" in codes(f))

    # 120 字上限
    wide = [pt(f"4{i:04d}", "Int16", function=3, line=i + 1) for i in range(1, 122)]
    f, _ = mb.check(wide)
    check("M9 连续 121 个寄存器报「超过 120 字」", "M9" in codes(f), str(codes(f)))

    ok120 = [pt(f"4{i:04d}", "Int16", function=3, line=i + 1) for i in range(1, 121)]
    f, _ = mb.check(ok120)
    check("M9 正好 120 个寄存器不报（边界）", "M9" not in codes(f))

    f, _ = mb.check([pt("40020", "Int16", function=3)], max_hold=10)
    check("M10 超出 MaxHold 报错", "M10" in codes(f))

    f, _ = mb.check([pt("40010", "Int16", function=3)], max_hold=10)
    check("M10 正好第 10 个寄存器不报（边界）", "M10" not in codes(f))

    f, _ = mb.check([pt("40001", "Int16")], station=0)
    check("M11 站号 0 报错", "M11" in codes(f))

    f, _ = mb.check([pt("40001", "Int16")], station=248)
    check("M11 站号 248 报错", "M11" in codes(f))

    f, _ = mb.check([pt("40001", "Int16")], station=247)
    check("M11 站号 247 合法（边界）", "M11" not in codes(f))

    f, _ = mb.check([pt("00200", "Bool", function=1)], max_iq=188)
    check("M12 I 点超过 MaxIQ 报 WARN", "M12" in codes(f))

    f, _ = mb.check([pt("00188", "Bool", function=1)], max_iq=188)
    check("M12 第 188 点合法（边界）", "M12" not in codes(f))

    # ---- 6. CLI 退出码与参数校验 ------------------------------------ #
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        good = tmpfile(tmp, "good.csv",
                       "名称,地址,数据类型,字节序,功能码\n设定,40001,Int16,,3\n")
        broken = tmpfile(tmp, "broken.csv",
                         "名称,地址,数据类型\n裸,1,Int16\n")
        empty = tmpfile(tmp, "empty.csv", "")

        rc, _ = run(["check", str(good), "--hold-start", "1000"])
        check("干净但没给 V 区大小 → 退出码 2", rc == 2, f"rc={rc}")

        rc, _ = run(["check", str(good), "--hold-start", "1000", "--v-size", "16"])
        check("干净且查了越界 → 退出码 0", rc == 0, f"rc={rc}")

        rc, _ = run(["check", str(broken), "--v-size", "16"])
        check("有问题 → 退出码 1", rc == 1)

        rc, _ = run(["check", str(tmp / "没有.csv")])
        check("文件不存在 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(empty)])
        check("空点表 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(good), "--hold-start", "1001"])
        check("--hold-start 奇数 → 退出码 3（必须字对齐）", rc == 3)

        rc, _ = run(["check", str(good), "--hold-start", "-2"])
        check("--hold-start 负数 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(good), "--max-hold", "0"])
        check("--max-hold 为 0 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(good), "--v-size", "0"])
        check("--v-size 为 0 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(good), "--library", "-1"])
        check("--library 负数 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(good), "--max-iq", "0"])
        check("--max-iq 为 0 → 退出码 3", rc == 3)

        rc, out = run(["check", str(good), "--hold-start", "1000", "--v-size", "16", "--json"])
        payload = json.loads(out)
        check("--json 含 points/mapping/findings/blind/stats/boundary",
              set(payload) == {"points", "mapping", "findings", "blind",
                               "stats", "boundary"},
              str(set(payload)))
        check("--json 的 boundary 就是 BOUNDARY 本身",
              payload["boundary"] == list(mb.BOUNDARY), str(payload["boundary"])[:200])
        # 给了 --v-size 但没给 --library：判不了的理由得能从 JSON 里读到
        check("--json 的 blind 说出了哪一项没查",
              isinstance(payload["blind"], list) and payload["blind"]
              and any("库数据区" in x for x in payload["blind"]), str(payload.get("blind")))
        check("--json 的 mapping 里 40001 落到 VW1000",
              payload["mapping"][0]["plc"] == "VW1000", str(payload["mapping"][0]))

        rc, out = run(["map", str(good), "--hold-start", "1000"])
        check("map 子命令只出映射表", rc in (0, 2) and "VW1000" in out, out[:200])

        # 没给 --v-size：M3 越界没查，这一条也得进 blind，不能只在终端说
        rc, out = run(["check", str(good), "--hold-start", "1000", "--json"])
        payload = json.loads(out)
        check("没给 --v-size 时退 2（判不了）", rc == 2, str(rc))
        check("blind 说清是 V 区大小没给",
              any("V 区大小" in x for x in payload["blind"]), str(payload.get("blind")))

        rc, out = run(["demo"])
        check("demo 退出码 0 且含表头", rc == 0 and "字节序" in out and "功能码" in out)

        # 中文表头 + 列序打乱
        shuffled = tmpfile(tmp, "shuffled.csv",
                           "功能码,数据类型,地址,名称\n3,Int16,40001,温度\n")
        rc, out = run(["check", str(shuffled), "--hold-start", "0", "--v-size", "16"])
        check("中文表头与列序无关", rc == 0, out[:200])

        # 点表 CSV 当符号源
        sym_csv = tmpfile(tmp, "sym.csv", "表名,名称,地址,数据类型\n变量表 1,温度,VW0,REAL\n")
        rc, out = run(["check", str(good), "--hold-start", "0", "--v-size", "16",
                       "--symbols", str(sym_csv)])
        check("点表 CSV 能当符号源且报 M7", "M7" in out and rc == 1, out[:300])

    # ---- 7. 跨工具：直接吃合成工程当符号源 -------------------------- #
    try:
        import make_fixtures as mf  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "v3_mb.smartV3"
            mf.build_v3(proj, tables=[("变量表 1", [
                ("温度", "VW1000", "Real", "温度实际", "0"),
            ])])
            tags = tmpfile(Path(td), "t.csv", "名称,地址,数据类型\n温度,40001,Float32\n")
            rc, out = run(["check", str(tags), "--hold-start", "1000", "--v-size", "16",
                           "--symbols", str(proj)])
            check("合成 V3 工程能当符号源（类型一致不报 M7）",
                  "M7" not in out, out[:300])
    except Exception as exc:                        # noqa: BLE001
        check("合成工程可用作符号源", False, f"{type(exc).__name__}: {exc}")

    # ---- 8. 文档与实现口径一致 -------------------------------------- #
    doc_codes = set(re.findall(r"^\| (M\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(M\d+)"', SRC))
    check("文档 §六 的 M 代码与实现完全一致",
          doc_codes == impl_codes, f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明 40001 是「相对保持寄存器区」编号", "相对保持寄存器区" in DOC)
    check("文档写明 MaxHold 数的是字不是字节", "数的是字" in DOC)
    check("文档写明库数据区 781 字节不可重叠", "781" in DOC and "重叠" in DOC)
    check("文档写明字节序协议没规定", "没有规定" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
