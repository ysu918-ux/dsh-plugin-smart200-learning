#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""version_check —— 按订货号 / 固件 / 软件查「这一代到底支持什么」。

为什么单独做这个
----------------
S7-200 SMART 的坑不在指令本身，而在**同一句话跨代就错**：

  * V3.2 官方概述明确「不支持 IRT 轴组」，V3.3 支持笛卡尔轴组与直线/圆弧插补。
    两代结论相反，凭记忆答必然有一半是错的。
  * 变量表导入是 V3.2 才有，I/O 变量表导入是 V3.3 才有。把后者说成 V3.2 的能力，
    用户会拿着 CSV 在软件里找不到入口。
  * 保持区上限 10 / 12 / 40 KB 分属 V2.7 及以下 / V2.8 / V3.0，G2 各代未读到逐版数字。

所以把「型号 → 代 → 能力」做成一张可查询的表（`version_matrix.json`），
查不到就返回**待确认**，绝不用相邻版本推。这是本工具唯一的设计目标。

三条硬规矩
----------
1. **不许外推**：状态只有 yes / no / unknown 三种。unknown 一律输出「待确认」。
2. **不许合并型号**：ST32-0AA0 同时出现在 G2 V3.1/V3.2/V3.3，只给订货号不足以定代，
   必须再给固件（或软件）版本，否则返回待确认并列出候选。
3. **官方自相矛盾要暴露**：兼容矩阵里 -0AA2 的软件上限是 V3.2，下载页却有 V3.3.0.1，
   这类冲突单独记在 `conflicts`，命中就答待确认。

退出码
------
0 支持 / 有该数值 / 差异算完了（diff：有无差异都算算完）
1 不支持 / 无该数值
2 待确认（证据不足或官方冲突）   3 输入无法识别（订货号查不到、功能名不存在、机型 id 认不出）

用法
----
    python scripts/version_check.py list
    python scripts/version_check.py query --order 6ES7288-1ST32-0AA0 --firmware V3.3 --feature irt_axis_group
    python scripts/version_check.py query --order 6ES7288-1SR20-0AA0 --feature profinet_io_controller
    python scripts/version_check.py query --order 6ES7288-1ST40-0AA2 --limit retain_area_kb
    python scripts/version_check.py query --order 6ES7288-1ST32-0AA0 --firmware V3.2 --all --json
    python scripts/version_check.py diff --from g2_v32 --to g2_v33_st32
    python scripts/version_check.py diff --from V3.2 --to V3.3      # V3.3 有两条档案，会列候选让你选
    python scripts/version_check.py markdown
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
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claims as _claims  # noqa: E402  「这条是从哪一代读的」只能从事实源读

VERSION = "1.0.0"
MATRIX_PATH = Path(__file__).resolve().parent / "version_matrix.json"

# 结论标签：与退出码一一对应，报告里直接抄这三个词。
RESULT_SUPPORTED = "supported"
RESULT_UNSUPPORTED = "unsupported"
RESULT_UNKNOWN = "unknown"
RESULT_BAD_INPUT = "bad_input"

RESULT_LABEL = {
    RESULT_SUPPORTED: "支持",
    RESULT_UNSUPPORTED: "不支持",
    RESULT_UNKNOWN: "待确认",
    RESULT_BAD_INPUT: "输入无法识别",
}
RESULT_EXIT = {
    RESULT_SUPPORTED: 0,
    RESULT_UNSUPPORTED: 1,
    RESULT_UNKNOWN: 2,
    RESULT_BAD_INPUT: 3,
}

# 状态词 → 结论。unknown 单独处理，避免被当成 no。
_STATUS_RESULT = {"yes": RESULT_SUPPORTED, "no": RESULT_UNSUPPORTED,
                  "unknown": RESULT_UNKNOWN, "partial": RESULT_UNKNOWN}


def _claim_of(spec: dict, device_id: str | None) -> str | None:
    """一条上限的 claim 可以是整行一个字符串，也可以按机型分开给。

    为什么允许两种：同一行的数字常常来自不同页面。`pto_axes` 就是典型——
    ST32 的 5 轴出自运动资源页（`motion.pto_axes`，applies_to 只有 ST32），
    SR24 的 0 轴是按继电器输出推的（`spec.sr24.pto_axes`，applies_to 只有 SR24）。
    整行只挂一个 claim 时，问到另一头会把 A 机型的来源挂到 B 机型头上
    （v5.148.0 修的就是这个：ST32 的 5 轴底下写着「SR24 是继电器输出」）。
    """
    cid = (spec or {}).get("claim")
    if isinstance(cid, dict):
        return cid.get(device_id or "")
    return cid


def _note_of(spec: dict, device_id: str | None) -> str:
    """说明也按机型取：有 `notes[机型]` 就用它，否则退回整行那一段。

    一行里两种机型的证据不同时（`pto_axes` 是 official + inferred），
    合写的一段必然有一半是错的——问 ST32 会读到「标 inferred」，
    而证据栏写的是 official，同一屏里自相矛盾。
    """
    notes = (spec or {}).get("notes") or {}
    return notes.get(device_id or "") or (spec or {}).get("note") or ""


def _scope_flag(matrix: dict, kind: str, item_id: str,
                firmware: str | None, device_id: str | None = None) -> str | None:
    """这条结论是从哪一代的页面读来的；问的那一代更新时给一句标红。

    为什么要有：`motion.irt_axes`（PN IRT 轴最多 8 个）是从 S4074 读的，
    那页是 2026-04-09 的 V3.2 时代文档，V3.3 页面没重述这条。用户拿 V3.3 来问，
    数字照给是对的，但**必须说清它是从哪一代读的**——否则「V3.2 的 8 个」
    会被当成「V3.3 也是 8 个」的证据，而这正是本包反复强调不许做的倒推。
    """
    spec = matrix.get("features" if kind == "feature" else "limits", {}).get(item_id)
    cid = _claim_of(spec or {}, device_id)
    if not cid:
        return None
    return _claims.scope_flag(cid, firmware)


def load_matrix(path: Path | None = None) -> dict:
    p = Path(path) if path else MATRIX_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def normalize(code: str) -> str:
    """订货号归一：去空格、去不可见字符、统一大写。

    铭牌上常见 `6ES7 288-1ST32-0AA0` 和 `6ES7288-1ST32-0AA0` 两种写法，
    它们是同一个东西，所以空格不参与比较；连字符保留（`-0AA0` 是型号的一部分）。
    """
    s = (code or "").strip().upper()
    s = re.sub(r"\s+", "", s)
    s = s.replace("－", "-").replace("—", "-")
    return s


def _all_codes(matrix: dict) -> dict[str, list[dict]]:
    """归一后的订货号 → 设备记录列表（同一订货号可能跨多代）。"""
    idx: dict[str, list[dict]] = {}
    for dev in matrix["devices"]:
        for code in dev["order_codes"]:
            idx.setdefault(normalize(code), []).append(dev)
    return idx


def _devices_in_order(matrix: dict) -> list[dict]:
    return sorted(matrix["devices"], key=lambda d: d["order"])


def resolve(matrix: dict, order_code: str,
            firmware: str | None = None,
            software: str | None = None) -> dict:
    """订货号 → 唯一设备。返回 {ok, device|None, candidates, reason, match}。

    `match` 记录是精确命中还是后缀命中——后缀命中要在报告里写明，因为
    `1ST32-0AA0` 这种省略厂商标识的写法可能对应多个系列。
    """
    idx = _all_codes(matrix)
    key = normalize(order_code)
    cands = idx.get(key)
    match = "exact"
    if not cands:
        # 允许省略前缀的后缀写法，但必须唯一，否则不算命中
        suffix = [dev for k, devs in idx.items() if k.endswith(key) for dev in devs]
        uniq = {d["id"]: d for d in suffix}
        if len(uniq) == 1:
            cands = list(uniq.values())
            match = "suffix"
        elif len(uniq) > 1:
            return {"ok": False, "device": None,
                    "candidates": [d["id"] for d in uniq.values()],
                    "reason": f"订货号 {order_code} 只给了后缀，能匹配多代（"
                              + "、".join(sorted(uniq)) + "），请给完整 MLFB。",
                    "match": "ambiguous"}
        else:
            # 兼容矩阵里被标成「自相矛盾」的型号（如 CR40/CR60 -0AA1）根本没进设备表，
            # 但它们不是「不认识」，而是「官方自己没写清」——必须区分，否则会误导用户。
            for c in matrix.get("conflicts", []):
                if key in {normalize(x) for x in c.get("order_codes", [])}:
                    return {"ok": False, "device": None, "candidates": [],
                            "reason": f"{c['problem']} {c['handling']}",
                            "conflict": c, "match": "conflict"}
            return {"ok": False, "device": None, "candidates": [],
                    "reason": f"不认识订货号 {order_code}。用 list 看本表收录了哪些；"
                              "不在表里的型号一律按待确认处理，不要按相邻型号推。",
                    "match": "none"}

    if len(cands) == 1:
        return {"ok": True, "device": cands[0], "candidates": [cands[0]["id"]],
                "reason": "", "match": match}

    # 一个订货号跨多代：只靠固件/软件定代，定不出来就返回待确认。
    fw = normalize_version(firmware)
    sw = normalize_version(software)
    if fw:
        hit = [d for d in cands if normalize_version(d["firmware_max"]) == fw]
        if len(hit) == 1:
            return {"ok": True, "device": hit[0], "candidates": [hit[0]["id"]],
                    "reason": "", "match": match}
    if sw:
        hit = [d for d in cands if normalize_version(d["software_max"]) == sw]
        if len(hit) == 1:
            return {"ok": True, "device": hit[0], "candidates": [hit[0]["id"]],
                    "reason": "", "match": match}
    ids = [d["id"] for d in cands]
    hint = "、".join(f"{d['generation']}（固件上限 {d['firmware_max']}）" for d in cands)
    return {"ok": False, "device": None, "candidates": ids,
            "reason": f"订货号 {order_code} 同时对应 {len(cands)} 代：{hint}。"
                      "请补 --firmware（推荐，按 CPU 实际固件）或 --software。",
            "match": "multi-generation"}


def normalize_version(text: str | None) -> str | None:
    """把 `v3.3` / `V3.3.0.1` / `3.3` 归一成可比字符串。

    只做格式归一，不做「3.3.0.1 等于 3.3」这类判断——那种等价关系正是本工具
    要暴露的冲突点，不能偷偷抹平。
    """
    if not text:
        return None
    s = str(text).strip().upper().lstrip("V")
    s = re.sub(r"\s+", "", s)
    return s or None


def conflicts_for(matrix: dict, device: dict, field: str) -> list[dict]:
    """该设备在某个字段上有没有官方冲突。"""
    out = []
    for c in matrix.get("conflicts", []):
        if c.get("field") != field:
            continue
        if device["id"] in (c.get("device_ids") or []):
            out.append(c)
            continue
        codes = {normalize(x) for x in c.get("order_codes", [])}
        if codes & {normalize(x) for x in device["order_codes"]}:
            out.append(c)
    return out


def evaluate_feature(matrix: dict, device: dict, feature_id: str) -> dict:
    """某设备对某功能：支持 / 不支持 / 待确认，附来源与「自哪代起」。"""
    feats = matrix["features"]
    if feature_id not in feats:
        return {"feature": feature_id, "result": RESULT_BAD_INPUT,
                "label": RESULT_LABEL[RESULT_BAD_INPUT],
                "reason": f"没有这个功能条目：{feature_id}。可用："
                          + "、".join(sorted(feats))}
    f = feats[feature_id]
    raw = f["status"].get(device["id"], "unknown")
    result = _STATUS_RESULT.get(raw, RESULT_UNKNOWN)
    since = f.get("since")
    since_dev = next((d for d in matrix["devices"] if d["id"] == since), None)
    out = {
        "feature": feature_id,
        "feature_label": f["label"],
        "device": device["id"],
        "device_label": device["label"],
        "raw_status": raw,
        "result": result,
        "label": RESULT_LABEL[result],
        "since": since,
        "since_label": since_dev["label"] if since_dev else None,
        # short 是给「逐条」那种一行一条的地方用的：label 太长（带尾号与型号枚举），
        # 塞进列表会盖掉功能名本身。
        "since_short": since_dev.get("short") if since_dev else None,
        "sources": _sources(matrix, f.get("source", "")),
        "note": f.get("note", ""),
    }
    if result == RESULT_UNSUPPORTED and since_dev and since_dev["order"] > device["order"]:
        out["reason"] = (f"该代不支持；此功能自 {since_dev['label']} 起才有"
                         "（不要按「新版都有」倒推）。")
    elif result == RESULT_UNSUPPORTED:
        out["reason"] = "该代明确不支持。"
    elif result == RESULT_UNKNOWN:
        out["reason"] = ("本次没有读到这一代的逐条官方说明（或官方页面互相矛盾），"
                         "按待确认处理；需要目标版本的发行说明或实测才能定论。")
    elif since_dev and since_dev["id"] != device["id"]:
        # 「引入代」是更早的一代，不写清楚会被读成「这台就是那一代」：
        # 查 G2 的 PROFINET IO 控制器，理由里冒出「传统型 -0AA0」很像答错了型号。
        out["reason"] = (f"官方说明支持；这项能力自 {since_dev['label']} 起就有，"
                         "本机型继承。具体可用数量与限制仍按目标版本页面核对。")
    else:
        out["reason"] = "官方说明支持。具体可用数量与限制仍按目标版本页面核对。"
    return out


def _derive_limit(lim: dict, order_code: str) -> tuple[str, str] | None:
    """档案装不下、但订货号本身就决定了的属性（目前只有板载输出类型）。

    `onboard_do_type` 是**型号属性，不是代属性**：ST 前缀是晶体管、SR 是继电器。
    V2 与 V3.0 的档案把 ST/SR 合在一条 profile 里（label 就写着 `ST/SR20/30/40/60`），
    一条 profile 给不出一个值——那三格只能写 null。写死 `transistor` 的后果是
    `SR40-0AA0` 也会答「晶体管输出，证据 official」，正好把要问的那件事答反。

    从订货号前缀推不是猜：前缀是官方命名规则，`derive.note` 里就写着。
    """
    d = lim.get("derive") or {}
    if d.get("from") != "order_code_model":
        return None
    m = re.match(r"^6ES7288-1([A-Z]{2})\d{2}-", normalize(order_code))
    if not m:
        return None
    val = (d.get("map") or {}).get(m.group(1))
    if not val:
        return None
    return val, d.get("note") or "按订货号前缀定（官方命名规则）"


def evaluate_limit(matrix: dict, device: dict, limit_id: str,
                   order_code: str | None = None) -> dict:
    """某设备的数值上限。null = 未核实 → 待确认，不许拿邻代顶。"""
    lims = matrix["limits"]
    if limit_id not in lims:
        return {"limit": limit_id, "result": RESULT_BAD_INPUT,
                "label": RESULT_LABEL[RESULT_BAD_INPUT],
                "reason": f"没有这个上限条目：{limit_id}。可用："
                          + "、".join(sorted(lims))}
    lim = lims[limit_id]
    val = lim["values"].get(device["id"])
    note = _note_of(lim, device["id"])
    derived = False
    if val is None and order_code:
        got = _derive_limit(lim, order_code)
        if got:
            val, note = got
            derived = True
    result = RESULT_SUPPORTED if val is not None else RESULT_UNKNOWN
    # 有数字却没标证据，以前是空字符串、报告里干脆不印「证据：」那一行，
    # 读起来像「这个数不需要证据」。给个显式的 unknown，让它至少看得见。
    ev = (lim.get("evidence") or {}).get(device["id"], "unknown" if val is not None else "")
    if derived:
        # 档案那一格是 null，值是从订货号前缀读出来的：说清来源，别让它看着
        # 像「这一代读到过逐字数字」。
        ev = "official"
    if val is None:
        label = RESULT_LABEL[RESULT_UNKNOWN]
    elif derived:
        label = "已核实（按订货号前缀）"
    elif ev == "inferred":
        label = "已核实（推算值）"
    else:
        label = "已核实"
    return {
        "limit": limit_id,
        "limit_label": lim["label"],
        "unit": lim.get("unit", ""),
        "device": device["id"],
        "device_label": device["label"],
        "value": val,
        "result": result,
        "evidence": ev,
        # 数值条目说「支持/不支持」不通顺，报告里用「已核实 / 待确认」。
        "label": label,
        "sources": _sources(matrix, lim.get("source", "")),
        "note": note,
        "derived": derived,
        "reason": (f"{lim['label']} = {val} {lim.get('unit', '')}".strip()
                   if val is not None else
                   "这一代没有读到官方数值，按待确认处理；不要用相邻代的数字代替。"),
    }


def _sources(matrix: dict, spec: str) -> list[dict]:
    out = []
    for key in [s for s in (spec or "").split("|") if s]:
        src = matrix["sources"].get(key)
        if src:
            out.append({"id": key, **src})
    return out


def _ver_tuple(text: str | None) -> tuple[int, ...] | None:
    """`V3.3.0.1` → (3, 3, 0, 1)。只为比大小，不判断等价。"""
    s = normalize_version(text)
    if not s:
        return None
    parts = []
    for chunk in s.split("."):
        m = re.match(r"^(\d+)", chunk)
        if not m:
            return None
        parts.append(int(m.group(1)))
    return tuple(parts) if parts else None


def device_for_model(matrix: dict, model: str | None,
                     firmware: str | None) -> dict | None:
    """「型号 + 固件」→ 矩阵里那一条档案；给不出唯一一条就返回 None。

    为什么要有：`constraint_check` 这类工具手里只有型号（`ST32` / `SR24`）和固件，
    没有订货号，`resolve_device()` 认不出来。而它要判的「这台机器的上限是多少」
    恰好是矩阵的全表结构——按型号 + 固件定位一条档案，取那一格，比让每个工具
    各自硬写「只有 SR24 才判」可靠。

    为什么不按型号单独定位：`ST32` 一个型号挂在三条档案上（-0AA0 的 V3.1 / V3.2 /
    V3.3），只给型号会命中三条。**固件是定位的一部分，不是附加条件**——
    给不出唯一档案就返回 None，由调用方标盲区，不许替它挑一条。
    """
    # 固件两种写法都收：命令行给的是字符串，`claims.fw_tuple()` 给的是元组。
    want = firmware if isinstance(firmware, tuple) else _ver_tuple(firmware)
    if not model or not want:
        return None
    pat = re.compile(r"^6ES7288-1" + re.escape(model.strip().upper()) + r"-", re.I)
    hits = []
    for dev in matrix.get("devices", []):
        if not any(pat.match(c or "") for c in dev.get("order_codes", [])):
            continue
        have = _ver_tuple(dev.get("firmware_max"))
        if have is None:
            continue
        # 只比到「主.次」：`V2.8.2.1` 的补丁号与「V2.8 这一档」是同一件事。
        if have[:2] == want[:2]:
            hits.append(dev)
    return hits[0] if len(hits) == 1 else None


def check_firmware(matrix: dict, device: dict, firmware: str | None) -> dict | None:
    """「这个固件上到底有没有这台 CPU」——与 `check_software` 对称，判的是另一件事。

    为什么必须单独做：`resolve()` 在「订货号只对应一代」时直接返回，**压根不看
    `--firmware`**。于是

        query --order 6ES7288-1SR24-0AA0 --firmware V3.2 --limit retain_area_kb

    会安安静静给出 SR24 的 40 KB——而 SR24 是 V3.3 才新增的机型，V3.2 上根本没有
    这个型号。这正是本包最不该犯的错：**按相邻代倒推**。数字看起来「已核实」，
    型号与固件却是拼出来的，比明说「查不到」危险得多。

    这条也是 §4.5「跨文档语义一致性」抓出来的第一个现成矛盾：同一台 SR24，
    `--feature irt_axis_group` 在 V3.2 上说「不支持」（因为功能表按代判），
    `--limit retain_area_kb` 在 V3.2 上说「已核实 40 KB」（因为设备档单代直通）。
    两处口径不一致，用户拿到的是一个自相矛盾的答案。
    """
    if not firmware:
        return None
    want = _ver_tuple(firmware)
    hi = _ver_tuple(device["firmware_max"])
    if want is None or hi is None:
        return {"result": RESULT_UNKNOWN, "label": RESULT_LABEL[RESULT_UNKNOWN],
                "reason": f"固件版本 {firmware} 无法解析成可比版本。"}
    conflicts = conflicts_for(matrix, device, "firmware_max")
    if want > hi:
        if conflicts:
            return {"result": RESULT_UNKNOWN, "label": RESULT_LABEL[RESULT_UNKNOWN],
                    "reason": f"兼容矩阵给这台 CPU 的固件上限是 {device['firmware_max']}，"
                              f"但另有 {firmware} 的说法，两者不一致："
                              + "；".join(c["problem"] for c in conflicts)
                              + " 需按目标订货号与发行说明再核对。",
                    "conflicts": conflicts}
        return {"result": RESULT_UNSUPPORTED, "label": RESULT_LABEL[RESULT_UNSUPPORTED],
                "reason": f"固件 {firmware} 超过兼容矩阵给这台 CPU 的上限 "
                          f"{device['firmware_max']}。"}
    if want < hi:
        return {"result": RESULT_UNSUPPORTED, "label": RESULT_LABEL[RESULT_UNSUPPORTED],
                "reason": f"本表里订货号 {device['order_codes'][0]} 只有一代"
                          f"（{device['generation']}，固件上限 {device['firmware_max']}），"
                          f"{firmware} 这一代没有这个型号——新机型是随 "
                          f"{device['firmware_max']} 一起发布的。"
                          "要么固件填错，要么型号填错；不按相邻代给数字。"}
    return {"result": RESULT_SUPPORTED, "label": RESULT_LABEL[RESULT_SUPPORTED],
            "reason": f"固件 {firmware} 与这台 CPU 的固件上限一致。"}


def check_software(matrix: dict, device: dict, software: str | None) -> dict | None:
    """「这个软件版本能不能组态这台 CPU」——兼容矩阵的直接用途。

    冲突优先：-0AA2 的软件上限表写 V3.2，下载页却有 V3.3.0.1，两边不一致时
    不能替官方选一个，只能答待确认并说明冲突在哪。
    """
    if not software:
        return None
    want = _ver_tuple(software)
    hi = _ver_tuple(device["software_max"])
    lo = _ver_tuple(device["software_floor"])
    if want is None or hi is None:
        return {"result": RESULT_UNKNOWN, "label": RESULT_LABEL[RESULT_UNKNOWN],
                "reason": f"软件版本 {software} 无法解析成可比版本。"}
    conflicts = conflicts_for(matrix, device, "software_max")
    if want > hi:
        if conflicts:
            return {"result": RESULT_UNKNOWN, "label": RESULT_LABEL[RESULT_UNKNOWN],
                    "reason": f"兼容矩阵给这台 CPU 的软件上限是 {device['software_max']}，"
                              f"但官方下载页另有 {software} 的安装包，两者不一致："
                              + "；".join(c["problem"] for c in conflicts)
                              + " 需按目标订货号与发行说明再核对，不能直接说能升或不能升。",
                    "conflicts": conflicts}
        return {"result": RESULT_UNSUPPORTED, "label": RESULT_LABEL[RESULT_UNSUPPORTED],
                "reason": f"{software} 超过兼容矩阵给这台 CPU 的上限 "
                          f"{device['software_max']}；高版本软件打不开低代工程是常态。"}
    if lo and want < lo:
        return {"result": RESULT_UNSUPPORTED, "label": RESULT_LABEL[RESULT_UNSUPPORTED],
                "reason": f"{software} 低于这台 CPU 的最低组态版本 {device['software_floor']}；"
                          "官方明确不可用 V2.X 组态 V3 硬件。"}
    return {"result": RESULT_SUPPORTED, "label": RESULT_LABEL[RESULT_SUPPORTED],
            "reason": f"{software} 在兼容矩阵给出的区间内（{device['software_floor']}"
                      f"–{device['software_max']}）。"}


def query(matrix: dict, order: str, *, feature: str | None = None,
          limit: str | None = None, firmware: str | None = None,
          software: str | None = None, show_all: bool = False) -> dict:
    """一次查询的完整结果（JSON 友好）。退出码由 `exit_code()` 决定。"""
    res = resolve(matrix, order, firmware=firmware, software=software)
    base = {"tool_version": VERSION, "matrix_verified_on": matrix["verified_on"],
            "query": {"order": order, "firmware": firmware, "software": software,
                      "feature": feature, "limit": limit}}
    if not res["ok"]:
        # 「查不到这个号」是输入错；「这个号跨多代 / 官方自相矛盾」是证据不足。
        result = RESULT_BAD_INPUT if res["match"] == "none" else RESULT_UNKNOWN
        out = {**base, "result": result, "label": RESULT_LABEL[result],
               "reason": res["reason"], "candidates": res["candidates"],
               "device": None}
        if res.get("conflict"):
            out["conflicts"] = [res["conflict"]]
        return out

    dev = res["device"]
    dev_pub = {k: dev[k] for k in ("id", "generation", "label", "software_max",
                                   "firmware_max", "evidence", "note")}
    dev_pub["sources"] = _sources(matrix, dev.get("source", ""))
    # 命中冲突字段时，无论查什么都先把冲突摆出来，避免用户拿一个数就走。
    dev_conflicts = conflicts_for(matrix, dev, "firmware_max") + \
        conflicts_for(matrix, dev, "software_max")

    out = {**base, "device": dev_pub, "match": res["match"],
           "conflicts": dev_conflicts}

    # 固件先过一遍：型号与固件对不上时，后面查什么都不成立（SR24 @ V3.2 就是这种）。
    fwc = check_firmware(matrix, dev, firmware)
    if fwc:
        out["firmware_check"] = fwc
        if fwc["result"] == RESULT_UNSUPPORTED:
            out.update({"result": fwc["result"], "label": fwc["label"],
                        "reason": fwc["reason"]})
            return out

    # 软件版本先过一遍：连组态都组不了，谈功能没有意义。
    # 只问软件版本时（没给 feature/limit/all）直接以它作结论——否则会掉进下面的
    # 「全量」分支，被一堆 unknown 盖成待确认，把明确的「支持」也吃掉。
    sw = check_software(matrix, dev, software)
    if sw:
        out["software_check"] = sw
        if not (feature or limit or show_all):
            out.update({"result": sw["result"], "label": sw["label"],
                        "reason": sw["reason"]})
            return out

    if feature:
        # pto_axes / onboard_do_type 这类「数字型功能」实际存在 limits 里。用户分不清
        # --feature 与 --limit 时不该被一句「没有这个功能条目」挡回去，直接转查上限。
        if feature not in matrix["features"] and feature in matrix["limits"]:
            item = evaluate_limit(matrix, dev, feature, order)
            out.update({"result": item["result"], "label": item["label"],
                        "reason": item["reason"]
                                  + "（这是上限条目，--limit 与 --feature 都能查）",
                        "value": item.get("value"), "limit": item})
            flag = _scope_flag(matrix, "limit", feature, firmware, dev["id"])
            if flag:
                out["scope_flag"] = flag
            return out
        item = evaluate_feature(matrix, dev, feature)
        out.update({"result": item["result"], "label": item["label"],
                    "reason": item["reason"], "feature": item})
        flag = _scope_flag(matrix, "feature", feature, firmware, dev["id"])
        if flag:
            out["scope_flag"] = flag
        if item["result"] == RESULT_SUPPORTED:
            # 支持不等于无限制：把同代的限制条目一并给出，省一次追问。
            out["related_limits"] = [
                evaluate_limit(matrix, dev, lid, order)
                for lid in sorted(matrix["limits"])
                if lid in ("retain_area_kb", "profinet_io_devices")
            ]
        if sw and sw["result"] == RESULT_UNSUPPORTED:
            out.update({"result": RESULT_UNSUPPORTED, "label": RESULT_LABEL[RESULT_UNSUPPORTED],
                        "reason": sw["reason"] + "（功能结论以能组态为前提）"})
        return out

    if limit:
        item = evaluate_limit(matrix, dev, limit, order)
        # value 同时放到顶层：脚本里 `jq .value` 比 `jq .limit.value` 顺手。
        out.update({"result": item["result"], "label": item["label"],
                    "reason": item["reason"], "value": item.get("value"),
                    "limit": item})
        flag = _scope_flag(matrix, "limit", limit, firmware, dev["id"])
        if flag:
            out["scope_flag"] = flag
        return out

    if show_all or (not feature and not limit):
        items = [evaluate_feature(matrix, dev, fid)
                 for fid in matrix["features"]]
        lims = [evaluate_limit(matrix, dev, lid, order)
                for lid in matrix["limits"]]
        out["features"] = items
        out["limits"] = lims
        # 汇总口径：有 unknown 就整体待确认，避免「大部分支持」被读成「全支持」。
        if any(i["result"] == RESULT_UNKNOWN for i in items + lims):
            out.update({"result": RESULT_UNKNOWN, "label": RESULT_LABEL[RESULT_UNKNOWN],
                        "reason": "该代存在未核实的条目，逐条看 features/limits 的 result。"})
        else:
            out.update({"result": RESULT_SUPPORTED, "label": RESULT_LABEL[RESULT_SUPPORTED],
                        "reason": "全部条目都有明确结论。"})
        return out

    out.update({"result": RESULT_BAD_INPUT, "label": RESULT_LABEL[RESULT_BAD_INPUT],
                "reason": "没给 --feature 或 --limit。"})
    return out


# --------------------------------------------------------------------------- #
# 代际差异
# --------------------------------------------------------------------------- #
# 状态迁移的说法：no→yes 与 unknown→yes 是两件不同的事，前者是官方新增，
# 后者可能只是「这一代终于读到数字了」。混成一个词就是在替官方编历史。
_DIFF_FEATURE = {
    ("no", "yes"): "新增",
    ("unknown", "yes"): "由未核实变支持",
    ("yes", "no"): "取消",
    ("yes", "unknown"): "由支持变未核实",
    ("no", "unknown"): "由不支持变未核实",
    ("unknown", "no"): "由未核实变不支持",
}


def resolve_device(matrix: dict, token: str) -> tuple[dict | None, list[dict]]:
    """机型 id 或固件写法 → 一条机型档案；固件写法有歧义时返回候选。

    V3.3 有 ST32 / SR24 两条档案，`--to V3.3` 不足以定代——这正是本工具反复
    强调「ST32 与 SR24 不许合并」的同一条规矩，做差异时也得守：与其猜，不如把
    两个候选摆出来让用户自己选。
    """
    devs = _devices_in_order(matrix)
    for d in devs:
        if d["id"] == token:
            return d, []
    want = normalize_version(token) or token
    # 两边都要归一：normalize_version("V3.2") 是 "3.2"，而表里存的是 "V3.2"，
    # 只归一一边会让 `--from V3.2` 认不出自己的机型。
    hits = [d for d in devs if normalize_version(d["firmware_max"]) == want]
    if len(hits) == 1:
        return hits[0], []
    return None, hits


def _model_of(order_code: str) -> str:
    """`6ES7288-1ST20-0AA0` → `6ES7288-1ST20`（去掉尾号）。

    「新增订货号」这句话只在**型号**真的多了的时候才成立。V2 的 -0AA0 与 -0AA1
    是同一批 8 个型号的两种固件尾号，ST20 在 -0AA0 时代就有——把 `-0AA1` 的 8 个
    全列成「新增订货号」，会被读成「这一代多了 8 个型号」。
    """
    m = re.match(r"^(6ES7288-\w+?)-\w+$", order_code or "")
    return m.group(1) if m else (order_code or "")


def diff_devices(matrix: dict, a: dict, b: dict) -> dict:
    """两代之间表里不一样的条目。只报差异，不解释原因。"""
    fw_of = {d["id"]: d["firmware_max"] for d in _devices_in_order(matrix)}

    features = []
    for fid, spec in matrix["features"].items():
        frm = spec["status"].get(a["id"], "unknown")
        to = spec["status"].get(b["id"], "unknown")
        if frm == to:
            continue
        since = spec.get("since")
        features.append({
            "id": fid, "label": spec["label"], "from": frm, "to": to,
            "change": _DIFF_FEATURE.get((frm, to), f"{frm}→{to}"),
            # 「引入代」只认固件不同代：V3.3 的 ST32 与 SR24 是同一代的两条档案，
            # 拿 since 的 id 直接比会把 SR24 上「自 ST32 起」的功能说成不是新增。
            "introduced": bool(since) and fw_of.get(since) == b["firmware_max"]
                          and fw_of.get(since) != a["firmware_max"],
            "source": spec.get("source", ""),
        })

    limits = []
    for lid, spec in matrix["limits"].items():
        frm = spec["values"].get(a["id"])
        to = spec["values"].get(b["id"])
        if frm == to:
            continue
        if frm is None:
            change = "由待确认变已核实"
        elif to is None:
            change = "由已核实变待确认"
        else:
            change = "数值变化"
        limits.append({"id": lid, "label": spec["label"], "unit": spec.get("unit", ""),
                       "from": frm, "to": to, "change": change})

    added = [c for c in b["order_codes"] if c not in a["order_codes"]]
    a_models = {_model_of(c) for c in a["order_codes"]}
    return {
        "from": {"id": a["id"], "label": a["label"], "firmware_max": a["firmware_max"]},
        "to": {"id": b["id"], "label": b["label"], "firmware_max": b["firmware_max"]},
        # 同一代的两条档案（V3.3 的 ST32 与 SR24）不是「升代」：
        # 说「代际差异」会让读者以为换型号＝升级。
        "same_generation": a.get("generation") == b.get("generation"),
        "order_codes_added": added,
        # 拆开：真新增型号 vs 同型号换尾号。混着说就是编历史。
        "new_models": [c for c in added if _model_of(c) not in a_models],
        "suffix_changed": [c for c in added if _model_of(c) in a_models],
        "features": features,
        "limits": limits,
    }


def render_diff(payload: dict) -> str:
    a, b = payload["from"], payload["to"]
    same = payload.get("same_generation")
    lines = [f"{'档案差异' if same else '代际差异'}：{a['label']}（固件 ≤ {a['firmware_max']}）"
             f" → {b['label']}（固件 ≤ {b['firmware_max']}）"]
    if same:
        # 「同一代」不等于「型号不同」：V2 的 -0AA0 与 -0AA1 是同一批型号的两种固件尾号，
        # 说成「型号不同」就把同一台 ST20 说成了两个型号。
        if payload.get("new_models"):
            who = "同一代的两条档案（型号不同）"
        else:
            who = "同一代、同一批型号的两种固件尾号"
        lines.append(f"      {who}——这不是升代：下面每条差异只说明这两条档案读到的"
                     "证据不同，不是「升级之后多出来的」。")
    if payload.get("new_models"):
        lines.append(f"新增型号：{', '.join(payload['new_models'])}")
    if payload.get("suffix_changed"):
        lines.append(f"同型号换尾号：{', '.join(payload['suffix_changed'])}")
        lines.append("      （型号在起点那代就有，只是固件尾号不同——不是新增型号）")

    lines.append("")
    if payload["features"]:
        lines.append(f"功能（{len(payload['features'])} 条）：")
        for f in payload["features"]:
            mark = "新增" if f["introduced"] and f["change"] == "新增" else f["change"]
            lines.append(f"  [{mark}] {f['label']}：{f['from']} → {f['to']}")
    else:
        lines.append("功能：两条档案状态完全一致，没有一条变化。" if same
                     else "功能：两代状态完全一致，没有一条变化。")

    lines.append("")
    if payload["limits"]:
        lines.append(f"上限（{len(payload['limits'])} 条）：")
        for lim in payload["limits"]:
            frm = "待确认" if lim["from"] is None else f"{lim['from']} {lim['unit']}".strip()
            to = "待确认" if lim["to"] is None else f"{lim['to']} {lim['unit']}".strip()
            lines.append(f"  [{lim['change']}] {lim['label']}：{frm} → {to}")
    else:
        lines.append("上限：两条档案数值完全一致，没有一条变化。" if same
                     else "上限：两代数值完全一致，没有一条变化。")

    lines.append("")
    if same:
        lines.append("说明：本表只报「矩阵里两条档案不同」的条目。同一代的两条档案之间，"
                     "「待确认 → 已核实」只说明另一条档案读到了逐字数字，"
                     "不是换型号或升级带来的能力。")
    else:
        lines.append("说明：本表只报「矩阵里两代不同」的条目。「由未核实变支持」不等于官方"
                     "新增功能——可能只是这一代读到了逐字数字，两件事不要混着说。")
    return "\n".join(lines)


def exit_code(payload: dict) -> int:
    return RESULT_EXIT.get(payload.get("result", RESULT_BAD_INPUT), 3)


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #
def render(payload: dict) -> str:
    lines = [f"查询：{payload['query']['order']}"
             + (f"  固件={payload['query']['firmware']}" if payload["query"]["firmware"] else "")
             + (f"  软件={payload['query']['software']}" if payload["query"]["software"] else "")]
    dev = payload.get("device")
    if dev:
        lines.append(f"机型：{dev['label']}")
        lines.append(f"      组态软件上限 {dev['software_max']} / 固件上限 {dev['firmware_max']}"
                     f"（证据：{dev['evidence']}）")
    lines.append("")
    lines.append(f"结论：{payload['label']}")
    lines.append(f"理由：{payload['reason']}")
    if payload.get("scope_flag"):
        lines.append(f"代际：{payload['scope_flag']}")
    if payload.get("software_check"):
        sw = payload["software_check"]
        lines.append(f"软件：{sw['label']} —— {sw['reason']}")

    for key, title in (("feature", "功能"), ("limit", "上限")):
        item = payload.get(key)
        if not item or not item.get(key + "_label"):
            continue
        lines.append("")
        lines.append(f"{title}：{item.get(key + '_label', '')}")
        if key == "limit" and item.get("value") is not None:
            lines.append(f"      数值：{item['value']} {item.get('unit', '')}".rstrip())
            if item.get("evidence") == "unknown":
                lines.append("      证据：unknown（这一格包内没标证据，按未核实读，别当官方数）")
            elif item.get("evidence"):
                lines.append(f"      证据：{item['evidence']}")
        if item.get("since_label"):
            # 查 G2 的功能、理由里却冒出「传统型 -0AA0」，读起来像答错了型号。
            # 所以「引入代是更早的一代」时必须写明是被继承的，不是这台的身份。
            inherited = item.get("since") and item["since"] != item.get("device")
            lines.append(f"      引入代：{item['since_label']}"
                         + ("（更早的机型，本机型继承）" if inherited else ""))
        if item.get("note"):
            lines.append(f"      说明：{item['note']}")
        for src in item.get("sources", []):
            lines.append(f"      来源：{src.get('title', '')} {src.get('url', '')}".rstrip())

    for c in payload.get("conflicts", []):
        lines.append("")
        lines.append(f"[官方冲突] {c['problem']}")
        lines.append(f"            处理：{c['handling']}")

    if payload.get("features"):
        lines.append("")
        lines.append("逐条：")
        for item in payload["features"]:
            # 逐条里只给 short（V2 -0AA0 / G2 V3.2 …）：完整 label 带型号枚举，
            # 一行一条时会把功能名挤到看不见。
            mark = ""
            if item["result"] == RESULT_SUPPORTED and item.get("since"):
                if item["since"] != item.get("device"):
                    mark = f"（继承自更早的 {item.get('since_short') or item['since_label']}）"
                else:
                    mark = "（本代新增）"
            lines.append(f"  {item['label']:<4} {item['feature_label']}{mark}")
        for item in payload.get("limits", []):
            # 待确认时不能拼上单位：「= 待确认 路」会被读成数值是「待确认 路」。
            if item["value"] is None:
                lines.append(f"  {item['label']:<4} {item['limit_label']}"
                             " = 待确认（这一代没读到官方数字）")
            else:
                lines.append(f"  {item['label']:<4} {item['limit_label']}"
                             f" = {item['value']} {item.get('unit', '')}".rstrip())
    return "\n".join(lines)


def render_markdown(matrix: dict) -> str:
    """给 references/version-matrix.md 用的表格（由本工具生成，别手改）。"""
    devs = _devices_in_order(matrix)
    head = "| 代 | 订货号 | 组态软件上限 | 固件上限 | 证据 |\n|---|---|---|---|---|"
    # 代一列用 short：G2 V3.3 现在有 ST32 / SR24 两条 profile，
    # 只用 generation 会出现两行同名的「G2 V3.3」，读者分不清是哪个型号。
    rows = [f"| {d['short']} | {', '.join(d['order_codes'][:2])}"
            f"{' 等' if len(d['order_codes']) > 2 else ''} | {d['software_max']} "
            f"| {d['firmware_max']} | {d['evidence']} |" for d in devs]
    # 列头必须用 short：V2 有两行（-0AA0 / -0AA1），用 generation 会出现两个同名表头。
    feat_head = ("| 功能 | " + " | ".join(d["short"] for d in devs) + " |\n|"
                 + "---|" * (len(devs) + 1))
    feat_rows = []
    for fid, f in matrix["features"].items():
        cells = []
        for d in devs:
            raw = f["status"].get(d["id"], "unknown")
            cells.append({"yes": "✓", "no": "—", "unknown": "?",
                          "partial": "△"}.get(raw, "?"))
        feat_rows.append(f"| {f['label']} | " + " | ".join(cells) + " |")
    lim_head = ("| 上限 | " + " | ".join(d["short"] for d in devs) + " |\n|"
                + "---|" * (len(devs) + 1))
    lim_rows = []
    for lid, lim in matrix["limits"].items():
        cells = []
        for d in devs:
            v = lim["values"].get(d["id"])
            cells.append(str(v) if v is not None else "?")
        unit = lim.get("unit", "")
        # label 里已经带单位（如「保持区上限（KB）」）时不再重复追加，否则会出现「（KB）（KB）」；
        # 没有单位的条目（如输出类型 relay/transistor）直接不追加，否则会出现空括号「（）」。
        if not unit or unit in lim["label"]:
            name = lim["label"]
        else:
            name = f"{lim['label']}（{unit}）"
        lim_rows.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n\n".join([head + "\n" + "\n".join(rows),
                         feat_head + "\n" + "\n".join(feat_rows),
                         lim_head + "\n" + "\n".join(lim_rows)]) + \
        "\n\n图例：✓ 支持 / — 不支持 / ? 待确认（未读到官方逐版说明）/ △ 部分"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="version_check",
        description="S7-200 SMART 版本能力查询（查不到就答待确认，不外推）")
    ap.add_argument("--version", action="version", version=f"version_check {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="列出表里收录的机型、功能与上限")
    sub.add_parser("markdown", help="输出参考文档用的表格")

    d = sub.add_parser("diff", help="两代之间多了 / 少了什么（只报表里不同，不外推）")
    d.add_argument("--from", dest="frm", required=True,
                   help="起点机型 id 或固件写法，如 g2_v32 或 V3.2")
    d.add_argument("--to", dest="to", required=True,
                   help="终点机型 id 或固件写法，如 g2_v33_st32 或 V3.3（V3.3 有 ST32/SR24 两条，写法有歧义会列候选）")
    d.add_argument("--json", action="store_true", help="输出 JSON，便于接脚本")

    q = sub.add_parser("query", help="按订货号查能力")
    q.add_argument("--order", required=True, help="完整订货号，如 6ES7288-1ST32-0AA0")
    q.add_argument("--firmware", help="CPU 实际固件，如 V3.3（ST32/SR24 必填才能定代）")
    q.add_argument("--software", help="组态软件版本，如 V3.2")
    q.add_argument("--feature", help="功能 id，如 irt_axis_group")
    q.add_argument("--limit", help="上限 id，如 retain_area_kb")
    q.add_argument("--all", action="store_true", help="输出该代全部条目")
    q.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    matrix = load_matrix()

    if args.cmd == "list":
        print("机型：")
        for d in _devices_in_order(matrix):
            print(f"  {d['id']:<8} {d['label']}")
            print(f"           软件 ≤ {d['software_max']} / 固件 ≤ {d['firmware_max']}"
                  f"  [{d['evidence']}]")
        print("\n功能：")
        for fid, f in matrix["features"].items():
            print(f"  {fid:<26} {f['label']}（自 {f.get('since', '?')} 起）")
        print("\n上限：")
        for lid, lim in matrix["limits"].items():
            print(f"  {lid:<26} {lim['label']}")
        return 0

    if args.cmd == "markdown":
        print(render_markdown(matrix))
        return 0

    if args.cmd == "diff":
        a, cand_a = resolve_device(matrix, args.frm)
        b, cand_b = resolve_device(matrix, args.to)
        for side, dev, cands in (("--from", a, cand_a), ("--to", b, cand_b)):
            if dev is None:
                if cands:
                    names = "、".join(f"{c['id']}（{c['label']}）" for c in cands)
                    print(f"[输入无法识别] {side} {args.frm if side == '--from' else args.to}"
                          f" 对应多条档案，请指定机型 id：{names}", file=sys.stderr)
                else:
                    print(f"[输入无法识别] {side} 认不出这个机型，"
                          f"先跑 `version_check.py list` 看收录了哪些 id。", file=sys.stderr)
                return 3
        payload = diff_devices(matrix, a, b)
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json
              else render_diff(payload))
        return 0

    payload = query(matrix, args.order, feature=args.feature, limit=args.limit,
                    firmware=args.firmware, software=args.software,
                    show_all=args.all)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(payload))
    return exit_code(payload)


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
