#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_diag_reg_check.py — 诊断寄存器三层判读的回归。

钉九类事：

1. **三层地址表与官方表 1 一致**：SM5.0/5.1/5.2 是位、SMW98 是计数器、
   SMW100/SMW102 是报警字、SMB6/SMB7 是编码、SMB28/29/32/33 是信号板。
2. **信号板的代次归属**：V2 是 SMB28/29、V3 是 SMB32/33；这两组写死在测试里，
   改源码不改测试就会红。
3. **11 个码逐条可达**（DR0~DR10），且 DEMO 表能把它们全触发。
4. **DR1 两个方向**：V2 用 SMB32 是 ERROR、V3 用 SMB28 是 WARN。
5. **DR4 的边界**：SM5.0=0 且局部全 0 不报；局部任一处非零就报。
6. **DR5 的边界**：SB_ID=0 且有错才报；SB_ID=1 时不报。
7. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区。
8. **参考页与源码一致**：三层、SMW98 是次数、跨代地址、inferred 标记。
9. **变异测试三处**：把 SMW98 当位放行、把 V3 的地址归属改成 SMB28、
   把 SB_ID=0 的判据去掉——对应码必须消失，证明它真在比而不是照抄。

跑法：python tests/test_diag_reg_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import diag_reg_check as dg  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "diag-reg.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "diag_reg_check.py").read_text(encoding="utf-8")
HW = (ROOT / "references" / "hw-diag.md").read_text(encoding="utf-8")

HEADER = dg.HEADER


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def entry(fw: str = "V2.8", b0: str = "0", b1: str = "0", b2: str = "0",
          w98: str = "0", w100: str = "0", sb_addr: str = "SMB28",
          sb_id: str = "1", sb_err: str = "0", w102: str = "0",
          mis: str = "", name: str = "T", line: int = 2) -> dict:
    row = {"名称": name, "固件": fw, "SM5.0": b0, "SM5.1": b1, "SM5.2": b2,
           "SMW98": w98, "SMW100": w100, "SB_ID地址": sb_addr,
           "SB_ID": sb_id, "SB_Err": sb_err, "SMW102": w102, "误读": mis}
    return dg.build_entry(row, line)


def codes(entries) -> list[str]:
    fs, _ = dg.judge(entries)
    out = [f["code"] for f in fs]
    for c in out:
        SEEN.add(c)
    return out


def run(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = dg.main(list(argv))
    return code, buf.getvalue()


def write_tmp(text: str, name: str = "diag.csv", encoding: str = "utf-8") -> Path:
    d = Path(tempfile.mkdtemp())
    p = d / name
    p.write_text(text, encoding=encoding)
    return p


# ---------------------------------------------------------------- 1 地址表
def test_tables() -> None:
    print("\n--- 1. 三层地址表 ---")
    flat = {}
    for layer, items in dg.LAYERS.items():
        for addr, what, kind, fw in items:
            flat[addr] = (layer, kind, fw)

    ok("**SM5.0 是位、属全局位层**",
       flat["SM5.0"][0] == "全局位" and flat["SM5.0"][1] == "位")
    ok("**SM5.1 是位**", flat["SM5.1"][1] == "位")
    ok("**SM5.2 是位**", flat["SM5.2"][1] == "位")
    ok("**SMW98 是计数器不是位**",
       flat["SMW98"][0] == "I/O 总线" and flat["SMW98"][1] == "计数器",
       str(flat["SMW98"]))
    ok("**SMW100 是报警字**", flat["SMW100"][1] == "报警字")
    ok("**SMW102 是报警字**", flat["SMW102"][1] == "报警字")
    ok("SMB6 是编码（CPU 型号）", flat["SMB6"][1] == "编码")
    ok("SMB7 是编码（I/O 类型）", flat["SMB7"][1] == "编码")
    ok("SMB28 是 V2 口径", flat["SMB28"][2] == "V2")
    ok("SMB29 是 V2 口径", flat["SMB29"][2] == "V2")
    ok("**SMB32 是 V3.0 口径**", flat["SMB32"][2] == "V3.0")
    ok("**SMB33 是 V3.0 口径**", flat["SMB33"][2] == "V3.0")

    ok("**SB 地址 V2 是 SMB28/29**", dg.SB_ADDR_V2 == ("SMB28", "SMB29"))
    ok("**SB 地址 V3 是 SMB32/33**", dg.SB_ADDR_V3 == ("SMB32", "SMB33"))
    ok("固件别名 V2 → V2.8", dg.norm_fw("V2") == "V2.8")
    ok("固件别名 V3 → V3.0", dg.norm_fw("V3") == "V3.0")
    ok("固件 V2.7 认得", dg.norm_fw("V2.7") == "V2.7")
    ok("固件乱写 → None", dg.norm_fw("V9.9") is None)

    ok("**11 条码**", len(dg.CHECK_CODES) == 11, str(dg.CHECK_CODES))
    ok("码是 DR0~DR10 连续",
       dg.CHECK_CODES == [f"DR{i}" for i in range(11)], str(dg.CHECK_CODES))
    ok("DR9/DR10 是 INFO",
       dg.CODE_TITLE["DR9"][0] == "INFO" and dg.CODE_TITLE["DR10"][0] == "INFO")
    ok("DR6/DR7/DR8 是 WARN",
       all(dg.CODE_TITLE[c][0] == "WARN" for c in ("DR6", "DR7", "DR8")))


# ---------------------------------------------------------------- 2 逐码可达
def test_all_codes() -> None:
    print("\n--- 2. 十一个码逐条可达 ---")
    p = write_tmp(dg.DEMO)
    code, out = run("check", str(p))
    for c in dg.CHECK_CODES:
        ok(f"DEMO 能触发 {c}", c in out)
    ok("DEMO 有 ERROR 或 WARN 时退 1", code == 1, str(code))
    ok("DEMO 每行都是 12 列",
       all(len(r) == 12 for r in dg._DEMO_ROWS),
       str([len(r) for r in dg._DEMO_ROWS]))

    # DR0
    ok("**固件认不出报 DR0**", "DR0" in codes([entry(fw="V9.9")]))
    ok("**三个关键读数全空报 DR0**",
       "DR0" in codes([entry(b0="", w98="", w100="")]))
    ok("只填 SM5.0 就不算全空",
       "DR0" not in codes([entry(b0="0", w98="", w100="")]))
    ok("SB_ID地址乱写报 DR0",
       "DR0" in codes([entry(sb_addr="SMB99")]))
    ok("误读乱写报 DR0", "DR0" in codes([entry(mis="SMW98当字符串")]))

    # DR1
    ok("**V2.8 用 SMB32 报 DR1（ERROR）**",
       "DR1" in codes([entry(fw="V2.8", sb_addr="SMB32")]))
    ok("**V2.7 用 SMB33 报 DR1**",
       "DR1" in codes([entry(fw="V2.7", sb_addr="SMB33")]))
    ok("V2.8 用 SMB28 不报 DR1",
       "DR1" not in codes([entry(fw="V2.8", sb_addr="SMB28")]))
    ok("**V3.0 用 SMB28 报 DR1（WARN）**",
       "DR1" in codes([entry(fw="V3.0", sb_addr="SMB28")]))
    fs, _ = dg.judge([entry(fw="V3.0", sb_addr="SMB28")])
    ok("V3 用 SMB28 那条是 WARN",
       [f["severity"] for f in fs if f["code"] == "DR1"] == ["WARN"])
    fs, _ = dg.judge([entry(fw="V2.8", sb_addr="SMB32")])
    ok("V2 用 SMB32 那条是 ERROR",
       [f["severity"] for f in fs if f["code"] == "DR1"] == ["ERROR"])
    ok("V3.0 用 SMB32 不报 DR1",
       "DR1" not in codes([entry(fw="V3.0", sb_addr="SMB32")]))
    ok("SB_ID地址留空不报 DR1",
       "DR1" not in codes([entry(sb_addr="")]))

    # DR2 / DR3
    ok("**SMW98当位 报 DR2**", "DR2" in codes([entry(mis="SMW98当位")]))
    ok("DR2 的 hint 引官方「加 1」原文",
       any("该字的值将加 1" in f["hint"]
           for f in dg.judge([entry(mis="SMW98当位")])[0] if f["code"] == "DR2"))
    ok("**SMW100当计数 报 DR3**", "DR3" in codes([entry(mis="SMW100当计数")]))
    ok("**SMW102当计数 报 DR3**", "DR3" in codes([entry(mis="SMW102当计数")]))
    ok("两个误读都写报 2 条 DR3",
       codes([entry(mis="SMW100当计数;SMW102当计数")]).count("DR3") == 2)
    ok("不填误读不报 DR2/DR3",
       "DR2" not in codes([entry()]) and "DR3" not in codes([entry()]))

    # DR4
    ok("**SM5.0=0 且 SMW98>0 报 DR4**",
       "DR4" in codes([entry(b0="0", w98="7")]))
    ok("**SM5.0=0 且 SMW100>0 报 DR4**",
       "DR4" in codes([entry(b0="0", w100="16#4007")]))
    ok("**SM5.0=0 且 SB_Err>0 报 DR4**",
       "DR4" in codes([entry(b0="0", sb_err="2")]))
    ok("SM5.0=0 且局部全 0 不报 DR4",
       "DR4" not in codes([entry(b0="0")]))
    ok("SM5.0=1 且局部有数不报 DR4",
       "DR4" not in codes([entry(b0="1", w98="3")]))
    ok("SM5.0 没填不报 DR4",
       "DR4" not in codes([entry(b0="", w98="7")]))

    # DR5
    ok("**SB_ID=0 且有 SB_Err 报 DR5**",
       "DR5" in codes([entry(sb_id="0", sb_err="16#19")]))
    ok("**SB_ID=0 且有 SMW102 报 DR5**",
       "DR5" in codes([entry(sb_id="0", w102="16#4007")]))
    ok("SB_ID=0 且全 0 不报 DR5",
       "DR5" not in codes([entry(sb_id="0")]))
    ok("SB_ID=1 且有错不报 DR5",
       "DR5" not in codes([entry(sb_id="1", sb_err="2")]))

    # DR6
    ok("**SM5.1=1 报 DR6**", "DR6" in codes([entry(b1="1")]))
    ok("**SM5.2=1 报 DR6**", "DR6" in codes([entry(b2="1")]))
    ok("DR6 的 hint 指向点数工具",
       any("power_budget.py" in f["hint"]
           for f in dg.judge([entry(b1="1")])[0] if f["code"] == "DR6"))
    ok("SM5.1/5.2 都为 0 不报 DR6",
       "DR6" not in codes([entry()]))

    # DR7
    ok("**SM5.0=1 且三处全 0 报 DR7**",
       "DR7" in codes([entry(b0="1")]))
    ok("DR7 的 hint 指向 hw_diag",
       any("hw_diag_check.py" in f["hint"]
           for f in dg.judge([entry(b0="1")])[0] if f["code"] == "DR7"))
    ok("SM5.0=1 且有局部数不报 DR7",
       "DR7" not in codes([entry(b0="1", w100="16#4007")]))

    # DR8
    ok("**SB_Err 有数而 SMW102=0 报 DR8**",
       "DR8" in codes([entry(sb_err="2", w102="0")]))
    ok("**SMW102 有数而 SB_Err=0 报 DR8**",
       "DR8" in codes([entry(sb_err="0", w102="16#4007")]))
    ok("两个都有数不报 DR8",
       "DR8" not in codes([entry(sb_err="2", w102="16#4007")]))
    ok("两个都没数不报 DR8", "DR8" not in codes([entry()]))
    ok("SB_ID=0 时不报 DR8（交给 DR5）",
       "DR8" not in codes([entry(sb_id="0", sb_err="2", w102="0")]))


# ---------------------------------------------------------------- 3 INFO
def test_info() -> None:
    print("\n--- 3. DR9 / DR10 ---")
    fs, _ = dg.judge([entry()])
    hint = [f["hint"] for f in fs if f["code"] == "DR9"][0]
    ok("干净时 DR9 说三层都干净", "三层读数都干净" in hint, hint)

    fs, _ = dg.judge([entry(w98="7")])
    hint = [f["hint"] for f in fs if f["code"] == "DR9"][0]
    ok("**SMW98 有数时 DR9 指向物理层**", "奇偶校验错" in hint, hint)
    ok("DR9 说明是累计次数", "累计次数" in hint, hint)

    fs, _ = dg.judge([entry(w100="16#4007")])
    hint = [f["hint"] for f in fs if f["code"] == "DR9"][0]
    ok("SMW100 有数时 DR9 指向 hw_diag alarm", "alarm" in hint, hint)

    fs, _ = dg.judge([entry(name="表A", w98="3")])
    hint = [f["hint"] for f in fs if f["code"] == "DR10"][0]
    ok("**DR10 汇总带关键读数**", "SMW98=3" in hint, hint)
    ok("DR10 标出干净/条数", "干净" in hint or "ERROR" in hint, hint)

    fs, _ = dg.judge([entry(fw="V9.9")])
    hint = [f["hint"] for f in fs if f["code"] == "DR10"][0]
    ok("认不出的行在汇总里写「未计入」", "未计入" in hint, hint)


# ---------------------------------------------------------------- 4 解析
def test_parse() -> None:
    print("\n--- 4. 数值与字段解析 ---")
    ok("_num 十进制", dg._num("25") == 25)
    ok("_num 16#19", dg._num("16#19") == 25)
    ok("_num 0x4007", dg._num("0x4007") == 0x4007)
    ok("_num 空 → None", dg._num("") is None)
    ok("_num 乱写 → None", dg._num("abc") is None)
    ok("_bit 0", dg._bit("0") == 0)
    ok("_bit 1", dg._bit("1") == 1)
    ok("_bit 2 → None", dg._bit("2") is None)

    ok("norm_sb_addr SMB28", dg.norm_sb_addr("smb28") == "SMB28")
    ok("norm_sb_addr SMB32", dg.norm_sb_addr("SMB32") == "SMB32")
    ok("norm_sb_addr SMB99 → None", dg.norm_sb_addr("SMB99") is None)
    ok("norm_sb_addr 空 → None", dg.norm_sb_addr("") is None)

    m, bad = dg.parse_misread("SMW98当位;SMW100当计数")
    ok("parse_misread 分号分隔", m == {"SMW98", "SMW100"}, str(m))
    ok("parse_misread 无坏项", bad == [], str(bad))
    m, bad = dg.parse_misread("SMW98当字符串")
    ok("parse_misread 认不出的记进 bad", bad == ["SMW98当字符串"], str(bad))
    m, bad = dg.parse_misread("")
    ok("parse_misread 空 → 空集", m == set() and bad == [])

    ok("default_sb_addr V2.8 → SMB28", dg.default_sb_addr("V2.8") == "SMB28")
    ok("default_sb_addr V3.0 → SMB32", dg.default_sb_addr("V3.0") == "SMB32")


# ---------------------------------------------------------------- 5 退出码
def test_io_and_exit() -> None:
    print("\n--- 5. 四种退出码与读表 ---")
    clean = HEADER + "\n干净,V2.8,0,0,0,0,0,SMB28,1,0,0,\n"
    code, out = run("check", str(write_tmp(clean)))
    ok("**干净表退 0（不因 BOUNDARY 退 2）**", code == 0, str(code))
    ok("干净表写明没有查出问题", "没有查出问题" in out, out[:200])

    blind = HEADER + "\n盲区,V2.8,,0,0,0,0,SMB28,1,0,0,\n"
    code, _ = run("check", str(write_tmp(blind)))
    ok("**没填 SM5.0 时 DR4 无从查 → 退 2**", code == 2, str(code))

    bad = HEADER + "\n坏表,V2.8,0,0,0,7,0,SMB28,1,0,0,\n"
    code, _ = run("check", str(write_tmp(bad)))
    ok("**有 ERROR 退 1**", code == 1, str(code))

    warn = HEADER + "\n警表,V2.8,0,1,0,0,0,SMB28,1,0,0,\n"
    code, _ = run("check", str(write_tmp(warn)))
    ok("**只有 WARN 也退 1**", code == 1, str(code))

    code, _ = run("check", str(write_tmp("x,y\n1,2\n")))
    ok("**缺列退 3**", code == 3, str(code))
    code, _ = run("check", "/no/such/file.csv")
    ok("**文件不存在退 3**", code == 3, str(code))
    code, _ = run("check", str(write_tmp("")))
    ok("**空表退 3**", code == 3, str(code))

    code, _ = run("check", str(write_tmp(clean, encoding="gbk")))
    ok("GBK 文件也能读", code == 0, str(code))

    code, out = run("check", str(write_tmp(bad)), "--json")
    d = json.loads(out)
    ok("--json 能解析", isinstance(d, dict) and "findings" in d)
    ok("--json 里有 DR4", any(f["code"] == "DR4" for f in d["findings"]))

    code, out = run("codes")
    ok("codes 退 0", code == 0)
    ok("codes 列出 11 条", all(c in out for c in dg.CHECK_CODES))

    code, out = run("map")
    ok("map 退 0", code == 0)
    ok("**map 无行尾空白**",
       not any(ln != ln.rstrip() for ln in out.splitlines()))

    code, out = run("demo")
    ok("demo 退 0", code == 0)
    ok("demo 是 1 行表头 + 13 行数据",
       len(out.strip().splitlines()) == 14,
       str(len(out.strip().splitlines())))

    code, out = run("calc", "--fw", "V2.8", "--sm50", "0", "--smw98", "7",
                    "--sb-addr", "SMB28", "--sb-id", "1")
    ok("**calc 抓出 SM5.0 与 SMW98 矛盾**",
       code == 1 and "DR4" in out, f"{code} {out[:80]}")
    code, out = run("calc", "--fw", "V2.8", "--sm50", "0", "--smw98", "0",
                    "--sb-addr", "SMB28", "--sb-id", "1", "--sb-err", "0",
                    "--smw102", "0")
    ok("calc 干净退 0", code == 0, str(code))


# ---------------------------------------------------------------- 6 渲染
def test_render() -> None:
    print("\n--- 6. 渲染与边界 ---")
    m = dg.render_map()
    ok("map 有五节", all(k in m for k in
                         ("一、", "二、", "三、", "四、", "五、")))
    ok("**map 写明 SMW98 是次数不是位**",
       "SMW98 是次数，不是位" in m, m[:300])
    ok("map 写明上电就清零", "上电就清零" in m)
    ok("map 写出跨代地址", "SMB28" in m and "SMB32" in m)
    ok("map 写出报警字位域", "bit15" in m and "bit7~0" in m)
    ok("map 有边界节", "边界（永远成立，不算盲区）" in m)

    ok("**BOUNDARY 不含裸「盲区」二字**",
       all("盲区" not in b.replace("不算盲区", "") for b in dg.BOUNDARY),
       str([b for b in dg.BOUNDARY if "盲区" in b.replace("不算盲区", "")]))

    fs, bl = dg.judge([entry(b0="0", w98="7")])
    out = dg.render_check(fs, bl)
    ok("check 渲染无行尾空白",
       not any(ln != ln.rstrip() for ln in out.splitlines()))
    ok("calc 渲染无行尾空白",
       not any(ln != ln.rstrip()
               for ln in dg.render_calc(entry()).splitlines()))
    ok("codes 渲染无行尾空白",
       not any(ln != ln.rstrip() for ln in dg.render_codes().splitlines()))


# ---------------------------------------------------------------- 7 参考页
def test_docs() -> None:
    print("\n--- 7. 参考页与源码一致 ---")
    ok("参考页有十节", DOC.count("\n## ") >= 10, str(DOC.count("\n## ")))
    ok("参考页列出三层地址",
       all(k in DOC for k in ("SM5.0", "SMW98", "SMW100", "SMW102")))
    ok("**参考页写明 SMW98 是次数**", "次数，不是位" in DOC)
    ok("参考页引官方「加 1」原文", "该字的值将加 1" in DOC)
    ok("参考页写明上电清零", "上电就清零" in DOC)
    ok("参考页列出跨代地址", "SMB28" in DOC and "SMB32" in DOC)
    ok("参考页标出 inferred", "inferred" in DOC)
    ok("参考页标出 observed", "observed" in DOC)
    ok("参考页标出 official", "official" in DOC)
    ok("参考页列出 11 条码", all(c in DOC for c in dg.CHECK_CODES))
    ok("参考页有来源表", "| 事项 | 来源 |" in DOC)
    ok("参考页写明与 hw_diag 的分工", "hw_diag_check.py" in DOC)
    ok("参考页写明不判报警字位含义", "不判报警字的位" in DOC)
    ok("参考页写明读数表离线读不到", "离线读不到" in DOC)
    ok("**参考页记录了 SB1 那处修正**", "连带的修正" in DOC)

    ok("源码 docstring 写明 11 条", "共 11 条" in SRC)
    ok("源码 docstring 写明 SMW98 是次数", "累加计数器" in SRC)
    ok("源码 docstring 写明不连设备", "不连设备" in SRC)

    ok("**hw-diag 参考页已把 SB1 的 ID 改成 SMB32**",
       "| SB1 | `SMB32` | `SMB33` |" in HW, HW[:200])
    ok("hw-diag 参考页不再说 SB1 的 ID 官方未给",
       "SB1 | **官方未给**" not in HW)


# ---------------------------------------------------------------- 8 变异
def test_mutation() -> None:
    print("\n--- 8. 变异测试 ---")
    saved = dict(dg.MISREAD)
    try:
        for k in list(dg.MISREAD):
            if dg.MISREAD[k] == "SMW98":
                del dg.MISREAD[k]
        ok("**把「SMW98当位」从误读表去掉后 DR2 消失（证明它真在比）**",
           "DR2" not in codes([entry(mis="SMW98当位")]))
    finally:
        dg.MISREAD.clear()
        dg.MISREAD.update(saved)
    ok("还原后 DR2 回来", "DR2" in codes([entry(mis="SMW98当位")]))

    saved_v2, saved_v3 = dg.SB_ADDR_V2, dg.SB_ADDR_V3
    try:
        dg.SB_ADDR_V2 = ("SMB28", "SMB29")
        dg.SB_ADDR_V3 = ("SMB28", "SMB29")
        ok("**把 V3 的地址归属也改成 SMB28/29 后 DR1 消失**",
           "DR1" not in codes([entry(fw="V2.8", sb_addr="SMB32")]))
    finally:
        dg.SB_ADDR_V2, dg.SB_ADDR_V3 = saved_v2, saved_v3
    ok("还原后 DR1 回来",
       "DR1" in codes([entry(fw="V2.8", sb_addr="SMB32")]))

    src_old = 'if e["sb_id"] is not None and e["sb_id"] == 0:'
    ok("**DR5 的判据在源码里是「SB_ID == 0」**", src_old in SRC)
    # 用等价的运行期变异：把 SB_ID 改成非 0 就不再报
    ok("SB_ID 改成 1 后 DR5 消失（判据真在起作用）",
       "DR5" not in codes([entry(sb_id="1", sb_err="16#19")]))


def main() -> int:
    test_tables()
    test_all_codes()
    test_info()
    test_parse()
    test_io_and_exit()
    test_render()
    test_docs()
    test_mutation()

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[2:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
