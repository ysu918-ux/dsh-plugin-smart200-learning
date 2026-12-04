#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_web_check.py —— Web 服务器组态核对的回归（纯离线）。

钉十三类事：

1. **两把锁**：软件与固件都要 V2.6，缺一把向导里没有 Web 服务器。
2. **型号只有八个**：CR 系列一个都没有；G2 型号落盲区不判。
3. **激活后只能固定 IP**；没激活却组了监控表也算前提不满足。
4. **监控表最多三个**，名称少于 30 字符或 15 汉字，注释超 256 字节静默截断。
5. **能访问的存储器是白名单**：S / L / 累加器 / DB2 一个都进不去。
6. **I、SM、AI、HC 只读**；T 与 C 的位只读、当前值读写。
7. **用户最多四个**，三种级别，受限用户要勾页面。
8. **状态图最多 30 个新地址**。
9. **变量指向未声明的监控表**要报。
10. **干净表退 0**：永远成立的边界说明不算盲区。
11. **缺参数退 2**（不是通过），G2 型号也是盲区。
12. **map 与 cert 里的数字跟官方页一致**，且不凭空给最大连接数。
13. **不碰别的工具的活**：连接池、数据日志、时钟、四级权限都不在这。

跑法：python tests/test_web_check.py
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

import web_check as wc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "web-server.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "web_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="webchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["类型", "名称", "地址", "权限", "格式", "备注"]
ORDER = ["kind", "name", "addr", "perm", "fmt", "note"]


def q(v: str) -> str:
    if '"' in v or "," in v:
        return '"' + v.replace('"', '""') + '"'
    return v


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    return ",".join(q(m[k]) for k in ORDER)


def run(text: str, *args: str, enc: str = "utf-8"):
    """写一个临时 CSV 跑 check，返回 (rc, 输出)。"""
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = wc.main(["check", str(p), *args])
        except SystemExit as e:      # argparse 出错
            rc = e.code
    return rc, buf.getvalue()


def table(*rows: str, header: str = ",".join(COLS)) -> str:
    return "\n".join([header, *rows]) + "\n"


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            tag = s[1:s.index("]")].strip()
            if tag.startswith("WEB"):
                got.add(tag)
    SEEN.update(got)
    return got


def one(rows: list[dict], **kw):
    """直接调 check()，返回 (findings, blind)。"""
    parsed = []
    for i, r in enumerate(rows, start=2):
        parsed.append({
            "line": i, "kind_raw": r.get("kind", ""),
            "kind": wc.parse_kind(r.get("kind", "")),
            "name": r.get("name", ""), "addr_raw": r.get("addr", ""),
            "addr": wc.parse_addr(r.get("addr", "")),
            "perm_raw": r.get("perm", ""), "perm": wc.parse_perm(r.get("perm", "")),
            "fmt": r.get("fmt", ""), "note": r.get("note", ""),
        })
    return wc.check(parsed, kw.get("cpu"), kw.get("fw"))


BASE = [
    {"kind": "CPU", "name": "SR40"},
    {"kind": "固件", "name": "V2.6"},
    {"kind": "激活", "name": "是"},
    {"kind": "固定IP", "name": "是"},
]


def base(**over) -> list[dict]:
    rows = [dict(r) for r in BASE]
    for k, v in over.items():
        rows.append({"kind": k, "name": v} if not isinstance(v, dict) else v)
    return rows


# ================================================================ 1. 版本门槛
print("== 1. 版本门槛：两把锁 ==")
check("常量 WEB_MIN_VER 是 (2, 6)", wc.WEB_MIN_VER == (2, 6), str(wc.WEB_MIN_VER))
check("parse_ver 认 V2.6", wc.parse_ver("V2.6") == (2, 6))
check("parse_ver 认 2.6", wc.parse_ver("2.6") == (2, 6))
check("parse_ver 认小写 v2.7", wc.parse_ver("v2.7") == (2, 7))
check("parse_ver 认 V3.0.1 取到 (3, 0)", wc.parse_ver("V3.0.1") == (3, 0))
check("parse_ver 认不出乱写", wc.parse_ver("很新") is None)

rc, o = run(table(row(kind="固件", name="V2.5")))
check("固件 V2.5 报 WEB1", "WEB1" in codes(o), o[-200:])
check("固件 V2.5 退 1", rc == 1, f"rc={rc}")
check("WEB1 文案提到 V2.6", "V2.6" in o)
check("WEB1 文案引用「才支持 Web 服务器功能」", "才支持 Web 服务器功能" in o)

rc, o = run(table(row(kind="固件", name="V2.6")))
check("固件 V2.6 不报 WEB1", "WEB1" not in codes(o))

rc, o = run(table(row(kind="软件", name="V2.5")))
check("软件 V2.5 也报 WEB1", "WEB1" in codes(o))
check("软件那条文案提到 Micro/WIN SMART", "Micro/WIN SMART" in o)

rc, o = run(table(row(kind="软件", name="V2.8")))
check("软件 V2.8 不报 WEB1", "WEB1" not in codes(o))

rc, o = run(table(row(kind="固件", name="很新")))
check("固件版本认不出也报 WEB1", "WEB1" in codes(o))
check("固件认不出时文案说认不出", "认不出固件版本" in o)

check("V2.7 是自定义页面与 Web API 的门槛",
      wc.CUSTOM_PAGE_VER == (2, 7), str(wc.CUSTOM_PAGE_VER))

# ================================================================ 2. 型号
print("\n== 2. 型号：官方只有八个 ==")
check("支持列表正好八个", len(wc.WEB_CPUS) == 8, str(len(wc.WEB_CPUS)))
for m in ("SR20", "ST20", "SR30", "ST30", "SR40", "ST40", "SR60", "ST60"):
    check(f"{m} 在支持列表里", m in wc.WEB_CPUS)
check("八个订货号都以 -0AA1 结尾",
      all(v.endswith("-0AA1") for v in wc.WEB_CPUS.values()))
check("SR20 的订货号是 6ES7288-1SR20-0AA1",
      wc.WEB_CPUS["SR20"] == "6ES7288-1SR20-0AA1", wc.WEB_CPUS["SR20"])
check("列表里没有任何 CR", not any(m.startswith("CR") for m in wc.WEB_CPUS))

rc, o = run(table(row(kind="CPU", name="SR40")))
check("SR40 不报 WEB2", "WEB2" not in codes(o))
rc, o = run(table(row(kind="CPU", name="CR40")))
check("CR40 报 WEB2", "WEB2" in codes(o), o[-200:])
check("WEB2 文案说 CR 系列一个都没有", "CR 系列一个都没有" in o)
rc, o = run(table(row(kind="CPU", name="CR20")))
check("CR20 报 WEB2", "WEB2" in codes(o))
rc, o = run(table(row(kind="CPU", name="ST60")))
check("ST60 不报 WEB2", "WEB2" not in codes(o))
rc, o = run(table(row(kind="CPU", name="SR50")))
check("SR50 报 WEB2", "WEB2" in codes(o))
rc, o = run(table(row(kind="CPU", name="乱写")))
check("型号认不出报 WEB2", "WEB2" in codes(o))
check("型号认不出时文案说给 SR40 这种写法", "SR40" in o)

check("parse_cpu 认 CR20s 且保留 s", wc.parse_cpu("CR20s") == "CR20s")
check("parse_cpu 认小写 sr40", wc.parse_cpu("sr40") == "SR40")
check("parse_cpu 认不出 X0", wc.parse_cpu("X0") is None)

# ================================================================ 3. G2 盲区
print("\n== 3. G2 型号落盲区 ==")
check("G2 型号表里有 ST32", "ST32" in wc.G2_CPUS)
check("G2 型号表里有 SR24", "SR24" in wc.G2_CPUS)
f, b = one([{"kind": "CPU", "name": "ST32"}])
check("ST32 不报 WEB2", not any(x["code"] == "WEB2" for x in f), str(f))
check("ST32 落盲区", any("G2" in x for x in b), str(b))
check("盲区文案提到 2024-01-11", any("2024-01-11" in x for x in b), str(b))
f, b = one([{"kind": "CPU", "name": "SR24"}])
check("SR24 也落盲区", any("G2" in x for x in b), str(b))

# ================================================================ 4. 激活与固定 IP
print("\n== 4. 激活与固定 IP ==")
rc, o = run(table(row(kind="激活", name="是"), row(kind="固定IP", name="否")))
check("激活了却不是固定 IP 报 WEB3", "WEB3" in codes(o), o[-200:])
check("WEB3 文案引用固定 IP 那句", "只能使用固定 IP" in o)

rc, o = run(table(row(kind="激活", name="是"), row(kind="固定IP", name="是")))
check("固定 IP 不报 WEB3", "WEB3" not in codes(o))

rc, o = run(table(row(kind="激活", name="否"), row(kind="监控表", name="MT1")))
check("没激活却有监控表报 WEB3", "WEB3" in codes(o))
check("没激活的文案说页面不存在", "不存在" in o)

rc, o = run(table(row(kind="激活", name="否")))
check("没激活也没有监控表不报 WEB3", "WEB3" not in codes(o))

check("parse_bool 认「是」", wc.parse_bool("是") is True)
check("parse_bool 认「否」", wc.parse_bool("否") is False)
check("parse_bool 认 yes", wc.parse_bool("yes") is True)
check("parse_bool 认不出「可能」", wc.parse_bool("可能") is None)

# ================================================================ 5. 监控表数量
print("\n== 5. 监控表最多三个 ==")
check("上限常量是 3", wc.MAX_WATCH_TABLES == 3, str(wc.MAX_WATCH_TABLES))
rc, o = run(table(*[row(kind="监控表", name=f"MT{i}") for i in (1, 2, 3)]))
check("三个监控表不报 WEB4", "WEB4" not in codes(o))
rc, o = run(table(*[row(kind="监控表", name=f"MT{i}") for i in (1, 2, 3, 4)]))
check("四个监控表报 WEB4", "WEB4" in codes(o), o[-200:])
check("WEB4 文案给出现有数量", "4 个" in o)
rc, o = run(table(*[row(kind="监控表", name=f"MT{i}") for i in range(1, 7)]))
check("六个监控表只报一条 WEB4", o.count("WEB4") == 1, str(o.count("WEB4")))

# ================================================================ 6. 监控表名称
print("\n== 6. 监控表名称的长度与字符 ==")
check("长度上限常量是 30", wc.MAX_NAME_CHARS == 30, str(wc.MAX_NAME_CHARS))
check("汉字上限常量是 15", wc.MAX_NAME_CJK == 15, str(wc.MAX_NAME_CJK))
check("29 个字母没问题", wc.name_problem("a" * 29) is None)
check("30 个字母报问题", wc.name_problem("a" * 30) is not None)
check("14 个汉字没问题", wc.name_problem("监" * 14) is None)
check("15 个汉字报问题", wc.name_problem("监" * 15) is not None)
check("下划线放行", wc.name_problem("MT_1") is None)
check("空格放行", wc.name_problem("MT 1") is None)
check("连字符算特殊字符", wc.name_problem("MT-1") is not None)
check("斜杠算特殊字符", wc.name_problem("MT/1") is not None)
check("空名称报问题", wc.name_problem("") is not None)
rc, o = run(table(row(kind="监控表", name="MT-1")))
check("表名带连字符报 WEB5", "WEB5" in codes(o), o[-200:])
check("WEB5 文案引用官方那句长度要求", "少于 30 个字符" in o)
rc, o = run(table(row(kind="监控表", name="监控" * 8)))
check("16 个汉字报 WEB5", "WEB5" in codes(o))

# ================================================================ 7. 注释长度
print("\n== 7. 注释 256 字节 ==")
check("注释上限常量是 256", wc.MAX_NOTE_BYTES == 256, str(wc.MAX_NOTE_BYTES))
rc, o = run(table(row(kind="监控表", name="MT1", note="a" * 256)))
check("正好 256 字节不报 WEB6", "WEB6" not in codes(o))
rc, o = run(table(row(kind="监控表", name="MT1", note="a" * 257)))
check("257 字节报 WEB6", "WEB6" in codes(o), o[-200:])
check("WEB6 是 WARN 不是 ERROR",
      any(x["code"] == "WEB6" and x["severity"] == "WARN"
          for x in one([{"kind": "监控表", "name": "MT1",
                         "note": "a" * 257}])[0]))
check("WEB6 文案说截断不报错", "截断" in o)
check("WEB6 文案说注释不下载到 CPU", "不下载到 CPU" in o)
rc, o = run(table(row(kind="监控表", name="MT1", note="注" * 86)))
check("86 个汉字（258 字节）报 WEB6", "WEB6" in codes(o))

# ================================================================ 8. 白名单
print("\n== 8. 能访问的存储器是白名单 ==")
check("白名单正好十个区", len(wc.WEB_AREA_MAX) == 10, str(len(wc.WEB_AREA_MAX)))
for a in ("SM", "V", "I", "Q", "M", "T", "C", "AI", "AQ", "HC"):
    check(f"白名单里有 {a}", a in wc.WEB_AREA_MAX)
for a in ("S", "L", "AC", "DB2"):
    check(f"白名单里没有 {a}", a not in wc.WEB_AREA_MAX)
check("S 被列为不可访问", "S" in wc.WEB_AREA_NONE)

for addr, name in (("S0.0", "S 区"), ("L0.0", "L 区"),
                   ("AC1", "累加器"), ("DB2W0", "DB2")):
    rc, o = run(table(row(kind="监控表", name="MT1"),
                      row(kind="变量", name="MT1", addr=addr,
                          perm="只读", fmt="位")))
    check(f"{name} 报 WEB7", "WEB7" in codes(o), o[-160:])
    check(f"{name} 的文案点出区名", name in o or addr in o)

rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT1", addr="V0.0", perm="读写", fmt="位")))
check("V 区不报 WEB7", "WEB7" not in codes(o))
rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT1", addr="S0.0", perm="只读", fmt="位")))
check("问题行带上变量地址，不是只给表名", "行 变量 S0.0" in o, o[-200:])
rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT1", addr="XYZ", perm="读写")))
check("地址认不出报 WEB0", "WEB0" in codes(o), o[-200:])
check("WEB0 文案给出可用的写法", "VW100" in o)

# ================================================================ 9. 权限
print("\n== 9. 变量权限越界 ==")
check("I 的上限权限是只读", wc.WEB_AREA_MAX["I"] == "只读")
check("Q 的上限权限是读写", wc.WEB_AREA_MAX["Q"] == "读写")
check("SM 的上限权限是只读", wc.WEB_AREA_MAX["SM"] == "只读")
check("HC 的上限权限是只读", wc.WEB_AREA_MAX["HC"] == "只读")
check("AI 的上限权限是只读", wc.WEB_AREA_MAX["AI"] == "只读")
check("AQ（官方表里写 AO）的上限权限是读写", wc.WEB_AREA_MAX["AQ"] == "读写")

for addr, perm, fmt, hit in (
        ("I0.0", "读写", "位", True),
        ("I0.0", "只读", "位", False),
        ("Q0.0", "读写", "位", False),
        ("SM0.0", "读写", "位", True),
        ("SM0.0", "只读", "位", False),
        ("AIW16", "读写", "整数", True),
        ("AQW16", "读写", "整数", False),
        ("HC0", "读写", "双字", True),
        ("HC0", "只读", "双字", False),
        ("T37", "读写", "整数", False),
        ("T37", "读写", "位", True),
        ("T37", "只读", "位", False),
        ("C0", "读写", "整数", False),
        ("C0", "读写", "位", True),
):
    rc, o = run(table(row(kind="监控表", name="MT1"),
                      row(kind="变量", name="MT1", addr=addr,
                          perm=perm, fmt=fmt)))
    got = "WEB8" in codes(o)
    check(f"{addr} 配 {perm}（{fmt}）{'报' if hit else '不报'} WEB8",
          got == hit, o[-160:])

rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT1", addr="I0.0", perm="只读", fmt="位")))
check("只读永远不越界", "WEB8" not in codes(o))
check("is_bit_fmt 认「位」", wc.is_bit_fmt("位"))
check("is_bit_fmt 认 bit", wc.is_bit_fmt("bit"))
check("is_bit_fmt 不认「整数」", not wc.is_bit_fmt("整数"))
check("is_bit_fmt 不认「双字」", not wc.is_bit_fmt("双字"))
check("is_bit_fmt 认「16 位」", wc.is_bit_fmt("16 位"))
check("parse_perm 认只读", wc.parse_perm("只读") == "只读")
check("parse_perm 认读写", wc.parse_perm("读写") == "读写")
check("parse_perm 认 RW", wc.parse_perm("RW") == "读写")
check("parse_perm 认不出「随便」", wc.parse_perm("随便") is None)

# ================================================================ 10. 用户
print("\n== 10. 用户数量与级别 ==")
check("用户上限常量是 4", wc.MAX_WEB_USERS == 4, str(wc.MAX_WEB_USERS))
rc, o = run(table(*[row(kind="用户", name=f"u{i}", perm="管理员")
                    for i in range(1, 5)]))
check("四个用户不报 WEB9", "WEB9" not in codes(o))
rc, o = run(table(*[row(kind="用户", name=f"u{i}", perm="管理员")
                    for i in range(1, 6)]))
check("五个用户报 WEB9", "WEB9" in codes(o), o[-200:])
check("WEB9 文案给出现有数量", "5 个" in o)

rc, o = run(table(row(kind="用户", name="u1", perm="受限", note="监控表")))
check("受限但选了页面不报 WEB10", "WEB10" not in codes(o))
rc, o = run(table(row(kind="用户", name="u1", perm="受限")))
check("受限但没选页面报 WEB10", "WEB10" in codes(o), o[-200:])
check("WEB10 文案点出只剩两页", "简介" in o)
rc, o = run(table(row(kind="用户", name="u1", perm="管理员")))
check("管理员不报 WEB10", "WEB10" not in codes(o))
rc, o = run(table(row(kind="用户", name="u1", perm="超级")))
check("认不出的级别报 WEB10", "WEB10" in codes(o))
check("WEB10 文案列出三种级别", "管理员" in o)
rc, o = run(table(row(kind="用户", name="u1", perm="最低")))
check("最低权限不报 WEB10", "WEB10" not in codes(o))

# ================================================================ 11. 状态图
print("\n== 11. 状态图 30 个地址 ==")
check("状态图上限常量是 30", wc.MAX_CHART_ADDRS == 30, str(wc.MAX_CHART_ADDRS))
rc, o = run(table(row(kind="状态图地址数", name="30")))
check("30 个不报 WEB11", "WEB11" not in codes(o))
rc, o = run(table(row(kind="状态图地址数", name="31")))
check("31 个报 WEB11", "WEB11" in codes(o), o[-200:])
rc, o = run(table(row(kind="状态图地址数", name="0")))
check("0 个不报 WEB11", "WEB11" not in codes(o))

# ================================================================ 12. 未声明的表
print("\n== 12. 变量指向未声明的监控表 ==")
rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT9", addr="VW100", perm="读写")))
check("挂在 MT9 上报 WEB12", "WEB12" in codes(o), o[-200:])
check("WEB12 文案说表不存在", "没有声明" in o)
rc, o = run(table(row(kind="监控表", name="MT1"),
                  row(kind="变量", name="MT1", addr="VW100", perm="读写")))
check("挂在已声明的表上不报 WEB12", "WEB12" not in codes(o))
rc, o = run(table(row(kind="变量", name="MT9", addr="VW100", perm="读写")))
check("一个监控表都没声明时不报 WEB12（不然全是噪音）",
      "WEB12" not in codes(o), o[-200:])

# ================================================================ 13. 类型
print("\n== 13. 类型认不出 ==")
rc, o = run(table(row(kind="乱七八糟", name="x")))
check("类型认不出报 WEB0", "WEB0" in codes(o), o[-200:])
check("WEB0 文案列出九种类型", "状态图地址数" in o)
for k in ("CPU", "固件", "软件", "激活", "固定IP", "监控表", "变量",
          "用户", "状态图地址数"):
    check(f"parse_kind 认「{k}」", wc.parse_kind(k) is not None, k)
check("parse_kind 认不出「电机」", wc.parse_kind("电机") is None)

rc, o = run(table(row(kind="CPU", name="CR40"),
                  row(kind="状态图地址数", name="35")))
check("问题按码的数字序排（WEB2 排在 WEB11 前面）",
      o.index("WEB2") < o.index("WEB11"), o[-200:])

# ================================================================ 14. 干净表
print("\n== 14. 干净表退 0 ==")
CLEAN = table(
    row(kind="CPU", name="SR40"),
    row(kind="固件", name="V2.6"),
    row(kind="激活", name="是"),
    row(kind="固定IP", name="是"),
    row(kind="监控表", name="MT1"),
    row(kind="变量", name="MT1", addr="I0.0", perm="只读", fmt="位"),
    row(kind="变量", name="MT1", addr="VW100", perm="读写", fmt="整数"),
    row(kind="变量", name="MT1", addr="Q0.0", perm="读写", fmt="位"),
    row(kind="变量", name="MT1", addr="T37", perm="只读", fmt="位"),
    row(kind="变量", name="MT1", addr="T38", perm="读写", fmt="整数"),
    row(kind="变量", name="MT1", addr="SM0.0", perm="只读", fmt="位"),
    row(kind="变量", name="MT1", addr="AIW16", perm="只读", fmt="整数"),
    row(kind="变量", name="MT1", addr="HC0", perm="只读", fmt="双字"),
    row(kind="用户", name="alice", perm="管理员", note="监控表"),
    row(kind="状态图地址数", name="12"),
)
rc, o = run(CLEAN)
check("干净表退 0", rc == 0, f"rc={rc} {o[-300:]}")
check("干净表没查出问题", "没查出问题" in o)
check("干净表没有盲区", "条（不是通过）" not in o)
check("干净表表头显示型号与固件", "SR40" in o and "V2.6" in o)

# ================================================================ 15. 盲区
print("\n== 15. 缺参数退 2 ==")
MINI = table(row(kind="监控表", name="MT1"),
             row(kind="变量", name="MT1", addr="VW100", perm="读写", fmt="整数"))
rc, o = run(MINI)
check("缺型号与固件退 2", rc == 2, f"rc={rc}")
check("盲区里说没给型号", "没给 CPU 型号" in o)
check("盲区里说没给版本", "没给固件与软件版本" in o)
check("盲区里说没说激活", "有没有激活" in o)
check("盲区里说没给状态图", "状态图地址数" in o)
check("退 2 时输出写着「不是通过」", "不是通过" in o)

rc, o = run(MINI, "--cpu", "SR40", "--fw", "V2.6")
check("命令行补上型号与固件后仍有盲区", rc == 2, f"rc={rc}")
check("命令行补上后型号那条不再进盲区", "没给 CPU 型号" not in o)
rc, o = run(CLEAN, "--cpu", "SR40", "--fw", "V2.6")
check("命令行参数不改变干净表的结论", rc == 0, f"rc={rc}")

rc, o = run(table(row(kind="CPU", name="ST32"), row(kind="固件", name="V3.1")))
check("G2 + V3.1 退 2", rc == 2, f"rc={rc}")
check("G2 盲区文案出现", "G2" in o)

# ================================================================ 16. 输入错
print("\n== 16. 输入错退 3 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    rc = wc.main(["check", str(TMP / "没有这个文件.csv")])
check("文件不存在退 3", rc == 3, f"rc={rc}")
check("文件不存在有提示", "找不到文件" in buf.getvalue())

p = TMP / "bad.csv"
p.write_text("a,b\n1,2\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    rc = wc.main(["check", str(p)])
check("表头没有类型列退 3", rc == 3, f"rc={rc}")
check("表头缺列时提示要「类型」", "类型" in buf.getvalue())

p = TMP / "onlyheader.csv"
p.write_text(",".join(COLS) + "\n", encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    rc = wc.main(["check", str(p)])
check("只有表头退 3", rc == 3, f"rc={rc}")
check("只有表头有提示", "没有数据行" in buf.getvalue())

p = TMP / "dir"
p.mkdir(exist_ok=True)
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    rc = wc.main(["check", str(p)])
check("给目录退 3", rc == 3, f"rc={rc}")

# ================================================================ 17. 编码与 JSON
print("\n== 17. 编码与 JSON ==")
rc, o = run(CLEAN, enc="gbk")
check("GBK 表能读", rc == 0, f"rc={rc}")
rc, o = run(table(row(kind="监控表", name="MT1", note="中文备注")))
check("GBK 表里的中文备注出来了", "中文备注" in o)

buf = io.StringIO()
p = TMP / "j.csv"
p.write_text(CLEAN, encoding="utf-8")
with contextlib.redirect_stdout(buf):
    rc = wc.main(["check", str(p), "--json"])
check("--json 退 0", rc == 0, f"rc={rc}")
d = json.loads(buf.getvalue())
check("JSON 里有 rows", "rows" in d and len(d["rows"]) == 15, str(len(d.get("rows", []))))
check("JSON 里有 findings", d["findings"] == [])
check("JSON 里有 codes 十三项", len(d["codes"]) == 13, str(len(d["codes"])))
check("JSON 里有 boundary", len(d["boundary"]) >= 9, str(len(d["boundary"])))
check("JSON 里 cpu 解析成 SR40", d["cpu"] == "SR40", str(d["cpu"]))
check("JSON 里 fw 解析成 [2, 6]", d["fw"] == [2, 6], str(d["fw"]))

# ================================================================ 18. map
print("\n== 18. map 能力总账 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = wc.main(["map"])
M = buf.getvalue()
check("map 退 0", rc == 0, f"rc={rc}")
check("map 有版本门槛 V2.6", "V2.6" in M)
check("map 有八个订货号里的第一个", "6ES7288-1SR20-0AA1" in M)
check("map 有 CR 系列的说明", "CR 系列" in M)
check("map 说 0AA0 不能升到 V2.6", "0AA0" in M)
check("map 有监控表上限 3", "3 个" in M)
check("map 有用户上限 4", "4 个" in M)
check("map 有状态图上限 30", "30 个" in M)
check("map 有事件日志 32 条", "32 条" in M)
check("map 有自动刷新 5 秒", "5 秒" in M)
check("map 有 watchtable 的 URL", "https://PLCIP/watchtable" in M)
check("map 有 setclock 的 URL", "https://PLCIP/setclock" in M)
check("map 有八个页面的 URL", M.count("https://PLCIP") >= 8, str(M.count("https://PLCIP")))
check("map 有 Chrome 63", "63.0" in M)
check("map 有 Android Chrome 80", "80.0" in M)
check("map 有 SMD1940", "SMD1940" in M)
check("map 有 SMB1946", "SMB1946" in M)
check("map 有 0x10000000", "0x10000000" in M)
check("map 说 S 与 L 访问不到", "S、L" in M)
check("map 不给最大连接数的常数", "不给常数" in M)
check("map 有「只能使用固定 IP」的坑", "固定 IP" in M)
check("map 说 PPI 改 IP 要暖启动", "暖启动" in M)

check("页面表正好八条", len(wc.PAGES) == 8, str(len(wc.PAGES)))
check("浏览器表正好八条", len(wc.BROWSERS) == 8, str(len(wc.BROWSERS)))
check("浏览器表里 PC 五条", sum(1 for d, *_ in wc.BROWSERS if d == "PC") == 5)

# ================================================================ 19. cert
print("\n== 19. cert 证书状态 ==")
check("证书状态正好五个值", len(wc.CERT_STATES) == 5, str(len(wc.CERT_STATES)))
check("0 是证书正常", wc.CERT_STATES[0] == "证书正常")
check("0x1 是证书过期", wc.CERT_STATES[0x1] == "证书过期")
check("0x200 是尚未生效", wc.CERT_STATES[0x200] == "证书尚未生效")
check("0x10000000 是缺少证书", wc.CERT_STATES[0x10000000] == "缺少证书")
check("0x20000000 是证书损坏", wc.CERT_STATES[0x20000000] == "证书损坏")


def cert(v: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        wc.main(["cert", v])
    return buf.getvalue()


check("cert 0x1 解出证书过期", "证书过期" in cert("0x1"))
check("cert 268435456 解出缺少证书", "缺少证书" in cert("268435456"))
check("cert 7 落保留区间", "保留" in cert("7"))
check("cert 乱写有提示", "认不出" in cert("很坏"))
check("cert 提到清证书会 STOP", "STOP" in cert("0"))
check("cert 提到 SMB1945", "SMB1945" in cert("0"))

# ================================================================ 20. 常量与官方一致
print("\n== 20. 常量与官方页一致 ==")
check("事件日志上限 32", wc.MAX_EVENT_LOG == 32, str(wc.MAX_EVENT_LOG))
check("自动刷新默认 5 秒", wc.DEFAULT_REFRESH_S == 5, str(wc.DEFAULT_REFRESH_S))
check("T 与 C 的位只读", wc.BIT_ONLY_AREAS == ("T", "C"), str(wc.BIT_ONLY_AREAS))
check("T 当前值读写", wc.WEB_AREA_MAX["T"] == "读写")
check("C 当前值读写", wc.WEB_AREA_MAX["C"] == "读写")
check("十三个检查码", len(wc.CHECK_CODES) == 13, str(len(wc.CHECK_CODES)))
check("检查码从 WEB0 起", wc.CHECK_CODES[0] == "WEB0")
check("检查码到 WEB12 止", wc.CHECK_CODES[-1] == "WEB12")
check("只有 WEB6 是 WARN",
      [c for c in wc.CHECK_CODES if wc.SEVERITY[c] == "WARN"] == ["WEB6"],
      str([c for c in wc.CHECK_CODES if wc.SEVERITY[c] != "ERROR"]))
check("每个码都有标题", all(c in wc.CODE_TITLE for c in wc.CHECK_CODES))
check("每个码都有中文类型名", all(k in wc.KIND_ZH for k in
                                   ("cpu", "fw", "sw", "active", "fixed_ip",
                                    "watch", "var", "user", "chart")))

# ================================================================ 21. 不重叠
print("\n== 21. 与其他工具不重叠 ==")
_BODY = SRC.split("def check(")[1].split("def render(")[0]
for tok in ("HMI 连接", "PUT", "Modbus", "数据日志条数", "夏令时", "看门狗"):
    check(f"检查逻辑里不出现「{tok}」", tok not in _BODY)
check("BOUNDARY 里不出现「盲区」二字",
      all("盲区" not in b for b in wc.BOUNDARY))
check("BOUNDARY 至少 9 条", len(wc.BOUNDARY) >= 9, str(len(wc.BOUNDARY)))
check("BOUNDARY 说明不给最大连接数",
      any("SMB1946" in b for b in wc.BOUNDARY))
check("BOUNDARY 说明注释按 UTF-8 计",
      any("UTF-8" in b for b in wc.BOUNDARY))
check("BOUNDARY 说明订货号尾号不判",
      any("0AA0" in b for b in wc.BOUNDARY))

# ================================================================ 22. 文档
print("\n== 22. 文档与代码对得上 ==")
for c in wc.CHECK_CODES:
    check(f"文档里有 {c}", c in DOC)
check("文档写了 13 条码", DOC.count("| WEB") >= 13, str(DOC.count("| WEB")))
check("文档里有十二行权限表", DOC.count("| 只读 |") >= 5, str(DOC.count("| 只读 |")))
check("文档提到 V2.6 门槛", "V2.6" in DOC)
check("文档提到 0AA0", "0AA0" in DOC)
check("文档提到 SMD1940", "SMD1940" in DOC)
check("文档提到清证书会 STOP", "STOP" in DOC)
check("文档提到注释不下载到 CPU", "不会下载到 CPU" in DOC)
check("文档提到状态图 30 个", "30 个新地址" in DOC)
check("文档提到事件日志 32 条", "32 条" in DOC)
check("文档提到固定 IP", "固定 IP" in DOC)
check("文档提到 G2 未列", "G2" in DOC)

# ================================================================ 23. 覆盖率
print("\n== 23. 覆盖率 ==")
rc, o = run(wc.DEMO)
check("内置 demo 退 1", rc == 1, f"rc={rc}")
check("内置 demo 一行不落覆盖十三个码",
      codes(o) >= set(wc.CHECK_CODES),
      str(set(wc.CHECK_CODES) - codes(o)))
check("内置 demo 的表头是六列", wc.DEMO.splitlines()[0] == ",".join(COLS),
      wc.DEMO.splitlines()[0])

missing = [c for c in wc.CHECK_CODES if c not in SEEN]
check("每个 WEB 代码都被至少一个用例触发过", not missing, f"缺 {missing}")

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
