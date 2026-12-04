#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_clear_check.py —— 清除 PLC 存储区影响核对的回归（纯离线）。

钉十二类事：

1. **五种清除对象**：程序块 / 数据块 / 系统块 / 所有块 / 复位为出厂默认设置。
2. **必须先 STOP**：RUN 下清不了（CL1）。
3. **删系统块 = 替换值与冻结一起没**：输出回默认值 0（CL2），
   而只清程序块是另一回事。
4. **选择性清除会冻住模拟量**：只清程序块 + 有模拟量输出 → CL4（WARN）。
5. **带载就是危险**：输出接设备时任何块清除都会改输出（CL3），数据块除外。
6. **不清 IP 与站名、不复位日时钟**：以为会清的报 CL5 / CL6。
7. **复位出厂连 SM 一起复位**（CL7，WARN），与「清所有块」不是一回事。
8. **默认替换值是 0**：没填按 0 算，不算盲区。
9. **干净表退 0**：永远成立的边界说明不算盲区。
10. **缺 CPU 模式 / 带载 / 模拟量退 2**（不是通过）。
11. **map 里给全五种对象、两句「不清什么」、复位出厂的额外一条**。
12. **不碰别的工具的活**：存储卡、权限密码、STOP 输出策略都不在这。

跑法：python tests/test_clear_check.py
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

import clear_check as cc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "clear-plc.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "clear_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="clchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["操作", "清除对象", "CPU模式", "替换值", "冻结",
        "模拟量输出", "输出带载", "期望清IP", "期望复位时钟"]
ORDER = ["op", "obj", "mode", "replace", "freeze", "ao", "load",
         "want_ip", "want_clock"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(m[k] for k in ORDER)


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = cc.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("CL"):
                got.add(tag)
    SEEN.update(got)
    return got


BASE = dict(op="清1", obj="程序块", mode="STOP", replace="", freeze="",
            ao="无", load="无", want_ip="否", want_clock="否")


def r(**kw):
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)))


# ================================================================ 1. 常量
print("== 1. 官方数字 ==")
check("五种清除对象", cc.OBJECTS == ("程序块", "数据块", "系统块", "所有块",
                                "复位为出厂默认设置"), str(cc.OBJECTS))
check("选择性清除是程序块", cc.SELECTIVE == "程序块")
check("删系统块的三类", cc.DROPS_SYSTEM_BLOCK == ("系统块", "所有块", "复位为出厂默认设置"))
check("复位出厂单独一类", cc.RESETS_SM == "复位为出厂默认设置")
check("默认替换值是 0", cc.DEFAULT_REPLACE == 0)
check("CL 码一共 8 条", len(cc.CHECK_CODES) == 8, str(cc.CHECK_CODES))
check("CL4 是 WARN", cc.SEVERITY["CL4"] == "WARN")
check("CL7 是 WARN", cc.SEVERITY["CL7"] == "WARN")
check("只有两条 WARN", sum(1 for c in cc.CHECK_CODES if cc.SEVERITY[c] == "WARN") == 2)
check("CL1 是 ERROR", cc.SEVERITY["CL1"] == "ERROR")
check("BOUNDARY 至少 8 条", len(cc.BOUNDARY) >= 8, str(len(cc.BOUNDARY)))

# ================================================================ 2. 归一化
print("\n== 2. 写法能混着给 ==")
for t, want in (("程序块", "程序块"), ("程序", "程序块"), ("OB", "程序块"),
                ("数据块", "数据块"), ("DB", "数据块"),
                ("系统块", "系统块"), ("系统", "系统块"),
                ("所有块", "所有块"), ("全部", "所有块"), ("ALL", "所有块"),
                ("复位为出厂默认设置", "复位为出厂默认设置"),
                ("出厂默认", "复位为出厂默认设置"), ("reset", "复位为出厂默认设置")):
    v, e = cc.parse_object(t)
    check(f"对象「{t}」→ {want}", v == want and e is None, f"{v} {e}")
v, e = cc.parse_object("全部清掉")
check("对象乱写返回 None", v is None)
check("对象乱写的提示列五种", "复位为出厂默认设置" in (e or ""))
v, e = cc.parse_object("")
check("对象留空也报错", v is None and e is not None)
check("STOP → stop", cc.parse_mode("STOP") == ("stop", None))
check("停止 → stop", cc.parse_mode("停止") == ("stop", None))
check("RUN → run", cc.parse_mode("RUN") == ("run", None))
check("运行 → run", cc.parse_mode("运行") == ("run", None))
check("模式乱写返回 None", cc.parse_mode("待机")[0] is None)
check("模式留空不算错", cc.parse_mode("") == (None, None))
check("「是」→ True", cc.parse_bool("是") is True)
check("「有」→ True", cc.parse_bool("有") is True)
check("「否」→ False", cc.parse_bool("否") is False)
check("「无」→ False", cc.parse_bool("无") is False)
check("留空 → None", cc.parse_bool("") is None)
check("「不知道」→ None", cc.parse_bool("不知道") is None)
check("替换值 50 → 50", cc.parse_replace("50") == (50, None))
check("替换值 0 → 0", cc.parse_replace("0") == (0, None))
check("替换值留空 → None", cc.parse_replace("") == (None, None))
check("替换值乱写报错", cc.parse_replace("最大值")[0] is None)

# ================================================================ 3. output_effect
print("\n== 3. 清完输出会变成什么 ==")
check("数据块不改输出", cc.output_effect("数据块", None, None) is None)
check("系统块无自定义 → 回 0", "默认值 0" in (cc.output_effect("系统块", None, None) or ""))
check("系统块 + 替换值 50 → 提「一起删掉」",
      "一起删掉" in (cc.output_effect("系统块", 50, None) or ""))
check("系统块 + 替换值 0 → 不提一起删",
      "一起删掉" not in (cc.output_effect("系统块", 0, None) or ""))
check("系统块 + 冻结 → 提「一起删掉」",
      "一起删掉" in (cc.output_effect("系统块", None, True) or ""))
check("所有块 + 冻结 → 提「一起删掉」",
      "一起删掉" in (cc.output_effect("所有块", None, True) or ""))
check("复位出厂 + 替换值 → 提「一起删掉」",
      "一起删掉" in (cc.output_effect("复位为出厂默认设置", 99, None) or ""))
check("程序块 + 有模拟量 → 提冻结",
      "冻结在当前值" in (cc.output_effect("程序块", None, None, True) or ""))
check("程序块 + 无模拟量 → 不提冻结",
      "冻结" not in (cc.output_effect("程序块", None, None, False) or ""))
check("程序块 + 没给模拟量 → 说不知道",
      "不知道" in (cc.output_effect("程序块", None, None, None) or ""))

# ================================================================ 4. CL1
print("\n== 4. 必须先 STOP（CL1）==")
c, o = r(mode="RUN")
check("RUN 下清报 CL1", "CL1" in codes(o), o[-200:])
check("CL1 退 1", c == 1)
check("CL1 引用官方原话", "STOP 模式" in o)
c, o = r(mode="STOP")
check("STOP 下清不报 CL1", "CL1" not in codes(o))
c, o = r(mode="")
check("没给模式退 2", c == 2, f"rc={c}")
check("盲区说要求 STOP", "STOP" in o)
c, o = r(mode="待机")
check("模式乱写报 CL0", "CL0" in codes(o))

# ================================================================ 5. CL2
print("\n== 5. 删系统块 = 替换值与冻结一起没（CL2）==")
c, o = r(obj="系统块", replace="50")
check("系统块 + 替换值 50 报 CL2", "CL2" in codes(o), o[-200:])
check("CL2 文案引用「删除替换值和冻结信息」", "删除替换值和冻结信息" in o)
check("CL2 文案引用「返回默认值 0」", "默认值 0" in o)
check("CL2 文案点出替换值", "替换值" in o)
c, o = r(obj="系统块", freeze="是")
check("系统块 + 冻结报 CL2", "CL2" in codes(o))
check("CL2 文案点出冻结", "冻结" in o)
c, o = r(obj="所有块", replace="50")
check("所有块 + 替换值报 CL2", "CL2" in codes(o))
c, o = r(obj="复位为出厂默认设置", freeze="是")
check("复位出厂 + 冻结报 CL2", "CL2" in codes(o))
c, o = r(obj="系统块", replace="0")
check("系统块 + 替换值 0 不报 CL2", "CL2" not in codes(o))
c, o = r(obj="系统块")
check("系统块无自定义不报 CL2", "CL2" not in codes(o))
c, o = r(obj="程序块", replace="50")
check("只清程序块不报 CL2", "CL2" not in codes(o))
c, o = r(obj="系统块", replace="50", load="接")
check("带载时 CL2 加安全提示", "设备突然动作" in o)
c, o = r(obj="系统块", replace="50", load="无")
check("不带载时 CL2 不加安全提示", "设备突然动作" not in o)

# ================================================================ 6. CL3
print("\n== 6. 带载就是危险（CL3）==")
c, o = r(obj="程序块", load="接")
check("带载清程序块报 CL3", "CL3" in codes(o), o[-200:])
check("CL3 引用官方原话", "可发送" in o)
check("CL3 说要停到安全状态", "安全状态" in o)
c, o = r(obj="所有块", load="有")
check("带载清所有块也报 CL3", "CL3" in codes(o))
c, o = r(obj="数据块", load="接")
check("带载清数据块不报 CL3", "CL3" not in codes(o))
c, o = r(obj="程序块", load="不接")
check("不带载不报 CL3", "CL3" not in codes(o))
c, o = r(obj="程序块", load="")
check("带载留空退 2", c == 2, f"rc={c}")

# ================================================================ 7. CL4
print("\n== 7. 选择性清除冻住模拟量（CL4）==")
c, o = r(obj="程序块", ao="有")
check("只清程序块 + 有模拟量报 CL4", "CL4" in codes(o), o[-200:])
check("CL4 是 WARN", "WARN" in o)
check("CL4 文案点出状态图", "状态图" in o)
check("CL4 文案点出阀停在当前开度", "开度" in o)
c, o = r(obj="程序块", ao="无")
check("只清程序块 + 无模拟量不报 CL4", "CL4" not in codes(o))
c, o = r(obj="所有块", ao="有")
check("清所有块不报 CL4（系统块也删了）", "CL4" not in codes(o))
c, o = r(obj="程序块", ao="")
check("模拟量留空退 2", c == 2, f"rc={c}")

# ================================================================ 8. CL5/CL6
print("\n== 8. 不清 IP、不复位时钟（CL5 / CL6）==")
c, o = r(want_ip="是")
check("以为清 IP 报 CL5", "CL5" in codes(o), o[-200:])
check("CL5 引用「并不清除 IP 地址和站名称」", "站名称" in o)
check("CL5 退 1", c == 1)
c, o = r(want_clock="是")
check("以为复位时钟报 CL6", "CL6" in codes(o))
check("CL6 引用「也不复位日时钟」", "日时钟" in o)
c, o = r(want_ip="否", want_clock="否")
check("都不期望清就不报", not ({"CL5", "CL6"} & codes(o)))
c, o = r(want_ip="是", want_clock="是")
check("两个都期望只报 CL5 一条", codes(o) == {"CL5"}, str(codes(o)))

# ================================================================ 9. CL7
print("\n== 9. 复位出厂连 SM 一起复位（CL7）==")
c, o = r(obj="复位为出厂默认设置")
check("复位出厂报 CL7", "CL7" in codes(o), o[-200:])
check("CL7 是 WARN", "WARN" in o)
check("CL7 文案点出特殊存储器", "特殊存储器" in o)
check("CL7 文案点出初始上电状态", "初始上电状态" in o)
c, o = r(obj="所有块")
check("清所有块不报 CL7", "CL7" not in codes(o))
c, o = r(obj="复位为出厂默认设置", replace="50")
check("复位出厂 + 自定义替换值先报 CL2", codes(o) == {"CL2"}, str(codes(o)))

# ================================================================ 10. CL0
print("\n== 10. 行认不出（CL0）==")
c, o = r(obj="全部清掉")
check("对象乱写报 CL0", "CL0" in codes(o))
check("CL0 带操作名", any("[CL0]" in x and "清1" in x for x in o.splitlines()), o[-200:])
c, o = r(mode="待机")
check("模式乱写报 CL0", "CL0" in codes(o))
c, o = r(replace="很大")
check("替换值乱写报 CL0", "CL0" in codes(o))
check("替换值乱写的提示给 0", "0 表示默认" in o)

# ================================================================ 11. 退出码
print("\n== 11. 干净表与退出码 ==")
c, o = run(table(row(**BASE)))
check("干净表退 0", c == 0, f"rc={c}")
check("干净表说没查出问题", "没查出问题" in o)
check("干净表没有盲区段", "（不是通过）" not in o)
c2, o2 = run(table(row(**{**BASE, "obj": "数据块"})))
check("一览里数据块显示不变", "不变" in o2, o2[:200])
check("表头给操作次数", "1 次操作" in o)
c, o = run(table())
check("只有表头退 3", c == 3, f"rc={c}")
c, o = run("a,b\n1,2\n")
check("表头认不出退 3", c == 3, f"rc={c}")
check("表头认不出提示缺「清除对象」", "清除对象" in o)
c, o = run(table(row(**{**BASE, "mode": ""})), "--json")
check("只有盲区退 2", c == 2, f"rc={c}")

# ================================================================ 12. effect
print("\n== 12. effect 子命令 ==")


def effect(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = cc.main(["effect", *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


c, o = effect("--object", "系统块", "--replace", "50")
check("effect 系统块 + 50 退 0", c == 0, f"rc={c}")
check("effect 说输出回 0", "默认值 0" in o or "一起删掉" in o)
check("effect 说替换值会一起删", "连它一起删" in o)
check("effect 说不变的 IP 与时钟", "站名称" in o and "日时钟" in o)
c, o = effect("--object", "程序块", "--ao", "有")
check("effect 程序块 + 模拟量说冻结", "冻结在当前值" in o)
c, o = effect("--object", "数据块")
check("effect 数据块说不改输出", "不变" in o)
c, o = effect("--object", "复位为出厂默认设置")
check("effect 复位出厂说额外复位 SM", "特殊存储器" in o)
c, o = effect("--object", "乱写")
check("effect 对象乱写退 3", c == 3, f"rc={c}")
c, o = effect("--object", "系统块", "--freeze", "大概")
check("effect 冻结乱写退 3", c == 3, f"rc={c}")

# ================================================================ 13. 编码与 JSON
print("\n== 13. 编码与 JSON ==")
c, o = run(table(row(**BASE)), enc="gbk")
check("GBK 表能读", "清1" in o)
c, o = run(table(row(**{**BASE, "mode": "RUN"})), "--json")
j = None
try:
    j = json.loads(o)
except Exception:
    pass
check("--json 能解析", j is not None, o[:120])
if j:
    check("JSON 有 rows", j["rows"] == 1)
    check("JSON 的 code 是 CL1", j["findings"][0]["code"] == "CL1")
    check("JSON 有 boundary", len(j["boundary"]) >= 8)
    check("JSON 有 blind", isinstance(j["blind"], list))

# ================================================================ 14. map
print("\n== 14. map 总账 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    cc.main(["map"])
M = buf.getvalue()
check("map 没有 markdown 粗体", "**" not in M)
check("map 列出五种对象", all(x in M for x in cc.OBJECTS))
check("map 说必须先 STOP", "STOP 模式" in M)
check("map 说默认替换值 0", "替换值 0" in M)
check("map 说删系统块会删替换值与冻结", "替换值和冻结信息" in M)
check("map 说选择性清除冻住模拟量", "冻结在其当前值" in M)
check("map 说不清 IP 与站名称", "IP 地址和站名称" in M)
check("map 说不复位日时钟", "日时钟" in M)
check("map 说复位出厂连 SM 一起", "特殊存储器" in M)
check("map 指向 memcard_check.py", "memcard_check.py" in M)
check("map 指向 security_check.py", "security_check.py" in M)
check("map 指向 dio_cfg_check.py", "dio_cfg_check.py" in M)

# ================================================================ 15. demo
print("\n== 15. 内置样本 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    cc.main(["demo"])
D = buf.getvalue()
lines = [x for x in D.splitlines() if x.strip()]
check("demo 有表头 + 11 行", len(lines) == 12, str(len(lines)))
check("demo 表头是九列", lines[0].count(",") == 8)
c, o = run(D)
got = codes(o)
check("demo 覆盖 CL0–CL7 全部 8 个码",
      got == set(cc.CHECK_CODES), str(sorted(set(cc.CHECK_CODES) - got)))
check("demo 表退 1", c == 1, f"rc={c}")
check("demo 里 CL2 出现两次", o.count("[CL2]") == 2, str(o.count("[CL2]")))

# ================================================================ 16. 不重叠
print("\n== 16. 与其他工具不重叠 ==")
_head = SRC[SRC.index("def parse_object"):SRC.index("BOUNDARY = [")]
for tok in ("S7_JOB", "S7S", "权限级别", "密码", "替换值 0 与冻结二选一",
            "SMW", "看门狗"):
    check(f"检查逻辑里不出现「{tok}」", tok not in _head, tok)
check("源码里点名转给 memcard_check.py", "memcard_check.py" in SRC)
check("源码里点名转给 security_check.py", "security_check.py" in SRC)
check("源码里点名转给 dio_cfg_check.py", "dio_cfg_check.py" in SRC)
c, o = run(D)
_find = "\n".join(x for x in o.splitlines() if x.strip().startswith("["))
for tok in ("S7_JOB", "权限级别", "看门狗"):
    check(f"问题行里不判「{tok}」", tok not in _find)

# ================================================================ 17. 文档一致
print("\n== 17. 文档与代码对得上 ==")
check("文档存在十三个小节", DOC.count("\n## ") == 13, str(DOC.count("\n## ")))
for code in cc.CHECK_CODES:
    check(f"文档里有 {code}", code in DOC)
check("文档写明必须先 STOP", "STOP" in DOC)
check("文档写明不清 IP 与站名称", "站名称" in DOC)
check("文档写明不复位日时钟", "日时钟" in DOC)
check("文档写明复位出厂连 SM 一起", "特殊存储器" in DOC)
check("文档写明选择性清除冻住模拟量", "冻结" in DOC)
check("文档说明与存储卡不是一回事", "memcard_check.py" in DOC)
check("文档列出四种清除对象以外的复位出厂", "复位为出厂默认设置" in DOC)

# ================================================================ 18. 覆盖率
print("\n== 18. 覆盖率 ==")
for code in cc.CHECK_CODES:
    check(f"{code} 被至少一个用例触发过", code in SEEN, code)
check("文档里的码与 CHECK_CODES 一一对应",
      all(c in DOC for c in cc.CHECK_CODES))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
if SEEN:
    print(f"（覆盖到的检查码：{', '.join(sorted(SEEN))}）")
sys.exit(0 if FAIL == 0 else 1)
