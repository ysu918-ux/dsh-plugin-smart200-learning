#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hw_diag_check.py — S7-200 SMART 模块 ID 与报警字解码（离线）。

一句话：`online_diag.py` 管「连不上」，这一版管**「连上了但模块在报错」**。

现场拿到的往往是一串数字：`SMW104 = 2#0000_0000_0000_1000`、`SMB8 = 16#19`、
`SMB9 = 16#40`。手册说要查《系统手册》D 章，而**包内没有任何工具能把这几个字节
翻成人话**——`alarm_check.py` 查的是 HMI 报警表，`sys_symbols.py` 只给地址与名称
（`EM0_Err` = 「模块 0 错误寄存器」，到底哪一位是什么，它不说）。

这一版补的就是这一步解码，依据是官方《诊断方法举例》页的两张表：

  · **表 2**：`SMW100~SMW114` 系统报警代码格式
    `d`(bit15) 输入/输出、`s`(bit14) 单通道/整个范围、`c`(bit13~8) 通道号、
    `a`(bit7~0) 报警类型
  · **表 3**：`SMB8~SMB18` I/O 模块 ID 和错误（**偶字节 = ID，奇字节 = 错误**）
    偶字节 `m` 存在/`a` 数字量或模拟量/`ii` 输入量/`qq` 输出量；
    奇字节 `c` 组态错/`d` 诊断报警/`b` 总线访问错/`m` 缺失已组态模块

钉五类事：

1. **报警字不是「通道号 + 报警号」两段拼起来的**。`0008H` 不是「08 号通道」：
   `d=0`、`s=0`、`c=0`、`a=08H` —— **第 0 个输入通道超出下限**。
   把低字节当通道号、把整字当通道号，都是常见误读。
2. **报警码有「保留」区间，保留 ≠ 没定义**。官方列了 12 个有含义的码
   （00/01/06/07/08/10/11/20/21/23/25/2B），其余全是「保留」。
   碰到保留码只能说「官方保留、不可解释」，**不能猜成断路或超限**。
   包内 `official-advanced.md` 早先只记了 8 个码，漏了 20H/21H/25H/2BH 与保留区间。
3. **ID 字节与错误字节是两个字节，别当成一个字**。`SMB8=16#19` 说的是「这是个
   4AI+2AO 的模拟量模块、存在」，`SMB9=16#40` 说的是「它在诊断报警」。
   合成一个字读（`SMW8`）会把两件事搅在一起。
4. **槽位地址有算术，但**只在 0~5 号槽成立**：ID=`SMB(8+2n)`、
   错误=`SMB(9+2n)`、报警字=`SMW(104+2n)`。**6/7 号槽（G2）只有 `SMB132/134`
   一个错误字节，ID 与报警字地址官方没给**——照着 8+2n 外推会算出 `SMB20`，
   那是个不存在的地址。**SB1 的 ID 字节是 `SMB32`**（符号表 `SB1_ID`，V3 G1 起，
   属 observed 而非官方表 1），报警字仍官方未给。
5. **两套字节互相印证才叫诊断**：ID 说「2 路输入」，报警字却报 `c=3` 号通道，
   必然有一边抄错了；ID 说「模块不存在」，错误字节却报「诊断报警」，也自相矛盾。
   单看一个字节永远解释不了，这正是现场最容易卡住的地方。

它查这些（D 系列，共 8 条）：
  D0  ERROR  数值认不出（不是十六进制 / 超出字节或字的宽度）
  D1  ERROR  这个槽位在官方表里没有这个字段（EM6/EM7 的 ID 与报警字、SB1 的报警字）
  D2  ERROR  ID 说「模块不存在」，错误字节却说「诊断报警」或「组态错误」
  D3  ERROR  错误字节说「缺失已组态模块」，ID 却说模块存在
  D4  ERROR  报警字的方向位与 ID 声明的通道矛盾（声明无输入却报输入通道报警）
  D5  WARN   报警字的通道号超出 ID 声明的输入通道数
  D6  WARN   报警码落在官方「保留」区间（不可解释，别猜）
  D7  WARN   报警码 00H（无报警）却被登记成故障行
  D8  WARN   同一槽位登记了多个报警字（一个字只留最后一次，多通道同时报警要轮询抓）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python hw_diag_check.py map
  python hw_diag_check.py alarm 0008            # 解一个报警字
  python hw_diag_check.py alarm 2#0100_0000_0000_1000
  python hw_diag_check.py id 16#19 16#40        # 解一对 ID 字节 / 错误字节
  python hw_diag_check.py demo
  python hw_diag_check.py check 模块表.csv [--fw V2.8] [--json]

模块表 CSV 列：槽位,ID字节,错误字节,报警字,型号,说明
  槽位 写 0~7（EM0~EM7）、cpu、sb0、sb1
  数值 接受 16#0019 / 0x19 / 2#0001_1001 / 19H / 25 五种写法

来源：报警码格式与 12 个码、ID/错误字节位定义、AM06 的 SMB8=16#19 与 SMB9=16#40
实例，全部取自官方《诊断方法举例》（2024-01-12）；
SM 地址命名（EM0_ID / EM0_Err / EM0_Alarm / SMB132 / SMB134 / SMB33 / SMW98 /
SMW100 / SMW102）取自包内 `scripts/sys_symbols.py` 从真实工程提取的系统符号表。
**两处都是 official，本工具只做解码与交叉比对，不引入新数字。**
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


import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量
# 表 2：a 位（bit7~0）的报警类型。官方列了 12 个有含义的码，其余全是「保留」
ALARM_CODES = {
    0x00: "无报警",
    0x01: "短路",
    0x06: "断路",
    0x07: "超出上限",
    0x08: "超出下限",
    0x10: "参数化错误",
    0x11: "传感器或负载电压缺失",
    0x20: "内部错误（MID 问题）",
    0x21: "内部错误（IID 问题）",
    0x23: "组态错误",
    0x25: "固件损坏或缺失",
    0x2B: "电池电压低",
}

# 官方写「保留」的区间（含端点）。保留 ≠ 没定义，而是「不可解释」
RESERVED_RANGES = [
    (0x02, 0x05), (0x09, 0x0F), (0x12, 0x1F), (0x22, 0x22),
    (0x24, 0x24), (0x26, 0x2A), (0x2C, 0xFF),
]

# 表 3：偶字节（ID）的 ii / qq。同一个字节在模拟量模块上表示 AI/AO 路数，
# 在数字量模块上表示 DI/DO 点数——**靠 a 位区分**，不能混着说
ID_IN = {0b00: "无输入", 0b01: "2AI 或 8DI", 0b10: "4AI 或 16DI", 0b11: "8AI 或 32DI"}
ID_OUT = {0b00: "无输出", 0b01: "2AO 或 8DO", 0b10: "4AO 或 16DO", 0b11: "8AO 或 32DO"}
ID_IN_N = {0b00: 0, 0b01: 2, 0b10: 4, 0b11: 8}       # 模拟量口径
ID_OUT_N = {0b00: 0, 0b01: 2, 0b10: 4, 0b11: 8}
ID_IN_N_D = {0b00: 0, 0b01: 8, 0b10: 16, 0b11: 32}   # 数字量口径
ID_OUT_N_D = {0b00: 0, 0b01: 8, 0b10: 16, 0b11: 32}

# 槽位 → 三个地址。0~5 号槽是官方给的算术；6/7 只有错误字节；
# SB1 有错误字节 SMB33 与 ID 字节 SMB32（后者来自符号表 SB1_ID，V3 G1 起）
SLOT_ORDER = ["cpu", "sb0", "sb1", "0", "1", "2", "3", "4", "5", "6", "7"]


def slot_addr(slot: str) -> dict:
    """槽位 → {'id': 地址或 None, 'err': ..., 'alarm': ...}。"""
    s = str(slot).strip().lower()
    if s in ("cpu", "cpu0"):
        return {"id": None, "err": None, "alarm": "SMW100"}
    if s in ("sb0", "sb"):
        return {"id": "SMB28", "err": "SMB29", "alarm": "SMW102"}
    if s == "sb1":
        return {"id": "SMB32", "err": "SMB33", "alarm": None}
    m = re.match(r"^(?:em)?\s*(\d+)$", s)
    if not m:
        return {"id": None, "err": None, "alarm": None}
    n = int(m.group(1))
    if 0 <= n <= 5:
        return {"id": f"SMB{8 + 2 * n}", "err": f"SMB{9 + 2 * n}",
                "alarm": f"SMW{104 + 2 * n}"}
    if n == 6:
        return {"id": None, "err": "SMB132", "alarm": None}
    if n == 7:
        return {"id": None, "err": "SMB134", "alarm": None}
    return {"id": None, "err": None, "alarm": None}


BOUNDARY = [
    "解的是位：给定字节/字的值，逐位翻成官方表里的含义，"
    "不判断这个值是不是当拍刚读到的——值要你自己从状态图或程序里取",
    "表 2 的 c 是 6 位通道号（0~63），输入与输出共用这一段的位，"
    "靠 d 位区分；输出通道号从几开始编号官方这一页没写，所以只判输入侧的越界",
    "保留码只报「官方保留」：02~05 / 09~0F / 12~1F / 22 / 24 / 26~2A / 2C~FF "
    "都不可解释，本工具不替它编含义",
    "6/7 号槽（G2）与 SB1 的 ID、报警字地址官方未给："
    "照着 SMB(8+2n) / SMW(104+2n) 外推会得到不存在的地址，所以这两处只认错误字节",
    "报警字是一个字，不是队列：多个通道同时报警时 `SMW104` 只留最后一次，"
    "要抓全得靠程序轮询把每次的非零值存下来",
]

CHECK_CODES = ["D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


# ---------------------------------------------------------------- 数值解析
RE_HEX_SIEMENS = re.compile(r"^16#([0-9a-fA-F_]+)$")
RE_BIN_SIEMENS = re.compile(r"^2#([01_]+)$")
RE_HEX_0X = re.compile(r"^0x([0-9a-fA-F_]+)$")
RE_HEX_H = re.compile(r"^([0-9a-fA-F_]+)H$")
RE_DEC = re.compile(r"^(\d+)$")


def parse_val(text: str | None, width: int = 16) -> tuple[int | None, str | None]:
    """把 16#0019 / 0x19 / 2#0001_1001 / 19H / 25 解析成整数。

    width 是允许的位宽（8 或 16）。返回 (值, 错误说明)。
    """
    if text is None or str(text).strip() == "":
        return None, None
    s = str(text).strip().replace(" ", "").replace("\u3000", "")
    v = None
    m = RE_HEX_SIEMENS.match(s)
    if m:
        v = int(m.group(1).replace("_", ""), 16)
    else:
        m = RE_BIN_SIEMENS.match(s)
        if m:
            v = int(m.group(1).replace("_", ""), 2)
        else:
            m = RE_HEX_0X.match(s)
            if m:
                v = int(m.group(1).replace("_", ""), 16)
            else:
                m = RE_HEX_H.match(s)
                if m:
                    v = int(m.group(1).replace("_", ""), 16)
                else:
                    m = RE_DEC.match(s)
                    if m:
                        v = int(m.group(1))
    if v is None:
        return None, (f"「{text}」认不出——写 16#0019 / 0x19 / 2#0001_1001 / "
                      f"19H / 25 这几种都行")
    if v < 0 or v >= (1 << width):
        return None, (f"「{text}」= {v}，超出 {width} 位能表示的范围"
                      f"（0~{(1 << width) - 1}）")
    return v, None


# ---------------------------------------------------------------- 解码
def is_reserved(code: int) -> bool:
    return any(lo <= code <= hi for lo, hi in RESERVED_RANGES)


def decode_alarm(word: int) -> dict:
    """表 2：报警字 → 各字段。"""
    d = (word >> 15) & 1
    s = (word >> 14) & 1
    c = (word >> 8) & 0x3F
    a = word & 0xFF
    return {
        "d": d, "s": s, "c": c, "a": a,
        "dir": "输出通道" if d else "输入通道或其它非 I/O 模块",
        "dir_short": "输出通道" if d else "输入通道",
        "scope": "整个通道范围" if s else "单个通道",
        "code_text": ALARM_CODES.get(a),
        "reserved": is_reserved(a),
    }


def decode_id(byte: int) -> dict:
    """表 3 偶字节：模块 ID。ii / qq 的口径按 a 位选。"""
    m = (byte >> 7) & 1
    a = (byte >> 4) & 1
    ii = (byte >> 2) & 0b11
    qq = byte & 0b11
    analog = a == 1
    return {
        "m": m, "a": a, "ii": ii, "qq": qq,
        "exists": m == 0,
        "analog": analog,
        "in_text": ID_IN[ii], "out_text": ID_OUT[qq],
        "in_n": (ID_IN_N if analog else ID_IN_N_D)[ii],
        "out_n": (ID_OUT_N if analog else ID_OUT_N_D)[qq],
        "in_n_analog": ID_IN_N[ii], "in_n_digital": ID_IN_N_D[ii],
    }


def decode_err(byte: int) -> dict:
    """表 3 奇字节：模块错误。"""
    c = (byte >> 7) & 1
    d = (byte >> 6) & 1
    b = (byte >> 4) & 1
    m = byte & 1
    return {
        "c": c, "d": d, "b": b, "m": m,
        "cfg_err": c == 1,
        "diag": d == 1,
        "bus_err": b == 1,
        "missing": m == 1,
    }


def alarm_text(word: int) -> str:
    """一句话人话。"""
    f = decode_alarm(word)
    if f["a"] == 0x00:
        return "无报警（a = 00H）"
    code = f["code_text"] or "**官方保留码，不可解释**"
    where = "整个通道范围" if f["s"] else f"第 {f['c']} 个{f['dir_short']}"
    return f"{where}：{code}（a = {f['a']:02X}H）"


def id_text(byte: int) -> str:
    f = decode_id(byte)
    if not f["exists"]:
        return "模块不存在（m = 1）"
    if f["analog"]:
        return f"模拟量模块：{f['in_n_analog']} 路 AI + {f['out_n']} 路 AO"
    return f"数字量模块：{f['in_n']} 点 DI + {f['out_n']} 点 DO"


def id_brief(byte: int) -> str:
    f = decode_id(byte)
    if not f["exists"]:
        return "不存在（m=1）"
    if f["analog"]:
        return f"模拟量 {f['in_n_analog']}AI+{f['out_n']}AO"
    return f"数字量 {f['in_n']}DI+{f['out_n']}DO"


def err_brief(byte: int) -> str:
    f = decode_err(byte)
    parts = []
    if f["cfg_err"]:
        parts.append("组态错")
    if f["diag"]:
        parts.append("诊断报警")
    if f["bus_err"]:
        parts.append("总线错")
    if f["missing"]:
        parts.append("模块缺失")
    return "+".join(parts) if parts else "无错误"


def err_text(byte: int) -> str:
    f = decode_err(byte)
    parts = []
    if f["cfg_err"]:
        parts.append("组态/参数化错误（c = 1）")
    if f["diag"]:
        parts.append("诊断报警（d = 1）")
    if f["bus_err"]:
        parts.append("总线访问错误（b = 1）")
    if f["missing"]:
        parts.append("缺失已组态模块（m = 1）")
    return "、".join(parts) if parts else "无错误"


# ---------------------------------------------------------------- 读入
HEAD_COLS = ("槽位", "ID字节", "错误字节", "报警字", "型号", "说明")


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "文件是空的"
    sample = text.splitlines()[0]
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in sample:
            delim = cand
            break
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], "只有表头没有数据行"

    def pick(row: dict, *names: str) -> str:
        for n in names:
            for k, v in row.items():
                if k and k.strip() == n:
                    return (v or "").strip()
        for n in names:
            for k, v in row.items():
                if k and n in k:
                    return (v or "").strip()
        return ""

    out = []
    for i, row in enumerate(rows, start=2):
        slot = pick(row, "槽位", "插槽", "slot", "位置")
        id_raw = pick(row, "ID字节", "ID", "标识字节", "id")
        err_raw = pick(row, "错误字节", "错误", "err", "error")
        al_raw = pick(row, "报警字", "报警", "alarm", "诊断字")
        if not any((slot, id_raw, err_raw, al_raw)):
            continue
        out.append({
            "line": i, "slot": slot, "id_raw": id_raw, "err_raw": err_raw,
            "al_raw": al_raw, "model": pick(row, "型号", "模块", "model"),
            "note": pick(row, "说明", "备注", "note"),
        })
    if not out:
        return [], "模块表里没有一行填了槽位或任何一个数值"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], cfg: dict | None = None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    cfg = cfg or {}

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    HINT_VAL = ("数值写 16#0019 / 0x19 / 2#0001_1001 / 19H / 25 都行；"
                "ID 与错误字节是 8 位，报警字是 16 位")

    slots_seen: dict[str, int] = {}
    no_id: list[str] = []
    no_alarm: list[str] = []

    for r in rows:
        slot = r["slot"].strip().lower().replace("em", "") if r["slot"] else ""
        subj = f"第 {r['line']} 行（{r['slot'] or '槽位没填'}）"
        addr = slot_addr(r["slot"] or "")

        if not r["slot"]:
            add("D0", "ERROR", subj, "槽位没填",
                "槽位写 0~7（EM0~EM7）、cpu、sb0、sb1",
                basis="official", conf="确定")
            continue
        if addr["id"] is None and addr["err"] is None and addr["alarm"] is None:
            add("D0", "ERROR", subj,
                f"槽位「{r['slot']}」认不出",
                "槽位写 0~7（EM0~EM7）、cpu、sb0、sb1",
                basis="official", conf="确定")
            continue

        id_v, id_e = parse_val(r["id_raw"], 8)
        err_v, err_e = parse_val(r["err_raw"], 8)
        al_v, al_e = parse_val(r["al_raw"], 16)

        bad = False
        for raw, e in ((r["id_raw"], id_e), (r["err_raw"], err_e), (r["al_raw"], al_e)):
            if e:
                add("D0", "ERROR", subj, e, HINT_VAL, basis="official", conf="确定")
                bad = True
        if bad:
            continue

        if id_v is None and err_v is None and al_v is None:
            add("D0", "ERROR", subj, "槽位填了，但三个数值一个都没给",
                "至少给 ID 字节、错误字节、报警字里的一个",
                basis="official", conf="确定")
            continue

        # D1：官方表里没有这个字段的地址
        if id_v is not None and addr["id"] is None:
            add("D1", "ERROR", subj,
                f"槽位「{r['slot']}」的 **ID 字节地址官方未给**"
                f"（按 SMB(8+2n) 外推会得到不存在的地址）",
                "6/7 号槽（G2）只有错误字节 SMB132 / SMB134。"
                "ID 字节对 0~5 号槽（SMB8~SMB18）、SB0（SMB28）、SB1（SMB32）成立",
                basis="official", conf="确定")
        if al_v is not None and addr["alarm"] is None:
            add("D1", "ERROR", subj,
                f"槽位「{r['slot']}」的 **报警字地址官方未给**",
                "报警字只对 SMW104~SMW114（0~5 号槽）、SMW102（SB0）、"
                "SMW100（CPU）成立。6/7 号槽与 SB1 的报警字不要猜",
                basis="official", conf="确定")

        # 记录 ID / 错误 / 报警的解码结果
        idf = decode_id(id_v) if id_v is not None else None
        errf = decode_err(err_v) if err_v is not None else None
        alf = decode_alarm(al_v) if al_v is not None else None

        # D2：ID 说不存在，错误字节却报诊断/组态错
        if idf and errf and not idf["exists"] and (errf["diag"] or errf["cfg_err"]):
            add("D2", "ERROR", subj,
                f"ID 字节说「模块不存在」（m = 1），"
                f"错误字节却说「{err_text(err_v)}」",
                "不存在的模块不会有诊断报警或组态错误。先看是不是读错了槽位，"
                "或者这个槽本来就没装模块、错误字节是上一次的残值",
                basis="official", conf="高度可能")

        # D3：错误字节说缺失，ID 却说存在
        if idf and errf and errf["missing"] and idf["exists"]:
            add("D3", "ERROR", subj,
                "错误字节说「缺失已组态模块」（m = 1），ID 字节却说模块存在（m = 0）",
                "这两个位说的是同一件事，必须一致。矛盾时以系统块里**组态了哪些槽**为准："
                "组态了却读到不存在，是模块没插好或背板总线问题",
                basis="official", conf="高度可能")

        # D4：报警字的方向与 ID 声明的通道矛盾
        if idf and alf and alf["a"] != 0x00:
            if idf["exists"]:
                if alf["d"] == 0 and idf["in_n"] == 0:
                    add("D4", "ERROR", subj,
                        f"报警字说「输入通道」报警，"
                        f"而 ID 字节说这个模块{idf['in_text']}",
                        "ID 的 ii 位是 00（无输入），就不该出现输入通道报警。"
                        "先确认报警字读的是不是这个槽（SMW104 + 2×槽号）",
                        basis="official", conf="高度可能")
                if alf["d"] == 1 and idf["out_n"] == 0:
                    add("D4", "ERROR", subj,
                        f"报警字说「输出通道」报警，"
                        f"而 ID 字节说这个模块{idf['out_text']}",
                        "ID 的 qq 位是 00（无输出），就不该出现输出通道报警。"
                        "先确认报警字读的是不是这个槽",
                        basis="official", conf="高度可能")

        # D5：通道号越界（只判输入侧——输出通道编号起点官方没写）
        if idf and alf and alf["d"] == 0 and alf["s"] == 0 and idf["exists"]:
            if idf["in_n"] and alf["c"] >= idf["in_n"]:
                add("D5", "WARN", subj,
                    f"报警字报「第 {alf['c']} 个输入通道」，"
                    f"而 ID 字节说这个模块只有 {idf['in_n']} 个输入通道",
                    "通道号从 0 开始数（AM06 是 0~3）。c 越界说明报警字读错了槽，"
                    "或者 ID 字节与报警字不是同一块模块的",
                    basis="official", conf="高度可能")

        # D6：保留码
        if alf and alf["reserved"]:
            add("D6", "WARN", subj,
                f"报警码 a = {alf['a']:02X}H 落在官方**保留**区间，没有定义含义",
                "官方只给了 00/01/06/07/08/10/11/20/21/23/25/2B 这 12 个码，"
                "其余全写「保留」。碰到保留码只能说「官方保留、不可解释」，"
                "**不要猜成断路或超限**——猜错会把排错方向带偏",
                basis="official", conf="确定")

        # D7：a=00H 却与错误字节打架，或被当成故障行
        if alf and alf["a"] == 0x00:
            if errf and errf["diag"]:
                add("D7", "WARN", subj,
                    "错误字节说「诊断报警」（d = 1），报警字却是 00H（无报警）",
                    "两处说的不是同一件事。常见三种原因：报警字读晚了（报警已经恢复）、"
                    "读的不是这个槽（SMW104 + 2×槽号），或者程序把报警字清零了",
                    basis="official", conf="高度可能")
            elif errf is None or not (errf["cfg_err"] or errf["bus_err"]
                                      or errf["missing"]):
                add("D7", "WARN", subj,
                    "报警字是 00H（无报警），这一行不该当成故障",
                    "a = 00H 就是「无报警」。若现场确实有故障，先看错误字节的 "
                    "c/d/b/m 四位，或者模块根本没进诊断（DIAG 绿闪 = 没在系统块里组态）",
                    basis="official", conf="确定")

        # D8：同槽多行
        key = slot or r["slot"]
        if key in slots_seen:
            add("D8", "WARN", subj,
                f"槽位「{r['slot']}」在第 {slots_seen[key]} 行已经出现过",
                "一个槽只有一个报警字（如 SMW104），**多个通道同时报警时它只留最后一次**。"
                "想抓全所有通道的报警，必须在程序里轮询、每次非零就把值存到 V 区",
                basis="inferred", conf="高度可能")
        else:
            slots_seen[key] = r["line"]

        if id_v is None:
            no_id.append(r["slot"])
        if al_v is None:
            no_alarm.append(r["slot"])

    # ---- 盲区 ----
    if rows and len(no_id) == len(rows):
        blind.append("一行都没给 ID 字节——「通道号越界」「方向位矛盾」这两类"
                     "（D4 / D5）无从查起")
    if rows and len(no_alarm) == len(rows):
        blind.append("一行都没给报警字——报警码与通道号（D4~D7）都没查")
    if cfg.get("fw") is None:
        blind.append("没给固件版本：扩展槽数按固件分代（V1.0 是 4 槽、V2.x 是 6 槽、"
                     "V3.0 是 8 槽），本工具不按固件判「槽位超范围」")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int, right: bool = False) -> str:
    def w(s: str) -> int:
        return sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    s = str(text)
    pad = max(0, width - w(s))
    return (" " * pad + s) if right else (s + " " * pad)


def _row(cells: list[tuple[str, int, bool]]) -> str:
    out = []
    for i, (t, w, r) in enumerate(cells):
        out.append(str(t) if i == len(cells) - 1 else _pad(t, w, r))
    return "  " + " ".join(out)


def render(rows: list[dict], findings: list[dict], blind: list[str]) -> str:
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head = f"{len(rows)} 行；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"

    L = ["S7-200 SMART 模块 ID 与报警字解码（离线）", "=" * 46, head]

    if rows:
        L += ["", "解码结果"]
        L.append(_row([("行", 4, True), ("槽位", 6, False), ("ID 字节", 18, False),
                       ("错误字节", 20, False), ("报警字", 0, False)]))
        for r in rows:
            id_v, _ = parse_val(r["id_raw"], 8)
            err_v, _ = parse_val(r["err_raw"], 8)
            al_v, _ = parse_val(r["al_raw"], 16)
            L.append(_row([
                (str(r["line"]), 4, True),
                (r["slot"] or "?", 6, False),
                (id_brief(id_v) if id_v is not None else "—", 18, False),
                (err_brief(err_v) if err_v is not None else "—", 20, False),
                (alarm_text(al_v) if al_v is not None else "—", 0, False),
            ]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                         int(x["code"][1:]))):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in soft:
            L.append(f"  [INFO ] {f['code']} {f['msg']}")

    L += ["", "官方口径（《诊断方法举例》2024-01-12）：",
          "  · **报警字 `SMW100~SMW114`**：`d`(bit15) 0=输入 / 1=输出；"
          "`s`(bit14) 0=单通道 / 1=整个范围；`c`(bit13~8) 通道号（s=1 时按 0）；"
          "`a`(bit7~0) 报警类型",
          "  · 例：`SMW104 = 2#0000_0000_0000_1000` → d=0、s=0、c=0、a=08H "
          "= **第 0 个输入通道超出下限**，不是「08 号通道」",
          "  · **ID 字节（偶字节）**：m(bit7) 0=存在/1=不存在、a(bit4) 0=数字量/1=模拟量、"
          "ii(bit3~2) 输入量、qq(bit1~0) 输出量",
          "  · **错误字节（奇字节）**：c(bit7) 组态错、d(bit6) 诊断报警、"
          "b(bit4) 总线访问错、m(bit0) 缺失已组态模块",
          "  · 例：`SMB8=16#19` → 4AI+2AO 的模拟量模块、存在；"
          "`SMB9=16#40` → 诊断报警",
          "  · 地址：ID `SMB(8+2n)`、错误 `SMB(9+2n)`、报警 `SMW(104+2n)`，"
          "**只对 0~5 号槽成立**；6/7 号槽只有 `SMB132/134`，SB1 只有 `SMB33`",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- map
def render_map() -> str:
    L = ["S7-200 SMART 硬件诊断：模块 ID 与报警字速查", "=" * 48, ""]

    L += ["一、诊断 SM 地址（官方表 1）", ""]
    L.append(_row([("对象", 10, False), ("ID 字节", 10, False),
                   ("错误字节", 10, False), ("报警字", 12, False),
                   ("备注", 0, False)]))
    L.append(_row([("CPU", 10, False), ("—", 10, False), ("SMB5 / SMW98", 10, False),
                   ("SMW100", 12, False), ("SMB5 是 I/O 错误状态，SMW98 是总线奇偶错计数", 0, False)]))
    L.append(_row([("SB0", 10, False), ("SMB28", 10, False), ("SMB29", 10, False),
                   ("SMW102", 12, False), ("信号板 0", 0, False)]))
    L.append(_row([("SB1", 10, False), ("未给", 10, False), ("SMB33", 10, False),
                   ("未给", 12, False), ("**官方未给**信号板 1 的 ID 与报警字，只有错误字节", 0, False)]))
    for n in range(6):
        L.append(_row([(f"EM{n}", 10, False), (f"SMB{8 + 2 * n}", 10, False),
                       (f"SMB{9 + 2 * n}", 10, False),
                       (f"SMW{104 + 2 * n}", 12, False),
                       ("" if n else "步长都是 2", 0, False)]))
    L.append(_row([("EM6", 10, False), ("未给", 10, False), ("SMB132", 10, False),
                   ("未给", 12, False), ("G2 才有；**照 8+2n 外推会算出 SMB20**", 0, False)]))
    L.append(_row([("EM7", 10, False), ("未给", 10, False), ("SMB134", 10, False),
                   ("未给", 12, False), ("同上", 0, False)]))
    L += ["",
          "  算术：**ID = SMB(8+2n)、错误 = SMB(9+2n)、报警 = SMW(104+2n)**，n = 0~5。",
          "  **只在 0~5 号槽成立**——6/7 号槽跳到 SMB132/134，规律断了，别外推。", ""]

    L += ["二、报警字 SMW100~SMW114 的位（官方表 2）", ""]
    L.append("  bit15 d  0=输入通道或其它非 I/O 模块   1=输出通道")
    L.append("  bit14 s  0=在单个通道上               1=在整个通道范围")
    L.append("  bit13~8 c 通道号（6 位）。**s=1 时按页面 c=0**")
    L.append("  bit7~0  a 报警类型")
    L += ["",
          "  例：`2#0000_0000_0000_1000` → d=0 输入、s=0 单通道、c=0、a=08H → "
          "**第 0 个输入通道超出下限**",
          "  例：`2#0100_0000_0000_0111` → d=0、s=1、c 按 0、a=07H → **整个范围超出上限**", ""]

    L += ["三、报警码 a 的 12 个有含义值（官方表 2 全表）", ""]
    L.append(_row([("a", 6, False), ("含义", 26, False), ("a", 6, False),
                   ("含义", 0, False)]))
    pairs = sorted(ALARM_CODES.items())
    half = (len(pairs) + 1) // 2
    for i in range(half):
        left = pairs[i]
        right = pairs[i + half] if i + half < len(pairs) else (None, "")
        L.append(_row([
            (f"{left[0]:02X}H", 6, False), (left[1], 26, False),
            (f"{right[0]:02X}H" if right[0] is not None else "", 6, False),
            (right[1], 0, False)]))
    L += ["",
          "  **保留区间**：02~05H、09~0FH、12~1FH、22H、24H、26~2AH、2CH~FFH。",
          "  保留 ≠ 没定义，而是**官方不可解释**——碰到只能说「官方保留」，别猜成断路。",
          "  `official-advanced.md` 早先只记了 8 个码，漏了 20H / 21H / 25H / 2BH 与保留区间。", ""]

    L += ["四、ID 字节（偶字节 SMB8/10/12/14/16/18）", ""]
    L.append("  bit7    m   0=模块存在            1=模块不存在")
    L.append("  bit6~5      固定 00")
    L.append("  bit4    a   0=数字量模块          1=模拟量模块")
    L.append("  bit3~2  ii  00=无输入  01=2AI 或 8DI  10=4AI 或 16DI  11=8AI 或 32DI")
    L.append("  bit1~0  qq  00=无输出  01=2AO 或 8DO  10=4AO 或 16DO  11=8AO 或 32DO")
    L += ["",
          "  例：`16#19 = 2#0001_1001` → m=0 存在、a=1 模拟量、ii=10 四个 AI、"
          "qq=01 两个 AO → **AM06**", ""]

    L += ["五、错误字节（奇字节 SMB9/11/13/15/17/19）", ""]
    L.append("  bit7    c   0=无错误              1=组态/参数化错误")
    L.append("  bit6    d   0=无错误              1=诊断报警")
    L.append("  bit5        固定 0")
    L.append("  bit4    b   0=无错误              1=总线访问错误")
    L.append("  bit3~1      固定 000")
    L.append("  bit0    m   0=OK                  1=缺失已组态模块")
    L += ["",
          "  例：`16#40 = 2#0100_0000` → c=0、d=1、b=0、m=0 → **有诊断报警**", ""]

    L += ["六、三条最容易判反的", "",
          "  1. **`0008H` 不是「08 号通道」**——它是「第 0 个输入通道、超出下限」；"
          "通道号在 bit13~8，报警码在 bit7~0；",
          "  2. **保留码不可解释**——02~05H 这类区间官方写着「保留」，"
          "猜成断路会把排错带到传感器上；",
          "  3. **`SMB9 ≠ 0` 不等于模块坏了**——它可能只是 c（组态错）或 b（总线错），"
          "也可能是 d（有通道报警）而模块本身好好的。四位分别看。", ""]

    L += ["七、DIAG 灯怎么对上号（官方 AM06 实例）", "",
          "  · DIAG **绿常亮** + 通道灯绿常亮 → 组态正确、供电正常",
          "  · DIAG **绿闪** + 通道灯不亮 → **系统块里没组态这个模块**",
          "  · DIAG **红常亮** + 通道灯不亮 → 硬件故障 / CPU 识别不了该模块",
          "  · DIAG **红闪** + **所有**通道红闪 → **模块没接 24 V 电源**",
          "  · DIAG **红闪** + **某个**通道红闪 → 该通道值超限",
          "",
          "  **指示灯只提示，不独立定因**——同一组灯可能对应多个原因，"
          "必须 LED → PLC 信息 → SM 三路交叉确认。", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
DEMO = """槽位,ID字节,错误字节,报警字,型号,说明
0,16#19,16#40,16#0008,AM06,通道 0 超下限（官方实例）
1,16#19,16#40,16#4007,AM06,整个范围超上限
2,16#80,16#40,16#0008,,ID 说不存在、错误字节却说诊断报警
3,16#19,16#01,,,错误字节说缺失已组态模块、ID 却说存在
4,16#00,16#00,16#0007,,ID 无输入却报输入通道超上限
5,16#19,16#40,16#0005,AM06,保留码
6,16#19,16#00,,,6 号槽没有 ID 字节地址
7,16#1FF,16#00,,,ID 字节写超了 8 位
1,16#19,16#40,16#0507,AM06,通道号 5 超出 4 路 AI
0,16#19,16#40,16#0000,AM06,同一个槽又写一行且报警字是 00H
"""


def _hint_bare(raw: str) -> str:
    """裸数字按十进制读；提示一下，免得把 4007H 写成 4007。"""
    s = str(raw).strip().replace(" ", "")
    if RE_DEC.match(s):
        return (f"（「{raw}」按**十进制**读；要写十六进制请用 16#{raw} 或 {raw}H）")
    return ""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="hw_diag_check.py",
        description="S7-200 SMART 模块 ID 与报警字解码（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：诊断 SM 地址、报警字位、12 个报警码、ID/错误字节")
    sub.add_parser("demo", help="输出一份故意留错的模块表 CSV")

    pa = sub.add_parser("alarm", help="解一个报警字")
    pa.add_argument("value", help="报警字（十进制，或 16# 开头的十六进制）")

    pi = sub.add_parser("id", help="解一对 ID 字节 / 错误字节")
    pi.add_argument("id_byte", help="ID 字节（十六进制，如 16#0C）")
    pi.add_argument("err_byte", nargs="?", help="错误字节（可选，十六进制，如 16#07）")

    pk = sub.add_parser("check", help="核对模块表 CSV")
    pk.add_argument("file", help="诊断表 CSV（模块、ID、错误码、处理）")
    pk.add_argument("--fw", help="固件版本（V1.0 / V2.x / V3.0），用于槽位范围判断")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0
    if args.cmd == "alarm":
        v, e = parse_val(args.value, 16)
        if e:
            print(f"输入有问题：{e}")
            return 3
        f = decode_alarm(v)
        print(f"报警字 {args.value} = {v} = 16#{v:04X} {_hint_bare(args.value)}")
        print(f"  d = {f['d']}  → {f['dir']}")
        print(f"  s = {f['s']}  → {f['scope']}" +
              ("（s=1 时官方按 c=0 处理）" if f["s"] else ""))
        print(f"  c = {f['c']}  → 第 {f['c']} 个通道")
        code = f["code_text"] or "**官方保留码，不可解释**"
        print(f"  a = {f['a']:02X}H → {code}")
        print()
        print(f"  一句话：{alarm_text(v)}")
        return 0
    if args.cmd == "id":
        iv, ie = parse_val(args.id_byte, 8)
        if ie:
            print(f"输入有问题：{ie}")
            return 3
        f = decode_id(iv)
        print(f"ID 字节 {args.id_byte} = {iv} = 16#{iv:02X} = 2#{iv:08b} "
              f"{_hint_bare(args.id_byte)}")
        print(f"  m  = {f['m']} → {'模块存在' if f['exists'] else '模块不存在'}")
        print(f"  a  = {f['a']} → {'模拟量模块' if f['analog'] else '数字量模块'}")
        print(f"  ii = {f['ii']:02b} → {f['in_text']}")
        print(f"  qq = {f['qq']:02b} → {f['out_text']}")
        print()
        print(f"  一句话：{id_text(iv)}")
        if args.err_byte:
            ev, ee = parse_val(args.err_byte, 8)
            if ee:
                print(f"输入有问题：{ee}")
                return 3
            g = decode_err(ev)
            print()
            print(f"错误字节 {args.err_byte} = {ev} = 16#{ev:02X} = 2#{ev:08b}")
            print(f"  c = {g['c']} → {'组态/参数化错误' if g['cfg_err'] else '无错误'}")
            print(f"  d = {g['d']} → {'诊断报警' if g['diag'] else '无错误'}")
            print(f"  b = {g['b']} → {'总线访问错误' if g['bus_err'] else '无错误'}")
            print(f"  m = {g['m']} → {'缺失已组态模块' if g['missing'] else 'OK'}")
            print()
            print(f"  一句话：{err_text(ev)}")
        return 0
    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        findings, blind = check(rows, {"fw": args.fw})
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rows, findings, blind))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        if hard:
            return 1
        if blind:
            return 2
        return 0

    ap.print_help()
    return 3


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，但本包 2 是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _input_like = (OSError, UnicodeError, KeyError, IndexError)
        try:
            import csv as _csv
            _input_like += (_csv.Error,)
        except Exception:
            pass
        if isinstance(_exc, _input_like):
            print(f"[输入错] {type(_exc).__name__}: {_exc}", file=sys.stderr)
            print("给的文件读不到或格式不对，退出码 3 = 输入错；"
                  "若参数没问题就是工具的 bug，请反馈。", file=sys.stderr)
            _rc = 3
        else:
            _tb.print_exc()
            print("[内部错误] 工具自身出错，不是你的数据有问题（退出码 4）。"
                  "请把上面的 Traceback 反馈。", file=sys.stderr)
            _rc = 4
    sys.exit(_rc)
