#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_json_contract_check.py —— `--json` 最小契约核对（纯离线）。

钉九类事：

1. 常量：六条码 JC0~JC5 连续、全 ERROR、三档级别、三个人话键、台账表头五列。
2. 判输出：JC5 三种（一个字没有 / 开头不是 JSON / JSON 截断）、JC0 顶层不是对象、
   JC1 两种（没 findings、findings 不是列表）、JC2 两种（条目不是对象、没 code）、
   JC3（severity 缺 / 写成 warning）、JC4、干净返回空、空 findings 也算干净。
3. 判台账行：JC0 四种（工具空、工具不存在、示例_ 豁免、正常）、JC1、JC2、JC3、
   JC4、条目键空着不判。
4. 归一：位置按 where→row→subject、人话按 msg→text→hint、全缺留空、跳过非对象。
5. 分段：单段、两段（# 组态.csv / # 使用点.csv）、只有空行。
6. demo → check：十行五问题、覆盖 JC0~JC4、退出码 1。
7. 输入错：文件不存在 3、传目录 3、缺列 3、空文件 3、坏编码 3、无子命令 3、
   参数打错真跑 3 且无 Traceback。
8. scan --only：三个已修好的工具退 0、io_map 多段 demo 也能喂、包外名字不算。
9. 文档与编码：参考页 CRLF、脚本纯 LF、参考页有 22 种顶层键与 6 种条目表、
   六条码表、分工节、来源分级；map / paths 的终端输出不含 markdown 粗体。

跑法：python tests/test_json_contract_check.py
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
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import json_contract_check as jc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "json-contract.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "json_contract_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="jcc_"))
_n = [0]

HEAD = jc.CSV_HEADER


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


def write_raw(data: bytes) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_bytes(data)
    return p


def shape(tool="pwm_check.py", top="blind;findings", item="code;severity;text",
          verdict="对得上", note=""):
    return (tool, top, item, verdict, note)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def codes_of(rows) -> list[str]:
    out = []
    for r in rows:
        for c, _ in jc.judge_row(dict(zip(HEAD.split(","), r))):
            SEEN.add(c)
            out.append(c)
    return out


def codes_of_out(doc: str) -> list[str]:
    got = jc.judge_output("x_check.py", doc)
    for f in got:
        SEEN.add(f["code"])
    return [f["code"] for f in got]


def run_main(args: list[str]) -> tuple[int, str]:
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        try:
            rc = jc.main(args)
        except SystemExit as e:
            rc = int(e.code or 0)
    return rc, buf.getvalue() + err.getvalue()


def check_file(rows, head: str = HEAD, enc: str = "utf-8") -> tuple[int, str]:
    p = write(csv_of(rows, head), enc)
    return run_main(["check", str(p)])


def cli(*args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "json_contract_check.py"),
                        *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ---------------------------------------------------------------- 1 常量
print("== 1 常量 ==")
check("七条码", len(jc.CHECK_CODES) == 7 and jc.CHECK_CODES[0] == "JC0"
      and jc.CHECK_CODES[-1] == "JC6")
check("码号连续", jc.CHECK_CODES == tuple(f"JC{i}" for i in range(7)))
check("七条全是 ERROR", all(jc.SEVERITY[c] == "ERROR" for c in jc.CHECK_CODES))
check("三档级别", jc.LEVELS == ("ERROR", "WARN", "INFO"))
check("三个人话键", jc.MIN_TEXT_KEYS == ("msg", "text", "hint"))
check("台账表头五列", HEAD.split(",") == ["工具", "顶层键", "条目键", "结论", "备注"])
check("每条码都有说明", all(c in jc._CODE_DESC for c in jc.CHECK_CODES))
check("_FEED 只登记 io_map", list(jc._FEED) == ["io_map"]
      and jc._FEED["io_map"] == ["--used"])
check("级别排序表三档", sorted(jc.SEVERITY_ORDER) == ["ERROR", "INFO", "WARN"])

# 子命令不能靠字面量认：modbus_map 是 for 循环注册的
check("modbus_map 认得 check", "check" in jc.subcommands(ROOT / "scripts" / "modbus_map.py"))
check("modbus_map 三个子命令",
      jc.subcommands(ROOT / "scripts" / "modbus_map.py") == {"map", "check", "demo"})
check("pwm_check 五个子命令",
      {"map", "demo", "check", "calc", "paths"}
      <= jc.subcommands(ROOT / "scripts" / "pwm_check.py"))
check("lint 没有子命令", jc.subcommands(ROOT / "scripts" / "lint.py") == set())
check("源码字面量确实搜不到 modbus_map",
      'add_parser("check"' not in (ROOT / "scripts" / "modbus_map.py").read_text(
          encoding="utf-8"))

# ---------------------------------------------------------------- 2 判输出
print("== 2 判输出 ==")
check("空输出是 JC5", codes_of_out("") == ["JC5"])
check("开头不是 JSON 是 JC5", codes_of_out("组态表里没有一行填了位置\n") == ["JC5"])
check("JSON 截断是 JC5", codes_of_out('{"findings": [') == ["JC5"])
check("顶层是列表是 JC0", codes_of_out("[1, 2]") == ["JC0"])
check("没 findings 是 JC1", codes_of_out('{"rows": []}') == ["JC1"])
check("findings 不是列表是 JC1", codes_of_out('{"findings": {"a": 1}}') == ["JC1"])
check("条目不是对象算 JC2", codes_of_out('{"findings": ["x"]}') == ["JC2"])
check("条目没 code 是 JC2",
      codes_of_out('{"findings": [{"severity": "WARN", "msg": "x"}]}') == ["JC2"])
check("缺 severity 是 JC3",
      codes_of_out('{"findings": [{"code": "P1", "msg": "x"}]}') == ["JC3"])
check("severity 写成 warning 是 JC3",
      codes_of_out('{"findings": [{"code": "P1", "severity": "warning", '
                   '"msg": "x"}]}') == ["JC3"])
check("没有人话是 JC4",
      codes_of_out('{"findings": [{"code": "P1", "severity": "WARN"}]}') == ["JC4"])
check("人话是空串也算没有",
      codes_of_out('{"findings": [{"code": "P1", "severity": "WARN", "msg": "  "}]}')
      == ["JC4"])
check("text 也算人话",
      codes_of_out('{"findings": [{"code": "P1", "severity": "WARN", "text": "x"}]}')
      == [])
check("hint 也算人话",
      codes_of_out('{"findings": [{"code": "P1", "severity": "INFO", "hint": "x"}]}')
      == [])
check("干净返回空",
      codes_of_out('{"findings": [{"code": "P1", "severity": "WARN", "msg": "x"}]}')
      == [])
check("findings 空数组也算干净", codes_of_out('{"findings": []}') == [])
check("一个工具能同时报三条",
      codes_of_out('{"findings": [{"severity": "warn"}]}') == ["JC2", "JC3", "JC4"])
check("多条同病只报一次",
      codes_of_out('{"findings": [{"code": "P1", "msg": "a"}, '
                   '{"code": "P2", "msg": "b"}]}') == ["JC3"])
check("报错带工具名", jc.judge_output("x_check.py", "")[0]["tool"] == "x_check.py")
check("报错带级别", jc.judge_output("x_check.py", "")[0]["severity"] == "ERROR")
check("JC5 里写清退出码", "退 4" in jc.judge_output("x", "", 4)[0]["msg"])
check("空输出说清是空的", "一个字都没输出" in jc.judge_output("x", "")[0]["msg"])

# JC6 只在真跑（scan）时判：要退出码
check("退 2 没 blind 是 JC6",
      [f["code"] for f in jc.judge_output("x", '{"findings": []}', 2)] == ["JC6"])
SEEN.add("JC6")
check("退 2 blind 空也是 JC6",
      [f["code"] for f in jc.judge_output("x", '{"findings": [], "blind": []}', 2)]
      == ["JC6"])
check("退 2 blind 有空白条目也是 JC6",
      [f["code"] for f in jc.judge_output("x", '{"findings": [], "blind": ["  "]}', 2)]
      == ["JC6"])
check("退 2 blind 不是列表也是 JC6",
      [f["code"] for f in jc.judge_output("x", '{"findings": [], "blind": "x"}', 2)]
      == ["JC6"])
check("退 2 有 blind 就不报",
      [f["code"] for f in jc.judge_output(
          "x", '{"findings": [], "blind": ["没给 V 区大小"]}', 2)] == [])
check("退 1 没 blind 不报（不是判不了，不要求）",
      [f["code"] for f in jc.judge_output("x", '{"findings": []}', 1)] == [])
check("退 0 没 blind 也不报",
      [f["code"] for f in jc.judge_output("x", '{"findings": []}', 0)] == [])
check("JC6 说清是哪种缺法",
      "blind 是空的" in jc.judge_output("x", '{"findings": [], "blind": []}', 2)[0]["msg"])

# ---------------------------------------------------------------- 3 判台账行
print("== 3 判台账行 ==")
check("工具空着是 JC0", codes_of([shape(tool="")]) == ["JC0"])
check("工具不存在是 JC0", codes_of([shape(tool="nope_check.py")]) == ["JC0"])
check("示例_ 豁免不核文件",
      codes_of([shape(tool="示例_没code.py", item="severity;msg")]) == ["JC2"])
check("顶层没 findings 是 JC1",
      codes_of([shape(top="blind;rows")]) == ["JC1"])
check("条目没 code 是 JC2",
      codes_of([shape(item="severity;msg")]) == ["JC2"])
check("条目没 severity 是 JC3",
      codes_of([shape(item="code;msg")]) == ["JC3"])
check("条目没人话是 JC4",
      codes_of([shape(item="code;severity")]) == ["JC4"])
check("条目键空着不判", codes_of([shape(top="blind;findings", item="")]) == [])
check("一行能报三条",
      codes_of([shape(item="where")]) == ["JC2", "JC3", "JC4"])
check("对得上的行不报", codes_of([shape()]) == [])
check("真实工具 pwm_check 不报", codes_of([shape(tool="pwm_check.py")]) == [])
check("真实工具 hsc_freq_check 不报",
      codes_of([shape(tool="hsc_freq_check.py", item="code;severity;msg")]) == [])
check("盲行也能被判出来", codes_of([shape(top="findings")]) == [])
check("码前缀只有 JC", all(c.startswith("JC") for c in SEEN))

# ---------------------------------------------------------------- 4 归一
print("== 4 归一 ==")
one = jc.normalize({"code": "P1", "severity": "WARN", "text": "t", "where": "第 2 行"})
check("归一出一行", len(one) == 1)
check("归一取码", one[0]["码"] == "P1")
check("归一取级别", one[0]["级别"] == "WARN")
check("归一取 where", one[0]["位置"] == "第 2 行")
check("归一取 text", one[0]["说明"] == "t")
check("位置退到 row",
      jc.normalize({"code": "P1", "row": 5})[0]["位置"] == "5")
check("位置退到 subject",
      jc.normalize({"code": "P1", "subject": "轴1"})[0]["位置"] == "轴1")
check("where 优先于 subject",
      jc.normalize({"where": "行", "subject": "轴"})[0]["位置"] == "行")
check("人话 msg 优先于 text",
      jc.normalize({"msg": "m", "text": "t"})[0]["说明"] == "m")
check("人话退到 hint",
      jc.normalize({"hint": "h"})[0]["说明"] == "h")
check("全缺留空", jc.normalize({})[0] == {"工具": "", "码": "", "级别": "",
                                          "位置": "", "说明": ""})
check("工具名可传进去",
      jc.normalize({"code": "P1"}, "pwm")[0]["工具"] == "pwm")
check("条目自带 tool 也能取",
      jc.normalize({"code": "P1", "tool": "pwm"})[0]["工具"] == "pwm")
check("normalize_doc 展平",
      len(jc.normalize_doc({"findings": [{"code": "A"}, {"code": "B"}]}, "x")) == 2)
check("normalize_doc 跳过非对象",
      len(jc.normalize_doc({"findings": [{"code": "A"}, "x", None]}, "x")) == 1)
check("normalize_doc 没有 findings 返回空", jc.normalize_doc({}) == [])

# ---------------------------------------------------------------- 5 分段
print("== 5 分段 ==")
check("单段", jc._split_sections("a,b\n1,2\n") == ["a,b\n1,2\n"])
two = "# 组态.csv\n位置,类型\ncpu,CPU\n\n# 使用点.csv\n名称,地址\n启动,I0.0\n"
parts = jc._split_sections(two)
check("两段", len(parts) == 2, str(parts))
check("第一段是组态表", parts[0].startswith("位置,类型"), parts[0])
check("第二段是使用点表", parts[1].startswith("名称,地址"), parts[1])
check("段标题不留在正文", "# 组态.csv" not in parts[0])
check("只有空行返回空", jc._split_sections("\n\n") == [])
args, why = jc.feed_args("io_map", two, TMP)
check("io_map 两段能拼出 --used", why is None and "--used" in args, str(args))
check("io_map 第一段当位置参数", why is None and args[0].endswith("io_map.csv"), str(args))
args, why = jc.feed_args("pwm_check", two, TMP)
check("多段却没登记就判不了", why is not None and "分了 2 段" in why, str(why))
check("判不了时不拼参数", args == [])
args, why = jc.feed_args("io_map", "a,b\n1,2\n", TMP)
check("段数不够也判不了", why is not None and "喂不进" in why, str(why))
args, why = jc.feed_args("pwm_check", "a,b\n1,2\n", TMP)
check("单段没登记也能喂", why is None and len(args) == 1, str(args))

# ---------------------------------------------------------------- 6 demo → check
print("== 6 demo → check ==")
rc, out = run_main(["demo"])
check("demo 退 0", rc == 0)
demo_rows = list(__import__("csv").DictReader(io.StringIO(out)))
check("demo 十行", len(demo_rows) == 10, str(len(demo_rows)))
check("demo 表头五列", list(demo_rows[0]) == HEAD.split(","))
rc2, out2 = check_file([tuple(r.values()) for r in demo_rows])
check("demo 能被自己读回退 1", rc2 == 1, out2)
check("check 报出核了几行", "核对 10 个工具" in out2, out2)
check("demo 报五个问题", "问题 5 条" in out2, out2)
check("demo 覆盖 JC0", "JC0" in out2)
check("demo 覆盖 JC1", "JC1" in out2)
check("demo 覆盖 JC2", "JC2" in out2)
check("demo 覆盖 JC3", "JC3" in out2)
check("demo 覆盖 JC4", "JC4" in out2)
check("demo 不报 JC5", "JC5" not in out2)
check("四行真形状不报", out2.count("示例_") == 4, out2)

# ---------------------------------------------------------------- 7 输入错
print("== 7 输入错 ==")
rc, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", rc == 3, out)
check("文件不存在说清要 .csv", "不是目录" in out, out)
rc, out = run_main(["check", str(TMP)])
check("传目录退 3", rc == 3, out)
rc, out = check_file([shape()], head="工具,顶层键")
check("缺列退 3", rc == 3, out)
check("缺列说清缺什么", "条目键" in out, out)
rc, out = check_file([])
check("空文件退 3", rc == 3, out)
rc, out = run_main(["check", str(write_raw(b"\xff\xfe\xff\xfe"))])
check("坏编码退 3", rc == 3, out)
rc, out = run_main([])
check("无子命令退 3", rc == 3, out)
rc, out = cli("check", "x.csv", "--nope")
check("参数打错真跑退 3", rc == 3, out)
check("参数打错不喷 Traceback", "Traceback" not in out, out)
rc, out = cli("nope")
check("子命令不存在退 3", rc == 3, out)
check("子命令不存在不喷 Traceback", "Traceback" not in out, out)
good = TMP / "good.json"
good.write_text(json.dumps({"findings": [
    {"code": "P1", "severity": "WARN", "msg": "m", "where": "第 2 行"}]},
    ensure_ascii=False), encoding="utf-8")
rc, out = run_main(["normalize", str(good)])
check("normalize 成功退 0", rc == 0, out)
check("normalize 印出表头", "工具,码,级别,位置,说明" in out, out)
check("normalize 印出条目", "P1,WARN,第 2 行,m" in out, out)
rc, out = run_main(["normalize", str(good), "--json"])
check("normalize --json 是数组", out.strip().startswith("["), out[:40])
check("normalize --json 能解析", isinstance(json.loads(out), list))
rc, out = run_main(["normalize", str(TMP / "nope.json")])
check("normalize 文件不存在退 3", rc == 3, out)
rc, out = run_main(["normalize", str(write_raw(b"{bad"))])
check("normalize 坏 JSON 退 3", rc == 3, out)

# ---------------------------------------------------------------- 8 scan
print("== 8 scan ==")
rc, out = run_main(["scan", "--only", "pwm_check.py", "hsc_freq_check.py",
                    "analog_cfg_check.py"])
check("三个已修好的工具退 0", rc == 0, out)
check("三个都合规", "合规 3 个" in out, out)
check("干净时说没发现问题", "没发现问题" in out, out)
rc, out = run_main(["scan", "--only", "io_map.py"])
check("io_map 多段 demo 也能喂", rc == 0, out)
rc, out = run_main(["scan", "--only", "nope_check.py"])
check("包外名字不算", "核对 0 个工具" in out, out)
check("包外名字不报错", rc == 0, out)
# 样本换成 `smart200ctl`：v5.166.0 给 profinet_map 补了 demo，它不再是「没有 demo」的例子。
# **这类测试别拿「某个工具恰好缺什么」当样本**——补上之后测试会红，而红的是测试不是产品。
rc, out = run_main(["scan", "--only", "smart200ctl.py"])
check("没有 demo 的判不了退 2", rc == 2, out)
check("判不了说清是没有 demo", "没有 demo 子命令" in out, out)

# v5.166.0：profinet_map 补了 demo，从「判不了」变成「合规」。
# 这条钉住它——补 demo 的收益是「一道永远退 2 的门禁少一条欠账」，别被人改回去。
rc, out = run_main(["scan", "--only", "profinet_map.py"])
check("profinet_map 有 demo 后合规（不再是判不了）", rc == 0, out)
check("profinet_map 的 check --json 带 boundary（下游才拿得到边界）",
      "boundary" in (ROOT / "scripts" / "profinet_map.py").read_text(encoding="utf-8"))

# ---------------------------------------------------------------- 8.5 并发
print("== 8.5 并发 ==")
# 并发只改「谁先跑」，不改「谁先报」：第一个任务最慢，若按完成顺序收结果会排到最后
_ord = jc._run_all([Path("a"), Path("b"), Path("c")],
                   lambda p: (time.sleep(0.08) if p.name == "a" else None, p.name)[1], 4)
check("_run_all 并发下仍按输入顺序", _ord == ["a", "b", "c"], str(_ord))
check("_run_all jobs=1 也按输入顺序",
      jc._run_all([Path("a"), Path("b")], lambda p: p.name, 1) == ["a", "b"])
check("_run_all 空表不炸", jc._run_all([], lambda p: p.name, 4) == [])

_conc = {"now": 0, "peak": 0}
_lock = threading.Lock()


def _probe(p: Path) -> str:
    with _lock:
        _conc["now"] += 1
        _conc["peak"] = max(_conc["peak"], _conc["now"])
    time.sleep(0.05)
    with _lock:
        _conc["now"] -= 1
    return p.name


jc._run_all([Path(str(i)) for i in range(8)], _probe, 4)
check("jobs>1 真的并发跑", _conc["peak"] > 1, str(_conc["peak"]))
check("默认并发在 1..8 之间", 1 <= jc.DEFAULT_JOBS <= 8, str(jc.DEFAULT_JOBS))

# scan 真的把 jobs 传下去了（不是「参数收了但没用」）：换掉 _one_tool 数并发峰值
_wire = {"now": 0, "peak": 0}
_saved_ot = jc._one_tool


def _fake_ot(p, tmp, timeout):
    with _lock:
        _wire["now"] += 1
        _wire["peak"] = max(_wire["peak"], _wire["now"])
    time.sleep(0.05)
    with _lock:
        _wire["now"] -= 1
    return [], None, True


try:
    jc._one_tool = _fake_ot
    jc.scan(only=["pwm_check.py", "hsc_freq_check.py", "analog_cfg_check.py"], jobs=4)
    check("scan 把 jobs 传到了执行层", _wire["peak"] > 1, str(_wire["peak"]))
    _wire.update(now=0, peak=0)
    jc.scan(only=["pwm_check.py", "hsc_freq_check.py", "analog_cfg_check.py"], jobs=1)
    check("jobs=1 时 scan 真的串行", _wire["peak"] == 1, str(_wire["peak"]))
    _wire.update(now=0, peak=0)
    jc.scan(only=["pwm_check.py", "hsc_freq_check.py", "analog_cfg_check.py"], jobs=0)
    check("jobs=0 走默认并发（不是悄悄退成串行）", _wire["peak"] > 1, str(_wire["peak"]))
finally:
    jc._one_tool = _saved_ot

# 判不了的顺序按脚本名，不按谁先跑完：把排在前面那个工具的 demo 判成挂了，
# 它必须排在 smart200ctl（静态判不了、名字在后）前面
_saved_ot2 = jc._one_tool


def _blind_acq(p, tmp, timeout):
    if p.stem == "acq_reconcile":
        return [], f"{p.stem}：假装 demo 挂了", False
    return _saved_ot2(p, tmp, timeout)


try:
    jc._one_tool = _blind_acq
    _, _b2, _ = jc.scan(only=["acq_reconcile.py", "smart200ctl.py"], jobs=4)
    check("判不了的顺序按脚本名，不按谁先跑完",
          [x.split("：")[0] for x in _b2] == ["acq_reconcile", "smart200ctl"], str(_b2))
finally:
    jc._one_tool = _saved_ot2

# 同一批工具，jobs=1 与 jobs=4 的输出必须逐字节一样
_sub = ["pwm_check.py", "hsc_freq_check.py", "analog_cfg_check.py", "io_map.py"]
_rc1, _out1 = run_main(["scan", "--only", *_sub, "--jobs", "1"])
_rc4, _out4 = run_main(["scan", "--only", *_sub, "--jobs", "4"])
check("jobs=1 与 jobs=4 输出逐字节一致", _out1 == _out4 and _rc1 == _rc4,
      f"rc {_rc1}/{_rc4} out {_out1[:80]!r} vs {_out4[:80]!r}")
check("子集真的核了四个", "核对 4 个工具" in _out1, _out1[:120])

_rcn, _outn = run_main(["scan", "--only", "pwm_check.py", "--jobs", "-1"])
check("--jobs 负数退 3", _rcn == 3, str(_rcn))
check("--jobs 负数不喷 Traceback", "Traceback" not in _outn, _outn[:160])
check("--jobs 负数说清要 ≥0", "≥0" in _outn, _outn[:160])

# ---------------------------------------------------------------- 9 文档与编码
print("== 9 文档与编码 ==")
# 工具数现算：写死过一次（101），加一个带 check 的脚本就过期
_n_tools = sum(1 for _p in (ROOT / "scripts").glob("*.py")
               if "check" in jc.subcommands(_p))
check("参考页写的工具数与目录一致", f"{_n_tools} 个工具" in DOC, str(_n_tools))
check("参考页写 23 种顶层键", "23 种组合" in DOC)
check("参考页写 6 种条目形状", "6 种形状" in DOC)
check("参考页有 52 那行", "| 52 | code / severity / text / where |" in DOC)
check("参考页不写「几个能跑出 JSON」（那个数要真跑才算得出来，会过期）",
      "能真跑出 JSON" not in DOC and "没有 `demo` 子命令" in DOC)
_nodemo = sorted(_p.stem for _p in (ROOT / "scripts").glob("*.py")
                 if "check" in jc.subcommands(_p) and "demo" not in jc.subcommands(_p))
check("参考页的「没 demo」个数是现算的（不钉字面串：钉死过一次 4，实际早就是 5）",
      f"除 {len(_nodemo)} 个没 demo 的外" in DOC,
      f"实际 {len(_nodemo)} 个：{_nodemo}")
check("每个没 demo 的工具名都在页里点到（不是只看有没有「N 个」）",
      all(n in DOC for n in _nodemo),
      str([n for n in _nodemo if n not in DOC]))
check("页里「带 check 且带 --json 的脚本 N 个」== 目录实测",
      f"带 `check` 且带 `--json` 的脚本 **{_n_tools} 个**" in DOC, str(_n_tools))
check("参考页有七条码表", all(f"`{c}`" in DOC for c in jc.CHECK_CODES))
check("参考页有五个子命令", "scan [--only" in DOC and "normalize" in DOC)
check("参考页写 set 崩溃", "set is not JSON serializable" in DOC)
check("参考页有分工节", "## 十二、与 exit-contract / doc-number 的分工" in DOC)
check("参考页有来源分级", "## 十三、来源分级" in DOC)
check("参考页说明不进 package_check", "## 十一、为什么不进打包门禁" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100
      and DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本只往临时目录写", "tempfile.mkdtemp" in SRC
      and "ROOT / \"scripts\"" not in SRC.split("def scan")[1].split("def _")[0])
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本带尾部兜底", "except SystemExit as _exc" in SRC)
check("脚本里没有 markdown 粗体", "**" not in SRC, SRC[SRC.find("**"):][:40])
rc, out = run_main(["map"])
check("map 退 0", rc == 0)
check("map 输出没有 markdown 粗体", "**" not in out)
check("map 写清三条必须有", "三条必须有" in out)
check("map 写清级别三档", "ERROR / WARN / INFO" in out)
check("map 写清不判的字段", "where / row / subject" in out)
rc, out = run_main(["paths"])
check("paths 退 0", rc == 0)
check("paths 输出没有 markdown 粗体", "**" not in out)
check("paths 写清为什么各长各的", "没有共享模块" in out)
check("paths 写清条目没规定", "谁也没规定 findings 条目" in out)
check("七条码都被测到过", set(jc.CHECK_CODES) <= SEEN,
      str(sorted(set(jc.CHECK_CODES) - SEEN)))

for f in sorted(TMP.rglob("*"), reverse=True):
    f.unlink() if f.is_file() else f.rmdir()
TMP.rmdir()

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
