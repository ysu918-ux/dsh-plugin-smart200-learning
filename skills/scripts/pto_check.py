#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pto_check.py — PTO / PWM 脉冲输出组态核对（纯离线）。

为什么值得单做一个：包内讲脉冲输出的地方只有 `official-techniques.md` 里一段散文，
而现场关于脉冲输出的问题**几乎全是「写了不动作」和「动起来不是我要的数」**：

  「PLS 写了，Q0.0 一点反应都没有」
  「频率我改到 20 kHz 了，示波器量出来还是 5 kHz」
  「电机走了一半停了，SM66.6 亮着」
  「向导说三个通道，我怎么找不到第四个」
  「中断里等脉冲发完，等不到」

这类问题八成不是硬件，是**控制字节没配对**或者**寄存器认错了**。官方把三路的
寄存器表、控制字节位定义、频率上限、事件号全写明了，只是分散在几页里：

  | 项 | 官方值 |
  |---|---|
  | 输出点 | Q0.0 / Q0.1 / **Q0.3**（不是 Q0.2） |
  | 通道数 | ST20 两路；ST30/ST40/ST60 三路；**ST60 + V2.8 起四路（第 4 路是 Q0.2）** |
  | 频率上限 | PTO 单段 **65,535 Hz**、PTO 多段 **100,000 Hz**、PWM **100 kHz** |
  | 脉冲数 | 1 ~ 2,147,483,647 |
  | 多段 | 每段 **12 字节**、最多 **255 段** |
  | 中断事件 | **19** = PLS0、**20** = PLS1、**34** = PLS2 |

四条最容易踩的推论：

  1. **同一个 SMW68，在 PTO 里是频率、在 PWM 里是周期**。改模式不改解读方式，
     量出来的波形一定不对。
  2. **多段的频率上限比单段高**（100 kHz vs 65.5 kHz）。反过来记很常见，因为
     「段数多了应该更慢」听起来更合理。
  3. **控制字节的更新位不置，写进去的值不生效**——`16#C0` 后面跟着改 SMW68，
     频率纹丝不动，因为 bit0 是 0。这是「改了没用」的第一大原因。
  4. **单段只能排队一个脉冲串**。第二个 PLS 打进去就管道溢出（SM66.6），
     而且**只能手动复位或 STOP→RUN**，不会自己好。

它查这些（P 系列）：
  P0   通道 / 模式 / 控制字节认不出
  P1   输出点与通道不符（Q0.0 / Q0.1 / Q0.3）
  P2   通道号超出该 CPU 的通道数
  P3   继电器输出 CPU（SR / CR）不支持脉冲输出
  P4   控制字节的模式位（bit6）与实际模式不符
  P5   该更新的位没置（bit0 频率/周期、bit1 脉宽、bit2 脉冲数）
  P6   单段/多段位（bit5）与模式不符
  P7   使能位 bit7 = 0，写了也不输出
  P8   频率超过该模式的频率上限
  P9   PWM 周期越界 / 时基与预期不符 / 周期过小被按 2 个单位处理
  P10  PWM 脉宽越界（低于 4 μs 无效、大于周期是 100%）
  P11  脉冲数越界（<1 或 > 2,147,483,647）
  P12  单段模式下同时排队了多个脉冲串（管道溢出）
  P13  多段参数不合法（段数 / 每段字节数 / 每段耗时）
  P14  中断事件号写错（19 / 20 / 34，不是 21）
  P15  状态位读错（不是该通道的状态字节，或读到了未定义的位）

用法：
  python pto_check.py demo
  python pto_check.py map
  python pto_check.py calc --hz 20000
  python pto_check.py calc --cycle 1000 --tb us --width 200
  python pto_check.py calc --seg-pulses 10000 --fstart 500 --fend 2000
  python pto_check.py check 脉冲表.csv [--json]

CSV 列（一行一个「脉冲输出通道」，表头可用中文别名，顺序随意，缺列即不判）：
  name / 通道名      选填：1号轴
  ch / 通道          必填：0 / 1 / 2 / 3（对应 PTO0 / PTO1 / PTO2 / 第 4 路）
  point / 输出点     选填：Q0.0
  cpu / 型号         选填：ST20 / ST40 / ST60 / SR30
  fw / 固件          选填：V2.5 / V2.8
  mode / 模式        必填：PTO单段 / PTO多段 / PWM
  ctrl / 控制字节    选填：16#C0
  hz / 频率          选填：20000（PTO）
  cycle / 周期       选填：1000（PWM，单位随时基）
  tb / 时基          选填：us / ms（不给则从 bit3 读）
  width / 脉宽       选填：200（PWM）
  pulses / 脉冲数    选填：10000（PTO）
  segs / 段数        选填：10（多段）
  seg_bytes / 每段字节 选填：12
  seg_ts_us / 每段耗时 选填：300（μs）
  queue / 排队串数   选填：1（单段同时排队的脉冲串个数）
  event / 事件号     选填：19
  read / 状态位      选填：SM66.7
  want_freq / 更新频率 选填：是 / 否
  want_pulses / 更新脉冲数 选填：是 / 否
  want_width / 更新脉宽 选填：是 / 否

退出码：0 查了且干净；1 有 ERROR 或 WARN；2 没查出问题但有盲区；3 输入错。

边界：**只做 S7-200 SMART**。寄存器地址、位定义、频率上限、事件号都是官方给的；
      **第 4 路（ST60 + V2.8 的 Q0.2）的 SM 地址官方 PLS 页没有列**——本包只承认
      这个输出点存在，**不猜它的控制字节与数据寄存器**。实际输出波形、包络表里的
      内容、向导生成的子程序、信号板（SB）能不能带脉冲，离线都看不到。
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

# ---- 三路（四路）脉冲输出的寄存器表（官方 PLS 指令页）--------------- #
# 通道号 → 输出点。注意第 3 个通道是 Q0.3，不是 Q0.2。
PTO_POINTS = {0: "Q0.0", 1: "Q0.1", 2: "Q0.3", 3: "Q0.2"}
CTRL_SM = {0: "SMB67", 1: "SMB77", 2: "SMB567"}
FREQ_SM = {0: "SMW68", 1: "SMW78", 2: "SMW568"}     # PTO 是频率、PWM 是周期
PULSE_SM = {0: "SMD72", 1: "SMD82", 2: "SMD572"}    # PTO 脉冲数
WIDTH_SM = {0: "SMW70", 1: "SMW80", 2: "SMW570"}    # PWM 脉宽（例程口径，标 inferred）
ENV_SM = {0: "SMW168", 1: "SMW178", 2: "SMW578"}    # 包络表起始地址（存偏移量）
STATUS_SM = {0: "SMB66", 1: "SMB76", 2: "SMB566"}
SEGNO_SM = {0: "SMB166", 1: "SMB176", 2: "SMB576"}  # 包络当前段号

# 官方：中断事件号。PLS2 是 34，不是 21。
EVENTS = {0: 19, 1: 20, 2: 34}

# 官方：单段 65,535 Hz、多段 100,000 Hz、PWM 最高 100 kHz
MAX_HZ_SINGLE = 65535
MAX_HZ_MULTI = 100000
MAX_HZ_PWM = 100000

MAX_PULSE = 2147483647
MIN_PULSE = 1

MAX_SEGMENTS = 255
SEG_BYTES = 12
TS_MIN_US = 500          # 每段耗时低于 500 μs → 管道下溢（SM66.6）

# PWM 周期范围（官方）：1 μs 时基 10~65535 μs；1 ms 时基 2~65535 ms
PWM_CYCLE_US = (10, 65535)
PWM_CYCLE_MS = (2, 65535)
PWM_WIDTH_MAX = 65535
PWM_WIDTH_MIN_US = 4     # 官方：最低 4 μs，设 0 等于禁止输出

# 通道数（按晶体管输出 CPU）
CPU_CHANNELS = {"ST20": 2, "ST30": 3, "ST40": 3, "ST60": 3}
CPU_CHANNELS_V28 = {"ST60": 4}          # V2.8 起 ST60 有第 4 路
FW_V28 = (2, 8)


def is_relay_cpu(cpu: str | None) -> bool:
    """继电器输出的 CPU：`SR` / `CR` 前缀（含经济型 `CR20s` / `CR30s` 这类带 s 的）。

    为什么不列白名单：白名单一定会漏。以前是
    `CPU_RELAY = {"SR20", "SR30", "SR40", "SR60", "CR40", "CR60"}`，
    **`SR24` 不在里面**——G2 唯一的继电器机型，配 PTO 通道照样退 0 不报。
    型号前缀是官方命名规则，按前缀判不会漏。
    """
    return bool(cpu) and cpu.upper().startswith(("SR", "CR"))

# 官方例程里给出的常用控制字节值（写错就是「改了没用」）
CTRL_BYTES = {
    0xC0: "单段，只发一次",
    0xC1: "单段 + 每次更新频率",
    0xC4: "单段 + 每次更新脉冲数",
    0xC5: "单段 + 每次更新频率和脉冲数",
    0xE0: "多段（包络）",
}

# 本工具会报出的全部代码（回归测试用它跟文档表对齐，并做覆盖检查）
CHECK_CODES = ("P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7",
               "P8", "P9", "P10", "P11", "P12", "P13", "P14", "P15")

MODE_SINGLE = "pto_single"
MODE_MULTI = "pto_multi"
MODE_PWM = "pwm"
MODE_LABEL = {MODE_SINGLE: "PTO 单段", MODE_MULTI: "PTO 多段", MODE_PWM: "PWM"}
MODE_ALIAS = {
    "pto": MODE_SINGLE, "pto单段": MODE_SINGLE, "单段": MODE_SINGLE,
    "单段pto": MODE_SINGLE, "ptosingle": MODE_SINGLE, "单段脉冲": MODE_SINGLE,
    "pto多段": MODE_MULTI, "多段": MODE_MULTI, "包络": MODE_MULTI,
    "多段包络": MODE_MULTI, "ptomulti": MODE_MULTI, "包络表": MODE_MULTI,
    "pwm": MODE_PWM, "脉宽调制": MODE_PWM, "占空比": MODE_PWM,
}

# 控制字节位定义
BIT_FREQ = 0      # 更新频率（PWM 时是更新周期）
BIT_WIDTH = 1     # 更新脉宽
BIT_PULSE = 2     # 更新脉冲数
BIT_TB = 3        # PWM 时基：0 = 1 μs，1 = 1 ms
BIT_SEG = 5       # 0 = 单段，1 = 多段
BIT_MODE = 6      # 0 = PWM，1 = PTO
BIT_EN = 7        # 使能

COL_ALIAS = {
    "name": ("name", "通道名", "名称", "名字", "轴", "设备"),
    "ch": ("ch", "通道", "通道号", "pto", "脉冲通道", "通道序号"),
    "point": ("point", "输出点", "点", "q点", "输出"),
    "cpu": ("cpu", "型号", "cpu型号", "plc型号", "cpu"),
    "fw": ("fw", "固件", "固件版本", "版本"),
    "mode": ("mode", "模式", "工作模式"),
    "ctrl": ("ctrl", "控制字节", "smb67", "控制字"),
    "hz": ("hz", "频率", "频率hz", "输出频率"),
    "cycle": ("cycle", "周期", "周期值", "cycletime"),
    "tb": ("tb", "时基", "时间基准"),
    "width": ("width", "脉宽", "脉冲宽度", "占空", "占空比"),
    "pulses": ("pulses", "脉冲数", "脉冲个数", "计数"),
    "segs": ("segs", "段数", "包络段数"),
    "seg_bytes": ("seg_bytes", "每段字节", "段字节", "每段字节数"),
    "seg_ts_us": ("seg_ts_us", "每段耗时", "段耗时", "ts", "段ts"),
    "queue": ("queue", "排队", "排队串数", "同时排队"),
    "event": ("event", "事件号", "中断事件", "中断"),
    "read": ("read", "状态位", "读的状态"),
    "want_freq": ("want_freq", "更新频率", "要更新频率", "改频率", "更新周期"),
    "want_pulses": ("want_pulses", "更新脉冲数", "要更新脉冲数"),
    "want_width": ("want_width", "更新脉宽", "要更新脉宽"),
}


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_int(v) -> int | None:
    s = _s(v).replace(",", "").replace("_", "")
    if not s:
        return None
    try:
        return int(s, 0) if s.lower().startswith(("0x", "0b")) else int(float(s))
    except ValueError:
        return None


def parse_hex(v) -> int | None:
    """认 16#C0 / 0xC0 / C0 / 192 这几种写法。

    纯数字按**十进制**读（192 → 0xC0），带字母或带前缀按十六进制读。
    这样 `C0` 和 `192` 都指向同一个字节，不会互相猜。
    """
    s = _s(v)
    if not s:
        return None
    s = s.replace(" ", "").replace("_", "")
    low = s.lower()
    base = 16
    if low.startswith("16#"):
        s = s[3:]
    elif low.startswith("0x"):
        s = s[2:]
    elif low.startswith("16h"):
        s = s[3:]
    elif s.isdigit():
        base = 10
    try:
        n = int(s, base)
    except ValueError:
        return None
    if 0 <= n <= 255:
        return n
    return None


# 紧凑型的 s 有两层意思，别当噪声处理：
#   只有带 s 才是型号 → CR20 / CR30
#   带 s 与不带 s 是两台不同机器 → CR40 / CR40s、CR60 / CR60s
# 官方《通过软件更新固件》materialaggregation_134（2026-01-04）逐字：
#   「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、CPU CR40s 和 CPU CR60s，
#     V2.3 版本不适用于 CR40 和 CR 60 CPU」
#   「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」
CR_S_ONLY = ("CR20", "CR30")


def parse_cpu(v) -> str | None:
    """型号写法全包统一：`(ST|SR|CR)` + 两位数字，紧凑型另带可选 s。

    紧凑型是**六个**型号，s 在两组上的意义不一样（官方《通过软件更新固件》
    materialaggregation_134 逐字：「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、
    CPU CR40s 和 CPU CR60s，V2.3 版本不适用于 CR40 和 CR 60 CPU」；
    「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」）：

    - `CR20s` / `CR30s`：**s 是名字的一部分**，`CR20` / `CR30` 不是型号。
    - `CR40` / `CR40s`、`CR60` / `CR60s`：**两台不同的机器**。CR40/CR60 有
      卡槽、固件只到 V2.2；CR40s/CR60s 没有卡槽，只能软件 + RS485。差一个 s，
      更新方式正好相反——所以 s 不能归一掉，也不能当成噪声吞掉。
    - `ST` / `SR` 不带 s，`ST40s` / `SR24s` 不是型号。

    以前这里两种错法都出现过：吞掉 s（`CR40s` 被当成 `CR40` 给答案）和
    一律要求带 s（`CR40s` 被判「认不出」）。两种都是拿命名当噪声。
    """
    s = _s(v).upper().replace(" ", "").replace("-", "")
    if not s:
        return None
    m = re.fullmatch(r"(ST|SR|CR)(\d{2})(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in CR_S_ONLY and not suf:
            return None          # CR20 / CR30 不是型号
        return key + ("s" if suf else "")
    if suf:
        return None              # ST40s / SR24s 不是型号
    return key

def parse_fw(v) -> tuple[int, int] | None:
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"V?(\d+)\.(\d+)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return None


def parse_mode(v) -> str | None:
    s = _s(v).lower().replace(" ", "").replace("/", "").replace("-", "")
    return MODE_ALIAS.get(s)


def parse_yes(v) -> bool | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("是", "y", "yes", "1", "true", "要", "√", "对"):
        return True
    if s in ("否", "n", "no", "0", "false", "不", "×", "错", "不用"):
        return False
    return None


def parse_tb(v) -> str | None:
    s = _s(v).lower()
    if not s:
        return None
    if s in ("us", "μs", "微秒", "u", "1us"):
        return "us"
    if s in ("ms", "毫秒", "m", "1ms"):
        return "ms"
    return None


def parse_sm(v) -> tuple[str, int] | None:
    """SM66.7 / SMB66.7 / smb66.7 → ('SMB66', 7)。"""
    s = _s(v).upper().replace(" ", "")
    if not s:
        return None
    m = re.fullmatch(r"(SM[BWDL]?)(\d+)\.(\d+)", s)
    if not m:
        return None
    size = m.group(1)
    # SM66.7 这种省了长度字母的写法，一律按字节（SMB）算
    addr = ("SMB" + m.group(2)) if size == "SM" else (size + m.group(2))
    bit = int(m.group(3))
    if not 0 <= bit <= 7:
        return None
    return (addr, bit)


def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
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
    if "ch" not in mapping.values() or "mode" not in mapping.values():
        return [], ("表头里至少要有「通道」和「模式」两列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "name": _s(g.get("name")),
            "ch": parse_int(g.get("ch")),
            "ch_raw": _s(g.get("ch")),
            "point": _s(g.get("point")).upper().replace(" ", ""),
            "cpu": parse_cpu(g.get("cpu")),
            "cpu_raw": _s(g.get("cpu")),
            "fw": parse_fw(g.get("fw")),
            "mode": parse_mode(g.get("mode")),
            "mode_raw": _s(g.get("mode")),
            "ctrl": parse_hex(g.get("ctrl")),
            "ctrl_raw": _s(g.get("ctrl")),
            "hz": parse_int(g.get("hz")),
            "cycle": parse_int(g.get("cycle")),
            "tb": parse_tb(g.get("tb")),
            "width": parse_int(g.get("width")),
            "pulses": parse_int(g.get("pulses")),
            "segs": parse_int(g.get("segs")),
            "seg_bytes": parse_int(g.get("seg_bytes")),
            "seg_ts_us": parse_int(g.get("seg_ts_us")),
            "queue": parse_int(g.get("queue")),
            "event": parse_int(g.get("event")),
            "read": parse_sm(g.get("read")),
            "read_raw": _s(g.get("read")),
            "want_freq": parse_yes(g.get("want_freq")),
            "want_pulses": parse_yes(g.get("want_pulses")),
            "want_width": parse_yes(g.get("want_width")),
        })
    if not rows:
        return [], "CSV 里一行数据都没有"
    return rows, ""


# ---------------------------------------------------------------- 判定
def tb_from_ctrl(ctrl: int) -> str:
    return "ms" if (ctrl >> BIT_TB) & 1 else "us"


def pw_hz(cycle: int, tb: str) -> float | None:
    if not cycle:
        return None
    return (1_000_000.0 / cycle) if tb == "us" else (1000.0 / cycle)


def cpu_cap(cpu: str | None, fw: tuple[int, int] | None) -> int | None:
    if not cpu:
        return None
    if is_relay_cpu(cpu):
        return 0
    cap = CPU_CHANNELS.get(cpu)
    if cap is None:
        return None
    if cpu in CPU_CHANNELS_V28 and fw and fw >= FW_V28:
        cap = CPU_CHANNELS_V28[cpu]
    return cap


def check(rows: list[dict]) -> tuple[list[dict], list[str]]:
    findings: list[dict] = []
    blind: list[str] = []
    idle_hint_done = False          # SM66.7 = 空闲 这条提示全表只报一次

    def add(code, sev, subject, msg, action=""):
        findings.append({"code": code, "severity": sev,
                         "subject": subject, "msg": msg, "action": action})

    for r in rows:
        subj = r["name"] or f"第 {r['line']} 行"

        # ---- P0 认不出 ----
        bad = []
        if r["ch"] is None:
            bad.append(f"通道「{r['ch_raw']}」")
        if r["mode"] is None:
            bad.append(f"模式「{r['mode_raw']}」")
        if r["ctrl_raw"] and r["ctrl"] is None:
            bad.append(f"控制字节「{r['ctrl_raw']}」")
        if r["cpu_raw"] and r["cpu"] is None:
            bad.append(f"CPU 型号「{r['cpu_raw']}」")
        if r["read_raw"] and r["read"] is None:
            bad.append(f"状态位「{r['read_raw']}」")
        if bad:
            add("P0", "ERROR", subj, "认不出：" + "、".join(bad),
                "通道写 0/1/2/3；模式写 PTO单段 / PTO多段 / PWM；"
                "控制字节写 16#C0 这种；型号写 ST40 这种；状态位写 SM66.7 这种")
            continue

        ch = r["ch"]
        mode = r["mode"]
        ctrl = r["ctrl"]
        cpu = r["cpu"]

        if ch not in PTO_POINTS:
            add("P0", "ERROR", subj, f"通道号 {ch} 不存在",
                "S7-200 SMART 的脉冲通道是 0~2（ST60 + V2.8 起才有 3）")
            continue

        # ---- P3 继电器输出不支持 ----
        relay = is_relay_cpu(cpu)
        if relay:
            add("P3", "ERROR", subj, f"{cpu} 是继电器输出，不能做脉冲输出",
                "官方：PTO/PWM 必须用**晶体管输出**（ST 系列）。继电器输出做不了 "
                "kHz 级脉冲，机械触点寿命也不允许。要么换 ST 型号，要么改用"
                "「模拟量输出 + 变频器」的路子。注意官方 PWM 页的「可实现数量」表里"
                "把 SR20/SR30/SR40/SR60 也列了进去，与「必须晶体管输出」冲突，"
                "本包按晶体管判，这条冲突已记进盲区")

        # ---- P2 通道数 ----
        cap = cpu_cap(cpu, r["fw"])
        if cap is not None and not relay and ch >= cap:
            extra = ""
            if cpu == "ST60" and not (r["fw"] and r["fw"] >= FW_V28):
                extra = ("ST60 的第 4 路（Q0.2）要 **V2.8 及以上**固件，"
                         f"表里写的是 {fmt_fw(r['fw'])}。")
            add("P2", "ERROR", subj,
                f"通道 {ch} 超出 {cpu} 的能力（这个型号只有 {cap} 路）"
                + (f"；固件 {fmt_fw(r['fw'])}" if r["fw"] else ""),
                f"官方：ST20 两路（Q0.0 / Q0.1）；ST30 / ST40 / ST60 三路"
                f"（Q0.0 / Q0.1 / Q0.3）；ST60 + V2.8 起四路（多一个 Q0.2）。{extra}")

        # ---- P1 输出点 ----
        want_pt = PTO_POINTS[ch]
        if r["point"] and r["point"] != want_pt:
            if r["point"] == "Q0.2" and ch != 3:
                add("P1", "ERROR", subj,
                    f"通道 {ch} 的输出点是 **{want_pt}**，表里写成 Q0.2",
                    "这是最常见的一个记错：三路脉冲输出是 Q0.0 / Q0.1 / **Q0.3**，"
                    "第三个通道跳过 Q0.2。Q0.2 只在 ST60 + V2.8 的第 4 路上出现。"
                    "接到 Q0.2 上示波器当然没波形")
            else:
                add("P1", "ERROR", subj,
                    f"通道 {ch} 的输出点是 {want_pt}，表里写成 {r['point']}",
                    "输出点由通道号决定，不能自己选：0→Q0.0、1→Q0.1、2→Q0.3、"
                    "3→Q0.2（仅 ST60 + V2.8）")
        if ch == 3:
            blind.append(f"{subj}：第 4 路（Q0.2，ST60 + V2.8）的 SM 地址官方 PLS 页"
                         "只有三列，没有列出——本包承认这个输出点存在，"
                         "但不猜它的控制字节与数据寄存器，请以系统手册为准")

        # ---- P4 / P6 控制字节位 ----
        if ctrl is not None:
            b_mode = (ctrl >> BIT_MODE) & 1
            b_seg = (ctrl >> BIT_SEG) & 1
            b_en = (ctrl >> BIT_EN) & 1

            if mode == MODE_PWM and b_mode != 0:
                add("P4", "ERROR", subj,
                    f"模式是 PWM，控制字节却是 {fmt_ctrl(ctrl)}（bit6 = 1 表示 PTO）",
                    "bit6 是模式位：**0 = PWM，1 = PTO**。这一位反了，输出的是"
                    "脉冲串而不是连续方波——现象是「动一下就停了」")
            if mode in (MODE_SINGLE, MODE_MULTI) and b_mode != 1:
                add("P4", "ERROR", subj,
                    f"模式是 {MODE_LABEL[mode]}，控制字节却是 {fmt_ctrl(ctrl)}"
                    "（bit6 = 0 表示 PWM）",
                    "bit6 是模式位：**0 = PWM，1 = PTO**。想发固定个数的脉冲，"
                    "这一位必须是 1，否则输出变成连续方波，永远走不完")

            if mode == MODE_MULTI and b_seg != 1:
                add("P6", "ERROR", subj,
                    f"模式是多段，控制字节 {fmt_ctrl(ctrl)} 的 bit5 = 0（单段）",
                    "bit5：**0 = 单段，1 = 多段**。多段要置 1，"
                    "否则只发第一段就结束（常用值 16#E0）")
            if mode in (MODE_SINGLE, MODE_PWM) and b_seg != 0:
                add("P6", "ERROR", subj,
                    f"模式是 {MODE_LABEL[mode]}，控制字节 {fmt_ctrl(ctrl)} 的 bit5 = 1（多段）",
                    "bit5：0 = 单段，1 = 多段。PWM 和单段 PTO 都要置 0，"
                    "置 1 会去读包络表，读到什么就是什么")

            if b_en == 0:
                add("P7", "WARN", subj,
                    f"控制字节 {fmt_ctrl(ctrl)} 的 bit7 = 0（未使能）",
                    "bit7 是使能位。写了控制字节但 bit7 = 0，PLS 执行了也不会输出——"
                    "这是「写了完全没反应」的第一个要查的地方")

        # ---- P5 更新位 ----
        if ctrl is not None:
            want = []
            if r["want_freq"]:
                want.append((BIT_FREQ, "频率" if mode != MODE_PWM else "周期",
                             "bit0", FREQ_SM[ch] if ch in FREQ_SM else "SMW68"))
            if r["want_width"] and mode == MODE_PWM:
                want.append((BIT_WIDTH, "脉宽", "bit1",
                             WIDTH_SM[ch] if ch in WIDTH_SM else "SMW70"))
            if r["want_pulses"] and mode != MODE_PWM:
                want.append((BIT_PULSE, "脉冲数", "bit2",
                             PULSE_SM[ch] if ch in PULSE_SM else "SMD72"))
            for bit, what, bname, addr in want:
                if not (ctrl >> bit) & 1:
                    add("P5", "ERROR", subj,
                        f"要改{what}（{addr}），但控制字节 {fmt_ctrl(ctrl)} 的 "
                        f"{bname} = 0",
                        f"{bname} 是「本次执行更新{what}」的开关。不置位的话，"
                        f"往 {addr} 里写的值**不会生效**——PLC 照旧用上一次的值。"
                        "这是「频率改了但波形没变」的第一大原因。"
                        f"做法：把 {bname} 置 1（如 16#C0 → 16#C1），"
                        "或者每次改值前重写一遍控制字节")

        # ---- P8 频率上限 ----
        if mode == MODE_PWM:
            tb = r["tb"] or (tb_from_ctrl(ctrl) if ctrl is not None else "us")
            hz = pw_hz(r["cycle"], tb) if r["cycle"] else None
            limit = MAX_HZ_PWM
            label = "PWM"
        elif mode == MODE_MULTI:
            hz = r["hz"]
            limit = MAX_HZ_MULTI
            label = "PTO 多段"
        else:
            hz = r["hz"]
            limit = MAX_HZ_SINGLE
            label = "PTO 单段"
        if hz is not None and hz > limit:
            add("P8", "ERROR", subj,
                f"{label} 频率 {fmt_hz(hz)} 超过上限 {limit:,} Hz",
                f"官方：PTO **单段 65,535 Hz**、**多段 100,000 Hz**、PWM 100 kHz。"
                + ("注意多段的上限比单段**高**，这个方向常被记反。"
                   if mode == MODE_MULTI else "")
                + "超上限时实际输出会被钳到上限附近，量出来比设定值低")

        # ---- P9 PWM 周期 ----
        if mode == MODE_PWM:
            tb = r["tb"] or (tb_from_ctrl(ctrl) if ctrl is not None else None)
            if r["tb"] and ctrl is not None and r["tb"] != tb_from_ctrl(ctrl):
                add("P9", "ERROR", subj,
                    f"表里写时基 {r['tb']}，控制字节 {fmt_ctrl(ctrl)} 的 bit3 却是 "
                    f"{tb_from_ctrl(ctrl)}",
                    "bit3 是 PWM 时基：**0 = 1 μs，1 = 1 ms**。这一位与预期不符时，"
                    "同一个周期值差 1000 倍——「我设 1000，量出来是 1 ms 还是 1 s」"
                    "就是这一位")
            if r["cycle"] is not None and tb:
                lo, hi = PWM_CYCLE_US if tb == "us" else PWM_CYCLE_MS
                unit = "μs" if tb == "us" else "ms"
                if r["cycle"] < lo or r["cycle"] > hi:
                    add("P9", "ERROR", subj,
                        f"周期 {r['cycle']} {unit} 超出范围（{lo}~{hi} {unit}）",
                        "官方：PWM 周期 **10~65535 μs**（1 μs 时基）或 "
                        "**2~65535 ms**（1 ms 时基）。超范围时周期被钳到边界值，"
                        "占空比跟着一起错。另外官方还有一句「周期小于 2 个时间单位时"
                        "**默认按 2 个时间单位**处理」——设成 1 不会报错，"
                        "只会安静地按 2 跑，频率只有一半")

        # ---- P10 PWM 脉宽 ----
        if mode == MODE_PWM and r["width"] is not None:
            tb = r["tb"] or (tb_from_ctrl(ctrl) if ctrl is not None else "us")
            unit = "μs" if tb == "us" else "ms"
            if r["width"] < 0 or r["width"] > PWM_WIDTH_MAX:
                add("P10", "ERROR", subj,
                    f"脉宽 {r['width']} 超出范围（0~{PWM_WIDTH_MAX}）",
                    "脉宽与周期用同一个单位（时基单元），取值范围 0~65535")
            elif r["width"] == 0:
                add("P10", "INFO", subj, "脉宽 0 → 占空比 0%，输出一直为低",
                    "官方：脉宽 0 等于**禁止输出**（不是「输出一个极窄脉冲」）。"
                    "想停 PWM 也可以用这个办法，或者把使能位 bit7 写 0")
            elif tb == "us" and r["width"] < PWM_WIDTH_MIN_US:
                add("P10", "WARN", subj,
                    f"脉宽 {r['width']} μs 低于最小值 {PWM_WIDTH_MIN_US} μs",
                    "官方：脉宽最低 **4 μs**（设 0 是禁止输出）。低于 4 μs 时"
                    "实际输出按 4 μs 处理，占空比比算出来的大")
            if r["cycle"] and r["width"] > r["cycle"]:
                add("P10", "WARN", subj,
                    f"脉宽 {r['width']} 大于周期 {r['cycle']}",
                    "官方：脉宽 ≥ 周期时占空比为 **100%**，输出**一直接通**。"
                    "如果你的本意是「接近满占空」，注意这时已经不是脉冲了")

        # ---- P11 脉冲数 ----
        if mode != MODE_PWM and r["pulses"] is not None:
            if r["pulses"] < MIN_PULSE or r["pulses"] > MAX_PULSE:
                add("P11", "ERROR", subj,
                    f"脉冲数 {r['pulses']:,} 超出范围（1 ~ {MAX_PULSE:,}）",
                    "脉冲数是 32 位有符号双字（SMD72 这种）。写 0 或负数都不会输出；"
                    "超过 2,147,483,647 会溢出成负数，现象是「一发就停」")

        # ---- P12 单段排队 ----
        if mode == MODE_SINGLE and r["queue"] is not None and r["queue"] > 1:
            add("P12", "ERROR", subj,
                f"单段模式下同时排队了 {r['queue']} 个脉冲串",
                "官方：单段 PTO **一次只能排队一个脉冲串**。上一个还没发完就再触发"
                "一次，管道溢出（状态字节 SM66.6 置位），后续脉冲串**被丢弃**，"
                "而且**只能手动复位或 STOP→RUN 才能恢复**，不会自己好。"
                "做法：用 SM66.7（PTO 空闲）做互锁，或者改用多段包络")

        # ---- P13 多段参数 ----
        if mode == MODE_MULTI:
            if r["segs"] is not None:
                if r["segs"] < 1:
                    add("P13", "ERROR", subj, "段数是 0", "至少要有 1 段")
                elif r["segs"] > MAX_SEGMENTS:
                    add("P13", "ERROR", subj,
                        f"段数 {r['segs']} 超过上限 {MAX_SEGMENTS}",
                        f"官方：包络最多 **{MAX_SEGMENTS} 段**，每段 12 字节，"
                        f"整表 {MAX_SEGMENTS * SEG_BYTES:,} 字节")
            if r["seg_bytes"] is not None and r["seg_bytes"] != SEG_BYTES:
                add("P13", "ERROR", subj,
                    f"每段 {r['seg_bytes']} 字节，应该是 {SEG_BYTES} 字节",
                    "官方：每段固定 **12 字节**——32 位起始频率 + 32 位结束频率 + "
                    "32 位脉冲数。字节数不对，后面的段全部错位，读到的是垃圾频率")
            if r["seg_ts_us"] is not None and r["seg_ts_us"] < TS_MIN_US:
                add("P13", "WARN", subj,
                    f"每段耗时 {r['seg_ts_us']} μs 低于 {TS_MIN_US} μs",
                    "每段耗时 Ts 由 Ts = PC / (Fmin + |ΔF| / 2) 算出来（PC 是该段"
                    "脉冲数）。**Ts 少于 500 μs 会导致管道下溢**（SM66.6），"
                    "现象是加速到一半突然停。做法：加大该段脉冲数、或减小频率跨度、"
                    "或把一段拆成几段")

        # ---- P14 事件号 ----
        if r["event"] is not None:
            exp = EVENTS.get(ch)
            if exp and r["event"] != exp:
                hint = ""
                if r["event"] == 21:
                    hint = ("**21 不是 PLS 的事件号**——这是最常错的一个。"
                            "PLS2 是 **34**。**21/22 是定时器 T32/T96 的定时中断**"
                            "（见 `timer_check.py`），23 以后是别的资源。")
                add("P14", "ERROR", subj,
                    f"通道 {ch} 的中断事件号应该是 {exp}，表里写 {r['event']}",
                    f"官方：**19 = PLS0、20 = PLS1、34 = PLS2**（对应 Q0.0 / Q0.1 / "
                    f"Q0.3）。{hint}写错事件号时中断永远不进，现象是「脉冲发完了但"
                    "后面的动作不执行」")

        # ---- P15 状态位 ----
        if r["read"]:
            addr, bit = r["read"]
            exp_addr = STATUS_SM.get(ch)
            if exp_addr and addr != exp_addr:
                add("P15", "ERROR", subj,
                    f"通道 {ch} 的状态字节是 {exp_addr}，表里读的是 {addr}",
                    "三路的状态字节分别是 SMB66 / SMB76 / SMB566。读错字节等于在"
                    "看别的通道的状态——「明明发完了却一直显示忙」就是这么来的")
            elif bit <= 3:
                add("P15", "ERROR", subj,
                    f"{addr}.{bit} 是未定义位（状态字节只有 bit4~bit7 有意义）",
                    "状态字节的位定义：**bit4 增量计算错误、bit5 包络被用户禁用、"
                    "bit6 管道溢出/下溢、bit7 PTO 空闲**。bit0~bit3 未使用，"
                    "读出来恒为 0")
            elif bit == 7:
                if not idle_hint_done:
                    idle_hint_done = True
                    add("P15", "INFO", "状态位语义",
                        f"{addr}.7 是「PTO **空闲**」，为 1 表示发完了",
                        "这一位是**空闲**标志，不是「正在输出」。等脉冲发完要判 "
                        "「= 1」；如果按「= 1 表示忙」写逻辑，就会永远等不到。"
                        "另外：单段排队溢出后这一位不会自动清，只能手动复位或 STOP→RUN")

    # ---- 全局 ----
    if any(is_relay_cpu(r["cpu"]) for r in rows):
        blind.append("官方 PWM 页的「可实现数量」表把 SR20 / SR30 / SR40 / SR60 "
                     "也列了进去（两个/三个通道），与「PTO/PWM 必须晶体管输出」"
                     "冲突——本包按晶体管判，SR/CR 报 P3")
    if any(r["mode"] == MODE_PWM for r in rows):
        blind.append("PWM 的脉宽寄存器（SMW70 / SMW80 / SMW570）来自公开例程口径，"
                     "官方 PLS 页的寄存器表没有单列「脉宽」一行，标 inferred")
    if not any(r["fw"] for r in rows):
        blind.append("没有固件版本，ST60 的「第 4 路要 V2.8」未判")

    return findings, blind


# 这几条永远成立，但**不算盲区**（不影响退出码）——否则干净的输入表也只能退 2
BOUNDARY = [
    "实际输出波形、包络表里的内容、向导生成的子程序，离线看不到",
    "信号板（SB）与扩展模块能不能带脉冲输出，官方口径是不支持，"
    "但本包没有逐型号的对照表，未判",
]


# ---------------------------------------------------------------- 输出
def fmt_ctrl(n: int) -> str:
    return f"16#{n:02X}"


def fmt_fw(fw: tuple[int, int] | None) -> str:
    return f"V{fw[0]}.{fw[1]}" if fw else "未给"


def fmt_hz(hz: float) -> str:
    if hz >= 1000:
        return f"{hz / 1000:.3g} kHz"
    return f"{hz:.4g} Hz"


def bits_of(ctrl: int) -> str:
    return "".join(str((ctrl >> b) & 1) for b in range(7, -1, -1))


def render(findings: list[dict], rows: list[dict], blind: list[str]) -> str:
    n_bad = sum(1 for f in findings if f["severity"] in ("ERROR", "WARN"))
    n_info = len(findings) - n_bad
    head_line = f"{len(rows)} 个通道；" + (f"{n_bad} 条问题" if n_bad
                                          else "没有 ERROR / WARN")
    if n_info:
        head_line += f"，{n_info} 条提示"
    lines = ["PTO / PWM 脉冲输出组态（离线）", "=" * 44, head_line]
    if rows:
        head = [("通道", 12, False), ("模式", 10, False), ("输出点", 7, False),
                ("型号", 6, False), ("控制字节", 9, False), ("位序", 10, False),
                ("频率/周期", 12, True), ("脉冲/脉宽", 11, True)]
        lines += ["", " ".join(_pad(t, w, rt) for t, w, rt in head)]
        for r in rows:
            ch = r["ch"]
            if r["mode"] == MODE_PWM:
                tb = r["tb"] or (tb_from_ctrl(r["ctrl"]) if r["ctrl"] is not None else "us")
                cyc = f"{r['cycle']} {tb}" if r["cycle"] is not None else "—"
                other = f"{r['width']}" if r["width"] is not None else "—"
            else:
                cyc = fmt_hz(r["hz"]) if r["hz"] is not None else "—"
                other = f"{r['pulses']:,}" if r["pulses"] is not None else "—"
            cells = [
                (f"{ch} {r['name']}" if (r["name"] and ch is not None)
                 else (r["name"] or (str(ch) if ch is not None else "—")), 12, False),
                (MODE_LABEL.get(r["mode"] or "", r["mode_raw"] or "—"), 10, False),
                (PTO_POINTS.get(ch, "—") if r["point"] == "" else r["point"], 7, False),
                (r["cpu"] or "—", 6, False),
                (fmt_ctrl(r["ctrl"]) if r["ctrl"] is not None else "—", 9, False),
                (bits_of(r["ctrl"]) if r["ctrl"] is not None else "—", 10, False),
                (cyc, 12, True),
                (other, 11, True),
            ]
            lines.append(" ".join(_pad(t, w, rt) for t, w, rt in cells))

    if blind:
        lines += ["", "没查到（盲区）："]
        lines += [f"  · {b}" for b in blind]
    if BOUNDARY:
        lines += ["", "边界（永远存在，不算盲区）："]
        lines += [f"  · {b}" for b in BOUNDARY]
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    lines += ["", "官方口径（S7-200 SMART 脉冲输出）：",
              "  · 输出点 Q0.0 / Q0.1 / **Q0.3**；ST60 + V2.8 起第 4 路 Q0.2",
              f"  · 频率上限：PTO 单段 {MAX_HZ_SINGLE:,} Hz、多段 {MAX_HZ_MULTI:,} Hz、"
              f"PWM {MAX_HZ_PWM:,} Hz",
              f"  · 脉冲数 1 ~ {MAX_PULSE:,}；多段每段 {SEG_BYTES} 字节、最多 "
              f"{MAX_SEGMENTS} 段",
              "  · 控制字节 bit6：0 = PWM、1 = PTO；bit5：0 = 单段、1 = 多段",
              "  · 中断事件：19 = PLS0、20 = PLS1、34 = PLS2",
              "", "边界：第 4 路的 SM 地址官方未列，不猜；实际波形、包络表内容离线看不到。"]
    return "\n".join(lines)


def render_map() -> str:
    lines = ["S7-200 SMART 脉冲输出 —— 官方表速查", "=" * 50,
             "", "一、三路（四路）寄存器", ""]
    lines.append("  " + _pad("通道", 8) + _pad("输出点", 8) + _pad("控制字节", 10)
                 + _pad("频率/周期", 12) + _pad("脉冲数/脉宽", 15)
                 + _pad("包络表起址", 12) + _pad("状态字节", 10) + "包络当前段")
    for ch in (0, 1, 2):
        lines.append("  " + _pad(f"PTO{ch}", 8) + _pad(PTO_POINTS[ch], 8)
                     + _pad(CTRL_SM[ch], 10) + _pad(FREQ_SM[ch], 12)
                     + _pad(f"{PULSE_SM[ch]}/{WIDTH_SM[ch]}", 15)
                     + _pad(ENV_SM[ch], 12) + _pad(STATUS_SM[ch], 10)
                     + SEGNO_SM[ch])
    lines += ["",
              "  · **第三个通道是 Q0.3，不是 Q0.2**（这一条错得最多）",
              "  · 同一个 SMW68：**PTO 里是频率、PWM 里是周期**",
              "  · 包络表起址里存的是**偏移量**，不是绝对地址",
              f"  · 第 4 路（ST60 + V2.8）的输出点是 **Q0.2**，但官方 PLS 页的"
              f"寄存器表只有三列——SM 地址未公布，本包不猜",
              "  · 脉宽寄存器（SMW70 / SMW80 / SMW570）来自例程口径，标 inferred",
              "",
              "二、控制字节的八个位", ""]
    bitrows = [
        ("bit7", "使能", "0 = 不输出", "写了没反应先查这里"),
        ("bit6", "模式", "0 = PWM，1 = PTO", "反了就是「动一下就停」"),
        ("bit5", "单段/多段", "0 = 单段，1 = 多段", "多段要去读包络表"),
        ("bit4", "保留", "—", "不要置 1"),
        ("bit3", "PWM 时基", "0 = 1 μs，1 = 1 ms", "差 1000 倍的就是这一位"),
        ("bit2", "更新脉冲数", "1 = 本次执行更新", "不置位，写进去不生效"),
        ("bit1", "更新脉宽", "1 = 本次执行更新", "PWM 用"),
        ("bit0", "更新频率/周期", "1 = 本次执行更新", "「改了没用」的第一大原因"),
    ]
    lines.append("  " + _pad("位", 7) + _pad("含义", 14) + _pad("取值", 22) + "坑")
    for b, mean, val, pit in bitrows:
        lines.append("  " + _pad(b, 7) + _pad(mean, 14) + _pad(val, 22) + pit)
    lines += ["", "三、常用控制字节值", ""]
    for v in sorted(CTRL_BYTES):
        lines.append(f"  {fmt_ctrl(v)}　{bits_of(v)}　{CTRL_BYTES[v]}")
    lines += ["",
              "  例：`16#C1` 写完，每次执行 PLS 都会把 SMW68 的新值吃进去；",
              "      写成 `16#C0` 的话，SMW68 改了也白改。",
              "",
              "四、频率 / 周期 / 脉冲数", "",
              f"  · PTO 单段频率上限 **{MAX_HZ_SINGLE:,} Hz**（16 位，所以是 65535）",
              f"  · PTO 多段频率上限 **{MAX_HZ_MULTI:,} Hz**（比单段**高**，别记反）",
              f"  · PWM 最高 **{MAX_HZ_PWM:,} Hz**",
              f"  · 脉冲数 **1 ~ {MAX_PULSE:,}**（32 位有符号）",
              f"  · PWM 周期：1 μs 时基 **{PWM_CYCLE_US[0]}~{PWM_CYCLE_US[1]} μs**；"
              f"1 ms 时基 **{PWM_CYCLE_MS[0]}~{PWM_CYCLE_MS[1]} ms**",
              f"  · PWM 脉宽 0~{PWM_WIDTH_MAX}（时基单元），最低 **{PWM_WIDTH_MIN_US} μs**，"
              "设 0 = 禁止输出",
              "  · 脉宽 ≥ 周期 → 占空比 100%（输出常通）；周期 < 2 个时间单位 → 按 2 处理",
              "",
              "五、多段（包络）", "",
              f"  · 每段固定 **{SEG_BYTES} 字节**：32 位起始频率 + 32 位结束频率 + 32 位脉冲数",
              f"  · 最多 **{MAX_SEGMENTS} 段**（整表 {MAX_SEGMENTS * SEG_BYTES:,} 字节）",
              "  · 每段耗时 **Ts = PC / (Fmin + |ΔF| / 2)**，PC 是该段脉冲数",
              "  · 加速度 **As = ΔF / Ts**",
              f"  · **Ts 少于 {TS_MIN_US} μs 会管道下溢**（SM66.6），加速到一半突然停",
              "",
              "六、中断事件号", ""]
    for ch, ev in EVENTS.items():
        lines.append(f"  {ev:>3}　PLS{ch}（{PTO_POINTS[ch]}）脉冲计数完成")
    lines += ["",
              "  **21 不是 PLS 的事件号**。19/20 之后直接跳到 34——中间的 21/22 是"
              "定时器 T32/T96 的定时中断（见 `timer_check.py`），23 以后是别的资源。",
              "",
              "七、状态字节（SMB66 / SMB76 / SMB566）", "",
              "  bit7　PTO **空闲**（= 1 表示发完了，不是「正在输出」）",
              "  bit6　管道溢出 / 下溢（单段排队多个、或多段 Ts 太短）",
              "  bit5　包络被用户禁用",
              "  bit4　增量计算错误",
              "  bit0~3　未使用，恒为 0",
              "",
              "  溢出后**只能手动复位或 STOP→RUN**，不会自己好。",
              "",
              "八、按 CPU 的通道数", ""]
    for cpu, n in CPU_CHANNELS.items():
        extra = "（V2.8 起 4 路，多一个 Q0.2）" if cpu in CPU_CHANNELS_V28 else ""
        lines.append(f"  {cpu}　{n} 路　Q0.0 / Q0.1"
                     + (" / Q0.3" if n >= 3 else "") + extra)
    lines += ["  继电器输出（SR / CR）**不支持**脉冲输出",
              "",
              "九、七个最容易错的", "",
              "  · 第三个通道是 **Q0.3**，不是 Q0.2",
              "  · **更新位不置，写进去的值不生效**——`16#C0` 后面改 SMW68 白改",
              "  · **多段上限（100 kHz）比单段（65.5 kHz）高**，别记反",
              "  · 同一个 SMW68：PTO 里是**频率**、PWM 里是**周期**",
              "  · 事件号 **34** 是 PLS2，不是 21",
              "  · **SM66.7 = 空闲**，不是「正在输出」",
              "  · 单段**一次只能排队一个**脉冲串，溢出后要手动复位或 STOP→RUN",
              ]
    lines = [x.replace("**", "") for x in lines]
    lines += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(lines)


def render_calc(args) -> str:
    lines = ["脉冲输出换算", "=" * 44]
    tb = args.tb or "us"
    unit = "μs" if tb == "us" else "ms"

    if args.hz:
        hz = float(args.hz)
        period_us = 1_000_000.0 / hz
        lines += ["", f"  频率 {fmt_hz(hz)}",
                  f"  → 周期 {period_us:.4g} μs（{period_us / 1000:.4g} ms）"]
        for label, limit in (("PTO 单段", MAX_HZ_SINGLE), ("PTO 多段", MAX_HZ_MULTI)):
            mark = "OK" if hz <= limit else f"**超上限**（{limit:,}）"
            lines.append(f"  → {label}：{mark}")
        lines.append(f"  → 该频率下走 1 个脉冲需 {period_us:.4g} μs")

    if args.cycle:
        cyc = int(args.cycle)
        hz = pw_hz(cyc, tb)
        lines += ["", f"  周期 {cyc} {unit}",
                  f"  → 频率 {fmt_hz(hz) if hz else '—'}"
                  + ("（超过 PWM 上限 100 kHz）" if hz and hz > MAX_HZ_PWM else "")]
        lo, hi = PWM_CYCLE_US if tb == "us" else PWM_CYCLE_MS
        lines.append(f"  → 范围检查：{'在' if lo <= cyc <= hi else '**不在**'}"
                     f" {lo}~{hi} {unit} 内")
        if cyc < 2:
            lines.append("  → 周期 < 2 个时间单位，实际按 2 处理")
        if args.width is not None:
            w = int(args.width)
            duty = (min(w, cyc) / cyc * 100.0) if cyc else 0.0
            lines += [f"  → 脉宽 {w} {unit} → 占空比 {duty:.2f}%"]
            if w == 0:
                lines.append("     （脉宽 0 = 禁止输出，不是极窄脉冲）")
            elif tb == "us" and w < PWM_WIDTH_MIN_US:
                lines.append(f"     （低于最低 {PWM_WIDTH_MIN_US} μs，按 "
                             f"{PWM_WIDTH_MIN_US} μs 处理）")
            elif w > cyc:
                lines.append("     （脉宽 ≥ 周期 → 100%，输出常通）")
            if w and w <= cyc:
                lines.append(f"  → 高电平 {w} {unit}、低电平 {cyc - w} {unit}")

    if args.seg_pulses and args.fstart is not None and args.fend is not None:
        pc = int(args.seg_pulses)
        f1 = float(args.fstart)
        f2 = float(args.fend)
        fmin = min(f1, f2)
        df = abs(f2 - f1)
        denom = fmin + df / 2.0
        lines += ["", "  多段（包络）单段换算：",
                  f"  起始 {fmt_hz(f1)} → 结束 {fmt_hz(f2)}，该段 {pc:,} 个脉冲"]
        if denom <= 0:
            lines += ["  → 平均频率为 0，算不出耗时（起止频率都填 0？）"]
        else:
            ts_s = pc / denom
            ts_us = ts_s * 1_000_000.0
            acc = df / ts_s if ts_s else 0.0
            lines += [f"  → 平均频率 {fmt_hz(denom)}",
                      f"  → 每段耗时 Ts = PC / (Fmin + |ΔF|/2) = {pc:,} / {denom:.6g} "
                      f"= **{ts_s:.6g} s**（{ts_us:,.0f} μs）",
                      f"  → 加速度 As = ΔF / Ts = {acc:,.4g} Hz/s"]
            if ts_us < TS_MIN_US:
                lines.append(f"  → **Ts 少于 {TS_MIN_US} μs，会管道下溢**（SM66.6）。"
                             "加大该段脉冲数、减小频率跨度、或把一段拆成几段")
            else:
                lines.append(f"  → Ts 高于 {TS_MIN_US} μs 下限，安全")
        if max(f1, f2) > MAX_HZ_MULTI:
            lines.append(f"  → **频率超过多段上限 {MAX_HZ_MULTI:,} Hz**")

    if len(lines) == 2:
        lines += ["", "  给一个数就能算：",
                  "    --hz 20000                 频率 → 周期，并查单段/多段上限",
                  "    --cycle 1000 --tb us       周期 → 频率，并查 PWM 范围",
                  "    --cycle 1000 --width 200   加占空比",
                  "    --seg-pulses 10000 --fstart 500 --fend 2000",
                  "                               多段一段的 Ts 与加速度"]
    return "\n".join(lines)


def _dwidth(s: str) -> int:
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    gap = max(0, width - _dwidth(s))
    return (" " * gap + s) if right else (s + " " * gap)


_DEMO_COLS = ["通道名", "通道", "输出点", "型号", "固件", "模式", "控制字节",
              "频率", "周期", "时基", "脉宽", "脉冲数", "段数", "每段字节",
              "每段耗时", "排队串数", "事件号", "状态位",
              "更新频率", "更新脉冲数", "更新脉宽"]
_DEMO_ROWS = [
    ["送料轴", "0", "Q0.0", "ST40", "V2.5", "PTO单段", "16#C1",
     "20000", "", "", "", "10000", "", "", "", "", "19", "SM66.7", "是", "否", ""],
    ["进给轴", "1", "Q0.3", "ST40", "V2.5", "PTO单段", "16#C0",
     "5000", "", "", "", "20000", "", "", "", "", "20", "SM76.7", "是", "否", ""],
    ["主轴", "2", "Q0.3", "ST40", "V2.5", "PWM", "16#82",
     "", "1000", "us", "200", "", "", "", "", "", "", "SM566.7", "否", "", "是"],
    ["包装轴", "0", "Q0.2", "ST20", "V2.5", "PTO单段", "16#C0",
     "3000", "", "", "", "5000", "", "", "", "", "19", "SM66.7", "否", "否", ""],
    ["分拣轴", "1", "Q0.1", "ST60", "V2.5", "PTO多段", "16#C0",
     "120000", "", "", "", "30000", "300", "10", "", "", "20", "SM76.7", "否", "否", ""],
    ["伺服轴", "2", "Q0.3", "ST40", "V2.5", "PTO单段", "16#C0",
     "8000", "", "", "", "3000", "", "", "", "2", "21", "SM566.6", "否", "否", ""],
    ["加热器", "2", "Q0.3", "SR40", "V2.5", "PWM", "16#82",
     "", "500", "us", "10", "", "", "", "", "", "", "SM566.7", "否", "", "是"],
]
DEMO = "\n".join(",".join(r) for r in [_DEMO_COLS] + _DEMO_ROWS) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PTO / PWM 脉冲输出组态核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例脉冲表 CSV")
    sub.add_parser("map", help="打印寄存器表、控制字节位表、上限与事件号")

    c = sub.add_parser("calc", help="频率 / 周期 / 占空比 / 多段 Ts 换算")
    c.add_argument("--hz", type=float, help="PTO 频率，如 20000")
    c.add_argument("--cycle", type=float, help="PWM 周期值（单位随时基）")
    c.add_argument("--tb", choices=("us", "ms"), help="PWM 时基，默认 us")
    c.add_argument("--width", type=float, help="PWM 脉宽（单位随时基）")
    c.add_argument("--seg-pulses", type=float, help="多段某一段的脉冲数")
    c.add_argument("--fstart", type=float, help="该段起始频率")
    c.add_argument("--fend", type=float, help="该段结束频率")

    p = sub.add_parser("check", help="核对脉冲输出组态")
    p.add_argument("table", help="脉冲表 CSV")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "calc":
        print(render_calc(args))
        return 0

    rows, err = load_rows(Path(args.table))
    if err:
        print(err, file=sys.stderr)
        return 3

    findings, blind = check(rows)

    if args.json:
        print(json.dumps({"rows": rows, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, rows, blind))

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
