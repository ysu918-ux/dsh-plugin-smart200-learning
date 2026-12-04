#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dio_cfg_check.py — 数字量 I/O 组态核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：到 v5.36.0 为止，包内关于「数字量输入」只有一句「输入滤波」，
而系统块这一层**完全没有被核对过**。可现场三条最常见的「PLC 好像坏了」全在这一层：

  1. **按钮按一下没反应**——新工程默认滤波 **6.4 ms**，手按一下只有几十毫秒没问题，
     但接近开关、光电、编码器给的窄脉冲一进滤波就被滤掉了。官方原话：
     「输入状态改变时，输入必须在时延期限内保持在新状态，才能被认为有效。」
     所以**脉宽 < 滤波时间 = 一定抓不到**，这是可以直接算的。
  2. **开了脉冲捕捉还是漏**——官方原话：「脉冲捕捉功能在输入通过输入滤波器之后对输入
     进行操作，您必须调整输入滤波时间，以防滤波器过滤掉脉冲。」所以「勾了捕捉」不等于
     「抓得到」：滤波这一关先把它滤没了，捕捉根本没机会锁存。
  3. **STOP 之后气缸掉了 / 输出乱动**——系统块里「数字量输出」只有两种策略：
     勾「冻结在最后状态」，或者不勾、改用「替换值」。**替换值只在没勾冻结时生效**，
     所以「既勾冻结又填了替换值」等于替换值被忽略，现场会以为设置没保存。

它查这些（D 系列）：
  D0  ERROR  输入点地址 / 滤波值 / 输出点认不出
  D1  ERROR  滤波时间超出 0.2~12.8 ms（也不在 0.2~12.8 μs 区间内）
  D2  ERROR  该输入点只支持限定设置（6.4 ms / 12.8 ms / 不过滤），却填了扩展档位
  D3  WARN   滤波值不在官方等比档位上（可能是手填或抄错）
  D4  ERROR/WARN  启用脉冲捕捉的点数超过该型号上限
  D5  ERROR  最短脉宽 < 滤波时间（脉冲在滤波级就被滤掉，开不开捕捉都一样）
  D6  WARN   最短脉宽 < 2 倍滤波时间（余量不足）
  D7  WARN   脉宽够过滤波，但没开脉冲捕捉，且脉宽 < 扫描周期（可能漏）
  D8  INFO   没填滤波时间，按默认 6.4 ms 判
  D9  ERROR  声明用于高速计数，但滤波时间对应的频率上限低于目标频率
  D10 WARN   输出：勾了「冻结在最后状态」又设了替换值（替换值不生效）
  D11 WARN   输出：停机要求是「保持」，却没勾冻结
  D12 INFO   输出：没勾冻结也没设替换值 → 按默认替换值 OFF(0) 全部断开

用法：
  python dio_cfg_check.py demo
  python dio_cfg_check.py map
  python dio_cfg_check.py calc --filter 6.4ms
  python dio_cfg_check.py calc --pulse 2ms
  python dio_cfg_check.py calc --model ST60 --fw V2
  python dio_cfg_check.py check 数字量组态.csv [--model ST60] [--fw V2] [--scan 10ms] [--json]

CSV 列（一行一个点，表头可用中文别名，顺序随意）：
  model / 型号            选填（也可用 --model 整表给一次）
  fw / 固件               选填：V2 / V3（也可用 --fw）
  point / 点              必填：I0.0 / Q0.1
  role / 用途             选填：普通 / 按钮 / 接近开关 / 高速计数 / 编码器
  filter / 滤波时间       选填：6.4ms / 12.8us / 不过滤；不填按默认 6.4 ms
  pulse_catch / 脉冲捕捉  选填：是 / 否
  pulse_ms / 最短脉宽     选填：2ms / 400us
  target_hz / 目标频率    选填，用于高速计数那一路
  stop_hold / STOP冻结    选填：是 / 否（输出侧）
  stop_value / 替换值     选填：0 / 1 / —（输出侧）
  stop_require / 停机要求 选填：保持 / 断开 / 不关心（输出侧）

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区；3 输入错。

边界：**系统块设置离线读不到**（`.smart` 的 zlib 明文里没有输入滤波与脉冲捕捉字段），
      所以这张表必须由用户从「系统块 → 数字量输入/输出」抄过来，本工具不猜。
      V3 的 ST20/ST30 脉冲捕捉点数、V3 前 16 点以外输入点的滤波档位、
      脉冲捕捉与高速计数同点是否互斥，官方这两页都没写，只报盲区。
      高速计数组态本身（模式、地址、预置值）归 hsc_check.py，本工具只管滤波这一层。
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

# 官方口径（西门子下载中心「数字量输入」「数字量输出」两页）
DEFAULT_FILTER_S = 6.4e-3           # 默认滤波时间 6.4 ms
FILTER_MS_TIERS = (0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8)   # 扩展设置：0.2~12.8 ms 共七档
FILTER_US_TIERS = (0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8)   # 扩展设置：0.2~12.8 μs 共七档
MS_TIERS_S = tuple(t * 1e-3 for t in FILTER_MS_TIERS)
US_TIERS_S = tuple(t * 1e-6 for t in FILTER_US_TIERS)
# 限定设置：只有这三项
LIMITED_SET_S = (6.4e-3, 12.8e-3, 0.0)

# 扩展设置的输入点个数（V2 前 14 点 I0.0-I0.7 + I1.0-I1.5；V3 前 16 点 I0.0-I1.7）
EXT_LIMIT = {"V2": 14, "V3": 16}
# 只有 SR20 的**全部**输入点都支持扩展列表（官方单列一句）
ALL_EXT_MODELS = {"SR20"}

# 脉冲捕捉点数：型号 → (本体, 装 SB DT04 之后)。V3 的 ST20/ST30 官方此页未列。
PULSE_CATCH = {
    ("V2", "SR20"): (12, 14), ("V2", "ST20"): (12, 14),
    ("V2", "SR30"): (14, 16), ("V2", "ST30"): (14, 16),
    ("V2", "SR40"): (14, 16), ("V2", "ST40"): (14, 16),
    ("V2", "SR60"): (14, 16), ("V2", "ST60"): (14, 16),
    ("V3", "SR40"): (16, 20), ("V3", "ST40"): (16, 20),
    ("V3", "SR60"): (16, 20), ("V3", "ST60"): (16, 20),
}
MODELS = ("SR20", "ST20", "SR30", "ST30", "SR40", "ST40", "SR60", "ST60")

HSC_ROLE_HINTS = ("高速计数", "hsc", "编码器", "encoder", "计数")

FIELDS = {
    "model": ("model", "型号", "cpu", "cpu型号"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "point": ("point", "点", "地址", "点位"),
    "role": ("role", "用途", "功能", "信号类型"),
    "filter": ("filter", "滤波时间", "滤波", "输入滤波", "输入延迟", "延迟"),
    "pulse_catch": ("pulse_catch", "脉冲捕捉", "脉冲捕捉位", "捕捉"),
    "pulse_ms": ("pulse_ms", "最短脉宽", "脉宽", "脉冲宽度", "最小脉宽"),
    "target_hz": ("target_hz", "目标频率", "频率", "最大频率"),
    "stop_hold": ("stop_hold", "stop冻结", "冻结", "冻结最后状态"),
    "stop_value": ("stop_value", "替换值", "替代值"),
    "stop_require": ("stop_require", "停机要求", "停机行为", "安全状态"),
}

RE_TIME = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|毫秒|us|μs|µs|微秒)?", re.I)
RE_POINT = re.compile(r"([IQ])\s*(\d)\s*[.．]\s*([0-7])", re.I)


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias.lower():
                return (v or "").strip()
    return ""


def parse_time(text: str) -> tuple[float | None, str, str]:
    """滤波时间 / 脉宽 → (秒, 单位标记, 原文)。

    返回秒数用 float；「不过滤」「无」「0」都归成 0.0 秒。
    认不出返回 (None, '', 原文)。不带单位时按毫秒（系统块里默认口径是 ms）。
    """
    s = (text or "").strip()
    if not s:
        return None, "", ""
    low = s.lower().replace(" ", "")
    if low in ("不过滤", "无", "none", "关闭", "off", "-", "—"):
        return 0.0, "none", s
    m = RE_TIME.search(s)
    if not m:
        return None, "", s
    v = float(m.group(1))
    unit = (m.group(2) or "ms").lower()
    if unit in ("us", "μs", "µs", "微秒"):
        return v * 1e-6, "us", s
    return v * 1e-3, "ms", s


def parse_point(text: str) -> tuple[str, int] | None:
    """I0.0 / Q0.1 → ('I', 0) / ('Q', 1)。第二项是「第几个点」，从 0 数。"""
    m = RE_POINT.search(text or "")
    if not m:
        return None
    return m.group(1).upper(), int(m.group(2)) * 8 + int(m.group(3))


def norm_bool(text: str) -> bool | None:
    s = (text or "").strip().lower().replace(" ", "")
    if not s:
        return None
    if s in ("是", "y", "yes", "1", "true", "勾选", "启用", "√"):
        return True
    if s in ("否", "n", "no", "0", "false", "未选", "不启用", "×"):
        return False
    return None


def norm_model(text: str) -> str | None:
    up = (text or "").upper().replace(" ", "")
    for m in MODELS:
        if m in up:
            return m
    return None


def norm_fw(text: str) -> str | None:
    up = (text or "").upper().replace(" ", "")
    if not up:
        return None
    if "V3" in up or up.startswith("3"):
        return "V3"
    if "V2" in up or up.startswith("2"):
        return "V2"
    return None


def fmt_time(sec: float | None) -> str:
    if sec is None:
        return "—"
    if sec == 0:
        return "不过滤"
    if sec < 1e-3:
        return f"{sec * 1e6:g} μs"
    return f"{sec * 1e3:g} ms"


def hz_from_filter(sec: float) -> float | None:
    """官方「最大可检测频率 = 1/(2×滤波时间)」，与 hsc_check.py 同一个公式。"""
    if sec is None or sec <= 0:
        return None
    return 1.0 / (2.0 * sec)


def in_tiers(value: float, tiers) -> bool:
    """档位匹配必须带容差：`6.4*1e-3` 与字面量 `6.4e-3` 在浮点上可能差最后一位，
    直接 `in` 会让「填 6.4ms 的合法行」被判成「不在档位上」。"""
    return any(abs(value - t) <= 1e-12 for t in tiers)


def load_rows(path: Path, model: str | None, fw: str | None) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "组态表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "组态表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        raw_point = _pick(row, "point")
        if not raw_point:
            continue
        f_sec, f_unit, f_raw = parse_time(_pick(row, "filter"))
        p_sec, _, p_raw = parse_time(_pick(row, "pulse_ms"))
        out.append({
            "line": i,
            "model": norm_model(_pick(row, "model")) or model,
            # 原始文本留着：型号认不出时要能说出用户写的是什么，
            # 不能像以前那样静默丢进 None 然后当「没给型号」处理
            "model_raw": _pick(row, "model") or "",
            "fw": norm_fw(_pick(row, "fw")) or fw,
            "point_raw": raw_point,
            "point": parse_point(raw_point),
            "role": _pick(row, "role"),
            "filter": f_sec,
            "filter_unit": f_unit,
            "filter_raw": f_raw,
            "pulse_catch": norm_bool(_pick(row, "pulse_catch")),
            "pulse": p_sec,
            "pulse_raw": p_raw,
            "target_hz": _num(_pick(row, "target_hz")),
            "stop_hold": norm_bool(_pick(row, "stop_hold")),
            "stop_value": _pick(row, "stop_value"),
            "stop_require": _pick(row, "stop_require"),
        })
    if not out:
        return [], "组态表里没有一行填了点地址"
    return out, None


def _num(text: str) -> float | None:
    s = (text or "").strip().replace(",", "")
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    v = float(m.group(1))
    return v * 1000.0 if re.search(r"k", s, re.I) else v


def is_hsc(role: str) -> bool:
    low = (role or "").lower()
    return any(h in low for h in HSC_ROLE_HINTS)


BOUNDARY = [
    "系统块设置离线读不到（.smart 的 zlib 明文里没有输入滤波与脉冲捕捉字段），"
    "所以组态表必须由人从「系统块 → 数字量输入/输出」抄过来，本工具不猜",
    "滤波只作用于输入的硬件采样，不改变程序内部的逻辑与地址",
    "高速计数组态本身（模式、地址、预置值、中断号）归 hsc_check.py，本工具只管滤波这一层",
    "继电器输出与晶体管输出的差异不影响「冻结/替换值」这两条策略本身",
]

CHECK_CODES = ["D0", "D1", "D2", "D3", "D4", "D5", "D6",
               "D7", "D8", "D9", "D10", "D11", "D12"]


def check(rows: list[dict], scan_s: float | None) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    caught = 0
    caught_blind = False

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    # 型号给了却认不出：以前这里静默丢成 None，于是「型号相关的两条」（D2 的
    # SR20 特例、D4 的脉冲捕捉上限）一条都没判，报告照样说「没有发现问题」并退 0。
    # 现在显式记盲区，把用户写的那串原样回显。
    unknown_models = sorted({r["model_raw"] for r in rows
                             if r["model_raw"] and r["model"] is None})
    if unknown_models:
        blind.append("、".join(f"「{m}」" for m in unknown_models)
                     + "不在官方《数字量输入》页的型号表里（该页只列 SR20 / ST20 / "
                     "SR30 / ST30 / SR40 / ST40 / SR60 / ST60 八个标准型）："
                     "D4 的脉冲捕捉点数上限对它不判，D2 仍按固件的点数上限判、"
                     "SR20 那条特例不适用——别把别的型号的数套上去")

    for r in rows:
        subj = f"{r['point_raw']}（第 {r['line']} 行）"

        if r["point"] is None:
            add("D0", "ERROR", subj, f"点地址认不出：{r['point_raw'] or '(空)'}",
                "写 I0.0 ~ I3.7 或 Q0.0 ~ Q3.7 这种「字节.位」格式")
            continue
        kind, idx = r["point"]
        is_input = kind == "I"

        # 脉冲捕捉点数（只数输入侧的「是」）
        if is_input and r["pulse_catch"]:
            caught += 1

        # ---------------- 输入侧 ----------------
        if is_input:
            f = r["filter"]
            f_defaulted = False
            if f is None:
                if r["pulse"] is not None or r["target_hz"] is not None:
                    add("D8", "INFO", subj,
                        f"没填滤波时间，按系统块默认 {fmt_time(DEFAULT_FILTER_S)} 判",
                        "新工程默认就是 6.4 ms；要抓窄脉冲必须显式改小",
                        basis="official")
                f = DEFAULT_FILTER_S
                f_defaulted = True

            bad_range = False
            if f > 0 and not (MS_TIERS_S[0] <= f <= MS_TIERS_S[-1]) \
                    and not (US_TIERS_S[0] <= f <= US_TIERS_S[-1]):
                add("D1", "ERROR", subj,
                    f"滤波时间 {r['filter_raw']} 超出官方区间"
                    f"（0.2~12.8 ms 或 0.2~12.8 μs）",
                    "官方扩展设置只在这两个区间里各给七档；填 20 ms、0.1 ms 这类值"
                    "软件里根本选不上，多半是抄错或把「扫描周期」填进来了")
                bad_range = True

            if not bad_range and not f_defaulted:
                fw = r["fw"]
                model = r["model"]
                ext_ok = True
                if fw is None:
                    blind.append(f"{subj} 没给固件版本，D2 的扩展点数没判"
                                 f"（V2 是前 14 点、V3 是前 16 点）")
                    ext_ok = None
                else:
                    limit = EXT_LIMIT[fw]
                    if model in ALL_EXT_MODELS:
                        ext_ok = True
                    else:
                        ext_ok = idx < limit
                if ext_ok is False and not in_tiers(f, LIMITED_SET_S):
                    add("D2", "ERROR", subj,
                        f"{r['model'] or '该型号'} {r['fw']} 的这个点只支持限定设置"
                        f"（6.4 ms / 12.8 ms / 不过滤），却填了 {r['filter_raw']}",
                        f"官方：只有前 {EXT_LIMIT[r['fw']]} 个输入点支持扩展列表"
                        f"（V2 是 I0.0-I0.7 加 I1.0-I1.5，V3 是 I0.0-I0.7 加 I1.0-I1.7），"
                        "其余输入点只能在这三项里选——软件里下拉框会少一大截")
                elif ext_ok and f > 0 and not in_tiers(f, MS_TIERS_S) \
                        and not in_tiers(f, US_TIERS_S):
                    add("D3", "WARN", subj,
                        f"滤波值 {r['filter_raw']} 不在官方七档上",
                        "官方给的是 0.2~12.8 ms 七档（以及 0.2~12.8 μs 七档）。"
                        "具体七档的数值官方页只给了端点与档数，本工具按等比推成 "
                        "0.2/0.4/0.8/1.6/3.2/6.4/12.8——所以这里只报 WARN，"
                        "请对着系统块的下拉框核一眼",
                        basis="inferred", conf="高度可能")

            # D5 / D6 / D7 脉宽与滤波
            p = r["pulse"]
            if p is None and r["pulse_raw"]:
                add("D0", "ERROR", subj, f"最短脉宽认不出：{r['pulse_raw']}",
                    "写 2ms、400us 这类；认不出的值会被静默忽略，"
                    "于是「脉宽够不够」这一整条判断都不再执行")
            elif p is not None:
                if p <= 0:
                    add("D0", "ERROR", subj, f"最短脉宽认不出：{r['pulse_raw']}",
                        "写 2ms、400us 这类；0 没有意义")
                elif p < f:
                    add("D5", "ERROR", subj,
                        f"最短脉宽 {fmt_time(p)} 小于滤波时间 {fmt_time(f)}",
                        "官方：输入状态改变后必须在时延期限内保持在新状态才算有效。"
                        "所以脉宽比滤波还短时，信号在滤波这一级就被抹掉了——"
                        "**开不开脉冲捕捉都一样**（捕捉是在滤波之后才动作的）",
                        basis="official", conf="确定")
                elif p < 2 * f:
                    add("D6", "WARN", subj,
                        f"最短脉宽 {fmt_time(p)} 只有滤波时间 {fmt_time(f)} 的 "
                        f"{p / f:.1f} 倍",
                        "刚好过滤波、没有余量：温度漂移、线长、抖动都会让它偶发漏掉。"
                        "一般留到 2 倍以上，或把滤波再调小一档",
                        basis="inferred", conf="高度可能")
                elif not r["pulse_catch"] and scan_s is not None and p < scan_s:
                    add("D7", "WARN", subj,
                        f"脉宽 {fmt_time(p)} 能过滤波，但短于扫描周期 {fmt_time(scan_s)}，"
                        "而且没开脉冲捕捉",
                        "CPU 在每个扫描周期开始时读一次输入，脉宽短于周期就可能整段落在"
                        "两次读取之间。要么开「脉冲捕捉」（状态改变会被锁定到下一次输入"
                        "更新），要么把这段逻辑挪进中断",
                        basis="official", conf="高度可能")
                elif not r["pulse_catch"] and scan_s is None:
                    blind.append(f"{subj} 没给扫描周期，D7（脉宽是否短于周期）未判")

            # D9 高速计数那一路的频率预算
            hz = r["target_hz"]
            if is_hsc(r["role"]) and hz is not None:
                cap = hz_from_filter(f)
                if cap is not None and cap < hz:
                    add("D9", "ERROR", subj,
                        f"声明用于高速计数、目标 {hz:g} Hz，但滤波 "
                        f"{fmt_time(f)} 对应的上限只有 {cap:g} Hz",
                        "官方：滤波时间设得过大，频率较高时高速计数器会数不到；"
                        "设得过小，EMC 不好时干扰会让计数大于实际。"
                        "上限按 1/(2×滤波时间) 算（与 hsc_check.py 同一公式），"
                        "要跑这个频率就得把滤波调到 "
                        f"{fmt_time(1.0 / (2.0 * hz))} 以下",
                        basis="official", conf="确定")
            elif is_hsc(r["role"]) and hz is None:
                blind.append(f"{subj} 声明用于高速计数，但没给目标频率，D9 未判")

            # 输出侧字段填在输入点上
            if r["stop_hold"] is not None or r["stop_value"]:
                add("D0", "WARN", subj, "输入点上填了 STOP 冻结 / 替换值",
                    "这两项只在「数字量输出」节点下有意义，填错行说明这张表可能串行了")

        # ---------------- 输出侧 ----------------
        else:
            hold = r["stop_hold"]
            val = (r["stop_value"] or "").strip()
            need = (r["stop_require"] or "").strip()
            if hold is True and val not in ("", "—", "-"):
                add("D10", "WARN", subj,
                    f"勾了「冻结在最后状态」，又填了替换值 {val}",
                    "官方：替换值表是在「冻结」复选框**未选中**时才生效的。"
                    "两个都填等于替换值被忽略——现场会以为设置没保存",
                    basis="official", conf="确定")
            if hold is False and need in ("保持", "维持", "hold"):
                add("D11", "WARN", subj,
                    "停机要求是「保持」，但没勾「冻结在最后状态」",
                    "不勾冻结就按替换值走，而替换值默认是 OFF(0)——"
                    "气缸、夹紧、抱闸这类需要保持的执行机构会在 STOP 瞬间掉下来",
                    basis="official", conf="确定")
            if hold is False and val in ("", "—", "-") and need not in ("断开", "off"):
                add("D12", "INFO", subj,
                    "没勾冻结、也没设替换值 → 按默认替换值 OFF(0) 断开",
                    "官方：数字量输出的默认替换值为 OFF(0)。要 STOP 后保持就得勾冻结，"
                    "要特定状态就得显式勾上对应输出的替换值",
                    basis="official")

    # D4 脉冲捕捉点数（整表统计）
    if caught:
        models = {(r["fw"], r["model"]) for r in rows if r["model"] and r["fw"]}
        if len(models) != 1:
            blind.append("表里型号/固件不唯一或缺失，D4 的脉冲捕捉点数上限未判")
            caught_blind = True
        else:
            fw, model = models.pop()
            lim = PULSE_CATCH.get((fw, model))
            if lim is None:
                blind.append(f"{fw} 的 {model} 脉冲捕捉点数官方此页未列，D4 未判")
                caught_blind = True
            else:
                base, with_sb = lim
                if caught > with_sb:
                    add("D4", "ERROR", f"脉冲捕捉共 {caught} 个点",
                        f"{fw} 的 {model} 最多 {base} 个（装 SB DT04 后 {with_sb} 个）",
                        "官方按型号给了逐个数：V2 的 ST20/SR20 是 12（14），"
                        "ST30/ST40/ST60 是 14（16）；V3 的 ST40/ST60 是 16（20）。"
                        "超出的点在软件里根本勾不上",
                        basis="official", conf="确定")
                elif caught > base:
                    add("D4", "WARN", f"脉冲捕捉共 {caught} 个点",
                        f"{fw} 的 {model} 本体只给 {base} 个，"
                        f"要到 {with_sb} 个得装 SB DT04",
                        "先确认信号板真的装了并组态了；没装的话多出来的点是无效的",
                        basis="official", conf="高度可能")

    return findings, blind


def render_map() -> str:
    L = ["数字量 I/O 组态速查（系统块 → 数字量输入 / 数字量输出）", "=" * 52, ""]
    L += ["一、输入滤波时间（输入延迟）",
          "  作用：输入状态改变后，必须在时延期限内保持在新状态才算有效。",
          f"  **默认值 {fmt_time(DEFAULT_FILTER_S)}**（新工程什么都不改就是这个）。", "",
          "  扩展设置（仅限部分输入点）：",
          f"    ms 档：{' / '.join(str(t) for t in FILTER_MS_TIERS)} ms（共七档）",
          f"    μs 档：{' / '.join(str(t) for t in FILTER_US_TIERS)} μs（共七档）",
          "  限定设置（其余输入点，只有三项）：",
          "    6.4 ms / 12.8 ms / 不过滤", "",
          "  哪些点能用扩展设置：",
          "    V2：前 14 个（I0.0-I0.7 + I1.0-I1.5）；I1.6 及以上只能限定设置",
          "    V3：前 16 个（I0.0-I0.7 + I1.0-I1.7）",
          "    例外：**CPU SR20 的全部 12 个输入点都支持扩展列表**", ""]
    L += ["二、脉冲捕捉点数（按型号，官方逐型号给的）", ""]
    L.append("  " + _pad("固件", 6) + _pad("型号", 8) + _pad("本体", 6, True)
             + _pad("+SB DT04", 10, True))
    for (fw, model), (base, sb) in PULSE_CATCH.items():
        L.append("  " + _pad(fw, 6) + _pad(model, 8) + _pad(str(base), 6, True)
                 + _pad(str(sb), 10, True))
    L += ["", "  V3 的 ST20 / ST30 官方此页未列 → 盲区，不猜。", ""]
    L += ["三、STOP 模式下数字量输出的两种策略（二选一，不是叠加）",
          "  ① 勾「将输出冻结在最后状态」→ RUN→STOP 时所有输出保持在最后状态。",
          "  ② 不勾 → 改用「替换值」表，逐个输出选 ON(1) / OFF(0)，**默认 OFF(0)**。",
          "  → 勾了冻结又填替换值 = 替换值被忽略（D10）。", ""]
    L += ["四、四个最容易判反的点",
          "  1. **默认 6.4 ms 不是「没滤波」**。新工程一上来就是 6.4 ms，",
          "     所以「按钮按一下没反应」先看这里，而不是先怀疑按钮坏了。",
          "  2. **脉宽 < 滤波时间 = 一定抓不到**，开不开脉冲捕捉都一样——",
          "     官方明说脉冲捕捉是在滤波**之后**动作的。",
          "  3. **「七档」的具体数值官方页只给了端点（0.2 与 12.8）与档数**，",
          "     本工具按等比推成 0.2/0.4/0.8/1.6/3.2/6.4/12.8，标 inferred，",
          "     所以不在档位上只报 WARN 不报 ERROR。",
          "  4. **替换值默认是 OFF(0) 不是「保持」**。不勾冻结、又不设替换值，",
          "     STOP 瞬间所有输出断开——气缸会掉。", ""]
    L += ["五、边界"]
    L += [f"  · {b}" for b in BOUNDARY]
    L = [x.replace("**", "") for x in L]
    return "\n".join(L)


class _BadInput(Exception):
    """`calc` 的参数值认不出。以前 `return` 一句错误文本、`main` 照样退 0，
    而同一个脚本的 `check` 路径对同一个坏值退 3——调用方看到的是「算成功了」。"""


def render_calc(args) -> str:
    L = ["数字量 I/O 组态反算", "=" * 40]
    if args.filter:
        f, unit, raw = parse_time(args.filter)
        if f is None:
            raise _BadInput(f"滤波时间认不出：{raw}（写 6.4ms / 12.8us / 不过滤）")
        L.append(f"滤波时间 {raw} = {fmt_time(f)}")
        if f == 0:
            L += ["  → 不过滤：能抓到最窄的脉冲，但干扰也会照收。",
                  "    官方提醒：滤波过小，EMC 不好时计数会大于实际。"]
        else:
            cap = hz_from_filter(f)
            L += [f"  · 能通过滤波的最窄脉宽 = {fmt_time(f)}（脉宽比它短就被抹掉）",
                  f"  · 建议最小脉宽 ≥ {fmt_time(2 * f)}（留 2 倍余量）",
                  f"  · 该滤波对应的最大可检测频率 ≈ {cap:g} Hz（1/(2T)）"]
            if f == DEFAULT_FILTER_S:
                L.append("  · 注意：这就是**默认值**，新工程不填就是这个")
            legal = in_tiers(f, MS_TIERS_S) or in_tiers(f, US_TIERS_S)
            L.append(f"  · 是否落在官方七档上：{'是' if legal else '否（只报 WARN，官方页只给端点与档数）'}")
    if args.pulse:
        p, unit, raw = parse_time(args.pulse)
        if p is None:
            raise _BadInput(f"脉宽认不出：{raw}（写 2ms / 400us）")
        L.append(f"最短脉宽 {raw} = {fmt_time(p)}")
        if p == 0:
            return "\n".join(L + ["  → 脉宽填 0 没有意义"])
        L += [f"  · 滤波必须 ≤ {fmt_time(p)}（否则脉宽过不了滤波）",
              f"  · 推荐滤波 ≤ {fmt_time(p / 2)}（留 2 倍余量）",
              f"  · 该脉宽对应的最高频率 ≈ {1.0 / (2.0 * p):g} Hz（占空比 50% 时）"]
    if args.model:
        fw = args.fw or "V2"
        model = norm_model(args.model)
        if model is None:
            raise _BadInput(f"型号认不出：{args.model}"
                            "（认 SR20/ST20/SR30/ST30/SR40/ST40/SR60/ST60）")
        lim = PULSE_CATCH.get((fw, model))
        L.append(f"{fw} 的 {model}")
        L.append(f"  · 扩展滤波设置的输入点："
                 f"{'全部（SR20 特例）' if model in ALL_EXT_MODELS else f'前 {EXT_LIMIT[fw]} 个'}")
        if lim is None:
            L.append(f"  · 脉冲捕捉点数：官方此页未列 → 盲区，不猜")
        else:
            L.append(f"  · 脉冲捕捉点数：本体 {lim[0]} 个，装 SB DT04 后 {lim[1]} 个")
    if not (args.filter or args.pulse or args.model):
        L.append("用法：--filter 6.4ms / --pulse 2ms / --model ST60 --fw V2（可组合）")
    return "\n".join(L)


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    lines = ["数字量 I/O 组态核对（离线）", "=" * 44,
             f"{len(rows)} 个点；发现 {len(findings)} 条"]
    if rows:
        head = [("点", 7, False), ("用途", 10, False), ("滤波", 9, True),
                ("捕捉", 5, False), ("脉宽", 9, True), ("STOP", 10, False)]
        lines.append("")
        lines.append(" ".join(_pad(t, w, r) for t, w, r in head))
        for r in rows:
            stop = "—"
            if r["point"] and r["point"][0] == "Q":
                if r["stop_hold"] is True:
                    stop = "冻结"
                elif r["stop_value"]:
                    stop = f"替换值={r['stop_value']}"
                elif r["stop_hold"] is False:
                    stop = "替换值=0(默认)"
            cells = [(r["point_raw"], 7, False),
                     (r["role"] or "—", 10, False),
                     (fmt_time(r["filter"]), 9, True),
                     ("是" if r["pulse_catch"] else ("否" if r["pulse_catch"] is False else "—"), 5, False),
                     (fmt_time(r["pulse"]), 9, True),
                     (stop, 10, False)]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))
    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（系统块 → 数字量输入 / 数字量输出）：",
              f"  · 输入滤波默认 {fmt_time(DEFAULT_FILTER_S)}；扩展设置 0.2~12.8 ms 七档"
              "（或 0.2~12.8 μs 七档），限定设置只有 6.4 ms / 12.8 ms / 不过滤",
              "  · V2 前 14 个输入点、V3 前 16 个输入点支持扩展设置；SR20 全部支持",
              "  · 脉冲捕捉在输入通过滤波器**之后**动作，所以滤波时间必须先调够小",
              "  · STOP 输出行为二选一：勾冻结，或不勾冻结改用替换值（默认 OFF）",
              "", "边界（永远成立，不算盲区）："]
    lines += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


DEMO = """型号,固件,点,用途,滤波时间,脉冲捕捉,最短脉宽,目标频率,STOP冻结,替换值,停机要求
ST60,V2,I0.0,高速计数,6.4ms,否,,100000,,,
ST60,V2,I0.1,普通,20ms,否,,,,,
ST60,V2,I1.6,普通,0.2ms,否,,,,,
ST60,V2,I1.7,普通,3.2ms,否,,,,,
ST60,V2,I0.5,按钮,0.5ms,否,,,,,
ST60,V2,I0.2,按钮,12.8ms,是,2ms,,,,
ST60,V2,I0.3,接近开关,0.2ms,是,0.3ms,,,,
ST60,V2,I0.4,光电,0.2ms,否,1ms,,,,
ST60,V2,I3.0,备用,,否,20ms,,,,
ST60,V2,I9.9,普通,6.4ms,否,,,,,
ST60,V2,Q0.0,气缸,0.2ms,否,,,是,1,保持
ST60,V2,Q0.1,指示灯,0.2ms,否,,,否,,不关心
ST60,V2,Q0.2,抱闸,0.2ms,否,,,否,0,保持
ST60,V2,I0.6,备用,12.8ms,是,100ms,,,,
ST60,V2,I0.7,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.0,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.1,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.2,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.3,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.4,备用,12.8ms,是,100ms,,,,
ST60,V2,I1.5,备用,12.8ms,是,100ms,,,,
ST60,V2,I2.1,备用,12.8ms,是,100ms,,,,
ST60,V2,I2.2,备用,12.8ms,是,100ms,,,,
ST60,V2,I2.3,备用,12.8ms,是,100ms,,,,
ST60,V2,I2.4,备用,12.8ms,是,100ms,,,,
ST60,V2,I2.5,备用,12.8ms,是,100ms,,,,
"""


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="数字量 I/O 组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例组态 CSV")
    sub.add_parser("map", help="打印输入滤波/脉冲捕捉/STOP 输出速查")

    c = sub.add_parser("calc", help="反算滤波与脉宽")
    c.add_argument("--filter", help="滤波时间，如 6.4ms / 12.8us / 不过滤")
    c.add_argument("--pulse", help="最短脉宽，如 2ms / 400us")
    c.add_argument("--model", help="CPU 型号，如 ST60")
    c.add_argument("--fw", help="固件代次：V2 / V3")

    p = sub.add_parser("check", help="核对数字量组态")
    p.add_argument("table", help="数字量组态 CSV")
    p.add_argument("--model", help="整表统一的 CPU 型号")
    p.add_argument("--fw", help="整表统一的固件代次：V2 / V3")
    p.add_argument("--scan", help="扫描周期，如 10ms（用于 D7）")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        try:
            print(render_calc(args))
        except _BadInput as _e:
            print(f"[输入错] {_e}", file=sys.stderr)
            return 3
        return 0

    scan_s = None
    if args.scan:
        scan_s, _, raw = parse_time(args.scan)
        if scan_s is None or scan_s <= 0:
            print(f"扫描周期认不出：{raw}", file=sys.stderr)
            return 3

    rows, err = load_rows(Path(args.table), norm_model(args.model or ""), norm_fw(args.fw or ""))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows, scan_s)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, rows, blind))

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
