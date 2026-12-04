#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_migrate_check.py —— G1 到 G2 工程迁移核对的回归（纯离线）。

钉十二类事：

1. **常量**：四个源版本、两个可迁版本、六个 CPU 档、两种迁移方式、四个目标、三档
   点数、四种信号板、三种老向导状态、四种运动控制打算、三种复核、六种期望结果、
   十条码与七 ERROR 三 WARN 的分布、九条 BOUNDARY、十六列别名齐全。
2. **解析**：源版本（`2.8` 先于 `2.7` 判、`V3` 单独写算 V3.0）、CPU（`ST32` 先于
   `ST30` 判、斜杠可省）、迁移方式（`Ctrl+M` 算迁移）、目标（`3.2` 先于 `ST32` 判）、
   点数（「不少于」不能被「少」吃掉）、信号板（`DT04` 归其他）、老向导（「没用过」
   不能被「用过」吃掉）、运动控制打算、复核、期望结果（`DP01` 先于别的判）、结论、
   布尔与留空。
3. **逐码**：MG0~MG9 每条单独命中一次，并核对文案引的官方原话。
4. **MG2 两条分支**：`ST20/SR20` 与 `ST30/SR30` 各报一次；`ST40` 用「打开」不报。
5. **MG4 带后面模块**：DP01 后面挂了模块时文案多一句「后面的模块也不迁」。
6. **互斥**：MG4 / MG5 / MG7 / MG8 / MG9 都读「期望结果」，同一行只报一条。
7. **判定顺序** MG0 → MG1 → MG2 → MG3 → MG4 → MG5 → MG6 → MG7 → MG8 → MG9，
   一行只报第一处（MG1 压 MG2、MG3 压 MG4、MG4 压 MG6、MG5 压 MG6）。
8. **盲区**：没填源版本 / CPU / 方式 / 目标 / 期望 / 点数 / DP01 / DP01 后面 / DP01
   之后的变量 / 信号板 / 老向导 / 打算 / 复核 / 结论，填「不确定」，以及「用了 DP01
   之后的变量却说没有 DP01」这种自相矛盾。
9. **留空不落盲区**：只在该列参与判定时才追问（点数、信号板、DP01 后面、打算）。
10. **输出**：干净表退 0、边界段逐条列、ERROR 排在 WARN 前、行号按数字排、`--json`
    与 `--map` 可用。
11. **demo 33 行**覆盖全部十个码并有十一条盲区；`paths` 打出两条路与六个窗口操作。
12. **读表**、**文档一致**、**只读**。

跑法：python tests/test_g2_migrate_check.py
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

import g2_migrate_check as mg_chk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-migrate.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_migrate_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="mgchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["段号", "源工程创建版本", "源 CPU 型号", "迁移方式", "目标 CPU 系列",
        "迁移后 CPU 点数", "源工程信号板", "源工程有 DP01",
        "DP01 后面还挂了模块", "用了 DP01 之后的 I/O 变量",
        "用过老运动控制向导", "迁移后运动控制打算", "迁移后复核系统块",
        "期望结果", "结论", "备注"]
ORDER = ["seg", "src", "cpu", "method", "target", "points", "sb", "dp01",
         "dp01after", "dp01vars", "mcused", "mcplan", "review", "expect",
         "verdict", "note"]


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
            code = mg_chk.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(MG\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = mg_chk.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


BASE = dict(seg="1", src="V2.8", cpu="ST40/SR40", method="迁移",
            target="G2 V3.1 ST32", points="不少于原来的", sb="无", dp01="否",
            dp01after="否", dp01vars="否", mcused="没用过",
            mcplan="换成新运动控制", review="复核了", expect="迁完就能直接用",
            verdict="正常", note="")


def r(*args: str, **kw):
    """一条迁移行。"""
    m = dict(BASE)
    m.update(kw)
    return run(table(row(**m)), *args)


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("四个源版本加不确定",
      mg_chk.SRC_VERSIONS == ("V2.7 及更早", "V2.8", "V3.0", "不确定"),
      str(mg_chk.SRC_VERSIONS))
check("可迁版本是 V2.8 与 V3.0",
      mg_chk.MIGRATABLE_FROM == ("V2.8", "V3.0"), str(mg_chk.MIGRATABLE_FROM))
check("六个 CPU 档",
      len(mg_chk.CPUS) == 6, str(mg_chk.CPUS))
check("小点数 CPU 是 20/30 两档",
      mg_chk.SMALL_CPUS == ("ST20/SR20", "ST30/SR30"), str(mg_chk.SMALL_CPUS))
check("两种迁移方式",
      mg_chk.METHODS == ("打开", "迁移", "不确定"), str(mg_chk.METHODS))
check("四个目标",
      len(mg_chk.TARGETS) == 4, str(mg_chk.TARGETS))
check("走「打开」的目标是 V3.0 固件 CPU",
      mg_chk.OPEN_TARGET == "V3.0 固件 CPU", mg_chk.OPEN_TARGET)
check("三档点数",
      mg_chk.POINTS == ("不少于原来的", "少于原来的", "不确定"),
      str(mg_chk.POINTS))
check("四种信号板",
      mg_chk.SB_KINDS == ("CM01", "其他信号板", "无", "不确定"),
      str(mg_chk.SB_KINDS))
check("老向导三种状态",
      mg_chk.MC_USED == ("用过", "没用过", "不确定"), str(mg_chk.MC_USED))
check("运动控制打算四档",
      len(mg_chk.MC_PLAN) == 4, str(mg_chk.MC_PLAN))
check("复核三档",
      mg_chk.REVIEW == ("复核了", "没复核", "不确定"), str(mg_chk.REVIEW))
check("六种期望结果",
      len(mg_chk.EXPECTS) == 6, str(mg_chk.EXPECTS))
check("结论三档",
      mg_chk.VERDICTS == ("正常", "有风险", "不确定"), str(mg_chk.VERDICTS))
check("十条码", len(mg_chk.CHECK_CODES) == 10, str(mg_chk.CHECK_CODES))
check("码是 MG0 到 MG9",
      mg_chk.CHECK_CODES == tuple(f"MG{i}" for i in range(10)))
check("MG0 是 ERROR", mg_chk.SEVERITY["MG0"] == "ERROR")
check("MG1 到 MG6 都是 ERROR",
      all(mg_chk.SEVERITY[f"MG{i}"] == "ERROR" for i in range(7)))
check("MG7 到 MG9 是 WARN",
      all(mg_chk.SEVERITY[f"MG{i}"] == "WARN" for i in range(7, 10)))
check("七条 ERROR 三条 WARN",
      sum(1 for c in mg_chk.CHECK_CODES if mg_chk.SEVERITY[c] == "ERROR") == 7,
      str({c: mg_chk.SEVERITY[c] for c in mg_chk.CHECK_CODES}))
check("每个码都有说明",
      all(c in mg_chk._CODE_DESC for c in mg_chk.CHECK_CODES))
check("说明里没有 markdown 粗体",
      all("**" not in mg_chk._CODE_DESC[c] for c in mg_chk.CHECK_CODES))
check("说明里没有裸「盲区」",
      all("盲区" not in mg_chk._CODE_DESC[c] for c in mg_chk.CHECK_CODES))
check("BOUNDARY 九条", len(mg_chk.BOUNDARY) == 9, str(len(mg_chk.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」",
      all("盲区" not in b for b in mg_chk.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      all("**" not in b for b in mg_chk.BOUNDARY))
check("BOUNDARY 说清离线看不到补几个模块",
      any("补几个模块" in b for b in mg_chk.BOUNDARY))
check("BOUNDARY 说清系统块要人工看",
      any("系统块" in b for b in mg_chk.BOUNDARY))
check("BOUNDARY 说清三页没取到正文",
      any("PROFINET 通信移植" in b for b in mg_chk.BOUNDARY))
check("BOUNDARY 说清退出 0 的条件",
      any("干净表能退 0" in b for b in mg_chk.BOUNDARY))
check("十六列别名齐全", len(mg_chk.COL_ALIAS) == 16,
      str(len(mg_chk.COL_ALIAS)))

# ---------------------------------------------------------------- 2. 解析
print("--- 2. 解析 ---")
check("源版本 V2.8", mg_chk.parse_src("V2.8")[0] == "V2.8")
check("源版本 2.8 不带 V 也认", mg_chk.parse_src("2.8")[0] == "V2.8")
check("源版本 V3.0", mg_chk.parse_src("V3.0")[0] == "V3.0")
check("源版本 V3 单独写算 V3.0", mg_chk.parse_src("V3")[0] == "V3.0")
check("源版本 2.7 算更早", mg_chk.parse_src("V2.7")[0] == "V2.7 及更早")
check("源版本 2.5 算更早", mg_chk.parse_src("2.5")[0] == "V2.7 及更早")
check("源版本「更早」算更早", mg_chk.parse_src("更早")[0] == "V2.7 及更早")
check("源版本不确定", mg_chk.parse_src("不确定")[0] == "不确定")
check("源版本认不出报错", mg_chk.parse_src("XP 那会儿")[1] is not None)
check("源版本留空返回空", mg_chk.parse_src("") == (None, None))
check("CPU ST40/SR40", mg_chk.parse_cpu("ST40/SR40")[0] == "ST40/SR40")
check("CPU ST40 不带 SR 也认", mg_chk.parse_cpu("ST40")[0] == "ST40/SR40")
check("CPU 斜杠可省", mg_chk.parse_cpu("ST60SR60")[0] == "ST60/SR60")
check("CPU ST32 先于 ST30 判", mg_chk.parse_cpu("ST32")[0] == "ST32")
check("CPU ST30", mg_chk.parse_cpu("SR30")[0] == "ST30/SR30")
check("CPU ST30 写成 ST30 也认", mg_chk.parse_cpu("ST30")[0] == "ST30/SR30")
check("CPU SR20 也认", mg_chk.parse_cpu("SR20")[0] == "ST20/SR20")
check("CPU ST20", mg_chk.parse_cpu("ST20")[0] == "ST20/SR20")
check("CPU 认不出报错", mg_chk.parse_cpu("S7-1200")[1] is not None)
check("方式「打开」", mg_chk.parse_method("打开")[0] == "打开")
check("方式「迁移」", mg_chk.parse_method("迁移")[0] == "迁移")
check("方式 Ctrl+M 算迁移", mg_chk.parse_method("Ctrl+M")[0] == "迁移")
check("方式 Migrate 算迁移", mg_chk.parse_method("Migrate")[0] == "迁移")
check("方式认不出报错", mg_chk.parse_method("拖进去")[1] is not None)
check("目标 V3.0 固件 CPU", mg_chk.parse_target("V3.0 固件 CPU")[0]
      == "V3.0 固件 CPU")
check("目标 G2 V3.1 ST32", mg_chk.parse_target("G2 V3.1 ST32")[0]
      == "G2 V3.1 ST32")
check("目标只写 ST32 也认", mg_chk.parse_target("ST32")[0] == "G2 V3.1 ST32")
check("目标 G2 V3.2", mg_chk.parse_target("G2 V3.2")[0] == "G2 V3.2")
check("目标 3.2 先于 3.1 判", mg_chk.parse_target("V3.2")[0] == "G2 V3.2")
check("目标认不出报错", mg_chk.parse_target("随便哪台")[1] is not None)
check("点数「不少于」不被「少」吃掉",
      mg_chk.parse_points("不少于原来的")[0] == "不少于原来的")
check("点数「少于」", mg_chk.parse_points("少于原来的")[0] == "少于原来的")
check("点数「不够」算少于", mg_chk.parse_points("不够")[0] == "少于原来的")
check("点数「够」算不少于", mg_chk.parse_points("够")[0] == "不少于原来的")
check("信号板 CM01", mg_chk.parse_sb("CM01")[0] == "CM01")
check("信号板 DT04 归其他", mg_chk.parse_sb("DT04")[0] == "其他信号板")
check("信号板「无」", mg_chk.parse_sb("无")[0] == "无")
check("信号板认不出报错", mg_chk.parse_sb("插了块板")[1] is not None)
check("老向导「没用过」不被「用过」吃掉",
      mg_chk.parse_mc_used("没用过")[0] == "没用过")
check("老向导「用过」", mg_chk.parse_mc_used("用过")[0] == "用过")
check("打算「两个都要」", mg_chk.parse_mc_plan("两个都要")[0] == "两个都要")
check("打算「换成新运动控制」", mg_chk.parse_mc_plan("换成新的")[0]
      == "换成新运动控制")
check("打算「继续用老向导」", mg_chk.parse_mc_plan("继续用老向导")[0]
      == "继续用老向导")
check("复核「没复核」", mg_chk.parse_review("没复核")[0] == "没复核")
check("复核「查了」", mg_chk.parse_review("查了")[0] == "复核了")
check("期望 DP01", mg_chk.parse_expect("DP01 也一起迁过去")[0]
      == "DP01 也一起迁过去")
check("期望信号板", mg_chk.parse_expect("信号板配置都保留")[0]
      == "信号板配置都保留")
check("期望模块数", mg_chk.parse_expect("扩展模块数量不变")[0]
      == "扩展模块数量不变")
check("期望尺寸接线", mg_chk.parse_expect("安装尺寸和接线不变")[0]
      == "安装尺寸和接线不变")
check("期望直接用", mg_chk.parse_expect("迁完就能直接用")[0] == "迁完就能直接用")
check("期望认不出报错", mg_chk.parse_expect("别丢东西")[1] is not None)
check("只写 DP 不算 DP01", mg_chk.parse_expect("DP 口一起迁")[1] is not None)
check("结论正常", mg_chk.parse_verdict("正常")[0] == "正常")
check("结论有风险", mg_chk.parse_verdict("有风险")[0] == "有风险")
check("结论认不出报错", mg_chk.parse_verdict("再看看")[1] is not None)
check("布尔「是」", mg_chk.parse_bool("是") is True)
check("布尔「没有」", mg_chk.parse_bool("没有") is False)
check("布尔「挂了」算真", mg_chk.parse_bool("挂了") is True)
check("布尔留空返回 None", mg_chk.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 逐码
print("--- 3. 逐码 ---")
code, out = r(method="拖进去")
check("MG0 报认不出", codes(out) == {"MG0"}, out)
check("MG0 指出是哪一列", "迁移方式" in out, out)
code, out = r(src="XP 那会儿建的")
check("MG0 源版本认不出", codes(out) == {"MG0"}, out)
code, out = r(expect="别丢东西就行")
check("MG0 期望认不出", codes(out) == {"MG0"}, out)

code, out = r(src="V2.7 及更早")
check("MG1 源版本太老", codes(out) == {"MG1"}, out)
check("MG1 引官方原话", "需要在 2.8 版中打开并保存" in out, out)
code, out = r(src="更早的版本")
check("MG1 另一条分支", codes(out) == {"MG1"}, out)

code, out = r(cpu="ST20/SR20", method="打开")
check("MG2 小点数 CPU 用打开", codes(out) == {"MG2"}, out)
check("MG2 引官方原话", "不会弹出迁移窗口" in out, out)
check("MG2 点出会清空配置", "清空系统块的信号板/扩展模块配置" in out, out)
code, out = r(cpu="SR30", method="打开")
check("MG2 ST30 也算小点数", codes(out) == {"MG2"}, out)
code, out = r(cpu="ST40/SR40", method="打开")
check("MG2 大点数 CPU 用打开不报", codes(out) == set(), out)

code, out = r(target="V3.0 固件 CPU", method="迁移")
check("MG3 目标与按钮对不上", codes(out) == {"MG3"}, out)
check("MG3 引官方原话", "若为前者" in out, out)
code, out = r(target="V3.0 固件 CPU", method="打开")
check("MG3 目标对得上不报", codes(out) == set(), out)

code, out = r(dp01="是", expect="DP01 也一起迁过去")
check("MG4 DP01 不再支持", codes(out) == {"MG4"}, out)
check("MG4 引官方原话", "仅迁移 DP01 之前的模块" in out, out)
code, out = r(dp01="是", dp01after="是", dp01vars="是",
              expect="DP01 也一起迁过去")
check("MG4 带后面模块时多一句", "DP01 后面挂的模块也不迁" in out, out)
code, out = r(dp01="否", expect="DP01 也一起迁过去")
check("MG4 没有 DP01 就不报", codes(out) == set(), out)

code, out = r(dp01="是", dp01after="是", dp01vars="是",
              expect="迁完就能直接用")
check("MG5 用了被删变量", codes(out) == {"MG5"}, out)
check("MG5 引官方原话", "将导致编译错误" in out, out)

code, out = r(mcused="用过", mcplan="两个都要")
check("MG6 两条路都要", codes(out) == {"MG6"}, out)
check("MG6 引官方原话", "不能同时使用" in out, out)
code, out = r(mcused="用过", mcplan="继续用老向导")
check("MG6 只走老向导不报", codes(out) == set(), out)
code, out = r(mcused="用过", mcplan="换成新运动控制")
check("MG6 整体换成新的不报", codes(out) == set(), out)

code, out = r(sb="其他信号板", expect="信号板配置都保留")
check("MG7 非 CM01 信号板", codes(out) == {"MG7"}, out)
check("MG7 引官方原话", "仅支持 CM01 模块的迁移" in out, out)
code, out = r(sb="CM01", expect="信号板配置都保留")
check("MG7 CM01 能迁不报", codes(out) == set(), out)

code, out = r(points="少于原来的", expect="扩展模块数量不变")
check("MG8 点数变少", codes(out) == {"MG8"}, out)
check("MG8 引官方原话", "自动添加足够的扩展模块" in out, out)
code, out = r(points="不少于原来的", expect="扩展模块数量不变")
check("MG8 点数够时不报", codes(out) == set(), out)

code, out = r(expect="安装尺寸和接线不变")
check("MG9 尺寸接线", codes(out) == {"MG9"}, out)
check("MG9 引官方原话", "直插式快速连接端子" in out, out)
check("MG9 给出 G2 尺寸", "140 mm" in out, out)
check("MG9 给出 G1 尺寸", "200 mm" in out, out)

# ---------------------------------------------------------------- 4. 互斥
print("--- 4. 互斥 ---")
code, out = r(expect="DP01 也一起迁过去", dp01="是", dp01vars="是",
              points="少于原来的", sb="其他信号板")
check("期望结果单值只报 MG4", codes(out) == {"MG4"}, out)
code, out = r(expect="信号板配置都保留", sb="其他信号板", points="少于原来的")
check("信号板期望只报 MG7", codes(out) == {"MG7"}, out)
code, out = r(expect="扩展模块数量不变", points="少于原来的")
check("模块数期望只报 MG8", codes(out) == {"MG8"}, out)
code, out = r(expect="安装尺寸和接线不变", sb="其他信号板")
check("尺寸期望只报 MG9", codes(out) == {"MG9"}, out)

# ---------------------------------------------------------------- 5. 判定顺序
print("--- 5. 判定顺序 ---")
code, out = r(src="V2.7 及更早", cpu="ST20/SR20", method="打开")
check("MG1 压在 MG2 前面", codes(out) == {"MG1"}, out)
code, out = r(target="V3.0 固件 CPU", method="迁移", dp01="是",
              expect="DP01 也一起迁过去")
check("MG3 压在 MG4 前面", codes(out) == {"MG3"}, out)
code, out = r(dp01="是", dp01vars="是", expect="DP01 也一起迁过去",
              mcused="用过", mcplan="两个都要")
check("MG4 压在 MG6 前面", codes(out) == {"MG4"}, out)
code, out = r(dp01="是", dp01vars="是", expect="迁完就能直接用",
              mcused="用过", mcplan="两个都要")
check("MG5 压在 MG6 前面", codes(out) == {"MG5"}, out)
code, out = r(mcused="用过", mcplan="两个都要", sb="其他信号板",
              expect="信号板配置都保留")
check("MG6 压在 MG7 前面", codes(out) == {"MG6"}, out)
code, out = r(src="V2.7 及更早", method="拖进去")
check("MG0 压在 MG1 前面", codes(out) == {"MG0"}, out)
code, out = r(method="拖进去", dp01="是", expect="DP01 也一起迁过去")
check("MG0 压在所有码前面", codes(out) == {"MG0"}, out)

# ---------------------------------------------------------------- 6. 盲区
print("--- 6. 盲区 ---")
code, out = r(src="")
check("没填源版本落盲区", "没填源工程创建版本" in out, out)
code, out = r(cpu="")
check("没填 CPU 落盲区", "没填源 CPU 型号" in out, out)
code, out = r(method="")
check("没填方式落盲区", "没填迁移方式" in out, out)
code, out = r(target="")
check("没填目标落盲区", "没填目标 CPU 系列" in out, out)
code, out = r(expect="")
check("没填期望落盲区", "没填期望结果" in out, out)
code, out = r(review="没复核")
check("没复核系统块落盲区", "没复核系统块" in out, out)
check("盲区引官方原话", "请在新工程内检查系统块配置" in out, out)
code, out = r(review="不确定")
check("复核填不确定落盲区", "复核系统块填了不确定" in out, out)
code, out = r(dp01="")
check("没填 DP01 落盲区", "没填源工程有没有 DP01" in out, out)
code, out = r(dp01="是", dp01after="", dp01vars="")
check("DP01 后面没填落盲区", "没填 DP01 后面还挂了模块没有" in out, out)
check("DP01 变量没填落盲区", "没填用没用 DP01 之后的 I/O 变量" in out, out)
code, out = r(dp01vars="是", dp01="否")
check("两处对不上落盲区", "两处对不上" in out, out)
check("两处对不上不报 MG5", codes(out) == set(), out)
code, out = r(points="", expect="扩展模块数量不变")
check("模块数期望缺点数落盲区", "没填迁移后 CPU 点数" in out, out)
code, out = r(sb="", expect="信号板配置都保留")
check("信号板期望缺型号落盲区", "没填源工程信号板型号" in out, out)
code, out = r(mcused="")
check("没填老向导落盲区", "没填用没用过老运动控制向导" in out, out)
code, out = r(mcused="不确定")
check("老向导填不确定落盲区", "老向导填了不确定" in out, out)
code, out = r(mcused="用过", mcplan="")
check("用过向导却没填打算落盲区", "没填迁移后运动控制打算" in out, out)
code, out = r(verdict="")
check("没填结论落盲区", "没填结论" in out, out)
code, out = r(verdict="不确定")
check("结论填不确定落盲区", "结论填了不确定" in out, out)
code, out = r(src="不确定", cpu="不确定", method="不确定", target="不确定",
              expect="不确定")
check("五个不确定都落盲区", len([l for l in out.splitlines()
                              if l.strip().startswith("·")]) >= 5, out)
check("盲区时退 2", code == 2, str(code))

# ---------------------------------------------------------------- 7. 留空不落盲区
print("--- 7. 留空不落盲区 ---")
code, out = r(points="")
check("点数留空不追问", "没填迁移后 CPU 点数" not in out, out)
code, out = r(sb="")
check("信号板留空不追问", "没填源工程信号板型号" not in out, out)
code, out = r(dp01="否", dp01after="", dp01vars="")
check("没有 DP01 时不追问后面", "DP01 后面还挂了模块" not in out, out)
code, out = r(mcused="没用过", mcplan="")
check("没用过向导时不追问打算", "没填迁移后运动控制打算" not in out, out)
code, out = r()
check("全填齐不落盲区", "盲区（不是通过，是判不了）" not in out, out)
check("全填齐退 0", code == 0, str(code))

# ---------------------------------------------------------------- 8. 输出
print("--- 8. 输出 ---")
code, out = r()
check("干净表首行说三档计数", "核对 1 行，问题 0 条" in out, out.splitlines()[0])
check("干净表给一句结论", "迁移方式与期待自洽" in out, out)
check("干净表带边界段", "边界：" in out, out)
check("边界段逐条列出", all(b in out for b in mg_chk.BOUNDARY), out)

_mix = table(row(**{**BASE, "seg": "1", "expect": "安装尺寸和接线不变"}),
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
check("--json 有 boundary", data["boundary"] == mg_chk.BOUNDARY)
check("--json 的严重度与常量一致",
      data["codes"] == {c: mg_chk.SEVERITY[c] for c in mg_chk.CHECK_CODES})
check("--json 的码名对得上",
      data["findings"][0]["code"] == "MG1", str(data["findings"][0]))

code, out = r("--map", src="V2.7 及更早")
check("--map 先打说明", "两条路" in out, out[:80])
check("--map 之后仍打结果", "MG1" in out, out)

# ---------------------------------------------------------------- 9. demo 与 map
print("--- 9. demo 与 map ---")
code, out = call("demo")
rows = list(csv.DictReader(io.StringIO(out)))
check("demo 退 0", code == 0, str(code))
check("demo 三十三行", len(rows) == 33, str(len(rows)))
check("demo 十六列", len(rows[0]) == 16, str(len(rows[0])))
check("demo 列名与表头一致", list(rows[0]) == COLS, str(list(rows[0])))

code, out = call("check")
check("check 缺参数报错", code != 0, str(code))

_demo = TMP / "demo.csv"
_demo.write_text(call("demo")[1], encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    dcode = mg_chk.main(["check", str(_demo)])
dout = buf.getvalue()
dcodes = codes(dout)
check("demo 覆盖全部十个码",
      dcodes == {f"MG{i}" for i in range(10)}, str(sorted(dcodes)))
check("demo 首行说 33 行", "核对 33 行" in dout, dout.splitlines()[0])
check("demo 有盲区十一条", "盲区 11 条" in dout, dout.splitlines()[0])
check("demo 有问题退 1", dcode == 1, str(dcode))

code, out = call("paths")
check("paths 退 0", code == 0, str(code))
check("paths 说两条路", "两条迁移路径" in out, out)
check("paths 说打开用于 V3.0 固件", "目标 V3.0 固件 CPU" in out, out)
check("paths 说迁移用于 ST32", "目标 G2 ST32" in out, out)
check("paths 列六个窗口操作", all(k in out for k in
                              ("迁移后模块", "删除", "插入", "重置所有",
                               "迁移", "取消")), out)
check("paths 说迁完必做", "检查系统块配置" in out, out)

code, out = call("map")
check("map 退 0", code == 0, str(code))
check("map 列出十条码", all(c in out for c in mg_chk.CHECK_CODES))
check("map 说清两条路", "若为前者" in out, out)
check("map 说清最大的坑", "不建议使用" in out, out)
check("map 说清会丢什么", "会丢东西的地方" in out, out)
check("map 说清运动控制不能同时用", "不能同时使用" in out, out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out, out)
check("map 写清只读", "不读工程、不连设备、不改组态" in out, out)
check("map 里没有 markdown 粗体", "**" not in out,
      [ln for ln in out.splitlines() if "**" in ln][:3])

# ---------------------------------------------------------------- 10. 读表
print("--- 10. 读表 ---")
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = mg_chk.main(["check", str(p)])
check("空文件退 3", code == 3, str(code))
check("空文件说清原因", "没有内容" in buf.getvalue(), buf.getvalue())

p = TMP / "head.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = mg_chk.main(["check", str(p)])
check("只有表头退 3", code == 3, str(code))
check("只有表头说清原因", "没有数据行" in buf.getvalue(), buf.getvalue())

p = TMP / "miss.csv"
p.write_text("段号,备注\n1,x\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = mg_chk.main(["check", str(p)])
check("缺列退 3", code == 3, str(code))
check("缺列点名中文列名", "源工程创建版本" in buf.getvalue(), buf.getvalue())
check("缺列指路 map", "map" in buf.getvalue(), buf.getvalue())

code, out = run(table(row(**BASE)), enc="gbk")
check("gbk 也能读", code == 0, out)
code, out = run("\ufeff" + table(row(**BASE)))
check("BOM 也能读", code == 0, out)

_alt = ["1", "2.8", "ST40", "迁移", "ST32", "够", "没有", "没有", "没有",
        "没有", "没用过", "换成新的", "查了", "直接就能用", "正常", ""]
p = TMP / "alt.csv"
p.write_text("序号,源版本,CPU,怎么迁,迁到哪,点数,信号板,有没有 DP01,"
             "DP01 后面,用了被删的变量,老向导,运动控制打算,复核,期待,判断,补充\n"
             + ",".join(_alt) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = mg_chk.main(["check", str(p)])
check("别名列名也认", code == 0, buf.getvalue())

code, out = run(table(row(**{**BASE, "seg": ""})))
check("段号留空按行号算", code == 0, out)

p = TMP / "nofile.csv"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = mg_chk.main(["check", str(p)])
check("文件不存在退 3", code == 3, str(code))

# ---------------------------------------------------------------- 11. 文档
print("--- 11. 文档 ---")
heads = re.findall(r"^## (.+)$", DOC, re.M)
check("十三个二级标题", len(heads) == 13, str(heads))
check("第一节是这一层管什么", "这一层管什么" in heads[0], heads[0])
check("有一节讲两条路", any("两条路" in h for h in heads), str(heads))
check("有一节讲源版本门槛", any("源版本门槛" in h for h in heads), str(heads))
check("有一节讲小点数 CPU 的坑", any("不建议" in h for h in heads), str(heads))
check("有一节讲迁移窗口", any("六个操作" in h for h in heads), str(heads))
check("有一节讲模块三张账", any("三张账" in h for h in heads), str(heads))
check("有一节讲 DP01", any("DP01" in h for h in heads), str(heads))
check("有一节讲参数对比", any("参数对比" in h for h in heads), str(heads))
check("有一节讲尺寸接线", any("安装尺寸" in h for h in heads), str(heads))
check("有一节列十条码", any("MG 十条" in h for h in heads), str(heads))
check("有一节讲判定先后", any("判定先后" in h for h in heads), str(heads))
check("最后一节讲不判什么", "不判什么" in heads[-1], heads[-1])

check("文档里的码表十行",
      len(re.findall(r"^\| MG\d \|", DOC, re.M)) == 10,
      str(re.findall(r"^\| (MG\d) \|", DOC, re.M)))
for c in mg_chk.CHECK_CODES:
    m = re.search(rf"^\| {c} \| (\w+) \|", DOC, re.M)
    check(f"文档里 {c} 的级别与常量一致",
          m is not None and m.group(1) == mg_chk.SEVERITY[c],
          m.group(1) if m else "缺行")

for quote in ("若为前者", "不建议使用这种方式", "不会弹出迁移窗口",
              "仅迁移 DP01 之前的模块", "将导致编译错误",
              "不能同时使用", "仅支持 CM01 模块的迁移",
              "自动添加足够的扩展模块", "直插式快速连接端子",
              "完成工程迁移后，请在新工程内检查系统块配置"):
    check(f"文档引了官方原话：{quote[:12]}", quote in DOC, quote)

check("文档写清判定顺序",
      "MG0 → MG1 → MG2 → MG3 → MG4 → MG5 → MG6 → MG7 → MG8 → MG9" in DOC)
check("文档写清退出码 2 不是通过", "退出码 2 不是通过" in DOC)
check("文档写清两处页面编号",
      "materialaggregation_5484" in DOC and "materialaggregation_5485" in DOC)
check("文档写清 V2.X 迁移页编号", "materialaggregation_3636" in DOC)
check("文档是 CRLF",
      (ROOT / "references" / "g2-migrate.md").read_bytes().count(b"\r\n") > 100)
check("文档没有裸 LF",
      (ROOT / "references" / "g2-migrate.md").read_bytes().count(b"\n")
      - (ROOT / "references" / "g2-migrate.md").read_bytes().count(b"\r\n")
      == 0)

# ---------------------------------------------------------------- 12. 只读
print("--- 12. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("不连设备", "snap7" not in SRC and "smart200_mcp" not in SRC)
check("不改组态", "subprocess" not in SRC and "os.system" not in SRC)
check("不读工程文件", ".smart" not in SRC.replace(".smart200", ""))
check("源码是纯 LF",
      (ROOT / "scripts" / "g2_migrate_check.py").read_bytes().count(b"\r\n")
      == 0)
check("没有第三方依赖",
      all(x not in SRC for x in ("import pandas", "import numpy",
                                 "import openpyxl")))

# ---------------------------------------------------------------- 汇总
print()
check("十个码全部被测试命中过",
      SEEN == {f"MG{i}" for i in range(10)}, str(sorted(SEEN)))
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
