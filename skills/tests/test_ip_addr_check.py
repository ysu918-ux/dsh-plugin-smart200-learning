#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_ip_addr_check.py —— 用程序读写 IP 的前置条件回归（纯离线）。

钉十类事：

1. 常量：七条码且只有 IP4 / IP5 是 WARN、九条 BOUNDARY 无粗体无裸「盲区」、
   版本与各列的值域、SIP 的两个写法（SIP / 两条都用）。
2. 解析：版本六种写法（V1.x / V2.0及以上 / V3.0 / 不确定 / 空 / 乱填）、
   那个勾四种写法（勾着 / 已取消 / 没勾 / 不确定，否定先判）、
   指令五种写法（GIP / SIP / 两条都用 / 没用 / 不确定，大小写不敏感）、
   三项六种写法、使能四种写法（触点 / 上升沿 / 常通 / SM0.0）、
   结论的否定先判、现象三组关键词。
3. 逐码：IP0~IP6 每条单独命中一次，并核对文案引的官方原话。
4. 组合：IP2 与 IP3 分开报（现象一样、修法不同）；IP4 与 IP6 可叠；
   IP5 只在结论写「有问题」时报；IP1 命中后不再往下判。
5. 不误伤：只用 GIP 的行不判那个勾、也不判三项；GIP 用触点不报 IP4；
   干净表退 0；指令填「没用」不判。
6. 判不了：固件版本不确定、软件版本不确定、那个勾不确定、三项不确定、指令不确定。
7. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、空文件退 3、
   只有表头退 3、缺列退 3 且报列名、`--json` 可解析、`--map` 前置说明、
   WARN 排在 ERROR 之后、gbk 编码能读、带逗号的字段要能解析。
8. demo：十五行、十二条问题、四条判不了、七条码全覆盖、WARN 只有 IP4 与 IP5、退 1、
   统计行对得上。
9. 文档与编码：参考页引了官方原话（必须取消选中 / 必须完整设置 / 即刻生效 / 重新建立连接）、
   有七条码表、有来源表、有「不判什么」；脚本纯 LF 且不写盘不联网，参考页 CRLF。

跑法：python tests/test_ip_addr_check.py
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

import ip_addr_check as db  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "ip-addr.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "ip_addr_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ipchk_"))
_n = [0]

HEAD = "设备,固件版本,软件版本,系统块IP固定,用的指令,三项设全,使能方式,现象,结论"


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


def R(obj="1号机", fw="V2.0及以上", sw="V2.0及以上", fix="已取消", cmd="SIP",
      tri="三项都设了", en="上升沿", symptom="", verdict=""):
    return (obj, fw, sw, fix, cmd, tri, en, symptom, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = db.load_rows(p)
    assert not err, err
    return db.check(rs)


def codes(rows) -> list[str]:
    f, b, s = run(rows)
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows) -> str:
    f, b, s = run(rows)
    return " | ".join(x["text"] for x in f)


def blinds(rows) -> list[str]:
    f, b, s = run(rows)
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = db.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("七条码", db.CHECK_CODES == tuple(f"IP{i}" for i in range(7)),
      str(db.CHECK_CODES))
check("只有 IP4 与 IP5 是 WARN",
      [c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"] == ["IP4", "IP5"],
      str([c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"]))
check("IP4 是 WARN", db.SEVERITY["IP4"] == "WARN")
check("IP5 是 WARN", db.SEVERITY["IP5"] == "WARN")
check("九条边界", len(db.BOUNDARY) == 9, str(len(db.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in db.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in db.BOUNDARY))
check("每条码都有说明", set(db._CODE_DESC) == set(db.CHECK_CODES))
check("固件值域三档", db.FWS == ("V2.0及以上", "V1.x", "不确定"), str(db.FWS))
check("那个勾的值域三档", db.FIXES == ("勾着", "已取消", "不确定"), str(db.FIXES))
check("SIP 的两种写法", db.CMD_USES_SIP == ("SIP", "两条都用"), str(db.CMD_USES_SIP))
check("三项设全有六种", len(db.TRIS) == 6, str(db.TRIS))
check("使能方式三档", db.ENS == ("触点", "上升沿", "不确定"), str(db.ENS))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("V1.x 判成旧版本", db.parse_ver("V1.x", "固件")[0] == "V1.x")
check("V2.0及以上 判成够用", db.parse_ver("V2.0及以上", "固件")[0] == "V2.0及以上")
check("V3.0 也判成够用", db.parse_ver("V3.0", "固件")[0] == "V2.0及以上")
check("小写 v2.0 也认", db.parse_ver("v2.0", "固件")[0] == "V2.0及以上")
check("不确定认成不确定", db.parse_ver("不确定", "固件")[0] == "不确定")
check("空版本报错", db.parse_ver("", "固件")[0] is None)
check("乱填版本报错", db.parse_ver("很新", "固件")[0] is None)
check("报错里带列名", "固件版本" in (db.parse_ver("很新", "固件版本")[1] or ""))

check("「勾着」判成勾着", db.parse_fix("勾着")[0] == "勾着")
check("「已取消」判成已取消", db.parse_fix("已取消")[0] == "已取消")
check("「没勾」判成已取消（否定先判）", db.parse_fix("没勾")[0] == "已取消")
check("「未勾选」判成已取消", db.parse_fix("未勾选")[0] == "已取消")
check("「不确定」认成不确定", db.parse_fix("不确定")[0] == "不确定")
check("空那个勾报错", db.parse_fix("")[0] is None)
check("乱填那个勾报错", db.parse_fix("随便")[0] is None)

check("GIP", db.parse_cmd("GIP")[0] == "GIP")
check("SIP", db.parse_cmd("SIP")[0] == "SIP")
check("gip_addr 小写也认", db.parse_cmd("gip_addr")[0] == "GIP")
check("sip_addr 小写也认", db.parse_cmd("sip_addr")[0] == "SIP")
check("两条都用", db.parse_cmd("GIP+SIP")[0] == "两条都用")
check("「没用」判成没用", db.parse_cmd("没用")[0] == "没用")
check("空指令报错", db.parse_cmd("")[0] is None)
check("乱填指令报错", db.parse_cmd("随便")[0] is None)

check("三项都设了", db.parse_tri("三项都设了")[0] == "三项都设了")
check("缺掩码", db.parse_tri("缺掩码")[0] == "缺掩码")
check("缺网关", db.parse_tri("缺网关")[0] == "缺网关")
check("「掩码忘了」这种写法也判成缺掩码", db.parse_tri("掩码忘了")[0] == "缺掩码")
check("「网关没填」这种写法也判成缺网关", db.parse_tri("网关没填")[0] == "缺网关")
check("缺IP", db.parse_tri("缺IP")[0] == "缺IP")
check("三项都没设", db.parse_tri("三项都没设")[0] == "三项都没设")
check("「三项都没设置」也判成三项都没设", db.parse_tri("三项都没设置")[0] == "三项都没设")
check("空三项按不确定", db.parse_tri("")[0] == "不确定")
check("乱填三项报错", db.parse_tri("差不多")[0] is None)

check("触点", db.parse_en("触点")[0] == "触点")
check("上升沿", db.parse_en("上升沿")[0] == "上升沿")
check("常通判成触点", db.parse_en("常通")[0] == "触点")
check("SM0.0 判成触点", db.parse_en("SM0.0")[0] == "触点")
check("空使能按不确定", db.parse_en("")[0] == "不确定")
check("乱填使能报错", db.parse_en("看情况")[0] is None)

check("正常", db.parse_verdict("正常")[0] == "正常")
check("「不正常」判成有问题（否定先判）", db.parse_verdict("不正常")[0] == "有问题")
check("空结论不报错", db.parse_verdict("") == (None, None))
check("乱填结论报错", db.parse_verdict("还行")[0] is None)

check("现象认「掉线」", db.parse_symptom("改完软件掉线了")["drop"])
check("现象认「连接中断」", db.parse_symptom("程序监控连接中断")["drop"])
check("现象认「还是旧IP」", db.parse_symptom("读回来还是旧IP")["old_ip"])
check("现象认「红」", db.parse_symptom("指令变红")["red"])
check("现象空着不算任何一条", not db.parse_symptom("")["drop"])

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("IP0 设备空", codes([R(obj="")]) == ["IP0"])
check("IP0 版本认不出", codes([R(fw="很新")]) == ["IP0"])
check("IP0 那个勾认不出", codes([R(fix="随便")]) == ["IP0"])
check("IP0 指令认不出", codes([R(cmd="随便")]) == ["IP0"])
check("IP0 三项认不出", codes([R(tri="差不多")]) == ["IP0"])
check("IP0 结论认不出", codes([R(verdict="还行")]) == ["IP0"])
check("IP1 固件 V1.x", codes([R(fw="V1.x")]) == ["IP1"])
check("IP1 软件 V1.x", codes([R(sw="V1.x")]) == ["IP1"])
check("IP1 文案引「V2.0 及以上」", "V2.0 及以上" in texts([R(fw="V1.x")]))
check("IP1 文案说指令不存在", "不存在" in texts([R(fw="V1.x")]))
check("IP2 那个勾还勾着", codes([R(fix="勾着")]) == ["IP2"])
check("IP2 文案引「必须取消选中」", "必须取消选中" in texts([R(fix="勾着")]))
check("IP3 缺掩码", codes([R(tri="缺掩码")]) == ["IP3"])
check("IP3 文案引「必须完整设置」", "必须完整设置" in texts([R(tri="缺掩码")]))
check("IP3 文案提「读回来仍是以前的 IP」",
      "读回来仍是以前的 IP" in texts([R(tri="缺掩码")]))
check("IP4 用触点", codes([R(en="触点")]) == ["IP4"])
check("IP4 文案引「沿指令触发」", "沿指令触发" in texts([R(en="触点")]))
check("IP5 掉线被当成故障",
      codes([R(symptom="改完软件掉线了", verdict="有问题")]) == ["IP5"])
check("IP5 文案引「即刻生效」", "即刻生效" in texts(
    [R(symptom="改完软件掉线了", verdict="有问题")]))
check("IP6 结论正常但有原因", codes([R(en="触点", verdict="正常")]) == ["IP4", "IP6"])
check("IP6 文案说「矛盾」或「判出了问题」",
      "判出了问题" in texts([R(en="触点", verdict="正常")]))

# ================================================================ 4 组合
print("---- 4 组合 ----")
check("IP2 与 IP3 分开报（现象一样、修法不同）",
      codes([R(fix="勾着", tri="缺掩码")]) == ["IP2", "IP3"],
      str(codes([R(fix="勾着", tri="缺掩码")])))
check("IP2 与 IP2 的文案不同源",
      "必须取消选中" in texts([R(fix="勾着")])
      and "必须完整设置" in texts([R(tri="缺掩码")]))
check("IP3 与 IP4 与 IP6 可叠",
      codes([R(tri="三项都没设", en="触点", verdict="正常")]) == ["IP3", "IP4", "IP6"],
      str(codes([R(tri="三项都没设", en="触点", verdict="正常")])))
check("掉线但结论写正常时不报 IP5（掉线本来就是必然的）",
      codes([R(symptom="改完软件掉线了", verdict="正常")]) == [],
      str(codes([R(symptom="改完软件掉线了", verdict="正常")])))
check("IP1 命中后不再往下判（含 IP6）",
      codes([R(fw="V1.x", fix="勾着", tri="缺掩码", verdict="正常")]) == ["IP1"],
      str(codes([R(fw="V1.x", fix="勾着", tri="缺掩码", verdict="正常")])))
check("IP0 命中后不再往下判",
      codes([R(obj="", fix="勾着")]) == ["IP0"])

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
check("只用 GIP 不判那个勾", codes([R(cmd="GIP", fix="勾着")]) == [])
check("只用 GIP 不判三项", codes([R(cmd="GIP", tri="缺掩码")]) == [])
check("GIP 用触点不报 IP4", codes([R(cmd="GIP", en="触点")]) == [])
check("指令填「没用」不判", codes([R(cmd="没用", fix="勾着", tri="缺掩码")]) == [])
check("干净行不报码", codes([R()]) == [])
check("两条都用也按 SIP 判", codes([R(cmd="GIP+SIP", fix="勾着")]) == ["IP2"])
check("现象写「IP改成功」不报 IP5",
      codes([R(symptom="IP改成功", verdict="正常")]) == [])
check("结论不填不报 IP6", codes([R(en="触点", verdict="")]) == ["IP4"])

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
b = blinds([R(fw="不确定")])
check("固件不确定判不了", len(b) == 1 and "固件" in b[0], str(b))
b = blinds([R(sw="不确定")])
check("软件不确定判不了", len(b) == 1 and "软件" in b[0], str(b))
b = blinds([R(fix="不确定")])
check("那个勾不确定判不了", len(b) == 1 and "系统块IP固定" in b[0], str(b))
b = blinds([R(tri="不确定")])
check("三项不确定判不了", len(b) == 1 and "三项设全" in b[0], str(b))
b = blinds([R(cmd="不确定")])
check("指令不确定判不了", len(b) == 1 and "用的指令" in b[0], str(b))
b = blinds([R(en="不确定", symptom="读回来还是旧IP")])
check("使能不确定且 IP 没改判不了", len(b) == 1 and "使能方式" in b[0], str(b))
check("判不了的文案说「判不了」", all("判不了" in x for x in blinds([R(fw="不确定")])))

# ================================================================ 7 输出
print("---- 7 输出 ----")
code, out = run_main(["check", str(write(csv_of([R()])))])
check("干净退 0", code == 0, f"code={code}")
check("干净时说「这几行是通的」", "这几行是通的" in out, out[:200])
code, out = run_main(["check", str(write(csv_of([R(fix="勾着")])))])
check("有问题退 1", code == 1, f"code={code}")
code, out = run_main(["check", str(write(csv_of([R(fw="不确定")])))])
check("只有判不了退 2", code == 2, f"code={code}")
check("退 2 时说「不是通过」", "不是通过" in out)
code, out = run_main(["check", str(TMP / "no_such.csv")])
check("文件不存在退 3", code == 3, f"code={code}")
code, out = run_main(["check", str(write(""))])
check("空文件退 3", code == 3, f"code={code}")
check("空文件提示「文件里没有内容」", "文件里没有内容" in out, out[:80])
code, out = run_main(["check", str(write(HEAD + "\n"))])
check("只有表头退 3", code == 3, f"code={code}")
check("只有表头提示「只有表头」", "只有表头" in out, out[:80])
code, out = run_main(["check", str(write("设备,固件版本,软件版本\n1号机,V2.0及以上,V2.0及以上\n"))])
check("缺列退 3", code == 3, f"code={code}")
check("缺列报出缺哪一列", "系统块IP固定" in out, out[:120])
code, out = run_main(["check", str(write(
    "设备,固件版本,软件版本,系统块IP固定,三项设全,使能方式,现象,结论\n"
    "1号机,V2.0及以上,V2.0及以上,已取消,三项都设了,上升沿,,正常\n"))])
check("缺「用的指令」也退 3", code == 3, f"code={code}")
check("缺「用的指令」时报出列名", "用的指令" in out, out[:120])
code, out = run_main(["check", str(write(csv_of([R()]))), "--json"])
check("--json 退 0", code == 0, f"code={code}")
data = json.loads(out)
check("--json 有 rows", data["rows"] == 1, str(data.get("rows")))
check("--json 有 findings", data["findings"] == [])
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", len(data["boundary"]) == 9)
check("--json 有 codes", set(data["codes"]) == set(db.CHECK_CODES))
check("--json 里码对得上",
      json.loads(run_main(["check", str(write(csv_of([R(fix="勾着")]))), "--json"])[1])
      ["findings"][0]["code"] == "IP2")
code, out = run_main(["check", str(write(csv_of([R(fix="勾着")]))), "--map"])
check("--map 前置说明", "七条码" in out and code == 1)
code, out = run_main(["check", str(write(csv_of(
    [R(tri="三项都没设", en="触点", verdict="正常")])))])
check("WARN 排在 ERROR 之后",
      out.index("[ERROR]") < out.index("[WARN]"), out[:300])
code, out = run_main(["check", str(write(csv_of(
    [R(en="触点", verdict="有问题"), R(fix="勾着", verdict="有问题")])))]) 
check("后面的 ERROR 排到先出现的 WARN 前面",
      out.index("IP2") < out.index("IP4"), out[:300])
gbk = write(csv_of([R(symptom="改完软件掉线了", verdict="有问题")]), enc="gbk")
code, out = run_main(["check", str(gbk)])
check("gbk 编码也能读", code == 1 and "IP5" in out, f"code={code}")
quoted = HEAD + "\n" + '1号机,V2.0及以上,V2.0及以上,已取消,SIP,三项都设了,上升沿,"改完,掉线了",有问题\n'
code, out = run_main(["check", str(write(quoted))])
check("带逗号的字段要按 CSV 引号解析", "IP5" in out, f"code={code} {out[:120]}")
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 讲那个勾", "必须取消选中" in out or "IP地址数据固定" in out)
check("map 讲三项", "必须完整设置" in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 讲五步", "五步" in out)

# ================================================================ 8 demo
print("---- 8 demo ----")
demo = db._demo_text()
lines = [l for l in demo.splitlines() if l.strip()]
check("demo 十五行数据", len(lines) == 16, str(len(lines)))
p = write(demo)
rs, err = db.load_rows(p)
check("demo 能读出来", not err and len(rs) == 15, str(err))
f, b, st = db.check(rs)
check("demo 十二条问题", len(f) == 12, str(len(f)))
check("demo 四条判不了", len(b) == 4, str(len(b)))
check("demo 七条码全覆盖", {x["code"] for x in f} == set(db.CHECK_CODES),
      str(sorted({x["code"] for x in f})))
check("demo 里 WARN 只有 IP4 与 IP5",
      sorted({x["code"] for x in f if x["severity"] == "WARN"}) == ["IP4", "IP5"],
      str(sorted({x["code"] for x in f if x["severity"] == "WARN"})))
code, out = run_main(["check", str(p)])
check("demo 退 1", code == 1, f"code={code}")
check("demo 统计行对得上",
      "核对 15 行（走 SIP 写入 10 行 / 只走 GIP 读取 1 行 / 前提不成立或没能分类 4 行）" in out,
      out[:140])
check("demo 每行备注里写的码都在这一行上报了（IP6 是派生码，不写在备注里）",
      all(x["code"] in lines[x["row"]] for x in f if x["code"] != "IP6"),
      str([x["code"] for x in f if x["code"] != "IP6" and x["code"] not in lines[x["row"]]]))
check("demo 有问题的行 9 行", len({x["row"] for x in f}) == 9,
      str(sorted({x["row"] for x in f})))

# ================================================================ 9 文档与编码
print("---- 9 文档与编码 ----")
check("文档讲固件与软件都要 V2.0", "V2.0" in DOC and "固件" in DOC)
check("文档引「必须取消选中」", "必须取消选中" in DOC)
check("文档引那个复选框原文", "IP地址数据固定为下面的值" in DOC)
check("文档引「必须完整设置IP地址、子网掩码和网关」",
      "必须完整设置IP地址、子网掩码和网关" in DOC)
check("文档引「即刻生效」", "即刻生效" in DOC)
check("文档引「通常需要重新建立连接」", "通常需要重新建立连接" in DOC)
check("文档讲沿与触点", "沿指令触发" in DOC and "触点" in DOC)
check("文档有七条码表", all(f"| {c} |" in DOC for c in db.CHECK_CODES))
check("文档有来源表", "| 内容 | 来源 | 证据 |" in DOC)
check("文档有「不判什么」", "## 七、不判什么" in DOC)
check("文档说 EN/ENO 不判", "EN/ENO" in DOC)
check("脚本无盘符绝对路径", "C:/" not in SRC and "C:\\" not in SRC)
check("脚本是纯 LF", "\r\n" not in SRC)
DOCB = (ROOT / "references" / "ip-addr.md").read_bytes()
check("参考页是 CRLF", DOCB.count(b"\r\n") > 0)
CRLF = DOCB.count(b"\r\n")
LFALL = DOCB.count(b"\n")
check("参考页是 CRLF 到底", CRLF == LFALL, f"{CRLF} vs {LFALL}")
check("脚本不写文件", ".write_text(" not in SRC and ".write_bytes(" not in SRC)
check("脚本不联网", "urllib" not in SRC and "requests" not in SRC and "socket" not in SRC)
check("SEEN 覆盖到七条", SEEN == set(db.CHECK_CODES), str(sorted(SEEN)))

# ================================================================ 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
