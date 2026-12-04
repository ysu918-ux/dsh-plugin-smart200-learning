#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_vspace_check.py — V 区占用总账与保持区规则核对的回归。

钉十类事：

1. **V 区按「型号 × 固件」两个维度**：官方三张表逐格钉死（8/12/16/20 →
   12/16/20/24 → 80/100 KB）。照老手册记「SR40 是 16KB」，在 V2.8 上会白留 4KB。
2. **保持上限三档 10/12/40 KB**，而且**上限可能大于 V 区本身**（V2.7 的 SR20
   只有 8 KB V 区却给了 10 KB 额度），实际可用取小值。
3. **默认一个保持区都没有**（官方原话）——V5 就是这条的守卫。
4. **保持不靠超级电容**、**上电顺序先清零再填初值最后盖保持值**、
   **定时器只保持 TONR**、**T/C 只保持当前值位每次清零**：文案必须说得出。
5. **库区 vs 保持寄存器区是唯一会直接导致通信不上的硬冲突**（V6），
   且 V6 优先于 V3/V7，不能同一对报两遍。
6. **V7 与 V12 不重复报**；但**只压住库区一部分时仍要报重叠**——
   否则 V3 跳过、V12 又不满足包含条件，这一段就谁都不报了（v5.42.0 修的洞）。
7. **码号连续 V0~V12（13 条）**：固件写错是输入错误退 3，不占码。
8. **负余量写「超 N」不写「余 -N」**（v5.39.0 踩过）。
9. **四种退出码**：0 干净 / 1 有问题 / 2 有盲区（不是通过）/ 3 输入错。
10. **干净表退 0**：永远成立的边界说明不算盲区（第十三次钉这条）。

跑法：python tests/test_vspace_check.py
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

import vspace_check as vs  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "vspace-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "vspace_check.py").read_text(encoding="utf-8")

HEADER = "名称,起始,长度,保持,说明"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def cfg(**kw) -> dict:
    base = {"cpu": None, "cpu_raw": None, "fw": None, "v_size": None,
            "hold_limit": None, "hold_other": 0}
    base.update(kw)
    return base


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = vs.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    hit = [f for f in findings if f["code"] == code]
    if hit:
        SEEN.add(code)
    return " / ".join(f["msg"] + " " + (f.get("action") or "") for f in hit)


def run(argv: list[str]) -> tuple[int, str]:
    """同时收 stdout 与 stderr（`calc` 的输入错现在印到 stderr）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = vs.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="vstest_"))

    # ---- 1. 型号归一化 ------------------------------------------------- #
    print("== 1. 型号归一化 ==")
    ok("cpu sr40 → SR40", vs.norm_cpu("cpu sr40") == "SR40")
    ok("SR-40 → SR40", vs.norm_cpu("SR-40") == "SR40")
    ok("ST_60 → ST60", vs.norm_cpu("ST_60") == "ST60")
    ok("空值 → None", vs.norm_cpu("") is None)
    ok("CPU 乱写不报错（归一化不管认不认识）", vs.norm_cpu("XYZ") == "XYZ")

    # ---- 2. 固件归一化（只认三档） ------------------------------------- #
    print("== 2. 固件归一化 ==")
    for raw, want in (("V2.7", "V2.7"), ("2.7", "V2.7"), ("V2.6", "V2.7"),
                      ("V2.8", "V2.8"), ("2.8", "V2.8"), ("V2.9", "V2.8"),
                      ("V3.0", "V3.0"), ("3.0", "V3.0"), ("V3", "V3.0"),
                      ("V3.5", "V3.0"), ("V1.0", "V2.7")):
        ok(f"{raw!r} → {want}", vs.norm_fw(raw) == want, str(vs.norm_fw(raw)))
    ok("固件 V9 认不出", vs.norm_fw("V9") is None)
    ok("固件空串认不出", vs.norm_fw("") is None)
    ok("固件 None 认不出", vs.norm_fw(None) is None)

    # ---- 3. 地址与字节解析 --------------------------------------------- #
    print("== 3. 地址与字节解析 ==")
    for raw, want in (("VB1000", 1000), ("VW1000", 2000), ("VD1000", 4000),
                      ("V1000", 1000), ("1000", 1000), ("vb999", 999)):
        ok(f"{raw!r} → {want} 字节", vs.parse_addr(raw) == want,
           str(vs.parse_addr(raw)))
    ok("地址乱写 XX99 认不出", vs.parse_addr("XX99") is None)
    ok("地址空值认不出", vs.parse_addr("") is None)
    for raw, want in (("12KB", 12288), ("20480", 20480), ("2K", 2048),
                      ("781", 781), ("0.5KB", 512), ("40K", 40960)):
        ok(f"{raw!r} → {want} 字节", vs.parse_bytes(raw) == want,
           str(vs.parse_bytes(raw)))
    ok("字节乱写认不出", vs.parse_bytes("两兆") is None)
    for raw, want in (("是", True), ("y", True), ("√", True), ("true", True),
                      ("1", True), ("否", False), ("×", False), ("0", False)):
        ok(f"保持列 {raw!r} → {want}", vs.parse_bool(raw) is want,
           str(vs.parse_bool(raw)))
    ok("保持列空 → None（没提）", vs.parse_bool("") is None)
    ok("保持列乱写 → None", vs.parse_bool("大概") is None)
    for v, want in ((8192, "8 KB"), (12288, "12 KB"), (20480, "20 KB"),
                    (102400, "100 KB"), (781, "781 B"), (0, "0 B"),
                    (1568, "1.53 KB")):
        ok(f"fmt_b({v}) → {want}", vs.fmt_b(v) == want, vs.fmt_b(v))
    ok("fmt_b(None) → —（不给固件时不崩）", vs.fmt_b(None) == "—")

    # ---- 4. 官方三张表逐格 --------------------------------------------- #
    print("== 4. V 区大小：官方三张表逐格 ==")
    for cpu, a, b, c in (("SR20", 8192, 12288, None),
                         ("ST20", 8192, 12288, None),
                         ("SR30", 12288, 16384, None),
                         ("ST30", 12288, 16384, None),
                         ("SR40", 16384, 20480, 81920),
                         ("ST40", 16384, 20480, 81920),
                         ("SR60", 20480, 24576, 102400),
                         ("ST60", 20480, 24576, 102400)):
        ok(f"{cpu} V2.7 = {a}", vs.v_size(cpu, "V2.7") == a)
        ok(f"{cpu} V2.8 = {b}", vs.v_size(cpu, "V2.8") == b)
        ok(f"{cpu} V3.0 = {c}", vs.v_size(cpu, "V3.0") == c,
           str(vs.v_size(cpu, "V3.0")))
    ok("**V2.8 起整体放大一档**（SR20 8→12、SR30 12→16、SR40 16→20、SR60 20→24）",
       [vs.v_size(c, "V2.8") - vs.v_size(c, "V2.7")
        for c in ("SR20", "SR30", "SR40", "SR60")] == [4096] * 4)
    ok("**V3.0 的 SR40 是 V2.8 的四倍**",
       vs.v_size("SR40", "V3.0") == vs.v_size("SR40", "V2.8") * 4)
    ok("V3.0 表里只有 4 款型号", len(vs.V_BYTES["V3.0"]) == 4)
    ok("V2.7 / V2.8 表里各有 8 款",
       len(vs.V_BYTES["V2.7"]) == 8 and len(vs.V_BYTES["V2.8"]) == 8)
    ok("型号认不出时 v_size 返回 None", vs.v_size("SR99", "V2.8") is None)
    ok("固件认不出时 v_size 返回 None", vs.v_size("SR40", "V9") is None)

    # ---- 5. 保持上限三档 ----------------------------------------------- #
    print("== 5. 保持上限三档 ==")
    ok("**V2.7 及以下 10 KB**", vs.HOLD_LIMIT["V2.7"] == 10240)
    ok("**V2.8 是 12 KB**", vs.HOLD_LIMIT["V2.8"] == 12288)
    ok("**V3.0 是 40 KB**", vs.HOLD_LIMIT["V3.0"] == 40960)
    ok("hold_limit 按代取值", vs.hold_limit("V2.8") == 12288)
    ok("hold_limit 没给固件时 None", vs.hold_limit(None) is None)
    ok("**上限可能大于 V 区本身**：V2.7 SR20 的 8 KB V 区配 10 KB 额度",
       vs.HOLD_LIMIT["V2.7"] > vs.v_size("SR20", "V2.7"))
    ok("V2.8 SR20 的 12 KB 刚好等于 V 区",
       vs.HOLD_LIMIT["V2.8"] == vs.v_size("SR20", "V2.8"))
    ok("V3.0 SR40 的 40 KB 额度远小于 80 KB V 区",
       vs.HOLD_LIMIT["V3.0"] < vs.v_size("SR40", "V3.0"))

    # ---- 6. T/C/M 可保持范围 ------------------------------------------- #
    print("== 6. T/C/M 可保持范围 ==")
    ok("V2.7 与 V2.8 的 T 一样", vs.HOLD_RANGES["V2.7"]["T"]
       == vs.HOLD_RANGES["V2.8"]["T"] == "T0-T31、T64-T95")
    ok("V2.7 的 C 到 C255", vs.HOLD_RANGES["V2.7"]["C"] == "C0-C255")
    ok("**V3.0 的 C 扩到 C511**", "C511" in vs.HOLD_RANGES["V3.0"]["C"])
    ok("**V3.0 的 M 扩到 MB63**", "MB63" in vs.HOLD_RANGES["V3.0"]["M"])
    ok("V3.0 的 T 多了 T316-T413", "T316-T413" in vs.HOLD_RANGES["V3.0"]["T"])
    ok("V3.0 的 T 多了 T256-T261", "T256-T261" in vs.HOLD_RANGES["V3.0"]["T"])
    ok("V2.7 的 M 只到 MB31", "MB31" in vs.HOLD_RANGES["V2.7"]["M"])

    # ---- 7. calc 反算 -------------------------------------------------- #
    print("== 7. calc 反算 ==")
    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V2.8"])
    ok("SR40 + V2.8 → 退 0", rc == 0, f"rc={rc}")
    ok("calc 给出 V 区 20 KB", "20 KB" in out)
    ok("calc 给出 VB0 ~ VB20479", "VB20479" in out)
    ok("calc 给出保持上限 12 KB", "12 KB" in out)
    rc, out = run(["calc", "--cpu", "ST60", "--fw", "V3.0"])
    ok("ST60 + V3.0 → 100 KB", "100 KB" in out)
    ok("ST60 + V3.0 → 保持上限 40 KB", "40 KB" in out)
    rc, out = run(["calc", "--cpu", "SR20", "--fw", "V2.7"])
    ok("**SR20 + V2.7 提示「上限用不满」**", "上限用不满" in out, out[:300])
    ok("SR20 + V2.7 的实际可保持是 8 KB", "**8 KB**" in out)
    rc, out = run(["calc", "--cpu", "SR20", "--fw", "V3.0"])
    ok("**SR20 + V3.0 认不出（官方 V3.0 表没这款）**", rc == 3, f"rc={rc}")
    ok("SR20 + V3.0 时说明只列了 40 与 60", "ST/SR40" in out)
    rc, out = run(["calc", "--cpu", "SR40"])
    ok("calc 少给固件 → 退 3", rc == 3)
    ok("calc 少给固件时提示 V 区按代不同", "按代不同" in out)
    rc, out = run(["calc", "--fw", "V2.8"])
    ok("calc 少给型号 → 给用法并退 3", rc == 3 and "用法" in out)
    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V9"])
    ok("calc 固件认不出 → 退 3", rc == 3)
    ok("calc 固件认不出时列出可填值", "V2.7 / V2.8 / V3.0" in out)
    rc, out = run(["calc", "--cpu", "SR40", "--fw", "V2.8"])
    ok("calc 提醒 V2.8 起放大一档", "整体放大一档" in out)

    # ---- 8. 十三个码逐条触发 ------------------------------------------- #
    print("== 8. 十三个码逐条触发 ==")
    f, _ = vs.check(load(tmp, "坏行,XX99,,否,"), cfg(cpu="SR40", fw="V2.8"))
    ok("V0 起始认不出", "V0" in codes(f))
    ok("V0 文案给出四种可填写法", "VW1000" in msgs(f, "V0"))

    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"), cfg(cpu="SR99", fw="V2.8"))
    ok("V1 CPU 型号认不出", "V1" in codes(f))
    ok("V1 文案列出标准型", "SR20" in msgs(f, "V1"))

    f, _ = vs.check(load(tmp, "越界段,VB20000,2048,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("V2 段超出 V 区", "V2" in codes(f))
    ok("V2 文案给出超出字节数", "超出 1568 字节" in msgs(f, "V2"))
    ok("V2 文案点出「写到别的存储区去了」",
       "写到别的存储区去了" in msgs(f, "V2"))

    f, _ = vs.check(load(tmp, "A段,VB0,1000,否,", "B段,VB500,1000,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("V3 两段重叠", "V3" in codes(f))
    ok("V3 文案给出重叠区间与字节数", "重叠 500 字节" in msgs(f, "V3")
       and "VB500~VB999" in msgs(f, "V3"))

    f, _ = vs.check(load(tmp, "保持区1,VB0,12288,是,", "保持区2,VB12288,1024,是,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("**V4 保持区合计超上限**", "V4" in codes(f))
    ok("V4 文案给出 13 KB 与 12 KB", "13 KB" in msgs(f, "V4")
       and "12 KB" in msgs(f, "V4"))
    ok("V4 文案点出「系统块里根本设不进去」",
       "根本设不进去" in msgs(f, "V4"))
    f, _ = vs.check(load(tmp, "保持区1,VB0,12288,是,", "保持区2,VB12288,1024,是,"),
                    cfg(cpu="SR40", fw="V3.0"))
    ok("V3.0 上同样两张表不超 40 KB", "V4" not in codes(f))

    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"), cfg(cpu="SR40", fw="V2.8"))
    ok("**V5 一个保持段都没标**", "V5" in codes(f))
    ok("V5 引官方原话「默认情况下，CPU 中并未定义保持区域」",
       "默认情况下" in msgs(f, "V5"))
    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"),
                    cfg(cpu="SR40", fw="V2.8", hold_other=512))
    ok("给了 --hold-other 就不再报 V5", "V5" not in codes(f))

    f, _ = vs.check(load(tmp, "库存储区,VB3000,781,否,", "保持寄存器区,VB3200,2000,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("**V6 库区 vs 保持寄存器区**", "V6" in codes(f))
    ok("V6 文案点出「唯一会直接导致通信不上的硬冲突」",
       "唯一会直接导致通信不上" in msgs(f, "V6"))
    ok("**V6 时不重复报 V3**", "V3" not in codes(f), str(codes(f)))

    f, _ = vs.check(load(tmp, "库存储区,VB3000,781,否,", "程序变量,VB3500,1000,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("V7 库区 vs 其它段", "V7" in codes(f))
    ok("V7 文案点出「通信时好时坏」", "通信时好时坏" in msgs(f, "V7"))
    ok("V7 是 WARN 不是 ERROR",
       all(x["severity"] == "WARN" for x in f if x["code"] == "V7"))

    f, _ = vs.check(load(tmp, "奇地址变量,VB5001,100,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("V8 奇数字节起址", "V8" in codes(f))
    ok("V8 文案说明 VD 要 4 的倍数", "4 的倍数" in msgs(f, "V8"))
    f, _ = vs.check(load(tmp, "偶地址变量,VB5000,100,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("偶数字节起址不报 V8", "V8" not in codes(f))

    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"),
                    cfg(cpu="SR40", fw="V2.8", v_size=16384))
    ok("V9 填的 V 区大小不符", "V9" in codes(f))
    ok("V9 文案给出官方值 20 KB", "20 KB" in msgs(f, "V9"))
    ok("V9 文案点出「按型号 × 固件两个维度」",
       "两个维度" in msgs(f, "V9"))
    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"),
                    cfg(cpu="SR40", fw="V2.8", v_size=20480))
    ok("V 区大小填对时不报 V9", "V9" not in codes(f))

    f, _ = vs.check(load(tmp, "占位段,VB0,0,否,"), cfg(cpu="SR40", fw="V2.8"))
    ok("V10 段长度 0", "V10" in codes(f))
    ok("V10 文案说明长度 0 会让重叠检查失效",
       "重叠检查失效" in msgs(f, "V10"))

    f, _ = vs.check(load(tmp, "程序变量,VB0,1000,否,"), cfg(cpu="SR40", fw="V2.8"))
    ok("V11 每次都出 V 区地图", "V11" in codes(f))
    ok("V11 是 INFO 不影响退出码",
       all(x["severity"] == "INFO" for x in f if x["code"] == "V11"))
    ok("V11 文案给出段数与占用", "1 段共占 1000 B" in msgs(f, "V11"))

    f, _ = vs.check(load(tmp, "库存储区,VB3000,781,否,", "保持区,VB2000,4096,是,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("**V12 保持区把库区包进去了**", "V12" in codes(f))
    ok("V12 文案点出「白占保持额度」", "白占保持额度" in msgs(f, "V12"))
    ok("**V12 时不重复报 V3**", "V3" not in codes(f), str(codes(f)))

    # ---- 9. 只压住库区一部分时不能谁都不报 ----------------------------- #
    print("== 9. 库区被部分压住 ==")
    f, _ = vs.check(load(tmp, "库存储区,VB3000,781,否,", "保持区,VB3600,1000,是,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("**保持段只压住库区后半 → 仍报 V3（不能谁都不报）**",
       "V3" in codes(f), str(codes(f)))
    ok("只压住一部分时不报 V12（没整段包住）", "V12" not in codes(f))
    ok("V3 文案给出 181 字节", "181 字节" in msgs(f, "V3"), msgs(f, "V3"))

    # ---- 10. 负余量写「超」不写「余 -N」 ------------------------------- #
    print("== 10. 余量的写法 ==")
    f, _ = vs.check(load(tmp, "A段,VB0,12000,否,", "B段,VB12000,12000,否,"),
                    cfg(cpu="SR40", fw="V2.8"))
    ok("**负余量写「超」**", "**超" in msgs(f, "V11"), msgs(f, "V11"))
    ok("**不写「余 -」**", "余 -" not in msgs(f, "V11"))
    ok("超 3.44 KB 算得对", "超 3.44 KB" in msgs(f, "V11"), msgs(f, "V11"))
    f, _ = vs.check(load(tmp, "A段,VB0,1000,否,"), cfg(cpu="SR40", fw="V2.8"))
    ok("正余量写「余」", "余 19.02 KB" in msgs(f, "V11"), msgs(f, "V11"))

    # ---- 11. 码表与排序 ------------------------------------------------ #
    print("== 11. 码表与排序 ==")
    ok("**码号连续 V0~V12（13 条）**",
       vs.CHECK_CODES == [f"V{i}" for i in range(13)], str(vs.CHECK_CODES))
    ok("CHECK_CODES 无重复", len(vs.CHECK_CODES) == len(set(vs.CHECK_CODES)))
    ok("CHECK_CODES 与源码 add() 用到的码完全一致",
       set(vs.CHECK_CODES) == set(re.findall(r'add\("(V\d+)"', SRC)),
       str(set(vs.CHECK_CODES) ^ set(re.findall(r'add\("(V\d+)"', SRC))))
    ok("源码里没有残留的 V13", "V13" not in SRC)
    ok("固件写错不占检查码（V2 是「段超出 V 区」不是「固件认不出」）",
       "V2  ERROR  段超出 V 区范围" in SRC)
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(vs.DEMO, encoding="utf-8")
    rc, out = run(["check", str(demo_csv), "--cpu", "SR40", "--fw", "V2.8"])
    pairs = re.findall(r"\[(ERROR|WARN|INFO)\s*\] (V\d+) ", out)
    errs = [int(c[1:]) for s, c in pairs if s == "ERROR"]
    warns = [int(c[1:]) for s, c in pairs if s == "WARN"]
    ok("**ERROR 组按码号数字升序（不是字符串序）**", errs == sorted(errs),
       str(errs))
    ok("**WARN 组按码号数字升序**", warns == sorted(warns), str(warns))
    ok("V12 在 WARN 组里排在 V7 之后（字符串序会排到前面）",
       warns.index(12) > warns.index(7), str(warns))

    # ---- 12. 四种退出码 ------------------------------------------------ #
    print("== 12. 退出码 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n程序变量,VB0,1000,否,\n保持变量,VB1000,200,是,\n",
                     encoding="utf-8-sig")
    rc, out = run(["check", str(clean), "--cpu", "SR40", "--fw", "V2.8"])
    ok("**干净表退 0**", rc == 0, f"rc={rc}")
    ok("干净表输出「没有发现问题」", "没有发现问题" in out)
    ok("**干净表不因 BOUNDARY 退 2（第十三次钉这条）**",
       "没查到（盲区）" not in out, out[:400])
    ok("BOUNDARY 单独渲染成「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)
    ok("干净表仍有 1 条 INFO 提示且标明「不是问题」",
       "另有 1 条提示" in out and "不是问题" in out)
    rc, _ = run(["check", str(clean)])
    ok("**什么都不给 → 退 2（有盲区，不是通过）**", rc == 2, f"rc={rc}")
    rc, out = run(["check", str(clean)])
    ok("退 2 时列出两条盲区（型号与固件）", "没查到（盲区）" in out
       and "CPU 型号" in out and "固件版本" in out)
    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--fw", "V9"])
    ok("固件认不出 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--v-size", "两兆"])
    ok("--v-size 认不出 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--hold-limit", "一坨"])
    ok("--hold-limit 认不出 → 退 3", rc == 3)
    rc, _ = run(["check", str(clean), "--cpu", "SR40", "--hold-other", "一坨"])
    ok("--hold-other 认不出 → 退 3", rc == 3)
    rc, _ = run(["check", str(demo_csv), "--cpu", "SR40", "--fw", "V2.8"])
    ok("有 ERROR → 退 1", rc == 1)
    rc, out = run([])
    ok("不给子命令 → 打帮助并退 3", rc == 3 and "usage" in out.lower())

    # ---- 13. 盲区 ------------------------------------------------------ #
    print("== 13. 盲区 ==")
    f, blind = vs.check(load(tmp, "程序变量,VB0,1000,否,"), cfg())
    ok("没给型号报盲区", any("CPU" in b for b in blind))
    ok("没给型号时不报 V1（没给不等于填错）", "V1" not in codes(f))
    ok("没给固件时盲区里写清三档数字",
       any("8/12/16/20" in b and "80/100" in b for b in blind), str(blind))
    f, blind = vs.check(load(tmp, "程序变量,VB0,1000,否,"),
                        cfg(cpu="SR20", fw="V3.0"))
    ok("**V3.0 上 SR20 报「是否还存在未确认」的盲区**",
       any("未确认" in b for b in blind), str(blind))
    ok("V3.0 上 SR20 不硬判 V1（是盲区不是错误）", "V1" not in codes(f))
    f, blind = vs.check(load(tmp, "程序变量,VB0,1000,否,"),
                        cfg(cpu="SR40", fw="V2.8"))
    ok("型号固件都给齐时没有盲区", not blind, str(blind))

    # ---- 14. JSON 输出 ------------------------------------------------- #
    print("== 14. JSON 输出 ==")
    rc, out = run(["check", str(demo_csv), "--cpu", "SR40", "--fw", "V2.8", "--json"])
    data = json.loads(out)
    ok("JSON 有 findings 与 blind", "findings" in data and "blind" in data)
    ok("JSON 里的码与文本模式一致",
       {x["code"] for x in data["findings"]} == codes(
           vs.check(vs.load_rows(demo_csv)[0],
                    cfg(cpu="SR40", fw="V2.8"))[0]))
    ok("JSON 里每条都有 basis 与 confidence",
       all("basis" in x and "confidence" in x for x in data["findings"]))
    ok("JSON 里 basis 只取 official / observed / inferred",
       all(x["basis"] in ("official", "observed", "inferred")
           for x in data["findings"]))

    # ---- 15. demo 与 map ----------------------------------------------- #
    print("== 15. demo 与 map ==")
    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 第一行是表头", out.startswith("名称,"))
    covered = set(re.findall(r"\] (V\d+) ", run(
        ["check", str(demo_csv), "--cpu", "SR40", "--fw", "V2.8"])[1]))
    SEEN.update(covered)
    want = {"V0", "V2", "V3", "V4", "V6", "V7", "V8", "V12"}
    ok("demo 覆盖 V0/V2/V3/V4/V6/V7/V8/V12",
       want <= covered, f"缺 {sorted(want - covered)}")
    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 列出三代 V 区", "V3.0" in out and "V2.8" in out)
    ok("map 写出 80 KB 与 100 KB", "80 KB" in out and "100 KB" in out)
    ok("map 写出保持上限 10 / 12 / 40 KB",
       "10 KB" in out and "12 KB" in out and "40 KB" in out)
    ok("map 点出 V2.8 起放大一档", "整体放大一档" in out)
    ok("map 点出「默认一个保持区都没有」", "默认一个保持区都没有" in out)
    ok("map 点出「保持不靠超级电容」", "不靠超级电容" in out)
    ok("map 列出 V3.0 的 T 扩展段", "T316-T413" in out)
    ok("map 有边界一节", "边界（永远成立，不算盲区）" in out)
    line = next((ln for ln in out.splitlines() if "SR40/ST40" in ln), "")
    ok("**map 的 SR40/ST40 一行同时有 16/20/80 KB（列对齐没挤串）**",
       "16 KB" in line and "20 KB" in line and "80 KB" in line, line)
    line = next((ln for ln in out.splitlines() if "SR20/ST20" in ln), "")
    ok("map 的 SR20/ST20 一行同时有 8/12 KB 与 V3.0 的 —",
       "8 KB" in line and "12 KB" in line and "—" in line, line)

    # ---- 16. 文档与源码同步 -------------------------------------------- #
    print("== 16. 文档与源码同步 ==")
    ok("文档存在且提到工具名", "vspace_check.py" in DOC)
    ok("文档写清三张表的六个数",
       all(f"**{x}**" in DOC for x in ("8 KB", "12 KB", "16 KB",
                                       "20 KB", "80 KB", "100 KB")))
    ok("文档写清保持上限 10 / 40 KB", "**10 KB**" in DOC and "**40 KB**" in DOC)
    ok("文档写清 V2.8 起放大一档", "V2.8 起整体放大一档" in DOC)
    ok("文档引官方原话「默认情况下，CPU 中并未定义保持区域」",
       "默认情况下，CPU 中并未定义保持区域" in DOC)
    ok("文档引官方原话「不依靠于超级电容」", "不依靠于超级电容" in DOC)
    ok("文档写清超级电容只管实时钟", "只管实时钟" in DOC)
    ok("文档写清上电顺序", "先清零、再填初值、最后盖保持值" in DOC)
    ok("文档写清定时器只保持 TONR", "定时器只保持 TONR" in DOC)
    ok("文档写清 T/C 只保持当前值位清零", "位每次上电清零" in DOC)
    ok("文档写清库区 286 / 781 字节", "286" in DOC and "781" in DOC)
    ok("文档列出全部 13 个检查码",
       all(f"| {c} |" in DOC for c in vs.CHECK_CODES))
    ok("文档写清「固件版本写错不占码」", "固件版本写错不占码" in DOC)
    ok("文档写清 V7 与 V12 不重复报", "V7 与 V12 不重复报" in DOC)
    ok("文档写清 V6 优先于 V3/V7", "V6 优先于 V3/V7" in DOC)
    ok("文档有「V 区总账怎么算」一节", "V 区总账怎么算" in DOC)
    ok("文档有边界与盲区一节", "边界与盲区" in DOC)
    ok("文档有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("源码常量与文档一致：HOLD_LIMIT 三档",
       'HOLD_LIMIT = {"V2.7": 10 * 1024, "V2.8": 12 * 1024, "V3.0": 40 * 1024}'
       in SRC)
    ok("源码常量与文档一致：LIB_BYTES 286/781",
       'LIB_BYTES = {"master": 286, "slave": 781}' in SRC)
    ok("BOUNDARY 是常量且单独渲染（不是盲区）",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(vs.BOUNDARY) >= 5)
    ok("BOUNDARY 里注明 V2.7 表 SR30 那格是页面笔误",
       any("笔误" in b for b in vs.BOUNDARY))

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
