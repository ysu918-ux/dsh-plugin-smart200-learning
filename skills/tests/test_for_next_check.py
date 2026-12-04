#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_for_next_check.py —— FOR-NEXT 循环的次数、层数与扫描时间回归（纯离线）。

钉九类事：

1. 常量：七条码且只有 FN4 / FN5 是 WARN、九条 BOUNDARY 无粗体无裸「盲区」、
   嵌套上限 8、INT 范围、三个 NEXT 值域。
2. 解析：嵌套层（1 / 8 / 9 / 0 / 不确定 / 空 / 「三层」）、起止值（边界 ±32768）、
   有NEXT（否定先判：「没有」里含着「有」）、耗时与目标（整数 / 小数 / 负数 /
   空 → 不确定 / 乱填）、结论（否定先判）、循环体（沿 / 定时器 / 计数器 / 干净 /
   不确定）。
3. 逐码：FN0~FN6 每条单独命中一次，并核对文案引的官方原话。
4. 组合：FN2 与 FN3 可叠；FN4 与 FN5 可叠；FN2 与 FN6 可叠；FN0 与 FN1 命中后
   不再往下判（含 FN6）。
5. 次数：1~10 是 10 次、0~10 是 11 次、5~5 是 1 次、10~1 是 0 次（FN3）。
6. 不误伤：层 8 不报；恰好等于目标周期不报；超一点点要报；干净表退 0。
7. 判不了：层 / 有NEXT / 单次耗时 / 目标周期 / 循环体不确定；目标周期填 0；
   现象写停机但算出来没超预算。
8. 输出：退 0 / 1 / 2 / 3、空文件退 3、只有表头退 3、缺列退 3 且报列名、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后、gbk 能读、带逗号字段。
9. demo：十五行、十二条问题、四条判不了、七条码全覆盖、WARN 只有 FN4 与 FN5、
   退 1、统计行对得上。文档与编码：参考页引了官方原话（8 层 / 成对 / 看门狗 /
   INDX / 改 FINAL）、有七条码表、有来源、有「不判什么」；脚本纯 LF，参考页 CRLF。

跑法：python tests/test_for_next_check.py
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

import for_next_check as db  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "for-next.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "for_next_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="fnchk_"))
_n = [0]

HEAD = "设备,块,嵌套层,起始值,终止值,有NEXT,循环体里的指令,单次耗时us,目标扫描周期ms,现象,结论"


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


def R(obj="1号机", blk="主程序", depth="1", init="1", final="10", nxt="有",
      body="ADD_I", cost="20", target="20", symptom="", verdict=""):
    return (obj, blk, depth, init, final, nxt, body, cost, target, symptom, verdict)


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
check("七条码", db.CHECK_CODES == tuple(f"FN{i}" for i in range(7)),
      str(db.CHECK_CODES))
check("只有 FN4 与 FN5 是 WARN",
      [c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"] == ["FN4", "FN5"],
      str([c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"]))
check("FN4 是 WARN", db.SEVERITY["FN4"] == "WARN")
check("FN5 是 WARN", db.SEVERITY["FN5"] == "WARN")
check("九条边界", len(db.BOUNDARY) == 9, str(len(db.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in db.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in db.BOUNDARY))
check("每条码都有说明", set(db._CODE_DESC) == set(db.CHECK_CODES))
check("嵌套上限是 8", db.DEPTH_MAX == 8, str(db.DEPTH_MAX))
check("NEXT 值域三档", db.NEXTS == ("有", "没有", "不确定"), str(db.NEXTS))
check("INT 范围", (db.INT_LO, db.INT_HI) == (-32768, 32767))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("层 1 认得出", db.parse_depth("1")[0] == 1)
check("层 8 认得出", db.parse_depth("8")[0] == 8)
check("层 9 认得出（不在这里拦）", db.parse_depth("9")[0] == 9)
check("层 0 报错", db.parse_depth("0")[0] is None and "从 1 起" in db.parse_depth("0")[1])
check("层「三层」认不出", db.parse_depth("三层")[0] is None)
check("层不确定", db.parse_depth("不确定")[0] == db.UNK)
check("层空着报错", db.parse_depth("")[1] is not None)
check("起始值 -32768 收得下", db.parse_int_val("-32768", "起始值")[0] == -32768)
check("起始值 32767 收得下", db.parse_int_val("32767", "起始值")[0] == 32767)
check("终止值 32768 报超范围", db.parse_int_val("32768", "终止值")[0] is None,
      str(db.parse_int_val("32768", "终止值")))
check("终止值 -32769 报超范围", db.parse_int_val("-32769", "终止值")[0] is None)
check("起始值「十」认不出", db.parse_int_val("十", "起始值")[0] is None)
check("有NEXT「有」", db.parse_next("有")[0] == db.NEXT_YES)
check("有NEXT「没有」不判成有（否定先判）", db.parse_next("没有")[0] == db.NEXT_NO)
check("有NEXT「无」", db.parse_next("无")[0] == db.NEXT_NO)
check("有NEXT「缺」", db.parse_next("缺")[0] == db.NEXT_NO)
check("有NEXT「成对」", db.parse_next("成对")[0] == db.NEXT_YES)
check("有NEXT「不确定」", db.parse_next("不确定")[0] == db.NEXT_UNK)
check("有NEXT「看情况」认不出", db.parse_next("看情况")[0] is None)
check("耗时 20", db.parse_num("20", "单次耗时us")[0] == 20.0)
check("耗时 2.5 收得下", db.parse_num("2.5", "单次耗时us")[0] == 2.5)
check("耗时负数报错", db.parse_num("-5", "单次耗时us")[0] is None)
check("耗时「两毫秒」认不出", db.parse_num("两毫秒", "单次耗时us")[0] is None)
check("耗时空着算不确定", db.parse_num("", "单次耗时us")[0] == db.UNK)
check("目标周期不确定", db.parse_num("不确定", "目标扫描周期ms")[0] == db.UNK)
check("结论「正常」", db.parse_verdict("正常")[0] == db.VD_OK)
check("结论「不正常」不判成正常", db.parse_verdict("不正常")[0] == db.VD_BAD)
check("结论「有问题」", db.parse_verdict("有问题")[0] == db.VD_BAD)
check("结论「看着行」认不出", db.parse_verdict("看着行")[0] is None)
check("循环体「上升沿」命中", db.parse_body("上升沿+ADD_I")[0] == "上升沿")
check("循环体「TONR」不被报成 TON", db.parse_body("TONR")[0] == "TONR")
check("循环体「CTUD」不被报成 CTU", db.parse_body("CTUD")[0] == "CTUD")
check("循环体「ADD_I」是干净的", db.parse_body("ADD_I")[0] == "")
check("循环体「沿指令」认得出「沿」", db.parse_body("沿指令")[0] == "沿")
check("循环体「不确定」", db.parse_body("不确定")[0] == "?")
check("循环体空着不算错", db.parse_body("")[0] == "")

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("FN0 设备空着", codes([R(obj="")]) == ["FN0"])
check("FN0 层不是整数", codes([R(depth="三层")]) == ["FN0"])
check("FN0 起止值不是整数", codes([R(init="十")]) == ["FN0"])
check("FN0 耗时不是数", codes([R(cost="两毫秒")]) == ["FN0"])
check("FN0 文案说设备空着",
      "不知道这一行是哪台机器" in texts([R(obj="")]))
check("FN1 缺 NEXT", codes([R(nxt="没有")]) == ["FN1"])
check("FN1 文案引「每条 FOR 指令需要有一条 NEXT」",
      "每条 FOR 指令需要有一条 NEXT 指令与之成对出现" in texts([R(nxt="没有")]))
check("FN2 九层", codes([R(depth="9")]) == ["FN2"])
check("FN2 文案引 8 层与数法", "8 层" in texts([R(depth="9")]))
check("FN3 起止反了", codes([R(init="10", final="1")]) == ["FN3"])
check("FN3 文案说一次都不执行", "一次都不执行" in texts([R(init="10", final="1")]))
check("FN3 文案引 INIT 复制到 INDX",
      "INIT 复制到 INDX" in texts([R(init="10", final="1")]))
check("FN4 超预算", codes([R(final="10000", cost="500")]) == ["FN4"])
check("FN4 文案引「在一个扫描周期内执行循环完毕后才会向下执行」",
      "在一个扫描周期内执行循环完毕后才会向下执行" in texts([R(final="10000", cost="500")]))
check("FN4 文案写看门狗与红灯",
      "看门狗" in texts([R(final="10000", cost="500")]))
check("FN5 循环体里放了沿", codes([R(body="上升沿")]) == ["FN5"])
check("FN5 文案引子程序那句官方原话",
      "不能使用上升沿、下降沿、定时器和计数器" in texts([R(body="上升沿")]))
check("FN5 文案自己说明是推断",
      "推断" in texts([R(body="CTU")]))
check("FN6 结论正常但已有码", codes([R(depth="9", verdict="正常")]) == ["FN2", "FN6"])
check("FN6 文案说自相矛盾", "结论填的是「正常」" in texts([R(depth="9", verdict="正常")]))
check("七条码都被覆盖到", set(SEEN) == set(db.CHECK_CODES), str(sorted(SEEN)))

# ================================================================ 4 组合
print("---- 4 组合 ----")
check("FN2 与 FN3 可叠", codes([R(depth="9", init="10", final="1")]) == ["FN2", "FN3"])
check("FN4 与 FN5 可叠", codes([R(final="1000", cost="30", target="10", body="CTU")])
      == ["FN4", "FN5"])
check("FN3 命中后仍判 FN4？不——次数算出来是 0，不算预算",
      codes([R(init="10", final="1", cost="500")]) == ["FN3"])
check("FN3 命中后不额外报预算盲区",
      codes([R(init="10", final="1", target="0")]) == ["FN3"]
      and blinds([R(init="10", final="1", target="0")]) == [])
check("FN1 命中后不再往下判（含 FN6）",
      codes([R(nxt="没有", depth="9", verdict="正常")]) == ["FN1"])
check("FN0 命中后不再往下判（含 FN6）",
      codes([R(init="十", depth="9", verdict="正常")]) == ["FN0"])
check("FN2 不挡 FN5", codes([R(depth="9", body="上升沿")]) == ["FN2", "FN5"])

# ================================================================ 5 次数
print("---- 5 次数 ----")
check("1~10 是 10 次（不算超预算）", codes([R(init="1", final="10", cost="20")]) == [])
check("0~10 是 11 次（0.22 ms 不超 20）", codes([R(init="0", final="10", cost="20")]) == [])
check("5~5 是 1 次", codes([R(init="5", final="5", cost="20")]) == [])
check("0~10 按 11 次算（11×2 ms 超 20 才报）",
      codes([R(init="0", final="10", cost="2000")]) == ["FN4"])
check("1~10 按 10 次算（10×2 ms 恰好 20 不报）",
      codes([R(init="1", final="10", cost="2000", target="20")]) == [])
check("11 次同一组参数就要报（0~10 与 1~10 差一次）",
      codes([R(init="0", final="10", cost="2000", target="20")]) == ["FN4"])
check("次数在文案里写出来", "11 次" in texts([R(init="0", final="10", cost="2000")]))

# ================================================================ 6 不误伤
print("---- 6 不误伤 ----")
check("层 8 合法", codes([R(depth="8")]) == [])
check("恰好等于目标周期不报", codes([R(init="1", final="10", cost="2000", target="20")]) == [])
check("超一点点要报", codes([R(init="1", final="10", cost="2100", target="20")]) == ["FN4"])
check("干净表退 0", run_main(["check", str(write(csv_of([R()])))] )[0] == 0)
check("干净表输出说这几行是通的",
      "这几行是通的" in run_main(["check", str(write(csv_of([R()])))] )[1])
check("只用一块循环也算干净", codes([R(obj="2号机", blk="SBR_0", depth="2", init="1", final="5")]) == [])
check("循环体写 ADD_I 不报 FN5", codes([R(body="ADD_I")]) == [])
check("循环体写 MOV_W 不报 FN5", codes([R(body="MOV_W")]) == [])

# ================================================================ 7 判不了
print("---- 7 判不了 ----")
check("层不确定 → 判不了", len(blinds([R(depth="不确定")])) == 1)
check("层不确定退 2", run_main(["check", str(write(csv_of([R(depth="不确定")])))] )[0] == 2)
check("有NEXT 不确定 → 判不了", len(blinds([R(nxt="不确定")])) == 1)
check("单次耗时不确定 → 判不了", len(blinds([R(cost="不确定")])) == 1)
check("目标周期不确定 → 判不了", len(blinds([R(target="不确定")])) == 1)
check("循环体不确定 → 判不了", len(blinds([R(body="不确定")])) == 1)
check("目标周期填 0 → 判不了", len(blinds([R(target="0")])) == 1)
check("判不了的文案说「判不了」", "判不了" in blinds([R(depth="不确定")])[0])
check("现象只写「停机」也认得出",
      len(blinds([R(init="1", final="100", cost="50", target="10",
                   symptom="停机了")])) == 1)
check("现象写停机且超了预算 → 只报 FN4 不额外判不了",
      codes([R(init="1", final="1000", cost="30", target="10",
                symptom="CPU 停机")]) == ["FN4"]
      and len(blinds([R(init="1", final="1000", cost="30", target="10",
                        symptom="CPU 停机")])) == 0)
check("只是周期变长不触发停机那条",
      len(blinds([R(symptom="扫描周期变长")])) == 0)

# ================================================================ 8 输出
print("---- 8 输出 ----")
c, out = run_main(["check", str(write(csv_of([R(depth="9")])))])
check("有问题退 1", c == 1, f"code={c}")
check("输出里有 ERROR 前缀", "[ERROR]" in out)
check("WARN 排在 ERROR 之后",
      out.index("FN2") < out.index("FN4")
      if "FN4" in out else True)
c2, out2 = run_main(["check", str(write(csv_of([
    R(final="10000", cost="500"), R(depth="9")])))])
check("后面的 ERROR 排到先出现的 WARN 前面",
      out2.index("FN2") < out2.index("FN4"))
check("文件不存在退 3",
      run_main(["check", str(TMP / "没有这个文件.csv")])[0] == 3)
check("空文件退 3", run_main(["check", str(write(""))])[0] == 3)
check("只有表头退 3", run_main(["check", str(write(HEAD + "\n"))])[0] == 3)
miss_head = "设备,块,嵌套层,起始值,终止值,循环体里的指令,单次耗时us,目标扫描周期ms,现象,结论"
c3, out3 = run_main(["check", str(write(miss_head + "\n1号机,主程序,1,1,10,ADD_I,20,20,,\n"))])
check("缺「有NEXT」退 3", c3 == 3, f"code={c3}")
check("缺列时报列名", "有NEXT" in out3, out3[:60])
check("缺列时不出现 Traceback", "Traceback" not in out3)
check("gbk 编码能读",
      db.load_rows(write(csv_of([R()]), enc="gbk"))[1] == "")
check("带逗号的字段能解析", db.load_rows(
    write(HEAD + '\n"1号机,东侧",主程序,1,1,10,有,ADD_I,20,20,,\n'))[1] == "")
c4, out4 = run_main(["check", str(write(csv_of([R()]))), "--json"])
check("--json 可解析", c4 == 0 and json.loads(out4)["rows"] == 1)
c5, out5 = run_main(["check", str(write(csv_of([R(depth="9")]))), "--map"])
check("--map 前置说明", "FOR-NEXT 循环：跑几次" in out5)
check("统计行写核对多少行", "核对 1 行" in run_main(
    ["check", str(write(csv_of([R()])))] )[1])
check("统计行写算不出几行", "算不出循环次数 1 行" in run_main(
    ["check", str(write(csv_of([R(nxt="没有")])))] )[1])

# ================================================================ 9 demo 与文档
print("---- 9 demo 与文档 ----")
demo_p = TMP / "demo.csv"
demo_p.write_bytes(db._demo_text().encode("utf-8"))
drows, derr = db.load_rows(demo_p)
check("demo 能读", derr == "", derr)
check("demo 十五行", len(drows) == 15, str(len(drows)))
df, dbl, dst = db.check(drows)
check("demo 十二条问题", len(df) == 12, str(len(df)))
check("demo 四条判不了", len(dbl) == 4, str(len(dbl)))
check("demo 七条码全覆盖", {x["code"] for x in df} == set(db.CHECK_CODES),
      str(sorted({x["code"] for x in df})))
check("demo WARN 只有 FN4 与 FN5",
      sorted({x["code"] for x in df if x["severity"] == "WARN"}) == ["FN4", "FN5"],
      str(sorted({x["code"] for x in df if x["severity"] == "WARN"})))
c6, out6 = run_main(["check", str(demo_p)])
check("demo 退 1", c6 == 1, f"code={c6}")
check("demo 统计行对得上",
      "核对 15 行（能算出循环次数 12 行 / 算不出循环次数 3 行）" in out6, out6[:80])
check("demo 每条备注里写的码都报了",
      all(any(x["code"] == c and x["row"] == r for x in df)
          for c, r in (("FN1", 2), ("FN2", 3), ("FN3", 4), ("FN4", 5),
                       ("FN5", 6), ("FN6", 7), ("FN0", 14))))
check("demo 干净行没被误报",
      not any(x["row"] in (1, 9) for x in df),
      str([x["code"] for x in df if x["row"] in (1, 9)]))
check("demo 统计：能算出次数的行数与 findings/blind 对得上",
      sum(1 for s in dst if s["counted"]) == 12)
check("参考页引「嵌套深度为 8 层」", "嵌套深度为 8 层" in DOC)
check("参考页引「需要有一条 NEXT 指令与之成对出现」", "成对出现" in DOC)
check("参考页引「看门狗超时的致命错误」", "看门狗超时的致命错误" in DOC)
check("参考页写 INIT 复制到 INDX", "复制" in DOC and "INDX" in DOC)
check("参考页引「在循环体中修改 FINAL」", "在循环体中修改" in DOC)
check("参考页有七条码表", all(f"| {c} |" in DOC for c in db.CHECK_CODES))
check("参考页有来源节", "## 十、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100 and
      DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "open(" not in SRC.replace("read_bytes", ""))
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
