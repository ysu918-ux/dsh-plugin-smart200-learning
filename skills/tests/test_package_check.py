#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_package_check.py —— 发布自检里「入口文件体量」那几条判据（纯离线）。

package_check 原来没有回归（各项全靠发版时手跑）。这一版钉的是入口文件的体量，
所以只钉这一族，不假装把十一项都测了：

1. 判据本身：正常通过、超长报一条、带 markdown 粗体报一条、两条能同时报、消息带字段名。
2. 上限常量：单个 description 字段 1200、SKILL.md 全文 60000，且本包都在限内。
3. 本包形态：三个 description* 字段单行、无粗体、点名了主要领域与 references/。
4. 接线：check() 在本包上跑得通、不因体量报 C5；塞假判据与调小上限，看结论能不能
   走到 check() 的返回值里（只测「本包不报」测不出接线）。
5. 入口索引覆盖：入口点名的脚本/参考页要等于目录里的，索引表每行都得指一页
   （v5.125.0 之前 14 个脚本一次没进过入口，而 description 一直写着 124 个工具）。

跑法：python tests/test_package_check.py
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


import ast
import contextlib
import io
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import package_check as pc  # noqa: E402

PASS = 0
FAIL = 0
SKILL = (ROOT / "SKILL.md").read_text(encoding="utf-8")
HEAD = SKILL.split("---", 2)[1]
DESC = re.search(r"^description:\s*(.+)$", HEAD, re.M).group(1).strip()


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


# ---------------------------------------------------------------- 1 判据
print("== 1 判据 ==")
check("正常描述不报", pc.desc_issues("西门子 S7-200 SMART 学习入口") == [])
check("正好在上限不报", pc.desc_issues("x" * pc.DESC_MAX) == [])
check("超一个字符就报", len(pc.desc_issues("x" * (pc.DESC_MAX + 1))) == 1)
check("超长报的理由带实际字符数",
      str(pc.DESC_MAX + 1) in pc.desc_issues("x" * (pc.DESC_MAX + 1))[0])
check("超长报的理由带上限", str(pc.DESC_MAX) in pc.desc_issues("x" * (pc.DESC_MAX + 1))[0])
check("超长报的理由说清它是路由信号",
      "路由信号" in pc.desc_issues("x" * (pc.DESC_MAX + 1))[0])
check("粗体单独报一条", len(pc.desc_issues("a **b** c")) == 1)
check("粗体报的理由说清不需要排版",
      "排版" in pc.desc_issues("a **b** c")[0])
check("超长且带粗体报两条",
      len(pc.desc_issues("**" + "x" * (pc.DESC_MAX + 1))) == 2)
check("空描述不报（缺 description 归 C5 的另一条）", pc.desc_issues("") == [])
check("消息里带字段名（description_zh 报出来不能说是 description）",
      pc.desc_issues("x" * (pc.DESC_MAX + 1), "description_zh")[0].startswith("description_zh "))
check("description_en 也走同一条判据",
      len(pc.desc_issues("x" * (pc.DESC_MAX + 1), "description_en")) == 1)

# ---------------------------------------------------------------- 2 上限常量
print("== 2 上限常量 ==")
check("上限是 1200", pc.DESC_MAX == 1200, str(pc.DESC_MAX))
check("SKILL 全文上限是 10000", pc.SKILL_MAX == 10000, str(pc.SKILL_MAX))
check("本包 description 在限内", len(DESC) <= pc.DESC_MAX, f"{len(DESC)}")
check("本包 description 过判据", pc.desc_issues(DESC) == [], str(pc.desc_issues(DESC)))
check("本包 SKILL.md 全文在限内", len(SKILL) <= pc.SKILL_MAX, f"{len(SKILL)}")
_zh = re.search(r"^description_zh:\s*(.+)$", HEAD, re.M)
_en = re.search(r"^description_en:\s*(.+)$", HEAD, re.M)
check("本包有 description_zh", _zh is not None)
check("本包有 description_en", _en is not None)
check("本包 description_zh 在限内", len(_zh.group(1)) <= pc.DESC_MAX, f"{len(_zh.group(1))}")
check("本包 description_en 在限内", len(_en.group(1)) <= pc.DESC_MAX, f"{len(_en.group(1))}")
check("本包所有 description* 字段都过判据",
      all(pc.desc_issues(m.group(2).strip(), m.group(1)) == []
          for m in re.finditer(r"^(description[a-z_]*):\s*(.+)$", HEAD, re.M)))

# ---------------------------------------------------------------- 3 本包形态
print("== 3 本包形态 ==")
check("description 只有一行", len(re.findall(r"^description:", HEAD, re.M)) == 1)
check("description 里没有换行", "\n" not in DESC and "\r" not in DESC)
check("description 没有 markdown 粗体", "**" not in DESC)
check("description 点名 references/", "references/" in DESC)
check("description 说了只做什么", "只到 S7-200 SMART" in DESC or "范围只到" in DESC)
for _w in ("梯形图", "Modbus", "PROFINET", "HSC", "运动控制", "报警", "指针", "配方"):
    check(f"description 点名 {_w}", _w in DESC, DESC[:60])

# ---------------------------------------------------------------- 4 接线
print("== 4 接线 ==")
_issues = pc.check(ROOT)
check("本包十一项全过", _issues == [], str(_issues[:3]))
check("本包不因 description 报 C5",
      not [i for i in _issues if i["id"] == "C5"], str(_issues[:3]))

# 光测「本包不报」是测不出接线的：把调用整段删掉，本包照样不报。
# 塞一个假判据进去，看它的结论能不能走到 check() 的返回值里。
_orig = pc.desc_issues
pc.desc_issues = lambda _d, _f="description": ["__probe__ 夹具塞的假问题"]
try:
    _probed = pc.check(ROOT)
finally:
    pc.desc_issues = _orig
check("接线：desc_issues 的结论会进 C5",
      any(i["id"] == "C5" and "__probe__" in i["msg"] for i in _probed),
      str(_probed[:3]))
check("假判据摘掉后本包回到全过", pc.check(ROOT) == [])

# 全文体量那条同样要验接线：把上限调到比本包还小，看它报不报
_orig_max = pc.SKILL_MAX
pc.SKILL_MAX = 100
try:
    _small = pc.check(ROOT)
finally:
    pc.SKILL_MAX = _orig_max
check("接线：SKILL.md 超上限会进 C5",
      any(i["id"] == "C5" and "SKILL.md" in i["msg"] and "超过上限" in i["msg"]
          for i in _small), str(_small[:3]))
check("上限调回去后本包回到全过", pc.check(ROOT) == [])

# 字段级接线：只卡 `description:` 是 v5.124.0 的漏洞（description_zh 涨到 6,254 字符
# 没人管）。把单字段上限调小，三个字段都得被报出来。
_orig_d = pc.DESC_MAX
pc.DESC_MAX = 100
try:
    _small2 = pc.check(ROOT)
finally:
    pc.DESC_MAX = _orig_d
check("接线：description_zh 与 description_en 也会被卡",
      any("description_zh" in i["msg"] for i in _small2)
      and any("description_en" in i["msg"] for i in _small2), str(_small2[:4]))
check("单字段上限调回去后本包回到全过", pc.check(ROOT) == [])

# ---------------------------------------------------------------- 5 入口索引覆盖
print("== 5 入口索引覆盖 ==")
# v5.125.0 之前 SKILL.md 只提了 110 个脚本，14 个脚本一次没进过入口——
# 而 description 一直写着「124 个工具」。这一节把「入口点名了什么」钉住。
# v5.139.0 起「入口」是三页：SKILL.md 只留处方与铁律，两张索引表各自成页。
# 判据不变（点名的脚本 / 页 = 实际的脚本 / 页），只是从「一页点名」变成「三页合起来点名」。
TOOLIDX = (ROOT / "references" / "tool-index.md").read_text(encoding="utf-8")
ENTRY = (SKILL, (ROOT / "references" / "routing-index.md").read_text(encoding="utf-8"),
         TOOLIDX)
_entry_named = set()
_entry_pages = set()
for _t in ENTRY:
    _entry_named |= set(re.findall(r"`([a-z0-9_]+\.py)`", _t))
    _entry_pages |= set(re.findall(r"references/([a-z0-9\-]+\.md)", _t))
_all_py = {p.name for p in (ROOT / "scripts").glob("*.py")}
check("入口三页点名的脚本数 = scripts/ 下的脚本数",
      _entry_named >= _all_py, f"没进入口：{sorted(_all_py - _entry_named)}")
_all_pages = {p.name for p in (ROOT / "references").glob("*.md")}
check("入口三页点名的参考页 = references/ 下的页",
      _entry_pages >= _all_pages, f"没进入口：{sorted(_all_pages - _entry_pages)}")
check("入口点名的页都真实存在", _entry_pages <= _all_pages,
      f"不存在的页：{sorted(_entry_pages - _all_pages)}")
_rows = [l for l in TOOLIDX.split("\n") if l.startswith("| `")]
check("工具索引表至少 120 行", len(_rows) >= 120, str(len(_rows)))
check("索引表每行都带一页", all("references/" in r or "README.md" in r for r in _rows),
      str([r[:40] for r in _rows if "references/" not in r and "README.md" not in r][:3]))

# ---------------------------------------------------------------- 6 行尾与 BOM
# 这一节是被真事逼出来的：128 个脚本里有 1 个（`version_check.py`）整份是 CRLF，
# 三个 `scripts/*.json` 也是 CRLF，而其余 127 个脚本是纯 LF。没有门禁，
# 谁在 Windows 上存一次就多一个——一份仓库两种行尾，diff 与合并都跟着乱。
# 参考页反过来是 CRLF（那是有意的，逐页有测试钉着），所以这里只判源码与数据。
print("== 6 行尾与 BOM ==")
# 用 rglob 而不是 glob：`tests/fixtures/` 这种子目录里也有源码，
# 只扫顶层时门禁说「全包纯 LF」，归档里却还躺着一个 CRLF 文件（v5.145.0 就是这样漏的）。
_src = ([p for p in sorted((ROOT / "scripts").rglob("*.py"))]
        + [p for p in sorted((ROOT / "scripts").rglob("*.json"))]
        + [p for p in sorted((ROOT / "scripts").rglob("*.jsonl"))]
        + [p for p in sorted((ROOT / "tests").rglob("*.py"))]
        + [p for p in sorted((ROOT / "evals").rglob("*.py"))])
check("扫到的源码与数据文件数合理（≥120）", len(_src) >= 120, str(len(_src)))
_crlf = [p.name for p in _src if b"\r\n" in p.read_bytes()]
check("源码与数据文件都是纯 LF（不许 CRLF）", not _crlf, str(_crlf))
_bom = [p.name for p in _src if p.read_bytes()[:3] == b"\xef\xbb\xbf"]
check("源码与数据文件都不带 BOM", not _bom, str(_bom))
# 参考页是有意用 CRLF 的：不判「必须 CRLF」，但要判「不许变成纯 LF 之后又混进 BOM」。
_md_bom = [p.name for p in sorted((ROOT / "references").glob("*.md"))
           if p.read_bytes()[:3] == b"\xef\xbb\xbf"]
check("参考页都不带 BOM", not _md_bom, str(_md_bom))

# --------------------------------------------------- 6b C11：发布门禁自己也会查行尾
# 上面这一节是回归在查，但回归**不是发布链的一环**——发布链是
# 「`package_check` → `build_zip` → 干净解包复验」，三环原先全都不看行尾，
# 所以「十项全绿、zip 里躺着 CRLF」是可能的。v5.163.0 把这条提到 C11，
# 这里钉两件事：① 本包跑 C11 不报；② 真塞一份 CRLF 进去，C11 必须报。
_pc_src = (ROOT / "scripts" / "package_check.py").read_text(encoding="utf-8")
check("package_check 里有 C11（行尾与 BOM）", '"C11"' in _pc_src)
check("C11 只扫源码与数据文件、不扫参考页（参考页有意混用）",
      "references" not in _pc_src.split('"C11"')[1].split("return issues")[0])

with tempfile.TemporaryDirectory() as _td:
    _r = Path(_td) / "pkg"
    (_r / "scripts").mkdir(parents=True)
    (_r / "tests").mkdir(parents=True)
    (_r / "SKILL.md").write_text("---\nname: x\nversion: 0.0.1\n---\n", encoding="utf-8")
    _probe = _r / "scripts" / "probe.py"
    _probe.write_bytes(b"x = 1\n")
    _clean = [i for i in pc.check(_r) if i["id"] == "C11"]
    _probe.write_bytes(b"x = 1\r\n")
    _dirty = [i for i in pc.check(_r) if i["id"] == "C11"]
check("C11：纯 LF 不报", not _clean, str(_clean))
check("C11：塞一份 CRLF 必须报", len(_dirty) == 1 and "probe.py" in _dirty[0]["file"],
      str(_dirty))
check("C11 的报错里带可操作的修法（write_bytes / newline）",
      bool(_dirty) and "newline" in _dirty[0]["msg"], str(_dirty[:1]))

# ---------------------------------- 7 声明 vs 发出：幽灵判据必须被抓出来
# v5.164.0 咬到的：头部写着「C6 路由资源齐全」，代码里从来**没发出过一个 `"C6"`**。
# 幽灵判据比没有判据更坏——读者看头部以为有人看着，而实际那道缝一直开着
# （C2 只认带 `references/` 前缀的写法，`SKILL.md` 里的裸名字它抓不到）。
# 这是 `exit_contract_check` 的 EC8（「头里声明的码」vs「代码里 return 的码」）
# 在检查项上的同一件事：**对外承诺必须等于实际行为**。
_declared = set(re.findall(r"^(C\d+)\s+\S", _pc_src, re.M))
# 代码里发一个检查项有两种写法：`{"id": "C9", ...}` 与 `print(f"[C1] FAIL：…")`。
# 只认引号紧贴的那种会漏掉 C1——它只在 zip 模式下打印，不发 issue dict。
#
# **先去掉注释行再扫**：源码注释里写着「代码里从来没发出过一个 C6」这种句子，
# 不去注释就会把「说明文字里提到的码」当成「真的发出过」。第一版就是这么假绿的
# ——注入「C6 变幽灵」之后这条判据照样 PASS，因为注释里那个被引号括起来的 C6
# 骗过了正则。这和 5.157.0 那个 `or` 分支、`test_clock_check` 的「有没有 RTC」
# 是同一族：**判据的输入里混进了「关于判据的讨论」**。
_pc_code = "\n".join(l for l in _pc_src.splitlines() if not l.lstrip().startswith("#"))
_emitted = {f"C{n}" for n in re.findall(r'[\["]C(\d+)[\]"]', _pc_code)}
check("头部声明的 C 项与代码里真的发出的 C 项完全相同",
      _declared == _emitted, f"声明 {sorted(_declared)} / 发出 {sorted(_emitted)}")
check("声明的 C 项是连续的 C1..C11（缺号说明有一项被悄悄删了）",
      _declared == {f"C{i}" for i in range(1, len(_declared) + 1)}, str(sorted(_declared)))

# ---------------------------------- 8 十一项逐项反向测试（C1–C10）
# 这一节补的是欠账：`package_check` 是发布门禁，可它的十项里原先只有 C5 与 C11
# 有回归，C1–C4、C6–C10 全靠发版时手跑。**判据没被反向测过，就等于没人知道它会不会响**
# ——正则漏一种写法、白名单多一个文件，全都不报，而门禁照样打「PASS」。
_work = Path(tempfile.mkdtemp())
_pkgdir = _work / "pkg"
shutil.copytree(ROOT, _pkgdir,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))

# 反斜杠用 chr(92) 造：源码里直接写两个反斜杠，在 Git Bash 的 heredoc 里会被 MSYS
# 的路径转换吃掉（变成 `/`），于是注入的根本不是盘符路径、判据当然不响。
_BS = chr(92)


def _apply(edits: dict[str, bytes | None]) -> dict[str, bytes | None]:
    """按 edits 改副本（值为 None 表示删除），返回可用于还原的快照。"""
    saved: dict[str, bytes | None] = {}
    for rel, data in edits.items():
        fp = _pkgdir / rel
        saved[rel] = fp.read_bytes() if fp.is_file() else None
        if data is None:
            if fp.is_file():
                fp.unlink()
        else:
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_bytes(data)
    return saved


def _restore(saved: dict[str, bytes | None]) -> None:
    for rel, data in saved.items():
        fp = _pkgdir / rel
        if data is None:
            if fp.is_file():
                fp.unlink()
        else:
            fp.write_bytes(data)


def _ids_of(edits: dict[str, bytes | None]) -> set[str]:
    """注入一批改动，跑一次 check()，返回报出的 id 集合，然后还原。"""
    saved = _apply(edits)
    try:
        return {i["id"] for i in pc.check(_pkgdir)}
    finally:
        _restore(saved)


_sk = (ROOT / "SKILL.md").read_bytes()
_dw = (ROOT / "references" / "dio-wiring.md").read_bytes()
_hsc = (ROOT / "scripts" / "hsc_check.py").read_bytes()

# 分组规则只有一条：**碰同一份文件的用例不能同组**（后一个注入会盖掉前一个）。
# 碰不同文件的合在一起跑——一次 check 验多例，省的是那 4 秒 × 次。
# SKILL.md 上有 5 例，所以最少 5 组；其余按「不撞文件」塞进去。
_G1 = {  # SKILL: C3 盘符 · dio-wiring: C2 断链 · 另三例各碰自己的文件
    "SKILL.md": _sk.replace(b"version:", f'note: "D:{_BS}PLC{_BS}x"\nversion:'.encode(), 1),
    "references/dio-wiring.md": _dw + b"\n[x](references/no-such-page.md)\n",
    "docs/a/b/c.md": b"# x\n",
    "scripts/rules.json": None,
    "tests/run_golden.py": None,
}
_G2 = {  # SKILL: C4 版本号 · dio-wiring: C2 工具名 · hsc: C3 盘符
    "SKILL.md": re.sub(rb"^version: .*$", b"version: 5.x", _sk, count=1, flags=re.M),
    "references/dio-wiring.md": _dw + b"\n`no_such_tool.py`\n",
    "scripts/hsc_check.py": _hsc + f'\n_ABS = "D:{_BS}PLC{_BS}x"\n'.encode(),
}
_G3 = {  # SKILL: C5 缺 description · hsc: C9 语法错
    "SKILL.md": re.sub(rb"^description: .*$", b"", _sk, count=1, flags=re.M),
    "scripts/hsc_check.py": _hsc + b"\ndef f(:\n",
}
_G4 = {"SKILL.md": _sk + "\n详见 `no-such-page.md`。\n".encode()}
_G5 = {"SKILL.md": _sk + "\n详见 `references/no-such-page.md`。\n".encode()}

_ids: dict[str, set[str]] = {}
try:
    # C1 在 main() 里（zip 顶层目录），不碰副本，单独造一个双顶层 zip
    _badzip = _work / "two-tops.zip"
    with zipfile.ZipFile(_badzip, "w") as _zf:
        _zf.writestr("a/x.txt", "1")
        _zf.writestr("b/y.txt", "2")
    _argv = sys.argv
    _buf = io.StringIO()
    try:
        sys.argv = ["package_check.py", "--zip", str(_badzip)]
        with contextlib.redirect_stdout(_buf):
            _rc1 = pc.main()
    finally:
        sys.argv = _argv
    check("C1：zip 两个顶层目录必须报（且退 1）",
          _rc1 == 1 and "[C1]" in _buf.getvalue(), _buf.getvalue()[:120])

    for _name, _edits in (("g1", _G1), ("g2", _G2), ("g3", _G3),
                          ("g4", _G4), ("g5", _G5)):
        _ids[_name] = _ids_of(_edits)
    check("五组都跑了（每组的注入都不撞同一份文件）", len(_ids) == 5, str(sorted(_ids)))

    _base = pc.check(_pkgdir)
    check("副本基线干净（每一组都是在这份干净副本上注入，跑完还原）",
          not _base, str(_base[:3]))

    check("C2：md 里引一个不存在的 references 页必须报", "C2" in _ids["g1"])
    check("C2：md 里点一个不存在的工具名必须报", "C2" in _ids["g2"])
    check("C3：脚本里写死盘符路径必须报", "C3" in _ids["g2"])
    check("C3：frontmatter 里写死盘符路径必须报", "C3" in _ids["g1"])
    check("C4：version 不是语义化版本必须报", "C4" in _ids["g2"])
    check("C5：frontmatter 缺 description 必须报", "C5" in _ids["g3"])
    check("C6：SKILL.md 里的裸 md 名悬空必须报（C2 抓不到这一种）",
          "C6" in _ids["g4"])
    check("C6：带前缀的悬空引用 C2 与 C6 都报", {"C2", "C6"} <= _ids["g5"],
          str(_ids["g5"]))
    check("C7：目录层级超过两级必须报", "C7" in _ids["g1"])
    check("C8：smart200ctl 缺 rules.json 必须报", "C8" in _ids["g1"])
    check("C9：语法错误的 .py 必须报", "C9" in _ids["g3"])
    check("C10：缺 golden 回归入口必须报", "C10" in _ids["g1"])
finally:
    shutil.rmtree(_work, ignore_errors=True)

print()
print("== 7 回归自己会不会瞎 ==")
# v5.180.0：改一个脚本把错误文本从 stdout 挪到 stderr，三个测试当场红——
# 它们只 redirect stdout。反过来更坏：`check("H6 不该出现", "H6" not in out)`
# 这种**否定式断言**，看不见 stderr 就是**永远为真**，两边一起绿。
# 判据不需要知道「哪个脚本往哪股流印」，只看回归自己的写法：
# 文件里出现否定式断言（`not in out`），就必须同时收 stderr。
_STREAM_NEG = re.compile(r"not in (out|o|buf|text|s)\b")
_only_stdout: list[str] = []
_no_stdout: list[str] = []
for _p in sorted((ROOT / "tests").glob("test_*.py")):
    _s = _p.read_text(encoding="utf-8", errors="replace")
    # 前提：这个文件真的在截流。没有 `redirect_stdout` 的文件里，`not in o` 里的 `o`
    # 是列表或集合（`test_boundary_decl` 就是 `x not in o` 比 BOUNDARY 条目），
    # 跟流没关系——那是**前提不成立**，不是给它开例外。
    if "redirect_stdout" not in _s or not _STREAM_NEG.search(_s):
        continue
    if "redirect_stderr" not in _s:
        _only_stdout.append(_p.name)
    elif "redirect_stdout" not in _s:
        _no_stdout.append(_p.name)
check("有否定式断言的回归都同时收了 stderr（否则那条断言永远为真）",
      not _only_stdout, str(_only_stdout))
check("收 stderr 的回归也收 stdout（只收一边等于没比）", not _no_stdout, str(_no_stdout))


def _blind_hits(src: str) -> list[str]:
    """把上面那段判断抽出来，好拿合成源码验它能红。"""
    if "redirect_stdout" not in src:
        return []
    if not _STREAM_NEG.search(src):
        return []
    return [] if "redirect_stderr" in src else ["x"]


_BLIND = (
    "def run(argv):\n"
    "    buf = io.StringIO()\n"
    "    with contextlib.redirect_stdout(buf):\n"
    "        rc = tool.main(argv)\n"
    "    return rc, buf.getvalue()\n"
    "\n"
    "check('H6 不该出现', 'H6' not in out)\n"
)
_SEEING = _BLIND.replace("contextlib.redirect_stdout(buf)",
                         "contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf)")
check("判据能红：只收 stdout 却写否定式断言 → 抓到", _blind_hits(_BLIND) == ["x"])
check("判据不冤枉：两股流都收 → 不报", _blind_hits(_SEEING) == [])
check("判据不冤枉：没有否定式断言 → 不报（收不收 stderr 是它自己的事）",
      _blind_hits("with contextlib.redirect_stdout(buf):\n    pass\n") == [])

# ---- 7b 恒真断言：`check("某件事", True)` ----
# v5.182.0 实测两处：`check("map 与 --map 一起出", True)`、
# `ok("信号板计数单独算", True)`——名字写得像验过，实际**什么都没验**，
# 而且这种断言永远不会红，所以没人会发现。
# 但 `check(name, True)` 有一个**正当**用法：try/except 里
# `try: 不该抛的东西抛了 → check(name, False)` / `except: check(name, True)`。
# 判据据此区分，不需要开例外：**同一个名字在文件里另有 `check(name, False)` 才算正当**。
_TAUT_NAMES = {"check", "ok"}


def _taut_hits(src: str) -> list[str]:
    """返回「恒真且没有配套 False」的断言名。"""
    t = ast.parse(src)
    trues: list[tuple[str, int]] = []
    falses: set[str] = set()
    for n in ast.walk(t):
        if not (isinstance(n, ast.Call) and getattr(n.func, "id", "") in _TAUT_NAMES):
            continue
        if len(n.args) < 2:
            continue
        _name = n.args[0]
        if not isinstance(_name, (ast.Constant, ast.JoinedStr)):
            continue
        _key = ast.unparse(_name)
        _v = n.args[1]
        if isinstance(_v, ast.Constant) and _v.value is True:
            trues.append((_key, n.lineno))
        elif isinstance(_v, ast.Constant) and _v.value is False:
            falses.add(_key)
    return [f"{k}:L{ln}" for k, ln in trues if k not in falses]


_TAUT: list[str] = []
for _p in sorted((ROOT / "tests").glob("test_*.py")):
    try:
        _TAUT += [f"{_p.name}:{h}" for h in _taut_hits(_p.read_text(encoding="utf-8",
                                                                 errors="replace"))]
    except SyntaxError:
        continue
check("没有「恒真断言」（`check(名, True)` 且文件里没有配套的 `check(名, False)`）",
      not _TAUT, str(_TAUT))

_PLACEHOLDER = 'check("map 与 --map 一起出", True)\n'
check("判据能红：光写 True 的占位断言被抓到", _taut_hits(_PLACEHOLDER) == ["'map 与 --map 一起出':L1"],
      str(_taut_hits(_PLACEHOLDER)))
_TRY_IDIOM = (
    "try:\n"
    "    tool.f()\n"
    "    check('不该抛', False, '没抛')\n"
    "except ValueError:\n"
    "    check('不该抛', True)\n"
)
check("判据不冤枉 try/except 的正当写法（有配套 False）",
      _taut_hits(_TRY_IDIOM) == [], str(_taut_hits(_TRY_IDIOM)))
_NON_LITERAL = (
    "check('结果', some_bool)\n"
    "check('条件', 1 == 1)\n"
)
check("判据不冤枉变量与表达式（只认字面量 True）",
      _taut_hits(_NON_LITERAL) == [], str(_taut_hits(_NON_LITERAL)))

print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
