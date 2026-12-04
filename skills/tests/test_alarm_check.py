#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_alarm_check.py —— SMART LINE 报警表核对回归（纯离线）。

钉五类事：

1. **位号必须落在变量宽度内**。`VW` 填触发位 20 是"报警永远不来"的头号原因，
   而组态软件不拦——这是本工具最核心的一条。
2. **「共用触发点」的键必须带地址**。只用 (区域, 位号) 会把 `VW0` 的 bit5 和
   `VW2` 的 bit5 混成同一个点——实现时踩过，回归钉住。
3. **A4 与 A13 不重复归因**：已经按「位地址」报过，就不再按「符号是 BOOL」报。
4. **不知道就不查**：面板报警条数上限不内置，不给 `--max-alarms` 就不判；
   没给符号表时退出码是 2 而不是 0。
5. **SM 位要拦**：系统会改写，拿它做报警会周期性乱闪。

跑法：python tests/test_alarm_check.py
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

import alarm_check as ac  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "alarm-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "alarm_check.py").read_text(encoding="utf-8")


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


def alarm(address: str, kind: str = "离散量", bit=None, text: str = "报警文本",
          aid: str = "1", name: str = "a", high: str = "", low: str = "",
          line: int = 2) -> dict:
    return {"line": line, "id": aid, "name": name, "category": "错误",
            "kind": ac.norm_kind(kind), "kind_raw": kind, "address": address,
            "bit": bit, "bit_raw": str(bit) if bit is not None else "",
            "edge": "上升沿", "text": text, "high": high, "low": low}


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = ac.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def main() -> int:
    # ---- 1. 类型归一 -------------------------------------------------- #
    check("离散量 → discrete", ac.norm_kind("离散量") == "discrete")
    check("开关量 → discrete", ac.norm_kind("开关量") == "discrete")
    check("discrete（英文）→ discrete", ac.norm_kind("discrete") == "discrete")
    check("模拟量 → analog", ac.norm_kind("模拟量") == "analog")
    check("analog（英文）→ analog", ac.norm_kind("analog") == "analog")
    check("乱写返回 None", ac.norm_kind("混合") is None)
    check("空返回 None", ac.norm_kind("") is None)

    # ---- 2. 触发点解析 ------------------------------------------------ #
    check("V100.3 → (V100.3, 3)",
          ac.trigger_point(alarm("V100.3")) == ("V100.3", 3))
    check("VW0 + 触发位 5 → (VW0, 5)",
          ac.trigger_point(alarm("VW0", bit=5)) == ("VW0", 5))
    check("VW0 不给触发位 → 取不出唯一点",
          ac.trigger_point(alarm("VW0")) is None)
    check("SM0.5 → (SM0.5, 5)", ac.trigger_point(alarm("SM0.5")) == ("SM0.5", 5))
    check("坏地址 → None", ac.trigger_point(alarm("DB1.DBX0.0")) is None)

    # ---- 3. 各条规则逐个触发 ------------------------------------------ #
    f = ac.check([alarm("V0.0", kind="混合")])
    check("A0 类型认不出报错", "A0" in codes(f))

    f = ac.check([alarm("DB1.DBX0.0")])
    check("A1 S7-300 的 DB 写法报错", "A1" in codes(f))

    f = ac.check([alarm("VW0", bit=20)])
    check("A2 触发位 20 超出 VW 宽度报错", "A2" in codes(f))

    f = ac.check([alarm("VW0", bit=15)])
    check("A2 触发位 15 合法（边界）", "A2" not in codes(f))

    f = ac.check([alarm("VD0", bit=31)])
    check("A2 触发位 31 对 VD 合法（边界）", "A2" not in codes(f))

    f = ac.check([alarm("VW10")])
    check("A3 离散量给字地址却没给触发位报 WARN", "A3" in codes(f))

    f = ac.check([alarm("V100.1", kind="模拟量")])
    check("A4 模拟量给位地址报错", "A4" in codes(f))

    f = ac.check([alarm("VW200", kind="模拟量")])
    check("A5 模拟量上下限都空报 WARN", "A5" in codes(f))

    f = ac.check([alarm("VW200", kind="模拟量", high="80")])
    check("A5 只给上限不报（合法）", "A5" not in codes(f))

    f = ac.check([alarm("V100.0", aid="1", line=2), alarm("V100.1", aid="1", line=3)])
    check("A6 编号重复报错", "A6" in codes(f))

    f = ac.check([alarm("V100.0", aid="1", name="x", line=2),
                  alarm("V100.0", aid="2", name="y", line=3)])
    check("A7 同址同位共用报 WARN", "A7" in codes(f))

    # 这条钉住「键必须带地址」：不同变量的同一位号不是同一个点
    f = ac.check([alarm("VW0", bit=5, aid="1", line=2),
                  alarm("VW2", bit=5, aid="2", line=3)])
    check("A7 不同变量的同一位号不算共用（键带地址）", "A7" not in codes(f),
          str(codes(f)))

    f = ac.check([alarm("VW0", bit=5, aid="1", line=2),
                  alarm("VW0", bit=5, aid="2", line=3)])
    check("A7 同址同位（变量+位号写法）报 WARN", "A7" in codes(f))

    f = ac.check([alarm("SM0.5")])
    check("A8 触发点落在 SM 区报 WARN", "A8" in codes(f))
    check("A8 标为推断而非官方口径",
          any(x["code"] == "A8" and x["basis"] == "inferred" for x in f))

    f = ac.check([alarm("V0.0", text="")])
    check("A9 文本为空报错", "A9" in codes(f))

    f = ac.check([alarm("V0.0", text="很长" * 30)], max_text=10)
    check("A10 文本超长报 WARN", "A10" in codes(f))

    f = ac.check([alarm("V0.0", text="短")], max_text=10)
    check("A10 文本未超长不报", "A10" not in codes(f))

    many = [alarm(f"V{i}.0", aid=str(i), line=i + 2) for i in range(5)]
    f = ac.check(many, max_alarms=3)
    check("A11 条数超上限报错", "A11" in codes(f))

    f = ac.check(many[:3], max_alarms=3)
    check("A11 正好等于上限不报（边界）", "A11" not in codes(f))

    symbols = [{"name": "运行标志", "addr": "V100.1", "type": "BOOL"},
               {"name": "温度", "addr": "VW200", "type": "INT"}]
    f = ac.check([alarm("V100.1")], symbols=symbols)
    check("A12 地址在符号表里不报", "A12" not in codes(f))

    f = ac.check([alarm("V100.7")], symbols=symbols)
    check("A12 地址不在符号表只报 INFO",
          any(x["code"] == "A12" and x["severity"] == "INFO" for x in f))

    # A13：模拟量 + 符号是 BOOL（地址本身是字，所以 A4 不会先报）
    sym_bool_word = [{"name": "怪符号", "addr": "VD300", "type": "BOOL"}]
    f = ac.check([alarm("VD300", kind="模拟量", high="80")], symbols=sym_bool_word)
    check("A13 模拟量指向 BOOL 符号报错",
          any(x["code"] == "A13" and x["severity"] == "ERROR" for x in f))

    # A4 已报过的不再报 A13（同一根因不重复归因）
    f = ac.check([alarm("V100.1", kind="模拟量")], symbols=symbols)
    check("A4 已报时不再跟报 A13", "A4" in codes(f) and "A13" not in codes(f),
          str(codes(f)))

    # ---- 4. CLI 退出码与参数校验 -------------------------------------- #
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        clean = tmpfile(tmp, "clean.csv",
                        "编号,名称,类别,类型,地址,触发位,文本,上限\n"
                        "1,运行停止,错误,离散量,V100.1,,设备停止,\n"
                        "2,温度高,警告,模拟量,VW200,,温度过高,80\n")
        broken = tmpfile(tmp, "broken.csv",
                         "编号,名称,类型,地址,文本\n1,位超范围,离散量,VW0,文本\n")
        empty = tmpfile(tmp, "empty.csv", "")
        sym_csv = tmpfile(tmp, "sym.csv",
                          "表名,名称,地址,数据类型\n变量表 1,运行标志,V100.1,BOOL\n"
                          "变量表 1,温度,VW200,INT\n")

        rc, _ = run(["check", str(clean), "--symbols", str(sym_csv)])
        check("干净且给了符号表 → 退出码 0", rc == 0, f"rc={rc}")

        rc, _ = run(["check", str(clean)])
        check("干净但没给符号表 → 退出码 2（A12/A13 未做）", rc == 2, f"rc={rc}")

        rc, _ = run(["check", str(tmp / "没有.csv")])
        check("文件不存在 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(empty)])
        check("空报警表 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(clean), "--max-alarms", "0"])
        check("--max-alarms 为 0 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(clean), "--max-text", "0"])
        check("--max-text 为 0 → 退出码 3", rc == 3)

        rc, out = run(["check", str(clean), "--symbols", str(sym_csv), "--json"])
        payload = json.loads(out)
        check("--json 含 alarms/findings/stats/boundary",
              set(payload) == {"alarms", "findings", "stats", "boundary"}, str(set(payload)))
        check("--json 的 stats 里报警数为 2", payload["stats"]["alarms"] == 2)

        rc, out = run(["demo"])
        check("demo 退出码 0 且含表头", rc == 0 and "触发位" in out and "上限" in out)

        # 中文表头 + 列序打乱
        shuffled = tmpfile(tmp, "shuffled.csv",
                           "文本,地址,类型,名称\n设备停止,V100.1,离散量,运行停止\n")
        rc, _ = run(["check", str(shuffled), "--symbols", str(sym_csv)])
        check("中文表头与列序无关", rc == 0, f"rc={rc}")

        # 符号表 CSV 的「数据类型」列不能被当成报警类型
        rc, out = run(["check", str(clean), "--symbols", str(sym_csv)])
        check("符号表 CSV 能读到数据类型（不误判为报警类型）", rc == 0, out[:200])

    # ---- 5. 跨工具：直接吃合成工程当符号源 ---------------------------- #
    try:
        import make_fixtures as mf  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "v3_al.smartV3"
            mf.build_v3(proj, tables=[("变量表 1", [
                ("运行标志", "V100.1", "Bool", "运行中", "0"),
                ("温度", "VW200", "Int", "温度实际", "0"),
            ])])
            tags = tmpfile(Path(td), "t.csv",
                           "编号,名称,类型,地址,文本,上限\n"
                           "1,运行停止,离散量,V100.1,设备停止,\n"
                           "2,温度高,模拟量,VW200,温度过高,80\n")
            rc, out = run(["check", str(tags), "--symbols", str(proj)])
            check("合成 V3 工程能当符号源（无 A12/A13）",
                  "A12" not in out and "A13" not in out, out[:300])
    except Exception as exc:                        # noqa: BLE001
        check("合成工程可用作符号源", False, f"{type(exc).__name__}: {exc}")

    # ---- 6. 文档与实现口径一致 ---------------------------------------- #
    doc_codes = set(re.findall(r"^\| (A\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(A\d+)"', SRC))
    check("文档 §三 的 A 代码与实现完全一致",
          doc_codes == impl_codes, f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明位号必须落在变量宽度内", "0~15" in DOC)
    check("文档写明「共用触发点」的键要带地址", "地址和位号一起当键" in DOC)
    check("文档写明 SM 位不能直接做报警", "SM 位不能直接拿来报警" in DOC)
    check("文档写明面板上限不内置", "--max-alarms" in DOC and "不内置" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
