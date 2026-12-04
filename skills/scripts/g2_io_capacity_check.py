#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_io_capacity_check.py — G2 ST32 扩展点数上限核算（离线，不连设备）。

一句话：`power_budget.py` 算的是**电**（带几个模块、5V/24V 两本账），
`io_map.py` 算的是**地址**；这一版算的是**点**——六个点数额度还剩多少、
先满的是哪一个、16 个槽位够不够插。

钉五类事：

1. **六个额度不是可相加的配额，它们共享同一批 16 个槽位**。
   官方《S7-200 SMART G2 V3.1 新功能概述》明写「ST32 最多支持连接 16 个扩展模块」；
   《G2 V3.2 新功能概述》给出的六个数，正好都是「16 个槽位全插同一类模块」的结果：

       额度            上限   算术
       DI              272   16（本体）+ 16 × EM DE16(16 点) = 272
       DO              272   16（本体）+ 16 × EM QT16(16 点) = 272
       AI（U&I）       128   16 × EM AE08(8 点) = 128
       AI（RTD）        64   16 × EM AR04(4 点) = 64
       AI（TC）        128   16 × EM AT08(8 点) = 128
       AQ（U&I）        64   16 × EM AQ04(4 点) = 64

   所以「272 DI 和 272 DO 同时要」需要 32 个模块，**物理上做不到**。
   真正会先卡住你的是**槽位**，不是点数——这是本工具与「对着表数」最大的区别。

2. **模块目录按固件分代，认得出型号名 ≠ 这台固件上有它**。
   V3.2 目录是 8 款 EM + 1 款 SB（`DE16` / `QT16` / `AE04` / `AE08` / `AQ04` /
   `AM06` / `AR04` / `AT08` + `SB CM01`）；V3.3 在它上面新增 8 款
   （`SB AE01` / `SB BA01` / `EM DT08` / `DE08` / `AM03` / `AQ02` / `DT16` / `DR08`）。
   旧版把 DT16 / DR08 / AQ02 一律判成「V2 的模块，G2 没有」，V3.3 用户被误报；
   只把名单删掉又会漏报。所以 C8 判的是「**这台固件的目录里有没有它**」：
   V3.2 下报「V3.3 起可选（订货号 …）」并给替代方案，V3.3 下收下。
   目录之外的（`DR16` / `DR32` / `DT32` / `AR02` / `AT04` / `DP01` / `SB DT04` /
   `SB AQ01`）任何固件都没有，逐条给替代型号。

3. **模拟量分三类，各自独立**：U&I（电压/电流）128、RTD（热电阻）64、TC（热电偶）128。
   一个 `AR04` 只吃 RTD 那 64，**不吃** U&I 的 128。把三类合成一个「模拟量 128」
   是常见错法，会把 RTD 额度算错一倍。

4. **272 里含本体自带的 16 点数字量是推断（inferred）**：官方没写「272 含本体」，
   但 16×16 + 16 = 272 与「16 个模块」「最小 16 点」两条官方事实严丝合缝，
   且 ST 系列命名规律（ST20=12+8、ST30=18+12、ST40=24+16、ST60=36+24）
   推 ST32 = 16+16 也对得上。工具按 16/16 计并在报告里标 inferred，
   可用 `--onboard-di/--onboard-do` 覆盖，`--onboard-di 0` 则只算模块。

5. **点数不是唯一的门，也不是最后的门**。本工具只回答「点数与槽位够不够」；
   电源够不够看 `power_budget.py`（5V 与 24V 是两本账）、地址怎么排看 `io_map.py`、
   HSC/PTO 点被谁占了看 `hsc_check.py` / `pto_check.py`。四道门都过才算选型成立。

它查这些（C 系列，共 14 条）：
  C0  ERROR  CPU 不是 G2 的 ST32 / SR24（六额度与 16 槽位只归 ST32 列）
  C1  ERROR  扩展模块个数超过 16
  C2  ERROR  DI 合计超过 272
  C3  ERROR  DO 合计超过 272
  C4  ERROR  AI（U&I）合计超过 128
  C5  ERROR  AI（RTD）合计超过 64
  C6  ERROR  AI（TC）合计超过 128
  C7  ERROR  AQ（U&I）合计超过 64
  C8  ERROR  模块型号不在**这台固件**的目录里（V3.2 下填 V3.3 新型号 → 「V3.3 起可选」）
  C9  ERROR  扩展模块槽位号重复或超出 1~16
  C10 WARN   某额度余量不足（默认 10%）
  C11 INFO   六额度汇总 + 先满的额度 + 槽位占用（不影响退出码）
  C12 INFO   继电器输出单列（不计入晶体管 272 点额度，上限官方未给）
  C13 ERROR  继电器输出被标成用作高速输出（PTO/PWM 必须用晶体管）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python g2_io_capacity_check.py map
  python g2_io_capacity_check.py demo
  python g2_io_capacity_check.py calc --fw V3.3 --modules DE08,DT08,DR08,DT16,AQ02,AM03
  python g2_io_capacity_check.py calc --fw V3.2 --modules DT16,DR08,AQ02
  python g2_io_capacity_check.py calc --modules DE16,DE16,QT16,AE08,AR04,AT08,AQ04
  python g2_io_capacity_check.py calc --modules DE16,DE16 --add DE16
  python g2_io_capacity_check.py calc --modules DE16 --onboard-di 18 --onboard-do 14
  python g2_io_capacity_check.py check 模块清单.csv --cpu ST32 [--json]

模块清单 CSV 列：槽位,型号,备注（一行一个模块；槽位 1~16，信号板可不填槽位）
  **这份清单和 `power_budget.py` 用的是同一个格式**，同一份文件两个工具都能读。

来源：六额度（272 / 272 / 128 / 64 / 128 / 64）与「G2 扩展模块与 ET200BL 不通用」
取自官方《S7-200 SMART G2 V3.2 新功能概述》（2026-08-26，materialaggregation_4050）；
16 个扩展模块上限、G2 模块目录与订货号取自《S7-200 SMART G2 V3.1 新功能概述》
（2026-03-30，materialaggregation_4026）。**本工具只做点数算术，不引入新数字。**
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
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------- 常量
# 事实源：六类点数额度、扩展槽位数、模块目录、型号引入固件全部来自 claims.jsonl +
# catalog_g2_v3x.json。本文件不再自带黑名单（旧版 V2_ONLY 把 V3.3 新增的 9 个型号
# 全判成「V2 的模块，G2 没有」，那是「常量写死 + 没有固件维度」的双重根因）。
try:
    import claims as _claims
except ImportError:  # 被别处 import 且没把 scripts/ 放进 sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import claims as _claims

_CAP = _claims.value("io.cap_g2_st32") or {}
CAP_MAX = {
    "di": _CAP.get("di", 272),        # 数字量输入
    "do": _CAP.get("do", 272),        # 数字量输出（**晶体管型**，继电器另算）
    "ai_ui": _CAP.get("ai_ui", 128),  # 模拟量输入（电压/电流）
    "ai_rtd": _CAP.get("ai_rtd", 64), # 模拟量输入（热电阻 RTD）
    "ai_tc": _CAP.get("ai_tc", 128),  # 模拟量输入（热电偶 TC）
    "aq_ui": _CAP.get("aq_ui", 64),   # 模拟量输出（电压/电流）
}
CAP_KEYS = ("di", "do", "ai_ui", "ai_rtd", "ai_tc", "aq_ui")

# 继电器输出单列：官方没给 G2 的继电器点数上限，所以**不给数字**，只单列并记盲区。
CAP_RELAY = None

CAP_LABEL = {
    "di": "DI 数字量输入",
    "do": "DO 数字量输出（晶体管）",
    "do_relay": "DO 数字量输出（继电器）",
    "ai_ui": "AI 模拟量输入（U&I）",
    "ai_rtd": "AI 模拟量输入（RTD）",
    "ai_tc": "AI 模拟量输入（TC）",
    "aq_ui": "AQ 模拟量输出（U&I）",
}

# 每个额度的「单模块最大点数」——用来解释上限从哪来（16 槽位 × 单模块点数 + 本体）
CAP_UNIT = {
    "di": ("DE16", 16),
    "do": ("QT16", 16),
    "ai_ui": ("AE08", 8),
    "ai_rtd": ("AR04", 4),
    "ai_tc": ("AT08", 8),
    "aq_ui": ("AQ04", 4),
}

# 扩展模块槽位上限（G2 ST32 / SR24 都是 16）
MAX_EM = _CAP.get("max_em", 16)
SLOT_LO, SLOT_HI = 1, MAX_EM

# 本体自带点数（inferred：272 − 16×16 = 16；与 ST 系列命名规律一致）
ONBOARD_DI_DEFAULT = 16
ONBOARD_DO_DEFAULT = 16

# CPU 档案：SR24 的板载 I/O 与槽位有官方数字（S5620），六类点数额度**没有**逐类官方数字，
# 所以只查槽位与型号目录，不拿 ST32 的 272 顶替。
CPU_PROFILE = {
    "ST32": {"onboard_di": 16, "onboard_do": 16, "onboard_do_type": "transistor",
             "max_em": 16, "caps_verified": True,
             "note": "G2 ST32：六类点数额度与 16 个扩展槽位（S4050 / S4026）"},
    "SR24": {"onboard_di": 16, "onboard_do": 8, "onboard_do_type": "relay",
             "max_em": 16, "caps_verified": False,
             "note": "G2 SR24：板载 16 DI / 8 继电器 DO、扩展模块最多 16 个（S5620）；"
                     "六类点数额度未读到官方逐类数字"},
}

# 模块目录：V3.3 = V3.2 全部 + V3.3 新增（catalog 里用 extends 合并）
G2_MODULES = _claims.catalog("V3.3") or {}

ALIASES = {
    "DE16": "DE16", "QT16": "QT16",
    "AE04": "AE04", "AE08": "AE08", "AQ04": "AQ04", "AM06": "AM06",
    "AR04": "AR04", "AT08": "AT08",
    "CM01": "CM01", "RS485": "CM01", "RS232": "CM01",
    "RS485RS232": "CM01", "RS232RS485": "CM01", "CM01RS485": "CM01",
    # V3.3 新增（S5619）
    "AE01": "AE01", "BA01": "BA01", "DT08": "DT08", "DE08": "DE08",
    "AM03": "AM03", "AQ02": "AQ02", "DT16": "DT16", "DR08": "DR08",
}

BOUNDARY = [
    "六个额度共享同一批 16 个槽位，不是可相加的配额：272 + 272 + 128 + 64 + 128 + 64 "
    "加起来没有物理意义。想同时拿满 DI 和 DO 各 272 需要 32 个模块，超过 16 个槽位上限，"
    "做不到——真正会先卡住你的是槽位",
    "272 里含本体自带的 16 点数字量是 inferred：官方只写「本体最大扩展能力 272」，"
    "没写含不含本体。本工具按「含本体、本体 16 DI / 16 DO」核算（272 = 16 + 16×16，"
    "与 ST 系列命名规律 ST32 = 16+16 也对得上），并逐行标 inferred；"
    "本体实际点数请按铭牌或系统块核对，可用 `--onboard-di/--onboard-do` 覆盖",
    "模拟量三类各自独立：U&I 128 / RTD 64 / TC 128 是三个分开的池子。"
    "AR04 只吃 RTD 那 64，不吃 U&I 的 128；把三类合成一个「模拟量 128」会把 RTD 算错一倍",
    "本工具只算点数与槽位：电源够不够看 `power_budget.py`（5V 与 24V 是两本账、"
    "而且 5V 超了只能拆模块）、地址怎么排看 `io_map.py`、HSC/PTO 占哪些点看 "
    "`hsc_check.py` / `pto_check.py`。点数够不代表这四道门都过",
    "模块目录取自官方两页：V3.2 = 《G2 V3.1 新功能概述》模块表（该页把 EM AE08 写成"
    "「8数字量输入」，与 AE 前缀矛盾，本工具按模拟量输入处理并标为原页笔误）；"
    "V3.3 新增 8 款 = 《G2 V3.3 新功能概述》「新增 S7-200 SMART G2 模块」表。"
    "订货号一律照抄，采购前仍需按完整 MLFB 复核；同名型号（DT08/DE08/AM03/AQ02/DT16/"
    "DR08/AE01/BA01）在 V2 时代也有，G2 是新订货号，同名不等于同产品",
    "继电器输出（EM DR08）不计入晶体管 272 点额度，且官方没给 G2 的继电器点数上限——"
    "本工具只单列实际点数，不替官方编上限；继电器也不得用于 PTO/PWM/高速脉冲"
    "（SR24 板载继电器电阻负载最大开关频率 1 Hz，见 S5620）",
    "超出本体点数不是死路：G2 作 PROFINET IO 控制器最多连 10 台 IO 设备，"
    "走远程 IO 的点数不进这六个额度；但远程 IO 的刷新周期与本地模块不是一回事，"
    "不能拿本地点数上限去推远程能力",
    "模块清单离线读不到（`.smart` 的 zlib 明文里没有「插了哪些模块」这一层），"
    "表必须人工从系统块或现场抄过来，工具不猜",
    "不组态、不下载、不连设备：本工具只回答「这张清单在纸面上点数与槽位超没超」，"
    "能不能带得动、地址排不排得开、程序扫描周期够不够，都要另算并在真机上验",
]

CHECK_CODES = ["C0", "C1", "C2", "C3", "C4", "C5",
               "C6", "C7", "C8", "C9", "C10", "C11", "C12", "C13"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

DEFAULT_MARGIN = 0.10


# ---------------------------------------------------------------- 归一化
RE_SLOT = re.compile(r"^[+-]?\d+$")


def norm_model(text: str | None) -> str | None:
    """'EM DE16' / 'de16' / 'SB CM01' / 'EM QT16' → 'DE16' / 'CM01' / 'QT16'。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "").replace("\u3000", "")
    if s == "":
        return None
    s = re.sub(r"^(EM|SB)[-_]*", "", s)
    s = re.sub(r"[（(].*$", "", s)
    return s or None


def _is_sb_raw(text: str | None) -> bool:
    """原始写法是不是信号板（'SB CM01' / 'sb aq01' / '信号板'）。"""
    s = str(text or "").strip().upper().replace(" ", "").replace("\u3000", "")
    return s.startswith("SB") or s.startswith("信号板")


def norm_cpu(text: str | None) -> str | None:
    """'ST32' / 'CPU ST32' / 'cpu st32' / '6ES7288-1ST32-0AA0' → 'ST32'。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "").replace("\u3000", "").replace("_", "")
    if s == "":
        return None
    m = re.search(r"-1([A-Z]{2}\d{2})-", s)
    if m:
        return m.group(1)
    s = re.sub(r"^CPU", "", s)
    return s or None


def parse_slot(text: str | None) -> tuple[int | None, str | None]:
    if text is None:
        return None, None
    s = str(text).strip().replace(" ", "")
    if s == "":
        return None, None
    if not RE_SLOT.match(s):
        return None, f"槽位「{text}」认不出——这里要写十进制整数"
    return int(s), None


def parse_margin(text: str | None) -> float:
    if text is None:
        return DEFAULT_MARGIN
    s = str(text).strip().replace(" ", "")
    if s == "":
        return DEFAULT_MARGIN
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    try:
        v = float(s)
    except ValueError:
        return DEFAULT_MARGIN
    if pct or v > 1:
        v = v / 100.0
    return max(0.0, v)


# ---------------------------------------------------------------- 核算
def module_points(key: str) -> dict[str, int]:
    """某型号吃掉的六类点数（继电器 DO 不计入 do，另算 relay）。"""
    rec = G2_MODULES[key]
    return {k: rec.get(k, 0) for k in CAP_KEYS}


def is_relay(key: str) -> bool:
    return G2_MODULES.get(key, {}).get("do_type") == "relay"


def tally(entries: list[dict]) -> dict[str, int]:
    """把清单里认得出的模块加起来（只算模块，不含本体）。

    继电器输出**不进 do 额度**：官方把 272 定义在晶体管输出上，
    把 DR08 的 8 点加进 272 会让「晶体管还剩多少」这个数虚高。
    """
    total = {k: 0 for k in CAP_KEYS}
    total["do_relay"] = 0
    for e in entries:
        if e.get("key") is None:
            continue
        key = e["key"]
        pts = module_points(key)
        if is_relay(key):
            total["do_relay"] += pts["do"]
            pts = dict(pts, do=0)
        for k, v in pts.items():
            total[k] += v
    return total


def resolved_ok(entries: list[dict], fw: str | None) -> list[dict]:
    """只留「这台固件的目录里确实有」的模块。

    认得出型号名 ≠ 这台固件上有它：DT16 / DR08 / AQ02 在 V3.2 目录里根本不存在，
    点数不能计入合计，否则会算出「DI 还剩多少」这种基于不存在模块的数。
    """
    fw_key = _claims.fw_tuple(fw)
    cat32 = _claims.catalog("V3.2") or {}
    out = []
    for e in entries:
        key = e.get("key")
        if not key:
            continue
        if fw_key is None:
            if key in cat32:
                out.append(e)
        elif _claims.resolve_model(key, fw_key)["status"] == "ok":
            out.append(e)
    return out


def analyze(entries: list[dict], cpu: str | None,
            onboard_di: int, onboard_do: int,
            margin: float, fw: str | None = None,
            use_output: bool = False) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code: str, sev: str, msg: str, hint: str = ""):
        findings.append({"code": code, "severity": sev, "msg": msg, "hint": hint})

    profile = CPU_PROFILE.get(cpu or "")
    fw_key = _claims.fw_tuple(fw)

    # ---- C0 CPU 型号
    if profile is None:
        add("C0", "ERROR",
            f"CPU 型号是「{cpu or '没给'}」，不是 G2 的 ST32 / SR24",
            "本工具的 CPU 档案只收录 G2 ST32 与 SR24（订货号 -1ST32-0AA0 / -1SR24-0AA0）；"
            "不外推到 G1（V3.0）、传统 V2 或经济型 CR，换型号要另找该型号自己的手册页")

    if fw_key is not None and fw_key < (3, 1):
        blind.append(f"固件 {fw} 早于 G2 V3.1，本工具的 G2 目录不适用")

    # ---- C8 型号：三态（命中 / 知道引入版本 / 连引入版本都不知道）
    # 关键：**认得出型号名 ≠ 这台固件上有它**。旧版只看名字对不对，
    # 于是 V3.3 新增的 DT16 / DR08 / AQ02 在 V3.2 表上被当成正常模块收下。
    cat32 = _claims.catalog("V3.2") or {}
    ok_entries: list[dict] = []
    for e in entries:
        raw = e.get("raw") or "（空）"
        key = e.get("key")
        if key is None:
            r = _claims.resolve_model(norm_model(e.get("raw")) or "", fw_key)
            st = r["status"]
            if st == "future":
                add("C8", "ERROR",
                    f"第 {e['line']} 行型号「{raw}」在固件 {fw} 上没有：{r['msg']}",
                    (f"若必须用 {fw}：{r['alternative']}" if r["alternative"] else
                     "要么升固件，要么换该固件目录里已有的型号（跑 map 看目录）"))
            elif st == "absent":
                add("C8", "ERROR",
                    f"第 {e['line']} 行型号「{raw}」不在 G2 目录里（任何固件都没有）",
                    r["alternative"] or "跑 `map` 看该固件下的完整目录")
            elif st == "need_fw":
                blind.append(f"第 {e['line']} 行型号「{raw}」：{r['msg']}")
            else:
                blind.append(f"第 {e['line']} 行型号「{raw}」：{r['msg']}")
            continue

        # 名字认得出：再看这台固件的目录里有没有
        if fw_key is None:
            if key in cat32:
                ok_entries.append(e)
            else:
                blind.append(f"第 {e['line']} 行型号「{raw}」是 V3.3 起才有的，"
                             f"没给 --fw 就判不了这台 CPU 上有没有它")
            continue
        r = _claims.resolve_model(key, fw_key)
        if r["status"] == "ok":
            ok_entries.append(e)
        elif r["status"] == "future":
            add("C8", "ERROR",
                f"第 {e['line']} 行型号「{raw}」在固件 {fw} 上没有：{r['msg']}",
                (f"若必须用 {fw}：{r['alternative']}" if r["alternative"] else
                 "要么升固件，要么换该固件目录里已有的型号（跑 map 看目录）"))
        else:
            blind.append(f"第 {e['line']} 行型号「{raw}」：{r['msg']}")

    unknown = [e for e in entries if e not in ok_entries]

    known = ok_entries
    ems = [e for e in known if G2_MODULES[e["key"]]["kind"] == "EM"]
    sbs = [e for e in known if G2_MODULES[e["key"]]["kind"] == "SB"]

    # ---- C1 扩展模块个数
    # 全局 MAX_EM 是绝对天花板：CPU 档案写 16 也不许超过它（变异测试就靠这条）
    max_em = min(profile["max_em"], MAX_EM) if profile else MAX_EM
    if len(ems) > max_em:
        extra = f"（另有 {len(unknown)} 个型号认不出，未计入）" if unknown else ""
        add("C1", "ERROR",
            f"扩展模块 {len(ems)} 个，超过 {cpu or '该 CPU'} 的 {max_em} 个上限{extra}",
            "官方：G2 ST32 与 SR24 都最多 16 个扩展模块；传统 V2 是 6 个、"
            "G1 V3.0 是 8 个，别拿旧代的上限套 G2。"
            "超出的点改走 PROFINET 远程 IO（最多 10 台设备），远程点数不进这些额度")

    # ---- C9 槽位号（认不出的型号也占槽位，一并查，别因为它认不出就跳过）
    seen: dict[int, int] = {}
    for e in entries:
        slot = e.get("slot")
        if slot is None:
            continue
        key = e.get("key")
        if key:
            kind = G2_MODULES[key]["kind"]
        else:
            kind = "SB" if _is_sb_raw(e.get("raw")) else "EM"
        if kind == "SB":
            continue
        if slot < SLOT_LO or slot > SLOT_HI:
            add("C9", "ERROR",
                f"第 {e['line']} 行槽位号 {slot} 超出 {SLOT_LO}~{SLOT_HI}",
                f"{cpu or '该 CPU'} 的扩展模块槽位是 1~{SLOT_HI}"
                "（不是 V2 的 1~6、也不是 G1 V3.0 的 1~8）")
            continue
        if slot in seen:
            add("C9", "ERROR",
                f"槽位 {slot} 重复：第 {seen[slot]} 行与第 {e['line']} 行都写了它",
                "同一槽位只能插一个模块；两个模块写同一槽位时，合计点数会虚高")
        else:
            seen[slot] = e["line"]

    # ---- 六类额度
    mod = tally(known)
    onboard = {"di": onboard_di, "do": onboard_do}
    total = {k: mod[k] + onboard.get(k, 0) for k in CAP_KEYS}

    if profile is None or not profile.get("caps_verified", True):
        # SR24（或未知 CPU）：六类点数上限没有官方逐类数字 → 只报实际占用，不判超限
        blind.append(f"{cpu or '该 CPU'} 的六类点数额度没有官方逐类数字"
                     f"（S5620 只给板载 16 DI / 8 继电器 DO 与 16 个扩展模块），"
                     f"本工具不拿 ST32 的 272/128/64 顶替，因此不判 C2~C7")
    else:
        for code, key in zip(("C2", "C3", "C4", "C5", "C6", "C7"), CAP_KEYS):
            cap = CAP_MAX[key]
            used = total[key]
            if used > cap:
                add(code, "ERROR",
                    f"{CAP_LABEL[key]}合计 {used}，超过上限 {cap}（超 {used - cap}）",
                    _over_hint(key, used - cap))
            elif used > 0 and (cap - used) < cap * margin:
                add("C10", "WARN",
                    f"{CAP_LABEL[key]}余量只剩 {cap - used}"
                    f"（{100.0 * (cap - used) / cap:.0f}%），"
                    f"低于 {margin * 100:.0f}% 阈值",
                    "余量薄不一定是错，但下一步再加模块就会先卡在这一类；"
                    "先确认这一类的最终需求再定")

    # ---- C12 继电器输出单列（不计入晶体管额度）
    relay_pts = mod.get("do_relay", 0)
    relay_mods = [e for e in known if is_relay(e["key"])]
    if relay_mods:
        add("C12", "INFO",
            f"继电器输出 {relay_pts} 点（{len(relay_mods)} 块继电器模块），"
            f"**不计入晶体管 {CAP_MAX['do']} 点额度**",
            "官方把 DO 额度定义在晶体管输出上；继电器模块的额度官方没有单列数字，"
            "本工具只单列实际点数，不替官方编上限")
        blind.append(f"继电器输出 {relay_pts} 点已单列，但 **G2 的继电器点数上限官方没给**，"
                     f"判不了「继电器额度够不够」；只能确认它没被算进晶体管额度")

    # ---- C13 继电器不得用于 PTO/PWM / 高速脉冲
    if use_output and relay_mods:
        add("C13", "ERROR",
            f"清单里有 {relay_pts} 点继电器输出（"
            + "、".join(sorted({e['key'] for e in relay_mods}))
            + "），却被标成要用作高速输出",
            "官方（S5620）：SR24 板载继电器「电阻负载最大开关频率 1 Hz」；"
            "PTO/PWM 是 kHz 级脉冲，机械触点做不了。继电器输出只能做普通开关量，"
            "要做 PTO/PWM 必须用晶体管输出（EM QT16 / DT08 / DT16 或 ST32 本体）")

    # ---- C11 汇总（INFO，不影响退出码）
    if known or onboard_di or onboard_do:
        add("C11", "INFO",
            f"扩展模块 {len(ems)}/{max_em} 个、信号板 {len(sbs)} 个；"
            f"六额度最高占用 {_binding(total)}",
            _summary_line(total, mod, onboard))

    return findings, blind


def _over_hint(key: str, over: int) -> str:
    unit_model, unit_pts = CAP_UNIT[key]
    need = (over + unit_pts - 1) // unit_pts
    return (f"这一类的上限 {CAP_MAX[key]} = {MAX_EM} 个槽位全插 {unit_model}"
            f"（每块 {unit_pts} 点）；要减 {over} 点至少拆 {need} 块 {unit_model}，"
            "或者把超出的点挪到 PROFINET 远程 IO（远程点数不进这六个额度）")


def _binding(total: dict[str, int]) -> str:
    """占用率最高的那一类（先满的额度）。"""
    best_key, best_pct = None, -1.0
    for k in CAP_KEYS:
        cap = CAP_MAX[k]
        pct = 100.0 * total[k] / cap if cap else 0.0
        if pct > best_pct:
            best_key, best_pct = k, pct
    if best_key is None or best_pct <= 0:
        return "无（还没插模块）"
    return f"{CAP_LABEL[best_key]} {best_pct:.0f}%"


def _summary_line(total: dict[str, int], mod: dict[str, int],
                  onboard: dict[str, int]) -> str:
    parts = []
    for k in CAP_KEYS:
        cap = CAP_MAX[k]
        used = total[k]
        left = cap - used
        ob = onboard.get(k, 0)
        ob_txt = f"{ob}(inferred)+" if ob else ""
        parts.append(f"{CAP_LABEL[k]}：{ob_txt}模块 {mod[k]} = {used}/{cap}，余 {left}")
    return "\n".join(parts)


def headroom(total: dict[str, int], key: str) -> int:
    return CAP_MAX[key] - total[key]


def can_add(total: dict[str, int], em_count: int, key: str) -> dict:
    """反算还能再加几个某型号。"""
    pts = module_points(key)
    by_cap: list[tuple[str, int]] = []
    for k in CAP_KEYS:
        if pts[k] > 0:
            by_cap.append((k, headroom(total, k) // pts[k]))
    by_slot = MAX_EM - em_count
    limit = min([n for _, n in by_cap] + [by_slot])
    limit = max(0, limit)
    # 谁先卡住
    worst = None
    for k, n in by_cap:
        if n == limit:
            worst = k
            break
    if by_slot == limit and worst is None:
        worst = "slot"
    return {"n": limit, "by_cap": by_cap, "by_slot": by_slot, "worst": worst}


# ---------------------------------------------------------------- 读表
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "文件编码认不出（试过 utf-8 / gbk / gb18030）"

    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return [], "文件是空的"
    if len(rows) < 2:
        return [], "只有表头，没有数据行"

    head = [c.strip() for c in rows[0]]
    try:
        i_slot = head.index("槽位")
        i_model = head.index("型号")
    except ValueError:
        return [], "表头要有「槽位」和「型号」两列（备注列可选）"

    out: list[dict] = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) <= max(i_slot, i_model):
            r = r + [""] * (max(i_slot, i_model) + 1 - len(r))
        slot, err = parse_slot(r[i_slot])
        if err:
            return [], f"第 {n} 行：{err}"
        raw_model = r[i_model].strip()
        # 认不出的型号保留 raw，交给 C8 点名并给替代建议
        key = ALIASES.get(norm_model(raw_model) or "", None)
        out.append({"line": n, "slot": slot, "raw": raw_model, "key": key})
    return out, None


def entries_from_modules(text: str) -> tuple[list[dict], str | None]:
    out: list[dict] = []
    if not text:
        return out, None
    pieces = [p for p in re.split(r"[,，;；/、\s]+", text) if p.strip()]
    for i, p in enumerate(pieces, start=1):
        key = ALIASES.get(norm_model(p) or "", None)
        out.append({"line": i, "slot": None, "raw": p.strip(), "key": key})
    return out, None


# ---------------------------------------------------------------- 渲染
def _w(s: str) -> int:
    """显示宽度：CJK 全角算 2，其余算 1。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _w(s))
    return (" " * gap + s) if right else (s + " " * gap)


def render_map() -> str:
    L = ["G2 扩展点数上限（离线速查）", "=" * 52, ""]

    L.append("六额度与「16 个槽位」的关系（这是本工具的核心）")
    L.append("  " + _pad("额度", 24) + _pad("上限", 6, True) + "   算术")
    for k in CAP_KEYS:
        unit_model, unit_pts = CAP_UNIT[k]
        ob = ONBOARD_DI_DEFAULT if k == "di" else (ONBOARD_DO_DEFAULT if k == "do" else 0)
        ob_txt = f"{ob}(本体,inferred) + " if ob else ""
        L.append("  " + _pad(CAP_LABEL[k], 24) + _pad(str(CAP_MAX[k]), 6, True)
                 + f"   {ob_txt}{MAX_EM} × {unit_model}({unit_pts} 点) = "
                 f"{ob + MAX_EM * unit_pts}")
    L += ["",
          "  六个数字都是「16 个槽位全插同一类模块」的结果，所以它们**不能相加**。",
          "  同时要 272 DI 和 272 DO 需要 16+16 = 32 个模块 > 16 个槽位，做不到。",
          "  → 真正会先卡住你的是**槽位**，点数只是它的换算。",
          "  继电器输出（EM DR08）**不计入晶体管 DO 额度**，单列且上限官方未给。",
          ""]

    L.append("G2 模块目录（按固件分列：V3.2 = 9 个，V3.3 = 17 个）")
    L.append("  " + _pad("型号", 7) + _pad("类别", 6) + _pad("引入", 7) + _pad("DI", 4, True)
             + _pad("DO", 4, True) + _pad("DO型", 8) + _pad("AI-U&I", 7, True)
             + _pad("AI-RTD", 7, True) + _pad("AI-TC", 6, True) + _pad("AQ", 4, True)
             + "  订货号")
    cat32 = _claims.catalog("V3.2") or {}
    for key in sorted(G2_MODULES, key=lambda k: (k not in cat32, k)):
        rec = G2_MODULES[key]
        intro = "V3.1" if key in cat32 else "V3.3"
        L.append("  " + _pad(key, 7) + _pad(rec["kind"], 6) + _pad(intro, 7)
                 + _pad(str(rec.get("di", 0)), 4, True)
                 + _pad(str(rec.get("do", 0)), 4, True)
                 + _pad(rec.get("do_type") or "—", 8)
                 + _pad(str(rec.get("ai_ui", 0)), 7, True)
                 + _pad(str(rec.get("ai_rtd", 0)), 7, True)
                 + _pad(str(rec.get("ai_tc", 0)), 6, True)
                 + _pad(str(rec.get("aq_ui", 0)), 4, True)
                 + f"  {rec.get('order', '')}")
        L.append("         └ " + rec.get("desc", ""))
    L += ["",
          "  **V3.3 新增 8 款（S5619）**：SB AE01 / SB BA01 / EM DT08 / EM DE08 / "
          "EM AM03 / EM AQ02 / EM DT16 / EM DR08。",
          "  V3.2 目录里**没有继电器模块、没有 8 点模块、没有 32 点模块**，信号板只有 SB CM01。",
          "  `SB AQ01` 是否为 V3.3 新增**未证实**（S5619 只列 AE01/BA01），不进目录。",
          ""]

    L.append("V2（经典）模块在 G2 上怎么办（V3.3 目录之外的那些）")
    absent = {k: v for k, v in _claims.models().items()
              if v.get("in_g2") is False}
    for k in sorted(absent):
        L.append(f"  {k:6s} → {absent[k].get('alternative', '')}")
    L += ["", "  官方原文：「S7-200 SMART G2 的扩展模块和 ET200BL 模块不通用，是两类产品。」",
          "  注意：DT08 / DE08 / AM03 / AQ02 / DT16 / DR08 / AE01 / BA01 在 V2 时代也有同名型号，",
          "  但 G2 V3.3 起以**新的订货号**重新收录；同名不等于同产品，采购按 MLFB 核对。",
          ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def _emit(L: list[str], f: dict) -> None:
    """一行检查结论 + 缩进的建议（建议可以多行）。"""
    L.append(f"  {f['code']:4s} {f['severity']:5s} {f['msg']}")
    hint = f.get("hint") or ""
    for i, ln in enumerate(hint.splitlines()):
        L.append(("        → " if i == 0 else "          ") + ln)


def render_calc(entries: list[dict], cpu: str | None, onboard_di: int,
                onboard_do: int, margin: float, add_model: str | None,
                fw: str | None = None, use_output: bool = False) -> str:
    findings, _ = analyze(entries, cpu, onboard_di, onboard_do, margin,
                          fw=fw, use_output=use_output)
    known = resolved_ok(entries, fw)
    ems = [e for e in known if G2_MODULES[e["key"]]["kind"] == "EM"]
    mod = tally(known)
    onboard = {"di": onboard_di, "do": onboard_do}
    total = {k: mod[k] + onboard.get(k, 0) for k in CAP_KEYS}

    L = [f"G2 扩展点数核算（纸面预检，{_claims.catalog_fw_label(fw)} 目录）",
         "=" * 52, ""]
    L.append(f"  CPU {cpu or '—'}    固件 {fw or '未给'}    "
             f"扩展模块 {len(ems)}/{MAX_EM} 个")
    L.append("")
    L.append("  " + _pad("额度", 24) + _pad("本体", 9, True) + _pad("模块", 7, True)
             + "    合计 / 上限" + _pad("余量", 9, True))
    for k in CAP_KEYS:
        cap = CAP_MAX[k]
        ob = onboard.get(k, 0)
        ob_txt = f"{ob}(inf)" if ob else "—"
        left = cap - total[k]
        flag = "**超**" if left < 0 else ("紧" if 0 <= left < cap * margin else "OK")
        L.append("  " + _pad(CAP_LABEL[k], 24) + _pad(ob_txt, 9, True)
                 + _pad(str(mod[k]), 7, True)
                 + f"    {total[k]:>5d} / {cap:<5d}" + _pad(str(left), 8, True)
                 + f"  {flag}")
    if mod.get("do_relay"):
        L.append("  " + _pad(CAP_LABEL["do_relay"], 24) + _pad("—", 9, True)
                 + _pad(str(mod["do_relay"]), 7, True)
                 + "    单列 / 上限 官方未给   （不计入上面 272）")

    if add_model:
        key = ALIASES.get(norm_model(add_model) or "", None)
        if key and key in G2_MODULES:
            r = can_add(total, len(ems), key)
            L.append("")
            L.append(f"  还能再加几个 {key}（每块 "
                     f"{', '.join(f'{CAP_LABEL[k]} {v}' for k, v in module_points(key).items() if v)}）：")
            for k, n in r["by_cap"]:
                L.append(f"    受 {CAP_LABEL[k]} 限制：({CAP_MAX[k]} − {total[k]}) ÷ "
                         f"{module_points(key)[k]} = {n} 个")
            L.append(f"    受槽位限制：{MAX_EM} − {len(ems)} = {r['by_slot']} 个")
            worst = r["worst"]
            worst_txt = "槽位" if worst == "slot" else (
                CAP_LABEL.get(worst, worst) if worst else "无")
            L.append(f"    → 实际还能加 **{r['n']}** 个（先卡在{worst_txt}）")
        else:
            r = _claims.resolve_model(norm_model(add_model) or "", fw)
            L.append("")
            L.append(f"  「{add_model}」不能反算：{r['msg'] or r['status']}")
            if r.get("alternative"):
                L.append(f"    {r['alternative']}")

    L.append("")
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    if not hard:
        L.append("  点数与槽位都没查出问题。")
    else:
        for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            _emit(L, f)
    L.append("")
    L.append("  点数够不代表选型成立：电源看 power_budget.py、地址看 io_map.py、")
    L.append("  HSC/PTO 占点看 hsc_check.py / pto_check.py。")
    return "\n".join(L)


def render(entries: list[dict], findings: list[dict], blind: list[str]) -> str:
    L = ["G2 ST32 扩展点数核对", "=" * 52, ""]

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings if f["severity"] == "INFO"]
    hard.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"]))

    if not hard:
        L.append("  点数与槽位都没查出问题。")
    else:
        L.append(f"  查出 {len(hard)} 条：")
        for f in hard:
            _emit(L, f)
    if info:
        L.append("")
        for f in info:
            _emit(L, f)
    if blind:
        L.append("")
        L.append("  盲区（没查出问题，但这次没条件查）：")
        for b in blind:
            L.append(f"  · {b}")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_codes() -> str:
    L = ["g2_io_capacity_check.py — G2 ST32 扩展点数上限核算", "",
         "检查码（C 系列，共 14 条）："]
    for code, sev, msg in (
        ("C0", "ERROR", "CPU 不是 G2 的 ST32 / SR24（六额度与 16 槽位只归 ST32 列）"),
        ("C1", "ERROR", "扩展模块个数超过 16"),
        ("C2", "ERROR", "DI 合计超过 272"),
        ("C3", "ERROR", "DO 合计超过 272"),
        ("C4", "ERROR", "AI（U&I）合计超过 128"),
        ("C5", "ERROR", "AI（RTD）合计超过 64"),
        ("C6", "ERROR", "AI（TC）合计超过 128"),
        ("C7", "ERROR", "AQ（U&I）合计超过 64"),
        ("C8", "ERROR", "模块型号不在**这台固件**的目录里（V3.2 下填 V3.3 新型号 → 「V3.3 起可选」）"),
        ("C9", "ERROR", "扩展模块槽位号重复或超出 1~16"),
        ("C10", "WARN", "某额度余量不足（默认 10%）"),
        ("C11", "INFO", "六额度汇总 + 先满的额度 + 槽位占用"),
        ("C12", "INFO", "继电器输出单列（不计入晶体管 272 点额度）"),
        ("C13", "ERROR", "继电器输出被标成用作高速输出（PTO/PWM 必须用晶体管）"),
    ):
        L.append(f"  {code:4s} {sev:5s} {msg}")
    L += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 有盲区 / 3 输入错", "",
          "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


DEMO = """槽位,型号,备注
1,EM DE16,正常
2,DE16,正常（不带 EM 前缀也认）
3,DE16,正常
4,DE16,正常
5,DE16,正常
6,DE16,正常
7,DE16,正常
8,DE16,正常
9,DE16,正常
10,DE16,正常
11,DE16,正常
12,DE16,正常
13,DE16,正常
14,DE16,正常
15,DE16,正常
16,DE16,正常
17,DE16,槽位越界（G2 是 1~16），同时把扩展模块顶到 17 个
5,EM DR08,槽位 5 重复（故意）；且 G2 目录里没有继电器模块
99,SB CM01,信号板（不占扩展模块槽位）
100,SB AQ01,V2 的信号板（G2 目录里没有，V3.3 也只新增 AE01/BA01）
18,EM DT16,V3.3 起才有：V3.2 下会报「V3.3 起可选」，V3.3 下收下（8 DI + 8 晶体管 DO）
19,EM DR08,V3.3 起才有：继电器输出，单列且不计入晶体管额度
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="g2_io_capacity_check.py",
        description="S7-200 SMART G2 ST32 扩展点数上限核算（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：六额度来源、G2 模块目录、V2 模块替代建议")
    sub.add_parser("codes", help="检查码说明")
    sub.add_parser("demo", help="输出一份故意留错的模块清单 CSV")

    pc = sub.add_parser("calc", help="按模块清单算点数与余量")
    pc.add_argument("--cpu", default="ST32", help="CPU 型号（默认 ST32）")
    pc.add_argument("--modules", default="", help="逗号分隔的模块清单，如 DE16,DE16,QT16")
    pc.add_argument("--onboard-di", type=int, default=ONBOARD_DI_DEFAULT,
                    help=f"本体 DI 点数（默认 {ONBOARD_DI_DEFAULT}，inferred；填 0 表示只算模块）")
    pc.add_argument("--onboard-do", type=int, default=ONBOARD_DO_DEFAULT,
                    help=f"本体 DO 点数（默认 {ONBOARD_DO_DEFAULT}，inferred；填 0 表示只算模块）")
    pc.add_argument("--add", help="反算还能再加几个某型号，如 --add DE16")
    pc.add_argument("--margin", help="余量阈值，如 10%% 或 0.1（默认 10%%）")
    pc.add_argument("--fw", help="CPU 固件：V3.1 / V3.2 / V3.3（不给就不判「型号在不在目录里」）")
    pc.add_argument("--use-output", action="store_true",
                    help="这些输出点要用作 PTO/PWM 高速输出（继电器模块会被判红）")

    pk = sub.add_parser("check", help="核对模块清单 CSV")
    pk.add_argument("file", help="I/O 扩展模块清单 CSV（模块、数量、订货号）")
    pk.add_argument("--cpu", default="ST32", help="CPU 型号（默认 ST32）")
    pk.add_argument("--onboard-di", type=int, default=ONBOARD_DI_DEFAULT, help="本体 DI 点数（默认按型号推算，填 0 表示只算模块）")
    pk.add_argument("--onboard-do", type=int, default=ONBOARD_DO_DEFAULT, help="本体 DO 点数（默认按型号推算，填 0 表示只算模块）")
    pk.add_argument("--add", help="反算还能再加几个某型号")
    pk.add_argument("--margin", help="余量阈值，如 10%% 或 0.1（默认 10%%）")
    pk.add_argument("--fw", help="CPU 固件：V3.1 / V3.2 / V3.3（不给就不判「型号在不在目录里」）")
    pk.add_argument("--use-output", action="store_true",
                    help="这些输出点要用作 PTO/PWM 高速输出（继电器模块会被判红）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "codes":
        print(render_codes())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0

    if args.cmd == "calc":
        if not args.modules.strip():
            print("输入有问题：calc 至少给 --modules（如 --modules DE16,QT16），"
                  "或改用 check 读 CSV")
            return 3
        entries, err = entries_from_modules(args.modules)
        if err:
            print(f"输入有问题：{err}")
            return 3
        cpu = norm_cpu(args.cpu)
        margin = parse_margin(args.margin)
        findings, _ = analyze(entries, cpu, args.onboard_di, args.onboard_do, margin,
                              fw=args.fw, use_output=args.use_output)
        print(render_calc(entries, cpu, args.onboard_di, args.onboard_do,
                          margin, args.add, fw=args.fw, use_output=args.use_output))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        return 1 if hard else 0

    if args.cmd == "check":
        path = Path(args.file)
        entries, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        cpu = norm_cpu(args.cpu)
        margin = parse_margin(args.margin)
        findings, blind = analyze(entries, cpu, args.onboard_di, args.onboard_do, margin,
                                  fw=args.fw, use_output=args.use_output)
        if args.add:
            known = resolved_ok(entries, args.fw)
            ems = [e for e in known if G2_MODULES[e["key"]]["kind"] == "EM"]
            mod = tally(known)
            onboard = {"di": args.onboard_di, "do": args.onboard_do}
            total = {k: mod[k] + onboard.get(k, 0) for k in CAP_KEYS}
            key = ALIASES.get(norm_model(args.add) or "", None)
            if key and key in G2_MODULES:
                r = can_add(total, len(ems), key)
                findings.append({
                    "code": "C11", "severity": "INFO",
                    "msg": f"还能再加 {r['n']} 个 {key}",
                    "hint": f"受槽位限制 {r['by_slot']} 个；"
                            + "；".join(f"受 {CAP_LABEL[k]} 限制 {n} 个"
                                        for k, n in r["by_cap"]),
                })
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(entries, findings, blind))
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
