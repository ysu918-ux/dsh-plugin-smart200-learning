#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_datalog_check.py —— 数据日志配置核对回归（纯离线）。

钉六类事：

1. **四个硬数字**：最多 4 个日志、每个文件 2 MB、记录条数存在 SMW（WORD，≤65535）、
   固件 V2.0 起才有。前三个都能离线算出来，向导界面上一个都不拦。
2. **必须沿触发**。官方原话是"EEPROM 有擦写次数限制，不能无限次数据存储，
   所以使用沿触发调用 DATx_WRITE"。定时触发要能算出年化写入次数——
   这是本工具最值钱的一条，因为它把"两年后 PLC 坏"变成可预算的数字。
3. **循环覆盖是可算的**：留存时长 = 条数 × 周期。算出来不到一天就要报，
   否则现场看到的是"上周的数据不见了"。
4. **向导 V 区不能压别人**。官方明注"分配的存储器地址不能与其他程序存在地址重叠"，
   而这块 V 区不在符号表里——只有本工具能把它和符号表/库数据区/MBUS 保持区对上。
5. **不知道就不查**：没给周期 → D7/D9 不做；没给 V 区 → D12 不做。退出码是 2 不是 0。
6. **别名大小写**：`V起始` 这种带大写字母的列名曾经取不到值（只小写化了表头），
   导致 D12 静默失效——回归钉住。

跑法：python tests/test_datalog_check.py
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

import datalog_check as dc  # noqa: E402

PASS = 0
FAIL = 0
DOC = (ROOT / "references" / "datalog-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "datalog_check.py").read_text(encoding="utf-8")

HEADER = "日志,记录条数,字段,类型,触发方式,周期ms,时间标签,日期标签,上载清除,V起始,V区长度"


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
        rc = dc.main(argv)
    return rc, buf.getvalue()


def tmpfile(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.write_text(text, encoding="utf-8-sig")
    return p


def load(tmp: Path, *rows: str) -> dict[str, dict]:
    """把若干行拼成 CSV 读进来。"""
    p = tmpfile(tmp, "cfg.csv", HEADER + "\n" + "\n".join(rows) + "\n")
    logs, err = dc.load_config(p)
    assert err is None, err
    return logs


def main() -> int:
    # ---- 1. 类型归一 -------------------------------------------------- #
    check("REAL 直接认", dc.norm_type("REAL") == "REAL")
    check("real（小写）→ REAL", dc.norm_type("real") == "REAL")
    check("浮点 → REAL", dc.norm_type("浮点") == "REAL")
    check("实数 → REAL", dc.norm_type("实数") == "REAL")
    check("float → REAL", dc.norm_type("float") == "REAL")
    check("整数 → INT", dc.norm_type("整数") == "INT")
    check("双整数 → DINT", dc.norm_type("双整数") == "DINT")
    check("字 → WORD", dc.norm_type("字") == "WORD")
    check("STRING 认不出（数据日志只存数值）", dc.norm_type("STRING") is None)
    check("乱写返回 None", dc.norm_type("混合") is None)
    check("空返回 None", dc.norm_type("") is None)

    # ---- 2. 触发方式归一 ---------------------------------------------- #
    check("沿 → edge", dc.norm_trigger("沿") == "edge")
    check("上升沿 → edge", dc.norm_trigger("上升沿") == "edge")
    check("下降沿 → edge", dc.norm_trigger("下降沿") == "edge")
    check("edge（英文）→ edge", dc.norm_trigger("edge") == "edge")
    check("定时 → timer", dc.norm_trigger("定时") == "timer")
    check("周期 → timer", dc.norm_trigger("周期") == "timer")
    check("乱写返回 None", dc.norm_trigger("手动") is None)
    check("空返回 None", dc.norm_trigger("") is None)

    # ---- 3. 日志编号 -------------------------------------------------- #
    check("DL0 → 0", dc.log_index("DL0") == 0)
    check("DL3 → 3", dc.log_index("DL3") == 3)
    check("dl2（小写）→ 2", dc.log_index("dl2") == 2)
    check("裸数字 3 → 3", dc.log_index("3") == 3)
    check("DL5 越界 → None", dc.log_index("DL5") is None)
    check("自定义名 → None（合法，只是对不上状态字）",
          dc.log_index("温度记录") is None)

    # ---- 4. 每条记录字节数 -------------------------------------------- #
    fields = [{"name": "a", "type": "REAL", "type_raw": "REAL", "line": 2},
              {"name": "b", "type": "INT", "type_raw": "INT", "line": 3},
              {"name": "c", "type": "BOOL", "type_raw": "BOOL", "line": 4}]
    nbytes, unknown = dc.record_bytes(fields)
    check("REAL+INT+BOOL = 7 B", nbytes == 7, str(nbytes))
    check("没有认不出的类型时 unknown 为空", unknown == [])
    nbytes2, unknown2 = dc.record_bytes(
        fields + [{"name": "d", "type": None, "type_raw": "STRING", "line": 5}])
    check("认不出的类型不并入字节数", nbytes2 == 7, str(nbytes2))
    check("认不出的类型会被列出来", len(unknown2) == 1 and "STRING" in unknown2[0])

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- 5. D0 日志编号认不出 -------------------------------------- #
        f, _ = dc.check(load(tmp, "DL5,100,温度,REAL,沿,,,,,,"))
        check("D0 DL5 越界报 ERROR", "D0" in codes(f)
              and any(x["severity"] == "ERROR" for x in f if x["code"] == "D0"))
        f, _ = dc.check(load(tmp, "温度记录,100,温度,REAL,沿,,,,,,"))
        d0 = [x for x in f if x["code"] == "D0"]
        check("D0 自定义名只报 INFO（合法）",
              d0 and d0[0]["severity"] == "INFO", str(d0))

        # ---- 6. D1 四个上限 -------------------------------------------- #
        four = [f"DL{i},100,温度,REAL,沿,,,,,," for i in range(4)]
        f, _ = dc.check(load(tmp, *four))
        check("D1 4 个日志不报（边界）", "D1" not in codes(f))
        five = [f"DL{i},100,温度,REAL,沿,,,,,," for i in range(5)]
        f, _ = dc.check(load(tmp, *five))
        check("D1 5 个日志报 ERROR", "D1" in codes(f))

        # ---- 7. D2 / D3 字段层 ----------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,100,温度,STRING,沿,,,,,,"))
        check("D2 字段类型认不出报 ERROR", "D2" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,100,,REAL,沿,,,,,,"))
        check("D3 只填类型没填字段名报 ERROR", "D3" in codes(f))

        # ---- 8. D4 / D5 记录条数 --------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,,温度,REAL,沿,,,,,,"))
        check("D4 没填条数报 ERROR", "D4" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,0,温度,REAL,沿,,,,,,"))
        check("D4 条数 0 报 ERROR", "D4" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,abc,温度,REAL,沿,,,,,,"))
        check("D4 条数不是整数报 ERROR", "D4" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,70000,温度,REAL,沿,,,,,,"))
        check("D5 条数 70000 超过 SMW 的 WORD 报 ERROR", "D5" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,65535,温度,REAL,沿,,,,,,"))
        check("D5 条数 65535 不报（边界）", "D5" not in codes(f))

        # ---- 9. D6 必须沿触发 ------------------------------------------ #
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,定时,1000,是,是,,,"))
        d6 = [x for x in f if x["code"] == "D6"]
        check("D6 定时触发报 WARN", bool(d6))
        check("D6 算出年化写入次数（1000 ms → 31,536,000）",
              d6 and "31,536,000" in d6[0]["msg"], d6[0]["msg"] if d6 else "")
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,沿,,,,,,"))
        check("D6 沿触发不报", "D6" not in codes(f))
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,手动,,,,,,"))
        check("D6 触发方式认不出报 WARN", "D6" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,,,,,,"))
        check("D6 完全没填触发方式时不瞎猜（走盲区）", "D6" not in codes(f))

        # ---- 10. D7 定时却没周期 --------------------------------------- #
        f, blind = dc.check(load(tmp, "DL0,1000,温度,REAL,定时,,,,,,"))
        check("D7 定时触发没给周期报 WARN", "D7" in codes(f))
        check("D7 同时记入盲区（D9 未做）",
              any("缺周期" in b for b in blind), str(blind))

        # ---- 11. D8 时间/日期标签 -------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,沿,,否,否,,,"))
        d8 = [x for x in f if x["code"] == "D8"]
        check("D8 时间日期都没勾报 WARN", d8 and d8[0]["severity"] == "WARN")
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,沿,,是,否,,,"))
        d8 = [x for x in f if x["code"] == "D8"]
        check("D8 只勾一个降为 INFO", d8 and d8[0]["severity"] == "INFO", str(d8))
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,沿,,是,是,,,"))
        check("D8 两个都勾不报", "D8" not in codes(f))

        # ---- 12. D9 留存时长 ------------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,500,温度,REAL,定时,1000,是,是,,,"))
        check("D9 500 条 × 1 s 只有 0.14 小时，报 WARN", "D9" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,65535,温度,REAL,定时,2000,是,是,,,"))
        check("D9 65535 条 × 2 s（36 小时）不报", "D9" not in codes(f))

        # ---- 13. D10 同名字段 ------------------------------------------ #
        f, _ = dc.check(load(tmp,
                             "DL0,100,温度,REAL,沿,,,,,,",
                             "DL0,100,温度,INT,沿,,,,,,"))
        check("D10 同名字段重复报 WARN", "D10" in codes(f))
        f, _ = dc.check(load(tmp,
                             "DL0,100,温度,REAL,沿,,,,,,",
                             "DL0,100,压力,REAL,沿,,,,,,"))
        check("D10 不同名不报", "D10" not in codes(f))

        # ---- 14. D11 2 MB 估算 ----------------------------------------- #
        # 4 B/条 × 600000 条 = 2.29 MB
        f, _ = dc.check(load(tmp, "DL0,600000,温度,REAL,沿,,,,,,"))
        check("D11 估算超 2 MB 报 WARN", "D11" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,1000,温度,REAL,沿,,,,,,"))
        check("D11 估算远小于 2 MB 不报", "D11" not in codes(f))

        # ---- 15. D12 向导 V 区冲突 ------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200"),
                        library=2100)
        check("D12 与库指令数据区（781 B）重叠报 ERROR", "D12" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200"),
                        library=1000)
        check("D12 库数据区不重叠时不报", "D12" not in codes(f))
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200"),
                        hold_start=2150, max_hold=50)
        check("D12 与 MBUS 保持区重叠报 ERROR", "D12" in codes(f))
        check("D12 MBUS 保持区按字算（50 字 = 100 字节）",
              any("VB2150~VB2249" in x["msg"] for x in f if x["code"] == "D12"),
              str([x["msg"] for x in f if x["code"] == "D12"]))
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200"),
                        symbols=[{"name": "速度", "addr": "VD2100",
                                  "span": (2100, 2104)}])
        check("D12 压住符号表变量报 ERROR", "D12" in codes(f))
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200"),
                        symbols=[{"name": "速度", "addr": "VD3000",
                                  "span": (3000, 3004)}])
        check("D12 符号在区外不报", "D12" not in codes(f))
        f, blind = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,,,"))
        check("D12 没给 V 区时记入盲区",
              any("D12 未做" in b for b in blind), str(blind))

        # ---- 16. D13 / D14 --------------------------------------------- #
        f, _ = dc.check(load(tmp, "DL0,100,温度,REAL,沿,,,,是,,"))
        d13 = [x for x in f if x["code"] == "D13"]
        check("D13 勾了上载清除只报 INFO", d13 and d13[0]["severity"] == "INFO")
        f, _ = dc.check(load(tmp, "DL0,100,,,,,,,,"))
        check("D14 一个字段都没有报 ERROR", "D14" in codes(f))

        # ---- 17. 别名大小写（回归：曾经 V起始 取不到值） ---------------- #
        logs = load(tmp, "DL0,100,温度,REAL,沿,,,,,2000,200")
        check("V起始 / V区长度 两列能取到值",
              logs["DL0"]["v_start"] == 2000 and logs["DL0"]["v_size"] == 200,
              str((logs["DL0"]["v_start"], logs["DL0"]["v_size"])))

        # ---- 18. 退出码 ------------------------------------------------- #
        clean = tmpfile(tmp, "clean.csv",
                        "日志,记录条数,字段,类型,触发方式,时间标签,日期标签,V起始,V区长度\n"
                        "DL0,1000,温度,REAL,沿,是,是,2000,200\n")
        rc, _ = run(["check", str(clean)])
        check("干净配置退出码 0", rc == 0, str(rc))

        warn = tmpfile(tmp, "warn.csv",
                       "日志,记录条数,字段,类型,触发方式,周期ms\n"
                       "DL0,1000,温度,REAL,定时,1000\n")
        rc, _ = run(["check", str(warn)])
        check("有 WARN 退出码 1", rc == 1, str(rc))

        blind = tmpfile(tmp, "blind.csv",
                        "日志,记录条数,字段,类型,触发方式\n"
                        "DL0,1000,温度,REAL,沿\n")
        rc, out = run(["check", str(blind)])
        check("没查出问题但有盲区时退出码 2", rc == 2, str(rc))
        check("盲区在输出里写明", "没查到" in out, out[:200])

        rc, _ = run(["check", str(tmp / "不存在.csv")])
        check("文件不存在退出码 3", rc == 3, str(rc))

        rc, _ = run(["check", str(clean), "--hold-start", "100"])
        check("--hold-start 缺 --max-hold 退出码 3", rc == 3, str(rc))

    # ---- 19. budget 子命令 -------------------------------------------- #
    rc, out = run(["budget", "--fields", "REAL,INT,BOOL"])
    check("budget 算出 7 B/条", "7 B" in out, out)
    check("budget 算出 2 MB 上限 299,593 条", "299,593" in out, out)
    rc, out = run(["budget", "--fields", "REAL,INT,BOOL", "--records", "5000"])
    check("budget 给了条数就算总量", "35,000 B" in out, out)
    rc, out = run(["budget", "--fields", "BOOL"])
    check("budget 提示真正的瓶颈是 SMW 的 WORD",
          "65535" in out and "SMW" in out, out)
    rc, _ = run(["budget", "--fields", "STRING"])
    check("budget 类型认不出退出码 3", rc == 3, str(rc))

    # ---- 20. status 子命令 -------------------------------------------- #
    rc, out = run(["status"])
    check("status 列出 SMB480~483", "SMB480" in out and "SMB483" in out)
    check("status 列出 SMW500~514", "SMW500" in out and "SMW514" in out)
    check("status 写明 SMW508/SMW510 是西门子内置表的笔误",
          "笔误" in out and "DL2_Maximum" in out, out[:400])

    # ---- 21. demo 能被自己吃下 ---------------------------------------- #
    with tempfile.TemporaryDirectory() as td:
        p = tmpfile(Path(td), "demo.csv", dc.DEMO)
        logs, err = dc.load_config(p)
        check("demo 配置能正常解析", err is None and len(logs) == 3,
              f"err={err} n={len(logs)}")
        rc, out = run(["check", str(p)])
        check("demo 跑完有发现（D6/D9/D13 至少各一条）",
              "D6" in out and "D9" in out and "D13" in out, out[:300])

    # ---- 22. 合成 V3 工程能当符号源 ----------------------------------- #
    try:
        import make_fixtures as mf  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "v3_dl.smartV3"
            mf.build_v3(proj, tables=[("变量表 1", [
                ("速度", "VD100", "Real", "速度给定", "0.0"),
                ("温度", "VW200", "Int", "温度实际", "0"),
            ])])
            cfg = tmpfile(Path(td), "c.csv",
                          "日志,记录条数,字段,类型,触发方式,V起始,V区长度\n"
                          "DL0,100,温度,REAL,沿,96,12\n")
            rc, out = run(["check", str(cfg), "--symbols", str(proj)])
            check("合成 V3 工程的 VD100 被向导 V 区压住时能报出来",
                  "D12" in out and "速度" in out, out[:400])
            cfg2 = tmpfile(Path(td), "c2.csv",
                           "日志,记录条数,字段,类型,触发方式,V起始,V区长度\n"
                           "DL0,100,温度,REAL,沿,900,20\n")
            rc, out = run(["check", str(cfg2), "--symbols", str(proj)])
            check("区外时不误报 D12", "D12" not in out, out[:300])
    except Exception as exc:                        # noqa: BLE001
        check("合成工程可用作符号源", False, f"{type(exc).__name__}: {exc}")

    # ---- 23. 文档与实现口径一致 ---------------------------------------- #
    doc_codes = set(re.findall(r"^\| (D\d+) \|", DOC, re.M))
    impl_codes = set(re.findall(r'add\("(D\d+)"', SRC))
    check("文档里的 D 代码与实现完全一致",
          doc_codes == impl_codes,
          f"doc={sorted(doc_codes)} impl={sorted(impl_codes)}")
    check("文档写明最多 4 个数据日志", "4 个" in DOC)
    check("文档写明每个文件最大 2 MB", "2 MB" in DOC)
    check("文档写明必须沿触发", "沿触发" in DOC)
    check("文档写明存 CPU 永久存储器（不是存储卡）", "永久存储器" in DOC)
    check("文档写明循环覆盖会吃掉最早记录", "循环" in DOC)
    check("文档写明向导 V 区不能与程序重叠", "重叠" in DOC)

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
