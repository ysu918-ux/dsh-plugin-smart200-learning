#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_db2_region_check.py —— DB2 区的回归（纯离线）。

钉十类事：

1. 常量：三档版本、四种程序访问、五种 HMI 访问、四种区段、三种读写意图、
   四种强制位置、七种结果、十条码且只有 BK7 是 WARN、1 MB 的三个数（1024/896/128）
   与 896+128=1024、八条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：每个字段的正反例，重点钉子串陷阱——`V3.0以下` 里含 `3.0`、`两边都有` 里同时含
   896 与 128、`后128` 里含 `128`、`程序状态` 里含 `程序`、`程序不访问` 里含 `访问`、
   `强制报错` 里含 `报错`、`不正常` 里含 `正常`、`不涉及` 要算空不能算 0。
3. 逐码：BK0~BK9 每条单独命中一次，并核对文案引的官方原话。
4. 边界值：占用 1024 KB 过、1025 不过；强制 128 个过、129 不过；1MB 与 1.2MB 的换算。
5. 叠加：BK2 与 BK8 是两个方向可以同时命中；BK4 与 BK5 也可以同时命中。
6. 不误伤：干净行退 0；程序不访问不报 BK2；没有 HMI 不报 BK3/BK8；
   只读区只读不报 BK4；结论写有风险不报 BK9。
7. 判不了：版本、程序访问、HMI 访问、区段、读写意图、占用、强制数、强制位置、
   结果各一条；八项都对但结果不对时报判不了而不是猜一个码；同一行不重复报。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后。
9. demo：二十九行、二十四条问题、五条判不了、十条码全覆盖、只有 BK7 是 WARN。
10. 读表与文档：别名表头、gbk、BOM、空对象名兜底；参考页引了七条官方原话、
    有十条码表、有来源表、有「不判什么」；脚本纯 LF 且不写盘不联网，参考页 CRLF。

跑法：python tests/test_db2_region_check.py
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

import db2_region_check as bk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "db2-region.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "db2_region_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="bkchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "软件版本", "程序访问方式", "HMI访问方式", "变量所在区段",
        "要写还是只读", "DB2占用KB", "强制个数", "强制在哪做", "结果", "结论", "备注"]
ORDER = ["obj", "ver", "pl", "hm", "zone", "write", "kb", "forces", "fm",
         "result", "verdict", "note"]

BASE = dict(obj="设备A", ver="V3.0及以上", pl="程序里符号寻址", hm="HMI绝对地址",
            zone="前896KB读写区", write="要写", kb="800", forces="50",
            fm="状态图表里强制", result="一切正常", verdict="有风险", note="")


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
    rs, err = bk.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = bk.check(rs)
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
            code = bk.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("三档版本", bk.VERS == ("V3.0及以上", "V2.x及以下", "不确定"), str(bk.VERS))
check("四种程序访问", len(bk.PLS) == 4, str(bk.PLS))
check("五种 HMI 访问", len(bk.HMS) == 5, str(bk.HMS))
check("四种区段", bk.ZONES == ("前896KB读写区", "后128KB只读区", "两边都有", "不确定"),
      str(bk.ZONES))
check("三种读写意图", bk.WRS == ("要写", "只读", "不确定"), str(bk.WRS))
check("四种强制位置", len(bk.FMS) == 4, str(bk.FMS))
check("七种结果", len(bk.RESULTS) == 7, str(bk.RESULTS))
check("三种结论", bk.VERDICTS == ("正常", "有风险", "不确定"), str(bk.VERDICTS))
check("十条码", bk.CHECK_CODES == tuple(f"BK{i}" for i in range(10)),
      str(bk.CHECK_CODES))
check("只有 BK7 是 WARN",
      [c for c in bk.CHECK_CODES if bk.SEVERITY[c] != "ERROR"] == ["BK7"],
      str([c for c in bk.CHECK_CODES if bk.SEVERITY[c] != "ERROR"]))
check("BK7 的严重度是 WARN", bk.SEVERITY["BK7"] == "WARN")
check("1 MB 是 1024 KB", bk.TOTAL_KB == 1024)
check("前段 896 KB", bk.RW_KB == 896)
check("后段 128 KB", bk.RO_KB == 128)
check("896 + 128 正好 1024", bk.RW_KB + bk.RO_KB == bk.TOTAL_KB)
check("强制上限 128", bk.MAX_FORCES == 128)
check("八条边界", len(bk.BOUNDARY) == 8, str(len(bk.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in bk.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in bk.BOUNDARY))
check("十二个列别名", len(bk.COL_ALIAS) == 12, str(len(bk.COL_ALIAS)))
check("备注列认「补充」", "补充" in bk.COL_ALIAS["note"], str(bk.COL_ALIAS["note"]))
check("HMI 列认「HMI怎么访问」", "HMI怎么访问" in bk.COL_ALIAS["hm"])
check("强制位置列认「在哪强制」", "在哪强制" in bk.COL_ALIAS["fm"])
check("每条码都有说明", set(bk._CODE_DESC) == set(bk.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("V3.0及以上", bk.parse_ver("V3.0及以上") == (bk.VER_V3, None))
check("裸 V3.0", bk.parse_ver("V3.0") == (bk.VER_V3, None))
check("V3.3 也算", bk.parse_ver("V3.3") == (bk.VER_V3, None))
check("V2.8 归 V2", bk.parse_ver("V2.8") == (bk.VER_V2, None))
check("以下先判不被 3.0 抢走", bk.parse_ver("V3.0以下")[0] == bk.VER_V2)
check("「低于3.0」也归 V2", bk.parse_ver("低于3.0")[0] == bk.VER_V2)
check("版本不确定", bk.parse_ver("不确定") == (bk.VER_UNK, None))
check("版本空", bk.parse_ver("")[0] is None and "为空" in bk.parse_ver("")[1])
check("版本认不出", bk.parse_ver("新版本")[0] is None)

check("程序里符号寻址", bk.parse_pl("程序里符号寻址") == (bk.PL_SYM, None))
check("裸「符号」也认", bk.parse_pl("符号") == (bk.PL_SYM, None))
check("程序里绝对地址", bk.parse_pl("程序里绝对地址") == (bk.PL_ABS, None))
check("「直接写 DB2W0」归绝对", bk.parse_pl("直接写 DB2W0") == (bk.PL_ABS, None))
check("程序不访问不被「访问」吃掉", bk.parse_pl("程序不访问") == (bk.PL_NA, None))
check("不涉及算不访问", bk.parse_pl("不涉及") == (bk.PL_NA, None))
check("程序访问不确定", bk.parse_pl("不确定") == (bk.PL_UNK, None))
check("程序访问空", bk.parse_pl("")[0] is None)
check("程序访问认不出", bk.parse_pl("随便访问")[0] is None)

check("HMI绝对地址", bk.parse_hm("HMI绝对地址") == (bk.HM_ABS, None))
check("裸「绝对」也认", bk.parse_hm("绝对") == (bk.HM_ABS, None))
check("HMI符号", bk.parse_hm("HMI符号") == (bk.HM_SYM, None))
check("HMI用V区地址先于符号判", bk.parse_hm("HMI用V区地址") == (bk.HM_V, None))
check("VW100 归 V 区", bk.parse_hm("VW100") == (bk.HM_V, None))
check("没有HMI", bk.parse_hm("没有HMI") == (bk.HM_NA, None))
check("HMI访问不确定", bk.parse_hm("不确定") == (bk.HM_UNK, None))
check("HMI访问空", bk.parse_hm("")[0] is None)
check("HMI访问认不出", bk.parse_hm("随便")[0] is None)

check("前896KB读写区", bk.parse_zone("前896KB读写区") == (bk.ZONE_RW, None))
check("后128KB只读区", bk.parse_zone("后128KB只读区") == (bk.ZONE_RO, None))
check("两边都有不被 896/128 抢走", bk.parse_zone("两边都有") == (bk.ZONE_BOTH, None))
check("裸「只读」归只读区", bk.parse_zone("只读") == (bk.ZONE_RO, None))
check("裸 896 归读写区", bk.parse_zone("896") == (bk.ZONE_RW, None))
check("裸 128 归只读区", bk.parse_zone("128") == (bk.ZONE_RO, None))
check("区段不确定", bk.parse_zone("不确定") == (bk.ZONE_UNK, None))
check("区段空", bk.parse_zone("")[0] is None)
check("区段认不出", bk.parse_zone("随便")[0] is None)

check("要写", bk.parse_write("要写") == (bk.WR_YES, None))
check("只读", bk.parse_write("只读") == (bk.WR_RO, None))
check("不写归只读", bk.parse_write("不写") == (bk.WR_RO, None))
check("裸「改」归要写", bk.parse_write("改") == (bk.WR_YES, None))
check("读写意图不确定", bk.parse_write("不确定") == (bk.WR_UNK, None))
check("读写意图空", bk.parse_write("")[0] is None)
check("读写意图认不出", bk.parse_write("随便")[0] is None)

check("占用 800", bk.parse_kb("800") == (800, None))
check("占用带空格", bk.parse_kb(" 1024 ") == (1024, None))
check("占用 1MB 换算成 1024", bk.parse_kb("1MB") == (1024, None))
check("占用 1.2MB 换算成 1229", bk.parse_kb("1.2MB") == (1229, None))
check("占用 0 能读出", bk.parse_kb("0") == (0, None))
check("占用空", bk.parse_kb("")[0] is None and "为空" in bk.parse_kb("")[1])
check("占用不涉及算空不算 0", bk.parse_kb("不涉及")[0] is None)
check("占用没数字", bk.parse_kb("很多")[0] is None
      and "没有数字" in bk.parse_kb("很多")[1])

check("强制 50", bk.parse_forces("50") == (50, None))
check("强制带千分位", bk.parse_forces("1,024") == (1024, None))
check("强制 0 能读出", bk.parse_forces("0") == (0, None))
check("强制数空", bk.parse_forces("")[0] is None
      and "为空" in bk.parse_forces("")[1])
check("强制数不涉及算空不算 0", bk.parse_forces("不涉及")[0] is None)
check("强制数没数字", bk.parse_forces("很多")[0] is None)

check("状态图表里强制", bk.parse_fm("状态图表里强制") == (bk.FM_CHART, None))
check("程序状态先于程序判", bk.parse_fm("程序状态") == (bk.FM_CHART, None))
check("程序里用指令强制", bk.parse_fm("程序里用指令强制") == (bk.FM_PROG, None))
check("裸「指令」归程序里", bk.parse_fm("指令") == (bk.FM_PROG, None))
check("没强制", bk.parse_fm("没强制") == (bk.FM_NA, None))
check("强制位置不确定", bk.parse_fm("不确定") == (bk.FM_UNK, None))
check("强制位置空", bk.parse_fm("")[0] is None)
check("强制位置认不出", bk.parse_fm("随便")[0] is None)

check("一切正常", bk.parse_result("一切正常") == (bk.RES_OK, None))
check("程序报错", bk.parse_result("程序报错") == (bk.RES_PLC, None))
check("编译报错也归程序报错", bk.parse_result("编译报错") == (bk.RES_PLC, None))
check("HMI读不到", bk.parse_result("HMI读不到") == (bk.RES_HMI, None))
check("写不进去", bk.parse_result("写不进去") == (bk.RES_WRITE, None))
check("强制报错不被「报错」抢走", bk.parse_result("强制报错") == (bk.RES_FORCE, None))
check("还没试", bk.parse_result("还没试") == (bk.RES_NOTYET, None))
check("结果不确定", bk.parse_result("不确定") == (bk.RES_UNK, None))
check("结果空", bk.parse_result("")[0] is None)
check("结果认不出", bk.parse_result("看不出")[0] is None)

check("正常", bk.parse_verdict("正常") == ("正常", None))
check("不正常不被「正常」吃掉", bk.parse_verdict("不正常") == ("有风险", None))
check("有风险", bk.parse_verdict("有风险") == ("有风险", None))
check("结论不确定", bk.parse_verdict("不确定") == ("不确定", None))
check("「判不了」也算不确定", bk.parse_verdict("判不了") == ("不确定", None))
check("结论空", bk.parse_verdict("")[0] is None)
check("结论认不出", bk.parse_verdict("还行")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("BK0 认不出结论", codes([row(verdict="还行")]) == ["BK0"])
check("BK0 认不出版本", codes([row(ver="新版本")]) == ["BK0"])
check("BK0 认不出程序访问", codes([row(pl="随便访问")]) == ["BK0"])
check("BK0 认不出强制位置", codes([row(fm="随便")]) == ["BK0"])
check("BK0 空着不算填错", codes([row(kb="")]) == [])
check("BK0 压掉后面的码", codes([row(ver="新版本", pl="程序里绝对地址")]) == ["BK0"])
check("结论认不出只报一条 BK0",
      codes([row(verdict="还行", ver="新版本")]) == ["BK0"],
      str(codes([row(verdict="还行", ver="新版本")])))

check("BK1 V2.x", codes([row(ver="V2.8", result="程序报错")]) == ["BK1"])
check("BK1 文案引官方原话",
      "S7-200 SMART V3.0新增了基于可编程变量的DB2用户存储区域" in texts([row(ver="V2.8")]))
check("BK1 文案讲这个区压根不存在",
      "这个区压根不存在" in texts([row(ver="V2.8")]))
check("BK1 之后不再判 BK2",
      codes([row(ver="V2.8", pl="程序里绝对地址", result="程序报错")]) == ["BK1"])

check("BK2 程序里绝对地址",
      codes([row(pl="程序里绝对地址", result="程序报错")]) == ["BK2"])
check("BK2 文案引官方原话",
      "只能使用符号寻址来访问DB2" in texts([row(pl="程序里绝对地址")]))
check("BK2 文案讲不是软件有 bug",
      "不是软件有 bug" in texts([row(pl="程序里绝对地址")]))
check("BK2 符号寻址不报", codes([row(pl="程序里符号寻址")]) == [])

check("BK3 HMI 用符号", codes([row(hm="HMI符号", result="HMI读不到")]) == ["BK3"])
check("BK3 文案引官方原话",
      "必须使用绝对寻址来访问DB2区域" in texts([row(hm="HMI符号")]))
check("BK3 文案讲两侧正好相反",
      "正好相反" in texts([row(hm="HMI符号")]))
check("BK3 HMI 用绝对地址不报", codes([row(hm="HMI绝对地址")]) == [])

check("BK4 后 128 KB 要写",
      codes([row(zone="后128KB只读区", write="要写", result="写不进去")]) == ["BK4"])
check("BK4 两边都有且要写",
      codes([row(zone="两边都有", write="要写", result="写不进去")]) == ["BK4"])
check("BK4 文案引官方原话",
      "前896KB存储为读/写，后128KB为只读" in texts([row(zone="后128KB只读区")]))
check("BK4 只读区只读不报",
      codes([row(zone="后128KB只读区", write="只读")]) == [])

check("BK5 占用 1025",
      codes([row(kb="1025", result="程序报错")]) == ["BK5"])
check("BK5 文案带实际值", "1025 KB" in texts([row(kb="1025")]))
check("BK5 文案讲没有余量", "没有余量" in texts([row(kb="1025")]))
check("BK5 1.2MB 也超", codes([row(kb="1.2MB", result="程序报错")]) == ["BK5"])
check("占用正好 1024 不报", codes([row(kb="1024")]) == [])
check("占用正好 1MB 不报", codes([row(kb="1MB")]) == [])

check("BK6 强制 129",
      codes([row(forces="129", result="强制报错")]) == ["BK6"])
check("BK6 文案引官方原话",
      "128 个用于强制的基本类型" in texts([row(forces="129")]))
check("BK6 文案讲数的是成员不是变量",
      "数的是成员不是变量" in texts([row(forces="129")]))
check("强制正好 128 不报", codes([row(forces="128")]) == [])

check("BK7 想在程序里强制", codes([row(fm="程序里用指令强制")]) == ["BK7"])
check("BK7 是 WARN",
      [x["severity"] for x in run([row(fm="程序里用指令强制")])[0]] == ["WARN"])
check("BK7 文案讲没有 FORCE 这类指令",
      "没有 FORCE 这一类指令" in texts([row(fm="程序里用指令强制")]))
check("没强制不报 BK7", codes([row(fm="没强制")]) == [])

check("BK8 HMI 用 V 区地址",
      codes([row(hm="HMI用V区地址", result="HMI读不到")]) == ["BK8"])
check("BK8 文案讲不在 V 区里",
      "DB2 的变量不在 V 区里" in texts([row(hm="HMI用V区地址")]))

check("BK9 结论正常但程序报错",
      codes([row(result="程序报错", verdict="正常")]) == ["BK9"])
check("BK9 结论正常且有别的原因",
      codes([row(hm="HMI符号", result="HMI读不到", verdict="正常")]) == ["BK3", "BK9"])
check("BK9 结果还没试也算不符",
      codes([row(result="还没试", verdict="正常")]) == ["BK9"])
check("BK9 文案讲改成有风险",
      "改成有风险" in texts([row(result="程序报错", verdict="正常")]))

# ================================================================ 4 叠加与边界
print("---- 4 叠加与边界 ----")
two = codes([row(pl="程序里绝对地址", hm="HMI用V区地址", result="程序报错")])
check("BK2 与 BK8 是两个方向可同时命中", two == ["BK2", "BK8"], str(two))
pair = codes([row(zone="后128KB只读区", write="要写", kb="1100",
                  result="写不进去")])
check("BK4 与 BK5 可同时命中", pair == ["BK4", "BK5"], str(pair))
three = codes([row(pl="程序里绝对地址", kb="2000", forces="200",
                   result="程序报错")])
check("BK2 BK5 BK6 可同时命中", three == ["BK2", "BK5", "BK6"], str(three))
check("1024 KB 是上界不是越界", codes([row(kb="1024")]) == [])
check("1025 KB 就越界了", codes([row(kb="1025")]) == ["BK5"])
check("896 KB 落在读写区不报", codes([row(zone="前896KB读写区", kb="896")]) == [])
check("128 个强制正好不超", codes([row(forces="128")]) == [])
check("129 个强制就越界了", codes([row(forces="129")]) == ["BK6"])
check("四道边界一起压也干净",
      codes([row(kb="1024", forces="128", zone="后128KB只读区",
                 write="只读")]) == [])

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
check("干净行零问题零判不了", run([row()]) == ([], [], ""))
check("干净行退 0", run_main(["check", str(write([row()]))])[0] == 0)
check("程序不访问不报 BK2", codes([row(pl="程序不访问")]) == [])
check("没有 HMI 不报 BK3 也不报 BK8", codes([row(hm="没有HMI")]) == [])
check("结论写有风险不报 BK9", codes([row(verdict="有风险")]) == [])
check("状态图表里强制不报 BK7", codes([row(fm="状态图表里强制")]) == [])
check("render 里没有粗体",
      "**" not in bk.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("版本不确定", len(blinds([row(ver="不确定")])) == 1)
check("程序访问不确定", len(blinds([row(pl="不确定")])) == 1)
check("HMI 访问不确定", len(blinds([row(hm="不确定")])) == 1)
check("区段不确定", len(blinds([row(zone="不确定")])) == 1)
check("读写意图不确定", len(blinds([row(write="不确定")])) == 1)
check("占用空", len(blinds([row(kb="")])) == 1)
check("占用不涉及算判不了不算填错",
      codes([row(kb="不涉及")]) == [] and len(blinds([row(kb="不涉及")])) == 1)
check("强制数空", len(blinds([row(forces="")])) == 1)
check("强制数不涉及算判不了不算填错",
      codes([row(forces="不涉及")]) == [] and len(blinds([row(forces="不涉及")])) == 1)
check("强制位置不确定", len(blinds([row(fm="不确定")])) == 1)
check("强制位置不涉及算没强制",
      codes([row(fm="不涉及")]) == [] and blinds([row(fm="不涉及")]) == [])
check("结果不确定", len(blinds([row(result="不确定")])) == 1)
check("还没试算判不了", len(blinds([row(result="还没试")])) == 1)
check("还没试的文案讲前置条件能核对",
      "八项前置条件能核对" in blinds([row(result="还没试")])[0])
check("八项都对结果不对算判不了",
      len(blinds([row(result="程序报错")])) == 1
      and codes([row(result="程序报错")]) == [])
check("八项都对结果不对时讲断在表没问到的环节",
      "表里没有列" in blinds([row(result="程序报错")])[0])
check("同一行不重复报判不了",
      len(blinds([row(kb="", result="程序报错")])) == 1,
      str(blinds([row(kb="", result="程序报错")])))
check("前一行判不了不影响后一行",
      len(blinds([row(ver="不确定", obj="设备Y"),
                  row(result="程序报错", obj="设备Z")])) == 2)
check("判不了退 2", run_main(["check", str(write([row(result="还没试")]))])[0] == 2)
check("判不了不写进问题", run([row(result="还没试")])[0] == [])

# ================================================================ 7 输出
print("---- 7 输出 ----")
p_ok = write([row()])
check("干净退 0", run_main(["check", str(p_ok)])[0] == 0)
p_bad = write([row(kb="1200")])
check("有问题退 1", run_main(["check", str(p_bad)])[0] == 1)
check("文件不存在退 3", run_main(["check", str(TMP / "nope.csv")])[0] == 3)
p_miss = write([["A", "程序里符号寻址"]], header=["设备", "程序访问方式"])
code_miss, out_miss = run_main(["check", str(p_miss)])
check("表头缺列退 3", code_miss == 3)
check("表头缺列讲缺哪个", "缺列" in out_miss and "结论" in out_miss)
code_json, out_json = run_main(["check", str(p_bad), "--json"])
obj = json.loads(out_json)
check("--json 可解析", obj["rows"] == 1)
check("--json 有 findings", len(obj["findings"]) == 1)
check("--json 有 boundary", len(obj["boundary"]) == 8)
check("--json 有 codes", obj["codes"]["BK7"] == "WARN")
code_map, out_map = run_main(["check", str(p_bad), "--map"])
check("--map 前置说明", "十条码" in out_map)
check("--map 退 1", code_map == 1)
check("map 子命令退 0", run_main(["map"])[0] == 0)
check("paths 子命令退 0", run_main(["paths"])[0] == 0)
map_txt = run_main(["map"])[1]
check("map 无粗体", "**" not in map_txt)
check("paths 无粗体", "**" not in run_main(["paths"])[1])
check("map 无裸盲区", "盲区" not in map_txt)
check("map 讲 1 MB 怎么分", "前 896 KB 读/写" in map_txt
      and "后 128 KB 只读" in map_txt and "正好用完" in map_txt)
check("map 讲程序里只能符号", "在PLC编程中，只能使用符号寻址来访问DB2" in map_txt)
check("map 讲 HMI 必须绝对", "必须使用绝对寻址来访问DB2区域" in map_txt)
check("map 讲强制口径是成员", "计数包括所有基本数据类型节点成员变量" in map_txt)
check("map 讲判定先后", "BK0 -> BK1" in map_txt)
check("map 讲 BK2 与 BK8 是两个方向", "两个方向的错" in map_txt)
check("map 讲 BK4 与 BK5 可同时命中", "BK4 与 BK5 可以同时命中" in map_txt)

mix = [row(fm="程序里用指令强制", obj="设备S"),
       row(kb="1200", obj="设备X")]
f_mix, b_mix, _ = run(mix)
out_mix = bk.render(f_mix, b_mix, [1, 2])
check("WARN 排在 ERROR 之后",
      out_mix.index("[WARN]") > out_mix.index("[ERROR]"), out_mix[:160])
check("render 头部有行数", "核对 2 行" in out_mix)
check("render 有边界节", "边界：" in out_mix)
check("有问题时不写「这条链是通的」", "这一条链是通的" not in out_mix)
f_b, b_b, _ = run([row(kb="1200"), row(result="还没试")])
check("render 讲判不了不是通过", "不是通过" in bk.render(f_b, b_b, [1, 2]))
check("干净时才写「这条链是通的」",
      "这一条链是通的" in bk.render([], [], [{"_row": 1, "_obj": "x"}]))

# ================================================================ 8 demo
print("---- 8 demo ----")
p_demo = TMP / "demo.csv"
code_demo, out_demo = run_main(["demo"])
check("demo 退 0", code_demo == 0)
p_demo.write_text(out_demo, encoding="utf-8")
rs_demo, err_demo = bk.load_rows(p_demo)
check("demo 能读", err_demo == "" and len(rs_demo) == 29, err_demo)
f_demo, b_demo = bk.check(rs_demo)
check("demo 二十四条问题", len(f_demo) == 24, str(len(f_demo)))
check("demo 五条判不了", len(b_demo) == 5, str(len(b_demo)))
demo_codes = {x["code"] for x in f_demo}
check("demo 十条码全覆盖", demo_codes == set(bk.CHECK_CODES),
      str(sorted(set(bk.CHECK_CODES) - demo_codes)))
check("demo 只有 BK7 是 WARN",
      {x["code"] for x in f_demo if x["severity"] == "WARN"} == {"BK7"})
check("demo 退 1", run_main(["check", str(p_demo)])[0] == 1)
check("demo 表头十二列", bk._DEMO_HEADER.split(",") == COLS,
      str(bk._DEMO_HEADER))
check("demo 每行十二格", all(len(r) == 12 for r in bk._demo_rows()))

# ================================================================ 9 读表
print("---- 9 读表 ----")
alias = ["设备", "版本", "程序怎么访问", "HMI怎么访问", "所在区段", "读写意图",
         "占用KB", "强制数", "在哪强制", "现象", "判断", "说明"]
f_a, b_a, err_a = run([row()], header=alias)
check("别名表头能读", err_a == "" and f_a == [], err_a)
p_gbk = TMP / "gbk.csv"
p_gbk.write_bytes(csv_text([row(kb="1200")]).encode("gbk"))
rs_g, err_g = bk.load_rows(p_gbk)
check("gbk 能读", err_g == "" and len(rs_g) == 1, err_g)
p_bom = TMP / "bom.csv"
p_bom.write_bytes(b"\xef\xbb\xbf" + csv_text([row()]).encode("utf-8"))
rs_b, err_b = bk.load_rows(p_bom)
check("BOM 能读", err_b == "" and len(rs_b) == 1, err_b)
p_empty = TMP / "empty.csv"
p_empty.write_text("", encoding="utf-8")
check("空文件报没内容", "没有内容" in bk.load_rows(p_empty)[1])
p_head = TMP / "head.csv"
p_head.write_text(",".join(COLS) + "\n", encoding="utf-8")
check("只有表头报没数据行", "没有数据行" in bk.load_rows(p_head)[1])
rs_noobj, _e = bk.load_rows(write([row(obj="")]))
check("空对象名兜底用行号", rs_noobj[0]["_obj"] == "1", str(rs_noobj[0]["_obj"]))

# ================================================================ 10 文档与编码
print("---- 10 文档与编码 ----")
check("文档讲 V3.0 新增 DB2",
      "S7-200 SMART V3.0新增了基于可编程变量的DB2用户存储区域" in DOC)
check("文档讲 1 MB 怎么分",
      "DB2 区域的大小为 1 MB。 前896KB存储为读/写，后128KB为只读" in DOC)
check("文档讲程序里只能符号", "在PLC编程中，只能使用符号寻址来访问DB2" in DOC)
check("文档讲 HMI 必须绝对", "PLC与 HMI 通信时，必须使用绝对寻址来访问DB2区域" in DOC)
check("文档讲未绑定地址自动落 DB2",
      "所有未绑定到地址的全局变量和 FB 实例的地址均在 DB2 区域中分配" in DOC)
check("文档讲所有类型能用所有指令",
      "DB2 区域中所有类型的变量均可使用所有指令" in DOC)
check("文档讲强制上限 128",
      "DB2 区域最多支持 128 个用于强制的基本类型" in DOC)
check("文档讲强制计数展开",
      "计数包括所有基本数据类型节点成员变量" in DOC)
check("文档讲强制只在状态图表与程序状态",
      "在状态图表和程序状态中，均可读写、强制和取消强制 DB2 区域中的变量" in DOC)
check("文档有十条码表", all(f"| {c} |" in DOC for c in bk.CHECK_CODES))
check("文档有来源表", "## 来源" in DOC)
check("文档有边界节", "## 十、不判什么" in DOC)
check("文档标了 inferred 的那一条", "inferred" in DOC and "没有强制指令" in DOC)
check("脚本无盘符绝对路径", "C:\\" not in SRC and "C:/" not in SRC)
check("脚本是纯 LF",
      (ROOT / "scripts" / "db2_region_check.py").read_bytes().count(b"\r\n") == 0)
check("参考页是 CRLF",
      (ROOT / "references" / "db2-region.md").read_bytes().count(b"\r\n") > 0)
check("参考页是 CRLF 到底",
      (ROOT / "references" / "db2-region.md").read_bytes().count(b"\r\n")
      == (ROOT / "references" / "db2-region.md").read_bytes().count(b"\n"))
check("脚本不写文件", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC
      and "socket" not in SRC)
check("SEEN 覆盖到九条以上", len(SEEN) >= 9, str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
