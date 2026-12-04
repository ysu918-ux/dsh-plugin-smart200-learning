#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_help_check.py —— 参数的帮助文本齐不齐（纯离线）。

钉七类事：

1. 常量：五条码 HP0~HP4 全部 ERROR、三条豁免、MIN_HELP、台账六列。
2. 取 help：常量 / 没有 / 空白 / f-string 纯字面量 / f-string 带占位符 / help=1。
3. 豁免：--json、-h、--help、action="version"；`_exempt_flags` 认得出来。
4. 判一个脚本：HP1 / HP2 / HP3 / 恰好 4 个字符不报 / 空白当没有 / 语法错 HP0 /
   无字符串参数跳过 / 豁免不计入参数总数 / HP4 五种形状（吞了报、放行不报、
   `startswith("-")` 不报、没有子命令不报、没有补默认子命令的分支不报）。
5. 台账：HP0 五种（工具空、参数空、形态第三类、脚本不存在、参数不存在）、
   豁免参数登记不报、真实缺陷照报、台账过期报 HP0、备注写「原先」不算断言、
   结论对得上但说明空要报。
6. 退出码：map / paths / demo / scan / check 八个分支，参数打错真跑 3 且无 Traceback。
7. 文档与编码：参考页有判据表与来源分级、demo 行数与文档一致、脚本纯 LF、
   参考页 CRLF、不写盘、不联网、声明退出码、带尾部兜底、五条码都被触发过。

跑法：python tests/test_help_check.py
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
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import help_check as hc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "help-text.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "help_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="helpchk_"))
_n = [0]

HEAD = "工具,参数,形态,说明,结论,备注"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def write(text: str, enc: str = "utf-8", suffix: str = ".csv") -> Path:
    p = TMP / f"t{_n[0]}{suffix}"
    _n[0] += 1
    p.write_bytes(text.encode(enc))
    return p


def script(body: str, name: str | None = None) -> Path:
    p = TMP / (name or f"s{_n[0]}.py")
    _n[0] += 1
    p.write_bytes(body.encode("utf-8"))
    return p


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run_main(args: list[str]) -> tuple[int, str]:
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        try:
            rc = hc.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue() + err.getvalue()


def cli(*args: str) -> tuple[int, str]:
    """真跑一次子进程，连兜底与 argparse 的重映射一起验。"""
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "help_check.py"), *args],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def judge(tool: str, flag: str, form: str = "选项", said: str = "有说明",
          verdict: str = "对得上", note: str = "", idx: int = 1) -> list[tuple[str, str]]:
    out = hc._judge({"工具": tool, "参数": flag, "形态": form, "说明": said,
                     "结论": verdict, "备注": note}, idx)
    for c, _ in out:
        SEEN.add(c)
    return out


def judge_here(body: str, tool: str, flag: str, form: str = "选项",
               said: str = "有说明", verdict: str = "对得上",
               note: str = "") -> list[tuple[str, str]]:
    """临时把 HERE 指到临时目录，好造一个真有缺陷的脚本。"""
    old = hc.HERE
    hc.HERE = TMP
    try:
        script(body, tool)
        return judge(tool, flag, form, said, verdict, note)
    finally:
        hc.HERE = old


# ---------------------------------------------------------------- 1. 常量

print("== 1. 常量 ==")
check("五条码 HP0–HP4",
      hc.CHECK_CODES == ("HP0", "HP1", "HP2", "HP3", "HP4"),
      str(hc.CHECK_CODES))
check("五条码都是 ERROR", all(hc.SEVERITY[c] == "ERROR" for c in hc.CHECK_CODES),
      str(hc.SEVERITY))
check("三条豁免：--json / -h / --help",
      set(hc.EXEMPT) == {"--json", "-h", "--help"}, str(hc.EXEMPT))
check("MIN_HELP 是 4", hc.MIN_HELP == 4, str(hc.MIN_HELP))
check("台账六列", hc.CSV_HEADER == HEAD, hc.CSV_HEADER)
check("五条码都有说明", all(hc._CODE_DESC.get(c) for c in hc.CHECK_CODES))
check("_CODE_DESC 不多不少", set(hc._CODE_DESC) == set(hc.CHECK_CODES))

# ---------------------------------------------------------------- 2. 取 help

print("\n== 2. 取 help ==")


def help_of(arg: str) -> str:
    p = script("import argparse\nap = argparse.ArgumentParser()\n"
               f"ap.add_argument({arg})\n")
    items = hc.scan_script(p)
    return items[0]["help"] if items else "（没有这一条）"


check("常量 help 直接取", help_of('"--a", help="说明文字"') == "说明文字")
check("没有 help 是空串", help_of('"--a"') == "")
check("空白 help 是空串", help_of('"--a", help="   "').strip() == "")
check("help=1 当没有", help_of('"--a", help=1') == "")
# 空白 help 要按「没写」算（HP1/HP2），不能按「太短」算（HP3）——两者文案不同
_ws = script('import argparse\nap = argparse.ArgumentParser()\n'
            'ap.add_argument("csv", help="   ")\n')
check("空白 help 算没写而不是太短", hc.scan_script(_ws)[0]["code"] == "HP1",
      str(hc.scan_script(_ws)[0]))
check("f-string 纯字面量取得到",
      help_of('"--a", help=f"固定文案"') == "固定文案")
check("f-string 带占位符算有内容",
      len(help_of('"--a", help=f"默认 {1}"')) >= hc.MIN_HELP,
      help_of('"--a", help=f"默认 {1}"'))
check("f-string 只有占位符也算有内容",
      len(help_of('"--a", help=f"{1}"')) >= hc.MIN_HELP)

check("action=version 认得", hc._is_version_action(
    __import__("ast").parse('f(x, action="version")').body[0].value))
check("action=store_true 不是 version", not hc._is_version_action(
    __import__("ast").parse('f(x, action="store_true")').body[0].value))
check("没有 action 不是 version", not hc._is_version_action(
    __import__("ast").parse("f(x)").body[0].value))

# ---------------------------------------------------------------- 3. 豁免

print("\n== 3. 豁免 ==")

_BODY = '''import argparse
ap = argparse.ArgumentParser()
ap.add_argument("csv")
ap.add_argument("--v-size")
ap.add_argument("--fw", help="fw")
ap.add_argument("--json", action="store_true")
ap.add_argument("-h", "--help", action="help")
ap.add_argument("--version", action="version", version="t 1")
ap.add_argument("--cpu", help="CPU 型号，如 SR40 / ST60")
'''
_p = script(_BODY)
_items = hc.scan_script(_p)
_flags = [x["flag"] for x in _items]
check("--json 豁免", "--json" not in _flags, str(_flags))
check("--version 豁免", "--version" not in _flags, str(_flags))
check("--help 豁免", "--help" not in _flags, str(_flags))
check("豁免的不算进参数总数", len(_items) == 4, str(_flags))
check("--json 那一条压根没进来",
      all(x["flag"] != "--json" for x in _items))

_ex = hc._exempt_flags(_p)
check("_exempt_flags 认得 --json", "--json" in _ex, str(_ex))
check("_exempt_flags 认得 --version", "--version" in _ex, str(_ex))
check("_exempt_flags 不把 --v-size 当豁免", "--v-size" not in _ex, str(_ex))
check("_exempt_flags 语法错返回空集",
      hc._exempt_flags(script("def f(:\n")) == set())

# ---------------------------------------------------------------- 4. 判一个脚本

print("\n== 4. 判一个脚本 ==")
_by = {x["flag"]: x for x in _items}
check("HP1 位置参数没 help", _by["csv"]["code"] == "HP1", _by["csv"]["code"])
check("HP1 文案讲「该传什么格式」", "格式" in _by["csv"]["msg"], _by["csv"]["msg"])
check("HP2 选项没 help", _by["--v-size"]["code"] == "HP2", _by["--v-size"]["code"])
check("HP2 文案讲「取值范围」", "范围" in _by["--v-size"]["msg"], _by["--v-size"]["msg"])
check("HP3 help 只有两个字符", _by["--fw"]["code"] == "HP3", _by["--fw"]["code"])
check("HP3 文案把原文引出来", "fw" in _by["--fw"]["msg"], _by["--fw"]["msg"])
check("够长的不报", _by["--cpu"]["code"] == "", _by["--cpu"]["code"])
check("位置参数的形态是「位置」", _by["csv"]["form"] == "位置", _by["csv"]["form"])
check("选项的形态是「选项」", _by["--v-size"]["form"] == "选项", _by["--v-size"]["form"])

_len = {x["flag"]: x for x in hc.scan_script(script(
    'import argparse\nap = argparse.ArgumentParser()\n'
    'ap.add_argument("--a", help="abcd")\nap.add_argument("--b", help="abc")\n'))}
check("恰好 4 个字符不报", _len["--a"]["code"] == "", _len["--a"]["code"])
check("3 个字符报 HP3", _len["--b"]["code"] == "HP3", _len["--b"]["code"])
check("4 个字符是阈值下沿（3 报、4 不报）",
      _len["--a"]["code"] == "" and _len["--b"]["code"] == "HP3")

_bad = hc.scan_script(script("def f(:\n"))
check("语法错报 HP0", _bad and _bad[0]["code"] == "HP0", str(_bad))
check("语法错带原因", _bad and "语法错" in _bad[0]["msg"], str(_bad))

_nostr = hc.scan_script(script(
    "import argparse\nap = argparse.ArgumentParser()\n"
    "args = ('--x',)\nap.add_argument(*args)\n"))
check("没有字符串参数就跳过", _nostr == [], str(_nostr))

_nonadd = hc.scan_script(script("foo.add_parser('x')\nbar.do_something(1)\n"))
check("不是 add_argument 的调用不理", _nonadd == [], str(_nonadd))

# HP4：有子命令、又有「补默认子命令」的分支，而这一支没放行 help
_HP4_HEAD = ('import argparse, sys\n'
             'def main(raw):\n')
_HP4_TAIL = ('    ap = argparse.ArgumentParser()\n'
             '    sub = ap.add_subparsers(dest="cmd", required=True)\n'
             '    sub.add_parser("map")\n'
             '    sub.add_parser("check")\n'
             '    return ap.parse_args(raw)\n')


def hp4_of(guard: str, tail: str = _HP4_TAIL) -> list[str]:
    return [x["code"] for x in hc.scan_script(script(_HP4_HEAD + guard + tail))]


_SWALLOW = ('    if not raw or raw[0] not in ("map", "check"):\n'
            '        raw = ["check"] + raw\n')
_ALLOW = ('    if not raw or (raw[0] not in ("map", "check")\n'
          '                   and raw[0] not in ("-h", "--help")):\n'
          '        raw = ["check"] + raw\n')
_STARTS = ('    if not raw or (raw[0] not in ("map", "check")\n'
           '                   and not raw[0].startswith("-")):\n'
           '        raw = ["check"] + raw\n')

check("HP4：补默认子命令吞了 help 要报", hp4_of(_SWALLOW) == ["HP4"], str(hp4_of(_SWALLOW)))
SEEN.update(hp4_of(_SWALLOW))   # 第 9 节「五条码都被触发过」按这一份算
check("HP4：放行 -h/--help 不报", hp4_of(_ALLOW) == [], str(hp4_of(_ALLOW)))
check("HP4：startswith(\"-\") 一律算放行（判不准时不动人）",
      hp4_of(_STARTS) == [], str(hp4_of(_STARTS)))
check("HP4：没有子命令不报",
      hp4_of(_SWALLOW, tail='    return 0\n') == [],
      str(hp4_of(_SWALLOW, tail='    return 0\n')))
check("HP4：有子命令但没有补默认子命令的分支，不报",
      hp4_of('    raw = list(raw)\n') == [], str(hp4_of('    raw = list(raw)\n')))
check("HP4 的 flag 与形态都空着（它不是参数级的）",
      hc.scan_script(script(_HP4_HEAD + _SWALLOW + _HP4_TAIL))[0]["flag"] == ""
      and hc.scan_script(script(_HP4_HEAD + _SWALLOW + _HP4_TAIL))[0]["form"] == "")

# ---------------------------------------------------------------- 5. 本包自检

print("\n== 5. 本包自检 ==")
_stats, _rows = hc.scan_dir(ROOT / "scripts")
_n_py = len(list((ROOT / "scripts").glob("*.py")))
check("扫的脚本数与目录一致", _stats["files"] == _n_py, str(_stats))
check("本包 0 条问题", hc._hard(_rows) == 0, str(hc._hard(_rows)))
check("位置 + 选项 = 参数总数",
      _stats["pos"] + _stats["opt"] == _stats["args"], str(_stats))
check("参数总数不为零", _stats["args"] > 100, str(_stats["args"]))
check("位置参数与选项都不为零",
      _stats["pos"] > 0 and _stats["opt"] > 0, str(_stats))
check("本包 scan 文本说「没发现问题」", "没发现问题" in hc._scan_text(_stats, _rows))

# HP4 修完不能只信静态判据：真跑一次 --help，看 `{a,b,c}` 印没印出来。
# 这一条是 5.186.0 的由来——三个脚本的 `--help` 一直只印默认子命令的帮助。
for _name, _subs in (("symbol_audit.py", ("map", "codes", "check")),
                     ("xref_audit.py", ("map", "check")),
                     ("online_diag.py", ("map", "probe"))):
    _h = subprocess.run([sys.executable, str(ROOT / "scripts" / _name), "--help"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    _want = "{" + ",".join(_subs) + "}"
    check(f"{_name} 的 --help 印出 {_want}",
          _h.returncode == 0 and _want in (_h.stdout or ""),
          (_h.stdout or "")[:90])

# 位置与选项的条数必须不一样，否则「两个数互换」这种变异杀不掉
_dir_mix = TMP / "dir_mix"
_dir_mix.mkdir(exist_ok=True)
(_dir_mix / "m.py").write_bytes(
    ('import argparse\nap = argparse.ArgumentParser()\n'
     'ap.add_argument("csv")\nap.add_argument("file")\n'
     'ap.add_argument("--v-size")\n').encode("utf-8"))
_dir_defect = TMP / "dir_defect"
_dir_defect.mkdir(exist_ok=True)
(_dir_defect / "a.py").write_bytes(_BODY.encode("utf-8"))
_s2, _r2 = hc.scan_dir(_dir_defect)
check("目录里有一个有缺陷的脚本", _s2["files"] == 1 and hc._hard(_r2) == 3, str(_s2))
check("三个码都出现", sorted({x["code"] for x in _r2[0]["findings"]})
      == ["HP1", "HP2", "HP3"], str([x["code"] for x in _r2[0]["findings"]]))
for _x in _r2[0]["findings"]:
    SEEN.add(_x["code"])
_s3, _r3 = hc.scan_dir(_dir_mix)
check("两处位置 + 一处选项", hc._hard(_r3) == 3, str(_s3))
_mix_txt = hc._scan_text(_s3, _r3)
check("scan 文本里位置与选项分开数",
      "位置参数 2" in _mix_txt and "选项 1" in _mix_txt, _mix_txt)

# ---------------------------------------------------------------- 6. 台账

print("\n== 6. 台账 ==")
check("工具空着报 HP0", judge("", "--x")[0][0] == "HP0")
check("参数空着报 HP0", judge("pwm_check.py", "")[0][0] == "HP0")
check("形态第三类报 HP0",
      judge("pwm_check.py", "--period", "第三类")[0][0] == "HP0")
check("形态报错时不再往下判",
      len(judge("nope.py", "--x", "第三类")) == 1)
check("脚本不存在报 HP0",
      judge("nope.py", "--x")[0][0] == "HP0", str(judge("nope.py", "--x")))
check("参数不存在报 HP0",
      judge("pwm_check.py", "--vsize")[0][0] == "HP0", str(judge("pwm_check.py", "--vsize")))
check("豁免参数登记不报", judge("clock_check.py", "--json", "选项", "") == [],
      str(judge("clock_check.py", "--json", "选项", "")))
check("干净行不报", judge("pwm_check.py", "--period", "选项", "周期，如 1000us") == [])
check("结论对得上但说明空要报",
      judge("pwm_check.py", "--period", "选项", "")[0][0] == "HP0")
check("台账说对不上、实际写清了要报",
      judge("pwm_check.py", "--period", "选项", "周期", "对不上", "HP2 早补好了")[0][0] == "HP0",
      str(judge("pwm_check.py", "--period", "选项", "周期", "对不上", "HP2 早补好了")))
check("过期台账的文案点明「过期」",
      "过期" in judge("pwm_check.py", "--period", "选项", "周期", "对不上",
                      "HP2 早补好了")[0][1])
check("备注写「原先是 HP2」不算断言",
      judge("pwm_check.py", "--period", "选项", "周期", "对不上",
            "原先是 HP2，这一版补齐了") == [])
check("备注不以码开头也不核",
      judge("pwm_check.py", "--period", "选项", "周期", "对不上", "help 不够具体") == [])
check("真实缺陷照报 HP2",
      judge_here('import argparse\nap = argparse.ArgumentParser()\n'
                 'ap.add_argument("--a")\n', "t_def.py", "--a")[0][0] == "HP2",
      str(judge_here('import argparse\nap = argparse.ArgumentParser()\n'
                     'ap.add_argument("--a")\n', "t_def.py", "--a")))
check("真实缺陷照报 HP3",
      judge_here('import argparse\nap = argparse.ArgumentParser()\n'
                 'ap.add_argument("--a", help="ab")\n', "t_def.py", "--a")[0][0] == "HP3")
check("真实缺陷照报 HP1",
      judge_here('import argparse\nap = argparse.ArgumentParser()\n'
                 'ap.add_argument("csv")\n', "t_def.py", "csv", "位置")[0][0] == "HP1")
check("真实缺陷 + 结论写对得上，仍按缺陷报",
      judge_here('import argparse\nap = argparse.ArgumentParser()\n'
                 'ap.add_argument("--a")\n', "t_def.py", "--a",
                 said="", verdict="对得上")[0][0] == "HP2")

# ---------------------------------------------------------------- 7. 读表

print("\n== 7. 读表 ==")


def read_csv(rows, head: str = HEAD, enc: str = "utf-8"):
    p = write(csv_of(rows, head), enc)
    return hc.check_csv(p)


_st, _f, _b = read_csv([
    ("pwm_check.py", "--period", "选项", "周期", "对得上", ""),
    ("pwm_check.py", "csv", "位置", "CSV 文件路径", "对得上", ""),
    ("nope.py", "--x", "选项", "有说明", "对不上", "HP0 没有这个工具"),
])
check("行数对", _st["rows"] == 3, str(_st))
check("位置行数对", _st["pos"] == 1, str(_st))
check("选项行数对", _st["opt"] == 2, str(_st))
check("findings 只报有问题的行", len(_f) == 1, str(_f))
check("findings 带 code 与 severity",
      all({"code", "severity", "msg"} <= set(x) for x in _f), str(_f))
check("没有 blind", _b == [], str(_b))

_unsure = read_csv([("pwm_check.py", "--period", "选项", "周期", "不确定", "help 不够具体")])
check("结论不确定进 blind", len(_unsure[2]) == 1, str(_unsure[2]))
check("不确定不报 finding", _unsure[1] == [], str(_unsure[1]))

check("gbk 能读", read_csv([("pwm_check.py", "--period", "选项", "周期", "对得上", "")],
                           enc="gbk")[0]["rows"] == 1)
check("带 BOM 能读", hc.check_csv(
    write("\ufeff" + csv_of([("pwm_check.py", "--period", "选项", "周期", "对得上", "")])))[0]["rows"] == 1)


def input_err(rows, head: str = HEAD, enc: str = "utf-8") -> str:
    p = write(csv_of(rows, head), enc)
    try:
        hc.check_csv(p)
    except hc._InputError as exc:
        return str(exc)
    return "（没抛 _InputError）"


check("表头缺列抛 _InputError", "表头缺列" in input_err([("a", "b", "c")], head="工具,参数"),
      input_err([("a", "b", "c")], head="工具,参数"))
check("空文件抛 _InputError", "一行有效数据" in input_err([]), input_err([]))
check("只有表头也抛 _InputError", "一行有效数据" in input_err([], head=HEAD),
      input_err([], head=HEAD))
_p_bad_enc = TMP / "bad_enc.csv"
_p_bad_enc.write_bytes(b"\xff\xff\xff\xff")
try:
    hc.check_csv(_p_bad_enc)
    _enc_msg = "（没抛 _InputError）"
except hc._InputError as exc:
    _enc_msg = str(exc)
check("UTF-16 之外读不出来的也报 3", "读不出来" in _enc_msg, _enc_msg)

# ---------------------------------------------------------------- 8. 退出码

print("\n== 8. 退出码 ==")
check("map 退 0", cli("map")[0] == 0)
check("map 印五条码", all(c in cli("map")[1] for c in hc.CHECK_CODES))
check("map 印三条豁免", "`--json`" in cli("map")[1] and "action=" in cli("map")[1])
check("paths 退 0", cli("paths")[0] == 0)
check("paths 讲「没有测试能抓到」", "没有测试能抓到" in cli("paths")[1])

_rc, _out = cli("demo")
_demo_rows = [x for x in _out.strip().split("\n")[1:] if x.strip()]
check("demo 退 0", _rc == 0, str(_rc))
check("demo 六行样本", len(_demo_rows) == 6, str(len(_demo_rows)))
check("demo 表头是六列", _out.strip().split("\n")[0] == HEAD, _out.split("\n")[0])

_p_demo = write(_out)
_rc, _out2 = cli("check", str(_p_demo))
check("demo 能被自己读回", _rc == 1 and "问题 2 条" in _out2, f"{_rc} {_out2}")
check("demo 里的两条 HP0 都被报出来", _out2.count("HP0") == 2, _out2)

check("无子命令退 3", cli()[0] == 3)
_rc, _out = cli("--nope")
check("参数打错退 3", _rc == 3, str(_rc))
check("参数打错不喷 Traceback", "Traceback" not in _out, _out[:200])

check("scan --dir 不存在退 3", cli("scan", "--dir", str(TMP / "nope"))[0] == 3)
check("scan 本包退 0", cli("scan")[0] == 0, str(cli("scan")[0]))
check("scan 本包说「没发现问题」", "没发现问题" in cli("scan")[1])
_rc, _out = cli("scan", "--dir", str(_dir_defect))
check("scan 有缺陷退 1", _rc == 1, str(_rc))
check("scan 文本按码分列",
      "位置参数 1" in _out and "选项 1" in _out and "太短 1" in _out, _out)
_rc, _out = cli("scan", "--dir", str(_dir_defect), "--json")
check("scan --json 退 1", _rc == 1, str(_rc))
_j = json.loads(_out)
check("scan --json 有 stats / rows / boundary",
      {"stats", "rows", "boundary"} <= set(_j), str(list(_j)))
check("scan --json 的 boundary 就是模块里那份", _j["boundary"] == hc.BOUNDARY)
check("scan --json 的 stats 五个键",
      set(_j["stats"]) == {"files", "args", "pos", "opt", "findings"}, str(_j["stats"]))

check("check 文件不存在退 3", cli("check", str(TMP / "nope.csv"))[0] == 3)
check("check 传目录退 3", cli("check", str(TMP))[0] == 3)
_p_hdr = write("a,b,c\n1,2,3\n")
_rc, _out = cli("check", str(_p_hdr))
check("check 表头缺列退 3", _rc == 3, str(_rc))
check("表头缺列说清是哪几列", "表头缺列" in _out and "工具" in _out, _out)
check("表头缺列不喷 Traceback", "Traceback" not in _out, _out[:200])
check("check 空文件退 3", cli("check", str(write("")))[0] == 3)
check("check 只有表头退 3", cli("check", str(write(HEAD + "\n")))[0] == 3)

_p_clean = write(csv_of([("pwm_check.py", "--period", "选项", "周期", "对得上", "")]))
check("check 干净表退 0", cli("check", str(_p_clean))[0] == 0, str(cli("check", str(_p_clean))[0]))
_p_dirty = write(csv_of([("nope.py", "--x", "选项", "有", "对不上", "HP0 没有")]))
check("check 有问题退 1", cli("check", str(_p_dirty))[0] == 1)
_p_unsure = write(csv_of([("pwm_check.py", "--period", "选项", "周期", "不确定", "说不清")]))
check("check 只有不确定退 2", cli("check", str(_p_unsure))[0] == 2)
_rc, _out = cli("check", str(_p_unsure))
check("退 2 明写「不是通过」", "不是通过" in _out, _out)

_rc, _out = cli("check", str(_p_dirty), "--json")
check("check --json 退 1", _rc == 1, str(_rc))
_j = json.loads(_out)
check("check --json 四个键",
      {"stats", "findings", "blind", "boundary"} <= set(_j), str(list(_j)))
check("check --json 的 boundary 就是模块里那份", _j["boundary"] == hc.BOUNDARY)
check("check --json 的 findings 带 severity",
      all(x["severity"] == "ERROR" for x in _j["findings"]), str(_j["findings"]))

# ---------------------------------------------------------------- 9. 文档与编码

print("\n== 9. 文档与编码 ==")
check("参考页有五条码表", all(f"| {c} |" in DOC for c in hc.CHECK_CODES))
check("参考页有三条豁免", "`--json`" in DOC and 'action="version"' in DOC)
check("参考页讲为什么单做这一层", "## 一、为什么单做这一层" in DOC)
check("参考页讲 f-string 假阳性", "假阳性" in DOC and "f-string" in DOC)
check("参考页讲台账过期", "过期" in DOC)
check("参考页讲为什么不进门禁", "## 七、为什么不进 `package_check.py`" in DOC)
check("参考页有分工表", "## 八、与相邻工具分工" in DOC)
check("参考页有「不判什么」", "## 九、不判什么" in DOC)
check("参考页有来源分级", "`observed`" in DOC and "`inferred`" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0, str(SRCB.count(b"\r\n")))
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本带尾部兜底", "except SystemExit as _exc" in SRC)
check("脚本写清本工具做什么", "参数的帮助文本齐不齐" in SRC)
check("五条码都被触发过", set(hc.CHECK_CODES) <= SEEN,
      str(sorted(set(hc.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
