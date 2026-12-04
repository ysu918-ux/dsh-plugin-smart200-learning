#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_firmware_update_check.py —— 用软件更新固件的型号、前提与耗时回归（纯离线）。

钉九类事：

1. 常量：八条码且只有 FW5 / FW6 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」、
   型号表 14 个、支持矩阵三档、三档波特率时间、提醒线 25 分钟。
2. 解析：型号（ST/SR/CR40/CR60/CRxxxs、带 CPU 前缀、大小写、不确定、认不出）、
   版本到不到 V2.3（V1.x / V2.2 / V2.3 / V3.0 / 低于V2.3 / 不确定）、
   更新方式四种、电缆两根订货号（3DB30 与 3CB30）、波特率（带单位也认）、
   结论（否定先判）、现象（断电 + 变砖 / 版本没变）。
3. 逐码：FW0~FW7 每条单独命中一次，并核对文案引的官方原话。
4. 组合：FW2+FW3+FW4+FW5 可叠；FW4+FW7 可叠；FW0 与 FW1 命中后不再往下判。
5. 型号 × 方式：CR40s 不能用卡、CR40 不能用软件、CR40s 不能用以太网、
   标准型两条都行。
6. 时间：以太网不报；187.5 不报；19.2 报；9.6 报；38.4 判不了。
7. 不误伤：干净表退 0；CR40 用卡不报；CR40s 用 RS485 不报；187.5 不报 FW5。
8. 输出：退 0 / 1 / 2 / 3、空文件退 3、只有表头退 3、缺列退 3 且报列名、
   `--json` 可解析、`--map` 前置说明、WARN 排在 ERROR 之后、gbk 能读、带逗号字段。
9. demo：十五行、十二条问题、四条判不了、八条码全覆盖、WARN 只有 FW5 与 FW6、
   退 1、统计行对得上。文档与编码：参考页引了官方原话（CR40 只到 V2.2 / 两个订货号 /
   55 分钟 / 均会再次执行固件更新）、有八条码表、有来源、有「不判什么」；
   脚本纯 LF，参考页 CRLF。

跑法：python tests/test_firmware_update_check.py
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

import firmware_update_check as db  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOCB = (ROOT / "references" / "firmware-update.md").read_bytes()
DOC = DOCB.decode("utf-8")
SRCB = (ROOT / "scripts" / "firmware_update_check.py").read_bytes()
SRC = SRCB.decode("utf-8")
TMP = Path(tempfile.mkdtemp(prefix="fwchk_"))
_n = [0]

HEAD = "设备,CPU型号,当前固件,更新方式,编程软件版本,编程电缆,端口波特率,现象,结论"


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


def R(obj="1号机", model="ST60", fw="V2.3及以上", mode="软件-以太网",
      sw="V2.3及以上", cable="不用电缆", baud="不确定", symptom="", verdict=""):
    return (obj, model, fw, mode, sw, cable, baud, symptom, verdict)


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
check("八条码", db.CHECK_CODES == tuple(f"FW{i}" for i in range(8)),
      str(db.CHECK_CODES))
check("只有 FW5 与 FW6 是 WARN",
      [c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"] == ["FW5", "FW6"],
      str([c for c in db.CHECK_CODES if db.SEVERITY[c] != "ERROR"]))
check("八条边界", len(db.BOUNDARY) == 8, str(len(db.BOUNDARY)))
check("边界里没有 markdown 粗体", all("**" not in b for b in db.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in db.BOUNDARY))
check("每条码都有说明", set(db._CODE_DESC) == set(db.CHECK_CODES))
check("型号表 14 个", len(db.MODELS) == 14, str(len(db.MODELS)))
check("标准型两条路都行", db.SUPPORT[db.FAM_STD] == (True, True))
check("CR 只能用卡", db.SUPPORT[db.FAM_CR] == (True, False))
check("CRs 只能用软件", db.SUPPORT[db.FAM_CRS] == (False, True))
check("三档波特率时间", db.BAUD_MIN == {9.6: 55, 19.2: 25, 187.5: 5},
      str(db.BAUD_MIN))
check("以太网 2 分钟", db.ETH_MIN == 2)
check("提醒线 25 分钟", db.SLOW_MIN == 25)

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("ST60 是标准型", db.parse_model("ST60")[0] == db.FAM_STD)
check("SR40 是标准型", db.parse_model("SR40")[0] == db.FAM_STD)
check("CR40 是 CR", db.parse_model("CR40")[0] == db.FAM_CR)
check("CR60 是 CR", db.parse_model("CR60")[0] == db.FAM_CR)
check("CR40s 是 CRs（不被判成 CR40）", db.parse_model("CR40s")[0] == db.FAM_CRS)
check("CR60S 大写也认", db.parse_model("CR60S")[0] == db.FAM_CRS)
check("cr40s 小写也认", db.parse_model("cr40s")[0] == db.FAM_CRS)
check("带 CPU 前缀也认", db.parse_model("CPU ST30")[0] == db.FAM_STD)
check("带 S7-200 SMART 前缀也认",
      db.parse_model("S7-200 SMART ST60")[0] == db.FAM_STD)
check("型号不确定", db.parse_model("不确定")[0] == db.FAM_UNK)
check("只写 ST 认不出", db.parse_model("ST")[0] is None)
check("型号空着报错", db.parse_model("")[1] is not None)
check("V2.3 够用", db.parse_ver23("V2.3", "当前固件")[0] == db.SW_OK)
check("V2.8 够用", db.parse_ver23("V2.8", "当前固件")[0] == db.SW_OK)
check("V3.0 够用", db.parse_ver23("V3.0", "当前固件")[0] == db.SW_OK)
check("V2.2 不够", db.parse_ver23("V2.2", "当前固件")[0] == db.SW_OLD)
check("V1.x 不够", db.parse_ver23("V1.x", "当前固件")[0] == db.SW_OLD)
check("写「低于V2.3」也认", db.parse_ver23("低于V2.3", "当前固件")[0] == db.SW_OLD)
check("版本不确定", db.parse_ver23("不确定", "当前固件")[0] == db.UNK)
check("版本「新版本」认不出", db.parse_ver23("新版本", "当前固件")[0] is None)
check("方式：存储卡", db.parse_mode("存储卡")[0] == db.MODE_SD)
check("方式：SD卡", db.parse_mode("SD卡")[0] == db.MODE_SD)
check("方式：以太网", db.parse_mode("软件-以太网")[0] == db.MODE_ETH)
check("方式：网线", db.parse_mode("网线")[0] == db.MODE_ETH)
check("方式：RS485", db.parse_mode("软件-RS485")[0] == db.MODE_485)
check("方式：PPI", db.parse_mode("PPI")[0] == db.MODE_485)
check("方式不确定", db.parse_mode("不确定")[0] == db.MODE_UNK)
check("方式「看情况」认不出", db.parse_mode("看情况")[0] is None)
check("电缆 3DB30", db.parse_cable("USB-PPI(3DB30)")[0] == db.CABLE_USB)
check("电缆只写 USB-PPI 也认", db.parse_cable("USB-PPI")[0] == db.CABLE_USB)
check("电缆 3CB30 认得出是不支持那根",
      db.parse_cable("RS232/RS485电缆(3CB30)")[0] == db.CABLE_RS)
check("电缆只写 RS485 电缆也认", db.parse_cable("RS485电缆")[0] == db.CABLE_RS)
check("电缆不用", db.parse_cable("不用电缆")[0] == db.CABLE_NA)
check("电缆写网线算不用", db.parse_cable("网线")[0] == db.CABLE_NA)
check("电缆不确定", db.parse_cable("不确定")[0] == db.CABLE_UNK)
check("电缆「那根黑的」认不出", db.parse_cable("那根黑的")[0] is None)
check("波特率 9.6", db.parse_baud("9.6")[0] == 9.6)
check("波特率带单位也认", db.parse_baud("9.6Kbps")[0] == 9.6)
check("波特率 187.5", db.parse_baud("187.5")[0] == 187.5)
check("波特率不确定", db.parse_baud("不确定")[0] == db.UNK)
check("波特率「很快」认不出", db.parse_baud("很快")[0] is None)
check("结论「正常」", db.parse_verdict("正常")[0] == db.VD_OK)
check("结论「不正常」不判成正常", db.parse_verdict("不正常")[0] == db.VD_BAD)
check("结论「看着行」认不出", db.parse_verdict("看着行")[0] is None)
check("现象：断电 + 变砖",
      db.parse_symptom("更新中断电了 CPU 变砖了")["power"] is True
      and db.parse_symptom("更新中断电了 CPU 变砖了")["brick"] is True)
check("现象：版本没变", db.parse_symptom("升完版本还是旧的")["unchanged"] is True)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("FW0 设备空着", codes([R(obj="")]) == ["FW0"])
check("FW0 型号认不出", codes([R(model="ST")]) == ["FW0"])
check("FW0 版本认不出", codes([R(fw="新版本")]) == ["FW0"])
check("FW0 文案说设备空着", "不知道这一行是哪台机器" in texts([R(obj="")]))
check("FW1 CR40s 用存储卡", codes([R(model="CR40s", mode="存储卡")]) == ["FW1"])
check("FW1 文案自己说「这几款紧凑型没有 microSD 读卡器」",
      "这几款紧凑型没有 microSD 读卡器" in texts([R(model="CR40s", mode="存储卡")]))
check("FW1 CR40 用软件", codes([R(model="CR40", fw="V2.2")]) == ["FW1"])
check("FW1 文案引「V2.3 版本不适用于 CR40」",
      "V2.3 版本不适用于 CR40" in texts([R(model="CR40", fw="V2.2")]))
check("FW1 CR40s 用以太网", codes([R(model="CR40s", mode="软件-以太网")]) == ["FW1"])
check("FW1 文案自己说「CRxxxs 没有以太网端口」",
      "CR20s / CR30s / CR40s / CR60s 没有以太网端口。" in texts([R(model="CR40s", mode="软件-以太网")]))
check("FW2 固件 V2.2 走软件", codes([R(fw="V2.2")]) == ["FW2"])
check("FW2 文案引「V2.3 或更高版本」",
      "V2.3 或更高版本" in texts([R(fw="V2.2")]))
check("FW3 用 3CB30", codes([R(mode="软件-RS485", cable="RS232/RS485电缆(3CB30)",
                              baud="187.5")]) == ["FW3"])
check("FW3 文案写两个订货号",
      "3DB30" in texts([R(mode="软件-RS485", cable="RS232/RS485电缆(3CB30)",
                         baud="187.5")])
      and "3CB30" in texts([R(mode="软件-RS485", cable="RS232/RS485电缆(3CB30)",
                             baud="187.5")]))
check("FW4 软件低于 V2.3", codes([R(sw="低于V2.3")]) == ["FW4"])
check("FW4 文案引「从 V2.3 开始具有固件更新的功能」",
      "从 V2.3 开始具有固件更新的功能" in texts([R(sw="低于V2.3")]))
check("FW5 9.6K 报", codes([R(mode="软件-RS485", cable="USB-PPI(3DB30)",
                             baud="9.6")]) == ["FW5"])
check("FW5 文案引 55 分钟与四档",
      "55 分钟" in texts([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="9.6")]))
check("FW5 文案说明阈值是本包的",
      "本包的提醒阈值" in texts([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="9.6")]))
check("FW6 断电变砖", codes([R(symptom="更新中断电了 CPU 变砖了",
                              verdict="有问题")]) == ["FW6"])
check("FW6 文案引「均会再次执行固件更新」",
      "均会再次执行固件更新" in texts([R(symptom="更新中断电了 CPU 变砖了",
                                       verdict="有问题")]))
check("FW7 结论正常但已有码", codes([R(sw="低于V2.3", verdict="正常")]) == ["FW4", "FW7"])
check("FW7 文案说自相矛盾", "结论填的是「正常」" in texts([R(sw="低于V2.3", verdict="正常")]))
check("八条码都被覆盖到", set(SEEN) == set(db.CHECK_CODES), str(sorted(SEEN)))

# ================================================================ 4 组合
print("---- 4 组合 ----")
allfour = R(fw="V2.2", sw="低于V2.3", mode="软件-RS485",
            cable="RS232/RS485电缆(3CB30)", baud="9.6")
check("FW2+FW3+FW4+FW5 可叠", codes([allfour]) == ["FW2", "FW3", "FW4", "FW5"],
      str(codes([allfour])))
check("FW1 命中后不再往下判（含 FW7）",
      codes([R(model="CR40", fw="V2.2", verdict="正常")]) == ["FW1"])
check("FW0 命中后不再往下判（含 FW7）",
      codes([R(model="ST", verdict="正常")]) == ["FW0"])
check("FW6 与 FW7 不叠（结论已经是有问题）",
      codes([R(symptom="断电了", verdict="有问题")]) == ["FW6"])

# ================================================================ 5 型号 × 方式
print("---- 5 型号 × 方式 ----")
check("标准型用卡不报", codes([R(model="ST60", mode="存储卡")]) == [])
check("标准型用以太网不报", codes([R(model="ST60", mode="软件-以太网")]) == [])
check("标准型用 RS485 不报（187.5K）",
      codes([R(model="SR40", mode="软件-RS485", cable="USB-PPI(3DB30)", baud="187.5")]) == [])
check("CR40 用卡不报", codes([R(model="CR40", fw="V2.2", mode="存储卡")]) == [])
check("CR40s 用 RS485 不报（187.5K）",
      codes([R(model="CR40s", mode="软件-RS485", cable="USB-PPI(3DB30)",
               baud="187.5")]) == [])
check("CR60 用卡不报", codes([R(model="CR60", fw="V2.2", mode="存储卡")]) == [])

# ================================================================ 6 时间
print("---- 6 时间 ----")
check("以太网不报 FW5", codes([R(mode="软件-以太网")]) == [])
check("187.5K 不报 FW5",
      codes([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="187.5")]) == [])
check("19.2K 要报 FW5",
      codes([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="19.2")]) == ["FW5"])
check("19.2K 文案写 25 分钟",
      "25 分钟" in texts([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="19.2")]))
check("38.4K 算不出来 → 判不了",
      len(blinds([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="38.4")])) == 1)
check("38.4K 只判不了不报码",
      codes([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="38.4")]) == [])

# ================================================================ 7 不误伤
print("---- 7 不误伤 ----")
check("干净表退 0", run_main(["check", str(write(csv_of([R()])))] )[0] == 0)
check("干净表输出说这几行是通的",
      "这几行是通的" in run_main(["check", str(write(csv_of([R()])))] )[1])
check("以太网不管电缆填什么",
      codes([R(mode="软件-以太网", cable="RS232/RS485电缆(3CB30)")]) == [])
check("以太网不管波特率填什么",
      codes([R(mode="软件-以太网", baud="9.6")]) == [])
check("存储卡不管固件版本",
      codes([R(model="ST60", mode="存储卡", fw="V1.x")]) == [])
check("存储卡不管软件版本",
      codes([R(model="ST60", mode="存储卡", sw="低于V2.3")]) == [])

# ================================================================ 8 判不了
print("---- 8 判不了 ----")
check("型号不确定 → 判不了", len(blinds([R(model="不确定")])) == 1)
check("型号不确定退 2", run_main(["check", str(write(csv_of([R(model="不确定")])))] )[0] == 2)
check("固件不确定 → 判不了", len(blinds([R(fw="不确定")])) == 1)
check("软件不确定 → 判不了", len(blinds([R(sw="不确定")])) == 1)
check("电缆不确定（RS485）→ 判不了",
      len(blinds([R(mode="软件-RS485", cable="不确定", baud="187.5")])) == 1)
check("波特率不确定（RS485）→ 判不了",
      len(blinds([R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="不确定")])) == 1)
check("方式不确定 → 判不了", len(blinds([R(mode="不确定")])) == 1)
check("现象「版本没变」→ 判不了",
      len(blinds([R(symptom="升完版本还是旧的")])) == 1)
check("现象「版本没变」的文案提断电上电",
      "断电上电" in blinds([R(symptom="升完版本还是旧的")])[0])
check("判不了的文案说「判不了」", "判不了" in blinds([R(model="不确定")])[0])

# ================================================================ 9 输出
print("---- 9 输出 ----")
c, out = run_main(["check", str(write(csv_of([R(sw="低于V2.3")])))])
check("有问题退 1", c == 1, f"code={c}")
check("输出里有 ERROR 前缀", "[ERROR]" in out)
c2, out2 = run_main(["check", str(write(csv_of([
    R(mode="软件-RS485", cable="USB-PPI(3DB30)", baud="9.6"), R(sw="低于V2.3")])))])
check("后面的 ERROR 排到先出现的 WARN 前面",
      out2.index("FW4") < out2.index("FW5"))
check("文件不存在退 3",
      run_main(["check", str(TMP / "没有这个文件.csv")])[0] == 3)
check("空文件退 3", run_main(["check", str(write(""))])[0] == 3)
check("只有表头退 3", run_main(["check", str(write(HEAD + "\n"))])[0] == 3)
miss_head = "设备,CPU型号,当前固件,编程软件版本,编程电缆,端口波特率,现象,结论"
c3, out3 = run_main(["check", str(write(miss_head + "\n1号机,ST60,V2.3及以上,V2.3及以上,不用电缆,不确定,,\n"))])
check("缺「更新方式」退 3", c3 == 3, f"code={c3}")
check("缺列时报列名", "更新方式" in out3, out3[:60])
check("缺列时不出现 Traceback", "Traceback" not in out3)
check("gbk 编码能读", db.load_rows(write(csv_of([R()]), enc="gbk"))[1] == "")
check("带逗号的字段能解析", db.load_rows(
    write(HEAD + '\n"1号机,东侧",ST60,V2.3及以上,软件-以太网,V2.3及以上,不用电缆,不确定,,\n'))[1] == "")
c4, out4 = run_main(["check", str(write(csv_of([R()]))), "--json"])
check("--json 可解析", c4 == 0 and json.loads(out4)["rows"] == 1)
c5, out5 = run_main(["check", str(write(csv_of([R(sw="低于V2.3")]))), "--map"])
check("--map 前置说明", "用软件更新固件：哪种 CPU 能走" in out5)
check("统计行写核对多少行", "核对 1 行" in run_main(
    ["check", str(write(csv_of([R()])))] )[1])
check("统计行写走存储卡几行", "走存储卡 1 行" in run_main(
    ["check", str(write(csv_of([R(model="ST60", mode="存储卡")])))] )[1])

# ================================================================ 10 demo 与文档
print("---- 10 demo 与文档 ----")
demo_p = TMP / "demo.csv"
demo_p.write_bytes(db._demo_text().encode("utf-8"))
drows, derr = db.load_rows(demo_p)
check("demo 能读", derr == "", derr)
check("demo 十五行", len(drows) == 15, str(len(drows)))
df, dbl, dst = db.check(drows)
check("demo 十二条问题", len(df) == 12, str(len(df)))
check("demo 四条判不了", len(dbl) == 4, str(len(dbl)))
check("demo 八条码全覆盖", {x["code"] for x in df} == set(db.CHECK_CODES),
      str(sorted({x["code"] for x in df})))
check("demo WARN 只有 FW5 与 FW6",
      sorted({x["code"] for x in df if x["severity"] == "WARN"}) == ["FW5", "FW6"],
      str(sorted({x["code"] for x in df if x["severity"] == "WARN"})))
c6, out6 = run_main(["check", str(demo_p)])
check("demo 退 1", c6 == 1, f"code={c6}")
check("demo 统计行对得上",
      "核对 15 行（走软件更新 13 行 / 走存储卡 1 行 / 前提不成立或没能分类 1 行）" in out6,
      out6[:90])
check("demo 每条备注里写的码都报了",
      all(any(x["code"] == c and x["row"] == r for x in df)
          for c, r in (("FW1", 2), ("FW1", 3), ("FW2", 4), ("FW3", 6),
                       ("FW4", 5), ("FW5", 7), ("FW6", 15), ("FW7", 5))))
check("demo 干净行没被误报",
      not any(x["row"] in (1, 8, 9) for x in df),
      str([x["code"] for x in df if x["row"] in (1, 8, 9)]))
check("参考页引「V2.3 版本不适用于 CR40」", "V2.3 版本不适用于 CR40" in DOC)
check("参考页写两个订货号", "3DB30" in DOC and "3CB30" in DOC)
check("参考页写四档时间", "55 分钟" in DOC and "2 分钟" in DOC)
check("参考页引「均会再次执行固件更新」", "均会再次执行固件更新" in DOC)
check("参考页引「无以太网端口」", "无以太网端口" in DOC)
check("参考页有八条码表", all(f"| {c} |" in DOC for c in db.CHECK_CODES))
check("参考页有来源节", "## 八、来源" in DOC)
check("参考页有「不判什么」", "不判什么" in DOC)
check("参考页 CRLF", DOCB.count(b"\r\n") > 100 and
      DOCB.count(b"\n") == DOCB.count(b"\r\n"))
check("脚本纯 LF", SRCB.count(b"\r\n") == 0)
check("脚本不写盘", "write_text" not in SRC and "open(" not in SRC.replace("read_bytes", ""))
check("脚本不联网", "socket" not in SRC and "urllib" not in SRC and "requests" not in SRC)
check("脚本声明退出码四档", "退出码：0 查了且干净" in SRC)

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
