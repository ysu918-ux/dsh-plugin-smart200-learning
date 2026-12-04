#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_udt_array_check.py —— UDT 与数组的回归（纯离线）。

钉十类事：

1. 常量：三档版本、五种类型、四种嵌套、四种维度、三种下标起点、四种编译、六种结果、
   十条码且只有 UD7 是 WARN、九种元素类型、两条数值上限、八条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：每个字段的正反例，重点钉子串陷阱——`V3.0以下` 里含 `3.0`、`都不用` 里含 `都`、
   `UDT加数组` 里同时含 UDT 与 数组、`不超过4层` 里含 `超过`、`没重新编译` 里含 `重新编译`、
   `DINT` 里含 `INT`、`不正常` 里含 `正常`。
3. 逐码：UD0~UD9 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：元素数 10240 过、10241 不过；最大下标 = 元素数 - 1 过、= 元素数 不过。
5. 不误伤：干净行退 0；UDT 行不报数组的码；数组行不报 UDT 的码；`没改过` 不报 UD7。
6. 判不了：版本、类型、嵌套、维度、元素数、下标、最大下标、元素类型、编译、结果各一条；
   八项都对但结果不对时报判不了而不是猜一个码。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后。
8. demo：二十九行、二十四条问题、五条判不了、十条码全覆盖、只有 UD7 是 WARN。
9. 读表：别名表头、gbk、BOM、空对象名兜底。
10. 文档一致、只读、编码（脚本纯 LF、参考页 CRLF）。

跑法：python tests/test_udt_array_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import udt_array_check as ud  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "udt-array.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "udt_array_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="udchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "软件版本", "用的类型", "UDT嵌套层数", "数组维度", "数组元素数",
        "下标起点", "用到的最大下标", "元素类型", "改了UDT后", "结果", "结论", "备注"]
ORDER = ["obj", "ver", "kind", "depth", "dim", "count", "base", "maxidx",
         "etype", "sync", "result", "verdict", "note"]

BASE = dict(obj="设备A", ver="V3.0及以上", kind="只用数组", depth="没嵌套",
            dim="一维", count="12", base="从0开始", maxidx="11", etype="REAL",
            sync="没改过", result="一切正常", verdict="有风险", note="")


def row(**kw) -> list[str]:
    m = {k: "" for k in ORDER}
    m.update(BASE)
    m.update(kw)
    return [m[k] for k in ORDER]


def csv_text(rows: list[list[str]], header: list[str] | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header if header is not None else COLS)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def write(rows: list[list[str]], header: list[str] | None = None,
          raw: str | None = None) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_text(raw if raw is not None else csv_text(rows, header),
                 encoding="utf-8")
    return p


def run(rows: list[list[str]], header: list[str] | None = None):
    rs, err = ud.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = ud.check(rs)
    return f, b, ""


def codes(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [f"<load error: {err}>"]
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows: list[list[str]]) -> str:
    f, b, err = run(rows)
    if err:
        return err
    return " | ".join(x["text"] for x in f)


def blinds(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [err]
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = ud.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("三档版本", ud.VERS == ("V3.0及以上", "V2.x及以下", "不确定"), str(ud.VERS))
check("五种类型", len(ud.KINDS) == 5, str(ud.KINDS))
check("四种嵌套", ud.DEPTHS == ("4层以内", "超过4层", "没嵌套", "不确定"),
      str(ud.DEPTHS))
check("四种维度", ud.DIMS == ("一维", "二维及以上", "没数组", "不确定"),
      str(ud.DIMS))
check("三种下标起点", ud.BASES == ("从0开始", "从1开始", "不确定"), str(ud.BASES))
check("四种编译", len(ud.SYNCS) == 4, str(ud.SYNCS))
check("六种结果", len(ud.RESULTS) == 6, str(ud.RESULTS))
check("十条码", ud.CHECK_CODES == tuple(f"UD{i}" for i in range(10)),
      str(ud.CHECK_CODES))
check("只有 UD7 是 WARN",
      [c for c in ud.CHECK_CODES if ud.SEVERITY[c] != "ERROR"] == ["UD7"],
      str([c for c in ud.CHECK_CODES if ud.SEVERITY[c] != "ERROR"]))
check("UD7 的严重度是 WARN", ud.SEVERITY["UD7"] == "WARN")
check("九种元素类型", ud.ETYPES == ("BOOL", "BYTE", "WORD", "INT", "DWORD",
                                    "DINT", "REAL", "STRING", "UDT"),
      str(ud.ETYPES))
check("元素数上限 10240", ud.MAX_ELEMS == 10240)
check("嵌套上限 4 层", ud.MAX_DEPTH == 4)
check("八条边界", len(ud.BOUNDARY) == 8, str(len(ud.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in ud.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in ud.BOUNDARY))
check("十三个列别名", len(ud.COL_ALIAS) == 13, str(len(ud.COL_ALIAS)))
check("每条码都有说明", set(ud._CODE_DESC) == set(ud.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("V3.0及以上", ud.parse_ver("V3.0及以上") == (ud.VER_V3, None))
check("裸 V3.0", ud.parse_ver("V3.0") == (ud.VER_V3, None))
check("V3.3 也算", ud.parse_ver("V3.3") == (ud.VER_V3, None))
check("V2.8 归 V2", ud.parse_ver("V2.8") == (ud.VER_V2, None))
check("以下先判不被 3.0 抢走", ud.parse_ver("V3.0以下")[0] == ud.VER_V2)
check("版本不确定", ud.parse_ver("不确定") == (ud.VER_UNK, None))
check("版本空", ud.parse_ver("")[0] is None and "为空" in ud.parse_ver("")[1])
check("版本认不出", ud.parse_ver("新版本")[0] is None)

check("只用UDT", ud.parse_kind("只用UDT") == (ud.KIND_UDT, None))
check("只用数组", ud.parse_kind("只用数组") == (ud.KIND_ARR, None))
check("UDT加数组", ud.parse_kind("UDT加数组") == (ud.KIND_BOTH, None))
check("ARRAY 也认", ud.parse_kind("UDT加ARRAY") == (ud.KIND_BOTH, None))
check("都不用不被「都」吃掉", ud.parse_kind("都不用") == (ud.KIND_NONE, None))
check("都不也归都不用", ud.parse_kind("都不") == (ud.KIND_NONE, None))
check("类型不确定", ud.parse_kind("不确定") == (ud.KIND_UNK, None))
check("类型空", ud.parse_kind("")[0] is None)
check("类型认不出", ud.parse_kind("混着用")[0] is None)

check("4层以内", ud.parse_depth("4层以内") == (ud.DEPTH_OK, None))
check("不超过4层不被「超过」吃掉",
      ud.parse_depth("不超过4层") == (ud.DEPTH_OK, None))
check("没超也认", ud.parse_depth("没超过4层") == (ud.DEPTH_OK, None))
check("超过4层", ud.parse_depth("超过4层") == (ud.DEPTH_OVER, None))
check("五层也归超", ud.parse_depth("五层") == (ud.DEPTH_OVER, None))
check("裸 4层", ud.parse_depth("4层") == (ud.DEPTH_OK, None))
check("没嵌套", ud.parse_depth("没嵌套") == (ud.DEPTH_NA, None))
check("嵌套不确定", ud.parse_depth("不确定") == (ud.DEPTH_UNK, None))
check("嵌套空", ud.parse_depth("")[0] is None)
check("嵌套认不出", ud.parse_depth("有点深")[0] is None)

check("一维", ud.parse_dim("一维") == (ud.DIM_1, None))
check("1维也认", ud.parse_dim("1维") == (ud.DIM_1, None))
check("二维", ud.parse_dim("二维") == (ud.DIM_N, None))
check("三维也归多维", ud.parse_dim("三维") == (ud.DIM_N, None))
check("没数组", ud.parse_dim("没数组") == (ud.DIM_NA, None))
check("维度不确定", ud.parse_dim("不确定") == (ud.DIM_UNK, None))
check("维度空", ud.parse_dim("")[0] is None)
check("维度认不出", ud.parse_dim("随便")[0] is None)

check("元素数 12", ud.parse_count("12") == (12, None))
check("元素数带空格", ud.parse_count(" 10240 ") == (10240, None))
check("元素数带千分位", ud.parse_count("1,024") == (1024, None))
check("元素数 0 能读出", ud.parse_count("0") == (0, None))
check("元素数空", ud.parse_count("")[0] is None
      and "为空" in ud.parse_count("")[1])
check("元素数不涉及算空", ud.parse_count("不涉及")[0] is None)
check("元素数没数字", ud.parse_count("很多")[0] is None
      and "没有数字" in ud.parse_count("很多")[1])

check("最大下标 11", ud.parse_maxidx("11") == (11, None))
check("最大下标 0 能读出", ud.parse_maxidx("0") == (0, None))
check("最大下标空", ud.parse_maxidx("")[0] is None)

check("从0开始", ud.parse_base("从0开始") == (ud.BASE_0, None))
check("从1开始", ud.parse_base("从1开始") == (ud.BASE_1, None))
check("从零也认", ud.parse_base("从零开始") == (ud.BASE_0, None))
check("不涉及算空", ud.parse_base("不涉及")[0] is None)
check("下标不确定", ud.parse_base("不确定") == (ud.BASE_UNK, None))
check("下标空", ud.parse_base("")[0] is None)
check("下标认不出", ud.parse_base("随便")[0] is None)

check("REAL 在清单里", ud.parse_etype("REAL") == (ud.ETYPE_OK, None))
check("DINT 不被 INT 吃掉", ud.parse_etype("DINT") == (ud.ETYPE_OK, None))
check("UDT 在清单里", ud.parse_etype("UDT") == (ud.ETYPE_OK, None))
check("小写也认", ud.parse_etype("real") == (ud.ETYPE_OK, None))
check("LREAL 不在清单", ud.parse_etype("LREAL") == (ud.ETYPE_BAD, None))
check("TIME 不在清单", ud.parse_etype("TIME") == (ud.ETYPE_BAD, None))
check("不在清单里也归 BAD", ud.parse_etype("不在允许清单里") == (ud.ETYPE_BAD, None))
check("类型名空", ud.parse_etype("")[0] is None)
check("不涉及算空", ud.parse_etype("不涉及")[0] is None)
check("没数组也算空", ud.parse_etype("没数组")[0] is None)
check("元素类型不确定", ud.parse_etype("不确定") == (ud.ETYPE_UNK, None))

check("重新编译过", ud.parse_sync("重新编译过") == (ud.SYNC_YES, None))
check("编了也认", ud.parse_sync("编了一下") == (ud.SYNC_YES, None))
check("没重新编译不被「重新编译」吃掉",
      ud.parse_sync("没重新编译") == (ud.SYNC_NO, None))
check("没编译也归否", ud.parse_sync("没编译") == (ud.SYNC_NO, None))
check("没改过", ud.parse_sync("没改过") == (ud.SYNC_NA, None))
check("编译不确定", ud.parse_sync("不确定") == (ud.SYNC_UNK, None))
check("编译空", ud.parse_sync("")[0] is None)
check("编译认不出", ud.parse_sync("看情况")[0] is None)

check("一切正常", ud.parse_result("一切正常") == (ud.RES_OK, None))
check("编译报错", ud.parse_result("编译报错") == (ud.RES_COMPILE, None))
check("地址不对", ud.parse_result("地址不对") == (ud.RES_ADDR, None))
check("数据不对", ud.parse_result("数据不对") == (ud.RES_DATA, None))
check("还没试", ud.parse_result("还没试") == (ud.RES_NOTYET, None))
check("结果不确定", ud.parse_result("不确定") == (ud.RES_UNK, None))
check("结果空", ud.parse_result("")[0] is None)
check("结果认不出", ud.parse_result("看不出")[0] is None)

check("正常", ud.parse_verdict("正常") == ("正常", None))
check("不正常不被「正常」吃掉", ud.parse_verdict("不正常") == ("有风险", None))
check("有风险", ud.parse_verdict("有风险") == ("有风险", None))
check("结论不确定", ud.parse_verdict("不确定") == ("不确定", None))
check("结论空", ud.parse_verdict("")[0] is None)
check("结论认不出", ud.parse_verdict("还行")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("UD0 认不出结论", codes([row(verdict="还行")]) == ["UD0"])
check("UD0 认不出版本", codes([row(ver="新版本")]) == ["UD0"])
check("UD0 认不出类型", codes([row(kind="混着用")]) == ["UD0"])
check("UD0 空着不算填错", codes([row(maxidx="")]) == [])

check("UD1 V2.x", codes([row(ver="V2.8", result="编译报错")]) == ["UD1"])
check("UD1 文案引官方原话",
      "从V3版本开始支持数据类型UDT和数组ARRAY" in texts([row(ver="V2.8")]))
check("UD1 文案讲 V2 没有这一项",
      "没有 UDT 这一项" in texts([row(ver="V2.8")]))
check("UD1 之后不再判 UD2",
      codes([row(ver="V2.8", kind="只用UDT", depth="超过4层")]) == ["UD1"])

check("UD2 嵌套超 4 层",
      codes([row(kind="只用UDT", depth="超过4层")]) == ["UD2"])
check("UD2 文案引官方原话",
      "嵌套深度限于 4 层" in texts([row(kind="只用UDT", depth="超过4层")]))
check("UDT 嵌套 4 层不报", codes([row(kind="只用UDT", depth="4层以内")]) == [])

check("UD3 二维", codes([row(dim="二维")]) == ["UD3"])
check("UD3 文案引官方原话",
      "支持一维数组，元素数量最大为" in texts([row(dim="二维")]))
check("UD3 文案讲网文不作依据",
      "官方这一页没有这个说法" in texts([row(dim="二维")]))

check("UD4 超 10240", codes([row(count="10241", maxidx="11")]) == ["UD4"])
check("UD4 元素数为 0", codes([row(count="0", maxidx="0")]) == ["UD4"])
check("UD4 文案带数字", "20000" in texts([row(count="20000")]))
check("元素数正好 10240 不报",
      codes([row(count="10240", maxidx="10239")]) == [])

check("UD5 从 1 起算", codes([row(base="从1开始")]) == ["UD5"])
check("UD5 文案引官方原话",
      "下标从 0 开始" in texts([row(base="从1开始")]))

check("UD6 LREAL", codes([row(etype="LREAL")]) == ["UD6"])
check("UD6 文案带原名", "LREAL" in texts([row(etype="LREAL")]))
check("UD6 文案列九种", "BOOL、BYTE、WORD、INT、DWORD、DINT、REAL、STRING、UDT"
      in texts([row(etype="TIME")]))

check("UD7 没重新编译",
      codes([row(kind="只用UDT", sync="没重新编译")]) == ["UD7"])
check("UD7 是 WARN",
      [f["severity"] for f, b, e in [run([row(kind="只用UDT", sync="没重新编译")])]
       for f in f] == ["WARN"])
check("UD7 文案引官方原话",
      "所有使用位置都会自动更新" in texts([row(kind="只用UDT", sync="没重新编译")]))
check("没改过版不报 UD7", codes([row(kind="只用UDT", sync="没改过")]) == [])

check("UD8 最大下标等于元素数",
      codes([row(count="12", maxidx="12")]) == ["UD8"])
check("UD8 文案给出正确上界",
      "最大下标是 11" in texts([row(count="12", maxidx="12")]))
check("最大下标 11 不报", codes([row(count="12", maxidx="11")]) == [])

check("UD9 结论正常但编译报错",
      codes([row(result="编译报错", verdict="正常")]) == ["UD9"])
check("UD9 结论正常且有别的原因",
      codes([row(dim="二维", result="编译报错", verdict="正常")]) == ["UD3", "UD9"])
check("UD9 只有不符时也报",
      codes([row(result="还没试", verdict="正常")]) == ["UD9"])
check("UD9 文案讲改成有风险",
      "改成有风险" in texts([row(result="编译报错", verdict="正常")]))

# ================================================================ 4 叠加与边界
print("---- 4 叠加与边界 ----")
two = codes([row(base="从1开始", maxidx="12")])
check("UD5 与 UD8 可同时命中", two == ["UD5", "UD8"], str(two))
three = codes([row(dim="二维", count="20000", etype="LREAL")])
check("UD3 UD4 UD6 可同时命中", three == ["UD3", "UD4", "UD6"], str(three))
four = codes([row(kind="UDT加数组", depth="超过4层", dim="二维", sync="没重新编译")])
check("UD2 UD3 UD7 可同时命中", four == ["UD2", "UD3", "UD7"], str(four))
check("10240 是上界不是越界", codes([row(count="10240", maxidx="10239")]) == [])
check("10241 就越界了", codes([row(count="10241", maxidx="10240")]) == ["UD4"])
check("元素数 1 时下标 0 可以",
      codes([row(count="1", maxidx="0")]) == [])
check("元素数 1 时下标 1 越界",
      codes([row(count="1", maxidx="1")]) == ["UD8"])

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
check("干净行零问题零判不了", run([row()]) == ([], [], ""))
check("干净行退 0", run_main(["check", str(write([row()]))])[0] == 0)
check("UDT 行不报数组的码",
      codes([row(kind="只用UDT", dim="没数组", count="不涉及", base="不涉及",
                 maxidx="不涉及", etype="不涉及")]) == [])
check("数组行不报 UDT 的码",
      codes([row(kind="只用数组", depth="没嵌套", sync="没改过")]) == [])
check("没改过版不报 UD7", codes([row(kind="只用UDT", sync="没改过")]) == [])
check("结果正常不报 UD9", codes([row(verdict="正常")]) == [])
check("没有粗体出现在 render 里",
      "**" not in ud.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("版本不确定", len(blinds([row(ver="不确定")])) == 1)
check("类型不确定", len(blinds([row(kind="不确定")])) == 1)
check("都不用算判不了", len(blinds([row(kind="都不用")])) == 1)
check("都不用文案讲不适用", "不适用" in blinds([row(kind="都不用")])[0])
check("嵌套不确定", len(blinds([row(kind="只用UDT", depth="不确定")])) == 1)
check("维度不确定", len(blinds([row(dim="不确定")])) == 1)
check("元素数空", len(blinds([row(count="")])) == 1)
check("下标不确定", len(blinds([row(base="不确定")])) == 1)
check("最大下标空", len(blinds([row(maxidx="")])) == 1)
check("元素类型不确定", len(blinds([row(etype="不确定")])) == 1)
check("编译不确定", len(blinds([row(kind="只用UDT", sync="不确定")])) == 1)
check("结果不确定", len(blinds([row(result="不确定")])) == 1)
check("还没试算判不了", len(blinds([row(result="还没试")])) == 1)
check("八项都对结果不对算判不了",
      len(blinds([row(result="编译报错")])) == 1
      and codes([row(result="编译报错")]) == [])
check("同一行不重复报判不了",
      len(blinds([row(count="", result="编译报错")])) == 1,
      str(blinds([row(count="", result="编译报错")])))
check("前一行判不了不影响后一行",
      len(blinds([row(ver="不确定", obj="设备Y"),
                  row(result="编译报错", obj="设备Z")])) == 2)
check("判不了退 2", run_main(["check", str(write([row(result="还没试")]))])[0] == 2)
check("判不了不写进问题", run([row(result="还没试")])[0] == [])

# ================================================================ 7 输出
print("---- 7 输出 ----")
p_ok = write([row()])
check("干净退 0", run_main(["check", str(p_ok)])[0] == 0)
p_bad = write([row(dim="二维")])
check("有问题退 1", run_main(["check", str(p_bad)])[0] == 1)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
p_miss = write([["A", "只用数组"]], header=["设备", "用的类型"])
code_miss, out_miss = run_main(["check", str(p_miss)])
check("表头缺列退 3", code_miss == 3)
check("表头缺列讲缺哪个", "缺列" in out_miss and "结论" in out_miss)
code_json, out_json = run_main(["check", str(p_bad), "--json"])
obj = json.loads(out_json)
check("--json 可解析", obj["rows"] == 1)
check("--json 有 findings", len(obj["findings"]) == 1)
check("--json 有 boundary", len(obj["boundary"]) == 8)
check("--json 有 codes", obj["codes"]["UD7"] == "WARN")
code_map, out_map = run_main(["check", str(p_bad), "--map"])
check("--map 前置说明", "十条码" in out_map)
check("--map 退 1", code_map == 1)
check("map 子命令退 0", run_main(["map"])[0] == 0)
check("paths 子命令退 0", run_main(["paths"])[0] == 0)
map_txt = run_main(["map"])[1]
check("map 无粗体", "**" not in map_txt)
check("paths 无粗体", "**" not in run_main(["paths"])[1])
check("map 无裸盲区", "盲区" not in map_txt)
check("map 讲四条硬上限", "UDT 嵌套深度 4 层" in map_txt
      and "数组只有一维（官方这一页只写一维）" in map_txt
      and "数组下标从 0 开始" in map_txt)
check("map 讲九种元素类型", "BOOL BYTE WORD INT DWORD DINT REAL STRING UDT" in map_txt)
check("map 讲判定先后", "UD0 -> UD1" in map_txt)

mix = [row(kind="只用UDT", sync="没重新编译", obj="设备Y"),
       row(dim="二维", obj="设备X")]
f_mix, b_mix, _ = run(mix)
out_mix = ud.render(f_mix, b_mix, [1, 2])
check("WARN 排在 ERROR 之后",
      out_mix.index("[WARN]") > out_mix.index("[ERROR]"), out_mix[:120])
check("render 头部有行数", "核对 2 行" in out_mix)

# ================================================================ 8 demo
print("---- 8 demo ----")
p_demo = TMP / "demo.csv"
code_demo, out_demo = run_main(["demo"])
check("demo 退 0", code_demo == 0)
p_demo.write_text(out_demo, encoding="utf-8")
rs_demo, err_demo = ud.load_rows(p_demo)
check("demo 能读", err_demo == "" and len(rs_demo) == 29, err_demo)
f_demo, b_demo = ud.check(rs_demo)
check("demo 二十四条问题", len(f_demo) == 24, str(len(f_demo)))
check("demo 五条判不了", len(b_demo) == 5, str(len(b_demo)))
demo_codes = {x["code"] for x in f_demo}
check("demo 十条码全覆盖", demo_codes == set(ud.CHECK_CODES),
      str(sorted(set(ud.CHECK_CODES) - demo_codes)))
check("demo 只有 UD7 是 WARN",
      {x["code"] for x in f_demo if x["severity"] == "WARN"} == {"UD7"})
check("demo 退 1", run_main(["check", str(p_demo)])[0] == 1)
check("demo 表头十三列", ud._DEMO_HEADER.split(",") == COLS,
      str(ud._DEMO_HEADER))
check("demo 每行十三格", all(len(r) == 13 for r in ud._demo_rows()))

# ================================================================ 9 读表
print("---- 9 读表 ----")
alias = ["设备", "版本", "类型", "嵌套", "维度", "元素数", "下标", "最大下标",
         "元素类型", "编译", "现象", "判断", "说明"]
f_a, b_a, err_a = run([row()], header=alias)
check("别名表头能读", err_a == "" and f_a == [], err_a)
p_gbk = TMP / "gbk.csv"
p_gbk.write_bytes(csv_text([row(dim="二维")]).encode("gbk"))
rs_g, err_g = ud.load_rows(p_gbk)
check("gbk 能读", err_g == "" and len(rs_g) == 1, err_g)
p_bom = TMP / "bom.csv"
p_bom.write_bytes(b"\xef\xbb\xbf" + csv_text([row()]).encode("utf-8"))
rs_b, err_b = ud.load_rows(p_bom)
check("BOM 能读", err_b == "" and len(rs_b) == 1, err_b)
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
check("空文件报没内容", "没有内容" in ud.load_rows(p_empty)[1])
p_head = TMP / "head.csv"
p_head.write_text(",".join(COLS) + "\n", encoding="utf-8")
check("只有表头报没数据行", "没有数据行" in ud.load_rows(p_head)[1])
rs_noobj, _e = ud.load_rows(write([row(obj="")]))
check("空对象名兜底用行号", rs_noobj[0]["_obj"] == "1", str(rs_noobj[0]["_obj"]))

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲 V3 起才有", "从V3版本开始支持" in DOC)
check("文档讲 SYS_ 不能改", "SYS_" in DOC and "无法编辑" in DOC)
check("文档讲嵌套 4 层", "嵌套深度限于 4 层" in DOC)
check("文档讲只支持一维", "支持一维数组" in DOC)
check("文档讲 10240", "10240" in DOC)
check("文档讲下标从 0", "下标从 0 开始" in DOC)
check("文档讲九种元素类型", "BOOL、BYTE、WORD、INT、DWORD、DINT、REAL、STRING、UDT"
      in DOC)
check("文档讲编译后自动生成 DB 地址", "编译后自动生成DB中地址" in DOC)
check("文档讲所有使用位置自动更新", "所有使用位置都会自动更新" in DOC)
check("文档有十条码表", all(f"| {c} |" in DOC for c in ud.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 九、不判什么" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "udt_array_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "udt-array.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "udt-array.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "udt-array.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到九条以上", len(SEEN) >= 9, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
