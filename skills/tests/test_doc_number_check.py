#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_doc_number_check.py —— 文档数字与产物对账（纯离线）。

钉九类事：

1. 常量：七条码 NU0~NU6 全部 ERROR、三个类别、台账表头六列。
2. 中文数字：三十一 / 四十四 / 一百零五 / 一百 / 十 / 零 / 43 / 「三」/「十余项」/ 空。
3. 标准汇总行：正常、带括号尾巴、多行取第一条、没有、PASS+FAIL≠合计、乱写。
4. 样本行数：单段、多段（# 段标题）、空行、无表头、全空。
5. 抽数字：README 抽 116 条且带项数、SKILL 抽 43 条且带行数、真实值抽查。
6. 判测试输出：NU1 两种（没汇总行、PASS+FAIL≠合计）、NU2、干净返回空。
7. 判台账行：NU0 四种（类别、写的、实际、名称空）、NU4 两种、NU2、NU3、干净。
8. 退出码与 demo：demo 十三行八问题五码、能被自己读回、check 干净 0 / 有问题 1 /
   文件不存在 3 / 传目录 3 / 缺列 3 / 空文件 3 / 无子命令 3 / 参数打错真跑 3 且无 Traceback；
   verify --only 两个已知对得上的返回 0。
9. 文档与编码：参考页有四处漂移表、标准汇总行、五条码表、不判什么、来源分级；
   脚本纯 LF、参考页 CRLF、不写盘、不联网、声明退出码、带尾部兜底。

跑法：python tests/test_doc_number_check.py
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
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import doc_number_check as dn  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "doc-number.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "doc_number_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="docnum_"))
_n = [0]

HEAD = "类别,名称,写的,实际,结论,备注"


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


def row(kind="测试", name="test_pwm_check.py", said="179", real="179",
        verdict="对得上", note=""):
    return (kind, name, said, real, verdict, note)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def codes_of(rows) -> list[str]:
    out = []
    for r in rows:
        for c, _ in dn.judge_row(dict(zip(HEAD.split(","), r))):
            SEEN.add(c)
            out.append(c)
    return out


def run_main(args: list[str]) -> tuple[int, str]:
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        try:
            rc = dn.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue() + err.getvalue()


def check_file(rows, head: str = HEAD, enc: str = "utf-8") -> tuple[int, str]:
    p = write(csv_of(rows, head), enc)
    return run_main(["check", str(p)])


def cli(*args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "doc_number_check.py"),
                        *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ---------------------------------------------------------------- 1 常量
print("== 1 常量 ==")
check("七条码", len(dn.CHECK_CODES) == 7 and dn.CHECK_CODES[0] == "NU0"
      and dn.CHECK_CODES[-1] == "NU6")
check("码号连续", dn.CHECK_CODES == tuple(f"NU{i}" for i in range(7)))
check("七条全是 ERROR", all(dn.SEVERITY[c] == "ERROR" for c in dn.CHECK_CODES))
check("三个类别", dn.KINDS == ("测试", "样本", "计数"))
check("台账表头六列", dn.CSV_HEADER.split(",") == ["类别", "名称", "写的", "实际",
                                                  "结论", "备注"])
check("每条码都有说明", all(c in dn._CODE_DESC for c in dn.CHECK_CODES))

# ---------------------------------------------------------------- 2 中文数字
print("== 2 中文数字 ==")
check("四十三", dn.cn2int("四十三") == 43)
check("三十一", dn.cn2int("三十一") == 31)
check("四十四", dn.cn2int("四十四") == 44)
check("一百零五", dn.cn2int("一百零五") == 105)
check("一百", dn.cn2int("一百") == 100)
check("十", dn.cn2int("十") == 10)
check("二十", dn.cn2int("二十") == 20)
check("零", dn.cn2int("零") == 0)
check("两 当 2", dn.cn2int("两") == 2)
check("阿拉伯数字", dn.cn2int("43") == 43)
check("空着返回 None", dn.cn2int("") is None)
check("「三」能认", dn.cn2int("三") == 3)
check("「十余项」认不出", dn.cn2int("十余项") is None)
check("「若干」认不出", dn.cn2int("若干") is None)

# ---------------------------------------------------------------- 3 汇总行
print("== 3 标准汇总行 ==")
check("标准行", dn.parse_summary("合计 179 项：PASS 179 / FAIL 0") == (179, 179, 0))
check("带括号尾巴", dn.parse_summary("合计 22 项：PASS 22 / FAIL 0（跳过 1 项）")
      == (22, 22, 0))
check("行首有别的输出也能找到",
      dn.parse_summary("[PASS] x\n合计 5 项：PASS 5 / FAIL 0\n") == (5, 5, 0))
check("多行取第一条",
      dn.parse_summary("合计 3 项：PASS 3 / FAIL 0\n合计 9 项：PASS 9 / FAIL 0")
      == (3, 3, 0))
check("旧写法解析不了", dn.parse_summary("合计 179 项，失败 0 项") is None)
check("「通过」写法解析不了", dn.parse_summary("通过 179 项，失败 0 项") is None)
check("空输出解析不了", dn.parse_summary("") is None)
check("有 FAIL 也认", dn.parse_summary("合计 5 项：PASS 4 / FAIL 1") == (5, 4, 1))
check("宽松兜底带出旧写法",
      "合计 179 项，失败 0 项" in dn.loose_summary("合计 179 项，失败 0 项"))
check("没有汇总行时说明白",
      "没有任何" in dn.loose_summary("[PASS] 一条断言"))

# ---------------------------------------------------------------- 4 样本行数
print("== 4 样本行数 ==")
check("单段 CSV 去表头", dn.count_demo_rows("设备,值\na,1\nb,2\n") == 2)
check("空行不算", dn.count_demo_rows("设备,值\n\na,1\n\n") == 1)
check("多段各自去表头",
      dn.count_demo_rows("# 组态.csv\n设备,值\na,1\n# 使用点.csv\n点,值\nI0.0,1\nI0.1,0\n")
      == 3)
check("只有表头是 0", dn.count_demo_rows("设备,值\n") == 0)
check("全空是 0", dn.count_demo_rows("\n\n\n") == 0)
check("空串是 0", dn.count_demo_rows("") == 0)

# ---------------------------------------------------------------- 5 抽数字
print("== 5 抽数字 ==")
# v5.138.0 起取数处是清单页（README 只剩入口说明）。名字还是 claims_readme /
# claims_demos——换的是文件，不是判据。
CATALOG = ROOT / "references" / "tool-catalog.md"
tests = dn.claims_readme(CATALOG.read_text(encoding="utf-8"))
demos = dn.claims_demos(CATALOG.read_text(encoding="utf-8"))
NTESTS = len(list((ROOT / "tests").glob("test_*.py")))
check("清单页每个测试都有项数行", len(tests) == NTESTS, str(len(tests)))
check("清单页工具表抽到的工具都存在",
      all((ROOT / "scripts" / n).is_file() for n in demos),
      str([n for n in demos if not (ROOT / "scripts" / n).is_file()]))
check("清单页抽到的行数都是正数", all(v > 0 for v in demos.values()), str(demos))
check("清单页里 pwm 是 179 项", tests.get("test_pwm_check.py") == 179,
      str(tests.get("test_pwm_check.py")))
check("清单页里 hsc_freq 是 15 行", demos.get("hsc_freq_check.py") == 15,
      str(demos.get("hsc_freq_check.py")))
check("清单页里 data_block 是 42 行", demos.get("data_block_check.py") == 42,
      str(demos.get("data_block_check.py")))
check("清单页抽的名字都带 .py", all(n.endswith(".py") for n in tests))
check("清单页工具表抽的名字都带 .py", all(n.endswith(".py") for n in demos))
# 63 条是从 SKILL.md 迁过来的（v5.125.0 入口瘦身），少一条就是丢了声明
check("清单页工具表里有 64 个工具写了样本行数", len(demos) == 64, str(len(demos)))

# ---------------------------------------------------------------- 6 判测试输出
print("== 6 判测试输出 ==")
ok_out = "[PASS] a\n合计 5 项：PASS 5 / FAIL 0\n"
f = dn.judge_test_output("t.py", 5, ok_out)
check("对得上不报", f == [])
f = dn.judge_test_output("t.py", 4, ok_out)
check("NU2 数字不符", [x["code"] for x in f] == ["NU2"])
check("NU2 带差值", "差 1" in f[0]["msg"])
f = dn.judge_test_output("t.py", 5, "通过 5 项，失败 0 项\n")
check("NU1 没有标准汇总行", [x["code"] for x in f] == ["NU1"])
check("NU1 带出实际那一行", "通过 5 项" in f[0]["msg"])
f = dn.judge_test_output("t.py", 9, "合计 9 项：PASS 4 / FAIL 4\n")
for x in f:
    SEEN.add(x["code"])
check("NU1 PASS+FAIL≠合计", [x["code"] for x in f] == ["NU1"])
check("NU1 说清两个数", "PASS 4" in f[0]["msg"] and "FAIL 4" in f[0]["msg"])
check("NU1 不再叠 NU2", len(f) == 1)

# 6.0 测试自己跑出了 FAIL（NU6，v5.175.0）
# 真咬到过一次：故意把一个断言改坏（项数不变），`verify` 照样退 0 报「没发现问题」，
# `gate_run` 也照样全绿——23798 条断言在发版链上等于没跑。`verify` 早就从汇总行里
# 拿到了 PASS/FAIL，只看「两者之和等不等于合计」，FAIL 是多少扔了。
_fail_out = ("[PASS] 一条好的\n"
             "[FAIL] 文件不存在给出原因\n"
             "合计 2 项：PASS 1 / FAIL 1\n")
_f = dn.judge_test_output("t.py", 2, _fail_out)
for x in _f:
    SEEN.add(x["code"])
check("有 FAIL 项报 NU6", [x["code"] for x in _f] == ["NU6"], str(_f))
check("NU6 说清几项失败", "1 项失败" in _f[0]["msg"], _f[0]["msg"])
check("NU6 带出第一条 [FAIL] 行", "文件不存在给出原因" in _f[0]["msg"], _f[0]["msg"])
check("NU6 不叠 NU2（项数也对不上时只报失败）",
      [x["code"] for x in dn.judge_test_output("t.py", 9, _fail_out)] == ["NU6"])
check("没有 [FAIL] 行但 FAIL>0 也要说清",
      "没找到 [FAIL]" in dn.judge_test_output(
          "t.py", 2, "合计 2 项：PASS 1 / FAIL 1\n")[0]["msg"])
check("FAIL 0 不报 NU6（项数对上就什么都不报）",
      [x["code"] for x in dn.judge_test_output("t.py", 5, ok_out)] == [])
check("first_fail 取第一条", dn.first_fail(_fail_out).startswith("[FAIL] 文件不存在"))
check("first_fail 没有就空串", dn.first_fail("[PASS] 全好\n") == "")
check("first_fail 超长要截断", len(dn.first_fail("[FAIL] " + "x" * 400)) <= 120)
# verify 层：真跑一个「项数对得上但有失败」的测试，门禁必须退 1
_saved_rt3 = dn.run_test


def _fake_fail(name: str):
    return _fail_out, None


try:
    dn.run_test = _fake_fail
    _f3, _b3, _s3 = dn.verify(True, False, ["test_pwm_check.py"], want_counts=False, jobs=1)
finally:
    dn.run_test = _saved_rt3
check("verify 层：测试有失败要进 findings",
      any(x["code"] == "NU6" for x in _f3), str([x["code"] for x in _f3]))
check("verify 层：测试有失败时不进 blind",
      not any("test_pwm_check" in b for b in _b3), str(_b3))

# 6.1 「跑崩了」不许伪装成 NU1（v5.170.0）
# 真咬到过一次：并发跑到一半，某个测试退非 0 又没印汇总行，于是报
# 「NU1 汇总行不是标准形态」——**冤枉了文档**，而且退出码与 stderr 全被扔掉，
# 门禁偶发变红却查不下去。判据的结论里不许丢掉它自己的证据。
_crash = "Traceback (most recent call last):\n  File \"x\", line 1\nKeyError: 'x'\n"
check("崩了要认出来（退非 0 且没汇总行）",
      (dn.crash_note(1, "", _crash) or "").startswith("跑崩了（退 1）"))
check("崩了的说明里带退出码", "退 1" in (dn.crash_note(1, "", _crash) or ""))
check("崩了的说明里带 stderr 末行", "KeyError" in (dn.crash_note(1, "", _crash) or ""))
check("崩了但一句输出都没有也要说清",
      "没有任何输出" in (dn.crash_note(2, "", "") or ""))
check("断言失败（有汇总行 + 退 1）不算崩", dn.crash_note(1, ok_out, "") is None)
check("退 0 却没汇总行仍归 NU1（那是写法问题，不是崩）",
      dn.crash_note(0, "通过 5 项\n", "") is None)
check("stderr 末行太长要截断", len(dn.crash_note(1, "", "x" * 400) or "") <= 180)
# verify 层：blind 里有它，findings 里没有 NU1
_saved_rt2 = dn.run_test


def _fake_crash(name: str):
    return _crash, dn.crash_note(1, "", _crash)


try:
    dn.run_test = _fake_crash
    _f, _b, _s = dn.verify(True, False, ["test_pwm_check.py"], want_counts=False, jobs=1)
finally:
    dn.run_test = _saved_rt2
check("崩了的测试进 blind，不进 findings", not _f and len(_b) == 1, f"{_f} / {_b}")
check("blind 里写着跑崩了", "跑崩了" in _b[0], str(_b))

# ---------------------------------------------------------------- 7 判台账行
print("== 7 判台账行 ==")
check("干净行不报", codes_of([row()]) == [])
check("NU0 类别不对", codes_of([row(kind="辅助")]) == ["NU0"])
check("NU0 类别空着", codes_of([row(kind="")]) == ["NU0"])
check("NU0 写的不是数字", codes_of([row(said="若干")]) == ["NU0"])
check("写的写中文数字也认（一百七十九 = 179）",
      codes_of([row(said="一百七十九")]) == [])
check("NU0 实际不是整数", codes_of([row(real="若干")]) == ["NU0"])
check("NU0 名称空着", codes_of([row(name="")]) == ["NU0"])
check("NU4 测试不存在", codes_of([row(name="test_nope.py")]) == ["NU4"])
check("NU4 工具不存在", codes_of([row(kind="样本", name="nope_check.py")]) == ["NU4"])
check("NU2 测试项数不符", codes_of([row(said="999", real="179")]) == ["NU2"])
check("NU2 文案带差值", "差 820" in dn.judge_row(
    dict(zip(HEAD.split(","), row(said="999", real="179"))))[0][1])
check("NU3 样本行数不符",
      codes_of([row(kind="样本", name="pwm_check.py", said="19", real="18")]) == ["NU3"])
check("样本对得上不报",
      codes_of([row(kind="样本", name="pwm_check.py", said="19", real="19")]) == [])
check("NU0 命中后不再往下判",
      codes_of([row(kind="辅助", name="test_nope.py")]) == ["NU0"])

# ---------------------------------------------------------------- 8 输出与退出码
print("== 8 输出与 demo ==")
rc, out = run_main(["map"])
check("map 退 0", rc == 0)
check("map 有五类数字", all(k in out for k in ("①", "②", "③", "④", "⑤")))
check("map 有标准汇总行", "合计 179 项：PASS 179 / FAIL 0" in out)
check("map 有六条码", all(c in out for c in dn.CHECK_CODES))
rc, out = run_main(["paths"])
check("paths 退 0", rc == 0)
check("paths 三步", all(k in out for k in ("①", "②", "③")))
rc, out = run_main(["claims"])
check("claims 退 0", rc == 0)
check("claims 报两个数", f"{len(tests)} 行写了项数" in out
      and f"{len(demos)} 个工具" in out)
rc, out = run_main(["claims", "--json"])
d = json.loads(out)
check("claims --json 有 tests", len(d["tests"]) == NTESTS)
check("claims --json 有 demos", len(d["demos"]) == len(demos))

rc, out = run_main(["demo"])
check("demo 退 0", rc == 0)
p = write(out)
rc2, out2 = run_main(["check", str(p)])
check("demo 十三行", "核对 13 行" in out2)
check("demo 八个问题", "问题 8 条" in out2)
check("demo 覆盖 NU0/NU2/NU3/NU4/NU5",
      {x for x in __import__("re").findall(r"\bNU\d\b", out2)}
      == {"NU0", "NU2", "NU3", "NU4", "NU5"},
      str(sorted({x for x in __import__("re").findall(r"\bNU\d\b", out2)})))
check("demo 能自己读回退 1", rc2 == 1)
check("demo 里没有 NU1", "NU1" not in out2)

rc, out = check_file([row()])
check("干净台账退 0", rc == 0)
check("干净台账说对得上", "对得上" in out)
rc, out = check_file([row(said="999", real="179")])
check("有问题退 1", rc == 1)
rc, out = check_file([row(), row(said="999", real="179")])
check("汇总行分行数", "核对 2 行" in out and "测试 2 行" in out)
check("gbk 也能读", check_file([row()], enc="gbk")[0] == 0)
rc, out = check_file([row()], head="类别,名称\n测试,x\n")
check("缺列退 3", rc == 3)
check("缺列报列名", "写的" in out or "实际" in out)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
check("传目录退 3", run_main(["check", str(TMP)])[0] == 3)
check("传目录文案说不是目录", "不是目录" in run_main(["check", str(TMP)])[1])
check("空文件退 3", run_main(["check", str(write(""))])[0] == 3)
check("不给子命令退 3", run_main([])[0] == 3)
check("参数打错真跑退 3", cli("check", "--nope")[0] == 3)
check("参数打错不喷 Traceback", "Traceback" not in cli("check", "--nope")[1])
check("子命令打错真跑退 3", cli("nope")[0] == 3)

rc, out = run_main(["verify", "--demos", "--only", "pwm_check.py", "hsc_freq_check.py"])
check("verify --only 两个样本退 0", rc == 0, out)
check("verify --only 只核 2 行", "核对 2 行" in out, out)
rc, out = run_main(["verify", "--tests", "--only", "test_pwm_check.py"])
check("verify --only 一个测试退 0", rc == 0, out)
rc, out = run_main(["verify", "--only", "test_pwm_check.py", "pwm_check.py"])
check("verify 不给开关就两类都核", "测试 1 行" in out and "样本 1 行" in out, out)
rc, out = run_main(["verify", "--demos", "--only", "pwm_check.py", "--json"])
d = json.loads(out)
check("verify --json 有 codes", d["codes"]["NU1"] == "ERROR")
check("verify --json 有 findings", d["findings"] == [])

# ---------------------------------------------------------------- 8.5 结构计数
print("== 8.5 结构计数 ==")
truth = dn.count_truth()
check("真值五个键", set(truth) == {"脚本", "回归", "工具", "判定类", "工具类"}, str(truth))
check("脚本数等于目录里的 py 数",
      truth["脚本"] == len(list((ROOT / "scripts").glob("*.py"))), str(truth["脚本"]))
check("工具数不超过脚本数", truth["工具"] <= truth["脚本"], str(truth))
check("判定类+工具类=脚本数",
      truth["判定类"] + truth["工具类"] == truth["脚本"], str(truth))
check("回归数等于 tests/test_*.py 的数",
      truth["回归"] == len(list((ROOT / "tests").glob("test_*.py"))), str(truth["回归"]))

claims = dn.count_claims()
check("能抽出结构计数", len(claims) >= 20, str(len(claims)))
check("每条都有 doc/line/said/kind/strict/hist",
      all({"doc", "line", "said", "kind", "strict", "hist"} <= set(c) for c in claims))
check("四类词一律严格判",
      all(c["strict"] for c in claims if c["kind"] in ("脚本", "回归", "判定类", "工具类")))
check("「N 个工具」不带前缀算疑点",
      any(not c["strict"] for c in claims if c["kind"] == "工具"))

# 判据用合成文本测：真文档里不一定恰好有这几种写法，靠语料测等于没测
_syn = dn.scan_counts("x.md", "包内 101 个工具共用一个契约\n"
                              "96 个工具都是这么写的\n"
                              "其余 18 个工具类不产出判不了\n"
                              "全包 123 个脚本共用\n"
                              "当时就是 119 个脚本\n"
                              "134 个回归由 doc_number 带跑\n"
                              "工具类 23 个，这是倒序写法\n"
                              "单个脚本 60 秒超时，这不是计数\n")
_by = {(c["kind"], c["said"]): c for c in _syn}
check("合成文本抽到七处", len(_syn) == 7, str(len(_syn)))
check("带「包内」的 N 个工具算严格", _by[("工具", 101)]["strict"])
check("不带前缀的 N 个工具算疑点", not _by[("工具", 96)]["strict"])
check("N 个工具类认得出来", ("工具类", 18) in _by, str(sorted(_by)))
check("N 个工具类一律严格", _by[("工具类", 18)]["strict"])
check("N 个脚本一律严格", _by[("脚本", 123)]["strict"])
check("合成文本里历史叙述被标出来", _by[("脚本", 119)]["hist"])
check("合成文本里当前事实不算历史", not _by[("脚本", 123)]["hist"])
check("N 个回归认得出来且一律严格",
      ("回归", 134) in _by and _by[("回归", 134)]["strict"], str(sorted(_by)))
# v5.184.0：倒序写法（「工具类 23 个」）原来一个都看不见
check("倒序写法「工具类 23 个」也认得出来", ("工具类", 23) in _by, str(sorted(_by)))
check("倒序写法一律严格判", _by[("工具类", 23)]["strict"])
check("「脚本 60 秒超时」不是计数（量词对不上）",
      ("脚本", 60) not in _by, str(sorted(_by)))
_dup = dn.scan_counts("y.md", "本包 129 个脚本（脚本 129 个）\n")
check("同一行两种写法只记一次（不重复报）",
      len(_dup) == 1 and _dup[0]["said"] == 129, str(_dup))
check("CHANGELOG 不扫（历史不算过期）",
      all(c["doc"] != "CHANGELOG.md" for c in claims))
# 同一行既有当前事实又有历史叙述：按小句切才对，按行切会把当前事实一起放过
_sk = [c for c in claims if c["doc"] == "SKILL.md" and c["said"] == truth["脚本"]]
check("同一行有历史叙述也判当前事实",
      any(not c["hist"] for c in _sk), str([(c["line"], c["hist"]) for c in _sk]))

f, _, st = dn.judge_counts()
check("本包结构计数 0 条问题", f == [], str([x["msg"] for x in f])[:200])
check("本包判了十来处", st["judged"] >= 10, str(st))

# 历史措辞按小句找：同一行既有当前事实又有历史叙述
cl = dn._clause("本包 123 个脚本；原来把文件不存在也退 2。", 3)
check("_clause 切出数字所在小句", "123 个脚本" in cl and "原来" not in cl, cl)
cl2 = dn._clause("当时就是 119 个脚本", 5)
check("_clause 保住历史词", "当时" in cl2, cl2)
# 历史词在逗号后面那一小句里：只往前切会漏，必须往后看
s_hist = "写「119 个脚本」是对的，当时就是 119"
check("_is_hist 往后看也能认", dn._is_hist(s_hist, 2, 2 + len("119 个脚本")), s_hist)
check("_is_hist 当前事实不算历史",
      not dn._is_hist("全包 123 个脚本共用", 3, 3 + len("123 个脚本")))

# 构造过期：把真值改掉再判（改完必须还原，否则后面全错）
saved = dict(dn._TRUTH_CACHE)
try:
    dn._TRUTH_CACHE.clear()
    dn._TRUTH_CACHE.update({**saved, "脚本": saved["脚本"] + 1})
    fake = [{"doc": "SKILL.md", "line": 1, "said": saved["脚本"], "kind": "脚本",
             "strict": True, "hist": False, "text": ""}]
    f2, _, _ = dn.judge_counts(fake)
    check("过期报 NU5", [x["code"] for x in f2] == ["NU5"], str(f2))
    check("NU5 说清差多少", "差 1" in f2[0]["msg"], f2[0]["msg"])
    check("对得上不报", dn.judge_counts([{**fake[0], "said": saved["脚本"] + 1}])[0] == [])
    check("历史叙述不报", dn.judge_counts([{**fake[0], "hist": True}])[0] == [])
    check("子集口径不报", dn.judge_counts([{**fake[0], "strict": False}])[0] == [])
finally:
    dn._TRUTH_CACHE.clear()
    dn._TRUTH_CACHE.update(saved)
check("真值已还原", dn.count_truth()["脚本"] == truth["脚本"])

rc, out = run_main(["counts"])
check("counts 退 0（本包没过期）", rc == 0, out[:200])
check("counts 印真值", "真值：" in out, out[:120])
check("counts 印过期 0", "过期 0" in out.splitlines()[0], out.splitlines()[0])
rc, out = run_main(["counts", "--bad"])
check("counts --bad 也退 0", rc == 0)
rc, out = run_main(["counts", "--json"])
d = json.loads(out)
check("counts --json 有 truth 与 claims", "truth" in d and "claims" in d)
check("counts --json 每条有 verdict", all("verdict" in c for c in d["claims"]))

# verify 只核计数（不跑测试，秒回）
f3, _, st3 = dn.verify(False, False)
check("verify 只核计数 0 问题", f3 == [], str([x["msg"] for x in f3])[:200])
check("verify 报计数行数", st3["counts"] >= 10, str(st3))
check("_render 印计数行",
      "计数 3 行" in dn._render([], [], {"rows": 5, "tests": 1, "demos": 1, "counts": 3}))
rc, out = run_main(["verify", "--no-counts", "--only", "pwm_check.py"])
check("--no-counts 时不核计数", "计数 0 行" in out, out)
# --only 本身也会跳过计数，所以上面那条测不出 --no-counts；这里直接看函数
_f4, _, _st4 = dn.verify(False, False, None, want_counts=False)
check("--no-counts 真的关掉了计数", _st4["counts"] == 0, str(_st4))
# 样本行数声明在 README 工具表里（v5.125.0 从 SKILL.md 迁过来的 63 条）；
# 读错文件就会抽 0 条，而「0 条」看起来完全正常——只核一个工具最快看出这一点
_f5, _o5, _st5 = dn.verify(False, True, ["pwm_check.py"], want_counts=False)
check("verify 真核到了样本行数（读错文件会是 0）", _st5["demos"] == 1, str(_st5))
# 走 CLI 才测得到 main() 里的接线：把两个抽数字的函数换成空表，免得真跑 118 个测试
_sr, _ss = dn.claims_readme, dn.claims_demos
try:
    dn.claims_readme = lambda text: {}
    dn.claims_demos = lambda text: {}
    rc, out = run_main(["verify", "--no-counts"])
    check("CLI --no-counts 不核计数", rc == 0 and "计数 0 行" in out, out)
    rc, out = run_main(["verify"])
    check("CLI 默认核计数", rc == 0 and "计数 0 行" not in out, out)
finally:
    dn.claims_readme, dn.claims_demos = _sr, _ss

# ---------------------------------------------------------------- 8.5 并发
print("== 8.6 并发 ==")
# 并发只改「谁先跑」，不改「谁先报」：拿三个假任务，第一个最慢，
# 若按完成顺序收结果，它会排到最后
_ord = dn._run_all(["a", "b", "c"], lambda n: (time.sleep(0.08) if n == "a" else None, n)[1],
                   4)
check("_run_all 并发下仍按输入顺序", _ord == ["a", "b", "c"], str(_ord))
check("_run_all jobs=1 也按输入顺序",
      dn._run_all(["a", "b", "c"], lambda n: n, 1) == ["a", "b", "c"])
check("_run_all 空表不炸", dn._run_all([], lambda n: n, 4) == [])
check("_run_all 单元素不炸", dn._run_all(["x"], lambda n: n, 8) == ["x"])

# 真的并发了（不是「顺序对了但其实串行」）：四个任务同时进临界区，峰值 > 1
_conc = {"now": 0, "peak": 0}
_lock = threading.Lock()


def _probe(n: str) -> str:
    with _lock:
        _conc["now"] += 1
        _conc["peak"] = max(_conc["peak"], _conc["now"])
    time.sleep(0.05)
    with _lock:
        _conc["now"] -= 1
    return n


dn._run_all([str(i) for i in range(8)], _probe, 4)
check("jobs>1 真的并发跑", _conc["peak"] > 1, str(_conc["peak"]))
check("默认并发在 1..8 之间", 1 <= dn.DEFAULT_JOBS <= 8, str(dn.DEFAULT_JOBS))

# 页里怎么讲并发与耗时。以前 doc-number.md 写「并发 8 路 19 秒」、acceptance-checklist 写
# 「串行 73 秒 / 32 核量过 1→73.2 秒…」、tool-catalog 写「本机实测七十秒」，
# 实测早就是 40 秒——没人重量、也没人发现，因为「N 秒」不在任何判据里。
# 判据不判「秒数对不对」（那要跑两遍才知道，换台机器又变），只判一件事：
# **给门禁报耗时的地方必须承认那是实测**，别让测量值冒充契约。
# 只扫「提到七道门禁之一的页」：`±120 秒/月`（时钟精度）、`至少等 5 秒`（拔卡）、
# `60 秒超时`（超时参数）这些不是耗时结论，扫进来只会逼人写没意义的措辞。
_GATE_WORDS = ("doc_number", "json_contract", "exit_contract", "doc_xref",
               "help_check", "package_check", "gate_run", "run_evals")
_DUR_RE = re.compile(r"(\d+|[零一二两三四五六七八九十百]+)\s*(秒|分钟)")
_bad_dur: list[str] = []
for _p in sorted((ROOT / "references").glob("*.md")):
    for _i, _line in enumerate(_p.read_text(encoding="utf-8").splitlines(), 1):
        if not any(_g in _line for _g in _GATE_WORDS):
            continue
        for _m in _DUR_RE.finditer(_line):
            _ctx = _line[max(0, _m.start() - 90):_m.end() + 90]
            if "超时" in _ctx:
                continue
            if not ("实测" in _ctx or "测量值" in _ctx):
                _bad_dur.append(f"{_p.name}:{_i}")
check("references/ 里给门禁报的耗时都标了「实测」", not _bad_dur, str(_bad_dur[:8]))

# verify 真的把 jobs 传下去了（不是「参数收了但没用」）：换掉 run_test 数并发峰值
_only = ["test_pwm_check.py", "test_int_check.py", "test_round_pow_check.py"]
_wire = {"now": 0, "peak": 0}
_saved_rt = dn.run_test


def _fake_rt(name: str):
    with _lock:
        _wire["now"] += 1
        _wire["peak"] = max(_wire["peak"], _wire["now"])
    time.sleep(0.05)
    with _lock:
        _wire["now"] -= 1
    return "合计 1 项：PASS 1 / FAIL 0", None


try:
    dn.run_test = _fake_rt
    dn.verify(True, False, _only, want_counts=False, jobs=4)
    check("verify 把 jobs 传到了执行层", _wire["peak"] > 1, str(_wire["peak"]))
    _wire.update(now=0, peak=0)
    dn.verify(True, False, _only, want_counts=False, jobs=1)
    check("jobs=1 时 verify 真的串行", _wire["peak"] == 1, str(_wire["peak"]))
    _wire.update(now=0, peak=0)
    dn.verify(True, False, _only, want_counts=False, jobs=0)
    check("jobs=0 走默认并发（不是悄悄退成串行）", _wire["peak"] > 1, str(_wire["peak"]))
finally:
    dn.run_test = _saved_rt

# 同一个子集，jobs=1 与 jobs=4 的输出必须逐字节一样（这是并发不改变结论的硬证据）
_rc1, _out1 = run_main(["verify", "--tests", "--no-counts", "--only", *_only, "--jobs", "1"])
_rc4, _out4 = run_main(["verify", "--tests", "--no-counts", "--only", *_only, "--jobs", "4"])
check("jobs=1 与 jobs=4 输出逐字节一致", _out1 == _out4 and _rc1 == _rc4,
      f"rc {_rc1}/{_rc4} out {_out1[:80]!r} vs {_out4[:80]!r}")
check("子集真的跑了三项", "测试 3 行" in _out1, _out1[:120])

# 8.6 并发的前提：测试之间不许通过「包内文件」互相影响（v5.170.0）
# 真咬到过：`test_xref_audit` 往 `tests/` 写了一个临时 json 又删掉，而 `verify`
# 那一刻正并发跑着 `test_package_check`——它在 `copytree` 整个包。撞上就是
# `FileNotFoundError`，测试整个崩掉，报出来的却是「汇总行不是标准形态」，
# 于是既冤枉了文档，也把唯一的线索（退出码、stderr）扔了。
# 判据：**测试只许往系统临时目录写**，以 `ROOT` 起头的路径一律不许写。
import ast as _ast

_WRITE_ATTRS = {"write_text", "write_bytes", "mkdir", "touch", "unlink", "rename",
                "replace", "rmdir", "symlink_to", "hardlink_to"}
# 删/建类：第一个参数就是被动的那个
_TARGET_FUNCS = {"makedirs", "mkdir", "remove", "unlink", "rmtree", "rmdir"}
# 拷贝/移动类：第一个参数是**源**（读），第二个才是**目的地**（写）。
# 分这一刀是必须的：`shutil.copytree(ROOT, 临时目录)` 是本包最正当的用法
# （反向测试要在副本上改），把它判成「往包内写」就成了误报。
_DEST_FUNCS = {"copy", "copy2", "copyfile", "copytree", "move", "rename", "replace"}


def _rooted(node) -> bool:
    """这个表达式是不是以 `ROOT` 起头（`ROOT / "a" / "b"` 也算）。"""
    while isinstance(node, _ast.BinOp):
        node = node.left
    return isinstance(node, _ast.Name) and node.id == "ROOT"


def _pkg_writers(src: str) -> list[int]:
    """返回「往包内写文件」的行号列表。空列表表示干净。"""
    tree = _ast.parse(src)
    aliases = set()
    for n in _ast.walk(tree):
        if isinstance(n, _ast.Assign) and _rooted(n.value):
            aliases |= {t.id for t in n.targets if isinstance(t, _ast.Name)}
    lines = []
    for n in _ast.walk(tree):
        if not isinstance(n, _ast.Call):
            continue
        f = n.func
        if (isinstance(f, _ast.Attribute) and f.attr in _WRITE_ATTRS
                and isinstance(f.value, _ast.Name) and f.value.id in aliases):
            lines.append(n.lineno)
        elif isinstance(f, _ast.Name) and f.id == "open" and n.args and _rooted(n.args[0]):
            lines.append(n.lineno)
        elif (isinstance(f, _ast.Attribute) and f.attr in _TARGET_FUNCS
                and n.args and _rooted(n.args[0])):
            lines.append(n.lineno)
        elif (isinstance(f, _ast.Attribute) and f.attr in _DEST_FUNCS
                and len(n.args) >= 2 and _rooted(n.args[1])):
            lines.append(n.lineno)
    return sorted(lines)


_offenders: dict[str, list[int]] = {}
for _p in sorted((ROOT / "tests").glob("*.py")):
    try:
        _hit = _pkg_writers(_p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        continue
    if _hit:
        _offenders[_p.name] = _hit
check("测试不往包内写文件（只许写系统临时目录）", not _offenders, str(_offenders))
check("抓得到「ROOT / tests / x 再 write_text」",
      _pkg_writers('ROOT = Path(".")\nx = ROOT / "tests" / "a.json"\nx.write_text("1")\n') == [3])
check("抓得到 open(ROOT / ...)",
      _pkg_writers('ROOT = Path(".")\nopen(ROOT / "a.txt", "w")\n') == [2])
check("抓得到 shutil.rmtree(ROOT / ...)",
      _pkg_writers('ROOT = Path(".")\nshutil.rmtree(ROOT / "x")\n') == [2])
check("抓得到「拷进包里」（目的地是 ROOT 下的路径）",
      _pkg_writers('ROOT = Path(".")\nshutil.copy(t, ROOT / "x")\n') == [2])
check("不冤枉「从包里拷出去」（源是 ROOT、目的地是临时目录）",
      _pkg_writers('ROOT = Path(".")\nshutil.copytree(ROOT, d)\n') == [])
check("不冤枉临时目录里的写",
      _pkg_writers('import tempfile\nfrom pathlib import Path\n'
                   'd = Path(tempfile.mkdtemp())\n(d / "a.json").write_text("1")\n') == [])
check("只读不改的 ROOT 路径不报",
      _pkg_writers('ROOT = Path(".")\nx = ROOT / "a.md"\nprint(x.read_text())\n') == [])

# 参数形态错误要退 3，且不能把崩溃混成「查出问题」
_rcn, _outn = run_main(["verify", "--jobs", "-1", "--no-counts"])
check("--jobs 负数退 3", _rcn == 3, str(_rcn))
check("--jobs 负数不喷 Traceback", "Traceback" not in _outn, _outn[:160])
check("--jobs 负数说清要 ≥0", "≥0" in _outn, _outn[:160])

# 台账里 类别=计数：名称是类别词，真值现算
check("计数行对得上不报",
      codes_of([row(kind="计数", name="脚本", said=str(truth["脚本"]),
                    real=str(truth["脚本"]))]) == [])
check("计数行写的过期报 NU5",
      codes_of([row(kind="计数", name="脚本", said="999", real="999")]) == ["NU5"])
# 「写的」对得上、「实际」那一列却填错了：也得报，否则台账上「实际」等于没人核
check("计数行实际填错也报 NU5",
      codes_of([row(kind="计数", name="脚本", said=str(truth["脚本"]), real="999")]) == ["NU5"])
check("计数名称认不出报 NU0",
      codes_of([row(kind="计数", name="章节数", said="1", real="1")]) == ["NU0"])

# ---------------------------------------------------------------- 9 文档与编码
print("== 9 文档与编码 ==")
check("参考页有四处漂移表", "213 项" in DOC and "214 项" in DOC
      and "71 项" in DOC and "73 项" in DOC)
check("参考页写 43 行变 42 行", "出四十三行样本" in DOC and "42 行" in DOC)
check("参考页写 31 个汇总行不统一", "31 个测试" in DOC)
check("参考页有标准汇总行", "合计 179 项：PASS 179 / FAIL 0" in DOC)
check("参考页有五条码表", all(f"`{c}`" in DOC for c in dn.CHECK_CODES))
# 5.117.0 把 DN 改成 NU 时，SKILL.md 与 README 的工具段漏改了，门禁没查出来——这里钉住
SKILLTXT = (ROOT / "SKILL.md").read_text(encoding="utf-8")
RDMETXT = (ROOT / "references" / "tool-catalog.md").read_text(encoding="utf-8")
RMSEG = RDMETXT[RDMETXT.find("| `doc_number_check.py` |"):][:1800]
# 工具索引表 v5.139.0 搬到了 references/tool-index.md
TOOLIDXTXT = (ROOT / "references" / "tool-index.md").read_text(encoding="utf-8")
SKROW = TOOLIDXTXT[TOOLIDXTXT.find("| `doc_number_check.py` |"):][:220]
check("工具索引表把 doc_number_check 指到 doc-number.md",
      "references/doc-number.md" in SKROW, SKROW[:80])
check("清单页工具表用的是 NU 不是 DN", "NU0" in RMSEG and "DN0" not in RMSEG)
TSKSEG = RDMETXT[RDMETXT.find("| `../tests/test_doc_number_check.py` |"):][:900]
check("清单页测试表也写 NU", "NU0" in TSKSEG and "DN0" not in TSKSEG)
# 上一版只给 SKILL 与 README 加了这条守卫，清单第 133 条一直写着 DN0–DN4 没人管
CLTXT = (ROOT / "references" / "acceptance-checklist.md").read_text(encoding="utf-8")
CLSEG = CLTXT[CLTXT.find("133. 用户说「工具清单页写着这个测试"):][:1600]
check("验收清单也写 NU 不是 DN", "NU0" in CLSEG and "DN0" not in CLSEG)
check("验收清单写到 NU5", "NU5" in CLSEG)
check("参考页有七个子命令", "claims [--json]" in DOC and "counts [--bad]" in DOC
      and "verify [--tests]" in DOC)
check("参考页有「不判什么」", "## 十、不判什么" in DOC)
check("参考页有分工节", "## 十一、与相邻页分工" in DOC)
check("参考页有来源分级", "`observed`" in DOC and "`inferred`" in DOC)
check("参考页说明不进 package_check", "为什么不进" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本带尾部兜底", "except SystemExit as _exc" in SRC)

check("六条码都被测到过", set(dn.CHECK_CODES) <= SEEN,
      str(sorted(set(dn.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
