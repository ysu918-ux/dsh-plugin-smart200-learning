#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_uss_check.py —— USS 指令库调用表核对的回归（纯离线）。

钉九类事：

1. **官方硬数字**：库 **402** 字节 / 每条参数读写缓冲区 **16** 字节 /
   站号 **0~31** / 波特率 **8 档** / 距离 **50 m** / 端口只有 **0 与 1**。
2. **`Type` 只有两个值**：MM3→0，MM4/G110/V20→1；G120 与 S110 官方没给，
   必须落进盲区而不是猜。
3. **Active 是一个 32 位双字**：位号即站地址，`--drives 3,7,11` 算出 `16#888`，
   第 32 号起没有位可放。
4. **参数读写的两条硬约束**：同一时刻只能一个有效（US3）、
   每条 16 字节缓冲区互不冲突也不能压库区（US4 / US5）。
5. **USS_CTRL 一驱动一条**（US6）、站号必须先在 Active 里激活（US7）。
6. **两个端口不能同时做 USS**（US8）。
7. **驱动支持列表**：第三方与 V90 都要报（US12），V90 那条要点到 EPOS。
8. **去重按地址**：十行同址只报一次，不刷屏。
9. **干净表退 0**：永远成立的边界说明**不算盲区**（第二十一次钉这条）。

跑法：python tests/test_uss_check.py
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
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))

import uss_check as us  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "uss.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "uss_check.py").read_text(encoding="utf-8")

COLS = ["名称", "指令", "站号", "端口", "波特率", "驱动系列", "类型", "Active",
        "模式", "库存储区", "库区长度", "缓冲区", "EN条件", "是否在中断",
        "参数号", "下标", "通信距离", "等电位"]
HEADER = ",".join(COLS)
KEY = {"name": "名称", "instr": "指令", "drive": "站号", "port": "端口",
       "baud": "波特率", "family": "驱动系列", "type": "类型", "active": "Active",
       "mode": "模式", "lib_vb": "库存储区", "lib_size": "库区长度",
       "db_ptr": "缓冲区", "en": "EN条件", "in_isr": "是否在中断",
       "param": "参数号", "index": "下标", "dist_m": "通信距离",
       "equipot": "等电位"}


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def msgs(findings: list[dict], code: str) -> str:
    return " / ".join(f["text"] for f in findings if f["code"] == code)


def line(**kw) -> str:
    vals = {c: "" for c in COLS}
    for k, v in kw.items():
        vals[KEY[k]] = str(v)
    return ",".join(vals[c] for c in COLS)


def load(tmp: Path, *rows: str) -> list[dict]:
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    data, err = us.load_rows(p)
    assert not err, err
    return data


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = us.main(argv)
    return rc, buf.getvalue()


# 一组完全合法的调用
INIT = dict(name="初始化", instr="USS_INIT", port=0, baud=38400, active="16#8",
            mode=1, lib_vb="VB2000", en="SM0.1", dist_m=30, equipot="是")
CTRL = dict(name="控制", instr="USS_CTRL", drive=3, port=0, baud=38400,
            family="V20", type=1, lib_vb="VB2000", en="SM0.0",
            dist_m=30, equipot="是")
RPM = dict(name="读频率", instr="USS_RPM_R", drive=3, port=0, baud=38400,
           family="V20", lib_vb="VB2000", db_ptr="&VB100", en="轮询",
           param=21, index=0, dist_m=30, equipot="是")


def main() -> int:  # noqa: C901
    tmp = Path(tempfile.mkdtemp(prefix="usstest_"))

    # ---- 1. 解析 ------------------------------------------------------ #
    print("== 1. 解析 ==")
    check("parse_int 100", us.parse_int("100") == 100)
    check("parse_int 16#8", us.parse_int("16#8") == 8)
    check("parse_int 0x10", us.parse_int("0x10") == 16)
    check("parse_int 空", us.parse_int("") is None)
    check("parse_int 字母", us.parse_int("abc") is None)

    check("parse_dword 16#00000008", us.parse_dword("16#00000008") == 8)
    check("parse_dword 16#FFFFFFFF", us.parse_dword("16#FFFFFFFF") == 4294967295)
    check("parse_dword 越界", us.parse_dword("16#100000000") is None)
    check("parse_dword 负数", us.parse_dword("-1") is None)

    check("parse_bool 是", us.parse_bool("是") is True)
    check("parse_bool 否", us.parse_bool("否") is False)
    check("parse_bool 空", us.parse_bool("") is None)
    check("parse_bool 乱写", us.parse_bool("看情况") is None)

    check("parse_ptr &VB100", us.parse_ptr("&VB100") == (100, True))
    check("parse_ptr VB100 无&", us.parse_ptr("VB100") == (100, False))
    check("parse_ptr &100", us.parse_ptr("&100") == (100, True))
    check("parse_ptr 乱写", us.parse_ptr("abc") == (None, False))

    check("parse_vb VB2000", us.parse_vb("VB2000") == 2000)
    check("parse_vb VW2000", us.parse_vb("VW2000") == 2000)
    check("parse_vb 2000", us.parse_vb("2000") == 2000)
    check("parse_vb 空", us.parse_vb("") is None)

    check("parse_en SM0.0 → always", us.parse_en("SM0.0") == "always")
    check("parse_en 常ON → always", us.parse_en("常ON") == "always")
    check("parse_en SM0.1 → pulse", us.parse_en("SM0.1") == "pulse")
    check("parse_en 沿 → pulse", us.parse_en("上升沿") == "pulse")
    check("parse_en Done 上升沿 → interlock",
          us.parse_en("Done 上升沿") == "interlock")
    check("parse_en 轮询 → interlock", us.parse_en("轮询") == "interlock")
    check("parse_en 空 → unknown", us.parse_en("") == "unknown")
    check("parse_en 乱写 → unknown", us.parse_en("看情况") == "unknown")

    check("norm_family MM440 → MM4", us.norm_family("MM440") == "MM4")
    check("norm_family MM430 → MM4", us.norm_family("MM430") == "MM4")
    check("norm_family MM310 → MM3", us.norm_family("MM310") == "MM3")
    check("norm_family SINAMICS V20 → V20",
          us.norm_family("SINAMICS V20") == "V20")
    check("norm_family 小写 v20 → V20", us.norm_family("v20") == "V20")
    check("norm_family G120", us.norm_family("G120") == "G120")
    check("norm_family V90", us.norm_family("V90") == "V90")
    check("norm_family 汇川 → OTHER", us.norm_family("汇川MD500") == "OTHER")
    check("norm_family MM4系列 → MM?", us.norm_family("MM4系列") == "MM?")
    check("norm_family 空", us.norm_family("") is None)

    check("parse_used VB2000-2402", us.parse_used("VB2000-2402") == [(2000, 2402)])
    check("parse_used 两个区间",
          us.parse_used("VB0-100，VB200") == [(0, 100), (200, 200)])

    # ---- 2. 官方硬数字 ------------------------------------------------ #
    print("\n== 2. 官方硬数字 ==")
    check("库区 402 字节", us.LIB_USS_BYTES == 402)
    check("每条参数读写缓冲区 16 字节", us.DB_BYTES == 16)
    check("站号上限 31", us.DRIVE_MAX == 31)
    check("站号下限 0", us.DRIVE_MIN == 0)
    check("通信距离 50 m", us.MAX_DIST_M == 50)
    check("波特率 8 档", len(us.BAUDS) == 8)
    check("波特率最低 1200", us.BAUDS[0] == 1200)
    check("波特率最高 115200", us.BAUDS[-1] == 115200)
    check("端口只有 0 与 1", us.PORTS == (0, 1))
    check("八条指令", len(us.INSTR) == 8)
    check("六种参数读写", len(us.PARAM_RW) == 6)
    check("USS_RPM_W 在参数读写里", "USS_RPM_W" in us.PARAM_RW)
    check("USS_WPM_R 在参数读写里", "USS_WPM_R" in us.PARAM_RW)
    check("USS_CTRL 不在参数读写里", "USS_CTRL" not in us.PARAM_RW)
    check("USS_INIT 不在参数读写里", "USS_INIT" not in us.PARAM_RW)

    check("Type: MM3 → 0", us.TYPE_OF.get("MM3") == 0)
    check("Type: MM4 → 1", us.TYPE_OF.get("MM4") == 1)
    check("Type: G110 → 1", us.TYPE_OF.get("G110") == 1)
    check("Type: V20 → 1", us.TYPE_OF.get("V20") == 1)
    check("Type: G120 官方没给", "G120" not in us.TYPE_OF)
    check("Type: S110 官方没给", "S110" not in us.TYPE_OF)
    check("G120 在 Type 未知名单里", "G120" in us.TYPE_UNKNOWN)
    check("S110 在 Type 未知名单里", "S110" in us.TYPE_UNKNOWN)

    check("错误码 0~22 共 23 条", len(us.ERR_CODES) == 23)
    check("错误码 0 是无错", us.ERR_CODES[0] == (0, "无错"))
    check("8# 是通讯端口忙",
          us.ERR_CODES[8][1] == "通讯端口正在忙于处理指令")
    check("22 是最后一个码", us.ERR_CODES[-1][0] == 22)

    check("支持列表 6 家", len(us.SUPPORTED) == 6)
    check("支持列表有 V20", "V20" in us.SUPPORTED)
    check("支持列表没有 V90", "V90" not in us.SUPPORTED)
    check("17 个检查码", len(us.CHECK_CODES) == 17)

    # ---- 3. US0 ------------------------------------------------------ #
    print("\n== 3. US0 指令名认不出 ==")
    rows = load(tmp, line(**{**CTRL, "instr": "USS_RPM"}))
    f, _ = us.check(rows)
    check("USS_RPM 缺后缀报 US0", "US0" in codes(f))
    check("USS_RPM 提示后缀", "后缀" in msgs(f, "US0"), msgs(f, "US0"))

    rows = load(tmp, line(**{**CTRL, "instr": "USS_RPM_X"}))
    f, _ = us.check(rows)
    check("USS_RPM_X 报 US0", "US0" in codes(f))
    check("USS_RPM_X 提示 _X 是统称", "_X" in msgs(f, "US0"), msgs(f, "US0"))

    rows = load(tmp, line(**{**CTRL, "instr": "MBUS_MSG"}))
    f, _ = us.check(rows)
    check("MBUS_MSG 报 US0", "US0" in codes(f))

    rows = load(tmp, line(**{**RPM, "db_ptr": "abc"}))
    f, _ = us.check(rows)
    check("缓冲区乱写报 US0", "US0" in codes(f))
    check("缓冲区乱写提示 &VB", "&VB100" in msgs(f, "US0"))

    rows = load(tmp, line(**{**RPM, "instr": "uss_rpm_r"}))
    f, _ = us.check(rows)
    check("小写指令名不报 US0", "US0" not in codes(f))

    # ---- 4. US1 ------------------------------------------------------ #
    print("\n== 4. US1 库存储区不足 402 ==")
    rows = load(tmp, line(**{**INIT, "lib_size": 300}))
    f, _ = us.check(rows)
    check("库区长度 300 报 US1", "US1" in codes(f))
    check("US1 提到 402", "402" in msgs(f, "US1"))

    rows = load(tmp, line(**{**INIT, "lib_size": 402}))
    f, _ = us.check(rows)
    check("库区长度 402 不报 US1", "US1" not in codes(f))

    rows = load(tmp, line(**{**INIT, "lib_vb": "VB8180"}))
    f, _ = us.check(rows, v_size=8192)
    check("VB8180+402 超出 8192 报 US1", "US1" in codes(f))

    rows = load(tmp, line(**{**INIT, "lib_vb": "VB7790"}))
    f, _ = us.check(rows, v_size=8192)
    check("VB7790+402 刚好 8191 不报 US1", "US1" not in codes(f))

    # ---- 5. US2 ------------------------------------------------------ #
    print("\n== 5. US2 库区与程序占用重叠 ==")
    rows = load(tmp, line(**INIT))
    f, _ = us.check(rows, used=[(2000, 2402)])
    check("库区压住程序占用报 US2", "US2" in codes(f))
    check("US2 提到绝对不能重叠", "绝对不能" in msgs(f, "US2"))

    f, _ = us.check(rows, used=[(3000, 3100)])
    check("库区不碰程序占用不报 US2", "US2" not in codes(f))

    # ---- 6. US3 ------------------------------------------------------ #
    print("\n== 6. US3 多条参数读写同时有效 ==")
    rows = load(tmp,
                line(**{**RPM, "name": "读A", "en": "常ON", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "en": "常ON", "db_ptr": "&VB200"}))
    f, _ = us.check(rows)
    check("两条 EN 常通报 US3", "US3" in codes(f))
    check("US3 是 ERROR",
          any(x["severity"] == "ERROR" for x in f if x["code"] == "US3"))
    check("US3 提到 8#", "8#" in msgs(f, "US3"))

    rows = load(tmp,
                line(**{**RPM, "name": "读A", "en": "轮询", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "en": "轮询", "db_ptr": "&VB200"}))
    f, _ = us.check(rows)
    check("两条都轮询不报 US3", "US3" not in codes(f))

    rows = load(tmp,
                line(**{**RPM, "name": "读A", "en": "常ON", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "en": "SM0.1", "db_ptr": "&VB200"}))
    f, _ = us.check(rows)
    check("一条常通一条脉冲报 US3 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "US3"))

    rows = load(tmp, line(**{**RPM, "en": "常ON"}))
    f, _ = us.check(rows)
    check("只有一条参数读写不报 US3", "US3" not in codes(f))

    # ---- 7. US4 ------------------------------------------------------ #
    print("\n== 7. US4 缓冲区两两重叠 ==")
    rows = load(tmp,
                line(**{**RPM, "name": "读A", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "db_ptr": "&VB110"}))
    f, _ = us.check(rows)
    check("100 与 110 重叠报 US4", "US4" in codes(f))
    check("US4 提到 16 字节", "16 字节" in msgs(f, "US4"))

    rows = load(tmp,
                line(**{**RPM, "name": "读A", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "db_ptr": "&VB116"}))
    f, _ = us.check(rows)
    check("100 与 116 刚好不碰不报 US4", "US4" not in codes(f))

    rows = load(tmp,
                line(**{**RPM, "name": "读A", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "db_ptr": "&VB200"}))
    f, _ = us.check(rows)
    check("100 与 200 不报 US4", "US4" not in codes(f))

    rows = load(tmp,
                line(**{**RPM, "name": "读A", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读B", "db_ptr": "&VB100"}),
                line(**{**RPM, "name": "读C", "db_ptr": "&VB100"}))
    f, _ = us.check(rows)
    check("三行同缓冲区 US4 只报 1 条",
          len([x for x in f if x["code"] == "US4"]) == 1,
          f"{len([x for x in f if x['code'] == 'US4'])} 条")

    # ---- 8. US5 ------------------------------------------------------ #
    print("\n== 8. US5 缓冲区落在库区里 ==")
    rows = load(tmp, line(**{**RPM, "lib_vb": "VB2000", "db_ptr": "&VB2010"}))
    f, _ = us.check(rows)
    check("缓冲区压在库区里报 US5", "US5" in codes(f))
    check("US5 提到缓冲区与库区不同", "不同" in msgs(f, "US5"))

    rows = load(tmp, line(**{**RPM, "lib_vb": "VB2000", "db_ptr": "&VB2402"}))
    f, _ = us.check(rows)
    check("2402 已在库区外不报 US5", "US5" not in codes(f))

    # ---- 9. US6 ------------------------------------------------------ #
    print("\n== 9. US6 同站号多条 USS_CTRL ==")
    rows = load(tmp,
                line(**{**INIT}),
                line(**{**CTRL, "name": "控制A"}),
                line(**{**CTRL, "name": "控制B"}))
    f, _ = us.check(rows)
    check("同站号两条 CTRL 报 US6", "US6" in msgs(f, "US6") or "US6" in codes(f))
    check("US6 提到只能调用一次", "只能调用一次" in msgs(f, "US6"))

    rows = load(tmp,
                line(**{**INIT, "active": "16#18"}),
                line(**{**CTRL, "name": "控制A", "drive": 3}),
                line(**{**CTRL, "name": "控制B", "drive": 4}))
    f, _ = us.check(rows)
    check("不同站号不报 US6", "US6" not in codes(f))

    # ---- 10. US7 ----------------------------------------------------- #
    print("\n== 10. US7 站号没在 Active 里激活 ==")
    rows = load(tmp,
                line(**INIT),
                line(**{**CTRL, "drive": 4}))
    f, _ = us.check(rows)
    check("站号 4 没激活报 US7", "US7" in codes(f))
    check("US7 提到 19#", "19#" in msgs(f, "US7"))

    rows = load(tmp, line(**INIT), line(**CTRL))
    f, _ = us.check(rows)
    check("站号 3 已激活不报 US7", "US7" not in codes(f))

    rows = load(tmp, line(**CTRL))
    f, blind = us.check(rows)
    check("没有 USS_INIT 时 US7 落进盲区",
          any("US7" in b for b in blind), " / ".join(blind))

    # ---- 11. US8 ----------------------------------------------------- #
    print("\n== 11. US8 两个端口同时 USS ==")
    rows = load(tmp,
                line(**INIT),
                line(**CTRL),
                line(**{**CTRL, "name": "端口1", "port": 1}))
    f, _ = us.check(rows)
    check("端口 0 与 1 同时用报 US8", "US8" in codes(f))
    check("US8 提到同一时刻只能有一个端口", "只能有一个端口" in msgs(f, "US8"))

    rows = load(tmp, line(**INIT), line(**CTRL))
    f, _ = us.check(rows)
    check("都走端口 0 不报 US8", "US8" not in codes(f))

    # ---- 12. US9 ----------------------------------------------------- #
    print("\n== 12. US9 波特率 ==")
    rows = load(tmp, line(**{**CTRL, "baud": 50000}))
    f, _ = us.check(rows)
    check("50000 报 US9", "US9" in codes(f))
    check("US9 列出 8 档", "115200" in msgs(f, "US9"))

    for b in us.BAUDS:
        rows = load(tmp, line(**{**CTRL, "baud": b}))
        f, _ = us.check(rows)
        check(f"{b} 不报 US9", "US9" not in codes(f))

    # ---- 13. US10 ---------------------------------------------------- #
    print("\n== 13. US10 站号范围 ==")
    rows = load(tmp, line(**{**CTRL, "drive": 40}))
    f, _ = us.check(rows)
    check("站号 40 报 US10", "US10" in codes(f))
    check("US10 提到 0~31", "0~31" in msgs(f, "US10"))

    rows = load(tmp, line(**{**INIT, "active": "16#FFFFFFFF"}),
                line(**{**CTRL, "drive": 31}))
    f, _ = us.check(rows)
    check("站号 31 不报 US10", "US10" not in codes(f))

    # ---- 14. US11 ---------------------------------------------------- #
    print("\n== 14. US11 Type 与系列 ==")
    rows = load(tmp, line(**{**CTRL, "family": "MM3", "type": 1}))
    f, _ = us.check(rows)
    check("MM3 填 Type=1 报 US11", "US11" in codes(f))
    check("US11 说 MM3 该是 0", "应该是 0" in msgs(f, "US11"))

    rows = load(tmp, line(**{**CTRL, "family": "MM3", "type": 0}))
    f, _ = us.check(rows)
    check("MM3 填 Type=0 不报 US11", "US11" not in codes(f))

    rows = load(tmp, line(**{**CTRL, "family": "V20", "type": 0}))
    f, _ = us.check(rows)
    check("V20 填 Type=0 报 US11", "US11" in codes(f))

    rows = load(tmp, line(**{**CTRL, "family": "G120", "type": 5}))
    f, blind = us.check(rows)
    check("G120 不报 US11（官方没给值）", "US11" not in codes(f))
    check("G120 落进盲区", any("G120" in b for b in blind), " / ".join(blind))

    # ---- 15. US12 ---------------------------------------------------- #
    print("\n== 15. US12 驱动支持列表 ==")
    rows = load(tmp, line(**{**CTRL, "family": "汇川MD500"}))
    f, _ = us.check(rows)
    check("第三方变频器报 US12", "US12" in codes(f))
    check("US12 提到不能第三方", "第三方" in msgs(f, "US12"))

    rows = load(tmp, line(**{**CTRL, "family": "V90"}))
    f, _ = us.check(rows)
    check("V90 报 US12", "US12" in codes(f))
    check("V90 那条点到 EPOS", "EPOS" in msgs(f, "US12"))

    rows = load(tmp, line(**{**CTRL, "family": "MM4系列"}))
    f, _ = us.check(rows)
    check("MM 型号不全报 US12", "US12" in codes(f))
    check("MM 型号不全是 WARN",
          any(x["severity"] == "WARN" for x in f if x["code"] == "US12"))

    for fam in ("V20", "MM440", "G110", "G120", "S110"):
        rows = load(tmp, line(**{**CTRL, "family": fam, "type": 1}))
        f, _ = us.check(rows)
        check(f"{fam} 不报 US12", "US12" not in codes(f))

    # ---- 16. US13 / US14 --------------------------------------------- #
    print("\n== 16. US13 / US14 调用条件 ==")
    rows = load(tmp, line(**{**INIT, "en": "常ON"}))
    f, _ = us.check(rows)
    check("USS_INIT 常通报 US13", "US13" in codes(f))
    check("US13 提到一个周期", "一个周期" in msgs(f, "US13"))

    rows = load(tmp, line(**INIT))
    f, _ = us.check(rows)
    check("USS_INIT 用 SM0.1 不报 US13", "US13" not in codes(f))

    rows = load(tmp, line(**{**CTRL, "en": "SM0.1"}))
    f, _ = us.check(rows)
    check("USS_CTRL 的 EN 是 SM0.1 报 US14", "US14" in codes(f))
    check("US14 提到 SM0.0", "SM0.0" in msgs(f, "US14"))

    rows = load(tmp, line(**CTRL))
    f, _ = us.check(rows)
    check("USS_CTRL 用 SM0.0 不报 US14", "US14" not in codes(f))

    # ---- 17. US15 / US16 --------------------------------------------- #
    print("\n== 17. US15 / US16 物理层 ==")
    rows = load(tmp, line(**{**CTRL, "dist_m": 120}))
    f, _ = us.check(rows)
    check("120 m 报 US15", "US15" in codes(f))
    check("US15 提到中继器", "中继器" in msgs(f, "US15"))

    rows = load(tmp, line(**{**CTRL, "dist_m": 50}))
    f, _ = us.check(rows)
    check("50 m 不报 US15", "US15" not in codes(f))

    rows = load(tmp, line(**{**CTRL, "equipot": "否"}))
    f, _ = us.check(rows)
    check("没做等电位报 US16", "US16" in codes(f))
    check("US16 提到传感器电源 M 端", "M 端" in msgs(f, "US16"))

    rows = load(tmp, line(**{**CTRL, "equipot": "是"}))
    f, _ = us.check(rows)
    check("做了等电位不报 US16", "US16" not in codes(f))

    rows = load(tmp, line(**{**CTRL, "dist_m": "", "equipot": ""}))
    f, blind = us.check(rows)
    check("没有距离列落进盲区", any("距离" in b for b in blind), " / ".join(blind))
    check("没有等电位列落进盲区",
          any("等电位" in b for b in blind), " / ".join(blind))

    rows = load(tmp, line(**{**CTRL, "in_isr": "是"}))
    f, blind = us.check(rows)
    check("USS 放中断里落进盲区", any("中断" in b for b in blind), " / ".join(blind))

    # ---- 18. 去重 ---------------------------------------------------- #
    print("\n== 18. 去重按地址 ==")
    rows = load(tmp,
                line(**{**INIT, "name": "初始化A"}),
                line(**{**CTRL, "name": "控制B"}),
                line(**{**RPM, "name": "读C"}),
                line(**{**RPM, "name": "读D", "db_ptr": "&VB100"}))
    f, _ = us.check(rows, used=[(2000, 2402)])
    check("三行同库区 US2 只报 1 条",
          len([x for x in f if x["code"] == "US2"]) == 1,
          f"{len([x for x in f if x['code'] == 'US2'])} 条")
    check("两行同缓冲区 US4 只报 1 条",
          len([x for x in f if x["code"] == "US4"]) == 1,
          f"{len([x for x in f if x['code'] == 'US4'])} 条")

    rows = load(tmp, *[line(**{**CTRL, "name": f"控制{i}"}) for i in range(5)])
    f, _ = us.check(rows)
    check("五条同站号 CTRL 的 US6 只报 1 条",
          len([x for x in f if x["code"] == "US6"]) == 1,
          f"{len([x for x in f if x['code'] == 'US6'])} 条")

    # ---- 19. 干净表与退出码 ------------------------------------------ #
    print("\n== 19. 干净表与退出码 ==")
    rows = load(tmp, line(**INIT), line(**CTRL), line(**RPM))
    f, blind = us.check(rows, v_size=8192, used=[(3000, 3100)])
    check("干净表没有 findings", not f, " / ".join(x["text"] for x in f))
    check("干净表没有盲区", not blind, " / ".join(blind))

    p = tmp / "clean.csv"
    p.write_text(HEADER + "\n" + "\n".join([
        line(**INIT), line(**CTRL), line(**RPM)]) + "\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p), "--v-size", "8192", "--used", "VB3000-3100"])
    check("干净表退 0", rc == 0, f"rc={rc}")
    check("干净表输出没查出问题", "没查出问题" in out)

    rc, out = run(["check", str(p), "--v-size", "8192"])
    check("缺 --used 时退 2", rc == 2, f"rc={rc}")
    check("缺 --used 时说不是通过", "不是通过" in out)

    rc, out = run(["check", str(tmp / "没有这个文件.csv")])
    check("文件不存在退 3", rc == 3, f"rc={rc}")

    p2 = tmp / "bad.csv"
    p2.write_text("名称,波特率\nA,9600\n", encoding="utf-8-sig")
    rc, out = run(["check", str(p2)])
    check("缺指令列退 3", rc == 3, f"rc={rc}")

    rc, out = run(["check", str(p), "--v-size", "八K"])
    check("--v-size 乱写退 3", rc == 3, f"rc={rc}")

    rc, out = run(["check", str(p), "--used", "乱写"])
    check("--used 乱写退 3", rc == 3, f"rc={rc}")

    # ---- 20. demo 全覆盖 --------------------------------------------- #
    print("\n== 20. demo 全覆盖 ==")
    p3 = tmp / "demo.csv"
    p3.write_text(us.DEMO, encoding="utf-8")
    rows, err = us.load_rows(p3)
    check("demo 能读进来", not err, err)
    f, blind = us.check(rows, v_size=8192, used=[(2000, 2402)])
    got = codes(f)
    check("demo 触发 17 个码", len(got) == 17, f"只有 {sorted(got)}")
    check("demo 退 1", run(["check", str(p3), "--v-size", "8192",
                            "--used", "VB2000-2402"])[0] == 1)

    # ---- 21. active 子命令 ------------------------------------------- #
    print("\n== 21. active 子命令 ==")
    rc, out = run(["active", "--drives", "3,7,11"])
    check("3,7,11 算出 16#00000888", "16#00000888" in out, out[:200])
    check("3,7,11 十进制 2184", "2184" in out)
    check("active 退 0", rc == 0)

    rc, out = run(["active", "--drives", "3"])
    check("站号 3 算出 16#00000008", "16#00000008" in out, out[:200])

    rc, out = run(["active", "--active", "16#8"])
    check("反解 16#8 → 站号 3", "激活的站号：3" in out, out[:300])

    rc, out = run(["active", "--active", "16#FFFFFFFF"])
    check("反解 16#FFFFFFFF → 32 个站", out.count("激活") >= 32, out[:200])

    rc, out = run(["active", "--drives", "40"])
    check("站号 40 被忽略并提示", "超出 0~31" in out, out[:300])

    rc, out = run(["active", "--active", "16#100000000"])
    check("Active 越界退 3", rc == 3, f"rc={rc}")

    rc, out = run(["active"])
    check("active 什么都不给退 3", rc == 3, f"rc={rc}")

    # ---- 22. map ----------------------------------------------------- #
    print("\n== 22. map ==")
    rc, out = run(["map"])
    check("map 退 0", rc == 0)
    check("map 写 402", "402" in out)
    check("map 写 16 字节", "16 字节" in out)
    check("map 写 0~31", "0~31" in out)
    check("map 写 50 m", "50 m" in out)
    check("map 列八条指令", out.count("USS_") >= 9)
    check("map 有 17 个码", all(c in out for c in us.CHECK_CODES))
    check("map 说 G120 没给 Type", "G120 与 S110 官方这一页没给" in out)
    check("map 说 V90 走 EPOS", "V90 走 PROFINET 的 EPOS" in out)
    check("map 说 8# 端口忙", "通讯端口正在忙于处理指令" in out)
    check("map 标了 observed", "observed" in out)

    # ---- 23. BOUNDARY 约束 ------------------------------------------- #
    print("\n== 23. BOUNDARY 约束 ==")
    check("BOUNDARY 里没有裸「盲区」二字",
          not [b for b in us.BOUNDARY if "盲区" in b],
          str([b for b in us.BOUNDARY if "盲区" in b]))
    check("BOUNDARY 里没有 markdown 粗体",
          not [b for b in us.BOUNDARY if "**" in b],
          str([b for b in us.BOUNDARY if "**" in b]))
    check("BOUNDARY 至少 8 条", len(us.BOUNDARY) >= 8, f"{len(us.BOUNDARY)} 条")
    check("BOUNDARY 写 402", any("402" in b for b in us.BOUNDARY))
    check("BOUNDARY 写 16 字节", any("16 字节" in b for b in us.BOUNDARY))
    check("BOUNDARY 写 0~31", any("0~31" in b for b in us.BOUNDARY))
    check("BOUNDARY 写第三方走 Modbus", any("Modbus" in b for b in us.BOUNDARY))
    check("BOUNDARY 写错误码标 observed", any("observed" in b for b in us.BOUNDARY))

    # ---- 24. JSON 输出 ----------------------------------------------- #
    print("\n== 24. JSON 输出 ==")
    rc, out = run(["check", str(p3), "--v-size", "8192",
                   "--used", "VB2000-2402", "--json"])
    try:
        obj = json.loads(out)
        ok = True
    except json.JSONDecodeError as e:
        obj, ok = {}, False
        print(f"  JSON 解析失败：{e}")
    check("JSON 能解析", ok)
    check("JSON 有 findings", isinstance(obj.get("findings"), list))
    check("JSON 有 blind", isinstance(obj.get("blind"), list))
    check("JSON 有 boundary", isinstance(obj.get("boundary"), list))
    check("JSON 有 17 个码", len(obj.get("codes", [])) == 17)
    check("JSON 的 rows 有 23 条", len(obj.get("rows", [])) == 23,
          f"{len(obj.get('rows', []))} 条")

    # ---- 25. 文档与代码一致 ------------------------------------------ #
    print("\n== 25. 文档与代码一致 ==")
    for c in us.CHECK_CODES:
        check(f"文档里有 {c}", c in DOC)
        check(f"源码里有 {c}", c in SRC)
    for num in ("402", "16", "31", "50", "1200", "115200", "8#", "19#"):
        check(f"文档写明 {num}", num in DOC)
    check("文档写明 Type 只有两个值", "0` = MM 3" in DOC or "MM 3 系列" in DOC)
    check("文档写明 G120/S110 没给 Type", "G120 与 S110 官方这一页没给" in DOC)
    check("文档写明 Active 是 32 位双字", "32 位双字" in DOC)
    check("文档写明 16#00000888", "16#00000888" in DOC)
    check("文档写明支持列表", "MicroMaster 3" in DOC or "MM3" in DOC)
    check("文档写明 V90 走 EPOS", "EPOS" in DOC)
    check("文档有来源分级", "official" in DOC and "observed" in DOC
          and "inferred" in DOC)
    check("文档有盲区小节", "盲区" in DOC)
    check("文档有工具分工", "工具分工" in DOC)
    check("文档写退出码 2 不是通过", "不是通过" in DOC)
    check("文档长度像话", len(DOC) > 6000, f"{len(DOC)} 字符")

    # ---- 汇总 -------------------------------------------------------- #
    missing = [c for c in us.CHECK_CODES if c not in SEEN]
    check(f"每个 US 代码都被至少一个用例触发过（缺 {missing}）", not missing)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
