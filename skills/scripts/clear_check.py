#!/usr/bin/env python3
"""清除 PLC 存储区的影响核对（S7-200 SMART，离线只读）

判什么
------
软件里 PLC 菜单的「清除」按钮看着简单——勾几个框、点一下。但它对输出、
对 IP、对时钟、对特殊存储器各做了什么，官方那一页里全是关键句：

    · 必须先 STOP
    · 删系统块会连「替换值」和「冻结」信息一起删掉，输出回默认值 0
    · 只清程序块而保留系统块时，模拟量输出冻结在当前值，
      直到下载新程序块，改它的唯一办法是用状态图
    · 清除不清 IP 地址和站名称，也不复位日时钟
    · 复位为出厂默认设置会把所有特殊存储器也复位为初始值

现场最危险的一句是官方自己写的：「如果清除了 PLC 存储区，却没有仔细考虑
对数字量和模拟量输出的影响，设备操作可能出现无法预料的状况」。本工具就是
把这句话变成可查的：这一次清除，输出会变成什么。

不判什么
--------
不读工程文件、不连设备、不执行清除。存储卡那条路（S7_JOB.S7S 的
RESET_TO_FACTORY）归 `memcard_check.py`；四级权限与密码归 `security_check.py`；
系统块里 STOP 输出策略怎么设归 `dio_cfg_check.py`。本工具只管「清完之后
会怎样」。

四个子命令
----------
    python clear_check.py map
    python clear_check.py effect --object 系统块 --replace 50 --ao 有 --load 有
    python clear_check.py demo > 清除表.csv
    python clear_check.py check 清除表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    操作, 清除对象, CPU模式, 替换值, 冻结, 模拟量输出, 输出带载, 期望清IP, 期望复位时钟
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
# official：《清除PLC存储区》2026-01-16（materialaggregation_129）
# 原文四句关键：
#   「清除 PLC 存储器要求 PLC 处于 STOP 模式」
#   「您将删除替换值和冻结信息，因此输出将返回默认值 0」
#   「如果执行选择性清除以保留系统块而删除程序块，则模拟量输出冻结在其当前值」
#   「清除操作并不清除 IP 地址和站名称，也不复位日时钟」
#   「复位为出厂默认设置…将所有特殊存储器都复位为初始值」

OBJECTS = ("程序块", "数据块", "系统块", "所有块", "复位为出厂默认设置")
# 只清程序块 = 选择性清除（保留系统块），与「所有块」不是一回事
SELECTIVE = "程序块"
# 这三类会删掉系统块
DROPS_SYSTEM_BLOCK = ("系统块", "所有块", "复位为出厂默认设置")
# 复位出厂连特殊存储器一起复位
RESETS_SM = "复位为出厂默认设置"

DEFAULT_REPLACE = 0        # 官方：默认设置是让数字量和模拟量输出使用替换值 0

CHECK_CODES = tuple(f"CL{i}" for i in range(8))
CODE_TITLE = {
    "CL0": "行认不出（清除对象、CPU 模式或是否类字段认不出）",
    "CL1": "CPU 不在 STOP 模式就清",
    "CL2": "清系统块会删掉替换值与冻结信息，输出回默认值 0",
    "CL3": "输出接着设备，清完会改输出状态",
    "CL4": "只清程序块时，模拟量输出冻结在当前值",
    "CL5": "以为清除会清 IP 地址或站名称",
    "CL6": "以为清除会复位日时钟",
    "CL7": "复位为出厂默认设置会把特殊存储器也复位",
}
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["CL4"] = "WARN"     # 冻结不是故障，但阀会停在当前开度
SEVERITY["CL7"] = "WARN"     # 不是错，是「这不是清程序」的提示

BOUNDARY = [
    "只判这一次清除对输出、IP、时钟、特殊存储器的影响，不读工程、不连设备",
    "存储卡那条路（S7_JOB.S7S 里写 RESET_TO_FACTORY）归 memcard_check.py，"
    "它清不清 IP 与软件菜单里的清除不是一回事，本工具不判",
    "四级权限与密码归 security_check.py；清除到底清不清密码官方这一页没写，本包不猜",
    "系统块里 STOP 输出用冻结还是替换值、替换值填多少，归 dio_cfg_check.py，"
    "本工具只把它当输入",
    "清数据块之后 V 区是保持当前值还是回初值，官方这一页没写，本包不判",
    "数字量输出「替换值 0」指的是 0 还是断开，官方这一页没细说，本包不判电平",
    "V2 与 V3 的清除选项窗口是两张图，文字没给差异，本包只按五种清除对象判",
    "本工具不执行任何清除动作，也不生成清除脚本",
]

COL_ALIAS = {
    "op": ("op", "操作", "动作", "序号", "段号", "步骤"),
    "obj": ("obj", "清除对象", "对象", "清除内容", "内容"),
    "mode": ("mode", "cpu模式", "模式", "cpu状态", "状态"),
    "replace": ("replace", "替换值", "替换", "输出替换值"),
    "freeze": ("freeze", "冻结", "冻结输出"),
    "ao": ("ao", "模拟量输出", "模拟量", "aq", "ao输出"),
    "load": ("load", "输出带载", "带载", "接设备", "设备连接", "负载"),
    "want_ip": ("want_ip", "期望清ip", "清ip", "期望清地址", "以为清ip"),
    "want_clock": ("want_clock", "期望复位时钟", "复位时钟", "期望复位日时钟", "以为复位时钟"),
}

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "会", "要", "接", "带载", "√", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不会", "不", "没", "不接", "×", "-", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_object(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "清除对象没填"
    u = _up(s)
    table = {
        "程序块": "程序块", "程序": "程序块", "OB": "程序块", "PROGRAM": "程序块",
        "数据块": "数据块", "数据": "数据块", "DB": "数据块", "DATA": "数据块",
        "系统块": "系统块", "系统": "系统块", "SYSTEM": "系统块",
        "所有块": "所有块", "全部": "所有块", "全部块": "所有块", "所有": "所有块",
        "ALL": "所有块",
        "复位为出厂默认设置": "复位为出厂默认设置", "复位出厂": "复位为出厂默认设置",
        "出厂默认": "复位为出厂默认设置", "出厂": "复位为出厂默认设置",
        "RESETTOFACTORYDEFAULTS": "复位为出厂默认设置",
        "RESET": "复位为出厂默认设置",
    }
    v = table.get(u)
    if v is None:
        return None, (f"清除对象「{s}」认不出——只认 程序块 / 数据块 / 系统块 / "
                      f"所有块 / 复位为出厂默认设置")
    return v, None


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    s = _up(text)
    if not s:
        return None, None
    if s in ("STOP", "停止", "停机", "STOP模式"):
        return "stop", None
    if s in ("RUN", "运行", "RUN模式"):
        return "run", None
    return None, f"CPU 模式「{text}」认不出——只认 RUN 或 STOP"


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in YES:
        return True
    if s in NO:
        return False
    return None


def parse_replace(text: str | None) -> tuple[int | float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    m = re.fullmatch(r"[+-]?\d+(?:\.\d+)?", _up(s))
    if not m:
        return None, f"替换值「{s}」不是数字——这里要写输出被替换成什么值，0 表示默认"
    v = float(_up(s))
    return (int(v) if v == int(v) else v), None


def _fmt_replace(v: int | float | None) -> str:
    if v is None:
        return "未填（按默认 0 算）"
    return f"{v:g}"


# ---------------------------------------------------------------- 载入
def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            return [], f"读不出编码（试过 UTF-8 和 GBK）：{path}"

    rd = csv.DictReader(raw.splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    if "obj" not in mapping.values():
        return [], ("表头里至少要有「清除对象」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        obj, obj_err = parse_object(g.get("obj"))
        mode, mode_err = parse_mode(g.get("mode"))
        rep, rep_err = parse_replace(g.get("replace"))
        rows.append({
            "line": i,
            "op": _s(g.get("op")),
            "obj_raw": _s(g.get("obj")),
            "obj": obj,
            "obj_err": obj_err,
            "mode_raw": _s(g.get("mode")),
            "mode": mode,
            "mode_err": mode_err,
            "replace_raw": _s(g.get("replace")),
            "replace": rep,
            "replace_err": rep_err,
            "freeze": parse_bool(g.get("freeze")),
            "freeze_raw": _s(g.get("freeze")),
            "ao": parse_bool(g.get("ao")),
            "ao_raw": _s(g.get("ao")),
            "load": parse_bool(g.get("load")),
            "load_raw": _s(g.get("load")),
            "want_ip": parse_bool(g.get("want_ip")),
            "want_clock": parse_bool(g.get("want_clock")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    head = r["op"] or f"第 {r['line']} 行"
    if r["obj_raw"]:
        return f"{head}（{r['obj_raw']}）"
    return head


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def output_effect(obj: str, replace: int | float | None,
                  freeze: bool | None, ao: bool | None = None) -> str | None:
    """这一次清除之后输出会变成什么。返回 None 表示不改输出。"""
    if obj == "数据块":
        return None
    has_custom = (replace is not None and replace != DEFAULT_REPLACE) or freeze is True
    if obj in DROPS_SYSTEM_BLOCK:
        if has_custom:
            return ("删系统块会把「替换值」和「冻结」这两项设置一起删掉，"
                    "输出回到默认值 0")
        return "输出回到默认值 0（替换值 0、不冻结）"
    if obj == SELECTIVE:
        if ao is True:
            return "数字量按系统块里的策略走，模拟量冻结在当前值"
        if ao is False:
            return "数字量按系统块里的策略走（没有模拟量输出）"
        return "数字量按系统块里的策略走；模拟量有没有给，不知道"
    return None


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_mode = 0
    no_load = 0
    no_ao = 0

    for r in rows:
        if r["obj_err"]:
            _add(findings, "CL0", _label(r), r["obj_err"])
            continue
        if r["mode_err"]:
            _add(findings, "CL0", _label(r), r["mode_err"])
            continue
        if r["replace_err"]:
            _add(findings, "CL0", _label(r), r["replace_err"])
            continue
        if r["mode"] is None:
            no_mode += 1
        if r["load"] is None:
            no_load += 1
        if r["ao"] is None:
            no_ao += 1

        if r["mode"] == "run":
            _add(findings, "CL1", _label(r),
                 "CPU 在 RUN 模式下不能清除——官方原话「清除 PLC 存储器要求 PLC "
                 "处于 STOP 模式」，软件里清除按钮也是灰的")
            continue

        if r["want_ip"] is True:
            _add(findings, "CL5", _label(r),
                 "清除不清 IP 地址和站名称——官方原话「清除操作并不清除 IP 地址和"
                 "站名称」。想让 PLC 换 IP 要另外改，清完发现 IP 没变不是没清干净")
            continue
        if r["want_clock"] is True:
            _add(findings, "CL6", _label(r),
                 "清除不复位日时钟——官方原话「也不复位日时钟」。时钟要单独校，"
                 "清完时间还是原来那个是正常的")
            continue

        obj = r["obj"]
        has_custom = ((r["replace"] is not None and r["replace"] != DEFAULT_REPLACE)
                      or r["freeze"] is True)

        if obj in DROPS_SYSTEM_BLOCK and has_custom:
            tail = ("；输出点还接着设备，这就是设备突然动作的来源"
                    if r["load"] is True else "")
            _add(findings, "CL2", _label(r),
                 "这次清除会删掉系统块，而系统块里设了"
                 + ("非 0 的替换值" if (r["replace"] is not None
                                     and r["replace"] != DEFAULT_REPLACE) else "")
                 + ("冻结" if r["freeze"] is True else "")
                 + "——官方原话「您将删除替换值和冻结信息，因此输出将返回默认值 0」"
                 + tail)
            continue

        if r["load"] is True and obj != "数据块":
            _add(findings, "CL3", _label(r),
                 "输出点接着设备，而清除会改数字量与模拟量的输出状态——官方原话"
                 "「如果 S7-200 SMART PLC 与设备相连，对数字量输出状态的更改可发送"
                 "到该设备」，清之前要先把进程停到安全状态")
            continue

        if obj == SELECTIVE and r["ao"] is True:
            _add(findings, "CL4", _label(r),
                 "只清程序块而保留系统块时，模拟量输出冻结在当前值——官方原话"
                 "「直至您下载新的程序块，对模拟量输出状态进行更改的唯一方法是"
                 "使用状态图」，所以阀会停在当前开度")
            continue

        if obj == RESETS_SM:
            _add(findings, "CL7", _label(r),
                 "复位为出厂默认设置不只是清块——官方原话「删除所有块，将所有用户"
                 "存储器都复位为初始上电状态，并将所有特殊存储器都复位为初始值」，"
                 "靠 SM 保存的配置会一起回初始值")
            continue

    if no_mode:
        blind.append(f"有 {no_mode} 行没给 CPU 模式——官方要求 STOP 才可清除，"
                     f"这一条判不了")
    if no_load:
        blind.append(f"有 {no_load} 行没说输出带不带载——带载与不带载的后果差很多")
    if no_ao:
        blind.append(f"有 {no_ao} 行没说有没有模拟量输出——选择性清除会不会冻住"
                     f"模拟量，取决于这一列")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"清除 PLC 存储区影响核对 —— {len(rows)} 次操作")
    L.append("=" * 56)
    L.append("")
    L.append("一览（清完输出会变成什么）：")
    for r in rows:
        if r["obj"]:
            eff = output_effect(r["obj"], r["replace"], r["freeze"], r["ao"])
            eff = eff or "不变（程序与系统块都还在）"
        else:
            eff = "认不出"
        op = r["op"] or f"第{r['line']}行"
        L.append(f"  {_pad(op, 20)}{_pad(r['obj_raw'], 20)}"
                 f"{_pad(r['mode_raw'] or '-', 7)}{eff}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>3}] {f['severity']:<5} {f['where']} —— {f['text']}")
        L.append("")
    else:
        L.append("没查出问题。")
        L.append("")

    if blind:
        L.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            L.append(f"  · {b}")
        L.append("")

    L.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        L.append(f"  · {b}")
    return "\n".join(L)


def _map_text() -> str:
    L: list[str] = []
    L.append("清除 PLC 存储区总账")
    L.append("=" * 56)
    L.append("")
    L.append("入口：PLC 菜单「修改」(Modify) 区域 →「清除」(Clear) 按钮")
    L.append("前置条件：官方原话「清除 PLC 存储器要求 PLC 处于 STOP 模式」")
    L.append("")
    L.append("五种清除对象与各自删什么：")
    L.append("  程序块              只删程序块，系统块与数据块留着（选择性清除）")
    L.append("  数据块              只删数据块，程序照跑")
    L.append("  系统块              删系统块，替换值与冻结信息一起没")
    L.append("  所有块              程序块 + 数据块 + 系统块全删")
    L.append("  复位为出厂默认设置  删所有块，用户存储器回初始上电状态，特殊存储器回初始值")
    L.append("")
    L.append("清完之后输出会怎样（官方四句原文）：")
    L.append("  · 「默认设置是让数字量和模拟量输出使用替换值 0」")
    L.append("  · 设了非 0 替换值或冻结，删系统块时「您将删除替换值和冻结信息，")
    L.append("    因此输出将返回默认值 0」")
    L.append("  · 选择性清除保留系统块只删程序块时「模拟量输出冻结在其当前值」，")
    L.append("    直到下载新程序块，「唯一方法是使用状态图」")
    L.append("  · 「如果 S7-200 SMART PLC 与设备相连，对数字量输出状态的更改")
    L.append("    可发送到该设备」")
    L.append("")
    L.append("清完之后什么不会变：")
    L.append("  · IP 地址与站名称——「清除操作并不清除 IP 地址和站名称」")
    L.append("  · 日时钟——「也不复位日时钟」")
    L.append("  · 固件版本——清除不改固件")
    L.append("")
    L.append("复位为出厂默认设置与「清所有块」不是一回事：")
    L.append("  官方原话「删除所有块，将所有用户存储器都复位为初始上电状态，")
    L.append("  并将所有特殊存储器都复位为初始值」——多出来的是特殊存储器那一条。")
    L.append("")
    L.append("本包不判：")
    L.append("  · 存储卡那条路（S7_JOB.S7S 写 RESET_TO_FACTORY）归 memcard_check.py")
    L.append("  · 四级权限与密码归 security_check.py；清除清不清密码官方这一页没写")
    L.append("  · 系统块里 STOP 输出策略怎么设归 dio_cfg_check.py")
    L.append("  · 清数据块之后 V 区保持还是回初值，官方这一页没写")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _demo_rows() -> list[list[str]]:
    return [
        ["清程序", "程序块", "STOP", "", "", "无", "无", "否", "否"],
        ["清数据", "数据块", "STOP", "", "", "无", "无", "否", "否"],
        ["RUN下清", "程序块", "RUN", "", "", "无", "无", "否", "否"],
        ["清系统块", "系统块", "STOP", "50", "否", "无", "是", "否", "否"],
        ["清所有块", "所有块", "STOP", "", "是", "有", "是", "否", "否"],
        ["带载清程序", "程序块", "STOP", "", "", "无", "是", "否", "否"],
        ["只清程序留系统块", "程序块", "STOP", "", "", "有", "否", "否", "否"],
        ["以为清IP", "所有块", "STOP", "", "", "无", "否", "是", "否"],
        ["以为复位时钟", "程序块", "STOP", "", "", "无", "否", "否", "是"],
        ["复位出厂", "复位为出厂默认设置", "STOP", "", "", "无", "否", "否", "否"],
        ["对象乱写", "全部清掉", "STOP", "", "", "无", "否", "否", "否"],
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["操作", "清除对象", "CPU模式", "替换值", "冻结",
                "模拟量输出", "输出带载", "期望清IP", "期望复位时钟"])
    for r in _demo_rows():
        w.writerow(r)
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="清除 PLC 存储区的影响核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_eff = sub.add_parser("effect", help="算一次清除对输出的影响")
    p_eff.add_argument("--object", required=True,
                       help="程序块 / 数据块 / 系统块 / 所有块 / 复位为出厂默认设置")
    p_eff.add_argument("--replace", help="系统块里设的输出替换值，默认 0")
    p_eff.add_argument("--freeze", help="系统块里选了冻结输出：是 / 否")
    p_eff.add_argument("--ao", help="有没有模拟量输出：有 / 无")
    p_eff.add_argument("--load", help="输出点接不接设备：接 / 不接")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="清除操作表 CSV（清除对象、时机、保留区）")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    if a.cmd == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.cmd == "effect":
        obj, err = parse_object(a.object)
        if err:
            print(err, file=sys.stderr)
            return 3
        rep, err = parse_replace(a.replace)
        if err:
            print(err, file=sys.stderr)
            return 3
        freeze = parse_bool(a.freeze)
        if a.freeze and freeze is None:
            print(f"冻结「{a.freeze}」认不出——给 是 或 否", file=sys.stderr)
            return 3
        ao = parse_bool(a.ao)
        load = parse_bool(a.load)
        eff = output_effect(obj, rep, freeze, ao)
        print(f"清除「{obj}」之后：")
        print("")
        print(f"  输出      {eff if eff else '不变（程序与系统块都还在）'}")
        print(f"  替换值    {_fmt_replace(rep)}"
              + ("（删系统块会连它一起删）" if obj in DROPS_SYSTEM_BLOCK else ""))
        print(f"  冻结      {'是' if freeze else ('否' if freeze is False else '未填')}"
              + ("（删系统块会连它一起删）" if obj in DROPS_SYSTEM_BLOCK else ""))
        if obj == SELECTIVE and ao is True:
            print("  模拟量    冻结在当前值，直到下载新程序块；"
                  "改它只能靠状态图")
        if load is True and obj != "数据块":
            print("  带载提醒  与设备相连时，数字量输出状态的更改会发到该设备")
        print("")
        print("  不变的    IP 地址与站名称、日时钟、固件版本")
        if obj == RESETS_SM:
            print("  额外复位  所有特殊存储器回初始值")
        return 0

    rows, err = load_rows(Path(a.csv))
    if err:
        print(err, file=sys.stderr)
        return 3

    if a.map:
        print(_map_text())
        print()

    findings, blind = check(rows)

    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(render(findings, blind, rows))

    if findings:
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
