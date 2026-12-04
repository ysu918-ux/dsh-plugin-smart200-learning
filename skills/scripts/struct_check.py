#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""struct_check.py — 程序结构静态核对：子程序嵌套 / 跳转 / 循环 / 顺控（纯离线）。

为什么值得单做一个：包内 `lint.py` 把 `JMP`/`LBL`/`FOR`/`NEXT`/`LSCR`/`SCRE` 只列进
「已知、不立规则」的助记符集合——**它们不算未知词，但从来没有一条规则管它们**。
而现场关于程序结构的事故，恰恰全是这几条指令：

  「子程序里加了个 JMP，编译能过，一下载就报错」
  「套了九层子程序，运行一段时间就停机」
  「FOR 循环里数了 5000 个数，PLC 隔几秒停一次」
  「顺控段里写了个普通线圈，别的步也跟着动」
  「中断里调了五层子程序，偶发跑飞」

官方把硬数字给全了（见下表），所以这一层能做硬检查。

官方硬数字（本轮逐页核实）：

  | 项 | 官方值 | 出处 |
  |---|---|---|
  | 子程序总数 | **最多 128 个** | 《子程序和中断服务程序》 |
  | 子程序嵌套 | **一共可以嵌套 8 层** | 同上 |
  | 中断里调子程序 | **一共可以嵌套 4 层子程序** | 同上 |
  | 子程序里用跳转 | **不能使用跳转语句跳入、跳出** | 同上 |
  | 中断能否被用户程序调用 | **不能**，只能由特定事件触发 | 同上 |
  | 一个事件连几个中断程序 | **只能连一个**；但**多个事件可以连同一个程序** | 同上 |
  | FOR / NEXT | **每条 FOR 必须有一条 NEXT 与之成对** | 《FOR-NEXT 循环指令》 |
  | FOR 嵌套 | **嵌套深度为 8 层** | 同上 |
  | 循环次数 | INIT 复制到 INDX，每次 +1，`INDX > FINAL` 终止 | 同上 |
  | 死循环后果 | 扫描周期超看门狗 → **致命错误、CPU 停机、SF/DIAG 红灯常亮** | 同上 |
  | SCR 未激活的段 | **不是被跳过，而是从最左侧切断能流**（段内指令仍执行） | 《顺序控制(SCR)指令》 |
  | SCR 段内写输出 | 应使用 **S / R**，或中间继电器过渡最后统一输出 | 同上 |

它查这些（S 系列）：

  S0   块认不出 / 一个块都没有
  S1   子程序嵌套超过 8 层（含递归成环）
  S2   中断程序里嵌套子程序超过 4 层
  S3   子程序里出现 JMP 或 LBL（官方：不能跳入跳出）
  S4   子程序总数超过 128
  S5   FOR 与 NEXT 不成对
  S6   FOR / NEXT 嵌套超过 8 层
  S7   同一程序内 LBL 重名
  S8   JMP 的目标 LBL 不存在
  S9   SCR 段内用普通线圈 `=`（未激活的段仍会把线圈写成 0）
  S10  SCR 段没有 SCRE 收尾
  S11  中断程序被用户程序 CALL（官方：中断不能由用户程序调用）
  S12  FOR 循环体里有 CALL（扫描周期暴涨 → 看门狗）

用法：
  python struct_check.py demo                      # 打印一份含各种违规的 AWL 样例
  python struct_check.py map                       # 打印官方硬数字与 S 系列规则表
  python struct_check.py check 主程序.awl [更多.awl ...]
  python struct_check.py check --dir 导出目录 [--json]

输入：Micro/WIN SMART「文件 → 导出 → 程序块」产出的 AWL 文本（一个文件可含多个
`ORGANIZATION_BLOCK / SUBROUTINE_BLOCK / INTERRUPT_BLOCK` 块）。没有块头时按文件名
推断块类型（`SBR_*` → 子程序、`INT_*` → 中断程序、其余 → 主程序），并记进盲区。

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只看程序结构，不看逻辑对错**。块类型靠块头或文件名推断；子程序到底被调几次
（同一周期调用多次的定时器/沿问题）由 `timer_check.py` 与 `test_cross_block.py` 管；
`LBL` 的合法编号范围官方未给，不判；SCR 段内到底该不该用普通线圈属于「官方建议」，
报 WARN 不报 ERROR；中断能否真的触发、重入与执行时间离线看不到。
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
import json
import re
import sys
from pathlib import Path

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

MAX_SBR = 128                   # 官方：最多可以调用 128 个子程序
MAX_SBR_DEPTH = 8               # 官方：子程序一共可以嵌套 8 层
MAX_INT_SBR_DEPTH = 4           # 官方：中断程序一共可以嵌套 4 层子程序
MAX_FOR_DEPTH = 8               # 官方：FOR 嵌套深度为 8 层

KIND_MAIN = "main"
KIND_SBR = "sbr"
KIND_INT = "int"
KIND_TEXT = {KIND_MAIN: "主程序", KIND_SBR: "子程序", KIND_INT: "中断程序"}

CHECK_CODES = ("S0", "S1", "S2", "S3", "S4", "S5",
               "S6", "S7", "S8", "S9", "S10", "S11", "S12")

SEVERITY = {
    "S0": "ERROR", "S1": "ERROR", "S2": "ERROR", "S3": "ERROR", "S4": "ERROR",
    "S5": "ERROR", "S6": "ERROR", "S7": "ERROR", "S8": "ERROR", "S9": "WARN",
    "S10": "ERROR", "S11": "ERROR", "S12": "WARN",
}

# ---------------------------------------------------------------- 解析
# 与 lint.py 保持同一套约定：助记符可含比较运算符后缀，运算符本身也可作首字符。
LINE_RE = re.compile(r"^([A-Za-z_=+\-*/][A-Za-z0-9_=<>+\-*/]*)(?=\s|$)\s*(.*)$")
NETWORK_RE = re.compile(r"^Network\s+\d+\b", re.IGNORECASE)
BLOCK_HEAD_RE = re.compile(
    r"^(ORGANIZATION_BLOCK|PROGRAM_BLOCK|SUBROUTINE_BLOCK|INTERRUPT_BLOCK)"
    r"\s+([^:\s]+)\s*:\s*(\S+)\s*$", re.IGNORECASE)
BLOCK_END_RE = re.compile(
    r"^END_(?:ORGANIZATION_BLOCK|PROGRAM_BLOCK|SUBROUTINE_BLOCK|INTERRUPT_BLOCK)\s*$",
    re.IGNORECASE)
BEGIN_RE = re.compile(r"^BEGIN\s*$", re.IGNORECASE)
DECL_RE = re.compile(
    r"^(?:VAR|VAR_INPUT|VAR_OUTPUT|VAR_IN_OUT|END_VAR|VAR_TEMP)\s*$", re.IGNORECASE)

HEAD_KIND = {
    "ORGANIZATION_BLOCK": KIND_MAIN,
    "PROGRAM_BLOCK": KIND_MAIN,
    "SUBROUTINE_BLOCK": KIND_SBR,
    "INTERRUPT_BLOCK": KIND_INT,
}

# 只认这些指令参与结构判断，其余照常忽略（不报「未知指令」，那是 lint.py 的职责）
CALL = "CALL"
JMP = "JMP"
LBL = "LBL"
FOR = "FOR"
NEXT = "NEXT"
LSCR = "LSCR"
SCRT = "SCRT"
SCRE = "SCRE"
COIL = "="


def kind_from_name(name: str) -> str:
    up = (name or "").upper()
    if up.startswith("SBR"):
        return KIND_SBR
    if up.startswith("INT"):
        return KIND_INT
    return KIND_MAIN


def parse_text(text: str, stem: str = "") -> tuple[list[dict], str]:
    """把 AWL 文本切成块。返回 (blocks, err)。

    一个文件里可以有多个块（块头 `ORGANIZATION_BLOCK MAIN:OB1` 起、`END_*` 止）。
    没有块头时整份文件算一个块，块名取文件名主干。
    """
    blocks: list[dict] = []
    cur: dict | None = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//") or NETWORK_RE.match(line):
            continue
        if line.upper().startswith("TITLE"):
            continue
        if DECL_RE.match(line) or BEGIN_RE.match(line):
            continue

        m = BLOCK_HEAD_RE.match(line)
        if m:
            cur = {"name": m.group(2), "kind": HEAD_KIND[m.group(1).upper()],
                   "header": True, "entries": [], "start_line": lineno}
            blocks.append(cur)
            continue
        if BLOCK_END_RE.match(line):
            cur = None
            continue

        mm = LINE_RE.match(line)
        mnem = mm.group(1).upper() if mm else None
        ops = [op.strip() for op in mm.group(2).split(",")] if mm and mm.group(2).strip() else []

        if cur is None:
            # 没有块头：隐式块
            if not blocks:
                name = stem or "MAIN"
                cur = {"name": name, "kind": kind_from_name(name),
                       "header": False, "entries": [], "start_line": 1}
                blocks.append(cur)
            else:
                cur = blocks[-1]
        cur["entries"].append({"line": lineno, "raw": line, "mnemonic": mnem, "ops": ops})

    # **有块头的空块要留着**：它是「块没写完 / 导出被截断」的信号，S0 就靠它报。
    # 第一版在这里把空块一并过滤了，S0 成了死代码（和 v5.32.0 的 E10 同一类错）。
    blocks = [b for b in blocks if b["entries"] or b["header"]]
    if not blocks:
        return [], "文件里没有可识别的程序块（既没有块头，也没有指令行）"
    return blocks, ""


def load_paths(paths: list[Path]) -> tuple[list[dict], list[str], str]:
    """读多个文件（每个可含多块）。返回 (blocks, blind, err)。"""
    blocks: list[dict] = []
    blind: list[str] = []
    for p in paths:
        if not p.exists():
            return [], [], f"找不到文件：{p}"
        try:
            text = p.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = p.read_text(encoding="gbk")
            except UnicodeDecodeError:
                return [], [], f"读不出编码（试过 UTF-8 和 GBK）：{p}"
        got, err = parse_text(text, p.stem)
        if err:
            return [], [], f"{p.name}：{err}"
        for b in got:
            b["file"] = p.name
            if not b["header"]:
                blind.append(f"{p.name} 没有 AWL 块头，块类型按文件名推断成"
                             f"「{KIND_TEXT[b['kind']]}」")
        blocks += got
    return blocks, blind, ""


# ---------------------------------------------------------------- 图与深度
def call_edges(blocks: list[dict]) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for b in blocks:
        callees = []
        for e in b["entries"]:
            if e["mnemonic"] == CALL and e["ops"]:
                callees.append(e["ops"][0])
        edges[b["name"]] = callees
    return edges


def kinds_of(blocks: list[dict]) -> dict[str, str]:
    return {b["name"]: b["kind"] for b in blocks}


def find_cycle(root: str, edges: dict[str, list[str]],
               kinds: dict[str, str]) -> list[str] | None:
    """在「子程序之间」的调用图里找环，返回环路（首尾同名）或 None。"""
    path: list[str] = []
    on_path: set[str] = set()

    def dfs(node: str) -> list[str] | None:
        if node in on_path:
            i = path.index(node)
            return path[i:] + [node]
        on_path.add(node)
        path.append(node)
        for c in edges.get(node, []):
            if kinds.get(c) != KIND_SBR:
                continue
            got = dfs(c)
            if got:
                return got
        path.pop()
        on_path.discard(node)
        return None

    return dfs(root)


def sbr_depth(root: str, edges: dict[str, list[str]],
              kinds: dict[str, str]) -> tuple[int, list[str]]:
    """从 root 出发，最深的「子程序层数」与那条链。root 自身不算一层。"""
    def go(node: str, stack: frozenset[str]) -> tuple[int, list[str]]:
        best_d, best_p = 0, [node]
        for c in edges.get(node, []):
            if kinds.get(c) != KIND_SBR or c in stack:
                continue
            d, p = go(c, stack | {c})
            if d + 1 > best_d:
                best_d, best_p = d + 1, [node] + p
        return best_d, best_p

    return go(root, frozenset({root}))


# ---------------------------------------------------------------- 判定
def check(blocks: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    kinds = kinds_of(blocks)
    edges = call_edges(blocks)
    by_name = {b["name"]: b for b in blocks}

    def add(code, subject, msg, action=""):
        findings.append({"code": code, "severity": SEVERITY[code],
                         "subject": subject, "msg": msg, "action": action})

    # ---- S0 块本身 ----
    for b in blocks:
        if not b["entries"]:
            add("S0", b["name"], "这个块里没有任何指令",
                "空块在 Micro/WIN 里通常是没写完或导出时被截断，先确认导出是否完整")

    # ---- S4 子程序总数 ----
    n_sbr = sum(1 for b in blocks if b["kind"] == KIND_SBR)
    if n_sbr > MAX_SBR:
        add("S4", "子程序总数", f"定义了 {n_sbr} 个子程序，超过官方上限 {MAX_SBR}",
            f"官方：**S7-200 SMART CPU 最多可以调用 128 个子程序**。"
            f"超出的部分在软件里就建不出来，若确实导出到 {n_sbr} 个，"
            "说明有重复定义或导出混入了别的工程")

    # ---- S1 / S2 嵌套深度 ----
    roots = [b["name"] for b in blocks if b["kind"] in (KIND_MAIN, KIND_INT)]
    if not roots:
        blind.append("没有主程序或中断程序块，S2（中断里 4 层）无从起算，"
                     "S1 只能按子程序之间的调用链算")

    # 先全局扫环：环可能挂在一个没有任何根的角落里（第一版只从根扫，漏掉了）
    seen_keys: set[frozenset[str]] = set()
    reach: set[str] = set()

    def mark(node: str) -> None:
        if node in reach:
            return
        reach.add(node)
        for c in edges.get(node, []):
            mark(c)

    for r in roots:
        mark(r)

    for b in blocks:
        cyc = find_cycle(b["name"], edges, kinds)
        if not cyc:
            continue
        key = frozenset(cyc)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        tail = "" if cyc[0] in reach else "（该块没有被任何块调用）"
        add("S1", by_name[cyc[0]]["name"],
            f"子程序调用成环：{' → '.join(cyc)}{tail}",
            f"官方：**子程序一共可以嵌套 {MAX_SBR_DEPTH} 层**。成环意味着没有出口，"
            "深度无限，必然撞上看门狗——现象是「运行一段时间就停机、SF/DIAG 红灯」。"
            "子程序没有实例概念，不能自己调自己")

    for r in roots:
        d, path = sbr_depth(r, edges, kinds)
        limit = MAX_INT_SBR_DEPTH if kinds[r] == KIND_INT else MAX_SBR_DEPTH
        if d > limit:
            code = "S2" if kinds[r] == KIND_INT else "S1"
            what = ("中断程序里嵌套子程序" if kinds[r] == KIND_INT else "子程序嵌套")
            add(code, by_name[r]["name"],
                f"{what} {d} 层，超过官方上限 {limit}：{' → '.join(path)}",
                f"官方：**子程序一共可以嵌套 {MAX_SBR_DEPTH} 层**；"
                f"**中断程序一共可以嵌套 {MAX_INT_SBR_DEPTH} 层子程序**。"
                "嵌套越深，调用栈与扫描时间越大；中断里超限时现场表现为「偶发跑飞」")

    # ---- S3 子程序里用跳转 ----
    for b in blocks:
        if b["kind"] != KIND_SBR:
            continue
        hits = [e for e in b["entries"] if e["mnemonic"] in (JMP, LBL)]
        if hits:
            where = "、".join(f"第 {e['line']} 行 {e['mnemonic']}" for e in hits[:6])
            more = f"（共 {len(hits)} 处）" if len(hits) > 6 else ""
            add("S3", b["name"],
                f"子程序里出现跳转指令：{where}{more}",
                "官方原文：**子程序不能使用跳转语句跳入、跳出**。"
                "现场典型现象是「编译能过、下载就报错」，或者下载成功后行为不可预测。"
                "做法：把跳转改成 IF 结构（用触点串在指令前面），"
                "或把这段逻辑挪回主程序")

    # ---- S11 中断程序被 CALL ----
    for b in blocks:
        for e in b["entries"]:
            if e["mnemonic"] != CALL or not e["ops"]:
                continue
            tgt = e["ops"][0]
            if kinds.get(tgt) == KIND_INT:
                add("S11", b["name"],
                    f"第 {e['line']} 行 CALL {tgt}：用用户程序调用了中断程序",
                    "官方原文：**中断服务程序与子程序最大的不同是，中断服务程序不能由"
                    "用户程序调用，而只能由特定的事件触发执行**。"
                    f"要用它，应该 `ATCH {tgt}, <事件号>` 再 `ENI`"
                    "（事件号查 `int_check.py map`）")

    # ---- S5 / S6 / S12 FOR 与 NEXT ----
    for b in blocks:
        depth = 0
        max_depth = 0
        for e in b["entries"]:
            if e["mnemonic"] == FOR:
                depth += 1
                max_depth = max(max_depth, depth)
            elif e["mnemonic"] == NEXT:
                if depth == 0:
                    add("S5", b["name"],
                        f"第 {e['line']} 行 NEXT 没有对应的 FOR",
                        "官方：**每条 FOR 指令需要有一条 NEXT 指令与之成对出现**。"
                        "多出来的 NEXT 会让循环计数错位，现象是「循环次数不对」")
                else:
                    depth -= 1
            elif e["mnemonic"] == CALL and depth > 0 and e["ops"]:
                add("S12", b["name"],
                    f"第 {e['line']} 行：FOR 循环体里调用 {e['ops'][0]}",
                    "官方：**FOR-NEXT 在一个扫描周期内把循环跑完才往下执行**，"
                    "循环次数越多扫描周期越长；**超过看门狗时间会报致命错误、CPU 停机、"
                    "SF/DIAG 红灯常亮**。循环体里再调子程序，等于把子程序的执行时间乘以"
                    "循环次数。要么把循环次数降下来，要么把这段挪到主程序外面")
        if depth > 0:
            add("S5", b["name"],
                f"有 {depth} 条 FOR 没有对应的 NEXT",
                "官方：**每条 FOR 指令需要有一条 NEXT 指令与之成对出现**。"
                "缺 NEXT 时循环体不会回跳，只执行一次——现象是「循环不起作用」")
        if max_depth > MAX_FOR_DEPTH:
            add("S6", b["name"],
                f"FOR / NEXT 嵌套 {max_depth} 层，超过官方上限 {MAX_FOR_DEPTH}",
                f"官方：**可以嵌套，嵌套深度为 {MAX_FOR_DEPTH} 层**。"
                "超限时软件会拦，若导出里真的出现这么深，先确认是不是复制粘贴重复了")

    # ---- S7 / S8 LBL 重名与悬空 JMP ----
    for b in blocks:
        labels: dict[str, list[int]] = {}
        jumps: list[tuple[str, int]] = []
        for e in b["entries"]:
            if e["mnemonic"] == LBL and e["ops"]:
                labels.setdefault(e["ops"][0], []).append(e["line"])
            elif e["mnemonic"] == JMP and e["ops"]:
                jumps.append((e["ops"][0], e["line"]))
        for name, lines in labels.items():
            if len(lines) > 1:
                add("S7", b["name"],
                    f"LBL {name} 在同一个程序里出现 {len(lines)} 次"
                    f"（第 {'、'.join(str(x) for x in lines)} 行）",
                    "跳转永远落到**第一个**同名标号上，后面的那段成了死代码。"
                    "现象是「改了半天没反应」「两段一样的逻辑只有一段在跑」。"
                    "LBL 只在同一个程序（块）内有效，不同块之间同名不算冲突")
        for name, line in jumps:
            if name not in labels:
                add("S8", b["name"],
                    f"第 {line} 行 JMP {name}：本程序里没有 LBL {name}",
                    "跳转目标不在同一个块里。**LBL 只在同一个程序内有效**，"
                    "不能跨块跳转；如果标号写错一位数字，这条 JMP 就会跳到别处或"
                    "干脆不跳——现象是「按了按钮没反应」")

    # ---- S9 / S10 SCR 段 ----
    for b in blocks:
        def report_coils(scr_line: int, coils: list[int]) -> None:
            if not coils:
                return
            add("S9", b["name"],
                f"第 {scr_line} 行起的 SCR 段里用了普通线圈 `=`"
                f"（第 {'、'.join(str(x) for x in coils)} 行）",
                "官方原文：顺控段的 S 位被复位时，**程序并不是从 SCR 直接跳转到 "
                "SCRE，而是把段内程序左侧的能流切断**——所以段内指令仍然执行，"
                "只是没有能流。用普通线圈 `=`，不激活的步会把线圈写成 0，"
                "把别的步刚置上的输出又抹掉。官方建议：段内**用 S / R 指令**"
                "操作输出，或用中间状态继电器过渡、最后统一输出")

        in_scr = False
        scr_line = 0
        coils: list[int] = []
        for e in b["entries"]:
            m = e["mnemonic"]
            if m == LSCR:
                if in_scr:
                    # 嵌套 SCR：官方没有明说禁止，不判，只记盲区
                    blind.append(f"{b['name']} 第 {e['line']} 行：LSCR 出现在另一个 "
                                 "SCR 段里（SCR 段能不能嵌套，官方页面没写，不判）")
                    report_coils(scr_line, coils)
                in_scr, scr_line, coils = True, e["line"], []
            elif m == SCRE:
                if not in_scr:
                    add("S10", b["name"], f"第 {e['line']} 行 SCRE 没有对应的 LSCR",
                        "SCRE 表示一个顺控段的结束，没有 LSCR 就没有段可结束")
                else:
                    report_coils(scr_line, coils)
                    in_scr = False
            elif m == COIL and in_scr and e["ops"]:
                coils.append(e["line"])
        if in_scr:
            # 缺 SCRE 时这一段一直延伸到块尾，线圈照样算在段内
            report_coils(scr_line, coils)
            add("S10", b["name"],
                f"第 {scr_line} 行 LSCR 起的顺控段没有 SCRE 收尾",
                "每个 LSCR 都要有 SCRE 结束。缺 SCRE 时段的边界不清，"
                "后面的程序会被算进这一段，现象是「后面那段程序只有这一步才执行」")

    return findings, blind


# 永远成立、但**不算盲区**的边界说明
BOUNDARY = [
    "只核对程序结构，不判断逻辑对错——触点写反、条件写错离线看不出来",
    "同一周期里子程序被调用几次，由 timer_check.py 与 test_cross_block.py 管，这里不判",
    "LBL 的合法编号范围官方没给，只查重名与悬空，不判编号越界",
    "SCR 段内该不该用普通线圈是官方「建议」而不是硬错误，这里报 WARN 不报 ERROR",
    "「子程序里能不能用 JMP」本包按官方页面（2024-01-10）的「不能跳入跳出」判 ERROR；"
    "若你的软件版本实测允许，以编译与下载结果为准",
    "中断能否真的触发、有没有重入、执行时间够不够短，离线看不到",
]


# ---------------------------------------------------------------- 输出
def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


def render(blocks: list[dict], findings: list[dict], blind: list[str]) -> str:
    n_bad = sum(1 for f in findings if f["severity"] in ("ERROR", "WARN"))
    head = (f"{len(blocks)} 个程序块；" +
            (f"{n_bad} 条问题" if n_bad else "没有 ERROR / WARN"))
    lines = ["程序结构静态核对（离线）", "=" * 44, head, ""]

    kinds = kinds_of(blocks)
    edges = call_edges(blocks)
    cells = [("块名", 12, False), ("类型", 10, False), ("CALL", 6, True),
             ("子程序层", 10, True), ("FOR", 5, True), ("LBL", 5, True)]
    lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    for b in blocks:
        d, _ = sbr_depth(b["name"], edges, kinds)
        n_for = sum(1 for e in b["entries"] if e["mnemonic"] == FOR)
        n_lbl = sum(1 for e in b["entries"] if e["mnemonic"] == LBL)
        lines.append(" ".join(_pad(t, w, rt) for t, w, rt in [
            (b["name"], 12, False),
            (KIND_TEXT[b["kind"]], 10, False),
            (str(len(edges.get(b["name"], []))), 6, True),
            (str(d), 10, True),
            (str(n_for), 5, True),
            (str(n_lbl), 5, True),
        ]))

    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {x}" for x in blind]
    if BOUNDARY:
        lines += ["", "边界（永远存在，不算盲区）："]
        lines += [f"  · {x}" for x in BOUNDARY]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 程序结构）：",
              f"  · 子程序**最多 {MAX_SBR} 个**，**一共可以嵌套 {MAX_SBR_DEPTH} 层**",
              f"  · 中断程序**一共可以嵌套 {MAX_INT_SBR_DEPTH} 层子程序**",
              "  · **子程序不能使用跳转语句跳入、跳出**；"
              "**中断程序不能由用户程序调用**",
              f"  · 每条 FOR 必须有一条 NEXT；**FOR 嵌套深度 {MAX_FOR_DEPTH} 层**",
              "  · 顺控段不激活时**切断能流而不是跳过**，段内写输出要用 S / R",
              "", "  · 看全表：`struct_check.py map`；出样例：`struct_check.py demo`"]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 程序结构 —— 官方硬数字与 S 系列规则", "=" * 56, "",
             "一、官方硬数字", ""]
    for label, val in (
        ("子程序总数", f"**最多 {MAX_SBR} 个**"),
        ("子程序嵌套", f"**一共可以嵌套 {MAX_SBR_DEPTH} 层**"),
        ("中断里调子程序", f"**一共可以嵌套 {MAX_INT_SBR_DEPTH} 层**"),
        ("子程序里用跳转", "**不能**跳入、跳出"),
        ("中断被用户程序调用", "**不能**，只能由事件触发"),
        ("一个事件连几个中断程序", "**只能一个**；但多个事件可连同一个程序"),
        ("FOR / NEXT", "**每条 FOR 必须有一条 NEXT**"),
        ("FOR 嵌套", f"**{MAX_FOR_DEPTH} 层**"),
        ("循环次数", "INIT → INDX，每次 +1，`INDX > FINAL` 终止"),
        ("死循环后果", "扫描周期超看门狗 → **致命错误、CPU 停机、SF/DIAG 红灯常亮**"),
        ("SCR 未激活的段", "**不是跳过，是切断能流**（段内指令仍执行）"),
        ("SCR 段内写输出", "用 **S / R**，或中间继电器过渡后统一输出"),
    ):
        lines.append("  " + _pad(label, 22) + val)

    lines += ["", "二、S 系列 13 条", ""]
    rows = [
        ("S0", "块认不出 / 一个块都没有", "ERROR"),
        ("S1", f"子程序嵌套超过 {MAX_SBR_DEPTH} 层（含递归成环）", "ERROR"),
        ("S2", f"中断程序里嵌套子程序超过 {MAX_INT_SBR_DEPTH} 层", "ERROR"),
        ("S3", "子程序里出现 JMP 或 LBL", "ERROR"),
        ("S4", f"子程序总数超过 {MAX_SBR}", "ERROR"),
        ("S5", "FOR 与 NEXT 不成对", "ERROR"),
        ("S6", f"FOR / NEXT 嵌套超过 {MAX_FOR_DEPTH} 层", "ERROR"),
        ("S7", "同一程序内 LBL 重名", "ERROR"),
        ("S8", "JMP 的目标 LBL 不存在", "ERROR"),
        ("S9", "SCR 段内用普通线圈 `=`", "WARN"),
        ("S10", "SCR 段没有 SCRE 收尾", "ERROR"),
        ("S11", "中断程序被用户程序 CALL", "ERROR"),
        ("S12", "FOR 循环体里有 CALL", "WARN"),
    ]
    for code, what, sev in rows:
        lines.append("  " + _pad(code, 6) + _pad(sev, 7) + what)

    lines += ["", "三、为什么这几条最容易出事", "",
              "  · **子程序里放 JMP**：编译能过、**下载就报错**（官方原文：不能跳入跳出）",
              "  · **中断里套五层子程序**：官方上限是 4 层，超了不会报错，只会「偶发跑飞」",
              "  · **FOR 里数几千个数**：一个扫描周期跑完整个循环，"
              "超看门狗就停机，SF/DIAG 红灯常亮",
              "  · **顺控段里用普通线圈**：S 位复位后段内指令**仍然执行**，"
              "只是没能流，于是 `=` 把输出写成 0，别的步刚置上的输出又被抹掉",
              "  · **LBL 重名**：跳转永远落到第一个，后面的成死代码，"
              "现象是「改了半天没反应」", "",
              "四、四个最容易判反的点", "",
              "  · **「多个事件连同一个中断程序」是合法的**，"
              "只有「一个事件连多个程序」才错（`int_check.py` 的 E6 管的是后者）",
              "  · **子程序层数不含主程序**：主程序 → SBR0 → … → SBR7 正好 8 层，"
              "再加一层才超",
              "  · **中断里只有 4 层**，不是 8 层——这两个数字别记串",
              "  · **LBL 只在同一个块内有效**，不同块同名不算冲突，跨块跳转才是错的",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


# ---------------------------------------------------------------- demo
_DEMO = """\
ORGANIZATION_BLOCK MAIN:OB1
TITLE=主程序
BEGIN
Network 1
LD     SM0.1
CALL   SBR_0
CALL   INT_0

Network 2
LD     I0.0
JMP    7

Network 3
LD     SM0.0
LSCR   S0.1

Network 4
LD     S0.1
=      Q0.0

Network 5
LD     I0.1
SCRT   S0.2

Network 6
LD     SM0.0
FOR    VW100, 1, 10

Network 7
LD     SM0.0
CALL   SBR_1
END_ORGANIZATION_BLOCK

SUBROUTINE_BLOCK SBR_0:SBR0
TITLE=子程序
BEGIN
Network 1
LD     I0.2
JMP    5

Network 2
LBL    3
LD     I0.3
=      Q0.1
END_SUBROUTINE_BLOCK

SUBROUTINE_BLOCK SBR_1:SBR1
TITLE=子程序
BEGIN
Network 1
LBL    3
LD     SM0.0
NEXT
END_SUBROUTINE_BLOCK

INTERRUPT_BLOCK INT_0:INT0
TITLE=中断
BEGIN
Network 1
LD     SM0.0
CALL   SBR_2
END_INTERRUPT_BLOCK

SUBROUTINE_BLOCK SBR_2:SBR2
BEGIN
Network 1
LD     SM0.0
CALL   SBR_3
END_SUBROUTINE_BLOCK

SUBROUTINE_BLOCK SBR_3:SBR3
BEGIN
Network 1
LD     SM0.0
CALL   SBR_4
END_SUBROUTINE_BLOCK

SUBROUTINE_BLOCK SBR_4:SBR4
BEGIN
Network 1
LD     SM0.0
CALL   SBR_5
END_SUBROUTINE_BLOCK

SUBROUTINE_BLOCK SBR_5:SBR5
BEGIN
Network 1
LD     SM0.0
CALL   SBR_6
END_SUBROUTINE_BLOCK

SUBROUTINE_BLOCK SBR_6:SBR6
BEGIN
Network 1
LD     SM0.0
=      Q0.2
END_SUBROUTINE_BLOCK
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="程序结构静态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印含各种违规的 AWL 样例")
    sub.add_parser("map", help="打印官方硬数字与 S 系列规则表")

    p = sub.add_parser("check", help="核对 AWL 程序结构")
    p.add_argument("files", nargs="*", help="AWL 文件（可多个）")
    p.add_argument("--dir", help="目录：取其中所有 .awl/.stl/.txt")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(_DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0

    paths: list[Path] = [Path(f) for f in args.files]
    if args.dir:
        d = Path(args.dir)
        if not d.is_dir():
            print(f"不是目录：{d}", file=sys.stderr)
            return 3
        paths += sorted(x for x in d.iterdir()
                        if x.suffix.lower() in (".awl", ".stl", ".txt"))
    if not paths:
        print("没有给文件。用 `struct_check.py demo > 程序.awl` 生成样例，"
              "或 `--dir` 指定导出目录", file=sys.stderr)
        return 3

    blocks, blind, err = load_paths(paths)
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, more_blind = check(blocks)
    blind = blind + more_blind

    if args.json:
        print(json.dumps({"blocks": [{k: v for k, v in b.items() if k != "entries"}
                                     for b in blocks],
                          "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(blocks, findings, blind))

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
