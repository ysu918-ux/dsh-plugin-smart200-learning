#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vspace_check.py — S7-200 SMART 的 V 区占用总账与保持区规则核对（离线）。

一句话：包内已经有好几个工具各查一半——`modbus_map.py` 查「库区 vs 保持寄存器区」、
`datalog_check.py` 查「向导区 vs 库区」、`pid_check.py` 查「向导区 vs 程序变量」——
但**没有任何工具把它们合起来算一张总账**：谁的段压了谁、加起来还剩多少、
保持区有没有超该版本的上限。这一版补的就是这张总账。

钉六类事：

1. **V 区大小按「型号 × 固件」两个维度，不是按型号一个维度**。官方保持范围表
   逐代列了 V 的地址范围：**V2.7 及以下是 8/12/16/20 KB，V2.8 起整体放大一档成
   12/16/20/24 KB，V3.0 是 80 KB（SR40/ST40）与 100 KB（SR60/ST60）**。
   照老手册记「SR40 是 16KB」，在 V2.8 上会白留 4KB、在 V3.0 上会白留 60KB。
2. **保持区上限按固件分三档**：V2.7 及以下 **10 KB**、V2.8 **12 KB**、
   V3.0 **40 KB**。而且这个上限**可能大于 V 区本身**（V2.7 的 SR20 只有 8KB V 区
   却给了 10KB 额度），实际可用要取两者的小值。
3. **默认一个保持区都没有**。官方原话：「默认情况下，CPU 中并未定义保持区域」。
   所以「我什么都没设，断电后 VW100 应该还在吧」是错的。
4. **保持不靠超级电容**。官方：「所有类型的 CPU，只要是在系统块里设置了数据保持
   的数据，断电后数据都会永久保存（不依靠于超级电容）」；超级电容只管实时钟。
5. **上电顺序是先清零、再填初值、最后盖保持值**。官方原话：「CPU 先将 V、M、C 和
   T 存储器清零，将所有初始值都从数据块复制到 V 存储器，然后将保存的保持值从
   永久存储器复制到 RAM」——所以「数据块初值没生效」通常是保持值盖了它。
6. **库存储区与保持寄存器区不能重叠**（官方明确），而且库区本身也要算进 V 区账里。

它查这些（V 系列，共 13 条）：
  V0  ERROR  行认不出（起始地址或长度解析失败）
  V1  ERROR  CPU 型号认不出
  V2  ERROR  段超出 V 区范围（起始+长度 > V 区大小）
  V3  ERROR  两段重叠（给出重叠区间与字节数）
  V4  ERROR  保持区合计超过该代上限（10/12/40 KB）
  V5  WARN   保持区为空（官方默认就是一个都没定义）
  V6  ERROR  库存储区与保持寄存器区重叠（官方明确禁止）
  V7  WARN   库存储区与其它段重叠
  V8  ERROR  段起始是奇数字节（按字/双字访问会错位）
  V9  WARN   填的 V 区总大小与该型号该代不符
  V10 ERROR  段长度 ≤ 0
  V11 INFO   V 区地图与余量（不影响退出码）
  V12 WARN   保持区把库存储区包进去了（白占保持额度）

固件版本写错属于**输入错误**，直接退 3 并列出可填值，不占检查码——写错了就该
重填，不该混在「发现的问题」里跟地址账并列。

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/ 3 输入错

用法：
  python vspace_check.py map
  python vspace_check.py demo
  python vspace_check.py calc --cpu SR40 --fw V2.8
  python vspace_check.py check 占用表.csv --cpu SR40 --fw V2.8 \\
         [--v-size 20KB] [--hold-limit 12KB] [--hold-other 0] [--json]

占用表 CSV 列：名称,起始,长度,保持,说明
  起始 可写 VB1000 / VW1000 / VD1000 / 1000（统一换算成字节偏移）
  长度 一律是**字节数**；保持 填 是/否

来源：西门子下载中心《数据保持设置》（2025-11-13，含 V2.7 / V2.8 / V3.0 三张
存储器保持范围表与「默认未定义保持区域」原文）+《S7-200 SMART 系统手册》
+ 官方找答案《V 寄存器有什么特点，有多少数量》（2019-08-21，专家已阅）。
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
# V 区字节数：按 (代, 型号)。取自官方《数据保持设置》三张表的 V 行地址范围。
# 注意 V2.7 表里 SR30 写的是 VB0-VB12281（应为 12287），属页面笔误，按 12288 算。
V_BYTES = {
    "V2.7": {"SR20": 8192, "ST20": 8192, "SR30": 12288, "ST30": 12288,
             "SR40": 16384, "ST40": 16384, "SR60": 20480, "ST60": 20480},
    "V2.8": {"SR20": 12288, "ST20": 12288, "SR30": 16384, "ST30": 16384,
             "SR40": 20480, "ST40": 20480, "SR60": 24576, "ST60": 24576},
    "V3.0": {"SR40": 81920, "ST40": 81920, "SR60": 102400, "ST60": 102400},
}

# 保持区总上限（字节）：官方「V2.7 及以下最大 10K、V2.8 最大 12K、V3.0 最大 40K」
HOLD_LIMIT = {"V2.7": 10 * 1024, "V2.8": 12 * 1024, "V3.0": 40 * 1024}

# 保持范围表里 T / C / M 的合法范围（只用于提示，不做地址算术）
HOLD_RANGES = {
    "V2.7": {"T": "T0-T31、T64-T95", "C": "C0-C255", "M": "MB0-MB31"},
    "V2.8": {"T": "T0-T31、T64-T95", "C": "C0-C255", "M": "MB0-MB31"},
    "V3.0": {"T": "T0-T31、T64-T95、T256-T261、T268-T291、T316-T413",
             "C": "C0-C511", "M": "MB0-MB63"},
}

# 库存储区的两个字节数（v5.40.0 起就有的数字，这里复用）
LIB_BYTES = {"master": 286, "slave": 781}

BOUNDARY = [
    "算的是地址账：只看你给的这张占用表里各段有没有压在一起、有没有越界，"
    "不判断那些变量是否真被程序用到",
    "占用表离线读不到：`.smart` 的 zlib 明文里没有「各段从哪开始、多长」这一层，"
    "表必须由人从符号表、向导与系统块抄过来",
    "保持范围本身离线也读不到：系统块那一段没有可解析的字段，"
    "「保持」列必须由人从系统块抄过来，工具不猜",
    "库存储区只按你标的那段算；库到底占多少由库决定（主站 286、从站 781）",
    "V 区大小按官方三张表取值；V3.0 只列了 ST/SR40 与 ST/SR60，"
    "其它型号在 V3.0 上是否还存在未确认",
    "官方 V2.7 表里 SR30 那格写的是 `VB0-VB12281`（按 12 KB 应是 `VB0-VB12287`），"
    "属页面笔误；本工具按 12288 字节算",
]

CHECK_CODES = ["V0", "V1", "V2", "V3", "V4", "V5", "V6",
               "V7", "V8", "V9", "V10", "V11", "V12"]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 段名里出现这些词就当作「库存储区」/「保持寄存器区」——用来做 V6 那对硬冲突
RE_LIB = re.compile(r"库|library", re.I)
RE_HOLD_REG = re.compile(r"保持寄存器|hold", re.I)


# ---------------------------------------------------------------- 归一化
def norm_cpu(text: str | None) -> str | None:
    if not text:
        return None
    s = str(text).upper().replace(" ", "").replace("-", "").replace("_", "")
    return s.replace("CPU", "") or None


def norm_fw(text: str | None) -> str | None:
    """'V2.7' / '2.7' / 'V2.8' / 'V3' / '3.0' → 'V2.7' / 'V2.8' / 'V3.0'。

    只认三档：V2.7 及以下、V2.8、V3.0——因为官方表就是按这三档给的。
    """
    if text is None:
        return None
    s = str(text).upper().replace(" ", "").lstrip("V")
    m = re.match(r"^(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    if major == 1:
        return "V2.7"          # V1.0 的 V 区没有独立官方表，按最低一档算
    if major == 2:
        return "V2.8" if minor >= 8 else "V2.7"
    if major == 3:
        return "V3.0"
    return None                # V9 之类是笔误，不能当成 V3.0


def parse_addr(text: str | None) -> int | None:
    """'VB1000' / 'VW1000' / 'VD1000' / '1000' / 'V1000' → 字节偏移。

    VW 与 VD 换算成字节偏移（VW1000 → 2000、VD1000 → 4000），
    因为整张表按字节记长度。
    """
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "")
    if not s:
        return None
    m = re.match(r"^V([BWD])?(\d+)$", s)
    if m:
        kind, num = m.group(1), int(m.group(2))
        if kind == "W":
            return num * 2
        if kind == "D":
            return num * 4
        return num
    if re.match(r"^\d+$", s):
        return int(s)
    return None


def parse_bytes(text) -> int | None:
    """'12KB' / '12288' / '12K' → 字节数。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "")
    if not s:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)(KB|K|B)?$", s)
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2) or "B"
    if unit in ("KB", "K"):
        v *= 1024
    return int(round(v))


def parse_bool(text) -> bool | None:
    """保持列：是/否/true/false/y/n/1/0。空 → None（表示没提）。"""
    if text is None:
        return None
    s = str(text).strip().lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "true", "1", "√", "有", "开", "t"):
        return True
    if s in ("否", "n", "no", "false", "0", "×", "无", "关", "-", "f"):
        return False
    return None


def fmt_b(v) -> str:
    if v is None:
        return "—"
    if v >= 1024:
        return f"{v / 1024:.2f} KB".replace(".00 ", " ")
    return f"{v} B"


def v_size(cpu: str | None, fw: str | None) -> int | None:
    if not cpu or not fw:
        return None
    return V_BYTES.get(fw, {}).get(cpu)


def hold_limit(fw: str | None) -> int | None:
    if not fw:
        return None
    return HOLD_LIMIT.get(fw)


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
        name = pick(row, "名称", "段名", "name")
        start_raw = pick(row, "起始", "起始地址", "start")
        len_raw = pick(row, "长度", "字节", "len")
        if not name and not start_raw and not len_raw:
            continue
        out.append({
            "line": i,
            "name": name or f"第 {i} 行",
            "start_raw": start_raw,
            "start": parse_addr(start_raw),
            "len_raw": len_raw,
            "length": parse_bytes(len_raw),
            "hold": parse_bool(pick(row, "保持", "保持区", "hold")),
            "note": pick(row, "说明", "备注", "note"),
        })
    if not out:
        return [], "占用表里没有一行填了名称、起始或长度"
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
    v_total = cfg.get("v_size")
    h_limit = cfg.get("hold_limit")

    # ---------------- 全局：型号与固件 ----------------
    if cpu is None:
        blind.append("没给 CPU 型号，V 区大小与 V3/V10 未判（可用 --cpu 给）")
    elif cpu not in V_BYTES["V2.8"] and cpu not in V_BYTES["V3.0"]:
        add("V1", "ERROR", "CPU 型号",
            f"「{cfg.get('cpu_raw') or cpu}」不在已知型号里",
            "标准型是 SR20/ST20、SR30/ST30、SR40/ST40、SR60/ST60。"
            "型号写错就算不出 V 区有多大",
            basis="official", conf="确定")

    if fw is None:
        blind.append("没给固件版本，V 区大小与保持上限都未判"
                     "（V2.7 是 8/12/16/20 KB 与 10 KB 上限，V2.8 是 "
                     "12/16/20/24 KB 与 12 KB，V3.0 是 80/100 KB 与 40 KB）")
    elif cpu and fw == "V3.0" and cpu not in V_BYTES["V3.0"]:
        blind.append(f"官方 V3.0 的 V 区表只列了 ST/SR40 与 ST/SR60，"
                     f"{cpu} 在 V3.0 上是否还存在未确认")

    official = v_size(cpu, fw)
    if v_total is None:
        v_total = official
    elif official and v_total != official:
        add("V9", "WARN", "V 区总大小",
            f"填的是 {fmt_b(v_total)}，{fw} 的 {cpu} 官方是 {fmt_b(official)}",
            "V 区大小按「型号 × 固件」两个维度定，不是按型号一个维度："
            "V2.7 及以下是 8/12/16/20 KB，V2.8 起整体放大一档成 12/16/20/24 KB，"
            "V3.0 是 80 KB（ST/SR40）与 100 KB（ST/SR60）。"
            "照老手册记「SR40 是 16KB」，在 V2.8 上会白留 4KB",
            basis="official", conf="高度可能")

    # ---------------- 逐行 ----------------
    usable: list[dict] = []
    for r in rows:
        if r["start"] is None or r["length"] is None:
            add("V0", "ERROR", f"第 {r['line']} 行",
                f"起始「{r['start_raw'] or '没填'}」或长度"
                f"「{r['len_raw'] or '没填'}」认不出",
                "起始写 VB1000 / VW1000 / VD1000 / 1000 都认（VW 与 VD 会换算成"
                "字节偏移）；长度一律写**字节数**，可写 2000 或 2KB",
                basis="official", conf="确定")
            continue
        if r["length"] <= 0:
            add("V10", "ERROR", f"第 {r['line']} 行",
                f"「{r['name']}」长度是 {r['length']}",
                "长度必须大于 0。写 0 通常是想表达「这一段先占个位」，"
                "但它会让重叠检查失效——真占位就给真实字节数",
                basis="inferred", conf="确定")
            continue
        usable.append(r)

    # 超出 V 区
    if v_total:
        for r in usable:
            end = r["start"] + r["length"]
            if end > v_total:
                add("V2", "ERROR", f"第 {r['line']} 行",
                    f"「{r['name']}」占到 VB{r['start'] + r['length'] - 1}，"
                    f"而 V 区只到 VB{v_total - 1}",
                    f"超出 {end - v_total} 字节。{fw or '该代'} 的 {cpu or '该型号'} "
                    f"V 区是 {fmt_b(v_total)}。超出的部分不是「写不进去」，"
                    "而是**写到别的存储区去了**，现象是「改了这里那里变了」",
                    basis="official", conf="确定")

    # 奇数字节起始
    for r in usable:
        if r["start"] % 2 != 0:
                add("V8", "ERROR", f"第 {r['line']} 行",
                    f"「{r['name']}」起始是 VB{r['start']}（奇数字节）",
                "按字（VW）或双字（VD）访问时地址必须偶数字节对齐："
                "VW 要偶数、VD 要 4 的倍数。奇数字节起址在编译期不报错，"
                "运行时读到的是「跨了两个字的半个值」",
                basis="official", conf="确定")

    # 两两重叠
    ordered = sorted(usable, key=lambda r: (r["start"], r["length"]))
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            a, b = ordered[i], ordered[j]
            a_end = a["start"] + a["length"]
            b_end = b["start"] + b["length"]
            if b["start"] >= a_end:
                continue
            lo, hi = b["start"], min(a_end, b_end)
            overlap = hi - lo
            # 库区 vs 保持寄存器区：官方明确禁止，单独升级成 V6
            pair = {a["name"], b["name"]}
            is_lib_hold = (any(RE_LIB.search(x) for x in pair)
                           and any(RE_HOLD_REG.search(x) for x in pair))
            if is_lib_hold:
                add("V6", "ERROR", f"{a['name']} / {b['name']}",
                    f"库存储区与保持寄存器区重叠了 {overlap} 字节"
                    f"（VB{lo}~VB{hi - 1}）",
                    "官方明确：库指令数据区**不能与保持寄存器区有任何重叠**，"
                    "否则运行时出错、通信不正常——这是唯一会直接导致通信不上的硬冲突。"
                    "把 HoldStart 挪到库区之后，或把库区挪到保持寄存器区之后",
                    basis="official", conf="确定")
                continue
            lib = (a if RE_LIB.search(a["name"])
                   else (b if RE_LIB.search(b["name"]) else None))
            if lib is not None:
                other = b if lib is a else a
                # 压住库区的那一段本身就是保持段、而且把库区**整段包住**时，
                # 交给 V12 说，两处都报等于同一件事说两遍。
                # 只压住一部分时必须仍按重叠报——否则 V3 跳过、V12 又不满足
                # 包含条件，这一段就谁都不报了（v5.42.0 修）。
                if other.get("hold") is True:
                    o_end = other["start"] + other["length"]
                    if (other["start"] <= lib["start"]
                            and lib["start"] + lib["length"] <= o_end):
                        continue
                else:
                    add("V7", "WARN", f"{a['name']} / {b['name']}",
                        f"库存储区与「{other['name']}」"
                        f"重叠了 {overlap} 字节（VB{lo}~VB{hi - 1}）",
                        "库区是库自己用的，被别的变量压上来的典型现象是"
                        "「通信时好时坏」「库指令返回莫名其妙的状态」。"
                        "把库区单独划出来，或者把变量挪开",
                        basis="official", conf="高度可能")
                    continue
            add("V3", "ERROR", f"{a['name']} / {b['name']}",
                f"两段重叠 {overlap} 字节（VB{lo}~VB{hi - 1}）",
                "两段落在同一片地址上，谁后写谁赢——现象是「改了 A，B 跟着变」。"
                "符号表里查不出来（同名不同址、同址不同名都合法），"
                "只能靠这张占用表对",
                basis="official", conf="确定")

    # ---------------- 保持区 ----------------
    hold_rows = [r for r in usable if r["hold"] is True]
    hold_bytes = sum(r["length"] for r in hold_rows)
    other = cfg.get("hold_other") or 0
    total_hold = hold_bytes + other

    if not hold_rows and not other:
        add("V5", "WARN", "保持区",
            "一个保持段都没标（也没给 --hold-other）",
            "官方原话：「默认情况下，CPU 中并未定义保持区域」——新工程什么都不设，"
            "断电后 V 区回到数据块初值。如果现场说「断电后数就没了」，"
            "先看系统块 → 保持范围里到底有没有东西，别看程序",
            basis="official", conf="确定")
    else:
        lim = h_limit if h_limit is not None else hold_limit(fw)
        if lim is not None and total_hold > lim:
            add("V4", "ERROR", "保持区合计",
                f"标了 {fmt_b(total_hold)}"
                + (f"（V {fmt_b(hold_bytes)} + 其它 {fmt_b(other)}）" if other else "")
                + f"，{fw + ' 的上限' if fw else '你给的上限'}是 {fmt_b(lim)}",
                "官方：V2.7 及以下最大 10K、V2.8 最大 12K、V3.0 最大 40K。"
                "超了不是「多保持一点」，是系统块里根本设不进去——"
                "现象是「我设了 6 个范围，回来一看只剩 3 个」",
                basis="official", conf="确定")
        # 保持区把库区包进去
        for h in hold_rows:
            h_end = h["start"] + h["length"]
            for r in usable:
                if r is h:
                    continue
                if not RE_LIB.search(r["name"]):
                    continue
                r_end = r["start"] + r["length"]
                if h["start"] <= r["start"] and r_end <= h_end:
                    add("V12", "WARN", f"{h['name']} ⊃ {r['name']}",
                        f"「{r['name']}」整段落在保持区「{h['name']}」里",
                        "库区是库自己每周期在用的工作区，把它设成保持只会白占保持额度"
                        "（上限是 10/12/40 KB，很紧），断电后那点内容也没有保留价值。"
                        "把保持范围切开，绕开库区",
                        basis="inferred", conf="高度可能")

    # ---------------- 汇总 ----------------
    if usable:
        used = sum(r["length"] for r in usable)
        rest = (v_total - used) if v_total else None
        # 负余量写「超 N」，不写「余 -N」（v5.39.0 踩过这个）
        if rest is None:
            rest_txt = ""
        elif rest >= 0:
            rest_txt = f" / V 区 {fmt_b(v_total)}，余 {fmt_b(rest)}"
        else:
            rest_txt = f" / V 区 {fmt_b(v_total)}，**超 {fmt_b(-rest)}**"
        lim_now = h_limit if h_limit is not None else hold_limit(fw)
        add("V11", "INFO", "V 区地图",
            f"{len(usable)} 段共占 {fmt_b(used)}" + rest_txt
            + (f"；其中保持 {fmt_b(total_hold)}"
               + (f" / 上限 {fmt_b(lim_now)}" if lim_now is not None else "")
               if hold_rows or other else ""),
            "余量少的时候注意：向导（PID/运动/数据日志）分配的 V 区不在符号表里，"
            "只算程序变量会低估占用",
            basis="official", conf="确定")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int, right: bool) -> str:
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


def render(rows: list[dict], findings: list[dict], blind: list[str], cfg: dict) -> str:
    hard = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    soft = [f for f in findings if f["severity"] == "INFO"]
    head = f"{len(rows)} 段；"
    head += f"发现 {len(hard)} 条问题" if hard else "没有发现问题"
    if soft:
        head += f"，另有 {len(soft)} 条提示"

    L = ["S7-200 SMART V 区占用总账（离线）", "=" * 46, head]
    cpu, fw = cfg.get("cpu"), cfg.get("fw")
    total = cfg.get("v_size") or v_size(cpu, fw)
    lim_hdr = cfg.get("hold_limit")
    if lim_hdr is None:
        lim_hdr = hold_limit(fw)
    if cpu or fw:
        L.append(f"CPU：{cpu or '未给'} / 固件 {fw or '未给'} / "
                 f"V 区 {fmt_b(total) if total else '未给'} / "
                 f"保持上限 {fmt_b(lim_hdr) if lim_hdr is not None else '未给'}")

    if rows:
        L += ["", "V 区地图（按起始排序）"]
        L.append(_row([("起始", 9, False), ("结束", 9, False),
                       ("长度", 10, True), ("保持", 5, False), ("名称", 0, False)]))
        for r in sorted(rows, key=lambda x: (x["start"] if x["start"] is not None
                                             else -1)):
            if r["start"] is None or r["length"] is None:
                L.append(_row([("?", 9, False), ("?", 9, False),
                               ("—", 10, True), ("—", 5, False),
                               (r["name"] + "  ← 认不出", 0, False)]))
                continue
            L.append(_row([
                (f"VB{r['start']}", 9, False),
                (f"VB{r['start'] + r['length'] - 1}", 9, False),
                (fmt_b(r["length"]), 10, True),
                ("是" if r["hold"] else ("—" if r["hold"] is None else "否"), 5, False),
                (r["name"], 0, False)]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not hard:
        L += ["", "没有发现问题。"]
        if soft:
            L.append(f"（另有 {len(soft)} 条提示，不是问题）")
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
        for f in sorted(soft, key=lambda x: int(x["code"][1:])):
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [INFO ] {f['code']} {subj}{f['msg']}")
            if f.get("action"):
                L.append(f"          → {f['action']}")

    L += ["", "官方口径（西门子下载中心《数据保持设置》2025-11-13）：",
          "  · V 区按「型号 × 固件」两个维度：V2.7 及以下 8/12/16/20 KB；"
          "V2.8 起 12/16/20/24 KB；V3.0 是 80 KB（ST/SR40）与 100 KB（ST/SR60）",
          "  · 保持区上限：V2.7 及以下 **10 KB**、V2.8 **12 KB**、V3.0 **40 KB**；"
          "**默认一个保持区都没有**",
          "  · 保持**不靠超级电容**：设了系统块就永久保存，超级电容只管实时钟（约 7 天）",
          "  · 上电顺序：先清零 V/M/C/T → 数据块初值复制到 V → 再把保持值盖回去",
          "  · 定时器只保持 TONR；定时器与计数器**只保持当前值，位每次上电清零**",
          "  · 库指令数据区**不能与保持寄存器区重叠**（主站库 286 字节、从站库 781 字节）",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- map
def render_map() -> str:
    L = ["S7-200 SMART V 区与保持区速查", "=" * 44, ""]
    L += ["一、V 区多大：按「型号 × 固件」两个维度，不是一个维度", ""]
    L.append(_row([("型号", 9, False), ("≤ V2.7", 13, True),
                   ("V2.8", 11, True), ("V3.0", 11, True), ("", 0, False)]))
    for pair, label in ((("SR20", "ST20"), "SR20/ST20"),
                        (("SR30", "ST30"), "SR30/ST30"),
                        (("SR40", "ST40"), "SR40/ST40"),
                        (("SR60", "ST60"), "SR60/ST60")):
        a, b = pair
        c27 = V_BYTES["V2.7"].get(a)
        c28 = V_BYTES["V2.8"].get(a)
        c30 = V_BYTES["V3.0"].get(a)
        L.append(_row([(label, 9, False),
                       (fmt_b(c27) if c27 else "—", 13, True),
                       (fmt_b(c28) if c28 else "—", 11, True),
                       (fmt_b(c30) if c30 else "—", 11, True),
                       ("", 0, False)]))
    L += ["",
          "  **V2.8 起整体放大一档**：8→12、12→16、16→20、20→24 KB。",
          "  **V3.0 直接跳到 80 KB（ST/SR40）与 100 KB（ST/SR60）**，是 V2.8 的四倍。",
          "  照老手册记「SR40 是 16KB」，在 V2.8 上会白留 4KB、在 V3.0 上会白留 60KB。",
          "  V3.0 的官方表只列了 ST/SR40 与 ST/SR60，其它型号在 V3.0 上是否还存在未确认。", ""]

    L += ["二、保持区上限：按固件分三档", ""]
    L.append(_row([("固件", 7, False), ("保持上限", 11, True),
                   ("对照型号", 10, False), ("该型号 V 区", 13, True),
                   ("实际可保持", 0, False)]))
    # 每代挑最小的标准型做对照：V3.0 没有 SR20，用 SR40
    for fw, model in (("V2.7", "SR20"), ("V2.8", "SR20"), ("V3.0", "SR40")):
        lim = HOLD_LIMIT[fw]
        vs = V_BYTES[fw].get(model)
        usable = min(lim, vs) if vs else lim
        if vs and lim > vs:
            note = f"{fmt_b(usable)}（V 区只有 {fmt_b(vs)}，上限用不满）"
        elif vs and lim == vs:
            note = f"{fmt_b(usable)}（刚好等于 V 区）"
        else:
            note = f"{fmt_b(usable)}（V 区 {fmt_b(vs)}，上限绰绰有余）"
        L.append(_row([(fw, 7, False), (fmt_b(lim), 11, True),
                       (model, 10, False),
                       (fmt_b(vs) if vs else "—", 13, True), (note, 0, False)]))
    L += ["",
          "  **上限可能大于 V 区本身**：V2.7 的 SR20 只有 8 KB V 区却给了 10 KB 额度，"
          "实际可用取两者的小值。", ""]

    L += ["三、保持范围能设什么（官方表）", ""]
    L.append(_row([("固件", 7, False), ("T", 48, False), ("C", 12, False),
                   ("M", 0, False)]))
    for fw in ("V2.7", "V2.8", "V3.0"):
        h = HOLD_RANGES[fw]
        L.append(_row([(fw, 7, False), (h["T"], 48, False), (h["C"], 12, False),
                       (h["M"], 0, False)]))
    L += ["",
          "  V3.0 的 T 与 M 明显变大（多了 T256-T261 / T268-T291 / T316-T413，"
          "M 到 MB63、C 到 C511）。",
          "  **定时器只能保持 TONR**；定时器与计数器**只保持当前值，位每次上电清零**。", ""]

    L += ["四、四条最容易被说错的事", "",
          "  1. **默认一个保持区都没有**——官方原话「默认情况下，CPU 中并未定义保持区域」；",
          "  2. **保持不靠超级电容**——设了系统块就永久保存；超级电容只管实时钟，约 7 天；",
          "  3. **上电顺序是先清零、再填初值、最后盖保持值**——所以「数据块初值没生效」"
          "通常是保持值盖了它；",
          "  4. **库存储区不能与保持寄存器区重叠**——这是唯一会直接导致通信不上的硬冲突。", ""]

    L += ["五、算一张 V 区总账", "",
          "  程序变量 + Modbus 保持寄存器区 + 库存储区 + 向导分配区（PID/运动/数据日志）"
          "+ 通信缓冲，全部落在同一片 V 区里。",
          "  **向导分配的 V 区不在符号表里**，只算程序变量一定低估占用——"
          "这也是「符号表检查全绿、现场却互相干扰」的来历。", ""]

    L += ["边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


# ---------------------------------------------------------------- calc
class _BadInput(Exception):
    """`calc` 的参数值认不出。

    以前每处 `return` 一句错误文本，main 再拿**文本前缀**去猜要不要退 3
    （`out.startswith(('用法', '固件版本认不出', '还要给固件', '官方 '))`）。
    退出码挂在措辞上：新加一条没进这张表的错误分支，调用方看到的就是「算成功了」。
    判据在 `test_exit_contract_check` 第 9 节。
    """


def render_calc(args) -> str:
    cpu = norm_cpu(args.cpu)
    if not cpu:
        raise _BadInput(
            "用法：--cpu SR40 --fw V2.8\n"
            "  例：python vspace_check.py calc --cpu SR40 --fw V2.8\n"
            "      python vspace_check.py calc --cpu ST60 --fw V3.0")
    fw = norm_fw(args.fw) if args.fw else None
    if args.fw and fw is None:
        raise _BadInput(f"固件版本认不出：{args.fw}（写 V2.7 / V2.8 / V3.0 或 2.7 / 2.8 / 3.0）")
    if fw is None:
        raise _BadInput("还要给固件版本：--fw V2.7 / V2.8 / V3.0（V 区按代不同）")
    total = v_size(cpu, fw)
    if total is None:
        raise _BadInput(f"官方 {fw} 的 V 区表里没有 {cpu}"
                        "（V3.0 只列了 ST/SR40 与 ST/SR60）")
    lim = hold_limit(fw)
    usable = min(lim, total)
    L = ["S7-200 SMART V 区与保持区反算", "=" * 40,
         f"CPU：{cpu} / 固件 {fw}", "",
         f"V 区大小：{fmt_b(total)}（VB0 ~ VB{total - 1}）",
         f"保持上限：{fmt_b(lim)}（{fw}）",
         f"实际可保持：**{fmt_b(usable)}**"
         + ("（受 V 区大小限制，上限用不满）" if lim > total else ""),
         ""]
    L.append(f"占满 V 区需要 {(total + 1023) // 1024} KB 的地址空间；"
             f"其中最多 {usable // 1024} KB 能设成断电保持。")
    L.append(f"数据块初值可覆盖 VB0 ~ VB{total - 1}，"
             f"共 {total} 字节。")
    L.append("")
    L.append("提醒：V2.8 起 V 区整体放大一档（8→12 / 12→16 / 16→20 / 20→24 KB），"
             "V3.0 是 80/100 KB。")
    L.append("     按老手册的 8/12/16/20 KB 规划，在 V2.8 上会白留 4KB。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
DEMO = """名称,起始,长度,保持,说明
程序变量,VB0,2000,否,普通变量
Modbus保持区,VB1000,2000,否,HoldStart=VB1000，MaxHold=1000 字（占 2000 字节）
库存储区,VB3000,781,否,从站库 781 字节
保持区,VB3000,12288,是,把库区一起包进来（故意）且超上限（故意）
PID向导区,VB4000,1200,是,4 个回路
数据日志区,VB3700,512,否,压住库区尾巴（故意）
保持寄存器区2,VB16000,2000,否,第二个保持寄存器区
库区2,VB16500,286,否,与保持寄存器区2 重叠（故意）
奇地址变量,VB5001,100,否,奇数字节起址（故意）
越界段,VB20000,2048,否,超出 V 区（故意）
坏行,XX99,,否,地址乱写（故意）
"""


# ---------------------------------------------------------------- 主入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="vspace_check.py",
        description="S7-200 SMART V 区占用总账与保持区规则核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="速查：V 区逐代大小、保持上限、可设范围、四条易错点")
    sub.add_parser("demo", help="输出一份故意留错的占用表 CSV")

    pc = sub.add_parser("calc", help="按型号与固件反算 V 区大小与可保持量")
    pc.add_argument("--cpu", default=None, help="CPU 型号，如 SR40 / ST60 / CR40")
    pc.add_argument("--fw", default=None, help="固件代次：V2.0 / V2.8 / V3.0")

    pk = sub.add_parser("check", help="核对占用表 CSV")
    pk.add_argument("file", help="V 区使用表 CSV（变量、地址、类型、长度）")
    pk.add_argument("--cpu", default=None, help="CPU 型号，如 SR40 / ST60 / CR40")
    pk.add_argument("--fw", default=None, help="固件代次：V2.0 / V2.8 / V3.0")
    pk.add_argument("--v-size", default=None, help="V 区总字节数，可写 12288 或 12K")
    pk.add_argument("--hold-limit", default=None, help="保持寄存器区上限（字节），可写 512 或 0.5K")
    pk.add_argument("--hold-other", default=None,
                    help="M/T/C 等非 V 区占掉的保持额度，字节数或 KB")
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
        cpu = norm_cpu(args.cpu)
        fw = norm_fw(args.fw) if args.fw else None
        if args.fw and fw is None:
            print(f"固件版本认不出：{args.fw}（写 V2.7 / V2.8 / V3.0 或 2.7 / 2.8 / 3.0）")
            return 3
        v_total = None
        if args.v_size:
            v_total = parse_bytes(args.v_size)
            if v_total is None:
                print(f"V 区大小认不出：{args.v_size}（写 20KB 或 20480）")
                return 3
        h_lim = None
        if args.hold_limit:
            h_lim = parse_bytes(args.hold_limit)
            if h_lim is None:
                print(f"保持上限认不出：{args.hold_limit}（写 12KB 或 12288）")
                return 3
        h_other = 0
        if args.hold_other:
            h_other = parse_bytes(args.hold_other)
            if h_other is None:
                print(f"--hold-other 认不出：{args.hold_other}（写 2KB 或 2048）")
                return 3
        cfg = {"cpu": cpu, "cpu_raw": args.cpu, "fw": fw, "v_size": v_total,
               "hold_limit": h_lim, "hold_other": h_other}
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
