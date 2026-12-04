#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""startup_check.py —— 上电后不运行：启动模式与硬件允许条件的核对。

离线只读。读一张现场表（CSV），判「为什么上电不进 RUN」这条链断在哪一环。

唯一依据：官方《组态启动选项》materialaggregation_403（2025-12-10）。

用法：
  python scripts/startup_check.py map
  python scripts/startup_check.py paths
  python scripts/startup_check.py demo
  python scripts/startup_check.py check 启动表.csv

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

MODE_STOP = "STOP"
MODE_RUN = "RUN"
MODE_LAST = "LAST"
MODE_UNK = "不确定"
MODES = (MODE_STOP, MODE_RUN, MODE_LAST, MODE_UNK)

ACTUALS = (MODE_STOP, MODE_RUN, MODE_UNK)

WANT_RUN = "上电就运行"
WANT_STOP = "上电停着"
WANT_UNK = "不确定"
WANTS = (WANT_RUN, WANT_STOP, WANT_UNK)

YN = ("是", "否", "不确定")

VERDICTS = ("正常", "有风险", "不确定")

# 官方列出的四个会让运行中的 CPU 进 STOP 的原因，用于 SU2 的文案
STOP_CAUSES = ("信号模块故障", "扫描看门狗超时", "存储卡插入", "上电不稳定事件")

CHECK_CODES = tuple(f"SU{i}" for i in range(8))
# SU6 判的是「勾了允许所以能进 RUN」这个事实，缺失通道行为官方没写，所以只有它降级
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["SU6"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "SU0": "认不出（启动模式、三个是否、上电后实际模式、期望、结论）",
    "SU1": "模式是 STOP（默认值）而现场期望上电就运行",
    "SU2": "模式是 LAST 且历史上进过 STOP（每次上电都停，不会自恢复）",
    "SU3": "组态模块数多于实际且未允许缺少硬件",
    "SU4": "组态与实际不一致且未允许硬件配置错误",
    "SU5": "上电后实际模式与设置不符（系统块没下载或被覆盖）",
    "SU6": "允许了缺失或错配，这是带病运行",
    "SU7": "结论写正常但推出来的原因不是正常",
}

BOUNDARY = [
    "只判这张表填的值自不自洽，不读工程、不连设备、不改系统块",
    "上电瞬间输出会不会动归 dio-cfg.md 的 STOP 替换值，这一篇不判",
    "允许缺少硬件之后缺失模块的通道读到什么值，官方这一页没写，不判",
    "冷启动与保持区的关系，官方这一页没提，不判也不外推",
    "看门狗超时的阈值与原因归 scan-check.md，这一篇只说它会留下 STOP 记忆",
    "存储卡里有没有程序、会不会覆盖，归 memcard.md，这一篇只引「插卡会让 LAST 停在 STOP」",
    "模块本身好不好归 hw_diag_check.py，这一篇只判允不允许它缺席",
    "各固件版本是否都有这两个允许条件，官方这一页没给，不跨代外推",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "obj": ("obj", "设备", "设备名", "站", "站名", "CPU"),
    "mode": ("mode", "启动模式", "模式", "CPU 模式", "启动选项"),
    "miss": ("miss", "允许缺少硬件", "缺少硬件", "允许缺件"),
    "err": ("err", "允许硬件配置错误", "硬件配置错误", "允许错配"),
    "cfgn": ("cfgn", "组态模块数", "组态数", "组态模块"),
    "actn": ("actn", "实际模块数", "实际数", "实际模块"),
    "match": ("match", "组态与实际一致", "是否一致", "一致"),
    "actual": ("actual", "上电后实际模式", "实际模式", "上电后"),
    "hist": ("hist", "历史上进过 STOP", "进过 STOP", "历史"),
    "want": ("want", "期望", "期望行为", "现场期望"),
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
def parse_mode(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "启动模式为空"
    if _unk(t):
        return MODE_UNK, None
    # LAST 先判：「上一次运行模式」里含着「运行」，先判 RUN 会判错
    if "LAST" in t or "上次" in t or "上一次" in t:
        return MODE_LAST, None
    if "STOP" in t or "停止" in t:
        return MODE_STOP, None
    if "RUN" in t or "运行" in t:
        return MODE_RUN, None
    return None, f"启动模式「{raw}」认不出（STOP / RUN / LAST）"


def parse_actual(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "上电后实际模式为空"
    if _unk(t):
        return MODE_UNK, None
    # 上一次/上次 先判：这两个词里可能还带着「运行」，先判 RUN 会把 LAST 认成 RUN，
    # 而 RUN 正好是「看起来对」的答案，SU5 就永远不报了
    if "LAST" in t or "上次" in t or "上一次" in t:
        return None, (f"上电后实际模式「{raw}」认不出：实际只能是 STOP 或 RUN，"
                      f"LAST 是设置项不是观测值")
    if "STOP" in t or "停止" in t:
        return MODE_STOP, None
    if "RUN" in t or "运行" in t:
        return MODE_RUN, None
    return None, f"上电后实际模式「{raw}」认不出（STOP / RUN）"


def parse_yn(text: str | None, label: str) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, f"{label} 为空"
    if _unk(t):
        return "不确定", None
    # 布尔一律先判否：「不是」「没有勾」「未勾」里都含着「是」或「勾」
    if (t in ("否", "N", "NO", "FALSE", "不") or t.startswith("不")
            or t.startswith("没") or t.startswith("未") or t.startswith("非")):
        return "否", None
    if t in ("是", "Y", "YES", "TRUE", "有", "勾了") or t.startswith("是"):
        return "是", None
    return None, f"{label}「{raw}」认不出（是 / 否）"


def parse_want(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "期望为空"
    if _unk(t):
        return WANT_UNK, None
    # 停着先判：「不需要运行」里含着「运行」
    if "停" in t or "STOP" in t or "不运行" in t or "不需要" in t:
        return WANT_STOP, None
    if "运行" in t or "RUN" in t:
        return WANT_RUN, None
    return None, f"期望「{raw}」认不出（上电就运行 / 上电停着）"


def parse_verdict(text: str | None) -> tuple[str | None, str | None]:
    raw = _s(text)
    t = _up(raw).replace(" ", "")
    if not t:
        return None, "结论为空"
    if _unk(t):
        return "不确定", None
    # 「不正常」里含着「正常」，否定先判
    if (t.startswith("不") or "有风险" in t or "不正常" in t or "有问题" in t
            or "异常" in t or t.startswith("非")):
        return "有风险", None
    if "正常" in t:
        return "正常", None
    return None, f"结论「{raw}」认不出（正常 / 有风险）"


def parse_count(text: str | None, label: str) -> tuple[int | None, str | None]:
    raw = _s(text)
    if not raw:
        return None, f"{label}为空"
    t = raw.replace(",", "").replace("，", "").strip()
    if not re.fullmatch(r"[0-9]+", t):
        return None, f"{label}「{raw}」不是非负整数"
    return int(t), None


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
    need = ("obj", "mode", "verdict")
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"obj": "设备", "mode": "启动模式", "verdict": "结论"}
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


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "severity": SEVERITY[code]})


def _mode_disp(m: str) -> str:
    return {MODE_STOP: "STOP", MODE_RUN: "RUN", MODE_LAST: "LAST"}.get(m, m)


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []

    for r in rows:
        where = _label(r)

        mode, mode_err = parse_mode(r.get("mode"))
        verdict, verdict_err = parse_verdict(r.get("verdict"))

        # ---- SU0 认不出
        if mode is None or verdict is None:
            _add(findings, "SU0", where, mode_err or verdict_err or "认不出")
            continue
        if mode == MODE_UNK:
            blind.append(f"{where}：启动模式填的是「不确定」，"
                         f"判不出是 STOP、RUN 还是 LAST")
            continue

        want, want_err = parse_want(r.get("want"))
        miss, miss_err = parse_yn(r.get("miss"), "允许缺少硬件")
        allow_err, allow_err_msg = parse_yn(r.get("err"), "允许硬件配置错误")
        match, match_err = parse_yn(r.get("match"), "组态与实际一致")
        actual, actual_err = parse_actual(r.get("actual"))
        hist, hist_err = parse_yn(r.get("hist"), "历史上进过 STOP")
        cfgn, cfgn_err = parse_count(r.get("cfgn"), "组态模块数")
        actn, actn_err = parse_count(r.get("actn"), "实际模块数")

        # 是/否 列填了认不出的词，也归 SU0；空着不算填错，留给各自的判不了分支
        for msg in (miss_err, allow_err_msg, match_err, hist_err,
                    actual_err, cfgn_err, actn_err):
            if msg and "为空" not in msg:
                _add(findings, "SU0", where, msg)
                break

        before = len(findings)

        # ---- SU1 模式是 STOP 而期望上电就运行
        if mode == MODE_STOP:
            if want is None:
                blind.append(f"{where}：{want_err}，判不出「STOP」是不是问题")
            elif want == WANT_RUN:
                _add(findings, "SU1", where,
                     f"启动模式是 STOP，而现场期望上电就运行。官方把 STOP 写成"
                     f"「默认选项」——这一页不改，CPU 上电本来就进 STOP，"
                     f"不是坏了，是没设")

        # ---- SU2 模式是 LAST 且历史进过 STOP
        if mode == MODE_LAST:
            if hist is None:
                blind.append(f"{where}：{hist_err}，判不出 LAST 会记住哪一次的状态")
            elif hist == "是":
                _add(findings, "SU2", where,
                     f"启动模式是 LAST，而这一台历史上进过 STOP。官方："
                     f"「CPU 进入 STOP 模式后，每次上电时 CPU 都会继续进入 STOP 模式。"
                     f"必须通过 STEP 7-Micro/WIN SMART 将 CPU 恢复到 RUN 模式。」"
                     f"四个来源是" + "、".join(STOP_CAUSES))

        # ---- SU3 组态模块数多于实际且未允许缺少硬件
        if cfgn is not None and actn is not None and cfgn > actn:
            if miss is None:
                blind.append(f"{where}：{miss_err}，判不出缺件算不算允许")
            elif miss == "否":
                extra = ("所以即使启动模式设的是 RUN，上电仍会进 STOP。"
                         if mode == MODE_RUN else "")
                _add(findings, "SU3", where,
                     f"组态里有 {cfgn} 个模块，实际只有 {actn} 个，"
                     f"而「允许缺少硬件」没勾。官方：实际硬件配置少于组态的硬件配置时，"
                     f"不勾这一项、且有任一禁止条件为真，CPU 进入 STOP 模式。{extra}")

        # ---- SU4 组态与实际不一致且未允许硬件配置错误
        if match == "否":
            if allow_err is None:
                blind.append(f"{where}：{allow_err_msg}，判不出错配算不算允许")
            elif allow_err == "否":
                extra = ("所以即使启动模式设的是 RUN，上电仍会进 STOP。"
                         if mode == MODE_RUN else "")
                _add(findings, "SU4", where,
                     f"组态与实际不一致，而「允许硬件配置错误」没勾。官方："
                     f"CPU 中存储的硬件配置与实际存在的设备之间存在差别，导致配置错误"
                     f"（例如离散输入模块取代了组态的离散输出模块）时，不勾这一项会进 STOP。{extra}")

        # ---- SU5 上电后实际模式与设置不符
        if actual is not None and actual != MODE_UNK and mode in (MODE_STOP, MODE_RUN):
            if actual != mode:
                _add(findings, "SU5", where,
                     f"设置的是 {_mode_disp(mode)}，上电后实际是 "
                     f"{_mode_disp(actual)}。设置与观测不符说明这份系统块没进 CPU——"
                     f"没下载下去，或者被存储卡里的程序盖掉了")
        elif actual is None and actual_err:
            blind.append(f"{where}：{actual_err}")

        # ---- SU6 允许了缺失或错配：带病运行
        sick = ((miss == "是" and cfgn is not None and actn is not None
                 and cfgn > actn)
                or (allow_err == "是" and match == "否"))
        if sick:
            _add(findings, "SU6", where,
                 "勾了允许条件，所以能进 RUN——但这是带病运行。官方只说「允许以 RUN "
                 "模式运行」，没说缺失的通道读什么、类型互换的模块行为是什么；"
                 "程序里按全模块存在写的那部分要自己核")

        # ---- SU7 结论与推出的原因不符
        if verdict == "正常" and len(findings) > before:
            _add(findings, "SU7", where,
                 "结论写的是「正常」，但这一行至少有一条上面列出的原因。"
                 "上电不运行不是正常状态，先把结论改成有风险再往下查")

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
        out.append("这条链是通的：启动模式与现场期望一致、硬件数量与内容都对得上"
                   "（或者该勾的允许条件勾了）、上电后实际进的就是设置的那个模式。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out)


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("上电后不运行：三种启动模式、两个硬件允许条件、八条码")
    L.append("")
    L.append("依据：官方《组态启动选项》materialaggregation_403（2025-12-10）")
    L.append("")
    L.append("一、CPU 模式三个选项")
    L.append("  STOP ：上电或重启后始终进 STOP（默认选项）")
    L.append("  RUN  ：上电或重启后始终进 RUN（CPU 独立运行、不连软件时是正确选择）")
    L.append("  LAST ：进上一次上电或重启前存在的工作模式（用于开发调试）")
    L.append("")
    L.append("二、LAST 的两个坑")
    L.append("  坑一：LAST 记的不是你想要的状态，是上一次的实际状态。")
    L.append("  坑二：进过 STOP 之后每次上电都继续进 STOP，不会自恢复，")
    L.append("        必须用 STEP 7-Micro/WIN SMART 手动切回 RUN。")
    L.append("  四个会让运行中的 CPU 进 STOP 的原因：")
    for c in STOP_CAUSES:
        L.append(f"    · {c}")
    L.append("")
    L.append("三、两个硬件允许条件（不勾就是不允许）")
    L.append("  允许缺少硬件    ：实际硬件配置少于组态的硬件配置（判数量）")
    L.append("  允许硬件配置错误：配置与实际有差别，例如离散输入模块取代组态的")
    L.append("                    离散输出模块（判内容）")
    L.append("  官方：不选择以上选项之一或全部，并有任一禁止条件为真，则 CPU 进入 STOP。")
    L.append("  两条是「或」：只勾一个，另一个条件为真照样停。")
    L.append("")
    L.append("四、八条码")
    for c in CHECK_CODES:
        L.append(f"  {c} [{SEVERITY[c]}] {_CODE_DESC[c]}")
    L.append("")
    L.append("五、判定先后")
    L.append("  SU0 -> SU1 -> SU2 -> SU3 -> SU4 -> SU5 -> SU6 -> SU7")
    L.append("  从设置本身往外走：先认不出就没法判；再判设置值本身（STOP 是默认、")
    L.append("  LAST 有记忆）；再判硬件条件（数量、内容）；再看实际表现；")
    L.append("  SU6 是提醒放在实测之后；SU7 是对账最后做。")
    L.append("")
    L.append("六、表要哪些列")
    L.append("  设备、启动模式、允许缺少硬件、允许硬件配置错误、组态模块数、")
    L.append("  实际模块数、组态与实际一致、上电后实际模式、历史上进过 STOP、")
    L.append("  期望、结论、备注")
    L.append("  必需：设备、启动模式、结论。其余按情况填，填了才判。")
    L.append("  启动模式写 STOP / RUN / LAST；上电后实际模式只写 STOP / RUN；")
    L.append("  期望写「上电就运行」或「上电停着」。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- paths
def _paths_text() -> str:
    L: list[str] = []
    L.append("上电不跑的五步排查，以及每一步能排除什么")
    L.append("")
    L.append("一、看系统块「启动」页的模式")
    L.append("  是 STOP 就结束了——那是默认值，不是故障。")
    L.append("  能排除：新项目没改系统块这一类的全部情况。")
    L.append("")
    L.append("二、是 LAST 的话，问一句「之前有没有停过」")
    L.append("  停过就是自我延续，不会自己恢复。先手动切 RUN，再查那次为什么停。")
    L.append("  能排除：看门狗、模块故障、插卡、上电不稳这四类留下的记忆。")
    L.append("")
    L.append("三、数模块")
    L.append("  组态里有几个、机架上实际几个。少了就看「允许缺少硬件」勾没勾。")
    L.append("  能排除：备件没到、少装一个模块就上电这一类。")
    L.append("")
    L.append("四、对型号")
    L.append("  数量对但型号不对，看「允许硬件配置错误」勾没勾。")
    L.append("  能排除：拿 DI 顶 DO 位置这一类。")
    L.append("")
    L.append("五、看实际")
    L.append("  设置是 RUN、硬件也允许，上电还是 STOP——说明这份系统块没进 CPU。")
    L.append("  能排除：前四步都对但仍然不跑的情况，指向下载与存储卡。")
    L.append("")
    L.append("顺序为什么不能反：前四步判的是「设置对不对」，第五步判的是")
    L.append("「设置有没有生效」。先做前四步，第五步才有意义——否则你分不清")
    L.append("是设错了还是没下进去。")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
_DEMO_HEADER = ("设备,启动模式,允许缺少硬件,允许硬件配置错误,组态模块数,实际模块数,"
                "组态与实际一致,上电后实际模式,历史上进过 STOP,期望,结论,备注")


def _demo_rows() -> list[list[str]]:
    R: list[list[str]] = []
    # ---- 干净行（三行）
    R.append(["设备A", "RUN", "否", "否", "3", "3", "是", "RUN", "否",
              "上电就运行", "正常", "设置与期望一致，硬件也对得上"])
    R.append(["设备B", "STOP", "否", "否", "2", "2", "是", "STOP", "否",
              "上电停着", "正常", "本来就要停着，STOP 不是问题"])
    R.append(["设备C", "LAST", "否", "否", "4", "4", "是", "RUN", "否",
              "上电就运行", "正常", "LAST 没停过，记住的是 RUN"])

    # ---- SU0 认不出（三行）
    R.append(["设备D", "自动", "否", "否", "3", "3", "是", "RUN", "否",
              "上电就运行", "有风险", "SU0：启动模式不是三种之一"])
    R.append(["设备E", "RUN", "否", "否", "3", "3", "是", "RUN", "否",
              "上电就运行", "大概吧", "SU0：结论认不出"])
    R.append(["设备F", "", "否", "否", "3", "3", "是", "RUN", "否",
              "上电就运行", "正常", "SU0：启动模式为空"])

    # ---- SU1 STOP 而期望运行（两行）
    R.append(["设备G", "STOP", "否", "否", "3", "3", "是", "STOP", "否",
              "上电就运行", "有风险", "SU1：默认值没改"])
    R.append(["设备H", "STOP（默认没改）", "否", "否", "3", "3", "是", "STOP", "否",
              "上电就运行", "有风险", "SU1：括号里写明了没改"])

    # ---- SU2 LAST 且历史进过 STOP（两行）
    R.append(["设备I", "LAST", "否", "否", "3", "3", "是", "STOP", "是",
              "上电就运行", "有风险", "SU2：停过一次就一直停"])
    R.append(["设备J", "上一次运行模式", "否", "否", "3", "3", "是", "STOP", "是",
              "上电就运行", "有风险", "SU2：写法换成中文也认"])

    # ---- SU3 数量不符且未允许（两行）
    R.append(["设备K", "STOP", "否", "否", "4", "3", "不确定", "STOP", "否",
              "上电停着", "有风险", "SU3：组态 4 实际 3，没允许"])
    R.append(["设备L", "STOP", "否", "否", "5", "2", "不确定", "STOP", "否",
              "上电停着", "有风险", "SU3：差得更多"])

    # ---- SU4 内容不一致且未允许（两行）
    R.append(["设备M", "STOP", "否", "否", "3", "3", "否", "STOP", "否",
              "上电停着", "有风险", "SU4：数量对但型号不对"])
    R.append(["设备N", "RUN", "否", "否", "3", "3", "否", "STOP", "否",
              "上电就运行", "有风险", "SU4 + SU5：设了 RUN 却停在 STOP"])

    # ---- SU5 实际与设置不符（两行）
    R.append(["设备O", "RUN", "否", "否", "3", "3", "是", "STOP", "否",
              "上电就运行", "有风险", "SU5：系统块没进 CPU"])
    R.append(["设备P", "STOP", "否", "否", "3", "3", "是", "RUN", "否",
              "上电停着", "有风险", "SU5：设了 STOP 却跑起来了"])

    # ---- SU6 带病运行（两行）
    R.append(["设备Q", "RUN", "是", "否", "4", "3", "不确定", "RUN", "否",
              "上电就运行", "有风险", "SU6：允许了缺件，能跑但带病"])
    R.append(["设备R", "RUN", "否", "是", "3", "3", "否", "RUN", "否",
              "上电就运行", "有风险", "SU6：允许了错配，能跑但带病"])

    # ---- SU7 结论与原因不符（两行）
    R.append(["设备S", "STOP", "否", "否", "3", "3", "是", "STOP", "否",
              "上电就运行", "正常", "SU7：明明有 SU1 却写正常"])
    R.append(["设备T", "LAST", "否", "否", "3", "3", "是", "STOP", "是",
              "上电就运行", "正常", "SU7：明明有 SU2 却写正常"])

    # ---- 判不了的行（五行）
    R.append(["设备U", "不确定", "否", "否", "3", "3", "是", "RUN", "否",
              "上电就运行", "有风险", "模式不确定，整行判不了"])
    R.append(["设备V", "STOP", "否", "否", "3", "3", "是", "STOP", "否",
              "", "有风险", "期望空，判不出 STOP 算不算问题"])
    R.append(["设备W", "LAST", "否", "否", "3", "3", "是", "STOP", "",
              "上电就运行", "有风险", "历史空，判不出 LAST 记住哪一次"])
    R.append(["设备X", "STOP", "", "否", "4", "3", "不确定", "STOP", "否",
              "上电停着", "有风险", "允许缺少硬件空"])
    R.append(["设备Y", "STOP", "否", "", "3", "3", "否", "STOP", "否",
              "上电停着", "有风险", "允许配置错误空"])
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
        description="上电后不运行：启动模式与硬件允许条件的核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三种模式、两个允许条件、八条码与判定先后")
    sub.add_parser("paths", help="五步排查与每一步能排除什么")
    sub.add_parser("demo", help="输出二十五行样本 CSV")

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
