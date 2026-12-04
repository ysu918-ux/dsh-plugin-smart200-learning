#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_subr_check.py —— 子程序调用语义与局部变量核对的回归（纯离线）。

钉九类事：

1. **官方硬数字**：子程序 **128** 个 / 嵌套 **8** 层 / 中断里 **4** 层 /
   中断源 **38** 个；L 区 **64** 字节、LAD/FBD 可用 **60**、参数上限 **16**
   （后三个标 observed）。
2. **官方五问**：EN 无条件 → POU1；OUT 保持 → POU11；沿指令串台 → POU4；
   定时器重号 → POU5 / POU6；OUT 必须每次写 → POU7。
3. **LAD 与 STL 的 L 区上限不一样**：62 字节在 LAD 下超（60）、在 STL 下不超（64）。
4. **中断不能被用户程序调用**（POU9）。
5. **嵌套两条线**：子程序 8 层、中断里 4 层，同一个 9 层在两种类型下结论不同。
6. **同一嵌套级共用 L 区**：第 1 层两个子程序的 L 窗口重叠报 POU12，
   不同层级同地址不报。
7. **去重按 key**：T/C 编号、L 窗口、POU11 各只报一次。
8. **干净表退 0**：永远成立的边界说明**不算盲区**（第二十二次钉这条）。
9. **与 struct_check 不重叠**：本工具不判 JMP / FOR / SCR。

跑法：python tests/test_subr_check.py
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

import subr_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "subroutine.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "subr_check.py").read_text(encoding="utf-8")

COLS = ["程序", "类型", "层级", "调用条件", "调用次数", "参数个数",
        "局部变量字节", "编程语言", "用沿指令", "定时器", "计数器",
        "OUT每次写", "TEMP先赋值", "被用户程序调用", "L地址范围"]
HEADER = ",".join(COLS)
KEY = {"name": "程序", "kind": "类型", "depth": "层级", "en": "调用条件",
       "calls": "调用次数", "nparam": "参数个数", "lbytes": "局部变量字节",
       "lang": "编程语言", "edge": "用沿指令", "timers": "定时器",
       "counters": "计数器", "out_written": "OUT每次写",
       "temp_init": "TEMP先赋值", "called_by_user": "被用户程序调用",
       "l_range": "L地址范围"}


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
    data, err = sc.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = sc.main(argv)
    return rc, buf.getvalue()


# 一个完全合法的子程序
GOOD = dict(name="泵控制", kind="子程序", depth=1, en="SM0.0", calls=1,
            nparam=6, lbytes=20, lang="LAD", edge="否",
            out_written="是", temp_init="是", l_range="LB0-LB19")


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="subrtest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 3", sc.parse_int("3") == 3)
    check("parse_int 空", sc.parse_int("") is None)
    check("parse_int 字母", sc.parse_int("三层") is None)

    check("parse_bool 是", sc.parse_bool("是") is True)
    check("parse_bool 否", sc.parse_bool("否") is False)
    check("parse_bool 空", sc.parse_bool("") is None)

    check("parse_tristate 部分", sc.parse_tristate("部分") == "part")
    check("parse_tristate 是", sc.parse_tristate("是") == "yes")
    check("parse_tristate 空", sc.parse_tristate("") == "unknown")

    check("parse_en SM0.0 → always", sc.parse_en("SM0.0") == "always")
    check("parse_en 无条件 → none", sc.parse_en("无条件") == "none")
    check("parse_en 空 → none", sc.parse_en("") == "none")
    check("parse_en M0.1 → cond", sc.parse_en("M0.1") == "cond")
    check("parse_en 上升沿 → edge", sc.parse_en("上升沿") == "edge")

    check("parse_kind 子程序", sc.parse_kind("子程序") == "sbr")
    check("parse_kind SBR", sc.parse_kind("SBR") == "sbr")
    check("parse_kind 中断", sc.parse_kind("中断") == "int")
    check("parse_kind 主程序", sc.parse_kind("主程序") == "main")
    check("parse_kind FB 认不出", sc.parse_kind("FB") is None)

    check("parse_lang LAD", sc.parse_lang("LAD") == "lad")
    check("parse_lang 梯形图", sc.parse_lang("梯形图") == "lad")
    check("parse_lang STL", sc.parse_lang("STL") == "stl")
    check("parse_lang 空", sc.parse_lang("") == "unknown")

    check("parse_tc T37", sc.parse_tc("T37") == ["T37"])
    check("parse_tc T37,T38", sc.parse_tc("T37,T38") == ["T37", "T38"])
    check("parse_tc T37-T40 展开",
          sc.parse_tc("T37-T40") == ["T37", "T38", "T39", "T40"])
    check("parse_tc C0", sc.parse_tc("C0") == ["C0"])
    check("parse_tc 纯数字默认 T", sc.parse_tc("37") == ["T37"])
    check("parse_tc 空", sc.parse_tc("") == [])

    check("parse_lrange LB0-LB19", sc.parse_lrange("LB0-LB19") == (0, 19))
    check("parse_lrange LB8", sc.parse_lrange("LB8") == (8, 8))
    check("parse_lrange 空", sc.parse_lrange("") is None)

    # ---- 2. 官方硬数字 ------------------------------------------------ #
    print("\n== 2. 官方硬数字 ==")
    check("子程序上限 128", sc.MAX_SBR == 128)
    check("子程序嵌套 8 层", sc.NEST_SBR == 8)
    check("中断里嵌套 4 层", sc.NEST_INT == 4)
    check("L 区 64 字节", sc.L_BYTES == 64)
    check("LAD/FBD 保留 4 字节", sc.L_RESERVED == 4)
    check("LAD 可用 60", sc.L_BYTES_LAD == 60)
    check("STL 可用 64", sc.L_BYTES_STL == 64)
    check("参数上限 16", sc.MAX_PARAM == 16)
    check("13 个检查码", len(sc.CHECK_CODES) == 13)
    check("四种参数类型", len(sc.PARAM_KINDS) >= 8)

    # ---- 3. POU0 ------------------------------------------------------ #
    print("\n== 3. POU0 认不出 ==")
    rows = load(tmp, line(**{**GOOD, "kind": "FB"}))
    f, _ = sc.check(rows)
    check("类型 FB 报 POU0", "POU0" in codes(f))
    check("POU0 提示三种类型", "主程序" in msgs(f, "POU0"), msgs(f, "POU0"))

    rows = load(tmp, line(**{**GOOD, "name": ""}))
    f, _ = sc.check(rows)
    check("程序名为空报 POU0", "POU0" in codes(f))

    rows = load(tmp, line(**{**GOOD, "depth": "三层"}))
    f, _ = sc.check(rows)
    check("层级不是整数报 POU0", "POU0" in codes(f))

    rows = load(tmp, line(**{**GOOD, "calls": "两次"}))
    f, _ = sc.check(rows)
    check("调用次数不是整数报 POU0", "POU0" in codes(f))

    # ---- 4. POU1 ------------------------------------------------------ #
    print("\n== 4. POU1 EN 无条件 ==")
    rows = load(tmp, line(**{**GOOD, "en": "无条件"}))
    f, _ = sc.check(rows)
    check("无条件调用报 POU1", "POU1" in codes(f))
    check("POU1 提到编译语法错误", "语法错误" in msgs(f, "POU1"))
    check("POU1 提到 SM0.0", "SM0.0" in msgs(f, "POU1"))

    rows = load(tmp, line(**{**GOOD, "en": ""}))
    f, _ = sc.check(rows)
    check("EN 空也算无条件", "POU1" in codes(f))

    rows = load(tmp, line(**{**GOOD, "en": "SM0.0"}))
    f, _ = sc.check(rows)
    check("SM0.0 不报 POU1", "POU1" not in codes(f))

    # ---- 5. POU2 ------------------------------------------------------ #
    print("\n== 5. POU2 参数个数 ==")
    rows = load(tmp, line(**{**GOOD, "nparam": 17}))
    f, _ = sc.check(rows)
    check("17 个参数报 POU2", "POU2" in codes(f))
    check("POU2 提到 16", "16" in msgs(f, "POU2"))

    rows = load(tmp, line(**{**GOOD, "nparam": 16}))
    f, _ = sc.check(rows)
    check("16 个参数不报 POU2", "POU2" not in codes(f))

    # ---- 6. POU3 ------------------------------------------------------ #
    print("\n== 6. POU3 L 区上限 ==")
    rows = load(tmp, line(**{**GOOD, "lang": "LAD", "lbytes": 62}))
    f, _ = sc.check(rows)
    check("LAD 62 字节报 POU3", "POU3" in codes(f))
    check("POU3 提到 LAD 保留", "保留" in msgs(f, "POU3"))

    rows = load(tmp, line(**{**GOOD, "lang": "LAD", "lbytes": 60}))
    f, _ = sc.check(rows)
    check("LAD 60 字节不报 POU3", "POU3" not in codes(f))

    rows = load(tmp, line(**{**GOOD, "lang": "STL", "lbytes": 62}))
    f, _ = sc.check(rows)
    check("STL 62 字节不报 POU3", "POU3" not in codes(f))

    rows = load(tmp, line(**{**GOOD, "lang": "STL", "lbytes": 65}))
    f, _ = sc.check(rows)
    check("STL 65 字节报 POU3", "POU3" in codes(f))

    rows = load(tmp, line(**{**GOOD, "lang": "FBD", "lbytes": 61}))
    f, _ = sc.check(rows)
    check("FBD 也按 60 判", "POU3" in codes(f))

    # ---- 7. POU4 ------------------------------------------------------ #
    print("\n== 7. POU4 沿指令串台 ==")
    rows = load(tmp, line(**{**GOOD, "edge": "是", "calls": 2}))
    f, _ = sc.check(rows)
    check("沿 + 两次调用报 POU4", "POU4" in codes(f))
    check("POU4 提到隐含状态位", "隐含" in msgs(f, "POU4"))

    rows = load(tmp, line(**{**GOOD, "edge": "是", "calls": 1}))
    f, _ = sc.check(rows)
    check("沿 + 一次调用不报 POU4", "POU4" not in codes(f))

    rows = load(tmp, line(**{**GOOD, "edge": "否", "calls": 2}))
    f, _ = sc.check(rows)
    check("不用沿 + 两次调用不报 POU4", "POU4" not in codes(f))

    # ---- 8. POU5 / POU6 ----------------------------------------------- #
    print("\n== 8. POU5 / POU6 定时器与计数器 ==")
    rows = load(tmp, line(**{**GOOD, "name": "A", "timers": "T37", "calls": 2}))
    f, _ = sc.check(rows)
    check("定时器 + 两次调用报 POU5", "POU5" in codes(f))
    check("POU5 提到重叠使用", "重叠" in msgs(f, "POU5"))

    rows = load(tmp, line(**{**GOOD, "name": "A", "counters": "C0", "calls": 2}))
    f, _ = sc.check(rows)
    check("计数器 + 两次调用报 POU5", "POU5" in codes(f))

    rows = load(tmp, line(**{**GOOD, "name": "A", "timers": "T37", "calls": 1}))
    f, _ = sc.check(rows)
    check("定时器 + 一次调用不报 POU5", "POU5" not in codes(f))

    rows = load(tmp,
                line(**{**GOOD, "name": "A", "timers": "T37"}),
                line(**{**GOOD, "name": "B", "timers": "T37"}))
    f, _ = sc.check(rows)
    check("同编号跨子程序报 POU6", "POU6" in codes(f))
    check("POU6 提到相同编号", "相同编号" in msgs(f, "POU6"))
    check("POU6 只报一次",
          len([x for x in f if x["code"] == "POU6"]) == 1)

    rows = load(tmp,
                line(**{**GOOD, "name": "A", "timers": "T37"}),
                line(**{**GOOD, "name": "B", "timers": "T38"}))
    f, _ = sc.check(rows)
    check("不同编号不报 POU6", "POU6" not in codes(f))

    rows = load(tmp,
                line(**{**GOOD, "name": "A", "timers": "T37"}),
                line(**{**GOOD, "name": "B", "timers": "T37", "calls": 0}))
    f, _ = sc.check(rows)
    check("没被调用的子程序不算重号", "POU6" not in codes(f))

    # ---- 9. POU7 ------------------------------------------------------ #
    print("\n== 9. POU7 OUT 不是每次写 ==")
    rows = load(tmp, line(**{**GOOD, "out_written": "否"}))
    f, _ = sc.check(rows)
    check("OUT 没写报 POU7", "POU7" in codes(f))
    check("POU7 是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "POU7"))
    check("POU7 提到随机", "随机" in msgs(f, "POU7"))

    rows = load(tmp, line(**{**GOOD, "out_written": "部分"}))
    f, _ = sc.check(rows)
    check("OUT 部分写报 POU7 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "POU7"))
    check("POU7 部分写建议 IN_OUT", "IN_OUT" in msgs(f, "POU7"))

    rows = load(tmp, line(**{**GOOD, "out_written": "是"}))
    f, _ = sc.check(rows)
    check("OUT 每次写不报 POU7", "POU7" not in codes(f))

    # ---- 10. POU8 ----------------------------------------------------- #
    print("\n== 10. POU8 TEMP 没先赋值 ==")
    rows = load(tmp, line(**{**GOOD, "temp_init": "否"}))
    f, _ = sc.check(rows)
    check("TEMP 没赋值报 POU8", "POU8" in codes(f))
    check("POU8 提到不保持", "不保持" in msgs(f, "POU8"))

    rows = load(tmp, line(**{**GOOD, "temp_init": "部分"}))
    f, _ = sc.check(rows)
    check("TEMP 部分赋值也报 POU8", "POU8" in codes(f))

    rows = load(tmp, line(**{**GOOD, "temp_init": "是"}))
    f, _ = sc.check(rows)
    check("TEMP 都赋值不报 POU8", "POU8" not in codes(f))

    # ---- 11. POU9 ----------------------------------------------------- #
    print("\n== 11. POU9 中断被用户程序调用 ==")
    rows = load(tmp, line(**{**GOOD, "kind": "中断", "called_by_user": "是"}))
    f, _ = sc.check(rows)
    check("中断被调用报 POU9", "POU9" in codes(f))
    check("POU9 提到只能由事件触发", "事件触发" in msgs(f, "POU9"))

    rows = load(tmp, line(**{**GOOD, "kind": "中断", "called_by_user": "否"}))
    f, _ = sc.check(rows)
    check("中断没被调用不报 POU9", "POU9" not in codes(f))

    # ---- 12. POU10 ---------------------------------------------------- #
    print("\n== 12. POU10 嵌套层数 ==")
    rows = load(tmp, line(**{**GOOD, "depth": 9}))
    f, _ = sc.check(rows)
    check("子程序 9 层报 POU10", "POU10" in codes(f))
    check("POU10 提到 8 层", "8 层" in msgs(f, "POU10"))

    rows = load(tmp, line(**{**GOOD, "depth": 8}))
    f, _ = sc.check(rows)
    check("子程序 8 层不报 POU10", "POU10" not in codes(f))

    rows = load(tmp, line(**{**GOOD, "kind": "中断", "depth": 5,
                             "called_by_user": "否"}))
    f, _ = sc.check(rows)
    check("中断 5 层报 POU10", "POU10" in codes(f))
    check("POU10 中断那条提到 4 层", "4 层" in msgs(f, "POU10"))

    rows = load(tmp, line(**{**GOOD, "kind": "中断", "depth": 4,
                             "called_by_user": "否"}))
    f, _ = sc.check(rows)
    check("中断 4 层不报 POU10", "POU10" not in codes(f))

    # ---- 13. POU11 ---------------------------------------------------- #
    print("\n== 13. POU11 条件调用 + OUT ==")
    rows = load(tmp, line(**{**GOOD, "en": "M0.1"}))
    f, _ = sc.check(rows)
    check("条件调用报 POU11", "POU11" in codes(f))
    check("POU11 是 INFO",
          all(x["severity"] == "INFO" for x in f if x["code"] == "POU11"))
    check("POU11 提到不会被自动复位", "自动复位" in msgs(f, "POU11"))

    rows = load(tmp, line(**{**GOOD, "en": "SM0.0"}))
    f, _ = sc.check(rows)
    check("SM0.0 调用不报 POU11", "POU11" not in codes(f))

    rows = load(tmp, line(**{**GOOD, "en": "M0.1", "out_written": "unknown"}))
    f, _ = sc.check(rows)
    check("没有 OUT 时不报 POU11", "POU11" not in codes(f))

    # ---- 14. POU12 ---------------------------------------------------- #
    print("\n== 14. POU12 同层共用 L 区 ==")
    rows = load(tmp,
                line(**{**GOOD, "name": "甲", "l_range": "LB100-LB107"}),
                line(**{**GOOD, "name": "乙", "l_range": "LB104-LB111"}))
    f, _ = sc.check(rows)
    check("同层 L 重叠报 POU12", "POU12" in codes(f))
    check("POU12 提到共用局部存储器", "共用" in msgs(f, "POU12"))

    rows = load(tmp,
                line(**{**GOOD, "name": "甲", "l_range": "LB0-LB7"}),
                line(**{**GOOD, "name": "乙", "l_range": "LB8-LB15"}))
    f, _ = sc.check(rows)
    check("同层不重叠不报 POU12", "POU12" not in codes(f))

    rows = load(tmp,
                line(**{**GOOD, "name": "甲", "depth": 1, "l_range": "LB0-LB7"}),
                line(**{**GOOD, "name": "乙", "depth": 2, "l_range": "LB0-LB7"}))
    f, _ = sc.check(rows)
    check("不同层级同地址不报 POU12", "POU12" not in codes(f))

    rows = load(tmp,
                line(**{**GOOD, "name": "甲", "l_range": "LB0-LB7"}),
                line(**{**GOOD, "name": "乙", "l_range": "LB4-LB11"}),
                line(**{**GOOD, "name": "丙", "l_range": "LB6-LB13"}))
    f, _ = sc.check(rows)
    n = len([x for x in f if x["code"] == "POU12"])
    check(f"三行两两重叠按地址去重（{n} 条）", n <= 3, f"{n} 条")

    # ---- 15. 干净表与退出码 ------------------------------------------- #
    print("\n== 15. 干净表与退出码 ==")
    rows = load(tmp, line(**{**GOOD}))
    f, blind = sc.check(rows)
    check("干净表没有 findings", not f, " / ".join(x["text"] for x in f))
    check("干净表没有盲区", not blind, " / ".join(blind))

    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + "\n".join([
        line(name="主程序", kind="主程序", depth=0, en="SM0.0", calls=1,
             lang="LAD"),
        line(**GOOD)]) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p)])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表输出没查出问题", "没查出问题" in out)

    p2 = tmp / "thin.csv"
    p2.write_text("程序,类型,调用条件\n甲,子程序,SM0.0\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    check("缺列时退 2", rc == 2, f"rc={rc}")
    check("缺列时说不是通过", "不是通过" in out)

    rc, out = run(["check", str(tmp / "没有.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    p3 = tmp / "bad.csv"
    p3.write_text("类型,层级\n子程序,1\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p3)])
    check("缺程序列退 3", rc == 3, f"rc={rc}")

    # ---- 16. demo 全覆盖 --------------------------------------------- #
    print("\n== 16. demo 全覆盖 ==")
    p4 = tmp / "demo.csv"
    p4.write_text(sc.DEMO, encoding="utf-8")
    rows, err = sc.load_rows(p4)
    check("demo 能读进来", not err, err)
    f, _ = sc.check(rows)
    got = codes(f)
    check("demo 触发 13 个码", len(got) == 13, f"只有 {sorted(got)}")
    rc, _ = run(["check", str(p4)])
    check("demo 退 1", rc == 1, f"rc={rc}")

    # ---- 17. bytes 子命令 -------------------------------------------- #
    print("\n== 17. bytes 子命令 ==")
    rc, out = run(["bytes", "--vars", "BOOL,INT,DWORD,REAL", "--lang", "lad"])
    check("bytes 退 0", rc == 0)
    check("BOOL+INT+DWORD+REAL = 11", "合计占用    11 字节" in out, out[:400])
    check("bytes 说 LAD 上限 60", "60" in out)
    check("bytes 说参数上限 16", "16" in out)
    check("bytes 标 inferred", "inferred" in out)

    rc, out = run(["bytes", "--vars", "BOOL", "--lang", "stl"])
    check("bytes STL 上限 64", "64" in out)

    rc, out = run(["bytes", "--vars", "BOOL,WORD,WORD"])
    check("BOOL+WORD+WORD = 5", "合计占用    5 字节" in out, out[:400])

    rc, out = run(["bytes", "--vars", ""])
    check("bytes 空参数不炸", rc == 0 and "没给参数类型" in out)

    # ---- 18. map ----------------------------------------------------- #
    print("\n== 18. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 128", "128" in out)
    check("map 写 8 层", "8 层" in out)
    check("map 写 4 层", "4 层" in out)
    check("map 写 38 中断源", "38" in out)
    check("map 写 64 字节", "64 字节" in out)
    check("map 写 60 字节", "60" in out)
    check("map 写 16 个参数", "16 个" in out)
    check("map 有 13 个码", all(c in out for c in sc.CHECK_CODES))
    check("map 列四种参数类型", all(k in out for k in ("IN", "OUT", "IN_OUT", "TEMP")))
    check("map 标 observed", "observed" in out)
    check("map 说主程序只有 TEMP", "只有 TEMP" in out)

    # ---- 19. BOUNDARY 约束 ------------------------------------------- #
    print("\n== 19. BOUNDARY 约束 ==")
    check("BOUNDARY 里没有裸「盲区」二字",
          not [b for b in sc.BOUNDARY if "盲区" in b],
          str([b for b in sc.BOUNDARY if "盲区" in b]))
    check("BOUNDARY 里没有 markdown 粗体",
          not [b for b in sc.BOUNDARY if "**" in b],
          str([b for b in sc.BOUNDARY if "**" in b]))
    check("BOUNDARY 至少 8 条", len(sc.BOUNDARY) >= 8, f"{len(sc.BOUNDARY)} 条")
    check("BOUNDARY 写 128", any("128" in b for b in sc.BOUNDARY))
    check("BOUNDARY 写 64 字节", any("64 字节" in b for b in sc.BOUNDARY))
    check("BOUNDARY 写 16 个参数", any("16 个参数" in b for b in sc.BOUNDARY))
    check("BOUNDARY 提到 struct_check",
          any("struct_check" in b for b in sc.BOUNDARY))
    check("BOUNDARY 写 observed", any("observed" in b for b in sc.BOUNDARY))
    check("BOUNDARY 写 inferred", any("inferred" in b for b in sc.BOUNDARY))

    # ---- 20. JSON ---------------------------------------------------- #
    print("\n== 20. JSON 输出 ==")
    rc, out = run(["check", str(p4), "--json"])
    try:
        obj = json.loads(out)
        ok = True
    except json.JSONDecodeError as e:
        obj, ok = {}, False
        print(f"  JSON 解析失败：{e}")
    check("JSON 能解析", ok)
    check("JSON 有 findings", isinstance(obj.get("findings"), list))
    check("JSON 有 blind", isinstance(obj.get("blind"), list))
    check("JSON 有 13 个码", len(obj.get("codes", [])) == 13)
    check("JSON 的 rows 有 17 条", len(obj.get("rows", [])) == 17,
          f"{len(obj.get('rows', []))} 条")

    # ---- 21. 与 struct_check 不重叠 ----------------------------------- #
    print("\n== 21. 与 struct_check 不重叠 ==")
    for kw in ("JMP", "LBL", "FOR", "NEXT", "SCR", "LSCR"):
        check(f"源码里不判 {kw}", f'"{kw}"' not in SRC)

    # ---- 22. 文档与代码一致 ------------------------------------------ #
    print("\n== 22. 文档与代码一致 ==")
    for c in sc.CHECK_CODES:
        check(f"文档里有 {c}", c in DOC)
        check(f"源码里有 {c}", c in SRC)
    for num in ("128", "64", "60", "16", "38"):
        check(f"文档写明 {num}", num in DOC)
    check("文档写明 8 层", "8 层" in DOC)
    check("文档写明 4 层", "4 层" in DOC)
    check("文档写明四种参数类型",
          all(k in DOC for k in ("`IN`", "`OUT`", "`IN_OUT`", "`TEMP`")))
    check("文档写明与 struct_check 分工", "struct_check" in DOC)
    check("文档有来源分级",
          "official" in DOC and "observed" in DOC and "inferred" in DOC)
    check("文档有盲区小节", "盲区" in DOC)
    check("文档有工具分工", "工具分工" in DOC)
    check("文档写退出码 2 不是通过", "不是通过" in DOC)
    check("文档长度像话", len(DOC) > 5000, f"{len(DOC)} 字符")

    # ---- 汇总 -------------------------------------------------------- #
    missing = [c for c in sc.CHECK_CODES if c not in SEEN]
    check(f"每个 POU 代码都被至少一个用例触发过（缺 {missing}）", not missing)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
