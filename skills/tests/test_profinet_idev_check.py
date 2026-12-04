#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_profinet_idev_check.py —— PROFINET 智能设备（I-Device）传输区核对回归（纯离线）。

钉九类事：

1. **官方硬数字**：8 个传输区条目、输入 ≤128、输出 ≤128、设备侧 I1152~I1279、
   控制器侧每台 128 字节、设备编号 1~8、上位控制器 1 个、下级 8 台、模块 64 个。
2. **交叉映射**：设备输入 ← 控制器输出、设备输出 → 控制器输入。方向搞反时
   编译通过、连接建立、诊断干净，程序里读到的永远是 0——这是本工具最核心的一条。
3. **多台设备靠控制器侧区分**：设备侧每台都从 I1152/Q1152 起（地址一样不是错），
   靠编号 1~8 分块才是对的。
4. **版本门槛是「软件 + 固件」两个都要 V2.5**：只给一个时报盲区，两个都低报两条。
5. **经济型 CR 无以太网端口**：CR20/30/40/60 一律 J12，且不能因为「型号认不出」就放过。
6. **G2（V3.x）是盲区不是结论**：官方概述页只列了传统型型号，V3.x 必须报盲区，
   不能拿 I1152 硬套还说自己查干净了。
7. **同一件事不重复报**：J6 只在表里明确写了设备侧地址时才报（否则由 J2/J3 按总和判）；
   J8 只在控制器侧地址方向对、且在该编号块内时才报（否则 J7/J9/J10 已经说过）。
8. **demo 覆盖 J0~J12 + J16 + J17**（J13/J14/J15 来自命令行角色参数，不在 CSV 里）。
9. **干净表退 0**：永远成立的边界说明不算盲区（第十次钉这条）。

跑法：python tests/test_profinet_idev_check.py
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
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import profinet_idev_check as pi  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "profinet-idev.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "profinet_idev_check.py").read_text(encoding="utf-8")

COLS = ["设备", "设备编号", "型号", "软件", "固件", "方向", "名称",
        "字节数", "设备侧地址", "控制器侧地址"]
HEADER = ",".join(COLS)


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def row(dev="", num="", model="", sw="", fw="", d="", name="",
        b="", dev_a="", ctl_a="") -> str:
    return ",".join([dev, str(num), model, sw, fw, d, name,
                     str(b), dev_a, ctl_a])


def cfg(**kw) -> dict:
    base = {"sw": None, "fw": None, "model": None,
            "upper": None, "lower": None, "modules": None}
    base.update(kw)
    return base


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = pi.load_rows(p)
    assert not err, err
    return data


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    """把 msg 与 action 拼起来查——结论在 msg、怎么改在 action，
    只查 msg 会漏掉一半文案（v5.37.0 踩过）。"""
    return " / ".join(f["msg"] + " " + (f.get("action") or "")
                      for f in findings if f["code"] == code)


def run(argv: list[str]) -> tuple[int, str]:
    # 两路都收：`calc` 的输入错按约定印到 stderr（与 `check` 一致）
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = pi.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="idevtest_"))

    # ---- 1. 地址解析 -------------------------------------------------- #
    print("== 1. 地址解析 ==")
    ok("I1152.0 → ('I',1152,0)", pi.parse_addr("I1152.0") == ("I", 1152, 0))
    ok("IB1152 也认", pi.parse_addr("IB1152") == ("I", 1152, 0))
    ok("IB1152.0 也认", pi.parse_addr("IB1152.0") == ("I", 1152, 0))
    ok("Q1279.7 → ('Q',1279,7)", pi.parse_addr("Q1279.7") == ("Q", 1279, 7))
    ok("Q1152 → ('Q',1152,0)", pi.parse_addr("Q1152") == ("Q", 1152, 0))
    ok("小写 i1152.3 也认", pi.parse_addr("i1152.3") == ("I", 1152, 3))
    ok("中间空格也认", pi.parse_addr("I 1152 . 0") == ("I", 1152, 0))
    ok("全角点号也认", pi.parse_addr("I1152．0") == ("I", 1152, 0))
    ok("不带位号按 .0", pi.parse_addr("I256") == ("I", 256, 0))
    ok("I1152.8 认不出（位号只有 0-7）", pi.parse_addr("I1152.8") is None)
    ok("缺 I/Q 前缀认不出", pi.parse_addr("1152.0") is None)
    ok("M1152.0 认不出（只有 I/Q）", pi.parse_addr("M1152.0") is None)
    ok("空串认不出", pi.parse_addr("") is None)
    ok("乱写认不出", pi.parse_addr("输入区") is None)

    # ---- 2. 版本解析 -------------------------------------------------- #
    print("== 2. 版本解析 ==")
    ok("V2.5 → (2,5)", pi.parse_ver("V2.5") == (2, 5))
    ok("V2.4 → (2,4)", pi.parse_ver("V2.4") == (2, 4))
    ok("V2 → (2,0)", pi.parse_ver("V2") == (2, 0))
    ok("v3.3 小写也认", pi.parse_ver("v3.3") == (3, 3))
    ok("不带 V 也认", pi.parse_ver("2.5") == (2, 5))
    ok("空串 → None", pi.parse_ver("") is None)
    ok("乱写 → None", pi.parse_ver("最新版") is None)
    ok("V2.5 高于 V2.4", pi.parse_ver("V2.5") > pi.parse_ver("V2.4"))
    ok("V3.0 不低于 V2.5（G2 也要过门槛）", pi.parse_ver("V3.0") >= pi.MIN_VER)

    # ---- 3. 方向解析 -------------------------------------------------- #
    print("== 3. 方向解析 ==")
    ok("输入 → 输入", pi.norm_dir("输入") == "输入")
    ok("输出 → 输出", pi.norm_dir("输出") == "输出")
    ok("in → 输入", pi.norm_dir("in") == "输入")
    ok("OUT → 输出", pi.norm_dir("OUT") == "输出")
    ok("I → 输入", pi.norm_dir("I") == "输入")
    ok("Q → 输出", pi.norm_dir("Q") == "输出")
    ok("读 → 输入", pi.norm_dir("读") == "输入")
    ok("写 → 输出", pi.norm_dir("写") == "输出")
    ok("输入区（带「区」）也认", pi.norm_dir("输入区") == "输入")
    ok("空串 → None", pi.norm_dir("") is None)
    ok("双向 → None（官方只说条目分输入输出，没说能混）",
       pi.norm_dir("双向") is None)

    # ---- 4. 型号识别 -------------------------------------------------- #
    print("== 4. 型号识别 ==")
    ok("ST60 → ST60", pi.norm_model("ST60") == "ST60")
    ok("小写 st40 也认", pi.norm_model("st40") == "ST40")
    ok("CR40s → CR40（经济型）", pi.norm_model("CR40s") == "CR40")
    ok("CR20s → CR20", pi.norm_model("CR20s") == "CR20")
    ok("ST32 → ST32（G2 标准型）", pi.norm_model("ST32") == "ST32")
    ok("SR24 → SR24（G2 标准型）", pi.norm_model("SR24") == "SR24")
    ok("CPU ST60 也认", pi.norm_model("CPU ST60") == "ST60")
    ok("ST32 不会被误认成 ST30", pi.norm_model("ST32") != "ST30")
    ok("乱写 → None", pi.norm_model("FX3U") is None)
    ok("经济型与标准型不重叠", not set(pi.CR_MODELS) & set(pi.STD_MODELS))

    # ---- 5. 字节解析 -------------------------------------------------- #
    print("== 5. 字节解析 ==")
    ok("10 → 10", pi.parse_bytes("10") == 10)
    ok("10 字节 → 10", pi.parse_bytes("10 字节") == 10)
    ok("128 → 128", pi.parse_bytes("128") == 128)
    ok("0 → None（0 字节的传输区没有意义）", pi.parse_bytes("0") is None)
    ok("2.5 → None（必须整数）", pi.parse_bytes("2.5") is None)
    ok("空串 → None", pi.parse_bytes("") is None)
    ok("乱写 → None", pi.parse_bytes("一堆") is None)

    # ---- 6. 控制器侧块基址 -------------------------------------------- #
    print("== 6. 控制器侧块基址 ==")
    ok("1 号 → 128", pi.ctl_base_of(1) == 128)
    ok("2 号 → 256（官方举例：2 号从 I256.0 起）", pi.ctl_base_of(2) == 256)
    ok("8 号 → 1024", pi.ctl_base_of(8) == 1024)
    ok("8 号块末 = 1151（正好接上 I-Device 的 1152）",
       pi.ctl_base_of(8) + pi.CTL_BLOCK - 1 == 1151)
    ok("9 号 → None（官方上限 8）", pi.ctl_base_of(9) is None)
    ok("0 号 → None", pi.ctl_base_of(0) is None)
    ok("None → None", pi.ctl_base_of(None) is None)
    ok("块基址 = 128 + 128×(n-1) 对全部 1~8 成立",
       all(pi.ctl_base_of(n) == 128 + 128 * (n - 1) for n in range(1, 9)))

    # ---- 7. 区间写法 -------------------------------------------------- #
    print("== 7. 区间写法 ==")
    ok("I1152 起 10 → I1152.0~I1161.7",
       pi.area_span("I", 1152, 10) == "I1152.0 ~ I1161.7")
    ok("Q1152 起 128 → Q1152.0~Q1279.7",
       pi.area_span("Q", 1152, 128) == "Q1152.0 ~ Q1279.7")
    ok("1 字节 → 同一字节的 .0~.7", pi.area_span("I", 256, 1) == "I256.0 ~ I256.7")
    ok("0 字节 → —", pi.area_span("I", 1152, 0) == "—")

    # ---- 8. J0 行认不出 ----------------------------------------------- #
    print("== 8. J0 行认不出 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="", name="漏方向", b=8)), cfg())
    ok("方向空 → J0", "J0" in codes(f))
    ok("J0 文案点出「方向」", "方向" in msgs(f, "J0"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="x", b="abc")), cfg())
    ok("字节数乱写 → J0", "J0" in codes(f))
    ok("J0 文案点出「字节数」", "字节数" in msgs(f, "J0"))
    ok("认不出时不再往下算（不报 J2）", "J2" not in codes(f))

    # ---- 9. J1 条目数 ------------------------------------------------- #
    print("== 9. J1 条目数 ==")
    rows8 = [row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
                 d="输入", name=f"e{i}", b=1) for i in range(8)]
    f, _ = pi.check(load(tmp, *rows8), cfg())
    ok("正好 8 个条目不报 J1", "J1" not in codes(f))
    rows9 = rows8 + [row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
                         d="输入", name="e9", b=1)]
    f, _ = pi.check(load(tmp, *rows9), cfg())
    ok("9 个条目 → J1", "J1" in codes(f))
    ok("J1 文案点出「八个条目」", "八个条目" in msgs(f, "J1"))
    ok("J1 是整台设备的判断（subject 是设备名）",
       [x["subject"] for x in f if x["code"] == "J1"] == ["A"])

    # ---- 10. J2 / J3 总和 --------------------------------------------- #
    print("== 10. J2 / J3 总和 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=100),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=28)), cfg())
    ok("输入正好 128 不报 J2", "J2" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=100),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=29)), cfg())
    ok("输入 129 → J2", "J2" in codes(f))
    ok("J2 文案点出 128", "128" in msgs(f, "J2"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=100),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输出", name="b", b=29)), cfg())
    ok("输出 129 → J3", "J3" in codes(f))
    ok("输入超限时不误报 J3", "J3" not in codes(
        pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
                              d="输入", name="a", b=100),
                        row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
                            d="输入", name="b", b=40)), cfg())[0]))

    # ---- 11. J4 单个传输区 -------------------------------------------- #
    print("== 11. J4 单个传输区 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="大块", b=200)), cfg())
    ok("单个 200 字节 → J4", "J4" in codes(f))
    ok("J4 文案点出「单个传输区」", "单个传输区" in msgs(f, "J4"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="大块", b=128)), cfg())
    ok("单个 128 字节不报 J4（正好吃满）", "J4" not in codes(f))

    # ---- 12. J5 设备侧地址 -------------------------------------------- #
    print("== 12. J5 设备侧地址 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=10,
                                 dev_a="I1152.0")), cfg())
    ok("第一条从 I1152.0 起不报 J5", "J5" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=10,
                                 dev_a="I1200.0")), cfg())
    ok("第一条写 I1200 → J5", "J5" in codes(f))
    ok("J5 文案给出应有地址", "I1152.0" in msgs(f, "J5"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=10,
                                 dev_a="Q1152.0")), cfg())
    ok("方向「输入」却写 Q 区 → J5", "J5" in codes(f))
    ok("J5 文案点出方向不符", "方向是" in msgs(f, "J5"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=10),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=4,
                               dev_a="I1162.0")), cfg())
    ok("第二条接在第一条末尾（I1162）不报 J5", "J5" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=10),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=4,
                               dev_a="I1170.0")), cfg())
    ok("中间留空档 → J5", "J5" in codes(f))

    # ---- 13. J6 越界 -------------------------------------------------- #
    print("== 13. J6 越界 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=100,
                                 dev_a="I1200.0")), cfg())
    ok("I1200 起 100 字节 → J6", "J6" in codes(f))
    ok("J6 文案点出 I1279.7", "I1279.7" in msgs(f, "J6"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=100,
                                 dev_a="I1180.0")), cfg())
    ok("I1180 起 100 字节正好到 I1279.7，不报 J6", "J6" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=100),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=40)), cfg())
    ok("没写地址时由 J2 判，不重复报 J6", "J6" not in codes(f) and "J2" in codes(f))

    # ---- 14. J7 交叉映射（本工具最核心的一条） ------------------------ #
    print("== 14. J7 交叉映射 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="Q128.0")), cfg())
    ok("设备输入配控制器 Q 区 → 不报 J7", "J7" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="I128.0")), cfg())
    ok("设备输入配控制器 I 区 → J7（按「输入对输入」接的典型错法）",
       "J7" in codes(f))
    ok("J7 文案写出 IB128 ↔ QB1152", "IB128" in msgs(f, "J7")
       and "QB1152" in msgs(f, "J7"))
    ok("J7 文案说明「读到的永远是 0」", "永远是 0" in msgs(f, "J7"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=4,
                                 dev_a="Q1152.0", ctl_a="I128.0")), cfg())
    ok("设备输出配控制器 I 区 → 不报 J7", "J7" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=4,
                                 dev_a="Q1152.0", ctl_a="Q128.0")), cfg())
    ok("设备输出配控制器 Q 区 → J7", "J7" in codes(f))

    # ---- 15. J8 偏移 -------------------------------------------------- #
    print("== 15. J8 偏移 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=4, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=8,
                                 dev_a="Q1152.0", ctl_a="I512.0")), cfg())
    ok("偏移都是 0 → 不报 J8", "J8" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=4, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=8,
                                 dev_a="Q1152.0", ctl_a="I516.0")), cfg())
    ok("设备偏移 0 而控制器偏移 4 → J8", "J8" in codes(f))
    ok("J8 置信度是「高度可能」不是「确定」（官方没给偏移图）",
       all(x["confidence"] == "高度可能" for x in f if x["code"] == "J8"))
    f, _ = pi.check(load(tmp, row(dev="A", num=4, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=8,
                                 dev_a="Q1152.0", ctl_a="Q516.0")), cfg())
    ok("控制器侧方向已经反了（J7）时不再叠 J8", "J8" not in codes(f))

    # ---- 16. J9 控制器侧块 -------------------------------------------- #
    print("== 16. J9 控制器侧块 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=2, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="Q300.0")), cfg())
    ok("2 号设备用 Q300（在 256~383 内）不报 J9", "J9" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=2, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="Q400.0")), cfg())
    ok("2 号设备用 Q400（跑到 3 号的块）→ J9", "J9" in codes(f))
    ok("J9 文案给出该编号应有的块", "256" in msgs(f, "J9"))
    f, _ = pi.check(load(tmp, row(dev="A", num=9, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4)), cfg())
    ok("设备编号 9 → J9", "J9" in codes(f))
    ok("编号越界文案点出「不可修改」", "不可修改" in msgs(f, "J9"))
    f, _ = pi.check(load(tmp, row(dev="A", num=8, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="Q1151.0")), cfg())
    ok("8 号设备用 Q1151（块末）不报 J9", "J9" not in codes(f))

    # ---- 17. J10 本地过程映像 ----------------------------------------- #
    print("== 17. J10 本地过程映像 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=2,
                                 dev_a="Q1152.0", ctl_a="I120.0")), cfg())
    ok("控制器侧 I120（<128）→ J10", "J10" in codes(f))
    ok("J10 文案点出「本地过程映像」", "本地过程映像" in msgs(f, "J10"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输出", name="a", b=2,
                                 dev_a="Q1152.0", ctl_a="I128.0")), cfg())
    ok("控制器侧 I128（=128）不报 J10", "J10" not in codes(f))

    # ---- 18. J11 版本门槛 --------------------------------------------- #
    print("== 18. J11 版本门槛 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4)), cfg())
    ok("软件与固件都 V2.5 → 不报 J11", "J11" not in codes(f))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.4",
                                 fw="V2.5", d="输入", name="a", b=4)), cfg())
    ok("软件 V2.4 → J11", "J11" in codes(f))
    ok("J11 文案点出「硬件和软件」", "硬件和软件" in msgs(f, "J11"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.4",
                                 fw="V2.4", d="输入", name="a", b=4)), cfg())
    ok("软件和固件都 V2.4 → 报两条 J11", len([x for x in f if x["code"] == "J11"]) == 2)
    f, blind = pi.check(load(tmp, row(dev="A", num=1, model="ST60",
                                     d="输入", name="a", b=4)), cfg())
    ok("两个版本都没给 → 不报 J11 但报盲区", "J11" not in codes(f))
    ok("盲区文案点出 V2.5 门槛", any("V2.5" in b for b in blind))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.8",
                                 fw="V2.5", d="输入", name="a", b=4)), cfg())
    ok("软件 V2.8 + 固件 V2.5 → 不报 J11（软件可以高）", "J11" not in codes(f))

    # ---- 19. J12 经济型 ----------------------------------------------- #
    print("== 19. J12 经济型 ==")
    for m in ("CR20", "CR30", "CR40", "CR60"):
        f, _ = pi.check(load(tmp, row(dev="A", num=1, model=m, sw="V2.5",
                                     fw="V2.5", d="输入", name="a", b=4)), cfg())
        ok(f"{m} → J12", "J12" in codes(f))
    ok("J12 文案点出「没有以太网端口」", "以太网端口" in msgs(f, "J12"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4)), cfg())
    ok("标准型 ST60 不报 J12", "J12" not in codes(f))
    f, blind = pi.check(load(tmp, row(dev="A", num=1, sw="V2.5", fw="V2.5",
                                     d="输入", name="a", b=4)), cfg())
    ok("没给型号时报盲区而不是放过", any("型号" in b for b in blind))

    # ---- 20. J13 / J14 / J15 角色上限 --------------------------------- #
    print("== 20. J13 / J14 / J15 角色上限 ==")
    base = load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                         fw="V2.5", d="输入", name="a", b=4))
    f, _ = pi.check(base, cfg(upper=1))
    ok("上位控制器 1 台不报 J13", "J13" not in codes(f))
    f, _ = pi.check(base, cfg(upper=2))
    ok("上位控制器 2 台 → J13", "J13" in codes(f))
    ok("J13 文案点出「1 个」", "1 个" in msgs(f, "J13"))
    f, _ = pi.check(base, cfg(lower=8))
    ok("下级设备 8 台不报 J14", "J14" not in codes(f))
    f, _ = pi.check(base, cfg(lower=9))
    ok("下级设备 9 台 → J14", "J14" in codes(f))
    ok("J14 文案点出「下级 IO 设备数为 8」", "为 8" in msgs(f, "J14"))
    f, _ = pi.check(base, cfg(modules=64))
    ok("模块 64 个不报 J15", "J15" not in codes(f))
    f, _ = pi.check(base, cfg(modules=70))
    ok("模块 70 个 → J15", "J15" in codes(f))
    ok("J15 文案把 64 与 8 区分开", "不是智能设备角色的传输区数" in msgs(f, "J15"))

    # ---- 21. J16 没填控制器侧 ----------------------------------------- #
    print("== 21. J16 没填控制器侧 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0")), cfg())
    ok("没填控制器侧地址 → J16", "J16" in codes(f))
    ok("J16 是 INFO 不是 ERROR",
       all(x["severity"] == "INFO" for x in f if x["code"] == "J16"))
    ok("J16 文案给出该编号的块范围", "128~255" in msgs(f, "J16"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0", ctl_a="Q128.0")), cfg())
    ok("填了控制器侧地址就不报 J16", "J16" not in codes(f))

    # ---- 22. J17 区间重叠 --------------------------------------------- #
    print("== 22. J17 区间重叠 ==")
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0"),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输入", name="b", b=4,
                               dev_a="I1154.0")), cfg())
    ok("两条输入落在 I1152 与 I1154 → J17", "J17" in codes(f))
    ok("J17 文案点出「重叠」", "重叠" in msgs(f, "J17"))
    f, _ = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                 fw="V2.5", d="输入", name="a", b=4,
                                 dev_a="I1152.0"),
                           row(dev="A", num=1, model="ST60", sw="V2.5",
                               fw="V2.5", d="输出", name="b", b=4,
                               dev_a="Q1152.0")), cfg())
    ok("输入与输出各占一段（同址不重叠）→ 不报 J17", "J17" not in codes(f))

    # ---- 23. G2 是盲区不是结论 ---------------------------------------- #
    print("== 23. G2 是盲区 ==")
    f, blind = pi.check(load(tmp, row(dev="A", num=1, model="ST32", sw="V3.3",
                                     fw="V3.3", d="输入", name="a", b=4,
                                     dev_a="I1152.0", ctl_a="Q128.0")),
                        cfg(upper=1))
    ok("V3.3 固件 → 报盲区", any("G2" in b for b in blind))
    ok("盲区文案说清「按传统型口径推算」", any("传统型" in b for b in blind))
    ok("G2 不会被当成经济型", "J12" not in codes(f))
    f, blind = pi.check(load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5",
                                     fw="V2.5", d="输入", name="a", b=4,
                                     dev_a="I1152.0", ctl_a="Q128.0")),
                        cfg(upper=1))
    ok("传统型 V2.5 不报 G2 盲区", not any("G2" in b for b in blind))

    # ---- 24. 退出码 --------------------------------------------------- #
    print("== 24. 退出码 ==")
    clean = tmp / "clean.csv"
    clean.write_text(HEADER + "\n" + "\n".join([
        row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
            d="输入", name="状态字", b=10, dev_a="I1152.0", ctl_a="Q128.0"),
        row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
            d="输出", name="控制字", b=10, dev_a="Q1152.0", ctl_a="I128.0"),
    ]) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(clean), "--upper", "1"])
    ok("干净表退 0", rc == 0, f"rc={rc}")
    ok("干净表输出「没有发现问题」", "没有发现问题" in out)
    ok("干净表不因 BOUNDARY 退 2（第十次钉这条）", "没查到（盲区）" not in out)
    ok("BOUNDARY 单独渲染成「边界（永远成立，不算盲区）」",
       "边界（永远成立，不算盲区）" in out)
    rc, _ = run(["check", str(clean)])
    ok("不给 --upper → 退 2（有盲区，不是通过）", rc == 2, f"rc={rc}")
    rc, _ = run(["check", str(clean), "--sw", "abc"])
    ok("版本认不出 → 退 3", rc == 3, f"rc={rc}")
    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在 → 退 3", rc == 3, f"rc={rc}")
    bad = tmp / "bad.csv"
    bad.write_text(HEADER + "\n" + row(dev="A", num=1, model="CR40", sw="V2.4",
                                       fw="V2.4", d="输入", name="a", b=4) + "\n",
                   encoding="utf-8-sig")
    rc, _ = run(["check", str(bad), "--upper", "1"])
    ok("有 ERROR → 退 1", rc == 1, f"rc={rc}")

    # ---- 25. JSON 输出 ------------------------------------------------ #
    print("== 25. JSON 输出 ==")
    rc, out = run(["check", str(clean), "--upper", "1", "--json"])
    payload = json.loads(out)
    ok("JSON 含 rows", "rows" in payload and len(payload["rows"]) == 2)
    ok("JSON 含 findings", payload["findings"] == [])
    ok("JSON 含 blind", payload["blind"] == [])
    ok("JSON 里方向已归一化", {r["dir"] for r in payload["rows"]} == {"输入", "输出"})
    ok("JSON 里地址已解析成元组", payload["rows"][0]["dev_addr"] == ["I", 1152, 0])

    # ---- 26. map / calc / demo 子命令 --------------------------------- #
    print("== 26. map / calc / demo ==")
    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    for token in ("1152", "1279", "IB128", "QB1152", "八个条目", "V2.5",
                  "经济型", "IB1152 寻址范围无效"):
        ok(f"map 里有「{token}」", token in out)
    ok("map 列全 8 个编号块", all(f"{n} 号" in out for n in range(1, 9)))
    rc, out = run(["calc", "--in", "10,4", "--out", "10", "--number", "2"])
    ok("calc 退 0", rc == 0)
    ok("calc 算出输入 #1 的区间", "I1152.0 ~ I1161.7" in out)
    ok("calc 算出输入 #2 接着排", "I1162.0 ~ I1165.7" in out)
    ok("calc 给出条目合计", "3 / 8" in out)
    ok("calc 给出控制器侧块", "I256.0 ~ I265.7" in out)
    ok("calc 强调交叉映射", "交叉" in out)
    rc, out = run(["calc", "--in", "100,40"])
    ok("calc 超限时写「超 12」而不是「余 -12」", "超 12" in out and "余 -" not in out)
    ok("calc 标出超限", "**超限**" in out)
    rc, out = run(["calc"])
    ok("calc 不带参数时给用法", "用法" in out)
    rc, out = run(["calc", "--in", "abc"])
    ok("calc 参数乱写时明确报错", "认不出" in out)
    ok("calc 参数乱写 → 退 3（算不出来就不是成功）", rc == 3, f"rc={rc}")
    rc, out = run(["calc", "--in", "10", "--number", "9"])
    ok("calc 编号越界时说明官方范围", "不在 1~8" in out)
    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 第一行是表头", out.startswith("设备,"))

    # ---- 27. demo 覆盖全部代码 ---------------------------------------- #
    print("== 27. demo 覆盖全部代码 ==")
    demo_csv = tmp / "demo.csv"
    demo_csv.write_text(pi.DEMO, encoding="utf-8")
    rc, out = run(["check", str(demo_csv), "--upper", "1"])
    covered = set(re.findall(r"\[(?:ERROR|WARN|INFO )\] (J\d+)", out))
    want = {c for c in pi.CHECK_CODES if c not in ("J13", "J14", "J15")}
    ok("demo 覆盖 J0~J12 + J16 + J17（J13~J15 来自命令行，不在 CSV 里）",
       want <= covered, f"缺 {sorted(want - covered)}")
    ok("demo 里有 ERROR", "ERROR" in out)
    ok("demo 退 1", rc == 1)
    ok("CHECK_CODES 与源码里实际用到的码一致",
       set(pi.CHECK_CODES) == set(re.findall(r'add\("(J\d+)"', SRC)))
    ok("CHECK_CODES 无重复", len(pi.CHECK_CODES) == len(set(pi.CHECK_CODES)))
    ok("检查码前缀 J 未被其他脚本占用",
       all(not re.search(r'"J\d+"', (ROOT / "scripts" / f).read_text(encoding="utf-8"))
           for f in ("profinet_map.py", "dio_cfg_check.py", "freeport_check.py",
                     "analog_cfg_check.py")))

    # ---- 28. 报告渲染 ------------------------------------------------- #
    print("== 28. 报告渲染 ==")
    rows = load(tmp, row(dev="A", num=1, model="ST60", sw="V2.5", fw="V2.5",
                         d="输入", name="状态字", b=10,
                         dev_a="I1152.0", ctl_a="Q128.0"))
    text = pi.render(rows, [], [])
    ok("渲染含预算表头", "预算与地址" in text)
    ok("渲染含明细表", "传输区明细" in text)
    ok("渲染含官方口径", "官方口径" in text)
    ok("渲染含边界段", "边界（永远成立，不算盲区）" in text)
    ok("渲染里交叉映射写对了方向", "输入(←设备输出)" in text)
    ok("没填地址时明细按累计位置推", "I1152.0 ~ I1161.7" in text)
    ok("_rest 余数为正写「余」", pi._rest(5) == "余 5")
    ok("_rest 余数为负写「超」", pi._rest(-5) == "**超 5**")
    ok("_rest 余数为 0 写「余 0」", pi._rest(0) == "余 0")

    # ---- 29. 文档与源码同步 ------------------------------------------- #
    print("== 29. 文档与源码同步 ==")
    ok("文档存在且提到工具名", "profinet_idev_check.py" in DOC)
    ok("文档给出设备侧基址 1152", "1152" in DOC)
    ok("文档给出设备侧末址 1279", "1279" in DOC)
    ok("文档给出控制器侧基址 128", "128" in DOC)
    ok("文档写清 V2.4 是控制器、V2.5 是设备的分界",
       "V2.4" in DOC and "V2.5" in DOC)
    ok("文档写清交叉映射", "IB128" in DOC and "QB1152" in DOC)
    ok("文档列出全部 18 个检查码", all(f"| {c} |" in DOC for c in pi.CHECK_CODES))
    ok("文档有边界与盲区节", "边界与盲区" in DOC)
    ok("文档把 G2 标成盲区", "G2" in DOC and "盲区" in DOC)
    ok("源码常量与文档一致：PROC_BASE=1152",
       "PROC_BASE = 1152" in SRC and "1152" in DOC)
    ok("源码常量与文档一致：IDEV_BYTES=128",
       "IDEV_BYTES = 128" in SRC and "128" in DOC)
    ok("源码常量与文档一致：MAX_AREAS=8",
       "MAX_AREAS = 8" in SRC and "八个条目" in DOC)
    ok("BOUNDARY 是常量且单独渲染（不是盲区）",
       "BOUNDARY = [" in SRC and "边界（永远成立，不算盲区）" in SRC)
    ok("BOUNDARY 至少 5 条", len(pi.BOUNDARY) >= 5)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
