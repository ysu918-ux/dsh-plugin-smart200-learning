#!/usr/bin/env python3
"""Web 服务器组态与状态核对（S7-200 SMART，离线只读）

判什么
------
一张「Web 组态表」在六层上到底立不立得住：

1. 版本门槛：软件与固件都要 V2.6 以上，否则向导里根本没有 Web 服务器这一项；
2. 型号：官方支持列表只有 SR20/ST20、SR30/ST30、SR40/ST40、SR60/ST60 八个；
3. 激活与寻址：激活 Web 服务器后 CPU 只能使用固定 IP；
4. 监控表：最多三个、表名长度与特殊字符、注释超 256 字节会被静默截断；
5. 变量权限：Web 监控表能访问的存储器是列举式的，I / SM / AI / HC 只读，
   S / L / 累加器 / DB2 根本不在列表里；
6. 用户与状态图：最多四个用户、受限用户要勾页面、状态图最多三十个新地址。

不判什么
--------
不读工程文件、不连设备、不发 HTTP 请求；页面能否打开、证书能不能握手、
事件日志里写了什么，这些都要真机。事件日志 32 条与浏览器最低版本只进 `map`，
组态表里没有这两项，不做行级判断。

四个子命令
----------
    python web_check.py map
    python web_check.py cert 0x10000000
    python web_check.py demo > web组态.csv
    python web_check.py check web组态.csv [--cpu SR40] [--fw V2.6] [--json] [--map]

退出码
------
0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但有盲区（**不是通过**）/
3 输入错（文件不存在、表头认不出、CSV 读不出编码）。

CSV 列（别名见 COL_ALIAS）
--------------------------
    类型, 名称, 地址, 权限, 格式, 备注

类型的取值（九个）：CPU / 固件 / 软件 / 激活 / 固定IP / 监控表 / 变量 / 用户 /
状态图地址数。变量的「名称」填所属监控表名；用户的「名称」填用户名。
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
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量
# official：《S7-200 SMART Web 服务器简介》2024-01-11（materialaggregation_660）
#           《S7-200 SMART Web服务器快速入门》2024-01-11（materialaggregation_659）
#           《Web 服务器常见问题》2024-01-11（materialaggregation_655）
#           《用户自定义Web界面》/《Web API》2024-01-11（657 / 656）
WEB_MIN_VER = (2, 6)          # 软件与固件都要 V2.6
CUSTOM_PAGE_VER = (2, 7)      # 自定义 Web 页面与 Web API 从 V2.7 起

# 官方支持列表（简介页原表，八个型号 + 订货号）。CR 系列不在其中。
WEB_CPUS = {
    "SR20": "6ES7288-1SR20-0AA1",
    "ST20": "6ES7288-1ST20-0AA1",
    "SR30": "6ES7288-1SR30-0AA1",
    "ST30": "6ES7288-1ST30-0AA1",
    "SR40": "6ES7288-1SR40-0AA1",
    "ST40": "6ES7288-1ST40-0AA1",
    "SR60": "6ES7288-1SR60-0AA1",
    "ST60": "6ES7288-1ST60-0AA1",
}

# G2 型号：官方那页写于 2024-01，G2 还没出，所以「不在表里」不等于「不支持」。
G2_CPUS = ("ST32", "SR24")

# 监控表可访问的存储器与上限权限（快速入门页原表，逐行转写）
WEB_AREA_MAX = {
    "SM": "只读",
    "V": "读写",
    "I": "只读",
    "Q": "读写",
    "M": "读写",
    "T": "读写",     # 定时器当前值
    "C": "读写",     # 计数器当前值
    "AI": "只读",
    "AQ": "读写",
    "HC": "只读",
}

# 格式选「位」时降为只读的两类（原表：T 位只读、C 位只读）
BIT_ONLY_AREAS = ("T", "C")

# 原表里没有的区：不可访问
WEB_AREA_NONE = ("S", "L", "AC", "DB2")

WEB_AREA_ZH = {
    "I": "数字量输入", "Q": "数字量输出", "AI": "模拟量输入",
    "AQ": "模拟量输出", "V": "变量存储区", "M": "位存储区",
    "L": "局部存储区", "S": "顺序控制继电器", "SM": "特殊存储器",
    "HC": "高速计数器", "AC": "累加器", "T": "定时器", "C": "计数器",
    "DB2": "DB2 用户存储区",
}

MAX_WATCH_TABLES = 3          # 最多三个监控表
MAX_WEB_USERS = 4             # 最多四个 Web 用户
MAX_CHART_ADDRS = 30          # 状态图新地址最多 30 个
MAX_EVENT_LOG = 32            # 事件日志最多 32 条
MAX_NAME_CHARS = 30           # 名称少于 30 个字符
MAX_NAME_CJK = 15             # 或少于 15 个汉字
MAX_NOTE_BYTES = 256          # 监控表注释 256 字节以内
DEFAULT_REFRESH_S = 5         # 自动刷新默认 5 秒

# 官方给的浏览器最低版本（简介页原表）
BROWSERS = [
    ("PC", "Google Chrome", "63.0"),
    ("PC", "Mozilla Firefox", "67.0"),
    ("PC", "Microsoft Edge", "18.0"),
    ("PC", "Internet Explorer", "11.0"),
    ("PC", "MacOS Safari", "12.0"),
    ("移动设备", "IOS Safari", "13.0"),
    ("移动设备", "Android Chrome", "80.0"),
    ("移动设备", "Android Firefox", "68.0"),
]

# 各页面对应的 URL（快速入门页原表，逐行转写）
PAGES = [
    ("简介页面", "https://PLCIP", "最低权限即可访问"),
    ("起始页面", "https://PLCIP/start", "最低权限即可访问"),
    ("模块信息页面", "https://PLCIP/module", "需组态用户"),
    ("事件日志页面", "https://PLCIP/eventlog", "需组态用户"),
    ("状态图页面", "https://PLCIP/statuschart", "需状态图只读或读写权限"),
    ("监控表页面", "https://PLCIP/watchtable", "需在向导里组态监控表"),
    ("数据日志页面", "https://PLCIP/datalog", "需组态数据日志"),
    ("设置时钟页面", "https://PLCIP/setclock", "需组态用户"),
]

# SMD1940 证书验证状态（常见问题页原表）
CERT_STATES = {
    0x00000000: "证书正常",
    0x00000001: "证书过期",
    0x00000200: "证书尚未生效",
    0x10000000: "缺少证书",
    0x20000000: "证书损坏",
}

CHECK_CODES = tuple(f"WEB{i}" for i in range(13))

CODE_TITLE = {
    "WEB0": "行认不出（类型、地址或权限值认不出）",
    "WEB1": "固件或软件低于 V2.6，没有 Web 服务器功能",
    "WEB2": "CPU 型号不在官方支持列表",
    "WEB3": "激活与固定 IP 的前提不满足",
    "WEB4": "监控表超过三个",
    "WEB5": "监控表名称超长或含特殊字符",
    "WEB6": "监控表注释超过 256 字节，会被静默截断",
    "WEB7": "变量落在 Web 监控表访问不到的区",
    "WEB8": "变量权限超出该区允许的范围",
    "WEB9": "Web 用户超过四个",
    "WEB10": "用户权限级别认不出，或「受限」一个页面都没选",
    "WEB11": "状态图地址数超过 30",
    "WEB12": "变量指向的监控表没有声明",
}

SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["WEB6"] = "WARN"     # 截断不报错，值还在，只是注释丢了

BOUNDARY = [
    "只核对组态表本身，不读工程文件、不连设备、不发 HTTP 请求",
    "官方的「最大激活的 Web TCP 连接数」只以 SMB1946 的运行时值出现，"
    "本包不给固定上限，也不拿「当前等于最大」推断已经顶到天花板",
    "订货号尾号 -0AA0 与 -0AA1 的差别不在本工具判——型号名相同时两者都按支持处理",
    "支持列表按型号名判；CR 系列一个都不在表里，经济型 CR20s 到 CR60s 另外还"
    "没有以太网口，这是两件事，不混着说",
    "监控表名称的「特殊字符」官方只说不能含、没给清单，"
    "本包放行字母、数字、汉字、下划线与空格，其余算特殊字符",
    "注释 256 字节官方没说是哪种编码，本包按 UTF-8 计",
    "变量权限只判「读写」是否越界——声明「只读」永远不会越界，"
    "因为只读是任何区的子集",
    "事件日志 32 条是 CPU 内部上限，组态表里没有这一项，只在 map 里列，不做行级判断",
    "浏览器最低版本同理，只在 map 里列",
    "V2.7 起才有自定义 Web 页面与 Web API，本包不判这两项的使用方式",
]

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

COL_ALIAS = {
    "kind": ("kind", "类型", "类别", "对象", "项"),
    "name": ("name", "名称", "名字", "名"),
    "addr": ("addr", "address", "地址", "变量地址", "地址或值"),
    "perm": ("perm", "permission", "权限", "访问权限"),
    "fmt": ("fmt", "format", "格式", "显示格式", "数据类型"),
    "note": ("note", "remark", "备注", "说明", "注释"),
}

KIND_ALIAS = {
    "cpu": ("cpu", "型号", "cpu型号", "plc型号"),
    "fw": ("固件", "固件版本", "fw", "firmware"),
    "sw": ("软件", "软件版本", "sw", "software"),
    "active": ("激活", "是否激活", "web服务器", "激活web服务器"),
    "fixed_ip": ("固定ip", "固定ip地址", "固定ip模式"),
    "watch": ("监控表", "监控表名", "watch", "watchtable"),
    "var": ("变量", "变量地址", "监控表变量"),
    "user": ("用户", "web用户", "用户管理"),
    "chart": ("状态图地址数", "状态图", "状态图地址", "chart"),
}

KIND_ZH = {
    "cpu": "型号", "fw": "固件", "sw": "软件", "active": "激活",
    "fixed_ip": "固定 IP", "watch": "监控表", "var": "变量",
    "user": "用户", "chart": "状态图",
}

ADDR_RE = re.compile(
    r"^(?P<area>AI|AQ|SM|DB2|HC|AC|[IQMVSTCL])"
    r"(?P<width>[BWD])?"
    r"(?P<num>\d+)"
    r"(?:\.(?P<bit>[0-7]))?$"
)

YES = ("是", "有", "yes", "y", "true", "1", "√", "启用", "开", "t")
NO = ("否", "无", "no", "n", "false", "0", "×", "未启用", "关", "-", "f")


# ---------------------------------------------------------------- 解析
def _s(v) -> str:
    return (v or "").strip()


def parse_ver(v) -> tuple[int, int] | None:
    """V2.6 / 2.6 / v2.6 / V3.0.1 → (2, 6) / (3, 0)。"""
    m = re.match(r"^[Vv]?(\d+)(?:\.(\d+))?", _s(v))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def parse_bool(v) -> bool | None:
    s = _s(v).lower()
    if s in YES:
        return True
    if s in NO:
        return False
    return None


# 紧凑型的 s 有两层意思，别当噪声处理：
#   只有带 s 才是型号 → CR20 / CR30
#   带 s 与不带 s 是两台不同机器 → CR40 / CR40s、CR60 / CR60s
# 官方《通过软件更新固件》materialaggregation_134（2026-01-04）逐字：
#   「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、CPU CR40s 和 CPU CR60s，
#     V2.3 版本不适用于 CR40 和 CR 60 CPU」
#   「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」
CR_S_ONLY = ("CR20", "CR30")


def parse_cpu(v) -> str | None:
    """型号写法全包统一：`(ST|SR|CR)` + 两位数字，紧凑型另带可选 s。

    紧凑型是**六个**型号，s 在两组上的意义不一样（官方《通过软件更新固件》
    materialaggregation_134 逐字：「紧凑型 CPU 四种: CPU CR20s、CPU CR30s、
    CPU CR40s 和 CPU CR60s，V2.3 版本不适用于 CR40 和 CR 60 CPU」；
    「CPU CR40 和 CPU CR60 紧凑型 CPU 有 Micro SD 卡槽」）：

    - `CR20s` / `CR30s`：**s 是名字的一部分**，`CR20` / `CR30` 不是型号。
    - `CR40` / `CR40s`、`CR60` / `CR60s`：**两台不同的机器**。CR40/CR60 有
      卡槽、固件只到 V2.2；CR40s/CR60s 没有卡槽，只能软件 + RS485。差一个 s，
      更新方式正好相反——所以 s 不能归一掉，也不能当成噪声吞掉。
    - `ST` / `SR` 不带 s，`ST40s` / `SR24s` 不是型号。

    以前这里两种错法都出现过：吞掉 s（`CR40s` 被当成 `CR40` 给答案）和
    一律要求带 s（`CR40s` 被判「认不出」）。两种都是拿命名当噪声。
    """
    s = _s(v).upper().replace(" ", "").replace("-", "")
    if not s:
        return None
    m = re.fullmatch(r"(ST|SR|CR)(\d{2})(S?)", s)
    if not m:
        return None
    fam, num, suf = m.group(1), m.group(2), m.group(3)
    key = f"{fam}{num}"
    if fam == "CR":
        if key in CR_S_ONLY and not suf:
            return None          # CR20 / CR30 不是型号
        return key + ("s" if suf else "")
    if suf:
        return None              # ST40s / SR24s 不是型号
    return key

def parse_addr(v) -> dict | None:
    s = _s(v).upper().replace(" ", "")
    m = ADDR_RE.match(s)
    if not m:
        return None
    bit = m.group("bit")
    return {
        "area": m.group("area"),
        "width": m.group("width"),
        "num": int(m.group("num")),
        "bit": int(bit) if bit is not None else None,
        "raw": s,
    }


def parse_perm(v) -> str | None:
    s = _s(v).lower().replace(" ", "")
    if s in ("只读", "读", "r", "ro", "read", "只读权限"):
        return "只读"
    if s in ("读写", "读/写", "写", "w", "rw", "readwrite", "write", "读写权限"):
        return "读写"
    return None


def parse_kind(v) -> str | None:
    key = _s(v).lower().replace(" ", "")
    for kind, names in KIND_ALIAS.items():
        if key in names:
            return kind
    return None


def is_bit_fmt(v) -> bool:
    s = _s(v).lower().replace(" ", "")
    if not s:
        return False
    return s in ("位", "bit", "bool", "布尔", "触点") or "位" in s


def _cjk_count(s: str) -> int:
    return sum(1 for c in s if "\u4e00" <= c <= "\u9fff")


def name_problem(name: str) -> str | None:
    """监控表名的长度与特殊字符。返回问题说明，没问题返回 None。"""
    n = _s(name)
    if not n:
        return "名称是空的"
    if len(n) >= MAX_NAME_CHARS:
        return f"名称 {len(n)} 个字符，要少于 {MAX_NAME_CHARS} 个"
    if _cjk_count(n) >= MAX_NAME_CJK:
        return f"名称里 {_cjk_count(n)} 个汉字，要少于 {MAX_NAME_CJK} 个"
    bad = sorted({c for c in n
                  if not (c.isalnum() or c == "_" or c == " "
                          or "\u4e00" <= c <= "\u9fff")})
    if bad:
        return "名称含特殊字符：" + " ".join(bad)
    return None


def area_max_perm(a: dict, fmt: str) -> str | None:
    """该地址在 Web 监控表里允许的最高权限；不可访问返回 None。"""
    area = a["area"]
    if area not in WEB_AREA_MAX:
        return None
    if is_bit_fmt(fmt) and area in BIT_ONLY_AREAS:
        return "只读"
    return WEB_AREA_MAX[area]


# ---------------------------------------------------------------- 载入
def _field(h: str) -> str | None:
    key = _s(h).lower().replace(" ", "")
    for field, names in COL_ALIAS.items():
        if key in names:
            return field
    return None


def load_rows(path: Path) -> tuple[list[dict], str]:
    if not path.exists():
        return [], f"找不到文件：{path}"
    if path.is_dir():
        return [], f"这是一个目录，不是 CSV：{path}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = path.read_text(encoding="gbk")
        except UnicodeDecodeError:
            return [], f"读不出编码（试过 UTF-8 和 GBK）：{path}"

    rd = csv.DictReader(raw.splitlines())
    if not rd.fieldnames:
        return [], "CSV 是空的，连表头都没有"

    mapping: dict[str, str] = {}
    for h in rd.fieldnames:
        f = _field(h)
        if f and f not in mapping.values():
            mapping[h] = f
    if "kind" not in mapping.values():
        return [], ("表头里至少要有「类型」一列（别名见文件头注释）。"
                    f"认出来的列：{sorted(mapping.values()) or '无'}")

    rows = []
    for i, rec in enumerate(rd, start=2):
        if not any(_s(v) for v in rec.values()):
            continue
        g = {f: rec.get(h, "") for h, f in mapping.items()}
        rows.append({
            "line": i,
            "kind_raw": _s(g.get("kind")),
            "kind": parse_kind(g.get("kind")),
            "name": _s(g.get("name")),
            "addr_raw": _s(g.get("addr")),
            "addr": parse_addr(g.get("addr")),
            "perm_raw": _s(g.get("perm")),
            "perm": parse_perm(g.get("perm")),
            "fmt": _s(g.get("fmt")),
            "note": _s(g.get("note")),
        })
    if not rows:
        return [], "CSV 里只有表头，没有数据行"
    return rows, ""


# ---------------------------------------------------------------- 检查
def _label(r: dict | None) -> str:
    if not r:
        return "命令行参数"
    head = KIND_ZH.get(r["kind"] or "", r["kind_raw"] or "?")
    if r["kind"] == "var" and r["addr_raw"]:
        return f"第 {r['line']} 行 变量 {r['addr_raw']}"
    if r["name"]:
        return f"第 {r['line']} 行 {head} {r['name']}"
    return f"第 {r['line']} 行 {head}"


def _add(findings: list, code: str, where: str, text: str) -> None:
    findings.append({
        "code": code, "severity": SEVERITY[code], "where": where, "text": text,
    })


def _first(rows: list[dict], kind: str) -> dict | None:
    for r in rows:
        if r["kind"] == kind:
            return r
    return None


def check(rows: list[dict], cpu: str | None = None,
          fw: str | None = None) -> tuple[list, list]:
    findings: list[dict] = []
    blind: list[str] = []

    # ---- 行级：类型认不出 ------------------------------------------------ #
    live = []
    for r in rows:
        if r["kind"] is None:
            _add(findings, "WEB0", f"第 {r['line']} 行",
                 f"认不出类型「{r['kind_raw']}」——给 CPU / 固件 / 软件 / 激活 / "
                 f"固定IP / 监控表 / 变量 / 用户 / 状态图地址数 这九种之一")
            continue
        live.append(r)

    # ---- 标量 ------------------------------------------------------------ #
    r_cpu = _first(live, "cpu")
    r_fw = _first(live, "fw")
    r_sw = _first(live, "sw")
    r_act = _first(live, "active")
    r_ip = _first(live, "fixed_ip")
    r_chart = _first(live, "chart")

    c = cpu or (parse_cpu(r_cpu["name"]) if r_cpu else None)
    f = fw or (parse_ver(r_fw["name"]) if r_fw else None)
    s = parse_ver(r_sw["name"]) if r_sw else None
    act = parse_bool(r_act["name"]) if r_act else None
    fixed = parse_bool(r_ip["name"]) if r_ip else None

    watches = [r for r in live if r["kind"] == "watch"]
    variables = [r for r in live if r["kind"] == "var"]
    users = [r for r in live if r["kind"] == "user"]

    # ---- WEB2 型号 -------------------------------------------------------- #
    if r_cpu is not None and c is None:
        _add(findings, "WEB2", _label(r_cpu),
             f"认不出型号「{r_cpu['name']}」——给 SR40 / ST60 / CR40 这种写法")
    elif c is not None:
        if c in G2_CPUS:
            blind.append(
                f"型号 {c} 属于 G2，官方 Web 服务器支持列表（2024-01-11）只列了 "
                f"V2.6 时代的八个型号，G2 未列，本包不判")
        elif c not in WEB_CPUS:
            _add(findings, "WEB2", _label(r_cpu),
                 f"{c} 不在官方 Web 服务器支持列表里——官方那页只列了 "
                 f"SR20 / ST20、SR30 / ST30、SR40 / ST40、SR60 / ST60 八个型号，"
                 f"CR 系列一个都没有")

    # ---- WEB1 版本门槛 ---------------------------------------------------- #
    if r_fw is not None and f is None:
        _add(findings, "WEB1", _label(r_fw),
             f"认不出固件版本「{r_fw['name']}」——给 V2.6 这种写法")
    elif f is not None and f < WEB_MIN_VER:
        fw_txt = r_fw["name"] if r_fw else f"V{f[0]}.{f[1]}"
        _add(findings, "WEB1", _label(r_fw),
             f"固件 {fw_txt} 低于 V2.6——官方：只有固件 V2.6 或更高版本的 "
             f"CPU 才支持 Web 服务器功能")
    if r_sw is not None and s is None:
        _add(findings, "WEB1", _label(r_sw),
             f"认不出软件版本「{r_sw['name']}」——给 V2.6 这种写法")
    elif s is not None and s < WEB_MIN_VER:
        sw_txt = r_sw["name"] if r_sw else f"V{s[0]}.{s[1]}"
        _add(findings, "WEB1", _label(r_sw),
             f"软件 {sw_txt} 低于 V2.6——官方：STEP 7 Micro/WIN SMART "
             f"也需要 2.6 或者更高版本，否则向导里没有 Web 服务器这一项")

    # ---- WEB3 激活与固定 IP ----------------------------------------------- #
    if act is True and fixed is False:
        _add(findings, "WEB3", _label(r_ip or r_act or {}),
             "激活了 Web 服务器但没启用固定 IP——官方：如果激活 Web 服务器，"
             "则 S7-200 SMART CPU 只能使用固定 IP")
    if act is False and (watches or users):
        _add(findings, "WEB3", _label(r_act or {}),
             f"Web 服务器没激活，但组态了 {len(watches)} 个监控表与 "
             f"{len(users)} 个用户——下载后这些页面不存在")

    # ---- WEB4 监控表数量 -------------------------------------------------- #
    if len(watches) > MAX_WATCH_TABLES:
        _add(findings, "WEB4", "整个组态",
             f"监控表 {len(watches)} 个，官方上限是 {MAX_WATCH_TABLES} 个")

    # ---- WEB5 / WEB6 监控表名称与注释 -------------------------------------- #
    for r in watches:
        p = name_problem(r["name"])
        if p:
            _add(findings, "WEB5", _label(r),
                 f"{p}；官方：名称的长度应少于 {MAX_NAME_CHARS} 个字符或 "
                 f"{MAX_NAME_CJK} 个汉字，不能包含特殊字符")
        n = len(r["note"].encode("utf-8"))
        if n > MAX_NOTE_BYTES:
            _add(findings, "WEB6", _label(r),
                 f"注释 {n} 字节（UTF-8），超过 {MAX_NOTE_BYTES} 字节——官方："
                 f"软件会将其截断而不报告任何错误，而且注释本来就不下载到 CPU")

    # ---- WEB7 / WEB8 / WEB12 变量 ----------------------------------------- #
    declared = {r["name"] for r in watches if r["name"]}
    for r in variables:
        a = r["addr"]
        if a is None:
            _add(findings, "WEB0", _label(r),
                 f"认不出地址「{r['addr_raw']}」——给 I0.0 / VW100 / T37 / "
                 f"AIW16 这种写法")
            continue
        if declared and r["name"] and r["name"] not in declared:
            _add(findings, "WEB12", _label(r),
                 f"变量挂在监控表「{r['name']}」下，但这个监控表没有声明——"
                 f"表不存在，变量也就没有地方显示")
        cap = area_max_perm(a, r["fmt"])
        if cap is None:
            why = ("官方监控表可访问的存储器是列举式的，只有 SM、V、I、Q、M、"
                   "T、C、AI、AQ、HC 十种")
            _add(findings, "WEB7", _label(r),
                 f"{a['raw']}（{WEB_AREA_ZH.get(a['area'], a['area'])}）不在 Web "
                 f"监控表能访问的范围里——{why}")
            continue
        if r["perm"] == "读写" and cap == "只读":
            extra = ""
            if a["area"] in BIT_ONLY_AREAS and is_bit_fmt(r["fmt"]):
                extra = "（定时器与计数器的位本来就只读，只有当前值能读写）"
            _add(findings, "WEB8", _label(r),
                 f"{a['raw']}（{WEB_AREA_ZH.get(a['area'], a['area'])}）在 Web "
                 f"监控表里只能「{cap}」，这里配了读写{extra}")

    # ---- WEB9 / WEB10 用户 ------------------------------------------------- #
    if len(users) > MAX_WEB_USERS:
        _add(findings, "WEB9", "整个组态",
             f"Web 用户 {len(users)} 个，官方上限是 {MAX_WEB_USERS} 个")
    for r in users:
        p = r["perm_raw"]
        if p and r["perm"] is None and "管理员" not in p and "受限" not in p \
                and "最低" not in p:
            _add(findings, "WEB10", _label(r),
                 f"认不出权限「{p}」——只有最低、受限、管理员三种")
        elif "受限" in p and not r["note"]:
            _add(findings, "WEB10", _label(r),
                 "受限权限但一个页面都没选——官方：受限用户除了简介与起始页面，"
                 "只能访问用户权限中选择的页面；没选就等于只剩那两页")

    # ---- WEB11 状态图地址数 ------------------------------------------------ #
    if r_chart is not None:
        raw = r_chart["name"]
        try:
            n = int(re.sub(r"[^0-9]", "", raw) or "0")
        except ValueError:
            n = 0
        if n > MAX_CHART_ADDRS:
            _add(findings, "WEB11", _label(r_chart),
                 f"状态图 {n} 个地址，官方上限是 {MAX_CHART_ADDRS} 个新地址")

    # ---- 盲区 -------------------------------------------------------------- #
    if r_cpu is None and cpu is None:
        blind.append("没给 CPU 型号（表里没有「CPU」行，也没给 --cpu）——"
                     "支持列表那条跳过")
    if r_fw is None and r_sw is None and fw is None:
        blind.append("没给固件与软件版本——V2.6 门槛那条跳过")
    if r_act is None:
        blind.append("没说 Web 服务器有没有激活——固定 IP 那条跳过")
    if r_chart is None:
        blind.append("没给状态图地址数——30 个上限那条跳过")
    if f is not None and f >= CUSTOM_PAGE_VER:
        blind.append(f"固件 {f[0]}.{f[1]} 起还有自定义 Web 页面与 Web API，"
                     f"这两项的用法不在本工具判")

    findings.sort(key=lambda x: (SEVERITY_ORDER[x["severity"]],
                                 int(x["code"][3:]), x["where"]))
    return findings, blind


# ---------------------------------------------------------------- 渲染
def _pad(s: str, n: int) -> str:
    w = sum(2 if ord(c) > 0x2E80 else 1 for c in s)
    return s + " " * max(0, n - w)


def _row_line(r: dict) -> str:
    head = _pad(KIND_ZH.get(r["kind"] or "", "?"), 10)
    if r["kind"] == "var":
        tail = _pad(r["name"] or "-", 8) + _pad(r["addr_raw"] or "-", 10)
        tail += _pad(r["perm_raw"] or "未给", 6) + _pad(r["fmt"] or "-", 8)
    elif r["kind"] == "watch":
        tail = _pad(r["name"] or "-", 34) + (r["note"][:12] + "…"
                                             if len(r["note"]) > 12 else r["note"])
    elif r["kind"] == "user":
        tail = _pad(r["name"] or "-", 10) + _pad(r["perm_raw"] or "-", 8)
        if r["note"]:
            tail += "页面 " + r["note"]
    else:
        tail = r["name"] or "-"
    return f"  第 {r['line']:>3} 行  {head}{tail}".rstrip()


def render(findings: list[dict], blind: list[str], rows: list[dict],
           cpu: str | None, fw) -> str:
    head = f"Web 服务器组态核对 —— {len(rows)} 行"
    if cpu or fw:
        fw_s = f"V{fw[0]}.{fw[1]}" if isinstance(fw, tuple) else (fw or "-")
        head += f"（CPU {cpu or '-'} / 固件 {fw_s}）"
    lines = [head, "=" * 56, ""]
    lines.append("一览：")
    for r in rows:
        lines.append(_row_line(r))
    lines.append("")

    if findings:
        lines.append(f"问题 {len(findings)} 条：")
        for x in findings:
            lines.append(f"  [{x['code']:>5}] {x['severity']:<6} "
                         f"{x['where']} —— {x['text']}")
    else:
        lines.append("没查出问题。")
    lines.append("")

    if blind:
        lines.append(f"盲区 {len(blind)} 条（不是通过）：")
        for b in blind:
            lines.append(f"  · {b}")
        lines.append("")

    lines.append("边界（永远成立，不算盲区）：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_cert(raw: str) -> str:
    L = ["Web 服务器证书状态（SMD1940）", "=" * 56, ""]
    s = _s(raw).lower().replace(" ", "")
    try:
        v = int(s, 16) if s.startswith("0x") else int(s, 0)
    except ValueError:
        L.append(f"  认不出「{raw}」——给 0x1 或 1 这种写法")
        return "\n".join(L)
    L.append(f"  读到 {hex(v)}（十进制 {v}）")
    if v in CERT_STATES:
        L.append(f"  含义：{CERT_STATES[v]}")
    else:
        L.append("  含义：落在官方保留的证书错误区间，不解释")
    L.append("")
    L.append("官方给的五个值（其余保留）：")
    for k in sorted(CERT_STATES):
        L.append(f"  {hex(k):>12}  {CERT_STATES[k]}")
    L.append("")
    L.append("同一页还给了三个状态字节：")
    L.append("  SMB1944.0  0 未激活 / 1 已激活")
    L.append("  SMB1944.1  0 Web OSS 关闭 / 1 Web OSS 开启")
    L.append("  SMB1944.2~7  保留")
    L.append("  SMB1945    当前激活的 Web TCP 连接")
    L.append("  SMB1946    最大激活的 Web TCP 连接")
    L.append("")
    L.append("清除证书要当心：")
    L.append("  点「PLC - 清除 - 证书」可以清掉证书，但官方明写清除证书 CPU 会 STOP")
    return "\n".join(L)


def render_map() -> str:
    L = ["Web 服务器能力总账", "=" * 56, ""]

    L.append("版本门槛（缺一不可）：")
    L.append("  软件 STEP 7-Micro/WIN SMART  V2.6 或更高")
    L.append("  CPU 固件                     V2.6 或更高")
    L.append("  缺任一项，向导里根本没有 Web 服务器这一项")
    L.append("  V2.7 起再加两项：自定义 Web 页面（SMART Web Editor）与 Web API")
    L.append("")

    L.append("官方支持的 CPU 型号（八个，含订货号）：")
    for m, code in WEB_CPUS.items():
        L.append(f"  {_pad(m, 6)}{code}")
    L.append("  CR 系列一个都没有在表里（经济型 CR20s 到 CR60s 更没有以太网口）")
    L.append("  注意：先前订货号以 0AA0 结尾的 SR / ST 型号不能升级到 V2.6")
    L.append("")

    L.append("数量上限：")
    L.append(f"  监控表            {MAX_WATCH_TABLES} 个")
    L.append(f"  Web 用户          {MAX_WEB_USERS} 个")
    L.append(f"  状态图新地址      {MAX_CHART_ADDRS} 个")
    L.append(f"  事件日志条目      {MAX_EVENT_LOG} 条")
    L.append(f"  自动刷新          默认 {DEFAULT_REFRESH_S} 秒一次，可自定义周期")
    L.append("")

    L.append("监控表能访问的存储器与上限权限（原表十二行，T 与 C 各拆当前值与位）：")
    for area, perm in WEB_AREA_MAX.items():
        note = ""
        if area in BIT_ONLY_AREAS:
            note = "（位只读）"
        L.append(f"  {_pad(area, 5)}{_pad(WEB_AREA_ZH[area], 16)}{perm}{note}")
    L.append("  表里没有的区一律访问不到：S、L、累加器、DB2")
    L.append("")

    L.append("各页面的 URL：")
    for name, url, perm in PAGES:
        L.append(f"  {_pad(name, 18)}{_pad(url, 30)}{perm}")
    L.append("")

    L.append("浏览器最低版本：")
    for dev, name, ver in BROWSERS:
        L.append(f"  {_pad(dev, 10)}{_pad(name, 20)}{ver} 或以上")
    L.append("  只支持 HTTPS，地址写 https://PLCIP")
    L.append("")

    L.append("状态寄存器：")
    L.append("  SMD1940     证书验证状态：" +
             " / ".join(f"{hex(k)} {v}" for k, v in sorted(CERT_STATES.items())))
    L.append("  SMB1944.0   Web 服务器是否激活")
    L.append("  SMB1944.1   Web OSS 开关")
    L.append("  SMB1945     当前激活的 Web TCP 连接数")
    L.append("  SMB1946     最大激活的 Web TCP 连接数")
    L.append("")

    L.append("三个现场常踩的坑：")
    L.append("  · 激活 Web 服务器后 CPU 只能用固定 IP，DHCP 下页面打不开")
    L.append("  · 通过 PPI 下载改了名称或 IP，必须暖启动或重新上电才生效")
    L.append("  · 一个 Web 用户都没建，只能看「简介」与「起始」两页")
    L.append("")
    L.append("本包不判的三件事：")
    L.append("  · 最大 Web TCP 连接数——官方只给运行时值，不给常数")
    L.append("  · 事件日志与浏览器的上限只在上面列出，不做行级判断")
    L.append("  · V2.7 的自定义页面与 Web API 怎么用")
    L = [x.replace("**", "") for x in L]
    L += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(L)


# ---------------------------------------------------------------- 样本
_DEMO_COLS = ["类型", "名称", "地址", "权限", "格式", "备注"]

_DEMO_ROWS = [
    ["CPU", "CR40", "", "", "", "WEB2 不在支持列表"],
    ["固件", "V2.5", "", "", "", "WEB1 低于 V2.6"],
    ["激活", "是", "", "", "", ""],
    ["固定IP", "否", "", "", "", "WEB3 激活了却不是固定 IP"],
    ["监控表", "MT1", "", "", "", ""],
    ["监控表", "MT2", "", "", "", ""],
    ["监控表", "MT3", "", "", "", ""],
    ["监控表", "MT4", "", "", "", "WEB4 第四个监控表"],
    ["监控表", "监控表名字超过十五个汉字的长度了", "", "", "", "WEB5 名称太长"],
    ["监控表", "MT5", "", "", "", "注" * 100],
    ["变量", "MT1", "I0.0", "读写", "位", "WEB8 I 只能只读"],
    ["变量", "MT1", "T37", "读写", "位", "WEB8 定时器的位只能只读"],
    ["变量", "MT1", "HC0", "读写", "双字", "WEB8 HC 只能只读"],
    ["变量", "MT1", "S0.0", "读写", "位", "WEB7 S 区访问不到"],
    ["变量", "MT9", "VW100", "读写", "整数", "WEB12 MT9 没声明"],
    ["变量", "MT1", "XYZ", "读写", "", "WEB0 地址认不出"],
    ["用户", "u1", "", "管理员", "", "监控表;状态图"],
    ["用户", "u2", "", "管理员", "", "监控表"],
    ["用户", "u3", "", "管理员", "", "监控表"],
    ["用户", "u4", "", "管理员", "", "监控表"],
    ["用户", "u5", "", "管理员", "", ""],
    ["用户", "u6", "", "受限", "", ""],
    ["状态图地址数", "35", "", "", "", "WEB11 超过 30"],
]


def _csv() -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(_DEMO_COLS)
    for r in _DEMO_ROWS:
        wr.writerow(r)
    return buf.getvalue()


DEMO = _csv()


# ---------------------------------------------------------------- 入口
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Web 服务器组态与状态核对（离线只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="打印示例 Web 组态表 CSV")
    sub.add_parser("map", help="打印能力总账（型号、上限、存储器权限、URL、浏览器）")

    ce = sub.add_parser("cert", help="解码 SMD1940 证书状态")
    ce.add_argument("value", help="寄存器读数，如 0x10000000 或 268435456")

    k = sub.add_parser("check", help="核对 Web 组态表 CSV")
    k.add_argument("path", help="Web 组态表 CSV")
    k.add_argument("--cpu", default="", help="CPU 型号，如 SR40")
    k.add_argument("--fw", default="", help="固件版本，如 V2.6")
    k.add_argument("--json", action="store_true", help="输出 JSON")
    k.add_argument("--map", action="store_true", help="附上能力总账")

    args = ap.parse_args(argv)

    if args.cmd == "demo":
        sys.stdout.write(DEMO)
        return 0
    if args.cmd == "map":
        print(render_map())
        return 0
    if args.cmd == "cert":
        print(render_cert(args.value))
        return 0

    rows, err = load_rows(Path(args.path))
    if err:
        print(f"错误：{err}", file=sys.stderr)
        return 3

    cpu = parse_cpu(args.cpu) if args.cpu else None
    fw = parse_ver(args.fw) if args.fw else None

    findings, blind = check(rows, cpu, fw)

    # 表里给的型号与固件也要显示在表头上
    shown_cpu = cpu or next((parse_cpu(r["name"]) for r in rows
                             if r["kind"] == "cpu"), None)
    shown_fw = fw or next((parse_ver(r["name"]) for r in rows
                           if r["kind"] == "fw"), None)

    if args.json:
        print(json.dumps({
            "rows": rows, "cpu": shown_cpu, "fw": shown_fw,
            "findings": findings, "blind": blind,
            "boundary": BOUNDARY, "codes": list(CHECK_CODES),
        }, ensure_ascii=False, indent=2, default=str))
    else:
        print(render(findings, blind, rows, shown_cpu, shown_fw))
        if args.map:
            print()
            print(render_map())

    if any(x["severity"] in ("ERROR", "WARN") for x in findings):
        return 1
    return 2 if blind else 0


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
