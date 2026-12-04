#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_download_init_check.py —— V3.0 下载项目初始化的回归（纯离线）。

钉十类事：

1. 常量：三档版本、五种区、四种 V 区保持、四种 DB2 保持、三种下载选项、
   三种期望、四种实际、十条码且只有 IV8 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：每个字段的正反例，重点钉子串陷阱——`都不是` 里含 `都`、`V区与DB2` 里同时含
   `V区` 与 `DB2`、`没设` 里含 `设`、`没勾` 里含 `勾`、`值没变` 里含 `没`、
   `回到初值` 里含 `初值`、`不正常` 里含 `正常`。
3. 逐码：IV0~IV9 每条单独命中一次，并核对文案引的官方原话。
4. 互斥与叠加：IV2 与 IV4 可同时命中；IV5 与 IV8 互斥；IV1 之后不再判 IV2~IV8 但 IV9 仍判。
5. 不误伤：干净行退 0；「期望值不变 + 实际值没变」这套字面不同语义相同不算不符。
6. 判不了：版本、区、两个保持、下载选项、期望、实际各给一条不确定。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明。
8. demo：二十九行、二十三条问题、五条判不了、十条码全覆盖、只有 IV8 是 WARN。
9. 读表：别名表头、gbk、BOM、空对象名兜底。
10. 文档一致、只读、编码（脚本纯 LF、参考页 CRLF）。

跑法：python tests/test_download_init_check.py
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

import download_init_check as iv  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "download-init.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "download_init_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ivchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "软件版本", "要保住的区", "V区保持范围", "DB2保持勾选", "下载选项",
        "期望", "实际结果", "结论", "备注"]
ORDER = ["obj", "ver", "area", "vret", "dbret", "opt", "want", "actual",
         "verdict", "note"]

BASE = dict(obj="设备A", ver="V3.0及以上", area="V区", vret="已设",
            dbret="不涉及", opt="保持上次运行的值", want="值不变",
            actual="值没变", verdict="有风险", note="")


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
    rs, err = iv.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = iv.check(rs)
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
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = iv.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("三档版本", iv.VERS == ("V3.0及以上", "V2.x及以下", "不确定"), str(iv.VERS))
check("五种区", len(iv.AREAS) == 5, str(iv.AREAS))
check("四种 V 区保持", len(iv.VRETS) == 4, str(iv.VRETS))
check("四种 DB2 保持", len(iv.DBRETS) == 4, str(iv.DBRETS))
check("三种下载选项", iv.OPTS == ("保持上次运行的值", "重新初始化", "不确定"),
      str(iv.OPTS))
check("三种期望", iv.WANTS == ("值不变", "回到初值", "不确定"), str(iv.WANTS))
check("四种实际", len(iv.ACTS) == 4, str(iv.ACTS))
check("十条码", iv.CHECK_CODES == tuple(f"IV{i}" for i in range(10)),
      str(iv.CHECK_CODES))
check("只有 IV8 是 WARN",
      [c for c in iv.CHECK_CODES if iv.SEVERITY[c] != "ERROR"] == ["IV8"],
      str([c for c in iv.CHECK_CODES if iv.SEVERITY[c] != "ERROR"]))
check("IV8 的严重度是 WARN", iv.SEVERITY["IV8"] == "WARN")
check("八条边界", len(iv.BOUNDARY) == 8, str(len(iv.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in iv.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in iv.BOUNDARY))
check("十个列别名", len(iv.COL_ALIAS) == 10, str(len(iv.COL_ALIAS)))
check("每条码都有说明", set(iv._CODE_DESC) == set(iv.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("V3.0及以上", iv.parse_ver("V3.0及以上") == (iv.VER_V3, None))
check("以上也算", iv.parse_ver("V3.0以上") == (iv.VER_V3, None))
check("裸 V3.0", iv.parse_ver("V3.0") == (iv.VER_V3, None))
check("V3.2 也算", iv.parse_ver("V3.2") == (iv.VER_V3, None))
check("V2.8 归 V2", iv.parse_ver("V2.8") == (iv.VER_V2, None))
check("V2.x及以下", iv.parse_ver("V2.x及以下") == (iv.VER_V2, None))
check("以下先判不被 3.0 抢走", iv.parse_ver("V3.0以下")[0] == iv.VER_V2)
check("版本不确定", iv.parse_ver("不确定") == (iv.VER_UNK, None))
check("版本空", iv.parse_ver("")[0] is None and "为空" in iv.parse_ver("")[1])
check("版本认不出", iv.parse_ver("新版本")[0] is None
      and "认不出" in iv.parse_ver("新版本")[1])

check("V区", iv.parse_area("V区") == (iv.AREA_V, None))
check("变量区也认", iv.parse_area("变量区") == (iv.AREA_V, None))
check("DB2", iv.parse_area("DB2") == (iv.AREA_DB, None))
check("V区与DB2", iv.parse_area("V区与DB2") == (iv.AREA_BOTH, None))
check("V区和DB2", iv.parse_area("V区和DB2") == (iv.AREA_BOTH, None))
check("顿号分隔也认", iv.parse_area("V区、DB2") == (iv.AREA_BOTH, None))
check("都不是不被「都」吃掉", iv.parse_area("都不是") == (iv.AREA_NONE, None))
check("都不保也认", iv.parse_area("都不保") == (iv.AREA_NONE, None))
check("区不确定", iv.parse_area("不确定") == (iv.AREA_UNK, None))
check("区空", iv.parse_area("")[0] is None)
check("区认不出", iv.parse_area("M区")[0] is None)

check("V区已设", iv.parse_vret("已设") == (iv.VRET_YES, None))
check("V区设了也认", iv.parse_vret("设了") == (iv.VRET_YES, None))
check("V区没设不被「设」吃掉", iv.parse_vret("没设") == (iv.VRET_NO, None))
check("V区未设也认", iv.parse_vret("未设") == (iv.VRET_NO, None))
check("V区不涉及先判", iv.parse_vret("不涉及") == (iv.VRET_NA, None))
check("V区不确定", iv.parse_vret("不确定") == (iv.VRET_UNK, None))
check("V区空", iv.parse_vret("")[0] is None)
check("V区认不出", iv.parse_vret("看情况")[0] is None)

check("DB2 已勾", iv.parse_dbret("已勾") == (iv.DBRET_YES, None))
check("DB2 勾了也认", iv.parse_dbret("勾了") == (iv.DBRET_YES, None))
check("DB2 没勾不被「勾」吃掉", iv.parse_dbret("没勾") == (iv.DBRET_NO, None))
check("DB2 未勾也认", iv.parse_dbret("未勾") == (iv.DBRET_NO, None))
check("DB2 不涉及", iv.parse_dbret("不涉及") == (iv.DBRET_NA, None))
check("DB2 不确定", iv.parse_dbret("不确定") == (iv.DBRET_UNK, None))
check("DB2 空", iv.parse_dbret("")[0] is None)
check("DB2 认不出", iv.parse_dbret("忘了")[0] is None)

check("保持上次运行的值", iv.parse_opt("保持上次运行的值") == (iv.OPT_KEEP, None))
check("只写保持也认", iv.parse_opt("保持") == (iv.OPT_KEEP, None))
check("重新初始化", iv.parse_opt("重新初始化") == (iv.OPT_INIT, None))
check("只写初始化也认", iv.parse_opt("初始化") == (iv.OPT_INIT, None))
check("下载选项不确定", iv.parse_opt("不确定") == (iv.OPT_UNK, None))
check("下载选项空", iv.parse_opt("")[0] is None)
check("下载选项认不出", iv.parse_opt("随便选的")[0] is None)

check("期望值不变", iv.parse_want("值不变") == (iv.WANT_KEEP, None))
check("期望留住也认", iv.parse_want("留住") == (iv.WANT_KEEP, None))
check("期望回到初值", iv.parse_want("回到初值") == (iv.WANT_INIT, None))
check("期望清零也认", iv.parse_want("清零") == (iv.WANT_INIT, None))
check("期望不确定", iv.parse_want("不确定") == (iv.WANT_UNK, None))
check("期望空", iv.parse_want("")[0] is None)
check("期望认不出", iv.parse_want("看情况")[0] is None)

check("实际值没变", iv.parse_actual("值没变") == (iv.ACT_SAME, None))
check("实际不变也认", iv.parse_actual("不变") == (iv.ACT_SAME, None))
check("实际回到初值", iv.parse_actual("回到初值") == (iv.ACT_INIT, None))
check("实际还没下", iv.parse_actual("还没下") == (iv.ACT_NOTYET, None))
check("实际没下也认", iv.parse_actual("没下") == (iv.ACT_NOTYET, None))
check("实际不确定", iv.parse_actual("不确定") == (iv.ACT_UNK, None))
check("实际空", iv.parse_actual("")[0] is None)
check("实际认不出", iv.parse_actual("看了")[0] is None)

check("结论正常", iv.parse_verdict("正常") == ("正常", None))
check("结论有风险", iv.parse_verdict("有风险") == ("有风险", None))
check("不正常不被「正常」吃掉", iv.parse_verdict("不正常") == ("有风险", None))
check("结论不确定", iv.parse_verdict("不确定") == ("不确定", None))
check("结论空", iv.parse_verdict("")[0] is None)
check("结论认不出", iv.parse_verdict("也许")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("IV0 软件版本认不出", codes([row(ver="新版本")]) == ["IV0"])
check("IV0 区认不出", codes([row(area="M区")]) == ["IV0"])
check("IV0 下载选项认不出", codes([row(opt="随便选的")]) == ["IV0"])
check("IV0 结论空也算", codes([row(verdict="")]) == ["IV0"])
check("IV0 压全部（不再报别的码）",
      codes([row(area="M区", vret="没设")]) == ["IV0"])

check("IV1 V2.x 填了这一套", codes([row(ver="V2.8")]) == ["IV1"])
check("IV1 文案说 V3.0 才有这一项",
      "V3.0 才有的" in texts([row(ver="V2.8")]))
check("IV1 文案说三个勾选块",
      "三个勾选块" in texts([row(ver="V2.8")]))
check("IV1 文案说不跨版本外推",
      "不跨版本外推" in texts([row(ver="V2.8")]))

check("IV2 V 区没设保持范围",
      codes([row(vret="没设")]) == ["IV2"])
check("IV2 文案说要先设保持范围",
      "没设保持范围" in texts([row(vret="没设")]))
check("IV2 文案说不是整个 V 区",
      "不是整个 V 区都保得住" in texts([row(vret="没设")]))
check("IV2 填不涉及也算矛盾",
      "自相矛盾" in texts([row(vret="不涉及")]))
check("IV2 在 V区与DB2 行也报",
      "IV2" in codes([row(area="V区与DB2", vret="没设", dbret="已勾")]))

check("IV3 DB2 没勾保持", codes([row(area="DB2", vret="不涉及", dbret="没勾")])
      == ["IV3"])
check("IV3 文案说全局变量表",
      "全局变量表" in texts([row(area="DB2", vret="不涉及", dbret="没勾")]))
check("IV3 填不涉及也算矛盾",
      "自相矛盾" in texts([row(area="DB2", vret="不涉及", dbret="不涉及")]))

check("IV4 选重新初始化却期望值不变",
      codes([row(opt="重新初始化")]) == ["IV4"])
check("IV4 文案引「也将」两个字",
      "「也将」两个字" in texts([row(opt="重新初始化")]))
check("IV4 文案说连设了保持的一起清",
      "连设了保持的一起清" in texts([row(opt="重新初始化")]))

check("IV5 都设了却期望回初值",
      codes([row(want="回到初值", actual="值没变")]) == ["IV5"])
check("IV5 文案说两件事对着干",
      "对着干" in texts([row(want="回到初值", actual="值没变")]))

check("IV6 都对却还是回初值",
      codes([row(actual="回到初值")]) == ["IV6"])
check("IV6 文案说检查保持范围",
      "保持范围是不是真的包含" in texts([row(actual="回到初值")]))

check("IV7 区填都不是却期望值不变",
      codes([row(area="都不是", vret="不涉及", dbret="不涉及")]) == ["IV7"])
check("IV7 文案说仅对 V 与 DB2 有效",
      "仅对 V 和 DB2 的保持范围有效" in texts(
          [row(area="都不是", vret="不涉及", dbret="不涉及")]))

check("IV8 靠没设属性实现清零",
      codes([row(vret="没设", want="回到初值", actual="回到初值")]) == ["IV8"])
check("IV8 文案说碰巧对了",
      "碰巧对了" in texts([row(vret="没设", want="回到初值", actual="回到初值")]))
check("IV8 是 WARN",
      [x["severity"] for x in run(
          [row(vret="没设", want="回到初值", actual="回到初值")])[0]] == ["WARN"])

check("IV9 结论写正常但有原因",
      codes([row(vret="没设", verdict="正常")]) == ["IV2", "IV9"])
check("IV9 文案提改成有风险",
      "改成有风险" in texts([row(vret="没设", verdict="正常")]))
check("IV9 期望与实际不符也报",
      codes([row(want="回到初值", actual="值没变", verdict="正常")]) == ["IV5", "IV9"])
check("IV9 只有不符、没有别的码时也报",
      codes([row(area="都不是", vret="不涉及", dbret="不涉及",
                 want="回到初值", actual="值没变", verdict="正常")]) == ["IV9"])

# ================================================================ 4 互斥与叠加
print("---- 4 互斥与叠加 ----")
check("IV2 与 IV4 可同时命中",
      codes([row(vret="没设", opt="重新初始化")]) == ["IV2", "IV4"])
check("IV3 与 IV4 可同时命中",
      codes([row(area="DB2", vret="不涉及", dbret="没勾", opt="重新初始化")])
      == ["IV3", "IV4"])
check("IV5 与 IV8 互斥（都设了只报 IV5）",
      "IV8" not in codes([row(want="回到初值", actual="值没变")]))
check("IV5 与 IV8 互斥（没设只报 IV8）",
      "IV5" not in codes([row(vret="没设", want="回到初值", actual="回到初值")]))
check("V2.x 行不判 IV2",
      "IV2" not in codes([row(ver="V2.8", vret="没设")]))
check("V2.x 行不判 IV4",
      "IV4" not in codes([row(ver="V2.8", opt="重新初始化")]))
check("V2.x 行仍判 IV9",
      codes([row(ver="V2.8", verdict="正常")]) == ["IV1", "IV9"])
check("版本不确定时不判 IV2",
      "IV2" not in codes([row(ver="不确定", vret="没设")]))
check("IV6 只在期望值不变时判",
      "IV6" not in codes([row(want="回到初值", actual="回到初值")]))
check("IV6 只在选了保持时判",
      "IV6" not in codes([row(opt="重新初始化", actual="回到初值")]))

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
f, b, _ = run([row()])
check("干净 V 区行无问题", f == [], str(f))
check("干净 V 区行无判不了", b == [], str(b))
f, b, _ = run([row(area="DB2", vret="不涉及", dbret="已勾")])
check("干净 DB2 行无问题", f == [], str(f))
f, b, _ = run([row(area="V区与DB2", vret="已设", dbret="已勾",
                    opt="重新初始化", want="回到初值", actual="回到初值")])
check("干净重新初始化行无问题", f == [], str(f))
check("期望值不变与实际值没变不算不符",
      codes([row(want="值不变", actual="值没变", verdict="正常")]) == [])
check("期望回到初值与实际回到初值不算不符",
      codes([row(vret="已设", opt="重新初始化", want="回到初值",
                 actual="回到初值", verdict="正常")]) == [])
check("还没下时不判 IV6",
      "IV6" not in codes([row(actual="还没下")]))
check("用不上的列留空不算填错",
      codes([row(area="V区", vret="已设", dbret="", want="值不变")]) == [])

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("版本不确定进判不了", any("软件版本" in b for b in blinds([row(ver="不确定")])))
check("区不确定进判不了", any("要保住的区" in b for b in blinds([row(area="不确定")])))
check("V 区保持不确定进判不了",
      any("V 区保持范围" in b for b in blinds([row(vret="不确定")])))
check("DB2 勾选不确定进判不了",
      any("DB2 保持勾选" in b for b in blinds(
          [row(area="DB2", vret="不涉及", dbret="不确定")])))
check("下载选项不确定进判不了",
      any("下载选项" in b for b in blinds([row(opt="不确定")])))
check("期望不确定进判不了",
      any("期望" in b for b in blinds([row(want="不确定")])))
check("实际不确定且都对时进判不了",
      any("实际结果" in b for b in blinds([row(actual="不确定")])))
check("干净行没有判不了", blinds([row()]) == [])

# ================================================================ 7 输出
print("---- 7 输出 ----")
code, out = run_main(["check", str(write([row()]))])
check("干净表退 0", code == 0, str(code))
check("干净表说这一条链是通的", "这一条链是通的" in out)
check("干净表提醒只管 V 与 DB2", "仅对 V 和 DB2 的保持范围有效" in out)
code, out = run_main(["check", str(write([row(area="不确定")]))])
check("只有判不了退 2", code == 2, str(code))
code, out = run_main(["check", str(write([row(vret="没设")]))])
check("有问题退 1", code == 1, str(code))
code, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", code == 3, str(code))
check("文件不存在有提示", "文件不存在" in out)
p = write([["设备A", "V3.0及以上", "有风险"]], header=["设备", "软件版本", "结论"])
code, out = run_main(["check", str(p)])
check("表头缺列不报错也不误判", code in (0, 1, 2), str(code))
p2 = write([["设备A", "V3.0及以上"]], header=["设备", "结论"])
code, out = run_main(["check", str(p2)])
check("缺软件版本列退 3", code == 3, str(code))
check("缺列点名软件版本", "软件版本" in out)
code, out = run_main(["check", str(write([row()])), "--json"])
data = json.loads(out)
check("--json 可解析", isinstance(data, dict))
check("--json 带行数", data.get("rows") == 1)
check("--json 带边界", len(data.get("boundary") or []) == 8)
check("--json 带码表", set(data.get("codes") or {}) == set(iv.CHECK_CODES))
code, out = run_main(["check", str(write([row(vret="没设")])), "--map"])
check("--map 前置说明", "三件事缺一不可" in out)
check("--map 之后仍有结论行", "问题：" in out)
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 写十条码", "IV9" in out)
check("map 写判定先后", "IV0 -> IV1 -> IV2 -> IV3" in out)
check("map 写 V3.0 改了什么", "去掉了程序块、数据块、系统块" in out)
check("map 写两个选项的差别", "全部初始化，设了保持的也一起清" in out)
check("map 里没有 markdown 粗体", "**" not in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 先确认软件版本", "先确认软件是 V3.0" in out)
check("paths 写核弹选项", "核弹" in out or "一起清" in out)
check("paths 里没有 markdown 粗体", "**" not in out)

# ================================================================ 8 demo
print("---- 8 demo ----")
demo_path = TMP / "demo.csv"
demo_path.write_text(iv._demo_csv(), encoding="utf-8")
rows, err = iv.load_rows(demo_path)
check("demo 能读", err == "", err)
check("demo 二十九行", len(rows) == 29, str(len(rows)))
f, b = iv.check(rows)
for x in f:
    SEEN.add(x["code"])
check("demo 二十三条问题", len(f) == 23, str(len(f)))
check("demo 五条判不了", len(b) == 5, str(len(b)))
check("demo 只有 IV8 是 WARN",
      [x["code"] for x in f if x["severity"] == "WARN"] == ["IV8", "IV8"],
      str([x["code"] for x in f if x["severity"] == "WARN"]))
check("demo 十条码全覆盖", set(iv.CHECK_CODES) <= {x["code"] for x in f},
      str(sorted(set(iv.CHECK_CODES) - {x["code"] for x in f})))
_txt = iv.render(f, b, rows)
check("render 里 WARN 排在 ERROR 之后",
      _txt.rfind("[ERROR]") < _txt.find("[WARN]"))
demo_code, _ = run_main(["demo"])
check("demo 子命令退 0", demo_code == 0)
check("demo 表头十列", iv._demo_csv().splitlines()[0].count(",") == 9)

# ================================================================ 9 读表
print("---- 9 读表 ----")
p = write([row(obj="设备Z")], header=["CPU", "版本", "存储区", "V区保持",
                                     "DB2保持", "下载方式", "想要的结果",
                                     "实测结果", "判断", "说明"])
rs, err = iv.load_rows(p)
check("别名表头能读", err == "" and rs[0]["_obj"] == "设备Z", err)
p = TMP / "gbk.csv"
p.write_bytes(csv_text([row()]).encode("gbk"))
rs, err = iv.load_rows(p)
check("gbk 能读", err == "" and len(rs) == 1, err)
p = TMP / "bom.csv"
p.write_bytes(b"\xef\xbb\xbf" + csv_text([row()]).encode("utf-8"))
rs, err = iv.load_rows(p)
check("BOM 能读", err == "" and len(rs) == 1, err)
p = write([row(obj="")])
rs, err = iv.load_rows(p)
check("空设备名兜底成行号", rs[0]["_obj"] == "1", str(rs[0]["_obj"]))
p = TMP / "empty.csv"
p.write_text("", encoding="utf-8")
rs, err = iv.load_rows(p)
check("空文件有提示", rs == [] and "没有内容" in err, err)

# ================================================================ 10 文档与只读
print("---- 10 文档与只读 ----")
check("文档写 V3.0 改了什么", "去掉了程序块、数据块和系统块" in DOC)
check("文档写只管两个区", "仅对 V 和 DB2 的保持范围有效" in DOC)
check("文档写三件事", "缺一不可" in DOC)
check("文档写没设属性也会初始化",
      "即使选择保持上次运行的值，下载后也会" in DOC)
check("文档写重新初始化连保持区也清", "也将被重置初始化" in DOC)
check("文档写十条码", "十条码" in DOC)
check("文档写判定先后", "IV0 → IV1 → IV2 → IV3" in DOC)
check("文档写 IV5 与 IV8 互斥", "IV5 与 IV8 **互斥**" in DOC)
check("文档写不判 V2.x", "不判 V2.x 的下载行为" in DOC)
check("文档与 store-range 划界", "store-range.md" in DOC)
check("文档与 clear-plc 划界", "clear-plc.md" in DOC)
check("文档与 memcard 划界", "memcard.md" in DOC)
check("文档与 hsc-retain 划界", "hsc-retain.md" in DOC)
check("文档标出 official 分级", "`official`" in DOC)
check("文档九节以上", DOC.count("\n## ") >= 9, str(DOC.count("\n## ")))
check("文档没有裸 TODO", "TODO" not in DOC)

check("源码不启动进程", "subprocess" not in SRC)
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC)
check("源码不联网", "urllib" not in SRC and "requests" not in SRC)
src_bytes = (ROOT / "scripts" / "download_init_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
doc_bytes = (ROOT / "references" / "download-init.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("十条码全部被测试命中过", set(iv.CHECK_CODES) <= SEEN,
      str(sorted(set(iv.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
