#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""constraint_check.py — 一套配置的跨类冲突核对（离线只读）。

一句话：**每一样都够，凑在一起跑不起来**。包内工具都是按「一类资源」分家的，
用户手上却只有一台机器——CPU 定了、模块插了、轴配了、口用了、HSC 占了、PID 分了，
他要知道的是「这套配置有几处会当场翻车」，而不是逐个工具各查一遍再把结论拼起来。
拼的过程没人管，而错误恰恰出在拼接处：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `io_conflict_check.py` | 一个 I/O 点被谁占了 | 只看点，不看这个点上两种功能能不能共存 |
| `modbus_master_check.py` | 一个端口的轮询时间账 | 只看时间，不看同端口两种角色 |
| `hsc_check.py` | 单路 HSC 的模式与滤波 | 只看一路，不看多路抢同一引脚 |
| `g2_motion_res_check.py` | 轴**数量**够不够 | 数量够不等于点位不撞 |
| `g2_motion_combo_check.py` | 一根轴配一个功能**允许不允许** | 不管点位与引脚落到哪 |
| `firmware_update_check.py` | 型号 × 升级方式 | 不管降级与恢复出厂 |
| `pou_encrypt_check.py` | 三层密码的**长度与字符** | 不管「该不该设」 |
| `download_init_check.py` | 下载后数据被清 | 不管「改了保持区却只下程序块」这个顺序错 |

这一页补的就是这张拼接网：**一张表进，十类码出**（CT0 认不出 + 九类冲突），
每条附「细节归哪个工具」。

## 十类码

| 码 | 判什么 | 典型后果 |
|---|---|---|
| `CT0` | 认不出与填错（类别、固件、型号、数字、用途、角色） | 表本身不成立，后面的判定全废 |
| `CT1` | 同一个 Q 点被两种用途占用；PTO 与 PWM 复用同一输出 | 输出被强制驱动，逻辑全乱 |
| `CT2` | 改了保持区却只下程序块；下系统块会按新设置初始化保持区 | 改完发现数据被清 |
| `CT3` | 同一个端口两种角色；同一时刻多于一条 `MBUS_MSG` 激活 | 通信假死、6 号错误 |
| `CT4` | HSC 通道重复、引脚被两路共用、编码器轴与 HSC6/HSC7 共享额度超了 | 高速计数丢失 |
| `CT5` | 循环周期与 IRT 轴数对不上建议值；PTO 根数顶到资源线 | 定位精度不稳 |
| `CT6` | 固件 V3.3 降级；恢复出厂会清保持区与 IP | 现场升级变砖 |
| `CT7` | 无密码就交付；CPU/POU 密码长度越界 | 交付后被改 |
| `CT8` | 继电器输出做 PTO/PWM/高速脉冲；SR24 上配 PTO 轴 | 触点寿命骤降、丢步 |
| `CT9` | PID 回路号重复；回路数超型号上限 | 回路互相踩 |

## 事实从哪来

判定用的数字**不在本文件里抄第二遍**，全部走 `claims.py` 读 `claims.jsonl`：

| 断言 | 用在哪 | 证据 |
|---|---|---|
| `hw.relay_no_highspeed` | CT8 继电器不得做高速脉冲 | official |
| `spec.sr24.pto_axes` | CT8 SR24 的 PTO 轴为 0 | inferred（继电器板载输出推的） |
| `fw.v33_no_downgrade` | CT6 V3.3 不可降级 | official |
| `motion.enc_axes` | CT4 编码器轴与 HSC6/HSC7 共享 2 个 | official |
| `motion.irt_period_budget` | CT5 各周期建议 IRT 轴数 | official |
| `motion.pto_share` | CT5 5 根 PTO 约占 35% | official |
| `spec.sr24.retain_area_kb` | CT2 保持区上限 | official |
| `spec.sr24.pid_loops` | CT9 PID 回路上限 | official |
| `catalog_g2_v32/v33.json` | CT0 型号、CT8 模块输出类型 | official |

`claims` 里没有的，本工具**不编**：要么标 `observed` 并写明包内哪一页说过，
要么进盲区（退出码 2），绝不按「相邻型号大概也这样」推。

用法
----
    python constraint_check.py map
    python constraint_check.py demo
    python constraint_check.py check 配置表.csv [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码、数字不是数字）/
4 内部错误。

CSV 列（别名见 COL_ALIAS，只有「类别」必填，其余按类填）
----------------------------------------------------------
    类别, 名称, 固件, 型号, 点类型, 占用Q, 用途, 轴类型, 端口, 端口角色,
    从站数, 并发请求, 通道, 引脚, 中断周期ms, 回路号, 循环周期ms,
    保持区KB, 本次下载, 改了, 计划动作, 密码层级, 密码长度, 交付, 备注

一条经验：**只在用到时才填**。轴那一行填「轴类型 / 占用Q / 用途」，
通信口那一行填「端口 / 端口角色 / 从站数 / 并发请求」，别把整张表填满——
填了就会被判，填错比不填更糟。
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

try:
    import claims as _claims
except ImportError:  # 直接 python scripts/constraint_check.py 时也能跑
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import claims as _claims

try:
    import version_check as _vc
except ImportError:  # 同上
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import version_check as _vc

_MATRIX: dict | None = None


def _matrix() -> dict:
    """能力矩阵只读一次：这张表每次体检都要查好几格，别反复解析 JSON。"""
    global _MATRIX
    if _MATRIX is None:
        _MATRIX = _vc.load_matrix()
    return _MATRIX


def _is_relay_cpu(model: str | None) -> bool:
    """型号前缀是不是继电器输出的 CPU（SR / CR）。

    输出类型是**型号属性，不是代属性**：ST 前缀是晶体管、SR 与 CR 是继电器。
    判据只认前缀，不认「是不是 SR24」——SR20/SR30/SR40/SR60/CR20… 一样是继电器，
    一样做不了 PTO/PWM。
    """
    m = (model or "").strip().upper()
    return m.startswith(("SR", "CR"))


def _limit_cell(limit_id: str, model: str | None,
                fw_key) -> tuple[dict | None, object, str]:
    """按「型号 + 固件」去能力矩阵取一格上限，返回 (档案, 值, 证据标记)。

    为什么不直接用 claims：`spec.sr24.pid_loops` 的 `applies_to` 只写了 SR24，
    拿它判 ST32 等于借来源；`motion.pto_axes` 又只写 ST32。矩阵是「机型 × 上限」
    的全表，问到哪台取哪格；取不到（型号 + 固件给不出唯一档案、或那一格是 `?`）
    就返回 None，由调用方标盲区——**不拿邻代或别的型号顶上去**。
    """
    dev = _vc.device_for_model(_matrix(), model, fw_key)
    if dev is None:
        return None, None, ""
    item = _matrix()["limits"].get(limit_id) or {}
    return (dev, item.get("values", {}).get(dev["id"]),
            (item.get("evidence") or {}).get(dev["id"], ""))

# ---------------------------------------------------------------- 常量
KINDS = ("CPU", "模块", "轴", "通信口", "HSC", "PID", "中断", "项目")

# 输出点的用途。PTO / PWM / 高速脉冲 三者都是「这个 Q 点被硬件抢走了」
USE_NORMAL = "普通输出"
USE_PTO = "PTO"
USE_PWM = "PWM"
USE_FAST = "高速脉冲"
USE_IDLE = "未用"
USES = (USE_NORMAL, USE_PTO, USE_PWM, USE_FAST, USE_IDLE)
HIGH_SPEED_USES = (USE_PTO, USE_PWM, USE_FAST)

AXIS_TYPES = ("PTO", "IRT", "虚轴", "编码器", "不确定")

PORT_ROLES = ("主站", "从站", "自由口", "未用", "不确定")

DL_MODES = ("程序块", "系统块", "全部", "未下载", "不确定")

CHANGED = ("保持区", "系统块", "无", "不确定")

ACTIONS = ("无", "升级", "降级", "恢复出厂", "不确定")

PW_LAYERS = ("无", "CPU", "项目", "POU", "多层", "不确定")

DO_TYPES = ("晶体管", "继电器", "混合", "不确定")

# official：CPU 密码 10~63；POU 密码 10~32（references/pou-encrypt.md）
PW_LEN = {"CPU": (10, 63), "POU": (10, 32)}

CHECK_CODES = ("CT0", "CT1", "CT2", "CT3", "CT4", "CT5",
               "CT6", "CT7", "CT8", "CT9")

SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["CT5"] = "WARN"
SEVERITY["CT7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

_CODE_DESC = {
    "CT0": "认不出与填错（类别、固件、型号、数字、用途、角色）",
    "CT1": "同一个 Q 点被两种用途占用（PTO/PWM/高速脉冲 与 普通输出 抢同一个点）",
    "CT2": "改了保持区却只下程序块；下系统块会按新设置初始化保持区",
    "CT3": "同一个端口两种角色；同一时刻多于一条 MBUS_MSG 激活",
    "CT4": "HSC 通道重复、引脚被两路共用、编码器轴与 HSC6/HSC7 超额度",
    "CT5": "循环周期与 IRT 轴数对不上建议值；PTO 根数顶到资源线",
    "CT6": "固件 V3.3 降级；恢复出厂会清保持区与 IP",
    "CT7": "无密码就交付；CPU/POU 密码长度越界",
    "CT8": "继电器输出做 PTO/PWM/高速脉冲；SR24 上配 PTO 轴",
    "CT9": "PID 回路号重复；回路数超型号上限",
}

# 每类冲突「细节归谁」，map 与报告尾部都会印
OWNER = {
    "CT1": "io_conflict_check.py（点被谁占了）、pto_check.py（PTO/PWM 组态）",
    "CT2": "download_init_check.py（下载后数据被清）、retain-area 口径见 version_matrix",
    "CT3": "modbus_master_check.py（时间账与库区字节）、freeport_check.py",
    "CT4": "hsc_check.py（模式与滤波）、g2_hsc_port_check.py（G2 端口）",
    "CT5": "g2_motion_res_check.py（数量）、g2_task_mech_check.py（任务机制）",
    "CT6": "firmware_update_check.py（型号 × 方式）、memcard.md（存储卡那条路）",
    "CT7": "pou_encrypt_check.py（三层密码的长度与字符）、security.md（CPU 密码）",
    "CT8": "g2_sr24.md（SR24 三条硬结论）、g2_io_capacity_check.py（继电器单列）",
    "CT9": "pid_check.py（回路组态）、g2_pid_port_check.py（G2 回路与端口）",
}

BOUNDARY = [
    "只判这一张表内部自不自洽，不读工程、不连设备、不下载、不改组态",
    "表要人从 Micro/WIN SMART 的组态界面抄——轴对象、轴组、HSC 通道、"
    "端口角色这一层都不在 `.smart` 的 zlib 明文里",
    "「资源够」不等于「能跑」：插补精度、跟随误差、机械共振、中断实际执行时间"
    "离线都看不到，这一层只回答「有没有当场就冲突的项」",
    "CT5 用的是官方建议值（1ms→≤2 根、2ms→≤4 根、4ms→≤8 根，按 50% 资源占用），"
    "不是硬上限；超了只报 WARN，因为官方极端示例在 4ms@75% 下能塞 3 IRT + 5 PTO + 8 虚轴",
    "PTO 单根占多少运动资源官方没给，只有「5 根约 35%」这一个点，"
    "所以 CT5 只在 ≥5 根时开口，不按线性折算",
    "中断程序里做了什么、占多少扫描时间，离线判不了——填了中断就只报判不了，不猜",
    "继电器触点寿命与最大开关频率只有 SR24 板载那 8 点有官方数（1 Hz），"
    "EM DR08 的触点参数本包未取到页面，只按「不得做高速脉冲」这一条判",
    "CT6 只管降级与恢复出厂两个动作；升级方式（卡 / 软件 / 端口）归 "
    "firmware_update_check.py，本工具不重复判",
    "CT7 只判长度与「有没有设」，不判强度、不判能不能被绕过",
    "退出码 2 表示判不了，不是通过——没查出问题不等于查过了",
    "永远成立的边界说明不算问题条，干净表能退 0",
]

COL_ALIAS = {
    "kind": ("kind", "类别", "类型", "对象", "对象类别"),
    "name": ("name", "名称", "对象名", "名字", "位号", "标签"),
    "fw": ("fw", "固件", "版本", "固件版本"),
    "model": ("model", "型号", "CPU型号", "模块型号", "订货号"),
    "dot": ("dot", "点类型", "输出类型", "输出点类型", "DO类型"),
    "q": ("q", "占用Q", "占用Q点", "Q点", "输出点", "占用输出"),
    "use": ("use", "用途", "功能", "输出功能", "这个点干什么"),
    "axis": ("axis", "轴类型", "轴", "轴种类"),
    "port": ("port", "端口", "通信口", "口", "接口"),
    "role": ("role", "端口角色", "角色", "通信角色"),
    "slaves": ("slaves", "从站数", "同端口从站数", "从站个数", "站数"),
    "conc": ("conc", "并发请求", "同时激活请求数", "并发数", "MBUS_MSG条数"),
    "ch": ("ch", "通道", "HSC通道", "通道号", "HSC"),
    "pin": ("pin", "引脚", "输入点", "占用I", "占用引脚"),
    "int_ms": ("int_ms", "中断周期ms", "中断周期", "中断间隔"),
    "loop": ("loop", "回路号", "PID回路", "回路"),
    "scan_ms": ("scan_ms", "循环周期ms", "扫描周期", "循环周期", "扫描周期ms"),
    "retain_kb": ("retain_kb", "保持区KB", "保持区", "保持区大小", "保持区kb"),
    "dl": ("dl", "本次下载", "下载内容", "下载"),
    "changed": ("changed", "改了", "本次改动", "改了什么"),
    "action": ("action", "计划动作", "动作", "要做什么"),
    "pwl": ("pwl", "密码层级", "密码层", "加密层级"),
    "pwlen": ("pwlen", "密码长度", "密码位数", "长度"),
    "deliver": ("deliver", "交付", "是否交付", "对外交付"),
    "note": ("note", "备注", "说明", "补充"),
}

YES = ("是", "有", "Y", "YES", "1", "TRUE", "T", "√", "勾选", "勾了",
       "已勾选", "已启用", "启用", "选中", "开启", "打开", "开", "要", "需要")
NO = ("否", "无", "N", "NO", "0", "FALSE", "F", "不", "没", "未", "×", "-",
      "没勾", "未勾选", "未启用", "清除", "未选中", "未勾", "取消", "关闭", "关",
      "不要", "不需要")

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

BIT_RE = re.compile(r"^([QI])(\d+)\.([0-7])$")
BYTE_RE = re.compile(r"^([QI])B(\d+)$")
WORD_RE = re.compile(r"^([QI])W(\d+)$")
RANGE_SEP = re.compile(r"\s*(?:[-~～—]|至)\s*")
SPLIT_RE = re.compile(r"[,;、，；/\s]+")


# ---------------------------------------------------------------- 归一化
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _up(text: str | None) -> str:
    return _s(text).upper().replace(" ", "")


def parse_num(text: str | None) -> tuple[float | None, str | None]:
    t = _s(text)
    if not t:
        return None, None
    found = NUM_RE.findall(t)
    if not found:
        return None, f"「{t}」不是数字"
    if len(found) > 1:
        # 「1 到 2」「1~2」这种区间不是一个值，取第一个会悄悄丢掉一半信息
        return None, f"「{t}」里有 {len(found)} 个数字，这一列只能放一个"
    return float(found[0]), None


def _pick_one(text: str | None, table: tuple[str, ...],
              alias: dict[str, str] | None = None) -> tuple[str | None, str | None]:
    t = _s(text)
    if not t:
        return None, None
    u = t.upper().replace(" ", "")
    for cand in table:
        if u == cand.upper().replace(" ", ""):
            return cand, None
    if alias:
        for label, names in alias.items():
            if u in (a.upper().replace(" ", "") for a in names):
                return label, None
    return None, f"「{t}」不在 {'/'.join(table)} 里"


USE_ALIAS = {
    "普通输出": ("普通", "普通输出", "开关量输出", "普通DO", "DO", "一般输出",
                 "常规输出", "普通输出点"),
    "PTO": ("PTO", "脉冲输出", "定位输出", "运动输出", "PTO输出", "脉冲"),
    "PWM": ("PWM", "脉宽调制", "调速输出", "PWM输出"),
    "高速脉冲": ("高速脉冲", "高速输出", "高速脉冲输出", "脉冲串", "高速"),
    "未用": ("未用", "空", "不用", "预留", "闲置"),
}

ROLE_ALIAS = {
    "主站": ("主站", "MASTER", "主", "MBUS_CTRL", "做主站"),
    "从站": ("从站", "SLAVE", "从", "MBUS_INIT", "做从站"),
    "自由口": ("自由口", "FREEPORT", "自由", "自由通讯", "自定义协议"),
    "未用": ("未用", "空", "不用", "预留"),
}

AXIS_ALIAS = {
    "PTO": ("PTO", "脉冲轴", "PTO轴", "脉冲输出轴"),
    "IRT": ("IRT", "PN", "PROFINET", "IRT轴", "PN轴", "等时同步"),
    "虚轴": ("虚轴", "虚拟轴", "VIRT", "虚拟"),
    "编码器": ("编码器", "编码器轴", "ENC", "本地编码器"),
}

DOT_ALIAS = {
    "晶体管": ("晶体管", "TRANSISTOR", "DC", "晶体管型", "MOS"),
    "继电器": ("继电器", "RELAY", "干触点", "继电器型"),
    "混合": ("混合", "MIXED", "兼有"),
}

DL_ALIAS = {
    "程序块": ("程序块", "程序", "PROGRAM", "只下程序", "程序块下载"),
    "系统块": ("系统块", "系统", "SYSTEM", "只下系统块"),
    "全部": ("全部", "ALL", "全下", "程序+系统块", "程序和系统块"),
    "未下载": ("未下载", "没下载", "不下", "无"),
}

CHANGED_ALIAS = {
    "保持区": ("保持区", "RETENTIVE", "保持", "掉电保持", "保持存储区"),
    "系统块": ("系统块", "SYSTEM", "系统"),
    "无": ("无", "没改", "未改", "不改"),
}

ACTION_ALIAS = {
    "升级": ("升级", "UPDATE", "UPGRADE", "升固件", "刷固件"),
    "降级": ("降级", "DOWNGRADE", "回退", "退回旧版", "降版本"),
    "恢复出厂": ("恢复出厂", "恢复出厂设置", "FACTORY", "RESET", "出厂化"),
    "无": ("无", "不动", "不升", "不操作"),
}

PWL_ALIAS = {
    "无": ("无", "没设", "不设", "无密码", "没有"),
    "CPU": ("CPU", "CPU密码", "系统块密码"),
    "项目": ("项目", "项目密码", "工程密码"),
    "POU": ("POU", "块密码", "POU密码", "子程序密码"),
    "多层": ("多层", "多级", "同时设", "几层都设"),
}

KIND_ALIAS = {
    "CPU": ("CPU", "主机", "本体", "PLC"),
    "模块": ("模块", "EM", "扩展模块", "信号板", "SB"),
    "轴": ("轴", "AXIS", "运动轴"),
    "通信口": ("通信口", "口", "端口", "PORT", "COMM"),
    "HSC": ("HSC", "高速计数器"),
    "PID": ("PID", "回路", "PID回路"),
    "中断": ("中断", "INTERRUPT", "中断程序"),
    "项目": ("项目", "工程", "PROJECT"),
}


def parse_use(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, USES, USE_ALIAS)


def parse_role(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, PORT_ROLES, ROLE_ALIAS)


def parse_axis(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, AXIS_TYPES, AXIS_ALIAS)


def parse_dot(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, DO_TYPES, DOT_ALIAS)


def parse_dl(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, DL_MODES, DL_ALIAS)


def parse_changed(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, CHANGED, CHANGED_ALIAS)


def parse_action(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, ACTIONS, ACTION_ALIAS)


def parse_pwl(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, PW_LAYERS, PWL_ALIAS)


def parse_kind(text: str | None) -> tuple[str | None, str | None]:
    return _pick_one(text, KINDS, KIND_ALIAS)


def parse_bool(text: str | None) -> bool | None:
    t = _up(text)
    if not t:
        return None
    if t in (y.upper() for y in YES):
        return True
    if t in (n.upper() for n in NO):
        return False
    return None


# ---------------------------------------------------------------- 地址
def _single(tok: str) -> tuple[str, list[int]] | None:
    """一个地址 → (区域, [位序号])。QB/QW 展开成 8/16 位。"""
    t = tok.strip().upper().replace(" ", "")
    m = BIT_RE.match(t)
    if m:
        return m.group(1), [int(m.group(2)) * 8 + int(m.group(3))]
    m = BYTE_RE.match(t)
    if m:
        b = int(m.group(2))
        return m.group(1), [b * 8 + i for i in range(8)]
    m = WORD_RE.match(t)
    if m:
        b = int(m.group(2))
        return m.group(1), [b * 16 + i for i in range(16)]
    return None


def expand_bits(text: str | None, area: str) -> tuple[set[str], list[str]]:
    """把「Q0.0,Q0.2-Q0.4,QB2」展开成 {'Q0.0','Q0.2',...}。

    返回 (位集合, 认不出的片段)。认不出的不静默丢弃——丢掉会让冲突看不见。
    """
    out: set[str] = set()
    bad: list[str] = []
    for tok in SPLIT_RE.split(_s(text)):
        tok = tok.strip()
        if not tok:
            continue
        parts = RANGE_SEP.split(tok)
        if len(parts) == 2:
            a, b = _single(parts[0]), _single(parts[1])
            if a and b and a[0] == area and b[0] == area:
                lo, hi = sorted((min(a[1]), min(b[1])))
                out.update(f"{area}{i // 8}.{i % 8}" for i in range(lo, hi + 1))
                continue
            if a and b and (a[0] != area or b[0] != area):
                bad.append(tok)
                continue
        one = _single(tok)
        if one is None:
            bad.append(tok)
            continue
        if one[0] != area:
            bad.append(tok)
            continue
        out.update(f"{area}{i // 8}.{i % 8}" for i in one[1])
    return out, bad


# ---------------------------------------------------------------- 读表
def _pick(header: list[str]) -> dict[str, int]:
    norm = [h.strip().lower().replace(" ", "") for h in header]
    pos: dict[str, int] = {}
    for key, names in COL_ALIAS.items():
        for i, h in enumerate(norm):
            if h in (n.lower().replace(" ", "") for n in names):
                pos[key] = i
                break
    return pos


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
    if "kind" not in pos:
        return [], ("表头缺「类别」列——这一列必填，取值 "
                    + " / ".join(KINDS) + "（列名见 COL_ALIAS，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r: dict = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        r["_name"] = _s(r.get("name")) or f"第 {n} 行"
        rows.append(r)
    return rows, ""


def _label(r: dict) -> str:
    return f"{r['_name']}"


def _add(findings: list, code: str, where: str, text: str,
         fix: str = "", basis: str = "", sev: str | None = None) -> None:
    findings.append({"code": code, "where": where, "text": text,
                     "fix": fix, "basis": basis,
                     "severity": sev or SEVERITY[code]})


# ---------------------------------------------------------------- 判定
def normalize(rows: list[dict]) -> tuple[list[dict], dict | None, tuple | None]:
    """只做归一化：类别、八个枚举列、八个数字列、固件。

    单独抽出来是为了让生成器（`gen_deliverables.py`）复用同一层——**一张配置表，
    两个工具读出同一个意思**。返回值是 (CT0 类的问题, CPU 那一行, 固件元组)。
    """
    findings: list[dict] = []
    cpu_row: dict | None = None
    for r in rows:
        kind, err = parse_kind(r.get("kind"))
        if err:
            _add(findings, "CT0", _label(r), f"类别{err}",
                 "类别只能填 " + " / ".join(KINDS) + "，这一列决定后面判什么",
                 "observed")
            r["_kind"] = None
            continue
        if kind is None:
            _add(findings, "CT0", _label(r), "类别是空的",
                 "每一行都要标类别，否则不知道拿哪条规则判", "observed")
            r["_kind"] = None
            continue
        r["_kind"] = kind

        for key, cname in (("use", "用途"), ("role", "端口角色"),
                           ("axis", "轴类型"), ("dot", "点类型"),
                           ("dl", "本次下载"), ("changed", "改了"),
                           ("action", "计划动作"), ("pwl", "密码层级")):
            raw = _s(r.get(key))
            if not raw:
                continue
            parser = {"use": parse_use, "role": parse_role, "axis": parse_axis,
                      "dot": parse_dot, "dl": parse_dl,
                      "changed": parse_changed, "action": parse_action,
                      "pwl": parse_pwl}[key]
            val, perr = parser(raw)
            if perr:
                _add(findings, "CT0", _label(r), f"{cname}{perr}",
                     "填表里的原词，别写自造的说法；不确定就留空",
                     "observed")
            r["_" + key] = val
        for key, cname in (("slaves", "从站数"), ("conc", "并发请求"),
                           ("ch", "通道"), ("loop", "回路号"),
                           ("pwlen", "密码长度"), ("int_ms", "中断周期ms"),
                           ("scan_ms", "循环周期ms"), ("retain_kb", "保持区KB")):
            val, perr = parse_num(r.get(key))
            if perr:
                _add(findings, "CT0", _label(r), f"{cname}{perr}",
                     "这一列只放数字，单位写在列名里", "observed")
            r["_" + key] = val

        if kind == "CPU" and cpu_row is None:
            cpu_row = r

    # ---- 固件：只认 CPU 那一行；给了但认不出要报
    fw_key = None
    if cpu_row is not None:
        raw_fw = _s(cpu_row.get("fw"))
        if raw_fw:
            fw_key = _claims.fw_tuple(raw_fw)
            if fw_key is None:
                _add(findings, "CT0", _label(cpu_row),
                     f"固件「{raw_fw}」认不出",
                     "写成 V2.4 / V3.0 / V3.1 / V3.2 / V3.3 这样", "observed")
    return findings, cpu_row, fw_key


def analyze(rows: list[dict]) -> tuple[list[dict], list[str], dict]:
    findings, cpu_row, fw_key = normalize(rows)
    blind: list[str] = []
    if cpu_row is None:
        blind.append("表里没有「类别=CPU」那一行，固件相关的判定"
                     "（CT2 保持区上限、CT6 降级、CT8 SR24）全部没做")

    # ---- CT0 型号：CPU 走 model_generation，模块走 catalog
    for r in rows:
        if r.get("_kind") not in ("CPU", "模块"):
            continue
        model = _s(r.get("model")).upper()
        if not model:
            continue
        if r["_kind"] == "CPU":
            info = _claims.resolve_model(model, fw_key) if fw_key else None
            if info is None:
                mods = _claims.models() or {}
                if model not in mods:
                    _add(findings, "CT0", _label(r),
                         f"CPU 型号「{model}」在版本矩阵里找不到",
                         "可用：" + "、".join(sorted(mods)[:8]) + " 等；"
                         "G2 V3.3 有 ST32 与 SR24 两条 profile，后缀要写全",
                         "official")
        else:
            cat = _claims.catalog(fw_key) if fw_key else None
            if cat is None:
                continue
            if model not in cat:
                cat33 = _claims.catalog("V3.3") or {}
                if model in cat33 and fw_key is not None and fw_key < (3, 3):
                    _add(findings, "CT0", _label(r),
                         f"模块「{model}」在固件 "
                         f"{_claims.fw_text(fw_key)} 的目录里没有，V3.3 起可选",
                         f"订货号 {cat33[model].get('order', '见 S5619')}；"
                         "要么升固件，要么换模块",
                         "official（catalog_g2_v32/v33.json，源 S5619）")
                else:
                    _add(findings, "CT0", _label(r),
                         f"模块「{model}」不在 G2 目录里",
                         "可用：" + "、".join(sorted(cat)) +
                         "（V2 模块不在 G2 目录，别拿老订货号往上套）",
                         "official")

    # ================================================ CT1 输出点归属
    q_owner: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        use = r.get("_use")
        if use in (None, USE_IDLE):
            continue
        if not _s(r.get("q")):
            continue
        bits, bad = expand_bits(r.get("q"), "Q")
        for b in bad:
            _add(findings, "CT0", _label(r),
                 f"输出点「{b}」认不出（这一列只收 Q 区地址）",
                 "写成 Q0.0 / Q0.0-Q0.3 / QB2 这样；I 区地址不往这一列填",
                 "observed")
        for bit in sorted(bits):
            q_owner.setdefault(bit, []).append((r["_name"], use))

    for bit in sorted(q_owner, key=lambda x: (int(x.split(".")[0][1:]),
                                              int(x.split(".")[1]))):
        owners = q_owner[bit]
        if len(owners) < 2:
            continue
        uses_here = {u for _, u in owners}
        fast = [u for u in uses_here if u in HIGH_SPEED_USES]
        names = "、".join(f"「{n}」（{u}）" for n, u in owners)
        if fast and USE_NORMAL in uses_here:
            _add(findings, "CT1", bit,
                 f"{bit} 同时被{names}占用——高速脉冲输出与普通输出抢同一个点",
                 "高速脉冲输出的点是**被硬件强制驱动**的：程序里再往这个点写 1/0 "
                 "不起作用，而且会让人以为逻辑错了。把普通输出挪到别的 Q 点，"
                 "或者换一个 PTO/PWM 通道", "observed（references/pto-check.md、"
                 "io-conflict.md 的既有口径，claims 里没有对应断言）")
        elif len(fast) >= 2:
            _add(findings, "CT1", bit,
                 f"{bit} 被{names}重复占用——两条高速脉冲抢同一个输出",
                 "PTO 与 PWM 复用同一输出，二选一；同一个点上也只能挂一条轴"
                 "或一路 PWM", "observed（references/pwm.md 的既有口径）")
        elif len(owners) >= 2 and USE_NORMAL in uses_here:
            # 普通输出重复只提示，不判死——点表里重复登记也可能只是抄重了
            _add(findings, "CT1", bit,
                 f"{bit} 被登记了两次普通输出：{names}",
                 "同一时刻一个 Q 点只能有一个逻辑归属；若是抄重了就删一行，"
                 "若是真的两处写同一个点，程序里会出现「谁最后写谁生效」",
                 "inferred", sev="WARN")

    # ================================================ CT2 保持区与系统块
    retain_limit = None
    if cpu_row is not None and fw_key is not None:
        # 按矩阵取，不按「型号是不是 SR24」硬判：型号是定位档案的一半，
        # 另一半是固件——SR24 只有 V3.3 一条档案，ST32 有 V3.1/V3.2/V3.3 三条。
        _dev, retain_limit, _ev = _limit_cell("retain_area_kb",
                                              _s(cpu_row.get("model")), fw_key)
    # 只有真的问到保持区（填了大小、或声明改了保持区）才报「ST32 判不了」——
    # 否则每一张 ST32 的表都退 2，等于把「永远成立」当盲区
    retain_asked = any(
        r.get("_retain_kb") is not None or "保持区" in (r.get("_changed") or "")
        for r in rows)
    if retain_asked and retain_limit is None and cpu_row is not None:
        model_txt = _s(cpu_row.get("model")).upper() or "这一台"
        blind.append(f"{model_txt} 的保持区上限在 `version_matrix` 里是待确认"
                     f"（那一格是 `?`，或型号 + 固件定位不到唯一一条档案），"
                     "保持区大小不判——要查跑 version_check --limit retain_area_kb")

    for r in rows:
        changed = r.get("_changed")
        dl = r.get("_dl")
        if changed is None or "保持区" not in changed:
            continue
        if dl == "程序块":
            _add(findings, "CT2", _label(r),
                 "改了保持区，但本次下载只下程序块——**保持区设置不会生效**",
                 "保持区大小与掉电保持范围属于**系统块**，改完必须把系统块一起下载。"
                 "只下程序块，CPU 里跑的还是旧设置，现场表现是「改了没反应」"
                 "或「重启后数据照样丢」", "observed（references/download-init.md）")
        elif dl == "全部":
            _add(findings, "CT2", _label(r),
                 "本次会把系统块一起下载——**保持区会按新设置重新初始化**",
                 "下系统块不是「改个设置」那么轻：保持区范围一变，落在这个范围里的"
                 "数据会被清掉。下之前先把要留的数据读出来，或者接受「开机即归零」",
                 "observed（references/download-init.md）", sev="WARN")
        kb = r.get("_retain_kb")
        if kb is not None and retain_limit is not None and kb > float(retain_limit):
            _add(findings, "CT2", _label(r),
                 f"保持区填 {kb:g} KB，超过上限 {retain_limit} KB",
                 "改小到上限以内，或者把一部分数据放到数据块初值里，"
                 "别指望掉电保持", "official（claims: spec.sr24.retain_area_kb / S5620）")

    # ================================================ CT3 通信口
    by_port: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("_kind") != "通信口":
            continue
        port = _s(r.get("port"))
        if not port:
            _add(findings, "CT0", _label(r), "通信口这一行没填端口号",
                 "填 0（CPU 集成 RS485）/ 1（CM01 信号板）/ PN", "observed")
            continue
        by_port.setdefault(port, []).append(r)

    for port in sorted(by_port):
        group = by_port[port]
        roles = {r.get("_role") for r in group if r.get("_role")}
        roles.discard("不确定")
        if len(roles) >= 2:
            detail = "、".join(f"「{r['_name']}」（{r.get('_role')}）" for r in group)
            _add(findings, "CT3", f"端口 {port}",
                 f"同一个端口填了两种角色：{detail}",
                 "一个端口在同一时刻只有一种角色。主站库（`MBUS_CTRL`/`MBUS_MSG`）"
                 "与从站库（`MBUS_INIT`/`MBUS_SLAVE`）是两套库、两段 V 区，"
                 "同一端口既主又从在库这一层就不成立；要么分端口，要么分时段切换"
                 "（切换要重新初始化，且不是无缝的）",
                 "official（references/modbus-master.md 的主从两套库）")

        conc = sum(r.get("_conc") or 0 for r in group if r.get("_role") == "主站")
        if conc > 1:
            _add(findings, "CT3", f"端口 {port}",
                 f"主站侧同一时刻要激活 {conc:g} 条 `MBUS_MSG`",
                 "官方：同一时刻只能有一个读写功能（即 `MBUS_MSG`）使能；"
                 "两条同时使能就是 **6 号错误（Modbus 正在忙于其它请求）**。"
                 "多从站必须**轮询**——用上一条的 `Done` 触发下一条的 `First`，"
                 "`First` 要给脉冲，常 ON 等于每周期发一次",
                 "official（references/modbus-master.md，官方原话「同一时刻只能有一个」）")
        slaves = max((r.get("_slaves") or 0) for r in group) if group else 0
        if slaves > 1 and conc <= 1:
            _add(findings, "CT3", f"端口 {port}",
                 f"这个端口挂 {slaves:g} 个从站，同一时刻只允许 1 条请求——必须轮询",
                 "轮询一圈的时间 = 各站事务时间之和，掉线站要把 `Timeout` 等满；"
                 "算得出来，别等现场再猜（时间账跑 modbus_master_check.py calc）",
                 "official", sev="INFO")
        if slaves > 1 and not any(r.get("_conc") is not None for r in group):
            blind.append(f"端口 {port} 挂 {slaves:g} 个从站但没填并发请求数，"
                         "轮询结构没核")

    # ================================================ CT4 HSC 与引脚
    ch_seen: dict[str, list[str]] = {}
    pin_seen: dict[str, list[str]] = {}
    for r in rows:
        if r.get("_kind") != "HSC":
            continue
        ch = r.get("_ch")
        if ch is None:
            _add(findings, "CT0", _label(r), "HSC 这一行没填通道号",
                 "填 0~7（SR24 有 8 路；具体哪几路能做正交要看型号）", "observed")
            continue
        key = f"HSC{int(ch)}"
        ch_seen.setdefault(key, []).append(r["_name"])
        pins, bad = expand_bits(r.get("pin"), "I")
        for b in bad:
            _add(findings, "CT0", _label(r),
                 f"引脚「{b}」认不出（这一列只收 I 区地址）",
                 "写成 I0.0 / I0.0-I0.3 这样", "observed")
        for p in sorted(pins):
            pin_seen.setdefault(p, []).append(key)

    for key, names in sorted(ch_seen.items()):
        if len(names) > 1:
            _add(findings, "CT4", key,
                 f"{key} 被登记了 {len(names)} 次：{'、'.join(names)}",
                 "一个 HSC 通道只能有一套组态；两处写同一路，最后下载的那套生效，"
                 "另一处的程序还在按旧模式读数",
                 "official（references/hsc-check.md 的通道独占口径）")
    for pin, keys in sorted(pin_seen.items()):
        uniq = sorted(set(keys))
        if len(uniq) > 1:
            _add(findings, "CT4", pin,
                 f"{pin} 被 {'、'.join(uniq)} 同时占用",
                 "HSC 的时钟/方向/复位输入是**独占**的：同一个输入点只能给一路 HSC 用。"
                 "先把引脚分配画出来再选通道——反过来（先选通道再找引脚）必撞",
                 "official（references/hsc-check.md 的引脚独占表）")

    enc_axes = [r for r in rows
                if r.get("_kind") == "轴" and r.get("_axis") == "编码器"]
    hsc67 = [k for k in ch_seen if k in ("HSC6", "HSC7")]
    enc_limit = _claims.value("motion.enc_axes")
    if enc_limit is not None and (enc_axes or hsc67):
        need = len(enc_axes) + len(hsc67)
        if need > int(enc_limit):
            _add(findings, "CT4", "编码器轴 / HSC6-7",
                 f"编码器轴 {len(enc_axes)} 根 + 占用的 HSC6/HSC7 "
                 f"{len(hsc67)} 路 = {need}，超过共享额度 {enc_limit}",
                 "官方：本地编码器轴最多 2 个，且与 HSC6/HSC7 **共享资源**——"
                 "启用一个 HSC6 或 HSC7 只剩 1 个编码器轴，两个都启用就没有了。"
                 "这不是三个独立额度，分别查完就认为能同时满配是错的",
                 "official（claims: motion.enc_axes / S4074）")
        elif need == int(enc_limit) and (enc_axes and hsc67):
            _add(findings, "CT4", "编码器轴 / HSC6-7",
                 f"编码器轴 {len(enc_axes)} 根 + HSC6/HSC7 {len(hsc67)} 路"
                 f"正好顶满 {enc_limit} 个共享额度",
                 "刚好卡满，没有余量：以后想再加一根编码器轴就得先关掉 HSC6/7。"
                 "方案里要给这一条留一句说明", "official", sev="INFO")

    # ================================================ CT5 周期与运动抖动
    axes = [r for r in rows if r.get("_kind") == "轴"]
    n_pto = sum(1 for r in axes if r.get("_axis") == "PTO")
    n_irt = sum(1 for r in axes if r.get("_axis") == "IRT")
    scan = None
    for r in rows:
        if r.get("_scan_ms") is not None:
            scan = r["_scan_ms"]
            break

    budget = _claims.value("motion.irt_period_budget")
    if n_irt > 0:
        if scan is None:
            blind.append(f"配了 {n_irt} 根 IRT 轴但没填循环周期，"
                         "IRT 周期与建议轴数没核")
        elif isinstance(budget, dict):
            key = f"{float(scan):.1f}"
            limit = budget.get(key)
            if limit is None:
                blind.append(f"循环周期 {scan:g} ms 不在官方的四档里"
                             f"（1/2/4 ms），IRT 建议轴数没核——"
                             "官方只给了这四档，中间值不插值")
            elif n_irt > int(limit):
                _add(findings, "CT5", "IRT 轴 / 循环周期",
                     f"{scan:g} ms 周期下配了 {n_irt} 根 IRT 轴，"
                     f"官方建议不超过 {limit} 根",
                     "官方那四档是按**运动控制资源占用 50%** 估的，前提是"
                     "「不考虑用户中断及其他通信开销」；超了不必然报错，"
                     "但扫描周期会被拉长、定位抖动变大。真要超，把周期调大或者"
                     "把轴分到两个 IRT 周期里",
                     "official（claims: motion.irt_period_budget / S4074）")

    share = _claims.value("motion.pto_share")
    if n_pto >= 5 and isinstance(share, dict):
        _add(findings, "CT5", "PTO 轴",
             f"配了 {n_pto} 根 PTO 轴，5 根就约占 "
             f"{share.get('pct_at_5')}% 运动控制资源",
             "PTO 走的是 "
             f"{share.get('sync_clock_ms')} ms 同步插补时钟；"
             "再往上加要先确认周期够用。单根占多少官方没给，别按线性折算",
             "official（claims: motion.pto_share / S4074）", sev="WARN")

    if axes and scan is None and n_irt == 0:
        blind.append("配了轴但没填循环周期，运动抖动这一维没核")

    for r in rows:
        if r.get("_kind") == "中断":
            blind.append(f"「{r['_name']}」配了中断程序——中断里做了什么、"
                         "占多少扫描时间离线看不到，对运动抖动的影响判不了")

    # ================================================ CT6 固件升级
    for r in rows:
        action = r.get("_action")
        if action in (None, "无", "不确定"):
            continue
        if action == "降级":
            if fw_key is not None and _claims.supported(
                    "fw.v33_no_downgrade", fw_key) == _claims.OK:
                _add(findings, "CT6", _label(r),
                     f"固件 {_claims.fw_text(fw_key)} 计划降级——"
                     "**V3.3 的 CPU 不能降级到 V3.2 以及任何以前的版本**",
                     "官方写死的一条：固件版本为 V3.3 的 CPU 型号不能降级。"
                     "升级前想清楚，升上去就回不来了；要保住旧版本，"
                     "先留一台不升的机器",
                     "official（claims: fw.v33_no_downgrade / S5619）")
            elif fw_key is not None and fw_key == (3, 2):
                _add(findings, "CT6", _label(r),
                     "固件 V3.2 计划降级——V3.2 不能降级到 V3.1 及任何更早版本",
                     "降级后没有回头路：官方这条注意项在包内记于 "
                     "references/g2-motion-combo.md，升级前先把旧版本留一份",
                     "observed（references/g2-motion-combo.md 记的官方注意项，"
                     "claims 里没有对应断言，所以不标 official）")
            else:
                blind.append("计划降级但固件版本没给或认不出，降级限制没核")
        elif action == "恢复出厂":
            _add(findings, "CT6", _label(r),
                 "计划恢复出厂——**保持区数据、IP 地址、系统块设置都会回到出厂值**",
                 "恢复出厂不是「清程序」：保持区、IP、系统块一起没。"
                 "动手前把 IP 与保持区里要留的数据抄下来，"
                 "并且确认现场没有别人正在连这台 PLC", "observed", sev="WARN")

    # ================================================ CT7 项目加密
    for r in rows:
        if r.get("_kind") != "项目":
            continue
        layer = r.get("_pwl")
        deliver = parse_bool(r.get("deliver"))
        length = r.get("_pwlen")

        if deliver is True and layer in (None, "无"):
            _add(findings, "CT7", _label(r),
                 "要对外交付，但没设任何密码",
                 "交付后程序、数据块、IP 设置都能被下一个人改。"
                 "三层里至少设一层：CPU 密码护住 PLC 里的程序，"
                 "POU 密码护住单个块，项目密码护住整个工程文件",
                 "observed（references/security.md 与 pou-encrypt.md 的三层划分）",
                 sev="WARN")

        if length is not None and layer in ("CPU", "POU", "多层"):
            targets = ("CPU", "POU") if layer == "多层" else (layer,)
            for t in targets:
                lo, hi = PW_LEN[t]
                if length < lo or length > hi:
                    _add(findings, "CT7", _label(r),
                         f"{t} 密码填了 {length:g} 位，"
                         f"官方要求 {lo}~{hi} 位",
                         "CPU 密码 10~63、POU 密码 10~32，上界差一倍——"
                         "「同一把密码系统块能设、块属性里不让设」就是这么来的。"
                         "四类字符（小写、大写、数字、特殊）各至少一个，缺一类"
                         "软件根本不让设",
                         "official（references/pou-encrypt.md，官方 POU 页原话）",
                         sev="ERROR")
        elif layer == "项目" and length is not None:
            blind.append(f"「{r['_name']}」设了项目密码并给了长度，"
                         "但官方那一页只写了三个步骤、没写长度与字符要求，"
                         "不拿 CPU/POU 的数字套")
        elif layer in ("CPU", "POU", "多层") and length is None:
            blind.append(f"「{r['_name']}」设了 {layer} 密码但没填长度，"
                         "长度越界没核")

    # ================================================ CT8 继电器输出
    cat = _claims.catalog(fw_key) if fw_key else None
    relay_fact = _claims.claim("hw.relay_no_highspeed")
    relay_txt = (relay_fact or {}).get("fact", "")

    for r in rows:
        use = r.get("_use")
        if use not in HIGH_SPEED_USES:
            continue
        dot = r.get("_dot")
        model = _s(r.get("model")).upper()
        # 没填点类型但填了型号，从目录里取——DR08 就是继电器
        if dot is None and model and cat and model in cat:
            t = cat[model].get("do_type")
            if t == "relay":
                dot = "继电器"
            elif t == "transistor":
                dot = "晶体管"
        if dot == "继电器":
            fact = relay_txt or "继电器输出不得用于 PTO/PWM 或高速脉冲输出。"
            if not fact.endswith(("。", "！", "；")):
                fact += "。"
            _add(findings, "CT8", _label(r),
                 f"继电器输出被用作「{use}」",
                 fact + "继电器是机械触点，拿它发脉冲的结果是**丢步**加"
                 "**触点烧蚀**。换晶体管输出的模块（EM DT08 / DT16 / QT16）"
                 "或换 CPU 型号",
                 "official（claims: hw.relay_no_highspeed / S5620）")

    if cpu_row is not None:
        model = _s(cpu_row.get("model")).upper()
        if _is_relay_cpu(model) and n_pto > 0:
            if model == "SR24" and fw_key is not None:
                _add(findings, "CT8", "CPU SR24 / PTO 轴",
                     f"SR24 上配了 {n_pto} 根 PTO 轴——**SR24 的板载输出全是继电器，"
                     "PTO 轴为 0**",
                     "这是从 S5620 的板载输出推的（8 点继电器、最大开关频率 1 Hz，"
                     "做不了脉冲输出），不是官方明写的「PTO 轴 0 根」。"
                     "要 PTO 就换 ST32，或者把定位交给外部驱动器走通信",
                     "inferred（claims: spec.sr24.pto_axes，源头 S5620 的板载输出表）")
            else:
                # 以前这条只认 SR24，于是 SR20/SR40/CR40 上配 PTO 轴一个字都不报——
                # 继电器做不了脉冲跟是哪一代、哪个点数无关，只看型号前缀。
                _add(findings, "CT8", f"CPU {model} / PTO 轴",
                     f"{model} 上配了 {n_pto} 根 PTO 轴——**{model} 的板载输出是继电器，"
                     "做不了脉冲输出**",
                     "官方 PTO / PWM 那两页只承认晶体管输出（ST）能做脉冲，SR / CR 不行；"
                     "注意官方 PWM 页的通道表把 SR 型号也列了进去，两页冲突，本包按"
                     "「必须晶体管输出」判并记盲区。要 PTO 就换 ST 型号，"
                     "或者把定位交给外部驱动器走通信",
                     "official（references/pto-check.md：只有晶体管输出（ST）能做脉冲）")

    # ================================================ CT9 PID 回路
    loop_seen: dict[int, list[str]] = {}
    for r in rows:
        if r.get("_kind") != "PID":
            continue
        lp = r.get("_loop")
        if lp is None:
            _add(findings, "CT0", _label(r), "PID 这一行没填回路号",
                 "填 0 起的回路号（V2.8 及以上是 0~15，更早只有 0~7；"
                 "上限按这一台的型号 + 固件取矩阵 `pid_loops` 那一格）", "observed")
            continue
        loop_seen.setdefault(int(lp), []).append(r["_name"])

    for lp in sorted(loop_seen):
        if len(loop_seen[lp]) > 1:
            _add(findings, "CT9", f"回路 {lp}",
                 f"回路号 {lp} 被登记了 {len(loop_seen[lp])} 次："
                 f"{'、'.join(loop_seen[lp])}",
                 "一个回路号对应一套参数与一块 SMB 区，两处写同一个回路号会互相"
                 "踩参数；要两个独立回路就分两个号",
                 "official（references/pid-check.md 的回路分配表）")

    pid_limit = None
    if cpu_row is not None and fw_key is not None:
        # 以前这里只在「型号是 SR24」时判，于是 ST32 配 17 个回路退 0（干净），
        # 同一张表换个型号就报——而官方（S5486）说 G2 就是 16 路。
        # 现在按矩阵取那一格：SR24 走 S5620、G2 走 S5486、V2 按 V2.8 门槛。
        _dev, pid_limit, _ev = _limit_cell("pid_loops",
                                           _s(cpu_row.get("model")), fw_key)
    if pid_limit is not None and len(loop_seen) > int(pid_limit):
        model_txt = (_s(cpu_row.get("model")).upper() if cpu_row else "") or "这台"
        _add(findings, "CT9", "PID 回路",
             f"用了 {len(loop_seen)} 个回路，{model_txt} 上限 {pid_limit} 路",
             "超出的回路在组态界面里就分配不到，先减回路或换型号",
             "official（version_matrix: pid_loops）")
    elif loop_seen and pid_limit is None:
        blind.append("PID 回路数上限判不了（型号 + 固件定位不到 `version_matrix` 的 "
                     "`pid_loops` 那一格，或那一格是 `?`）——"
                     "V2.8 前后是 8 / 16 两档，别按 16 一概而论")

    summary = {
        "rows": len(rows),
        "cpu": _s(cpu_row.get("model")).upper() if cpu_row else "",
        "fw": _claims.fw_text(fw_key) if fw_key else "",
        "axes": {"PTO": n_pto, "IRT": n_irt,
                 "虚轴": sum(1 for r in axes if r.get("_axis") == "虚轴"),
                 "编码器": len(enc_axes)},
        "ports": len(by_port),
        "hsc": len(ch_seen),
        "loops": len(loop_seen),
    }
    return findings, blind, summary


# ---------------------------------------------------------------- 输出
def render(findings: list[dict], blind: list[str], summary: dict) -> str:
    out: list[str] = []
    out.append(f"核对 {summary['rows']} 行；CPU {summary['cpu'] or '没给'} / "
               f"固件 {summary['fw'] or '没给'}；"
               f"轴 PTO {summary['axes']['PTO']} + IRT {summary['axes']['IRT']} + "
               f"虚轴 {summary['axes']['虚轴']} + 编码器 {summary['axes']['编码器']}；"
               f"通信口 {summary['ports']} 个 / HSC {summary['hsc']} 路 / "
               f"PID {summary['loops']} 个回路")
    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    out.append(f"冲突 {len(findings)} 条（ERROR {counts['ERROR']} / "
               f"WARN {counts['WARN']} / INFO {counts['INFO']}），"
               f"判不了 {len(blind)} 处")
    out.append("")

    if findings:
        out.append("冲突：")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                                 x["code"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['where']}：{f['text']}")
            if f.get("fix"):
                for i, line in enumerate(_wrap(f["fix"], 64)):
                    out.append(("        → " if i == 0 else "          ") + line)
            if f.get("basis"):
                out.append(f"        依据：{f['basis']}")
            out.append("")

    if blind:
        out.append("盲区（不是通过，是判不了）：")
        for b in blind:
            for i, line in enumerate(_wrap(b, 72)):
                out.append(("  · " if i == 0 else "    ") + line)
        out.append("")

    if not findings and not blind:
        out.append("这张表里的九类冲突一处都没有：点位不撞、保持区与下载方式对得上、"
                   "端口只有一种角色、HSC 引脚不抢、周期够、不降级、密码长度合法、"
                   "继电器没做脉冲、回路号不重。")
        out.append("")

    out.append("细节归谁：")
    for code in CHECK_CODES:
        if code in OWNER and any(f["code"] == code for f in findings):
            out.append(f"  {code} → {OWNER[code]}")
    out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        for i, line in enumerate(_wrap(b, 72)):
            out.append(("  · " if i == 0 else "    ") + line)
    return "\n".join(out)


BREAK_AFTER = "，。；、：）」』】》!?！？,;:)/ "
# 不能出现在行首的字符：句读与右括号。折行时宁可多占一格也要带上
NO_LINE_START = "。，、；：）」』】》!?！？%…"


def _wrap(text: str, width: int) -> list[str]:
    """按显示宽度折行（中文按两格），优先在标点处断，不在句子中间硬切。"""
    lines: list[str] = []
    rest = text
    while rest:
        w = 0
        cut = 0
        for i, ch in enumerate(rest):
            cw = 2 if ord(ch) > 0x2E7F else 1
            if w + cw > width:
                break
            w += cw
            cut = i + 1
        if cut == 0:
            cut = 1
        if cut < len(rest):
            best = -1
            for i in range(cut - 1, max(-1, cut - 13), -1):
                if rest[i] in BREAK_AFTER:
                    best = i + 1
                    break
            if best > 0:
                cut = best
        # 别让行首出现句读：宽度算出来正好卡在「。」前时，把它带到本行
        if cut < len(rest) and rest[cut] in NO_LINE_START:
            cut += 1
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:]
    return lines or [""]


def _map_text() -> str:
    L: list[str] = []
    L.append("一套配置的跨类冲突核对（CT0–CT9）")
    L.append("=" * 52)
    L.append("")
    L.append("一句话定位：")
    L.append("  包内工具按「一类资源」分家，用户手上只有一台机器。")
    L.append("  每一样都够、凑在一起跑不起来的那几处，就是这个工具要抓的。")
    L.append("")
    L.append("十类码：CT0 认不出，CT1–CT9 九类冲突")
    L.append("（方案 §5.1 给了 C1–C8 八条，本包补了 CT9 PID 回路）")
    L.append("")
    for code, consequence in (
        ("CT0", "表本身不成立，后面的判定全废"),
        ("CT1", "输出被强制驱动，逻辑全乱"),
        ("CT2", "改完发现数据被清"),
        ("CT3", "通信假死、6 号错误"),
        ("CT4", "高速计数丢失"),
        ("CT5", "定位精度不稳"),
        ("CT6", "现场升级变砖"),
        ("CT7", "交付后被改"),
        ("CT8", "触点寿命骤降、丢步"),
        ("CT9", "回路互相踩参数"),
    ):
        L.append(f"  {code}  {_CODE_DESC[code]}")
        L.append(f"       → {consequence}")
    L.append("")
    L.append("每条冲突的细节归谁（本工具只做拼接，不重复判）")
    L.append("")
    for code in CHECK_CODES:
        if code in OWNER:
            L.append(f"  {code}  {OWNER[code]}")
    L.append("")
    L.append("数字从哪来（claims.jsonl，不在本文件抄第二遍）")
    L.append("")
    rows = [
        ("hw.relay_no_highspeed", "CT8", "继电器不得做 PTO/PWM/高速脉冲"),
        ("spec.sr24.pto_axes", "CT8", "SR24 的 PTO 轴为 0（inferred）"),
        ("fw.v33_no_downgrade", "CT6", "V3.3 不可降级"),
        ("motion.enc_axes", "CT4", "编码器轴与 HSC6/HSC7 共享 2 个"),
        ("motion.irt_period_budget", "CT5", "各周期建议 IRT 轴数"),
        ("motion.pto_share", "CT5", "5 根 PTO 约占 35%"),
        ("spec.sr24.retain_area_kb", "CT2", "SR24 保持区上限 40 KB"),
        ("spec.sr24.pid_loops", "CT9", "SR24 PID 回路 16 路"),
    ]
    for cid, code, what in rows:
        rec = _claims.claim(cid)
        ev = (rec or {}).get("evidence", "缺")
        L.append(f"  {code:5}{_pad(cid, 26)}{_pad(ev, 10)}{what}")
    L.append("")
    L.append("怎么填表")
    L.append("")
    L.append("  只有「类别」必填，其余**按类填、用到才填**。填了就会被判，")
    L.append("  填错比不填更糟。")
    L.append("")
    L.append("  CPU    固件、型号、保持区KB、本次下载、改了、计划动作")
    L.append("  模块   型号、点类型、占用Q、用途")
    L.append("  轴     轴类型、占用Q（PTO 轴才填）、用途")
    L.append("  通信口 端口、端口角色、从站数、并发请求")
    L.append("  HSC    通道、引脚")
    L.append("  中断   中断周期ms（只用来提示盲区）")
    L.append("  PID    回路号")
    L.append("  项目   密码层级、密码长度、交付")
    L.append("")
    L.append("  循环周期ms 与 保持区KB 落在哪一行都行，取第一条有值的。")
    L.append("")
    L.append("地址写法：Q0.0 / Q0.0-Q0.3 / QB2 / Q0.0,Q0.1；I 区同理。")
    L.append("")
    L.append("退出码：0 干净 / 1 有 ERROR 或 WARN / 2 有盲区（**不是通过**）/")
    L.append("        3 输入错 / 4 内部错误。")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


def _pad(text: str, width: int, right: bool = False) -> str:
    """按显示宽度补空格（中文两格）。"""
    w = sum(2 if ord(ch) > 0x2E7F else 1 for ch in text)
    pad = " " * max(0, width - w)
    return pad + text if right else text + pad


def _demo_rows() -> list[dict]:
    """样本：故意把九类冲突都踩一遍，用来给人看表的形状。"""
    return [
        {"kind": "CPU", "name": "CPU1", "fw": "V3.3", "model": "SR24",
         "retain_kb": "48", "dl": "程序块", "changed": "保持区",
         "action": "降级", "scan_ms": "1"},
        {"kind": "模块", "name": "EM1", "model": "DR08", "dot": "继电器",
         "q": "Q0.0", "use": "PTO"},
        {"kind": "模块", "name": "EM2", "model": "DT16",
         "q": "Q0.0-Q0.1", "use": "普通输出"},
        {"kind": "轴", "name": "X轴", "axis": "PTO", "q": "Q0.0,Q0.1",
         "use": "PTO"},
        {"kind": "轴", "name": "Y轴", "axis": "IRT"},
        {"kind": "轴", "name": "Z轴", "axis": "IRT"},
        {"kind": "轴", "name": "W轴", "axis": "IRT"},
        {"kind": "轴", "name": "编码器1", "axis": "编码器"},
        {"kind": "轴", "name": "编码器2", "axis": "编码器"},
        {"kind": "通信口", "name": "端口0", "port": "0", "role": "主站",
         "slaves": "8", "conc": "2"},
        {"kind": "通信口", "name": "端口0从站", "port": "0", "role": "从站"},
        {"kind": "HSC", "name": "HSC0", "ch": "0", "pin": "I0.0,I0.1"},
        {"kind": "HSC", "name": "HSC1", "ch": "1", "pin": "I0.1"},
        {"kind": "HSC", "name": "HSC6", "ch": "6", "pin": "I0.6"},
        {"kind": "中断", "name": "定时中断0", "int_ms": "1"},
        {"kind": "PID", "name": "回路0", "loop": "0"},
        {"kind": "PID", "name": "回路0备份", "loop": "0"},
        {"kind": "项目", "name": "交付包", "pwl": "POU", "pwlen": "33",
         "deliver": "是"},
        {"kind": "伺服", "name": "错填的一行"},
    ]


DEMO_COLS = ("kind", "name", "fw", "model", "dot", "q", "use", "axis",
             "port", "role", "slaves", "conc", "ch", "pin", "int_ms",
             "loop", "scan_ms", "retain_kb", "dl", "changed", "action",
             "pwl", "pwlen", "deliver", "note")


def _demo_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([COL_ALIAS[k][1] for k in DEMO_COLS])
    for r in _demo_rows():
        w.writerow([r.get(k, "") for k in DEMO_COLS])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="一套配置的跨类冲突核对（离线只读）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="九类冲突、各自的细节归谁、数字从哪来、怎么填表")
    sub.add_parser("demo", help="输出十九行样本 CSV（故意踩满十类冲突）")

    p_chk = sub.add_parser("check", help="核对一张配置表")
    p_chk.add_argument("csv", help="CSV 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON")
    p_chk.add_argument("--map", action="store_true", dest="with_map",
                       help="附上 map 说明")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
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

    findings, blind, summary = analyze(rows)
    if a.json:
        print(json.dumps({
            "summary": summary,
            "findings": findings,
            "blind": blind,
            "boundary": BOUNDARY,
            "codes": {c: SEVERITY[c] for c in CHECK_CODES},
        }, ensure_ascii=False, indent=2))
    else:
        if a.with_map:
            print(_map_text())
            print()
        print(render(findings, blind, summary))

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
        _input_like = (OSError, UnicodeError, KeyError, IndexError, ValueError)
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
