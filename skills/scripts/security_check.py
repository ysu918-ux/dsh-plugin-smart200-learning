#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""security_check.py — 系统块「安全」核对（保护级别 / 密码强度 / 通信写入限制，离线）。

一句话：S7-200 SMART 的密码保护**只有四把锁**，而其中**第 4 级（不允许上传）
锁上之后自己都打不开**——「4 级 + CPU 里还有程序」时，既改不了级别、
也下不了新的系统块，**必须先删掉程序**。而删程序本身要密码。

钉五类事：

1. **密码强度是硬规定，不是建议**：长度 **10~63**，且必须**同时**含
   小写字母、大写字母、数字、特殊字符**四类**。少一类就不让设。
2. **四级的差别只在一处**：2 级（读取权限）与 3 级（最低权限）在
   **上传**上是「允许」与「有限制」之别；**4 级是「不允许」**——
   而且**即使密码已知**，4 级也照样挡上传（保护的是知识产权）。
3. **4 级有两个锁死陷阱**：① 有用户程序时**无法把级别改回去**；
   ② 有用户程序时**无法下载新的系统块**（要先删程序）。所以「先锁上再说」
   是不可逆的。
4. **通信写入限制只限制通信，不限制程序**：勾上以后，HMI / 上位 /
   编程软件只能写你圈出来的那段 V 区；**I、Q、AQ、M 一律禁止通信写入**。
   圈小了，HMI 写不进去——而且**不报错**，只是值不动。
5. **忘记密码没有解密方法**：官方原话「没有解密的方法」。只能清除
   （清程序 / 恢复出厂，见 `memcard_check.py` 的恢复出厂卡）。

它查这些（G 系列，共 11 条）：
  G0  ERROR  级别 / 密码长度 / 四类字符 / 要做的事 认不出
  G1  ERROR  密码不满足强度（长度不在 10~63，或四类字符不齐）
  G2  ERROR  级别 2/3/4 却没设密码（要求密码却不给密码）
  G3  ERROR  级别 4 且 CPU 里有程序（改不了级别、下不了新系统块）
  G4  ERROR  级别 4 且没有程序备份（传不上来，丢了就永久丢）
  G5  WARN   级别 4 但有备份（风险下降，仍要先删程序才能改级别）
  G6  ERROR  通信写入限制把要写的 V 区挡在外面
  G7  WARN   通信写入限制为 0 字节（等于全部禁止通信写入）
  G8  INFO   串口允许位与密码的组合（文本显示器能不能改模式）
  G9  ERROR  要做的事在该级别下「不允许」（不是「需要密码」，是禁止）
  G10 INFO   汇总（各级别允许/受限/不允许的条数、最危险的一条）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python security_check.py map
  python security_check.py codes
  python security_check.py demo
  python security_check.py perm --level 4 --op 上传
  python security_check.py pwd --len 12 --lower 是 --upper 是 --digit 是 --special 否
  python security_check.py check 安全设置.csv [--json]

安全设置 CSV 列（一行一台 CPU）：
  CPU,级别,密码长度,小写,大写,数字,特殊,有程序,有备份,通信限制,限制起始,限制字节,串口允许,要写起始,要写字节,要做的事

  级别      1 / 2 / 3 / 4，也认 完全权限 / 读取权限 / 最低权限 / 不允许上传
  密码长度  数字；**不设密码填 0**（本工具只要长度与四类标记，不要真密码）
  小写/大写/数字/特殊   密码里有没有这一类字符，填 是/否
  有程序    这个 CPU 里现在有没有用户程序
  有备份    有没有源工程或程序传输卡（4 级上传不了，备份是唯一退路）
  通信限制  是否勾了「限制」V 区通信写入
  限制起始  可写的 V 起始字节（例如 VW100 填 100）
  限制字节  可写范围长度（字节）；填 0 表示一个字节都不许写
  串口允许  是否勾了「串口」允许（文本显示器免密改模式）
  要写起始 / 要写字节   HMI 或上位要写的 V 地址（用来跟限制范围比）
  要做的事  分号分隔，见 `map` 里的十五项操作名

来源：四级名称与十五项操作的权限表、密码四类字符与 10~63 位、
4 级的两条锁死规则、通信写入限制的语义、串口允许位真值表、
「忘记密码没有解密的方法」，全部取自西门子官方《系统安全》页
（自动化系统 > PLC 和组件 > S7-200 SMART > 编程软件，2025-11-13 版）。
**本工具只做表查与区间比对，不连设备、不读 CPU、不要真密码。**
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

# ---------------------------------------------------------------- 权限表
LEVELS = {1: "完全权限", 2: "读取权限", 3: "最低权限", 4: "不允许上传"}

LEVEL_ALIAS = {
    "1": 1, "完全权限": 1, "完全": 1, "无密码": 1,
    "2": 2, "读取权限": 2, "读取": 2, "读权限": 2,
    "3": 3, "最低权限": 3, "最低": 3, "最小权限": 3,
    "4": 4, "不允许上传": 4, "禁止上传": 4, "不许上传": 4,
}

# 「允许」/「受限」（需要密码）/「不允许」（密码也进不去）
ALLOW, NEED, DENY = "允许", "受限", "不允许"

PERM = {
    "读写数据": {1: ALLOW, 2: ALLOW, 3: ALLOW, 4: ALLOW},
    "启停": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "读时钟": {1: ALLOW, 2: ALLOW, 3: ALLOW, 4: ALLOW},
    "写时钟": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "上传": {1: ALLOW, 2: ALLOW, 3: NEED, 4: DENY},
    "下载": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "复位出厂": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "删除块": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "复制到卡": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "强制": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "单次扫描": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "STOP写输出": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "复位扫描率": {1: ALLOW, 2: NEED, 3: NEED, 4: NEED},
    "程序状态": {1: ALLOW, 2: NEED, 3: NEED, 4: DENY},
    "项目比较": {1: ALLOW, 2: ALLOW, 3: NEED, 4: DENY},
}

OP_ALIAS = {
    "读写数据": "读写数据", "读写用户数据": "读写数据", "数据": "读写数据",
    "启停": "启停", "启动停止": "启停", "运行停止": "启停", "复位": "启停",
    "读时钟": "读时钟", "读日时钟": "读时钟", "读时间": "读时钟",
    "写时钟": "写时钟", "写日时钟": "写时钟", "写时间": "写时钟", "校时": "写时钟",
    "上传": "上传", "上载": "上传", "上传程序": "上传",
    "下载": "下载", "下装": "下载", "下载程序": "下载",
    "复位出厂": "复位出厂", "出厂": "复位出厂", "恢复出厂": "复位出厂",
    "删除块": "删除块", "删除程序": "删除块", "删块": "删除块",
    "复制到卡": "复制到卡", "拷贝到卡": "复制到卡", "做卡": "复制到卡",
    "强制": "强制", "强制值": "强制", "强制表": "强制",
    "单次扫描": "单次扫描", "多次扫描": "单次扫描", "扫描": "单次扫描",
    "STOP写输出": "STOP写输出", "写输出": "STOP写输出", "停止写输出": "STOP写输出",
    "复位扫描率": "复位扫描率", "扫描速率": "复位扫描率",
    "程序状态": "程序状态", "状态监控": "程序状态", "监控": "程序状态",
    "项目比较": "项目比较", "比较": "项目比较",
}

PWD_MIN, PWD_MAX = 10, 63
PWD_CLASSES = ("小写", "大写", "数字", "特殊")

BOUNDARY = [
    "四级名称、十五项操作的权限表、密码四类字符与 10~63 位、4 级的两条锁死"
    "规则、通信写入限制的语义、串口允许位真值表全部取自官方《系统安全》页"
    "（2025-11-13 版）；工具不连设备、不读 CPU、不试密码——"
    "判的是「你抄下来的这套设置自相矛盾吗、会不会把自己锁在外面」",
    "本工具不要真密码：只要长度与「四类字符有没有」四个标记。"
    "想测强度就用等长的样例密码，别把真密码存进 CSV 或命令行历史",
    "「受限」不等于「不允许」：受限是「输密码就能做」，不允许是「密码已知也"
    "做不了」。这两者混为一谈会把「2 级要密码上传」错判成「2 级不能上传」",
    "4 级的锁死是官方明文：「即使密码已知，4 级密码限制也对用户程序进行保护」"
    "「只有在 CPU 没有用户程序时才能更改权限级别」「存在有效用户程序时无法通过"
    "新的密码级别下载新的系统块」——所以「先锁上再说」不可逆",
    "通信写入限制只限制通信写入，不限制用户程序写入：勾上以后 HMI、上位、"
    "编程软件只能写你圈出来的那段 V 区，I / Q / AQ / M 一律禁止通信写入；"
    "圈小了 HMI 写不进去且不报错，只是值不动",
    "串口允许位的三种组合：有密码 + 勾选 → 文本显示器可免密改模式与写时钟；"
    "有密码 + 不勾 → 不行；无密码时勾不勾都行",
    "忘记密码没有解密方法（官方原话）：只能清除（清程序 / 恢复出厂），"
    "所以「密码有没有第二个人知道」本身就是一条风险项",
    "不替代软件：组态、下载、密码输入都在 Micro/WIN SMART 里做，"
    "本工具只做纸面核对",
]

CHECK_CODES = ["G0", "G1", "G2", "G3", "G4", "G5",
               "G6", "G7", "G8", "G9", "G10"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

HEADER = ("CPU,级别,密码长度,小写,大写,数字,特殊,有程序,有备份,通信限制,"
          "限制起始,限制字节,串口允许,要写起始,要写字节,要做的事")


# ---------------------------------------------------------------- 归一化
def _up(text: str | None) -> str:
    return str(text or "").strip().upper().replace(" ", "").replace("\u3000", "")


def norm_level(text: str | None) -> int | None:
    s = str(text or "").strip().replace(" ", "").replace("\u3000", "")
    if not s:
        return None
    if s in LEVEL_ALIAS:
        return LEVEL_ALIAS[s]
    s2 = s.replace("（", "(").replace("）", ")")
    s2 = re.sub(r"\(.*?\)", "", s2)
    return LEVEL_ALIAS.get(s2)


def parse_int(text: str | None, label: str, lo: int | None = None,
              hi: int | None = None) -> tuple[int | None, str | None]:
    s = str(text or "").strip().replace(" ", "")
    if not s:
        return None, None
    if not re.match(r"^\d+$", s):
        return None, f"{label}「{text}」认不出——这里要写非负整数"
    v = int(s)
    if lo is not None and v < lo:
        return None, f"{label}「{text}」小于 {lo}"
    if hi is not None and v > hi:
        return None, f"{label}「{text}」大于 {hi}"
    return v, None


def parse_bool(text: str | None) -> tuple[bool | None, str | None]:
    s = _up(text)
    if not s:
        return None, None
    if s in ("是", "Y", "YES", "1", "TRUE", "T", "有", "√", "开"):
        return True, None
    if s in ("否", "N", "NO", "0", "FALSE", "F", "无", "×", "-", "关"):
        return False, None
    return None, (f"「{text}」认不出——填 是 / 否 / 开 / 关 / √ / × 都认，"
                    "空着表示没填（进盲区，不当成否）")


def parse_ops(text: str | None) -> tuple[list[str], list[str]]:
    raw = str(text or "").strip()
    if not raw:
        return [], []
    good, bad = [], []
    for p in re.split(r"[;+＋、,，/]", raw):
        v = p.strip()
        if not v:
            continue
        key = OP_ALIAS.get(v.replace(" ", ""))
        if key is None:
            bad.append(v)
        elif key not in good:
            good.append(key)
    return good, bad


# ---------------------------------------------------------------- 核算
def build_entry(line: int, cpu: str, level_txt: str, pwd_len_txt: str,
                lower_txt: str, upper_txt: str, digit_txt: str,
                special_txt: str, prog_txt: str, backup_txt: str,
                limit_txt: str, lim_start_txt: str, lim_len_txt: str,
                serial_txt: str, wr_start_txt: str, wr_len_txt: str,
                ops_txt: str) -> dict:
    errs: list[str] = []

    level = norm_level(level_txt)
    if level is None and str(level_txt or "").strip():
        errs.append(f"级别「{level_txt}」认不出——写 1/2/3/4 或 完全权限 / 读取权限 / "
                    f"最低权限 / 不允许上传")

    pwd_len, e = parse_int(pwd_len_txt, "密码长度", 0)
    if e:
        errs.append(e)

    cls: dict[str, bool | None] = {}
    for name, txt in (("小写", lower_txt), ("大写", upper_txt),
                      ("数字", digit_txt), ("特殊", special_txt)):
        v, e = parse_bool(txt)
        if e:
            errs.append(f"{name}：{e}")
        cls[name] = v

    prog, e = parse_bool(prog_txt)
    if e:
        errs.append(f"有程序：{e}")
    backup, e = parse_bool(backup_txt)
    if e:
        errs.append(f"有备份：{e}")
    limit, e = parse_bool(limit_txt)
    if e:
        errs.append(f"通信限制：{e}")
    serial, e = parse_bool(serial_txt)
    if e:
        errs.append(f"串口允许：{e}")

    lim_start, e = parse_int(lim_start_txt, "限制起始", 0)
    if e:
        errs.append(e)
    lim_len, e = parse_int(lim_len_txt, "限制字节", 0)
    if e:
        errs.append(e)
    wr_start, e = parse_int(wr_start_txt, "要写起始", 0)
    if e:
        errs.append(e)
    wr_len, e = parse_int(wr_len_txt, "要写字节", 1)
    if e:
        errs.append(e)

    ops, bad_ops = parse_ops(ops_txt)
    for b in bad_ops:
        errs.append(f"要做的事「{b}」认不出——见 map 里的十五项操作名")

    return {
        "line": line, "cpu": str(cpu or "").strip() or f"第{line}行",
        "level": level, "pwd_len": pwd_len, "cls": cls,
        "prog": prog, "backup": backup, "limit": limit,
        "lim_start": lim_start, "lim_len": lim_len, "serial": serial,
        "wr_start": wr_start, "wr_len": wr_len,
        "ops": ops, "errs": errs,
    }


def pwd_problems(e: dict) -> list[str]:
    """返回密码强度问题列表（空 = 合格）。"""
    out = []
    n = e["pwd_len"]
    if n is None:
        return out
    if n == 0:
        return out
    if n < PWD_MIN:
        out.append(f"长度 {n} 不够（要求 {PWD_MIN}~{PWD_MAX}）")
    if n > PWD_MAX:
        out.append(f"长度 {n} 太长（要求 {PWD_MIN}~{PWD_MAX}）")
    # 只判明确填了「否」的那几类；没填的当未知，不拿缺失当证据
    miss = [c for c in PWD_CLASSES if e["cls"].get(c) is False]
    if miss:
        out.append(f"缺{'、'.join(miss)}字符")
    return out


def pwd_unknown(e: dict) -> list[str]:
    """四类字符里没填的那几项。"""
    return [c for c in PWD_CLASSES if e["cls"].get(c) is None]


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
        tag = f"第 {e['line']} 行「{e['cpu']}」"

        for msg in e["errs"]:
            add("G0", "ERROR", f"{tag}：{msg}", "")

        lv = e["level"]
        if lv is None:
            if not any("级别" in m for m in e["errs"]):
                add("G0", "ERROR",
                    f"{tag}：没填级别",
                    "四级是 1 完全权限 / 2 读取权限 / 3 最低权限 / 4 不允许上传；"
                    "**默认是 1 级**，没设过密码就是 1 级")
            continue

        meta_lv = LEVELS[lv]
        n = e["pwd_len"]

        # ---- G1 密码强度
        probs = pwd_problems(e)
        if probs:
            add("G1", "ERROR",
                f"{tag}：密码不满足强度要求（{'；'.join(probs)}）",
                f"官方要求：**必须同时含小写字母、大写字母、数字、特殊字符四类**，"
                f"长度 **{PWD_MIN}~{PWD_MAX}** 个字符。少一类软件就不让设——"
                f"这不是建议，是硬规定。长度够但缺类是最常见的错")

        unk = pwd_unknown(e)
        if n and n > 0 and unk and not probs:
            blind.append(f"{tag}：密码四类字符有 {len(unk)} 项没填"
                         f"（{'、'.join(unk)}）——判不了强度是否达标")

        # ---- G2 级别 ≥2 却没密码
        if lv >= 2 and n == 0:
            add("G2", "ERROR",
                f"{tag}：级别是 {lv} 级（{meta_lv}），但密码长度填 0",
                "2/3/4 级都要「已下载 CPU 密码」才生效：官方写「如果已组态比完全权限"
                "（1 级）级别更高的访问权限并下载 CPU 密码，则 CPU 要求输入密码」。"
                "**没密码就是 1 级**——你以为锁上了，其实没锁")

        # ---- G3/G4/G5 4 级的锁死
        if lv == 4:
            if e["prog"] is True:
                add("G3", "ERROR",
                    f"{tag}：4 级（不允许上传）且 CPU 里还有用户程序",
                    "官方两条明文：**「只有在 CPU 没有用户程序时才能更改权限级别」**、"
                    "**「存在有效用户程序时无法通过新的密码级别下载新的系统块」**。"
                    "所以现在既改不回低级别、也下不了新系统块——"
                    "**必须先删掉用户程序**，而删程序要密码（受限）。"
                    "「先锁上再说」在这一级是不可逆的")
                if e["backup"] is False:
                    add("G4", "ERROR",
                        f"{tag}：4 级 + 有程序 + 没有程序备份",
                        "4 级**上传是「不允许」，密码已知也传不上来**（保护的是知识产权）。"
                        "所以源工程或程序传输卡是**唯一退路**——都没有的话，"
                        "这台 CPU 里的程序只存在于它自己里面，换 CPU、"
                        "或者哪天要删程序改级别，程序就永久没了")
                elif e["backup"] is True:
                    add("G5", "WARN",
                        f"{tag}：4 级但有程序备份（风险下降，仍要先删程序）",
                        "有备份意味着「程序丢了还能重下」，但**改级别这件事仍然要求"
                        "先删掉用户程序**——备份救不了这一步。要改级别，"
                        "准备好：删程序（要密码）→ 改级别 → 重新下载")
            elif e["prog"] is False:
                if e["backup"] is False:
                    add("G4", "WARN",
                        f"{tag}：4 级但 CPU 里没有程序、也没有备份",
                        "现在没有程序，所以改级别不受限；但如果之后要下载程序，"
                        "**先想清楚还要不要能上传**——4 级一锁，程序就只能靠备份带走了")

        # ---- G6/G7 通信写入限制
        if e["limit"] is True:
            lo = e["lim_start"]
            ln = e["lim_len"]
            if ln is not None and ln == 0:
                add("G7", "WARN",
                    f"{tag}：通信写入限制为 0 字节",
                    "官方写「此区域可小到没有字节」——0 字节就是**一个字节都不许通信写**，"
                    "等于把 HMI、上位、编程软件的写操作全关掉（I/Q/AQ/M 本来就禁）。"
                    "如果本意是「先关掉这个功能」，应该取消勾选，而不是填 0")
            if lo is not None and ln is not None and ln > 0:
                hi = lo + ln
                ws, wl = e["wr_start"], e["wr_len"]
                if ws is not None and wl is not None:
                    if ws < lo or ws + wl > hi:
                        add("G6", "ERROR",
                            f"{tag}：要写 V{ws}~V{ws + wl - 1}，"
                            f"但可写范围只有 V{lo}~V{hi - 1}",
                            "**通信写入限制只限制通信写入**（HMI、上位、编程软件），"
                            "不限制用户程序写入——所以程序里写同一个地址是好的，"
                            "**HMI 上却写不进去，而且不报错，只是值不动**。"
                            "用 PID 向导、PID 控制面板、运动控制向导或运动控制面板时，"
                            "它们占的 V 区也必须在可写范围内")
        elif e["limit"] is False and e["wr_start"] is not None:
            pass  # 没开限制时全部可写，不用判

        # ---- G8 串口允许位
        if e["serial"] is not None:
            if n and n > 0:
                if e["serial"] is True:
                    add("G8", "INFO",
                        f"{tag}：有密码 + 勾了串口允许",
                        "文本显示器（TD）**不用输密码**就能通过内置 RS485 或 "
                        "RS485/RS232 信号板改 CPU 模式（go-to-RUN / go-to-STOP）"
                        "和写时钟。这是官方给的操作便利，也是**一条绕过密码的口子**——"
                        "现场如果不需要 TD 改模式，别勾")
                else:
                    add("G8", "INFO",
                        f"{tag}：有密码 + 没勾串口允许",
                        "文本显示器改不了模式、也写不了时钟，要改只能用编程软件输密码。"
                        "这是更严的配置，代价是现场少了一条应急手段")
            else:
                add("G8", "INFO",
                    f"{tag}：没设密码，串口允许位勾不勾都一样",
                    "官方明文：**如果 CPU 不受密码保护，无论是否选中复选框，"
                    "都可使用文本显示器更改工作模式和进行 TOD 写入**")

        # ---- G9 要做的事在该级别下不允许
        for op in e["ops"]:
            perm = PERM[op][lv]
            if perm == DENY:
                add("G9", "ERROR",
                    f"{tag}：{lv} 级下「{op}」是**不允许**（不是需要密码）",
                    f"官方权限表里这一格写的是「不允许」——**密码已知也做不了**。"
                    f"要做这件事只能把级别降下来，而 4 级降级别又要求先删程序"
                    f"（见 G3）。「受限」才是「输密码可以做」")
        if not e["ops"] and e["level"] is not None:
            blind.append(f"{tag}：没填「要做的事」——判不了 G9"
                         f"（这一列决定「你这套级别够不够用」）")

    cur["line"] = None

    # ---- G10 汇总
    if entries:
        rows = []
        for e in entries:
            lv = e["level"]
            name = f"{lv} 级 {LEVELS[lv]}" if lv in LEVELS else "认不出"
            if lv in LEVELS:
                cnt = {ALLOW: 0, NEED: 0, DENY: 0}
                for op in PERM:
                    cnt[PERM[op][lv]] += 1
                perm_txt = (f"允许 {cnt[ALLOW]} / 受限 {cnt[NEED]} / "
                            f"不允许 {cnt[DENY]}")
            else:
                perm_txt = "—"
            codes_here = by_line.get(e["line"], [])
            ne = sum(1 for c, s in codes_here if s == "ERROR")
            nw = sum(1 for c, s in codes_here if s == "WARN")
            state = ("干净" if not ne and not nw
                     else (f"ERROR {ne} 条" if ne else f"WARN {nw} 条")
                     + (f" / WARN {nw} 条" if ne and nw else ""))
            rows.append(f"{e['cpu']} → {name}（{perm_txt}；{state}）")
        add("G10", "INFO",
            f"共 {len(entries)} 台：级别分布 " + "、".join(
                f"{lv} 级 {sum(1 for e in entries if e['level'] == lv)} 台"
                for lv in (1, 2, 3, 4)),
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
    if "级别" not in head:
        return [], "表头要有「级别」列（其余列可选）"
    idx = {n: i for i, n in enumerate(head)}

    out: list[dict] = []
    for n, r in enumerate(rows[1:], start=2):
        out.append(build_entry(
            n, _cell(r, idx, "CPU"), _cell(r, idx, "级别"),
            _cell(r, idx, "密码长度"), _cell(r, idx, "小写"),
            _cell(r, idx, "大写"), _cell(r, idx, "数字"),
            _cell(r, idx, "特殊"), _cell(r, idx, "有程序"),
            _cell(r, idx, "有备份"), _cell(r, idx, "通信限制"),
            _cell(r, idx, "限制起始"), _cell(r, idx, "限制字节"),
            _cell(r, idx, "串口允许"), _cell(r, idx, "要写起始"),
            _cell(r, idx, "要写字节"), _cell(r, idx, "要做的事")))
    return out, None


# ---------------------------------------------------------------- 渲染
def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _w(s))
    return (" " * gap + s) if right else (s + " " * gap)


def _emit(L: list[str], f: dict) -> None:
    L.append(f"  {f['code']:4s} {f['severity']:5s} {f['msg']}")
    hint = f.get("hint") or ""
    for i, ln in enumerate(hint.splitlines()):
        L.append(("        → " if i == 0 else "          ") + ln)


def render_map() -> str:
    L = ["系统块「安全」速查（离线）", "=" * 56, ""]

    L += ["一、四级权限（名字与官方一致）"]
    for lv, name in LEVELS.items():
        L.append(f"  {lv} 级  {name}")
    L.append("    默认是 1 级；**没下载密码就是 1 级**（设了级别不等于锁上了）")

    L += ["", "二、密码强度（硬规定）"]
    L.append(f"  长度 {PWD_MIN}~{PWD_MAX} 个字符，且必须**同时**含：")
    L.append("    小写字母、大写字母、数字、特殊字符——四类缺一不可")

    L += ["", "三、十五项操作 × 四级（允许 / 受限=需密码 / 不允许）"]
    L.append(f"  {_pad('操作', 14)}{_pad('1 级', 8)}{_pad('2 级', 8)}"
             f"{_pad('3 级', 8)}{_pad('4 级', 8)}")
    for op, row in PERM.items():
        cells = "".join(_pad(row[lv], 8) for lv in (1, 2, 3, 4))
        L.append(f"  {_pad(op, 14)}{cells}")
    L.append("    **「受限」= 输密码可以做；「不允许」= 密码已知也做不了**")

    L += ["", "四、4 级的两个锁死（官方明文）"]
    L.append("  ① 只有在 CPU **没有用户程序**时才能更改权限级别")
    L.append("  ② 存在有效用户程序时**无法下载新的系统块**")
    L.append("  → 所以「先锁上再说」不可逆：要先删程序，而删程序要密码")

    L += ["", "五、通信写入限制"]
    L.append("  勾上后只允许通信写你圈出的那段 V 区；**I / Q / AQ / M 一律禁止通信写入**")
    L.append("  只限制通信写入，**不限制用户程序写入**；圈小了 HMI 写不进去且不报错")
    L.append("  用 PID 向导 / PID 面板 / 运动向导 / 运动面板时，它们占的 V 区也要在范围内")

    L += ["", "六、串口允许位"]
    L.append("  有密码 + 勾选 → 文本显示器免密改模式、写时钟")
    L.append("  有密码 + 不勾 → 不行；**无密码 → 勾不勾都行**")

    L += ["", "七、忘记密码"]
    L.append("  官方原话：**没有解密的方法**。只能清除（清程序 / 恢复出厂）")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [ln.rstrip().replace("**", "") for ln in L]
    return "\n".join(ln.rstrip() for ln in L)


def render_codes() -> str:
    L = ["security_check.py — 系统块「安全」核对", "",
         "检查码（G 系列，共 11 条）："]
    for code, sev, msg in (
        ("G0", "ERROR", "级别 / 密码长度 / 四类字符 / 要做的事 认不出"),
        ("G1", "ERROR", "密码不满足强度（长度 10~63、四类字符齐）"),
        ("G2", "ERROR", "级别 2/3/4 却没设密码"),
        ("G3", "ERROR", "级别 4 且 CPU 里有程序（改不了级别、下不了新系统块）"),
        ("G4", "ERROR", "级别 4 且没有程序备份"),
        ("G5", "WARN", "级别 4 但有备份"),
        ("G6", "ERROR", "通信写入限制把要写的 V 区挡在外面"),
        ("G7", "WARN", "通信写入限制为 0 字节"),
        ("G8", "INFO", "串口允许位与密码的组合"),
        ("G9", "ERROR", "要做的事在该级别下不允许"),
        ("G10", "INFO", "汇总（各级别允许/受限/不允许条数）"),
    ):
        L.append(f"  {code:4s} {sev:5s} {msg}")
    L += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 有盲区 / 3 输入错", "",
          "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_perm(lv: int, op: str) -> str:
    perm = PERM[op][lv]
    L = ["单条权限判定", "=" * 56, ""]
    L.append(f"  操作  {op}")
    L.append(f"  级别  {lv} 级 {LEVELS[lv]}")
    L.append(f"  结论  {perm}")
    L.append("")
    if perm == ALLOW:
        L.append("  不需要密码，直接做。")
    elif perm == NEED:
        L.append("  **需要输入密码**才能做——这就是「受限」的意思。")
        L.append("  密码对了就能做，不是禁止。")
    else:
        L.append("  **密码已知也做不了**。要把级别降下来才能做，")
        L.append("  而 4 级降级别又要求先删掉用户程序（见 G3）。")
    L += ["", "  同一操作在四级下的对照："]
    for l in (1, 2, 3, 4):
        L.append(f"    {l} 级 {LEVELS[l]}：{PERM[op][l]}")
    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_pwd(e: dict) -> str:
    L = ["密码强度判定", "=" * 56, ""]
    n = e["pwd_len"]
    L.append("  " + _pad("长度", 10) + (f"{n}" if n is not None else "（没填）"))
    for c in PWD_CLASSES:
        v = e["cls"].get(c)
        L.append("  " + _pad(f"含{c}", 10)
                 + ("是" if v else ("否" if v is False else "（没填）")))
    L.append("")
    probs = pwd_problems(e)
    if n == 0:
        L.append("  长度 0 = 不设密码。**级别 1 可以，级别 2/3/4 不行**。")
    elif not probs:
        L.append("  满足官方要求（长度 10~63，四类字符齐）。")
    else:
        for p in probs:
            L.append(f"  · {p}")
        L.append("")
        L.append("  官方要求四类**同时**具备：小写、大写、数字、特殊字符。")
    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_calc(e: dict, findings: list[dict], blind: list[str]) -> str:
    L = ["系统块安全判定（单台）", "=" * 56, ""]
    lv = e["level"]
    L.append("  " + _pad("CPU", 10) + e["cpu"])
    L.append("  " + _pad("级别", 10)
             + (f"{lv} 级 {LEVELS[lv]}" if lv in LEVELS else "（认不出）"))
    if e["pwd_len"] is not None:
        L.append("  " + _pad("密码长度", 10) + str(e["pwd_len"]))
    if e["prog"] is not None:
        L.append("  " + _pad("有程序", 10) + ("是" if e["prog"] else "否"))
    if e["backup"] is not None:
        L.append("  " + _pad("有备份", 10) + ("是" if e["backup"] else "否"))
    if e["limit"] is not None:
        rng = ""
        if e["limit"] and e["lim_start"] is not None and e["lim_len"] is not None:
            rng = (f"  V{e['lim_start']}~V{e['lim_start'] + e['lim_len'] - 1}"
                   if e["lim_len"] else "  0 字节")
        L.append("  " + _pad("通信限制", 10)
                 + ("是" if e["limit"] else "否") + rng)
    if e["ops"]:
        L.append("  " + _pad("要做的事", 10) + "、".join(e["ops"]))
    L.append("")

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings
            if f["severity"] == "INFO" and f["code"] != "G10"]
    if not hard:
        L.append("  这套设置没查出问题。")
    else:
        for f in sorted(hard, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                             int(x["code"][1:]))):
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
    L += ["", "  权限表看 map；单条判定用 perm 子命令；密码强度用 pwd 子命令。"]
    return "\n".join(L)


def render(entries: list[dict], findings: list[dict], blind: list[str]) -> str:
    L = ["系统块「安全」核对", "=" * 56, ""]

    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    info = [f for f in findings if f["severity"] == "INFO"]
    hard.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]], int(x["code"][1:])))

    if not hard:
        L.append("  这套设置没查出问题。")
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


_DEMO_ROWS = [
    # CPU, 级别, 密码长度, 小写, 大写, 数字, 特殊, 有程序, 有备份,
    # 通信限制, 限制起始, 限制字节, 串口允许, 要写起始, 要写字节, 要做的事
    ("S1", "1", "0", "否", "否", "否", "否", "是", "否", "否",
     "", "", "", "", "", "上传"),
    ("S2", "2", "8", "是", "是", "是", "否", "是", "是", "否",
     "", "", "是", "", "", "下载"),
    ("S3", "3", "12", "是", "是", "是", "是", "是", "是", "否",
     "", "", "否", "", "", "上传"),
    ("S4", "4", "12", "是", "是", "是", "是", "是", "否", "否",
     "", "", "否", "", "", "上传;程序状态"),
    ("S5", "4", "12", "是", "是", "是", "是", "是", "是", "否",
     "", "", "是", "", "", "上传"),
    ("S6", "4", "12", "是", "是", "是", "是", "是", "是", "是",
     "100", "20", "否", "300", "2", "上传"),
    ("S7", "3", "12", "是", "是", "是", "是", "是", "是", "是",
     "100", "0", "是", "", "", "上传"),
    ("S8", "2", "12", "是", "是", "是", "是", "是", "是", "否",
     "", "", "否", "", "", "项目比较"),
    ("S9", "5", "12", "是", "是", "是", "是", "是", "是", "否",
     "", "", "", "", "", ""),
    ("S10", "3", "0", "否", "否", "否", "否", "是", "是", "否",
     "", "", "是", "", "", "上传"),
]
assert all(len(r) == 16 for r in _DEMO_ROWS), [len(r) for r in _DEMO_ROWS]
DEMO = HEADER + "\n" + "\n".join(",".join(r) for r in _DEMO_ROWS) + "\n"



# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(
        prog="security_check.py",
        description="S7-200 SMART 系统块「安全」核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：四级、密码强度、十五项操作权限表、锁死规则")
    sub.add_parser("codes", help="检查码说明")
    sub.add_parser("demo", help="输出一份故意留错的安全设置 CSV")

    pp = sub.add_parser("perm", help="单条权限判定")
    pp.add_argument("--level", required=True, help="1/2/3/4")
    pp.add_argument("--op", required=True, help="操作名，见 map")

    pw = sub.add_parser("pwd", help="密码强度判定")
    pw.add_argument("--len", default="", help="密码长度")
    pw.add_argument("--lower", default="", help="含小写：是/否")
    pw.add_argument("--upper", default="", help="含大写：是/否")
    pw.add_argument("--digit", default="", help="含数字：是/否")
    pw.add_argument("--special", default="", help="含特殊字符：是/否")

    pc = sub.add_parser("calc", help="单台 CPU 快速判定")
    pc.add_argument("--cpu", default="CPU1", help="名字，用于显示")
    pc.add_argument("--level", default="", help="1/2/3/4")
    pc.add_argument("--pwd-len", default="", help="密码长度；不设密码填 0")
    pc.add_argument("--lower", default="", help="含小写：是/否")
    pc.add_argument("--upper", default="", help="含大写：是/否")
    pc.add_argument("--digit", default="", help="含数字：是/否")
    pc.add_argument("--special", default="", help="含特殊字符：是/否")
    pc.add_argument("--prog", default="", help="有程序：是/否")
    pc.add_argument("--backup", default="", help="有备份：是/否")
    pc.add_argument("--limit", default="", help="通信限制：是/否")
    pc.add_argument("--lim-start", default="", help="可写 V 起始字节")
    pc.add_argument("--lim-len", default="", help="可写字节数")
    pc.add_argument("--serial", default="", help="串口允许：是/否")
    pc.add_argument("--wr-start", default="", help="要写 V 起始字节")
    pc.add_argument("--wr-len", default="", help="要写字节数")
    pc.add_argument("--ops", default="", help="要做的事，分号分隔")

    pk = sub.add_parser("check", help="核对安全设置 CSV")
    pk.add_argument("file", help="安全组态表 CSV（对象、权限、密码级别）")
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

    if args.cmd == "perm":
        lv = norm_level(args.level)
        if lv is None:
            print(f"输入有问题：级别「{args.level}」认不出——写 1/2/3/4")
            return 3
        op = OP_ALIAS.get(str(args.op).strip().replace(" ", ""))
        if op is None:
            print(f"输入有问题：操作「{args.op}」认不出——见 map 里的十五项")
            return 3
        print(render_perm(lv, op))
        return 0

    if args.cmd == "pwd":
        e = build_entry(1, "PWD", "1", args.len, args.lower, args.upper,
                        args.digit, args.special, "", "", "", "", "",
                        "", "", "", "")
        if e["errs"]:
            print(f"输入有问题：{e['errs'][0]}")
            return 3
        if e["pwd_len"] is None:
            print("输入有问题：至少给 --len（密码长度；不设密码填 0）")
            return 3
        print(render_pwd(e))
        return 0

    if args.cmd == "calc":
        if not args.level.strip():
            print("输入有问题：calc 至少给 --level（1/2/3/4）")
            return 3
        e = build_entry(1, args.cpu, args.level, args.pwd_len, args.lower,
                        args.upper, args.digit, args.special, args.prog,
                        args.backup, args.limit, args.lim_start, args.lim_len,
                        args.serial, args.wr_start, args.wr_len, args.ops)
        if e["level"] is None:
            print(f"输入有问题：级别「{args.level}」认不出——写 1/2/3/4")
            return 3
        if e["errs"]:
            print(f"输入有问题：{e['errs'][0]}")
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
