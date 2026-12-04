#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pointer_check.py — S7-200 SMART 间接寻址（指针）核对（离线）。

一句话：包内 57 个工具里**没有一条管指针**，而指针错是典型的**静默错**——
越界不报错、步长错一位读到半个字、`AC0` 当指针编译能过但结果不对。
这三类都不进 PLC 信息、不亮 ERROR 灯，只在数上出错。

钉六类事（全部取自官方《间接寻址》页，2024-01-10）：

1. **指针只能存在三个地方**：V 存储单元的双字、L 存储单元的双字、
   累加器 **AC1 / AC2 / AC3**。官方原话：「只能将 V 存储单元、L 存储单元或
   累加器寄存器（AC1、AC2、AC3）用作指针」——**AC0 不在这个列表里**，
   这是最容易踩的一条，因为示例代码里到处都是 `AC1`，手一滑写成 `AC0` 编译照过。
2. **指针能指向哪些区也是列举式的**：I、Q、V、M、S、AI、AQ、SM、
   T（仅限当前值）、C（仅限当前值）。**不能**访问 HC、L、累加器存储区，
   也**不能**访问单个位。注意这里有个对称陷阱：**L 可以存指针，但指针不能指向 L**。
3. **建指针必须用「移动双字」**（MOVD）把 `&` 取到的地址移进指针位置。
   用 MOVW / MOVB 建指针会把 32 位地址截断成 16 位 / 8 位。
4. **偏移步长跟着访问宽度走**：访问字节 +1、访问字或 T/C 当前值 +2、访问双字 +4。
   步长与宽度不匹配的后果不是报错，而是**从半个字开始读**。
5. **数据表越界不报错**：基址 + (个数 − 1) × 步长 + 宽度 超过区上限时，
   读到的是别的变量的字节，值看起来「有数」但是错的。
6. **T / C 只有当前值是字**，按双字访问会把相邻的定时器/计数器一起读进来。

它查这些（IA 系列，共 11 条）：
  IA0  ERROR  行认不出（缺指针存放 / 目标区 / 基址 / 访问宽度）
  IA1  ERROR  指针存放位置非法（只能是 VD / LD / AC1-AC3；AC0 与 VW 都不行）
  IA2  ERROR  建指针没用「移动双字」（MOVW / MOVB 会截断地址）
  IA3  ERROR  目标区不可间接访问（HC / L / 累加器）
  IA4  ERROR  基址是位地址（不能间接访问单个位）
  IA5  ERROR  偏移步长与访问宽度不匹配（B→1、W→2、D/REAL→4）
  IA6  ERROR  数据表越界（基址 + (个数−1)×步长 + 宽度 > 区上限）
  IA7  ERROR  目标区是 T/C 却按双字访问（T/C 只有当前值是字）
  IA8  WARN   指针变量又被当数据写（同一个 VD 两用，指针会被踩掉）
  IA9  WARN   同一个指针变量被多个数据表共用（互相覆盖）
  IA10 INFO   汇总（每个指针的覆盖区间、每区已用到第几字节、余量）

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错。

占用表 CSV 列（表头必须一模一样，顺序不限）：
  名称,指针存放,创建指令,目标区,基址,访问宽度,偏移,元素个数,区上限,兼作数据

  指针存放   VD100 / LD0 / AC1 / AC2 / AC3（**AC0 与 VW 会被 IA1 抓**）
  创建指令   MOVD / MOVW / MOVB / 常数
  目标区     V / M / I / Q / S / SM / AI / AQ / T / C / HC / L / AC（留空则从基址推）
  基址       VB100 / VW100 / VD100 / I0.0 / AIW16 / T5 / C3 / HC0
  访问宽度   B / W / D / REAL
  偏移       每次循环指针加多少字节：+1 / +2 / +4（留空按宽度推，并提示）
  元素个数   正整数
  区上限     该区的字节数；V 与 M 留空时按型号与固件自动取
  兼作数据   是 / 否（这个 VD 除了存指针还被程序当数据写）

来源：西门子下载中心《间接寻址》（2024-01-10）；
V 区与 M 区上限复用 `vspace_check.py` 的官方表，不另立一份。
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
# 指针能存放的位置（官方列举：V 双字 / L 双字 / AC1、AC2、AC3）
PTR_STORE_OK = {
    "VD": "V 区双字",
    "LD": "L 区双字",
    "AC1": "累加器 AC1",
    "AC2": "累加器 AC2",
    "AC3": "累加器 AC3",
}

# 看着像指针其实不是（各有各的错法）
PTR_STORE_BAD = {
    "AC0": "官方只列了 AC1、AC2、AC3，**AC0 不在其中**",
    "VW": "字只有 16 位，装不下 32 位地址——MOVD 写进去会被截断",
    "V": "指针必须是双字，VB / VW 都不够宽",
    "MW": "M 区不能存指针",
    "MD": "M 区不能存指针",
    "AW": "AI / AQ 不能存指针",
    "IW": "I 区不能存指针",
    "QW": "Q 区不能存指针",
    "SW": "S 区不能存指针",
    "SMW": "SM 区不能存指针",
    "CONST": "常数不是指针——`&VB100` 必须先移进 V / L / AC1-3",
    "AC": "累加器只有 AC1、AC2、AC3 能当指针",
}

# 指针能指向的区（官方列举，T / C 仅限当前值）
TARGET_OK = {
    "I": "输入映像区", "Q": "输出映像区", "V": "变量存储区",
    "M": "位存储区", "S": "顺序控制继电器区", "SM": "特殊存储器区",
    "AI": "模拟量输入区", "AQ": "模拟量输出区",
    "T": "定时器（仅当前值）", "C": "计数器（仅当前值）",
}

# 指针不能指向的区（官方明文）
TARGET_BAD = {
    "HC": "高速计数器",
    "L": "局部存储器",
    "AC": "累加器",
}

# 访问宽度 → 字节数
WIDTH = {
    "B": 1, "BYTE": 1, "字节": 1,
    "W": 2, "WORD": 2, "INT": 2, "字": 2,
    "D": 4, "DWORD": 4, "DINT": 4, "REAL": 4, "双字": 4,
}

WIDTH_LABEL = {"B": "字节", "W": "字", "D": "双字", "REAL": "实数"}

# 建指针的指令
CREATE_OK = {"MOVD"}
CREATE_BAD = {
    "MOVW": "MOVW 只搬 16 位，32 位地址的高 16 位被丢掉",
    "MOVB": "MOVB 只搬 8 位，地址基本废掉",
    "MOV": "「移动」必须指明宽度，建指针要用 MOVD（移动双字）",
    "CONST": "常数不是指针",
}

# 区上限（字节）：V 与 M 复用 vspace_check 的官方表，其余要求填
M_BYTES = {"V2.7": 32, "V2.8": 32, "V3.0": 64}

CHECK_CODES = ["IA0", "IA1", "IA2", "IA3", "IA4", "IA5",
               "IA6", "IA7", "IA8", "IA9", "IA10"]

CODE_TITLE = {
    "IA0": ("ERROR", "行认不出"),
    "IA1": ("ERROR", "指针存放位置非法"),
    "IA2": ("ERROR", "建指针没用移动双字"),
    "IA3": ("ERROR", "目标区不可间接访问"),
    "IA4": ("ERROR", "基址是位地址"),
    "IA5": ("ERROR", "偏移步长与访问宽度不匹配"),
    "IA6": ("ERROR", "数据表越界"),
    "IA7": ("ERROR", "T/C 按双字访问"),
    "IA8": ("WARN", "指针变量又被当数据写"),
    "IA9": ("WARN", "同一个指针被多个表共用"),
    "IA10": ("INFO", "汇总"),
}

BOUNDARY = [
    "规则全部取自官方《间接寻址》页（2024-01-10）：能存指针的三处位置、"
    "能指向的十个区、不能访问的三类、偏移步长三条——逐条原文可查；"
    "工具不连设备、不读工程、不执行程序，判的是「这张指针表里有没有会读错值的写法」",
    "算的是区内的字节偏移，不是指针的原始数值：S7-200 SMART 各存储区的"
    "指针编码（基址常数）官方没有给，所以越界判定统一换算成「距该区起点的字节数」"
    "再比区上限——不输出、不猜指针的十进制值",
    "V 区与 M 区上限按官方表取值（V 区见 `vspace_check.py` 的三代型号表、"
    "M 区 V2.x 到 MB31、V3.0 到 MB63）；I / Q / S / SM / AI / AQ / T / C 的"
    "上限官方这一页没给，所以要求表里填「区上限」，不填就按「这次没条件查」处理",
    "指针表离线读不到：`.smart` 的 zlib 明文里没有「哪段代码在用指针」这一层，"
    "表必须由人从程序里抄过来",
    "「AC0 不能当指针」是按官方列举式原文判的：原文只列 AC1、AC2、AC3。"
    "若你手上的软件版本实测允许 AC0，以实测为准，但换版本前别依赖它",
    "不判指针是否真被调用：表里写了就按会执行来判，不区分它在一个从没被调用的子程序里",
    "不替代编译器：Micro/WIN SMART 编译能过不代表指针算术对——"
    "本工具抓的正是「编译能过、运行读错值」这一类",
]

HEADER = ("名称,指针存放,创建指令,目标区,基址,访问宽度,偏移,元素个数,"
          "区上限,兼作数据")

# ---------------------------------------------------------------- 工具函数
def _pad(s: str, w: int, right: bool = False) -> str:
    s = str(s)
    n = w - sum(2 if ord(c) > 0x2E7F else 1 for c in s)
    if n <= 0:
        return s
    return (" " * n + s) if right else (s + " " * n)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).upper()


def _int(s: str):
    s = (s or "").strip()
    if not s:
        return None
    m = re.match(r"^[+]?(\d+)$", s)
    if not m:
        return None
    return int(m.group(1))


def parse_store(raw: str):
    """'VD100' / 'AC1' / 'VW100' / '&VB100' → (kind, idx)"""
    s = _norm(raw).lstrip("&")
    if not s:
        return None, None
    m = re.match(r"^(AC)([0-3])$", s)
    if m:
        return "AC" + m.group(2), None
    m = re.match(r"^(VD|LD|VW|MW|MD|AW|IW|QW|SW|SMW|VB|MB|IB|QB)(\d+)$", s)
    if m:
        return m.group(1), int(m.group(2))
    if s in ("常数", "CONST", "K") or re.match(r"^K\d+$", s):
        return "CONST", None
    m = re.match(r"^V(\d+)$", s)
    if m:
        return "V", int(m.group(1))
    return s, None


def parse_base(raw: str):
    """'VB100' / 'VW100' / 'I0.0' / 'AIW16' / 'T5' / 'HC0' → (area, off, is_bit)"""
    s = _norm(raw)
    if not s:
        return None, None, False
    if "." in s:
        # 位地址，如 V0.0 / I0.1 / M2.3
        m = re.match(r"^([A-Z]{1,2})(\d+)\.([0-7])$", s)
        if m:
            return m.group(1), int(m.group(2)), True
        return None, None, True
    # 带宽度前缀
    for pre, area in (("AIW", "AI"), ("AQW", "AQ"), ("HC", "HC"),
                      ("SMW", "SM"), ("VB", "V"), ("VW", "V"), ("VD", "V"),
                      ("MB", "M"), ("MW", "M"), ("MD", "M"),
                      ("IB", "I"), ("QB", "Q"), ("SB", "S"), ("LB", "L"),
                      ("AC", "AC")):
        if s.startswith(pre) and s[len(pre):].isdigit():
            return area, int(s[len(pre):]), False
    # 裸字母+数字：T5 / C3 / V100 / M10 / I0 / Q1
    m = re.match(r"^([A-Z]{1,2})(\d+)$", s)
    if m:
        return m.group(1), int(m.group(2)), False
    return None, None, False


def parse_width(raw: str):
    s = _norm(raw)
    if not s:
        return None
    return s if s in WIDTH else None


def parse_step(raw: str):
    s = _norm(raw)
    if not s:
        return None
    s = s.replace("＋", "+").replace("×", "+")
    m = re.match(r"^\+?(\d+)$", s)
    return int(m.group(1)) if m else None


def area_limit(area: str, fw: str, cpu: str, given):
    """返回 (字节上限, 来源说明)；None 表示判不了"""
    if given is not None:
        return given, "表里填的"
    if area == "V":
        try:
            from vspace_check import V_BYTES  # type: ignore
        except Exception:
            V_BYTES = {}
        if fw in V_BYTES and cpu in V_BYTES[fw]:
            return V_BYTES[fw][cpu], f"官方 V 区表（{fw} / {cpu}）"
        return None, "V 区上限需要型号与固件"
    if area == "M":
        if fw in M_BYTES:
            return M_BYTES[fw], f"M 区按代（{fw} → MB0~MB{M_BYTES[fw] - 1}）"
        return None, "M 区上限需要固件代次"
    return None, f"{area} 区的字节上限官方这一页没给，需要表里填"


# ---------------------------------------------------------------- 判定
def build_entry(row: dict, lineno: int):
    """把一行 CSV 变成可判定的条目；认不出的字段记在 bad 里"""
    bad = []
    name = (row.get("名称") or "").strip() or f"第 {lineno} 行"

    store_kind, store_idx = parse_store(row.get("指针存放", ""))
    if store_kind is None:
        bad.append("指针存放")

    create = _norm(row.get("创建指令", ""))
    create_kind = create if create else None
    if create_kind in ("MOV", "MOVD", "MOVW", "MOVB"):
        pass
    elif create_kind in ("常数", "CONST", "K"):
        create_kind = "CONST"
    elif create_kind == "":
        create_kind = None

    base_raw = row.get("基址", "")
    base_area, base_off, is_bit = parse_base(base_raw)
    if base_area is None and not is_bit:
        bad.append("基址")

    area = _norm(row.get("目标区", "")) or (base_area or "")

    width = parse_width(row.get("访问宽度", ""))
    if width is None:
        bad.append("访问宽度")

    step = parse_step(row.get("偏移", ""))
    step_given = step is not None

    count = _int(row.get("元素个数", ""))
    if count is None:
        bad.append("元素个数")
    elif count <= 0:
        count = None
        bad.append("元素个数")

    limit = _int(row.get("区上限", ""))
    dual = _norm(row.get("兼作数据", ""))

    return {
        "name": name, "line": lineno,
        "store_kind": store_kind, "store_idx": store_idx,
        "create": create_kind,
        "area": area, "base_raw": (base_raw or "").strip(),
        "base_area": base_area, "base_off": base_off, "is_bit": is_bit,
        "width": width, "step": step, "step_given": step_given,
        "count": count, "limit": limit, "dual": dual,
        "bad": bad,
    }


def store_name(e) -> str:
    """把 (kind, idx) 拼回 VD100 / AC1 这种写法，供报文用。"""
    k = e["store_kind"] or "?"
    return k if e["store_idx"] is None else f"{k}{e['store_idx']}"


def judge(entries, fw: str = "", cpu: str = ""):
    findings = []
    blind = []

    def add(code, sev, msg, hint):
        findings.append({"code": code, "severity": sev,
                         "msg": msg, "hint": hint})

    # 先统计同一个指针存放被几行用
    store_count = {}
    for e in entries:
        if e["store_kind"] and e["store_kind"] != "CONST":
            key = e["store_kind"] + ("" if e["store_idx"] is None
                                     else str(e["store_idx"]))
            store_count[key] = store_count.get(key, 0) + 1

    for e in entries:
        tag = f"第 {e['line']} 行「{e['name']}」"

        if e["bad"]:
            add("IA0", "ERROR",
                f"{tag}：认不出（{'、'.join(e['bad'])}）",
                "这四列是判定前提：**指针存放**（VD100 / AC1）、**基址**（VB100）、"
                "**访问宽度**（B/W/D/REAL）、**元素个数**（正整数）。"
                "缺一列就不判，也不拿默认值凑")
            continue

        # ---- IA1 指针存放位置
        sk = e["store_kind"]
        if sk not in PTR_STORE_OK:
            why = PTR_STORE_BAD.get(sk, "指针只能存在 V 双字、L 双字或 AC1-AC3")
            if sk == "AC0":
                extra = ("这一条最坑的地方是**编译照过**——AC0 写进去不报错，"
                         "运行时读出来是别的数")
            elif sk in ("VW", "V"):
                extra = "宽度不够就是**截断**，高位丢了不报错，指针直接落到别的区"
            elif sk == "CONST":
                extra = "`&VB100` 必须先移进 V / L / AC1-3，不能直接当指针用"
            else:
                extra = "换成 `VD100` 或 `AC1` 这类"
            add("IA1", "ERROR",
                f"{tag}：指针存在 `{store_name(e)}` 上不合法",
                f"{why}。官方原话：「**只能将 V 存储单元、L 存储单元或累加器寄存器"
                f"（AC1、AC2、AC3）用作指针**」。{extra}")

        # ---- IA2 建指针的指令
        ck = e["create"]
        if ck in CREATE_BAD:
            add("IA2", "ERROR",
                f"{tag}：用 `{ck}` 建指针",
                f"{CREATE_BAD[ck]}。官方要求「**必须使用『移动双字』指令**，"
                f"将间接寻址的存储单元地址移至指针位置」。改成 `MOVD &VB100, VD100`。"
                f"截断不报错，只是高位丢了——指针落到别的区，读出来照样「有数」")
        elif ck is None:
            blind.append(f"{tag}：没填「创建指令」——判不了 IA2"
                         f"（不知道是用 MOVD 还是别的宽度搬的）")

        # ---- IA3 目标区不可间接访问
        ar = e["area"]
        if ar in TARGET_BAD:
            add("IA3", "ERROR",
                f"{tag}：目标区 `{ar}`（{TARGET_BAD[ar]}）不能间接访问",
                "官方原话：「**不能使用间接寻址访问单个位或访问 HC、L 或累加器存储区**」。"
                "这里有个对称陷阱：**L 可以存指针，但指针不能指向 L**——"
                "存和指是两件事，别看到 L 就以为一律不行")
        elif ar and ar not in TARGET_OK:
            add("IA3", "ERROR",
                f"{tag}：目标区 `{ar}` 不在官方列举的十个区里",
                "官方列举能访问的是 **I、Q、V、M、S、AI、AQ、SM、T（仅当前值）、"
                "C（仅当前值）**。表里这个区不在其中，先确认是不是写错了")

        # ---- IA4 位地址
        if e["is_bit"]:
            add("IA4", "ERROR",
                f"{tag}：基址 `{e['base_raw']}` 是位地址",
                "官方明文「**不能使用间接寻址访问单个位**」。指针是双字字节地址，"
                "它指向的是「从哪个字节开始」，没有位这一层。"
                "要按位操作就先用指针把字节读出来，再在程序里拆位")

        # ---- IA5 步长与宽度
        if e["width"]:
            wb = WIDTH[e["width"]]
            if e["step_given"] and e["step"] != wb:
                add("IA5", "ERROR",
                    f"{tag}：访问宽度 `{e['width']}`（{wb} 字节）却按 `+{e['step']}` 偏移",
                    f"官方原话：「访问字节时，指针值加 1；访问定时器或计数器的字或"
                    f"当前值时，指针值加 2；访问双字时，指针值加 4」。"
                    f"宽度 {wb} 字节就该 `+{wb}`。步长错一位的后果不是报错，"
                    f"而是**从半个字开始读**——第一个值还对，后面全是拼出来的")
            elif not e["step_given"]:
                blind.append(f"{tag}：没填「偏移」——判不了 IA5"
                             f"（按宽度应为 +{wb}，但表里没写实际加多少）")

        # ---- IA6 越界
        if e["base_off"] is not None and e["count"] and e["width"]:
            wb = WIDTH[e["width"]]
            step = e["step"] if e["step_given"] else wb
            end = e["base_off"] + (e["count"] - 1) * step + wb
            lim, src = area_limit(e["area"], fw, cpu, e["limit"])
            if lim is None:
                blind.append(f"{tag}：{src}——判不了 IA6 越界")
            elif end > lim:
                add("IA6", "ERROR",
                    f"{tag}：数据表越过 `{e['area']}` 区上限"
                    f"（用到第 {end} 字节，上限 {lim} 字节）",
                    f"算法：基址 {e['base_off']} + ({e['count']} − 1) × {step} "
                    f"+ {wb} = {end}，比上限 {lim} 多 {end - lim} 字节。"
                    f"上限来源：{src}。越界**不报错**——读到的是别的变量的字节，"
                    f"值看起来「有数」但是错的，这类故障最难查")

        # ---- IA7 T/C 按双字访问
        if e["area"] in ("T", "C") and e["width"] in ("D", "REAL"):
            add("IA7", "ERROR",
                f"{tag}：对 `{e['area']}` 按 {WIDTH_LABEL[e['width']]} 访问",
                "官方只允许 T / C 的**当前值**被间接访问，而当前值是**字**（2 字节）。"
                "按双字读会把相邻的定时器 / 计数器一起读进来——"
                "「T5 的值怎么怪怪的」多半是这个")

        # ---- IA8 指针被当数据写
        if e["dual"] == "是":
            add("IA8", "WARN",
                f"{tag}：`{store_name(e)}` 既存指针又被当数据写",
                "指针就是那个双字里的**地址**，程序再往同一个 VD 写数据，"
                "指针立刻指向别处——现象是「表里前几个对、后面开始乱」，"
                "而且跟扫描顺序有关。指针变量**单独留一个**，别复用")

        # ---- IA9 同一指针多表共用
        if e["store_kind"] and e["store_kind"] != "CONST":
            key = e["store_kind"] + ("" if e["store_idx"] is None
                                     else str(e["store_idx"]))
            if store_count.get(key, 0) > 1:
                add("IA9", "WARN",
                    f"{tag}：`{store_name(e)}` 被 {store_count[key]} 个表共用",
                    "同一个指针变量给两张表用，谁后建谁生效——两张表交替执行时"
                    "会互相把对方的基址踩掉。每张表一个指针，或者每次用之前重建")

    # ---- IA10 汇总
    rows = []
    used = {}
    for e in entries:
        if e["bad"] or e["base_off"] is None or not e["count"] or not e["width"]:
            rows.append(f"  {_pad(e['name'], 12)}→ 认不出，未计入")
            continue
        wb = WIDTH[e["width"]]
        step = e["step"] if e["step_given"] else wb
        end = e["base_off"] + (e["count"] - 1) * step + wb
        ar = e["area"] or "?"
        used[ar] = max(used.get(ar, 0), end)
        mine = [f for f in findings
                if f["msg"].startswith(f"第 {e['line']} 行")]
        sev = "干净"
        ne = sum(1 for f in mine if f["severity"] == "ERROR")
        nw = sum(1 for f in mine if f["severity"] == "WARN")
        if ne or nw:
            sev = " / ".join(x for x in (
                f"ERROR {ne} 条" if ne else "", f"WARN {nw} 条" if nw else "") if x)
        rows.append(f"  {_pad(e['name'], 12)}→ {ar} 区 第 {e['base_off']}~{end - 1} "
                    f"字节（{e['count']} 个 {WIDTH_LABEL[e['width']]}；{sev}）")
    if rows:
        add("IA10", "INFO",
            f"共 {len(entries)} 个指针",
            "每个指针实际覆盖的字节区间：\n" + "\n".join(rows))

    return findings, blind


# ---------------------------------------------------------------- 渲染
def render_map() -> str:
    L = ["间接寻址（指针）速查（离线）", "=" * 56, ""]

    L += ["一、指针存在哪（只有三处）"]
    for k, v in PTR_STORE_OK.items():
        L.append(f"  {_pad(k, 6)}{v}")
    L.append("    **AC0 不在这个列表里**——官方只列 AC1、AC2、AC3")
    L.append("    存指针必须是**双字**：VD / LD；VW、VB 装不下 32 位地址")

    L += ["", "二、指针能指向哪（十个区）"]
    L.append("  能：I、Q、V、M、S、AI、AQ、SM、T（仅当前值）、C（仅当前值）")
    L.append("  不能：**HC、L、累加器存储区**，以及**任何单个位**")
    L.append("    注意对称陷阱：**L 可以存指针，但指针不能指向 L**")

    L += ["", "三、偏移步长（跟着访问宽度走）"]
    L.append("  访问**字节**          → 指针 +1")
    L.append("  访问**字 / T、C 当前值** → 指针 +2")
    L.append("  访问**双字**          → 指针 +4")

    L += ["", "四、建指针的写法"]
    L.append("  MOVD  &VB100, VD100    // 取 VB100 的地址，存进 VD100 当指针")
    L.append("  MOVD  *VD100, VD200    // 把指针指向的双字搬到 VD200")
    L.append("  **必须用 MOVD**；MOVW / MOVB 会把地址截断")

    L += ["", "五、三种常见写法"]
    L.append("  数据表：基址 + 索引 × 宽度，索引 0 起、到 个数−1")
    L.append("  配方表：每个配方 N 字节，配方号 × N 加到基址上")
    L.append("  地址偏移：一个 VD 存基址、另一个 VD 存偏移量，两者相加后引用")
    L.append("    第三种最容易越界——**偏移量是没有上限的**，只有你给的范围")

    L += ["", "六、越界为什么难查"]
    L.append("  指针越界**不报错、不亮灯、不进 PLC 信息**，读到的是隔壁变量的字节。")
    L.append("  现象是「前几个值对、后面开始乱」，或者「值有数但跟现场对不上」。")
    L.append("  所以先算 `基址 + (个数−1) × 步长 + 宽度` 有没有超过区上限。")

    L += ["", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [ln.rstrip().replace("**", "") for ln in L]
    return "\n".join(ln.rstrip() for ln in L)


def render_codes() -> str:
    L = ["指针核对检查码（IA 系列，共 11 条）", "=" * 56, ""]
    for c in CHECK_CODES:
        sev, title = CODE_TITLE[c]
        L.append(f"  {_pad(c, 6)}{_pad(sev, 7)}{title}")
    L.append("")
    L.append("  退出码：0 查了且干净 / 1 有 ERROR 或 WARN /")
    L.append("          2 没查出问题但有盲区（**不是通过**）/ 3 输入错")
    return "\n".join(ln.rstrip() for ln in L)


_DEMO_ROWS = [
    # 名称, 指针存放, 创建指令, 目标区, 基址, 宽度, 偏移, 个数, 区上限, 兼作数据
    ["配方表", "VD100", "MOVD", "V", "VB100", "D", "+4", "5", "", "否"],
    ["配方表2", "AC0", "MOVD", "V", "VB200", "W", "+2", "4", "", "否"],
    ["索引表", "VW300", "MOVW", "V", "VB300", "B", "+1", "8", "", "否"],
    ["计数表", "VD400", "MOVD", "V", "VB400", "B", "+2", "8", "", "否"],
    ["高速计数", "VD500", "MOVD", "HC", "HC0", "D", "+4", "2", "", "否"],
    ["局部表", "LD0", "MOVD", "L", "LB0", "B", "+1", "8", "", "否"],
    ["位表", "VD600", "MOVD", "V", "V0.0", "B", "+1", "8", "", "否"],
    ["定时器表", "VD700", "MOVD", "T", "T5", "D", "+4", "2", "", "否"],
    ["越界表", "VD800", "MOVD", "V", "VB8180", "D", "+4", "16", "8192", "否"],
    ["复用表", "VD900", "MOVD", "V", "VB900", "W", "+2", "4", "", "是"],
    ["共用表A", "VD950", "MOVD", "V", "VB950", "W", "+2", "4", "", "否"],
    ["共用表B", "VD950", "MOVD", "V", "VB970", "W", "+2", "4", "", "否"],
    ["缺列表", "VD990", "MOVD", "V", "VB990", "", "", "", "", "否"],
]
for _r in _DEMO_ROWS:
    assert len(_r) == 10, _r

DEMO = HEADER + "\n" + "\n".join(",".join(r) for r in _DEMO_ROWS) + "\n"


def render_check(findings, blind, fw: str, cpu: str) -> str:
    L = ["指针（间接寻址）核对", "=" * 56, ""]
    if fw or cpu:
        L.append(f"  固件/型号：{fw or '—'} / {cpu or '—'}")
        L.append("")
    errs = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    infos = [f for f in findings if f["severity"] == "INFO"]
    if errs:
        L.append(f"  查出 {len(errs)} 条：")
        for f in errs:
            L.append(f"  {_pad(f['code'], 6)}{_pad(f['severity'], 7)}{f['msg']}")
            for ln in f["hint"].split("\n"):
                L.append(f"        → {ln}" if not ln.startswith("  ") else f"    {ln}")
        L.append("")
    else:
        L.append("  没有查出问题。")
        L.append("")
    if infos:
        for f in infos:
            L.append(f"  {_pad(f['code'], 6)}{_pad(f['severity'], 7)}{f['msg']}")
            for ln in f["hint"].split("\n"):
                L.append(f"        → {ln}" if not ln.startswith("  ") else f"    {ln}")
        L.append("")
    if blind:
        L.append(f"  这次没条件查的 {len(blind)} 处：")
        for b in blind:
            L.append(f"    · {b}")
        L.append("")
    L.append("边界（永远成立，不算盲区）：")
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(ln.rstrip() for ln in L)


def render_calc(e, fw: str, cpu: str) -> str:
    L = ["单个指针快速判定", "=" * 56, ""]
    findings, blind = judge([e], fw, cpu)
    errs = [f for f in findings if f["severity"] in ("ERROR", "WARN")]
    if not errs:
        L.append("  这一条没查出问题。")
    for f in errs:
        L.append(f"  {_pad(f['code'], 6)}{_pad(f['severity'], 7)}{f['msg']}")
        L.append(f"        → {f['hint']}")
    if e["base_off"] is not None and e["count"] and e["width"]:
        wb = WIDTH[e["width"]]
        step = e["step"] if e["step_given"] else wb
        end = e["base_off"] + (e["count"] - 1) * step + wb
        L.append("")
        L.append(f"  基址 {e['base_off']} + ({e['count']} − 1) × {step} + {wb} "
                 f"= 第 {end} 字节")
    if blind:
        L.append("")
        L.append("  这次没条件查的：")
        for b in blind:
            L.append(f"    · {b}")
    return "\n".join(ln.rstrip() for ln in L)


def render_offs(width: str, count: int) -> str:
    wb = WIDTH[width]
    L = [f"偏移换算：宽度 {WIDTH_LABEL[width]}（{wb} 字节）× {count} 个", "=" * 56, ""]
    L.append(f"  每个元素加：+{wb}")
    L.append(f"  第 1 个在：基址 + 0")
    L.append(f"  第 {count} 个在：基址 + {(count - 1) * wb}")
    L.append(f"  整段占：{count * wb} 字节（第 {wb * count - 1} 个字节是最后一个）")
    L.append("")
    L.append("  **别把「个数」当「字节数」**：8 个双字是 32 字节，不是 8 字节。")
    return "\n".join(ln.rstrip() for ln in L)


# ---------------------------------------------------------------- 读表
def load_rows(text: str):
    text = text.lstrip("\ufeff")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ","
    for cand in (",", "\t", ";"):
        if cand in first:
            delim = cand
            break
    rdr = csv.DictReader(io.StringIO(text), delimiter=delim)
    rows = []
    for i, r in enumerate(rdr, 2):
        rows.append((i, {(k or "").strip(): (v or "") for k, v in r.items()}))
    return rows


def run_check(path: str, fw: str, cpu: str):
    p = Path(path)
    if not p.exists():
        return 3, f"找不到文件：{path}"
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gbk", errors="replace")
    rows = load_rows(text)
    if not rows:
        return 3, "表是空的"
    head = set(rows[0][1].keys())
    need = {h.strip() for h in HEADER.split(",")}
    miss = need - head
    if miss:
        return 3, ("表头缺列：" + "、".join(sorted(miss)) +
                   "\n需要的列是：" + HEADER)
    entries = [build_entry(r, i) for i, r in rows]
    findings, blind = judge(entries, fw, cpu)
    return None, (findings, blind, entries)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="S7-200 SMART 间接寻址（指针）核对（离线）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="指针规则速查")
    sub.add_parser("codes", help="列出 IA0~IA10")
    sub.add_parser("demo", help="输出一份故意留错的指针表 CSV")

    pc = sub.add_parser("calc", help="单个指针快速判定")
    pc.add_argument("--store", default="", help="指针存放：VD100 / AC1")
    pc.add_argument("--create", default="", help="创建指令：MOVD / MOVW")
    pc.add_argument("--area", default="", help="目标区：V / M / T / HC")
    pc.add_argument("--base", default="", help="基址：VB100 / T5")
    pc.add_argument("--width", default="", help="访问宽度：B / W / D / REAL")
    pc.add_argument("--step", default="", help="偏移：+1 / +2 / +4")
    pc.add_argument("--count", default="", help="元素个数")
    pc.add_argument("--limit", default="", help="区上限（字节）")
    pc.add_argument("--dual", default="", help="兼作数据：是/否")
    pc.add_argument("--fw", default="", help="固件代次：V2.7 / V2.8 / V3.0")
    pc.add_argument("--cpu", default="", help="型号：SR40 / ST60")
    pc.add_argument("--json", action="store_true")

    po = sub.add_parser("offs", help="偏移换算")
    po.add_argument("--width", default="D", help="访问宽度：B / W / D / REAL")
    po.add_argument("--count", type=int, default=8, help="元素个数")

    pk = sub.add_parser("check", help="核对指针表 CSV")
    pk.add_argument("file", help="指针表 CSV（存放处、基址、步长、指向区）")
    pk.add_argument("--fw", default="", help="固件代次：V2.7 / V2.8 / V3.0")
    pk.add_argument("--cpu", default="", help="型号：SR40 / ST60")
    pk.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "map":
        print(render_map())
        return 0
    if a.cmd == "codes":
        print(render_codes())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if a.cmd == "offs":
        w = parse_width(a.width)
        if w is None:
            print(f"访问宽度认不出：{a.width}（写 B / W / D / REAL）", file=sys.stderr)
            return 3
        print(render_offs(w, a.count))
        return 0
    if a.cmd == "calc":
        row = {"名称": "calc", "指针存放": a.store, "创建指令": a.create,
               "目标区": a.area, "基址": a.base, "访问宽度": a.width,
               "偏移": a.step, "元素个数": a.count, "区上限": a.limit,
               "兼作数据": a.dual}
        e = build_entry(row, 1)
        findings, blind = judge([e], a.fw, a.cpu)
        if a.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render_calc(e, a.fw, a.cpu))
        if any(f["severity"] == "ERROR" for f in findings):
            return 1
        if any(f["severity"] == "WARN" for f in findings):
            return 1
        return 2 if blind else 0

    if a.cmd == "check":
        rc, res = run_check(a.file, a.fw, a.cpu)
        if rc is not None:
            print(res, file=sys.stderr)
            return rc
        findings, blind, entries = res
        if a.json:
            print(json.dumps({"findings": findings, "blind": blind, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(render_check(findings, blind, a.fw, a.cpu))
        if any(f["severity"] in ("ERROR", "WARN") for f in findings):
            return 1
        return 2 if blind else 0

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
