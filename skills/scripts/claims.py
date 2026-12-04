#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claims.py — 事实源读取层（纯函数，不含业务常量）。

为什么单独一层
--------------
三个 P0 的共同根因不是「某个数字写错了」，而是**事实散落在代码里、且按代际没分层**：

  * `g2_motion_res_check.py` 里 `IRT_IN_GROUP_OK = False` 是 V3.2 的口径，
    V3.3 发布后它变成错的事实，但代码里没有任何地方能看出「这是哪一代的」；
  * `g2_io_capacity_check.py` 的 `V2_ONLY` 黑名单把 V3.3 新增的 9 个型号全判成
    「V2 的模块，G2 没有」；
  * `version_matrix.json` 用一条 `g2_v33` 同时装 ST32 与 SR24，SR24 的保持区
    40 KB 装不下就只能写 null，于是「有官方数字」被降级成「待确认」。

所以事实只留一份：`claims.jsonl` 一行一条断言，带 source_id / page_date /
evidence / quote / applies_to.fw_min。工具层只做「查事实 + 按固件求值」，
不再自己写业务数字。

三态原则（贯穿全部查询）
------------------------
| 情况 | 输出 |
|---|---|
| 命中，且固件够 | supported |
| 命中，但固件不够 | unsupported（并给出引入版本） |
| 固件没给 / 事实本身 unknown | unknown（拒绝下结论，不拿邻代顶） |

证据标签只用四个：observed / official / inferred / unknown。
`inferred` 的条目必须能在 note 里写出依据，否则不许入库。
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
from pathlib import Path

DIR = Path(__file__).resolve().parent
CLAIMS_PATH = DIR / "claims.jsonl"
CATALOG_V32 = DIR / "catalog_g2_v32.json"
CATALOG_V33 = DIR / "catalog_g2_v33.json"
MODEL_GEN = DIR / "model_generation.json"

# 证据分级：只有这四个词，写别的视为脏数据。
EVIDENCE_LEVELS = ("observed", "official", "inferred", "unknown")

# 结论三态（与 version_check 的 supported/unsupported/unknown 对齐）
OK = "supported"
NO = "unsupported"
UNKNOWN = "unknown"


# ---------------------------------------------------------------- 固件
def fw_tuple(text: str | None) -> tuple[int, int] | None:
    """'V3.3' / 'v3.3' / '3.3' / 'V3' → (3, 3) / (3, 0)。认不出返回 None。"""
    if text is None:
        return None
    s = str(text).strip().upper().replace(" ", "").lstrip("V")
    if not s:
        return None
    m = re.match(r"^(\d+)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def fw_text(k: tuple[int, int] | None) -> str:
    return "—" if k is None else f"V{k[0]}.{k[1]}"


# ---------------------------------------------------------------- 断言
def load_claims(path: Path | None = None) -> dict[str, dict]:
    p = Path(path) if path else CLAIMS_PATH
    out: dict[str, dict] = {}
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        rec = json.loads(line)
        cid = rec.get("claim_id")
        if not cid:
            raise ValueError(f"claims.jsonl 第 {n} 行缺 claim_id")
        if cid in out:
            raise ValueError(f"claims.jsonl 第 {n} 行 claim_id 重复：{cid}")
        ev = rec.get("evidence")
        if ev not in EVIDENCE_LEVELS:
            raise ValueError(f"claims.jsonl 第 {n} 行 evidence「{ev}」不是 "
                             f"{'/'.join(EVIDENCE_LEVELS)} 之一")
        if not rec.get("source_id"):
            raise ValueError(f"claims.jsonl 第 {n} 行（{cid}）缺 source_id")
        out[cid] = rec
    return out


_CACHE: dict[str, dict] | None = None


def claims() -> dict[str, dict]:
    global _CACHE
    if _CACHE is None:
        _CACHE = load_claims()
    return _CACHE


def claim(claim_id: str) -> dict | None:
    return claims().get(claim_id)


def value(claim_id: str) -> object:
    """取断言的「值」：先看 value 字段，没有就返回 fact 原文。"""
    rec = claim(claim_id)
    if rec is None:
        return None
    return rec.get("value", rec.get("fact"))


def supported(claim_id: str, fw: str | tuple[int, int] | None) -> str:
    """按固件求值：supported / unsupported / unknown。

    固件没给就返回 unknown——这是「版本未知不给版本相关结论」的落地，
    不是保守，是因为同一句话跨代真的会反。
    """
    rec = claim(claim_id)
    if rec is None:
        return UNKNOWN
    k = fw if isinstance(fw, tuple) else fw_tuple(fw)
    if k is None:
        return UNKNOWN
    fw_min = (rec.get("applies_to") or {}).get("fw_min")
    if not fw_min:
        return OK
    need = fw_tuple(fw_min)
    if need is None:
        return UNKNOWN
    return OK if k >= need else NO


def introduced(claim_id: str) -> str | None:
    rec = claim(claim_id)
    if rec is None:
        return None
    return (rec.get("applies_to") or {}).get("fw_min")


# ---------------------------------------------------------------- 代际范围
# 一条断言说的「是哪一代」，与它「从哪一代起成立」是两件事：
#   fw_min  V3.2  → 从 V3.2 起就成立（一般规则，往后仍然成立）
#   scope   V3.2  → 这句话是**从 V3.2 那版页面**读来的，V3.3 上有没有改过不知道
# 分开记的原因：`motion.irt_axes`「PN IRT 轴最多 8 个」是从 S4074（2026-04-09，
# V3.2 时代）读来的，V3.3 页面没重述。V3.3 上它大概还是 8，但「大概」不是证据。
# 所以用户拿 V3.3 来问时，这条必须被标出来：数字照给，来源代际要说清。
SCOPES = ("V3.2", "V3.3")


def scope(claim_id: str) -> str | None:
    rec = claim(claim_id)
    return None if rec is None else rec.get("scope")


def scope_flag(claim_id: str, fw: str | tuple[int, int] | None) -> str | None:
    """问的是更新的一代、而断言是从旧页面读的 → 返回一句标红；否则 None。

    只标「scope 比问的那一代旧」。scope 比问的那一代新（拿 V3.3 的页面去答
    V3.2 的问题）不会走到这里——那种情况 `supported()` 已经判成 unsupported 了。
    """
    rec = claim(claim_id)
    if rec is None:
        return None
    k = fw if isinstance(fw, tuple) else fw_tuple(fw)
    sc = fw_tuple(rec.get("scope"))
    if k is None or sc is None or k <= sc:
        return None
    return (f"这条是从 {rec.get('scope')} 那一版页面读的，"
            f"{fw_text(k)} 上是否仍成立未核实——数字照给，别当 {fw_text(k)} 的结论")


# ---------------------------------------------------------------- 目录
def _read_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def catalog(fw: str | tuple[int, int] | None) -> dict[str, dict] | None:
    """按固件取 G2 模块目录。V3.3 = V3.2 全部 + V3.3 新增（extends 合并）。

    fw 为 None 返回 None：**没有版本就没有目录**，这是三态的第一格。
    """
    k = fw if isinstance(fw, tuple) else fw_tuple(fw)
    if k is None:
        return None
    if k < (3, 1):
        return {}
    base = _read_json(CATALOG_V32)
    mods = dict(base["modules"])
    if k >= (3, 3):
        v33 = _read_json(CATALOG_V33)
        mods.update(v33["modules"])
    return mods


def catalog_fw_label(fw: str | tuple[int, int] | None) -> str:
    k = fw if isinstance(fw, tuple) else fw_tuple(fw)
    if k is None:
        return "未给固件"
    if k >= (3, 3):
        return "V3.3"
    if k >= (3, 2):
        return "V3.2"
    if k >= (3, 1):
        return "V3.1"
    return fw_text(k)


def models() -> dict[str, dict]:
    return _read_json(MODEL_GEN)["models"]


def model_info(model: str) -> dict | None:
    return models().get((model or "").upper())


def resolve_model(model: str, fw: str | tuple[int, int] | None) -> dict:
    """型号 × 固件 → 三态结论。

    返回 {status, module, introduced_fw, order, alternative, msg}
      status = ok        目录命中，可以用
      status = future    知道引入版本，但这台固件上没有
      status = absent    G2 任何固件都没有这个型号（经典 V2 的型号）
      status = unknown   连引入版本都不知道，拒绝下结论
      status = need_fw   型号只在更高固件目录里，但没给固件 → 判不了
    """
    key = (model or "").strip().upper()
    info = model_info(key)
    cat = catalog(fw)

    if cat is not None and key in cat:
        return {"status": "ok", "module": cat[key], "introduced_fw": None,
                "order": cat[key].get("order"), "alternative": "", "msg": ""}

    if info is None:
        return {"status": "unknown", "module": None, "introduced_fw": None,
                "order": None, "alternative": "",
                "msg": "本包没有收录这个型号（连它属于哪一代都没有官方依据），"
                       "请按官方最新样本/选型手册核对"}

    intro = info.get("introduced_fw")
    alt = info.get("alternative", "")
    if info.get("in_g2") is False:
        return {"status": "absent", "module": None, "introduced_fw": None,
                "order": info.get("order"), "alternative": alt,
                "msg": "G2 目录里没有这个型号"}

    if intro is None:
        return {"status": "unknown", "module": None, "introduced_fw": None,
                "order": info.get("order"), "alternative": alt,
                "msg": "知道它属于 G2，但没有读到引入固件——拒绝下结论"}

    if cat is None:
        return {"status": "need_fw", "module": None, "introduced_fw": intro,
                "order": info.get("order"), "alternative": alt,
                "msg": f"该型号 {intro} 起才有，没给固件就判不了它在不在这台 CPU 上"}

    # 目录已按固件展开：到这里说明这台固件上没有它，但知道引入版本
    return {"status": "future", "module": None, "introduced_fw": intro,
            "order": info.get("order"), "alternative": alt,
            "msg": f"该型号 {intro} 起可选" + (f"（订货号 {info['order']}）"
                                              if info.get("order") else "")}


# ---------------------------------------------------------------- 自检
# 型号 / 版本 / 订货号里的数字不是「数据」：SR24 的 24、V3.3 的 3.3、S5620 的 5620
# 若参与比对，每条断言都会被判成「缺数字」，这一项就废了。先剔标识再比。
_IDENT = re.compile(
    r"(?:6ES7288[\w\-]*|S\d{4}|(?:SR|ST|CR|EM|SB|DP)\s?\d{2}|G[12]|V\d+(?:\.\d+)*|"
    r"PROFINET|IRT|PTO|HSC|PID|RS485|RS232|PLC|CPU|IO)")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _nums(text: str | None) -> set[str]:
    return set(_NUM.findall(_IDENT.sub(" ", text or "")))


def quote_coverage() -> list[dict]:
    """official 断言的 `fact` 里，有多少数字在 `quote` 里找不到。

    为什么要单列一项：`official` 的承诺是「这句话原文这么写」，可 `audit()` 只查
    quote **非空**——写半句原文也算过。实测 39 条里有 5 条属于「fact 比 quote 多出
    一截」：端口数、编码器轴减少后的余量、扩展槽位数、65% 占用率那几处，原文摘录
    里根本没有，是**包内推算混进了 official**。

    这一项**不判对错**（型号标识、推算都可能合理），只把「原文没覆盖到的那部分」
    摆到台面上，让写的人自己决定：补原文摘录，还是把那半句标成推算。
    """
    out = []
    for cid, rec in claims().items():
        if rec.get("evidence") != "official":
            continue
        miss = sorted(_nums(rec.get("fact")) - _nums(rec.get("quote")))
        if miss:
            out.append({"claim_id": cid, "numbers": miss,
                        "fact": rec.get("fact", ""), "quote": rec.get("quote", "")})
    return out


def audit() -> list[str]:
    """事实源自身的体检：返回问题清单（空 = 干净）。

    查六件：证据标签合法、inferred 必须写依据、catalog 里的 claim_id 存在、
    引入固件与目录一致（V3.3 目录里的新型号不能写成 V3.2 引入）、
    `scope` 合法且不早于 `fw_min`（不可能「从 V3.2 页面读到 V3.3 才有的功能」）、
    **official 的 fact 里不许有 quote 背不下来的数字**（见 `quote_coverage`）。
    """
    issues: list[str] = []
    cl = claims()
    for cid, rec in cl.items():
        if rec["evidence"] == "inferred" and not rec.get("note"):
            issues.append(f"{cid}：标了 inferred 却没写依据（note 为空）")
        if rec["evidence"] == "official" and not rec.get("quote"):
            issues.append(f"{cid}：标了 official 却没抄原文片段（quote 为空）")
        sc = rec.get("scope")
        if sc not in SCOPES:
            issues.append(f"{cid}：scope「{sc}」不在 {'/'.join(SCOPES)} 里——"
                          "每条断言都要说清是从哪一代的页面读来的")
            continue
        need = (rec.get("applies_to") or {}).get("fw_min")
        if need and fw_tuple(sc) and fw_tuple(need) and fw_tuple(sc) < fw_tuple(need):
            issues.append(f"{cid}：scope 是 {sc}，但断言说 {need} 起才成立——"
                          "不可能从旧页面读到新一代才有的东西")

    # official 的承诺是「原文这么写」。fact 比 quote 多出来的数字，要么补摘录，
    # 要么挪进 note 标成推算——不许两者混在一句话里当官方数字用。
    for gap in quote_coverage():
        issues.append(f"{gap['claim_id']}：fact 里的 {', '.join(gap['numbers'])} "
                      "在 quote 里找不到——补原文摘录，或把那半句挪进 note 标成推算")

    for path in (CATALOG_V32, CATALOG_V33):
        data = _read_json(path)
        for model, mod in data["modules"].items():
            cid = mod.get("claim_id")
            if not cid:
                continue
            if cid not in cl:
                issues.append(f"{path.name} 的 {model} 引用了不存在的断言 {cid}")
                continue
            need = introduced(cid)
            if need and fw_tuple(data["fw"]) < fw_tuple(need):
                issues.append(f"{path.name} 的 {model} 写在 {data['fw']} 目录里，"
                              f"但断言 {cid} 说 {need} 起才有")
    return issues


def main() -> int:
    """单独跑时的自检入口（被 3 个工具 import 时不执行）。"""
    problems = audit()
    print(f"claims.jsonl：{len(claims())} 条断言")
    print(f"目录：V3.2 {len(_read_json(CATALOG_V32)['modules'])} 个型号 / "
          f"V3.3 {len(catalog('V3.3') or {})} 个型号（含继承）")
    # 代际分布：scope 比最新一代旧的，在最新一代上「没重述过」，必须能一眼看见
    old = sorted(cid for cid, r in claims().items() if r.get("scope") == "V3.2")
    print(f"代际：V3.2 {len(old)} 条 / V3.3 "
          f"{sum(1 for r in claims().values() if r.get('scope') == 'V3.3')} 条")
    if old:
        print(f"  以下 {len(old)} 条是从 V3.2 那一版页面读的，V3.3 上未重述"
              "（数字照给，但别当 V3.3 的结论）：")
        for cid in old:
            print(f"    · {cid}")
    if problems:
        print("\n自检问题：")
        for p in problems:
            print(f"  · {p}")
    else:
        print("自检：干净")
    return 1 if problems else 0


if __name__ == "__main__":
    # 尾部兜底：本模块被 3 个工具 import，正常不单独跑；一旦单独跑就必须
    # 守住退出码口径——输入类（读不到/格式坏）退 3，自身出错退 4，不能让它
    # 崩成解释器默认的 1（那是「查出问题」的意思）。
    import sys as _sys
    import traceback as _tb
    try:
        _rc = main()
    except SystemExit as _exc:
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        _input_like = (OSError, UnicodeError, KeyError, IndexError, ValueError)
        if isinstance(_exc, _input_like):
            print(f"[输入错] {type(_exc).__name__}: {_exc}", file=_sys.stderr)
            print("claims.jsonl 或目录 JSON 读不到/格式不对，退出码 3 = 输入错。",
                  file=_sys.stderr)
            _rc = 3
        else:
            _tb.print_exc()
            print("[内部错误] 工具自身出错（退出码 4）。", file=_sys.stderr)
            _rc = 4
    _sys.exit(_rc)
