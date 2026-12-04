#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clock_check.py — 时间戳链路核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：包内已经有三个工具在结尾写「先对时」——
`datalog_check`（日志时间列）、`alarm_check`（报警时间）、`acq_reconcile`
（时间没对时比数值没意义）——但**没有一个工具能查「时间到底是从哪来的、差在哪」**。
而这一层全是官方给了硬数字、可以算的：

  1. **精度 ±120 秒/月**。折算下来每天约 4 秒、每年约 24 分钟。
     所以「两个月没校时」就可能有 4 分钟偏差——足够让日志和报警对不上。
  2. **超级电容保持 7 天（典型）、最少 6 天**。停机超过这个时间，时钟回到
     **2000-01-01 00:00:00**，而且官方原话是「再次上电后时钟将停止在缺省值，
     **并不开始走动**"——不重新设置它就一直停在 2000 年。
  3. **紧凑型 CR40/CR60 没有 RTC、也没有超级电容**。任何一次断电都归零，
     这不是「电池没电」，是这颗 CPU 根本没有这颗芯片。
  4. **星期字节是 1 = 星期日，7 = 星期六**（不是 1 = 星期一），0 表示禁止计星期。
     按「1 = 周一」写程序，整张报表会错一天。

它查这些（K 系列）：
  K0  设备类型或时钟源认不出
  K1  断电时长超过保持时间（或该型号根本没有 RTC / 备份）
  K2  同时有多个时间主站（互相覆盖）
  K3  没有任何时间主站（都在跟随，谁都不设时间）
  K4  精度算账：上次校时至今的累计偏差超过容差
  K5  星期约定写成 1 = 星期一（官方是 1 = 星期日）
  K6  把 BCD 时钟数据当整数直读
  K7  SET_RTC 没有沿触发，或只改部分字节
  K8  读取周期短于 1 秒（时钟最小单位就是 1 秒）
  K9  屏的区域指针采集周期太长（屏上秒数不逐秒变）
  K10 时钟从未设置 / 已归零到 2000-01-01
  K11 两台设备差整小时（UTC 与本地时间混用）
  K12 两台设备读数不一致（报出具体差值）

用法：
  python clock_check.py demo
  python clock_check.py map
  python clock_check.py calc --tolerance 60s
  python clock_check.py calc --offline 10d --backup supercap
  python clock_check.py check 时钟.csv [--tolerance 60s] [--json]

CSV 列（一行一个「时间来源」，表头可用中文别名，顺序随意，缺列即不判）：
  device / 设备        必填：CPU / 屏 / 上位机 / 日志
  kind / 类型          选填：cpu / hmi / pc / logger
  source / 时钟源      选填：内部 / 跟随PLC / 手动 / PC
  master / 主站        选填：是 / 否
  reading / 当前读数   选填：2026-11-27 20:56:48
  backup / 备份方式    选填：超级电容 / SB BA01 / 无
  offline / 断电时长   选填：10d / 8h / 30m
  last_set / 上次设置  选填：日期或日期时间
  weekday / 星期约定   选填：1=星期日 / 1=星期一
  bcd / BCD直读        选填：是 / 否
  poll / 读周期        选填：1s / 100ms / 每扫描
  tag / 时间标签       选填：有 / 无（这台设备的时间戳是否进了日志/报警）
  refpoll / 区域指针周期  选填：60s（HMI 用）

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。官方 RTC 页里只有年/月/日/时/分/秒/星期，**没有时区
      字段**——所以 PLC 存的就是本地时间，「差 8 小时」只能来自上位机/屏按 UTC 解释，
      这一条标 `inferred`。SB BA01 电池板的实际续航官方未给数字，只报盲区。
      时钟到底走不走、晶振老没老，离线看不到。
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
from datetime import datetime, timedelta
from pathlib import Path

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("K0", "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9",
                "K10", "K11", "K12")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只算时间差与设置路径：PLC 的 RTC 没有时区字段，「差 8 小时」只能是上位机按 UTC 解释，本包标 inferred",
    "SB BA01 的实际续航天数官方没给数字，不判",
    "时间不对时先看这一页：数据日志留存时长归 datalog_check.py、报警表归 alarm_check.py、屏/日志/Trace 三处值是否一致归 acq_reconcile.py",
    "时钟到底走不走、晶振老没老，离线看不到：要上电跑一段时间再比",
]

# 官方「实时时钟与精度」页
DRIFT_S_PER_MONTH = 120          # ±120 秒/月
DAYS_PER_MONTH = 30.0
HOLD_DAYS_TYPICAL = 7            # 超级电容：通常 7 天
HOLD_DAYS_MIN = 6                # 25 °C 时最少 6 天
DEFAULT_TIME = datetime(2000, 1, 1, 0, 0, 0)
DEFAULT_WEEKDAY = "星期六"
# 官方：1 = 星期日 … 7 = 星期六，0 = 禁止计星期
WEEKDAY_OFFICIAL = "1=星期日"
# 8 字节 T 区（官方表 1）
T_FIELDS = [
    ("T", "年", "00~99（BCD，表示 20xx）"),
    ("T+1", "月", "01~12（BCD）"),
    ("T+2", "日", "01~31（BCD）"),
    ("T+3", "小时", "00~23（BCD）"),
    ("T+4", "分钟", "00~59（BCD）"),
    ("T+5", "秒", "00~59（BCD）"),
    ("T+6", "保留", "始终为 00"),
    ("T+7", "星期", "0~7（1=星期日、7=星期六、0=禁止计星期）"),
]
# 官方《实时时钟与精度》表 2 与正文**只点了 CR40 一个型号**：
#   「紧凑型 S7-200 SMART CPU 型号 CR40 没有 RTC（实时时钟）或超级电容」
# 表 2 只列了 SR20 / SR40 / ST40 / CR40 / ST60 / SR60 六个型号，
# **没有 CR60，也没有 CR20s / CR30s / CR40s / CR60s**。
# 所以这里只能收 CR40；其余紧凑型的 RTC 有无与保持时间本包没读到，记盲区。
# 以前这里是 {"CR40", "CR60"}——把只对 CR40 说过的话扩到了 CR60。
NO_RTC_MODELS = {"CR40"}

KIND_ALIAS = {
    "cpu": "cpu", "plc": "cpu", "plc时钟": "cpu", "控制器": "cpu",
    "hmi": "hmi", "屏": "hmi", "触摸屏": "hmi", "面板": "hmi",
    "pc": "pc", "上位机": "pc", "电脑": "pc", "工控机": "pc",
    "logger": "logger", "日志": "logger", "记录仪": "logger",
}
SOURCE_ALIAS = {
    "内部": "internal", "内置": "internal", "internal": "internal", "rtc": "internal",
    "跟随plc": "follow", "跟随": "follow", "同步": "follow", "follow": "follow",
    "手动": "manual", "manual": "manual",
    "pc": "pc", "上位机": "pc", "电脑": "pc",
}
BACKUP_ALIAS = {
    "超级电容": "supercap", "电容": "supercap", "supercap": "supercap",
    "sbba01": "battery", "ba01": "battery", "sb-ba01": "battery",
    "电池": "battery", "battery": "battery",
    "无": "none", "none": "none", "没有": "none",
}

FIELDS = {
    "device": ("device", "设备", "设备名", "名称", "对象"),
    "kind": ("kind", "类型", "设备类型", "种类"),
    "source": ("source", "时钟源", "时间源", "来源"),
    "master": ("master", "主站", "时间主站", "是否主站"),
    "reading": ("reading", "当前读数", "读数", "当前时间", "设备时间"),
    "backup": ("backup", "备份方式", "备份", "保持方式", "电池"),
    "offline": ("offline", "断电时长", "停电时长", "断电"),
    "last_set": ("last_set", "上次设置", "上次校时", "校时时间", "设置时间"),
    "weekday": ("weekday", "星期约定", "星期", "周几约定"),
    "bcd": ("bcd", "bcd直读", "bcd", "直读bcd"),
    "poll": ("poll", "读周期", "读取周期", "采集周期"),
    "tag": ("tag", "时间标签", "标签", "是否打时间戳"),
    "refpoll": ("refpoll", "区域指针周期", "区域指针", "指针周期"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


# ---------------------------------------------------------------- 归一化
def norm_kind(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    return KIND_ALIAS.get(s)


def norm_source(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    return SOURCE_ALIAS.get(s)


def norm_backup(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    return BACKUP_ALIAS.get(s)


def norm_yes(text: str) -> bool | None:
    s = (text or "").strip().lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "1", "true", "√", "有"):
        return True
    if s in ("否", "n", "no", "0", "false", "×", "无"):
        return False
    return None


def norm_weekday(text: str) -> str | None:
    """星期约定。官方是 1=星期日、7=星期六。"""
    s = (text or "").strip().replace(" ", "").replace("＝", "=")
    if not s:
        return None
    m = re.search(r"1\s*=\s*(星期|周|礼拜)?([一二三四五六日天])", s)
    if not m:
        return None
    ch = m.group(2)
    if ch in ("日", "天"):
        return WEEKDAY_OFFICIAL
    return f"1=星期{ch}"


def norm_model(text: str) -> str | None:
    """从设备栏里捞出型号。写法与全包同一条规则（见 version-matrix.md §2.1）。

    紧凑型的 s 不能吞：`CR40` 与 `CR40s` 是两台不同的机器。以前这里
    `(CR|ST|SR)(\\d+)S?` 直接把 s 丢掉，于是 CR40s 被当成 CR40，拿到
    「CR40 没有 RTC」那条结论——那是另一台机器的结论。
    """
    s = (text or "").strip().upper().replace(" ", "").replace("-", "")
    m = re.search(r"(CR|ST|SR)(\d+)(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in ("CR20", "CR30") and not suf:
            return None
        return key + ("s" if suf else "")
    return key if not suf else None


def parse_dt(text: str) -> datetime | None:
    """2026-11-27 20:56:48 / 2026/11/27 20:56 / 2026-11-27 / 2026-11-27T20:56:48"""
    s = (text or "").strip().replace("T", " ").replace("/", "-")
    if not s:
        return None
    s = re.sub(r"\s+", " ", s)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def parse_duration(text: str) -> float | None:
    """断电时长 → 天。10d / 10天 / 8h / 8小时 / 30m / 30分 / 0"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s in ("0", "无", "没有"):
        return 0.0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(d|天|h|小时|时|m|分|分钟|s|秒)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "d"
    if unit in ("d", "天"):
        return val
    if unit in ("h", "小时", "时"):
        return val / 24.0
    if unit in ("m", "分", "分钟"):
        return val / 1440.0
    return val / 86400.0


def fmt_days(d: float) -> str:
    if d >= 1:
        return f"{d:.3g} 天"
    hours = d * 24
    if hours >= 1:
        return f"{hours:.3g} 小时"
    return f"{hours * 60:.3g} 分钟"


def fmt_secs(sec: float) -> str:
    sec = abs(sec)
    if sec >= 60:
        return f"{sec / 60:.3g} 分钟"
    return f"{sec:.3g} 秒"


def parse_poll(text: str) -> float | None:
    """读周期 → 秒。1s / 100ms / 每扫描（→ 0）"""
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if "扫描" in s or "scan" in s or "每周期" in s:
        return 0.0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s|秒|毫秒|m|分)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "s"
    if unit in ("ms", "毫秒"):
        return val / 1000.0
    if unit in ("m", "分"):
        return val * 60.0
    return val


def drift_seconds(days: float) -> float:
    """按 ±120 秒/月折算的累计最大偏差（秒）。"""
    return days / DAYS_PER_MONTH * DRIFT_S_PER_MONTH


def max_interval_days(tolerance_s: float) -> float:
    """容差除以每月漂移，得到最长校时间隔（天）。"""
    return tolerance_s / DRIFT_S_PER_MONTH * DAYS_PER_MONTH


def hold_days(backup: str | None) -> tuple[float, float] | None:
    """备份方式 → (典型, 最小) 保持天数。None = 不该有 RTC/不该判。"""
    if backup == "supercap":
        return HOLD_DAYS_TYPICAL, HOLD_DAYS_MIN
    if backup == "battery":
        return None, None          # 官方未给 SB BA01 的具体续航
    if backup == "none":
        return 0.0, 0.0
    return None


# ---------------------------------------------------------------- 读表
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "时钟表是空的"
    raw = list(csv.DictReader(text.splitlines()))
    if not raw:
        return [], "时钟表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(raw, start=2):
        device = _pick(row, "device")
        if not device:
            continue
        out.append({
            "line": i,
            "device": device,
            "kind": norm_kind(_pick(row, "kind")),
            "kind_raw": _pick(row, "kind"),
            "source": norm_source(_pick(row, "source")),
            "source_raw": _pick(row, "source"),
            "master": norm_yes(_pick(row, "master")),
            "reading": parse_dt(_pick(row, "reading")),
            "reading_raw": _pick(row, "reading"),
            "backup": norm_backup(_pick(row, "backup")),
            "backup_raw": _pick(row, "backup"),
            "offline": parse_duration(_pick(row, "offline")),
            "offline_raw": _pick(row, "offline"),
            "last_set": parse_dt(_pick(row, "last_set")),
            "last_set_raw": _pick(row, "last_set"),
            "weekday": norm_weekday(_pick(row, "weekday")),
            "weekday_raw": _pick(row, "weekday"),
            "bcd": norm_yes(_pick(row, "bcd")),
            "poll": parse_poll(_pick(row, "poll")),
            "poll_raw": _pick(row, "poll"),
            "tag": norm_yes(_pick(row, "tag")),
            "refpoll": parse_poll(_pick(row, "refpoll")),
            "refpoll_raw": _pick(row, "refpoll"),
        })
    if not out:
        return [], "时钟表里没有一行填了设备名"
    return out, None


# ---------------------------------------------------------------- 核对
def check(rows: list[dict], tolerance_s: float = 60.0) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    for r in rows:
        subj = f"{r['device']}（第 {r['line']} 行）"

        # ---- K0 类型 / 时钟源 ----
        if r["kind"] is None:
            if r["kind_raw"]:
                add("K0", "WARN", subj, f"设备类型认不出：{r['kind_raw']}",
                    "写 cpu / hmi / pc / logger；类型决定它该不该有 RTC、"
                    "该不该跟别人同步")
            else:
                blind.append(f"{subj} 没给设备类型，K1/K9 未判")
        if r["source"] is None and r["source_raw"]:
            add("K0", "WARN", subj, f"时钟源认不出：{r['source_raw']}",
                "写 内部 / 跟随PLC / 手动 / PC")

        # ---- K1 断电 vs 保持时间 ----
        model = norm_model(r["device"]) or norm_model(r["backup_raw"] or "")
        if model in NO_RTC_MODELS:
            add("K1", "ERROR", subj,
                f"{model} 没有内置 RTC（实时时钟），也没有超级电容",
                "官方：紧凑型 **CR40** 没有 RTC 也没有超级电容。虽然可以用 "
                "READ_RTC/SET_RTC 设值，但**断电再上电就丢**，上电初始化为 "
                "2000 年 1 月 1 日。要长期计时只能换标准型，或者上电后重新设时钟",
                basis="official")
        elif model and model.startswith("CR"):
            # 紧凑型另外五个（CR60、CR20s、CR30s、CR40s、CR60s）官方 RTC 页
            # 一个字没提——表 2 只列了六个型号，正文只点了 CR40。不判。
            blind.append(f"{subj} 是紧凑型 {model}：官方 RTC 页表 2 只列了 "
                         "SR20/SR40/ST40/CR40/ST60/SR60，正文也只点了 CR40 没有 "
                         f"RTC——{model} 有没有 RTC、断电保持多久本包没读到，"
                         "K1 对它不判（别把 CR40 的结论套上去）")
        elif r["backup"] is not None:
            hold = hold_days(r["backup"])
            if hold == (None, None):
                blind.append(f"{subj} 用 SB BA01 电池板，官方没给具体续航天数，"
                             "断电时长是否超限未判（K1）")
            elif r["offline"] is not None:
                typical, minimum = hold
                if typical == 0.0:
                    if r["offline"] > 0:
                        add("K1", "ERROR", subj,
                            f"没有备份电源，断电 {fmt_days(r['offline'])}",
                            "官方：缓冲电源放电完毕后，再次上电后时钟将**停止在缺省值、"
                            "并不开始走动**——也就是停在 2000-01-01 00:00:00，"
                            "不重新设置就一直不动。日志里全是 2000 年就是这个原因")
                elif r["offline"] > typical:
                    add("K1", "ERROR", subj,
                        f"断电 {fmt_days(r['offline'])}，超过超级电容的保持时间"
                        f"（通常 {typical:g} 天、25 °C 时最少 {minimum:g} 天）",
                        "官方：缓冲电源放电完毕后，再次上电后时钟将**停止在缺省值、"
                        "并不开始走动**。要长期断电还保住时间，得加 SB BA01 电池板"
                        "（固件 V2.0+，电池 CR1025 需另购）")
                elif r["offline"] > minimum:
                    add("K1", "WARN", subj,
                        f"断电 {fmt_days(r['offline'])}，已经贴近超级电容的下限"
                        f"（{minimum:g} 天）",
                        f"官方给的是通常 {typical:g} 天、25 °C 时最少 {minimum:g} 天。"
                        "温度低、电容老化都会让实际保持时间变短，这种断电时长不可靠",
                        basis="official", conf="高度可能")
            elif r["offline_raw"]:
                add("K1", "WARN", subj, f"断电时长认不出：{r['offline_raw']}",
                    "写 10d / 8h / 30m 这样")

        # ---- K10 时钟从未设置 / 已归零 ----
        if r["reading"] is not None:
            if r["reading"].year <= 2000 and r["reading"] < datetime(2000, 1, 2):
                add("K10", "ERROR", subj,
                    f"读数就是缺省值 {r['reading']:%Y-%m-%d %H:%M:%S}",
                    "官方：断电太久（或紧凑型 CPU 断电）后时钟被初始化成 "
                    f"2000-01-01 00:00:00（{DEFAULT_WEEKDAY}），而且**不开始走动**。"
                    "这不是「时间不准」，是「根本没设」——用软件 PLC → 设置实时时钟，"
                    "或程序里 SET_RTC 设一次")
            elif r["reading"].year < 2020:
                add("K10", "WARN", subj,
                    f"读数是 {r['reading']:%Y-%m-%d}，年份看起来不对",
                    "官方 RTC 只用两位年份表示 20xx。年份偏小多半是设过一次错的，"
                    "或者程序里把 BCD 当整数写进去了")

        # ---- K4 精度算账 ----
        if r["last_set"] is not None and r["reading"] is not None:
            days = (r["reading"] - r["last_set"]).total_seconds() / 86400.0
            if days < 0:
                add("K4", "WARN", subj,
                    f"上次设置 {r['last_set']:%Y-%m-%d} 比当前读数还晚",
                    "这两个值抄反了，或者设时间时年份/月份填错")
            else:
                drift = drift_seconds(days)
                if drift > tolerance_s:
                    add("K4", "WARN", subj,
                        f"上次校时是 {days:.3g} 天前，按 ±120 秒/月最多已偏 "
                        f"{fmt_secs(drift)}（容差 {fmt_secs(tolerance_s)}）",
                        f"官方精度 ±{DRIFT_S_PER_MONTH} 秒/月（每天约 "
                        f"{DRIFT_S_PER_MONTH / DAYS_PER_MONTH:g} 秒、每年约 24 分钟）。"
                        f"要保证偏差不超过 {fmt_secs(tolerance_s)}，"
                        f"最多 {max_interval_days(tolerance_s):.3g} 天就得校一次。"
                        "校时方式：软件 PLC → 设置实时时钟（可「读取 PC 时钟」），"
                        "或程序里沿触发 SET_RTC")
        elif r["tag"] is True and r["last_set"] is None:
            blind.append(f"{subj} 的时间戳进了日志/报警，但没给上次校时时间，"
                         "漂移未判（K4）")

        # ---- K5 星期约定 ----
        if r["weekday"] is not None and r["weekday"] != WEEKDAY_OFFICIAL:
            add("K5", "ERROR", subj,
                f"星期约定写成 {r['weekday']}，官方是 1 = 星期日、7 = 星期六",
                "官方表 1 的 T+7 字节：**1 = 星期日，7 = 星期六，0 = 禁止计星期**。"
                "按「1 = 星期一」写程序，整张班次/日报表会错一天——而且不会报错，"
                "只是每周都对不上")

        # ---- K6 BCD 直读 ----
        if r["bcd"] is True:
            add("K6", "ERROR", subj, "把时钟数据当整数直读",
                "官方：READ_RTC 读回来的是 **BCD 格式**（16#12 表示 12），"
                "状态表里要用十六进制看。当整数用的话，10 月会读成 16、"
                "12 月读成 18、分钟 59 读成 89。要么用 Clock_Integer 指令库转，"
                "要么自己做 BCD↔整数换算")

        # ---- K7 SET_RTC 触发方式 ----
        if r["source"] == "internal" and r["poll"] is not None and r["poll"] == 0.0:
            add("K7", "WARN", subj, "时钟操作放在每个扫描周期里",
                "官方两条：① 时钟最小单位就是 1 秒，每个周期读没有意义"
                "（建议 SM0.5 上升沿触发）；② **SET_RTC 必须用一次性脉冲（沿）"
                "触发，不能持续激活**，否则写不进去。另外主程序和中断里不要同时"
                "调 READ_RTC/SET_RTC，二重访问会让 SM4.3 置位并报 0007H")

        # ---- K8 读周期 ----
        if r["poll"] is not None and 0 < r["poll"] < 1.0:
            add("K8", "WARN", subj,
                f"读周期 {r['poll_raw']}，比时钟本身的最小单位还短",
                "官方：实际可读取的最小时间单位是 1 秒，建议每秒读一次"
                "（SM0.5 上升沿）。读得比 1 秒快，读到的还是同一个值")

        # ---- K9 屏的区域指针周期 ----
        if r["kind"] == "hmi" and r["source"] == "follow":
            if r["refpoll"] is None:
                blind.append(f"{subj} 跟随 PLC，但没给区域指针采集周期（K9）")
            elif r["refpoll"] >= 60:
                add("K9", "INFO", subj,
                    f"区域指针采集周期 {r['refpoll_raw']}",
                    "官方示例给的是 1 分钟或更长。周期长时屏上的**秒数不会逐秒变**，"
                    "看起来像「屏卡住了」；要在屏上显示秒，得把周期设成 1 s。"
                    "另外这条链路的源头还是 PLC——PLC 的时间不对，屏一定跟着不对")

        # ---- K2/K3 主站 ----
    masters = [r for r in rows if r["master"] is True]
    if len(masters) > 1:
        names = "、".join(m["device"] for m in masters)
        add("K2", "ERROR", f"时间主站 {len(masters)} 个",
            f"{names} 都声明自己是主站",
            "两个主站会互相覆盖：谁后写谁赢，日志里就会看到时间「跳来跳去」。"
            "整条链路只留一个主站（一般是 PLC），其余全部跟随")
    elif not masters:
        followers = [r for r in rows if r["source"] == "follow"]
        if followers:
            add("K3", "WARN", "没有时间主站",
                f"{'、'.join(f['device'] for f in followers)} 都在跟随，"
                "但没有任何一台声明是主站",
                "跟随者要有跟随对象。官方做法是 **PLC 当时间主站**："
                "程序里定时 READ_RTC 把时钟放到 V 区（如 VB100），"
                "屏在 WinCC flexible 的「连接 → 区域指针 → 日期/时间 PLC」里"
                "指到这个地址")

    # ---- K11 / K12 读数之间的差（每台都跟"主站"比，不做两两比较）----
    # 已经是缺省值 2000-01-01 的行不参与比较：K10 已经报过"根本没设"，
    # 再拿它跟别人比会算出 1.4e7 分钟这种没意义的数。
    timed = [r for r in rows
             if r["reading"] is not None and r["reading"] > DEFAULT_TIME + timedelta(days=1)]
    anchor = None
    for r in rows:
        if r["master"] is True and r in timed:
            anchor = r
            break
    if anchor is None and timed:
        anchor = timed[0]

    # 一年漂移的累计上限：±120 秒/月 × 12
    year_budget = DRIFT_S_PER_MONTH * 12
    for r in timed:
        if r is anchor:
            continue
        diff = (r["reading"] - anchor["reading"]).total_seconds()
        if abs(diff) < 1:
            continue
        label = f"{anchor['device']} 与 {r['device']}"
        if abs(diff) % 3600 == 0:
            hours = abs(diff) / 3600
            add("K11", "ERROR", label,
                f"差整 {hours:g} 小时",
                "差整小时几乎一定是**时区/UTC 与本地时间混用**：PLC 的 RTC 里"
                "只有年月日时分秒，没有时区字段（官方 RTC 页的 8 字节里没有这一项），"
                "存的就是本地时间；而上位机/日志软件若按 UTC 解释就会差 8 小时。"
                "把两边都按本地时间对齐，别在一处做时区换算",
                basis="inferred", conf="高度可能")
        elif abs(diff) > year_budget:
            add("K12", "ERROR", label, f"读数差 {fmt_secs(diff)}",
                f"这个差值已经超过「漂移」能解释的范围：官方精度 ±{DRIFT_S_PER_MONTH} "
                f"秒/月，跑满一年也才 {fmt_secs(year_budget)}。差这么多说明两台的钟"
                "**根本不是同源的**——要么一边从来没设过，要么一边是另一套时钟源"
                "（PC 本机时间、屏自己的钟）。先确认谁跟谁同步")
        else:
            days = abs(diff) / DRIFT_S_PER_MONTH * DAYS_PER_MONTH
            add("K12", "WARN", label, f"读数差 {fmt_secs(diff)}",
                "这就是「同一个事件在日志和报警里时间不一样」的直接原因。"
                f"按 ±{DRIFT_S_PER_MONTH} 秒/月的精度，{fmt_secs(abs(diff))} 的漂移量"
                f"相当于 {days:.3g} 天没对过时。如果两台确实同步过、又只差这么点，"
                "那多半是采集侧延迟（屏的区域指针周期、通讯往返），不是时钟本身")

    return findings, blind


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], rows: list[dict], blind: list[str],
           tolerance_s: float = 60.0) -> str:
    lines = ["时间戳链路核对（离线）", "=" * 44,
             f"{len(rows)} 个时间来源；发现 {len(findings)} 条"
             f"（容差 {fmt_secs(tolerance_s)}）"]
    if rows:
        head = [("设备", 12, False), ("类型", 7, False), ("时钟源", 9, False),
                ("主站", 5, True), ("当前读数", 20, False), ("备份", 9, False)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            kind = {"cpu": "CPU", "hmi": "屏", "pc": "上位机",
                    "logger": "日志"}.get(r["kind"] or "", "?")
            src = {"internal": "内部", "follow": "跟随PLC", "manual": "手动",
                   "pc": "PC"}.get(r["source"] or "", "—")
            bk = {"supercap": "超级电容", "battery": "SB BA01",
                  "none": "无"}.get(r["backup"] or "", "—")
            cells = [(r["device"], 12, False), (kind, 7, False), (src, 9, False),
                     ("是" if r["master"] else ("否" if r["master"] is False else "—"), 5, True),
                     (f"{r['reading']:%Y-%m-%d %H:%M:%S}" if r["reading"]
                      else (r["reading_raw"] or "—"), 20, False),
                     (bk, 9, False)]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 实时时钟）：",
              f"  · 精度 ±{DRIFT_S_PER_MONTH} 秒/月（每天约 "
              f"{DRIFT_S_PER_MONTH / DAYS_PER_MONTH:g} 秒、每年约 24 分钟）",
              f"  · 超级电容保持：通常 {HOLD_DAYS_TYPICAL} 天、25 °C 时最少 "
              f"{HOLD_DAYS_MIN} 天；放电完毕后时钟**停在缺省值并不开始走动**",
              "  · 缺省值 2000-01-01 00:00:00 星期六；紧凑型 CR40/CR60 没有 RTC 也没有电容",
              "  · T 区 8 字节全是 BCD：年/月/日/时/分/秒/保留(0)/星期",
              "  · 星期是 **1 = 星期日、7 = 星期六**，0 = 禁止计星期",
              "  · 最小可读单位 1 秒；SET_RTC 必须沿触发；主程序与中断里不要同时调",
              "", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 实时时钟 —— 官方表速查", "=" * 44,
             "", "一、T 区 8 字节（READ_RTC / SET_RTC 共用同一格式）", ""]
    lines.append("  " + _pad("偏移", 7) + _pad("内容", 8) + "取值")
    for off, name, rng in T_FIELDS:
        lines.append("  " + _pad(off, 7) + _pad(name, 8) + rng)
    lines += ["",
              "  · 全部是 **BCD**（16#12 表示 12）；状态表里要用十六进制看",
              "  · 年份只有两位，00 表示 2000；2099 年之前的闰年都能正确处理",
              "  · T+7 写入时被忽略，读取时按当前年月日报告正确的星期",
              "",
              "二、精度与保持时间", "",
              "  " + _pad("CPU 型号", 14) + _pad("精度", 12) + "保持时间"]
    for m in ("SR20", "SR40", "ST40", "ST60", "SR60"):
        lines.append("  " + _pad(f"CPU {m}", 14) + _pad("±120 s/月", 12)
                     + f"通常 {HOLD_DAYS_TYPICAL} 天，25 °C 时最少 {HOLD_DAYS_MIN} 天"
                       "（免维修超级电容）")
    lines.append("  " + _pad("CPU CR40/CR60", 14) + _pad("—", 12) + "无 RTC、无超级电容，断电即丢")
    lines += ["",
              f"  折成日常说法：±120 秒/月 = 每天约 "
              f"{DRIFT_S_PER_MONTH / DAYS_PER_MONTH:g} 秒 = 每年约 24 分钟。",
              f"  所以「两个月没校时」就可能偏 4 分钟，足够让日志和报警对不上。",
              "",
              "三、缺省值（长时间断电后初始化）", "",
              "  2000-01-01 00:00:00　星期六",
              "  官方原话：缓冲电源放电完毕后，再次上电后时钟将**停止在缺省值，",
              "  并不开始走动**——不重新设置它就一直停在 2000 年。",
              "",
              "四、怎么设时钟", "",
              "  · 软件：PLC → 设置实时时钟（可「读取 PC 时钟」、可勾夏时制调整）",
              "  · 程序：SET_RTC（写）/ READ_RTC（读），缓冲区是 8 字节 BCD",
              "  · 长期备份：SB BA01 电池板（CPU 固件 V2.0+，电池 CR1025 另购）",
              "",
              "五、四条最容易错的", "",
              "  · 星期 **1 = 星期日**，不是星期一；0 = 禁止计星期",
              "  · 读回来是 **BCD**，当整数用 10 月会变 16",
              "  · **SET_RTC 必须沿触发**，持续激活写不进去；主程序与中断别同时调"
              "（二重访问 → SM4.3 置位 → 0007H）",
              "  · 最小单位是 **1 秒**，读得比 1 秒快没有意义（建议 SM0.5 上升沿）",
              "",
              "六、错误码（ENO=0 的非致命错误）", "",
              "  0006H　间接地址",
              "  0007H　数据错误（仅限设置实时时钟指令）—— 例如填 2 月 30 日",
              ]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    lines = [x.replace("**", "") for x in lines]
    return "\n".join(lines)


class _BadInput(Exception):
    """`calc` 的参数值认不出。以前这里 `return` 一句错误文本、`main` 照样退 0——
    同一个脚本里 `check --tolerance 胡说` 退 3、`calc --tolerance 胡说` 退 0，
    调用方看到的是「算成功了」。判据写在 `test_clock_check` 的「calc 认不出退 3」。"""


def render_calc(args) -> str:
    lines = ["时钟漂移 / 保持时间换算", "=" * 30,
             f"官方精度 ±{DRIFT_S_PER_MONTH} 秒/月"
             f"（每天约 {DRIFT_S_PER_MONTH / DAYS_PER_MONTH:g} 秒）", ""]
    did = False
    if args.tolerance:
        sec = _parse_seconds(args.tolerance)
        if sec is None:
            raise _BadInput(f"容差认不出：{args.tolerance}（写 60s / 2m / 1h）")
        days = max_interval_days(sec)
        lines += [f"容差 {fmt_secs(sec)} → 最多 {days:.3g} 天要校一次时",
                  f"  （{sec:g} 秒 ÷ {DRIFT_S_PER_MONTH} 秒/月 × {DAYS_PER_MONTH:g} 天）"]
        did = True
    if args.offline:
        off = parse_duration(args.offline)
        if off is None:
            raise _BadInput(f"断电时长认不出：{args.offline}（写 10d / 8h / 30m）")
        bk = norm_backup(args.backup or "supercap") or "supercap"
        hold = hold_days(bk)
        if hold == (None, None):
            lines.append(f"断电 {fmt_days(off)}：SB BA01 电池板的续航官方未给数字，判不了")
        elif hold[0] == 0.0:
            lines.append(f"断电 {fmt_days(off)}：没有备份电源，"
                         "上电后时钟停在 2000-01-01 且不走")
        else:
            typical, minimum = hold
            verdict = ("超了——上电后时钟停在 2000-01-01 且不走"
                       if off > typical else
                       ("贴近下限，不可靠" if off > minimum else "在保持时间内"))
            if off > typical:
                margin = f"  已经超出典型值 {fmt_days(off - typical)}"
            else:
                margin = f"  安全余量：距典型值还有 {fmt_days(typical - off)}"
            lines += [f"断电 {fmt_days(off)} vs 超级电容保持"
                      f"（通常 {typical:g} 天 / 最少 {minimum:g} 天）：{verdict}", margin]
        did = True
    if not did:
        lines.append("给 --tolerance 或 --offline 之一。")
    return "\n".join(lines)


def _parse_seconds(text: str) -> float | None:
    s = (text or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(s|秒|m|分|分钟|h|小时)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "s"
    if unit in ("m", "分", "分钟"):
        return val * 60
    if unit in ("h", "小时"):
        return val * 3600
    return val


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """设备,类型,时钟源,主站,当前读数,备份方式,断电时长,上次设置,星期约定,BCD直读,读周期,时间标签,区域指针周期
CPU ST40,cpu,内部,是,2026-11-27 20:56:48,超级电容,10d,2026-08-01,1=星期一,是,每扫描,有,
触摸屏,hmi,跟随PLC,否,2026-11-27 20:56:50,,,2026-11-20,1=星期一,否,1s,有,60s
上位机,pc,PC,是,2026-11-27 12:56:48,,,2025-01-01,1=星期日,否,1s,有,
日志文件,logger,跟随PLC,否,2000-01-01 00:00:00,,,,1=星期日,否,1s,有,
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="时间戳链路核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例时钟表 CSV")
    sub.add_parser("map", help="打印官方表速查")

    c = sub.add_parser("calc", help="漂移 / 保持时间换算")
    c.add_argument("--tolerance", help="允许的最大偏差，如 60s / 2m")
    c.add_argument("--offline", help="断电时长，如 10d / 8h")
    c.add_argument("--backup", help="备份方式：supercap / battery / none")

    p = sub.add_parser("check", help="核对时间戳链路")
    p.add_argument("table", help="时钟表 CSV")
    p.add_argument("--tolerance", default="60s", help="允许的最大偏差（默认 60s）")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        try:
            print(render_calc(args))
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        return 0

    tol = _parse_seconds(args.tolerance)
    if tol is None:
        print(f"容差认不出：{args.tolerance}", file=sys.stderr)
        return 3
    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows, tol)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind,
                          "tolerance_s": tol, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, rows, blind, tol))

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
