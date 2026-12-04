#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_version_matrix.py —— 版本能力矩阵回归（纯离线，不联网、不开软件）。

钉三类事：

1. **跨代结论必须分开**。V3.2 不支持 IRT 轴组、V3.3 支持；I/O 变量表导入只有 V3.3 有。
   这两条是本轮最容易被"顺手回填"的地方，所以逐条断言。
2. **不知道就答不知道**。未知订货号、跨多代只给订货号、官方页面互相矛盾，
   都必须落到「待确认」（退出码 2），不许被悄悄当成支持或当成不支持。
3. **数据与文档一致**。`references/version-matrix.md` 里的三张表由
   `version_check.py markdown` 生成，测试逐行比对，防止改了 JSON 忘了刷文档。

跑法：python tests/test_version_matrix.py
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


import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import version_check as vc  # noqa: E402

PASS = 0
FAIL = 0
MATRIX = vc.load_matrix()
DOC = (ROOT / "references" / "version-matrix.md").read_text(encoding="utf-8")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  → {detail}" if detail else ""))


def ask(order: str, **kw) -> dict:
    return vc.query(MATRIX, order, **kw)


def expect(name: str, order: str, want: str, **kw) -> dict:
    """断言结论词与退出码同时对上（结论对了但退出码错了，脚本里一样会误判）。"""
    p = ask(order, **kw)
    ok = p["result"] == want and vc.exit_code(p) == vc.RESULT_EXIT[want]
    detail = f"got {p['result']}/{vc.exit_code(p)}，期望 {want}/{vc.RESULT_EXIT[want]}"
    check(name, ok, detail)
    return p


def main() -> int:
    # ---- 1. 定代：一个订货号跨多代时必须要求补固件 ---------------------- #
    p = expect("ST32 只给订货号 → 待确认（跨 V3.1/3.2/3.3）",
               "6ES7288-1ST32-0AA0", vc.RESULT_UNKNOWN, feature="irt_axis_group")
    check("跨代待确认时列出 3 个候选",
          len(p.get("candidates") or []) == 3, str(p.get("candidates")))

    for fw, dev in (("V3.1", "g2_v31"), ("V3.2", "g2_v32"),
                    ("V3.3", "g2_v33_st32")):
        q = ask("6ES7288-1ST32-0AA0", firmware=fw, feature="data_log")
        check(f"ST32 + 固件 {fw} → 定到 {dev}",
              (q.get("device") or {}).get("id") == dev,
              str((q.get("device") or {}).get("id")))

    q = ask("6ES7288-1ST32-0AA0", software="V3.2", feature="data_log")
    check("只给软件 V3.2 也能定代", (q.get("device") or {}).get("id") == "g2_v32",
          str((q.get("device") or {}).get("id")))

    q = ask("6es7 288-1st32-0aa0", firmware="v3.3", feature="data_log")
    check("带空格、小写的铭牌写法也能查",
          (q.get("device") or {}).get("id") == "g2_v33_st32",
          str((q.get("device") or {}).get("id")))

    q = ask("1SR24-0AA0", feature="data_log")
    check("省略厂商标识的后缀写法能命中且标记 suffix",
          (q.get("device") or {}).get("id") == "g2_v33_sr24" and q.get("match") == "suffix",
          f"{q.get('match')} / {(q.get('device') or {}).get('id')}")

    # ---- 2. 本轮最关键的两条分界 ---------------------------------------- #
    expect("V3.3 + IRT 轴组 → 支持", "6ES7288-1ST32-0AA0", vc.RESULT_SUPPORTED,
           firmware="V3.3", feature="irt_axis_group")
    expect("V3.2 + IRT 轴组 → 不支持", "6ES7288-1ST32-0AA0", vc.RESULT_UNSUPPORTED,
           firmware="V3.2", feature="irt_axis_group")
    expect("V3.1 + IRT 轴组 → 待确认（该代没读到逐条说明）",
           "6ES7288-1ST32-0AA0", vc.RESULT_UNKNOWN,
           firmware="V3.1", feature="irt_axis_group")
    expect("V3.0 G1 + IRT 轴组 → 不支持", "6ES7288-1ST40-0AA2", vc.RESULT_UNSUPPORTED,
           feature="irt_axis_group")
    expect("V2 + IRT 轴组 → 不支持", "6ES7288-1SR20-0AA0", vc.RESULT_UNSUPPORTED,
           feature="irt_axis_group")

    expect("V3.3 + I/O 变量表导入 → 支持", "6ES7288-1SR24-0AA0", vc.RESULT_SUPPORTED,
           firmware="V3.3", feature="io_variable_table_import")
    expect("V3.2 + I/O 变量表导入 → 不支持", "6ES7288-1ST32-0AA0", vc.RESULT_UNSUPPORTED,
           firmware="V3.2", feature="io_variable_table_import")
    expect("V3.2 + 变量表导入 → 支持（V3.2 起才有）", "6ES7288-1ST32-0AA0",
           vc.RESULT_SUPPORTED, firmware="V3.2", feature="variable_table_import")
    expect("V3.0 + 变量表导入 → 不支持", "6ES7288-1ST40-0AA2", vc.RESULT_UNSUPPORTED,
           feature="variable_table_import")
    expect("V2 + 变量表导入 → 不支持", "6ES7288-1SR20-0AA0", vc.RESULT_UNSUPPORTED,
           feature="variable_table_import")

    # ---- 3. 老功能不能被"V3 新增"带偏 ----------------------------------- #
    for feat in ("profinet_io_controller", "profinet_i_device", "data_log"):
        expect(f"V2 支持 {feat}（不是 V3 新增）", "6ES7288-1SR20-0AA0",
               vc.RESULT_SUPPORTED, feature=feat)
    expect("V2 不需要 Put/Get 服务器开关", "6ES7288-1SR20-0AA0",
           vc.RESULT_UNSUPPORTED, feature="putget_server_required")
    expect("V3.0 需要 Put/Get 服务器开关", "6ES7288-1ST40-0AA2",
           vc.RESULT_SUPPORTED, feature="putget_server_required")
    expect("V3.0 有访问控制", "6ES7288-1ST40-0AA2", vc.RESULT_SUPPORTED,
           feature="access_control")
    expect("V2 没有访问控制", "6ES7288-1SR20-0AA0", vc.RESULT_UNSUPPORTED,
           feature="access_control")

    # ---- 4. 数值上限：有数字给数字，没数字不许顶 ------------------------ #
    for order, want in (("6ES7288-1SR20-0AA0", 10), ("6ES7288-1SR20-0AA1", 12),
                        ("6ES7288-1ST40-0AA2", 40)):
        q = ask(order, limit="retain_area_kb")
        check(f"{order} 保持区上限 = {want} KB",
              q.get("value") == want and vc.exit_code(q) == 0, str(q.get("value")))

    q = ask("6ES7288-1ST32-0AA0", firmware="V3.3", limit="retain_area_kb")
    check("G2 V3.3 保持区上限未核实 → 待确认（不许拿 V3.0 的 40 顶）",
          q.get("value") is None and q["result"] == vc.RESULT_UNKNOWN
          and vc.exit_code(q) == 2, f"{q.get('value')} / {q['result']}")

    q = ask("6ES7288-1SR20-0AA0", limit="sm_symbols")
    check("V2 系统符号 279 条", q.get("value") == 279, str(q.get("value")))
    q = ask("6ES7288-1ST40-0AA2", limit="sm_symbols")
    check("G1 系统符号 389 条", q.get("value") == 389, str(q.get("value")))
    q = ask("6ES7288-1SR24-0AA0", firmware="V3.3", limit="sm_symbols")
    check("G2 系统符号 448 条", q.get("value") == 448, str(q.get("value")))

    q = ask("6ES7288-1SR20-0AA0", limit="profinet_io_devices")
    check("传统 PROFINET 8 台", q.get("value") == 8, str(q.get("value")))
    q = ask("6ES7288-1SR24-0AA0", firmware="V3.3", limit="profinet_io_devices")
    check("G2 V3.3 PROFINET 10 台", q.get("value") == 10, str(q.get("value")))
    # 这条原来写的是 `SR24 + V3.2 → 10 台（S5589 补）`。数字本身没错，但挂错了型号：
    # SR24 是 V3.3 才有的机型，V3.2 上根本没有它。旧实现里「订货号只对应一代」时
    # 直接返回、不看 --firmware，于是这条断言把「按相邻代倒推」固化成了「通过」。
    # 现在 V3.2 的 10 台走 ST32 的 V3.2 档，SR24 @ V3.2 单独钉一条拒绝。
    q = ask("6ES7288-1ST32-0AA0", firmware="V3.2", limit="profinet_io_devices")
    check("G2 V3.2 PROFINET 10 台（S5589 补）", q.get("value") == 10,
          str(q.get("value")))
    q = ask("6ES7288-1SR24-0AA0", firmware="V3.2", limit="profinet_io_devices")
    check("SR24 在 V3.2 上被拒（不按相邻代给数字）",
          q.get("result") == "unsupported" and q.get("value") is None,
          f"{q.get('result')} / {q.get('value')}")
    q = ask("6ES7288-1SR20-0AA0", limit="pid_loops")
    check("传统 PID 8 路", q.get("value") == 8, str(q.get("value")))
    q = ask("6ES7288-1SR24-0AA0", firmware="V3.3", limit="pid_loops")
    check("G2 V3.3 PID 16 路", q.get("value") == 16, str(q.get("value")))
    q = ask("6ES7288-1SR20-0AA0", limit="expansion_modules")
    check("V2 扩展模块 6 个", q.get("value") == 6, str(q.get("value")))
    q = ask("6ES7288-1ST40-0AA2", limit="expansion_modules")
    check("V3.0 扩展模块 8 个", q.get("value") == 8, str(q.get("value")))

    # ---- 5. 软件版本能不能组态 ------------------------------------------ #
    expect("V2 用 V2.8 组态 → 支持", "6ES7288-1SR20-0AA0", vc.RESULT_SUPPORTED,
           software="V2.8")
    expect("V2 用 V3.0 组态 → 不支持（超上限）", "6ES7288-1SR20-0AA0",
           vc.RESULT_UNSUPPORTED, software="V3.0")
    expect("V3.0 硬件用 V2.8 组态 → 不支持（低于下限）", "6ES7288-1ST40-0AA2",
           vc.RESULT_UNSUPPORTED, software="V2.8")
    expect("V3.0 硬件用 V3.3 组态 → 待确认（官方两处不一致）",
           "6ES7288-1ST40-0AA2", vc.RESULT_UNKNOWN, software="V3.3")
    expect("V3.0 硬件用 V3.2 组态 → 支持", "6ES7288-1ST40-0AA2",
           vc.RESULT_SUPPORTED, software="V3.2")

    # ---- 6. 输入错误与官方冲突 ------------------------------------------ #
    expect("不认识的订货号 → 输入无法识别", "6ES7288-9ZZ99-0AA9", vc.RESULT_BAD_INPUT)
    expect("CR40 -0AA1 官方冲突 → 待确认", "6ES7288-1CR40-0AA1", vc.RESULT_UNKNOWN)
    expect("不存在的功能名 → 输入无法识别", "6ES7288-1SR20-0AA0",
           vc.RESULT_BAD_INPUT, feature="no_such_feature")
    expect("不存在的上限名 → 输入无法识别", "6ES7288-1SR20-0AA0",
           vc.RESULT_BAD_INPUT, limit="no_such_limit")

    q = ask("6ES7288-1CR40-0AA1")
    check("冲突查询会带回冲突明细", bool(q.get("conflicts")), str(q.get("conflicts")))

    # ---- 7. 数据自洽：不许出现"半个状态" -------------------------------- #
    dev_ids = {d["id"] for d in MATRIX["devices"]}
    bad_status = [(fid, did, raw) for fid, f in MATRIX["features"].items()
                  for did, raw in f["status"].items()
                  if did not in dev_ids or raw not in ("yes", "no", "unknown", "partial")]
    check("功能状态表：设备 id 都存在且状态词合法", not bad_status, str(bad_status))

    missing_dev = [fid for fid, f in MATRIX["features"].items()
                   if set(f["status"]) != dev_ids]
    check("每个功能都覆盖全部机型（缺一个就可能是漏填）", not missing_dev,
          str(missing_dev))

    bad_limit = [(lid, did) for lid, lim in MATRIX["limits"].items()
                 for did in lim["values"] if did not in dev_ids]
    check("上限表：设备 id 都存在", not bad_limit, str(bad_limit))

    bad_src = [fid for fid, f in MATRIX["features"].items()
               if not vc._sources(MATRIX, f.get("source", ""))]
    check("每个功能都能解析出来源", not bad_src, str(bad_src))

    bad_since = [fid for fid, f in MATRIX["features"].items()
                 if f.get("since") not in dev_ids]
    check("每个功能的引入代都指向真实机型", not bad_since, str(bad_since))

    unknown_ok = [fid for fid, f in MATRIX["features"].items()
                  for did, raw in f["status"].items()
                  if raw == "unknown" and
                  vc.evaluate_feature(MATRIX, next(d for d in MATRIX["devices"]
                                                   if d["id"] == did), fid)["result"]
                  != vc.RESULT_UNKNOWN]
    check("unknown 一律落到「待确认」，不许变成支持或不支持", not unknown_ok,
          str(unknown_ok))

    # ---- 8. 文档与数据一致（改了 JSON 忘刷文档会被抓出来）--------------- #
    generated = vc.render_markdown(MATRIX)
    blocks = [b for b in generated.split("\n\n") if b.startswith("|")]
    check("生成器输出三张表", len(blocks) == 3, str(len(blocks)))
    for i, block in enumerate(blocks, start=1):
        missing = [ln for ln in block.splitlines() if ln.strip() and ln not in DOC]
        check(f"references/version-matrix.md 与数据一致（表 {i}）", not missing,
              str(missing[:3]))

    for cid in ("CR40_CR60_AA1", "V3301_vs_AA2", "V331_notes_upload"):
        c = next((x for x in MATRIX["conflicts"] if x["id"] == cid), None)
        check(f"文档写入了冲突 {cid}", bool(c) and f"`{cid}`" in DOC, cid)

    # 待确认不等于「什么都不知道」。CR40/CR60 那条原来只写「要求用户提供铭牌固件版本」——
    # 用户问的是「最高能升到多少」，铭牌回答不了这个；而包里的《通过软件更新固件》早就
    # 写着这两款只到 V2.2。**判据的结论里不许丢掉自己的证据**：能定论的那半句必须写出来，
    # 否则「待确认」就成了不查的借口。
    _cr = next((x for x in MATRIX["conflicts"] if x["id"] == "CR40_CR60_AA1"), {})
    check("CR40/CR60 冲突写明了能定论的那半句（只到 V2.2）",
          "V2.2" in _cr.get("handling", ""), _cr.get("handling", "")[:80])
    check("CR40/CR60 冲突引了固件更新那一页当依据",
          "S134" in _cr.get("source", "").split("|"), _cr.get("source", ""))
    check("CR40/CR60 冲突不写内部来源 id（那是给人看的结论）",
          "S134" not in _cr.get("handling", "") and "S5149" not in _cr.get("handling", ""),
          _cr.get("handling", "")[:80])
    check("文档里那条冲突也写明了 V2.2 的定论",
          "CR40_CR60_AA1" in DOC and "只到 V2.2" in DOC.split("`CR40_CR60_AA1`", 1)[1][:200],
          DOC.split("`CR40_CR60_AA1`", 1)[1][:120] if "`CR40_CR60_AA1`" in DOC else "没找到")

    check("文档写明退出码口径", "3` 输入无法识别" in DOC or "3 输入无法识别" in DOC)
    check("文档提醒 ST32 跨三代、只给订货号不足以定代",
          "同一订货号跨三代" in DOC and "ST32" in DOC)

    # ---- 9. CLI 行为：--json 可被程序消费 ------------------------------- #
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = vc.main(["query", "--order", "6ES7288-1SR24-0AA0", "--firmware", "V3.3",
                      "--feature", "irt_axis_group", "--json"])
    payload = json.loads(buf.getvalue())
    check("CLI --json 输出可解析且带 result/device/sources",
          rc == 0 and payload["result"] == "supported"
          and payload["device"]["id"] == "g2_v33_sr24"
          and payload["feature"]["sources"], str(rc))

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = vc.main(["markdown"])
    check("CLI markdown 与渲染函数一致", rc == 0 and buf.getvalue().strip()
          == vc.render_markdown(MATRIX).strip())

    # ---- 10. 代际差异（diff）：只说表里不一样，不替官方编历史 ------------ #
    a, _ = vc.resolve_device(MATRIX, "g2_v32")
    st32, _ = vc.resolve_device(MATRIX, "g2_v33_st32")
    sr24, _ = vc.resolve_device(MATRIX, "g2_v33_sr24")
    d32 = vc.diff_devices(MATRIX, a, st32)
    d24 = vc.diff_devices(MATRIX, a, sr24)

    irt = next((f for f in d32["features"] if f["id"] == "irt_axis_group"), None)
    check("ST32 差异里 IRT 轴组记为「新增」并标引入代",
          bool(irt) and irt["change"] == "新增" and irt["introduced"]
          and (irt["from"], irt["to"]) == ("no", "yes"),
          str(irt))

    # unknown→yes 是「这一代读到了数字」，不是官方新增；两件事混着说就是编历史。
    unknown_up = [f for f in d32["features"] if (f["from"], f["to"]) == ("unknown", "yes")]
    check("unknown→yes 单独一类，不许混进「新增」",
          all(f["change"] == "由未核实变支持" for f in unknown_up),
          str([f["id"] for f in unknown_up if f["change"] != "由未核实变支持"]))
    check("ST32 差异里确实存在 unknown→yes 的条目（判据没空转）",
          len(unknown_up) >= 1, str(len(unknown_up)))

    pto32 = next((lim for lim in d32["limits"] if lim["id"] == "pto_axes"), None)
    pto24 = next((lim for lim in d24["limits"] if lim["id"] == "pto_axes"), None)
    check("ST32 两代 PTO 轴数相同 → 差异里不出现", pto32 is None, str(pto32))
    check("SR24 差异里 PTO 轴数 5 → 0 且归为数值变化",
          bool(pto24) and (pto24["from"], pto24["to"]) == (5, 0)
          and pto24["change"] == "数值变化", str(pto24))

    check("SR24 差异里列出新增订货号", "6ES7288-1SR24-0AA0" in d24["order_codes_added"],
          str(d24["order_codes_added"]))
    check("ST32 差异里没有新增订货号（同订货号跨三代）",
          d32["order_codes_added"] == [], str(d32["order_codes_added"]))

    text = vc.render_diff(d24)
    check("差异报告写明「由未核实变支持」不等于官方新增",
          "不等于官方新增" in text)
    check("差异报告不含「已支持」这类会被当成官方结论的词",
          "已支持" not in text)

    # 机型写法：固件能唯一对上就认，对上两条就列候选而不是猜
    check("--from V3.2 能唯一解析到 g2_v32", vc.resolve_device(MATRIX, "V3.2")[0]["id"] == "g2_v32")
    dev33, cands33 = vc.resolve_device(MATRIX, "V3.3")
    check("--to V3.3 有歧义时返回两条候选而不猜",
          dev33 is None and {c["id"] for c in cands33} == {"g2_v33_st32", "g2_v33_sr24"},
          str([c["id"] for c in cands33]))

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = vc.main(["diff", "--from", "g2_v32", "--to", "g2_v33_st32"])
    check("CLI diff 正常差异退 0", rc == 0, str(rc))

    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = vc.main(["diff", "--from", "V3.2", "--to", "V3.3"])
    check("CLI diff 机型写法有歧义退 3 并列出候选",
          rc == 3 and "g2_v33_sr24" in err.getvalue(), f"{rc} {err.getvalue()[:60]}")

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = vc.main(["diff", "--from", "V9.9", "--to", "g2_v33_sr24"])
    check("CLI diff 认不出的机型退 3（不是 1 或 2）", rc == 3, str(rc))

    # ---- 11. 输出的主语不许串代 ---------------------------------------- #
    # 查 G2 的功能，理由里冒出「传统型 -0AA0」，读起来像答错了型号。
    # 结论对、措辞错，照样会被现场当成「这台就是那一代」。
    q = ask("6ES7288-1ST32-0AA0", firmware="V3.2", feature="profinet_io_controller")
    txt = vc.render(q)
    check("G2 查继承来的功能：理由写明「本机型继承」",
          "本机型继承" in q["reason"], q["reason"])
    check("G2 查继承来的功能：引入代一行标注「更早的机型」",
          "引入代：" in txt and "更早的机型，本机型继承" in txt,
          [l for l in txt.splitlines() if "引入代" in l])

    q = ask("6ES7288-1SR20-0AA0", feature="data_log")
    txt = vc.render(q)
    check("V2 查本代就有的功能：不许标成「更早的机型」",
          "更早的机型" not in txt and "引入代：" in txt,
          [l for l in txt.splitlines() if "引入代" in l])

    q = ask("6ES7288-1ST32-0AA0", firmware="V3.3", show_all=True)
    txt = vc.render(q)
    body = txt.split("逐条：")[1] if "逐条：" in txt else ""
    check("逐条里用 short（V2 -0AA0 / G2 V3.2），不塞完整机型名",
          body and "尾号" not in body and "V2 -0AA0" in body, body[:200])
    check("逐条区分「本代新增」与「继承自更早的」",
          "（本代新增）" in body and "（继承自更早的 " in body, body[:200])
    check("逐条里没有「自 … 起」这种会被读成本代新增的写法",
          " 起）" not in body, body[:200])

    # 「= 待确认 路」会被读成数值是「待确认 路」：待确认时不许拼单位。
    check("逐条里待确认的数值不拼单位",
          "= 待确认（这一代没读到官方数字）" in body
          and not re.search(r"= 待确认 [^\s（]", body), body[-260:])

    # ---- 12. diff 的措辞：同代 vs 升代 vs 换型号 ----------------------- #
    # 「新增订货号」只在**型号**真多了的时候成立。V2 的 -0AA0 与 -0AA1 是同一批
    # 8 个型号的两种固件尾号，全列成「新增订货号」会被读成「这一代多了 8 个型号」。
    v0, _ = vc.resolve_device(MATRIX, "v2_aa0")
    v1, _ = vc.resolve_device(MATRIX, "v2_aa1")
    d_suffix = vc.diff_devices(MATRIX, v0, v1)
    check("同代同型号换尾号：新增型号为空（8 个型号早就有）",
          d_suffix["new_models"] == [], str(d_suffix["new_models"]))
    check("同代同型号换尾号：8 个尾号变化单独列出",
          len(d_suffix["suffix_changed"]) == 8, str(len(d_suffix["suffix_changed"])))
    t_suffix = vc.render_diff(d_suffix)
    check("同代同型号换尾号：写「同型号换尾号」而不是「新增订货号」",
          "同型号换尾号：" in t_suffix and "新增订货号" not in t_suffix
          and "新增型号：" not in t_suffix, t_suffix.splitlines()[2][:80])
    check("同代同型号换尾号：明说这不是升代、也不是换型号",
          "这不是升代" in t_suffix and "同一批型号" in t_suffix, t_suffix.splitlines()[1][:80])

    # 同一代的两条档案（V3.3 ST32 / SR24）不是升代：说「代际差异」会让换型号像升级。
    check("同代不同型号：same_generation 为真",
          vc.diff_devices(MATRIX, st32, sr24)["same_generation"] is True)
    check("跨代：same_generation 为假",
          vc.diff_devices(MATRIX, a, st32)["same_generation"] is False)
    t_same = vc.render_diff(vc.diff_devices(MATRIX, st32, sr24))
    check("同代不同型号：抬头写「档案差异」且点明型号不同",
          t_same.startswith("档案差异：") and "（型号不同）" in t_same,
          t_same.splitlines()[0][:60])
    check("同代不同型号：说明里讲清「待确认→已核实」只是另一条档案读到了数字",
          "只说明另一条档案读到了逐字数字" in t_same)
    t_cross = vc.render_diff(vc.diff_devices(MATRIX, a, st32))
    check("跨代：抬头仍是「代际差异」，说明里保留「不等于官方新增」",
          t_cross.startswith("代际差异：") and "不等于官方新增" in t_cross)
    check("diff 的纯文本输出里不许有 markdown 粗体",
          "**" not in t_same + t_cross + t_suffix)

    # ---- 13. 证据与说明必须按机型分，不许整行合写 ----------------------- #
    # 一条上限里两种机型常常是两个来源：PTO 轴数 ST32 的 5 来自运动资源页、
    # SR24 的 0 是按继电器输出推的。整行合写一段说明、只挂一个 claim，
    # 问到另一头就会把 A 的说明与来源挂到 B 头上（v5.148.0 修的正是这个）。
    lims = MATRIX["limits"]

    silent = [f"{lid}.{dev}" for lid, it in lims.items()
              for dev, val in it["values"].items()
              if val is not None and dev not in (it.get("evidence") or {})]
    check("每个有数字的格子都标了证据（不标就等于说这数不需要证据）",
          not silent, "、".join(silent))

    bad_tag = [f"{lid}.{dev}={tag}" for lid, it in lims.items()
               for dev, tag in (it.get("evidence") or {}).items()
               if tag not in ("observed", "official", "inferred")]
    check("证据标记只用 observed / official / inferred 三个词",
          not bad_tag, "、".join(bad_tag))

    ghost = [f"{lid}.{dev}" for lid, it in lims.items()
             for dev in (it.get("evidence") or {})
             if dev not in it["values"]]
    check("证据标在了真实存在的机型上（拼错机型名等于没标）", not ghost, "、".join(ghost))

    # 证据不一致的行，一段合写的说明必然有一半是错的：必须有 notes。
    hetero_missing = []
    for lid, it in lims.items():
        tags = set((it.get("evidence") or {}).values())
        if len(tags) < 2:
            continue
        notes = it.get("notes") or {}
        need = [d for d, v in it["values"].items()
                if v is not None and d not in notes]
        if need:
            hetero_missing.append(f"{lid}: {need}")
    check("一条上限里证据不一致时，每个有数字的机型都有自己的说明",
          not hetero_missing, "；".join(hetero_missing))

    ghost_note = [f"{lid}.{dev}" for lid, it in lims.items()
                  for dev in (it.get("notes") or {})
                  if dev not in it["values"]]
    check("按机型的说明只挂在真实机型上", not ghost_note, "、".join(ghost_note))

    bad_claim = [f"{lid}.{dev}" for lid, it in lims.items()
                 if isinstance(it.get("claim"), dict)
                 for dev in it["claim"] if dev not in it["values"]]
    check("按机型给的 claim 只挂在真实机型上", not bad_claim, "、".join(bad_claim))

    pto = lims["pto_axes"]
    check("PTO 轴数：ST32 与 SR24 的 claim 不是同一条",
          vc._claim_of(pto, "g2_v33_st32") == "motion.pto_axes"
          and vc._claim_of(pto, "g2_v33_sr24") == "spec.sr24.pto_axes",
          f"{vc._claim_of(pto, 'g2_v33_st32')} / {vc._claim_of(pto, 'g2_v33_sr24')}")

    q_st = ask("6ES7288-1ST32-0AA0", firmware="V3.2", limit="pto_axes")
    note_st = q_st["limit"]["note"]
    check("问 ST32 的 PTO：说明讲晶体管机型的 5 轴",
          "5" in note_st and "晶体管" in note_st, note_st)
    # 三个机型逐条问一遍：只断言 V3.2 那一格会漏掉 V3.3 的两条档案。
    # 判据只盯「证据不一致」的行——那几行的结论本来就不一样，说明必须分开写。
    # 证据一致的行是同一份证据覆盖整行，合写时顺带提一句别的机型（「V3.3 的 SR24
    # 同为 16」）不算错，所以不在这里判。
    # 只查有数字的格子：待确认那一格印出来的说明是背景，不是结论。
    dirty = []
    for lid, it in lims.items():
        if len(set((it.get("evidence") or {}).values())) < 2:
            continue
        for dev in MATRIX["devices"]:
            if dev["id"] == "g2_v33_sr24" or it["values"].get(dev["id"]) is None:
                continue
            note = vc._note_of(it, dev["id"])
            if "SR24" in note:
                dirty.append(f"{dev['id']}/{lid}: {note[:40]}")
    check("证据不一致的行：非 SR24 机型的说明里不许出现 SR24（那是另一台机器的结论）",
          not dirty, "；".join(dirty))
    check("问 ST32 的 PTO：证据是 official，说明里也不许自称推算",
          q_st["limit"]["evidence"] == "official"
          and "已核实（推算值）" not in vc.render(q_st), q_st["limit"]["evidence"])

    q_sr = ask("6ES7288-1SR24-0AA0", limit="pto_axes")
    check("问 SR24 的 PTO：说明讲继电器推 0 且标 inferred",
          "继电器" in q_sr["limit"]["note"] and "inferred" in q_sr["limit"]["note"],
          q_sr["limit"]["note"])
    check("问 SR24 的 PTO：结论落「已核实（推算值）」",
          "已核实（推算值）" in vc.render(q_sr), q_sr["limit"]["label"])

    # 反向：把一格证据抹掉，报告必须显式说 unknown，而不是干脆不印那一行。
    broken = json.loads(json.dumps(MATRIX))
    broken["limits"]["pid_loops"]["evidence"].pop("v2_aa0")
    txt = vc.render(vc.query(broken, "6ES7288-1SR20-0AA0", limit="pid_loops"))
    check("有数字没证据：报告印「证据：unknown」并说按未核实读",
          "证据：unknown" in txt and "没标证据" in txt,
          [l for l in txt.splitlines() if "证据" in l])

    used = {s for grp in ("features", "limits") for it in MATRIX[grp].values()
            for s in (it.get("source") or "").split("|") if s}
    unreg = sorted(used - set(MATRIX["sources"]))
    check("上限/功能引用的每个来源编号都登记过（没登记的会被静默丢掉）",
          not unreg, "、".join(unreg))

    s2 = json.loads((ROOT / "scripts" / "sources.json").read_text(encoding="utf-8"))["sources"]
    check("矩阵的来源登记表是 sources.json 的子集",
          not (set(MATRIX["sources"]) - set(s2)),
          "、".join(sorted(set(MATRIX["sources"]) - set(s2))))
    check("两份登记表的 URL 一致（同一编号指两页 = 引用链断了）",
          not [k for k in set(MATRIX["sources"]) & set(s2)
               if MATRIX["sources"][k].get("url") != s2[k].get("url")])

    # ---- 14. 型号 + 固件 → 档案：只有型号不够 ------------------------- #
    # `constraint_check` 手里只有型号与固件，没有订货号。它要判「这台机器的上限」
    # 就必须先定位到一条档案；ST32 一个型号挂在三条档案上（V3.1/V3.2/V3.3），
    # 只给型号会命中三条——所以固件是定位的一部分，不是附加条件。
    def dev_of(model, fw):
        d = vc.device_for_model(MATRIX, model, fw)
        return d["id"] if d else None

    check("型号 + 固件：ST32 在 V3.1/V3.2/V3.3 上是三条不同档案",
          [dev_of("ST32", f) for f in ("V3.1", "V3.2", "V3.3")]
          == ["g2_v31", "g2_v32", "g2_v33_st32"],
          str([dev_of("ST32", f) for f in ("V3.1", "V3.2", "V3.3")]))
    check("型号 + 固件：SR24 只在 V3.3 上有一条档案",
          dev_of("SR24", "V3.3") == "g2_v33_sr24", str(dev_of("SR24", "V3.3")))
    check("型号 + 固件：SR24 配 V3.2 定位不到（这个组合不存在，不许猜一条）",
          dev_of("SR24", "V3.2") is None, str(dev_of("SR24", "V3.2")))
    check("型号 + 固件：补丁号不影响定位（V2.8.2.1 与 V2.8 同一档）",
          dev_of("ST20", "V2.8.2.1") == "v2_aa1", str(dev_of("ST20", "V2.8.2.1")))
    # 反向也要：档案写 `V2.8.2.1`、用户只给 `V2.8`，同样得定位到——
    # 比到「主.次」才算同一档，要求全等的话这里会变成 None。
    check("型号 + 固件：用户只给 V2.8 也能定位到档案里的 V2.8.2.1",
          dev_of("ST20", "V2.8") == "v2_aa1", str(dev_of("ST20", "V2.8")))
    check("型号 + 固件：用户给 V3.0 也能定位到档案里的 V3.0.1",
          dev_of("ST40", "V3.0") == "g1_v30", str(dev_of("ST40", "V3.0")))
    check("型号 + 固件：ST60 配 V3.3 定位不到（ST60 不是 G2 型号）",
          dev_of("ST60", "V3.3") is None, str(dev_of("ST60", "V3.3")))
    check("型号 + 固件：缺型号或缺固件都返回 None（不按默认值猜）",
          dev_of("", "V3.3") is None and dev_of("ST32", None) is None)

    bad_pick = [d["id"] for d in MATRIX["devices"] if d["firmware_max"]
                and not any(
                    vc.device_for_model(
                        MATRIX, c.split("-")[1].lstrip("0123456789"),
                        d["firmware_max"]) is not None
                    for c in d["order_codes"])]
    check("型号 + 固件：每条档案的订货号都能定位回来（反向：定位表漏了谁）",
          not bad_pick, "、".join(bad_pick))

    # ---- 15. 档案装不下的属性：按订货号前缀给值 ----------------------- #
    # 「板载数字量输出类型」是型号属性，不是代属性。V2 与 V3.0 的档案把 ST 与 SR
    # 合在一条 profile 里，一条 profile 给不出一个值——写死 transistor 的后果是
    # SR40-0AA0 也答「晶体管输出，证据 official」，把要问的那件事答反。
    do_type = lims["onboard_do_type"]
    mixed = [d for d in MATRIX["devices"]
             if "ST" in d["label"] and "SR" in d["label"]]
    check("测试前提：确实存在 ST/SR 合在一条的档案", len(mixed) >= 1,
          str([d["id"] for d in mixed]))
    fixed = [f"{d['id']}={do_type['values'].get(d['id'])}" for d in mixed
             if do_type["values"].get(d["id"]) is not None]
    check("ST/SR 合在一条的档案不许给输出类型写死一个值",
          not fixed, "、".join(fixed))

    drv = do_type.get("derive") or {}
    check("输出类型挂了按订货号前缀的推导规则",
          drv.get("from") == "order_code_model" and bool(drv.get("map")), str(drv)[:80])
    check("推导表与已核实的格子一致（SR24=relay / ST32=transistor）",
          drv.get("map", {}).get("SR") == do_type["values"]["g2_v33_sr24"]
          and drv.get("map", {}).get("ST") == do_type["values"]["g2_v33_st32"],
          str(drv.get("map")))

    q_sr40 = ask("6ES7288-1SR40-0AA0", limit="onboard_do_type")
    check("SR40-0AA0 问输出类型：答 relay（以前答 transistor）",
          q_sr40["value"] == "relay", str(q_sr40["value"]))
    check("SR40-0AA0：结论词是「按订货号前缀」，不是「已核实」",
          q_sr40["label"] == "已核实（按订货号前缀）", q_sr40["label"])
    check("SR40-0AA0：说明讲清「档案装不下、按前缀定」",
          "前缀" in q_sr40["limit"]["note"] and "档案" in q_sr40["limit"]["note"],
          q_sr40["limit"]["note"][:60])
    check("ST40-0AA0 问输出类型：答 transistor",
          ask("6ES7288-1ST40-0AA0", limit="onboard_do_type")["value"] == "transistor")

    # 没挂 derive 的上限不许因此凭空多出值来。
    q_sr40_pto = ask("6ES7288-1SR40-0AA0", limit="pto_axes")
    check("没挂推导规则的上限仍是待确认（推导只对它该管的那一条生效）",
          q_sr40_pto["value"] is None and q_sr40_pto["result"] == vc.RESULT_UNKNOWN,
          str(q_sr40_pto["value"]))

    print(f"\n合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
