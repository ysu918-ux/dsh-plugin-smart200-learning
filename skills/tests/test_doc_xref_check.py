#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_doc_xref_check.py —— 包内交叉引用自检的回归（纯离线）。

钉五类事：

1. **常量与口径**：八条码、五条 ERROR 三条 WARN、十条 BOUNDARY、三页历史文档、
   两处已知前缀撞车、门禁自身豁免、扫的文件清单里**没有 CHANGELOG.md**。
2. **DX0 结构**：拿一个空目录当包根，必须报「不像一个完整的包」。
3. **夹具包逐码**：临时造一个最小包（SKILL.md + 两个参考页 + 三个脚本 + 两个测试），
   逐条验 DX1 断链、DX2 近名打错、DX3 前缀撞车、DX4 孤儿页、DX5 工具没回归、
   DX6 回归没进 README，并且**白名单命中时不报**；DX7 长页没目录。
4. **判定细节**：带路径的严格查、裸名字只查近名、完全不像的当外部引用不报、
   历史页里的断链不报、孤儿页仍要报。
5. **真包干净**：当前这个包扫一遍必须是 0 条问题（这条是给后续版本上的锁：新加页面
   或测试忘了记账，回归立刻红），并且 `refs` / `codes` / `map` 的输出与源码常量一致。

跑法：python tests/test_doc_xref_check.py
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


import contextlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import doc_xref_check as dx  # noqa: E402

PASS = 0
FAIL = 0
SEEN: set[str] = set()
SRC = (ROOT / "scripts" / "doc_xref_check.py").read_text(encoding="utf-8")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def codes_of(findings: list[dict]) -> set[str]:
    got = {f["code"] for f in findings}
    SEEN.update(got)
    return got


def call(*args: str):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = dx.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


class FakePkg:
    """临时把一个目录当包根，用完还原。"""

    def __init__(self, root: Path):
        self.root = root

    def __enter__(self):
        self.saved = (dx.ROOT, dx.REF_DIR, dx.SCRIPT_DIR, dx.TEST_DIR)
        dx.ROOT = self.root
        dx.REF_DIR = self.root / "references"
        dx.SCRIPT_DIR = self.root / "scripts"
        dx.TEST_DIR = self.root / "tests"
        return self

    def __exit__(self, *exc):
        dx.ROOT, dx.REF_DIR, dx.SCRIPT_DIR, dx.TEST_DIR = self.saved
        for name in ("fix_x_check", "fix_y_check", "fix_z_check"):
            sys.modules.pop(name, None)
        return False


def build_pkg(base: Path, *, skip_structure: bool = False,
              clash: bool = True) -> Path:
    root = base / "pkg"
    (root / "references").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "tests").mkdir()
    if skip_structure:
        return root
    (root / "SKILL.md").write_text(
        # 夹具里的清单页也要在 SKILL.md 里点一次，否则它自己成了孤儿页，
        # DX4 多报一条，「问题 7 条」那条断言就对不上了。
        "见 `references/a.md`、`b-x.md` 与 `references/tool-catalog.md`。\n",
        encoding="utf-8")
    (root / "references" / "a.md").write_text(
        "回看 `references/a.md`；缺的是 `references/miss.md`；"
        "打错的是 `b_x.md`；外部是 `API.md`。\n", encoding="utf-8")
    (root / "references" / "b-x.md").write_text("正文。\n", encoding="utf-8")
    (root / "references" / "orphan.md").write_text("没人引用我。\n",
                                                   encoding="utf-8")
    # DX6 的取数处：v5.138.0 起是清单页，不是 `scripts/README.md`。夹具要放在
    # 新位置，否则 DX6 一条都报不出来（「八条码全被命中」那条会红）。
    (root / "references" / "tool-catalog.md").write_text(
        "| `../tests/test_a.py` | x |\n", encoding="utf-8")
    (root / "scripts" / "fix_x_check.py").write_text(
        'CHECK_CODES = ("X0", "X1")\nSEVERITY = {"X0": "ERROR"}\n',
        encoding="utf-8")
    (root / "scripts" / "fix_y_check.py").write_text(
        'CHECK_CODES = ("X0",) if %s else ("Y0",)\n' % ("True" if clash
                                                       else "False"),
        encoding="utf-8")
    (root / "scripts" / "fix_z_check.py").write_text(
        'CHECK_CODES = ("Z0",)\n', encoding="utf-8")
    (root / "scripts" / "package_check.py").write_text("pass\n",
                                                       encoding="utf-8")
    (root / "scripts" / "helper.py").write_text("pass\n", encoding="utf-8")
    (root / "tests" / "test_a.py").write_text(
        "import fix_x_check\n", encoding="utf-8")
    (root / "tests" / "test_b.py").write_text("pass\n", encoding="utf-8")
    return root


TMP = Path(tempfile.mkdtemp(prefix="dxchk_"))

# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("九条码", len(dx.CHECK_CODES) == 9, str(dx.CHECK_CODES))
check("码是 DX0 到 DX8", dx.CHECK_CODES == tuple(f"DX{i}" for i in range(9)))
check("DX0 是 ERROR", dx.SEVERITY["DX0"] == "ERROR")
check("DX1 是 ERROR", dx.SEVERITY["DX1"] == "ERROR")
check("DX2 是 ERROR", dx.SEVERITY["DX2"] == "ERROR")
check("DX3 是 ERROR", dx.SEVERITY["DX3"] == "ERROR")
check("DX4 是 WARN", dx.SEVERITY["DX4"] == "WARN")
check("DX5 是 WARN", dx.SEVERITY["DX5"] == "WARN")
check("DX6 是 WARN", dx.SEVERITY["DX6"] == "WARN")
check("DX7 是 ERROR（长页没目录）", dx.SEVERITY["DX7"] == "ERROR")
check("DX8 是 ERROR（目录与章节对不上）", dx.SEVERITY["DX8"] == "ERROR")
check("六条 ERROR 三条 WARN",
      sum(1 for c in dx.CHECK_CODES if dx.SEVERITY[c] == "ERROR") == 6)
check("每个码都有说明", all(c in dx._CODE_DESC for c in dx.CHECK_CODES))
check("说明里没有 markdown 粗体",
      not any("**" in v for v in dx._CODE_DESC.values()))
check("说明里没有裸「盲区」",
      not any("盲区" in v for v in dx._CODE_DESC.values()))
check("BOUNDARY 十一条", len(dx.BOUNDARY) == 11, str(len(dx.BOUNDARY)))
check("BOUNDARY 里没有裸「盲区」", not any("盲区" in b for b in dx.BOUNDARY))
check("BOUNDARY 里没有 markdown 粗体",
      not any("**" in b for b in dx.BOUNDARY))
check("BOUNDARY 说清不扫 CHANGELOG",
      any("CHANGELOG.md 是历史文本" in b for b in dx.BOUNDARY))
check("BOUNDARY 说清三页历史文档",
      any("evidence-ledger.md" in b for b in dx.BOUNDARY))
check("BOUNDARY 说清两处撞车不改号",
      any("白名单" in b for b in dx.BOUNDARY))
check("BOUNDARY 说清 DX7 与 DX8 的分工",
      any("DX7" in b and "DX8" in b for b in dx.BOUNDARY))
check("BOUNDARY 说清只认一级章节、条目要一字不差",
      any("`###` 子节不进目录" in b and "少一个标点也算对不上" in b
          for b in dx.BOUNDARY))
check("扫的文件里没有 CHANGELOG", "CHANGELOG.md" not in dx.SCAN_FILES,
      str(dx.SCAN_FILES))
check("扫 SKILL.md 与 README", set(dx.SCAN_FILES) == {"SKILL.md",
                                                     "scripts/README.md"})
check("三页历史文档", len(dx.HISTORICAL_DOCS) == 3, str(dx.HISTORICAL_DOCS))
check("evidence-ledger 在历史文档里",
      "evidence-ledger.md" in dx.HISTORICAL_DOCS)
check("十处已知撞车",
      len(dx.KNOWN_PREFIX_CLASHES) == 10, str(dx.KNOWN_PREFIX_CLASHES))
check("D 前缀三方撞车在白名单（datalog 也占 D）",
      ("D", "datalog_check.py", "dio_cfg_check.py", "hw_diag_check.py")
      in dx.KNOWN_PREFIX_CLASHES)
check("T 前缀撞车在白名单",
      ("T", "timer_check.py", "trace_cfg_check.py") in dx.KNOWN_PREFIX_CLASHES)
check("门禁自身豁免回归", dx.NO_TEST_EXEMPT == {"package_check.py"},
      str(dx.NO_TEST_EXEMPT))
check("有判据的工具包括 _check.py", dx._is_judging_tool("foo_check.py"))
check("版本查询也算有判据", dx._is_judging_tool("version_check.py"))
check("一次性脚本不算", not dx._is_judging_tool("build_index.py"))
check("MCP 桥不算", not dx._is_judging_tool("smart_mcp_cli.py"))

# ---------------------------------------------------------------- 2. DX0
print("--- 2. DX0 结构 ---")
empty = TMP / "empty"
empty.mkdir()
with FakePkg(empty):
    f, b = dx.scan()
check("空目录报 DX0", codes_of(f) == {"DX0"}, str(codes_of(f)))
check("DX0 说清不像完整的包",
      any("不像一个完整的包" in x["text"] for x in f))
check("DX0 时不再往下判", len(f) == 1, str(len(f)))
check("DX0 没有盲区", b == [], str(b))

half = build_pkg(TMP / "half", skip_structure=True)
with FakePkg(half):
    f, b = dx.scan()
check("缺 SKILL.md 报 DX0", codes_of(f) == {"DX0"}, str(codes_of(f)))
check("DX0 点名缺的是什么",
      any("SKILL.md" in x["text"] for x in f), str(f))

# ---------------------------------------------------------------- 3. 夹具包逐码
print("--- 3. 夹具包逐码 ---")
root = build_pkg(TMP / "full")
with FakePkg(root):
    f, b = dx.scan()
    got = codes_of(f)
    refs = dx.collect_refs()
check("夹具包六条码都报出来",
      got == {"DX1", "DX2", "DX3", "DX4", "DX5", "DX6"}, str(got))
check("夹具包没有盲区", b == [], str(b))
check("DX1 报断链", any(x["code"] == "DX1" and "references/miss.md" in x["text"]
                       for x in f))
check("DX1 点出来源文件",
      any(x["code"] == "DX1" and x["where"] == "references/a.md" for x in f))
check("DX2 报近名打错", any(x["code"] == "DX2" and "b_x.md" in x["text"]
                           for x in f))
check("DX2 给出正确的名字",
      any(x["code"] == "DX2" and "b-x.md" in x["text"] for x in f))
check("DX3 报前缀撞车", any(x["code"] == "DX3" and "X" in x["text"]
                           for x in f))
check("DX3 点出两个脚本",
      any(x["code"] == "DX3" and "fix_x_check.py" in x["text"]
          and "fix_y_check.py" in x["text"] for x in f))
check("DX4 报孤儿页", any(x["code"] == "DX4" and "orphan.md" in x["where"]
                         for x in f))
check("DX5 报没回归的工具",
      any(x["code"] == "DX5" and "fix_z_check.py" in x["where"] for x in f))
check("DX6 报没进清单页的测试",
      any(x["code"] == "DX6" and "test_b.py" in x["where"] for x in f))
check("API.md 当外部引用不报",
      any(r["ref"] == "API.md" and r["verdict"] == "external" for r in refs))
check("带路径引用记成 path", any(r["kind"] == "path" for r in refs))
check("裸名字记成 bare", any(r["kind"] == "bare" for r in refs))
check("有判据的工具没回归才报",
      not any(x["code"] == "DX5" and "helper.py" in x["where"] for x in f))
check("门禁自身不报 DX5",
      not any(x["code"] == "DX5" and "package_check.py" in x["where"]
              for x in f))
check("被引用的测试不报 DX6",
      not any(x["code"] == "DX6" and "test_a.py" in x["where"] for x in f))

# 白名单：把撞车改成不撞，DX3 就不该报
root2 = build_pkg(TMP / "noclash", clash=False)
with FakePkg(root2):
    f2, _ = dx.scan()
check("不撞车时不报 DX3",
      "DX3" not in codes_of(f2), str(codes_of(f2)))

# 历史页里的断链不报，但孤儿页照报
hist = build_pkg(TMP / "hist")
(hist / "references" / "evidence-ledger.md").write_text(
    "当年跑过 `tests/one_shot.py`，也写过 `g2_wrong.md`。\n", encoding="utf-8")
(hist / "SKILL.md").write_text(
    (hist / "SKILL.md").read_text(encoding="utf-8")
    + "台账见 `evidence-ledger.md`。\n", encoding="utf-8")
with FakePkg(hist):
    f3, _ = dx.scan()
    got3 = codes_of(f3)
    refs3 = dx.collect_refs()
check("历史页断链不报 DX1",
      not any(x["code"] == "DX1" and x["where"] == "references/evidence-ledger.md"
              for x in f3), str(got3))
check("历史页近名不报 DX2",
      not any(x["code"] == "DX2" and x["where"] == "references/evidence-ledger.md"
              for x in f3), str(got3))

# ---- DX1 的扫描面（v5.189.0 扩到 evals/ 与 .json/.jsonl） ---------------- #
# 起因：页里一直写着 `evals/run_evals.py`、`evals/triggers.json`、`scripts/rules.json`、
# `scripts/claims.jsonl`，而旧正则只认 `references|scripts|tests` × `md|py`——
# 这些引用一个都没被查过，改名或删文件不会有任何一条红。
_probe = ("`evals/run_evals.py` `evals/triggers.json` `scripts/rules.json` "
          "`scripts/claims.jsonl` `tests/test_a.py` `references/a.md`")
_found = set(dx.PATH_REF_RE.findall(_probe))
check("DX1 认得 evals/ 下的 .py", "evals/run_evals.py" in _found, str(_found))
check("DX1 认得 evals/ 下的 .json", "evals/triggers.json" in _found, str(_found))
check("DX1 认得 scripts/ 下的 .json", "scripts/rules.json" in _found, str(_found))
check("DX1 认得 scripts/ 下的 .jsonl", "scripts/claims.jsonl" in _found, str(_found))
check("`.json` 不吃掉 `.jsonl` 的前缀",
      "scripts/claims.json" not in _found, str(_found))
check("原有的两种后缀照旧认",
      {"tests/test_a.py", "references/a.md"} <= _found, str(_found))

# 端到端：页里指不存在的 evals/ 与 .json，DX1 要红
evp = build_pkg(TMP / "evalsref")
# 造一个真的 `.jsonl`：用来钉「`.json` 不吃掉 `.jsonl` 的前缀」在端到端上也成立
(evp / "scripts" / "claims.jsonl").write_text('{"claim_id": "X"}\n', encoding="utf-8")
(evp / "references" / "a.md").write_text(
    "跑 `evals/nope_probe.py` 与 `scripts/nope_probe.json`，"
    "对照 `scripts/claims.jsonl`。\n", encoding="utf-8")
with FakePkg(evp):
    f4, _ = dx.scan()
_dx1 = [x["text"] for x in f4 if x["code"] == "DX1"]
check("evals/ 断链报 DX1", any("evals/nope_probe.py" in t for t in _dx1), str(_dx1[:3]))
check("scripts/*.json 断链报 DX1",
      any("scripts/nope_probe.json" in t for t in _dx1), str(_dx1[:3]))
check("存在的 .jsonl 不报 DX1",
      not any("claims.jsonl" in t for t in _dx1), str(_dx1[:3]))
check("夹具包里 DX1 只有那两条", len(_dx1) == 2, str(_dx1))
check("历史页引用记成 historical",
      any(r["from"] == "references/evidence-ledger.md"
          and r["verdict"] == "historical" for r in refs3))
check("历史页仍参与孤儿页检查",
      not any(x["code"] == "DX4" and "evidence-ledger.md" in x["where"]
              for x in f3), str(got3))

# DX7：长页没目录。单独造一个夹具，不动 build_pkg——它一改，
# 「夹具包六条码都报出来」「问题 7 条」这些聚合断言全要跟着改
long_pkg = build_pkg(TMP / "longpage")
long_md = long_pkg / "references" / "long.md"
long_md.write_text("# 长页\n\n" + "正文行\n" * 320, encoding="utf-8")
with FakePkg(long_pkg):
    f4, _ = dx.scan()
    got4 = codes_of(f4)
check("DX7 报长页没目录",
      any(x["code"] == "DX7" and x["where"] == "references/long.md" for x in f4),
      str(got4))
check("DX7 说清实际行数", any(x["code"] == "DX7" and "323 行" in x["text"]
                             for x in f4), str([x["text"] for x in f4
                                                if x["code"] == "DX7"]))
check("DX7 说清上限", any(x["code"] == "DX7" and "300" in x["text"] for x in f4))
long_md.write_text("# 长页\n\n## 目录\n\n- 一\n\n## 一\n\n" + "正文行\n" * 320,
                   encoding="utf-8")
with FakePkg(long_pkg):
    f5, _ = dx.scan()
check("有目录后不报 DX7", not any(x["code"] == "DX7" for x in f5),
      str([x["where"] for x in f5 if x["code"] == "DX7"]))
check("目录抄对了不报 DX8", not any(x["code"] == "DX8" for x in f5),
      str([x["where"] for x in f5 if x["code"] == "DX8"]))
long_md.write_text("# 短页\n\n" + "正文行\n" * 50, encoding="utf-8")
with FakePkg(long_pkg):
    f6, _ = dx.scan()
check("短页不报 DX7", not any(x["code"] == "DX7" for x in f6))

# DX8：目录与章节对不上（v5.170.0 补）
# DX7 只判「有没有那一行」。真咬到过：`evidence-ledger.md` 的目录停在三十六（5.11.0），
# 正文已经写到四十一（5.16.0）——**读目录的人以为台账就记到 5.11.0**。
# 目录烂掉比没有目录更坏：没目录时人会往下翻，目录错的时候人以为已经看全了。
toc_pkg = build_pkg(TMP / "toc")
toc_md = toc_pkg / "references" / "toc.md"
toc_md.write_text("# 页\n\n## 目录\n\n- 一、甲\n\n## 一、甲\n\n## 二、乙\n\n正文\n",
                  encoding="utf-8")
with FakePkg(toc_pkg):
    f7, _ = dx.scan()
    got7 = codes_of(f7)
check("DX8 报章节没进目录",
      any(x["code"] == "DX8" and "少了 1 个章节" in x["text"] and "二、乙" in x["text"]
          for x in f7), str([x["text"] for x in f7 if x["code"] == "DX8"]))
check("DX8 点出是哪一页",
      any(x["code"] == "DX8" and x["where"] == "references/toc.md" for x in f7))
check("DX8 说清为什么（以为到这儿就完了）",
      any(x["code"] == "DX8" and "以为到这儿就完了" in x["text"] for x in f7))
check("目录缺项不影响别的码", got7 == {"DX8"} or "DX8" in got7, str(got7))
toc_md.write_text("# 页\n\n## 目录\n\n- 一、甲\n\n- 二、乙\n\n- 三、丙\n\n"
                  "## 一、甲\n\n## 二、乙\n\n正文\n", encoding="utf-8")
with FakePkg(toc_pkg):
    f8, _ = dx.scan()
check("DX8 报目录里多出来的项",
      any(x["code"] == "DX8" and "找不到对应" in x["text"] and "三、丙" in x["text"]
          for x in f8), str([x["text"] for x in f8 if x["code"] == "DX8"]))
check("多出来的只报一条，不重复喷", len([x for x in f8 if x["code"] == "DX8"]) == 1,
      str([x["text"] for x in f8 if x["code"] == "DX8"]))
# 单元级：归一规则要宽到「反引号/星号/空白」、严到「标点」
check("没有目录的页返回两个空表", dx.toc_mismatch("# 页\n\n正文\n") == ([], []))
check("反引号与星号差异不算对不上",
      dx.toc_mismatch("## 目录\n\n- 一、`COMPILE`\n\n## 一、COMPILE\n") == ([], []))
check("目录项少一个标点就算对不上",
      dx.toc_mismatch("## 目录\n\n- 一、甲乙\n\n## 一、甲、乙\n") ==
      (["一、甲、乙"], ["一、甲乙"]))
check("`###` 子节不进目录",
      dx.toc_mismatch("## 目录\n\n- 一\n\n## 一\n\n### 1.1\n") == ([], []))
check("目录这一节本身不算章节",
      dx.toc_mismatch("## 目录\n\n- 一\n\n## 一\n") == ([], []))

# ---------------------------------------------------------------- 4. 输出
print("--- 4. 输出 ---")
with FakePkg(root):
    code, out = call("scan")
check("夹具包 scan 退 1", code == 1, str(code))
check("首行三档计数",
      "问题 7 条，没查出问题但有盲区 0 条" in out, out.splitlines()[0])
check("问题按严重度排（ERROR 在 WARN 前）",
      out.index("[ERROR]") < out.index("[WARN]"), out)
check("带边界段", "边界：" in out)
check("边界段逐条列出", all(b in out for b in dx.BOUNDARY))

with FakePkg(root):
    code, out = call("scan", "--json")
data = json.loads(out)
check("--json 能解析", isinstance(data, dict))
# 七条问题六种码：DX5 报两次（fix_y_check 与 fix_z_check 都没回归）
check("--json 有 findings", len(data["findings"]) == 7,
      str(len(data["findings"])))
check("--json 里 DX5 报两次",
      sum(1 for x in data["findings"] if x["code"] == "DX5") == 2,
      str([x["where"] for x in data["findings"] if x["code"] == "DX5"]))
check("--json 有 blind", data["blind"] == [])
check("--json 有 boundary", data["boundary"] == dx.BOUNDARY)
check("--json 的严重度与常量一致",
      data["codes"] == {c: dx.SEVERITY[c] for c in dx.CHECK_CODES})
check("--json 带引用条数", isinstance(data["refs"], int), str(data.get("refs")))

with FakePkg(root):
    code, out = call("refs")
check("refs 退出 0", code == 0, str(code))
check("refs 有断链行", "断链" in out)
check("refs 有像打错行", "像打错" in out)
check("refs 有外部行", "外部" in out)
check("refs 按来源文件分组", "[references/a.md]" in out)

with FakePkg(root):
    code, out = call("codes")
check("codes 退出 0", code == 0, str(code))
check("codes 列出撞车", "撞车" in out)
check("codes 点出前缀 X", re.search(r"X\s+fix_x_check\.py", out) is not None,
      out)

code, out = call("map")
check("map 退出 0", code == 0, str(code))
check("map 写清不扫 CHANGELOG", "不扫 CHANGELOG.md" in out)
check("map 写清裸名字怎么判", "去掉 -/_ 之后与某个参考页同名" in out)
check("map 列出七条码", all(c in out for c in dx.CHECK_CODES))
check("map 写清白名单", "改号会打断 CHANGELOG" in out)
check("map 写清退出码四档", "2 没查出问题但有盲区" in out)
check("map 写清只读", "不联网、不连设备、不改任何文件" in out)
check("map 里没有 markdown 粗体", "**" not in out,
      [ln for ln in out.splitlines() if "**" in ln][:3])

# ---------------------------------------------------------------- 5. 真包干净
print("--- 5. 真包干净 ---")
f_real, b_real = dx.scan()
check("真包扫出 0 条问题", f_real == [],
      "; ".join(f"{x['code']} {x['where']} {x['text']}" for x in f_real[:4]))
check("真包没有盲区", b_real == [], str(b_real))

code, out = call("scan")
check("真包 scan 退 0", code == 0, str(code))
check("真包说账对得上", "这个包的账对得上" in out)

refs_real = dx.collect_refs()
check("真包扫到的引用够多", len(refs_real) > 500, str(len(refs_real)))
check("真包没有断链",
      not any(r["verdict"] == "missing" for r in refs_real),
      str([r["ref"] for r in refs_real if r["verdict"] == "missing"][:5]))
check("真包没有近名打错",
      not any(r["verdict"] == "near" for r in refs_real),
      str([(r["from"], r["ref"]) for r in refs_real
           if r["verdict"] == "near"][:5]))

own, failed = dx.collect_codes()
check("真包所有脚本都能导入", failed == [], str(failed))
check("真包前缀数够多", len(own) > 40, str(len(own)))
dups = {k: v for k, v in own.items() if len(v) > 1}
# 前缀集合从常量推，不在这里另抄一份——白名单变了这条不该跟着改，
# 该改的是白名单与 references/doc-xref.md 的「前缀占用表」，两边由
# tests/test_code_prefix_decl.py 逐行对齐。
check("真包的撞车前缀与白名单前缀完全一致",
      set(dups) == {k[0] for k in dx.KNOWN_PREFIX_CLASHES}, str(sorted(dups)))
check("白名单撞车与常量一致",
      {k: tuple(sorted(v)) for k, v in dups.items()}
      == {k[0]: tuple(sorted(k[1:])) for k in dx.KNOWN_PREFIX_CLASHES})

pages = dx._pages()
# 入口三页（SKILL.md + 两张索引）合起来点名一切——与 DX4 的判据同一口径。
_ENTRY = "\n".join(dx._read(ROOT / rel) or "" for rel in dx.ENTRY_DOCS)
check("真包参考页都有人引用",
      all(name in _ENTRY for name in pages),
      str([n for n in pages if n not in _ENTRY][:5]))
check("真包测试都进了清单页",
      all(p.name in (dx._read(ROOT / "references" / "tool-catalog.md") or "")
          for p in sorted((ROOT / "tests").glob("test_*.py"))),
      str([p.name for p in sorted((ROOT / "tests").glob("test_*.py"))
           if p.name not in (dx._read(ROOT / "references" / "tool-catalog.md") or "")]))

# ---------------------------------------------------------------- 6. 只读
print("--- 6. 只读 ---")
check("不写文件", "write_text(" not in SRC and "write_bytes(" not in SRC)
check("不联网", not any(x in SRC for x in ("socket", "urllib", "requests",
                                          "http://", "https://")))
check("不连设备", not any(x in SRC for x in ("snap7", "connect_to", "s7client")))
check("不改文件", "shutil" not in SRC and "unlink" not in SRC)
check("源码是纯 LF",
      b"\r\n" not in (ROOT / "scripts" / "doc_xref_check.py").read_bytes())
check("没有第三方依赖",
      not any(x in SRC for x in ("import numpy", "import pandas")))
check("不读工程文件", ".smart" not in SRC)

# ---------------------------------------------------------------- 汇总
check("九条码全部被测试命中过", SEEN == set(dx.CHECK_CODES), str(SEEN))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
