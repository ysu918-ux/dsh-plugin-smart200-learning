#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""memcard_check.py — S7-200 SMART 存储卡核对（程序传输 / 固件更新 / 恢复出厂，离线）。

一句话：存储卡上**只有一个工作文件** `S7_JOB.S7S`，里面那行字符串决定
CPU 把这张卡当成什么卡。字符串写错、后缀没改、文件夹没配、容量不对档，
CPU 上电后一律只有「STOP 灯 2 Hz 闪」——**跟成功一模一样**。

钉五类事：

1. **卡的身份由 `S7_JOB.S7S` 的内容决定，不由文件夹决定**。三个合法值：
   `TO_ILM`（程序传输卡）、`FWUPDATE`（固件更新卡）、`RESET_TO_FACTORY`
   （恢复出厂设置卡）。两个数据文件夹（`SIMATIC.S7S` / `FWUPDATE.S7S`）
   理论上可以共存，但**工作文件只有一个**，它说是什么卡就是什么卡。
2. **容量按固件分档，不是「越大越好」**。V2 只支持 **4 / 8 / 16 GB**，
   **2 GB 与 32 GB 明文不支持**；V3 支持 **4 ~ 128 GB**。两档都要求 **FAT32**。
   V3 还多一条：速度等级 **≤ Class10/U1（10 MB/s）**。
3. **三种操作的上电行为与成功灯态是同一条**：传输/更新/恢复进行中
   RUN 与 STOP 灯 **2 Hz 交替**；成功后**只有 STOP 灯 2 Hz 闪**。
4. **成功与「什么都没做」的灯态相同**。空卡或未知卡上电也是「只有 STOP 灯
   2 Hz 闪」——所以**灯态不能单独当判据**，必须回头核「卡里到底有什么」
   与「操作后 CPU 里到底变了没有」。
5. **失败是 STOP 与 ERROR 同时 2 Hz 闪**。三种操作失败都是这个灯态，
   **进行中拔卡也是这个灯态**——分不出是「卡做错了」还是「拔早了」。

它查这些（MC 系列，共 11 条）：
  MC0  ERROR  固件版本 / 容量 / 文件系统 / JOB 内容 认不出
  MC1  ERROR  容量不在该固件支持范围内
  MC2  ERROR  文件系统不是 FAT32
  MC3  WARN   速度等级高于 Class10/U1
  MC4  ERROR  JOB 字符串不是三个合法值之一
  MC5  ERROR  JOB 与卡上的文件夹不配套
  MC6  WARN   同一张卡上同时有程序传输文件与固件更新文件
  MC7  ERROR  恢复出厂卡里还带着程序或固件文件
  MC8  INFO   空卡：上电不执行任何操作
  MC9  ERROR  工作文件给了多个值（一张卡只能是一种卡）
  MC10 INFO   汇总（这张卡是什么卡、上电会做什么、成功与失败各是什么灯态）

另有 `led` 子命令：把现场看到的灯态翻成人话（**成功与无操作同态**这件事
在那里会明确写出来）。

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python memcard_check.py map
  python memcard_check.py codes
  python memcard_check.py demo
  python memcard_check.py calc --fw V3 --size 16 --fs FAT32 --job TO_ILM --folders SIMATIC.S7S
  python memcard_check.py led STOP-2HZ
  python memcard_check.py check 卡清单.csv [--json]

卡清单 CSV 列（一行一张卡）：
  卡号,固件,容量GB,文件系统,速度等级,JOB内容,文件夹

  固件      V2 / V3（也认 V2.8 / V3.0 这类写法）
  容量GB    2 / 4 / 8 / 16 / 32 / 64 / 128
  文件系统  FAT32 / FAT / exFAT / NTFS
  速度等级  4 / 6 / 10 / Class10 / U1 / U3（不填按合规处理，标盲区）
  JOB内容   卡里 S7_JOB.S7S 打开后的那一行字符串
  文件夹    卡根目录下的 S7S 文件夹，多个用分号隔开；没有就留空

来源：容量分档、文件系统、速度等级、三个 JOB 字符串、两个文件夹名、
三种操作的上电行为与 LED 三态，全部取自西门子官方《存储卡》页
（自动化系统 > PLC 和组件 > S7-200 SMART > 高级功能，2026-01-16 版）。
**本工具只做一致性判定与分档比对，不引入新数字，也不读卡。**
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

# ---------------------------------------------------------------- 分档表
FW_V2 = "V2"
FW_V3 = "V3"

FIRMWARE = {
    FW_V2: {
        "label": "V2（V2.8 及以下）",
        "sizes": (4, 8, 16),
        "bad_sizes": (2, 32),
        "lo": 4,
        "hi": 16,
        "note": "商用 MicroSD，只支持 4G / 8G / 16G；**2G 与 32G 容量不支持**",
    },
    FW_V3: {
        "label": "V3（V3.0 起）",
        "sizes": None,
        "bad_sizes": (),
        "lo": 4,
        "hi": 128,
        "note": "FAT32，标准商用 microSD / microSDHC / microSDXC，容量 4 GB ~ 128 GB",
    },
}

JOB_CARD = {
    "TO_ILM": "程序传输卡",
    "FWUPDATE": "固件更新卡",
    "RESET_TO_FACTORY": "恢复出厂设置卡",
}
CARD_JOB = {v: k for k, v in JOB_CARD.items()}

FOLDER_OF = {
    "TO_ILM": "SIMATIC.S7S",
    "FWUPDATE": "FWUPDATE.S7S",
    "RESET_TO_FACTORY": None,
}
FOLDER_JOB = {"SIMATIC.S7S": "TO_ILM", "FWUPDATE.S7S": "FWUPDATE"}

# 官方这页只出现这三个字符串；TO_ROM / TO_RAM 是网上流传的别的型号写法
LEGACY_WRONG = {"TO_ROM": "TO_ILM", "TO_RAM": "TO_ILM"}

FS_OK = "FAT32"

# 速度等级 → MB/s 数值（只用于「有没有超过 Class10/U1」这一条）
SPEED = {
    "4": 4, "CLASS4": 4, "C4": 4,
    "6": 6, "CLASS6": 6, "C6": 6,
    "10": 10, "CLASS10": 10, "C10": 10, "U1": 10, "A1": 10,
    "U3": 30, "V30": 30,
    "A2": 10,
}
SPEED_LIMIT = 10

# LED 三态（官方原文逐条对上）
LED = {
    "STOP-2HZ": {
        "label": "只有 STOP 灯 2 Hz 闪烁",
        "mean": "**操作成功，或者什么都没做**",
        "cases": [
            "固件更新成功，但 CPU 需要重新上电或重启（版本要重启后才变）",
            "程序传输成功",
            "恢复出厂设置成功",
            "**空卡或未知卡：没有执行任何操作**",
            "在**上电状态**下插入了一张卡（不会自动执行）",
        ],
        "next": "先拔卡看闪烁是否停止，再回头核「卡里到底有什么」——"
                "这一态里既有成功也有无操作，**光看灯分不出来**",
    },
    "STOP-ERROR-2HZ": {
        "label": "STOP 灯与 ERROR 灯同时 2 Hz 闪烁",
        "mean": "**操作失败**",
        "cases": [
            "固件更新没有成功",
            "程序传输没有成功",
            "恢复出厂设置没有成功",
            "**操作进行中把卡拔了**（也是这个灯态）",
        ],
        "next": "先排除「拔早了」，再核 JOB 字符串拼写与后缀、文件夹名、"
                "固件文件名是否为「订货号+版本号」",
    },
    "RUN-STOP-ALT": {
        "label": "RUN 灯与 STOP 灯 2 Hz 交替点亮（繁忙）",
        "mean": "**正在执行，别动它**",
        "cases": [
            "固件更新正在进行",
            "程序传输正在进行",
        ],
        "next": "等它停下来：停下来之后会转成「只有 STOP 灯闪」或"
                "「STOP 与 ERROR 同时闪」两种之一",
    },
}
LED_ALIAS = {
    "STOP": "STOP-2HZ", "STOP2HZ": "STOP-2HZ", "STOP-2HZ": "STOP-2HZ",
    "STOP-ERROR": "STOP-ERROR-2HZ", "STOP+ERROR": "STOP-ERROR-2HZ",
    "STOP-ERROR-2HZ": "STOP-ERROR-2HZ", "STOPERROR": "STOP-ERROR-2HZ",
    "RUN-STOP": "RUN-STOP-ALT", "ALT": "RUN-STOP-ALT", "BUSY": "RUN-STOP-ALT",
    "RUN-STOP-ALT": "RUN-STOP-ALT", "交替": "RUN-STOP-ALT",
    "繁忙": "RUN-STOP-ALT",
}

BOUNDARY = [
    "容量、文件系统、速度等级、三个 JOB 字符串、两个文件夹名、LED 三态"
    "全部取自官方《存储卡》页（2026-01-16 版）；卡本身读不到——"
    "工具判的是「你抄下来的这张卡清单自相矛盾吗」，不挂载、不读卡、不格式化",
    "官方这页只出现 `TO_ILM` / `FWUPDATE` / `RESET_TO_FACTORY` 三个字符串。"
    "网上流传的 `TO_ROM` / `TO_RAM` 在这一页里没有出现，本工具按「不是这一页"
    "给的值」报出来；以你手上 Micro/WIN SMART 生成的卡为准——软件写出来的"
    "卡是权威样本，若软件确实写 `TO_ROM`，那就是这一页没覆盖的版本差异",
    "灯态不能单独当判据：「只有 STOP 灯 2 Hz 闪」同时是「成功」与"
    "「空卡无操作」；「STOP 与 ERROR 同时闪」同时是「失败」与「进行中拔卡」。"
    "两条都必须结合卡里有什么、CPU 里变了没有才能定性",
    "速度等级只对 V3 有官方要求（≤ Class10/U1）；V2 那一段官方没写速度等级，"
    "所以 V2 卡填了高等级时不判错，只在「这次没条件查」里说明一句",
    "V3 上大于 32 GB 的卡要用第三方工具格式化成 FAT32——Windows 自己"
    "格不了大于 32 GB 的 FAT32。这是操作提示，不是卡的错，所以只提示不报错",
    "恢复出厂设置不改固件版本：它把 IP 恢复出厂默认、清空程序块与数据块"
    "与系统块，固件版本保持操作前的值——想降/升固件要走固件更新卡",
    "卡不是必需品：程序存在 CPU 的 EEPROM 里、永久保存，EEPROM 不能用"
    "存储卡扩容——「插张卡程序就能变大」是错的",
    "不连设备、不读卡、不写卡、不格式化：只回答「这张卡在纸面上配得对不对」",
]

CHECK_CODES = ["MC0", "MC1", "MC2", "MC3", "MC4", "MC5",
               "MC6", "MC7", "MC8", "MC9", "MC10"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

HEADER = "卡号,固件,容量GB,文件系统,速度等级,JOB内容,文件夹"

FIELD_LABEL = {
    "fw": "固件", "size": "容量", "fs": "文件系统",
    "speed": "速度等级", "job": "JOB内容", "folders": "文件夹",
}


# ---------------------------------------------------------------- 归一化
def _up(text: str | None) -> str:
    return str(text or "").strip().upper().replace(" ", "").replace("\u3000", "")


def norm_fw(text: str | None) -> str | None:
    s = _up(text)
    if not s:
        return None
    m = re.match(r"^V?(\d)", s)
    if not m:
        return None
    major = m.group(1)
    if major == "2":
        return FW_V2
    if major == "3":
        return FW_V3
    return None


def parse_size(text: str | None) -> tuple[int | None, str | None]:
    s = _up(text).replace("GB", "").replace("G", "")
    if not s:
        return None, None
    if not re.match(r"^\d+(?:\.\d+)?$", s):
        return None, f"容量「{text}」认不出——写数字，单位 GB（例如 8）"
    v = float(s)
    if v <= 0:
        return None, f"容量「{text}」不可能是 0 或负数"
    return int(v), None


def norm_fs(text: str | None) -> str | None:
    s = _up(text)
    if not s:
        return None
    if s in ("FAT32", "FAT-32", "FAT 32"):
        return "FAT32"
    if s in ("FAT", "FAT16", "FAT-16"):
        return "FAT16"
    if s in ("EXFAT", "EX-FAT"):
        return "exFAT"
    if s in ("NTFS",):
        return "NTFS"
    return s


def parse_speed(text: str | None) -> tuple[int | None, str | None]:
    s = _up(text)
    if not s:
        return None, None
    if s in SPEED:
        return SPEED[s], None
    m = re.match(r"^(?:CLASS|C|U|V|A)?(\d+)$", s)
    if m:
        return int(m.group(1)), None
    return None, f"速度等级「{text}」认不出——写 4 / 6 / 10 / Class10 / U1 / U3"


def parse_job(text: str | None) -> tuple[str | None, list[str], str | None]:
    """返回 (单个 JOB 值或 None, 全部值列表, 错误)。多个值用 ; 或 + 分隔。"""
    raw = str(text or "").strip()
    if not raw:
        return None, [], None
    parts = [p.strip() for p in re.split(r"[;+＋、,，]", raw) if p.strip()]
    vals = [_up(p) for p in parts]
    if len(vals) > 1:
        return None, vals, None
    return vals[0], vals, None


def norm_folders(text: str | None) -> list[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    out = []
    for p in re.split(r"[;+＋、,，]", raw):
        v = _up(p).replace("\\", "")
        if v and v not in out:
            out.append(v)
    return out


# ---------------------------------------------------------------- 核算
def build_entry(line: int, no_txt: str, fw_txt: str, size_txt: str,
                fs_txt: str, speed_txt: str, job_txt: str,
                folder_txt: str) -> dict:
    errs: list[str] = []
    bad: list[str] = []

    fw = norm_fw(fw_txt)
    if fw is None and _up(fw_txt):
        errs.append(f"固件「{fw_txt}」认不出——写 V2 或 V3")
        bad.append("fw")

    size, e = parse_size(size_txt)
    if e:
        errs.append(e)
        bad.append("size")

    fs = norm_fs(fs_txt)

    speed, e = parse_speed(speed_txt)
    if e:
        errs.append(e)
        bad.append("speed")

    raw_job, job_vals, _ = parse_job(job_txt)
    job = raw_job if raw_job in JOB_CARD else None
    if raw_job is not None and job is None:
        bad.append("job")

    return {
        "line": line, "no": str(no_txt or "").strip() or f"第{line}行",
        "fw": fw, "size": size, "fs": fs, "speed": speed,
        "job": job, "job_vals": job_vals, "folders": norm_folders(folder_txt),
        "errs": errs, "bad": bad,
    }


def judge(entries: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    by_line: dict[int, list[tuple[str, str]]] = {}
    cur: dict = {"line": None}

    def add(code, sev, msg_, hint=""):
        findings.append({"code": code, "severity": sev, "msg": msg_, "hint": hint})
        if cur["line"] is not None:
            by_line.setdefault(cur["line"], []).append((code, sev))

    for e in entries:
        cur["line"] = e["line"]
        tag = f"第 {e['line']} 行「{e['no']}」"

        for msg in e["errs"]:
            add("MC0", "ERROR", f"{tag}：{msg}", "")

        if e["fw"] is None:
            if not any("固件" in m for m in e["errs"]):
                add("MC0", "ERROR",
                    f"{tag}：没填固件版本",
                    "容量分档按固件走——V2 只认 4/8/16 GB，V3 认 4~128 GB，"
                    "**同一张卡在两个版本上的结论可能相反**，所以这一栏必须填")
            continue

        meta = FIRMWARE[e["fw"]]

        # ---- MC1 容量
        if e["size"] is not None:
            sz = e["size"]
            if e["fw"] == FW_V2:
                if sz in meta["bad_sizes"]:
                    add("MC1", "ERROR",
                        f"{tag}：{sz} GB 在 V2 上明文不支持",
                        "官方原话：「支持容量为 4G，8G，16G；**2G 和 32G 容量不支持**」。"
                        "2G 太小、32G 是 SDHC 大容量档，V2 都不认——"
                        "**卡插着没反应、灯也只是 STOP 闪，很像卡坏了**，"
                        "换 4/8/16 GB 的卡即可")
                elif sz not in meta["sizes"]:
                    add("MC1", "ERROR",
                        f"{tag}：{sz} GB 不在 V2 的支持范围内",
                        f"V2 只支持 {meta['note']}")
            else:
                if sz < meta["lo"] or sz > meta["hi"]:
                    add("MC1", "ERROR",
                        f"{tag}：{sz} GB 不在 V3 的支持范围内（4 ~ 128 GB）",
                        "V3 支持标准商用 microSD / microSDHC / microSDXC，"
                        "容量 4 GB 到 128 GB。低于 4 GB 与高于 128 GB 都不认")

        # ---- MC2 文件系统
        if e["fs"] and e["fs"] != FS_OK:
            extra = ""
            if e["fw"] == FW_V3 and (e["size"] or 0) > 32:
                extra = ("\n另外：大于 32 GB 的卡 **Windows 自己格不了 FAT32**，"
                         "要用第三方工具格——所以「右键格式化里没有 FAT32」"
                         "不是卡坏了")
            add("MC2", "ERROR",
                f"{tag}：文件系统是 {e['fs']}，要求 FAT32",
                "两个版本都要求 **FAT32**。exFAT / NTFS / FAT16 一律不认——"
                "**卡在电脑上能打开、插到 CPU 上却什么都不做**，这是最常见的一种"
                + extra)

        # ---- MC3 速度等级
        if e["speed"] is not None and e["speed"] > SPEED_LIMIT:
            if e["fw"] == FW_V3:
                add("MC3", "WARN",
                    f"{tag}：速度等级 {e['speed']} MB/s 高于 Class10/U1（10 MB/s）",
                    "V3 明文要求 **speed class ≤ Class10/U1（即 10MB/s）**。"
                    "高速卡（U3 / V30）不是「更快更好」——规格外，"
                    "行为官方没承诺，换一张 Class10 的卡最省事")
            else:
                blind.append(f"{tag}：V2 那一段官方没写速度等级要求，"
                             f"这张卡填的是 {e['speed']} MB/s，判不了")

        # ---- 盲区：该填没填
        if e["size"] is None:
            blind.append(f"{tag}：没填容量——判不了 MC1（容量按固件分档，"
                         f"同一张卡在两档上结论可能相反）")
        if not e["fs"]:
            blind.append(f"{tag}：没填文件系统——判不了 MC2（两档都要求 FAT32）")
        if e["speed"] is None and e["fw"] == FW_V3:
            blind.append(f"{tag}：没填速度等级——判不了 MC3"
                         f"（V3 要求 ≤ Class10/U1）")

        # ---- MC9 多个工作文件
        if len(e["job_vals"]) > 1:
            add("MC9", "ERROR",
                f"{tag}：工作文件给了 {len(e['job_vals'])} 个值"
                f"（{'、'.join(e['job_vals'])}）",
                "一张卡上只有一个 `S7_JOB.S7S`，它说是什么卡就是什么卡。"
                "写成两行/两个值说明你把两张卡的清单混在一行了——"
                "拆成两行再判")

        # ---- MC4 JOB 字符串
        job = e["job"]
        if e["job_vals"] and job is None and len(e["job_vals"]) == 1:
            raw = e["job_vals"][0]
            if raw in LEGACY_WRONG:
                add("MC4", "ERROR",
                    f"{tag}：JOB 内容写的是 {raw}，官方这一页给的是 "
                    f"{LEGACY_WRONG[raw]}",
                    f"`{raw}` 是别的型号（或网上文章）的写法，"
                    f"在 S7-200 SMART 这一页里**没有出现**。程序传输卡要写 "
                    f"**`TO_ILM`**。以你手上 Micro/WIN SMART 生成的卡为准——"
                    f"软件写出来的卡是权威样本")
            else:
                add("MC4", "ERROR",
                    f"{tag}：JOB 内容「{raw}」不是三个合法值之一",
                    "只有三个：**`TO_ILM`**（程序传输）、**`FWUPDATE`**（固件更新）、"
                    "**`RESET_TO_FACTORY`**（恢复出厂）。常见错法：写成小写、"
                    "多了空格或换行、把 `.txt` 直接改名成 `.S7S` 但内容是中文说明。"
                    "**文件后缀必须是 `.S7S`**，记事本默认存成 `.txt` 要手动改")

        # ---- MC5 JOB 与文件夹配套
        folders = e["folders"]
        if job in JOB_CARD and job != "RESET_TO_FACTORY":
            need = FOLDER_OF[job]
            if need and need not in folders:
                others = [f for f in folders if f in FOLDER_JOB]
                extra = (f"（卡上是 {'、'.join(others)}）" if others else "（卡上没有 S7S 文件夹）")
                add("MC5", "ERROR",
                    f"{tag}：JOB 说是{JOB_CARD[job]}，但缺 {need} 文件夹{extra}",
                    f"`{job}` 要配 `{need}` 文件夹。**工作文件决定身份、文件夹提供内容**："
                    f"身份对但内容缺，上电会走「试图操作但没成功」那条路——"
                    f"灯态是 **STOP 与 ERROR 同时 2 Hz 闪**")

        # ---- MC6 两类文件共存
        if "SIMATIC.S7S" in folders and "FWUPDATE.S7S" in folders:
            add("MC6", "WARN",
                f"{tag}：同一张卡上同时有 SIMATIC.S7S 与 FWUPDATE.S7S",
                "两个文件夹理论上可以共存，但**工作文件只有一个**，"
                "它说是什么卡就是什么卡。官方建议**不要**在同一张卡上同时放"
                "程序传输文件与固件更新文件——现场最怕的是「以为在传程序，"
                "结果刷了固件」。另外 CPU 在制作程序传输卡时，会先把 "
                "`FWUPDATE.S7S` 与工作文件删掉再写")

        # ---- MC7 恢复出厂卡带别的文件
        if job == "RESET_TO_FACTORY" and folders:
            add("MC7", "ERROR",
                f"{tag}：恢复出厂卡里还带着 {'、'.join(folders)}",
                "恢复出厂设置卡只需要一个 `S7_JOB.S7S`（内容 "
                "`RESET_TO_FACTORY`），**不需要任何文件夹**。卡里还带程序，"
                "说明这张卡是「程序卡改的」——上电仍按 JOB 走恢复出厂，"
                "结果是 **IP 回出厂默认、程序块/数据块/系统块全清**，"
                "而你以为它在传程序")

        # ---- MC8 空卡
        if not e["job_vals"] and not folders:
            add("MC8", "INFO",
                f"{tag}：空卡（没有工作文件、没有 S7S 文件夹）",
                "上电后**不会执行任何操作**，灯态是「只有 STOP 灯 2 Hz 闪」——"
                "**跟操作成功一模一样**。要判断「到底是成功还是没做」，"
                "只能看 CPU 里变没变（程序/固件版本/IP）")

    cur["line"] = None

    # ---- MC10 汇总（整张表一条）
    if entries:
        cnt = {"TO_ILM": 0, "FWUPDATE": 0, "RESET_TO_FACTORY": 0}
        rows = []
        for e in entries:
            j = e["job"]
            if j in cnt:
                cnt[j] += 1
                name = JOB_CARD[j]
            else:
                name = "认不出是什么卡"
            codes = by_line.get(e["line"], [])
            ne = sum(1 for c, s in codes if s == "ERROR")
            nw = sum(1 for c, s in codes if s == "WARN")
            if ne:
                state = f"ERROR {ne} 条" + (f" / WARN {nw} 条" if nw else "")
            elif nw:
                state = f"WARN {nw} 条"
            else:
                state = "干净"
            rows.append(f"{e['no']} → {name}（{state}）")
        unknown = len(entries) - sum(cnt.values())
        add("MC10", "INFO",
            f"共 {len(entries)} 张卡：程序传输卡 {cnt['TO_ILM']} 张、"
            f"固件更新卡 {cnt['FWUPDATE']} 张、恢复出厂卡 "
            f"{cnt['RESET_TO_FACTORY']} 张、认不出 {unknown} 张",
            "\n".join(rows))

    return findings, blind


# ---------------------------------------------------------------- 读表
def _cell(row: list[str], idx: dict, name: str) -> str:
    i = idx.get(name)
    return row[i].strip() if i is not None and i < len(row) else ""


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
    if "固件" not in head:
        return [], "表头要有「固件」列（其余列可选）"
    idx = {n: i for i, n in enumerate(head)}

    out: list[dict] = []
    for n, r in enumerate(rows[1:], start=2):
        out.append(build_entry(
            n, _cell(r, idx, "卡号"), _cell(r, idx, "固件"),
            _cell(r, idx, "容量GB") or _cell(r, idx, "容量"),
            _cell(r, idx, "文件系统"), _cell(r, idx, "速度等级"),
            _cell(r, idx, "JOB内容"), _cell(r, idx, "文件夹")))
    return out, None


# ---------------------------------------------------------------- 渲染
def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _w(s))
    return (" " * gap + s) if right else (s + " " * gap)


def _emit(L: list[str], f: dict) -> None:
    L.append(f"  {f['code']:5s} {f['severity']:5s} {f['msg']}")
    hint = f.get("hint") or ""
    for i, ln in enumerate(hint.splitlines()):
        L.append(("         → " if i == 0 else "           ") + ln)


def render_map() -> str:
    L = ["S7-200 SMART 存储卡（离线速查）", "=" * 56, ""]

    L.append("一、容量与格式按固件分档（两档结论可能相反）")
    for fw, m in FIRMWARE.items():
        rng = "4 / 8 / 16 GB" if fw == FW_V2 else "4 ~ 128 GB"
        L.append(f"  {_pad(m['label'], 20)} {_pad(rng, 14)} FAT32"
                 + ("   速度等级 ≤ Class10/U1" if fw == FW_V3 else "   速度等级：官方未写"))
    L.append("    V2 明文不支持 2 GB 与 32 GB；V3 上 >32 GB 要用第三方工具格 FAT32")
    L.append("    两档都只认 FAT32（exFAT / NTFS / FAT16 都不认）")

    L += ["", "二、卡的身份由工作文件决定（一张卡只能是一种卡）"]
    L.append(f"  {_pad('JOB 内容', 18)} {_pad('是什么卡', 18)} 需要的文件夹")
    for job, card in JOB_CARD.items():
        need = FOLDER_OF[job] or "（不需要文件夹）"
        L.append(f"  {_pad(job, 18)} {_pad(card, 18)} {need}")
    L.append("    卡根目录只有一个 S7_JOB.S7S；文件夹只提供内容，不决定身份")
    L.append("    官方这页只出现这三个字符串；TO_ROM / TO_RAM 不是这一页的值")

    L += ["", "三、上电后灯怎么闪（三种状态）"]
    for key, d in LED.items():
        L.append(f"  {_pad(d['label'], 34)} {d['mean']}")
    L.append("    **成功与「空卡无操作」同为只有 STOP 灯闪**——灯态不能单独定性")
    L.append("    **失败与「进行中拔卡」同为 STOP+ERROR 同时闪**")

    L += ["", "四、恢复出厂设置做什么、不做什么"]
    L.append("  做：IP 恢复出厂默认、清空程序块 / 数据块 / 系统块")
    L.append("  不做：**不改固件版本**（版本保持操作前的值）")

    L += ["", "五、卡不是必需品"]
    L.append("  程序存在 CPU 的 EEPROM 里、永久保存；**EEPROM 不能用存储卡扩容**")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


def render_codes() -> str:
    L = ["memcard_check.py — S7-200 SMART 存储卡核对", "",
         "检查码（MC 系列，共 11 条）："]
    for code, sev, msg in (
        ("MC0", "ERROR", "固件 / 容量 / 文件系统 / JOB 内容 认不出"),
        ("MC1", "ERROR", "容量不在该固件支持范围内"),
        ("MC2", "ERROR", "文件系统不是 FAT32"),
        ("MC3", "WARN", "速度等级高于 Class10/U1"),
        ("MC4", "ERROR", "JOB 字符串不是三个合法值之一"),
        ("MC5", "ERROR", "JOB 与卡上的文件夹不配套"),
        ("MC6", "WARN", "同一张卡上同时有程序传输与固件更新文件"),
        ("MC7", "ERROR", "恢复出厂卡里还带着程序或固件文件"),
        ("MC8", "INFO", "空卡：上电不执行任何操作"),
        ("MC9", "ERROR", "工作文件给了多个值"),
        ("MC10", "INFO", "汇总（是什么卡、上电做什么、成功与失败的灯态）"),
    ):
        L.append(f"  {code:5s} {sev:5s} {msg}")
    L += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 有盲区 / 3 输入错", "",
          "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_led(key: str) -> str:
    d = LED[key]
    L = ["存储卡 LED 灯态解读", "=" * 56, ""]
    L.append(f"  你看到的：{d['label']}")
    L.append(f"  意思：{d['mean']}")
    L += ["", "  对应的情形："]
    L += [f"    · {c}" for c in d["cases"]]
    L += ["", f"  下一步：{d['next']}", ""]
    if key == "STOP-2HZ":
        L.append("  **注意**：这一态里「成功」与「什么都没做」是同一条，")
        L.append("  只能靠「卡里有什么」与「CPU 里变了没有」分开。")
    elif key == "STOP-ERROR-2HZ":
        L.append("  **注意**：这一态里「卡做错了」与「进行中拔卡」是同一条。")
    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_calc(e: dict, findings: list[dict], blind: list[str]) -> str:
    L = ["存储卡判定（单张）", "=" * 56, ""]
    fw = FIRMWARE.get(e["fw"]) if e["fw"] else None
    L.append("  " + _pad("卡号", 10) + e["no"])
    L.append("  " + _pad("固件", 10) + (fw["label"] if fw else "（认不出）"))
    if e["size"] is not None:
        L.append("  " + _pad("容量", 10) + f"{e['size']} GB")
    if e["fs"]:
        L.append("  " + _pad("文件系统", 10) + e["fs"])
    if e["speed"] is not None:
        L.append("  " + _pad("速度等级", 10) + f"{e['speed']} MB/s")
    if e["job_vals"]:
        L.append("  " + _pad("JOB内容", 10) + "、".join(e["job_vals"])
                 + (f"  → {JOB_CARD[e['job']]}" if e["job"] in JOB_CARD else ""))
    if e["folders"]:
        L.append("  " + _pad("文件夹", 10) + "、".join(e["folders"]))
    L.append("")

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    # 单卡判定不重复给整表汇总
    info = [f for f in findings if f["severity"] == "INFO" and f["code"] != "MC10"]
    if not hard:
        L.append("  这张卡没查出问题。")
    else:
        for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                             int(x["code"][2:]))):
            _emit(L, {**f, "msg": f["msg"].split("」：", 1)[-1]})
    if info:
        L.append("")
        for f in info:
            _emit(L, {**f, "msg": f["msg"].split("」：", 1)[-1]})
    if blind:
        L.append("")
        L.append("  盲区：")
        for b in blind:
            L.append(f"  · {b}")
    L += ["", "  容量与格式看 map；灯态解读用 led 子命令。"]
    return "\n".join(L)


def render(entries: list[dict], findings: list[dict], blind: list[str]) -> str:
    L = ["S7-200 SMART 存储卡核对", "=" * 56, ""]

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings if f["severity"] == "INFO"]
    hard.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], int(x["code"][2:])))

    if not hard:
        L.append("  这张卡没查出问题。")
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


DEMO = """卡号,固件,容量GB,文件系统,速度等级,JOB内容,文件夹
K1,V2,8,FAT32,10,TO_ILM,SIMATIC.S7S
K2,V2,2,FAT32,10,TO_ILM,SIMATIC.S7S
K3,V2,32,FAT32,10,TO_ILM,SIMATIC.S7S
K4,V3,64,exFAT,10,FWUPDATE,FWUPDATE.S7S
K5,V3,64,FAT32,U3,FWUPDATE,FWUPDATE.S7S
K6,V3,64,FAT32,10,TO_ROM,SIMATIC.S7S
K7,V3,16,FAT32,10,FWUPDATE,SIMATIC.S7S
K8,V3,16,FAT32,10,TO_ILM,SIMATIC.S7S;FWUPDATE.S7S
K9,V3,16,FAT32,10,RESET_TO_FACTORY,SIMATIC.S7S
K10,V3,16,FAT32,10,,
K11,V3,16,FAT32,10,TO_ILM;FWUPDATE,SIMATIC.S7S
K12,V2,4,NTFS,4,XYZ,
K13,V1,8,FAT32,10,TO_ILM,SIMATIC.S7S
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="memcard_check.py",
        description="S7-200 SMART 存储卡核对（程序传输 / 固件更新 / 恢复出厂，离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：容量分档、三个 JOB 字符串、LED 三态")
    sub.add_parser("codes", help="检查码说明")
    sub.add_parser("demo", help="输出一份故意留错的卡清单 CSV")

    pc = sub.add_parser("calc", help="单张卡快速判定")
    pc.add_argument("--no", default="卡1", help="卡号（随便写，用于显示）")
    pc.add_argument("--fw", default="", help="V2 / V3")
    pc.add_argument("--size", default="", help="容量，单位 GB")
    pc.add_argument("--fs", default="", help="FAT32 / exFAT / NTFS")
    pc.add_argument("--speed", default="", help="4 / 6 / 10 / Class10 / U1 / U3")
    pc.add_argument("--job", default="", help="TO_ILM / FWUPDATE / RESET_TO_FACTORY")
    pc.add_argument("--folders", default="", help="SIMATIC.S7S / FWUPDATE.S7S，多个用分号")

    pl = sub.add_parser("led", help="把现场看到的灯态翻成人话")
    pl.add_argument("state", help="STOP-2HZ / STOP-ERROR-2HZ / RUN-STOP-ALT")

    pk = sub.add_parser("check", help="核对卡清单 CSV")
    pk.add_argument("file", help="存储卡使用表 CSV（用途、大小、路径）")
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

    if args.cmd == "led":
        key = LED_ALIAS.get(_up(args.state))
        if key is None:
            print(f"输入有问题：灯态「{args.state}」认不出——"
                  f"写 STOP-2HZ / STOP-ERROR-2HZ / RUN-STOP-ALT")
            return 3
        print(render_led(key))
        return 0

    if args.cmd == "calc":
        if not args.fw.strip():
            print("输入有问题：calc 至少给 --fw（V2 或 V3）——容量分档按固件走")
            return 3
        e = build_entry(1, args.no, args.fw, args.size, args.fs,
                        args.speed, args.job, args.folders)
        if e["fw"] is None:
            print(f"输入有问题：固件「{args.fw}」认不出——写 V2 或 V3")
            return 3
        if e["errs"]:
            print(f"输入有问题：{e['errs'][0]}")
            return 3
        if all(v is None for v in (e["size"], e["speed"])) and not e["fs"] \
                and not e["job_vals"] and not e["folders"]:
            print("输入有问题：至少给一项（--size / --fs / --speed / --job / --folders）")
            return 3
        findings, blind = judge([e])
        print(render_calc(e, findings, blind))
        hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
        if hard:
            return 1
        return 2 if blind else 0

    if args.cmd == "check":
        path = Path(args.file)
        entries, err = load_rows(path)
        if err:
            print(f"输入有问题：{err}")
            return 3
        findings, blind = judge(entries)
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
