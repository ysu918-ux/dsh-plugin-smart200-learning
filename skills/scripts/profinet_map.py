#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""profinet_map.py — PROFINET 站身份核对与诊断条目归属（纯离线，不连设备、不开软件）。

为什么值得单做一个：PROFINET 现场最费时间的一类故障，是**三套身份对不上**——
组态里按「设备名」认站、网络里按「IP」找站、柜子里按「拓扑端口」接线，
三处任意一处不一致，现象都是同一句「站不可用」。而诊断缓冲只给你一行文本，
不告诉你是哪一套身份出的问题。这个工具把「设备清单 + 诊断条目」两张纸
拼成一张能对着柜子核的表，全程不需要在线。

它做四件事：
  1. 设备名按西门子官方 6 条命名规则逐条校验（见 `references/profinet-topology.md`）
  2. 设备清单自身一致性：重名、重 IP、子网、与控制器同 IP
  3. 设备台数是否超过该代上限（查 `version_matrix.json` 的 `profinet_io_devices`）
  4. 诊断条目归属到站 + 按现象分类，每条给「能推到哪一步」和下一步动作

用法：
  python profinet_map.py rules                                  # 打印命名规则与诊断分类
  python profinet_map.py name "line1-io-01"                     # 校验单个设备名
  python profinet_map.py check 设备表.csv                        # 只查清单
  python profinet_map.py check 设备表.csv --diag 诊断.txt         # 清单 + 诊断归属
  python profinet_map.py check 设备表.csv --diag 诊断.csv --json
  python profinet_map.py check 设备表.csv --controller-ip 192.168.2.1 --device g2_v33_st32

设备表 CSV 列（表头可用中文别名，顺序随意）：
  name / 设备名 / 名称     必填
  ip / IP / IP地址         选填，填了才查重与子网
  gsdml / GSD / 设备类型   选填，只做展示与"缺 GSDML"提示
  topo / 拓扑 / 端口       选填，填了才提拓扑，离线无法校验拓扑本身

诊断输入：.csv 取 `text`/`消息`/`条目` 列；其他按纯文本一行一条。
支持直接粘贴诊断缓冲的文本，前后多余空白与行号会被忽略。

证据分级沿用包内口径（`references/evidence-ledger.md`）：
  basis=official  官方命名规则、官方台数上限
  basis=observed  从你给的清单/诊断原文里直接读出的事实（重名、重 IP）
  basis=inferred  由关键词推断的现象归类，必须人工对原文复核

退出码：0 无问题（仅 INFO 或无发现）；1 有 ERROR/WARN；2 有无法归属或待确认项；3 输入错。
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
import version_check as vc  # noqa: E402

NAME_MAX = 63
NAME_ALLOWED_RE = re.compile(r"^[a-z0-9\-.]+$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
# n.n.n.n 形式（每段 0–999 的纯数字）与 port-nnn / port-nnn-nnnnn 前缀，官方明确禁止
NUMERIC_DOTTED_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
PORT_PREFIX_RE = re.compile(r"^port-\d{3}(?:-\d{5})?")
# 诊断缓冲行首常见的时间戳/序号，剥掉再匹配，避免把时间当内容。
# 实际导出里两种顺序都有（「序号 时间」和「时间 序号」），所以循环剥。
_NOISE_HEAD = (re.compile(r"^\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\s*"),
               re.compile(r"^\d{1,5}\s+"),
               re.compile(r"^[|:;\t]+\s*"))

# 本工具会发出的判定码。doc_xref_check 的 DX3（前缀撞车）与 codes 子命令读这一份——
# 声明只放这儿，别在文档表格里另抄一遍，两处早晚对不上。
CHECK_CODES = ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10",
                "P11", "P12", "P13", "P14", "P15", "P16")

SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个码一句人话。**这是这 16 个码唯一的说明处**：参考页不抄第二份
# （两处早晚对不上），用户拿 `codes` 现查。
# v5.165.0 之前这里没有这张表、也没有 `codes` 子命令——`CHECK_CODES` 的注释
# 写着「doc_xref_check 的 DX3 与 codes 子命令读这一份」，而 `codes` 从来不存在，
# 于是 16 个码用户在文档里查不到、也没有入口可查。**注释承诺了不存在的东西**，
# 与 `package_check` 的 C6 幽灵判据同族。
# 边界：`map` 末尾印一遍，`check --json` 里也带一份（键名 `boundary`）。
# v5.166.0 之前这个工具既没有 `map` 也没有 `BOUNDARY`——页里第六节写着「不能：不连设备、
# 不开软件、不读真实组态」，而工具输出一个字不提。agent 直接调 `check --json` 读 findings
# 就下结论时，那段边界它看不到；页是给人读的，`--json` 是给下游读的，两边都得有。
BOUNDARY = [
    "只核对设备表与诊断文本，不连设备、不开软件、不读真实组态",
    "拓扑本身判不了：组态拓扑与实接线是否一致，只能在拓扑视图里做比较",
    "设备里实际的设备名读不到，要在线读回或看设备面板",
    "诊断条目只给站号时归不到站，工具如实报「未归属」，不猜一个站",
    "设备名长度两页口径不同（官方命名规则写 63，另一处写 240），本包按 63 判并在参考页注明冲突",
    "IO 设备台数上限按版本矩阵判，矩阵为待确认时只报 WARN，不拿旧代数字卡",
    "IRT 设备另有 8 台上限，不能只看总数",
    "重名与重 IP 只看这张表内部，表外的设备（HMI、变频器、别的控制器）看不到",
    "现象归类是按关键词的推断，不是结论，必须对原文复核",
    "命名规则与台数上限是官方口径，现象分类是推断——两者不要混成一条依据",
    "网线、交换机、屏蔽与接地属现场侧，离线不判",
]

CODE_DESC = {
    "P1": ("ERROR", "设备名超长（官方上限 63 字符）"),
    "P2": ("ERROR", "设备名含大写字母（官方只允许小写 a–z）"),
    "P3": ("ERROR", "设备名含非法字符（只允许 a–z、0–9、连字符、点）"),
    "P4": ("ERROR", "设备名以连字符或点开头/结尾"),
    "P5": ("ERROR", "设备名是 n.n.n.n 形式（官方明确禁止）"),
    "P6": ("ERROR", "设备名以 port-nnn / port-nnn-nnnnn 开头（官方明确禁止）"),
    "P7": ("ERROR", "设备名为空（PROFINET 设备必须有设备名，没名字连不进去）"),
    "P8": ("ERROR", "设备名重复（PROFINET 按名字认站，重名只有一台能连上）"),
    "P9": ("ERROR", "IP 重复（两台同 IP 会互相踢下线，现象是间歇性掉站）"),
    "P10": ("ERROR", "IP 写法非法（要四段 0–255 点分十进制）"),
    "P11": ("ERROR", "IP 与控制器相同；另有一种 WARN：--controller-ip 写法非法、未参与比对"),
    "P12": ("WARN", "与控制器不在同一子网"),
    "P13": ("INFO", "设备名含中文（官方允许，不算错）"),
    "P14": ("INFO", "清单里没有 IP：冲突与子网这两项没查"),
    "P15": ("INFO", "清单里没有 GSDML/设备类型：组态与实物是否匹配没查"),
    "P16": ("ERROR", "IO 设备台数超该代上限；另有两种 WARN：上限未核实、机型 id 认不出"),
}


def render_demo() -> str:
    """内置一张小设备表，够 `check` 跑出一批 findings。

    为什么要有：`json_contract_check scan` 原先对 profinet_map 只能报「判不了」——
    它靠 `demo` 拿样本，没有 demo 就验不了 `check --json` 的字段契约，而一道永远
    退 2 的门禁等于没有。样本故意踩五条：干净一条、大写（P2）、重名（P8）、
    重 IP（P9）、`n.n.n.n`（P5），够覆盖 ERROR 与 WARN 两种严重级。
    输出格式跟包内其余工具一致：`# 文件名` 开头，后面是 CSV。
    """
    return "\n".join([
        "# 设备表.csv",
        "name,ip,gsdml",
        "line1-io-01,192.168.2.11,et200s",
        "Line1-IO-02,192.168.2.12,et200s",
        "line1-io-01,192.168.2.13,et200s",
        "line2-io-01,192.168.2.11,et200s",
        "192.168.2.99,192.168.2.14,et200s",
    ])


def render_map() -> str:
    """`map` 子命令：这个工具能做什么、到哪儿为止。"""
    lines = ["PROFINET 站身份核对 —— 能做什么、到哪儿为止", "=" * 44, ""]
    lines += ["能：设备名按官方 6 条规则逐条校验、重名、重 IP、与控制器同 IP、",
              "    跨子网、该代 IO 设备台数上限、诊断条目归属与分类。", ""]
    lines += [f"判据码 {len(CHECK_CODES)} 个（P1–P16），跑 `codes` 现查——参考页有意不抄第二份。", ""]
    lines.append("边界：")
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    lines += ["", "退出码：0 无问题 / 1 有 ERROR 或 WARN / 2 有未归属或待确认项（不是通过）/ 3 输入错",
              "只读离线：不联网、不连设备、不写任何文件。"]
    return "\n".join(lines)


def render_codes(as_json: bool = False) -> str:
    """把 16 个判据码摊开：码 / 严重级 / 一句人话。

    为什么要有这个子命令：`check` 的每条输出都以 `[P7]` 这样的码开头，
    而码的含义只活在源码里。用户看到 `[P16] WARN` 去翻参考页找不到——
    参考页是有意不抄码表的（抄了就会与源码脱钩），所以得给一个现查的入口。
    """
    if as_json:
        return json.dumps(
            {c: {"severity": CODE_DESC[c][0], "meaning": CODE_DESC[c][1]}
             for c in CHECK_CODES}, ensure_ascii=False, indent=2)
    lines = [f"本工具会发出 {len(CHECK_CODES)} 个判定码：", ""]
    for c in CHECK_CODES:
        sev, desc = CODE_DESC[c]
        lines.append(f"  {c:<4} {sev:<6} {desc}")
    lines += ["",
              "退出码：0 无问题 / 1 有 ERROR 或 WARN / 2 有未归属或待确认项（不是通过）/ 3 输入错",
              "参考页 `references/profinet-topology.md` 有意不抄这张表——两处早晚对不上，以这里为准。"]
    return "\n".join(lines)
BASIS_ZH = {"observed": "观测", "official": "官方口径", "inferred": "推断"}

# 诊断现象分类。关键词全部小写匹配；顺序即优先级（先具体后笼统）。
# 每类给：能推到哪一步（title）+ 下一步动作（action）+ 置信度。
DIAG_RULES: list[tuple[str, str, tuple[str, ...], str, str, str]] = [
    ("D1", "设备名问题", ("设备名", "设备名称", "命名", "device name", "gerätename", "name not"),
     "PROFINET 按设备名认站，不按 IP。名字不一致时 IP 通也照样报站不可用。",
     "在线读回该站的实际设备名，与组态逐字符比对（含大小写、连字符、点）；"
     "改名后必须重新下载组态，并让控制器重新建立连接。", "高度可能"),
    ("D2", "IP 冲突/重复", ("ip 地址冲突", "地址冲突", "ip 冲突", "重复的 ip", "duplicate ip", "doppelt"),
     "同一网段出现两个相同 IP，两个站都会间歇性掉线。",
     "逐台断开法或交换机端口表定位；离线先用设备清单查重（本工具 P9）。", "高度可能"),
    ("D3", "拓扑/端口不匹配", ("拓扑", "邻居", "端口", "topology", "neighbor", "neighbour", "nachbar"),
     "组态拓扑与实接线不一致。G2 V3.2 起用网络拓扑视图，旧 PROFINET 向导已取消。",
     "在拓扑视图里做「拓扑比较」，按实际端口接线修正组态，或改线迁就组态。", "高度可能"),
    ("D4", "看门狗/超时/站不可达", ("看门狗", "超时", "不可达", "无响应", "watchdog", "timeout",
                                   "not reachable", "nicht erreichbar", "站故障"),
     "到了更新时间上限还没收到该站的数据。可能是断电、网线、交换机、设备名不符或站真的忙。",
     "先看该站 LED 与链路灯，再查设备名（D1）与 IP（D2），最后才怀疑更新时间设置。", "高度可能"),
    ("D5", "模块/子模块或参数不一致", ("子模块", "模块", "参数", "组态不一致", "module", "parameter",
                                       "submodul"),
     "站在线但组态与实物不符（模块顺序、槽位、参数）。",
     "对照设备视图逐槽核对；改过 GSDML 版本的要重新组态。", "高度可能"),
    ("D6", "设备/通道诊断报警", ("诊断", "报警", "故障", "fault", "alarm", "diagnos", "störung"),
     "设备或通道级诊断事件，通常是现场侧问题（断线、超量程、模块故障）。",
     "按条目里的通道号查现场接线与传感器；与通信类条目分开处理，别混成一条。", "待确认"),
]

FIELDS = {
    "name": ("name", "设备名", "设备名称", "名称", "站名"),
    "ip": ("ip", "ip地址", "ip address", "地址"),
    "gsdml": ("gsdml", "gsd", "gsd文件", "设备类型", "type"),
    "topo": ("topo", "拓扑", "端口", "port", "位置"),
}


# ---------------------------------------------------------------- 命名规则
def check_name(name: str) -> list[dict]:
    """按官方 6 条规则校验设备名，返回发现列表（可能为空）。"""
    out: list[dict] = []
    raw = (name or "").strip()
    if not raw:
        return [{"code": "P7", "severity": "ERROR", "subject": "", "basis": "official",
                 "confidence": "确定",
                 "msg": "设备名为空：所有 PROFINET 设备都必须有设备名",
                 "action": "在 PROFINET 向导或「查找 PROFINET 设备」里分配设备名"}]
    if len(raw) > NAME_MAX:
        out.append({"code": "P1", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": f"设备名 {len(raw)} 个字符，超过官方上限 {NAME_MAX}",
                    "action": "缩短到 63 字符以内；用点分标签分段更易读"})
    if re.search(r"[A-Z]", raw):
        out.append({"code": "P2", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": "含大写字母：官方只允许小写 a–z",
                    "action": "全部改小写；组态与设备两侧都要改，否则仍然对不上"})
    has_cjk = bool(CJK_RE.search(raw))
    # 大写字母由 P2 单独负责，这里只挑真正的非法符号，避免同一字符被两条规则重复归因
    bad = [c for c in raw if not re.match(r"[A-Za-z0-9\-.]", c) and not CJK_RE.match(c)]
    if bad:
        out.append({"code": "P3", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": f"含非法字符：{''.join(sorted(set(bad)))}（只允许 a–z、0–9、连字符、点）",
                    "action": "换成连字符；下划线、空格、斜杠都不行"})
    if has_cjk:
        out.append({"code": "P13", "severity": "INFO", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": "含中文字符：官方允许简体/繁体中文",
                    "action": "能跑，但跨厂商设备、第三方组态工具、部分交换机诊断页对中文支持不一，"
                              "建议现场用 ASCII 名，中文只作注释"})
    if raw.startswith(("-", ".")) or raw.endswith(("-", ".")):
        out.append({"code": "P4", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": "以连字符或点开头/结尾",
                    "action": "首尾改成字母或数字"})
    if NUMERIC_DOTTED_RE.match(raw):
        out.append({"code": "P5", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": "n.n.n.n 形式（每段 0–999 纯数字），官方明确禁止",
                    "action": "加字母前缀，如 io-192.168.2.10"})
    if PORT_PREFIX_RE.match(raw):
        out.append({"code": "P6", "severity": "ERROR", "subject": raw, "basis": "official",
                    "confidence": "确定",
                    "msg": "以 port-nnn 或 port-nnn-nnnnn 开头，官方明确禁止",
                    "action": "换一个不以 port- 开头的名字"})
    return out


# ---------------------------------------------------------------- IP 工具
def parse_ip(text: str) -> int | None:
    """IPv4 → 整数；非法返回 None。"""
    s = (text or "").strip()
    if not IPV4_RE.match(s):
        return None
    parts = [int(p) for p in s.split(".")]
    if any(p > 255 for p in parts):
        return None
    return (parts[0] << 24) | (parts[1] << 16) | (parts[2] << 8) | parts[3]


def mask_of(prefix: int) -> int:
    return (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF


def device_by_id(matrix: dict | None, device_id: str) -> dict | None:
    """按机型 id（如 `g2_v33_st32`）取设备条目；找不到返回 None。"""
    for d in (matrix or {}).get("devices", []):
        if d.get("id") == device_id:
            return d
    return None


def device_ids(matrix: dict | None) -> list[str]:
    return [d.get("id", "") for d in (matrix or {}).get("devices", [])]


def strip_noise(text: str) -> str:
    """剥掉诊断缓冲行首的序号与时间戳（可能交替出现）。"""
    s = (text or "").strip()
    for _ in range(4):
        before = s
        for pat in _NOISE_HEAD:
            s = pat.sub("", s, count=1).strip()
        if s == before:
            break
    return s


# ---------------------------------------------------------------- 读入
def _pick(row: dict, key: str) -> str:
    for alias in FIELDS[key]:
        for k, v in row.items():
            if (k or "").strip().lower() == alias:
                return (v or "").strip()
    return ""


def _csv_lines(text: str) -> list[str]:
    """剔掉以 `#` 开头的行，再交给 `csv.DictReader`。

    `demo` 用 `# 设备表.csv` 这样的标题给输出分段，用户 `demo > t.csv` 之后直接
    `check t.csv`，标题就被当成表头 → 每一列都读成空 → 报「设备表里没有一行同时
    给出设备名或 IP」并退 3。**样本自己跑不起来**，第一次试用就撞墙。
    """
    return [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]


def load_devices(path: Path) -> tuple[list[dict], str | None]:
    """读设备表 CSV。返回 (设备行, 错误信息)。表头可用中文别名。"""
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "设备表是空的"
    rows = list(csv.DictReader(_csv_lines(text)))
    if not rows:
        return [], "设备表没有数据行（只有表头？）"
    devices = []
    for i, row in enumerate(rows, start=2):
        name = _pick(row, "name")
        ip = _pick(row, "ip")
        if not name and not ip:
            continue                       # 空行跳过，不算错
        devices.append({"line": i, "name": name, "ip": ip,
                        "gsdml": _pick(row, "gsdml"), "topo": _pick(row, "topo")})
    if not devices:
        return [], "设备表里没有一行同时给出设备名或 IP"
    return devices, None


def load_diag(path: Path) -> tuple[list[str], str | None]:
    """读诊断条目。.csv 取 text 列；其他按行。"""
    if not path.exists():
        return [], f"文件不存在：{path}"
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        return [], "诊断文件是空的"
    if path.suffix.lower() == ".csv":
        rows = list(csv.DictReader(_csv_lines(text)))
        keys = ("text", "消息", "条目", "内容", "message", "msg", "诊断")
        col = next((k for k in rows[0].keys() if (k or "").strip().lower() in keys), None) if rows else None
        if col is None:
            return [], f"诊断 CSV 没有文本列（认得的列名：{', '.join(keys)}）"
        lines = [(r.get(col) or "").strip() for r in rows]
    else:
        lines = [ln.strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln and not ln.startswith("#")], None


# ---------------------------------------------------------------- 清单核对
def check_devices(devices: list[dict], *, controller_ip: str | None = None,
                  prefix: int = 24, device_id: str | None = None,
                  matrix: dict | None = None) -> list[dict]:
    """设备清单一致性核对。返回发现列表。"""
    out: list[dict] = []

    def add(code, sev, subject, msg, action, basis="observed", conf="确定"):
        out.append({"code": code, "severity": sev, "subject": subject, "msg": msg,
                    "action": action, "basis": basis, "confidence": conf})

    # P8 设备名重复（PROFINET 靠名字识别，重名必然有一个站连不上）
    by_name: dict[str, list[dict]] = {}
    for d in devices:
        if d["name"]:
            by_name.setdefault(d["name"], []).append(d)
    for name, group in by_name.items():
        if len(group) > 1:
            ips = "、".join(g["ip"] or "(无 IP)" for g in group)
            add("P8", "ERROR", name,
                f"设备名重复 {len(group)} 次（第 {'、'.join(str(g['line']) for g in group)} 行）：{ips}",
                "PROFINET 按名字认站，重名时只有一台能建立连接；给每台改成唯一名")

    # P9 IP 重复
    by_ip: dict[int, list[dict]] = {}
    for d in devices:
        n = parse_ip(d["ip"])
        if n is not None:
            by_ip.setdefault(n, []).append(d)
    for n, group in by_ip.items():
        if len(group) > 1:
            names = "、".join(g["name"] or "(无设备名)" for g in group)
            add("P9", "ERROR", ".".join(str((n >> s) & 0xFF) for s in (24, 16, 8, 0)),
                f"IP 重复 {len(group)} 次：{names}",
                "两台同 IP 会互相踢下线，现象是间歇性掉站；逐台断开或查交换机端口表定位")

    # P10 IP 非法
    for d in devices:
        if d["ip"] and parse_ip(d["ip"]) is None:
            add("P10", "ERROR", d["name"] or f"第 {d['line']} 行",
                f"IP 写法非法：{d['ip']}", "写成四段 0–255 的点分十进制")

    # P11 与控制器同 IP / 不同子网
    ctl = parse_ip(controller_ip) if controller_ip else None
    if controller_ip and ctl is None:
        add("P11", "WARN", "控制器 IP", f"--controller-ip 写法非法：{controller_ip}",
            "写成四段点分十进制；本项未参与比对", basis="observed")
    if ctl is not None:
        m = mask_of(prefix)
        for d in devices:
            n = parse_ip(d["ip"])
            if n is None:
                continue
            if n == ctl:
                add("P11", "ERROR", d["name"],
                    f"IP 与控制器相同：{d['ip']}", "换一个站地址；同 IP 不可能同时在线")
            elif (n & m) != (ctl & m):
                add("P12", "WARN", d["name"],
                    f"与控制器不在同一子网（/{prefix}）：{d['ip']} vs {controller_ip}",
                    "PROFINET 设备与 PC/控制器要在同一子网；改 IP 或改掩码后重新下载")

    # P1–P7 / P13 命名规则逐台校验（官方 6 条）
    for d in devices:
        for f in check_name(d["name"]):
            f = dict(f)
            f["subject"] = d["name"] or f"第 {d['line']} 行"
            out.append(f)

    # P14 缺 IP / P15 缺 GSDML：合并成两条汇总，避免逐台刷屏
    no_ip = [d["name"] or f"第 {d['line']} 行" for d in devices if not d["ip"]]
    if no_ip:
        add("P14", "INFO", f"{len(no_ip)} 台",
            "清单里没有 IP：" + "、".join(no_ip[:8]) + ("…" if len(no_ip) > 8 else ""),
            "本工具只查了名字；IP 冲突与子网需要 IP 才能判")
    no_gsd = [d["name"] or f"第 {d['line']} 行" for d in devices if not d["gsdml"]]
    if no_gsd:
        add("P15", "INFO", f"{len(no_gsd)} 台",
            "清单里没有 GSDML/设备类型：" + "、".join(no_gsd[:8]) + ("…" if len(no_gsd) > 8 else ""),
            "缺 GSDML 无法判断组态是否与实物匹配，只能到设备视图核对")

    # P16 设备台数上限（查版本矩阵，按机型 id）
    dev = device_by_id(matrix, device_id) if (device_id and matrix) else None
    if device_id and matrix and not dev:
        # 机型 id 写错时**不能一声不响**：P16 是这道门唯一的台数判据，静默跳过
        # 等于「11 台也放行」。v5.133.0 把 g2_v33 拆成 ST32/SR24 两条 profile 后，
        # 老的 `--device g2_v33_st32` 就落到了这个分支。
        add("P16", "WARN", device_id,
            f"机型 id「{device_id}」在版本矩阵里找不到，**IO 设备台数上限没查**",
            "可用：" + "、".join(device_ids(matrix))
            + "。G2 V3.3 有 ST32 与 SR24 两条 profile，要写全后缀",
            basis="observed", conf="确定")
    if dev:
        lim = vc.evaluate_limit(matrix, dev, "profinet_io_devices")
        cap = lim.get("value")
        if cap is None:
            add("P16", "WARN", dev["label"],
                f"该代的 IO 设备台数上限未核实（版本矩阵为待确认），当前清单 {len(devices)} 台",
                "不要按旧代数字卡上限；到目标版本手册的 PROFINET 资源页确认",
                basis="official", conf="待确认")
        elif len(devices) > cap:
            add("P16", "ERROR", dev["label"],
                f"清单 {len(devices)} 台，超过该代上限 {cap} 台",
                "减站或换更高代 CPU；IRT 设备另有 8 台上限，不能只看总数",
                basis="official", conf="确定")
    return out


# ---------------------------------------------------------------- 诊断归属
def attribute(text: str, devices: list[dict]) -> tuple[str, str, str] | None:
    """把一条诊断归到某个站。先按设备名（长的优先），再按 IP。

    返回 (归属方式, 站名, 文本里的原样写法)。原样写法用来暴露大小写不一致——
    官方只允许小写，清单里出现大写本身就违规，而诊断文本往往才是设备里的真实名字。
    """
    low = text.lower()
    for d in sorted(devices, key=lambda x: len(x["name"] or ""), reverse=True):
        name = d["name"] or ""
        if name and name.lower() in low:
            pos = low.index(name.lower())
            return ("name", name, text[pos:pos + len(name)])
    for d in devices:
        if d["ip"] and d["ip"] in text:
            return ("ip", d["name"] or d["ip"], d["ip"])
    return None


def classify_diag(text: str) -> dict | None:
    """按关键词族给一条诊断分类。未识别返回 None。"""
    low = text.lower()
    for code, title, keys, can, action, conf in DIAG_RULES:
        if any(k in low for k in keys):
            return {"code": code, "title": title, "can": can, "action": action,
                    "confidence": conf, "basis": "inferred"}
    return None


def check_diag(lines: list[str], devices: list[dict]) -> tuple[list[dict], list[dict]]:
    """逐条归属 + 分类。返回 (已归属条目, 未归属条目)。"""
    attributed, orphan = [], []
    for raw in lines:
        text = strip_noise(raw)
        if not text:
            continue
        hit = attribute(text, devices)
        cls = classify_diag(text)
        item = {"text": text, "by": hit[0] if hit else "", "station": hit[1] if hit else "",
                "literal": hit[2] if hit else "", "class": cls,
                "case_mismatch": bool(hit and hit[0] == "name" and hit[2] != hit[1])}
        (attributed if hit else orphan).append(item)
    return attributed, orphan


# ---------------------------------------------------------------- 报告
def summarize(findings: list[dict], attributed: list[dict], orphan: list[dict],
              devices: list[dict]) -> dict:
    counts = {"ERROR": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    by_station: dict[str, list[dict]] = {}
    for a in attributed:
        by_station.setdefault(a["station"], []).append(a)
    return {"devices": len(devices), "findings": counts,
            "diag_total": len(attributed) + len(orphan),
            "diag_attributed": len(attributed), "diag_orphan": len(orphan),
            "stations_with_diag": {k: len(v) for k, v in sorted(by_station.items())}}


def render(devices: list[dict], findings: list[dict], attributed: list[dict],
           orphan: list[dict], stats: dict) -> str:
    lines = ["PROFINET 站身份核对（离线）", "=" * 46,
             f"设备 {stats['devices']} 台；诊断条目 {stats['diag_total']} 条"
             f"（归属 {stats['diag_attributed']}，未归属 {stats['diag_orphan']}）"]
    if findings:
        lines += ["", f"清单发现 {len(findings)} 条："]
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            tag = f"〔{BASIS_ZH[f['basis']]}·{f['confidence']}〕"
            subj = f"{f['subject']}：" if f["subject"] else ""
            lines.append(f"  [{f['severity']:5s}] {f['code']} {subj}{f['msg']}  {tag}")
            if f.get("action"):
                lines.append(f"          → {f['action']}")
    else:
        lines += ["", "清单没有发现命名/重名/重 IP 问题。"]
    if attributed:
        lines += ["", "诊断条目归属："]
        for a in attributed:
            via = "设备名" if a["by"] == "name" else "IP"
            cls = a["class"]
            head = f"  · [{a['station']}]（按{via}归属）{a['text']}"
            lines.append(head)
            if a["case_mismatch"]:
                lines.append(f"      注意：诊断里写的是「{a['literal']}」，清单里是「{a['station']}」——"
                             "大小写不同。")
                lines.append("            官方只允许小写，所以清单这条本身违规；"
                             "以设备里的真实名字为准核对。")
            if cls:
                lines.append(f"      判为 {cls['code']} {cls['title']}〔推断·{cls['confidence']}〕")
                lines.append(f"      能推到：{cls['can']}")
                lines.append(f"      下一步：{cls['action']}")
            else:
                lines.append("      未识别现象，需人工对原文；本工具不下结论")
    if orphan:
        lines += ["", f"未归属条目 {len(orphan)} 条（文本里既没有设备名也没有 IP）："]
        for a in orphan[:10]:
            lines.append(f"  · {a['text']}")
            if a["class"]:
                lines.append(f"      关键词像 {a['class']['code']} {a['class']['title']}，"
                             f"但归不到站〔推断·待确认〕")
        if len(orphan) > 10:
            lines.append(f"  …另有 {len(orphan) - 10} 条未列出")
        lines.append("  → 诊断缓冲常只给 IP 或只给站号。补上设备表里的 IP 列，"
                     "或到拓扑视图按端口定位。")
    # 边界只留一套措辞：引用 `BOUNDARY`，不在这儿另写一遍
    # （同一个工具两套边界，改一处漏一处，最后哪套算数都说不清）。
    lines += ["", "边界："]
    for b in BOUNDARY:
        lines.append(f"  · {b}")
    return "\n".join(lines)


def render_rules() -> str:
    lines = ["设备名命名规则（西门子官方，STEP 7-Micro/WIN SMART 分配设备名页）", "=" * 60,
             "  1. 最多 63 个字符",
             "  2. 只允许小写字母 a–z、数字 0–9、连字符 -、句点 .",
             "  3. 允许中文字符（简体/繁体）",
             "  4. 不允许 n.n.n.n 形式（n 为 0–999）",
             "  5. 不允许以 port-nnn 或 port-nnn-nnnnn 开头",
             "  6. 不允许以连字符或句点开头/结尾",
             "",
             "  另：设备必须与 PC 在同一子网才能被「查找 PROFINET 设备」发现；",
             "      该功能只能改设备名，改不了 IP 与掩码（IP 在 PROFINET 向导里配）。",
             "",
             "诊断现象分类（关键词推断，需对原文复核）：", "=" * 60]
    for code, title, keys, can, action, conf in DIAG_RULES:
        lines.append(f"  {code} {title}〔{conf}〕")
        lines.append(f"      关键词：{'、'.join(keys[:6])}{' …' if len(keys) > 6 else ''}")
        lines.append(f"      能推到：{can}")
        lines.append(f"      下一步：{action}")
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    # 官方第 6 条规则要校验「以连字符开头」的名字，而 argparse 会把它当选项。
    # 这里补一个 `--` 分隔符，让 `name -abc` 能真正走到校验逻辑。
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 2 and argv[0] == "name" and argv[1].startswith("-") and argv[1] != "--":
        argv = [argv[0], "--"] + argv[1:]

    ap = argparse.ArgumentParser(description="PROFINET 站身份核对与诊断归属（离线）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("rules", help="打印命名规则与诊断分类")

    sub.add_parser("map", help="能做什么、到哪儿为止（边界与退出码）")
    sub.add_parser("demo", help="打印一张内置设备表（可直接喂 check）")

    p_codes = sub.add_parser("codes", help="列出全部判定码（P1–P16）与含义")
    p_codes.add_argument("--json", action="store_true", help="输出 JSON（码 → 严重级 + 含义）")

    p_name = sub.add_parser("name", help="校验单个设备名")
    p_name.add_argument("value", help="要核的设备名（按官方 6 条命名规则）")

    p = sub.add_parser("check", help="核对设备表与诊断条目")
    p.add_argument("devices", help="设备表 CSV")
    p.add_argument("--diag", help="诊断条目文件（.csv 取 text 列，其他按行）")
    p.add_argument("--controller-ip", help="控制器/PC 的 IP，用于同 IP 与同子网检查")
    p.add_argument("--prefix", type=int, default=24, help="子网前缀长度，默认 24")
    p.add_argument("--device", help="机型 id（如 g2_v33_st32），用于查该代 IO 设备台数上限")
    p.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "rules":
        print(render_rules())
        return 0

    if args.cmd == "map":
        print(render_map())
        return 0

    if args.cmd == "demo":
        print(render_demo())
        return 0

    if args.cmd == "codes":
        print(render_codes(args.json))
        return 0

    if args.cmd == "name":
        findings = check_name(args.value)
        if not findings:
            print(f"OK：{args.value!r} 符合官方 6 条命名规则")
            return 0
        for f in findings:
            print(f"[{f['severity']:5s}] {f['code']} {f['msg']}〔{BASIS_ZH[f['basis']]}·{f['confidence']}〕")
            print(f"        → {f['action']}")
        return 1 if any(f["severity"] in ("ERROR", "WARN") for f in findings) else 0

    devices, err = load_devices(Path(args.devices))
    if err:
        print(err, file=sys.stderr)
        return 3
    if not 0 < args.prefix <= 32:
        print(f"--prefix 必须在 1–32 之间，收到 {args.prefix}", file=sys.stderr)
        return 3

    matrix = None
    if args.device:
        matrix = vc.load_matrix()
        if device_by_id(matrix, args.device) is None:
            print(f"不认识机型 id：{args.device}。可用：{', '.join(device_ids(matrix))}",
                  file=sys.stderr)
            return 3

    findings = check_devices(devices, controller_ip=args.controller_ip,
                             prefix=args.prefix, device_id=args.device, matrix=matrix)

    attributed: list[dict] = []
    orphan: list[dict] = []
    if args.diag:
        lines, derr = load_diag(Path(args.diag))
        if derr:
            print(derr, file=sys.stderr)
            return 3
        attributed, orphan = check_diag(lines, devices)

    stats = summarize(findings, attributed, orphan, devices)

    if args.json:
        # `boundary` 必须带：文本输出末尾那段「到哪儿为止」是给人看的，JSON 不说的
        # 那种工具，下游（尤其 agent）会把「findings 为空」直接当结论。
        payload = {"devices": devices, "findings": findings,
                   "diag": {"attributed": attributed, "orphan": orphan},
                   "stats": stats, "boundary": list(BOUNDARY)}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(devices, findings, attributed, orphan, stats))

    if any(f["severity"] == "ERROR" for f in findings):
        return 1
    if any(f["severity"] == "WARN" for f in findings):
        return 1
    if orphan:
        return 2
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
