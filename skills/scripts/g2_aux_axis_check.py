#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2_aux_axis_check.py — S7-200 SMART G2 辅助轴（Array[3]）的建立条件核对（离线只读）。

一句话：轴组那一套工具都在，**没有一处管「辅助轴这一档怎么填」**：

| 工具 | 管什么 |
|---|---|
| `g2_group_blend_check.py` | 轴组四条插补指令的 BufferMode 与 TransitionMode 组合合不合法 |
| `g2_arc_geom_check.py` | 圆弧的几何参数；辅助轴只在「本包不判」里出现过一句 |
| `g2_motion_combo_check.py` | 一根轴能配哪些功能、IRT 轴能不能进轴组 |
| `g2_motion_res_check.py` | 轴组最多几个轴、最多几个轴组 |
| `g2_sync_check.py` | 齿轮与凸轮同步（那是主轴与从轴，不是轴组里的辅助轴） |

改动前 `grep` 确认：`辅助轴` 只在 `g2_arc_geom_check.py` 与它的文档里出现过
四行，`Array[3]`、`r1`、`La1`、`following error`、`等比例` 在包里**零命中**。

现场的真实形态是四条：**辅助轴跟着轴组跑，但速度跳了一下**
（两条指令的位移比例不同，过渡时辅助轴速度突变）、
**前一条 Done 时辅助轴还在动，被伺服硬按到 0**
（following error 或过冲）、
**只让辅助轴动，结果它冲出去了**（轴组速度不为 0 时辅助轴起步）、
**给 PTO 轴组填了 Array[3]，什么也没发生**（官方：PTO 轴组不支持辅助轴）。
四条里有三条不报错，只有第四条是「填了等于没填」。

一条官方来源（西门子下载中心，2026-10-28）：
  《S7-200 SMART G2 辅助轴》                   materialaggregation_5655

用法
----
    python g2_aux_axis_check.py map
    python g2_aux_axis_check.py calc --la1 20 --l1 100 --la2 30 --l2 150 \\
        --v1 50 --v2 60
    python g2_aux_axis_check.py mode --buffer Buffered
    python g2_aux_axis_check.py mode --trans TMStartVelocity
    python g2_aux_axis_check.py demo
    python g2_aux_axis_check.py check 辅助轴表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（不是通过）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、参数不是数字、
轴组或模式认不出）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    段号, 指令, 轴组类型, 插补轴数, 单位X, 单位Y, 单位Z, 辅助轴单位,
    辅助轴位移, 轨迹长度, BufferMode, TransitionMode, 前一条比例,
    前一条Done时辅助轴速度, 本条起始轴组速度, 同轴另一轴组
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
# official：仅 PROFINET IRT 轴组和虚轴轴组支持辅助轴
G_IRT = "IRT轴组"
G_VIRT = "虚轴轴组"
G_PTO = "PTO轴组"
GROUPS = (G_IRT, G_VIRT, G_PTO)
GROUP_SUPPORT = (G_IRT, G_VIRT)

# official：在轴组运动指令（如 MC_MoveLinearAbsolute、MC_MoveLinearRelative
# 等）中，目标位置/位移为 ARRAY [0..3] of REAL。官方用「等」收尾，
# 所以这一份清单不是穷举，只是本包认识的四个。
CMD_LIN_ABS = "MC_MoveLinearAbsolute"
CMD_LIN_REL = "MC_MoveLinearRelative"
CMD_CIR_ABS = "MC_MoveCircularAbsolute"
CMD_CIR_REL = "MC_MoveCircularRelative"
CMDS = (CMD_LIN_ABS, CMD_LIN_REL, CMD_CIR_ABS, CMD_CIR_REL)

# 轴组管理指令没有 Array[3] 位移引脚（official 5653：两列 BufferMode 与
# TransitionMode 都是 NO，位移引脚也没有）
CMD_GROUP_MGMT = ("MC_GroupEnable", "MC_GroupDisable", "MC_GroupReset",
                  "MC_GroupStop")

# official：Array[0..2] 是 X / Y / Z 插补轴，Array[3] 专门分配给辅助轴
AUX_INDEX = 3
N_INTERP = (2, 3)

# official：BufferMode 四个值；BlendingHigh 的编号两页不一致（5 与 10），
# 本包两个都认，不替官方裁决
BUF_ABORT = "Aborting"
BUF_BUFFERED = "Buffered"
BUF_LOW = "BlendingLow"
BUF_HIGH = "BlendingHigh"
BUFFERS = (BUF_ABORT, BUF_BUFFERED, BUF_LOW, BUF_HIGH)
BUFFER_CODE = {
    "0": BUF_ABORT, "1": BUF_BUFFERED, "2": BUF_LOW,
    "5": BUF_HIGH, "10": BUF_HIGH,
}

# official：TransitionMode 三个值
TR_NONE = "TMNone"
TR_START = "TMStartVelocity"
TR_RESET = "TMResetAbort"
TRANS = (TR_NONE, TR_START, TR_RESET)
TRANS_CODE = {"0": TR_NONE, "1": TR_START, "10": TR_RESET}

CHECK_CODES = ("AX0", "AX1", "AX2", "AX3", "AX4", "AX5", "AX6", "AX7")
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["AX4"] = "WARN"
SEVERITY["AX5"] = "WARN"
SEVERITY["AX6"] = "WARN"
SEVERITY["AX7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

BOUNDARY = [
    "只判这一行参数自不自洽，不读工程、不连设备、不改轴组态与向导参数",
    "辅助轴不参与空间合速度与合加速度，轨迹与速度规划算得对不对不判",
    "BufferMode 与 TransitionMode 的组合合不合法归 g2_group_blend_check.py，"
    "本工具只借这两个值判辅助轴的速度关系",
    "轴组能不能建（IRT 轴能不能进轴组、轴数与轴组数上限）归 "
    "g2_motion_combo_check.py 与 g2_motion_res_check.py",
    "圆弧在 3D 下的姿态与辅助轴参与不参与归 g2_arc_geom_check.py",
    "辅助轴的实际跟随误差、过冲量与位置环参数离线看不到",
    "官方两页对 BlendingHigh 的编号写 5 与 10，本包两个都认，不替官方裁决",
    "官方 TMStartVelocity 过渡结束后写的是 V2 × (La2/La)，本包按原文抄，"
    "不替它改成 L2",
    "本工具不改工程、不生成组态、不写任何文件，只打印结论",
]

COL_ALIAS = {
    "seg": ("seg", "段号", "段", "序号", "步号"),
    "cmd": ("cmd", "指令", "指令名", "fb"),
    "group": ("group", "轴组类型", "轴组", "组类型", "轴组种类"),
    "n": ("n", "插补轴数", "轴数", "插补轴个数"),
    "ux": ("ux", "单位x", "x单位", "插补轴单位x"),
    "uy": ("uy", "单位y", "y单位", "插补轴单位y"),
    "uz": ("uz", "单位z", "z单位", "插补轴单位z"),
    "aux_unit": ("aux_unit", "辅助轴单位", "辅助单位", "辅助轴工程单位"),
    "aux": ("aux", "辅助轴位移", "array[3]", "array3", "辅助位移",
            "辅助轴距离"),
    "path": ("path", "轨迹长度", "轴组轨迹长度", "插补长度", "轨迹距离"),
    "buffer": ("buffer", "buffermode", "缓冲模式", "缓冲"),
    "trans": ("trans", "transitionmode", "过渡模式", "过渡"),
    "prev_ratio": ("prev_ratio", "前一条比例", "上一条比例", "r1"),
    "prev_aux_v": ("prev_aux_v", "前一条done时辅助轴速度", "前一条末速度",
                   "上一条辅助轴速度"),
    "start_v": ("start_v", "本条起始轴组速度", "起始轴组速度",
                "本条开始时轴组速度"),
    "other_group": ("other_group", "同轴另一轴组", "另一轴组",
                    "是否在另一轴组"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已使能", "开")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "关")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "").replace("\u3000", "")


def parse_cmd(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, "指令没填——这一列要写轴组运动指令"
    u = _up(s).replace("_", "").replace("-", "")
    table = {
        "MCMOVELINEARABSOLUTE": CMD_LIN_ABS,
        "直线绝对": CMD_LIN_ABS, "绝对直线": CMD_LIN_ABS,
        "LINABS": CMD_LIN_ABS,
        "MCMOVELINEARRELATIVE": CMD_LIN_REL,
        "直线相对": CMD_LIN_REL, "相对直线": CMD_LIN_REL,
        "LINREL": CMD_LIN_REL,
        "MCMOVECIRCULARABSOLUTE": CMD_CIR_ABS,
        "圆弧绝对": CMD_CIR_ABS, "绝对圆弧": CMD_CIR_ABS,
        "CIRABS": CMD_CIR_ABS,
        "MCMOVECIRCULARRELATIVE": CMD_CIR_REL,
        "圆弧相对": CMD_CIR_REL, "相对圆弧": CMD_CIR_REL,
        "CIRREL": CMD_CIR_REL,
    }
    v = table.get(u)
    if v is None:
        if any(u == _up(c).replace("_", "") for c in CMD_GROUP_MGMT):
            return None, (f"指令「{s}」没有 Array[3] 位移引脚——辅助轴位移"
                          f"只在轴组运动指令里给，轴组管理指令不管运动")
        return None, (f"指令「{s}」认不出——只认四条轴组运动指令"
                      f"（MC_MoveLinearAbsolute / MC_MoveLinearRelative / "
                      f"MC_MoveCircularAbsolute / MC_MoveCircularRelative）")
    return v, None


def parse_group(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    table = {
        "IRT": G_IRT, "IRT轴组": G_IRT, "PNIRT": G_IRT,
        "PROFINETIRT": G_IRT, "PROFINETIRT轴组": G_IRT, "等时": G_IRT,
        "虚轴": G_VIRT, "虚轴轴组": G_VIRT, "虚拟": G_VIRT,
        "虚拟轴组": G_VIRT, "VIRTUAL": G_VIRT,
        "PTO": G_PTO, "PTO轴组": G_PTO, "脉冲": G_PTO, "脉冲轴组": G_PTO,
    }
    v = table.get(u)
    if v is None:
        return None, (f"轴组类型「{s}」认不出——只认 IRT 轴组 / 虚轴轴组 / "
                      f"PTO 轴组")
    return v, None


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", s):
        return None, f"「{s}」不是数字"
    return float(s), None


def parse_int(text: str | None) -> tuple[int | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    if not re.fullmatch(r"[+-]?\d+", s):
        return None, f"「{s}」不是整数"
    return int(s), None


def parse_bool(text: str | None) -> bool | None:
    s = _up(text)
    if not s:
        return None
    if s in YES:
        return True
    if s in NO:
        return False
    return None


def parse_buffer(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in BUFFER_CODE:
        return BUFFER_CODE[u], None
    for name in BUFFERS:
        if u == name.upper():
            return name, None
    return None, (f"BufferMode「{s}」认不出——只认 Aborting(0) / "
                  f"Buffered(1) / BlendingLow(2) / BlendingHigh(5 或 10)")


def parse_trans(text: str | None) -> tuple[str | None, str | None]:
    s = _s(text)
    if not s:
        return None, None
    u = _up(s)
    if u in TRANS_CODE:
        return TRANS_CODE[u], None
    for name in TRANS:
        if u == name.upper():
            return name, None
    return None, (f"TransitionMode「{s}」认不出——只认 TMNone(0) / "
                  f"TMStartVelocity(1) / TMResetAbort(10)")


def parse_unit(text: str | None) -> str:
    """单位归一化：mm / 度 / 转 / 其它都按原样小写比较。"""
    return _up(text)


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    pos: dict[str, int] = {}
    norm = [re.sub(r"[\s_\-]", "", h).lower() for h in header]
    for key, names in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {re.sub(r"[\s_\-]", "", n).lower() for n in names}:
                pos[key] = i
                break
    return pos


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], "CSV 读不出编码（试过 utf-8 / GBK / UTF-16）"
    rows_in = list(csv.reader(io.StringIO(text)))
    rows_in = [r for r in rows_in if any(_s(c) for c in r)]
    if not rows_in:
        return [], "CSV 是空的"
    header = rows_in[0]
    pos = _pick(header)
    need = ("seg", "cmd")
    lack = [k for k in need if k not in pos]
    if lack:
        label = {"seg": "段号", "cmd": "指令"}
        return [], ("表头缺列：" + "、".join(label[k] for k in lack) +
                    "（这一列必须有）")

    def cell(row: list[str], key: str) -> str:
        i = pos.get(key)
        if i is None or i >= len(row):
            return ""
        return _s(row[i])

    rows: list[dict] = []
    for i, raw_row in enumerate(rows_in[1:], start=1):
        g = {k: cell(raw_row, k) for k in COL_ALIAS}
        cmd, cmd_err = parse_cmd(g["cmd"])
        grp, grp_err = parse_group(g["group"])
        n, n_err = parse_int(g["n"])
        aux, aux_err = parse_num(g["aux"])
        path_len, path_err = parse_num(g["path"])
        prev_ratio, pr_err = parse_num(g["prev_ratio"])
        prev_v, pv_err = parse_num(g["prev_aux_v"])
        start_v, sv_err = parse_num(g["start_v"])
        buf, buf_err = parse_buffer(g["buffer"])
        tr, tr_err = parse_trans(g["trans"])

        errs = [e for e in (cmd_err, grp_err, n_err, aux_err, path_err,
                            pr_err, pv_err, sv_err, buf_err, tr_err) if e]
        if n is not None and n not in N_INTERP:
            errs.append(f"插补轴数「{n}」认不出——轴组最多 3 个轴"
                        f"（X/Y/Z），至少 2 个")

        rows.append({
            "line": i,
            "seg": _s(g["seg"]),
            "cmd_raw": _s(g["cmd"]),
            "cmd": cmd,
            "group": grp, "group_raw": _s(g["group"]),
            "n": n,
            "ux": parse_unit(g["ux"]),
            "uy": parse_unit(g["uy"]),
            "uz": parse_unit(g["uz"]),
            "aux_unit": parse_unit(g["aux_unit"]),
            "aux": aux, "aux_raw": _s(g["aux"]),
            "path": path_len, "path_raw": _s(g["path"]),
            "buffer": buf, "buffer_raw": _s(g["buffer"]),
            "trans": tr, "trans_raw": _s(g["trans"]),
            "prev_ratio": prev_ratio, "prev_ratio_raw": _s(g["prev_ratio"]),
            "prev_v": prev_v, "prev_v_raw": _s(g["prev_aux_v"]),
            "start_v": start_v, "start_v_raw": _s(g["start_v"]),
            "other_group": parse_bool(g["other_group"]),
            "other_raw": _s(g["other_group"]),
            "err": (errs[0] if errs else None),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict) -> str:
    if r["seg"]:
        return f"第{r['seg']}段"
    return f"第 {r['line']} 行"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _fmt(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v:g}"


def ratio_of(r: dict) -> float | None:
    """r = 辅助轴位移 / 轴组轨迹长度（official：r1 = La1/L1）。"""
    if r["aux"] is None or r["path"] is None or r["path"] == 0:
        return None
    return r["aux"] / r["path"]


def only_aux(r: dict) -> bool:
    """仅辅助轴运动：轨迹长度明确填 0（留空是「没说」，不是 0）。"""
    return r["path"] is not None and r["path"] == 0


def verdict(r: dict) -> str:
    if r["err"]:
        return "认不出"
    bits = []
    if r["group"]:
        bits.append(r["group"])
    if r["cmd"]:
        bits.append(r["cmd"].replace("MC_Move", ""))
    if only_aux(r):
        bits.append("仅辅助轴")
    elif r["aux"] is not None and r["path"] is not None:
        bits.append(f"辅助{_fmt(r['aux'])}/{_fmt(r['path'])}")
    if r["buffer"]:
        bits.append(r["buffer"])
    if r["trans"]:
        bits.append(r["trans"])
    return " ".join(bits) if bits else "-"


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    no_group = 0
    no_aux = 0
    no_path = 0
    no_unit = 0
    no_prev_ratio = 0
    no_prev_v = 0
    no_start_v = 0
    no_other = 0

    for r in rows:
        if r["err"]:
            _add(findings, "AX0", _label(r), r["err"])
            continue

        if r["group"] is None:
            no_group += 1
        if r["aux"] is None:
            no_aux += 1
        if r["other_group"] is None:
            no_other += 1

        # ---- AX1 PTO 轴组不支持辅助轴
        if (r["group"] == G_PTO and r["aux"] is not None
                and r["aux"] != 0):
            _add(findings, "AX1", _label(r),
                 f"{G_PTO} 给了 {_fmt(r['aux'])} 的辅助轴位移——官方「仅 "
                 f"PROFINET IRT 轴组和虚轴轴组支持辅助轴；传统的 PTO（脉冲"
                 f"输出）轴组不支持辅助轴」，这一档填了不会动，也不报错")
            continue

        # ---- AX2 插补轴单位必须一致
        units = [u for u in (r["ux"], r["uy"], r["uz"]) if u]
        want = r["n"] if r["n"] is not None else 3
        if len(units) < want:
            no_unit += 1
        elif len(set(units)) > 1:
            _add(findings, "AX2", _label(r),
                 "插补轴单位不一致（" + " / ".join(units) +
                 "）——官方「X、Y、Z 插补轴的工程单位必须一致（如均为 mm）」，"
                 "不一致时空间轨迹的长度没有意义；"
                 "辅助轴的单位可以不同，这一条不管辅助轴")
            continue

        # ---- AX3 同一辅助轴不可同时在两个轴组使能
        if r["other_group"] is True:
            _add(findings, "AX3", _label(r),
                 "同一根辅助轴同时在另一个轴组使能——官方对比表里「是否可"
                 "同时在多个轴组使能」插补轴与辅助轴都是「否」，要先让另一"
                 "个轴组停下")
            continue

        # 辅助轴没参与（位移为 0 或没填）时，下面几条没有对象
        if r["aux"] is None or r["aux"] == 0:
            if r["path"] is None:
                no_path += 0
            continue

        if only_aux(r):
            # ---- AX6 仅辅助轴却填了比例（比例只对轴组轨迹成立）
            if r["prev_ratio_raw"]:
                _add(findings, "AX6", _label(r),
                     f"轨迹长度填的是 0（仅辅助轴运动）却给了前一条比例 "
                     f"{r['prev_ratio_raw']}——这一档官方「辅助轴会依据指令中"
                     f"设定的速度参数独立规划加减速并运行」，不按 La/L 的比例"
                     f"随动，这个比例填了等于没填")
                continue
            # ---- AX7 仅辅助轴起步时轴组速度不为 0
            if r["start_v"] is None:
                no_start_v += 1
            elif r["start_v"] != 0:
                _add(findings, "AX7", _label(r),
                     f"仅辅助轴运动，而本条起始时轴组速度是 "
                     f"{_fmt(r['start_v'])}——官方脚注「辅助轴开始运动时，轴组"
                     f"速度不为 0，会导致辅助轴速度突变，可能导致 following "
                     f"error，或出现位置过冲并被位置环拉回」")
            continue

        if r["path"] is None:
            no_path += 1
            continue

        # ---- AX4 两条指令的比例不同，过渡时辅助轴速度突变
        # 只在「轴组速度过渡」这一档成立：TMNone 与 BlendingLow/High 下
        # Vaux 是从 V1×r1 跳到 V2×r2；TMStartVelocity 与 TMResetAbort
        # 是叠加（V1×r1 + V2×r2），本来就没有突变，不套这一条。
        cur = ratio_of(r)
        if (r["buffer"] in (BUF_BUFFERED, BUF_LOW)
                and r["trans"] in (None, TR_NONE)):
            if r["prev_ratio"] is None:
                no_prev_ratio += 1
            elif cur is not None and abs(cur - r["prev_ratio"]) > 1e-9:
                _add(findings, "AX4", _label(r),
                     f"前一条比例 r1={_fmt(r['prev_ratio'])}、本条比例 "
                     f"r2={_fmt(cur)}，两者不同而 BufferMode 是 "
                     f"{r['buffer']}——官方脚注「轴组速度过渡时，因辅助轴位移"
                     f"比例变化可能导致辅助轴速度突变，可能导致 following "
                     f"error，或出现位置过冲并被位置环拉回」；"
                     f"要么把两段的比例做成一样，要么改用 Aborting 让它先"
                     f"减速到 0")
                continue

        # ---- AX5 前一条 Done 时辅助轴还在动，被伺服按到 0
        if r["buffer"] == BUF_BUFFERED:
            if r["prev_v"] is None:
                no_prev_v += 1
            elif r["prev_v"] != 0:
                _add(findings, "AX5", _label(r),
                     f"前一条 Done 时辅助轴速度是 {_fmt(r['prev_v'])} 而不是 "
                     f"0——官方脚注「若 FB1 Done 置位时辅助轴速度不为 0，伺服"
                     f"会强制将辅助轴速度置 0，可能导致 following error，或"
                     f"出现位置过冲并被位置环拉回」")
                continue

    if no_group:
        blind.append(f"有 {no_group} 行没给轴组类型——IRT 与虚轴支持辅助轴、"
                     f"PTO 不支持，不给就判不了这一条")
    if no_aux:
        blind.append(f"有 {no_aux} 行没给辅助轴位移——不给就不知道这一条"
                     f"到底用没用辅助轴")
    if no_path:
        blind.append(f"有 {no_path} 行给了辅助轴位移但没给轨迹长度——"
                     f"填 0 是「仅辅助轴运动」、留空是「没说」，两种判法结论"
                     f"相反，不猜")
    if no_unit:
        blind.append(f"有 {no_unit} 行插补轴单位没给全——「X、Y、Z 的单位必须"
                     f"一致」这一条判不了")
    if no_prev_ratio:
        blind.append(f"有 {no_prev_ratio} 行没给前一条比例——两条指令的比例"
                     f"是不是一样、过渡时辅助轴会不会突变，判不了")
    if no_prev_v:
        blind.append(f"有 {no_prev_v} 行没给前一条 Done 时的辅助轴速度——"
                     f"「Done 时速度不为 0 会被强制置 0」这一条判不了")
    if no_start_v:
        blind.append(f"有 {no_start_v} 行是仅辅助轴运动却没给本条起始轴组"
                     f"速度——「轴组速度不为 0 时辅助轴起步会突变」判不了")
    if no_other:
        blind.append(f"有 {no_other} 行没说这根辅助轴在不在另一个轴组里——"
                     f"「不可同时在多个轴组使能」判不了")
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(text: str, width: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - w)


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    L: list[str] = []
    L.append(f"辅助轴核对 —— {len(rows)} 段")
    L.append("=" * 56)
    L.append("")
    L.append("一览（这一段的辅助轴是怎么配的）：")
    for r in rows:
        seg = r["seg"] or f"第{r['line']}行"
        L.append(f"  {_pad(seg, 10)}{_pad(r['cmd_raw'] or '-', 26)}"
                 f"{verdict(r)}")
    L.append("")

    if findings:
        order = sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]],
                                                f["code"]))
        L.append(f"问题 {len(order)} 条：")
        for f in order:
            L.append(f"  [{f['code']:>3}] {f['severity']:<5} {f['where']} —— "
                     f"{f['text']}")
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
    L.append("辅助轴（Array[3]）总账")
    L.append("=" * 56)
    L.append("")
    L.append("支持范围（official）：")
    L.append("  「仅 PROFINET IRT 轴组和虚轴轴组支持辅助轴；传统的 PTO")
    L.append("  （脉冲输出）轴组不支持辅助轴。」")
    L.append("")
    L.append("管脚与数组映射（official）：")
    L.append("  轴组运动指令的目标位置/位移是 ARRAY [0..3] of REAL：")
    L.append("    Array[0..2]  X / Y / Z 三个插补轴")
    L.append("    Array[3]     专门分配给辅助轴")
    L.append("  官方举的是 MC_MoveLinearAbsolute、MC_MoveLinearRelative")
    L.append("  两例并用「等」收尾，所以四条插补指令不是穷举。")
    L.append("")
    L.append("单位（official）：")
    L.append("  「X、Y、Z 插补轴的工程单位必须一致（如均为 mm），但辅助轴")
    L.append("  的单位可以与插补轴不一致（例如辅助轴可以使用「度（°）」、")
    L.append("  「转（r）」或不同的长度单位）。」")
    L.append("")
    L.append("运动特性（official）：")
    L.append("  · 不参与空间轨迹合成：不参与空间合速度、合加速度的计算")
    L.append("  · 严格等比例随动：与轴组同起步、等比例插补、同到达，")
    L.append("    比例 r = 辅助轴位移 / 轴组轨迹长度")
    L.append("  · 插补轴不动而只给辅助轴位移时，辅助轴按指令里的速度参数")
    L.append("    独立规划加减速并运行")
    L.append("")
    L.append("插补轴与辅助轴的对比（official）：")
    L.append("  项                          插补轴        辅助轴")
    L.append("  是否需要在轴组中配置          是            是")
    L.append("  是否参与轨迹规划              是            否")
    L.append("  速度/加速度规划               参与合速度、  按比例随动")
    L.append("                                合加速度计算")
    L.append("  加速/减速/停机行为            由轨迹规划    与轴组轨迹")
    L.append("                                决定          严格同步")
    L.append("  Buffer / Abort / Blending     支持          支持")
    L.append("  是否可同时在多个轴组使能      否            否")
    L.append("")
    L.append("BufferMode 下的辅助轴行为（official）：")
    L.append("  Buffered   FB1 期间按 r1 等比例插补，直到 FB1 Done 置位；")
    L.append("             FB2 激活后切换为按 r2 等比例插补，直到 FB2 Done")
    L.append("  Aborting   FB1 期间按 r1 等比例；FB2 打断 FB1 时 FB1 的")
    L.append("             CommandAbort 置位，FB2 先按 r1 减速到 0，再按 r2")
    L.append("             等比例插补直到 FB2 Done")
    L.append("")
    L.append("TransitionMode 下的辅助轴速度（official，mode 子命令看单条）：")
    L.append("  TMNone + BlendingLow    等效于缓冲模式，Vaux = V2")
    L.append("  TMNone + BlendingHigh   Vaux 从 V1×(La1/L1) 变速到 V2")
    L.append("  TMStartVelocity         过渡段 Vaux = V1×(La1/L1) + V2×(La2/L2)")
    L.append("  TMResetAbort            过渡过程与 TMStartVelocity 一致")
    L.append("  官方这三张表都分三列：轴组轨迹+辅助轴 / 仅轴组轨迹 /")
    L.append("  仅辅助轴。同一个模式在三种场景下的 Vaux 完全不同，")
    L.append("  拿一列的数去套另一列是最常见的误读。")
    L.append("")
    L.append("三个脚注（official，都是 following error 或过冲）：")
    L.append("  1 轴组速度过渡时，因辅助轴位移比例变化可能导致辅助轴速度")
    L.append("    突变（本工具 AX4）")
    L.append("  2 若 FB1 Done 置位时辅助轴速度不为 0，伺服会强制将辅助轴")
    L.append("    速度置 0（本工具 AX5）")
    L.append("  3 辅助轴开始运动时，轴组速度不为 0，会导致辅助轴速度突变")
    L.append("    （本工具 AX7）")
    L.append("")
    L.append("本包不判：")
    L.append("  · 轨迹与速度规划算得对不对、跟随误差多大")
    L.append("  · BufferMode 与 TransitionMode 的组合合不合法")
    L.append("    → g2_group_blend_check.py")
    L.append("  · 轴组能不能建、IRT 轴能不能进轴组 → g2_motion_combo_check.py")
    L.append("  · 轴数与轴组数上限 → g2_motion_res_check.py")
    L.append("  · 圆弧在 3D 下的姿态 → g2_arc_geom_check.py")
    L.append("  · 主轴与从轴的同步 → g2_sync_check.py")
    L.append("  · 这一页没写固件版本；轴组本身要 V3.3 起，本包不代这一页判版本")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _calc(a) -> int:
    vals: dict[str, float | None] = {}
    for key in ("la1", "l1", "la2", "l2", "v1", "v2"):
        v, err = parse_num(getattr(a, key))
        if err:
            print(f"--{key} {err}", file=sys.stderr)
            return 3
        vals[key] = v
    la1, l1, la2, l2 = vals["la1"], vals["l1"], vals["la2"], vals["l2"]
    v1, v2 = vals["v1"], vals["v2"]

    if la1 is None and l1 is None and la2 is None and l2 is None:
        print("至少要给 --la1 与 --l1（r = 辅助轴位移 / 轴组轨迹长度）",
              file=sys.stderr)
        return 3

    def ratio(la, ln) -> float | None:
        if la is None or ln is None:
            return None
        if ln == 0:
            return None
        return la / ln

    r1 = ratio(la1, l1)
    r2 = ratio(la2, l2)

    L: list[str] = []
    L.append("辅助轴比例与速度（official 公式）")
    L.append("=" * 56)
    L.append(f"  r1 = La1/L1 = {_fmt(la1)}/{_fmt(l1)} = "
             f"{_fmt(r1) if r1 is not None else '无定义'}")
    L.append(f"  r2 = La2/L2 = {_fmt(la2)}/{_fmt(l2)} = "
             f"{_fmt(r2) if r2 is not None else '无定义'}")
    L.append("")
    L.append("  阶段                          Vaux")
    rows = [
        ("Buffered：FB1 期间", "V1 × r1", (v1, r1)),
        ("Buffered：FB2 激活后", "V2 × r2", (v2, r2)),
        ("Aborting：过渡（按 r1 减速）", "→ 0", None),
        ("TMStartVelocity：过渡段", "V1×r1 + V2×r2", (v1, r1, v2, r2)),
        ("TMStartVelocity：过渡后", "V2 × r2", (v2, r2)),
        ("TMNone + BlendingLow", "V2", (v2,)),
        ("TMNone + BlendingHigh", "V1×r1 → V2", (v1, r1, v2)),
        ("TMNone：仅轴组轨迹", "0", None),
    ]
    for name, formula, parts in rows:
        value = "-"
        if parts:
            if any(p is None for p in parts):
                value = "缺参数"
            else:
                nums = list(parts)
                if len(nums) == 2:
                    value = _fmt(nums[0] * nums[1])
                elif len(nums) == 4:
                    value = _fmt(nums[0] * nums[1] + nums[2] * nums[3])
                elif len(nums) == 3:
                    value = f"{_fmt(nums[0] * nums[1])} → {_fmt(nums[2])}"
                elif len(nums) == 1:
                    value = _fmt(nums[0])
        L.append(f"  {_pad(name, 30)}{_pad(formula, 20)}{value}")
    L.append("")
    if r1 is not None and r2 is not None and abs(r1 - r2) > 1e-9:
        L.append("  r1 与 r2 不同：Buffered 与 BlendingLow 下轴组速度过渡时，")
        L.append("  辅助轴速度会从 V1×r1 跳到 V2×r2（官方脚注 1：可能 following")
        L.append("  error 或过冲）。要平滑就让两段比例一致，或用 Aborting 先减速到 0。")
    elif r1 is not None and r2 is not None:
        L.append("  r1 与 r2 相同：两条指令的辅助轴速度按同一比例随动，")
        L.append("  过渡时不会因为比例变化而突变。")
    if (l1 is not None and l1 == 0) or (l2 is not None and l2 == 0):
        L.append("  轨迹长度为 0 的那一段是「仅辅助轴运动」：比例无定义，")
        L.append("  辅助轴按指令里的速度参数独立规划，不按 La/L 随动。")
    L.append("")
    L.append("官方 TMStartVelocity 过渡结束后写的是 V2 × (La2/La)，")
    L.append("本包按原文抄，不替它改成 L2。")
    print("\n".join(L))
    return 0


def _mode(a) -> int:
    buf, buf_err = parse_buffer(a.buffer)
    if buf_err:
        print(buf_err, file=sys.stderr)
        return 3
    tr, tr_err = parse_trans(a.trans)
    if tr_err:
        print(tr_err, file=sys.stderr)
        return 3
    if buf is None and tr is None:
        print("要给 --buffer 或 --trans", file=sys.stderr)
        return 3

    L: list[str] = []
    head = []
    if buf:
        head.append(buf)
    if tr:
        head.append(tr)
    L.append("辅助轴在该模式下的行为（official）——" + " + ".join(head))
    L.append("=" * 56)

    if tr in (TR_START, TR_RESET):
        L.append("")
        L.append("  TMStartVelocity / TMResetAbort 三列（官方原表）：")
        L.append("    轴组轨迹 + 辅助轴  过渡段 Vaux = V1×(La1/L1) + V2×(La2/L2)")
        L.append("                       过渡结束后 Vaux = V2×(La2/La)")
        L.append("    仅轴组轨迹        过渡段 Vaux = V1×(La1/L1)")
        L.append("                       过渡结束后 Vaux = 0")
        L.append("    仅辅助轴          过渡段 Vaux = V1 + V2×(La2/L2)")
        L.append("                       过渡结束后 Vaux = V2×(La2/La)")
        L.append("")
        L.append("  TMResetAbort 在轨迹过渡过程中与 TMStartVelocity 行为一致。")
        L.append("  注意「仅辅助轴」那一列的过渡段是 V1 + V2×(La2/L2)，")
        L.append("  比「轴组轨迹 + 辅助轴」那列多了一个不带比例的 V1。")
    elif buf in (BUF_LOW, BUF_HIGH):
        L.append("")
        L.append("  TMNone + " + buf + " 三列（官方原表）：")
        L.append("    轴组轨迹 + 辅助轴  FB1 Active 后 Vaux = V1×(La1/L1)；")
        L.append("                       FB2 Active 后")
        if buf == BUF_LOW:
            L.append("                       BlendingLow 等效于缓冲模式，Vaux = V2")
        else:
            L.append("                       BlendingHigh 从 V1×(La1/L1) 变速到 V2")
        L.append("    仅轴组轨迹        FB1 期间 Vaux = V1×(La1/L1)，")
        L.append("                       FB2 Active 后跳到 0")
        if buf == BUF_LOW:
            L.append("                       而 BlendingLow 下等效于缓冲，Vaux = V2")
        else:
            L.append("                       而 BlendingHigh 下 Vaux = V2")
        L.append("    仅辅助轴          FB1 Active 后 Vaux = 0，")
        L.append("                       FB2 Active 后")
        if buf == BUF_LOW:
            L.append("                       BlendingLow 等效于缓冲，Vaux = V2")
        else:
            L.append("                       BlendingHigh 下 Vaux = V2")
        L.append("")
        L.append("  同一个 Blending 值在三列下的意思不同：轴组轨迹那一列")
        L.append("  会「跳到 0」，而仅辅助轴那一列本来就是 0 起。")
    elif buf in (BUF_BUFFERED, BUF_ABORT):
        L.append("")
        if buf == BUF_BUFFERED:
            L.append("  Buffered：")
            L.append("    FB1 期间辅助轴按 r1 等比例插补，直到 FB1 Done 置位；")
            L.append("    FB2 激活后切换为按 r2 等比例插补，直到 FB2 Done 置位。")
            L.append("    风险在 FB1 的 Done 那一刻：辅助轴速度不为 0 会被伺服")
            L.append("    强制置 0（官方脚注 2），所以要让 FB1 的比例收到 0 或")
            L.append("    让它的辅助轴位移与轨迹长度同时归零。")
        else:
            L.append("  Aborting：")
            L.append("    FB1 期间辅助轴按 r1 等比例插补；FB2 打断 FB1 时，")
            L.append("    FB1 的 CommandAbort 置位，FB2 先按 r1 对辅助轴执行")
            L.append("    减速停插补至速度为 0，再按 r2 等比例插补至 FB2 Done。")
            L.append("    这一档不会「比例突变」，代价是中间必然经过 0。")
        L.append("")
        L.append("  官方这一张表只分「轴组轨迹 + 辅助轴」与「仅辅助轴」两列，")
        L.append("  而 TransitionMode 那三张表分三列——列数不同不是笔误，")
        L.append("  是两种模式关注的场景不同。")
    else:
        print("认不出这一组参数——给 --buffer（Aborting / Buffered / "
              "BlendingLow / BlendingHigh）或 --trans（TMNone / "
              "TMStartVelocity / TMResetAbort）", file=sys.stderr)
        return 3

    L.append("")
    L.append("BufferMode 与 TransitionMode 的组合合不合法归")
    L.append("g2_group_blend_check.py，本工具只讲辅助轴在这两种模式下的速度。")
    print("\n".join(L))
    return 0


# ---------------------------------------------------------------- demo
DEMO_COLS = ["段号", "指令", "轴组类型", "插补轴数", "单位X", "单位Y", "单位Z",
             "辅助轴单位", "辅助轴位移", "轨迹长度", "BufferMode",
             "TransitionMode", "前一条比例", "前一条Done时辅助轴速度",
             "本条起始轴组速度", "同轴另一轴组"]
DEMO_KEYS = ["seg", "cmd", "group", "n", "ux", "uy", "uz", "aux_unit",
             "aux", "path", "buffer", "trans", "prev_ratio", "prev_aux_v",
             "start_v", "other_group"]


def _demo_rows() -> list[dict]:
    def mv(**kw):
        base = dict.fromkeys(DEMO_KEYS, "")
        base.update(seg="", cmd=CMD_LIN_ABS, group=G_IRT, n="3",
                    ux="mm", uy="mm", uz="mm", aux_unit="度", aux="20",
                    path="100", buffer=BUF_BUFFERED, trans=TR_NONE,
                    prev_ratio="", prev_aux_v="0", start_v="0",
                    other_group="否")
        base.update(kw)
        return base

    return [
        # 干净：IRT 轴组，比例 0.2，前一条比例相同
        mv(seg="1", prev_ratio="0.2"),
        # 干净：Aborting（不看比例是否变化）
        mv(seg="2", buffer=BUF_ABORT, prev_ratio="0.1"),
        # 干净：仅辅助轴，轨迹长度填 0，起始轴组速度 0
        mv(seg="3", path="0", buffer=BUF_ABORT, prev_ratio="", start_v="0"),
        # 干净：虚轴轴组，辅助轴单位与插补轴不同
        mv(seg="4", group=G_VIRT, prev_ratio="0.2"),
        # AX0 Mode 认不出（BufferMode 填了 3）
        mv(seg="5", buffer="3"),
        # AX0 轴组管理指令给了辅助轴位移
        mv(seg="6", cmd="MC_GroupEnable", aux="0"),
        # AX0 插补轴数填 4
        mv(seg="7", n="4"),
        # AX1 PTO 轴组给了辅助轴位移
        mv(seg="8", group=G_PTO),
        # AX2 插补轴单位不一致
        mv(seg="9", uy="度"),
        # AX3 同一辅助轴在另一个轴组里
        mv(seg="10", other_group="是"),
        # AX4 前一条比例 0.5、本条 0.2，Buffered 下突变
        mv(seg="11", prev_ratio="0.5"),
        # AX5 前一条 Done 时辅助轴速度不为 0
        mv(seg="12", prev_ratio="0.2", prev_aux_v="12"),
        # AX6 仅辅助轴却填了前一条比例
        mv(seg="13", path="0", prev_ratio="0.2"),
        # AX7 仅辅助轴起步时轴组速度不为 0
        mv(seg="14", path="0", start_v="40"),
        # 干净：TransitionMode 是 TMStartVelocity（不走比例比较）
        mv(seg="15", trans=TR_START, prev_ratio="0.5"),
        # 盲区：没给轴组类型
        mv(seg="16", group=""),
        # 盲区：给了辅助轴位移但没给轨迹长度
        mv(seg="17", path=""),
        # 盲区：插补轴单位没给全
        mv(seg="18", ux="mm", uy=""),
        # 干净：辅助轴位移 0（这一条没用辅助轴）
        mv(seg="19", aux="0", path="100", prev_ratio="0.2"),
        # 盲区：没说在不在另一个轴组
        mv(seg="20", other_group=""),
    ]


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(DEMO_COLS)
    for r in _demo_rows():
        w.writerow([r[k] for k in DEMO_KEYS])
    return buf.getvalue()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="辅助轴（Array[3]）的建立条件核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="能力总账")
    p_calc = sub.add_parser("calc", help="比例与各阶段 Vaux")
    p_calc.add_argument("--la1", help="FB1 的辅助轴位移")
    p_calc.add_argument("--l1", help="FB1 的轴组轨迹长度")
    p_calc.add_argument("--la2", help="FB2 的辅助轴位移")
    p_calc.add_argument("--l2", help="FB2 的轴组轨迹长度")
    p_calc.add_argument("--v1", help="FB1 的轴组速度设定值")
    p_calc.add_argument("--v2", help="FB2 的轴组速度设定值")
    p_mode = sub.add_parser("mode", help="某个 BufferMode / TransitionMode 下"
                                        "辅助轴的行为")
    p_mode.add_argument("--buffer", help="Aborting / Buffered / BlendingLow / "
                                         "BlendingHigh")
    p_mode.add_argument("--trans", help="TMNone / TMStartVelocity / "
                                        "TMResetAbort")
    sub.add_parser("demo", help="出样本 CSV")
    p_check = sub.add_parser("check", help="逐行核对")
    p_check.add_argument("csv", help="辅助轴组态表 CSV（轴号、类型、跟随谁）")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--map", action="store_true", help="先打印总账")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0

    if a.cmd == "demo":
        sys.stdout.write(_demo_csv())
        return 0

    if a.cmd == "calc":
        return _calc(a)

    if a.cmd == "mode":
        return _mode(a)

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
