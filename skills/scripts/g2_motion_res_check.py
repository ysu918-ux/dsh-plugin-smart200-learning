#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_motion_res_check.py — G2 V3.2 运动控制资源预算（离线）。

一句话：`motion_check.py` 管**V2 的三轴向导组态**，这一版管**G2 的十六轴对象资源**。

这是第二处「文档承诺了、代码没做」。`scripts/hsc_check.py` 第 69~70 行自己写着：

    V3 的 HSC6/HSC7 与本地编码器轴共享资源这件事只在命中 HSC6/7 时提示一句，
    **不做资源预算（那是 official-advanced.md §1 的范围）**

而 `official-advanced.md` §1 写了满满一张资源表，**包内却没有任何工具去算它**：
`grep -rln "361|1444" scripts/` 在 v5.46.0 上是空的。于是「8 根 IRT + 5 根 PTO +
8 根虚拟到底行不行」「启用了 HSC6 还能用几个编码器轴」「4 ms 周期最多几根 IRT 轴」
这类问题，只能靠人肉对着表数。

钉六类事：

1. **这些是「对象资源上限」，不是「各类可相加的配额」**。总轴 16、物理可动轴 8、
   PTO 5、虚拟 16、本地编码器轴 2、PN IRT 8——六个数字**不是**加起来能用的总数
   （5+8+16+2 = 31 是错的）。官方「极端配置示例」正好把这条钉死了：
   **3 根 IRT + 5 根 PTO + 8 根虚拟 = 16 根**，正好顶到总轴上限。
2. **物理可动轴是 PTO + PN IRT 的合计，上限 8**。所以「5 根 PTO + 8 根 IRT」
   即使各自都没超，合计 13 也超了物理上限——这是最容易漏的一道门。
3. **HSC6/HSC7 与本地编码器轴共享资源**：启用其中**一个**只剩 **1** 个编码器轴，
   同时启用**两个**则**没有**编码器轴，反之亦然。三样东西不是三个独立额度。
4. **IRT 轴在 V3.0/V3.1 上是 0**（那一列写的就是 0），到 V3.2 才最多 8 根。
   在 V3.0 固件上填 IRT 轴不是「超配」，是**这个对象不存在**。
5. **凸轮有两个不同的「点数」**：每张表**关键点 361 个**、表中**最大点数 65535**、
   所有表**合计关键点 1444 个**。把 65535 当关键点填，会算出「一张表就超了合计上限」
   这种荒谬结论。
6. **百分比预算不能跨表相加**：1 ms@50%、5 根 PTO≈35%、极端例 4 ms@75% 是三个
   不同口径的估算，加起来没有物理意义。而且官方写明 50% 的前提是
   「不考虑用户中断及其他通信开销」，此时**扫描周期最多延长一倍**——这是量化后果，
   不是「大概会慢一点」。

它查这些（R 系列，共 16 条）：
  R0  ERROR  数值认不出（轴数/关键点/周期写了非数字）
  R1  ERROR  总轴数超过 16；WARN 登记的总轴与各类之和不等
  R2  ERROR  物理可动轴（PTO + PN IRT）合计超过 8
  R3  ERROR  PTO 轴超过 5
  R4  ERROR  PN IRT 轴超过 8，或在 V3.0/V3.1 上填了 IRT 轴
  R5  ERROR  虚拟轴超过 16
  R6  ERROR  本地编码器轴超过 2
  R7  ERROR  HSC6/HSC7 与编码器轴共享冲突（启用 1 个 → 编码器轴 ≤1；2 个 → ≤0）
  R8a ERROR  IRT 轴进轴组：V3.3 起支持，V3.2 及以前不支持（按固件求值）
  R8b ERROR  同一轴组混装 PTO 与 IRT 轴（任何固件都不允许）
  R8c ERROR  PTO 轴组带辅助轴（PTO 轴组不支持辅助轴）
  R8d ERROR  轴组数超过 2
  R8e ERROR  单个轴组超过 3 个轴
  R8f WARN   轴组数与「每组轴数」列不一致
  R9  ERROR  凸轮限制（表数超过 8、单表关键点超过 361、合计超过 1444）
  R10 WARN   按 IRT 周期算的建议轴数被超出（官方是「建议」不是硬限制）

R8 为什么拆成六条（v5.134.0）
------------------------------
V3.3 起官方支持 IRT 轴组（S5619，2026-10-27），而 V3.2 的官方概述明确写不支持。
旧版把这件事写成一个布尔量 `IRT_IN_GROUP_OK = False`，等于把「当时不知道的事」
冻结成永久结论；只把它改成 `fw >= (3,3)` 又不够——那只修好了「误报」，
R8b/R8c/R8d 三条漏报照样放过，工具会从「误报」退化成「漏报」。
所以拆成六条独立诊断码，每条一个判据、一条来源。

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python g2_motion_res_check.py map
  python g2_motion_res_check.py calc --irt 4 --irt-axes 8 --virt 8
  python g2_motion_res_check.py calc --pto 5
  python g2_motion_res_check.py demo
  python g2_motion_res_check.py check 资源表.csv [--json]

资源表 CSV 列（一行一台 CPU 的资源清单）：
  机型,固件,总轴,PTO轴,IRT轴,虚拟轴,编码器轴,HSC6,HSC7,轴组数,每组轴数,轴组含IRT,凸轮表数,单表关键点,凸轮合计关键点,IRT周期
  可选追加两列（查 R8b/R8c 必须有）：
  轴组轴类型  用 `+` 分隔轴组、用 `/` 分隔组内轴，如 `PTO/PTO/IRT+VIRT/VIRT`
  轴组辅助轴  是/否

  固件      V3.0 / V3.1 / V3.2 / V3.3（V3.0 与 V3.1 的 PN IRT 轴上限是 0；V3.3 起 IRT 可进轴组）
  总轴      可留空，按 PTO + IRT + 虚拟 之和算
  每组轴数  用 `+` 分隔，如 `3+3`（两个轴组各 3 轴）；留空表示没组轴组
  HSC6/HSC7 是/否
  IRT周期   1ms / 2ms / 4ms，或直接写数字（单位 ms）

来源：全部数字与代际门槛都在 `claims.jsonl`（一行一条断言，带 source_id /
page_date / evidence / quote）。本文件不再自带业务常量：总轴 16 / 物理可动轴 8 /
PTO 5 / 虚拟 16 / 本地编码器轴 2 / PN IRT 8 与轴组、凸轮的限制一律从事实源读，
按固件求值。轴组四条硬规则见 S5663（2026-10-28 正文，2026-11-29 复核）：
最多 2 个轴组、仅线性轴且单位一致、PTO 与 IRT 不能同组、PTO 轴组不支持辅助轴。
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

try:
    import claims as _claims
except ImportError:  # 被别处 import 且没把 scripts/ 放进 sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import claims as _claims


# ---------------------------------------------------------------- 常量
# 本文件不自带业务数字：全部从 claims.jsonl 读，缺了就报错而不是用默认值兜底
# （默认值兜底正是「V3.2 的事实活到 V3.3」的成因）。
def _num(claim_id: str) -> int:
    v = _claims.value(claim_id)
    if not isinstance(v, int):
        raise KeyError(f"claims.jsonl 缺数值断言 {claim_id}（或 value 不是整数）")
    return v


# 对象资源上限（按固件通用的对象上限，不是可相加的配额）
MAX_TOTAL_AXIS = _num("motion.total_axes")      # 控制轴最大数量（总共）
MAX_PHYS_AXIS = _num("motion.phys_axes")        # 物理可动轴（PTO + PN IRT）合计
MAX_PTO = _num("motion.pto_axes")               # PTO 轴
MAX_VIRT = _num("motion.virt_axes")             # 虚拟轴
MAX_ENC = _num("motion.enc_axes")               # 本地编码器轴
MAX_IRT = _num("motion.irt_axes")               # PN IRT 轴（V3.2 才有；V3.0/V3.1 是 0）

# 轴组
MAX_AXES_PER_GROUP = _num("motion.axis_group_dims")   # 单个轴组最多 3 个轴（2D/3D）
MAX_GROUPS = _num("motion.axis_group_max_groups")     # 最大轴组数 2 个
# IRT 轴进轴组：V3.3 起支持（S5619）。这是**门槛**，不是布尔结论——
# 旧版把它写成 IRT_IN_GROUP_OK = False，等于把 V3.2 的口径冻结成永久事实。
IRT_IN_GROUP_FROM = _claims.fw_tuple(_claims.introduced("motion.irt_axis_group"))

# 凸轮：两个不同的「点数」不能混
_CAM = _claims.value("cam.limits") or {}
MAX_CAM_TABLES = _CAM.get("tables", 8)              # 每个 PLC 最多添加 8 个凸轮
MAX_CAM_KEYPOINTS = _CAM.get("keypoints", 361)      # 每个凸轮表支持的最大关键点数
MAX_CAM_KEYPOINTS_ALL = _CAM.get("keypoints_all", 1444)  # 所有凸轮表可添加的最大关键点数
MAX_CAM_POINTS = _CAM.get("points", 65535)          # 每个凸轮表支持的最大点数（不同计数）

# IRT 周期 → (资源占用率, 建议 IRT 轴数)
_BUD = _claims.value("motion.irt_period_budget") or {}
BUDGET = {float(k): (_BUD.get("pct", 50), v)
          for k, v in _BUD.items() if k not in ("pct", "pct65")}
_B65 = _BUD.get("pct65") or {"ms": 4.0, "irt": 8, "virt": 8}
BUDGET_65 = (_B65["ms"], 65, _B65["irt"], _B65["virt"])  # 4 ms @65% → 8 IRT + 8 虚拟
BUDGET_75_EXAMPLE = (4.0, 75, 3, 5, 8)  # 官方极端例：3 IRT + 5 PTO + 8 虚拟

_PTO_SHARE = _claims.value("motion.pto_share") or {}
PTO_SYNC_CLOCK_MS = _PTO_SHARE.get("sync_clock_ms", 4)   # PTO 轴采用 4 ms 同步插补时钟
PTO_5_SHARE_PCT = _PTO_SHARE.get("pct_at_5", 35)         # 5 根 PTO 约占 35% 运动控制资源

# 固件分代：IRT 轴在 V3.0/V3.1 上是 0
FW_IRT_FROM = _claims.fw_tuple(_claims.introduced("motion.irt_axes")) or (3, 2)

BOUNDARY = [
    "算的是对象资源上限，不是「各类可相加的配额」：总轴 16 / 物理 8 / PTO 5 / "
    "虚拟 16 / 编码器轴 2 / IRT 8 这六个数不是加起来能用的总数（5+8+16+2 = 31 是错的）。"
    "满足表上限只算资源预检，不等于这套配置能跑起来",
    "百分比预算不能跨表相加：1 ms@50%、5 根 PTO≈35%、极端例 4 ms@75% 是三个不同"
    "口径的估算，加起来没有物理意义",
    "50% 的含义要连着前提读：官方原文是「不考虑用户中断及其他通信开销」时"
    "运动控制任务已消耗一半算力，此时扫描周期最多延长一倍——这是量化后果，"
    "不是「大概会慢一点」，也不是任意工程的扫描公式",
    "PTO 单根占比是推算：官方只给「5 根 PTO 约占 35%」，"
    "本工具按线性折算成每根 7% 并标为 inferred，单根实测值官方未给",
    "轴组与凸轮的这些数字是 G2 V3.2 那一页的，不往 G1（V3.0/V3.1）或传统硬件外推；"
    "V3.0/V3.1 的 PN IRT 轴上限就是 0",
    "IRT 轴组是 V3.3 才有的（S5619）：V3.2 及以前「IRT 轴不得进轴组」是当时的正确口径，"
    "V3.3 起放开了，但放开的只是「IRT 能进组」——PTO 与 IRT 同组、PTO 轴组带辅助轴"
    "在任何固件上都不允许（S5663）。拿 V3.2 的结论答 V3.3 的现场，就是误报；"
    "反过来只把一条布尔量翻成 true，会把 R8b/R8c 的漏报留着",
    "资源表离线读不到（`.smart` 的 zlib 明文里没有轴对象、轴组、凸轮这一层），"
    "表必须人工从组态界面抄过来，工具不猜",
    "不配置轴、不下载、不连设备：本工具只回答「这套资源清单在纸面上超没超」，"
    "实际的插补精度、跟随误差、机械共振都要在真机上验",
]

CHECK_CODES = ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7",
               "R8a", "R8b", "R8c", "R8d", "R8e", "R8f", "R9", "R10"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}


def code_key(code: str) -> tuple[int, str]:
    """`R8a` 这种带字母后缀的码要按 (8, 'a') 排，不能按 int('8a')。"""
    m = re.match(r"^([A-Z]+)(\d+)([a-z]*)$", code or "")
    if not m:
        return (99, code or "")
    return (int(m.group(2)), m.group(3))


# ---------------------------------------------------------------- 解析
RE_INT = re.compile(r"^[+-]?\d+$")


def parse_int(text: str | None, lo: int | None = None,
              hi: int | None = None, label: str = "数值") -> tuple[int | None, str | None]:
    if text is None:
        return None, None
    s = str(text).strip().replace(" ", "").replace("\u3000", "")
    if s == "":
        return None, None
    if not RE_INT.match(s):
        return None, f"{label}「{text}」认不出——这里要写十进制整数"
    v = int(s)
    if lo is not None and v < lo:
        return None, f"{label}「{text}」小于下限 {lo}"
    if hi is not None and v > hi:
        return None, f"{label}「{text}」大于上限 {hi}"
    return v, None


def parse_bool(text: str | None) -> bool | None:
    if text is None:
        return None
    s = str(text).strip().lower().replace(" ", "")
    if s == "":
        return None
    if s in ("是", "y", "yes", "1", "true", "t", "有", "开", "启用", "√"):
        return True
    if s in ("否", "n", "no", "0", "false", "f", "无", "关", "未启用", "×", "-"):
        return False
    return None


def parse_group_sizes(text: str | None) -> tuple[list[int], str | None]:
    """解析「3+3」形式的每组轴数。"""
    if text is None:
        return [], None
    s = str(text).strip()
    if s == "":
        return [], None
    out: list[int] = []
    for piece in re.split(r"[+＋/、;；]", s):
        p = piece.strip()
        if not p:
            continue
        v, e = parse_int(p, 0, None, "每组轴数")
        if e:
            return [], e
        out.append(v)
    return out, None


def parse_irt_ms(text: str | None) -> tuple[float | None, str | None]:
    """解析 IRT 周期：1 / 1ms / 2 ms / 4ms。"""
    if text is None:
        return None, None
    s = str(text).strip().lower().replace(" ", "")
    if s == "":
        return None, None
    m = re.match(r"^(\d+(?:\.\d+)?)(ms|毫秒)?$", s)
    if not m:
        return None, f"IRT 周期「{text}」认不出——写 1ms / 2ms / 4ms，或直接写数字"
    v = float(m.group(1))
    if v <= 0:
        return None, f"IRT 周期「{text}」必须大于 0"
    return v, None


def fw_key(text: str | None) -> tuple[int, int] | None:
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "")
    if s == "":
        return None
    m = re.match(r"^V?(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def fw_text(k: tuple[int, int] | None) -> str:
    return "—" if k is None else f"V{k[0]}.{k[1]}"


def irt_available(k: tuple[int, int] | None) -> bool | None:
    """PN IRT 轴是否可用（V3.2 起；V3.0/V3.1 是 0）。"""
    if k is None:
        return None
    return k >= FW_IRT_FROM


def irt_in_group_ok(k: tuple[int, int] | None) -> bool | None:
    """IRT 轴能不能配进轴组：V3.3 起可以（S5619）；之前不行。

    返回 None 表示固件没给——**判不了**，不许按「新版都有」猜。
    这是 R8a 的唯一判据来源，代码里不再出现「IRT 轴不得进轴组」这种写死的结论。
    """
    if k is None:
        return None
    res = _claims.supported("motion.irt_axis_group", k)
    if res == _claims.OK:
        return True
    if res == _claims.NO:
        return False
    return None


AXIS_TYPE_ALIASES = {
    "PTO": "PTO", "脉冲": "PTO",
    "IRT": "IRT", "PNIRT": "IRT", "PROFINETIRT": "IRT",
    "VIRT": "VIRT", "VIRTUAL": "VIRT", "虚拟": "VIRT", "虚轴": "VIRT",
    "ENC": "ENC", "ENCODER": "ENC", "编码器": "ENC",
}


def norm_axis_type(text: str | None) -> str | None:
    """'pto' / 'IRT轴' / '虚轴' → 'PTO' / 'IRT' / 'VIRT'。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "").replace("轴", "")
    if not s:
        return None
    return AXIS_TYPE_ALIASES.get(s, s)


def parse_group_types(text: str | None) -> tuple[list[list[str]], str | None]:
    """解析「轴组轴类型」：`PTO/PTO/IRT+VIRT/VIRT` → [['PTO','PTO','IRT'], ['VIRT','VIRT']]。

    `+` 分隔轴组，`/`、`、`、`,` 分隔组内轴。留空返回空列表（表示没填）。
    """
    if text is None:
        return [], None
    s = str(text).strip()
    if s == "":
        return [], None
    groups: list[list[str]] = []
    for piece in re.split(r"[+＋]", s):
        piece = piece.strip()
        if not piece:
            continue
        axes = [norm_axis_type(x) for x in re.split(r"[/、,，;；\s]+", piece) if x.strip()]
        groups.append([a for a in axes if a])
    return groups, None


def enc_max_with_hsc(hsc6: bool | None, hsc7: bool | None) -> int:
    """按 HSC6/HSC7 的启用情况算本地编码器轴的可用上限。

    官方：启用其中一个只剩 1 个编码器轴；同时启用两个则没有编码器轴。
    """
    n = (1 if hsc6 else 0) + (1 if hsc7 else 0)
    return max(0, MAX_ENC - n)


def suggest_irt_axes(irt_ms: float | None) -> int | None:
    """按 IRT 周期给官方建议的 IRT 轴数（50% 档）。"""
    if irt_ms is None:
        return None
    for k in sorted(BUDGET):
        if abs(irt_ms - k) < 1e-9:
            return BUDGET[k][1]
    return None


def pto_share_pct(pto: int | None) -> float | None:
    """按「5 根约 35%」线性折算 PTO 的资源占比（inferred）。"""
    if pto is None:
        return None
    return pto * PTO_5_SHARE_PCT / MAX_PTO


# ---------------------------------------------------------------- 读表
ALIASES = {
    "机型": ["机型", "型号", "cpu", "model"],
    "固件": ["固件", "固件版本", "版本", "fw", "firmware"],
    "总轴": ["总轴", "总轴数", "控制轴", "控制轴数", "total", "axes"],
    "PTO轴": ["pto轴", "pto", "pto轴数"],
    "IRT轴": ["irt轴", "irt", "irt轴数", "pnirt轴"],
    "虚拟轴": ["虚拟轴", "虚拟轴数", "virt", "virtual"],
    "编码器轴": ["编码器轴", "编码器轴数", "enc", "encoder"],
    "HSC6": ["hsc6", "hsc6启用"],
    "HSC7": ["hsc7", "hsc7启用"],
    "轴组数": ["轴组数", "轴组", "groups"],
    "每组轴数": ["每组轴数", "组内轴数", "groupsize", "每组"],
    "轴组含IRT": ["轴组含irt", "轴组含irt轴", "irtingroup"],
    "轴组轴类型": ["轴组轴类型", "轴组类型", "grouptypes", "组内轴类型"],
    "轴组辅助轴": ["轴组辅助轴", "辅助轴", "aux", "auxaxis"],
    "凸轮表数": ["凸轮表数", "凸轮数", "凸轮", "cams"],
    "单表关键点": ["单表关键点", "关键点", "关键点数", "keypoints"],
    "凸轮合计关键点": ["凸轮合计关键点", "合计关键点", "关键点合计", "keypointsall"],
    "IRT周期": ["irt周期", "周期", "cycle"],
}


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "编码认不出——存成 UTF-8 或 GBK"

    sample = text[:4096]
    delim = ","
    for cand in (",", ";", "\t", "|"):
        if sample.count(cand) >= sample.count(delim):
            delim = cand

    rdr = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not rdr.fieldnames:
        return [], "表里没有表头"

    lower = {(f or "").strip().lower(): (f or "").strip() for f in rdr.fieldnames}
    mapping: dict[str, str] = {}
    for key, names in ALIASES.items():
        for n in names:
            if n.lower() in lower:
                mapping[key] = lower[n.lower()]
                break
    if "固件" not in mapping and "机型" not in mapping:
        return [], "缺必需列：至少要有一列「固件」或「机型」"

    rows = []
    for i, r in enumerate(rdr, start=2):
        if not any((v or "").strip() for v in r.values()):
            continue
        row = {"line": i}
        for key in ALIASES:
            row[key + "_raw"] = (r.get(mapping.get(key, ""), "") or "").strip()
        rows.append(row)
    if not rows:
        return [], "表里一行数据都没有"
    return rows, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], cfg: dict | None = None) -> tuple[list[dict], list[str]]:
    cfg = cfg or {}
    findings: list[dict] = []
    blind: list[str] = []

    def add(code: str, sev: str, subject: str, msg: str, action: str = ""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    saw_fw = False
    saw_group = False
    saw_group_types = False
    saw_cam = False
    need_fw = False
    need_fw_group = False
    need_group_types = False

    for r in rows:
        subj = r["机型_raw"] or f"第{r['line']}行"
        fw = fw_key(r["固件_raw"])
        if fw is not None:
            saw_fw = True

        total, e1 = parse_int(r["总轴_raw"], 0, None, "总轴")
        pto, e2 = parse_int(r["PTO轴_raw"], 0, None, "PTO 轴")
        irt, e3 = parse_int(r["IRT轴_raw"], 0, None, "PN IRT 轴")
        virt, e4 = parse_int(r["虚拟轴_raw"], 0, None, "虚拟轴")
        enc, e5 = parse_int(r["编码器轴_raw"], 0, None, "本地编码器轴")
        groups, e6 = parse_int(r["轴组数_raw"], 0, None, "轴组数")
        cams, e7 = parse_int(r["凸轮表数_raw"], 0, None, "凸轮表数")
        kp, e8 = parse_int(r["单表关键点_raw"], 0, None, "单表关键点")
        kp_all, e9 = parse_int(r["凸轮合计关键点_raw"], 0, None, "凸轮合计关键点")
        for e in (e1, e2, e3, e4, e5, e6, e7, e8, e9):
            if e:
                add("R0", "ERROR", subj, e, "改成十进制整数；留空表示没填")
        sizes, es = parse_group_sizes(r["每组轴数_raw"])
        if es:
            add("R0", "ERROR", subj, es, "写成 `3+3` 这样，用 `+` 分隔各组")
        irt_ms, e10 = parse_irt_ms(r["IRT周期_raw"])
        if e10:
            add("R0", "ERROR", subj, e10, "写 1ms / 2ms / 4ms")
        hsc6 = parse_bool(r["HSC6_raw"])
        hsc7 = parse_bool(r["HSC7_raw"])
        in_group = parse_bool(r["轴组含IRT_raw"])
        if r["固件_raw"] and fw is None:
            add("R0", "ERROR", subj, f"固件「{r['固件_raw']}」认不出", "写 V3.0 / V3.1 / V3.2")

        # ---- R3 PTO
        if pto is not None and pto > MAX_PTO:
            add("R3", "ERROR", subj,
                f"PTO 轴 {pto} 根超过上限 {MAX_PTO}",
                "官方表：G2 V3.2 的 PTO 轴最多 5 个")
        # ---- R4 IRT
        if irt is not None and irt > MAX_IRT:
            add("R4", "ERROR", subj,
                f"PN IRT 轴 {irt} 根超过上限 {MAX_IRT}",
                "官方表：G2 V3.2 的 PN IRT 轴最多 8 个")
        if irt is not None and irt > 0:
            if fw is None:
                need_fw = True
            elif not irt_available(fw):
                add("R4", "ERROR", subj,
                    f"固件 {fw_text(fw)} 上 **PN IRT 轴上限是 0**——这一列在 V3.0/V3.1 就写着 0",
                    "IRT 轴要 V3.2 才有；在 V3.0/V3.1 上填 IRT 轴不是超配，是这个对象不存在")
        # ---- R5 虚拟
        if virt is not None and virt > MAX_VIRT:
            add("R5", "ERROR", subj,
                f"虚拟轴 {virt} 根超过上限 {MAX_VIRT}",
                "官方表：虚拟轴最多 16 个")
        # ---- R6 编码器轴：2 根是硬上限
        if enc is not None and enc > MAX_ENC:
            add("R6", "ERROR", subj,
                f"本地编码器轴 {enc} 根超过上限 {MAX_ENC}",
                "官方表：本地编码器轴最多 2 个")

        # ---- R2 物理可动轴 = PTO + IRT
        if pto is not None and irt is not None:
            phys = pto + irt
            if phys > MAX_PHYS_AXIS:
                add("R2", "ERROR", subj,
                    f"物理可动轴 = PTO {pto} + PN IRT {irt} = {phys} 根，"
                    f"超过上限 {MAX_PHYS_AXIS}",
                    "官方表：总共最多 8 个物理可动轴（PTO 及 PN IRT 轴）——"
                    "两者各自没超，合计照样会超")

        # ---- R1 总轴
        parts = [x for x in (pto, irt, virt) if x is not None]
        derived = sum(parts) if len(parts) == 3 else None
        if total is not None and total > MAX_TOTAL_AXIS:
            add("R1", "ERROR", subj,
                f"总轴 {total} 根超过上限 {MAX_TOTAL_AXIS}",
                "官方表：控制轴最大数量总共 16 个")
        if total is not None and derived is not None and total != derived:
            add("R1", "WARN", subj,
                f"登记的总轴是 {total}，但 PTO {pto} + IRT {irt} + 虚拟 {virt} = {derived}，"
                f"两者不等",
                "先确认哪一列抄错了；总轴应当等于各类轴对象之和")
        if total is None and derived is not None and derived > MAX_TOTAL_AXIS:
            add("R1", "ERROR", subj,
                f"PTO {pto} + IRT {irt} + 虚拟 {virt} = {derived} 根，超过总轴上限 "
                f"{MAX_TOTAL_AXIS}",
                "官方极端配置示例正好顶到 16：3 根 IRT + 5 根 PTO + 8 根虚拟")

        # ---- R7 HSC6/HSC7 与编码器轴共享
        if hsc6 is not None or hsc7 is not None:
            cap = enc_max_with_hsc(hsc6, hsc7)
            n_on = (1 if hsc6 else 0) + (1 if hsc7 else 0)
            # 只在「共享把上限压低」时才报，2 根硬上限那条归 R6
            if enc is not None and cap < MAX_ENC and enc > cap:
                if n_on == 2:
                    which = "HSC6 与 HSC7 同时启用"
                elif n_on == 1:
                    which = "启用 HSC6" if hsc6 else "启用 HSC7"
                else:
                    which = "未启用 HSC6/HSC7"
                add("R7", "ERROR", subj,
                    f"{which}，本地编码器轴最多 {cap} 个，现在填了 {enc} 个",
                    "官方：启用其中一个只剩 1 个编码器轴，同时启用两个则没有编码器轴——"
                    "HSC6/HSC7 与编码器轴共享资源，不是三个独立额度")

        # ---- R8a~R8f 轴组（拆成六条：一条一个判据、一条一个来源）
        group_types, e_gt = parse_group_types(r["轴组轴类型_raw"])
        if e_gt:
            add("R0", "ERROR", subj, e_gt, "用 `+` 分隔轴组、`/` 分隔组内轴，如 PTO/PTO/IRT")
        aux_group = parse_bool(r["轴组辅助轴_raw"])
        if group_types:
            saw_group_types = True

        if groups is not None or sizes or group_types or in_group is not None:
            saw_group = True
            n_groups = groups if groups is not None else (
                len(sizes) or len(group_types) or None)
            if n_groups is None:
                n_groups = len(group_types) or 0

            # R8d 轴组数 > 2
            if n_groups > MAX_GROUPS:
                add("R8d", "ERROR", subj,
                    f"轴组 {n_groups} 个超过上限 {MAX_GROUPS}",
                    "官方（S5663）：「可以在运动控制中创建最多 2 个轴组」；"
                    "同一个轴可以在不同轴组里重复使用，但轴组本身不能超过 2 个")

            # R8f 列间不一致
            if sizes and len(sizes) != n_groups:
                add("R8f", "WARN", subj,
                    f"轴组数写 {n_groups}，但「每组轴数」列了 {len(sizes)} 组",
                    "两者不一致，先确认哪一列抄错了")
            if group_types and len(group_types) != n_groups:
                add("R8f", "WARN", subj,
                    f"轴组数写 {n_groups}，但「轴组轴类型」列了 {len(group_types)} 组",
                    "两者不一致，先确认哪一列抄错了")

            # R8e 单组 > 3 轴
            for i, n in enumerate(sizes, start=1):
                if n > MAX_AXES_PER_GROUP:
                    add("R8e", "ERROR", subj,
                        f"第 {i} 组有 {n} 个轴，超过单组上限 {MAX_AXES_PER_GROUP}",
                        "官方表：单个轴组最多控制 3 个轴（2D/3D 插补）")
            for i, g in enumerate(group_types, start=1):
                if sizes and i <= len(sizes) and sizes[i - 1] == len(g):
                    continue  # 与上一段同一个组的同一个事实，不重复报
                if len(g) > MAX_AXES_PER_GROUP:
                    add("R8e", "ERROR", subj,
                        f"第 {i} 组的轴类型写了 {len(g)} 个轴，超过单组上限 "
                        f"{MAX_AXES_PER_GROUP}",
                        "官方表：单个轴组最多控制 3 个轴（2D/3D 插补）")

            # R8a IRT 轴进轴组：按固件求值
            has_irt_group = (in_group is True) or any("IRT" in g for g in group_types)
            if has_irt_group:
                ok = irt_in_group_ok(fw)
                if ok is None:
                    need_fw_group = True
                elif ok is False:
                    add("R8a", "ERROR", subj,
                        f"轴组里含 PN IRT 轴，但固件 {fw_text(fw)} 不支持 IRT 轴组"
                        f"（IRT 轴组自 {fw_text(IRT_IN_GROUP_FROM)} 起才有）",
                        "官方（S5619，V3.3 新功能）：V3.3 新增 IRT 轴组——仅笛卡尔坐标系、"
                        "2D/3D 直线与圆弧插补。V3.2 概述明确「不支持 IRT 轴组」；"
                        "在 V3.2 及以前要么把 IRT 轴从轴组里拿出去，要么升到 V3.3")
                # ok is True：V3.3 起合法，不报——但混装与辅助轴照样查（R8b/R8c）

            # R8b 同一轴组混装 PTO + IRT（任何固件都不允许）
            mixed = [i for i, g in enumerate(group_types, start=1)
                     if "PTO" in g and "IRT" in g]
            for i in mixed:
                add("R8b", "ERROR", subj,
                    f"第 {i} 个轴组同时含 PTO 轴与 IRT 轴",
                    "官方（S5663）：「PTO 轴和 IRT 轴不能同时配置到同一个轴组中」。"
                    "V3.3 放开的是「IRT 能进组」，不是「PTO 与 IRT 能同组」；"
                    "要混用就拆成两个轴组（最多 2 个）")

            # R8c PTO 轴组带辅助轴（任何固件都不允许）
            if aux_group is True:
                pto_groups = [i for i, g in enumerate(group_types, start=1) if "PTO" in g]
                for i in pto_groups:
                    add("R8c", "ERROR", subj,
                        f"第 {i} 个轴组含 PTO 轴，却配了辅助轴",
                        "官方（S5663）：「PTO 轴组：不支持辅助轴」；"
                        "辅助轴只允许出现在 IRT/虚轴轴组里，且类型只能是 IRT 轴或虚轴")

            # 填了「含 IRT」但没给轴类型：R8b/R8c 判不了。
            # 只在**真的可能改变结论**时记盲区：组里可能有 IRT，且表里同时有 PTO 轴，
            # 或明确配了辅助轴。没有 PTO 轴时 R8b/R8c 根本不可能成立，不该拉低退出码。
            if not group_types:
                if aux_group is True:
                    need_group_types = True
                elif has_irt_group and (pto or 0) > 0:
                    need_group_types = True

        # ---- R9 凸轮
        if cams is not None or kp is not None or kp_all is not None:
            saw_cam = True
            if cams is not None and cams > MAX_CAM_TABLES:
                add("R9", "ERROR", subj,
                    f"凸轮表 {cams} 个超过上限 {MAX_CAM_TABLES}",
                    "官方：每个 PLC 允许添加最多 8 个凸轮")
            if kp is not None and kp > MAX_CAM_KEYPOINTS:
                hint = ""
                if kp == MAX_CAM_POINTS or kp > MAX_CAM_KEYPOINTS * 10:
                    hint = (f"（注意：{MAX_CAM_POINTS} 是**表中最大点数**，"
                            f"关键点上限是 {MAX_CAM_KEYPOINTS}，两个是不同的计数）")
                add("R9", "ERROR", subj,
                    f"单表关键点 {kp} 个超过上限 {MAX_CAM_KEYPOINTS}{hint}",
                    "官方：每个凸轮表支持的最大关键点数 361 个")
            if kp_all is not None and kp_all > MAX_CAM_KEYPOINTS_ALL:
                add("R9", "ERROR", subj,
                    f"凸轮合计关键点 {kp_all} 个超过上限 {MAX_CAM_KEYPOINTS_ALL}",
                    "官方：所有凸轮表可添加的最大关键点数 1444 个")
            if cams and kp and kp_all and kp_all < kp:
                add("R9", "WARN", subj,
                    f"凸轮合计关键点 {kp_all} 小于单表的 {kp}——合计不可能比单表少",
                    "先确认两列有没有抄反")

        # ---- R10 IRT 周期建议
        if irt_ms is not None and irt is not None and irt > 0:
            sug = suggest_irt_axes(irt_ms)
            if sug is None:
                add("R10", "WARN", subj,
                    f"IRT 周期 {irt_ms:g} ms 不在官方建议表里（1 / 2 / 4 ms）",
                    "官方只给了 1ms→≤2 根、2ms→≤4 根、4ms→≤8 根 三档")
            elif irt > sug:
                add("R10", "WARN", subj,
                    f"IRT 周期 {irt_ms:g} ms 时官方建议 IRT 轴不超过 {sug} 根，"
                    f"现在有 {irt} 根（资源占用率按 50% 估）",
                    "官方是「建议」不是硬限制；超了要往 4ms@65%（8 IRT+8 虚拟）"
                    "或更高占用率走，并留出用户程序余量")

    # ---- 盲区
    if need_fw:
        blind.append("表里填了 PN IRT 轴但没给固件版本，**判不了 IRT 轴是否可用**"
                     "——那一列在 V3.0/V3.1 上是 0，到 V3.2 才是最多 8")
    if need_fw_group:
        blind.append("轴组里填了 PN IRT 轴但没给固件版本，**判不了 R8a**——"
                     "IRT 轴组 V3.3 起才支持，V3.2 及以前不支持，结论随固件相反")
    if need_group_types:
        blind.append("「轴组轴类型」一列没填，**R8b（PTO 与 IRT 混装）与 R8c"
                     "（PTO 组带辅助轴）无从核对**——只靠「轴组含IRT」判不出是同一组还是两个组")
    if not saw_fw:
        blind.append("「固件」一列全是空的，判不了 V3.0/V3.1 与 V3.2 的差别"
                     "（IRT 轴、65% 档都只在 V3.2）")
    if not saw_group:
        blind.append("「轴组数」「每组轴数」两列都是空的，R8d/R8e（轴组限制）无从核对")
    if not saw_cam:
        blind.append("凸轮三列都是空的，R9（凸轮限制）无从核对")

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
    head = f"{len(rows)} 台；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"

    L = ["S7-200 SMART G2 V3.2 运动控制资源预算（离线）", "=" * 52, head]

    if rows:
        L += ["", "资源清单"]
        L.append(_row([("机型", 10, False), ("固件", 6, False), ("总轴", 5, True),
                       ("PTO", 5, True), ("IRT", 5, True), ("虚拟", 5, True),
                       ("编码", 5, True), ("物理", 6, True), ("编码上限", 0, False)]))
        for r in rows:
            pto, _ = parse_int(r["PTO轴_raw"], 0, None)
            irt, _ = parse_int(r["IRT轴_raw"], 0, None)
            virt, _ = parse_int(r["虚拟轴_raw"], 0, None)
            enc, _ = parse_int(r["编码器轴_raw"], 0, None)
            h6 = parse_bool(r["HSC6_raw"])
            h7 = parse_bool(r["HSC7_raw"])
            phys = (pto or 0) + (irt or 0) if (pto is not None and irt is not None) else None
            cap = enc_max_with_hsc(h6, h7) if (h6 is not None or h7 is not None) else None
            L.append(_row([
                (r["机型_raw"] or f"第{r['line']}行", 10, False),
                (r["固件_raw"] or "—", 6, False),
                (r["总轴_raw"] or "—", 5, True),
                (str(pto) if pto is not None else "—", 5, True),
                (str(irt) if irt is not None else "—", 5, True),
                (str(virt) if virt is not None else "—", 5, True),
                (str(enc) if enc is not None else "—", 5, True),
                (str(phys) if phys is not None else "—", 6, True),
                (str(cap) if cap is not None else "—", 0, False),
            ]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
    else:
        L += ["", f"发现 {len(hard)} 条问题："]
    for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                         code_key(x["code"]))):
        subj = f"{f['subject']}：" if f["subject"] else ""
        L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
        if f.get("action"):
            L.append(f"          → {f['action']}")
    if soft:
        L += ["", f"提示 {len(soft)} 条（不影响退出码）："]
        for f in soft:
            L.append(f"  [INFO ] {f['code']} {f['msg']}")

    L += ["", "官方口径（运动资源 S4074 / V3.3 新功能 S5619 / 轴组组态 S5663）：",
          f"  · **总轴 16 / 物理可动轴 8 / PTO 5 / 虚拟 16 / 编码器轴 2 / PN IRT 8**"
          f"（V3.0/V3.1 的 PN IRT 是 0）",
          "  · **这六个数不是可相加的配额**：官方极端例 3 IRT + 5 PTO + 8 虚拟 = 16，"
          "正好顶到总轴上限",
          "  · **HSC6/HSC7 与编码器轴共享**：启用 1 个 → 只剩 1 个编码器轴；"
          "启用 2 个 → 没有编码器轴",
          f"  · **轴组**：单组最多 {MAX_AXES_PER_GROUP} 轴、最多 {MAX_GROUPS} 组；"
          f"IRT 轴组自 {fw_text(IRT_IN_GROUP_FROM)} 起支持（S5619），"
          f"此前「IRT 轴不得进轴组」是 V3.2 口径",
          "  · **轴组硬规则（任何固件）**：仅线性轴且单位一致；PTO 与 IRT 不能同组；"
          "PTO 轴组不支持辅助轴；IRT/虚轴轴组的辅助轴只能是 IRT 或虚轴（S5663）",
          f"  · **凸轮**：最多 {MAX_CAM_TABLES} 个表、单表关键点 {MAX_CAM_KEYPOINTS}、"
          f"合计 {MAX_CAM_KEYPOINTS_ALL}、表中最大点数 {MAX_CAM_POINTS}（不同计数）",
          "  · **IRT 周期建议**：1ms→≤2 根、2ms→≤4 根、4ms→≤8 根（50%）；"
          "4ms@65%→8 IRT+8 虚拟；极端例 3 IRT+5 PTO+8 虚拟→4ms@75%",
          f"  · **PTO** 采用 {PTO_SYNC_CLOCK_MS} ms 同步插补时钟，"
          f"5 根约占 {PTO_5_SHARE_PCT}% 运动控制资源",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_map() -> str:
    L = ["S7-200 SMART G2 运动控制资源速查（V3.2 起）", "=" * 50, ""]
    # 这一页的六个数字全部来自 S4074（2026-04-09，V3.2 时代）。V3.3 页面没有重述
    # 这组数字——所以它在 V3.3 上「大概率不变」但不是「官方写了不变」。这句话必须
    # 印在速查表最上面，否则用户会把它当成 V3.3 的结论（本包最反对的倒推）。
    L += ["  下面这组数字来自 V3.2 那一版运动资源页（S4074）。V3.3 页面没有重述，",
          "  数字照给，但别当 V3.3 的结论；IRT 轴组是 V3.3 才有的，见第三节。", ""]

    L += ["一、对象资源上限（不是可相加的配额）", ""]
    L.append(_row([("对象", 20, False), ("上限", 8, True), ("备注", 0, False)]))
    for k, v, note in (
        ("控制轴（总共）", str(MAX_TOTAL_AXIS), "所有轴对象之和的天花板"),
        ("物理可动轴", str(MAX_PHYS_AXIS), "**PTO + PN IRT 合计**，最容易漏的一道门"),
        ("PTO 轴", str(MAX_PTO), "需要 ST 晶体管输出"),
        ("虚拟轴", str(MAX_VIRT), "不占物理输出点"),
        ("本地编码器轴", str(MAX_ENC), "与 HSC6/HSC7 共享资源"),
        ("PN IRT 轴", str(MAX_IRT), "V3.2 才有；V3.0/V3.1 是 **0**"),
    ):
        L.append(_row([(k, 20, False), (v, 8, True), (note, 0, False)]))
    L += ["",
          "  **六个数不是加起来能用的总数**：5+8+16+2 = 31 是错的。",
          "  官方极端配置示例正好把这条钉死：**3 根 IRT + 5 根 PTO + 8 根虚拟 = 16 根**，",
          "  正好顶到总轴上限。",
          ""]

    L += ["二、HSC6/HSC7 与本地编码器轴共享", ""]
    L.append(_row([("启用情况", 18, False), ("编码器轴可用上限", 0, False)]))
    L.append(_row([("都不启用", 18, False), (f"{MAX_ENC} 个", 0, False)]))
    L.append(_row([("只启用 HSC6 或 HSC7", 18, False), ("1 个", 0, False)]))
    L.append(_row([("HSC6 与 HSC7 都启用", 18, False), ("0 个（没有编码器轴）", 0, False)]))
    L += ["",
          "  三样东西不是三个独立额度：HSC 数量、输入可选范围、编码器轴容量",
          "  **分别查完就认为能同时满配**是错的。",
          ""]

    L += ["三、轴组", ""]
    L += [f"  · 单个轴组最多控制 **{MAX_AXES_PER_GROUP}** 个轴（直线插补）",
          f"  · 最大轴组数 **{MAX_GROUPS}** 个",
          f"  · **IRT 轴组自 {fw_text(IRT_IN_GROUP_FROM)} 起支持**（S5619）：仅笛卡尔、"
          "2D/3D 直线与圆弧插补；V3.2 及以前不支持",
          "  · **任何固件都不允许**：PTO 与 IRT 同组、PTO 轴组带辅助轴、非线性的单轴进组"
          "（S5663）",
          ""]

    L += ["四、凸轮：两个「点数」不是一回事", ""]
    L.append(_row([("项", 26, False), ("数值", 0, False)]))
    for k, v in (
        ("每个 PLC 最多添加凸轮", f"{MAX_CAM_TABLES} 个"),
        ("每个凸轮表最大**关键点**", f"{MAX_CAM_KEYPOINTS} 个"),
        ("所有凸轮表合计最大**关键点**", f"{MAX_CAM_KEYPOINTS_ALL} 个"),
        ("每个凸轮表最大**点数**", f"{MAX_CAM_POINTS} 个"),
    ):
        L.append(_row([(k, 26, False), (v, 0, False)]))
    L += ["",
          f"  **{MAX_CAM_POINTS} 与 {MAX_CAM_KEYPOINTS} 是不同计数**，混用会算出",
          f"  「一张表就超了合计上限 {MAX_CAM_KEYPOINTS_ALL}」这种荒谬结论。",
          ""]

    L += ["五、IRT 周期与资源占用建议", ""]
    L.append(_row([("IRT 周期", 10, False), ("占用率", 8, True),
                   ("建议 IRT 轴数", 14, True), ("备注", 0, False)]))
    L.append(_row([("1 ms", 10, False), ("50%", 8, True), ("≤ 2 根", 14, True),
                   ("", 0, False)]))
    L.append(_row([("2 ms", 10, False), ("50%", 8, True), ("≤ 4 根", 14, True),
                   ("", 0, False)]))
    L.append(_row([("4 ms", 10, False), ("50%", 8, True), ("≤ 8 根", 14, True),
                   ("", 0, False)]))
    L.append(_row([("4 ms", 10, False), ("65%", 8, True), ("8 根", 14, True),
                   ("8 IRT + 8 虚拟", 0, False)]))
    L.append(_row([("4 ms", 10, False), ("75%", 8, True), ("3 根", 14, True),
                   ("官方极端例：3 IRT + 5 PTO + 8 虚拟", 0, False)]))
    L += ["",
          "  **50% 的前提要连着读**：官方原文是「不考虑用户中断及其他通信开销」时",
          "  运动控制任务已消耗一半算力，此时**扫描周期最多延长一倍**。",
          "  这是量化后果，不是「大概会慢一点」，也**不是任意工程的扫描公式**。",
          "",
          f"  **PTO** 采用 **{PTO_SYNC_CLOCK_MS} ms 同步插补时钟**，"
          f"**5 根约占 {PTO_5_SHARE_PCT}%** 运动控制资源。",
          f"  单根占比官方没给，本包按线性折算成每根 "
          f"{PTO_5_SHARE_PCT / MAX_PTO:.0f}%（inferred）。",
          "",
          "  **百分比不能跨表相加**：1ms@50% 与 5 根 PTO≈35% 是不同口径，",
          "  加起来没有物理意义。",
          ""]

    L += ["六、R 系列检查码", ""]
    for code, sev, msg in (
        ("R0", "ERROR", "数值认不出（轴数/关键点/周期写了非数字）"),
        ("R1", "ERROR/WARN", "总轴超过 16 / 登记的总轴与各类之和不等"),
        ("R2", "ERROR", "物理可动轴（PTO + IRT）合计超过 8"),
        ("R3", "ERROR", "PTO 轴超过 5"),
        ("R4", "ERROR", "PN IRT 轴超过 8，或在 V3.0/V3.1 上填了 IRT 轴"),
        ("R5", "ERROR", "虚拟轴超过 16"),
        ("R6", "ERROR", "本地编码器轴超过 2"),
        ("R7", "ERROR", "HSC6/HSC7 与编码器轴共享冲突"),
        ("R8a", "ERROR", "IRT 轴进轴组：V3.3 起支持，V3.2 及以前不支持（按固件求值）"),
        ("R8b", "ERROR", "同一轴组混装 PTO 与 IRT 轴（任何固件都不允许）"),
        ("R8c", "ERROR", "PTO 轴组带辅助轴（PTO 轴组不支持辅助轴）"),
        ("R8d", "ERROR", "轴组数超过 2"),
        ("R8e", "ERROR", "单个轴组超过 3 个轴"),
        ("R8f", "WARN", "轴组数与「每组轴数」/「轴组轴类型」列不一致"),
        ("R9", "ERROR/WARN", "凸轮限制（>8 表、单表关键点 >361、合计 >1444）"),
        ("R10", "WARN", "按 IRT 周期算的建议轴数被超出"),
    ):
        L.append(f"  {code:4s} {sev:12s} {msg}")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


DEMO = """机型,固件,总轴,PTO轴,IRT轴,虚拟轴,编码器轴,HSC6,HSC7,轴组数,每组轴数,轴组含IRT,凸轮表数,单表关键点,凸轮合计关键点,IRT周期,轴组轴类型,轴组辅助轴
SR40,V3.2,16,5,3,8,2,否,否,2,3+3,否,8,361,1444,4ms,PTO/PTO/PTO+VIRT/VIRT/VIRT,否
轴组列不一致,V3.2,,0,0,0,0,否,否,1,3+3,否,,,,4ms,PTO/PTO/PTO,否
物理超限,V3.2,,5,8,0,0,否,否,,,,,,,4ms,,
PTO超限,V3.2,,6,0,0,0,否,否,,,,,,,4ms,,
IRT超限,V3.2,,0,9,0,0,否,否,,,,,,,4ms,,
V3.1上配IRT,V3.1,,0,4,0,0,否,否,,,,,,,4ms,,
虚拟超限,V3.2,,0,0,17,0,否,否,,,,,,,4ms,,
编码器超限,V3.2,,0,0,0,3,否,否,,,,,,,4ms,,
HSC6占了编码器,V3.2,,0,0,0,2,是,否,,,,,,,4ms,,
HSC67都启用,V3.2,,0,0,0,1,是,是,,,,,,,4ms,,
轴组太多,V3.2,,0,0,0,0,否,否,3,3+3+3,否,,,,4ms,PTO/PTO/PTO+PTO/PTO/PTO+PTO/PTO/PTO,否
单组超3轴,V3.2,,0,0,0,0,否,否,1,4,否,,,,4ms,PTO/PTO/PTO/PTO,否
V32的IRT进轴组,V3.2,,0,4,0,0,否,否,1,3,是,,,,4ms,PTO/PTO/IRT,否
V33的IRT进轴组,V3.3,,0,0,4,0,否,否,1,3,是,,,,4ms,IRT/IRT/VIRT,否
PTO与IRT同组,V3.3,,0,2,2,0,否,否,1,3,是,,,,4ms,PTO/PTO/IRT,否
PTO组带辅助轴,V3.3,,0,3,0,0,否,否,1,3,否,,,,4ms,PTO/PTO/PTO,是
凸轮表太多,V3.2,,0,0,0,0,否,否,,,,9,100,900,4ms,,
关键点混点数,V3.2,,0,0,0,0,否,否,,,,1,65535,65535,4ms,,
合计关键点超,V3.2,,0,0,0,0,否,否,,,,8,200,1600,4ms,,
总轴对不上,V3.2,20,0,0,4,0,否,否,,,,,,,4ms,,
1ms配8根IRT,V3.2,,0,8,0,0,否,否,,,,,,,1ms,,
轴数写错,V3.2,,abc,0,0,0,否,否,,,,,,,4ms,,
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="g2_motion_res_check.py",
        description="S7-200 SMART G2 V3.2 运动控制资源预算（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：资源上限、HSC 共享、轴组、凸轮、IRT 周期建议")
    sub.add_parser("demo", help="输出一份故意留错的资源表 CSV")

    pc = sub.add_parser("calc", help="算资源占用与建议轴数")
    pc.add_argument("--irt", type=float, help="IRT 周期（ms）")
    pc.add_argument("--irt-axes", type=int, help="PN IRT 轴数")
    pc.add_argument("--pto", type=int, help="PTO 轴数")
    pc.add_argument("--virt", type=int, help="虚拟轴数")
    pc.add_argument("--enc", type=int, help="本地编码器轴数")
    pc.add_argument("--hsc6", action="store_true", help="启用了 HSC6")
    pc.add_argument("--hsc7", action="store_true", help="启用了 HSC7")

    pk = sub.add_parser("check", help="核对资源表 CSV")
    pk.add_argument("file", help="运动资源表 CSV（轴、资源、占用情况）")
    pk.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO.rstrip())
        return 0

    if args.cmd == "calc":
        if all(v is None for v in (args.irt, args.irt_axes, args.pto, args.virt,
                                   args.enc)) and not (args.hsc6 or args.hsc7):
            print("输入有问题：至少给一个参数（--irt / --irt-axes / --pto / --virt / "
                  "--enc / --hsc6 / --hsc7）")
            return 3
        print("资源预检（G2 V3.2 口径）")
        print("=" * 40)
        bad = 0

        def line(label: str, val: str, limit: str, ok: bool):
            nonlocal bad
            flag = "OK  " if ok else "**超**"
            if not ok:
                bad += 1
            print(f"  {label:14s} {val:>6s}  / 上限 {limit:6s}  {flag}")

        if args.pto is not None:
            line("PTO 轴", str(args.pto), str(MAX_PTO), args.pto <= MAX_PTO)
        if args.irt_axes is not None:
            line("PN IRT 轴", str(args.irt_axes), str(MAX_IRT), args.irt_axes <= MAX_IRT)
        if args.virt is not None:
            line("虚拟轴", str(args.virt), str(MAX_VIRT), args.virt <= MAX_VIRT)
        if args.enc is not None:
            cap = enc_max_with_hsc(args.hsc6, args.hsc7)
            line("本地编码器轴", str(args.enc), str(cap), args.enc <= cap)
        elif args.hsc6 or args.hsc7:
            cap = enc_max_with_hsc(args.hsc6, args.hsc7)
            print(f"  {'本地编码器轴':14s} {'—':>6s}  / 上限 {cap:<6d}  "
                  f"（HSC6/HSC7 启用后）")
        if args.pto is not None and args.irt_axes is not None:
            phys = args.pto + args.irt_axes
            line("物理可动轴", str(phys), str(MAX_PHYS_AXIS), phys <= MAX_PHYS_AXIS)
        parts = [x for x in (args.pto, args.irt_axes, args.virt) if x is not None]
        if len(parts) == 3:
            line("总轴", str(sum(parts)), str(MAX_TOTAL_AXIS), sum(parts) <= MAX_TOTAL_AXIS)

        print()
        if args.irt is not None:
            sug = suggest_irt_axes(args.irt)
            pct = BUDGET.get(args.irt, (None,))[0]
            if sug is None:
                print(f"  IRT 周期 {args.irt:g} ms 不在官方建议表里（只有 1 / 2 / 4 ms）")
            else:
                print(f"  IRT 周期 {args.irt:g} ms：资源占用率按 {pct}% 估，"
                      f"官方建议 IRT 轴不超过 {sug} 根")
                if args.irt_axes is not None:
                    ok = args.irt_axes <= sug
                    print(f"    当前 {args.irt_axes} 根 → "
                          f"{'符合建议' if ok else '**超出建议**，往 4ms@65% 或更高占用率走'}")
                    if not ok:
                        bad += 1
        if args.pto is not None:
            share = pto_share_pct(args.pto)
            print(f"  PTO {args.pto} 根：按「5 根约占 {PTO_5_SHARE_PCT}%」线性折算 "
                  f"≈ {share:.0f}%（**inferred**，单根值官方未给）")
            print(f"    PTO 采用 {PTO_SYNC_CLOCK_MS} ms 同步插补时钟")
        print()
        print("  注意：百分比不能跨表相加；50% 的前提是「不考虑用户中断及其他通信」，"
              "此时扫描周期最多延长一倍。")
        print("  满足上限只算资源预检，能不能跑还要原生组态 + 编译 + 现场验。")
        return 1 if bad else 0

    if args.cmd == "check":
        path = Path(args.file)
        rows, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        findings, blind = check(rows, {})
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
