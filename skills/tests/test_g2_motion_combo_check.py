#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_g2_motion_combo_check.py — G2 运动控制组态合法性核对的回归。

钉九类事：

1. **五条官方「不支持」逐条可达**：IRT 轴不进轴组（在 `g2_motion_res_check.py` R8，
   本工具**不重复判**）、PTO↔IRT 不能同步（K3）、RT 伺服不能跑 `MC_*`（K1）、
   本机不能作 IRT 从站（K2）、IRT 轴报文只能是 5/105（K4）+ 伺服必须支持 DSC（K5）
   + 首编码器要求（K6）。
2. **K3 与 K8 的分工**：`{PTO, IRT}` 这一对是官方明确的（K3，ERROR）；
   其他跨类型（虚拟↔PTO 等）官方没说过（K8，WARN）。**不能一律报 K3**。
3. **同类型同步不判死**：`PTO↔PTO`、`IRT↔IRT` 不报 K3/K8——这是按读法 A 判的代价，
   写进测试钉住，避免以后有人「顺手加严」把正文与 FAQ 的矛盾带回来。
4. **RT 轴无功能时不报 K1**：K1 判的是「RT + 运动控制指令」，不是「RT 本身有错」。
5. **IRT 轴缺字段是盲区不是错误**：没填 DSC / 报文 / 首编码器时，K5/K6/K4 不判，
   落进 blind，退出码 2（**不是通过**）。
6. **十一条码逐条可达**（K0~K10）。
7. **四种退出码**，且**干净表退 0**：永远成立的边界说明不算盲区（第十八次钉这条）。
8. **变异测试**：把「本机可作 IRT 从站」翻成 True，K2 必须消失。
9. **参考页与源码一致**：五条不支持、K 系列、inferred 标记都要对得上。

跑法：python tests/test_g2_motion_combo_check.py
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
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import g2_motion_combo_check as g2  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
DOC = (ROOT / "references" / "g2-motion-combo.md").read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "g2_motion_combo_check.py").read_text(encoding="utf-8")

HEADER = "轴号,轴类型,网络角色,固件,伺服DSC,报文号,首编码器,功能,主轴"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def row(line: int, no: str, axis: str, role: str = "控制器", fw: str = "V3.2",
        dsc: str = "", msg: str = "", enc: str = "",
        func: str = "", master: str = "") -> dict:
    return g2.build_entry(line, no, axis, role, fw, dsc, msg, enc, func, master)


def an(entries: list[dict], fw=None) -> list[dict]:
    findings, _ = g2.analyze(entries, fw)
    SEEN.update(f["code"] for f in findings)
    return findings


def abl(entries: list[dict], fw=None) -> list[str]:
    _, blind = g2.analyze(entries, fw)
    return blind


def codes(findings: list[dict]) -> set[str]:
    SEEN.update(f["code"] for f in findings)
    return {f["code"] for f in findings}


def of(findings: list[dict], code: str) -> list[dict]:
    return [f for f in findings if f["code"] == code]


def text_of(findings: list[dict], code: str) -> str:
    return "\n".join(f["msg"] + " " + f.get("hint", "") for f in of(findings, code))


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = g2.main(argv)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="g2combo_"))

    # ---------------------------------------------------------------- 一、常量
    ok("**轴类型 5 种**", len(g2.AXIS_TYPES) == 5)
    ok("含 PTO", "PTO" in g2.AXIS_TYPES)
    ok("含 IRT", "IRT" in g2.AXIS_TYPES)
    ok("含 RT", "RT" in g2.AXIS_TYPES)
    ok("含 虚拟", "虚拟" in g2.AXIS_TYPES)
    ok("含 编码器", "编码器" in g2.AXIS_TYPES)
    ok("**六项运动控制功能**", len(g2.MC_FUNCS) == 6)
    ok("功能表与 MC_FUNCS 一致", set(g2.MC_FUNCS) == set(g2.FUNCS))
    ok("**同步类功能只有齿轮与凸轮**", g2.SYNC_FUNCS == ("齿轮", "凸轮"))
    ok("**IRT 主报文只有 5 与 105**", g2.IRT_MESSAGES == (5, 105))
    ok("**本机不可作 IRT 从站**", g2.ROLE_IRT_SLAVE_OK is False)
    ok("IRT 轴从 V3.2 起", g2.FW_IRT_FROM == (3, 2))
    ok("V3.2 不可降级被记下", g2.FW_V32_IRREVERSIBLE == "V3.2")

    # ---------------------------------------------------------------- 二、归一化
    ok("'IRT' → IRT", g2.norm_axis("IRT") == "IRT")
    ok("'irt轴' → IRT", g2.norm_axis("irt轴") == "IRT")
    ok("'脉冲轴' → PTO", g2.norm_axis("脉冲轴") == "PTO")
    ok("'脉冲' → PTO", g2.norm_axis("脉冲") == "PTO")
    ok("'VIRT' → 虚拟", g2.norm_axis("VIRT") == "虚拟")
    ok("'ENC' → 编码器", g2.norm_axis("ENC") == "编码器")
    ok("'XYZ' → None", g2.norm_axis("XYZ") is None)
    ok("空串 → None", g2.norm_axis("") is None)
    ok("'控制器' → 控制器", g2.norm_role("控制器") == "控制器")
    ok("'IO控制器' → 控制器", g2.norm_role("IO控制器") == "控制器")
    ok("'I-device' → 智能设备", g2.norm_role("I-device") == "智能设备")
    ok("'从站' → 从站", g2.norm_role("从站") == "从站")
    ok("'未知角色' → None", g2.norm_role("未知角色") is None)
    f, e = g2.parse_funcs("定位+齿轮")
    ok("'定位+齿轮' → 两项", f == ["定位", "齿轮"] and e is None)
    f, e = g2.parse_funcs("定位、齿轮、凸轮")
    ok("中文顿号也能分", f == ["定位", "齿轮", "凸轮"] and e is None)
    f, e = g2.parse_funcs("定位+乱写")
    ok("认不出的功能报错", e is not None and "乱写" in e)
    f, e = g2.parse_funcs("")
    ok("空功能 → 空表", f == [] and e is None)
    f, e = g2.parse_funcs("定位+定位")
    ok("重复功能去重", f == ["定位"])
    ok("'是' → True", g2.parse_bool("是") is True)
    ok("'否' → False", g2.parse_bool("否") is False)
    ok("空 → None（未填）", g2.parse_bool("") is None)
    ok("'报文5' → 5", g2.parse_msg("报文5")[0] == 5)
    ok("'105号报文' → 105", g2.parse_msg("105号报文")[0] == 105)
    ok("'abc' → 报错", g2.parse_msg("abc")[1] is not None)
    ok("'V3.2' → (3,2)", g2.parse_fw("V3.2") == (3, 2))
    ok("'3.2' → (3,2)", g2.parse_fw("3.2") == (3, 2))
    ok("'A3' → 轴号 3", g2.parse_axis_no("A3")[0] == 3)

    # ---------------------------------------------------------------- 三、K0
    f = an([row(2, "1", "XYZ", func="定位")])
    ok("**K0：轴类型认不出**", "K0" in codes(f))
    ok("K0 给出可选轴类型", "PTO" in text_of(f, "K0") and "IRT" in text_of(f, "K0"))
    f = an([row(2, "1", "PTO", role="乱写", func="定位")])
    ok("K0：网络角色认不出", "K0" in codes(f))
    f = an([row(2, "1", "PTO", func="乱写")])
    ok("K0：功能认不出", "K0" in codes(f))
    f = an([row(2, "1", "IRT", dsc="是", msg="abc", enc="是", func="定位")])
    ok("K0：报文号认不出", "K0" in codes(f))

    # ---------------------------------------------------------------- 四、K1 RT
    f = an([row(2, "1", "RT", func="定位")])
    ok("**K1：RT + 定位 → 不支持**", "K1" in codes(f))
    ok("K1 引官方原话「epos」", "epos" in text_of(f, "K1"))
    ok("K1 指出要组到 IRT 网络", "IRT 网络" in text_of(f, "K1"))
    for fn in g2.MC_FUNCS:
        f = an([row(2, "1", "RT", func=fn)])
        ok(f"K1：RT + {fn} 也报", "K1" in codes(f))
    f = an([row(2, "1", "RT", func="")])
    ok("**RT 无功能时不报 K1**（K1 判的是组合，不是 RT 本身）", "K1" not in codes(f))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位")])
    ok("IRT + 定位不报 K1", "K1" not in codes(f))
    f = an([row(2, "1", "PTO", func="定位")])
    ok("PTO + 定位不报 K1", "K1" not in codes(f))

    # ---------------------------------------------------------------- 五、K2 从站
    f = an([row(2, "1", "IRT", role="从站", dsc="是", msg="5", enc="是", func="定位")])
    ok("**K2：本机作 IRT 从站 → 不支持**", "K2" in codes(f))
    ok("K2 指出能做控制器与智能设备", "智能设备" in text_of(f, "K2"))
    f = an([row(2, "1", "PTO", role="从站", func="定位")])
    ok("K2 与轴类型无关：PTO 轴填从站也报", "K2" in codes(f))
    f = an([row(2, "1", "IRT", role="智能设备", dsc="是", msg="5", enc="是", func="定位")])
    ok("**智能设备角色不报 K2**（那是允许的）", "K2" not in codes(f))
    f = an([row(2, "1", "IRT", role="控制器", dsc="是", msg="5", enc="是", func="定位")])
    ok("控制器角色不报 K2", "K2" not in codes(f))

    # ---------------------------------------------------------------- 六、K3 跨类型
    f = an([row(2, "1", "PTO", func="定位"),
            row(3, "2", "IRT", dsc="是", msg="5", enc="是", func="定位+齿轮", master="1")])
    ok("**K3：IRT 跟随 PTO 做齿轮 → 不支持**", "K3" in codes(f))
    ok("K3 引官方 FAQ 原文", "脉冲轴和 IRT 轴" in text_of(f, "K3"))
    ok("K3 给出两条出路（都 PTO 或都 IRT）", "两根都做" in text_of(f, "K3"))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位"),
            row(3, "2", "PTO", func="凸轮", master="1")])
    ok("K3：PTO 跟随 IRT 做凸轮也报", "K3" in codes(f))
    # 同类型不判死
    f = an([row(2, "1", "PTO", func="定位"),
            row(3, "2", "PTO", func="齿轮", master="1")])
    ok("**PTO↔PTO 同步不报 K3**（读法 A 的代价，钉住）", "K3" not in codes(f))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位"),
            row(3, "2", "IRT", dsc="是", msg="5", enc="是", func="齿轮", master="1")])
    ok("**IRT↔IRT 同步不报 K3**", "K3" not in codes(f))

    # ---------------------------------------------------------------- 七、K8 其他跨类型
    f = an([row(2, "1", "PTO", func="定位"),
            row(3, "2", "虚拟", func="凸轮", master="1")])
    ok("**K8：虚拟跟随 PTO → 官方未明说，WARN**", "K8" in codes(f))
    ok("K8 是 WARN 不是 ERROR", all(x["severity"] == "WARN" for x in of(f, "K8")))
    ok("**虚拟↔PTO 不报 K3**（只有 PTO↔IRT 那一对才报 K3）", "K3" not in codes(f))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位"),
            row(3, "2", "编码器", func="齿轮", master="1")])
    ok("K8：编码器轴参与同步也标盲区", "K8" in codes(f))

    # ---------------------------------------------------------------- 八、K9 主从配对
    f = an([row(2, "8", "PTO", func="齿轮", master="8")])
    ok("**K9：主轴填自己**", "K9" in codes(f))
    ok("K9 指出自同步没意义", "自己" in text_of(f, "K9"))
    f = an([row(2, "9", "PTO", func="齿轮", master="99")])
    ok("**K9：主轴号不存在**", "K9" in codes(f))
    ok("K9 指出主轴也要占轴资源", "轴资源" in text_of(f, "K9"))
    f = an([row(2, "1", "PTO", func="定位")])
    ok("非同步功能不查主从", "K9" not in codes(f))

    # ---------------------------------------------------------------- 九、K4/K5/K6 IRT 门槛
    f = an([row(2, "1", "IRT", dsc="是", msg="3", enc="是", func="定位")])
    ok("**K4：报文 3 不是 5/105**", "K4" in codes(f))
    ok("K4 列出 1/3/102 也不行", "102" in text_of(f, "K4"))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位")])
    ok("报文 5 不报 K4", "K4" not in codes(f))
    f = an([row(2, "1", "IRT", dsc="是", msg="105", enc="是", func="定位")])
    ok("报文 105 不报 K4", "K4" not in codes(f))

    f = an([row(2, "1", "IRT", dsc="否", msg="5", enc="是", func="定位")])
    ok("**K5：伺服不支持 DSC**", "K5" in codes(f))
    ok("K5 指出两边都堵死", "epos" in text_of(f, "K5"))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位")])
    ok("支持 DSC 不报 K5", "K5" not in codes(f))

    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="否", func="定位")])
    ok("**K6：用了 DSC 但首编码器不符**", "K6" in codes(f))
    ok("K6 引官方原文", "报文中的第一个编码器" in text_of(f, "K6"))
    f = an([row(2, "1", "IRT", dsc="否", msg="5", enc="否", func="定位")])
    ok("**不支持 DSC 时不报 K6**（K6 只在 DSC 成立时才相关）", "K6" not in codes(f))

    # ---------------------------------------------------------------- 十、K7 扭矩
    f = an([row(2, "1", "PTO", func="扭矩")])
    ok("**K7：扭矩用在非 IRT 轴**", "K7" in codes(f))
    ok("K7 是 WARN", all(x["severity"] == "WARN" for x in of(f, "K7")))
    ok("K7 引三条扭矩指令", "MC_TorqueControl" in text_of(f, "K7"))
    f = an([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="扭矩")])
    ok("IRT + 扭矩不报 K7", "K7" not in codes(f))
    f = an([row(2, "1", "虚拟", func="扭矩")])
    ok("虚拟轴 + 扭矩也报 K7", "K7" in codes(f))

    # ---------------------------------------------------------------- 十一、K10 汇总
    f = an([row(2, "1", "PTO", func="定位"),
            row(3, "2", "IRT", dsc="是", msg="5", enc="是", func="定位")])
    ok("**K10 汇总总是有**", "K10" in codes(f))
    ok("K10 是 INFO", all(x["severity"] == "INFO" for x in of(f, "K10")))
    ok("K10 报轴数与 IRT 根数", "2 根轴" in text_of(f, "K10") and "1 根 IRT" in text_of(f, "K10"))
    ok("K10 按类型与功能分类", "按轴类型" in text_of(f, "K10"))
    f = an([row(2, "1", "PTO", fw="V3.2", func="定位")], fw=(3, 2))
    ok("**K10 在 V3.2 时提醒不可降级**", "不能降级" in text_of(f, "K10"))
    f = an([row(2, "1", "PTO", fw="V3.3", func="定位")], fw=(3, 3))
    ok("V3.3 时不提不可降级", "不能降级" not in text_of(f, "K10"))

    # ---------------------------------------------------------------- 十二、盲区
    b = abl([row(2, "1", "IRT", msg="5", enc="是", func="定位")])
    ok("**IRT 缺 DSC → 盲区**", any("伺服DSC" in x for x in b))
    b = abl([row(2, "1", "IRT", dsc="是", enc="是", func="定位")])
    ok("**IRT 缺报文号 → 盲区**", any("报文号" in x for x in b))
    b = abl([row(2, "1", "IRT", dsc="是", msg="5", func="定位")])
    ok("**DSC 成立但缺首编码器 → 盲区**", any("首编码器" in x for x in b))
    b = abl([row(2, "1", "IRT", dsc="是", msg="5", enc="是", func="定位")])
    ok("三项都填了 → 无盲区", b == [])
    b = abl([row(2, "1", "PTO", func="定位")])
    ok("PTO 轴不产生 IRT 类盲区", b == [])

    # ---------------------------------------------------------------- 十三、CSV 读表
    p = tmp / "t.csv"
    p.write_text(HEADER + "\n1,PTO,控制器,V3.2,,,,定位,\n", encoding="utf-8-sig")
    data, err = g2.load_rows(p)
    ok("CSV 能读", err is None and len(data) == 1)
    ok("读到轴号与类型", data[0]["no"] == 1 and data[0]["axis"] == "PTO")
    p2 = tmp / "gbk.csv"
    p2.write_bytes((HEADER + "\n1,PTO,控制器,V3.2,,,,定位,\n").encode("gbk"))
    data, err = g2.load_rows(p2)
    ok("**GBK 编码的 CSV 能读**", err is None and len(data) == 1)
    p3 = tmp / "bad.csv"
    p3.write_text("甲,乙\n1,2\n", encoding="utf-8")
    _, err = g2.load_rows(p3)
    ok("缺必需列时报错", err is not None and "轴类型" in err)
    _, err = g2.load_rows(tmp / "nope.csv")
    ok("文件不存在报错", err is not None and "不存在" in err)
    p4 = tmp / "onlyhead.csv"
    p4.write_text(HEADER + "\n", encoding="utf-8")
    _, err = g2.load_rows(p4)
    ok("只有表头报错", err is not None and "数据行" in err)
    p5 = tmp / "mini.csv"
    p5.write_text("轴号,轴类型,功能\n1,PTO,定位\n", encoding="utf-8")
    data, err = g2.load_rows(p5)
    ok("**只给三列必需列也能读**", err is None and len(data) == 1)

    # ---------------------------------------------------------------- 十四、退出码
    okc = tmp / "ok.csv"
    okc.write_text(HEADER + "\n1,PTO,控制器,V3.2,,,,定位,\n"
                   "2,IRT,控制器,V3.2,是,5,是,定位,\n", encoding="utf-8")
    rc, out = run(["check", str(okc)])
    ok("**干净表退 0**", rc == 0, f"退出码 {rc}")
    ok("干净表输出「没查出问题」", "没查出问题" in out)
    ok("**干净表不会因为有 BOUNDARY 就退 2**", rc != 2)

    badcsv = tmp / "bad2.csv"
    badcsv.write_text(HEADER + "\n1,RT,控制器,V3.2,,,,定位,\n", encoding="utf-8")
    rc, _ = run(["check", str(badcsv)])
    ok("有 ERROR 退 1", rc == 1, f"退出码 {rc}")

    blcsv = tmp / "bl.csv"
    blcsv.write_text(HEADER + "\n1,IRT,控制器,V3.2,,,,定位,\n", encoding="utf-8")
    rc, _ = run(["check", str(blcsv)])
    ok("**有盲区退 2**", rc == 2, f"退出码 {rc}")

    rc, _ = run(["check", str(tmp / "nope.csv")])
    ok("文件不存在退 3", rc == 3)
    rc, _ = run(["calc"])
    ok("calc 不给 --type 退 3", rc == 3)
    rc, _ = run(["calc", "--type", "XYZ"])
    ok("calc 轴类型错退 3", rc == 3)
    rc, _ = run(["calc", "--type", "IRT", "--func", "定位", "--dsc", "是", "--msg", "5",
                 "--first-enc", "是"])
    ok("calc 干净配置退 0", rc == 0, f"退出码 {rc}")
    rc, _ = run(["calc", "--type", "RT", "--func", "定位"])
    ok("calc RT 用 MC 指令退 1", rc == 1)

    rc, out = run(["map"])
    ok("map 退 0", rc == 0)
    ok("map 列出五条不支持", out.count("不支持") >= 3)
    ok("map 列出全部轴类型", all(k in out for k in g2.AXIS_TYPES))
    ok("map 列出六项功能", all(k in out for k in g2.FUNCS))
    ok("**map 指明 R8/R4 去另一个工具**", "R8" in out and "R4" in out)

    rc, out = run(["codes"])
    ok("codes 退 0", rc == 0)
    ok("codes 列出十一条", all(c in out for c in g2.CHECK_CODES))

    rc, out = run(["demo"])
    ok("demo 退 0", rc == 0)
    ok("demo 有表头", out.startswith(HEADER))
    dp = tmp / "demo.csv"
    dp.write_text(out, encoding="utf-8")
    rc, out2 = run(["check", str(dp)])
    ok("**demo 故意留错，check 退 1**", rc == 1, f"退出码 {rc}")
    for c in ("K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9", "K10"):
        ok(f"demo 能触发 {c}", c in out2)

    rc, out = run(["check", str(okc), "--json"])
    obj = json.loads(out)
    ok("--json 输出可解析", isinstance(obj, dict) and "findings" in obj)
    ok("--json 带 blind 字段", "blind" in obj)
    ok("--json 的 code 都在 CHECK_CODES 里",
       all(x["code"] in g2.CHECK_CODES for x in obj["findings"]))

    # ---------------------------------------------------------------- 十五、变异测试
    old = g2.ROLE_IRT_SLAVE_OK
    try:
        g2.ROLE_IRT_SLAVE_OK = True
        f = an([row(2, "1", "IRT", role="从站", dsc="是", msg="5", enc="是", func="定位")])
        ok("**变异：允许 IRT 从站后 K2 消失**", "K2" not in codes(f))
    finally:
        g2.ROLE_IRT_SLAVE_OK = old

    old_m = g2.IRT_MESSAGES
    try:
        g2.IRT_MESSAGES = (5, 105, 3)
        f = an([row(2, "1", "IRT", dsc="是", msg="3", enc="是", func="定位")])
        ok("**变异：报文表加上 3 之后 K4 消失**", "K4" not in codes(f))
    finally:
        g2.IRT_MESSAGES = old_m

    # ---------------------------------------------------------------- 十六、边界
    ok("BOUNDARY 非空", len(g2.BOUNDARY) >= 6)
    ok("**BOUNDARY 交代 FAQ 5 的两种读法**",
       any("两种读法" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明按前者判并给出代价**",
       any("漏报" in x or "不判死" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明只判组合不判数量**",
       any("不判数量" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 指明 R8/R4 在另一个工具**",
       any("R8" in x and "R4" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明 epos 组态不在范围**",
       any("epos" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明三类官方未逐条说明**",
       any("未逐条说明" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明 V3.2 不可降级只提醒**",
       any("降级" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明轴组态表离线读不到**",
       any("离线读不到" in x for x in g2.BOUNDARY))
    ok("**BOUNDARY 说明不连设备**",
       any("不连设备" in x for x in g2.BOUNDARY))

    # ---------------------------------------------------------------- 十七、码齐全
    ok("**十一条码全在 CHECK_CODES 里**",
       g2.CHECK_CODES == ["K0", "K1", "K2", "K3", "K4", "K5",
                          "K6", "K7", "K8", "K9", "K10"])
    ok("**十一条码在测试里逐条可达**", set(g2.CHECK_CODES) <= SEEN,
       f"没覆盖到：{set(g2.CHECK_CODES) - SEEN}")
    ok("码按顺序编号，没有跳号",
       [int(c[1:]) for c in g2.CHECK_CODES] == list(range(11)))
    ok("**不判 IRT 进轴组**（那是 R8 的事，本工具不该有这条）",
       "轴组" not in "".join(f["msg"] for f in an([row(2, "1", "IRT", dsc="是",
                                                        msg="5", enc="是", func="轴组")])))

    # ---------------------------------------------------------------- 十八、文档一致
    ok("参考页有来源节", any(l.startswith("## ") and l.rstrip().endswith("来源") for l in DOC.splitlines()))
    ok("**参考页列出五条不支持**",
       all(k in DOC for k in ("FAQ 4", "FAQ 5", "FAQ 6", "FAQ 7", "FAQ 9")))
    ok("**参考页写明 RT 不能用 MC 指令**", "epos" in DOC and "不能" in DOC)
    ok("**参考页写明本机不能作 IRT 从站**", "IRT 从站" in DOC)
    ok("**参考页写明报文 5 与 105**", "5 号报文" in DOC and "105" in DOC)
    ok("**参考页写明 DSC 与首编码器**", "DSC" in DOC and "第一个编码器" in DOC)
    ok("**参考页交代 FAQ 5 的两种读法**", "两种读法" in DOC)
    ok("**参考页写明按读法 A 判并给代价**", "读法 A" in DOC and "漏报" in DOC)
    ok("**参考页写明同类型同步不判死**", "同类型" in DOC)
    ok("**参考页列出五种轴类型**", all(k in DOC for k in g2.AXIS_TYPES))
    ok("**参考页列出十一条码**", all(c in DOC for c in g2.CHECK_CODES))
    ok("**参考页交代与 g2_motion_res_check 的分工**",
       "g2_motion_res_check.py" in DOC and "R8" in DOC)
    ok("**参考页把 FAQ 5 的读法标成 inferred**", "inferred" in DOC)
    ok("**参考页写明 V3.2 不可降级**", "不能降级" in DOC)
    ok("源码 docstring 写明五条不支持", "不支持" in SRC)
    ok("源码 docstring 写明 FAQ 5 的歧义", "两种读法" in SRC)

    print()
    print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    if FAIL == 0:
        print(f"（覆盖到的检查码：{', '.join(sorted(SEEN, key=lambda c: int(c[1:])))}）")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
