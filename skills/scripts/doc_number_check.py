#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_number_check.py —— 文档里的数字与产物对不对得上。

包里到处写着「本测试 179 项」「demo 出十五行样本」「全包 123 个脚本」。这些
数字没人核，产物一变就成假话：实测 3 处项数漂移（213 实际 214、71 实际 73、
65 实际 66）、1 处样本行数漂移（43 实际 42）、31 个测试的汇总行不是标准形态，
另有 11 处结构计数过期（「包内 57 个工具」写于只有 57 个工具那版，
「本包 122 个脚本」写于 122 个那版）。

用法：
  python scripts/doc_number_check.py map
  python scripts/doc_number_check.py paths
  python scripts/doc_number_check.py demo
  python scripts/doc_number_check.py claims [--json]
  python scripts/doc_number_check.py counts [--bad] [--json]
  python scripts/doc_number_check.py verify [--tests] [--demos] [--no-counts] [--only 名字 ...] [--jobs N] [--json]
  python scripts/doc_number_check.py check 台账.csv [--json]

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错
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
import concurrent.futures
import csv
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------- 常量

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "SKILL.md"
# 数字声明的取数处。v5.138.0 之前是 `scripts/README.md`——那一页近二十万字符，
# 因为两百多行明细全在里面。明细迁到 `references/tool-catalog.md` 后，取数处跟着搬：
# 表还是那张表（行首格式没动），只是文件换了。搬的时候一行没改，所以下面的正则
# 一个字符都不用动——**要改的是这个常量，不是正则**。
ROW_DOC = ROOT / "references" / "tool-catalog.md"

# 并发跑几个子进程。verify 要跑 119 个测试 + 102 个 demo，串行 73 秒；
# 这些都是「等子进程」，不是算活，线程池就够，不用进程池。
# 8 是量出来的（32 核机器上整跑 verify）：1→73.2 秒、4→22.5、8→20.0、16→18.5、32→17.5。
# 再往上加只是把三个 8 秒多的重测试挤在一起抢 CPU，收益换不来风险，默认取 8。
DEFAULT_JOBS = min(8, os.cpu_count() or 1)

# 标准汇总行：`合计 116 项：PASS 116 / FAIL 0`，行尾允许补一句括号说明
CANON_RE = re.compile(r"^合计 (\d+) 项：PASS (\d+) / FAIL (\d+)", re.M)
# 兜底用的宽松形态：任何带「N 项」的汇总行，只为了在报错时说清实际长什么样
LOOSE_RE = re.compile(r"^(?:合计|通过|共|总计)\s*(\d+)\s*项.*$", re.M)

ROW_TEST_RE = re.compile(r"^\|\s*`\.\./tests/(test_[A-Za-z0-9_]+\.py)`\s*\|(.*)$")
ROW_ITEM_RE = re.compile(r"\|\s*(\d+)\s*项")
# 样本行数声明从 SKILL.md 迁到 README（v5.125.0 入口瘦身），v5.138.0 再迁到
# `references/tool-catalog.md`（README 瘦身）。两次都是「跟着明细走」：声明在哪个文件
# 无所谓，要紧的是它和实跑能对上。表格行的第一列是工具名。
ROW_TOOL_RE = re.compile(r"^\|\s*`([A-Za-z0-9_]+\.py)`\s*\|")
DEMO_CLAIM_RE = re.compile(r"出([0-9]+|[零一二两三四五六七八九十百]+)行样本")

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100}

KIND_TEST = "测试"
KIND_DEMO = "样本"
KIND_COUNT = "计数"
KINDS = (KIND_TEST, KIND_DEMO, KIND_COUNT)

# 结构计数：文档里「全包 N 个脚本」这类总数。三种类别词只有总数含义，
# 而「N 个工具」还有「这 N 个工具都是这么写的」这种子集含义，所以它必须
# 带「全包/本包/包内」才严格判，否则只进 counts 台账当疑点（不判）。
COUNT_RE = re.compile(r"(\d+) 个(脚本|回归|判定类|工具类|工具(?!类))")
# v5.184.0：同一件事还有**倒序**写法——「工具类 23 个」「脚本 129 个」。
# 上面那条只认「N 个脚本」，倒序的一个都看不见；实测 `json-contract.md` 里
# 「把它算进「工具类 23 个」」从真值 18 一路漂到 23 而没有任何门禁红。
# 只认「名词 + 数字 + 个/条」：`脚本 60 秒超时` 这种不是计数（量词对不上）。
COUNT_RE_REV = re.compile(r"(脚本|回归|判定类|工具类)\s*(\d{1,4})\s*(个|条)")
COUNT_ALWAYS_STRICT = ("脚本", "回归", "判定类", "工具类")
COUNT_PREFIX = ("全包", "本包", "包内")
# 历史措辞：这些行说的是「当时是多少」，不是「现在是 123」，不判
COUNT_HIST = ("当时", "上一版", "原来", "改前", "此前", "那一版", "写的是",
              "曾经", "原先")
# 计数要扫的文档：CHANGELOG 是历史，不扫
COUNT_DOCS = ("SKILL.md", "scripts/README.md", "references/*.md")

CHECK_CODES = tuple(f"NU{i}" for i in range(7))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读：不联网、不连设备、不改任何文件",
    "只核「文档写的数」与「实跑的数」是否一致：数字够不够（179 项是多是少）不判，那是内容问题",
    "约数与历史数字不核：project-index.md 的「约 150 个工程」、CHANGELOG.md 里当年写的数字都不算",
    "「十余项」「若干」这类中文约数不认：NU0 只认阿拉伯数字与标准中文数字（三十一、一百零五）",
    "本工具是唯一会把全部回归跑一遍的地方，所以也报「测试自己失败」（NU6）——"
    "它顺手就能看见 PASS/FAIL，扔掉等于把已经拿到的证据丢掉",
]

_CODE_DESC = {
    "NU0": "认不出或填错（类别不是「测试/样本/计数」、数字不是整数、文件不存在、表头缺列）",
    "NU1": "测试的汇总行不是标准形态（找不到「合计 N 项：PASS n / FAIL m」，或 PASS+FAIL≠合计）",
    "NU2": "文档写的测试项数与实跑不符",
    "NU3": "文档写的样本行数与 demo 实跑不符",
    "NU4": "文档点名的文件在包里找不到",
    "NU5": "文档写的结构计数（全包 N 个脚本/回归/工具/判定类/工具类）与产物不符",
    "NU6": "测试自己跑出了 FAIL 项——项数对得上也没用，那条断言没过",
}

CSV_HEADER = "类别,名称,写的,实际,结论,备注"

_DEMO = """测试,test_pwm_check.py,179,179,对得上,标准形态
测试,test_hw_diag_check.py,213,214,对不上,NU2 差 1
测试,test_profinet_map.py,71,73,对不上,NU2 差 2
测试,test_version_matrix.py,65,66,对不上,NU2 差 1
测试,test_aq_check.py,若干,191,对不上,NU0 写的不是数字
测试,test_nope.py,10,0,对不上,NU4 包里没有这个测试
样本,data_block_check.py,43,42,对不上,NU3 差 1
样本,pwm_check.py,19,19,对得上,
样本,hsc_freq_check.py,15,15,对得上,
样本,g2_hsc_port_check.py,31,31,对得上,
辅助,io_map.py,12,12,对不上,NU0 类别只有测试和样本
测试,test_exit_contract_check.py,104,104,对得上,
计数,脚本,119,123,对不上,NU5 文档里的总数过期了
"""

# ---------------------------------------------------------------- 解析


def cn2int(text: str) -> int | None:
    """「三十一」→ 31、「一百零五」→ 105、\"43\"→ 43；认不出返回 None。"""
    s = (text or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    num = 0
    for ch in s:
        if ch in CN_DIGITS:
            num = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            total += (num or 1) * CN_UNITS[ch]
            num = 0
        else:
            return None
    return total + num


def parse_summary(out: str) -> tuple[int, int, int] | None:
    """从测试输出里取 (合计, PASS, FAIL)；没有标准形态返回 None。"""
    m = CANON_RE.search(out or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def loose_summary(out: str) -> str:
    """报错时用：把输出里最像汇总行的那一行原样带出来。"""
    hits = LOOSE_RE.findall(out or "")
    if not hits:
        return "（输出里没有任何「N 项」的汇总行）"
    line = LOOSE_RE.search(out or "").group(0).strip()
    return f"实际长这样：{line}"


def crash_note(rc: int, stdout: str, stderr: str) -> str | None:
    """测试退非 0 且没印汇总行 → 说明它自己坏了，返回一句人话；否则 None。

    这是 v5.170.0 修的一处误判。以前这种情况落进 `judge_test_output` 的 NU1
    「汇总行不是标准形态」，两件事一起坏：

      ① **冤枉文档**——汇总行缺了不是文档写错了，是测试崩了；
      ② **丢了唯一的线索**——退出码与 stderr 全被扔掉，只剩「没有汇总行」，
         门禁偶发变红时无从查起（真发生过：并发跑到一半偶发一次，查不下去）。

    所以崩了要单独认，并且把退出码与 stderr 末行带出来。判据的输入里不许有
    「关于判据的讨论」是同一族教训的反面：**判据的结论里不许丢掉它自己的证据**。
    """
    if rc == 0:
        return None
    if parse_summary(stdout) is not None:
        return None
    tail = ""
    for line in reversed((stderr or stdout or "").splitlines()):
        if line.strip():
            tail = line.strip()
            break
    if len(tail) > 160:
        tail = tail[:157] + "..."
    return f"跑崩了（退 {rc}）：{tail or '没有任何输出'}"


def count_demo_rows(out: str) -> int:
    """数 demo 输出的数据行：去空行、去 # 段标题、每段第一行表头不计。"""
    n = 0
    need_header = True
    for raw in (out or "").split("\n"):
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#"):
            need_header = True
            continue
        if need_header:
            need_header = False
            continue
        n += 1
    return n


def claims_readme(text: str) -> dict[str, int]:
    """工具清单页的测试表 → {test_x.py: 项数}；没写项数的行不进表。"""
    out: dict[str, int] = {}
    for line in (text or "").split("\n"):
        m = ROW_TEST_RE.match(line)
        if not m:
            continue
        n = ROW_ITEM_RE.search(line)
        if n:
            out[m.group(1)] = int(n.group(1))
    return out


def claims_demos(text: str) -> dict[str, int]:
    """工具清单页的工具表 → {tool.py: 样本行数}；只有写了「出 N 行样本」的才进表。

    v5.125.0 之前这 63 条写在 SKILL.md 的工具 bullet 里，入口瘦身后搬到 README；
    v5.138.0 README 瘦身，又跟着明细搬到 `references/tool-catalog.md`。两次都只换了
    文件，判据（声称 vs 实跑）没丢。
    """
    out: dict[str, int] = {}
    for line in (text or "").split("\n"):
        m = ROW_TOOL_RE.match(line)
        if not m:
            continue
        d = DEMO_CLAIM_RE.search(line)
        if not d:
            continue
        v = cn2int(d.group(1))
        if v is not None:
            out[m.group(1)] = v
    return out


# ---------------------------------------------------------------- 结构计数


_TRUTH_CACHE: dict[str, int] = {}


def count_truth() -> dict[str, int]:
    """结构计数的真值，现算不写死。

    「全包几个脚本 / 几个工具 / 判定类几个」这三类数在文档里写了十几年，
    从来没人核：`map` 里写死过 119（实测已 123），`SKILL.md` 里「包内 57 个
    工具没有一条管指针」写于只有 57 个工具那版。工具一加就集体过期，而它们
    不像「测试 N 项」那样有产物自己报数，只能从目录与子命令现算。
    """
    if _TRUTH_CACHE:
        return _TRUTH_CACHE
    sys.path.insert(0, str(ROOT / "scripts"))
    import exit_contract_check as ec  # noqa: PLC0415
    scripts = sorted((ROOT / "scripts").glob("*.py"))
    stats, _ = ec.scan_dir(ROOT / "scripts")
    _TRUTH_CACHE.update({
        "脚本": len(scripts),
        "回归": len(list((ROOT / "tests").glob("test_*.py"))),
        "工具": sum(1 for p in scripts if "check" in ec.subcommands(p)),
        "判定类": stats["check"],
        "工具类": stats["tool"],
    })
    return _TRUTH_CACHE


def _clause(text: str, pos: int) -> str:
    """取 pos 所在的这一小句（按中文标点切）。

    历史措辞不能按整行找：`SKILL.md` 里同一行既有「全包 123 个脚本」这个
    当前事实，又有「原来把『文件不存在』也退 2」这个历史叙述——按行找会把
    整行跳过，等于把当前事实也放过。按小句找才分得开。
    """
    seps = "，。；！？、：\n"
    ls = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in seps:
            ls = i + 1
            break
    le = len(text)
    for i in range(pos, len(text)):
        if text[i] in seps:
            le = i
            break
    return text[ls:le]


def _is_hist(text: str, pos: int, end: int) -> bool:
    """这一处数字是不是「历史叙述」。

    往前看所在小句，再往后看 15 个字符：「写『119 个脚本』是对的，当时就是
    119」——历史词在逗号后面那一小句里，只往前切会漏。
    往后看**不能越行**：下一行开头常是「当时」「原来」，越行会把当前事实误判成历史。
    """
    le = text.find("\n", end)
    after = text[end: le if le >= 0 else len(text)][:15]
    return any(w in _clause(text, pos) or w in after for w in COUNT_HIST)


def scan_counts(rel: str, text: str) -> list[dict]:
    """从一段文本里抽结构计数。抽出来单独一个函数，是为了能拿合成文本测判据——
    真文档里不一定恰好有「包内 N 个工具」这种写法，判据会变成没人测的死代码。
    """
    out: list[dict] = []
    for m in COUNT_RE.finditer(text):
        line_no = text[:m.start()].count("\n") + 1
        ls = text.rfind("\n", 0, m.start()) + 1
        le = text.find("\n", m.start())
        line = text[ls: le if le >= 0 else len(text)]
        kind = m.group(2)
        head = text[max(0, m.start() - 8): m.start()]
        strict = kind in COUNT_ALWAYS_STRICT or any(w in head for w in COUNT_PREFIX)
        out.append({
            "doc": rel, "line": line_no, "said": int(m.group(1)),
            "kind": kind, "strict": strict,
            "hist": _is_hist(text, m.start(), m.end()),
            "text": line.strip()[:110],
        })
    # 倒序写法：「工具类 23 个」。四类都是总数含义，一律严格（不判子集口径）。
    for m in COUNT_RE_REV.finditer(text):
        # 已经按顺序写法收过的同一处，不要重复记两遍
        if any(o["line"] == text[:m.start()].count("\n") + 1 and o["kind"] == m.group(1)
               for o in out):
            continue
        line_no = text[:m.start()].count("\n") + 1
        ls = text.rfind("\n", 0, m.start()) + 1
        le = text.find("\n", m.start())
        line = text[ls: le if le >= 0 else len(text)]
        out.append({
            "doc": rel, "line": line_no, "said": int(m.group(2)),
            "kind": m.group(1), "strict": True,
            "hist": _is_hist(text, m.start(), m.end()),
            "text": line.strip()[:110],
        })
    return out


def count_claims() -> list[dict]:
    """扫文档里的结构计数。返回 [{doc, line, said, kind, strict, hist}]。

    strict：这一处能不能机械判。`N 个脚本/回归/判定类/工具类` 只有总数含义，
    一律严格；`N 个工具` 还可能是「这 N 个工具都是这么写的」这种子集，
    必须带「全包/本包/包内」才严格，否则只进台账当疑点。
    hist：同一小句（或紧随其后 15 字符）有「当时/上一版/原来」这类措辞，
    说的是历史，不判。
    """
    out: list[dict] = []
    for pat in COUNT_DOCS:
        for p in sorted(ROOT.glob(pat)):
            text = p.read_text(encoding="utf-8", errors="replace")
            out.extend(scan_counts(p.relative_to(ROOT).as_posix(), text))
    return out


def judge_counts(claims: list[dict] | None = None) -> tuple[list[dict], list[str], dict]:
    """只判 strict 且非历史的那些；其余进台账（counts）当疑点，不报错。"""
    truth = count_truth()
    claims = count_claims() if claims is None else claims
    findings: list[dict] = []
    stats = {"claims": len(claims), "strict": 0, "judged": 0, "skipped": 0}
    for c in claims:
        if c["strict"]:
            stats["strict"] += 1
        if c["hist"]:
            stats["skipped"] += 1
            continue
        if not c["strict"]:
            continue
        stats["judged"] += 1
        real = truth.get(c["kind"])
        if real is not None and c["said"] != real:
            findings.append({
                "code": "NU5", "kind": KIND_COUNT, "name": f"{c['doc']}:{c['line']}",
                "said": c["said"], "real": real,
                "msg": f"{c['doc']}:{c['line']} 写「{c['said']} 个{c['kind']}」，"
                       f"实际 {real} 个（差 {abs(c['said'] - real)}）",
            })
    return findings, [], stats


# ---------------------------------------------------------------- 判据


def judge_row(row: dict[str, str]) -> list[tuple[str, str]]:
    """核对一行台账。返回 [(码, 说明)]，按码号从小到大。"""
    kind = (row.get("类别") or "").strip()
    name = (row.get("名称") or "").strip()
    said_raw = (row.get("写的") or "").strip()
    real_raw = (row.get("实际") or "").strip()
    tag = f"{name}" if name else "（名字空着）"

    out: list[tuple[str, str]] = []
    if not name:
        out.append(("NU0", "名称这一列空着，这一行不知道该核谁"))
    if kind not in KINDS:
        out.append(("NU0", f"{tag}：类别写的是「{kind or '空'}」，"
                           f"只有「{'」「'.join(KINDS)}」三种"))
    said = cn2int(said_raw)
    if said is None:
        out.append(("NU0", f"{tag}：写的这一列是「{said_raw or '空'}」，不是整数"))
    real = cn2int(real_raw)
    if real is None:
        out.append(("NU0", f"{tag}：实际这一列是「{real_raw or '空'}」，不是整数"))
    if out:
        return out

    if kind == KIND_TEST:
        path = ROOT / "tests" / name
        if not path.is_file():
            out.append(("NU4", f"{tag}：tests/ 下没有这个文件"))
        elif said != real:
            out.append(("NU2", f"{tag}：文档写 {said} 项，实跑 {real} 项（差 {abs(said - real)}）"))
    elif kind == KIND_COUNT:
        # 计数行的「实际」不靠人填：真值现算。填的与现算不符，也是 NU5
        truth = count_truth()
        if name not in truth:
            out.append(("NU0", f"{tag}：计数的名称只有 {'/'.join(truth)} 四种"))
        else:
            want = truth[name]
            if real != want:
                out.append(("NU5", f"{tag}：实际这一列填 {real}，现算 {want}"
                                   f"（差 {abs(real - want)}）"))
            elif said != want:
                out.append(("NU5", f"{tag}：文档写 {said} 个，实际 {want} 个"
                                   f"（差 {abs(said - want)}）"))
    else:
        path = ROOT / "scripts" / name
        if not path.is_file():
            out.append(("NU4", f"{tag}：scripts/ 下没有这个工具"))
        elif said != real:
            out.append(("NU3", f"{tag}：文档写 {said} 行样本，demo 实跑 {real} 行（差 {abs(said - real)}）"))
    return out


def run_test(name: str, timeout: float = 300.0) -> tuple[str, str | None]:
    """跑一个测试，返回 (输出, 错误说明)。

    错误说明只在「拿不到判断」时给：超时、起不来、**跑崩了**。第三种由
    `crash_note` 认（退非 0 且没印汇总行）——它不该被当成「汇总行不合标准」，
    详见那个函数的说明。
    """
    path = ROOT / "tests" / name
    try:
        r = subprocess.run([sys.executable, str(path)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return "", f"跑超时（>{timeout:g} 秒）"
    except OSError as exc:
        return "", f"起不来：{type(exc).__name__}: {exc}"
    out = (r.stdout or "") + (r.stderr or "")
    note = crash_note(r.returncode, r.stdout or "", r.stderr or "")
    return out, note


def run_demo(name: str, timeout: float = 60.0) -> tuple[str, str | None]:
    path = ROOT / "scripts" / name
    try:
        r = subprocess.run([sys.executable, str(path), "demo"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return "", f"跑超时（>{timeout:g} 秒）"
    except OSError as exc:
        return "", f"起不来：{type(exc).__name__}: {exc}"
    if r.returncode != 0:
        return (r.stdout or "") + (r.stderr or ""), f"demo 退 {r.returncode}"
    return (r.stdout or "") + (r.stderr or ""), None


def first_fail(out: str) -> str:
    """取第一条 `[FAIL] ...` 行，截到 120 字。没有就返回空串。

    报失败必须带上那一条——只写「有 1 项失败」，用户还得自己再跑一遍才知道是哪条。
    """
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[FAIL]"):
            return s if len(s) <= 120 else s[:117] + "..."
    return ""


def judge_test_output(name: str, said: int, out: str) -> list[dict]:
    """拿一次测试的真实输出与文档写的项数对账。NU1 只可能从这里出来。"""
    got = parse_summary(out)
    if got is None:
        return [{"code": "NU1", "severity": SEVERITY["NU1"], "kind": KIND_TEST, "name": name,
                 "said": said, "real": None,
                 "msg": f"{name}：汇总行不是标准形态，{loose_summary(out)}"}]
    total, passed, failed = got
    if passed + failed != total:
        return [{"code": "NU1", "severity": SEVERITY["NU1"], "kind": KIND_TEST, "name": name,
                 "said": said, "real": total,
                 "msg": f"{name}：合计 {total} 项，但 PASS {passed} + "
                        f"FAIL {failed} 不等于合计"}]
    if failed:
        head = first_fail(out)
        return [{"code": "NU6", "severity": SEVERITY["NU6"], "kind": KIND_TEST, "name": name,
                 "said": total, "real": passed,
                 "msg": f"{name}：实跑 {total} 项里有 {failed} 项失败"
                        + (f"，第一条是「{head}」" if head else "（输出里没找到 [FAIL] 行）")}]
    if said != total:
        return [{"code": "NU2", "severity": SEVERITY["NU2"], "kind": KIND_TEST, "name": name,
                 "said": said, "real": total,
                 "msg": f"{name}：清单页写 {said} 项，"
                        f"实跑 {total} 项（差 {abs(said - total)}）"}]
    return []


def _run_all(names: list[str], fn, jobs: int) -> list[tuple]:
    """按 names 的原顺序返回 fn 的结果。

    并发只改「谁先跑」，不改「谁先报」——`Executor.map` 按输入顺序返回，
    输出与串行逐字节一致；判据与结论都在拿到全部结果之后才按原顺序算。
    jobs <= 1 时纯串行，用来复现与对拍。
    """
    if jobs <= 1 or len(names) <= 1:
        return [fn(n) for n in names]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(jobs, len(names))) as ex:
        return list(ex.map(fn, names))


def verify(want_tests: bool = True, want_demos: bool = True,
           only: list[str] | None = None,
           want_counts: bool = True,
           jobs: int = 0) -> tuple[list[dict], list[str], dict]:
    """真跑一遍并比对。返回 (findings, blind, stats)。"""
    findings: list[dict] = []
    blind: list[str] = []
    stats = {"rows": 0, "tests": 0, "demos": 0, "counts": 0}
    only_set = set(only or [])
    jobs = jobs if jobs > 0 else DEFAULT_JOBS

    # 结构计数不用跑任何东西，现算即可；--only 时不核（它按名字筛，计数没有名字）
    if want_counts and not only_set:
        cf, _, cstats = judge_counts()
        findings.extend(cf)
        stats["counts"] = cstats["judged"]
        stats["rows"] += cstats["judged"]

    if want_tests:
        claims = claims_readme(ROW_DOC.read_text(encoding="utf-8"))
        names = [n for n in sorted(claims) if not (only_set and n not in only_set)]
        stats["rows"] += len(names)
        stats["tests"] += len(names)
        for name, (out, err) in zip(names, _run_all(names, run_test, jobs)):
            if err:
                blind.append(f"{name}：{err}")
                continue
            findings.extend(judge_test_output(name, claims[name], out))

    if want_demos:
        claims = claims_demos(ROW_DOC.read_text(encoding="utf-8"))
        names = [n for n in sorted(claims) if not (only_set and n not in only_set)]
        stats["rows"] += len(names)
        stats["demos"] += len(names)
        for name, (out, err) in zip(names, _run_all(names, run_demo, jobs)):
            if err:
                blind.append(f"{name}：{err}")
                continue
            rows = count_demo_rows(out)
            if claims[name] != rows:
                findings.append({"code": "NU3", "kind": KIND_DEMO, "name": name,
                                 "said": claims[name], "real": rows,
                                 "msg": f"{name}：清单页写 {claims[name]} 行样本，"
                                        f"demo 实跑 {rows} 行（差 {abs(claims[name] - rows)}）"})

    return findings, blind, stats


# ---------------------------------------------------------------- 文本


def _map_text() -> str:
    out = ["文档里的数字：谁写、谁产生、怎么核", ""]
    out.append("五类数字（本工具核前三类，后两类归别的页）")
    out.append("  ① 测试项数     写在 references/tool-catalog.md「N 项」   ← 由测试自己跑出来")
    out.append("  ② 样本行数     写在工具清单页「出 N 行样本」        ← 由工具 demo 跑出来")
    out.append("  ③ 结构计数     写在文档里「全包 N 个脚本/工具」       ← 从 scripts/ 与子命令现算")
    out.append("  ④ 检查码个数   写在参考页的码表与「N 条码」           ← 归各页自己的回归")
    out.append("  ⑤ 手册/版本号  写在参考页的硬数据                    ← 归 doc-xref 与各页回归")
    out.append("")
    out.append("为什么核这三类")
    out.append("  · 它们都由「跑一次」或「数一遍」得出，能自动对账，不靠人读")
    out.append("  · 又都是最容易被顺手写死、产物一变就成假话的四种")
    out.append("")
    out.append("结构计数怎么判（唯一有歧义的是「N 个工具」）")
    out.append("  · 「N 个脚本 / N 个回归 / N 个判定类 / N 个工具类」只有总数含义 → 一律严格判")
    out.append("  · 「N 个工具」还可能是子集（「这九十六个工具都是这么写的」）")
    out.append("    → 只有带「全包 / 本包 / 包内」才严格判，其余进 counts 台账当疑点")
    out.append("  · 同一行有「当时 / 上一版 / 原来」这类措辞 → 说的是历史，不判")
    out.append("")
    out.append("标准汇总行（清单页里写了项数的测试都必须长这样）")
    out.append("  合计 179 项：PASS 179 / FAIL 0")
    out.append("  允许行尾补一句括号说明（如「（跳过 1 项）」），不允许换说法")
    out.append("")
    out.append("七条码 NU0–NU6：NU0 认不出、NU1 汇总行不合标准、NU2 项数不符、")
    out.append("  NU3 样本行数不符、NU4 文档点名的文件不存在、NU5 结构计数不符、")
    out.append("  NU6 测试自己跑出了 FAIL 项")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _paths_text() -> str:
    out = ["数字是怎么变成假话的", ""]
    out.append("  ① 产物变了：给测试加了 3 条断言，合计从 210 变 213")
    out.append("     → 测试自己知道新数字，清单页不知道")
    out.append("  ② 文档没改：清单页还写着 210")
    out.append("     → 读的人以为这版没加东西，或者以为加了没测")
    out.append("  ③ 没人核：全量回归只看「失败 0」，不看「合计几项」")
    out.append("     → 漂移能活很多版，实测最长的一处活了 3 版")
    out.append("")
    out.append("  三步里最容易补的是第 ③ 步：让「合计几项」也进对账。")
    out.append("  第 ① 步不该补——测试项数本来就该跟着断言走。")
    out.append("")
    out.append("  本工具核 ① 与 ②：跑一次、比一次。第 ③ 步靠人记得跑它。")
    out.append("")
    out.append("  结构计数（③）是同一件事的另一种：不用跑，数一遍就够。")
    out.append("  但它过期得更彻底——工具一加，文档里所有「全包 N 个工具」同时变成假话，")
    out.append("  而它们散在 SKILL、清单页、参考页里，靠人记着改是改不全的。")
    out.append("  实测这一版量出 11 处过期，最长的一处从 57 个工具那版活到现在。")
    return "\n".join(out)


def _demo_text() -> str:
    return CSV_HEADER + "\n" + _DEMO


def _claims_text(json_out: bool) -> str:
    tests = claims_readme(ROW_DOC.read_text(encoding="utf-8"))
    demos = claims_demos(ROW_DOC.read_text(encoding="utf-8"))
    counts = count_claims()
    truth = count_truth()
    if json_out:
        return json.dumps({"tests": tests, "demos": demos,
                           "counts": counts, "truth": truth, "boundary": BOUNDARY},
                          ensure_ascii=False, indent=2)
    out = [f"清单页的测试表：{len(tests)} 行写了项数",
           f"清单页的工具表：{len(demos)} 个工具写了样本行数",
           f"文档里的结构计数：{len(counts)} 处（严格 {sum(1 for c in counts if c['strict'])}"
           f" / 疑点 {sum(1 for c in counts if not c['strict'])}"
           f" / 历史 {sum(1 for c in counts if c['hist'])}）", ""]
    out.append("写了项数的测试（前 8 个）")
    for name in sorted(tests)[:8]:
        out.append(f"  {name:<34s}{tests[name]:>5d} 项")
    out.append("")
    out.append("写了样本行数的工具（前 8 个）")
    for name in sorted(demos)[:8]:
        out.append(f"  {name:<34s}{demos[name]:>5d} 行")
    out.append("")
    out.append("结构计数的真值（现算，不写死）")
    for k, v in truth.items():
        out.append(f"  {k:<8s}{v:>5d}")
    return "\n".join(out)


def _counts_text(json_out: bool, only_bad: bool = False) -> str:
    """结构计数台账：把每一处「N 个工具」都摆出来，标清楚为什么判/不判。"""
    claims = count_claims()
    truth = count_truth()
    rows = []
    for c in claims:
        real = truth.get(c["kind"])
        if c["hist"]:
            verdict = "历史跳过"
        elif not c["strict"]:
            verdict = "疑点（子集口径，没判）"
        elif real is None:
            verdict = "认不出"
        elif c["said"] == real:
            verdict = "对得上"
        else:
            verdict = "过期"
        rows.append({**c, "real": real, "verdict": verdict})
    if json_out:
        return json.dumps({"truth": truth, "claims": rows, "boundary": BOUNDARY}, ensure_ascii=False, indent=2)
    bad = [r for r in rows if r["verdict"] == "过期"]
    shown = bad if only_bad else rows
    head = (f"结构计数 {len(rows)} 处：过期 {len(bad)}"
            f" / 对得上 {sum(1 for r in rows if r['verdict'] == '对得上')}"
            f" / 疑点 {sum(1 for r in rows if r['verdict'].startswith('疑点'))}"
            f" / 历史 {sum(1 for r in rows if r['verdict'] == '历史跳过')}")
    out = [head, "", "真值：" + "、".join(f"{k} {v}" for k, v in truth.items()), ""]
    for r in shown:
        out.append(f"  [{r['verdict']}] {r['doc']}:{r['line']} "
                   f"「{r['said']} 个{r['kind']}」真值 {r['real']}")
    if bad and only_bad:
        out.append("")
        out.append("这四类词（脚本/回归/判定类/工具类）只有总数含义，一律严格判；")
        out.append("「N 个工具」还可能是子集，只有带「全包/本包/包内」才严格判。")
    return "\n".join(out)


def _render(findings: list[dict], blind: list[str], stats: dict) -> str:
    head = (f"核对 {stats['rows']} 行（测试 {stats['tests']} 行 / "
            f"样本 {stats['demos']} 行 / 计数 {stats.get('counts', 0)} 行），"
            f"问题 {len(findings)} 条")
    if blind:
        head += f"，没查出问题但判不了 {len(blind)} 条"
    out = [head]
    if findings:
        out.append("")
        out.append("问题：")
        for f in sorted(findings, key=lambda x: SEVERITY_ORDER[SEVERITY[x["code"]]]):
            out.append(f"  [{SEVERITY[f['code']]}] {f['code']} {f['msg']}")
    if blind:
        out.append("")
        out.append("判不了的（不是通过，是没依据）：")
        for b in blind:
            out.append(f"  · {b}")
    if not findings and not blind:
        out.append("")
        out.append("没发现问题：文档里的数字与产物对得上。")
    return "\n".join(out)


# ---------------------------------------------------------------- 主流程


def load_rows(path: Path) -> tuple[list[dict], str | None]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return [], "这个文件既不是 UTF-8 也不是 GBK，读不出来"
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return [], "表里一行数据都没有"
    need = ("类别", "名称", "写的", "实际")
    head = rows[0].keys()
    missing = [c for c in need if c not in head]
    if missing:
        return [], f"表头缺列：{'、'.join(missing)}（要有 {CSV_HEADER}）"
    return rows, None


def check_rows(rows: list[dict]) -> tuple[list[dict], list[str], dict]:
    findings: list[dict] = []
    blind: list[str] = []
    stats = {"rows": len(rows), "tests": 0, "demos": 0, "counts": 0}
    for i, row in enumerate(rows, start=1):
        kind = (row.get("类别") or "").strip()
        if kind == KIND_TEST:
            stats["tests"] += 1
        elif kind == KIND_DEMO:
            stats["demos"] += 1
        elif kind == KIND_COUNT:
            stats["counts"] += 1
        for code, msg in judge_row(row):
            findings.append({"code": code, "severity": SEVERITY[code],
                              "msg": f"第 {i} 行 {msg}"})
    return findings, blind, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="文档数字与产物对账（离线只读）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("map", help="印四类数字、结构计数的判据、六条码")
    sub.add_parser("paths", help="印数字是怎么变成假话的")
    sub.add_parser("demo", help="输出样本台账 CSV")

    p_claims = sub.add_parser("claims", help="只抽文档里写了哪些数字，不跑任何东西")
    p_claims.add_argument("--json", action="store_true")

    p_cnt = sub.add_parser("counts", help="结构计数台账：每处「N 个工具」摆出来标结论")
    p_cnt.add_argument("--bad", action="store_true", help="只看过期的")
    p_cnt.add_argument("--json", action="store_true")

    p_ver = sub.add_parser("verify", help="真跑一遍测试与 demo，比对文档里的数字")
    p_ver.add_argument("--tests", action="store_true", help="只核测试项数")
    p_ver.add_argument("--demos", action="store_true", help="只核样本行数")
    p_ver.add_argument("--no-counts", action="store_true", help="不核结构计数（默认核）")
    p_ver.add_argument("--only", nargs="*", default=None, help="只核这几个名字")
    p_ver.add_argument("--jobs", type=int, default=0, metavar="N",
                       help="并发跑几个子进程（0=按 CPU 自动，1=串行；结果顺序不受影响）")
    p_ver.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check", help="核对一张台账 CSV")
    p_chk.add_argument("csv", help="台账 CSV（类别、名称、写的、实际）")
    p_chk.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "map":
        print(_map_text())
        return 0
    if a.cmd == "paths":
        print(_paths_text())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(_demo_text())
        return 0
    if a.cmd == "claims":
        print(_claims_text(a.json))
        return 0
    if a.cmd == "counts":
        print(_counts_text(a.json, a.bad))
        bad = [c for c in count_claims()
               if not c["hist"] and c["strict"]
               and count_truth().get(c["kind"]) not in (None, c["said"])]
        return 1 if bad else 0

    if a.cmd == "verify":
        if a.jobs < 0:
            print(f"[输入错] --jobs 要 ≥0（0 表示按 CPU 自动），收到 {a.jobs}",
                  file=sys.stderr)
            return 3
        want_tests = a.tests or not (a.tests or a.demos)
        want_demos = a.demos or not (a.tests or a.demos)
        findings, blind, stats = verify(want_tests, want_demos, a.only,
                                        want_counts=not a.no_counts, jobs=a.jobs)
        if a.json:
            print(json.dumps({"findings": findings, "blind": blind,
                              "codes": {c: SEVERITY[c] for c in CHECK_CODES}, "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(_render(findings, blind, stats))
        if findings:
            return 1
        if blind:
            return 2
        return 0

    path = Path(a.csv)
    if not path.is_file():
        print(f"不是文件：{path}（这个子命令要的是 .csv，不是目录）", file=sys.stderr)
        return 3
    rows, err = load_rows(path)
    if err:
        print(f"[输入错] {err}", file=sys.stderr)
        return 3
    findings, blind, stats = check_rows(rows)
    if a.json:
        print(json.dumps({"stats": stats, "findings": findings, "blind": blind, "boundary": BOUNDARY},
                         ensure_ascii=False, indent=2))
    else:
        print(_render(findings, blind, stats))
    if findings:
        return 1
    if blind:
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
