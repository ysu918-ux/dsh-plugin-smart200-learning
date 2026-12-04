#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""power_budget.py — S7-200 SMART 扩展能力与电源预算核对（离线，不连设备）。

一句话：`io_map.py` 只算地址、明说「不看模块的电气规格」；这一页算的是**电**——
CPU 到底带得动几个模块、5V 总线还剩多少、24V 传感器电源够不够给输入点和继电器线圈。

钉五类事：

1. **5V 与 24V 是两本账，各算各的**。官方计算示例本身就是这个结论：
   CPU SR40 + 3×EM DR08 + 1×EM DE08 → 5V 只用了 465/740（余 275 mA），
   24V 却用了 392/300（**超 92 mA**）。**5V 够不代表 24V 够**，反过来也一样。
2. **两本账超了，处理方式完全不同**：5V 超了**只能拆模块**（官方原文「如果组态
   要求的电源超出 CPU 提供的电源范围，则必须拆下一些模块」）；24V 超了**可以加
   外部 24V 电源**（但**不能与 CPU 的传感器电源并联**）。
3. **供电能力分代**：V1.0 标准型 5V 只有 **740 mA**，V2.0 起是 **1400 mA**——
   同一台 SR40，老固件带满 6 个模块会超，新固件不会。
4. **扩展个数分代**：V1.0 最多 **4** 个扩展模块、V2.x **6** 个 + 1 个信号板、
   V3.0 **8** 个 + **2** 个信号板。而且官方明说「模块连接个数还需要受 CPU 5V
   电源预算限制」——**个数没超不等于带得动**。
5. **DT 与 DR 的 24V 消耗不是一回事**：DT（晶体管）输出由负载外部供电，
   24V 一栏是 `--`；DR（继电器）每点线圈 **11 mA**。选型时按 DT 算、现场装 DR，
   24V 立刻不够。

它查这些（B 系列，共 15 条）：
  B0  ERROR  模块型号认不出（或类型与型号矛盾，如把信号板写成扩展模块）
  B1  ERROR  CPU 型号认不出
  B2  ERROR  扩展模块个数超过该代上限
  B3  ERROR  信号板个数超过该代上限
  B4  ERROR  5VDC 总线超预算（只能拆模块）
  B5  WARN   5VDC 余量不足（默认 20%）
  B6  ERROR  24VDC 传感器电源超预算（可加外部电源，但不能并联）
  B7  WARN   24VDC 余量不足（默认 20%）
  B8  ERROR  经济型 CR20s~CR60s 不支持任何扩展
  B9  ERROR  CR40/CR60 无 5VDC 输出，不能带扩展模块或信号板
  B10 ERROR  槽位号重复或超出 1~8
  B11 WARN  EM DP01 按基线 150 mA 算，通信端口激活后更高
  B12 ERROR  填的本体输入点数超过该 CPU 的本体点数
  B13 INFO  两本账汇总（不影响退出码）
  B14 ERROR  V1.0 上没有这个型号（官方 V1.0 供电能力表只列 6 款）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python power_budget.py map
  python power_budget.py demo
  python power_budget.py calc --cpu SR40 --fw V2 --modules DE08,DR08,DR08,DE08 \\
         --sb DT04 --inputs 24 [--margin 20%]
  python power_budget.py check 模块清单.csv --cpu SR40 --fw V2 [--inputs 24] \\
         [--margin 20%] [--json]

模块清单 CSV 列：槽位,型号,备注（一行一个模块；槽位 1~8，信号板也占一行）

来源：西门子下载中心《S7-200 SMART 选型指南之电源需求》（2024-01-05，含表 1~表 8
与官方计算示例）+《S7-200 SMART 扩展模块》（2024-01-05，含 V2.6 附加模块个数表）
+《CPU 连接的模块个数》+ 官方找答案《S7-200 SMART V3.0 最多支持多少拓展模块？》
（2025-04-03，专家回答指向 V3.0 系统手册）。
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
# 5VDC 供电能力（mA）。None = 该型号没有 5V 输出；0 = 有 24V 但无 5V（CR40/CR60）
P5_BY_FW = {
    "V1": {"SR20": 740, "ST40": 740, "SR40": 740, "ST60": 740, "SR60": 740,
           "CR40": 0},
    # 官方表 2 的行标签写的是「SR20/ST20、SR30/ST40、SR60/ST60」——
    # 中间那行把 SR30 和 ST40 配在一起，显然是笔误（少了 SR40 与 ST30）。
    # 三行都是 1400 mA，所以对 SR40/ST30 沿用 1400，并在报告里标盲区。
    "V2": {"SR20": 1400, "ST20": 1400, "SR30": 1400, "ST30": 1400,
           "SR40": 1400, "ST40": 1400, "SR60": 1400, "ST60": 1400,
           "CR40": 0, "CR60": 0},
    # V3.0：官方门户页的供电能力表只到 V2.x，V3.0 沿用 1400 属**推算**，
    # 报告里会明说。V3.0 目前公开的是 ST/SR40 与 ST/SR60。
    "V3": {"SR40": 1400, "ST40": 1400, "SR60": 1400, "ST60": 1400,
           "SR20": 1400, "ST20": 1400, "SR30": 1400, "ST30": 1400},
    # G2 V3.3：SR24 的 5V 供电能力有官方数字（S5620：最大 1680 mA），
    # 比 V2 的 1400 高，不能沿用——这正是「一个桶装两代」会错的地方。
    # ST32 的 5V 数字本轮没读到官方逐字值，写 None = 未核实（不拿 1400 顶替）。
    "G2V33": {"SR24": 1680, "ST32": None},
}

# 24VDC 传感器电源（mA）。官方：「每一个 CPU（除 CRs）模块都有一个 24VDC 传感器电源」
P24_ALL = 300

# 代际扩展上限：(扩展模块, 信号板)
LIMITS = {"V1": (4, 1), "V2": (6, 1), "V3": (8, 2), "G2V33": (16, 2)}

# CPU 本体数字量输入点数（24V 账要按实际接线的点数扣）
CPU_DI = {
    "SR20": 12, "ST20": 12, "SR30": 18, "ST30": 18,
    "SR40": 24, "ST40": 24, "SR60": 36, "ST60": 36,
    "CR40": 24, "CR60": 36,
    "CR20s": 12, "CR30s": 18, "CR40s": 24, "CR60s": 36,
    # G2（S5620 / S4050）
    "SR24": 16, "ST32": 16,
}

CRS_MODELS = ("CR20s", "CR30s", "CR40s", "CR60s")
CR_NO_5V = ("CR40", "CR60")

# V1.0 官方供电能力表只列了这 6 款
V1_MODELS = ("SR20", "ST40", "SR40", "ST60", "SR60", "CR40")

# 模块表：(5V mA, 24V mA 固定, 24V 输入点数, 24V 继电器线圈点数, 类型, 说明)
# 数字取自官方表 4~表 7，逐个照抄。
MODULES = {
    "DE08":  (105, 0,  8,  0, "EM", "8 点直流输入"),
    "DT08":  (120, 0,  0,  0, "EM", "8 点直流输出"),
    "DR08":  (120, 0,  0,  8, "EM", "8 点继电器输出"),
    "DT16":  (145, 0,  8,  0, "EM", "16 点直流输出（含 8 点输入）"),
    "DR16":  (145, 0,  8,  8, "EM", "16 点继电器输出（含 8 点输入）"),
    "DT32":  (185, 0, 16,  0, "EM", "32 点直流输出（含 16 点输入）"),
    "DR32":  (180, 0, 16, 16, "EM", "32 点继电器输出（含 16 点输入）"),
    "AE04":  (80,  40, 0,  0, "EM", "4 通道模拟量输入"),
    "AE08":  (80,  70, 0,  0, "EM", "8 通道模拟量输入"),
    "AQ02":  (60,  50, 0,  0, "EM", "2 通道模拟量输出"),
    "AQ04":  (60,  75, 0,  0, "EM", "4 通道模拟量输出"),
    "AM03":  (60,  30, 0,  0, "EM", "2 入 / 1 出模拟量"),
    "AM06":  (80,  60, 0,  0, "EM", "4 入 / 2 出模拟量"),
    "AR02":  (80,  40, 0,  0, "EM", "2 通道 RTD 输入"),
    "AR04":  (80,  40, 0,  0, "EM", "4 通道 RTD 输入"),
    "AT04":  (80,  40, 0,  0, "EM", "4 通道 TC 输入"),
    "DP01":  (150, 30, 0,  0, "EM", "PROFIBUS-DP 从站模块"),
    "AQ01":  (15,  40, 0,  0, "SB", "1 通道模拟量输出（信号板）"),
    "DT04":  (50,   0, 2,  0, "SB", "2 入 / 2 出直流（信号板）"),
    "RS485": (50,   0, 0,  0, "SB", "RS485/RS232 通信板（信号板）"),
    "AE01":  (50,   0, 0,  0, "SB", "1 通道模拟量输入（信号板）"),
    "BA01":  (0,    0, 0,  0, "SB", "电池板（表 7 未列，按不耗总线电流算）"),
    # ---- G2 新增、V2 时代**根本不存在**的型号（S5619 / S4050）：
    # 官方页只给了型号与订货号，**没给 5V/24V 消耗**。功耗写 None = 未核实：
    # 本工具只认型号、不计入合计，并在报告里点名（B15）。
    # 编一个数字比「不认识这个型号」更危险，因为它会被直接拿去选电源。
    #
    # 其余同名型号（DR08/AQ02/AE04…）G2 上只是换了订货号，功能与点数没变，
    # 沿用 V2 表值并由 B16 统一声明「按同型号推算」——比把它们全标未核实
    # 更有用，也比默认它们就是官方值更诚实。
    "DE16_V33": (None, None, 16, 0, "EM", "16 点数字量输入（G2，功耗官方未给）"),
    "QT16_V33": (None, None,  0, 0, "EM", "16 点晶体管输出（G2，功耗官方未给）"),
    "AT08_V33": (None, None,  0, 0, "EM", "8 通道 TC 输入（G2，功耗官方未给）"),
    "CM01_V33": (None, None,  0, 0, "SB", "RS485/RS232 信号板（G2，功耗官方未给）"),
}

# G2 上换了新订货号、但功能与点数与 V2 同名的型号：功耗沿用 V2 表值（B16 声明）
G2_TWIN_KEYS = {"DE08", "DT08", "DR08", "DT16", "AE04", "AE08", "AQ02",
                "AQ04", "AM03", "AM06", "AR04", "AE01", "BA01"}

# 用户可能写的别名 → 规范键
ALIASES = {
    "DE08": "DE08", "DT08": "DT08", "DR08": "DR08",
    "DT16": "DT16", "DR16": "DR16", "DT32": "DT32", "DR32": "DR32",
    "AE04": "AE04", "AE08": "AE08", "AQ02": "AQ02", "AQ04": "AQ04",
    "AM03": "AM03", "AM06": "AM06", "AR02": "AR02", "AR04": "AR04",
    "AT04": "AT04", "DP01": "DP01",
    "AQ01": "AQ01", "DT04": "DT04", "AE01": "AE01", "BA01": "BA01",
    "RS485": "RS485", "RS232": "RS485", "RS485RS232": "RS485",
    "RS232RS485": "RS485",
    # G2 独有、V2 时代没有的型号名（功耗未核实）
    "DE16": "DE16_V33", "QT16": "QT16_V33", "AT08": "AT08_V33",
    "CM01": "CM01_V33",
    "DE16_V33": "DE16_V33", "QT16_V33": "QT16_V33",
    "AT08_V33": "AT08_V33", "CM01_V33": "CM01_V33",
}
# 表 5 的 24V 一栏官方注明是「无负载」值，只有这些型号要加这句说明
ANALOG_KEYS = {"AE04", "AE08", "AQ02", "AQ04", "AM03", "AM06",
               "AR02", "AR04", "AT04", "AQ01"}

BOUNDARY = [
    "算的是静态预算：按官方表里的额定值相加，不含启动冲击、不含线损、"
    "不含模块温升导致的降额。它回答「额定上带不带得动」，不回答「夏天满载稳不稳」",
    "24V 一栏里模拟量模块的数是「无负载」值（官方表 5 原话），"
    "实际接传感器后会更高；本工具按无负载算并在报告里明说",
    "EM DP01 按基线 150 mA 算，官方表 7 注明通信端口激活时 60 mA、"
    "带 5V 负载可到 180 mA，具体取哪个要看现场接了什么",
    "本工具不读工程、不读系统块、不连 PLC，只看你给的这张模块清单",
    "V3.0 的 5VDC 供电能力官方门户页的供电表只到 V2.x，本工具沿用 1400 mA "
    "并标为推算，不能当官方数字引用",
    "官方 V2.0 供电表的行标签是「SR20/ST20、SR30/ST40、SR60/ST60」——"
    "中间那行少了 SR40 与 ST30，疑为笔误；三行都是 1400 mA，"
    "本工具对 SR40/ST30 沿用 1400 mA",
]

CHECK_CODES = ["B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7",
               "B8", "B9", "B10", "B11", "B12", "B13", "B14",
               "B15", "B16"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

DEFAULT_MARGIN = 0.20


# ---------------------------------------------------------------- 归一化
def norm_cpu(text: str) -> str | None:
    """'cpu sr40' / 'SR 40' / 'sr40' → 'SR40'；CRs 型号大小写敏感处理。"""
    if not text:
        return None
    s = str(text).upper().replace(" ", "").replace("-", "").replace("_", "")
    s = s.replace("CPU", "")
    # CR20S → CR20s（官方写法是 CR20s）
    if s.startswith("CR") and s.endswith("S"):
        s = s[:-1] + "s"
    return s or None


def norm_fw(text: str) -> str | None:
    """'V2' / '2.6' / 'V2.8' / 'v1.0' / '3.0' → 'V1'/'V2'/'V3'。"""
    if text is None:
        return None
    s = str(text).upper().replace(" ", "")
    if not s:
        return None
    s = s.lstrip("V")
    m = re.match(r"^(\d+)", s)
    if not m:
        return None
    major = int(m.group(1))
    if major == 1:
        return "V1"
    if major == 2:
        return "V2"
    if major == 3:
        m2 = re.match(r"^\d+\.(\d+)", s)
        minor = int(m2.group(1)) if m2 else 0
        # 3.3 及以后是 G2 的新一代供电表（SR24 = 1680 mA），不能和 V3.0 共用一个桶
        return "G2V33" if minor >= 3 else "V3"
    return None


def fw_label(fw: str | None) -> str:
    """内部桶名转人看的版本号：`G2V33` → `V3.3`。桶名不进报告。"""
    return {"V1": "V1.0", "V2": "V2.x", "V3": "V3.0",
            "G2V33": "V3.3"}.get(fw or "", fw or "未给")


def fw_family(text: str | None) -> str | None:
    """**扩展个数**按哪一代的硬件算：V1 / V2 / V3.0 / G2。

    为什么不能直接用 `norm_fw` 的桶：那个桶是为 **5V 供电表**分的，把 3.1 与 3.2
    并进 `V3`（因为 G2 的供电数字只读到 V3.3）。模块个数是**硬件**属性——G2 从 V3.1
    起就是 16 个扩展位，跟读到没读到供电数字无关。一个桶装两件事，结果是
    G2 的 V3.1/V3.2 机器被按 G1 V3.0 的 8 个判，10 个模块的合法配置会被报「超了」。

    入参既可以是 `norm_fw` 的桶名（V1/V2/V3/G2V33），也可以是用户写的原文（V3.2）。
    """
    s = str(text or "").upper().replace(" ", "").lstrip("V")
    if not s:
        return None
    if s.startswith("G2V33") or s == "G2V32":
        return "G2"
    m = re.match(r"^(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    if major == 1:
        return "V1"
    if major == 2:
        return "V2"
    if major == 3:
        return "G2" if minor >= 1 else "V3.0"
    return None


# 扩展模块 / 信号板上限，按**硬件代**。与 5V 供电表的桶（LIMITS）分开，
# 因为两者分界不同：供电表 V3.3 才单独一行，模块个数 G2 从 V3.1 就是 16+2。
MODULE_LIMITS = {"V1": (4, 1), "V2": (6, 1), "V3.0": (8, 2), "G2": (16, 2)}


def fw_display(raw: str | None, bucket: str | None) -> str:
    """报告里回显**用户写的**固件，而不是内部桶名。

    `--fw V3.2` 曾经回显成「固件 V3.0」（桶名），同一句话里型号是 G2、固件却是
    G1 的版本号——用户会以为工具认错了机器。桶名只用来查表，不进报告。
    """
    if raw:
        s = str(raw).upper().replace(" ", "").lstrip("V")
        m = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", s)
        if m:
            return "V" + ".".join(p for p in m.groups() if p is not None)
    return fw_label(bucket)


def norm_model(text: str) -> tuple[str | None, str | None]:
    """'EM DE08' / 'de08' / 'SB AQ01' / 'SB RS485/RS232' → (kind, 规范键)。

    kind 是用户**显式**写的前缀（'EM'/'SB'），没写就是 None——用来抓
    「把信号板写成扩展模块」这种矛盾。键认不出返回 (kind, None)。
    """
    if not text:
        return None, None
    raw = str(text).upper().replace(" ", "").replace("-", "").replace("_", "")
    kind = None
    if raw.startswith("SB"):
        kind, raw = "SB", raw[2:]
    elif raw.startswith("EM"):
        kind, raw = "EM", raw[2:]
    raw = raw.replace("/", "")
    if raw in ALIASES:
        return kind, ALIASES[raw]
    # 允许带前缀的写法：EMDE08 → DE08
    for key in ALIASES:
        if raw == key or raw.endswith(key):
            return kind, ALIASES[key]
    return kind, None


def parse_int(text) -> int | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = re.search(r"-?\d+", s)
    return int(m.group(0)) if m else None


def parse_pct(text) -> float | None:
    """'20%' / '0.2' / '20' → 0.20。"""
    if text is None:
        return None
    s = str(text).strip().replace(" ", "")
    if not s:
        return None
    if s.endswith("%"):
        num = s[:-1]
        v = float(num) / 100.0 if re.match(r"^-?\d+(\.\d+)?$", num) else None
        return v
    if re.match(r"^-?\d+(\.\d+)?$", s):
        v = float(s)
        return v / 100.0 if v > 1 else v
    return None


def fmt_ma(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v) >= 1000:
        return f"{v / 1000:.2f} A"
    return f"{v:.0f} mA"


# ---------------------------------------------------------------- 预算
def p5_lookup(fw: str | None, cpu: str | None) -> tuple[int | None, bool]:
    """返回 (5V mA, 是否已核实)。

    三态：`(1400, True)` 已核实有 5V；`(0, True)` 官方明确没有 5V（CR40/CR60）；
    `(None, False)` **未核实**——不许当「没有」处理，也不许拿邻代数字顶替。
    旧版把「未核实」和「没有」混成 None，于是 ST32 挂模块会被误报 B9
    「该型号没有 5VDC 输出」。
    """
    if not fw or not cpu:
        return None, False
    tbl = P5_BY_FW.get(fw, {})
    if cpu in tbl and tbl[cpu] is not None:
        return tbl[cpu], True
    return None, False


def supply(fw: str | None, cpu: str | None) -> tuple[int | None, int | None]:
    """返回 (5V mA, 24V mA)。None 表示这一路没有或未核实（用 p5_lookup 区分）。"""
    if cpu is None:
        return None, None
    if cpu in CRS_MODELS:
        return None, None
    p5, _known = p5_lookup(fw, cpu)
    p24 = P24_ALL if cpu not in CRS_MODELS else None
    return p5, p24


def limits_for(fw: str | None, cpu: str | None) -> tuple[int, int]:
    """(扩展模块上限, 信号板上限)。按硬件代算，不看 5V 供电表的桶。"""
    if cpu is None:
        return 0, 0
    if cpu in CRS_MODELS or cpu in CR_NO_5V:
        return 0, 0
    if fw is None:
        fw = "V2"
    return MODULE_LIMITS.get(fw_family(fw) or "", (6, 1))


def disp_key(key: str) -> str:
    """内部键名转显示名：`DE16_V33` → `DE16`（后缀只用来避免覆盖经典型号）。"""
    return key[:-4] if key.endswith("_V33") else key


def module_load(key: str) -> tuple[int | None, int | None]:
    """单个模块的 (5V mA, 24V mA)——24V 含固定值 + 输入点 + 继电器线圈。

    官方没给功耗的型号（G2 V3.3 新增那批）返回 (None, None)：**不计入合计**，
    由调用方点名。编一个数字比「不认识」更危险，因为它会被直接拿去选电源。
    """
    p5, p24, n_in, n_relay, _kind, _desc = MODULES[key]
    if p5 is None or p24 is None:
        return None, None
    return p5, p24 + n_in * 4 + n_relay * 11


def total_load(items: list[dict], inputs: int) -> dict:
    """items 里每项含 key；inputs 是 CPU 本体实际接线的输入点数。

    功耗未核实的模块不计入合计，名字进 `unrated`，由报告点名。
    """
    p5 = 0
    p24 = 0
    detail = []
    unrated = []
    for it in items:
        m5, m24 = module_load(it["key"])
        if m5 is None or m24 is None:
            unrated.append(it["key"])
            detail.append((it["key"], None, None))
            continue
        p5 += m5
        p24 += m24
        detail.append((it["key"], m5, m24))
    p24_in = inputs * 4
    return {"p5": p5, "p24": p24 + p24_in, "p24_in": p24_in,
            "detail": detail, "unrated": unrated}


# ---------------------------------------------------------------- 读入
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
        model_raw = pick(row, "型号", "模块", "model")
        slot_raw = pick(row, "槽位", "位置", "slot")
        if not model_raw and not slot_raw:
            continue
        kind, key = norm_model(model_raw)
        out.append({
            "line": i,
            "slot": parse_int(slot_raw),
            "slot_raw": slot_raw,
            "model_raw": model_raw,
            "kind": kind,
            "key": key,
            "name": pick(row, "备注", "说明", "name"),
        })
    if not out:
        return [], "模块清单里没有一行填了型号或槽位"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], cfg: dict) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    cpu = cfg.get("cpu")
    fw = cfg.get("fw")
    # 个数按硬件代（V3.1 起的 G2 就是 16 个），供电表仍按桶查。
    fw_show = fw_display(cfg.get("fw_raw"), fw)
    margin = cfg.get("margin")
    if margin is None:
        margin = DEFAULT_MARGIN

    # ---------------- 全局：CPU 与固件 ----------------
    if cpu is None:
        blind.append("没给 CPU 型号，B2/B3/B4/B6 全部未判（可用 --cpu 给）")
    elif cpu not in CPU_DI:
        add("B1", "ERROR", "CPU 型号",
            f"「{cfg.get('cpu_raw') or cpu}」不在已知型号里",
            "标准型是 SR20/ST20、SR30/ST30、SR40/ST40、SR60/ST60；"
            "经济型是 CR40/CR60 与 CR20s/CR30s/CR40s/CR60s。型号写错就算不出供电能力",
            basis="official", conf="确定")

    if fw is None:
        blind.append("没给固件版本，按 V2.x 的 6 模块 / 1400 mA 算"
                     "（V1.0 只有 4 模块 / 740 mA，差一倍）")
    elif fw == "V3":
        # 这个桶里有 V3.0（G1）也有 V3.1/V3.2（G2）——两者模块个数不同（8 vs 16），
        # 所以盲区文案不能都写「8 模块 + 2 信号板」：那会和同一份报告里的
        # 「个数：扩展模块 10 / 16」自相矛盾，还把 G2 的机器叫成 V3.0。
        fam = fw_family(cfg.get("fw_raw") or fw)
        if fam == "G2":
            blind.append(f"{fw_show} 的 5VDC 供电能力本包没读到（SR24 是 1680 mA，"
                         "ST32 标未核实），不判 5V 够不够；16 模块 + 2 信号板来自 "
                         "G2 硬件口径（S4050/S4074）")
        else:
            blind.append(f"{fw_show} 的 5VDC 供电能力官方门户页只给到 V2.x 的表，"
                         "本工具沿用 1400 mA 属推算；8 模块 + 2 信号板来自官方找答案"
                         "与 V3.0 系统手册口径")

    bad_gen = False
    if cpu and fw == "V1" and cpu not in V1_MODELS:
        bad_gen = True
        add("B14", "ERROR", f"{cpu} + V1.0",
            f"官方 V1.0 供电能力表里没有 {cpu} 这一款",
            "官方 V1.0 的 5V 供电表只列了 SR20、ST40、SR40、ST60、SR60、CR40 六款，"
            "表里没有的型号是后来才有的。要么固件版本填错了，要么型号填错了",
            basis="official", conf="高度可能")

    if cpu in CRS_MODELS:
        add("B8", "ERROR", cpu,
            "经济型 CR20s~CR60s 没有任何扩展能力",
            "官方：紧凑型 CPU 不支持扩展功能；供电表里 CR20s/CR30s/CR40s/CR60s 的 "
            "5V 与 24V 两栏都是空的——**连 24V 传感器电源都没有**。"
            "要扩 I/O 只能换标准型 SR/ST",
            basis="official", conf="确定")

    # ---------------- 逐行 ----------------
    seen_slots: dict[int, int] = {}
    em: list[dict] = []
    sb: list[dict] = []
    for r in rows:
        if r["key"] is None:
            add("B0", "ERROR", f"第 {r['line']} 行",
                f"型号「{r['model_raw'] or '没填'}」认不出",
                "可填：EM DE08/DT08/DR08/DT16/DR16/DT32/DR32、"
                "EM AE04/AE08/AQ02/AQ04/AM03/AM06、EM AR02/AR04/AT04、EM DP01；"
                "信号板 SB AQ01/DT04/AE01/RS485、SB BA01",
                basis="official", conf="确定")
            continue

        real_kind = MODULES[r["key"]][4]
        if r["kind"] and r["kind"] != real_kind:
            add("B0", "ERROR", f"第 {r['line']} 行",
                f"{r['key']} 是{('信号板' if real_kind == 'SB' else '扩展模块')}，"
                f"不是{('扩展模块' if r['kind'] == 'EM' else '信号板')}",
                f"型号表里 {r['key']} 属于 {real_kind}。写成 "
                f"{r['kind']} 会让个数上限算错——信号板和扩展模块是两个上限",
                basis="official", conf="确定")
            continue

        if r["slot"] is not None:
            if r["slot"] in seen_slots:
                add("B10", "ERROR", f"第 {r['line']} 行",
                    f"槽位 {r['slot']} 与第 {seen_slots[r['slot']]} 行重复",
                    "一个槽位只能插一个模块。槽位号重复时，现场是「插上去认不到」"
                    "或「插了第二个第一个消失」，而软件里可能什么都不说",
                    basis="inferred", conf="高度可能")
            else:
                seen_slots[r["slot"]] = r["line"]
            _max_em_now, _ = limits_for(cfg.get("fw_raw") or fw, cpu)
            _hi = _max_em_now or 8
            if not 1 <= r["slot"] <= _hi:
                add("B10", "ERROR", f"第 {r['line']} 行",
                    f"槽位 {r['slot']} 超出 1~{_hi}",
                    f"该代标准型最多 {_hi} 个扩展位（V1.0 是 4 个、V2.x 是 6 个、"
                    "V3.0 是 8 个、G2 是 16 个）。槽位号超出实际可插位数，模块插不上去",
                    basis="official", conf="确定")

        if real_kind == "SB":
            sb.append(r)
        else:
            em.append(r)

    # ---------------- 个数上限 ----------------
    max_em, max_sb = limits_for(cfg.get("fw_raw") or fw, cpu)
    # 根本没有扩展能力的型号（CRs 与 CR40/CR60）不再报个数超限——
    # B8/B9 已经说过「一个都扩不了」，两处都报等于同一件事说两遍。
    if cpu and cpu not in CRS_MODELS and cpu not in CR_NO_5V and fw:
        if len(em) > max_em:
            add("B2", "ERROR", "扩展模块个数",
                f"填了 {len(em)} 个扩展模块，{fw_show} 上限是 {max_em} 个",
                "官方《CPU 连接的模块个数》：V1.0 标准型最多 4 个、V2.x 最多 6 个、"
                "V3.0 最多 8 个、G2（V3.1 起）最多 16 个。而且官方同时注明「模块连接个数还需要受 CPU 5V "
                "电源预算限制」——**个数没超不等于带得动**",
                basis="official", conf="确定")
        if len(sb) > max_sb:
            add("B3", "ERROR", "信号板个数",
                f"填了 {len(sb)} 个信号板，{fw_show} 上限是 {max_sb} 个",
                "V1.0 与 V2.x 只能插 1 个信号板，V3.0 是 2 个。"
                "信号板和扩展模块是两个独立上限，不互相挤占",
                basis="official", conf="确定")

    # ---------------- 两本账 ----------------
    p5_supply, p24_supply = supply(fw, cpu)
    p5_val, p5_known = p5_lookup(fw, cpu)
    inputs = cfg.get("inputs")
    if inputs is None and cpu in CPU_DI:
        inputs = CPU_DI[cpu]
        blind.append(f"没给 --inputs，按 {cpu} 本体 {inputs} 个输入点满配算"
                     f"（实际接线少则 24V 余量更大）")
    if inputs is not None and cpu in CPU_DI and inputs > CPU_DI[cpu]:
        add("B12", "ERROR", "本体输入点数",
            f"填了 {inputs} 个，{cpu} 本体只有 {CPU_DI[cpu]} 个输入点",
            "本体点数不能超过该型号的额定值。若是把扩展模块的输入也加进来了，"
            "那是重复计算——模块的输入点已经在它自己的 24V 消耗里算过了",
            basis="official", conf="确定")
        inputs = CPU_DI[cpu]

    ok_items = [r for r in rows if r["key"]]
    load = total_load(ok_items, inputs or 0)

    # p5_supply 为 0 也是「没有 5V 输出」（CR40/CR60 是 0，CRs 是 None），
    # 两种都要走 B9，否则 CR40 挂模块会一条都不报。
    if p5_known and not p5_supply and cpu and cpu not in CRS_MODELS and not bad_gen:
        if ok_items:
            add("B9", "ERROR", cpu,
                "该型号没有 5VDC 输出，带不了任何扩展模块或信号板",
                "官方供电能力表里 CR40/CR60 的 5V 一栏是「--」，24V 一栏是 300 mA。"
                "5V 是 CPU 给扩展模块的逻辑电源，没有它模块上电也不工作。"
                "要扩 I/O 必须换标准型 SR/ST",
                basis="official", conf="确定")
    elif not p5_known and ok_items and cpu and cpu not in CRS_MODELS and not bad_gen:
        blind.append(f"{cpu} 的 5VDC 供电能力**未核实**（官方页本轮没读到该型号的逐字数字），"
                     f"所以不判 5V 够不够——不要拿 V2 的 1400 mA 或 SR24 的 1680 mA 顶替")
    elif p5_supply:
        rest5 = p5_supply - load["p5"]
        if rest5 < 0:
            add("B4", "ERROR", "5VDC 总线",
                f"要 {load['p5']} mA，CPU 只给 {p5_supply} mA，超 {abs(rest5)} mA",
                "官方原文：「如果组态要求的电源超出 CPU 提供的电源范围，"
                "则必须拆下一些模块」。5V 是 CPU 内部电源，**外部加不了**，"
                "只能拆模块或换更高供电能力的 CPU（V1.0 的 740 mA 只有 V2.x 的 1400 "
                "的一半，换固件版本不换硬件也解决不了）",
                basis="official", conf="确定")
        elif rest5 < p5_supply * margin:
            add("B5", "WARN", "5VDC 总线",
                f"要 {load['p5']} mA，CPU 给 {p5_supply} mA，余量只剩 "
                f"{rest5} mA（{rest5 / p5_supply * 100:.0f}%）",
                f"低于 {margin * 100:.0f}% 的余量阈值。再插一个模块就会超，"
                "而 5V 超了只能拆模块——建议现在就按「再加一个最重的模块」复核一遍",
                basis="inferred", conf="高度可能")

    if p24_supply is not None:
        rest24 = p24_supply - load["p24"]
        if rest24 < 0:
            add("B6", "ERROR", "24VDC 传感器电源",
                f"要 {load['p24']} mA，CPU 只给 {p24_supply} mA，差 {abs(rest24)} mA",
                "24V 超了**可以加外部 24V 电源**，这一点和 5V 不同。但官方明确警告："
                "**不能与 CPU 的传感器电源并联**（两个电源会互相顶，寿命缩短或直接坏），"
                "要分开给不同的点供电，只把公共端 M 连在一起",
                basis="official", conf="确定")
        elif rest24 < p24_supply * margin:
            add("B7", "WARN", "24VDC 传感器电源",
                f"要 {load['p24']} mA，CPU 给 {p24_supply} mA，余量只剩 "
                f"{rest24} mA（{rest24 / p24_supply * 100:.0f}%）",
                f"低于 {margin * 100:.0f}% 的余量阈值。注意 24V 账里已经含了本体 "
                f"{inputs or 0} 个输入点（{load['p24_in']} mA）与继电器线圈；"
                "再添一个 DR 模块或几个输入点就会超",
                basis="inferred", conf="高度可能")

    if load.get("unrated"):
        add("B15", "WARN", "功耗未核实",
            f"{len(load['unrated'])} 个模块的 5V/24V 消耗官方没给："
            + "、".join(sorted({disp_key(k) for k in load['unrated']}))
            + "，**未计入合计**",
            "这些是 G2 独有型号（DE16 / QT16 / AT08 / CM01 一类），"
            "S5619 与 S4050 只给型号与订货号、没给功耗表。"
            "本工具不编数字：请按《S7-200 SMART G2 系统手册》的电源预算表补上，"
            "或按最重的同点数量模块估（保守做法），再复核 5V 余量",
            basis="official", conf="确定")

    if fw == "G2V33":
        twins = sorted({disp_key(r["key"]) for r in ok_items
                        if r["key"] in G2_TWIN_KEYS})
        if twins:
            add("B16", "INFO", "G2 功耗按同型号推算",
                "、".join(twins) + " 的功耗沿用 V2 同型号表值",
                "G2 上这些模块换了新订货号，但点数与功能没变（S5619 表里同名同规格），"
                "功耗按 V2 表 4~表 7 的同型号值算——**是推算，不是 G2 手册的逐字数字**。"
                "G2 手册一旦给出新的电源预算表，以手册为准。"
                "真正未核实的是 DE16/QT16/AT08/CM01，那几条由 B15 点名",
                basis="inferred", conf="高度可能")

    if any(r["key"] == "DP01" for r in ok_items):
        add("B11", "WARN", "EM DP01",
            "按基线 150 mA 算的，通信端口激活后是 60 mA、带 5V 负载可到 180 mA",
            "官方表 7 给的是「30 mA；通信端口激活时 60 mA；通信端口加 90mA/5V "
            "负载时 180 mA；通信端口加 120mA/24V 负载时…」，括号里的基线是 150 mA。"
            "现场真跑起来取哪个值要看端口上接了什么，建议按 180 mA 复核余量",
            basis="official", conf="高度可能")

    # ---------------- 汇总 ----------------
    if ok_items:
        give5 = f"{p5_supply} mA" if p5_supply is not None else "未核实"
        give24 = f"{p24_supply} mA" if p24_supply is not None else "没有/未核实"
        add("B13", "INFO", "两本账",
            f"5V 用 {load['p5']} mA / 给 {give5}；"
            f"24V 用 {load['p24']} mA / 给 {give24}"
            f"（其中本体输入点 {load['p24_in']} mA）",
            "两本账分开看：5V 不够只能拆模块，24V 不够可以加外部电源。"
            "官方计算示例本身就是 5V 余 275 mA 而 24V 超 92 mA 的组合",
            basis="official", conf="确定")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def render(rows: list[dict], findings: list[dict], blind: list[str], cfg: dict) -> str:
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    n_em = sum(1 for r in rows if r["key"] and MODULES[r["key"]][4] == "EM")
    n_sb = sum(1 for r in rows if r["key"] and MODULES[r["key"]][4] == "SB")
    n_bad = sum(1 for r in rows if r["key"] is None)
    head = f"{n_em} 个扩展模块 + {n_sb} 个信号板"
    if n_bad:
        head += f" + {n_bad} 行认不出"
    head += "；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"
    if soft:
        head += f"，另有 {len(soft)} 条提示"

    L = ["S7-200 SMART 扩展能力与电源预算（离线）", "=" * 46, head]
    cpu = cfg.get("cpu")
    fw = cfg.get("fw")
    if cpu or fw:
        p5, p24 = supply(fw, cpu)
        _v5, _k5 = p5_lookup(fw, cpu)
        s5 = fmt_ma(p5) if _k5 else "未核实"
        L.append(f"CPU：{cpu or '未给'} / 固件 {fw_display(cfg.get('fw_raw'), fw) if fw else '未给（按 V2 算）'} / "
                 f"5V 供电 {s5} / 24V 传感器电源 {fmt_ma(p24)}")
    if rows:
        L += ["", "模块清单"]
        hdr = [("行", 4, True), ("槽", 4, True), ("类型", 5, False),
               ("型号", 8, False), ("5V mA", 8, True), ("24V mA", 8, True),
               ("说明", 0, False)]
        L.append(_row(hdr))
        for r in rows:
            if r["key"] is None:
                L.append("  " + " ".join([
                    _pad(str(r["line"]), 4, True),
                    _pad(str(r["slot"]) if r["slot"] is not None else "?", 4, True),
                    _pad("?", 5, False), _pad(r["model_raw"] or "—", 8, False),
                    _pad("—", 8, True), _pad("—", 8, True),
                    "认不出"]))
                continue
            m5, m24 = module_load(r["key"])
            kind = MODULES[r["key"]][4]
            # 功耗未核实的型号显示「—」而不是 None，并在说明里点出来源缺失
            s5 = f"{m5}" if m5 is not None else "—"
            s24 = f"{m24}" if m24 is not None else "—"
            note = MODULES[r["key"]][5]
            if (m5 is None or m24 is None) and "未给" not in note:
                note += "（功耗官方未给，未计入合计）"
            L.append("  " + " ".join([
                _pad(str(r["line"]), 4, True),
                _pad(str(r["slot"]) if r["slot"] is not None else "?", 4, True),
                _pad(kind, 5, False), _pad(disp_key(r["key"]), 8, False),
                _pad(s5, 8, True), _pad(s24, 8, True),
                note]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
        if soft:
            L.append(f"（另有 {len(soft)} 条提示，不是问题）")
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in sorted(soft, key=lambda x: x["code"]):
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [INFO ] {f['code']} {subj}{f['msg']}")
            if f.get("action"):
                L.append(f"          → {f['action']}")

    L += ["", "官方口径（西门子下载中心《S7-200 SMART 选型指南之电源需求》"
              "《S7-200 SMART 扩展模块》《CPU 连接的模块个数》）：",
          f"  · 扩展个数：V1.0 标准型 {MODULE_LIMITS['V1'][0]} 个 / V2.x {MODULE_LIMITS['V2'][0]} 个"
          f" + {MODULE_LIMITS['V2'][1]} 个信号板 / V3.0 {MODULE_LIMITS['V3.0'][0]} 个"
          f" + {MODULE_LIMITS['V3.0'][1]} 个信号板 / G2（V3.1 起）{MODULE_LIMITS['G2'][0]} 个"
          f" + {MODULE_LIMITS['G2'][1]} 个信号板；紧凑型 CR 与 CRs 都不支持扩展",
          f"  · 5V 供电：V1.0 标准型 740 mA、V2.0 起 1400 mA、G2 的 SR24 1680 mA"
          f"（S5620；ST32 未核实）；CR40/CR60 无 5V 输出",
          f"  · 24V 传感器电源：{P24_ALL} mA（除 CRs 外都有）；"
          "超出可加外部 24V 电源，但**不能与 CPU 的传感器电源并联**",
          "  · 5V 超了**只能拆模块**（官方原文「必须拆下一些模块」），外部加不了",
          "  · 本体每个输入点耗 24V **4 mA**；DR（继电器）每个输出点线圈 **11 mA**；"
          "DT（晶体管）输出由负载外部供电，不占 24V",
          "  · 个数上限**还要受 5V 预算限制**——个数没超也可能带不动",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _pad(text: str, width: int, right: bool) -> str:
    """按显示宽度补空格（中日韩字符算 2 格）。"""
    def w(s: str) -> int:
        return sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    s = str(text)
    pad = max(0, width - w(s))
    return (" " * pad + s) if right else (s + " " * pad)


def _row(cells: list[tuple[str, int, bool]]) -> str:
    """一格一格拼成一行；每格之间留一个空格，最后一格不补。"""
    out = []
    for i, (t, w, r) in enumerate(cells):
        if i == len(cells) - 1:
            out.append(str(t))
        else:
            out.append(_pad(t, w, r))
    return "  " + " ".join(out)


# ---------------------------------------------------------------- map
def render_map() -> str:
    L = ["S7-200 SMART 扩展能力与电源预算速查", "=" * 44, ""]
    L += ["一、两个数决定「能不能扩」：个数上限（按固件分代）", ""]
    L.append(_row([("固件", 13, False), ("扩展模块", 10, True),
                   ("信号板", 8, True), ("备注", 0, False)]))
    # 这一节是**个数**，按硬件代走 MODULE_LIMITS；供电表的桶（LIMITS）只用于 5V 那本账。
    # 行名写「V3.1 起（G2）」而不是「V3.3」：16 个扩展位从 V3.1 的 G2 就有，
    # 写成 V3.3 会让 V3.1/V3.2 的 G2 用户以为自己是 8 个。
    for label, note, fam in (("V1.0", "官方 V1.0 供电表只列 6 款型号", "V1"),
                             ("V2.x", "V2.0~V2.8 都按这一行", "V2"),
                             ("V3.0", "V3.0 起 8+2，两个以太网口", "V3.0"),
                             ("V3.1 起（G2）", "G2 硬件 16+2；V3.3 新增 SR24", "G2")):
        em, sb = MODULE_LIMITS[fam]
        L.append(_row([(label, 13, False), (str(em), 10, True),
                       (str(sb), 8, True), (note, 0, False)]))
    L += ["", "  紧凑型：CR40 / CR60 / CR20s / CR30s / CR40s / CR60s —— **一个都扩不了**",
          "  CR40/CR60 有 24V 但**没有 5V**；CR20s~CR60s **连 24V 传感器电源都没有**", ""]

    L += ["二、两本账：5V 总线 与 24V 传感器电源", ""]
    L.append(_row([("项目", 18, False), ("V1.0", 10, True),
                   ("V2.0 起", 10, True), ("超了怎么办", 0, False)]))
    L.append(_row([("5VDC 逻辑电源", 18, False), ("740 mA", 10, True),
                   ("1400 mA", 10, True), ("**只能拆模块**", 0, False)]))
    L.append(_row([("24VDC 传感器电源", 18, False), ("300 mA", 10, True),
                   ("300 mA", 10, True),
                   ("可加外部 24V（**不能并联**）", 0, False)]))
    L += ["",
          "  G2（V3.3）另算一行：**SR24 = 1680 mA**（S5620 逐字给的），"
          "ST32 官方页本轮没读到 → 标「未核实」，",
          "  不拿 V2 的 1400 mA 或 SR24 的 1680 mA 顶替。",
          "  两本账**分开算**。官方计算示例：CPU SR40 + 3×EM DR08 + 1×EM DE08 →",
          "    5V  用 465 / 740 → 余 275 mA（够）",
          "    24V 用 392 / 300 → **超 92 mA**（不够）",
          "  所以「5V 够」不能推出「24V 够」，反过来也一样。", ""]

    L += ["三、模块消耗表（官方表 4~表 7，逐个照抄）", ""]
    L.append(_row([("型号", 7, False), ("类型", 5, False), ("5V", 6, True),
                   ("24V", 6, True), ("说明", 0, False)]))
    for key, (p5, p24, n_in, n_rel, kind, desc) in MODULES.items():
        extra = ""
        if p5 is None or p24 is None:
            pass                      # 功耗未核实：不摆算式，免得像「已算过」
        elif n_in and n_rel:
            extra = f"（输入 {n_in}×4 + 线圈 {n_rel}×11）"
        elif n_in:
            extra = f"（输入 {n_in}×4）"
        elif n_rel:
            extra = f"（线圈 {n_rel}×11）"
        elif key in ANALOG_KEYS:
            extra = "（无负载值）"
        s5 = str(p5) if p5 is not None else "—"
        s24 = module_load(key)[1]
        s24 = str(s24) if s24 is not None else "—"
        L.append(_row([(disp_key(key), 7, False), (kind, 5, False), (s5, 6, True),
                       (s24, 6, True),
                       (desc + extra, 0, False)]))
    L += ["",
          "  **DT 与 DR 的 24V 不是一回事**：DT（晶体管）输出由负载外部供电，"
          "24V 一栏是 0；",
          "  DR（继电器）每点线圈 11 mA。按 DT 算、现场装 DR，24V 立刻不够。", ""]

    L += ["四、本体输入点也要扣 24V", "",
          "  官方表 3：CPU 上的数字量输入**每点 4 mA**（从 24V 传感器电源出）。",
          "  所以 24V 账 = 本体输入点数×4 + 各模块的 24V 消耗。", ""]
    L.append(_row([("CPU", 10, False), ("本体输入", 10, True),
                   ("满配耗 24V", 12, True)]))
    for cpu, n in (("SR20/ST20", 12), ("SR30/ST30", 18),
                   ("SR40/ST40", 24), ("SR60/ST60", 36),
                   ("SR24（G2）", 16), ("ST32（G2）", 16)):
        L.append(_row([(cpu, 10, False), (str(n), 10, True),
                       (f"{n * 4} mA", 12, True)]))
    L += ["", "  官方示例里 SR40 的 24 点输入正是按 24×4 = 96 mA 算的。", ""]

    L += ["五、五条处理原则", "",
          "  1. **5V 超了只能拆模块**——官方原文「必须拆下一些模块」，外部加不了；",
          "  2. **24V 超了可以加外部 24V 电源**，但**绝不能与 CPU 的传感器电源并联**，"
          "要分开供电、只把公共端 M 连在一起；",
          "  3. **个数没超不等于带得动**——官方注明「模块连接个数还需要受 CPU 5V "
          "电源预算限制」；",
          "  4. **换固件版本不换硬件解决不了 5V**——740 mA 是 V1.0 硬件的额定值；",
          "  5. **非隔离的 M 端必须接到同一个参考电位**，接错会烧模块。", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


# ---------------------------------------------------------------- calc
class _BadInput(Exception):
    """`calc` 的参数值认不出。

    以前每处 `return` 一句错误文本，main 再拿**文本前缀**去猜要不要退 3
    （`out.startswith(('用法', '固件版本认不出', …))`）。退出码挂在措辞上：
    新加一条没进这张表的错误分支，调用方看到的就是「算成功了」。
    判据在 `test_exit_contract_check` 第 9 节。
    """


def render_calc(args) -> str:
    cpu = norm_cpu(args.cpu or "")
    if not cpu:
        raise _BadInput(
            "用法：--cpu SR40 [--fw V2] --modules DE08,DR08 --sb DT04 --inputs 24\n"
            "  例：python power_budget.py calc --cpu SR40 --fw V2 "
            "--modules DE08,DR08,DR08,DE08 --sb DT04 --inputs 24")
    fw = norm_fw(args.fw) if args.fw else "V2"
    if args.fw and fw is None:
        raise _BadInput(f"固件版本认不出：{args.fw}（写 V1 / V2 / V3 或 1.0 / 2.6 / 3.0）")
    if cpu not in CPU_DI:
        raise _BadInput(f"CPU 型号认不出：{args.cpu}")

    items = []
    bad = []
    for chunk in (args.modules or "").split(","):
        if not chunk.strip():
            continue
        kind, key = norm_model(chunk)
        if key is None:
            bad.append(chunk.strip())
        else:
            items.append({"key": key})
    for chunk in (args.sb or "").split(","):
        if not chunk.strip():
            continue
        kind, key = norm_model(chunk)
        if key is None or MODULES[key][4] != "SB":
            bad.append(chunk.strip())
        else:
            items.append({"key": key})
    if bad:
        raise _BadInput(f"型号认不出：{', '.join(bad)}（用 map 看可填的型号表）")

    max_em, max_sb = limits_for(args.fw or fw, cpu)
    n_em = sum(1 for it in items if MODULES[it["key"]][4] == "EM")
    n_sb = sum(1 for it in items if MODULES[it["key"]][4] == "SB")

    inputs = args.inputs
    if inputs is None:
        inputs = CPU_DI.get(cpu, 0)

    p5, p24 = supply(fw, cpu)
    load = total_load(items, inputs)
    margin = parse_pct(args.margin) if args.margin else DEFAULT_MARGIN

    L = ["S7-200 SMART 扩展与电源预算反算", "=" * 40,
         f"CPU：{cpu} / 固件 {fw_display(args.fw, fw)} / {n_em} 个扩展模块 + {n_sb} 个信号板 / "
         f"本体输入 {inputs} 点", ""]
    L.append(f"个数：扩展模块 {n_em} / {max_em}，信号板 {n_sb} / {max_sb}"
             + ("  → **超了**" if (n_em > max_em or n_sb > max_sb) else "  → 个数够"))
    L.append("")
    _v5, p5_known = p5_lookup(fw, cpu)
    give5 = (f"给 {fmt_ma(p5):>8}" if p5_known
             else "给    未核实")
    L.append(f"5V  要 {load['p5']:>6} mA / {give5}"
             + (f"  → 余 {p5 - load['p5']} mA" if p5_known and p5
                else ("  → 无 5V 输出" if p5_known else "")))
    L.append(f"24V 要 {load['p24']:>6} mA / 给 {fmt_ma(p24):>8}"
             + (f"  → 余 {p24 - load['p24']} mA" if p24 else "  → 无 24V 输出"))
    L.append("")
    if p5_known and p5:
        rest5 = p5 - load["p5"]
        if rest5 < 0:
            L.append(f"**5V 超 {abs(rest5)} mA** —— 只能拆模块（外部加不了）")
        elif rest5 < p5 * margin:
            L.append(f"5V 余量 {rest5 / p5 * 100:.0f}%，低于 {margin * 100:.0f}% 阈值")
        else:
            L.append(f"5V 余量 {rest5 / p5 * 100:.0f}%，够")
    elif not p5_known:
        L.append(f"{cpu}（{fw_display(args.fw, fw)}）的 5VDC 供电能力**未核实**——不判 5V 够不够，"
                 f"不要拿别的型号数字顶替")
    if p24:
        rest24 = p24 - load["p24"]
        if rest24 < 0:
            L.append(f"**24V 差 {abs(rest24)} mA** —— 加外部 24V 电源（不能与传感器"
                     f"电源并联）")
        elif rest24 < p24 * margin:
            L.append(f"24V 余量 {rest24 / p24 * 100:.0f}%，低于 {margin * 100:.0f}% 阈值")
        else:
            L.append(f"24V 余量 {rest24 / p24 * 100:.0f}%，够")
    if n_em > max_em or n_sb > max_sb:
        L.append(f"**个数超限**：{fw_display(args.fw, fw)} 最多 {max_em} 个扩展模块 + {max_sb} 个信号板")
    L += ["", "逐项："]
    for key, m5, m24 in load["detail"]:
        s5 = f"{m5:>5}" if m5 is not None else "   — "
        s24 = f"{m24:>5}" if m24 is not None else "   — "
        note = MODULES[key][5]
        if (m5 is None or m24 is None) and "未给" not in note:
            note += "（功耗官方未给，未计入合计）"
        L.append(f"  {_pad(disp_key(key), 8, False)}{s5} mA  {s24} mA  {note}")
    L.append(f"  {_pad('本体输入', 8, False)}{0:>5} mA  {load['p24_in']:>5} mA  "
             f"{inputs} 点 × 4 mA")
    if load["unrated"]:
        names = "、".join(sorted({disp_key(k) for k in load["unrated"]}))
        L += ["", f"**注意**：{names} 的 5V/24V 消耗官方没给（S5619 只给型号与订货号），"
                  f"上面的余量**不含这几个模块**。按手册电源预算表补数字后再复核，"
                  f"或按最重的同点数量模块保守估算。"]
    return "\n".join(L)


# ---------------------------------------------------------------- demo
DEMO = """槽位,型号,备注
1,EM DT32,1号槽 32点晶体管
2,EM DT32,2号槽 32点晶体管
3,EM DT32,3号槽 32点晶体管
4,EM DT32,4号槽 32点晶体管
5,EM DE08,5号槽（V1.0 上第 5 个，超个数）
6,SB DT04,信号板 2入2出
7,SB AQ01,第二个信号板（V1.0 只允许 1 个）
8,EM ZZ99,型号乱写（故意）
9,EM DE08,槽位越界（故意）
1,EM DR08,槽位 1 重复（故意）
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="power_budget.py",
        description="S7-200 SMART 扩展能力与电源预算核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：个数上限、两本账、模块消耗表、五条原则")
    sub.add_parser("demo", help="输出一份故意留错的模块清单 CSV")

    pc = sub.add_parser("calc", help="按模块清单反算 5V / 24V 两本账")
    pc.add_argument("--cpu", required=False, help="CPU 型号，如 SR40 / ST60 / CR40")
    pc.add_argument("--fw", default=None, help="固件代次：V1.0 / V2.0 / V2.8 / V3.0")
    pc.add_argument("--modules", default="", help="扩展模块清单，逗号分隔，如 DE08,AE04,DR08")
    pc.add_argument("--sb", default="", help="信号板清单，逗号分隔，如 SB_AE01")
    pc.add_argument("--inputs", type=int, default=None, help="本体数字量输入点数（不给则按型号推算）")
    pc.add_argument("--margin", default=None, help="余量百分比，默认 20")

    pk = sub.add_parser("check", help="核对模块清单 CSV")
    pk.add_argument("file", help="电源预算表 CSV（模块、数量、5V/24V 电流）")
    pk.add_argument("--cpu", default=None, help="CPU 型号，如 SR40 / ST60 / CR40")
    pk.add_argument("--fw", default=None, help="固件代次：V1.0 / V2.0 / V2.8 / V3.0")
    pk.add_argument("--inputs", type=int, default=None, help="本体数字量输入点数（不给则按型号推算）")
    pk.add_argument("--margin", default=None, help="余量百分比，默认 20")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0
    if args.cmd == "calc":
        try:
            out = render_calc(args)
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        print(out)
        return 0
    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        margin = parse_pct(args.margin) if args.margin else DEFAULT_MARGIN
        if args.margin and margin is None:
            print(f"余量阈值认不出：{args.margin}（写 20% 或 0.2）")
            return 3
        cpu = norm_cpu(args.cpu) if args.cpu else None
        fw = norm_fw(args.fw) if args.fw else None
        if args.fw and fw is None:
            print(f"固件版本认不出：{args.fw}（写 V1 / V2 / V3 或 1.0 / 2.6 / 3.0）")
            return 3
        cfg = {"cpu": cpu, "cpu_raw": args.cpu, "fw": fw, "fw_raw": args.fw,
               "inputs": args.inputs,
               "margin": margin}
        findings, blind = check(rows, cfg)
        if args.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render(rows, findings, blind, cfg))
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
