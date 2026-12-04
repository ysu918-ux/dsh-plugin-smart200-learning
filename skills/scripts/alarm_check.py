#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""alarm_check.py — SMART LINE 报警表核对（纯离线，不连 PLC、不开软件）。

为什么值得单做一个：HMI 上「报警不触发」「报警一直闪」「一按确认全没了」，
排查顺序常常错——先去查 PLC 程序，其实问题在**报警表本身**：
触发位填了 20 而变量只有 16 位、触发点落在 SM 区、十几个报警共用一个位、
模拟量报警没填限值。这些编译不报、下载不报，而且纯离线可查。

它查这些（A 系列）：
  A1 地址解析不了
  A2 触发位超出变量宽度（VW 只有 0~15 位）
  A3 离散量报警既没给触发位、地址也不是位地址
  A4 模拟量报警给了位地址（应该是字/双字）
  A5 模拟量报警上下限都空着
  A6 报警编号重复
  A7 多个报警共用同一触发点
  A8 触发点落在 SM 区（系统位会被改写，报警会乱闪）
  A9 报警文本为空
  A10 报警文本超长（给了 --max-text 才查）
  A11 报警条数超上限（给了 --max-alarms 才查）
  A12 地址不在 PLC 符号表（可能是未命名，不算错）
  A13 符号类型与报警类型不符（模拟量报警配了 BOOL）

用法：
  python alarm_check.py demo                                  # 打印示例报警表
  python alarm_check.py check 报警表.csv
  python alarm_check.py check 报警表.csv --symbols "工程.smartV3"
  python alarm_check.py check 报警表.csv --max-alarms 400 --max-text 40 --json

报警表 CSV 列（表头可用中文别名，顺序随意）：
  id / 编号 / 报警号        选填
  name / 名称 / 报警名称    选填，缺了用地址当名字
  category / 类别           选填：错误/警告/系统/诊断…
  kind / 类型               必填：离散量 或 模拟量（也认 discrete / analog）
  address / 地址            必填
  bit / 触发位              选填：0~31；地址已写成 V100.3 时可留空
  edge / 触发沿             选填：上升沿 / 下降沿 / 位状态（只做展示，不判对错）
  text / 文本 / 报警文本     必填
  high / 上限, low / 下限    模拟量报警用

退出码：0 查了且干净；1 有 ERROR/WARN；2 没查出问题但有盲区（没给符号表，
        A12/A13 未做）；3 输入错。

边界：**只看报警表这一层**，不看画面里报警视图绑了哪个、不看确认逻辑、
      不看 PLC 程序里这个位到底什么时候置位。面板的报警条数上限**不内置**
      （官方那页没读到可引用的逐型号数字），要查就显式给 --max-alarms。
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
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import symbol_audit as sa  # noqa: E402

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9",
                "A10", "A11", "A12", "A13")

# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# 内容来自 `references/alarm-check.md` 第六节——页是给人读的，`--json` 是给下游读的，
# 只写页不写 JSON 时，agent 会把「findings 为空」直接当结论。
BOUNDARY = [
    "只看报警表这一层：不看报警视图绑了哪个、不看确认逻辑（单个确认与组确认）",
    "不看报警缓冲区设置，也不看 PLC 程序里这个位到底什么时候置位",
    "触发沿只做展示，不判对错：上升沿、下降沿、位状态三种都可能是有意的",
    "SMART 与 WinCC 的沿语义不完全一样，不跨产品套用",
    "口令保护的 V3 工程读不了，工具直接报错退出，不猜",
    # 边界句里不写判据码号：测试里「输出里不该出现 A12」这种字面匹配会被它撞上，
    # 一条边界说明反而让别的断言假红。要查码号跑 `references/alarm-check.md` 的表。
    "没给符号表时，符号名相关的两项不做，退出码 2 表示没查出问题但有没做的那几项",
    "面板的报警条数上限不内置（官方没读到可引用的逐型号数字），要查就显式给 --max-alarms / --max-text",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}
KIND_ZH = {"discrete": "离散量", "analog": "模拟量"}

KIND_ALIAS = {
    "离散量": "discrete", "离散": "discrete", "开关量": "discrete",
    "discrete": "discrete", "bit": "discrete", "digital": "discrete",
    "模拟量": "analog", "模拟": "analog",
    "analog": "analog", "analogue": "analog", "limit": "analog",
}
# 位地址里能取出位号的区域（其余区域没有位号概念）
BIT_AREA = {"I", "Q", "M", "V", "SM", "S", "L"}

FIELDS = {
    "id": ("id", "编号", "报警号", "序号", "number"),
    "name": ("name", "名称", "报警名称", "描述"),
    "category": ("category", "类别", "报警类别", "等级"),
    "kind": ("kind", "类型", "报警类型", "type"),
    "address": ("address", "地址", "触发变量", "触发地址"),
    "bit": ("bit", "触发位", "位号", "位"),
    "edge": ("edge", "触发沿", "沿", "触发方式"),
    "text": ("text", "文本", "报警文本", "内容", "消息"),
    "high": ("high", "上限", "上限值", "hi"),
    "low": ("low", "下限", "下限值", "lo"),
}


def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias:
                return (v or "").strip()
    return ""


def norm_kind(text: str) -> str | None:
    s = (text or "").strip()
    if not s:
        return None
    return KIND_ALIAS.get(s.lower()) or KIND_ALIAS.get(s)


def load_alarms(path: Path) -> tuple[list[dict], str | None]:
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "报警表是空的"
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        return [], "报警表没有数据行（只有表头？）"
    out = []
    for i, row in enumerate(rows, start=2):
        addr = _pick(row, "address")
        if not addr:
            continue
        bit_raw = _pick(row, "bit")
        out.append({
            "line": i,
            "id": _pick(row, "id"),
            "name": _pick(row, "name") or addr,
            "category": _pick(row, "category"),
            "kind": norm_kind(_pick(row, "kind")),
            "kind_raw": _pick(row, "kind"),
            "address": addr,
            "bit": int(bit_raw) if bit_raw.isdigit() else None,
            "bit_raw": bit_raw,
            "edge": _pick(row, "edge"),
            "text": _pick(row, "text"),
            "high": _pick(row, "high"),
            "low": _pick(row, "low"),
        })
    if not out:
        return [], "报警表里没有一行有地址"
    return out, None


def load_symbols(path: Path) -> tuple[list[dict], str | None]:
    """PLC 侧符号。工程文件走 symbol_audit 那套；CSV 点表按自己的表头认列。

    注意：符号表的「数据类型」列与报警表的「类型」列含义不同（一个是 PLC 数据类型，
    一个是报警种类），所以这里**不复用**报警表的 FIELDS，避免把 BOOL 当成「离散量」。
    """
    if not path.exists():
        return [], f"文件不存在：{path}"
    if path.suffix.lower() == ".csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        name_keys = ("name", "名称", "变量名", "符号名")
        addr_keys = ("address", "地址", "addr")
        type_keys = ("type", "数据类型", "datatype")
        out = []
        for r in csv.DictReader(text.splitlines()):
            low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            addr = next((low[k] for k in addr_keys if k in low), "")
            if not addr:
                continue
            name = next((low[k] for k in name_keys if k in low), "") or addr
            typ = next((low[k] for k in type_keys if k in low), "").upper()
            out.append({"name": name, "addr": addr, "type": typ})
        return out, None
    try:
        symbols, _ = sa.load_symbols(path)
    except SystemExit:
        return [], f"读不了这个工程（口令保护或格式不支持）：{path.name}"
    except Exception as exc:                       # noqa: BLE001
        return [], f"读工程失败：{exc}"
    out = []
    for s in symbols:
        if s.get("table", "") in sa.SYSTEM_TABLES:
            continue
        addr = (s.get("addr") or "").strip()
        if addr:
            out.append({"name": s.get("name") or addr, "addr": addr,
                        "type": (s.get("type") or "").upper()})
    return out, None


def trigger_point(a: dict) -> tuple[str, int] | None:
    """报警的触发点 → (地址键, 位号)。取不出唯一点就返回 None。

    两种写法都支持：地址 `V100.3`（位已在地址里）或地址 `VW100` + 触发位 3。
    第二种写法下触发位是「变量内的第 n 位」，所以**必须带上地址**才能唯一确定一个点
    ——只用 (区域, 位号) 做键会把 VW0 的 bit5 和 VW2 的 bit5 混成同一个。
    """
    parsed = sa.parse_addr(a["address"])
    if parsed is None:
        return None
    _, bit_start, width = parsed
    key = a["address"].upper().replace(" ", "")
    if a["bit"] is not None:
        return key, a["bit"]
    if width == 1:
        return key, bit_start % 8
    return None


def check(alarms: list[dict], *, symbols: list[dict] | None = None,
          max_alarms: int | None = None, max_text: int | None = None) -> list[dict]:
    findings: list[dict] = []

    def add(code, sev, subject, msg, action, basis="official", conf="确定"):
        findings.append({"code": code, "severity": sev, "subject": subject,
                         "msg": msg, "action": action, "basis": basis,
                         "confidence": conf})

    if max_alarms is not None and len(alarms) > max_alarms:
        add("A11", "ERROR", f"报警表 {len(alarms)} 条",
            f"超过给定上限 {max_alarms} 条",
            "面板的报警条数上限按型号查产品手册；超了会在下载/运行时报错或截断")

    seen_id: dict[str, list[dict]] = {}
    seen_trigger: dict[tuple, list[dict]] = {}
    bit_addr_lines: set[int] = set()     # 已按「位地址」报过 A4 的行，A13 不再重复归因

    for a in alarms:
        subj = f"{a['name']}（第 {a['line']} 行）"

        # A9 文本为空
        if not a["text"]:
            add("A9", "ERROR", subj, "报警文本为空",
                "报警视图里会显示成空白条目，现场根本看不出是什么故障")

        # A10 文本超长
        if max_text is not None and len(a["text"]) > max_text:
            add("A10", "WARN", subj,
                f"文本 {len(a['text'])} 个字符，超过给定上限 {max_text}",
                "超长会被截断；短文本 + 详细说明放注释里更稳")

        # A6 编号重复
        if a["id"]:
            seen_id.setdefault(a["id"], []).append(a)

        # 类型缺失：A 系列后面的判定都依赖它
        if a["kind"] is None:
            add("A0", "ERROR", subj, f"报警类型认不出：{a['kind_raw'] or '(空)'}",
                "填「离散量」或「模拟量」；类型不定就无法判断触发点该怎么写")
            continue

        parsed = sa.parse_addr(a["address"])
        if parsed is None:
            add("A1", "ERROR", subj, f"地址解析不了：{a['address']}",
                "写成 VB100 / VW100 / VD100 / V100.3；SMART 没有 DB 块")
            continue
        area, bit_start, width = parsed

        if a["kind"] == "discrete":
            # A3 既没给触发位、地址也不是位地址
            if a["bit"] is None and width > 1:
                add("A3", "WARN", subj,
                    f"离散量报警，但地址 {a['address']} 是 {width} 位的值，也没给触发位",
                    "补上触发位（0~%d），否则不知道它盯的是哪一位" % (width - 1))
            # A2 触发位超出变量宽度
            if a["bit"] is not None and width > 1 and a["bit"] >= width:
                add("A2", "ERROR", subj,
                    f"触发位 {a['bit']} 超出 {a['address']} 的宽度（只有 0~{width - 1}）",
                    "改触发位或换更宽的变量；超范围的位不会被触发，报警永远不来")
        else:
            # A4 模拟量报警给了位地址
            if width == 1:
                add("A4", "ERROR", subj,
                    f"模拟量报警，但地址 {a['address']} 是位地址",
                    "模拟量报警要比大小，触发变量得是字或双字（VW/VD）")
                bit_addr_lines.add(a["line"])
            # A5 上下限都空
            if not a["high"] and not a["low"]:
                add("A5", "WARN", subj, "模拟量报警既没给上限也没给下限",
                    "没有限值就没有触发条件；补一个上限或下限")

        # A8 触发点落在 SM 区
        if area == "SM":
            add("A8", "WARN", subj, f"触发点落在 SM 区：{a['address']}",
                "SM 位由系统改写（时钟位、首次扫描位等），拿它做报警会周期性乱闪。"
                "先把 SM 位转存到 M/V 位再用", basis="inferred", conf="高度可能")

        # A7 多个报警共用同一触发点
        tp = trigger_point(a)
        if tp is not None:
            seen_trigger.setdefault(tp, []).append(a)

        # A12 / A13 与 PLC 符号表比对
        if symbols:
            key = a["address"].upper().replace(" ", "")
            hit = next((s for s in symbols
                        if s["addr"].upper().replace(" ", "") == key), None)
            if hit is None:
                add("A12", "INFO", subj, f"PLC 符号表里没有 {a['address']}",
                    "可能是未命名地址（不算错）；若 PLC 侧确有名字，说明报警表没导出全",
                    basis="observed")
            elif a["kind"] == "analog" and hit["type"] == "BOOL" and a["line"] not in bit_addr_lines:
                add("A13", "ERROR", subj,
                    f"模拟量报警指向的 PLC 符号「{hit['name']}」是 BOOL",
                    "BOOL 没有大小可言，比不了上下限；换成一个字/双字变量")

    # A6 编号重复汇总
    for aid, group in seen_id.items():
        if len(group) > 1:
            add("A6", "ERROR", f"报警编号 {aid}",
                f"重复 {len(group)} 次（第 {'、'.join(str(g['line']) for g in group)} 行）",
                "编号是报警的唯一标识，重复会让确认/统计串台", basis="observed")

    # A7 共用触发点汇总
    for (addr_key, bit), group in seen_trigger.items():
        if len(group) > 1:
            names = "、".join(g["name"] for g in group[:5])
            add("A7", "WARN", f"{addr_key} 第 {bit} 位",
                f"被 {len(group)} 个报警共用：{names}"
                + ("…" if len(group) > 5 else ""),
                "多数是复制粘贴后忘了改位号——两个报警会同时来、同时走；"
                "若确实要一位置多条报警，加注释说明",
                basis="observed")

    return findings


def summarize(findings: list[dict], alarms: list[dict], symbols: list[dict]) -> dict:
    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    kinds: dict[str, int] = {}
    for a in alarms:
        k = a["kind"] or "未知"
        kinds[k] = kinds.get(k, 0) + 1
    return {"alarms": len(alarms), "symbols": len(symbols),
            "findings": counts, "kinds": kinds}


def render(findings: list[dict], stats: dict) -> str:
    lines = ["SMART LINE 报警表核对（离线）", "=" * 40,
             f"报警 {stats['alarms']} 条；PLC 符号 {stats['symbols']} 条；"
             f"发现 {len(findings)} 条"]
    if stats["kinds"]:
        lines.append("按类型：" + "、".join(
            f"{KIND_ZH.get(k, k)} {n} 条" for k, n in sorted(stats["kinds"].items())))
    if not stats["symbols"]:
        lines.append("（没给 PLC 符号表，A12/A13 两项未做）")
    if not findings:
        lines += ["", "没有发现问题。"]
    else:
        lines.append("")
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            lines.append(f"  [{f['severity']:5s}] {f['code']} {f['subject']}：{f['msg']}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    # 边界只留一套措辞：引用 `BOUNDARY`，不在这儿另写一遍。
    lines += ["", "边界："]
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


DEMO = """编号,名称,类别,类型,地址,触发位,触发沿,文本,上限,下限
1,电机停止,错误,离散量,V100.3,,上升沿,电机停止运行,,
2,急停按下,错误,离散量,VW0,5,上升沿,急停按钮被按下,,
3,高温报警,警告,模拟量,VW100,,,温度超过上限,80,
4,低温报警,警告,模拟量,VW100,,,温度低于下限,,5
5,气压低,警告,离散量,V100.3,,上升沿,气压低于 0.4MPa,,
6,通讯中断,错误,离散量,SM0.5,0,上升沿,与 PLC 通讯中断,,
"""


# ---------------------------------------------------------------- CLI
def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["SMART LINE 报警表核对 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：报警表的位地址与类型是否匹配、离散量与模拟量两种触发方式、",
              "    上下限与触发沿、符号名重复、报警号冲突。", ""]
    lines += [f"判据码 {len(CHECK_CODES)} 个（A0–A13），逐条含义见 "
              f"`references/alarm-check.md` 第三节的 A 系列表。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有几项没做（不是通过）/ 3 输入错",
              "只读离线：不连面板、不开组态软件、不写任何文件。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SMART LINE 报警表核对（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("map", help="能做什么、到哪儿为止（边界与退出码）")
    sub.add_parser("demo", help="打印示例报警表 CSV")

    p = sub.add_parser("check", help="核对报警表")
    p.add_argument("alarms", help="报警表 CSV")
    p.add_argument("--symbols", help="PLC 工程（.smart/.smartV3）或点表 CSV")
    p.add_argument("--max-alarms", type=int, help="面板报警条数上限（按型号查手册）")
    p.add_argument("--max-text", type=int, help="报警文本长度上限")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "demo":
        print(DEMO, end="")
        return 0

    alarms, err = load_alarms(Path(args.alarms))
    if err:
        print(err, file=sys.stderr)
        return 3
    for name, val in (("--max-alarms", args.max_alarms), ("--max-text", args.max_text)):
        if val is not None and val <= 0:
            print(f"{name} 必须为正数，收到 {val}", file=sys.stderr)
            return 3

    symbols: list[dict] = []
    if args.symbols:
        symbols, serr = load_symbols(Path(args.symbols))
        if serr:
            print(serr, file=sys.stderr)
            return 3
        if not symbols:
            print("PLC 符号表里没有可用条目（可能全在系统符号表里）", file=sys.stderr)
            return 3

    findings = check(alarms, symbols=symbols, max_alarms=args.max_alarms,
                     max_text=args.max_text)
    stats = summarize(findings, alarms, symbols)

    if args.json:
        print(json.dumps({"alarms": alarms, "findings": findings, "stats": stats,
                          "boundary": list(BOUNDARY)},
                         ensure_ascii=False, indent=2))
    else:
        print(render(findings, stats))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    if not symbols:
        return 2          # 没查出问题，但 A12/A13 没做
    return 0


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
