#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pid_autotune_check.py —— PID 自整定：能不能启动、结果算不算数的核对。

离线只读。读一张现场表（CSV），判「自整定点下去没反应 / 整定完参数还不如手调」
这条链断在哪一环。

唯一依据：官方《PID自整定》materialaggregation_469（2024-01-10）。

用法：
  python scripts/pid_autotune_check.py map
  python scripts/pid_autotune_check.py paths
  python scripts/pid_autotune_check.py calc --lag 2
  python scripts/pid_autotune_check.py demo
  python scripts/pid_autotune_check.py check 整定表.csv

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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

SRC_WIZ = "向导"
SRC_BLOCK = "指令块"
SRC_HAND = "手写"
SRC_UNK = "不确定"
SRCS = (SRC_WIZ, SRC_BLOCK, SRC_HAND, SRC_UNK)

MODE_AUTO = "自动"
MODE_MAN = "手动"
MODE_UNK = "不确定"
MODES = (MODE_AUTO, MODE_MAN, MODE_UNK)

STATE_STABLE = "稳定"
STATE_UNSTABLE = "不稳定"
STATE_UNK = "不确定"
STATES = (STATE_STABLE, STATE_UNSTABLE, STATE_UNK)

POS_CENTER = "中心附近"
POS_HIGH = "接近上限"
POS_LOW = "接近下限"
POS_UNK = "不确定"
POSITIONS = (POS_CENTER, POS_HIGH, POS_LOW, POS_UNK)

RESP_FAST = "快"
RESP_MED = "中"
RESP_SLOW = "慢"
RESP_VSLOW = "非常慢"
RESP_UNK = "不确定"
RESPS = (RESP_FAST, RESP_MED, RESP_SLOW, RESP_VSLOW, RESP_UNK)

WANT_FAST = "越快越好"
WANT_SOME = "允许少量超调"
WANT_NONE = "不允许超调"
WANT_UNK = "不确定"
WANTS = (WANT_FAST, WANT_SOME, WANT_NONE, WANT_UNK)

APPLIED_BOTH = "已更新并下载"
APPLIED_PLC = "只更新未下载"
APPLIED_NONE = "都没做"
APPLIED_YET = "还没整定"
APPLIED_UNK = "不确定"
APPLIED = (APPLIED_BOTH, APPLIED_PLC, APPLIED_NONE, APPLIED_YET, APPLIED_UNK)

VERDICTS = ("正常", "有风险", "不确定")

# 同一时间最多 8 个回路同时自整定（是同时整定的路数，不是回路总数）
BATCH_MAX = 8
# 官方自动计算缺省：滞后 2%、偏差 8%，两者 1:4
LAG_DEFAULT = 2.0
BIAS_RATIO = 4.0

CHECK_CODES = tuple(f"AU{i}" for i in range(10))
# AU8 判的是「档位与想要的效果不一致」，整定照样完成、参数也能用，所以降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["AU8"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "AU0": "认不出与填错（回路号、来源、模式、状态、位置、响应档、完成位、是否、落地、期望）",
    "AU1": "PID 不是向导生成的，自整定与调节面板都用不了",
    "AU2": "回路不在自动模式",
    "AU3": "完成位 ARES 已经是 1 就启动（必须先清 0）",
    "AU4": "整定前未稳定（过程值离设定值远、或输出在乱跳）",
    "AU5": "输出起点不在量程中心附近（会碰限值：报错或推荐值非最优）",
    "AU6": "整定过程中改了设定值",
    "AU7": "整定结果没落地（都没做 / 只更新未下载）",
    "AU8": "动态响应档位与期望效果不符",
    "AU9": "结论写正常但推出来的原因不是正常",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不连 CPU、不读工程、不代替面板启动整定",
    "整定算出来的增益、积分、微分好不好，取决于对象特性与工艺要求，离线判不了",
    "结果代码低七位是哪一条错误，官方只给了手册表 11-3 的图片，本包没有可读码表，不解释含义",
    "初始输出步长多大算大，官方只说「降低PID初始输出步长值」，没给阈值，不判数值",
    "滞后与偏差该填多少取决于噪声与精度要求，这一篇只给 1:4 关系与自动缺省值",
    "同一时间 8 路的上限要判得知道哪几路同批启动，表里没有这个信息，工具不判、只提醒",
    "回路号上限 8 / 16 按固件分档，归 pid-check.md 的 P0/P1",
    "采样时间归 pid-check.md 的 P4（官方：仅在组态界面设置，不可随意修改）",
    "V2.8 的预调节与增强的精确调节是另一条链，归 pid-check.md 与 g2-pid-port.md",
    "各固件从哪一版起有自整定官方没给，不跨代外推；永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "CPU"),
    "loop": ("loop", "回路号", "回路", "PID回路", "回路编号"),
    "src": ("src", "PID来源", "来源", "怎么来的", "生成方式"),
    "mode": ("mode", "回路模式", "模式", "自动手动", "A/M"),
    "state": ("state", "整定前状态", "整定前", "状态", "稳定度"),
    "pos": ("pos", "输出位置", "位置", "输出起点"),
    "resp": ("resp", "动态响应", "响应档", "响应类型", "响应"),
    "ares": ("ares", "完成位ARES", "完成位", "ARES", "整定完成位"),
    "spchg": ("spchg", "整定中改过设定值", "改过设定值", "改设定值", "设定值变动"),
    "applied": ("applied", "整定后做了什么", "落地", "结果应用", "整定后处理"),
    "want": ("want", "期望效果", "期望", "想要的效果"),
    "verdict": ("verdict", "结论", "判断", "诊断结论"),
    "note": ("note", "备注", "说明", "补充"),
}


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper()


def _unk(t: str) -> bool:
    return t in ("不确定", "未知", "不知道", "?", "？")


# ---------------------------------------------------------------- 解析
def parse_src(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "PID 来源为空"
    if _unk(t):
        return SRC_UNK, None
    # 向导先判：向导生成的子程序名字里也可能带「指令」
    if "向导" in t or "WIZARD" in t or "WIZ" in t:
        return SRC_WIZ, None
    if "指令块" in t or "指令" in t or "PID块" in t:
        return SRC_BLOCK, None
    if "手写" in t or "自己写" in t or "自编" in t or "梯形图" in t:
        return SRC_HAND, None
    return None, f"PID 来源「{raw}」认不出（向导 / 指令块 / 手写）"


def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "回路模式为空"
    if _unk(t):
        return MODE_UNK, None
    if "手动" in t or "MAN" in t:
        return MODE_MAN, None
    if "自动" in t or "AUTO" in t:
        return MODE_AUTO, None
    return None, f"回路模式「{raw}」认不出（自动 / 手动）"


def parse_state(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "整定前状态为空"
    if _unk(t):
        return STATE_UNK, None
    # 否定先判：「不稳定」里含着「稳定」
    if t.startswith("不") or "未稳" in t or "没稳" in t or "UNSTABLE" in t:
        return STATE_UNSTABLE, None
    if "稳定" in t or "STABLE" in t:
        return STATE_STABLE, None
    return None, f"整定前状态「{raw}」认不出（稳定 / 不稳定）"


def parse_pos(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "输出位置为空"
    if _unk(t):
        return POS_UNK, None
    # 上下限先判：「中心附近」不含上限下限，但「接近上限」里含着「上限」
    if "上限" in t or "偏高" in t or "顶" in t or "HIGH" in t:
        return POS_HIGH, None
    if "下限" in t or "偏低" in t or "底" in t or "LOW" in t:
        return POS_LOW, None
    if "中心" in t or "中间" in t or "CENTER" in t or "MID" in t:
        return POS_CENTER, None
    return None, f"输出位置「{raw}」认不出（中心附近 / 接近上限 / 接近下限）"


def parse_resp(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "动态响应为空"
    if _unk(t):
        return RESP_UNK, None
    # 长词先判：「非常慢」里含着「慢」
    if "非常慢" in t or "极慢" in t or "很慢" in t or "VSLOW" in t:
        return RESP_VSLOW, None
    if "快" in t or "FAST" in t:
        return RESP_FAST, None
    if "中" in t or "MED" in t:
        return RESP_MED, None
    if "慢" in t or "SLOW" in t:
        return RESP_SLOW, None
    return None, f"动态响应「{raw}」认不出（快 / 中 / 慢 / 非常慢）"


def parse_bit(text: str | None) -> tuple[int | None, str | None]:
    """完成位 ARES：1 / 0。不确定返回 (None, None)，空返回 (None, '为空')。"""
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "完成位 ARES 为空"
    if _unk(t):
        return None, None
    # 否定先判：「未完成」「没完成」里含着「完成」
    if t.startswith("未") or t.startswith("没") or t.startswith("不"):
        return 0, None
    if t in ("1", "是", "已完成", "完成", "TRUE", "YES", "Y"):
        return 1, None
    if t in ("0", "否", "FALSE", "NO", "N"):
        return 0, None
    return None, f"完成位 ARES「{raw}」认不出（1 / 0）"


def parse_yn(text: str | None, label: str) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, f"{label} 为空"
    if _unk(t):
        return "不确定", None
    # 布尔一律先判否：「不是」「没有」「未」里都含着「是」或「有」
    if (t in ("否", "N", "NO", "FALSE", "不") or t.startswith("不")
            or t.startswith("没") or t.startswith("未") or t.startswith("非")):
        return "否", None
    if t in ("是", "Y", "YES", "TRUE", "有", "改过") or t.startswith("是"):
        return "是", None
    return None, f"{label}「{raw}」认不出（是 / 否）"


def parse_applied(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "整定后做了什么为空"
    if _unk(t):
        return APPLIED_UNK, None
    # 「还没整定」先判：「没整定」里不含「没做」，但含「没」，不能落到「都没做」
    if "还没整定" in t or "没整定" in t or "未整定" in t or "没开始" in t:
        return APPLIED_YET, None
    # 「都没做」先判：「只更新未下载」里也含「未」，先判否会把两者混掉
    if "都没" in t or "没做" in t or "未做" in t or "没更新" in t or "都没动" in t:
        return APPLIED_NONE, None
    if "只更新" in t or "仅更新" in t or "未下载" in t or "没下载" in t:
        return APPLIED_PLC, None
    if "并下载" in t or "已下载" in t or "都做了" in t or "下载了" in t:
        return APPLIED_BOTH, None
    return None, (f"整定后做了什么「{raw}」认不出"
                  f"（已更新并下载 / 只更新未下载 / 都没做 / 还没整定）")


def parse_want(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "期望效果为空"
    if _unk(t):
        return WANT_UNK, None
    # 否定先判：「不允许超调」里含着「允许」
    if "不允许" in t or "不能超" in t or "不要超" in t or "无超调" in t:
        return WANT_NONE, None
    if "少量" in t or "允许" in t or "一点" in t:
        return WANT_SOME, None
    if "快" in t:
        return WANT_FAST, None
    return None, f"期望效果「{raw}」认不出（越快越好 / 允许少量超调 / 不允许超调）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if _unk(t):
        return "不确定", None
    # 「不正常」里含着「正常」，否定先判
    if (t.startswith("不") or "有风险" in t or "有问题" in t or "异常" in t
            or t.startswith("非")):
        return "有风险", None
    if "正常" in t:
        return "正常", None
    return None, f"结论「{raw}」认不出（正常 / 有风险）"


def parse_loop(text: str | None) -> tuple[int | None, str | None]:
    raw = _s(text)
    if not raw:
        return None, "回路号为空"
    t = raw.replace(" ", "").lstrip("#").replace("号", "")
    if not re.fullmatch(r"[0-9]+", t):
        return None, f"回路号「{raw}」不是正整数"
    n = int(t)
    if n < 1:
        return None, f"回路号「{raw}」不是正整数（回路号从 1 开始）"
    return n, None


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    idx: dict[str, int] = {}
    norm = [_s(h).replace(" ", "") for h in header]
    for key, aliases in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in {a.replace(" ", "") for a in aliases}:
                idx[key] = i
                break
    return idx


def load_rows(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    if not data:
        return [], "文件里没有内容"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return [], "CSV 读不出编码（试过 utf-8 与 gbk）"
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], "文件里没有内容"
    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    if len(reader) < 2:
        return [], "只有表头，没有数据行"
    header = reader[0]
    pos = _pick(header)
    need = ("obj", "loop", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "loop": "回路号", "verdict": "结论"}
        return [], ("表头缺列：" + "、".join(cn[k] for k in miss)
                    + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_obj"] = _s(r.get("obj")) or str(n)
        rows.append(r)
    return rows, ""


# ---------------------------------------------------------------- 判定
def _label(r: dict) -> str:
    return f"第 {r['_row']} 行（{r.get('_obj') or '?'}）"


def _add(findings: list, code: str, where: str, text: str,
         sev: str | None = None) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": sev or SEVERITY[code]})


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        loop, loop_err = parse_loop(r.get("loop"))
        src, src_err = parse_src(r.get("src"))
        mode, mode_err = parse_mode(r.get("mode"))
        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- AU0 认不出
        if loop is None or src is None or mode is None or verdict is None:
            _add(findings, "AU0", where,
                 loop_err or src_err or mode_err or verdict_err or "认不出")
            continue

        state, state_err = parse_state(r.get("state"))
        pos, pos_err = parse_pos(r.get("pos"))
        resp, resp_err = parse_resp(r.get("resp"))
        ares, ares_err = parse_bit(r.get("ares"))
        spchg, spchg_err = parse_yn(r.get("spchg"), "整定中改过设定值")
        applied, applied_err = parse_applied(r.get("applied"))
        want, want_err = parse_want(r.get("want"))

        # 列里填了认不出的词也归 AU0；空着不算填错，留给各自的判不了分支
        bad = None
        for msg in (state_err, pos_err, resp_err, ares_err, spchg_err,
                    applied_err, want_err):
            if msg and "为空" not in msg:
                bad = msg
                break
        if bad:
            # AU0 压全部：这一行连「填的是什么」都认不出，后面的判据都无从谈起
            _add(findings, "AU0", where, bad)
            continue

        before = len(findings)

        # ---- AU1 PID 不是向导生成的
        if src == SRC_UNK:
            blind.append(f"{where}：PID 来源填的是「不确定」，"
                         f"判不出这套 PID 有没有资格自整定")
        elif src != SRC_WIZ:
            _add(findings, "AU1", where,
                 f"PID 是{src}的，不是向导生成的。官方：要使用PID调节控制面板，"
                 f"PID编程必须使用PID向导完成。组态看着一样、趋势图也能看，"
                 f"但自整定按钮按下去不会有任何反应——不是坏了，是这条路不通")

        # ---- AU2 回路不在自动模式
        if mode == MODE_UNK:
            blind.append(f"{where}：回路模式填的是「不确定」，"
                         f"判不出这次能不能启动自整定")
        elif mode == MODE_MAN:
            _add(findings, "AU2", where,
                 "回路在手动模式。官方：要进行自整定的回路必须处于自动模式。"
                 "手动模式下按启动，整定不会开始")

        # ---- AU3 按下启动那一刻完成位已经是 1
        if ares is None:
            if ares_err:
                blind.append(f"{where}：{ares_err}，判不出这一次能不能启动")
            else:
                blind.append(f"{where}：完成位 ARES 填的是「不确定」，"
                             f"判不出上一次整定有没有留下完成位")
        elif ares == 1:
            _add(findings, "AU3", where,
                 "按下启动那一刻，完成位 ARES 的 Vm.7 已经是 1。官方："
                 "自整定完成位必须为 0，自整定才能启动。上一次整定完成后没人清，"
                 "这一次按启动什么都不发生——按钮不变、也不报错，"
                 "这是「点了没反应」里最沉默的一种")

        # ---- AU4 整定前未稳定
        if state is None or state == STATE_UNK:
            blind.append(f"{where}：{state_err or '整定前状态填的是「不确定」'}，"
                         f"判不出过程稳没稳")
        elif state == STATE_UNSTABLE:
            _add(findings, "AU4", where,
                 "整定前过程没稳定。官方对稳定的定义是：过程变量接近设定值，"
                 "输出不会不规则的变化，且输出在控制范围中心附近变化。"
                 "没稳定时最常见的后果是看门狗超时——过程变量必须在看门狗时间内"
                 "达到或穿越给定值，穿越不了就判失败。先稳定，再把看门狗时间适当加大")

        # ---- AU5 输出起点不在中心附近
        if pos is None or pos == POS_UNK:
            blind.append(f"{where}：{pos_err or '输出位置填的是「不确定」'}，"
                         f"判不出起点会不会碰限值")
        elif pos in (POS_HIGH, POS_LOW):
            _add(findings, "AU5", where,
                 f"输出起点{pos}，不在量程中心附近。官方：如果回路输出接近其控制范围的"
                 f"任一限值，自整定过程引入的阶跃变化可能导致输出值超出最小或最大范围限值；"
                 f"可能生成自整定错误条件，也可能不报错但推荐值并非最优化。"
                 f"两条路：把起点挪回中心附近，或把初始输出步长调小")

        # ---- AU6 整定中改了设定值
        if spchg is None or spchg == "不确定":
            blind.append(f"{where}：{spchg_err or '整定中改过设定值填的是「不确定」'}，"
                         f"判不出整定过程有没有被打断")
        elif spchg == "是":
            _add(findings, "AU6", where,
                 "整定过程中改过设定值。官方：开始自整定后，给定值不能再改变。"
                 "设定值一动，穿越判定与振荡周期全部作废，整定要么失败、"
                 "要么给出一组对不上当前工况的参数")

        # ---- AU7 整定结果没落地（启动成功过、真的整定完了才有意义）
        if ares == 0:
            if applied is None or applied == APPLIED_UNK:
                blind.append(f"{where}：{applied_err or '整定后做了什么填的是「不确定」'}，"
                             f"判不出建议参数有没有落到运行参数")
            elif applied == APPLIED_NONE:
                _add(findings, "AU7", where,
                     "整定完成了，但建议参数没落地：既没点更新PLC，也没下载。"
                     "回路里跑的仍是旧参数，这次整定等于白做")
            elif applied == APPLIED_PLC:
                _add(findings, "AU7", where,
                     "点过更新PLC，但没下载整个项目。官方原话是「最好下载一次整个项目"
                     "（包括数据块），使新参数保存到CPU的EEPROM中」——不下载参数在 RAM 里"
                     "能跑，断电后不一定留得住；要断电保持还得在系统块保持范围里设置",
                     sev="WARN")

        # ---- AU8 动态响应档与期望不符
        if resp is None or resp == RESP_UNK:
            blind.append(f"{where}：{resp_err or '动态响应填的是「不确定」'}，"
                         f"判不出档位与期望对不对得上")
        elif want is None or want == WANT_UNK:
            blind.append(f"{where}：{want_err or '期望效果填的是「不确定」'}，"
                         f"判不出档位与期望对不对得上")
        else:
            bad = None
            if resp == RESP_FAST and want == WANT_NONE:
                bad = ("选了「快」却要求不允许超调。官方对「快」的定义是"
                       "「可能产生超调，属于欠阻尼响应」，而且这一档就是默认值——"
                       "没动过高级选项的回路默认就是它。要无超调，档位得选「慢」或「非常慢」")
            elif resp == RESP_MED and want == WANT_NONE:
                bad = ("选了「中」却要求不允许超调。官方对「中」的定义是"
                       "「在产生超调的边缘，属于临界阻尼响应」——在边缘，不等于不会超")
            elif resp in (RESP_SLOW, RESP_VSLOW) and want == WANT_FAST:
                bad = (f"选了「{resp}」却要求越快越好。官方对「慢」与「非常慢」的定义都是"
                       f"「不会产生任何超调，属于过阻尼（严重过阻尼）响应」——"
                       f"这一档的代价就是慢，与「越快越好」正好相反")
            if bad:
                _add(findings, "AU8", where,
                     bad + "。官方还有一句最容易读反：用户在这里指定需要达到的系统控制效果，"
                     "而不是对系统本身响应快慢的判断")

        # ---- AU9 对账：结论与推出来的原因不符
        if verdict == "正常" and len(findings) > before:
            _add(findings, "AU9", where,
                 "结论写的是「正常」，但这一行至少有一条上面列出的原因。"
                 "自整定没启动、或者整定结果没落地，都不是正常状态，"
                 "先把结论改成有风险再往下查")

    return findings, blind


# ---------------------------------------------------------------- 渲染
def _row_no(where: str) -> int:
    m = re.search(r"\d+", where)
    return int(m.group(0)) if m else 0


def render(findings: list[dict], blind: list[str], rows: list[dict]) -> str:
    out: list[str] = []
    out.append(f"核对 {len(rows)} 行，问题 {len(findings)} 条，"
               f"没查出问题但判不了 {len(blind)} 条")
    out.append("")
    if findings:
        out.append("问题：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 _row_no(x["where"]))):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
        out.append("")
    if blind:
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
        out.append("")
    if not findings and not blind:
        out.append("这条链是通的：这套 PID 是向导生成的、回路在自动、完成位已清、"
                   "整定前过程稳定且输出在中心附近、整定中没动设定值、"
                   "结果更新并下载了，档位与想要的效果也对得上。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("PID 自整定：能不能启动、结果算不算数，十条码")
    L.append("")
    L.append("依据：官方《PID自整定》materialaggregation_469（2024-01-10）")
    L.append("")
    L.append("一、三个前提，缺一条就到此为止")
    L.append("  向导：官方「要使用PID调节控制面板，PID编程必须使用PID向导完成」")
    L.append("  自动：官方「要进行自整定的回路必须处于自动模式」")
    L.append("  稳定：过程值接近设定值、输出不乱跳、输出在量程中心附近")
    L.append("")
    L.append("二、「点了没反应」先查四处")
    L.append("  这套 PID 是不是向导生成的（不是就根本用不了）")
    L.append("  回路在不在自动")
    L.append("  完成位 ARES 的 Vm.7 是不是还是 1（官方：必须为 0 才能启动）")
    L.append("  同批整定是不是超过 8 路（官方：同一时间最多 8 个回路）")
    L.append("")
    L.append("三、回路表四个字节")
    L.append("  ACNTL Vx.0 = 1 启动 / 0 停止")
    L.append("  ASTAT Vv.0 = 1 进行中")
    L.append("  ARES  Vm.7 = 1 完成，低七位是结果代码")
    L.append("  ACNFG Vn.2 / Vn.3 = 动态响应档")
    L.append("  Vx/Vv/Vm/Vn 都是相对回路表首地址的偏移，绝对地址看 PIDx_DATA 符号表")
    L.append("")
    L.append("四、十条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("  AU7 有两种严重度：都没做是 ERROR，只更新未下载是 WARN")
    L.append("")
    L.append("五、判定先后")
    L.append("  AU0 -> AU1 -> AU2 -> AU3 -> AU4 -> AU5 -> AU6 -> AU7 -> AU8 -> AU9")
    L.append("  从「能不能做」到「这次能不能启」到「结果算不算数」：")
    L.append("  先认不出就没法判；再判这套 PID 有没有资格自整定；再判这一次能不能启动；")
    L.append("  再判过程有没有被破坏；再判结果有没有落地、档位对不对；最后对账。")
    L.append("")
    L.append("六、动态响应四档（选的是想要的效果，不是系统快慢）")
    L.append("  快    ：可能产生超调，欠阻尼            （默认值）")
    L.append("  中    ：在产生超调的边缘，临界阻尼")
    L.append("  慢    ：不会产生任何超调，过阻尼")
    L.append("  非常慢：不会产生任何超调，严重过阻尼")
    L.append("  官方：用户在这里指定需要达到的系统控制效果，而不是对系统本身响应快慢的判断。")
    L.append("")
    L.append("七、表要哪些列")
    L.append("  设备、回路号、PID来源、回路模式、整定前状态、输出位置、动态响应、")
    L.append("  完成位ARES、整定中改过设定值、整定后做了什么、期望效果、结论、备注")
    L.append("  必需：设备、回路号、结论。其余按情况填，填了才判。")
    L.append("  PID来源写「向导 / 指令块 / 手写」；回路模式写「自动 / 手动」；")
    L.append("  整定前状态写「稳定 / 不稳定」；输出位置写「中心附近 / 接近上限 / 接近下限」；")
    L.append("  动态响应写「快 / 中 / 慢 / 非常慢」；完成位写 1 或 0；")
    L.append("  整定后做了什么写「已更新并下载 / 只更新未下载 / 都没做」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("自整定不工作的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、先问「这套 PID 是谁生成的」")
    L.append("  不是 PID 向导生成的就到此为止——面板与自整定都只认向导那套参数表。")
    L.append("  能排除：手写算法、抄来的指令块这一整类「按钮没反应」。")
    L.append("")
    L.append("二、问「回路在自动吗」")
    L.append("  手动模式下按启动，整定不会开始。")
    L.append("  能排除：还在手动调试没切回自动这一类。")
    L.append("")
    L.append("三、看完成位 ARES 的 Vm.7，再数同批几路")
    L.append("  完成位还是 1 就启动不了——上一次整定完成后没人清，清 0 再按。")
    L.append("  同批超过 8 路，第 9 路按启动也不会报错，就是不动。")
    L.append("  能排除：按钮不变、也不报错这一类最沉默的「没反应」。")
    L.append("")
    L.append("四、看整定前的状态与输出位置")
    L.append("  过程值离设定值远、输出在乱跳 → 整定结果不可信，常见后果是看门狗超时。")
    L.append("  输出接近上限或下限 → 阶跃会碰限值，报错或推荐值非最优。")
    L.append("  能排除：整定「成功」了但参数永远调不到最好这一类。")
    L.append("")
    L.append("五、看结果有没有落地、档位对不对")
    L.append("  建议参数不是运行参数：点更新PLC之后还要下载整个项目才进 EEPROM。")
    L.append("  档位填的是「你要什么」，不是「系统有多快」；默认是「快」，而「快」可能超调。")
    L.append("  能排除：整定白做、以及「整定完还不如手调」。")
    L.append("")
    L.append("顺序为什么不能反：第一步判的是「这条路通不通」，第二到四步判的是")
    L.append("「这一次能不能启」，第五步判的是「结果算不算数」。前面不通的时候，")
    L.append("后面几项填得再对也没有意义。")
    return "\n".join(L)


# ---------------------------------------------------------------- calc
def _calc_text(lag: float | None, bias: float | None) -> tuple[str, int]:
    if lag is not None and bias is not None:
        return "滞后与偏差只给一个，不要同时给", 3
    if lag is None and bias is None:
        return "要给 --lag 或 --bias 之一", 3
    if lag is not None:
        if lag <= 0:
            return "滞后必须大于 0", 3
        b = lag * BIAS_RATIO
        L = [f"滞后 {lag:g}% → 偏差 {b:g}%（1:4）", ""]
        L.append(f"官方自动计算的缺省值：滞后 {LAG_DEFAULT:g}%、偏差 "
                 f"{LAG_DEFAULT * BIAS_RATIO:g}%（偏差是死区的 4 倍）")
        L.append("滞后是允许过程值偏离设定值的正负范围，用来压住噪声对自整定的干扰；")
        L.append("偏差是允许过程变量偏离设定值的峰峰值。改一个，另一个要按 1:4 跟着改。")
        return "\n".join(L), 0
    assert bias is not None
    if bias <= 0:
        return "偏差必须大于 0", 3
    low = bias / BIAS_RATIO
    L = [f"偏差 {bias:g}% → 滞后 {low:g}%（1:4）", ""]
    L.append(f"官方自动计算的缺省值：滞后 {LAG_DEFAULT:g}%、偏差 "
             f"{LAG_DEFAULT * BIAS_RATIO:g}%（偏差是死区的 4 倍）")
    L.append("精度要求高的系统可以把偏差调小，但反馈信号必须足够稳定，")
    L.append("且滞后要按 1:4 跟着改小。")
    return "\n".join(L), 0


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,回路号,PID来源,回路模式,整定前状态,输出位置,动态响应,"
                "完成位ARES,整定中改过设定值,整定后做了什么,期望效果,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []

    def add(obj, loop, src, mode, state, pos, resp, ares, spchg,
            applied, want, verdict, note):
        R.append([obj, loop, src, mode, state, pos, resp, ares, spchg,
                  applied, want, verdict, note])

    # ---- 干净行（三行）
    add("设备A", "1", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "正常", "档位中、允许少量超调，对得上")
    add("设备B", "2", "向导", "自动", "稳定", "中心附近", "快", "0", "否",
        "已更新并下载", "越快越好", "正常", "档位快、要快，对得上")
    add("设备C", "3", "向导", "自动", "稳定", "中心附近", "慢", "0", "否",
        "已更新并下载", "不允许超调", "正常", "档位慢、要无超调，对得上")

    # ---- AU0 认不出（三行）
    add("设备D", "x", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU0：回路号不是数字")
    add("设备E", "4", "向导", "自动", "稳定", "中段", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU0：位置认不出")
    add("设备F", "5", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "差不多", "有风险", "AU0：期望效果认不出")

    # ---- AU1 不是向导生成（两行）
    add("设备G", "6", "指令块", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU1：指令块不能自整定")
    add("设备H", "7", "手写", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU1：手写算法不能自整定")

    # ---- AU2 不在自动（两行）
    add("设备I", "8", "向导", "手动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU2：手动模式启动不了")
    add("设备J", "9", "向导", "手动", "稳定", "中心附近", "快", "0", "否",
        "已更新并下载", "越快越好", "有风险", "AU2：还在手动调试")

    # ---- AU3 完成位还是 1（两行）
    add("设备K", "10", "向导", "自动", "稳定", "中心附近", "中", "1", "否",
        "还没整定", "允许少量超调", "有风险", "AU3：完成位没清，按了没反应")
    add("设备L", "11", "向导", "自动", "稳定", "中心附近", "快", "1", "否",
        "还没整定", "越快越好", "有风险", "AU3：上一次整定的完成位还在")

    # ---- AU4 整定前未稳定（两行）
    add("设备M", "12", "向导", "自动", "不稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU4：输出在跳，整定算的是噪声")
    add("设备N", "13", "向导", "自动", "不稳定", "中心附近", "慢", "0", "否",
        "已更新并下载", "不允许超调", "有风险", "AU4：等不到穿越，看门狗超时")

    # ---- AU5 起点不在中心（两行）
    add("设备O", "14", "向导", "自动", "稳定", "接近上限", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "AU5：阶跃会顶到上限")
    add("设备P", "15", "向导", "自动", "稳定", "接近下限", "慢", "0", "否",
        "已更新并下载", "不允许超调", "有风险", "AU5：阶跃会碰下限")

    # ---- AU6 整定中改了设定值（两行）
    add("设备Q", "16", "向导", "自动", "稳定", "中心附近", "中", "0", "是",
        "已更新并下载", "允许少量超调", "有风险", "AU6：嫌慢把设定值调大了")
    add("设备R", "1", "向导", "自动", "稳定", "中心附近", "快", "0", "是",
        "已更新并下载", "越快越好", "有风险", "AU6：整定中改给定，整定作废")

    # ---- AU7 结果没落地（两行）
    add("设备S", "2", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "都没做", "允许少量超调", "有风险", "AU7：整定完什么都没做，等于白整")
    add("设备T", "3", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "只更新未下载", "允许少量超调", "有风险", "AU7：没下载，断电有风险")

    # ---- AU8 档位与期望不符（两行）
    add("设备U", "4", "向导", "自动", "稳定", "中心附近", "快", "0", "否",
        "已更新并下载", "不允许超调", "有风险", "AU8：默认就是快，快会超调")
    add("设备V", "5", "向导", "自动", "稳定", "中心附近", "非常慢", "0", "否",
        "已更新并下载", "越快越好", "有风险", "AU8：选了最慢还要求最快")

    # ---- AU9 结论与原因不符（两行，各带一条自己的码）
    add("设备W", "6", "向导", "自动", "稳定", "中心附近", "中", "1", "否",
        "还没整定", "允许少量超调", "正常", "AU9：明明完成位还是 1，却写正常")
    add("设备X", "7", "向导", "手动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "正常", "AU9：明明在手动，却写正常")

    # ---- 判不了的行（四行）
    add("设备Y", "8", "不确定", "自动", "稳定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "来源不确定，判不了资格")
    add("设备Z", "9", "向导", "自动", "不确定", "中心附近", "中", "0", "否",
        "已更新并下载", "允许少量超调", "有风险", "状态不确定，判不了稳没稳")
    add("设备AA", "10", "向导", "自动", "稳定", "中心附近", "中", "不确定", "否",
        "已更新并下载", "允许少量超调", "有风险", "完成位不确定")
    add("设备AB", "11", "向导", "自动", "稳定", "中心附近", "中", "0", "否",
        "不确定", "允许少量超调", "有风险", "启动正常但落地状态不确定")
    return R


def _demo_csv() -> str:
    buf = io.StringIO()
    buf.write(_DEMO_HEADER + "\n")
    for row in _demo_rows():
        buf.write(",".join(row) + "\n")
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="PID 自整定：能不能启动、结果算不算数的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三个前提、四个字节、十条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出二十八行样本 CSV")

    p_calc = sub.add_parser("calc", help="按 1:4 换算滞后与偏差")
    p_calc.add_argument("--lag", type=float, help="滞后（百分比）")
    p_calc.add_argument("--bias", type=float, help="偏差（百分比）")

    p_chk = sub.add_parser("check", help="核对现场表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "paths":
        print(_paths_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_csv())
        return 0
    if a.sub == "calc":
        text, code = _calc_text(a.lag, a.bias)
        print(text)
        return code

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    rows, err = load_rows(path)
    if err:
        print(err)
        return 3

    findings, blind = check(rows)
    if a.json:
        print(json.dumps({
            "rows": len(rows),
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, rows))

    if findings:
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
