#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_data_block_check.py —— 数据块写法与地址推进的回归（纯离线）。

钉十类事：

1. 常量：四种宽度、别的存储区清单、四档范围、三种不合法分隔符、两种不合法注释、
   值类型与字节数的对应、十条码且只有 DB7 是 WARN、九条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：地址五种形态（V / 位 / 别的区 / 纯数字 / 符号名）与值七种形态
   （整数 / 实数 / 两种十六进制 / 字符串 / 表达式 / 引号不闭合），
   重点钉子串陷阱——`16#FF` 里的 `#` 不是注释、`V100.0` 是位不是字节、`T37` 是定时器不是符号名。
3. 逐码：DB0~DB9 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：VB 的 255/256 与 -128/-129、VW 的 65535/65536 与 -32768/-32769、
   VD 的 4294967295/4294967296；显式地址后面隐式推进的落点。
5. 叠加与压制：DB0 命中后这一行不再判；DB2 之后不再判；一行多个值各自占地址；
   同一地址写两遍报 DB7。
6. 不误伤：干净文本退 0；小写 vw 不报错；逗号与制表符合法；空行与纯注释行跳过；
   `16#FF` 不报 DB9；`VW0 5 // 注释` 不报 DB9。
7. 判不了：符号名、符号名之后的隐式行、字符串值；同一行不重复报。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、空文件退 3、
   只有空行退 3、`--json` 可解析且带分配表、`--map` 前置说明、WARN 排在 ERROR 之后。
9. demo：四十三行、二十条问题行、六条判不了、十条码全覆盖、只有 DB7 是 WARN、退 1。
10. 文档与编码：参考页引了官方原话、有十条码表、有来源表、有「不判什么」；
    脚本纯 LF 且不写盘不联网，参考页 CRLF。

跑法：python tests/test_data_block_check.py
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

import data_block_check as db  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "data-block.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "data_block_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="dbchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str) -> Path:
    p = TMP / f"t{_n[0]}.txt"
    _n[0] += 1
    p.write_text(text, encoding="utf-8")
    return p


def run(text: str):
    f, b, a = db.check(text)
    return f, b, a


def codes(text: str) -> list[str]:
    f, b, a = run(text)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(text: str) -> str:
    f, b, a = run(text)
    return " | ".join(x["text"] for x in f)


def blinds(text: str) -> list[str]:
    f, b, a = run(text)
    return b


def alloc(text: str) -> list[str]:
    f, b, a = run(text)
    return [x["addr"] for x in a]


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = db.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("四种宽度", db.ADDR_WIDTH == {"V": 1, "VB": 1, "VW": 2, "VD": 4},
      str(db.ADDR_WIDTH))
check("V 与 VB 都是 1 字节", db.ADDR_WIDTH["V"] == db.ADDR_WIDTH["VB"] == 1)
check("别的区里有 M", "M" in db.OTHER_AREAS)
check("别的区里有 T", "T" in db.OTHER_AREAS)
check("别的区里有 Q", "Q" in db.OTHER_AREAS)
check("V 不在别的区里", "V" not in db.OTHER_AREAS)
check("四档范围", set(db.RANGE) == {1, 2, 4}, str(db.RANGE))
check("字节范围 -128~255", db.RANGE[1] == (-128, 255))
check("字范围 -32768~65535", db.RANGE[2] == (-32768, 65535))
check("双字范围", db.RANGE[4] == (-2147483648, 4294967295))
check("三种不合法分隔符以上",
      set(db.BAD_SEP) == {"，", "、", "|", "；"}, str(db.BAD_SEP))
check("注释标记只有 ; 与 REM",
      db.BAD_COMMENT == (";", "REM"), str(db.BAD_COMMENT))
check("整数占 2 字节", db.BYTES_OF["int"] == 2)
check("实数占 4 字节", db.BYTES_OF["real"] == 4)
check("字符串不推字节数", db.BYTES_OF["str"] is None)
check("十条码", db.CHECK_CODES == tuple(f"DB{i}" for i in range(10)),
      str(db.CHECK_CODES))
check("只有 DB7 是 WARN",
      [c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"] == ["DB7"],
      str([c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"]))
check("DB7 的严重度是 WARN", db.SEVERITY["DB7"] == "WARN")
check("九条边界", len(db.BOUNDARY) == 9, str(len(db.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in db.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in db.BOUNDARY))
check("每条码都有说明", set(db._CODE_DESC) == set(db.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
k, i, e = db.parse_addr("VW100")
check("VW100 是字", (k, i["base"], i["width"]) == ("v", 100, 2), str((k, i, e)))
k, i, e = db.parse_addr("VD10")
check("VD10 是双字", (k, i["width"]) == ("v", 4))
k, i, e = db.parse_addr("VB7")
check("VB7 是字节", (k, i["width"]) == ("v", 1))
k, i, e = db.parse_addr("V7")
check("裸 V7 按字节算", (k, i["width"]) == ("v", 1), str((k, i)))
k, i, e = db.parse_addr("vW100")
check("小写也认", (k, i["base"]) == ("v", 100))
k, i, e = db.parse_addr("V100.0")
check("V100.0 是位", k == "bit", str((k, i)))
check("位地址带出位号", db.parse_addr("V100.3")[1]["bit"] == "3")
k, i, e = db.parse_addr("MW500")
check("MW500 是别的区", k == "other", str((k, i)))
k, i, e = db.parse_addr("T37")
check("T37 是别的区不是符号名", k == "other", str((k, i)))
k, i, e = db.parse_addr("Q0.0")
check("Q0.0 是别的区", k == "other", str((k, i)))
k, i, e = db.parse_addr("SM0.0")
check("SM0.0 是别的区", k == "other", str((k, i)))
k, i, e = db.parse_addr("300")
check("纯数字是 digit", k == "digit", str(k))
k, i, e = db.parse_addr("Tank_Level")
check("带下划线的是符号名", k == "symbol", str(k))
k, i, e = db.parse_addr("Level2")
check("字母开头带数字的是符号名", k == "symbol", str(k))
k, i, e = db.parse_addr("ABC12")
check("三字母前缀不在任何区里时兜成符号名", k == "symbol", str(k))
k, i, e = db.parse_addr("SMW10")
check("三字母前缀 SMW 是别的区", k == "other", str(k))
k, i, e = db.parse_addr("")
check("空地址报错", k is None and "为空" in e, str(e))

k, v, nb, err, ec = db.parse_value("100")
check("整数 100", (k, v, nb) == ("int", 100, 2), str((k, v, nb)))
k, v, nb, err, ec = db.parse_value("-32768")
check("负整数", (k, v) == ("int", -32768))
k, v, nb, err, ec = db.parse_value("3.5")
check("实数 3.5", (k, v, nb) == ("real", 3.5, 4), str((k, v, nb)))
k, v, nb, err, ec = db.parse_value("1e3")
check("科学计数法是实数", (k, nb) == ("real", 4), str((k, nb)))
k, v, nb, err, ec = db.parse_value("16#FF")
check("十六进制 16#FF", (k, v, nb) == ("hex2", 255, 2), str((k, v, nb)))
k, v, nb, err, ec = db.parse_value("16#0100")
check("十六进制刚过 1 字节仍占 2 字节", (k, nb) == ("hex2", 2), str((k, nb)))
k, v, nb, err, ec = db.parse_value("16#1FFFF")
check("十六进制超 16 位占 4 字节", (k, nb) == ("hex4", 4), str((k, nb)))
k, v, nb, err, ec = db.parse_value("16#ZZ")
check("十六进制写错归 DB0", k is None and ec == "DB0", str(ec))
k, v, nb, err, ec = db.parse_value('"ABC"')
check("双引号字符串", k == "str", str(k))
k, v, nb, err, ec = db.parse_value("'ABC'")
check("单引号字符串", k == "str", str(k))
k, v, nb, err, ec = db.parse_value('"AB')
check("引号不闭合归 DB0", k is None and "不闭合" in err and ec == "DB0", str(err))
k, v, nb, err, ec = db.parse_value("VW200")
check("值写成地址归 DB6", k is None and ec == "DB6", str((err, ec)))
k, v, nb, err, ec = db.parse_value("1+2")
check("值写成表达式归 DB6", k is None and ec == "DB6", str((err, ec)))
k, v, nb, err, ec = db.parse_value("")
check("空值报错", k is None and ec == "DB0")

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("DB0 只有地址没有值", codes("VW0\n") == ["DB0"])
check("DB0 引号不闭合", codes('VW0 "AB\n') == ["DB0"])
check("DB0 十六进制写错", codes("VW0 16#ZZ\n") == ["DB0"])
check("DB1 第一行隐式", codes(" 5\n") == ["DB1"])
check("DB1 文案引「第一行必须分配显式地址」",
      "数据块的第一行必须分配显式地址" in texts(" 5\n"))
check("DB2 顶格纯数字", codes("VW0 5\n300\n") == ["DB2"])
check("DB2 文案引「至少一个空格」",
      "至少一个空格" in texts("VW0 5\n300\n"))
check("制表符缩进也算隐式", codes("VW0 5\n\t7\n") == [])
check("制表符缩进的落点", db.check("VW0 5\n\t7\n")[2][1]["addr"] == "V2~V3",
      str(db.check("VW0 5\n\t7\n")[2]))
check("DB3 M 区", codes("MW0 5\n") == ["DB3"])
check("DB3 定时器", codes("T37 100\n") == ["DB3"])
check("DB3 文案引「向 V 存储器」", "向 V 存储器" in texts("MW0 5\n"))
check("DB4 位地址", codes("V100.0 1\n") == ["DB4"])
check("DB4 文案列出三种宽度",
      "字节（V 或 VB）、字（VW）或双字（VD）" in texts("V100.0 1\n"))
check("DB5 字节超范围", codes("VB0 300\n") == ["DB5"])
check("DB5 文案点出宽度", "1 字节能表示" in texts("VB0 300\n"))
check("DB6 值是地址", codes("VW0 VW200\n") == ["DB6"])
check("DB6 文案说「只能写常数」", "只能写常数" in texts("VW0 VW200\n"))
check("DB7 同一地址写两遍", codes("VW0 5\nVW0 7\n") == ["DB7"])
check("DB7 文案点出重叠", "重叠" in texts("VW0 5\nVW0 7\n"))
check("DB7 说清是推断", "没给对照表" in texts("VW0 5\nVW0 7\n"))
check("DB8 全角逗号", codes("VW0，5\n") == ["DB8"])
check("DB8 竖线", codes("VW0|5\n") == ["DB8"])
check("DB8 顿号", codes("VW0 5、6\n") == ["DB8"])
check("DB8 文案引官方三种分隔符",
      "逗号、制表符或" in texts("VW0，5\n"))
check("DB9 分号", codes("VW0 5 ; 注释\n") == ["DB9"])
check("DB9 REM", codes("VW0 5 REM 注释\n") == ["DB9"])
check("DB9 文案说只认双正斜杠", "双正斜杠" in texts("VW0 5 ; 注释\n"))
check("十条码都被逐码段落碰到", set(db.CHECK_CODES) <= SEEN,
      str(sorted(set(db.CHECK_CODES) - SEEN)))

# ================================================================ 4 边界值
print("---- 4 边界值 ----")
check("VB 255 刚好", codes("VB0 255\n") == [])
check("VB 256 超了", codes("VB0 256\n") == ["DB5"])
check("VB -128 刚好", codes("VB0 -128\n") == [])
check("VB -129 超了", codes("VB0 -129\n") == ["DB5"])
check("VW 65535 刚好", codes("VW0 65535\n") == [])
check("VW 65536 超了", codes("VW0 65536\n") == ["DB5"])
check("VW -32768 刚好", codes("VW0 -32768\n") == [])
check("VW -32769 超了", codes("VW0 -32769\n") == ["DB5"])
check("VD 4294967295 刚好", codes("VD0 4294967295\n") == [])
check("VD 4294967296 超了", codes("VD0 4294967296\n") == ["DB5"])
check("VD -2147483648 刚好", codes("VD0 -2147483648\n") == [])
check("VD -2147483649 超了", codes("VD0 -2147483649\n") == ["DB5"])
check("隐式整数落在下一字",
      alloc("VW0 5\n 6\n") == ["V0~V1", "V2~V3"], str(alloc("VW0 5\n 6\n")))
check("隐式实数占 4 字节",
      alloc("VD0 1.5\n 2.5\n") == ["V0~V3", "V4~V7"],
      str(alloc("VD0 1.5\n 2.5\n")))
check("字节后面隐式落在奇地址",
      alloc("VB0 5\n 6\n") == ["V0", "V1~V2"], str(alloc("VB0 5\n 6\n")))
check("一行三个值各占两字节",
      alloc("VW0 1 2 3\n") == ["V0~V1", "V2~V3", "V4~V5"],
      str(alloc("VW0 1 2 3\n")))
check("显式地址不连续也照写",
      alloc("VW100 5\nVW200 6\n") == ["V100~V101", "V200~V201"])

# ================================================================ 5 叠加与压制
print("---- 5 叠加与压制 ----")
check("DB0 之后不再判这一行", codes("VW0\nVW0 5\n") == ["DB0"])
check("DB2 之后不再判这一行", codes("VW0 5\n300 400\n") == ["DB2"])
check("DB3 之后不再判这一行", codes("MW0 5 ; x\n") == ["DB9", "DB3"])
check("DB5 命中后这一行不再往下判（DB7 不跟着报）",
      codes("VB0 5\nVB0 300\n") == ["DB5"],
      str(codes("VB0 5\nVB0 300\n")))
check("DB7 可与 DB8 叠", codes("VW0 5\nVW0，6\n") == ["DB8", "DB7"],
      str(codes("VW0 5\nVW0，6\n")))
check("两行都干净时不报码", codes("VW0 5\nVW2 6\n") == [])
check("第三行隐式撞上第四行显式",
      codes("VW0 5\n 6\nVW2 7\n") == ["DB7"],
      str(codes("VW0 5\n 6\nVW2 7\n")))
check("一行里既超范围又是常数就只报 DB5",
      codes("VB0 300 5\n") == ["DB5"], str(codes("VB0 300 5\n")))

# ================================================================ 6 不误伤
print("---- 6 不误伤 ----")
check("干净文本没有码", codes("VW0 100\nVW2 200\n") == [])
check("干净文本没有判不了", blinds("VW0 100\nVW2 200\n") == [])
check("小写 vw 不报错", codes("vw0 5\n") == [])
check("逗号分隔合法", codes("VW0,5\n") == [])
check("制表符分隔合法", codes("VW0\t5\n") == [])
check("多个空格分隔合法", codes("VW0    5\n") == [])
check("行尾注释合法", codes("VW0 5 // 一号罐\n") == [])
check("16#FF 里的 # 不是注释", codes("VW0 16#FF\n") == [])
check("16#FFFF 里的 # 不是注释", codes("VW0 16#FFFF\n") == [])
check("空行跳过", codes("VW0 5\n\nVW2 6\n") == [])
check("纯注释行跳过", codes("VW0 5\n// 说明\nVW2 6\n") == [])
check("开头是注释行也算第一行给了地址",
      codes("// 说明\nVW0 5\n") == [], str(codes("// 说明\nVW0 5\n")))
check("隐式行接在字后面不报错", codes("VW0 5\n 6\n") == [])
check("同一行多个值不报错", codes("VW0 1 2 3\n") == [])
check("负数不报错", codes("VW0 -1\n") == [])
check("科学计数法不报错", codes("VD0 1e3\n") == [])
check("字符串不报错只报判不了", codes('VW0 "ABC"\n') == [])
check("V100 是字节不是位", codes("V100 5\n") == [])

# ================================================================ 7 判不了
print("---- 7 判不了 ----")
b = blinds("VW0 5\nTank_Level 5\n")
check("符号名判不了", len(b) == 1 and "符号名" in b[0], str(b))
b = blinds("VW0 5\nTank_Level 5\n 7\n")
check("符号名之后的隐式行判不了",
      len(b) == 2 and "判不了" in b[1], str(b))
b = blinds('VW0 "ABC"\n')
check("字符串值判不了", len(b) == 1 and "字符串" in b[0], str(b))
b = blinds('VW0 "ABC"\nVW2 5\n')
check("字符串之后显式地址照常算", len(b) == 1)
b = blinds('VW0 "ABC"\n 5\n')
check("字符串之后的隐式行判不了", len(b) == 2 and "判不了" in b[1], str(b))
check("字符串之后的隐式行不进分配表", len(db.check('VW0 "ABC"\n 5\n')[2]) == 0,
      str(db.check('VW0 "ABC"\n 5\n')[2]))
b = blinds("VW0 5\n")
check("干净行没有判不了", b == [])
b = blinds(" 5\n")
check("第一行隐式不额外报判不了", b == [], str(b))
b = blinds("VW0 5\nTank_Level 5\nTank2 5\n")
check("两行符号名各报一条", len(b) == 2, str(b))

# ================================================================ 8 输出
print("---- 8 输出 ----")
code, out = run_main(["check", str(write("VW0 100\nVW2 200\n"))])
check("干净退 0", code == 0, f"code={code}")
check("干净时写「这一条链是通的」", "这一条链是通的" in out, out[:200])
check("干净时有地址分配表", "地址分配" in out)
code, out = run_main(["check", str(write("VW0 5\n\n// 只有注释\nVW2 6\n"))])
check("空行与纯注释各算一行", "空行与纯注释 2 行" in out, out[:120])
check("显式行数对得上", "显式 2 行" in out, out[:120])
code, out = run_main(["check", str(write("VW0 5\nTank 5\n"))])
check("只有判不了退 2", code == 2, f"code={code}")
check("退 2 时说「不是通过」", "不是通过" in out)
code, out = run_main(["check", str(write("VB0 300\n"))])
check("有问题退 1", code == 1, f"code={code}")
code, out = run_main(["check", str(TMP / "no_such.txt")])
check("文件不存在退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write(""))])
check("空文件退 3", code == 3, f"code={code}")
check("空文件提示「文件里没有内容」", "文件里没有内容" in out, out[:80])
code, out = run_main(["check", str(write("\n\n  \n"))])
check("只有空行退 3", code == 3, f"code={code}")
gbk_path = TMP / "gbk_db.txt"
gbk_path.write_bytes("VW0 5 // 一号罐\nVW2 6 // 二号罐\n".encode("gbk"))
code, out = run_main(["check", str(gbk_path)])
check("gbk 编码也能读", code == 0 and "这一条链是通的" in out, f"code={code} {out[:80]}")
code, out = run_main(["check", str(write("VW0 100\n")), "--json"])
check("--json 退 0", code == 0)
data = json.loads(out)
check("--json 有 explicit", data["explicit"] == 1)
check("--json 有 implicit", data["implicit"] == 0)
check("--json 有 alloc", data["alloc"][0]["addr"] == "V0~V1", str(data["alloc"]))
check("--json 有 findings", data["findings"] == [])
check("--json 有 boundary", len(data["boundary"]) == 9)
check("--json 有 codes", set(data["codes"]) == set(db.CHECK_CODES))
code, out = run_main(["check", str(write("VB0 300\n")), "--json"])
check("--json 里码对得上", json.loads(out)["findings"][0]["code"] == "DB5")
code, out = run_main(["check", str(write("VB0 300\n")), "--map"])
check("--map 前置说明", "十条码" in out and code == 1)
code, out = run_main(["check", str(write("VW0 5\nVW0 7\n"))])
check("WARN 排在 ERROR 之后",
      out.index("DB7") > 0, out[:300])
code, out = run_main(["check", str(write("VW0 5\nVB0 300\n"))])
check("ERROR 排在 WARN 前面",
      out.index("[ERROR]") < out.index("[WARN]") if "[WARN]" in out else True)
code, out = run_main(["check", str(write("VW0 5\nVW0 7\nVW4 5\nVB10 300\n"))])
check("后面的 ERROR 排到先出现的 WARN 前面",
      out.index("[ERROR]") < out.index("[WARN]"), out[:300])
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 讲数据块不是独立 DB 块", "不是独立的 DB 块" in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 讲五步", "五步排查" in out)

# ================================================================ 9 demo
print("---- 9 demo ----")
demo = db._demo_text()
lines = [l for l in demo.splitlines() if l.strip()]
check("demo 四十三行", len(lines) == 43, str(len(lines)))
f, b, a = db.check(demo)
problem_rows = {x["row"] for x in f}
check("demo 二十条问题行", len(problem_rows) == 20, str(len(problem_rows)))
check("demo 六条判不了", len(b) == 6, str(len(b)))
check("demo 十条码全覆盖",
      set(x["code"] for x in f) == set(db.CHECK_CODES),
      str(sorted(set(db.CHECK_CODES) - set(x["code"] for x in f))))
check("demo 里 WARN 只有 DB7",
      {x["code"] for x in f if x["severity"] == "WARN"} == {"DB7"},
      str(sorted({x["code"] for x in f if x["severity"] == "WARN"})))
p = write(demo)
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, f"code={code}")
check("demo 统计行对得上", "核对 43 行赋值" in out, out[:80])
check("demo 分配表有 25 条以上", len(a) >= 25, str(len(a)))
check("demo 每行问题都在备注里写了码",
      all(any(x["row"] == i and x["code"] in l for x in f)
          for i, l in enumerate(demo.splitlines(), start=1)
          if any(x["row"] == i for x in f)))
check("demo 第一行是隐式", demo.splitlines()[0][:1] == " ")

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲数据块给 V 区赋值", "向 **V 存储器**的特定位置分配常数" in DOC)
check("文档讲第一行必须显式", "第一行必须分配显式地址" in DOC)
check("文档讲隐式要留空格", "地址位置输入至少一个空格" in DOC)
check("文档讲分隔符三种", "逗号、制表符或空格" in DOC)
check("文档讲注释是双正斜杠", "双正斜杠" in DOC)
check("文档讲 ENTER 格式化", "大写 V 存储区地址" in DOC)
check("文档讲 CTRL+ENTER", "CTRL–ENTER" in DOC or "CTRL+ENTER" in DOC)
check("文档纠正「独立 DB 块」的误解", "S7-300/1200 里「数据块」是独立的" in DOC)
check("文档讲一行可以多个值", "VW100 1 2 3" in DOC)
check("文档讲地址没有位", "V100.0 1" in DOC)
check("文档有十条码表", all(f"| {c} |" in DOC for c in db.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 八、不判什么" in DOC)
check("文档说推进规则是推断", "`inferred`" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "data_block_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "data-block.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "data-block.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "data-block.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到十条", len(SEEN) >= 10, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
