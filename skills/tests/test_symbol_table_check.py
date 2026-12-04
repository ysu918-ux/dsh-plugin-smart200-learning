#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_symbol_table_check.py —— 符号表写法与重名的回归（纯离线）。

钉十类事：

1. 常量：23 与 79 两个上限、三种表类型、四种寻址方式与「符号和地址」这个别名、
   七条码且只有 SY5 是 WARN、九条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：地址五种形态（V 区 / 位 / 别的区 / 小写 / 认不出）、表类型六种写法、
   寻址方式七种写法（含正文名与菜单名两种叫法）、是否改名的五种写法、
   结论的否定先判（「不正常」里含着「正常」）、现象三组关键词。
3. 逐码：SY0~SY6 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：23 与 24 个字符、79 与 80 个字符；汉字按一个字符算，不按字节。
5. 叠加与压制：SY0 命中后这一行不参与重名统计；SY1 与 SY4 可叠、SY1 与 SY2 可叠、
   SY5 与 SY6 可叠；重名报在第二行上、指回第一行。
6. 不误伤：干净表退 0；局部表跨表重名不报（官方允许）；空注释、没填寻址方式、
   没填结论、现象写「正常」都不报；地址小写不报。
7. 判不了：仅绝对下改名又说旧名、没改名却有波浪线、改名填不确定、
   同一张局部表内重名、全局与局部同名。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、空文件退 3、
   只有表头退 3、缺列退 3 且报列名、`--json` 可解析、`--map` 前置说明、
   WARN 排在 ERROR 之后、重名表出现在输出里、gbk 编码能读、带逗号的字段要能解析。
9. demo：二十六行、十二条问题、三条判不了、七条码全覆盖、只有 SY5 是 WARN、
   退 1、统计行对得上、重名表列出四个名字。
10. 文档与编码：参考页引了官方原话（23 / 79 / 单个符号表中和几个符号表内）、
    有三种寻址方式、有七条码表、有来源表、有「不判什么」；
    脚本纯 LF 且不写盘不联网，参考页 CRLF。

跑法：python tests/test_symbol_table_check.py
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

import symbol_table_check as db  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "symbol-table.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "symbol_table_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="stchk_"))
_n = [0]

HEAD = "符号表,表类型,符号名,地址,注释,寻址方式,这次改过名,现象,结论"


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


def R(table="全局1", ttype="全局", name="启动", addr="V0.0", comment="",
      mode="符号：绝对", renamed="否", symptom="", verdict=""):
    return (table, ttype, name, addr, comment, mode, renamed, symptom, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = db.load_rows(p)
    assert not err, err
    return db.check(rs)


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
    with contextlib.redirect_stdout(buf):
        try:
            code = db.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("符号名上限 23", db.NAME_MAX == 23)
check("注释上限 79", db.COMMENT_MAX == 79)
check("三种表类型", db.TTS == ("全局", "局部", "不确定"), str(db.TTS))
check("四种寻址方式", db.AMS == ("仅绝对", "仅符号", "符号：绝对", "不确定"),
      str(db.AMS))
check("符号方式只有两种",
      db.AM_SYMBOLIC == ("仅符号", "符号：绝对"), str(db.AM_SYMBOLIC))
check("正文名「符号和地址」映射到菜单名",
      db.parse_addrmode("符号和地址")[0] == "符号：绝对")
check("七条码", db.CHECK_CODES == tuple(f"SY{i}" for i in range(7)),
      str(db.CHECK_CODES))
check("只有 SY5 是 WARN",
      [c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"] == ["SY5"],
      str([c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"]))
check("SY5 的严重度是 WARN", db.SEVERITY["SY5"] == "WARN")
check("九条边界", len(db.BOUNDARY) == 9, str(len(db.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in db.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in db.BOUNDARY))
check("每条码都有说明", set(db._CODE_DESC) == set(db.CHECK_CODES))
check("存储区清单里有 V", "V" in db.AREAS)
check("存储区清单里有 I 与 Q", {"I", "Q"} <= db.AREAS)
check("存储区清单里有 SM", "SM" in db.AREAS)
check("存储区清单里有 T 与 C", {"T", "C"} <= db.AREAS)

# ================================================================ 2 解析
print("---- 2 解析 ----")
k, i, e = db.parse_addr("V0.0")
check("V0.0 是地址", k == "area" and i["prefix"] == "V", str((k, i, e)))
check("V0.0 带位号", db.parse_addr("V0.3")[1]["bit"] == "3")
check("VW100 是地址", db.parse_addr("VW100")[1]["prefix"] == "VW")
check("I0.0 是地址", db.parse_addr("I0.0")[1]["prefix"] == "I")
check("小写 vw100 也认", db.parse_addr("vw100")[0] == "area")
check("SM0.0 是地址", db.parse_addr("SM0.0")[1]["prefix"] == "SM")
check("SMW100 这种三字母区也认", db.parse_addr("SMW100")[0] == "area")
check("SMD10 也认", db.parse_addr("SMD10")[0] == "area")
k, i, e = db.parse_addr("温度输入")
check("写成文字认不出", k is None and "认不出" in e, str(e))
k, i, e = db.parse_addr("X0.0")
check("存储区认不出", k is None and "存储区" in e, str(e))
k, i, e = db.parse_addr("")
check("空地址报错", k is None and "为空" in e, str(e))

check("全局认成全局", db.parse_ttype("全局")[0] == "全局")
check("局部认成局部", db.parse_ttype("局部")[0] == "局部")
check("「局部变量表」也认成局部", db.parse_ttype("局部变量表")[0] == "局部")
check("「全局符号表」也认成全局", db.parse_ttype("全局符号表")[0] == "全局")
check("不确定认成不确定", db.parse_ttype("不确定")[0] == "不确定")
check("空表类型报错", db.parse_ttype("")[0] is None)
check("乱填表类型报错", db.parse_ttype("随便")[0] is None)

check("仅绝对", db.parse_addrmode("仅绝对")[0] == "仅绝对")
check("仅符号", db.parse_addrmode("仅符号")[0] == "仅符号")
check("符号：绝对", db.parse_addrmode("符号：绝对")[0] == "符号：绝对")
check("符号:绝对（半角冒号）", db.parse_addrmode("符号:绝对")[0] == "符号：绝对")
check("「符号和绝对」判成两者都显示", db.parse_addrmode("符号和绝对")[0] == "符号：绝对")
check("只提符号不提绝对时判成仅符号", db.parse_addrmode("符号显示")[0] == "仅符号")
check("只提绝对不提符号时判成仅绝对", db.parse_addrmode("绝对显示")[0] == "仅绝对")
check("空寻址方式按不确定", db.parse_addrmode("")[0] == "不确定")
check("乱填寻址方式报错", db.parse_addrmode("看情况")[0] is None)

check("是认成是", db.parse_yesno("是")[0] == "是")
check("「改过」认成是", db.parse_yesno("改过")[0] == "是")
check("否认成否", db.parse_yesno("否")[0] == "否")
check("空「改过名」按否", db.parse_yesno("")[0] == "否")
check("不确定认成不确定", db.parse_yesno("不确定")[0] == "不确定")
check("乱填「改过名」报错", db.parse_yesno("也许")[0] is None)

check("正常", db.parse_verdict("正常")[0] == "正常")
check("有问题", db.parse_verdict("有问题")[0] == "有问题")
check("「不正常」判成有问题（否定先判）", db.parse_verdict("不正常")[0] == "有问题")
check("空结论不报错", db.parse_verdict("")[0] is None and db.parse_verdict("")[1] is None)
check("乱填结论报错", db.parse_verdict("还行")[0] is None)

check("现象含旧名", db.parse_symptom("程序里还是旧名")["old_name"])
check("现象含波浪", db.parse_symptom("绿色波浪下划线")["wave"])
check("现象写正常不算问题", db.parse_symptom("正常")["ok"])
check("现象空着不算问题", not db.parse_symptom("")["ok"])

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("SY0 符号名空", codes([R(name="")]) == ["SY0"])
check("SY0 全局行地址空", codes([R(addr="")]) == ["SY0"])
check("SY0 地址认不出", codes([R(addr="温度输入")]) == ["SY0"])
check("SY0 表名空", codes([R(table="")]) == ["SY0"])
check("SY0 表类型空", codes([R(ttype="")]) == ["SY0"])
check("SY0 表类型乱填", codes([R(ttype="随便")]) == ["SY0"])
check("SY0 寻址方式乱填", codes([R(mode="看情况")]) == ["SY0"])
check("SY0 结论乱填", codes([R(verdict="还行")]) == ["SY0"])
check("SY1 名字 24 个字符", codes([R(name="一" * 24)]) == ["SY1"])
check("SY1 文案引「23 个字符」", "23 个字符" in texts([R(name="一" * 24)]))
check("SY2 注释 80 个字符", codes([R(comment="注" * 80)]) == ["SY2"])
check("SY2 文案引「79 个字符」", "79 个字符" in texts([R(comment="注" * 80)]))
check("SY3 同一张全局表里重名",
      codes([R(name="液位高", addr="VW0"), R(name="液位高", addr="VW2")]) == ["SY3"])
check("SY3 文案引「单个符号表中」",
      "单个符号表中" in texts([R(name="液位高", addr="VW0"),
                              R(name="液位高", addr="VW2")]))
check("SY4 两张全局表各一次",
      codes([R(table="全局1", name="启动"), R(table="全局2", name="启动")]) == ["SY4"])
check("SY4 文案引「几个符号表内均不得如此」",
      "几个符号表内均不得如此" in texts([R(table="全局1", name="启动"),
                                        R(table="全局2", name="启动")]))
check("SY5 仅符号下改名",
      codes([R(mode="仅符号", renamed="是")]) == ["SY5"])
check("SY5 符号：绝对下改名",
      codes([R(mode="符号：绝对", renamed="是")]) == ["SY5"])
check("SY5 文案给出「先切仅绝对」",
      "仅绝对" in texts([R(mode="仅符号", renamed="是")]))
check("SY5 文案提绿色波浪下划线",
      "绿色波浪下划线" in texts([R(mode="仅符号", renamed="是")]))
check("SY6 结论正常但现象写着问题",
      codes([R(symptom="程序里还是旧名", verdict="正常")]) == ["SY6"])
check("SY6 文案说「矛盾」",
      "矛盾" in texts([R(symptom="程序里还是旧名", verdict="正常")]))

# ================================================================ 4 边界值
print("---- 4 边界值 ----")
check("名字 23 个字符刚好", codes([R(name="一" * 23)]) == [])
check("名字 24 个字符超了", codes([R(name="一" * 24)]) == ["SY1"])
check("注释 79 个字符刚好", codes([R(comment="注" * 79)]) == [])
check("注释 80 个字符超了", codes([R(comment="注" * 80)]) == ["SY2"])
check("汉字按一个字符算（23 个汉字不报）", codes([R(name="一" * 23)]) == [])
check("中英混排也按字符数算",
      codes([R(name="Pump1" + "一" * 19)]) == ["SY1"],
      str(codes([R(name="Pump1" + "一" * 19)])))
check("全角字符也算一个",
      codes([R(name="Ａ" * 23)]) == [], str(codes([R(name="Ａ" * 23)])))
check("名字 23 个字符但注释超长只报 SY2",
      codes([R(name="一" * 23, comment="注" * 80)]) == ["SY2"])

# ================================================================ 5 叠加与压制
print("---- 5 叠加与压制 ----")
check("SY0 命中后不参与重名统计",
      codes([R(name="温度", addr="温度输入"), R(name="温度", addr="VW2")]) == ["SY0"],
      str(codes([R(name="温度", addr="温度输入"), R(name="温度", addr="VW2")])))
check("SY1 与 SY4 可叠（两行都超长，各报一条 SY1）",
      codes([R(table="全局1", name="一" * 24), R(table="全局2", name="一" * 24)])
      == ["SY1", "SY1", "SY4"],
      str(codes([R(table="全局1", name="一" * 24), R(table="全局2", name="一" * 24)])))
check("SY1 与 SY2 可叠",
      codes([R(name="一" * 24, comment="注" * 80)]) == ["SY1", "SY2"],
      str(codes([R(name="一" * 24, comment="注" * 80)])))
check("SY5 与 SY6 可叠",
      codes([R(mode="仅符号", renamed="是", symptom="程序里还是旧名", verdict="正常")])
      == ["SY5", "SY6"],
      str(codes([R(mode="仅符号", renamed="是", symptom="程序里还是旧名",
                  verdict="正常")])))
check("重名报在第二行上", [x["row"] for x in run(
    [R(name="液位高", addr="VW0"), R(name="液位高", addr="VW2")])[0]] == [2])
check("第三行同名仍指回第一行",
      "第 1 行" in run([R(name="液位高", addr="VW0"), R(name="液位高", addr="VW2"),
                       R(name="液位高", addr="VW4")])[0][1]["text"])
check("局部行不要求地址", codes([R(table="主程序局部", ttype="局部", name="点动",
                                    addr="")]) == [])
check("局部表跨表重名不报",
      codes([R(table="主程序局部", ttype="局部", name="点动", addr=""),
             R(table="子程序1局部", ttype="局部", name="点动", addr="")]) == [])
check("重名表把两个局部表都列出来",
      "点动" in db.render(*run([R(table="主程序局部", ttype="局部", name="点动", addr=""),
                               R(table="子程序1局部", ttype="局部", name="点动", addr="")]),
                          [R(table="主程序局部", ttype="局部", name="点动", addr=""),
                           R(table="子程序1局部", ttype="局部", name="点动", addr="")]))
check("同一张局部表内重名判不了",
      codes([R(table="主程序局部", ttype="局部", name="点动", addr=""),
             R(table="主程序局部", ttype="局部", name="点动", addr="")]) == [])
check("全局与局部同名判不了",
      codes([R(table="全局1", ttype="全局", name="启动"),
             R(table="主程序局部", ttype="局部", name="启动", addr="")]) == [])

# ================================================================ 6 不误伤
print("---- 6 不误伤 ----")
check("干净表不报码", codes([R(name="启动"), R(name="停止", addr="V0.1")]) == [])
check("地址小写不报", codes([R(addr="vw100")]) == [])
check("空注释不报", codes([R(comment="")]) == [])
check("没填寻址方式不报", codes([R(mode="")]) == [])
check("没填结论不报", codes([R(verdict="")]) == [])
check("现象写「正常」不报 SY6", codes([R(symptom="正常", verdict="正常")]) == [])
check("别名「符号和地址」不报", codes([R(mode="符号和地址")]) == [])
check("仅绝对下改名但不提旧名不报", codes([R(mode="仅绝对", renamed="是")]) == [])
check("SM0.0 这种系统地址不报", codes([R(addr="SM0.0")]) == [])
check("地址不写位也不报", codes([R(addr="V100")]) == [])
check("不同名字同一地址不算重名",
      codes([R(name="启动", addr="V0.0"), R(name="停止", addr="V0.0")]) == [])

# ================================================================ 7 判不了
print("---- 7 判不了 ----")
b = blinds([R(mode="仅绝对", renamed="是", symptom="程序里还是旧名", verdict="有问题")])
check("仅绝对下改名又说旧名判不了", len(b) == 1 and "仅绝对" in b[0], str(b))
b = blinds([R(mode="符号：绝对", renamed="否", symptom="绿色波浪下划线", verdict="有问题")])
check("没改名却有波浪线判不了", len(b) == 1 and "没改过名" in b[0], str(b))
b = blinds([R(mode="仅符号", renamed="不确定", symptom="程序里还是旧名", verdict="有问题")])
check("改名填不确定判不了", len(b) == 1 and "不确定" in b[0], str(b))
b = blinds([R(table="主程序局部", ttype="局部", name="点动", addr=""),
            R(table="主程序局部", ttype="局部", name="点动", addr="")])
check("同一张局部表内重名判不了", len(b) == 1 and "同一张局部变量表" in b[0], str(b))
b = blinds([R(table="全局1", ttype="全局", name="启动"),
            R(table="主程序局部", ttype="局部", name="启动", addr="")])
check("全局与局部同名判不了", len(b) == 1 and "两者之间" in b[0], str(b))
check("判不了的文案说「判不了」", all("判不了" in x for x in blinds(
    [R(mode="仅绝对", renamed="是", symptom="程序里还是旧名", verdict="有问题")])))

# ================================================================ 8 输出
print("---- 8 输出 ----")
code, out = run_main(["check", str(write(csv_of([R(name="启动"), R(name="停止", addr="V0.1")])))])
check("干净退 0", code == 0, f"code={code}")
check("干净时说「这几条是通的」", "这几条是通的" in out, out[:200])
code, out = run_main(["check", str(write(csv_of([R(name="一" * 24)])))])
check("有问题退 1", code == 1, f"code={code}")
code, out = run_main(["check", str(write(csv_of(
    [R(mode="仅绝对", renamed="是", symptom="程序里还是旧名", verdict="有问题")])))])
check("只有判不了退 2", code == 2, f"code={code}")
check("退 2 时说「不是通过」", "不是通过" in out)
code, out = run_main(["check", str(TMP / "no_such.csv")])
check("文件不存在退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write(""))])
check("空文件退 3", code == 3, f"code={code}")
check("空文件提示「文件里没有内容」", "文件里没有内容" in out, out[:80])
code, out = run_main(["check", str(write(HEAD + "\n"))])
check("只有表头退 3", code == 3, f"code={code}")
check("只有表头提示「只有表头」", "只有表头" in out, out[:80])
code, out = run_main(["check", str(write("符号表,表类型,符号名\n全局1,全局,启动\n"))])
check("缺列退 3", code == 3, f"code={code}")
check("缺列报出缺哪一列", "地址" in out, out[:120])
code, out = run_main(["check", str(write(csv_of([R(name="启动")]))), "--json"])
check("--json 退 0", code == 0, f"code={code}")
data = json.loads(out)
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", data["findings"] == [])
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 9)
check("--json 有 codes", set(data["codes"]) == set(db.CHECK_CODES))
check("--json 里码对得上",
      json.loads(run_main(["check", str(write(csv_of([R(name="一" * 24)]))), "--json"])[1])
      ["findings"][0]["code"] == "SY1")
code, out = run_main(["check", str(write(csv_of([R(name="一" * 24)]))), "--map"])
check("--map 前置说明", "七条码" in out and code == 1)
code, out = run_main(["check", str(write(csv_of(
    [R(mode="仅符号", renamed="是", symptom="程序里还是旧名", verdict="正常")])))])
check("WARN 排在 ERROR 之后",
      out.index("[ERROR]") < out.index("[WARN]"), out[:300])
check("重名表出现在输出里", "重名的名字" in run_main(
    ["check", str(write(csv_of([R(table="全局1", name="启动"),
                                R(table="全局2", name="启动")])))])[1])
check("名字都唯一时不进重名表", "重名的名字" not in run_main(
    ["check", str(write(csv_of([R(name="启动"), R(name="停止", addr="V0.1")])))])[1])
gbk = write(csv_of([R(name="启动", comment="一号泵")]), enc="gbk")
code, out = run_main(["check", str(gbk)])
check("gbk 编码也能读", code == 0 and "这几条是通的" in out, f"code={code}")
quoted = "符号表,表类型,符号名,地址,注释,寻址方式,这次改过名,现象,结论\n" \
         '全局1,全局,"一号泵,启动",V0.0,,符号：绝对,否,,正常\n'
code, out = run_main(["check", str(write(quoted))])
check("带逗号的字段要按 CSV 引号解析", code == 0, f"code={code} {out[:80]}")
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 讲 23 与 79", "23 个字符" in out and "79 个字符" in out)
check("map 讲四种重名", "四种情况" in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 讲五步", "五步" in out)

# ================================================================ 9 demo
print("---- 9 demo ----")
demo = db._demo_text()
lines = [l for l in demo.splitlines() if l.strip()]
check("demo 二十六行数据", len(lines) == 27, str(len(lines)))
p = write(demo)
rs, err = db.load_rows(p)
check("demo 能读出来", not err and len(rs) == 26, str(err))
f, b, st = db.check(rs)
check("demo 十二条问题", len(f) == 12, str(len(f)))
check("demo 三条判不了", len(b) == 3, str(len(b)))
check("demo 七条码全覆盖", {x["code"] for x in f} == set(db.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
check("demo 里 WARN 只有 SY5",
      [x["code"] for x in f if x["severity"] == "WARN"] == ["SY5"],
      str([x["code"] for x in f if x["severity"] == "WARN"]))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, f"code={code}")
check("demo 统计行对得上",
      "核对 26 行符号（全局 21 行 / 局部 3 行 / 没能分类 2 行，涉及 4 张表）" in out,
      out[:120])
check("demo 重名表列出四个名字",
      all(k in out for k in ("启动", "液位高", "点动", "电机电流")), out[:400])
check("demo 每行备注里写的码都在这一行上报了（SY6 是派生码，不写在备注里）",
      all(x["code"] in lines[x["row"]] for x in f if x["code"] != "SY6"),
      str([x["code"] for x in f if x["code"] != "SY6" and x["code"] not in lines[x["row"]]]))
check("demo 有问题的行 11 行、其余 15 行干净", len({x["row"] for x in f}) == 11,
      str(sorted({x["row"] for x in f})))

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲 23 个字符", "23 个字符" in DOC)
check("文档讲 79 个字符", "79 个字符" in DOC)
check("文档引「单个符号表中和几个符号表内均不得如此」",
      "单个符号表中和几个符号表内均不得如此" in DOC)
check("文档引「可以在多个不同局部变量表中多次使用」",
      "多个不同局部变量表" in DOC)
check("文档讲三种寻址方式", "三种不同的寻址方式" in DOC)
check("文档讲菜单名「符号：绝对」", "符号：绝对" in DOC)
check("文档讲绿色波浪下划线", "绿色波浪下划线" in DOC)
check("文档讲先切仅绝对", "先按" in DOC and "仅绝对" in DOC)
check("文档有七条码表", all(f"| {c} |" in DOC for c in db.CHECK_CODES))
check("文档有来源表", "| 内容 | 来源 | 证据 |" in DOC)
check("文档有「不判什么」", "## 六、不判什么" in DOC)
check("文档说字符规则官方没给", "没给字符规则" in DOC)
check("文档点出两个 23 是两条规则", "两条不同的规则" in DOC)
check("脚本无盘符绝对路径", "C:/" not in SRC and "C:\\" not in SRC)
check("脚本是纯 LF", "\r\n" not in SRC)
DOCB = (ROOT / "references" / "symbol-table.md").read_bytes()
check("参考页是 CRLF", DOCB.count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      DOCB.count(b"\r\n") == DOCB.count(b"\n"),
      f"{DOCB.count(b'\r\n')} vs {DOCB.count(b'\n')}")
check("脚本不写文件", ".write_text(" not in SRC and ".write_bytes(" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC and "socket" not in SRC)
check("SEEN 覆盖到七条", SEEN == set(db.CHECK_CODES), str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
