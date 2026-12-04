#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_hsc_port_check.py —— G1 到 G2 迁移里 HSC 后果核对的回归（纯离线）。

钉十二类事：

1. **常量**：四个源版本、两个可迁版本、十二个 CPU 档、两种迁移方式、三种 HSC 有无、
   三种还用不用、两种期望型号、两种期望固件、两种订货号、两种重设写法、九条码与
   八 ERROR 一 WARN 的分布、九条 BOUNDARY、十二列别名齐全。
2. **解析**：源版本（`2.8` 先于 `2.7` 判）、CPU（`CR40s` 先于 `CR40` 判、`ST32` 先于
   `ST30`、斜杠可省）、迁移方式（`Ctrl+M` 算迁移）、HSC 有无（「没有」不被「有」吃掉）、
   还用不用（「不用了」不被「还用」吃掉）、期望型号、期望固件（`3.2` 先于 `3.0`）、
   订货号（「不变」先于「变」）、重设（「没设」先于「设了」）、结论、布尔与留空。
3. **逐码**：HS0~HS8 每条单独命中一次，并核对文案引的官方原话。
4. **经济型两条分支**：CR 用「打开」报 HS2、用「迁移」报 HS3，两档各验一次。
5. **「打开」两种档位**：40/60 期望 V3.2 报 HS5；20/30 期望 V3.0 或型号不变报 HS6；
   20/30 期望 V3.2 + ST32 干净。
6. **判定顺序** HS0 → HS1 → HS2 → HS3 → HS4 → HS5 → HS6 → HS7 → HS8，一行只报第一处
   （HS1 压 HS2、HS3 压 HS4、HS5 压 HS7、HS7 压 HS8）。
7. **盲区**：没填源版本 / CPU / 方式 / HSC 有无 / 还用不用 / 期望型号 / 期望固件 /
   订货号 / 重设 / 结论，填「不确定」，V3.0 工程（官方没写），以及「没有 HSC 又说
   继续用」这种自相矛盾。
8. **留空不落盲区**：没有 HSC 时不追问还用不用与重设。
9. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前（WARN 行放前面验）、
   行号按数字排、`--json` 与 `--map` 可用。
10. **demo 31 行**覆盖全部九个码并有十二条盲区；`paths` 打出六个格子与必做。
11. **读表**、**文档一致**、**只读**。

跑法：python tests/test_g2_hsc_port_check.py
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
import csv
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_hsc_port_check as hs_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-hsc-port.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_hsc_port_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="hschk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "工程创建版本", "源 CPU 型号", "迁移方式",
        "源工程有没有 HSC 向导", "迁移后还用不用 HSC", "期望迁移后 CPU 型号",
        "期望迁移后固件", "期望订货号变不变", "迁移后重设时钟信号与滤波",
        "结论", "备注"]
ORDER = ["seg", "src", "cpu", "method", "hashsc", "still", "wantmodel",
         "wantfw", "order", "reset", "verdict", "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hs_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(HS\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = hs_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", src="V2.8", cpu="ST40/SR40", method="打开", hashsc="有",
            still="继续用", wantmodel="保持原型号", wantfw="V3.0", order="变",
            reset="设了", verdict="正常", note="")


def r(*args: str, **kw):
    """一条移植行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四个源版本加不确定",
      hs_chk.SRC_VERSIONS == ("V2.7 及更早", "V2.8", "V3.0", "不确定"),
      str(hs_chk.SRC_VERSIONS))
check("可迁版本是 V2.8 与 V3.0",
      hs_chk.MIGRATABLE_FROM == ("V2.8", "V3.0"), str(hs_chk.MIGRATABLE_FROM))
check("官方只写了 V2.8 工程的路径",
      hs_chk.HSC_DOCUMENTED_SRC == "V2.8", hs_chk.HSC_DOCUMENTED_SRC)
check("十二个 CPU 档", len(hs_chk.CPUS) == 12, str(hs_chk.CPUS))
check("标准型 20/30 两档",
      hs_chk.STD_20_30 == ("ST20/SR20", "ST30/SR30"), str(hs_chk.STD_20_30))
check("标准型 40/60 两档",
      hs_chk.STD_40_60 == ("ST40/SR40", "ST60/SR60"), str(hs_chk.STD_40_60))
check("经济型六档", len(hs_chk.ECONOMY) == 6, str(hs_chk.ECONOMY))
check("经济型含 CR40s 与 CR40", "CR40s" in hs_chk.ECONOMY
      and "CR40" in hs_chk.ECONOMY)
check("两种迁移方式",
      hs_chk.METHODS == ("打开", "迁移", "不确定"), str(hs_chk.METHODS))
check("HSC 有无三档", hs_chk.HAS_HSC == ("有", "无", "不确定"),
      str(hs_chk.HAS_HSC))
check("还用不用三档", hs_chk.STILL_HSC == ("继续用", "不用了", "不确定"),
      str(hs_chk.STILL_HSC))
check("期望型号两档", hs_chk.WANT_MODELS == ("ST32", "保持原型号", "不确定"),
      str(hs_chk.WANT_MODELS))
check("期望固件两档", hs_chk.WANT_FWS == ("V3.0", "V3.2", "不确定"),
      str(hs_chk.WANT_FWS))
check("订货号两档", hs_chk.ORDER_NOS == ("变", "不变", "不确定"),
      str(hs_chk.ORDER_NOS))
check("重设两档", hs_chk.RESETS == ("设了", "没设", "不确定"),
      str(hs_chk.RESETS))
check("九条码", len(hs_chk.CHECK_CODES) == 9, str(hs_chk.CHECK_CODES))
check("码是 HS0 到 HS8",
      hs_chk.CHECK_CODES == tuple(f"HS{i}" for i in range(9)))
check("HS0 到 HS7 是 ERROR",
      all(hs_chk.SEVERITY[f"HS{i}"] == "ERROR" for i in range(8)))
check("HS8 是 WARN", hs_chk.SEVERITY["HS8"] == "WARN")
check("八条 ERROR 一条 WARN",
      sum(1 for c in hs_chk.CHECK_CODES if hs_chk.SEVERITY[c] == "ERROR") == 8,
      str({c: hs_chk.SEVERITY[c] for c in hs_chk.CHECK_CODES}))
check("每个码都有说明",
      all(c in hs_chk._CODE_DESC for c in hs_chk.CHECK_CODES))
check("说明里没有 markdown 粗体",
      all("**" not in hs_chk._CODE_DESC[c] for c in hs_chk.CHECK_CODES))
check("说明里没有裸「盲区」",
      all("盲区" not in hs_chk._CODE_DESC[c] for c in hs_chk.CHECK_CODES))
check("BOUNDARY 九条", len(hs_chk.BOUNDARY) == 9, str(len(hs_chk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      all("盲区" not in b for b in hs_chk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in hs_chk.BOUNDARY))
check("BOUNDARY 说清组态归 hsc_check",
      any("hsc_check.py" in b for b in hs_chk.BOUNDARY))
check("BOUNDARY 说清 MG2 分工",
      any("MG2" in b for b in hs_chk.BOUNDARY))
check("BOUNDARY 说清 V3.0 工程没写",
      any("V3.0 创建的" in b for b in hs_chk.BOUNDARY))
check("BOUNDARY 说清干净表退 0",
      any("干净表能退 0" in b for b in hs_chk.BOUNDARY))
check("十二列别名齐全", len(hs_chk.COL_ALIAS) == 12,
      str(len(hs_chk.COL_ALIAS)))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("源版本 V2.8", hs_chk.parse_src("V2.8")[0] == "V2.8")
check("源版本 2.8 不带 V 也认", hs_chk.parse_src("2.8")[0] == "V2.8")
check("源版本 V3.0", hs_chk.parse_src("V3.0")[0] == "V3.0")
check("源版本 V3 单独写算 V3.0", hs_chk.parse_src("V3")[0] == "V3.0")
check("源版本 2.7 算更早", hs_chk.parse_src("V2.7")[0] == "V2.7 及更早")
check("源版本 2.4 算更早", hs_chk.parse_src("2.4")[0] == "V2.7 及更早")
check("源版本不确定", hs_chk.parse_src("不确定")[0] == "不确定")
check("源版本认不出报错", hs_chk.parse_src("XP 时代")[1] is not None)
check("源版本留空返回空", hs_chk.parse_src("") == (None, None))

check("CPU ST40/SR40", hs_chk.parse_cpu("ST40/SR40")[0] == "ST40/SR40")
check("CPU ST40 不带 SR 也认", hs_chk.parse_cpu("ST40")[0] == "ST40/SR40")
check("CPU 斜杠可省", hs_chk.parse_cpu("ST60SR60")[0] == "ST60/SR60")
check("CPU ST32 先于 ST30 判", hs_chk.parse_cpu("ST32")[0] == "ST32")
check("CPU ST30", hs_chk.parse_cpu("ST30")[0] == "ST30/SR30")
# 紧凑型六个型号（官方 materialaggregation_134）：CR20s / CR30s / CR40s / CR60s
# 与 CR40 / CR60。CR40s 与 CR40 是两台不同的机器（更新方式相反），
# 所以这里必须**先判 CR40s**，否则会被子串匹配成 CR40。
check("CPU CR40s 先于 CR40 判", hs_chk.parse_cpu("CR40s")[0] == "CR40s")
check("CPU CR40", hs_chk.parse_cpu("CR40")[0] == "CR40")
check("CPU CR60s 先于 CR60 判", hs_chk.parse_cpu("CR60s")[0] == "CR60s")
check("CPU CR20s", hs_chk.parse_cpu("CR20s")[0] == "CR20s")
check("CPU CR30s", hs_chk.parse_cpu("CR30s")[0] == "CR30s")
# 报错文案要把六个紧凑型都列全——用户会照着这一行抄
_msg = hs_chk.parse_cpu("S7-1200")[1] or ""
for _m in ("CR20s", "CR30s", "CR40s", "CR60s", "CR40", "CR60"):
    check(f"报错文案列了 {_m}", _m in _msg)
check("CPU 认不出报错", hs_chk.parse_cpu("S7-1200")[1] is not None)

check("方式「打开」", hs_chk.parse_method("打开")[0] == "打开")
check("方式「迁移」", hs_chk.parse_method("迁移")[0] == "迁移")
check("方式 Ctrl+M 算迁移", hs_chk.parse_method("Ctrl+M")[0] == "迁移")
check("方式 Migrate 算迁移", hs_chk.parse_method("Migrate")[0] == "迁移")
check("方式认不出报错", hs_chk.parse_method("拖进去")[1] is not None)

check("HSC「有」", hs_chk.parse_has_hsc("有")[0] == "有")
check("HSC「没有」不被「有」吃掉",
      hs_chk.parse_has_hsc("没有")[0] == "无")
check("HSC「没用过」算无", hs_chk.parse_has_hsc("没用过")[0] == "无")
check("HSC「用了」算有", hs_chk.parse_has_hsc("用了")[0] == "有")
check("HSC 认不出报错", hs_chk.parse_has_hsc("不知道几路")[1] is not None)

check("还用「继续用」", hs_chk.parse_still("继续用")[0] == "继续用")
check("还用「不用了」不被「还用」吃掉",
      hs_chk.parse_still("不用了")[0] == "不用了")
check("还用「不再用」算不用了", hs_chk.parse_still("不再用")[0] == "不用了")
check("还用认不出报错", hs_chk.parse_still("看情况")[1] is not None)

check("期望型号 ST32", hs_chk.parse_want_model("ST32")[0] == "ST32")
check("期望型号保持原样",
      hs_chk.parse_want_model("保持原型号")[0] == "保持原型号")
check("期望型号「不变」也认", hs_chk.parse_want_model("不变")[0] == "保持原型号")
check("期望型号认不出报错", hs_chk.parse_want_model("ST40")[1] is not None)

check("期望固件 V3.0", hs_chk.parse_want_fw("V3.0")[0] == "V3.0")
check("期望固件 V3.2", hs_chk.parse_want_fw("V3.2")[0] == "V3.2")
check("期望固件 3.2 先于 3.0 判", hs_chk.parse_want_fw("V3.2")[0] == "V3.2")
check("期望固件认不出报错", hs_chk.parse_want_fw("V4.0")[1] is not None)

check("订货号「不变」先于「变」判", hs_chk.parse_order("不变")[0] == "不变")
check("订货号「变」", hs_chk.parse_order("变")[0] == "变")
check("订货号「要改」算变", hs_chk.parse_order("要改")[0] == "变")
check("订货号认不出报错", hs_chk.parse_order("看情况")[1] is not None)

check("重设「没设」先于「设了」判", hs_chk.parse_reset("没设")[0] == "没设")
check("重设「设了」", hs_chk.parse_reset("设了")[0] == "设了")
check("重设「配了」算设了", hs_chk.parse_reset("配了")[0] == "设了")
check("重设认不出报错", hs_chk.parse_reset("随便")[1] is not None)

check("结论正常", hs_chk.parse_verdict("正常")[0] == "正常")
check("结论有风险", hs_chk.parse_verdict("有风险")[0] == "有风险")
check("结论认不出报错", hs_chk.parse_verdict("再看看")[1] is not None)
check("布尔「是」", hs_chk.parse_bool("是") is True)
check("布尔「没有」", hs_chk.parse_bool("没有") is False)
check("布尔留空返回 None", hs_chk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r(method="拖进去")
check("HS0 方式认不出", codes(out) == {"HS0"}, out)
check("HS0 指出是哪一列", "迁移方式" in out, out)
code, out = r(cpu="S7-1200")
check("HS0 CPU 认不出", codes(out) == {"HS0"}, out)
code, out = r(reset="随便")
check("HS0 重设认不出", codes(out) == {"HS0"}, out)

code, out = r(src="V2.7 及更早")
check("HS1 源版本太老", codes(out) == {"HS1"}, out)
check("HS1 引官方原话", "需要在 2.8 版 中打开并保存" in out, out)
code, out = r(src="更早的版本")
check("HS1 另一条分支", codes(out) == {"HS1"}, out)

code, out = r(cpu="CR40s", method="打开")
check("HS2 经济型用打开", codes(out) == {"HS2"}, out)
check("HS2 引官方原话", "提示打开失败" in out, out)
check("HS2 给出办法", "更换为标准型CPU" in out, out)
code, out = r(cpu="CR20s", method="打开")
check("HS2 另一档", codes(out) == {"HS2"}, out)
code, out = r(cpu="CR40s", method="迁移")
check("HS2 用迁移时不报", codes(out) == {"HS3"}, out)

code, out = r(cpu="CR40", method="迁移")
check("HS3 经济型用迁移", codes(out) == {"HS3"}, out)
check("HS3 引官方原话", "提示迁移失败" in out, out)
code, out = r(cpu="CR60s", method="迁移")
check("HS3 另一档", codes(out) == {"HS3"}, out)

code, out = r(method="迁移", wantmodel="保持原型号")
check("HS4 迁移却期望型号不变", codes(out) == {"HS4"}, out)
check("HS4 引官方原话", "系统会将原CPU迁移为ST32" in out, out)
code, out = r(method="迁移", wantmodel="ST32", wantfw="V3.2")
check("HS4 期望 ST32 不报", codes(out) == set(), out)

code, out = r(wantfw="V3.2")
check("HS5 打开 40/60 期望 V3.2", codes(out) == {"HS5"}, out)
check("HS5 引官方原话", "CPU固件版本会调整为V3.0" in out, out)
code, out = r(cpu="ST60/SR60", wantfw="V3.2")
check("HS5 60 档也报", codes(out) == {"HS5"}, out)
code, out = r(wantfw="V3.0")
check("HS5 期望 V3.0 不报", codes(out) == set(), out)

code, out = r(cpu="ST30/SR30", wantmodel="ST32", wantfw="V3.0")
check("HS6 打开 20/30 期望 V3.0", codes(out) == {"HS6"}, out)
check("HS6 引官方原话", "CPU类型变更为ST32" in out, out)
code, out = r(cpu="ST20/SR20", wantmodel="保持原型号", wantfw="V3.2")
check("HS6 期望型号不变也报", codes(out) == {"HS6"}, out)
code, out = r(cpu="ST20/SR20", wantmodel="ST32", wantfw="V3.2")
check("HS6 期待正确时不报", codes(out) == set(), out)

code, out = r(reset="没设")
check("HS7 没重设向导", codes(out) == {"HS7"}, out)
check("HS7 引官方原话", "选择时钟信号，并设置对应的滤波时间" in out, out)
check("HS7 说清后果", "计数器可能根本不计数" in out, out)
code, out = r(hashsc="无", still="", reset="没设")
check("HS7 没用 HSC 时不报", codes(out) == set(), out)
code, out = r(still="不用了", reset="没设")
check("HS7 不再用 HSC 时不报", codes(out) == set(), out)

code, out = r(order="不变")
check("HS8 期望订货号不变", codes(out) == {"HS8"}, out)
check("HS8 引官方原话", "订货号发生变化" in out, out)
check("HS8 是 WARN", "[WARN] HS8" in out, out)

# ---------------------------------------------------------------- 4. 判定顺序
print("--- 4. 判定顺序 ---")
code, out = r(src="V2.7 及更早", cpu="CR40s", method="打开")
check("HS1 压在 HS2 前面", codes(out) == {"HS1"}, out)
code, out = r(cpu="CR40", method="迁移", wantmodel="保持原型号")
check("HS3 压在 HS4 前面", codes(out) == {"HS3"}, out)
code, out = r(method="迁移", wantmodel="保持原型号", reset="没设")
check("HS4 压在 HS7 前面", codes(out) == {"HS4"}, out)
code, out = r(wantfw="V3.2", reset="没设")
check("HS5 压在 HS7 前面", codes(out) == {"HS5"}, out)
code, out = r(cpu="ST30/SR30", wantfw="V3.0", reset="没设")
check("HS6 压在 HS7 前面", codes(out) == {"HS6"}, out)
code, out = r(reset="没设", order="不变")
check("HS7 压在 HS8 前面", codes(out) == {"HS7"}, out)
code, out = r(method="拖进去", order="不变")
check("HS0 压在所有码前面", codes(out) == {"HS0"}, out)

# ---------------------------------------------------------------- 5. 盲区
print("--- 5. 盲区 ---")
code, out = r(src="")
check("没填源版本落盲区", "没填工程创建版本" in out, out)
code, out = r(cpu="")
check("没填 CPU 落盲区", "没填源 CPU 型号" in out, out)
code, out = r(method="")
check("没填方式落盲区", "没填迁移方式" in out, out)
code, out = r(hashsc="")
check("没填 HSC 有无落盲区", "没填源工程有没有 HSC 向导" in out, out)
code, out = r(still="")
check("没填还用不用落盲区", "没填迁移后还用不用 HSC" in out, out)
code, out = r(wantmodel="")
check("没填期望型号落盲区", "没填期望迁移后 CPU 型号" in out, out)
code, out = r(wantfw="")
check("没填期望固件落盲区", "没填期望迁移后固件" in out, out)
code, out = r(order="")
check("没填订货号落盲区", "没填期望订货号变不变" in out, out)
code, out = r(reset="")
check("没填重设落盲区", "没填迁移后有没有重设时钟信号与滤波" in out, out)
code, out = r(verdict="")
check("没填结论落盲区", "没填结论" in out, out)
code, out = r(src="V3.0")
check("V3.0 工程落盲区", "官方 HSC 移植页只写了 V2.8 工程" in out, out)
check("V3.0 工程不报错", codes(out) == set(), out)
code, out = r(hashsc="无", still="继续用")
check("没有 HSC 又说继续用落盲区", "两处对不上" in out, out)
code, out = r(src="不确定", cpu="不确定", method="不确定", hashsc="不确定",
              wantmodel="不确定", wantfw="不确定", order="不确定",
              verdict="不确定")
check("多个不确定都落盲区",
      len([l for l in out.splitlines() if l.strip().startswith("·")]) >= 6, out)
check("盲区时退 2", code == 2, str(code))

# ---------------------------------------------------------------- 6. 留空不落盲区
print("--- 6. 留空不落盲区 ---")
code, out = r(hashsc="无", still="", reset="")
check("没有 HSC 时不追问还用不用", "没填迁移后还用不用 HSC" not in out, out)
check("没有 HSC 时不追问重设", "没填迁移后有没有重设" not in out, out)
code, out = r()
check("全填齐不落盲区", "盲区（不是通过，是判不了）" not in out, out)
check("全填齐退 0", code == 0, str(code))

# ---------------------------------------------------------------- 7. 输出
print("--- 7. 输出 ---")
code, out = r()
check("干净表首行说三档计数", "核对 1 行，问题 0 条" in out, out.splitlines()[0])
check("干净表给一句结论", "迁移路径与期待自洽" in out, out)
check("干净表带边界段", "边界：" in out, out)
check("边界段逐条列出", all(b in out for b in hs_chk.BOUNDARY), out)

_mix = table(row(**{**BASE, "seg": "1", "order": "不变"}),
             row(**{**BASE, "seg": "2", "src": "V2.7 及更早"}))
code, out = run(_mix)
lines = out.splitlines()
first_err = next((i for i, l in enumerate(lines) if "[ERROR]" in l), -1)
first_warn = next((i for i, l in enumerate(lines) if "[WARN]" in l), -1)
check("ERROR 排在 WARN 前面", 0 <= first_err < first_warn,
      f"{first_err} / {first_warn}")

_many = [row(**{**BASE, "seg": str(i), "src": "V2.7 及更早"})
         for i in (10, 2, 1)]
code, out = run(table(*_many))
nums = [int(x) for x in re.findall(r"第 (\d+) 行", out)]
check("行号按数字排", nums == sorted(nums), str(nums))

code, out = r("--json", src="V2.7 及更早")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", len(data["findings"]) == 1,
      str(len(data["findings"])))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == hs_chk.BOUNDARY)
check("--json 的严重度与常量一致",
      data["codes"] == {c: hs_chk.SEVERITY[c] for c in hs_chk.CHECK_CODES})
check("--json 的码名对得上",
      data["findings"][0]["code"] == "HS1", str(data["findings"][0]))

code, out = r("--map", src="V2.7 及更早")
check("--map 先打说明", "六个格子" in out, out[:80])
check("--map 之后仍打结果", "HS1" in out, out)

# ---------------------------------------------------------------- 8. demo 与 map
print("--- 8. demo 与 map ---")
code, out = call("demo")
rows = list(csv.DictReader(io.StringIO(out)))
check("demo 退 0", code == 0, str(code))
check("demo 三十一行", len(rows) == 31, str(len(rows)))
check("demo 十二列", len(rows[0]) == 12, str(len(rows[0])))
check("demo 列名与表头一致", list(rows[0]) == COLS, str(list(rows[0])))

_demo = TMP / "demo.csv"
_demo.write_text(call("demo")[1], encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = hs_chk.main(["check", str(_demo)])
dout = buf.getvalue()
dcodes = codes(dout)
check("demo 覆盖全部九个码",
      dcodes == {f"HS{i}" for i in range(9)}, str(sorted(dcodes)))
check("demo 首行说 31 行", "核对 31 行" in dout, dout.splitlines()[0])
check("demo 有盲区十二条", "盲区 12 条" in dout, dout.splitlines()[0])
check("demo 有问题退 1", dcode == 1, str(dcode))

code, out = call("paths")
check("paths 退 0", code == 0, str(code))
check("paths 说六个格子", "六种结果" in out, out)
check("paths 说打开 40/60 固件 V3.0", "调整为 V3.0" in out, out)
check("paths 说打开 20/30 变 ST32", "变更为 ST32" in out, out)
check("paths 说经济型打开失败", "提示打开失败" in out, out)
check("paths 说经济型迁移失败", "提示迁移失败" in out, out)
check("paths 说迁移一律 ST32", "系统将原 CPU 迁移为 ST32" in out, out)
check("paths 说必做三件事", all(k in out for k in
                            ("重开高速计数器向导", "选择时钟信号",
                             "设置对应滤波时间")), out)

code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 列出九条码", all(c in out for c in hs_chk.CHECK_CODES))
check("map 说清六个格子", "六个格子" in out, out)
check("map 说清必做", "两条路后面都写了一遍必做" in out, out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out, out)
check("map 写清只读", "不读工程、不连设备、不改组态" in out, out)
check("map 说清分工", "hsc_check.py" in out, out)
check("map 里没有 markdown 粗体", "**" not in out,
      [ln for ln in out.splitlines() if "**" in ln][:3])

# ---------------------------------------------------------------- 9. 读表
print("--- 9. 读表 ---")
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = hs_chk.main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
check("空文件说清原因", "没有内容" in buf.getvalue(), buf.getvalue())

p = TMP / "head.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = hs_chk.main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
check("只有表头说清原因", "没有数据行" in buf.getvalue(), buf.getvalue())

p = TMP / "miss.csv"
p.write_text("段号,备注\n1,x\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = hs_chk.main(["check", str(p)])
check("缺列退 3", code == 3, str(code))
check("缺列点名中文列名", "工程创建版本" in buf.getvalue(), buf.getvalue())
check("缺列指路 map", "map" in buf.getvalue(), buf.getvalue())

code, out = run(table(row(**BASE)), enc="gbk")
check("gbk 也能读", code == 0, out)
code, out = run("\ufeff" + table(row(**BASE)))
check("BOM 也能读", code == 0, out)

_alt = ["1", "2.8", "ST40", "打开", "有", "继续", "不变", "3.0", "变",
        "设了", "正常", ""]
p = TMP / "alt.csv"
p.write_text("序号,源版本,CPU,怎么迁,有没有 HSC,还用不用,期望型号,期望固件,"
             "订货号,重设,判断,补充\n" + ",".join(_alt) + "\n",
             encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = hs_chk.main(["check", str(p)])
check("别名列名也认", code == 0, buf.getvalue())

code, out = run(table(row(**{**BASE, "seg": ""})))
check("段号留空按行号算", code == 0, out)

p = TMP / "nofile.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = hs_chk.main(["check", str(p)])
check("文件不存在退 3", code == 3, str(code))

# ---------------------------------------------------------------- 10. 文档
print("--- 10. 文档 ---")
heads = re.findall(r"^## (.+)$", DOC, re.M)
check("十个二级标题", len(heads) == 10, str(heads))
check("第一节是这一层管什么", "这一层管什么" in heads[0], heads[0])
check("有一节讲六个格子", any("六个格子" in h for h in heads), str(heads))
check("有一节讲经济型硬失败", any("经济型" in h for h in heads), str(heads))
check("有一节讲 40/60", any("40/60" in h for h in heads), str(heads))
check("有一节讲 20/30", any("20/30" in h for h in heads), str(heads))
check("有一节讲迁移", any("迁移" in h for h in heads), str(heads))
check("有一节讲必做", any("必做" in h for h in heads), str(heads))
check("有一节列九条码", any("HS 九条" in h for h in heads), str(heads))
check("有一节讲判定先后", any("判定先后" in h for h in heads), str(heads))
check("最后一节讲不判什么", "不判什么" in heads[-1], heads[-1])

check("文档里的码表九行",
      len(re.findall(r"^\| HS\d \|", DOC, re.M)) == 9,
      str(re.findall(r"^\| (HS\d) \|", DOC, re.M)))
for c in hs_chk.CHECK_CODES:
    m = re.search(rf"^\| {c} \| (\w+) \|", DOC, re.M)
    check(f"文档里 {c} 的级别与常量一致",
          m is not None and m.group(1) == hs_chk.SEVERITY[c],
          m.group(1) if m else "缺行")

for quote in ("CPU类型保持不变", "CPU类型变更为ST32",
              "CPU固件版本会调整为V3.0", "CPU固件版本会调整为V3.2",
              "提示打开失败", "提示迁移失败", "更换为标准型CPU",
              "选择时钟信号，并设置对应的滤波时间",
              "订货号发生变化", "系统会将原CPU迁移为ST32"):
    check(f"文档引了官方原话：{quote[:12]}", quote in DOC, quote)

check("文档写清判定顺序",
      "HS0 → HS1 → HS2 → HS3 → HS4 → HS5 → HS6 → HS7 → HS8" in DOC)
check("文档写清退出码 2 不是通过", "退出码 2 不是通过" in DOC)
check("文档写清 HSC 页编号", "materialaggregation_5590" in DOC)
check("文档写清 PID 页编号", "materialaggregation_5486" in DOC)
check("文档写清与 5484 的对照", "5484" in DOC)
check("文档说清「保持原状」与「需要重设」不矛盾",
      "听起来矛盾" in DOC or "不矛盾" in DOC, DOC[:200])
check("文档是 CRLF",
      (ROOT / "references" / "g2-hsc-port.md").read_bytes().count(b"\r\n") > 100)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-hsc-port.md").read_bytes().count(b"\n")
      - (ROOT / "references" / "g2-hsc-port.md").read_bytes().count(b"\r\n")
      == 0)

# ---------------------------------------------------------------- 11. 只读
print("--- 11. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "subprocess" not in SRC and "os.system" not in SRC)
check("不读工程文件", ".smart" not in SRC.replace(".smart200", ""))
check("源码是纯 LF",
      (ROOT / "scripts" / "g2_hsc_port_check.py").read_bytes().count(b"\r\n")
      == 0)
check("没有第三方依赖",
      all(x not in SRC for x in ("import pandas", "import numpy",
                                 "import openpyxl")))

# ---------------------------------------------------------------- 汇总
print()
check("九个码全部被测试命中过",
      SEEN == {f"HS{i}" for i in range(9)}, str(sorted(SEEN)))
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
