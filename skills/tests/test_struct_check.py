#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_struct_check.py —— 程序结构静态核对回归（纯离线）。

钉七类事：

1. **官方四个上限**：子程序 128 个、子程序嵌套 8 层、中断里调子程序 4 层、FOR 嵌套 8 层。
2. **子程序不能用跳转**（官方：不能跳入跳出），但主程序与中断里用 JMP 是合法的。
3. **中断不能由用户程序 CALL**，只能 ATCH。
4. **LBL 只在同一个块内有效**：同块重名报、跨块同名不报、悬空 JMP 报。
5. **顺控段不激活不是跳过**：段内普通线圈 `=` 报 S9，段内 S/R 不报；缺 SCRE 报 S10。
6. **FOR/NEXT 成对**：缺 NEXT、多 NEXT 都报；循环体里 CALL 报 S12。
7. **干净程序退 0**：永远成立的边界说明不算盲区（pto/timer/int 各踩过一次，这是第四次）。

跑法：python tests/test_struct_check.py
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

import struct_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "struct-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "struct_check.py").read_text(encoding="utf-8")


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


def net(*lines: str) -> str:
    return "Network 1\n" + "\n".join(lines)


def main_block(*body: str) -> str:
    return ("ORGANIZATION_BLOCK MAIN:OB1\nTITLE=主程序\nBEGIN\n"
            + "\n".join(body) + "\nEND_ORGANIZATION_BLOCK\n")


def sbr(n: int, *body: str) -> str:
    return (f"SUBROUTINE_BLOCK SBR_{n}:SBR{n}\nBEGIN\n"
            + "\n".join(body) + "\nEND_SUBROUTINE_BLOCK\n")


def intr(n: int, *body: str) -> str:
    return (f"INTERRUPT_BLOCK INT_{n}:INT{n}\nBEGIN\n"
            + "\n".join(body) + "\nEND_INTERRUPT_BLOCK\n")


def run_check(text: str, stem: str = "MAIN") -> tuple[list[dict], list[str]]:
    blocks, err = sc.parse_text(text, stem)
    assert not err, err
    return sc.check(blocks)


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = sc.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="structtest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    text = main_block(net("LD     SM0.0", "CALL   SBR_0")) + sbr(0, net("LD I0.0", "= Q0.0"))
    blocks, err = sc.parse_text(text, "x")
    check("多块文件解析出两块", len(blocks) == 2, f"got {len(blocks)}")
    check("主程序块名 MAIN", blocks[0]["name"] == "MAIN")
    check("主程序类型 main", blocks[0]["kind"] == sc.KIND_MAIN)
    check("子程序块名 SBR_0", blocks[1]["name"] == "SBR_0")
    check("子程序类型 sbr", blocks[1]["kind"] == sc.KIND_SBR)
    check("块头被标记 header", blocks[0]["header"] is True)
    check("TITLE 行不算指令",
          all(e["mnemonic"] != "TITLE" for e in blocks[0]["entries"]))
    check("Network 行不算指令",
          all(not str(e["mnemonic"]).startswith("NETWORK") for e in blocks[0]["entries"]))
    check("BEGIN 行不算指令",
          all(e["mnemonic"] != "BEGIN" for e in blocks[0]["entries"]))
    check("CALL 的操作数是 SBR_0",
          [e["ops"] for e in blocks[0]["entries"] if e["mnemonic"] == "CALL"] == [["SBR_0"]])
    check("线圈 = 被认出来",
          any(e["mnemonic"] == "=" for e in blocks[1]["entries"]))

    b2, err = sc.parse_text("Network 1\nLD I0.0\n= Q0.0\n", "SBR_3")
    check("无块头也能解析", err == "" and len(b2) == 1)
    check("无块头按文件名推断成子程序", b2[0]["kind"] == sc.KIND_SBR)
    check("无块头标记 header=False", b2[0]["header"] is False)
    b3, _ = sc.parse_text("Network 1\nLD I0.0\n", "INT_0")
    check("INT_ 前缀推断成中断", b3[0]["kind"] == sc.KIND_INT)
    b4, _ = sc.parse_text("Network 1\nLD I0.0\n", "随便")
    check("其它前缀推断成主程序", b4[0]["kind"] == sc.KIND_MAIN)

    _, err = sc.parse_text("", "x")
    check("空文本报错", err != "")
    _, err = sc.parse_text("// 只有注释\nNetwork 1\n", "x")
    check("只有注释与 Network 也报错", err != "")

    check("kind_from_name SBR_12", sc.kind_from_name("SBR_12") == sc.KIND_SBR)
    check("kind_from_name INT_3", sc.kind_from_name("INT_3") == sc.KIND_INT)
    check("kind_from_name MAIN", sc.kind_from_name("MAIN") == sc.KIND_MAIN)
    check("VAR 声明行不算指令",
          all(e["mnemonic"] != "VAR" for e in sc.parse_text(
              "SUBROUTINE_BLOCK SBR_0:SBR0\nBEGIN\nVAR\nLD I0.0\nEND_SUBROUTINE_BLOCK\n",
              "x")[0][0]["entries"]))

    # ---- 2. 官方常量 -------------------------------------------------- #
    print("\n== 2. 官方常量 ==")
    check("MAX_SBR = 128", sc.MAX_SBR == 128)
    check("MAX_SBR_DEPTH = 8", sc.MAX_SBR_DEPTH == 8)
    check("MAX_INT_SBR_DEPTH = 4", sc.MAX_INT_SBR_DEPTH == 4)
    check("MAX_FOR_DEPTH = 8", sc.MAX_FOR_DEPTH == 8)
    check("CHECK_CODES 正好 13 条", len(sc.CHECK_CODES) == 13)
    check("SEVERITY 覆盖全部代码", set(sc.SEVERITY) == set(sc.CHECK_CODES))
    check("S9 是 WARN 其余有 ERROR",
          sc.SEVERITY["S9"] == "WARN" and sc.SEVERITY["S1"] == "ERROR")
    check("S12 是 WARN", sc.SEVERITY["S12"] == "WARN")

    # ---- 3. S0 空块 ---------------------------------------------------- #
    print("\n== 3. S0 ==")
    # 空块必须留着（否则 S0 是死代码），由 check() 报出来
    empty, err = sc.parse_text(
        "ORGANIZATION_BLOCK MAIN:OB1\nBEGIN\nEND_ORGANIZATION_BLOCK\n", "x")
    check("只有块头的空块仍然解析出来", err == "" and len(empty) == 1)
    check("空块的 entries 为空", empty[0]["entries"] == [])
    f, _ = sc.check(empty)
    check("空块报 S0", "S0" in codes(f))
    check("S0 文案提导出被截断", "截断" in msgs(f, "S0"))
    _, err2 = sc.parse_text("// 只有注释\n", "x")
    check("一个字都没有才报「没有可识别的程序块」",
          "没有可识别的程序块" in err2)

    # ---- 4. S1 子程序 8 层 --------------------------------------------- #
    print("\n== 4. S1 子程序嵌套 ==")
    def chain(n: int, root: str = "main") -> str:
        body = [net("LD     SM0.0", "CALL   SBR_0")]
        out = main_block(*body) if root == "main" else intr(0, *body)
        for i in range(n):
            nxt = f"CALL   SBR_{i+1}" if i < n - 1 else "LD     SM0.0"
            out += sbr(i, net("LD     SM0.0", nxt))
        return out

    f, _ = run_check(chain(8))
    check("8 层子程序不报 S1", "S1" not in codes(f))
    f, _ = run_check(chain(9))
    check("9 层子程序报 S1", "S1" in codes(f))
    check("S1 文案给上限 8", "8" in msgs(f, "S1") and "上限" in msgs(f, "S1"))
    check("S1 文案列出调用链", "SBR_0" in msgs(f, "S1") and "SBR_8" in msgs(f, "S1"))

    cyc = (main_block(net("LD     SM0.0", "CALL   SBR_0"))
           + sbr(0, net("LD     SM0.0", "CALL   SBR_1"))
           + sbr(1, net("LD     SM0.0", "CALL   SBR_0")))
    f, _ = run_check(cyc)
    check("递归成环报 S1", "S1" in codes(f))
    check("S1 文案写成环", "成环" in msgs(f, "S1"))
    check("S1 文案提看门狗", "看门狗" in msgs(f, "S1"))

    orph = (sbr(0, net("LD     SM0.0", "CALL   SBR_1"))
            + sbr(1, net("LD     SM0.0", "CALL   SBR_0")))
    f, _ = run_check(orph)
    check("孤立块成环也报 S1", "S1" in codes(f))
    check("孤立块成环文案说明没人调用", "没有被任何块调用" in msgs(f, "S1"))

    # ---- 5. S2 中断里 4 层 --------------------------------------------- #
    print("\n== 5. S2 中断里调子程序 ==")
    f, _ = run_check(chain(4, root="int"))
    check("中断里 4 层不报 S2", "S2" not in codes(f))
    f, _ = run_check(chain(5, root="int"))
    check("中断里 5 层报 S2", "S2" in codes(f))
    check("S2 文案给上限 4", "4" in msgs(f, "S2"))
    check("S2 文案同时提 8 层（免得记串）", "8 层" in msgs(f, "S2"))
    f, _ = run_check(chain(5))
    check("主程序下 5 层不报 S2（那是子程序链）", "S2" not in codes(f))

    # ---- 6. S3 子程序里用跳转 ------------------------------------------ #
    print("\n== 6. S3 子程序里跳转 ==")
    f, _ = run_check(main_block(net("LD     SM0.0", "CALL   SBR_0"))
                     + sbr(0, net("LD     I0.0", "JMP    1"),
                           net("LBL    1", "LD I0.1", "= Q0.0")))
    check("子程序里 JMP 报 S3", "S3" in codes(f))
    check("S3 文案引官方原文", "不能使用跳转语句跳入、跳出" in msgs(f, "S3"))
    check("S3 文案提「编译能过、下载就报错」", "下载就报错" in msgs(f, "S3"))
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"),
                                net("LBL    1", "LD I0.1", "= Q0.0")))
    check("主程序里 JMP 不报 S3", "S3" not in codes(f))
    f, _ = run_check(intr(0, net("LD     I0.0", "JMP    1"),
                          net("LBL    1", "LD I0.1", "= Q0.0")))
    check("中断里 JMP 不报 S3（官方只禁子程序）", "S3" not in codes(f))

    # ---- 7. S4 子程序总数 ---------------------------------------------- #
    print("\n== 7. S4 子程序总数 ==")
    def many(n: int) -> str:
        return main_block(net("LD     SM0.0", "CALL   SBR_0")) + "".join(
            sbr(i, net("LD     SM0.0", "= Q0.0")) for i in range(n))
    f, _ = run_check(many(128))
    check("128 个子程序不报 S4", "S4" not in codes(f))
    f, _ = run_check(many(129))
    check("129 个子程序报 S4", "S4" in codes(f))
    check("S4 文案给上限 128", "128" in msgs(f, "S4"))

    # ---- 8. S5 / S6 / S12 FOR ------------------------------------------ #
    print("\n== 8. S5 / S6 / S12 FOR ==")
    f, _ = run_check(main_block(net("LD     SM0.0", "FOR    VW100, 1, 10")))
    check("缺 NEXT 报 S5", "S5" in codes(f))
    check("S5 缺 NEXT 文案说「循环不起作用」", "循环不起作用" in msgs(f, "S5"))
    f, _ = run_check(main_block(net("LD     SM0.0", "NEXT")))
    check("多 NEXT 报 S5", "S5" in codes(f))
    check("S5 多 NEXT 文案说「循环次数不对」", "循环次数不对" in msgs(f, "S5"))
    f, _ = run_check(main_block(net("LD     SM0.0", "FOR    VW100, 1, 10"),
                                net("LD     SM0.0", "MOVW   0, VW102", "NEXT")))
    check("FOR/NEXT 成对不报 S5", "S5" not in codes(f))

    def fornest(n: int) -> str:
        body = [f"FOR    VW{100 + i * 2}, 1, 5" for i in range(n)]
        body += ["NEXT"] * n
        return main_block(net("LD     SM0.0", *body))
    f, _ = run_check(fornest(8))
    check("FOR 嵌套 8 层不报 S6", "S6" not in codes(f))
    f, _ = run_check(fornest(9))
    check("FOR 嵌套 9 层报 S6", "S6" in codes(f))
    check("S6 文案给 8 层", "8" in msgs(f, "S6"))

    f, _ = run_check(main_block(net("LD     SM0.0", "FOR    VW100, 1, 10"),
                                net("LD     SM0.0", "CALL   SBR_0", "NEXT"))
                     + sbr(0, net("LD     SM0.0", "= Q0.0")))
    check("FOR 体里 CALL 报 S12", "S12" in codes(f))
    check("S12 文案提看门狗", "看门狗" in msgs(f, "S12"))
    f, _ = run_check(main_block(net("LD     SM0.0", "FOR    VW100, 1, 10"),
                                net("LD     SM0.0", "NEXT"),
                                net("LD     SM0.0", "CALL   SBR_0"))
                     + sbr(0, net("LD     SM0.0", "= Q0.0")))
    check("FOR 外面 CALL 不报 S12", "S12" not in codes(f))

    # ---- 9. S7 / S8 LBL ------------------------------------------------ #
    print("\n== 9. S7 / S8 LBL ==")
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"),
                                net("LBL    1", "LD I0.1", "= Q0.0"),
                                net("LBL    1", "LD I0.2", "= Q0.1")))
    check("同块 LBL 重名报 S7", "S7" in codes(f))
    check("S7 文案说落到第一个", "第一个" in msgs(f, "S7"))
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"),
                                net("LBL    1", "LD I0.1", "= Q0.0")))
    check("LBL 不重名不报 S7", "S7" not in codes(f))
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"),
                                net("LBL    1", "LD I0.1", "= Q0.0"))
                     + intr(0, net("LBL    1", "LD I0.2", "= Q0.1")))
    check("跨块同名不报 S7", "S7" not in codes(f))

    f, _ = run_check(main_block(net("LD     I0.0", "JMP    7")))
    check("悬空 JMP 报 S8", "S8" in codes(f))
    check("S8 文案说 LBL 只在同块内有效", "只在同一个程序内有效" in msgs(f, "S8"))
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"),
                                net("LBL    1", "LD I0.1", "= Q0.0")))
    check("有对应 LBL 不报 S8", "S8" not in codes(f))
    f, _ = run_check(main_block(net("LD     I0.0", "JMP    1"))
                     + sbr(0, net("LBL    1", "LD I0.1", "= Q0.0")))
    check("跨块跳转报 S8（标号在别的块里）", "S8" in codes(f))

    # ---- 10. S9 / S10 SCR ---------------------------------------------- #
    print("\n== 10. S9 / S10 SCR ==")
    f, _ = run_check(main_block(net("LD     SM0.0", "LSCR   S0.1"),
                                net("LD     S0.1", "= Q0.0"),
                                net("LD     I0.1", "SCRT   S0.2"),
                                net("LD     SM0.0", "SCRE")))
    check("段内普通线圈报 S9", "S9" in codes(f))
    check("S9 是 WARN", any(x["severity"] == "WARN" for x in f if x["code"] == "S9"))
    check("S9 文案说「切断能流而不是跳过」",
          "能流切断" in msgs(f, "S9") and "并不是从 SCR" in msgs(f, "S9"))
    check("S9 文案给出 S/R 做法", "S / R" in msgs(f, "S9"))
    f, _ = run_check(main_block(net("LD     SM0.0", "LSCR   S0.1"),
                                net("LD     S0.1", "S      Q0.0, 1"),
                                net("LD     SM0.0", "SCRE")))
    check("段内 S 指令不报 S9", "S9" not in codes(f))
    f, _ = run_check(main_block(net("LD     S0.1", "= Q0.0")))
    check("段外普通线圈不报 S9", "S9" not in codes(f))
    f, _ = run_check(main_block(net("LD     SM0.0", "LSCR   S0.1"),
                                net("LD     S0.1", "= Q0.0")))
    check("缺 SCRE 时 S9 照样报", "S9" in codes(f))
    check("缺 SCRE 报 S10", "S10" in codes(f))
    check("S10 文案说边界不清", "边界不清" in msgs(f, "S10"))
    f, _ = run_check(main_block(net("LD     SM0.0", "SCRE")))
    check("多余 SCRE 报 S10", "S10" in codes(f))
    f, _ = run_check(main_block(net("LD     SM0.0", "LSCR   S0.1"),
                                net("LD     SM0.0", "SCRE")))
    check("LSCR + SCRE 成对不报 S10", "S10" not in codes(f))

    # ---- 11. S11 中断被 CALL ------------------------------------------- #
    print("\n== 11. S11 中断被 CALL ==")
    f, _ = run_check(main_block(net("LD     SM0.1", "CALL   INT_0"))
                     + intr(0, net("LD     SM0.0", "= Q0.0")))
    check("主程序 CALL 中断报 S11", "S11" in codes(f))
    check("S11 文案说中断不能由用户程序调用",
          "不能由用户程序调用" in msgs(f, "S11"))
    check("S11 文案给出 ATCH 做法", "ATCH" in msgs(f, "S11"))
    f, _ = run_check(main_block(net("LD     SM0.1", "CALL   SBR_0"))
                     + sbr(0, net("LD     SM0.0", "= Q0.0")))
    check("CALL 子程序不报 S11", "S11" not in codes(f))
    f, _ = run_check(main_block(net("LD     SM0.1", "ATCH   INT_0, 10", "ENI"))
                     + intr(0, net("LD     SM0.0", "= Q0.0")))
    check("ATCH 挂中断不报 S11", "S11" not in codes(f))

    # ---- 12. 退出码 ---------------------------------------------------- #
    print("\n== 12. 退出码 ==")
    clean = main_block(net("LD     SM0.1", "CALL   SBR_0"),
                       net("LD     SM0.0", "LSCR   S0.1"),
                       net("LD     S0.1", "S      Q0.0, 1"),
                       net("LD     I0.1", "SCRT   S0.2"),
                       net("LD     SM0.0", "SCRE"),
                       net("LD     SM0.0", "FOR    VW100, 1, 10"),
                       net("LD     SM0.0", "MOVW   0, VW102", "NEXT")) \
        + sbr(0, net("LD     I0.2", "= Q0.1"))
    p = tmp / "clean.awl"
    p.write_text(clean, encoding="utf-8")
    rc, out = run(["check", str(p)])
    check("干净程序退 0", rc == 0, f"rc={rc}")
    check("干净程序不出现盲区段", "没查到（盲区）" not in out)
    check("干净程序仍打印边界说明", "边界（永远存在" in out)

    p2 = tmp / "bad.awl"
    p2.write_text(main_block(net("LD     I0.0", "JMP    7")), encoding="utf-8")
    rc, _ = run(["check", str(p2)])
    check("有 ERROR 退 1", rc == 1, f"rc={rc}")

    p3 = tmp / "nohdr.awl"
    p3.write_text("Network 1\nLD I0.0\n= Q0.0\n", encoding="utf-8")
    rc, out = run(["check", str(p3)])
    check("无块头退 2（块类型靠推断）", rc == 2, f"rc={rc}")
    check("无块头在盲区里说明", "块类型按文件名推断" in out)

    rc, _ = run(["check", str(tmp / "nope.awl")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")
    rc, _ = run(["check"])
    check("没给文件退 3", rc == 3, f"rc={rc}")

    d = tmp / "dump"
    d.mkdir()
    (d / "a.awl").write_text(main_block(net("LD SM0.0", "= Q0.0")), encoding="utf-8")
    (d / "b.awl").write_text(sbr(0, net("LD SM0.0", "= Q0.1")), encoding="utf-8")
    (d / "skip.md").write_text("不是程序", encoding="utf-8")
    rc, out = run(["check", "--dir", str(d)])
    check("--dir 只收 awl/stl/txt", "2 个程序块" in out, out[:80])
    rc, _ = run(["check", "--dir", str(tmp / "nodir")])
    check("--dir 不是目录退 3", rc == 3, f"rc={rc}")

    # ---- 13. 渲染 ------------------------------------------------------ #
    print("\n== 13. 渲染 ==")
    rc, out = run(["check", str(p)])
    check("表头有块名/类型/CALL", "块名" in out and "类型" in out and "CALL" in out)
    check("表里列出 MAIN", "MAIN" in out)
    check("表里列出子程序类型", "子程序" in out)
    rc, out = run(["check", str(p2)])
    check("问题行带代码与严重度", "S8" in out and "ERROR" in out)
    check("问题行带 → 处置", "→" in out)

    rc, out = run(["demo"])
    check("demo 含 ORGANIZATION_BLOCK", "ORGANIZATION_BLOCK MAIN:OB1" in out)
    check("demo 含 SUBROUTINE_BLOCK", "SUBROUTINE_BLOCK" in out)
    check("demo 含 INTERRUPT_BLOCK", "INTERRUPT_BLOCK" in out)
    p4 = tmp / "demo.awl"
    p4.write_text(out, encoding="utf-8")
    rc, out2 = run(["check", str(p4)])
    check("demo 能被 check 吃下且退 1", rc == 1, f"rc={rc}")
    for c in ("S2", "S3", "S5", "S8", "S9", "S10", "S11", "S12"):
        check(f"demo 覆盖 {c}", c in out2)

    # ---- 14. map ------------------------------------------------------- #
    print("\n== 14. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 128 个子程序", "128 个" in out)
    check("map 写子程序 8 层", "8 层" in out)
    check("map 写中断里 4 层", "4 层" in out)
    check("map 写「不能跳入跳出」", "不能" in out and "跳入、跳出" in out)
    check("map 写中断不能由用户程序调用", "只能由事件触发" in out)
    check("map 写多条事件可连同一程序", "多个事件可连同一个程序" in out)
    check("map 写 INDX > FINAL", "INDX > FINAL" in out)
    check("map 写看门狗后果", "看门狗" in out and "红灯常亮" in out)
    check("map 写 SCR 切断能流", "切断能流" in out)
    check("map 有 13 条规则表", all(c in out for c in sc.CHECK_CODES))
    check("map 提醒「多个事件连同一程序合法」",
          "「多个事件连同一个中断程序」是合法的" in out)
    check("map 提醒中断里是 4 层不是 8 层", "不是 8 层" in out)

    # ---- 15. 文档与源码一致 -------------------------------------------- #
    print("\n== 15. 文档与源码一致 ==")
    all_codes = set(sc.CHECK_CODES)
    doc_codes = set(re.findall(r"\| (S\d+) \|", DOC))
    check("文档里的代码与 CHECK_CODES 完全一致", doc_codes == all_codes,
          f"文档{len(doc_codes)}条 实现{len(all_codes)}条 差={doc_codes ^ all_codes}")
    check("每个代码都被跑到过", all_codes <= SEEN, f"没跑到的={all_codes - SEEN}")

    check("文档写 128 个子程序", "最多 128 个" in DOC)
    check("文档写子程序 8 层", "一共可以嵌套 8 层" in DOC)
    check("文档写中断 4 层", "一共可以嵌套 4 层" in DOC)
    check("文档写「不能跳入跳出」", "不能使用跳转语句跳入、跳出" in DOC)
    check("文档写中断不能被 CALL", "不能由用户程序调用" in DOC)
    check("文档写多条事件可连同一程序", "多个中断事件可以连接同一个中断服务程序" in DOC)
    check("文档写 INDX > FINAL", "INDX > FINAL" in DOC)
    check("文档写 INIT=0 是 11 次", "11 次" in DOC)
    check("文档写看门狗停机", "SF/DIAG" in DOC)
    check("文档写 SCR 切断能流", "左侧的能流切断" in DOC)
    check("文档写段内应用 S/R", "S（置位）和 R（复位）" in DOC)
    check("文档写 S9 为何是 WARN", "报 WARN 不报 ERROR" in DOC)
    check("文档有来源分级表", "| 结论 | 来源 | 分级 |" in DOC)
    check("文档把 LBL 编号范围列为盲区", "官方 SMART 页面未给" in DOC)

    check("源码 docstring 列了 S0-S12", all(f"S{i}" in SRC for i in range(13)))
    check("源码 docstring 写明退出码约定", "退出码：0 查了且干净" in SRC)
    check("源码有 BOUNDARY 常量", "BOUNDARY = [" in SRC)
    check("BOUNDARY 里没有表相关的盲区",
          all("块类型按文件名推断" not in b for b in sc.BOUNDARY))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
