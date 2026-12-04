#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_pou_encrypt_check.py —— 工程文件与块的加密：三层对象、两种长度、三道版本墙回归。

钉九类事：

1. 常量：六条码且只有 PK4 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」、
   LEN_RANGE 只收 CPU 与 POU 两项（项目加密不在表里）、CPU 10~63 / POU 10~32。
2. 解析：保护对象（CPU密码 / 系统块 / 块属性 / 子程序 / 中断 / OB1 / 项目 / 工程 /
   不确定 / 认不出）、长度（带「位」「个字符」单位也认、负数、非整数、不确定）、
   字符类别（四类齐 / 缺四类 / 缺符号 / 不确定 / 认不出）、
   软件版本（V2.8 / V2.7 / V3.0 / 低于V2.8 / V2.10 / 不确定 / 认不出）、
   目标版本（更早 / 同版本 / 直接填 V2.7 或 V2.8）、结论（否定先判）、
   现象（库 / 向导 / 锁 / 加密 / 打不开）。
3. 逐码：PK0~PK5 每条单独命中一次，并核对文案引的官方原话。
4. 组合：PK1+PK2 可叠、PK3+PK5 可叠、PK3+PK4 可叠；PK0 命中后这一行不再往下判；
   结论认不出的 PK0 不挡后面的 PK3，且同一行码号始终从小到大。
5. 三层对象：项目加密只报判不了、不判长度与字符；33 位对 CPU 合法、对 POU 超界；
   31 位对两家都合法；63/64、32/33、10/9 三对边界。
6. 判不了：对象不确定、长度不确定、类别不确定、软件版本不确定、目标版本不确定，
   以及「目标不确定但软件是旧版」不该报盲区。
7. 不误伤：干净表退 0；带锁的库块 + 结论正常不报 PK4；V2.7 不报 PK3；
   CPU 密码填更早版本不报 PK3；项目加密填更早版本不报 PK3。
8. 输出：退 0 / 1 / 2 / 3、空文件、只有表头、缺列报列名、`--json` 可解析、
   `--map` 前置说明、WARN 排在 ERROR 之后、gbk 能读、字段里带逗号。
9. demo：十五行、十三条问题、四条判不了、六条码全覆盖、WARN 只有 PK4、
   退 1、统计行对得上、各码落在预期的行。文档与编码：参考页引官方原话
   （10 到 32 个字符 / 锁的标记 / 下载再上载保持加密 / 加密并不妨碍使用它们 /
   无法在先前版本中打开）、写 33 位那条分界、有六条码表、有来源、有「不判什么」；
   脚本纯 LF，参考页 CRLF。

跑法：python tests/test_pou_encrypt_check.py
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

import pou_encrypt_check as pk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "pou-encrypt.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "pou_encrypt_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="pkchk_"))
_n = [0]

HEAD = "设备,保护对象,密码长度,字符类别,软件版本,目标软件版本,现象,结论,备注"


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


def R(obj="1号机", target="CPU密码", plen="16", cat="四类齐",
      sw="V2.8及以上", tgt="同版本或更新", symptom="", verdict=""):
    # 结论默认空着（不判），这样单码用例不会被 PK5 干扰；要测 PK5 就显式填「正常」
    return (obj, target, plen, cat, sw, tgt, symptom, verdict)


def csv_of(rows, head: str = HEAD) -> str:
    return head + "\n" + "\n".join(",".join(r) for r in rows) + "\n"


def run(rows):
    p = write(csv_of(rows))
    rs, err = db_load(p)
    assert not err, err
    return pk.check(rs)


def db_load(p: Path):
    return pk.load_rows(p)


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
            code = pk.main(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("六条码", pk.CHECK_CODES == tuple(f"PK{i}" for i in range(6)),
      str(pk.CHECK_CODES))
check("只有 PK4 是 WARN",
      [c for c in pk.CHECK_CODES if pk.SEVERITY[c] != "ERROR"] == ["PK4"],
      str([c for c in pk.CHECK_CODES if pk.SEVERITY[c] != "ERROR"]))
check("其余五条是 ERROR",
      all(pk.SEVERITY[c] == "ERROR" for c in pk.CHECK_CODES if c != "PK4"))
check("每条码都有说明", all(c in pk._CODE_DESC for c in pk.CHECK_CODES))
check("八条 BOUNDARY", len(pk.BOUNDARY) == 8, str(len(pk.BOUNDARY)))
check("BOUNDARY 没有粗体", all("**" not in b for b in pk.BOUNDARY))
check("BOUNDARY 没有裸「盲区」", all("盲区" not in b for b in pk.BOUNDARY))
check("LEN_RANGE 只有两项（项目加密不在表里）", len(pk.LEN_RANGE) == 2,
      str(sorted(pk.LEN_RANGE)))
check("CPU 密码 10~63", pk.LEN_RANGE[pk.OBJ_CPU] == (10, 63),
      str(pk.LEN_RANGE.get(pk.OBJ_CPU)))
check("POU 密码 10~32", pk.LEN_RANGE[pk.OBJ_POU] == (10, 32),
      str(pk.LEN_RANGE.get(pk.OBJ_POU)))
check("项目加密不在 LEN_RANGE", pk.OBJ_PROJ not in pk.LEN_RANGE)
check("上界差了一倍以上", pk.LEN_RANGE[pk.OBJ_CPU][1] >= pk.LEN_RANGE[pk.OBJ_POU][1] * 2 - 1,
      f"{pk.LEN_RANGE[pk.OBJ_CPU][1]} vs {pk.LEN_RANGE[pk.OBJ_POU][1]}")
check("四个保护对象", pk.OBJS == (pk.OBJ_CPU, pk.OBJ_PROJ, pk.OBJ_POU, pk.OBJ_UNK),
      str(pk.OBJS))
check("六种字符类别", len(pk.CATS) == 6, str(len(pk.CATS)))
check("三档软件版本", len(pk.SWS) == 3, str(len(pk.SWS)))
check("三档目标版本", len(pk.TGTS) == 3, str(len(pk.TGTS)))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("对象 CPU密码", pk.parse_target("CPU密码") == (pk.OBJ_CPU, None))
check("对象 CPU", pk.parse_target("CPU") == (pk.OBJ_CPU, None))
check("对象 系统块 归 CPU（不是 POU）", pk.parse_target("系统块") == (pk.OBJ_CPU, None),
      str(pk.parse_target("系统块")))
check("对象 块属性", pk.parse_target("块属性") == (pk.OBJ_POU, None))
check("对象 子程序", pk.parse_target("子程序") == (pk.OBJ_POU, None))
check("对象 中断程序", pk.parse_target("中断程序") == (pk.OBJ_POU, None))
check("对象 OB1", pk.parse_target("OB1") == (pk.OBJ_POU, None))
check("对象 POU", pk.parse_target("POU") == (pk.OBJ_POU, None))
check("对象 项目", pk.parse_target("项目") == (pk.OBJ_PROJ, None))
check("对象 工程文件", pk.parse_target("工程文件") == (pk.OBJ_PROJ, None))
check("对象 不确定", pk.parse_target("不确定") == (pk.OBJ_UNK, None))
check("对象 问号算不确定", pk.parse_target("?") == (pk.OBJ_UNK, None))
check("对象 空着报错", pk.parse_target("")[0] is None
      and "空着" in pk.parse_target("")[1], str(pk.parse_target("")))
check("对象 认不出", pk.parse_target("内存卡")[0] is None
      and "认不出" in pk.parse_target("内存卡")[1], str(pk.parse_target("内存卡")))

check("长度 16", pk.parse_len("16") == (16, None))
check("长度 16位 认", pk.parse_len("16位") == (16, None), str(pk.parse_len("16位")))
check("长度 16 个字符 认", pk.parse_len("16 个字符") == (16, None),
      str(pk.parse_len("16 个字符")))
check("长度 8个 认", pk.parse_len("8个") == (8, None), str(pk.parse_len("8个")))
check("长度 0 收", pk.parse_len("0") == (0, None))
check("长度 负数报错", pk.parse_len("-3")[0] is None
      and "负数" in pk.parse_len("-3")[1], str(pk.parse_len("-3")))
check("长度 非整数报错", pk.parse_len("十六")[0] is None
      and "整数" in pk.parse_len("十六")[1], str(pk.parse_len("十六")))
check("长度 空着算不确定", pk.parse_len("") == (pk.UNK, None))
check("长度 不确定", pk.parse_len("不确定") == (pk.UNK, None))

check("类别 四类齐", pk.parse_cat("四类齐") == (pk.CAT_ALL, None))
check("类别 缺小写", pk.parse_cat("缺小写") == (pk.CAT_NO_LOWER, None))
check("类别 缺大写", pk.parse_cat("缺大写") == (pk.CAT_NO_UPPER, None))
check("类别 缺数字", pk.parse_cat("缺数字") == (pk.CAT_NO_DIGIT, None))
check("类别 缺特殊", pk.parse_cat("缺特殊") == (pk.CAT_NO_SPEC, None))
check("类别 缺符号 归缺特殊", pk.parse_cat("缺符号") == (pk.CAT_NO_SPEC, None))
check("类别 没有大写", pk.parse_cat("没有大写") == (pk.CAT_NO_UPPER, None))
check("类别 四类都有", pk.parse_cat("四类都有") == (pk.CAT_ALL, None))
check("类别 空着算不确定", pk.parse_cat("") == (pk.CAT_UNK, None))
check("类别 不确定", pk.parse_cat("不确定") == (pk.CAT_UNK, None))
check("类别 认不出", pk.parse_cat("红色")[0] is None
      and "认不出" in pk.parse_cat("红色")[1], str(pk.parse_cat("红色")))

check("版本 V2.8及以上", pk.parse_sw("V2.8及以上") == (pk.SW_NEW, None))
check("版本 V2.8", pk.parse_sw("V2.8") == (pk.SW_NEW, None))
check("版本 V2.10", pk.parse_sw("V2.10") == (pk.SW_NEW, None))
check("版本 V3.0", pk.parse_sw("V3.0") == (pk.SW_NEW, None))
check("版本 V2.7", pk.parse_sw("V2.7") == (pk.SW_OLD, None))
check("版本 V1.5", pk.parse_sw("V1.5") == (pk.SW_OLD, None))
check("版本 低于V2.8", pk.parse_sw("低于V2.8") == (pk.SW_OLD, None))
check("版本 不确定", pk.parse_sw("不确定") == (pk.SW_UNK, None))
check("版本 空着算不确定", pk.parse_sw("") == (pk.SW_UNK, None))
check("版本 认不出", pk.parse_sw("最新版")[0] is None
      and "认不出" in pk.parse_sw("最新版")[1], str(pk.parse_sw("最新版")))

check("目标 更早版本", pk.parse_tgt("更早版本") == (pk.TGT_OLD, None))
check("目标 同版本或更新", pk.parse_tgt("同版本或更新") == (pk.TGT_SAME, None))
check("目标 直接填 V2.7 算更早", pk.parse_tgt("V2.7") == (pk.TGT_OLD, None),
      str(pk.parse_tgt("V2.7")))
check("目标 直接填 V2.8 算同版本", pk.parse_tgt("V2.8") == (pk.TGT_SAME, None))
check("目标 直接填 V3.0 算更新", pk.parse_tgt("V3.0") == (pk.TGT_SAME, None))
check("目标 不确定", pk.parse_tgt("不确定") == (pk.TGT_UNK, None))
check("目标 空着算不确定", pk.parse_tgt("") == (pk.TGT_UNK, None))
check("目标 认不出", pk.parse_tgt("看情况")[0] is None
      and "认不出" in pk.parse_tgt("看情况")[1], str(pk.parse_tgt("看情况")))

check("结论 正常", pk.parse_verdict("正常") == (pk.VD_OK, None))
check("结论 有问题", pk.parse_verdict("有问题") == (pk.VD_BAD, None))
check("结论 不正常 否定先判", pk.parse_verdict("不正常") == (pk.VD_BAD, None))
check("结论 异常", pk.parse_verdict("异常") == (pk.VD_BAD, None))
check("结论 不确定", pk.parse_verdict("不确定") == (pk.VD_UNK, None))
check("结论 空着不判", pk.parse_verdict("") == (None, None))
check("结论 认不出", pk.parse_verdict("大概吧")[0] is None
      and "认不出" in pk.parse_verdict("大概吧")[1])

check("现象 调库算库块", pk.parse_symptom("调库就报错")["lib"] is True)
check("现象 向导算库块", pk.parse_symptom("调向导生成的块")["lib"] is True)
check("现象 打不开算带锁", pk.parse_symptom("打不开")["locked"] is True)
check("现象 加密了算带锁", pk.parse_symptom("加密了")["locked"] is True)
check("现象 空着都不算", pk.parse_symptom("")["lib"] is False
      and pk.parse_symptom("")["locked"] is False)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("PK0 设备空着", codes([R(obj="")]) == ["PK0"], str(codes([R(obj="")])))
check("PK0 对象认不出", codes([R(target="内存卡")]) == ["PK0"])
check("PK0 长度非整数", codes([R(plen="十六")]) == ["PK0"])
check("PK0 类别认不出", codes([R(cat="红色")]) == ["PK0"])
check("PK0 版本认不出", codes([R(sw="最新版")]) == ["PK0"])
check("PK0 目标认不出", codes([R(tgt="看情况")]) == ["PK0"])
check("PK0 结论认不出", codes([R(verdict="大概吧")]) == ["PK0"])
check("PK0 对象空着", codes([R(target="")]) == ["PK0"])

check("PK1 CPU 8 位", codes([R(plen="8")]) == ["PK1"], str(codes([R(plen="8")])))
check("PK1 CPU 64 位", codes([R(plen="64")]) == ["PK1"])
check("PK1 POU 33 位", codes([R(target="POU加密", plen="33")]) == ["PK1"])
check("PK1 POU 9 位", codes([R(target="POU加密", plen="9")]) == ["PK1"])
check("PK1 文案说 33 位这一档", "33 位对 CPU 还合法" in texts(
    [R(target="POU加密", plen="33")]))
check("PK1 CPU 超上界提 POU 只有 32", "POU 密码的上界只有 32" in texts(
    [R(plen="64")]))
check("PK1 太短提下界", "下界是 10 位" in texts([R(plen="8")]))

for cat, word in ((pk.CAT_NO_LOWER, "小写"), (pk.CAT_NO_UPPER, "大写"),
                  (pk.CAT_NO_DIGIT, "数字"), (pk.CAT_NO_SPEC, "特殊")):
    got = codes([R(cat=cat)])
    check(f"PK2 {cat}", got == ["PK2"], str(got))
    check(f"PK2 {cat} 文案点名缺{word}", f"密码缺{word}" in texts([R(cat=cat)]))
check("PK2 文案引官方原话", "必须至少包含一个小写字母" in texts([R(cat="缺数字")]))
check("PK2 说清不是强度问题", "不是「强度不够、能用但危险」" in texts([R(cat="缺数字")]))

check("PK3 新版本 + 更早", codes([R(target="POU加密", tgt="更早版本")]) == ["PK3"])
check("PK3 直接填 V2.7 也报", codes([R(target="POU加密", tgt="V2.7")]) == ["PK3"])
check("PK3 文案引「无法在先前版本」", "无法在先前版本的" in texts(
    [R(target="POU加密", tgt="更早版本")]))
check("PK3 文案引「无法上传到先前版本」", "就无法上传到先前版本的" in texts(
    [R(target="POU加密", tgt="更早版本")]))
check("PK3 文案说没有降级办法", "没有降级办法" in texts(
    [R(target="POU加密", tgt="更早版本")]))

check("PK4 调库 + 有问题", codes(
    [R(target="POU加密", symptom="调库就报错", verdict="有问题")]) == ["PK4"])
check("PK4 是 WARN", run([R(target="POU加密", symptom="调库就报错",
                            verdict="有问题")])[0][0]["severity"] == "WARN")
check("PK4 文案引「加密并不妨碍使用它们」", "加密并不妨碍使用它们" in texts(
    [R(target="POU加密", symptom="调库就报错", verdict="有问题")]))

check("PK5 结论正常但有问题", codes(
    [R(target="POU加密", tgt="更早版本", verdict="正常")]) == ["PK3", "PK5"],
    str(codes([R(target="POU加密", tgt="更早版本", verdict="正常")])))
check("PK5 文案说结论要改", "结论要么改成" in texts(
    [R(target="POU加密", tgt="更早版本", verdict="正常")]))

# ================================================================ 4 组合
print("---- 4 组合 ----")
check("PK1+PK2 可叠", codes([R(plen="8", cat="缺数字")]) == ["PK1", "PK2"],
      str(codes([R(plen="8", cat="缺数字")])))
check("PK3+PK4 可叠", codes([R(target="POU加密", tgt="更早版本",
                               symptom="调向导生成的块", verdict="有问题")])
      == ["PK3", "PK4"])
check("PK3+PK5 可叠", codes([R(target="POU加密", tgt="更早版本",
                               verdict="正常")]) == ["PK3", "PK5"])
check("PK1+PK2+PK3 可叠", codes([R(target="POU加密", plen="33", cat="缺大写",
                                   tgt="更早版本", verdict="有问题")])
      == ["PK1", "PK2", "PK3"])
check("PK0 设备空着就停", codes([R(obj="", target="POU加密", tgt="更早版本")])
      == ["PK0"])
check("PK0 对象认不出就停", codes([R(target="内存卡", tgt="更早版本")]) == ["PK0"])
check("PK0 结论认不出不挡 PK3",
      codes([R(target="POU加密", tgt="更早版本", verdict="大概吧")]) == ["PK0", "PK3"],
      str(codes([R(target="POU加密", tgt="更早版本", verdict="大概吧")])))
f, b, s = run([R(plen="8", cat="缺数字")])
check("同一行码号从小到大", [x["code"] for x in f] == ["PK1", "PK2"],
      str([x["code"] for x in f]))
p_warn = write(csv_of([R(target="POU加密", symptom="调库", verdict="有问题"),
                       R(obj="2号机", plen="8")]))
cw, outw = run_main(["check", str(p_warn)])
check("PK4 是 WARN 排在 ERROR 之后（跨行）",
      outw.index("PK1 第 2 行") < outw.index("PK4 第 1 行"),
      outw[outw.index("问题："):outw.index("问题：") + 120])
check("同一行的码号仍按插入顺序",
      [x["code"] for x in run([R(target="POU加密", tgt="更早版本",
                                 symptom="调库", verdict="有问题")])[0]]
      == ["PK3", "PK4"],
      str([x["code"] for x in run([R(target="POU加密", tgt="更早版本",
                                     symptom="调库", verdict="有问题")])[0]]))

# ================================================================ 5 三层对象
print("---- 5 三层对象 ----")
check("项目加密不报 PK1", codes([R(target="项目加密", plen="8")]) == [])
check("项目加密不报 PK2", codes([R(target="项目加密", cat="缺数字")]) == [])
check("项目加密只报判不了", len(blinds([R(target="项目加密", plen="8")])) == 1,
      str(blinds([R(target="项目加密", plen="8")])))
check("项目加密判不了里说没写长度", "没写密码长度与字符要求" in
      blinds([R(target="项目加密")])[0], str(blinds([R(target="项目加密")])))
check("项目加密判不了里说忘了怎么办", "也不写忘了怎么恢复" in
      blinds([R(target="项目加密")])[0])
check("33 位对 CPU 合法", codes([R(plen="33")]) == [], str(codes([R(plen="33")])))
check("33 位对 POU 超界", codes([R(target="POU加密", plen="33")]) == ["PK1"])
check("31 位对 CPU 合法", codes([R(plen="31")]) == [])
check("31 位对 POU 合法", codes([R(target="POU加密", plen="31")]) == [],
      str(codes([R(target="POU加密", plen="31")])))
check("63 位 CPU 不报", codes([R(plen="63")]) == [])
check("64 位 CPU 报", codes([R(plen="64")]) == ["PK1"])
check("32 位 POU 不报", codes([R(target="POU加密", plen="32")]) == [])
check("10 位两边都不报", codes([R(plen="10"), R(target="POU加密", plen="10")]) == [],
      str(codes([R(plen="10"), R(target="POU加密", plen="10")])))
check("9 位两边都报", codes([R(plen="9"), R(target="POU加密", plen="9")])
      == ["PK1", "PK1"])

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("对象不确定判不了", len(blinds([R(target="不确定")])) == 1)
check("对象不确定不说通过", "判不了" in blinds([R(target="不确定")])[0])
check("CPU 长度不确定判不了", "长度范围是 10~63" in blinds([R(plen="不确定")])[0],
      str(blinds([R(plen="不确定")])))
check("POU 长度不确定判不了", "长度范围是 10~32" in
      blinds([R(target="POU加密", plen="不确定")])[0])
check("类别不确定判不了", "字符类别" in blinds([R(cat="不确定")])[0])
check("POU 版本不确定判不了", "V2.8 起的 POU 加密有版本墙" in
      blinds([R(target="POU加密", sw="不确定")])[0],
      str(blinds([R(target="POU加密", sw="不确定")])))
check("POU 目标不确定判不了", "取决于目标版本" in
      blinds([R(target="POU加密", tgt="不确定")])[0])
check("软件旧版 + 目标不确定不报盲区",
      blinds([R(target="POU加密", sw="V2.7", tgt="不确定")]) == [],
      str(blinds([R(target="POU加密", sw="V2.7", tgt="不确定")])))
check("CPU 密码不报版本墙盲区",
      blinds([R(sw="不确定", tgt="不确定")]) == [],
      str(blinds([R(sw="不确定", tgt="不确定")])))

# ================================================================ 7 不误伤
print("---- 7 不误伤 ----")
clean = [R(obj="1号机"), R(obj="2号机", target="POU加密", plen="20"),
         R(obj="3号机", plen="63")]
f, b, s = run(clean)
check("干净表没有问题", f == [], str([x["code"] for x in f]))
check("干净表没有判不了", b == [], str(b))
p = write(csv_of(clean))
c0, out0 = run_main(["check", str(p)])
check("干净表退 0", c0 == 0, f"code={c0}")
check("干净表说这几行是通的", "这几行是通的" in out0)
check("干净表也说清只是自洽", "只是说这张表填的值自不自洽" in out0)
check("库块 + 结论正常 不报 PK4", codes(
    [R(target="POU加密", symptom="调库就报错", verdict="正常")]) == [])
check("V2.7 不报 PK3", codes([R(target="POU加密", sw="V2.7", tgt="更早版本")]) == [],
      str(codes([R(target="POU加密", sw="V2.7", tgt="更早版本")])))
check("CPU 密码填更早版本 不报 PK3", codes([R(tgt="更早版本")]) == [])
check("项目加密填更早版本 不报 PK3", codes([R(target="项目加密", tgt="更早版本")]) == [])
check("现象「设好了」不报", codes([R(symptom="设好了")]) == [])

# ================================================================ 8 输出
print("---- 8 输出 ----")
p1 = write(csv_of([R(plen="8")]))
c1, out1 = run_main(["check", str(p1)])
check("有问题退 1", c1 == 1, f"code={c1}")
check("问题行带码号与行号", "PK1 第 1 行" in out1, out1[:80])
check("输出有边界节", "边界：" in out1)
check("输出边界八条", out1.count("  · ") >= 8, str(out1.count("  · ")))

p2 = write(csv_of([R(target="项目加密")]))
c2, out2 = run_main(["check", str(p2)])
check("只判不了退 2", c2 == 2, f"code={c2}")
check("判不了不说通过", "不是通过，是没依据" in out2)

p3 = TMP / "nope.csv"
c3, out3 = run_main(["check", str(p3)])
check("文件不存在退 3", c3 == 3, f"code={c3}")
check("文件不存在有提示", "文件不存在" in out3)
check("文件不存在不抛栈", "Traceback" not in out3)

p4 = write("")
c4, out4 = run_main(["check", str(p4)])
check("空文件退 3", c4 == 3, f"code={c4}")
check("空文件提示没内容", "没有内容" in out4)

p5 = write(HEAD + "\n")
c5, out5 = run_main(["check", str(p5)])
check("只有表头退 3", c5 == 3, f"code={c5}")
check("只有表头提示没数据行", "没有数据行" in out5)

bad_head = "设备,保护对象,字符类别,软件版本,目标软件版本,现象,结论"
p6 = write(bad_head + "\n1号机,CPU密码,四类齐,V2.8及以上,同版本或更新,,\n")
c6, out6 = run_main(["check", str(p6)])
check("缺列退 3", c6 == 3, f"code={c6}")
check("缺列报列名", "密码长度" in out6, out6[:80])
check("缺列说看 map", "map" in out6)

p7 = write(csv_of([R(plen="8", cat="缺数字")]))
c7, out7 = run_main(["check", str(p7), "--json"])
d = json.loads(out7)
check("--json 可解析", isinstance(d, dict))
check("--json 有 rows", d["rows"] == 1, str(d.get("rows")))
check("--json 有 findings", len(d["findings"]) == 2, str(len(d["findings"])))
check("--json 有 blind", d["blind"] == [])
check("--json 有 boundary", len(d["boundary"]) == 8)
check("--json 有 codes", d["codes"]["PK4"] == "WARN")
check("--json 每条有 severity", all("severity" in x for x in d["findings"]))
check("--json 每条有 where", all("where" in x for x in d["findings"]))

c8, out8 = run_main(["check", str(p7), "--map"])
check("--map 有前置说明", "三层对象、两种长度、三道版本墙" in out8)
check("--map 排在结论前面", out8.index("三层对象") < out8.index("核对 1 行"))

p9 = write(csv_of([R(plen="8")]), enc="gbk")
rs9, err9 = db_load(p9)
check("gbk 能读", err9 == "", err9)
check("gbk 读出来还是 1 行", len(rs9) == 1, str(len(rs9)))

comma = HEAD + '\n1号机,POU加密,16,四类齐,V2.8及以上,更早版本,"调库就报错,换了个库也一样",有问题,\n'
p10 = write(comma)
rs10, err10 = db_load(p10)
check("带逗号字段能读", err10 == "", err10)
check("带逗号字段没串列", rs10 and rs10[0].get("target") == "POU加密",
      str(rs10[0].get("target") if rs10 else ""))

alias = "机台,对象,长度,类别,软件,目标版本,现象,结论"
p11 = write(alias + "\n1号机,CPU密码,8,四类齐,V2.8及以上,同版本或更新,,\n")
c11, out11 = run_main(["check", str(p11)])
check("表头别名能认", c11 == 1 and "PK1" in out11, f"code={c11} {out11[:60]}")

c12, out12 = run_main(["map"])
check("map 子命令退 0", c12 == 0, f"code={c12}")
check("map 有六条码", all(f"  {c}" in out12 for c in pk.CHECK_CODES))
check("map 有判定先后", "PK0 → PK1 → PK2 → PK3 → PK4 → PK5" in out12)
check("map 说 PK0 命中就停", "PK0 命中后这一行不再往下判" in out12)
check("map 说项目加密不判长度", "项目加密的长度与字符要求官方那一页没写" in out12)
c13, out13 = run_main(["paths"])
check("paths 子命令退 0", c13 == 0, f"code={c13}")
check("paths 有四步", all(x in out13 for x in ("第 1 步", "第 2 步", "第 3 步", "第 4 步")))
check("paths 说四步都对只报判不了", "只报判不了" in out13)

# ================================================================ 9 demo 与文档
print("---- 9 demo 与文档 ----")
p_demo = write(pk._demo_text())
drows, derr = db_load(p_demo)
check("demo 能读", derr == "", derr)
check("demo 表头与测试一致", pk._DEMO_HEADER == HEAD, pk._DEMO_HEADER)
check("demo 十五行", len(drows) == 15, str(len(drows)))
df, dbl, dst = pk.check(drows)
check("demo 十三条问题", len(df) == 13, str(len(df)))
check("demo 四条判不了", len(dbl) == 4, str(len(dbl)))
check("demo 六条码全覆盖", {x["code"] for x in df} == set(pk.CHECK_CODES),
      str(sorted({x["code"] for x in df})))
check("demo WARN 只有 PK4",
      sorted({x["code"] for x in df if x["severity"] == "WARN"}) == ["PK4"],
      str(sorted({x["code"] for x in df if x["severity"] == "WARN"})))
c14, out14 = run_main(["check", str(p_demo)])
check("demo 退 1", c14 == 1, f"code={c14}")
check("demo 统计行对得上",
      "核对 15 行（CPU 密码 4 行 / POU 加密 8 行 / 项目加密 1 行 / "
      "前提不成立或没能分类 2 行），问题 13 条，没查出问题但判不了 4 条" in out14,
      out14[:120])
check("demo 每条备注里写的码都报了",
      all(any(x["code"] == c and x["row"] == r for x in df)
          for c, r in (("PK1", 2), ("PK2", 4), ("PK3", 5), ("PK1", 6),
                       ("PK2", 6), ("PK3", 7), ("PK5", 7), ("PK4", 8),
                       ("PK3", 9), ("PK4", 9), ("PK0", 14), ("PK1", 15),
                       ("PK2", 15))),
      str([(x["code"], x["row"]) for x in df]))
check("demo 干净行没被误报",
      not any(x["row"] in (1, 3) for x in df),
      str([(x["code"], x["row"]) for x in df if x["row"] in (1, 3)]))
check("demo 2 号机是 33 位超 POU 上界",
      any(x["code"] == "PK1" and x["row"] == 2 and "33" in x["text"] for x in df))
check("demo 3 号机 31 位是合法对照",
      "31 位对 CPU 与 POU 都合法" in pk._DEMO)
check("demo 判不了覆盖项目加密", any("项目加密" in b for b in dbl), str(dbl))

check("参考页引「10 到 32 个字符」", "10 到 32 个字符之间" in DOC)
check("参考页写 CPU 10~63", "10 ~ 63" in DOC or "10~63" in DOC)
check("参考页引「锁的标记」", "锁的标记" in DOC)
check("参考页引「下载到 CPU 中，再上载后也保持加密状态」",
      "再上载后也保持加密状态" in DOC)
check("参考页引「加密并不妨碍使用它们」", "加密并不妨碍使用它们" in DOC)
check("参考页引「无法在先前版本」", "无法在先前版本" in DOC)
check("参考页写 33 位那条分界", "33 个字符" in DOC)
check("参考页说 31 位是合法对照", "31 位对两家都合法" in DOC)
check("参考页有六条码表", all(f"| {c} |" in DOC for c in pk.CHECK_CODES))
check("参考页有来源节", "## 九、来源" in DOC or "## 八、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100 and
      DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("参考页没有裸 LF", DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "write_bytes" not in SRC)
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC
      and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)
check("脚本引用官方页码", "materialaggregation_135" in SRC
      and "materialaggregation_136" in SRC)
check("脚本写明项目加密不在长度表里", "项目加密这一页没写" in SRC)

check("六条码都被测到过", set(pk.CHECK_CODES) <= SEEN,
      str(sorted(set(pk.CHECK_CODES) - SEEN)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
