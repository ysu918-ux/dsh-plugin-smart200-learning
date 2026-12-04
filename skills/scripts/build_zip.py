#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_zip.py —— 按固定顶层目录打包，把「不该进包的东西」挡在门外。

为什么做：这个包一直靠手打包。发出去的 `smart200-learning-v5.133.0.zip` 有三个
毛病，都是手打包的必然结果：

① **顶层目录带版本号**。用户解包后目录名是 `smart200-learning-v5.133.0/`，而
   `SKILL.md` 的 frontmatter 里本来就写着 `version:`。下次发 5.134.0，两个版本
   在同一个目录下并排放着，谁也说不清现场装的是哪一份；
② **归档里没有 `LICENSE` 也没有 `NOTICE.md`**。两个文件在仓库里躺着，打包时漏了
   ——「非官方产品 / 官方资料归属 / 现场需专业复核」这三句话跟着 zip 一起丢了；
③ 只有「交文件夹」时才暴露的：工作目录里带 4 个 `__pycache__`、128 个 `.pyc`。
   zip 本身是干净的，可用户常常直接把目录压给人，5.3 MB 的字节码跟着走。

所以：顶层名固定成 `smart200-learning/`（版本只放 frontmatter 与 CHANGELOG），
打包时排除缓存与字节码，打完**立刻回读归档自检**——写进去什么不算数，读出来
什么才算。`check` 可以单独用：拿到别人给的 zip，先看顶层目录、有没有夹带缓存、
有没有许可文件，再决定要不要往现场发。

用法：
  python build_zip.py map
  python build_zip.py demo
  python build_zip.py build [--root DIR] [--out PATH] [--force] [--dry-run]
  python build_zip.py check 归档.zip [--root DIR] [--json]
  python build_zip.py check 清单.csv [--root DIR] [--json]

退出码：0 查了且干净 / 1 有 ERROR 或 WARN / 2 没查出问题但判不了 / 3 输入错 / 4 内部错误

边界：只判「包里有什么」，不判条目内容对不对；清单模式判不了完整性。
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
import zipfile
from pathlib import Path

# ---------------------------------------------------------------- 常量

HERE = Path(__file__).resolve().parent
PKG = HERE.parent

# 顶层目录名。固定，不带版本——版本在 SKILL.md 的 version 与 CHANGELOG 里。
TOP = "smart200-learning"

# 必须跟着归档走的两个文件（相对 TOP）。
MUST_HAVE = ("LICENSE", "NOTICE.md")

# 打包时排除：缓存目录、字节码、上一个版本的 zip。
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".git", ".idea"}
CACHE_SUFFIX = (".pyc", ".pyo")
SKIP_DIRS = CACHE_DIRS | {".vscode", ".github", ".venv", "node_modules"}
SKIP_SUFFIX = CACHE_SUFFIX + (".zip",)
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}

CHECK_CODES = tuple(f"BZ{i}" for i in range(1, 8))
SEVERITY = {c: "ERROR" for c in CHECK_CODES}
SEVERITY["BZ6"] = "WARN"
SEVERITY["BZ7"] = "WARN"
SEVERITY_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}

# 每个工具跑完都要能回答「你到哪儿为止」。只读与不联网是事实，领域边界是判据的尽头。
BOUNDARY = [
    "只读源码树与归档：不联网、不连设备、不改工程文件；唯一写文件的地方是 build 的输出",
    "只管「包里有什么」：条目内容对不对（脚本跑不跑得起来、页里数字对不对）归各自的门禁",
    "清单模式判不了完整性：清单是你声明的，真实归档里是不是还有没列进来的条目，看不出来",
    "不判可执行体：现场塞进去的 exe / dll 只按字节数记账，不解包、不验签、不查来源",
    "顶层名固定成 smart200-learning：这是本包的约定，不是西门子或任何标准的规定",
]

_CODE_DESC = {
    "BZ1": "顶层目录不是唯一的 smart200-learning/（带版本号、平铺、或多出一层）",
    "BZ2": "夹带缓存或字节码（__pycache__ / .pyc / .pytest_cache）",
    "BZ3": "缺 LICENSE 或 NOTICE.md",
    "BZ4": "条目名形态不对（绝对路径、盘符、反斜杠、上跳的 ..）",
    "BZ5": "空归档（一个文件条目都没有）",
    "BZ6": "条目在源码树里找不到（旧包残留或手工塞进去的）",
    "BZ7": "0 字节条目",
}

MANIFEST_HEADER = "条目,字节"

_DEMO = """条目,字节
smart200-learning-v5.133.0/SKILL.md,33355
smart200-learning-v5.133.0/scripts/io_map.py,12043
smart200-learning-v5.133.0/scripts/__pycache__/io_map.cpython-313.pyc,18342
smart200-learning-v5.133.0/references/io-map.md,9120
smart200-learning-v5.133.0/references/empty.md,0
/opt/build/README.md,120
"""


class _InputError(Exception):
    """清单缺列、字节数不是整数——都是「你给的文件不对」，退 3。"""


def _f(code: str, msg: str, hint: str = "", where: str = "") -> dict:
    out = {"code": code, "severity": SEVERITY[code], "msg": msg}
    if hint:
        out["hint"] = hint
    if where:
        out["where"] = where
    return out


def _mb(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


# ---------------------------------------------------------------- 名字形态


def _bad_name(name: str) -> str | None:
    """条目名形态不对就返回原因。zip 规范要的是 `/` 分隔的相对路径。"""
    if not name.strip():
        return "是空的"
    if "\\" in name:
        return "用了反斜杠"
    if name.startswith("/"):
        return "是绝对路径"
    if re.match(r"^[A-Za-z]:", name):
        return "带盘符"
    if ".." in name.split("/"):
        return "有上跳的 .."
    return None


def _is_cache(name: str) -> bool:
    parts = name.split("/")
    return any(p in CACHE_DIRS for p in parts) or name.endswith(CACHE_SUFFIX)


def _skip(rel: str) -> bool:
    parts = rel.split("/")
    if any(p in SKIP_DIRS for p in parts):
        return True
    name = parts[-1]
    if name in SKIP_NAMES or name.startswith("~$"):
        return True
    return name.endswith(SKIP_SUFFIX)


# ---------------------------------------------------------------- 读条目


def _entries_from_zip(path: Path) -> list[tuple[str, int]]:
    """归档里的文件条目（目录条目不算）。读不了抛 _InputError。"""
    try:
        with zipfile.ZipFile(path) as z:
            return [(i.filename, i.file_size) for i in z.infolist()
                    if not i.filename.endswith("/")]
    except zipfile.BadZipFile as exc:
        raise _InputError(f"不是合法的 zip：{path}（{exc}）") from exc


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise _InputError(f"读不出编码（utf-8 与 gbk 都不是）：{path}")


def _entries_from_manifest(path: Path) -> list[tuple[str, int]]:
    """清单 CSV：表头 `条目,字节`。第一行就是表头，没有第二行表头。"""
    reader = list(csv.reader(io.StringIO(_read_text(path))))
    if not reader:
        raise _InputError(f"清单是空的：{path}")
    head = [c.strip() for c in reader[0]]
    if "条目" not in head or "字节" not in head:
        raise _InputError(f"清单表头要 `{MANIFEST_HEADER}`，现在是 `{','.join(head)}`")
    i_name, i_size = head.index("条目"), head.index("字节")
    out: list[tuple[str, int]] = []
    for lineno, row in enumerate(reader[1:], start=2):
        if not any(c.strip() for c in row):
            continue
        if len(row) <= max(i_name, i_size):
            raise _InputError(f"第 {lineno} 行只有 {len(row)} 列，不够取条目与字节数")
        name = row[i_name].strip()
        try:
            size = int(row[i_size].strip() or 0)
        except ValueError as exc:
            raise _InputError(f"第 {lineno} 行的字节数不是整数：{row[i_size]!r}") from exc
        out.append((name, size))
    return out


def collect(root: Path) -> list[tuple[str, Path, int]]:
    """扫源码树 → [(相对路径, 绝对路径, 字节数)]。按相对路径排序，两次打包结果一致。"""
    rows: list[tuple[str, Path, int]] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if _skip(rel):
            continue
        try:
            rows.append((rel, p, p.stat().st_size))
        except OSError:
            continue
    rows.sort(key=lambda r: r[0])
    return rows


# ---------------------------------------------------------------- 判据


def _is_pkg_root(root: Path) -> bool:
    return (root / "SKILL.md").is_file() and (root / "scripts").is_dir()


def audit(entries: list[tuple[str, int]], root: Path) -> tuple[list[dict], list[str]]:
    """七条码。返回（发现, 判不了）。判不了只在「顶层目录对、但源码树不是包根」时出现。"""
    findings: list[dict] = []
    blind: list[str] = []

    if not entries:
        findings.append(_f("BZ5", "归档里一个文件条目都没有",
                           "空归档多半是打包命令写错了；先 build --dry-run 看清单"))
        return findings, blind

    names = [n for n, _ in entries]

    # BZ4 先判形态：名字都不对，后面的顶层目录与陈旧判断都建在沙子上
    bad = [(n, w) for n in names if (w := _bad_name(n))]
    for n, w in bad[:5]:
        findings.append(_f("BZ4", f"条目名{w}：{n}",
                           "zip 里一律用 `/` 分隔的相对路径", where=n))
    if len(bad) > 5:
        findings.append(_f("BZ4", f"还有 {len(bad) - 5} 个条目名形态不对，不再逐条列",
                           "同上，一起改"))

    good = [n for n in names if not _bad_name(n)]
    tops = {n.split("/")[0] for n in good}
    top_ok = len(tops) == 1 and next(iter(tops)) == TOP
    if not top_ok:
        now = "、".join(sorted(tops)[:3]) or "（没有顶层目录）"
        findings.append(_f(
            "BZ1", f"顶层目录不是唯一的 {TOP}/：现在是 {now}",
            f"版本号放 SKILL.md 的 version 与 CHANGELOG，目录名固定成 {TOP}；"
            "带版本号的目录会让新旧两版并排躺着，现场分不清用的是哪份"))

    cache = [n for n in names if _is_cache(n)]
    if cache:
        findings.append(_f(
            "BZ2", f"夹带了 {len(cache)} 个缓存或字节码条目，如 {cache[0]}",
            "build 已排除 __pycache__ 与 .pyc；交文件夹时也要先删掉，"
            "否则 5 MB 字节码跟着走，还会被当成包内容统计"))

    # 必带文件按**归档里实际的那个顶层**去查，不按 TOP 去查：顶层目录已经报过 BZ1 了，
    # 这里再按 TOP 查会连带报两条「缺 LICENSE / 缺 NOTICE」——文件就在那儿，
    # 只是上面多了一层版本号，那不是缺，是位置不对。
    top = next(iter(tops)) if len(tops) == 1 else TOP
    rel = [n[len(top) + 1:] for n in names if n.startswith(top + "/")]
    for miss in MUST_HAVE:
        if miss not in rel:
            findings.append(_f(
                "BZ3", f"缺 {miss}",
                "MIT 正文与归属声明要跟着归档一起发："
                "「非官方产品 / 官方资料出处 / 现场需专业复核」三句话不能只留在仓库里"))

    # BZ6 只在顶层目录对的时候判：目录名不对，条目与源码树的对应关系本来就不成立
    if top_ok:
        if not _is_pkg_root(root):
            blind.append(f"{root} 不是包根（缺 SKILL.md 或 scripts/），"
                         "判不了条目是不是比源码树旧")
        else:
            stale = [r for r in rel if not (root / r).exists()]
            if stale:
                findings.append(_f(
                    "BZ6", f"{len(stale)} 个条目在源码树里找不到，如 {stale[0]}",
                    "旧包残留或手工塞进去的；对着源码树重新 build 一遍即可",
                    where=stale[0]))

    empty = [n for n, size in entries if size == 0]
    if empty:
        findings.append(_f(
            "BZ7", f"{len(empty)} 个条目是 0 字节，如 {empty[0]}",
            "空文件在 zip 里合法，但多半是写坏的或占位的；确认没用就删掉",
            where=empty[0]))

    return findings, blind


# ---------------------------------------------------------------- 文本


def _map_text() -> str:
    out = [f"打包口径：顶层固定成 {TOP}/，版本只放 frontmatter 与 CHANGELOG", ""]
    out.append(f"  {TOP}/SKILL.md            ← version: 在这里")
    out.append(f"  {TOP}/LICENSE             ← 必带")
    out.append(f"  {TOP}/NOTICE.md           ← 必带（非官方 / 归属 / 免责）")
    out.append(f"  {TOP}/scripts/ references/ tests/ evals/")
    out.append("")
    out.append("排除（不进归档）：")
    out.append("  " + "、".join(sorted(SKIP_DIRS)))
    out.append("  后缀 " + "、".join(SKIP_SUFFIX) + "；" + "、".join(sorted(SKIP_NAMES)))
    out.append("  名字以 ~$ 开头的（Office 临时文件）")
    out.append("")
    out.append("七条码：")
    for code in CHECK_CODES:
        out.append(f"  {code}  {SEVERITY[code]:<6}{_CODE_DESC[code]}")
    out.append("")
    out.append("为什么 2 不是通过：清单模式（.csv）只看你声明的条目，")
    out.append("  真实归档里是不是还有没列进来的东西，它看不出来——这是判不了，不是干净。")
    out += ["", "边界："] + [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


def _render(target: str, entries: list[tuple[str, int]],
            findings: list[dict], blind: list[str]) -> str:
    total = sum(s for _, s in entries)
    out = [f"build_zip：{target}",
           f"  条目 {len(entries)} 个，合计 {_mb(total)}", ""]
    if findings:
        for f in sorted(findings, key=lambda x: (SEVERITY_ORDER[x["severity"]], x["code"])):
            out.append(f"  [{f['severity']}] {f['code']} {f['msg']}")
            if f.get("hint"):
                out.append(f"        → {f['hint']}")
        err = sum(1 for f in findings if f["severity"] == "ERROR")
        out.append("")
        out.append(f"合计 {len(findings)} 项：ERROR {err} / WARN {len(findings) - err}")
    else:
        out.append("  没有发现问题：顶层目录、缓存、许可文件、条目名都对得上")
    if blind:
        out.append("")
        out.append("判不了：")
        out += [f"  · {b}" for b in blind]
    out.append("")
    out.append("边界：")
    out += [f"  · {b}" for b in BOUNDARY]
    return "\n".join(out)


# ---------------------------------------------------------------- 子命令


def run_check(target: Path, root: Path | None, as_json: bool) -> int:
    if not target.exists():
        print(f"文件不存在：{target}")
        return 3
    if target.is_dir():
        print(f"这是目录不是归档：{target}（要传 zip，或一份 `{MANIFEST_HEADER}` 的清单 CSV）")
        return 3

    suffix = target.suffix.lower()
    blind: list[str] = []
    try:
        if suffix == ".zip":
            entries = _entries_from_zip(target)
            mode = "zip"
        elif suffix == ".csv":
            entries = _entries_from_manifest(target)
            mode = "清单"
            blind.append(f"{target.name} 是你声明的清单，"
                         "判不了真实归档里是不是还有没列进来的条目")
        else:
            print(f"认不出这个后缀：{suffix or '（没有后缀）'}；只收 .zip 或 .csv 清单")
            return 3
    except _InputError as exc:
        print(str(exc))
        return 3

    root = root or PKG
    findings, more = audit(entries, root)
    blind.extend(more)

    if as_json:
        print(json.dumps({
            "tool": "build_zip", "target": str(target), "mode": mode,
            "entries": len(entries), "bytes": sum(s for _, s in entries),
            "findings": findings, "blind": blind, "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(_render(str(target), entries, findings, blind))

    if any(f["severity"] in ("ERROR", "WARN") for f in findings):
        return 1
    return 2 if blind else 0


def run_build(root: Path, out: Path | None, force: bool, dry_run: bool,
              as_json: bool) -> int:
    if not root.is_dir():
        print(f"目录不存在：{root}")
        return 3
    files = collect(root)
    if not files:
        print(f"这个目录里没有可打包的文件：{root}")
        return 3

    entries = [(f"{TOP}/{rel}", size) for rel, _p, size in files]

    if dry_run:
        if as_json:
            print(json.dumps({"tool": "build_zip", "mode": "dry-run",
                              "entries": len(entries),
                              "bytes": sum(s for _, s in entries),
                              "manifest": [{"条目": n, "字节": s} for n, s in entries],
                              "boundary": BOUNDARY},
                             ensure_ascii=False, indent=2))
        else:
            print(MANIFEST_HEADER)
            for name, size in entries:
                print(f"{name},{size}")
        return 0

    out = out or (root.parent / f"{TOP}.zip")
    if out.exists() and not force:
        print(f"目标已存在：{out}")
        print("要覆盖加 --force（不默认覆盖：上一次发出去的包可能还在别处对账）")
        return 3
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, path, _size in files:
                z.write(path, f"{TOP}/{rel}")
    except OSError as exc:
        print(f"写不了归档：{out}（{exc}）")
        return 3

    # 写进去什么不算数，读出来什么才算——回读归档自检
    try:
        back = _entries_from_zip(out)
    except _InputError as exc:
        print(str(exc))
        return 4
    findings, blind = audit(back, root)

    if as_json:
        print(json.dumps({
            "tool": "build_zip", "mode": "build", "out": str(out),
            "entries": len(back), "bytes": sum(s for _, s in back),
            "findings": findings, "blind": blind, "boundary": BOUNDARY,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"已写出 {out}：{len(back)} 个条目，{_mb(sum(s for _, s in back))}")
        print()
        print(_render(str(out), back, findings, blind))

    return 1 if any(f["severity"] in ("ERROR", "WARN") for f in findings) else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=f"按固定顶层目录 {TOP}/ 打包，并检查归档里该有什么、不该有什么")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("map", help="打包口径与七条码")
    sub.add_parser("demo", help="输出一份带问题的清单样本（喂给 check）")

    pb = sub.add_parser("build", help="按固定顶层目录打包")
    pb.add_argument("--root", type=Path, help="包根目录，默认本脚本所在包的根")
    pb.add_argument("--out", type=Path, help=f"输出 zip 路径，默认包根同级的 {TOP}.zip")
    pb.add_argument("--force", action="store_true", help="目标已存在时覆盖")
    pb.add_argument("--dry-run", action="store_true", help="只打印清单，不写文件")
    pb.add_argument("--json", action="store_true", help="输出 JSON")

    pc = sub.add_parser("check", help="检查一个 zip 或一份清单")
    pc.add_argument("target", help="zip 路径，或清单 CSV（表头 条目,字节）")
    pc.add_argument("--root", type=Path,
                    help="源码树根目录，用来判条目是不是旧的；默认本脚本所在包的根")
    pc.add_argument("--json", action="store_true", help="输出 JSON")

    a = ap.parse_args(argv)

    if a.cmd == "map":
        print(_map_text())
        return 0
    if a.cmd == "demo":
        sys.stdout.write(_DEMO)
        return 0
    if a.cmd == "build":
        return run_build(a.root or PKG, a.out, a.force, a.dry_run, a.json)
    return run_check(Path(a.target), a.root, a.json)


if __name__ == "__main__":
    try:
        _rc = main()
    except SystemExit as _exc:
        # argparse 的用法错默认退 2，而 2 在本包是「判不了」；输入错一律 3
        _rc = 3 if _exc.code == 2 else (_exc.code or 0)
    except Exception as _exc:
        # 不能让解释器默认的 1 冒充「查出问题」
        import traceback as _tb
        _input_like = (OSError, UnicodeError, KeyError, IndexError, ValueError)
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
