#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_profinet_port_check.py —— G1 到 G2 迁移里 PROFINET 后果核对的回归（纯离线）。

钉十二类事：

1. **常量**：四个源版本、两个可迁版本、三种迁移方式、四种 2.8 保存写法、七个 CPU 档
   （含经济型归一档）、三种向导有无、两种期望型号、两种期望固件、两种配网方式、两种
   设备预期、两个台数上限（10 与 8）、九条码与八 ERROR 一 WARN 的分布、十条 BOUNDARY、
   十四列别名齐全。
2. **解析**：源版本（`2.8` 先于 `2.7` 判）、迁移方式（`Ctrl+M` 算迁移、`先打开再迁移`
   算迁移）、CPU（`ST32` 先于 `ST30`、CR 全归一档）、2.8 保存（`没保存过` 不被
   `保存过` 吃掉）、向导有无（`没用过` 不被 `用过` 吃掉）、台数（`10 台` / `8 路` 都认、
   `几台` 认不出）、期望型号、期望固件、配网方式（`不用旧向导` 归拓扑、`旧向导` 归
   还想用）、设备预期（`不用重新加` 不被 `重新加` 吃掉）、结论、布尔与留空。
3. **逐码**：PN0~PN8 每条单独命中一次，并核对文案引的官方原话。
4. **三个格子**：打开 40/60 干净、打开 20/30 干净、迁移标准型干净；三档各自的反例。
5. **两条硬上限分开**：RT 超 10 报 PN6、IRT 超 8 报 PN7，互不套用（IRT 9 报 PN7 不是
   PN6，RT 11 报 PN6 不是 PN7）。
6. **判定顺序** PN0 → PN1 → PN2 → PN3 → PN4 → PN5 → PN6 → PN7 → PN8，一行只报第一处。
7. **盲区**：没填源版本 / 方式 / CPU / 向导有无 / 台数 / 期望型号 / 期望固件 / 配网方式 /
   设备预期 / 结论，填「不确定」，V3.0 工程（官方没写），经济型 CR（这一页没提），
   以及三种自相矛盾（V2.7 却填不适用、没用向导却填了台数、用了向导却 0 台 0 轴、
   没用向导却在说怎么配网）。
8. **没用 PROFINET 不追问**：向导填「没用」且台数都是 0 时，不问怎么配网、不问设备
   怎么处理，干净表退 0。
9. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前（WARN 行放前面验）、
   行号按数字排、`--json` 与 `--map` 可用。
10. **demo 40 行**覆盖全部九个码并有十七条盲区；`paths` 打出三种结果与配网变化。
11. **读表**、**文档一致**、**只读**。

跑法：python tests/test_g2_profinet_port_check.py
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

import g2_profinet_port_check as pn_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-profinet-port.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_profinet_port_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="pnchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "工程创建版本", "迁移方式", "源 CPU 型号",
        "低版本工程在 2.8 里保存过没有", "原工程有没有用 PROFINET 向导",
        "原工程 RT 设备台数", "原工程 IRT 伺服轴数", "期望迁移后 CPU 型号",
        "期望迁移后固件", "迁移后打算怎么配 PROFINET",
        "迁移后设备打算怎么处理", "结论", "备注"]
ORDER = ["seg", "src", "method", "cpu", "saved", "used", "rt", "irt",
         "wantmodel", "wantfw", "howconfig", "devices", "verdict", "note"]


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
            code = pn_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(PN\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = pn_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", src="V2.8", method="打开", cpu="ST40/SR40", saved="不适用",
            used="用了", rt="4", irt="0", wantmodel="保持原型号", wantfw="V3.0",
            howconfig="用硬件网络拓扑", devices="自动带过来", verdict="正常",
            note="")

# 低版本那一支：V2.7 及更早 + 在 2.8 里保存过
LOW = dict(src="V2.7 及更早", saved="保存过")


def r(*args: str, **kw):
    """一条移植行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


def rl(*args: str, **kw):
    """低版本那一支的移植行。"""
    m = dict(BASE)
    m.update(LOW)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四个源版本加不确定",
      pn_chk.SRC_VERSIONS == ("V2.7 及更早", "V2.8", "V3.0", "不确定"),
      str(pn_chk.SRC_VERSIONS))
check("可迁版本是 V2.8 与 V3.0",
      pn_chk.MIGRATABLE_FROM == ("V2.8", "V3.0"), str(pn_chk.MIGRATABLE_FROM))
check("官方三格都写 V2.8 组态",
      pn_chk.PN_DOCUMENTED_SRC == "V2.8", pn_chk.PN_DOCUMENTED_SRC)
check("三种迁移方式", pn_chk.METHODS == ("打开", "迁移", "不确定"),
      str(pn_chk.METHODS))
check("2.8 保存四档",
      pn_chk.SAVED28 == ("保存过", "没保存过", "不适用", "不确定"),
      str(pn_chk.SAVED28))
check("七个 CPU 档", len(pn_chk.CPUS) == 7, str(pn_chk.CPUS))
check("经济型归一档", "经济型 CR" in pn_chk.CPUS, str(pn_chk.CPUS))
check("标准型 20/30 两档",
      pn_chk.STD_20_30 == ("ST20/SR20", "ST30/SR30"), str(pn_chk.STD_20_30))
check("标准型 40/60 两档",
      pn_chk.STD_40_60 == ("ST40/SR40", "ST60/SR60"), str(pn_chk.STD_40_60))
check("向导有无三档", pn_chk.USED == ("用了", "没用", "不确定"),
      str(pn_chk.USED))
check("期望型号两档",
      pn_chk.WANT_MODELS == ("保持原型号", "ST32", "不确定"),
      str(pn_chk.WANT_MODELS))
check("期望固件两档", pn_chk.WANT_FWS == ("V3.0", "V3.2", "不确定"),
      str(pn_chk.WANT_FWS))
check("配网方式两档",
      pn_chk.HOWCONFIGS == ("用硬件网络拓扑", "还想用旧向导", "不确定"),
      str(pn_chk.HOWCONFIGS))
check("设备预期两档",
      pn_chk.DEVICES == ("自动带过来", "以为要重新加", "不确定"),
      str(pn_chk.DEVICES))
check("RT 上限 10", pn_chk.MAX_RT == 10, str(pn_chk.MAX_RT))
check("IRT 上限 8", pn_chk.MAX_IRT == 8, str(pn_chk.MAX_IRT))
check("九条码", len(pn_chk.CHECK_CODES) == 9, str(pn_chk.CHECK_CODES))
check("码是 PN0 到 PN8",
      pn_chk.CHECK_CODES == tuple(f"PN{i}" for i in range(9)))
check("PN0 到 PN7 是 ERROR",
      all(pn_chk.SEVERITY[f"PN{i}"] == "ERROR" for i in range(8)))
check("PN8 是 WARN", pn_chk.SEVERITY["PN8"] == "WARN")
check("八条 ERROR 一条 WARN",
      sum(1 for c in pn_chk.CHECK_CODES if pn_chk.SEVERITY[c] == "ERROR") == 8,
      str({c: pn_chk.SEVERITY[c] for c in pn_chk.CHECK_CODES}))
check("每个码都有说明",
      all(c in pn_chk._CODE_DESC for c in pn_chk.CHECK_CODES))
check("说明里没有 markdown 粗体",
      all("**" not in pn_chk._CODE_DESC[c] for c in pn_chk.CHECK_CODES))
check("说明里没有裸「盲区」",
      all("盲区" not in pn_chk._CODE_DESC[c] for c in pn_chk.CHECK_CODES))
check("BOUNDARY 十条", len(pn_chk.BOUNDARY) == 10, str(len(pn_chk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      all("盲区" not in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清拓扑归 profinet_map",
      any("profinet_map.py" in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清 P16 是同一个数字",
      any("P16" in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清 V3.0 没写",
      any("V3.0 建的工程" in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清 CR 不跨页套",
      any("不跨页套用" in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清 8 与 10 不推算合计",
      any("不推算合计" in b for b in pn_chk.BOUNDARY))
check("BOUNDARY 说清干净表退 0",
      any("干净表能退 0" in b for b in pn_chk.BOUNDARY))
check("十四列别名齐全", len(pn_chk.COL_ALIAS) == 14,
      str(len(pn_chk.COL_ALIAS)))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("源版本 V2.8", pn_chk.parse_src("V2.8")[0] == "V2.8")
check("源版本 2.8 不带 V 也认", pn_chk.parse_src("2.8")[0] == "V2.8")
check("源版本 V3.0", pn_chk.parse_src("V3.0")[0] == "V3.0")
check("源版本 V3 单独写算 V3.0", pn_chk.parse_src("V3")[0] == "V3.0")
check("源版本 2.7 算更早", pn_chk.parse_src("V2.7")[0] == "V2.7 及更早")
check("源版本 2.4 算更早", pn_chk.parse_src("2.4")[0] == "V2.7 及更早")
check("源版本不确定", pn_chk.parse_src("不确定")[0] == "不确定")
check("源版本认不出报错", pn_chk.parse_src("XP 时代")[1] is not None)
check("源版本留空返回空", pn_chk.parse_src("") == (None, None))

check("方式「打开」", pn_chk.parse_method("打开")[0] == "打开")
check("方式「迁移」", pn_chk.parse_method("迁移")[0] == "迁移")
check("方式 Ctrl+M 算迁移", pn_chk.parse_method("Ctrl+M")[0] == "迁移")
check("先打开再迁移算迁移",
      pn_chk.parse_method("先打开再迁移")[0] == "迁移")
check("方式认不出报错", pn_chk.parse_method("拖进去")[1] is not None)

check("CPU ST40/SR40", pn_chk.parse_cpu("ST40/SR40")[0] == "ST40/SR40")
check("CPU ST40 不带 SR 也认", pn_chk.parse_cpu("ST40")[0] == "ST40/SR40")
check("CPU 斜杠可省", pn_chk.parse_cpu("ST60SR60")[0] == "ST60/SR60")
check("CPU ST32 先于 ST30 判", pn_chk.parse_cpu("ST32")[0] == "ST32")
check("CPU ST30", pn_chk.parse_cpu("ST30")[0] == "ST30/SR30")
check("CPU CR40s 归经济型", pn_chk.parse_cpu("CR40s")[0] == "经济型 CR")
check("CPU CR40 归经济型", pn_chk.parse_cpu("CR40")[0] == "经济型 CR")
check("CPU 认不出报错", pn_chk.parse_cpu("S7-1200")[1] is not None)

check("2.8 保存「保存过」", pn_chk.parse_saved("保存过")[0] == "保存过")
check("「没保存过」不被「保存过」吃掉",
      pn_chk.parse_saved("没保存过")[0] == "没保存过")
check("「没在 2.8 里打开保存」",
      pn_chk.parse_saved("没在 2.8 里打开保存")[0] == "没保存过")
check("「不适用」", pn_chk.parse_saved("不适用")[0] == "不适用")
check("2.8 保存认不出报错", pn_chk.parse_saved("随便")[1] is not None)

check("向导「用了」", pn_chk.parse_used("用了")[0] == "用了")
check("「没用过」不被「用过」吃掉", pn_chk.parse_used("没用过")[0] == "没用")
check("「没有」算没用", pn_chk.parse_used("没有")[0] == "没用")
check("「配了」算用了", pn_chk.parse_used("配了")[0] == "用了")
check("向导有无认不出报错", pn_chk.parse_used("记不清")[1] is not None)

check("台数 4", pn_chk.parse_count("4")[0] == 4)
check("台数 10 台带单位", pn_chk.parse_count("10 台")[0] == 10)
check("台数 8 路", pn_chk.parse_count("8 路")[0] == 8)
check("台数 0 是合法值", pn_chk.parse_count("0")[0] == 0)
check("台数「几台」认不出", pn_chk.parse_count("几台")[1] is not None)
check("台数「4 台半」认不出", pn_chk.parse_count("4 台半")[1] is not None)
check("台数不确定", pn_chk.parse_count("不确定")[0] == "不确定")
check("台数留空返回空", pn_chk.parse_count("") == (None, None))

check("期望型号 ST32", pn_chk.parse_want_model("ST32")[0] == "ST32")
check("期望型号保持原样",
      pn_chk.parse_want_model("保持原型号")[0] == "保持原型号")
check("期望型号「不变」也认",
      pn_chk.parse_want_model("不变")[0] == "保持原型号")
check("期望型号认不出报错", pn_chk.parse_want_model("ST40")[1] is not None)

check("期望固件 V3.0", pn_chk.parse_want_fw("V3.0")[0] == "V3.0")
check("期望固件 V3.2", pn_chk.parse_want_fw("V3.2")[0] == "V3.2")
check("期望固件认不出报错", pn_chk.parse_want_fw("V4.0")[1] is not None)

check("配网「用硬件网络拓扑」",
      pn_chk.parse_howconfig("用硬件网络拓扑")[0] == "用硬件网络拓扑")
check("配网「拓扑视图」也算拓扑",
      pn_chk.parse_howconfig("拓扑视图")[0] == "用硬件网络拓扑")
check("配网「还想用旧向导」",
      pn_chk.parse_howconfig("还想用旧向导")[0] == "还想用旧向导")
check("「不用旧向导」归拓扑",
      pn_chk.parse_howconfig("不用旧向导")[0] == "用硬件网络拓扑")
check("配网方式认不出报错", pn_chk.parse_howconfig("随便")[1] is not None)

check("设备「自动带过来」",
      pn_chk.parse_devices("自动带过来")[0] == "自动带过来")
check("设备「以为要重新加」",
      pn_chk.parse_devices("以为要重新加")[0] == "以为要重新加")
check("「不用重新加」归自动带过来",
      pn_chk.parse_devices("不用重新加")[0] == "自动带过来")
check("设备预期认不出报错", pn_chk.parse_devices("看情况")[1] is not None)

check("结论正常", pn_chk.parse_verdict("正常")[0] == "正常")
check("结论有风险", pn_chk.parse_verdict("有风险")[0] == "有风险")
check("结论认不出报错", pn_chk.parse_verdict("再看看")[1] is not None)
check("布尔「是」", pn_chk.parse_bool("是") is True)
check("布尔「没有」", pn_chk.parse_bool("没有") is False)
check("布尔留空返回 None", pn_chk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r(method="拖进去")
check("PN0 方式认不出", codes(out) == {"PN0"}, out)
check("PN0 指出是哪一列", "迁移方式" in out, out)
code, out = r(rt="几台")
check("PN0 台数认不出", codes(out) == {"PN0"}, out)
code, out = r(howconfig="随便")
check("PN0 配网方式认不出", codes(out) == {"PN0"}, out)
code, out = r(devices="看情况")
check("PN0 设备预期认不出", codes(out) == {"PN0"}, out)
code, out = r(saved="随便")
check("PN0 2.8 保存认不出", codes(out) == {"PN0"}, out)

code, out = rl(saved="没保存过")
check("PN1 源版本太老没保存", codes(out) == {"PN1"}, out)
check("PN1 引官方原话", "需要在 2.8 版 中打开并保存" in out, out)
code, out = r(src="更早的版本", saved="没在 2.8 里打开保存")
check("PN1 另一条写法", codes(out) == {"PN1"}, out)
code, out = rl(saved="保存过")
check("PN1 保存过就不报", codes(out) == set(), out)

code, out = r(howconfig="还想用旧向导")
check("PN2 还想用旧向导", codes(out) == {"PN2"}, out)
check("PN2 引官方原话",
      "不再提供旧版的PROFINET向导，改由硬件网络拓扑来组态PROFINET 设备" in out,
      out)
check("PN2 说清不是找不到入口", "这条路没有了" in out, out)
code, out = r(howconfig="用 PROFINET 向导配")
check("PN2 另一种写法", codes(out) == {"PN2"}, out)
code, out = r(howconfig="用硬件网络拓扑")
check("PN2 用拓扑不报", codes(out) == set(), out)

code, out = r(method="迁移", wantmodel="保持原型号", wantfw="V3.2")
check("PN3 迁移却期望型号不变", codes(out) == {"PN3"}, out)
check("PN3 引官方原话", "CPU硬件类型变更为ST32" in out, out)
code, out = r(method="迁移", wantmodel="ST32", wantfw="V3.2")
check("PN3 期望 ST32 不报", codes(out) == set(), out)

code, out = r(wantfw="V3.2")
check("PN4 打开 40/60 期望 V3.2", codes(out) == {"PN4"}, out)
check("PN4 引官方原话", "固件版本替换为V3.0" in out, out)
code, out = r(cpu="ST60/SR60", wantfw="V3.2")
check("PN4 60 档也报", codes(out) == {"PN4"}, out)
code, out = r(wantfw="V3.0")
check("PN4 期望 V3.0 不报", codes(out) == set(), out)

code, out = r(cpu="ST30/SR30", wantmodel="ST32", wantfw="V3.0")
check("PN5 打开 20/30 期望 V3.0", codes(out) == {"PN5"}, out)
check("PN5 引官方原话", "固件版本替换为V3.2" in out, out)
code, out = r(cpu="ST20/SR20", wantmodel="保持原型号", wantfw="V3.2")
check("PN5 期望型号不变也报", codes(out) == {"PN5"}, out)
code, out = r(cpu="ST20/SR20", wantmodel="ST32", wantfw="V3.2")
check("PN5 期待正确时不报", codes(out) == set(), out)

code, out = r(rt="12")
check("PN6 RT 12 台", codes(out) == {"PN6"}, out)
check("PN6 引官方原话", "支持最多10路RT设备" in out, out)
code, out = r(rt="10")
check("PN6 正好 10 台不报", codes(out) == set(), out)
code, out = r(rt="11", irt="0")
check("PN6 11 台也报", codes(out) == {"PN6"}, out)

code, out = r(irt="9")
check("PN7 IRT 9 路", codes(out) == {"PN7"}, out)
check("PN7 引官方原话", "支持最多8路IRT伺服轴" in out, out)
code, out = r(irt="8")
check("PN7 正好 8 路不报", codes(out) == set(), out)
code, out = r(irt="10", rt="4")
check("PN7 10 路报 PN7 不报 PN6", codes(out) == {"PN7"}, out)

code, out = r(devices="以为要重新加")
check("PN8 以为要重新加", codes(out) == {"PN8"}, out)
check("PN8 引官方原话",
      "软件会自动将原PROFINET向导内容迁移到硬件网络拓扑当中" in out, out)
check("PN8 是 WARN", "[WARN] PN8" in out, out)
code, out = r(devices="自动带过来")
check("PN8 知道自动迁移不报", codes(out) == set(), out)

# ---------------------------------------------------------------- 4. 三个格子
print("--- 4. 三个格子 ---")
code, out = r()
check("打开 + 40/60 干净", codes(out) == set() and code == 0, str(code))
code, out = r(cpu="ST20/SR20", wantmodel="ST32", wantfw="V3.2")
check("打开 + 20/30 干净", codes(out) == set() and code == 0, str(code))
code, out = r(method="迁移", wantmodel="ST32", wantfw="V3.2")
check("迁移 + 标准型干净", codes(out) == set() and code == 0, str(code))
code, out = rl(method="迁移", wantmodel="ST32", wantfw="V3.2")
check("低版本 + 迁移也干净", codes(out) == set() and code == 0, str(code))
code, out = r(cpu="ST32", method="迁移", wantmodel="ST32", wantfw="V3.2")
check("ST32 再迁移干净", codes(out) == set() and code == 0, str(code))

# ---------------------------------------------------------------- 5. 判定顺序
print("--- 5. 判定顺序 ---")
code, out = rl(saved="没保存过", howconfig="还想用旧向导")
check("PN1 压在 PN2 前面", codes(out) == {"PN1"}, out)
code, out = r(howconfig="还想用旧向导", method="迁移", wantmodel="保持原型号")
check("PN2 压在 PN3 前面", codes(out) == {"PN2"}, out)
code, out = r(method="迁移", wantmodel="保持原型号", rt="12")
check("PN3 压在 PN6 前面", codes(out) == {"PN3"}, out)
code, out = r(wantfw="V3.2", rt="12")
check("PN4 压在 PN6 前面", codes(out) == {"PN4"}, out)
code, out = r(cpu="ST30/SR30", wantmodel="ST32", wantfw="V3.0", irt="9")
check("PN5 压在 PN7 前面", codes(out) == {"PN5"}, out)
code, out = r(rt="12", irt="9")
check("PN6 压在 PN7 前面", codes(out) == {"PN6"}, out)
code, out = r(irt="9", devices="以为要重新加")
check("PN7 压在 PN8 前面", codes(out) == {"PN7"}, out)
code, out = r(method="拖进去", rt="12")
check("PN0 压在所有码前面", codes(out) == {"PN0"}, out)

# ---------------------------------------------------------------- 6. 盲区
print("--- 6. 盲区 ---")
code, out = r(src="")
check("没填源版本落盲区", "没填工程创建版本" in out, out)
code, out = r(method="")
check("没填方式落盲区", "没填迁移方式" in out, out)
code, out = r(cpu="")
check("没填 CPU 落盲区", "没填源 CPU 型号" in out, out)
code, out = r(used="")
check("没填向导有无落盲区", "没填原工程有没有用 PROFINET 向导" in out, out)
code, out = r(rt="")
check("没填 RT 台数落盲区", "没填 RT 设备台数" in out, out)
code, out = r(irt="")
check("没填 IRT 轴数落盲区", "没填 IRT 伺服轴数" in out, out)
code, out = r(wantmodel="")
check("没填期望型号落盲区", "没填期望迁移后 CPU 型号" in out, out)
code, out = r(wantfw="")
check("没填期望固件落盲区", "没填期望迁移后固件" in out, out)
code, out = r(howconfig="")
check("没填配网方式落盲区", "没填迁移后打算怎么配 PROFINET" in out, out)
code, out = r(devices="")
check("没填设备预期落盲区", "没填迁移后设备打算怎么处理" in out, out)
code, out = r(verdict="")
check("没填结论落盲区", "没填结论" in out, out)
code, out = r(src="V3.0")
check("V3.0 工程落盲区", "三个格子全部以「V2.8 版组态的项目」开头" in out, out)
check("V3.0 工程不报错", codes(out) == set(), out)
code, out = r(cpu="CR40s")
check("经济型 CR 落盲区", "经济型 CR 一次都没提" in out, out)
check("CR 不报错", codes(out) == set(), out)
code, out = rl(saved="不适用")
check("V2.7 却填不适用落盲区", "两处对不上" in out, out)
code, out = r(used="没用", rt="3", irt="0", howconfig="", devices="")
check("没用向导却填了台数落盲区", "两处对不上" in out, out)
code, out = r(used="用了", rt="0", irt="0")
check("用了向导却 0 台 0 轴落盲区", "两处对不上" in out, out)
code, out = r(used="没用", rt="0", irt="0", howconfig="还想用旧向导")
check("没用向导却在说怎么配网落盲区", "两处对不上" in out, out)
check("这一条不报 PN2", codes(out) == set(), out)
code, out = r(src="不确定", method="不确定", cpu="不确定", used="不确定",
              wantmodel="不确定", wantfw="不确定", verdict="不确定")
check("多个不确定都落盲区",
      len([l for l in out.splitlines() if l.strip().startswith("·")]) >= 5, out)
check("盲区时退 2", code == 2, str(code))

# ---------------------------------------------------------------- 7. 没用 PROFINET
print("--- 7. 没用 PROFINET ---")
code, out = r(used="没用", rt="0", irt="0", howconfig="", devices="")
check("没用向导不追问配网方式", "没填迁移后打算怎么配 PROFINET" not in out, out)
check("没用向导不追问设备预期", "没填迁移后设备打算怎么处理" not in out, out)
check("没用向导不追问台数", "没填 RT 设备台数" not in out, out)
check("没用向导干净退 0", code == 0, str(code))
code, out = r(used="没用", rt="0", irt="0", howconfig="", devices="",
              src="V2.7 及更早", saved="没保存过")
check("没用向导也要过版本门槛", codes(out) == {"PN1"}, out)
code, out = r(used="没用", rt="0", irt="0", howconfig="", devices="",
              rt2="")
check("没用向导照样判型号规则", codes(out) == set(), out)
code, out = r()
check("全填齐不落盲区", "盲区（不是通过，是判不了）" not in out, out)
check("全填齐退 0", code == 0, str(code))

# ---------------------------------------------------------------- 8. 输出
print("--- 8. 输出 ---")
code, out = r()
check("干净表首行说三档计数", "核对 1 行，问题 0 条" in out, out.splitlines()[0])
check("干净表给一句结论", "迁移路径与期待自洽" in out, out)
check("干净表带边界段", "边界：" in out, out)
check("边界段逐条列出", all(b in out for b in pn_chk.BOUNDARY), out)

_mix = table(row(**{**BASE, "seg": "1", "devices": "以为要重新加"}),
             row(**{**BASE, "seg": "2", "src": "V2.7 及更早",
                    "saved": "没保存过"}))
code, out = run(_mix)
lines = out.splitlines()
first_err = next((i for i, l in enumerate(lines) if "[ERROR]" in l), -1)
first_warn = next((i for i, l in enumerate(lines) if "[WARN]" in l), -1)
check("ERROR 排在 WARN 前面", 0 <= first_err < first_warn,
      f"{first_err} / {first_warn}")

_many = [row(**{**BASE, "seg": str(i), "src": "V2.7 及更早",
                "saved": "没保存过"}) for i in (10, 2, 1)]
code, out = run(table(*_many))
nums = [int(x) for x in re.findall(r"第 (\d+) 行", out)]
check("行号按数字排", nums == sorted(nums), str(nums))

code, out = r("--json", rt="12")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", len(data["findings"]) == 1,
      str(len(data["findings"])))
check("--json 有 blind", isinstance(data["blind"], list))
check("--json 有 boundary", data["boundary"] == pn_chk.BOUNDARY)
check("--json 的严重度与常量一致",
      data["codes"] == {c: pn_chk.SEVERITY[c] for c in pn_chk.CHECK_CODES})
check("--json 的码名对得上",
      data["findings"][0]["code"] == "PN6", str(data["findings"][0]))

code, out = r("--map", rt="12")
check("--map 先打说明", "三个格子" in out, out[:80])
check("--map 之后仍打结果", "PN6" in out, out)

# ---------------------------------------------------------------- 9. demo 与 map
print("--- 9. demo 与 map ---")
code, out = call("demo")
rows = list(csv.DictReader(io.StringIO(out)))
check("demo 退 0", code == 0, str(code))
check("demo 四十行", len(rows) == 40, str(len(rows)))
check("demo 十四列", len(rows[0]) == 14, str(len(rows[0])))
check("demo 列名与表头一致", list(rows[0]) == COLS, str(list(rows[0])))

_demo = TMP / "demo.csv"
_demo.write_text(call("demo")[1], encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = pn_chk.main(["check", str(_demo)])
dout = buf.getvalue()
dcodes = codes(dout)
check("demo 覆盖全部九个码",
      dcodes == {f"PN{i}" for i in range(9)}, str(sorted(dcodes)))
check("demo 首行说 40 行", "核对 40 行" in dout, dout.splitlines()[0])
check("demo 有盲区十七条", "盲区 17 条" in dout, dout.splitlines()[0])
check("demo 有问题退 1", dcode == 1, str(dcode))

code, out = call("paths")
check("paths 退 0", code == 0, str(code))
check("paths 说三种结果", "三种 CPU 三种结果" in out, out)
check("paths 说打开 40/60 固件 V3.0", "替换为 V3.0" in out, out)
check("paths 说打开 20/30 变 ST32", "变更为 ST32" in out, out)
check("paths 说自动迁移", "自动迁进硬件网络拓扑" in out, out)
check("paths 说配网方式变了", "不再提供旧版 PROFINET 向导" in out, out)
check("paths 说三个视图", all(k in out for k in
                          ("拓扑视图", "设备视图", "拓扑比较")))
check("paths 说 IRT 8 路", "最多 8 路" in out, out)
check("paths 说 RT 10 台", "最多 10 台" in out, out)

code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 列出九条码", all(c in out for c in pn_chk.CHECK_CODES))
check("map 说清三个格子", "三个格子" in out, out)
check("map 说清两个不变", "两个不变" in out, out)
check("map 说清判定先后",
      "PN0 -> PN1 -> PN2 -> PN3 -> PN4 -> PN5 -> PN6 -> PN7 -> PN8" in out, out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out, out)
check("map 写清只读", "不读工程、不连设备、不改组态" in out, out)
check("map 说清分工", "profinet_map.py" in out, out)
check("map 里没有 markdown 粗体", "**" not in out,
      [ln for ln in out.splitlines() if "**" in ln][:3])

# ---------------------------------------------------------------- 10. 读表
print("--- 10. 读表 ---")
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pn_chk.main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
check("空文件说清原因", "没有内容" in buf.getvalue(), buf.getvalue())

p = TMP / "head.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pn_chk.main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
check("只有表头说清原因", "没有数据行" in buf.getvalue(), buf.getvalue())

p = TMP / "miss.csv"
p.write_text("段号,备注\n1,x\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pn_chk.main(["check", str(p)])
check("缺列退 3", code == 3, str(code))
check("缺列点名中文列名", "源 CPU 型号" in buf.getvalue(), buf.getvalue())
check("缺列指路 map", "map" in buf.getvalue(), buf.getvalue())

code, out = run(table(row(**BASE)), enc="gbk")
check("gbk 也能读", code == 0, out)
code, out = run("\ufeff" + table(row(**BASE)))
check("BOM 也能读", code == 0, out)

_alt = ["1", "2.8", "打开", "ST40", "不适用", "用了", "4", "0", "不变",
        "3.0", "拓扑", "自动", "正常", ""]
p = TMP / "alt.csv"
p.write_text("序号,源版本,怎么迁,CPU,2.8 保存,有没有用向导,RT 台数,IRT 轴数,"
             "期望型号,期望固件,怎么配网,设备怎么办,判断,补充\n"
             + ",".join(_alt) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pn_chk.main(["check", str(p)])
check("别名列名也认", code == 0, buf.getvalue())

code, out = run(table(row(**{**BASE, "seg": ""})))
check("段号留空按行号算", code == 0, out)

p = TMP / "nofile.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = pn_chk.main(["check", str(p)])
check("文件不存在退 3", code == 3, str(code))

# ---------------------------------------------------------------- 11. 文档
print("--- 11. 文档 ---")
heads = re.findall(r"^## (.+)$", DOC, re.M)
check("十个二级标题", len(heads) == 10, str(heads))
check("第一节是这一层管什么", "这一层管什么" in heads[0], heads[0])
check("有一节讲三个格子", any("三个格子" in h for h in heads), str(heads))
check("有一节讲配网方式", any("配网方式" in h for h in heads), str(heads))
check("有一节讲不用重加设备", any("不用重加" in h for h in heads), str(heads))
check("有一节讲能力上限", any("能力上限" in h for h in heads), str(heads))
check("有一节讲三个视图", any("三个视图" in h for h in heads), str(heads))
check("有一节讲与 profinet_map 的分工",
      any("profinet_map.py" in h for h in heads), str(heads))
check("有一节列九条码", any("PN 九条" in h for h in heads), str(heads))
check("有一节讲判定先后", any("判定先后" in h for h in heads), str(heads))
check("最后一节讲不判什么", "不判什么" in heads[-1], heads[-1])

check("文档里的码表九行",
      len(re.findall(r"^\| PN\d \|", DOC, re.M)) == 9,
      str(re.findall(r"^\| (PN\d) \|", DOC, re.M)))
for c in pn_chk.CHECK_CODES:
    m = re.search(rf"^\| {c} \| (\w+) \|", DOC, re.M)
    check(f"文档里 {c} 的级别与常量一致",
          m is not None and m.group(1) == pn_chk.SEVERITY[c],
          m.group(1) if m else "缺行")

for quote in ("STEP7 Micro/WIN SMART从V3.2版本开始，不再提供旧版的PROFINET向导，改由硬件网络拓扑来组态PROFINET 设备。",
              "CPU硬件类型不变，产品订货号变更，固件版本替换为V3.0",
              "CPU硬件类型变更为ST32，产品订货号变更，固件版本替换为V3.2",
              "软件会自动将原PROFINET向导内容迁移到硬件网络拓扑当中",
              "支持最多8路IRT伺服轴", "支持最多10路RT设备",
              "组态 PROFINET 网络拓扑", "允许您管理和配置 RT 设备",
              "能够比较当前在线网络与配置网络的差异"):
    check(f"文档引了官方原话：{quote[:14]}", quote in DOC, quote)

check("文档写清判定顺序",
      "PN0 → PN1 → PN2 → PN3 → PN4 → PN5 → PN6 → PN7 → PN8" in DOC)
check("文档写清退出码 2 不是通过", "退出码 2 不是通过" in DOC)
check("文档写清 PROFINET 页编号", "materialaggregation_5589" in DOC)
check("文档写清与 HSC 页的互补", "materialaggregation_5590" in DOC)
check("文档写清矩阵补的那一格", "S5589" in DOC)
check("文档写清 8 与 10 不推算合计", "不推算合计" in DOC)
check("文档是 CRLF",
      (ROOT / "references" / "g2-profinet-port.md").read_bytes().count(b"\r\n")
      > 100)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-profinet-port.md").read_bytes().count(b"\n")
      - (ROOT / "references" / "g2-profinet-port.md").read_bytes().count(b"\r\n")
      == 0)

# ---------------------------------------------------------------- 12. 只读
print("--- 12. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "subprocess" not in SRC and "os.system" not in SRC)
check("不读工程文件", ".smart" not in SRC.replace(".smart200", ""))
check("源码是纯 LF",
      (ROOT / "scripts" / "g2_profinet_port_check.py").read_bytes().count(b"\r\n")
      == 0)
check("没有第三方依赖",
      all(x not in SRC for x in ("import pandas", "import numpy",
                                 "import openpyxl")))

# ---------------------------------------------------------------- 汇总
print()
check("九个码全部被测试命中过",
      SEEN == {f"PN{i}" for i in range(9)}, str(sorted(SEEN)))
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
