#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_cross_doc_consistency.py —— 跨文档语义一致性回归（纯离线，不联网、不碰设备）。

为什么单独一个文件：同一件事往往被写三遍——`claims.jsonl`（事实源）、
`version_matrix.json`（能力矩阵）、各工具的常量与文档正文。
**每一份都能自洽，三份之间照样能打架**，而单工具的回归只查自己那一份。

钉十三类「同一件事必须同一个答案」：

1. **IRT 轴组**：`version_check --feature irt_axis_group`、`g2_motion_res_check` 的 R8a、
   `g2-motion-res.md` 的正文，三处必须同结论。V3.2 不支持 / V3.3 支持是本轮最关键
   的一条分界，任何一处写反都算回归。
2. **保持区**：`claims.jsonl` 的 40 KB、`version_matrix.json` 的 `g2_v33_sr24`、
   `version-matrix.md` 的表格、`version_check --limit` 的输出，四处必须同数同源；
   并且 **ST32 不许回填 SR24 的 40**（这正是 P0 的原始病灶）。
3. **模块目录**：`claims.catalog("V3.3")`、`g2_io_capacity_check.G2_MODULES`、
   `power_budget` 的型号表，三方键集必须一致；目录里每个型号 `power_budget` 都要认得。
4. **电源三态**：「未核实」与「没有 5V 输出」不许混成同一个 None（SR24 有 1680 mA，
   ST32 未核实，CR40 是 0）。
5. **描述体量**：`SKILL.md` 的 `description` 不许带绝对路径、不许写会腐坏的数量词。
6. **页登记**（v5.136.0 起）：`scripts/sources.json` 覆盖所有被引用的页，断言的
   url / page_date 与登记一致，矩阵里的 sources 也在表里；`page_date` 与 `fetched_on`
   是两个字段，混成一个就掩盖了「页面发布后改过内容」。
7. **型号 × 固件错配必须拒绝**：`resolve()` 过去在「订货号只对应一代」时直接返回、
   不看 `--firmware`，于是 `SR24 + V3.2` 会安安静静给出 SR24 的 V3.3 数字。
   同一台 SR24 问 `--feature` 答「不支持」、问 `--limit` 答「已核实」，两个口径自相
   矛盾而各自的回归都是绿的——这一节就是那次咬到的疤。
8. **矩阵每个值都能被原样答出**：上限逐格比数值、功能逐格比状态；V3.3 起才有的
   功能在 V3.2 档上一律不许答「支持」。
11. **页与代码常量逐条对齐**（v5.144.0 起）：高风险页（扭矩三条的报文/单位/范围/倍数、
    单轴运动的两个错误码）上写的数字，必须等于对应脚本里的常量；
    并且「官方原文摘录在 `scripts/x.py` 头部」这句指针本身得是真的（有成段摘录 + 页号）。

10. **路由表能分辨、覆盖得住**（v5.143.0 起）：147 行里任意两行的问句都不许撞车
    （IDF 加权相似度 < 0.45），且按「我要做什么」这一列要能指到 ≥90% 的参考页——
    只靠 `tool-index` 按工具找的页，等于用户不知道工具名就永远到不了。
    边界：本项不判「这一行指得对不对」，那要人读页；曾经想用「目标页回显行里原话」
    兜这一层，反向测试证明它抓不住（「同一个」这种三字套话任何页都有）。

9. **事实源与页面双向可追溯**（v5.140.0 起）：每条断言都要有页面引用（不许只躺在
   `claims.jsonl` 里）；页面里点名的 `claim_id` 必须真实存在；V3.3 的断言必须全部进
   `v33-whats-new.md`、V3.2 的一条都不许进；增量页要在入口三页里点得到。

12. **PID 回路数**（v5.146.0 起）：分界是**固件 V2.8**，不是「传统 8 / G2 16」。
    `version_matrix.json` 的 `pid_loops`、`pid_check.py` 的 `LOOPS_OLD/LOOPS_V28`、
    `pid-check.md` 与 `g2-pid-port.md` 必须同一个门槛：`-0AA0` 是 8、`-0AA1` 是 16。
    曾经矩阵把 `-0AA1` 也写成 8——同一台机器，问 `version_check` 答 8、问 `pid_check`
    判 16，两个工具各说一套而各自回归全绿。这类错 `doc_number_check` 抓不住：
    它比的是「数字对不对」，不比「这个数字被安到哪个条件上」。

13. **门禁数字与体量叙述**（v5.163.0 起）：页里写的「`SKILL.md` 全文 ≤N 字符」必须
    等于 `package_check.SIZE_BUDGET["SKILL.md"]`、`DESC_MAX` 必须等于代码里那个数；
    并且参考页里不许出现**没人能现算**的精确字符数（搬走之前的入口有多大、上一版的
    description 有多长）——历史文件已经不在包里，写精确值等于立一个永远核不了的数。
    曾经 `tool-catalog.md` 写着 ≤60,000，而 v5.139.0 早把线收到 10,000：文档把门禁
    说宽了六倍，读者照文档算「还能加五万多字」。

跑法：python tests/test_cross_doc_consistency.py
退出码：0 全通过 / 1 有失败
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
import math
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import claims as _claims          # noqa: E402
import g2_io_capacity_check as io_tool   # noqa: E402
import g2_motion_res_check as motion     # noqa: E402
import g2_move_cmd_check as mv           # noqa: E402
import g2_torque_check as tq             # noqa: E402
import power_budget as power             # noqa: E402
import pid_check as pid                  # noqa: E402
import hsc_check as hsc_tool             # noqa: E402
import version_check as vc               # noqa: E402
import modbus_master_check as mmc        # noqa: E402
import package_check as pkg              # noqa: E402
import profinet_map as pmc               # noqa: E402
import exit_contract_check as _ec        # noqa: E402

PASS = 0
FAIL = 0
MATRIX = vc.load_matrix()
CLAIMS = _claims.claims()

# 官方页登记表（v5.136.0 起）：页的 URL / 页面日期 / 抓取日期
SOURCES = json.loads((ROOT / "scripts" / "sources.json").read_text(encoding="utf-8"))
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DOC = (ROOT / "references" / "version-matrix.md").read_text(encoding="utf-8")

# 机型 id → 该机型对应的固件写法（用来把矩阵与 claims 对上）
DEVICE_FW = {
    "v2_aa0": "V2.0",
    "v2_aa1": "V2.8",
    "g1_v30": "V3.0",
    "g2_v31": "V3.1",
    "g2_v32": "V3.2",
    "g2_v33_st32": "V3.3",
    "g2_v33_sr24": "V3.3",
}

# S5619「新增 S7-200 SMART G2 模块」表里的 8 个型号：V3.3 相对 V3.2 多出来的正是这 8 个
V33_NEW_MODULES = {"AE01", "BA01", "DT08", "DE08", "AM03", "AQ02", "DT16", "DR08"}


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def run(fn, argv: list[str]) -> tuple[int, str]:
    """在进程内跑某个工具的 main()，收 stdout 与退出码。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(argv)
    return rc, buf.getvalue()


# ---------------------------------------------------------------- A. 事实源
def part_a() -> None:
    print("\n== 一、事实源自身 ==")
    ok("claims.jsonl 自检干净（无重复 id、无悬空 source、无自相矛盾）",
       _claims.audit() == [], str(_claims.audit())[:200])
    ok("IRT 轴组这条断言在 claims 里，且引入版本是 V3.3",
       _claims.introduced("motion.irt_axis_group") == "V3.3",
       str(_claims.introduced("motion.irt_axis_group")))
    ok("SR24 保持区在 claims 里是 40",
       _claims.value("spec.sr24.retain_area_kb") == 40,
       str(_claims.value("spec.sr24.retain_area_kb")))
    ok("SR24 的 PTO 轴数是 0 且证据标 inferred",
       _claims.value("spec.sr24.pto_axes") == 0
       and (CLAIMS["spec.sr24.pto_axes"].get("evidence") == "inferred"),
       f"{_claims.value('spec.sr24.pto_axes')} / "
       f"{CLAIMS['spec.sr24.pto_axes'].get('evidence')}")

    # ---- 代际范围（scope）：这条是「从哪一代的页面读的」，与 fw_min（从哪代起成立）分开
    ok("每条断言都带 scope，且只在 V3.2 / V3.3 里",
       all(c.get("scope") in _claims.SCOPES for c in CLAIMS.values()),
       str([cid for cid, c in CLAIMS.items()
            if c.get("scope") not in _claims.SCOPES]))
    bad_scope = [cid for cid, c in CLAIMS.items()
                 if c.get("scope") and c["applies_to"].get("fw_min")
                 and _claims.fw_tuple(c["scope"])
                 < _claims.fw_tuple(c["applies_to"]["fw_min"])]
    ok("scope 不早于 fw_min（不可能从旧页面读到新一代才有的东西）",
       not bad_scope, str(bad_scope))
    ok("V3.2 代际的断言正好 10 条",
       sum(1 for c in CLAIMS.values() if c["scope"] == "V3.2") == 10,
       str(sum(1 for c in CLAIMS.values() if c["scope"] == "V3.2")))
    ok("IRT 轴组是 V3.3 代际（从 S5619 读的）",
       CLAIMS["motion.irt_axis_group"]["scope"] == "V3.3")
    ok("运动资源那组数字是 V3.2 代际（从 S4074 读的）",
       all(CLAIMS[c]["scope"] == "V3.2"
           for c in ("motion.total_axes", "motion.irt_axes", "motion.pto_axes")))

    # 标红只在「问的那一代比断言新」时出现
    ok("V3.2 代际的断言在 V3.2 上不标红",
       _claims.scope_flag("motion.irt_axes", "V3.2") is None)
    flag = _claims.scope_flag("motion.irt_axes", "V3.3")
    ok("V3.2 代际的断言在 V3.3 上必须标红",
       bool(flag) and "V3.2" in flag and "未核实" in flag, str(flag))
    ok("V3.3 代际的断言在 V3.3 上不标红",
       _claims.scope_flag("motion.irt_axis_group", "V3.3") is None)
    ok("没给固件时不标红（判不了，不是过期）",
       _claims.scope_flag("motion.irt_axes", None) is None)
    ok("不存在的断言不炸",
       _claims.scope_flag("nope.nope", "V3.3") is None
       and _claims.scope("nope.nope") is None)

    # ---- 原文覆盖：official 的 fact 不许有 quote 背不下来的数字 -------------
    # 这条是 v5.142.0 加的。之前 audit() 只查 quote 非空——写半句原文也算过，
    # 于是「端口数」「编码器轴减少后的余量」这些推算混进了 official 的 fact 里。
    ok("每条 official 断言的 fact 数字都能在 quote 里找到",
       _claims.quote_coverage() == [],
       str([g["claim_id"] for g in _claims.quote_coverage()])[:200])
    # 反向：标识里的数字不算数据，否则 SR24 的 24、V3.3 的 3.3 会把每条都判成缺数字
    ok("型号 / 版本 / 页号里的数字不算数据（SR24 只留 8）",
       _claims._nums("SR24 最多 8 个（V3.3，见 S5620）") == {"8"},
       str(_claims._nums("SR24 最多 8 个（V3.3，见 S5620）")))
    # 反向：真差一个数时必须抓得出来（判据没空转）
    gap = (_claims._nums("5 V 最大 1680 mA") - _claims._nums("5 V 最大 1400 mA"))
    ok("fact 与 quote 差一个数时判据会响", gap == {"1680"}, str(gap))


# ------------------------------------------------- B. IRT 轴组三处同结论
def part_b() -> None:
    print("\n== 二、IRT 轴组：矩阵 / 工具 / 文档 三处同结论 ==")
    feat = MATRIX["features"]["irt_axis_group"]
    ok("矩阵：V3.2 不支持 IRT 轴组", feat["status"]["g2_v32"] == "no",
       feat["status"]["g2_v32"])
    ok("矩阵：V3.3 ST32 支持 IRT 轴组", feat["status"]["g2_v33_st32"] == "yes",
       feat["status"]["g2_v33_st32"])
    ok("矩阵：V3.3 SR24 支持 IRT 轴组（走 PROFINET，与继电器输出无关）",
       feat["status"]["g2_v33_sr24"] == "yes", feat["status"]["g2_v33_sr24"])
    ok("矩阵的 since 指向一个真实存在且状态为 yes 的机型",
       feat["since"] in {d["id"] for d in MATRIX["devices"]}
       and feat["status"].get(feat["since"]) == "yes", str(feat["since"]))
    ok("矩阵这条功能挂了 claim 引用，且 claim 真实存在",
       feat.get("claim") in CLAIMS, str(feat.get("claim")))

    ok("工具 R8a：V3.2 的 IRT 轴不能进轴组（False）",
       motion.irt_in_group_ok((3, 2)) is False)
    ok("工具 R8a：V3.3 的 IRT 轴能进轴组（True）",
       motion.irt_in_group_ok((3, 3)) is True)
    ok("工具 R8a：固件没给时判不了（None，不按新版猜）",
       motion.irt_in_group_ok(None) is None)

    # 逐代自动比对：矩阵说 yes 的，工具必须放行；说 no 的，工具必须拦。
    for dev, fw in DEVICE_FW.items():
        st = feat["status"].get(dev)
        got = motion.irt_in_group_ok(_claims.fw_tuple(fw))
        if st == "yes":
            ok(f"矩阵 yes → 工具放行（{dev} / {fw}）", got is True, str(got))
        elif st == "no":
            ok(f"矩阵 no → 工具拦截（{dev} / {fw}）", got is False, str(got))
        else:
            # unknown 只允许出现在「更保守」的方向：工具不许放行
            ok(f"矩阵 unknown → 工具不许放行（{dev} / {fw}）", got is not True, str(got))

    # V3.1 的不对称是有意保留的：矩阵说「该代没读到逐条说明」，claims 说「早于引入版本」。
    # 钉住它，免得以后有人把其中一边改成 yes 却没人发现。
    ok("V3.1 的不对称被钉住：矩阵 unknown 而 claims 判 unsupported",
       feat["status"]["g2_v31"] == "unknown"
       and _claims.supported("motion.irt_axis_group", "V3.1") == "unsupported",
       f"{feat['status']['g2_v31']} / "
       f"{_claims.supported('motion.irt_axis_group', 'V3.1')}")

    # 端到端：同一份配置，V3.3 放过、V3.2 必红。
    # 凸轮三列故意填满：留空会触发 R9 的盲区（退出码 2），那测的就不是 R8a 了。
    head = ("机型,固件,总轴,PTO轴,IRT轴,虚拟轴,编码器轴,HSC6,HSC7,轴组数,每组轴数,"
            "轴组含IRT,凸轮表数,单表关键点,凸轮合计关键点,IRT周期,轴组轴类型,轴组辅助轴")
    v33 = "V33轴组,V3.3,2,0,2,0,0,否,否,1,2,是,1,100,100,4ms,IRT/IRT,否"
    v32 = "V32轴组,V3.2,2,0,2,0,0,否,否,1,2,是,1,100,100,4ms,IRT/IRT,否"
    with tempfile.TemporaryDirectory() as td:
        p33 = Path(td) / "v33.csv"
        p32 = Path(td) / "v32.csv"
        p33.write_text(head + "\n" + v33 + "\n", encoding="utf-8")
        p32.write_text(head + "\n" + v32 + "\n", encoding="utf-8")
        rc33, out33 = run(motion.main, ["check", str(p33)])
        rc32, out32 = run(motion.main, ["check", str(p32)])
    ok("端到端：V3.3 的 IRT 轴组退 0，且报告里没有 R8a", rc33 == 0 and "R8a" not in out33,
       f"rc={rc33}")
    ok("端到端：同一份配置改成 V3.2 必报 R8a", rc32 == 1 and "R8a" in out32, f"rc={rc32}")

    doc = (ROOT / "references" / "g2-motion-res.md").read_text(encoding="utf-8")
    ok("文档保留「V3.2 口径」这句历史结论（不许删）",
       "V3.2" in doc and "IRT" in doc and ("不得" in doc or "不能" in doc))
    ok("文档写明 V3.3 起支持 IRT 轴组", "V3.3" in doc and "轴组" in doc)
    ok("文档列出 R8a~R8f 六个细分码",
       all(f"R8{c}" in doc for c in "abcdef"))


# ------------------------------------------------- C. 保持区四处同数同源
def part_c() -> None:
    print("\n== 三、保持区：claims / 矩阵 / 文档 / CLI 四处同源 ==")
    lim = MATRIX["limits"]["retain_area_kb"]
    ok("矩阵 SR24 保持区 = 40", lim["values"]["g2_v33_sr24"] == 40,
       str(lim["values"]["g2_v33_sr24"]))
    ok("矩阵 SR24 保持区与 claims 同数",
       lim["values"]["g2_v33_sr24"] == _claims.value("spec.sr24.retain_area_kb"))
    ok("矩阵 ST32 保持区是 null（**不许**回填 SR24 的 40）",
       lim["values"]["g2_v33_st32"] is None, str(lim["values"]["g2_v33_st32"]))
    ok("矩阵 V3.1 保持区是 null（官方门户页没给）",
       lim["values"]["g2_v31"] is None, str(lim["values"]["g2_v31"]))

    rc, out = run(vc.main, ["query", "--order", "6ES7288-1SR24-0AA0",
                            "--firmware", "V3.3", "--limit", "retain_area_kb"])
    ok("CLI 查 SR24 保持区：退 0、给 40、带 S5620",
       rc == 0 and "40" in out and "S5620" in out, f"rc={rc}")

    # 第五、六处：入口与铁律详情页。这两处最容易「一刀切」——19 条铁律写在
    # V3.3 断言入库之前，当时 G2 的保持区确实一个数字都没有，于是写了「G2 未核实」；
    # 后来 SR24 的 40 KB 有了官方逐字，这句话就变成「把已知的说成不知道」，
    # 而 SR24 用户会因此以为要自己去量。v5.145.0 改成按型号分开说。
    entry = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    rules = (ROOT / "references" / "hard-rules.md").read_text(encoding="utf-8")
    ok("入口的保持区口径区分 SR24（40 已核实）与 ST32（待确认）",
       "SR24 官方 40 KB" in entry and "待确认" in entry
       and "G2 未核实" not in entry)
    ok("铁律详情页同一处也按型号分开说",
       "SR24 官方 40 KB" in rules and "待确认" in rules)

    # 第七处：验收清单。它既不是事实源也不是参考页，以前从没进过任何一致性判据，
    # 于是 v5.161.0 在那条上咬到「G2 只有 8 款 EM」、v5.162.0 又在同一条上咬到
    # 「G2 各代的保持区上限在表里是 ?」——而 SR24 的 40 KB 早就是官方逐字了。
    # 两处都是「把已知的说成不知道」，用户会去自己量或者瞎猜。
    checklist = (ROOT / "references" / "acceptance-checklist.md").read_text(encoding="utf-8")
    ok("验收清单的保持区口径也分型号（SR24 40 已核实 / ST32 待确认）",
       not _g2_retain_problems(checklist),
       "；".join(_g2_retain_problems(checklist)))
    ok("反向测试：旧措辞「G2 各代的保持区上限在表里是 ?」会被抓住",
       bool(_g2_retain_problems("④ G2 各代的保持区上限在表里是 `?`，不要拿 V3.0 的 40 KB 顶")))

    # 通用规则：凡是挂了 claim 的上限，SR24 那一格必须等于 claim 的**标量 value**。
    # 注意用 CLAIMS[cid]["value"] 而不是 claims.value()：后者在断言没有标量时
    # 会退回整句 fact 文本，拿文本比数字必然误报。
    # claim 可以是整行一个字符串，也可以按机型分开给（v5.148.0 起），
    # 取的时候一律走 version_check._claim_of，别自己 .get("claim")。
    bad = []
    for lid, item in MATRIX["limits"].items():
        cid = vc._claim_of(item, "g2_v33_sr24")
        if not cid or cid not in CLAIMS:
            continue
        val = CLAIMS[cid].get("value")
        if val is None:
            continue
        got = item["values"].get("g2_v33_sr24")
        if got != val:
            bad.append(f"{lid}: 矩阵 {got} ≠ claims {val}（{cid}）")
    ok("所有挂了 claim 的上限：SR24 的值与 claims 的标量一致", not bad, "；".join(bad))

    missing = [f"{lid}.{dev}" for lid, it in MATRIX["limits"].items()
               for dev in ([d["id"] for d in MATRIX["devices"]]
                           if isinstance(it.get("claim"), dict) else [None])
               if vc._claim_of(it, dev) and vc._claim_of(it, dev) not in CLAIMS]
    missing += [lid for lid, it in MATRIX["limits"].items()
                if isinstance(it.get("claim"), str) and it["claim"] not in CLAIMS]
    ok("所有上限的 claim 引用都能落地", not missing, "、".join(missing))

    # 按机型给的 claim，必须真的「管得着」这个机型：claims 的 applies_to.devices
    # 里没有它，说明这条断言不是为它读的，挂上去就是借别人的来源。
    # 只判「标签里点了型号、而那个型号不在 applies_to 里」——G2 V3.2 这种标签
    # 里没有型号的档案跳过，它的 CPU 是 ST32 但标签没写，判不了。
    wrong_scope = []
    for lid, it in MATRIX["limits"].items():
        if not isinstance(it.get("claim"), dict):
            continue
        for dev, cid in it["claim"].items():
            rec = CLAIMS.get(cid)
            if rec is None:
                continue
            devs = (rec.get("applies_to") or {}).get("devices") or []
            rec_dev, _ = vc.resolve_device(MATRIX, dev)
            models = re.findall(r"[A-Z]{2}\d{2}", (rec_dev or {}).get("label", ""))
            if devs and models and not any(m in devs for m in models):
                wrong_scope.append(f"{lid}.{dev}（{models}）→ {cid}（只管 {devs}）")
    ok("按机型给的 claim，claims 的 applies_to 里必须有这个机型",
       not wrong_scope, "；".join(wrong_scope))

    doc = (ROOT / "references" / "version-matrix.md").read_text(encoding="utf-8")
    row = [ln for ln in doc.splitlines() if ln.startswith("| 上限 |")]
    ok("version-matrix.md 有上限表", len(row) == 1, str(len(row)))
    if row:
        cols = [c.strip() for c in row[0].strip("|").split("|")]
        i_sr24 = next((i for i, c in enumerate(cols) if "SR24" in c), None)
        # 文档里有好几张表都提到「保持区」，只有列数与上限表一致的那一行才是它。
        cand = [ln for ln in doc.splitlines()
                if ln.startswith("| 保持区") and len(ln.strip("|").split("|")) == len(cols)]
        got = None
        if i_sr24 is not None and cand:
            cells = [c.strip() for c in cand[0].strip("|").split("|")]
            got = cells[i_sr24] if i_sr24 < len(cells) else None
        ok("文档表里 SR24 的保持区写着 40", got is not None and got.startswith("40"),
           str(got))


# ------------------------------------------------- D. 模块目录三方同源
def _g2_retain_problems(text: str) -> list[str]:
    """验收清单里「G2 的保持区多大」这段，有没有把已知的说成不知道。"""
    bad = []
    if "G2 各代的保持区上限在表里是" in text:
        bad.append("把 G2 各代一锅端成「?」（SR24 的 40 KB 是官方逐字）")
    if "SR24（V3.3）官方 40 KB" not in text:
        bad.append("没把 SR24 的 40 KB 单独说清")
    return bad


def _g2_catalog_problems(text: str) -> list[str]:
    """验收清单里 G2 模块目录这一段，够不够「分代说清」。

    抽成函数是为了能拿合成文本做反向测试——判据本身也要能被证明会响。
    """
    bad = []
    if "G2 只有 8 款 EM" in text:
        bad.append("无条件说「G2 只有 8 款 EM」（V3.3 又加了 8 款）")
    if "V3.2 目录" not in text:
        bad.append("没把 V3.2 的目录单独说清")
    if "V3.3 新增 8 款" not in text:
        bad.append("没把 V3.3 新增的 8 款说清")
    return bad


def part_d() -> None:
    print("\n== 四、模块目录：claims / io / power 三方同源 ==")
    c33 = _claims.catalog("V3.3")
    c32 = _claims.catalog("V3.2")
    ok("claims 的 V3.3 目录与 io 工具的 G2_MODULES 键集完全相同",
       set(c33) == set(io_tool.G2_MODULES),
       f"仅 claims：{sorted(set(c33) - set(io_tool.G2_MODULES))}；"
       f"仅 io：{sorted(set(io_tool.G2_MODULES) - set(c33))}")
    ok("V3.2 目录是 V3.3 的子集", set(c32) <= set(c33),
       str(sorted(set(c32) - set(c33))))
    ok("V3.3 比 V3.2 多出来的正是 S5619 那 8 个新增型号",
       set(c33) - set(c32) == V33_NEW_MODULES,
       str(sorted(set(c33) - set(c32))))
    ok("SB AQ01 **不在** V3.3 目录里（S5619 只列 AE01/BA01，未证实的不进库）",
       "AQ01" not in c33)
    ok("DR08 在目录里标成继电器输出，io 工具也认",
       c33["DR08"].get("do_type") == "relay" and io_tool.is_relay("DR08"),
       str(c33["DR08"].get("do_type")))
    # V3.3 新增的那 8 个必须逐条挂 claim（它们是本轮争议对象）；
    # V3.2 的 9 个靠目录文件头的 source_id/source_url/page_date 统一溯源，不逐条挂。
    new8 = set(c33) - set(c32)
    ok("V3.3 新增的 8 个型号逐个挂 claim，且引用能落地",
       all(c33[k].get("claim_id") in CLAIMS for k in new8),
       str([k for k in new8 if c33[k].get("claim_id") not in CLAIMS]))
    dangling = [k for k in c33 if c33[k].get("claim_id")
                and c33[k]["claim_id"] not in CLAIMS]
    ok("目录里凡挂了 claim 的都能落地（没有悬空引用）", not dangling, "、".join(dangling))

    for name in ("catalog_g2_v32.json", "catalog_g2_v33.json"):
        meta = json.loads((ROOT / "scripts" / name).read_text(encoding="utf-8"))
        ok(f"{name} 带文件级溯源（source_id / source_url / page_date）",
           all(meta.get(k) for k in ("source_id", "source_url", "page_date")),
           str({k: meta.get(k) for k in ("source_id", "page_date")}))

    unknown = [k for k in c33 if power.norm_model(k)[1] is None]
    ok("power_budget 认得目录里的每一个型号（不许「型号认不出」）",
       not unknown, "、".join(unknown))

    # 页与清单也得跟上。v5.161.0 咬到的：`g2_io_capacity_check` 早就支持 V3.3 新增
    # 的那 8 款，`g2-io-capacity.md` 也补了，只有 `acceptance-checklist.md` 第 63 条
    # 还写着「G2 只有 8 款 EM 加 1 款信号板……没有继电器输出模块、没有 AQ02 与 AM03、
    # 没有电池板」——而清单正是回答用户时真读的那一页，于是「G2 能不能加继电器输出」
    # 会被答成「不能」，用户白白去加中间继电器。
    page33 = (ROOT / "references" / "g2-io-capacity.md").read_text(encoding="utf-8")
    checklist = (ROOT / "references" / "acceptance-checklist.md").read_text(encoding="utf-8")
    ok("V3.3 新增的 8 个型号在 g2-io-capacity.md 里都点了名",
       all(k in page33 for k in new8),
       "、".join(sorted(k for k in new8 if k not in page33)))
    ok("V3.3 新增的 8 个型号在验收清单里都点了名",
       all(k in checklist for k in new8),
       "、".join(sorted(k for k in new8 if k not in checklist)))
    ok("验收清单的 G2 模块目录分代说清（V3.2 八加一 / V3.3 再加八）",
       not _g2_catalog_problems(checklist),
       "；".join(_g2_catalog_problems(checklist)))
    # 反向：旧措辞必须被抓住，否则这条判据等于没写
    ok("反向测试：旧措辞「G2 只有 8 款 EM」会被判据抓住",
       bool(_g2_catalog_problems("G2 只有 8 款 EM 加 1 款信号板")))
    ok("反向测试：只提 V3.2 不提 V3.3 也会被抓住",
       bool(_g2_catalog_problems("V3.2 目录是 8 款 EM 加 1 款 SB，没有继电器输出模块")))


# ------------------------------------------------- E. 电源同源与三态
def part_e() -> None:
    print("\n== 五、电源：同源 + 三态不混 ==")
    p5_sr24, known_sr24 = power.p5_lookup("G2V33", "SR24")
    ok("power_budget：SR24 的 5V 是 1680 mA 且标为已核实",
       p5_sr24 == 1680 and known_sr24 is True, f"{p5_sr24} / {known_sr24}")
    supply = CLAIMS["spec.sr24.supply"]["fact"]
    ok("1680 mA 这个数与 claims 里 SR24 供电断言同源（不是另抄一份）",
       "1680" in supply)
    p5_st32, known_st32 = power.p5_lookup("G2V33", "ST32")
    ok("power_budget：ST32 的 5V 是「未核实」（None + known=False，不是 0）",
       p5_st32 is None and known_st32 is False, f"{p5_st32} / {known_st32}")

    rc, out = run(power.main, ["calc", "--cpu", "SR24", "--fw", "V3.3",
                               "--modules", "DR08,AQ02"])
    ok("calc --cpu SR24 --fw V3.3 正常出预算（不再是 exit 3）", rc == 0, f"rc={rc}")
    ok("calc 报告里 SR24 的 5V 是 1.68 A / 1680 mA",
       "1680" in out or "1.68 A" in out)
    ok("calc 报告不再出现内部桶名 G2V33", "G2V33" not in out)

    rc, out = run(power.main, ["calc", "--cpu", "ST32", "--fw", "V3.3",
                               "--modules", "DR08"])
    ok("calc --cpu ST32 --fw V3.3 退 0", rc == 0, f"rc={rc}")
    ok("ST32 的报告写「未核实」，**不许**写「无 5V 输出」",
       "未核实" in out and "无 5V 输出" not in out)


# ------------------------------------------------- F. 描述体量
def part_f() -> None:
    print("\n== 六、SKILL.md 描述体量 ==")
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    desc = ""
    for line in text.splitlines():
        if line.startswith("description: "):
            desc = line[len("description: "):]
            break
    ok("description 存在", bool(desc))
    ok(f"description 短于 300 字符（现在 {len(desc)}）", len(desc) < 300, str(len(desc)))
    import re
    hits = re.findall(r"[A-Za-z]:[\\/][^\s，。；、]*", desc)
    ok("description 里没有绝对路径（盘符路径换机器就失效）", not hits, str(hits))
    ok("description 里不写会腐坏的数量词（如「124 个工具」）",
       not re.search(r"\d{2,}\s*个", desc), desc[:60])
    ok("description 仍覆盖核心领域（梯形图 / 运动 / 通信 / 版本）",
       all(k in desc for k in ("梯形图", "运动", "PROFINET", "固件")))

    # 正文里的「N 行」与「N 万字符」也是会腐坏的数量词。v5.160.0 咬到的：
    # 入口写着 routing-index「148 行」（实际 147 行）、tool-catalog「261 行」
    # （实际 263 行——261 只是「128 脚本 + 133 回归」，漏了两个跑批入口），
    # 还有「三张表合起来约 2.8 万字符」——真实 22.8 万，差 8 倍。
    # 分界线：**数量只写在该页自己的头上，由该页自己的门禁核**；入口不复制。
    body = "\n".join(l for l in text.splitlines() if not l.startswith("description"))
    lines_num = re.findall(r"\d+\s*行", body)
    ok("入口正文里不复制别页的行数（各页自己头上写、自己核）",
       not lines_num, str(lines_num))
    wan = re.findall(r"\d+(?:\.\d+)?\s*万字符", body)
    ok("正文里不写精确的体量数字（「2.8 万字符」这类，差 8 倍都没人发现）",
       not wan, str(wan))

    def _rows(p: str) -> int:
        return sum(1 for l in (ROOT / "references" / p).read_text(
            encoding="utf-8").splitlines() if l.startswith("| `"))

    # 头上那个数**从头上读**，不在测试里再抄一遍：抄一遍就等于同一个数有两份，
    # 加一行数据只改一边时，判据会拿旧数去比新数（v5.168.0 之前就是这么过的）。
    for page in ("tool-index.md", "tool-catalog.md"):
        head = "\n".join((ROOT / "references" / page).read_text(
            encoding="utf-8").splitlines()[:3])
        m = re.search(r"(\d+)\s*行", head)
        ok(f"{page} 头上写的行数与实际数据行一致",
           bool(m) and int(m.group(1)) == _rows(page),
           f"头上 {m.group(1) if m else '没写'} 行 / 实际 {_rows(page)} 行")

    # 页里「有 `check` 子命令的 N 个」「N 行普查表」这两处数以前是手抄的：
    # v5.168.0 给两个工具加了 `check`，这两处一直停在 104 / 24，直到有人读那一段才
    # 发现。**能现算的数就现算**——`doc_number_check` 的 `N 个工具` 只认「N 个工具」这种
    # 写法，`104 个，` 它抓不到，所以在这里单独钉。
    # 「有 check 子命令的 N 个」数是**有 check 的脚本**，不是判定类：
    # `scan_dir` 的 `stats["check"]` 是判定类（= 有 check 的 + 普查表里说判不了的），
    # 两者差 4。用错了会拿 110 去比页里的 106，判据自己先错。
    _truth_tool = sum(1 for _p in (ROOT / "scripts").glob("*.py")
                      if "check" in _ec.subcommands(_p))
    _truth_census = len(_ec.TWO_CENSUS)

    def _stale_counts(pages: dict[str, str]) -> list[str]:
        """页里那两处数与现算不符的清单。抽出来是为了反向用例能直接喂坏样本。"""
        out: list[str] = []
        for name, text in pages.items():
            for m in re.finditer(r"有 `check` 子命令的 (\d+) 个", text):
                if int(m.group(1)) != _truth_tool:
                    out.append(f"{name}: 写 {m.group(1)}，现算 {_truth_tool}")
            for m in re.finditer(r"(\d+) 行普查表", text):
                if int(m.group(1)) != _truth_census:
                    out.append(f"{name}: 写 {m.group(1)}，现算 {_truth_census}")
        return out

    _pages = {p.name: p.read_text(encoding="utf-8")
              for p in sorted((ROOT / "references").glob("*.md"))}
    ok("页里「有 check 子命令的 N 个」与「N 行普查表」都是现算的数",
       not _stale_counts(_pages), str(_stale_counts(_pages)))
    ok("这两处数在页里真的出现了（判据没空转）",
       len(_stale_counts({})) == 0
       and sum(len(re.findall(r"有 `check` 子命令的 \d+ 个|\d+ 行普查表", t))
               for t in _pages.values()) >= 2,
       str(sum(len(re.findall(r"有 `check` 子命令的 \d+ 个|\d+ 行普查表", t))
               for t in _pages.values())))
    ok("反向：写错的数会被抓出来",
       bool(_stale_counts({"假页.md": "有 `check` 子命令的 1 个，加上 2 行普查表"})))
    ok("反向：写对的数不会被误报",
       not _stale_counts({"假页.md":
                          f"有 `check` 子命令的 {_truth_tool} 个，加上 {_truth_census} 行普查表"}))

    # 反向：这三条判据得真能响
    ok("反向测试：塞一句「148 行」判据会响",
       bool(re.findall(r"\d+\s*行", "这两页共 148 行")))
    ok("反向测试：塞一句「约 2.8 万字符」判据会响",
       bool(re.findall(r"\d+(?:\.\d+)?\s*万字符", "合计约 2.8 万字符")))
    ok("反向测试：正文里合法的「19 条铁律」不算页行数",
       not re.findall(r"\d+\s*行", "铁律 19 条，一次对话只用到两三行"))
    ok("反向测试：数据行数与头上写的差 1 也要响（147≠148）",
       _rows("tool-index.md") != 148)


# ------------------------------------------------- G. 来源登记（sources.json）
def part_g() -> None:
    print("\n== 七、来源登记：页 / 断言 / 矩阵 三处对得上 ==")
    src_map = SOURCES["sources"]
    ok("sources.json 有 schema 与 verified_on",
       SOURCES.get("schema") == 1 and bool(SOURCES.get("verified_on")))
    ok("sources.json 的 note 说清它登记的是「页」不是「结论」",
       len(SOURCES.get("note", "")) > 40)
    ok("TECH 登记成包内页而不是官方页（url 是包内相对路径）",
       src_map["TECH"]["kind"] == "local-page"
       and not src_map["TECH"]["url"].startswith("http"), src_map["TECH"]["url"])
    ok("TECH 的 url 指向真实文件",
       (ROOT / src_map["TECH"]["url"]).is_file(), src_map["TECH"].get("url"))

    # source_id 可以写成 `S5620|TECH`：| 后面是「另一处依据」，不是第二个 URL。
    # 断言的 source_url / page_date 描述的是**主来源**（| 前面那个），所以只跟它比；
    # 拿 S4074 的地址去比 `S5663|S4074` 的 source_url 只会假报。
    missing = sorted({p for c in CLAIMS.values() for p in c["source_id"].split("|")
                      if p and p not in src_map})
    ok("每条断言的来源都在登记表里", not missing, str(missing))

    url_bad = [cid for cid, c in CLAIMS.items()
               if c.get("source_url")
               and (src_map.get(c["source_id"].split("|")[0], {}).get("url")
                    != c["source_url"])]
    ok("断言的主来源 url 与登记表一致", not url_bad, str(url_bad[:3]))

    date_bad = [cid for cid, c in CLAIMS.items()
                if c.get("page_date")
                and (src_map.get(c["source_id"].split("|")[0], {}).get("page_date")
                     != c["page_date"])]
    ok("断言的主来源 page_date 与登记表一致", not date_bad, str(date_bad[:3]))

    mism = [k for k, v in MATRIX["sources"].items()
            if k not in src_map
            or (v.get("url") and v["url"] != src_map[k].get("url"))
            or (v.get("title") and v["title"] != src_map[k].get("title"))]
    ok("矩阵里的 sources 都在登记表里且 url/title 一致", not mism, str(mism))

    cited = {p for c in CLAIMS.values() for p in c["source_id"].split("|")} \
        | set(MATRIX["sources"])
    ok("登记表里没有孤儿页（每页都被引用）",
       not sorted(set(src_map) - cited), str(sorted(set(src_map) - cited)))

    # page_date 与 fetched_on 混成一个字段，就掩盖了「页面发布后改过内容」这种情况
    ok("page_date 与 fetched_on 是两个字段，没有混用",
       all("page_date" in v and "fetched_on" in v for v in src_map.values()))
    ok("fetched_on 要么 null 要么 YYYY-MM-DD",
       all(v["fetched_on"] is None or ISO_RE.match(v["fetched_on"])
           for v in src_map.values()),
       str([k for k, v in src_map.items()
            if v["fetched_on"] and not ISO_RE.match(v["fetched_on"])]))
    ok("page_date 要么 null 要么 YYYY-MM-DD",
       all(v["page_date"] is None or ISO_RE.match(v["page_date"])
           for v in src_map.values()))
    ok("官方页都有 url", all(v.get("url") or v["kind"] == "local-page"
                             for v in src_map.values()))
    ok("抓取日期没记录的一律 null，不拿页面日期顶",
       all(v["fetched_on"] is None or v["fetched_on"] >= (v["page_date"] or "")
           for v in src_map.values()))


# ------------------------------------------------- H. 型号 × 固件：对不上就拒绝
def part_h() -> None:
    print("\n== 八、型号与固件对不上时必须拒绝（不许安安静静给数字） ==")
    sr24 = next(d for d in MATRIX["devices"] if d["id"] == "g2_v33_sr24")
    order = sr24["order_codes"][0]

    q = vc.query(MATRIX, order, firmware="V3.2", limit="retain_area_kb")
    ok("SR24 @ V3.2 不给保持区数字", q.get("value") is None, str(q.get("value")))
    ok("SR24 @ V3.2 结论是「不支持」而不是「已核实」",
       q.get("result") == vc.RESULT_UNSUPPORTED, str(q.get("result")))
    ok("SR24 @ V3.2 的理由点明「不按相邻代」",
       "不按相邻代" in (q.get("reason") or ""), (q.get("reason") or "")[:80])
    ok("SR24 @ V3.3 仍然是「已核实 40 KB」（拒绝只针对错配）",
       vc.query(MATRIX, order, firmware="V3.3",
                limit="retain_area_kb").get("result") == vc.RESULT_SUPPORTED)
    ok("固件超过上限也拒绝（V3.4 不存在）",
       vc.query(MATRIX, order, firmware="V3.4",
                limit="retain_area_kb").get("result") == vc.RESULT_UNSUPPORTED)

    # 这条是 v5.136.0 修掉的原始病灶：resolve() 在「订货号只对应一代」时直接返回，
    # 压根不看 --firmware，于是 SR24 的 V3.3 数字被当成 V3.2 的答案给出去。
    ok("同一型号两代结论相反（SR24 的 V3.2 与 V3.3 不是同一个答案）",
       vc.query(MATRIX, order, firmware="V3.2", limit="retain_area_kb")["result"]
       != vc.query(MATRIX, order, firmware="V3.3", limit="retain_area_kb")["result"])

    # 每一档用自己那代固件问自己，固件核对不许误伤（看 firmware_check，
    # 不看整体 result：--all 会被若干 unknown 的条目拉成待确认，那是正常的）
    self_hit = [d["id"] for d in MATRIX["devices"]
                if vc.query(MATRIX, d["order_codes"][0],
                            firmware=d["firmware_max"], show_all=True)
                .get("firmware_check", {}).get("result") != vc.RESULT_SUPPORTED]
    ok("每档用自己的固件上限问 --all 都能过固件核对", not self_hit, str(self_hit))

    ok("没有固件时不判错配（判不了，不是不支持）",
       "firmware_check" not in vc.query(MATRIX, order, limit="retain_area_kb"))


# ------------------------------------------------- I. 矩阵每个值都能被原样答出
def part_i() -> None:
    print("\n== 九、矩阵里的每个数 / 每格状态，查询都答得一模一样 ==")
    status_result = {"yes": vc.RESULT_SUPPORTED, "no": vc.RESULT_UNSUPPORTED,
                     "unknown": vc.RESULT_UNKNOWN, "partial": vc.RESULT_UNKNOWN}
    bad = []
    for limit_id, spec in MATRIX["limits"].items():
        for dev_id, want in spec["values"].items():
            if want is None:
                continue
            dev = next(d for d in MATRIX["devices"] if d["id"] == dev_id)
            got = vc.query(MATRIX, dev["order_codes"][0],
                           firmware=dev["firmware_max"], limit=limit_id)
            if got.get("value") != want or got.get("result") != vc.RESULT_SUPPORTED:
                bad.append(f"{limit_id}@{dev_id}:{got.get('value')}")
    ok("每个非 null 上限都被原样答出且结论是已核实", not bad, str(bad[:4]))

    bad = []
    for feat_id, spec in MATRIX["features"].items():
        for dev_id, status in spec["status"].items():
            dev = next(d for d in MATRIX["devices"] if d["id"] == dev_id)
            got = vc.query(MATRIX, dev["order_codes"][0],
                           firmware=dev["firmware_max"], feature=feat_id)
            if got.get("result") != status_result.get(status):
                bad.append(f"{feat_id}@{dev_id}:{got.get('result')}")
    ok("功能矩阵每格与查询结论一致", not bad, str(bad[:4]))

    # V3.3 起才有的功能，在 V3.2 档上不得答「支持」——这条是「按新版倒推」的护栏
    v32 = next(d for d in MATRIX["devices"] if d["id"] == "g2_v32")
    v33_only = [f for f, s in MATRIX["features"].items()
                if s.get("since") in ("g2_v33_st32", "g2_v33_sr24")]
    ok("矩阵里确实有 V3.3 起才有的功能（判据没空转）", len(v33_only) >= 2,
       str(v33_only))
    back = [f for f in v33_only
            if vc.query(MATRIX, v32["order_codes"][0], firmware=v32["firmware_max"],
                        feature=f).get("result") == vc.RESULT_SUPPORTED]
    ok("V3.3 起才有的功能在 V3.2 档上一律不答「支持」", not back, str(back))

    ok("version-matrix.md 有来源登记与月度比对一节",
       "## 8. 来源登记与月度比对" in DOC)
    ok("该节写清 page_date 与 fetched_on 为什么必须分开",
       "page_date" in DOC and "fetched_on" in DOC and "必须分开" in DOC)


# ------------------------------------- J. 事实源与页面双向可追溯
ENTRY_DOCS = ("SKILL.md", "references/routing-index.md", "references/tool-index.md")


def part_j() -> None:
    print("\n== 十、事实源与页面双向可追溯 ==")
    pages = {p.name: p.read_text(encoding="utf-8")
             for p in sorted((ROOT / "references").glob("*.md"))}
    allref = "\n".join(pages.values())

    # 一个方向：断言不能只躺在 claims.jsonl 里，得有一页把它讲给用户听。
    # v5.139.0 时 39 条里 31 条没有任何页面引用——事实源齐全，人却读不到。
    uncited = [cid for cid in CLAIMS if cid not in allref]
    ok("每条断言至少被一页引用（不是只躺在 claims.jsonl 里）",
       not uncited, f"{len(uncited)} 条无页面引用：{uncited[:5]}")

    # 另一个方向：页面里点名的键必须真实存在，否则是写错了键名还假装有据可查。
    ids = set(CLAIMS)
    cited = set(re.findall(r"`((?:hw|fw|motion|cam|spec|io)\.[a-z0-9_.]+)`", allref))
    ok("页里引用的 claim_id 都真实存在（写错的键在这里露出来）",
       cited <= ids, str(sorted(cited - ids)[:5]))

    v33 = [cid for cid, c in CLAIMS.items() if c.get("scope") == "V3.3"]
    v32 = [cid for cid, c in CLAIMS.items() if c.get("scope") == "V3.2"]
    delta = pages.get("v33-whats-new.md", "")
    ok("V3.3 的每条断言都进了增量页（新增断言要同步这页）",
       not [c for c in v33 if c not in delta],
       str([c for c in v33 if c not in delta][:5]))
    ok("V3.2 的断言不进增量页（那页只讲 V3.3 相对 V3.2 多什么）",
       not [c for c in v32 if c in delta],
       str([c for c in v32 if c in delta][:5]))

    entry = "\n".join((ROOT / rel).read_text(encoding="utf-8") for rel in ENTRY_DOCS)
    ok("增量页在入口三页里点得到（点不到等于没有这页）",
       "v33-whats-new.md" in entry)

    # 增量页讲的是「V3.2 → V3.3 多了什么」，而这件事现在由 diff 算得出来。
    # 两边必须说的是同一件事：diff 报「新增」的功能，增量页一条都不许漏。
    a, _ = vc.resolve_device(MATRIX, "g2_v32")
    b, _ = vc.resolve_device(MATRIX, "g2_v33_st32")
    d = vc.diff_devices(MATRIX, a, b)
    added = [f["id"] for f in d["features"] if f["change"] == "新增"]
    ok("diff 确实报出了「新增」功能（判据没空转）", len(added) >= 2, str(added))
    ok("diff 报的每条「新增」功能在增量页里都有交代",
       not [f for f in added if f not in delta],
       str([f for f in added if f not in delta]))
    ok("增量页给了自己算一遍的命令（与 diff 同源，不是手抄）",
       "version_check.py diff" in delta)
    ok("增量页写清「由未核实变支持」不等于新增（这条最容易被写成官方新增）",
       "由未核实变支持" in delta)

    # 工具索引第三列说「细节在这一页」，那这一页至少得点名这个工具。
    # 实测 30 页讲完规则、从头到尾没出现过自己的工具名：用户按索引点过去，
    # 只能照条文手算，不知道有个脚本能跑。
    idx = (ROOT / "references" / "tool-index.md").read_text(encoding="utf-8")
    silent = []
    for line in idx.split("\n"):
        if not line.startswith("| `") or line.count("|") < 4:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        tools = re.findall(r"`([a-z0-9_]+)\.py`", cells[0])
        targets = re.findall(r"`references/([a-z0-9\-]+\.md)`", cells[-1])
        for t in tools:
            for pg in targets:
                if t not in pages.get(pg, ""):
                    silent.append(f"{t}→{pg}")
    ok("工具索引指到的页都点名了那个工具（点过去看不到工具名等于白点）",
       not silent, f"{len(silent)} 处：{silent[:5]}")


# ------------------------------------- K. 路由表：一个问句只该落到一行
def _route_rows() -> list[tuple[str, str]]:
    """路由表的数据行：(第一列原话, 第二列目标)。表头与分隔行不算。"""
    rows = []
    for line in (ROOT / "references" / "routing-index.md").read_text(
            encoding="utf-8").split("\n"):
        if not line.startswith("| ") or line.startswith("| ---") \
                or line.startswith("| 你要做的事"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue
        rows.append((re.sub(r"[*`]", "", cells[0]), cells[1]))
    return rows


def _route_tokens(text: str) -> set[str]:
    """中文取 2~3 字片段、英文取整词。路由靠的是词面，不靠语义。"""
    out: set[str] = set()
    cleaned = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", " ", text)
    for word in cleaned.split():
        if re.fullmatch(r"[A-Za-z0-9_.\-]+", word):
            if len(word) >= 2:
                out.add(word.lower())
        else:
            for n in (2, 3):
                for i in range(len(word) - n + 1):
                    out.add(word[i:i + n])
    return out


def part_k() -> None:
    print("\n== 十一、路由表：能分辨、覆盖得住 ==")
    rows = _route_rows()
    ok("路由表至少有 100 行（判据没空转）", len(rows) >= 100, str(len(rows)))

    # 1) 两两不撞车：同一个问题两行都能接，模型就会随便挑一行。
    toks = [_route_tokens(q) for q, _ in rows]
    df: dict[str, int] = {}
    for t in toks:
        for x in t:
            df[x] = df.get(x, 0) + 1
    n = len(toks)
    idf = {x: math.log((n + 1) / (d + 0.5)) for x, d in df.items()}
    weight = [sum(idf[x] for x in t) for t in toks]

    def sim(i: int, j: int) -> float:
        if not weight[i] or not weight[j]:
            return 0.0
        shared = sum(idf[x] for x in (toks[i] & toks[j]))
        return shared / min(weight[i], weight[j])

    worst, pair = 0.0, ("", "")
    for i in range(n):
        for j in range(i + 1, n):
            s = sim(i, j)
            if s > worst:
                worst, pair = s, (rows[i][0], rows[j][0])
    ok("任意两行的问句都不撞车（最像的一对也低于 0.45）",
       worst < 0.45, f"{worst:.2f}：{pair[0][:24]} / {pair[1][:24]}")

    # 2) 覆盖率：用户按「我要做什么」找页，路由表得真能指到绝大多数页。
    # （曾经想用「目标页回显行里原话」当判据，反向测试推翻了它：把一行故意指到
    #  不相干的页，「同一个」这种三字套话任何页都有，判据照样绿。永远成立的判据
    #  不算判据，所以这里换成覆盖率——删掉几行路由就会掉下来。）
    routed = set()
    for _, cell in rows:
        routed.update(re.findall(r"`references/([a-z0-9\-]+\.md)`", cell))
    total = {p.name for p in (ROOT / "references").glob("*.md")}
    ratio = len(routed & total) / len(total)
    ok("路由表覆盖至少 90% 的参考页（按问题找得到页，而不是只能按工具找）",
       ratio >= 0.90, f"{len(routed & total)}/{len(total)} = {ratio:.0%}；"
                      f"没被指到的：{sorted(total - routed)[:4]}")

    ok("路由行指到的页都真实存在",
       all(not re.findall(r"`references/([a-z0-9\-]+\.md)`", c)
           or all((ROOT / "references" / g).is_file()
                  for g in re.findall(r"`references/([a-z0-9\-]+\.md)`", c))
           for _, c in rows))


# ------------------------------- L. 页 ↔ 代码：高风险页逐条对齐
def part_l() -> None:
    print("\n== 十二、页与代码常量逐条对齐（高风险页）==")

    # 1) 「官方原文摘录在 scripts/x.py 头部」这句指针，本身得是真的：
    #    脚本里既要有成段的「」摘录，也要有页号。指针变空话比没有指针更坏——
    #    读者以为有出处，去翻却什么也没有。
    empty = []
    pointed = 0
    for p in sorted((ROOT / "references").glob("*.md")):
        m = re.search(r"官方原文逐条摘录在 `scripts/([a-z0-9_]+\.py)` 头部",
                      p.read_text(encoding="utf-8"))
        if not m:
            continue
        pointed += 1
        sp = ROOT / "scripts" / m.group(1)
        src = sp.read_text(encoding="utf-8") if sp.is_file() else ""
        quotes = src.count("「")
        ids = len(re.findall(r"S\d{4}|materialaggregation_\d+", src))
        if quotes < 3 or ids < 1:
            empty.append(f"{p.name}→{m.group(1)}(引文{quotes}/页号{ids})")
    ok("带「摘录在脚本头」指针的页确实有摘录（不是空话）",
       pointed >= 15 and not empty, f"{pointed} 页；空话 {empty[:3]}")

    # 2) 扭矩三条：页上那张表就是代码里的常量。改一边不改另一边，这里就红。
    page = (ROOT / "references" / "g2-torque.md").read_text(encoding="utf-8")
    ok("扭矩页的报文与代码一致（Control/Range 750，Limiting 105）",
       str(tq.MSG_750) in page and str(tq.MSG_105) in page
       and tq.MSG_FOR[tq.CMD_LIM] == tq.MSG_105
       and tq.MSG_FOR[tq.CMD_CTRL] == tq.MSG_750,
       f"{tq.MSG_750}/{tq.MSG_105}")
    ok("扭矩页的单位与代码一致（Control 是 Nm，另两条是 %）",
       tq.UNIT_FOR[tq.CMD_CTRL] == "Nm" and tq.UNIT_FOR[tq.CMD_LIM] == "%"
       and "Nm" in page and "%" in page)
    ok("扭矩页的有效范围与代码一致（±200% / [0,100] / [0,200] 与 [-200,0]）",
       str(tq.TORQUE_MAX_PCT) in page
       and (tq.LIMIT_MIN, tq.LIMIT_MAX) == (0, 100)
       and (tq.RANGE_UPPER_MIN, tq.RANGE_UPPER_MAX) == (0, 200)
       and (tq.RANGE_LOWER_MIN, tq.RANGE_LOWER_MAX) == (-200, 0)
       and "200" in page and "100" in page)
    ok("扭矩页的「静默改成 2 倍基准」与代码倍数一致",
       f"{tq.RANGE_OVER_FACTOR} 倍" in page, str(tq.RANGE_OVER_FACTOR))
    ok("扭矩页把 TQ7 说成不报错（代码里是 WARN，不是 ERROR）",
       tq.SEVERITY["TQ7"] == "WARN" and "TQ7" in page and "WARN" in page,
       tq.SEVERITY["TQ7"])

    # 3) 单轴运动：页里只引了官方明写的两个码，代码里也必须是这两个，不许扩。
    mpage = (ROOT / "references" / "g2-move-cmd.md").read_text(encoding="utf-8")
    ok("运动页的两个错误码与代码一致（16#1080 / 0x1038）",
       "16#1080" in mpage and "0x1038" in mpage
       and "16#1080" in mv._CODE_DESC["MV7"] and "0x1038" in mv._CODE_DESC["MV8"])
    ok("代码没有自己编第三个错误码（官方这两页只给了两个）",
       len(re.findall(r"1[06]#[0-9A-Fa-f]{3}|0x1[0-9A-Fa-f]{3}",
                      " ".join(mv._CODE_DESC.values()))) == 2,
       str(re.findall(r"1[06]#[0-9A-Fa-f]{3}|0x1[0-9A-Fa-f]{3}",
                      " ".join(mv._CODE_DESC.values()))))

    # 4) 「一条 MBUS_MSG 能读多少」这条事实抄在三处：RTU 页、TCP 页、脚本常量。
    #    v5.158.0 咬到的：RTU 页与脚本都写成「120 字（或位）」，只有 TCP 页写对
    #    了「1920 位 / 120 字」——同一台 PLC 的两条通信指令，两个页给出两个答案。
    rtu = (ROOT / "references" / "modbus-master.md").read_text(encoding="utf-8")
    tcp = (ROOT / "references" / "modbus-tcp.md").read_text(encoding="utf-8")
    ok("RTU 页与脚本的位上限同数（1920）",
       f"{mmc.MAX_BITS}" in rtu and mmc.count_limit("coil")[0] == mmc.MAX_BITS,
       f"{mmc.MAX_BITS}")
    ok("RTU 页与脚本的字上限同数（120）",
       f"{mmc.MAX_WORDS}" in rtu and mmc.count_limit("holding")[0] == mmc.MAX_WORDS,
       f"{mmc.MAX_WORDS}")
    ok("TCP 页也写着 1920 位（两条通信指令不许各说一套）",
       "1920" in tcp, "modbus-tcp.md 里没有 1920")
    ok("RTU 页把 120 与 1920 说成同一个上限（不是两条规则）",
       "同一个上限" in rtu and "240" in rtu)
    ok("RTU 页点明「别把 120 套到位上」",
       "别把 120 套到位上" in rtu)


def part_m() -> None:
    print("\n== 十三、PID 回路数：矩阵 / pid_check / 两页 同源 ==")
    # v5.146.0 咬到的：矩阵把 -0AA1 也写成 8，而 `pid_check` 与 `pid-check.md` 都写
    # 「V2.8 及以上 16 个、只有 -0AA1 能升到 V2.8」。同一台 SR20-0AA1，
    # 问 `version_check` 答「已核实 8 路」、问 `pid_check` 判 16——两个工具各说一套，
    # 而各自的回归都是绿的。这就是「同一件事被写两遍」最典型的漏网方式：
    # 数字不同的时候 `doc_number_check` 抓得住，**同一个数字被安到不同条件上**它抓不住。
    lim = MATRIX["limits"]["pid_loops"]
    ok("矩阵 -0AA0 = 8（固件上限 V2.5.1，低于 V2.8）",
       lim["values"]["v2_aa0"] == 8, str(lim["values"]["v2_aa0"]))
    ok("矩阵 -0AA1 = 16（固件上限 V2.8.2.1，V2.8 起 16 个）",
       lim["values"]["v2_aa1"] == 16, str(lim["values"]["v2_aa1"]))
    ok("pid_check 的常量与矩阵同一门槛（8 / 16，分界 V2.8）",
       pid.LOOPS_OLD == 8 and pid.LOOPS_V28 == 16 and pid.FW_V28 == (2, 8))
    ok("pid_check：V2.7 判 8、V2.8 判 16",
       pid.loop_limit((2, 7)) == 8 and pid.loop_limit((2, 8)) == 16)

    # 逐机型自动比对：矩阵里给了数字的，必须等于「按该机型固件上限过门槛」算出来的数。
    # 空值（G1 V3.0 / G2 V3.1）不算错——那两代没读到逐版页，标待确认是对的。
    bad = []
    for d in MATRIX["devices"]:
        val = lim["values"].get(d["id"])
        if val is None:
            continue
        want = pid.loop_limit(_claims.fw_tuple(d["firmware_max"]))
        if val != want:
            bad.append(f"{d['id']}（固件上限 {d['firmware_max']}）: {val} ≠ {want}")
    ok("矩阵每个非空值都等于「按固件门槛」算出来的数", not bad, "；".join(bad))

    # 门槛句必须留在 note 里：只写数字不写条件，8 会被读成「所有 V2 都是 8」。
    ok("矩阵 note 写明门槛是固件 V2.8、且只有 -0AA1 能升",
       "V2.8 及以上" in lim["note"] and "-0AA1" in lim["note"], lim["note"][:60])

    pidpage = (ROOT / "references" / "pid-check.md").read_text(encoding="utf-8")
    portpage = (ROOT / "references" / "g2-pid-port.md").read_text(encoding="utf-8")
    ok("pid-check.md 写明 -0AA1 是 16、-0AA0 是 8",
       "-0AA1" in pidpage and "16" in pidpage and "8" in pidpage)
    ok("pid-check.md 指到矩阵同一格（两处谁改都要一起改）",
       "pid_loops" in pidpage and "version_check.py" in pidpage)
    ok("g2-pid-port.md 不再声称「G1 一样 16 路」（矩阵里 G1 是待确认）",
       "G1 一样 16 路" not in portpage)

    rc8, out8 = run(vc.main, ["query", "--order", "6ES7288-1SR20-0AA0",
                              "--limit", "pid_loops"])
    rc16, out16 = run(vc.main, ["query", "--order", "6ES7288-1SR20-0AA1",
                                "--limit", "pid_loops"])
    ok("CLI：SR20-0AA0 答 8 路", rc8 == 0 and "= 8 路" in out8, out8[:80])
    ok("CLI：SR20-0AA1 答 16 路", rc16 == 0 and "= 16 路" in out16, out16[:80])


def part_n() -> None:
    print("\n== 十四、按代写的数字：矩阵 / 工具 / 页 三处不许各说一套 ==")
    # 这一类错和「数字不一致」不同：数字单看都对，被安到了**不同的条件**上。
    # `doc_number_check` 只比「文档数字 vs 产物」，比不出这一层。
    # 两处实例：
    #   ① 可扩展模块数：矩阵 V3.1 是 `?`、`power-budget.md` 写「G2（V3.1 起）16」、
    #      `power_budget` 却按 5V 供电表的桶把 V3.1/V3.2 判成 G1 的 8 个——
    #      G2 用户插 10 个模块会被报「超了」。
    #   ② PROFINET 台数：矩阵 V3.2 是 10，两页却写「只有 V3.3 是 10 / V3.1 V3.2 待确认」。
    lim = MATRIX["limits"]["expansion_modules"]
    ok("矩阵 G2 从 V3.1 起就是 16 个（与 V3.2/V3.3 同值）",
       lim["values"]["g2_v31"] == lim["values"]["g2_v32"] == lim["values"]["g2_v33_st32"] == 16,
       str(lim["values"]))

    bad = []
    for d in MATRIX["devices"]:
        val = lim["values"].get(d["id"])
        if val is None:
            continue
        want = power.limits_for(d["firmware_max"], "SR40")[0]
        if val != want:
            bad.append(f"{d['id']}（固件上限 {d['firmware_max']}）: 矩阵 {val} ≠ 工具 {want}")
    ok("矩阵每个非空值都等于 power_budget 按同一固件算出的模块上限", not bad, "；".join(bad))

    ok("power_budget：V3.2 的 G2 是 16 个（不是 G1 的 8 个）",
       power.limits_for("V3.2", "ST32") == (16, 2), str(power.limits_for("V3.2", "ST32")))
    ok("power_budget：V3.0 的 G1 仍是 8 个",
       power.limits_for("V3.0", "ST40") == (8, 2), str(power.limits_for("V3.0", "ST40")))

    pbpage = (ROOT / "references" / "power-budget.md").read_text(encoding="utf-8")
    ok("power-budget.md 写「G2（V3.1 起）16」", "G2（V3.1 起）" in pbpage and "16" in pbpage)

    rc, out = run(power.main, ["map"])
    ok("power_budget map 的个数表行名是「V3.1 起（G2）」，不是只写 V3.3",
       "V3.1 起（G2）" in out and rc == 0, out[:200])
    _off = power.render([], [], [], {"cpu": "ST40", "cpu_raw": "ST40", "fw": "V3",
                                     "fw_raw": "V3.0", "inputs": 24, "margin": 0.2})
    _line = next((l for l in _off.splitlines() if "扩展个数" in l), "")
    ok("「官方口径」里的扩展个数与个数表同一套数（V3.0 8 个 / G2 16 个）",
       "V3.0 8 个" in _line and "G2（V3.1 起）16 个" in _line, _line)

    # 回显：`--fw V3.2` 不许被写成「固件 V3.0」（桶名进了报告，等于答错型号）
    rc, out = run(power.main, ["calc", "--cpu", "ST32", "--fw", "V3.2"])
    ok("calc 回显用户写的固件 V3.2", "固件 V3.2" in out and "固件 V3.0" not in out, out[:120])
    ok("calc 的个数行按 16 判", "扩展模块 0 / 16" in out, out[:200])

    # ② PROFINET 台数
    pio = MATRIX["limits"]["profinet_io_devices"]
    ok("矩阵：G2 V3.2 与 V3.3 都是 10 台",
       pio["values"]["g2_v32"] == pio["values"]["g2_v33_st32"] == 10, str(pio["values"]))
    ok("矩阵：G2 V3.1 仍是 null（没读到逐版页，别顺手填）",
       pio["values"]["g2_v31"] is None, str(pio["values"]["g2_v31"]))

    # ③ 高速计数器路数：`hsc_check.py` 一直按 4/6/8 判，矩阵却几乎全空——
    # 同一台机器，问 version_check 答「待确认」，问 hsc_check 按 6 路判。
    hsc = MATRIX["limits"]["hsc_channels"]
    _model_of = {"v2_aa0": "ST40", "v2_aa1": "ST40", "g1_v30": "ST40"}
    bad = []
    for d in MATRIX["devices"]:
        val = hsc["values"].get(d["id"])
        if val is None:
            continue
        fw = _claims.fw_tuple(d["firmware_max"])
        cap = hsc_tool.capacity(_model_of.get(d["id"], "ST32"), (fw[0], fw[1]) if fw else None)
        want = cap["count"] if cap else None
        if val != want:
            bad.append(f"{d['id']}（固件上限 {d['firmware_max']}）: 矩阵 {val} ≠ 工具 {want}")
    ok("矩阵每个高速计数器路数都等于 hsc_check 按同一固件算出的路数", not bad, "；".join(bad))
    ok("hsc_check 的分档与矩阵同一套（V2.2 及以下 4、V2.3 起 6、V3.0 起 8）",
       hsc_tool.capacity("ST40", (2, 2))["count"] == 4
       and hsc_tool.capacity("ST40", (2, 3))["count"] == 6
       and hsc_tool.capacity("ST40", (3, 0))["count"] == 8)
    ok("矩阵 note 点明「路数不等于正交路数」", "不等于正交路数" in hsc["note"])
    ok("version-matrix.md 不再写「10 台 … 只归 V3.3」",
       "10 台 PROFINET IO 设备只归 V3.3" not in DOC)
    topo = (ROOT / "references" / "profinet-topology.md").read_text(encoding="utf-8")
    ok("profinet-topology.md 写明 V3.2 与 V3.3 都是 10 台",
       "V3.2 与 V3.3 都是 10 台" in topo)
    ok("profinet-topology.md 不再说「G2 V3.1/V3.2 未读到」",
       "V3.1/V3.2 未读到" not in topo)


# --------------------------- O. 门禁数字：页里写的上限 = 代码里的常量
# v5.163.0 咬到的：`tool-catalog.md` 写着「`SKILL.md` 全文 ≤60,000 字符」，而
# v5.139.0 早把 `SIZE_BUDGET["SKILL.md"]` 收到 10,000——文档把门禁说宽了六倍。
# 读者照文档算「还能加五万多字」，加到两万时 `package_check` 才红，而那时他已经
# 把细节搬回入口了。同族第二件事：参考页里那些**没人能现算**的精确字符数
# （搬走之前的入口有多大、上一版的 description 有多长），历史文件已经不在包里，
# 写精确值等于立一个永远核不了的数——要写就写量级，要核现值就跑 `--budget`。
_PRECISE_CHARS_RE = re.compile(r"\d{1,3}(?:,\d{3})+\s*字符")


def _char_allow() -> set[str]:
    """允许写精确值的字符数：就是预算阈值本身（它们是常量，有工具钉着）。"""
    return {f"{n:,}" for n in pkg.SIZE_BUDGET.values()} | {f"{pkg.DESC_MAX:,}"}


def _precise_char_hits(text: str) -> list[str]:
    """参考页里「带千分位的精确字符数」，白名单（预算阈值）之外的全算可疑。"""
    allow = _char_allow()
    return [m.group() for m in _PRECISE_CHARS_RE.finditer(text)
            if m.group().split()[0] not in allow]


def part_o() -> None:
    print("\n== 十五、门禁数字与体量叙述：页里的上限必须等于代码常量 ==")

    # 1) 「`SKILL.md` 全文 ≤N 字符」这句在几页里各写一遍，N 必须等于 SIZE_BUDGET。
    budget = pkg.SIZE_BUDGET["SKILL.md"]
    bad, seen = [], 0
    for p in sorted((ROOT / "references").glob("*.md")):
        for m in re.finditer(r"`SKILL\.md`[^。\n]{0,24}?≤\s*([\d,]+)\s*字符",
                             p.read_text(encoding="utf-8")):
            seen += 1
            n = int(m.group(1).replace(",", ""))
            if n != budget:
                bad.append(f"{p.name}: {n}")
    ok(f"页里写的 SKILL.md 体量上限等于代码常量（{budget}）",
       seen >= 2 and not bad, f"命中 {seen} 处；不符 {bad}")

    # 2) `DESC_MAX` 那个数也一样：页里写 1200，代码里就得是 1200。
    bad = []
    for p in sorted((ROOT / "references").glob("*.md")):
        for m in re.finditer(r"DESC_MAX`?\s*（\s*([\d,]+)\s*字符",
                             p.read_text(encoding="utf-8")):
            if int(m.group(1).replace(",", "")) != pkg.DESC_MAX:
                bad.append(f"{p.name}: {m.group(1)}")
    ok(f"页里写的 description 上限等于代码常量（{pkg.DESC_MAX}）", not bad, "；".join(bad))

    # 3) 参考页里不写核不了的精确字符数。
    hits = []
    for p in sorted((ROOT / "references").glob("*.md")):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for h in _precise_char_hits(line):
                hits.append(f"{p.name}:{i} {h}")
    ok("参考页里不写「没人能现算」的精确字符数", not hits, "；".join(hits[:5]))

    # 自带三条防空跑：白名单真的会被命中、塞个现值必须报、塞个阈值不许报。
    ok("白名单机制不是死的（阈值本身仍能写）",
       bool(_char_allow()) and not _precise_char_hits(f"全文 ≤{budget:,} 字符"))
    ok("反向：塞一个现值（6,325 字符）必须被报",
       _precise_char_hits("入口现在是 6,325 字符") == ["6,325 字符"])
    ok("反向：塞一个历史体量（17,995 字符）必须被报",
       _precise_char_hits("搬走之前占 17,995 字符") == ["17,995 字符"])


# ------------------------- P. 判据码：声明了就得发得出，发出了就得查得到
# v5.165.0 咬到的：`profinet_map.py` 有 16 个判据码 P1–P16，`CHECK_CODES` 上方的注释
# 写着「doc_xref_check 的 DX3 与 **codes 子命令**读这一份」——而 `codes` 子命令从来
# 不存在（子命令只有 rules / name / check），参考页里 P 码也一个都没提。
# 于是用户看到 `[P16] WARN` 既翻不到、也查不到。**注释承诺了不存在的东西**，
# 与 `package_check` 的 C6 幽灵判据同族：声明的必须真的发得出、真的查得到。
import ast as _ast

_RANGE_RE = re.compile(r"\b([A-Z]{1,3})(\d+)\s*[–\-—~]\s*\1(\d+)\b")


def _codes_explained(text: str, codes: set[str]) -> list[str]:
    """页里对每个码有没有交代：逐个出现，或用 `S1–S6` 这种区间写法盖住。

    区间写法是合法的（`symbol-table.md` 就写「查地址一致性 S1–S6」，不逼它把
    六个码逐个列），但它比逐个写弱：区间里某个码可能早就不存在了。所以只把
    「连区间都盖不住」的码算缺。
    """
    spans: dict[str, list[tuple[int, int]]] = {}
    for m in _RANGE_RE.finditer(text):
        spans.setdefault(m.group(1), []).append((int(m.group(2)), int(m.group(3))))
    missing = []
    for c in sorted(codes):
        if re.search(rf"\b{re.escape(c)}\b", text):
            continue
        mm = re.match(r"([A-Z]{1,3})(\d+)$", c)
        if mm:
            n = int(mm.group(2))
            if any(lo <= n <= hi for lo, hi in spans.get(mm.group(1), [])):
                continue
        missing.append(c)
    return missing


def _check_codes_of(src: str) -> set[str] | None:
    """静态取 `CHECK_CODES`。动态构造（`tuple(f"DX{i}" for i in ...)`）返回 None。"""
    try:
        tree = _ast.parse(src)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, _ast.Assign):
            for tg in node.targets:
                if isinstance(tg, _ast.Name) and tg.id == "CHECK_CODES":
                    try:
                        return {str(x) for x in _ast.literal_eval(node.value)}
                    except Exception:
                        return None
    return None


def _ghost_codes(src: str, codes: set[str]) -> list[str]:
    """声明了却从不发出的码。

    要剔两类行，少剔一类判据就永远为真：
    ① **注释行**——注释里写「从来没发出过 P16」，那个带引号的码会被正则当成发出；
    ② **`CHECK_CODES = (...)` 那几行本身**——声明自己的字面量当然长得像「发出」，
       不剔掉的话每个码都能在声明里找到，这条判据一次都不会响。
    第 ② 类是第一版漏的：样本 `CHECK_CODES = ("P1",)` + 别处从不发 P1，
    第一版判成「没有幽灵码」。**判据自己假绿的时候，它看起来跟真绿一模一样。**
    ③ **「码 → 说明」字典的键**——`CODE_DESC = {"P12": ("WARN", …)}` 里的 `"P12"`
       也是声明，不是发出。这一层是第二版漏的：把 `add("P12", …)` 改成 `add("P13", …)`
       之后判据照样 PASS，因为 `CODE_DESC` 的键把它救了。判法是**后面紧跟冒号的
       字面量一律不算**（dict key 才那样写，`{"code": "P12", …}` 跟的是逗号）。
    """
    try:
        tree = _ast.parse(src)
    except SyntaxError:
        return sorted(codes)
    skip: set[int] = set()
    for node in tree.body:
        if isinstance(node, _ast.Assign):
            for tg in node.targets:
                if isinstance(tg, _ast.Name) and tg.id == "CHECK_CODES":
                    skip.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    body = "\n".join(l for i, l in enumerate(src.splitlines(), 1)
                     if i not in skip and not l.lstrip().startswith("#"))
    emitted = {m.group(1) for m in re.finditer(
        r'[\["]([A-Z]{1,3}\d+[a-z]?)[\]"](?!\s*:)', body)}
    return sorted(c for c in codes if c not in emitted)


def _page_of() -> dict[str, str]:
    """从 `tool-index.md` 解析「脚本 → 参考页」。"""
    out = {}
    idx = (ROOT / "references" / "tool-index.md").read_text(encoding="utf-8")
    for line in idx.splitlines():
        m = re.match(r"\| `([a-z0-9_]+\.py)` \|.*?\| `([^`]+\.md)` \|", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def part_p() -> None:
    print("\n== 十六、判据码：声明了要发得出，发出了要查得到 ==")

    page_of = _page_of()
    ghosts, no_entry, checked = [], [], 0
    for sp in sorted((ROOT / "scripts").glob("*.py")):
        src = sp.read_text(encoding="utf-8")
        if "CHECK_CODES" not in src:
            continue
        codes = _check_codes_of(src)
        if not codes:
            continue
        checked += 1

        g = _ghost_codes(src, codes)
        if g:
            ghosts.append(f"{sp.name}: {g}")

        # 用户从哪儿查码：参考页逐个（或区间）解释，或者工具自带 `codes` 子命令。
        page = page_of.get(sp.name)
        explained = False
        if page and (ROOT / page).is_file():
            text = (ROOT / page).read_text(encoding="utf-8")
            explained = not _codes_explained(text, codes)
        has_codes_cmd = bool(re.search(r'add_parser\(\s*"codes"', src))
        if not explained and not has_codes_cmd:
            no_entry.append(f"{sp.name}→{page or '(无页)'}: "
                            f"{_codes_explained((ROOT / page).read_text(encoding='utf-8'), codes) if page and (ROOT / page).is_file() else sorted(codes)[:4]}")

    ok("扫到的带 CHECK_CODES 的脚本数合理（≥50；动态构造的取不到，跳过）",
       checked >= 50, str(checked))
    ok("没有「声明了却从不发出」的幽灵码", not ghosts, "；".join(ghosts[:4]))
    ok("每个码都能被用户查到（参考页解释 或 工具自带 codes 子命令）",
       not no_entry, "；".join(no_entry[:4]))

    # profinet_map 的 CODE_DESC 必须覆盖 CHECK_CODES——少一个键，`codes` 就 KeyError。
    pm = (ROOT / "scripts" / "profinet_map.py").read_text(encoding="utf-8")
    ok("profinet_map 的 CODE_DESC 键集等于 CHECK_CODES（codes 不会 KeyError）",
       set(pmc.CODE_DESC) == set(pmc.CHECK_CODES),
       f"差 {sorted(set(pmc.CHECK_CODES) - set(pmc.CODE_DESC))}")
    rc, out = run(pmc.main, ["codes"])
    ok("profinet_map codes 能把 16 个码全列出来", rc == 0
       and all(c in out for c in pmc.CHECK_CODES), out[:120])
    rc, out = run(pmc.main, ["codes", "--json"])
    ok("profinet_map codes --json 是「码 → 严重级 + 含义」的对象",
       rc == 0 and json.loads(out).keys() == set(pmc.CHECK_CODES))

    # 防空跑三条：区间写法能识别、塞幽灵码必须报、塞个没交代的码必须报。
    ok("区间写法能识别（`S1–S6` 盖住 S3）",
       _codes_explained("查地址一致性 S1–S6", {"S1", "S3", "S6"}) == [])
    ok("反向：塞一个没交代的码必须报",
       _codes_explained("只写了 S1 和 S6", {"S1", "S3", "S6"}) == ["S3"])
    ok("反向：注释里写过的码不算发出（幽灵码判据不被注释骗）",
       _ghost_codes('CHECK_CODES = ("P1",)\n# 从来没发出过 P1\nx = 1\n', {"P1"}) == ["P1"])


def main() -> int:
    part_a()
    part_b()
    part_c()
    part_d()
    part_e()
    part_f()
    part_g()
    part_h()
    part_i()
    part_j()
    part_k()
    part_l()
    part_m()
    part_n()
    part_o()
    part_p()
    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
