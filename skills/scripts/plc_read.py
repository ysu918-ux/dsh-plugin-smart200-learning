#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plc_read —— S7-200 SMART 只读客户端（结构上没有任何写入路径）。

为什么单独做这个
----------------
`online_diag.py` 只回答"能不能连"，连通之后要读值。包内此前的在线读取要么走
外部 MCP、要么让用户自己写 snap7 脚本，两条路都要求用户懂协议参数
（连接类型、rack/slot、V 区是 DB1、字/双字的字节序）。

本模块把这三件事包起来，并且**只做读**：

  * 没有 `write` / `force` / `stop` / `start` / `download` 任何入口，
    不是"默认不写"，是**代码里不存在**。要写请自己另写脚本并承担后果。
  * 命令执行前先做一次连通性自检（复用 `online_diag`），不通就直接报根因，
    不硬试、不刷日志。
  * **输入全在联网前验完**：地址写法、CSV 是否可读、有没有可读点、分块是否超限，
    这四件事都是纯计算。任何一件不成立就退出码 2，**不碰 PLC**。
  * 输出分 `ok` / `partial` / `failed` 三态，`--json` 里**同时保留**成功值、
    失败明细（含出错的分块）和被跳过的行——只给成功值等于把证据丢掉。
  * 值的解释**不替用户猜**：`VW100` 同时给 INT 和 WORD 两种读法，`VD200`
    同时给 DINT / DWORD / REAL —— 符号表里写的是哪种类型，由人对照。

依赖：`python-snap7`（缺件退出码 3）。协议层交给 snap7，本模块只做地址解析、
分块规划与取值解释——这三层都能离线测，见 `tests/test_plc_read.py`。

退出码：0 全部读回；1 部分或全部失败（读到了但值不全）；3 输入错（地址写法、CSV、
        没有可读点、分块超限、缺 snap7）；4 工具自身出错。本工具从不用 2。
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
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

VERSION = "0.2.0"

# S7 区域码（与 snap7.Area 对齐；这里写字面量是为了让解析层不依赖 snap7，可离线测）
AREA_PE = 0x81      # I 区
AREA_PA = 0x82      # Q 区
AREA_MK = 0x83      # M 区
AREA_DB = 0x84      # V 区在 SMART 上就是 DB1
AREA_CT = 0x1C
AREA_TM = 0x1D

AREA_NAMES = {AREA_PE: "I", AREA_PA: "Q", AREA_MK: "M", AREA_DB: "V",
              AREA_CT: "C", AREA_TM: "T"}

# 单次读的字节上限。PDU 240 时安全值约 200，PDU 480 时可以更大；
# 这里给保守默认，运行时按实际协商到的 PDU 收紧/放宽。
DEFAULT_MAX_SPAN = 200

# 边界：`map` 末尾印一遍，`info` / `read` / `points` 的文本末尾与 `--json` 里也各带一份。
# 内容来自本文件头部那几条「只做读」的约定——页是给人读的，`--json` 是给下游读的。
BOUNDARY = [
    "结构上没有任何写入路径：没有 write / force / stop / start / download 入口，不是「默认不写」而是代码里不存在",
    "输入全在联网前验完（地址写法、CSV 可读、有没有可读点、分块超限），任何一件不成立就退 3，不碰 PLC",
    "值的解释不替用户猜：VW100 同时给 INT 与 WORD，VD200 同时给 DINT / DWORD / REAL，用哪种由人对照符号表",
    "只取一次快照：不做连续采样、不看趋势、不存历史（连续采集归 trace_analyze.py）",
    "协议层交给 snap7，本工具只做地址解析、分块规划与取值解释",
    "连通性自检复用 online_diag，连不上就报根因，不硬试也不刷日志",
]


class AddrError(ValueError):
    """地址写法不认识。**不猜**，直接报错并给出合法写法。"""


@dataclass
class Point:
    """一个要读的点。offset 是字节偏移，bits 是位号（非位地址为 None）。"""

    raw: str
    area: int
    db: int
    offset: int
    width: int                      # 字节数
    bits: int | None = None
    type_hint: str | None = None    # 用户显式指定的 `:TYPE`

    @property
    def area_name(self) -> str:
        return AREA_NAMES.get(self.area, f"0x{self.area:02x}")

    @property
    def is_bit(self) -> bool:
        return self.bits is not None

    def as_dict(self) -> dict:
        return {"raw": self.raw, "area": self.area_name, "db": self.db,
                "offset": self.offset, "width": self.width,
                "bit": self.bits, "type": self.type_hint}


_ADDR = re.compile(
    r"^(?P<area>[IQMVTC])(?P<size>[BWD])?(?P<num>\d+)(?:\.(?P<bit>[0-7]))?"
    r"(?::(?P<hint>[A-Za-z]+))?$", re.IGNORECASE)

_ALLOWED_HINTS = {"BOOL", "BYTE", "WORD", "INT", "DWORD", "DINT", "REAL"}


def parse_address(text: str) -> Point:
    """把 `VW100` / `V100.3` / `ID4` / `T37` / `VW100:UINT` 解析成 Point。

    刻意**不支持**"省略尺寸字母"的写法（`V100` 既可能是 VB100 也可能是 VW100 的笔误），
    这种歧义在只读工具里也会让人看错值，所以要求写全。例外是 T/C：它们本来就不带尺寸。
    """
    s = (text or "").strip().replace(" ", "")
    if not s:
        raise AddrError("地址为空")
    m = _ADDR.match(s)
    if not m:
        raise AddrError(
            f"看不懂地址 {text!r}。合法写法：I0.0 / Q0.1 / M10.2 / V100.3（位）、"
            "IB0 / QB0 / MB0 / VB0（字节）、IW0 / VW100（字）、ID0 / VD200（双字）、"
            "T37 / C0（定时器/计数器），可加类型后缀如 VW100:WORD。")
    area_ch = m.group("area").upper()
    size = (m.group("size") or "").upper()
    num = int(m.group("num"))
    bit = m.group("bit")
    hint = (m.group("hint") or "").upper() or None
    if hint and hint not in _ALLOWED_HINTS:
        raise AddrError(f"不认识的类型 {hint!r}；可选：{', '.join(sorted(_ALLOWED_HINTS))}")

    if area_ch in ("T", "C"):
        if size or bit:
            raise AddrError(f"{area_ch} 区不带尺寸字母和位号，写 {area_ch}{num} 即可")
        return Point(s, AREA_TM if area_ch == "T" else AREA_CT, 0, num, 2,
                     None, hint or ("TIMER" if area_ch == "T" else "COUNTER"))

    area = {"I": AREA_PE, "Q": AREA_PA, "M": AREA_MK, "V": AREA_DB}[area_ch]
    db = 1 if area == AREA_DB else 0

    if bit is not None:
        if size:
            raise AddrError(f"{text!r} 同时写了尺寸字母和位号，位地址不要带 B/W/D")
        return Point(s, area, db, num, 1, int(bit), hint or "BOOL")

    if not size:
        raise AddrError(
            f"{text!r} 缺尺寸字母。只读工具也不替人猜：写 VB{num}（字节）/ "
            f"VW{num}（字）/ VD{num}（双字），或 V{num}.0 表示位。")
    width = {"B": 1, "W": 2, "D": 4}[size]
    default_hint = {"B": "BYTE", "W": "INT", "D": "REAL"}[size]
    return Point(s, area, db, num, width, None, hint or default_hint)


# --------------------------------------------------------------------------- #
# 取值解释：一个字节串，把所有说得通的读法都摆出来
# --------------------------------------------------------------------------- #
def decode(raw: bytes, typ: str, bit: int | None = None) -> object:
    """按指定类型取一个值。长度不符直接报错，不截断、不补零。"""
    t = (typ or "").upper()
    if t == "BOOL":
        if not raw:
            raise ValueError("BOOL 读取为空")
        b = bit or 0
        return bool((raw[0] >> b) & 1)
    if t in ("BYTE",):
        return raw[0]
    if t in ("WORD", "TIMER", "COUNTER"):
        return int.from_bytes(raw[:2], "big")
    if t == "INT":
        return int.from_bytes(raw[:2], "big", signed=True)
    if t == "DWORD":
        return int.from_bytes(raw[:4], "big")
    if t == "DINT":
        return int.from_bytes(raw[:4], "big", signed=True)
    if t == "REAL":
        return struct.unpack(">f", raw[:4])[0]
    raise ValueError(f"不认识的类型 {typ!r}")


def describe(raw: bytes, width: int, bit: int | None = None) -> dict:
    """不替用户定类型：把该宽度下所有说得通的读法一起给出来。

    `VW100` 在符号表里可能是 INT 也可能是 WORD，`VD200` 可能是 DINT/DWORD/REAL。
    只给一种读法会让人误以为那是唯一答案，所以全都列出来，外加原始十六进制。
    """
    out: dict = {"hex": raw.hex(" ").upper() if raw else ""}
    if width == 1 and bit is not None:
        out["BOOL"] = decode(raw, "BOOL", bit)
        return out
    if width == 1:
        out["BYTE"] = decode(raw, "BYTE")
        return out
    if width == 2:
        out["INT"] = decode(raw, "INT")
        out["WORD"] = decode(raw, "WORD")
        return out
    if width == 4:
        out["DINT"] = decode(raw, "DINT")
        out["DWORD"] = decode(raw, "DWORD")
        out["REAL"] = round(decode(raw, "REAL"), 6)
        return out
    out["RAW"] = list(raw)
    return out


# --------------------------------------------------------------------------- #
# 分块规划：把点按区域排序、合并成少量大读，再切片
# --------------------------------------------------------------------------- #
@dataclass
class Span:
    """一次 read_area 调用：读 [start, start+size) 这么多字节，再切给各点。"""

    area: int
    db: int
    start: int
    size: int
    points: list[Point] = field(default_factory=list)

    @property
    def area_name(self) -> str:
        return AREA_NAMES.get(self.area, f"0x{self.area:02x}")

    def slice_of(self, p: Point) -> tuple[int, int]:
        """该点在 Span 缓冲区里的 (起, 止) 偏移。"""
        return p.offset - self.start, p.offset - self.start + p.width


def plan_spans(points: list[Point], max_span: int = DEFAULT_MAX_SPAN,
               gap: int = 8) -> list[Span]:
    """按区域分组 → 按偏移排序 → 相邻够近就合并，单块不超过 max_span。

    合并阈值 `gap` 是"浪费多少字节以内可以接受"。读 100 个分散的点时，
    逐点读是 100 个往返；合并后通常只剩几个，这是现场能明显感觉到的差别。
    """
    if max_span < 1:
        raise ValueError("max_span 必须 >= 1")
    spans: list[Span] = []
    for area, db in sorted({(p.area, p.db) for p in points}):
        group = sorted([p for p in points if p.area == area and p.db == db],
                       key=lambda p: (p.offset, p.width))
        cur: Span | None = None
        for p in group:
            if p.width > max_span:
                raise ValueError(
                    f"{p.raw} 需要 {p.width} 字节，超过单次上限 {max_span}")
            if cur is not None:
                end = cur.start + cur.size
                new_end = max(end, p.offset + p.width)
                if p.offset - end <= gap and new_end - cur.start <= max_span:
                    cur.size = new_end - cur.start
                    cur.points.append(p)
                    continue
            cur = Span(area, db, p.offset, p.width, [p])
            spans.append(cur)
    return spans


# --------------------------------------------------------------------------- #
# 点表 CSV（io_table.py 导出的格式）
# --------------------------------------------------------------------------- #
_ADDR_IN_CELL = re.compile(r"\b([IQMVT][BWD]?\d+(?:\.\d)?)\b", re.I)


def points_from_csv(path: Path) -> tuple[list[Point], list[dict]]:
    """从点表 CSV 里挑出能读的地址。返回 (可读点, 跳过的行及原因)。

    点表里的地址列可能是 `VW100`、`V100.0`，也可能是 `VW100 温度` 这种带说明的，
    所以按正则从单元格里抠第一个像地址的片段，抠不到就跳过并记原因。
    """
    pts: list[Point] = []
    skipped: list[dict] = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=2):
            addr = ""
            for key, val in row.items():
                if key and ("地址" in key or "address" in key.lower()):
                    addr = (val or "").strip()
                    break
            if not addr:
                skipped.append({"row": i, "addr": "", "why": "没有地址列"})
                continue
            m = _ADDR_IN_CELL.search(addr)
            if not m:
                skipped.append({"row": i, "addr": addr, "why": "不像绝对地址"})
                continue
            try:
                pts.append(parse_address(m.group(1)))
            except AddrError as exc:
                skipped.append({"row": i, "addr": addr, "why": str(exc)})
    return pts, skipped


# --------------------------------------------------------------------------- #
# 联网层（唯一碰 snap7 的地方；只读）
# --------------------------------------------------------------------------- #
def _import_snap7():
    try:
        import snap7
        from snap7.client import Client
        return snap7, Client
    except Exception as exc:                     # pragma: no cover - 环境相关
        raise SystemExit(
            f"缺 python-snap7（{exc}）。安装：pip install python-snap7>=3.1\n"
            "不装也能用离线部分：parse_address / plan_spans / describe 都不依赖它。")


def precheck(host: str, timeout: float = 2.0) -> dict:
    """连通性自检，复用 online_diag 的分层判据。不通就不往下试。"""
    try:
        import online_diag as od
    except Exception:
        return {"ok": None, "reason": "online_diag 不可用，跳过自检"}
    facts = od.probe(host, do_ping=False, timeout=timeout)
    verdicts = od.diagnose(facts)
    rc = od.root_cause(verdicts)
    if rc is not None:
        return {"ok": False, "code": rc.code, "title": rc.title, "action": rc.action}
    return {"ok": True, "pdu_hint": facts.pdu}


def connect(host: str, *, conn_type: int = 3, rack: int = 0, slot: int = 1,
            timeout_s: float = 3.0):
    """连 CPU。SMART 用 connection_type=3（S7Basic）+ rack0/slot1。

    注意：`conn_type=3` 是**连接类型**，不是"SMART 仿真模式"——这一点在
    `references/github-data-tools.md` 里已经纠正过一次，别再传错。
    """
    _snap7, Client = _import_snap7()
    cli = Client()
    cli.set_connection_type(conn_type)
    cli.connect(host, rack, slot, 102)
    try:
        cli.set_param(_snap7.type.Parameter.SendTimeout, int(timeout_s * 1000))
        cli.set_param(_snap7.type.Parameter.RecvTimeout, int(timeout_s * 1000))
    except Exception:
        pass                                     # 参数设不上不影响只读
    return cli


def _area_const(area: int):
    snap7, _ = _import_snap7()
    return {
        AREA_PE: snap7.Area.PE, AREA_PA: snap7.Area.PA, AREA_MK: snap7.Area.MK,
        AREA_DB: snap7.Area.DB, AREA_CT: snap7.Area.CT, AREA_TM: snap7.Area.TM,
    }[area]


def read_points(cli, points: list[Point], max_span: int = DEFAULT_MAX_SPAN,
                spans: list[Span] | None = None) -> dict:
    """按分块规划批量读。返回 {spans, values, errors, status}。

    `spans` 可由调用方预先算好——分块是纯计算，放在联网之前做，
    这样"某个点宽于单次上限"这类错误在**连上 PLC 之前**就能报出来。
    """
    if spans is None:
        spans = plan_spans(points, max_span=max_span)
    result: dict[str, dict] = {}
    errors: list[dict] = []
    for sp in spans:
        span_id = {"area": sp.area_name, "start": sp.start, "size": sp.size}
        try:
            buf = cli.read_area(_area_const(sp.area), sp.db, sp.start, sp.size)
        except Exception as exc:
            for p in sp.points:
                errors.append({"addr": p.raw, "span": span_id,
                               "why": f"{type(exc).__name__}: {exc}"})
            continue
        raw = bytes(buf)
        for p in sp.points:
            lo, hi = sp.slice_of(p)
            chunk = raw[lo:hi]
            if len(chunk) != p.width:
                errors.append({"addr": p.raw, "span": span_id,
                               "why": f"缓冲区不足（要 {p.width} 得 {len(chunk)}）"})
                continue
            vals = describe(chunk, p.width, p.bits)
            if p.type_hint and p.type_hint not in vals:
                vals[p.type_hint] = decode(chunk, p.type_hint, p.bits)
            result[p.raw] = {"area": p.area_name, "offset": p.offset,
                             "width": p.width, "values": vals}
    return {"spans": len(spans), "values": result, "errors": errors,
            "status": _status(result, errors)}


def _status(values: dict, errors: list) -> str:
    """ok / partial / failed 三态。

    以前只看退出码：部分失败也是 1，但 JSON 里只剩成功的值，
    调用方无法区分"读了 1 个点"和"读了 100 个点错了 99 个"。
    """
    if not errors:
        return "ok"
    return "partial" if values else "failed"


def cpu_info(cli) -> dict:
    """CPU 型号/固件/运行状态/PDU —— 全是只读查询。"""
    out: dict = {}
    try:
        info = cli.get_cpu_info()
        for key in ("ModuleTypeName", "SerialNumber", "ASName", "Copyright",
                    "ModuleName"):
            val = getattr(info, key, None)
            if val:
                out[key] = str(val).strip()
    except Exception as exc:
        out["cpu_info_error"] = f"{type(exc).__name__}: {exc}"
    for key, fn in (("state", cli.get_cpu_state),
                    ("order_code", cli.get_order_code),
                    ("pdu_length", cli.get_pdu_length)):
        try:
            out[key] = str(fn()).strip() if key != "pdu_length" else int(fn())
        except Exception as exc:
            out[f"{key}_error"] = f"{type(exc).__name__}: {exc}"
    return out


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _emit(obj: dict, as_json: bool, title: str = "") -> None:
    if as_json:
        # 唯一的 --json 出口：结论对象一律带 boundary。文本说「我到哪儿为止」、
        # JSON 不说的话，下游会把「没报错」直接当结论。
        print(json.dumps({**obj, "boundary": list(BOUNDARY)}, ensure_ascii=False, indent=2))
        return
    if title:
        print(title)
    for k, v in obj.items():
        if isinstance(v, dict):
            print(f"  {k}:")
            for k2, v2 in v.items():
                print(f"    {k2:<12} {v2}")
        elif isinstance(v, list):
            print(f"  {k}:")
            for item in v:
                print(f"    {item}")
        else:
            print(f"  {k:<14} {v}")
    for b in BOUNDARY:
        print(f"边界：{b}")


def _guard(host: str, skip: bool) -> int | None:
    """连通性自检。返回非 None 表示应该直接退出。"""
    if skip:
        return None
    chk = precheck(host)
    if chk.get("ok") is False:
        print(f"前置自检没过：{chk['title']}", file=sys.stderr)
        if chk.get("action"):
            print(f"处理：{chk['action']}", file=sys.stderr)
        print("（想跳过自检硬试加 --no-precheck）", file=sys.stderr)
        return 3
    return None


def _report_errors(errors: list[dict]) -> None:
    print(f"\n{len(errors)} 点读取失败：", file=sys.stderr)
    for e in errors:
        where = e.get("span")
        hint = (f"（{where['area']} 区 {where['start']} 起 {where['size']} 字节）"
                if where else "")
        print(f"  {e['addr']}: {e['why']}{hint}", file=sys.stderr)


def _report_skipped(skipped: list[dict], limit: int = 5) -> None:
    """跳过的行要能追到具体行号——只报个总数，用户没法回去改表。"""
    if not skipped:
        return
    print(f"跳过 {len(skipped)} 行（前 {min(limit, len(skipped))} 条）：", file=sys.stderr)
    for s in skipped[:limit]:
        print(f"  第 {s['row']} 行 {s['addr']!r}: {s['why']}", file=sys.stderr)
    if len(skipped) > limit:
        print(f"  ……另有 {len(skipped) - limit} 行", file=sys.stderr)


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["只读客户端 —— 能做什么、到哪儿为止", "=" * 42, ""]
    lines += ["能：读 CPU 信息（型号 / 固件 / 运行状态 / PDU）、按地址读值、按点表 CSV 批量读。",
              "    地址写法与分块都在联网前算好；读回的值同时给几种解释（INT/WORD、",
              "    DINT/DWORD/REAL），符号表里写的是哪种由人对照。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 全部读回 / 1 部分或全部失败 / 3 输入错 / 4 工具自身出错（本工具从不用 2）"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="plc_read",
        description="S7-200 SMART 只读客户端（没有写入功能）")
    ap.add_argument("--version", action="version", version=f"plc_read {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, helptext in (("info", "读 CPU 型号/固件/运行状态/PDU（只读）"),
                           ("read", "按地址读值，如 VW100 VD200 I0.0")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("host", help="CPU 的 IP 或主机名，如 192.168.2.1")
        if name == "read":
            sp.add_argument("addrs", nargs="+", help="一个或多个地址")
        sp.add_argument("--no-precheck", action="store_true", help="跳过连通性自检")
        sp.add_argument("--max-span", type=int, default=DEFAULT_MAX_SPAN,
                        help=f"单次读的字节上限，默认 {DEFAULT_MAX_SPAN}")
        sp.add_argument("--json", action="store_true")

    sub.add_parser("map", help="这个工具能做什么、到哪儿为止")

    sp = sub.add_parser("points", help="按点表 CSV 批量读（只读）")
    sp.add_argument("host", help="CPU 的 IP 或主机名，如 192.168.2.1")
    sp.add_argument("csv", help="点表 CSV（io_table.py 导出，含「地址」列）")
    sp.add_argument("--no-precheck", action="store_true", help="跳过连通性预检（默认先探一次能不能连上）")
    sp.add_argument("--max-span", type=int, default=DEFAULT_MAX_SPAN, help="单次读的字节上限，默认 1024")
    sp.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "map":
        print(render_map())
        return 0

    # ------------------------------------------------------------------ #
    # 第一步：全部离线校验，**联网之前**把输入问题挡掉。
    # 以前是先自检、先连接，然后才发现 CSV 里没有可读地址——等于为了报一个
    # 格式错去碰一次 PLC。现场 PLC 可能正在跑生产，这种"顺手的连接"不该有。
    # ------------------------------------------------------------------ #
    pts: list[Point] = []
    skipped: list[dict] = []
    spans: list[Span] = []
    if args.cmd in ("read", "points"):
        if args.cmd == "read":
            try:
                pts = [parse_address(a) for a in args.addrs]
            except AddrError as exc:
                print(f"地址错误：{exc}", file=sys.stderr)
                return 3
        else:
            try:
                pts, skipped = points_from_csv(Path(args.csv))
            except FileNotFoundError:
                print(f"点表不存在：{args.csv}", file=sys.stderr)
                return 3
            except (OSError, UnicodeDecodeError) as exc:
                print(f"点表读不了：{exc}", file=sys.stderr)
                return 3
            if not pts:
                print("点表里没有可读的地址（检查「地址」列）", file=sys.stderr)
                _report_skipped(skipped)
                return 3
        # 分块是纯计算，也放到联网前：宽于上限的点在这里就报，不必先连上。
        try:
            spans = plan_spans(pts, max_span=args.max_span)
        except ValueError as exc:
            print(f"分块规划失败：{exc}", file=sys.stderr)
            print("（--max-span 必须 ≥1，且不能小于最宽的那个点）", file=sys.stderr)
            return 3

    rc = _guard(args.host, args.no_precheck)
    if rc is not None:
        return rc

    cli = connect(args.host)
    try:
        if args.cmd == "info":
            info = cpu_info(cli)
            good = [k for k in info if not k.endswith("_error")]
            status = "ok" if len(good) == len(info) else ("partial" if good else "failed")
            if args.json:
                _emit({"status": status, "host": args.host,
                       "command": "info", "info": info}, True)
            else:
                _emit(info, False, f"CPU {args.host}")
            return 0 if status != "failed" else 1

        if args.cmd == "read":
            res = read_points(cli, pts, spans=spans)
            payload = {"status": res["status"], "host": args.host,
                       "command": "read", "points": len(pts),
                       "spans": res["spans"], "values": res["values"],
                       "errors": res["errors"]}
            if args.json:
                _emit(payload, True)
            else:
                _emit(res["values"], False,
                      f"CPU {args.host}（{res['spans']} 次读，"
                      f"{len(res['values'])}/{len(pts)} 点成功）")
                _report_errors(res["errors"])
            return 0 if res["status"] == "ok" else 1

        # points
        res = read_points(cli, pts, spans=spans)
        payload = {"status": res["status"], "host": args.host,
                   "command": "points", "csv": str(args.csv),
                   "points": len(pts), "spans": res["spans"],
                   "values": res["values"], "errors": res["errors"],
                   "skipped": skipped}
        if args.json:
            _emit(payload, True)
        else:
            _emit(res["values"], False,
                  f"CPU {args.host}：{len(res['values'])}/{len(pts)} 点成功 / "
                  f"{res['spans']} 次读（跳过 {len(skipped)} 行）")
            _report_skipped(skipped)
            _report_errors(res["errors"])
        return 0 if res["status"] == "ok" else 1
    finally:
        try:
            cli.disconnect()
        except Exception:
            pass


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
