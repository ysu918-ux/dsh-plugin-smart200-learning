#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_io_map.py —— 硬件组态地址分配与用点比对回归（纯离线）。

钉六类事：

1. **官方映射惯例的每一个数字**：CPU `I0.0`/`Q0.0` 占 0~6 字节、信号板 `I7.0`/`Q7.0`/`AQ12`、
   模块 0 `I8.0`/`AIW16`、逐模块 +4 字节 / +16 通道号。
2. **"预留"不等于"存在"**。模块 0 只给 8 点输入时，`I9.0` 落在预留区里、
   地址完全合法，但硬件不存在——这是本工具存在的唯一理由。
3. **数字量模块也占模拟量地址**。每个位置固定占 4 字节 + 8 通道，与类型无关，
   所以"第二个模块的 AI 从 AIW32 开始"而不是 AIW16。
4. **H3 的单位陷阱**：I/Q 比字节号、AI/AQ 比通道号。内部按位序号存，
   直接比会把 `I7.0` 的 7 和 56 判成不一致——第一次跑 demo 时每行都误报。
5. **模拟量只能偶数号**（`AIW17` 不存在）。
6. **不知道就不查**：没给使用点就只做分配，退出码 2 而不是 0。

跑法：python tests/test_io_map.py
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

import io_map as im  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "io-map.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "io_map.py").read_text(encoding="utf-8")

HEADER = "位置,类型,型号,数字量输入,数字量输出,模拟量输入,模拟量输出,起始I,起始Q,起始AI,起始AQ"
USED_HEADER = "名称,地址"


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


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = im.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def alloc_of(tmp: Path, *rows: str) -> list[dict]:
    p = tmpfile(tmp, "cfg.csv", HEADER + "\n" + "\n".join(rows) + "\n")
    mods, err = im.load_config(p)
    assert err is None, err
    return im.alloc(mods)


def used_of(tmp: Path, *rows: str) -> list[dict]:
    p = tmpfile(tmp, "used.csv", USED_HEADER + "\n" + "\n".join(rows) + "\n")
    data, err = im.load_used(p)
    assert err is None, err
    return data


def main() -> int:
    # ---- 1. 位置归一 -------------------------------------------------- #
    check("cpu → ('cpu', None)", im.norm_slot("cpu") == ("cpu", None))
    check("本体 → cpu", im.norm_slot("本体") == ("cpu", None))
    check("sb → ('sb', None)", im.norm_slot("sb") == ("sb", None))
    check("信号板 → sb", im.norm_slot("信号板") == ("sb", None))
    check("em0 → ('em', 0)", im.norm_slot("em0") == ("em", 0))
    check("裸数字 3 → ('em', 3)", im.norm_slot("3") == ("em", 3))
    check("em5 → ('em', 5)", im.norm_slot("em5") == ("em", 5))
    check("em6 也认（交给 H2 报超过 6 个）", im.norm_slot("em6") == ("em", 6))
    check("乱写 → None", im.norm_slot("扩展") is None)

    check("_addr_num 取 I8.0 的字节号", im._addr_num("I8.0") == 8)
    check("_addr_num 取 AIW16 的通道号", im._addr_num("AIW16") == 16)
    check("_addr_num 取 Q12", im._addr_num("Q12") == 12)
    check("_addr_num 空 → None", im._addr_num("") is None)

    # ---- 2. parse_io -------------------------------------------------- #
    check("I9.0 → (I, 9, 0)", im.parse_io("I9.0") == ("I", 9, 0))
    check("Q0.7 → (Q, 0, 7)", im.parse_io("Q0.7") == ("Q", 0, 7))
    check("AIW16 → (AI, 16, None)", im.parse_io("AIW16") == ("AI", 16, None))
    check("AQW12 → (AQ, 12, None)", im.parse_io("AQW12") == ("AQ", 12, None))
    check("VW100 不是 I/O → None", im.parse_io("VW100") is None)
    check("DB1.DBX 不是 I/O → None", im.parse_io("DB1.DBX0.0") is None)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- 3. 官方映射惯例的数字 ------------------------------------ #
        a = alloc_of(tmp, "cpu,CPU,ST20,12,8,,,I0.0,Q0.0,,")
        check("CPU I 区 I0.0~I6.7（56 点）",
              a[0]["i_lo"] == 0 and a[0]["i_hi"] == 55, str((a[0]["i_lo"], a[0]["i_hi"])))
        check("CPU Q 区 Q0.0~Q6.7（56 点）",
              a[0]["q_lo"] == 0 and a[0]["q_hi"] == 55)
        check("CPU 本体无模拟量", a[0]["ai_lo"] is None and a[0]["aq_lo"] is None)

        a = alloc_of(tmp, "sb,信号板,SB DT04,2,2,,,I7.0,Q7.0,,")
        check("信号板 I 区 I7.0~I7.7", a[0]["i_lo"] == 56 and a[0]["i_hi"] == 63)
        check("信号板 AQ 固定 AQW12", a[0]["aq_lo"] == 12 and a[0]["aq_hi"] == 12)
        check("信号板无 AI", a[0]["ai_lo"] is None)

        a = alloc_of(tmp, "em0,扩展模块,EM DT08,8,8,,,I8.0,Q8.0,,")
        check("模块 0 I 区 I8.0~I11.7（4 字节）",
              a[0]["i_lo"] == 64 and a[0]["i_hi"] == 95)
        check("模块 0 AI 从 AIW16 起，占 8 通道",
              a[0]["ai_lo"] == 16 and a[0]["ai_hi"] == 30)

        a = alloc_of(tmp, "em1,扩展模块,EM AR02,,,2,,I12.0,Q12.0,AIW32,")
        check("模块 1 I 区 I12.0~I15.7", a[0]["i_lo"] == 96 and a[0]["i_hi"] == 127)
        check("模块 1 AI 从 AIW32 起（不是 AIW16）", a[0]["ai_lo"] == 32)

        a = alloc_of(tmp, "em3,扩展模块,EM,8,8,,,I20.0,Q20.0,,")
        check("模块 3 AI 从 AIW64 起（与官方表一致）", a[0]["ai_lo"] == 64)

        # ---- 4. H0 位置认不出 ----------------------------------------- #
        a = alloc_of(tmp, "扩展,扩展模块,,8,8,,,,")
        f, _ = im.check(a, None)
        check("H0 位置认不出报 ERROR", "H0" in codes(f))

        # ---- 5. H1 点数超预留区 --------------------------------------- #
        a = alloc_of(tmp, "em0,扩展模块,EM,40,8,,,,")
        f, _ = im.check(a, None)
        check("H1 扩展模块 40 点输入超过 32 报 ERROR", "H1" in codes(f))
        a = alloc_of(tmp, "em0,扩展模块,EM,8,8,9,,,")
        f, _ = im.check(a, None)
        check("H1 扩展模块 9 路 AI 超过 8 报 ERROR", "H1" in codes(f))
        a = alloc_of(tmp, "sb,信号板,SB,,8,1,,,")
        f, _ = im.check(a, None)
        check("H1 信号板给了 AI 报 ERROR", "H1" in codes(f))
        a = alloc_of(tmp, "sb,信号板,SB,,8,0,2,,")
        f, _ = im.check(a, None)
        check("H1 信号板 AQ 超过 1 路报 ERROR", "H1" in codes(f))
        a = alloc_of(tmp, "cpu,CPU,ST20,60,8,,,,")
        f, _ = im.check(a, None)
        check("H1 本体 60 点输入超过 56 报 ERROR", "H1" in codes(f))

        # ---- 6. H3 起始地址与惯例不符（单位陷阱） --------------------- #
        a = alloc_of(tmp, "sb,信号板,SB,2,2,,,I7.0,Q7.0,,")
        f, _ = im.check(a, None)
        check("H3 信号板抄 I7.0 不报（I/Q 比字节号，回归）", "H3" not in codes(f),
              str([x["msg"] for x in f if x["code"] == "H3"]))
        a = alloc_of(tmp, "em1,扩展模块,EM,,,2,,I12.0,Q12.0,AIW16,")
        f, _ = im.check(a, None)
        r = [x for x in f if x["code"] == "H3"]
        check("H3 模块 1 抄 AIW16 要报（应为 32）", bool(r))
        check("H3 文案给出正确期望值 32", r and "32" in r[0]["msg"], str(r))
        a = alloc_of(tmp, "em1,扩展模块,EM,,,2,,I12.0,Q12.0,AIW32,")
        f, _ = im.check(a, None)
        check("H3 抄对了不报", "H3" not in codes(f))

        # ---- 7. H2 模块个数 ------------------------------------------- #
        rows = [f"em{i},扩展模块,EM,8,8,,,," for i in range(7)]
        a = alloc_of(tmp, *rows)
        f, _ = im.check(a, None)
        check("H2 7 个扩展模块报 ERROR", "H2" in codes(f))
        rows = [f"em{i},扩展模块,EM,8,8,,,," for i in range(6)]
        a = alloc_of(tmp, *rows)
        f, _ = im.check(a, None)
        check("H2 6 个扩展模块不报（边界）", "H2" not in codes(f))

        # ---- 8. H4 预留区内但硬件不存在（核心） ----------------------- #
        cfg = ("cpu,CPU,ST20,12,8,,,I0.0,Q0.0,,\n"
               "em0,扩展模块,EM DT08,8,8,,,I8.0,Q8.0,,")
        a = alloc_of(tmp, *cfg.split("\n"))
        used = used_of(tmp, "第9点,I9.0")
        f, _ = im.check(a, used)
        r = [x for x in f if x["code"] == "H4"]
        check("H4 I9.0 落在预留区但模块只给 8 点，报 ERROR", bool(r))
        check("H4 文案点出实际只到 I8.7",
              r and "I8.7" in r[0]["msg"], str(r))
        used = used_of(tmp, "最后一点,I8.7")
        f, _ = im.check(a, used)
        check("H4 I8.7 是第 8 点，合法不报", "H4" not in codes(f))
        used = used_of(tmp, "输出,Q8.7")
        f, _ = im.check(a, used)
        check("H4 Q8.7 合法不报", "H4" not in codes(f))

        # ---- 9. H5 覆盖之外 ------------------------------------------- #
        used = used_of(tmp, "越界,I40.0")
        f, _ = im.check(a, used)
        check("H5 I40.0 不在任何模块区内报 ERROR", "H5" in codes(f))
        used = used_of(tmp, "模拟量越界,AIW200")
        f, _ = im.check(a, used)
        check("H5 AIW200 不在任何通道区报 ERROR", "H5" in codes(f))

        # ---- 10. H6 模拟量奇数号 -------------------------------------- #
        used = used_of(tmp, "奇数,AIW17")
        f, _ = im.check(a, used)
        check("H6 AIW17 奇数号报 ERROR", "H6" in codes(f))
        check("H6 命中后不再跟报 H5/H7",
              "H5" not in codes(f) and "H7" not in codes(f), str(codes(f)))

        # ---- 11. H7 通道预留区内但模块没配 --------------------------- #
        cfg2 = ("em0,扩展模块,EM DT08,8,8,,,I8.0,Q8.0,,\n"
                "em1,扩展模块,EM AR02,,,2,,I12.0,Q12.0,AIW32,")
        a = alloc_of(tmp, *cfg2.split("\n"))
        used = used_of(tmp, "温度1,AIW16")
        f, _ = im.check(a, used)
        r = [x for x in f if x["code"] == "H7"]
        check("H7 AIW16 属于数字量模块的预留区，报 ERROR", bool(r))
        check("H7 文案说清该模块一个通道都没配",
              r and "没配" in r[0]["msg"], str(r))
        used = used_of(tmp, "温度真通道,AIW32")
        f, _ = im.check(a, used)
        check("H7 AIW32 是模块 1 的第一路，合法不报", "H7" not in codes(f))
        used = used_of(tmp, "模块1第三路,AIW36")
        f, _ = im.check(a, used)
        check("H7 模块 1 只有 2 路，AIW36 报 ERROR", "H7" in codes(f))
        check("H7 文案点出实际只到 AIW34",
              any("AIW34" in x["msg"] for x in f if x["code"] == "H7"),
              str([x["msg"] for x in f if x["code"] == "H7"]))

        # ---- 12. H8 硬件有程序没用（按模块汇总） --------------------- #
        used = used_of(tmp, "启动,I0.0")
        f, _ = im.check(a, used)
        r = [x for x in f if x["code"] == "H8"]
        check("H8 汇总成一条而不是 I/Q 各一条", len(r) == 1, str(r))
        check("H8 文案同时提到 I 和 Q",
              r and "点 I" in r[0]["msg"] and "点 Q" in r[0]["msg"], str(r))

        # ---- 13. 退出码 ----------------------------------------------- #
        cfg_ok = tmpfile(tmp, "ok.csv",
                         HEADER + "\ncpu,CPU,ST20,12,8,,,I0.0,Q0.0,,\n")
        rc, _ = run(["map", str(cfg_ok)])
        check("map 子命令退出码 0", rc == 0, str(rc))
        rc, out = run(["check", str(cfg_ok)])
        check("没给使用点时退出码 2", rc == 2, str(rc))
        check("没给使用点时说明是盲区", "盲区" in out, out[:200])

        used_ok = tmpfile(tmp, "u.csv", USED_HEADER + "\n启动,I0.0\n")
        rc, out = run(["check", str(cfg_ok), "--used", str(used_ok)])
        check("给了使用点且干净时退出码 0", rc == 0, str(rc))

        bad = tmpfile(tmp, "bad.csv", USED_HEADER + "\n越界,I40.0\n")
        rc, _ = run(["check", str(cfg_ok), "--used", str(bad)])
        check("有 ERROR 退出码 1", rc == 1, str(rc))

        rc, _ = run(["check", str(tmp / "不存在.csv")])
        check("文件不存在退出码 3", rc == 3, str(rc))

        # ---- 14. demo 能解析并跑出该跑的东西 ------------------------- #
        demo = tmpfile(Path(td), "demo.txt", im.DEMO)
        check("demo 组态能被解析", "位置" in demo.read_text(encoding="utf-8-sig"))
        cfg3 = tmpfile(Path(td), "d.csv", im.DEMO)
        used3 = tmpfile(Path(td), "du.csv", im.USED_DEMO)
        rc, out = run(["check", str(cfg3), "--used", str(used3)])
        check("demo 跑出 H4（I9.0）", "H4" in out, out[:300])
        check("demo 跑出 H7（AIW16 属于模块 0）", "H7" in out, out[:300])
        check("demo 不再误报 H3（回归：单位陷阱）", "H3" not in out, out[:400])

        # ---- 15. 合成 V3 工程能当使用点来源 -------------------------- #
        try:
            import make_fixtures as mf  # noqa: E402
            proj = Path(td) / "v3_io.smartV3"
            mf.build_v3(proj, tables=[("变量表 1", [
                ("启动按钮", "I0.0", "Bool", "启动", "0"),
                ("温度", "AIW16", "Int", "温度实际", "0"),
            ])])
            rc, out = run(["check", str(cfg3), "--symbols", str(proj)])
            check("合成工程里 AIW16 被 H7 抓出来", "H7" in out, out[:400])
        except Exception as exc:                    # noqa: BLE001
            check("合成工程可用作使用点来源", False, f"{type(exc).__name__}: {exc}")

    # ---- 16. 文档与实现口径一致 ---------------------------------------- #
    doc_codes = set(re.findall(r"^\| (H\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(H\d+)"', SRC))
    check("文档里的 H 代码与实现完全一致",
          doc_codes == impl_codes,
          f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明数字量按字节递增预留", "八位" in DOC or "字节" in DOC)
    check("文档写明模拟量按两点递增", "两点递增" in DOC)
    check("文档写明 I8.0 / AIW16 这两个起点", "I8.0" in DOC and "AIW16" in DOC)
    check("文档写明「预留不等于存在」", "预留" in DOC and "存在" in DOC)
    check("文档写明未用位每周期被清零", "清零" in DOC)
    check("文档写明 CPU 本体无模拟量", "无 AI" in DOC or "无模拟量" in DOC)
    check("文档写明不内置机型点数表", "不内置机型点数表" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
