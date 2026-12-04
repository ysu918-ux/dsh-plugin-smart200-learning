#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""uss_check.py —— S7-200 SMART USS 指令库调用表核对（纯离线）。

官方来源（西门子 S7-200 SMART 下载中心常见问题大全，2024-01-12 版）：
    USS 初始化指令      .../communication/serial_port/USS/uss_lib/uss_init.html
    USS 驱动装置控制指令 .../communication/serial_port/USS/uss_lib/uss_ctrl.html
    USS 参数读写指令     .../communication/serial_port/USS/uss_lib/uss_para_rw.html
    USS 常见问题         .../communication/serial_port/USS/FAQ.html
文中「官方」均指这四页。

USS 与包里其它通信工具的分工：
    Modbus RTU    —— 开放协议，任何厂家都行，主从两个库、两个字节数
    Modbus TCP    —— 以太网，客户端 638 / 服务器 445
    自由口        —— 自己拼帧，XMT/RCV
    USS           —— 西门子**专有**协议，只对自家驱动，库 402 字节
本工具只核 USS 这一条，且**只核调用表**：不读工程、不连设备、不发一帧报文。

子命令：
    map     官方硬数据 + 8 条指令 + 6 种参数读写功能块 + 错误码 + US 系列
    active  由站号列表算 Active 双字，或由 Active 反解站号
    demo    打印示例调用表 CSV
    check   核对调用表 CSV

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）
        / 3 输入错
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
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 官方硬数字
LIB_USS_BYTES = 402        # 官方原文：「USS 指令库需要大概 402 个字节的 V 存储区」
DB_BYTES = 16              # 官方原文：「读写指令需要一个 16 字节的数据缓冲区」
DRIVE_MIN, DRIVE_MAX = 0, 31   # 官方：Active 是 32 位双字，位号即站地址
MAX_DIST_M = 50            # 官方 FAQ：通信端口非隔离型，通信距离最长 50 m
BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)   # 官方 8 档
PORTS = (0, 1)             # 官方：0 = CPU 集成 RS485，1 = CM 01 信号板

# 官方 FAQ 原话的支持列表：MicroMaster 3 / MicroMaster 4 / Sinamics G110 /
# Sinamics G120 / Sinamics S110 / Sinamics V20
SUPPORTED = ("MM3", "MM4", "G110", "G120", "S110", "V20")

# 官方 USS_CTRL 的 Type 参数只给了两个值；G120 与 S110 官方没给 Type 值
TYPE_OF = {"MM3": 0, "MM4": 1, "G110": 1, "V20": 1}
TYPE_UNKNOWN = ("G120", "S110")

INSTR = {
    "USS_INIT": "初始化 USS 通信，执行一个周期即可",
    "USS_CTRL": "控制一台驱动装置的运行（PZD 数据）",
    "USS_RPM_W": "读无符号字参数（U16）",
    "USS_RPM_D": "读无符号双字参数（U32）",
    "USS_RPM_R": "读实数参数（Float）",
    "USS_WPM_W": "写无符号字参数（U16）",
    "USS_WPM_D": "写无符号双字参数（U32）",
    "USS_WPM_R": "写实数参数（Float）",
}
PARAM_RW = frozenset(k for k in INSTR if k.startswith(("USS_RPM", "USS_WPM")))

# 官方错误码表（0~22）。这一份来自 S7-200 系统手册与西门子技术论坛答复，
# SMART 页面只官方确认了 8# 这一条，所以整张表标 observed。
ERR_CODES = [
    (0, "无错"),
    (1, "驱动器不应答"),
    (2, "检测到来自驱动器的应答中检验和错误"),
    (3, "检测到来自驱动器的应答中校验错误"),
    (4, "来自用户程序的干扰造成错误"),
    (5, "尝试非法命令"),
    (6, "提供非法驱动器地址"),
    (7, "未为 USS 协议设置通讯端口"),
    (8, "通讯端口正在忙于处理指令"),
    (9, "驱动器速度输入超出范围"),
    (10, "驱动器应答长度不正确"),
    (11, "驱动器应答第一个字符不正确"),
    (12, "驱动器应答中的字符长度不受 USS 指令支持"),
    (13, "错误的驱动器应答"),
    (14, "提供的 DB_Ptr 地址不正确"),
    (15, "提供的参数号不正确"),
    (16, "选择了无效协议"),
    (17, "USS 激活，不允许改动"),
    (18, "指定了非法波特率"),
    (19, "无通讯：驱动器未设为激活"),
    (20, "驱动器应答中的参数或数值不正确或包含错误代码"),
    (21, "返回一个双字数值，而不是请求的字数值"),
    (22, "返回一个字数值，而不是请求的双字数值"),
]

CHECK_CODES = ("US0", "US1", "US2", "US3", "US4", "US5", "US6", "US7",
               "US8", "US9", "US10", "US11", "US12", "US13", "US14",
               "US15", "US16")

CODE_TITLE = {
    "US0": "指令名认不出",
    "US1": "库存储区不足 402 字节",
    "US2": "库存储区与程序占用重叠",
    "US3": "多条参数读写功能块同时有效",
    "US4": "两条参数读写的缓冲区重叠",
    "US5": "参数读写缓冲区落在库存储区内",
    "US6": "同一站号有多条 USS_CTRL",
    "US7": "站号没在 Active 位图里激活",
    "US8": "两个端口同时做 USS",
    "US9": "波特率不在官方 8 档里",
    "US10": "站号超出 0~31",
    "US11": "Type 与驱动系列不匹配",
    "US12": "驱动不在官方支持列表",
    "US13": "USS_INIT 不是单周期调用",
    "US14": "USS_CTRL 的 EN 不是 SM0.0",
    "US15": "通信距离超过 50 m",
    "US16": "没做等电位连接",
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "name": ("name", "名称", "调用点", "程序段", "说明"),
    "instr": ("instr", "指令", "指令名", "功能块"),
    "drive": ("drive", "站号", "从站地址", "驱动地址"),
    "port": ("port", "端口", "通讯口", "通信口"),
    "baud": ("baud", "波特率", "速率"),
    "family": ("family", "驱动系列", "驱动型号", "变频器型号", "变频器"),
    "type": ("type", "类型", "type参数"),
    "active": ("active", "active值", "激活表", "从站激活表"),
    "mode": ("mode", "模式", "uss模式"),
    "lib_vb": ("lib_vb", "库存储区", "库区", "库区起始"),
    "lib_size": ("lib_size", "库区长度", "库字节数", "库区大小"),
    "db_ptr": ("db_ptr", "缓冲区", "数据缓冲区", "dbptr"),
    "en": ("en", "en条件", "调用条件", "使能条件", "触发条件"),
    "in_isr": ("in_isr", "在中断", "是否在中断", "中断里"),
    "param": ("param", "参数号", "param号"),
    "index": ("index", "下标", "index值"),
    "dist_m": ("dist_m", "通信距离", "距离", "距离m"),
    "equipot": ("equipot", "等电位", "等电位连接"),
}

_FAMILY_ALIAS = {
    "MM3": "MM3", "MM310": "MM3",
    "MM420": "MM4", "MM430": "MM4", "MM440": "MM4", "MM4": "MM4",
    "G110": "G110", "G120": "G120", "S110": "S110", "V20": "V20", "V90": "V90",
}

# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if s.startswith("16#"):
        try:
            return int(s[3:], 16)
        except ValueError:
            return None
    if s.startswith("0X"):
        try:
            return int(s[2:], 16)
        except ValueError:
            return None
    m = re.fullmatch(r"[+-]?\d+", s)
    if m:
        return int(s)
    return None


def parse_dword(v) -> int | None:
    n = parse_int(v)
    if n is None or n < 0 or n > 0xFFFFFFFF:
        return None
    return n


def parse_bool(v) -> bool | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    if s in ("是", "有", "YES", "Y", "TRUE", "T", "1", "做了", "接好", "开", "√"):
        return True
    if s in ("否", "无", "NO", "N", "FALSE", "F", "0", "没做", "没接", "关", "×", "-"):
        return False
    return None


def parse_ptr(v) -> tuple[int | None, bool]:
    """返回 (V 偏移, 是否带 &)。USS 的 DB_Ptr 只落在 V 区。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None, False
    amp = s.startswith("&")
    if amp:
        s = s[1:]
    m = re.fullmatch(r"V?[BWD]?(\d+)", s)
    if not m:
        return None, amp
    return int(m.group(1)), amp


def parse_vb(v) -> int | None:
    """库存储区常写成 VB2000 / VW2000 / 2000，都认。"""
    s = _s(v).upper().replace(" ", "").lstrip("&")
    if not s:
        return None
    m = re.fullmatch(r"V?[BWD]?(\d+)", s)
    if not m:
        return None
    return int(m.group(1))


def parse_en(v) -> str:
    """把 EN 条件归一成 always / pulse / interlock / unknown。"""
    s = _s(v).lower().replace(" ", "")
    if not s:
        return "unknown"
    for tok in ("轮询", "互锁", "done", "完成位", "上一块"):
        if tok in s:
            return "interlock"
    for tok in ("沿", "脉冲", "sm0.1", "单周期", "一个周期", "一周"):
        if tok in s:
            return "pulse"
    for tok in ("常on", "sm0.0", "常通", "常闭合", "一直接通", "始终", "常1"):
        if tok in s:
            return "always"
    if s in ("1", "on", "true"):
        return "always"
    return "unknown"


def norm_family(v) -> str | None:
    s = _s(v).upper().replace(" ", "").replace("-", "").replace("_", "")
    if not s:
        return None
    if s in _FAMILY_ALIAS:
        return _FAMILY_ALIAS[s]
    if s.startswith("SINAMICS"):
        rest = s[len("SINAMICS"):]
        if rest in _FAMILY_ALIAS:
            return _FAMILY_ALIAS[rest]
        return "OTHER"
    if s.startswith("MM"):
        return "MM?"
    return "OTHER"


def parse_used(text: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for part in re.split(r"[,;；，]", text or ""):
        p = part.strip().upper().replace(" ", "")
        if not p:
            continue
        m = re.fullmatch(r"V?[BWD]?(\d+)\s*[-~到]\s*V?[BWD]?(\d+)", p)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.append((min(a, b), max(a, b)))
        elif re.fullmatch(r"V?[BWD]?(\d+)", p):
            v = int(re.sub(r"[^\d]", "", p))
            out.append((v, v))
    return out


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
    if "instr" not in mapping.values():
        return [], ("表头里至少要有「指令」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        db_off, db_amp = parse_ptr(g.get("db_ptr"))
        raw_instr = _s(g.get("instr")).upper().replace(" ", "").replace("-", "_")
        rows.append({
            "line": i,
            "name": _s(g.get("name")),
            "instr": raw_instr,
            "instr_raw": _s(g.get("instr")),
            "drive": parse_int(g.get("drive")),
            "drive_raw": _s(g.get("drive")),
            "port": parse_int(g.get("port")),
            "port_raw": _s(g.get("port")),
            "baud": parse_int(g.get("baud")),
            "baud_raw": _s(g.get("baud")),
            "family": norm_family(g.get("family")),
            "family_raw": _s(g.get("family")),
            "type": parse_int(g.get("type")),
            "type_raw": _s(g.get("type")),
            "active": parse_dword(g.get("active")),
            "active_raw": _s(g.get("active")),
            "mode": parse_int(g.get("mode")),
            "lib_vb": parse_vb(g.get("lib_vb")),
            "lib_size": parse_int(g.get("lib_size")),
            "db_ptr": db_off,
            "db_amp": db_amp,
            "db_raw": _s(g.get("db_ptr")),
            "en": parse_en(g.get("en")),
            "en_raw": _s(g.get("en")),
            "in_isr": parse_bool(g.get("in_isr")),
            "param": parse_int(g.get("param")),
            "index": parse_int(g.get("index")),
            "dist_m": parse_int(g.get("dist_m")),
            "equipot": parse_bool(g.get("equipot")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


def bits_of(v: int) -> list[int]:
    return [b for b in range(32) if (v >> b) & 1]


def _label(r: dict) -> str:
    return r["name"] or f"第 {r['line']} 行"


def _add(findings: list, code: str, sev: str, where: str, text: str) -> None:
    findings.append({"code": code, "severity": sev, "where": where, "text": text})


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


# ---------------------------------------------------------------- 检查
def check(rows: list[dict], v_size: int | None = None,
          used: list[tuple[int, int]] | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []
    used = used or []
    seen: set[tuple] = set()

    # ---- US0：认不出的东西 ---------------------------------------------- #
    for r in rows:
        w = _label(r)
        if r["instr"] not in INSTR:
            hint = ""
            if r["instr"] in ("USS_RPM", "USS_WPM"):
                hint = ("——官方有 6 种参数读写功能块，后缀 _W/_D/_R 是数据类型，"
                        "不能省（_W 无符号字、_D 无符号双字、_R 实数）")
            elif r["instr"].endswith("_X"):
                hint = ("——_X 是官方统称，实际指令要落到 _W/_D/_R 上")
            _add(findings, "US0", "ERROR", w,
                 f"指令「{r['instr_raw']}」认不出{hint or '——官方 USS 库只有 '
                 'USS_INIT / USS_CTRL / USS_RPM_W,D,R / USS_WPM_W,D,R 八条'}")
        if r["db_raw"] and r["db_ptr"] is None:
            _add(findings, "US0", "ERROR", w,
                 f"缓冲区「{r['db_raw']}」解析不出地址——官方写法是 "
                 "&VB100 这种间接寻址形式")

    # ---- US1 / US2：库存储区 -------------------------------------------- #
    for r in rows:
        l0 = r["lib_vb"]
        w = _label(r)
        if l0 is None:
            continue
        if r["lib_size"] is not None and r["lib_size"] < LIB_USS_BYTES:
            key = ("lib_size", l0)
            if key not in seen:
                seen.add(key)
                _add(findings, "US1", "ERROR", w,
                     f"库区从 VB{l0} 起只留了 {r['lib_size']} 字节——官方原文"
                     f"「USS 指令库需要大概 {LIB_USS_BYTES} 个字节的 V 存储区」，"
                     "少了编译就过不去")
        if v_size is not None and l0 + LIB_USS_BYTES - 1 >= v_size:
            key = ("lib_over", l0)
            if key not in seen:
                seen.add(key)
                _add(findings, "US1", "ERROR", w,
                     f"库区 VB{l0}~VB{l0 + LIB_USS_BYTES - 1} 超出 V 区末尾"
                     f"（{v_size} 字节，末地址 VB{v_size - 1}）")
        for (a, b) in used:
            if _overlap((l0, l0 + LIB_USS_BYTES - 1), (a, b)):
                key = ("lib_used", l0, a, b)
                if key not in seen:
                    seen.add(key)
                    _add(findings, "US2", "ERROR", w,
                         f"库区 VB{l0}~VB{l0 + LIB_USS_BYTES - 1} 压住了程序占用"
                         f"的 VB{a}~VB{b}——官方原文「分配给库指令的数据区绝对不能"
                         "与其他程序使用的数据区有任何重叠。否则会造成出错」")

    # ---- US3：多条参数读写同时有效 -------------------------------------- #
    rw = [r for r in rows if r["instr"] in PARAM_RW]
    hot = [r for r in rw if r["en"] in ("always", "unknown")]
    if len(hot) >= 2:
        names = "、".join(_label(r) for r in hot)
        _add(findings, "US3", "ERROR", _label(hot[0]),
             f"{len(hot)} 条参数读写功能块的 EN 同时有效（{names}）——官方原文"
             "「在任一时刻 USS 主站内只能有一个参数读写功能块有效，否则会出错」，"
             "现场表现就是除第一条外全报 8# （通讯端口正在忙于处理指令）")
    elif len(hot) == 1 and len(rw) >= 2:
        _add(findings, "US3", "WARN", _label(hot[0]),
             f"「{_label(hot[0])}」的 EN 常通，另外 {len(rw) - 1} 条靠触发——"
             "官方要求「必须进行读写指令之间的轮替处理」，"
             "只靠各自脉冲不串 Done 仍会撞 8#")

    # ---- US4：缓冲区两两重叠 -------------------------------------------- #
    ptrs = [r for r in rw if r["db_ptr"] is not None]
    for i in range(len(ptrs)):
        for j in range(i + 1, len(ptrs)):
            a, b = ptrs[i], ptrs[j]
            wa = (a["db_ptr"], a["db_ptr"] + DB_BYTES - 1)
            wb = (b["db_ptr"], b["db_ptr"] + DB_BYTES - 1)
            if _overlap(wa, wb):
                key = ("db", min(wa[0], wb[0]), max(wa[0], wb[0]))
                if key in seen:
                    continue
                seen.add(key)
                _add(findings, "US4", "ERROR", _label(a),
                     f"缓冲区 VB{wa[0]}~VB{wa[1]} 与「{_label(b)}」的 "
                     f"VB{wb[0]}~VB{wb[1]} 重叠——官方原文「此数据缓冲区与库存储区"
                     f"不同，是每个指令（功能块）各自独立需要的」，每条要 {DB_BYTES} "
                     "字节，各指令之间不能冲突")

    # ---- US5：缓冲区落在库区里 ------------------------------------------ #
    for r in rw:
        if r["db_ptr"] is None or r["lib_vb"] is None:
            continue
        lib = (r["lib_vb"], r["lib_vb"] + LIB_USS_BYTES - 1)
        buf = (r["db_ptr"], r["db_ptr"] + DB_BYTES - 1)
        if _overlap(lib, buf):
            key = ("db_in_lib", r["db_ptr"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US5", "ERROR", _label(r),
                 f"缓冲区 VB{buf[0]}~VB{buf[1]} 落在库区 VB{lib[0]}~VB{lib[1]} "
                 "之内——官方原文「此数据缓冲区与『库存储区』不同」")

    # ---- US6：同站号多条 USS_CTRL --------------------------------------- #
    by_drive: dict[int, list[dict]] = {}
    for r in rows:
        if r["instr"] == "USS_CTRL" and r["drive"] is not None:
            by_drive.setdefault(r["drive"], []).append(r)
    for d, lst in sorted(by_drive.items()):
        if len(lst) >= 2:
            key = ("ctrl", d)
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US6", "ERROR", _label(lst[0]),
                 f"站号 {d} 有 {len(lst)} 条 USS_CTRL（"
                 f"{'、'.join(_label(x) for x in lst)}）——官方原文「每一个 USS "
                 "从站只能使用一条 USS_CTRL 指令」「只能调用一次」")

    # ---- US7：站号没在 Active 里激活 ------------------------------------ #
    inits = [r for r in rows if r["instr"] == "USS_INIT"]
    actives = [r["active"] for r in inits if r["active"] is not None]
    if actives:
        act = actives[0]
        live = set(bits_of(act))
        need: dict[int, dict] = {}
        for r in rows:
            if r["instr"] in PARAM_RW or r["instr"] == "USS_CTRL":
                if r["drive"] is not None:
                    need.setdefault(r["drive"], r)
        for d in sorted(need):
            if d not in live:
                key = ("act", d)
                if key in seen:
                    continue
                seen.add(key)
                _add(findings, "US7", "ERROR", _label(need[d]),
                     f"站号 {d} 没在 Active={act:#010x} 里激活（激活的是 "
                     f"{sorted(live) or '无'}）——官方原文「从站必须先在初始化时"
                     "激活才能进行控制」，未激活时报 19# （无通讯：驱动器未设为激活）")
    elif inits:
        blind.append("有 USS_INIT 行但 Active 值没填或解析不出——站号激活状态"
                     "判不了（US7）")
    else:
        blind.append("表里没有 USS_INIT 行——Active 激活表判不了，"
                     "US7 整条跳过")

    # ---- US8：两个端口同时 USS ------------------------------------------ #
    ports: dict[int, dict] = {}
    for r in rows:
        if r["instr"] in INSTR and r["port"] is not None:
            ports.setdefault(r["port"], r)
    if len(ports) >= 2:
        _add(findings, "US8", "ERROR", _label(list(ports.values())[0]),
             "端口 " + " 与 ".join(str(p) for p in sorted(ports)) +
             " 都在做 USS——官方原文「S7-200 SMART CPU 两个通信端口不能同时进行 "
             "USS 通信，端口 0 与端口 1 在同一时刻只能有一个端口用于 USS 通信」")

    # ---- US9：波特率 ---------------------------------------------------- #
    for r in rows:
        if r["baud"] is None:
            continue
        if r["baud"] not in BAUDS:
            key = ("baud", r["baud"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US9", "ERROR", _label(r),
                 f"波特率 {r['baud']} 不在官方 8 档里（"
                 + " / ".join(str(b) for b in BAUDS) + "）")

    # ---- US10：站号范围 ------------------------------------------------- #
    for r in rows:
        if r["drive"] is None:
            continue
        if not (DRIVE_MIN <= r["drive"] <= DRIVE_MAX):
            key = ("drive", r["drive"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US10", "ERROR", _label(r),
                 f"站号 {r['drive']} 超出 0~{DRIVE_MAX}——官方 Active 只有一个 "
                 "32 位双字，位号 0~31 就是站地址，第 32 号起没有位可放")

    # ---- US11：Type 与系列 ---------------------------------------------- #
    for r in rows:
        if r["instr"] != "USS_CTRL":
            continue
        fam = r["family"]
        if fam in TYPE_UNKNOWN:
            continue
        if fam in TYPE_OF and r["type"] is not None and r["type"] != TYPE_OF[fam]:
            key = ("type", fam, r["type"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US11", "ERROR", _label(r),
                 f"{fam} 的 Type 应该是 {TYPE_OF[fam]}，填的是 {r['type']}——"
                 "官方只有两个值：0 = MM3 系列或更早，1 = MM4 系列、"
                 "SINAMICS G110、SINAMICS V20")

    # ---- US12：驱动支持列表 --------------------------------------------- #
    for r in rows:
        fam = r["family"]
        if fam is None:
            continue
        if fam == "OTHER":
            key = ("fam", r["family_raw"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US12", "ERROR", _label(r),
                 f"驱动「{r['family_raw']}」不在官方支持列表里——官方原文"
                 "「USS 协议是西门子专为西门子驱动装置开发的通用通信协议，"
                 "不能用于与第三方变频器通信」，列表是 MicroMaster 3 / "
                 "MicroMaster 4 / SINAMICS G110 / G120 / S110 / V20")
        elif fam == "V90":
            key = ("fam", "V90")
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US12", "ERROR", _label(r),
                 "V90 不在官方 USS 支持列表里（列表是 MM3 / MM4 / G110 / G120 / "
                 "S110 / V20）——V90 走 PROFINET 的 EPOS 指令库，"
                 "拿 USS 接它是把两条路径混了")
        elif fam == "MM?":
            key = ("fam", "MM?")
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US12", "WARN", _label(r),
                 f"驱动「{r['family_raw']}」只认得出是 MM 系列，认不出哪一代——"
                 "MM3 与 MM4 的 Type 值不同（0 与 1），型号写全")

    # ---- US13：USS_INIT 的调用条件 -------------------------------------- #
    for r in inits:
        if r["en"] in ("always", "unknown"):
            key = ("init_en", r["en"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US13", "WARN", _label(r),
                 f"USS_INIT 的 EN 写的是「{r['en_raw'] or '空'}」——官方原文"
                 "「USS_INIT 只需在程序中执行一个周期就能改变通信口的功能」，"
                 "用 SM0.1 或沿触发，常通每个扫描周期都重初始化一次")

    # ---- US14：USS_CTRL 的 EN ------------------------------------------- #
    for r in rows:
        if r["instr"] != "USS_CTRL":
            continue
        if r["en"] != "always":
            key = ("ctrl_en", r["en"], r["en_raw"])
            if key in seen:
                continue
            seen.add(key)
            _add(findings, "US14", "WARN", _label(r),
                 f"USS_CTRL 的 EN 写的是「{r['en_raw'] or '空'}」——官方原文"
                 "「使用 SM0.0 使能 USS_CTRL 指令」，EN 断了就没有 PZD 刷新，"
                 "现场表现是「变频器还在转但速度不跟着给定走」")

    # ---- US15：通信距离 ------------------------------------------------- #
    dists = [r for r in rows if r["dist_m"] is not None]
    over = [r for r in dists if r["dist_m"] > MAX_DIST_M]
    if over:
        worst = max(over, key=lambda x: x["dist_m"])
        _add(findings, "US15", "WARN", _label(worst),
             f"通信距离 {worst['dist_m']} m 超过 {MAX_DIST_M} m——官方原文"
             "「S7-200 SMART CPU 的通信端口是非隔离型，通信距离最长 50m，"
             "超出 50m 距离需要增加 RS485 中继器」")
    elif not dists:
        blind.append("表里没有通信距离——50 m 这一条判不了（US15）")

    # ---- US16：等电位连接 ----------------------------------------------- #
    eq = [r for r in rows if r["equipot"] is not None]
    noeq = [r for r in eq if not r["equipot"]]
    if noeq:
        _add(findings, "US16", "WARN", _label(noeq[0]),
             f"表里有 {len(noeq)} 条标了没做等电位连接——官方原文「与变频器通信"
             "时需要做好等电位连接。通过将 CPU 模块右下角的传感器电源的 M 端与"
             "其它变频器通信端口的 0V 参考点连接起来做到等电位连接」")
    elif not eq:
        blind.append("表里没有等电位连接这一列——判不了（US16）")

    # ---- 结构性的盲区 ---------------------------------------------------- #
    isr = [r for r in rows if r["in_isr"]]
    if isr:
        blind.append(f"有 {len(isr)} 条 USS 指令放在中断程序里——官方四页只说调用时"
                     "「会自动增加一些子程序和中断服务程序」，没说用户能不能把 "
                     "USS 指令放进自己的中断，本包不判")
    if v_size is None and not any(r["lib_size"] is not None for r in rows):
        blind.append(f"没给 V 区大小、表里也没有库区长度——库存储区 {LIB_USS_BYTES} "
                     "字节会不会超出 V 区判不了（US1）")
    if not any(r["lib_vb"] is not None for r in rows):
        blind.append("表里没有库存储区起始地址——US1 / US2 / US5 整条跳过")
    if not used:
        blind.append("没给 --used——库区与程序其它占用重不重叠判不了（US2）")
    if not rw:
        blind.append("表里没有参数读写功能块——US3 / US4 / US5 整条跳过")
    if any(r["family"] in TYPE_UNKNOWN for r in rows):
        blind.append("G120 与 S110 的 Type 值官方这一页没给（只给了 0 与 1 两个值"
                     "及它们对应的系列），本包不猜")

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return findings, blind


BOUNDARY = [
    "只核对调用表，不读工程文件、不连设备、不发一帧报文",
    "USS 是西门子专有协议，只对自家驱动；要接第三方变频器请走 Modbus RTU",
    f"指令库占约 {LIB_USS_BYTES} 字节 V 存储器，官方原文是「大概 402 个字节」，"
    "不是精确到字节的规格",
    f"每条参数读写功能块另要 {DB_BYTES} 字节缓冲区，与库存储区是两回事",
    "Active 只有一个 32 位双字，位号 0~31 就是站地址，第 32 号起没有位可放",
    "USS_CTRL 走 PZD、参数读写走 PKW，后者是驱动的后台任务，本来就慢一些",
    "官方 8 档波特率是 USS_INIT 的入参范围，不代表驱动器那一端也支持全部 8 档",
    "错误码整张表标 observed，SMART 页面只官方确认了 8#（通讯端口忙）",
    "参数号与下标是否对该驱动合法，官方这一页没给任何驱动的参数表，本包不判",
    "V20 的 EEPROM 写入次数上限（约 5 万次）来自二手资料，官方 SMART 页没写，"
    "本包不据此判",
]


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    lines = [f"USS 调用表核对 —— {len(rows)} 条", "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        tail = f"{_pad(r['instr_raw'] or '?', 12)}"
        tail += f" 站号={r['drive'] if r['drive'] is not None else '-'}"
        tail += f"  端口={r['port'] if r['port'] is not None else '-'}"
        tail += f"  波特率={r['baud'] if r['baud'] is not None else '-'}"
        if r["family_raw"]:
            tail += f"  驱动={r['family_raw']}"
        if r["db_ptr"] is not None:
            tail += f"  Buf=&VB{r['db_ptr']}"
        if r["lib_vb"] is not None:
            tail += f"  Lib=VB{r['lib_vb']}"
        lines.append(f"  {_pad(_label(r), 18)}{tail}")
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for f in findings:
            lines.append(f"  [{f['code']:>4}] {_pad(f['severity'], 6)}"
                         f"{_pad(f['where'], 20)}{f['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（**不是通过**）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_active(drives: list[int] | None, active: int | None) -> str:
    L = ["USS Active 双字", "=" * 56, ""]
    if active is None and drives is not None:
        bad = [d for d in drives if not (DRIVE_MIN <= d <= DRIVE_MAX)]
        val = 0
        for d in drives:
            if DRIVE_MIN <= d <= DRIVE_MAX:
                val |= 1 << d
        active = val
        L.append(f"  站号 {', '.join(str(d) for d in drives)}")
        if bad:
            L.append(f"  ** 站号 {', '.join(str(d) for d in bad)} 超出 0~31，"
                     "没有位可放，已忽略 **")
        L.append("")
    if active is None:
        L.append("  没给值——用 --drives 3,7,11 或 --active 16#888")
        return "\n".join(L)

    bits = bits_of(active)
    L.append(f"  Active = 16#{active:08X}（十进制 {active}）")
    L.append(f"  激活的站号：{', '.join(str(b) for b in bits) or '无'}")
    L.append("")
    L.append(f"  {_pad('位号', 8)}{_pad('2 的幂', 14)}状态")
    for b in range(32):
        on = (active >> b) & 1
        L.append(f"  {_pad(str(b), 8)}{_pad(str(1 << b), 14)}"
                 f"{'激活' if on else '-'}")
    L.append("")
    L.append("  官方：位号就是站地址，把要访问的驱动的位设 1，"
             "整个双字取无符号整数就是 Active 的值。")
    L.append("  官方建议用 16 进制写——每 4 位一组加权，最不容易算错。")
    return "\n".join(L)


def render_map() -> str:
    L = ["USS 指令库速查（S7-200 SMART，官方 2024-01-12 版）", "=" * 56, ""]

    L.append("官方硬数据：")
    L.append(f"  {_pad('库存储区', 20)}{LIB_USS_BYTES} 字节 V 存储器"
             "（官方原文「大概 402 个字节」）")
    L.append(f"  {_pad('每条参数读写缓冲区', 20)}{DB_BYTES} 字节，"
             "每条功能块各自独立，互不冲突也不能压库区")
    L.append(f"  {_pad('站号范围', 20)}{DRIVE_MIN}~{DRIVE_MAX}"
             "（Active 是一个 32 位双字）")
    L.append(f"  {_pad('波特率 8 档', 20)}"
             + " / ".join(str(b) for b in BAUDS))
    L.append(f"  {_pad('端口', 20)}0 = CPU 集成 RS485；1 = CM 01 信号板"
             "（两个不能同时做 USS）")
    L.append(f"  {_pad('通信距离', 20)}最长 {MAX_DIST_M} m"
             "（端口非隔离型，超出要加 RS485 中继器）")
    L.append("")

    L.append("八条指令：")
    for k, v in INSTR.items():
        L.append(f"  {_pad(k, 14)}{v}")
    L.append("")

    L.append("USS_CTRL 的 Type 参数（官方只给两个值）：")
    L.append("  0 = MM 3 系列，或更早的产品")
    L.append("  1 = MM 4 系列、SINAMICS G 110、SINAMICS V 20")
    L.append("  G120 与 S110 官方这一页没给 Type 值，本包不猜。")
    L.append("")

    L.append("官方支持列表（USS 只对西门子自家驱动）：")
    L.append("  MicroMaster 3 / MicroMaster 4 / SINAMICS G110 / G120 / S110 / V20")
    L.append("  官方原文：「USS 协议是西门子专为西门子驱动装置开发的通用通信协议，"
             "不能用于与第三方变频器通信。」")
    L.append("  V90 不在这个列表里——V90 走 PROFINET 的 EPOS 指令库。")
    L.append("")

    L.append("USS_CTRL 引脚：")
    for pin, desc in [
        ("EN", "用 SM0.0 使能"),
        ("RUN", "0 停 / 1 运行（按驱动里设的斜坡减速停）"),
        ("OFF2", "1 = 封锁主回路输出，电机自由停车"),
        ("OFF3", "1 = 快速停车"),
        ("F_ACK", "故障确认（针对驱动装置的操作）"),
        ("DIR", "0/1 决定运行方向"),
        ("Drive", "站号，必须先在初始化时激活"),
        ("Type", "0 或 1，见上"),
        ("Speed_SP", "全速的百分数，负值反转"),
        ("Resp_R", "收到有效数据后置 1 一个扫描周期"),
        ("Error", "0 = 无出错"),
        ("Status", "驱动状态字，含义查驱动手册"),
        ("Speed", "实际转速，实数"),
        ("Run_EN / D_Dir / Inhibit / Fault", "运行 / 方向 / 禁止 / 故障反馈"),
    ]:
        L.append(f"  {_pad(pin, 34)}{desc}")
    L.append("")

    L.append("参数读写功能块（6 种，后缀就是数据类型）：")
    for k in ("USS_RPM_W", "USS_RPM_D", "USS_RPM_R",
              "USS_WPM_W", "USS_WPM_D", "USS_WPM_R"):
        L.append(f"  {_pad(k, 14)}{INSTR[k]}")
    L.append("  引脚：EN / XMT_REQ / Drive / Param / Index / DB_Ptr / Done / Error"
             "（写指令的 Value 是输入）")
    L.append("  官方：EN 和 XMT_REQ 的触发条件必须同时有效，EN 必须持续到 Done 为 1")
    L.append("  官方：同一时刻只能有一个参数读写功能块有效，否则报 8#")
    L.append("")

    L.append("错误码（0~22，整张表标 observed）：")
    for code, text in ERR_CODES:
        L.append(f"  {_pad(str(code), 6)}{text}")
    L.append("  官方 SMART 页面明确确认的是 8# —— 通讯端口正在忙于处理指令，"
             "对应「同一时刻触发多条 USS_RPM_x 或 USS_WPM_x」。")
    L.append("")

    L.append(f"US 系列（{len(CHECK_CODES)} 条）：")
    for c in CHECK_CODES:
        L.append(f"  {_pad(c, 6)}{CODE_TITLE[c]}")
    L.append("")
    L.append("三条最常踩的（官方 FAQ 原文）：")
    L.append("  · 同一时刻触发多条 USS_RPM_x / USS_WPM_x，除第一条外全报 8#")
    L.append("  · 两个通信端口不能同时做 USS，端口 0 与端口 1 只能选一个")
    L.append("  · USS_RPM_R 的 XMT_REQ 为 True 时会清 Value，读出的数会跳变，"
             "要用 Done 的上升沿保存")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


_DEMO_COLS = ["名称", "指令", "站号", "端口", "波特率", "驱动系列", "类型",
              "Active", "模式", "库存储区", "库区长度", "缓冲区",
              "EN条件", "是否在中断", "参数号", "下标", "通信距离", "等电位"]

_DEMO_ROWS = [
    # 干净的一圈：初始化 → 控制 → 两条读参数
    ["初始化", "USS_INIT", "", "0", "38400", "", "", "16#8", "1",
     "VB2000", "", "", "SM0.1", "否", "", "", "30", "是"],
    ["3号泵控制", "USS_CTRL", "3", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    ["读频率", "USS_RPM_R", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB100", "轮询", "否", "21", "0", "30", "是"],
    ["读电流", "USS_RPM_R", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB120", "轮询", "否", "27", "0", "30", "是"],
    # US4：130 与 120 的 16 字节窗口重叠
    ["读转矩", "USS_RPM_R", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB130", "轮询", "否", "32", "0", "30", "是"],
    # US3：两条 EN 常通
    ["读状态字", "USS_RPM_W", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB300", "常ON", "否", "4", "0", "30", "是"],
    # US3 + US4（310 与 300 重叠）
    ["写频率给定", "USS_WPM_R", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB310", "常ON", "否", "1058", "0", "30", "是"],
    # US6：站号 3 两条 USS_CTRL
    ["2号泵控制", "USS_CTRL", "3", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US7：站号 4 没在 Active=16#8 里
    ["4号泵控制", "USS_CTRL", "4", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US8：端口 1 也在做 USS
    ["端口1控制", "USS_CTRL", "3", "1", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US9：波特率不在 8 档
    ["错误波特率", "USS_CTRL", "3", "0", "50000", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US10：站号超 31
    ["超范围站号", "USS_CTRL", "40", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US11：MM3 的 Type 应该是 0
    ["类型填错", "USS_CTRL", "3", "0", "38400", "MM3", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US12：第三方变频器
    ["第三方变频器", "USS_CTRL", "3", "0", "38400", "汇川MD500", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US12：V90 不在支持列表
    ["V90伺服", "USS_CTRL", "3", "0", "38400", "V90", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "是"],
    # US13：USS_INIT 常通
    ["初始化常ON", "USS_INIT", "", "0", "38400", "", "", "16#8", "1",
     "VB2000", "", "", "常ON", "否", "", "", "30", "是"],
    # US14：USS_CTRL 的 EN 不是 SM0.0
    ["控制EN非常ON", "USS_CTRL", "3", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.1", "否", "", "", "30", "是"],
    # US15：距离 120 m
    ["远距离", "USS_CTRL", "3", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "120", "是"],
    # US16：没做等电位
    ["没等电位", "USS_CTRL", "3", "0", "38400", "V20", "1", "", "",
     "VB2000", "", "", "SM0.0", "否", "", "", "30", "否"],
    # US1：8180 + 402 超出 8192
    ["库区不足", "USS_INIT", "", "0", "38400", "", "", "16#8", "1",
     "VB8180", "", "", "SM0.1", "否", "", "", "30", "是"],
    # US1：库区长度只写了 300
    ["库区长度不足", "USS_INIT", "", "0", "38400", "", "", "16#8", "1",
     "VB4000", "300", "", "SM0.1", "否", "", "", "30", "是"],
    # US5：缓冲区落在库区里
    ["缓冲区压库区", "USS_RPM_W", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB2010", "轮询", "否", "5", "0", "30", "是"],
    # US0：指令缺后缀
    ["指令缺后缀", "USS_RPM", "3", "0", "38400", "V20", "", "", "",
     "VB2000", "", "&VB500", "轮询", "否", "21", "0", "30", "是"],
]


def _csv() -> str:
    out = [",".join(_DEMO_COLS)]
    for r in _DEMO_ROWS:
        out.append(",".join(r))
    return "\n".join(out) + "\n"


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="USS 指令库调用表核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例调用表 CSV")
    sub.add_parser("map", help="打印官方硬数据、八条指令、Type、错误码与 US 系列")

    a = sub.add_parser("active", help="算或解 Active 双字")
    a.add_argument("--drives", default="", help="站号列表，如 3,7,11")
    a.add_argument("--active", default="", help="已有的 Active 值，如 16#888")

    k = sub.add_parser("check", help="核对调用表 CSV")
    k.add_argument("path", help="调用表 CSV")
    k.add_argument("--v-size", default="", help="V 区字节数，如 8192 或 8KB")
    k.add_argument("--used", default="", help='程序已占用的 V 区，如 "VB100-200"')
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上官方速查表")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "active":
        drives = None
        if args.drives:
            drives = []
            for part in re.split(r"[,;；，\s]+", args.drives.strip()):
                if not part:
                    continue
                v = parse_int(part)
                if v is None:
                    print(f"错误：站号「{part}」认不出", file=sys.stderr)
                    return 3
                drives.append(v)
        act = parse_dword(args.active) if args.active else None
        if args.active and act is None:
            print(f"错误：--active「{args.active}」解析不出双字，写成 16#888",
                  file=sys.stderr)
            return 3
        if drives is None and act is None:
            print("错误：给 --drives 3,7,11 或 --active 16#888", file=sys.stderr)
            return 3
        print(render_active(drives, act))
        return 0

    v_size = None
    if args.v_size:
        s = args.v_size.strip().upper().replace(" ", "")
        m = re.fullmatch(r"(\d+)\s*(KB|K)?", s)
        if not m:
            print(f"错误：--v-size「{args.v_size}」解析不出字节数，写成 8192 或 8KB",
                  file=sys.stderr)
            return 3
        v_size = int(m.group(1)) * (1024 if m.group(2) else 1)

    used = parse_used(args.used)
    if args.used and not used:
        print(f"错误：--used「{args.used}」解析不出区间，写成 VB0-200 这种形式",
              file=sys.stderr)
        return 3

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    findings, blind = check(rows, v_size, used)

    if args.json:
        print(json.dumps({
            "rows": rows,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": list(CHECK_CODES),
            "v_size": v_size,
            "used": used,
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows))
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
