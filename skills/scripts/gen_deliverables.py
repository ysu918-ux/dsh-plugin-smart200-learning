#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_deliverables.py — 把配置表变成能交出去的三个产物（离线只读源、只写你指定的文件）。

一句话：包里的工具能回答「**资源够不够**」，但交不出「**能落地成表**」——资源够
只是及格线，交付线是三张表：点表、BOM、系统块建议值。这一层过去全靠人抄，
而抄出来的东西没人校：

| 工具 | 管什么 | 为什么不够 |
|---|---|---|
| `symbol_import.py` | 把**已经合法**的 CSV 写进工程符号表 | 它只认格式，点表还得人先整理好 |
| `power_budget.py` | 电源两本账算够不够 | 算出「够」，但交不出一张采购清单 |
| `io_map.py` | 硬件组态的地址分配 | 只讲规则，不产出可导的表 |
| `version_check.py` | 某个订货号在某个固件上有没有 | 不把它落成 BOM 里的「V3.3 起可选」 |
| `constraint_check.py` | 这套配置有没有当场冲突 | 只判能不能跑，不产出交付物 |

三个子命令，各出一张表：

1. **`io`** 点表 → 符号表 CSV（`表名,名称,地址,数据类型,注释,保持`），可直接喂给
   `symbol_import.py plan/apply`。顺手把**不能导入的行逐条点名**：地址里有全角、
   名称为空、名称重名、地址重复、分区认不出。
2. **`bom`** 配置表 → 采购清单 CSV：类别、型号、订货号、数量、点数、输出类型、
   引入固件。型号不在当前固件目录里时走「V3.3 起可选」分支并给出订货号。
3. **`sysblock`** 配置表 → 系统块建议值 Markdown：保持区上限与建议口径、PID 回路
   分配、HSC 通道与引脚、PTO 轴与占用 Q、通信端口与要调哪个库。

**三个产物里的数字一个都不新造**：型号与订货号来自 `catalog_g2_v32/v33.json`，
保持区上限与 PID 回路上限来自 `claims.jsonl`，功耗来自 `power_budget.module_load()`。
本工具自己只做三件事：**校验格式、按类归并、把官方口径排成表**。

用法
----
    python gen_deliverables.py map
    python gen_deliverables.py demo {io|bom|sysblock}
    python gen_deliverables.py io 点表.csv [--out 符号表.csv] [--no-meta]
    python gen_deliverables.py bom 配置表.csv [--out bom.csv]
    python gen_deliverables.py sysblock 配置表.csv [--out 建议值.md]

不给 `--out` 就打屏（方便看一眼再存）。`bom` 与 `sysblock` 的输入格式与
`constraint_check.py` **共用一份**（同一个 `COL_ALIAS` 与同一个 `normalize()`）——
一张配置表，先跑 `constraint_check check` 看有没有冲突，再跑这里出交付物。

退出码
------
0 生成成功且没有要拦的行 / 1 生成了但有行被拒或型号认不出（看报告）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）/ 4 内部错误。
**本工具不用 2**：它不产出「判不了」，参数错一律退 3。

点表列（`io` 的输入，别名见 IO_ALIAS）
--------------------------------------
    表名, 名称, 地址, 数据类型, 注释, 保持, 模块, 点位类型

只有「名称」「地址」必填；`保持` 是三态（是 / 否 / 空 = 这行没提），与
`symbol_import.py` 完全一致，空不能写成「否」。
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
import re
import sys
from pathlib import Path

try:
    import claims as _claims
    import constraint_check as _cc
    import power_budget as _pb
except ImportError:  # 直接 python scripts/gen_deliverables.py 时也能跑
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import claims as _claims
    import constraint_check as _cc
    import power_budget as _pb

# ---------------------------------------------------------------- 常量
IO_COLS = ("表名", "名称", "地址", "数据类型", "注释", "保持", "模块", "点位类型")

IO_ALIAS = {
    "table": ("table", "表名", "符号表", "表格", "表"),
    "name": ("name", "名称", "符号", "符号名", "变量名", "变量"),
    "addr": ("addr", "address", "地址", "绝对地址"),
    "dtype": ("dtype", "数据类型", "类型", "data type"),
    "comment": ("comment", "注释", "说明", "备注"),
    "retain": ("retain", "保持", "保持性", "断电保持"),
    "module": ("module", "模块", "所属模块", "位号"),
    "dot": ("dot", "点位类型", "点类型", "信号类型", "DI/DO"),
}

# 地址分区排序：按「先本体数字量、再模拟量、再存储区」排，与组态界面的顺序一致
AREA_ORDER = ("I", "Q", "M", "SM", "V", "S", "L", "T", "C", "HC",
              "AI", "AQ")

# 认得出的分区。只判「这个分区存不存在」，不判「这个分区能不能写」——
# 后者归 symbol_import.py，它认不认才是最终答案。
KNOWN_AREAS = AREA_ORDER + ("AC",)

# 分区后面那一段：可选尺寸字母 B/W/D + 数字 + 可选的位号
TAIL_RE = re.compile(r"^([BWD])?(\d+)(?:\.([0-7]))?$")

FULLWIDTH_RE = re.compile(r"[^\x00-\x7f]")
BAD_NAME_RE = re.compile(r"\s")

BOM_COLS = ("序号", "类别", "型号", "订货号", "数量", "点数", "输出类型",
            "引入固件", "备注")

BOUNDARY = [
    "只把配置表排成表，不组态、不下载、不连设备、不改工程",
    "点表的地址合法性只查「全角、空、重名、重复、分区认不出」五项；"
    "某个地址类型能不能写进工程，归 symbol_import.py 判——它认不认，才是最终答案",
    "符号名的长度上限与可用字符集本包未取到官方页面，只查空、空格、重名，不查长度",
    "BOM 的功耗列只给 power_budget 能算的型号；G2 型号只认带 _V33 后缀的条目，"
    "不带后缀的是 V2 线的同名模块，不借它的数字；算不了的标「未核实」"
    "且不计入合计——编一个数字比「不认识」更危险",
    "系统块建议值里的「建议」是本包口径不是官方值，凡不是官方数字的都标 inferred",
    "不生成接线图、不生成程序、不生成 HMI 画面",
    "本工具不用退出码 2：它不产出判不了，2 在这里没有含义",
    "永远成立的边界说明不算问题条，干净表能退 0",
]


# ---------------------------------------------------------------- 小工具
def _s(text: str | None) -> str:
    return str(text if text is not None else "").strip()


def _pick(header: list[str], alias: dict[str, tuple[str, ...]]) -> dict[str, int]:
    norm = [h.strip().lower().replace(" ", "") for h in header]
    pos: dict[str, int] = {}
    for key, names in alias.items():
        for i, h in enumerate(norm):
            if h in (n.lower().replace(" ", "") for n in names):
                pos[key] = i
                break
    return pos


def _read_csv(path: Path, alias: dict[str, tuple[str, ...]],
              need: tuple[str, ...]) -> tuple[list[dict], str]:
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
    pos = _pick(reader[0], alias)
    miss = [k for k in need if k not in pos]
    if miss:
        cn = {"name": "名称", "addr": "地址", "kind": "类别"}
        return [], ("表头缺列：" + "、".join(cn.get(k, k) for k in miss)
                    + "（列名见别名表，或跑 map 看要求）")
    rows: list[dict] = []
    for n, raw in enumerate(reader[1:], start=1):
        r = {"_row": n}
        for key, i in pos.items():
            r[key] = raw[i] if i < len(raw) else ""
        rows.append(r)
    return rows, ""


def _write_csv(path: Path | None, header: tuple[str, ...],
               rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    text = buf.getvalue()
    if path is not None:
        path.write_text(text, encoding="utf-8-sig", newline="")
        return f"已写入 {path}（{len(rows)} 行，utf-8-sig 带 BOM，Excel 直接打开不乱码）"
    return text


def split_addr(addr: str) -> tuple[str, re.Match] | None:
    """把 `VW100` 拆成 ("V", <W100 的匹配>)。

    不能用一个正则一把梭：`[A-Z]{1,3}` 是贪婪的，`VW100` 会被拆成「分区 VW」，
    把尺寸字母吃掉。按已知分区**由长到短**试前缀才稳（`SM0.0` 要先试 SM 再试 S）。
    """
    up = addr.upper()
    for area in sorted(KNOWN_AREAS, key=len, reverse=True):
        if up.startswith(area):
            m = TAIL_RE.match(up[len(area):])
            if m:
                return area, m
    return None


def _addr_key(addr: str) -> tuple:
    got = split_addr(addr)
    if got is None:
        return (99, 0, 0, addr)
    area, m = got
    rank = AREA_ORDER.index(area) if area in AREA_ORDER else 90
    return (rank, int(m.group(2)), int(m.group(3) or 0), addr)


# ---------------------------------------------------------------- io
def gen_io(path: Path, with_meta: bool = True
           ) -> tuple[str, int, tuple[str, ...], list[list[str]]]:
    rows, err = _read_csv(path, IO_ALIAS, ("name", "addr"))
    if err:
        return err, 3, (), []

    ok: list[dict] = []
    bad: list[str] = []
    names: dict[str, str] = {}
    addrs: dict[str, str] = {}

    for r in rows:
        name = _s(r.get("name"))
        addr = _s(r.get("addr")).upper()
        where = f"第 {r['_row']} 行"
        if not name:
            bad.append(f"{where}：名称为空")
            continue
        if not addr:
            bad.append(f"{where}（{name}）：地址为空")
            continue
        if FULLWIDTH_RE.search(addr):
            bad.append(f"{where}（{name}）：地址「{addr}」里有全角字符，"
                       "软件只认半角")
            continue
        if BAD_NAME_RE.search(name):
            bad.append(f"{where}：名称「{name}」里有空格")
            continue
        if name.lower() in names:
            bad.append(f"{where}：名称「{name}」与{names[name.lower()]}重名")
            continue
        if addr in addrs:
            bad.append(f"{where}（{name}）：地址 {addr} 与{addrs[addr]}重复")
            continue
        if split_addr(addr) is None:
            head = re.match(r"^[A-Z]+", addr)
            if head and head.group() not in KNOWN_AREAS:
                bad.append(f"{where}（{name}）：地址「{addr}」的分区"
                           f"「{head.group()}」认不出——可用 "
                           + "/".join(KNOWN_AREAS))
            else:
                bad.append(f"{where}（{name}）：地址「{addr}」认不出——"
                           "要写成 I0.0 / MB0 / VW100 / AIW16 这样")
            continue
        names[name.lower()] = where
        addrs[addr] = where
        ok.append(r)

    ok.sort(key=lambda r: (_s(r.get("table")) or " ", _addr_key(_s(r.get("addr")))))

    head = IO_COLS if with_meta else IO_COLS[:6]
    body: list[list[str]] = []
    for r in ok:
        vals = [(_s(r.get("table")) or "符号表"), _s(r.get("name")),
                _s(r.get("addr")).upper(), _s(r.get("dtype")),
                _s(r.get("comment")), _s(r.get("retain"))]
        if with_meta:
            vals += [_s(r.get("module")), _s(r.get("dot"))]
        body.append(vals)

    out = [f"点表 → 符号表 CSV：可导入 {len(ok)} 行，被拒 {len(bad)} 行", ""]
    if bad:
        out.append("被拒的行（这些不要直接导入，先改好）：")
        for b in bad:
            out.append(f"  · {b}")
        out.append("")
    if ok:
        tables: dict[str, int] = {}
        for r in ok:
            t = _s(r.get("table")) or "符号表"
            tables[t] = tables.get(t, 0) + 1
        out.append("按符号表分：")
        for t in sorted(tables):
            out.append(f"  · {t}：{tables[t]} 行")
        out.append("")
        out.append("导入方式：")
        out.append("  python scripts/symbol_import.py plan 工程.smart 符号表.csv")
        out.append("  python scripts/symbol_import.py apply 工程.smart 符号表.csv "
                   "--out 新.smart")
        out.append("")
        out.append("「保持」列是三态：是 / 否 / 空（= 这行没提，沿用原值）。"
                   "空不能写成「否」，否则一次往返就把断电保持位抹平了。")
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out), (1 if bad else 0), head, body


def run_io(path: Path, out: Path | None, with_meta: bool) -> int:
    text, rc, head, body = gen_io(path, with_meta)
    if rc == 3:
        print(text)
        return 3
    if out is not None and body:
        print(_write_csv(out, head, body))
        print()
        print(text.split("\n\n边界：")[0])
    else:
        print(text)
    return rc


# ---------------------------------------------------------------- bom
def _power_key(model: str, in_g2: bool) -> str | None:
    """G2 型号只认带 `_V33` 后缀的功耗条目。

    `power_budget.MODULES` 里 `DE08` / `DT08` / `DR08` 这些**不带后缀**的条目是
    **V2 线**的同名模块；G2 的 DE08/DT08/DR08 是 V3.3 才新增的另一个订货号。
    直接按名字取会把 V2 的 105 mA 安到 G2 模块头上——这正是本包一直在防的
    「拿邻代数字顶」。宁可标「未核实」，不借。
    """
    if in_g2:
        key = model + "_V33"
        return key if key in _pb.MODULES else None
    return model if model in _pb.MODULES else None


def gen_bom(path: Path) -> tuple[str, int, list[list[str]]]:
    rows, err = _cc.load_rows(path)
    if err:
        return err, 3, []
    # 与 constraint_check 共用同一份归一化：一张表，两个工具读出同一个意思
    _cc.normalize(rows)
    cpu_row = next((r for r in rows if r.get("_kind") == "CPU"), None)
    fw_key = _claims.fw_tuple(cpu_row.get("fw")) if cpu_row else None
    cat = _claims.catalog(fw_key) if fw_key else None
    cat32 = _claims.catalog("V3.2") or {}

    items: list[dict] = []
    unknown: list[str] = []
    for r in rows:
        kind = r.get("_kind")
        if kind not in ("CPU", "模块"):
            continue
        model = _s(r.get("model")).upper()
        if not model:
            continue
        if kind == "CPU":
            info = _claims.model_info(model) or {}
            items.append({"kind": "CPU", "model": model,
                          "order": info.get("order", ""),
                          "points": "", "dot": "", "intro": "—",
                          "note": ""})
            continue
        rec = (cat or {}).get(model)
        if rec is None:
            cat33 = _claims.catalog("V3.3") or {}
            if model in cat33:
                unknown.append(
                    f"「{model}」不在固件 {_claims.fw_text(fw_key)} 的目录里，"
                    f"V3.3 起可选（订货号 {cat33[model].get('order', '见 S5619')}）")
                items.append({"kind": cat33[model].get("kind", "EM"),
                              "model": model,
                              "order": cat33[model].get("order", ""),
                              "points": _points(cat33[model]),
                              "dot": cat33[model].get("do_type") or "",
                              "intro": "V3.3",
                              "note": "当前固件没有，要升固件或换型号"})
            else:
                unknown.append(f"「{model}」不在 G2 目录里，需人工确认")
                items.append({"kind": "?", "model": model, "order": "",
                              "points": "", "dot": "", "intro": "?",
                              "note": "目录里没有，订货号与点数待确认"})
            continue
        items.append({"kind": rec.get("kind", "EM"), "model": model,
                      "order": rec.get("order", ""),
                      "points": _points(rec),
                      "dot": rec.get("do_type") or "",
                      "intro": "V3.1" if model in cat32 else "V3.3",
                      "note": ""})

    merged: dict[tuple, dict] = {}
    for it in items:
        key = (it["kind"], it["model"], it["order"], it["intro"], it["note"])
        if key in merged:
            merged[key]["qty"] += 1
        else:
            it["qty"] = 1
            merged[key] = it

    body: list[list[str]] = []
    for n, it in enumerate(merged.values(), start=1):
        body.append([str(n), _kind_cn(it["kind"]), it["model"], it["order"],
                     str(it["qty"]), it["points"],
                     _dot_cn(it["dot"]), it["intro"], it["note"]])

    n_em = sum(it["qty"] for it in merged.values() if it["kind"] == "EM")
    n_sb = sum(it["qty"] for it in merged.values() if it["kind"] == "SB")
    n_cpu = sum(it["qty"] for it in merged.values() if it["kind"] == "CPU")

    out = [f"配置表 → BOM：{len(body)} 个型号行；CPU {n_cpu} 台 / "
           f"扩展模块 {n_em} 个 / 信号板 {n_sb} 个", ""]
    if fw_key is not None:
        out.append(f"固件口径：{_claims.fw_text(fw_key)}"
                   f"（目录里 {len(cat or {})} 个型号）")
        if n_em > 16:
            out.append("  · 扩展模块 16 个上限：超了")
        if n_sb > 2:
            out.append("  · 信号板 2 个上限：超了")
        out.append("")
    if unknown:
        out.append("要拦的行：")
        for u in unknown:
            out.append(f"  · {u}")
        out.append("")

    rated: list[str] = []
    unrated: list[str] = []
    p5 = p24 = 0
    for it in merged.values():
        if it["kind"] == "CPU":
            continue
        in_g2 = it["model"] in (cat or {}) or it["model"] in cat32
        key = _power_key(it["model"], in_g2)
        m5, m24 = _pb.module_load(key) if key else (None, None)
        if m5 is None or m24 is None:
            unrated.append(f"{it['model']} × {it['qty']}")
            continue
        p5 += m5 * it["qty"]
        p24 += m24 * it["qty"]
        rated.append(f"{it['model']} × {it['qty']}：5V {m5} mA / 24V {m24} mA")

    if rated:
        out.append(f"模块功耗合计（只算能算的）：5V {p5} mA / 24V {p24} mA")
        for r in rated:
            out.append(f"  · {r}")
    if unrated:
        out.append("功耗未核实（不计入合计）：" + "、".join(unrated))
    if rated or unrated:
        out.append("")
        out.append("要连 CPU 本体的 5V/24V 两本账一起看，跑：")
        out.append("  python scripts/power_budget.py calc --cpu <型号> --fw <固件> "
                   "--modules " + ",".join(it["model"] for it in merged.values()
                                           if it["kind"] != "CPU"))
        out.append("")
    out.append("边界：")
    for b in BOUNDARY:
        out.append(f"  · {b}")
    return "\n".join(out), (1 if unknown else 0), body


def _points(rec: dict) -> str:
    bits = []
    for key, label in (("di", "DI"), ("do", "DO"), ("ai_ui", "AI"),
                       ("ai_rtd", "RTD"), ("ai_tc", "TC"), ("aq_ui", "AQ")):
        v = rec.get(key) or 0
        if v:
            bits.append(f"{label}{v}")
    return " / ".join(bits)


def _kind_cn(kind: str) -> str:
    return {"CPU": "CPU", "EM": "扩展模块", "SB": "信号板"}.get(kind, "待确认")


def _dot_cn(dot: str) -> str:
    return {"relay": "继电器", "transistor": "晶体管"}.get(dot, "")


def run_bom(path: Path, out: Path | None) -> int:
    text, rc, body = gen_bom(path)
    if rc == 3:
        print(text)
        return 3
    if out is not None and body:
        print(_write_csv(out, BOM_COLS, body))
        print()
        print(text.split("\n\n边界：")[0])
    else:
        print(text)
    return rc


# ---------------------------------------------------------------- sysblock
def gen_sysblock(path: Path) -> tuple[str, int]:
    rows, err = _cc.load_rows(path)
    if err:
        return err, 3
    _cc.normalize(rows)
    cpu_row = next((r for r in rows if r.get("_kind") == "CPU"), None)
    fw_key = _claims.fw_tuple(cpu_row.get("fw")) if cpu_row else None
    model = _s(cpu_row.get("model")).upper() if cpu_row else ""

    L: list[str] = ["# 系统块建议值", ""]
    if cpu_row is None:
        L.append("> 表里没有「类别=CPU」那一行，下面凡是跟型号有关的数都标「未核实」。")
        L.append("")
    else:
        L.append(f"> CPU {model or '未给'} / 固件 "
                 f"{_claims.fw_text(fw_key) if fw_key else '未给'}。"
                 "本页是建议口径，不是官方配置；凡不是官方数字的都标 `inferred`。")
        L.append("")

    # 一、保持区
    L.append("## 一、保持区")
    L.append("")
    limit = None
    if model == "SR24":
        limit = _claims.value("spec.sr24.retain_area_kb")
    asked = next((r.get("_retain_kb") for r in rows
                  if r.get("_retain_kb") is not None), None)
    if limit is not None:
        L.append(f"- 官方上限：**{limit} KB**（`spec.sr24.retain_area_kb`）")
    else:
        L.append("- 官方上限：**未核实**（这台不是 SR24，`claims` 里没有对应断言；"
                 "跑 `version_check --limit retain_area_kb`）")
    if asked is not None:
        L.append(f"- 你这张表填的需求：**{asked:g} KB**")
        if limit is not None and asked > float(limit):
            L.append("- **超上限**，要减到上限以内")
    L.append("- 建议口径（`inferred`）：**先按实际要保的数据量给，别一次给满**。"
             "保持区是 V 区里划出去的一段，给满会把可用的 V 区压小；"
             "而改保持区必须**重新下载系统块**，下系统块又会把这段数据初始化。")
    L.append("")

    # 二、PID
    loops = sorted({int(r["_loop"]) for r in rows
                    if r.get("_kind") == "PID" and r.get("_loop") is not None})
    L.append("## 二、PID 回路分配")
    L.append("")
    if not loops:
        L.append("- 表里没有 PID 行。")
    else:
        pl = _claims.value("spec.sr24.pid_loops") if model == "SR24" else None
        L.append(f"- 用了 {len(loops)} 个回路："
                 + "、".join(f"回路 {x}" for x in loops))
        if pl is not None:
            L.append(f"- 官方上限：**{pl} 路**（`spec.sr24.pid_loops`）")
            if len(loops) > int(pl):
                L.append("- **超上限**，组态界面里分配不到")
        L.append("- 建议口径（`inferred`）：**回路号从 0 连续排，不要跳号**。"
                 "每个回路号对应一套参数与一块 SMB 区，跳号不会出错但会让"
                 "「第几个回路」在程序与组态界面对不上。")
    L.append("")

    # 三、HSC
    hsc = [r for r in rows if r.get("_kind") == "HSC"]
    L.append("## 三、高速计数器通道与引脚")
    L.append("")
    if not hsc:
        L.append("- 表里没有 HSC 行。")
    else:
        L.append("| 名称 | 通道 | 引脚 |")
        L.append("|---|---|---|")
        for r in hsc:
            ch = r.get("_ch")
            L.append(f"| {r['_name']} | "
                     f"{'HSC' + str(int(ch)) if ch is not None else '未填'} | "
                     f"{_s(r.get('pin')) or '未填'} |")
        L.append("")
        L.append("- 引脚是**独占**的：同一个输入点只能给一路 HSC 用。"
                 "先画引脚分配再选通道，反过来必撞。")
        L.append("- HSC6/HSC7 与本地编码器轴共享 2 个额度"
                 "（`motion.enc_axes`），占了 HSC6/7 就少一个编码器轴。")
        L.append("- 模式与滤波归 `hsc_check.py`，这一页只排通道。")
    L.append("")

    # 四、PTO
    pto = [r for r in rows if r.get("_axis") == "PTO"]
    L.append("## 四、PTO 轴与占用的输出点")
    L.append("")
    if not pto:
        L.append("- 表里没有 PTO 轴。")
    else:
        L.append("| 轴 | 占用 Q |")
        L.append("|---|---|")
        for r in pto:
            L.append(f"| {r['_name']} | {_s(r.get('q')) or '未填'} |")
        L.append("")
        L.append("- PTO 占用的 Q 点被硬件强制驱动，程序里再写这个点不起作用。")
        if model == "SR24":
            L.append("- **SR24 的板载输出是继电器，PTO 轴为 0**"
                     "（`spec.sr24.pto_axes`，`inferred`）——这张表里的 PTO 轴"
                     "在 SR24 上配不出来。")
    L.append("")

    # 五、通信口
    ports: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("_kind") == "通信口":
            ports.setdefault(_s(r.get("port")) or "未填", []).append(r)
    L.append("## 五、通信端口与要调的库")
    L.append("")
    if not ports:
        L.append("- 表里没有通信口行。")
    else:
        L.append("| 端口 | 角色 | 要调的库 |")
        L.append("|---|---|---|")
        for p in sorted(ports):
            roles = sorted({r.get("_role") or "未填" for r in ports[p]})
            lib = "；".join(_lib_for(x) for x in roles)
            L.append(f"| {p} | {'、'.join(roles)} | {lib} |")
        L.append("")
        L.append("- 一个端口在同一时刻只有一种角色；主站库与从站库是两套库、"
                 "两段 V 区。")
        L.append("- 多从站必须轮询，同一时刻只能有一条 `MBUS_MSG` 使能。")
    L.append("")
    L.append("## 边界")
    L.append("")
    for b in BOUNDARY:
        L.append(f"- {b}")
    return "\n".join(L), 0


def _lib_for(role: str) -> str:
    return {"主站": "`MBUS_CTRL` / `MBUS_MSG`",
            "从站": "`MBUS_INIT` / `MBUS_SLAVE`",
            "自由口": "`XMT` / `RCV`"}.get(role, "待确认")


def run_sysblock(path: Path, out: Path | None) -> int:
    text, rc = gen_sysblock(path)
    if rc == 3:
        print(text)
        return 3
    if out is not None:
        out.write_text(text, encoding="utf-8", newline="\n")
        print(f"已写入 {out}（{len(text.splitlines())} 行）")
    else:
        print(text)
    return rc


# ---------------------------------------------------------------- map
def _map_text() -> str:
    L: list[str] = []
    L.append("三个交付物生成器（io / bom / sysblock）")
    L.append("=" * 46)
    L.append("")
    L.append("一句话定位：")
    L.append("  资源够只是及格线，能落地成表才是交付线。")
    L.append("  这一层把「抄表」变成「生成 + 校验」。")
    L.append("")
    L.append("三个子命令各出什么")
    L.append("")
    for cmd, src, dst, use in (
        ("io", "点表 CSV（名称 / 地址 / 注释 / 表名 / 数据类型 / 保持）",
         "符号表 CSV", "symbol_import.py plan / apply"),
        ("bom", "配置表 CSV（与 constraint_check.py 同一份）", "采购清单 CSV",
         "采购、装配、power_budget.py calc"),
        ("sysblock", "配置表 CSV（同一份）", "系统块建议值 Markdown",
         "组态时照着填"),
    ):
        L.append(f"  {cmd}")
        L.append(f"      输入：{src}")
        L.append(f"      输出：{dst}（{use}）")
    L.append("")
    L.append("io 的输出列（前六列就是 symbol_import 的导入契约）")
    L.append("")
    L.append("  表名,名称,地址,数据类型,注释,保持,模块,点位类型")
    L.append("  前六列给软件；后两列给人看，--no-meta 去掉")
    L.append("  「保持」三态：是 / 否 / 空（空 = 这行没提，沿用原值，不能写成「否」）")
    L.append("")
    L.append("io 只拒这五类，每条点名行号")
    L.append("")
    for line in ("地址里有全角字符（软件只认半角）",
                 "地址或名称为空",
                 "名称重名（大小写不敏感）",
                 "地址重复",
                 "分区认不出（可用 " + "/".join(KNOWN_AREAS) + "）"):
        L.append(f"  · {line}")
    L.append("")
    L.append("三处不编")
    L.append("")
    L.append("  1. 符号名的长度与字符集——没取到官方页面，只查空、空格、重名；")
    L.append("  2. 地址类型能不能写进工程——归 symbol_import.py 判；")
    L.append("  3. sysblock 的「建议」——保持区别给满、PID 回路号连续排，都标 inferred。")
    L.append("")
    L.append("数字从哪来")
    L.append("")
    L.append("  型号与订货号  catalog_g2_v32/v33.json")
    L.append("  保持区与 PID  spec.sr24.retain_area_kb / spec.sr24.pid_loops")
    L.append("  功耗          power_budget.module_load()（G2 只认 _V33 后缀）")
    L.append("")
    L.append("退出码：0 生成成功且没有要拦的行 / 1 有行被拒或型号认不出 /")
    L.append("        3 输入错 / 4 内部错误。本工具不用 2——它不产出判不了。")
    L.append("")
    L.append("边界：")
    for b in BOUNDARY:
        L.append(f"  · {b}")
    return "\n".join(L)


# ---------------------------------------------------------------- demo
def _demo_io() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(IO_COLS)
    for r in (
        ("符号表", "StartBtn", "I0.0", "BOOL", "启动按钮", "", "CPU", "DI"),
        ("符号表", "StopBtn", "I0.1", "BOOL", "停止按钮", "", "CPU", "DI"),
        ("符号表", "LampRun", "Q0.0", "BOOL", "运行指示灯", "否", "CPU", "DO"),
        ("符号表", "PartCount", "VW100", "INT", "产量计数", "是", "", "V"),
        ("符号表", "SpeedSet", "VD104", "REAL", "速度给定", "是", "", "V"),
        ("符号表", "StartBtn", "I0.2", "BOOL", "重名的行", "", "CPU", "DI"),
        ("符号表", "全角地址", "Ｉ0.3", "BOOL", "地址里有全角", "", "CPU", "DI"),
        ("符号表", "", "I0.4", "BOOL", "名称为空", "", "CPU", "DI"),
    ):
        w.writerow(r)
    return buf.getvalue()


DEMO_CFG = [
    {"kind": "CPU", "name": "CPU1", "fw": "V3.3", "model": "SR24",
     "retain_kb": "20"},
    {"kind": "模块", "name": "EM1", "model": "DE08"},
    {"kind": "模块", "name": "EM2", "model": "DE08"},
    {"kind": "模块", "name": "EM3", "model": "DR08"},
    {"kind": "模块", "name": "SB1", "model": "AE01"},
    {"kind": "轴", "name": "X轴", "axis": "PTO", "q": "Q0.0,Q0.1", "use": "PTO"},
    {"kind": "轴", "name": "E1", "axis": "编码器"},
    {"kind": "HSC", "name": "HSC0", "ch": "0", "pin": "I0.0,I0.1"},
    {"kind": "PID", "name": "回路0", "loop": "0"},
    {"kind": "PID", "name": "回路1", "loop": "1"},
    {"kind": "通信口", "name": "端口0", "port": "0", "role": "主站",
     "slaves": "4", "conc": "1"},
]


def _demo_cfg_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([_cc.COL_ALIAS[k][1] for k in _cc.DEMO_COLS])
    for r in DEMO_CFG:
        w.writerow([r.get(k, "") for k in _cc.DEMO_COLS])
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="把配置表变成能交出去的三个产物（点表 / BOM / 系统块建议值）")
    sub = ap.add_subparsers(dest="sub", required=True)

    sub.add_parser("map", help="三个子命令各出什么、五类拒绝、三处不编、数字从哪来")

    p_io = sub.add_parser("io", help="点表 → 符号表 CSV（可直接喂 symbol_import）")
    p_io.add_argument("csv", help="点表 CSV 路径")
    p_io.add_argument("--out", help="输出 CSV 路径（不给就打屏）")
    p_io.add_argument("--no-meta", action="store_true",
                      help="去掉「模块 / 点位类型」两列，只出导入用的六列")

    p_bom = sub.add_parser("bom", help="配置表 → 采购清单 CSV")
    p_bom.add_argument("csv", help="配置表 CSV 路径（与 constraint_check 同一份）")
    p_bom.add_argument("--out", help="输出 CSV 路径（不给就打屏）")

    p_sys = sub.add_parser("sysblock", help="配置表 → 系统块建议值 Markdown")
    p_sys.add_argument("csv", help="配置表 CSV 路径（与 constraint_check 同一份）")
    p_sys.add_argument("--out", help="输出 .md 路径（不给就打屏）")

    p_demo = sub.add_parser("demo", help="输出样本表")
    p_demo.add_argument("what", choices=("io", "bom", "sysblock"),
                        help="io = 点表；bom / sysblock = 配置表")

    a = ap.parse_args(argv)

    if a.sub == "map":
        print(_map_text())
        return 0
    if a.sub == "demo":
        sys.stdout.write(_demo_io() if a.what == "io" else _demo_cfg_csv())
        return 0

    path = Path(a.csv)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 3
    out = Path(a.out) if getattr(a, "out", None) else None

    if a.sub == "io":
        return run_io(path, out, not a.no_meta)
    if a.sub == "bom":
        return run_bom(path, out)
    return run_sysblock(path, out)


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2；本工具不用 2，输入错一律 3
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
