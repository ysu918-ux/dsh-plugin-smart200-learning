#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_string_check.py —— 字符串指令核对的回归（纯离线）。

钉十类事：

1. **官方硬数字**：变量 0~254 字符 / 255 字节 / 首字节是长度字节 / 常量 126 字节。
2. **容量 = 分配 − 1**：分 20 字节只能放 19 个字符。
3. **`INDX` 从 1 起算、不含长度字节**：`INDX=0` 报 STR6，越界报 STR5。
4. **两条查找指令的 OUT 是双向管脚**：填常量报 STR8，起点 0 报 STR6。
5. **三条静默失败分开做**：中间含垃圾 STR12、指数形式 STR13、首字符无效 STR14。
6. **常量必须双引号起止**：不成对报 STR11；纯字母没写引号也报 STR11 而不是
   「地址认不出」。
7. **地址宽度**：`I_S` 要 `VW`、`DI_S`/`R_S` 要 `VD`、`S_I` 要 `VW`。
8. **窗口重叠按地址对去重**：三行两两重叠只报一次。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **`CHR_FIND` 的 IN1/IN2 角色不判**：源码里没有按角色分叉的分支。

跑法：python tests/test_string_check.py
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

import string_check as sc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "string-instructions.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "string_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="strchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["程序", "指令", "IN", "IN1", "IN2", "OUT", "INDX", "N",
        "分配", "源长度", "现有长度", "起始位置"]
HEADER = ",".join(COLS)
ORDER = ["pou", "instr", "in_", "in1", "in2", "out", "indx", "n",
         "alloc", "srclen", "curlen", "start"]


def q(v: str) -> str:
    if '"' in v or "," in v:
        return '"' + v.replace('"', '""') + '"'
    return v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m["pou"] = "主程序"
    m.update(kw)
    return ",".join(q(m[k]) for k in ORDER)


def table(*rows: str) -> str:
    return HEADER + "\n" + "\n".join(rows) + "\n"


def run(text: str, *extra: str) -> tuple[int, str]:
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = sc.main(["check", str(p), *extra])
    return rc, out.getvalue() + err.getvalue()


def codes(text: str, *extra: str) -> tuple[int, set[str], str]:
    rc, out = run(text, *extra)
    got = set(re.findall(r"\[\s*(STR\d+)\]", out))
    SEEN.update(got)
    return rc, got, out


def one(r: str) -> tuple[int, set[str], str]:
    return codes(table(r))


# ---------------------------------------------------------------- 1. 常量与码表
print("\n== 1. 常量与码表 ==")
check("变量最多 254 字符", sc.STR_MAX_CHARS == 254)
check("变量最多 255 字节", sc.STR_MAX_BYTES == 255)
check("常量最多 126 字节", sc.CONST_MAX_BYTES == 126)
check("长度字节占 1", sc.LEN_BYTE == 1)
check("255 = 254 + 1", sc.STR_MAX_BYTES == sc.STR_MAX_CHARS + sc.LEN_BYTE)
check("15 个检查码", len(sc.CHECK_CODES) == 15, str(len(sc.CHECK_CODES)))
check("码表从 STR0 到 STR14",
      list(sc.CHECK_CODES) == [f"STR{i}" for i in range(15)])
check("每条码都有标题", all(c in sc.CODE_TITLE for c in sc.CHECK_CODES))
check("每条码都有级别", all(c in sc.SEVERITY for c in sc.CHECK_CODES))
check("六条字符串指令", len(sc.SIX) == 6, str(len(sc.SIX)))
check("六条转换指令", len(sc.CONV) == 6, str(len(sc.CONV)))
check("SSTR_CPY 在六条里", "SSTR_CPY" in sc.SIX)
check("CHR_FIND 在六条里", "CHR_FIND" in sc.SIX)
check("STR14 是 INFO 不是 ERROR", sc.SEVERITY["STR14"] == "INFO")
check("STR7 是 WARN", sc.SEVERITY["STR7"] == "WARN")

# ---------------------------------------------------------------- 2. parse_addr
print("\n== 2. 地址解析 ==")
a = sc.parse_addr("VB100")
check("VB100 是 V 区字节", a and a["area"] == "V" and a["width"] == "B" and a["addr"] == 100)
a = sc.parse_addr("V100")
check("V100 不给宽度按字节", a and a["width"] is None and a["addr"] == 100)
check("V100 算字符串地址", sc.is_string_addr(sc.parse_addr("V100")))
a = sc.parse_addr("vw200")
check("小写也认", a and a["width"] == "W" and a["addr"] == 200)
check("VW 不是字符串地址", not sc.is_string_addr(sc.parse_addr("VW200")))
check("VD 不是字符串地址", not sc.is_string_addr(sc.parse_addr("VD200")))
a = sc.parse_addr("MW10")
check("MW10 是 M 区", a and a["area"] == "M" and a["width"] == "W")
check("MW10 不是字符串地址", not sc.is_string_addr(sc.parse_addr("MW10")))
a = sc.parse_addr("I0.0")
check("位地址 I0.0 能认", a and a["area"] == "I" and a["addr"] == 0)
a = sc.parse_addr("SMW98")
check("SMW98 是 SM 区字", a and a["area"] == "SM" and a["width"] == "W" and a["addr"] == 98)
check("空串返回 None", sc.parse_addr("") is None)
check("乱写返回 None", sc.parse_addr("ABC") is None)
check("带空格也认", sc.parse_addr(" VB 100 ") is not None)

# ---------------------------------------------------------------- 3. 常量与外观
print("\n== 3. 常数字符串 ==")
check('"ABCD" 取出 ABCD', sc.parse_const('"ABCD"') == "ABCD")
check('空常量 "" 取出空串', sc.parse_const('""') == "")
check("没引号不是常量", sc.parse_const("ABCD") is None)
check("只有前引号 → 断", sc.const_broken('"ABCD'))
check("只有后引号 → 断", sc.const_broken('ABCD"'))
check("成对不算断", not sc.const_broken('"ABCD"'))
check("纯字母不像地址", not sc.looks_like_addr("ABCD"))
check("VB100 像地址", sc.looks_like_addr("VB100"))
check("VB1O0 像地址（含数字）", sc.looks_like_addr("VB1O0"))

# ---------------------------------------------------------------- 4. 指令别名
print("\n== 4. 指令名 ==")
check("STR_LEN", sc.parse_instr("STR_LEN") == "STR_LEN")
check("str_len 小写", sc.parse_instr("str_len") == "STR_LEN")
check("STRLEN 无下划线", sc.parse_instr("STRLEN") == "STR_LEN")
check("字符串长度", sc.parse_instr("字符串长度") == "STR_LEN")
check("从字符串复制子字符串 → SSTR_CPY",
      sc.parse_instr("从字符串复制子字符串") == "SSTR_CPY")
check("子字符串不抢成 STR_CPY",
      sc.parse_instr("从字符串复制子字符串") != "STR_CPY")
check("带前缀时长名仍然优先（长名先比）",
      sc.parse_instr("3号网 从字符串复制子字符串") == "SSTR_CPY",
      str(sc.parse_instr("3号网 从字符串复制子字符串")))
check("字符串连接", sc.parse_instr("字符串连接") == "STR_CAT")
check("在字符串中查找字符串", sc.parse_instr("在字符串中查找字符串") == "STR_FIND")
check("查找字符", sc.parse_instr("查找字符") == "CHR_FIND")
check("I_S 认", sc.parse_instr("I_S") == "I_S")
check("STR_XYZ 不认", sc.parse_instr("STR_XYZ") is None)
check("空不认", sc.parse_instr("") is None)

# ---------------------------------------------------------------- 5. 字节数
print("\n== 5. 字节数 ==")
check("ASCII 4 个 = 4 字节", sc.text_bytes("ABCD") == 4)
check("两个汉字 = 4 字节", sc.text_bytes("中文") == 4)
check("混排 3+4=7", sc.text_bytes("ABC中文") == 7)
check("空串 0 字节", sc.text_bytes("") == 0)

# ---------------------------------------------------------------- 6. STR0
print("\n== 6. STR0 认不出 ==")
rc, got, out = one(row(instr="STR_XYZ", in_="VB100", out="VB200"))
check("STR_XYZ 报 STR0", "STR0" in got, out[:200])
check("报 STR0 时退 1", rc == 1)
check("提示里有六条指令", "SSTR_CPY" in out)
rc, got, out = one(row(pou="", instr="STR_CPY", in_="VB100", out="VB200",
                       alloc="20", srclen="5"))
check("程序名空报 STR0", "STR0" in got, out[:200])
check("只缺程序名不报别的错", got == {"STR0"}, str(got))

# ---------------------------------------------------------------- 7. STR1
print("\n== 7. STR1 地址 ==")
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="MW10", alloc="20", srclen="5"))
check("OUT 在 M 区报 STR1", "STR1" in got, out[:300])
check("STR1 文案点出 VB", "必须是 V 区字节地址" in out)
rc, got, out = one(row(instr="STR_CPY", in_="VW100", out="VB200", alloc="20", srclen="5"))
check("IN 给 VW 报 STR1", "STR1" in got)
rc, got, out = one(row(instr="STR_CPY", in_='"ABCD"', out="VB200", alloc="20"))
check("常量放 IN 不报 STR1", "STR1" not in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='"ABCD"', out='"EFGH"', alloc="20"))
check("常量放 OUT 报 STR1", "STR1" in got, out[:300])
check("OUT 常量文案说不能填", "OUT 是目标地址" in out)
rc, got, out = one(row(instr="STR_CPY", in_="VB1O0", out="VB200", alloc="20", srclen="5"))
check("VB1O0 报 STR1 而不是 STR11", "STR1" in got and "STR11" not in got, str(got))
rc, got, out = one(row(instr="STR_LEN", in_="VB100", out="VW500"))
check("STR_LEN 的 OUT 用 VW 合法", not got, str(got))
rc, got, out = one(row(instr="STR_LEN", in_="VB100", out="MW500"))
check("STR_LEN 的 OUT 在 M 区报 STR1", "STR1" in got)

# ---------------------------------------------------------------- 8. STR2
print("\n== 8. STR2 分配 ==")
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="300", srclen="5"))
check("300 字节报 STR2", "STR2" in got, out[:300])
check("STR2 文案给出 255", "255" in out)
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="256", srclen="5"))
check("256 也报", "STR2" in got)
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="255", srclen="5"))
check("255 是上限、不报", "STR2" not in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="1", srclen="5"))
check("只分 1 字节报 STR2", "STR2" in got)
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="2", srclen="1"))
check("分 2 字节不报", "STR2" not in got, out[:300])

# ---------------------------------------------------------------- 9. STR3
print("\n== 9. STR3 复制装不下 ==")
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="10", srclen="20"))
check("源 20 目标 9 报 STR3", "STR3" in got, out[:300])
check("STR3 文案给出至少要多少", "至少要 21" in out)
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="21", srclen="20"))
check("刚好 21 不报", "STR3" not in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='"ABCDE"', out="VB200", alloc="6"))
check("常量源 5 字节 + 1 = 6 刚好", "STR3" not in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='"ABCDE"', out="VB200", alloc="5"))
check("常量源 5 字节但只给 5 报 STR3", "STR3" in got)
rc, got, out = one(row(instr="STR_CPY", in_="VB100", out="VB200", alloc="10"))
check("没给源长度不算（盲区）", "STR3" not in got and rc == 2, f"rc={rc} {got}")

# ---------------------------------------------------------------- 10. STR4
print("\n== 10. STR4 拼接溢出 ==")
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="20", srclen="10", curlen="15"))
check("15+10 超容量 19 报 STR4", "STR4" in got, out[:300])
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="26", srclen="10", curlen="15"))
check("刚好 25 = 容量 25 不报", "STR4" not in got, out[:300])
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="255", srclen="200", curlen="100"))
check("300 字符超 254 上限报 STR4", "STR4" in got, out[:300])
check("超 254 文案点出上限", "254" in out)
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="255", srclen="54", curlen="200"))
check("刚好 254 字符是上限、不报", "STR4" not in got, out[:300])
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="255", srclen="55", curlen="200"))
check("255 字符超上限报 STR4", "STR4" in got, out[:300])
rc, got, out = one(row(instr="STR_CAT", in_="VB100", out="VB200",
                       alloc="30", srclen="10"))
check("没给现有长度不算（盲区）", "STR4" not in got and rc == 2, f"rc={rc}")

# ---------------------------------------------------------------- 11. STR5
print("\n== 11. STR5 子串越界 ==")
rc, got, out = one(row(instr="SSTR_CPY", in_="VB100", out="VB200", indx="8",
                       n="10", alloc="12", srclen="12"))
check("8+10-1=17 超 12 报 STR5", "STR5" in got, out[:300])
check("STR5 文案算到第 17 个", "第 17 个" in out)
rc, got, out = one(row(instr="SSTR_CPY", in_="VB100", out="VB200", indx="3",
                       n="10", alloc="12", srclen="12"))
check("3+10-1=12 刚好不报", "STR5" not in got, out[:300])
rc, got, out = one(row(instr="SSTR_CPY", in_="VB100", out="VB200", indx="3",
                       n="0", alloc="12", srclen="12"))
check("N=0 报 STR5", "STR5" in got)
rc, got, out = one(row(instr="SSTR_CPY", in_="VB100", out="VB200", indx="0",
                       n="3", alloc="12", srclen="12"))
check("INDX=0 报 STR6 而不是 STR5", "STR6" in got and "STR5" not in got, str(got))
rc, got, out = one(row(instr="SSTR_CPY", in_="VB100", out="VB200", indx="3",
                       n="4", alloc="12"))
check("没给源长度不算（盲区）", "STR5" not in got and rc == 2, f"rc={rc}")

# ---------------------------------------------------------------- 12. STR6
print("\n== 12. STR6 起始位置 ==")
rc, got, out = one(row(instr="STR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="0"))
check("起点 0 报 STR6", "STR6" in got, out[:300])
check("STR6 文案说明 0 是返回值", "没找到" in out)
rc, got, out = one(row(instr="STR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="11"))
check("起点 11 超 10 报 STR6", "STR6" in got)
rc, got, out = one(row(instr="STR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="10"))
check("起点 10 = 长度不报", "STR6" not in got, out[:300])
rc, got, out = one(row(instr="STR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="1"))
check("起点 1 不报", "STR6" not in got, out[:300])
rc, got, out = one(row(instr="CHR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="-1"))
check("CHR_FIND 起点 -1 报 STR6", "STR6" in got)

# ---------------------------------------------------------------- 13. STR7
print("\n== 13. STR7 窗口重叠 ==")
r1 = row(instr="STR_CPY", in_="VB100", out="VB300", alloc="20", srclen="5")
r2 = row(instr="STR_CPY", in_="VB200", out="VB310", alloc="20", srclen="5")
rc, got, out = codes(table(r1, r2))
check("300~319 与 310~329 重叠报 STR7", "STR7" in got, out[:400])
check("STR7 只报一条", out.count("[ STR7]") == 1, str(out.count("[ STR7]")))
r3 = row(instr="STR_CPY", in_="VB100", out="VB320", alloc="20", srclen="5")
rc, got, out = codes(table(r1, r3))
check("300~319 与 320~339 相邻不报", "STR7" not in got, out[:300])
r4 = row(instr="STR_CPY", in_="VB100", out="VB300", alloc="20", srclen="5")
rc, got, out = codes(table(r1, r4))
check("同一起址不算重叠", "STR7" not in got, out[:300])
r5 = row(instr="STR_CPY", in_="VB100", out="VB305", alloc="20", srclen="5")
rc, got, out = codes(table(r1, r2, r5))
check("三行两两重叠报三条（三对）", out.count("[ STR7]") == 3, str(out.count("[ STR7]")))

# ---------------------------------------------------------------- 14. STR8
print("\n== 14. STR8 OUT 是双向 ==")
rc, got, out = one(row(instr="STR_FIND", in1="VB100", in2="VB120",
                       out='"5"', srclen="10", start="1"))
check("STR_FIND 的 OUT 填常量报 STR8", "STR8" in got, out[:300])
check("STR8 文案说 OUT 要写回", "写进 OUT" in out)
rc, got, out = one(row(instr="CHR_FIND", in1="VB100", in2="VB120",
                       out="VW200", srclen="10", start="1"))
check("OUT 给地址不报 STR8", "STR8" not in got, out[:300])

# ---------------------------------------------------------------- 15. STR9
print("\n== 15. STR9 转换宽度 ==")
rc, got, out = one(row(instr="I_S", in_="VD100", out="VB300", alloc="20"))
check("I_S 给 VD 报 STR9", "STR9" in got, out[:300])
check("STR9 文案点出 VW", "VW" in out)
rc, got, out = one(row(instr="I_S", in_="VW100", out="VB300", alloc="20"))
check("I_S 给 VW 不报", "STR9" not in got, out[:300])
rc, got, out = one(row(instr="DI_S", in_="VW100", out="VB300", alloc="20"))
check("DI_S 给 VW 报 STR9", "STR9" in got)
rc, got, out = one(row(instr="R_S", in_="VD100", out="VB300", alloc="20"))
check("R_S 给 VD 不报", "STR9" not in got, out[:300])
rc, got, out = one(row(instr="S_I", in_='"123"', out="VD200"))
check("S_I 的 OUT 给 VD 报 STR9", "STR9" in got)
rc, got, out = one(row(instr="S_I", in_='"123"', out="VW200"))
check("S_I 的 OUT 给 VW 不报", "STR9" not in got, out[:300])

# ---------------------------------------------------------------- 16. STR10
print("\n== 16. STR10 常量 126 ==")
rc, got, out = one(row(instr="STR_CPY", in_='"' + "A" * 127 + '"',
                       out="VB300", alloc="200"))
check("127 字节报 STR10", "STR10" in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='"' + "A" * 126 + '"',
                       out="VB300", alloc="200"))
check("126 字节是上限、不报", "STR10" not in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='"' + "中" * 64 + '"',
                       out="VB300", alloc="200"))
check("64 个汉字 = 128 字节报 STR10", "STR10" in got, out[:300])

# ---------------------------------------------------------------- 17. STR11
print("\n== 17. STR11 引号 ==")
rc, got, out = one(row(instr="STR_CPY", in_='"ABCD', out="VB300", alloc="20"))
check("只有前引号报 STR11", "STR11" in got, out[:300])
rc, got, out = one(row(instr="STR_CPY", in_='ABCD"', out="VB300", alloc="20"))
check("只有后引号报 STR11", "STR11" in got)
rc, got, out = one(row(instr="STR_CPY", in_="ABCD", out="VB300", alloc="20"))
check("纯字母没写引号报 STR11", "STR11" in got, out[:300])
check("同时提示 CSV 里怎么写", '"""ABCD"""' in out)
rc, got, out = one(row(instr="STR_CPY", in_='"ABCD"', out="VB300", alloc="20"))
check("成对不报 STR11", "STR11" not in got, out[:300])

# ---------------------------------------------------------------- 18. STR12/13/14
print("\n== 18. 转换源里的字符 ==")
rc, got, out = one(row(instr="S_I", in_='"123A456"', out="VW200"))
check("中间含字母报 STR12", "STR12" in got, out[:300])
check("STR12 文案说静默截断", "静默截断" in out)
rc, got, out = one(row(instr="S_I", in_='"1 2 3"', out="VW200"))
check("中间含空格不报（空格允许）", "STR12" not in got, out[:300])
rc, got, out = one(row(instr="S_R", in_='"1.234E6"', out="VD200"))
check("指数形式报 STR13", "STR13" in got, out[:300])
check("STR13 文案说不设 SM1.1", "不会设置溢出错误" in out)
check("指数形式不重复报 STR12", "STR12" not in got, str(got))
rc, got, out = one(row(instr="S_R", in_='"1.234e6"', out="VD200"))
check("小写 e 也是指数形式、报 STR13", "STR13" in got, out[:300])
rc, got, out = one(row(instr="S_I", in_='"A123"', out="VW200"))
check("首字符无效报 STR14", "STR14" in got, out[:300])
check("STR14 文案说会设 SM1.1", "SM1.1" in out)
check("首字符无效不重复报 STR12", "STR12" not in got, str(got))
rc, got, out = one(row(instr="S_I", in_='"-123"', out="VW200"))
check("负号开头不报", not ({"STR12", "STR13", "STR14"} & got), str(got))
rc, got, out = one(row(instr="S_I", in_='"98.6"', out="VW200"))
check("正常小数不报", not ({"STR12", "STR13", "STR14"} & got), str(got))

# ---------------------------------------------------------------- 19. demo
print("\n== 19. demo 全覆盖 ==")
p = TMP / "demo.csv"
p.write_text(sc.DEMO, encoding="utf-8")
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = sc.main(["check", str(p)])
txt = out.getvalue()
got = set(re.findall(r"\[\s*(STR\d+)\]", txt))
SEEN.update(got)
check("demo 能读进来", "字符串指令核对" in txt, txt[:200])
check("demo 触发 15 个码", len(got) == 15, f"只有 {sorted(got)}")
check("demo 退 1", rc == 1, f"rc={rc}")
check("demo 十六行", "16 行" in txt, txt[:120])
check("demo 里 STR7 报两条", txt.count("[ STR7]") == 2, str(txt.count("[ STR7]")))

# ---------------------------------------------------------------- 20. 干净表
print("\n== 20. 干净表退 0 ==")
clean = table(
    row(instr="STR_CPY", in_="VB100", out="VB200", alloc="21", srclen="10"),
    row(instr="STR_CAT", in_="VB300", out="VB400", alloc="30", srclen="10", curlen="5"),
    row(instr="STR_LEN", in_="VB100", out="VW500"),
    row(instr="STR_FIND", in1="VB100", in2="VB120", out="VW510", srclen="10", start="1"),
    row(instr="S_I", in_='"123"', out="VW520"),
    row(instr="STR_CPY", in_='"ABC"', out="VB600", alloc="10"),
    row(instr="SSTR_CPY", in_="VB100", out="VB700", indx="3", n="4", alloc="12", srclen="10"),
)
rc, got, txt = codes(clean)
check("干净表没有码", not got, str(got))
check("干净表退 0", rc == 0, f"rc={rc}")
check("干净表不出盲区段", "盲区" not in txt.split("边界")[0], txt[:400])
check("干净表仍有边界段", "边界（永远成立，不算盲区）" in txt)
check("干净表说没查出问题", "没查出问题" in txt)

# ---------------------------------------------------------------- 21. 盲区
print("\n== 21. 盲区退 2 ==")
rc, got, txt = codes(table(
    row(instr="STR_CPY", in_="VB100", out="VB200", alloc="20", srclen="5"),
    row(instr="STR_CPY", in_="VB300", out="VB400"),
))
check("缺分配 → 退 2", rc == 2, f"rc={rc}")
check("盲区文案提分配", "分配" in txt)
check("盲区不是通过", "不是通过" in txt)
rc, got, txt = codes(table(
    row(instr="S_I", in_="VB100", out="VW200"),
))
check("转换源是地址 → 退 2", rc == 2, f"rc={rc}")
check("盲区文案提转换源", "是不是数字看不见" in txt)

# ---------------------------------------------------------------- 22. 输入错
print("\n== 22. 输入错退 3 ==")
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = sc.main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", rc == 3, f"rc={rc}")
check("提示找不到文件", "找不到文件" in err.getvalue())
out, err = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    rc = sc.main(["check", str(TMP)])
check("给目录退 3", rc == 3, f"rc={rc}")
rc, got, txt = codes("")
check("空文件退 3", rc == 3, f"rc={rc}")
rc, got, txt = codes("程序,类型\n主程序,子程序\n")
check("缺指令列退 3", rc == 3, f"rc={rc}")
check("提示缺哪一列", "指令" in txt)
rc, got, txt = codes("程序,指令\n")
check("只有表头退 3", rc == 3, f"rc={rc}")

# ---------------------------------------------------------------- 23. size
print("\n== 23. size ==")
out = sc.render_size("ABC中文", None)
check("size 算字节 7", "字节数      7" in out, out[:300])
check("size 算占用 8", "8 字节" in out)
check("size 说还能加多少", "还能加 247" in out)
check("size 说常量可以", "作为常数字符串可以" in out)
out = sc.render_size("A" * 200, None)
check("200 字节超常量上限", "常量" in out and "超了" in out)
out = sc.render_size(None, 20)
check("给字节反算 19 个字符", "19 个" in out, out[:300])
out = sc.render_size(None, 300)
check("300 字节说超了", "超了" in out)
out = sc.render_size(None, None)
check("都不给给提示", "--text" in out)

# ---------------------------------------------------------------- 24. map
print("\n== 24. map ==")
m = sc.render_map()
check("map 有 254", "254" in m)
check("map 有 126", "126" in m)
check("map 有六条助记符", all(k in m for k in sc.SIX))
check("map 有六条转换", all(k in m for k in sc.CONV))
check("map 说 STR_LEN 返回字节", "字节数，不是字符数" in m)
check("map 说指数不设 SM1.1", "不设 SM1.1" in m)
check("map 说 CHR_FIND 表述相反", "表述相反" in m)
check("map 没有 markdown 粗体", "**" not in m)

# ---------------------------------------------------------------- 25. 纪律
print("\n== 25. 边界纪律 ==")
check("BOUNDARY 里没有裸「盲区」",
      all("盲区" not in b for b in sc.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in sc.BOUNDARY))
check("BOUNDARY 至少 8 条", len(sc.BOUNDARY) >= 8, str(len(sc.BOUNDARY)))
check("BOUNDARY 说清不读工程", any("不读工程" in b for b in sc.BOUNDARY))
check("BOUNDARY 说清 CHR_FIND 不判", any("CHR_FIND" in b for b in sc.BOUNDARY))
check("源码不判 JMP/FOR/SCR", not any(k in SRC for k in ("JMP", "LSCR", "FOR-NEXT")))

# ---------------------------------------------------------------- 26. JSON
print("\n== 26. JSON ==")
rc, out = run(clean, "--json")
data = json.loads(out)
check("JSON 有 rows", len(data["rows"]) == 7)
check("JSON 有 codes 15 条", len(data["codes"]) == 15)
check("JSON 有 boundary", len(data["boundary"]) >= 8)
check("JSON findings 为空", data["findings"] == [])
rc, out = run(table(row(instr="STR_CPY", in_="VB100", out="MW10",
                       alloc="20", srclen="5")), "--json")
data = json.loads(out)
check("JSON findings 带 code", data["findings"][0]["code"] == "STR1")
check("JSON findings 带 severity", data["findings"][0]["severity"] == "ERROR")

# ---------------------------------------------------------------- 27. 编码
print("\n== 27. GBK 读入 ==")
p = TMP / "gbk.csv"
p.write_bytes(table(row(instr="字符串复制", in_="VB100", out="VB200",
                        alloc="10", srclen="20")).encode("gbk"))
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = sc.main(["check", str(p)])
check("GBK 表能读", rc == 1, f"rc={rc}")
check("GBK 表认出中文指令名", "复制字符串" in out.getvalue())

# ---------------------------------------------------------------- 28. 覆盖率
print("\n== 28. 覆盖率 ==")
missing = [c for c in sc.CHECK_CODES if c not in SEEN]
check("每个 STR 代码都被至少一个用例触发过", not missing, f"缺 {missing}")
for c in sc.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 15 条码", DOC.count("| STR") >= 15, str(DOC.count("| STR")))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
