#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""package_check.py — 发布前合规自检（十一项）。

C1 单顶层目录        zip 解包后只能有一个顶层目录
C2 跨文件相对引用    md 里 references/scripts/evals 的相对路径必须存在
C3 机器特定绝对路径  代码/脚本里写死的盘符路径（历史记录白名单）
C4 版本号一致        SKILL.md frontmatter version 合法
C5 frontmatter       YAML 可解析，含 name/description/version；description ≤1200 字符且不带 markdown 粗体
C6 路由资源齐全      SKILL.md 提到的 md 文件都在
C7 目录层级           除白名单外路径层级 ≤ 2
C8 工具依赖齐全      smart200ctl 与 lint/rules 三件套齐全，批量扫描依赖也在
C9 脚本语法合法      所有 .py 可被 Python 编译（不执行）
C10 回归资产齐全     golden runner + 声明的 .stl 样本 + 各 test_*.py 与 version_check/version-matrix 齐全（只查存在，不执行）
C11 行尾与 BOM       源码与数据文件必须纯 LF、不带 BOM（参考页有意混用，不在此条管辖内）

用法：python scripts/package_check.py [--zip <path.zip>] [--json]
退出码：0 全合规；1 有违规。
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
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent

# 历史/文档类白名单：这些文件里的绝对路径是现场记录或示例，不是代码依赖。
ABS_WHITELIST = {
    "references/official-resources.md",
    "references/project-index.md",
    "references/pitfalls.md",
    "references/learning-path.md",
    "references/evidence-ledger.md",
    "CHANGELOG.md",
}
# C2 白名单：CHANGELOG 记录"修掉了哪个失效引用"时必须原样引用旧路径，属历史记录。
REF_WHITELIST = {"CHANGELOG.md"}
ABS_PATTERN = re.compile(r"[A-Za-z]:\\{1,2}[^\s\"'<>`]{3,}")
REF_PATTERN = re.compile(r"(?:references|scripts|evals|skills)/[A-Za-z0-9_\-./]+\.md")
# C2 的第二个缺口：文档里点了名的 .py 必须真在包里（只查 .md 路径查不到这种）。
PY_REF_PATTERN = re.compile(r"`([A-Za-z0-9_]+\.py)`")
# 文档里会提到「别处的 .py」：外部 GitHub 仓库的文件名，以及另立的原型项目
# smart200-lint/ 里的脚本。按名字登记，不按文件白名单——这样同一页里真出现
# 悬空的 g2_xxx_check.py 照样抓得到。
PY_REF_FOREIGN = {
    "200smart.py",          # kevensun/s7-200smart 仓库里的脚本
    "stlcheck.py",          # smart200-lint 原型 0.1.0 的 linter
    "run_tests.py",         # 原型的测试入口
    "crosscheck_engine.py",  # 原型的真实引擎交叉核对
    "real_project_sweep.py",  # 原型的全库扫描（已随包落地为 sweep_projects.py）
    "m001_engine_check.py",  # 原型的 M001 一手核实
    "container.py",          # 原型的 V2 解包模块
}

# 正则里的 `\s`、`\d` 会被 ABS_PATTERN 误当成盘符路径（`n:\s*(.+)$`），按 TIA 包的做法排除。
_META = set("*+?([{|^$.)")
_ESCAPES = set("sSdDwWbBnrtfvZaA")


def looks_like_regex(text: str) -> bool:
    # 在整行任意位置找 `\s` / `\d` 这类转义（不只行首）
    return any(
        m.group(1) in _ESCAPES and m.group(2) in _META
        for m in re.finditer(r"[A-Za-z]:\\{1,2}([A-Za-z])(.)", text)
    )


def is_cache_file(rel: str) -> bool:
    """缓存与字节码：`__pycache__/x.cpython-311.pyc` 这类。"""
    parts = Path(rel).parts
    return any(p in CACHE_DIRS for p in parts) or rel.endswith(CACHE_SUFFIX)


def read_map(root: Path) -> dict[str, str]:
    """读整个包（相对路径 → 文本）。缓存目录与 .pyc **不计入**。

    为什么忽略：用户交的常常是工作目录，里面带 4 个 `__pycache__`、128 个 `.pyc`。
    这些不是包内容，扫进来只会让 C7（目录层级）与体量统计虚高，甚至把
    `.pyc` 当 `.py` 去编译。
    """
    out = {}
    for f in root.rglob("*"):
        if not f.is_file():
            continue
        rel = f.relative_to(root).as_posix()
        if is_cache_file(rel):
            continue
        out[rel] = f.read_bytes().decode("utf-8-sig", errors="replace")
    return out


def count_cache_files(root: Path) -> int:
    return sum(1 for f in root.rglob("*") if f.is_file()
               and is_cache_file(f.relative_to(root).as_posix()))


def budget_report(root: Path) -> list[dict]:
    """体量预算视图：每个文件写了多少字符、预算多少、差多少、超在哪。"""
    rows = []
    for rel, limit in SIZE_BUDGET.items():
        p = root / rel
        if not p.is_file():
            rows.append({"file": rel, "chars": None, "budget": limit,
                         "over": None, "msg": "文件不存在", "note": []})
            continue
        text = p.read_bytes().decode("utf-8-sig", errors="replace")
        # 统一换行再数：仓库里是 CRLF，读者看到的是 LF。不统一的话同一份文档
        # 会数出两个数（452,834 与 440,234），预算阈值就没法定。
        n = len(text.replace("\r\n", "\n"))
        over = max(0, n - limit)
        rows.append({"file": rel, "chars": n, "budget": limit,
                     "over": over,
                     "note": list(BUDGET_NOTE.get(rel, [])) if over else []})
    return rows


# description 是每次会话都进上下文的路由信号。官方 skill 规范给的是
# 「metadata（name + description）约 100 words」；本包 v5.123.0 之前是 28,109 字符、
# 1,395 个数字——一版一版往描述里堆关键词堆出来的。上限按实测定：
# 520 字符能点名 30 个领域且 168 条负例 0 误命中，留一倍余量取 1200。
DESC_MAX = 1200

# v5.124.0 只卡了 `description:` 一个字段，结果 `description_zh:` 一路涨到 6,254 字符
# 没人管——它同样是 metadata。现在所有 `description*` 字段一起卡。
#
# SKILL.md 全文上限。官方 skill 规范说正文「<500 lines ideal」，按每行平均 120 字符
# 折算就是 60,000——那是「不违反规范」的线，不是「够瘦」的线。
# 三次瘦身：v5.124.0 之前 122,240 字符（砍掉 110 条工具 bullet 与路由表括号里的判据
# 摘要，两块在 references/ 里都有完整副本）→ 33,569；v5.139.0 把两张索引表搬成独立页
# → 6,246。现在按方案 §4.1 的目标收紧到 10,000：入口只放处方（开工第一步 / 使用原则 /
# 19 条铁律 / 两个学习法 / 边界 / 8 条速查）+ 三行指针，留约 3,700 余量给这几节长大。
# 不继续用 60,000 的理由很直接：那个门禁在 33,569 时从来没响过，等于没有。
SKILL_MAX = 10000

# 体量预算：交文件夹时最容易夹带的三样东西。zip 本身是干净的（build_zip 排除），
# 但用户常常直接把工作目录打包发人，于是 __pycache__ 与 .pyc 一起走。
# 这里只在 `--budget` 视图里报数，不挡 `check`：预算超了是「该瘦身」，
# 不是「包坏了」，两者混成一个退出码会让门禁失去意义。
SIZE_BUDGET = {
    "SKILL.md": 10000,          # 入口只留处方与三行指针，索引与细节都在 references/
    "scripts/README.md": 30000,  # 由各脚本 --help 生成，别手写
    "CHANGELOG.md": 200000,     # 旧版本段落该归档到 _归档/
}

# 超预算时把「超的是什么」说清。不改阈值：改阈值等于把尺子锯短，
# 而这里要回答的是「这十几万字符是什么、要降下去得动哪几处」。
# 说不清的欠账才会一直欠着——v5.136.0 之前 `--budget` 只打一个「超 162533」，
# 既不知道超在哪，也不知道能不能降。
#
# v5.137.0 这里写过一条 `scripts/README.md` 的说明：指出 146,027 字符的第四列
# 「依赖 / 边界」同时是 NU2 / NU3 / DX6 的取数处，降到 30,000 必须先把明细迁页。
# v5.138.0 就照那条说明迁了（明细 → `references/tool-catalog.md`，三处取数一起改），
# 迁完 README 只剩 1,546 字符，那条说明已经不成立，删掉——预算说明跟着事实走，
# 不留过期解释。机制留着：下次谁超了，在这里写清「超在哪、要降得动哪几处」。
BUDGET_NOTE = {}

# 缓存与字节码：交文件夹时带进去的垃圾，不是包内容
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache"}
CACHE_SUFFIX = (".pyc", ".pyo")


def desc_issues(desc: str, field: str = "description") -> list[str]:
    """description 的体量与形态。单独成函数是为了测试能直接喂样本。"""
    out: list[str] = []
    if len(desc) > DESC_MAX:
        out.append(f"{field} {len(desc)} 字符，超过上限 {DESC_MAX}"
                   f"（它是每次会话都进上下文的路由信号，细节放 references/）")
    if "**" in desc:
        out.append("description 里有 markdown 粗体（YAML 里的路由信号不需要排版）")
    return out


def check(root: Path) -> list[dict]:
    issues: list[dict] = []
    files = read_map(root)

    # C5 / C4 frontmatter
    sk = files.get("SKILL.md", "")
    if not sk.startswith("---"):
        issues.append({"id": "C5", "file": "SKILL.md", "msg": "frontmatter 缺失"})
    else:
        head = sk.split("---", 2)[1]
        for key in ("name:", "description:", "version:"):
            if not re.search(rf"^{key}", head, re.M):
                issues.append({"id": "C5", "file": "SKILL.md", "msg": f"frontmatter 缺 {key}"})
        dm = re.finditer(r"^(description[a-z_]*):\s*(.+)$", head, re.M)
        for m1 in dm:
            for msg in desc_issues(m1.group(2).strip(), m1.group(1)):
                issues.append({"id": "C5", "file": "SKILL.md", "msg": msg})
        if len(sk) > SKILL_MAX:
            issues.append({"id": "C5", "file": "SKILL.md",
                           "msg": f"SKILL.md {len(sk)} 字符，超过上限 {SKILL_MAX}"
                                  f"（正文细节放 references/，入口只留路由与索引）"})
        m = re.search(r"^version:\s*([0-9]+\.[0-9]+\.[0-9]+)", head, re.M)
        if not m:
            issues.append({"id": "C4", "file": "SKILL.md", "msg": "version 非语义化版本"})
        else:
            # 光看格式不够：v5.71.0 就漏改过 version（写成 5.70.0），
            # 而 C4 只查格式，于是门禁全绿、包名却对不上。
            # 这里把 SKILL.md 的 version 与 CHANGELOG 最新一段钉在一起。
            ch = files.get("CHANGELOG.md", "")
            top = re.search(r"^##\s*\[([0-9]+\.[0-9]+\.[0-9]+)\]", ch, re.M)
            if not top:
                issues.append({"id": "C4", "file": "CHANGELOG.md",
                               "msg": "找不到「## [x.y.z]」形式的最新版本段"})
            elif top.group(1) != m.group(1):
                issues.append({"id": "C4", "file": "SKILL.md",
                               "msg": f"version {m.group(1)} 与 CHANGELOG 最新段 "
                                      f"{top.group(1)} 不一致"})

    # C2 相对引用
    for name, text in files.items():
        if not name.endswith(".md"):
            continue
        for ref in set(REF_PATTERN.findall(text)):
            if ref in files or name in REF_WHITELIST:
                continue
            if ref not in files:
                issues.append({"id": "C2", "file": name, "msg": f"引用不存在：{ref}"})

    # C2 续：md 里点了名的工具文件必须存在。
    # v5.73.0 的 references/g2-probe.md 写过「回零 → g2_home_check.py」，
    # 而那个工具当时不存在，REF_PATTERN 只查 .md 路径、抓不到这种。
    py_names = {Path(n).name for n in files if n.endswith(".py")}
    for name, text in files.items():
        if not name.endswith(".md") or name == "CHANGELOG.md":
            continue
        for ref in sorted(set(PY_REF_PATTERN.findall(text))):
            if ref in py_names or ref in PY_REF_FOREIGN:
                continue
            issues.append({"id": "C2", "file": name,
                           "msg": f"引用的工具不存在：{ref}"})

    # C6 路由资源齐全：`SKILL.md` 里提到的 md 必须都在包里。
    #
    # 这一条原先**只有声明没有实现**——头部写着「C6 路由资源齐全」，代码里从来
    # 没发出过一个 C6。幽灵判据比没有判据更坏：读者看头部以为有人看着。
    # 而 C2 补不上这个缝：它只认带 `references/` 前缀的写法，`SKILL.md` 正文里
    # `tool-catalog.md` 这种裸名字它一个字都抓不到（实测 12 处提及里 10 处带前缀、
    # 2 处是裸名字）。裸名字按文件名在包内解析，重名也算找到——判的是「这个文件
    # 还在不在」，不是「它该在哪个目录」。
    #
    # **只管 `SKILL.md`，不管另外 132 页**。不是漏了，是量过：`references/*.md`
    # 里共有 732 处裸 md 提及，其中 30 处按文件名在包内找不到——而那 30 处
    # **全是合法的**：外部仓库的文件（`doc/API.md`、`LICENSE.md`、`NOTICE.md`、
    # 上游的 `Symbol Table.md`）、举例用的假名（`xxx.md`、`b_x.md`）、CLI 的输出
    # 参数（`report.md`）。要把这 30 处判对，只能靠人读上下文分辨「包内引用」与
    # 「外部引用」——写进判据就是「某条件下跳过」那种永远为真的分支（5.157.0 的
    # `or` 分支就是这么烂的）。所以边界停在这里：入口点到的页必须都在，页与页
    # 之间的裸名字归人读。
    sk_md = files.get("SKILL.md", "")
    _by_name: dict[str, list[str]] = {}
    for _n in files:
        if _n.endswith(".md"):
            _by_name.setdefault(Path(_n).name, []).append(_n)
    for _m in sorted(set(re.findall(r"[A-Za-z0-9_\-./]*[A-Za-z0-9_\-]\.md", sk_md))):
        if _m in files or (_m != "SKILL.md" and "/" not in _m and _m in _by_name):
            continue
        issues.append({"id": "C6", "file": "SKILL.md",
                       "msg": f"提到的 md 不在包里：{_m}"})

    # C3 机器绝对路径
    for name, text in files.items():
        if name in ABS_WHITELIST:
            continue
        if name.endswith((".py", ".json")):
            for line in text.splitlines():
                if ABS_PATTERN.search(line) and not looks_like_regex(line) and "DEFAULT_ROOT" not in line:
                    issues.append({"id": "C3", "file": name, "msg": "写死机器绝对路径"})
                    break

    # C3 续：frontmatter 里的绝对路径。
    # description 是**每次会话都进上下文**的路由信号，写进 `D:/PLC/smart200/` 这种
    # 本机路径，换台机器就是一句废话；而旧版 C3 只看 .py/.json，抓不到 YAML。
    # 只扫 frontmatter，不扫正文——正文里的历史路径（"当时在 D:/… 下复现"）是叙述，不判。
    sk_text = files.get("SKILL.md", "")
    if sk_text.startswith("---"):
        head = sk_text.split("---", 2)[1]
        for line in head.splitlines():
            if ABS_PATTERN.search(line) and not looks_like_regex(line):
                issues.append({"id": "C3", "file": "SKILL.md",
                               "msg": f"frontmatter 写死机器绝对路径：{line.strip()[:60]}"})

    # C7 目录层级（排除白名单里提到的历史路径文本）
    for name in files:
        depth = len(Path(name).parts)
        if depth > 2 and not name.startswith(("references/", "scripts/", "evals/",
                                              "skills/", "tests/fixtures/")):
            issues.append({"id": "C7", "file": name, "msg": "目录层级超过两级"})

    # C8 工具依赖：随包发布的 CLI 不能缺同目录依赖。
    bundles = {
        "scripts/smart200ctl.py": ("scripts/lint.py", "scripts/rules.json"),
        "scripts/sweep_projects.py": (
            "scripts/smart200ctl.py", "scripts/lint.py", "scripts/rules.json"
        ),
        # 版本查询的数据在 JSON 里：漏打包就成了「工具在但查不了」，必须一起发。
        "scripts/version_check.py": ("scripts/version_matrix.json",),
    }
    for entry, deps in bundles.items():
        if entry in files:
            for dep in deps:
                if dep not in files:
                    issues.append({"id": "C8", "file": entry, "msg": f"缺少依赖：{dep}"})

    # C9 语法编译（只编译不执行）
    for name, text in files.items():
        if name.endswith(".py"):
            try:
                compile(text, name, "exec")
            except SyntaxError as exc:
                issues.append({
                    "id": "C9", "file": name,
                    "msg": f"语法错误：{exc.msg}（第 {exc.lineno} 行）",
                })

    # C10 回归资产：D2 门禁的纯文本入口必须随包发布。
    # 这里只核对资产齐全，不执行测试（执行是 tests/ 下 runner 的职责）。
    runner = files.get("tests/run_golden.py")
    declared: set[str] = set()
    if runner is None:
        issues.append({"id": "C10", "file": "tests/run_golden.py", "msg": "缺少 golden 回归入口"})
    else:
        declared = set(re.findall(r'"file":\s*"([^"]+\.stl)"', runner))
        missing = sorted(f"tests/{name}" for name in declared if f"tests/{name}" not in files)
        if missing:
            issues.append({
                "id": "C10", "file": "tests/run_golden.py",
                "msg": f"golden 样本缺失：{', '.join(missing)}",
            })
        if not declared:
            issues.append({"id": "C10", "file": "tests/run_golden.py", "msg": "未声明任何 golden 样本"})
    for extra, label in (
        ("tests/test_cross_block.py", "跨块候选回归入口"),
        ("tests/test_io_table.py", "点表导出回归入口"),
        ("tests/test_xref_audit.py", "跨块体检回归入口"),
        ("tests/test_v2_unpack.py", "V2 离线解包回归入口"),
        ("tests/test_symbol_audit.py", "符号表体检回归入口"),
        ("tests/test_unpack_info.py", "解包设备信息回归入口"),
        ("tests/test_project_inventory.py", "全库盘点回归入口"),
        ("tests/test_project_diff.py", "工程对比回归入口"),
        ("tests/test_sys_symbols.py", "系统符号速查回归入口"),
        ("tests/test_build_index.py", "工程索引生成回归入口"),
        ("tests/test_deploy_awl.py", "AWL 部署离线部分回归入口"),
        ("tests/test_symbol_import.py", "点表写回符号表回归入口"),
        ("tests/test_engine_pick.py", "按格式选软件回归入口"),
        ("tests/test_online_diag.py", "在线层排错判据回归入口"),
        ("scripts/online_diag.py", "在线层连通性判据工具"),
        ("scripts/plc_read.py", "只读客户端（无写入路径）"),
        ("tests/test_plc_read.py", "只读客户端离线回归入口"),
        ("tests/test_version_matrix.py", "版本能力矩阵回归入口"),
        ("scripts/trace_analyze.py", "Trace CSV 离线分析工具"),
        ("tests/test_trace_analyze.py", "Trace 离线分析回归入口"),
        ("tests/fixtures/make_fixtures.py", "合成工程夹具生成器"),
        ("tests/test_fixtures.py", "合成夹具一致性回归入口"),
        ("references/trace-analysis.md", "Trace 离线分析说明页"),
        ("scripts/profinet_map.py", "PROFINET 站身份核对工具"),
        ("tests/test_profinet_map.py", "PROFINET 站身份回归入口"),
        ("references/profinet-topology.md", "PROFINET 拓扑与报警对照说明页"),
        ("scripts/hmi_tag_check.py", "HMI 变量类型核对工具"),
        ("tests/test_hmi_tag_check.py", "HMI 变量类型回归入口"),
        ("references/hmi-tag-check.md", "HMI 标签与数据类型核对说明页"),
        ("scripts/modbus_map.py", "Modbus 点表映射核对工具"),
        ("tests/test_modbus_map.py", "Modbus 点表映射回归入口"),
        ("references/modbus-mapping.md", "Modbus 地址映射说明页"),
        ("scripts/alarm_check.py", "SMART LINE 报警表核对工具"),
        ("tests/test_alarm_check.py", "报警表核对回归入口"),
        ("references/alarm-check.md", "报警表核对说明页"),
        ("scripts/datalog_check.py", "数据日志配置核对工具"),
        ("tests/test_datalog_check.py", "数据日志核对回归入口"),
        ("references/datalog-check.md", "数据日志核对说明页"),
        ("scripts/acq_reconcile.py", "采集侧对账工具"),
        ("tests/test_acq_reconcile.py", "采集侧对账回归入口"),
        ("references/acq-reconcile.md", "采集侧对账说明页"),
        ("scripts/io_map.py", "硬件组态地址分配与用点比对工具"),
        ("tests/test_io_map.py", "硬件组态地址回归入口"),
        ("references/io-map.md", "硬件组态地址分配说明页"),
        ("scripts/analog_cfg_check.py", "模拟量输入通道组态核对工具"),
        ("tests/test_analog_cfg_check.py", "模拟量通道组态回归入口"),
        ("references/analog-cfg.md", "模拟量通道组态说明页"),
        ("scripts/hsc_check.py", "高速计数器组态核对工具"),
        ("tests/test_hsc_check.py", "高速计数器组态回归入口"),
        ("references/hsc-check.md", "高速计数器组态说明页"),
        ("scripts/clock_check.py", "时间戳链路核对工具"),
        ("tests/test_clock_check.py", "时间戳链路回归入口"),
        ("references/clock-check.md", "时间戳链路说明页"),
        ("scripts/pid_check.py", "PID 回路组态体检工具"),
        ("tests/test_pid_check.py", "PID 回路组态回归入口"),
        ("references/pid-check.md", "PID 回路组态说明页"),
        ("scripts/conn_budget.py", "以太网连接资源预算工具"),
        ("tests/test_conn_budget.py", "以太网连接资源回归入口"),
        ("references/conn-budget.md", "以太网连接资源说明页"),
        ("scripts/pto_check.py", "PTO/PWM 脉冲输出组态核对工具"),
        ("tests/test_pto_check.py", "脉冲输出组态回归入口"),
        ("references/pto-check.md", "脉冲输出组态说明页"),
        ("scripts/timer_check.py", "定时器/计数器资源核对工具"),
        ("tests/test_timer_check.py", "定时器/计数器资源回归入口"),
        ("references/timer-check.md", "定时器/计数器资源说明页"),
        ("scripts/int_check.py", "中断事件号总账核对工具"),
        ("tests/test_int_check.py", "中断事件号与中断程序回归入口"),
        ("references/int-check.md", "中断事件号总账说明页"),
        ("scripts/struct_check.py", "程序结构静态核对工具"),
        ("tests/test_struct_check.py", "程序结构回归入口"),
        ("references/struct-check.md", "程序结构核对说明页"),
        ("scripts/scan_check.py", "扫描周期与看门狗预算工具"),
        ("tests/test_scan_check.py", "扫描周期与看门狗回归入口"),
        ("references/scan-check.md", "扫描周期与看门狗说明页"),
        ("scripts/motion_check.py", "运动控制向导轴组态核对工具"),
        ("tests/test_motion_check.py", "运动控制组态回归入口"),
        ("references/motion-check.md", "运动控制组态说明页"),
        ("scripts/freeport_check.py", "自由口通信组态核对工具"),
        ("tests/test_freeport_check.py", "自由口通信组态回归入口"),
        ("references/freeport-check.md", "自由口通信组态说明页"),
        ("scripts/dio_cfg_check.py", "数字量 I/O 组态核对工具"),
        ("tests/test_dio_cfg_check.py", "数字量 I/O 组态回归入口"),
        ("references/dio-cfg.md", "数字量 I/O 组态说明页"),
        ("scripts/profinet_idev_check.py", "PROFINET 智能设备传输区核对工具"),
        ("tests/test_profinet_idev_check.py", "PROFINET 智能设备回归入口"),
        ("references/modbus-master.md", "Modbus RTU 主站时序与资源参考"),
        ("scripts/modbus_master_check.py", "Modbus RTU 主站轮询时序核对工具"),
        ("tests/test_modbus_master_check.py", "Modbus RTU 主站回归入口"),
        ("references/power-budget.md", "扩展能力与电源预算参考"),
        ("scripts/power_budget.py", "扩展能力与电源预算核对工具"),
        ("tests/test_power_budget.py", "扩展能力与电源预算回归入口"),
        ("references/vspace-check.md", "V 区占用总账与保持区参考"),
        ("scripts/vspace_check.py", "V 区占用总账与保持区核对工具"),
        ("tests/test_vspace_check.py", "V 区占用总账回归入口"),
        ("references/aq-check.md", "模拟量输出换算与量程参考"),
        ("scripts/aq_check.py", "模拟量输出换算与量程核对工具"),
        ("tests/test_aq_check.py", "模拟量输出换算回归入口"),
        ("references/io-conflict.md", "I/O 点占用总账与跨功能冲突参考"),
        ("scripts/io_conflict_check.py", "I/O 点占用总账与跨功能冲突核对工具"),
        ("tests/test_io_conflict_check.py", "I/O 点占用总账回归入口"),
        ("references/hw-diag.md", "硬件诊断报警字与 ID 字节解码参考"),
        ("scripts/hw_diag_check.py", "硬件诊断报警字与 ID 字节解码工具"),
        ("tests/test_hw_diag_check.py", "硬件诊断报警字与 ID 字节回归入口"),
        ("references/trace-cfg.md", "Trace 组态核算参考"),
        ("scripts/trace_cfg_check.py", "Trace 组态核算工具"),
        ("tests/test_trace_cfg_check.py", "Trace 组态核算回归入口"),
        ("references/g2-motion-res.md", "G2 运动控制资源预算参考"),
        ("scripts/g2_motion_res_check.py", "G2 运动控制资源预算工具"),
        ("tests/test_g2_motion_res_check.py", "G2 运动控制资源预算回归入口"),
        ("references/g2-io-capacity.md", "G2 扩展点数与槽位参考"),
        ("scripts/g2_io_capacity_check.py", "G2 扩展点数与槽位工具"),
        ("tests/test_g2_io_capacity_check.py", "G2 扩展点数与槽位回归入口"),
        ("references/g2-motion-combo.md", "G2 运动控制组态合法性参考"),
        ("scripts/g2_motion_combo_check.py", "G2 运动控制组态合法性工具"),
        ("tests/test_g2_motion_combo_check.py", "G2 运动控制组态合法性回归入口"),
        ("references/g2-scan-stat.md", "G2 多任务扫描时间参考页"),
        ("scripts/g2_scan_stat_check.py", "G2 多任务扫描时间工具"),
        ("tests/test_g2_scan_stat_check.py", "G2 多任务扫描时间回归入口"),
        ("references/memcard.md", "存储卡参考页"),
        ("scripts/memcard_check.py", "存储卡核对工具"),
        ("tests/test_memcard_check.py", "存储卡核对回归入口"),
        ("references/security.md", "系统块安全参考页"),
        ("scripts/security_check.py", "系统块安全核对工具"),
        ("tests/test_security_check.py", "系统块安全核对回归入口"),
        ("references/pointer-addressing.md", "间接寻址参考页"),
        ("scripts/pointer_check.py", "间接寻址核对工具"),
        ("tests/test_pointer_check.py", "间接寻址核对回归入口"),
        ("references/diag-reg.md", "诊断寄存器参考页"),
        ("scripts/diag_reg_check.py", "诊断寄存器核对工具"),
        ("tests/test_diag_reg_check.py", "诊断寄存器核对回归入口"),
        ("references/profinet-idev.md", "PROFINET 智能设备说明页"),
        ("references/ouc-check.md", "开放式用户通信参数核对参考页"),
        ("scripts/ouc_check.py", "开放式用户通信参数核对工具"),
        ("tests/test_ouc_check.py", "开放式用户通信参数核对回归入口"),
        ("references/putget.md", "S7 通信 GET/PUT 参数核对参考页"),
        ("scripts/putget_check.py", "S7 通信 GET/PUT 参数核对工具"),
        ("tests/test_putget_check.py", "S7 通信 GET/PUT 参数核对回归入口"),
        ("references/modbus-tcp.md", "Modbus TCP 参数核对参考页"),
        ("scripts/modbus_tcp_check.py", "Modbus TCP 参数核对工具"),
        ("tests/test_modbus_tcp_check.py", "Modbus TCP 参数核对回归入口"),
        ("references/epos.md", "EPOS 指令库参数核对参考页"),
        ("scripts/epos_check.py", "EPOS 指令库参数核对工具"),
        ("tests/test_epos_check.py", "EPOS 指令库参数核对回归入口"),
        ("references/uss.md", "USS 指令库调用表核对参考页"),
        ("scripts/uss_check.py", "USS 指令库调用表核对工具"),
        ("tests/test_uss_check.py", "USS 指令库调用表核对回归入口"),
        ("references/subroutine.md", "子程序调用语义参考页"),
        ("scripts/subr_check.py", "子程序调用语义核对工具"),
        ("tests/test_subr_check.py", "子程序调用语义核对回归入口"),
        ("references/string-instructions.md", "字符串指令参考页"),
        ("scripts/string_check.py", "字符串指令核对工具"),
        ("tests/test_string_check.py", "字符串指令核对回归入口"),
        ("references/table-instructions.md", "表格指令参考页"),
        ("scripts/table_check.py", "表格指令核对工具"),
        ("tests/test_table_check.py", "表格指令核对回归入口"),
        ("references/dio-wiring.md", "数字量接线参考页"),
        ("scripts/dio_wire_check.py", "数字量接线核对工具"),
        ("tests/test_dio_wire_check.py", "数字量接线核对回归入口"),
        ("references/store-range.md", "存储区范围参考页"),
        ("scripts/store_check.py", "存储区范围核对工具"),
        ("tests/test_store_check.py", "存储区范围核对回归入口"),
        ("references/web-server.md", "Web 服务器参考页"),
        ("scripts/web_check.py", "Web 服务器组态核对工具"),
        ("tests/test_web_check.py", "Web 服务器组态核对回归入口"),
        ("references/response-time.md", "响应时间与抑制回路参考页"),
        ("scripts/resp_check.py", "响应时间预算核对工具"),
        ("tests/test_resp_check.py", "响应时间预算核对回归入口"),
        ("references/g2-group-blend.md", "G2 轴组过渡模式参考页"),
        ("scripts/g2_group_blend_check.py", "G2 轴组过渡模式组合核对工具"),
        ("tests/test_g2_group_blend_check.py", "G2 轴组过渡模式组合核对回归入口"),
        ("references/clear-plc.md", "清除 PLC 存储区参考页"),
        ("scripts/clear_check.py", "清除 PLC 存储区影响核对工具"),
        ("tests/test_clear_check.py", "清除 PLC 存储区影响核对回归入口"),
        ("references/g2-fb-instance.md", "G2 功能块实例存储参考页"),
        ("scripts/g2_fb_instance_check.py", "G2 功能块实例存储核对工具"),
        ("tests/test_g2_fb_instance_check.py", "G2 功能块实例存储核对回归入口"),
        ("references/g2-arc-geom.md", "G2 圆弧插补几何参考页"),
        ("scripts/g2_arc_geom_check.py", "G2 圆弧插补几何核对工具"),
        ("tests/test_g2_arc_geom_check.py", "G2 圆弧插补几何核对回归入口"),
        ("references/g2-sync-gear-cam.md", "G2 齿轮与凸轮同步参考页"),
        ("scripts/g2_sync_check.py", "G2 齿轮与凸轮同步核对工具"),
        ("tests/test_g2_sync_check.py", "G2 齿轮与凸轮同步核对回归入口"),
        ("references/g2-torque.md", "G2 扭矩三条指令参考页"),
        ("scripts/g2_torque_check.py", "G2 扭矩三条指令核对工具"),
        ("tests/test_g2_torque_check.py", "G2 扭矩三条指令核对回归入口"),
        ("references/g2-probe.md", "G2 探针建立条件参考页"),
        ("scripts/g2_probe_check.py", "G2 探针建立条件核对工具"),
        ("tests/test_g2_probe_check.py", "G2 探针建立条件核对回归入口"),
        ("references/g2-home.md", "G2 回零参考页"),
        ("scripts/g2_home_check.py", "G2 回零建立条件核对工具"),
        ("tests/test_g2_home_check.py", "G2 回零建立条件核对回归入口"),
        ("references/g2-aux-axis.md", "G2 辅助轴参考页"),
        ("scripts/g2_aux_axis_check.py", "G2 辅助轴建立条件核对工具"),
        ("tests/test_g2_aux_axis_check.py", "G2 辅助轴建立条件核对回归入口"),
        ("references/g2-restart.md", "G2 指令重启参考页"),
        ("scripts/g2_restart_check.py", "G2 指令重启建立条件核对工具"),
        ("tests/test_g2_restart_check.py", "G2 指令重启建立条件核对回归入口"),
        ("references/g2-res-diag.md", "G2 运动控制资源不足诊断参考页"),
        ("scripts/g2_res_diag_check.py", "G2 运动控制资源不足诊断路径核对工具"),
        ("tests/test_g2_res_diag_check.py", "G2 运动控制资源不足诊断路径核对回归入口"),
        ("references/g2-task-mech.md", "G2 运动控制任务机制参考页"),
        ("scripts/g2_task_mech_check.py", "G2 运动控制任务机制与超时门槛核对工具"),
        ("tests/test_g2_task_mech_check.py", "G2 运动控制任务机制核对回归入口"),
        ("references/g2-actual-infer.md", "G2 IRT 轴实际值推断参考页"),
        ("scripts/g2_actual_infer_check.py", "G2 IRT 轴实际值推断核对工具"),
        ("tests/test_g2_actual_infer_check.py", "G2 IRT 轴实际值推断核对回归入口"),
        ("references/g2-stop.md", "G2 停止与暂停指令语义参考页"),
        ("scripts/g2_stop_check.py", "G2 停止与暂停指令语义核对工具"),
        ("tests/test_g2_stop_check.py", "G2 停止与暂停指令语义核对回归入口"),
        ("references/g2-power.md", "G2 轴使能与 MC_Power 使用要求参考页"),
        ("scripts/g2_power_check.py", "G2 轴使能与 MC_Power 使用要求核对工具"),
        ("tests/test_g2_power_check.py", "G2 轴使能与 MC_Power 使用要求核对回归入口"),
        ("references/g2-group-enable.md", "G2 轴组使能与组态参考页"),
        ("scripts/g2_group_enable_check.py", "G2 轴组使能与组态核对工具"),
        ("tests/test_g2_group_enable_check.py", "G2 轴组使能与组态核对回归入口"),
        ("references/g2-move-cmd.md", "G2 单轴定位与点动参考页"),
        ("scripts/g2_move_cmd_check.py", "G2 单轴定位与点动核对工具"),
        ("tests/test_g2_move_cmd_check.py", "G2 单轴定位与点动核对回归入口"),
        ("references/g2-reset.md", "G2 单轴错误复位参考页"),
        ("scripts/g2_reset_check.py", "G2 单轴错误复位核对工具"),
        ("tests/test_g2_reset_check.py", "G2 单轴错误复位核对回归入口"),
        ("references/doc-xref.md", "包内交叉引用与自检覆盖参考页"),
        ("scripts/doc_xref_check.py", "包内交叉引用与自检覆盖核对工具"),
        ("tests/test_doc_xref_check.py", "包内交叉引用与自检覆盖核对回归入口"),
        ("references/g2-migrate.md", "G1 到 G2 工程迁移参考页"),
        ("scripts/g2_migrate_check.py", "G1 到 G2 工程迁移核对工具"),
        ("tests/test_g2_migrate_check.py", "G1 到 G2 工程迁移核对回归入口"),
        ("references/g2-hsc-port.md", "G1 到 G2 迁移里 HSC 后果参考页"),
        ("scripts/g2_hsc_port_check.py", "G1 到 G2 迁移里 HSC 后果核对工具"),
        ("tests/test_g2_hsc_port_check.py", "G1 到 G2 迁移里 HSC 后果核对回归入口"),
        ("references/g2-pid-port.md", "G1 到 G2 迁移里 PID 后果参考页"),
        ("scripts/g2_pid_port_check.py", "G1 到 G2 迁移里 PID 后果核对工具"),
        ("tests/test_g2_pid_port_check.py", "G1 到 G2 迁移里 PID 后果核对回归入口"),
        ("references/g2-profinet-port.md", "G1 到 G2 迁移里 PROFINET 后果参考页"),
        ("scripts/g2_profinet_port_check.py", "G1 到 G2 迁移里 PROFINET 后果核对工具"),
        ("tests/test_g2_profinet_port_check.py",
         "G1 到 G2 迁移里 PROFINET 后果核对回归入口"),
        ("references/pto-stop-hold.md", "PTO 停止与断电保持参考页"),
        ("scripts/pto_stop_hold_check.py", "PTO 停止与断电保持核对工具"),
        ("tests/test_pto_stop_hold_check.py", "PTO 停止与断电保持核对回归入口"),
        ("references/v90-abs.md", "读 V90 绝对值编码器参考页"),
        ("scripts/v90_abs_check.py", "读 V90 绝对值编码器核对工具"),
        ("tests/test_v90_abs_check.py", "读 V90 绝对值编码器核对回归入口"),
        ("references/override.md", "超驰参考页"),
        ("scripts/override_check.py", "超驰核对工具"),
        ("tests/test_override_check.py", "超驰核对回归入口"),
        ("references/hsc-retain.md", "HSC 断电保持参考页"),
        ("scripts/hsc_retain_check.py", "HSC 断电保持核对工具"),
        ("tests/test_hsc_retain_check.py", "HSC 断电保持核对回归入口"),
        ("references/v90-modbus-lib.md", "V90 Modbus Library 参考页"),
        ("scripts/v90_modbus_check.py", "V90 Modbus Library 核对工具"),
        ("tests/test_v90_modbus_check.py", "V90 Modbus Library 核对回归入口"),
        ("references/hsc-flow.md", "HSC 流量计量参考页"),
        ("scripts/hsc_flow_check.py", "HSC 流量计量核对工具"),
        ("tests/test_hsc_flow_check.py", "HSC 流量计量核对回归入口"),
        ("references/s7-200-motion-migrate.md", "S7-200 到 SMART 运动控制移植参考页"),
        ("scripts/s7_200_migrate_check.py", "S7-200 到 SMART 移植核对工具"),
        ("tests/test_s7_200_migrate_check.py", "S7-200 到 SMART 移植核对回归入口"),
        ("references/startup-mode.md", "上电启动模式参考页"),
        ("scripts/startup_check.py", "上电启动模式核对工具"),
        ("tests/test_startup_check.py", "上电启动模式核对回归入口"),
        ("references/pid-autotune.md", "PID 自整定参考页"),
        ("scripts/pid_autotune_check.py", "PID 自整定核对工具"),
        ("tests/test_pid_autotune_check.py", "PID 自整定核对回归入口"),
        ("references/cannot-seek-cpu.md", "搜索不到 CPU 参考页"),
        ("scripts/seek_cpu_check.py", "搜索不到 CPU 核对工具"),
        ("tests/test_seek_cpu_check.py", "搜索不到 CPU 核对回归入口"),
        ("references/download-init.md", "下载项目初始化参考页"),
        ("scripts/download_init_check.py", "下载项目初始化核对工具"),
        ("tests/test_download_init_check.py", "下载项目初始化核对回归入口"),
        ("references/user-lib.md", "用户自定义指令库参考页"),
        ("scripts/user_lib_check.py", "用户自定义指令库核对工具"),
        ("tests/test_user_lib_check.py", "用户自定义指令库核对回归入口"),
        ("references/udt-array.md", "UDT 与数组参考页"),
        ("scripts/udt_array_check.py", "UDT 与数组核对工具"),
        ("tests/test_udt_array_check.py", "UDT 与数组核对回归入口"),
        ("references/db2-region.md", "DB2 区参考页"),
        ("scripts/db2_region_check.py", "DB2 区核对工具"),
        ("tests/test_db2_region_check.py", "DB2 区核对回归入口"),
        ("references/download-upload.md", "下载与上传参考页"),
        ("scripts/download_upload_check.py", "下载与上传核对工具"),
        ("tests/test_download_upload_check.py", "下载与上传核对回归入口"),
        ("references/install-env.md", "编程软件装机环境参考页"),
        ("scripts/install_env_check.py", "编程软件装机环境核对工具"),
        ("tests/test_install_env_check.py", "编程软件装机环境核对回归入口"),
        ("references/data-block.md", "数据块写法与地址推进参考页"),
        ("scripts/data_block_check.py", "数据块写法核对工具"),
        ("tests/test_data_block_check.py", "数据块写法核对回归入口"),
        ("references/symbol-table.md", "符号表写法与重名参考页"),
        ("scripts/symbol_table_check.py", "符号表写法核对工具"),
        ("tests/test_symbol_table_check.py", "符号表写法核对回归入口"),
        ("references/ip-addr.md", "用程序读写 IP 参考页"),
        ("scripts/ip_addr_check.py", "用程序读写 IP 核对工具"),
        ("tests/test_ip_addr_check.py", "用程序读写 IP 回归入口"),
        ("references/for-next.md", "FOR-NEXT 循环参考页"),
        ("scripts/for_next_check.py", "FOR-NEXT 循环核对工具"),
        ("tests/test_for_next_check.py", "FOR-NEXT 循环回归入口"),
        ("references/firmware-update.md", "软件更新固件参考页"),
        ("scripts/firmware_update_check.py", "固件更新路径核对工具"),
        ("tests/test_firmware_update_check.py", "固件更新路径回归入口"),
        ("references/pou-encrypt.md", "工程与块密码保护参考页"),
        ("scripts/pou_encrypt_check.py", "工程与块密码保护核对工具"),
        ("tests/test_pou_encrypt_check.py", "工程与块密码保护回归入口"),
        ("references/round-pow.md", "取整与幂运算参考页"),
        ("scripts/round_pow_check.py", "取整与幂运算核对工具"),
        ("tests/test_round_pow_check.py", "取整与幂运算回归入口"),
        ("references/bit-count.md", "位计数参考页"),
        ("scripts/bit_count_check.py", "位计数核对工具"),
        ("tests/test_bit_count_check.py", "位计数回归入口"),
        ("references/pwm.md", "脉宽调制参考页"),
        ("scripts/pwm_check.py", "脉宽调制核对工具"),
        ("tests/test_pwm_check.py", "脉宽调制回归入口"),
        ("references/exit-contract.md", "退出码口径参考页"),
        ("scripts/exit_contract_check.py", "退出码口径审计工具"),
        ("tests/test_exit_contract_check.py", "退出码口径回归入口"),
        ("references/hsc-freq.md", "HSC 频率模式参考页"),
        ("scripts/hsc_freq_check.py", "HSC 频率模式核对工具"),
        ("tests/test_hsc_freq_check.py", "HSC 频率模式回归入口"),
        ("references/doc-number.md", "文档数字对账参考页"),
        ("scripts/doc_number_check.py", "文档数字对账工具"),
        ("tests/test_doc_number_check.py", "文档数字对账回归入口"),
        ("references/json-contract.md", "`--json` 最小契约参考页"),
        ("scripts/json_contract_check.py", "`--json` 最小契约核对工具"),
        ("tests/test_json_contract_check.py", "`--json` 最小契约回归入口"),
        ("scripts/version_check.py", "版本能力查询工具"),
        ("references/version-matrix.md", "版本能力矩阵说明页"),
        ("references/g2-sr24.md", "G2 V3.3 SR24 规格页"),
        ("LICENSE", "MIT 许可正文（交文件夹/打包都要带上）"),
        ("NOTICE.md", "归属与免责声明（非官方产品、官方资料归属、现场免责）"),
        ("scripts/claims.py", "事实源读取层"),
        ("scripts/claims.jsonl", "唯一事实源"),
        ("scripts/constraint_check.py", "跨类冲突核对工具"),
        ("tests/test_constraint_check.py", "跨类冲突回归入口"),
        ("references/constraint-check.md", "跨类冲突参考页"),
        ("scripts/gen_deliverables.py", "交付物生成器"),
        ("tests/test_gen_deliverables.py", "交付物生成器回归入口"),
        ("references/gen-deliverables.md", "交付物生成器参考页"),
        ("scripts/build_zip.py", "打包与归档自检工具"),
        ("tests/test_build_zip.py", "打包回归入口"),
        ("references/build-zip.md", "打包与归档自检参考页"),
        ("scripts/sources.json", "官方页登记表（URL / 页面日期 / 抓取日期）"),
        ("references/tool-catalog.md",
         "工具清单（明细表，NU2 / NU3 / DX6 的唯一取数处）"),
    ):
        if extra not in files:
            issues.append({"id": "C10", "file": extra, "msg": f"缺少{label}"})

    # C11 行尾与 BOM。
    #
    # 为什么发布门禁里必须有这一条：`Path.write_text()` 在 Windows 上**默认把 `\n`
    # 转成 `\r\n`**，谁用 Python 改一次 `.py` 就多一份 CRLF；而 `read_map()` 用
    # `decode()` 读回来根本看不出来，C9 只编译、C2 只查路径，前十条全绿、zip 里
    # 却躺着 CRLF。v5.163.0 就是这么中招的——改完测试整份变成 CRLF，只有
    # `tests/test_package_check.py` 抓到了它，而那不是发布链的一环：
    # 发布链是「check → build_zip → 干净解包复验」，三环全都不看行尾。
    #
    # 参考页（`references/*.md`）是有意混用的，不在本条管辖内——判它等于逼人做
    # 一次纯噪声的全库 diff。
    _crlf, _bom = [], []
    for rel in sorted(files):
        if not re.match(r"^(scripts|tests|evals)/.+\.(py|json|jsonl)$", rel):
            continue
        raw = (root / rel).read_bytes()
        if b"\r\n" in raw:
            _crlf.append(rel)
        if raw[:3] == b"\xef\xbb\xbf":
            _bom.append(rel)
    for rel in _crlf:
        issues.append({
            "id": "C11", "file": rel,
            "msg": "CRLF 行尾（源码与数据文件必须纯 LF）。Windows 上 "
                   "Path.write_text() 默认会把 \\n 转成 \\r\\n，改用 "
                   "write_bytes 或 write_text(..., newline=\"\")",
        })
    for rel in _bom:
        issues.append({"id": "C11", "file": rel, "msg": "带 UTF-8 BOM（应为无 BOM 的 UTF-8）"})

    return issues


def _print_budget(root: Path, as_json: bool) -> int:
    rows = budget_report(root)
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print(f"体量预算（{root.name}）")
    print("=" * 46)
    for r in rows:
        if r["chars"] is None:
            print(f"  {r['file']:<22} {'—':>8} / {r['budget']:>7}   {r['msg']}")
            continue
        flag = f"超 {r['over']}" if r["over"] else "够"
        print(f"  {r['file']:<22} {r['chars']:>8} / {r['budget']:>7}   {flag}")
    # 超的那几个，把「超的是什么、要降下去得动哪几处」打出来。
    # 只打一个「超 162533」的话，下一个人既不知道该删什么，也不知道能不能删。
    for r in rows:
        if not r.get("note"):
            continue
        print("")
        print(f"  {r['file']} 超在哪：")
        for line in r["note"]:
            print(f"    {line}")
    print("")
    print("  超了是「该瘦身」，不是「包坏了」：本命令只报数，不影响 check 的退出码。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", help="检查打包后的 zip")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--budget", action="store_true",
                    help="只打印体量预算（SKILL.md / README / CHANGELOG），不判合规")
    args = ap.parse_args()

    root = PKG
    if args.zip:
        import tempfile
        with zipfile.ZipFile(args.zip) as z:
            names = z.namelist()
            tops = {n.split("/")[0] for n in names if n and not n.endswith("/")}
            if len(tops) != 1:
                print(f"[C1] FAIL：zip 顶层目录 {len(tops)} 个：{sorted(tops)}")
                return 1
            with tempfile.TemporaryDirectory() as td:
                z.extractall(td)
                root = Path(td) / next(iter(tops))
                if args.budget:
                    return _print_budget(root, args.json)
                issues = check(root)
    else:
        if args.budget:
            return _print_budget(root, args.json)
        issues = check(root)

    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
    else:
        if not issues:
            print("PASS：十一项合规自检全部通过")
        else:
            print(f"FAIL：{len(issues)} 项违规")
            for i in issues:
                print(f"  [{i['id']}] {i['file']}: {i['msg']}")
    return 1 if issues else 0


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
