#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_bit_count_check.py —— 位计数的写法与判定回归（纯离线）。

钉九类事：

1. 常量：七条码且只有 BC5 是 WARN、BOUNDARY 八条无粗体无裸「盲区」、
   三个位宽与中文名、移位方向常量。
2. 解析位宽：8 / 字节 / 字 / 双字 / 16位 / 32 / Word / DWord /
   双字优先于字、字节优先于字、64 认不出、空、不确定。
3. 解析次数：8 / 8次 / 八 / 十六 / 三十二 / 八次 / 0 报错 / 1000 报错 /
   非整数认不出。
4. 解析移位指令：字节左移 / 字右移 / 双字左移 / SHL_W / SHRB / SHL_DW /
   ROR_DW / ROL_W / 循环左移（cycle）/ 左移（宽度 None）/
   移一下认不出方向 / 空 / 不确定。
5. 解析其它列：判断移出位（SM1.1 / 溢出位 / 无 / SM0.0 / 空）、
   上一周期值（TEMP / 临时 / INOUT / 输入输出 / VD100 / 无）、
   清零时机（首次循环 / 第一次循环 / 每次调用 / 从不清零 / 不清零）、
   结论（否定先判）、统计对象地址宽度（VB/VW/VD/MD/I0.0 不算）。
6. 逐码：BC0~BC6 每条单独命中一次，并核对文案引的官方原话。
7. 组合：BC1+BC6、BC4+BC6 可叠；BC0 命中后不再往下判；结论认不出的 BC0
   不挡 BC1，且同一行码号从小到大；BC1 可以被次数与统计对象各触发一次。
8. 判不了与不误伤：指令没写宽度、没填判断移出位、干净表退 0、
   只有盲区退 2、有 WARN 退 1。
9. 输出与 demo：退 0/1/2/3、缺列报列名、`--json`、`--map`、gbk、
   带逗号字段、表头别名、`calc --value` 三种写法、`calc --selfcheck` 七组全对；
   demo 十八行十二问题两判不了、七码全覆盖、WARN 只有 BC5。
   文档与编码：参考页引官方原话、有七条码表、有来源、有「不判什么」、
   写明 434 不引用；脚本纯 LF，参考页 CRLF。

跑法：python tests/test_bit_count_check.py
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

import bit_count_check as bc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "bit-count.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "bit_count_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="bcchk_"))
_n = [0]

HEAD = "设备,统计对象,位宽,循环次数,移位指令,判断移出位,上一周期值,清零时机,结论,备注"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8") -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(text.encode(enc))
    return p


def R(obj="1号机", src="I0.0~I0.7", width="8", times="8", sh="字节左移",
      bit="SM1.1", prev="INOUT", clear="首次循环", verdict=""):
    # 默认是一行「写法全对」的：字节数据、8 次、字节左移、看 SM1.1、INOUT、首次循环
    return (obj, src, width, times, sh, bit, prev, clear, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = bc.load_rows(p)
    assert not err, err
    return bc.check(rs)


def codes(rows) -> list[str]:
    f, b, s = run(rows)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows) -> str:
    f, b, s = run(rows)
    return " | ".join(x["text"] for x in f)


def blinds(rows) -> list[str]:
    f, b, s = run(rows)
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = bc.main(args)
        except SystemExit as e:          # argparse 的退出
            rc = int(e.code or 0)
    return rc, buf.getvalue()


def check_file(rows, enc: str = "utf-8", head: str = HEAD) -> tuple[int, str]:
    p = write(csv_of(rows, head), enc)
    return run_main(["check", str(p)])


def rendered(rows) -> str:
    p = write(csv_of(rows))
    rs, err = bc.load_rows(p)
    assert not err, err
    f, b, s = bc.check(rs)
    return bc.render(f, b, s, rs)


# ---------------------------------------------------------------- 1 常量
print("== 1 常量 ==")
check("七条码", len(bc.CHECK_CODES) == 7 and bc.CHECK_CODES[0] == "BC0"
      and bc.CHECK_CODES[-1] == "BC6")
check("码号连续", bc.CHECK_CODES == tuple(f"BC{i}" for i in range(7)))
check("只有 BC5 是 WARN",
      [c for c in bc.CHECK_CODES if bc.SEVERITY[c] == "WARN"] == ["BC5"])
check("其余是 ERROR",
      all(bc.SEVERITY[c] == "ERROR" for c in bc.CHECK_CODES if c != "BC5"))
check("三个位宽", bc.WIDTHS == (8, 16, 32))
check("位宽中文名", bc.WIDTH_CN == {8: "字节", 16: "字", 32: "双字"})
check("BOUNDARY 八条", len(bc.BOUNDARY) == 8, str(len(bc.BOUNDARY)))
check("BOUNDARY 无粗体", all("**" not in b for b in bc.BOUNDARY))
check("BOUNDARY 无裸「盲区」", all("盲区" not in b for b in bc.BOUNDARY))
check("BOUNDARY 有判不了的一条",
      any("看不到顺序" in b for b in bc.BOUNDARY))
check("severity 排序表", bc.SEVERITY_ORDER == {"ERROR": 0, "WARN": 1, "INFO": 2})

# ---------------------------------------------------------------- 2 位宽
print("== 2 位宽 ==")
check("8 → 8", bc.parse_width("8") == (8, None))
check("字节 → 8", bc.parse_width("字节") == (8, None))
check("字 → 16", bc.parse_width("字") == (16, None))
check("双字 → 32", bc.parse_width("双字") == (32, None))
check("16位 → 16", bc.parse_width("16位") == (16, None))
check("32 → 32", bc.parse_width("32") == (32, None))
check("Word → 16", bc.parse_width("Word") == (16, None))
check("DWord → 32", bc.parse_width("DWord") == (32, None))
check("Byte → 8", bc.parse_width("Byte") == (8, None))
check("双字优先于字", bc.parse_width("双字")[0] == 32)
check("字节优先于字", bc.parse_width("字节")[0] == 8)
check("64 认不出", bc.parse_width("64")[1] is not None)
check("位宽空着报错", "空着" in (bc.parse_width("")[1] or ""))
check("位宽不确定不报错只判不了", bc.parse_width("不确定") == (None, "「位宽」填的是不确定，判不了"))

# ---------------------------------------------------------------- 3 次数
print("== 3 循环次数 ==")
check("8 → 8", bc.parse_times("8") == (8, None))
check("8次 → 8", bc.parse_times("8次") == (8, None))
check("八 → 8", bc.parse_times("八") == (8, None))
check("十六 → 16", bc.parse_times("十六") == (16, None))
check("三十二 → 32", bc.parse_times("三十二") == (32, None))
check("八次 → 8", bc.parse_times("八次") == (8, None))
check("16 次带空格 → 16", bc.parse_times("16 次") == (16, None))
check("0 报错", bc.parse_times("0")[1] is not None)
check("1000 报错", bc.parse_times("1000")[1] is not None)
check("非整数认不出", bc.parse_times("八到十六")[1] is not None)
check("次数空着报错", "空着" in (bc.parse_times("")[1] or ""))

# ---------------------------------------------------------------- 4 移位指令
print("== 4 移位指令 ==")
sh, err = bc.parse_shift("字节左移")
check("字节左移 → 8/左/非循环", (sh["w"], sh["dir"], sh["cycle"]) == (8, "左", False))
sh, _ = bc.parse_shift("字右移")
check("字右移 → 16/右", (sh["w"], sh["dir"]) == (16, "右"))
sh, _ = bc.parse_shift("双字左移")
check("双字左移 → 32", sh["w"] == 32)
sh, _ = bc.parse_shift("SHL_W")
check("SHL_W → 16/左", (sh["w"], sh["dir"]) == (16, "左"))
sh, _ = bc.parse_shift("SHRB")
check("SHRB → 8/右", (sh["w"], sh["dir"]) == (8, "右"))
sh, _ = bc.parse_shift("SHL_DW")
check("SHL_DW → 32", sh["w"] == 32)
sh, _ = bc.parse_shift("ROR_DW")
check("ROR_DW → 32/右/循环", (sh["w"], sh["dir"], sh["cycle"]) == (32, "右", True))
sh, _ = bc.parse_shift("ROL_W")
check("ROL_W → 16/左/循环", (sh["w"], sh["dir"], sh["cycle"]) == (16, "左", True))
sh, _ = bc.parse_shift("循环左移")
check("循环左移 → 循环、宽度 None", (sh["w"], sh["cycle"]) == (None, True))
sh, _ = bc.parse_shift("左移")
check("左移 → 宽度 None", sh["w"] is None)
check("移一下认不出方向", bc.parse_shift("移一下")[1] is not None)
check("移位指令空着报错", "空着" in (bc.parse_shift("")[1] or ""))
check("移位指令不确定判不了",
      bc.parse_shift("不确定") == (None, "「移位指令」填的是不确定，判不了"))
check("字循环左移 → 16", bc.parse_shift("字循环左移")[0]["w"] == 16)

# ---------------------------------------------------------------- 5 其它列
print("== 5 其它列 ==")
check("SM1.1 认", bc.parse_bit("SM1.1")[0] == bc.BIT_OK)
check("sm1.1 大小写不敏感", bc.parse_bit("sm1.1")[0] == bc.BIT_OK)
check("溢出位当 SM1.1", bc.parse_bit("溢出位")[0] == bc.BIT_OK)
check("无 → 没判", bc.parse_bit("无")[0] == bc.BIT_NONE)
check("SM0.0 → 别的东西", bc.parse_bit("SM0.0")[0] == bc.BIT_OTHER)
check("判断移出位空着不报错", bc.parse_bit("") == (None, None))
check("TEMP 认", bc.parse_prev("TEMP")[0] == bc.PREV_TEMP)
check("临时变量认", bc.parse_prev("临时变量")[0] == bc.PREV_TEMP)
check("INOUT 认", bc.parse_prev("INOUT")[0] == bc.PREV_INOUT)
check("输入输出认", bc.parse_prev("输入输出")[0] == bc.PREV_INOUT)
check("VD100 → 普通变量", bc.parse_prev("VD100")[0] == bc.PREV_VAR)
check("无 → 不做变化检测", bc.parse_prev("无")[0] == bc.PREV_NONE)
check("首次循环", bc.parse_clear("首次循环")[0] == bc.CLR_FIRST)
check("第一次循环", bc.parse_clear("第一次循环")[0] == bc.CLR_FIRST)
check("每次调用", bc.parse_clear("每次调用")[0] == bc.CLR_EVERY)
check("从不清零", bc.parse_clear("从不清零")[0] == bc.CLR_NEVER)
check("不清零", bc.parse_clear("不清零")[0] == bc.CLR_NEVER)
check("结论否定先判", bc.parse_verdict("不正常")[0] == bc.VD_BAD)
check("结论正常", bc.parse_verdict("正常")[0] == bc.VD_OK)
check("结论不确定", bc.parse_verdict("不确定")[0] == bc.VD_UNK)
check("统计对象 VB → 8", bc.parse_src_width("VB100") == 8)
check("统计对象 VW → 16", bc.parse_src_width("VW100") == 16)
check("统计对象 VD → 32", bc.parse_src_width("VD200") == 32)
check("统计对象 MD → 32", bc.parse_src_width("MD10") == 32)
check("统计对象 I0.0~I0.7 不算宽度", bc.parse_src_width("I0.0~I0.7") is None)
check("统计对象空着不算宽度", bc.parse_src_width("") is None)

# ---------------------------------------------------------------- 6 逐码
print("== 6 逐码 ==")
check("干净行不报", codes([R()]) == [])
check("BC0 设备空", codes([R(obj="")]) == ["BC0"])
check("BC0 位宽认不出", codes([R(width="64")]) == ["BC0"])
check("BC0 次数认不出", codes([R(times="八到十六")]) == ["BC0"])
check("BC0 移位指令空着", codes([R(sh="")]) == ["BC0"])
check("BC0 文案说设备空", "设备这一列空着" in texts([R(obj="")]))
check("BC0 文案带列名", "「位宽」" in texts([R(width="64")]))

check("BC1 字节 16 次", codes([R(times="16")]) == ["BC1"])
check("BC1 字 8 次", codes([R(src="VW100", width="16", times="8", sh="字左移")]) == ["BC1"])
check("BC1 双字 16 次",
      codes([R(src="VD200", width="32", times="16", sh="双字左移")]) == ["BC1"])
check("BC1 引官方原话", "由于一个字节为8位，所以循环次数为8" in texts([R(times="16")]))
check("BC1 少移说漏一头", "偏小" in texts([R(times="4")]))
check("BC1 循环移位多移说重复计数",
      "绕回来" in texts([R(src="VW100", width="16", times="32", sh="字循环左移")]))
check("BC1 普通移位多移标 inferred",
      "inferred" in texts([R(times="16")]))
check("BC1 统计对象宽度不符", codes([R(src="VD200", width="8", times="8")]) == ["BC1"])
check("BC1 统计对象文案说没数到",
      "没数到" in texts([R(src="VD200", width="8", times="8")]))
check("BC1 统计对象比位宽窄说会数隔壁",
      "隔壁" in texts([R(src="VB0", width="32", times="32", sh="双字左移")]))
check("次数与位宽一致不报", codes([R(times="8")]) == [])

check("BC2 字数据用字节左移",
      codes([R(src="VW100", width="16", times="16", sh="字节左移")]) == ["BC2"])
check("BC2 字节数据用字左移", codes([R(sh="字左移")]) == ["BC2"])
check("BC2 文案说窄了漏高位",
      "没被数到" in texts([R(src="VW100", width="16", times="16", sh="字节左移")]))
check("BC2 文案说宽了数隔壁",
      "隔壁" in texts([R(sh="字左移")]))
check("BC2 引官方字节左移", "字节左移指令" in texts([R(sh="字左移")]))
check("BC2 宽度对得上不报",
      codes([R(src="VD200", width="32", times="32", sh="双字右移")]) == [])

check("BC3 判断 SM0.0", codes([R(bit="SM0.0")]) == ["BC3"])
check("BC3 判断填无", codes([R(bit="无")]) == ["BC3"])
check("BC3 引官方程序段 6",
      "利用特殊寄存器 SM1.1 检测移位指令移出位是否为 1" in texts([R(bit="无")]))
check("BC3 说 Overflow_Illegal", "Overflow_Illegal" in texts([R(bit="SM0.0")]))
check("BC3 不看移出位说变成移位次数",
      "移位次数" in texts([R(bit="无")]))
check("BC3 SM1.1 不报", codes([R(bit="SM1.1")]) == [])

check("BC4 上一周期值放 TEMP", codes([R(prev="TEMP")]) == ["BC4"])
check("BC4 引官方页脚勘误",
      "TEMP变量类型需要改成INOUT变量类型" in texts([R(prev="TEMP")]))
check("BC4 INOUT 不报", codes([R(prev="INOUT")]) == [])
check("BC4 放 V 区不报", codes([R(prev="VD100")]) == [])

check("BC5 从不清零", codes([R(clear="从不清零")]) == ["BC5"])
check("BC5 引官方程序段 4", "第一次循环时，清零输出计数" in texts([R(clear="从不清零")]))
check("BC5 是 WARN", [x["severity"] for x in run([R(clear="从不清零")])[0]] == ["WARN"])
check("BC5 说越滚越大", "越滚越大" in texts([R(clear="从不清零")]))
check("每次调用清零不报", codes([R(clear="每次调用")]) == [])

check("BC6 结论写正常但有 BC1", codes([R(times="16", verdict="正常")]) == ["BC1", "BC6"])
check("BC6 结论写有问题不报", codes([R(times="16", verdict="有问题")]) == ["BC1"])
check("BC6 干净行不报", codes([R(verdict="正常")]) == [])

# ---------------------------------------------------------------- 7 组合
print("== 7 组合 ==")
check("BC4+BC6 可叠", codes([R(prev="TEMP", verdict="正常")]) == ["BC4", "BC6"])
check("BC1+BC2+BC6 可叠",
      codes([R(width="16", times="8", sh="字节左移", verdict="正常")])
      == ["BC1", "BC2", "BC6"])
check("BC0 命中后不再往下判",
      codes([R(sh="", times="16", verdict="正常")]) == ["BC0"])
check("结论认不出的 BC0 不挡 BC1",
      codes([R(times="16", verdict="大概吧")]) == ["BC0", "BC1"])
check("同一行码号从小到大", codes([R(times="16", verdict="大概吧")]) == ["BC0", "BC1"])
check("BC1 可被次数与统计对象各触发一次",
      codes([R(src="VD200", width="8", times="16")]) == ["BC1", "BC1"])
check("两行各报各的", len(codes([R(times="16"), R(prev="TEMP")])) == 2)

# ---------------------------------------------------------------- 8 判不了
print("== 8 判不了与不误伤 ==")
check("指令没写宽度进盲区",
      len(blinds([R(sh="左移")])) == 1)
check("指令没写宽度不退 0", check_file([R(sh="左移")])[0] == 2)
check("没填判断移出位进盲区",
      len(blinds([R(bit="")])) == 1)
check("没填判断移出位不报 BC3", codes([R(bit="")]) == [])
check("没填判断移出位文案说判不了",
      "没填「判断移出位」" in blinds([R(bit="")])[0])
check("干净表退 0", check_file([R(), R(src="VW100", width="16", times="16", sh="字左移")])[0] == 0)
check("有 ERROR 退 1", check_file([R(times="16")])[0] == 1)
check("只有 WARN 也退 1", check_file([R(clear="从不清零")])[0] == 1)
check("问题与盲区都有退 1", check_file([R(times="16"), R(sh="左移")])[0] == 1)
check("空文件退 3", run_main(["check", str(write("", "utf-8"))])[0] == 3)
check("只有表头退 3", run_main(["check", str(write(HEAD + "\n"))])[0] == 3)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
rc, out = check_file([R()], head="设备,位宽,循环次数\n1号机,8,8\n")
check("缺列退 3", rc == 3)
check("缺列报列名", "移位指令" in out)

# ---------------------------------------------------------------- 9 输出
print("== 9 输出与 demo ==")
rc, out = check_file([R(), R(times="16")])
check("汇总行有行数", "核对 2 行" in out)
check("汇总行分位宽", "字节 2 行" in out)
check("汇总行有问题数", "问题 1 条" in out)
check("渲染有边界节", "边界：" in out)
check("渲染 BC5 排在 ERROR 之后", rendered([R(clear="从不清零"), R(times="16")]).index("BC1")
      < rendered([R(clear="从不清零"), R(times="16")]).index("BC5"))
check("渲染干净表说这几行是通的", "这几行是通的" in rendered([R()]))
rc, out = check_file([R()], enc="gbk")
check("gbk 也能读", rc == 0)
rc, out = check_file([R(src="VD200", width="8", times="8")])
check("带逗号的字段不影响", rc == 1)
rc, out = check_file([R()], head="设备,要统计的,数据宽度,次数,助记符,移出位,上次值,清零,结论,备注")
check("表头别名能用", rc == 0)
p = write(csv_of([R(times="16")]))
rc, out = run_main(["check", str(p), "--json"])
d = json.loads(out)
check("--json 有 findings", len(d["findings"]) == 1)
check("--json 有 codes", d["codes"]["BC5"] == "WARN")
check("--json 有 boundary", len(d["boundary"]) == 8)
rc, out = run_main(["check", str(p), "--map"])
check("--map 附在输出前", out.index("位计数：统计") < out.index("核对 1 行"))
rc, out = run_main(["map"])
check("map 退 0", rc == 0)
check("map 有七条码", all(c in out for c in bc.CHECK_CODES))
check("map 有官方场景", "I0.0~I0.7" in out)
rc, out = run_main(["paths"])
check("paths 退 0", rc == 0)
check("paths 五步", out.count("第 ") >= 5)
rc, out = run_main(["demo"])
check("demo 退 0", rc == 0)
check("demo 十八行", out.strip().count("\n") == 18, str(out.strip().count("\n")))

rc, out = run_main(["calc", "--value", "182"])
check("calc 182 得 5", "1 的个数：5" in out)
check("calc 182 说 5 台在运行", "5 台在运行" in out)
rc, out = run_main(["calc", "--value", "2#10110110"])
check("calc 二进制写法", "1 的个数：5" in out)
rc, out = run_main(["calc", "--value", "16#FF"])
check("calc 十六进制写法", "1 的个数：8" in out)
rc, out = run_main(["calc", "--value", "182", "--width", "16"])
check("calc 指定位宽", "位宽 16" in out)
rc, out = run_main(["calc", "--value", "300", "--width", "8"])
check("calc 装不进报出来", "装不进" in out)
rc, out = run_main(["calc", "--value", "-5"])
check("calc 负数不替你解释", "负数" in out)
check("calc 非数退 3", run_main(["calc", "--value", "abc"])[0] == 3)
check("calc 不给参数退 3", run_main(["calc"])[0] == 3)
rc, out = run_main(["calc", "--selfcheck"])
check("selfcheck 全对", "7 组对上 7 组" in out, out)
check("selfcheck 无 FAIL", "FAIL" not in out)

# demo 实测
p = write(bc._demo_text())
rs, err = bc.load_rows(p)
f, b, s = bc.check(rs)
for x in f:
    SEEN.add(x["code"])
check("demo 十八行", len(rs) == 18)
check("demo 十二个问题", len(f) == 12, str(len(f)))
check("demo 两处判不了", len(b) == 2, str(len(b)))
check("demo 七码全覆盖", {x["code"] for x in f} == set(bc.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
check("demo 只有 BC5 是 WARN",
      {x["code"] for x in f if x["severity"] == "WARN"} == {"BC5"})
check("demo 字节 11 行", "字节 11 行" in bc.render(f, b, s, rs))

# 文档与编码
check("参考页引官方 8 位原话", "由于一个字节为8位，所以循环次数为8" in DOC)
check("参考页引官方 SM1.1 原话", "检测移位指令移出位是否为 1" in DOC)
check("参考页引官方页脚勘误", "TEMP变量类型需要改成INOUT变量类型" in DOC)
check("参考页引官方场景", "8台设备的运行状态反馈I0.0~I0.7" in DOC)
check("参考页有七条码表", all(f"| **{c}** |" in DOC for c in bc.CHECK_CODES))
check("参考页有来源节", "## 十二、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页写明 434 不引用", "materialaggregation_434" in DOC and "不引用" in DOC)
check("参考页引 454", "materialaggregation_454" in DOC)
check("参考页写左右移都行", "方向只影响先后顺序" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本引用官方页码", "materialaggregation_454" in SRC)
check("脚本写明 434 不外推", "materialaggregation_434" in SRC and "不外推" in SRC)

check("七条码都被测到过", set(bc.CHECK_CODES) <= SEEN,
      str(sorted(set(bc.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
