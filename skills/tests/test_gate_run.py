#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_gate_run.py —— 总入口的判据（不跑真正的门禁，只跑最便宜的一道）。

为什么值得单做一个：`gate_run.py` 不新增判据，它只把七道门禁的退出码翻成一句人话。
**翻译错一位，红的会显示成绿的**——这种工具自己不会被别人检查，因为它检查别人。
所以这里钉两件事：① 七道门禁的表与文档对得上（少一道就是少看一块）；
② 退出码 → 结论 → 总判决的翻译逐档钉住。

钉九类事：

1. 常量：七道、名字不重复、每道的命令行指向的文件真实存在、没有 `demo` 子命令。
2. `map`：退 0、七道名字都印、四种结论都解释、边界全印、没有 markdown 粗体、
   说清「为什么没有 demo」。
3. 翻译：0/1/2/3/4 与认不出的码各一句，且认不出的原样报出来（不猜成「干净」）。
4. findings：干净的不报、1 → `GT0`、3/4 → `GT1`、2 只进 blind 不进 findings。
5. 总判决：全 0 → 0；含 1 → 1；含 3/4/未知码 → 1；只有 2 → 2；空表 → 0。
6. `--only`：只跑一道（真跑 help 那道）、不认识的名字退 3 且列出可选、`--timeout 0` 退 3。
7. `--json`：七个键齐全、findings 每条带 code/severity/msg、boundary 是列表。
8. 文档 ↔ 代码双向：`references/gate-run.md` 里的七道名字与 `GATES` 完全相同
   （页里多写一道、代码里少写一道，都红）。
9. 形态：串行（源码里没有线程池）、纯 LF、不写盘、不联网、尾部有兜底、声明退出码四档。

跑法：python tests/test_gate_run.py
退出码：0 全通过 / 1 有失败。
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
REFS = ROOT / "references"
sys.path.insert(0, str(SCRIPTS))

import gate_run as gr  # noqa: E402

SRC = (SCRIPTS / "gate_run.py").read_text(encoding="utf-8")
PAGE = (REFS / "gate-run.md").read_text(encoding="utf-8")

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = gr.main(args)
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 3
    return rc, buf.getvalue()


# ---------------------------------------------------------------- 1. 常量
print("== 1 常量 ==")
check("七道门禁", len(gr.GATES) == 7, str(len(gr.GATES)))
_names = [g[0] for g in gr.GATES]
check("名字不重复", len(set(_names)) == len(_names), str(_names))
check("每条都带一句说明", all(len(g[2]) >= 8 for g in gr.GATES),
      str([g[0] for g in gr.GATES if len(g[2]) < 8]))
_missing = [a for _, argv, _ in gr.GATES for a in argv[:1] if not (ROOT / a).is_file()]
check("七道的命令行都指向真实存在的文件", not _missing, str(_missing))
check("没有 demo 子命令（造不出假门禁，真喂会递归）", "demo" not in SRC.split("BOUNDARY")[0]
      or 'add_parser("demo"' not in SRC)
check("两个码 GT0 / GT1，都是 ERROR",
      gr.CHECK_CODES == ("GT0", "GT1") and set(gr.SEVERITY.values()) == {"ERROR"})
check("每个码都有说明", all(c in gr._CODE_DESC for c in gr.CHECK_CODES))

# ---------------------------------------------------------------- 2. map
print("== 2 map ==")
_rc, _out = run_main(["map"])
check("map 退 0", _rc == 0, str(_rc))
check("map 印出七道名字", all(n in _out for n in _names), _out[:200])
check("map 解释四种结论",
      all(w in _out for w in ("干净", "有问题", "判不了", "跑不起来")), _out[:300])
check("map 印全了每一条边界", all(b in _out for b in gr.BOUNDARY), _out[-300:])
check("map 没有 markdown 粗体", "**" not in _out, _out[:200])
check("map 说清为什么没有 demo", "递归" in _out, _out[:400])
check("map 说清回归在哪（doc_number 带跑）", "doc_number" in _out)
check("map 里那张样例表带列名", "结论" in _out and "摘录" in _out)

# ---------------------------------------------------------------- 3. 翻译
print("== 3 翻译 ==")
check("0 是干净", gr.judge_rc(0) == "干净")
check("1 是有问题", gr.judge_rc(1) == "有问题")
check("2 是判不了", gr.judge_rc(2) == "判不了")
check("3 是跑不起来", gr.judge_rc(3) == "跑不起来")
check("4 是内部错误", gr.judge_rc(4) == "内部错误")
check("认不出的码原样报，不猜成干净", gr.judge_rc(7) == "退出码 7")

# ---------------------------------------------------------------- 4. findings
print("== 4 findings ==")


def _r(name: str, rc: int, line: str = "某一行") -> dict:
    return {"name": name, "argv": ["x.py"], "rc": rc, "line": line, "seconds": 0.1}


check("干净的不进 findings", gr.make_findings([_r("a", 0)]) == [])
check("判不了的也不进 findings", gr.make_findings([_r("a", 2)]) == [])
_f1 = gr.make_findings([_r("a", 1)])
check("退 1 报 GT0", [x["code"] for x in _f1] == ["GT0"], str(_f1))
_f3 = gr.make_findings([_r("a", 3)])
check("退 3 报 GT1", [x["code"] for x in _f3] == ["GT1"], str(_f3))
check("退 4 也报 GT1（门禁自己坏了）",
      [x["code"] for x in gr.make_findings([_r("a", 4)])] == ["GT1"])
check("findings 带 severity 与 msg",
      all(x["severity"] == "ERROR" and x["msg"] for x in _f1 + _f3))
check("msg 里写着是哪一道、退了几",
      "a 这道门禁" in _f1[0]["msg"] and "退 1" in _f1[0]["msg"], _f1[0]["msg"])
check("没有输出时 msg 也说得清", "没有输出" in gr.make_findings([_r("a", 1, "")])[0]["msg"])
check("blind 只收退 2 的", gr.make_blind([_r("a", 0), _r("b", 2)]) == ["b：某一行"],
      str(gr.make_blind([_r("a", 0), _r("b", 2)])))

# ---------------------------------------------------------------- 5. 总判决
print("== 5 总判决 ==")
check("七道全 0 → 0", gr.overall([0] * 7) == 0)
check("有一道 1 → 1", gr.overall([0, 1, 0]) == 1)
check("有一道 3 → 1", gr.overall([0, 3, 0]) == 1)
check("有一道 4 → 1", gr.overall([0, 4]) == 1)
check("认不出的码也算红", gr.overall([0, 9]) == 1)
check("只有 2 → 2（不是通过）", gr.overall([0, 2, 0]) == 2)
check("有红也有 2 → 1（红优先）", gr.overall([2, 1]) == 1)
check("空表 → 0（没跑就没有红）", gr.overall([]) == 0)

# 5.1 摘录取哪一行：不能一律取最后一行
# 真咬到过：`json_contract` 的最后一行是某一条判不了的细节（「· xref_audit：没有 demo…」），
# 表格里那一格读起来像「这道门禁只在抱怨一个工具」，而不是「5 条判不了」。
_fake = ("核对 107 个工具，问题 0 条，合规 102 个，没查出问题但判不了 5 条\n\n"
         "判不了的（不是通过，是没依据）：\n  · xref_audit：没有 demo 子命令\n")
check("摘录取含「问题」与「条」的汇总行",
      gr.verdict_line(_fake).startswith("核对 107 个工具"), gr.verdict_line(_fake))
check("摘要不是最后一行（不是那条细节）", "xref_audit" not in gr.verdict_line(_fake))
check("找不到汇总行才取最后一个非空行",
      gr.verdict_line("PASS：十一项合规自检全部通过\n") == "PASS：十一项合规自检全部通过")
check("空输出给空串", gr.verdict_line("") == "")
check("只有空行也给空串", gr.verdict_line("\n\n   \n") == "")

# ---------------------------------------------------------------- 6. --only
print("== 6 --only ==")
_rc, _out = run_main(["check", "--only", "help", "--json"])
check("--only 只跑一道且退 0", _rc == 0, f"rc={_rc} {_out[:200]}")
_d = json.loads(_out)
check("--only 后 gates 只有一条", len(_d["gates"]) == 1, str(len(_d["gates"])))
check("那一条就是 help", _d["gates"][0]["name"] == "help")
_rc, _out = run_main(["check", "--only", "nope"])
check("不认识的 --only 名字退 3", _rc == 3, str(_rc))
check("退 3 时列出可选的名字", "package" in _out and "可选" in _out, _out[:200])
_rc, _out = run_main(["check", "--timeout", "0"])
check("--timeout 0 退 3", _rc == 3, str(_rc))
check("--timeout 0 说清要 >0", ">0" in _out, _out[:160])

# ---------------------------------------------------------------- 7. --json
print("== 7 --json ==")
_rc, _out = run_main(["--json", "--only", "help"])
_d = json.loads(_out)
for _k in ("gates", "verdict", "rc", "findings", "blind", "codes", "boundary"):
    check(f"--json 有 {_k}", _k in _d)
check("--json 的 codes 是码→级别", _d["codes"]["GT0"] == "ERROR")
check("--json 的 boundary 是列表且非空",
      isinstance(_d["boundary"], list) and len(_d["boundary"]) >= 5)
check("--json 里 gates 每条带五个字段",
      all(set(g) == {"name", "argv", "rc", "line", "seconds"} for g in _d["gates"]),
      str(_d["gates"][:1]))
check("选项放在子命令前面也认（下游 json_contract 走的是这种）", _d["rc"] == 0)

# ---------------------------------------------------------------- 8. 文档 ↔ 代码
print("== 8 文档 ↔ 代码 ==")
_page_names = set(re.findall(r"^\| `([a-z_]+)` \| `python ", PAGE, re.M))
check("页里的七道名字与 GATES 完全相同", _page_names == set(_names),
      f"页 {sorted(_page_names)} / 代码 {sorted(_names)}")
check("页里每条命令与 GATES 的 argv 对得上",
      all(f"python {' '.join(a)}" in PAGE for _, a, _ in gr.GATES),
      str([a for _, a, _ in gr.GATES if f"python {' '.join(a)}" not in PAGE]))
check("页里说清「判不了不是通过」", "不是通过" in PAGE)
check("页里说清为什么常态是 2", "常态" in PAGE and "json_contract" in PAGE)

# ---------------------------------------------------------------- 9. 形态
print("== 9 形态 ==")
check("串行：源码里没有线程池", "ThreadPoolExecutor" not in SRC and "concurrent" not in SRC)
check("纯 LF", b"\r\n" not in (SCRIPTS / "gate_run.py").read_bytes())
check("不写盘（没有 write_text / write_bytes / mkdir）",
      not any(w in SRC for w in ("write_text(", "write_bytes(", ".mkdir(", "unlink(")))
check("不联网", "urllib" not in SRC and "requests" not in SRC and "socket" not in SRC)
check("声明了退出码四档 + 内部错误",
      "退出码：0" in SRC and "/ 4 内部错误" in SRC)
check("尾部有兜底（SystemExit 与 Exception 都接）",
      "except SystemExit as _exc" in SRC and "except Exception as _exc" in SRC)
check("BOUNDARY 里没有 markdown 粗体", not any("**" in b for b in gr.BOUNDARY))
check("BOUNDARY 说清不新增判据", any("不新增判据" in b for b in gr.BOUNDARY))
check("BOUNDARY 说清为什么串行", any("串行" in b for b in gr.BOUNDARY))
check("BOUNDARY 说清回归由 doc_number 带跑", any("doc_number" in b for b in gr.BOUNDARY))
check("BOUNDARY 说清不替代发版流程", any("build_zip" in b for b in gr.BOUNDARY))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
