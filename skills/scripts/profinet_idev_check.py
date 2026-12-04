#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""profinet_idev_check.py — PROFINET IO 智能设备（I-device）传输区组态核对（纯离线）。

为什么值得单做一个：`profinet_map.py` 只管**控制器视角**——把 S7-200 SMART 当主站
去连别人的站。而把 SMART 自己配成**智能设备（I-device）**交给上位 PLC 用，是另一套
组态，包内此前完全空白。这一层有三个坑，全部可以直接算出来：

  1. **地址是反的**。官方原话：「控制器的 IB128 对应 IO 设备的 QB1152，控制器的
     QB128 对应 IO 设备的 IB1152」。也就是说**设备输入区收的是控制器输出区**。
     凭直觉「输入对输入」去接线，程序里读到的永远是 0，而且没有任何报错。
  2. **设备侧地址不能改，只能改长度**。输入永远从 I1152.0 起、输出永远从 Q1152.0 起，
     各 128 字节。多台 SMART 做智能设备时，每台的传输区都从 IB1152/QB1152 开始——
     区分它们的是**控制器侧的设备编号（1~8）**，不是设备侧地址。
     所以「两台设备的传输区地址撞了」不是错误，而「控制器侧算错块」才是。
  3. **IB1152 寻址无效**。这是官方论坛里反复出现的同一个问题。可算的那一半是：
     软件/固件没到 V2.5、用了经济型 CR（无以太网口）、组态长度不够、地址越界。

它查这些（J 系列，共 18 条）：
  J0  ERROR  行认不出（方向 / 字节数）
  J1  ERROR  传输区条目数超过 8
  J2  ERROR  输入总和超过 128 字节
  J3  ERROR  输出总和超过 128 字节
  J4  ERROR  单个传输区 0 字节或超过 128 字节
  J5  ERROR  设备侧地址与向导累计位置不一致（或方向与地址区不符）
  J6  ERROR  设备侧地址越过 I1279.7 / Q1279.7
  J7  ERROR  控制器侧地址方向反了（交叉映射搞反，读到的永远是 0）
  J8  ERROR  控制器侧偏移与设备侧偏移不一致
  J9  ERROR  控制器侧地址不在该设备编号的 128 字节块内 / 编号不在 1~8
  J10 ERROR  控制器侧地址落进本地过程映像区（I0~I127 / Q0~Q127）
  J11 ERROR  软件或固件低于 V2.5（该代不支持 I-Device）
  J12 ERROR  经济型 CR 型号（无以太网端口，不支持任何以太网通信）
  J13 ERROR  上位 IO 控制器多于 1 个
  J14 ERROR  下级 IO 设备多于 8 台
  J15 ERROR  控制器侧模块数多于 64
  J16 INFO   没填控制器侧地址，只核了设备侧
  J17 ERROR  同一设备同一方向两条传输区地址区间重叠

用法：
  python profinet_idev_check.py map
  python profinet_idev_check.py demo
  python profinet_idev_check.py calc --in 10,4 --out 10 --number 2
  python profinet_idev_check.py check 传输区.csv [--sw V2.5] [--fw V2.5] [--model ST60]
  python profinet_idev_check.py check 传输区.csv --upper 1 --lower 3 --modules 12 --json

CSV 列（一行一个传输区条目，表头可用中文别名，顺序随意）：
  device / 设备 / 站名        选填；单设备可不填，多设备必填（按它分组算预算）
  number / 设备编号 / 站号    选填，1~8（控制器侧编号，官方不可修改）
  model / 型号                选填（也可用 --model 整表给一次）
  sw / 软件 / 组态软件         选填：V2.5 / V2.4 …
  fw / 固件 / 固件版本         选填：V2.5 / V3.1 …
  dir / 方向 / 类型           必填：输入 / 输出（也认 in/out、I/Q、读/写）
  name / 传输区 / 名称 / 条目  选填，只做展示
  bytes / 字节数 / 长度 / 大小 必填
  dev_addr / 设备侧地址 / 本地地址   选填：I1152.0 / IB1152 / Q1152.0
  ctl_addr / 控制器侧地址 / 主站地址 选填：Q128.0 / I128.0

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区；3 输入错。

边界：**PROFINET 传输区组态离线读不到**（`.smart` 的 zlib 明文里没有这一层），
      所以这张表必须由人从「PROFINET 向导 → 传输区」抄过来，本工具不猜。
      G2（V3.x）的 I-Device 过程映像基址与传输区上限官方此页未列，本工具按传统型
      （ST/SR20~60）口径推算并标盲区；IRT（等时同步）、更新时间最小值均无公式，不判。
      GSDML 文件由向导导出，本工具不生成也不解析；上位控制器（S7-1200/1500）侧的
      组态不在本包能力内，只核对两边地址的对应关系。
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

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# ---- 官方口径（西门子下载中心「S7-200 SMART PROFINET 通信概述」+ 官方找答案） ----
PROC_BASE = 1152          # 设备侧过程映像基址：输入 I1152.0、输出 Q1152.0
IDEV_BYTES = 128          # 每方向 128 字节
MAX_AREAS = 8             # 向导里最多 8 个传输区条目
CTL_BASE = 128            # 控制器侧第 1 台设备的块基址
CTL_BLOCK = 128           # 每台设备占 128 字节
MAX_DEV_NUM = 8           # 设备编号 1~8，不可修改
MAX_MODULES = 64          # 控制器角色最大模块数
MAX_LOWER = 8             # 带下级 IO 系统时最多 8 台下级设备
MAX_UPPER = 1             # I-Device 只支持 1 个上位 IO 控制器
MIN_VER = (2, 5)          # I-Device 需 V2.5（软件 + 固件）

STD_MODELS = ("ST20", "SR20", "ST30", "SR30", "ST40", "SR40", "ST60", "SR60",
              "ST32", "SR24")           # ST32 / SR24 是 G2 代的标准型
CR_MODELS = ("CR20", "CR30", "CR40", "CR60")
G2_FW = (3, 0)

FIELDS = {
    "device": ("device", "设备", "站名", "设备名", "名称站"),
    "number": ("number", "设备编号", "站号", "编号", "device number"),
    "model": ("model", "型号", "cpu", "cpu型号"),
    "sw": ("sw", "软件", "组态软件", "软件版本"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "dir": ("dir", "方向", "类型", "输入输出", "方向类型"),
    "name": ("name", "传输区", "名称", "条目", "条目名"),
    "bytes": ("bytes", "字节数", "长度", "大小", "字节"),
    "dev_addr": ("dev_addr", "设备侧地址", "本地地址", "设备地址", "从站地址"),
    "ctl_addr": ("ctl_addr", "控制器侧地址", "主站地址", "控制器地址", "plc地址"),
}

RE_ADDR = re.compile(r"^([IQ])B?(\d{1,4})(?:\.([0-7]))?$")
RE_VER = re.compile(r"(\d+)(?:[.](\d+))?")
RE_NUM = re.compile(r"(\d+(?:\.\d+)?)")

IN_WORDS = ("输入", "in", "input", "i", "读", "收", "inputarea")
OUT_WORDS = ("输出", "out", "output", "o", "q", "写", "发", "outputarea")


# ---------------------------------------------------------------- 基础解析
def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def parse_addr(text: str) -> tuple[str, int, int] | None:
    """I1152.0 / IB1152 / Q1279.7 → ('I', 1152, 0)。认不出返回 None。"""
    s = (text or "").strip().upper().replace(" ", "").replace("．", ".").replace("，", "")
    if not s:
        return None
    m = RE_ADDR.match(s)
    if not m:
        return None
    return m.group(1), int(m.group(2)), int(m.group(3) or 0)


def parse_ver(text: str) -> tuple[int, int] | None:
    """V2.5 → (2,5)；V3 → (3,0)；认不出返回 None。"""
    s = (text or "").strip().upper().replace(" ", "")
    if not s:
        return None
    m = RE_VER.search(s.replace("V", ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def parse_bytes(text: str) -> int | None:
    """10 / 10字节 / 10 B → 10。非整数、0、负数返回 None。"""
    s = (text or "").strip()
    if not s:
        return None
    m = RE_NUM.search(s)
    if not m:
        return None
    v = float(m.group(1))
    if v <= 0 or v != int(v):
        return None
    return int(v)


def norm_dir(text: str) -> str | None:
    s = (text or "").strip().lower().replace(" ", "").replace("区", "")
    if not s:
        return None
    if s in IN_WORDS or "输入" in s:
        return "输入"
    if s in OUT_WORDS or "输出" in s:
        return "输出"
    return None


def norm_model(text: str) -> str | None:
    up = (text or "").upper().replace(" ", "").replace("-", "")
    for m in STD_MODELS + CR_MODELS:
        if m in up:
            return m
    return None


def ver_txt(v: tuple[int, int] | None) -> str:
    return "—" if v is None else f"V{v[0]}.{v[1]}"


def area_span(kind: str, start: int, nbytes: int) -> str:
    """('I', 1152, 10) → 'I1152.0 ~ I1161.7'。"""
    if nbytes <= 0:
        return "—"
    return f"{kind}{start}.0 ~ {kind}{start + nbytes - 1}.7"


def ctl_base_of(number: int | None) -> int | None:
    """设备编号 n → 控制器侧 128 字节块基址（1→128，2→256，…，8→1024）。"""
    if number is None or not 1 <= number <= MAX_DEV_NUM:
        return None
    return CTL_BASE + CTL_BLOCK * (number - 1)


# ---------------------------------------------------------------- 读入
def load_rows(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "传输区表是空的"
    raw = list(csv.DictReader(text.splitlines()))
    if not raw:
        return [], "传输区表没有数据行（只有表头？）"
    out: list[dict] = []
    for i, row in enumerate(raw, start=2):
        dir_raw = _pick(row, "dir")
        bytes_raw = _pick(row, "bytes")
        if not dir_raw and not bytes_raw and not _pick(row, "dev_addr"):
            continue                      # 空行跳过，不算错
        num_raw = _pick(row, "number")
        number = None
        if num_raw:
            m = RE_NUM.search(num_raw)
            number = int(float(m.group(1))) if m else None
        out.append({
            "line": i,
            "device": _pick(row, "device"),
            "number": number,
            "number_raw": num_raw,
            "model": norm_model(_pick(row, "model")),
            "sw": parse_ver(_pick(row, "sw")),
            "fw": parse_ver(_pick(row, "fw")),
            "dir_raw": dir_raw,
            "dir": norm_dir(dir_raw),
            "name": _pick(row, "name"),
            "bytes_raw": bytes_raw,
            "bytes": parse_bytes(bytes_raw),
            "dev_addr_raw": _pick(row, "dev_addr"),
            "dev_addr": parse_addr(_pick(row, "dev_addr")),
            "ctl_addr_raw": _pick(row, "ctl_addr"),
            "ctl_addr": parse_addr(_pick(row, "ctl_addr")),
        })
    if not out:
        return [], "传输区表里没有一行填了方向或字节数"
    return out, None


def group_rows(rows: list[dict]) -> dict[str, list[dict]]:
    """按设备分组；单设备不填设备名时归到「(本机)」。"""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        key = r["device"] or "(本机)"
        groups.setdefault(key, []).append(r)
    return groups


def _first(grp: list[dict], key: str):
    for r in grp:
        if r[key] is not None:
            return r[key]
    return None


# ---------------------------------------------------------------- 核对
BOUNDARY = [
    "PROFINET 传输区组态离线读不到（.smart 的 zlib 明文里没有这一层），"
    "所以这张表必须由人从「PROFINET 向导 → 传输区」抄过来，本工具不猜",
    "设备侧起始地址由向导自动分配，用户只能改长度，不能改起始地址",
    "传输区只定义「交换哪些字节」，不改变程序里的变量与符号；符号名归 symbol_audit.py",
    "GSDML 文件由向导导出，本工具不生成也不解析",
    "上位控制器（S7-1200/1500）侧的组态不在本包能力内，本工具只核对两边地址的对应关系",
]

CHECK_CODES = ["J0", "J1", "J2", "J3", "J4", "J5", "J6", "J7", "J8",
               "J9", "J10", "J11", "J12", "J13", "J14", "J15", "J16", "J17"]


def check(rows: list[dict], cfg: dict) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    groups = group_rows(rows)

    # ---------------- 逐台设备 ----------------
    for dev, grp in groups.items():
        # 该台 CPU 的型号/软件/固件（行内优先，其次命令行，整台取第一个非空）
        model = _first(grp, "model") or cfg.get("model")
        sw = _first(grp, "sw") or cfg.get("sw")
        fw = _first(grp, "fw") or cfg.get("fw")
        number = _first(grp, "number")

        # J12 经济型 CR：无以太网端口，任何以太网通信都不支持，PROFINET 更无从谈起
        if model in CR_MODELS:
            add("J12", "ERROR", dev,
                f"型号 {model} 是经济型，**没有以太网端口**",
                "官方：CPU CR20s/CR30s/CR40s/CR60s 无以太网端口，不支持与以太网通信"
                "相关的所有功能。要作 PROFINET 智能设备必须换成标准型 ST/SR",
                basis="official", conf="确定")
        elif model is None:
            blind.append(f"{dev} 没给 CPU 型号，J12（经济型无以太网）未判")

        # J11 版本门槛：软件与固件都要 V2.5
        for label, v, opt in (("组态软件", sw, "--sw"), ("CPU 固件", fw, "--fw")):
            if v is None:
                blind.append(f"{dev} 没给{label}版本，J11（V2.5 门槛）的这一半未判"
                             f"（可用 {opt} 整表给一次）")
            elif v < MIN_VER:
                add("J11", "ERROR", dev,
                    f"{label}是 {ver_txt(v)}，低于 I-Device 要求的 {ver_txt(MIN_VER)}",
                    "官方：S7-200 SMART 在 **V2.5 版本（硬件和软件）** 才增加标准型 CPU "
                    "支持 PROFINET IO 智能设备的功能。V2.4 及以下只能作 IO 控制器。"
                    "升到 V2.5 后重新组态并重新下载；固件升级要连 CPU 做",
                    basis="official", conf="确定")
        if fw is not None and fw >= G2_FW:
            blind.append(f"{dev} 的固件是 {ver_txt(fw)}（G2 代），官方 PROFINET 概述页只给了"
                         f"传统型 ST/SR20~60 的数字；本工具按传统型口径（I{PROC_BASE}.0 / "
                         f"Q{PROC_BASE}.0 起各 {IDEV_BYTES} 字节）推算，G2 上可能不同，"
                         "务必到目标版本手册核")

        # J0 行认不出
        usable: list[dict] = []
        for r in grp:
            subj = f"{dev} 第 {r['line']} 行"
            bad = False
            if r["dir"] is None:
                add("J0", "ERROR", subj,
                    f"方向认不出：{r['dir_raw'] or '(空)'}",
                    "写「输入」或「输出」（也认 in/out、I/Q、读/写）；"
                    "方向认不出时这一整行都不参与预算与地址核对")
                bad = True
            if r["bytes"] is None:
                add("J0", "ERROR", subj,
                    f"字节数认不出：{r['bytes_raw'] or '(空)'}",
                    "写正整数，如 10、32；0、小数、空都会被跳过")
                bad = True
            if not bad:
                usable.append(r)

        if not usable:
            continue

        # J1 条目数
        if len(usable) > MAX_AREAS:
            add("J1", "ERROR", dev,
                f"传输区条目 {len(usable)} 个，超过官方上限 {MAX_AREAS} 个",
                "官方：PROFINET 向导中组态时**最多可以添加八个条目传输区**。"
                "条目超过 8 个时软件里根本加不上去——把同类数据合并成一个长传输区，"
                "在程序里按偏移拆开用",
                basis="official", conf="确定")

        # J4 单个传输区
        for r in usable:
            if r["bytes"] > IDEV_BYTES:
                add("J4", "ERROR", f"{dev} 第 {r['line']} 行",
                    f"单个传输区 {r['bytes']} 字节，超过每方向总容量 {IDEV_BYTES} 字节",
                    "一个传输区就吃满全部预算是不可能的；拆成多个条目，"
                    "或改用别的交换方式（GET/PUT）",
                    basis="official", conf="确定")

        # J2 / J3 总和
        in_sum = sum(r["bytes"] for r in usable if r["dir"] == "输入")
        out_sum = sum(r["bytes"] for r in usable if r["dir"] == "输出")
        if in_sum > IDEV_BYTES:
            add("J2", "ERROR", dev,
                f"输入总和 {in_sum} 字节，超过官方上限 {IDEV_BYTES} 字节",
                "官方：这八个条目数据量总和，输入不能超过 128 个字节。"
                "减掉不必要的过程值，或把只用于诊断的量改成用标志位打包",
                basis="official", conf="确定")
        if out_sum > IDEV_BYTES:
            add("J3", "ERROR", dev,
                f"输出总和 {out_sum} 字节，超过官方上限 {IDEV_BYTES} 字节",
                "官方：这八个条目数据量总和，输出不能超过 128 个字节。"
                "把只写一次的参数改成上电握手一次，别每周期都传",
                basis="official", conf="确定")

        # J5 / J6 设备侧地址
        cursor = {"输入": PROC_BASE, "输出": PROC_BASE}
        spans: dict[str, list[tuple[int, int, int]]] = {"输入": [], "输出": []}
        for r in usable:
            d = r["dir"]
            want_kind = "I" if d == "输入" else "Q"
            start = cursor[d]
            if r["dev_addr"] is not None:
                kind, byte, bit = r["dev_addr"]
                if kind != want_kind:
                    add("J5", "ERROR", f"{dev} 第 {r['line']} 行",
                        f"方向是「{d}」，设备侧地址却写成 {r['dev_addr_raw']}",
                        f"设备侧输入区固定在 I{PROC_BASE}.0 起、输出区固定在 "
                        f"Q{PROC_BASE}.0 起，两者是分开的两段，不能互换",
                        basis="official", conf="确定")
                else:
                    start = byte
                    if byte != cursor[d] or bit != 0:
                        add("J5", "ERROR", f"{dev} 第 {r['line']} 行",
                            f"设备侧地址 {r['dev_addr_raw']}，按向导顺序应是 "
                            f"{want_kind}{cursor[d]}.0",
                            f"官方：设备侧起始地址由向导自动分配，用户只能改长度。"
                            f"同一方向的条目按顺序从 {want_kind}{PROC_BASE}.0 起累加，"
                            "中间不留空档——地址写错说明这张表不是从向导里抄的",
                            basis="official", conf="确定")
            end = start + r["bytes"] - 1
            # 只在**表里明确写了、且方向对得上**的设备侧地址时才报 J6。没写地址的行由
            # J2/J3 按总和判；方向写错的行由 J5 判——两处都报等于同一件事说两遍。
            if r["dev_addr"] is not None and r["dev_addr"][0] == want_kind \
                    and end > PROC_BASE + IDEV_BYTES - 1:
                add("J6", "ERROR", f"{dev} 第 {r['line']} 行",
                    f"设备侧 {want_kind}{start}.0 起 {r['bytes']} 字节，"
                    f"末字节 {want_kind}{end}.7 越过 {want_kind}"
                    f"{PROC_BASE + IDEV_BYTES - 1}.7",
                    f"官方：过程映像区只有 {want_kind}{PROC_BASE}.0 至 "
                    f"{want_kind}{PROC_BASE + IDEV_BYTES - 1}.7，共 {IDEV_BYTES} 字节。"
                    "程序里访问越界地址会编译报「存储器寻址范围无效」",
                    basis="official", conf="确定")
            cursor[d] = max(cursor[d], end + 1)
            spans[d].append((start, end, r["line"]))

        # J17 同一方向区间重叠
        for d, lst in spans.items():
            lst = sorted(lst)
            for a, b in zip(lst, lst[1:]):
                if b[0] <= a[1]:
                    add("J17", "ERROR", dev,
                        f"「{d}」第 {a[2]} 行与第 {b[2]} 行地址区间重叠",
                        f"两条传输区落在同一段过程映像上，后写的会覆盖先写的。"
                        f"同一方向的条目必须首尾相接，不能交叠",
                        basis="observed", conf="确定")

        # ---------------- 控制器侧 ----------------
        if number is not None and not 1 <= number <= MAX_DEV_NUM:
            add("J9", "ERROR", dev,
                f"设备编号 {number}，超出官方范围 1~{MAX_DEV_NUM}",
                "官方：设备编号范围 1-8（**不可修改**）。编号决定了控制器侧占哪一段 "
                "128 字节，超出范围软件里也选不上",
                basis="official", conf="确定")
        base = ctl_base_of(number)

        has_ctl = [r for r in usable if r["ctl_addr"] is not None]
        if not has_ctl:
            if base is not None:
                add("J16", "INFO", dev,
                    f"{len(usable)} 条传输区都没填控制器侧地址",
                    f"设备侧核完了；控制器侧（第 {number} 号设备占 "
                    f"{base}~{base + CTL_BLOCK - 1} 字节）的对应关系没核。"
                    "补上「控制器侧地址」列就能查交叉映射与偏移",
                    basis="official")
            if number is None:
                blind.append(f"{dev} 没给设备编号，J9/J10（控制器侧 128 字节块）未判")
        else:
            for r in usable:
                subj = f"{dev} 第 {r['line']} 行"
                if r["ctl_addr"] is None:
                    continue
                kind, byte, bit = r["ctl_addr"]
                ctl_kind = "Q" if r["dir"] == "输入" else "I"
                # J7 交叉映射：设备输入 ← 控制器输出；设备输出 → 控制器输入
                if kind != ctl_kind:
                    add("J7", "ERROR", subj,
                        f"方向是「{r['dir']}」，控制器侧却写成 {r['ctl_addr_raw']}",
                        "官方：控制器的 IB128 对应 IO 设备的 QB1152，控制器的 QB128 "
                        "对应 IO 设备的 IB1152——**是交叉的**。设备输入区收的是控制器"
                        "输出区的数据。按「输入对输入」接，程序里读到的永远是 0，"
                        "而且没有任何报错",
                        basis="official", conf="确定")
                # J10 落进本地过程映像
                if byte < CTL_BASE:
                    add("J10", "ERROR", subj,
                        f"控制器侧地址 {r['ctl_addr_raw']} 落在本地过程映像区"
                        f"（低于 {CTL_BASE}）",
                        f"官方：PROFINET 设备的过程映像从 I{CTL_BASE}.0 / Q{CTL_BASE}.0 "
                        f"起。{CTL_BASE} 以下是 CPU 本体与扩展模块的本地 I/O，"
                        "写在这里会跟实际点位打架",
                        basis="official", conf="确定")
                elif base is not None and not (base <= byte <= base + CTL_BLOCK - 1):
                    add("J9", "ERROR", subj,
                        f"控制器侧地址 {r['ctl_addr_raw']} 不在第 {number} 号设备的 "
                        f"128 字节块内（应是 {base}~{base + CTL_BLOCK - 1}）",
                        f"官方：每台设备占 128 字节，顺序递增——1 号 I{CTL_BASE}.0 起、"
                        f"2 号 I{CTL_BASE + CTL_BLOCK}.0 起……8 号 "
                        f"I{CTL_BASE + CTL_BLOCK * 7}.0 起。多台 SMART 做智能设备时，"
                        "设备侧地址都一样（都从 IB1152/QB1152 起），"
                        "**区分它们的是控制器侧这一段**",
                        basis="official", conf="确定")
                # J8 偏移一致。控制器侧地址方向已经反了的（J7）、或已经越界的（J9/J10），
                # 都不再叠一条——同一个错说两遍会让人以为有两个问题。
                # 注意两个方向的「合法前缀」是相反的：设备侧输入配 I、输出配 Q；
                # 控制器侧正好反过来。这里必须用 dev_kind 判设备侧，别复用 ctl_kind。
                dev_kind = "I" if r["dir"] == "输入" else "Q"
                in_block = base is not None and base <= byte <= base + CTL_BLOCK - 1
                if in_block and kind == ctl_kind and r["dev_addr"] is not None \
                        and r["dev_addr"][0] == dev_kind:
                    dev_off = r["dev_addr"][1] - PROC_BASE
                    ctl_off = byte - base
                    if dev_off != ctl_off:
                        add("J8", "ERROR", subj,
                            f"设备侧偏移 {dev_off}，控制器侧偏移 {ctl_off}，两者不等",
                            "两边是同一段数据的两个视角，偏移必须一一对应："
                            f"设备侧 I{PROC_BASE}.0 的第 k 字节 ↔ 控制器侧 "
                            f"Q{base}.0 的第 k 字节。偏移错开会导致数据整体串位",
                            basis="inferred", conf="高度可能")
            if number is None:
                blind.append(f"{dev} 没给设备编号，J9（控制器侧块）未判")

    # ---------------- 角色相关（全局） ----------------
    upper = cfg.get("upper")
    if upper is None:
        blind.append("没给上位 IO 控制器台数，J13 未判（可用 --upper 给）")
    elif upper > MAX_UPPER:
        add("J13", "ERROR", "上位控制器",
            f"上位 IO 控制器 {upper} 台，官方只支持 {MAX_UPPER} 台",
            "官方：I-Device 支持的 IO 控制器数为 1 个。要接两个上位控制器，"
            "得在控制器之间做数据转发，不能指望 SMART 同时被两个主站组态",
            basis="official", conf="确定")

    lower = cfg.get("lower")
    if lower is not None and lower > MAX_LOWER:
        add("J14", "ERROR", "下级 IO 设备",
            f"下级 IO 设备 {lower} 台，官方上限 {MAX_LOWER} 台",
            "官方：如果 S7-200 SMART CPU 作为带下级 PROFINET 系统的智能设备，"
            "支持的最大下级 IO 设备数为 8。超了只能分层——在下级再挂一层控制器",
            basis="official", conf="确定")

    modules = cfg.get("modules")
    if modules is not None and modules > MAX_MODULES:
        add("J15", "ERROR", "控制器侧模块",
            f"控制器角色下组态了 {modules} 个模块，官方上限 {MAX_MODULES} 个",
            "官方：IO 控制器角色最大模块数量 64。注意这是**控制器角色**的数字，"
            "不是智能设备角色的传输区数（那个是 8）",
            basis="official", conf="确定")

    return findings, blind


# ---------------------------------------------------------------- 报告
def device_summary(rows: list[dict], groups: dict[str, list[dict]]) -> list[dict]:
    """每台设备的预算汇总，给渲染用。"""
    out = []
    for dev, grp in groups.items():
        usable = [r for r in grp if r["dir"] and r["bytes"]]
        in_sum = sum(r["bytes"] for r in usable if r["dir"] == "输入")
        out_sum = sum(r["bytes"] for r in usable if r["dir"] == "输出")
        number = _first(grp, "number")
        base = ctl_base_of(number)
        out.append({
            "device": dev, "number": number,
            "areas": len(usable),
            "in_sum": in_sum, "out_sum": out_sum,
            "dev_in": area_span("I", PROC_BASE, in_sum) if in_sum else "—",
            "dev_out": area_span("Q", PROC_BASE, out_sum) if out_sum else "—",
            "ctl_in": area_span("Q", base, in_sum) if (base and in_sum) else "—",
            "ctl_out": area_span("I", base, out_sum) if (base and out_sum) else "—",
        })
    return out


def render(rows: list[dict], findings: list[dict], blind: list[str]) -> str:
    groups = group_rows(rows)
    stats = device_summary(rows, groups)
    L = ["PROFINET 智能设备（I-Device）传输区核对（离线）", "=" * 50,
         f"{len(stats)} 台设备、{len(rows)} 条传输区；发现 {len(findings)} 条"]

    if stats:
        L += ["", "预算与地址（设备侧固定，控制器侧按编号）"]
        head = [("设备", 10, False), ("编号", 4, True), ("条目", 4, True),
                ("输入", 10, True), ("输出", 10, True)]
        L.append("  " + " ".join(_pad(t, w, r) for t, w, r in head))
        for s in stats:
            L.append("  " + " ".join(_pad(t, w, rt) for t, w, rt in [
                (s["device"], 10, False),
                (str(s["number"]) if s["number"] is not None else "—", 4, True),
                (f"{s['areas']}/{MAX_AREAS}", 4, True),
                (f"{s['in_sum']}/{IDEV_BYTES}", 10, True),
                (f"{s['out_sum']}/{IDEV_BYTES}", 10, True)]))
        L.append("")
        for s in stats:
            L.append(f"  {s['device']}：")
            L.append(f"    设备侧  输入 {s['dev_in']}   输出 {s['dev_out']}")
            if s["ctl_in"] != "—" or s["ctl_out"] != "—":
                L.append(f"    控制器侧 输入(←设备输出) {s['ctl_out']}   "
                         f"输出(→设备输入) {s['ctl_in']}")
            else:
                L.append("    控制器侧 未核（缺设备编号或控制器侧地址）")

    if rows:
        L += ["", "传输区明细"]
        head = [("设备", 10, False), ("方向", 4, False), ("名称", 12, False),
                ("字节", 4, True), ("设备侧", 18, False), ("控制器侧", 18, False)]
        L.append("  " + " ".join(_pad(t, w, r) for t, w, r in head))
        # 设备侧地址没写时按向导的累计位置推——同一方向各自从 1152 起，互不干扰
        cursors: dict[str, dict[str, int]] = {}
        for r in rows:
            dev = r["device"] or "(本机)"
            cur = cursors.setdefault(dev, {"输入": PROC_BASE, "输出": PROC_BASE})
            if r["dir"] and r["bytes"]:
                want = "I" if r["dir"] == "输入" else "Q"
                if r["dev_addr"] is None:
                    devtxt = area_span(want, cur[r["dir"]], r["bytes"])
                elif r["dev_addr"][0] == want:
                    devtxt = area_span(want, r["dev_addr"][1], r["bytes"])
                else:
                    devtxt = f"{r['dev_addr_raw']}（方向不符）"
                cur[r["dir"]] += r["bytes"]
            else:
                devtxt = r["dev_addr_raw"] or "—"
            if r["ctl_addr"] and r["bytes"]:
                ctxt = area_span(r["ctl_addr"][0], r["ctl_addr"][1], r["bytes"])
            else:
                ctxt = r["ctl_addr_raw"] or "—"
            L.append("  " + " ".join(_pad(t, w, rt) for t, w, rt in [
                (r["device"] or "(本机)", 10, False),
                (r["dir"] or "?", 4, False),
                (r["name"] or "—", 12, False),
                (str(r["bytes"]) if r["bytes"] else "?", 4, True),
                (devtxt, 18, False),
                (ctxt, 18, False)]))

    if blind:
        L += ["", "没查到（盲区）："]
        L += [f"  · {b}" for b in blind]

    if not findings:
        L += ["", "没有发现问题。"]
    else:
        L += ["", f"发现 {len(findings)} 条："]
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            subj = f"{f['subject']}：" if f["subject"] else ""
            L.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}")
            if f.get("action"):
                L.append(f"          → {f['action']}")

    L += ["", "官方口径（S7-200 SMART PROFINET 通信概述 / 官方找答案）：",
          f"  · 软件与固件都要 **V2.5** 起才支持 I-Device；V2.4 起只支持作 IO 控制器",
          f"  · 传输区最多 **{MAX_AREAS} 个条目**；输入总和 ≤ {IDEV_BYTES} 字节、"
          f"输出总和 ≤ {IDEV_BYTES} 字节",
          f"  · 设备侧：输入 I{PROC_BASE}.0~I{PROC_BASE + IDEV_BYTES - 1}.7、"
          f"输出 Q{PROC_BASE}.0~Q{PROC_BASE + IDEV_BYTES - 1}.7（各 {IDEV_BYTES} 字节）",
          f"  · 控制器侧：设备编号 1~{MAX_DEV_NUM}（不可改），每台 {CTL_BLOCK} 字节，"
          f"1 号从 I{CTL_BASE}.0 起顺序递增",
          "  · 交叉映射：控制器 IB128 ↔ 设备 QB1152，控制器 QB128 ↔ 设备 IB1152",
          f"  · 上位 IO 控制器只支持 {MAX_UPPER} 个；带下级时下级设备 ≤ {MAX_LOWER} 台",
          "", "边界（永远成立，不算盲区）："]
    L += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def render_map() -> str:
    L = ["PROFINET 智能设备（I-Device）速查", "=" * 46, ""]
    L += ["一、两道门槛，缺一不可",
          f"  · **版本**：组态软件与 CPU 固件都要 {ver_txt(MIN_VER)} 起。",
          "    官方：S7-200 SMART 在 V2.5 版本（硬件和软件）增加标准型 CPU 支持",
          "    PROFINET IO 智能设备的功能；V2.4 起只支持作 **IO 控制器**。",
          "  · **型号**：只有标准型 ST/SR 支持。经济型 CR20s/CR30s/CR40s/CR60s",
          "    **无以太网端口**，官方明确「不支持与使用以太网通信相关的所有功能」。", ""]
    L += ["二、过程映像分区（I / Q 对称，单位字节）",
          f"  0    ~ {CTL_BASE - 1}      本地 I/O 与保留区（官方 PROFINET 页未细分，不列）",
          f"  {CTL_BASE}  ~ {PROC_BASE - 1}    IO **控制器**角色：1~{MAX_DEV_NUM} 号设备，"
          f"每台 {CTL_BLOCK} 字节，顺序递增",
          f"  {PROC_BASE} ~ {PROC_BASE + IDEV_BYTES - 1}   IO **智能设备**角色：本机那 "
          f"{IDEV_BYTES} 字节", ""]
    L += ["  控制器侧每台设备的块基址："]
    for n in range(1, MAX_DEV_NUM + 1):
        b = CTL_BASE + CTL_BLOCK * (n - 1)
        L.append(f"    {n} 号   I{b}.0 ~ I{b + CTL_BLOCK - 1}.7"
                 f"   /   Q{b}.0 ~ Q{b + CTL_BLOCK - 1}.7")
    L += ["", "三、交叉映射（最容易搞反的一条）",
          "  官方原话：控制器的 IB128 对应 IO 设备的 QB1152，",
          "            控制器的 QB128 对应 IO 设备的 IB1152。",
          "",
          "  ┌ 设备**输入**区 I1152  ← 收 ←  控制器**输出**区 Q128",
          "  └ 设备**输出**区 Q1152  → 发 →  控制器**输入**区 I128",
          "",
          "  按「输入对输入」接，程序里读到的永远是 0，而且**没有任何报错**。", ""]
    L += ["四、容量上限（六个数字别记混）",
          "  官方原话：在 PROFINET 向导中组态时最多可以添加**八个条目**传输区。",
          "            但是这八个条目数据量总和，输入不能超过 128 个字节，",
          "            输出不能超过 128 个字节。",
          f"  · 传输区条目数          ≤ {MAX_AREAS}",
          f"  · 输入总和              ≤ {IDEV_BYTES} 字节",
          f"  · 输出总和              ≤ {IDEV_BYTES} 字节",
          f"  · 控制器角色最大模块数   {MAX_MODULES}（这是控制器角色的数字，不是 {MAX_AREAS}）",
          f"  · 上位 IO 控制器          {MAX_UPPER} 个",
          f"  · 下级 IO 设备（带下级时）≤ {MAX_LOWER} 台", ""]
    L += ["五、多台 SMART 做智能设备时，地址怎么区分",
          "  设备侧：**每一台都从 IB1152 / QB1152 开始**，地址是一样的。",
          "  控制器侧：靠**设备编号 1~8** 分块，1 号占 I/Q128 起，2 号占 I/Q256 起……",
          "  → 所以「两台设备的传输区地址撞了」不是错误；算错控制器侧的块才是。", ""]
    L += ["六、「IB1152 寻址范围无效」的四个常见原因",
          "  1. 软件或固件没到 V2.5 —— 这一代根本没有 I1152 区。",
          "  2. 用了经济型 CR —— 没有以太网端口。",
          "  3. 向导里没组态传输区，或组态的长度不够（访问到已组态范围之外）。",
          "  4. 地址写成了别的段（例如把控制器侧的 I128 当成设备侧的 I1152）。",
          "  前两条是硬门槛，后两条本工具能直接查出来。", ""]
    L += ["七、边界"]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


class _BadInput(Exception):
    """`calc` 的参数值认不出。以前 `return` 一句错误文本、`main` 照样退 0——
    调用方看到的是「算成功了」，而同一个脚本的 `check` 路径对同一个坏值退 3。"""


def render_calc(args) -> str:
    def parse_list(text):
        if not text:
            return []
        out = []
        for part in re.split(r"[,，;；/\s]+", text.strip()):
            if not part:
                continue
            v = parse_bytes(part)
            out.append(v)
        return out

    ins = parse_list(args.inp)
    outs = parse_list(args.out)
    if not ins and not outs:
        return ("用法：--in 10,4 --out 10 [--number 2]\n"
                "  例：python profinet_idev_check.py calc --in 10,4 --out 10 --number 2")
    if any(v is None for v in ins + outs):
        raise _BadInput("字节数里有一项认不出（要正整数）")

    L = ["I-Device 传输区反算", "=" * 40, ""]
    L += [f"设备侧（固定从 I{PROC_BASE}.0 / Q{PROC_BASE}.0 起）"]
    for d, lst, kind in (("输入", ins, "I"), ("输出", outs, "Q")):
        cur = PROC_BASE
        for i, n in enumerate(lst, 1):
            L.append(f"  {d} #{i}  {n:3d} 字节   {area_span(kind, cur, n)}")
            cur += n
    total_in = sum(ins)
    total_out = sum(outs)
    L += ["",
          f"  输入合计 {total_in} / {IDEV_BYTES}（{_rest(IDEV_BYTES - total_in)}）",
          f"  输出合计 {total_out} / {IDEV_BYTES}（{_rest(IDEV_BYTES - total_out)}）",
          f"  条目合计 {len(ins) + len(outs)} / {MAX_AREAS}"]
    over = []
    if total_in > IDEV_BYTES:
        over.append(f"输入超 {total_in - IDEV_BYTES} 字节")
    if total_out > IDEV_BYTES:
        over.append(f"输出超 {total_out - IDEV_BYTES} 字节")
    if len(ins) + len(outs) > MAX_AREAS:
        over.append(f"条目超 {len(ins) + len(outs) - MAX_AREAS} 个")
    if over:
        L.append(f"  **超限**：{'；'.join(over)}")

    if args.number:
        n = args.number
        base = ctl_base_of(n)
        if base is None:
            return "\n".join(L + ["", f"设备编号 {n} 不在 1~{MAX_DEV_NUM}，官方不可修改"])
        L += ["", f"控制器侧（{n} 号设备，块基址 {base}）"]
        if total_out:
            L.append(f"  设备输出 → 控制器输入  {area_span('I', base, total_out)}")
        if total_in:
            L.append(f"  设备输入 ← 控制器输出  {area_span('Q', base, total_in)}")
        L.append(f"  该块可用 {base} ~ {base + CTL_BLOCK - 1}（{CTL_BLOCK} 字节）")
        L.append("  → 记住是**交叉**的：设备输入收的是控制器输出区的数据")
    return "\n".join(L)


def _rest(left: int) -> str:
    """剩余预算的写法：够用写「余 n」，超了写「超 n」，别让「余 -12」出现在报告里。"""
    return f"余 {left}" if left >= 0 else f"**超 {-left}**"


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """设备,设备编号,型号,软件,固件,方向,名称,字节数,设备侧地址,控制器侧地址
上料站,1,ST60,V2.5,V2.5,输入,状态字,10,I1152.0,Q128.0
上料站,1,ST60,V2.5,V2.5,输出,控制字,10,Q1152.0,I128.0
上料站,1,ST60,V2.5,V2.5,输入,实际值,4,I1162.0,Q138.0
上料站,1,ST60,V2.5,V2.5,输出,设定值,4,Q1162.0,I138.0
装配站,2,ST40,V2.5,V2.5,输入,状态字,60,I1152.0,Q256.0
装配站,2,ST40,V2.5,V2.5,输出,控制字,2,Q1152.0,I256.0
装配站,2,ST40,V2.5,V2.5,输入,扭矩,40,I1212.0,Q316.0
装配站,2,ST40,V2.5,V2.5,输出,配方号,2,Q1154.0,I258.0
装配站,2,ST40,V2.5,V2.5,输入,角度,28,I1252.0,Q356.0
装配站,2,ST40,V2.5,V2.5,输出,使能,2,Q1156.0,I260.0
装配站,2,ST40,V2.5,V2.5,输出,复位,2,Q1158.0,I262.0
装配站,2,ST40,V2.5,V2.5,输出,模式,2,Q1160.0,I264.0
装配站,2,ST40,V2.5,V2.5,输出,速度,2,Q1162.0,I266.0
检测站,3,SR20,V2.5,V2.5,输入,判定结果,100,I1200.0,Q384.0
检测站,3,SR20,V2.5,V2.5,输入,图像数据,40,Q1152.0,
检测站,3,SR20,V2.5,V2.5,输出,启停,2,Q1152.0,I120.0
老站,4,CR40,V2.4,V2.4,输入,状态字,8,I1152.0,Q512.0
老站,4,CR40,V2.4,V2.4,输出,控制字,8,Q1152.0,I516.0
反接站,5,ST60,V2.5,V2.5,输入,状态字,4,I1152.0,I640.0
反接站,5,ST60,V2.5,V2.5,输出,控制字,4,Q1152.0,Q644.0
反接站,5,ST60,V2.5,V2.5,输入,备用,4,I1154.0,Q644.0
未填站,6,ST60,V2.5,V2.5,输入,状态字,8,I1152.0,
未填站,6,ST60,V2.5,V2.5,,漏了方向,8,,
超限站,7,ST60,V2.5,V2.5,输出,数据,100,Q1152.0,I896.0
超限站,7,ST60,V2.5,V2.5,输出,数据2,40,Q1252.0,I996.0
编号错,9,ST60,V2.5,V2.5,输入,状态字,200,I1152.0,
"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PROFINET 智能设备（I-Device）传输区核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="打印过程映像分区、交叉映射与容量上限")
    sub.add_parser("demo", help="打印示例传输区 CSV")

    c = sub.add_parser("calc", help="按字节数反算设备侧与控制器侧地址")
    c.add_argument("--in", dest="inp", help="输入传输区字节数，逗号分隔，如 10,4")
    c.add_argument("--out", dest="out", help="输出传输区字节数，逗号分隔，如 10")
    c.add_argument("--number", type=int, help="设备编号 1~8（控制器侧块）")

    p = sub.add_parser("check", help="核对传输区表")
    p.add_argument("table", help="传输区 CSV")
    p.add_argument("--sw", help="整表统一的组态软件版本，如 V2.5")
    p.add_argument("--fw", help="整表统一的 CPU 固件版本，如 V2.5")
    p.add_argument("--model", help="整表统一的 CPU 型号，如 ST60")
    p.add_argument("--upper", type=int, help="上位 IO 控制器台数（官方只支持 1）")
    p.add_argument("--lower", type=int, help="下级 IO 设备台数（带下级时最多 8）")
    p.add_argument("--modules", type=int, help="控制器角色的模块数（最多 64）")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "calc":
        try:
            print(render_calc(args))
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        return 0

    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    cfg = {"sw": parse_ver(args.sw or ""), "fw": parse_ver(args.fw or ""),
           "model": norm_model(args.model or ""), "upper": args.upper,
           "lower": args.lower, "modules": args.modules}
    for key, raw in (("sw", args.sw), ("fw", args.fw)):
        if raw and cfg[key] is None:
            print(f"版本认不出：{raw}（写 V2.5 / V3.1 这种）", file=sys.stderr)
            return 3

    findings, blind = check(rows, cfg)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(rows, findings, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if blind:
        return 2
    return 0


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
