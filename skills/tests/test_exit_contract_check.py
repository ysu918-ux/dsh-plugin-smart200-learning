#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_exit_contract_check.py —— 退出码口径审计的回归（纯离线）。

钉七类事：

1. 契约：五个码且含义对得上、两个族、EC3 是 INFO 其余是 ERROR。
2. 文本：`map` 印五码与「两个族」、`paths` 印三层、`demo` 表头与行数。
3. 静态扫描：有兜底+有说明不报；缺兜底报 EC1；兜底只有一半也报 EC1；
   没说明报 EC3；判定类 2 写成输入错报 EC2；判定类 2 写成判不了不报；
   判定类干脆没有 2 槽也不报（symbol_import 那种）；没有 argparse 的跳过。
   EC8：头里声明的码与代码里 return 的对不上——否定式判据、多行声明整段读、
   `sys.exit(N)` 也算、`bool` 与越界码不算、只判多出不判少（IfExp 抓不到）。
4. 表核对：EC0 五条（空工具名/类型错/兜底栏错/退出码非整数/判定类缺传目录）、
   EC1、EC4、EC5（退 1 与退别的）、EC2（判定类退 2）、工具类退 2 不报、
   EC6（结论写合规却有原因）、整行认不出就不再往下判。
5. 读表：demo 能被自己读回来、GBK、缺列、空表、既不是 UTF-8 也不是 GBK。
6. 退出码：scan 干净 0 / 有违规 1、run 抽样 2、check 有问题 1、判不了 2、
   不是文件 3、不是目录 3、没有子命令 3。
7. 本包自检与文件卫生：scan 本包 0 条 ERROR/WARN、run 抽 3 个也干净、
   脚本纯 LF、参考页 CRLF、兜底三个标记与文档一致。
8. 现状表：参考页第九节那张十行的表逐行对现算——原先只有第一行被钉住，其余九行
   在 v5.176.0 里同时过期；现在过期会报出「页里写多少、现算多少」。

跑法：python tests/test_exit_contract_check.py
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


import ast
import contextlib
import io
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import exit_contract_check as ec  # noqa: E402

PASS = 0
FAIL = 0
DOCB = (ROOT / "references" / "exit-contract.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "exit_contract_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ecchk_"))

HEAD = "工具,类型,尾部兜底,参数错退出码,传目录退出码,结论,备注"

GUARD_OK = (
    'if __name__ == "__main__":\n'
    '    try:\n'
    '        _rc = main()\n'
    '    except SystemExit as _exc:\n'
    '        _rc = 3 if _exc.code == 2 else (_exc.code or 0)\n'
    '    except Exception as _exc:\n'
    '        _rc = 4\n'
    '    sys.exit(_rc)\n'
)


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def _mk(name: str, body: str) -> Path:
    p = TMP / name
    p.write_text(body, encoding="utf-8", newline="\n")
    return p


def _cli(doc: str = "退出码：0 查了且干净 / 1 有 ERROR / 2 没查出问题但判不了 / 3 输入错",
         check_sub: bool = True) -> str:
    sub = '    s = ap.add_parser("check")\n' if check_sub else ""
    return (
        '"""测试用脚本。\n\n' + doc + '\n"""\n'
        "import argparse\n"
        "import sys\n\n\n"
        "def main():\n"
        "    ap = argparse.ArgumentParser()\n"
        "    sub = ap.add_subparsers(dest='cmd')\n"
        + sub +
        "    ap.parse_args()\n"
        "    return 0\n\n\n"
        + GUARD_OK
    )


def _run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = ec.main(argv)
    return rc, buf.getvalue()


def _csv(name: str, body: str, encoding: str = "utf-8") -> Path:
    p = TMP / name
    p.write_bytes(body.encode(encoding))
    return p


print("== 1. 契约 ==")
codes = [c for c, _ in ec.CODES]
check("五个码 0~4", codes == [0, 1, 2, 3, 4], str(codes))
check("2 是判不了", "判不了" in dict(ec.CODES)[2])
check("3 是输入错", "输入错" in dict(ec.CODES)[3])
check("4 是工具自身出错", "工具自身" in dict(ec.CODES)[4])
check("4 写明不是数据问题", "不是你的数据" in dict(ec.CODES)[4])
check("两个族", ec.FAMILIES == ("判定类", "工具类"), str(ec.FAMILIES))
check("EC3 是 INFO", ec.SEVERITY["EC3"] == "INFO")
check("其余八条是 ERROR", all(ec.SEVERITY[c] == "ERROR" for c in ec.CHECK_CODES if c != "EC3"))
check("九条码", len(ec.CHECK_CODES) == 9 and ec.CHECK_CODES[0] == "EC0")
check("每条码都有说明", all(c in ec._CODE_DESC for c in ec.CHECK_CODES))
check("兜底标记与源码一致", ec.GUARD_MAIN in SRC and ec.GUARD_SYSEXIT in SRC and ec.GUARD_EXC in SRC)

print("\n== 2. 文本 ==")
rc, out = _run(["map"])
check("map 退 0", rc == 0, str(rc))
check("map 印五个码", all(f"  {c} " in out or f"  {c}  " in out for c in range(5)))
check("map 讲两个族", "两个族" in out)
check("map 讲为什么 4 不并进 1/2", "并进 1" in out and "并进 2" in out)
check("map 讲参数错为什么是 3", "argparse" in out and "重映射" in out)
# 这个数字写死过一次（119），脚本加到 123 后就过期了；必须与 scripts/ 现算的一致
_n_scripts = len(list((ROOT / "scripts").glob("*.py")))
check("map 里的脚本个数是现算的", f"{_n_scripts} 个脚本" in out, out.splitlines()[0])
rc, out = _run(["paths"])
check("paths 退 0", rc == 0, str(rc))
check("paths 三层", "参数层" in out and "读文件层" in out and "处理层" in out)
check("paths 讲输入类异常白名单", "OSError" in out and "csv.Error" in out)
check("paths 讲 4 不等于输入错", "4 不等于「输入错」" in out)
rc, out = _run(["demo"])
check("demo 退 0", rc == 0, str(rc))
check("demo 表头对", out.splitlines()[0] == HEAD)
check("demo 十四行", len(out.strip().splitlines()) == 15, str(len(out.strip().splitlines())))
rc, out = _run([])
check("没有子命令退 3", rc == 3, str(rc))

print("\n== 3. 静态扫描 ==")
kind, found = ec.scan_script(_mk("ok_check.py", _cli()))
check("干净脚本无发现", found == [], str(found))
check("有 check 子命令算判定类", kind == "判定类", kind)
kind, found = ec.scan_script(_mk("tool.py", _cli(check_sub=False)))
check("没有 check 算工具类", kind == "工具类", kind)
check("工具类干净也不报", found == [], str(found))

no_guard = _cli().replace(GUARD_OK, 'if __name__ == "__main__":\n    sys.exit(main())\n')
_, found = ec.scan_script(_mk("noguard.py", no_guard))
check("缺兜底报 EC1", [c for c, _ in found] == ["EC1"], str(found))

half = _cli().replace("    except Exception as _exc:\n        _rc = 4\n", "")
_, found = ec.scan_script(_mk("half.py", half))
check("兜底只有一半也报 EC1", [c for c, _ in found] == ["EC1"], str(found))

_, found = ec.scan_script(_mk("nodoc.py", _cli(doc="这个脚本没说退出码")))
check("没说明报 EC3", [c for c, _ in found] == ["EC3"], str(found))

bad2 = _cli(doc="退出码：0 成功 / 1 失败 / 2 参数或读取错误 / 3 格式不支持")
_, found = ec.scan_script(_mk("bad2.py", bad2))
check("判定类 2 写成输入错报 EC2", [c for c, _ in found] == ["EC2"], str(found))
check("EC2 文案引到那个错值", "参数或读取错误" in found[0][1], found[0][1])

good2 = _cli(doc="退出码：0 干净 / 1 有问题 / 2 没查出问题但判不了 / 3 输入错")
_, found = ec.scan_script(_mk("good2.py", good2))
check("判定类 2 写成判不了不报", found == [], str(found))

no2 = _cli(doc="退出码：0 成功 / 1 有冲突 / 3 输入错")
_, found = ec.scan_script(_mk("no2.py", no2))
check("没有 2 槽不报 EC2", found == [], str(found))

block = _cli(doc="退出码\n  0 干净\n  1 有问题\n  2 没查出问题但判不了\n  3 输入错")
_, found = ec.scan_script(_mk("block.py", block))
check("块式说明也能认", found == [], str(found))

block_bad = _cli(doc="退出码\n  0 成功\n  1 失败\n  2 参数错误\n  3 格式不支持")
_, found = ec.scan_script(_mk("blockbad.py", block_bad))
check("块式 2 写成输入错也报 EC2", [c for c, _ in found] == ["EC2"], str(found))

nomod = "def f():\n    return 1\n"
_, found = ec.scan_script(_mk("module.py", nomod))
check("没有 argparse 的模块跳过", found == [], str(found))

_, found = ec.scan_script(TMP / "不存在.py")
check("读不了的脚本报 EC0", [c for c, _ in found] == ["EC0"], str(found))

print("\n== 4. 表核对 ==")


def _row(**kw) -> dict[str, str]:
    base = {"工具": "a.py", "类型": "判定类", "尾部兜底": "有",
            "参数错退出码": "3", "传目录退出码": "3", "结论": "合规", "备注": ""}
    base.update(kw)
    return base


check("合规行无发现", ec._judge(_row(), 1) == [], str(ec._judge(_row(), 1)))
check("工具类合规无发现", ec._judge(_row(类型="工具类"), 1) == [])

f = ec._judge(_row(工具=""), 3)
check("空工具名报 EC0", [c for c, _ in f] == ["EC0"], str(f))
check("EC0 文案带行号", "第 3 行" in f[0][1], f[0][1])
f = ec._judge(_row(类型="第三类"), 1)
check("类型错报 EC0", [c for c, _ in f] == ["EC0"], str(f))
check("类型错文案列出两类", "判定类/工具类" in f[0][1], f[0][1])
f = ec._judge(_row(尾部兜底="半个"), 1)
check("兜底栏填错报 EC0", [c for c, _ in f] == ["EC0"], str(f))
f = ec._judge(_row(参数错退出码="三"), 1)
check("退出码非整数报 EC0", [c for c, _ in f] == ["EC0"], str(f))
f = ec._judge(_row(传目录退出码="?"), 1)
check("传目录非整数报 EC0", [c for c, _ in f] == ["EC0"], str(f))
f = ec._judge(_row(传目录退出码=""), 1)
check("判定类缺传目录报 EC0", [c for c, _ in f] == ["EC0"], str(f))
check("工具类缺传目录不报", ec._judge(_row(类型="工具类", 传目录退出码=""), 1) == [])

f = ec._judge(_row(尾部兜底="无", 结论="有问题"), 1)
check("兜底=无报 EC1", [c for c, _ in f] == ["EC1"], str(f))
f = ec._judge(_row(参数错退出码="2", 结论="有问题"), 1)
check("参数错退 2 报 EC4", [c for c, _ in f] == ["EC4"], str(f))
check("EC4 文案带实际值", "退 2" in f[0][1], f[0][1])
f = ec._judge(_row(传目录退出码="1", 结论="有问题"), 1)
check("传目录退 1 报 EC5", [c for c, _ in f] == ["EC5"], str(f))
check("EC5 文案点出冒充", "冒充" in f[0][1] or "当成" in f[0][1], f[0][1])
f = ec._judge(_row(传目录退出码="4", 结论="有问题"), 1)
check("传目录退 4 报 EC5", [c for c, _ in f] == ["EC5"], str(f))
f = ec._judge(_row(传目录退出码="2", 结论="有问题"), 1)
check("判定类退 2 报 EC2", [c for c, _ in f] == ["EC2"], str(f))
check("工具类退 2 不报", ec._judge(_row(类型="工具类", 传目录退出码="2"), 1) == [])

f = ec._judge(_row(尾部兜底="无", 结论="合规"), 1)
check("结论写合规却有原因报 EC6", [c for c, _ in f] == ["EC1", "EC6"], str(f))
check("EC6 排在 EC1 后面", f[-1][0] == "EC6")
f = ec._judge(_row(尾部兜底="无", 结论="有问题"), 1)
check("结论写有问题不报 EC6", [c for c, _ in f] == ["EC1"], str(f))

multi = ec._judge(_row(参数错退出码="2", 传目录退出码="1", 结论="有问题"), 1)
check("一行两处都报", [c for c, _ in multi] == ["EC4", "EC5"], str(multi))
check("同一行码号从小到大", [c for c, _ in multi] == sorted(c for c, _ in multi))

print("\n== 5. 读表 ==")
demo_path = TMP / "demo.csv"
rc, out = _run(["demo"])
demo_path.write_text(out, encoding="utf-8", newline="\n")
stats, findings, blind = ec.check_csv(demo_path)
check("demo 十四行", stats["rows"] == 14, str(stats))
check("demo 判定类十行", stats["check"] == 10, str(stats))
check("demo 有判不了的行", len(blind) == 1, str(blind))
got = {f["code"] for f in findings}
check("demo 覆盖 EC0/EC1/EC2/EC4/EC5/EC6",
      got == {"EC0", "EC1", "EC2", "EC4", "EC5", "EC6"}, str(got))

gbk = _csv("gbk.csv", HEAD + "\n甲.py,判定类,有,3,3,合规,\n", "gbk")
stats, findings, blind = ec.check_csv(gbk)
check("GBK 表能读", stats["rows"] == 1 and not findings, str(findings))

short = _csv("short.csv", "工具,类型\n甲.py,判定类\n")
stats, findings, blind = ec.check_csv(short)
check("缺列不炸", stats["rows"] == 1, str(stats))

empty = _csv("empty.csv", HEAD + "\n")
stats, findings, blind = ec.check_csv(empty)
check("空表进判不了", stats["rows"] == 0 and blind, str(blind))
check("空表文案点出两列", "工具" in blind[0] and "类型" in blind[0], blind[0])

weird = _csv("weird.csv", HEAD + "\n")
weird.write_bytes(b"\xff\xfe\x00\x00\x01\x02")
stats, findings, blind = ec.check_csv(weird)
check("两种编码都不是进判不了", blind and "UTF-8" in blind[0], str(blind))

print("\n== 6. 退出码 ==")
rc, out = _run(["scan", "--dir", str(TMP)])
check("scan 有违规退 1", rc == 1, str(rc))
rc, out = _run(["scan", "--dir", str(ROOT / "scripts")])
check("scan 本包退 0", rc == 0, str(rc))
check("scan 本包 0 条问题", "问题 0 条" in out, out.splitlines()[0])
check("scan 本包 0 条文档债", "问题 0 条" in out and "文档债" not in out, out.splitlines()[0])
check("scan 没有 EC3 了（退出码说明补全了）", "[INFO] EC3" not in out)
check("scan 结尾说没问题", "没发现问题" in out or "口径是对的" in out, out[-80:])
rc, out = _run(["scan", "--dir", str(TMP / "没有这个目录")])
check("scan 目录不存在退 3", rc == 3, str(rc))

rc, out = _run(["run", "--dir", str(ROOT / "scripts"), "--sample", "3"])
check("run 抽样退 2（没查全）", rc == 2, str(rc))
check("run 抽样印抽样数", "抽样 3 个" in out, out.splitlines()[0])

bad = _csv("bad.csv", HEAD + "\n甲.py,判定类,无,2,1,有问题,\n")
rc, out = _run(["check", str(bad)])
check("check 有问题退 1", rc == 1, str(rc))
check("check 印三处", "问题 3 条" in out, out.splitlines()[0])

blindonly = _csv("blind.csv", HEAD + "\n甲.py,判定类,有,3,3,不确定,\n")
rc, out = _run(["check", str(blindonly)])
check("check 只有判不了退 2", rc == 2, str(rc))

rc, out = _run(["check", str(TMP / "没有这个.csv")])
check("check 文件不存在退 3", rc == 3, str(rc))
rc, out = _run(["check", str(TMP)])
check("check 传目录退 3", rc == 3, str(rc))

print("\n== 7. 本包自检与卫生 ==")
stats, rows = ec.scan_dir(ROOT / "scripts")
# 脚本数现算：写死过一次（119），之后每加一个脚本就要改这里
check("本包判定类 + 工具类 = 脚本数", stats["check"] + stats["tool"] == stats["files"], str(stats))
check("本包工具类 18（加一个工具类脚本就得改这行）", stats["tool"] == 18, str(stats))
check("本包没有 ERROR/WARN", ec._hard(rows) == 0, str(ec._hard(rows)))
check("本包没有 EC7", all(f[0] != "EC7" for r in rows for f in r["findings"]))
check("本包没有 EC8", all(f[0] != "EC8" for r in rows for f in r["findings"]))

# EC8：头里声明的码与代码里 return 的对不上
# 样本源码用 "\n".join 拼，不写三引号——三引号套三引号会把文件本身弄坏
_HDR = ["#!/usr/bin/env python3", "# -*- coding: utf-8 -*-",
        "import argparse", "p = argparse.ArgumentParser()"]
_BODY = ["def main():", "    if x:", "        return 1",
         "    if y:", "        return 2", "    if z:", "        return 3",
         "    return 0"]
_DOC_OK = ['"""示例：声明与代码一致。', "",
           "退出码：0 干净；1 有问题；2 判不了；3 输入错。", '"""']
_DOC_NEG = ['"""示例：声明了「从不用 2」。', "",
            "退出码：0 干净；1 有问题；3 输入错。本工具从不用 2。", '"""']
_DOC_NO2 = ['"""示例：声明里没有 2。', "",
            "退出码：0 干净；1 有问题；3 输入错。", '"""']


def _src(*parts: list[str]) -> str:
    return "\n".join(x for p in parts for x in p) + "\n"


_EC8_OK = _src(_HDR, _DOC_OK, _BODY)
_EC8_NEG = _src(_HDR, _DOC_NEG, _BODY)
_EC8_EXTRA = _src(_HDR, _DOC_NO2,
                  [x.replace("return 2", "return 4") for x in _BODY])


def _ec8_of(body: str) -> list[tuple[str, str]]:
    return ec._ec8(body)


check("EC8 一致时不报", _ec8_of(_EC8_OK) == [], str(_ec8_of(_EC8_OK)))
check("EC8 声明「从不用 2」却 return 2 要报",
      [c for c, _ in _ec8_of(_EC8_NEG)] == ["EC8"], str(_ec8_of(_EC8_NEG)))
check("EC8 否定式报的是「从不用 2」",
      "从不用 2" in _ec8_of(_EC8_NEG)[0][1], _ec8_of(_EC8_NEG)[0][1])
check("EC8 声明 0/1/3 却 return 4 要报",
      [c for c, _ in _ec8_of(_EC8_EXTRA)] == ["EC8"], str(_ec8_of(_EC8_EXTRA)))
check("EC8 多出的码点出来了", "4" in _ec8_of(_EC8_EXTRA)[0][1], _ec8_of(_EC8_EXTRA)[0][1])
check("EC8 没有退出码说明时不报（那是 EC3 的事）",
      _ec8_of(_src(_HDR, ["def main():", "    return 2"])) == [])

# bool 是 int 的子类：不排掉的话 return True/False 会被当成退 1/0
_BOOL = _src(_HDR, _DOC_OK, ["def main():", "    return True"])
check("return True 不算退 1", _ec8_of(_BOOL) == [], str(_ec8_of(_BOOL)))
check("_returned_codes 排掉 bool", ec._returned_codes(_BOOL) == set(),
      str(ec._returned_codes(_BOOL)))

# `return 1 if x else 0` 是 IfExp，抓不到——所以 EC8 只判「代码多出声明」
_IFEXP = _src(_HDR, _DOC_OK, ["def main():", "    return 1 if x else 0"])
check("return 1 if x else 0 抓不到（已知限制）",
      ec._returned_codes(_IFEXP) == set(), str(ec._returned_codes(_IFEXP)))

# 声明里的 2 紧跟否定词时是「本工具不用 2」，不是「声明了 2」——不能算进声明集合
check("否定句里的 2 不算声明",
      ec._declared_codes(_EC8_NEG)[0] == {"0", "1", "3"},
      str(ec._declared_codes(_EC8_NEG)[0]))

# 退出码说明换行写很常见（smart200ctl 的「3 输入错；4 工具自身出错」就在下一行），
# 只看 `^退出码：` 那一行会漏掉后面的码，把已声明的 4 报成「多出来」
_DOC_MULTI = ['"""示例：退出码说明换行了。', "",
              "退出码：0 干净；1 有问题；",
              "3 输入错；4 工具自身出错。", '"""']
_BODY4 = ["def main():", "    if z:", "        return 4", "    return 0"]
_MULTI = _src(_HDR, _DOC_MULTI, _BODY4)
check("多行声明能整段读到 4",
      ec._declared_codes(_MULTI)[0] == {"0", "1", "3", "4"},
      str(ec._declared_codes(_MULTI)[0]))
check("多行声明里已声明的码不报 EC8", _ec8_of(_MULTI) == [], str(_ec8_of(_MULTI)))

# sys.exit(N) 也是真退出码（很多脚本在 main 里这么退），不能只认 return
_SYSEXIT = _src(_HDR, _DOC_NO2, ["import sys", "", "def main():", "    sys.exit(4)"])
check("sys.exit(4) 算退 4", ec._returned_codes(_SYSEXIT) == {"4"},
      str(ec._returned_codes(_SYSEXIT)))
check("sys.exit 多出的码也报 EC8",
      [c for c, _ in _ec8_of(_SYSEXIT)] == ["EC8"], str(_ec8_of(_SYSEXIT)))

# 只认契约里的 0–4：别的数字（`return 7`）不是本契约的码，不该被算进来
check("return 7 不在 0–4 内不算",
      ec._returned_codes(_src(_HDR, _DOC_OK, ["def main():", "    return 7"])) == set(),
      str(ec._returned_codes(_src(_HDR, _DOC_OK, ["def main():", "    return 7"]))))

# 这一版修掉的四个：改完源码里不该再有 return 2
for _name in ("lint.py", "plc_read.py", "smart200ctl.py", "v3_unpack.py"):
    _s = (ROOT / "scripts" / _name).read_text(encoding="utf-8")
    check(f"{_name} 里不再有 return 2", "2" not in ec._returned_codes(_s),
          str(sorted(ec._returned_codes(_s))))
check("lint 的输入错退 3（源码里 return 3 在）",
      "3" in ec._returned_codes((ROOT / "scripts" / "lint.py").read_text(encoding="utf-8")))
check("smart200ctl 的失败退 4（源码里 return 4 在）",
      "4" in ec._returned_codes(
          (ROOT / "scripts" / "smart200ctl.py").read_text(encoding="utf-8")))

# 没有 argparse 的是辅助模块，不对外承诺退出码，不按契约审（EC1/EC3/EC8 都不报）
_noarg = TMP / "noarg.py"
_noarg.write_bytes(_src(_HDR[:2], _DOC_NO2, _BODY).encode("utf-8"))
check("没有 argparse 的辅助模块不报 EC8", ec.scan_script(_noarg)[1] == [],
      str(ec.scan_script(_noarg)[1]))

# scan_dir 要把 EC8 带出来（只测 _ec8 会漏掉「没接进 scan」这种错）
_ec8dir = TMP / "ec8dir"
_ec8dir.mkdir(exist_ok=True)
(_ec8dir / "bad.py").write_bytes((_src(_HDR, _DOC_NEG, _BODY)).encode("utf-8"))
(_ec8dir / "ok.py").write_bytes((_src(_HDR, _DOC_OK, _BODY)).encode("utf-8"))
_st8, _r8 = ec.scan_dir(_ec8dir)
# 只按脚本看自己的码：scan_dir 对任何目录都会拿普查表核对（这两个样本没有 check
# 子命令，会被报 EC7），那是设计意图，不该为测试让步，也不该拿它污染 EC8 的断言
_codes8: dict[str, list[str]] = {}
for _r in _r8:
    # 同一个脚本可能出两行：主扫描一行、普查表核对一行（EC7），要合并不能覆盖
    _codes8.setdefault(_r["script"], []).extend(c for c, _ in _r["findings"])
check("scan_dir 把 EC8 带出来", "EC8" in _codes8.get("bad.py", []),
      str(_codes8.get("bad.py")))
check("scan_dir 对好脚本不报 EC8", "EC8" not in _codes8.get("ok.py", []),
      str(_codes8.get("ok.py")))
check("本包脚本数与目录一致", stats["files"] == _n_scripts, str(stats["files"]))

# 子命令不能靠字面量认：modbus_map 是 for 循环注册的
check("modbus_map 认得 check", "check" in ec.subcommands(ROOT / "scripts" / "modbus_map.py"))
check("modbus_map 三个子命令",
      ec.subcommands(ROOT / "scripts" / "modbus_map.py") == {"map", "check", "demo"})
check("源码字面量搜不到 modbus_map",
      'add_parser("check"' not in (ROOT / "scripts" / "modbus_map.py").read_text(encoding="utf-8"))
check("modbus_map 算判定类",
      ec._family(ROOT / "scripts" / "modbus_map.py",
                 (ROOT / "scripts" / "modbus_map.py").read_text(encoding="utf-8")) == ec.FAMILY_CHECK)
check("doc_xref_check 没 check 也算判定类",
      ec._family(ROOT / "scripts" / "doc_xref_check.py",
                 (ROOT / "scripts" / "doc_xref_check.py").read_text(encoding="utf-8")) == ec.FAMILY_CHECK)
check("v2_unpack 算工具类",
      ec._family(ROOT / "scripts" / "v2_unpack.py",
                 (ROOT / "scripts" / "v2_unpack.py").read_text(encoding="utf-8")) == ec.FAMILY_TOOL)

# 2 的普查表
check("普查表 22 行", len(ec.TWO_CENSUS) == 22, str(len(ec.TWO_CENSUS)))
check("普查表的取值只有三种",
      set(ec.TWO_CENSUS.values()) == {"判不了", "输入错", "不用"},
      str(set(ec.TWO_CENSUS.values())))
check("普查表里的脚本都存在",
      all((ROOT / "scripts" / f"{n}.py").is_file() for n in ec.TWO_CENSUS))
check("普查表里的都没有 check 子命令",
      all("check" not in ec.subcommands(ROOT / "scripts" / f"{n}.py")
          for n in ec.TWO_CENSUS))
check("普查表说判不了的有 4 个",
      sorted(n for n, v in ec.TWO_CENSUS.items() if v == "判不了")
      == ["doc_xref_check", "project_diff", "sys_symbols", "version_check"],
      str(sorted(n for n, v in ec.TWO_CENSUS.items() if v == "判不了")))
check("普查表说输入错的有 10 个",
      sum(1 for v in ec.TWO_CENSUS.values() if v == "输入错") == 10)
check("普查表说不用 2 的有 8 个",
      sum(1 for v in ec.TWO_CENSUS.values() if v == "不用") == 8)
check("普查表覆盖了全部没有 check 的脚本",
      {q.stem for q in (ROOT / "scripts").glob("*.py")
       if "check" not in ec.subcommands(q)} == set(ec.TWO_CENSUS))

# 参考页 3.1 写着「TWO_CENSUS 常量与它逐行对应」——这句话以前是假的：注释里写「22 个」、
# 字典里其实 24 条（claims 与 gen_deliverables 补进来时没同步文档）。**声明了就得核**。
_md = (ROOT / "references" / "exit-contract.md").read_text(encoding="utf-8")
_sec = _md.split("### 3.1", 1)[1].split("### 3.2", 1)[0]
_rows = re.findall(r"^\|\s*`([a-z0-9_]+)\.py`\s*\|\s*(判不了|输入错|不用 2)\s*\|",
                   _sec, re.M)
check("3.1 的普查表能解析出 ≥20 行（正则没失效）", len(_rows) >= 20, str(len(_rows)))
check("文档普查表的键与 TWO_CENSUS 完全一致",
      {n for n, _ in _rows} == set(ec.TWO_CENSUS),
      str({n for n, _ in _rows} ^ set(ec.TWO_CENSUS)))
check("文档普查表的值与 TWO_CENSUS 也一致",
      {n: ("不用" if v == "不用 2" else v) for n, v in _rows} == dict(ec.TWO_CENSUS),
      str({n: v for n, v in _rows
           if dict(ec.TWO_CENSUS).get(n) != ("不用" if v == "不用 2" else v)}))

# EC7：普查表与 scripts/ 对不上。两个方向各造一次——漏登记的脚本没人定夺过它的 2，
# 多登记的条目会让人以为某个脚本已经审过了。这两条都是「表格本身错了」，
# 只看本包永远看不到（本包现在是 22/22 对得上）。
_ec7_dir = TMP / "ec7"
_ec7_dir.mkdir(exist_ok=True)
(_ec7_dir / "no_check_tool.py").write_bytes(b'"""no check."""\nimport sys\n')
_ec7b_dir = TMP / "ec7b"
_ec7b_dir.mkdir(exist_ok=True)
(_ec7b_dir / "has_check_tool.py").write_bytes(
    b'import argparse\nap = argparse.ArgumentParser()\n'
    b'sub = ap.add_subparsers(dest="cmd")\nsub.add_parser("check")\n')

_orig_census = ec.TWO_CENSUS
try:
    ec.TWO_CENSUS = {}
    _s, _r = ec.scan_dir(_ec7_dir)
    _c = [f for row in _r for f in row["findings"] if f[0] == "EC7"]
    check("漏登记报 EC7", len(_c) == 1 and "没进 2 的普查表" in _c[0][1], str(_c))
    check("漏登记算问题（挡门禁）", ec._hard(_r) >= 1, str(ec._hard(_r)))

    ec.TWO_CENSUS = {"ghost_xyz": "判不了"}
    _s, _r = ec.scan_dir(_ec7b_dir)
    _c = [f for row in _r for f in row["findings"] if f[0] == "EC7"]
    check("多登记报 EC7", len(_c) == 1 and "scripts/ 下没有它" in _c[0][1], str(_c))
    check("多登记的提示提到「已经有 check 该删掉」",
          bool(_c) and "已经有 check" in _c[0][1], _c[0][1] if _c else "")
finally:
    ec.TWO_CENSUS = _orig_census

guarded = [p for p in (ROOT / "scripts").glob("*.py") if ec.GUARD_MAIN in p.read_text(encoding="utf-8")]
check("除 quiet_engine 外都带兜底", len(guarded) == _n_scripts - 1, str(len(guarded)))
check("只有 quiet_engine 没兜底",
      sorted(p.name for p in (ROOT / "scripts").glob("*.py") if p not in guarded) == ["quiet_engine.py"])

check("脚本纯 LF", SRCB.count(b"\r\n") == 0, str(SRCB.count(b"\r\n")))
check("参考页 CRLF", DOCB.count(b"\r\n") > 100 and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("参考页有五个码的表", "| `4` |" in DOC and "| `3` |" in DOC)
check("参考页有八条码表", all(f"`{c}`" in DOC for c in ec.CHECK_CODES))
check("参考页有两个族", "判定类" in DOC and "工具类" in DOC)
check("参考页有不判什么", "## 十、不判什么" in DOC)
check("参考页有来源分级", "observed" in DOC and "official" in DOC)
# 参考页第九节那张「本包现状」表是同一批事实的第四个副本，没人看守就会过期
check("参考页现状表写的是现算的数",
      f"| 脚本总数 | {_n_scripts}（判定类 {stats['check']} / 工具类 {stats['tool']}） |" in DOC,
      "现状表与 scripts/ 对不上")
check("脚本头写了四档退出码", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错" in SRC)
check("脚本头写明本工具做什么", "全包退出码口径审计" in SRC)
check("脚本不写盘（只有临时目录）", "TemporaryDirectory" in SRC and "write_text" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC)

print("\n== 8. 本包现状表逐行对现算 ==")
# 第九节那张表十行，原先只有第一行（脚本总数）被上面那条 f-string 钉住，其余九行没人看——
# v5.176.0 里那五处过期数（128/129、127、127/127、111/111、8）就是这么活下来的。
# 逐行解析比 f-string 好：过期时能报出「哪一行、写的多少、现算多少」，而不是一句「对不上」。
_sec9 = DOC.split("## 九、本包现状", 1)[1].split("## 十、", 1)[0]
_tbl: dict[str, str] = {}
for _line in _sec9.splitlines():
    _m = re.match(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$", _line)
    if _m and _m.group(1) != "项" and not set(_m.group(1)) <= {"-"}:
        _tbl[_m.group(1)] = _m.group(2)

_srcs = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "scripts").glob("*.py")}
# 有 argparse 的脚本才承诺「参数打错退 3」；而这条承诺是靠尾部兜底里那句
# `_exc.code == 2 → 3` 兑现的（argparse 的用法错默认退 2，本包 2 是「判不了」）。
# 所以「分子」不是「实跑过几个」，是「带那句重映射的有几个」——这个能静态数，
# 数出来正好等于分母，才叫 127/127。少一个就会退 2 冒充判不了。
_argp = sorted(n for n, s in _srcs.items() if "ArgumentParser(" in s)
_remap = [n for n in _argp if "_exc.code == 2" in _srcs[n]]
# 工具类里还用 2 的：按族允许（工具类的 2 不表示「判不了」），但数得准
_t2 = sorted(n for n, s in _srcs.items()
             if ec._family(ROOT / "scripts" / n, s) == ec.FAMILY_TOOL
             and "2" in ec._returned_codes(s))
_ec2 = sum(1 for r in rows for f in r["findings"] if f[0] == "EC2")
_ec8 = sum(1 for r in rows for f in r["findings"] if f[0] == "EC8")

check("现状表能解析出十行（正则没失效）", len(_tbl) == 10, str(len(_tbl)) + " " + str(list(_tbl)))

# 逐行：左边是页里的字，右边是现算。写成表而不是十条 check，是为了让失败信息说清是哪一行。
_expect = {
    "脚本总数": (f"{_n_scripts}（判定类 {stats['check']} / 工具类 {stats['tool']}）",
                 "glob scripts/*.py 与 scan_dir 的族计数"),
    "加兜底": (f"{len(guarded)} / {_n_scripts}", "源码里有 GUARD_MAIN 的个数"),
    "有 argparse 的": (f"{len(_argp)}", "源码里有 `ArgumentParser(` 的个数"),
    "参数打错退 3": (f"{len(_remap)} / {len(_argp)}", "有 argparse 且带 `_exc.code == 2` 重映射的"),
    "判定类传目录退 3 且不喷 Traceback":
        (f"{stats['check']} / {stats['check']}", "判定类个数（分子来自 run 全量实跑，见页里说明）"),
    "判定类里 2 写成输入错": (str(_ec2), "scan 出来的 EC2 条数"),
    "工具类里还用 2 的": (str(len(_t2)), "工具类里 return 码含 2 的"),
    "头里声明的码与代码里 `return` 一致": ("全部一致", "scan 出来的 EC8 条数（应为 0）"),
    "普查表覆盖": (f"{len(ec.TWO_CENSUS)} / {len(ec.TWO_CENSUS)}", "TWO_CENSUS 条数"),
}
for _k, (_want, _how) in _expect.items():
    _got = _tbl.get(_k, "")
    check(f"现状表「{_k}」== {_want}", _got.startswith(_want),
          f"页里写的是「{_got}」，现算是 {_want}（{_how}）")

# `scan` 结果那一行的「0 条」不能只看页里写了 0，要真扫出来是 0
check("现状表「`scan` 结果」说 0 条，实测也是 0 条",
      "0 条 ERROR/WARN" in _tbl.get("`scan` 结果", "") and ec._hard(rows) == 0,
      f"页里「{_tbl.get('`scan` 结果', '')}」，实测 _hard={ec._hard(rows)}")
# 上面「全部一致」配 EC8=0；这里再把 EC2 那行与实测对上（页里写 0，实测也得是 0）
check("现状表说判定类 2 写成输入错 0 条，EC2 实测 0 条", _ec2 == 0 and _ec8 == 0, str((_ec2, _ec8)))

# 参数打错 127/127 的分子必须真等于分母，否则页里那个「/127」是自说自话
check("每个有 argparse 的脚本都带 `_exc.code == 2` 重映射",
      set(_argp) == set(_remap), str(sorted(set(_argp) - set(_remap))))

# 行 5 的分子是实跑出来的，页里必须写明这一点——不写就变成「111 个都退 3」的假承诺
check("现状表写明传目录那一行的分子来自实跑",
      "run" in _tbl.get("判定类传目录退 3 且不喷 Traceback", ""),
      _tbl.get("判定类传目录退 3 且不喷 Traceback", ""))

print("\n== 9. 算不出来的子命令必须退 3 ==")
# 这一节抓的是一种具体形状：`main` 里 `print(render_calc(args))` 之后紧跟 `return 0`，
# 而 `render_calc` 里有 `return "…认不出…"` 这种「返回一句错误文本」的分支。
# 结果是：参数值认不出、算不出任何东西，退出码却是 0——调用方看到的是「算成功了」。
# v5.180.0 实测四个脚本中招（clock_check / dio_cfg_check / modbus_master_check /
# profinet_idev_check），而**同一个脚本的 `check` 路径对同一个坏值退 3**，
# 所以这不是「设计选择不一致」，是同一个文件里两句话打脸。
# 修法是把那句错误文本改成 `raise _BadInput(...)`，由 main 的 try 转成退 3。
# 判据只认「直接写在语句列表里」的形状：修好之后 `print` 在 `try` 里，不会再被这条判据
# 当成问题（真跑一遍四个脚本的坏值是端到端的那一半，在各脚本自己的回归里）。
_ERRISH = re.compile(r"认不出|不在官方|不是 1/|必须是正整数|超过官方|不认识|不合法")
_BAD_SHAPE: list[str] = []
for _p in sorted((ROOT / "scripts").glob("*.py")):
    try:
        _tree = ast.parse(_p.read_text(encoding="utf-8"))
    except SyntaxError:
        continue
    # 哪些函数会「返回一句错误文本」
    _err_fns = set()
    for _fn in [n for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef)]:
        for _n in ast.walk(_fn):
            if (isinstance(_n, ast.Return)
                    and isinstance(_n.value, (ast.Constant, ast.JoinedStr))
                    and _ERRISH.search(ast.unparse(_n.value))):
                _err_fns.add(_fn.name)
    if not _err_fns:
        continue
    # main 里所有语句列表（含 if/try 里嵌套的）逐对看：print(错误函数) 紧跟 return 0
    for _fn in [n for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef) and n.name == "main"]:
        for _node in ast.walk(_fn):
            _body = getattr(_node, "body", None)
            if not isinstance(_body, list):
                continue
            for _i, _st in enumerate(_body):
                if not (isinstance(_st, ast.Expr) and isinstance(_st.value, ast.Call)):
                    continue
                _call = _st.value
                if getattr(_call.func, "id", "") != "print" or not _call.args:
                    continue
                _a0 = _call.args[0]
                if not (isinstance(_a0, ast.Call) and getattr(_a0.func, "id", "") in _err_fns):
                    continue
                _nxt = _body[_i + 1] if _i + 1 < len(_body) else None
                if (isinstance(_nxt, ast.Return) and isinstance(_nxt.value, ast.Constant)
                        and _nxt.value.value == 0):
                    _BAD_SHAPE.append(f"{_p.name}:{_st.lineno}")

check("没有「打印一句认不出、然后 return 0」的分支", not _BAD_SHAPE, str(_BAD_SHAPE))

# 判据本身得能红：拿一段合成的旧形状源码喂进去，必须抓到
_OLD_SHAPE = (
    "def render_calc(args):\n"
    "    if not args.x:\n"
    "        return '容差认不出：bad'\n"
    "    return 'ok'\n"
    "\n\n"
    "def main(argv=None):\n"
    "    if args.cmd == 'calc':\n"
    "        print(render_calc(args))\n"
    "        return 0\n"
    "    return 0\n"
)


def _shape_hits(src: str) -> list[str]:
    """把上面那段扫描逻辑抽出来，好拿合成源码验它能红。"""
    t = ast.parse(src)
    err = set()
    for fn in [n for n in ast.walk(t) if isinstance(n, ast.FunctionDef)]:
        for n in ast.walk(fn):
            if (isinstance(n, ast.Return) and isinstance(n.value, (ast.Constant, ast.JoinedStr))
                    and _ERRISH.search(ast.unparse(n.value))):
                err.add(fn.name)
    if not err:
        return []
    hits = []
    for fn in [n for n in ast.walk(t) if isinstance(n, ast.FunctionDef) and n.name == "main"]:
        for node in ast.walk(fn):
            body = getattr(node, "body", None)
            if not isinstance(body, list):
                continue
            for i, st in enumerate(body):
                if not (isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)):
                    continue
                c = st.value
                if getattr(c.func, "id", "") != "print" or not c.args:
                    continue
                a0 = c.args[0]
                if not (isinstance(a0, ast.Call) and getattr(a0.func, "id", "") in err):
                    continue
                nxt = body[i + 1] if i + 1 < len(body) else None
                if (isinstance(nxt, ast.Return) and isinstance(nxt.value, ast.Constant)
                        and nxt.value.value == 0):
                    hits.append(f"L{st.lineno}")
    return hits


check("判据能红：旧形状（print 错误文本 + return 0）被抓到", _shape_hits(_OLD_SHAPE) == ["L9"],
      str(_shape_hits(_OLD_SHAPE)))
# 修好之后 print 在 try 里，不该再被抓——否则「改对了还红」会逼人往判据里塞例外
_FIXED_SHAPE = (
    "def render_calc(args):\n"
    "    if not args.x:\n"
    "        raise ValueError('容差认不出：bad')\n"
    "    return 'ok'\n"
    "\n\n"
    "def main(argv=None):\n"
    "    if args.cmd == 'calc':\n"
    "        try:\n"
    "            print(render_calc(args))\n"
    "        except ValueError:\n"
    "            return 3\n"
    "        return 0\n"
)
check("判据不冤枉修好的形状", _shape_hits(_FIXED_SHAPE) == [], str(_shape_hits(_FIXED_SHAPE)))


# ---- 9.2 「修一半」比不修更坏：同一个函数里两种报错出口 ----
# 上面那条判据只在 `print` 直接写在语句列表里时才成立。把 main 包进 `try` 之后，
# 就算函数里还留着 `return "…认不出…"`，那条判据也看不见了——而调用方照样看到退 0。
# v5.180.0 注入实验证实了这一点：把 clock_check 的一行 `raise` 改回 `return`，
# 169 项全绿。所以补一条不依赖 main 长什么样的判据：
# **同一个函数里既有 `raise` 又有 `return <错误文本>`，说明它有两套报错出口，
# 至少有一套会走到「算成功」那条路上去。**
def _two_exit_hits(src: str) -> list[str]:
    t = ast.parse(src)
    out = []
    for fn in [n for n in ast.walk(t) if isinstance(n, ast.FunctionDef)]:
        raised = False
        ret = []
        for n in ast.walk(fn):
            if isinstance(n, ast.Raise) and n.exc is not None:
                raised = True
            if (isinstance(n, ast.Return) and isinstance(n.value, (ast.Constant, ast.JoinedStr))
                    and _ERRISH.search(ast.unparse(n.value))):
                ret.append(n.lineno)
        if raised and ret:
            out.append(f"{fn.name}:L{ret[0]}")
    return out


_TWO_EXIT: list[str] = []
for _p in sorted((ROOT / "scripts").glob("*.py")):
    try:
        _TWO_EXIT += [f"{_p.name}:{h}" for h in _two_exit_hits(_p.read_text(encoding="utf-8"))]
    except SyntaxError:
        continue
check("没有「同一个函数里既 raise 又 return 错误文本」的分支", not _TWO_EXIT, str(_TWO_EXIT))

_HALF_FIXED = (
    "def render_calc(args):\n"
    "    if not args.x:\n"
    "        return '容差认不出：bad'\n"
    "    if not args.y:\n"
    "        raise ValueError('断电时长认不出：bad')\n"
    "    return 'ok'\n"
)
check("判据能红：修一半（一个分支 raise、另一个还 return）被抓到",
      _two_exit_hits(_HALF_FIXED) == ["render_calc:L3"], str(_two_exit_hits(_HALF_FIXED)))
_ONLY_RAISE = (
    "def render_calc(args):\n"
    "    if not args.x:\n"
    "        raise ValueError('容差认不出：bad')\n"
    "    return 'ok'\n"
)
check("判据不冤枉只 raise 的形状", _two_exit_hits(_ONLY_RAISE) == [], str(_two_exit_hits(_ONLY_RAISE)))
_ONLY_RETURN = (
    "def verdict(raw):\n"
    "    if raw not in TABLE:\n"
    "        return '认不出'\n"
    "    return 'ok'\n"
)
check("判据不冤枉只 return 值字符串的形状（如 verdict）",
      _two_exit_hits(_ONLY_RETURN) == [], str(_two_exit_hits(_ONLY_RETURN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
raise SystemExit(0 if FAIL == 0 else 1)
