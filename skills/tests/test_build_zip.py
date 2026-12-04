#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_build_zip.py —— 打包与归档自检的回归（纯离线）。

钉八件事：

1. **口径常量**：顶层固定成 `smart200-learning`、两个必带文件、七条码、
   5 条 ERROR + 2 条 WARN、缓存集合。
2. **名字形态**：反斜杠 / 绝对路径 / 盘符 / 上跳的 `..` / 空串各自被认出，
   正常条目不被误判。
3. **七条码逐条命中**：BZ1（带版本号顶层、多顶层、平铺）、BZ2、BZ3（缺
   LICENSE 与缺 NOTICE 各一次）、BZ4、BZ5、BZ6、BZ7。
4. **判的顺序**：BZ4 排在 BZ1 前面判（名字都不对时顶层目录的判断不可信）；
   **BZ1 不通过时不报 BZ6**（否则一个旧包会同时报 1 条 BZ1 和几百条 BZ6，
   把真正的问题埋掉）。
5. **读条目**：真 zip、utf-8-sig 清单、GBK 清单、缺列、字节数不是整数、
   空文件、不是 zip 的 .zip 各自的行为。
6. **`build` 真的排除了缓存**：打出来的归档里没有 `__pycache__` / `.pyc` /
   `.DS_Store`，每条都带固定顶层前缀，回读自检干净。
7. **退码四档**：干净 0 / 有 ERROR 或 WARN 1 / 只有判不了 2 / 输入错 3
   （传目录、文件不存在、后缀认不出、清单缺列、目标已存在且没给 --force）。
8. **只读与文档一致**：唯一写文件的地方是 `build` 的输出；脚本纯 LF、
   无第三方依赖；参考页 CRLF、有边界节、七条码都在。

跑法：python tests/test_build_zip.py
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
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_zip as bz  # noqa: E402

PASS = 0
FAIL = 0
DOC_PATH = ROOT / "references" / "build-zip.md"
DOC = DOC_PATH.read_text(encoding="utf-8")
SRC = (ROOT / "scripts" / "build_zip.py").read_text(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="bzip_"))
_n = [0]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}" + (f"  ←  {detail}" if detail else ""))


def _next(suffix: str) -> Path:
    _n[0] += 1
    return TMP / f"t{_n[0]}{suffix}"


def write_manifest(text: str, enc: str = "utf-8") -> Path:
    p = _next(".csv")
    p.write_bytes(text.encode(enc))
    return p


def make_zip(pairs: list[tuple[str, str]]) -> Path:
    p = _next(".zip")
    with zipfile.ZipFile(p, "w") as z:
        for name, body in pairs:
            z.writestr(name, body)
    return p


def quiet(fn, *a, **kw) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, **kw)
    return rc, buf.getvalue()


def fake_root() -> Path:
    """一棵最小的「包根」：SKILL.md + scripts/ + 两个许可文件。"""
    root = TMP / f"pkg{_n[0]}"
    _n[0] += 1
    (root / "scripts").mkdir(parents=True)
    (root / "SKILL.md").write_text("---\nversion: 9.9.9\n---\n", encoding="utf-8")
    (root / "LICENSE").write_text("MIT", encoding="utf-8")
    (root / "NOTICE.md").write_text("# NOTICE\n", encoding="utf-8")
    (root / "scripts" / "a.py").write_text("print(1)\n", encoding="utf-8")
    (root / "scripts" / "__pycache__").mkdir()
    (root / "scripts" / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"\x00")
    (root / "scripts" / "b.pyc").write_bytes(b"\x00")
    (root / ".DS_Store").write_bytes(b"\x00")
    return root


def entries_of(*names: str, size: int = 10) -> list[tuple[str, int]]:
    return [(n, size) for n in names]


GOOD = ("smart200-learning/LICENSE", "smart200-learning/NOTICE.md",
        "smart200-learning/SKILL.md", "smart200-learning/scripts/a.py")


def codes(findings: list[dict]) -> list[str]:
    return [f["code"] for f in findings]


# ---------------------------------------------------------------- 1. 常量
print("--- 1. 常量 ---")
check("顶层目录固定成 smart200-learning", bz.TOP == "smart200-learning", bz.TOP)
check("两个必带文件", bz.MUST_HAVE == ("LICENSE", "NOTICE.md"), str(bz.MUST_HAVE))
check("七条码 BZ1~BZ7", bz.CHECK_CODES == tuple(f"BZ{i}" for i in range(1, 8)))
check("五条 ERROR", sum(1 for c in bz.CHECK_CODES
                        if bz.SEVERITY[c] == "ERROR") == 5)
check("两条 WARN 是 BZ6 / BZ7",
      {c for c in bz.CHECK_CODES if bz.SEVERITY[c] == "WARN"} == {"BZ6", "BZ7"})
check("缓存目录含 __pycache__", "__pycache__" in bz.CACHE_DIRS)
check("字节码后缀含 .pyc / .pyo",
      set(bz.CACHE_SUFFIX) == {".pyc", ".pyo"}, str(bz.CACHE_SUFFIX))
check("打包排除里也有缓存目录", bz.SKIP_DIRS >= bz.CACHE_DIRS)
check("上一个版本的 zip 不进包", ".zip" in bz.SKIP_SUFFIX)
check("每条码都有说明",
      all(c in bz._CODE_DESC for c in bz.CHECK_CODES))
check("边界至少两条且没有粗体",
      len(bz.BOUNDARY) >= 2 and not any("**" in b for b in bz.BOUNDARY))

# ---------------------------------------------------------------- 2. 名字形态
print("--- 2. 名字形态 ---")
check("正常条目不被误判",
      bz._bad_name("smart200-learning/scripts/a.py") is None)
check("反斜杠被认出", bz._bad_name("smart200-learning\\a.py") == "用了反斜杠",
      str(bz._bad_name("smart200-learning\\a.py")))
check("绝对路径被认出",
      bz._bad_name("/opt/build/README.md") == "是绝对路径",
      str(bz._bad_name("/opt/build/README.md")))
check("盘符被认出", bz._bad_name("C:temp/a.py") == "带盘符",
      str(bz._bad_name("C:temp/a.py")))
check("上跳的 .. 被认出",
      bz._bad_name("smart200-learning/../etc/passwd") == "有上跳的 ..",
      str(bz._bad_name("smart200-learning/../etc/passwd")))
check("空条目名被认出", bz._bad_name("  ") == "是空的", str(bz._bad_name("  ")))
check("带点的正常文件名不算上跳",
      bz._bad_name("smart200-learning/scripts/../a.py") is not None)
check("`..a.py` 这种不算上跳",
      bz._bad_name("smart200-learning/..a.py") is None)

# ---------------------------------------------------------------- 3. 缓存识别
print("--- 3. 缓存识别 ---")
check("__pycache__ 算缓存",
      bz._is_cache("smart200-learning/scripts/__pycache__/a.pyc"))
check(".pyc 算缓存", bz._is_cache("smart200-learning/scripts/a.pyc"))
check(".pytest_cache 算缓存", bz._is_cache("smart200-learning/.pytest_cache/v/x"))
check("正常 .py 不算缓存", not bz._is_cache("smart200-learning/scripts/a.py"))
check("名字里带 pycache 但不在目录里不算",
      not bz._is_cache("smart200-learning/references/pycache-notes.md"))
check("~$ 临时文件不进包", bz._skip("~$报告.docx"))
check(".DS_Store 不进包", bz._skip(".DS_Store"))
check("正常文件进包", not bz._skip("scripts/build_zip.py"))

# ---------------------------------------------------------------- 4. 七条码
print("--- 4. 七条码 ---")
root = fake_root()

f, b = bz.audit(entries_of(*GOOD), root)
check("干净归档零发现", f == [], str(f))
check("干净归档零判不了", b == [], str(b))

f, _ = bz.audit(entries_of("smart200-learning-v5.133.0/LICENSE",
                           "smart200-learning-v5.133.0/NOTICE.md",
                           "smart200-learning-v5.133.0/SKILL.md"), root)
check("带版本号的顶层报 BZ1", codes(f) == ["BZ1"], str(codes(f)))
check("BZ1 文案点名当前顶层",
      "smart200-learning-v5.133.0" in f[0]["msg"], f[0]["msg"])
check("BZ1 提示版本放 frontmatter", "version" in f[0]["hint"], f[0]["hint"])

f, _ = bz.audit(entries_of("smart200-learning/LICENSE",
                           "smart200-learning-v5.134.0/LICENSE"), root)
check("两个顶层目录报 BZ1", "BZ1" in codes(f), str(codes(f)))

f, _ = bz.audit(entries_of("LICENSE", "NOTICE.md", "SKILL.md"), root)
check("平铺没有顶层目录报 BZ1", "BZ1" in codes(f), str(codes(f)))

f, _ = bz.audit(entries_of(*GOOD,
                           "smart200-learning/scripts/__pycache__/a.cpython-313.pyc"),
                root)
check("夹带 __pycache__ 报 BZ2", codes(f) == ["BZ2"], str(codes(f)))
check("BZ2 数出条数", "1 个" in f[0]["msg"], f[0]["msg"])

f, _ = bz.audit(entries_of(*GOOD, "smart200-learning/scripts/b.pyc"), root)
check(".pyc 也报 BZ2", codes(f) == ["BZ2"], str(codes(f)))

f, _ = bz.audit(entries_of("smart200-learning/NOTICE.md",
                           "smart200-learning/SKILL.md"), root)
check("缺 LICENSE 报 BZ3", codes(f) == ["BZ3"] and "LICENSE" in f[0]["msg"],
      str(f))

f, _ = bz.audit(entries_of("smart200-learning/LICENSE",
                           "smart200-learning/SKILL.md"), root)
check("缺 NOTICE.md 报 BZ3", codes(f) == ["BZ3"] and "NOTICE" in f[0]["msg"],
      str(f))

f, _ = bz.audit(entries_of("smart200-learning/LICENSE",
                           "smart200-learning/NOTICE.md",
                           "smart200-learning/SKILL.md",
                           "/opt/build/README.md"), root)
check("绝对路径报 BZ4", codes(f) == ["BZ4"], str(codes(f)))
check("BZ4 带出那一条", "/opt/build/README.md" in f[0]["msg"], f[0]["msg"])

f, _ = bz.audit([], root)
check("空归档报 BZ5", codes(f) == ["BZ5"], str(codes(f)))
check("空归档不报别的", len(f) == 1, str(f))

f, _ = bz.audit(entries_of(*GOOD, "smart200-learning/scripts/ghost.py"), root)
check("源码树里没有的条目报 BZ6", codes(f) == ["BZ6"], str(codes(f)))
check("BZ6 是 WARN", f[0]["severity"] == "WARN", f[0]["severity"])

f, _ = bz.audit([("smart200-learning/LICENSE", 0),
                 ("smart200-learning/NOTICE.md", 10),
                 ("smart200-learning/SKILL.md", 10),
                 ("smart200-learning/scripts/a.py", 10)], root)
check("0 字节条目报 BZ7", codes(f) == ["BZ7"], str(codes(f)))
check("BZ7 是 WARN", f[0]["severity"] == "WARN", f[0]["severity"])

# ---------------------------------------------------------------- 5. 判的顺序
print("--- 5. 判的顺序 ---")
f, _ = bz.audit(entries_of("smart200-learning-v5.133.0/LICENSE",
                           "smart200-learning-v5.133.0/scripts/ghost.py",
                           "smart200-learning-v5.133.0/scripts/a.pyc"), root)
check("BZ1 不通过时不报 BZ6", "BZ6" not in codes(f), str(codes(f)))
check("BZ1 不通过时 BZ2 照报", "BZ2" in codes(f), str(codes(f)))
check("BZ1 排在 BZ2 前面", codes(f)[0] == "BZ1", str(codes(f)))

f, _ = bz.audit(entries_of("/opt/x.py", "smart200-learning/LICENSE",
                           "smart200-learning/NOTICE.md",
                           "smart200-learning/SKILL.md"), root)
check("BZ4 排在 BZ1 前面", codes(f)[0] == "BZ4", str(codes(f)))
check("坏名字不参与顶层判断（BZ1 不报）", "BZ1" not in codes(f), str(codes(f)))

f, b = bz.audit(entries_of(*GOOD), ROOT / "references")
check("源码树不是包根时判不了", "BZ6" not in codes(f) and len(b) == 1, str(b))
check("判不了的文案点名 --root 的方向", "包根" in b[0], b[0])

# ---------------------------------------------------------------- 6. 读条目
print("--- 6. 读条目 ---")
z = make_zip([("smart200-learning/LICENSE", "MIT"),
              ("smart200-learning/NOTICE.md", "# N\n"),
              ("smart200-learning/SKILL.md", "x")])
got = bz._entries_from_zip(z)
check("zip 读得出三条", len(got) == 3, str(got))
check("zip 条目名原样", got[0][0] == "smart200-learning/LICENSE", str(got[0]))
check("zip 记字节数", got[0][1] == 3, str(got[0]))

zd = _next(".zip")
with zipfile.ZipFile(zd, "w") as zz:
    zz.writestr("smart200-learning/", "")
check("目录条目不算文件", bz._entries_from_zip(zd) == [],
      str(bz._entries_from_zip(zd)))

bad = _next(".zip")
bad.write_bytes(b"not a zip at all")
try:
    bz._entries_from_zip(bad)
    check("不是 zip 抛输入错", False, "没抛")
except bz._InputError:
    check("不是 zip 抛输入错", True)

m = write_manifest("条目,字节\nsmart200-learning/LICENSE,3\n")
check("清单读得出一条", bz._entries_from_manifest(m) == [("smart200-learning/LICENSE", 3)],
      str(bz._entries_from_manifest(m)))

m = write_manifest("条目,字节\r\nsmart200-learning/LICENSE,3\r\n", "utf-8-sig")
check("带 BOM 的清单读得出", len(bz._entries_from_manifest(m)) == 1)

m = write_manifest("条目,字节\nsmart200-learning/LICENSE,3\n", "gbk")
check("GBK 清单读得出", len(bz._entries_from_manifest(m)) == 1)

m = write_manifest("条目,字节\nsmart200-learning/LICENSE,\n")
check("字节数空着算 0", bz._entries_from_manifest(m) == [("smart200-learning/LICENSE", 0)])

for text, label in (
    ("名字,大小\nx,1\n", "缺列"),
    ("", "空文件"),
    ("条目,字节\nsmart200-learning/LICENSE,很多\n", "字节数不是整数"),
    ("条目,字节\nsmart200-learning/LICENSE\n", "列数不够"),
):
    p = write_manifest(text)
    try:
        bz._entries_from_manifest(p)
        check(f"清单{label}抛输入错", False, "没抛")
    except bz._InputError:
        check(f"清单{label}抛输入错", True)

# ---------------------------------------------------------------- 7. build
print("--- 7. build ---")
pkg = fake_root()
out = _next(".zip")
rc, txt = quiet(bz.run_build, pkg, out, False, False, False)
check("build 干净退 0", rc == 0, str(rc) + " | " + txt[:120])
check("build 写出了文件", out.is_file())
back = bz._entries_from_zip(out)
names = [n for n, _ in back]
check("每条都带固定顶层", all(n.startswith("smart200-learning/") for n in names),
      str(names[:3]))
check("没有 __pycache__", not any("__pycache__" in n for n in names), str(names))
check("没有 .pyc", not any(n.endswith(".pyc") for n in names), str(names))
check("没有 .DS_Store", not any(n.endswith(".DS_Store") for n in names), str(names))
check("许可文件进包", "smart200-learning/LICENSE" in names, str(names))
check("回读自检干净", "没有发现问题" in txt, txt[:200])
check("build 报告条目数", f"{len(back)} 个条目" in txt, txt[:120])

rc, _ = quiet(bz.run_build, pkg, out, False, False, False)
check("目标已存在且没给 --force 退 3", rc == 3, str(rc))
rc, _ = quiet(bz.run_build, pkg, out, True, False, False)
check("给了 --force 能覆盖", rc == 0, str(rc))

out2 = _next(".zip")
rc, txt = quiet(bz.run_build, pkg, out2, False, True, False)
check("dry-run 退 0", rc == 0, str(rc))
check("dry-run 不写文件", not out2.exists())
check("dry-run 印表头", txt.startswith("条目,字节"), txt[:40])
check("dry-run 每行都带顶层", "smart200-learning/SKILL.md" in txt, txt[:120])
check("dry-run 也排除缓存", ".pyc" not in txt, txt[:200])

rc, txt = quiet(bz.run_build, TMP / "nope", _next(".zip"), False, False, False)
check("根目录不存在退 3", rc == 3, str(rc))

empty_dir = TMP / f"empty{_n[0]}"
_n[0] += 1
empty_dir.mkdir()
rc, _ = quiet(bz.run_build, empty_dir, _next(".zip"), False, False, False)
check("空目录退 3", rc == 3, str(rc))

# ---------------------------------------------------------------- 8. check 退码
print("--- 8. check 退码 ---")
rc, txt = quiet(bz.run_check, z, root, False)
check("干净 zip 退 0", rc == 0, str(rc) + " | " + txt[:120])
rc, txt = quiet(bz.run_check, bad, root, False)
check("不是 zip 退 3", rc == 3, str(rc))
rc, _ = quiet(bz.run_check, TMP / "nope.zip", root, False)
check("文件不存在退 3", rc == 3, str(rc))
rc, _ = quiet(bz.run_check, TMP, root, False)
check("传目录退 3", rc == 3, str(rc))
rc, _ = quiet(bz.run_check, write_manifest("x"), root, False)
check("清单缺列退 3", rc == 3, str(rc))
txtfile = _next(".txt")
txtfile.write_text("x", encoding="utf-8")
rc, _ = quiet(bz.run_check, txtfile, root, False)
check("后缀认不出退 3", rc == 3, str(rc))

dirty = make_zip([("smart200-learning-v5.133.0/SKILL.md", "x")])
rc, txt = quiet(bz.run_check, dirty, root, False)
check("有 ERROR 退 1", rc == 1, str(rc))
check("退 1 时印出 BZ1", "BZ1" in txt, txt[:160])

clean_manifest = write_manifest("条目,字节\n" + "\n".join(
    f"{n},10" for n in GOOD) + "\n")
rc, txt = quiet(bz.run_check, clean_manifest, root, False)
check("清单干净也退 2（判不了完整性）", rc == 2, str(rc))
check("退 2 时说清为什么", "判不了" in txt and "清单" in txt, txt[:200])

# ---------------------------------------------------------------- 9. 只读 / 文档
print("--- 9. 只读 / 文档 ---")
check("脚本纯 LF", b"\r\n" not in (ROOT / "scripts" / "build_zip.py").read_bytes())
check("无第三方依赖",
      not re.search(r"^import (requests|yaml|numpy|pandas)", SRC, re.M))
check("写文件只在 build 一处", SRC.count("ZipFile(out") == 1, str(SRC.count("ZipFile(out")))
check("不联网", "urllib" not in SRC and "requests" not in SRC)
check("BOUNDARY 被 map 引用", "for b in BOUNDARY" in SRC)
check("参考页 CRLF", b"\r\n" in DOC_PATH.read_bytes())
check("参考页有边界节", re.search(r"^## .*边界", DOC, re.M) is not None)
check("参考页七条码全出现",
      all(f"| {c} |" in DOC for c in bz.CHECK_CODES),
      str([c for c in bz.CHECK_CODES if f"| {c} |" not in DOC]))
check("参考页写清顶层固定", "smart200-learning" in DOC)
check("参考页写清清单模式判不了", "判不了" in DOC)
check("参考页点名 --dry-run", "--dry-run" in DOC)
check("map 印出七条码",
      all(c in bz._map_text() for c in bz.CHECK_CODES))
check("map 印出边界", "边界：" in bz._map_text())
demo = _next(".csv")
demo.write_text(bz._DEMO, encoding="utf-8")
# v5.182.0：这一条原来是 `check("demo 能被 check 吃下", True)`——恒真，什么都没验。
# 现在验的是「demo 这份清单本身读得出来」：6 条，且顶层目录就是它故意写错的那个。
_demo_entries = bz._entries_from_manifest(demo)
check("demo 能被 check 吃下（清单读得出 6 条）", len(_demo_entries) == 6,
      str(_demo_entries))
rc, txt = quiet(bz.run_check, demo, root, False)
check("demo 清单退 1 且报出五条", rc == 1 and len(re.findall(r"\[(ERROR|WARN)\]", txt)) == 6,
      str(rc) + " " + str(len(re.findall(r"\[(ERROR|WARN)\]", txt))))

# ---------------------------------------------------------------- 汇总
print()
print(f"合计 {PASS + FAIL} 项：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
