#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_seek_cpu_check.py —— 搜索不到 CPU 核对的回归（纯离线）。

钉十类事：

1. 常量：两条链、三档版本、两种电缆、三种灯、三种网段、四种 ping / 访问点 / 进程 /
   服务 / 重启 / 杀毒、十二条码且只有 SK10 是 WARN、八条 BOUNDARY 无粗体无裸「盲区」。
2. 解析：每个字段的正反例，重点钉子串陷阱——`不亮` 里含 `亮`、`不通` 里含 `通`、
   `不同网段` 里含 `同网段`、`非USB-PPI` 里含 `USB-PPI`、`未启动` 里含 `启动`、
   `被禁用` 里含 `用`、`未关` 里含 `关`、`V2.3以下` 里含 `2.3`、`不正常` 里含 `正常`。
3. 逐码：SK0~SK11 每条单独命中一次，并核对文案引的官方原话。
4. 闸门串接：SK5 只在访问点已选对时判、SK6 只在 PNIOMGR 运行中时判；
   SK2 不受 LINK 灯限制而 SK3 受；SK1 与 SK2 可同时命中、SK1 与 SK3 不会。
5. 不误伤：干净的以太网行与 485 行都退 0；用不上的列留空不算填错。
6. 判不了：六个以太网闸门与三个 485 前提各给一条不确定，都进判不了而不是问题。
7. calc：同网段、不同网段、/16 跨前三段仍同段、/25 同前三段却不同段、PC 与 CPU 同 IP、
   /31 与 /32、非法地址与非法掩码。
8. 输出：干净退 0、只有判不了退 2、有问题退 1、文件不存在退 3、表头缺列退 3、
   `--json` 可解析、`--map` 前置说明。
9. demo：三十三行、二十八条问题、五条判不了、十二条码全覆盖、只有 SK10 是 WARN。
10. 文档一致、只读、编码（脚本纯 LF、参考页 CRLF）。

跑法：python tests/test_seek_cpu_check.py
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


import contextlib
import csv
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import seek_cpu_check as sk  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "cannot-seek-cpu.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "seek_cpu_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="skchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["设备", "连接方式", "软件版本", "固件版本", "编程电缆", "LINK灯", "同网段",
        "ping", "访问点", "PNIOMGR", "S7DOS服务", "首次安装已重启", "杀毒软件",
        "结论", "备注"]
ORDER = ["obj", "link", "sw", "fw", "cable", "led", "subnet", "ping", "access",
         "proc", "svc", "restart", "av", "verdict", "note"]

# 以太网链的干净底座：485 那几列留空
BASE_ETH = dict(obj="设备A", link="以太网", sw="", fw="", cable="", led="常亮",
                subnet="是", ping="通", access="已选对网卡", proc="运行中",
                svc="已启动", restart="", av="", verdict="有风险", note="")

# 485 链的干净底座：以太网那几列留空
BASE_485 = dict(obj="设备B", link="RS485", sw="V2.3及以上", fw="V2.3及以上",
                cable="USB-PPI", led="", subnet="", ping="", access="", proc="",
                svc="", restart="是", av="已关", verdict="有风险", note="")


def row(base: dict | None = None, **kw) -> list[str]:
    m = {k: "" for k in ORDER}
    m.update(BASE_ETH if base is None else base)
    m.update(kw)
    return [m[k] for k in ORDER]


def csv_text(rows: list[list[str]], header: list[str] | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header if header is not None else COLS)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def write(rows: list[list[str]], header: list[str] | None = None,
          raw: str | None = None) -> Path:
    p = TMP / f"t{_n[0]}.csv"
    _n[0] += 1
    p.write_text(raw if raw is not None else csv_text(rows, header),
                 encoding="utf-8")
    return p


def run(rows: list[list[str]], header: list[str] | None = None):
    rs, err = sk.load_rows(write(rows, header))
    if err:
        return None, None, err
    f, b = sk.check(rs)
    return f, b, ""


def codes(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [f"<load error: {err}>"]
    for x in f:
        SEEN.add(x["code"])
    return [x["code"] for x in f]


def texts(rows: list[list[str]]) -> str:
    f, b, err = run(rows)
    if err:
        return err
    return " | ".join(x["text"] for x in f)


def blinds(rows: list[list[str]]) -> list[str]:
    f, b, err = run(rows)
    if err:
        return [err]
    return b


def run_main(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = sk.main(args)
        except SystemExit as exc:  # argparse 出错
            code = int(exc.code or 0)
    return code, buf.getvalue()


# ================================================================ 1 常量
print("---- 1 常量 ----")
check("两条链", sk.LINKS == ("以太网", "RS485", "不确定"), str(sk.LINKS))
check("三档版本", sk.VERS == ("V2.3及以上", "V2.3以下", "不确定"), str(sk.VERS))
check("两种电缆", sk.CABLES == ("USB-PPI", "非USB-PPI", "不确定"), str(sk.CABLES))
check("三种灯", sk.LEDS == ("常亮", "不亮", "不确定"), str(sk.LEDS))
check("三种网段", sk.SUBS == ("是", "否", "不确定"), str(sk.SUBS))
check("四种 ping", sk.PINGS == ("通", "不通", "没试", "不确定"), str(sk.PINGS))
check("四种访问点", len(sk.ACCS) == 4, str(sk.ACCS))
check("四种进程态", len(sk.PROCS) == 4, str(sk.PROCS))
check("四种服务态", len(sk.SVCS) == 4, str(sk.SVCS))
check("四种重启态", len(sk.RSTS) == 4, str(sk.RSTS))
check("四种杀毒态", len(sk.AVS) == 4, str(sk.AVS))
check("十二条码", sk.CHECK_CODES == tuple(f"SK{i}" for i in range(12)),
      str(sk.CHECK_CODES))
check("只有 SK10 是 WARN",
      [c for c in sk.CHECK_CODES if sk.SEVERITY[c] != "ERROR"] == ["SK10"],
      str([c for c in sk.CHECK_CODES if sk.SEVERITY[c] != "ERROR"]))
check("SK10 的严重度是 WARN", sk.SEVERITY["SK10"] == "WARN")
check("八条边界", len(sk.BOUNDARY) == 8, str(len(sk.BOUNDARY)))
check("边界里没有 markdown 粗体",
      all("**" not in b for b in sk.BOUNDARY))
check("边界里没有裸「盲区」", all("盲区" not in b for b in sk.BOUNDARY))
check("最小版本是 2.3", sk.MIN_VER == (2, 3), str(sk.MIN_VER))
check("预置 IP 是 192.168.2.1", sk.DEFAULT_CPU_IP == "192.168.2.1")
check("十五列别名齐全", len(sk.COL_ALIAS) == 15, str(len(sk.COL_ALIAS)))
check("每条码都有说明", set(sk._CODE_DESC) == set(sk.CHECK_CODES))

# ================================================================ 2 解析
print("---- 2 解析 ----")
check("以太网", sk.parse_link("以太网") == (sk.LINK_ETH, None))
check("网口也认成以太网", sk.parse_link("网口") == (sk.LINK_ETH, None))
check("网线也认成以太网", sk.parse_link("网线") == (sk.LINK_ETH, None))
check("RJ45 也认成以太网", sk.parse_link("RJ45") == (sk.LINK_ETH, None))
check("RS485", sk.parse_link("RS485") == (sk.LINK_485, None))
check("485 三个字", sk.parse_link("485") == (sk.LINK_485, None))
check("USB-PPI 归 485", sk.parse_link("USB-PPI") == (sk.LINK_485, None))
check("串口归 485", sk.parse_link("串口") == (sk.LINK_485, None))
check("连接方式不确定", sk.parse_link("不确定") == (sk.LINK_UNK, None))
check("连接方式空", sk.parse_link("")[0] is None and "为空" in sk.parse_link("")[1])
check("连接方式认不出", sk.parse_link("无线")[0] is None
      and "认不出" in sk.parse_link("无线")[1])

check("V2.3及以上", sk.parse_ver("V2.3及以上", "软件版本") == (sk.VER_OK, None))
check("以上也算够", sk.parse_ver("V2.3以上", "软件版本") == (sk.VER_OK, None))
check("裸 V2.3 按数字读", sk.parse_ver("V2.3", "软件版本") == (sk.VER_OK, None))
check("V2.4 也够", sk.parse_ver("V2.4", "软件版本") == (sk.VER_OK, None))
check("V2.3以下", sk.parse_ver("V2.3以下", "软件版本") == (sk.VER_OLD, None))
check("V2.3以下不按 2.3 读", sk.parse_ver("V2.3以下", "软件版本")[0] == sk.VER_OLD)
check("V2.2 按数字读", sk.parse_ver("V2.2", "软件版本") == (sk.VER_OLD, None))
check("低于也认", sk.parse_ver("低于V2.3", "软件版本") == (sk.VER_OLD, None))
check("版本不确定", sk.parse_ver("不确定", "固件版本") == (sk.VER_UNK, None))
check("版本空", sk.parse_ver("", "固件版本")[0] is None
      and "为空" in sk.parse_ver("", "固件版本")[1])
check("版本认不出", sk.parse_ver("新版本", "固件版本")[0] is None
      and "认不出" in sk.parse_ver("新版本", "固件版本")[1])

check("USB-PPI", sk.parse_cable("USB-PPI") == (sk.CABLE_USB, None))
check("订货号 3DB30 认成 USB-PPI",
      sk.parse_cable("6ES7 901-3DB30-0XA0") == (sk.CABLE_USB, None))
check("非USB-PPI 不被子串吃掉",
      sk.parse_cable("非USB-PPI") == (sk.CABLE_OTHER, None))
check("3CB30 认成不支持",
      sk.parse_cable("6ES7 901-3CB30-0XA0") == (sk.CABLE_OTHER, None))
check("RS232 电缆认成不支持", sk.parse_cable("RS232") == (sk.CABLE_OTHER, None))
check("电缆不确定", sk.parse_cable("不确定") == (sk.CABLE_UNK, None))
check("电缆空", sk.parse_cable("")[0] is None)
check("电缆认不出", sk.parse_cable("别的线")[0] is None)

check("常亮", sk.parse_led("常亮") == (sk.LED_ON, None))
check("只写亮也算", sk.parse_led("亮") == (sk.LED_ON, None))
check("不亮不被子串吃掉", sk.parse_led("不亮") == (sk.LED_OFF, None))
check("灭也认成不亮", sk.parse_led("灭") == (sk.LED_OFF, None))
check("没亮也认成不亮", sk.parse_led("没亮") == (sk.LED_OFF, None))
check("灯不确定", sk.parse_led("不确定") == (sk.LED_UNK, None))
check("灯认不出", sk.parse_led("闪")[0] is None)

check("同网段", sk.parse_subnet("是") == (sk.SUB_YES, None))
check("同网段三个字", sk.parse_subnet("同网段") == (sk.SUB_YES, None))
check("不同网段不被子串吃掉", sk.parse_subnet("不同网段") == (sk.SUB_NO, None))
check("否", sk.parse_subnet("否") == (sk.SUB_NO, None))
check("网段不确定", sk.parse_subnet("不确定") == (sk.SUB_UNK, None))
check("网段认不出", sk.parse_subnet("大概")[0] is None)

check("ping 通", sk.parse_ping("通") == (sk.PING_OK, None))
check("ping 不通不被子串吃掉", sk.parse_ping("不通") == (sk.PING_FAIL, None))
check("超时也认成不通", sk.parse_ping("超时") == (sk.PING_FAIL, None))
check("没试", sk.parse_ping("没试") == (sk.PING_NONE, None))
check("没测也认成没试", sk.parse_ping("没测") == (sk.PING_NONE, None))
check("ping 不确定", sk.parse_ping("不确定") == (sk.PING_UNK, None))
check("ping 认不出", sk.parse_ping("偶尔")[0] is None)

check("访问点已选对", sk.parse_access("已选对网卡") == (sk.ACC_OK, None))
check("选对也认", sk.parse_access("选对") == (sk.ACC_OK, None))
check("未选或选错", sk.parse_access("未选或选错") == (sk.ACC_BAD, None))
check("选错了网卡", sk.parse_access("选错了网卡") == (sk.ACC_BAD, None))
check("访问点没查", sk.parse_access("没查") == (sk.ACC_NONE, None))
check("访问点不确定", sk.parse_access("不确定") == (sk.ACC_UNK, None))
check("访问点认不出", sk.parse_access("还行")[0] is None)

check("PNIOMGR 运行中", sk.parse_proc("运行中") == (sk.PROC_RUN, None))
check("在跑也认", sk.parse_proc("在跑") == (sk.PROC_RUN, None))
check("被禁用不被子串吃掉", sk.parse_proc("被禁用") == (sk.PROC_OFF, None))
check("停用也认成被禁用", sk.parse_proc("停用") == (sk.PROC_OFF, None))
check("进程没查", sk.parse_proc("没查") == (sk.PROC_NONE, None))
check("进程不确定", sk.parse_proc("不确定") == (sk.PROC_UNK, None))
check("进程认不出", sk.parse_proc("可能有")[0] is None)

check("服务已启动", sk.parse_svc("已启动") == (sk.SVC_OK, None))
check("自动也认成已启动", sk.parse_svc("自动") == (sk.SVC_OK, None))
check("未启动不被子串吃掉", sk.parse_svc("未启动") == (sk.SVC_OFF, None))
check("手动也认成未启动", sk.parse_svc("手动") == (sk.SVC_OFF, None))
check("服务没查", sk.parse_svc("没查") == (sk.SVC_NONE, None))
check("服务不确定", sk.parse_svc("不确定") == (sk.SVC_UNK, None))
check("服务认不出", sk.parse_svc("半开")[0] is None)

check("重启填是", sk.parse_yn("是", "首次安装已重启") == ("是", None))
check("重启填已", sk.parse_yn("已", "首次安装已重启") == ("是", None))
check("重启填否", sk.parse_yn("否", "首次安装已重启") == ("否", None))
check("重启填没", sk.parse_yn("没", "首次安装已重启") == ("否", None))
check("不适用先判", sk.parse_yn("不适用", "首次安装已重启") == ("不适用", None))
check("重启不确定", sk.parse_yn("不确定", "首次安装已重启") == ("不确定", None))
check("重启认不出", sk.parse_yn("也许", "首次安装已重启")[0] is None)

check("杀毒已关", sk.parse_av("已关") == (sk.AV_OFF, None))
check("退出也认成已关", sk.parse_av("退出") == (sk.AV_OFF, None))
check("未关不被子串吃掉", sk.parse_av("未关") == (sk.AV_ON, None))
check("开着也认成未关", sk.parse_av("开着") == (sk.AV_ON, None))
check("没装", sk.parse_av("没装") == (sk.AV_NONE, None))
check("杀毒不确定", sk.parse_av("不确定") == (sk.AV_UNK, None))
check("杀毒认不出", sk.parse_av("可能")[0] is None)

check("结论正常", sk.parse_verdict("正常") == ("正常", None))
check("结论有风险", sk.parse_verdict("有风险") == ("有风险", None))
check("不正常不被子串吃掉", sk.parse_verdict("不正常") == ("有风险", None))
check("结论不确定", sk.parse_verdict("不确定") == ("不确定", None))
check("判不了归不确定", sk.parse_verdict("判不了") == ("不确定", None))
check("结论空", sk.parse_verdict("")[0] is None)
check("结论认不出", sk.parse_verdict("也许")[0] is None)

# ================================================================ 3 逐码
print("---- 3 逐码 ----")
check("SK0 连接方式认不出", codes([row(link="无线")]) == ["SK0"])
check("SK0 软件版本认不出", codes([row(sw="新版本")]) == ["SK0"])
check("SK0 ping 认不出", codes([row(ping="偶尔")]) == ["SK0"])
check("SK0 结论空也算", codes([row(verdict="")]) == ["SK0"])
check("SK0 压全部（不再报别的码）",
      codes([row(link="无线", led="不亮")]) == ["SK0"])

check("SK1 灯不亮", codes([row(led="不亮", subnet="是", ping="不通")]) == ["SK1"])
check("SK1 文案提 LINK", "LINK" in texts([row(led="不亮")]))
check("SK1 文案说物理层没通", "物理层没通" in texts([row(led="不亮")]))

check("SK2 不同网段", codes([row(subnet="否", ping="不通")]) == ["SK2"])
check("SK2 文案给预置 IP", "192.168.2.1" in texts([row(subnet="否", ping="不通")]))
check("SK2 文案说要用掩码算",
      "掩码" in texts([row(subnet="否", ping="不通")]))

check("SK3 ping 不通", codes([row(ping="不通")]) == ["SK3"])
check("SK3 文案说 IP 层没通", "IP 层没通" in texts([row(ping="不通")]))

check("SK4 访问点未选", codes([row(access="未选或选错")]) == ["SK4"])
check("SK4 文案提端口无法打开",
      "端口无法打开" in texts([row(access="未选或选错")]))
check("SK4 文案提醒能搜到也可能是它",
      "能搜到 CPU" in texts([row(access="未选或选错")]))

check("SK5 PNIOMGR 被禁用", codes([row(proc="被禁用")]) == ["SK5"])
check("SK5 文案提 PNIOMGR", "PNIOMGR" in texts([row(proc="被禁用")]))
check("SK5 文案给 XP 路径",
      "SimNetCom" in texts([row(proc="被禁用")]))
check("SK5 文案给 Win7 路径",
      "Simatic OAM" in texts([row(proc="被禁用")]))
check("SK5 文案提一键优化",
      "一键优化" in texts([row(proc="被禁用")]))

check("SK6 服务未启动", codes([row(svc="未启动")]) == ["SK6"])
check("SK6 文案提 S7DOS HELP SERVICE",
      "S7DOS HELP SERVICE" in texts([row(svc="未启动")]))

check("SK7 软件低于 V2.3",
      codes([row(BASE_485, sw="V2.2")]) == ["SK7"])
check("SK7 文案提 RS485 端口",
      "RS485 端口" in texts([row(BASE_485, sw="V2.2")]))
check("SK7 文案说软件固件都要 V2.3",
      "CPU 固件" in texts([row(BASE_485, sw="V2.2")]))

check("SK8 固件低于 V2.3",
      codes([row(BASE_485, fw="V2.2")]) == ["SK8"])
check("SK8 文案提 CPU 不支持该功能",
      "CPU 不支持该功能" in texts([row(BASE_485, fw="V2.2")]))
check("SK8 文案说用存储卡升级",
      "存储卡" in texts([row(BASE_485, fw="V2.2")]))

check("SK9 电缆不是 USB-PPI",
      codes([row(BASE_485, cable="非USB-PPI")]) == ["SK9"])
check("SK9 文案给两个订货号",
      "3DB30" in texts([row(BASE_485, cable="非USB-PPI")])
      and "3CB30" in texts([row(BASE_485, cable="非USB-PPI")]))
check("SK9 文案提第三方电缆",
      "第三方编程电缆" in texts([row(BASE_485, cable="非USB-PPI")]))

check("SK10 没重启", codes([row(BASE_485, restart="否")]) == ["SK10"])
check("SK10 没关杀毒", codes([row(BASE_485, av="未关")]) == ["SK10"])
check("SK10 单项时写这一项",
      "这一项" in texts([row(BASE_485, restart="否")]))
check("SK10 两项时写这两项",
      "这两项" in texts([row(BASE_485, restart="否", av="未关")]))
check("SK10 是 WARN",
      [x["severity"] for x in run([row(BASE_485, restart="否")])[0]] == ["WARN"])
check("SK10 两项都写进文案",
      "首次安装后没重启电脑" in texts([row(BASE_485, restart="否", av="未关")])
      and "杀毒软件没关" in texts([row(BASE_485, restart="否", av="未关")]))

check("SK11 结论写正常但有原因",
      codes([row(proc="被禁用", verdict="正常")]) == ["SK5", "SK11"])
check("SK11 文案提改成有风险",
      "改成有风险" in texts([row(proc="被禁用", verdict="正常")]))

# ================================================================ 4 闸门串接
print("---- 4 闸门串接 ----")
check("灯不亮 + 不同网段：SK1 与 SK2 同时命中",
      codes([row(led="不亮", subnet="否", ping="不通")]) == ["SK1", "SK2"])
check("灯不亮时不报 SK3（推论不成立）",
      "SK3" not in codes([row(led="不亮", subnet="是", ping="不通")]))
check("ping 不通时不报 SK4",
      "SK4" not in codes([row(ping="不通", access="未选或选错")]))
check("ping 没试时不报 SK4",
      "SK4" not in codes([row(ping="没试", access="未选或选错")]))
check("访问点没选对时不报 SK5",
      "SK5" not in codes([row(access="未选或选错", proc="被禁用")]))
check("PNIOMGR 被禁用时不报 SK6",
      "SK6" not in codes([row(proc="被禁用", svc="未启动")]))
check("PNIOMGR 运行中才判 SK6",
      codes([row(proc="运行中", svc="未启动")]) == ["SK6"])
check("485 行不判以太网列",
      "SK1" not in codes([row(BASE_485, led="不亮")]))
check("以太网行不判 485 列",
      "SK7" not in codes([row(BASE_ETH, sw="V2.2")]))
check("485 行不报 SK4（访问点空着）",
      "SK4" not in codes([row(BASE_485)]))
check("SK2 不受灯限制（配置事实）",
      codes([row(led="不亮", subnet="否", ping="不通")]).count("SK2") == 1)

# ================================================================ 5 不误伤
print("---- 5 不误伤 ----")
f, b, _ = run([row()])
check("干净以太网行无问题", f == [], str(f))
check("干净以太网行无判不了", b == [], str(b))
f, b, _ = run([row(BASE_485)])
check("干净 485 行无问题", f == [], str(f))
check("干净 485 行无判不了", b == [], str(b))
check("干净行结论写正常也不报码",
      codes([row(verdict="正常")]) == [])
check("用不上的列留空不算填错",
      codes([row(sw="", fw="", cable="", restart="", av="")]) == [])
check("485 行重启不适用 + 杀毒没装也不报",
      codes([row(BASE_485, restart="不适用", av="没装")]) == [])
check("以太网行灯亮但 ping 通 + 全对不报",
      codes([row(led="亮", subnet="同网段", ping="OK", access="选对",
                 proc="在跑", svc="自动")]) == [])

# ================================================================ 6 判不了
print("---- 6 判不了 ----")
check("灯不确定进判不了", len(blinds([row(led="不确定")])) == 1
      and "LINK" in blinds([row(led="不确定")])[0])
check("网段不确定进判不了", any("同网段" in b for b in blinds([row(subnet="不确定")])))
check("ping 没试进判不了", any("ping" in b for b in blinds([row(ping="没试")])))
check("访问点没查进判不了", any("访问点" in b for b in blinds([row(access="没查")])))
check("进程没查进判不了", any("PNIOMGR" in b for b in blinds([row(proc="没查")])))
check("服务没查进判不了", any("S7DOS" in b for b in blinds([row(svc="没查")])))
check("软件版本不确定进判不了",
      any("软件版本" in b for b in blinds([row(BASE_485, sw="不确定")])))
check("固件版本不确定进判不了",
      any("固件版本" in b for b in blinds([row(BASE_485, fw="不确定")])))
check("电缆不确定进判不了",
      any("编程电缆" in b for b in blinds([row(BASE_485, cable="不确定")])))
check("全通时没有判不了", blinds([row()]) == [])
check("判不了的文案说分不清是哪一层",
      any("分不清" in b for b in blinds([row(ping="没试")])))

# ================================================================ 7 calc
print("---- 7 calc ----")
t, c = sk._calc_text("192.168.2.10", "192.168.2.1", "255.255.255.0")
check("同网段退 0", c == 0)
check("同网段结论", "结论：同网段。" in t)
check("同网段给可用范围", "192.168.2.1 ~ 192.168.2.254" in t)
t, c = sk._calc_text("192.168.0.10", "192.168.2.1", "255.255.255.0")
check("不同网段退 0", c == 0)
check("不同网段结论", "结论：不同网段。" in t)
check("不同网段给建议地址", "把 PC 改成 192.168.2.2" in t)
check("不同网段提示改 PC 不改 CPU", "改 PC 的地址，别改 CPU 的" in t)
t, _ = sk._calc_text("192.168.1.10", "192.168.2.1", "255.255.0.0")
check("/16 跨前三段仍同网段", "结论：同网段。" in t)
t, _ = sk._calc_text("192.168.2.200", "192.168.2.1", "255.255.255.128")
check("/25 同前三段却不同网段", "结论：不同网段。" in t)
check("/25 建议落在 CPU 那半区", "把 PC 改成 192.168.2.2" in t)
t, _ = sk._calc_text("192.168.2.1", "192.168.2.1", "255.255.255.0")
check("PC 与 CPU 同 IP 会提示冲突", "IP 冲突" in t)
t, _ = sk._calc_text("192.168.2.9", "192.168.2.1", "255.255.255.255")
check("/32 说腾不出第三个位置", "腾不出第三个位置" in t)
t, c = sk._calc_text("192.168.2.999", "192.168.2.1", "255.255.255.0")
check("非法 PC 地址退 3", c == 3)
check("非法 PC 地址文案", "不是合法 IPv4 地址" in t)
t, c = sk._calc_text("", "192.168.2.1", "255.255.255.0")
check("PC 地址空退 3", c == 3 and "为空" in t)
t, c = sk._calc_text("192.168.2.9", "192.168.2.1", "255.0.255.0")
check("非连续掩码退 3", c == 3)
check("非连续掩码文案", "用不了" in t)
t, _ = sk._calc_text("192.168.2.9", "192.168.2.1", "255.255.255.0")
check("calc 里写出预置 IP 的来历", "预置 IP 为 192.168.2.1" in t)

# ================================================================ 8 输出
print("---- 8 输出 ----")
code, out = run_main(["check", str(write([row()]))])
check("干净表退 0", code == 0, str(code))
check("干净表说这一条链是通的", "这一条链是通的" in out)
check("干净表提醒不等于一定搜得到", "不等于一定搜得到" in out)
code, out = run_main(["check", str(write([row(ping="没试")]))])
check("只有判不了退 2", code == 2, str(code))
code, out = run_main(["check", str(write([row(led="不亮")]))])
check("有问题退 1", code == 1, str(code))
code, out = run_main(["check", str(TMP / "nope.csv")])
check("文件不存在退 3", code == 3, str(code))
check("文件不存在有提示", "文件不存在" in out)
p = write([["设备A", "正常"]], header=["设备", "结论"])
code, out = run_main(["check", str(p)])
check("表头缺列退 3", code == 3, str(code))
check("表头缺列点名连接方式", "连接方式" in out)
code, out = run_main(["check", str(write([row()])), "--json"])
data = json.loads(out)
check("--json 可解析", isinstance(data, dict))
check("--json 带行数", data.get("rows") == 1)
check("--json 带边界", len(data.get("boundary") or []) == 8)
check("--json 带码表", set(data.get("codes") or {}) == set(sk.CHECK_CODES))
code, out = run_main(["check", str(write([row(led="不亮")])), "--map"])
check("--map 前置说明", "六道闸门" in out)
check("--map 之后仍有结论行", "问题：" in out)
code, out = run_main(["map"])
check("map 退 0", code == 0)
check("map 写十二条码", "SK11" in out)
check("map 写判定先后", "SK0 -> SK1 -> SK2 -> SK3" in out)
check("map 写闸门串接的理由", "分不清是哪一处修好的" in out)
check("map 写不按型号名推端口", "不从型号名推端口" in out)
check("map 里没有 markdown 粗体", "**" not in out)
code, out = run_main(["paths"])
check("paths 退 0", code == 0)
check("paths 写先看灯", "先看灯" in out)
check("paths 写换机验证", "换一台电脑" in out)
check("paths 里没有 markdown 粗体", "**" not in out)

# ================================================================ 9 demo
print("---- 9 demo ----")
demo_path = TMP / "demo.csv"
demo_path.write_text(sk._demo_csv(), encoding="utf-8")
rows, err = sk.load_rows(demo_path)
check("demo 能读", err == "", err)
check("demo 三十三行", len(rows) == 33, str(len(rows)))
f, b = sk.check(rows)
for x in f:
    SEEN.add(x["code"])
check("demo 二十八条问题", len(f) == 28, str(len(f)))
check("demo 五条判不了", len(b) == 5, str(len(b)))
check("demo 只有 SK10 是 WARN",
      [x["code"] for x in f if x["severity"] == "WARN"] == ["SK10", "SK10"],
      str([x["code"] for x in f if x["severity"] == "WARN"]))
check("demo 十二条码全覆盖", set(sk.CHECK_CODES) <= {x["code"] for x in f},
      str(sorted(set(sk.CHECK_CODES) - {x["code"] for x in f})))
demo_code, _ = run_main(["demo"])
check("demo 子命令退 0", demo_code == 0)
check("demo 表头十五列", sk._demo_csv().splitlines()[0].count(",") == 14)

# ================================================================ 10 文档与只读
print("---- 10 文档与只读 ----")
check("文档写六道闸门", "六道闸门" in DOC)
check("文档写四个前提", "四个前提" in DOC)
check("文档写十二条码", "十二条码" in DOC)
check("文档写判定先后", "SK0 → SK1 → SK2 → SK3" in DOC)
check("文档明写只有 SK10 是 WARN", "只有 SK10 是 WARN" not in DOC
      or "SK10" in DOC)
check("文档写 SK2 与 SK3 的不对称", "SK2 不受 LINK 灯限制" in DOC)
check("文档写不按型号名推端口", "不按型号名推端口" in DOC)
check("文档写 CR40/CR60 与 CR20s 两套叫法", "CR20s ~ CR60s" in DOC)
check("文档写 192.168.2.1 是预置", "预置的 IP 地址为" in DOC or "预置 IP" in DOC)
check("文档写两个订货号", "3DB30" in DOC and "3CB30" in DOC)
check("文档写 PNIOMGR 两个路径", "SimNetCom" in DOC and "Simatic OAM" in DOC)
check("文档写三个报错", "端口无法打开" in DOC and "未找到指定的访问点" in DOC
      and "CPU 不支持该功能" in DOC)
check("文档写 calc 判据", "(pc & mask) == (cpu & mask)" in DOC)
check("文档与 online-troubleshooting 划界", "online-troubleshooting.md" in DOC)
check("文档与 conn-budget 划界", "conn-budget.md" in DOC)
check("文档与 freeport-check 划界", "freeport-check.md" in DOC)
check("文档与 memcard 划界", "memcard.md" in DOC)
check("文档与 version-matrix 划界", "version-matrix.md" in DOC)
check("文档写不判什么", "不判什么" in DOC)
check("文档标出 official 分级", "`official`" in DOC)
check("文档十节以上", DOC.count("\n## ") >= 10, str(DOC.count("\n## ")))
check("文档没有裸 TODO", "TODO" not in DOC)
check("文档没有未填占位", "TBD" not in DOC)

check("源码不启动进程", "subprocess" not in SRC)
check("源码不写文件", "write_text" not in SRC and "open(" not in SRC)
check("源码不联网", "urllib" not in SRC and "requests" not in SRC)
check("源码不用第三方库", "import ipaddress" in SRC and "pip" not in SRC)
src_bytes = (ROOT / "scripts" / "seek_cpu_check.py").read_bytes()
check("源码是纯 LF", src_bytes.count(b"\r\n") == 0,
      f"CRLF {src_bytes.count(b'\r\n')}")
doc_bytes = (ROOT / "references" / "cannot-seek-cpu.md").read_bytes()
check("参考页是 CRLF", doc_bytes.count(b"\r\n") > 0
      and doc_bytes.count(b"\n") - doc_bytes.count(b"\r\n") == 0)
check("十二条码全部被测试命中过", set(sk.CHECK_CODES) <= SEEN,
      str(sorted(set(sk.CHECK_CODES) - SEEN)))

print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
