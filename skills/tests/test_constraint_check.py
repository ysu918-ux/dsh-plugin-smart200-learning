#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_constraint_check.py —— 跨类冲突核对的回归（纯离线）。

钉十件事：

1. **常量**：八个类别、五种用途、五种轴类型、五种端口角色、十条码与
   八 ERROR 两 WARN 的分布、十条 BOUNDARY、二十五列别名齐全。
2. **归一化**：用途 / 角色 / 轴类型 / 点类型 / 下载方式 / 改动 / 动作 / 密码层级
   八组枚举的别名与报错；数字多字报错；布尔与留空的区别。
3. **地址展开**：`Q0.0` / `Q0.0-Q0.3` / `QB2` / `QW0` / 中英文逗号顿号分号斜杠 /
   区间反向 / 区域填错 / 认不出的片段必须被报出来，不许静默丢弃。
4. **逐码**：CT0~CT9 每条单独命中一次，并核对文案里的关键结论。
5. **「填了才判」**：没填的列不判；`QB2` 与 `Q0.3` 撞车能被抓到（不展开就漏）。
6. **三态**：ST32 不问保持区不报盲区（否则每张 ST32 表都退 2）；
   问了才报盲区并指到 `version_check --limit`。
7. **退码**：干净 0 / 有 ERROR 或 WARN 1 / 只有盲区 2 / 输入错 3。
8. **输出**：ERROR 排在 WARN 前、行首不出现句读、`细节归谁` 只列命中的码、
   `--json` 与 `--map` 可用。
9. **demo 19 行**覆盖全部十个码；`map` 打出十行码表与八个断言。
10. **文档一致**：`references/constraint-check.md` 七个二级标题、CT0–CT9 全出现、
    CRLF；源码纯 LF、只读、不联网、不碰设备、无第三方依赖。

跑法：python tests/test_constraint_check.py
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
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import constraint_check as cc  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "constraint-check.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "constraint_check.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ctchk_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


COLS = ["类别", "名称", "固件", "型号", "点类型", "占用Q", "用途", "轴类型",
        "端口", "端口角色", "从站数", "并发请求", "通道", "引脚", "中断周期ms",
        "回路号", "循环周期ms", "保持区KB", "本次下载", "改了", "计划动作",
        "密码层级", "密码长度", "交付", "备注"]
ORDER = ["kind", "name", "fw", "model", "dot", "q", "use", "axis", "port",
         "role", "slaves", "conc", "ch", "pin", "int_ms", "loop", "scan_ms",
         "retain_kb", "dl", "changed", "action", "pwl", "pwlen", "deliver",
         "note"]


def row(**kw) -> str:
    m = {k: "" for k in ORDER}
    m.update(kw)
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow([m[k] for k in ORDER])
    return buf.getvalue()


def table(*rows: str) -> str:
    return "\n".join([",".join(COLS), *rows]) + "\n"


def run(text: str, *args: str, enc: str = "utf-8"):
    _n[0] += 1
    p = TMP / f"t{_n[0]}.csv"
    p.write_text(text, encoding=enc)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = cc.main(["check", str(p), *args])
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


def codes(out: str) -> set[str]:
    got = set()
    for line in out.splitlines():
        m = re.match(r"\s*\[(?:ERROR|WARN|INFO)\]\s+(CT\d)\b", line)
        if m:
            got.add(m.group(1))
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = cc.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("八个类别", len(cc.KINDS) == 8, str(cc.KINDS))
check("类别含通信口与项目", "通信口" in cc.KINDS and "项目" in cc.KINDS)
check("五种用途", len(cc.USES) == 5, str(cc.USES))
check("三种高速脉冲用途", len(cc.HIGH_SPEED_USES) == 3, str(cc.HIGH_SPEED_USES))
check("普通输出不在高速里", cc.USE_NORMAL not in cc.HIGH_SPEED_USES)
check("五种轴类型", len(cc.AXIS_TYPES) == 5, str(cc.AXIS_TYPES))
check("五种端口角色", len(cc.PORT_ROLES) == 5, str(cc.PORT_ROLES))
check("五种下载方式", len(cc.DL_MODES) == 5, str(cc.DL_MODES))
check("四种改动", len(cc.CHANGED) == 4, str(cc.CHANGED))
check("五种动作", len(cc.ACTIONS) == 5, str(cc.ACTIONS))
check("六种密码层级", len(cc.PW_LAYERS) == 6, str(cc.PW_LAYERS))
check("四种点类型", len(cc.DO_TYPES) == 4, str(cc.DO_TYPES))
check("十条码", len(cc.CHECK_CODES) == 10, str(cc.CHECK_CODES))
check("码从 CT0 到 CT9",
      cc.CHECK_CODES == tuple(f"CT{i}" for i in range(10)), str(cc.CHECK_CODES))
check("八 ERROR 两 WARN",
      sum(1 for c in cc.CHECK_CODES if cc.SEVERITY[c] == "ERROR") == 8
      and sum(1 for c in cc.CHECK_CODES if cc.SEVERITY[c] == "WARN") == 2,
      str(cc.SEVERITY))
check("CT5 是 WARN（建议值不判死）", cc.SEVERITY["CT5"] == "WARN")
check("CT7 是 WARN（交付风险不是缺陷）", cc.SEVERITY["CT7"] == "WARN")
check("十个码都有说明", set(cc._CODE_DESC) == set(cc.CHECK_CODES))
check("十一条边界", len(cc.BOUNDARY) == 11, str(len(cc.BOUNDARY)))
check("边界里写明「资源够不等于能跑」",
      any("不等于" in b for b in cc.BOUNDARY))
check("边界里写明「2 不是通过」", any("不是通过" in b for b in cc.BOUNDARY))
check("二十五列别名", len(cc.COL_ALIAS) == 25, str(len(cc.COL_ALIAS)))
check("每列至少一个别名", all(len(v) >= 1 for v in cc.COL_ALIAS.values()))
check("CT1~CT9 都写了细节归谁", set(cc.OWNER) == set(cc.CHECK_CODES) - {"CT0"})
check("CPU 密码 10~63", cc.PW_LEN["CPU"] == (10, 63))
check("POU 密码 10~32", cc.PW_LEN["POU"] == (10, 32))

# ---------------------------------------------------------------- 2. 归一化
print("--- 2. 归一化 ---")
check("用途：普通", cc.parse_use("普通")[0] == "普通输出")
check("用途：开关量输出", cc.parse_use("开关量输出")[0] == "普通输出")
check("用途：脉冲输出→PTO", cc.parse_use("脉冲输出")[0] == "PTO")
check("用途：脉宽调制→PWM", cc.parse_use("脉宽调制")[0] == "PWM")
check("用途：高速脉冲输出", cc.parse_use("高速脉冲输出")[0] == "高速脉冲")
check("用途：预留→未用", cc.parse_use("预留")[0] == "未用")
check("用途：留空不报错", cc.parse_use("") == (None, None))
check("用途：乱写报错", cc.parse_use("随便")[1] is not None)
check("角色：MASTER→主站", cc.parse_role("MASTER")[0] == "主站")
check("角色：MBUS_INIT→从站", cc.parse_role("MBUS_INIT")[0] == "从站")
check("角色：自由通讯→自由口", cc.parse_role("自由通讯")[0] == "自由口")
check("角色：乱写报错", cc.parse_role("半主半从")[1] is not None)
check("轴：脉冲轴→PTO", cc.parse_axis("脉冲轴")[0] == "PTO")
check("轴：PN→IRT", cc.parse_axis("PN")[0] == "IRT")
check("轴：虚拟轴→虚轴", cc.parse_axis("虚拟轴")[0] == "虚轴")
check("轴：ENC→编码器", cc.parse_axis("ENC")[0] == "编码器")
check("轴：乱写报错", cc.parse_axis("直线轴")[1] is not None)
check("点类型：RELAY→继电器", cc.parse_dot("RELAY")[0] == "继电器")
check("点类型：MOS→晶体管", cc.parse_dot("MOS")[0] == "晶体管")
check("点类型：乱写报错", cc.parse_dot("固态")[1] is not None)
check("下载：只下程序→程序块", cc.parse_dl("只下程序")[0] == "程序块")
check("下载：ALL→全部", cc.parse_dl("ALL")[0] == "全部")
check("下载：乱写报错", cc.parse_dl("下一半")[1] is not None)
check("改动：掉电保持→保持区", cc.parse_changed("掉电保持")[0] == "保持区")
check("改动：没改→无", cc.parse_changed("没改")[0] == "无")
check("动作：回退→降级", cc.parse_action("回退")[0] == "降级")
check("动作：FACTORY→恢复出厂", cc.parse_action("FACTORY")[0] == "恢复出厂")
check("密码层：块密码→POU", cc.parse_pwl("块密码")[0] == "POU")
check("密码层：工程密码→项目", cc.parse_pwl("工程密码")[0] == "项目")
check("类别：主机→CPU", cc.parse_kind("主机")[0] == "CPU")
check("类别：EM→模块", cc.parse_kind("EM")[0] == "模块")
check("类别：伺服→报错", cc.parse_kind("伺服")[1] is not None)
check("数字：带单位能取到", cc.parse_num("48 KB")[0] == 48.0)
check("数字：多数字报错", cc.parse_num("1 到 2")[1] is not None)
check("数字：留空不报错", cc.parse_num("") == (None, None))
check("布尔：是", cc.parse_bool("是") is True)
check("布尔：不", cc.parse_bool("不") is False)
check("布尔：留空是 None（与「否」不同）", cc.parse_bool("") is None)

# ---------------------------------------------------------------- 3. 地址
print("--- 3. 地址展开 ---")
bits, bad = cc.expand_bits("Q0.0", "Q")
check("单个位", bits == {"Q0.0"} and not bad, str(bits))
bits, bad = cc.expand_bits("Q0.0-Q0.3", "Q")
check("区间四位", bits == {f"Q0.{i}" for i in range(4)} and not bad, str(bits))
bits, bad = cc.expand_bits("QB2", "Q")
check("QB2 展开成八位", bits == {f"Q2.{i}" for i in range(8)} and not bad,
      str(bits))
bits, bad = cc.expand_bits("QW1", "Q")
check("QW1 展开成十六位", len(bits) == 16 and not bad, str(len(bits)))
bits, bad = cc.expand_bits("Q0.0，Q0.1、Q0.2;Q0.3/Q0.4", "Q")
check("中英文逗号顿号分号斜杠都认", len(bits) == 5 and not bad, str(bits))
bits, bad = cc.expand_bits("Q0.3-Q0.1", "Q")
check("反向区间也能展开", bits == {f"Q0.{i}" for i in range(1, 4)}, str(bits))
bits, bad = cc.expand_bits("I0.0", "Q")
check("区域填错被报出来", bits == set() and bad == ["I0.0"], str(bad))
bits, bad = cc.expand_bits("Q0.9", "Q")
check("不存在的位被报出来", bad == ["Q0.9"], str(bad))
bits, bad = cc.expand_bits("Q0.0,瞎写", "Q")
check("认不出的片段不静默丢弃", bad == ["瞎写"], str(bad))
bits, bad = cc.expand_bits("", "Q")
check("留空不报错", bits == set() and not bad)
bits, bad = cc.expand_bits("Q0.0-Q0.1,Q1.0", "Q")
check("区间与单点混写", bits == {"Q0.0", "Q0.1", "Q1.0"}, str(bits))

# ---------------------------------------------------------------- 4. 逐码
print("--- 4. 逐码 ---")

# CT0 认不出
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
                   row(kind="伺服", name="坏行")))
check("CT0 类别认不出", "CT0" in codes(out) and c == 1)
check("CT0 文案点名可用取值", "CPU/模块/轴" in out, out[:120])

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
                   row(kind="模块", name="M1", model="ZZ99")))
check("CT0 型号不在目录里", "CT0" in codes(out) and "ZZ99" in out)
check("CT0 型号提示别拿 V2 老订货号", "V2" in out or "老订货号" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="VX", model="SR24")))
check("CT0 固件认不出", "CT0" in codes(out) and "VX" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
                   row(kind="HSC", name="H1", ch="abc", pin="I0.0")))
check("CT0 数字不是数字", "CT0" in codes(out) and "不是数字" in out)

# CT1 点位
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="轴", name="X轴", axis="PTO", q="Q0.0,Q0.1", use="PTO"),
    row(kind="模块", name="M1", model="DT16", q="Q0.0", use="普通输出")))
check("CT1 高速脉冲与普通输出撞点", "CT1" in codes(out) and "Q0.0" in out)
check("CT1 文案说「被硬件强制驱动」", "强制驱动" in out)
check("CT1 依据标 observed 不标 official",
      "claims 里没有对应断言" in out, out[:400])

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="轴", name="X轴", axis="PTO", q="Q0.0", use="PTO"),
    row(kind="轴", name="Y轴", axis="PTO", q="Q0.0", use="PWM")))
check("CT1 两条高速脉冲抢同一输出", "CT1" in codes(out) and "PTO" in out
      and "PWM" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="模块", name="M1", model="DT16", q="Q0.0", use="普通输出"),
    row(kind="模块", name="M2", model="DT16", q="Q0.0", use="普通输出")))
check("CT1 普通输出重复只报 WARN", "[WARN] CT1" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="模块", name="M1", model="DT16", q="QB2", use="普通输出"),
    row(kind="轴", name="X轴", axis="PTO", q="Q2.3", use="PTO")))
check("CT1 QB2 与 Q2.3 撞车能被抓到（不展开就漏）",
      "CT1" in codes(out) and "Q2.3" in out)

# CT2 保持区
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       changed="保持区", dl="程序块", retain_kb="20")))
check("CT2 改保持区只下程序块", "CT2" in codes(out) and "系统块" in out)
check("CT2 文案说「设置不会生效」", "不会生效" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       changed="保持区", dl="全部", retain_kb="20")))
check("CT2 下系统块会初始化保持区（WARN）", "[WARN] CT2" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       changed="保持区", dl="程序块", retain_kb="48")))
check("CT2 保持区超 SR24 上限", "超过上限 40 KB" in out, out[:200])
check("CT2 超限依据带断言编号",
      "spec.sr24.retain_area_kb" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="ST32",
                       retain_kb="12")))
check("CT2 ST32 保持区上限不判只报盲区", c == 2 and "version_check" in out,
      f"rc={c}")
check("CT2 ST32 盲区文案说清「矩阵那格是 ?、定位不到唯一档案」",
      "那一格是 `?`" in out and "定位不到唯一一条档案" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="ST32")))
check("CT2 ST32 不问保持区就不报盲区",
      c == 0 and "盲区（不是通过，是判不了）" not in out, f"rc={c}")

# CT3 通信口
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="通信口", name="端口0", port="0", role="主站", slaves="1",
        conc="1"),
    row(kind="通信口", name="端口0从站", port="0", role="从站")))
check("CT3 同端口两种角色", "CT3" in codes(out) and "两种角色" in out)
check("CT3 文案说主从两套库", "两套库" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="通信口", name="端口0", port="0", role="主站", slaves="4",
        conc="2")))
check("CT3 并发两条 MBUS_MSG", "CT3" in codes(out) and "6 号错误" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="通信口", name="端口0", port="0", role="主站", slaves="4",
        conc="1")))
check("CT3 多从站只允许一条请求→INFO 轮询", "[INFO] CT3" in out
      and "轮询" in out)

# CT4 HSC
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="HSC", name="H0", ch="0", pin="I0.0"),
    row(kind="HSC", name="H1", ch="1", pin="I0.0")))
check("CT4 引脚被两路 HSC 占用", "CT4" in codes(out) and "I0.0" in out)
check("CT4 文案说引脚独占", "独占" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="HSC", name="H0", ch="0", pin="I0.0"),
    row(kind="HSC", name="H0再填一次", ch="0", pin="I0.1")))
check("CT4 通道号重复", "CT4" in codes(out) and "登记了 2 次" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="轴", name="E1", axis="编码器"),
    row(kind="轴", name="E2", axis="编码器"),
    row(kind="HSC", name="H6", ch="6", pin="I0.6")))
check("CT4 编码器轴与 HSC6 共享额度超了", "CT4" in codes(out)
      and "共享额度" in out)
check("CT4 共享额度依据带断言编号", "motion.enc_axes" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="轴", name="E1", axis="编码器"),
    row(kind="HSC", name="H6", ch="6", pin="I0.6")))
check("CT4 正好顶满报 INFO 没余量", "[INFO] CT4" in out and "余量" in out)

# CT5 周期
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32", scan_ms="1"),
    row(kind="轴", name="A1", axis="IRT"),
    row(kind="轴", name="A2", axis="IRT"),
    row(kind="轴", name="A3", axis="IRT")))
check("CT5 1ms 下三根 IRT 超建议值", "CT5" in codes(out)
      and "不超过 2 根" in out)
check("CT5 是 WARN 不是 ERROR", "[WARN] CT5" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32", scan_ms="2"),
    row(kind="轴", name="A1", axis="IRT"),
    row(kind="轴", name="A2", axis="IRT")))
check("CT5 2ms 下两根 IRT 不报", "CT5" not in codes(out), out[:200])

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32", scan_ms="3"),
    row(kind="轴", name="A1", axis="IRT")))
check("CT5 中间周期不插值只报盲区", c == 2 and "不插值" in out, f"rc={c}")

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    *[row(kind="轴", name=f"P{i}", axis="PTO") for i in range(5)]))
check("CT5 五根 PTO 报 35%", "CT5" in codes(out) and "35%" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    *[row(kind="轴", name=f"P{i}", axis="PTO") for i in range(4)]))
check("CT5 四根 PTO 不报（只在 ≥5 根开口）", "CT5" not in codes(out))

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32", scan_ms="4"),
    row(kind="中断", name="定时中断0", int_ms="1"),
    row(kind="轴", name="A1", axis="IRT")))
check("CT5 填了中断就报盲区", "盲区" in out and "中断" in out)

# CT6 降级
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="ST32",
                       action="降级")))
check("CT6 V3.3 不可降级", "CT6" in codes(out) and "不能降级" in out)
check("CT6 依据带断言编号", "fw.v33_no_downgrade" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.2", model="ST32",
                       action="降级")))
check("CT6 V3.2 降级也报 ERROR（后果一样是变砖）",
      "[ERROR] CT6" in out and "V3.1" in out)
check("CT6 V3.2 标 observed 不标 official",
      "claims 里没有对应断言" in out, out[:300])

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="ST32",
                       action="恢复出厂")))
check("CT6 恢复出厂报 WARN 且点名 IP", "[WARN] CT6" in out and "IP" in out)

# CT7 加密
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="项目", name="交付包", pwl="无", deliver="是")))
check("CT7 交付却没设密码", "[WARN] CT7" in out and "没设任何密码" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="项目", name="交付包", pwl="POU", pwlen="33", deliver="是")))
check("CT7 POU 密码 33 位越界", "[ERROR] CT7" in out and "10~32" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="项目", name="交付包", pwl="CPU", pwlen="9")))
check("CT7 CPU 密码 9 位越界", "10~63" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="项目", name="交付包", pwl="多层", pwlen="40")))
check("CT7 多层时 CPU 合法、POU 越界",
      "POU 密码填了 40 位" in out and "CPU 密码填了" not in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="项目", name="交付包", pwl="项目", pwlen="12")))
check("CT7 项目密码长度只报盲区", c == 2 and "不拿 CPU/POU 的数字套" in out,
      f"rc={c}")

# CT8 继电器
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="模块", name="M1", model="DR08", dot="继电器", q="Q0.0",
        use="PTO")))
check("CT8 继电器做 PTO", "CT8" in codes(out) and "继电器" in out)
check("CT8 文案说 1 Hz", "1 Hz" in out)
check("CT8 依据带断言编号", "hw.relay_no_highspeed" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="模块", name="M1", model="DR08", q="Q0.0", use="高速脉冲")))
check("CT8 没填点类型也从目录取（DR08→继电器）", "CT8" in codes(out))

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="模块", name="M1", model="DT16", q="Q0.0", use="PTO")))
check("CT8 晶体管做 PTO 不报", "CT8" not in codes(out))

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
    row(kind="轴", name="X轴", axis="PTO")))
check("CT8 SR24 配 PTO 轴", "CT8" in codes(out) and "PTO 轴为 0" in out)
check("CT8 SR24 标 inferred 不标 official",
      "inferred" in out and "不是官方明写" in out, out[:400])

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="轴", name="X轴", axis="PTO")))
check("CT8 ST32 配 PTO 轴不报", "CT8" not in codes(out))

# 继电器做不了脉冲跟「哪一代、多少个点」无关，只看型号前缀。以前这条只认 SR24，
# 于是 SR20 / SR40 / CR40 上配 PTO 轴一个字都不报——同一件事换个型号就放过了。
for _model, _fw in (("SR40", "V2.8"), ("SR20", "V2.5"), ("CR40", "V2.5")):
    c, out = run(table(
        row(kind="CPU", name="C1", fw=_fw, model=_model),
        row(kind="轴", name="X轴", axis="PTO")))
    check(f"CT8 {_model} 配 PTO 轴也报（以前只认 SR24）",
          c == 1 and "CT8" in codes(out) and f"{_model} 的板载输出是继电器" in out,
          f"rc={c}")
    check(f"CT8 {_model} 的依据标 official（PTO 页的「只有晶体管能做脉冲」）",
          "references/pto-check.md" in out, out[:120])

c, out = run(table(
    row(kind="CPU", name="C1", fw="V2.8", model="ST40"),
    row(kind="轴", name="X轴", axis="PTO")))
check("CT8 晶体管机型（ST40）配 PTO 轴不报", "CT8" not in codes(out))

# CT9 PID
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    row(kind="PID", name="回路0", loop="0"),
    row(kind="PID", name="回路0备份", loop="0")))
check("CT9 回路号重复", "CT9" in codes(out) and "回路号 0" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(17)]))
check("CT9 SR24 回路超 16 路", "CT9" in codes(out) and "上限 16 路" in out)

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="SR24"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(16)]))
check("CT9 正好 16 路不报", "CT9" not in codes(out))

# 回路数上限按「型号 + 固件」取矩阵那一格，不是「只有 SR24 才判」。
# 以前 ST32 配 17 个回路退 0（干净），同一张表换个型号就报——官方（S5486）
# 说 G2 就是 16 路，工具手里有这个数却不用。
c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(17)]))
check("CT9 ST32 超 16 路也报（以前退 0）",
      c == 1 and "CT9" in codes(out) and "ST32 上限 16 路" in out, f"rc={c}")

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.2", model="ST32"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(17)]))
check("CT9 ST32 在 V3.2 上同样按 16 路判", c == 1 and "上限 16 路" in out, f"rc={c}")

c, out = run(table(
    row(kind="CPU", name="C1", fw="V2.5", model="ST20"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(9)]))
check("CT9 V2.5 的 ST20 按 8 路判（V2.8 门槛之前）",
      c == 1 and "上限 8 路" in out, f"rc={c}")

c, out = run(table(
    row(kind="CPU", name="C1", fw="V2.8", model="ST20"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(9)]))
check("CT9 V2.8 的 ST20 按 16 路判，9 个不报", c == 0 and "CT9" not in codes(out),
      f"rc={c}")

c, out = run(table(
    row(kind="CPU", name="C1", fw="V3.3", model="ST60"),
    *[row(kind="PID", name=f"回路{i}", loop=str(i)) for i in range(17)]))
check("CT9 型号 + 固件定位不到档案时退 2 报盲区，不按 16 一概而论",
      c == 2 and "PID 回路数上限判不了" in out, f"rc={c}")

# ---------------------------------------------------------------- 5. 退码
print("--- 5. 退码 ---")
clean = table(row(kind="CPU", name="C1", fw="V3.3", model="ST32", scan_ms="4"),
              row(kind="轴", name="A1", axis="IRT"),
              row(kind="轴", name="A2", axis="IRT"))
c, out = run(clean)
check("干净表退 0", c == 0, f"rc={c}")
check("干净表有「一处都没有」的结论", "一处都没有" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="ST32"),
                   row(kind="中断", name="定时中断0", int_ms="1")))
check("只有盲区退 2", c == 2, f"rc={c}")
check("盲区段标题写明「不是通过」", "不是通过" in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       action="降级")))
check("有 ERROR 退 1", c == 1, f"rc={c}")

c, out = run("名称,固件\nC1,V3.3\n")
check("缺「类别」列退 3", c == 3, f"rc={c}")
check("缺列文案点名类别", "类别" in out)

c, out = run("")
check("空文件退 3", c == 3, f"rc={c}")

c, out = run("类别,名称\n")
check("只有表头退 3", c == 3, f"rc={c}")

c, out = call("check", str(TMP / "不存在.csv"))
check("文件不存在退 3", c == 3, f"rc={c}")

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24")))
check("只有 CPU 一行也能跑", c == 0, f"rc={c}")

c, out = run(table(row(kind="轴", name="A1", axis="IRT")))
check("没有 CPU 行报盲区", c == 2 and "CPU" in out, f"rc={c}")

# ---------------------------------------------------------------- 6. 读表
print("--- 6. 读表 ---")
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24")))
check("utf-8 能读", c == 0)
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24")),
             enc="gbk")
check("gbk 能读", c == 0)
c, out = run("\ufeff" + table(row(kind="CPU", name="C1", fw="V3.3",
                                  model="SR24")))
check("带 BOM 能读", c == 0)

alias = ("对象,位号,版本,订货号,输出点,功能,口,角色\n"
         "CPU,C1,V3.3,SR24,,,\n")
c, out = run(alias)
check("英文与中文别名列名都能认", c == 0 and "SR24" in out, out[:200])

c, out = run("类别,名称,固件,型号\nCPU,C1,V3.3,SR24\n")
check("少列不影响（只按有的列判）", c == 0)

# ---------------------------------------------------------------- 7. 输出
print("--- 7. 输出 ---")
c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       action="降级"),
                   row(kind="项目", name="交付包", pwl="无", deliver="是")))
lines = [l for l in out.splitlines() if re.match(r"\s+\[(ERROR|WARN|INFO)\]", l)]
check("ERROR 排在 WARN 前", lines[0].strip().startswith("[ERROR]"), str(lines))

check("行首不出现句读",
      not any(l.lstrip().startswith(("。", "，", "、", "；", "："))
              for l in out.splitlines()))

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       action="降级")))
check("细节归谁只列命中的码", "CT6 →" in out and "CT3 →" not in out)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       action="降级")), "--json")
j = json.loads(out)
check("--json 能解析", isinstance(j, dict))
check("--json 有 summary", "summary" in j and j["summary"]["cpu"] == "SR24")
check("--json 有 findings", j["findings"] and j["findings"][0]["code"] == "CT6")
check("--json 带 boundary", len(j["boundary"]) == 11)
check("--json 带 codes 十条", len(j["codes"]) == 10)

c, out = run(table(row(kind="CPU", name="C1", fw="V3.3", model="SR24",
                       action="降级")), "--map")
check("--map 先打说明再打报告", "九类冲突" in out and "CT6" in out)

c, out = call("map")
check("map 退 0", c == 0)
check("map 打出十行码表", all(f"  {x}" in out for x in cc.CHECK_CODES))
check("map 打出细节归谁", "io_conflict_check.py" in out)
check("map 打出断言表", "hw.relay_no_highspeed" in out)
check("map 写清退出码四档", "3 输入错" in out and "4 内部错误" in out)

c, out = call("demo")
check("demo 退 0", c == 0)
check("demo 有表头", out.splitlines()[0].startswith("类别,"))
check("demo 十九行", len(out.strip().splitlines()) == 20, str(len(out.strip().splitlines())))
c, out = run(call("demo")[1])
check("demo 踩满十个码", codes(out) == set(cc.CHECK_CODES), str(codes(out)))
check("demo 退 1", c == 1, f"rc={c}")

# ---------------------------------------------------------------- 8. 只读
print("--- 8. 只读 ---")
check("不写文件", ".write_text(" not in SRC and "open(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改组态", "写入 PLC" not in SRC and "下载到" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "constraint_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("不删文件", "os.remove" not in SRC and "shutil." not in SRC)
check("事实从 claims 读而不是抄第二遍",
      "_claims.value(" in SRC and "_claims.catalog(" in SRC)

# ---------------------------------------------------------------- 9. 文档
print("--- 9. 文档 ---")
check("文档七个二级标题",
      len(re.findall(r"^## ", DOC, re.M)) == 7,
      str(len(re.findall(r"^## ", DOC, re.M))))
check("文档覆盖十个码",
      all(f"`{c}`" in DOC for c in cc.CHECK_CODES))
check("文档写清 CT9 是补的一条", "本包补的一条" in DOC)
check("文档写清 CT5 是建议值", "建议值" in DOC and "不插值" in DOC)
check("文档写清 QB2 要展开", "QB2" in DOC)
check("文档写清 ST32 不判保持区", "ST32 不判" in DOC or "ST32** 不判" in DOC
      or "ST32 不判" in DOC.replace("*", ""))
check("文档写清 2 不是通过", "不是通过" in DOC)
check("文档给出八个断言来源",
      all(cid in DOC for cid in ("hw.relay_no_highspeed", "spec.sr24.pto_axes",
                                 "fw.v33_no_downgrade", "motion.enc_axes",
                                 "motion.irt_period_budget", "motion.pto_share",
                                 "spec.sr24.retain_area_kb",
                                 "spec.sr24.pid_loops")))
check("文档是 CRLF",
      b"\r\n" in (ROOT / "references" / "constraint-check.md").read_bytes())
check("文档点名九个兄弟工具",
      sum(1 for t in ("io_conflict_check.py", "modbus_master_check.py",
                      "hsc_check.py", "g2_motion_res_check.py",
                      "g2_motion_combo_check.py", "firmware_update_check.py",
                      "pou_encrypt_check.py", "download_init_check.py",
                      "g2_io_capacity_check.py") if t in DOC) >= 8)

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
check("十个码全部被测试命中过", SEEN == set(cc.CHECK_CODES), str(SEEN))
sys.exit(1 if FAIL else 0)
