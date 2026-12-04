#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""project_diff.py — 两个工程离线对比（零引擎、零软件）。

为什么做这个：本资料库的教学法是"四版迭代"（底座 → 调试板 → 貌似完成版 → 完成版），
同一题目往往有 2～4 个工程并存（`2s循环闪烁` / `2s循环闪烁2` / `2s循环闪烁3`、
`7个灯` / `7个灯2`、`定时器训练1/2/3`…）。要回答"这版比上版多了什么"，
现在只能两个工程轮流打开软件看——而**结构差异完全能离线算**：

  · 块清单：这版是不是拆了子程序
  · 块体尺寸：**哪个块被改过**（V2 用块跨度、V3 用 `.poubin` 未压缩长度当代理）
  · 符号表：多了哪些变量、地址/类型/注释改了什么
  · 地址占用：V 区/M 区多占了哪些地址

边界（必须先说清）：
  · **只比结构，不比梯级逻辑**。程序段内容在 V2 网络记录 / V3 `.poubin` 里都还没逆向完。
  · 尺寸只是代理：**尺寸变了内容一定变了；尺寸没变不代表内容没变**（改得跟原长度一样时看不出来）。
  · 结构无差异时会再比 md5：文件确实不同就明说"差异在未解析区段"，不让用户误以为两版一样。
  · 系统符号表默认排除（每份工程都带一份内置副本，比它没有意义）。
  · 跨格式（V2 ↔ V3）对比时**不比数据类型**：V2 只有 BOOL/WORD/DWORD 这种尺寸名，
    V3 是 IEC 类型名（Bool/Real/Int），强行比会满屏假"变更"。

用法：
  python project_diff.py <工程A> <工程B>
  python project_diff.py A.smart B.smart --json
  python project_diff.py A.smart B.smart --only symbols
  python project_diff.py A.smart B.smart --table "表格 1"

退出码：0 无差异；1 有差异；2 无法比较（一侧工程解析不了，判不了）；3 输入错（文件不存在、读失败）。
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
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project_inventory as pinv  # noqa: E402
import symbol_audit as sa  # noqa: E402

AREA_ORDER = ["I", "Q", "AI", "AQ", "V", "M", "SM", "S", "T", "C", "HC", "AC"]


def _area(addr: str) -> str:
    """地址 → 区域前缀；不是合法地址返回空串（常量、无效地址都落这里）。"""
    m = sa.ADDR_RE.match((addr or "").upper().strip())
    return m.group(1) if m else ""


def _norm(addr: str) -> str:
    return (addr or "").upper().strip()


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _key(sym: dict) -> tuple[str, str]:
    return sym.get("table", ""), sym.get("name", "")


def _syms(p: dict, include_system: bool, table: str | None) -> list[dict]:
    out = []
    for s in p["symbols"]:
        if not s.get("name"):
            continue
        if not include_system and s.get("table", "") in sa.SYSTEM_TABLES:
            continue
        if table and s.get("table", "") != table:
            continue
        out.append(s)
    return out


def compare(a: Path, b: Path, include_system: bool = False,
            table: str | None = None) -> dict:
    """两个工程 → 差异字典。读取失败直接抛异常（由 main 转成退出码）。"""
    pa = pinv.profile(a)
    pb = pinv.profile(b)
    cross = pa["format"] != pb["format"]

    # ---------- 文件级指纹（用来兜住"结构没差但文件确实不同"的情况）----------
    md5_a, md5_b = _md5(a), _md5(b)
    files = {"a_size": a.stat().st_size, "b_size": b.stat().st_size,
             "a_md5": md5_a, "b_md5": md5_b, "identical": md5_a == md5_b}

    # ---------- 块清单 ----------
    ba, bb = set(pa["blocks"]), set(pb["blocks"])
    blocks = {
        "only_a": sorted(ba - bb),
        "only_b": sorted(bb - ba),
        "common": sorted(ba & bb),
    }

    # ---------- 符号表 ----------
    sa_rows, sb_rows = _syms(pa, include_system, table), _syms(pb, include_system, table)
    ma = {_key(s): s for s in sa_rows}
    mb = {_key(s): s for s in sb_rows}
    added = [mb[k] for k in mb.keys() - ma.keys()]
    removed = [ma[k] for k in ma.keys() - mb.keys()]

    changed: list[dict] = []
    fields = ("addr", "comment") if cross else ("addr", "type", "comment")
    for k in ma.keys() & mb.keys():
        for f in fields:
            old, new = ma[k].get(f, ""), mb[k].get(f, "")
            if (old or "") != (new or ""):
                changed.append({"table": k[0], "name": k[1], "field": f,
                                "old": old, "new": new})
    changed.sort(key=lambda d: (d["table"], d["name"], d["field"]))
    added.sort(key=lambda s: (_key(s)))
    removed.sort(key=lambda s: (_key(s)))

    # ---------- 地址占用（按地址串，排除常量/无效）----------
    def addr_map(rows: list[dict]) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for s in rows:
            area = _area(s.get("addr", ""))
            if not area:
                continue
            out.setdefault(area, {})[_norm(s["addr"])] = s["name"]
        return out

    aa, ab = addr_map(sa_rows), addr_map(sb_rows)
    only_a: dict[str, list[str]] = {}
    only_b: dict[str, list[str]] = {}
    for area in set(aa) | set(ab):
        xa, xb = aa.get(area, {}), ab.get(area, {})
        if xa.keys() - xb.keys():
            only_a[area] = sorted(xa.keys() - xb.keys())
        if xb.keys() - xa.keys():
            only_b[area] = sorted(xb.keys() - xa.keys())
    order = {a: i for i, a in enumerate(AREA_ORDER)}
    only_a = {k: only_a[k] for k in sorted(only_a, key=lambda x: order.get(x, 99))}
    only_b = {k: only_b[k] for k in sorted(only_b, key=lambda x: order.get(x, 99))}

    # ---------- 块体尺寸（V2 用块跨度，V3 用 .poubin 未压缩长度）----------
    sa_span, sb_span = pa.get("block_spans") or {}, pb.get("block_spans") or {}
    span_changed = []
    span_unknown = 0
    for name in sorted(sa_span.keys() & sb_span.keys()):
        x, y = sa_span[name], sb_span[name]
        if x is None or y is None:
            span_unknown += 1
            continue
        if x != y:
            span_changed.append({"name": name, "a": x, "b": y, "delta": y - x})
    spans = {"changed": span_changed, "unknown": span_unknown,
             "compared": len(sa_span.keys() & sb_span.keys()) - span_unknown}

    count = (len(blocks["only_a"]) + len(blocks["only_b"]) + len(added) + len(removed)
             + len(changed) + len(span_changed)
             + sum(len(v) for v in only_a.values())
             + sum(len(v) for v in only_b.values()))

    return {
        "a": {"path": str(a), "name": a.name, "format": pa["format"],
              "version": pa["version"], "cpu": pa["cpu"], "firmware": pa["firmware"],
              "blocks": len(pa["blocks"]), "symbols": len(sa_rows)},
        "b": {"path": str(b), "name": b.name, "format": pb["format"],
              "version": pb["version"], "cpu": pb["cpu"], "firmware": pb["firmware"],
              "blocks": len(pb["blocks"]), "symbols": len(sb_rows)},
        "cross_format": cross,
        "files": files,
        "blocks": blocks,
        "spans": spans,
        "symbols": {"added": added, "removed": removed, "changed": changed},
        "addr": {"only_a": only_a, "only_b": only_b},
        "diff_count": count,
    }


def _sym_line(s: dict) -> str:
    bits = [s.get("addr", "") or "(无地址)"]
    if s.get("type"):
        bits.append(s["type"])
    if s.get("comment"):
        bits.append(s["comment"])
    return f"{s.get('name','')}（{'，'.join(bits)}）"


FIELD_NAME = {"addr": "地址", "type": "类型", "comment": "注释"}


def render_text(d: dict) -> str:
    a, b = d["a"], d["b"]
    f = d["files"]
    lines = [
        f"对比：{a['name']}  ←→  {b['name']}",
        f"  A  {a['format']} {a['version']}  {a['cpu'] or '-'}  {a['firmware'] or '-'}"
        f"  块 {a['blocks']} / 用户变量 {a['symbols']} / {f['a_size']} B",
        f"  B  {b['format']} {b['version']}  {b['cpu'] or '-'}  {b['firmware'] or '-'}"
        f"  块 {b['blocks']} / 用户变量 {b['symbols']} / {f['b_size']} B",
    ]
    if f["identical"]:
        lines.append("  两个文件字节完全相同（md5 一致）。")
    if d["cross_format"]:
        lines.append("  注意：跨格式对比，数据类型命名体系不同（V2 是尺寸名、V3 是 IEC 类型名），"
                     "本次不比类型。")
    for label, key in (("CPU 型号", "cpu"), ("CPU 固件", "firmware"), ("版本串", "version")):
        if (a[key] or "") != (b[key] or ""):
            lines.append(f"  {label} 变了：{a[key] or '—'} → {b[key] or '—'}")

    lines.append("")
    lines.append("块清单")
    if d["blocks"]["only_a"]:
        lines.append("  只在 A：" + ", ".join(d["blocks"]["only_a"]))
    if d["blocks"]["only_b"]:
        lines.append("  只在 B：" + ", ".join(d["blocks"]["only_b"]))
    if not d["blocks"]["only_a"] and not d["blocks"]["only_b"]:
        lines.append("  无差异（块名与数量一致）")
    lines.append("  共有：" + (", ".join(d["blocks"]["common"]) or "—"))

    lines.append("")
    lines.append("块体尺寸（V2=块跨度，V3=.poubin 未压缩长度，字节）")
    sp = d["spans"]
    if sp["changed"]:
        for c in sp["changed"]:
            lines.append(f"  ★ {c['name']}：{c['a']} → {c['b']}（{c['delta']:+d}）")
        if sp["compared"] - len(sp["changed"]) > 0:
            lines.append(f"  其余 {sp['compared'] - len(sp['changed'])} 个块尺寸未变")
    else:
        lines.append(f"  无差异（可比 {sp['compared']} 个块）")
    if sp["unknown"]:
        lines.append(f"  {sp['unknown']} 个块尺寸不可比（解析不到上界）")
    lines.append("  说明：尺寸只是代理，尺寸变了内容一定变了；尺寸没变不代表内容没变。")

    lines.append("")
    lines.append("符号表（系统符号表已排除）")
    sym = d["symbols"]
    if not (sym["added"] or sym["removed"] or sym["changed"]):
        lines.append("  无差异")
    for s in sym["added"]:
        lines.append(f"  + [{s.get('table','')}] {_sym_line(s)}")
    for s in sym["removed"]:
        lines.append(f"  - [{s.get('table','')}] {_sym_line(s)}")
    for c in sym["changed"]:
        lines.append(f"  ~ [{c['table']}] {c['name']}  {FIELD_NAME[c['field']]}："
                     f"{c['old'] or '（空）'} → {c['new'] or '（空）'}")

    lines.append("")
    lines.append("地址占用（按地址串）")
    if not (d["addr"]["only_a"] or d["addr"]["only_b"]):
        lines.append("  无差异")
    for area, addrs in d["addr"]["only_a"].items():
        lines.append(f"  只在 A 的 {area} 区：" + ", ".join(addrs))
    for area, addrs in d["addr"]["only_b"].items():
        lines.append(f"  只在 B 的 {area} 区：" + ", ".join(addrs))

    lines.append("")
    lines.append(f"合计 {d['diff_count']} 处结构差异"
                 + ("（无差异）" if d["diff_count"] == 0 else ""))
    if d["diff_count"] == 0 and not f["identical"]:
        lines.append(f"但两个文件并不相同（{f['a_size']} B vs {f['b_size']} B，md5 不同）："
                     "差异落在本工具不解析的区段（块内网络记录、系统块、时间戳等），"
                     "要定位必须开软件逐块对比。")
    elif d["diff_count"] == 0:
        lines.append("两个文件字节完全相同，没有任何改动。")
    else:
        lines.append("注意：只比结构与尺寸。梯级改得跟原尺寸一样长时，这里也可能看不出差异。")
    return "\n".join(lines)


def render_markdown(d: dict) -> str:
    a, b = d["a"], d["b"]
    f = d["files"]
    lines = [f"### {a['name']} → {b['name']}", "",
             "| 项 | A | B |", "|---|---|---|",
             f"| 格式 | {a['format']} {a['version']} | {b['format']} {b['version']} |",
             f"| CPU | {a['cpu'] or '—'} / {a['firmware'] or '—'} | "
             f"{b['cpu'] or '—'} / {b['firmware'] or '—'} |",
             f"| 块数 | {a['blocks']} | {b['blocks']} |",
             f"| 用户变量 | {a['symbols']} | {b['symbols']} |",
             f"| 文件大小 | {f['a_size']} B | {f['b_size']} B |", ""]
    if d["blocks"]["only_a"] or d["blocks"]["only_b"]:
        lines.append(f"- 块只在 A：{', '.join(d['blocks']['only_a']) or '—'}")
        lines.append(f"- 块只在 B：{', '.join(d['blocks']['only_b']) or '—'}")
    if d["spans"]["changed"]:
        lines.append("- 块体尺寸变化：" + "、".join(
            f"`{c['name']}` {c['a']}→{c['b']}（{c['delta']:+d} B）" for c in d["spans"]["changed"]))
    sym = d["symbols"]
    if sym["added"]:
        lines.append(f"- 新增变量 {len(sym['added'])}：" + "、".join(s["name"] for s in sym["added"]))
    if sym["removed"]:
        lines.append(f"- 删除变量 {len(sym['removed'])}：" + "、".join(s["name"] for s in sym["removed"]))
    for c in sym["changed"]:
        lines.append(f"- 变更 `{c['name']}` {FIELD_NAME[c['field']]}："
                     f"{c['old'] or '（空）'} → {c['new'] or '（空）'}")
    for area, addrs in d["addr"]["only_b"].items():
        lines.append(f"- 新增 {area} 区地址：" + ", ".join(addrs))
    lines.append("")
    lines.append(f"合计 **{d['diff_count']}** 处结构差异。")
    if d["diff_count"] == 0 and not f["identical"]:
        lines.append(f"两文件字节不同（{f['a_size']} B vs {f['b_size']} B），"
                     "差异在未解析区段，需开软件逐块对比。")
    elif f["identical"]:
        lines.append("两文件字节完全相同。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="两个 .smart/.smartV3 工程离线对比（零引擎）")
    ap.add_argument("a", type=Path, help="工程 A（通常是旧版）")
    ap.add_argument("b", type=Path, help="工程 B（通常是新版）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--markdown", action="store_true", help="输出 Markdown")
    ap.add_argument("--include-system", action="store_true", help="把系统符号表也算进来")
    ap.add_argument("--table", help="只比某一张符号表（按表名精确匹配）")
    args = ap.parse_args(argv)

    for p in (args.a, args.b):
        if not p.is_file():
            print(f"文件不存在：{p}", file=sys.stderr)
            return 3

    try:
        d = compare(args.a, args.b, args.include_system, args.table)
    except SystemExit:
        # v3_unpack 用 SystemExit 报错（2=不是 V3 / 4=口令或解密失败）；
        # 这里留 2：文件读得进、内容解析不了，是「判不了」，不是「你给错了」
        print("读取失败：其中一个工程无法离线解析（口令保护或格式不符），见上方提示。",
              file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"读取失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    elif args.markdown:
        print(render_markdown(d))
    else:
        print(render_text(d))
    return 0 if d["diff_count"] == 0 else 1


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
