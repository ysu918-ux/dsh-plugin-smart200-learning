#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_hmi_tag_check.py —— HMI 变量表与 PLC 符号表核对回归（纯离线）。

钉五类事：

1. **类型与地址尺寸必须同时对上**。Real 配 VW 是最常见的现场错误，
   而且「同宽不同语义」（Real vs DInt）要比「同宽差符号」（Int vs Word）更严重——
   这两者的严重度不同，回归逐条钉住。
2. **归因不重复**。缺尺寸字母（`V100`）只报 H2，不能再跟一条 H3；
   同字节里的两个位（`V0.0`/`V0.1`）不能算地址重叠。这两条都是实现时真踩过的坑。
3. **不知道就不查**。没给 V 区大小时越界检查跳过，退出码必须是 2 而不是 0——
   「没查出问题」和「查了没问题」不是一回事。
4. **中文类型名要认**（WinCC flexible SMART 中文界面导出就是中文）。
5. **跨工具一致**：直接吃 `tests/fixtures` 生成的合成工程，钉住「工程文件能当符号源」。

跑法：python tests/test_hmi_tag_check.py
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

import hmi_tag_check as hc  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "hmi-tag-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "hmi_tag_check.py").read_text(encoding="utf-8")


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


def tag(address: str, type_name: str, name: str = "t", cycle: str = "100ms",
        line: int = 2) -> dict:
    return {"line": line, "name": name, "address": address, "raw_type": type_name,
            "type": hc.norm_type(type_name), "connection": "", "cycle_raw": cycle}


def run(argv: list[str]) -> tuple[int, str]:
    """同时收 stdout 与 stderr。

    `check("H6 不该出现", "H6" not in out)` 这种否定式断言，看不见 stderr 就是白写——
    工具把提示印到 stderr、断言却只看 stdout，两边一起绿。
    """
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = hc.main(argv)
    return rc, buf.getvalue()


def run_stdout_only(argv: list[str]) -> tuple[int, str]:
    """只收 stdout，留给 `--json` 那条用。

    正常路径也会往 stderr 印一句提示（没给 `--v-size` 时提示怎么补），
    混进 stdout 里 `json.loads` 就炸——这不是 bug，是两股流本来就该分开读。
    """
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = hc.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def main() -> int:
    # ---- 1. 类型归一：英文 / 中文 / 认不出 --------------------------- #
    check("norm_type 英文 Real", hc.norm_type("Real") == "REAL")
    check("norm_type 忽略大小写与空格", hc.norm_type(" d int ") == "DINT")
    check("norm_type 中文「浮点数」", hc.norm_type("浮点数") == "REAL")
    check("norm_type 中文「双整数」", hc.norm_type("双整数") == "DINT")
    check("norm_type 中文「字符串」", hc.norm_type("字符串") == "STRING")
    check("norm_type 认不出返回 None（不猜）", hc.norm_type("ByteArray") is None)
    check("norm_type 空串返回 None", hc.norm_type("") is None)

    # ---- 2. 采集周期解析 -------------------------------------------- #
    check("cycle 100 → 100ms", hc.parse_cycle_ms("100") == 100)
    check("cycle 100ms", hc.parse_cycle_ms("100ms") == 100)
    check("cycle 1s → 1000", hc.parse_cycle_ms("1s") == 1000)
    check("cycle 2 min → 120000", hc.parse_cycle_ms("2 min") == 120_000)
    check("cycle 1h → 3600000", hc.parse_cycle_ms("1h") == 3_600_000)
    check("cycle 1.5s → 1500", hc.parse_cycle_ms("1.5s") == 1500)
    check("cycle 乱写返回 None", hc.parse_cycle_ms("很快") is None)
    check("cycle 空返回 None", hc.parse_cycle_ms("") is None)

    # ---- 3. 地址与类型矛盾 ------------------------------------------ #
    f = hc.check([tag("VW100", "Real")], [])
    check("H3 Real 配 VW 报错", "H3" in codes(f))

    f = hc.check([tag("VD100", "Real")], [])
    check("VD + Real 合法（无 H3）", "H3" not in codes(f))

    f = hc.check([tag("VB0", "Bool")], [])
    check("H3 Bool 配 VB 报错", "H3" in codes(f))

    f = hc.check([tag("V0.0", "Bool")], [])
    check("位地址 + Bool 合法", f == [])

    f = hc.check([tag("DB1.DBW0", "Int")], [])
    check("H1 用了 S7-300 的 DB 写法报错", "H1" in codes(f))

    f = hc.check([tag("", "Int")], [])
    check("H1 空地址报错", "H1" in codes(f))

    f = hc.check([tag("V100", "Int")], [])
    check("H2 缺尺寸字母报错", "H2" in codes(f))
    check("H2 命中后不再跟报 H3（不重复归因）", "H3" not in codes(f),
          f"got {codes(f)}")

    f = hc.check([tag("VD500", "String")], [])
    check("H4 String 用了 VD 报错", "H4" in codes(f))

    f = hc.check([tag("V500.0", "String")], [])
    check("H4 String 用了位地址报错", "H4" in codes(f))

    f = hc.check([tag("VB400", "String")], [])
    check("VB + String 合法（无 H4）", "H4" not in codes(f))

    f = hc.check([tag("VW0", "Mystery")], [])
    check("H0 类型认不出报错", "H0" in codes(f))

    # ---- 4. 重叠判定按位算 ------------------------------------------ #
    f = hc.check([tag("V0.0", "Bool", "a"), tag("V0.1", "Bool", "b", line=3)], [])
    check("同字节两个位不算重叠（H5 不误报）", "H5" not in codes(f), f"got {codes(f)}")

    f = hc.check([tag("VW0", "Int", "a"), tag("V0.0", "Bool", "b", line=3)], [])
    check("VW0 压住 V0.0 报 H5", "H5" in codes(f))

    f = hc.check([tag("VD100", "Real", "a"), tag("VW100", "Int", "b", line=3)], [])
    check("VD100 与 VW100 重叠报 H5", "H5" in codes(f))

    f = hc.check([tag("VD100", "Real", "a"), tag("VD100", "Real", "b", line=3)], [])
    check("同址同类型不报 H5（只报 H14 重复采集）", "H5" not in codes(f))

    f = hc.check([tag("VD100", "Real", "a"), tag("VD200", "Real", "b", line=3)], [])
    check("不相邻地址不报 H5", "H5" not in codes(f))

    # ---- 5. 与 PLC 符号表比对 --------------------------------------- #
    symbols = [{"name": "温度", "addr": "VD100", "type": "REAL"},
               {"name": "计数", "addr": "VW200", "type": "INT"},
               {"name": "标志", "addr": "V300.0", "type": "BOOL"}]

    f = hc.check([tag("VD100", "Real")], symbols)
    check("H6 两侧宽度相同不报", "H6" not in codes(f))

    f = hc.check([tag("VW200", "Real")], symbols)
    check("H6 HMI Real vs PLC Int（宽度不同）报 ERROR",
          any(x["code"] == "H6" and x["severity"] == "ERROR" for x in f))

    f = hc.check([tag("VD100", "DInt")], symbols)
    check("H7 Real vs DInt 报 ERROR（位模式完全不同）",
          any(x["code"] == "H7" and x["severity"] == "ERROR" for x in f))

    f = hc.check([tag("VW200", "Word")], symbols)
    check("H7 Int vs Word 报 WARN（只差符号解释）",
          any(x["code"] == "H7" and x["severity"] == "WARN" for x in f))

    f = hc.check([tag("VW900", "Int")], symbols)
    check("H8 地址不在符号表里只报 INFO",
          any(x["code"] == "H8" and x["severity"] == "INFO" for x in f))

    f = hc.check([tag("VB400", "String")],
                 [{"name": "配方名", "addr": "VB400", "type": "STRING"}])
    check("H12 两侧都是 String 提示长度 +2", "H12" in codes(f))

    # ---- 6. 越界：按型号给 V 区大小 --------------------------------- #
    f = hc.check([tag("VD16380", "Real")], [], v_size_kb=16)
    check("VD16380 正好落在 16 KB 内（边界不误报）", "H9" not in codes(f),
          f"got {codes(f)}")

    f = hc.check([tag("VD16384", "Real")], [], v_size_kb=16)
    check("VD16384 超出 16 KB 报 H9", "H9" in codes(f))

    f = hc.check([tag("VW100", "Int")], [])
    check("没给 V 区大小就不查越界", "H9" not in codes(f))

    # ---- 7. 采集周期 ------------------------------------------------- #
    f = hc.check([tag("VW10", "Int", cycle="20ms")], [])
    check("H10 周期低于 100ms 报 WARN", any(x["code"] == "H10" and x["severity"] == "WARN" for x in f))

    f = hc.check([tag("VW10", "Int", cycle="100ms")], [])
    check("周期正好 100ms 不报 H10", "H10" not in codes(f))

    f = hc.check([tag("VW10", "Int", cycle="")], [])
    check("H11 没写周期只报 INFO", any(x["code"] == "H11" and x["severity"] == "INFO" for x in f))

    f = hc.check([tag("VW10", "Int", cycle="很快")], [])
    check("H11 周期写法认不出只报 INFO", "H11" in codes(f))

    f = hc.check([tag("VW10", "Int", cycle="10s")], [], max_cycle_ms=5000)
    check("H10 周期超过上限报 WARN", "H10" in codes(f))

    # ---- 8. 同一地址多变量不同周期 ---------------------------------- #
    f = hc.check([tag("VW10", "Int", "a", cycle="100ms"),
                  tag("VW10", "Int", "b", cycle="1s", line=3)], [])
    check("H14 同址不同周期报 INFO", "H14" in codes(f))

    # ---- 9. Date / Time_of_Day 只提示不判 --------------------------- #
    f = hc.check([tag("VW300", "Date")], [])
    check("H13 Date 宽度未核实只报 INFO", "H13" in codes(f))
    check("H13 不报 H3（不拿未核实宽度下结论）", "H3" not in codes(f))

    # ---- 10. CLI 退出码 --------------------------------------------- #
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        clean = tmpfile(tmp, "clean.csv", "变量名,地址,数据类型,采集周期\n按钮,V0.0,Bool,100ms\n")
        broken = tmpfile(tmp, "broken.csv", "变量名,地址,数据类型,采集周期\n温度,VW100,Real,200ms\n")
        empty = tmpfile(tmp, "empty.csv", "")

        rc, _ = run(["check", str(clean)])
        check("干净但没给 V 区大小 → 退出码 2（有盲区）", rc == 2, f"rc={rc}")

        rc, _ = run(["check", str(clean), "--cpu", "ST40"])
        check("干净且查了越界 → 退出码 0", rc == 0, f"rc={rc}")

        rc, _ = run(["check", str(broken), "--cpu", "ST40"])
        check("有问题 → 退出码 1", rc == 1)

        rc, _ = run(["check", str(tmp / "没有.csv")])
        check("文件不存在 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(empty)])
        check("空变量表 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(clean), "--cpu", "ST99"])
        check("型号不认识 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(clean), "--v-size", "0"])
        check("--v-size 为 0 → 退出码 3", rc == 3)

        rc, _ = run(["check", str(clean), "--max-cycle", "0"])
        check("--max-cycle 为 0 → 退出码 3", rc == 3)

        rc, out = run_stdout_only(["check", str(clean), "--cpu", "ST40", "--json"])
        payload = json.loads(out)
        check("--json 含 tags/symbols/findings/stats/boundary", 
              set(payload) == {"tags", "symbols", "findings", "stats", "boundary"},
              str(set(payload)))
        check("--json 的 boundary 就是 BOUNDARY 本身（不是另抄一份）",
              payload["boundary"] == list(hc.BOUNDARY))
        check("--json stats 里 bounds_checked 为真", payload["stats"]["bounds_checked"] is True)

        rc, out = run(["demo"])
        check("demo 退出码 0 且给得出表头", rc == 0 and "地址" in out and "数据类型" in out)

        # 中文表头 + 中文类型名（WinCC flexible SMART 中文界面的导出形态）
        cn = tmpfile(tmp, "cn.csv", "变量名,地址,数据类型,采集周期\n温度,VD100,浮点数,200ms\n")
        rc, out = run(["check", str(cn), "--cpu", "ST40"])
        check("中文表头 + 中文类型名能读且无错", rc == 0, out[:200])

        # 点表 CSV 当符号源
        sym_csv = tmpfile(tmp, "sym.csv",
                          "表名,名称,地址,数据类型\n变量表 1,温度,VD100,REAL\n")
        rc, out = run(["check", str(cn), "--symbols", str(sym_csv), "--cpu", "ST40"])
        check("点表 CSV 能当符号源（H6/H7 生效且不误报）", rc == 0, out[:200])

        # 型号大小写
        rc, _ = run(["check", str(clean), "--cpu", "st40"])
        check("--cpu 不区分大小写", rc == 0)

    # ---- 11. 跨工具：直接吃合成工程 --------------------------------- #
    try:
        import make_fixtures as mf  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "v3_t.smartV3"
            mf.build_v3(proj, tables=[("变量表 1", [
                ("温度", "VD100", "Real", "温度实际", "0"),
                ("计数", "VW200", "Int", "产量", "0"),
            ])])
            rc, out = run(["check", str(tmpfile(Path(td), "t.csv",
                                               "变量名,地址,数据类型\n温度,VD100,Real\n")),
                           "--symbols", str(proj)])
            check("合成 V3 工程能当符号源（无 H6/H7）",
                  "H6" not in out and "H7" not in out, out[:300])

            bad = tmpfile(Path(td), "bad.csv", "变量名,地址,数据类型\n温度,VD100,DInt\n")
            rc, out = run(["check", str(bad), "--symbols", str(proj)])
            check("合成 V3 工程里 Real 被读成 DInt → H7 ERROR",
                  "H7" in out and rc == 1, out[:300])
    except Exception as exc:                        # noqa: BLE001
        check("合成工程可用作符号源", False, f"{type(exc).__name__}: {exc}")

    # ---- 12. 文档与实现口径一致 ------------------------------------- #
    doc_codes = set(re.findall(r"^\| (H\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(H\d+)"', SRC))
    check("文档 §四 的 H 代码与实现完全一致",
          doc_codes == impl_codes, f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明「采样周期 ≠ 记录周期」", "记录周期" in DOC and "不是" in DOC)
    check("文档写明 V1 面板不支持变量导入", "V1" in DOC and "不支持" in DOC)
    check("文档写明 G2 V 区未核实、要给 --v-size", "--v-size" in DOC and "未核实" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
