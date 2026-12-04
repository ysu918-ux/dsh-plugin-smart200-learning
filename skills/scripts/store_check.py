#!/usr/bin/env python3
"""存储区范围核对（S7-200 SMART，离线只读）

判什么
------
一张「地址表」里的地址在这个型号、这个固件上到底存不存在：M 区够不够到
M63.7、L 区是 64 字节还是 1024 字节、AIW110 之后还有没有通道、I31.7 是不是
顶了、`DB2` 这个区在该固件上有没有、`VD24574` 这种跨到区尾之外的写法算不算
越界、`HC0` 能不能按字访问。

不判什么
--------
不读工程文件、不连设备；V 区的**总账与保持区**归 `vspace_check.py`，
这里只判单个地址在不在范围内；I/Q 的点占用与抢点归 `io_conflict_check.py`；
定时器与计数器编号的可用性归 `timer_check.py`；S 区与 SM 区的上限官方这一页
没给，落盲区不判。

四个子命令
----------
    python store_check.py map
    python store_check.py limits --cpu SR40 --fw V3.0
    python store_check.py demo > 地址表.csv
    python store_check.py check 地址表.csv --cpu SR40 --fw V3.0 [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    程序, 地址, 说明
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
# official：《数据类型》页 2026-01-30 的三张存储器范围表
# 每档：型号 → (用户程序字节, V 区字节)
FW_V2_OLD = "V2.0-2.7"
FW_V28 = "V2.8"
FW_V30 = "V3.0"
FW_V31 = "V3.1+"

PROG_V2_OLD = {
    "SR20": 12288, "ST20": 12288,
    "SR30": 18432, "ST30": 18432,
    "SR40": 24576, "ST40": 24576,
    "SR60": 30270, "ST60": 30270,
    # 紧凑型六款，官方《数据类型》页的 CR 行写「CR 一律 8 KB」：
    # CR20s / CR30s / CR40s / CR60s（无卡槽）+ CR40 / CR60（有卡槽）
    "CR20s": 12288, "CR30s": 12288, "CR40s": 12288, "CR60s": 12288,
    "CR40": 12288, "CR60": 12288,
}
PROG_V28 = {
    "SR20": 12288, "ST20": 12288,
    "SR30": 18432, "ST30": 18432,
    "SR40": 24576, "ST40": 24576,
    "SR60": 30270, "ST60": 30270,
}
PROG_V30 = {
    "SR40": 81920, "ST40": 81920,
    "SR60": 102400, "ST60": 102400,
}
VBYTES_V2_OLD = {
    "SR20": 8192, "ST20": 8192,
    "SR30": 12288, "ST30": 12288,
    "SR40": 16384, "ST40": 16384,
    "SR60": 20480, "ST60": 20480,
    "CR20s": 8192, "CR30s": 8192, "CR40s": 8192, "CR60s": 8192,
    "CR40": 8192, "CR60": 8192,
}
VBYTES_V28 = {
    "SR20": 12288, "ST20": 12288,
    "SR30": 16384, "ST30": 16384,
    "SR40": 20480, "ST40": 20480,
    "SR60": 24576, "ST60": 24576,
}
VBYTES_V30 = {
    "SR40": 81920, "ST40": 81920,
    "SR60": 102400, "ST60": 102400,
}

# 各档共用的上限
L_MAX_V2 = 63            # LB0 到 LB63，64 字节
L_MAX_V30 = 1023         # LB0 到 LB1023，1024 字节
M_BYTE_V2 = 31           # M0.0 到 M31.7
M_BYTE_V30 = 63          # M0.0 到 M63.7
IO_BYTE_MAX = 31         # I0.0 到 I31.7 / Q0.0 到 Q31.7
ANA_WORD_MAX = 110       # AIW0 到 AIW110 / AQW0 到 AQW110
AC_MAX = 3               # AC0 到 AC3（标 observed）

# 数据寻址页表 1：不同数据长度可表示的整数值范围
NUM_RANGE = {
    ("B", False): (0, 255, "16#00", "16#FF"),
    ("W", False): (0, 65535, "16#0000", "16#FFFF"),
    ("D", False): (0, 4294967295, "16#00000000", "16#FFFFFFFF"),
    ("B", True): (-128, 127, "16#80", "16#7F"),
    ("W", True): (-32768, 32767, "16#8000", "16#7FFF"),
    ("D", True): (-2147483648, 2147483647, "16#80000000", "16#7FFFFFFF"),
}
REAL_MIN = "1.175495E-38"
REAL_MAX = "3.402823E+38"

CHECK_CODES = tuple(f"MEM{i}" for i in range(9))

CODE_TITLE = {
    "MEM0": "地址认不出，或该地址编号不存在",
    "MEM1": "该型号与固件的组合不存在",
    "MEM2": "M 区地址越界",
    "MEM3": "L 区地址越界",
    "MEM4": "AI / AQ 通道越界",
    "MEM5": "I / Q 点越界",
    "MEM6": "用了 DB2 但该固件不支持",
    "MEM7": "V 区地址越界（含宽度跨尾）",
    "MEM8": "访问宽度与区不匹配",
}

SEVERITY = {c: "ERROR" for c in CHECK_CODES}

BOUNDARY = [
    "只核对地址在不在范围内，不读工程文件、不连设备、不监控程序",
    "V 区的总账与保持区归 vspace_check.py，这里只判单个地址在不在范围内",
    "I/Q 的点占用与跨功能抢点归 io_conflict_check.py",
    "定时器与计数器编号的可用性归 timer_check.py",
    "S 区与 SM 区的上限官方这一页没有给，本包不判",
    "AC0 到 AC3 这四路是 observed（页面只说累加器可读写，没给个数）",
    "G2（V3.1 起）的存储器范围官方这一页没列，本包按 V3.0 表判，并在提示里说明",
    "AI 与 AQ 在 V3.0 表里同时写了「266 字」和「AIW0 到 AIW110」，两个数对不上，"
    "本包按地址范围判，不按 266 判",
    "数字量 I/O 过程映像以八位（一个字节）递增预留，模拟量以两点递增分配——"
    "这是分配规则，不是地址上限",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "pou": ("pou", "程序", "程序名", "块名", "名称", "name"),
    "addr": ("addr", "地址", "变量", "变量地址", "address", "符号地址"),
    "note": ("note", "说明", "备注", "用途"),
}

WIDTH_BYTES = {"B": 1, "W": 2, "D": 4}

AREA_ZH = {
    "I": "数字量输入", "Q": "数字量输出", "AI": "模拟量输入",
    "AQ": "模拟量输出", "V": "变量存储区", "M": "位存储区",
    "L": "局部存储区", "S": "顺序控制继电器", "SM": "特殊存储器",
    "HC": "高速计数器", "AC": "累加器", "T": "定时器", "C": "计数器",
    "DB2": "DB2 用户存储区",
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


# 紧凑型的 s 有两层意思，别当噪声处理：
#   只有带 s 才是型号 → CR20 / CR30
#   带 s 与不带 s 是两台不同机器 → CR40 / CR40s、CR60 / CR60s
# 官方《通过软件更新固件》materialaggregation_134（2026-01-04）逐字：
#   「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、CPU CR40s 和 CPU CR60s，
#     V2.3 版本不适用于 CR40 和 CR 60 CPU」
#   「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」
CR_S_ONLY = ("CR20", "CR30")


def parse_cpu(v) -> str | None:
    """型号写法全包统一：`(ST|SR|CR)` + 两位数字，紧凑型另带可选 s。

    紧凑型是**六个**型号，s 在两组上的意义不一样（官方《通过软件更新固件》
    materialaggregation_134 逐字：「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、
    CPU CR40s 和 CPU CR60s，V2.3 版本不适用于 CR40 和 CR 60 CPU」；
    「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」）：

    - `CR20s` / `CR30s`：**s 是名字的一部分**，`CR20` / `CR30` 不是型号。
    - `CR40` / `CR40s`、`CR60` / `CR60s`：**两台不同的机器**。CR40/CR60 有
      卡槽、固件只到 V2.2；CR40s/CR60s 没有卡槽，只能软件 + RS485。差一个 s，
      更新方式正好相反——所以 s 不能归一掉，也不能当成噪声吞掉。
    - `ST` / `SR` 不带 s，`ST40s` / `SR24s` 不是型号。

    以前这里两种错法都出现过：吞掉 s（`CR40s` 被当成 `CR40` 给答案）和
    一律要求带 s（`CR40s` 被判「认不出」）。两种都是拿命名当噪声。
    """
    s = _s(v).upper().replace(" ", "").replace("-", "")
    if not s:
        return None
    m = re.fullmatch(r"(ST|SR|CR)(\d{2})(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in CR_S_ONLY and not suf:
            return None          # CR20 / CR30 不是型号
        return key + ("s" if suf else "")
    if suf:
        return None              # ST40s / SR24s 不是型号
    return key

def parse_fw(v) -> str | None:
    """返回 FW_V2_OLD / FW_V28 / FW_V30 / FW_V31。"""
    s = _s(v).upper().replace(" ", "")
    m = re.fullmatch(r"V?(\d)(?:\.(\d+))*", s)
    if not m:
        return None
    major = int(m.group(1))
    minor = m.group(2)
    if major == 2:
        if minor is None:
            return None
        return FW_V28 if int(minor) >= 8 else FW_V2_OLD
    if major == 3:
        if minor is None:
            return FW_V30
        return FW_V30 if int(minor) == 0 else FW_V31
    return None


def parse_addr(v) -> dict | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(DB2|SM|AI|AQ|HC|AC|V|M|L|S|I|Q|T|C)([BWD])?(\d+)(?:\.([0-7]))?",
                     s)
    if not m:
        return None
    area, width, num, bit = m.group(1), m.group(2), m.group(3), m.group(4)
    return {"area": area, "width": width, "num": int(num),
            "bit": int(bit) if bit is not None else None, "raw": s}


def effective_width(a: dict) -> str | None:
    """按区归一化访问宽度：B / W / D；纯位访问给 None。"""
    if a["bit"] is not None:
        return None
    if a["area"] in ("AI", "AQ", "T", "C"):
        return "W"
    if a["area"] == "HC":
        return "D"
    return a["width"] or "B"


def width_ok(a: dict) -> bool:
    """该区允不允许写这个宽度。"""
    if a["bit"] is not None:
        return a["area"] in ("I", "Q", "V", "M", "L", "S", "SM")
    w = a["width"]
    if w is None:
        return True
    if a["area"] in ("AI", "AQ"):
        return w == "W"          # 模拟量只有字地址
    if a["area"] == "HC":
        return w == "D"          # 官方：仅可作为双字来寻址
    return True


def limits_for(cpu: str, fw: str) -> dict | None:
    """该型号该固件的全部上限；组合不存在给 None。"""
    if fw == FW_V2_OLD:
        if cpu not in PROG_V2_OLD:
            return None
        prog, v = PROG_V2_OLD[cpu], VBYTES_V2_OLD[cpu]
        lmax, mmax, db2 = L_MAX_V2, M_BYTE_V2, False
    elif fw == FW_V28:
        if cpu not in PROG_V28:
            return None
        prog, v = PROG_V28[cpu], VBYTES_V28[cpu]
        lmax, mmax, db2 = L_MAX_V2, M_BYTE_V2, False
    else:
        if cpu not in PROG_V30:
            return None
        prog, v = PROG_V30[cpu], VBYTES_V30[cpu]
        lmax, mmax, db2 = L_MAX_V30, M_BYTE_V30, True
    return {
        "prog": prog, "v": v, "l_max": lmax, "m_max": mmax,
        "io_max": IO_BYTE_MAX, "ana_max": ANA_WORD_MAX, "db2": db2,
    }


def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            return [], f"读不出编码（试过 UTF-8 和 GBK）：{path}"

    rd = csv.DictReader(raw.splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    if "addr" not in mapping.values():
        return [], ("表头里至少要有「地址」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "pou": _s(g.get("pou")),
            "addr_raw": _s(g.get("addr")),
            "addr": parse_addr(g.get("addr")),
            "note": _s(g.get("note")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def _label(r: dict) -> str:
    head = r["pou"] or f"第 {r['line']} 行"
    if r["addr_raw"]:
        return f"{head} {r['addr_raw']}"
    return head


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


# ---------------------------------------------------------------- 检查
def check(rows: list[dict], cpu: str | None = None,
          fw: str | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    lim = None
    if cpu and fw:
        lim = limits_for(cpu, fw)

    for r in rows:
        a = r["addr"]
        if a is None:
            _add(findings, "MEM0", f"第 {r['line']} 行",
                 f"认不出地址「{r['addr_raw']}」——给 VW100 / M0.0 / AIW16 这种写法")
            continue

        if not width_ok(a):
            _add(findings, "MEM8", _label(r),
                 f"{AREA_ZH.get(a['area'], a['area'])} 不能按 {a['width']} 访问——"
                 f"官方：高速计数器的当前值「仅可作为双字（32 位）来寻址」，"
                 f"AI / AQ 只有字地址")
            continue

        if lim is None:
            continue

        area = a["area"]
        if area == "M":
            if a["num"] > lim["m_max"]:
                _add(findings, "MEM2", _label(r),
                     f"M{a['num']} 越界——该固件的 M 区是 M0.0 到 M{lim['m_max']}.7")
        elif area == "L":
            if a["num"] > lim["l_max"]:
                _add(findings, "MEM3", _label(r),
                     f"LB{a['num']} 越界——该固件的 L 区是 LB0 到 LB{lim['l_max']}"
                     f"（{lim['l_max'] + 1} 字节）")
        elif area in ("AI", "AQ"):
            if a["num"] > lim["ana_max"]:
                _add(findings, "MEM4", _label(r),
                     f"{area}W{a['num']} 越界——官方给的范围是 "
                     f"{area}W0 到 {area}W{lim['ana_max']}")
        elif area in ("I", "Q"):
            if a["num"] > lim["io_max"]:
                _add(findings, "MEM5", _label(r),
                     f"{area}{a['num']}.{a['bit'] if a['bit'] is not None else 0} 越界——"
                     f"过程映像区是 {area}0.0 到 {area}{lim['io_max']}.7")
        elif area == "DB2":
            if not lim["db2"]:
                _add(findings, "MEM6", _label(r),
                     "用了 DB2 区——官方注明「DB2 区域仅 3.0 或以上版本 PLC 支持」")
        elif area == "V":
            w = WIDTH_BYTES.get(effective_width(a) or "B", 1)
            end = a["num"] + w - 1
            if end > lim["v"] - 1:
                _add(findings, "MEM7", _label(r),
                     f"V 区越界——该型号该固件的 V 区是 VB0 到 VB{lim['v'] - 1}，"
                     f"按 {effective_width(a)} 访问要从 VB{a['num']} 占到 VB{end}")
        elif area == "AC":
            if a["num"] > AC_MAX:
                _add(findings, "MEM0", _label(r),
                     f"AC{a['num']} 不存在——累加器只有 AC0 到 AC{AC_MAX}")

    # ---- 型号与固件的组合 ------------------------------------------------ #
    if cpu and fw and lim is None:
        if fw == FW_V30:
            _add(findings, "MEM1", "整个型号",
                 f"{cpu} 在 {fw} 上不存在——官方 V3.0 的存储器范围表只列了 "
                 f"SR40 / ST40 与 SR60 / ST60")
        elif fw == FW_V28:
            _add(findings, "MEM1", "整个型号",
                 f"{cpu} 在 {fw} 上不存在——官方 V2.8 的存储器范围表只列了 "
                 f"SR20 / ST20、SR30 / ST30、SR40 / ST40、SR60 / ST60，"
                 f"没有 CR 系列")
        else:
            _add(findings, "MEM1", "整个型号",
                 f"{cpu} 在 {fw} 上不存在——官方 V2.0~V2.7 的表里没有这个型号")

    # ---- 盲区 ------------------------------------------------------------ #
    if cpu is None or fw is None:
        blind.append("没给 --cpu 与 --fw（或认不出）——范围那几条全跳过")
    elif fw == FW_V31:
        blind.append("G2（V3.1 起）的存储器范围官方这一页没列，按 V3.0 表判")
    if any(r["addr"] and r["addr"]["area"] in ("S", "SM") for r in rows):
        blind.append("表里有 S 区或 SM 区地址——这两区的上限官方这一页没给，不判")
    if lim is not None and lim["db2"] is False:
        pass

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["code"], f["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict],
           cpu: str | None, fw: str | None) -> str:
    head = f"存储区范围核对 —— {len(rows)} 行"
    if cpu or fw:
        head += f"（CPU {cpu or '-'} / 固件 {fw or '-'}）"
    lines = [head, "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        who = r["pou"] or f"第 {r['line']} 行"
        tail = _pad(r["addr_raw"] or "?", 12)
        if r["addr"]:
            tail += _pad(AREA_ZH.get(r["addr"]["area"], r["addr"]["area"]), 18)
            w = effective_width(r["addr"])
            tail += _pad("位" if w is None else f"{w}", 4)
        if r["note"]:
            tail += r["note"]
        lines.append(f"  {_pad(who, 16)}{tail.rstrip()}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 16)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_limits(cpu: str | None, fw: str | None) -> str:
    L = ["存储区上限", "=" * 56, ""]
    c = parse_cpu(cpu or "")
    f = parse_fw(fw or "")
    if c is None:
        L.append("  认不出 CPU 型号——给 --cpu SR40 这种（SR / ST / CR 加两位数字）")
        return "\n".join(L)
    if f is None:
        L.append("  认不出固件档——给 --fw V2.5 / V2.8 / V3.0（本包分三档）")
        return "\n".join(L)
    lim = limits_for(c, f)
    if lim is None:
        L.append(f"  {c} 在 {f} 上不存在——这一档的官方表里没有这个型号。")
        L.append("")
        L.append("  V2.0~V2.7：SR20/ST20、SR30/ST30、SR40/ST40、SR60/ST60、CR 系列")
        L.append("  V2.8     ：SR20/ST20、SR30/ST30、SR40/ST40、SR60/ST60")
        L.append("  V3.0     ：SR40/ST40、SR60/ST60")
        return "\n".join(L)

    L.append(f"  CPU {c} / 固件 {f}")
    L.append("")
    L.append(f"  用户程序大小      {lim['prog']} 字节")
    L.append(f"  用户数据（V 区）  VB0 到 VB{lim['v'] - 1}（{lim['v']} 字节）")
    L.append(f"  局部存储器（L）   LB0 到 LB{lim['l_max']}（{lim['l_max'] + 1} 字节）")
    L.append(f"  位存储器（M）     M0.0 到 M{lim['m_max']}.7")
    L.append(f"  过程映像 I / Q    I0.0 到 I{lim['io_max']}.7、Q0.0 到 Q{lim['io_max']}.7")
    L.append(f"  模拟量 AI / AQ    AIW0 到 AIW{lim['ana_max']}、AQW0 到 AQW{lim['ana_max']}")
    L.append(f"  DB2 区            {'支持' if lim['db2'] else '不支持（仅 3.0 或以上版本支持）'}")
    L.append("")
    if f == FW_V31:
        L.append("  注意：G2（V3.1 起）的存储器范围官方这一页没列，上面是按 V3.0 表给的。")
    return "\n".join(L)


def render_map() -> str:
    L = ["存储区范围与数据宽度速查（S7-200 SMART，官方页 2026-01-30 / 2024-01-10）",
         "=" * 56, ""]
    L.append("三张存储器范围表（官方逐代列，不能跨代搬）：")
    L.append("")
    L.append("  档位          V 区（SR20/30/40/60）           L 区        M 区")
    L.append(f"  V2.0~2.7      8 / 12 / 16 / 20 KB（CR 一律 8）  LB0~LB{L_MAX_V2}    "
             f"M0.0~M{M_BYTE_V2}.7")
    L.append(f"  V2.8          12 / 16 / 20 / 24 KB             LB0~LB{L_MAX_V2}    "
             f"M0.0~M{M_BYTE_V2}.7")
    L.append(f"  V3.0          80 KB（40 点）/ 100 KB（60 点）  LB0~LB{L_MAX_V30}  "
             f"M0.0~M{M_BYTE_V30}.7")
    L.append("")
    L.append("  过程映像 I / Q 三档都是 I0.0 到 I31.7、Q0.0 到 Q31.7")
    L.append(f"  模拟量三档都是 AIW0 到 AIW{ANA_WORD_MAX}、AQW0 到 AQW{ANA_WORD_MAX}")
    L.append("  DB2 区只有 3.0 或以上版本才有")
    L.append("")
    L.append("两代之间最大的两个变化：")
    L.append(f"  · L 区从 {L_MAX_V2 + 1} 字节变成 {L_MAX_V30 + 1} 字节")
    L.append(f"  · M 区从 M0.0~M{M_BYTE_V2}.7 变成 M0.0~M{M_BYTE_V30}.7")
    L.append("")
    L.append("数据长度能表示的范围（官方表）：")
    for w, name in (("B", "字节"), ("W", "字"), ("D", "双字")):
        u = NUM_RANGE[(w, False)]
        s = NUM_RANGE[(w, True)]
        L.append(f"  {_pad(name, 5)}无符号  {u[0]} ~ {u[1]}（{u[2]} ~ {u[3]}）")
        L.append(f"       有符号  {s[0]} ~ {s[1]}（{s[2]} ~ {s[3]}）")
    L.append(f"  实数  IEEE 32 位  +{REAL_MIN} ~ +{REAL_MAX}（正数）")
    L.append(f"                    -{REAL_MIN} ~ -{REAL_MAX}（负数）")
    L.append("")
    L.append("多字节组合寻址的规矩：")
    L.append("  · VW100 包括 VB100 与 VB101；VD100 包括 VW100 与 VW102")
    L.append("  · 遵循「高地址，低字节」——低字节放低地址")
    L.append("")
    L.append("分配规则（不是地址上限）：")
    L.append("  · 数字量 I/O 过程映像总以八位（一个字节）递增预留")
    L.append("  · 模拟量 I/O 点总以两点递增分配")
    L.append("  · 模块没给出的位不能分给后面的模块；输入模块那些位每个周期被清零")
    L.append("")
    L.append("本包不判的两件事：")
    L.append("  · S 区与 SM 区的上限——官方这一页没给")
    L.append("  · G2（V3.1 起）的存储器范围——官方这一页没列")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["程序", "地址", "说明"]

_DEMO_ROWS = [
    ["主程序", "X0.0", "MEM0 地址认不出"],
    ["主程序", "M40.0", "MEM2 V2 的 M 区只到 M31.7"],
    ["主程序", "LB100", "MEM3 V2 的 L 区只到 LB63"],
    ["主程序", "AIW120", "MEM4 模拟量只到 AIW110"],
    ["主程序", "I32.0", "MEM5 过程映像只到 I31.7"],
    ["主程序", "M0.8", "MEM0 位号只到 7"],
    ["主程序", "DB2W0", "MEM6 用了 DB2 但该固件不支持"],
    ["主程序", "VD24574", "MEM7 双字跨到区尾之外"],
    ["主程序", "HCW0", "MEM8 HC 只能按双字访问"],
]


def _csv() -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(_DEMO_COLS)
    for r in _DEMO_ROWS:
        wr.writerow(r)
    return buf.getvalue()


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="存储区范围核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例地址表 CSV")
    sub.add_parser("map", help="打印三张存储器范围表与数据长度范围")

    li = sub.add_parser("limits", help="查某型号某固件的全部上限")
    li.add_argument("--cpu", default="", help="CPU 型号，如 SR40")
    li.add_argument("--fw", default="", help="固件版本，如 V3.0")

    k = sub.add_parser("check", help="核对地址表 CSV")
    k.add_argument("path", help="地址表 CSV")
    k.add_argument("--cpu", default="", help="CPU 型号，如 SR40")
    k.add_argument("--fw", default="", help="固件版本，如 V2.8")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "limits":
        print(render_limits(args.cpu, args.fw))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    cpu = parse_cpu(args.cpu) if args.cpu else None
    fw = parse_fw(args.fw) if args.fw else None

    findings, blind = check(rows, cpu, fw)

    if args.json:
        print(json.dumps({
            "rows": rows, "cpu": cpu, "fw": fw,
            "findings": findings, "blind": blind,
            "boundary": BOUNDARY, "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows, cpu, fw))
        if args.map:
            print()
            print(render_map())

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    return 2 if blind else 0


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
